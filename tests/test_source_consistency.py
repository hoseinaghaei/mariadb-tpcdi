"""Small synthetic source fixtures, no DIGen or database required."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from scripts.diagnostics.check_source_consistency import (
    calendar_cutoff, check_dob, check_watches, dob_counts, inspect_source, securities,
)


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_reject_log_from_other_scale(self):
        (self.root / "digen_report.txt").write_text("Scale Factor: 6\n")
        log = self.root / "generator.log"
        log.write_text('Set project main scale factor from -notSet- to 7000.0\n'
                       'generating 8/16 "Customer" update: 432/433\n')
        with self.assertRaisesRegex(ValueError, "scale"):
            inspect_source(self.root, log)

    def test_strict_calendar_bounds(self):
        day = date(2017, 7, 9)
        dates = [date(1917, 7, 8), date(1917, 7, 9), day, date(2017, 7, 10)]
        self.assertEqual(dob_counts(dates, day, calendar_cutoff(day)),
                         {"C_DOB_TO": 1, "C_DOB_TY": 1})
        self.assertEqual(calendar_cutoff(date(2000, 2, 29)), date(1900, 2, 28))

    def test_zero_offset_matches_audit_but_never_overrides_calendar(self):
        (self.root / "BatchDate.txt").write_text("2017-07-09\n")
        row = [""] * 33
        row[10] = "1917-10-01"
        (self.root / "Customer.txt").write_text("|".join(row) + "\n")
        (self.root / "Customer_audit.csv").write_text(
            "DimCustomer,3,,C_DOB_TO,1,\nDimCustomer,3,,C_DOB_TY,0,\n")
        result = check_dob(self.root, 3, 433)
        self.assertFalse(result["agrees"])
        self.assertEqual(result["fixed_days_only"]["C_DOB_TO"], 0)
        self.assertEqual(result["offset_zero_model"]["counts"], result["audit_counts"])
        self.assertEqual(result["offset_zero_model"]["day"], "2018-09-13")
        self.assertNotIn("offset_zero_model", check_dob(self.root, 3))

    def test_reject_duplicate_audit(self):
        (self.root / "WatchHistory.txt").write_text("5|ABC|2017-01-01|ACTV\n")
        (self.root / "WatchHistory_audit.csv").write_text("FactWatches,1,,WH_RECORDS,1,\n" * 2)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            check_watches(self.root, 1, {"ABC"})

    def test_watch_event_counts_in_both_layouts(self):
        for batch, prefix in [(1, ""), (2, "I|1|")]:
            (self.root / "WatchHistory.txt").write_text("".join(
                prefix + f"5|{symbol}|2017-07-08|ACTV\n" for symbol in ["ABC", "DEF", "DEF"]))
            (self.root / "WatchHistory_audit.csv").write_text(f"FactWatches,{batch},,WH_RECORDS,3,\n")
            self.assertEqual(check_watches(self.root, batch, {"ABC"})["missing"],
                             [dict(symbol="DEF", action="ACTV", rows=2)])
            self.assertEqual(check_watches(self.root, batch, {"ABC", "DEF"})["missing_rows"], 0)

    def test_missing_finwire_does_not_count_as_missing_symbols(self):
        with self.assertRaisesRegex(ValueError, "203"):
            securities(self.root)

    def test_finwire_versions_and_quarter_check(self):
        for i in range(203):
            name = f"FINWIRE{1967+i//4}Q{1+i%4}"
            (self.root / name).write_bytes(b"20170101-000000SECABC            OTHER\n")
            (self.root / (name + "_audit.csv")).write_text("DimSecurity,1,,FW_SEC,1,\n")
        self.assertEqual(securities(self.root), {"ABC": 203})
        (self.root / "FINWIRE2017Q3").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "SEC count mismatch"):
            securities(self.root)
