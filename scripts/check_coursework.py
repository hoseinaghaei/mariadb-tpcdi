"""Replay the five reported trials in a checkout or verify an extracted submission."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.build_coursework import EVIDENCE, FINAL_RUNS, TRIAL_DETAILS
from scripts.update_report import render
from tpcdi.phase13_evidence import replay


def verify_manifest():
    names = set()
    for line in (ROOT / "SHA256SUMS").read_text(encoding="utf8").splitlines():
        digest, name = line.split("  ", 1)
        path = ROOT / name
        if not path.is_relative_to(ROOT) or path.resolve() != path or name in names:
            raise ValueError(f"Unexpected manifest entry: {name}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Checksum mismatch: {name}")
        names.add(name)
    return names


def check(final=False):
    # A checkout has no archive manifest. Never silently skip one in archive mode.
    names = verify_manifest() if not final or (ROOT / "SHA256SUMS").exists() else None
    if names is None:
        runs = FINAL_RUNS
    else:
        included = {Path(name).parent.name for name in names
                    if Path(name).match("results/phase13/sf*/measurement.json")}
        if final and included != set(FINAL_RUNS):
            raise ValueError("Archive does not contain exactly the five reported trials")
        runs = FINAL_RUNS if final else sorted(included)
    if not runs:
        raise ValueError("No trials found")
    for run in runs:
        folder = ROOT / "results" / "phase13" / run
        required = EVIDENCE + TRIAL_DETAILS if run in FINAL_RUNS else EVIDENCE
        for filename in required:
            path = folder / filename
            if not path.is_file() or (names is not None and path.relative_to(ROOT).as_posix() not in names):
                raise ValueError(f"Missing evidence: {run}/{filename}")
        result = replay(folder)
        if result != json.loads((folder / "measurement.json").read_text(encoding="utf8")):
            raise ValueError(f"Replay mismatch: {run}")
        score = result["tpc_di_rps"]
        if result.get("diagnostic_rps") is not None:
            score = f"diagnostic {result['diagnostic_rps']}"
        print(run, result["classification"], score)
    if final:
        values = (ROOT / "report/experiment-values.tex").read_text(encoding="utf8")
        if values != render(ROOT):
            raise ValueError("Stale report measurements. Run python3 scripts/update_report.py")
    if names is not None:
        print(f"Verified {len(names)} checksums.")
    print(f"Reproduced {len(runs)} measurements.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--final", action="store_true", help="check the five reported trials")
    check(parser.parse_args().final)
