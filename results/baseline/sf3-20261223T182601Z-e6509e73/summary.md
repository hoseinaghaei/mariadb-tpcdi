# SF=3 · sf3-20261223T182601Z-e6509e73

Trial dobclock-3 · 2026-12-23T18:26:01.691415+00:00 · Git 0378894589fb7de231826e1a34bae98d627e774f

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 589
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 223.0

## Counts and checkpoints

Source counts {'1': 4539962, '2': 19900, '3': 19855}
PCRs (4)

- 0 · 2026-12-23 18:26:26.000
- 1 · 2026-12-23 18:28:50.000
- 2 · 2026-12-23 18:29:05.000
- 3 · 2026-12-23 18:30:09.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|4539962|144|144|144|31527.513889|
|2|19900|15|15|1800|11.055556|
|3|19855|64|64|1800|11.030556|

Slower update (rows/s) 11.030556

## Verification

Appendix A (original final audit) — verified. Client exit 0. 258 OK, 0 failed, 258 returned. Coverage complete against 258 expected pairs.

Validation by batch `{'0': 24, '1': 24, '2': 24, '3': 24}`

- Original Batch 2 — PASS, 201 applicable, coverage complete. Failed checks none recorded
- Original Batch 3 (final) — PASS, 258 applicable, coverage complete. Failed checks none recorded
- Independent warehouse checks — passed
- Visibility 1 — 2 executions, 44 messages
- Visibility 2 — 2 executions, 36 messages
- Recorded timing passed = True

## Execution breakdown (wall seconds)

- Audit and reference tables 2.40
- broker dimension 0.82
- FINWIRE dimensions 4.12
- Prospect, DimCustomer and DimAccount 21.23
- DimTrade and Fact Tables 65.14
- market history 42.81
- batch2 staging 2.17, SQL 5.88, validation 6.07, PCR 0.00, audit 52.81. phase11_market.sql 4.69, phase11_prospect.sql 0.68, phase11_watches.sql 0.18
- batch3 staging 1.41, SQL 4.12, validation 5.22, PCR 0.00, audit 52.92. phase11_market.sql 3.37, phase11_prospect.sql 0.44, phase11_watches.sql 0.10
- Concurrent visibility work 10.92

## Environment

- cpu = arm
- logical_cpus = 8
- ram_bytes = 17179869184
- os = macOS-27.2.1-arm64-arm-64bit-Mach-O
- python = 3.14.8
- docker_version = Docker version 29.8.1, build 4a63305
- docker_server_cpu_ram = 29.8.1 8 12526637056
- mariadb = 11.4.13-MariaDB-ubu2404
- source_kib = 274940
- warehouse_kib = 2006056

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
