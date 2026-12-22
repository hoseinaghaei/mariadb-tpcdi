"""Read-only checks for TPC-DI v1.1.0 SF6/SF7 source discrepancies."""
import argparse
import csv
import json
import re
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path


def audit_values(path, dataset, batch, attributes):
    values = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.reader(stream):
            if row and row[0] == dataset and row[3] in attributes:
                if int(row[1]) != batch or row[3] in values:
                    raise ValueError(f"{path.name}: unexpected batch or duplicate counter")
                values[row[3]] = int(row[4])
    if set(values) != set(attributes):
        raise ValueError(f"{path.name}: missing counters")
    return values


def dob_counts(dobs, day, cutoff):
    return {"C_DOB_TO": sum(d < cutoff for d in dobs),
            "C_DOB_TY": sum(d > day for d in dobs)}


def calendar_cutoff(day):
    try:
        return day.replace(year=day.year - 100)
    except ValueError:  # Feb 29 when the target century is not a leap year
        return day.replace(year=day.year - 100, day=28)


def check_dob(folder, batch, update_id=None):
    day = date.fromisoformat((folder / "BatchDate.txt").read_text().strip())
    dobs = []
    with (folder / "Customer.txt").open(encoding="utf-8", newline="") as f:
        for i, row in enumerate(csv.reader(f, delimiter="|"), 1):
            if len(row) != 33:
                raise ValueError(f"Customer line {i}: expected 33 fields")
            try:
                dobs.append(date.fromisoformat(row[10]))
            except ValueError:
                raise ValueError(f"Customer line {i}: invalid DOB") from None
    if not dobs:
        raise ValueError("Empty customer file")
    actual = audit_values(folder / "Customer_audit.csv", "DimCustomer", batch,
                          ("C_DOB_TO", "C_DOB_TY"))
    cutoff = calendar_cutoff(day)
    observed = dob_counts(dobs, day, cutoff)
    result = dict(rows=len(dobs), batch_date=str(day), cutoff=str(cutoff),
                  calendar_counts=observed, audit_counts=actual, agrees=observed == actual)
    if update_id is not None:
        # Diagnostic model of Customer-Audit.xml, never used for acceptance.
        modeled_day = date(2017, 7, 7) + timedelta(days=update_id)
        modeled_cutoff = modeled_day - timedelta(days=36525)
        result["fixed_days_only"] = dob_counts(dobs, day, day - timedelta(days=36525))
        result["offset_zero_model"] = dict(update_id=update_id, day=str(modeled_day),
            cutoff=str(modeled_cutoff), counts=dob_counts(dobs, modeled_day, modeled_cutoff))
    return result


def securities(folder):
    expected = {f"FINWIRE{1967+i//4}Q{1+i%4}" for i in range(203)}
    if {p.name for p in folder.glob("FINWIRE????Q?")} != expected:
        raise ValueError("Expected 203 FINWIRE quarters from 1967Q1 to 2017Q3")
    symbols = Counter()
    for name in sorted(expected):
        count = 0
        with (folder / name).open("rb") as f:
            for line in f:
                if line[15:18] == b"SEC":
                    symbol = line[18:33].decode("ascii").strip()
                    if not symbol:
                        raise ValueError(f"Empty SEC symbol in {name}")
                    symbols[symbol] += 1
                    count += 1
        audit = audit_values(folder / (name + "_audit.csv"), "DimSecurity", 1, ("FW_SEC",))
        if audit["FW_SEC"] != count:
            raise ValueError(f"SEC count mismatch in {name}")
    return symbols


def check_watches(folder, batch, symbols):
    missing = Counter()
    n = 0
    with (folder / "WatchHistory.txt").open("rb") as stream:
        for n, line in enumerate(stream, 1):
            fields = line.rstrip(b"\r\n").split(b"|")
            if len(fields) != (4 if batch == 1 else 6):
                raise ValueError(f"WatchHistory line {n}: unexpected width")
            symbol = fields[-3].decode("ascii").strip()
            if symbol not in symbols:
                missing[symbol, fields[-1].decode("ascii")] += 1
    audit = audit_values(folder / "WatchHistory_audit.csv", "FactWatches", batch, ("WH_RECORDS",))
    if n != audit["WH_RECORDS"]:
        raise ValueError(f"Batch {batch}: WatchHistory count mismatch")
    return dict(rows=n, missing_rows=missing.total(), missing=[
        dict(symbol=s, action=a, rows=count) for (s, a), count in sorted(missing.items())])


def inspect_source(root, log=None):
    report = (root / "digen_report.txt").read_text()
    scales = re.findall(r"(?m)^Scale Factor: (\d+)$", report)
    if len(scales) != 1:
        raise ValueError("Missing or ambiguous DIGen scale")
    scale = int(scales[0])
    ids = {2: None, 3: None}
    if log:
        stdout = log.read_text(errors="replace")
        factors = re.findall(r"Set project main scale factor from .*? to (\S+)", stdout)
        if len(factors) != 1 or float(factors[0]) != scale * 1000:
            raise ValueError("Generator log scale does not match report")
        pairs = re.findall(r'generating\s+\d+/\d+ "Customer"\s+update:\s*(\d+)/(\d+)', stdout)
        if len(pairs) != 1 or int(pairs[0][1]) != int(pairs[0][0]) + 1:
            raise ValueError("Cannot determine customer update IDs from log")
        ids = {2: int(pairs[0][0]), 3: int(pairs[0][1])}
    symbols = securities(root / "Batch1")
    watches = {i: check_watches(root / f"Batch{i}", i, symbols) for i in (1, 2, 3)}
    dob = {i: check_dob(root / f"Batch{i}", i, ids[i]) for i in (2, 3)}
    return dict(scale=scale, quarters=203, sec_rows=symbols.total(),
                distinct_symbols=len(symbols), last_symbol=max(symbols),
                watches=watches, dob=dob,
                consistent=not any(w["missing_rows"] for w in watches.values())
                and all(d["agrees"] for d in dob.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory containing Batch1 to Batch3")
    parser.add_argument("--generator-log", type=Path, help="matching DIGen stdout for offset model")
    args = parser.parse_args()
    try:
        result = inspect_source(args.source, args.generator_log)
    except (OSError, ValueError, TypeError, IndexError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0 if result["consistent"] else 1


if __name__ == "__main__":
    sys.exit(main())
