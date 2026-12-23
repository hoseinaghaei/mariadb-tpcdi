# Phase B source checks, 19 December 2026

**Decision.** Keep SF 6 and both SF 7 observations excluded. Preserve the watch guard and the calendar DOB predicate. No ETL, generator, audit or scoring change is justified by these discrepancies.

> **Superseded for DOB, 23 December 2026.** The offset model below was confirmed at every scale factor from 3 to 20. Phase 11 now raises Batch2/3 DOB alerts on DIGen's clock; see [dob-audit-clock.md](dob-audit-clock.md).

## Evidence and reproduction

The original staging volumes were unavailable in the active Docker context. We generated isolated copies with DIGen 1.1.0, image `tpcdi-digen:jre8` (ID `sha256:139ba899d78c76d133106bcb4f7be11af6485c3c5df48e25d8805fbb5130cc0e`). This was a file check without a warehouse or timed run. The three generation totals matched the original reports at SF 6 (9,443,149 / 40,317 / 40,283) and SF 7 (11,077,714 / 47,135 / 47,072). Byte identity is unknown.

From the project root, supply a generated directory containing the DIGen report and Batch1 through Batch3. The optional log is stdout from that same generation. Omit it to run only the published rules.

```sh
python3 -B scripts/check_source_consistency.py /path/to/sf6 --generator-log /path/to/digen6.log
python3 -B scripts/check_source_consistency.py /path/to/sf7 --generator-log /path/to/digen7.log
```

Exit 0 means these checks agree, 1 means discrepancies (both copies), and 2 indicates input errors. See [check6.json](check6.json) and [check7.json](check7.json). The checker assumes the v1.1.0 layout and does not replace source verification, temporal joins or Appendix A.

## Watch activations

We read fixed-width SEC records across all 203 quarters and matched each quarterly count against FW_SEC. WatchHistory totals matched WH_RECORDS. A symbol must occur somewhere in FINWIRE for a security lookup to succeed. Its presence does not guarantee a current or date-valid version.

| SF | SEC rows | Distinct symbols | Missing activations B1 | B2 | B3 |
|---|---:|---:|---:|---:|---:|
| 6 | 4,800 | 4,398 | 10 | 4 | 13 |
| 7 | 5,600 | 5,198 | 0 | 0 | 0 |

At SF 6 the four missing activations among 4,138 Batch 2 events have suffixes GNE, GNG, GNI and GNK, matching the saved rollback check. All follow the maximum SEC suffix GND. The eight absent customers in that snapshot were pending inserts. Batch 3 was never executed. The historical inner join in `sql/di/15_factwatches.sql` risks silently dropping unmatched activations. The incremental guard protects against that loss. See clauses 4.6.6.1 and 4.6.11.3 and `sql/di/phase11_watches.sql`.

A possible mechanism in the licensed PDGF sources is that MergeUpdateBlackBox passes a security update ID one below the composite ID, while WatchHistoryBlackBox and FinwireSecSymbolGenerator use the full range configured in tpc-di-schema.xml. The final IDs would be 201 versus 202. We did not trace individual symbol assignments, so this explanation remains a hypothesis.

## Incremental customer DOB

Clause 4.6.4.5 and `sql/di/phase11_customer.sql` use strict bounds at the batch date and 100 calendar years earlier. The oldest SF 7 Batch 3 DOB was 12 September 1917, after the cutoff of 9 July 1917. Neither update at either scale had future dates or calendar age violations.

| SF | Batch | Customers | Update ID | Modeled day | Calendar too old | Audit too old | Model too old |
|---|---:|---:|---:|---|---:|---:|---:|
| 6 | 2 | 30 | 435 | 2018-09-15 | 0 | 1 | 1 |
| 6 | 3 | 30 | 436 | 2018-09-16 | 0 | 1 | 1 |
| 7 | 2 | 35 | 432 | 2018-09-12 | 0 | 0 | 0 |
| 7 | 3 | 35 | 433 | 2018-09-13 | 0 | 1 | 1 |

The licensed PDGF configuration `config/tpc-di-Audit/Customer-Audit.xml` (lines 31–42 and 194–206) accounts for historical updates in the batch label but resets the offset for the audit clock. We modeled 7 July 2017 plus the absolute customer update ID in days, then subtracted 36,525 days using the PDGF century constant. Keeping the published batch date and changing only the century length still gave zero throughout. The offset model explains all four counters without instrumenting DIGen. SF 6 values are file predictions only.

Run these checks before the next candidate trial and retain any discrepancies alongside the experimental results. Never adjust source files or expected counts to qualify a trial.
