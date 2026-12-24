# INFO-H419 · MariaDB TPC-DI

## Quick start

Run from the project root with Python 3.12+ (standard library only). For a
live run, start Docker with Linux containers and install the generator as
described below. Run one trial at a time.

```bash
docker info
python3 -B benchmark_di.py --scale 3 --phase 2 --keep
python3 -B measure_di.py --scale 3 --trial reproduce1
```

## Setup and execution

Download TPC-DI tools v1.1.0 from TPC using the link in
`tools/MANIFEST.md`.
Read the TPC and PDGF licence terms before generating data. The driver
answers the generator prompts automatically. Extract the toolkit so that
`tools/Tools/DIGen.jar` exists. Docker supplies Java 8 and MariaDB 11.4.
Allow disk space for the images, sources and a new warehouse per trial.
Use a Git checkout to record the revision automatically.

Phase 2 creates a staging volume for the scale (minimum 3). `--keep`
preserves existing input. Skip generation when the source is ready.
The manual command without `--phase` also loads the default warehouse.
Use `measure_di.py` for experiments.

Measurement verifies the existing dataset, creates an isolated warehouse,
loads history and applies both updates with visibility queries. It then
checks the warehouse and saves evidence. Reusing an occupied scale and
trial fails safely. Use a fresh name of 1–32 lowercase letters, digits or
hyphens beginning with a letter or digit. Keep Docker running. For example,
`--scale 10 --trial final1` uses `tpcdi-dw-sf10-final1`.

## Reading results

Open `results/phase13/<run-id>/summary.md`. Follow `execution.log` locally
for progress. The CSV includes all attempts and requires a new filename.

- Execution records whether the workload finished. A SQL failure stops it.
- Original Batch 2 and Batch 3 checks and detailed timings are in
  `phase11-report.json`. Batch 2 defers future checks. A mismatch allows
  execution to continue and remains visible even if Batch 3 passes.
  Measured runs save the original final output in `audit.tsv` and client
  status in `audit-client.json` and `metadata.json`. Check the origin in
  `audit-status.json` for older runs, early failures and collect-only runs,
  which can contain a subsequent verification instead.
- Phase 9 uses four concurrent MariaDB clients for disjoint groups of up
  to 32 symbols. Publication waits for every group and a row-count check.
- A provisional score requires complete passing evidence for new measured
  runs. An invalid run exits with code 1. When only applicable checks
  failed, use the separate diagnostic score for analysis only. Incomplete
  evidence, failed execution or invalid times can leave scores blank.
  No result establishes official TPC-DI compliance.
- `measurement.json` uses DIGen source counts and successive PCR timestamps.
  Total seconds span PCR 0 to 3. Scoring rounds each interval up to a tenth,
  uses at least 1,800 seconds per update and rejects updates over 3,600
  seconds. The Batch 2 audit reads a snapshot beside Batch 3, outside the
  PCR 2–3 interval. Wall times in the phase reports help explain costs.
  Visibility overlaps the updates.
- `metadata.json` describes the host, Docker, versions and sizes.
  Named runs also record samples in `resources.csv`.

For a fresh read-only check of a running trial, use
`python3 measure_di.py --scale 10 --trial final1 --collect-only`.
This creates a separate retrospective folder without original audit proof.
Use `python3 verify_di.py --scale 10 --phase 11` for the default warehouse.

## Offline verification

No Docker or generator is required. In a checkout, run
`python3 -B scripts/check_coursework.py --final` for the four reported trials.
In an extracted submission run
`python3 -B scripts/check_coursework.py` to check hashes and replay every
included measurement. Older trials retain their saved classification and
may lack original audit evidence. The checker accepts an invalid trial
when replay matches the saved result exactly.

```bash
unset TPCDI_INTEGRATION TPCDI_LOADED_SCALE TPCDI_PHASE11_STAGED_SCALE TPCDI_DIAGNOSTIC_CONTAINER
python3 -B -m unittest discover -s tests -v
python3 -B measure_di.py --export comparison.csv
python3 -B measure_di.py --replay results/phase13/sf3-20261223T225938Z-373c806d
```

Use any included directory name in place of the SF3 example.
An invalid measurement returns exit status 1 from single-run replay even
when its diagnostic score reproduces exactly.
Replay prints the recalculation and leaves saved files untouched.

## Build and check the submission

The submission report is `reportTPCDI/reportTPCDI.pdf`. From the repository
root, build it with XeLaTeX and latexmk. The ZIP builder selects the four
reported trials by default. Choose a new ZIP filename and an empty
extraction directory.

```bash
bash reportTPCDI/build.sh
cp reportTPCDI/build/main.pdf reportTPCDI/reportTPCDI.pdf
python3 -B scripts/build_coursework.py coursework.zip
python3 -m zipfile -e coursework.zip extracted
cd extracted
python3 -B scripts/check_coursework.py --final
python3 -B -m unittest discover -s tests -v
python3 -B measure_di.py --export comparison.csv
```

The archive excludes the toolkit, generated tables, databases and local
execution logs. It includes the selected measurements and generator reports.
