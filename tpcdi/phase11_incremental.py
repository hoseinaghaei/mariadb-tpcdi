"""TPC-DI Batch2 and Batch3 incremental updates with independent visibility.

Each batch is one transaction, including its validation records and PCR.
Batch staging is separate from the warehouse and can be rebuilt safely.
"""
from collections import Counter
from contextlib import contextmanager
from datetime import date
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from .common import (APPENDIX_DIR, DB, DB_PASSWORD, ROOT, Checks, Fail,
                     PIPELINE_VERBS, _first_verb, container, container_running,
                     docker, mariadb, read_sql,
                     run_appendix, run_sql_text, staging_dir)
from .phase10_historical import _run_lock, audit_scope
from .phase09_market_history import SYMBOLS_PER_CHUNK, _literal
from .phase11_stage import stage_batch

NUMBER = 11
TITLE = 'incremental updates'
DESCRIPTION = 'apply Batch2 and Batch3 and run visibility and audit queries'
SQL_DIR = Path(ROOT) / 'sql' / 'di'
STEPS = ('phase11_prospect.sql', 'phase11_customer.sql', 'phase11_account.sql',
         'phase11_trade.sql', 'phase11_cash_holdings.sql', 'phase11_watches.sql',
         'phase11_market.sql', '11_prospect_iscustomer.sql')


def batch_date(ctr, scale, batch):
    raw = docker('exec', ctr, 'cat', f'{staging_dir(scale)}/Batch{batch}/BatchDate.txt').stdout.strip()
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise Fail(f'Batch{batch} has invalid BatchDate.txt: {raw!r}') from exc


def _appendix(name):
    return (Path(APPENDIX_DIR) / f'{name}.sql').read_text(encoding='utf-8')


def _indexes(ctr):
    # Physical indexes are outside the batch transaction. Avoid scans that
    # grow with historical fact-table size for each incremental natural key.
    mariadb(ctr, sql='CREATE INDEX IF NOT EXISTS ix_p11_watch_open '
                     'ON FactWatches(SK_CustomerID,SK_SecurityID,SK_DateID_DateRemoved)')
    mariadb(ctr, sql='CREATE INDEX IF NOT EXISTS ix_p11_cash_account_date '
                     'ON FactCashBalances(SK_AccountID,SK_DateID)')


class Visibility:
    """Appendix C in separate MariaDB sessions throughout both updates."""
    def __init__(self, ctr, interval=60):
        self.ctr, self.interval = ctr, interval
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.starts = []
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _query(self, name):
        started = time.monotonic()
        self.starts.append((name, started))
        # INSERT ... SELECT at the server's default REPEATABLE READ can take
        # shared locks on source tables, blocking the loader's transaction.
        # READ COMMITTED supplies a committed snapshot without those locks.
        profile = _profile_enabled()
        query_started = time.perf_counter()
        try:
            run_sql_text(self.ctr, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;\n"
                         "SET SESSION sql_mode='PIPES_AS_CONCAT';\n" + _appendix(name))
        finally:
            if profile:
                print(f'PHASE11_PROFILE visibility={name} '
                      f'seconds={time.perf_counter() - query_started:.6f}', flush=True)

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


def _market_symbol_chunks(ctr, batch):
    symbols = mariadb(ctr, tabs=True, sql=f"""
        SELECT DISTINCT DM_S_SYMB FROM tpcdi_stage.p11_b{batch}_dailymarket
        ORDER BY DM_S_SYMB
    """).splitlines()
    if not symbols:
        raise Fail(f'Batch{batch} has no DailyMarket symbols to update')
    return [symbols[i:i + SYMBOLS_PER_CHUNK]
            for i in range(0, len(symbols), SYMBOLS_PER_CHUNK)]


def _market_symbol_filter(symbols):
    return 'm.Symbol IN (' + ','.join(_literal(symbol) for symbol in symbols) + ')'


def _batch_statements(ctr, batch, day, profile):
    for name in STEPS:
        if name != 'phase11_market.sql':
            if profile:
                for line, statement in _profile_source_statements(name, batch, day):
                    yield name, line, statement, None
            else:
                yield name, None, read_sql(str(SQL_DIR / name), batch=str(batch),
                                           batchdate=day), None
            continue

        market = _profile_source_statements(name, batch, day)
        window_index = next(i for i, (_, statement) in enumerate(market)
                            if 'CREATE TEMPORARY TABLE p11_market_new_windows' in statement)
        insert_index = next(i for i, (_, statement) in enumerate(market)
                            if 'INSERT INTO FactMarketHistory' in statement)
        groups_started = time.perf_counter()
        chunks = _market_symbol_chunks(ctr, batch)
        if profile:
            print(f'PHASE11_PROFILE batch={batch} step=market_symbol_groups '
                  f'seconds={time.perf_counter() - groups_started:.6f} '
                  f'symbols={sum(map(len, chunks))} groups={len(chunks)}', flush=True)

        for line, statement in market[:window_index]:
            yield name, line if profile else None, statement, None

        for chunk_number, symbols in enumerate(chunks, 1):
            chunk_label = (chunk_number, len(chunks))
            chunk_market = _profile_source_statements(
                name, batch, day, market_filter=_market_symbol_filter(symbols))
            chunk_window_index = next(i for i, (_, statement) in enumerate(chunk_market)
                                      if 'CREATE TEMPORARY TABLE p11_market_new_windows' in statement)
            chunk_insert_index = next(i for i, (_, statement) in enumerate(chunk_market)
                                      if 'INSERT INTO FactMarketHistory' in statement)
            window_line = chunk_market[chunk_window_index][0]
            yield name, window_line if profile else None, \
                'DROP TEMPORARY TABLE IF EXISTS p11_market_new_windows;', chunk_label
            for line, statement in chunk_market[chunk_window_index:chunk_insert_index + 1]:
                yield name, line if profile else None, statement, chunk_label

        for line, statement in market[insert_index + 1:]:
            yield name, line if profile else None, statement, None


def _prepare_sql(batch, statements):
    parts = ["SET SESSION sql_mode='PIPES_AS_CONCAT';", 'START TRANSACTION;']
    parts += [statement for _, _, statement, _ in statements]
    # The Appendix derives its batch from max(DImessages.BatchID). All changes
    # and the checkpoint commit together; disconnect on error rolls them back.
    parts.append("INSERT INTO DImessages VALUES (NOW(3),%d,'Phase11','Updates applied','Status',NULL);" % batch)
    return '\n'.join(parts)


def _sql_statements(sql):
    """Split a SQL script at statement terminators outside strings and comments."""
    statements = []
    start = 0
    statement_line = None
    line = 1
    quote = None
    line_comment = False
    block_comment = False
    i = 0
    while i < len(sql):
        char = sql[i]
        following = sql[i + 1] if i + 1 < len(sql) else ''
        if line_comment:
            if char == '\n':
                line_comment = False
                line += 1
            i += 1
            continue
        if block_comment:
            if char == '*' and following == '/':
                block_comment = False
                i += 2
                continue
            if char == '\n':
                line += 1
            i += 1
            continue
        if quote:
            if char == '\n':
                line += 1
            if char == '\\' and quote != '`' and following:
                if following == '\n':
                    line += 1
                i += 2
                continue
            if char == quote:
                if following == quote:
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if char == '\n':
            line += 1
            i += 1
            continue
        if char.isspace():
            i += 1
            continue
        if char == '-' and following == '-' and (
                i + 2 == len(sql) or sql[i + 2].isspace()):
            line_comment = True
            i += 2
            continue
        if char == '#':
            line_comment = True
            i += 1
            continue
        if char == '/' and following == '*':
            block_comment = True
            i += 2
            continue
        if statement_line is None:
            statement_line = line
        if char in ("'", '"', '`'):
            quote = char
        elif char == ';':
            statement = sql[start:i + 1].strip()
            if statement:
                statements.append((statement_line, statement))
            start = i + 1
            statement_line = None
        i += 1
    remainder = sql[start:].strip()
    if remainder:
        statements.append((statement_line or line, remainder))
    return statements


def _profile_source_statements(name, batch, day, market_filter='1=1'):
    path = SQL_DIR / name
    sql = path.read_text(encoding='utf-8')
    sql = (sql.replace('__BATCH__', str(batch))
           .replace('__BATCHDATE__', day)
           .replace('__MARKET_SYMBOL_FILTER__', market_filter))
    return [(line, statement) for line, statement in _sql_statements(sql)
            if _first_verb(statement) in PIPELINE_VERBS]


def _read_profile_marker(proc, marker, errors, batch):
    while True:
        line = proc.stdout.readline()
        if not line:
            proc.wait()
            errors.seek(0)
            raise Fail(f'Batch{batch} profiling stopped before {marker}: {errors.read(2000)}')
        if line.strip() == marker:
            return


def _profile_statement(proc, statement, marker, errors, batch):
    statement = statement.rstrip()
    if not statement.endswith(';'):
        statement += '\n;'
    proc.stdin.write(statement + f"\nSELECT '{marker}';\n")
    proc.stdin.flush()
    _read_profile_marker(proc, marker, errors, batch)


def _profile_enabled():
    return os.environ.get('TPCDI_PROFILE_PHASE11') == '1'


def _finish_sql(batch):
    return _appendix('tpcdi_validation') + f"""
        CREATE TEMPORARY TABLE p11_checkpoint_guard (ok INT NOT NULL CHECK(ok=1));
        INSERT INTO p11_checkpoint_guard SELECT
          (SELECT COUNT(*) FROM DImessages WHERE BatchID={batch} AND MessageType='Validation')=24
          AND (SELECT COUNT(*) FROM DImessages WHERE BatchID={batch} AND MessageType='PCR')=1;
        COMMIT;
    """


def apply_batch(ctr, scale, batch, visibility):
    profile = _profile_enabled()
    expected = [f'{i}\t1' for i in range(batch)]
    if _checkpoint_state(ctr) != expected:
        raise Fail(f'Batch{batch} requires exactly one PCR for batches 0 through {batch-1}')
    day = batch_date(ctr, scale, batch)
    print(f'\nStaging Batch{batch} ({day}) ...', flush=True)
    stage_batch(ctr, scale, batch, profile=profile)
    statements = list(_batch_statements(ctr, batch, day, profile))
    sql = _prepare_sql(batch, statements) if not profile else ''
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8') as errors:
        proc = subprocess.Popen(['docker','exec','-i',ctr,'mariadb','-uroot',f'-p{DB_PASSWORD}',
                                 DB,'-N','-B','--unbuffered'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=errors, text=True, encoding='utf-8')
        try:
            if profile:
                setup = "SET SESSION sql_mode='PIPES_AS_CONCAT';\nSTART TRANSACTION;"
                started = time.perf_counter()
                _profile_statement(proc, setup, f'P11_SETUP_{batch}', errors, batch)
                print(f'PHASE11_PROFILE batch={batch} step=transaction_setup '
                      f'seconds={time.perf_counter() - started:.6f}', flush=True)
                statement_number = 0
                for name, source_line, statement, chunk in statements:
                    statement_number += 1
                    marker = f'P11_SQL_{batch}_{statement_number}'
                    started = time.perf_counter()
                    _profile_statement(proc, statement, marker, errors, batch)
                    chunk_info = f' chunk={chunk[0]}/{chunk[1]}' if chunk else ''
                    print(f'PHASE11_PROFILE batch={batch} file={name} line={source_line}'
                          f'{chunk_info} seconds={time.perf_counter() - started:.6f}',
                          flush=True)
                proc.stdin.write("SELECT 'P11_READY';\n")
                proc.stdin.flush()
                _read_profile_marker(proc, 'P11_READY', errors, batch)
            else:
                proc.stdin.write(sql + "\nSELECT 'P11_READY';\n")
                proc.stdin.flush()
                marker = proc.stdout.readline().strip()
                if marker != 'P11_READY':
                    proc.wait()
                    errors.seek(0)
                    raise Fail(f'Batch{batch} transformation failed: {errors.read(2000)}')
            visibility.ready.wait()
            visibility.check()
            finish_sql = _finish_sql(batch)
            if profile:
                started = time.perf_counter()
                _profile_statement(proc, finish_sql, 'P11_COMMITTED', errors, batch)
                print(f'PHASE11_PROFILE batch={batch} step=validation_pcr_commit '
                      f'seconds={time.perf_counter() - started:.6f}', flush=True)
            else:
                proc.stdin.write(finish_sql + "\nSELECT 'P11_COMMITTED';\n")
                proc.stdin.flush()
                marker = proc.stdout.readline().strip()
                if marker != 'P11_COMMITTED':
                    proc.wait()
                    errors.seek(0)
                    raise Fail(f'Batch{batch} checkpoint failed: {errors.read(2000)}')
            proc.stdin.close()
            if proc.wait():
                errors.seek(0)
                raise Fail(f'Batch{batch} SQL client failed: {errors.read(2000)}')
            print(f'Batch{batch}: committed updates, validation and PCR.', flush=True)
        finally:
            if proc.poll() is None:
                proc.stdin.close()
                proc.wait()
            proc.stdout.close()


def _audit(ctr, c, completed):
    rows, err = run_appendix(ctr, 'tpcdi_audit')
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
    print(f'  full audit: {sum(len(r)>2 and r[2]=="OK" for r in rows)}/{len(rows)} OK')
    for r in rows:
        if len(r) < 3 or r[2] != 'OK':
            print('  AUDIT: ' + ' | '.join(r))
    return rows


def run(scale, force=False, keep=False, **_opts):
    ctr = container(scale)
    if not container_running(ctr):
        raise Fail(f'{ctr} is not running; complete Phase 10 first')
    with _run_lock(scale):
        if _checkpoint_state(ctr) != ['0\t1','1\t1']:
            raise Fail('Phase 11 requires a complete Batch1 and no Batch2/3 PCR; rebuild Phase 10 to retry')
        profile = _profile_enabled()
        started = time.perf_counter()
        _indexes(ctr)
        if profile:
            print(f'PHASE11_PROFILE step=prepare_indexes seconds={time.perf_counter() - started:.6f}',
                  flush=True)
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
            apply_batch(ctr, scale, 2, visibility)
            c = Checks()
            started = time.perf_counter()
            _audit(ctr, c, 2)
            if profile:
                print(f'PHASE11_PROFILE batch=2 step=intermediate_audit '
                      f'seconds={time.perf_counter() - started:.6f}', flush=True)
            if c.failed:
                raise Fail('Batch2 audit failed; Batch3 was not applied')
            apply_batch(ctr, scale, 3, visibility)
        finally:
            visibility.finish()
        c = Checks()
        _audit(ctr, c, 3)
        if c.failed:
            raise Fail('Full TPC audit failed after Batch3')
        print('Phase 11 completed: all three batches pass the full TPC audit.')


def verify(scale, c):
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
               f'{checked} incremental market rows match source and independent windows ({errors} mismatches)')
    except (Fail, ValueError) as exc:
        c.bad(f'incremental market verification failed: {exc}')
    _audit(ctr, c, 3)
