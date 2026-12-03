# Phase 8 integration: trade, cash, holdings and watches

## Scope and provenance

Integrated Aysha's `6d1174f` Phase 8 implementation with Nafiz's `1651d7b`
Phase 9 branch. Both phase registrations and both sets of mapping documentation
are retained. The official appendix SQL is unchanged.

The five source files are streamed through a binary pipe into staging, one
`LOAD DATA LOCAL INFILE` per file. Transformations run in MariaDB, with no
dataset-sized Python list or per-row database request. Temporary server-side
tables hold trade creation/closing events, cash aggregates and watch events.

## Defects found during integration

The initial trade transformation had no natural-account or time lookup
indexes. Its observed execution plan scanned all 16,011 SF=3 account versions
using a block nested-loop join. We stopped our own incomplete insert and
restarted it with indexed lookups. Phase 8 also creates the date/security
lookup indexes it needs, so it works before Phase 9 on a fresh warehouse.

The original SQL did not generate the required trade alerts. The integration
reports commission and fee amounts exceeding `TradePrice * Quantity`
(Clauses 4.5.8.3–4), retaining the source values. Reloading replaces only those
two Batch1 alert categories, preserving the batch-0 validation checkpoint.

The original eleven verification checks tested counts, not cash amounts or
the appendix's relational checks. Added assertions cover 25 historical
appendix test names, Batch1 canceled-trade and alert totals, verification
immutability, and every daily cash movement. The cash oracle inverts the
stored running balance with `LAG`, grouping across surrogate-key changes by
natural account, and compares each difference with that day's source sum.
The supplied appendix explicitly has no generated cash audit totals.

## Observed loads

| Target / alert | SF=3 | SF=5 |
|---|---:|---:|
| DimTrade | 390,978 | 650,412 |
| FactCashBalances | 330,461 | 549,361 |
| FactHoldings | 362,342 | 602,956 |
| FactWatches | 720,710 | 1,201,031 |
| Invalid trade commission | 38 | 81 |
| Invalid trade fee | 25 | 57 |

The final transformation steps took 70.8 / 4.6 / 2.6 / 8.4 seconds at SF=3,
and 248.0 / 7.4 / 4.7 / 15.3 seconds at SF=5, in table order above.
These are development timings from overlapping runs, not benchmark results.
Local logs are in ignored `results/phase08-integration-*` files.

## Negative test and reproduction

Full integrated verification completed with **208 passed, 0 failed** at each
scale. The cash-delta check was added while those processes were running and
was verified separately at both scales; the final verifier now contains 209
checks. All 10 Phase 9 regression tests also passed, including their isolated
MariaDB tests. Both full-join and inner-join audit variants agreed.

The unmodified complete audit reports **160/190 OK at SF=3** and **161/190
at SF=5** after temporary validation, rolled back afterwards. Historical
assertions pass; future-batch coverage, totals and checkpoint requirements
remain outstanding. These results do not qualify a complete benchmark run.

`tests/test_phase08.py` runs against an explicitly selected loaded scale.
The unmodified cash data passes. Adding 1 to one balance inside a transaction
produces two daily-delta mismatches and fails the same verifier. The mutation
is rolled back; the table checksum is identical afterwards. This test passed
at SF=3 and SF=5.

```text
python benchmark_di.py --scale 3 --phase 8 --force
python verify_di.py --scale 3 --phase 8
python benchmark_di.py --scale 5 --phase 8 --force
python verify_di.py --scale 5 --phase 8
```

For the negative test, set environment variable `TPCDI_LOADED_SCALE` to `3`
or `5`, then run `python -m unittest discover -s tests -p test_phase08.py -v`.
The printed FAIL is the expected deliberate-corruption result; unittest must
finish OK. The test is skipped unless that variable is explicitly set.

## What this settles for later work

Phase 8 and Phase 9 now coexist in the driver. Historical-only checks are
distinct from the unmodified appendix's all-three-batch totals; the latter
are not rewritten or treated as passing. Phase 10 still owns the measured
historical orchestration and permanent PCR 1. See
[Phase 10 readiness](phase-10-readiness.md) for the setup, checkpoint rules,
failure handling and implementation order.

Phase 8 replacement is not atomic: it clears its targets before rebuilding.
A failed load must be rerun and must never publish a phase-complete record.
