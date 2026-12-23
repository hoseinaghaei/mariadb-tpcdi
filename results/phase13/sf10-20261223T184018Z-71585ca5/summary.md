# SF=10 · sf10-20261223T184018Z-71585ca5

Trial dobclock-10 · 2026-12-23T18:40:18.149768+00:00 · Git 0378894589fb7de231826e1a34bae98d627e774f

Execution **completed** · Audits **mismatch** · Measurement **invalid**

Provisional TPC_DI_RPS unavailable
 · Diagnostic only 1081

Total measured seconds (PCR 0 to 3) 1073.0

## Counts and checkpoints

Source counts {'1': 15980433, '2': 67451, '3': 67381}
PCRs (4)

- 0 · 2026-12-23 18:40:39.000
- 1 · 2026-12-23 18:49:10.000
- 2 · 2026-12-23 18:50:08.000
- 3 · 2026-12-23 18:58:32.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|15980433|511|511|511|31272.863014|
|2|67451|58|58|1800|37.472778|
|3|67381|504|504|1800|37.433889|

Slower update (rows/s) 37.433889

## Verification

Appendix A (original final audit) — failed. Client exit 0. 257 OK, 1 failed, 258 returned. Coverage complete against 258 expected pairs.

Validation by batch `{'0': 24, '1': 24, '2': 24, '3': 24}`

- Original Batch 2 — FAIL, 201 applicable, coverage complete. Failed checks DimCustomer demographic fields (NULL)
- Original Batch 3 (final) — FAIL, 258 applicable, coverage complete. Failed checks DimCustomer demographic fields (NULL)
- Independent warehouse checks — passed
- Visibility 1 — 2 executions, 44 messages
- Visibility 2 — 9 executions, 162 messages
- Recorded timing passed = True

## Execution breakdown (wall seconds)

- Audit and reference tables 1.80
- broker dimension 0.68
- FINWIRE dimensions 12.86
- Prospect, DimCustomer and DimAccount 117.44
- DimTrade and Fact Tables 196.53
- market history 159.53
- batch2 staging 2.00, SQL 23.88, validation 29.21, PCR 0.00, audit 445.73. phase11_market.sql 20.68, phase11_prospect.sql 1.75, phase11_watches.sql 0.47
- batch3 staging 1.97, SQL 24.82, validation 30.97, PCR 0.00, audit 442.51. phase11_market.sql 20.91, phase11_prospect.sql 1.63, phase11_watches.sql 1.25
- Concurrent visibility work 79.94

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
- warehouse_kib = 5989092

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
- Applicable audit checks failed
