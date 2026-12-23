# SF10 customer mismatches and audit timings

Trial `opt4-20261222-213652` completed all three batches. The original
Batch 2 audit passed 199 of 201 applicable checks. The original final audit
passed 256 of 258 with client exit 0. Both returned the same two mismatches.
Clause 7.2.6.7 requires every test to pass, so 855 RPS is diagnostic only.

The read-only investigation used the trial's own warehouse. All four PCRs
matched the archived timestamps. The checks below corroborate the earlier
[DimCustomer investigation](dimcustomer-sf10-sf15-investigation.md) on this
specific run. They do not establish what happened on another machine.

## Batch 2 DOB alerts

Clause 4.6.4.5 flags dates strictly before 1917-07-08 or after 2017-07-08.
All 50 dates parsed in both the mounted Batch2 Customer.txt and staging. The earliest was 1917-10-27. No date was too
old and one was in the future. The warehouse recorded one alert.
DIGen supplied C_DOB_TO = 1 and C_DOB_TY = 1, so Appendix A expected two.
The disagreement is in the expected count. Its internal generator cause
was later traced to DIGen's audit clock, and Phase 11 now follows it; see
[dob-audit-clock.md](dob-audit-clock.md). The original counters are unchanged.

## Demographic fields

Of 12,060 current customers with an AgencyID, Appendix A found 12,057
matching pairs. There were no missing assigned prospects, duplicate matches,
or discrepancies in credit rating, net worth or marketing nameplate under
the audit's NULL handling. All three excluded customer versions were from
Batch 1. Their five lookup fields compared equal individually under the
warehouse collation. Each linked prospect had a first name with trailing
spaces. Concatenation moves that padding inside the key, where it changes
the comparison. Removing only trailing first-name spaces in a diagnostic
comparison recovered all three matches.

The field-by-field comparison follows the structure of Clause 4.5.4.3.
This discrepancy depends on how trailing spaces are interpreted. Keep
the reported mismatch visible and preserve the source strings. The loader
and audit comparisons are in [09_dimcustomer.sql](../../sql/di/09_dimcustomer.sql#L179)
and [Appendix A](../../sql/di/adapted/tpcdi_audit.sql#L493).

**Root cause, found 23 December 2026.** The customer side had the padding
too. All three customers are named `Gale ` in CustomerMgmt.xml
(`<C_F_NAME>Gale </C_F_NAME>`), because DIGen's
`dicts/Given-Names.dict` lists both `Gale` and `Gale ` (line 2928).
The XML parser stripped every value (`_clean()` in
`tpcdi/customermgmt.py`), so DimCustomer held `Gale` while Prospect kept
`Gale `. The source strings now load unchanged, so both sides carry the
same padding and the concatenated keys agree. The same stripping also
removed leading and trailing spaces from 346–1,639 `CA_NAME` values per
scale factor. Batch2/3 `Account.txt` loads had always kept them.
SF=5 also has one `Gale ` customer and one `Gale ` prospect. The SF=5
audit passed even with stripping, so that customer cannot be a current,
agency-linked customer. This is inferred from the result and was not
queried.

## Timing

The intermediate and final audits took 667.75 and 661.05 seconds respectively,
or 52.4% of the 42 min 17 s runner duration. Only the intermediate audit
falls inside the PCR interval. Its time remains in the measured duration.

MariaDB 11.4.14 used a block nested loop for the demographic comparison.
The upper-cased concatenation prevents a direct lookup using the individual
Prospect columns. With 15,350 current customers and 50,059 prospects there
are 768,405,650 candidate pairs. Raising the session join cache level from
2 to 4 and join buffer from 256 KiB to 16 MiB retained the same join plan.
The altered-settings test was stopped at eight seconds, so it provides
no full timing comparison.

For a bounded estimate, three disjoint subsets selected by customer
surrogate key modulo 50 (remainders 0, 1 and 2) retained the same plan and
the entire Prospect side. The two sides of the audit count comparison
were filtered consistently. The subsets took 10.243, 10.119 and 10.036 s
for 306, 305 and 300 current customers. Scaling 30.398 s over 911 customers
to all 15,350 gives approximately **512 s** or **77%** of final audit time.
This assumes a constant cost per customer. It is an estimate for the final
warehouse, not a separately measured duration inside the original audit.

The remaining 129 top-level Appendix A branches ran separately in 174.94 s
combined. All 257 returned rows matched the archived final audit, including
the DOB mismatch. The slowest were FactMarketHistory SK_DateID (34.75 s),
SK_CompanyID (26.13 s) and SK_SecurityID (25.31 s). The date check scans
market history for both date boundaries. The company and security checks
validate each fact's effective date against its dimension.

Subtracting that standalone total from 661.05 s gives a second rough estimate
of 486 s for the demographic comparison. Separate statements and the full
UNION can have different execution plans, cache states and overhead. Report
the original audit durations and describe the dominant check as roughly
eight minutes. Do not adjust PCR times or replace official checks with probes.

Local evidence is under `results/performance/opt4-review/`. The file
`audit-times.csv` distinguishes projected and measured values. The first
pass in `timing.tsv` capped each branch at five seconds. The longer probes
in `hotspots.tsv` supersede the interrupted timings. The original run is
`results/phase13/sf10-20261222T213652Z-d30a91bd/`. The recorded Git SHA
predates the local optimizations later committed through `5c86d8e`.
