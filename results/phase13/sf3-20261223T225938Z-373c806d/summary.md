# SF=3 · sf3-20261223T225938Z-373c806d

Trial pa2-3 · 2026-12-23T22:59:38.856086+00:00 · Git 0378894589fb7de231826e1a34bae98d627e774f

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 929
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 77.0

## Counts and checkpoints

Source counts {'1': 4539962, '2': 19900, '3': 19855}
PCRs (4)

- 0 · 2026-12-23 22:59:54.000
- 1 · 2026-12-23 23:00:52.000
- 2 · 2026-12-23 23:01:02.000
- 3 · 2026-12-23 23:01:11.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|4539962|58|58|58|78275.206897|
|2|19900|10|10|1800|11.055556|
|3|19855|9|9|1800|11.030556|

Slower update (rows/s) 11.030556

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

- Audit and reference tables 1.79
- broker dimension 0.62
- FINWIRE dimensions 3.37
- Prospect, DimCustomer and DimAccount 8.58
- DimTrade and Fact Tables 32.45
- market history 48.27
- batch2 staging 1.63, SQL 4.21, validation 3.70, PCR 0.00, audit 68.90. phase11_market.sql 2.57, phase11_prospect.sql 0.49, phase11_watches.sql 0.41
- batch3 staging 1.35, SQL 3.46, validation 3.99, PCR 0.00, audit 56.74. phase11_market.sql 2.22, phase11_watches.sql 0.35, phase11_prospect.sql 0.34
- Concurrent visibility work 7.81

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
- warehouse_kib = 3096740

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
