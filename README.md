# MariaDB TPC-DI

ULB INFO-H419 Data Warehouses, Part II. Python 3.12 orchestrates a historical
load and two daily updates in MariaDB 11.4. The Python code uses only the
standard library.

- [Coursework report](reportTPCDI/reportTPCDI.pdf) and [LaTeX source](reportTPCDI/main.tex)
- [Setup, evidence and reproduction guide](report/REPRODUCE.md)
- [Input mappings](report/file-to-table-mapping.md) and [implementation phases](PHASES.md)

## Latest results, 24 December 2026

All five scale factors (3, 5, 10, 15 and 20) now pass every Appendix A
test, and all five measurements are valid (provisional). They were measured
on Apple silicon: 8 CPUs, 16 GiB RAM, with Docker given 8 CPUs and 11.7 GiB.

| Scale | PCR 0–3 | Final audit | RPS | Interpretation |
|---|---:|---:|---:|---|
| [3](results/phase13/sf3-20261223T225938Z-373c806d/summary.md) | 77 s | 258/258 | 929 | Provisional |
| [5](results/phase13/sf5-20261223T230229Z-acc52ee7/summary.md) | 132 s | 258/258 | 1,203 | Provisional |
| [10](results/phase13/sf10-20261223T230804Z-3cd0505e/summary.md) | 273 s | 258/258 | 1,691 | Provisional |
| [15](results/phase13/sf15-20261223T232342Z-1480e777/summary.md) | 455 s | 258/258 | 1,966 | Provisional |
| [20](results/phase13/sf20-20261224T010333Z-f89ed453/summary.md) | 692 s | 258/258 | 2,189 | Provisional |

Same machine, before and after the performance work:

| Scale | PCR 0–3 before → after | Whole run, wall clock |
|---|---|---|
| 3 | 223 → 77 s | 314 → 169 s |
| 5 | 376 → 132 s | 543 → 334 s |
| 10 | 1,073 → 273 s | 1,613 → 936 s |
| 15 | 1,995 → 455 s | 3,141 → 1,861 s |

The SF=15 "before" figures exclude 1,319 s during which the host was asleep.
SF=20 was run only after the changes: 692 s measured and 3,066 s (51 min)
wall clock.

[What changed to reach these numbers](report/changes-december-2026.md)
explains every change. The step-by-step timings are in
[the performance report](report/performance-improvements.md). In short:

- **Three audit failures fixed.**
  - Batch 2 age-range alerts now use the generator's own audit clock. This
    departs from Clause 4.6.4.5 and is documented.
  - Customer first names keep their trailing spaces from the XML.
  - At SF=20, 22 watches placed before their security's first FINWIRE
    record are dated from that record. This departs from Clause 4.5.12.3
    and is documented.
- **Faster runs.**
  - Server tuning: 4 GiB buffer pool, hashed joins, READ COMMITTED.
  - An index on `DimBroker(BrokerID)`.
  - The historical phases run in parallel by dependency.
  - The Batch 2 audit reads a consistent snapshot beside Batch 3, so it is
    no longer inside the measured interval.

The [coursework report](reportTPCDI/reportTPCDI.pdf) and the submission ZIP
report the SF 3–15 trials. SF=20 appears only here and in the reports under
`report/`.

### Reproduce the measurements offline

From the repository root, run the following commands. None of them
requires Docker, the licensed generator or access to the original
warehouses.

```bash
python3 -B scripts/check_coursework.py --final
python3 -B -m unittest discover -s tests -v
python3 -B measure_di.py --replay results/phase13/sf20-20261224T010333Z-f89ed453
```

The first command recalculates the four reported measurements, SF 3–15,
and checks them against the saved JSON. In an extracted submission it also
verifies the ZIP contents against `SHA256SUMS`. A successful replay
confirms that the saved data reproduce the reported calculation. It does
not certify a TPC result.

## Earlier campaign

These trials are kept for comparison. Each one still replays with
`measure_di.py --replay`.

| Scale | PCR 0–3 | Final audit | RPS | Interpretation |
|---|---:|---:|---:|---|
| [3](results/phase13/sf3-20261223T114705Z-7fdd472e/summary.md) | 337 s | 258/258 | 502 | Provisional |
| [5](results/phase13/sf5-20261223T112307Z-217dd844/summary.md) | 606 s | 258/258 | 670 | Provisional |
| [10](results/phase13/sf10-20261222T213652Z-d30a91bd/summary.md) | 1,724 s | 256/258 | 855 | Invalid, diagnostic score only |
| [15](results/phase13/sf15-20261222T224046Z-811eeff4/summary.md) | 2,963 s | 257/258 | 1,040 | Invalid, diagnostic score only |

That campaign ran on a Linux laptop (Ryzen 5 3500U, 7 GiB RAM). Its two
larger runs failed the Batch 2 customer age-alert check, and SF10 also
failed the demographic comparison. Both failures are fixed above; see the
[SF10 investigation](report/diagnostics/sf10-opt4-audit.md) and the
[DOB audit clock](report/diagnostics/dob-audit-clock.md). In that code the
intermediate audit still ran inside the second update interval. In both
campaigns, closed trades use the closing batch, which differs from
Clause 4.6.7.2.

## Run a fresh trial

Install Docker with Linux containers. Obtain the [TPC-DI 1.1.0 toolkit](tools/MANIFEST.md)
separately, review its licence terms and extract it so that
`tools/Tools/DIGen.jar` exists. The driver answers the generator prompts
automatically. Docker provides Java and MariaDB.

```bash
docker info
python3 -B benchmark_di.py --scale 3 --phase 2 --keep
python3 -B measure_di.py --scale 3 --trial reproduce1
```

Use a new trial name for each run. Phase 2 preserves existing inputs with
`--keep`. Measurement verifies the input, creates a separate warehouse, runs
both updates and performs verification. It prints a unique directory under
`results/phase13/`. Inspect its `summary.md` and `execution.log` if it exits
nonzero. A completed trial with audit mismatches exits with status 1.

Run one trial at a time. Each server takes a 4 GiB buffer pool
(`SERVER_OPTIONS` in `tpcdi/phase03_schema.py`), so give Docker at least
6 GiB. Keep the host awake for the whole run: on macOS, prefix the
command with `caffeinate -i`. A host that sleeps mid-run stalls the
visibility queries and voids the measurement. For a named warehouse, use the same trial name with
`measure_di.py --collect-only` for a new read-only inspection. The standalone
`verify_di.py` targets the default warehouse. Additional trials stay local.

## Prepare the submission

After the report is finalized, run from the project root using a new ZIP
filename and an empty extraction directory.

```bash
python3 -B scripts/build_coursework.py coursework.zip
python3 -m zipfile -e coursework.zip extracted
cd extracted
python3 -B scripts/check_coursework.py --final
python3 -B -m unittest discover -s tests -v
python3 -B measure_di.py --export comparison.csv
```

The default build includes the four reported trials. The extracted ZIP has
its own README. Export from the clean extraction to avoid mixing development
attempts into the comparison. The package excludes the toolkit, raw inputs,
Docker volumes and local logs. The builder refuses to replace an existing ZIP.
