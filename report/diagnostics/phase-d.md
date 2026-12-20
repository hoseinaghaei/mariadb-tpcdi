# Phase D — corrected incremental earnings and historical watches

The archived December 17–18 observations used the earlier implementation. Preserve their classifications for replay. Use the corrected trials separately, since both the workload and verification changed. The [file hashes](phase-d.sha256) identify the two transformations and verifier changes in this uncommitted working tree.

## Implementation and regression criteria

- The market loader requests each distinct natural issuer and market quarter once. It sums all matching financial rows across company versions, preserving equal EPS values from distinct quarters. A higher precision dividend in the division avoids early rounding. Missing and zero earnings still produce a null ratio and an alert.
- The verifier uses the security's issuer and year/quarter comparisons to select four preceding quarters independently for each incremental fact. Python Decimal rounds to cents with half ties away from zero. Incorrect values, missing rows and unexpected nulls fail verification. This checks stored ratios against Financial. Source-to-Financial validation remains separate.
- Historical watches are ordered by event time and source sequence within natural customer and symbol. Each activation looks ahead one event before dimension resolution. A following cancellation supplies the removal date. This assumes valid alternating events and preserves the existing inclusive dimension boundary rule. Missing security references remain a separate source problem.

## Controlled SQL checks

The [Phase C probe](sql-probe.json) measured the original queries. The [corrected probe](phase-d-probe.json) uses the same reconstructed inputs. These are isolated functional checks on local MariaDB 10.11, separate from timed Docker trials. The Phase C Python source model still describes the original defect for comparison.

| Scale | Incremental rows | Original discrepancies | Corrected discrepancies |
|---|---:|---:|---:|
| 3 | 3,576 | 2,638 | 0 |
| 4 | 5,168 | 4,024 | 0 |
| 5 | 6,760 | 5,207 | 0 |

The two-episode watch fixture now produces only (1,2) and (3,4). The shared issuer fixture returns 10.00 for all three symbols. For offline and local SQL checks use the repository root.

```sh
sha256sum -c report/diagnostics/phase-d.sha256
python3 -B -m unittest discover -s tests -v
python3 -B -m scripts.probe_transform_sql
python3 -B -m scripts.probe_transform_sql /path/to/sf3 /path/to/sf4 /path/to/sf5
```

The optional probe requires local MariaDB client, install and server utilities. It creates a private temporary data directory with TCP disabled. Generated sources are required only for the last command.

The extended fixture reopens a watch at its prior cancellation timestamp after a customer version change. The first episode retains its original customer key. The second uses the new key and remains open. A market fixture checks two dates, equal quarterly EPS, a change of company key, prior-year and current-quarter exclusions, half-cent rounding, zero and absent earnings and two alerts.

## Input integrity and recovery

The first SF 3 attempt `sf3-20261219T181454Z-7d68b4ac` reached PCR 1. Phase 2's 17 checks passed, but the stricter Phase 11 reader rejected the first trade flag in Batch 2. Visibility shutdown subsequently reported no second query. The earlier CDC error triggered the failure. No performance score is available.

The original Phase C input contained 96 leading NUL bytes in `Batch2/Trade.txt`. A separate DIGen 1.1.0 generation produced a valid 55,294-byte file with 570 rows. Every other generated file matched byte for byte except the generator report. The 55,390-byte original matched the new file after the first 96 bytes. The cause of the prefix is unknown. Neither file was edited. Both volumes and the failed trial are preserved.

The runner now checks the layouts and CDC sequences of both incremental batches before starting historical work. Those checks occur before PCR 0. Phase 11 retains its original checks. The optional source suffix selects a separate existing volume in the measurement, staging and verification processes. The warehouse trial name remains independent. Use a new trial name for each rerun.

```sh
python3 -B measure_di.py --scale 3 --trial next3 --source-suffix phase-d
python3 -B measure_di.py --scale 4 --trial next4
```

On this machine the valid SF 3 source is `tpcdi-staging-sf3-phase-d`. The default SF 3 volume is preserved for diagnosis and should not be used for a new trial. SF 4 uses the default volume. On a clean installation with valid default inputs, omit the source suffix.

## Corrected observations on 19 December 2026

| Trial | Historical / update 1 / update 2 seconds | Incremental P/E verified | Subsequent audit | Provisional RPS |
|---|---|---:|---:|---:|
| `sf3-20261219T183110Z-3a2d743e` | 442 / 489 / 692 | 3,576 | 258/258 | 336 |
| `sf4-20261219T190729Z-d467db45` | 690 / 772 / 1,028 | 5,168 | 258/258 | 364 |

Both passed all nine Phase 11 checks with zero market discrepancies, four PCRs, 24 validation rows at each checkpoint and complete subsequent audit coverage. Visibility 1 ran twice in each trial and Visibility 2 ran 18 and 27 times respectively. Both passed the recorded timing checks. Independent Decimal checks using the raw reports and PCRs gave 336.5996556632 and 364.2199835145 before truncation. Offline replay reproduced the saved measurements exactly.

The initial incomplete SF 3 observation remains invalid. The two corrected scores remain provisional because the complete original audit result and client status are unavailable. Early audit loading, intermediate audit time, whole-second PCR values, inclusive historical watch boundaries and the closing-trade batch convention remain documented limitations.
