# SF=5 · sf5-20261223T183115Z-3a2ecbe0

Trial dobclock-5 · 2026-12-23T18:31:15.385988+00:00 · Git 0378894589fb7de231826e1a34bae98d627e774f

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 838
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 376.0

## Counts and checkpoints

Source counts {'1': 7804509, '2': 33380, '3': 33455}
PCRs (4)

- 0 · 2026-12-23 18:31:28.000
- 1 · 2026-12-23 18:34:54.000
- 2 · 2026-12-23 18:35:15.000
- 3 · 2026-12-23 18:37:44.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|7804509|206|206|206|37885.966019|
|2|33380|21|21|1800|18.544444|
|3|33455|149|149|1800|18.586111|

Slower update (rows/s) 18.544444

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

- Audit and reference tables 1.59
- broker dimension 0.55
- FINWIRE dimensions 3.85
- Prospect, DimCustomer and DimAccount 36.42
- DimTrade and Fact Tables 88.63
- market history 63.65
- batch2 staging 1.53, SQL 9.16, validation 9.71, PCR 0.00, audit 129.31. phase11_market.sql 7.52, phase11_prospect.sql 0.86, phase11_watches.sql 0.36
- batch3 staging 1.54, SQL 7.94, validation 9.88, PCR 0.00, audit 128.22. phase11_market.sql 6.62, phase11_prospect.sql 0.75, phase11_watches.sql 0.17
- Concurrent visibility work 18.25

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
- warehouse_kib = 3187956

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
