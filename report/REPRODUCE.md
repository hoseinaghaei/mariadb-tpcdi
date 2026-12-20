# INFO-H419 · Reproducing the MariaDB TPC-DI evaluation

Extract the ZIP into an empty directory. Run the following commands at its
root with Python 3.12. All Python dependencies are in the standard library.
The first command verifies the supplied files and recalculates every saved
measurement using the original generator reports and checkpoint timestamps.

```bash
python3 -B scripts/check_coursework.py
python3 -B -m unittest discover -s tests -v
python3 -B measure_di.py --export comparison.csv
```

Offline replay needs neither Docker nor a generator licence. Leave
`TPCDI_INTEGRATION` and `TPCDI_LOADED_SCALE` unset for the database-free
suite. The CSV command creates a new file and refuses to replace one.
To inspect one trial, pass its directory to `python3 measure_di.py --replay`.

## Live reproduction

Use a fresh Docker environment with Linux containers. The trials used
Docker 27.1.1 and MariaDB 11.4.14. Allow for image downloads, temporary
files, source data and one additional warehouse for each trial. The tested
host had eight logical CPUs and 6.71 GiB RAM. Execution times depend on the
host. Use the same resident workloads and power settings for comparisons.

1. Obtain the TPC-DI v1.1.0 tools directly from TPC under the applicable
   licence. The toolkit is excluded. See `tools/MANIFEST.md` for the expected
   download and checksums. Extract so `tools/Tools/DIGen.jar` exists. Read
   the bundled PDGF terms before proceeding. The project's generation
   driver answers the licence prompts automatically.
2. Start Docker and check `docker info`. With prerequisites in place, run
   this command for the smallest tested scale in a fresh environment.

```bash
python3 -B benchmark_di.py --scale 3 --phase 2 --keep && python3 -B measure_di.py --scale 3 --trial reproduction1
```

3. Use a fresh trial name for each repetition. If source data already
   exists, run only the second command. For another scale, use the same
   integer in both commands. The measurement runner checks source data,
   creates a separate warehouse, runs the three batches continuously and
   saves evidence under `results/phase13/`. Existing warehouses remain
   intact. Leave Docker running until verification finishes. Inspect
   `execution.log` in the new directory for progress.
4. For read-only collection from that running warehouse use
   `python3 -B measure_di.py --scale 3 --trial reproduction1 --collect-only`.
   This creates retrospective evidence and cannot recover original process
   statuses. Keep those observations separate from measured repetitions.

## Interpretation

Each measurement includes original DIGen bytes, raw database output,
independent expected audit checks, environment metadata and a summary.
The archive excludes raw execution logs containing local paths, generated
source tables, databases and licensed generator binaries. Named executions
also include resource samples. A checksum proves consistency with this
archive's manifest only.

The historical duration is PCR 1 minus PCR 0. Updates use successive PCRs,
a minimum scoring denominator of 1,800 seconds and an elapsed limit of
3,600 seconds. Update 2 includes the intermediate audit. A successful
process exit can yield a provisional score. The full saved Appendix A
output comes from subsequent verification. Review the classification,
coverage and limitations in each measurement before using it. These are
coursework observations with no claim of official TPC certification.

## Evidence in this development snapshot

The checker lists every included observation. The December 17–18 trials
predate the incremental P/E and historical watch corrections. Compare them
separately from Phase D. An invalid trial exits with status 1 when replayed
individually. The checker succeeds when the saved classification is
reproduced exactly. See `report/diagnostics/phase-d.md` for input provenance
and details of the additional source verification. When a separate existing
staging volume is needed, pass `--source-suffix phase-d` to select
`tpcdi-staging-sf3-phase-d` at SF 3.

The SF=7 collector was interrupted after launch. Its initial folder
`sf7-20261217T221801Z-9c1f0165` is retained locally with a partial
resource trace and the original Phase 11 failure log. The archive uses
the subsequent read-only collection `sf7-20261218T070245Z-4060a798` for
that same trial. The retrospective metadata refers to collection time.
See `report/sf7-age-check.txt` for the diagnostic SQL and aggregate result.
## Building the draft

This report covers the trials through Phase D. The draft includes their
aggregate diagnostics. Reproducing those trials requires the corresponding
ETL corrections and diagnostic scripts listed in the traceability notes.
Those changes and the raw trial folders are separate from this report commit.

The current draft is `report/tpcdi-report.pdf`. Rebuild it with
`bash report/build.sh` using latexmk, XeLaTeX, Latin Modern fonts and TikZ.
The output is `report/build/main.pdf`.
