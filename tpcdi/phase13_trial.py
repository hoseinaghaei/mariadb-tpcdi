"""Process-local warehouse selection and optional Linux resource sampling."""
import csv
import re
import shutil
import subprocess
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import PHASES, common as db


def _suffix(trial):
    if trial is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", trial):
        raise ValueError("Use 1–32 lowercase letters, digits or hyphens for the trial name")
    return "-" + trial if trial else ""


def targets(scale, trial):
    suffix = _suffix(trial)
    return db.container(scale) + suffix, db.warehouse_volume(scale) + suffix


def source_volume(scale, suffix):
    return db.staging_volume(scale) + _suffix(suffix)


def select_source(scale, suffix):
    """Bind the source only in the verification or workload subprocess."""
    if suffix is None:
        return
    from . import phase11_preflight
    volume = source_volume(scale, suffix)

    def staging(sf):
        if sf != scale:
            raise db.Fail("Unexpected source scale")
        return volume

    for module in [*PHASES, phase11_preflight]:
        if getattr(module, "staging_volume", None) is db.staging_volume:
            module.staging_volume = staging


def verify_source(scale, suffix):
    import verify_di
    select_source(scale, suffix)
    return verify_di.run(scale, 2)


def select_trial(scale, trial, source_suffix=None):
    """Only in a disposable child. Staging stays unchanged unless explicitly selected."""
    ctr, volume = targets(scale, trial)
    select_source(scale, source_suffix)
    if trial:
        for phase in PHASES:
            if getattr(phase, "container", None) is db.container:
                phase.container = lambda sf: targets(sf, trial)[0]
            if getattr(phase, "warehouse_volume", None) is db.warehouse_volume:
                phase.warehouse_volume = lambda sf: targets(sf, trial)[1]
    return ctr, volume


def verify_trial(scale, trial, source_suffix=None):
    from . import phase11_incremental
    select_trial(scale, trial, source_suffix)
    checks = db.Checks()
    # Phase 13 already captured the independent Appendix A query in audit.tsv.
    phase11_incremental.verify(scale, checks, run_audit=False)
    return int(bool(checks.failed))


# Fixed shell command inside the selected container. Missing cgroup files
# yield blanks on systems without Linux cgroup v2.
PROBE = """
for f in memory.current memory.peak memory.swap.current memory.swap.peak; do
    cat /sys/fs/cgroup/$f 2>/dev/null || echo
done
du -sk /var/lib/mysql | cut -f1
df -k /var/lib/mysql | awk 'END {print $4}'
"""
CONTAINER = ("memory_bytes", "memory_peak_bytes", "swap_bytes", "swap_peak_bytes",
             "warehouse_kib", "warehouse_free_kib")
HOST = ("host_available_kib", "host_swap_kib", "project_free_bytes")


def sample(ctr):
    row = dict(utc=datetime.now(UTC).isoformat(),
               project_free_bytes=shutil.disk_usage(db.ROOT).free)
    info = Path("/proc/meminfo")
    if info.exists():
        values = {line.split(":")[0]: int(line.split()[1])
                  for line in info.read_text().splitlines()}
        row.update(host_available_kib=values["MemAvailable"],
                   host_swap_kib=values["SwapTotal"] - values["SwapFree"])
    p = subprocess.run(["docker", "exec", ctr, "sh", "-c", PROBE],
                       text=True, capture_output=True, timeout=10)
    if not p.returncode:
        for key, value in zip(CONTAINER, p.stdout.splitlines()):
            if value.isdigit():
                row[key] = int(value)
    return row


@contextmanager
def monitor(folder, ctr, metadata, interval=15):
    """Sample through the worker exit, before subsequent verification queries."""
    stop = threading.Event()
    stats = metadata["resources"] = dict(interval_seconds=interval, samples=0,
                                         container_samples=0, errors=0)

    def watch():
        with (folder / "resources.csv").open("x", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, ("utc", *HOST, *CONTAINER))
            writer.writeheader()
            while not stop.is_set():
                try:
                    row = sample(ctr)
                    writer.writerow(row)
                    stream.flush()
                    stats["samples"] += 1
                    stats["container_samples"] += int("warehouse_kib" in row)
                    for key in (*HOST, *CONTAINER):
                        if key in row:
                            op = min if "free" in key or "available" in key else max
                            label = op.__name__ + "_" + key
                            stats[label] = op(row[key], stats.get(label, row[key]))
                except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
                    stats["errors"] += 1
                stop.wait(interval)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
