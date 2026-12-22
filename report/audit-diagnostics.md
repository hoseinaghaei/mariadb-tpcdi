# TPC-DI audit diagnostics

`diagnose_di.py` explains Appendix A output against the committed batch state.
It preserves each original result and description, applies the existing
Phase 10/11 scope rules, and separates the audit outcome from a potential cause.
It runs independently of the ETL and the performance calculator.

## Requirements

Use Python 3.12 and this repository revision. Offline mode uses the standard
library and the checked-in adapted appendix definitions. Live mode also requires
Docker access and an existing running project MariaDB container. DIGen, its
licensed binaries and generated inputs are unnecessary for offline audit
classification. A matching local source directory is optional for DOB counts.
Run the commands below from the repository root.

## After a failure

Start with the saved evidence, which is the lowest-cost option.

```bash
python3 -B diagnose_di.py --run results/phase13/<run-id>
python3 -B diagnose_di.py --run results/phase13/<run-id> --verbose
python3 -B diagnose_di.py --audit-file path/to/audit.tsv --batch 2
```

A bare audit file has four tab-separated columns, test, batch, result and
description, with `NULL` for global checks. Provide the last **committed** batch
explicitly. With a saved run, the tool reads PCRs and checks that every PCR
from 0 to the last exists once, in chronological order. A conflicting manual
batch makes the scope unconfirmed. Console failure snippets from an ETL log
are useful background but lack the passing rows needed for audit coverage.

When the warehouse is available, pair it with the saved run to avoid a fresh
full Appendix A scan. Both the container name and every PCR must match.

```bash
python3 -B diagnose_di.py --run results/phase13/sf8-20261219T220513Z-0667d9ea \
  --scale 8 --trial phase-e1
python3 -B diagnose_di.py --scale 5 --output results/diagnostics/
python3 -B diagnose_di.py --scale 8 --trial phase-e1
python3 -B diagnose_di.py --run results/phase13/<run-id> --source path/to/digen/sf7
```

With a live-only target, the tool runs unchanged adapted Appendix A as
**subsequent verification**. All SQL runs inside a server-enforced read-only
transaction with `PIPES_AS_CONCAT`. Live mode does not start containers.
Use a quiescent warehouse. Queries use separate connections and final PCR
revalidation can detect publication during collection, but cannot detect
arbitrary edits that leave PCRs identical. Each live query has a timeout.
The suggested SQL file also starts a read-only transaction. Some suggested
investigations can still be expensive on large warehouses.

`--source` expects the generated folder containing `Batch1`, `Batch2` and
`Batch3`. Confirm that it is the source used by the trial. A new copy can
test repeatability, while its observations remain separate from the original
execution. The DOB probe reads dates and returns aggregate counts.

## Read the report

Every invocation writes its own directory below `results/diagnostics/` (or
the selected output directory). It contains metadata, the copied `audit.tsv`,
all classified rows and probe data in `diagnostics.json`, a Markdown summary,
and `suggested-queries.sql`. The output directory is reserved atomically.
Existing input and diagnostic files remain intact.

- **PASS** retains any returned `OK` row, including future-scope rows. Its applicability is tracked separately.
- **DEFERRED_FUTURE_BATCH** marks a mismatch for a later batch.
- **DEFERRED_GLOBAL_CHECK** uses the exact `FUTURE_GLOBAL` list shared by the existing gates. For example, customer batch inventory is deferred at Batch 2, while the global demographic check still applies.
- **APPLICABLE_FAILURE** retains a mismatch in the completed scope. A generator or input discrepancy leaves this classification intact.
- **MISSING_EXPECTED_CHECK** reports an absent expected row. **UNEXPECTED_CHECK** and **DUPLICATE_CHECK** are coverage flags that can coexist with a row’s status.
- **AUDIT_EXECUTION_ERROR** marks failed client execution, malformed TSV, or absent usable output. **INSUFFICIENT_EVIDENCE** marks unresolved scope, independent coverage, or unavailable probe observations.

The model expands expected checks from the checked-in Appendix A branches
and Appendix B definitions. It accounts for validation-derived rows that
only exist after their corresponding PCR. At historical checkpoints it
uses separate Appendix C observations to determine whether visibility audit
branches can return rows. For Batch 2/3, visibility coverage is expected.
A differing archived definition is reported rather than silently accepting
the current revision’s coverage as definitive. Raw returned checks never
define the expectation.

| Exit | Meaning |
| --- | --- |
| 0 | No applicable mismatch or coverage defect in the diagnosed scope. This can be an intermediate scope with deferred rows. |
| 1 | Applicable audit failure, applicable missing check, duplicate/unexpected check, or a separately recorded watch transformation failure. |
| 2 | Evidence/client/usage error, unconfirmed scope, or unavailable independent coverage when no failure took precedence. |

An audit diagnostic verdict does not replace the pipeline’s completion state
or its measurement classification. A subsequent audit can report mismatches
after rollback or after final PCR publication. A successful intermediate
diagnosis cannot predict Batch 3.

## Diagnostic procedures

The procedure registry maps checks to the specification, transformation files,
value comparisons and SELECT queries. The count probes implement the Appendix
predicate, including the strict Batch 1 account minimum, the company upper
bound despite its “minimum” description, and validation deltas for fact rows.
Historical customer counts compare source actions, natural keys, customer-days
and warehouse versions. The demographic probe reproduces the Appendix
concatenation and null defaults, then measures duplicate matches, field
disagreements, unmatched AgencyIDs, trim-sensitive key differences and
demographic differences where the prospect is from a later batch. It saves
counts. The SQL file includes a bounded surrogate-key example without names,
addresses or contact fields.

DOB probes compare audit counters, recorded alerts and the published
calendar rule against staged or supplied source dates. The live batch date
uses the Audit batch last day, which can be cross-checked against the source
`BatchDate.txt`. A disagreeing count leaves the generator mechanism open.
Watch probes identify unresolved references, activations and cancellations
and check whether missing current customers are staged inserts. Use the
suggested repeated-episode query alongside earlier open watches. Staging
checked after rollback and rows visible inside the failed transaction can differ.

Other suggestions cover trade date and close-batch interpretation, account and
other dimension interval overlaps, distinct keys, missing surrogate references,
fact and snapshot quantities, PCRs and visibility. Missing-key suggestions
check reference existence. They do not duplicate every temporal or semantic
condition in an Appendix join. Unknown checks retain their original description
and applicability, with unmapped cause. Archival TSVs contain audit statuses,
while numeric expected/observed data usually require source or warehouse access.

## Extending and testing

Add a procedure in `tpcdi/audit_diagnostic_queries.py` and wire it to the exact
Appendix test name in `investigations`. Keep the comparison operator and
query grain explicit. Use a single aggregate row for an automatic query.
Set `automatic=False` for representative SELECTs that should be reviewed
before execution or that return detail rows. Add a mocked or synthetic test
and leave audit scope logic independent of the finding.

```bash
python3 -B -m unittest discover -s tests -v
```

For another teammate, distribute the repository revision with the four diagnostic
code/test files and this guide. A standalone zipapp is optional. The diagnostic
imports the same definitions and container conventions as the project, so the
repository is the portable distribution and contains the exact SQL revision.

## SF 8 example

The E1 log records 213/235 OK at the Batch 2 gate, with 20 deferred
mismatches and two applicable failures. The live probes reused the archived
Appendix A rows after matching all PCRs.

| Check | Expected | Observed | Finding |
| --- | ---: | ---: | --- |
| Batch 1 customer row count | At least 17,432 | 17,431 | The staged source contains 17,432 actions for 12,224 distinct customers and 17,431 distinct customer-days. One customer-day has two actions. The daily grain in Clause 4.4.1.5 accounts for the one-row difference. |
| Global customer demographics | 9,566 | 9,564 | Two assigned current customers have no match under the Appendix concatenated key. Both AgencyIDs resolve to prospects. The keys agree after trimming their components, and the three demographic values agree. There are no duplicate matching pairs or unassigned matches offsetting the shortfall. |

These observations explain the reported mismatches on the committed Batch 2
warehouse. The diagnostics leave them applicable. The counts alone do not
establish where the whitespace differences first entered the pipeline.
