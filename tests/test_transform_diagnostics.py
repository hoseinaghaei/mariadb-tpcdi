"""Offline regression fixtures for the Phase C diagnostic, independent of MariaDB."""
import unittest
from datetime import date
from decimal import Decimal

from scripts.diagnostics.check_transformations import market, quarter, watch_patterns


class TransformationTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2017, 7, 7)
        self.issuers = {"A": 1, "B": 1, "C": 2}
        self.eps = {(c, quarter(self.day)-i): Decimal(i)
                    for c in (1, 2) for i in range(1, 5)}

    def test_shared_issuer_and_independent_control(self):
        points = {(s, self.day): Decimal(100) for s in "ABC"}
        result = market(points, self.issuers, self.eps)
        self.assertEqual(result["issuer_quarters"], 2)
        self.assertEqual(result["different_at_two_decimals"], 2)

    def test_two_days_same_issuer_and_quarter(self):
        result = market({("A", self.day): Decimal(100), ("A", date(2017, 7, 8)): Decimal(80)},
                        self.issuers, self.eps)
        self.assertEqual(result["different_at_two_decimals"], 2)

    def test_quarter_boundary(self):
        result = market({("A", self.day): Decimal(100), ("A", date(2017, 6, 30)): Decimal(80)},
                        self.issuers, self.eps)
        self.assertEqual(result["repeated_groups"], 0)
        self.assertEqual(quarter(date(2017, 1, 1))-quarter(date(2016, 12, 31)), 1)

    def test_zero_missing_and_out_of_window(self):
        q = quarter(self.day)
        result = market({(s, self.day): Decimal(100) for s in "ABC"}, self.issuers,
                        {(1, q-1): 2, (1, q-4): -2, (1, q): 3, (1, q-5): 4})
        self.assertEqual(result["null_points"], 3)
        self.assertEqual(result["different_at_two_decimals"], 0)

    def test_two_episodes_scrambled(self):
        result = watch_patterns([b"1|A|2017-01-03|ACTV", b"1|A|2017-01-01|ACTV",
                                 b"1|A|2017-01-04|CNCL", b"1|A|2017-01-02|CNCL"])
        self.assertEqual(result["extra_join_rows"], 2)
        self.assertEqual(result["reversed_date_matches"], 1)
        self.assertEqual(result["invalid_sequences"], 0)

    def test_reopened_pair_and_other_customer(self):
        result = watch_patterns([b"1|A|2017-01-01|ACTV", b"1|A|2017-01-02|CNCL",
                                 b"1|A|2017-01-03|ACTV", b"2|A|2017-01-03|ACTV"])
        self.assertEqual(result["pairs"], 2)
        self.assertEqual(result["extra_join_rows"], 0)
        self.assertEqual(result["reversed_date_matches"], 1)

    def test_tied_times_and_orphan_cancel(self):
        result = watch_patterns([b"1|A|2017-01-01|ACTV", b"1|A|2017-01-01|CNCL",
                                 b"2|B|2017-01-02|CNCL"])
        self.assertEqual(result["tied_timestamp_pairs"], 1)
        self.assertEqual(result["invalid_sequences"], 1)
