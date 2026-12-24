# SF=15 · sf15-20261223T190711Z-a60296f9

Trial dobclock-15 · 2026-12-23T19:07:11.819283+00:00 · Git 0378894589fb7de231826e1a34bae98d627e774f

Execution **completed** · Audits **pass** · Measurement **invalid**

Provisional TPC_DI_RPS unavailable
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 3314.0

## Counts and checkpoints

Source counts {'1': 24158202, '2': 101709, '3': 101707}
PCRs (4)

- 0 · 2026-12-23 19:07:29.000
- 1 · 2026-12-23 19:21:36.000
- 2 · 2026-12-23 19:23:21.000
- 3 · 2026-12-23 20:02:43.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|24158202|847|847|847|28522.080283|
|2|101709|105|105|1800|56.505|
|3|101707|2362|2362|2362|43.059695|

Slower update (rows/s) 43.059695

## Verification

Appendix A (original final audit) — verified. Client exit 0. 258 OK, 0 failed, 258 returned. Coverage complete against 258 expected pairs.

Validation by batch `{'0': 24, '1': 24, '2': 24, '3': 24}`

- Original Batch 2 — PASS, 201 applicable, coverage complete. Failed checks none recorded
- Original Batch 3 (final) — PASS, 258 applicable, coverage complete. Failed checks none recorded
- Independent warehouse checks — failed
- Visibility 1 — 2 executions, 44 messages
- Visibility 2 — 18 executions, 324 messages
- Recorded timing passed = False

## Execution breakdown (wall seconds)

- Audit and reference tables 1.56
- broker dimension 0.78
- FINWIRE dimensions 11.50
- Prospect, DimCustomer and DimAccount 224.97
- DimTrade and Fact Tables 313.60
- market history 258.61
- batch2 staging 2.49, SQL 39.69, validation 56.37, PCR 0.00, audit 964.94. phase11_market.sql 34.48, phase11_prospect.sql 2.49, phase11_account.sql 0.82
- batch3 staging 2.77, SQL 40.61, validation 61.29, PCR 0.00, audit 952.55. phase11_market.sql 33.13, phase11_prospect.sql 3.02, phase11_watches.sql 2.32
- Concurrent visibility work 186.63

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
- warehouse_kib = 8618136

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
- Visibility timing or message groups incomplete
- Phase 2 or 11 verification unsuccessful
