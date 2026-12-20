# Phase 12 — Scale selection in progress

## Pilot environment

On 17 December 2026 the measurement host reported Linux 6.8.0-155-generic
(x86-64), AMD Ryzen 5 3500U, eight logical processors, 7,201,341,440 bytes
of RAM and 33,228,079,104 bytes free on the project filesystem at preflight.
Docker client and server 27.1.1 reported eight CPUs and 7,201,341,440 bytes
available to the daemon. Python was 3.12.3 and DIGen was 1.1.0.
These observed resources supersede the planning estimates for this host.

## Method

Use the [Phase 13 runner](phase-13-results.md) with a verified generated
dataset and a fresh isolated warehouse per trial. Preserve the run directory,
Git state, image ID, free disk and storage footprints. The source size is
allocated KiB under the scale directory. The warehouse size includes MariaDB
system files, logs and staging tables under /var/lib/mysql. Neither is peak
disk usage. Record peak memory, swap and disk use during future trials.

Compare PCR intervals and check both updates against 3,600 seconds.
Review audit coverage, verification and deviations before including a
point. Increase candidate size only with adequate headroom. Once a feasible
reference is established, target roughly 10%, 20% and 50% of it subject to
DIGen's SF=3 minimum and integer scales. Validate all four choices, then
retain two independent runs per selected scale. No scales are selected yet.

| Candidate SF | Source KiB | Warehouse KiB | EH s | EI1 s | EI2 s | Audit and verification | Decision |
|---|---|---|---|---|---|---|---|
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |

## SF=3 development pilot

Run `results/phase13/sf3-20261217T184151Z-42486008/` used integration
commit `cb84e8b` plus uncommitted measurement code. Source verification
passed 17 checks. The source occupied 274,944 KiB. DIGen reported
4,539,962 historical records and 19,900 and 19,855 update records.

MariaDB 11.4.14 used 2,021,536 KiB under /var/lib/mysql after loading.
All three batches completed. PCR intervals were 303, 372 and 502 seconds.
The Phase 11 verifier passed 9 checks. The subsequent audit exited 0 with
258/258 OK and full independently derived pair coverage. Offline replay
and an independent Decimal calculation agree on 406 provisional TPC_DI_RPS.
See Phase 13 for checkpoint precision and original audit limitations.

## SF=3 repeat and variability

Run `results/phase13/sf3-20261217T191625Z-8bd29542/` used a separate
warehouse with the same MariaDB image and a byte-identical DIGen report.
Both warehouses remained running. The repeat added resource sampling.
Both trials passed 17 source checks and 9 Phase 11 checks, with 258/258 OK
and complete coverage in each subsequent verification audit.

| Observation | Pilot | Repeat 2 | Change from pilot |
|---|---:|---:|---:|
| Historical seconds | 303 | 318 | +4.95% |
| Update 1 seconds | 372 | 381 | +2.42% |
| Update 2 seconds | 502 | 476 | −5.18% |
| PCR 0–3 seconds | 1,177 | 1,175 | −0.17% |
| Provisional TPC_DI_RPS | 406 | 396 | −2.46% |

The nearly equal total durations hide variation within the phases.
The repeat's longer historical load reduced the score. Both incremental
rates stayed fixed because the counts matched and every update used the
1,800-second denominator. The intermediate audit remains in Update 2.
Two development trials under different monitoring conditions cannot
establish a distribution or explain the cause of the variation.

### Resource headroom during the repeat

The monitor collected 87 host samples and 86 container samples. The first
sample preceded container startup. Observed cgroup memory peaked at
935.1 MiB including cache and container swap peaked at zero. Host available
memory reached a sampled minimum of 2.35 GiB. System-wide swap usage rose
from 530.5 MiB to a maximum of 724.2 MiB. The sampled warehouse maximum
was 2,026,668 KiB (1.93 GiB), with at least 27.04 GiB free at sample times.
The pilot had no equivalent time series. See `resources.csv` in the repeat
directory and `results/phase13-sf3-repetitions.csv` for separate run records.

## SF=5 feasibility trial

On 17 December 2026 Phase 2 generated SF=5 in a fresh staging volume
using `python3 -B benchmark_di.py --scale 5 --phase 2 --keep`.
The measurement command was `python3 -B measure_di.py --scale 5 --trial feasibility1`.
Both SF=3 containers remained running. The trial used the same host and
MariaDB image, with its own warehouse and a read-only source mount.
The source passed 17 checks. The trial directory is
`results/phase13/sf5-20261217T194646Z-13f4eb66/`.

| Observation | SF=3 monitored repeat | SF=5 feasibility |
|---|---:|---:|
| Total DIGen records | 4,579,717 | 7,871,344 |
| Source KiB | 274,944 | 476,448 |
| Maximum sampled warehouse KiB | 2,026,668 | 3,116,504 |
| Container memory peak MiB | 935.1 | 1,287.5 |
| Minimum available host memory GiB | 2.35 | 1.85 |
| Historical seconds | 318 | 688 |
| Update 1 seconds | 381 | 850 |
| Update 2 seconds including intermediate audit | 476 | 1,366 |
| Total PCR seconds | 1,175 | 2,904 |
| Historical records/s | 14,276.61 | 11,343.76 |
| Provisional TPC_DI_RPS | 396 | 458 |

The SF=5 monitor collected 218 host and 217 container samples without
probe errors. The minimum sampled free space on the warehouse filesystem
was 23.36 GiB. System swap reached 1,097.7 MiB while the SF=5 container
reported zero peak swap. The two resident SF=3 containers and other host
activity make system-wide measurements unsuitable for attributing memory
growth to MariaDB alone.

SF=5 processed 1.72 times the records in 2.47 times the PCR duration.
Historical throughput fell 20.5%. The DimTrade step rose from 66.2 to
251.4 seconds in the execution logs, accounting for about half of the
370-second increase in historical time. Those step timings are diagnostic.
The update intervals grew by factors of 2.23 and 2.87. Both remained under
1,800 seconds, so the larger update counts increased the calculated score
despite lower historical throughput. This single comparison cannot establish
a scaling law or isolate the effects of the intermediate audit.

SF=5 is feasible under these development conditions. The verifier passed
9 checks and the subsequent audit covered all 258 expected pairs with
zero failures. The longer update finished 2,234 seconds below the 3,600-second
limit. Retain SF=5 as a candidate.

## SF=5 repeat and scale decision

The second SF=5 trial used `python3 -B measure_di.py --scale 5 --trial repeat2`.
Both trials read the same staging volume and their DIGen reports match
byte for byte. The repeat ran with three earlier MariaDB containers resident,
compared with two during the first SF=5 trial. Initial host swap usage was
1,620.0 MiB versus 890.7 MiB. The host conditions differed, so these runs
cannot establish the cause of the variation.

| Observation | SF=5 feasibility | SF=5 repeat | Change |
|---|---:|---:|---:|
| Historical seconds | 688 | 970 | +41.0% |
| Update 1 seconds | 850 | 1,022 | +20.2% |
| Update 2 seconds including intermediate audit | 1,366 | 1,527 | +11.8% |
| PCR 0–3 seconds | 2,904 | 3,519 | +21.2% |
| Historical records/s | 11,343.76 | 8,045.89 | −29.1% |
| Provisional TPC_DI_RPS | 458 | 386 | −15.7% |

Phase 10 logged 495.2 seconds for Phase 8 and 357.6 for Phase 9, versus
367.7 and 238.7 seconds previously. Together these increases account for
about 87% of the extra 282 historical seconds. DimTrade, within Phase 8,
rose from 251.4 to 310.2 seconds. Every historical loader took longer.
These diagnostic durations help locate the difference without changing
the PCR measurements.

The repeat collected 258 host and 257 container samples without probe errors.
The container memory peak was 1,327 MiB and its swap peak was zero.
Host memory available reached a sampled minimum of 2.08 GiB, system swap
usage reached 1,983.2 MiB and sampled warehouse usage reached 3.00 GiB.
At least 20.35 GiB remained free on that filesystem at sample times.

Both SF=5 runs met the update time limit. The longer second update was
273 seconds below the scoring floor and 2,073 seconds below the limit.
The two SF=5 scores straddle both SF=3 scores, so these data do not show
a consistent gain from increasing scale. Keep SF=5 as a feasible candidate.
Before increasing scale, standardize the number of resident containers and
capture CPU utilization and disk activity to investigate the timing spread.

## SF=7 feasibility trial — excluded

DIGen 1.1.0 produced 11,171,921 records in 678,452 KiB. Source verification
passed 17 checks. The trial ran with four earlier MariaDB containers
resident. The historical load took 1,128 seconds and the updates took
1,172 and 1,587 seconds. The longer update was 2,013 seconds below the
limit. These intervals describe an invalid observation. Phase 11 rejected
the final audit because one expected Batch 3 age alert was absent.
The resource trace ended before PCR 3, so it cannot establish peak usage
over the full workload.

SF=5 remains the largest audit-passing candidate observed. SF=7 provides
no estimate of the hardware ceiling. Two additional audit-passing scales
are needed for the four-scale comparison. Decide the reference size from
validated observations, identify each smaller size as a fraction of that
reference and explain any departures from suggested ratios given DIGen's
minimum scale of 3. Preserve individual repetitions.

## SF=6 feasibility trial — stopped in Batch 2

On 18 December 2026, SF=6 passed all 17 source checks. DIGen reported
9,443,149 historical records and 40,317 and 40,283 update records. The
historical load took 960 seconds. Batch 2 failed the watch-history event
count check before committing. Batch 3 never ran. SF=6 is excluded from
performance comparisons. This failure does not establish a hardware limit
or reproduce the SF=7 age-alert discrepancy.

## SF=4 source preflight, 19 December 2026

DIGen reported 6,180,471 historical and 26,679 and 26,658 incremental records.
The temporary files passed 17 Phase 2 checks with local file access, plus
the [watch and DOB checks](../diagnostics/check4.json). No timed trial was run.
The [Phase C investigation](../diagnostics/phase-c.md) confirmed a P/E issue
across SF 3, 4 and 5. Resolve it and verify a fresh SF 3 baseline before using
SF 4 as the next comparison candidate. Scale selection remains open.

## Corrected pilot observations, 19 December 2026

| Scale | Source KiB | Warehouse KiB | PCR 0–3 elapsed | Provisional RPS |
|---|---:|---:|---:|---:|
| 3 | 274,948 | 2,037,908 | 27 min 03 s | 336 |
| 4 | 377,752 | 2,653,264 | 41 min 30 s | 364 |

Both [corrected trials](../diagnostics/phase-d.md) passed the audit and
independent market verification. Do not pool them with the earlier trials.
The next candidate is a corrected SF 5 trial with identical resource
monitoring. Reference selection and repetition counts remain open.
