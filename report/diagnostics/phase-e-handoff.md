# MariaDB TPC-DI — audit and timing evidence, 20 December 2026

## What we can already reproduce

These individual observations use the corrected incremental earnings and historical watch logic. SF 4 comes from the earlier corrected pilot and is labelled separately. The table is a progress snapshot, not the final paired comparison.

| SF | Trial | Historical | Update 1 | Update 2 | PCR 0–3 | Audit after Batch 3 | Provisional RPS |
|---|---|---:|---:|---:|---:|---:|---:|
| 3 | E1 | 311 s | 391 s | 748 s | 24m 10s | 258/258 | 401 |
| 4 | D pilot | 690 s | 772 s | 1,028 s | 41m 30s | 258/258 | 364 |
| 5 | E1 | 710 s | 792 s | 1,060 s | 42m 42s | 258/258 | 451 |
| 8 | E1 | 1,354 s | 1,320 s | Never ran | Incomplete | No final audit | Excluded |

The three completed runs each passed nine Phase 11 checks. Their archived audit rows come from subsequent verification with complete expected coverage. The logs also report 258/258 at the original final audit. Early loading of audit data, the intermediate audit, timestamp precision and the closing-trade batch convention limit claims of official compliance.

## Interpreting the Batch 2 failure

The integrated implementation commits the batch before auditing it. In `tpcdi/phase11_incremental.py`, `_audit` checks Batch 0–2 rows and global checks except those named in `FUTURE_GLOBAL` in `tpcdi/phase10_historical.py`. The client still prints mismatches for future checks. The line reporting whether applicable checks passed determines whether Batch 3 runs.

SF 3 and SF 5 both showed 215/235 OK at Batch 2. All 20 mismatches were deferred. Both passed 258/258 after Batch 3. SF 8 showed 213/235. Of 22 mismatches, two were blocking.

- **DimCustomer row count, Batch 1.** Appendix A requires at least 12,224 + 3,472 + 1,736 − 0 = 17,432 rows. The source had 17,432 relevant actions on 17,431 distinct customer-days. One customer-day had two actions. The historical daily consolidation produced 17,431 rows as expected from the source. Check clauses 4.4.1.5.1–2 and the C_ID_HIST expectation before changing this logic.
- **DimCustomer demographic fields, global.** Investigate the join with Prospect after Batch 2. Compare the number of matching prospects per current customer, missing matches, and differences in credit rating, net worth and marketing nameplate. The cause remains open.

The later missing Batch 3 staging table is a consequence of stopping. A diagnostic mode could report every mismatch and continue, while retaining a failed status for the affected run. Keep the official SQL, failed rows and measured execution separate from any such diagnostic. A different team's run needs its scale, revision and applicable failure rows before attributing the same cause.

## Where time went

At SF 5, historical fact loading took 381.55 s and market history 243.93 s, together about 88% of the 710 s historical interval. Both updates together took 1,852 s of the 2,562 s measured total. The second includes the intermediate audit. The measured total excludes setup and final verification, so the end-to-end command took longer.

For the next diagnostic, time each incremental SQL file, the intermediate audit and final verification separately. Inspect the slowest statements and actual row counts before changing indexes. Preserve PCR timing and report all attempts. The SF 3, 4 and 5 updates were under 1,800 s, so speeding them up reduces elapsed time without changing their scoring denominators.

## Evidence identifiers

- SF 3 E1 — `sf3-20261219T231211Z-36751c42`
- SF 4 D pilot — `sf4-20261219T190729Z-d467db45`
- SF 5 E1 — `sf5-20261219T210806Z-999aab50`
- SF 8 E1 — `sf8-20261219T220513Z-0667d9ea`

The accompanying ZIP includes PCR values, subsequent audit rows, generator reports, measurement JSON, selected log lines and the SF 8 aggregate comparison. It excludes customer-level input, credentials and full execution logs.
