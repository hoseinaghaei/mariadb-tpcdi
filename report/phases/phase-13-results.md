# Phase 13 measurement

The calculator turns saved run evidence into the TPC-DI v1.1.0 performance
metric. The tests use synthetic evidence. The experiment results will come
from the integrated three-batch runner.

| Input | Source | Python argument |
|---|---|---|
| Three source counts | Original DIGen report, `TotalRecords for Batch1` through `Batch3` (§6.3) | Report text, including `End Time` |
| Four completion timestamps | Appendix B PCR rows in `DImessages` (§7.5.1) | Pairs of BatchID and database datetime |
| Audit status and results | Final Appendix A client exit code and full output after Batch 3 (§7.2.6) | Exit code and triples of Test, Batch, and Result, with SQL NULL mapped to `None` |
| Audit coverage | Expected Test/Batch pairs for the final appendix revision and run configuration | An independently established list of pairs |

`measure_run` checks the audit and calculates the result. The caller supplies
all evidence from the same run and verifies audit coverage independently of
the rows being scored. `calculate_performance` exposes the arithmetic for
testing. Both calls return per-batch source row counts, raw elapsed seconds,
elapsed seconds rounded up to tenths (§7.1.1), and the rates used by §§7.5–7.6.
The score uses exact rational arithmetic through the final integer truncation.

When the DIGen report includes `TotalRecords all Batches:`, its value must
equal the sum of Batches 1–3. Reports with an `End Time` and all three
per-batch counts can omit the aggregate. Source-count and PCR batch IDs must
be integers.

## Reproduce the synthetic example

```bash
python3 -B -m unittest discover -s tests -p test_phase13_measure.py -v
```

The historical batch processes 1,000,000 rows in 100 seconds. The updates
process 18,000 and 36,000 rows in 10 and 20 seconds. The rates used for the
score are 10,000, 10, and 20 rows per second, respectively. The expected
integer score is 316.

```bash
python3 -B - <<'PY'
from datetime import datetime, timedelta
from tpcdi.phase13_measure import measure_run

report = """End Time: 2026-12-06T00:01:00+0000
TotalRecords for Batch1: 1000000
TotalRecords for Batch2: 18000
TotalRecords for Batch3: 36000
TotalRecords all Batches: 1054000
"""
start = datetime(2026, 12, 6)
pcrs = [(batch_id, start + timedelta(seconds=seconds))
        for batch_id, seconds in enumerate((0, 100, 110, 130))]
audit = dict(audit_exit_code=0, audit_rows=[("Synthetic check", None, "OK")],
             expected_audit_checks=[("Synthetic check", None)])

print(measure_run(report, pcrs, **audit).tpc_di_rps)  # 316
try:
    measure_run(report.replace("Batch1: 1000000", "Batch1: 10000000"), pcrs, **audit)
except ValueError as error:
    print(error)
PY
```

## Integrated runner handoff

For one SF=3 run, retain the integrated commit, run command, scale factor,
environment and image versions, original DIGen report, four persisted PCRs,
and full final audit output and client exit code. Record the expected audit
coverage for that appendix revision separately from the captured output.
Appendix A returns Test, Batch, Result, and Description. The calculator uses
the first three columns. Verify that the runner exports database timestamps
on a common clock with fractional-second precision. The current Appendix B
adaptation calls `CURRENT_TIMESTAMP` without an explicit precision argument.
Wire the runner's evidence to `measure_run` once those exports are available.
