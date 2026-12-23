# SF=15 · sf15-20261222T224046Z-811eeff4

Trial opt4-20261222-224046 · 2026-12-22T22:40:46.450396+00:00 · Git 5c86d8e799ebcf868d1462b881710e9c6a03eecb

Execution **completed** · Audits **mismatch** · Measurement **invalid**

Provisional TPC_DI_RPS unavailable
 · Diagnostic only 1040

Total measured seconds (PCR 0 to 3) 2963.0

## Counts and checkpoints

Source counts {'1': 24158202, '2': 101709, '3': 101707}
PCRs (4)

- 0 · 2026-12-22 22:41:14.000
- 1 · 2026-12-22 23:02:16.000
- 2 · 2026-12-22 23:05:13.000
- 3 · 2026-12-22 23:30:37.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|24158202|1262|1262|1262|19142.790808|
|2|101709|177|177|1800|56.505|
|3|101707|1524|1524|1800|56.503889|

Slower update (rows/s) 56.503889

## Verification

Appendix A (original final audit) — failed. Client exit 0. 257 OK, 1 failed, 258 returned. Coverage complete against 258 expected pairs.

Validation by batch `{'0': 24, '1': 24, '2': 24, '3': 24}`

- Original Batch 2 — FAIL, 201 applicable, coverage complete. Failed checks DimCustomer age range alerts (2)
- Original Batch 3 (final) — FAIL, 258 applicable, coverage complete. Failed checks DimCustomer age range alerts (2)
- Independent warehouse checks — passed
- Visibility 1 — 2 executions, 44 messages
- Visibility 2 — 24 executions, 432 messages
- Recorded timing passed = True

## Execution breakdown (wall seconds)

- Audit and reference tables 3.55
- broker dimension 1.69
- FINWIRE dimensions 20.96
- Prospect, DimCustomer and DimAccount 310.17
- DimTrade and Fact Tables 501.13
- market history 353.13
- batch2 staging 4.68, SQL 75.50, validation 84.75, PCR 0.00, audit 1366.96. phase11_market.sql 68.22, phase11_prospect.sql 3.38, phase11_account.sql 1.33
- batch3 staging 3.83, SQL 66.85, validation 85.87, PCR 0.00, audit 1374.40. phase11_market.sql 59.42, phase11_prospect.sql 3.30, phase11_watches.sql 1.43
- Concurrent visibility work 338.76

## Environment

- cpu = AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx
- logical_cpus = 8
- ram_bytes = 7201341440
- os = Linux-6.8.0-155-generic-x86_64-with-glibc2.39
- python = 3.12.3
- docker_version = Docker version 27.1.1, build 6312585
- docker_server_cpu_ram = 27.1.1 8 7201341440
- mariadb = 11.4.14-MariaDB-ubu2404
- source_kib = 1495940
- warehouse_kib = 8606172

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
- Applicable audit checks failed
