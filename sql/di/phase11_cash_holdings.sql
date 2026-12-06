-- Phase 11, Clauses 4.6.8 and 4.6.9. The runner must execute these statements
-- inside its batch transaction after customer/account and trade updates.
-- __BATCH__ is restricted to 2 or 3; __BATCHDATE__ is an ISO batch date.
-- The CHECK guard aborts the transaction if a lookup is missing or ambiguous.

CREATE TEMPORARY TABLE p11_fact_guard (ok INT NOT NULL CHECK (ok=1));

-- The previous balance belongs to the natural account, not its newest SK.
-- Restrict the historical scan to affected accounts before ranking balances.
CREATE TEMPORARY TABLE p11_cash_daily (PRIMARY KEY (AccountID)) AS
SELECT CAST(CT_CA_ID AS UNSIGNED) AS AccountID,
       SUM(CAST(CT_AMT AS DECIMAL(15,2))) AS Delta
FROM tpcdi_stage.p11_b__BATCH___cashtransaction
GROUP BY CAST(CT_CA_ID AS UNSIGNED);

CREATE TEMPORARY TABLE p11_cash_previous (PRIMARY KEY (AccountID)) AS
SELECT AccountID, Cash FROM (
    SELECT a.AccountID, f.Cash,
           ROW_NUMBER() OVER (PARTITION BY a.AccountID ORDER BY d.DateValue DESC) AS rn
    FROM p11_cash_daily changed
    JOIN DimAccount a ON a.AccountID=changed.AccountID
    JOIN FactCashBalances f ON f.SK_AccountID=a.SK_AccountID
    JOIN DimDate d ON d.SK_DateID=f.SK_DateID
    WHERE d.DateValue < '__BATCHDATE__'
) balances WHERE rn=1;

INSERT INTO p11_fact_guard
SELECT COUNT(*) = (SELECT COUNT(*) FROM p11_cash_daily)
FROM p11_cash_daily c JOIN DimAccount a ON a.AccountID=c.AccountID AND a.IsCurrent=1
JOIN DimDate d ON d.DateValue='__BATCHDATE__';

INSERT INTO FactCashBalances (SK_CustomerID, SK_AccountID, SK_DateID, Cash, BatchID)
SELECT a.SK_CustomerID, a.SK_AccountID, d.SK_DateID,
       COALESCE(p.Cash, 0) + c.Delta, __BATCH__
FROM p11_cash_daily c
JOIN DimAccount a ON a.AccountID=c.AccountID AND a.IsCurrent=1
JOIN DimDate d ON d.DateValue='__BATCHDATE__'
LEFT JOIN p11_cash_previous p ON p.AccountID=c.AccountID;

-- Each holding event references a completed trade. Do not silently drop rows.
INSERT INTO p11_fact_guard
SELECT COUNT(*) = (SELECT COUNT(*) FROM tpcdi_stage.p11_b__BATCH___holdinghistory)
FROM tpcdi_stage.p11_b__BATCH___holdinghistory h
JOIN DimTrade t ON t.TradeID=CAST(h.HH_T_ID AS UNSIGNED)
WHERE t.SK_CloseDateID IS NOT NULL AND t.SK_CloseTimeID IS NOT NULL;

INSERT INTO FactHoldings
    (TradeID, CurrentTradeID, SK_CustomerID, SK_AccountID, SK_SecurityID,
     SK_CompanyID, SK_DateID, SK_TimeID, CurrentPrice, CurrentHolding, BatchID)
SELECT CAST(h.HH_H_T_ID AS UNSIGNED), t.TradeID, t.SK_CustomerID,
       t.SK_AccountID, t.SK_SecurityID, t.SK_CompanyID, t.SK_CloseDateID,
       t.SK_CloseTimeID, t.TradePrice, CAST(h.HH_AFTER_QTY AS SIGNED), __BATCH__
FROM tpcdi_stage.p11_b__BATCH___holdinghistory h
JOIN DimTrade t ON t.TradeID=CAST(h.HH_T_ID AS UNSIGNED);
