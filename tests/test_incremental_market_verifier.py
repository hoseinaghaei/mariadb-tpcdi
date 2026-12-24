"""Regression checks for the independent incremental market verifier."""
from contextlib import nullcontext
import unittest
from unittest.mock import patch

from tpcdi.common import Fail
from tpcdi.phase11_verify_market import evaluate_ratios, verify


class RatioTests(unittest.TestCase):
    def test_detect_repeated_issuer_error(self):
        self.assertEqual(evaluate_ratios(["100\t5.00\t10", "100\t10.00\t10"]), (2, 1))

    def test_null_zero_and_negative(self):
        rows = ["1\tNULL\t0", "1\tNULL\tNULL", "1\t-0.13\t-8",
                "1\t0.13\t8", "1\t0\tNULL", "1\tNULL\t8"]
        self.assertEqual(evaluate_ratios(rows), (6, 2))

    def test_reject_incomplete_or_incorrect_ratios(self):
        windows = ["A\t2020-01-01\t10\t2\t2\t10\t2020-01-01\t2\t2020-01-01\t1"]
        for ratios in ([], ["100\t5\t10"]):
            with self.subTest(ratios=ratios), patch(
                "tpcdi.phase11_verify_market._stream",
                side_effect=[nullcontext(windows), nullcontext(ratios)]
            ), self.assertRaisesRegex(Fail, "P/E verification"):
                verify("fixture")


class SourceTests(unittest.TestCase):
    def test_isolated_staging_selection(self):
        import subprocess
        import sys
        subprocess.run([sys.executable, "-B", "-c", """
from tpcdi.phase13_trial import PHASES, db, select_trial
from tpcdi import phase11_preflight
select_trial(3, 'new', 'clean')
for module in [*PHASES, phase11_preflight]:
    if hasattr(module, 'staging_volume'):
        assert module.staging_volume(3) == 'tpcdi-staging-sf3-clean'
assert db.staging_volume(3) == 'tpcdi-staging-sf3'
"""], check=True)

    def test_bad_suffix(self):
        from tpcdi.phase13_trial import source_volume
        for bad in ("", "a:/data", "../source"):
            with self.assertRaises(ValueError):
                source_volume(3, bad)

    def test_bad_incremental_input_stops_before_history(self):
        from tpcdi import phase13_evidence as evidence
        from tpcdi.phase11_preflight import inspect_rows

        def inspect_file(scale, batch, name):
            if batch == 2 and name == "Trade.txt":
                row = "\0" * 96 + "U|123" + "|x" * 14
                inspect_rows([row], name)

        with patch.object(evidence.sys, "addaudithook"), patch.object(evidence, "protect"), \
                patch("tpcdi.phase11_preflight.inspect_file", side_effect=inspect_file), \
                patch("tpcdi.phase10_historical.run") as historical, \
                patch("tpcdi.phase11_incremental.run") as incremental:
            with self.assertRaisesRegex(Fail, "invalid CDC flag"):
                evidence.workload(3, "fixture")
            historical.assert_not_called()
            incremental.assert_not_called()
