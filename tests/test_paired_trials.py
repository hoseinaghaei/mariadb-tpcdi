"""Offline safeguards for paired coursework observations."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.diagnostics import paired_trials as series


class SeriesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(series, "replay",
                                       side_effect=lambda f: series.read(f/"measurement.json")))
        for i, sf in enumerate((5, 8, 3, 4, 4, 3, 8, 5)):
            repeat = 1 + i // 4
            folder = self.root / f"sf{sf}-{repeat}"
            folder.mkdir()
            start = datetime(2026, 12, 19, tzinfo=timezone.utc) + timedelta(hours=i)
            meta = dict.fromkeys(series.ENVIRONMENT, "same")
            meta.update(trial=f"phase-e{repeat}", scale=sf, source_volume=f"source{sf}",
                        warehouse_volume=folder.name, collect_only=False,
                        started=start.isoformat(), ended=(start+timedelta(minutes=55)).isoformat(),
                        resources=dict(errors=0, container_samples=1, max_memory_peak_bytes=123),
                        source_kib=42, warehouse_kib=123)
            result = dict(run_id=folder.name, scale=sf, execution="completed", verify_exit=0,
                          errors=[], classification="provisional", tpc_di_rps=100+i,
                          audit=dict(status="verified", coverage="complete", expected=7, ok=7),
                          visibility={f"visibility_{j}": {"executions": 2} for j in (1, 2)},
                          batches=[dict(batch_id=j, raw_elapsed_seconds="25", source_rows=1800,
                                        denominator_seconds="25" if j==1 else "1800",
                                        throughput="72" if j==1 else "1") for j in (1,2,3)])
            (folder/"measurement.json").write_text(json.dumps(result))
            (folder/"metadata.json").write_text(json.dumps(meta))
            (folder/"digen_report.txt").write_text(str(sf))

    def change(self, file, **changes):
        path = self.root/"sf3-2"/file
        path.write_text(json.dumps(series.read(path) | changes))

    def test_paired_rows_preserve_repetitions_and_floor(self):
        rows = series.paired_rows(self.root)
        self.assertEqual(len(rows), 8)
        self.assertEqual([r["provisional_rps"] for r in rows[:2]], [102,105])
        self.assertEqual(rows[0]["fraction_of_largest_selected"], 3/8)
        self.assertEqual(rows[0]["b2_raw_rps"], 72)
        self.assertEqual(rows[0]["b2_scored_rps"], 1)

    def test_explicit_partial_series(self):
        rows = series.paired_rows(self.root, [3, 4, 5])
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["fraction_of_largest_selected"], 0.6)
        with self.assertRaisesRegex(ValueError, "two measurements"):
            series.paired_rows(self.root, [3, 9])

    def test_missing_pair(self):
        self.change("metadata.json", trial="phase-d")
        with self.assertRaisesRegex(ValueError, "two measurements"):
            series.paired_rows(self.root)

    def test_unverified_coverage(self):
        self.change("measurement.json", audit={"status": "unconfirmed"})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            series.paired_rows(self.root)

    def test_different_input(self):
        (self.root/"sf3-2/digen_report.txt").write_text("different")
        with self.assertRaisesRegex(ValueError, "changed staging"):
            series.paired_rows(self.root)

    def test_reused_volume(self):
        self.change("metadata.json", warehouse_volume="sf3-1")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            series.paired_rows(self.root)

    def test_overlapping_trials(self):
        self.change("metadata.json", started="2026-12-19T04:30:00+00:00")
        with self.assertRaisesRegex(ValueError, "overlapping"):
            series.paired_rows(self.root)

    def test_environment_change(self):
        self.change("metadata.json", image="different")
        with self.assertRaisesRegex(ValueError, "environment"):
            series.paired_rows(self.root)


class CustomerGrainTests(unittest.TestCase):
    def test_daily_versions_ignore_account_actions(self):
        from io import StringIO
        from scripts.diagnostics.check_customer_days import count_days
        source = StringIO("""<Actions>
          <Action ActionType="NEW" ActionTS="2017-01-02T10:00"><Customer C_ID="1"/></Action>
          <Action ActionType="UPDCUST" ActionTS="2017-01-02T11:00"><Customer C_ID="1"/></Action>
          <Action ActionType="NEW" ActionTS="2017-01-02T10:00"><Customer C_ID="2"/></Action>
          <Action ActionType="ADDACCT" ActionTS="2017-01-03T11:00"><Customer C_ID="1"/></Action>
          <Action ActionType="INACT" ActionTS="2017-01-04T11:00"><Customer C_ID="1"/></Action>
        </Actions>""")
        self.assertEqual(count_days(source), (4, 3))
