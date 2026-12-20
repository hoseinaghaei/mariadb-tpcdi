# Phase C — transformation correctness, 19 December 2026

**Priority.** Correct incremental P/E before a final campaign. Add a check of the stored ratios independent of the transformation. Preserve earlier timings as development evidence. No pipeline changes were made here.

## What was measured

DIGen 1.1.0 from the existing JRE 8 image generated isolated copies. Batch totals for SF 3 and 5 matched both archived reports per scale. The original databases and staging volumes were unavailable. We cannot assert byte identity or count errors in the original warehouses. SF 4 was a preflight only. No PCRs, throughput scores or acceptance decisions were produced.

The Python model resolves the latest SEC by timestamp, maps company names or CIKs to natural issuers, reads basic EPS from FIN and checks DailyMarket totals against DM_RECORDS. For each update independently, it compares one sum for the preceding four quarters with that sum multiplied by the number of incoming symbol/date points for the issuer and market quarter.

The [MariaDB probe](sql-probe.json) ran the unchanged Phase 11 market template on MariaDB 10.11.14 using a fresh private socket and temporary tables. Each update was run separately with the Batch 2 placeholder, equivalent synthetic identifiers, one surrogate per issuer, actual close prices and basic EPS. Other price fields were set to close, dividends to zero and volume to one. No prior market history was required for this calculation. A separate correlated sum over Financial checked each stored ratio at DECIMAL(10,2) precision with null-safe equality. This isolates the aggregation in clause 4.6.10. It does not validate surrogate resolution, rolling extrema, full ETL execution or performance. The Python and SQL checks share issuer reconstruction and agree on every aggregate below.

| SF | Rows per update | NULL per update | Different in B2 | Different in B3 | Total different / total rows |
|---|---:|---:|---:|---:|---:|
| [3](analysis3.json) | 1,788 | 263 | 1,319 | 1,319 | 2,638 / 3,576 |
| [4](analysis4.json) | 2,584 | 247 | 2,012 | 2,012 | 4,024 / 5,168 |
| [5](analysis5.json) | 3,380 | 328 | 2,603 | 2,604 | 5,207 / 6,760 |

In the controlled example each security closes at 100 and its issuer has quarterly EPS of 1, 2, 3 and 4. Two symbols sharing an issuer return 5.00 each. A single-symbol control returns the correct 10.00. The grouping in `sql/di/phase11_market.sql` sums each financial record once per matching incoming point. The Phase 9 historical aggregate starts from issuer-quarter financial rows and avoids this specific multiplication. The Phase 11 verifier and adapted audit do not independently recompute P/E.

A future fix should first identify unique natural issuer and market quarter pairs, then join financial records across issuer versions once per pair. Preserve equal EPS values from distinct quarters. Test repeated dates, multiple symbols, issuer version changes, zero earnings and quarter boundaries before rerunning SF 3.

## Historical watches

For one customer and symbol, ACTV, CNCL, ACTV, CNCL on days 1 through 4 should yield (1,2) and (3,4) under clauses 4.5.12.3–4. The unchanged historical SQL also produced (1,4) and (3,2). It joins by customer and symbol without tracking the open episode. Any future fix should preserve the original activation keys and close only the active episode.

We sorted Batch 1 events by natural pair and timestamp. Across 900,042, 1,200,165 and 1,500,311 events respectively there were no repeated activations, repeated cancellations, ties or invalid sequences. This defect is reproducible with the fixture but showed no exposure in these histories. The SF 6 missing symbols are a separate issue. The scan does not test dimension date boundaries.

## Reproduction

Run from the repository root with a generated input directory. The first command requires only Python. The second needs local MariaDB server and client utilities and creates its own isolated instance. Omit the input paths for synthetic SQL fixtures alone.

```sh
python3 -B -m scripts.check_transformations /path/to/sf4
python3 -B -m scripts.probe_transform_sql /path/to/sf3 /path/to/sf4 /path/to/sf5
python3 -B -m unittest discover -s tests -v
```

[SF 4 source checks](check4.json) cover missing security references and DOB expectations. The 17 Phase 2 checks also passed using the local directory in place of the Docker mount and the host shell for the same read-only commands. No named staging volume was created.
