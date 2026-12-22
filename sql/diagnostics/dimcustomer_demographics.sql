-- Aggregate-only diagnostic. The sole DDL creates a connection-local
-- temporary table, which disappears when the session ends. It does not
-- modify the benchmark warehouse or print customer names or identifiers.
-- Uses the same concatenation, NULL and collation semantics as Appendix A.
CREATE TEMPORARY TABLE diag_prospect_keys (
  match_key VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_uca1400_ai_ci,
  KEY ix_match(match_key)
) AS
SELECT AgencyID,CreditRating,NetWorth,MarketingNameplate,
 UPPER(CONCAT(FirstName,LastName,AddressLine1,COALESCE(AddressLine2,''),PostalCode)) match_key
FROM Prospect;

SELECT 'audit_matching_pairs',COUNT(*) FROM DimCustomer c JOIN diag_prospect_keys p
 ON p.match_key=UPPER(CONCAT(c.FirstName,c.LastName,c.AddressLine1,COALESCE(c.AddressLine2,''),c.PostalCode))
 AND COALESCE(c.CreditRating,0)=COALESCE(p.CreditRating,0)
 AND COALESCE(c.NetWorth,0)=COALESCE(p.NetWorth,0)
 AND COALESCE(c.MarketingNameplate,'')=COALESCE(p.MarketingNameplate,'')
WHERE c.IsCurrent=1;

SELECT 'customers_with_agency',COUNT(*) FROM DimCustomer
WHERE AgencyID IS NOT NULL AND IsCurrent=1;

SELECT 'customers_with_agency_but_no_concat_match',COUNT(*) FROM DimCustomer c
LEFT JOIN diag_prospect_keys p
 ON p.match_key=UPPER(CONCAT(c.FirstName,c.LastName,c.AddressLine1,COALESCE(c.AddressLine2,''),c.PostalCode))
WHERE c.IsCurrent=1 AND c.AgencyID IS NOT NULL AND p.AgencyID IS NULL;

-- Count direct agency links where component-wise comparisons agree but the
-- concatenated strings used by the audit do not. Additional counts isolate
-- trailing spaces and avoid publishing identifying values.
SELECT 'same_agency_component_match_concat_mismatch',COUNT(*) FROM DimCustomer c
JOIN Prospect p ON p.AgencyID=c.AgencyID
WHERE c.IsCurrent=1 AND p.LastName <=> c.LastName AND p.FirstName <=> c.FirstName
 AND p.AddressLine1 <=> c.AddressLine1 AND p.AddressLine2 <=> c.AddressLine2
 AND p.PostalCode <=> c.PostalCode
 AND NOT (UPPER(CONCAT(c.FirstName,c.LastName,c.AddressLine1,COALESCE(c.AddressLine2,''),c.PostalCode))
      <=> UPPER(CONCAT(p.FirstName,p.LastName,p.AddressLine1,COALESCE(p.AddressLine2,''),p.PostalCode)));

SELECT 'prospect_first_name_has_trailing_spaces',COUNT(*) FROM DimCustomer c
JOIN Prospect p ON p.AgencyID=c.AgencyID
WHERE c.IsCurrent=1 AND p.LastName <=> c.LastName AND p.FirstName <=> c.FirstName
 AND p.AddressLine1 <=> c.AddressLine1 AND p.AddressLine2 <=> c.AddressLine2
 AND p.PostalCode <=> c.PostalCode
 AND NOT (UPPER(CONCAT(c.FirstName,c.LastName,c.AddressLine1,COALESCE(c.AddressLine2,''),c.PostalCode))
      <=> UPPER(CONCAT(p.FirstName,p.LastName,p.AddressLine1,COALESCE(p.AddressLine2,''),p.PostalCode)))
 AND LENGTH(p.FirstName)<>LENGTH(RTRIM(p.FirstName));
