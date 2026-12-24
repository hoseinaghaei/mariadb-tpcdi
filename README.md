# TPC-DI with MariaDB · ULB INFO-H419

[Read the report](report/report.pdf) · [Run a fresh benchmark](docs/REPRODUCE.md)

The project loads a brokerage warehouse and applies two daily updates.
The five reported runs include source counts, database timestamps, audit
output, timings and resource measurements.

## Verify the submitted results

From the project root, use Python 3.12 or later. No package installation, Docker or
generator is needed for this step.

```bash
python3 -B scripts/check_coursework.py --final
```

Expect `Reproduced 5 measurements.` The checker recalculates the saved
scores and classifications. In an extracted ZIP it also verifies the
file checksums.

| Scale | PCR 0–3 | Final audit | RPS | Interpretation |
|---|---:|---:|---:|---|
| [3](results/phase13/sf3-20261223T225938Z-373c806d/summary.md) | 77 s | 258/258 | 929 | Provisional |
| [5](results/phase13/sf5-20261223T230229Z-acc52ee7/summary.md) | 132 s | 258/258 | 1,203 | Provisional |
| [10](results/phase13/sf10-20261223T230804Z-3cd0505e/summary.md) | 273 s | 258/258 | 1,691 | Provisional |
| [15](results/phase13/sf15-20261223T232342Z-1480e777/summary.md) | 455 s | 258/258 | 1,966 | Provisional |
| [20](results/phase13/sf20-20261224T010333Z-f89ed453/summary.md) | 692 s | 258/258 | 2,189 | Provisional |

All five MacBook trials passed the intermediate audit (201 applicable
checks), the final audit and independent warehouse verification.
The report explains the customer, trade and watch rules behind those
results. The Batch 2 snapshot audit runs alongside Batch 3. A legacy
limitation line in the original evidence describes the earlier schedule.

[Selected runs](results/selected-runs.json) drive the tables and ZIP.
The four earlier MacBook trials in [results/baseline](results/baseline)
provide timing comparisons only. SF10 had a mismatch and the SF15 host
slept during the run.

## Optional checks

```bash
python3 -B -m unittest discover -s tests -v
python3 -B measure_di.py --export results/comparison.csv
```

Database integration tests are skipped unless enabled. Export includes all
local attempts, so use a fresh extraction for the five reported rows.
Choose a new CSV path if the file already exists.

## Create the submission ZIP

```bash
python3 -B scripts/build_coursework.py
```

This creates **`coursework.zip`** in the current directory and verifies a
temporary extraction. Wait for the final `Created` message. The ZIP contains
the report PDF and LaTeX sources, code, tests, instructions, five final runs and four timing baselines.
The licensed toolkit, generated data, local logs and other experiments stay
outside the archive. To keep an existing ZIP, supply a new name, for example
`python3 -B scripts/build_coursework.py coursework-v2.zip`.

The builder uses the existing [PDF](report/report.pdf).
[Rebuild it](docs/REPRODUCE.md#rebuild-the-report) only after editing the LaTeX.
