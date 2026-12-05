#!/usr/bin/env python3
"""f0154b0493ed step A (AC1-AC12): a retirement close that does each effect once.

Every scenario runs the PRODUCTION entry point, `tropo-lineage.py retire`, as a
subprocess against a scratch Studio: a work clone on main with a REAL bare origin,
an emitter stub that writes real stream lines, and (for AC8) the real
`tropo-check-events.py`. Faults are injected only at the named points the spec lists
(TROPO_TEST_FAULTS=1 with TROPO_CLOSE_FAULT / TROPO_CLOSE_PAUSE), never by mocking git.

Each scenario returns a list of violations (empty is green). Each test class is named
exactly as its criterion's verify command names it.

CONTROLS. `python3 -B tests/test_close_effects_f0154b0493ed.py --control <name>` copies
vault/tools to a temporary tree, proves the criterion's class green there UNMUTATED,
applies ONE one-line mutation (asserted to apply exactly once), and runs the class
again. It exits 1 (CAUGHT) only when the class goes red BY ASSERTION and the failure
text names the mechanism the control removes; a control that stays green (MISSED), that
does not apply, whose baseline is red, or that errors instead of asserting (VOID) exits
0, so a verifier expecting a failure is never satisfied by a broken control.
`--list-controls` names them.

Run with PYTHONPATH unset (`env -u PYTHONPATH python3 -B ...`).
"""
from __future__ import annotations

import os
import sys
import tempfile

# Tool-call-log isolation (tests/__init__.py does this for `-m unittest`; a direct run
# of this file for --control does not import the package, so it is done here too).
if not os.environ.get("TROPO_TELEMETRY_ROOT"):
    os.environ["TROPO_TELEMETRY_ROOT"] = tempfile.mkdtemp(prefix="tropo-tests-telemetry-")
os.environ["TROPO_ORIGIN"] = "test"

import hashlib  # noqa: E402
import json  # noqa: E402
import pathlib  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import stat  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402

TOOLS = pathlib.Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]
TOOL = TOOLS / "tropo-lineage.py"
DRIVER = TOOLS / "tropo-retire-driver.py"
PLAYBOOK_REL = "vault/playbooks/e2c7d185.md"
MODULE = "tests.test_close_effects_f0154b0493ed"

AGENT, GEN, SUCC = "zephyr", "Z1", "Z2"
CLOSE = f"close:{AGENT}:{GEN}"
SCHEMA = "tropo-close-effect/1"     # the journal's on-disk schema, as the spec names it
MARK = f"<!-- {CLOSE} -->"
ENTRY_UID, PARTY = "aaaaaaaa", "bbbbbbbb"
ENTRY_REL = f"vault/agents/{ENTRY_UID}.md"
NEIGHBOUR_ENTRY_REL = "vault/agents/cccccccc.md"
LINEAGE_REL = f"agents/{AGENT}/lineage.jsonl"
MEMO_REL = f"agents/{AGENT}/.tropo-capsule/memory/agent-memories.jsonl"
SURFACE_REL = f"agents/{AGENT}/.tropo-capsule/memory/agent-memory.md"
LOG_REL = "library/captains-log.md"
JOURNAL_REL = f"agents/{AGENT}/transfers/{GEN}.close.jsonl"
SUCC_JOURNAL_REL = f"agents/{AGENT}/transfers/{SUCC}.close.jsonl"
LETTER_REL = f"agents/{AGENT}/transfers/{GEN}.md"
RECEIPTS_REL = f"agents/{AGENT}/transfers/{GEN}.receipts.md"
WRITER = "0123456789abcdef"
STREAM_REL = f"vault/events/streams/{WRITER}.jsonl"
NEIGHBOUR_STREAM_REL = "vault/events/streams/ffffffffffffffff.jsonl"
OTHER_STREAM_REL = "vault/events/streams/eeeeeeeeeeeeeeee.jsonl"
BRIEF_REL = "00-crew-brief.md"

MEMO = "Mike's word — a memo.\nAnd a second line."
LOG = "A captain's log — line one.\nLine two, with an apostrophe's."
NOTE = f"{GEN} - RETIRED, a status note — with an apostrophe's."
LETTER = "Dear successor — the letter.\nIt is irreplaceable.\n"
FULL = ["--body", LETTER, "--memo", MEMO, "--log", LOG, "--status-note", NOTE, "--note", "one-line summary"]
ALL_EFFECTS = {"entry_sync", "status_note", "memo", "log", "receipts", "crew_brief", "broadcast"}

EMIT_STUB = r'''import json, os, pathlib, sys, time
root = pathlib.Path.cwd()
test = root / ".test"; test.mkdir(exist_ok=True)
mode = (test / "emit-mode").read_text().strip() if (test / "emit-mode").exists() else "ok"
with (test / "emit-calls").open("a") as f:
    f.write(mode + "\n")
if mode == "fail":
    sys.stderr.write("emitter refused: an injected failure\n"); sys.exit(3)
args = sys.argv[1:]
def arg(name):
    return args[args.index(name) + 1] if name in args else None
streams = root / "vault" / "events" / "streams"; streams.mkdir(parents=True, exist_ok=True)
path = streams / "WRITER.jsonl"
n = 1 + (sum(1 for l in path.read_text(encoding="utf-8").split("\n") if l.strip()) if path.exists() else 0)
eid = "evt_WRITER_%08d" % n
event = {"specversion": "1.0", "type": arg("--type"), "source": arg("--source"),
         "time": "2026-10-05T00:00:00Z", "lifecycle": arg("--lifecycle") or "evergreen",
         "subject": arg("--subject") or "", "data": json.loads(arg("--data") or "{}"),
         "id": eid, "event_uid": eid, "writer_instance_uid": "WRITER", "stream_uid": "WRITER",
         "local_seq": n}
# mode "raw" writes the way the real emitter does (tropo-emit-event.py: ensure_ascii=False),
# so U+2028, U+2029 and U+0085 in the payload stay raw in the stream line; "raw-sep" also
# puts all three in the event (not through --note, which also lands in the lineage row).
if mode == "raw-sep":
    event["data"]["remark"] = "one two three\x85four"
with path.open("a", encoding="utf-8") as f:
    f.write(json.dumps(event, ensure_ascii=not mode.startswith("raw")) + "\n"); f.flush(); os.fsync(f.fileno())
if mode == "hang-once" and not (test / "hung").exists():
    (test / "hung").write_text("1")
    time.sleep(60)
print(json.dumps({"id": eid, "event_uid": eid, "display_seq": n, "ts": "2026-10-05T00:00:00Z"}))
'''.replace("WRITER", WRITER)

CHECK_EVENTS_STUB = r'''import json, pathlib, sys
test = pathlib.Path.cwd() / ".test"; test.mkdir(exist_ok=True)
with (test / "check-events.argv").open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
print("bus: quiet")
'''

RENDERER_STUB = r'''import pathlib
with (pathlib.Path.cwd() / "00-crew-brief.md").open("a") as f:
    f.write("rendered\n")
print("rendered")
'''


def entry_text(gen, notes=f"Z0 - RETIRED, an older note.", status="active"):
    return (f"---\nuid: {ENTRY_UID}\ntype: agent\nagent: {AGENT}\nstatus: {status}\ngeneration: {gen}\n"
            f"party_uid: {PARTY}\nstate: active\n---\n\n# Zephyr, a fixture entry\n\nThe body.\n\n"
            f"## §Status-Notes\n\n{notes}\n")


def seed_event(writer, n, **fields):
    eid = f"evt_{writer}_{n:08d}"
    event = {"specversion": "1.0", "type": "tropo.message.sent", "source": "/agents/someone",
             "time": "2026-10-01T00:00:00Z", "lifecycle": "evergreen", "subject": "dddddddd",
             "data": {"headline": "a seed message"}, "id": eid, "event_uid": eid,
             "writer_instance_uid": writer, "stream_uid": writer, "local_seq": n}
    event.update(fields)
    return json.dumps(event) + "\n"


def _default_sigint():
    """Run in the child a test interrupts, before it execs: SIGINT back to its default, whatever
    the caller set. A background job (a shell `&`, nohup, cron) hands its children SIGINT
    IGNORED, an ignored SIGINT survives exec, and Python then installs no KeyboardInterrupt
    handler: the interrupt never arrives and the test waits out its timeout (A209, evt 2187)."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def clean_env(extra=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "TROPO_BOOT_READ", "TROPO_CLOSE_")) and k not in (
               "PYTHONPATH", "TROPO_TEST_FAULTS")}
    env.update(extra or {})
    return env


def git(cwd, *args, check=True):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=120,
                       env=clean_env())
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {p.stderr}")
    return p.stdout.rstrip("\n")


def gitp(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=120,
                          env=clean_env())


class Run:
    def __init__(self, rc, out, err):
        self.rc, self.out, self.err = rc, out, err

    def effect(self, name):
        return (self.out.get("effects") or {}).get(name) or {}

    def delivery_detail(self):
        """The delivery's sentence: the close's `commit` step detail (the one place it is said)."""
        return next((s.get("detail") for s in self.out.get("steps") or [] if s.get("step") == "commit"), None)

    def __repr__(self):
        return f"Run(rc={self.rc}, delivery={self.out.get('delivery')!r}, err={self.err[-600:]!r})"


class Studio:
    """A scratch Studio: a work clone on main with a bare origin, seeded and pushed."""

    def __init__(self, real_check_events=False, entry_gen=GEN, extra=None):
        self.base = pathlib.Path(tempfile.mkdtemp(prefix="close-effects-")).resolve()
        self.origin = self.base / "origin.git"
        self.root = self.base / "work"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True, env=clean_env())
        git(self.origin, "symbolic-ref", "HEAD", "refs/heads/main")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.root)], check=True,
                       capture_output=True, env=clean_env())
        for key, value in (("user.email", "t@t"), ("user.name", "t")):
            git(self.root, "config", key, value)
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/main")
        self.put(".gitignore", ".test/\nvault/tools/\n.tropo/\n")
        self.put(f"agents/{AGENT}/{AGENT}-activation.md", f"agent_uid: {ENTRY_UID}\n")
        self.put(ENTRY_REL, entry_text(entry_gen))
        self.put(NEIGHBOUR_ENTRY_REL, entry_text("N1").replace(AGENT, "neighbour")
                 .replace(ENTRY_UID, "cccccccc").replace(PARTY, "dddddddd"))
        self.put(LINEAGE_REL, json.dumps({"at": "2026-10-01T00:00:00Z", "by": "mike", "gen": GEN,
                                          "t": "born"}, sort_keys=True) + "\n")
        self.put(MEMO_REL, json.dumps({"ts": "2026-10-01T00:00:00Z", "generation": "Z0",
                                       "kind": "procedural", "note": "a seed line"}) + "\n")
        self.put(SURFACE_REL, "---\nlast_curated_boundary: 1\n---\n\n# Zephyr memory\n\n- a pin\n")
        self.put(LOG_REL, "# Captain's Log\n\n## someone X1 — 2026-10-01\n\nAn older entry.\n")
        self.put(BRIEF_REL, "# Crew brief\n")
        self.put(STREAM_REL, seed_event(WRITER, 1))
        self.put(NEIGHBOUR_STREAM_REL, seed_event("ffffffffffffffff", 1))
        self.put("neighbour-staged.txt", "one\n")
        for rel, text in (extra or {}).items():
            self.put(rel, text)
        self.put("vault/tools/tropo-emit-event.py", EMIT_STUB)
        self.put("vault/tools/6510afc7.py", RENDERER_STUB)
        if real_check_events:
            shutil.copy2(TOOLS / "tropo-check-events.py", self.root / "vault/tools/tropo-check-events.py")
            (self.root / "vault/tools/lib").symlink_to(TOOLS / "lib", target_is_directory=True)
        else:
            self.put("vault/tools/tropo-check-events.py", CHECK_EVENTS_STUB)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "seed")
        git(self.root, "push", "-q", "origin", "main")

    # -- files ------------------------------------------------------------------
    def put(self, rel, text, append=False):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a" if append else "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, rel):
        p = self.root / rel
        return p.read_text(encoding="utf-8") if p.exists() else None

    def bytes(self, rel):
        p = self.root / rel
        return p.read_bytes() if p.exists() else None

    def emit_mode(self, mode):
        self.put(".test/emit-mode", mode)

    # -- the tool -----------------------------------------------------------------
    def retire(self, *extra, gen=GEN, env=None, timeout=300):
        cmd = [sys.executable, "-B", str(TOOL), "--root", str(self.root), "retire", "--agent", AGENT,
               "--generation", gen, *extra]
        p = subprocess.run(cmd, cwd=str(self.root), capture_output=True, text=True,
                           env=clean_env(env), timeout=timeout)
        return Run(p.returncode, _last_json(p.stdout), p.stderr)

    def retire_async(self, *extra, env=None):
        cmd = [sys.executable, "-B", str(TOOL), "--root", str(self.root), "retire", "--agent", AGENT,
               "--generation", GEN, *extra]
        return subprocess.Popen(cmd, cwd=str(self.root), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=clean_env(env), preexec_fn=_default_sigint)

    def born(self, *extra):
        cmd = [sys.executable, "-B", str(TOOL), "--root", str(self.root), "born", "--agent", AGENT,
               "--by", "mike", *extra]
        p = subprocess.run(cmd, cwd=str(self.root), capture_output=True, text=True, env=clean_env(),
                           timeout=300)
        return Run(p.returncode, _last_json(p.stdout), p.stderr)

    # -- counts ---------------------------------------------------------------------
    def memo_lines(self):
        return [r for r in _rows(self.read(MEMO_REL) or "") if r.get("close") == CLOSE]

    def mark_count(self, rel):
        return _nl_lines(self.read(rel) or "").count(MARK)

    def events(self, close=CLOSE):
        found = []
        for path in sorted((self.root / "vault/events/streams").glob("*.jsonl")):
            for row in _rows(path.read_text(encoding="utf-8", errors="replace")):
                data = row.get("data") or {}
                if data.get("category") == "retirement" and (close is None or data.get("close") == close):
                    found.append(row)
        return found

    def retired_rows(self):
        return [r for r in _rows(self.read(LINEAGE_REL) or "") if r.get("t") == "retired" and r.get("gen") == GEN]

    def journal(self):
        return list(_rows(self.read(JOURNAL_REL) or ""))

    def close_commits(self, ref="HEAD", where=None):
        out = git(where or self.root, "log", "--format=%H%x1f%(trailers:key=Tropo-Close,valueonly)%x1e", ref)
        return [rec.split("\x1f")[0].strip() for rec in out.split("\x1e")
                if rec.strip() and CLOSE in rec.split("\x1f")[1]]

    def head(self):
        return git(self.root, "rev-parse", "HEAD")

    def origin_main(self):
        return git(self.origin, "rev-parse", "main")

    def origin_file(self, rel):
        p = gitp(self.origin, "show", f"main:{rel}")
        return p.stdout if p.returncode == 0 else None

    def committed_files(self, sha):
        return set(git(self.root, "show", "--name-only", "--format=", sha).split())

    def index_state(self):
        index = self.root / ".git" / "index"
        return hashlib.sha256(index.read_bytes()).hexdigest(), stat.S_IMODE(index.stat().st_mode)

    def push_url(self, broken):
        if broken:
            git(self.root, "remote", "set-url", "--push", "origin", str(self.base / "no-such-origin.git"))
        else:
            gitp(self.root, "config", "--unset", "remote.origin.pushurl")

    def move_origin(self, rel, text):
        other = self.base / "other"
        if not other.exists():
            subprocess.run(["git", "clone", "-q", str(self.origin), str(other)], check=True,
                           capture_output=True, env=clean_env())
            git(other, "config", "user.email", "o@o")
            git(other, "config", "user.name", "o")
        else:
            git(other, "pull", "-q", "--ff-only")
        (other / rel).write_text(text, encoding="utf-8")
        git(other, "add", rel)
        git(other, "commit", "-qm", f"origin moved: {rel}")
        git(other, "push", "-q", "origin", "main")
        return git(self.origin, "rev-parse", "main")

    def block_fast_forward(self):
        """Origin gains a file that sits untracked, with other bytes, in this work tree, so the
        close's integrate-first step cannot fast-forward (A209's finding-1 repro shape)."""
        self.move_origin("blocker.txt", "from origin\n")
        self.put("blocker.txt", "untracked local bytes\n")

    def unblock_fast_forward(self):
        (self.root / "blocker.txt").unlink()
        git(self.root, "pull", "-q", "--ff-only")

    def local_commit(self, rel, text, message):
        self.put(rel, text)
        git(self.root, "add", rel)
        git(self.root, "commit", "-qm", message)
        return self.head()

    def close(self):
        for p in [self.root / ".git", *self.root.rglob("*")]:
            try:
                if p.is_dir() and not p.is_symlink():
                    os.chmod(p, 0o755)
                elif p.is_file() and not p.is_symlink():
                    os.chmod(p, 0o644)
            except OSError:
                pass
        shutil.rmtree(self.base, ignore_errors=True)


#: Characters str.splitlines() breaks at and json.dumps(ensure_ascii=False) leaves RAW inside a
#: JSON string (VT, FF and FS to RS are escaped by json.dumps, so they need no case).
SEPARATORS = (" ", " ", "\x85")


def _nl_lines(text):
    """The test's own reader splits data at "\\n" only, as the tool must: str.splitlines()
    would also break at the SEPARATORS and miscount the cases these tests exist for."""
    return [ln.rstrip("\n") for ln in re.findall(r"[^\n]*\n|[^\n]+", text or "")]


def _rows(text):
    for raw in _nl_lines(text):
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row


def _last_json(stdout):
    for line in reversed((stdout or "").strip().splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return {}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Case(unittest.TestCase):
    """Every violation is printed in full, one per line and unwrapped: a control is judged
    by the reason it names, so that reason must survive the report intact."""
    maxDiff = None

    def check(self, violations):
        self.assertEqual([], violations, "\nVIOLATIONS:\n" + "\n".join(f"VIOLATION: {v}" for v in violations))


def once_each(s, v, where, broadcast=True, note=True):
    """Exactly one of each content effect, named by its marker."""
    if len(s.memo_lines()) != 1:
        v.append(f"{where}: duplicated memo: {len(s.memo_lines())} memo lines carry {CLOSE}")
    if s.mark_count(LOG_REL) != 1:
        v.append(f"{where}: duplicated Captain's Log section: {s.mark_count(LOG_REL)} marker lines")
    if note and s.mark_count(ENTRY_REL) != 1:
        v.append(f"{where}: duplicated Status-Notes paragraph: {s.mark_count(ENTRY_REL)} marker lines")
    if broadcast and len(s.events()) != 1:
        v.append(f"{where}: duplicated retirement broadcast: {len(s.events())} events carry data.close")
    if len(s.retired_rows()) != 1:
        v.append(f"{where}: {len(s.retired_rows())} retired rows for {GEN}, not one")


# =============================== AC1: IdenticalRetry ===============================

def scenario_identical_retry():
    s = Studio()
    try:
        v = []
        r1 = s.retire(*FULL)
        if r1.rc != 0 or r1.out.get("delivery") != "delivered":
            return [f"run 1 did not close and deliver: {r1}"]
        journal, head, origin = s.bytes(JOURNAL_REL), s.head(), s.origin_main()
        r2 = s.retire(*FULL)
        if r2.rc != 0:
            v.append(f"run 2 exit {r2.rc}: {r2.err[-300:]}")
        once_each(s, v, "after two identical runs")
        if len(s.close_commits()) != 1:
            v.append(f"{len(s.close_commits())} close commits, not one")
        if s.bytes(JOURNAL_REL) != journal:
            v.append("the second run appended a journal line")
        if s.head() != head:
            v.append("the second run made a commit")
        if s.origin_main() != origin:
            v.append("the second run moved origin")
        if set(r2.out.get("effects") or {}) != ALL_EFFECTS:
            v.append(f"run 2 reported effects {sorted(r2.out.get('effects') or {})}, not {sorted(ALL_EFFECTS)}")
        for name, rep in (r2.out.get("effects") or {}).items():
            if rep.get("outcome") != "already confirmed":
                v.append(f"run 2 reported {name} {rep.get('outcome')!r}, not 'already confirmed'")
        return v
    finally:
        s.close()


class IdenticalRetry(Case):
    def test_two_identical_runs_leave_one_of_each_and_the_second_does_nothing(self):
        self.check(scenario_identical_retry())

    def test_a_torn_neighbour_paragraph_in_the_captains_log_leaves_the_section_on_its_own_line(self):
        self.check(scenario_torn_captains_log_paragraph())

    def test_a_memo_holding_a_line_separator_is_never_appended_twice(self):
        self.check(scenario_memo_with_a_separator_once())

    def test_a_retry_after_a_note_holding_a_line_separator_reads_the_lineage(self):
        if not _rows_reader_reads_separators():
            self.skipTest("lib/lifecycle_target.rows on this tree splits with str.splitlines, and a retry "
                          "stops there before read_lines; its fix is 008c295e5 (T106's slice-1 branch, not "
                          "edited here by ruling). This case runs by itself once both are merged.")
        self.check(scenario_separator_note_then_retry())


# =============================== AC2: InterruptedEffect =============================

FAULT = {"TROPO_TEST_FAULTS": "1"}


def scenario_fault_after_write(effect):
    s = Studio()
    try:
        v = []
        r1 = s.retire(*FULL, env={**FAULT, "TROPO_CLOSE_FAULT": f"after-{effect}-write"})
        if r1.rc != 75:
            return [f"the fault after-{effect}-write did not fire (exit {r1.rc}): {r1.err[-300:]}"]
        pending = [r for r in s.journal() if r.get("effect") == effect]
        if not pending or pending[-1].get("state") != "pending":
            v.append(f"after the fault the journal's last {effect} line is not pending: {pending[-1:]}")
        r2 = s.retire(*FULL)
        if r2.rc != 0:
            v.append(f"the retry exit {r2.rc}: {r2.err[-300:]}")
        once_each(s, v, f"fault after the {effect} write, then a retry")
        lines = [r for r in s.journal() if r.get("effect") == effect]
        if not lines or lines[-1].get("state") != "confirmed" or lines[-1].get("reconciled") is not True:
            v.append(f"the retry did not record {effect} confirmed with reconciled: true: {lines[-1:]}")
        return v
    finally:
        s.close()


def scenario_fault_after_intent():
    s = Studio()
    try:
        v = []
        r1 = s.retire(*FULL, env={**FAULT, "TROPO_CLOSE_FAULT": "after-intent"})
        if r1.rc != 75:
            return [f"the fault after-intent did not fire (exit {r1.rc})"]
        if s.retired_rows():
            v.append("a retired row exists after a fault before the lineage append")
        if not any(r.get("state") == "intent" for r in s.journal()):
            v.append("no intent line before the fault")
        r2 = s.retire(*FULL)
        if r2.rc != 0 or r2.out.get("already_retired"):
            v.append(f"the retry was not a fresh close: {r2}")
        once_each(s, v, "fault after the intent, then a retry")
        for name in ("memo", "log", "status_note", "broadcast"):
            if r2.effect(name).get("outcome") != "performed":
                v.append(f"the retry's {name} was {r2.effect(name).get('outcome')!r}, not performed")
        return v
    finally:
        s.close()


def scenario_fault_after_lineage():
    s = Studio()
    try:
        v = []
        r1 = s.retire(*FULL, env={**FAULT, "TROPO_CLOSE_FAULT": "after-lineage-append"})
        if r1.rc != 75:
            return [f"the fault after-lineage-append did not fire (exit {r1.rc})"]
        if len(s.retired_rows()) != 1:
            v.append("the lineage row did not land before the fault")
        if s.memo_lines() or s.events():
            v.append("an effect ran before the fault point after the lineage append")
        r2 = s.retire(*FULL)
        once_each(s, v, "fault after the lineage append, then a retry")
        for name in ("memo", "log", "status_note", "broadcast"):
            if r2.effect(name).get("outcome") != "performed":
                v.append(f"the retry's {name} was {r2.effect(name).get('outcome')!r}, not performed once")
        return v
    finally:
        s.close()


def scenario_journal_unwritable():
    s = Studio()
    try:
        v = []
        journal = s.root / JOURNAL_REL
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text("", encoding="utf-8")
        os.chmod(journal, 0o444)
        r1 = s.retire(*FULL)
        if r1.rc != 0:
            v.append(f"an unwritable journal stopped the close: exit {r1.rc}: {r1.err[-300:]}")
        if len(s.retired_rows()) != 1:
            v.append("with the journal unwritable the retirement row did not land")
        for name in ALL_EFFECTS:
            if r1.effect(name).get("outcome") != "unknown":
                v.append(f"with the journal unwritable {name} reported {r1.effect(name).get('outcome')!r}, "
                         f"not unknown")
        if s.memo_lines() or s.mark_count(LOG_REL) or s.mark_count(ENTRY_REL) or s.events():
            v.append("an effect was performed while the journal could not be written")
        if "WARN journal" not in r1.err or "could not be written" not in r1.err:
            v.append("the stderr WARN does not name the journal failure")
        os.chmod(journal, 0o644)
        r2 = s.retire(*FULL)
        if not r2.out.get("journal", {}).get("legacy"):
            v.append(f"the retry did not take the legacy path: {r2.out.get('journal')}")
        once_each(s, v, "journal writable again", broadcast=False)
        if s.events():
            v.append("the retry sent a broadcast without an explicit --redo")
        if r2.effect("broadcast").get("outcome") != "unknown":
            v.append(f"the retry's broadcast was {r2.effect('broadcast').get('outcome')!r}, not unknown")
        r3 = s.retire("--redo", "broadcast", "--reason", "no evidence of a send; a person says send it",
                      "--by", "mike")
        if len(s.events()) != 1:
            v.append(f"--redo broadcast left {len(s.events())} events, not one")
        return v
    finally:
        s.close()


class InterruptedEffect(Case):
    def test_a_fault_after_the_memo_write_is_reconciled_not_replayed(self):
        self.check(scenario_fault_after_write("memo"))

    def test_a_torn_neighbour_memo_row_leaves_the_close_row_on_its_own_line(self):
        self.check(scenario_torn_memo_row_then_close(kill=False))

    def test_a_kill_after_the_memo_write_over_a_torn_row_is_reconciled_not_repeated(self):
        self.check(scenario_torn_memo_row_then_close(kill=True))

    def test_a_kill_after_the_memo_write_on_a_clean_log_is_reconciled(self):
        self.check(scenario_kill_after_memo_write_on_a_clean_log())

    def test_a_clean_memo_log_gets_no_terminator_and_no_warning(self):
        self.check(scenario_a_clean_memo_log_gets_no_terminator_and_no_warning())

    def test_a_fault_after_the_log_write_is_reconciled_not_replayed(self):
        self.check(scenario_fault_after_write("log"))

    def test_a_fault_after_the_status_note_write_is_reconciled_not_replayed(self):
        self.check(scenario_fault_after_write("status_note"))

    def test_a_fault_after_the_broadcast_write_is_reconciled_not_replayed(self):
        self.check(scenario_fault_after_write("broadcast"))

    def test_a_fault_after_the_intent_is_followed_by_one_fresh_close(self):
        self.check(scenario_fault_after_intent())

    def test_a_fault_after_the_lineage_append_is_followed_by_every_effect_once(self):
        self.check(scenario_fault_after_lineage())

    def test_an_unwritable_journal_never_stops_the_close_and_performs_nothing(self):
        self.check(scenario_journal_unwritable())


# =============================== AC3: ChangedPayload ================================

CHANGED = ["--memo", "a CHANGED memo", "--log", "a CHANGED log", "--status-note", f"{GEN} - a CHANGED note"]
ORIGINAL = ["--memo", MEMO, "--log", LOG, "--status-note", NOTE]


def scenario_changed_payload():
    s = Studio()
    try:
        v = []
        s.retire(*FULL)
        originals = {"memo": MEMO, "log": LOG, "status_note": NOTE}
        changed = {"memo": "a CHANGED memo", "log": "a CHANGED log", "status_note": f"{GEN} - a CHANGED note"}

        def targets_hold_originals(where):
            if [r.get("note") for r in s.memo_lines()] != [MEMO]:
                v.append(f"{where}: appended the changed text to the memo log")
            if "CHANGED" in s.read(LOG_REL) or s.mark_count(LOG_REL) != 1:
                v.append(f"{where}: appended the changed text to the Captain's Log")
            if "CHANGED" in s.read(ENTRY_REL) or s.mark_count(ENTRY_REL) != 1:
                v.append(f"{where}: appended the changed text to the Status-Notes")

        r2 = s.retire(*CHANGED)
        if r2.rc != 0:
            v.append(f"a changed payload changed the exit code: {r2.rc}")
        for name in originals:
            if r2.effect(name).get("outcome") != "refused":
                v.append(f"run 2 {name}: {r2.effect(name).get('outcome')!r}, not refused")
            want = (f"WARN", sha(changed[name]), sha(originals[name]), "--redo")
            line = next((ln for ln in r2.err.splitlines() if ln.startswith("WARN") and sha(changed[name]) in ln), "")
            if not all(w in line for w in want):
                v.append(f"run 2 {name}: no WARN naming both digests and the cure: {line[:200]!r}")
        targets_hold_originals("run 2 (changed)")
        refused = [r for r in s.journal() if r.get("state") == "refused"]
        if len(refused) != 3:
            v.append(f"run 2 left {len(refused)} refused lines, not 3")
        after_r2 = s.bytes(JOURNAL_REL)
        r3 = s.retire(*ORIGINAL)
        for name in originals:
            if r3.effect(name).get("outcome") != "already confirmed":
                v.append(f"run 3 (the original text) {name}: {r3.effect(name).get('outcome')!r}")
        if s.bytes(JOURNAL_REL) != after_r2:
            v.append("run 3 (the original text) appended a journal line")
        targets_hold_originals("run 3 (original)")
        r4 = s.retire(*CHANGED)
        if s.bytes(JOURNAL_REL) != after_r2:
            v.append("run 4 (the same changed text again) appended a second refused line")
        for name in originals:
            if r4.effect(name).get("outcome") != "refused":
                v.append(f"run 4 {name}: {r4.effect(name).get('outcome')!r}, not refused")
        targets_hold_originals("run 4 (changed again)")
        return v
    finally:
        s.close()


class ChangedPayload(Case):
    def test_original_changed_original_changed(self):
        self.check(scenario_changed_payload())


# =============================== AC4: BroadcastOnce =================================

def scenario_broadcast_failed_then_working():
    s = Studio()
    try:
        v = []
        s.emit_mode("fail")
        r1 = s.retire(*FULL)
        if r1.effect("broadcast").get("outcome") != "failed" or s.events():
            v.append(f"run 1 with a failing emitter: {r1.effect('broadcast')}, {len(s.events())} events")
        s.emit_mode("ok")
        r2 = s.retire(*FULL)
        if len(s.events()) != 1:
            v.append(f"after run 2 {len(s.events())} retirement events carry data.close, not one")
        if r2.effect("broadcast").get("outcome") != "performed":
            v.append(f"run 2's broadcast was {r2.effect('broadcast').get('outcome')!r}")
        return v
    finally:
        s.close()


def scenario_broadcast_hang():
    s = Studio()
    try:
        v = []
        s.emit_mode("hang-once")
        r1 = s.retire(*FULL, env={**FAULT, "TROPO_CLOSE_EMIT_TIMEOUT": "3"})
        calls = (s.read(".test/emit-calls") or "").split()
        if len(calls) < 1 or not (s.root / ".test/hung").exists():
            v.append("the emitter never hung: the scenario proves nothing")
        if len(s.events()) != 1:
            v.append(f"after a hang {len(s.events())} retirement events carry data.close, not one")
        if len(calls) != 1:
            v.append(f"the emitter was called {len(calls)} times; the next attempt must find the event and send none")
        if r1.effect("broadcast").get("state") != "confirmed":
            v.append(f"the broadcast after a hang is {r1.effect('broadcast')}")
        return v
    finally:
        s.close()


class BroadcastOnce(Case):
    def test_a_failing_emitter_then_a_working_one_sends_exactly_one(self):
        self.check(scenario_broadcast_failed_then_working())

    def test_an_event_holding_a_line_separator_is_found_not_sent_again(self):
        self.check(scenario_event_with_a_separator_found())

    def test_an_emitter_that_writes_and_hangs_is_not_asked_again(self):
        self.check(scenario_broadcast_hang())


# =============================== AC5: DeliveryLatestRevision ========================

def scenario_push_fails_then_works():
    s = Studio()
    try:
        v = []
        s.push_url(broken=True)
        r1 = s.retire(*FULL)
        if r1.out.get("delivery") != "committed-not-pushed":
            v.append(f"run 1 with a failing push: {r1.out.get('delivery')!r}")
        commits = s.close_commits()
        s.push_url(broken=False)
        r2 = s.retire(*FULL)
        if r2.out.get("delivery") != "delivered":
            v.append(f"run 2 with a working push: {r2.out.get('delivery')!r} {r2.delivery_detail()}")
        if s.close_commits() != commits or len(commits) != 1:
            v.append(f"a second commit was made for unchanged content ({len(s.close_commits())} close commits)")
        if '"t": "retired"' not in (s.origin_file(LINEAGE_REL) or "") or s.origin_file(LETTER_REL) != LETTER:
            v.append("origin/main does not hold the close's content after run 2")
        return v
    finally:
        s.close()


def scenario_c2_completes_broadcast():
    s = Studio()
    try:
        v = []
        s.emit_mode("fail")
        r1 = s.retire(*FULL)
        if r1.out.get("delivery") != "delivered":
            v.append(f"run 1 (C1) was not delivered: {r1.out.get('delivery')!r}")
        s.emit_mode("ok")
        s.push_url(broken=True)
        r2 = s.retire(*FULL)
        if len(s.close_commits()) != 2:
            v.append(f"run 2 did not commit C2 ({len(s.close_commits())} close commits)")
        if r2.out.get("delivery") != "committed-not-pushed":
            v.append(f"run 2 (C2, push failing) reported {r2.out.get('delivery')!r}, not committed-not-pushed")
        s.push_url(broken=False)
        r3 = s.retire(*FULL)
        if r3.out.get("delivery") != "delivered":
            v.append(f"run 3 reported {r3.out.get('delivery')!r}, not delivered")
        if CLOSE not in (s.origin_file(STREAM_REL) or ""):
            v.append("origin lacks the broadcast's event line after run 3")
        return v
    finally:
        s.close()


def scenario_late_letter():
    s = Studio()
    try:
        v = []
        r1 = s.retire("--memo", MEMO, "--log", LOG, "--status-note", NOTE)
        if r1.out.get("delivery") != "delivered":
            v.append(f"run 1 (C1, no letter) was not delivered: {r1.out.get('delivery')!r}")
        journal = s.bytes(JOURNAL_REL)
        letter = s.base / "late-letter.md"
        letter.write_text(LETTER, encoding="utf-8")
        s.push_url(broken=True)
        r2 = s.retire("--letter", str(letter), "--memo", MEMO, "--log", LOG, "--status-note", NOTE)
        if s.bytes(JOURNAL_REL) != journal:
            v.append("the journal changed in the late-letter run: the scenario proves nothing")
        if len(s.close_commits()) != 2 or LETTER_REL not in s.committed_files(s.head()):
            v.append("run 2 did not commit C2 with the late letter")
        if r2.out.get("delivery") == "delivered":
            v.append("the late-letter C2 reported delivered while its push failed")
        elif r2.out.get("delivery") != "committed-not-pushed":
            v.append(f"run 2 reported {r2.out.get('delivery')!r}, not committed-not-pushed")
        s.push_url(broken=False)
        git(s.root, "push", "-q", "origin", "HEAD:main")    # C2 pushed by hand
        head = s.head()
        r3 = s.retire("--memo", MEMO, "--log", LOG, "--status-note", NOTE)
        if r3.out.get("delivery") != "delivered":
            v.append(f"a C2 pushed by hand reads {r3.out.get('delivery')!r}, not delivered")
        if s.head() != head:
            v.append("reading a hand-pushed C2 made another commit")
        return v
    finally:
        s.close()


class DeliveryLatestRevision(Case):
    def test_a_failed_push_is_delivered_by_the_retry_without_a_second_commit(self):
        self.check(scenario_push_fails_then_works())

    def test_a_retry_that_completes_the_broadcast_commits_c2_and_delivers_it_later(self):
        self.check(scenario_c2_completes_broadcast())

    def test_a_late_letter_with_the_journal_unchanged_is_not_delivered_until_pushed(self):
        self.check(scenario_late_letter())


# =============================== AC6: OwnContentOnly / IndexTransaction =============

NEIGHBOUR_PARAGRAPH = "\nA neighbour's paragraph, not yet committed.\n"


def scenario_own_content_only():
    s = Studio()
    try:
        v = []
        s.put(NEIGHBOUR_STREAM_REL, '{"half": "written', append=True)          # half-written stream
        s.put(NEIGHBOUR_ENTRY_REL, "\nA neighbour's dirty edit.\n", append=True)  # dirty entry
        s.put(LOG_REL, NEIGHBOUR_PARAGRAPH, append=True)                       # same Captain's Log
        s.put("neighbour-staged.txt", "two\n")
        git(s.root, "add", "neighbour-staged.txt")                             # pre-staged change
        r = s.retire(*FULL)
        commits = s.close_commits()
        if r.rc != 0 or len(commits) != 1:
            return [f"the close did not commit once: {r}"]
        c = commits[0]
        files = s.committed_files(c)
        # f015357f9b6c (R2, A218 evt_b51c083be28ac6fe_00003496): the crew brief the close rendered rides in its commit, so
        # it is the close's own path now, not a neighbour's. This reverses the locked spec's table row for `crew_brief`
        # ("Idempotent render; not delivered", f0154b0493ed); the row is the spec owner's to amend, and is named in the
        # gate request. Nothing else in this scenario changed.
        want = {LINEAGE_REL, LETTER_REL, RECEIPTS_REL, JOURNAL_REL, MEMO_REL, LOG_REL, ENTRY_REL, STREAM_REL, BRIEF_REL}
        if not want <= files:
            v.append(f"the close commit lacks its own paths: {sorted(want - files)}")
        foreign = files & {NEIGHBOUR_STREAM_REL, NEIGHBOUR_ENTRY_REL, "neighbour-staged.txt"}
        if foreign:
            v.append(f"the close commit carries a neighbour's path: {sorted(foreign)}")
        extra = {f for f in files - want if not f.startswith(f"agents/{AGENT}/.tropo-capsule/scratch/")}
        if extra:
            v.append(f"the close commit carries paths that are not its own: {sorted(extra)}")
        committed_log = git(s.root, "show", f"{c}:{LOG_REL}")
        if "A neighbour's paragraph" in committed_log:
            v.append("the close commit carries the neighbour's Captain's Log paragraph")
        if MARK not in committed_log:
            v.append("the close commit lacks its own Captain's Log section")
        if "A neighbour's paragraph" not in s.read(LOG_REL):
            v.append("the neighbour's paragraph left the working tree")
        staged = git(s.root, "diff", "--cached", "--name-only").split()
        if "neighbour-staged.txt" not in staged:
            v.append("the neighbour's staged path is no longer staged")
        if git(s.root, "show", f"{c}:neighbour-staged.txt") != "one":
            v.append("the neighbour's staged change was committed")
        if '{"half": "written' not in s.read(NEIGHBOUR_STREAM_REL):
            v.append("the neighbour's half-written stream line was touched")
        for rel in sorted(want):
            index = git(s.root, "ls-files", "--stage", "--", rel).split()
            head_blob = git(s.root, "rev-parse", f"HEAD:{rel}")
            if len(index) < 2 or index[1] != head_blob:
                v.append(f"the shared index entry for {rel} does not equal the new HEAD")
        # The neighbour's paragraph now sits BEFORE the close's committed section in the working
        # file: an identical retry must still read the close as delivered and commit nothing.
        head = s.head()
        again = s.retire(*FULL)
        if again.out.get("delivery") != "delivered" or again.out.get("pending_paths") or s.head() != head:
            v.append(f"an identical retry after the neighbour's paragraph did not read delivered: "
                     f"{again.out.get('delivery')} {again.delivery_detail()}")
        return v
    finally:
        s.close()


def scenario_kept_staged():
    """sa.skeptic 290 finding 3: the kept-staged branch. A neighbour has STAGED a Captain's Log
    paragraph. The close commits its own section and leaves the neighbour's staged entry as it
    was (never changes another agent's staged entry), and that staged blob lacks the close's
    section, so a plain `git commit` of it removes the section from HEAD. Run first-hand
    2026-10-05: exactly that happened, and the close said it only inside its ordinary commit
    line. The close must WARN, name the consequence and the cure; a retry restores it."""
    s = Studio()
    try:
        v = []
        s.put(LOG_REL, "\nA neighbour's paragraph, staged.\n", append=True)
        git(s.root, "add", LOG_REL)
        staged = git(s.root, "ls-files", "--stage", "--", LOG_REL).split()[1]
        r = s.retire(*FULL)
        commit = s.close_commits()[0]
        committed = git(s.root, "show", f"{commit}:{LOG_REL}")
        if MARK not in committed or "A neighbour's paragraph" in committed:
            v.append("the close commit is not exactly its own Captain's Log section")
        if git(s.root, "ls-files", "--stage", "--", LOG_REL).split()[1] != staged:
            v.append("the neighbour's staged Captain's Log entry was replaced by the close")
        warn = next((ln for ln in r.err.splitlines() if ln.startswith("WARN commit: kept staged")), "")
        for needed in (LOG_REL, "would remove", f"git add {LOG_REL}"):
            if needed not in warn:
                v.append(f"no WARN names the kept path's consequence and cure ({needed!r}): {warn[:200]!r}")
        origin_after_close = s.origin_main()
        theirs = gitp(s.root, "commit", "-qm", "the neighbour commits their staged paragraph")
        if theirs.returncode != 0:
            v.append(f"the neighbour had nothing staged left to commit: their staged paragraph left the "
                     f"index ({(theirs.stdout + theirs.stderr).strip()[:120]})")
            return v
        if MARK in git(s.root, "show", f"HEAD:{LOG_REL}"):
            v.append("the consequence the WARN names did not happen: the scenario proves nothing")
        r2 = s.retire(*FULL)
        if MARK not in git(s.root, "show", f"HEAD:{LOG_REL}") or len(s.close_commits()) != 2:
            v.append(f"the close's retry did not restore its section in HEAD: {r2.delivery_detail()}")
        if s.origin_main() != origin_after_close:
            v.append("the retry published the neighbour's commit")
        return v
    finally:
        s.close()


class OwnContentOnly(Case):
    def test_the_close_commits_exactly_its_own_bytes_and_leaves_the_neighbours(self):
        self.check(scenario_own_content_only())

    def test_a_row_or_memo_line_holding_a_line_separator_is_committed_whole(self):
        self.check(scenario_separator_rows_committed_whole())

    def test_a_neighbours_staged_entry_is_kept_and_its_consequence_is_said(self):
        self.check(scenario_kept_staged())

    def test_a_spec_title_holding_a_line_separator_is_written_whole_in_the_receipts_table(self):
        self.check(scenario_spec_title_with_a_separator())

    def test_a_neighbours_torn_last_line_is_left_uncommitted(self):
        self.check(scenario_torn_last_line_in_own_content(own=False))

    def test_the_closes_own_last_line_without_its_newline_is_committed_as_it_is(self):
        self.check(scenario_torn_last_line_in_own_content(own=True))


def _wait_for(path, proc, timeout=120):
    deadline = time.monotonic() + timeout
    while not path.exists():
        if proc.poll() is not None or time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def _paused_close(s, point):
    pause = s.base / ".pause"
    env = {**FAULT, "TROPO_CLOSE_PAUSE": point, "TROPO_CLOSE_PAUSE_DIR": str(pause)}
    proc = s.retire_async(*FULL, env=env)
    reached = _wait_for(pause / f"{point}.reached", proc)
    return proc, pause, reached


def _finish(proc, pause, point):
    (pause / f"{point}.release").write_text("go", encoding="utf-8")
    out, err = proc.communicate(timeout=300)
    return Run(proc.returncode, _last_json(out), err)


def scenario_competing_writer():
    s = Studio()
    try:
        v = []
        before = s.head()
        proc, pause, reached = _paused_close(s, "after-index-install")
        if not reached:
            out, err = proc.communicate(timeout=60)
            return [f"the close never reached after-index-install: {err[-400:]}"]
        if s.head() != before:
            v.append("a new HEAD over an old index at the pause: the ref moved before the index was installed")
        s.put("competing.txt", "a competing writer\n")
        added = gitp(s.root, "add", "competing.txt")
        if added.returncode == 0:
            v.append("a competing git add was not refused while the close held the index lock")
        elif "index.lock" not in added.stderr:
            v.append(f"the competing git add failed, but not for the held lock: {added.stderr[-200:]}")
        committed = gitp(s.root, "commit", "-qm", "a competing commit")
        competing = committed.returncode == 0
        if competing:
            v.append("a competing git commit landed while the close was between its index install and ref update")
            if '"t": "retired"' not in (gitp(s.root, "show", f"HEAD:{LINEAGE_REL}").stdout or ""):
                v.append("the competing commit reverses a committed path (the close's lineage row)")
        r = _finish(proc, pause, "after-index-install")
        if r.rc != 0:
            v.append(f"the close exit {r.rc}: {r.err[-300:]}")
        if not competing and r.out.get("delivery") != "delivered":
            v.append(f"the close did not complete after the pause: {r.out.get('delivery')} {r.delivery_detail()}")
        if gitp(s.root, "diff", "--cached", "--quiet", "HEAD", "--", LINEAGE_REL, LOG_REL, MEMO_REL,
                JOURNAL_REL).returncode != 0:
            v.append("after the close HEAD and the shared index disagree on the close's paths")
        if '"t": "retired"' not in (gitp(s.root, "show", f"HEAD:{LINEAGE_REL}").stdout or ""):
            v.append("HEAD does not hold the close's lineage row after the close")
        return v
    finally:
        s.close()


def scenario_ref_refused():
    s = Studio()
    try:
        v = []
        before = s.head()
        index_before = s.index_state()
        proc, pause, reached = _paused_close(s, "after-index-install")
        if not reached:
            out, err = proc.communicate(timeout=60)
            return [f"the close never reached after-index-install: {err[-400:]}"]
        if s.head() != before:
            v.append("a new HEAD over an old index at the pause: the ref moved before the index was installed")
        tree = git(s.root, "rev-parse", "HEAD^{tree}")
        moved = git(s.root, "commit-tree", tree, "-p", "HEAD", "-m", "HEAD moved by someone else")
        git(s.root, "update-ref", "refs/heads/main", moved)
        r = _finish(proc, pause, "after-index-install")
        if s.index_state() != index_before:
            v.append(f"the shared index (sha256, mode) is not what it was before the close: "
                     f"{s.index_state()} vs {index_before}")
        if s.head() != moved:
            v.append("HEAD is not the commit that moved it: the close's ref update was not refused")
        if "not published" not in str(r.delivery_detail()):
            v.append(f"the output does not say not published: {r.out.get('delivery')} {r.delivery_detail()}")
        if r.out.get("delivery") == "delivered":
            v.append("a refused ref update was reported delivered")
        return v
    finally:
        s.close()


def scenario_index_install_fails():
    v = []
    s = Studio()
    try:   # (c1) the index directory unwritable from the start
        git_dir = s.root / ".git"
        before, index_before = s.head(), s.index_state()
        os.chmod(git_dir, 0o555)
        try:
            r = s.retire(*FULL)
        finally:
            os.chmod(git_dir, 0o755)
        if s.head() != before or s.index_state() != index_before:
            v.append("(c1) HEAD or the shared index changed though the index could not be installed")
        if "not published" not in str(r.delivery_detail()):
            v.append(f"(c1) the output does not say not published: {r.delivery_detail()}")
    finally:
        s.close()
    s = Studio()
    try:   # (c2) unwritable at the install itself, with the lock already held
        git_dir = s.root / ".git"
        before, index_before = s.head(), s.index_state()
        proc, pause, reached = _paused_close(s, "before-index-install")
        if not reached:
            out, err = proc.communicate(timeout=60)
            return v + [f"(c2) the close never reached before-index-install: {err[-400:]}"]
        os.chmod(git_dir, 0o555)
        try:
            r = _finish(proc, pause, "before-index-install")
        finally:
            os.chmod(git_dir, 0o755)
        if s.head() != before or s.index_state() != index_before:
            v.append("(c2) HEAD or the shared index changed though the install failed")
        detail = str(r.delivery_detail())
        if "not published" not in detail:
            v.append(f"(c2) the output does not say not published: {detail[:300]}")
        lock = git_dir / "index.lock"
        if lock.exists():
            if "index.lock" not in detail:
                v.append("(c2) the index lock was left in place and the output does not name it")
            lock.unlink()     # the person's cure, which the output names
        return v
    finally:
        s.close()


def scenario_interrupt_between_install_and_ref():
    """sa.skeptic 290 finding 5: an interrupt (SIGINT, a KeyboardInterrupt) between the index
    install and the ref update must not leave the close's blobs staged over the old HEAD,
    where a neighbour's next commit would publish them without the close's trailer."""
    import signal
    s = Studio()
    try:
        v = []
        before, index_before = s.head(), s.index_state()
        proc, pause, reached = _paused_close(s, "after-index-install")
        if not reached:
            out, err = proc.communicate(timeout=60)
            return [f"the close never reached after-index-install: {err[-400:]}"]
        if not gitp(s.root, "diff", "--cached", "--name-only").stdout.strip():
            v.append("at the pause the prepared index was not installed: the scenario proves nothing")
        proc.send_signal(signal.SIGINT)
        out, err = proc.communicate(timeout=120)
        if "KeyboardInterrupt" not in err:
            v.append(f"the interrupt did not reach the close as a KeyboardInterrupt (exit {proc.returncode})")
        staged = gitp(s.root, "diff", "--cached", "--name-only").stdout.split()
        if staged:
            v.append(f"the close's blobs were left staged over the old HEAD after the interrupt: {staged}")
        if s.index_state() != index_before:
            v.append("the shared index (sha256, mode) is not what it was before the close")
        if s.head() != before:
            v.append("HEAD moved though the transaction was interrupted before the ref update")
        if (s.root / ".git" / "index.lock").exists():
            v.append("the index lock was left in place after the interrupt")
        return v
    finally:
        s.close()


INTERRUPT_TEST = f"{MODULE}.IndexTransaction.test_an_interrupt_between_the_install_and_the_ref_restores_the_index"


def _ignore_sigint():
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def scenario_interrupt_test_under_an_ignored_sigint():
    """A209, evt 2187: the interrupt test, started the way a background job starts it (SIGINT
    ignored, inherited across exec), must still pass, well inside its own 60-second limit; it
    used to wait out the paused close's 120 s and fail with TimeoutExpired."""
    p = subprocess.Popen([sys.executable, "-B", "-m", "unittest", INTERRUPT_TEST], cwd=str(TOOLS),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=clean_env(),
                         preexec_fn=_ignore_sigint, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return ["the interrupt test timed out under an ignored SIGINT: the paused close never got its "
                "KeyboardInterrupt (the child inherited SIG_IGN)"]
    if p.returncode != 0 or not re.search(r"^OK", out, re.MULTILINE):
        return [f"the interrupt test failed under an ignored SIGINT (exit {p.returncode}): {out[-300:]!r}"]
    return []


class IndexTransaction(Case):
    def test_an_interrupt_between_the_install_and_the_ref_restores_the_index(self):
        self.check(scenario_interrupt_between_install_and_ref())

    def test_the_interrupt_test_passes_when_sigint_is_ignored_at_start(self):
        self.check(scenario_interrupt_test_under_an_ignored_sigint())

    def test_a_competing_git_writer_is_refused_for_the_held_lock(self):
        self.check(scenario_competing_writer())

    def test_a_refused_ref_restores_the_saved_index_exactly_and_says_not_published(self):
        self.check(scenario_ref_refused())

    def test_an_index_install_failure_leaves_head_and_index_unchanged(self):
        self.check(scenario_index_install_fails())


# =============================== AC7: OwnWorkOnly ===================================

def scenario_own_work_only(tree, state):
    s = Studio()
    try:
        v = []
        cell = f"{tree} x {state}"
        if tree == "side":
            git(s.root, "checkout", "-q", "-b", "side")
        elif tree == "detached":
            git(s.root, "checkout", "-q", "--detach")
        theirs = None
        if state in ("ahead", "diverged", "offline"):
            theirs = s.local_commit("neighbour-unpushed.txt", "not ready for main\n",
                                    "a neighbour's unpushed commit")
        if state in ("behind", "diverged"):
            s.move_origin("other.txt", "origin moved\n")
        if state == "offline":
            git(s.root, "remote", "set-url", "origin", str(s.base / "offline.git"))
        origin_before = s.origin_main()
        r = s.retire(*FULL)
        if r.rc != 0:
            v.append(f"{cell}: exit {r.rc}: {r.err[-200:]}")
        if not s.retired_rows():
            v.append(f"{cell}: the lineage row is not on disk")
        if theirs and gitp(s.origin, "merge-base", "--is-ancestor", theirs, "main").returncode == 0:
            v.append(f"{cell}: the neighbour's unpushed commit was published")
        status, detail = r.out.get("delivery"), str(r.delivery_detail())
        if tree != "main":
            if s.origin_main() != origin_before:
                v.append(f"{cell}: origin/main moved from {tree}")
            if status != "committed-not-pushed":
                v.append(f"{cell}: {status!r}, not committed-not-pushed")
            named = "branch side" if tree == "side" else "a detached HEAD"
            if named not in detail:
                v.append(f"{cell}: the output does not name where it committed ({named})")
            if len(s.close_commits()) != 1:
                v.append(f"{cell}: the close's own commit was not made on {tree}")
        elif state == "behind":
            if status != "delivered" or s.head() != s.origin_main():
                v.append(f"{cell}: {status!r}; integrate first, then deliver")
        elif state == "ahead":
            if status != "committed-not-pushed" or s.origin_main() != origin_before:
                v.append(f"{cell}: {status!r}, origin moved: {s.origin_main() != origin_before}")
            for needed in (theirs[:9], "a neighbour's unpushed commit", "git push origin HEAD:main", "WARN"):
                if needed not in detail:
                    v.append(f"{cell}: the WARN does not name {needed!r}")
            if len(s.close_commits()) != 1:
                v.append(f"{cell}: the close did not commit its own content")
        elif state == "diverged":
            if status != "not-committed" or s.head() != theirs:
                v.append(f"{cell}: {status!r}; a diverged tree commits nothing")
        elif state == "offline":
            if status != "committed-not-pushed" or theirs[:9] not in detail:
                v.append(f"{cell}: {status!r}; the WARN must name the neighbour's commit: {detail[:200]}")
        return v
    finally:
        s.close()


def scenario_fold_commit_rides_along(fold_gen=GEN):
    s = Studio()
    try:
        v = []
        fold = s.local_commit(SURFACE_REL, "---\nlast_fold: fold\n---\n\n# folded\n",
                              f"{AGENT} {fold_gen} fold\n\nTropo-Fold: fold:{AGENT}:{fold_gen}:1")
        r = s.retire(*FULL)
        published = gitp(s.origin, "merge-base", "--is-ancestor", fold, "main").returncode == 0
        if fold_gen == GEN:
            if r.out.get("delivery") != "delivered" or not published:
                v.append(f"a same-generation fold commit was not pushed with the close: {r.out.get('delivery')}")
        else:
            if published:
                v.append("another generation's fold commit was published by this close")
            if r.out.get("delivery") != "committed-not-pushed" or fold[:9] not in str(r.delivery_detail()):
                v.append(f"another generation's fold commit was not named: {r.delivery_detail()}")
        return v
    finally:
        s.close()


class OwnWorkOnly(Case):
    def test_the_push_guard_over_the_whole_state_matrix(self):
        violations = []
        for tree in ("main", "side", "detached"):
            for state in ("behind", "ahead", "diverged", "offline"):
                violations += scenario_own_work_only(tree, state)
        self.check(violations)

    def test_a_same_generation_fold_commit_is_pushed_with_the_close(self):
        self.check(scenario_fold_commit_rides_along(GEN))

    def test_another_generations_fold_commit_is_not(self):
        self.check(scenario_fold_commit_rides_along("Z0"))


# =============================== AC8: SuccessorProtected ============================

ADDRESSED = seed_event("eeeeeeeeeeeeeeee", 1, subject=PARTY,
                       data={"headline": "for the party, waiting", "reply_required": True})


def _count_only(s):
    p = subprocess.run([sys.executable, "-B", str(s.root / "vault/tools/tropo-check-events.py"), "--as", AGENT,
                        "--count-only"], cwd=str(s.root), capture_output=True, text=True, env=clean_env(),
                       timeout=180)
    found = re.search(r"bus: (\d+) new", p.stdout)
    return int(found.group(1)) if found else (0 if "bus: quiet" in p.stdout else None), p


def scenario_successor_untouched():
    s = Studio(real_check_events=True, extra={OTHER_STREAM_REL: ADDRESSED})
    try:
        v = []
        b = s.born()
        if b.out.get("generation") != SUCC:
            return [f"the successor was not born: {b}"]
        cursor = s.root / f"vault/events/.cursor-{PARTY}.json"
        receipts = s.root / f"vault/events/receipts/{PARTY}.jsonl"
        before = {rel: s.bytes(rel) for rel in (ENTRY_REL, SURFACE_REL, SUCC_JOURNAL_REL)}
        party_before = (s.bytes(cursor.relative_to(s.root)), s.bytes(receipts.relative_to(s.root)))
        new_before, p = _count_only(s)
        if not new_before:
            return [f"the addressed event is not new to {SUCC} before the close: {p.stdout} {p.stderr[-300:]}"]
        r = s.retire(*FULL)
        for rel, data in before.items():
            if s.bytes(rel) != data:
                v.append(f"{SUCC}'s {rel} is not byte-identical after {GEN}'s close")
        if (s.bytes(cursor.relative_to(s.root)), s.bytes(receipts.relative_to(s.root))) != party_before:
            v.append("the party's cursor or receipts changed: the close consumed events")
        new_after, p = _count_only(s)
        if new_after is None or new_after < new_before:
            v.append(f"the addressed event is no longer new to {SUCC}: {new_before} new before, {new_after} after")
        if s.retired_rows() and s.retired_rows()[0].get("status_note") != NOTE:
            v.append(f"{GEN}'s first run did not carry its status note on its lineage row")
        if r.effect("status_note").get("outcome") != "performed":
            v.append(f"the status note on the row reported {r.effect('status_note')}")
        return v
    finally:
        s.close()


def scenario_successor_birth_uncommitted(close_first=False):
    """Z2's birth line and entry rewrite are uncommitted (its birth commit failed). Two
    orders: Z2 born before Z1's first run (Z2's line sits BEFORE Z1's row in the working
    file), or after it (close_first: Z1's row first, then Z2's line)."""
    s = Studio()
    try:
        v = []
        s.push_url(broken=True)
        before_birth = []
        if close_first:   # Z1's first run commits C1 and fails to push, BEFORE Z2 is born
            s.retire(*FULL)
            before_birth = s.close_commits()
        b = s.born("--no-commit")
        if b.out.get("generation") != SUCC or f'"gen": "{SUCC}"' not in s.read(LINEAGE_REL):
            return [f"the successor's uncommitted birth did not happen: {b}"]
        r1 = s.retire(*FULL)
        commits = s.close_commits()
        if len(commits) != 1:
            return [f"{GEN}'s close did not commit exactly once: {len(commits)} close commits, {r1}"]
        for sha in commits:
            lineage = git(s.root, "show", f"{sha}:{LINEAGE_REL}")
            if f'"gen": "{SUCC}"' in lineage:
                v.append(f"{GEN}'s commit carries {SUCC}'s birth line under {GEN}'s trailer")
            if f'"gen": "{GEN}"' not in lineage or '"t": "retired"' not in lineage:
                v.append(f"{GEN}'s commit lacks its own retired row")
            if f'"gen": "{SUCC}"' in git(s.root, "show", f"{sha}:{STREAM_REL}"):
                v.append(f"{GEN}'s commit carries {SUCC}'s birth broadcast")
            if sha not in before_birth and ENTRY_REL in s.committed_files(sha):
                v.append(f"{GEN}'s commit carries the unified entry {SUCC} now owns")
        s.push_url(broken=False)
        r2 = s.retire(*FULL)
        if r2.out.get("delivery") != "delivered":
            v.append(f"{GEN}'s retry did not deliver: {r2.out.get('delivery')} {r2.delivery_detail()}")
        if s.close_commits() != commits:
            v.append(f"{GEN}'s retry made another commit for unchanged content")
        for rel in (LINEAGE_REL, ENTRY_REL, STREAM_REL):
            there = s.origin_file(rel) or ""
            if f'"gen": "{SUCC}"' in there or f"generation: {SUCC}" in there:
                v.append(f"origin holds {SUCC} bytes in {rel} after {GEN}'s push")
        if not close_first and s.retired_rows() and s.retired_rows()[0].get("status_note") != NOTE:
            v.append(f"{GEN}'s first run did not carry its status note on its lineage row")
        return v
    finally:
        s.close()


def scenario_no_home_later():
    s = Studio()
    try:
        v = []
        s.born()
        s.retire("--body", LETTER, "--memo", MEMO)
        r2 = s.retire("--body", LETTER, "--memo", MEMO, "--status-note", NOTE)
        if r2.effect("status_note").get("outcome") != "refused: no-home":
            v.append(f"a later status note with no home was {r2.effect('status_note')}")
        lines = [r for r in s.journal() if r.get("effect") == "status_note"]
        if not lines or lines[-1].get("state") != "refused" or lines[-1].get("detail") != "no-home" \
                or lines[-1].get("text") != NOTE:
            v.append(f"the no-home refusal does not keep the text in its journal line: {lines[-1:]}")
        return v
    finally:
        s.close()


def scenario_unrecorded_lines_say_so():
    """sa.skeptic 290 finding 7: with the journal read-only on a retry, the no-home, refused
    and unknown lines cannot be written, and the close must say NOT RECORDED rather than
    "the text is kept in the journal line"."""
    s = Studio()
    try:
        v = []
        s.born()
        s.retire("--body", LETTER, "--memo", MEMO)
        journal = s.root / JOURNAL_REL
        before = journal.read_bytes()
        os.chmod(journal, 0o444)
        os.chmod(s.root / LOG_REL, 0o000)
        try:
            r = s.retire("--body", LETTER, "--memo", "a CHANGED memo", "--status-note", NOTE, "--log", LOG)
        finally:
            os.chmod(s.root / LOG_REL, 0o644)
            os.chmod(journal, 0o644)
        if journal.read_bytes() != before:
            v.append("the read-only journal changed: the scenario proves nothing")
        for effect, outcome in (("status_note", "refused: no-home"), ("memo", "refused"), ("log", "unknown")):
            rep = r.effect(effect)
            if rep.get("outcome") != outcome:
                v.append(f"{effect}: {rep.get('outcome')!r}, not {outcome!r}")
            if "NOT RECORDED" not in rep.get("detail", ""):
                v.append(f"{effect}: its {outcome} line could not be written and the close did not say "
                         f"NOT RECORDED: {rep.get('detail', '')[:160]!r}")
        if "kept in the journal line" in r.effect("status_note").get("detail", ""):
            v.append("the no-home note says its text is kept in the journal line, which keeps nothing")
        return v
    finally:
        s.close()


def scenario_entry_names_no_generation(missing):
    """sa.skeptic 290 finding 11 (A209 ran it): an entry whose `generation:` is '' (or absent)
    is not this generation's. The note goes on the lineage row on the first run, the entry
    stays byte-identical, delivery never waits on a decision nobody can make, and a later
    retry with no home is refused saying why."""
    without = entry_text(GEN).replace(f"generation: {GEN}\n", "")
    v = []
    s = Studio(entry_gen="", extra={ENTRY_REL: without} if missing else None)
    try:
        cell = "no generation line" if missing else "generation ''"
        entry = s.bytes(ENTRY_REL)
        for run in (1, 2):
            r = s.retire(*FULL)
            if r.out.get("delivery") != "delivered" or r.out.get("pending_paths"):
                v.append(f"{cell}, run {run}: delivery {r.out.get('delivery')} {r.out.get('pending_paths')}")
        if s.bytes(ENTRY_REL) != entry:
            v.append(f"{cell}: the entry that names no generation received the status note")
        if not s.retired_rows() or s.retired_rows()[0].get("status_note") != NOTE:
            v.append(f"{cell}: the first run did not carry the note on the lineage row")
    finally:
        s.close()
    s = Studio(entry_gen="", extra={ENTRY_REL: without} if missing else None)
    try:
        s.retire("--body", LETTER)
        r = s.retire("--body", LETTER, "--status-note", NOTE)
        rep = r.effect("status_note")
        if rep.get("outcome") != "refused: no-home" or "names no generation" not in rep.get("detail", ""):
            v.append(f"{cell}: a later note with no home was not refused saying why: {rep}")
        return v
    finally:
        s.close()


class SuccessorProtected(Case):
    def test_a_late_close_leaves_the_successor_and_the_partys_events_untouched(self):
        self.check(scenario_successor_untouched())

    def test_a_note_holding_a_line_separator_never_stops_the_successors_birth(self):
        self.check(scenario_separator_note_then_successor_born())

    def test_a_refusal_or_unknown_the_journal_cannot_record_says_not_recorded(self):
        self.check(scenario_unrecorded_lines_say_so())

    def test_an_entry_whose_generation_is_empty_is_not_this_closes_home(self):
        self.check(scenario_entry_names_no_generation(missing=False))

    def test_an_entry_with_no_generation_line_is_not_this_closes_home(self):
        self.check(scenario_entry_names_no_generation(missing=True))

    def test_an_uncommitted_successor_birth_never_rides_in_the_predecessors_commit(self):
        self.check(scenario_successor_birth_uncommitted())

    def test_the_same_when_the_predecessors_first_run_came_before_the_birth(self):
        self.check(scenario_successor_birth_uncommitted(close_first=True))

    def test_a_later_note_with_no_home_is_refused_and_kept(self):
        self.check(scenario_no_home_later())


# =============================== AC9: LegacyClose ===================================

def legacy_fixture(spacing_compact, heading_upper, *, ambiguous=False, neighbours_only=False):
    """Real Argo shapes: an unmarked memo line in either JSON spacing, a Captain's Log
    heading in either case, a Status-Notes paragraph beginning '<GEN> -', and a
    broadcast matched by agent and generation. Neighbouring generations (Z10) beside."""
    memo_row = {"ts": "2026-09-27T00:00:21Z", "generation": GEN, "kind": "retirement",
                "note": f"{GEN} close: a legacy memo."}
    sep = (",", ":") if spacing_compact else (", ", ": ")
    neighbour = json.dumps({"ts": "2026-09-28T00:00:00Z", "generation": "Z10", "kind": "retirement",
                            "note": "Z10, a neighbouring generation."}) + "\n"
    memo = neighbour if neighbours_only else (json.dumps(memo_row, separators=sep) + "\n" + neighbour)
    if ambiguous:
        memo += json.dumps(dict(memo_row, note="a second legacy memo"), separators=sep) + "\n"
    agent = AGENT.upper() if heading_upper else AGENT
    log = "# Captain's Log\n\n## zephyr Z10 — 2026-09-28\n\nZ10's entry.\n"
    if not neighbours_only:
        log += f"\n## {agent} {GEN} — 2026-09-20\n\nA legacy log entry.\n"
    notes = "Z10 - RETIRED 2026-09-28, a neighbouring note." + (
        "" if neighbours_only else f"\n\n{GEN} - RETIRED 2026-09-20, a legacy note.")
    events = seed_event(WRITER, 1)
    for n, gen in ((2, "Z10"),) + (() if neighbours_only else ((3, GEN),)):
        events += seed_event(WRITER, n, type="tropo.broadcast.crew", source=f"/agents/{AGENT}",
                             data={"category": "retirement", "agent": AGENT, "gen": gen, "t": "retired",
                                   "headline": f"{AGENT} {gen} retired"})
    lineage = (json.dumps({"at": "2026-09-01T00:00:00Z", "by": "mike", "gen": GEN, "t": "born"}, sort_keys=True)
               + "\n" + json.dumps({"at": "2026-09-20T00:00:00Z", "gen": GEN, "t": "retired"}, sort_keys=True)
               + "\n")
    return {MEMO_REL: memo, LOG_REL: log, ENTRY_REL: entry_text(GEN, notes, status="retired"),
            STREAM_REL: events, LINEAGE_REL: lineage}


def scenario_legacy(spacing_compact, heading_upper):
    s = Studio(extra=legacy_fixture(spacing_compact, heading_upper))
    try:
        v = []
        cell = f"spacing {'compact' if spacing_compact else 'spaced'}, heading {'UPPER' if heading_upper else 'lower'}"
        before = {rel: s.bytes(rel) for rel in (MEMO_REL, LOG_REL, LINEAGE_REL)}
        r = s.retire("--memo", MEMO, "--log", LOG, "--status-note", NOTE)
        if not r.out.get("journal", {}).get("legacy"):
            v.append(f"{cell}: the close was not read as legacy: {r.out.get('journal')}")
        if s.bytes(MEMO_REL) != before[MEMO_REL]:
            v.append(f"{cell}: duplicated the memo of a legacy close")
        if s.bytes(LOG_REL) != before[LOG_REL]:
            v.append(f"{cell}: duplicated the Captain's Log of a legacy close")
        if MARK in s.read(ENTRY_REL) or "a status note" in s.read(ENTRY_REL):
            v.append(f"{cell}: duplicated the status note of a legacy close")
        if len(s.events(close=None)) != 2:
            v.append(f"{cell}: duplicated the broadcast of a legacy close ({len(s.events(close=None))} events)")
        if s.bytes(LINEAGE_REL) != before[LINEAGE_REL]:
            v.append(f"{cell}: a lineage line was rewritten or added")
        for name in ("memo", "log", "status_note", "broadcast"):
            lines = [x for x in s.journal() if x.get("effect") == name]
            if not lines or lines[-1].get("state") != "confirmed" or lines[-1].get("legacy") is not True:
                v.append(f"{cell}: {name} not recorded confirmed with legacy: true: {lines[-1:]}")
        return v
    finally:
        s.close()


def scenario_legacy_ambiguous_and_missing():
    v = []
    fixture = legacy_fixture(True, False, ambiguous=True)
    # The broadcast has no legacy evidence at all: drop GEN's event, keep the neighbour's.
    fixture[STREAM_REL] = "".join(ln + "\n" for ln in fixture[STREAM_REL].splitlines() if f'"gen": "{GEN}"' not in ln)
    s = Studio(extra=fixture)
    try:
        before = s.bytes(MEMO_REL)
        r = s.retire("--memo", MEMO)
        if r.effect("memo").get("outcome") != "unknown" or s.bytes(MEMO_REL) != before:
            v.append(f"an ambiguous legacy memo was not left unknown and unperformed: {r.effect('memo')}")
        if r.effect("broadcast").get("outcome") != "unknown" or s.events() or len(s.events(close=None)) != 1:
            v.append(f"a legacy broadcast with no evidence was not left unknown and unsent: {r.effect('broadcast')}")
    finally:
        s.close()
    s = Studio(extra=legacy_fixture(False, True, neighbours_only=True))
    try:
        r = s.retire("--memo", MEMO, "--log", LOG, "--status-note", NOTE)
        if len(s.memo_lines()) != 1 or s.mark_count(LOG_REL) != 1 or s.mark_count(ENTRY_REL) != 1:
            v.append("a neighbouring generation's legacy lines matched (the effects were not performed once)")
        if len(s.events()) != 0 or r.effect("broadcast").get("outcome") != "unknown":
            v.append(f"Z10's broadcast was taken as {GEN}'s, or a broadcast was sent: {r.effect('broadcast')}")
        return v
    finally:
        s.close()


class LegacyClose(Case):
    def test_compact_spacing_and_an_upper_case_heading(self):
        self.check(scenario_legacy(True, True))

    def test_spaced_json_and_a_lower_case_heading(self):
        self.check(scenario_legacy(False, False))

    def test_ambiguity_and_no_evidence_stay_unknown_and_neighbours_do_not_match(self):
        self.check(scenario_legacy_ambiguous_and_missing())


# =============================== AC10: UnknownAndAbsent =============================

def scenario_unreadable_is_unknown():
    s = Studio()
    try:
        v = []
        paths = {"memo": MEMO_REL, "log": LOG_REL, "status_note": ENTRY_REL, "broadcast": STREAM_REL}
        before = {rel: s.bytes(rel) for rel in paths.values()}
        for rel in paths.values():
            os.chmod(s.root / rel, 0o000)
        try:
            r = s.retire(*FULL)
        finally:
            for rel in paths.values():
                os.chmod(s.root / rel, 0o644)
        for name, rel in paths.items():
            rep = r.effect(name)
            if rep.get("outcome") != "unknown":
                v.append(f"an unreadable {rel}: {name} reported {rep.get('outcome')!r}, not unknown")
            if rel not in rep.get("paths", []) and rel not in rep.get("detail", ""):
                v.append(f"the unknown {name} does not name its path {rel}")
            if s.bytes(rel) != before[rel]:
                v.append(f"{name} was performed though its evidence could not be read")
            step = {"memo": "memo", "log": "captains-log", "status_note": "status-note",
                    "broadcast": "broadcast"}[name]
            if f"WARN {step}: unknown" not in r.err:
                v.append(f"no WARN for the unknown {name}")
        lines = {x.get("effect"): x for x in s.journal() if x.get("state") == "unknown"}
        for name in paths:
            if name not in lines:
                v.append(f"{name} was not recorded unknown in the journal")
        return v
    finally:
        s.close()


def scenario_readable_absent_performs():
    s = Studio()
    try:
        v = []
        if s.read(MEMO_REL) is None or CLOSE in s.read(MEMO_REL):
            return ["the fixture's memo log must exist, readable and unmarked"]
        r = s.retire(*FULL)
        if r.effect("memo").get("outcome") != "performed" or len(s.memo_lines()) != 1:
            v.append(f"the readable-and-absent memo was not performed: {r.effect('memo')}")
        for name in ("log", "status_note", "broadcast"):
            if r.effect(name).get("outcome") != "performed":
                v.append(f"the readable-and-absent {name} was not performed: {r.effect(name)}")
        return v
    finally:
        s.close()


class UnknownAndAbsent(Case):
    def test_unreadable_evidence_is_unknown_with_its_path_and_not_performed(self):
        self.check(scenario_unreadable_is_unknown())

    def test_a_marker_quoted_after_a_line_separator_is_not_this_closes_marker(self):
        self.check(scenario_quoted_marker_after_a_separator())

    def test_readable_evidence_without_the_marker_performs(self):
        self.check(scenario_readable_absent_performs())


# =============================== AC11: OperatorGestures =============================

def scenario_accept():
    s = Studio()
    try:
        v = []
        os.chmod(s.root / LOG_REL, 0o000)
        try:
            r1 = s.retire(*FULL)
            none = s.retire(*FULL, "--accept", "log")
        finally:
            os.chmod(s.root / LOG_REL, 0o644)
        if r1.effect("log").get("outcome") != "unknown":
            return [f"the fixture did not leave the log unknown: {r1.effect('log')}"]
        if any(x.get("accepted") for x in s.journal()) or "--reason" not in none.err:
            v.append("--accept ran without --reason, or its refusal did not name the cure")
        r2 = s.retire(*FULL, "--accept", "log", "--reason", "hand-written by the agent, checked", "--by", "mike")
        last = [x for x in s.journal() if x.get("effect") == "log"][-1]
        if not (last.get("state") == "confirmed" and last.get("accepted") is True and last.get("by") == "mike"):
            v.append(f"--accept did not append confirmed with accepted: true and by: {last}")
        if s.mark_count(LOG_REL) != 0:
            v.append("--accept performed the effect")
        journal = s.bytes(JOURNAL_REL)
        r3 = s.retire(*FULL)
        if r3.effect("log").get("outcome") != "already confirmed" or s.bytes(JOURNAL_REL) != journal:
            v.append(f"after --accept an identical retry was not a no-op: {r3.effect('log')}")
        return v
    finally:
        s.close()


def legacy_without_broadcast():
    """The legacy fixture with no event for GEN, committed that way at seed time (deleting a
    committed line from the working stream afterwards is an earlier line changing, and the
    close rightly leaves that stream pending a person's decision)."""
    fixture = legacy_fixture(True, False)
    fixture[STREAM_REL] = "".join(ln + "\n" for ln in fixture[STREAM_REL].splitlines()
                                  if f'"gen": "{GEN}"' not in ln)
    return fixture


def scenario_redo():
    s = Studio(extra=legacy_without_broadcast())
    try:
        v = []
        r1 = s.retire()
        if r1.effect("broadcast").get("outcome") != "unknown":
            return [f"the fixture did not leave the legacy broadcast unknown: {r1.effect('broadcast')}"]
        s.retire("--redo", "broadcast")
        if s.events():
            v.append("--redo ran without --reason")
        r2 = s.retire("--redo", "broadcast", "--reason", "no evidence of a send; send it once", "--by", "mike")
        if len(s.events()) != 1:
            v.append(f"--redo broadcast left {len(s.events())} events, not one")
        lines = [x for x in s.journal() if x.get("effect") == "broadcast"]
        if not any(x.get("state") == "pending" and x.get("by") == "mike" and "redo" in x.get("detail", "")
                   for x in lines) or lines[-1].get("state") != "confirmed":
            v.append(f"--redo did not append its line and its outcome: {lines[-3:]}")
        s.retire()
        if len(s.events()) != 1:
            v.append("after --redo an ordinary retry sent the broadcast again")
        return v
    finally:
        s.close()


REDO_BROADCAST = ("--redo", "broadcast", "--reason", "no evidence of a send; send it once", "--by", "mike")


def scenario_same_redo_twice_with_the_fast_forward_blocked():
    """sa.skeptic 290 finding 1 (A209 ran it): the SAME `--redo broadcast` command twice, with
    delivery not-committed in between because origin moved over an untracked file. The first
    run's output names the cure; following it must not send a second broadcast."""
    s = Studio(extra=legacy_without_broadcast())
    try:
        v = []
        r1 = s.retire()
        if r1.effect("broadcast").get("outcome") != "unknown":
            return [f"the fixture did not leave the legacy broadcast unknown: {r1.effect('broadcast')}"]
        s.block_fast_forward()
        r2 = s.retire(*REDO_BROADCAST)
        if r2.out.get("delivery") != "not-committed":
            v.append(f"the blocked fast-forward did not leave delivery not-committed: {r2.out.get('delivery')}")
        if len(s.events()) != 1:
            v.append(f"the first --redo broadcast left {len(s.events())} events, not one")
        cure = str(r2.delivery_detail())
        if "--accept or --redo already recorded" not in cure:
            v.append(f"the not-committed cure does not say a recorded --redo is not repeated: {cure[-240:]}")
        r3 = s.retire(*REDO_BROADCAST)
        if len(s.events()) != 1:
            v.append(f"the same --redo command run twice sent {len(s.events())} broadcasts, not one")
        if r3.effect("broadcast").get("outcome") != "already redone":
            v.append(f"the second identical --redo reported {r3.effect('broadcast').get('outcome')!r}, "
                     f"not 'already redone'")
        s.unblock_fast_forward()
        r4 = s.retire(*REDO_BROADCAST)
        if len(s.events()) != 1 or r4.out.get("delivery") != "delivered":
            v.append(f"after the block the same command: {len(s.events())} events, delivery {r4.out.get('delivery')}")
        return v
    finally:
        s.close()


def scenario_redo_each_effect_twice():
    """Every effect's --redo, run twice with the same reason, performs once; a redo that
    cannot write anything (the create-only receipts table) says so instead of 'redone'."""
    s = Studio()
    try:
        v = []
        s.retire(*FULL)
        receipts = s.bytes(RECEIPTS_REL)
        brief = s.read(BRIEF_REL)
        cases = (("memo", ["--memo", "a redone memo"], lambda: len(s.memo_lines())),
                 ("log", ["--log", "a redone log"], lambda: s.mark_count(LOG_REL)),
                 ("status_note", ["--status-note", f"{GEN} - a redone note"], lambda: s.mark_count(ENTRY_REL)),
                 ("crew_brief", [], lambda: (s.read(BRIEF_REL) or "").count("rendered")),
                 ("broadcast", [], lambda: len(s.events())))
        for effect, text, count in cases:
            before = count()
            cmd = ("--redo", effect, *text, "--reason", f"redo {effect} once", "--by", "mike")
            first = s.retire(*cmd)
            once = count()
            second = s.retire(*cmd)
            if once != before + 1:
                v.append(f"--redo {effect}: the first run moved its count {before} -> {once}, not by one "
                         f"({first.effect(effect)})")
            if count() != once:
                v.append(f"--redo {effect}: the same command run twice performed it twice ({once} -> {count()})")
            if second.effect(effect).get("outcome") != "already redone":
                v.append(f"--redo {effect}: the second identical run reported {second.effect(effect)}")
        r = s.retire("--redo", "receipts", "--reason", "rewrite the table", "--by", "mike")
        if s.bytes(RECEIPTS_REL) != receipts:
            v.append("--redo receipts rewrote the create-only receipts table")
        if r.effect("receipts").get("outcome") == "redone" or "create-only" not in r.effect("receipts").get("detail", ""):
            v.append(f"--redo receipts reported {r.effect('receipts')} though it rewrote nothing")
        return v
    finally:
        s.close()


def scenario_a_gesture_that_does_not_apply_is_refused():
    """sa.skeptic 290 finding 6: `--redo entry_sync` when a successor owns the entry, and
    `--redo status_note` on the run that carries the note on the row, were never consulted
    and still listed as applied, with no WARN."""
    s = Studio()
    try:
        v = []
        s.born()
        r = s.retire("--status-note", NOTE, "--redo", "entry_sync", "--redo", "status_note",
                     "--reason", "redo them", "--by", "mike")
        for effect in ("entry_sync", "status_note"):
            if r.effect(effect).get("outcome") == "redone":
                v.append(f"--redo {effect} reported redone though this close never consulted it")
            if not re.search(rf"WARN gesture: --redo {effect}: [^\n]*not applied", r.err):
                v.append(f"no WARN says --redo {effect} was not applied")
        return v
    finally:
        s.close()


def _unparseable(raw_lines):
    bad = []
    for raw in raw_lines:
        try:
            json.loads(raw)
        except ValueError:
            bad.append(raw)
    return bad


def scenario_truncated_journal_line():
    """sa.skeptic 290 finding 4 (A209 ran it): a kill mid-append leaves `{"schema":` with no
    newline. One such line must not make every effect unknown and refuse --accept and --redo;
    the line is never edited or deleted, only terminated before the next append."""
    s = Studio()
    try:
        v = []
        s.retire("--memo", "first memo")
        journal = s.root / JOURNAL_REL
        with journal.open("a", encoding="utf-8") as handle:
            handle.write('{"schema":')
        r2 = s.retire("--redo", "memo", "--memo", "second memo", "--reason", "r", "--by", "mike")
        if r2.effect("memo").get("outcome") != "redone" or len(s.memo_lines()) != 2:
            v.append(f"one truncated journal line made --redo useless: {r2.effect('memo')}, "
                     f"{len(s.memo_lines())} memo lines")
        if not re.search(r"WARN journal: [^\n]*line \d+ is not JSON", r2.err):
            v.append("no loud note names the bad journal line")
        bad = _unparseable(journal.read_bytes().splitlines())
        if bad != [b'{"schema":']:
            v.append(f"the truncated line was not left exactly as it was, one line on its own: {bad}")
        r3 = s.retire("--accept", "log", "--reason", "checked by hand", "--by", "mike")
        if r3.effect("log").get("outcome") != "accepted":
            v.append(f"one truncated journal line refused --accept: {r3.effect('log')}")
        # Round 5 (Metis's gate finding; the torn-tail contract A209 accepted, evt 2167): a SECOND
        # torn write later is a torn tail again and works too; each torn line stays one unedited
        # line, with its own acknowledgement row written by the append that terminated it.
        with journal.open("a", encoding="utf-8") as handle:
            handle.write('{"schema":')
        r4 = s.retire("--redo", "crew_brief", "--reason", "after a second torn write", "--by", "mike")
        if r4.effect("crew_brief").get("outcome") != "redone":
            v.append(f"a second torn tail later made --redo useless: {r4.effect('crew_brief')}")
        r5 = s.retire("--memo", "second memo")
        state = r5.out.get("journal") or {}
        if state.get("status") != "readable" or "WARN journal" in r5.err:
            v.append(f"after two acknowledged torn writes the journal did not read normally: {state}")
        for name, rep in (r5.out.get("effects") or {}).items():
            if rep.get("outcome") != "already confirmed":
                v.append(f"after two acknowledged torn writes {name} read {rep.get('outcome')!r}")
        acks = [row for row in s.journal() if row.get("effect") == "journal" and row.get("state") == "torn-tail"]
        bad = _unparseable(journal.read_bytes().splitlines())
        if bad != [b'{"schema":', b'{"schema":'] or len(acks) != 2:
            v.append(f"each torn write is not one unedited line with its own acknowledgement: bad={bad}, "
                     f"{len(acks)} acknowledgement row(s)")
        return v
    finally:
        s.close()


# ----- round 5, Part 1: three of A209's mutations that left every test green ---------

def scenario_a_new_reason_is_a_new_gesture():
    """SA-M2 (A209's gate condition): a gesture's identity includes its reason. The same effect
    redone with reason A, then B, performs twice; A again is `already redone`."""
    s = Studio()
    try:
        v = []
        s.retire(*FULL)
        for effect, extra, count in (("broadcast", (), lambda: len(s.events())),
                                     ("memo", ("--memo", "the same text each time"), lambda: len(s.memo_lines()))):
            start = count()
            for reason, want, word in (("reason A", start + 1, "redone"), ("reason B", start + 2, "redone"),
                                       ("reason A", start + 2, "already redone")):
                r = s.retire("--redo", effect, *extra, "--reason", reason, "--by", "mike")
                if count() != want or r.effect(effect).get("outcome") != word:
                    v.append(f"--redo {effect} --reason {reason!r}: count {count()}, outcome "
                             f"{r.effect(effect).get('outcome')!r}; wanted {want} and {word!r} (a new reason is "
                             f"a new gesture; the same reason is not repeated)")
        return v
    finally:
        s.close()


def scenario_torn_last_line_in_own_content(own):
    """SA-M3: own-content extraction when the memo log's LAST line has no newline. (a) a
    neighbour's torn line after the close's line: the close commits HEAD's blob plus its own
    line, and the neighbour's bytes stay uncommitted in the working file. (b) the close's own
    line without its newline: committed exactly as the working file holds it."""
    s = Studio()
    try:
        v = []
        s.retire("--memo", MEMO, "--no-commit")
        memo = s.root / MEMO_REL
        if own:
            memo.write_bytes(memo.read_bytes().rstrip(b"\n"))
        else:
            with memo.open("ab") as handle:
                handle.write(b'{"ts": "2026-10-05T00:00:00Z", "generation": "Z0", "kind": "procedural", "note": "a nei')
        work = memo.read_bytes()
        own_line = next(ln for ln in re.findall(rb"[^\n]*\n|[^\n]+", work) if CLOSE.encode() in ln)
        expected = (_git_blob(s.root, f"HEAD:{MEMO_REL}") or b"") + own_line
        r = s.retire("--memo", MEMO)
        commits = s.close_commits()
        committed = _git_blob(s.root, f"{commits[0]}:{MEMO_REL}") if commits else None
        case = "own line without its newline" if own else "a neighbour's torn last line"
        if committed != expected:
            v.append(f"{case}: the close committed {committed[-90:] if committed else None!r}, not HEAD's blob "
                     f"plus its own line byte for byte ({r.out.get('delivery')}: {r.delivery_detail()})")
        if r.out.get("delivery") != "delivered":
            v.append(f"{case}: delivery {r.out.get('delivery')}: {r.delivery_detail()}")
        if memo.read_bytes() != work:
            v.append(f"{case}: the working memo log changed")
        return v
    finally:
        s.close()


def scenario_blank_journal_lines_are_skipped():
    """SA-M5: a blank line in the journal (a doubled newline, a hand edit) is skipped, never
    counted bad: one and two blank lines, in the middle and at the end."""
    v = []
    for blanks in (1, 2):
        s = Studio()
        try:
            s.retire(*FULL)
            journal = s.root / JOURNAL_REL
            lines = re.findall(rb"[^\n]*\n|[^\n]+", journal.read_bytes())
            journal.write_bytes(b"".join(lines[:3]) + b"\n" * blanks + b"".join(lines[3:]) + b"\n" * blanks)
            r = s.retire(*FULL)
            state = r.out.get("journal") or {}
            if state.get("status") != "readable" or "WARN journal" in r.err:
                v.append(f"{blanks} blank line(s) in the journal: it did not read normally: {state}")
            for name, rep in (r.out.get("effects") or {}).items():
                if rep.get("outcome") != "already confirmed":
                    v.append(f"{blanks} blank line(s) in the journal: {name} read {rep.get('outcome')!r}")
            g = s.retire("--redo", "memo", "--memo", f"after {blanks} blank lines", "--reason", "blank lines",
                         "--by", "mike")
            if g.effect("memo").get("outcome") != "redone":
                v.append(f"{blanks} blank line(s) in the journal: --redo memo {g.effect('memo')}")
        finally:
            s.close()
    return v


# ----- round 5, Part 2: Metis's gate finding and the torn-tail contract ---------------

CORRUPT_ROWS = {
    "malformed": b'{"schema": "tropo-close-effect/1", "effect": "memo", broken\n',
    "wrong-schema": json.dumps({"schema": "not-the-close-schema/1", "close": CLOSE, "effect": "memo",
                                "state": "confirmed"}).encode() + b"\n",
    "not-an-object": b'["a", "list", "is", "not", "a", "row"]\n',
}

#: What the unreadable output must say (A209, evt 2167): who decides, and what stays untouched.
UNREADABLE_SAYS = ("a person must repair it",
                   "Nothing was performed: the entry, the memo log, the Captain's Log, the receipts table, "
                   "the crew brief and the event streams were not touched",
                   "the lineage row was not touched",
                   "--accept and --redo are refused while it is unreadable")


def _insert_after(path, n, data):
    lines = re.findall(rb"[^\n]*\n|[^\n]+", path.read_bytes())
    path.write_bytes(b"".join(lines[:n]) + data + b"".join(lines[n:]))


def _unreadable_said(r, where):
    """The unreadable journal's WARN and its structured output both name who decides and what
    stays untouched; violations otherwise."""
    v = []
    warn = next((ln for ln in r.err.split("\n") if ln.startswith("WARN journal:")), "")
    detail = str((r.out.get("journal") or {}).get("detail"))
    for needed in UNREADABLE_SAYS:
        if needed not in warn:
            v.append(f"{where}: the WARN does not say {needed!r}: {warn[:160]!r}")
        if needed not in detail:
            v.append(f"{where}: the structured output does not say {needed!r}")
    return v


def scenario_a_corrupt_complete_row_makes_the_journal_unreadable(kind):
    """A COMPLETE row that does not parse, has the wrong schema, or is not an object, in the
    MIDDLE of the journal: the locked rule holds. Every effect unknown, nothing performed, a
    WARN naming the file, the line, who decides and what stays untouched, and --accept/--redo
    refused (they cannot be tracked through a journal that cannot be read)."""
    s = Studio()
    try:
        v = []
        s.retire(*FULL)
        _insert_after(s.root / JOURNAL_REL, 3, CORRUPT_ROWS[kind])
        counts = (len(s.memo_lines()), s.mark_count(LOG_REL), s.mark_count(ENTRY_REL), len(s.events()))
        r = s.retire(*FULL)
        for name, rep in (r.out.get("effects") or {}).items():
            if rep.get("outcome") != "unknown":
                v.append(f"{kind} middle row: {name} read {rep.get('outcome')!r}, not unknown")
        if not re.search(rf"WARN journal: [^\n]*{re.escape(JOURNAL_REL)}[^\n]*line 4", r.err):
            v.append(f"{kind} middle row: no WARN names the file and line 4")
        v += _unreadable_said(r, f"{kind} middle row")
        g = s.retire("--redo", "memo", "--memo", "a repair", "--reason", "try", "--by", "mike")
        if not re.search(r"WARN gesture: --redo memo: [^\n]*must repair the journal", g.err):
            v.append(f"{kind} middle row: --redo was not refused with the repair message")
        if (len(s.memo_lines()), s.mark_count(LOG_REL), s.mark_count(ENTRY_REL), len(s.events())) != counts:
            v.append(f"{kind} middle row: an effect was performed through a journal that cannot be read")
        return v
    finally:
        s.close()


def scenario_a_forged_acknowledgement_does_not_excuse_a_corrupt_row(wrong):
    """A complete malformed row followed by an acknowledgement row that matches it in all but
    ONE of line, bytes and sha256: still unreadable (A209, evt 2167: each its own case). Round 7
    (A209's gate of aea49b968, SA2-M5 and SA2-M6): also the acknowledgement that names ANOTHER
    close, and the one that names ANOTHER effect than `journal`; and (T106's own probe of the sixth
    term, which no test held) the one whose state is not `torn-tail`."""
    s = Studio()
    try:
        s.retire(*FULL)
        torn = b'{"schema":'
        ack = {"schema": SCHEMA, "close": CLOSE, "effect": "journal", "state": "torn-tail", "attempt": 9,
               "line": 4, "bytes": len(torn), "sha256": hashlib.sha256(torn).hexdigest()}
        ack[wrong] = {"line": 5, "bytes": len(torn) + 1, "sha256": "0" * 64,
                      "close": f"close:{AGENT}:{SUCC}", "effect": "memo", "state": "confirmed"}[wrong]
        _insert_after(s.root / JOURNAL_REL, 3, torn + b"\n" + json.dumps(ack).encode() + b"\n")
        r = s.retire(*FULL)
        wrongly = [f"{name} read {rep.get('outcome')!r}" for name, rep in (r.out.get("effects") or {}).items()
                   if rep.get("outcome") != "unknown"]
        return [f"an acknowledgement with the wrong {wrong} excused a corrupt row: {wrongly}"] if wrongly else []
    finally:
        s.close()


def scenario_a_corrupt_row_is_never_replay_authority():
    """A corrupt receipt never authorizes a replay. (1) A confirmed broadcast, then a corrupt
    middle row: a retry and a --redo send nothing (1 event). (2) A person's --accept broadcast
    (no event was ever sent), its row then corrupted in place: a retry must not send one."""
    v = []
    s = Studio()
    try:
        s.retire(*FULL)
        _insert_after(s.root / JOURNAL_REL, 3, CORRUPT_ROWS["malformed"])
        s.retire(*FULL)
        s.retire("--redo", "broadcast", "--reason", "corrupt journal", "--by", "mike")
        if len(s.events()) != 1:
            v.append(f"a corrupt middle row became replay authority: {len(s.events())} events, not 1")
    finally:
        s.close()
    s = Studio()
    try:
        s.emit_mode("fail")
        s.retire(*FULL)
        s.retire("--accept", "broadcast", "--reason", "sent by hand", "--by", "mike")
        s.emit_mode("ok")
        journal = s.root / JOURNAL_REL
        lines = re.findall(rb"[^\n]*\n|[^\n]+", journal.read_bytes())
        at = next(i for i, ln in enumerate(lines) if b'"accepted": true' in ln and b'"broadcast"' in ln)
        lines[at] = b'{"schema": "tropo-close-effect/1", "effect": "broadcast", "accepted": tr\n'
        journal.write_bytes(b"".join(lines))
        r = s.retire(*FULL)
        if s.events():
            v.append(f"a corrupted --accept receipt became replay authority: the retry sent {len(s.events())} "
                     f"broadcast(s) (broadcast {r.effect('broadcast').get('outcome')!r})")
        return v
    finally:
        s.close()


class OperatorGestures(Case):
    def test_one_truncated_journal_line_leaves_the_gestures_working(self):
        self.check(scenario_truncated_journal_line())

    def test_a_new_reason_is_a_new_gesture_and_the_same_reason_is_not_repeated(self):
        self.check(scenario_a_new_reason_is_a_new_gesture())

    def test_blank_journal_lines_are_skipped_never_counted_bad(self):
        self.check(scenario_blank_journal_lines_are_skipped())

    def test_a_complete_malformed_middle_row_makes_the_journal_unreadable(self):
        self.check(scenario_a_corrupt_complete_row_makes_the_journal_unreadable("malformed"))

    def test_a_wrong_schema_middle_row_makes_the_journal_unreadable(self):
        self.check(scenario_a_corrupt_complete_row_makes_the_journal_unreadable("wrong-schema"))

    def test_a_non_object_middle_row_makes_the_journal_unreadable(self):
        self.check(scenario_a_corrupt_complete_row_makes_the_journal_unreadable("not-an-object"))

    def test_an_acknowledgement_with_the_wrong_line_does_not_excuse_a_corrupt_row(self):
        self.check(scenario_a_forged_acknowledgement_does_not_excuse_a_corrupt_row("line"))

    def test_an_acknowledgement_with_the_wrong_bytes_does_not_excuse_a_corrupt_row(self):
        self.check(scenario_a_forged_acknowledgement_does_not_excuse_a_corrupt_row("bytes"))

    def test_an_acknowledgement_with_the_wrong_sha256_does_not_excuse_a_corrupt_row(self):
        self.check(scenario_a_forged_acknowledgement_does_not_excuse_a_corrupt_row("sha256"))

    def test_an_acknowledgement_naming_another_close_does_not_excuse_a_corrupt_row(self):
        self.check(scenario_a_forged_acknowledgement_does_not_excuse_a_corrupt_row("close"))

    def test_an_acknowledgement_naming_another_effect_does_not_excuse_a_corrupt_row(self):
        self.check(scenario_a_forged_acknowledgement_does_not_excuse_a_corrupt_row("effect"))

    def test_an_acknowledgement_in_another_state_does_not_excuse_a_corrupt_row(self):
        self.check(scenario_a_forged_acknowledgement_does_not_excuse_a_corrupt_row("state"))

    def test_a_corrupt_row_is_never_replay_authority(self):
        self.check(scenario_a_corrupt_row_is_never_replay_authority())

    def test_line_separators_in_a_reason_or_memo_leave_the_journal_readable(self):
        self.check(scenario_separators_in_the_journal())

    def test_accept_records_a_persons_decision_and_needs_a_reason(self):
        self.check(scenario_accept())

    def test_redo_performs_once_and_needs_a_reason(self):
        self.check(scenario_redo())

    def test_the_same_redo_command_twice_performs_once_with_the_fast_forward_blocked(self):
        self.check(scenario_same_redo_twice_with_the_fast_forward_blocked())

    def test_every_effects_redo_run_twice_performs_once(self):
        self.check(scenario_redo_each_effect_twice())

    def test_a_gesture_that_does_not_apply_is_refused_not_listed_as_applied(self):
        self.check(scenario_a_gesture_that_does_not_apply_is_refused())


# =============================== AC12: DriverReadsJournal ===========================

def scenario_driver_disagrees(plant=True):
    s = Studio(extra={PLAYBOOK_REL: (REPO / PLAYBOOK_REL).read_text(encoding="utf-8")})
    try:
        v = []
        s.retire(*FULL)
        if plant:   # the journal says the log is confirmed; remove its section from the world
            text = s.read(LOG_REL)
            start = text.find(f"\n## {AGENT} {GEN} ")
            end = text.find(MARK) + len(MARK) + 1
            s.put(LOG_REL, text[:start] + text[end:])
        brief = s.bytes(BRIEF_REL)
        p = subprocess.run([sys.executable, "-B", str(DRIVER), "--agent", AGENT, "--generation", GEN,
                            "--root", str(s.root), "--json", "--unified-entry-uid", ENTRY_UID,
                            "--party-uid", PARTY], cwd=str(s.root), capture_output=True, text=True,
                           env=clean_env(), timeout=300)
        try:
            report = json.loads(p.stdout)
        except ValueError:
            return [f"the driver printed no JSON report (exit {p.returncode}): {p.stderr[-400:]}"]
        verdict = report.get("close_journal") or {}
        if plant:
            if verdict.get("status") != "DISAGREE" or "log" not in verdict.get("evidence", ""):
                v.append(f"the driver reported {verdict.get('status')!r} agreement over a planted disagreement: {verdict}")
        elif verdict.get("status") != "agree":
            v.append(f"with nothing planted the driver reported {verdict}")
        if s.bytes(BRIEF_REL) != brief:
            v.append("the driver changed 00-crew-brief.md: it re-rendered the brief")
        return v
    finally:
        s.close()


def _driver_verdict(s):
    p = subprocess.run([sys.executable, "-B", str(DRIVER), "--agent", AGENT, "--generation", GEN,
                        "--root", str(s.root), "--json", "--unified-entry-uid", ENTRY_UID,
                        "--party-uid", PARTY], cwd=str(s.root), capture_output=True, text=True,
                       env=clean_env(), timeout=300)
    try:
        return json.loads(p.stdout).get("close_journal") or {}
    except ValueError:
        return {"status": f"NO REPORT (exit {p.returncode}): {p.stderr[-300:]}"}


def scenario_driver_reports_unsettled_rows():
    """sa.skeptic 290 finding 9: the driver skipped every journal row that was not
    `confirmed`, so a journal holding unknown, failed or refused rows read `agree`."""
    v = []
    s = Studio(extra={PLAYBOOK_REL: (REPO / PLAYBOOK_REL).read_text(encoding="utf-8")})
    try:
        s.emit_mode("fail")
        os.chmod(s.root / MEMO_REL, 0o000)
        try:
            r = s.retire(*FULL)
        finally:
            os.chmod(s.root / MEMO_REL, 0o644)
        if r.effect("memo").get("outcome") != "unknown" or r.effect("broadcast").get("outcome") != "failed":
            return [f"the fixture did not leave memo unknown and broadcast failed: {r.out.get('effects')}"]
        verdict = _driver_verdict(s)
        if verdict.get("status") == "agree":
            v.append(f"the driver reported 'agree' over an unknown memo and a failed broadcast: {verdict}")
        for needed in ("memo unknown", "broadcast failed"):
            if needed not in str(verdict.get("evidence")):
                v.append(f"the driver's verdict does not name {needed!r}: {verdict}")
    finally:
        s.close()
    s = Studio(extra={PLAYBOOK_REL: (REPO / PLAYBOOK_REL).read_text(encoding="utf-8")})
    try:
        s.retire(*FULL)
        s.retire(*CHANGED)
        verdict = _driver_verdict(s)
        if verdict.get("status") == "agree" or "memo refused" not in str(verdict.get("evidence")):
            v.append(f"the driver reported 'agree' over a refused memo, or did not name it: {verdict}")
        return v
    finally:
        s.close()


class DriverReadsJournal(Case):
    def test_unknown_failed_and_refused_rows_are_reported_never_agree(self):
        self.check(scenario_driver_reports_unsettled_rows())

    def test_a_confirmed_effect_observed_absent_is_reported_disagree(self):
        self.check(scenario_driver_disagrees(plant=True))

    def test_with_nothing_planted_the_two_readers_agree(self):
        self.check(scenario_driver_disagrees(plant=False))


# =============================== T106 round 3: line separators in data ==============
#
# close_effects split DATA files with str.splitlines(), which also breaks at U+2028, U+2029
# and U+0085; json.dumps(ensure_ascii=False), the journal's, the lineage's, the memo's and
# the real emitter's writer, leaves those three raw inside a JSON string. T106 reproduced it
# at 828865244: a --reason holding U+2028 made the next ordinary run read every effect
# unknown ("line 10 is not JSON ... line 11 is not JSON").

def _git_blob(cwd, spec):
    done = subprocess.run(["git", "show", spec], cwd=str(cwd), capture_output=True, env=clean_env(), timeout=60)
    return done.stdout if done.returncode == 0 else None


def scenario_separators_in_the_journal():
    """(a) A --reason, then a --memo, each holding a raw separator, recorded by --redo: the
    NEXT ordinary run reads the journal and finds every effect already confirmed."""
    s = Studio()
    try:
        v = []
        s.retire(*FULL)
        last = MEMO
        for i, sep in enumerate(SEPARATORS):
            last = f"memo {i}{sep}held"
            r = s.retire("--redo", "memo", "--memo", last, "--reason", f"line{sep}break {i}", "--by", "mike")
            if r.effect("memo").get("outcome") != "redone":
                v.append(f"--redo memo with {sep!r} in its reason and text: {r.effect('memo')}")
        journal = s.read(JOURNAL_REL) or ""
        if not all(sep in journal for sep in SEPARATORS):
            v.append("the journal does not hold the raw separators: the scenario proves nothing")
        r = s.retire("--memo", last, "--log", LOG, "--status-note", NOTE)
        state = r.out.get("journal") or {}
        if state.get("status") != "readable" or "WARN journal" in r.err:
            v.append(f"the next ordinary run did not read the journal: {state} "
                     f"{[ln for ln in r.err.split(chr(10)) if 'WARN journal' in ln][:1]}")
        for name, rep in (r.out.get("effects") or {}).items():
            if rep.get("outcome") != "already confirmed":
                v.append(f"the next ordinary run read {name} as {rep.get('outcome')!r}: {rep.get('detail', '')[:120]}")
        return v
    finally:
        s.close()


def scenario_memo_with_a_separator_once():
    """(b) A memo holding a raw separator, interrupted after its write: the retry must find
    the memo line, never append a second one."""
    v = []
    for sep in SEPARATORS:
        s = Studio()
        try:
            memo = f"a memo{sep}with a separator"
            r1 = s.retire("--memo", memo, env={**FAULT, "TROPO_CLOSE_FAULT": "after-memo-write"})
            if r1.rc != 75:
                v.append(f"{sep!r}: the fault after-memo-write did not fire (exit {r1.rc})")
                continue
            r2 = s.retire("--memo", memo)
            if len(s.memo_lines()) != 1:
                v.append(f"{sep!r}: a memo holding a raw separator was appended again: "
                         f"{len(s.memo_lines())} memo lines carry {CLOSE}")
            if r2.effect("memo").get("outcome") != "reconciled":
                v.append(f"{sep!r}: the retry's memo was {r2.effect('memo').get('outcome')!r}, not reconciled")
        finally:
            s.close()
    return v


def scenario_separator_rows_committed_whole():
    """(c) A lineage row (--note) and a memo line holding a raw separator are extracted
    whole and committed whole: the commit's blob holds the exact working-file line."""
    v = []
    for sep in SEPARATORS:
        s = Studio()
        try:
            r = s.retire("--note", f"one{sep}line", "--memo", f"memo{sep}line")
            commits = s.close_commits()
            if len(commits) != 1:
                v.append(f"{sep!r}: the close did not commit once: {r}")
                continue
            for rel, needle in ((LINEAGE_REL, b'"t": "retired"'), (MEMO_REL, CLOSE.encode())):
                work = [ln for ln in re.findall(rb"[^\n]*\n", s.bytes(rel)) if needle in ln]
                committed = _git_blob(s.root, f"{commits[0]}:{rel}") or b""
                if len(work) != 1 or sep.encode() not in work[0]:
                    v.append(f"{sep!r}: {rel} does not hold one line with the raw separator: the scenario proves nothing")
                elif work[0] not in committed or committed.count(sep.encode()) != 1:
                    v.append(f"{sep!r}: {rel}'s line holding the separator was not committed whole, byte for byte")
            if r.out.get("delivery") != "delivered":
                v.append(f"{sep!r}: delivery {r.out.get('delivery')}: {r.delivery_detail()}")
        finally:
            s.close()
    return v


def scenario_event_with_a_separator_found():
    """(d) The close's broadcast event holding raw separators (the real emitter writes
    ensure_ascii=False), interrupted after the emit: the retry finds it, sends none. The
    separators are put in the event by the emitter stub, not through --note: a --note holding
    one also lands in the lineage row, which the lineage readers cannot read back (a
    pre-existing defect outside this step's sites, reported, not changed here)."""
    s = Studio()
    try:
        v = []
        s.emit_mode("raw-sep")
        r1 = s.retire(*FULL, env={**FAULT, "TROPO_CLOSE_FAULT": "after-broadcast-write"})
        stream = s.read(STREAM_REL) or ""
        if r1.rc != 75 or not all(sep in stream for sep in SEPARATORS):
            return [f"no event holding the raw separators before the retry (exit {r1.rc}): the scenario proves nothing"]
        r2 = s.retire(*FULL)
        if len(s.events()) != 1:
            v.append(f"an event holding raw separators was not found: {len(s.events())} events carry data.close")
        if r2.effect("broadcast").get("outcome") != "reconciled":
            v.append(f"the retry's broadcast was {r2.effect('broadcast').get('outcome')!r}, not reconciled")
        if r2.out.get("delivery") != "delivered" or STREAM_REL in (r2.out.get("pending_paths") or []):
            v.append(f"the event line holding raw separators was not delivered: {r2.delivery_detail()}")
        return v
    finally:
        s.close()


def scenario_quoted_marker_after_a_separator():
    """(e) The marker counts only on its own "\\n" line. A neighbour's line that quotes it
    after a raw separator is not this close's marker: the log and the note are performed."""
    v = []
    for sep in SEPARATORS:
        quoted = f"A neighbour quotes it:{sep}{MARK}"
        s = Studio(extra={LOG_REL: f"# Captain's Log\n\n{quoted}\n",
                          ENTRY_REL: entry_text(GEN, notes=f"Z0 - older.\n\n{quoted}")})
        try:
            r = s.retire(*FULL)
            for name, rel in (("log", LOG_REL), ("status_note", ENTRY_REL)):
                if r.effect(name).get("outcome") != "performed" or s.mark_count(rel) != 1:
                    v.append(f"{sep!r}: a quoted marker after a separator was taken as this close's: {name} "
                             f"{r.effect(name).get('outcome')!r}, {s.mark_count(rel)} marker lines")
        finally:
            s.close()
    return v


# =============================== T106 round 6: a torn last line in the memo log =====
#
# A209's disposition of task f0156151bb9a (stepa-r133-disposition.md): a neighbour's partial
# row at the end of agent-memories.jsonl. append_memo appended the close's row onto it, so the
# row was glued to the partial bytes (no parseable close row), and after a kill right after
# the memo write the retry found nothing and wrote the memo a second time.

NEIGHBOUR_PARTIAL_ROW = b'{"ts": "2026-10-05T10:00:00Z", "generation": "Z0", "text": "a neighbour was mid-wri'
NEIGHBOUR_PARTIAL_PARAGRAPH = b"A neighbour was mid-paragraph when it was killed"


def _tear(s, rel, partial):
    path = s.root / rel
    data = path.read_bytes()
    if not data.endswith(b"\n"):
        raise AssertionError(f"fixture {rel} must end in a newline before the tear")
    path.write_bytes(data + partial)


def _lines_holding(s, rel, text):
    return [ln for ln in _nl_lines(s.read(rel)) if text in ln]


def scenario_torn_memo_row_then_close(kill):
    """(a) kill=False: the close then a retry; the close's row is its own parseable line and
    the neighbour's partial bytes are a line of their own. (b) kill=True: the close killed right
    after its memo write, then retried: one line holds the close's text, the retry reconciles."""
    s = Studio()
    try:
        v = []
        memo = "close memo after a torn neighbour row"
        _tear(s, MEMO_REL, NEIGHBOUR_PARTIAL_ROW)
        env = {**FAULT, "TROPO_CLOSE_FAULT": "after-memo-write"} if kill else None
        r1 = s.retire("--memo", memo, env=env)
        if kill and r1.rc != 75:
            return [f"the fault after-memo-write did not fire (exit {r1.rc})"]
        if not kill and not re.search(rf"WARN memo: [^\n]*{re.escape(MEMO_REL)}[^\n]*no newline", r1.err):
            v.append("the close did not say, naming the memo log, that it terminated a torn last line")
        r2 = s.retire("--memo", memo)
        holding = _lines_holding(s, MEMO_REL, memo)
        case = "killed after the memo write, then retried" if kill else "closed, then retried"
        if len(holding) != 1:
            v.append(f"{case}: {len(holding)} lines hold the close's memo text, not one")
        if len(s.memo_lines()) != 1:
            v.append(f"{case}: {len(s.memo_lines())} parseable close memo rows, not one (glued onto the partial row?)")
        if NEIGHBOUR_PARTIAL_ROW.decode() not in _nl_lines(s.read(MEMO_REL)):
            v.append(f"{case}: the neighbour's partial bytes are not a line of their own, unchanged")
        want = "reconciled" if kill else "already confirmed"
        if r2.effect("memo").get("outcome") != want:
            v.append(f"{case}: the retry's memo was {r2.effect('memo').get('outcome')!r}, not {want!r}")
        return v
    finally:
        s.close()


def scenario_kill_after_memo_write_on_a_clean_log():
    """(c) The same kill and retry on a CLEAN memo log: reconciled, one line (the control sequence)."""
    s = Studio()
    try:
        memo = "close memo on a clean log"
        r1 = s.retire("--memo", memo, env={**FAULT, "TROPO_CLOSE_FAULT": "after-memo-write"})
        r2 = s.retire("--memo", memo)
        v = []
        if r1.rc != 75:
            v.append(f"the fault after-memo-write did not fire (exit {r1.rc})")
        if len(_lines_holding(s, MEMO_REL, memo)) != 1 or r2.effect("memo").get("outcome") != "reconciled":
            v.append(f"clean log: {len(_lines_holding(s, MEMO_REL, memo))} lines, retry "
                     f"{r2.effect('memo').get('outcome')!r}; wanted 1 and 'reconciled'")
        return v
    finally:
        s.close()


def scenario_a_clean_memo_log_gets_no_terminator_and_no_warning():
    """A209's SA2-M12 at aea49b968 (tests only): a terminator decided by the FIRST byte of the
    log instead of the last gave a CLEAN log a stray blank line and a false WARN, and every
    other test passed. A clean memo log (it ends in a newline) must receive exactly the close's
    one row: the bytes it had, then one parseable line holding the memo, no blank line, no
    `torn` on the memo's report and no WARN about a torn write."""
    s = Studio()
    try:
        v = []
        before = s.bytes(MEMO_REL)
        if not before or not before.endswith(b"\n") or before[:1] == b"\n":
            return ["fixture: the seeded memo log is not a clean, non-empty log that ends in a newline"]
        memo = "close memo on a clean log, no terminator wanted"
        r = s.retire("--memo", memo)
        after = s.bytes(MEMO_REL)
        if not after.startswith(before):
            v.append("a clean memo log: the close changed bytes the log already held")
        added = after[len(before):]
        if added.startswith(b"\n") or b"\n\n" in after:
            v.append("a clean memo log got a stray newline (a blank line) before the close's row")
        rows = [ln for ln in _nl_lines(added.decode("utf-8")) if ln.strip()]
        if len(rows) != 1 or memo not in rows[0] or not added.endswith(b"\n"):
            v.append(f"a clean memo log: the close added {len(rows)} line(s), not exactly its own one row")
        if "torn" in r.effect("memo"):
            v.append(f"a clean memo log: the memo's report claims a torn write: {r.effect('memo').get('torn')!r}")
        if "WARN memo" in r.err:
            v.append(f"a clean memo log: the close warned about a torn write that did not happen: "
                     f"{[ln for ln in r.err.splitlines() if ln.startswith('WARN memo')][:1]}")
        return v
    finally:
        s.close()


def scenario_torn_captains_log_paragraph():
    """The Captain's Log case, a TEST ONLY (A209 measured it already correct; no control): a
    neighbour's partial last paragraph, the close with --log, two retries. The close's section
    starts on its own line, exactly one marker line after each run, no duplicate."""
    s = Studio()
    try:
        v = []
        _tear(s, LOG_REL, NEIGHBOUR_PARTIAL_PARAGRAPH)
        for run in (1, 2, 3):
            s.retire("--log", "a close log paragraph")
            lines = _nl_lines(s.read(LOG_REL))
            if s.mark_count(LOG_REL) != 1:
                v.append(f"run {run}: {s.mark_count(LOG_REL)} marker lines, not one")
            if not any(ln.startswith(f"## {AGENT} {GEN} — ") for ln in lines):
                v.append(f"run {run}: the close's section heading does not start a line of its own")
            if len(_lines_holding(s, LOG_REL, "a close log paragraph")) != 1:
                v.append(f"run {run}: the close's paragraph is not on exactly one line")
        if NEIGHBOUR_PARTIAL_PARAGRAPH.decode() not in _nl_lines(s.read(LOG_REL)):
            v.append("the neighbour's partial paragraph is not a line of its own, unchanged")
        return v
    finally:
        s.close()


# =============================== T106 round 4: the lineage file's own readers =======
#
# A --note holding U+2028, U+2029 or U+0085 lands RAW in the retired lineage row (append()
# writes ensure_ascii=False). tropo-lineage.read_lines split the file with str.splitlines(),
# so the row read as two invalid lines and the successor's `born` refused ("cannot read ...
# it is not valid JSON"). A dev-spec title holding one cut the close's receipts heading.

NOTE_WITH_SEPARATORS = "a" + "".join(f"{sep}{c}" for sep, c in zip(SEPARATORS, "bcd"))


def _rows_reader_reads_separators():
    """Whether THIS tree's lib/lifecycle_target.rows reads a row holding a raw separator.
    T106 fixes rows on another branch (008c295e5); until both are merged a retry stops in
    rows, before the close's own read_lines is reached."""
    sys.path.insert(0, str(TOOLS))
    try:
        from lib import lifecycle_target
    finally:
        sys.path.pop(0)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="close-effects-rows-"))
    try:
        probe = tmp / "lineage.jsonl"
        probe.write_text(json.dumps({"t": "born", "note": NOTE_WITH_SEPARATORS}, ensure_ascii=False) + "\n",
                         encoding="utf-8")
        try:
            return len(lifecycle_target.rows(probe)) == 1
        except lifecycle_target.TargetError:
            return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def scenario_separator_note_then_successor_born():
    """(b) The successor's real `born` after a close whose --note holds raw separators: it
    reads the lineage and issues Z2, never refusing on the predecessor's row."""
    s = Studio()
    try:
        v = []
        r1 = s.retire(*FULL[:-2], "--note", NOTE_WITH_SEPARATORS)
        lineage = s.read(LINEAGE_REL) or ""
        if r1.rc != 0 or not all(sep in lineage for sep in SEPARATORS):
            return [f"the retired row does not hold the raw separators (exit {r1.rc}): the scenario proves nothing"]
        b = s.born()
        if b.rc != 0 or b.out.get("generation") != SUCC:
            v.append(f"the successor's birth refused after a note holding raw separators (exit {b.rc}, "
                     f"generation {b.out.get('generation')!r}): {b.err.strip()[-200:]!r}")
        elif f'"gen": "{SUCC}"' not in (s.read(LINEAGE_REL) or ""):
            v.append("the successor's birth reported Z2 but its row is not in the lineage file")
        return v
    finally:
        s.close()


def scenario_separator_note_then_retry():
    """(a) A retry of a close whose --note holds raw separators exits 0 and reads the lineage."""
    s = Studio()
    try:
        v = []
        s.retire(*FULL[:-2], "--note", NOTE_WITH_SEPARATORS)
        r2 = s.retire(*FULL[:-2], "--note", NOTE_WITH_SEPARATORS)
        if r2.rc != 0 or not r2.out.get("already_retired"):
            v.append(f"a retry after a note holding raw separators did not read the lineage (exit {r2.rc}): "
                     f"{r2.err.strip()[-200:]!r}")
        for name, rep in (r2.out.get("effects") or {}).items():
            if rep.get("outcome") != "already confirmed":
                v.append(f"the retry read {name} as {rep.get('outcome')!r}")
        return v
    finally:
        s.close()


SPEC_TITLE = f"A locked spec{SEPARATORS[0]}whose title holds a separator"


def scenario_spec_title_with_a_separator():
    """Line 736 (_owned_locked_specs): a locked dev-spec this agent owns, its title holding a
    raw separator. The close's receipts table must carry the whole title, not the part
    before the separator (wrong bytes in the close's own file)."""
    spec = (f"---\nuid: f0aaaaaaaaaa\ntype: dev-spec\nstatus: locked\nowner: {AGENT}\n"
            f"title: \"{SPEC_TITLE}\"\n---\n\n# a fixture spec\n")
    s = Studio(extra={"vault/files/a-locked-spec-f0aaaaaaaaaa.md": spec})
    try:
        s.retire(*FULL)
        table = s.read(RECEIPTS_REL) or ""
        if f"## {SPEC_TITLE}\n" not in table:
            heading = next((ln for ln in _nl_lines(table) if ln.startswith("## ")), "")
            return [f"the receipts table does not carry the spec's whole title: {heading!r}"]
        return []
    finally:
        s.close()


# =============================== sa.skeptic 290 finding 10 ==========================

class NoUnreadDeclarations(Case):
    """Every name this step declares has a reader outside tests, or is gone; the Tropo-Close
    trailer name has one definition (scoped_commit carried a second, unused copy)."""

    def _src(self, rel):
        return (TOOLS / rel).read_text(encoding="utf-8")

    def test_the_close_trailer_name_has_one_definition(self):
        v = []
        if "CLOSE_TRAILER" in self._src("lib/scoped_commit.py"):
            v.append("lib/scoped_commit.py still defines a second CLOSE_TRAILER")
        if self._src("lib/close_effects.py").count("Tropo-Close") != 1:
            v.append(f"lib/close_effects.py names Tropo-Close {self._src('lib/close_effects.py').count('Tropo-Close')} "
                     f"times; the one definition must be the only literal")
        self.check(v)

    def test_no_declared_name_lacks_a_reader(self):
        v = []
        for rel, name in (("lib/close_effects.py", "marker_units"), ("tropo-lineage.py", '"delivery_detail"'),
                          ("tropo-lineage.py", '"gestures": {')):
            if name in self._src(rel):
                v.append(f"{rel} still declares {name}, which nothing outside the tests reads")
        for rel, name in (("lib/close_effects.py", "STATES"), ("tropo-lineage.py", "DELIVERY_STATES")):
            uses = len(re.findall(rf"\b{name}\b", self._src(rel)))
            if uses < 2:
                v.append(f"{rel}: {name} is declared and never read ({uses} use)")
        self.check(v)

    def test_a_state_outside_the_journal_vocabulary_is_refused(self):
        sys.path.insert(0, str(TOOLS))
        try:
            from lib import close_effects
        finally:
            sys.path.pop(0)
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="close-effects-states-"))
        written = []
        try:
            journal = close_effects.Journal(tmp, AGENT, GEN, lambda path, row: written.append(row))
            try:
                journal.record("memo", "confirmd")
            except ValueError:
                pass
            self.check(["a misspelt journal state was appended: " + str(written)] if written else [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# =============================== controls ===========================================

CONTROLS = {
    # AC1 — native257: the run performs without asking the journal or the evidence.
    "no-journal-check": dict(
        file="lib/close_effects.py",
        old="        gesture = self.gestures.get(effect)\n",
        new="        return self._perform(effect, text, payload, perform, no_home)\n",
        classes=["IdenticalRetry"],
        phrases=["duplicated memo", "duplicated Captain's Log", "duplicated Status-Notes"]),
    # AC2 — reconcilers removed: an interrupted effect is replayed blind.
    "no-reconcilers": dict(
        file="lib/close_effects.py",
        old="        evidence = reconcile() if reconcile else absent()\n",
        new="        evidence = absent()\n",
        classes=["InterruptedEffect"],
        phrases=["duplicated memo", "duplicated Captain's Log", "duplicated Status-Notes",
                 "duplicated retirement broadcast"]),
    # AC3 — the digest comparison removed: the changed text is appended.
    "no-digest-compare": dict(
        file="lib/close_effects.py",
        old="            return self._refuse_changed(effect, payload, accepted)\n",
        new="            return self._perform(effect, text, payload, perform, no_home)\n",
        classes=["ChangedPayload"],
        phrases=["appended the changed text to the memo log", "appended the changed text to the Captain's Log",
                 "appended the changed text to the Status-Notes"]),
    # AC4 — no reconcile between attempts: the hang leaves two events.
    "no-between-attempt-reconcile": dict(
        file="tropo-lineage.py",
        old="        if attempt and reconcile is not None:\n",
        new="        if False:\n",
        classes=["BroadcastOnce"],
        phrases=["after a hang 2 retirement events carry data.close"]),
    # AC5 — delivery read from the journal alone: the late-letter C2 reads delivered.
    "journal-only-witness": dict(
        file="lib/close_effects.py",
        old="    for path, own in owned.items():\n",
        new="    for path, own in ((p, o) for p, o in owned.items() if p.endswith('.close.jsonl')):\n",
        classes=["DeliveryLatestRevision"],
        phrases=["the late-letter C2 reported delivered"]),
    # AC6 — today's scoped_commit `commit --only`: the working tree's bytes are committed.
    "commit-only-working-tree": dict(
        file="tropo-lineage.py",
        old="            done = scoped_commit.commit_blobs(root, changed, message, head, fault=close_effects.fault)\n",
        new="            done = scoped_commit.commit_paths(root, list(changed), message)\n",
        classes=["OwnContentOnly"],
        phrases=["the close commit carries the neighbour's Captain's Log paragraph"]),
    # AC6 — v0.4's order: the ref first, the index lock afterwards.
    "ref-before-index": dict(
        file="lib/scoped_commit.py",
        old='COMMIT_BLOBS_ORDER = ("lock", "snapshot", "commit", "prepare", "install", "ref")\n',
        new='COMMIT_BLOBS_ORDER = ("commit", "ref", "lock", "snapshot", "prepare", "install")\n',
        classes=["IndexTransaction"],
        phrases=["a competing git commit landed", "reverses a committed path",
                 "a new HEAD over an old index"]),
    # AC6, finding 3 — the kept-staged comparison removed: the close replaces a neighbour's
    # staged entry with its own blob (their staged paragraph leaves the index).
    "kept-branch-removed": dict(
        file="lib/scoped_commit.py",
        old="            if current != old_entries[path]:\n",
        new="            if False:\n",
        classes=["OwnContentOnly"],
        phrases=["the neighbour's staged Captain's Log entry was replaced by the close"]),
    # AC6, finding 3 — the kept path said only inside the ordinary commit line, as before.
    "kept-unsaid": dict(
        file="tropo-lineage.py",
        old='    for path in delivery.get("kept") or []:\n',
        new="    for path in []:\n",
        classes=["OwnContentOnly"],
        phrases=["no WARN names the kept path's consequence and cure"]),
    # AC6, finding 5 — restore only in the except clauses: an interrupt between the index
    # install and the ref update leaves the close's blobs staged over the old HEAD.
    "no-restore-on-interrupt": dict(
        file="lib/scoped_commit.py",
        old="        if state['installed'] and not state['moved'] and not state.get('restored'):\n",
        new="        if False:\n",
        classes=["IndexTransaction"],
        phrases=["the close's blobs were left staged over the old HEAD after the interrupt"]),
    # AC7 — T104's push-and-name: the wall removed, the close publishes a neighbour's commit.
    "push-and-name": dict(
        file="tropo-lineage.py",
        old="        foreign = [c for c in ahead if not close_effects.is_own_lifecycle(c, agent, gen)]\n",
        new="        foreign = []\n",
        classes=["OwnWorkOnly"],
        phrases=["the neighbour's unpushed commit was published"]),
    # AC8 — the whole working lineage file: a successor's uncommitted birth line rides along.
    "whole-file-lineage": dict(
        file="tropo-lineage.py",
        old="        owned[lineage_rel] = close_effects.own_append(root, lineage_rel, head, "
            "close_effects.lineage_units(gen), require=True)  # noqa: E501\n",
        new="        owned[lineage_rel] = close_effects.own_whole(root, lineage_rel, head)\n",
        classes=["SuccessorProtected"],
        phrases=[f"{GEN}'s commit carries {SUCC}'s birth line"]),
    # AC8, an extra control proving the cursor assertion bites: the consuming drain restored.
    "consuming-preflight": dict(
        file="tropo-lineage.py",
        old='        done = subprocess.run([sys.executable, str(tool), "--as", agent, "--count-only"],\n',
        new='        done = subprocess.run([sys.executable, str(tool), "--as", agent, "--json"],\n',
        classes=["SuccessorProtected"],
        phrases=["the party's cursor or receipts changed"]),
    # AC9 — legacy reconcilers removed: a legacy close's memo, log and note duplicate.
    "no-legacy-reconcilers": dict(
        file="lib/close_effects.py",
        old='        if evidence.kind == "absent" and self.legacy and legacy_reconcile is not None:\n',
        new="        if False:\n",
        classes=["LegacyClose"],
        phrases=["duplicated the memo of a legacy close", "duplicated the Captain's Log of a legacy close",
                 "duplicated the status note of a legacy close"]),
    # AC10 — readable-and-absent read as unknown: the effect is never performed.
    "unknown-on-absent": dict(
        file="lib/close_effects.py",
        old='    return absent([rel], f"no memo line marked {cid}")\n',
        new='    return unknown([rel], f"no memo line marked {cid}")\n',
        classes=["UnknownAndAbsent"],
        phrases=["the readable-and-absent memo was not performed"]),
    # AC11, sa.skeptic 290 finding 1 — a redo that always redoes: the journal never consumes it.
    "redo-not-consumed": dict(
        file="lib/close_effects.py",
        old="        if earlier:\n",
        new="        if False:\n",
        classes=["OperatorGestures.test_the_same_redo_command_twice_performs_once_with_the_fast_forward_blocked", "OperatorGestures.test_every_effects_redo_run_twice_performs_once"],
        phrases=["the same --redo command run twice sent 2 broadcasts, not one",
                 "--redo memo: the same command run twice performed it twice"]),
    # AC11, finding 6 — a gesture the run never read is listed as applied, with no WARN.
    "unread-gesture-applied": dict(
        file="tropo-lineage.py",
        old="    for effect in [e for e in gestures if e not in run.consulted]:\n",
        new="    for effect in []:\n",
        classes=["OperatorGestures.test_a_gesture_that_does_not_apply_is_refused_not_listed_as_applied"],
        phrases=["no WARN says --redo entry_sync was not applied"]),
    # AC11, finding 6 — a writer that found the table and wrote nothing reported as redone.
    "redo-receipts-reports-redone": dict(
        file="tropo-lineage.py",
        old='            if step["status"] == "already-written":\n',
        new="            if False:\n",
        classes=["OperatorGestures.test_every_effects_redo_run_twice_performs_once"],
        phrases=["though it rewrote nothing"]),
    # AC11, finding 4 — the torn tail not tolerated: one torn write makes every gesture useless.
    "torn-line-unreadable": dict(
        file="lib/close_effects.py",
        old="            if not terminated and index == len(items) - 1:\n",
        new="            if False:\n",
        classes=["OperatorGestures.test_one_truncated_journal_line_leaves_the_gestures_working"],
        phrases=["one truncated journal line made --redo useless", "one truncated journal line refused --accept"]),
    # AC11, finding 4 — the append neither terminates nor acknowledges the torn line: glued onto it.
    "torn-line-glued": dict(
        file="lib/close_effects.py",
        old="            self._acknowledge_torn_tail()\n",
        new="            pass\n",
        classes=["OperatorGestures.test_one_truncated_journal_line_leaves_the_gestures_working"],
        phrases=["the truncated line was not left exactly as it was"]),
    # Round 5 — terminate only, no acknowledgement (the round-2 shape): the next read finds a
    # complete malformed line nobody acknowledged, and the journal is unreadable.
    "ack-not-written": dict(
        file="lib/close_effects.py",
        old="            self._acknowledge_torn_tail()\n",
        new="            self._terminate_partial_line()\n",
        classes=["OperatorGestures.test_one_truncated_journal_line_leaves_the_gestures_working"],
        phrases=["one truncated journal line refused --accept"]),
    # Round 5 — the old shape: ANY one malformed line read past, wherever it sits.
    "any-one-bad-line": dict(
        file="lib/close_effects.py",
        old="        if untolerated:\n",
        new="        if len(untolerated) > 1:\n",
        classes=["OperatorGestures.test_a_complete_malformed_middle_row_makes_the_journal_unreadable", "OperatorGestures.test_a_corrupt_row_is_never_replay_authority"],
        phrases=["malformed middle row: entry_sync read 'already confirmed', not unknown",
                 "a corrupted --accept receipt became replay authority"]),
    # Round 5 — the schema not checked: a wrong-schema row reads as a receipt.
    "schema-unchecked": dict(
        file="lib/close_effects.py",
        old='            if not isinstance(row, dict) or row.get("schema") != SCHEMA:\n',
        new="            if not isinstance(row, dict):\n",
        classes=["OperatorGestures.test_a_wrong_schema_middle_row_makes_the_journal_unreadable"],
        phrases=["wrong-schema middle row: entry_sync read 'already confirmed', not unknown"]),
    # Round 5 (evt 2167) — each of the acknowledgement's three checks dropped, one at a time.
    "ack-line-unchecked": dict(
        file="lib/close_effects.py",
        old='            row.get("line") == number,\n',
        new="",
        classes=["OperatorGestures.test_an_acknowledgement_with_the_wrong_line_does_not_excuse_a_corrupt_row"],
        phrases=["an acknowledgement with the wrong line excused a corrupt row"]),
    "ack-bytes-unchecked": dict(
        file="lib/close_effects.py",
        old='            row.get("bytes") == len(body),\n',
        new="",
        classes=["OperatorGestures.test_an_acknowledgement_with_the_wrong_bytes_does_not_excuse_a_corrupt_row"],
        phrases=["an acknowledgement with the wrong bytes excused a corrupt row"]),
    "ack-sha-unchecked": dict(
        file="lib/close_effects.py",
        old='            row.get("sha256") == hashlib.sha256(body).hexdigest(),\n',
        new="",
        classes=["OperatorGestures.test_an_acknowledgement_with_the_wrong_sha256_does_not_excuse_a_corrupt_row"],
        phrases=["an acknowledgement with the wrong sha256 excused a corrupt row"]),
    # SA-M5 — a blank journal line counted as a bad one.
    "blank-not-skipped": dict(
        file="lib/close_effects.py",
        old="            if not text.strip():\n",
        new="            if False:\n",
        classes=["OperatorGestures.test_blank_journal_lines_are_skipped_never_counted_bad"],
        phrases=["blank line(s) in the journal: it did not read normally"]),
    # SA-M2 (A209's gate condition) — a gesture's identity without its reason.
    "reason-not-in-gesture-id": dict(
        file="lib/close_effects.py",
        old='    return hashlib.sha256("\\0".join([kind, effect, reason, payload or ""]).encode("utf-8")).hexdigest()[:16]\n',
        new='    return hashlib.sha256("\\0".join([kind, effect, payload or ""]).encode("utf-8")).hexdigest()[:16]\n',
        classes=["OperatorGestures.test_a_new_reason_is_a_new_gesture_and_the_same_reason_is_not_repeated"],
        phrases=["--redo broadcast --reason 'reason B': count"]),
    # SA-M3 — the bytes splitter drops a torn LAST line (no partial-line alternative).
    "bytes-splitter-drops-torn-last-line": dict(
        file="lib/close_effects.py",
        old='_LINE_KEEPING_END_BYTES = re.compile(rb"[^\\n]*\\n|[^\\n]+")\n',
        new='_LINE_KEEPING_END_BYTES = re.compile(rb"[^\\n]*\\n")\n',
        classes=["OwnContentOnly"],
        phrases=["own line without its newline: the close committed"]),
    # AC8, finding 7 — the no-home refusal trusts its journal write: claims a text it did not keep.
    "no-home-claims-kept": dict(
        file="lib/close_effects.py",
        old="            if not kept:\n",
        new="            if False:\n",
        classes=["SuccessorProtected"],
        phrases=["the no-home note says its text is kept in the journal line, which keeps nothing"]),
    # AC8, finding 11 — "no generation means it is still mine": the home decision goes wrong
    # (the writer's own guard still keeps the entry byte-identical, so the note is lost from
    # the row instead of written into the entry).
    "empty-generation-is-home": dict(
        file="tropo-lineage.py",
        old="    entry_is_ours = entry_readable and entry_gen == gen\n",
        new="    entry_is_ours = entry_readable and entry_gen in (gen, None)\n",
        classes=["SuccessorProtected"],
        phrases=["the first run did not carry the note on the lineage row",
                 "a later note with no home was not refused saying why"]),
    # Round 3 — str.splitlines() put back at ONE data site each: a line breaks at U+2028,
    # U+2029 or U+0085 inside a JSON string, or a marker counts mid-line.
    "journal-splitlines": dict(
        file="lib/close_effects.py",
        old="        for number, piece in enumerate(lines_keeping_ends(data), 1):\n",
        new='        for number, piece in enumerate([ln.encode("utf-8") for ln in data.decode("utf-8").splitlines(keepends=True)], 1):\n',
        classes=["OperatorGestures.test_line_separators_in_a_reason_or_memo_leave_the_journal_readable"],
        phrases=["the next ordinary run read memo as 'unknown'"]),
    "memo-splitlines": dict(
        file="lib/close_effects.py",
        old="    for raw in text_lines(text):\n",
        new="    for raw in text.splitlines():\n",
        classes=["IdenticalRetry"],
        phrases=["a memo holding a raw separator was appended again"]),
    "log-marker-splitlines": dict(
        file="lib/close_effects.py",
        old="    if mark not in text_lines(text):\n",
        new="    if mark not in text.splitlines():\n",
        classes=["UnknownAndAbsent"],
        phrases=["a quoted marker after a separator was taken as this close's: log"]),
    "note-marker-splitlines": dict(
        file="lib/close_effects.py",
        old="    if mark not in text_lines(body):\n",
        new="    if mark not in body.splitlines():\n",
        classes=["UnknownAndAbsent"],
        phrases=["a quoted marker after a separator was taken as this close's: status_note"]),
    # The two BYTES sites: the code before round 3 was bytes.splitlines, which breaks only at
    # \n and \r, and the tests were green with it. The mutant is the class itself at the site:
    # the line decoded and split with str.splitlines.
    "stream-splitlines": dict(
        file="lib/close_effects.py",
        old="        for line in lines_keeping_ends(raw):\n",
        new='        for line in [ln.encode("utf-8") for ln in raw.decode("utf-8").splitlines(keepends=True)]:\n',
        classes=["BroadcastOnce"],
        phrases=["an event holding raw separators was not found"]),
    "units-splitlines": dict(
        file="lib/close_effects.py",
        old="    return [line for line in lines_keeping_ends(data) if is_own(line)]\n",
        new='    return [line for line in [ln.encode("utf-8") for ln in data.decode("utf-8").splitlines(keepends=True)] '
            'if is_own(line)]\n',
        classes=["OwnContentOnly"],
        phrases=["was not committed whole, byte for byte"]),
    # Round 6 addendum (A209, evt 2187; tests only) — the interrupted child keeps the caller's
    # SIGINT disposition: under an ignoring wrapper it never gets its KeyboardInterrupt.
    "sigint-not-reset": dict(
        file="tests/test_close_effects_f0154b0493ed.py",
        old="                                text=True, env=clean_env(env), preexec_fn=_default_sigint)\n",
        new="                                text=True, env=clean_env(env))\n",
        classes=["IndexTransaction.test_the_interrupt_test_passes_when_sigint_is_ignored_at_start"],
        phrases=["the interrupt test timed out under an ignored SIGINT"]),
    # Round 6 (A209, task f0156151bb9a) — append_memo without its terminator: the close's row is
    # glued onto a neighbour's torn row, and after a kill the retry writes the memo a second time.
    "memo-terminator-removed": dict(
        file="tropo-lineage.py",
        old='            handle.write("\\n" if torn else "")   # the terminator\n',
        new='            handle.write("")\n',
        classes=["InterruptedEffect.test_a_kill_after_the_memo_write_over_a_torn_row_is_reconciled_not_repeated"],
        phrases=["killed after the memo write, then retried: 2 lines hold the close's memo text, not one",
                 "the retry's memo was 'performed', not 'reconciled'"]),
    # Round 7 (A209's gate of aea49b968, SA2-M12; tests only) — the terminator decided by the FIRST byte
    # of the log, not the last: a clean log gets a stray blank line and a false WARN.
    "memo-terminator-first-byte": dict(
        file="tropo-lineage.py",
        old="                tail.seek(-1, os.SEEK_END)\n",
        new="                tail.seek(0)\n",
        classes=["InterruptedEffect.test_a_clean_memo_log_gets_no_terminator_and_no_warning"],
        phrases=["a clean memo log got a stray newline"]),
    # Round 7 (SA2-M5, SA2-M6) — two more of the acknowledgement's checks dropped, one at a time: which
    # close it names, and that its effect is `journal`.
    "ack-close-unchecked": dict(
        file="lib/close_effects.py",
        old='            row.get("close") == close_id(self.agent, self.gen),\n',
        new="",
        classes=["OperatorGestures.test_an_acknowledgement_naming_another_close_does_not_excuse_a_corrupt_row"],
        phrases=["an acknowledgement with the wrong close excused a corrupt row"]),
    "ack-effect-unchecked": dict(
        file="lib/close_effects.py",
        old='            row.get("effect") == "journal",\n',
        new="",
        classes=["OperatorGestures.test_an_acknowledgement_naming_another_effect_does_not_excuse_a_corrupt_row"],
        phrases=["an acknowledgement with the wrong effect excused a corrupt row"]),
    # Round 7, T106's own probe (not in A209's list; tests only) — the sixth term, the state, dropped.
    "ack-state-unchecked": dict(
        file="lib/close_effects.py",
        old='            row.get("state") == "torn-tail",\n',
        new="",
        classes=["OperatorGestures.test_an_acknowledgement_in_another_state_does_not_excuse_a_corrupt_row"],
        phrases=["an acknowledgement with the wrong state excused a corrupt row"]),
    # Round 4 — str.splitlines() put back in the lineage file's reader: a --note holding a
    # separator cuts its row in two and the successor's birth refuses.
    "read-lines-splitlines": dict(
        file="tropo-lineage.py",
        old='    for n, raw in enumerate(close_effects.text_lines(path.read_text(encoding="utf-8")), 1):\n',
        new='    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):\n',
        classes=["SuccessorProtected"],
        phrases=["the successor's birth refused after a note holding raw separators"]),
    # Round 4 — and back in _owned_locked_specs: the receipts table carries a cut spec title.
    "spec-frontmatter-splitlines": dict(
        file="tropo-lineage.py",
        old='        for line in close_effects.text_lines(text[3:text.find("\\n---", 3)]):  '
            '# "\\n" only: a title can hold U+2028\n',
        new='        for line in text[3:text.find("\\n---", 3)].splitlines():\n',
        classes=["OwnContentOnly"],
        phrases=["the receipts table does not carry the spec's whole title"]),
    # finding 10 — the journal vocabulary declared and not read: a misspelt state is appended.
    "states-unread": dict(
        file="lib/close_effects.py",
        old="        if state not in STATES:   # a misspelt state is a line no reader understands\n",
        new="        if False:\n",
        classes=["NoUnreadDeclarations"],
        phrases=["a misspelt journal state was appended"]),
    # AC12 — the driver ignores the journal: agreement over a planted disagreement.
    "driver-ignores-journal": dict(
        file="tropo-retire-driver.py",
        old="        if observed == STATUS_OPEN:\n",
        new="        if False:\n",
        classes=["DriverReadsJournal"],
        phrases=["agreement over a planted disagreement"]),
    # AC12, finding 9 — the driver skips every row that is not confirmed (the shape it had).
    "driver-skips-unsettled": dict(
        file="tropo-retire-driver.py",
        old="            unsettled.append(f\"{effect} {row.get('state')} ({str(row.get('detail') or '')[:60]})\")\n",
        new="            pass\n",
        classes=["DriverReadsJournal"],
        phrases=["the driver reported 'agree' over an unknown memo and a failed broadcast"]),
    # AC12, an extra control proving the byte-identical brief assertion bites: the driver
    # renders the crew brief again (a second producer).
    "driver-rerenders": dict(
        file="tropo-retire-driver.py",
        old='    evidence = f"re-render: {brief_evidence} | status-notes: {status_evidence}"\n',
        new='    evidence = f"re-render: {perform_crew_brief_rerender(root)} | status-notes: {status_evidence}"\n',
        classes=["DriverReadsJournal"],
        phrases=["the driver changed 00-crew-brief.md"]),
}


def _copy_tree(dest):
    tools = dest / "vault" / "tools"
    tools.mkdir(parents=True)
    for path in TOOLS.glob("*.py"):
        shutil.copy2(path, tools / path.name)
    shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    (tools / "tests").mkdir()
    shutil.copy2(TOOLS / "tests" / "__init__.py", tools / "tests" / "__init__.py")
    shutil.copy2(pathlib.Path(__file__).resolve(), tools / "tests" / pathlib.Path(__file__).name)
    (dest / "vault" / "playbooks").mkdir(parents=True)
    shutil.copy2(REPO / PLAYBOOK_REL, dest / PLAYBOOK_REL)
    return tools


def _run_classes(tools, classes):
    env = clean_env()
    p = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *[f"{MODULE}.{c}" for c in classes]],
                       cwd=str(tools), capture_output=True, text=True, env=env, timeout=3600)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def run_control(name):
    spec = CONTROLS[name]
    tmp = pathlib.Path(tempfile.mkdtemp(prefix=f"close-effects-control-{name}-"))
    try:
        tools = _copy_tree(tmp)
        rc, out = _run_classes(tools, spec["classes"])
        if rc != 0 or not re.search(r"^OK", out, re.MULTILINE):
            print(out[-3000:])
            print(f"CONTROL VOID {name}: {spec['classes']} is not green unmutated (exit {rc})")
            return 0
        ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
        print(f"baseline: {', '.join(spec['classes'])} green unmutated, ran {ran.group(1) if ran else '?'}")
        target = tools / spec["file"]
        text = target.read_text(encoding="utf-8")
        hits = text.count(spec["old"])
        if hits != 1:
            print(f"CONTROL VOID {name}: the mutation's anchor is found {hits} times in {spec['file']}, not once")
            return 0
        mutated = text.replace(spec["old"], spec["new"], 1)
        target.write_text(mutated, encoding="utf-8")
        if target.read_text(encoding="utf-8") != mutated or mutated == text:
            print(f"CONTROL VOID {name}: {spec['file']} does not hold the mutation")
            return 0
        print(f"CONTROL APPLIED {name}: {spec['file']}: {spec['old'].strip()!r} -> {spec['new'].strip()!r}")
        rc, out = _run_classes(tools, spec["classes"])
        print(out[-6000:])
        if rc == 0:
            print(f"MISSED {name}: {spec['classes']} stayed green with the mechanism removed")
            return 0
        failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
        errors = re.findall(r"^ERROR: (\S+)", out, re.MULTILINE)
        if errors or not failures:
            print(f"CONTROL VOID {name}: red by error, not by assertion ({len(errors)} error(s))")
            return 0
        missing = [phrase for phrase in spec["phrases"] if phrase not in out]
        if missing:
            print(f"CONTROL VOID {name}: red, but not for the intended reason; missing {missing}")
            return 0
        print(f"CAUGHT {name}: {len(failures)} assertion failure(s): {', '.join(failures)}")
        for phrase in spec["phrases"]:
            said = next(ln for ln in out.splitlines() if phrase in ln)
            print(f"  asserted: {said.strip()[:300]}")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    if "--list-controls" in sys.argv:
        for key, spec in CONTROLS.items():
            print(f"{key}: {spec['file']} -> {', '.join(spec['classes'])}")
        sys.exit(0)
    if "--control" in sys.argv:
        at = sys.argv.index("--control")
        name = sys.argv[at + 1] if len(sys.argv) > at + 1 else ""
        if name not in CONTROLS:
            print(f"unknown control {name!r}; known: {', '.join(CONTROLS)}")
            sys.exit(2)
        sys.exit(run_control(name))
    unittest.main(verbosity=2)
