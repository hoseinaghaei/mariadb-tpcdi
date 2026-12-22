"""Audit triage tests with no Docker or licensed data."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from diagnose_di import main
from tpcdi import audit_diagnostics as diag
from tpcdi.audit_diagnostic_queries import investigations


def pcr(completed):
    return "".join(f"{i}\t2026-12-20 12:00:0{i}.000\n" for i in range(completed + 1))


def fixture(completed, failures=()):
    _, expected = diag.coverage(diag.definitions(), completed, "")
    raw = "".join(f"{name}\t{'NULL' if batch is None else batch}\t"
                  f"{'Mismatch' if (name, batch) in failures else 'OK'}\tOriginal description\n"
                  for (name, batch), quantity in expected.items() for _ in range(quantity))
    return diag.Evidence("fixture", raw.encode(), pcr(completed), "", client_exit=0)


class ClassificationTests(unittest.TestCase):
    def test_complete_final(self):
        report, _ = diag.analyse(fixture(3))
        self.assertEqual(report["returned"], report["expected"])
        self.assertEqual(report["counts"], {"PASS": report["expected"]})
        self.assertEqual(report["exit_code"], 0)

    def test_intermediate_with_deferred_checks(self):
        failures = [("DimCustomer row count", 3), ("DimCustomer batches", None)]
        report, _ = diag.analyse(fixture(2, failures))
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["counts"]["DEFERRED_FUTURE_BATCH"], 1)
        self.assertEqual(report["counts"]["DEFERRED_GLOBAL_CHECK"], 1)
        self.assertFalse(report["missing"])

    def test_non_future_global_failure_is_applicable(self):
        evidence = fixture(2, [("DimCustomer demographic fields", None), ("DimCustomer row count", 1)])
        report, _ = diag.analyse(evidence)
        self.assertEqual(report["counts"]["APPLICABLE_FAILURE"], 2)
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(report["findings"][0]["status"], "INSUFFICIENT_EVIDENCE")

    def test_final_future_check_is_applicable(self):
        report, _ = diag.analyse(fixture(3, [("DimCustomer batches", None)]))
        self.assertEqual(report["counts"]["APPLICABLE_FAILURE"], 1)

    def test_duplicate_rows_kept(self):
        evidence = fixture(3)
        evidence.raw += evidence.raw.splitlines(keepends=True)[0]
        report, _ = diag.analyse(evidence)
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(sum("DUPLICATE_CHECK" in c["coverage_flags"] for c in report["checks"]), 2)

    def test_missing_expected(self):
        evidence = fixture(3)
        evidence.raw = evidence.raw.split(b"\n", 1)[1]
        report, _ = diag.analyse(evidence)
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(report["missing"][0]["classification"], "MISSING_EXPECTED_CHECK")

    def test_unknown_audit_test(self):
        evidence = fixture(3)
        evidence.raw += b"Unknown test\tNULL\tMismatch\tA new check\n"
        report, _ = diag.analyse(evidence)
        row = report["checks"][-1]
        self.assertEqual(row["classification"], "APPLICABLE_FAILURE")
        self.assertEqual(row["coverage_flags"], ["UNEXPECTED_CHECK"])
        self.assertEqual(row["description"], "A new check")
        self.assertIsNone(row["clause"])

    def test_empty(self):
        report, _ = diag.analyse(diag.Evidence("empty", pcr=pcr(3)))
        self.assertEqual(report["exit_code"], 2)
        self.assertTrue(report["errors"])

    def test_malformed_tsv_preserves_other_rows(self):
        report, _ = diag.analyse(diag.Evidence("bad", b"bad\nNamed\t1\tOK\tOriginal\n", pcr(1)))
        self.assertEqual(report["exit_code"], 2)
        self.assertEqual(report["returned"], 1)

    def test_nonzero_client_even_with_usable_rows(self):
        evidence = fixture(3)
        evidence.client_exit = 1
        report, _ = diag.analyse(evidence)
        self.assertEqual(report["exit_code"], 2)

    def test_known_watch_guard_separate_from_audit(self):
        evidence = fixture(1)
        evidence.watch_guard = True
        report, queries = diag.analyse(evidence)
        self.assertEqual(report["exit_code"], 1)
        self.assertNotIn("APPLICABLE_FAILURE", report["counts"])
        self.assertTrue(any("p11_b2_watchhistory" in sql for sql in queries.values()))

    def test_structured_gate_takes_precedence(self):
        with tempfile.TemporaryDirectory() as root, patch.object(diag, "logged_batch2") as legacy:
            batch = dict(status="FAIL", passed_checks=0, total_checks=1, failed_checks=1,
                         checks=[dict(name="example", applicable=True, status="FAIL")])
            Path(root, "phase11-report.json").write_text(json.dumps({"audits": {"batch2": batch}}))
            gate = diag.load_evidence(Path(root), run=True).claims["logged_batch2_gate"]
            legacy.assert_not_called()
            self.assertEqual(gate["mismatch_rows"][0]["name"], "example")

    def test_original_gate_log_is_separate_from_final_rows(self):
        gate = diag.logged_batch2(
            "  \x1b[31mFAIL\x1b[0m  Batch2: applicable TPC audit rows pass\n"
            "  full audit: 10/12 OK\n"
            "  AUDIT: DimCustomer demographic fields | NULL | Mismatch | Original\n"
            "  AUDIT: DimCustomer batches | NULL | Mismatch | Future\n"
            "  full audit: 20/20 OK\n"
        )
        self.assertEqual(gate["outcome"], "FAIL")
        self.assertEqual(gate["passed"], 10)
        self.assertTrue(gate["mismatch_list_complete"])
        self.assertEqual([r["applicability"] for r in gate["mismatch_rows"]],
                         ["applicable", "future_global"])

    def test_conflicting_definition_is_unconfirmed(self):
        evidence = fixture(3)
        evidence.archived_checks = diag.Counter({("Only in another revision", None): 1})
        report, _ = diag.analyse(evidence)
        self.assertEqual(report["exit_code"], 2)
        self.assertIsNone(report["expected"])


class CheckpointTests(unittest.TestCase):
    def test_inferred(self):
        self.assertEqual(diag.checkpoints(pcr(2))["batch"], 2)

    def test_explicit(self):
        report, _ = diag.analyse(diag.Evidence("manual", fixture(2).raw), manual=2)
        self.assertEqual(report["checkpoint"]["basis"], "manual")
        self.assertEqual(report["exit_code"], 0)

    def test_missing_pcrs_not_inferred_from_audit(self):
        report, _ = diag.analyse(diag.Evidence("missing", fixture(3).raw))
        self.assertIsNone(report["checkpoint"]["batch"])
        self.assertEqual(report["exit_code"], 2)

    def test_invalid_order_or_missing_gap(self):
        for text in (pcr(1) + "3\t2026-12-20 12:00:03\n", pcr(0) + pcr(0),
                     pcr(0) + "1\t2026-12-20 11:59:59\n", "1\t2026-12-20 12:00:01\n"):
            with self.subTest(text=text):
                self.assertIsNotNone(diag.checkpoints(text)["error"])

    def test_manual_conflict(self):
        self.assertIsNone(diag.checkpoints(pcr(1), manual=3)["batch"])


class ProbeTests(unittest.TestCase):
    def test_customer_minimum_and_same_day(self):
        plan = investigations("DimCustomer row count", 1, 2)
        response = iter([b"17432\t17431\n", b"12224\t3472\t1736\t0\n", b"17432\t12224\t17431\t1\t1\n"])
        result, suggestions = plan.collect(lambda _sql: (next(response), 0, None), None)
        self.assertEqual(result["difference"], -1)
        self.assertEqual(result["status"], "DAILY_CONSOLIDATION_EXPLAINS_SHORTFALL")
        sql = next(iter(suggestions.values()))
        self.assertIn("- (SELECT Value", sql)
        self.assertTrue(all(attr in sql for attr in ("C_NEW", "C_INACT", "C_UPDCUST", "C_ID_HIST")))

    def test_exact_strict_and_maximum_comparisons(self):
        for table, op in (("DimAccount", ">"), ("DimCompany", "<="), ("FactHoldings", "=")):
            with self.subTest(table=table):
                plan = investigations(table + " row count", 1, 2)
                result, _ = plan.collect(lambda _sql: (b"10\t10\n", 0, None), None)
                self.assertEqual(result["comparison"], op)
                self.assertEqual(result["comparison_holds_in_probe"], op != ">")

    def test_demographics(self):
        plan = investigations("DimCustomer demographic fields", None, 2)
        outputs = iter([b"10\t9\t1\t2\t0\t1\t1\t1\t0\t1\t0\n", b"0\t1\t1\t0\t1\t0\t1\t0\t0\t1\t0\t0\n"])
        result, suggestions = plan.collect(lambda _sql: (next(outputs), 0, None), None)
        self.assertEqual(result["status"], "DEMOGRAPHIC_JOIN_IMBALANCE")
        self.assertEqual(result["difference"], -1)
        self.assertTrue(any("LIMIT 20" in s for s in suggestions.values()))

    def test_demographic_whitespace_accounts_for_shortfall(self):
        plan = investigations("DimCustomer demographic fields", None, 2)
        outputs = iter([b"10\t8\t2\t2\t0\t0\t0\t0\t0\t0\t0\n",
                        b"0\t2\t2\t0\t0\t0\t0\t0\t0\t2\t0\t0\n"])
        result, _ = plan.collect(lambda _sql: (next(outputs), 0, None), None)
        self.assertEqual(result["status"], "DEMOGRAPHIC_KEY_WHITESPACE_EXPLAINS_SHORTFALL")
        self.assertEqual(result["difference"], -2)

    def test_dob_rule_disagreement(self):
        plan = investigations("DimCustomer age range alerts", 3, 3)
        outputs = iter([b"1\t0\n", b"1\t0\t2017-07-11\t1917-07-11\n", b"35\t0\t0\n"])
        result, _ = plan.collect(lambda _sql: (next(outputs), 0, None), None)
        self.assertEqual(result["status"], "SOURCE_RULE_AUDIT_DISAGREEMENT")

    def test_missing_watch_references(self):
        plan = investigations("FactWatches staging references", None, 1)
        result, _ = plan.collect(lambda _sql: (b"4138\t3000\t1138\t8\t4\t0\n", 0, None), None)
        self.assertEqual(result["status"], "UNRESOLVED_WATCH_REFERENCES")
        self.assertIn("rollback", result["finding"])


class IOTests(unittest.TestCase):
    def test_offline_cli_unique_bundles_and_json(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            audit = path / "audit.tsv"
            raw = fixture(3).raw
            audit.write_bytes(raw)
            output = path / "output"
            args = ["--audit-file", str(audit), "--batch", "3", "--output", str(output), "--verbose"]
            with redirect_stdout(StringIO()), patch.object(diag.subprocess, "run", side_effect=AssertionError):
                self.assertEqual(main(args), 0)
                self.assertEqual(main(args), 0)
            folders = list(output.iterdir())
            self.assertEqual(len(folders), 2)
            for bundle in folders:
                self.assertEqual((bundle / "audit.tsv").read_bytes(), raw)
                self.assertEqual(json.loads((bundle / "diagnostics.json").read_text())["exit_code"], 0)
                self.assertIn("## Check outcomes", (bundle / "summary.md").read_text())
                self.assertIn("Audit table batches", (bundle / "summary.md").read_text())
                self.assertIn("START TRANSACTION READ ONLY", (bundle / "suggested-queries.sql").read_text())
            self.assertEqual(audit.read_bytes(), raw)

    def test_unavailable_warehouse(self):
        with patch.object(diag.subprocess, "run", side_effect=FileNotFoundError):
            evidence, container = diag.read_live(8, "phase-e1")
        self.assertIsNone(container)
        self.assertEqual(diag.analyse(evidence)[0]["exit_code"], 2)

    def test_live_read_only_and_failed_client(self):
        failed = SimpleNamespace(returncode=1, stdout=b"", stderr=b"ERROR 1146 private detail")
        with patch.object(diag.subprocess, "run", return_value=failed) as run:
            _, exit_code, error = diag.live_sql("target", "SELECT 1;")
        self.assertEqual(exit_code, 1)
        self.assertEqual(error, "SQL error 1146")
        self.assertTrue(run.call_args.kwargs["input"].startswith(b"START TRANSACTION READ ONLY;"))
        self.assertIn("--init-command=SET SESSION sql_mode='PIPES_AS_CONCAT'", run.call_args.args[0])

    def test_live_reuse_avoids_full_audit_query(self):
        evidence = fixture(2)
        evidence.warehouse = "tpcdi-mariadb-sf8-phase-e1"
        with patch.object(diag, "live_sql", return_value=(pcr(2).encode(), 0, None)) as query:
            result, container = diag.read_live(8, "phase-e1", evidence)
        self.assertIs(result, evidence)
        self.assertEqual(container, evidence.warehouse)
        query.assert_called_once()

    def test_live_enrichment_refuses_different_pcr(self):
        evidence = fixture(2)
        evidence.warehouse = "tpcdi-mariadb-sf8-phase-e1"
        with patch.object(diag, "live_sql", return_value=(pcr(3).encode(), 0, None)):
            result, container = diag.read_live(8, "phase-e1", evidence)
        self.assertIsNone(container)
        self.assertTrue(result.errors)


if __name__ == "__main__":
    unittest.main()
