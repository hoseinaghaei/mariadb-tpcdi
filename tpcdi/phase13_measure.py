"""Calculate the TPC-DI v1.1.0 metric from saved run evidence."""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from math import ceil, isqrt

BATCHES = (1, 2, 3)
INCREMENTAL_FLOOR_SECONDS = 1800
INCREMENTAL_LIMIT_SECONDS = 3600
_BATCH_COUNT = re.compile(r"\bTotalRecords for Batch([0-9]+):\s*([0-9]+)\s*$")
_TOTAL_COUNT = re.compile(
    r"\bTotalRecords all Batches:\s*([0-9]+)(?:\s+[0-9]+(?:\.[0-9]+)? records/second)?\s*$"
)

PCR = tuple[int, datetime]
AuditCheck = tuple[str, int | None]
AuditRow = tuple[str, int | None, str]


@dataclass(frozen=True)
class BatchMeasurement:
    batch_id: int
    source_rows: int
    raw_elapsed_seconds: Fraction
    elapsed_seconds: Fraction
    throughput: Fraction


@dataclass(frozen=True)
class Measurement:
    batches: tuple[BatchMeasurement, ...]
    tpc_di_rps: int


def parse_digen_report(report: str) -> dict[int, int]:
    """Extract the source counts from completed DIGen report text (§6.3)."""
    counts = {}
    declared_total = None
    ended = False
    for line in report.splitlines():
        if line.strip().startswith("End Time:"):
            ended = ended or bool(line.partition(":")[2].strip())
        if "TotalRecords for Batch" in line:
            match = _BATCH_COUNT.search(line)
            if match is None:
                raise ValueError(f"Malformed DIGen source count: {line.strip()}")
            batch_id, count = map(int, match.groups())
            if batch_id in counts:
                raise ValueError(f"Duplicate DIGen count for Batch {batch_id}")
            counts[batch_id] = count
        if "TotalRecords all Batches" in line:
            match = _TOTAL_COUNT.search(line)
            if match is None:
                raise ValueError(f"Malformed DIGen aggregate count: {line.strip()}")
            if declared_total is not None:
                raise ValueError("Duplicate DIGen aggregate count (TotalRecords all Batches)")
            declared_total = int(match.group(1))
    if not ended:
        raise ValueError("DIGen report is missing its End Time")
    _validate_counts(counts)
    if declared_total is not None:
        calculated_total = sum(counts.values())
        if declared_total != calculated_total:
            raise ValueError(
                f"DIGen aggregate count mismatch: declared {declared_total:,}, "
                f"sum of Batches 1–3 is {calculated_total:,}"
            )
    return counts


def _validate_counts(counts: Mapping[int, int]) -> None:
    for batch_id in counts:
        if type(batch_id) is not int:
            raise ValueError(f"Source count batch ID must be an integer, got {batch_id!r}")
    for batch_id in BATCHES:
        count = counts.get(batch_id)
        if type(count) is not int or count <= 0:
            raise ValueError(f"Expected a positive source count for Batch {batch_id}")
    if counts.keys() - BATCHES:
        raise ValueError("Source counts must cover only Batches 1, 2, and 3")


def calculate_performance(counts: Mapping[int, int], pcrs: Iterable[PCR]) -> Measurement:
    """Calculate timings and throughput for valid inputs (§§7.1, 7.5–7.6)."""
    _validate_counts(counts)
    timestamps = {}
    for batch_id, timestamp in pcrs:
        if type(batch_id) is not int:
            raise ValueError(f"PCR batch ID must be an integer, got {batch_id!r}")
        if batch_id not in (0, *BATCHES):
            raise ValueError(f"Unexpected PCR for Batch {batch_id}")
        if batch_id in timestamps:
            raise ValueError(f"Duplicate PCR for Batch {batch_id}")
        if not isinstance(timestamp, datetime):
            raise ValueError(f"Invalid PCR timestamp for Batch {batch_id}")
        if timestamp.utcoffset() is not None:
            timestamp = timestamp.astimezone(timezone.utc)
        timestamps[batch_id] = timestamp
    for batch_id in (0, *BATCHES):
        if batch_id not in timestamps:
            raise ValueError(f"Missing PCR for Batch {batch_id}")

    batches = []
    for batch_id in BATCHES:
        try:
            delta = timestamps[batch_id] - timestamps[batch_id - 1]
        except TypeError as exc:
            raise ValueError("PCR timestamps must share a common time basis") from exc
        raw_elapsed = Fraction(delta // timedelta(microseconds=1), 1_000_000)
        if raw_elapsed <= 0:
            raise ValueError(f"PCR for Batch {batch_id} must be later than its predecessor")
        # Round the duration up to a tenth after subtracting the timestamps.
        elapsed = Fraction(ceil(raw_elapsed * 10), 10)
        denominator = elapsed
        if batch_id != 1:
            if elapsed > INCREMENTAL_LIMIT_SECONDS:
                raise ValueError(f"Batch {batch_id} exceeds the 3600-second update limit")
            denominator = max(elapsed, INCREMENTAL_FLOOR_SECONDS)
        source_rows = counts[batch_id]
        throughput = Fraction(source_rows) / denominator
        batches.append(BatchMeasurement(batch_id, source_rows, raw_elapsed, elapsed, throughput))

    historical, update1, update2 = batches
    product = historical.throughput * min(update1.throughput, update2.throughput)
    # floor(sqrt(x)) equals isqrt(floor(x)) for nonnegative x.
    score = isqrt(product.numerator // product.denominator)
    return Measurement(tuple(batches), score)


def measure_run(
    digen_report: str,
    pcrs: Iterable[PCR],
    *,
    audit_exit_code: int | None,
    audit_rows: Iterable[AuditRow],
    expected_audit_checks: Iterable[AuditCheck],
) -> Measurement:
    """Measure one run given its completed final audit and expected coverage.

    Supply the expected Test/Batch pairs independently of the captured rows.
    The caller provides the DIGen report, PCRs and final audit from one run.
    """
    if type(audit_exit_code) is not int or audit_exit_code != 0:
        raise ValueError(f"Final audit did not execute successfully (exit {audit_exit_code!r})")
    expected = Counter(expected_audit_checks)
    if not expected:
        raise ValueError("Expected final audit coverage is required")
    actual = Counter()
    for test, batch, result in audit_rows:
        if result != "OK":
            raise ValueError(f"Final audit failed for {test!r} (Batch {batch}): {result!r}")
        actual[test, batch] += 1
    if not actual:
        raise ValueError("Final audit returned no results")
    missing = expected - actual
    unexpected = actual - expected
    if missing or unexpected:
        raise ValueError(
            f"Final audit coverage mismatch: missing {dict(missing)}, "
            f"unexpected {dict(unexpected)}"
        )
    return calculate_performance(parse_digen_report(digen_report), pcrs)
