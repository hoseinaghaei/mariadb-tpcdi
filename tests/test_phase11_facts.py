"""Read-only rollback test against an explicitly selected staged warehouse."""
import os
import unittest

from tpcdi.common import Fail, container, mariadb, read_sql, run_sql_text
from tpcdi.phase11_incremental import customer_audit_day
from tpcdi.phase11_stage import FIELDS


SCALE = os.environ.get('TPCDI_PHASE11_STAGED_SCALE')
BATCH2_DOB_DAY = customer_audit_day(int(SCALE), 2) if SCALE else None


@unittest.skipUnless(os.environ.get('TPCDI_PHASE11_STAGED_SCALE'),
                     'requires explicitly staged Batch 2')
class IncrementalFactTests(unittest.TestCase):
    def test_existing_trade_close_changes_batch_but_preserves_original_keys(self):
        ctr = container(int(os.environ['TPCDI_PHASE11_STAGED_SCALE']))
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE DimTrade, DImessages')
        columns = ['CDC_FLAG', 'CDC_DSN'] + FIELDS['Trade.txt'].split()
        setup = 'CREATE TEMPORARY TABLE tpcdi_stage.p11_b2_trade (' + ','.join(
            f'`{name}` VARCHAR(255) NOT NULL' for name in columns) + ');\n' + """
          SET @trade_id=(SELECT TradeID FROM DimTrade WHERE BatchID=1 AND SK_CloseDateID IS NULL LIMIT 1);
          SET @old_keys=(SELECT CONCAT_WS(',',SK_BrokerID,SK_CreateDateID,SK_CreateTimeID,
              SK_SecurityID,SK_CompanyID,SK_CustomerID,SK_AccountID) FROM DimTrade WHERE TradeID=@trade_id);
          INSERT INTO tpcdi_stage.p11_b2_trade
          SELECT 'U','1',t.TradeID,'2017-07-08 12:00:00','CMPT',tt.TT_ID,t.CashFlag,
                 s.Symbol,t.Quantity,t.BidPrice,a.AccountID,t.ExecutedBy,'1.00','0','0','0'
          FROM DimTrade t JOIN TradeType tt ON tt.TT_NAME=t.Type
          JOIN DimSecurity s USING(SK_SecurityID) JOIN DimAccount a USING(SK_AccountID)
          WHERE t.TradeID=@trade_id;
        """
        sql = read_sql('sql/di/phase11_trade.sql', batch='2', batchdate='2017-07-08')
        out = mariadb(ctr, tabs=True, sql='START TRANSACTION;\n' + setup + sql + """
          SELECT COUNT(*) FROM DimTrade WHERE TradeID=@trade_id AND BatchID=2
           AND SK_CloseDateID IS NOT NULL AND @old_keys=CONCAT_WS(',',SK_BrokerID,
             SK_CreateDateID,SK_CreateTimeID,SK_SecurityID,SK_CompanyID,SK_CustomerID,SK_AccountID);
          ROLLBACK;
        """)
        self.assertEqual(out.strip(), '1')
        self.assertEqual(before, mariadb(ctr, tabs=True, sql='CHECKSUM TABLE DimTrade, DImessages'))

    def test_batch2_watch_updates_and_rollback(self):
        ctr = container(int(os.environ['TPCDI_PHASE11_STAGED_SCALE']))
        tables = 'Prospect, DimCustomer, DimAccount, FactWatches, DImessages'
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE ' + tables)
        sql = ''.join(read_sql(path, batch='2', batchdate='2017-07-08', dobdate=BATCH2_DOB_DAY) for path in (
            'sql/di/phase11_prospect.sql', 'sql/di/phase11_customer.sql',
            'sql/di/phase11_account.sql', 'sql/di/phase11_watches.sql'))
        out = mariadb(ctr, tabs=True, sql="START TRANSACTION; SET @w_before=(SELECT COUNT(*) FROM FactWatches WHERE SK_DateID_DateRemoved IS NULL);\n" + sql + """
            SELECT COUNT(*) FROM FactWatches WHERE SK_DateID_DateRemoved IS NULL;
            SELECT @w_before + SUM(IF(W_ACTION='ACTV',1,-1))
              FROM tpcdi_stage.p11_b2_watchhistory;
            ROLLBACK;
        """)
        lines = out.strip().splitlines()
        self.assertEqual(lines[0], lines[1])
        self.assertEqual(before, mariadb(ctr, tabs=True, sql='CHECKSUM TABLE ' + tables))

    def test_batch2_market_history_rollback(self):
        ctr = container(int(os.environ['TPCDI_PHASE11_STAGED_SCALE']))
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE FactMarketHistory, DImessages')
        sql = read_sql('sql/di/phase11_market.sql', batch='2', batchdate='2017-07-08')
        out = mariadb(ctr, tabs=True, sql='START TRANSACTION;\n' + sql + """
            SELECT COUNT(*) FROM FactMarketHistory WHERE BatchID=2;
            SELECT COUNT(*) FROM tpcdi_stage.p11_b2_dailymarket;
            SELECT COUNT(*) FROM FactMarketHistory f JOIN DimDate d ON d.SK_DateID=f.SK_DateID
              WHERE f.BatchID=2 AND (f.FiftyTwoWeekHigh<f.DayHigh OR f.FiftyTwoWeekLow>f.DayLow);
            ROLLBACK;
        """)
        lines = out.strip().splitlines()
        self.assertEqual(lines[0], lines[1])
        self.assertEqual(lines[2], '0')
        self.assertEqual(before, mariadb(ctr, tabs=True, sql='CHECKSUM TABLE FactMarketHistory, DImessages'))

    def test_batch2_prospect_counts_and_rollback(self):
        ctr = container(int(os.environ['TPCDI_PHASE11_STAGED_SCALE']))
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE Prospect, DImessages')
        sql = read_sql('sql/di/phase11_prospect.sql', batch='2', batchdate='2017-07-08')
        out = mariadb(ctr, tabs=True, sql='START TRANSACTION;\n' + sql + """
            SELECT MessageText,MessageData FROM DImessages
            WHERE BatchID=2 AND MessageSource='Prospect' AND MessageType='Status'
            ORDER BY MessageText;
            SELECT Attribute,Value FROM Audit WHERE DataSet='Prospect'
              AND BatchID=2 AND Attribute IN ('P_NEW','P_RECORDS') ORDER BY Attribute;
            ROLLBACK;
        """)
        values = dict(line.split('\t') for line in out.strip().splitlines())
        self.assertEqual(values['Inserted rows'], values['P_NEW'])
        self.assertEqual(values['Source rows'], values['P_RECORDS'])
        self.assertEqual(before, mariadb(ctr, tabs=True, sql='CHECKSUM TABLE Prospect, DImessages'))

    def test_batch2_customer_versions_rollback(self):
        ctr = container(int(os.environ['TPCDI_PHASE11_STAGED_SCALE']))
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE Prospect, DimCustomer, DImessages')
        sql = ''.join(read_sql(path, batch='2', batchdate='2017-07-08', dobdate=BATCH2_DOB_DAY) for path in (
            'sql/di/phase11_prospect.sql', 'sql/di/phase11_customer.sql'))
        out = mariadb(ctr, tabs=True, sql='START TRANSACTION;\n' + sql + """
            SELECT COUNT(*) FROM DimCustomer WHERE BatchID=2 AND IsCurrent=1;
            SELECT COUNT(*) FROM DimCustomer WHERE EffectiveDate>=EndDate;
            SELECT COUNT(*) FROM (
              SELECT CustomerID FROM DimCustomer WHERE IsCurrent=1
              GROUP BY CustomerID HAVING COUNT(*)<>1
            ) bad;
            ROLLBACK;
        """)
        lines = out.strip().splitlines()
        self.assertGreater(int(lines[0]), 0)
        self.assertEqual(lines[1:], ['0', '0'])
        self.assertEqual(before, mariadb(ctr, tabs=True, sql='CHECKSUM TABLE Prospect, DimCustomer, DImessages'))

    def test_batch2_account_cascade_rollback(self):
        ctr = container(int(os.environ['TPCDI_PHASE11_STAGED_SCALE']))
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE Prospect, DimCustomer, DimAccount, DImessages')
        sql = ''.join(read_sql(path, batch='2', batchdate='2017-07-08', dobdate=BATCH2_DOB_DAY) for path in (
            'sql/di/phase11_prospect.sql', 'sql/di/phase11_customer.sql',
            'sql/di/phase11_account.sql'))
        out = mariadb(ctr, tabs=True, sql='START TRANSACTION;\n' + sql + """
            SELECT COUNT(*) FROM DimAccount WHERE BatchID=2 AND IsCurrent=1;
            SELECT COUNT(*) FROM DimAccount a JOIN DimCustomer c USING(SK_CustomerID)
            WHERE a.EffectiveDate<c.EffectiveDate OR a.EndDate>c.EndDate;
            SELECT COUNT(*) FROM (SELECT AccountID FROM DimAccount WHERE IsCurrent=1
                                  GROUP BY AccountID HAVING COUNT(*)<>1) bad;
            ROLLBACK;
        """)
        lines = out.strip().splitlines()
        self.assertGreater(int(lines[0]), 0)
        self.assertEqual(lines[1:], ['0', '0'])
        self.assertEqual(before, mariadb(ctr, tabs=True, sql='CHECKSUM TABLE Prospect, DimCustomer, DimAccount, DImessages'))

    def test_batch2_trade_and_holdings_rollback(self):
        ctr = container(int(os.environ['TPCDI_PHASE11_STAGED_SCALE']))
        tables = 'Prospect, DimCustomer, DimAccount, DimTrade, FactCashBalances, FactHoldings, DImessages'
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE ' + tables)
        sql = ''.join(read_sql(path, batch='2', batchdate='2017-07-08', dobdate=BATCH2_DOB_DAY) for path in (
            'sql/di/phase11_prospect.sql', 'sql/di/phase11_customer.sql',
            'sql/di/phase11_account.sql', 'sql/di/phase11_trade.sql',
            'sql/di/phase11_cash_holdings.sql'))
        out = mariadb(ctr, tabs=True, sql='START TRANSACTION;\n' + sql + """
            SELECT COUNT(*) FROM DimTrade t JOIN tpcdi_stage.p11_b2_trade s
              ON t.TradeID=CAST(s.T_ID AS UNSIGNED) WHERE s.CDC_FLAG='I';
            SELECT Value FROM Audit WHERE DataSet='DimTrade' AND BatchID=2 AND Attribute='T_NEW';
            SELECT COUNT(*) FROM FactHoldings WHERE BatchID=2;
            SELECT COUNT(*) FROM tpcdi_stage.p11_b2_holdinghistory;
            ROLLBACK;
        """)
        vals = out.strip().splitlines()
        self.assertEqual(vals[0], vals[1])
        self.assertEqual(vals[2], vals[3])
        self.assertEqual(before, mariadb(ctr, tabs=True, sql='CHECKSUM TABLE ' + tables))

    def test_batch2_missing_trade_rolls_back_fact_changes(self):
        ctr = container(int(os.environ['TPCDI_PHASE11_STAGED_SCALE']))
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE FactCashBalances, FactHoldings')
        sql = read_sql('sql/di/phase11_cash_holdings.sql', batch='2', batchdate='2017-07-08')
        # Batch 2 trades have deliberately not yet been applied. Missing
        # current-trade keys must reject the entire transaction.
        with self.assertRaisesRegex(Fail, 'CONSTRAINT.*p11_fact_guard'):
            run_sql_text(ctr, 'START TRANSACTION;\n' + sql + '\nROLLBACK;')
        after = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE FactCashBalances, FactHoldings')
        self.assertEqual(before, after)


if __name__ == '__main__':
    unittest.main()
