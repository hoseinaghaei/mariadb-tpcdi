-- Clause 4.6.1: customer changes cascade to all current accounts, including
-- inactive accounts. Explicit account CDC images supersede cascade images.
CREATE TEMPORARY TABLE p11_account_new LIKE DimAccount;
INSERT INTO p11_account_new
SELECT a.SK_AccountID,a.AccountID,a.SK_BrokerID,c.SK_CustomerID,
       IF(c.Status='Inactive','Inactive',a.Status),a.AccountDesc,a.TaxStatus,
       1,__BATCH__,'__BATCHDATE__','9999-12-31'
FROM DimAccount a JOIN DimCustomer oldc ON oldc.SK_CustomerID=a.SK_CustomerID
JOIN p11_customer_keys k ON k.CustomerID=oldc.CustomerID
JOIN DimCustomer c ON c.SK_CustomerID=k.NewSK
WHERE a.IsCurrent=1;

CREATE TEMPORARY TABLE p11_account_latest AS
SELECT * FROM (
 SELECT s.*, ROW_NUMBER() OVER (PARTITION BY CA_ID ORDER BY CAST(CDC_DSN AS UNSIGNED) DESC) rn
 FROM tpcdi_stage.p11_b__BATCH___account s
) q WHERE rn=1;
DELETE a FROM p11_account_new a JOIN p11_account_latest s ON a.AccountID=CAST(s.CA_ID AS UNSIGNED);

INSERT INTO p11_account_new
SELECT -CAST(s.CA_ID AS SIGNED)-1,CAST(s.CA_ID AS UNSIGNED),b.SK_BrokerID,
       c.SK_CustomerID,st.ST_NAME,NULLIF(s.CA_NAME,''),CAST(NULLIF(s.CA_TAX_ST,'') AS UNSIGNED),
       1,__BATCH__,'__BATCHDATE__','9999-12-31'
FROM p11_account_latest s
JOIN DimBroker b ON b.BrokerID=CAST(s.CA_B_ID AS UNSIGNED) AND b.IsCurrent=1
JOIN DimCustomer c ON c.CustomerID=CAST(s.CA_C_ID AS UNSIGNED) AND c.IsCurrent=1
JOIN StatusType st ON st.ST_ID=s.CA_ST_ID;

CREATE TEMPORARY TABLE p11_account_guard (ok INT NOT NULL CHECK(ok=1));
INSERT INTO p11_account_guard SELECT COUNT(*)=(SELECT COUNT(*) FROM p11_account_latest)
FROM p11_account_latest s JOIN p11_account_new n ON n.AccountID=CAST(s.CA_ID AS UNSIGNED);
INSERT INTO p11_account_guard SELECT COUNT(*)=0 FROM p11_account_latest s
LEFT JOIN DimAccount a ON a.AccountID=CAST(s.CA_ID AS UNSIGNED) AND a.IsCurrent=1
WHERE (s.CDC_FLAG='I' AND a.SK_AccountID IS NOT NULL)
   OR (s.CDC_FLAG='U' AND a.SK_AccountID IS NULL);

SET @p11_account_max=(SELECT COALESCE(MAX(SK_AccountID),0) FROM DimAccount);
CREATE TEMPORARY TABLE p11_account_keys AS
SELECT AccountID,@p11_account_max+ROW_NUMBER() OVER (ORDER BY AccountID) AS NewSK
FROM p11_account_new;
UPDATE p11_account_new n JOIN p11_account_keys k USING(AccountID)
SET n.SK_AccountID=k.NewSK;
UPDATE DimAccount a JOIN p11_account_keys k USING(AccountID)
SET a.IsCurrent=0,a.EndDate='__BATCHDATE__' WHERE a.IsCurrent=1;
INSERT INTO DimAccount SELECT * FROM p11_account_new;
