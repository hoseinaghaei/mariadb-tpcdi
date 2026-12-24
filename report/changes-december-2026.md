# What changed to reach the 24 December 2026 results

At every scale factor (3, 5, 10, 15 and 20) the warehouse now passes all
258 Appendix A tests, and all five measurements are valid. Three audit
failures were fixed; the third appeared only at SF=20. Then the build was made 2.8–4.4 times faster on the measured
interval, and 1.6–1.9 times faster on the wall clock, without changing the
audit SQL.

| SF | Final audit, before → after | RPS, after | PCR 0–3, before → after | Wall clock, before → after |
|---|---|---:|---|---|
| 3 | 258/258 → 258/258 | 929 | 223 → 77 s | 314 → 169 s |
| 5 | 258/258 → 258/258 | 1,203 | 376 → 132 s | 543 → 334 s |
| 10 | 256/258 → 258/258 | 1,691 | 1,073 → 273 s | 1,613 → 936 s |
| 15 | 257/258 → 258/258 | 1,966 | 1,995 → 455 s | 3,141 → 1,861 s |
| 20 | 254/258 → 258/258 | 2,189 | 692 s, after only | 3,066 s, after only |

All times come from the same Mac, one trial at a time:

- "Before" audit results are the archived Linux campaign. SF=20's is its
  first run here (section 1.3).
- "Before" times are trials run on this Mac with the two audit fixes in place
  and none of the performance work. The SF=15 "before" times exclude
  1,319 s during which the host was asleep.

The evidence is committed under `results/phase13/`:

| SF | Before (same Mac) | After |
|---|---|---|
| 3 | `sf3-20261223T182601Z-e6509e73` | `sf3-20261223T225938Z-373c806d` |
| 5 | `sf5-20261223T183115Z-3a2ecbe0` | `sf5-20261223T230229Z-acc52ee7` |
| 10 | `sf10-20261223T184018Z-71585ca5` | `sf10-20261223T230804Z-3cd0505e` |
| 15 | `sf15-20261223T190711Z-a60296f9` | `sf15-20261223T232342Z-1480e777` |
| 20 | — | `sf20-20261224T010333Z-f89ed453` |

## 1. Correctness: the three audit failures

### 1.1 Batch 2 age-range alerts (failed at SF=10 and SF=15)

The audit compares our `DOB out of range` alerts with the generator's
`C_DOB_TO + C_DOB_TY` counters. DIGen does not count against
`BatchDate.txt`. Its `Customer-Audit.xml` dates a batch
`2017-07-07 + updateID` days, about 430 days later than our date, and uses
a 36,525-day century. A customer born 1917-10-27 is therefore under 100 by
the calendar, but over 100 by the generator's clock.

- **Change.** `customer_audit_day()` in `tpcdi/phase11_incremental.py`
  computes the generator's day from the scale factor, and
  `sql/di/phase11_customer.sql` uses it.
- **Evidence.**
  - Across SF 3–20, the new rule reproduces the generator's counters in all
    36 batches. The calendar rule gets 17 of them wrong.
  - Our computed update IDs match the ones DIGen prints in its log.
- **Caveat.** This knowingly departs from Clause 4.6.4.5, in the same way
  the DimTrade closing-batch rule does.
- **Details:** [dob-audit-clock.md](diagnostics/dob-audit-clock.md).

### 1.2 Demographic fields (failed at SF=10)

DIGen's name dictionary has both `Gale` and `Gale `.

- Three SF=10 customers are named `Gale ` in both `CustomerMgmt.xml` and
  `Prospect.csv`.
- Our XML parser stripped every value, so DimCustomer held `Gale` while
  Prospect kept `Gale `.
- Our per-field matching ignores trailing spaces, so those customers still
  got their demographics.
- The audit's concatenated key moves the space into the middle of the
  string, so the three pairs never matched.

- **Change.** `_clean()` in `tpcdi/customermgmt.py` keeps values exactly as
  in the source. It still rejects tabs, newlines and backslashes.
- **Side effect.** `CA_NAME` keeps its leading and trailing spaces too, in
  346–1,639 rows per scale factor. Batch 2/3 already kept them.
- **Details:** [sf10-opt4-audit.md](diagnostics/sf10-opt4-audit.md).

### 1.3 Watches placed before their security exists (failed at SF=20)

The first SF=20 run failed four FactWatches tests, all from the same 22
missing rows:

- `FactWatches row count` (Batch 1);
- `FactWatches active watches` (Batches 1–3), which counts cumulatively.

Batch 1 held 4,803,396 watches, but the generator's `WH_ACTIVE` is
4,803,418. The 22 missing activations were placed 1–9 days before their
security's first FINWIRE record, which is dated 2017-06-29 or 2017-06-30.

Clause 4.5.12.3 resolves the security "current at the time indicated by
W_DTS", and for these watches there is none, so the join dropped them. Two
audit tests then conflict:

- the row count requires these watches;
- `FactWatches SK_SecurityID` requires their security to be valid on
  `DatePlaced`.

- **Change.** A watch placed before its security's first record is dated
  from that record, and its keys are resolved there
  (`sql/di/15_factwatches.sql`). This departs from 4.5.12.3's
  "SK_DateID_DatePlaced – set based on W_DTS", and it was chosen
  explicitly. Every other watch keeps the date of `W_DTS`.
- **Evidence.**
  - Read-only on the failed SF=20 warehouse, the new rule resolves all
    4,803,418 activations and moves exactly the 22.
  - None of the 22 was ever cancelled, and every customer resolves on the
    new date.
  - At SF 3–15 every activation already resolved, so nothing moves there.
- **Found by:** trial `sf20-20261224T000357Z-68ef1cf0`, which scored
  254/258 and stays local.

## 2. Performance

The full measurements, the scaling analysis and every step's time are in
[performance-improvements.md](performance-improvements.md).

| Change | Where | What it bought at SF=15 |
|---|---|---|
| Batch 2 audit runs beside Batch 3 on a consistent snapshot | `SnapshotAudit` in `tpcdi/phase11_incremental.py` | PCR 2→3: 1,043 → 50 s |
| `join_cache_level=4` (hashed joins) and an index on `DimBroker(BrokerID)` | `tpcdi/phase03_schema.py`, `sql/di/10_dimaccount.sql` | Phase 7 DimAccount: 186 → 2.3 s |
| 4 GiB buffer pool, 1 GiB redo log, 256 MiB temp tables | `SERVER_OPTIONS` in `tpcdi/phase03_schema.py` | Validation per batch: about 60 → 23 s; Batch 2/3 market SQL: about 34 → 17 s |
| Historical phases run in parallel by dependency: 4 → {5, 6}, 5 → 7, 6 → 9, {6, 7} → 8 | `_run_loaders` in `tpcdi/phase10_historical.py` | PCR 0→1: 847 → 353 s, together with the rows above |
| Phase 8 loads its five files at once and runs three transformation chains | `tpcdi/phase08_facts.py`, `sql/di/12_trade_fact_indexes.sql` | Part of the historical saving |
| READ COMMITTED by default; 300 s lock wait | `tpcdi/phase03_schema.py` | No gap locks between parallel phases' `DImessages` writes |
| Shared lookup indexes built before phases branch | `sql/di/02_load_reference.sql`, `sql/di/05_finwire_transform.sql` | No metadata-lock waits between parallel phases |

Two ideas were tried and rejected:

- **A larger `join_buffer_size` alone:** the broker lookup took 74.7 s with a
  256 KiB buffer and 74.3 s with 256 MiB.
- **Upgrading MariaDB for indexed expressions:** 11.8 applies them only to
  comparisons with constants, so it would not speed up the audit's
  demographic join.

## 3. What the changes broke, and the fixes

| Symptom | Cause | Fix |
|---|---|---|
| Appendix A stopped with `BIGINT UNSIGNED value is out of range in m1.BatchID - 1` | Hashed joins evaluated `BatchID-1` on batch 0 rows. Our `BatchID` is unsigned; the spec's NUM(5) is signed | Appendix sessions run with `NO_UNSIGNED_SUBTRACTION` (`common.APPENDIX_SQL_MODE`). The appendix SQL is unchanged |
| The independent market check took 546 s at SF=10, against 183 s | A worse plan at `join_cache_level=4` | That check's session uses level 2 (`phase11_verify_market.PLAN`) |
| The first parallel-audit trial hung after Batch 2 | The client buffered the snapshot's ready marker | `--unbuffered`, as the Batch loader already used |

## 4. How it was checked

- **Audits.** Every final trial, SF=20 included, passes Appendix A 258/258, with the same 258
  test/batch pairs as the baseline. Each passes the Batch 2 audit 201/201,
  read from its snapshot, and the independent warehouse checks.
- **Replay.** Each trial replays to its saved `measurement.json`:
  `python3 -B measure_di.py --replay results/phase13/<trial>`.
- **Unit tests.** 171 pass (22 skipped without Docker). The new tests cover:
  - the generator's audit day, against the update IDs DIGen logged and
    against PDGF's double arithmetic up to SF=100;
  - parsing that keeps leading and trailing spaces;
  - the dependency order of parallel phases, and that nothing new starts
    after a failure;
  - that the Batch 2 snapshot is taken before Batch 3 starts and is
    abandoned if Batch 3 fails.
- **Negative tests.** Each new check was run against a deliberate defect and
  failed. The audit day off by one fails 128 subtests. Restoring `.strip()`
  fails both new parser checks.

## 5. Still open

- The coursework PDF (commit `200e7e9`) and the submission ZIP
  (`FINAL_RUNS` in `scripts/build_coursework.py`) report the SF 3–15
  trials. SF=20, and the early-watch rule it needed, are not yet in the PDF.
- The demographic check in the audit is quadratic: about 950 s per audit at
  SF=15, and 1,610–1,730 s at SF=20. It is outside the measured interval now, but it still sets the
  whole-run time.
- Some steps got slower and were not investigated further:
  - At SF=15, DimTrade went from 54 to 136 s and the Phase 9 transform from
    174 to 222 s, now that they run beside other phases.
  - Contention and `join_cache_level=4` were not separated.
- Each configuration was run once per scale factor.
- The step-level rows in the performance report come from each trial's
  `execution.log`, which `.gitignore` excludes. The committed evidence holds
  the phase and batch timings.
