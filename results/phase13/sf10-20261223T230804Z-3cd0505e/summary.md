# SF=10 · sf10-20261223T230804Z-3cd0505e

Trial pa2-10 · 2026-12-23T23:08:04.101970+00:00 · Git 0378894589fb7de231826e1a34bae98d627e774f

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 1691
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 273.0

## Counts and checkpoints

Source counts {'1': 15980433, '2': 67451, '3': 67381}
PCRs (4)

- 0 · 2026-12-23 23:08:24.000
- 1 · 2026-12-23 23:11:53.000
- 2 · 2026-12-23 23:12:26.000
- 3 · 2026-12-23 23:12:57.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|15980433|209|209|209|76461.401914|
|2|67451|33|33|1800|37.472778|
|3|67381|31|31|1800|37.433889|

Slower update (rows/s) 37.433889

## Verification

Appendix A (original final audit) — verified. Client exit 0. 258 OK, 0 failed, 258 returned. Coverage complete against 258 expected pairs.

Validation by batch `{'0': 24, '1': 24, '2': 24, '3': 24}`

- Original Batch 2 — PASS, 201 applicable, coverage complete. Failed checks none recorded
- Original Batch 3 (final) — PASS, 258 applicable, coverage complete. Failed checks none recorded
- Independent warehouse checks — passed
- Visibility 1 — 2 executions, 44 messages
- Visibility 2 — 1 executions, 18 messages
- Recorded timing passed = True

## Execution breakdown (wall seconds)

- Audit and reference tables 1.65
- broker dimension 0.80
- FINWIRE dimensions 10.07
- Prospect, DimCustomer and DimAccount 22.20
- DimTrade and Fact Tables 119.49
- market history 183.14
- batch2 staging 2.17, SQL 15.83, validation 14.58, PCR 0.00, audit 484.99. phase11_market.sql 10.52, phase11_watches.sql 1.92, phase11_prospect.sql 1.23
- batch3 staging 1.96, SQL 13.82, validation 15.00, PCR 0.00, audit 442.84. phase11_market.sql 9.58, phase11_prospect.sql 1.16, phase11_cash_holdings.sql 1.05
- Concurrent visibility work 28.69

## Environment

- cpu = arm
- logical_cpus = 8
- ram_bytes = 17179869184
- os = macOS-27.2.1-arm64-arm-64bit-Mach-O
- python = 3.14.8
- docker_version = Docker version 29.8.1, build 4a63305
- docker_server_cpu_ram = 29.8.1 8 12526637056
- mariadb = 11.4.13-MariaDB-ubu2404
- source_kib = 984652
- warehouse_kib = 7423664

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
