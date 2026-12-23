"""Package the four reported trials, or supply run IDs for a custom archive."""
import argparse
import hashlib
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
FINAL_RUNS = (
    "sf3-20261223T114705Z-7fdd472e",
    "sf5-20261223T112307Z-217dd844",
    "sf10-20261222T213652Z-d30a91bd",
    "sf15-20261222T224046Z-811eeff4",
)
CODE = ("README.md", "report/REPRODUCE.md", "benchmark_di.py", "verify_di.py", "measure_di.py", "pyproject.toml",
        "diagnose_di.py", "scripts/check_inputs.py", "scripts/check_customer_days.py",
        "scripts/phase_e_series.py", "scripts/check_customer_age.py",
        "scripts/check_customer_demographics.py", "sql/diagnostics/*.sql",
        "report/diagnostics/final-campaign-cross-checks.md",
        "docker/digen/Dockerfile", "tools/MANIFEST.md", "tpcdi/*.py", "tests/test*.py",
        "sql/di/*.sql", "sql/di/adapted/*.sql", "scripts/build_coursework.py",
        "scripts/check_coursework.py", "scripts/check_source_consistency.py",
        "scripts/check_transformations.py", "scripts/profile_transformations.py",
        "reportTPCDI/main.tex", "reportTPCDI/sections/*.tex", "reportTPCDI/experiment-values.tex",
        "reportTPCDI/figures/architecture.tex", "reportTPCDI/figures/schema.tex",
        "reportTPCDI/figures/scd.tex", "reportTPCDI/figures/historical.tex",
        "reportTPCDI/figures/incremental.tex", "reportTPCDI/figures/timeline.tex",
        "reportTPCDI/figures/elapsed.tex", "reportTPCDI/figures/audit-wall.tex",
        "reportTPCDI/figures/ulb-seal.png",
        "reportTPCDI/references.bib", "reportTPCDI/build.sh", "reportTPCDI/reportTPCDI.pdf",
        "report/diagnostics/sf10-opt4-audit.md")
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
    parser.add_argument("run_ids", nargs="*", help="default: the four reported trials")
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
