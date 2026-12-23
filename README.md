# TPC-DI with MariaDB · ULB INFO-H419

[Read the report](reportTPCDI/reportTPCDI.pdf) · [Run a fresh benchmark](report/REPRODUCE.md) · [Inspect the audit findings](report/diagnostics/final-campaign-cross-checks.md)

The project loads a brokerage warehouse and applies two daily updates.
The four reported runs include source counts, database timestamps, audit
output, timings and resource measurements.

## Verify the submitted results

From the project root, use Python 3.12. No package installation, Docker or
generator is needed for this step.

```bash
python3 -B scripts/check_coursework.py --final
```

Expect `Reproduced 4 measurements.` The checker recalculates the saved
scores and classifications. In an extracted ZIP it also verifies the
file checksums.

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

## Optional checks

```bash
python3 -B -m unittest discover -s tests -v
python3 -B measure_di.py --export results/comparison.csv
```

Database integration tests are skipped unless enabled. Export includes all
local attempts, so use a fresh extraction for the four reported rows.
Choose a new CSV path if the file already exists.

## Create the submission ZIP

```bash
python3 -B scripts/build_coursework.py
```

This creates **`coursework.zip`** in the current directory and verifies a
temporary extraction. Wait for the final `Created` message. The ZIP contains
the report PDF and LaTeX sources, code, tests, instructions and four runs.
The licensed toolkit, generated data, local logs and other experiments stay
outside the archive. To keep an existing ZIP, supply a new name, for example
`python3 -B scripts/build_coursework.py coursework-v2.zip`.

The builder uses the existing [PDF](reportTPCDI/reportTPCDI.pdf).
[Rebuild it](report/REPRODUCE.md#rebuild-the-report) only after editing the LaTeX.
