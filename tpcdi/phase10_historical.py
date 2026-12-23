"""Phase 10: a clean historical load, persistent checkpoints and audit gate.

Clauses 7.2.3–4 and 7.5.1–2. The original appendix SQL is never filtered or
rewritten. Full audit results are retained; future-batch tests are identified
separately because this phase does not implement Batch2/3.
"""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time

from . import (phase03_schema, phase04_reference, phase05_broker,
               phase06_finwire, phase07_customer, phase08_facts,
               phase09_market_history)
from .common import (APPENDIX_DIR, ROOT, Checks, Fail, banner, container,
                     container_running, docker, mariadb, may_replace,
                     run_appendix, run_sql_text, staging_volume,
                     volume_exists, warehouse_volume)

NUMBER = 10
TITLE = "historical load and audit"
DESCRIPTION = "rebuild, load Batch1, publish PCR 1 and audit"
LOADERS = (phase04_reference, phase05_broker, phase06_finwire,
           phase07_customer, phase08_facts, phase09_market_history)
# What each loader reads that an earlier loader writes (Table 4.3). Phase 6
# needs Industry and StatusType; Phase 7 needs DimBroker and TaxRate; Phase 8
# needs the securities, companies, customers and accounts; Phase 9 needs only
# FINWIRE. So FINWIRE runs beside DimBroker and the customers, and market
# history beside the trade facts.
DEPENDS = {4: (), 5: (4,), 6: (4,), 7: (5,), 8: (6, 7), 9: (6,)}
RESULTS = Path(ROOT) / "results"

# Only these specific global tests require all three batches. In particular,
# Audit table batches and DimCompany/DimSecurity batches still apply now.
FUTURE_GLOBAL = {
    "DimAccount batches", "DimCustomer batches", "DImessages batches",
    "DImessages Phase complete records", "DimTrade batches",
    "FactCashBalances batches", "FactHoldings batches",
    "FactMarketHistory batches", "FactWatches batches", "Prospect batches",
    "DimTrade canceled trades", "DimTrade commission alerts", "DimTrade charge alerts",
}
VALIDATION_ROWS = """
    SELECT MessageSource, MessageText, MessageData FROM DImessages
    WHERE MessageType='Validation' AND BatchID=1
    ORDER BY MessageSource, MessageText, MessageData
"""


def _validation_sql():
    return (Path(APPENDIX_DIR) / "tpcdi_validation.sql").read_text(encoding="utf-8")


@contextmanager
def _run_lock(scale):
    """Prevent two local orchestrators from rebuilding the same warehouse."""
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f".phase10-sf{scale}.lock"
    try:
        path.mkdir()
    except FileExistsError:
        raise Fail(f"Phase 10 lock exists: {path}. If its process crashed, "
                   "confirm no run is active before removing this empty directory.")
    try:
        yield
    finally:
        path.rmdir()


def publish_checkpoint(ctr):
    """Atomically publish validation/PCR 1 exactly once after successful ETL.

    A CHECK-constrained temporary table is a SQL assertion. Any failed guard
    or validation statement aborts the client and rolls back the transaction.
    GET_LOCK serializes cooperating publishers in the same server session.
    """
    run_sql_text(ctr, """
        SET SESSION sql_mode='PIPES_AS_CONCAT';
        CREATE TEMPORARY TABLE p10_guard (ok INT NOT NULL CHECK (ok=1));
        INSERT INTO p10_guard VALUES (GET_LOCK('tpcdi.phase10.checkpoint',0));
        START TRANSACTION;
        INSERT INTO p10_guard SELECT
            (SELECT COUNT(*) FROM DImessages WHERE MessageType='PCR')=1
            AND (SELECT COUNT(*) FROM DImessages WHERE BatchID=0 AND MessageType='PCR')=1
            AND (SELECT COUNT(*) FROM DImessages WHERE BatchID=0 AND MessageType='Validation' AND MessageData='0')=24
            AND (SELECT COUNT(*) FROM DImessages WHERE BatchID=0)=25
            AND (SELECT MAX(BatchID) FROM DImessages)=1
            AND NOT EXISTS (SELECT 1 FROM DImessages WHERE BatchID=1
                            AND MessageType IN ('Validation','PCR'));
    """ + _validation_sql() + """
        INSERT INTO p10_guard SELECT
            (SELECT COUNT(*) FROM DImessages WHERE BatchID=1 AND MessageType='PCR')=1
            AND (SELECT COUNT(*) FROM DImessages WHERE BatchID=1 AND MessageType='Validation')=24;
        COMMIT;
        DO RELEASE_LOCK('tpcdi.phase10.checkpoint');
    """)


def audit_scope(rows):
    """Separate applicable and deferred rows without changing any result."""
    historical, deferred = [], []
    for row in rows:
        if len(row) != 4 or row[1] not in ('NULL', '0', '1', '2', '3'):
            raise Fail(f"Unexpected audit result: {row!r}")
        target = deferred if row[1] in ('2', '3') or (
            row[1] == 'NULL' and row[0] in FUTURE_GLOBAL) else historical
        target.append(row)
    return historical, deferred


def check_audit(rows, inner, c, validation_rows=None):
    c.want(bool(rows) and Counter(map(tuple, rows)) == Counter(map(tuple, inner)),
           "faithful and inner-join audit variants agree")
    historical, deferred = audit_scope(rows)
    # Require every static applicable test, not just success of whatever rows
    # happened to be returned. The four dynamic labels end in ': '.
    sql = (Path(APPENDIX_DIR) / "tpcdi_audit.sql").read_text(encoding="utf-8")
    required = {name for name in re.findall(r"(?m)^select '([^']+)'", sql)
                if name not in FUTURE_GLOBAL and not name.endswith(': ')}
    missing = required - {r[0] for r in historical}
    c.want(bool(historical) and not missing,
           "all applicable static audit tests are present", f" -- missing={sorted(missing)}")
    if validation_rows is not None:
        # These appendix results are generated dynamically from the validation
        # messages and cannot be found by looking for literal SELECT labels.
        expected = set()
        for line in validation_rows:
            fields = line.split('\t')
            if len(fields) != 3:
                raise Fail(f"Unexpected validation record: {line!r}")
            source, kind, _ = fields
            if kind == 'Row count':
                expected.add(('Batch row count: ' + source, '1'))
            elif kind == 'Row count joined':
                expected.add(('Batch joined row count: ' + source, '1'))
        actual = {(r[0], r[1]) for r in historical}
        missing_dynamic = expected - actual
        c.want(bool(expected) and not missing_dynamic,
               "all validation-derived audit rows are present",
               f" -- missing={sorted(missing_dynamic)}")
    failed = [r for r in historical if r[2] != 'OK']
    c.want(not failed, f"all {len(historical)} historical audit rows pass")
    for row in failed:
        print("    " + " | ".join(row))
    print(f"  Full audit: {sum(r[2]=='OK' for r in rows)}/{len(rows)} OK; "
          f"{len(deferred)} rows require later batches (results retained).")
    for row in deferred:
        if row[2] != 'OK':
            print("    deferred: " + " | ".join(row[:3]))
    return historical, deferred


def inspect(ctr, c):
    """Read-only checks of checkpoints, their values and both full audits."""
    before = mariadb(ctr, tabs=True, sql="CHECKSUM TABLE DImessages")
    checkpoints = mariadb(ctr, tabs=True, sql="""
        SELECT BatchID, COUNT(*) FROM DImessages WHERE MessageType='PCR'
        GROUP BY BatchID ORDER BY BatchID
    """).strip().splitlines()
    valid_pcr = checkpoints == ['0\t1', '1\t1']
    c.want(valid_pcr, "exactly one PCR each for batches 0 and 1")
    validations = mariadb(ctr, tabs=True, sql="""
        SELECT BatchID, COUNT(*), COUNT(DISTINCT MessageSource, MessageText)
        FROM DImessages WHERE MessageType='Validation' GROUP BY BatchID ORDER BY BatchID
    """).strip().splitlines()
    valid_counts = validations == ['0\t24\t24', '1\t24\t24']
    c.want(valid_counts, "24 unique validation records per checkpoint")
    initial = mariadb(ctr, tabs=True, sql="""
        SELECT COUNT(*) FROM DImessages WHERE BatchID=0 AND MessageType='Validation'
        AND (MessageData IS NULL OR MessageData <> '0')
    """).strip()
    c.want(initial == '0', "initial validation describes an empty warehouse")
    batch = mariadb(ctr, tabs=True, sql="SELECT MAX(BatchID) FROM DImessages").strip()
    c.want(batch == '1', "historical checkpoint has no later batch messages")
    if not (valid_pcr and valid_counts and batch == '1'):
        raise Fail("Historical checkpoint is missing, duplicated or no longer Batch1.")

    saved = mariadb(ctr, tabs=True, sql=VALIDATION_ROWS).strip().splitlines()
    fresh = mariadb(ctr, tabs=True, pipes_as_concat=True, sql="""
        START TRANSACTION;
        DELETE FROM DImessages WHERE BatchID=1 AND MessageType IN ('Validation','PCR');
    """ + _validation_sql() + VALIDATION_ROWS + "; ROLLBACK;").strip().splitlines()
    c.want(Counter(saved) == Counter(fresh), "saved validation values match the current warehouse")
    timing = mariadb(ctr, tabs=True, sql="""
        SELECT p0.MessageDateAndTime, p1.MessageDateAndTime,
               TIMESTAMPDIFF(MICROSECOND,p0.MessageDateAndTime,p1.MessageDateAndTime)/1000000
        FROM DImessages p0 JOIN DImessages p1 ON p1.BatchID=1 AND p1.MessageType='PCR'
        WHERE p0.BatchID=0 AND p0.MessageType='PCR'
    """).strip().split('\t')
    c.want(len(timing) == 3 and float(timing[2]) > 0, "PCR timestamps give a positive historical duration")
    rows, error = run_appendix(ctr, 'tpcdi_audit')
    inner, inner_error = run_appendix(ctr, 'tpcdi_audit.innerjoin')
    if error or inner_error:
        raise Fail(f"Audit execution failed: {error or inner_error}")
    historical, deferred = check_audit(rows, inner, c, saved)
    # These three global appendix totals include future batches. Assert the
    # Batch1 values independently, retaining the originals in the full output.
    for attribute, actual in (
        ('T_CanceledTrades', "SELECT COUNT(*) FROM DimTrade WHERE BatchID=1 AND Status='Canceled'"),
        ('T_InvalidCommision', "SELECT COUNT(*) FROM DImessages WHERE BatchID=1 AND MessageType='Alert' AND MessageSource='DimTrade' AND MessageText='Invalid trade commission'"),
        ('T_InvalidCharge', "SELECT COUNT(*) FROM DImessages WHERE BatchID=1 AND MessageType='Alert' AND MessageSource='DimTrade' AND MessageText='Invalid trade fee'"),
    ):
        expected = mariadb(ctr, tabs=True, sql=f"SELECT SUM(Value) FROM Audit WHERE DataSet='DimTrade' AND BatchID=1 AND Attribute='{attribute}'").strip()
        got = mariadb(ctr, tabs=True, sql=actual).strip()
        c.want(expected not in ('', 'NULL') and expected == got, f"Batch1 {attribute} matches Audit")
    phase08_facts.verify_cash_balances(ctr, c)
    after = mariadb(ctr, tabs=True, sql="CHECKSUM TABLE DImessages")
    c.want(before == after, "Phase 10 verification leaves DImessages unchanged")
    return dict(pcr0=timing[0], pcr1=timing[1], historical_seconds=float(timing[2]),
                audit=rows, inner_audit=inner, historical_audit=historical,
                deferred_audit=deferred)


def _run_loaders(scale, seconds):
    """Run Phases 4-9, each as soon as the phases it reads have finished.

    After a failure nothing new starts, phases already running finish, and
    the first failure is raised.
    """
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    modules = {mod.NUMBER: mod for mod in LOADERS}
    done, running, failure = set(), {}, None

    def load(mod):
        banner(mod.NUMBER, mod.DESCRIPTION)
        started = time.perf_counter()
        mod.run(scale, force=True)
        seconds[str(mod.NUMBER)] = time.perf_counter() - started
        print(f"\nPhase {mod.NUMBER} finished in {seconds[str(mod.NUMBER)]:.1f}s", flush=True)

    with ThreadPoolExecutor(max_workers=len(modules)) as pool:
        while len(done) < len(modules):
            if failure is None:
                for number, mod in modules.items():
                    if (number not in done and number not in running.values()
                            and all(d in done for d in DEPENDS[number])):
                        running[pool.submit(load, mod)] = number
            if not running:
                break
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                number = running.pop(future)
                if future.exception() is not None:
                    failure = failure or (number, future.exception())
                else:
                    done.add(number)
    if failure:
        number, exc = failure
        if isinstance(exc, Fail):
            raise Fail(f'Phase {number}: {exc}') from exc
        raise exc


def run(scale, force=False, keep=False, port=None, defer_audit=False, report_path=None, **_opts):
    if force and keep:
        raise Fail('--force and --keep contradict each other.')
    with _run_lock(scale):
        if not volume_exists(staging_volume(scale)):
            raise Fail('Source volume is missing. Run Phase 2 before Phase 10.')
        if volume_exists(warehouse_volume(scale)) and not may_replace(
            f'Historical warehouse at SF={scale}',
            [warehouse_volume(scale), 'all warehouse and staging SQL tables; source volume is preserved'],
            force, keep,
        ):
            print('No measured run performed; existing checkpoints were left unchanged.')
            return
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        path = report_path or RESULTS / f'phase10-sf{scale}-{stamp}.json'
        report = dict(scale=scale, status='running', phase_seconds={})
        try:
            # Initialization does not read source contents. PCR 0 is recorded
            # by Phase 3 on the genuinely empty schema, immediately before ETL.
            phase03_schema.run(scale, force=True, port=port)
            _run_loaders(scale, report['phase_seconds'])
            ctr = container(scale)

            # Prepare Phase 11 indexes before publishing PCR1.
            mariadb(ctr, sql='CREATE INDEX IF NOT EXISTS ix_p11_watch_open '
                             'ON FactWatches(SK_CustomerID,SK_SecurityID,SK_DateID_DateRemoved)')
            mariadb(ctr, sql='CREATE INDEX IF NOT EXISTS ix_p11_cash_account_date '
                             'ON FactCashBalances(SK_AccountID,SK_DateID)')
            mariadb(ctr, sql='CREATE INDEX IF NOT EXISTS idx_dimessages_batch_type '
                             'ON DImessages(BatchID, MessageType)')
            mariadb(ctr, sql='SET GLOBAL innodb_lock_wait_timeout = 300')

            publish_checkpoint(ctr)
            if defer_audit:
                # The combined three-batch run must proceed immediately to
                # incremental processing; the full audit follows Batch3.
                report['status'] = 'historical_loaded_audit_deferred'
                print('Historical checkpoint complete; audit deferred to the combined run.')
                return
            c = Checks()
            report.update(inspect(container(scale), c))
            report.update(passed=c.passed, failed=c.failed)
            if c.failed:
                raise Fail(f'Historical audit rejected the completed load: {c.failed} checks failed.')
            report['status'] = 'historical_pass'
            print(f"Historical load: {report['historical_seconds']:.3f}s from PCR timestamps.")
            print('Historical checks passed; this is not yet a complete three-batch benchmark.')
        except BaseException as exc:
            report.update(status='failed', error=str(exc))
            raise
        finally:
            path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
            print(f'Phase 10 report: {path}')


def verify(scale, c):
    ctr = container(scale)
    if not container_running(ctr):
        c.bad(f'{ctr} is not running')
        return
    try:
        inspect(ctr, c)
    except (Fail, ValueError) as exc:
        c.bad(f'Historical verification could not complete: {exc}')
