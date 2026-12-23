# SF=10 · sf10-20261222T213652Z-d30a91bd

Trial opt4-20261222-213652 · 2026-12-22T21:36:52.487699+00:00 · Git 1314f6a00e663b84968c02d7d62e3b51c44b75ef

Execution **completed** · Audits **mismatch** · Measurement **invalid**

Provisional TPC_DI_RPS unavailable
 · Diagnostic only 855

Total measured seconds (PCR 0 to 3) 1724.0

## Counts and checkpoints

Source counts {'1': 15980433, '2': 67451, '3': 67381}
PCRs (4)

- 0 · 2026-12-22 21:37:18.000
- 1 · 2026-12-22 21:50:56.000
- 2 · 2026-12-22 21:53:15.000
- 3 · 2026-12-22 22:06:02.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|15980433|818|818|818|19535.981663|
|2|67451|139|139|1800|37.472778|
|3|67381|767|767|1800|37.433889|

Slower update (rows/s) 37.433889

## Verification

Appendix A (original final audit) — failed. Client exit 0. 256 OK, 2 failed, 258 returned. Coverage complete against 258 expected pairs.

Validation by batch `{'0': 24, '1': 24, '2': 24, '3': 24}`

- Original Batch 2 — FAIL, 201 applicable, coverage complete. Failed checks DimCustomer age range alerts (2), DimCustomer demographic fields (NULL)
- Original Batch 3 (final) — FAIL, 258 applicable, coverage complete. Failed checks DimCustomer age range alerts (2), DimCustomer demographic fields (NULL)
- Independent warehouse checks — passed
- Visibility 1 — 2 executions, 44 messages
- Visibility 2 — 13 executions, 234 messages
- Recorded timing passed = True

## Execution breakdown (wall seconds)

- Audit and reference tables 3.48
- broker dimension 1.51
- FINWIRE dimensions 14.87
- Prospect, DimCustomer and DimAccount 148.86
- DimTrade and Fact Tables 321.68
- market history 270.70
- batch2 staging 4.65, SQL 61.19, validation 60.37, PCR 0.00, audit 667.75. phase11_market.sql 55.62, phase11_prospect.sql 2.94, phase11_watches.sql 0.81
- batch3 staging 3.43, SQL 40.89, validation 55.00, PCR 0.00, audit 661.05. phase11_market.sql 36.52, phase11_prospect.sql 2.32, phase11_account.sql 0.61
- Concurrent visibility work 185.56

## Environment

- cpu = AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx
- logical_cpus = 8
- ram_bytes = 7201341440
- os = Linux-6.8.0-155-generic-x86_64-with-glibc2.39
- python = 3.12.3
- docker_version = Docker version 27.1.1, build 6312585
- docker_server_cpu_ram = 27.1.1 8 7201341440
- mariadb = 11.4.14-MariaDB-ubu2404
- source_kib = 984696
- warehouse_kib = 6011800

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
- Applicable audit checks failed
