# mariadb-tpcdi

TPC-DI (Data Integration) implemented as Python + SQL against MariaDB, in Docker.

Part II of the ULB INFO-H419 Data Warehouses project. Part I — TPC-DS on the same
engine — lives in a separate repository; this one is self-contained.

Due **24 December 2026**.

## Where things are

| Path | What |
|---|---|
| `PHASES.md` | **Start here if you are joining.** What each phase is, what finishes it, and the conventions |
| `report/00-what-we-have-to-do.md` | What TPC-DI requires, read out of the specification with clause references |
| `report/file-to-table-mapping.md` | Which source file becomes which table: field layouts, byte offsets, filters, and why each phase reads its data in one pass or in pieces |
| `report/01-steps-and-validation.md` | The ordered plan, and the oracle that validates each step |
| `spec/tpc-di_v1.1.0.pdf` | TPC-DI Standard Specification v1.1.0 (November 2014) |
| `tools/` | `TPC-DI_Tools_v1.1.0.zip` and its contents — not committed, see `tools/MANIFEST.md` |
| `benchmark_di.py` | The driver: one command, any OS |
| `verify_di.py` | Runs the checks |
| `tpcdi/phaseNN_*.py` | One module per phase, holding both its loading and its checks |
| `tpcdi/common.py` | Docker, MariaDB and prompting plumbing shared by every phase |
| `sql/di/` | Schema DDL, load SQL, and TPC's appendix queries adapted to MariaDB |
| `scripts/adapt-appendix.py` | Generates `sql/di/adapted/` from the pristine appendix files |
| `docker/` | MariaDB image, and the Java 8 layer DIGen needs |

## Running it

For measured trials, offline replay and packaging, follow
[report/REPRODUCE.md](report/REPRODUCE.md). The commands below use the default warehouse.

Python 3.12+ and a running Docker engine are required. MariaDB, DIGen and
Java 8 live in containers; no Python packages need to be installed.

```
python benchmark_di.py --scale 5          generate, create, load
python verify_di.py    --scale 5          check every phase
```

Both are standard-library Python and work on Windows, macOS and Linux. Add
`--phase N` to run or verify one phase, `--force` to replace existing data
without being asked, `--keep` never to replace anything.

Each phase lives in its own module under `tpcdi/`, holding both how it loads
and how it is checked, so everything about a phase is in one place. A new phase
is a new `tpcdi/phaseNN_name.py` exporting `NUMBER`, `TITLE`, `DESCRIPTION`,
`run()` and `verify()`, listed in `tpcdi/__init__.py`.

The TPC tools are not redistributed: download `TPC-DI_Tools_v1.1.0.zip` from
tpc.org and unpack it into `tools/` so that `tools/Tools/DIGen.jar` exists.
`tools/MANIFEST.md` records the SHA-256.

## Status

| Phase | What | State |
|---|---|---|
| 1 | Obtain and inventory the TPC tools | done |
| 2 | Generate the source data | done |
| 3 | Create the warehouse schema | done |
| 4 | Load the Audit and reference tables | done |
| 5 | DimBroker from HR.csv | done |
| 6 | FINWIRE: DimCompany, DimSecurity, Financial | done |
| 7 | Prospect, DimCustomer, DimAccount | done |
| 8 | DimTrade and the other fact tables | integrated with Phase 9 |
| 9 | FactMarketHistory | done |
| 10 | Historical load orchestration and audit | implemented; see report |
| 11 | Incremental updates and full audit | implemented; see report |
| 12–14 | Scale factors, measurements and final package | runner and packaging ready for experiments |

Phases 8 and 9 are registered together. Phase 8 includes the required trade
alerts, historical audit checks and an independent daily cash-balance check.
See `report/phases/phase-08-facts.md` for integration results and
`report/phases/phase-09-market-history.md` for Phase 9's independent market
oracle and measurements.

Integrated verification passed 208 checks with zero failures at both SF=3
and SF=5. The additional cash-delta check and its rollback corruption test
passed separately at both scales; the final verifier contains 209 checks.
All 10 Phase 9 regression tests passed. Fresh three-batch runs at SF=3 and
SF=5 now return 258/258 OK in the unmodified TPC audit. Phase 11's independent
verifier passes nine checks at each scale, including visibility timing and
every incremental market window.

Generate source volumes locally before measuring.
No additional host database or Java installation is needed. Read
[`report/phases/phase-10-readiness.md`](report/phases/phase-10-readiness.md)
before implementing Phase 10: it covers measured-run initialization, PCR
records, audit variants and verification after a persisted checkpoint.
Phase 10 is implemented; see `report/phases/phase-10-audit.md`. Phase 11 and
its validation are described in `report/phases/phase-11-incremental.md`.
The team chose the audit's closing-batch interpretation for closed trades;
this intentionally differs from specification clause 4.6.7.2, so an audit
pass alone must not be presented as proof of full specification compliance.

## The one thing to know before reading anything else

TPC-DI ships an audit query that is a pass/fail oracle. "It loaded" is not the
success condition — the run is invalid unless every audit test reports OK
(Clause 7.2.6.7). Correctness comes first here; performance is what we measure
once the audit is green. `report/01-steps-and-validation.md` is organised around
that.
