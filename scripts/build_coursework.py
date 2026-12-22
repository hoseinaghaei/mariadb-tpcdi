"""Build a local coursework archive from explicitly selected evidence directories."""
import argparse
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
CODE = ("benchmark_di.py", "verify_di.py", "measure_di.py", "pyproject.toml",
        "diagnose_di.py", "scripts/check_inputs.py", "scripts/check_customer_days.py",
        "scripts/phase_e_series.py", "scripts/check_customer_age.py",
        "scripts/check_customer_demographics.py", "sql/diagnostics/*.sql",
        "report/diagnostics/dimcustomer-*.md", "report/diagnostics/dimcustomer-handoff.txt",
        "docker/digen/Dockerfile", "tools/MANIFEST.md", "tpcdi/*.py", "tests/test*.py",
        "sql/di/*.sql", "sql/di/adapted/*.sql", "scripts/build_coursework.py",
        "scripts/check_coursework.py", "scripts/check_source_consistency.py",
        "scripts/check_transformations.py", "scripts/probe_transform_sql.py", "scripts/profile_transformations.py",
        "report/main.tex", "report/sections/*.tex", "report/figures/*.tex", "report/figures/ulb-seal.png",
        "report/references.bib", "report/build.sh", "report/tpcdi-report.pdf",
        "report/diagnostics/phase-d.md", "report/diagnostics/phase-d.sha256",
        "report/diagnostics/phase-d-probe.json",
        "report/diagnostics/phase-c.md", "report/diagnostics/check4.json",
        "report/diagnostics/analysis3.json", "report/diagnostics/analysis4.json",
        "report/diagnostics/analysis5.json", "report/diagnostics/sql-probe.json",
        "report/diagnostics/source-consistency.md", "report/diagnostics/check6.json",
        "report/diagnostics/check7.json", "report/REPRODUCE.md", "report/sf7-age-check.txt")
EVIDENCE = ("metadata.json", "expected.json", "digen_report.txt", "pcr.tsv", "audit.tsv",
            "audit-status.json", "server.tsv", "validation.tsv", "visibility.tsv",
            "measurement.json", "summary.md")


def build(output, runs):
    files = {}
    for pattern in CODE:
        paths = list(ROOT.glob(pattern))
        if not paths:
            raise FileNotFoundError(pattern)
        for path in paths:
            name = path.relative_to(ROOT).as_posix()
            files[name] = path
    files["README.md"] = files["report/REPRODUCE.md"]
    for run in runs:
        if not run.startswith("sf") or Path(run).name != run:
            raise ValueError(f"Expected a run ID, got {run!r}")
        folder = ROOT / "results" / "phase13" / run
        for name in (*EVIDENCE, "resources.csv", "phase10-report.json", "phase11-report.json"):
            path = folder / name
            if name not in EVIDENCE and not path.exists():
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
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("run_ids", nargs="+")
    args = parser.parse_args()
    build(args.output, args.run_ids)
