"""No Docker daemon, credentials or generated data required."""
import csv
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from tpcdi import phase13_evidence as e, phase11_incremental as p11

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
        self.original = {}
        for batch in (2, 3):
            data = [[str(x) for x in row] for row in self.audit]
            if batch == 2:
                for row in data:
                    if row[1] == "3":
                        row[2] = "future"
            with patch.object(p11, "run_appendix", return_value=(data, None)), patch("builtins.print"):
                self.original[f"batch{batch}"] = p11._audit("fixture", e.db.Checks(), batch)
        self.status = "pass"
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
            e.save(folder / "phase11-report.json", dict(
                scale=3, status="failed" if self.etl_exit else self.status, audits=self.original,
                execution_error="SQL error" if self.etl_exit else None, timings={}))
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
        self.assertTrue(result["audit"]["original_available"])
        for key in ("batch2", "batch3"):
            self.assertEqual(result["audit"][key]["status"], "PASS")
        self.assertEqual(result["visibility"]["visibility_1"], dict(messages=44, executions=2))
        self.assertEqual(result["validation"]["0"], 24)
        self.assertEqual(result["batches"][1]["denominator_seconds"], "1800")
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(e.replay(self.folder), e.read(self.folder / "measurement.json"))

    def test_original_mismatches_survive_verification_and_export(self):
        for key in ("batch2", "batch3"):
            with self.subTest(key=key):
                original = self.original[key]
                check = next(r for r in original["checks"] if r["applicable"])
                check.update(actual="bad", status="FAIL")
                original.update(status="FAIL", failed_checks=1, passed_checks=original["total_checks"]-1)
                self.status = "audit_mismatches"
                result = self.attempt()
                self.assertEqual(result["execution"], "completed")
                self.assertEqual(result["audit"]["outcome"], "mismatch")
                self.assertIn(check["name"], result["audit"][key]["failures"][0])
                self.assertIsNone(result["tpc_di_rps"])
                self.assertEqual(result["diagnostic_rps"], 316)
                self.assertEqual(result["batches"][1]["throughput"], "10")
                self.assertEqual(e.replay(self.folder), result)
                check.update(actual="OK", status="PASS")
                original.update(status="PASS", failed_checks=0, passed_checks=original["total_checks"])
        path = self.root / "compare.csv"
        e.export_csv(path, self.root)
        with path.open() as stream:
            records = list(csv.DictReader(stream))
        self.assertEqual(sorted(r["batch2_failed"] for r in records), ["0", "1"])
        for r in records:
            self.assertEqual((r["execution"], r["audit"], r["diagnostic_rps"], r["provisional_rps"]),
                             ("completed", "mismatch", "316", ""))

    def test_mismatch_and_disqualified_update(self):
        self.audit[0] = (*self.audit[0][:2], "Mismatch", "cause")
        result = self.attempt()
        self.assertEqual(result["diagnostic_rps"], 316)
        self.pcr[-1] = (3, stamp(3711))
        result = self.attempt()
        self.assertIsNone(result.get("diagnostic_rps"))
        self.assertIsNone(result["tpc_di_rps"])
        self.assertIn("3600-second", " ".join(result["errors"]))

    def test_worker_routes_reports_and_reuses_preflight(self):
        with patch.object(e.sys, "addaudithook"), patch.object(e, "protect"), \
                patch("tpcdi.phase11_preflight.inspect_file", return_value=7), \
                patch("tpcdi.phase10_historical.run") as history, patch.object(p11, "run") as updates:
            e.workload(3, self.root)
        self.assertEqual(history.call_args.kwargs["report_path"], self.root / "phase10-report.json")
        self.assertEqual(updates.call_args.kwargs["report_path"], self.root / "phase11-report.json")
        self.assertEqual(updates.call_args.kwargs["preflight_counts"][3]["Trade.txt"], 7)

    def test_capture_replay_checks_original_rows_and_export(self):
        self.attempt()
        raw = (self.folder / "audit.tsv").read_bytes()
        with patch("subprocess.run", return_value=CompletedProcess([], 0, raw, b"")) as client:
            report = p11._audit("fixture", e.db.Checks(), 3,
                                lambda ctr: e.capture_final(self.folder, ctr))
        client.assert_called_once()
        self.assertEqual(report, self.original["batch3"])
        meta = e.read(self.folder / "metadata.json")
        meta["queries"]["audit"] = e.read(self.folder / "audit-client.json")
        e.save(self.folder / "metadata.json", meta)
        result = e.replay(self.folder)
        self.assertEqual(result["audit"]["origin"], e.ORIGINAL_FINAL)
        e.save(self.folder / "measurement.json", result)
        self.assertEqual(result["tpc_di_rps"], 316)
        path = self.root / "summary.csv"
        e.export_csv(path, self.root)
        with path.open() as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual(row["audit_origin"], e.ORIGINAL_FINAL)
        self.assertEqual(row["verification_audit"], "")
        (self.folder / "audit.tsv").write_bytes(raw.replace(b"test description", b"changed", 1))
        self.assertEqual(e.replay(self.folder)["classification"], "invalid")

    def test_original_client_error_preserves_partial_output(self):
        raw = b"example\tNULL\tOK\tdesc\r\n"
        with patch("subprocess.run", return_value=CompletedProcess([], 7, raw, b"")):
            with self.assertRaisesRegex(e.db.Fail, "exited 7"):
                p11._audit("fixture", e.db.Checks(), 3, lambda ctr: e.capture_final(self.root, ctr))
        self.assertEqual((self.root / "audit.tsv").read_bytes(), raw)
        self.assertEqual(e.read(self.root / "audit-client.json")["exit_code"], 7)

    def test_missing_original_check(self):
        self.original["batch2"]["checks"] = []
        self.invalid()
        self.assertEqual(e.replay(self.folder)["audit"]["outcome"], "incomplete")

    def test_legacy_replay(self):
        self.attempt()
        m = e.read(self.folder / "metadata.json")
        del m["phase11_report"]
        e.save(self.folder / "metadata.json", m)
        (self.folder / "phase11-report.json").unlink()
        result = e.replay(self.folder)
        self.assertFalse(result["audit"]["original_available"])
        self.assertEqual(result["tpc_di_rps"], 316)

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
        failed = e.replay(first)
        self.assertIn("SQL error", failed["errors"])
        self.assertIsNone(failed.get("diagnostic_rps"))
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
        self.assertEqual(result["classification"], "invalid")
        e.save(self.folder / "expected.json", dict(self.specs, checks=[]))
        result = e.replay(self.folder)
        self.assertEqual(result["audit"]["coverage"], "unknown")
        self.assertEqual(result["classification"], "invalid")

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
        self.assertEqual(sorted(r["provisional_rps"] for r in records), ["", ""])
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
        self.assertIn("verify_trial", self.logged.call_args.args[2])
        self.assertEqual(self.client.call_count, len(e.QUERIES))
        self.protect.assert_not_called()

    def test_preflight_report_corruption_aborts(self):
        self.proc.return_value.stdout = REPORT.replace("1054000", "999").encode()
        folder, result = e.run(3, False, [], self.root)
        self.assertEqual((folder / "digen_report.txt").read_bytes(), self.proc.return_value.stdout)
        self.assertEqual(result["execution"], "not started")
        self.logged.assert_not_called()

    @patch("benchmark_di.preflight")
    def test_no_second_audit_even_after_client_failure(self, preflight):
        for code in (0, 7):
            self.client.reset_mock()
            def worker(folder, *args):
                if args[0] == "-c" and "workload" in args[1]:
                    e.save(folder / "audit-client.json",
                           dict(origin=e.ORIGINAL_FINAL, exit_code=code, stderr=""))
                    return code
                return 0
            self.logged.side_effect = worker
            folder, result = e.run(3, False, [], self.root)
            self.assertEqual(result["audit"]["exit_code"], code)
            self.assertEqual([c.args[2] for c in self.client.call_args_list],
                             [key for key in e.QUERIES if key != "audit"])

    @patch("benchmark_di.preflight")
    def test_one_worker_and_verification_after_failure(self, preflight):
        self.logged.side_effect = [0, 7, 1]
        folder, result = e.run(3, False, [], self.root)
        self.assertEqual(result["execution"], "failed")
        self.assertEqual(e.read(folder / "metadata.json")["etl_exit"], 7)
        self.assertEqual((folder / "digen_report.txt").read_bytes(), self.proc.return_value.stdout)
        self.assertEqual([c.args[1] for c in self.logged.call_args_list],
                         ["verify_di.py", "-c", "-c"])
        self.assertEqual(self.client.call_args_list[0].args[2], "audit")
        preflight.assert_called_once_with(3)
