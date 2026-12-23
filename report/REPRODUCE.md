# Run the three-batch benchmark

To check the four saved runs without a database, follow the
[offline instructions](../README.md). The steps below create a new warehouse.

## Prepare the machine

Use Python 3.12 and Docker with Linux containers. Install the
[licensed DIGen 1.1.0 toolkit](../tools/MANIFEST.md) so that
`tools/Tools/DIGen.jar` exists. Docker supplies Java 8 and MariaDB 11.4.
The first run needs access to the Docker image registry.

Allow space for images, generated input and a separate warehouse per trial.
The reported SF3 run used 0.26 GiB for input and 1.91 GiB for the warehouse.
SF15 used 1.43 and 8.21 GiB respectively. Leave extra space for temporary
files. Run one trial at a time.

## Run SF3

From the directory containing `measure_di.py`, run each command in order.

```bash
docker info
python3 -B benchmark_di.py --scale 3 --phase 2 --keep
python3 -B measure_di.py --scale 3 --trial reproduce1
```

The first Python command generates the input or preserves an existing SF3
dataset. The second verifies it, loads history, applies both updates and
checks the warehouse. It prints a run directory under `results/phase13/`.
For another scale, change **both** scale arguments to 5, 10 or 15.
Use a fresh trial name each time, for example `reproduce2`. Names must
start with a lowercase letter or digit and contain 1–32 lowercase letters,
digits or hyphens. An existing warehouse is protected from replacement.

## Inspect the outcome

Open `summary.md` in the printed directory. For a failed run, inspect the
local `execution.log` and `metadata.json`. A completed run can exit with
status 1 if audit checks fail. The [reported mismatches](diagnostics/final-campaign-cross-checks.md)
at SF10 and SF15 leave their scores diagnostic only.

- `phase11-report.json` contains both audits and timings.
- `audit.tsv` and `audit-client.json` contain the final audit and client status.
- `measurement.json` uses source counts and four database timestamps.
  The intermediate audit is included in the second update interval.

To inspect the running example warehouse again without loading data, use
`python3 -B measure_di.py --scale 3 --trial reproduce1 --collect-only`.
This writes a separate retrospective capture. The default `verify_di.py`
warehouse checks target the unnamed warehouse.

When finished, release memory while retaining the named warehouse and input.

```bash
docker stop tpcdi-mariadb-sf3-reproduce1
```

Use the matching scale and trial in the container name. To resume inspection,
run `docker start tpcdi-mariadb-sf3-reproduce1`.

## Rebuild the report

The [PDF](../reportTPCDI/reportTPCDI.pdf) is included. Only authors editing
the LaTeX need XeLaTeX, BibTeX and latexmk. From the project root, run

```bash
bash reportTPCDI/build.sh
cp reportTPCDI/build/main.pdf reportTPCDI/reportTPCDI.pdf
```

Then [build a new submission ZIP](../README.md#create-the-submission-zip).
