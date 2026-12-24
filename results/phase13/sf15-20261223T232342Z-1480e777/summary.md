# SF=15 · sf15-20261223T232342Z-1480e777

Trial pa2-15 · 2026-12-23T23:23:42.096324+00:00 · Git 0378894589fb7de231826e1a34bae98d627e774f

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 1966
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 455.0

## Counts and checkpoints

Source counts {'1': 24158202, '2': 101709, '3': 101707}
PCRs (4)

- 0 · 2026-12-23 23:24:07.000
- 1 · 2026-12-23 23:30:00.000
- 2 · 2026-12-23 23:30:52.000
- 3 · 2026-12-23 23:31:42.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|24158202|353|353|353|68436.832861|
|2|101709|52|52|1800|56.505|
|3|101707|50|50|1800|56.503889|

Slower update (rows/s) 56.503889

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

- Audit and reference tables 1.71
- broker dimension 1.15
- FINWIRE dimensions 15.05
- Prospect, DimCustomer and DimAccount 35.01
- DimTrade and Fact Tables 218.59
- market history 313.05
- batch2 staging 2.52, SQL 26.82, validation 22.47, PCR 0.00, audit 1011.74. phase11_market.sql 19.17, phase11_prospect.sql 2.05, phase11_trade.sql 1.98
- batch3 staging 2.97, SQL 22.21, validation 23.84, PCR 0.00, audit 946.44. phase11_market.sql 15.54, phase11_prospect.sql 2.08, phase11_trade.sql 1.44
- Concurrent visibility work 50.81

## Environment

- cpu = arm
- logical_cpus = 8
- ram_bytes = 17179869184
- os = macOS-27.2.1-arm64-arm-64bit-Mach-O
- python = 3.14.8
- docker_version = Docker version 29.8.1, build 4a63305
- docker_server_cpu_ram = 29.8.1 8 12526637056
- mariadb = 11.4.13-MariaDB-ubu2404
- source_kib = 1495928
- warehouse_kib = 10497172

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
