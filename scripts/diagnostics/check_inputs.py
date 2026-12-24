"""Screen generated TPC-DI files for known failure modes before starting ETL."""
import argparse
import csv
import json
from pathlib import Path
from xml.etree.ElementTree import ParseError

from scripts.diagnostics.check_customer_days import inspect as customer_days
from scripts.diagnostics.check_source_consistency import check_dob, check_watches, securities
from tpcdi.common import Fail
from tpcdi.phase11_preflight import LAYOUTS, inspect_rows
from tpcdi.phase13_evidence import source


def incremental_rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return inspect_rows(stream, path.name)


def screen(root, scale):
    findings = []
    checks = {}

    def check(label, function, *args):
        try:
            checks[label] = function(*args)
            return checks[label]
        except (OSError, ValueError, Fail, ParseError, csv.Error, IndexError, KeyError) as exc:
            findings.append(f"{label}: {exc}")
            return None

    def report():
        return source((root / "digen_report.txt").read_text(encoding="utf-8"), scale)

    check("DIGen", report)
    for batch in (2, 3):
        folder = root / f"Batch{batch}"
        for name in LAYOUTS:
            check(f"Batch{batch}/{name}", incremental_rows, folder / name)
        dob = check(f"Batch{batch}/DOB", check_dob, folder, batch)
        if dob and not dob["agrees"]:
            findings.append(f"Batch{batch} DOB: calendar counts {dob['calendar_counts']} "
                            f"differ from audit {dob['audit_counts']}")

    days = check("Batch1/CustomerMgmt", customer_days, root)
    if days and not days["meets_minimum"]:
        findings.append(f"Batch1 DimCustomer: {days['distinct_days']} customer-days "
                        f"fall below audit minimum {days['audit_minimum']}")

    symbols = check("Batch1/FINWIRE", securities, root / "Batch1")
    if symbols is not None:
        checks["Batch1/FINWIRE"] = dict(records=symbols.total(), symbols=len(symbols))
        for batch in (1, 2, 3):
            watches = check(f"Batch{batch}/WatchHistory", check_watches,
                            root / f"Batch{batch}", batch, symbols)
            if watches and watches["missing_rows"]:
                findings.append(f"Batch{batch} WatchHistory: {watches['missing_rows']} "
                                "events reference symbols absent from FINWIRE")
    else:
        findings.append("Watch symbol checks skipped because FINWIRE verification failed")
    return dict(scale=scale, passed=not findings, findings=findings, checks=checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory containing digen_report.txt and Batch1–3")
    parser.add_argument("--scale", required=True, type=int)
    args = parser.parse_args()
    if args.scale < 3:
        parser.error("minimum scale is 3")
    result = screen(args.source, args.scale)
    print(json.dumps(result, indent=2))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
