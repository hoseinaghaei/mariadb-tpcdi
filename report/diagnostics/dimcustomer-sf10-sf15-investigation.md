# DimCustomer audit mismatches at SF=10 and SF=15

## Scope and outcome

The execution archive `SF10_SF15_Execution_Reports.zip` contains Phase 11
JSON reports for SF=10 and SF=15, one SF=15 full-run log and a README. It
does not contain the source files or the running warehouse databases.
Consequently, the source files and MariaDB tables studied below were generated
independently; they cannot be claimed byte-identical to Aysha's run without a
checksum comparison. We did not change the supplied benchmark audit, source
data, or the existing SF=3/SF=5 warehouse volumes.

| Original Phase 11 report | Batch2 applicable audit | Final audit | Reported failures |
|---|---:|---:|---|
| SF=10 | 199/201 | 256/258 | Batch2 age alerts; current customer demographics |
| SF=15 | 200/201 | 257/258 | Batch2 age alerts |

The archive README says SF=15 final verification encountered a temporary-file
storage error because C: was full; the complete verification remains pending.
The above audit results are those recorded in the supplied execution reports,
not an independently recovered final verification.

## DOB-alert discrepancy reproduced in generated sources

We separately generated SF=10 and SF=15 with the local `tpcdi-digen:jre8`
image and inspected Batch2/3 source files and generated audit counters. Batch2
uses 2017-07-08 as the batch date. Clause 4.6.4.5 uses dates strictly before
the batch date minus 100 calendar years, or strictly after the batch date.

| Independent source | Batch2 customers | Calendar too old | Calendar too young | Audit too old | Audit too young |
|---|---:|---:|---:|---:|---:|
| SF=10 | 50 | 0 | 1 | 1 | 1 |
| SF=15 | 75 | 0 | 1 | 1 | 1 |

For Batch3, both source datasets and audit counters reported zero too-old and
zero too-young customers. For Batch2, the source values therefore call for one
alert under the written rule, while the generated counters expect two. This
independently reproduces the *kind* of discrepancy in both supplied reports;
it does not by itself establish the cause inside DIGen or prove byte identity
with the original run. The separate [source consistency investigation](source-consistency.md)
describes a possible generator clock-offset mechanism for SF=6/7; its model
has not been verified against Aysha's original SF=10/15 files.

The independently generated SF=15 report has batch totals 24,158,202,
101,709 and 101,707, matching Aysha's supplied SF=15 log. Matching totals do
not prove identical file contents. The independently generated SF=10 totals
were 15,980,433, 67,451 and 67,381; the archive has no SF=10 generator report
to compare.

## SF=10 demographics discrepancy reproduced before Batch2

We populated an isolated SF=10 warehouse only through historical Phases
4–7, then staged Batch2 and ran the prospect/customer/account updates in a
transaction that was rolled back. An indexed, connection-local temporary
table reproduced the unchanged Appendix A comparison's concatenated key and
`utf8mb4_uca1400_ai_ci` collation. No customer names or identifiers were
exported. This is a focused reproduction, not the original warehouse or a
complete benchmark run.

| Aggregate | Historical baseline | After Batch2 transformations |
|---|---:|---:|
| Audit's matching pairs | 12,007 | 12,032 |
| Current customers with AgencyID | 12,010 | 12,035 |
| Agency-linked customers without a concatenated-key prospect match | 3 | 3 |

All three unmatched customers already existed in the historical baseline.
Each linked prospect exists, and the five components match when compared
individually using the loader's collation. Each prospect first name contains
trailing spaces. In a separate synthetic SQL check, `Ada` and `Ada ` compare
equal as individual values under that collation, while concatenating each
with `Smith` produces values that do not compare equal. This explains the
reproduced discrepancy between the loader's field-by-field match and the
audit's concatenated-string match. It must still be confirmed against the
original SF=10 warehouse before claiming those are the exact same three rows.

Changing data or matching semantics solely to turn the audit green could
conflict with the specification's field-copy/matching requirements. The team
should decide and document an appropriate interpretation or normalization
policy after checking the original data. Keep the unmodified audit result
visible and do not manufacture age alerts or alter generator counters.

## Reproduce the aggregate checks

These commands output aggregate counts only. The source checker reads the
generated `sf10`/`sf15` directory without changing it; it exits **1** when
the generated audit counters differ, **0** when they agree and **2** on an
input/tool error. For a Docker volume, replace `--root` with `--volume NAME`.

```text
python scripts/check_customer_age.py --scale 10 --root /path/to/sf10
python scripts/check_customer_age.py --scale 15 --root /path/to/sf15
python scripts/check_customer_demographics.py --container RUNNING_MARIADB_CONTAINER
```

The demographics diagnostic creates an indexed temporary table in its own
database session. The table disappears on disconnect; it neither changes
warehouse rows nor prints names or identifiers. Run it on a completed,
quiescent database and allow temporary space. Tests verified unchanged
checksums for Prospect, DimCustomer and DImessages in the isolated database.

The following SHA-256 hashes identify independent reproduction inputs for
comparison with the original inputs; do not share raw generated records.

```text
SF10 Batch2/Customer.txt       a3b8ea593850b9411bd451bb2a47055061b2348183cbeb4bfd61c5c07ff3b853
SF10 Batch2/Customer_audit.csv f43d99bddf500f57d7e4ad97ed689296a76b9c45f61b2024424c158f95d2ed8b
SF10 Batch1/Prospect.csv       89437089d6452b828a598fcd92de1d7e24ae5e588848a37ba13468b1c2e37669
SF15 Batch2/Customer.txt       7107c4cd21ccbf1ea397463d47c9549caf0471ddfabe1df2c5caf9ae6185d149
SF15 Batch2/Customer_audit.csv 37d09713db5bc451b0508859814bc50fd956d9770c276fa002437aad7a0369ca
```

Three age-diagnostic unit tests cover strict boundary dates, malformed input
and duplicate audit counters. Two MariaDB tests checked the synthetic padding
case and verified that the demographics diagnostic preserves warehouse
checksums. Local full logs are ignored under `results/investigate-*`.

## Coordination and remaining project work

Ask the owner of the original SF=10/SF=15 runs to compare hashes and run the
aggregate diagnostics, then decide with the team how to report the generator
and matching discrepancies. The Phase 11 market P/E issue and historical
watch issue in [Phase C](phase-c.md) are separate: the [Phase D](phase-d.md)
report documents corrections, but at the time of this investigation the
corresponding corrected source files were not present in the fetched final
integration branch. Confirm the final code and independently validate it.
SF=15 storage/verification, final measurements, report and packaging also
remain team work. This investigation alone does not complete the project.
