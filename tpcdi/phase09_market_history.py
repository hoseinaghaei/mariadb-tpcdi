"""Phase 9 -- FactMarketHistory. Clauses 2.2.2.6 and 4.5.11.

Report: report/phases/phase-09-market-history.md.
One bulk load, then SQL windows over bounded groups of complete securities.
The verifier uses a separate streaming Python algorithm, not the SQL result
as its own expected answer. All monetary arithmetic is exact.
"""
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import os
import subprocess
import tempfile
import time

from .common import (DB, DB_PASSWORD, ROOT, Fail, container, container_running,
                     docker, mariadb, may_replace, read_sql,
                     run_audit_after_validation, run_sql_text, staging_dir)

NUMBER = 9
TITLE = "market history"
DESCRIPTION = "load FactMarketHistory from DailyMarket"
SYMBOLS_PER_CHUNK = 32
MARKET_WORKERS = 4
STAGE_SQL = os.path.join(ROOT, "sql", "di", "phase09_market_stage.sql")
TRANSFORM_SQL = os.path.join(ROOT, "sql", "di", "phase09_market_transform.sql")
AUDIT_TESTS = [
    "FactMarketHistory row count", "FactMarketHistory SK_CompanyID",
    "FactMarketHistory SK_SecurityID", "FactMarketHistory SK_DateID",
    "FactMarketHistory relative dates",
]
# The sixth test, "FactMarketHistory batches", requires batches 1, 2 AND 3.
# Phase 11 owns it. Never change the supplied audit to hide that requirement.
CENT = Decimal("0.01")


def _number(ctr, sql):
    """Unlike common.scalar, a failed query must never become a passing zero."""
    return int(mariadb(ctr, sql=sql, tabs=True).strip())


def _literal(value):
    # Independent of NO_BACKSLASH_ESCAPES and safe for unusual security symbols.
    return "CONVERT(0x" + value.encode("utf-8").hex() + " USING utf8mb4)"


def _chunks(ctr):
    last = None
    while True:
        where = "" if last is None else f"WHERE DM_S_SYMB > {_literal(last)}"
        symbols = mariadb(ctr, tabs=True, sql=f"""SELECT DISTINCT DM_S_SYMB
            FROM tpcdi_stage.p9_market {where}
            ORDER BY DM_S_SYMB LIMIT {SYMBOLS_PER_CHUNK}""").splitlines()
        if not symbols:
            return
        yield symbols
        last = symbols[-1]


def _filter(symbols, column="DM_S_SYMB"):
    return column + " IN (" + ",".join(_literal(s) for s in symbols) + ")"


def _transform_chunks(ctr):
    # Each client processes whole symbols in staging. Join every worker before
    # counting rows or publishing, including when a client fails.
    pending = set()
    completed = 0
    print(f"  transforming market history with {MARKET_WORKERS} workers", flush=True)
    with ThreadPoolExecutor(max_workers=MARKET_WORKERS) as pool:
        for symbols in _chunks(ctr):
            sql = read_sql(TRANSFORM_SQL, symbol_filter=_filter(symbols))
            pending.add(pool.submit(run_sql_text, ctr, sql))
            if len(pending) == MARKET_WORKERS:
                done, pending = wait(pending, return_when=FIRST_COMPLETED)
                for task in done:
                    task.result()
                    completed += 1
                    if completed == 1 or completed % 10 == 0:
                        print(f"  transformed {completed} groups of at most {SYMBOLS_PER_CHUNK} symbols",
                              flush=True)
        for task in pending:
            task.result()


def run(scale, force=False, keep=False, **_opts):
    ctr = container(scale)
    if not container_running(ctr):
        raise Fail(f"{ctr} is not running -- run phase 3 first.")
    for table, phase in (("DimDate", 4), ("Audit", 4), ("DimCompany", 6),
                         ("DimSecurity", 6), ("Financial", 6)):
        if not _number(ctr, f"SELECT COUNT(*) FROM {table}"):
            raise Fail(f"{table} is empty -- run phase {phase} first.")
    if _number(ctr, "SELECT COUNT(*) FROM DImessages WHERE BatchID=0 "
               "AND MessageSource='FactMarketHistory' AND MessageType='Validation' "
               "AND MessageText='Row count' AND MessageData='0'") != 1:
        raise Fail("Missing empty-warehouse market checkpoint. Recreate the schema "
                   "with phase 3, then reload the prerequisites; a baseline cannot "
                   "be measured after loading.")
    source = f"{staging_dir(scale)}/Batch1/DailyMarket.txt"
    if docker("exec", ctr, "test", "-f", source, check=False).returncode:
        raise Fail(f"Missing {source} in {ctr} -- run phases 2 and 3 first.")
    if _number(ctr, "SELECT COUNT(*) FROM FactMarketHistory WHERE BatchID <> 1"):
        raise Fail("Phase 9 cannot replace a warehouse with incremental market "
                   "history. Use a separate historical-load warehouse.")
    existing = _number(ctr, "SELECT COUNT(*) FROM FactMarketHistory")
    if existing and not may_replace(f"market history at SF={scale}",
                                   [f"FactMarketHistory: {existing} rows"],
                                   force, keep):
        return
    started = time.perf_counter()
    print("  staging DailyMarket and historical lookup tables ...", flush=True)
    run_sql_text(ctr, read_sql(STAGE_SQL, staging=f"{staging_dir(scale)}/Batch1"))
    rows = _number(ctr, "SELECT COUNT(*) FROM tpcdi_stage.p9_market")
    expected = _number(ctr, "SELECT COALESCE(SUM(Value),0) FROM Audit "
                       "WHERE DataSet='FactMarketHistory' AND Attribute='DM_RECORDS' "
                       "AND BatchID=1")
    if rows == 0 or rows != expected:
        raise Fail(f"DailyMarket staged {rows} rows, Audit expects {expected}.")
    staged = time.perf_counter()
    print(f"  staged {rows} rows in {staged-started:.1f}s", flush=True)
    _transform_chunks(ctr)
    loaded = _number(ctr, "SELECT COUNT(*) FROM tpcdi_stage.p9_result")
    if loaded != rows:
        raise Fail(f"Historical lookups lost rows: {rows} staged, {loaded} resolved. "
                   "The existing FactMarketHistory was not replaced.")
    transformed = time.perf_counter()
    # The extra index is physical only (Clause 3.1.1), useful for verification
    # and later incremental loads. DDL is outside the publication transaction.
    mariadb(ctr, sql="CREATE INDEX IF NOT EXISTS ix_p9_security_date "
                    "ON FactMarketHistory(SK_SecurityID, SK_DateID)")
    run_sql_text(ctr, """
        START TRANSACTION;
        DELETE FROM FactMarketHistory WHERE BatchID=1;
        DELETE FROM DImessages WHERE MessageSource='FactMarketHistory' AND BatchID=1;
        INSERT INTO FactMarketHistory SELECT * FROM tpcdi_stage.p9_result;
        INSERT INTO DImessages SELECT * FROM tpcdi_stage.p9_alerts;
        INSERT INTO DImessages SELECT CURRENT_TIMESTAMP(3), 1, 'FactMarketHistory',
            'Inserted rows', 'Status', CAST(COUNT(*) AS CHAR) FROM tpcdi_stage.p9_result;
        COMMIT;
    """)
    finished = time.perf_counter()
    alerts = _number(ctr, "SELECT COUNT(*) FROM tpcdi_stage.p9_alerts")
    print(f"  FactMarketHistory: {loaded} rows, {alerts} no-earnings alerts")
    print(f"  Phase 9 timings: stage={staged-started:.2f}s, "
          f"transform={transformed-staged:.2f}s, publish={finished-transformed:.2f}s, "
          f"total={finished-started:.2f}s", flush=True)


@contextmanager
def _stream(command):
    """Bounded stdout; stderr goes to a temporary file to avoid pipe deadlock."""
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as err:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=err,
                                text=True, encoding="utf-8")
        try:
            yield proc.stdout
            proc.stdout.close()
            code = proc.wait()
            if code:
                err.seek(0)
                raise Fail(f"stream command failed ({code}): {err.read(1500)}")
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.terminate()
                proc.wait()


def _query_command(ctr, sql):
    return ["docker", "exec", ctr, "mariadb", "-uroot", f"-p{DB_PASSWORD}",
            "--quick", "--batch", "--skip-column-names", DB, "-e", sql]


def _fingerprint(fields):
    """Order-independent multiset fingerprint of canonical source fields."""
    day, symbol, close, high, low, volume = fields
    value = "|".join((day, symbol, str(Decimal(close).quantize(CENT)),
                      str(Decimal(high).quantize(CENT)),
                      str(Decimal(low).quantize(CENT)), str(int(volume))))
    return int.from_bytes(hashlib.sha256(value.encode("utf-8")).digest(), "big")


class RollingPrices:
    """Independent O(n) deque oracle, bounded by one calendar year per symbol."""
    def __init__(self):
        self.symbol = None
        self.highs, self.lows = deque(), deque()

    def add(self, symbol, day, high, low):
        if symbol != self.symbol:
            self.symbol = symbol
            self.highs.clear()
            self.lows.clear()
        try:
            cutoff = day.replace(year=day.year-1)
        except ValueError:  # 29 February -> 28 February in the preceding year
            cutoff = day.replace(year=day.year-1, day=28)
        for queue in (self.highs, self.lows):
            while queue and queue[0][0] <= cutoff:
                queue.popleft()
        # Strict inequalities retain the EARLIEST equal price.
        while self.highs and self.highs[-1][1] < high:
            self.highs.pop()
        while self.lows and self.lows[-1][1] > low:
            self.lows.pop()
        self.highs.append((day, high))
        self.lows.append((day, low))
        return self.highs[0], self.lows[0]


def _financial(ctr, symbols):
    """Only companies belonging to this bounded symbol group, from real DW rows."""
    sql = f"""SELECT c.CompanyID, f.FI_YEAR*4+f.FI_QTR, f.FI_BASIC_EPS
        FROM Financial f JOIN DimCompany c ON c.SK_CompanyID=f.SK_CompanyID
        WHERE c.CompanyID IN (
            SELECT DISTINCT dc.CompanyID FROM DimSecurity s
            JOIN DimCompany dc ON dc.SK_CompanyID=s.SK_CompanyID
            WHERE {_filter(symbols, 's.Symbol')})"""
    values = {}
    for line in mariadb(ctr, sql=sql, tabs=True).splitlines():
        company, quarter, eps = line.split("\t")
        key = company, int(quarter)
        if key in values:
            raise Fail(f"Duplicate Financial quarter for company {company}: {quarter}")
        values[key] = Decimal(eps)
    return values


def verify_values(ctr):
    """Exhaustive oracle against source staging and original dimension/earnings rows.

    Returns mismatch counts, expected alerts, source fingerprint, row count.
    SQL joins only select facts and date labels; Python derives every metric.
    """
    errors, alerts = Counter(), Counter()
    fingerprint = count = 0
    for symbols in _chunks(ctr):
        earnings = _financial(ctr, symbols)
        oracle = RollingPrices()
        sql = f"""SELECT m.DM_DATE, m.DM_S_SYMB, m.DM_CLOSE, m.DM_HIGH,
            m.DM_LOW, m.DM_VOL, s.SK_SecurityID, s.SK_CompanyID, c.CompanyID,
            s.Dividend, d.SK_DateID,
            f.SK_SecurityID, f.SK_CompanyID, f.SK_DateID, f.PERatio, f.Yield,
            f.FiftyTwoWeekHigh, hd.DateValue, f.FiftyTwoWeekLow, ld.DateValue,
            f.ClosePrice, f.DayHigh, f.DayLow, f.Volume, f.BatchID
            FROM tpcdi_stage.p9_market m
            LEFT JOIN DimSecurity s ON s.Symbol=m.DM_S_SYMB
             AND s.EffectiveDate <= m.DM_DATE AND m.DM_DATE < s.EndDate
            LEFT JOIN DimCompany c ON c.SK_CompanyID=s.SK_CompanyID
            LEFT JOIN DimDate d ON d.DateValue=m.DM_DATE
            LEFT JOIN FactMarketHistory f ON f.SK_SecurityID=s.SK_SecurityID
             AND f.SK_DateID=d.SK_DateID AND f.BatchID=1
            LEFT JOIN DimDate hd ON hd.SK_DateID=f.SK_FiftyTwoWeekHighDate
            LEFT JOIN DimDate ld ON ld.SK_DateID=f.SK_FiftyTwoWeekLowDate
            WHERE {_filter(symbols, 'm.DM_S_SYMB')}
            ORDER BY m.DM_S_SYMB, m.DM_DATE"""
        with _stream(_query_command(ctr, sql)) as stream:
            for line in stream:
                r = line.rstrip("\r\n").split("\t")
                count += 1
                fingerprint += _fingerprint(r[:6])
                day = date.fromisoformat(r[0])
                close, high, low = map(Decimal, r[2:5])
                (highday, highvalue), (lowday, lowvalue) = oracle.add(r[1], day, high, low)
                if "NULL" in r[6:11]:
                    errors["dimension lookups"] += 1
                    continue
                q = day.year*4 + (day.month-1)//3 + 1
                eps = sum((earnings.get((r[8], q-i), Decimal(0)) for i in range(1, 5)))
                pe = None if eps == 0 else (close/eps).quantize(CENT, ROUND_HALF_UP)
                if pe is None:
                    alerts[r[1]] += 1
                yield_pct = (100*Decimal(r[9])/close).quantize(CENT, ROUND_HALF_UP)
                expected = [r[6], r[7], r[10], pe, yield_pct, highvalue,
                            highday.isoformat(), lowvalue, lowday.isoformat(),
                            close, high, low, r[5], "1"]
                labels = ["security key", "company key", "date key", "P/E", "yield",
                          "year high", "high date", "year low", "low date", "close",
                          "day high", "day low", "volume", "batch"]
                for label, want, got in zip(labels, expected, r[11:]):
                    actual = None if got == "NULL" else Decimal(got) if isinstance(want, Decimal) else got
                    if actual != want:
                        errors[label] += 1
    return errors, alerts, fingerprint, count


def verify(scale, c):
    ctr = container(scale)
    if not container_running(ctr):
        c.bad(f"{ctr} is not running -- run phase 9 first")
        return
    try:
        staged = _number(ctr, "SELECT COUNT(*) FROM tpcdi_stage.p9_market")
        total = _number(ctr, "SELECT COUNT(*) FROM FactMarketHistory WHERE BatchID=1")
        expected = _number(ctr, "SELECT COALESCE(SUM(Value),0) FROM Audit "
                           "WHERE DataSet='FactMarketHistory' AND Attribute='DM_RECORDS' AND BatchID=1")
        c.want(total == staged == expected and total > 0,
               f"market row counts: warehouse={total}, staging={staged}, Audit={expected}")
        print("  checking every price, date, historical key, P/E and yield ...", flush=True)
        errors, alerts, staged_hash, checked = verify_values(ctr)
        c.want(checked == total, f"oracle examined {checked} rows exactly once")
        for label in ("dimension lookups", "security key", "company key", "date key", "P/E",
                      "yield", "year high", "high date", "year low", "low date", "close",
                      "day high", "day low", "volume", "batch"):
            c.want(not errors[label], f"independent oracle: {label}",
                   f" -- {errors[label]} mismatches")
        source_hash = source_rows = 0
        with _stream(["docker", "exec", ctr, "cat",
                      f"{staging_dir(scale)}/Batch1/DailyMarket.txt"]) as stream:
            for line in stream:
                source_hash += _fingerprint(line.rstrip("\r\n").split("|"))
                source_rows += 1
        c.want(source_rows == checked and source_hash == staged_hash,
               "all six staged source fields match the original file (multiset SHA-256)")
        actual = Counter()
        for line in mariadb(ctr, tabs=True, sql="""SELECT MessageData, COUNT(*) FROM DImessages
            WHERE MessageSource='FactMarketHistory' AND MessageType='Alert'
            AND MessageText='No earnings for company' AND BatchID=1 GROUP BY MessageData""").splitlines():
            message, n = line.split("\t")
            actual[message] = int(n)
        alert_total = _number(ctr, "SELECT COUNT(*) FROM DImessages WHERE "
                              "MessageSource='FactMarketHistory' AND MessageType='Alert' AND BatchID=1")
        c.want(actual == Counter({"DM_S_SYMB = "+s: n for s, n in alerts.items()})
               and alert_total == sum(alerts.values()),
               f"one exact no-earnings alert per applicable source row ({sum(alerts.values())})")
        status = mariadb(ctr, tabs=True, sql="SELECT MessageData FROM DImessages "
                         "WHERE MessageSource='FactMarketHistory' AND BatchID=1 "
                         "AND MessageType='Status' AND MessageText='Inserted rows'").splitlines()
        c.want(status == [str(total)], "one status message records the published row count")
        c.want(_number(ctr, "SELECT COUNT(*) FROM FactMarketHistory WHERE BatchID<>1") == 0,
               "historical load contains only batch 1")
        before = mariadb(ctr, tabs=True, sql="CHECKSUM TABLE DImessages")
        rows, err = run_audit_after_validation(ctr)
        after = mariadb(ctr, tabs=True, sql="CHECKSUM TABLE DImessages")
        c.want(before == after, "audit verification leaves DImessages unchanged")
        if err:
            c.bad(f"TPC audit failed: {err}")
            return
        for name in AUDIT_TESTS:
            relevant = [r for r in rows if len(r) >= 3 and r[0] == name and r[1] in ("1", "NULL")]
            c.want(bool(relevant) and all(r[2] == "OK" for r in relevant), name + " (historical)")
        print("  TPC's 'FactMarketHistory batches' requires batches 2/3 (Phase 11).")
    except (Fail, ValueError) as exc:
        c.bad(f"market verification could not complete: {exc}")
