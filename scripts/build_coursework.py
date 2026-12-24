"""Package the five reported trials, or supply run IDs for a custom archive."""
import argparse
import hashlib
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SELECTION = json.loads((ROOT / "results/selected-runs.json").read_text(encoding="utf8"))
if set(SELECTION) != {"3", "5", "10", "15", "20"}:
    raise ValueError("Expected five selected scales (3, 5, 10, 15, 20)")
FINAL_RUNS = tuple(SELECTION.values())
CODE = (
    "README.md", "docs/REPRODUCE.md", "results/selected-runs.json", "pyproject.toml",
    "benchmark_di.py", "verify_di.py", "measure_di.py", "diagnose_di.py",
    "docker/digen/Dockerfile", "tools/MANIFEST.md", "tpcdi/*.py", "tests/test*.py",
    "sql/di/*.sql", "sql/di/adapted/*.sql", "sql/diagnostics/*.sql",
    "scripts/build_coursework.py", "scripts/check_coursework.py", "scripts/update_report.py",
    "scripts/diagnostics/*.py",
    "report/main.tex", "report/sections/*.tex", "report/experiment-values.tex",
    "report/figures/*.tex", "report/figures/ulb-seal.png", "report/references.bib",
    "report/build.sh", "report/report.pdf",
)
EVIDENCE = ("metadata.json", "expected.json", "digen_report.txt", "pcr.tsv", "audit.tsv",
            "audit-status.json", "server.tsv", "validation.tsv", "visibility.tsv",
            "measurement.json", "summary.md")


TRIAL_DETAILS = ("resources.csv", "phase10-report.json", "phase11-report.json", "audit-client.json")


def build(output, runs=FINAL_RUNS):
    if not runs or len(set(runs)) != len(runs):
        raise ValueError("Select one or more distinct trial IDs")
    files = {}
    for pattern in CODE:
        paths = list(ROOT.glob(pattern))
        if not paths:
            raise FileNotFoundError(pattern)
        for path in paths:
            name = path.relative_to(ROOT).as_posix()
            files[name] = path
    if tuple(runs) == FINAL_RUNS:
        baseline = sorted((ROOT / "results/baseline").glob("sf*"))
        if sorted(folder.name.split("-")[0] for folder in baseline) != ["sf10", "sf15", "sf3", "sf5"]:
            raise ValueError("Expected one MacBook baseline for each of SF3, SF5, SF10 and SF15")
        for folder in baseline:
            for name in EVIDENCE + TRIAL_DETAILS:
                files[f"results/baseline/{folder.name}/{name}"] = folder / name
    for run in runs:
        if not run.startswith("sf") or Path(run).name != run:
            raise ValueError(f"Expected a run ID, got {run!r}")
        folder = ROOT / "results" / "phase13" / run
        for name in (*EVIDENCE, *TRIAL_DETAILS):
            path = folder / name
            if run not in FINAL_RUNS and name in TRIAL_DETAILS and not path.exists():
                continue
            files[f"results/phase13/{run}/{name}"] = path
    payload = {}
    for name, path in sorted(files.items()):
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Missing file or unexpected link: {path}")
        payload[name] = path.read_bytes()
    payload["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in payload.items()
    ).encode()
    with ZipFile(output, "x") as archive:
        for name, data in payload.items():
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=Path("coursework.zip"),
                        help="new ZIP path (default: coursework.zip)")
    parser.add_argument("run_ids", nargs="*", help="default: the five reported trials")
    args = parser.parse_args()
    try:
        build(args.output, args.run_ids or FINAL_RUNS)
        if not args.run_ids:
            # Check the actual submission in isolation from untracked local files.
            with TemporaryDirectory() as folder:
                with ZipFile(args.output) as archive:
                    archive.extractall(folder)
                subprocess.run([sys.executable, "-B", "scripts/check_coursework.py", "--final"],
                               cwd=folder, check=True)
    except FileExistsError:
        parser.error(f"{args.output} already exists. Choose a new ZIP filename.")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(f"Packaging or verification failed. Do not submit {args.output}. {error}")
    print(f"Created {args.output.resolve()}")
