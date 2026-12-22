"""Phase 9 regression tests. Standard library only.

python -m unittest discover -s tests -v
Set TPCDI_INTEGRATION=1 to also run the isolated MariaDB tests (Docker needed).
The integration container is uniquely named and removed after the tests.
"""
from datetime import date, timedelta
from decimal import Decimal
import io
import os
from pathlib import Path
import random
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch
import uuid

from tpcdi import phase09_market_history as p9
from tpcdi.phase03_schema import _record_initial_validation
from tpcdi.common import (ROOT, Fail, docker, mariadb, run_sql_text,
                          wait_for_server)


class ParallelMarketTests(unittest.TestCase):
    def test_four_clients_and_no_duplicate_groups(self):
        barrier = Barrier(4, timeout=5)
        groups = [[str(i)] for i in range(8)]
        with patch.object(p9, "_chunks", return_value=groups), patch.object(
                p9, "run_sql_text", side_effect=lambda ctr, sql: barrier.wait()) as client:
            p9._transform_chunks("fixture")
        self.assertCountEqual([c.args[1] for c in client.call_args_list],
                              [p9.read_sql(p9.TRANSFORM_SQL, symbol_filter=p9._filter(g)) for g in groups])

    def test_worker_failure_blocks_publication(self):
        with patch.object(p9, "container_running", return_value=True), patch.object(
                p9, "_number", side_effect=[1]*6 + [0, 0, 4, 4]), patch.object(
                p9, "docker") as docker_mock, patch.object(p9, "_chunks", return_value=[["A"]]), patch.object(
                p9, "run_sql_text", side_effect=[None, Fail("worker failed")]) as client, patch.object(
                p9, "mariadb") as publish:
            docker_mock.return_value.returncode = 0
            with self.assertRaisesRegex(Fail, "worker failed"):
                p9.run(3)
            publish.assert_not_called()
            self.assertEqual(client.call_count, 2)


class RollingOracleTests(unittest.TestCase):
    def test_against_brute_force_including_leap_years_and_ties(self):
        rng = random.Random(9)
        oracle = p9.RollingPrices()
        for symbol in ("A", "B"):
            history = []
            for offset in range(1200):
                if rng.randrange(4) == 0:
                    continue
                day = date(2018, 1, 1) + timedelta(days=offset)
                high, low = Decimal(rng.randrange(10, 15)), Decimal(rng.randrange(1, 5))
                history.append((day, high, low))
                try:
                    cutoff = day.replace(year=day.year-1)
                except ValueError:
                    cutoff = date(day.year-1, 2, 28)
                window = [row for row in history if row[0] > cutoff]
                h = max(row[1] for row in window)
                l = min(row[2] for row in window)
                want = ((min(row[0] for row in window if row[1] == h), h),
                        (min(row[0] for row in window if row[2] == l), l))
                self.assertEqual(oracle.add(symbol, day, high, low), want)

    def test_fingerprint_preserves_fields_but_normalizes_numbers(self):
        a = ["2020-01-01", "TEST", "10.0", "11.00", "09", "00100"]
        b = ["2020-01-01", "TEST", "10.00", "11", "9.00", "100"]
        self.assertEqual(p9._fingerprint(a), p9._fingerprint(b))
        b[-1] = "101"
        self.assertNotEqual(p9._fingerprint(a), p9._fingerprint(b))

    def test_windows_stream_reconfiguration_preserves_lf(self):
        sink = io.BytesIO()
        stream = io.TextIOWrapper(sink, encoding="utf-8", newline="\r\n")
        stream.reconfigure(encoding="utf-8", newline="\n")
        stream.write("company\t0000000000\n")
        stream.flush()
        self.assertEqual(sink.getvalue(), b"company\t0000000000\n")
        stream.detach()


@unittest.skipUnless(os.environ.get("TPCDI_INTEGRATION") == "1",
                     "set TPCDI_INTEGRATION=1 to test MariaDB")
class MarketIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctr = "tpcdi-phase9-test-" + uuid.uuid4().hex[:10]
        cls.temp = tempfile.TemporaryDirectory(prefix="tpcdi-phase9-")
        cls.folder = Path(cls.temp.name)
        (cls.folder / "sf3" / "Batch1").mkdir(parents=True)
        cls.file = cls.folder / "sf3" / "Batch1" / "DailyMarket.txt"
        try:
            docker("run", "-d", "--name", cls.ctr, "-e", "MARIADB_ROOT_PASSWORD=tpcdi",
                   "-e", "MARIADB_DATABASE=tpcdi", "-v", f"{cls.folder}/sf3:/staging/sf3:ro",
                   "mariadb:11.4", "--secure-file-priv=/staging")
            wait_for_server(cls.ctr)
            mariadb(cls.ctr, sql_file=os.path.join(ROOT, "sql", "di", "01_schema.sql"))
            _record_initial_validation(cls.ctr)
            cls._fixture()
            with patch.object(p9, "container", return_value=cls.ctr), patch.object(p9, "SYMBOLS_PER_CHUNK", 1):
                p9.run(3)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        docker("stop", "-t", "10", cls.ctr, check=False)
        docker("rm", "-v", cls.ctr, check=False)
        cls.temp.cleanup()

    @classmethod
    def _fixture(cls):
        rows = []
        entries = [("2019-02-28", 100, 1), ("2019-03-01", 90, 2),
                   ("2019-07-01", 90, 2), ("2020-01-01", 60, 4),
                   ("2020-02-28", 60, 4), ("2020-02-29", 70, 3),
                   ("2020-03-01", 80, 3), ("2020-04-01", 85, 3),
                   ("2020-07-01", 60, 4), ("2021-02-28", 60, 4),
                   ("2021-03-01", 60, 4)]
        for day, high, low in entries:
            rows.append(f"{day}|TEST|50.00|{high}.00|{low}.00|100")
        for symbol in ("NONE", "ZERO", "NEG", "SPARSE"):
            rows.append(f"2020-02-29|{symbol}|50.00|51.00|49.00|200")
        rows.append("2020-02-29|BIG|999999.99|999999.99|0.01|999999999999")
        cls.original = "\r\n".join(reversed(rows)) + "\r\n"  # unordered input
        cls.file.write_bytes(cls.original.encode())
        days = sorted({row.split("|")[0] for row in rows})
        sql = []
        for n, day in enumerate(days, 1):
            sql.append(f"""INSERT INTO DimDate VALUES ({n},'{day}','fixture',2020,'2020',
                20201,'Q1',202001,'Jan',202001,'week',1,'Monday',2020,'2020',20201,'Q1',0)""")
        for sk, company, start, end in [(101, 1, "1900-01-01", "2020-01-01"),
                                       (102, 1, "2020-01-01", "9999-12-31")]+[
                                           (100+i, i, "1900-01-01", "9999-12-31") for i in range(3, 8)]:
            sql.append(f"""INSERT INTO DimCompany
                (SK_CompanyID,CompanyID,Status,Name,Industry,CEO,Description,PostalCode,City,StateProv,
                 IsCurrent,BatchID,EffectiveDate,EndDate)
                VALUES ({sk},{company},'Active','Company{company}','fixture','CEO','fixture','12345','City','State',
                        {int(end == '9999-12-31')},1,'{start}','{end}')""")
        securities = [(11, "TEST", 101, 2, "1900-01-01", "2020-01-01"),
                      (12, "TEST", 102, 4, "2020-01-01", "9999-12-31")]
        securities += [(i+10, s, i+100, 0, "1900-01-01", "9999-12-31")
                       for i, s in enumerate(("NONE", "ZERO", "NEG", "SPARSE", "BIG"), 3)]
        for sk, sym, company, dividend, start, end in securities:
            sql.append(f"""INSERT INTO DimSecurity VALUES ({sk},'{sym}','COMMON','Active',
                '{sym}','NYSE',{company},1000,'1900-01-01','1900-01-01',{dividend},
                {int(end == '9999-12-31')},1,'{start}','{end}')""")
        quarters = [(101, 2019, q, q) for q in range(1, 5)] + [(102, 2020, 1, 50)]
        quarters += [(104, 2019, 4, 0), (105, 2019, 4, -2),
                     (106, 2018, 4, 100), (106, 2019, 2, 2), (107, 2019, 4, 100)]
        for sk, year, q, eps in quarters:
            sql.append(f"""INSERT INTO Financial VALUES ({sk},{year},{q},'{year}-{(q-1)*3+1:02d}-01',
                100,100,{eps},{eps},1,1,1,1,100,100)""")
        sql.append(f"""INSERT INTO Audit (DataSet,BatchID,Attribute,Value)
            VALUES ('FactMarketHistory',1,'DM_RECORDS',{len(rows)})""")
        run_sql_text(cls.ctr, ";\n".join(sql)+";")

    def test_01_exact_boundaries_ties_and_historical_keys(self):
        data = mariadb(self.ctr, tabs=True, sql="""SELECT d.DateValue,f.SK_SecurityID,
            f.SK_CompanyID,f.FiftyTwoWeekHigh,h.DateValue,f.FiftyTwoWeekLow,l.DateValue,
            f.PERatio,f.Yield FROM FactMarketHistory f
            JOIN DimSecurity s USING(SK_SecurityID) JOIN DimDate d USING(SK_DateID)
            JOIN DimDate h ON h.SK_DateID=f.SK_FiftyTwoWeekHighDate
            JOIN DimDate l ON l.SK_DateID=f.SK_FiftyTwoWeekLowDate
            WHERE s.Symbol='TEST' ORDER BY d.DateValue""")
        rows = {r[0]: r[1:] for r in (line.split("\t") for line in data.splitlines())}
        self.assertEqual(rows["2020-02-28"],
                         ["12","102","90.00","2019-03-01","2.00","2019-03-01","5.00","8.00"])
        self.assertEqual(rows["2020-02-29"], rows["2020-02-28"])
        self.assertEqual(rows["2020-03-01"][2:6], ["90.00","2019-07-01","2.00","2019-07-01"])
        self.assertEqual(rows["2020-04-01"][-2], "0.85")
        self.assertEqual(rows["2020-07-01"][2:6], ["85.00","2020-04-01","3.00","2020-02-29"])
        self.assertEqual(rows["2021-02-28"][4:6], ["3.00","2020-02-29"])
        self.assertEqual(rows["2021-03-01"][4:6], ["3.00","2020-04-01"])

    def test_02_earnings_and_decimal_extremes(self):
        rows = mariadb(self.ctr, tabs=True, sql="""SELECT s.Symbol,f.PERatio FROM
            FactMarketHistory f JOIN DimSecurity s USING(SK_SecurityID)
            WHERE s.Symbol <> 'TEST' ORDER BY s.Symbol""").splitlines()
        self.assertEqual(rows, ["BIG\t10000.00", "NEG\t-25.00", "NONE\tNULL",
                                "SPARSE\t25.00", "ZERO\tNULL"])
        errors, alerts, _, count = p9.verify_values(self.ctr)
        self.assertFalse(errors)
        self.assertEqual(alerts, {"NONE":1, "ZERO":1, "TEST":2})
        self.assertEqual(count, 16)

    def test_03_negative_test_rejects_corrupt_high_date(self):
        before = mariadb(self.ctr, tabs=True, sql="CHECKSUM TABLE FactMarketHistory")
        # Alter precisely one high date without altering its high value.
        old = mariadb(self.ctr, tabs=True, sql="""SELECT SK_DateID,SK_FiftyTwoWeekHighDate
            FROM FactMarketHistory WHERE SK_SecurityID=12 ORDER BY SK_DateID LIMIT 1""").strip().split("\t")
        try:
            mariadb(self.ctr, sql=f"UPDATE FactMarketHistory SET SK_FiftyTwoWeekHighDate=SK_DateID "
                    f"WHERE SK_SecurityID=12 AND SK_DateID={old[0]}")
            errors, _, _, _ = p9.verify_values(self.ctr)
            self.assertEqual(errors["high date"], 1)
        finally:
            mariadb(self.ctr, sql=f"UPDATE FactMarketHistory SET SK_FiftyTwoWeekHighDate={old[1]} "
                    f"WHERE SK_SecurityID=12 AND SK_DateID={old[0]}")
        self.assertEqual(before, mariadb(self.ctr, tabs=True, sql="CHECKSUM TABLE FactMarketHistory"))

    def test_04_keep_and_lf_rerun_are_idempotent(self):
        before = mariadb(self.ctr, tabs=True, sql="CHECKSUM TABLE FactMarketHistory,DImessages")
        with patch.object(p9, "container", return_value=self.ctr):
            p9.run(3, keep=True)
            self.assertEqual(before, mariadb(self.ctr, tabs=True,
                                             sql="CHECKSUM TABLE FactMarketHistory,DImessages"))
            self.file.write_bytes(self.original.replace("\r\n", "\n").encode())
            p9.run(3, force=True)
        self.assertFalse(p9.verify_values(self.ctr)[0])
        self.assertEqual(p9._number(self.ctr, "SELECT COUNT(*) FROM FactMarketHistory"), 16)
        self.assertEqual(p9._number(self.ctr, "SELECT COUNT(*) FROM DImessages"), 30)

    def test_05_failed_load_preserves_published_result(self):
        before = mariadb(self.ctr, tabs=True, sql="CHECKSUM TABLE FactMarketHistory,DImessages")
        # A duplicate symbol/day must fail rather than silently duplicate facts.
        self.file.write_bytes((self.original + self.original.splitlines()[0]+"\r\n").encode())
        try:
            with patch.object(p9, "container", return_value=self.ctr):
                with self.assertRaises(Fail):
                    p9.run(3, force=True)
            self.assertEqual(before, mariadb(self.ctr, tabs=True,
                                             sql="CHECKSUM TABLE FactMarketHistory,DImessages"))
        finally:
            self.file.write_bytes(self.original.encode())

    def test_06_unresolved_security_preserves_published_result(self):
        before = mariadb(self.ctr, tabs=True, sql="CHECKSUM TABLE FactMarketHistory,DImessages")
        self.file.write_bytes(self.original.replace("|NONE|", "|UNKNOWN|").encode())
        try:
            with patch.object(p9, "container", return_value=self.ctr):
                with self.assertRaisesRegex(Fail, "Historical lookups lost rows"):
                    p9.run(3, force=True)
            self.assertEqual(before, mariadb(self.ctr, tabs=True,
                                             sql="CHECKSUM TABLE FactMarketHistory,DImessages"))
        finally:
            self.file.write_bytes(self.original.encode())

    def test_07_initial_checkpoint_is_real_and_cannot_be_retrofitted(self):
        self.assertEqual(p9._number(self.ctr, "SELECT COUNT(*) FROM DImessages WHERE BatchID=0"), 25)
        self.assertEqual(p9._number(self.ctr, "SELECT COUNT(*) FROM DImessages WHERE BatchID=0 "
                                   "AND MessageType='Validation' AND CAST(MessageData AS SIGNED)=0"), 24)
        with self.assertRaisesRegex(Fail, "empty warehouse"):
            _record_initial_validation(self.ctr)


if __name__ == "__main__":
    unittest.main()
