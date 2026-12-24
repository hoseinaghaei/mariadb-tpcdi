"""Read-only Phase C source analysis. Run with python3 -m scripts.diagnostics.check_transformations."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby
from pathlib import Path

from scripts.diagnostics.check_source_consistency import audit_values, inspect_source
from tpcdi.finwire import parse_line


def quarter(day):
    return day.year * 4 + (day.month - 1) // 3 + 1


def issuer_data(folder, periods):
    names, securities, financials = {}, {}, []
    for path in sorted(folder.glob("FINWIRE????Q?")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if line[15:18] == "FIN" and int(line[18:22]) * 4 + int(line[22]) not in periods:
                    continue
                kind, row = parse_line(line.rstrip("\r\n"))
                if kind == "CMP":
                    if names.setdefault(row[1], int(row[2])) != int(row[2]):
                        raise ValueError("Ambiguous issuer name")
                elif kind == "SEC":
                    if row[0] > securities.get(row[1], ("",))[0]:
                        securities[row[1]] = row[0], row[-1]
                else:
                    financials.append(row)

    def issuer(ref):
        return int(ref) if ref.isdigit() else names[ref]

    earnings = {}
    for row in financials:
        key = issuer(row[-1]), int(row[1]) * 4 + int(row[2])
        if key in earnings:
            raise ValueError("Duplicate issuer quarter")
        earnings[key] = Decimal(row[7])
    return {sym: issuer(ref) for sym, (_, ref) in securities.items()}, earnings


def market(points, issuers, earnings):
    groups = defaultdict(list)
    for (symbol, day), price in points.items():
        groups[issuers[symbol], quarter(day)].append(price)
    counts = dict(points=len(points), issuer_quarters=len(groups), repeated_groups=0,
                  repeated_points=0, null_points=0, different_at_two_decimals=0)
    for (company, q), prices in groups.items():
        n = len(prices)
        if n > 1:
            counts["repeated_groups"] += 1
            counts["repeated_points"] += n
        eps = sum(earnings.get((company, q-i), 0) for i in range(1, 5))
        if not eps:
            counts["null_points"] += n
            continue
        for price in prices:
            expected = (price / eps).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            modeled = (price / (eps * n)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            counts["different_at_two_decimals"] += expected != modeled
    return counts


def watch_patterns(lines):
    # Sort compact raw records by customer, symbol and timestamp, irrespective of file order.
    result = Counter(dict(events=0, pairs=0, repeated_activation_pairs=0,
                          repeated_cancel_pairs=0, reversed_date_matches=0,
                          extra_join_rows=0, tied_timestamp_pairs=0, invalid_sequences=0))
    for _, group in groupby(sorted(lines), key=lambda x: x.split(b"|", 2)[:2]):
        placed, removed = [], []
        previous = None
        active = invalid = tied = False
        for line in group:
            _, _, timestamp, action = line.rstrip().split(b"|")
            if action not in (b"ACTV", b"CNCL"):
                raise ValueError("Unknown watch action")
            tied |= previous == timestamp
            previous = timestamp
            invalid |= active == (action == b"ACTV")
            active = action == b"ACTV"
            (placed if active else removed).append(timestamp[:10])
        result["events"] += len(placed) + len(removed)
        result["pairs"] += 1
        result["tied_timestamp_pairs"] += tied
        result["invalid_sequences"] += invalid and not tied
        result["repeated_activation_pairs"] += len(placed) > 1
        result["repeated_cancel_pairs"] += len(removed) > 1
        result["extra_join_rows"] += len(placed) * max(0, len(removed)-1)
        result["reversed_date_matches"] += sum(r < p for p in placed for r in removed)
    return dict(result)


def market_inputs(root):
    batches, periods = {}, set()
    for batch in (2, 3):
        points = {}
        with (root / f"Batch{batch}" / "DailyMarket.txt").open() as stream:
            for line in stream:
                _, _, raw, symbol, close, _, _, _ = line.strip().split("|")
                day = date.fromisoformat(raw)
                if (symbol, day) in points:
                    raise ValueError("Duplicate market point")
                points[symbol, day] = Decimal(close)
                periods.update(range(quarter(day)-4, quarter(day)))
        audit = audit_values(root / f"Batch{batch}/DailyMarket_audit.csv",
                             "FactMarketHistory", batch, ("DM_RECORDS",))
        if not points or len(points) != audit["DM_RECORDS"]:
            raise ValueError("DailyMarket count mismatch")
        batches[batch] = points
    issuers, earnings = issuer_data(root / "Batch1", periods)
    return batches, issuers, earnings


def analyze(root):
    checks = inspect_source(root)
    batches, issuers, earnings = market_inputs(root)
    with (root / "Batch1/WatchHistory.txt").open("rb") as stream:
        watches = watch_patterns(stream)
    return dict(scale=checks["scale"], source_consistent=checks["consistent"],
                historical_watches=watches, incremental_market={
                    b: market(points, issuers, earnings) for b, points in batches.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    print(json.dumps(analyze(parser.parse_args().source), indent=2))
