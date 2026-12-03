# Phase 10 historical load and audit

Phase 10 creates a clean warehouse, records the empty validation and PCR 0, loads phases 4–9 in order, and atomically publishes validation and PCR 1. Phase 4 is timed because initialization cannot read source data (TPC-DI 7.2.3.4). The elapsed historical interval is PCR 1 minus PCR 0 (7.5.1–2). The full faithful audit and inner-join variant are compared; historical failures fail the run, while results requiring later batches remain visible.

Run `python benchmark_di.py --scale 5 --phase 10 --force` to replace the warehouse and perform a fresh load. The source volume is preserved. `--keep` leaves an existing warehouse untouched and performs no measured run. Results, including both complete audit outputs and checkpoint timestamps, are written to ignored `results/phase10-sf*.json` files. Verify a completed run with `python verify_di.py --scale 5 --phase 10`.

SF=3 completed with historical checks passing and 225 seconds between PCR timestamps. Eleven tests covered failure handling, audit gating, duplicate checkpoints, and validation rollback in an isolated database. SF=5 completed with historical checks passing and 510 seconds between PCR timestamps. Both scales passed all 135 historical audit rows and both audit variants agreed. The full audit reported 160/190 OK at SF=3 and 161/190 at SF=5; the remaining failures require later batches. Full three-batch benchmark validity remains dependent on Phase 11.

The initial SF=5 attempt exposed a MariaDB image startup race: its temporary socket server accepted connections before the final server started. Readiness now uses TCP, which is available only on the final server.

The audit gate also requires the dynamically generated batch row-count and
joined-row-count results for every saved validation source. A negative test
removes one such result and confirms the gate fails. After this change,
read-only verification passed 15 checks at both SF=3 and SF=5; the isolated
Phase 10 test suite passed all 12 tests. The full audit remains visible and
requires Phase 11 before the entire benchmark can pass.

