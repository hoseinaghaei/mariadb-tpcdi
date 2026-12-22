"""Read-only Appendix A triage with independent stage-aware coverage."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from .common import APPENDIX_DIR, DB, DB_PASSWORD
from .phase10_historical import FUTURE_GLOBAL
from .phase13_evidence import QUERIES, definitions
from .phase13_trial import targets
from .audit_diagnostic_queries import CLAUSES, TRANSFORMS, investigations


@dataclass
class Evidence:
    source: str
    raw: bytes = b""
    pcr: str | None = None
    visibility: str | None = None
    scale: int | None = None
    warehouse: str | None = None
    origin: str = "standalone audit TSV"
    client_exit: int | None = None
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    claims: dict = field(default_factory=dict)
    archived_checks: Counter | None = None
    watch_guard: bool = False


def optional_text(path):
    return path.read_text(encoding="utf-8") if path.is_file() else None


def load_evidence(path, run=False):
    evidence = Evidence(str(path.resolve()))
    audit = path / "audit.tsv" if run else path
    if audit.is_file():
        evidence.raw = audit.read_bytes()
    if not run:
        return evidence
    metadata = json.loads(optional_text(path / "metadata.json") or "{}")
    status = json.loads(optional_text(path / "audit-status.json") or "{}")
    evidence.scale = metadata.get("scale")
    evidence.warehouse = metadata.get("container")
    evidence.origin = status.get("origin", "saved audit; original provenance unspecified")
    client = metadata.get("queries", {}).get("audit", {})
    evidence.client_exit = client.get("exit_code", status.get("exit_code"))
    if re.search(r"(?m)^ERROR\b", client.get("stderr") or status.get("stderr") or ""):
        evidence.errors.append("Saved audit client reported a SQL error.")
    evidence.claims = dict(execution=metadata.get("execution"), etl_exit=metadata.get("etl_exit"))
    for name in ("pcr", "visibility"):
        if metadata.get("queries", {}).get(name, {}).get("exit_code") not in (0, None):
            evidence.notes.append(f"Saved {name} query failed; its output was ignored.")
        else:
            setattr(evidence, name, optional_text(path / f"{name}.tsv"))
    log = optional_text(path / "execution.log") or ""
    evidence.watch_guard = "p11_watch_guard.ok" in log
    structured = optional_text(path / "phase11-report.json")
    if structured:
        audits = json.loads(structured)["audits"]
        evidence.claims["original_audits"] = audits
        if "batch2" in audits:
            batch = audits["batch2"]
            failed = [r for r in batch["checks"] if r["applicable"] and r["status"] != "PASS"]
            evidence.claims["logged_batch2_gate"] = dict(
                outcome=batch["status"], passed=batch["passed_checks"], returned=batch["total_checks"],
                source="phase11-report.json", mismatch_rows=failed,
                mismatch_list_complete=len(failed) == batch["failed_checks"])
    else:
        evidence.claims["logged_batch2_gate"] = logged_batch2(log)
    saved = optional_text(path / "expected.json")
    if saved is not None:
        evidence.claims["archived_definition_sha256"] = sha256(saved.encode()).hexdigest()
        try:
            evidence.archived_checks = Counter(map(tuple, json.loads(saved)["checks"]))
        except (ValueError, KeyError, TypeError):
            evidence.notes.append("Archived expected.json is malformed; coverage uses local SQL definitions.")
    return evidence


def logged_batch2(log):
    """Retain the original gate summary separately from the verification TSV."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", log)
    match = re.search(
        r"(?m)^[ \t]*(PASS|FAIL) +Batch2: applicable TPC audit rows pass[ \t]*\r?\n"
        r" +full audit: (\d+)/(\d+) OK[ \t]*\r?\n((?: +AUDIT: [^\n]*\n)*)", text)
    if not match:
        return None
    outcome, ok, total, block = match.groups()
    parsed = []
    for line in block.splitlines():
        fields = line.strip().removeprefix("AUDIT: ").split(" | ", 3)
        if len(fields) != 4 or fields[1] not in {"0", "1", "2", "3", "NULL"}:
            continue
        name, batch, result, description = fields
        batch = None if batch == "NULL" else int(batch)
        parsed.append(dict(test=name, batch=batch, original_result=result, description=description,
                           applicability=applicability(name, batch, 2)))
    return dict(outcome=outcome, passed=int(ok), returned=int(total), mismatch_rows=parsed,
                source="execution.log", mismatch_list_complete=len(parsed) == int(total) - int(ok))

def checkpoints(text, manual=None):
    """Only contiguous, uniquely dated PCRs establish committed batch scope."""
    records = []
    error = None
    if text is not None:
        try:
            for line in text.splitlines():
                batch, stamp = line.split("\t")
                if batch not in {"0", "1", "2", "3"} or not re.fullmatch(
                    r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d{1,6})?", stamp
                ):
                    raise ValueError
                records.append((int(batch), datetime.fromisoformat(stamp)))
            if not records or [b for b, _ in records] != list(range(records[-1][0] + 1)):
                raise ValueError
            if any(b <= a for (_, a), (_, b) in zip(records, records[1:])):
                raise ValueError
        except ValueError:
            error = "PCRs must contain one contiguous sequence from 0, with strictly increasing timestamps."
    inferred = records[-1][0] if records and error is None else None
    if manual is not None and inferred is not None and manual != inferred:
        error = "Manual batch conflicts with the completed batch recorded by the PCRs."
    batch = None if error else manual if manual is not None else inferred
    return dict(batch=batch, basis="manual" if manual is not None else
                "persisted PCRs" if inferred is not None else "unknown",
                status=error or ("missing PCR evidence" if text is None else "coherent"),
                records=[dict(batch=n, timestamp=t.isoformat(sep=" ")) for n, t in records],
                error=error)


def parse_audit(raw):
    rows, errors = [], []
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        return [], ["Audit TSV is not UTF-8."]
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        row = line.split("\t")
        if number == 1 and len(row) == 4 and [f.lower() for f in row[:3]] == ["test", "batch", "result"]:
            continue
        if len(row) != 4 or row[1] not in {"NULL", "0", "1", "2", "3"} or not all(row[:3]):
            errors.append(f"Malformed audit TSV line {number}; expected four columns and batch 0–3 or NULL.")
            continue
        rows.append((row[0], None if row[1] == "NULL" else int(row[1]), row[2], row[3]))
    return rows, errors


def applicability(name, batch, completed):
    if completed is None:
        return "unknown"
    if batch is not None and batch > completed:
        return "future_batch"
    if completed < 3 and batch is None and name in FUTURE_GLOBAL:
        return "future_global"
    return "applicable"


def coverage(definition, completed, visibility):
    """Static counters come from Appendix A; dynamic coverage follows PCR and Appendix B/C."""
    universe = Counter(map(tuple, definition["checks"]))
    if not universe or not definition["validation"]:
        raise ValueError("Appendix definitions are incomplete")
    if completed is None:
        return universe, None
    expected = universe.copy()
    # Global visibility branches need observations. In the initial/historical scope
    # their presence is determined by independent Appendix C evidence, not audit rows.
    timestamps, v1, visibility_known = set(), False, visibility is not None
    if visibility_known and completed < 2:
        for line in visibility.splitlines():
            fields = line.split("\t")
            if len(fields) != 4 or fields[0] not in ("Visibility_1", "Visibility_2"):
                visibility_known = False
                break
            kind, stamp, _, message = fields
            if message == "Row count":
                timestamps.add(stamp)
            v1 |= kind == "Visibility_1" and message == "Row count joined"
    for name, batch in universe:
        if batch is not None and batch > completed and (
            name.startswith(("Batch row count: ", "Batch joined row count: "))
            or name == "DImessages validation reports"
        ):
            del expected[name, batch]
        elif completed < 2 and (
            (name.startswith("Data visibility row counts: ") and len(timestamps) < 2)
            or (name.startswith("Data visibility joined row counts: ") and not v1)
        ):
            del expected[name, batch]
    return universe, expected if completed >= 2 or visibility_known else None


def live_sql(container, sql, timeout=180):
    # The server enforces read-only access for both the original query and probes.
    # Preserve the client's escaping so a literal tab never becomes a TSV delimiter.
    cmd = ["docker", "exec", "-i", container, "mariadb", "-uroot", f"-p{DB_PASSWORD}",
           DB, "-N", "-B", "--init-command=SET SESSION sql_mode='PIPES_AS_CONCAT'"]
    try:
        process = subprocess.run(cmd, input=("START TRANSACTION READ ONLY;\n" + sql.strip().rstrip(";")
                                             + ";\nROLLBACK;\n").encode(),
                                 capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return b"", None, f"MariaDB client unavailable or timed out ({type(exc).__name__})."
    err = process.stderr.decode("utf-8", errors="replace")
    if process.returncode or re.search(r"(?m)^ERROR\b", err):
        # SQL error text can include values; retain only the server error number.
        match = re.search(r"(?m)^ERROR (\d+)", err)
        detail = f"SQL error {match[1]}" if match else f"client exit {process.returncode}"
        if "is not running" in err or "No such container" in err:
            detail = "container is stopped or missing"
        elif "docker daemon" in err or "docker.sock" in err:
            detail = "Docker daemon unavailable to the client"
        return process.stdout, process.returncode, detail
    return process.stdout, process.returncode, None


def read_live(scale, trial=None, saved=None):
    container, _ = targets(scale, trial)
    evidence = Evidence(container, scale=scale, warehouse=container, origin="subsequent verification")
    pcr, code, error = live_sql(container, QUERIES["pcr"].decode())
    if error:
        if saved is not None:
            saved.notes.append(f"Live enrichment unavailable: {error}. Saved rows were analysed offline.")
            return saved, None
        evidence.client_exit = code
        evidence.errors.append(f"Warehouse checkpoint query failed: {error}.")
        return evidence, None
    evidence.pcr = pcr.decode()
    if saved is not None:
        if saved.warehouse != container or saved.pcr is None or saved.pcr.splitlines() != evidence.pcr.splitlines():
            saved.errors.append("Live warehouse identity or PCRs differ from the saved evidence; live probes skipped.")
            return saved, None
        return saved, container
    state = checkpoints(evidence.pcr)
    if state["error"]:
        evidence.notes.append("Appendix A was skipped because persisted PCRs are incoherent.")
        return evidence, None
    sql = (Path(APPENDIX_DIR) / "tpcdi_audit.sql").read_text(encoding="utf-8")
    evidence.raw, evidence.client_exit, error = live_sql(container, sql)
    if error:
        evidence.errors.append(f"Appendix A execution failed: {error}.")
    if state["batch"] < 2:
        out, _, error = live_sql(container, QUERIES["visibility"].decode())
        if not error:
            evidence.visibility = out.decode()
    return evidence, container


def table_for(name):
    candidate = name.split(": ", 1)[-1] if ": " in name else name.split()[0]
    supported = {"Audit", "DimDate", "DimTime", "Industry", "StatusType", "TaxRate", "TradeType"}
    return candidate if candidate in TRANSFORMS or candidate in supported else None


def analyse(evidence, manual=None, container=None, source=None):
    pcr = checkpoints(evidence.pcr, manual)
    rows, parse_errors = parse_audit(evidence.raw)
    errors = evidence.errors + parse_errors
    if evidence.client_exit not in (0, None) and not evidence.errors:
        errors.append(f"Saved audit client exited with status {evidence.client_exit}.")
    if not rows:
        errors.append("No usable Appendix A rows were returned.")
    notes = evidence.notes.copy()
    if pcr["basis"] == "manual" and evidence.pcr is None:
        notes.append("Scope was supplied manually; no persisted PCRs confirm it.")
    if evidence.client_exit is None:
        notes.append("The original audit client exit status is unavailable.")
    if evidence.origin == "subsequent verification":
        notes.append("Audit rows are subsequent verification output. PCRs establish batch commit, not audit success.")
    if pcr["error"]:
        notes.append(pcr["error"])
    try:
        definition = definitions()
        universe, expected = coverage(definition, pcr["batch"], evidence.visibility)
        if evidence.archived_checks is not None and evidence.archived_checks != universe:
            universe, expected = None, None
            notes.append("Archived and local Appendix definitions differ; use the matching code revision.")
    except (OSError, ValueError, IndexError) as exc:
        universe, expected = None, None
        notes.append(f"Independent coverage could not be established ({type(exc).__name__}).")

    known = Counter((n, b) for n, b, _, _ in rows)
    checks = []
    counts = Counter()
    plans = {}
    for name, batch, result, description in rows:
        pair = (name, batch)
        scope = applicability(name, batch, pcr["batch"])
        if result == "OK":
            status = "PASS"
        else:
            status = {"applicable": "APPLICABLE_FAILURE", "future_batch": "DEFERRED_FUTURE_BATCH",
                      "future_global": "DEFERRED_GLOBAL_CHECK", "unknown": "INSUFFICIENT_EVIDENCE"}[scope]
        counts[status] += 1
        flags = []
        if universe is not None and (pair not in universe or
            (expected is not None and pair not in expected)):
            flags.append("UNEXPECTED_CHECK")
        if known[pair] > (universe or {}).get(pair, 1):
            flags.append("DUPLICATE_CHECK")
        item = dict(test=name, batch=batch, original_result=result, description=description,
                    evidence_source=evidence.origin, applicability=scope, classification=status,
                    coverage_flags=flags, table=table_for(name),
                    clause=CLAUSES.get(table_for(name)), transformation=TRANSFORMS.get(table_for(name)))
        if status != "PASS" or flags:
            plan = plans.setdefault(pair, investigations(name, batch, pcr["batch"]))
            item.update(clause=plan.clause, transformation=plan.transformation)
        checks.append(item)

    missing = []
    if expected is not None:
        for (name, batch), quantity in (expected - known).items():
            scope = applicability(name, batch, pcr["batch"])
            missing.append(dict(test=name, batch=batch, applicability=scope, count=quantity,
                                classification="MISSING_EXPECTED_CHECK"))
    if evidence.watch_guard:
        plans[("FactWatches staging references", None)] = investigations(
            "FactWatches staging references", None, pcr["batch"])
        notes.append("Execution log records a watch guard failure; this is a transformation failure, separate from Appendix A.")
    if expected is None:
        notes.append("Complete independent coverage cannot be established for this evidence and scope.")
    if pcr["batch"] in (0, 1, 2):
        notes.append("The warehouse is at an intermediate stage; deferred checks remain visible.")
    if pcr["batch"] == 1 and evidence.visibility is not None:
        notes.append("Historical visibility coverage is conditional on independently archived observer messages.")

    findings, sql_blocks = [], {}
    live_query = (lambda sql: live_sql(container, sql)) if container is not None and not errors else None
    for pair, plan in plans.items():
        name, batch = pair
        scope = applicability(name, batch, pcr["batch"])
        if scope in ("future_batch", "future_global"):
            continue
        finding, sql = plan.collect(live_query, source)
        findings.append(dict(test=name, batch=batch, clause=plan.clause, transformation=plan.transformation, **finding))
        sql_blocks.update(sql)

    if container is not None:
        latest, _, error = live_sql(container, QUERIES["pcr"].decode())
        if error or latest.decode().splitlines() != (evidence.pcr or "").splitlines():
            notes.append("Live PCRs changed or became unavailable during diagnosis; probe observations were discarded.")
            for finding in findings:
                finding["observations"] = {}
                finding["status"] = "INSUFFICIENT_EVIDENCE"
                finding["finding"] = "Live state could not be verified after probes."
            errors.append("Live checkpoint state could not be revalidated.")
    if source is not None:
        notes.append("Local source directory was user-supplied. Its identity must be checked against the run.")

    issue = any(c["coverage_flags"] for c in checks) or any(
        c["applicability"] == "applicable" for c in missing)
    verdict = (2 if errors or pcr["batch"] is None else
               1 if counts["APPLICABLE_FAILURE"] or issue or evidence.watch_guard else
               2 if expected is None else 0)
    expected_applicable = None if expected is None else sum(
        quantity for (name, batch), quantity in expected.items()
        if applicability(name, batch, pcr["batch"]) == "applicable")
    return dict(source=evidence.source, scale=evidence.scale, warehouse=evidence.warehouse,
                origin=evidence.origin, audit_client_exit=evidence.client_exit, checkpoint=pcr,
                execution=evidence.claims, counts=dict(counts), returned=len(rows),
                expected=None if expected is None else expected.total(), expected_applicable=expected_applicable,
                missing=missing,
                checks=checks, findings=findings, notes=notes, errors=errors,
                issues=[dict(classification="AUDIT_EXECUTION_ERROR", description=e) for e in errors] +
                       ([dict(classification="INSUFFICIENT_EVIDENCE", description=pcr["status"])]
                        if pcr["batch"] is None or expected is None else []),
                exit_code=verdict), sql_blocks


def batch_label(batch):
    return "Global" if batch is None else f"Batch {batch}"


def terminal(report):
    counts = report["counts"]
    title = f"TPC-DI Audit Diagnostics — SF={report['scale']}" if report["scale"] else "TPC-DI Audit Diagnostics"
    batch = report["checkpoint"]["batch"]
    deferred = counts.get("DEFERRED_FUTURE_BATCH", 0) + counts.get("DEFERRED_GLOBAL_CHECK", 0)
    applicable = [c for c in report["checks"] if c["classification"] == "APPLICABLE_FAILURE"]
    lines = [title, "-" * len(title), f"Completed batch: {batch if batch is not None else 'unknown'}",
             f"Returned checks: {report['returned']}", f"Successful checks: {counts.get('PASS', 0)}",
             f"Deferred mismatches: {deferred}", f"Applicable failures: {len(applicable)}",
             f"Expected coverage: {report['expected'] if report['expected'] is not None else 'unknown'}"]
    indexed = {(f["test"], f["batch"]): f for f in report["findings"]}
    if applicable:
        lines += ["", "APPLICABLE FAILURES"]
    for number, item in enumerate(applicable, 1):
        key = item["test"], item["batch"]
        lines.append(f"{number}. {key[0]} — {batch_label(key[1])}: {item['original_result']}")
        finding = indexed.get(key, {})
        if "expected" in finding:
            lines.append(f"   Expected threshold: {finding['expected']} (observed {finding['comparison']} expected); "
                         f"observed: {finding['actual']}; difference: {finding['difference']:+}")
        if finding.get("finding"):
            lines.append("   " + finding["finding"])
    gate = report["execution"].get("logged_batch2_gate")
    if gate:
        lines.append(f"Original Batch 2 gate ({gate['source']}): {gate['outcome']}, {gate['passed']}/{gate['returned']} OK.")
    for error in report["errors"]:
        lines.append(error)
    for check in report["checks"]:
        if check["coverage_flags"]:
            lines.append(f"{', '.join(check['coverage_flags'])}: {check['test']} — {batch_label(check['batch'])}")
    for missing in report["missing"]:
        lines.append(f"MISSING_EXPECTED_CHECK: {missing['test']} — {batch_label(missing['batch'])} ({missing['applicability']})")
    return "\n".join(lines)


def markdown(report, verbose=False):
    pcr = report["checkpoint"]
    lines = ["# " + terminal(report).splitlines()[0], "",
             f"- Diagnostic ID: `{report['diagnostic_id']}`",
             f"- Evidence: `{report['source']}` ({report['origin']})",
             f"- Warehouse: `{report['warehouse'] or 'not recorded'}`",
             f"- PCR scope: {pcr['batch']} ({pcr['basis']}; {pcr['status']})",
             f"- Audit client exit: {report['audit_client_exit']}",
             f"- Recorded ETL state: {report['execution'].get('execution', 'unknown')}",
             f"- Returned/expected check count: {report['returned']}/{report['expected']}",
             f"- Expected applicable check count: {report['expected_applicable']}",
             "", "## Check outcomes", ""]
    lines += [f"- {key}: {value}" for key, value in sorted(report["counts"].items())]
    for entry in pcr["records"]:
        lines.append(f"- PCR {entry['batch']}: {entry['timestamp']}")
    gate = report["execution"].get("logged_batch2_gate")
    if gate:
        lines.append(f"- Original Batch 2 gate ({gate['source']}): {gate['outcome']}, "
                     f"{gate['passed']}/{gate['returned']} OK. "
                     "The logged mismatches are in the JSON under execution.")
    lines += ["", "| Test | Scope | Original result | Classification |",
              "| --- | --- | --- | --- |"]
    for row in report["checks"]:
        if row["classification"] == "PASS" and not row["coverage_flags"] and not verbose:
            continue
        values = (row["test"], batch_label(row["batch"]), row["original_result"],
                  ", ".join([row["classification"], *row["coverage_flags"]]))
        lines.append("| " + " | ".join(v.replace("|", r"\|") for v in values) + " |")
    for row in report["missing"]:
        lines.append(f"| {row['test']} | {batch_label(row['batch'])} | — | "
                     f"MISSING_EXPECTED_CHECK ({row['applicability']}, {row['count']}) |")
    lines += ["", "## Investigations", ""]
    for finding in report["findings"]:
        lines += [f"### {finding['test']} — {batch_label(finding['batch'])}", "",
                  finding["finding"], ""]
        if finding["transformation"]:
            lines += [f"Transformation: `{finding['transformation']}`. Clause: {finding['clause'] or 'unmapped'}.", ""]
        if "expected" in finding:
            lines += [f"The comparison is observed `{finding['comparison']}` expected. "
                      f"Expected **{finding['expected']}**, observed **{finding['actual']}**, "
                      f"difference **{finding['difference']:+}**.", ""]
        for label, observations in finding["observations"].items():
            lines.append(f"- {label}: " + ", ".join(f"{key} = {value}" for key, value in observations.items()))
        lines.append("")
    lines += ["## Next steps", "",
              "Use [suggested-queries.sql](suggested-queries.sql) on the matching warehouse. "
              "Compare stage observations with the checkpoint and archive only aggregate diagnostics. "
              "Review [diagnostics.json](diagnostics.json) for the full check list and original descriptions.",
              "", "## Evidence limitations", ""]
    lines += [f"- {note}" for note in [*report["notes"], *report["errors"]]]
    return "\n".join(lines) + "\n"


def write_report(output, evidence, report, queries, verbose=False):
    output.mkdir(parents=True, exist_ok=True)
    label = f"sf{evidence.scale}" if evidence.scale else "audit"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    folder = Path(tempfile.mkdtemp(prefix=f"{label}-{stamp}-", dir=output))
    report["diagnostic_id"] = folder.name
    meta = {key: report[key] for key in ("diagnostic_id", "source", "origin", "scale", "warehouse",
                                         "checkpoint", "audit_client_exit", "exit_code", "execution")}
    meta["audit_sha256"] = sha256(evidence.raw).hexdigest()
    for name, data in (("metadata.json", meta), ("diagnostics.json", report)):
        (folder / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "audit.tsv").write_bytes(evidence.raw)
    (folder / "summary.md").write_text(markdown(report, verbose), encoding="utf-8")
    sql = ["-- Run on the matching warehouse. Review expensive joins before using them.",
           "SET SESSION sql_mode='PIPES_AS_CONCAT';", "START TRANSACTION READ ONLY;"]
    for title, statement in queries.items():
        sql += ["", "-- " + title, statement.strip().rstrip(";") + ";"]
    sql += ["", "ROLLBACK;", ""]
    (folder / "suggested-queries.sql").write_text("\n".join(sql), encoding="utf-8")
    return folder
