"""Measure one existing TPC-DI dataset or inspect saved evidence."""
import argparse
import sys
from pathlib import Path

from tpcdi import phase13_evidence as evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scale", type=int)
    mode.add_argument("--replay", type=Path)
    mode.add_argument("--export", type=Path, metavar="NEW_CSV")
    parser.add_argument("--collect-only", action="store_true")
    parser.add_argument("--trial", help="separate warehouse suffix, with resource monitoring during ETL")
    parser.add_argument("--source-suffix", help="use existing tpcdi-staging-sf{scale}-{suffix} input")
    args = parser.parse_args()
    if args.source_suffix is not None and args.scale is None:
        parser.error("--source-suffix requires --scale")
    if args.trial is not None and args.scale is None:
        parser.error("--trial requires --scale")
    if args.collect_only and args.scale is None:
        parser.error("--collect-only requires --scale")
    if args.scale is not None and args.scale < 3:
        parser.error("minimum scale is 3")
    try:
        if args.export:
            evidence.export_csv(args.export)
            return 0
        if args.replay:
            folder = args.replay
            result = evidence.replay(folder)
        else:
            folder, result = evidence.run(args.scale, args.collect_only, ["python3", *sys.argv],
                                          trial=args.trial, source_suffix=args.source_suffix)
            print(folder)
        print(evidence.summary(evidence.read(folder / "metadata.json"), result))
        return int(result["classification"] == "invalid")
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
