"""Regression checks for the isolated profiling SQL and its comparison gates."""
import os
import unittest
from unittest.mock import patch

from scripts.diagnostics.profile_transformations import market, trade, validate


class ProfileTests(unittest.TestCase):
    def test_only_scratch_destinations(self):
        for sql in (trade(), market(2), market(3, baseline=True)):
            for statement in sql.split(';'):
                command = statement.strip()
                if command.startswith('INSERT INTO'):
                    self.assertIn(command.split()[2], {
                        'profile_trades', 'profile_alerts', 'profile_facts',
                        'p11_market_symbols', 'p11_market_points', 'p11_market_guard'})
                self.assertFalse(command.startswith(('DELETE', 'UPDATE', 'DROP', 'TRUNCATE')))

    def test_scope_and_single_day_guard(self):
        for batch in (2, 3):
            sql = market(batch)
            self.assertIn(f'f.BatchID < {batch}', sql)
            self.assertIn('COUNT(DISTINCT CAST(DM_DATE AS DATE))=1', sql)
            self.assertNotIn('OVER normal_window', sql)
            self.assertIn('OVER normal_window', market(batch, baseline=True))

    def test_pipeline_selects_grouped_only_for_one_valid_date(self):
        from tpcdi import phase11_incremental as phase11

        for counts, grouped in [('1\t10\t10', True), ('2\t10\t10', False),
                                ('1\t10\t9', False), ('0\t0\t0', False)]:
            with self.subTest(counts=counts), patch.object(phase11, 'mariadb', return_value=counts):
                steps = dict(phase11._prepare_sql_steps(2, '2017-07-07', '2018-09-11', ctr='trial'))
                self.assertEqual('JOIN (\n SELECT Symbol,' in steps['phase11_market.sql'], grouped)
                self.assertEqual('OVER normal_window' in steps['phase11_market.sql'], not grouped)

    def test_equal_counts_can_hide_replacements(self):
        matched = 'facts\t5\t5\t0\t0\nmessages\t2\t2\t0\t0'
        validate(matched, 'market')
        for change in (matched.replace('0\t0', '1\t1', 1), matched[:-1] + '1'):
            with self.assertRaises(ValueError):
                validate(change, 'market')

    def test_trade_duplicates(self):
        with self.assertRaises(ValueError):
            validate('source_and_output\t3\t3\t2\nmissing_trade_ids\t0', 'trade')

    @unittest.skipUnless(os.getenv('TPCDI_PROFILE_CONTAINER'), 'requires an explicit MariaDB trial')
    def test_leap_year_ties_and_changed_security_key(self):
        from tpcdi.common import mariadb
        from scripts.diagnostics.profile_transformations import statements
        from tpcdi.phase11_incremental import grouped_market_sql

        # Temporary tables shadow the database tables for just this connection.
        fixture = """
        CREATE TEMPORARY TABLE DimDate(SK_DateID INT, DateValue DATE);
        INSERT INTO DimDate VALUES (1,'2019-03-01'),(2,'2019-03-02'),(3,'2020-02-29'),(4,'2020-03-01');
        CREATE TEMPORARY TABLE DimSecurity(SK_SecurityID INT, Symbol VARCHAR(15),
            SK_CompanyID INT, IsCurrent INT, Dividend DECIMAL(8,2));
        INSERT INTO DimSecurity VALUES (1,'A',1,0,1),(2,'A',1,1,1);
        CREATE TEMPORARY TABLE DimCompany(SK_CompanyID INT, CompanyID INT);
        INSERT INTO DimCompany VALUES (1,1);
        CREATE TEMPORARY TABLE Financial(SK_CompanyID INT, FI_YEAR INT, FI_QTR INT,
            FI_BASIC_EPS DECIMAL(8,2));
        INSERT INTO Financial VALUES (1,2019,4,2);
        CREATE TEMPORARY TABLE history LIKE FactMarketHistory;
        CREATE TEMPORARY TABLE candidate LIKE FactMarketHistory;
        INSERT INTO history (SK_SecurityID,SK_CompanyID,SK_DateID,Yield,FiftyTwoWeekHigh,
            SK_FiftyTwoWeekHighDate,FiftyTwoWeekLow,SK_FiftyTwoWeekLowDate,
            ClosePrice,DayHigh,DayLow,Volume,BatchID) VALUES
            (1,1,1,1,99,1,1,1,10,99,1,1,1),
            (1,1,2,1,20,2,5,2,10,20,5,1,1),
            (2,1,3,1,20,2,5,2,10,20,5,1,1);
        CREATE TEMPORARY TABLE incoming(DM_S_SYMB VARCHAR(15), DM_DATE DATE,
            DM_CLOSE INT, DM_HIGH INT, DM_LOW INT, DM_VOL INT);
        INSERT INTO incoming VALUES ('A','2020-03-01',10,20,5,1);
        """
        steps = statements('phase11_market.sql')
        for insert in (steps[-2], grouped_market_sql(steps[-2])):
            sql = ';'.join(steps[:-2] + [insert])
            sql = sql.replace('tpcdi_stage.p11_b__BATCH___dailymarket', 'incoming')
            sql = sql.replace('FROM FactMarketHistory f', 'FROM history f')
            sql = sql.replace('INSERT INTO FactMarketHistory', 'INSERT INTO candidate')
            sql = sql.replace('__BATCH__', '2')
            result = mariadb(os.environ['TPCDI_PROFILE_CONTAINER'], sql=fixture + sql +
                             '; SELECT * FROM candidate;', tabs=True, pipes_as_concat=True)
            self.assertEqual(result.strip().split('\t'),
                             ['2','1','4','5.00','10.00','20.00','2','5.00','2',
                              '10.00','20.00','5.00','1','2'])
