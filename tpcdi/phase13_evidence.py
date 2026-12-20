"""Non-destructive Phase 13 acquisition and offline evidence processing."""
import csv
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from collections import Counter
from contextlib import nullcontext
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from . import common as db
from .phase13_trial import monitor, select_trial, source_volume, targets
from .phase13_measure import calculate_performance, parse_digen_report

ROOT = Path(db.ROOT)
RESULTS = ROOT / "results" / "phase13"
SQL = Path(db.APPENDIX_DIR)
LIMITS = [
    "Development evidence only. Original final audit output and client status unavailable.",
    "Audit data loaded early. Intermediate audit included in PCR 2–3.",
    "CURRENT_TIMESTAMP may provide only whole seconds. Visibility starts inferred from messages.",
    "DimTrade uses closing batch. Historical watch date boundaries remain inclusive.",
]
QUERIES = {
    "audit": None,
    "pcr": b"""SELECT BatchID, MessageDateAndTime FROM DImessages
               WHERE MessageType='PCR' ORDER BY BatchID;""",
    "validation": b"""SELECT BatchID,MessageSource,MessageText FROM DImessages
                      WHERE MessageType='Validation' ORDER BY 1,2,3;""",
    "visibility": b"""SELECT MessageType,MessageDateAndTime,MessageSource,MessageText
                      FROM DImessages WHERE MessageType IN ('Visibility_1','Visibility_2')
                      ORDER BY 2,1,3,4;""",
    "server": b"""SELECT VERSION(), DATETIME_PRECISION FROM information_schema.columns
                  WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='DImessages'
                  AND COLUMN_NAME='MessageDateAndTime';""",
}


def save(path, data):
    path.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf8")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def source(report, scale):
    if re.findall(r"(?m)^Scale Factor:[ \t]*(\d+)\s*$", report) != [str(scale)]:
        raise ValueError(f"Missing or mismatched DIGen scale factor, expected {scale}")
    return parse_digen_report(report)


def protect(scale, trial=None):
    ctr, volume = targets(scale, trial)
    # List successfully before interpreting absence, including stopped containers.
    volumes = db.docker("volume", "ls", "-q").stdout.splitlines()
    names = db.docker("ps", "-a", "--format", "{{.Names}}").stdout.splitlines()
    if volume in volumes or ctr in names:
        raise db.Fail("Existing warehouse or container protected. Use --collect-only on a running warehouse.")


def workload(scale, trial=None, source_suffix=None):
    """Child process only. Prevent Phase 3 cleanup even if a resource appears late."""
    from . import phase10_historical, phase11_incremental

    ctr, volume = select_trial(scale, trial, source_suffix)

    def guard(event, args):
        if event == "subprocess.Popen" and args[0] == "docker":
            cmd = args[1][1:]
            if trial and cmd[:1] == ["exec"] and ctr not in cmd:
                raise db.Fail("Refusing to access a different trial container")
            if trial and cmd[:1] == ["run"] and "-d" in cmd:
                if ctr not in cmd or volume + ":/var/lib/mysql" not in cmd:
                    raise db.Fail("Unexpected trial mount or container")
            if cmd[:1] in (["stop"], ["rm"]) or cmd[:2] == ["volume", "rm"]:
                raise db.Fail("Warehouse changed during preflight. Cleanup blocked.")

    sys.addaudithook(guard)
    protect(scale, trial)
    # stdin is closed. A late Phase 10 replacement prompt must fail, never skip
    # historical loading and continue into Phase 11 on somebody else's data.
    from .phase11_preflight import LAYOUTS, inspect_file
    for batch in (2, 3):
        for name in LAYOUTS:
            inspect_file(scale, batch, name)
        print(f"Batch {batch} incremental files passed preflight before PCR 0.")
    phase10_historical.run(scale, defer_audit=True)
    phase11_incremental.run(scale)


def logged(folder, *args):
    with (folder / "execution.log").open("ab") as log:
        return subprocess.run([sys.executable, "-B", "-u", *args], cwd=ROOT,
                              stdin=subprocess.DEVNULL, stdout=log,
                              stderr=subprocess.STDOUT).returncode


def optional(*args):
    try:
        p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
        return p.stdout.strip() if not p.returncode else None
    except OSError:
        return None


def environment():
    cpu = platform.processor()
    ram = None
    if Path("/proc/cpuinfo").exists():
        cpu = next((line.split(":", 1)[1].strip() for line in
                    Path("/proc/cpuinfo").read_text().splitlines()
                    if line.startswith("model name")), cpu)
    if "SC_PHYS_PAGES" in getattr(os, "sysconf_names", {}):
        ram = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return dict(commit=optional("git", "rev-parse", "HEAD"),
                git_status=optional("git", "status", "--short", "--branch"),
                os=platform.platform(), python=platform.python_version(), cpu=cpu or None,
                logical_cpus=os.cpu_count(), ram_bytes=ram, free_bytes=shutil.disk_usage(ROOT).free,
                docker_version=optional("docker", "--version"),
                docker_server_cpu_ram=optional("docker", "info", "--format",
                                               "{{.ServerVersion}} {{.NCPU}} {{.MemTotal}}"),
                image=None, mariadb=None, digen=None, source_kib=None, warehouse_kib=None,
                datetime_precision=None)


def query(folder, ctr, key):
    p = subprocess.run(["docker", "exec", "-i", ctr, "mariadb", "-uroot",
                        "-p" + db.DB_PASSWORD, db.DB, "-N", "-B",
                        "--init-command=SET SESSION sql_mode='PIPES_AS_CONCAT'"],
                       input=appendix_a() if key == "audit" else QUERIES[key], capture_output=True)
    (folder / f"{key}.tsv").write_bytes(p.stdout)
    return dict(exit_code=p.returncode, stderr=p.stderr.decode(errors="replace"))


def collect_source(folder, m, volume, args):
    scale = m["scale"]
    if not db.volume_exists(volume):
        raise db.Fail(f"Missing {volume}. Supply existing generated data.")
    mount = ["docker", "run", "--rm", "-v", volume + ":/s:ro", db.ALPINE]
    root = f"/s/sf{scale}"
    p = subprocess.run([*mount, "cat", root + "/digen_report.txt"], capture_output=True)
    (folder / "digen_report.txt").write_bytes(p.stdout)
    if p.returncode:
        raise db.Fail("Cannot read digen_report.txt: " + p.stderr.decode(errors="replace"))
    report = p.stdout.decode()
    source(report, scale)
    version = re.search(r"(?m)^DIGen Version: (.+)", report)
    m["digen"] = version[1].strip() if version else None
    size = optional(*mount, "du", "-sk", root)
    m["source_kib"] = int(size.split()[0]) if size else None
    suffix = m.get("source_suffix")
    if suffix:
        m["source_exit"] = logged(folder, "-c", "from tpcdi.phase13_trial import verify_source; "
                                  f"raise SystemExit(verify_source({scale}, {suffix!r}))")
    else:
        m["source_exit"] = logged(folder, "verify_di.py", *args, "2")
    if m["source_exit"]:
        raise db.Fail("Phase 2 verification failed. See execution.log.")


def acquire(folder, m):
    scale = m["scale"]
    trial = m.get("trial")
    ctr, m["warehouse_volume"] = targets(scale, trial)
    m["container"] = ctr
    suffix = m.get("source_suffix")
    volume = m["source_volume"] = source_volume(scale, suffix)
    if not db.docker_ok():
        raise db.Fail("Docker unavailable. Check daemon and socket access.")
    if not m["collect_only"]:
        protect(scale, trial)
    args = ["--scale", str(scale), "--phase"]
    try:
        collect_source(folder, m, volume, args)
    except (db.Fail, OSError, ValueError) as exc:
        if not m["collect_only"]:
            raise
        # The warehouse can still contain useful checkpoints without staging.
        m["errors"].append(str(exc))
    if not m["collect_only"]:
        from benchmark_di import preflight
        preflight(scale)
        save(folder / "metadata.json", m)
        with monitor(folder, ctr, m) if trial else nullcontext():
            m["etl_exit"] = logged(folder, "-c", "from tpcdi.phase13_evidence import workload; "
                                   f"workload({scale}, {trial!r}, {suffix!r})")
        m["execution"] = "failed" if m["etl_exit"] else "completed"
    if not db.container_running(ctr):
        raise db.Fail(f"{ctr} must be running. See execution.log.")
    for key in QUERIES:
        try:
            m["queries"][key] = query(folder, ctr, key)
        except OSError as exc:
            m["queries"][key] = dict(exit_code=None, stderr=str(exc))
        save(folder / "metadata.json", m)
    m["image"] = optional("docker", "inspect", "--format", "{{.Image}}", ctr)
    size = optional("docker", "exec", ctr, "du", "-sk", "/var/lib/mysql")
    m["warehouse_kib"] = int(size.split()[0]) if size else None
    server = rows(folder, "server")
    if server and not m["queries"]["server"]["exit_code"]:
        m["mariadb"], precision = server[0]
        m["datetime_precision"] = int(precision)
    if trial or suffix:
        m["verify_exit"] = logged(folder, "-c", "from tpcdi.phase13_trial import verify_trial; "
                                  f"raise SystemExit(verify_trial({scale}, {trial!r}, {suffix!r}))")
    else:
        m["verify_exit"] = logged(folder, "verify_di.py", *args, "11")


def rows(folder, key):
    path = folder / f"{key}.tsv"
    return [line.split("\t") for line in path.read_bytes().decode().splitlines()] if path.exists() else []


def appendix_a():
    return (SQL / "tpcdi_audit.sql").read_bytes()


def definitions():
    """Expand this revision's Appendix A branches without consulting results."""
    messages = {}
    for key in ("validation", "visibility_1", "visibility_2"):
        sql = (SQL / f"tpcdi_{key}.sql").read_text()
        messages[key] = re.findall(r"select '([^']+)'\s+as MessageSource,\s*'([^']+)'", sql, re.I)
    checks = []
    for block in re.split("^select '", appendix_a().decode(), flags=re.M)[1:]:
        label, rest = block.split("'", 1)
        if label.endswith(": "):
            joined = "joined" in label
            kind = "Row count joined" if joined else "Row count"
            batches = [None] if label.startswith("Data visibility") else [1, 2, 3]
            checks.extend((label + name, b) for name, text in messages["validation"]
                          if text == kind for b in batches)
            continue
        token = rest.split(",")[1].strip().split()[0]
        if token == "NULL":
            batches = [None]
        elif token.isdigit():
            batches = [int(token)]
        elif label == "DImessages validation reports":
            batches = range(4)
        else:
            match = re.search(r"where BatchID in \(([123, ]+)\)", block, re.I)
            if token != "BatchID" or not match:
                raise ValueError(f"Unknown Appendix A branch {label}")
            batches = list(map(int, match[1].split(",")))
        checks.extend((label, b) for b in batches)
    return dict(checks=checks, **messages)


def audit_status(folder, m, expected):
    data = rows(folder, "audit")
    client = m["queries"].get("audit", {})
    ok = sum(len(row) == 4 and row[2] == "OK" for row in data)
    actual = Counter((r[0], r[1]) for r in data if len(r) == 4)
    wanted = Counter((name, "NULL" if batch is None else str(batch)) for name, batch in expected)
    complete = bool(wanted) and wanted == actual and sum(actual.values()) == len(data)
    failed = client.get("exit_code") != 0 or "ERROR" in client.get("stderr", "") or not data or ok != len(data)
    return dict(origin="subsequent verification", original_available=False,
                exit_code=client.get("exit_code"), stderr=client.get("stderr"),
                rows=len(data), ok=ok, failed=len(data)-ok, expected=len(expected),
                missing=list((wanted-actual).elements()), unexpected=list((actual-wanted).elements()),
                coverage="complete" if complete else "mismatch" if wanted else "unknown",
                status="failed" if failed else "verified" if complete else "unconfirmed")


def visibility(data, specs, times):
    result = {}
    starts = []
    for key in ("visibility_1", "visibility_2"):
        groups = {}
        for kind, stamp, name, text in data:
            if kind.lower() == key:
                groups.setdefault(datetime.fromisoformat(stamp), Counter())[name, text] += 1
        pattern = Counter(map(tuple, specs[key]))
        valid = all(group == pattern for group in groups.values())
        result[key] = dict(messages=sum(g.total() for g in groups.values()),
                           executions=len(groups) if valid else None)
        starts.append(sorted(groups) if valid else [])
    first, second = starts
    passed = False
    if len(first) == 2 and second and 1 in times and 3 in times:
        chain = [times[1], first[0], *second, times[3]]
        passed = first[-1] >= times[3] and all(
            0 <= (b-a).total_seconds() <= 300 for a, b in zip(chain, chain[1:]))
    result["recorded_timing_pass"] = passed
    return result


def replay(folder):
    m = read(folder / "metadata.json")
    path = folder / "expected.json"
    specs = read(path) if path.exists() else {}
    audit = audit_status(folder, m, specs.get("checks", []))
    pcr = rows(folder, "pcr")
    validation = rows(folder, "validation")
    result = dict(run_id=m["run_id"], scale=m["scale"], execution=m["execution"],
                  classification="invalid", audit=audit, pcr=pcr, pcr_count=len(pcr),
                  validation=dict(Counter(r[0] for r in validation)),
                  verify_exit=m["verify_exit"], limitations=m["limitations"],
                  errors=list(m["errors"]), tpc_di_rps=None)
    errors = result["errors"]
    counts = None
    try:
        counts = source((folder / "digen_report.txt").read_bytes().decode(), m["scale"])
        result["counts"] = {str(k): v for k, v in counts.items()}
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
    try:
        stamps = []
        for batch, stamp in pcr:
            if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d{1,6})?", stamp):
                raise ValueError("Invalid PCR timestamp " + stamp)
            stamps.append((int(batch), datetime.fromisoformat(stamp)))
        perf = calculate_performance(counts, stamps) if counts is not None else None
        result["visibility"] = visibility(rows(folder, "visibility"), specs, dict(stamps))
        if not result["visibility"]["recorded_timing_pass"]:
            errors.append("Visibility timing or message groups incomplete")
        if Counter(map(tuple, validation)) != Counter(
                (str(b), name, kind) for b in range(4) for name, kind in specs["validation"]):
            errors.append("Validation messages differ from Appendix B")
        if audit["status"] == "failed":
            errors.append("Verification audit failed or absent")
        if m["verify_exit"] != 0 or m["source_exit"] != 0:
            errors.append("Phase 2 or 11 verification unsuccessful")
        if any(m["queries"].get(k, {}).get("exit_code") != 0 for k in QUERIES):
            errors.append("Incomplete database query evidence")
        if m["etl_exit"] != 0 and not m["collect_only"]:
            errors.append("ETL did not complete successfully")
        if perf and not errors:
            batches = [dict(asdict(b), denominator_seconds=b.source_rows/b.throughput)
                       for b in perf.batches]
            result.update(classification="provisional", batches=batches,
                          slower_incremental=min(b.throughput for b in perf.batches[1:]),
                          tpc_di_rps=perf.tpc_di_rps)
    except KeyError as exc:
        errors.append(f"Missing evidence definition {exc}")
    except (OSError, ValueError, TypeError) as exc:
        errors.append(str(exc))
    return json.loads(json.dumps(result, default=str))


def summary(m, result):
    lines = [f"# SF={m['scale']} · {m['run_id']}", "",
             f"Execution **{m['execution']}** · **{result['classification']}** · "
             f"TPC_DI_RPS {result['tpc_di_rps']}", "", "## Environment and process", ""]
    lines += [f"- {key} = `{value}`" for key, value in m.items()
              if key not in ("queries", "errors", "limitations")]
    lines += ["", "## Counts and checkpoints", "", f"Source counts {result.get('counts')}",
              f"PCRs ({result['pcr_count']})", ""]
    lines += ["- " + " · ".join(row) for row in result["pcr"]]
    lines += ["", "|Batch|Rows|Raw s|Rounded s|Denominator s|Rows/s|", "|---|---|---|---|---|---|"]
    for b in result.get("batches", []):
        lines.append("|" + "|".join(str(b[k]) for k in (
            "batch_id", "source_rows", "raw_elapsed_seconds", "elapsed_seconds",
            "denominator_seconds", "throughput")) + "|")
    audit = result["audit"]
    lines += ["", f"Slower update (rows/s) {result.get('slower_incremental')}",
              "", "## Verification", "",
              f"Appendix A ({audit['origin']}) — {audit['status']}. "
              f"Client exit {audit['exit_code']}. "
              f"{audit['ok']} OK, {audit['failed']} failed, {audit['rows']} returned. "
              f"Coverage {audit['coverage']} against {audit['expected']} expected pairs.",
              "", f"Validation by batch `{result['validation']}`", ""]
    evidence = result.get("visibility")
    if evidence:
        for i in (1, 2):
            group = evidence[f"visibility_{i}"]
            lines.append(f"- Visibility {i} — {group['executions']} executions, "
                         f"{group['messages']} messages")
        lines.append(f"- Recorded timing passed = {evidence['recorded_timing_pass']}")
    lines += ["", "## Limitations and errors", ""]
    return "\n".join(lines + ["- " + s for s in result["limitations"] + result["errors"]]) + "\n"


def run(scale, collect_only, command, root=RESULTS, *, trial=None, source_suffix=None):
    start = datetime.now(UTC)
    folder = root / f"sf{scale}-{start:%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"
    folder.mkdir(parents=True)
    (folder / "execution.log").touch()
    m = dict(run_id=folder.name, scale=scale, trial=trial, source_suffix=source_suffix,
             started=start.isoformat(), command=command,
             collect_only=collect_only, execution="retrospective" if collect_only else "not started",
             errors=[], queries={}, etl_exit=None, verify_exit=None, source_exit=None,
             limitations=LIMITS.copy())
    if collect_only:
        m["limitations"].append("Original execution, environment and source association unverified.")
    save(folder / "metadata.json", m)
    try:
        m.update(environment())
        save(folder / "expected.json", definitions())
        acquire(folder, m)
    except (Exception, KeyboardInterrupt) as exc:
        m["errors"].append(str(exc) or type(exc).__name__)
    m["ended"] = datetime.now(UTC).isoformat()
    save(folder / "metadata.json", m)
    result = replay(folder)
    save(folder / "measurement.json", result)
    save(folder / "audit-status.json", result["audit"])
    (folder / "summary.md").write_text(summary(m, result), encoding="utf8")
    return folder, result


def export_csv(path, root=RESULTS):
    """One row per attempt. Decimal approximations for plotting only."""
    from fractions import Fraction

    metrics = ("source_rows", "raw_elapsed_seconds", "elapsed_seconds",
               "denominator_seconds", "throughput")
    fields = ["run_id", "scale", "execution", "classification", "audit", "coverage",
              "accepted_rps", "provisional_rps", "verify_exit", "errors"]
    metadata_fields = ("trial", "container", "source_kib", "warehouse_kib")
    resource_fields = ("min_host_available_kib", "max_host_swap_kib", "max_memory_peak_bytes",
                       "max_swap_peak_bytes", "max_warehouse_kib", "min_warehouse_free_kib")
    fields.extend(metadata_fields + resource_fields)
    fields.extend(f"b{i}_{key}" for i in range(1, 4) for key in metrics)
    with path.open("x", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for folder in sorted(root.glob("sf*-*")):
            if not folder.is_dir():
                continue
            if not (folder / "measurement.json").exists():
                writer.writerow(dict(run_id=folder.name, execution="incomplete",
                                     classification="unavailable"))
                continue
            result = read(folder / "measurement.json")
            row = {key: result[key] for key in fields[:4]}
            metadata = read(folder / "metadata.json")
            row.update({key: metadata.get(key) for key in metadata_fields})
            row.update({key: metadata.get("resources", {}).get(key) for key in resource_fields})
            row.update(audit=result["audit"]["status"], coverage=result["audit"]["coverage"],
                       verify_exit=result["verify_exit"], errors=" | ".join(result["errors"]))
            if result["classification"] in ("provisional", "accepted"):
                row[result["classification"] + "_rps"] = result["tpc_di_rps"]
            for batch in result.get("batches", []):
                for key in metrics:
                    row[f"b{batch['batch_id']}_{key}"] = float(Fraction(batch[key]))
            writer.writerow(row)
