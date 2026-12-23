"""TPC-DI Batch2 and Batch3 incremental updates with independent visibility.

Each batch is one transaction, including its validation records and PCR.
Batch staging is separate from the warehouse and can be rebuilt safely.
"""
from collections import Counter
from contextlib import contextmanager
from datetime import date, timedelta
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from .common import (APPENDIX_DIR, APPENDIX_INIT, APPENDIX_SQL_MODE, DB, DB_PASSWORD, ROOT, Checks, Fail,
                     container, container_running, docker, mariadb, read_sql,
                     run_appendix, run_sql_text, staging_dir)
from .phase10_historical import _run_lock, audit_scope
from .phase11_stage import stage_batch, stage_table

NUMBER = 11
TITLE = 'incremental updates'
DESCRIPTION = 'apply Batch2 and Batch3 and run visibility and audit queries'
SQL_DIR = Path(ROOT) / 'sql' / 'di'
RESULTS = Path(ROOT) / 'results'
STEPS = ('phase11_prospect.sql', 'phase11_customer.sql', 'phase11_account.sql',
         'phase11_trade.sql', 'phase11_cash_holdings.sql', 'phase11_watches.sql',
         'phase11_market.sql', '11_prospect_iscustomer.sql')


def batch_date(ctr, scale, batch):
    raw = docker('exec', ctr, 'cat', f'{staging_dir(scale)}/Batch{batch}/BatchDate.txt').stdout.strip()
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise Fail(f'Batch{batch} has invalid BatchDate.txt: {raw!r}') from exc


def customer_audit_day(scale, batch):
    """The day DIGen's Customer_audit.csv judges C_DOB_TO and C_DOB_TY against.

    Not BatchDate.txt. config/tpc-di-Audit/Customer-Audit.xml (lines 34-37)
    dates an incremental batch FIRST_BATCH_DATE_START + updateID days, with
    the historical CustomerMgmt offset zeroed, so Batch2 is judged about
    430 days after 2017-07-08. Its century is DAYS_PER_CENTURY = 36525 days
    (pdgf.util.Constants), not a calendar century. updateID is
    CMUpdateLastID + batch - 1, and CMUpdateLastID comes from the sizing
    properties of config/tpc-di-schema.xml lines 98-102, with PDGF's SF
    being 1000 times DIGen's. Integer arithmetic gives the same result as
    PDGF's doubles at every scale from 3 to 40.
    """
    sf = round(scale * 1000)
    final_rows = 5 * sf                                   # CMScaling * SF
    min_historical = 3 * sf // 1000                       # (1 - AInsertPct) * AScaling * SF
    # longUp of (1 - CInsertPct) * CScaling * SF + AScaling * SF = 0.0115 * SF
    rows_per_update = -(-115 * sf // 10000)
    last_historical_update = (final_rows - min_historical) // rows_per_update
    return (date(2017, 7, 7) + timedelta(days=last_historical_update + batch - 1)).isoformat()


def _appendix(name):
    return (Path(APPENDIX_DIR) / f'{name}.sql').read_text(encoding='utf-8')


def _indexes(ctr):
    # Physical indexes are outside the batch transaction. Avoid scans that
    # grow with historical fact-table size for each incremental natural key.
    mariadb(ctr, sql='CREATE INDEX IF NOT EXISTS ix_p11_watch_open '
                     'ON FactWatches(SK_CustomerID,SK_SecurityID,SK_DateID_DateRemoved)')
    mariadb(ctr, sql='CREATE INDEX IF NOT EXISTS ix_p11_cash_account_date '
                     'ON FactCashBalances(SK_AccountID,SK_DateID)')
    mariadb(ctr, sql='CREATE INDEX IF NOT EXISTS idx_dimessages_batch_type '
                     'ON DImessages(BatchID, MessageType)')
    mariadb(ctr, sql='SET GLOBAL innodb_lock_wait_timeout = 300')


class Visibility:
    """Appendix C in separate MariaDB sessions throughout both updates."""
    def __init__(self, ctr, interval=60):
        self.ctr, self.interval = ctr, interval
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.starts = []
        self.timings = []
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _query(self, name):
        started = time.monotonic()
        self.starts.append((name, started))
        try:
            # INSERT ... SELECT at the server's default REPEATABLE READ can take
            # shared locks on source tables, blocking the loader's transaction.
            # READ COMMITTED supplies a committed snapshot without those locks.
            run_sql_text(self.ctr, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;\n"
                         f"SET SESSION sql_mode='{APPENDIX_SQL_MODE}';\n" + _appendix(name))
        finally:
            self.timings.append({
                'query': name,
                'started_at_monotonic': started,
                'seconds': time.monotonic() - started,
            })

    def _run(self):
        try:
            self._query('tpcdi_visibility_1')
            while not self.stop.is_set():
                self._query('tpcdi_visibility_2')
                self.ready.set()
                self.stop.wait(self.interval)
        except BaseException as exc:
            self.error = exc
            self.ready.set()

    def start(self):
        self.started_at = time.monotonic()
        self.thread.start()

    def check(self):
        if self.error:
            raise Fail(f'Visibility query failed: {self.error}')
        starts = [t for name, t in self.starts if name == 'tpcdi_visibility_2']
        first = [t for name, t in self.starts if name == 'tpcdi_visibility_1']
        if first and first[0]-self.started_at > 300:
            raise Fail('The initial visibility 1 query started more than five minutes late')
        if first and starts and starts[0]-first[0] > 300:
            raise Fail('The first visibility 2 query started more than five minutes after visibility 1')
        if any(b-a > 300 for a, b in zip(starts, starts[1:])):
            raise Fail('Visibility query starts were more than five minutes apart')
        if starts and time.monotonic()-starts[-1] > 300:
            raise Fail('Visibility query interval exceeded five minutes')

    def finish(self):
        self.stop.set()
        self.thread.join()
        self.check()
        if not any(n == 'tpcdi_visibility_2' for n, _ in self.starts):
            raise Fail('No visibility 2 query completed')
        print(f'Visibility: {sum(n == "tpcdi_visibility_2" for n, _ in self.starts)} '
              'visibility 2 executions; interval checks passed.', flush=True)
        # Final visibility 1 required at the beginning of the audit phase.
        self._query('tpcdi_visibility_1')


def _checkpoint_state(ctr):
    return mariadb(ctr, tabs=True, sql="""
        SELECT BatchID,COUNT(*) FROM DImessages WHERE MessageType='PCR'
        GROUP BY BatchID ORDER BY BatchID
    """).strip().splitlines()


def _prepare_sql(batch, day, dob_day):
    parts = ["SET SESSION sql_mode='PIPES_AS_CONCAT';", 'START TRANSACTION;']
    parts += [read_sql(str(SQL_DIR / name), batch=str(batch), batchdate=day, dobdate=dob_day)
              for name in STEPS]
    # The Appendix derives its batch from max(DImessages.BatchID). All changes
    # and the checkpoint commit together; disconnect on error rolls them back.
    parts.append("INSERT INTO DImessages VALUES (NOW(3),%d,'Phase11','Updates applied','Status',NULL);" % batch)
    return '\n'.join(parts)


def grouped_market_sql(original):
    """For one observation date, every point already lies in the same annual range."""
    start = original.index('FROM (\n SELECT p.*')
    end = original.index('JOIN DimSecurity s ON s.Symbol=w.Symbol')
    query = original[:start] + """FROM p11_market_points w
JOIN (
 SELECT Symbol,
  MAX(CAST(HighPrice*100 AS SIGNED)*10000000+9999999-TO_DAYS(MarketDate)) HighPair,
  MIN(CAST(LowPrice*100 AS SIGNED)*10000000+TO_DAYS(MarketDate)) LowPair
 FROM p11_market_points GROUP BY Symbol
) extrema ON extrema.Symbol=w.Symbol
""" + original[end:]
    return query.replace('w.HighPair', 'extrema.HighPair').replace('w.LowPair', 'extrema.LowPair')


def _prepare_sql_steps(batch, day, dob_day, ctr=None):
    use_grouped_market = False
    if ctr is not None:
        table = stage_table(batch, 'DailyMarket.txt')
        dates = mariadb(ctr, tabs=True, sql=f"""
            SELECT COUNT(DISTINCT CAST(DM_DATE AS DATE)), COUNT(*), COUNT(CAST(DM_DATE AS DATE))
            FROM tpcdi_stage.`{table}`
        """).strip().split('\t')
        distinct, rows, valid = map(int, dates)
        use_grouped_market = distinct == 1 and rows == valid
        variant = 'grouped extrema' if use_grouped_market else 'rolling windows'
        print(f'Batch{batch} market history: {variant}', flush=True)

    steps = []
    for name in STEPS:
        sql = read_sql(str(SQL_DIR / name), batch=str(batch), batchdate=day, dobdate=dob_day)
        if name == 'phase11_market.sql' and use_grouped_market:
            sql = grouped_market_sql(sql)
        steps.append((name, sql))
    return steps


def _finish_sql_parts(batch):
    validation = _appendix('tpcdi_validation')
    marker = '/* Phase complete record */'
    if marker not in validation:
        raise Fail('tpcdi_validation.sql changed: PCR section marker is missing')
    validation_part, pcr_part = validation.split(marker, 1)
    guard = f"""
        CREATE TEMPORARY TABLE p11_checkpoint_guard (ok INT NOT NULL CHECK(ok=1));
        INSERT INTO p11_checkpoint_guard SELECT
          (SELECT COUNT(*) FROM DImessages WHERE BatchID={batch} AND MessageType='Validation')=24
          AND (SELECT COUNT(*) FROM DImessages WHERE BatchID={batch} AND MessageType='PCR')=1;
    """
    return validation_part, pcr_part, guard


def _read_marker(proc, errors, batch, stage, marker):
    got = proc.stdout.readline().strip()
    if got == marker:
        return

    # Close stdin so a client still waiting for input can exit and roll
    # back its open transaction. Never wait indefinitely with stdin open.
    try:
        proc.stdin.close()
    except (BrokenPipeError, OSError, ValueError):
        pass

    if proc.poll() is None:
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    errors.seek(0)
    detail = errors.read(2000).strip()
    if detail:
        raise Fail(f'Batch{batch} {stage} failed: {detail}')
    if got:
        raise Fail(f'Batch{batch} {stage} failed: expected {marker}, got {got}')
    raise Fail(f'Batch{batch} {stage} failed: MariaDB exited before marker {marker}')


def apply_batch(ctr, scale, batch, visibility, counts=None):
    batch_started = time.monotonic()
    expected = [f'{i}\t1' for i in range(batch)]
    if _checkpoint_state(ctr) != expected:
        raise Fail(f'Batch{batch} requires exactly one PCR for batches 0 through {batch-1}')
    day = batch_date(ctr, scale, batch)
    print(f'\nStaging Batch{batch} ({day}) ...', flush=True)
    staging_timings = {}
    stage_batch(ctr, scale, batch, timings=staging_timings, counts=counts)
    steps = _prepare_sql_steps(batch, day, customer_audit_day(scale, batch), ctr=ctr)
    validation_part, pcr_part, guard = _finish_sql_parts(batch)
    transform_timings = {}
    validation_seconds = pcr_seconds = None
    proc = None
    committed = False
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8') as errors:
        proc = subprocess.Popen(['docker','exec','-i',ctr,'mariadb','-uroot',f'-p{DB_PASSWORD}',
                                 DB,'-N','-B','--unbuffered'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=errors, text=True, encoding='utf-8')
        try:
            proc.stdin.write("SET SESSION sql_mode='PIPES_AS_CONCAT';\nSTART TRANSACTION;\n")
            proc.stdin.flush()
            for index, (name, sql) in enumerate(steps):
                started = time.monotonic()
                marker = f"P11_STEP_{index}"
                proc.stdin.write(sql + f"\nSELECT '{marker}';\n")
                proc.stdin.flush()
                _read_marker(proc, errors, batch, f'transformation {name}', marker)
                transform_timings[name] = time.monotonic() - started
            proc.stdin.write("INSERT INTO DImessages VALUES (NOW(3),%d,'Phase11','Updates applied','Status',NULL);\n"
                             "SELECT 'P11_READY';\n" % batch)
            proc.stdin.flush()
            _read_marker(proc, errors, batch, 'transformation', 'P11_READY')
            visibility.ready.wait()
            visibility.check()
            started = time.monotonic()
            proc.stdin.write(validation_part + "\nSELECT 'P11_VALIDATION_DONE';\n")
            proc.stdin.flush()
            _read_marker(proc, errors, batch, 'validation', 'P11_VALIDATION_DONE')
            validation_seconds = time.monotonic() - started

            started = time.monotonic()
            proc.stdin.write(pcr_part + "\nSELECT 'P11_PCR_DONE';\n")
            proc.stdin.flush()
            _read_marker(proc, errors, batch, 'PCR', 'P11_PCR_DONE')
            pcr_seconds = time.monotonic() - started

            proc.stdin.write(guard + "COMMIT;\nSELECT 'P11_COMMITTED';\n")
            proc.stdin.flush()
            _read_marker(proc, errors, batch, 'checkpoint', 'P11_COMMITTED')
            proc.stdin.close()
            if proc.wait() != 0:
                errors.seek(0)
                raise Fail(f'Batch{batch} SQL client failed: {errors.read(2000)}')
            committed = True
            print(f'Batch{batch}: committed updates, validation and PCR.', flush=True)
        finally:
            if proc.poll() is None:
                if not committed:
                    try:
                        proc.stdin.write("ROLLBACK;\n")
                        proc.stdin.flush()
                    except (BrokenPipeError, OSError, ValueError):
                        pass
                try:
                    proc.stdin.close()
                except (BrokenPipeError, OSError, ValueError):
                    pass
                proc.wait()
            else:
                try:
                    proc.stdin.close()
                except (BrokenPipeError, OSError, ValueError):
                    pass
            proc.stdout.close()
    timings = {
        'staging': staging_timings,
        'transformations': transform_timings,
        'validation_seconds': validation_seconds,
        'pcr_seconds': pcr_seconds,
        'total_seconds': time.monotonic() - batch_started,
    }
    print(f'Batch{batch} timing:', flush=True)
    for name, seconds in staging_timings.items():
        print(f'  stage {name}: {seconds:.3f}s', flush=True)
    for name, seconds in transform_timings.items():
        print(f'  transform {name}: {seconds:.3f}s', flush=True)
    print(f'  validation: {validation_seconds:.3f}s', flush=True)
    print(f'  PCR: {pcr_seconds:.3f}s', flush=True)
    print(f'  total Batch{batch}: {timings["total_seconds"]:.3f}s', flush=True)
    return timings


class SnapshotAudit:
    """Appendix A against the warehouse exactly as one batch left it.

    The Batch2 audit is our check, not part of the benchmark, yet run in
    sequence it sat between PCR 2 and PCR 3 and dominated Batch3's measured
    time (about 965 s of 1070 s at SF=15). It now runs beside Batch3 in its own
    session. A REPEATABLE READ consistent snapshot, taken before Batch3
    starts, fixes what every statement in it reads, so Batch3 can load and
    commit meanwhile. The audit only reads; it derives its batch from
    MAX(DImessages.BatchID), which the snapshot holds at 2. Batch3 runs DDL
    only on staging and temporary tables, which the audit never reads, so
    the snapshot stays valid.
    """
    READY = 'P11_AUDIT_SNAPSHOT_READY'

    def __init__(self, ctr):
        self.proc = subprocess.Popen(
            # --unbuffered, or the ready marker waits in the client's buffer.
            ['docker', 'exec', '-i', ctr, 'mariadb', '-uroot', f'-p{DB_PASSWORD}', DB,
             '-N', '-B', '--unbuffered', APPENDIX_INIT],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8')
        self.proc.stdin.write('SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;\n'
                              'START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;\n'
                              f"SELECT '{self.READY}';\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline().strip()
        if line != self.READY:
            self.abandon()
            raise Fail(f'The Batch2 audit snapshot was not established: {line!r}')
        self.output = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        self.output = self.proc.communicate(_appendix('tpcdi_audit') + '\nCOMMIT;\n')

    def result(self, _ctr=None):
        """(rows, error), as common.run_appendix returns them."""
        self.thread.join()
        out, err = self.output
        error = next((l for l in (err or '').splitlines() if l.startswith('ERROR')), None)
        if self.proc.returncode and error is None:
            error = (err or f'audit process exited {self.proc.returncode}').strip()
        return [l.split('\t') for l in out.splitlines() if l.strip()], error

    def abandon(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()


def _audit(ctr, c, completed, reader=None):
    rows, err = reader(ctr) if reader else run_appendix(ctr, 'tpcdi_audit')
    if err:
        raise Fail(f'TPC audit failed: {err}')
    if not rows:
        raise Fail('TPC audit returned no results')
    if completed == 2:
        # Global tests include Batch3; batch-specific failures for 0/1/2 are
        # still required to pass. Full audit is printed without alteration.
        from .phase10_historical import FUTURE_GLOBAL
        relevant = [r for r in rows if r[1] not in ('3',) and not
                    (r[1] == 'NULL' and r[0] in FUTURE_GLOBAL)]
    else:
        relevant = rows
    failed = [r for r in relevant if len(r) < 3 or r[2] != 'OK']
    c.want(bool(relevant) and not failed, f'Batch{completed}: applicable TPC audit rows pass')
    passed = sum(len(r) >= 3 and r[2] == 'OK' for r in relevant)
    not_run = sum(len(r) < 3 for r in relevant)
    report = {
        'batch': completed,
        'status': 'PASS' if relevant and not failed else ('NOT RUN' if not_run else 'FAIL'),
        'total_checks': len(relevant),
        'passed_checks': passed,
        'failed_checks': len(failed),
        'checks': [],
    }
    print(f'  audit Batch{completed}: {passed}/{len(relevant)} applicable checks PASS')
    print(f'  full audit: {sum(len(r)>=3 and r[2]=="OK" for r in rows)}/{len(rows)} OK')
    for r in rows:
        in_relevant = r in relevant
        if len(r) < 3:
            row_status = 'NOT RUN'
        elif r[2] == 'OK':
            row_status = 'PASS'
        else:
            row_status = 'FAIL'
        detail = {
            'name': r[0] if r else 'Unknown audit check',
            'dataset': r[0] if r else None,
            'batch': r[1] if len(r) > 1 else None,
            'status': row_status,
            'expected': 'OK',
            'actual': r[2] if len(r) > 2 else None,
            'description': r[3] if len(r) > 3 else None,
            'applicable': in_relevant,
        }
        report['checks'].append(detail)
        if in_relevant and row_status != 'PASS':
            print(f"  {row_status} {detail['name']} | batch={detail['batch']} "
                  f"| expected={detail['expected']} | actual={detail['actual']}")
    return report


def _audit_report_passes(report):
    return (isinstance(report, dict)
            and report.get('status') == 'PASS'
            and report.get('total_checks', 0) > 0
            and report.get('failed_checks', 0) == 0
            and report.get('passed_checks', 0) == report.get('total_checks', 0))


def run(scale, force=False, keep=False, report_path=None, preflight_counts=None,
        final_audit_reader=None, **_opts):
    phase_started = time.monotonic()
    ctr = container(scale)
    batch_timings = {}
    audit_reports = {}
    visibility = None
    visibility_finished = False
    report_status = 'running'
    execution_error = None
    try:
        try:
            if not container_running(ctr):
                raise Fail(f'{ctr} is not running; complete Phase 10 first')
            with _run_lock(scale):
                if _checkpoint_state(ctr) != ['0\t1','1\t1']:
                    raise Fail('Phase 11 requires a complete Batch1 and no Batch2/3 PCR; rebuild Phase 10 to retry')
                # The measured worker just prepared these indexes before PCR 1.
                if preflight_counts is None:
                    _indexes(ctr)
                counts = preflight_counts or {}
                elapsed = float(mariadb(ctr, tabs=True, sql="""
                    SELECT TIMESTAMPDIFF(MICROSECOND,MessageDateAndTime,NOW(3))/1000000
                    FROM DImessages WHERE BatchID=1 AND MessageType='PCR'
                """).strip())
                if elapsed < 0 or elapsed >= 295:
                    raise Fail('The historical checkpoint is too old for the five-minute visibility requirement; '
                               'run Phases 10 and 11 continuously from a fresh warehouse')
                visibility = Visibility(ctr)
                visibility.start()
                try:
                    batch_timings['batch2'] = apply_batch(ctr, scale, 2, visibility, counts.get(2))
                    # The Batch2 audit reads a snapshot taken here, before
                    # Batch3 starts, and runs while Batch3 loads.
                    audit2_started = time.monotonic()
                    audit2 = SnapshotAudit(ctr)
                    try:
                        batch_timings['batch3'] = apply_batch(ctr, scale, 3, visibility, counts.get(3))
                    except BaseException:
                        audit2.abandon()
                        raise
                    # Stop visibility checks before the final full audit.
                    visibility_finished = True
                    visibility.finish()
                    c3 = Checks()
                    audit_started = time.monotonic()
                    try:
                        audit_reports['batch3'] = _audit(ctr, c3, 3, final_audit_reader)
                    except Fail as exc:
                        audit_reports['batch3'] = {
                            'batch': 3, 'status': 'NOT RUN', 'total_checks': 0,
                            'passed_checks': 0, 'failed_checks': 0, 'checks': [],
                            'execution_error': str(exc),
                        }
                        audit2.abandon()
                        raise
                    batch_timings['batch3']['audit_seconds'] = time.monotonic() - audit_started
                    # The Batch2 audit has been running since before Batch3.
                    c2 = Checks()
                    try:
                        audit_reports['batch2'] = _audit(ctr, c2, 2, audit2.result)
                    except Fail as exc:
                        audit_reports['batch2'] = {
                            'batch': 2, 'status': 'NOT RUN', 'total_checks': 0,
                            'passed_checks': 0, 'failed_checks': 0, 'checks': [],
                            'execution_error': str(exc),
                        }
                        raise
                    batch_timings['batch2']['audit_seconds'] = time.monotonic() - audit2_started
                except BaseException as exc:
                    execution_error = exc
                    raise
        except BaseException as exc:
            if execution_error is None:
                execution_error = exc
            raise
        finally:
            if visibility is not None and not visibility_finished:
                try:
                    visibility_finished = True
                    visibility.finish()
                except BaseException as vis_exc:
                    if execution_error is None:
                        execution_error = vis_exc
                        raise vis_exc
                    print(f'Visibility cleanup also failed: {vis_exc}', flush=True)

        batch2_pass = _audit_report_passes(audit_reports.get('batch2'))
        batch3_pass = _audit_report_passes(audit_reports.get('batch3'))
        if batch2_pass and batch3_pass:
            report_status = 'pass'
        else:
            report_status = 'audit_mismatches'
        if report_status == 'audit_mismatches':
            print('Phase 11 completed with audit mismatches.', flush=True)
            print(f"  Batch2 mismatches: {audit_reports.get('batch2', {}).get('failed_checks', 0)}", flush=True)
            print(f"  Batch3/full-audit mismatches: "
                  f"{audit_reports.get('batch3', {}).get('failed_checks', 0)}", flush=True)
        else:
            print('Phase 11 completed: all three batches pass the full TPC audit.', flush=True)
        result = {'status': report_status, 'audits': audit_reports}
    except BaseException:
        report_status = 'failed'
        raise
    finally:
        RESULTS.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        total_seconds = time.monotonic() - phase_started
        report = {
            'scale': scale,
            'status': report_status,
            'execution_error': str(execution_error) if execution_error else None,
            'timings': {
                'batches': batch_timings,
                'visibility': visibility.timings if visibility is not None else [],
                'total_phase11_seconds': total_seconds,
            },
            'audits': audit_reports,
        }
        path = report_path or RESULTS / f'phase11-sf{scale}-{stamp}.json'
        path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(f'Phase 11 timing/audit report: {path}', flush=True)
        print(f'Total Phase 11: {total_seconds:.3f}s', flush=True)
    return dict(result, timings=report['timings'])


def verify(scale, c, *, run_audit=True):
    ctr = container(scale)
    if not container_running(ctr):
        c.bad(f'{ctr} is not running')
        return
    state = _checkpoint_state(ctr)
    c.want(state == ['0\t1','1\t1','2\t1','3\t1'], 'exactly four phase-complete records')
    counts = mariadb(ctr, tabs=True, sql="""
        SELECT BatchID,COUNT(*),COUNT(DISTINCT MessageSource,MessageText)
        FROM DImessages WHERE MessageType='Validation' GROUP BY BatchID ORDER BY BatchID
    """).strip().splitlines()
    c.want(counts == [f'{i}\t24\t24' for i in range(4)],
           'each batch has exactly 24 unique validation records')
    visibility_bad = mariadb(ctr, tabs=True, sql="""
        WITH times AS (
          SELECT DISTINCT MessageType,MessageDateAndTime FROM DImessages
          WHERE MessageType IN ('Visibility_1','Visibility_2')
        ), v2 AS (
          SELECT MessageDateAndTime,
                 LAG(MessageDateAndTime) OVER (ORDER BY MessageDateAndTime) previous
          FROM times WHERE MessageType='Visibility_2'
        )
        SELECT CASE WHEN
          (SELECT COUNT(*) FROM times WHERE MessageType='Visibility_1')>=2
          AND (SELECT COUNT(*) FROM v2)>=1
          AND TIMESTAMPDIFF(SECOND,
            (SELECT MessageDateAndTime FROM DImessages WHERE MessageType='PCR' AND BatchID=1),
            (SELECT MIN(MessageDateAndTime) FROM times WHERE MessageType='Visibility_1')) BETWEEN 0 AND 300
          AND TIMESTAMPDIFF(SECOND,
            (SELECT MIN(MessageDateAndTime) FROM times WHERE MessageType='Visibility_1'),
            (SELECT MIN(MessageDateAndTime) FROM v2)) BETWEEN 0 AND 300
          AND NOT EXISTS (SELECT 1 FROM v2 WHERE previous IS NOT NULL
                          AND TIMESTAMPDIFF(SECOND,previous,MessageDateAndTime)>300)
          AND TIMESTAMPDIFF(SECOND,(SELECT MAX(MessageDateAndTime) FROM v2),
            (SELECT MessageDateAndTime FROM DImessages WHERE MessageType='PCR' AND BatchID=3)) BETWEEN 0 AND 300
          AND (SELECT MAX(MessageDateAndTime) FROM times WHERE MessageType='Visibility_1') >=
            (SELECT MessageDateAndTime FROM DImessages WHERE MessageType='PCR' AND BatchID=3)
        THEN 0 ELSE 1 END
    """).strip()
    c.want(visibility_bad == '0', 'recorded visibility queries meet the five-minute timing rules')
    for table, natural, sk in (('DimCustomer','CustomerID','SK_CustomerID'),
                               ('DimAccount','AccountID','SK_AccountID')):
        invalid = mariadb(ctr, tabs=True, sql=f"""
          SELECT (SELECT COUNT(*) FROM {table} WHERE EffectiveDate>=EndDate)
               + (SELECT COUNT(*) FROM (
                    SELECT {natural} FROM {table} GROUP BY {natural}
                    HAVING SUM(IsCurrent=1)<>1) bad)
               + (SELECT COUNT(*) FROM {table} a JOIN {table} b
                    ON a.{natural}=b.{natural} AND a.{sk}<>b.{sk}
                   AND a.EffectiveDate>=b.EffectiveDate AND a.EffectiveDate<b.EndDate)
        """).strip()
        c.want(invalid == '0', f'{table}: one current row and no invalid or overlapping ranges ({invalid})')
    broken = mariadb(ctr, tabs=True, sql="""
      SELECT COUNT(*) FROM DimAccount a JOIN DimCustomer c USING(SK_CustomerID)
       WHERE a.EffectiveDate<c.EffectiveDate OR a.EndDate>c.EndDate
    """).strip()
    c.want(broken == '0', f'account ranges remain inside their customer versions ({broken})')
    trade_bad = mariadb(ctr, tabs=True, sql="""
      SELECT COUNT(*) FROM (
        SELECT v.*, ROW_NUMBER() OVER (PARTITION BY T_ID ORDER BY batch DESC,dsn DESC) rn
        FROM (
          SELECT T_ID,T_ST_ID,2 AS batch,CAST(CDC_DSN AS UNSIGNED) dsn
          FROM tpcdi_stage.p11_b2_trade
          UNION ALL
          SELECT T_ID,T_ST_ID,3 AS batch,CAST(CDC_DSN AS UNSIGNED) dsn
          FROM tpcdi_stage.p11_b3_trade
        ) v
      ) latest LEFT JOIN DimTrade t ON t.TradeID=CAST(latest.T_ID AS UNSIGNED)
      WHERE latest.rn=1 AND (t.TradeID IS NULL OR
            (latest.T_ST_ID IN ('CMPT','CNCL') AND t.BatchID<>latest.batch))
    """).strip()
    c.want(trade_bad == '0', f'closed trades use their closing BatchID ({trade_bad} mismatches)')
    from .phase11_verify_market import verify as verify_market
    try:
        checked, errors = verify_market(ctr)
        expected = int(mariadb(ctr, tabs=True, sql="""
          SELECT (SELECT COUNT(*) FROM tpcdi_stage.p11_b2_dailymarket)
               + (SELECT COUNT(*) FROM tpcdi_stage.p11_b3_dailymarket)
        """).strip())
        c.want(checked == expected and errors == 0,
               f'{checked} incremental market rows match source, independent windows and P/E ({errors} mismatches)')
    except (Fail, ValueError) as exc:
        c.bad(f'incremental market verification failed: {exc}')
    if run_audit:
        _audit(ctr, c, 3)
