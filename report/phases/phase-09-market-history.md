# Phase 9: historical market prices

## 1. Goal

Build FactMarketHistory from Batch1/DailyMarket.txt according to TPC-DI 1.1.0
Clause 4.5.11. Phase 4 provides dates and Audit; Phase 6 provides security,
company and financial history. Phase 8 is not a dependency of this table, so
this branch can be tested independently of the Phase 8 pull request.

## 2. Inputs and mapping

| Input | Clause | Use |
|---|---|---|
| DailyMarket.txt | 2.2.2.6, Table 2.2.10 | Date, symbol, close, high, low, volume |
| DimSecurity | 4.5.11.2 | Security/company keys and dividend valid on that day |
| DimCompany + Financial | 4.5.11.2 | Earnings across versions of the same CompanyID |
| DimDate | 4.5.5, 4.5.11.2 | Trading date and high/low date keys |
| Audit | 2.2.2.20 | Independently generated DM_RECORDS count for Batch1 |

The full field mapping is in `report/file-to-table-mapping.md`, section 6.
`EffectiveDate <= day < EndDate` selects a historical security version.
The selected security supplies its SK_CompanyID and Dividend.

The rolling interval is `(day - INTERVAL 1 YEAR, day]`, not 52 times seven
days and not the preceding 365 rows. Equal highs/lows retain the earliest
trading date inside that interval. Partitions use Symbol, never SK_SecurityID.

We interpret "previous 4 quarters prior to DM_DATE" as the four completed
calendar quarters preceding the trading date's quarter. Financial years and
quarters are checked against calendar quarter dates by the existing TPC audit.
Only earnings in those four slots contribute; a missing quarter is not filled
with an older quarter. We do not infer financial publication availability from
FINWIRE's posting timestamps. Earnings are matched by CompanyID through every
DimCompany version, even when a version changed during the lookback.

Missing earnings produce NULL P/E and one exact `No earnings for company`
alert per daily source row, including `DM_S_SYMB = <symbol>` in MessageData
(4.5.11.3). A zero sum also produces NULL and an alert to avoid division by
zero; this is an explicitly documented edge-case interpretation. Negative
earnings produce a negative P/E. All arithmetic uses exact decimal types.

## 3. Execution and scaling

`tpcdi/phase09_market_history.py` is registered in the existing driver.
`sql/di/phase09_market_stage.sql` bulk-loads the entire file once, directly
inside MariaDB. LF and CRLF source files both work. The source staging primary
key is `(DM_S_SYMB, DM_DATE)`; duplicates fail instead of silently adding facts.

`sql/di/phase09_market_transform.sql` processes at most 32 complete symbols per
statement. Python paginates the symbol keys and sends set-based SQL, never
source rows or per-row lookups. Splitting by symbol bounds the window working
set as the number of securities grows, without cutting a year's history at a
chunk boundary. Growth in the history of a single security still increases the
size of that partition; this is not a claim of constant server memory under
arbitrary histories. Staging and the completed replacement use disk space
proportional to the input. The original source volume is mounted read-only.

MariaDB lacks date INTERVAL RANGE frames (see its
[window-function documentation](https://mariadb.com/docs/server/reference/sql-functions/special-functions/window-functions/window-functions-overview)).
We order by TO_DAYS and calculate
numeric RANGE windows with 364 and 365 preceding days, selecting the frame
according to the actual length of the calendar-year interval. The result is
correct on February 29 and around leap-year boundaries. Prices in integer
cents occupy the upper digits of an exact price/date pair; its lower seven
digits encode the date (inverted for MAX). One MAX/MIN therefore selects both
the extreme price and its earliest date without a large self-join.

The earnings lookup is small: each financial quarter contributes to the next
four market-quarter slots. Its key is `(CompanyID, QuarterID)`.

The complete replacement is built in `tpcdi_stage`, checked for row loss, then
published together with its alerts and status message in one transaction.
Failed staging or unresolved lookups leave the previous published result
intact. `--keep` does not change it; `--force` replaces it. A historical reload
refuses to overwrite a warehouse that already contains Batch2/3 market rows.

Timings printed by Phase 9 are diagnostic wall-clock timings, not the official
TPC-DI metric. Phase 13 will use PCR timestamps as required by Clause 7.5.1.

## 4. Results

Measured on 29 November 2026: Windows host, Python 3.15.0, Docker Engine
29.8.0, MariaDB 11.4.14 (Ubuntu 24.04 image), Docker reporting 20 CPUs and
16,467,521,536 bytes of memory. These are development runs on a shared host;
other verification work ran concurrently, so the timings are not an isolated
performance experiment or official TPC-DI scores.

| Measurement | SF=3 | SF=5 |
|---|---:|---:|
| Generated source volume | 268.5 MiB | 465.3 MiB |
| DailyMarket / FactMarketHistory rows | 1,282,768 | 2,422,064 |
| No-earnings alerts | 189,070 | 235,305 |
| Stage, final rebuilt warehouse | 6.74 s | 10.62 s |
| Transform, final rebuilt warehouse | 63.25 s | 88.83 s |
| Publish, final rebuilt warehouse | 4.77 s | 6.80 s |
| Phase 9 total, final rebuilt warehouse | 74.75 s | 106.24 s |

The first loads before the initialization-checkpoint fix took 53.42 s and
101.75 s respectively. The formula/row results were unchanged; these earlier
warehouses were replaced because their real batch-0 validation was missing.
Final verification was reviewed on 30 November 2026:

| Validation | SF=3 | SF=5 |
|---|---:|---:|
| Full implemented pipeline | 168 passed, 0 failed | 168 passed, 0 failed |
| Phase 9 checks within that run | 27 passed | 27 passed |
| Applicable historical market audit tests | 5 / 5 OK | 5 / 5 OK |
| Whole TPC audit after temporary validation | 154 / 190 OK | 155 / 190 OK |

The separate regression suite passed all **10 tests**, including the Docker
integration cases and deliberate corruption. The complete TPC audit still
needs Phase 8 and later historical/incremental orchestration; Phase 9 does not
claim a qualified benchmark run. The measured batch-0 checkpoint exposes
additional audit result rows, so the total is no longer the earlier 167.

Local raw verification logs are in ignored `results/phase09-sf3-verify.log`
and `results/phase09-sf5-verify.log`. Both verification commands exited zero.

## 5. Validation

The independent verifier streams every market row using `--quick`. It keeps
monotonic deques for one symbol's calendar-year high/low and a bounded group
of companies' financial histories. Its Python algorithm shares no SQL window
expressions or computed earnings tables with the loader. It checks every
derived price, date, ratio, dividend yield, raw field and historical key.

A canonical multiset SHA-256 sum of all six input fields, plus the row count,
compares staging with the original file regardless of row order. Alerts are
compared by symbol and exact message contents. The verifier does not create
tables, change data or retain validation messages. CHECKSUM TABLE confirms
the audit helper leaves DImessages unchanged.

The fixture tests use a uniquely named MariaDB container with no host port,
then stop and remove only that container and its anonymous volume. Cases:

- leap-day windows, excluded anniversary, earliest equal-price ties;
- security and company version changes inside the lookback;
- completed-quarter boundaries, missing quarters and a very old EPS record
  that must not substitute for a missing recent quarter;
- absent, zero and negative earnings; maximum supported prices and volume;
- unordered input, LF and CRLF, keep, replacement and alert idempotency;
- rejection of duplicate source keys and unresolved securities while keeping
  the previous published result;
- deliberate corruption of one high-date key, detected as one mismatch and
  restored afterwards (including a checksum check).

The pure deque test also compares against a brute-force reference over two
symbols and 1,200 calendar days with reproducible random gaps and ties.

### What the unchanged TPC audit can establish now

There are six named FactMarketHistory audit tests, but `FactMarketHistory
batches` explicitly requires three batches and maximum BatchID 3. Phase 9
loads only Batch1, so this test belongs to Phase 11. The verifier requires the
other five tests to pass for Batch1 or their unbatched result. Batch2/3 row-count
results remain outside Phase 9. No audit SQL is edited or weakened.

The original phase-plan instruction to compare windows grouped by Symbol and
SK_SecurityID was contradictory: those results can legitimately differ at a
version boundary. We instead verify the natural-symbol window independently
and test a boundary where grouping by surrogate key would be wrong.

## 6. Defects found

### Existing Windows TSV pipe conversion

The first prerequisite load failed in Phase 6 with `SK_CompanyID cannot be
null`. On Windows, Python text-mode subprocess stdin converted LF into CRLF.
The Linux MariaDB client expected LF, leaving a literal carriage return at
the end of CoNameOrCIK. A value such as `0000000000` became hex ending in
`30300D`, so the numeric-name regular expression did not match. SF=3 loaded
only 59 security versions before Financial failed; SF=5 loaded 41.

The Phase 6 and Phase 7 TSV pipes now explicitly use UTF-8 and `newline='\n'`.
This preserves the existing wire format on every host. Reloading the affected
new test databases produced 3,147 security versions at SF=3 and 4,732 at SF=5,
and restored Financial loading. The regression test simulates Windows newline
translation and verifies the resulting bytes. No source files are changed.

### Fixture setup

The first fixture runs omitted mandatory company address fields. MariaDB
rejected the fixture before the phase ran. The fixture now populates all
required schema fields; the production schema was not relaxed.

### Missing initialization checkpoint

The first full SF=3 verification passed every row-level calculation but failed
TPC's FactMarketHistory row-count test. That test subtracts the batch-0
validation count from batch 1. The existing schema driver had never recorded
batch 0, so SQL subtracted NULL and reported a mismatch despite matching
source, staging and target counts.

Phase 3 now executes the unchanged validation appendix on the genuinely empty
warehouse, as required by Clause 7.2.3.5: 24 zero-valued Validation rows and one
PCR. A guard rejects an attempt to create this checkpoint on a nonempty
warehouse. Earlier phase reloads preserve batch-0 messages. Both local test
warehouses were rebuilt from their existing, unmodified generated files; no
zero counts were invented after loading. Phase 3 verifies the checkpoint,
and Phase 9 gives an actionable prerequisite error if it is missing.

This records only the initialization boundary. Phase 10 still owns the
completed historical-load boundary, and Phase 11 owns the two incremental
boundaries. The unchanged audit still requires those later phases.

## 7. What this settles, and what remains unverified

- Phase 9 can run after Phases 4 and 6, independently of Phase 8 development.
- Historical keys may change without resetting a security's price window or
  a company's earnings history.
- The six-test audit requirement needs a historical/incremental distinction.
- Phase 11 must preserve prior daily history when computing new windows.
- Scale factors larger than 5, simultaneous Phase 9 writers, incremental
  loads and official performance qualification are not claimed here.
- TPC's unavailable comparison tool remains unavailable. The unchanged audit,
  exhaustive independent checks and adversarial fixtures provide the evidence.

## 8. Reproducing this

Install Python 3.12+ and start Docker. Obtain the licensed TPC-DI 1.1.0 package
and extract it so `tools/Tools/DIGen.jar` exists. No pip packages, host MariaDB
or host Java are required. The ZIP and generator checksums matched
`tools/MANIFEST.md` on this machine.

```text
python benchmark_di.py --scale 3 --keep
python verify_di.py --scale 3
python benchmark_di.py --scale 5 --keep
python verify_di.py --scale 5
```

An older warehouse created before this checkpoint fix must first be recreated
with `python benchmark_di.py --scale N --phase 3 --force`, then loaded with
`python benchmark_di.py --scale N --keep`. This replaces that scale factor's
warehouse, but preserves its generated source volume. Do not retrofit batch-0
rows into a populated warehouse.

To reload only market history on an existing historical database:

```text
python benchmark_di.py --scale 3 --phase 9 --force
python verify_di.py --scale 3 --phase 9
python benchmark_di.py --scale 5 --phase 9 --force
python verify_di.py --scale 5 --phase 9
python -m unittest discover -s tests -v
```

For isolated integration tests in PowerShell:

```powershell
$env:TPCDI_INTEGRATION='1'
python -m unittest discover -s tests -v
Remove-Item Env:TPCDI_INTEGRATION
```

On Linux/macOS, prefix the test command with `TPCDI_INTEGRATION=1`.
Logs and generated/licensed data remain ignored by Git.
