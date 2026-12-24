USE tpcdi;

-- Phase 8: Populate FactWatches

-- 1. Follow the event stream before resolving dimension versions.
-- W_SEQ breaks ties when two actions share a timestamp.
--
-- A watch placed before its security's first FINWIRE record is dated from
-- that record instead.  Clause 4.5.12.3 resolves the security "current at
-- the time indicated by W_DTS", and for such a watch there is none.  The
-- generator still counts it in WH_ACTIVE, and the audit also requires its
-- security to be valid on DatePlaced, so only this date satisfies both.
-- Measured: 22 of 4,803,418 activations at SF=20, at most 9 days early,
-- none cancelled.  None at SF 3, 5, 10 or 15.  Every other watch keeps the
-- date of W_DTS.
DROP TEMPORARY TABLE IF EXISTS tmp_watch_events;
CREATE TEMPORARY TABLE tmp_watch_events ENGINE=InnoDB AS
SELECT W_SEQ, CAST(W_C_ID AS UNSIGNED) AS CustomerID, W_S_SYMB AS Symbol,
       GREATEST(DATE(W_DTS), COALESCE(f.FirstDate, DATE(W_DTS))) AS PlacedDate, W_ACTION,
       LEAD(CASE WHEN W_ACTION = 'CNCL' THEN DATE(W_DTS) END) OVER (
           PARTITION BY CAST(W_C_ID AS UNSIGNED), W_S_SYMB
           ORDER BY W_DTS, W_SEQ
       ) AS CancelDate
FROM tpcdi_stage.stg_watch_history w
LEFT JOIN (SELECT Symbol, MIN(EffectiveDate) AS FirstDate
           FROM tpcdi.DimSecurity GROUP BY Symbol) f
       ON f.Symbol = w.W_S_SYMB;

-- 2. Resolve customer and security keys at activation time.
DROP TEMPORARY TABLE IF EXISTS tmp_watch_activations;

CREATE TEMPORARY TABLE tmp_watch_activations
ENGINE=InnoDB
AS
SELECT
    CancelDate,
    SK_CustomerID,
    SK_SecurityID,
    SK_DateID_DatePlaced
FROM (
    SELECT
        w.CancelDate,
        c.SK_CustomerID,
        s.SK_SecurityID,
        d.SK_DateID AS SK_DateID_DatePlaced,
        ROW_NUMBER() OVER (
            PARTITION BY w.W_SEQ
            ORDER BY
                c.EffectiveDate DESC,
                c.SK_CustomerID DESC,
                s.EffectiveDate DESC,
                s.SK_SecurityID DESC
        ) AS rn
    FROM tmp_watch_events w
    JOIN tpcdi.DimCustomer c
        ON c.CustomerID = w.CustomerID
       AND w.PlacedDate BETWEEN c.EffectiveDate AND c.EndDate
    JOIN tpcdi.DimSecurity s
        ON s.Symbol = w.Symbol
       AND w.PlacedDate BETWEEN s.EffectiveDate AND s.EndDate
    JOIN tpcdi.DimDate d
        ON d.DateValue = w.PlacedDate
    WHERE w.W_ACTION = 'ACTV'
) ranked
WHERE rn = 1;

-- 3. Insert one fact row per activation.
-- Cancellations update the removal date without changing original keys.
INSERT INTO tpcdi.FactWatches (
    SK_CustomerID,
    SK_SecurityID,
    SK_DateID_DatePlaced,
    SK_DateID_DateRemoved,
    BatchID
)
SELECT
    a.SK_CustomerID,
    a.SK_SecurityID,
    a.SK_DateID_DatePlaced,
    d.SK_DateID,
    1
FROM tmp_watch_activations a
LEFT JOIN tpcdi.DimDate d
    ON d.DateValue = a.CancelDate;

-- 4. Report results.
SELECT
    COUNT(*) AS FactWatchesRows,
    SUM(CASE WHEN SK_DateID_DateRemoved IS NULL THEN 1 ELSE 0 END)
        AS ActiveWatches,
    SUM(CASE WHEN SK_DateID_DateRemoved IS NOT NULL THEN 1 ELSE 0 END)
        AS CancelledWatches
FROM tpcdi.FactWatches;
