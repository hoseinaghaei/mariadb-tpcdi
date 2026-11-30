-- Phase 9, Clauses 2.2.2.6 and 4.5.11. Auxiliary tables stay outside the DW.
CREATE DATABASE IF NOT EXISTS tpcdi_stage;
-- Physical lookup indexes also keep the independent verifier set-based.
CREATE INDEX IF NOT EXISTS ix_p9_dimsecurity_asof
    ON DimSecurity(Symbol, EffectiveDate, EndDate);
CREATE INDEX IF NOT EXISTS ix_p9_dimdate_value ON DimDate(DateValue);
CREATE INDEX IF NOT EXISTS ix_p9_financial_company ON Financial(SK_CompanyID);
DROP TABLE IF EXISTS tpcdi_stage.p9_market;
CREATE TABLE tpcdi_stage.p9_market (
    DM_DATE DATE NOT NULL,
    DM_S_SYMB VARCHAR(15) NOT NULL,
    DM_CLOSE DECIMAL(8,2) NOT NULL CHECK (DM_CLOSE > 0),
    DM_HIGH DECIMAL(8,2) NOT NULL,
    DM_LOW DECIMAL(8,2) NOT NULL,
    DM_VOL BIGINT NOT NULL CHECK (DM_VOL >= 0),
    PRIMARY KEY (DM_S_SYMB, DM_DATE),
    CHECK (DM_LOW > 0 AND DM_LOW <= DM_CLOSE AND DM_CLOSE <= DM_HIGH)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- LF is portable to both source terminators. Only the last field may have CR.
LOAD DATA INFILE '__STAGING__/DailyMarket.txt'
INTO TABLE tpcdi_stage.p9_market
FIELDS TERMINATED BY '|' LINES TERMINATED BY '\n'
(DM_DATE, DM_S_SYMB, DM_CLOSE, DM_HIGH, DM_LOW, @volume)
SET DM_VOL = TRIM(TRAILING '\r' FROM @volume);

DROP TABLE IF EXISTS tpcdi_stage.p9_dates;
CREATE TABLE tpcdi_stage.p9_dates (
    DateValue DATE PRIMARY KEY, SK_DateID BIGINT NOT NULL
) ENGINE=InnoDB;
INSERT INTO tpcdi_stage.p9_dates SELECT DateValue, SK_DateID FROM DimDate;

DROP TABLE IF EXISTS tpcdi_stage.p9_security;
CREATE TABLE tpcdi_stage.p9_security (
    Symbol VARCHAR(15) NOT NULL, EffectiveDate DATE NOT NULL,
    EndDate DATE NOT NULL, SK_SecurityID BIGINT NOT NULL,
    SK_CompanyID BIGINT NOT NULL, CompanyID BIGINT NOT NULL,
    Dividend DECIMAL(10,2) NOT NULL,
    PRIMARY KEY (Symbol, EffectiveDate)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT INTO tpcdi_stage.p9_security
SELECT s.Symbol, s.EffectiveDate, s.EndDate, s.SK_SecurityID,
       s.SK_CompanyID, c.CompanyID, s.Dividend
FROM DimSecurity s JOIN DimCompany c ON c.SK_CompanyID = s.SK_CompanyID;

-- Fiscal quarters in this input are calendar quarters (audit Financial dates).
-- Normalize through CompanyID: a changed surrogate key must not lose EPS.
DROP TABLE IF EXISTS tpcdi_stage.p9_financial;
CREATE TABLE tpcdi_stage.p9_financial (
    CompanyID BIGINT NOT NULL, QuarterID INT NOT NULL,
    EPS DECIMAL(10,2) NOT NULL, PRIMARY KEY (CompanyID, QuarterID)
) ENGINE=InnoDB;
INSERT INTO tpcdi_stage.p9_financial
SELECT c.CompanyID, f.FI_YEAR * 4 + f.FI_QTR, f.FI_BASIC_EPS
FROM Financial f JOIN DimCompany c ON c.SK_CompanyID = f.SK_CompanyID;

-- Each financial quarter contributes to the following four market quarters.
-- This small indexed relation avoids a correlated financial lookup per day.
DROP TABLE IF EXISTS tpcdi_stage.p9_earnings;
CREATE TABLE tpcdi_stage.p9_earnings (
    CompanyID BIGINT NOT NULL, QuarterID INT NOT NULL,
    EPS DECIMAL(12,2) NOT NULL, PRIMARY KEY (CompanyID, QuarterID)
) ENGINE=InnoDB;
INSERT INTO tpcdi_stage.p9_earnings
SELECT f.CompanyID, f.QuarterID + n.n, SUM(f.EPS)
FROM tpcdi_stage.p9_financial f
CROSS JOIN (SELECT 1 n UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4) n
GROUP BY f.CompanyID, f.QuarterID + n.n;

DROP TABLE IF EXISTS tpcdi_stage.p9_result;
CREATE TABLE tpcdi_stage.p9_result LIKE FactMarketHistory;
ALTER TABLE tpcdi_stage.p9_result ADD PRIMARY KEY (SK_SecurityID, SK_DateID);
DROP TABLE IF EXISTS tpcdi_stage.p9_alerts;
CREATE TABLE tpcdi_stage.p9_alerts LIKE DImessages;
