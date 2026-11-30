-- Clause 4.5.11.2. The driver supplies one bounded set of COMPLETE symbols.
-- TO_DAYS is below 10,000,000 throughout MariaDB's supported date range.
-- Pack price cents in the upper digits and date in the lower seven digits.
-- MAX(high, inverted date) / MIN(low, date) retain the earliest tied date.
-- Arithmetic is exact DECIMAL/BIGINT, never floating point.
SET SESSION div_precision_increment = 12;
INSERT INTO tpcdi_stage.p9_result
SELECT s.SK_SecurityID, s.SK_CompanyID, d.SK_DateID,
       w.DM_CLOSE / NULLIF(e.EPS, 0),
       100 * s.Dividend / w.DM_CLOSE,
       (w.HighPair DIV 10000000) / 100, hd.SK_DateID,
       (w.LowPair DIV 10000000) / 100, ld.SK_DateID,
       w.DM_CLOSE, w.DM_HIGH, w.DM_LOW, w.DM_VOL, 1
FROM (
    SELECT b.*,
       CASE WHEN DATEDIFF(DM_DATE, DATE_SUB(DM_DATE, INTERVAL 1 YEAR)) = 366
            THEN MAX(HighValue) OVER leap_window
            ELSE MAX(HighValue) OVER normal_window END HighPair,
       CASE WHEN DATEDIFF(DM_DATE, DATE_SUB(DM_DATE, INTERVAL 1 YEAR)) = 366
            THEN MIN(LowValue) OVER leap_window
            ELSE MIN(LowValue) OVER normal_window END LowPair
    FROM (
        SELECT m.*,
               CAST(DM_HIGH * 100 AS SIGNED) * 10000000 +
                   9999999 - TO_DAYS(DM_DATE) HighValue,
               CAST(DM_LOW * 100 AS SIGNED) * 10000000 +
                   TO_DAYS(DM_DATE) LowValue
        FROM tpcdi_stage.p9_market m WHERE __SYMBOL_FILTER__
    ) b
    WINDOW normal_window AS (PARTITION BY DM_S_SYMB ORDER BY TO_DAYS(DM_DATE)
                             RANGE BETWEEN 364 PRECEDING AND CURRENT ROW),
           leap_window AS (PARTITION BY DM_S_SYMB ORDER BY TO_DAYS(DM_DATE)
                           RANGE BETWEEN 365 PRECEDING AND CURRENT ROW)
) w
JOIN tpcdi_stage.p9_security s ON s.Symbol = w.DM_S_SYMB
 AND s.EffectiveDate <= w.DM_DATE AND w.DM_DATE < s.EndDate
JOIN tpcdi_stage.p9_dates d ON d.DateValue = w.DM_DATE
JOIN tpcdi_stage.p9_dates hd ON hd.DateValue = FROM_DAYS(9999999 - MOD(w.HighPair, 10000000))
JOIN tpcdi_stage.p9_dates ld ON ld.DateValue = FROM_DAYS(MOD(w.LowPair, 10000000))
LEFT JOIN tpcdi_stage.p9_earnings e ON e.CompanyID = s.CompanyID
 AND e.QuarterID = YEAR(w.DM_DATE) * 4 + QUARTER(w.DM_DATE);

-- Clause 4.5.11.3: one alert per market row, exact message and symbol.
INSERT INTO tpcdi_stage.p9_alerts
SELECT CURRENT_TIMESTAMP(3), 1, 'FactMarketHistory', 'No earnings for company',
       'Alert', CONCAT('DM_S_SYMB = ', m.DM_S_SYMB)
FROM tpcdi_stage.p9_market m
JOIN tpcdi_stage.p9_security s ON s.Symbol = m.DM_S_SYMB
 AND s.EffectiveDate <= m.DM_DATE AND m.DM_DATE < s.EndDate
LEFT JOIN tpcdi_stage.p9_earnings e ON e.CompanyID = s.CompanyID
 AND e.QuarterID = YEAR(m.DM_DATE) * 4 + QUARTER(m.DM_DATE)
WHERE (__SYMBOL_FILTER__) AND (e.EPS IS NULL OR e.EPS = 0);
