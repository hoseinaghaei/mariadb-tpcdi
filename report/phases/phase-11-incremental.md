# Phase 11 incremental updates

## Status

The implementation stages each batch into separate MariaDB tables and runs
prospect, customer, account, trade, cash, holdings, watches and market
transformations in one transaction. Batch validation and the PCR are in the
same transaction. Visibility queries use separate MariaDB sessions. The
normal runner stops if the unchanged audit reports an applicable failure.
Phase 11 is registered in the driver and runs after Phase 10.

After the team chose the audit interpretation, fresh runs executed the
historical load followed by Batch2 and Batch3 at SF=3 and SF=5. At both
scales the complete, unchanged TPC audit returned **258 of 258 rows OK**.
Each database has one PCR for each of batches 0–3 and 24 distinct validation
messages per batch. The read-only Phase 11 verifier passed all nine checks
at each scale, including checks of the recorded visibility-query timing.

## Specification/audit conflict

Clause 4.6.7.2 says that `DimTrade.BatchID` is set when the record is
initially created. The appendix audit `DimTrade date check` instead requires a
completed trade's close date to lie within the date window of its stored
BatchID. The generated data includes trades created in one batch and closed in
a later batch. After Batch3, SF=3 had 258 such Batch1 trades and 4 such Batch2
trades; SF=5 had 376 and 4 respectively. Both requirements cannot hold for
those records simultaneously.

As a diagnostic only, changing those BatchIDs to their close batches inside a
transaction made the SF=3 audit return **258/258 OK**. The transaction was
rolled back and the `DimTrade` checksum matched its original value. This does
not make the approach specification-compliant. Hossein confirmed the team
should follow the audit. Accordingly, the implementation now sets a closed
trade's BatchID to the closing batch while preserving its original dimension
surrogate keys. This is a deliberate deviation from Clause 4.6.7.2; the
supplied audit is unchanged, and an audit pass alone does not establish full
TPC-DI specification compliance.

## Verification completed

* Input preflight passed at SF=3 and SF=5 for both batches. Sources are streamed
  into MariaDB; Python does not accumulate the files. Indexes support the
  affected account, market and watch lookups.
* Rollback tests exercised prospect input totals, customer SCD history, account
  cascade, trade and holdings, cash guard failure, market windows and watches
  at SF=3. Checksums confirmed the tested warehouse tables were unchanged.
* An independent streaming deque oracle checked all 3,576 SF=3 and 6,760 SF=5
  incremental market rows against their source and one-year windows, with zero
  mismatches. Unit tests deliberately corrupt or omit results to test gates.
* The read-only verifier checks checkpoint/validation counts, customer/account
  version ranges, account-to-customer containment, closed trade BatchIDs,
  visibility timing, market rows and the full unmodified audit. A separate
  rolled-back trade-close test confirmed that the BatchID changes while the
  original dimension keys remain unchanged. The Phase 10 integration and
  orchestration suite passed all 13 tests. Full results and local diagnostic
  logs are in ignored `results/phase11-*` files.

## Reproduction

From the repository directory, with Docker running and generated sources
present, this rebuilds the selected warehouse while retaining its source
volume. `--force` is implicit in this particular command; it replaces that
scale's warehouse data:

```text
python -c "from tpcdi import phase10_historical as p10, phase11_incremental as p11; p10.run(3,force=True,defer_audit=True); p11.run(3)"
python verify_di.py --scale 3 --phase 11
```

Use `5` in both places for SF=5. The combined run defers the historical audit
until after the incremental phases so that visibility monitoring starts promptly.
The runner also performs an intermediate Batch2 audit; its elapsed time is
included between PCR 2 and PCR 3, so these development timings should not be
used as isolated incremental-performance measurements. The SF=3 run recorded
seven visibility-2 executions and SF=5 recorded fourteen; interval checks
passed for both. Visibility queries use separate MariaDB sessions.

## Fine-grained diagnostic profile

For an isolated Phase 11 profiling run, use a fresh trial suffix:

```text
python measure_di.py --scale 5 --trial p11-profile --profile-phase11
```

The execution log records source preflight, each staging file load/count,
individual SQL statements with their source file and line, validation/PCR
commit, the intermediate audit and visibility-query durations. Profiling sends
statements separately and adds marker queries, so these are diagnostic wall
times that include client round trips; do not use them as benchmark timings.
Use an unprofiled run to measure any optimization.

The SF=5 profile isolated `INSERT INTO FactMarketHistory` in
`phase11_market.sql` as the dominant statement (about 295 seconds). Restricting
the window input to new rows alone reduced it only to about 286 seconds, so that
candidate was not sufficient. The market window was then calculated in groups
of 32 symbols. An isolated Batch3 A/B run processed 3,380 new rows in 106
groups. On the same isolated database, the all-symbol window plus insert took
238.211 seconds; chunked window creation, inserts, and temporary-table drops
took 20.104 seconds. Both runs used statement markers, and the chunked output
had zero mismatches against the saved Batch3 facts. This is a 91.6% reduction
for the market transform under diagnostic conditions, not an official benchmark
timing; marker round trips are included.

A fresh unprofiled SF=5 trial (`p11-chunkopt`) then completed the full workload.
The PCR intervals were 504 seconds for history, 67 seconds for Update 1, and
213 seconds for Update 2; Update 2 includes the intermediate audit and is not a
pure ETL interval. The unchanged final audit passed 258/258, and the independent
market verifier matched all 6,760 incremental rows with zero mismatches. This is
development evidence, not a certified benchmark result. The earlier profiled
run's PCR intervals include profiling overhead and should not be directly
compared with this unprofiled trial.

## Remaining work

Phases 12–14 still need scale selection, measured runs, and final packaging.
Any claim of full benchmark compliance must account for the explicitly chosen
trade BatchID deviation and the actual run conditions.
