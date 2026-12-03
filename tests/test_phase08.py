"""Checks against an already loaded warehouse; mutations always roll back.

Set TPCDI_LOADED_SCALE=3 (or 5) to enable these integration tests.
"""
import os
import unittest
from unittest.mock import patch

from tpcdi import phase08_facts as p8
from tpcdi.common import Checks, container, mariadb


@unittest.skipUnless(os.environ.get("TPCDI_LOADED_SCALE"), "requires loaded Phase 8")
class CashOracleTests(unittest.TestCase):
    def test_detects_corrupt_balance_and_rolls_back(self):
        ctr = container(int(os.environ["TPCDI_LOADED_SCALE"]))
        before = mariadb(ctr, tabs=True, sql="CHECKSUM TABLE FactCashBalances")
        normal = Checks()
        p8.verify_cash_balances(ctr, normal)
        self.assertEqual((normal.passed, normal.failed), (1, 0))

        def corrupt_read(ctr, *, sql, **kwargs):
            return mariadb(ctr, sql="START TRANSACTION; "
                           "UPDATE FactCashBalances SET Cash=Cash+1 "
                           "WHERE BatchID=1 LIMIT 1; " + sql + "; ROLLBACK;", **kwargs)

        broken = Checks()
        with patch.object(p8, "mariadb", side_effect=corrupt_read):
            p8.verify_cash_balances(ctr, broken)
        self.assertEqual((broken.passed, broken.failed), (0, 1))
        self.assertEqual(before, mariadb(ctr, tabs=True, sql="CHECKSUM TABLE FactCashBalances"))


if __name__ == "__main__":
    unittest.main()
