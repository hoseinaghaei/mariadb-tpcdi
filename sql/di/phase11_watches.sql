-- Clause 4.6.11. Pair actions by natural customer and symbol, not by the
-- historical surrogate keys, which may have changed since activation.
CREATE TEMPORARY TABLE p11_watch_guard (ok INT NOT NULL CHECK(ok=1));
CREATE TEMPORARY TABLE p11_watch_pairs (PRIMARY KEY (CustomerID,Symbol)) AS
SELECT DISTINCT CAST(W_C_ID AS UNSIGNED) CustomerID,W_S_SYMB Symbol
FROM tpcdi_stage.p11_b__BATCH___watchhistory;

CREATE TEMPORARY TABLE p11_watch_existing AS
SELECT c.CustomerID,s.Symbol,f.SK_CustomerID,f.SK_SecurityID,f.SK_DateID_DatePlaced
FROM FactWatches f JOIN DimCustomer c USING(SK_CustomerID)
JOIN DimSecurity s USING(SK_SecurityID)
JOIN p11_watch_pairs p ON p.CustomerID=c.CustomerID AND p.Symbol=s.Symbol
WHERE f.SK_DateID_DateRemoved IS NULL;
INSERT INTO p11_watch_guard SELECT COUNT(*)=0 FROM (
 SELECT CustomerID,Symbol FROM p11_watch_existing GROUP BY CustomerID,Symbol HAVING COUNT(*)>1
) bad;

CREATE TEMPORARY TABLE p11_watch_events AS
SELECT e.CustomerID,e.Symbol,0 AS Seq,'ACTV' AS Action,
       e.SK_CustomerID,e.SK_SecurityID,e.SK_DateID_DatePlaced,1 AS IsExisting
FROM p11_watch_existing e
UNION ALL
SELECT CAST(w.W_C_ID AS UNSIGNED),w.W_S_SYMB,CAST(w.CDC_DSN AS UNSIGNED),w.W_ACTION,
       c.SK_CustomerID,s.SK_SecurityID,d.SK_DateID,0
FROM tpcdi_stage.p11_b__BATCH___watchhistory w
JOIN DimCustomer c ON c.CustomerID=CAST(w.W_C_ID AS UNSIGNED) AND c.IsCurrent=1
JOIN DimSecurity s ON s.Symbol=w.W_S_SYMB AND s.IsCurrent=1
JOIN DimDate d ON d.DateValue=DATE(w.W_DTS);
INSERT INTO p11_watch_guard SELECT COUNT(*)=(SELECT COUNT(*) FROM p11_watch_existing)
  +(SELECT COUNT(*) FROM tpcdi_stage.p11_b__BATCH___watchhistory)
FROM p11_watch_events;
INSERT INTO p11_watch_guard SELECT COUNT(*)=0 FROM p11_watch_events WHERE Action NOT IN ('ACTV','CNCL');

CREATE TEMPORARY TABLE p11_watch_activations (KEY ix_pair (CustomerID,Symbol,PairNo)) AS
SELECT e.*,ROW_NUMBER() OVER (PARTITION BY CustomerID,Symbol ORDER BY Seq) AS PairNo
FROM p11_watch_events e WHERE Action='ACTV';
CREATE TEMPORARY TABLE p11_watch_cancellations (KEY ix_pair (CustomerID,Symbol,PairNo)) AS
SELECT e.*,ROW_NUMBER() OVER (PARTITION BY CustomerID,Symbol ORDER BY Seq) AS PairNo
FROM p11_watch_events e WHERE Action='CNCL';
INSERT INTO p11_watch_guard SELECT COUNT(*)=0 FROM p11_watch_cancellations x
LEFT JOIN p11_watch_activations a ON a.CustomerID=x.CustomerID AND a.Symbol=x.Symbol AND a.PairNo=x.PairNo
WHERE a.CustomerID IS NULL OR a.Seq>=x.Seq;
INSERT INTO p11_watch_guard SELECT COUNT(*)=0 FROM p11_watch_activations a
JOIN p11_watch_activations nexta ON nexta.CustomerID=a.CustomerID AND nexta.Symbol=a.Symbol AND nexta.PairNo=a.PairNo+1
LEFT JOIN p11_watch_cancellations x ON x.CustomerID=a.CustomerID AND x.Symbol=a.Symbol AND x.PairNo=a.PairNo
WHERE x.CustomerID IS NULL OR x.Seq>=nexta.Seq;

UPDATE FactWatches f JOIN p11_watch_activations a
 ON a.IsExisting=1 AND f.SK_CustomerID=a.SK_CustomerID AND f.SK_SecurityID=a.SK_SecurityID
 AND f.SK_DateID_DatePlaced=a.SK_DateID_DatePlaced AND f.SK_DateID_DateRemoved IS NULL
JOIN p11_watch_cancellations x ON x.CustomerID=a.CustomerID AND x.Symbol=a.Symbol AND x.PairNo=a.PairNo
SET f.SK_DateID_DateRemoved=x.SK_DateID_DatePlaced,f.BatchID=__BATCH__;

INSERT INTO FactWatches (SK_CustomerID,SK_SecurityID,SK_DateID_DatePlaced,SK_DateID_DateRemoved,BatchID)
SELECT a.SK_CustomerID,a.SK_SecurityID,a.SK_DateID_DatePlaced,x.SK_DateID_DatePlaced,__BATCH__
FROM p11_watch_activations a LEFT JOIN p11_watch_cancellations x
 ON x.CustomerID=a.CustomerID AND x.Symbol=a.Symbol AND x.PairNo=a.PairNo
WHERE a.IsExisting=0;
