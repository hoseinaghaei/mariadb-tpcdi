# SF=3 · sf3-20261223T114705Z-7fdd472e

Trial final-opt-sf3-20261223-114705 · 2026-12-23T11:47:05.883674+00:00 · Git 5c86d8e799ebcf868d1462b881710e9c6a03eecb

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 502
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 337.0

## Counts and checkpoints

Source counts {'1': 4539962, '2': 19900, '3': 19855}
PCRs (4)

- 0 · 2026-12-23 11:47:29.000
- 1 · 2026-12-23 11:50:47.000
- 2 · 2026-12-23 11:51:14.000
- 3 · 2026-12-23 11:53:06.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|4539962|198|198|198|22929.10101|
|2|19900|27|27|1800|11.055556|
|3|19855|112|112|1800|11.030556|

Slower update (rows/s) 11.030556

## Verification

Appendix A (original final audit) — verified. Client exit 0. 258 OK, 0 failed, 258 returned. Coverage complete against 258 expected pairs.

Validation by batch `{'0': 24, '1': 24, '2': 24, '3': 24}`

- Original Batch 2 — PASS, 201 applicable, coverage complete. Failed checks none recorded
- Original Batch 3 (final) — PASS, 258 applicable, coverage complete. Failed checks none recorded
- Independent warehouse checks — passed
- Visibility 1 — 2 executions, 44 messages
- Visibility 2 — 3 executions, 54 messages
- Recorded timing passed = True

## Execution breakdown (wall seconds)

- Audit and reference tables 3.52
- broker dimension 1.25
- FINWIRE dimensions 5.68
- Prospect, DimCustomer and DimAccount 22.15
- DimTrade and Fact Tables 91.18
- market history 61.13
- batch2 staging 2.87, SQL 10.24, validation 13.45, PCR 0.00, audit 88.91. phase11_market.sql 8.85, phase11_prospect.sql 0.81, phase11_watches.sql 0.20
- batch3 staging 2.63, SQL 8.63, validation 11.71, PCR 0.00, audit 87.51. phase11_market.sql 7.54, phase11_prospect.sql 0.66, phase11_watches.sql 0.15
- Concurrent visibility work 24.09

## Environment

- cpu = AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx
- logical_cpus = 8
- ram_bytes = 7201341440
- os = Linux-6.8.0-155-generic-x86_64-with-glibc2.39
- python = 3.12.3
- docker_version = Docker version 27.1.1, build 6312585
- docker_server_cpu_ram = 27.1.1 8 7201341440
- mariadb = 11.4.14-MariaDB-ubu2404
- source_kib = 274956
- warehouse_kib = 2004092

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
