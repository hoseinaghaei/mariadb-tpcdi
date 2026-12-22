"""Incremental batch safety and audit gate tests, no database required."""
import unittest
from unittest.mock import patch

from tpcdi.common import Checks, Fail
from tpcdi import phase11_incremental as p11
from tpcdi.phase11_preflight import LAYOUTS
from tpcdi.phase11_stage import FIELDS, stage_table
from tpcdi.phase11_verify_market import evaluate_rows


class IncrementalControlTests(unittest.TestCase):
    def test_sql_statement_splitter_ignores_quoted_and_commented_semicolons(self):
        sql = (
            "-- comment ;\n"
            "INSERT INTO t VALUES ('a;b', \"c;d\", `e;f`);\n"
            "/* block ;\n"
            "   comment */\n"
            "UPDATE t SET value='done';"
        )
        statements = p11._sql_statements(sql)
        self.assertEqual([line for line, _ in statements], [2, 5])
        self.assertIn("INSERT INTO t", statements[0][1])
        self.assertIn("UPDATE t", statements[1][1])

    def test_profile_statement_lines_map_to_market_sql(self):
        statements = p11._profile_source_statements(
            'phase11_market.sql', 3, '2017-07-09')
        line, sql = next((line, sql) for line, sql in statements
                         if 'CREATE TEMPORARY TABLE p11_market_new_windows' in sql)
        self.assertEqual(line, 46)
        line, sql = next((line, sql) for line, sql in statements
                         if 'INSERT INTO FactMarketHistory' in sql)
        self.assertEqual(line, 68)

    def test_market_update_uses_safe_bounded_symbol_chunks(self):
        with patch.object(p11, '_market_symbol_chunks',
                          return_value=[['A'], ["B'B"]]):
            operations = list(p11._batch_statements(
                'fixture', 3, '2017-07-09', profile=False))

        market = [operation for operation in operations
                  if operation[0] == 'phase11_market.sql']
        windows = [operation for operation in market
                   if 'CREATE TEMPORARY TABLE p11_market_new_windows' in operation[2]]
        inserts = [operation for operation in market
                   if 'INSERT INTO FactMarketHistory' in operation[2]]
        drops = [operation for operation in market
                 if operation[2] == 'DROP TEMPORARY TABLE IF EXISTS p11_market_new_windows;']
        self.assertEqual(len(windows), 2)
        self.assertEqual(len(inserts), 2)
        self.assertEqual(len(drops), 2)
        self.assertIn('WHERE m.Symbol IN (CONVERT(0x41 USING utf8mb4))', windows[0][2])
        self.assertIn('WHERE m.Symbol IN (CONVERT(0x422742 USING utf8mb4))', windows[1][2])
        self.assertEqual([operation[3] for operation in windows + inserts],
                         [(1, 2), (2, 2), (1, 2), (2, 2)])

    def test_market_oracle_detects_incorrect_prior_year_window(self):
        rows = [
            'A\t2020-01-01\t10\t2\t1\t10\t2020-01-01\t2\t2020-01-01\t1\n',
            'A\t2020-06-01\t8\t3\t2\t10\t2020-01-01\t2\t2020-01-01\t1\n',
        ]
        self.assertEqual(evaluate_rows(rows), (1, 0))
        rows[1] = rows[1].replace('\t10\t2020-01-01', '\t8\t2020-06-01')
        self.assertEqual(evaluate_rows(rows), (1, 1))
    def test_stage_field_layout_and_batch_guard(self):
        for filename, names in FIELDS.items():
            expected, _, flags = LAYOUTS[filename]
            self.assertEqual(len(names.split()) + (2 if flags else 0), expected, filename)
        for bad in (0, 1, 4, '2'):
            with self.assertRaises(ValueError):
                stage_table(bad, 'Trade.txt')
        with self.assertRaises(ValueError):
            stage_table(2, '../Trade.txt')

    def test_batch_refuses_wrong_checkpoint_before_staging(self):
        with patch.object(p11, '_checkpoint_state', return_value=['0\t1']), \
             patch.object(p11, 'stage_batch') as stage:
            with self.assertRaisesRegex(Fail, 'exactly one PCR'):
                p11.apply_batch('fixture', 3, 2, None)
            stage.assert_not_called()

    def test_full_audit_rejects_mismatch_and_error(self):
        c = Checks()
        with patch.object(p11, 'run_appendix', return_value=(
                [['DimTrade date check', '1', 'Mismatch', 'fixture']], None)):
            p11._audit('fixture', c, 3)
        self.assertEqual(c.failed, 1)
        with patch.object(p11, 'run_appendix', return_value=([], 'SQL error')):
            with self.assertRaises(Fail):
                p11._audit('fixture', Checks(), 3)

    def test_batch2_audit_does_not_hide_historical_trade_error(self):
        c = Checks()
        with patch.object(p11, 'run_appendix', return_value=(
                [['DimTrade date check', '1', 'Mismatch', 'fixture']], None)):
            p11._audit('fixture', c, 2)
        self.assertEqual(c.failed, 1)


if __name__ == '__main__':
    unittest.main()
