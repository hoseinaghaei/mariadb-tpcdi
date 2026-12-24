"""Regression cases for collecting independent preflight failures together."""
from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.diagnostics import check_inputs


class InputChecks(unittest.TestCase):
    def test_multiple_failures_and_dependent_checks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Batch2").mkdir()
            (root / "Batch2/Trade.txt").write_text("\0" * 96 + "U|123" + "|x" * 14)
            result = check_inputs.screen(root, 3)
        self.assertFalse(result["passed"])
        self.assertTrue(any("invalid CDC" in item for item in result["findings"]))
        self.assertTrue(any("skipped" in item for item in result["findings"]))
        self.assertTrue(any("CustomerMgmt" in item for item in result["findings"]))

    def test_customer_minimum_fails_even_with_clean_incremental_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "digen_report.txt").write_text(
                "Scale Factor: 8\nEnd Time: done\n" +
                "".join(f"TotalRecords for Batch{i}: 10\n" for i in (1, 2, 3)))
            with patch.object(check_inputs, "incremental_rows", return_value=1), \
                    patch.object(check_inputs, "check_dob", return_value={"agrees": True}), \
                    patch.object(check_inputs, "customer_days", return_value={
                        "meets_minimum": False, "distinct_days": 17431, "audit_minimum": 17432}), \
                    patch.object(check_inputs, "securities", return_value=Counter(A=1)), \
                    patch.object(check_inputs, "check_watches", return_value={"missing_rows": 0}):
                result = check_inputs.screen(root, 8)
        self.assertEqual(len(result["findings"]), 1)
        self.assertIn("17431 customer-days", result["findings"][0])
