-- Clause 4.6.4 and 4.4.1: consolidate all changes to one version per day.
-- Must execute in the batch transaction after phase11_prospect.sql.
CREATE TEMPORARY TABLE p11_customer_new LIKE DimCustomer;

-- A Prospect change can update a customer even without a Customer.txt row.
INSERT INTO p11_customer_new
SELECT c.* FROM DimCustomer c JOIN Prospect p
 ON c.LastName <=> p.LastName AND c.FirstName <=> p.FirstName
 AND c.AddressLine1 <=> p.AddressLine1 AND c.AddressLine2 <=> p.AddressLine2
 AND c.PostalCode <=> p.PostalCode
JOIN p11_prospect_changes pc ON pc.AgencyID=p.AgencyID
WHERE c.IsCurrent=1
  AND NOT (c.AgencyID <=> p.AgencyID AND c.CreditRating <=> p.CreditRating
       AND c.NetWorth <=> p.NetWorth AND c.MarketingNameplate <=> p.MarketingNameplate);

UPDATE p11_customer_new c JOIN Prospect p
 ON c.LastName <=> p.LastName AND c.FirstName <=> p.FirstName
 AND c.AddressLine1 <=> p.AddressLine1 AND c.AddressLine2 <=> p.AddressLine2
 AND c.PostalCode <=> p.PostalCode
SET c.AgencyID=p.AgencyID,c.CreditRating=p.CreditRating,c.NetWorth=p.NetWorth,
    c.MarketingNameplate=p.MarketingNameplate;

-- For full-image CDC updates, the last sequence wins. Insert uses a temporary
-- unique negative SK; real SKs are assigned after the complete daily set.
CREATE TEMPORARY TABLE p11_customer_latest AS
SELECT * FROM (
 SELECT s.*, ROW_NUMBER() OVER (PARTITION BY C_ID ORDER BY CAST(CDC_DSN AS UNSIGNED) DESC) rn
 FROM tpcdi_stage.p11_b__BATCH___customer s
) q WHERE rn=1;

-- Remove prospect-only candidates that also have a full customer image.
DELETE c FROM p11_customer_new c JOIN p11_customer_latest s ON c.CustomerID=CAST(s.C_ID AS UNSIGNED);

INSERT INTO p11_customer_new
SELECT -CAST(s.C_ID AS SIGNED)-1, CAST(s.C_ID AS UNSIGNED), s.C_TAX_ID, st.ST_NAME,
 s.C_L_NAME,s.C_F_NAME,NULLIF(s.C_M_NAME,''),
 CASE WHEN UPPER(s.C_GNDR) IN ('M','F') THEN UPPER(s.C_GNDR) ELSE 'U' END,
 CAST(NULLIF(s.C_TIER,'') AS UNSIGNED), CAST(s.C_DOB AS DATE),
 s.C_ADLINE1,NULLIF(s.C_ADLINE2,''),s.C_ZIPCODE,s.C_CITY,s.C_STATE_PROV,NULLIF(s.C_CTRY,''),
 CASE WHEN s.C_LOCAL_1='' THEN NULL WHEN s.C_AREA_1='' THEN CONCAT(s.C_LOCAL_1,s.C_EXT_1)
      WHEN s.C_CTRY_1='' THEN CONCAT('(',s.C_AREA_1,') ',s.C_LOCAL_1,s.C_EXT_1)
      ELSE CONCAT('+',s.C_CTRY_1,' (',s.C_AREA_1,') ',s.C_LOCAL_1,s.C_EXT_1) END,
 CASE WHEN s.C_LOCAL_2='' THEN NULL WHEN s.C_AREA_2='' THEN CONCAT(s.C_LOCAL_2,s.C_EXT_2)
      WHEN s.C_CTRY_2='' THEN CONCAT('(',s.C_AREA_2,') ',s.C_LOCAL_2,s.C_EXT_2)
      ELSE CONCAT('+',s.C_CTRY_2,' (',s.C_AREA_2,') ',s.C_LOCAL_2,s.C_EXT_2) END,
 CASE WHEN s.C_LOCAL_3='' THEN NULL WHEN s.C_AREA_3='' THEN CONCAT(s.C_LOCAL_3,s.C_EXT_3)
      WHEN s.C_CTRY_3='' THEN CONCAT('(',s.C_AREA_3,') ',s.C_LOCAL_3,s.C_EXT_3)
      ELSE CONCAT('+',s.C_CTRY_3,' (',s.C_AREA_3,') ',s.C_LOCAL_3,s.C_EXT_3) END,
 NULLIF(s.C_EMAIL_1,''),NULLIF(s.C_EMAIL_2,''),nat.TX_NAME,nat.TX_RATE,lcl.TX_NAME,lcl.TX_RATE,
 p.AgencyID,p.CreditRating,p.NetWorth,p.MarketingNameplate,1,__BATCH__,'__BATCHDATE__','9999-12-31'
FROM p11_customer_latest s JOIN StatusType st ON st.ST_ID=s.C_ST_ID
LEFT JOIN TaxRate nat ON nat.TX_ID=s.C_NAT_TX_ID
LEFT JOIN TaxRate lcl ON lcl.TX_ID=s.C_LCL_TX_ID
LEFT JOIN Prospect p ON p.LastName <=> s.C_L_NAME AND p.FirstName <=> s.C_F_NAME
 AND p.AddressLine1 <=> s.C_ADLINE1 AND p.AddressLine2 <=> NULLIF(s.C_ADLINE2,'')
 AND p.PostalCode <=> s.C_ZIPCODE;

-- Validate joins and insert/update flags before expiring any current rows.
CREATE TEMPORARY TABLE p11_customer_guard (ok INT NOT NULL CHECK(ok=1));
INSERT INTO p11_customer_guard SELECT COUNT(*)=(SELECT COUNT(*) FROM p11_customer_latest)
FROM p11_customer_latest s JOIN p11_customer_new n ON n.CustomerID=CAST(s.C_ID AS UNSIGNED);
INSERT INTO p11_customer_guard SELECT COUNT(*)=0 FROM p11_customer_latest s
LEFT JOIN DimCustomer c ON c.CustomerID=CAST(s.C_ID AS UNSIGNED) AND c.IsCurrent=1
WHERE (s.CDC_FLAG='I' AND c.SK_CustomerID IS NOT NULL)
   OR (s.CDC_FLAG='U' AND c.SK_CustomerID IS NULL);

-- Assign new unique surrogate keys without altering existing historical keys.
SET @p11_customer_max=(SELECT COALESCE(MAX(SK_CustomerID),0) FROM DimCustomer);
CREATE TEMPORARY TABLE p11_customer_keys AS
SELECT CustomerID, @p11_customer_max + ROW_NUMBER() OVER (ORDER BY CustomerID) AS NewSK
FROM p11_customer_new;
UPDATE p11_customer_new n JOIN p11_customer_keys k USING(CustomerID)
SET n.SK_CustomerID=k.NewSK,n.IsCurrent=1,n.BatchID=__BATCH__,
    n.EffectiveDate='__BATCHDATE__',n.EndDate='9999-12-31';
UPDATE DimCustomer c JOIN p11_customer_keys k USING(CustomerID)
SET c.IsCurrent=0,c.EndDate='__BATCHDATE__' WHERE c.IsCurrent=1;
INSERT INTO DimCustomer SELECT * FROM p11_customer_new;

INSERT INTO DImessages SELECT NOW(3),__BATCH__,'DimCustomer','Invalid customer tier','Alert',
 CONCAT('C_ID = ',C_ID,', C_TIER = ',C_TIER)
FROM tpcdi_stage.p11_b__BATCH___customer WHERE C_TIER NOT IN ('1','2','3');
-- Clause 4.6.4.5 measures age from the batch date in calendar years. The
-- generated C_DOB_TO and C_DOB_TY, which the audit compares this alert count
-- against, use DIGen's own clock instead: __DOBDATE__, about 430 days after
-- BatchDate.txt, and a century of 36525 days. See customer_audit_day() in
-- tpcdi/phase11_incremental.py and report/diagnostics/dob-audit-clock.md.
-- Under the calendar rule, Batch2 at SF=10 and SF=15 is one alert short.
INSERT INTO DImessages SELECT NOW(3),__BATCH__,'DimCustomer','DOB out of range','Alert',
 CONCAT('C_ID = ',C_ID,', C_DOB = ',C_DOB)
FROM tpcdi_stage.p11_b__BATCH___customer WHERE CAST(C_DOB AS DATE)<DATE_SUB('__DOBDATE__',INTERVAL 36525 DAY)
 OR CAST(C_DOB AS DATE)>'__DOBDATE__';
