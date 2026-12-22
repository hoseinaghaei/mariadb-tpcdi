#!/usr/bin/env python3
"""Explain audit output from an existing TPC-DI warehouse or saved run."""
import argparse
from pathlib import Path
from tpcdi.audit_diagnostics import Evidence, analyse, load_evidence, read_live, terminal, write_report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--run", type=Path, help="directory containing saved evidence")
    source.add_argument("--audit-file", type=Path, help="standalone four-column Appendix A TSV")
    parser.add_argument("--scale", type=int, help="query an existing running warehouse")
    parser.add_argument("--trial", help="warehouse suffix from the measurement runner")
    parser.add_argument("--batch", type=int, choices=range(4), help="explicit last completed batch")
    parser.add_argument("--source", type=Path, help="optional matching local DIGen folder for DOB investigation")
    parser.add_argument("--output", type=Path, default=Path("results/diagnostics"))
    parser.add_argument("--verbose", action="store_true", help="list passing rows in Markdown as well")
    args = parser.parse_args(argv)
    if args.scale is None and not (args.run or args.audit_file):
        parser.error("Provide --scale, --run or --audit-file.")
    if args.scale is not None and args.scale < 3:
        parser.error("Minimum scale is 3.")
    if args.trial and args.scale is None:
        parser.error("--trial requires --scale.")
    if args.audit_file and args.scale is not None:
        parser.error("Use --run together with --scale to enrich saved evidence with matching live PCRs.")
    evidence, container = None, None
    try:
        if path := args.run or args.audit_file:
            evidence = load_evidence(path, run=bool(args.run))
        if args.scale is not None:
            evidence, container = read_live(args.scale, args.trial, evidence)
    except (OSError, ValueError, TypeError) as exc:
        evidence = Evidence(str(args.run or args.audit_file or args.scale),
                            errors=[f"Evidence could not be opened ({type(exc).__name__})."])
    report, queries = analyse(evidence, args.batch, container, args.source)
    try:
        folder = write_report(args.output, evidence, report, queries, args.verbose)
    except OSError as exc:
        parser.exit(2, f"Could not write diagnostic output: {exc.strerror}\n")
    print(terminal(report))
    print(f"\nDiagnostic bundle: {folder}")
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
