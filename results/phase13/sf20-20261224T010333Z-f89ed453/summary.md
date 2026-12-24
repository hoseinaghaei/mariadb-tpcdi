# SF=20 · sf20-20261224T010333Z-f89ed453

Trial final2-20 · 2026-12-24T01:03:33.209531+00:00 · Git c358f1ed2d5da9b1f5c45870f448dde2d5b6a943

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 2189
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 692.0

## Counts and checkpoints

Source counts {'1': 32314854, '2': 135595, '3': 135594}
PCRs (4)

- 0 · 2026-12-24 01:03:52.000
- 1 · 2026-12-24 01:12:20.000
- 2 · 2026-12-24 01:14:01.000
- 3 · 2026-12-24 01:15:24.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|32314854|508|508|508|63611.917323|
|2|135595|101|101|1800|75.330556|
|3|135594|83|83|1800|75.33|

Slower update (rows/s) 75.330000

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

- Audit and reference tables 1.72
- broker dimension 1.17
- FINWIRE dimensions 18.66
- Prospect, DimCustomer and DimAccount 57.17
- DimTrade and Fact Tables 353.20
- market history 442.14
- batch2 staging 2.92, SQL 39.60, validation 38.53, PCR 0.00, audit 1726.81. phase11_market.sql 26.85, phase11_trade.sql 4.13, phase11_prospect.sql 3.08
- batch3 staging 2.72, SQL 34.16, validation 45.75, PCR 0.01, audit 1611.48. phase11_market.sql 23.61, phase11_prospect.sql 3.23, phase11_trade.sql 2.81
- Concurrent visibility work 108.61

## Environment

- cpu = arm
- logical_cpus = 8
- ram_bytes = 17179869184
- os = macOS-27.2.1-arm64-arm-64bit-Mach-O
- python = 3.14.8
- docker_version = Docker version 29.8.1, build 4a63305
- docker_server_cpu_ram = 29.8.1 8 12526637056
- mariadb = 11.4.13-MariaDB-ubu2404
- source_kib = 2003220
- warehouse_kib = 13465276

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
