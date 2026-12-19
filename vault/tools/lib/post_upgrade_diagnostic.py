"""post_upgrade_diagnostic: the lib of tropo-post-upgrade-diagnostic.py (dev-spec f0152d36c336).

AN ORCHESTRATOR, NEVER A NEW CHECK. It copies the Studio to scratch and runs six primitives
there, each through its own shipped CLI, and reads each verdict ONLY from that instrument's exit
code or JSON, compared with the expected values the post-upgrade battery (f015528c8005) writes
itself. It asserts nothing about Studio state beyond those values.

    A          tropo-list.py: new, add, done, show, drop, show, add --record, render
    B          tropo-query-events.py --work <list uid> --limit 100   (never --update-cursor)
    C          tropo-compact-continue.py --probe-recovery-readers --agent <owner> --json, three times
    PREFLIGHT  tropo-preflight.py --json
    SUBSTRATE  tropo-test.py --json --no-auto-init
    IMPORTS    tropo-scan-import-state.py --json

THE VERDICT. FAIL beats UNAVAILABLE beats PASS; exit 1, 3, 0 (2 is a refusal, before any run).
"Could not run" never reads as "passed": a primitive that could not run is UNAVAILABLE with one
of six fixed reason codes, or, where the spec's table names a condition with no code (a
dependent exercise after A did not pass; tropo-test exit 4, 5 or 7), a null reason and a detail
that names it. No parameter here or flag in the tool lets anyone supply or override a verdict.

THE CHILDREN run in the copy, with the copy as cwd, the copy's own tools, `-B`, and an
environment that inherits no GIT_*, TROPO_*, CLAUDE_ENV_FILE, PYTHONPATH or PYTHONOPTIMIZE and
sets PYTHONOPTIMIZE=0, PYTHONDONTWRITEBYTECODE=1, TROPO_TELEMETRY_ROOT under the scratch root
and TROPO_ORIGIN=test. Each has a timeout; on expiry its whole process group is killed and it
reads UNAVAILABLE, reason timeout. The scratch root is removed after every outcome.

THE LIVE STUDIO (AC2). Before the copy and again after the primitives, the live Studio is
inventoried: the sha256 of every regular file outside every .git and every node_modules and
outside the paths lib/tool_log.is_observational accepts (Rule 16, read from that module), each
symlink by its link text and never followed. A path that differs is a FAIL naming it, with one
exception for concurrent work: an append-only growth (the before bytes a prefix of the after
bytes) of an event stream under vault/events/streams/ that is not the diagnostic's own is an
INFO line naming the stream. The diagnostic's own stream is the one
lib/event_identity.derive_writer_instance_uid names for the resolved actor's party uid, asked
only when this Studio already has its writer instance id, so naming it creates nothing. With no
resolved actor any stream append is UNAVAILABLE, actor-unresolved, and the run cannot PASS.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import clone_instance, event_identity, root_guidance, tool_log  # the writer id, stream names, Rule 16, owner files
from .governed_path import is_governed_uid_shape  # the uid shape's one home

SCHEMA = "tropo.post-upgrade-diagnostic/1"
PASS, FAIL, UNAVAILABLE = "PASS", "FAIL", "UNAVAILABLE"
EXIT = {PASS: 0, FAIL: 1, UNAVAILABLE: 3}
REFUSAL_EXIT = 2

#: The fixed reason codes (AC3). Nothing else is ever written in a `reason` field.
REASONS = ("actor-unresolved", "probe-owner-occupied", "copy-refused", "timeout",
           "not-initialized", "instrument-absent")

#: THE ONE BOUNDARY (AC4). Printed on stdout and carried in the receipt on PASS, FAIL and
#: UNAVAILABLE alike; every printer reads this constant, never a copy of its words.
BOUNDARY = (
    "This proves the installed machinery ran on a copy of this Studio. SUBSTRATE carries the "
    "shipped validator's structural findings on that copy (tropo-test runs tropo-validate.py "
    "--customer, and its findings count in the verdict); that is not a judgment of whether the "
    "Studio's content is correct, and not a judgment of encounter quality (the First-Use Walk "
    "owns that). Exercise C proves the recovery readers' mechanics on a fixture, not a real "
    "continuation, identity rebind or drain. It cannot catch defects that depend on data the "
    "copy does not exercise."
)

#: Per-primitive timeout in seconds (Implementation Contract, Run order step 4).
DEFAULT_TIMEOUT = 600
TIMEOUTS = {"SUBSTRATE": 1200}

#: The probe owner: a fresh, unregistered string, the same on every run so two runs on one
#: Studio compare; confirmed to own no working list in the copy before A runs.
PROBE_OWNER = "post-upgrade-diagnostic-probe"
LIST_TITLE = "Upgrade machinery scratch list"

#: THE PRIMITIVE REGISTRY, in order. Every subprocess argv this lib runs names one of these
#: scripts, or a SETUP script, under the copy's vault/tools.
REGISTRY = (
    {"id": "A", "script": "tropo-list.py",
     "argv": ["new", "add", "done", "show", "drop", "show", "add --record", "render"]},
    {"id": "B", "script": "tropo-query-events.py", "argv": ["--work", "<list uid>", "--limit", "100"]},
    {"id": "C", "script": "tropo-compact-continue.py",
     "argv": ["--probe-recovery-readers", "--agent", "<probe owner>", "--json"], "runs": 3},
    {"id": "PREFLIGHT", "script": "tropo-preflight.py", "argv": ["--json"]},
    {"id": "SUBSTRATE", "script": "tropo-test.py", "argv": ["--json", "--no-auto-init"]},
    {"id": "IMPORTS", "script": "tropo-scan-import-state.py", "argv": ["--json"]},
)
#: The two setup checks the contract names before A (Run order step 3), each a shipped CLI.
SETUP = (
    {"id": "ACTOR", "script": "tropo-check-events.py", "argv": ["--as", "<actor>", "--count-only"]},
    {"id": "PROBE_OWNER", "script": "tropo-compact-continue.py",
     "argv": ["--probe-recovery-readers", "--agent", "<probe owner>", "--json"]},
)

#: What the copy leaves behind (AC6): Git internals and every dependency directory.
COPY_IGNORE = (".git", "node_modules")
#: What a child never inherits (AC6), and what it is given instead.
ENV_DROP_PREFIXES = ("GIT_", "TROPO_")
ENV_DROP = ("CLAUDE_ENV_FILE", "PYTHONPATH", "PYTHONOPTIMIZE")

#: Receipt fields that legitimately differ between two runs on one Studio (AC3): times,
#: durations, the scratch path, the minted list uid, event ids, and the instruments' raw
#: output, which embeds all of those.
VOLATILE = ("started_at", "finished_at", "seconds", "scratch_root", "list_uid", "matched_event",
            "stdout", "stderr", "stdout_sha256", "stderr_sha256")

#: AC2's scope, said once; the receipt carries it with the exclusions named from their homes.
INVENTORY_SCOPE = ("every regular file under the live Studio outside every .git and every "
                   "node_modules (COPY_IGNORE) and outside the paths lib/tool_log.is_observational "
                   "accepts (Rule 16); a symlink is recorded by its link text and never followed")
#: Where event streams live: the only place an append-only growth can be an INFO.
STREAMS_PREFIX = event_identity.STREAMS_REL.as_posix() + "/"
#: f0153df2cda2: Obsidian rewrites these while it is open. They stay in the inventory; a change of their content
#: alone, a regular file before and after, is said and not judged. No other path gains this.
WINDOW_FILES = (".obsidian/workspace.json", ".obsidian/workspace-mobile.json")

_UNIFIED_AGENT = re.compile(r"^agent:\s*(.+)$", re.MULTILINE)
_UNIFIED_PARTY = re.compile(r"^party_uid:\s*(\S+)\s*$", re.MULTILINE)
_DONE_LIST = re.compile(r"^\[DONE\] list (\S+)")

_SUBSTRATE_EXITS = {3: "precondition error (not a Studio, or Python below the floor)",
                    4: "substrate-degraded (the validator timed out inside tropo-test)",
                    5: "script-error or aborted (the validator produced no Summary)",
                    7: "initialization failed"}


def _sha(data) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8", "replace")
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def fold(verdicts) -> str:
    """The overall verdict: FAIL if any primitive failed, else UNAVAILABLE if any could not
    run, else PASS."""
    verdicts = list(verdicts)
    if FAIL in verdicts:
        return FAIL
    if UNAVAILABLE in verdicts:
        return UNAVAILABLE
    return PASS


def child_environment(scratch: Path, parent=None) -> dict:
    """The environment every child runs with (AC6), from `parent` (os.environ by default)."""
    parent = os.environ if parent is None else parent
    env = {k: v for k, v in parent.items()
           if not k.startswith(ENV_DROP_PREFIXES) and k not in ENV_DROP}
    env.update(PYTHONOPTIMIZE="0", PYTHONDONTWRITEBYTECODE="1",
               TROPO_TELEMETRY_ROOT=str(Path(scratch) / "telemetry"), TROPO_ORIGIN="test")
    return env


def copy_studio(studio: Path, copy: Path) -> list:
    """shutil.copytree with symlinks=True (links copied as links, never followed, so a dangling
    one copies as it is), ignoring .git and every node_modules. Then every symlink in the copy
    whose resolved target lies outside the copy is removed and returned as a named omission.
    Raises what copytree raises: the caller reads that as copy-refused."""
    shutil.copytree(str(studio), str(copy), symlinks=True,
                    ignore=shutil.ignore_patterns(*COPY_IGNORE))
    root = os.path.realpath(str(copy))
    omissions = []
    for dirpath, dirnames, filenames in os.walk(str(copy)):
        for name in sorted(dirnames + filenames):
            path = os.path.join(dirpath, name)
            if not os.path.islink(path):
                continue
            target = os.path.realpath(path)
            if target == root or target.startswith(root + os.sep):
                continue
            link = os.readlink(path)
            os.unlink(path)
            omissions.append({"path": os.path.relpath(path, str(copy)).replace(os.sep, "/"),
                              "link": link,
                              "why": "a symlink whose target lies outside the copy; removed, "
                                     "never followed"})
            if name in dirnames:
                dirnames.remove(name)
    return omissions


def unified_actors(copy: Path) -> list:
    """The copy's vault/agents/*.md that carry both `agent:` and a `party_uid:` holding a
    governed uid (lib/governed_path, the shape's one home: 8 or 12 hex, as
    tropo-check-events.resolve_identity accepts), as slugs. A `party_uid: null` carries none."""
    found = []
    agents = Path(copy) / "vault" / "agents"
    for path in sorted(agents.glob("*.md")) if agents.is_dir() else []:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        slug, party = _UNIFIED_AGENT.search(text), _UNIFIED_PARTY.search(text)
        if slug and party and is_governed_uid_shape(party.group(1).strip("'\"")):
            found.append(slug.group(1).strip().strip("'\""))
    return found


#: The signals that stop a run: the release gate's timeout sends SIGTERM to the diagnostic's
#: process group, an operator sends SIGINT. Either is honoured once (Interrupted).
INTERRUPT_SIGNALS = (signal.SIGTERM, signal.SIGINT)


class Interrupted(BaseException):
    """SIGTERM or SIGINT reached the diagnostic while it ran. A BaseException, as
    KeyboardInterrupt is, so that no `except Exception` on the way swallows it."""

    def __init__(self, signum):
        self.signal = signal.Signals(signum).name
        super().__init__(self.signal)


def _on_interrupt(signum, _frame):
    """The handler diagnose() installs. After the first signal the others are ignored, so the
    clean-up finishes: the running primitive's group killed, the scratch copy removed, the
    receipt written and the UNAVAILABLE exit returned."""
    for each in INTERRUPT_SIGNALS:
        signal.signal(each, signal.SIG_IGN)
    raise Interrupted(signum)


def _kill_group(proc) -> None:
    """SIGKILL to a child's whole process group (it was started in its own session), then reap
    it without waiting on a pipe something else may still hold."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.communicate(timeout=10)
    except (subprocess.TimeoutExpired, ValueError, OSError):
        pass


class _Context:
    """One run's copy, environment, timeouts and the children it ran."""

    def __init__(self, copy: Path, env: dict, timeouts: dict):
        self.copy, self.env, self.timeouts = Path(copy), env, timeouts
        self.list_uid = None

    def run(self, script: str, args, primitive: str, label: str = "") -> dict:
        argv = [sys.executable, "-B", f"vault/tools/{script}", *[str(a) for a in args]]
        record = {"label": label or script, "argv": argv, "exit": None, "timed_out": False,
                  "absent": False, "seconds": 0.0, "stdout": "", "stderr": "",
                  "stdout_sha256": _sha(""), "stderr_sha256": _sha("")}
        if not (self.copy / "vault" / "tools" / script).is_file():
            record["absent"] = True
            return record
        timeout = self.timeouts.get(primitive, DEFAULT_TIMEOUT)
        started = time.monotonic()
        proc = subprocess.Popen(argv, cwd=str(self.copy), env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                                encoding="utf-8", errors="replace", start_new_session=True)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)   # the whole process group, not one pid
            except (ProcessLookupError, PermissionError):
                pass
            out, err = proc.communicate()
            record["timed_out"] = True
        except BaseException:
            # Interrupted (SIGTERM or SIGINT on the diagnostic): the child runs in its own
            # session, so no signal sent to the diagnostic reaches it and nothing else would ever
            # stop it. Kill its whole group, reap it, and let the interruption go on.
            _kill_group(proc)
            raise
        else:
            record["exit"] = proc.returncode
        record.update(seconds=round(time.monotonic() - started, 3), stdout=out or "",
                      stderr=err or "", stdout_sha256=_sha(out or ""),
                      stderr_sha256=_sha(err or ""))
        return record


def _result(pid, verdict, reason, detail, runs, **extra) -> dict:
    out = {"id": pid, "verdict": verdict, "reason": reason, "detail": detail, "runs": runs,
           "info": []}
    out.update(extra)
    return out


def _cannot_run(pid, record, runs):
    """UNAVAILABLE for a child that did not give an answer, or None when it did."""
    if record["absent"]:
        return _result(pid, UNAVAILABLE, "instrument-absent",
                       f"{record['argv'][2]} is not in the copy", runs)
    if record["timed_out"]:
        return _result(pid, UNAVAILABLE, "timeout",
                       f"{record['label']} ran past its timeout and its process group was killed",
                       runs)
    return None


def _json_object(text: str):
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _after_a(pid, a) -> dict:
    """B and C need A's list: when A did not pass they are UNAVAILABLE. When A could not run
    they carry A's reason; when A failed there is no reason code for it, so the reason is null
    and the detail says why."""
    reason = a["reason"] if a["verdict"] == UNAVAILABLE else None
    return _result(pid, UNAVAILABLE, reason,
                   f"A is {a['verdict']}, so there is no list for this exercise to read", [],
                   blocked_by="A")


def exercise_a(ctx: _Context, actor: str, owner: str) -> dict:
    """The battery's eight commands; the list uid read from new's own '[DONE] list <uid>' line."""
    uid = None
    runs = []
    commands = (
        ("new", lambda u: ["new", "--title", LIST_TITLE, "--as", owner, "--author", actor,
                           "--kind", "working"]),
        ("add", lambda u: ["add", u, "--item-id", "probe-done", "--text", "Upgrade test row",
                           "--as", actor]),
        ("done", lambda u: ["done", u, "probe-done", "--as", actor, "--reason",
                            "Upgrade exercise completed"]),
        ("show", lambda u: ["show", u]),
        ("drop", lambda u: ["drop", u, "probe-done", "--as", actor, "--reason",
                            "End scratch row exercise"]),
        ("show", lambda u: ["show", u]),
        ("add --record", lambda u: ["add", u, "--item-id", "probe-open", "--record", u, "--text",
                                    "Open recovery probe; this row references its scratch list",
                                    "--as", actor]),
        ("render", lambda u: ["render", u]),
    )
    for label, argv in commands:
        record = ctx.run("tropo-list.py", argv(uid), "A", label)
        runs.append(record)
        unable = _cannot_run("A", record, runs)
        if unable:
            return unable
        if record["exit"] != 0:
            meaning = " (3: the row was written and its event NOT recorded)" if record["exit"] == 3 else ""
            return _result("A", FAIL, None, f"`{label}` exited {record['exit']}{meaning}", runs)
        if label == "new":
            first = (record["stdout"].splitlines() or [""])[0]
            match = _DONE_LIST.match(first)
            if not match:
                return _result("A", FAIL, None,
                               "`new` exited 0 but printed no '[DONE] list <uid>' line", runs)
            uid = match.group(1)
    ctx.list_uid = uid
    return _result("A", PASS, None, f"all eight commands exited 0; list {uid}", runs)


def exercise_b(ctx: _Context, a: dict) -> dict:
    if a["verdict"] != PASS:
        return _after_a("B", a)
    uid = ctx.list_uid
    record = ctx.run("tropo-query-events.py", ["--work", uid, "--limit", "100"], "B")
    runs = [record]
    unable = _cannot_run("B", record, runs)
    if unable:
        return unable
    if record["exit"] != 0:
        return _result("B", FAIL, None, f"exited {record['exit']}", runs)
    try:
        events = json.loads(record["stdout"])
    except ValueError:
        return _result("B", FAIL, None, "stdout is not JSON", runs)
    if not isinstance(events, list):
        return _result("B", FAIL, None, "stdout is not a JSON array", runs)
    if not events:
        return _result("B", FAIL, None, "an empty array on this seeded run", runs)
    match = next((e for e in events if isinstance(e, dict) and isinstance(e.get("data"), dict)
                  and e["data"].get("work") == uid), None)
    if match is None:
        return _result("B", FAIL, None, f"{len(events)} event(s), none whose data.work is the "
                                        f"list's uid", runs)
    return _result("B", PASS, None, f"{len(events)} event(s); one about the list", runs,
                   matched_event=match.get("id") or match.get("event_uid"))


def _c_mismatches(case: str, doc: dict, uid: str, owner: str) -> list:
    """The battery's own expectations for one C run (f015528c8005, exercise C)."""
    out = []
    wp = doc.get("working_position") if isinstance(doc.get("working_position"), dict) else {}
    if case == "found":
        if wp.get("outcome") != "found" or wp.get("uid") != uid:
            out.append(f"found: outcome {wp.get('outcome')!r} uid {wp.get('uid')!r}, "
                       f"expected found and the list's uid")
        if wp.get("open_count") != 1:
            out.append(f"found: open_count {wp.get('open_count')!r}, expected 1")
        items = wp.get("items") if isinstance(wp.get("items"), list) else []
        row = items[0] if items and isinstance(items[0], dict) else {}
        if len(items) != 1:
            out.append(f"found: {len(items)} item(s), expected one")
        if row.get("item_id") != "probe-open":
            out.append(f"found: item {row.get('item_id')!r}, expected probe-open")
        if row.get("item_record") != uid:
            out.append(f"found: item_record {row.get('item_record')!r}, expected the list's uid")
        if row.get("basis_state") != "unconfirmed":
            out.append(f"found: basis_state {row.get('basis_state')!r}, expected unconfirmed")
        provenance = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
        if provenance.get("state") != "recorded":
            out.append(f"found: provenance state {provenance.get('state')!r}, expected recorded")
        if not (provenance.get("event") and provenance.get("change_id")):
            out.append("found: provenance carries no event and change_id")
    elif wp.get("outcome") != case:
        out.append(f"{case}: outcome {wp.get('outcome')!r}, expected {case}")
    bound = doc.get("bound_drained") if isinstance(doc.get("bound_drained"), dict) else {}
    if bound.get("cap") is None or bound.get("printed") != bound.get("cap"):
        out.append(f"{case}: printed {bound.get('printed')!r}, expected DRAINED_PRINT_CAP "
                   f"({bound.get('cap')!r})")
    if bound.get("withheld") != {"history": 1, "overflow": 1}:
        out.append(f"{case}: withheld {bound.get('withheld')!r}, expected history 1 and overflow 1")
    return out


def exercise_c(ctx: _Context, a: dict, owner: str) -> dict:
    """The adapter, three times: found, absent, and unreadable after one line 'not-json' is
    appended to the copy's list file, whose bytes are restored in a finally."""
    if a["verdict"] != PASS:
        return _after_a("C", a)
    uid = ctx.list_uid
    probe = lambda agent, label: ctx.run(  # noqa: E731
        "tropo-compact-continue.py", ["--probe-recovery-readers", "--agent", agent, "--json"],
        "C", label)
    runs = [probe(owner, "found")]
    first = runs[0]
    unable = _cannot_run("C", first, runs)
    if unable:
        return unable
    if first["exit"] == 2 and _json_object(first["stdout"]) is None:
        return _result("C", UNAVAILABLE, "instrument-absent",
                       "the adapter flag --probe-recovery-readers is absent (exit 2, no JSON)",
                       runs)
    runs.append(probe(owner + "-absent", "absent"))
    data = ctx.copy / "vault" / "lists" / f"{uid}.jsonl"
    try:
        saved = data.read_bytes()
    except OSError as exc:
        return _result("C", FAIL, None, f"the list's data file vault/lists/{uid}.jsonl does not "
                                        f"read: {type(exc).__name__}", runs)
    try:
        data.write_bytes(saved + b"not-json\n")
        runs.append(probe(owner, "unreadable"))
    finally:
        data.write_bytes(saved)
    mismatches, timed_out = [], []
    for record in runs:
        if record["timed_out"]:
            timed_out.append(record["label"])
            continue
        doc = _json_object(record["stdout"])
        if record["exit"] != 0 or doc is None:
            mismatches.append(f"{record['label']}: exit {record['exit']}"
                              + ("" if doc is not None else ", stdout is not one JSON object"))
            continue
        mismatches.extend(_c_mismatches(record["label"], doc, uid, owner))
    if mismatches:
        return _result("C", FAIL, None, "; ".join(mismatches), runs)
    if timed_out:
        return _result("C", UNAVAILABLE, "timeout",
                       f"{', '.join(timed_out)} ran past the timeout", runs)
    return _result("C", PASS, None, "found, absent and unreadable as the battery writes them; "
                                    "bounded counts history 1, overflow 1", runs)


def preflight(ctx: _Context) -> dict:
    record = ctx.run("tropo-preflight.py", ["--json"], "PREFLIGHT")
    runs = [record]
    unable = _cannot_run("PREFLIGHT", record, runs)
    if unable:
        return unable
    if record["exit"] == 0:
        return _result("PREFLIGHT", PASS, None, "exit 0: ready", runs)
    return _result("PREFLIGHT", FAIL, None, f"exit {record['exit']}: not ready", runs)


TRIGGER_CHECK = "compact-continue-trigger"
NAMED_FAILURES = 20  # how many the detail spells out; all of them are classified first
_RECORD_KINDS = ("finding", "summary")


def _records(doc) -> list | None:
    """The instrument's failing-finding records, or None unless they are complete and well formed: one printed record
    for every failure it counted. Anything less proves nothing, so nothing is excused (Argus A228)."""
    found = doc.get("failures")
    if not isinstance(found, list):
        return None
    for record in found:
        if not (isinstance(record, dict) and isinstance(record.get("check"), str) and record.get("kind") in _RECORD_KINDS
                and isinstance(record.get("message"), str) and isinstance(record.get("cause"), str)
                and isinstance(record.get("owner_file"), bool)
                and (record.get("path") is None or isinstance(record.get("path"), str))):
            return None
        if record["kind"] == "summary" and type(record.get("count")) is not int:
            return None
    printed = sum(1 for record in found if record.get("printed", True))
    return found if printed == doc.get("validator_failed") else None


def _owner_drift(copy: Path, record: dict):
    """("due" | "review", why) when this finding is drift of the trigger line in a readable owner file that no update
    writes; None for everything else. A link is never followed to qualify: it proves no drift."""
    path = record.get("path")
    if not (record["check"] == TRIGGER_CHECK and record["owner_file"] and record["cause"] == "trigger-line-differs"
            and path and not Path(path).is_absolute() and ".." not in Path(path).parts):
        return None
    if root_guidance.is_linked(copy, path):
        return None
    try:
        text = (Path(copy) / path).read_text(encoding="utf-8")
        if path.endswith(".json"):
            json.loads(text)
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    why = root_guidance._trigger_disposition(copy, path)
    return ("due" if why == root_guidance.OUTDATED_TRIGGER else "review", why)


def _name_failure(failing: dict, record: dict) -> None:
    """One entry for each check and path, keeping everything said about it. A finding with no path is told apart by
    what it said."""
    key = (record["check"], record["path"] or record["message"])
    entry = failing.setdefault(key, {"check": record["check"], "path": record["path"], "messages": []})
    if record["message"] not in entry["messages"]:
        entry["messages"].append(record["message"])


def _named(entry: dict) -> str:
    said = entry["messages"][0].split("] ", 1)[-1][:160]
    if entry["path"]:
        return f"{entry['path']} [{entry['check']}]"
    return said if entry["check"] == "unclassified" else f"[{entry['check']}] {said}"


def _red_substrate(copy: Path, doc: dict, counts: str, runs: list) -> dict:
    """A red health check fails the upgrade unless every failing finding is proved owner drift and the trigger check's
    own count agrees with what it reported (f0153df2cda2). Every record is classified before anything is shortened."""
    records = _records(doc)
    if records is None:
        return _result("SUBSTRATE", FAIL, None, f"RED: {counts}; the failing checks were not reported completely, "
                       "so nothing is excused", runs, owner_edits=[], manual_review=[])
    drift, failing, summaries, reported = {}, {}, [], 0
    for record in records:
        if record["kind"] == "summary":
            summaries.append(record)
            continue
        reported += record["check"] == TRIGGER_CHECK
        found = _owner_drift(copy, record)
        if found:
            drift[record["path"]] = found
        else:
            _name_failure(failing, record)
    counted = [record["count"] for record in summaries if record["check"] == TRIGGER_CHECK]
    adds_up = counted == ([reported] if reported or counted else [])
    # A count line is not a failing check of its own: it is named only when nothing else here explains it.
    explained = {entry["check"] for entry in failing.values()} | ({TRIGGER_CHECK} if drift else set())
    for record in summaries:
        if record["check"] not in explained:
            _name_failure(failing, record)
    due = [{"path": path, "why": why} for path, (bucket, why) in sorted(drift.items()) if bucket == "due"]
    review = [{"path": path, "why": why} for path, (bucket, why) in sorted(drift.items()) if bucket == "review"]
    waiting = "; ".join(part for part in (
        "owner edits waiting: " + ", ".join(e["path"] for e in due) if due else "",
        "manual review: " + ", ".join(f"{e['path']} ({e['why']})" for e in review) if review else "") if part)
    why_not = []
    if failing:
        named = [_named(entry) for entry in failing.values()]
        more = f"; and {len(named) - NAMED_FAILURES} more" if len(named) > NAMED_FAILURES else ""
        why_not.append(f"{len(named)} failing: " + "; ".join(named[:NAMED_FAILURES]) + more)
    if not adds_up:
        why_not.append(f"the trigger check's counts do not add up ({counted} counted, {reported} reported)")
    if not failing and not drift:
        why_not.append("no failing check was reported, so nothing is excused")
    if why_not:
        detail = f"RED: {counts}; " + "; ".join(why_not) + (f"; also {waiting}" if waiting else "")
        return _result("SUBSTRATE", FAIL, None, detail, runs, owner_edits=due, manual_review=review,
                       failing=list(failing.values()))
    return _result("SUBSTRATE", PASS, None, f"PASS, with {waiting}; {counts}", runs,
                   owner_edits=due, manual_review=review)


def substrate(ctx: _Context) -> dict:
    record = ctx.run("tropo-test.py", ["--json", "--no-auto-init"], "SUBSTRATE")
    runs = [record]
    unable = _cannot_run("SUBSTRATE", record, runs)
    if unable:
        return unable
    if record["exit"] == 6:
        return _result("SUBSTRATE", UNAVAILABLE, "instrument-absent",
                       "tropo-test refused --json --no-auto-init (exit 6, usage)", runs)
    doc = _json_object(record["stdout"].strip())
    if doc is not None and doc.get("status") == "not-initialized":
        return _result("SUBSTRATE", UNAVAILABLE, "not-initialized",
                       "tropo-test: NOT INITIALIZED, no health verdict (the copy has no index; "
                       "the diagnostic never builds one)", runs)
    verdict = str(doc.get("verdict") or "").lower() if doc is not None else ""
    counts = (f"{doc.get('validator_passed')} passed, {doc.get('validator_failed')} failed, "
              f"{doc.get('validator_warnings')} warnings") if doc is not None else ""
    if verdict == "green":
        return _result("SUBSTRATE", PASS, None, f"GREEN: {counts}", runs)
    if verdict == "yellow":
        out = _result("SUBSTRATE", PASS, None, f"YELLOW: {counts}", runs,
                      warnings=doc.get("validator_warnings"))
        out["info"].append(f"SUBSTRATE: YELLOW, {doc.get('validator_warnings')} validator "
                           f"warning(s), carried")
        return out
    if verdict == "red":
        return _red_substrate(ctx.copy, doc, counts, runs)
    named = _SUBSTRATE_EXITS.get(record["exit"], "no verdict in its JSON")
    return _result("SUBSTRATE", UNAVAILABLE, None,
                   f"tropo-test exit {record['exit']}: {named}", runs)


def imports(ctx: _Context) -> dict:
    record = ctx.run("tropo-scan-import-state.py", ["--json"], "IMPORTS")
    runs = [record]
    unable = _cannot_run("IMPORTS", record, runs)
    if unable:
        return unable
    if record["exit"] != 0:
        return _result("IMPORTS", FAIL, None, f"exited {record['exit']}", runs)
    doc = _json_object(record["stdout"])
    if doc is None:
        return _result("IMPORTS", FAIL, None, "stdout is not one JSON object", runs)
    out = _result("IMPORTS", PASS, None, "the scan's JSON parses", runs)
    if doc.get("anomaly_detected") is True:
        out["info"].append("IMPORTS: anomaly_detected true (a warning, never a verdict: an "
                           "anomaly is judgment-shaped)")
    return out


def _setup(ctx: _Context, actor_arg) -> tuple:
    """(setup record, actor or None, unavailable reason or None) per Run order step 3."""
    setup = {"actor": {}, "probe_owner": {"name": PROBE_OWNER}}
    if actor_arg:
        actor, source = actor_arg, "--as"
    else:
        candidates = unified_actors(ctx.copy)
        source = "the copy's only unified entry with agent: and party_uid:"
        if len(candidates) != 1:
            setup["actor"] = {"name": None, "source": source, "candidates": candidates,
                              "resolved": False,
                              "why": f"{len(candidates)} unified entries carry agent: and "
                                     f"party_uid:; name the actor with --as <slug>"}
            return setup, None, "actor-unresolved"
        actor = candidates[0]
    check = ctx.run("tropo-check-events.py", ["--as", actor, "--count-only"], "ACTOR", "actor check")
    resolved = check["exit"] == 0
    setup["actor"] = {"name": actor, "source": source, "check": check, "resolved": resolved}
    if not resolved:
        setup["actor"]["why"] = ("tropo-check-events.py --as <actor> --count-only "
                                 + ("timed out" if check["timed_out"] else
                                    "is absent" if check["absent"] else f"exited {check['exit']}"))
        return setup, actor, "actor-unresolved"
    owner = ctx.run("tropo-compact-continue.py",
                    ["--probe-recovery-readers", "--agent", PROBE_OWNER, "--json"],
                    "PROBE_OWNER", "probe owner check")
    doc = _json_object(owner["stdout"])
    outcome = ((doc or {}).get("working_position") or {}).get("outcome") if doc else None
    if outcome == "absent":
        state = "free"
    elif outcome in ("found", "unreadable"):
        state = "occupied"
    else:
        state = "unconfirmed"
    setup["probe_owner"].update(check=owner, state=state)
    if state == "occupied":
        return setup, actor, "probe-owner-occupied"
    return setup, actor, None


def _studio_version(studio: Path) -> dict:
    """Read only: .tropo/version.md, the image manifest's sha256, the last history row."""
    out = {"version_md": None, "image_manifest_sha256": None, "last_update_history_row": None}
    try:
        out["version_md"] = (studio / ".tropo" / "version.md").read_text(
            encoding="utf-8", errors="replace").strip()[:200]
    except OSError:
        pass
    out["image_manifest_sha256"] = _file_sha(studio / "tropo-image-manifest.json")
    try:
        rows = [ln for ln in (studio / "vault" / "updates" / "update-history.jsonl").read_text(
            encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    except OSError:
        rows = []
    if rows:
        try:
            out["last_update_history_row"] = json.loads(rows[-1])
        except ValueError:
            out["last_update_history_row"] = {"unparsed": rows[-1][:500]}
    return out


def _hash_file(path: str) -> dict:
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
            size += len(chunk)
    return {"sha256": digest.hexdigest(), "size": size}


def _left_out(name: str, rel: str, directory: bool) -> bool:
    """What the live inventory does not cover: every .git and every node_modules (COPY_IGNORE),
    and every path lib/tool_log.is_observational accepts (Rule 16), a folder by its prefix."""
    if name in COPY_IGNORE:
        return True
    return tool_log.is_observational(rel + "/" if directory else rel)


def take_inventory(studio: Path) -> dict:
    """AC2's live inventory: Studio-relative path -> {"sha256", "size"} for a regular file, or
    {"link": text} for a symlink, which is never followed. What _left_out names is left out. A
    file that cannot be read is named as unreadable, never skipped."""
    root = str(studio)
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        kept = []
        for name in dirnames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if _left_out(name, rel, directory=True):
                continue
            if os.path.islink(path):
                files[rel] = {"link": os.readlink(path)}
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if _left_out(name, rel, directory=False):
                continue
            if os.path.islink(path):
                files[rel] = {"link": os.readlink(path)}
                continue
            if not os.path.isfile(path):
                continue
            try:
                files[rel] = _hash_file(path)
            except OSError as exc:
                files[rel] = {"unreadable": type(exc).__name__}
    return files


def inventory_digest(files: dict) -> str:
    """One sha256 over the sorted per-file entries."""
    digest = hashlib.sha256()
    for rel in sorted(files):
        digest.update(f"{rel}\0{json.dumps(files[rel], sort_keys=True)}\n".encode("utf-8"))
    return digest.hexdigest()


def actor_party_uid(studio: Path, actor):
    """The resolved actor's party uid from the live Studio's unified entries (vault/agents/*.md,
    the files tropo-check-events.resolve_identity reads first), or None when none carries one."""
    if not actor:
        return None
    agents = Path(studio) / "vault" / "agents"
    for path in sorted(agents.glob("*.md")) if agents.is_dir() else []:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        slug, party = _UNIFIED_AGENT.search(text), _UNIFIED_PARTY.search(text)
        if slug and slug.group(1).strip().strip("'\"").lower() == str(actor).strip().lower():
            value = party.group(1).strip("'\"") if party else ""
            return value if is_governed_uid_shape(value) else None
    return None


def own_stream(studio: Path, party) -> tuple:
    """(the diagnostic's own event stream, Studio-relative, or None; why). Named by
    lib/event_identity.derive_writer_instance_uid for the actor's party uid, which is asked only
    when this Studio already has its writer instance id, so naming the stream creates nothing."""
    if not party:
        return None, "no resolved actor, so the diagnostic cannot tell its own stream from a sibling's"
    if clone_instance.read_clone_instance_uid(studio) is None:
        return None, ("this Studio has no writer instance id, so no stream in it is this machine's "
                      "and an append can only be a sibling's")
    writer = event_identity.derive_writer_instance_uid(studio, party)
    return (event_identity.stream_path(studio, writer).relative_to(studio).as_posix(),
            f"lib/event_identity.derive_writer_instance_uid for party {party}")


def _append_only(studio: Path, rel: str, before, after) -> bool:
    """True when the after bytes begin with the before bytes (a new file: an empty before)."""
    if not after or "sha256" not in after:
        return False
    if before is None:
        return True
    if "sha256" not in before or before["size"] > after["size"]:
        return False
    try:
        with open(Path(studio) / rel, "rb") as handle:
            head = handle.read(before["size"])
    except OSError:
        return False
    return hashlib.sha256(head).hexdigest() == before["sha256"]


def compare_inventories(studio: Path, before: dict, after: dict, party) -> dict:
    """The AC2 verdict: every non-observational path that differs is a FAIL naming it, except an
    append-only growth of a stream that is not the diagnostic's own (INFO); with no resolved
    actor any stream append is UNAVAILABLE, actor-unresolved."""
    own, own_why = own_stream(studio, party)
    changed, appends, windows = [], [], []
    for rel in sorted(set(before) | set(after)):
        old, new = before.get(rel), after.get(rel)
        if old == new:
            continue
        kind = "added" if old is None else "removed" if new is None else "changed"
        entry = {"path": rel, "change": kind, "before": old, "after": new}
        if rel in WINDOW_FILES and kind == "changed" and "sha256" in old and "sha256" in new:
            entry.update(verdict=PASS, reason=None, why="Obsidian's window state changed (INFO)")
            windows.append(rel)
            changed.append(entry)
            continue
        if rel.startswith(STREAMS_PREFIX) and rel.endswith(".jsonl") and _append_only(studio, rel, old, new):
            if party is None:
                entry.update(verdict=UNAVAILABLE, reason="actor-unresolved",
                             why="a stream grew and no actor resolved, so whose append it is cannot be told")
            elif rel == own:
                entry.update(verdict=FAIL, reason=None, why="the diagnostic's own stream grew in the live Studio")
            else:
                entry.update(verdict=PASS, reason=None, why="a sibling's append-only growth (INFO)")
                appends.append({"path": rel, "bytes_before": (old or {}).get("size", 0),
                                "bytes_after": new["size"]})
        else:
            entry.update(verdict=FAIL, reason=None, why=f"{kind} in the live Studio")
        changed.append(entry)
    verdict = fold(e["verdict"] for e in changed)
    if verdict == FAIL:
        named = [e["path"] for e in changed if e["verdict"] == FAIL]
        reason, detail = None, f"changed in the live Studio: {', '.join(named[:20])}"
    elif verdict == UNAVAILABLE:
        named = [e["path"] for e in changed if e["verdict"] == UNAVAILABLE]
        reason, detail = "actor-unresolved", f"stream appends with no resolved actor: {', '.join(named)}"
    else:
        reason = None
        detail = (f"unchanged but {len(appends)} sibling stream append(s)" if appends else "unchanged")
    return {"verdict": verdict, "reason": reason, "detail": detail, "changed": changed,
            "info_stream_appends": appends, "info_window_files": windows, "own_stream": own,
            "own_stream_why": own_why}


def diagnose(studio, *, actor=None, tool_path=None, timeouts=None, parent_env=None) -> dict:
    """Inventory the live `studio`, copy it to scratch, run the six primitives there, inventory
    the live Studio again, and return the receipt. The scratch root is removed in a finally.

    While it runs, SIGTERM and SIGINT are handled (once): the primitive running is killed by its
    process group (it runs in its own session, so nothing else would stop it), the scratch copy is
    removed, and the receipt says `interrupted` and reads UNAVAILABLE (exit 3). The release gate's
    timeout sends SIGTERM to the diagnostic's group; the gate reads that run as could-not-run."""
    previous = {}
    for signum in INTERRUPT_SIGNALS:
        try:
            previous[signum] = signal.signal(signum, _on_interrupt)
        except ValueError:      # not the main thread: no handler, as before this was added
            pass
    try:
        return _diagnose(studio, actor=actor, tool_path=tool_path, timeouts=timeouts,
                         parent_env=parent_env)
    except Interrupted as stop:
        # Before the copy existed (the first inventory) or after the scratch was removed.
        return _interrupted_before_any_run(studio, tool_path, stop)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


#: The phases in run order: an interruption happened during the one after the last recorded.
_PHASE_ORDER = ["inventory-before", "copy", "setup"] + [p["id"] for p in REGISTRY] + ["inventory-after"]


def _running_phase(phases) -> str:
    done = [p["phase"] for p in phases]
    for name in _PHASE_ORDER:
        if name not in done:
            return name
    return "cleanup"


def _interrupted_inventory(before) -> dict:
    """The receipt's inventory when a run was interrupted: the second pass was never taken."""
    # Spelled apart from _diagnose's own lines on purpose: the controls driver anchors on those
    # lines' text, and an anchor must place exactly once.
    return {"scope": INVENTORY_SCOPE, "excluded_names": [*COPY_IGNORE],
            "excluded_observational_paths": [*tool_log.OBSERVATIONAL_PATHS],
            "before_sha256": inventory_digest(before) if before is not None else None,
            "after_sha256": None, "file_count_before": len(before) if before is not None else None,
            "file_count_after": None, "actor_party_uid": None, "verdict": None, "reason": None,
            "detail": "not taken: the diagnostic was interrupted", "changed": [],
            "info_stream_appends": [], "info_window_files": [], "own_stream": None, "own_stream_why": None}


def _interrupted_primitives(primitives, signal_name: str, during: str) -> list:
    """Every primitive the run did not finish, UNAVAILABLE and named, after the ones it did."""
    done = {p["id"] for p in primitives}
    out = list(primitives)
    for p in REGISTRY:
        if p["id"] in done:
            continue
        detail = (f"interrupted by {signal_name} while it ran; its process group was killed"
                  if p["id"] == during else
                  f"not run: the diagnostic was interrupted by {signal_name} during {during}")
        out.append(_result(p["id"], UNAVAILABLE, None, detail, []))
    for primitive in out:
        primitive.setdefault("seconds", round(sum(r["seconds"] for r in primitive["runs"]), 3))
    return out


def _interrupted_before_any_run(studio, tool_path, stop) -> dict:
    studio = Path(studio).resolve()
    receipt = {"schema": SCHEMA, "studio": str(studio), "started_at": _now(),
               "tool": {"path": str(tool_path) if tool_path else None,
                        "sha256": _file_sha(tool_path) if tool_path else None,
                        "lib_sha256": _file_sha(Path(__file__))},
               "registry": [p["id"] for p in REGISTRY], "volatile": list(VOLATILE),
               "boundary": BOUNDARY, "phases": [], "info": [], "scratch_root": None,
               "scratch_removed": True,
               "interrupted": {"signal": stop.signal, "during": "inventory-before"},
               "inventory": _interrupted_inventory(None),
               "primitives": _interrupted_primitives([], stop.signal, "inventory-before"),
               "verdict": UNAVAILABLE, "exit": EXIT[UNAVAILABLE], "finished_at": _now(),
               "seconds": 0.0}
    return receipt


def _diagnose(studio, *, actor=None, tool_path=None, timeouts=None, parent_env=None) -> dict:
    """diagnose()'s run, with the interruption handled where the scratch copy exists."""
    studio = Path(studio).resolve()
    limits = dict(TIMEOUTS)
    limits.update(timeouts or {})
    started_clock = time.monotonic()
    phases = []

    def timed(name, started):
        phases.append({"phase": name, "seconds": round(time.monotonic() - started, 3)})

    receipt = {
        "schema": SCHEMA, "studio": str(studio), "started_at": _now(),
        "tool": {"path": str(tool_path) if tool_path else None,
                 "sha256": _file_sha(tool_path) if tool_path else None,
                 "lib_sha256": _file_sha(Path(__file__))},
        "studio_version": _studio_version(studio),
        "registry": [p["id"] for p in REGISTRY],
        "volatile": list(VOLATILE),
        "boundary": BOUNDARY,
        "phases": phases,
        "info": [],
    }
    mark = time.monotonic()
    before = take_inventory(studio)
    timed("inventory-before", mark)
    scratch = Path(tempfile.mkdtemp(prefix="tropo-post-upgrade-diagnostic-")).resolve()
    receipt["scratch_root"] = str(scratch)
    primitives, party = [], None
    try:
        copy = scratch / "studio"
        (scratch / "telemetry").mkdir()
        env = child_environment(scratch, parent_env)
        receipt["environment"] = {
            "python": sys.executable, "dropped_prefixes": list(ENV_DROP_PREFIXES),
            "dropped": list(ENV_DROP),
            "set": {k: env[k] for k in ("PYTHONOPTIMIZE", "PYTHONDONTWRITEBYTECODE",
                                        "TROPO_TELEMETRY_ROOT", "TROPO_ORIGIN")},
            "timeouts": {p["id"]: limits.get(p["id"], DEFAULT_TIMEOUT) for p in REGISTRY}}
        mark = time.monotonic()
        try:
            omissions = copy_studio(studio, copy)
        except (shutil.Error, OSError) as exc:
            errors = exc.args[0] if isinstance(exc, shutil.Error) and exc.args else [str(exc)]
            named = [" -> ".join(str(part) for part in e) if isinstance(e, (tuple, list)) else str(e)
                     for e in (errors if isinstance(errors, list) else [errors])]
            receipt["copy"] = {"status": "refused", "omissions": [], "errors": named[:20],
                               "error_count": len(named),
                               "seconds": round(time.monotonic() - mark, 3)}
            timed("copy", mark)
            primitives = [_result(p["id"], UNAVAILABLE, "copy-refused",
                                  "the Studio could not be copied, so nothing ran", [])
                          for p in REGISTRY]
            receipt["instruments"] = None
            receipt["setup"] = None
            receipt["list_uid"] = None
        else:
            receipt["copy"] = {"status": "made", "omissions": omissions,
                               "seconds": round(time.monotonic() - mark, 3)}
            timed("copy", mark)
            ctx = _Context(copy, env, limits)
            receipt["instruments"] = {
                s: _file_sha(copy / "vault" / "tools" / s)
                for s in sorted({p["script"] for p in REGISTRY + SETUP})}
            mark = time.monotonic()
            setup, chosen, blocked = _setup(ctx, actor)
            timed("setup", mark)
            receipt["setup"] = setup
            if setup["actor"].get("resolved"):
                party = actor_party_uid(studio, chosen)
            mark = time.monotonic()
            if blocked:
                a = _result("A", UNAVAILABLE, blocked,
                            setup["actor"].get("why") if blocked == "actor-unresolved"
                            else f"{PROBE_OWNER} already owns a working list in the copy", [])
            else:
                a = exercise_a(ctx, chosen, PROBE_OWNER)
            timed("A", mark)
            primitives = [a]
            for pid, run_it in (("B", lambda: exercise_b(ctx, a)),
                                ("C", lambda: exercise_c(ctx, a, PROBE_OWNER)),
                                ("PREFLIGHT", lambda: preflight(ctx)),
                                ("SUBSTRATE", lambda: substrate(ctx)),
                                ("IMPORTS", lambda: imports(ctx))):
                mark = time.monotonic()
                primitives.append(run_it())
                timed(pid, mark)
            receipt["list_uid"] = ctx.list_uid
        for primitive in primitives:
            primitive["seconds"] = round(sum(r["seconds"] for r in primitive["runs"]), 3)
        mark = time.monotonic()
        after = take_inventory(studio)
        timed("inventory-after", mark)
        receipt["inventory"] = {
            "scope": INVENTORY_SCOPE, "excluded_names": list(COPY_IGNORE),
            "excluded_observational_paths": list(tool_log.OBSERVATIONAL_PATHS),
            "before_sha256": inventory_digest(before), "after_sha256": inventory_digest(after),
            "file_count_before": len(before), "file_count_after": len(after),
            "actor_party_uid": party,
            **compare_inventories(studio, before, after, party)}
    except Interrupted as stop:
        # The running primitive's group is already killed (_Context.run); the scratch copy goes
        # in the finally below. Name what ran, what was cut and what never started.
        during = _running_phase(phases)
        receipt["interrupted"] = {"signal": stop.signal, "during": during}
        primitives = _interrupted_primitives(primitives, stop.signal, during)
        receipt["inventory"] = _interrupted_inventory(before)
    finally:
        mark = time.monotonic()
        shutil.rmtree(str(scratch), ignore_errors=True)
        timed("cleanup", mark)
    receipt["scratch_removed"] = not scratch.exists()
    receipt["primitives"] = primitives
    for primitive in primitives:
        receipt["info"].extend(primitive["info"])
    for window in receipt["inventory"].get("info_window_files") or []:
        receipt["info"].append(f"LIVE: {window} changed during the run (Obsidian's window state; not judged)")
    for grown in receipt["inventory"].get("info_stream_appends") or []:
        receipt["info"].append(f"LIVE: {grown['path']} grew from {grown['bytes_before']} to "
                               f"{grown['bytes_after']} bytes, append only: a sibling's work, not "
                               f"the diagnostic's")
    receipt["verdict"] = fold([p["verdict"] for p in primitives] + [receipt["inventory"]["verdict"]])
    if receipt.get("interrupted"):
        receipt["verdict"] = UNAVAILABLE   # an interrupted run is no verdict on the Studio
    receipt["exit"] = EXIT[receipt["verdict"]]
    receipt["finished_at"] = _now()
    receipt["seconds"] = round(time.monotonic() - started_clock, 3)
    return receipt


def render(receipt: dict) -> str:
    """One verdict line, six primitive lines, a LIVE STUDIO line when the live inventory is not
    PASS, any INFO and OMITTED lines, and the boundary."""
    waiting = [words for key, words in (("owner_edits", "owner edits waiting"), ("manual_review", "manual review"))
               if receipt["verdict"] == PASS and any(p.get(key) for p in receipt["primitives"])]
    lines = [f"POST-UPGRADE DIAGNOSTIC: {receipt['verdict']}{', with ' + ' and '.join(waiting) if waiting else ''} "
             f"(exit {receipt['exit']})"]
    for p in receipt["primitives"]:
        why = f" [{p['reason']}]" if p.get("reason") else ""
        lines.append(f"  {p['id']:<10} {p['verdict']:<11}{why} {p.get('detail') or ''}".rstrip())
    live = receipt.get("inventory") or {}
    if live.get("verdict") not in (None, PASS):
        why = f" [{live['reason']}]" if live.get("reason") else ""
        lines.append(f"  LIVE STUDIO {live['verdict']}{why} {live.get('detail') or ''}".rstrip())
    for info in receipt.get("info") or []:
        lines.append(f"  INFO: {info}")
    for gone in (receipt.get("copy") or {}).get("omissions") or []:
        lines.append(f"  OMITTED: {gone['path']} -> {gone['link']} ({gone['why']})")
    stopped = receipt.get("interrupted")
    if stopped:
        lines.append(f"  INTERRUPTED: {stopped['signal']} during {stopped['during']}; the run did "
                     f"not finish, the scratch copy is removed")
    lines.append(f"BOUNDARY: {receipt['boundary']}")
    return "\n".join(lines)
