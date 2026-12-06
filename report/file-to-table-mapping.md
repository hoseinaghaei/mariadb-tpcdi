# How every source file becomes warehouse rows

**You should not have to open the specification to work on a phase.** Everything
here is transcribed from `../spec/tpc-di_v1.1.0.pdf` with the clause cited, so
the detail lives where the code is.

Two things are covered: **what feeds what** (§1–§4), and **why each phase reads
its data in one pass or in pieces** (§5).

Measured at SF=5. File sizes scale linearly with the scale factor except
`DailyMarket.txt`, which grows slightly faster — see §5.6.

---

## 1. The Batch1 inventory

| File | Bytes | Lines | Feeds | Phase |
|---|---:|---:|---|---|
| `BatchDate.txt` | 12 | 1 | the batch date, used by several transforms | — |
| `Date.txt` | 3,501,598 | 25,933 | `DimDate` | 4 |
| `Time.txt` | 4,782,598 | 86,400 | `DimTime` | 4 |
| `Industry.txt` | 2,680 | 102 | `Industry` | 4 |
| `StatusType.txt` | 89 | 6 | `StatusType` | 4 |
| `TaxRate.txt` | 17,039 | 320 | `TaxRate` | 4 |
| `TradeType.txt` | 99 | 5 | `TradeType` | 4 |
| `HR.csv` | 2,016,550 | 25,000 | `DimBroker` | 5 |
| `FINWIRE*` (203 files) | 46,301,328 | 204,561 | `DimCompany`, `DimSecurity`, `Financial` | 6 |
| `CustomerMgmt.xml` | 15,622,194 | 541,601 | `DimCustomer`, `DimAccount` | 7 |
| `Prospect.csv` | 5,200,493 | 24,970 | `Prospect` | 7 |
| `CashTransaction.txt` | 54,627,929 | 602,115 | `FactCashBalances` | 8 |
| `HoldingHistory.txt` | 12,988,969 | 602,956 | `FactHoldings` | 8 |
| `WatchHistory.txt` | 69,769,750 | 1,500,311 | `FactWatches` | 8 |
| `Trade.txt` | 64,075,858 | 650,412 | `DimTrade` | 8 |
| `TradeHistory.txt` | 53,665,094 | 1,634,784 | `DimTrade` (status history) | 8 |
| `DailyMarket.txt` | 142,245,151 | 2,422,064 | `FactMarketHistory` | 9 |
| `*_audit.csv` (238 files) | — | 1,402 data rows | `Audit` | 4 |

Batch2 and Batch3 carry nine files each — the OLTP CDC extracts plus
`Prospect.csv` and `BatchDate.txt` — about 5.6 MB per batch. Phase 11.

**Every file is CRLF**, because `PDGF/Constants.properties` sets
`DEFAULT_LINESEPARATOR=CRLF`. Always `LINES TERMINATED BY '\r\n'`, and in
Python always strip `\r`. Loaded with the default `'\n'` the last column of
every row silently keeps a carriage return.

---

## 2. The simple ones: one file, one table

Delimiter `|` unless stated. Field order is the target table's column order, so
the `LOAD DATA` column list is positional — see `../sql/di/02_load_reference.sql`.

| File | Table | Fields | Clause |
|---|---|---:|---|
| `Date.txt` | `DimDate` | 18 | 2.2.2.7 / 4.5.5 |
| `Time.txt` | `DimTime` | 10 | 2.2.2.15 / 4.5.7 |
| `Industry.txt` | `Industry` | 3 | 2.2.2.11 / 4.5.13 |
| `StatusType.txt` | `StatusType` | 2 | 2.2.2.13 / 4.5.16 |
| `TaxRate.txt` | `TaxRate` | 3 | 2.2.2.14 / 4.5.17 |
| `TradeType.txt` | `TradeType` | 4 | 2.2.2.18 / 4.5.18 |

**The one trap:** boolean fields arrive as the words `true` and `false`, not
the `"0"`/`"1"` Clause 2.2.1 Table 2.2.1 promises. Affects
`DimDate.HolidayFlag`, `DimTime.MarketHoursFlag`, `DimTime.OfficeHoursFlag`.
Assigned straight across, every flag becomes 0 and nothing complains.

---

## 3. `HR.csv` → `DimBroker` (Phase 5)

Comma-delimited, **no header**, nine fields, 25,000 rows. Clause 2.2.2.10.

| # | Source field | → `DimBroker` |
|---:|---|---|
| 1 | `EmployeeID` | `BrokerID` |
| 2 | `ManagerID` | `ManagerID` |
| 3 | `EmployeeFirstName` | `FirstName` |
| 4 | `EmployeeLastName` | `LastName` |
| 5 | `EmployeeMI` | `MiddleInitial` |
| 6 | `EmployeeJobCode` | **the filter — not stored** |
| 7 | `EmployeeBranch` | `Branch` |
| 8 | `EmployeeOffice` | `Office` |
| 9 | `EmployeePhone` | `Phone` |

**Filter (Clause 4.5.2.1):** keep only `EmployeeJobCode = 314`. Everything else
is an employee, not a broker, and is ignored — 7,144 of 25,000 at SF=5.

**Derived columns:** `SK_BrokerID` a new unique surrogate key (4.4.1.3);
`IsCurrent = 1`; `EndDate = 9999-12-31` (4.4.1.2); `BatchID = 1` (4.4.2.1);
`EffectiveDate` = **the earliest date in `DimDate`**, which is why Phase 4 must
run first.

---

## 4. `FINWIRE*` → three tables (Phase 6)

203 files, one per quarter, `FINWIRE1967Q1` to `FINWIRE2017Q3`. Clause 2.2.2.8.

### 4.1 Telling the three record types apart

**Characters 16–18 of the line.** Nothing else distinguishes them.

```
19670101-173145CMPkkhSvCsfgbDUvsiZWtPQwjkY...
19670425-114814SECAAAAAAAAAAAAAAACOMMONACTV...
19670401-065923FIN196721967040119670401...
│              │││
1            15 │└ 18
                16
```

Positions 1–15 are always `PTS`, the posting timestamp, `YYYYMMDD-HHMMSS`. In
Python, 0-indexed: `kind = line[15:18]`.

At SF=5: **2,500 `CMP`**, **4,000 `SEC`**, **198,061 `FIN`**. A fourth value
would mean a record we cannot classify, which is why the Phase 2 check asserts
exactly three.

### 4.2 Fixed-width, with one variable field

No separators. Text is padded right with spaces, numbers padded left. An empty
field is all spaces. **Every field must be stripped after slicing.**

The last field of `SEC` and `FIN` is `CoNameOrCIK`, and it is **either** a
10-digit CIK **or** a 60-character company name. Clause 2.2.2.8:

> *"in some cases the last field may contain a company name (60 characters) or
> a CIK number (10 digits)"*

Decide by record length, or by whether the trailing text is all digits. At SF=5
the split is close to even — `SEC` 2,013 short / 1,987 long; `FIN` 99,353 /
98,708. **Get this wrong and half the records attach to the wrong company,
silently, while row counts still look right.**

Measured lengths confirm the field tables below (each is one more than the sum
of the widths, because the line still carries its `\r`):

| Type | Widths sum | Measured line length |
|---|---:|---|
| `CMP` | 543 | 544 |
| `SEC` | 160 + (10 or 60) | 171 or 221 |
| `FIN` | 186 + (10 or 60) | 197 or 247 |

### 4.3 `CMP` → `DimCompany` (Clause 4.5.3)

Offsets are 0-indexed Python slices, computed from the widths in Table 2.2.8.

| Field | Width | Slice | → `DimCompany` |
|---|---:|---|---|
| `PTS` | 15 | `[0:15]` | drives `EffectiveDate` |
| `RecType` | 3 | `[15:18]` | the discriminator |
| `CompanyName` | 60 | `[18:78]` | `Name` |
| `CIK` | 10 | `[78:88]` | `CompanyID` |
| `Status` | 4 | `[88:92]` | `Status` (via `StatusType`) |
| `IndustryID` | 2 | `[92:94]` | `Industry` (via `Industry.IN_ID`) |
| `SPrating` | 4 | `[94:98]` | `SPrating`, and `isLowGrade` |
| `FoundingDate` | 8 | `[98:106]` | `FoundingDate` |
| `AddrLine1` | 80 | `[106:186]` | `AddressLine1` |
| `AddrLine2` | 80 | `[186:266]` | `AddressLine2` |
| `PostalCode` | 12 | `[266:278]` | `PostalCode` |
| `City` | 25 | `[278:303]` | `City` |
| `StateProvince` | 20 | `[303:323]` | `StateProv` |
| `Country` | 24 | `[323:347]` | `Country` |
| `CEOname` | 46 | `[347:393]` | `CEO` |
| `Description` | 150 | `[393:543]` | `Description` |

### 4.4 `SEC` → `DimSecurity` (Clause 4.5.6)

| Field | Width | Slice | → `DimSecurity` |
|---|---:|---|---|
| `PTS` | 15 | `[0:15]` | drives `EffectiveDate` |
| `RecType` | 3 | `[15:18]` | the discriminator |
| `Symbol` | 15 | `[18:33]` | `Symbol` |
| `IssueType` | 6 | `[33:39]` | `Issue` |
| `Status` | 4 | `[39:43]` | `Status` (via `StatusType`) |
| `Name` | 70 | `[43:113]` | `Name` |
| `ExID` | 6 | `[113:119]` | `ExchangeID` |
| `ShOut` | 13 | `[119:132]` | `SharesOutstanding` |
| `FirstTradeDate` | 8 | `[132:140]` | `FirstTrade` |
| `FirstTradeExchg` | 8 | `[140:148]` | `FirstTradeOnExchange` |
| `Dividend` | 12 | `[148:160]` | `Dividend` |
| `CoNameOrCIK` | 10 or 60 | `[160:]` | resolves `SK_CompanyID` |

`SK_CompanyID` is resolved from `CoNameOrCIK` against `DimCompany` — by
`CompanyID` when it is all digits, by `Name` when it is not — **and against the
row current at this record's date**, not the latest row (Table 4.3).

### 4.5 `FIN` → `Financial` (Clause 4.5.14)

| Field | Width | Slice | → `Financial` |
|---|---:|---|---|
| `PTS` | 15 | `[0:15]` | — |
| `RecType` | 3 | `[15:18]` | the discriminator |
| `Year` | 4 | `[18:22]` | `FI_YEAR` |
| `Quarter` | 1 | `[22:23]` | `FI_QTR` |
| `QtrStartDate` | 8 | `[23:31]` | `FI_QTR_START_DATE` |
| `PostingDate` | 8 | `[31:39]` | — |
| `Revenue` | 17 | `[39:56]` | `FI_REVENUE` |
| `Earnings` | 17 | `[56:73]` | `FI_NET_EARN` |
| `EPS` | 12 | `[73:85]` | `FI_BASIC_EPS` |
| `DilutedEPS` | 12 | `[85:97]` | `FI_DILUT_EPS` |
| `Margin` | 12 | `[97:109]` | `FI_MARGIN` |
| `Inventory` | 17 | `[109:126]` | `FI_INVENTORY` |
| `Assets` | 17 | `[126:143]` | `FI_ASSETS` |
| `Liabilities` | 17 | `[143:160]` | `FI_LIABILITY` |
| `ShOut` | 13 | `[160:173]` | `FI_OUT_BASIC` |
| `DilutedShOut` | 13 | `[173:186]` | `FI_OUT_DILUT` |
| `CoNameOrCIK` | 10 or 60 | `[186:]` | resolves `SK_CompanyID` |

`FI_BASIC_EPS` is what Phase 9 sums over the trailing four quarters to compute
`FactMarketHistory.PERatio`.

---


## 5. Phase 8 sources: trades and facts

All five historical source files are pipe-delimited. Their historical-load
formats omit `CDC_FLAG` and `CDC_DSN`. The actual SF3 files were checked:
`Trade.txt` has 14 fields, `TradeHistory.txt` has 3, and each of the three
fact source files has 4. All use CRLF line endings.

### 5.1 `Trade.txt` → `DimTrade` (Clause 2.2.2.17 / 4.5.8)

Fourteen fields, in this exact order:

| # | Source field | → `DimTrade` / use |
|---:|---|---|
| 1 | `T_ID` | `TradeID` |
| 2 | `T_DTS` | Source trade timestamp; not the status event timestamp |
| 3 | `T_ST_ID` | Resolve `Status` through `StatusType.ST_ID` |
| 4 | `T_TT_ID` | Resolve `Type` through `TradeType.TT_ID` |
| 5 | `T_IS_CASH` | `CashFlag` |
| 6 | `T_S_SYMB` | Resolve security and company keys through `DimSecurity` |
| 7 | `T_QTY` | `Quantity` |
| 8 | `T_BID_PRICE` | `BidPrice` |
| 9 | `T_CA_ID` | Resolve account, customer and broker keys through `DimAccount` |
| 10 | `T_EXEC_NAME` | `ExecutedBy` |
| 11 | `T_TRADE_PRICE` | `TradePrice` |
| 12 | `T_CHRG` | `Fee` |
| 13 | `T_COMM` | `Commission` |
| 14 | `T_TAX` | `Tax` |

### 5.2 `TradeHistory.txt` → `DimTrade` (Clause 2.2.2.16 / 4.5.8)

Three fields:

| # | Source field | → `DimTrade` / use |
|---:|---|---|
| 1 | `TH_T_ID` | Matches `TradeID` |
| 2 | `TH_DTS` | Status event timestamp; drives create/close date and time |
| 3 | `TH_ST_ID` | Status event code |

**Transformation:** logically join the files on `T_ID = TH_T_ID`. Insert a
new `DimTrade` row when the trade is first encountered; update that row for
subsequent history events.

For `SBMT` with trade types `TMB` or `TMS`, or for `PNDG`, set the creation
date and time from `TH_DTS`. For `CMPT` or `CNCL`, set the closing date and
time from `TH_DTS`. Time keys use one-second resolution.

Resolve security and company keys using the `DimSecurity` version current at
the earliest `TH_DTS` for that trade. Resolve account, customer and broker
keys using the `DimAccount` version current at that same earliest event.
Preserve these original dimension keys during later status updates.

`BatchID` is assigned when the row is initially inserted, not overwritten
by later status events. The commission and fee validation rules in 4.5.8.3
and 4.5.8.4 must also be retained.

**Traps:** `T_DTS` is not a substitute for `TH_DTS` when deriving the
status-based creation and closing timestamps. Do not replace the original
dimension keys when a later history event updates a trade.

### 5.3 `CashTransaction.txt` → `FactCashBalances` (Clause 2.2.2.3 / 4.5.9)

Four fields:

| # | Source field | → `FactCashBalances` / use |
|---:|---|---|
| 1 | `CT_CA_ID` | Match `DimAccount.AccountID` |
| 2 | `CT_DTS` | Resolve account version and `DimDate` |
| 3 | `CT_AMT` | Amount added to the daily account balance |
| 4 | `CT_NAME` | Transaction description; not stored in the fact |

**Filter:** none for the historical load.

**Transformation:** group transactions by account and calendar date. Produce
one row per account that had transactions on that date. Its `Cash` value is
the previous balance plus the sum of all `CT_AMT` values for that account
on that date. Use zero when no previous balance exists.

Resolve `SK_CustomerID` and `SK_AccountID` from the `DimAccount` version
effective at `CT_DTS`. Resolve `SK_DateID` using the date portion of
`CT_DTS`. Set `BatchID` according to Clause 4.4.2.

**Trap:** the running balance must follow the natural `AccountID`, not only
the account surrogate key. A new `DimAccount` surrogate key may be created
between cash transactions for the same account.

### 5.4 `HoldingHistory.txt` → `FactHoldings` (Clause 2.2.2.9 / 4.5.10)

Four fields:

| # | Source field | → `FactHoldings` |
|---:|---|---|
| 1 | `HH_H_T_ID` | `TradeID` — original holding trade |
| 2 | `HH_T_ID` | `CurrentTradeID` — current modifying trade |
| 3 | `HH_BEFORE_QTY` | Source before-quantity; not stored |
| 4 | `HH_AFTER_QTY` | `CurrentHolding` |

**Filter:** none for the historical load.

**Transformation:** match `HH_T_ID` to `DimTrade.TradeID`. Retrieve
`SK_CustomerID`, `SK_AccountID`, `SK_SecurityID`, `SK_CompanyID` and
`CurrentPrice` from that current trade. Use its `SK_CloseDateID` and
`SK_CloseTimeID` for `SK_DateID` and `SK_TimeID`. Set `BatchID` according
to Clause 4.4.2.

**Trap:** preserve negative holdings. A customer may have a short position.
Do not use `HH_BEFORE_QTY` as the current holding.

### 5.5 `WatchHistory.txt` → `FactWatches` (Clause 2.2.2.19 / 4.5.12)

Four fields:

| # | Source field | → `FactWatches` / use |
|---:|---|---|
| 1 | `W_C_ID` | Resolve customer through `DimCustomer` |
| 2 | `W_S_SYMB` | Resolve security through `DimSecurity` |
| 3 | `W_DTS` | Resolve date and effective dimension versions |
| 4 | `W_ACTION` | `ACTV` inserts; `CNCL` removes |

**Filter:** no rows are discarded. Handle both action types.

**ACTV:** insert a watch row. Resolve the customer and security versions
current at `W_DTS`. Set `SK_DateID_DatePlaced` from `W_DTS`,
`SK_DateID_DateRemoved` to `NULL` and assign `BatchID`.

**CNCL:** locate the existing open watch for the same natural customer and
security, then set `SK_DateID_DateRemoved` from `W_DTS` and update
`BatchID`. The customer or security surrogate key may have changed since
activation, so matching only the current surrogate keys is unsafe.

**Trap:** a cancellation updates an existing watch; it does not insert a
second row. Match across surrogate-key changes using the natural customer
and security identities while preserving the keys stored on the original
watch.


## 6. Why each phase reads its data the way it does

The question for every phase is the same: **one pass over everything, or in
pieces?** The answers differ, and each has a reason.

### 6.1 The general rule

Read the whole of a file in one `LOAD DATA`, then transform set-based in SQL.
Chunk only when something forces it. Rows never travel one at a time between
Python and the server — that is the slowest possible shape and there has been
no reason to reach for it.

### 6.2 Phase 2, generation — one invocation, not our choice

DIGen writes all three batches itself from a single command and offers no way
to split the work. 465 MB in 29 s at SF=5. Generation is untimed under Clause
1.2.2.1.1, so there would be nothing to gain anyway.

### 6.3 Phase 4, the `Audit` table — 238 statements, forced

`LOAD DATA` takes no wildcard, so 238 files mean 238 statements. They are
concatenated into one SQL block and sent in a single connection, so it is 238
statements but one round trip. 1,402 rows total — the count is irrelevant to
performance; the file count is simply a constraint.

The six reference files are one `LOAD DATA` each, whole file at a time. The
largest, `Time.txt`, is 4.8 MB.

### 6.4 Phase 5, `DimBroker` — whole file, one pass

2.0 MB, 25,000 rows, **3.7 s** end to end at SF=5 (1.7 s at SF=3), most of it
container round-trips rather than data. Scaling is linear at roughly 400 KB per
unit of scale factor, so SF=100 would be 40 MB and 500,000 rows — still one
pass, still seconds. No reason to chunk, now or later.

### 6.5 Phase 6, FINWIRE — all 203 files in one pass, deliberately

The files are small: 46.3 MB and 204,561 records in total, which fits in memory
with room to spare even at a much larger scale factor.

**But the reason for one pass is correctness, not size.** SCD-2 effective
dating depends on processing records in posting-timestamp order, and that order
is global across all 203 files — a company posted in `FINWIRE1990Q1` can be
superseded by a record in `FINWIRE1990Q2`. Parsing file by file and loading
each separately would produce correct-looking rows with the wrong effective
dates wherever a natural key spans a quarter boundary.

So: Python reads all 203 files, classifies each record by characters 16–18,
writes three TSVs, and three `LOAD DATA` statements stage them. The SCD-2
transform then runs as set-based SQL over the staged rows in `PTS` order.

### 6.6 Phase 8 and 9, the facts — one `LOAD DATA` per file

These are the big ones. `DailyMarket.txt` is 142 MB and 2.4 M rows at SF=5, and
it is the one file that grows **faster than linear**: `DM_RECORDS` went
1,282,768 → 2,422,064 between SF=3 and SF=5, a ratio of 1.89 where everything
else was 1.66. Extrapolating it from SF=5 will understate it.

Still one `LOAD DATA` each. MariaDB streams the file; it does not materialise
it in memory, and a single bulk load is far cheaper than several. The thing to
watch is InnoDB buffer pool and redo log size, not the statement count.

**Phase 9 is where chunking may genuinely be needed**, and if so it will be for
the transform rather than the load. `FactMarketHistory` needs, for each of 2.4 M
rows, a 52-week lookback for high, low and the earliest date each occurred,
plus a trailing-four-quarters EPS join. A window function over the whole table
is the right shape; if it will not fit, the natural split is **by security**,
because the window never crosses securities — not by date, which would cut the
lookback in half at every boundary. That decision belongs in Phase 9 with a
measurement behind it, not here.

### 6.7 Phase 11, the incremental updates — one pass per batch

Batch2 and Batch3 are 5.6 MB each. The phases are separate because the
specification requires it (Clause 7.2.5.1), not for any size reason.

---

## 6. Phase 9: DailyMarket to FactMarketHistory

Clauses 2.2.2.6 (Table 2.2.10), 3.2.11 and 4.5.11. Historical
`Batch1/DailyMarket.txt` has six pipe-separated fields, no header and no CDC
prefix. The loader accepts LF and CRLF and removes the final carriage return.

| Position | Source | Target / use |
|---|---|---|
| 1 | DM_DATE | DimDate.DateValue -> SK_DateID; historical lookup date |
| 2 | DM_S_SYMB | DimSecurity.Symbol; stable rolling-window partition |
| 3 | DM_CLOSE | ClosePrice; denominator of Yield and numerator of PERatio |
| 4 | DM_HIGH | DayHigh; rolling maximum |
| 5 | DM_LOW | DayLow; rolling minimum |
| 6 | DM_VOL | Volume |

Resolve the security with `EffectiveDate <= DM_DATE < EndDate`, taking its
SK_CompanyID and Dividend. Yield is `100 * Dividend / DM_CLOSE`.
BatchID is 1. The high/low window is **(DM_DATE - INTERVAL 1 YEAR, DM_DATE]**,
including the current day and excluding the anniversary, with the earliest
date winning equal prices. It must cross changes to SK_SecurityID.

Earnings are summed over the four completed calendar quarters before the
market date's quarter, using Financial joined through DimCompany.CompanyID
across all historical company versions. Missing quarters contribute no rows,
not older replacement quarters. This is our reading of "previous 4 quarters"
in 4.5.11.2; it does not use FINWIRE posting timestamps as release dates.
No matching earnings gives NULL PERatio and one alert per source row, with
MessageData `DM_S_SYMB = <symbol>`. A zero EPS sum also gives NULL and an alert
(division by zero has no representable P/E); negative EPS remains valid.

MariaDB streams one LOAD DATA into a staging table keyed by (symbol, date).
SQL window calculations run on bounded groups of complete symbols. Date
chunks would discard lookback history. Numeric RANGE frames of 364 or 365
preceding days are selected using the actual calendar-year length, because
MariaDB does not support date INTERVAL window frames. Price/date pairs are
packed as exact integers so MAX/MIN also selects the earliest tied date.
No source rows or dimension lookups travel through Python during loading.
The completed result is published in one transaction, preserving an existing
historical result if staging or transformation fails.

## 7. What is still to be transcribed

### Phase 11 incremental input inventory (Clauses 2.2.2 and 4.6)

Each Batch2/3 contains `BatchDate.txt` (one date) and the following files.
All except Prospect use pipe-separated CDC records, beginning with
`CDC_FLAG|CDC_DSN`; Prospect is CSV and has no CDC columns. Field counts
include CDC columns. `CDC_DSN` establishes source order within a file;
do not assume that it is contiguous or globally ordered across files.

| Source | Fields | Target / rule |
|---|---:|---|
| Account.txt | 8 | DimAccount; I/U, daily SCD-2 and customer cascade |
| Customer.txt | 33 | DimCustomer; I/U, daily SCD-2 and demographic lookup |
| Trade.txt | 16 | DimTrade; I/U, preserve original dimension keys |
| CashTransaction.txt | 6 | FactCashBalances; daily sums across account versions |
| HoldingHistory.txt | 6 | FactHoldings; lookup current trade |
| WatchHistory.txt | 6 | FactWatches; ACTV/CNCL against natural customer/security |
| DailyMarket.txt | 8 | FactMarketHistory; preserve prior-year lookback |
| Prospect.csv | 22 | Prospect; compare source attributes, then IsCustomer |
| BatchDate.txt | 1 | batch date and effective date |

Customer updates precede account updates; account and security resolution
precede trade and fact updates. Prospect demographics and IsCustomer form a
dependency cycle and must follow Clauses 4.6.4 and 4.6.14, not a naive
single upsert. Reference, broker, company, security and financial tables
do not change during incremental batches. The Phase 11 implementation sets
a closed trade's BatchID to its close batch, following the team's audit-first
decision; this intentionally differs from Clause 4.6.7.2, which specifies the
creation batch. Original dimension surrogate keys remain unchanged.

Phase 10 introduces no new source-field transformations. It creates a clean
warehouse and its empty validation/PCR 0, then orchestrates the mappings in
Phases 4–9. Phase 4 belongs inside the historical interval: Clause 7.2.3.4
forbids source reads during initialization. The unchanged adapted validation
SQL produces 24 `Validation` records plus PCR 1 after the loaders finish.
`MessageDateAndTime(PCR 1) - MessageDateAndTime(PCR 0)` is the historical
elapsed time (Clauses 7.5.1–2). Audit execution follows that checkpoint;
its runtime is not part of this interval. Verification must use the persisted
records without appending a second copy, and independently compare their
values with a fresh validation inside a rolled-back transaction.

This document covers the historical mappings and the incremental input
inventory. Refer to the Phase 11 SQL and report for transformation details.

Keep the same shape: the field table, the filter, the derived columns, and
the trap that would otherwise cost someone an afternoon.
