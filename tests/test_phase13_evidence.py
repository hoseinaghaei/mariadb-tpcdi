"""No Docker daemon, credentials or generated data required."""
import csv
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from tpcdi import phase13_evidence as e

REPORT = """Scale Factor: 3
DIGen Version: 1.1.0
End Time: 2026-12-17T18:25:11+0000
TotalRecords for Batch3: 36000
TotalRecords for Batch1: 1000000
TotalRecords for Batch2: 18000
TotalRecords all Batches: 1054000 352665.72 records/second
"""


def stamp(seconds):
    return str(datetime(2026, 12, 17) + timedelta(seconds=seconds))


def tsv(rows):
    return "".join("\t".join(map(str, row)) + "\n" for row in rows)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.specs = e.definitions()
        self.report = REPORT
        self.pcr = list(enumerate(map(stamp, (0, 100, 110, 130))))
        self.audit = [(name, "NULL" if batch is None else batch, "OK", "test description")
                      for name, batch in self.specs["checks"]]
        self.audit_exit = self.etl_exit = 0
        self.vis = [(kind, stamp(offset), name, text)
                    for kind, offset in [("Visibility_1", 101), ("Visibility_2", 103),
                                         ("Visibility_1", 131)]
                    for name, text in self.specs[kind.lower()]]
        self.enterContext(patch.object(e, "environment", return_value={}))
        self.acquire = self.enterContext(patch.object(e, "acquire", side_effect=self.fixture))

    def fixture(self, folder, m):
        if self.report is not None:
            (folder / "digen_report.txt").write_bytes(self.report.encode())
        (folder / "pcr.tsv").write_text(tsv(self.pcr))
        (folder / "validation.tsv").write_text(tsv(
            (batch, *pair) for batch in range(4) for pair in self.specs["validation"]))
        (folder / "visibility.tsv").write_text(tsv(self.vis))
        (folder / "audit.tsv").write_text(tsv(self.audit))
        (folder / "execution.log").write_text("worker diagnostics")
        m.update(queries={key: dict(exit_code=0, stderr="") for key in e.QUERIES},
                 source_exit=0, verify_exit=0)
        m["queries"]["audit"]["exit_code"] = self.audit_exit
        if not m["collect_only"]:
            m.update(etl_exit=self.etl_exit, execution="failed" if self.etl_exit else "completed")

    def attempt(self, collect=False):
        self.folder, result = e.run(3, collect, [], self.root)
        return result

    def invalid(self):
        result = self.attempt()
        self.assertEqual(result["classification"], "invalid")
        self.assertIsNone(result["tpc_di_rps"])
        self.assertTrue(result["errors"])

    def test_complete_replay_and_provenance(self):
        result = self.attempt()
        self.assertEqual(result["classification"], "provisional")
        self.assertEqual(result["tpc_di_rps"], 316)
        self.assertEqual(result["audit"]["coverage"], "complete")
        self.assertFalse(result["audit"]["original_available"])
        self.assertEqual(result["visibility"]["visibility_1"], dict(messages=44, executions=2))
        self.assertEqual(result["validation"]["0"], 24)
        self.assertEqual(result["batches"][1]["denominator_seconds"], "1800")
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(e.replay(self.folder), e.read(self.folder / "measurement.json"))

    def test_independent_definitions(self):
        checks = self.specs["checks"]
        self.assertIn(("DImessages validation reports", 0), checks)
        self.assertIn(("Batch joined row count: FactHoldings", 3), checks)
        self.assertIn(("Data visibility row counts: DimTrade", None), checks)
        self.assertNotIn(("DimSecurity row count", 2), checks)
        self.assertEqual(len(checks), len(set(checks)))

    def test_fractional_out_of_order(self):
        self.pcr[0] = (0, stamp(0.000001))
        self.pcr.reverse()
        result = self.attempt()
        self.assertEqual(result["batches"][0]["raw_elapsed_seconds"], "99999999/1000000")
        self.assertEqual(result["tpc_di_rps"], 316)

    def test_pcr_errors(self):
        original = self.pcr
        for self.pcr in (original[1:], original + original[:1], original[:3]+[(3, stamp(108))]):
            self.invalid()

    def test_bad_source(self):
        for self.report in (None, REPORT.replace("Factor: 3", "Factor: 30"),
                            REPORT.replace("1054000", "1054001"),
                            REPORT.replace("records/second", "unknown")):
            self.invalid()

    def test_failed_etl_diagnostics_and_unique_directory(self):
        self.etl_exit = 3
        self.invalid()
        first = self.folder
        self.invalid()
        self.assertNotEqual(first, self.folder)
        self.assertEqual(e.read(first / "metadata.json")["etl_exit"], 3)
        self.assertIn("worker diagnostics", (first / "execution.log").read_text())
        self.assertIn("invalid", (first / "summary.md").read_text())

    def test_audit_process_empty_non_ok(self):
        self.audit_exit = 1
        self.invalid()
        self.audit_exit = 0
        self.audit[0] = ("test", 0, "bad", "cause")
        self.invalid()
        self.audit = []
        self.invalid()

    def test_partial_and_unknown_coverage(self):
        self.audit.pop()
        result = self.attempt()
        self.assertEqual(result["audit"]["coverage"], "mismatch")
        self.assertEqual(result["classification"], "provisional")
        e.save(self.folder / "expected.json", dict(self.specs, checks=[]))
        result = e.replay(self.folder)
        self.assertEqual(result["audit"]["coverage"], "unknown")
        self.assertEqual(result["classification"], "provisional")

    def test_protect_volume_and_stopped_container(self):
        for vol, ctr in [(e.db.warehouse_volume(3), ""), ("", e.db.container(3))]:
            replies = [CompletedProcess([], 0, x) for x in (vol, ctr)]
            with patch.object(e.db, "docker", side_effect=replies), self.assertRaises(e.db.Fail):
                e.protect(3)

    def test_collect_and_csv(self):
        self.assertEqual(self.attempt(True)["execution"], "retrospective")
        self.etl_exit = 1
        self.invalid()
        path = self.root / "summary.csv"
        e.export_csv(path, self.root)
        with path.open() as stream:
            records = list(csv.DictReader(stream))
        self.assertEqual(sorted(r["provisional_rps"] for r in records), ["", "316"])
        self.assertFalse(any(r["accepted_rps"] for r in records))
        with self.assertRaises(FileExistsError):
            e.export_csv(path, self.root)

    def test_visibility_missing_message(self):
        self.vis.pop()
        self.invalid()

    def test_query_retains_bytes_and_status(self):
        proc = CompletedProcess([], 7, b"example\tNULL\tOK\tdesc\r\n", b"error")
        with patch("subprocess.run", return_value=proc) as call:
            self.assertEqual(e.query(self.root, "ctr", "audit"), dict(exit_code=7, stderr="error"))
        self.assertEqual(call.call_args.kwargs["input"], e.appendix_a())
        self.assertEqual((self.root / "audit.tsv").read_bytes(), proc.stdout)


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(e, "environment", return_value={}))
        self.enterContext(patch.object(e, "optional", return_value=None))
        self.enterContext(patch.object(e.db, "docker_ok", return_value=True))
        self.enterContext(patch.object(e.db, "container_running", return_value=True))
        self.volume = self.enterContext(patch.object(e.db, "volume_exists", return_value=True))
        self.protect = self.enterContext(patch.object(e, "protect"))
        self.logged = self.enterContext(patch.object(e, "logged", return_value=0))
        self.client = self.enterContext(patch.object(
            e, "query", return_value=dict(exit_code=0, stderr="")))
        self.proc = self.enterContext(patch("subprocess.run", return_value=CompletedProcess(
            [], 0, REPORT.replace("\n", "\r\n").encode(), b"")))

    def test_existing_warehouse_stops_before_source_or_etl(self):
        self.protect.side_effect = e.db.Fail("Existing warehouse")
        folder, result = e.run(3, False, [], self.root)
        self.assertIn("Existing warehouse", result["errors"])
        self.assertTrue((folder / "summary.md").exists())
        self.logged.assert_not_called()
        self.client.assert_not_called()

    def test_missing_staging_collect_only_read_only(self):
        self.volume.return_value = False
        folder, result = e.run(3, True, [], self.root)
        self.assertEqual(result["classification"], "invalid")
        self.logged.assert_called_once_with(folder, "verify_di.py", "--scale", "3", "--phase", "11")
        self.assertEqual(self.client.call_count, len(e.QUERIES))
        self.protect.assert_not_called()

    def test_preflight_report_corruption_aborts(self):
        self.proc.return_value.stdout = REPORT.replace("1054000", "999").encode()
        folder, result = e.run(3, False, [], self.root)
        self.assertEqual((folder / "digen_report.txt").read_bytes(), self.proc.return_value.stdout)
        self.assertEqual(result["execution"], "not started")
        self.logged.assert_not_called()

    @patch("benchmark_di.preflight")
    def test_one_worker_and_verification_after_failure(self, preflight):
        self.logged.side_effect = [0, 7, 1]
        folder, result = e.run(3, False, [], self.root)
        self.assertEqual(result["execution"], "failed")
        self.assertEqual(e.read(folder / "metadata.json")["etl_exit"], 7)
        self.assertEqual((folder / "digen_report.txt").read_bytes(), self.proc.return_value.stdout)
        self.assertEqual([c.args[1] for c in self.logged.call_args_list],
                         ["verify_di.py", "-c", "verify_di.py"])
        self.assertEqual(self.client.call_args_list[0].args[2], "audit")
        preflight.assert_called_once_with(3)
