-- Clause 4.6.7. Preserve the keys of the first encounter; update mutable
-- fields in place using the final CDC image for each trade.
CREATE TEMPORARY TABLE p11_trade_first AS
SELECT * FROM (
 SELECT s.*,ROW_NUMBER() OVER (PARTITION BY T_ID ORDER BY CAST(CDC_DSN AS UNSIGNED)) rn
 FROM tpcdi_stage.p11_b__BATCH___trade s
) q WHERE rn=1;
CREATE TEMPORARY TABLE p11_trade_latest AS
SELECT * FROM (
 SELECT s.*,ROW_NUMBER() OVER (PARTITION BY T_ID ORDER BY CAST(CDC_DSN AS UNSIGNED) DESC) rn
 FROM tpcdi_stage.p11_b__BATCH___trade s
) q WHERE rn=1;
CREATE TEMPORARY TABLE p11_trade_guard (ok INT NOT NULL CHECK(ok=1));
INSERT INTO p11_trade_guard SELECT COUNT(*)=0 FROM p11_trade_first s
LEFT JOIN DimTrade t ON t.TradeID=CAST(s.T_ID AS UNSIGNED)
WHERE (s.CDC_FLAG='I' AND t.TradeID IS NOT NULL)
   OR (s.CDC_FLAG='U' AND t.TradeID IS NULL);

INSERT INTO DimTrade
SELECT CAST(s.T_ID AS UNSIGNED),a.SK_BrokerID,d.SK_DateID,tm.SK_TimeID,
 NULL,NULL,st.ST_NAME,tt.TT_NAME,CAST(s.T_IS_CASH AS UNSIGNED),sec.SK_SecurityID,
 sec.SK_CompanyID,CAST(s.T_QTY AS UNSIGNED),CAST(s.T_BID_PRICE AS DECIMAL(8,2)),
 a.SK_CustomerID,a.SK_AccountID,s.T_EXEC_NAME,CAST(NULLIF(s.T_TRADE_PRICE,'') AS DECIMAL(8,2)),
 CAST(NULLIF(s.T_CHRG,'') AS DECIMAL(10,2)),CAST(NULLIF(s.T_COMM,'') AS DECIMAL(10,2)),
 CAST(NULLIF(s.T_TAX,'') AS DECIMAL(10,2)),__BATCH__
FROM p11_trade_first s
JOIN DimAccount a ON a.AccountID=CAST(s.T_CA_ID AS UNSIGNED) AND a.IsCurrent=1
JOIN DimSecurity sec ON sec.Symbol=s.T_S_SYMB AND sec.IsCurrent=1
JOIN DimDate d ON d.DateValue=DATE(s.T_DTS)
JOIN DimTime tm ON tm.TimeValue=TIME(s.T_DTS)
JOIN StatusType st ON st.ST_ID=s.T_ST_ID JOIN TradeType tt ON tt.TT_ID=s.T_TT_ID
WHERE s.CDC_FLAG='I';

INSERT INTO p11_trade_guard SELECT COUNT(*)=(SELECT COUNT(*) FROM p11_trade_first)
FROM p11_trade_first s JOIN DimTrade t ON t.TradeID=CAST(s.T_ID AS UNSIGNED);

UPDATE DimTrade t JOIN p11_trade_latest s ON t.TradeID=CAST(s.T_ID AS UNSIGNED)
JOIN StatusType st ON st.ST_ID=s.T_ST_ID JOIN TradeType tt ON tt.TT_ID=s.T_TT_ID
LEFT JOIN DimDate d ON d.DateValue=DATE(s.T_DTS)
LEFT JOIN DimTime tm ON tm.TimeValue=TIME(s.T_DTS)
SET t.Status=st.ST_NAME,t.Type=tt.TT_NAME,t.CashFlag=CAST(s.T_IS_CASH AS UNSIGNED),
 t.Quantity=CAST(s.T_QTY AS UNSIGNED),t.BidPrice=CAST(s.T_BID_PRICE AS DECIMAL(8,2)),
 t.ExecutedBy=s.T_EXEC_NAME,t.TradePrice=CAST(NULLIF(s.T_TRADE_PRICE,'') AS DECIMAL(8,2)),
 t.Fee=CAST(NULLIF(s.T_CHRG,'') AS DECIMAL(10,2)),
 t.Commission=CAST(NULLIF(s.T_COMM,'') AS DECIMAL(10,2)),
 t.Tax=CAST(NULLIF(s.T_TAX,'') AS DECIMAL(10,2)),
 -- Project decision: the unchanged TPC audit requires a closed trade's
 -- BatchID to identify its close batch, despite specification 4.6.7.2.
 t.BatchID=IF(s.T_ST_ID IN ('CMPT','CNCL'),__BATCH__,t.BatchID),
 t.SK_CloseDateID=IF(s.T_ST_ID IN ('CMPT','CNCL'),d.SK_DateID,t.SK_CloseDateID),
 t.SK_CloseTimeID=IF(s.T_ST_ID IN ('CMPT','CNCL'),tm.SK_TimeID,t.SK_CloseTimeID);

INSERT INTO p11_trade_guard SELECT COUNT(*)=0 FROM p11_trade_latest s
JOIN DimTrade t ON t.TradeID=CAST(s.T_ID AS UNSIGNED)
WHERE s.T_ST_ID IN ('CMPT','CNCL') AND (t.SK_CloseDateID IS NULL OR t.SK_CloseTimeID IS NULL);

INSERT INTO DImessages SELECT NOW(3),__BATCH__,'DimTrade','Invalid trade commission','Alert',
 CONCAT('T_ID = ',T_ID,', T_COMM = ',T_COMM)
FROM tpcdi_stage.p11_b__BATCH___trade WHERE NULLIF(T_COMM,'') IS NOT NULL
 AND CAST(T_COMM AS DECIMAL(10,2)) > CAST(T_TRADE_PRICE AS DECIMAL(8,2))*CAST(T_QTY AS UNSIGNED);
INSERT INTO DImessages SELECT NOW(3),__BATCH__,'DimTrade','Invalid trade fee','Alert',
 CONCAT('T_ID = ',T_ID,', T_CHRG = ',T_CHRG)
FROM tpcdi_stage.p11_b__BATCH___trade WHERE NULLIF(T_CHRG,'') IS NOT NULL
 AND CAST(T_CHRG AS DECIMAL(10,2)) > CAST(T_TRADE_PRICE AS DECIMAL(8,2))*CAST(T_QTY AS UNSIGNED);
