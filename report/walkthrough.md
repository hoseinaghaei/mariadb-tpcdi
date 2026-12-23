# Understanding the TPC-DI project

**Riccardo's presentation guide · INFO-H419 · 19 December 2026**

## 1. Start with a question

A brokerage customer moves house today. Should yesterday's trade show the old address or today's address? Our warehouse must preserve the old context while making the new one available. That is why a change to one customer can create several warehouse records.

**A 30-second opening**

> We built a MariaDB warehouse for a simulated brokerage. We load years of history, then apply two daily updates while another database session checks what readers can see. We use database checkpoints to measure elapsed time and the generator's counts to calculate throughput. Four of seven trials passed all audit checks. The other three show why a fast load or even a committed transaction is insufficient evidence of correctness.

## 2. Follow one trade

Use the diagrams on pages 2–4 of the report. The following identifiers and dates are fictional.

1. **30 June.** Customer 42 owns account 9. The current warehouse versions have keys 101 and 301. A new trade for symbol ABC opens. The loader looks up the account, customer, broker, security and company for that date. DimTrade stores the trade ID and the relevant keys.
2. **1 July.** A change record supplies a new address. Customer 42 keeps the same natural identifier. The historical row ends on 1 July and the new version, key 102, starts that day. This is slowly changing dimension Type 2, or SCD2.
3. **Account cascade.** Account 9 still belongs to customer 42. Its old row references key 101, so the new account version, key 302, references 102. Otherwise a lookup after the move could point to an expired customer version.
4. **2 July.** The trade closes. The team retains its original dimension keys and records the closing batch for the appendix date check. The new address applies to a newly opened trade. A lookup for the original trade still reaches its June context.

**Check yourself.** Which address applies at midnight on 1 July? The new one. The lookup is `EffectiveDate <= event date < EndDate`. Including the end date could match both rows.

**One more distinction.** A dimension describes an entity or its context. A fact records an observation at an explicitly chosen grain. One customer can generate many rows in FactCashBalances because an account can have activity on many days.

\newpage

# From input to evidence

## 3. Learn the execution order

The repository phases describe implementation tasks. The numbered batches describe the data. Phase 10 calls earlier phases. It does not represent a tenth input batch.

| Project phase | What to remember |
|---|---|
| 2 | DIGen creates three directories. Its report supplies the counts. |
| 3 | Create the schema and publish the empty baseline, PCR 0. |
| 4–5 | Load reference data, expected audit values and brokers. |
| 6 | Parse FINWIRE into company, security and financial history. |
| 7 | Replay customer and account actions and match prospects. |
| 8–9 | Build trades, balances, holdings, watches and market history. |
| 10 | Coordinate the historical load and publish PCR 1. |
| 11 | Apply the two updates and publish PCR 2 and PCR 3. |
| 12–14 | Choose scales, collect evidence, calculate and package results. |

## 4. Imagine someone querying during an update

A customer changes and an account must follow. A reader who sees the new customer with the old account could draw the wrong conclusion. The loader therefore commits related warehouse updates, validation messages and the checkpoint together. Input staging can survive a rollback.

- **Validation** records what the warehouse contains at a checkpoint. Comparing base and joined counts helps identify broken references.
- **Visibility** samples committed data through separate sessions. In the first SF 5 trial, 594 messages corresponded to 33 executions of Visibility 2. Each complete group had 18 messages. Sampling cannot prove what every possible reader observed between queries.
- **Audit** compares expected and actual outcomes. We check the identities of returned checks as well as their results. A query returning 257 OK rows could have skipped a test. SF 7 actually returned 258 rows, one of which failed.

## 5. Explain the two failures in one sentence each

**SF 6.** The first update rolled back when watch-event counts disagreed. Four watch symbols were absent from historical FINWIRE. We have no completed second or third batch.

**SF 7.** All checkpoints exist but both trials failed one age-alert check. The generator expected one alert, while no incoming DOB violated the published calendar-date rule. We cannot infer the cause from the mismatch alone.

\newpage

# Defending the measurement

## 6. Calculate one score by hand

Use the first SF 3 run from 17 December. Read the timestamps in order from `pcr.tsv` and the counts from `digen_report.txt`.

| Event | Database clock | Seconds since prior PCR | Input records |
|---|---|---:|---:|
| Empty baseline | 18:42:12 | — | — |
| Historical | 18:47:15 | 303 | 4,539,962 |
| Update 1 | 18:53:27 | 372 | 19,900 |
| Update 2 | 19:01:49 | 502 | 19,855 |

1. Divide 4,539,962 by 303 to get about 14,983.37 historical records/s.
2. Both updates took under 1,800 seconds. Divide their counts by 1,800 to get 11.0556 and 11.0306 records/s.
3. Use the smaller rate, take the square root of its product with the historical rate and truncate. The unrounded calculation gives 406.540… and a score of **406**.

**What if Update 2 took only 100 seconds?** Total elapsed time would fall by 402 seconds. The score would stay at 406. This is why the report shows actual times alongside the score.

**Why is the result provisional?** The pipeline logged a final summary. We saved every row of a subsequent verification query. The original audit process evidence and tenth-second timing precision remain unconfirmed. We also retain the early audit load, intermediate audit and closing-batch trade rule.

## 7. Demonstrate offline replay

From the repository root, run the following command with Python 3.12.

```bash
python3 -B measure_di.py --replay results/phase13/sf3-20261217T184151Z-42486008
```

Look for the classification, four timestamps, effective denominators and coverage. Replaying a failed trial should reproduce its invalid status.

**Trial index.** Under `results/phase13/`, identify the folders by the final eight characters of each run ID.

| Scale | First observation | Second observation |
|---|---|---|
| SF 3 | 42486008 | 8bd29542 |
| SF 5 | 13f4eb66 | 953173f0 |
| SF 6 | 0d3f8c9b | No repeat |
| SF 7 | 4060a798 (recovery of 9c1f0165) | 9591710d |

The interrupted folder and its recovery describe the same SF 7 execution. Count it once.
