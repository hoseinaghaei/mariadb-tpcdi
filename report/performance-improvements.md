# Performance improvements, 23 December 2026

This report covers what was changed to make the build faster, why, the
measurements behind each change, and what each change broke and how that was
fixed. The step-by-step timings are generated from saved trial evidence by
`scripts/step_timings.py`. Section 6 says how to regenerate them.

## 1. How it was measured

Every trial ran one at a time on the same machine:

- Apple silicon, 8 logical CPUs, 16 GiB RAM.
- Docker with 8 CPUs and 11.7 GiB.
- MariaDB 11.4.13, DIGen 1.1.0.

Each trial is a full `measure_di.py` run in its own warehouse. Times between
`PCR` rows (Clause 7.5.1) are the measured intervals. Wall-clock times cover
the whole trial, including the final audit and the independent checks.

| Set | Trials | Code |
|---|---|---|
| Baseline | `dobclock-3/5/10/15` | DOB and parser fixes only |
| Tuned | `tune2-3/5/10` | server settings, indexes, parallel phases |
| Final | `pa2-3/5/10/15` | tuned, plus the Batch2 audit run beside Batch3 |

The baseline and final trials are committed under `results/phase13/`; their
folder names are listed in [changes-december-2026.md](changes-december-2026.md).
The tuned trials, and every trial's `execution.log`, stay local. The step
rows inside a phase therefore need those logs to regenerate; the phase,
batch and PCR rows come from the committed JSON.

Each set is a single run per scale factor, so the differences carry
run-to-run noise. Section 5 lists what this does not establish.

## 2. Where the time went, and how it grew

This is the baseline at SF=15, 2,918 s of steps. The exponent *k* fits
time ∝ SF^k from SF=3 to SF=15. A *k* near 1 is linear. Anything well
above 1 gets worse faster than the data grows.

| Step | SF=3 | SF=15 | k | Share at SF=15 |
|---|---:|---:|---:|---:|
| Batch2 audit (between PCR 2 and PCR 3) | 53 s | 965 s | 1.8 | 33% |
| Final audit (after PCR 3) | 53 s | 953 s | 1.8 | 33% |
| Phase 7 DimAccount | 10 s | 186 s | 1.9 | 6% |
| Phase 9 transform | 30 s | 174 s | 1.1 | 6% |
| Phase 8 FactWatches | 20 s | 114 s | 1.1 | 4% |
| Validation query, per batch | 6 s | 56–61 s | 1.6 | 4% |
| Phase 9 staging | 7 s | 54 s | 1.6 | 2% |
| Batch2/3 market SQL | 3–5 s | 33–34 s | 1.4 | 2% |
| Everything else | | | 0.7–1.2 | 10% |

Two of these superlinear steps were explained before any change was made:

- **DimAccount's broker lookup.**
  - `EXPLAIN` showed a block nested loop: 84,083 account events × 21,285
    brokers, because `DimBroker.BrokerID` had no index.
  - The lookup alone took 74.7 s at SF=15. Both sides grow with SF, so the
    cost grows with SF².
- **The audit's `DimCustomer demographic fields` check.**
  - It joins on `UPPER(FirstName || LastName || …)`. No index can serve
    that, and no join setting tested helps it: it ran past 90 s with hashed
    joins allowed.
  - MariaDB 11.8's indexed-expression substitution applies only to
    comparisons with constants, so an upgrade would not help either.
  - The audit SQL is fixed (rule 8). This check is what makes both audits
    grow with SF^1.8.

## 3. The changes

### 3.1 Server settings (`tpcdi/phase03_schema.py`)

| Setting | Was | Now | Why |
|---|---|---|---|
| `innodb_buffer_pool_size` | 1 GiB | 4 GiB | The warehouse is 3 GiB at SF=5 and 8 GiB at SF=15; FactMarketHistory alone is 1.1 GiB |
| `innodb_log_file_size` | 96 MiB | 1 GiB | Fewer checkpoints during bulk loads |
| `join_cache_level` | 2 | 4 | Allows hashed join buffers for unindexed equality joins |
| `join_buffer_size` | 256 KiB | 16 MiB | Room for those hash tables |
| `join_buffer_space_limit` | 2 MiB | 256 MiB | Without it the larger buffers are capped |
| `tmp_table_size`, `max_heap_table_size` | 16 MiB | 256 MiB | Window functions over large partitions stay in memory |
| `transaction_isolation` | REPEATABLE READ | READ COMMITTED | Lets independent phases run side by side (3.3) |
| `innodb_lock_wait_timeout` | 50 s | 300 s | A lock wait between parallel phases costs time instead of failing the load |

The effect of the join settings was measured on the SF=15 broker lookup:

- 74.7 s at the default settings.
- 74.3 s with a 256 MiB join buffer: buffer size alone changes nothing,
  because every pair is still compared.
- 0.12 s with `join_cache_level=4`.
- The complete DimAccount query took 10.9 s with `join_cache_level=4`, with
  every broker and customer resolved. At the default it was still running
  at 120 s.

### 3.2 Indexes (Clause 7.2.3.2 allows auxiliary structures)

- **`DimBroker(BrokerID)`** in `10_dimaccount.sql`. It serves DimAccount and
  `phase11_account.sql`, whatever the server's join settings.
- **Indexes built before the phases that read them run in parallel.** An
  index built while another session reads the table waits for that
  session's metadata lock, and every later reader queues behind it.
  - `DimDate(DateValue)` is now built in Phase 4 (`02_load_reference.sql`).
  - `DimSecurity(Symbol, …)` and `Financial(SK_CompanyID)` are now built
    in Phase 6 (`05_finwire_transform.sql`).
  - Phase 8's own lookups are in the new `12_trade_fact_indexes.sql`, which
    runs before its steps start.

### 3.3 Parallel historical phases (`tpcdi/phase10_historical.py`)

Phase 10 now starts each loader as soon as the loaders it reads from have
finished (Table 4.3):

```
4 ─┬─ 5 ── 7 ─┐
   └─ 6 ──────┼─ 8
          └── 9
```

- FINWIRE (6) runs beside DimBroker (5) and the customers and accounts (7).
- Market history (9) runs beside the trade facts (8).
- After a failure no new phase starts, running phases finish, and the
  first error is raised.

Under REPEATABLE READ, one phase's scoped `DELETE FROM DImessages` takes gap
locks that another phase's alert `INSERT` would wait on. READ COMMITTED
removes those gap locks.

### 3.4 Parallel work inside Phase 8 (`tpcdi/phase08_facts.py`)

- The five source files load at the same time, one streamed `LOAD DATA`
  each, and each row count is still checked separately.
- The four transformations run as three chains: DimTrade → FactHoldings,
  FactCashBalances, and FactWatches. Only FactHoldings reads DimTrade.

### 3.5 Batch2 audit beside Batch3 (`tpcdi/phase11_incremental.py`)

The Batch2 audit is our check, not part of the benchmark. Run in sequence,
it sat between PCR 2 and PCR 3 and made up about 90% of Batch3's measured
interval.

- It now runs in its own session under REPEATABLE READ, from a
  `START TRANSACTION WITH CONSISTENT SNAPSHOT` taken after PCR 2 and before
  Batch3 starts.
- Every statement in that session therefore reads the warehouse exactly as
  Batch2 left it, while Batch3 loads and commits.
- The audit only reads. It takes its batch from `MAX(DImessages.BatchID)`,
  which the snapshot holds at 2.
- Batch3 runs DDL only on staging and temporary tables, which the audit
  never reads, so the snapshot stays valid.
- The final audit then runs while the Batch2 audit finishes.

## 4. What the changes broke, and the fixes

| Symptom | Cause | Fix |
|---|---|---|
| Appendix A stopped with `BIGINT UNSIGNED value is out of range in m1.BatchID - 1` | With hashed joins, the optimizer evaluated `BatchID-1` on batch 0 rows before filtering them out. Our `BatchID` is `INT UNSIGNED`, but Clause 3.2 types it NUM(5) | Sessions that run appendix SQL use `sql_mode='PIPES_AS_CONCAT,NO_UNSIGNED_SUBTRACTION'` (`common.APPENDIX_SQL_MODE`). The appendix text is unchanged. All 54 `Batch row count` tests still run and pass |
| Whole-run time grew about 8 minutes at SF=10, although the measured interval shrank | The independent market check's joins chose a slower plan at `join_cache_level=4`: 546 s, against 183 s at level 2 on the same warehouse | That check's own session sets `join_cache_level=2` (`phase11_verify_market.PLAN`) |
| The first parallel-audit trial hung after Batch2 | The client buffered the snapshot's ready marker when stdout was a pipe | `--unbuffered`, as the Batch loader already used. Measured: the snapshot is ready in 0.2 s |

Unit tests cover:

- the dependency order and that nothing new starts after a failure;
- that the Batch2 snapshot is taken before Batch3 starts and is abandoned
  if Batch3 fails;
- the appendix SQL mode.

## 5. What this does not establish

- One run per scale factor and configuration. Small differences, such as
  Phase 9 running slower beside Phase 8, may be noise or contention.
- Per-phase seconds now overlap. Only the PCR intervals and wall clock add
  up.
- The 4 GiB buffer pool assumes a host like this one. The original 7 GiB
  Linux laptop would need a smaller pool.
- `join_cache_level=4` can choose worse plans. The market verifier did, and
  is pinned to level 2. Other queries were not checked one by one; the
  step table in section 6 is the evidence.
- The demographic audit query still grows with about SF^1.8. It is now off
  the measured path, but it still sets the whole-run time at larger scale
  factors.

## 6. Results

All five final trials (SF 3, 5, 10, 15 and 20) passed:

- every Appendix A test (258 of 258, complete coverage, the same 258
  test/batch pairs as the baseline);
- every applicable Batch2 test (201 of 201);
- the independent warehouse checks.

### 6.1 Summary

| SF | Measured, PCR 0→3: baseline → final | Speed-up | Historical, PCR 0→1 | Batch3, PCR 2→3 | Whole run, wall clock | Speed-up |
|---|---|---:|---|---|---|---:|
| 3 | 223 → **77 s** | 2.9× | 144 → 58 s | 64 → 9 s | 314 → **169 s** | 1.9× |
| 5 | 376 → **132 s** | 2.8× | 206 → 100 s | 149 → 16 s | 543 → **334 s** | 1.6× |
| 10 | 1,073 → **273 s** | 3.9× | 511 → 209 s | 504 → 31 s | 1,613 → **936 s** | 1.7× |
| 15 | 1,995* → **455 s** | 4.4× | 847 → 353 s | 1,043* → 50 s | 3,141* → **1,861 s** | 1.7× |
| 20 | **692 s**, final only | | 508 s | 83 s | **3,066 s** | |

\* The SF=15 baseline trial ran while the Mac slept for 1,319 s
(20:34:06–20:56:05, macOS power log) during PCR 2→3. Its raw figures were
PCR 2→3 = 2,362 s, PCR 0→3 = 3,314 s and wall clock = 4,460 s. The starred
values subtract the sleep. Step times use a monotonic clock that stops
during sleep, so they need no adjustment.

Before SF=20 was run, extrapolating SF 10–15 predicted about 650 s measured
and 45–50 minutes wall clock. It took 692 s and 51 minutes.

The measured interval now grows roughly linearly: from SF=3 to SF=15 its
exponent fell from k ≈ 1.36 to k ≈ 1.10. The wall clock still grows with
k ≈ 1.5, because the two audits (about 950 s each at SF=15, now run
together) remain the slowest work, and the demographic check that dominates
them is quadratic and fixed.

### 6.2 What moved

- **Phase 7 DimAccount:** 186 s → 2.3 s at SF=15 (the broker index and
  hashed joins).
- **Batch3 interval:** 1,043 s → 50 s at SF=15, because the Batch2
  audit now runs beside it.
- **Validation per batch:** 56–61 s → 22–24 s at SF=15 (the buffer pool).
- **Batch2/3 market SQL:** 33–35 s → 15–19 s at SF=15.
- **Historical interval:** 847 s → 353 s at SF=15. Phases 6 and 7 overlap,
  and Phase 9 runs beside Phase 8.

Some steps got slower, and none of them was investigated further:

| Step at SF=15 | Baseline | Final | Likely cause |
|---|---:|---:|---|
| Phase 8 DimTrade | 53.5 s | 136.2 s | Runs beside FactWatches, FactCashBalances and Phase 9 (CPU and I/O contention), and possibly a different plan at `join_cache_level=4` |
| Phase 9 transform | 173.5 s | 222.2 s | Runs beside Phase 8 |
| Batch2/3 trade and cash SQL | 0.2–0.4 s | 1.3–2.0 s | Unknown; small in absolute terms |

These are the next things to profile. Pinning `join_cache_level=2` for
DimTrade alone would show whether the plan or the contention is responsible.

### 6.3 Step by step

Baseline: sequential, before these changes. Tuned: server settings, indexes
and parallel phases. Final: tuned, plus the Batch2 audit beside Batch3.
Steps marked · are inside the phase or batch above them. Phase seconds in
the tuned and final columns overlap, so they do not add up to PCR 0→1.

#### SF=3

| Step | baseline | tuned | final |
|---|---:|---:|---:|
| Whole run (wall clock) | 313.6 | 235.2 | 169.2 |
| PCR 0→1 (Batch 1) | 144.0 | 53.0 | 58.0 |
| PCR 1→2 (Batch 2) | 15.0 | 9.0 | 10.0 |
| PCR 2→3 (Batch 3) | 64.0 | 65.0 | 9.0 |
| PCR 0→3 measured total | 223.0 | 127.0 | 77.0 |
| Phase 4 reference tables | 2.4 | 1.6 | 1.8 |
| Phase 5 DimBroker | 0.8 | 0.5 | 0.6 |
| Phase 6 FINWIRE | 4.1 | 3.4 | 3.4 |
| Phase 7 customers and accounts | 21.2 | 8.1 | 8.6 |
| Phase 8 trades and facts | 65.1 | 28.5 | 32.4 |
| Phase 9 market history | 42.8 | 43.4 | 48.3 |
| · Phase 7 Prospect | 0.9 | 0.4 | 0.6 |
| · Phase 7 DimCustomer | 7.3 | 4.0 | 4.1 |
| · Phase 7 DimAccount | 9.7 | 0.5 | 0.8 |
| · Phase 7 Prospect.IsCustomer | 0.2 | 0.1 | 0.2 |
| · Phase 8 DimTrade | 10.9 | 11.8 | 13.9 |
| · Phase 8 FactCashBalances | 7.6 | 4.9 | 5.8 |
| · Phase 8 FactHoldings | 1.4 | 1.2 | 1.4 |
| · Phase 8 FactWatches | 19.5 | 8.3 | 10.1 |
| · Phase 9 stage | 6.8 | 4.3 | 5.2 |
| · Phase 9 transform | 29.9 | 34.1 | 37.9 |
| · Phase 9 publish | 5.1 | 4.2 | 4.2 |
| Batch 2 staging | 2.2 | 1.4 | 1.6 |
| · Batch 2 phase11_prospect.sql | 0.7 | 0.4 | 0.5 |
| · Batch 2 phase11_customer.sql | 0.0 | 0.0 | 0.0 |
| · Batch 2 phase11_account.sql | 0.1 | 0.0 | 0.0 |
| · Batch 2 phase11_trade.sql | 0.1 | 0.2 | 0.3 |
| · Batch 2 phase11_cash_holdings.sql | 0.1 | 0.3 | 0.3 |
| · Batch 2 phase11_watches.sql | 0.2 | 0.4 | 0.4 |
| · Batch 2 phase11_market.sql | 4.7 | 2.3 | 2.6 |
| · Batch 2 11_prospect_iscustomer.sql | 0.1 | 0.0 | 0.0 |
| Batch 2 validation | 6.1 | 3.6 | 3.7 |
| Batch 2 total (to PCR) | 14.5 | 8.8 | 9.9 |
| Batch 2 audit | 52.8 | 56.3 | 68.9 |
| Batch 3 staging | 1.4 | 1.4 | 1.4 |
| · Batch 3 phase11_prospect.sql | 0.4 | 0.4 | 0.3 |
| · Batch 3 phase11_customer.sql | 0.0 | 0.0 | 0.0 |
| · Batch 3 phase11_account.sql | 0.0 | 0.0 | 0.0 |
| · Batch 3 phase11_trade.sql | 0.1 | 0.2 | 0.2 |
| · Batch 3 phase11_cash_holdings.sql | 0.0 | 0.2 | 0.3 |
| · Batch 3 phase11_watches.sql | 0.1 | 0.4 | 0.3 |
| · Batch 3 phase11_market.sql | 3.4 | 2.2 | 2.2 |
| · Batch 3 11_prospect_iscustomer.sql | 0.1 | 0.1 | 0.0 |
| Batch 3 validation | 5.2 | 3.8 | 4.0 |
| Batch 3 total (to PCR) | 11.0 | 9.1 | 9.1 |
| Batch 3 audit | 52.9 | 55.5 | 56.7 |
| Final audit OK | 258/258 | 258/258 | 258/258 |

#### SF=5

| Step | baseline | tuned | final |
|---|---:|---:|---:|
| Whole run (wall clock) | 542.6 | 521.2 | 333.7 |
| PCR 0→1 (Batch 1) | 206.0 | 94.0 | 100.0 |
| PCR 1→2 (Batch 2) | 21.0 | 17.0 | 16.0 |
| PCR 2→3 (Batch 3) | 149.0 | 142.0 | 16.0 |
| PCR 0→3 measured total | 376.0 | 253.0 | 132.0 |
| Phase 4 reference tables | 1.6 | 1.7 | 1.6 |
| Phase 5 DimBroker | 0.5 | 0.7 | 0.6 |
| Phase 6 FINWIRE | 3.9 | 5.1 | 5.2 |
| Phase 7 customers and accounts | 36.4 | 11.5 | 12.2 |
| Phase 8 trades and facts | 88.6 | 52.5 | 53.8 |
| Phase 9 market history | 63.7 | 80.8 | 85.4 |
| · Phase 7 Prospect | 0.5 | 0.5 | 0.5 |
| · Phase 7 DimCustomer | 10.8 | 1.3 | 7.3 |
| · Phase 7 DimAccount | 22.1 | 0.8 | 0.9 |
| · Phase 7 Prospect.IsCustomer | 0.2 | 0.2 | 0.2 |
| · Phase 8 DimTrade | 14.4 | 24.9 | 27.3 |
| · Phase 8 FactCashBalances | 13.1 | 8.1 | 8.3 |
| · Phase 8 FactHoldings | 1.8 | 2.8 | 3.2 |
| · Phase 8 FactWatches | 29.6 | 29.3 | 30.9 |
| · Phase 9 stage | 9.0 | 10.6 | 15.1 |
| · Phase 9 transform | 45.8 | 62.4 | 62.2 |
| · Phase 9 publish | 8.1 | 7.0 | 7.2 |
| Batch 2 staging | 1.5 | 1.5 | 1.6 |
| · Batch 2 phase11_prospect.sql | 0.9 | 0.6 | 0.6 |
| · Batch 2 phase11_customer.sql | 0.0 | 0.1 | 0.1 |
| · Batch 2 phase11_account.sql | 0.1 | 0.0 | 0.0 |
| · Batch 2 phase11_trade.sql | 0.1 | 0.4 | 0.4 |
| · Batch 2 phase11_cash_holdings.sql | 0.1 | 0.4 | 0.4 |
| · Batch 2 phase11_watches.sql | 0.4 | 0.6 | 0.6 |
| · Batch 2 phase11_market.sql | 7.5 | 4.5 | 4.5 |
| · Batch 2 11_prospect_iscustomer.sql | 0.1 | 0.1 | 0.1 |
| Batch 2 validation | 9.7 | 8.6 | 7.2 |
| Batch 2 total (to PCR) | 20.7 | 17.1 | 15.7 |
| Batch 2 audit | 129.3 | 127.4 | 155.4 |
| Batch 3 staging | 1.5 | 1.6 | 1.6 |
| · Batch 3 phase11_prospect.sql | 0.8 | 0.6 | 0.7 |
| · Batch 3 phase11_customer.sql | 0.0 | 0.1 | 0.1 |
| · Batch 3 phase11_account.sql | 0.1 | 0.0 | 0.0 |
| · Batch 3 phase11_trade.sql | 0.1 | 0.4 | 0.4 |
| · Batch 3 phase11_cash_holdings.sql | 0.1 | 0.4 | 0.4 |
| · Batch 3 phase11_watches.sql | 0.2 | 0.7 | 0.6 |
| · Batch 3 phase11_market.sql | 6.6 | 4.2 | 4.3 |
| · Batch 3 11_prospect_iscustomer.sql | 0.1 | 0.1 | 0.1 |
| Batch 3 validation | 9.9 | 6.3 | 7.3 |
| Batch 3 total (to PCR) | 19.6 | 14.6 | 15.8 |
| Batch 3 audit | 128.2 | 128.3 | 133.9 |
| Final audit OK | 258/258 | 258/258 | 258/258 |

#### SF=10

The tuned run's wall clock is longer than the baseline's because of the
market-verifier plan, which section 4 fixes.

| Step | baseline | tuned | final |
|---|---:|---:|---:|
| Whole run (wall clock) | 1613.4 | 1728.7 | 935.5 |
| PCR 0→1 (Batch 1) | 511.0 | 214.0 | 209.0 |
| PCR 1→2 (Batch 2) | 58.0 | 36.0 | 33.0 |
| PCR 2→3 (Batch 3) | 504.0 | 466.0 | 31.0 |
| PCR 0→3 measured total | 1073.0 | 716.0 | 273.0 |
| Phase 4 reference tables | 1.8 | 1.7 | 1.7 |
| Phase 5 DimBroker | 0.7 | 0.8 | 0.8 |
| Phase 6 FINWIRE | 12.9 | 10.0 | 10.1 |
| Phase 7 customers and accounts | 117.4 | 22.1 | 22.2 |
| Phase 8 trades and facts | 196.5 | 117.2 | 119.5 |
| Phase 9 market history | 159.5 | 187.9 | 183.1 |
| · Phase 7 Prospect | 1.3 | 1.1 | 1.0 |
| · Phase 7 DimCustomer | 23.1 | 2.8 | 13.7 |
| · Phase 7 DimAccount | 87.2 | 1.5 | 1.6 |
| · Phase 7 Prospect.IsCustomer | 0.3 | 0.2 | 0.3 |
| · Phase 8 DimTrade | 35.0 | 69.1 | 70.5 |
| · Phase 8 FactCashBalances | 31.4 | 16.7 | 18.6 |
| · Phase 8 FactHoldings | 3.7 | 6.2 | 6.0 |
| · Phase 8 FactWatches | 66.7 | 70.4 | 71.9 |
| · Phase 9 stage | 28.4 | 33.0 | 34.8 |
| · Phase 9 transform | 112.5 | 134.2 | 130.7 |
| · Phase 9 publish | 17.7 | 19.9 | 16.5 |
| Batch 2 staging | 2.0 | 2.3 | 2.2 |
| · Batch 2 phase11_prospect.sql | 1.7 | 1.4 | 1.2 |
| · Batch 2 phase11_customer.sql | 0.1 | 0.1 | 0.1 |
| · Batch 2 phase11_account.sql | 0.4 | 0.1 | 0.1 |
| · Batch 2 phase11_trade.sql | 0.1 | 1.0 | 0.9 |
| · Batch 2 phase11_cash_holdings.sql | 0.1 | 0.9 | 0.9 |
| · Batch 2 phase11_watches.sql | 0.5 | 1.0 | 1.9 |
| · Batch 2 phase11_market.sql | 20.7 | 13.1 | 10.5 |
| · Batch 2 11_prospect_iscustomer.sql | 0.2 | 0.2 | 0.2 |
| Batch 2 validation | 29.2 | 15.3 | 14.6 |
| Batch 2 total (to PCR) | 57.8 | 35.7 | 32.9 |
| Batch 2 audit | 445.7 | 434.3 | 485.0 |
| Batch 3 staging | 2.0 | 2.1 | 2.0 |
| · Batch 3 phase11_prospect.sql | 1.6 | 1.2 | 1.2 |
| · Batch 3 phase11_customer.sql | 0.1 | 0.1 | 0.1 |
| · Batch 3 phase11_account.sql | 0.4 | 0.1 | 0.1 |
| · Batch 3 phase11_trade.sql | 0.2 | 0.8 | 0.9 |
| · Batch 3 phase11_cash_holdings.sql | 0.1 | 0.8 | 1.0 |
| · Batch 3 phase11_watches.sql | 1.2 | 1.3 | 0.8 |
| · Batch 3 phase11_market.sql | 20.9 | 10.0 | 9.6 |
| · Batch 3 11_prospect_iscustomer.sql | 0.2 | 0.2 | 0.2 |
| Batch 3 validation | 31.0 | 14.9 | 15.0 |
| Batch 3 total (to PCR) | 58.1 | 31.6 | 31.1 |
| Batch 3 audit | 442.5 | 439.7 | 442.8 |
| Final audit OK | 257/258 | 258/258 | 258/258 |

#### SF=15

The baseline column includes the 1,319 s host sleep in the PCR 2→3 and
wall-clock rows only.

| Step | baseline | final |
|---|---:|---:|
| Whole run (wall clock) | 4460.4 | 1860.8 |
| PCR 0→1 (Batch 1) | 847.0 | 353.0 |
| PCR 1→2 (Batch 2) | 105.0 | 52.0 |
| PCR 2→3 (Batch 3) | 2362.0 | 50.0 |
| PCR 0→3 measured total | 3314.0 | 455.0 |
| Phase 4 reference tables | 1.6 | 1.7 |
| Phase 5 DimBroker | 0.8 | 1.2 |
| Phase 6 FINWIRE | 11.5 | 15.1 |
| Phase 7 customers and accounts | 225.0 | 35.0 |
| Phase 8 trades and facts | 313.6 | 218.6 |
| Phase 9 market history | 258.6 | 313.1 |
| · Phase 7 Prospect | 1.4 | 1.7 |
| · Phase 7 DimCustomer | 31.3 | 23.0 |
| · Phase 7 DimAccount | 186.1 | 2.3 |
| · Phase 7 Prospect.IsCustomer | 0.3 | 0.4 |
| · Phase 8 DimTrade | 53.5 | 136.2 |
| · Phase 8 FactCashBalances | 50.6 | 30.4 |
| · Phase 8 FactHoldings | 5.5 | 15.0 |
| · Phase 8 FactWatches | 113.5 | 122.5 |
| · Phase 9 stage | 54.2 | 64.7 |
| · Phase 9 transform | 173.5 | 222.2 |
| · Phase 9 publish | 29.8 | 25.2 |
| Batch 2 staging | 2.5 | 2.5 |
| · Batch 2 phase11_prospect.sql | 2.5 | 2.1 |
| · Batch 2 phase11_customer.sql | 0.1 | 0.2 |
| · Batch 2 phase11_account.sql | 0.8 | 0.1 |
| · Batch 2 phase11_trade.sql | 0.2 | 2.0 |
| · Batch 2 phase11_cash_holdings.sql | 0.4 | 1.5 |
| · Batch 2 phase11_watches.sql | 0.8 | 1.5 |
| · Batch 2 phase11_market.sql | 34.5 | 19.2 |
| · Batch 2 11_prospect_iscustomer.sql | 0.4 | 0.3 |
| Batch 2 validation | 56.4 | 22.5 |
| Batch 2 total (to PCR) | 104.7 | 52.1 |
| Batch 2 audit | 964.9 | 1011.7 |
| Batch 3 staging | 2.8 | 3.0 |
| · Batch 3 phase11_prospect.sql | 3.0 | 2.1 |
| · Batch 3 phase11_customer.sql | 0.2 | 0.2 |
| · Batch 3 phase11_account.sql | 1.0 | 0.1 |
| · Batch 3 phase11_trade.sql | 0.3 | 1.4 |
| · Batch 3 phase11_cash_holdings.sql | 0.2 | 1.3 |
| · Batch 3 phase11_watches.sql | 2.3 | 1.2 |
| · Batch 3 phase11_market.sql | 33.1 | 15.5 |
| · Batch 3 11_prospect_iscustomer.sql | 0.4 | 0.3 |
| Batch 3 validation | 61.3 | 23.8 |
| Batch 3 total (to PCR) | 105.0 | 49.4 |
| Batch 3 audit | 952.6 | 946.4 |
| Final audit OK | 258/258 | 258/258 |

To regenerate a step table:

```
python3 -B scripts/step_timings.py baseline=results/phase13/<baseline trial> final=results/phase13/<final trial>
```

#### SF=20

The final code only; there is no baseline at this scale factor.

| Step | final |
|---|---:|
| Whole run (wall clock) | 3065.7 |
| PCR 0→1 (Batch 1) | 508.0 |
| PCR 1→2 (Batch 2) | 101.0 |
| PCR 2→3 (Batch 3) | 83.0 |
| PCR 0→3 measured total | 692.0 |
| Phase 4 reference tables | 1.7 |
| Phase 5 DimBroker | 1.2 |
| Phase 6 FINWIRE | 18.7 |
| Phase 7 customers and accounts | 57.2 |
| Phase 8 trades and facts | 353.2 |
| Phase 9 market history | 442.1 |
| · Phase 7 Prospect | 2.4 |
| · Phase 7 DimCustomer | 42.4 |
| · Phase 7 DimAccount | 3.3 |
| · Phase 7 Prospect.IsCustomer | 0.4 |
| · Phase 8 FactCashBalances | 43.3 |
| · Phase 8 FactWatches | 192.1 |
| · Phase 8 DimTrade | 229.2 |
| · Phase 8 FactHoldings | 22.2 |
| · Phase 9 stage | 65.7 |
| · Phase 9 transform | 338.5 |
| · Phase 9 publish | 37.1 |
| Batch 2 staging | 2.9 |
| · Batch 2 phase11_prospect.sql | 3.1 |
| · Batch 2 phase11_customer.sql | 0.2 |
| · Batch 2 phase11_account.sql | 0.2 |
| · Batch 2 phase11_trade.sql | 4.1 |
| · Batch 2 phase11_cash_holdings.sql | 2.2 |
| · Batch 2 phase11_watches.sql | 2.2 |
| · Batch 2 phase11_market.sql | 26.9 |
| · Batch 2 11_prospect_iscustomer.sql | 0.7 |
| Batch 2 validation | 38.5 |
| Batch 2 total (to PCR) | 100.6 |
| Batch 2 audit | 1726.8 |
| Batch 3 staging | 2.7 |
| · Batch 3 phase11_prospect.sql | 3.2 |
| · Batch 3 phase11_customer.sql | 0.2 |
| · Batch 3 phase11_account.sql | 0.1 |
| · Batch 3 phase11_trade.sql | 2.8 |
| · Batch 3 phase11_cash_holdings.sql | 1.8 |
| · Batch 3 phase11_watches.sql | 1.8 |
| · Batch 3 phase11_market.sql | 23.6 |
| · Batch 3 11_prospect_iscustomer.sql | 0.6 |
| Batch 3 validation | 45.8 |
| Batch 3 total (to PCR) | 83.0 |
| Batch 3 audit | 1611.5 |
| Final audit OK | 258/258 |
