# Phase 13 measurement

The calculator turns saved run evidence into the TPC-DI v1.1.0 performance
metric. The tests use synthetic evidence. The experiment results will come
from the integrated three-batch runner.

| Input | Source | Python argument |
|---|---|---|
| Three source counts | Original DIGen report, `TotalRecords for Batch1` through `Batch3` (§6.3) | Report text, including `End Time` |
| Four completion timestamps | Appendix B PCR rows in `DImessages` (§7.5.1) | Pairs of BatchID and database datetime |
| Audit status and results | Final Appendix A client exit code and full output after Batch 3 (§7.2.6) | Exit code and triples of Test, Batch, and Result, with SQL NULL mapped to `None` |
| Audit coverage | Expected Test/Batch pairs for the final appendix revision and run configuration | An independently established list of pairs |

`measure_run` checks the audit and calculates the result. The caller supplies
all evidence from the same run and verifies audit coverage independently of
the rows being scored. `calculate_performance` exposes the arithmetic for
testing. Both calls return per-batch source row counts, raw elapsed seconds,
elapsed seconds rounded up to tenths (§7.1.1), and the rates used by §§7.5–7.6.
The score uses exact rational arithmetic through the final integer truncation.

When the DIGen report includes `TotalRecords all Batches:`, its value must
equal the sum of Batches 1–3. Reports with an `End Time` and all three
per-batch counts can omit the aggregate. Source-count and PCR batch IDs must
be integers.

## Reproduce the synthetic example

```bash
python3 -B -m unittest discover -s tests -p test_phase13_measure.py -v
```

The historical batch processes 1,000,000 rows in 100 seconds. The updates
process 18,000 and 36,000 rows in 10 and 20 seconds. The rates used for the
score are 10,000, 10, and 20 rows per second, respectively. The expected
integer score is 316.

```bash
python3 -B - <<'PY'
from datetime import datetime, timedelta
from tpcdi.phase13_measure import measure_run

report = """End Time: 2026-12-06T00:01:00+0000
TotalRecords for Batch1: 1000000
TotalRecords for Batch2: 18000
TotalRecords for Batch3: 36000
TotalRecords all Batches: 1054000
"""
start = datetime(2026, 12, 6)
pcrs = [(batch_id, start + timedelta(seconds=seconds))
        for batch_id, seconds in enumerate((0, 100, 110, 130))]
audit = dict(audit_exit_code=0, audit_rows=[("Synthetic check", None, "OK")],
             expected_audit_checks=[("Synthetic check", None)])

print(measure_run(report, pcrs, **audit).tpc_di_rps)  # 316
try:
    measure_run(report.replace("Batch1: 1000000", "Batch1: 10000000"), pcrs, **audit)
except ValueError as error:
    print(error)
PY
```

## Collect and reproduce

Use Python 3.12 from the repository root. Live modes need Docker and the
project images. For a fresh run, supply an existing verified
`tpcdi-staging-sf3` volume with `/sf3/digen_report.txt` at its root.
DIGen 1.1.0 appends a numeric rate and `records/second` to the aggregate
line. The parser accepts that suffix and still checks the count.

```bash
python3 measure_di.py --scale 3
python3 measure_di.py --scale 3 --collect-only
python3 measure_di.py --replay results/phase13/sf3-20261217T184151Z-42486008
python3 measure_di.py --export results/phase13.csv
python3 -B -m unittest discover -s tests -v
```

Choose the first command only for a fresh warehouse. It refuses an existing
`tpcdi-dw-sf3` volume or `tpcdi-mariadb-sf3` container, including a stopped
container. Avoid concurrent Docker changes. The worker blocks Phase 3
cleanup commands, never invokes generation and has no interactive input.
It calls Phase 10 with `defer_audit=True` and immediately calls Phase 11,
which owns both updates and the visibility thread. Phase 10 also writes
its own timestamped report under `results/`.

Collect-only reads the running project warehouse. Its environment, source
checks and verification describe the collection time. It cannot establish
the original process exit, continuity, session identity, machine state or
whether today's source files were loaded. Missing staging prevents scoring
but still allows inspection of database evidence.

Each live attempt creates `results/phase13/sf<SF>-<UTC>-<nonce>/`.
Failed attempts retain available files. The directory is ignored by Git.
Keep a copy of the complete directory with the matching code revision.

| File | Contents |
|---|---|
| metadata.json | UTC collection window, command, Git state, environment, process exits, client diagnostics and warnings |
| execution.log | Combined source verification, workload and Phase 11 verification output |
| digen_report.txt | Original bytes from staging mounted read-only |
| pcr.tsv, server.tsv | Batch and timestamp, server version and declared fractional digits |
| validation.tsv, visibility.tsv | Message identities by batch or query type and timestamp |
| expected.json | Independently expanded audit pairs and expected message patterns |
| audit.tsv, audit-status.json | Subsequent Appendix A output and coverage, process status and errors |
| measurement.json, summary.md | Exact results and readable run record |

Client TSV files have no header. Appendix A columns are Test, Batch, Result
and Description. SQL NULL appears as `NULL`. The client runs the unchanged
adapted query in `PIPES_AS_CONCAT` mode. Phase 11 reports totals and failures
in the log but its public interface discards the original full output and
client code. The collector runs Appendix A again as the first database
query after the worker exits. The Phase 11 verifier runs separately.

Coverage compares multisets, including duplicates. The collector reads
literal labels and batch restrictions from Appendix A, expands validation
reports over batches 0–3 and derives row-count and joined checks from
Appendix B sources for batches 1–3 and global visibility checks. Review the
expansion if the SQL changes. Visibility counts require complete Appendix C
message groups at distinct timestamps. A collision or incomplete group
makes the execution count uncertain. Recorded intervals from PCR 1 to
first Visibility 1, through Visibility 2 starts to PCR 3 must each be
0–300 seconds. A final Visibility 1 must appear at or after PCR 3.

Replay reads the saved inputs and recomputes without Docker. Rational values
are strings such as `199/10`. CSV export creates a new file, with one row per
attempt and decimal approximations for plotting. Use a fresh filename for
each export. Never average repetitions. The 1,800-second floor can obscure
changes in update speed, so report both measured intervals alongside rates.

## Interpretation and limitations

- **Execution** records the workload process outcome. Check the separate
  source and Phase 11 verifier exits as well.
- **Arithmetic** uses only DIGen counts and persisted PCRs. Invalid inputs,
  failed execution, failed checks or a failed verification audit block a
  score. An invalid measurement exits with status 1.
- **Audit evidence** describes the subsequent query only. Missing or
  mismatched coverage cannot establish completeness. Even a complete
  successful rerun leaves the original audit unavailable. The runner uses
  `calculate_performance` for provisional diagnostics and reserves
  `measure_run` for evidence including the original final audit. A provisional
  calculation exits with status 0 and leaves the accepted CSV column empty.
- **Compliance** remains unestablished. Historical processing loads audit
  data early. The intermediate audit stays inside PCR 2–3 with no time
  deducted. DATETIME(3) storage cannot establish tenth-second timing when
  Appendix B uses plain CURRENT_TIMESTAMP. DimTrade uses the agreed
  closing-batch interpretation. The original incremental P/E and historical watch
  pairing issues were corrected for [Phase D](../diagnostics/phase-d.md).
  Earlier observations retain their original implementation and limitations.

## SF=3 development evidence, 17 December 2026

Run `sf3-20261217T184151Z-42486008` started from PCR 0 at
`2026-12-17 18:42:12.000`. The table uses database clock values from
that date. All four fractional parts were zero.

| Batch | PCR | Source records | Raw s | Rounded s | Effective s | Records/s |
|---|---|---:|---:|---:|---:|---:|
| Historical | 18:47:15.000 | 4,539,962 | 303 | 303.0 | 303 | 14,983.372937 |
| Update 1 | 18:53:27.000 | 19,900 | 372 | 372.0 | 1,800 | 11.055556 |
| Update 2 | 19:01:49.000 | 19,855 | 502 | 502.0 | 1,800 | 11.030556 |

Update 2 supplied the smaller rate. Both updates fell below the floor.
An independent 60-digit Decimal calculation on the raw files gave
`sqrt((4539962 / 303) × (19855 / 1800)) = 406.540191856…`, truncating
to **406 provisional TPC_DI_RPS**.

The original log reports 258/258 OK. The subsequent verification returned
all expected pairs with no extras. Each batch including initialization
had 24 validation messages. Visibility 1 produced 44 messages across two
executions. Visibility 2 produced 252 across 14 executions. The first
Visibility 1 followed PCR 1 by 3 seconds, the first Visibility 2 followed
14 seconds later, successive Visibility 2 starts were at most 64 seconds
apart and the last preceded PCR 3 by 33 seconds. Final Visibility 1 and
PCR 3 share the same recorded second.

## Separate warehouses for repetitions

```bash
python3 measure_di.py --scale 3 --trial repeat2
python3 measure_di.py --scale 3 --trial repeat2 --collect-only
```

The first command creates a new named trial only if both Docker names are
unused. The second reads the running trial. For the completed repeat use
the second command or replay its evidence offline. A future repetition
requires a new label. The default CLI still protects the original warehouse.

The child processes for ETL and Phase 11 verification direct the phases'
imported container and warehouse name helpers to the chosen suffix. For
`repeat2`, those names are `tpcdi-mariadb-sf3-repeat2` and
`tpcdi-dw-sf3-repeat2`. Staging remains `tpcdi-staging-sf3` mounted read-only.
The normal Phase 10 lock still applies. These are isolated warehouses on
one Docker daemon, sharing CPU, memory, filesystem and cached input data.

A named execution saves `resources.csv` in the run directory. Monitoring
starts before launching the ETL worker and stops at worker exit, including
the original audit. It excludes subsequent verification. Each probe reads
Linux host memory and swap, project disk space, container cgroup v2 usage
and peaks, and warehouse disk usage and free space. A probe waits 15 seconds
after the previous sample. Missing fields are blank, including before
container startup. Metadata records observed extrema and sample counts.
The cgroup peaks include cache and the probe processes. Sampled disk and
host extrema can miss short spikes. Sampling and a resident pilot container
can affect timings. CSV export includes trial names and resource columns
where available.

### SF=3 repeat 2

Replay with `python3 measure_di.py --replay results/phase13/sf3-20261217T191625Z-8bd29542`.
The four PCRs on 17 December 2026 were 19:16:43.000, 19:22:01.000,
19:28:22.000 and 19:36:18.000. The original log reports 258/258 OK.
The subsequent audit exited 0 with all 258 expected pairs OK. All batches
had 24 validation rows. Recorded timing passed for two Visibility 1 and
14 Visibility 2 executions. The historical rate was 14,276.610063 rows/s.
The two incremental rates were unchanged. Decimal gave 396.836163225…,
truncating to **396 provisional TPC_DI_RPS**. Offline replay reproduced
both saved measurements exactly. See [Phase 12](phase-12-scale-factors.md)
for resource observations and the comparison.

## SF=5 feasibility evidence, 17 December 2026

Replay with `python3 measure_di.py --replay results/phase13/sf5-20261217T194646Z-13f4eb66`.
PCR 0 was 19:47:03.000 on the database clock.

| Batch | PCR | DIGen records | Raw s | Rounded s | Effective s | Records/s |
|---|---|---:|---:|---:|---:|---:|
| Historical | 19:58:31.000 | 7,804,509 | 688 | 688.0 | 688 | 11,343.763081 |
| Update 1 | 20:12:41.000 | 33,380 | 850 | 850.0 | 1,800 | 18.544444 |
| Update 2 | 20:35:27.000 | 33,455 | 1,366 | 1,366.0 | 1,800 | 18.586111 |

Update 1 supplied the smaller rate despite finishing sooner. Both updates
used the denominator floor. Decimal independently gave 458.654318909…,
truncating to **458 provisional TPC_DI_RPS**. Offline replay reproduced the
saved measurement exactly.

Phase 11 logged 258/258 OK. The subsequent Appendix A client exited 0
with all 258 expected pairs OK, no extras and no missing pairs. The
verifier passed 9 checks. Each of batches 0–3 had 24 validation messages.
Recorded timing passed for 2 Visibility 1 executions (44 messages) and
33 Visibility 2 executions (594 messages). The same audit provenance,
timestamp precision and implementation limitations apply as at SF=3.

## SF=5 repeat, 17 December 2026

Replay with `python3 measure_di.py --replay results/phase13/sf5-20261217T205704Z-953173f0`.
PCR 0 was 20:57:28.000 on the database clock.

| Batch | PCR | DIGen records | Raw s | Rounded s | Effective s | Records/s |
|---|---|---:|---:|---:|---:|---:|
| Historical | 21:13:38.000 | 7,804,509 | 970 | 970.0 | 970 | 8,045.885567 |
| Update 1 | 21:30:40.000 | 33,380 | 1,022 | 1,022.0 | 1,800 | 18.544444 |
| Update 2 | 21:56:07.000 | 33,455 | 1,527 | 1,527.0 | 1,800 | 18.586111 |

The smaller incremental rate again came from Update 1. Decimal independently
gave 386.272543554…, truncating to **386 provisional TPC_DI_RPS**.
Source verification passed 17 checks and Phase 11 verification passed 9.
The original final audit log reported 258/258 OK. Subsequent verification
exited 0 with all 258 expected pairs OK and no extras. Each batch including
initialization had 24 validation messages. Recorded timing passed for
2 Visibility 1 executions (44 messages) and 37 Visibility 2 executions
(666 messages). Original audit provenance and timing limitations still apply.

Offline replay matched all four saved measurements. The export
`results/phase13-sf3-sf5-repetitions.csv` contains four separate provisional
rows. See [Phase 12](phase-12-scale-factors.md) for the timing comparison.

## SF=7 feasibility trial — failed audit

The single execution used `python3 -B measure_di.py --scale 7 --trial feasibility1`.
The original directory `sf7-20261217T221801Z-9c1f0165` contains an
interrupted collector snapshot. Its initial metadata still says “not
started”. The execution log records all three commits and a Phase 11
exception after 257/258 final rows passed. The original process code was
not recovered. The separate read-only collection from the same container
has an identical DIGen report and is the replayable record for this trial.

```bash
python3 -B measure_di.py --replay results/phase13/sf7-20261218T070245Z-4060a798
```

The expected status is 1. On 17 December 2026 the database recorded PCR 0
at 22:18:19.000, followed by 22:37:07.000, 22:56:39.000 and 23:23:06.000.
The intervals were 1,128, 1,172 and 1,587 seconds. DIGen counts were
11,077,714, 47,135 and 47,072. Each checkpoint had 24 validation records.
Visibility timing passed for 2 Visibility 1 and 39 Visibility 2 executions
(44 and 702 messages respectively).

The subsequent audit client exited 0 with all 258 expected pairs and
one mismatch. Phase 11 verification passed 8 checks and failed 1.
The [aggregate diagnostic](../sf7-age-check.txt) found 1 expected and 0
observed DOB alerts for Batch 3. No score was reported. Treat the two
directories as one failed trial when exporting campaign results.

## SF=6 feasibility trial — incomplete execution

Run `sf6-20261218T095839Z-0d3f8c9b` persisted only PCR 0 and PCR 1
at 09:58:56.000 and 10:14:56.000 on 18 December 2026. MariaDB error 4025
on `p11_watch_guard.ok` occurred during Batch 2. The visibility shutdown
error followed that failure. No final three-batch audit took place.
Subsequent verification against the partial warehouse returned 161 of
194 rows OK. The Phase 11 verifier could not complete without Batch 3
staging. Offline replay reproduced the invalid classification and null score.

Read-only queries after rollback found 4,138 staged watch events. Four
activations referenced symbols with no DimSecurity version. Eight other
events lacked current customers after rollback, but all eight referenced
staged Batch 2 customer inserts. The post-rollback join count of 4,126
therefore cannot be treated as the in-transaction count. See
`results/sf6-watch-check.txt` and `results/sf6-customer-check.txt`.

## Phase D — December 19 corrected observations

The [Phase D record](../diagnostics/phase-d.md) documents the failed CDC
preflight, isolated replacement input, trial identifiers, regression evidence
and independent arithmetic. The corrected SF 3 and SF 4 scores of 336 and 364
are provisional. The earlier series used different transformations. For
this machine's valid SF 3 source, pass `--source-suffix phase-d` with a
fresh trial name. The default SF 3 input contains an invalid CDC flag.
