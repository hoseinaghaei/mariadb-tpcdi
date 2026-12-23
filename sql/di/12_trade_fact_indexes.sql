-- Phase 8: auxiliary indexes the four transformations share (Clause 7.2.3.2).
-- Run once, before the transformations start in parallel. An index built
-- while another session reads the table waits for that session's metadata
-- lock, and every later reader queues behind it.
USE tpcdi;

-- Both creation and closing timestamps look up the 86,400-row time dimension.
CREATE INDEX IF NOT EXISTS ix_p8_time_value ON tpcdi.DimTime (TimeValue);
CREATE INDEX IF NOT EXISTS ix_p8_account_asof ON tpcdi.DimAccount (AccountID, EffectiveDate, EndDate);
-- The DimDate and DimSecurity lookups use indexes Phase 6 builds, because
-- Phase 9 reads those tables at the same time as this phase.
