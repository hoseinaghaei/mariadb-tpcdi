-- Clause 4.6.10. Reconstruct the one-year window by natural symbol from
-- already published facts, including any previous incremental batch.
-- Uses server-side temporary tables; no market rows accumulate in Python.
CREATE TEMPORARY TABLE p11_market_symbols (Symbol VARCHAR(15) PRIMARY KEY);
INSERT INTO p11_market_symbols
SELECT DISTINCT DM_S_SYMB FROM tpcdi_stage.p11_b__BATCH___dailymarket;
CREATE TEMPORARY TABLE p11_market_points (
 Symbol VARCHAR(15) NOT NULL, MarketDate DATE NOT NULL, MarketDay INT NOT NULL,
 ClosePrice DECIMAL(8,2) NOT NULL, HighPrice DECIMAL(8,2) NOT NULL,
 LowPrice DECIMAL(8,2) NOT NULL, Volume BIGINT NOT NULL,
 IsNew TINYINT NOT NULL, PRIMARY KEY(Symbol,MarketDay)
);
INSERT INTO p11_market_points
    (Symbol,MarketDate,MarketDay,ClosePrice,HighPrice,LowPrice,Volume,IsNew)
SELECT s.Symbol,d.DateValue,TO_DAYS(d.DateValue),f.ClosePrice,f.DayHigh,f.DayLow,f.Volume,0
FROM FactMarketHistory f JOIN DimSecurity s USING(SK_SecurityID)
JOIN p11_market_symbols symbols ON symbols.Symbol=s.Symbol
JOIN DimDate d ON d.SK_DateID=f.SK_DateID
WHERE d.DateValue > DATE_SUB((SELECT MIN(CAST(DM_DATE AS DATE))
 FROM tpcdi_stage.p11_b__BATCH___dailymarket), INTERVAL 1 YEAR)
AND d.DateValue < (SELECT MAX(CAST(DM_DATE AS DATE))
 FROM tpcdi_stage.p11_b__BATCH___dailymarket);
INSERT INTO p11_market_points
    (Symbol,MarketDate,MarketDay,ClosePrice,HighPrice,LowPrice,Volume,IsNew)
SELECT DM_S_SYMB,CAST(DM_DATE AS DATE),TO_DAYS(CAST(DM_DATE AS DATE)),CAST(DM_CLOSE AS DECIMAL(8,2)),
 CAST(DM_HIGH AS DECIMAL(8,2)),CAST(DM_LOW AS DECIMAL(8,2)),CAST(DM_VOL AS UNSIGNED),1
FROM tpcdi_stage.p11_b__BATCH___dailymarket;

CREATE TEMPORARY TABLE p11_market_earnings (PRIMARY KEY (CompanyID,MarketQuarter)) AS
SELECT co.CompanyID,YEAR(p.MarketDate)*4+QUARTER(p.MarketDate) AS MarketQuarter,
       SUM(fi.FI_BASIC_EPS) AS EPS
FROM (SELECT DISTINCT Symbol,MarketDate FROM p11_market_points WHERE IsNew=1) p
JOIN DimSecurity s ON s.Symbol=p.Symbol AND s.IsCurrent=1
JOIN DimCompany co ON co.SK_CompanyID=s.SK_CompanyID
JOIN DimCompany oldco ON oldco.CompanyID=co.CompanyID
JOIN Financial fi ON fi.SK_CompanyID=oldco.SK_CompanyID
 AND fi.FI_YEAR*4+fi.FI_QTR BETWEEN YEAR(p.MarketDate)*4+QUARTER(p.MarketDate)-4
                                  AND YEAR(p.MarketDate)*4+QUARTER(p.MarketDate)-1
GROUP BY co.CompanyID,MarketQuarter;

CREATE TEMPORARY TABLE p11_market_guard (ok INT NOT NULL CHECK(ok=1));
INSERT INTO p11_market_guard SELECT COUNT(*)=(SELECT COUNT(*) FROM tpcdi_stage.p11_b__BATCH___dailymarket)
FROM p11_market_points p JOIN DimSecurity s ON s.Symbol=p.Symbol AND s.IsCurrent=1
JOIN DimDate d ON d.DateValue=p.MarketDate WHERE p.IsNew=1;

CREATE TEMPORARY TABLE p11_market_new_windows AS
SELECT w.Symbol,w.MarketDate,w.ClosePrice,w.HighPrice,w.LowPrice,w.Volume,
       w.HighPair,w.LowPair
FROM (
 SELECT p.*,
 CASE WHEN DATEDIFF(MarketDate,DATE_SUB(MarketDate,INTERVAL 1 YEAR))=366
      THEN MAX(HighValue) OVER leap_window ELSE MAX(HighValue) OVER normal_window END HighPair,
 CASE WHEN DATEDIFF(MarketDate,DATE_SUB(MarketDate,INTERVAL 1 YEAR))=366
      THEN MIN(LowValue) OVER leap_window ELSE MIN(LowValue) OVER normal_window END LowPair
 FROM (
  SELECT m.*,CAST(HighPrice*100 AS SIGNED)*10000000+9999999-TO_DAYS(MarketDate) HighValue,
         CAST(LowPrice*100 AS SIGNED)*10000000+TO_DAYS(MarketDate) LowValue
  FROM p11_market_points m
  WHERE __MARKET_SYMBOL_FILTER__
 ) p
 WINDOW normal_window AS (PARTITION BY Symbol ORDER BY MarketDay
                          RANGE BETWEEN 364 PRECEDING AND CURRENT ROW),
        leap_window AS (PARTITION BY Symbol ORDER BY MarketDay
                        RANGE BETWEEN 365 PRECEDING AND CURRENT ROW)
) w
WHERE w.IsNew=1;

INSERT INTO FactMarketHistory
SELECT s.SK_SecurityID,s.SK_CompanyID,d.SK_DateID,
 w.ClosePrice/NULLIF(e.EPS,0),100*s.Dividend/w.ClosePrice,
 (w.HighPair DIV 10000000)/100,hd.SK_DateID,
 (w.LowPair DIV 10000000)/100,ld.SK_DateID,
 w.ClosePrice,w.HighPrice,w.LowPrice,w.Volume,__BATCH__
FROM p11_market_new_windows w
JOIN DimSecurity s ON s.Symbol=w.Symbol AND s.IsCurrent=1
JOIN DimCompany c ON c.SK_CompanyID=s.SK_CompanyID
JOIN DimDate d ON d.DateValue=w.MarketDate
JOIN DimDate hd ON hd.DateValue=FROM_DAYS(9999999-MOD(w.HighPair,10000000))
JOIN DimDate ld ON ld.DateValue=FROM_DAYS(MOD(w.LowPair,10000000))
LEFT JOIN p11_market_earnings e ON e.CompanyID=c.CompanyID
 AND e.MarketQuarter=YEAR(w.MarketDate)*4+QUARTER(w.MarketDate);

INSERT INTO DImessages
SELECT NOW(3),__BATCH__,'FactMarketHistory','No earnings for company','Alert',CONCAT('DM_S_SYMB = ',p.Symbol)
FROM p11_market_points p JOIN DimSecurity s ON s.Symbol=p.Symbol AND s.IsCurrent=1
JOIN DimCompany c ON c.SK_CompanyID=s.SK_CompanyID
LEFT JOIN p11_market_earnings e ON e.CompanyID=c.CompanyID
 AND e.MarketQuarter=YEAR(p.MarketDate)*4+QUARTER(p.MarketDate)
WHERE p.IsNew=1 AND (e.EPS IS NULL OR e.EPS=0);
