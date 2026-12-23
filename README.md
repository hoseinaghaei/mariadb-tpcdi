# MariaDB TPC-DI

ULB INFO-H419 Data Warehouses, Part II. Python 3.12 orchestrates a historical
load and two daily updates in MariaDB 11.4. The Python code uses only the
standard library.

- [Coursework report](reportTPCDI/reportTPCDI.pdf) and [LaTeX source](reportTPCDI/main.tex)
- [Setup, evidence and reproduction guide](report/REPRODUCE.md)
- [Input mappings](report/file-to-table-mapping.md) and [implementation phases](PHASES.md)

## Reproduce the reported measurements offline

From the repository root, run the following commands. Neither requires
Docker, the licensed generator or access to the original warehouses.

```bash
python3 -B scripts/check_coursework.py --final
python3 -B -m unittest discover -s tests -v
```

The first command recalculates the four archived measurements and checks
them against the saved JSON. In an extracted submission it also verifies
the ZIP contents against `SHA256SUMS`. A successful replay confirms that the
saved data reproduce the reported calculation. It does not certify a TPC result.

| Scale | PCR 0–3 | Final audit | RPS | Interpretation |
|---|---:|---:|---:|---|
| [3](results/phase13/sf3-20261223T114705Z-7fdd472e/summary.md) | 337 s | 258/258 | 502 | Provisional |
| [5](results/phase13/sf5-20261223T112307Z-217dd844/summary.md) | 606 s | 258/258 | 670 | Provisional |
| [10](results/phase13/sf10-20261222T213652Z-d30a91bd/summary.md) | 1,724 s | 256/258 | 855 | Invalid, diagnostic score only |
| [15](results/phase13/sf15-20261222T224046Z-811eeff4/summary.md) | 2,963 s | 257/258 | 1,040 | Invalid, diagnostic score only |

All four workloads completed. The two larger runs failed the Batch 2
customer age-alert check. SF10 also failed the demographic comparison.
See the [SF10 investigation](report/diagnostics/sf10-opt4-audit.md).
The intermediate audit remains in the second update interval.
Closed trades use the closing batch, which differs from clause 4.6.7.2.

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

Run one trial at a time. For a named warehouse, use the same trial name with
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
