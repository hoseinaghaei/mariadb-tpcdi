"""Audit and tabulate paired Phase E trials offline, without averaging."""
import argparse
import csv
from datetime import datetime
from fractions import Fraction
from pathlib import Path

from tpcdi.phase13_evidence import RESULTS, read, replay

ENVIRONMENT = ("commit", "image", "mariadb", "digen", "cpu", "logical_cpus",
               "ram_bytes", "docker_server_cpu_ram", "python")


def observation(folder, meta, result):
    audit = result["audit"]
    if (result["run_id"] != folder.name or result["scale"] != meta["scale"]
            or result["classification"] != "provisional" or result["errors"]
            or result["execution"] != "completed" or meta["collect_only"]
            or audit["status"] != "verified" or audit["coverage"] != "complete"
            or audit["ok"] != audit["expected"] or result["verify_exit"] != 0
            or meta["resources"]["errors"] or not meta["resources"]["container_samples"]):
        raise ValueError(f"{folder.name}: incomplete Phase E observation")
    row = dict(run_id=folder.name, scale=meta["scale"], repetition=int(meta["trial"][-1]),
               started_utc=meta["started"], source_kib=meta["source_kib"],
               warehouse_kib=meta["warehouse_kib"],
               peak_container_bytes=meta["resources"]["max_memory_peak_bytes"],
               audit_ok=audit["ok"], coverage=audit["coverage"],
               visibility_1=result["visibility"]["visibility_1"]["executions"],
               visibility_2=result["visibility"]["visibility_2"]["executions"],
               classification=result["classification"], provisional_rps=result["tpc_di_rps"])
    total = Fraction(0)
    for batch in result["batches"]:
        prefix = "b" + str(batch["batch_id"])
        raw = Fraction(batch["raw_elapsed_seconds"])
        total += raw
        row[prefix + "_rows"] = batch["source_rows"]
        row[prefix + "_seconds"] = float(raw)
        row[prefix + "_raw_rps"] = float(batch["source_rows"] / raw)
        row[prefix + "_denominator"] = float(Fraction(batch["denominator_seconds"]))
        row[prefix + "_scored_rps"] = float(Fraction(batch["throughput"]))
    row["total_seconds"] = float(total)
    return row


def paired_rows(root=RESULTS, scales=None):
    """Default to four scales. An explicit subset supports a partial campaign."""
    selected = None if scales is None else set(scales)
    if selected is not None and (not selected or min(selected) < 3 or len(scales) != len(selected)):
        raise ValueError("Select distinct scales of at least 3")
    pairs, inputs, windows, volumes = {}, {}, [], set()
    environment = None
    for folder in sorted(root.glob("sf*-*")):
        if not (folder / "metadata.json").is_file():
            continue
        meta = read(folder / "metadata.json")
        if meta.get("trial") not in ("phase-e1", "phase-e2"):
            continue
        if selected is not None and meta["scale"] not in selected:
            continue
        result = replay(folder)
        if result != read(folder / "measurement.json"):
            raise ValueError(f"{folder.name}: offline replay disagrees")
        row = observation(folder, meta, result)
        key = row["scale"], row["repetition"]
        if key in pairs or meta["warehouse_volume"] in volumes:
            raise ValueError(f"{folder.name}: duplicate trial or warehouse")
        volumes.add(meta["warehouse_volume"])
        config = tuple(meta[k] for k in ENVIRONMENT)
        if None in config or (environment is not None and config != environment):
            raise ValueError(f"{folder.name}: incomparable environment")
        environment = config
        source = (meta["source_volume"], (folder / "digen_report.txt").read_bytes())
        if inputs.setdefault(key[0], source) != source:
            raise ValueError(f"{folder.name}: changed staging volume or generator report")
        windows.append((datetime.fromisoformat(meta["started"]), datetime.fromisoformat(meta["ended"])))
        pairs[key] = row
    windows.sort()
    if any(start >= end for start, end in windows) or any(
            a[1] > b[0] for a, b in zip(windows, windows[1:])):
        raise ValueError("Invalid or overlapping trial times")
    if selected is None and len(inputs) != 4:
        raise ValueError("Expected four scales. Use --scales for an explicit subset.")
    if set(inputs) != (selected or set(inputs)) or len(pairs) != 2 * len(inputs):
        raise ValueError("Expected two measurements at each selected scale")
    return [dict(row, fraction_of_largest_selected=row["scale"]/max(inputs))
            for _, row in sorted(pairs.items())]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scales", type=int, nargs="+", help="explicit partial series")
    args = parser.parse_args()
    rows = paired_rows(scales=args.scales)
    with args.output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
