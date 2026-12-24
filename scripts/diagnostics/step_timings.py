"""Step-by-step timings of saved Phase 13 trials, side by side, as Markdown.

    python3 -B scripts/diagnostics/step_timings.py baseline=results/phase13/sf10-... tuned=results/phase13/sf10-...

Reads only what each trial saved: measurement.json (PCR intervals),
metadata.json (whole run), phase10-report.json (historical phases),
phase11-report.json (incremental batches) and execution.log (steps within a
phase). Phases 7-9 may overlap since Phase 10 runs them side by side, so
their seconds do not add up to the historical interval. That interval is
measured between PCR rows (Clause 7.5.1).
"""
from datetime import datetime
import json
from pathlib import Path
import re
import sys

PHASES = {"4": "Phase 4 reference tables", "5": "Phase 5 DimBroker",
          "6": "Phase 6 FINWIRE", "7": "Phase 7 customers and accounts",
          "8": "Phase 8 trades and facts", "9": "Phase 9 market history"}


# Phases 7, 8 and 9 interleave in the log, so a step is assigned to its
# phase by name rather than by the last banner printed.
STEP_PHASE = {"Prospect": 7, "DimCustomer": 7, "DimAccount": 7, "Prospect.IsCustomer": 7,
              "DimTrade": 8, "FactCashBalances": 8, "FactHoldings": 8, "FactWatches": 8}


def log_steps(text):
    steps, phase, pending = {}, None, None
    for line in text.splitlines():
        if m := re.match(r"Phase (\d+) -- ", line):
            phase = m.group(1)
        # Sequential runs print "step c: DimAccount ..." then "  done in";
        # parallel Phase 8 prints "  step a (DimTrade) done in" on one line.
        if m := re.match(r"step ([a-z]): (.+?) \.\.\.", line):
            pending = f"Phase {STEP_PHASE.get(m.group(2), phase)} {m.group(2)}"
        elif m := re.match(r"\s+done in ([\d.]+)s", line):
            if pending:
                steps[pending] = float(m.group(1))
                pending = None
        if m := re.match(r"\s+step [a-z] \((.+?)\) done in ([\d.]+)s", line):
            steps[f"Phase {STEP_PHASE.get(m.group(1), '?')} {m.group(1)}"] = float(m.group(2))
        if m := re.search(r"Phase 9 timings: stage=([\d.]+)s, transform=([\d.]+)s, publish=([\d.]+)s", line):
            for name, value in zip(("stage", "transform", "publish"), m.groups()):
                steps[f"Phase 9 {name}"] = float(value)
    return steps


def trial(folder):
    folder = Path(folder)
    rows = {}
    meta = json.loads((folder / "metadata.json").read_text())
    started, ended = (datetime.fromisoformat(meta[k]) for k in ("started", "ended"))
    rows["Whole run (wall clock)"] = (ended - started).total_seconds()
    batches = json.loads((folder / "measurement.json").read_text())["batches"]
    for b in batches:
        rows[f"PCR {b['batch_id'] - 1}→{b['batch_id']} (Batch {b['batch_id']})"] = float(b["raw_elapsed_seconds"])
    rows["PCR 0→3 measured total"] = sum(float(b["raw_elapsed_seconds"]) for b in batches)
    p10 = json.loads((folder / "phase10-report.json").read_text())
    for number, label in PHASES.items():
        if number in p10.get("phase_seconds", {}):
            rows[label] = p10["phase_seconds"][number]
    log = folder / "execution.log"
    steps = log_steps(log.read_text(errors="replace")) if log.exists() else {}
    for name, value in steps.items():
        rows["  " + name] = value
    p11 = json.loads((folder / "phase11-report.json").read_text())
    for batch, t in p11["timings"]["batches"].items():
        n = batch[-1]
        rows[f"Batch {n} staging"] = sum(t.get("staging", {}).values())
        for name, value in t.get("transformations", {}).items():
            rows[f"  Batch {n} {name}"] = value
        rows[f"Batch {n} validation"] = t.get("validation_seconds")
        rows[f"Batch {n} total (to PCR)"] = t.get("total_seconds")
        rows[f"Batch {n} audit (elapsed to collection)"] = t.get("audit_seconds")
    audit = json.loads((folder / "audit-status.json").read_text())
    rows["Final audit OK"] = f"{audit.get('ok')}/{audit.get('rows')}"
    return rows


def main(args):
    trials = [(a.split("=", 1)[0], trial(a.split("=", 1)[1])) for a in args]
    order = []
    for _, rows in trials:
        order += [k for k in rows if k not in order]
    print("| Step | " + " | ".join(label for label, _ in trials) + " |")
    print("|---|" + "---:|" * len(trials))
    for key in order:
        cells = []
        for _, rows in trials:
            v = rows.get(key)
            cells.append("" if v is None else v if isinstance(v, str) else f"{v:.1f}")
        print(f"| {key.replace('  ', '· ')} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
