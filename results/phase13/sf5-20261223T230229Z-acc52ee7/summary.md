# SF=5 · sf5-20261223T230229Z-acc52ee7

Trial pa2-5 · 2026-12-23T23:02:29.268537+00:00 · Git 0378894589fb7de231826e1a34bae98d627e774f

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 1203
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 132.0

## Counts and checkpoints

Source counts {'1': 7804509, '2': 33380, '3': 33455}
PCRs (4)

- 0 · 2026-12-23 23:02:46.000
- 1 · 2026-12-23 23:04:26.000
- 2 · 2026-12-23 23:04:42.000
- 3 · 2026-12-23 23:04:58.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|7804509|100|100|100|78045.09|
|2|33380|16|16|1800|18.544444|
|3|33455|16|16|1800|18.586111|

Slower update (rows/s) 18.544444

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

- Audit and reference tables 1.61
- broker dimension 0.65
- FINWIRE dimensions 5.17
- Prospect, DimCustomer and DimAccount 12.22
- DimTrade and Fact Tables 53.84
- market history 85.42
- batch2 staging 1.57, SQL 6.73, validation 7.15, PCR 0.00, audit 155.40. phase11_market.sql 4.50, phase11_watches.sql 0.65, phase11_prospect.sql 0.57
- batch3 staging 1.55, SQL 6.61, validation 7.32, PCR 0.00, audit 133.93. phase11_market.sql 4.31, phase11_prospect.sql 0.65, phase11_watches.sql 0.59
- Concurrent visibility work 13.11

## Environment

- cpu = arm
- logical_cpus = 8
- ram_bytes = 17179869184
- os = macOS-27.2.1-arm64-arm-64bit-Mach-O
- python = 3.14.8
- docker_version = Docker version 29.8.1, build 4a63305
- docker_server_cpu_ram = 29.8.1 8 12526637056
- mariadb = 11.4.13-MariaDB-ubu2404
- source_kib = 476444
- warehouse_kib = 4324128

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
