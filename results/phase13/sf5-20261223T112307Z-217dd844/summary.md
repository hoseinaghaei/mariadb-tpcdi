# SF=5 · sf5-20261223T112307Z-217dd844

Trial final-opt-sf5 · 2026-12-23T11:23:07.241485+00:00 · Git 5c86d8e799ebcf868d1462b881710e9c6a03eecb

Execution **completed** · Audits **pass** · Measurement **provisional**

Provisional TPC_DI_RPS 670
 · Diagnostic only unavailable

Total measured seconds (PCR 0 to 3) 606.0

## Counts and checkpoints

Source counts {'1': 7804509, '2': 33380, '3': 33455}
PCRs (4)

- 0 · 2026-12-23 11:23:30.000
- 1 · 2026-12-23 11:28:52.000
- 2 · 2026-12-23 11:29:35.000
- 3 · 2026-12-23 11:33:36.000

|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|
|---|---|---|---|---|---|
|1|7804509|322|322|322|24237.60559|
|2|33380|43|43|1800|18.544444|
|3|33455|241|241|1800|18.586111|

Slower update (rows/s) 18.544444

## Verification

Appendix A (original final audit) — verified. Client exit 0. 258 OK, 0 failed, 258 returned. Coverage complete against 258 expected pairs.

Validation by batch `{'0': 24, '1': 24, '2': 24, '3': 24}`

- Original Batch 2 — PASS, 201 applicable, coverage complete. Failed checks none recorded
- Original Batch 3 (final) — PASS, 258 applicable, coverage complete. Failed checks none recorded
- Independent warehouse checks — passed
- Visibility 1 — 2 executions, 44 messages
- Visibility 2 — 5 executions, 90 messages
- Recorded timing passed = True

## Execution breakdown (wall seconds)

- Audit and reference tables 3.41
- broker dimension 1.38
- FINWIRE dimensions 7.79
- Prospect, DimCustomer and DimAccount 45.85
- DimTrade and Fact Tables 142.31
- market history 100.67
- batch2 staging 2.82, SQL 19.08, validation 20.95, PCR 0.00, audit 200.26. phase11_market.sql 17.06, phase11_prospect.sql 1.15, phase11_watches.sql 0.31
- batch3 staging 2.89, SQL 16.41, validation 20.96, PCR 0.00, audit 203.75. phase11_market.sql 14.47, phase11_prospect.sql 1.12, phase11_watches.sql 0.24
- Concurrent visibility work 42.24

## Environment

- cpu = AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx
- logical_cpus = 8
- ram_bytes = 7201341440
- os = Linux-6.8.0-155-generic-x86_64-with-glibc2.39
- python = 3.12.3
- docker_version = Docker version 27.1.1, build 6312585
- docker_server_cpu_ram = 27.1.1 8 7201341440
- mariadb = 11.4.14-MariaDB-ubu2404
- source_kib = 476464
- warehouse_kib = 3151192

## Limitations and errors

- Audit data loaded early. Intermediate audit included in PCR 2–3.
- CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.
- DimTrade uses closing batch. Historical watch date boundaries remain inclusive.
