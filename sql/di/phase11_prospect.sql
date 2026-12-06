-- Phase 11, Clause 4.6.14. Run in the batch transaction before customer
-- transformation; recalculate IsCustomer only after customer updates.
-- Empty file fields represent NULL; typed comparisons occur in this table.
CREATE TEMPORARY TABLE p11_prospect_new LIKE Prospect;
INSERT INTO p11_prospect_new
SELECT p.AgencyID, d.SK_DateID, d.SK_DateID, __BATCH__, 0,
       p.LastName, p.FirstName, NULLIF(p.MiddleInitial,''), NULLIF(p.Gender,''),
       NULLIF(p.AddressLine1,''), NULLIF(p.AddressLine2,''), NULLIF(p.PostalCode,''),
       p.City, p.State, NULLIF(p.Country,''), NULLIF(p.Phone,''),
       CAST(NULLIF(p.Income,'') AS UNSIGNED), CAST(NULLIF(p.NumberCars,'') AS UNSIGNED),
       CAST(NULLIF(p.NumberChildren,'') AS UNSIGNED), NULLIF(p.MaritalStatus,''),
       CAST(NULLIF(p.Age,'') AS UNSIGNED), CAST(NULLIF(p.CreditRating,'') AS UNSIGNED),
       NULLIF(p.OwnOrRentFlag,''), NULLIF(p.Employer,''),
       CAST(NULLIF(p.NumberCreditCards,'') AS UNSIGNED), CAST(NULLIF(p.NetWorth,'') AS UNSIGNED),
       NULLIF(CONCAT_WS('+',
          CASE WHEN CAST(NULLIF(p.NetWorth,'') AS UNSIGNED)>1000000 OR CAST(NULLIF(p.Income,'') AS UNSIGNED)>200000 THEN 'HighValue' END,
          CASE WHEN CAST(NULLIF(p.NumberChildren,'') AS UNSIGNED)>3 OR CAST(NULLIF(p.NumberCreditCards,'') AS UNSIGNED)>5 THEN 'Expenses' END,
          CASE WHEN CAST(NULLIF(p.Age,'') AS UNSIGNED)>45 THEN 'Boomer' END,
          CASE WHEN CAST(NULLIF(p.Income,'') AS UNSIGNED)<50000 OR CAST(NULLIF(p.CreditRating,'') AS UNSIGNED)<600 OR CAST(NULLIF(p.NetWorth,'') AS UNSIGNED)<100000 THEN 'MoneyAlert' END,
          CASE WHEN CAST(NULLIF(p.NumberCars,'') AS UNSIGNED)>3 OR CAST(NULLIF(p.NumberCreditCards,'') AS UNSIGNED)>7 THEN 'Spender' END,
          CASE WHEN CAST(NULLIF(p.Age,'') AS UNSIGNED)<25 AND CAST(NULLIF(p.NetWorth,'') AS UNSIGNED)>1000000 THEN 'Inherited' END
       ), '')
FROM tpcdi_stage.p11_b__BATCH___prospect p JOIN DimDate d ON d.DateValue='__BATCHDATE__';

-- The comparison deliberately excludes IsCustomer and all technical fields.
CREATE TEMPORARY TABLE p11_prospect_changes (AgencyID VARCHAR(30) PRIMARY KEY);
INSERT INTO p11_prospect_changes
SELECT n.AgencyID FROM p11_prospect_new n JOIN Prospect p USING(AgencyID)
WHERE NOT (p.LastName <=> n.LastName AND p.FirstName <=> n.FirstName
 AND p.MiddleInitial <=> n.MiddleInitial AND p.Gender <=> n.Gender
 AND p.AddressLine1 <=> n.AddressLine1 AND p.AddressLine2 <=> n.AddressLine2
 AND p.PostalCode <=> n.PostalCode AND p.City <=> n.City AND p.State <=> n.State
 AND p.Country <=> n.Country AND p.Phone <=> n.Phone AND p.Income <=> n.Income
 AND p.NumberCars <=> n.NumberCars AND p.NumberChildren <=> n.NumberChildren
 AND p.MaritalStatus <=> n.MaritalStatus AND p.Age <=> n.Age
 AND p.CreditRating <=> n.CreditRating AND p.OwnOrRentFlag <=> n.OwnOrRentFlag
 AND p.Employer <=> n.Employer AND p.NumberCreditCards <=> n.NumberCreditCards
 AND p.NetWorth <=> n.NetWorth);

INSERT INTO DImessages SELECT NOW(3), __BATCH__, 'Prospect', 'Source rows', 'Status', COUNT(*) FROM p11_prospect_new;
INSERT INTO DImessages SELECT NOW(3), __BATCH__, 'Prospect', 'Updated rows', 'Status', COUNT(*) FROM p11_prospect_changes;
INSERT INTO DImessages SELECT NOW(3), __BATCH__, 'Prospect', 'Inserted rows', 'Status', COUNT(*)
FROM p11_prospect_new n LEFT JOIN Prospect p USING(AgencyID) WHERE p.AgencyID IS NULL;

UPDATE Prospect p JOIN p11_prospect_new n USING(AgencyID)
LEFT JOIN p11_prospect_changes changed USING(AgencyID)
SET p.SK_RecordDateID=n.SK_RecordDateID,
    p.SK_UpdateDateID=IF(changed.AgencyID IS NULL,p.SK_UpdateDateID,n.SK_UpdateDateID),
    p.BatchID=__BATCH__, p.LastName=n.LastName, p.FirstName=n.FirstName,
    p.MiddleInitial=n.MiddleInitial, p.Gender=n.Gender, p.AddressLine1=n.AddressLine1,
    p.AddressLine2=n.AddressLine2, p.PostalCode=n.PostalCode, p.City=n.City,
    p.State=n.State, p.Country=n.Country, p.Phone=n.Phone, p.Income=n.Income,
    p.NumberCars=n.NumberCars, p.NumberChildren=n.NumberChildren,
    p.MaritalStatus=n.MaritalStatus, p.Age=n.Age, p.CreditRating=n.CreditRating,
    p.OwnOrRentFlag=n.OwnOrRentFlag, p.Employer=n.Employer,
    p.NumberCreditCards=n.NumberCreditCards, p.NetWorth=n.NetWorth,
    p.MarketingNameplate=n.MarketingNameplate;

INSERT INTO Prospect SELECT n.* FROM p11_prospect_new n
LEFT JOIN Prospect p USING(AgencyID) WHERE p.AgencyID IS NULL;
