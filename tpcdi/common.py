"""Shared plumbing: Docker, MariaDB, prompting, and the check tally.

Nothing benchmark-specific lives here. Each phase module owns its own loading
and its own checks; this is only what all of them need.
"""
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Keep in step with docker/digen/Dockerfile.
DIGEN_IMAGE = "tpcdi-digen:jre8"
MARIADB_IMAGE = "mariadb:11.4"
ALPINE = "alpine:3"
DB = "tpcdi"
DB_PASSWORD = "tpcdi"          # local-only container, never published on a port

MIN_SCALE = 3                  # tools/Tools/README.txt: range 3 - 2147483647

APPENDIX_DIR = os.path.join(ROOT, "sql", "di", "adapted")
# Only the audit query reads; the other three INSERT into DImessages.
APPENDIX_WRITERS = {"tpcdi_validation", "tpcdi_visibility_1", "tpcdi_visibility_2"}
# The appendices are written for a signed BatchID (Clause 3.2 types it
# NUM(5)); ours is INT UNSIGNED. They join on BatchID-1, and once hashed
# joins are enabled the optimizer can evaluate that before filtering out
# batch 0, where unsigned 0-1 is an error rather than -1.
APPENDIX_SQL_MODE = "PIPES_AS_CONCAT,NO_UNSIGNED_SUBTRACTION"
APPENDIX_INIT = f"--init-command=SET SESSION sql_mode='{APPENDIX_SQL_MODE}'"

GREEN, RED, OFF = "\033[32m", "\033[31m", "\033[0m"
if os.name == "nt" and not os.environ.get("WT_SESSION"):
    GREEN = RED = OFF = ""     # older Windows consoles render the codes raw


class Fail(Exception):
    """Something the user has to fix. Printed without a traceback."""


def staging_volume(scale):
    return f"tpcdi-staging-sf{scale}"


def warehouse_volume(scale):
    return f"tpcdi-dw-sf{scale}"


def container(scale):
    return f"tpcdi-mariadb-sf{scale}"


def staging_dir(scale):
    return f"/staging/sf{scale}"


def banner(number, text):
    print(f"\n{'=' * 68}\nPhase {number} -- {text}\n{'=' * 68}")


# --------------------------------------------------------------- docker ----

def docker(*args, check=True, capture=True, stdin=None):
    """Run a docker command.

    A failure raises Fail carrying docker's own message rather than a
    traceback: the person running this reads reports, not stack traces.
    """
    r = subprocess.run(
        ["docker", *args], check=False, stdin=stdin,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True)
    if check and r.returncode != 0:
        detail = ((r.stderr or "") + (r.stdout or "")).strip().splitlines()
        why = detail[0] if detail else f"exit status {r.returncode}"
        raise Fail(f"docker {' '.join(args[:3])} failed:\n  {why}")
    return r


def docker_ok():
    try:
        docker("info")
        return True
    except (Fail, FileNotFoundError):
        return False


def volume_exists(name):
    return docker("volume", "inspect", name, check=False).returncode == 0


def container_running(name):
    return bool(docker("ps", "-q", "-f", f"name=^{name}$").stdout.strip())


def container_exists(name):
    return bool(docker("ps", "-a", "-q", "-f", f"name=^{name}$").stdout.strip())


def remove_container(name, graceful=True):
    """Remove a container, stopping it cleanly first.

    `docker rm -f` sends SIGKILL, which leaves InnoDB to do crash recovery on
    the next start.  The settings in the image make committed rows durable
    anyway (innodb_flush_log_at_trx_commit=1, doublewrite on), but there is no
    reason to rely on that when a clean shutdown costs a couple of seconds --
    and a warehouse that has to be reloaded is a measurement lost.
    """
    if not container_exists(name):
        return
    if graceful and container_running(name):
        docker("stop", "-t", "30", name, check=False)
    docker("rm", "-f", name, check=False)


def in_alpine(volume, shell_cmd, mount="/s"):
    """Run a shell command in alpine with a volume mounted read-only."""
    return docker("run", "--rm", "-v", f"{volume}:{mount}:ro", ALPINE,
                  "sh", "-c", shell_cmd, check=False).stdout.strip()


# -------------------------------------------------------------- mariadb ----

def mariadb(ctr, sql=None, sql_file=None, database=DB,
            tabs=False, pipes_as_concat=False, check=True):
    """Send SQL to the server. Returns stdout; raises Fail on error."""
    cmd = ["exec", "-i", ctr, "mariadb", "-uroot", f"-p{DB_PASSWORD}", database]
    if tabs:
        cmd += ["-N", "-B"]
    if pipes_as_concat:
        cmd += [APPENDIX_INIT]
    if sql is not None:
        r = docker(*cmd, "-e", sql, check=False)
    else:
        # read_sql, not the raw file: everything below SQL_END is scratch.
        r = subprocess.run(["docker", *cmd], input=read_sql(sql_file), text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and r.returncode != 0:
        err = (r.stderr or "").strip().splitlines()
        msg = next((l for l in err if l.startswith("ERROR")), "\n".join(err[-3:]))
        raise Fail(f"SQL failed: {msg}")
    return r.stdout


def scalar(ctr, sql, default=""):
    out = mariadb(ctr, sql=sql, tabs=True, check=False)
    first = (out or "").strip().splitlines()
    return first[0].strip() if first else default


# Statements a pipeline file legitimately contains.  Anything else is
# someone's scratch query and is dropped -- see read_sql.
PIPELINE_VERBS = ("create", "drop", "truncate", "insert", "update", "delete",
                  "load", "alter", "set")


def _split_statements(text):
    """Split on semicolons that are neither inside a string nor a comment.

    Comment-awareness is not optional: these files carry prose like
    "see report/dimcustomer-rules.md; this file is the implementation",
    and treating that semicolon as a statement boundary shreds the query
    that follows it.  Comments are kept in the output -- they are the
    reason the SQL is readable -- they are only skipped when looking for
    a boundary.
    """
    out, buf = [], []
    quote = None
    in_comment = False
    i = 0
    while i < len(text):
        ch = text[i]
        if in_comment:
            if ch == "\n":
                in_comment = False
        elif quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "-" and text[i:i + 2] == "--":
            in_comment = True
        elif ch == ";":
            out.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if "".join(buf).strip():
        out.append("".join(buf))
    return out


def _first_verb(statement):
    """The first SQL word, with comments and blank lines stripped."""
    lines = []
    for line in statement.splitlines():
        line = re.sub(r"--.*$", "", line).strip()
        if line:
            lines.append(line)
    return (lines[0].split()[0].lower() if lines else "")


def read_sql(path, **substitutions):
    """Read a .sql file, keeping only the statements the pipeline owns.

    These files get opened in an IDE and used as scratchpads -- it is the
    natural thing to do with a .sql file, and it broke a phase three times
    running.  A stray `select * from stg_cmg_account_event;` has an
    unqualified name that resolves against `tpcdi` rather than `tpcdi_stage`,
    fails, and aborts the whole script: tables created, nothing loaded, and
    an error pointing at the wrong thing.

    A position-based marker did not survive, because the next query was
    pasted above it.  So the rule is by statement type instead: a pipeline
    file only ever contains CREATE, DROP, TRUNCATE, INSERT, UPDATE, DELETE,
    LOAD, ALTER or SET.  A bare SELECT is always someone thinking out loud,
    wherever in the file it happens to sit, and is dropped.
    """
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    for key, value in substitutions.items():
        text = text.replace(f"__{key.upper()}__", value)
    kept = [st for st in _split_statements(text)
            if _first_verb(st) in PIPELINE_VERBS]
    return ";\n".join(s.strip() for s in kept) + ";\n" if kept else ""


def run_sql_text(ctr, text, database=DB):
    """Pipe a block of SQL into the server without writing a temporary file."""
    proc = subprocess.Popen(
        ["docker", "exec", "-i", ctr, "mariadb", "-uroot",
         f"-p{DB_PASSWORD}", database],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True)
    _, err = proc.communicate(text)
    if proc.returncode != 0:
        line = next((l for l in (err or "").splitlines() if l.startswith("ERROR")),
                    (err or "").strip()[:300])
        raise Fail(f"load failed: {line}")


def run_parallel(tasks):
    """Run independent (label, callable) tasks at once and wait for all.

    Each task reaches the server through its own client process, so the
    threads mostly wait on subprocesses and the GIL does not serialise them.
    Every task is allowed to finish, even after one fails: abandoning a
    running statement would leave it holding locks. Then the first failure
    is raised, naming its task.
    """
    from concurrent.futures import ThreadPoolExecutor
    tasks = list(tasks)
    if not tasks:
        return
    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        futures = [(label, pool.submit(fn)) for label, fn in tasks]
    for label, future in futures:
        exc = future.exception()
        if exc is not None:
            if isinstance(exc, Fail):
                raise Fail(f"{label}: {exc}") from exc
            raise exc


def wait_for_server(ctr, seconds=90):
    for i in range(seconds):
        # The image's temporary initialization server only listens on its
        # socket; TCP becomes available after the final server starts.
        if docker("exec", ctr, "mariadb", "--protocol=tcp", "-h", "127.0.0.1", "-uroot", f"-p{DB_PASSWORD}",
                  "-e", "select 1", check=False).returncode == 0:
            return i + 1
        time.sleep(1)
    logs = docker("logs", "--tail", "20", ctr, check=False).stdout
    raise Fail(f"the server did not come up within {seconds}s\n{logs}")


def run_appendix(ctr, name):
    """Execute one of TPC's appendix queries. Returns (rows, error-or-None).

    A writer is wrapped in a transaction and rolled back. Running them bare
    once left 130 rows in DImessages, which then broke the audit query with
    "Subquery returns more than 1 row" as soon as Audit held data -- a
    verifier that mutates what it verifies is worse than none.
    """
    path = os.path.join(APPENDIX_DIR, f"{name}.sql")
    if not os.path.isfile(path):
        return [], f"missing {path}"
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if name in APPENDIX_WRITERS:
        text = "START TRANSACTION;\n" + text + "\nROLLBACK;\n"
    proc = subprocess.Popen(
        ["docker", "exec", "-i", ctr, "mariadb", "-uroot", f"-p{DB_PASSWORD}",
         DB, "-N", "-B", APPENDIX_INIT],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True)
    out, err = proc.communicate(text)
    error = next((l for l in (err or "").splitlines() if l.startswith("ERROR")), None)
    if proc.returncode and error is None:
        error = (err or f"appendix process exited {proc.returncode}").strip()
    rows = [l.split("\t") for l in out.splitlines() if l.strip()]
    return rows, error


def run_audit_after_validation(ctr):
    """Audit the saved checkpoint, or validate temporarily if none exists.

    Several audit tests compare a table against a 'Row count' Validation
    message rather than against the table itself, so they cannot pass until
    tpcdi_validation.sql has run -- which is Phase 10's job.  Rather than
    defer those checks, the validation query is run inside a transaction so
    the audit sees its messages, and the whole thing is rolled back.  The
    warehouse is unchanged; the tests become answerable now. Once Phase 10
    has saved the checkpoint, read its validation instead of duplicating it.
    """
    # Phase 10 persists the completed checkpoint. Re-inserting its validation
    # would duplicate scalar-subquery inputs in the audit. Partial or duplicate
    # saved checkpoints must remain visible as errors, not be repaired here.
    saved = mariadb(ctr, tabs=True, sql="""
        SELECT COUNT(*) FROM DImessages
        WHERE BatchID=(SELECT MAX(BatchID) FROM DImessages)
          AND MessageType IN ('Validation','PCR')
    """).strip()
    if int(saved):
        return run_appendix(ctr, "tpcdi_audit")
    parts = ["START TRANSACTION;"]
    for name in ("tpcdi_validation", "tpcdi_audit"):
        with open(os.path.join(APPENDIX_DIR, f"{name}.sql"), encoding="utf-8") as fh:
            parts.append(fh.read())
    parts.append("ROLLBACK;")
    proc = subprocess.Popen(
        ["docker", "exec", "-i", ctr, "mariadb", "-uroot", f"-p{DB_PASSWORD}",
         DB, "-N", "-B", APPENDIX_INIT],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True)
    out, err = proc.communicate("\n".join(parts))
    error = next((l for l in (err or "").splitlines() if l.startswith("ERROR")), None)
    if proc.returncode and error is None:
        error = (err or f"audit process exited {proc.returncode}").strip()
    rows = [l.split("\t") for l in out.splitlines() if l.strip()]
    return rows, error


def audit_summary(rows):
    tally = {}
    for r in rows:
        if len(r) >= 3:
            tally[r[2]] = tally.get(r[2], 0) + 1
    print("        result breakdown:")
    for result, n in sorted(tally.items(), key=lambda kv: -kv[1])[:4]:
        print(f"        {n:>6}  {result}")


# ------------------------------------------------------------- prompting ---

def may_replace(what, detail, force, keep):
    """Ask before destroying something. Returns True to go ahead."""
    print(f"{what} already exists:")
    for line in detail:
        print(f"    {line}")
    print()
    if keep:
        print("--keep given: leaving it as it is.")
        return False
    if force:
        print("--force given: replacing it.")
        return True
    if not sys.stdin.isatty():
        raise Fail("It already exists and this is not an interactive terminal.\n"
                   "  Re-run with --force to replace it, or --keep to leave it.")
    try:
        reply = input("Delete it and build it again?  [y/N] ")
    except EOFError:
        reply = ""
    if reply.strip().lower() not in ("y", "yes"):
        print("Left alone.  Nothing was changed.")
        return False
    return True


# ----------------------------------------------------------------- checks --

class Checks:
    """Tally of verification results, shared across phases."""

    def __init__(self):
        self.passed = self.failed = 0

    def ok(self, msg):
        print(f"  {GREEN}PASS{OFF}  {msg}")
        self.passed += 1

    def bad(self, msg):
        print(f"  {RED}FAIL{OFF}  {msg}")
        self.failed += 1

    def want(self, condition, msg, detail=""):
        self.ok(msg) if condition else self.bad(f"{msg}{detail}")
        return bool(condition)
