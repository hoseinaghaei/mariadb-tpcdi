"""Boundary and audit-counter tests for the source-only DOB diagnostic."""
from datetime import date
import io
import unittest
from contextlib import redirect_stderr
from tempfile import TemporaryDirectory
from pathlib import Path

from scripts.diagnostics.check_customer_age import compare_customer_rows, main, read_audit


def row(dob):
    fields = ['I', '1'] + ['x'] * 31
    fields[10] = dob
    return '|'.join(fields) + '\n'


class CustomerAgeTests(unittest.TestCase):
    def test_strict_boundaries_and_mismatch_are_distinguished(self):
        lines = [row('1917-07-07'), row('1917-07-08'), row('2017-07-08'), row('2017-07-09')]
        result = compare_customer_rows(lines, date(2017, 7, 8), 2, 1)
        self.assertEqual((result['calendar_too_old'], result['calendar_too_young']), (1, 1))
        self.assertFalse(result['counts_agree'])
        self.assertEqual(result['source_rows'], 4)

    def test_audit_values_and_duplicate_rejection(self):
        audit = 'DimCustomer,2,,C_DOB_TO,1,\nDimCustomer,2,,C_DOB_TY,0,\n'
        self.assertEqual(read_audit(io.StringIO(audit), 2), {'C_DOB_TO': 1, 'C_DOB_TY': 0})
        with self.assertRaises(ValueError):
            read_audit(io.StringIO(audit + 'DimCustomer,2,,C_DOB_TO,1,\n'), 2)

    def test_wrong_root_scale(self):
        with TemporaryDirectory() as root, redirect_stderr(io.StringIO()) as errors:
            Path(root, "digen_report.txt").write_text("Scale Factor: 15\n")
            self.assertEqual(main(["--root", root, "--scale", "10"]), 2)
            self.assertIn("expected 10", errors.getvalue())

    def test_malformed_source_is_rejected(self):
        with self.assertRaises(ValueError):
            compare_customer_rows(['I|1|short\n'], date(2017, 7, 8), 0, 0)
