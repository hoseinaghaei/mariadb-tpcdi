# The clock behind the incremental DOB audit counters

Written 2026-12-23. This supersedes the "keep the calendar predicate"
decisions in [source-consistency.md](source-consistency.md) and
[sf10-opt4-audit.md](sf10-opt4-audit.md) for Batch2 and Batch3.

## Finding

`DimCustomer age range alerts` compares the count of `DOB out of range`
alerts with `C_DOB_TO + C_DOB_TY` from `Customer_audit.csv`. DIGen does not
compute those counters against `BatchDate.txt`.
`config/tpc-di-Audit/Customer-Audit.xml` lines 34–37 date a batch
`FIRST_BATCH_DATE_START + updateID` days. The historical CustomerMgmt
offset is set to zero there ("add by jackson 2013-7-7"), so updateID keeps
counting through every historical update. Lines 200–205 then count
`c_dob < batchDate - ONE_CENTURY_IN_MS` as too old and `c_dob > batchDate`
as too young. `ONE_CENTURY_IN_MS` is 3,155,760,000,000 ms, which is
`DAYS_PER_CENTURY` = 36,525 days. Both values were read from the constant pool of
`pdgf/util/Constants.class` in `pdgf.jar`.

The Batch b update ID is `CMUpdateLastID + b - 1`. `CMUpdateLastID` is
computed from the sizing properties in `config/tpc-di-schema.xml` lines
98–102. PDGF's SF is 1000 times DIGen's `-sf`. For SF=10 the update ID is
435, so Batch2 is judged against 2018-09-15 rather than 2017-07-08, with
a too-old cutoff of 1918-09-15 rather than 1917-07-08. A customer born
1917-10-27 is within range under Clause 4.6.4.5, but DIGen's counter
treats that customer as too old. That is the SF=10 Batch2 mismatch. At
SF=15 the corresponding customer was born on 1917-12-16.

Batch1 is counted separately by `CustomerMgmt-audit.xml` and passes at
every scale we ran. Its loader is unchanged.

## Evidence

DIGen 1.1.0 (`tpcdi-digen:jre8`) generated every scale factor from 3 to 20.
For each one, DIGen's log line `"Customer" update: x/y` agreed with the
computed update IDs. Each batch's DOBs were counted under both rules and
compared with that batch's `Customer_audit.csv`:

| | Batches (SF 3–20 × 2) | Agree with the counters |
|---|---:|---:|
| Calendar rule, Clause 4.6.4.5 | 36 | 19 |
| DIGen's clock, 36,525-day century | 36 | **36** |

The calendar rule fails on SF 6, 7, 9, 10, 11, 12, 14, 15, 16, 17, 18
and 19. SF 3, 5, 10 and 15 used the project staging volumes. All the
other scale factors were generated into a temporary volume and removed
afterwards. Batch totals at SF 10 and 15 matched the archived trials.
Computing the update ID in integer arithmetic matches PDGF's
double-precision evaluation at every SF from 3 to 100.

## Change

`customer_audit_day(scale, batch)` in `tpcdi/phase11_incremental.py`
computes DIGen's date. `sql/di/phase11_customer.sql` raises the alert when
`C_DOB < DATE_SUB(day, INTERVAL 36525 DAY)` or `C_DOB > day`. Each
version's `EffectiveDate` and `EndDate` still use `BatchDate.txt`. The audit
query, the source files and the generated counters are unchanged.

**This deliberately departs from Clause 4.6.4.5**, which defines the range in
calendar years from the batch date. As with the closing-batch rule for
DimTrade, we follow the generator's audit and say so. A run using the
written rule fails this audit test at 12 of the 18 scale factors from 3 to 20.

`tests/test_customer_audit_day.py` checks the computed date against the
update IDs DIGen logged and against the double-precision formula. It also
checks that the alert uses that date. Shifting the date by one day fails
128 subtests.

## End-to-end check

On 2026-12-23, full `measure_di.py` trials ran with this change and the
unstripped CustomerMgmt parser (see [sf10-opt4-audit.md](sf10-opt4-audit.md)).
The four trials ran in parallel on one Mac, so their timings are not
measurements.

| SF | Trial | Batch2 audit | Final audit | Independent checks |
|---|---|---:|---:|---|
| 3 | `par2-3` | 201/201 | 258/258 | passed |
| 5 | `par-5` | 201/201 | 258/258 | passed |
| 10 | `par-10` | 201/201 | 258/258 | passed |
| 15 | `par2-15` | 201/201 | 258/258 | passed |

In the archived trials, SF=10 scored 256/258 and SF=15 scored 257/258.

## Not established

- Whether the TPC intended this clock. The configuration does not explain
  why the offset was zeroed.
- Time zones. DIGen ran in a UTC container. In a JVM time zone with
  daylight saving time, PDGF's millisecond arithmetic could move a DOB that
  falls exactly on the cutoff day. No generated DOB fell on either cutoff.
