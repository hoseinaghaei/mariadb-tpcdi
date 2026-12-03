# Starting Phase 10 after integrating Phases 8 and 9

**Historical note:** This was the pre-implementation handoff. Phase 10 now
includes Phase 4 in the timed load, and persists PCR 1. See
`phase-10-audit.md` and the implementation for current instructions.

## Local setup

The integration branch combines Aysha's `feature/phase-8-facts` (`6d1174f`)
with `feature/phase-9-market-history` (`1651d7b`). The driver registers
Phases 2 through 9 in dependency order. This integration does not implement
or claim completion of Phase 10.

The TPC-DI tools are installed at `tools/Tools/DIGen.jar`. Java and MariaDB
run in Docker; no additional host database, Java installation, or Python
packages are needed. Both scale factors already have generated source data
and loaded warehouse volumes:

| Scale | Source volume | Database container / volume |
|---|---|---|
| 3 | `tpcdi-staging-sf3` | `tpcdi-mariadb-sf3` / `tpcdi-dw-sf3` |
| 5 | `tpcdi-staging-sf5` | `tpcdi-mariadb-sf5` / `tpcdi-dw-sf5` |

From the repository directory, after starting Docker Desktop:

```text
docker start tpcdi-mariadb-sf3 tpcdi-mariadb-sf5
python verify_di.py --scale 3
python verify_di.py --scale 5
```

The existing data can be used to develop the audit orchestration. It cannot
provide a valid historical-load timing: its tables were populated in separate
development runs. Do not use the interval since the existing batch-0 PCR as
a benchmark result. Verification rolls back its temporary validation records;
it deliberately does not publish PCR 1.

## Phase 10 implementation order

1. Add `tpcdi/phase10_historical.py` and register it. Resolve replacement
   permission once for a complete measured run; never silently time skipped
   phases with `--keep`. Preserve the existing source volume.
2. Establish the clean initial warehouse and reference-data boundary from
   Clause 7.2.3. Keep the real empty-warehouse validation and PCR 0 introduced
   by Phase 3. A measured run needs fresh checkpoints, not duplicate records
   appended to this development database.
3. Execute Phases 5, 6, 7, 8 and 9 in dependency order. All five must succeed
   before executing the adapted validation SQL to persist PCR 1. Do not write
   a completion checkpoint on failure. Derive official elapsed time from PCR
   timestamps, not the console stopwatch (Clause 7.5.1).
4. Compare the faithful and inner-join audit variants on that same completed
   historical state. Keep the supplied SQL unchanged. Report the full audit
   output, and explicitly separate historical checks from tests requiring
   future incremental batches. For example, each `... batches` test requires
   three batches; `DimTrade canceled trades` sums cancellations from all three
   Audit batches. Those cannot pass on historical data alone.
5. Assert exactly one PCR for batch 0 and one for batch 1, plus the required
   validation records. Keep verification read-only after PCR 1 exists: the
   current helper appends validation temporarily and would create duplicate
   batch-1 scalar-subquery inputs. Phase 10 must select the audit-only path
   when that checkpoint has already been published.
6. Prove failure handling, duplicate-checkpoint protection, and audit failure
   reporting with negative tests. Run at SF=3 and SF=5; record results in
   `report/phases/phase-10-audit.md`.

Batch2/Batch3 loading, concurrent visibility queries and PCR 2/3 are Phase 11.
No historical-only run should be described as a fully qualified benchmark.

At SF=3 the integrated audit reports 160/190 OK. Inspection of all 30 failing
rows found 19 explicitly scoped to Batch2/3, nine three-batch coverage tests,
the four-PCR requirement, and the canceled-trade total summed over all source
batches. None is a failing Batch1 historical assertion. The detailed local
capture is `results/phase08-integration-remaining-audit.log`. Keep reporting
these failures until the corresponding phases exist; do not filter the
official audit output or manufacture future validation records.

## Integration limitations to retain in the review

Phase 8 streams each source file into staging and uses server-side SQL; it
does not accumulate the dataset in Python. Its replacement path clears the
four target tables before loading, so a failed run requires a complete
Phase 8 rebuild with `--force`. It is not an atomic publication like Phase 9.
Phase 10 must not publish PCR 1 after such a failure.

The integration adds the missing trade commission/fee alerts (Clauses
4.5.8.3–4), indexed dimension lookups, historical appendix assertions, and
an independent daily cash-delta check. The original source tables and
transformation structure remain attributable to Aysha's branch.
