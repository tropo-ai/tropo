#!/usr/bin/env python3
"""f0154b0493ed step B: a memory fold the machine publishes and recovers (AC13 to AC20).

Every scenario builds a scratch Studio (a memory folder shaped like a real agent's: frontmatter
with the fold fields, Top-of-Mind pins that link entry files, a jsonl log with a blank line) and
drives the REAL command line, `tropo-memory-fold.py`, in subprocesses: the lock is a real fcntl
lock on <memory dir>/.fold.lock, kills are real exits at named fault points, and races are two
real processes with one paused inside its critical section. Nothing is mocked. Each scenario
returns a list of violations; empty is good.

    cd vault/tools && python3 -B -m unittest tests.test_memory_fold_f0154b0493ed.<Class> -v
    cd vault/tools && python3 -B tests/test_memory_fold_f0154b0493ed.py --control <name>
    cd vault/tools && python3 -B tests/test_memory_fold_f0154b0493ed.py --list-controls

A CONTROL is a one-line mutant of a temporary copy of the tool. The runner proves the criterion's
scenarios green on the unmutated copy first, asserts the mutation applies exactly once, prints
`CONTROL APPLIED`, runs the scenarios on the mutant, and judges the violations against the phrase
that names the mechanism the mutant removes. Exit 1: CAUGHT, red for the intended reason (the
expected outcome). Exit 0: MISSED, the scenario stayed green. A baseline that is not green, a
mutation that does not apply, or a red for some other reason prints `CONTROL REFUSED` or
`CONTROL DID NOT APPLY` and exits 2, which tropo-verify reads as a control that did not aim.

Test hooks (read by lib/memory_fold.py only when TROPO_TEST_FAULTS=1): TROPO_FOLD_FAULT kills at
a point; TROPO_FOLD_PAUSE/TROPO_FOLD_PAUSE_DIR pause inside a critical section; TROPO_FOLD_NOW
fixes the clock. Run this file with PYTHONPATH unset.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]

# Telemetry stays out of every tree, whichever runner loads this file (tests/__init__.py does the
# same for `-m unittest`; a script run of this file never imports the package).
if not os.environ.get("TROPO_TELEMETRY_ROOT"):
    os.environ["TROPO_TELEMETRY_ROOT"] = tempfile.mkdtemp(prefix="memfold-telemetry-")
os.environ["TROPO_ORIGIN"] = "test"

AGENT = "talos"
GEN = "T106"
BY = "talos-t106"
MEM_REL = f"agents/{AGENT}/.tropo-capsule/memory"
SURFACE_REL = MEM_REL + "/agent-memory.md"
LOG_REL = MEM_REL + "/agent-memories.jsonl"
RECEIPTS_REL = MEM_REL + "/folds.jsonl"
TERMINAL = ("published", "superseded", "unknown")
DAY1 = "2026-10-05T23:50:00Z"
DAY2 = "2026-10-06T00:10:00Z"

SURFACE = """---
agent: talos
generation: T106
last_curated: 2026-10-01
last_curated_generation: T105
last_curated_boundary: 6
curated_by: talos-t105 (post-retirement self-fold)
spec_version: "3.0"
fold_notes: history/g-t105-fold-notes.md
---

# Talos — Agent Memory (v3 surface)

## §Top-of-Mind

*One line per pin: the rule, then [times reinforced, last generation], then the entry that holds the story.*

1. Grep every reader before changing a rule; a fixture that builds through a rule is a reader of it. [x23, last T104] · [t44](entries/t44.md)
2. A control must reach the code: commit first, prove the baseline green, assert the mutation took. [x17, last T101] · [t37](entries/t37.md)
3. Every claim names its receipt or says unchecked. [x11, last T102] · [f015a](entries/f015a.md)

## §Topics

*Read on need.*

- [t53](entries/t53.md) · concurrent stash/reset is the lethal shared-checkout class
- [t55](entries/t55.md) · a Path default binds at import time

## §History

- Pre-fold snapshots and fold notes live in history/.
"""
ENTRIES = ("t44.md", "t37.md", "f015a.md", "t53.md", "t55.md", "t106.md", "t107.md")
PIN3 = "3. Every claim names its receipt or says unchecked. [x11, last T102] · [f015a](entries/f015a.md)"
NEW_PIN = "4. A fold is also a read of the lineage's recent work. [x1, last T106] · [t106](entries/t106.md)"
SUCCESSOR_PIN = "5. Claim on the bus before the first edit. [x1, last T107] · [t107](entries/t107.md)"
DELETED = "- [t55](entries/t55.md) · a Path default binds at import time"
OLD_WORDING = ("2. A control must reach the code: commit first, prove the baseline green, assert the "
               "mutation took. [x17, last T101] · [t37](entries/t37.md)")
NEW_WORDING = ("2. A control must reach the code: commit first, prove the baseline green, assert the "
               "mutation took exactly once. [x18, last T107] · [t37](entries/t37.md)")
TOM, TOPICS, HISTORY = "## §Top-of-Mind", "## §Topics", "## §History"


def log_line(i: int, gen: str = "T106") -> str:
    return json.dumps({"ts": "2026-10-04", "generation": gen, "kind": "procedural",
                       "uid": f"{gen.lower()}-note-{i}", "note": f"lesson {i} of {gen}"})


#: Ten newline-terminated lines, the fifth blank: N counts it. The surface's boundary is 6.
LOG = [log_line(i) for i in range(1, 5)] + [""] + [log_line(i) for i in range(6, 11)]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def child_env(extra=None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
    env["TROPO_TEST_FAULTS"] = "1"
    for key in ("TROPO_FOLD_FAULT", "TROPO_FOLD_PAUSE", "TROPO_FOLD_PAUSE_DIR", "TROPO_FOLD_NOW"):
        env.pop(key, None)
    env.update(extra or {})
    return env


def fm_value(text: str, key: str):
    block = re.match(r"---\n(.*?)\n---", text, re.S)
    found = None
    for line in (block.group(1).splitlines() if block else []):
        if line.startswith(key + ":"):
            found = line.split(":", 1)[1].strip()
    return found


def folded(text: str) -> str:
    """The fold's own rewrite of a surface: one pin reinforced, one new pin from the window, and a
    boundary the tool must overwrite. Composed from whatever text it is given, so a draft built
    from the live surface keeps a successor's edits and one built from the snapshot does not."""
    text = text.replace("[x23, last T104]", "[x24, last T106]")
    text = re.sub(r"^last_curated_boundary: .*$", "last_curated_boundary: 999", text, count=1, flags=re.M)
    return text.replace(PIN3 + "\n", PIN3 + "\n" + NEW_PIN + "\n", 1)


class Scratch:
    """A scratch Studio holding one agent's memory folder, shaped like a real one."""

    def __init__(self, partial_tail: str = "", surface: str = SURFACE):
        self.base = Path(tempfile.mkdtemp(prefix="memfold-"))
        self.root = self.base / "studio"
        (self.root / "vault").mkdir(parents=True)
        self.mem = self.root / MEM_REL
        (self.mem / "entries").mkdir(parents=True)
        (self.mem / "history").mkdir()
        for name in ENTRIES:
            (self.mem / "entries" / name).write_text(f"# {name}\n\nThe story behind the pin.\n", encoding="utf-8")
        self.surface.write_text(surface, encoding="utf-8")
        self.log.write_text("\n".join(LOG) + "\n" + partial_tail, encoding="utf-8")
        (self.root / "agents" / AGENT / "lineage.jsonl").write_text(
            '{"t": "born", "gen": "T105", "ts": "2026-10-01T00:00:00Z"}\n'
            '{"t": "born", "gen": "T106", "ts": "2026-10-03T00:00:00Z"}\n', encoding="utf-8")
        self.drafts = self.base / "drafts"
        self.drafts.mkdir()
        self.pause_dir = self.base / "pause"
        self.pause_dir.mkdir()

    surface = property(lambda self: self.root / SURFACE_REL)
    log = property(lambda self: self.root / LOG_REL)
    receipts = property(lambda self: self.root / RECEIPTS_REL)

    def cmd(self, tools, *args):
        return [sys.executable, "-B", str(Path(tools) / "tropo-memory-fold.py"), "--root", str(self.root),
                "--json", *args]

    def fold(self, tools, *args, env=None, timeout=90):
        p = subprocess.run(self.cmd(tools, *args), capture_output=True, text=True, timeout=timeout,
                           env=child_env(env))
        return p.returncode, _parse(p.stdout), p.stderr

    def start(self, tools, *args, env=None):
        return subprocess.Popen(self.cmd(tools, *args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=child_env(env))

    def begin(self, tools, by=BY, env=None):
        return self.fold(tools, "begin", "--agent", AGENT, "--by", by, env=env)

    def publish(self, tools, fold, draft, env=None):
        return self.fold(tools, "publish", "--fold", fold, "--draft", str(draft), env=env)

    def status(self, tools):
        return self.fold(tools, "status", "--agent", AGENT)

    def reconcile(self, tools):
        return self.fold(tools, "reconcile", "--agent", AGENT)

    def draft(self, text: str, name: str = "draft.md") -> Path:
        path = self.drafts / name
        path.write_text(text, encoding="utf-8")
        return path

    def text(self) -> str:
        return self.surface.read_text(encoding="utf-8")

    def rows(self) -> list:
        if not self.receipts.exists():
            return []
        return [json.loads(l) for l in self.receipts.read_text(encoding="utf-8").splitlines() if l.strip()]

    def lines_of(self, fold) -> list:
        return [r for r in self.rows() if r["fold"] == fold]

    def tree(self) -> dict:
        """Every file and folder under the Studio, with its bytes' sha256 (folders as 'dir')."""
        out = {}
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root).as_posix()
            out[rel] = "dir" if path.is_dir() else sha(path.read_bytes())
        return out

    def successor_adds_pin(self):
        text = self.text()
        assert text.count(PIN3 + "\n") == 1
        self.surface.write_text(text.replace(PIN3 + "\n", PIN3 + "\n" + SUCCESSOR_PIN + "\n"), encoding="utf-8")

    def successor_deletes_and_rewords(self):
        text = self.text()
        assert text.count(DELETED + "\n") == 1 and text.count(OLD_WORDING) == 1
        self.surface.write_text(text.replace(DELETED + "\n", "").replace(OLD_WORDING, NEW_WORDING),
                                encoding="utf-8")

    def close(self):
        shutil.rmtree(self.base, ignore_errors=True)


def _parse(stdout: str) -> dict:
    try:
        out = json.loads(stdout)
    except ValueError:
        return {"unparsed": stdout[-400:]}
    return out if isinstance(out, dict) else {"unparsed": stdout[-400:]}


def changed(before: dict, after: dict) -> list:
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def after_terminal(rows: list) -> list:
    """Every receipt line that follows a terminal line of the same fold."""
    seen, out = {}, []
    for r in rows:
        if r["fold"] in seen:
            out.append(f"fold {r['fold']}: {r['state']} appended after {seen[r['fold']]}")
        if r["state"] in TERMINAL:
            seen.setdefault(r["fold"], r["state"])
    return out


def wait_for(path: Path, proc, seconds: float = 30.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists():
            return True
        if proc.poll() is not None:
            return path.exists()
        time.sleep(0.02)
    return False


def race(s: Scratch, tools, first: list, point: str, second: list, env=None, hold: float = 4.0):
    """Run `first` paused at `point` inside its critical section, start `second`, hold, release.

    `hold` is how long the second process gets to finish while the first is paused. Under the lock
    it cannot finish at all, so the length costs only wall time there; without the lock (a mutant)
    it finishes in well under a second, and the margin keeps a loaded host from hiding that.
    Returns (rc1, out1, rc2, out2, second_finished_while_first_held, note)."""
    env1 = dict(env or {}, TROPO_FOLD_PAUSE=point, TROPO_FOLD_PAUSE_DIR=str(s.pause_dir))
    p1 = s.start(tools, *first, env=env1)
    if not wait_for(s.pause_dir / (point + ".reached"), p1):
        p1.kill()
        out1, err1 = p1.communicate()
        return p1.returncode, _parse(out1), None, {}, None, f"the first process never reached {point}: {err1[-300:]}"
    p2 = s.start(tools, *second, env=env)
    try:
        p2.wait(timeout=hold)
        finished = True
    except subprocess.TimeoutExpired:
        finished = False
    (s.pause_dir / (point + ".go")).write_text("go", encoding="utf-8")
    out1, err1 = p1.communicate(timeout=90)
    out2, err2 = p2.communicate(timeout=90)
    return p1.returncode, _parse(out1), p2.returncode, _parse(out2), finished, (err1 + err2)[-400:]


# ═══════════════════════════════ AC13: the boundary is fixed at begin ═══════════════════════════
def scenario_boundary_fixed(tools) -> list:
    """N counts the newline-terminated lines at begin (the blank one included) and excludes a
    trailing partial line, which is reported. Lines appended after begin stay above N; publish
    writes last_curated_boundary: N over a draft that says 999; the next begin reads N."""
    s = Scratch(partial_tail='{"ts": "2026-10-05", "generation": "T106", "kind": "proce')
    try:
        v = []
        rc, out, err = s.begin(tools)
        if rc != 0:
            return [f"begin exited {rc}: {err[-300:]}"]
        if out.get("boundary") != 10:
            v.append(f"begin fixed N={out.get('boundary')}, not 10 (the newline-terminated lines at begin, "
                     f"the blank one counted, the partial tail excluded)")
        if not out.get("partial_tail_bytes") or not any("partial line" in w for w in out.get("warnings", [])):
            v.append("begin did not report the trailing partial line it excluded")
        if [w["line"] for w in out.get("window", [])] != [7, 8, 9, 10] or out.get("prior_boundary") != 6:
            v.append(f"begin showed lines {[w['line'] for w in out.get('window', [])]} from prior boundary "
                     f"{out.get('prior_boundary')}, not 7..10 from 6")
        fold = out["fold"]
        with s.log.open("a", encoding="utf-8") as handle:   # the writer finishes its line, the successor pins
            handle.write('dural", "note": "finished after begin"}\n' + log_line(1, "T107") + "\n")
        rc, out, err = s.publish(tools, fold, s.draft(folded(s.text())))
        if rc != 0 or out.get("status") != "published":
            return v + [f"publish exited {rc} ({out.get('status')}): {out.get('reason')} {err[-200:]}"]
        written = fm_value(s.text(), "last_curated_boundary")
        if written != "10":
            successor_lines = "11..%s" % written if written and written.isdigit() and int(written) > 10 else "?"
            v.append(f"publish wrote last_curated_boundary {written}: it marks the successor's line(s) "
                     f"{successor_lines} folded, though they were appended after begin fixed N=10")
        if "999" in s.text():
            v.append("the draft's own boundary (999) survived publish")
        rc, out, err = s.begin(tools, by="talos-t107")
        if out.get("prior_boundary") != 10:
            v.append(f"the next begin read prior boundary {out.get('prior_boundary')}, not 10")
        if [w["line"] for w in out.get("window", [])][:1] != [11]:
            v.append("the next begin's window does not start at line 11, the first line appended after begin")
        return v
    finally:
        s.close()


def scenario_fallback_boundary(tools) -> list:
    """With no frontmatter boundary, the prior boundary is read from the last jsonl marker row."""
    s = Scratch(surface=SURFACE.replace("last_curated_boundary: 6\n", ""))
    try:
        lines = LOG[:3] + [json.dumps({"kind": "fold-boundary", "boundary_marker": True})] + LOG[3:]
        s.log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rc, out, err = s.begin(tools)
        v = []
        if rc != 0:
            return [f"begin exited {rc}: {err[-300:]}"]
        if (out.get("prior_boundary"), out.get("boundary")) != (4, 11):
            v.append(f"prior boundary {out.get('prior_boundary')} and N {out.get('boundary')}, not 4 (the "
                     f"marker row's line) and 11")
        if "marker" not in str(out.get("prior_boundary_basis")):
            v.append(f"the basis does not say the marker-row fallback: {out.get('prior_boundary_basis')}")
        return v
    finally:
        s.close()


class BoundaryFixedAtBegin(unittest.TestCase):
    def test_n_is_fixed_at_begin_and_written_by_the_tool(self):
        self.assertEqual([], scenario_boundary_fixed(TOOLS))

    def test_prior_boundary_falls_back_to_jsonl_marker_rows(self):
        self.assertEqual([], scenario_fallback_boundary(TOOLS))


# ═══════════════════════════════ AC14: snapshot first, create-only ══════════════════════════════
def scenario_snapshot_recorded(tools) -> list:
    s = Scratch(partial_tail='{"partial": ')
    try:
        before = s.surface.read_bytes()
        rc, out, err = s.begin(tools)
        if rc != 0:
            return [f"begin exited {rc}: {err[-300:]}"]
        v = []
        want = f"{MEM_REL}/history/agent-memory-pre-{GEN}-fold-1.md"
        snap = s.root / want
        if out["snapshot"]["path"] != want or not snap.is_file():
            return [f"the snapshot is {out['snapshot']['path']}, not {want} on disk"]
        if snap.read_bytes() != before:
            v.append("the snapshot is not the surface verbatim")
        receipt = s.lines_of(out["fold"])[0]
        if receipt["snapshot"] != {"path": want, "sha256": sha(before)}:
            v.append(f"the begun receipt records the snapshot as {receipt['snapshot']}")
        log = s.log.read_bytes()
        first_n = log[:log.rfind(b"\n") + 1]
        if receipt["log"] != {"path": LOG_REL, "sha256_first_n": sha(first_n)}:
            v.append(f"the begun receipt records the log as {receipt['log']}, not its path and the sha256 of "
                     f"its first N lines")
        if receipt["prior_sha256"] != sha(before):
            v.append("prior_sha256 is not the surface's sha256 at begin")
        return v
    finally:
        s.close()


def _snapshot_refusal(tools, spoil, phrase, label) -> list:
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        if rc != 0:
            return [f"begin exited {rc}: {err[-300:]}"]
        fold, snap = out["fold"], s.root / out["snapshot"]["path"]
        draft = s.draft(folded(s.text()))
        spoil(snap)
        surface, receipts, ino = s.surface.read_bytes(), s.receipts.read_bytes(), s.surface.stat().st_ino
        rc, out, err = s.publish(tools, fold, draft)
        v = []
        if s.surface.read_bytes() != surface or s.surface.stat().st_ino != ino:
            v.append(f"publish replaced the surface over a snapshot that {label}")
        if s.receipts.read_bytes() != receipts:
            v.append(f"publish wrote a receipt over a snapshot that {label}")
        reason = str(out.get("reason"))
        if rc != 10 or phrase not in reason or f"agent-memory-pre-{GEN}-fold-1.md" not in reason:
            v.append(f"publish over a snapshot that {label} was not refused naming it: exit {rc}, "
                     f"{out.get('reason') or out.get('status')} {err[-200:]}")
        return v
    finally:
        s.close()


def scenario_snapshot_mismatch(tools) -> list:
    def tamper(snap):
        with snap.open("a", encoding="utf-8") as handle:
            handle.write("- a line nobody wrote into the surface\n")
    return _snapshot_refusal(tools, tamper, "does not match its recorded sha256",
                             "does not match its recorded sha256")


def scenario_snapshot_missing(tools) -> list:
    return _snapshot_refusal(tools, lambda snap: snap.rename(snap.with_suffix(".moved")), "is missing",
                             "is missing")


class SnapshotFirst(unittest.TestCase):
    def test_begin_writes_the_snapshot_verbatim_and_records_it_and_the_log(self):
        self.assertEqual([], scenario_snapshot_recorded(TOOLS))

    def test_publish_refuses_a_missing_snapshot(self):
        self.assertEqual([], scenario_snapshot_missing(TOOLS))

    def test_publish_refuses_a_snapshot_that_does_not_match(self):
        self.assertEqual([], scenario_snapshot_mismatch(TOOLS))


# ═══════════════════════ AC15: a successor's concurrent edit is never lost or undone ═════════════
def _after_successor_edits(tools):
    s = Scratch()
    rc, out, err = s.begin(tools)
    if rc != 0:
        s.close()
        raise AssertionError(f"begin exited {rc}: {err[-300:]}")
    s.successor_adds_pin()
    s.successor_deletes_and_rewords()
    return s, out["fold"]


def _refused_naming(tools, make_draft, needles, label) -> list:
    s, fold = _after_successor_edits(tools)
    try:
        before, ino = s.tree(), s.surface.stat().st_ino
        rc, out, err = s.publish(tools, fold, s.draft(make_draft(s)))
        v = []
        if rc == 0:
            v.append(f"{label} was published")
            return v
        details = "\n".join(out.get("details", []))
        for needle in needles:
            if needle not in details:
                v.append(f"the refusal of {label} does not name {needle!r}: {details[:400]}")
        if changed(before, s.tree()) or s.surface.stat().st_ino != ino:
            v.append(f"refusing {label} wrote {changed(before, s.tree())}")
        return v
    finally:
        s.close()


def scenario_concurrent(tools) -> list:
    v = []
    # A draft that lacks the added pin.
    v += _refused_naming(tools, lambda s: folded(s.text()).replace(SUCCESSOR_PIN + "\n", ""),
                         [SUCCESSOR_PIN, TOM, "ADD"], "a draft that drops the successor's pin")
    # A draft that has the pin, but in another section.
    v += _refused_naming(tools, lambda s: folded(s.text()).replace(SUCCESSOR_PIN + "\n", "").replace(
        HISTORY + "\n", HISTORY + "\n\n" + SUCCESSOR_PIN + "\n"), [SUCCESSOR_PIN, TOM],
        "a draft that moves the successor's pin out of its section")
    # A draft that still carries the line the successor deleted.
    vs = _refused_naming(tools, lambda s: folded(s.text()).replace(
        "- [t53](entries/t53.md)", DELETED + "\n- [t53](entries/t53.md)"), [DELETED, TOPICS, "REMOVE"],
        "a draft that resurrects the line the successor deleted")
    v += vs
    # A draft that still carries the old wording of the line the successor reworded.
    v += _refused_naming(tools, lambda s: folded(s.text()).replace(NEW_WORDING, OLD_WORDING),
                         [OLD_WORDING, NEW_WORDING, TOM], "a draft that undoes the successor's rewording")
    # The draft that keeps every change publishes, and the receipt records what it kept.
    s, fold = _after_successor_edits(tools)
    try:
        rc, out, err = s.publish(tools, fold, s.draft(folded(s.text())))
        if rc != 0:
            return v + [f"the draft that keeps every successor change was refused: {out.get('reason')} "
                        f"{out.get('details')} {err[-200:]}"]
        text = s.text()
        if SUCCESSOR_PIN not in text or NEW_WORDING not in text or DELETED in text or OLD_WORDING in text:
            v.append("the published surface does not hold the successor's changes")
        published = s.lines_of(fold)[-1]
        carried = {(c["section"], c["line"]) for c in published.get("concurrent_carried") or []}
        removed = {(c["section"], c["line"]) for c in published.get("concurrent_removed") or []}
        if carried != {(TOM, SUCCESSOR_PIN), (TOM, NEW_WORDING)}:
            v.append(f"the receipt's concurrent_carried is {sorted(carried)}")
        if removed != {(TOPICS, DELETED), (TOM, OLD_WORDING)}:
            v.append(f"the receipt's concurrent_removed is {sorted(removed)}")
    finally:
        s.close()
    return v


class ConcurrentSuccessorEdit(unittest.TestCase):
    def test_a_successors_add_delete_and_reword_are_kept_or_the_draft_is_refused(self):
        self.assertEqual([], scenario_concurrent(TOOLS))


# ═══════════════════════ AC16: an interrupted publish is recovered first ═════════════════════════
KILL_AFTER_REPLACE = {"TROPO_FOLD_FAULT": "after-replace-before-published"}
KILL_BEFORE_REPLACE = {"TROPO_FOLD_FAULT": "after-publishing-before-replace"}


def _begun_and_killed(tools, kill, surface=SURFACE):
    s = Scratch(surface=surface)
    rc, out, err = s.begin(tools)
    if rc != 0:
        s.close()
        raise AssertionError(f"begin exited {rc}: {err[-300:]}")
    fold = out["fold"]
    draft = s.draft(folded(s.text()))
    rc, out, err = s.publish(tools, fold, draft, env=kill)
    if rc != 75:
        s.close()
        raise AssertionError(f"the publish was not killed at {kill}: exit {rc} {err[-300:]}")
    return s, fold, draft


def _label(s, tools, fold):
    rc, out, err = s.status(tools)
    return next((f["status"] for f in out.get("folds", []) if f["fold"] == fold), None)


def scenario_killed_after_replace(tools) -> list:
    s, fold, draft = _begun_and_killed(tools, KILL_AFTER_REPLACE)
    try:
        v = []
        if fm_value(s.text(), "last_fold") != fold:
            v.append("the kill came before the replace (the scenario proves nothing)")
        if _label(s, tools, fold) != "published-unreceipted":
            v.append(f"status reports {_label(s, tools, fold)!r}, not published-unreceipted")
        rc, out, err = s.reconcile(tools)
        last = s.lines_of(fold)[-1]
        if (last["state"], last.get("reconciled")) != ("published", True):
            v.append(f"reconcile appended {last['state']} reconciled={last.get('reconciled')}, not published "
                     f"with reconciled: true")
        if _label(s, tools, fold) != "published":
            v.append(f"after reconcile status reports {_label(s, tools, fold)!r}")
        return v
    finally:
        s.close()


def scenario_direct_retry(tools) -> list:
    s, fold, draft = _begun_and_killed(tools, KILL_AFTER_REPLACE)
    try:
        v = []
        surface, ino = s.surface.read_bytes(), s.surface.stat().st_ino
        rc, out, err = s.publish(tools, fold, draft)
        if s.surface.stat().st_ino != ino or s.surface.read_bytes() != surface:
            v.append("the direct retry replaced the surface a second time")
        states = [r["state"] for r in s.lines_of(fold)]
        if states.count("publishing") != 1:
            v.append(f"the direct retry appended a second publishing receipt: {states}")
        if not any(c["fold"] == fold and c["to"] == "published" for c in out.get("classified", [])):
            v.append(f"the direct retry did not classify the publishing fold first: {out.get('classified')}")
        if rc != 0 or out.get("status") != "already-published":
            v.append(f"the direct retry with the same draft reports {out.get('status')!r} (exit {rc}), not "
                     f"already published")
        if states[-1:] != ["published"] or s.lines_of(fold)[-1].get("reconciled") is not True:
            v.append(f"the receipts end {states}, not with the reconciled published line")
        before = s.tree()
        rc, out, err = s.publish(tools, fold, s.draft(folded(s.text()) + "\n- a different draft\n", "other.md"))
        if rc != 10 or "already published" not in str(out.get("reason")):
            v.append(f"a changed draft for the published fold was not refused: exit {rc} {out.get('status')}")
        if changed(before, s.tree()):
            v.append(f"refusing the changed draft wrote {changed(before, s.tree())}")
        return v
    finally:
        s.close()


def scenario_killed_before_replace(tools) -> list:
    """The prior surface already carries the boundary, curator and generation this fold would
    write: none of them may be read as evidence that it published."""
    same = SURFACE.replace("last_curated_boundary: 6", "last_curated_boundary: 10").replace(
        "last_curated_generation: T105", "last_curated_generation: T106").replace(
        "curated_by: talos-t105 (post-retirement self-fold)", "curated_by: talos-t106")
    s, fold, draft = _begun_and_killed(tools, KILL_BEFORE_REPLACE, surface=same)
    try:
        v = []
        if s.surface.read_bytes() != same.encode("utf-8"):
            v.append("the surface changed although the kill came before the replace")
        if _label(s, tools, fold) != "begun-not-published":
            v.append(f"status reports {_label(s, tools, fold)!r}, not begun-not-published")
        s.reconcile(tools)
        states = [r["state"] for r in s.lines_of(fold)]
        if "published" in states:
            v.append(f"a fold killed before the replace was marked published: {states}")
        if states[-1:] != ["begun"]:
            v.append(f"reconcile did not return the fold to begun (not replaced): {states}")
        rc, out, err = s.publish(tools, fold, draft)
        if rc != 0 or out.get("status") != "published" or fm_value(s.text(), "last_fold") != fold:
            v.append(f"the fold could not be published after the interruption: {out.get('reason')}")
        return v
    finally:
        s.close()


def scenario_unreceipted_then_begin(tools) -> list:
    s, fold, draft = _begun_and_killed(tools, KILL_AFTER_REPLACE)
    try:
        v = []
        rc, out, err = s.begin(tools, by="talos-t107")
        if rc != 0:
            return [f"the next begin exited {rc}: {err[-300:]}"]
        rows = s.rows()
        first_published = next((i for i, r in enumerate(rows) if r["fold"] == fold and r["state"] == "published"), None)
        next_begun = next((i for i, r in enumerate(rows) if r["fold"] == out["fold"] and r["state"] == "begun"), None)
        if first_published is None or next_begun is None or first_published > next_begun:
            v.append(f"F1 was not classified before F2 began: published at {first_published}, F2 begun at "
                     f"{next_begun}")
        if any(r["fold"] == fold and r["state"] == "superseded" for r in rows):
            v.append("the unreceipted F1 was superseded instead of classified")
        return v
    finally:
        s.close()


def scenario_later_fold_hides(tools) -> list:
    s, fold, draft = _begun_and_killed(tools, KILL_AFTER_REPLACE)
    try:
        v = []
        hand = s.text().replace(f"last_fold: {fold}\n", "").replace(NEW_PIN, "4. A hand fold's own words.")
        s.surface.write_text(hand, encoding="utf-8")             # a later fold replaced the surface
        if _label(s, tools, fold) != "unknown":
            v.append(f"after a later replacement status reports {_label(s, tools, fold)!r}, not unknown")
        s.reconcile(tools)
        states = [r["state"] for r in s.lines_of(fold)]
        if states[-1:] != ["unknown"] or "begun" in states[1:]:
            v.append(f"reconcile recorded {states}: a hidden fold must be unknown, never not-replaced")
        return v
    finally:
        s.close()


class InterruptedPublish(unittest.TestCase):
    def test_killed_after_the_replace_status_then_reconcile(self):
        self.assertEqual([], scenario_killed_after_replace(TOOLS))

    def test_a_direct_retry_classifies_first_then_reports_already_published(self):
        self.assertEqual([], scenario_direct_retry(TOOLS))

    def test_killed_before_the_replace_is_never_marked_published(self):
        self.assertEqual([], scenario_killed_before_replace(TOOLS))

    def test_an_unreceipted_fold_is_classified_before_the_next_begin(self):
        self.assertEqual([], scenario_unreceipted_then_begin(TOOLS))

    def test_a_fold_hidden_by_a_later_replacement_is_unknown(self):
        self.assertEqual([], scenario_later_fold_hides(TOOLS))


# ═══════════════════════ AC17: every link resolves before the revision is visible ════════════════
def scenario_links(tools) -> list:
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        fold = out["fold"]
        broken = folded(s.text()).replace(NEW_PIN, NEW_PIN + " · [later](entries/never-written.md)")
        before, ino = s.tree(), s.surface.stat().st_ino
        rc, out, err = s.publish(tools, fold, s.draft(broken))
        v = []
        if rc == 0:
            v.append("a draft linking a file not on disk was published")
        elif "entries/never-written.md" not in "\n".join(out.get("details", [])):
            v.append(f"the refusal does not name the link: {out.get('details')}")
        if rc != 0 and (changed(before, s.tree()) or s.surface.stat().st_ino != ino):
            v.append(f"the refusal wrote {changed(before, s.tree())}")
        if rc != 0:
            rc, out, err = s.publish(tools, fold, s.draft(folded(s.text()), "good.md"))
            if rc != 0:
                v.append(f"a draft whose links all resolve was refused: {out.get('reason')} {out.get('details')}")
        return v
    finally:
        s.close()


class LinksResolve(unittest.TestCase):
    def test_a_link_to_a_file_not_on_disk_is_refused_and_the_surface_untouched(self):
        self.assertEqual([], scenario_links(TOOLS))


class BoundsWarnOnly(unittest.TestCase):
    """Publish step 7's second half, outside the criteria: size and pin bounds are WARNs only."""

    def test_thirteen_pins_publish_with_a_warning(self):
        s = Scratch()
        try:
            rc, out, err = s.begin(TOOLS)
            fold = out["fold"]
            extra = "".join(f"{n}. Pin {n}. [x1, last T106] · [t106](entries/t106.md)\n" for n in range(5, 15))
            rc, out, err = s.publish(TOOLS, fold, s.draft(folded(s.text()).replace(NEW_PIN + "\n",
                                                                                   NEW_PIN + "\n" + extra)))
            self.assertEqual((rc, out.get("status")), (0, "published"), out)
            self.assertTrue(any("14 Top-of-Mind pins" in w for w in out["warnings"]), out["warnings"])
        finally:
            s.close()


# ═══════════════════════ AC18: status is read-only; the backstop sees a stalled fold ═════════════
def _state(tools, name):
    """A scratch Studio left in one fold state; returns (scratch, fold id or None)."""
    if name == "none":
        return Scratch(), None
    if name in ("publishing-before-replace", "publishing-after-replace", "unknown"):
        kill = KILL_BEFORE_REPLACE if name == "publishing-before-replace" else KILL_AFTER_REPLACE
        s, fold, draft = _begun_and_killed(tools, kill)
        if name == "unknown":
            s.surface.write_text(s.text().replace(f"last_fold: {fold}\n", "") + "\n- a hand edit\n",
                                 encoding="utf-8")
            s.reconcile(tools)
        return s, fold
    s = Scratch()
    rc, out, err = s.begin(tools)
    fold = out["fold"]
    if name == "published":
        s.publish(tools, fold, s.draft(folded(s.text())))
    if name == "superseded":
        s.begin(tools, by="talos-t107")
    return s, fold


#: state -> (status label, is fold debt)
STATES = {
    "none": (None, False),
    "begun": ("begun", True),
    "publishing-before-replace": ("begun-not-published", True),
    "publishing-after-replace": ("published-unreceipted", True),
    "published": ("published", False),
    "superseded": ("superseded", False),
    "unknown": ("unknown", True),
}


def scenario_status_readonly(tools) -> list:
    v = []
    for name, (label, debt) in STATES.items():
        s, fold = _state(tools, name)
        try:
            before = s.tree()
            rc, out, err = s.status(tools)
            after = s.tree()
            if changed(before, after):
                v.append(f"a status run changed the tree in state {name}: {changed(before, after)}")
            got = next((f["status"] for f in out.get("folds", []) if f["fold"] == fold), None)
            if rc != 0 or got != label:
                v.append(f"status in state {name} reports {got!r} (exit {rc}), not {label!r}")
            if (fold in out.get("debt", [])) != debt:
                v.append(f"status in state {name} lists debt {out.get('debt')}")
            fresh = subprocess.run([sys.executable, "-B", str(Path(tools) / "tropo-check-memory-freshness.py"),
                                    "--studio", str(s.root), "--agent", AGENT, "--json"],
                                   capture_output=True, text=True, timeout=60, env=child_env())
            rows = _parse(fresh.stdout).get("rows") or [{}]
            named = [d.get("fold") for d in rows[0].get("fold_debt", [])]
            if debt and (fold not in named or fold not in rows[0].get("detail", "") or fresh.returncode != 1):
                v.append(f"the backstop did not report fold debt naming {fold} in state {name}: "
                         f"exit {fresh.returncode}, {rows[0].get('fold_debt')}")
            # Superseded: the newer fold that superseded it is begun, so it (and only it) is debt.
            others = [f for f in out.get("debt", []) if f != fold]
            if not debt and (fold in named or sorted(named) != sorted(others)
                             or fresh.returncode != (1 if others else 0)):
                v.append(f"the backstop reports debt {named} (exit {fresh.returncode}) in state {name}")
            human = subprocess.run([sys.executable, "-B", str(Path(tools) / "tropo-check-memory-freshness.py"),
                                    "--studio", str(s.root), "--agent", AGENT],
                                   capture_output=True, text=True, timeout=60, env=child_env())
            if debt and "FOLD DEBT" not in human.stdout:
                v.append(f"the backstop's table does not show FOLD DEBT in state {name}")
        finally:
            s.close()
    return v


def scenario_reconciled_debt_clears(tools) -> list:
    s, fold, draft = _begun_and_killed(tools, KILL_AFTER_REPLACE)
    try:
        s.reconcile(tools)
        fresh = subprocess.run([sys.executable, "-B", str(Path(tools) / "tropo-check-memory-freshness.py"),
                                "--studio", str(s.root), "--agent", AGENT, "--json"],
                               capture_output=True, text=True, timeout=60, env=child_env())
        rows = _parse(fresh.stdout).get("rows") or [{}]
        if rows[0].get("fold_debt") or fresh.returncode != 0:
            return [f"after reconcile the backstop still reports {rows[0].get('fold_debt')} (exit {fresh.returncode})"]
        return []
    finally:
        s.close()


class StatusAndBackstop(unittest.TestCase):
    def test_status_writes_nothing_in_every_state_and_the_backstop_names_the_debt(self):
        self.assertEqual([], scenario_status_readonly(TOOLS))

    def test_a_reconciled_fold_is_no_longer_debt(self):
        self.assertEqual([], scenario_reconciled_debt_clears(TOOLS))

    def test_status_takes_no_lock_and_creates_nothing(self):
        s = Scratch()
        try:
            before = s.tree()
            rc, out, err = s.status(TOOLS)
            self.assertEqual(rc, 0, err)
            self.assertEqual(out["folds"], [])
            self.assertFalse((s.mem / ".fold.lock").exists(), "status created the lock file")
            self.assertEqual(before, s.tree())
        finally:
            s.close()


# ═══════════════════════ AC19: published is terminal; the boundary never moves backwards ════════
def scenario_terminal_retry(tools) -> list:
    s = Scratch()
    try:
        v = []
        rc, out, err = s.begin(tools, env={"TROPO_FOLD_NOW": DAY1})
        fold = out["fold"]
        draft = s.draft(folded(s.text()))
        rc, out, err = s.publish(tools, fold, draft, env={"TROPO_FOLD_NOW": DAY1})
        if rc != 0:
            return [f"the first publish exited {rc}: {out.get('reason')}"]
        for when, label in ((DAY1, "the same UTC day"), (DAY2, "a later UTC day")):
            before, ino = s.tree(), s.surface.stat().st_ino
            rc, out, err = s.publish(tools, fold, draft, env={"TROPO_FOLD_NOW": when})
            if rc != 0 or out.get("status") != "already-published":
                v.append(f"the same draft on {label} was not reported already published: exit {rc}, "
                         f"{out.get('status')}: {out.get('reason')}")
            if changed(before, s.tree()) or s.surface.stat().st_ino != ino:
                v.append(f"the retry on {label} wrote {changed(before, s.tree())}")
        before = s.tree()
        rc, out, err = s.publish(tools, fold, s.draft(folded(s.text()) + "\n- one more line\n", "other.md"),
                                 env={"TROPO_FOLD_NOW": DAY2})
        if rc != 10:
            v.append(f"a different draft for the published fold was not refused (exit {rc})")
        if changed(before, s.tree()):
            v.append(f"refusing a different draft wrote {changed(before, s.tree())}")
        return v
    finally:
        s.close()


def scenario_frozen_fields(tools) -> list:
    """An attempt killed before the replace on day 1, retried on day 2: the retry prepares the
    first attempt's bytes, so the surface carries day 1's last_curated."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools, env={"TROPO_FOLD_NOW": DAY1})
        fold = out["fold"]
        draft = s.draft(folded(s.text()))
        rc, out, err = s.publish(tools, fold, draft, env=dict(KILL_BEFORE_REPLACE, TROPO_FOLD_NOW=DAY1))
        if rc != 75:
            return [f"the day-1 attempt was not killed before the replace (exit {rc})"]
        rc, out, err = s.publish(tools, fold, draft, env={"TROPO_FOLD_NOW": DAY2})
        attempts = [r for r in s.lines_of(fold) if r["state"] == "publishing"]
        v = []
        if rc != 0:
            return [f"the day-2 retry exited {rc}: {out.get('reason')}"]
        if len(attempts) != 2 or attempts[0]["proposed_sha256"] != attempts[1]["proposed_sha256"]:
            v.append("the retry on a later UTC day prepared different bytes from the first attempt "
                     f"({[a['proposed_sha256'][:12] for a in attempts]})")
        if fm_value(s.text(), "last_curated") != DAY1[:10]:
            v.append(f"the surface says last_curated {fm_value(s.text(), 'last_curated')}, not the first "
                     f"attempt's {DAY1[:10]}: the prepared fields drifted to a later UTC day")
        return v
    finally:
        s.close()


def scenario_stale(tools) -> list:
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        fold = out["fold"]
        draft = s.draft(folded(s.text()))
        with s.log.open("a", encoding="utf-8") as handle:
            handle.write("".join(log_line(i, "T107") + "\n" for i in range(1, 5)))
        s.surface.write_text(s.text().replace("last_curated_boundary: 6", "last_curated_boundary: 14"),
                             encoding="utf-8")                  # a newer fold published first
        before, ino = s.tree(), s.surface.stat().st_ino
        rc, out, err = s.publish(tools, fold, draft)
        v = []
        reason = str(out.get("reason"))
        if rc != 10 or "stale" not in reason or "14" not in reason or "N=10" not in reason:
            v.append(f"a fold whose N is below the surface's boundary was not refused as stale: exit {rc}, "
                     f"{reason}")
        if changed(before, s.tree()) or s.surface.stat().st_ino != ino:
            v.append(f"the stale fold wrote {changed(before, s.tree())}")
        return v
    finally:
        s.close()


class TerminalAndMonotonic(unittest.TestCase):
    def test_a_published_fold_is_terminal_on_any_day(self):
        self.assertEqual([], scenario_terminal_retry(TOOLS))

    def test_prepared_fields_are_frozen_across_attempts(self):
        self.assertEqual([], scenario_frozen_fields(TOOLS))

    def test_a_fold_below_the_surfaces_boundary_is_stale(self):
        self.assertEqual([], scenario_stale(TOOLS))


# ═══════════════════════ AC20: unique identity; serialized transitions ══════════════════════════
def scenario_same_second(tools) -> list:
    v = []
    clock = {"TROPO_FOLD_NOW": "2026-10-05T03:00:00Z"}
    # Two begins at once, unpaused: the lock serializes them however the scheduler interleaves.
    s = Scratch()
    try:
        procs = [s.start(tools, "begin", "--agent", AGENT, "--by", BY, env=clock) for _ in range(2)]
        outs = [_parse(p.communicate(timeout=90)[0]) for p in procs]
        ids = sorted(o.get("fold", "?") for o in outs)
        if ids[0] == ids[1] or any(p.returncode != 0 for p in procs):
            v.append(f"two begins in the same second got fold ids {ids} (exits {[p.returncode for p in procs]})")
        if {o.get("boundary") for o in outs} != {10}:
            v.append(f"the two begins fixed N {[o.get('boundary') for o in outs]}, not the same 10")
        v += after_terminal(s.rows())
    finally:
        s.close()
    # The second begin arrives while the first holds the lock.
    s = Scratch()
    try:
        rc1, out1, rc2, out2, during, note = race(s, tools, ["begin", "--agent", AGENT, "--by", BY],
                                                  "begin-in-lock", ["begin", "--agent", AGENT, "--by", BY],
                                                  env=clock)
        if during:
            v.append("the second begin ran while the first held the lock")
        if (rc1, rc2) != (0, 0) or out1.get("fold") == out2.get("fold"):
            v.append(f"same-second begins: exits {(rc1, rc2)}, ids {out1.get('fold')} and {out2.get('fold')} "
                     f"{note}")
        else:
            rows = s.rows()
            if {r["at"] for r in rows if r["state"] == "begun"} != {"2026-10-05T03:00:00Z"}:
                v.append("the two begins were not in the same second (the scenario proves nothing)")
            if [r["state"] for r in s.lines_of(out1["fold"])] != ["begun", "superseded"]:
                v.append(f"the older begun fold was not superseded by the newer: {s.lines_of(out1['fold'])}")
            for o in (out1, out2):
                if not (s.root / o["snapshot"]["path"]).is_file():
                    v.append(f"{o['fold']}'s snapshot is not on disk")
            v += after_terminal(rows)
    finally:
        s.close()
    return v


def scenario_begin_races_publish_begin_first(tools) -> list:
    """A begin that takes the lock first: the publish then sees a superseded fold."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        f1 = out["fold"]
        draft = s.draft(folded(s.text()))
        rc1, out1, rc2, out2, during, note = race(
            s, tools, ["begin", "--agent", AGENT, "--by", "talos-t107"], "begin-in-lock",
            ["publish", "--fold", f1, "--draft", str(draft)])
        v = []
        if during:
            v.append("the publish ran while the begin held the lock")
        v += after_terminal(s.rows())
        states = [r["state"] for r in s.lines_of(f1)]
        if "published" not in states and (rc2 != 10 or "superseded" not in str(out2.get("reason"))):
            v.append(f"the publish of the superseded fold was not refused naming the state: exit {rc2}, "
                     f"{out2.get('reason')} {note}")
        if rc1 != 0:
            v.append(f"the racing begin exited {rc1}: {note}")
        return v
    finally:
        s.close()


def scenario_begin_races_publish_publish_first(tools) -> list:
    """A publish whose terminal transition holds the lock first: the begin then supersedes nothing
    published."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        f1 = out["fold"]
        draft = s.draft(folded(s.text()))
        rc1, out1, rc2, out2, during, note = race(
            s, tools, ["publish", "--fold", f1, "--draft", str(draft)], "publish-in-lock",
            ["begin", "--agent", AGENT, "--by", "talos-t107"])
        v = []
        if during:
            v.append("the begin ran while the publish held the lock")
        v += after_terminal(s.rows())
        if [r["state"] for r in s.lines_of(f1)] != ["begun", "publishing", "published"]:
            v.append(f"F1's receipts are {[r['state'] for r in s.lines_of(f1)]}")
        if (rc1, rc2) != (0, 0) or out2.get("superseded"):
            v.append(f"exits {(rc1, rc2)}; the begin superseded {out2.get('superseded')} {note}")
        return v
    finally:
        s.close()


def scenario_reconcile_races_publish(tools) -> list:
    """A reconcile arriving while a publish holds the lock between its replace and its receipt
    waits; it then finds nothing publishing and writes nothing."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        f1 = out["fold"]
        draft = s.draft(folded(s.text()))
        rc1, out1, rc2, out2, during, note = race(
            s, tools, ["publish", "--fold", f1, "--draft", str(draft)], "publish-in-lock",
            ["reconcile", "--agent", AGENT])
        v = []
        if during:
            v.append("the reconcile ran while the publish held the lock")
        v += after_terminal(s.rows())
        if [r["state"] for r in s.lines_of(f1)] != ["begun", "publishing", "published"] or out2.get("classified"):
            v.append(f"F1's receipts are {[r['state'] for r in s.lines_of(f1)]}; reconcile classified "
                     f"{out2.get('classified')} {note}")
        return v
    finally:
        s.close()


class IdentityAndSerialization(unittest.TestCase):
    def test_two_begins_in_the_same_second_get_different_ids(self):
        self.assertEqual([], scenario_same_second(TOOLS))

    def test_a_reconcile_waits_for_a_publish_in_flight(self):
        self.assertEqual([], scenario_reconcile_races_publish(TOOLS))

    def test_a_begin_first_leaves_the_publish_a_superseded_fold(self):
        self.assertEqual([], scenario_begin_races_publish_begin_first(TOOLS))

    def test_a_publish_first_leaves_the_begin_nothing_published_to_supersede(self):
        self.assertEqual([], scenario_begin_races_publish_publish_first(TOOLS))


def scenario_interrupted_begin(tools) -> list:
    s = Scratch()
    try:
        v = []
        rc, out, err = s.begin(tools, env={"TROPO_FOLD_FAULT": "after-snapshot-before-begun"})
        orphan = s.mem / "history" / f"agent-memory-pre-{GEN}-fold-1.md"
        if rc != 75 or not orphan.is_file() or s.rows():
            return [f"the begin was not killed after its snapshot and before its receipt (exit {rc}, orphan "
                    f"{orphan.is_file()}, receipts {len(s.rows())})"]
        orphan_sha = sha(orphan.read_bytes())
        s.successor_adds_pin()
        rc, out, err = s.begin(tools)
        if rc != 0:
            return [f"the begin retry exited {rc}: {err[-300:]}"]
        if out.get("allocation_collisions"):
            v.append(f"the retry allocated seq {out['allocation_collisions'][0]['seq']}, the orphan's own path; "
                     f"the create-only snapshot collided")
        if out.get("seq", 0) <= 1:
            v.append(f"the retry's seq {out.get('seq')} is not above the orphan's (1)")
        if sha(orphan.read_bytes()) != orphan_sha:
            v.append("the orphan snapshot's bytes changed")
        new_snap = s.root / out["snapshot"]["path"]
        if new_snap == orphan or SUCCESSOR_PIN not in new_snap.read_text(encoding="utf-8"):
            v.append("the new snapshot does not hold the surface with the successor's pin")
        want = [{"path": f"{MEM_REL}/history/agent-memory-pre-{GEN}-fold-1.md", "sha256": orphan_sha}]
        if s.lines_of(out["fold"])[0].get("skipped_orphans") != want:
            v.append(f"the begun receipt names skipped_orphans {s.lines_of(out['fold'])[0].get('skipped_orphans')}")
        rc, pub, err = s.publish(tools, out["fold"], s.draft(folded(s.text())))
        if rc != 0 or SUCCESSOR_PIN not in s.text():
            v.append(f"publish of the new fold did not carry the pin: exit {rc}, {pub.get('reason')}")
        return v
    finally:
        s.close()


def scenario_seq_lost_before_snapshot(tools) -> list:
    s = Scratch()
    try:
        rc, out, err = s.begin(tools, env={"TROPO_FOLD_FAULT": "after-allocate-before-snapshot"})
        if rc != 75 or list((s.mem / "history").iterdir()) or s.rows():
            return [f"the begin was not killed before its snapshot (exit {rc})"]
        rc, out, err = s.begin(tools)
        v = []
        if rc != 0 or out.get("seq") != 1 or out.get("allocation_collisions") or out.get("skipped_orphans"):
            v.append(f"a seq lost before any snapshot was not reused cleanly: exit {rc}, seq {out.get('seq')}, "
                     f"collisions {out.get('allocation_collisions')}, orphans {out.get('skipped_orphans')}")
        return v
    finally:
        s.close()


class InterruptedBegin(unittest.TestCase):
    def test_an_orphan_snapshot_reserves_its_seq_and_the_retry_carries_the_pin(self):
        self.assertEqual([], scenario_interrupted_begin(TOOLS))

    def test_a_seq_lost_before_any_snapshot_is_reused_without_a_collision(self):
        self.assertEqual([], scenario_seq_lost_before_snapshot(TOOLS))


# ═══════════════════════ outside the criteria: hooks, readers, --commit ═════════════════════════
class TestHooksAreInert(unittest.TestCase):
    def test_a_fault_point_without_tropo_test_faults_does_nothing(self):
        s = Scratch()
        try:
            env = {k: v for k, v in child_env().items() if k != "TROPO_TEST_FAULTS"}
            env["TROPO_FOLD_FAULT"] = "after-snapshot-before-begun"
            p = subprocess.run(s.cmd(TOOLS, "begin", "--agent", AGENT, "--by", BY), capture_output=True,
                               text=True, timeout=90, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual([r["state"] for r in s.rows()], ["begun"])
        finally:
            s.close()


_VALIDATOR = []


def _validator():
    """tropo-validate.py loaded once, from its own folder (its module level reads lib/ beside itself)."""
    if not _VALIDATOR:
        spec = importlib.util.spec_from_file_location("tropo_validate_memfold", TOOLS / "tropo-validate.py")
        module = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(TOOLS))
        try:
            spec.loader.exec_module(module)
        finally:
            sys.path.pop(0)
        _VALIDATOR.append(module)
    return _VALIDATOR[0]


class BoundaryReaders(unittest.TestCase):
    """The validator's F5 reader (tropo-validate.py) prefers the frontmatter boundary."""

    ANCHOR = "    if raw is not None:\n        value = _re.fullmatch"

    def test_the_reader_prefers_the_frontmatter_boundary_and_falls_back_to_marker_rows(self):
        v = _validator()
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "agent-memories.jsonl").write_text(
                "\n".join(LOG + [json.dumps({"boundary_marker": True})]) + "\n" + '{"partial', encoding="utf-8")
            # Lines 7-10, the marker row and the partial row lie past N=6.
            self.assertEqual(v._unfolded_past_boundary(d, SURFACE), (6, "frontmatter last_curated_boundary"))
            plain = SURFACE.replace("last_curated_boundary: 6\n", "")
            self.assertEqual(v._unfolded_past_boundary(d, plain)[0], 1)   # after the marker: the partial row
        findings, passed, failed = v.check_curator_dispatch_fixture()
        self.assertEqual((findings, failed), ([], 0))

    def test_a_marker_only_reader_fails_the_fixture_by_name(self):
        """The reader with its frontmatter arm removed (one line), redefined in the loaded module so
        the fixture's _evaluate calls the mutant: cases 9 and 10 fail, each naming the reader."""
        import inspect
        v = _validator()
        source = inspect.getsource(v._fold_boundary)
        self.assertEqual(source.count(self.ANCHOR), 1)
        original = v._fold_boundary
        try:
            exec(compile(source.replace(self.ANCHOR, "    if False:\n        value = _re.fullmatch", 1),
                         "mutant", "exec"), v.__dict__)
            findings, passed, failed = v.check_curator_dispatch_fixture()
        finally:
            v._fold_boundary = original
        self.assertEqual(failed, 2, findings)
        self.assertTrue(all("does not prefer the frontmatter boundary" in f for f in findings), findings)


# ═══════════════════════ review round (T106): readers agree, bounded wait, debris ═══════════════
#: The log every shape is read against: ten complete lines, line 5 blank, a marker row at line 8,
#: so a reader counting non-blank rows instead of lines would say 7.
MARKER_LOG = "\n".join([log_line(1), log_line(2), log_line(3), log_line(4), "", log_line(6), log_line(7),
                        json.dumps({"kind": "fold-boundary", "boundary_marker": True}), log_line(9),
                        log_line(10)]) + "\n"
PLAIN_LOG = "\n".join(LOG) + "\n"
#: (shape, frontmatter lines, log, the N both readers must read)
BOUNDARY_SHAPES = (
    ("bare 5", ["last_curated_boundary: 5"], MARKER_LOG, 5),
    ("single-quoted '5'", ["last_curated_boundary: '5'"], MARKER_LOG, 5),
    ('double-quoted "5"', ['last_curated_boundary: "5"'], MARKER_LOG, 5),
    ("5 with a trailing comment", ["last_curated_boundary: 5  # folded at T106"], MARKER_LOG, 5),
    ("a repeated key, the last wins (3 then 5)", ["last_curated_boundary: 3", "last_curated_boundary: 5"],
     MARKER_LOG, 5),
    ("the key absent, a marker row at line 8", [], MARKER_LOG, 8),
    ("the key absent, no marker row", [], PLAIN_LOG, 0),
    # Found by this class on 11759037a: the validator read 5 for these two where YAML reads a string,
    # so the fold tool fell back to the marker (8). The third: both read 5 for a stray quote.
    ("a repeated key whose last value is not a number (5 then abc)",
     ["last_curated_boundary: 5", "last_curated_boundary: abc"], MARKER_LOG, 8),
    ("5#c, a string to YAML", ["last_curated_boundary: 5#c"], MARKER_LOG, 8),
    ("5' with a stray quote, a string to YAML", ["last_curated_boundary: 5'"], MARKER_LOG, 8),
)

#: Run in a subprocess against a tools folder (the real one, or a control's mutated copy): the fold
#: tool's reader through its own package, the validator's by its function's own source (the
#: validator's module level loads half the Studio, which a copied tools folder does not hold).
AGREE_SCRIPT = r'''
import ast, json, sys
tools = sys.argv[1]
sys.path.insert(0, tools)
from lib import memory_fold
source = open(tools + "/tropo-validate.py", encoding="utf-8").read()
fn = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "_fold_boundary"]
space = {}
exec(compile(ast.Module(body=fn, type_ignores=[]), "tropo-validate.py:_fold_boundary", "exec"), space)
out = {}
for name, text, log in json.load(sys.stdin):
    out[name] = [memory_fold.prior_boundary(text, log.encode("utf-8"))[0], space["_fold_boundary"](text, log)[0]]
print(json.dumps(out))
'''


CRLF = " [CRLF surface]"
#: (label suffix, opening fence, closing fence): every shape is read with each pair of fences, LF and CRLF. A
#: fence may carry trailing blanks (spaces or a tab) in a hand-edited file; the fold tool takes them
#: (`rstrip() == "---"`), so the validator must too, and each fence is varied alone so a regression of either
#: one is red by behaviour and not only by its anchor text (A209's mutation M3 at 4ed05d7fe).
FENCES = (("", "---", "---"), (" [open fence with trailing blanks]", "--- \t ", "---"),
          (" [close fence with trailing blanks]", "---", "---  \t"))


def scenario_readers_agree(tools) -> list:
    """Every shape with every pair of fences, each as LF and as CRLF (review 289, finding 5: the validator's
    `---[ \\t]*\\n` missed `---\\r\\n`, fell back to the marker row, and read a different boundary than the fold
    tool for the same file; A209's M3: nothing sat on a fence with trailing blanks)."""
    shapes, labels = [], []
    for name, lines, log, want in BOUNDARY_SHAPES:
        for suffix, opening, closing in FENCES:
            text = opening + "\nagent: talos\n" + "".join(l + "\n" for l in lines) + closing + "\n\n# Talos\n"
            for ending, converted in (("", text), (CRLF, text.replace("\n", "\r\n"))):
                label = name + suffix + ending
                shapes.append([label, converted, log])
                labels.append((label, want))
    p = subprocess.run([sys.executable, "-B", "-c", AGREE_SCRIPT, str(tools)], input=json.dumps(shapes),
                       capture_output=True, text=True, timeout=60, env=child_env())
    if p.returncode != 0:
        return [f"the readers could not be run: {p.stderr[-400:]}"]
    got = json.loads(p.stdout)
    v = []
    for label, want in labels:
        fold, validator = got[label]
        if fold != validator:
            v.append(f"the readers disagree on shape {label!r}: the fold tool reads {fold}, "
                     f"the validator {validator}")
        elif fold != want:
            v.append(f"both readers read {fold} on shape {label!r}, not {want}")
    return v


class BoundaryReadersAgree(unittest.TestCase):
    """One fact, two readers: memory_fold.prior_boundary and tropo-validate.py's _fold_boundary."""

    def test_both_readers_read_the_same_boundary_for_every_shape(self):
        self.assertEqual([], scenario_readers_agree(TOOLS))


HOLDER = ("import fcntl, sys, time\nhandle = open(sys.argv[1], 'a+')\nfcntl.flock(handle, fcntl.LOCK_EX)\n"
          "print('held', flush=True)\ntime.sleep(float(sys.argv[2]))\n")


def scenario_bounded_lock(tools) -> list:
    """A holder that never lets go: begin, publish and reconcile each refuse after the bounded wait
    (1 s here), naming the lock, writing nothing; status answers meanwhile; after the holder
    goes, the fold proceeds."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        fold = out["fold"]
        draft = s.draft(folded(s.text()))
        holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(s.mem / ".fold.lock"), "120"],
                                  stdout=subprocess.PIPE, text=True, env=child_env())
        v = []
        try:
            if holder.stdout.readline().strip() != "held":
                return ["the holder never took the lock (the scenario proves nothing)"]
            before = s.tree()
            for label, args in (("begin", ["begin", "--agent", AGENT, "--by", "talos-t107"]),
                                ("publish", ["publish", "--fold", fold, "--draft", str(draft)]),
                                ("reconcile", ["reconcile", "--agent", AGENT])):
                started = time.monotonic()
                try:
                    p = subprocess.run(s.cmd(tools, *args), capture_output=True, text=True, timeout=8,
                                       env=child_env({"TROPO_FOLD_LOCK_WAIT": "1"}))
                except subprocess.TimeoutExpired:
                    v.append(f"{label} waited past 8 s for a held lock: no bound on the wait")
                    continue
                took, reason = time.monotonic() - started, str(_parse(p.stdout).get("reason"))
                if p.returncode != 10 or f"{MEM_REL}/.fold.lock" not in reason or "over 1 s" not in reason \
                        or "nothing written" not in reason:
                    v.append(f"{label} under a held lock: exit {p.returncode}, {reason}")
                if took < 1.0:
                    v.append(f"{label} refused after {took:.2f} s, before its 1 s wait was up")
            if changed(before, s.tree()):
                v.append(f"the refused gestures wrote {changed(before, s.tree())}")
            rc, out, err = s.fold(tools, "status", "--agent", AGENT, timeout=8)
            if rc != 0 or [f["status"] for f in out.get("folds", [])] != ["begun"]:
                v.append(f"status did not answer while the lock was held: exit {rc}")
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        rc, out, err = s.publish(tools, fold, draft)
        if rc != 0 or out.get("status") != "published":
            v.append(f"after the holder let go, publish still did not publish: {out.get('reason')}")
        return v
    finally:
        s.close()


class BoundedLockWait(unittest.TestCase):
    def test_a_held_lock_refuses_each_writing_gesture_within_its_bound(self):
        self.assertEqual([], scenario_bounded_lock(TOOLS))


DEBRIS = ".agent-memory.md-k3_x9qzp"
NOT_DEBRIS = (".agent-memory.md-fresh123",       # the right shape, but young: a publish may be mid-replace
              ".agent-memory.md-short",          # five characters, not mkstemp's eight
              ".agent-memory.md-toolong12")      # nine


def scenario_debris(tools) -> list:
    s = Scratch()
    try:
        old = time.time() - 120
        for name in (DEBRIS,) + NOT_DEBRIS:
            (s.mem / name).write_text("a half-written surface\n", encoding="utf-8")
            if name != NOT_DEBRIS[0]:
                os.utime(s.mem / name, (old, old))
        want = f"{MEM_REL}/{DEBRIS}"
        v = []
        rc, out, err = s.begin(tools)
        notes = [w for w in out.get("warnings", []) if want in w]
        if not notes or "interrupted publish" not in notes[0] or "safe to delete" not in notes[0]:
            v.append(f"begin does not name the debris {want} as safe to delete: {out.get('warnings')}")
        before = s.tree()
        rc, out, err = s.status(tools)
        notes = [n for n in out.get("notes", []) if want in n]
        if not notes or "interrupted publish" not in notes[0] or "safe to delete" not in notes[0]:
            v.append(f"status does not name the debris {want} as safe to delete: {out.get('notes')}")
        if changed(before, s.tree()):
            v.append(f"status wrote {changed(before, s.tree())} while reporting debris")
        said = " ".join(out.get("notes", []))
        for name in NOT_DEBRIS:
            if name in said:
                v.append(f"status calls {name} debris")
        rc, out, err = s.publish(tools, fold_of(s), s.draft(folded(s.text())))
        for name in (DEBRIS,) + NOT_DEBRIS:
            if not (s.mem / name).exists():
                v.append(f"{name} was deleted; the tool must delete nothing")
        return v
    finally:
        s.close()


def fold_of(s: Scratch) -> str:
    return s.rows()[-1]["fold"]


class TempDebris(unittest.TestCase):
    def test_stale_temp_files_are_named_never_deleted(self):
        self.assertEqual([], scenario_debris(TOOLS))


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=60,
                       env=child_env())
    if p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {p.stderr}")
    return p.stdout.rstrip("\n")


class CommitByPathspec(unittest.TestCase):
    """The first build committed every new or changed file the draft links. Review 289 (finding 7) reversed that: only
    what the tool wrote, plus what the folder names with --include. scenario_commit holds the rest of the matrix."""

    def test_commit_takes_the_surface_snapshot_receipts_and_the_entry_named_with_include_only(self):
        s = Scratch()
        try:
            git(s.root, "init", "-q", "-b", "main")
            git(s.root, "config", "user.email", "t@t")
            git(s.root, "config", "user.name", "t")
            (s.mem / "entries" / "t106.md").unlink()
            (s.root / "neighbour.txt").write_text("one\n", encoding="utf-8")
            git(s.root, "add", "-A")
            git(s.root, "commit", "-qm", "seed")
            rc, out, err = s.begin(TOOLS)
            fold = out["fold"]
            (s.mem / "entries" / "t106.md").write_text("# t106\n\nThe new entry.\n", encoding="utf-8")
            (s.root / "neighbour.txt").write_text("one\ntwo\n", encoding="utf-8")
            rc, out, err = s.fold(TOOLS, "publish", "--fold", fold, "--draft", str(s.draft(folded(s.text()))),
                                  "--commit", "--include", f"{MEM_REL}/entries/t106.md")
            self.assertEqual(rc, 0, f"{out} {err}")
            files = set(git(s.root, "show", "--name-only", "--format=", "HEAD").splitlines())
            self.assertEqual(files, {SURFACE_REL, RECEIPTS_REL, f"{MEM_REL}/history/agent-memory-pre-{GEN}-fold-1.md",
                                     f"{MEM_REL}/entries/t106.md"})
            message = git(s.root, "log", "-1", "--format=%B")
            self.assertIn(f"Tropo-Fold: {fold}", message)
            self.assertTrue(message.startswith(f"{AGENT} {GEN} (retired): memory fold, boundary 6->10"), message)
            self.assertIn(" M neighbour.txt", git(s.root, "status", "--porcelain"))
        finally:
            s.close()


# ═══════ review 289 (A209, 2026-10-05): recovery against a successor's edit; what the backstop reads ═══
# Every scenario below was missing from the first build: its fault point and a successor's edit were never
# combined, and each deletion A209's reviewer named left every test green.
HAND_PIN = "4. A hand fold's pin, from lines 7 and 8. [x1, last T106] · [t106](entries/t106.md)"


def scenario_killed_before_replace_after_a_successor_pin(tools) -> list:
    """AC15's normal case (a successor adds a pin after begin) crossed with AC16's kill before the replace.
    Finding 1 (blocking, reproduced by A209): the classifier compared the surface with the begin-time prior,
    which the successor's pin had already moved, so the fold read as `unknown` and the retry was refused."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        fold = out["fold"]
        s.successor_adds_pin()
        draft = s.draft(folded(s.text()))
        base = s.surface.read_bytes()
        rc, out, err = s.publish(tools, fold, draft, env=KILL_BEFORE_REPLACE)
        if rc != 75:
            return [f"the publish was not killed before the replace: exit {rc} {err[-200:]}"]
        v = []
        if s.surface.read_bytes() != base:
            v.append("the surface changed although the kill came before the replace")
        if _label(s, tools, fold) != "begun-not-published":
            v.append(f"status reports {_label(s, tools, fold)!r}, not begun-not-published")
        s.reconcile(tools)
        states = [r["state"] for r in s.lines_of(fold)]
        if "published" in states or "unknown" in states or states[-1:] != ["begun"]:
            v.append(f"reconcile recorded {states}: a fold killed before the replace is begun again, never "
                     f"published and never unknown")
        rc, out, err = s.publish(tools, fold, draft)
        if rc != 0 or out.get("status") != "published" or fm_value(s.text(), "last_fold") != fold:
            v.append(f"the fold could not be published after the interruption: {out.get('reason')}")
        elif SUCCESSOR_PIN not in s.text():
            v.append("the retried publish lost the successor's pin")
        return v
    finally:
        s.close()


def scenario_edited_after_the_replace(tools) -> list:
    """Killed after the replace, then a successor adds a pin: the surface's sha is no longer what the fold proposed,
    so only the `last_fold` the replace wrote can say it published (finding 8: deleting that arm kept every test
    green, because no scenario edited the surface after the replace)."""
    s, fold, draft = _begun_and_killed(tools, KILL_AFTER_REPLACE)
    try:
        s.successor_adds_pin()
        v = []
        label = _label(s, tools, fold)
        if label != "published-unreceipted":
            v.append(f"status reports {label!r}, not published-unreceipted, after a successor edited the replaced "
                     f"surface")
        s.reconcile(tools)
        last = s.lines_of(fold)[-1]
        if (last["state"], last.get("reconciled")) != ("published", True):
            v.append(f"reconcile recorded {last['state']}, not published, after a successor edited the replaced "
                     f"surface")
        surface, ino = s.surface.read_bytes(), s.surface.stat().st_ino
        rc, out, err = s.publish(tools, fold, draft)
        if rc != 0 or out.get("status") != "already-published" or s.surface.read_bytes() != surface \
                or s.surface.stat().st_ino != ino:
            v.append(f"the retry reports {out.get('status')!r} (exit {rc}) or replaced the surface a second time")
        return v
    finally:
        s.close()


CLASSIFY_SCRIPT = r'''
import hashlib, json, sys
sys.path.insert(0, sys.argv[1])
from lib import memory_fold
surface = b"---\nlast_curated_boundary: 10\n---\n\n# body\n"            # carries no last_fold of its own
fold = {"fold": "fold:talos:T106:1", "state": "publishing", "begun": {"prior_sha256": "p" * 64},
        "publishing": {"proposed_sha256": hashlib.sha256(surface).hexdigest(), "base_sha256": "b" * 64}}
print(json.dumps(memory_fold.classify(fold, surface)))
'''


def scenario_proposed_sha_arm(tools) -> list:
    """The sha arm of classify, alone: bytes equal to what the fold proposed publish it even where the frontmatter
    names no fold (finding 8: deleting this arm kept every test green, because the `last_fold` arm answers first on
    every real surface)."""
    p = subprocess.run([sys.executable, "-B", "-c", CLASSIFY_SCRIPT, str(tools)], capture_output=True, text=True,
                       timeout=60, env=child_env())
    if p.returncode != 0:
        return [f"classify could not be run: {p.stderr[-300:]}"]
    state, label, _detail = json.loads(p.stdout)
    if (state, label) != ("published", "published-unreceipted"):
        return [f"a surface holding exactly what the fold proposed was classified {state}/{label}, not published"]
    return []


def scenario_boundary_moved(tools) -> list:
    """Begin at prior 6 (N=10). A hand or curator fold then sets the boundary to 8 and adds a pin from lines 7-8.
    The fold's draft carries that pin and folds 7-10, so publishing would fold lines 7-8 twice (finding 6): refused,
    nothing written."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        fold = out["fold"]
        s.surface.write_text(s.text().replace("last_curated_boundary: 6", "last_curated_boundary: 8").replace(
            PIN3 + "\n", PIN3 + "\n" + HAND_PIN + "\n"), encoding="utf-8")
        before, ino = s.tree(), s.surface.stat().st_ino
        rc, out, err = s.publish(tools, fold, s.draft(folded(s.text())))
        reason = str(out.get("reason"))
        v = []
        if rc != 10 or "boundary" not in reason or " 8," not in reason or "not the 6" not in reason:
            v.append(f"a fold was published over a boundary that moved since begin (6 to 8): exit {rc}, {reason}")
        if changed(before, s.tree()) or s.surface.stat().st_ino != ino:
            v.append(f"the refused publish wrote {changed(before, s.tree())}")
        return v
    finally:
        s.close()


def scenario_stale_at_begin(tools) -> list:
    """A surface whose boundary is already above the log's N when the fold begins (a hand edit wrote 14; the log holds
    10 lines): begin warns, publish refuses as stale. The moved-boundary check cannot see this (nothing moved since
    begin), so only the stale check can (finding 8: the stale check had no control, and with it removed a later
    check also refuses a surface that moved, so a control aimed at that case would go red on wording alone)."""
    s = Scratch(surface=SURFACE.replace("last_curated_boundary: 6", "last_curated_boundary: 14"))
    try:
        rc, out, err = s.begin(tools)
        fold = out.get("fold")
        v = []
        if not any("stale" in w for w in out.get("warnings", [])):
            v.append("begin did not warn that publish will refuse a fold begun below the surface's boundary as stale")
        before = s.tree()
        rc, out, err = s.publish(tools, fold, s.draft(folded(s.text())))
        if rc != 10 or "stale" not in str(out.get("reason")):
            v.append(f"a fold begun below the surface's boundary was published, or refused for another reason: "
                     f"exit {rc}, {out.get('reason')}")
        if changed(before, s.tree()):
            v.append(f"the stale fold wrote {changed(before, s.tree())}")
        return v
    finally:
        s.close()


def scenario_stale_edge(tools) -> list:
    """The stale check at the edge (A209's mutation M5 at 4ed05d7fe: `current > n + 1` was red only on the control's
    anchor text, because nothing sat at exactly N+1). N is 10. A surface whose boundary is 11 is one line above
    what the log holds: refused as stale, nothing written. A surface whose boundary is exactly 10 has nothing
    unfolded to fold and is NOT stale: the fold publishes."""
    v = []
    for boundary, refused in ((11, True), (10, False)):
        s = Scratch(surface=SURFACE.replace("last_curated_boundary: 6", f"last_curated_boundary: {boundary}"))
        try:
            rc, out, err = s.begin(tools)
            fold = out.get("fold")
            before = s.tree()
            rc, out, err = s.publish(tools, fold, s.draft(folded(s.text())))
            if refused:
                if rc != 10 or "stale" not in str(out.get("reason")):
                    v.append(f"a fold begun at boundary {boundary}, one above N=10, was published, or refused for "
                             f"another reason: exit {rc}, {out.get('reason')}")
                if changed(before, s.tree()):
                    v.append(f"the stale fold at boundary {boundary} wrote {changed(before, s.tree())}")
            elif rc != 0 or out.get("status") != "published":
                v.append(f"a fold begun at boundary {boundary}, exactly N, was refused: exit {rc}, "
                         f"{out.get('reason')}")
        finally:
            s.close()
    return v


def _debt_named(tools, s):
    """(the freshness tool's exit code, the fold ids, or the state for an unreadable file, it reports as debt)."""
    fresh = subprocess.run([sys.executable, "-B", str(Path(tools) / "tropo-check-memory-freshness.py"),
                            "--studio", str(s.root), "--agent", AGENT, "--json"],
                           capture_output=True, text=True, timeout=60, env=child_env())
    rows = _parse(fresh.stdout).get("rows") or [{}]
    return fresh.returncode, [d.get("fold") or d.get("state") for d in rows[0].get("fold_debt", [])]


def scenario_one_state_set(tools) -> list:
    """Finding 3: an operator appends a receipt whose state is not one of the fold tool's. The fold tool refuses the
    file (exit 11); the freshness tool must not read the same file as clean."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        with s.receipts.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"schema": "tropo-memory-fold/1", "fold": out["fold"], "state": "accepted",
                                     "by": "an operator", "at": "2026-10-05T04:00:00Z"}) + "\n")
        v = []
        rc, out, err = s.begin(tools, by="talos-t107")
        if rc != 11:
            v.append(f"begin accepted a receipt file with a state outside the set: exit {rc}")
        rc, named = _debt_named(tools, s)
        if rc != 1 or "unreadable" not in named:
            v.append(f"the backstop read a receipt with a state outside the set as settled: exit {rc}, {named}")
        return v
    finally:
        s.close()


STATUS_SCRIPT = r'''
import importlib.util, json, sys
tools, root = sys.argv[1], sys.argv[2]
sys.path.insert(0, tools)
spec = importlib.util.spec_from_file_location("studio_status_under_test", tools + "/tropo-studio-status.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.ROOT = root                 # the freshness tool is run from ROOT/vault/tools, over ROOT's memory folders
header, lines, attention, last = module.section_ops({"items": [{"runner": "sa.memory-curator",
                                                                "cadence": "weekly-monday"}]}, [], 0)
print(json.dumps({"lines": lines, "attention": attention}))
'''


def scenario_status_row_shows_fold_debt(tools) -> list:
    """Finding 4: the freshness tool reported fold debt and the curator row of tropo-studio-status never read it.
    Through the real status tool, on a scratch Studio left in `begun`."""
    s = Scratch()
    try:
        rc, out, err = s.begin(tools)
        fold = out["fold"]
        studio_tools = s.root / "vault" / "tools"
        shutil.copytree(Path(tools) / "lib", studio_tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("tropo-studio-status.py", "tropo-check-memory-freshness.py"):
            shutil.copy2(Path(tools) / name, studio_tools / name)
        p = subprocess.run([sys.executable, "-B", "-c", STATUS_SCRIPT, str(studio_tools), str(s.root)],
                           capture_output=True, text=True, timeout=120, env=child_env())
        if p.returncode != 0:
            return [f"the status tool could not be run: {p.stderr[-400:]}"]
        got = json.loads(p.stdout)
        row = next((line for line in got["lines"] if "sa.memory-curator" in line), "")
        v = []
        if "fold debt" not in row or fold not in row:
            v.append(f"the curator row does not show fold debt naming {fold}: {row!r}")
        if ["sa.memory-curator", "overdue"] not in [list(a) for a in got["attention"]]:
            v.append(f"the curator row is not in the attention set: {got['attention']}")
        return v
    finally:
        s.close()


ALLOCATE_SCRIPT = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from lib import memory_fold
cases = [[[], []], [[1], [1, 2]], [[1, 2], [1, 2, 3]], [[], [2]], [[3], []]]
print(json.dumps([memory_fold.allocate_seq(set(r), set(s)) for r, s in cases]))
'''
ALLOCATE_WANT = [([], [], 1), ([1], [1, 2], 3), ([1, 2], [1, 2, 3], 4), ([], [2], 3), ([3], [], 4)]


def scenario_allocation(tools) -> list:
    """Finding 8: the seq control went red only on `allocation_collisions`, because begin's create-only loop repairs
    a wrong allocation. The allocation rule itself, asserted directly: the highest number any receipt or snapshot
    name holds, plus one."""
    p = subprocess.run([sys.executable, "-B", "-c", ALLOCATE_SCRIPT, str(tools)], capture_output=True, text=True,
                       timeout=60, env=child_env())
    if p.returncode != 0:
        return [f"allocate_seq could not be run: {p.stderr[-300:]}"]
    got = json.loads(p.stdout)
    return [f"allocate_seq(receipts {r}, snapshots {s}) returned {g}, not {w}: the orphan's own path is a number "
            f"a snapshot name already holds" for (r, s, w), g in zip(ALLOCATE_WANT, got) if g != w]


def scenario_status_audit(tools) -> list:
    """Finding 10: every field the tool records has a reader. `status` shows, per fold, what superseded it, the orphan
    snapshots a begin skipped, and for a published fold its boundary, the lines it carried and kept and, when a
    reconcile published it, the sha256 observed."""
    s = Scratch()
    try:
        v = []
        rc, out, err = s.begin(tools)
        f1 = out["fold"]
        s.begin(tools, env={"TROPO_FOLD_FAULT": "after-snapshot-before-begun"})   # an orphan (seq 2)
        rc, out, err = s.begin(tools)                                              # F3 supersedes F1
        f3 = out["fold"]
        s.successor_adds_pin()
        rc, out, err = s.publish(tools, f3, s.draft(folded(s.text())), env=KILL_AFTER_REPLACE)
        s.reconcile(tools)
        rc, out, err = s.status(tools)
        by_id = {f["fold"]: f.get("audit", {}) for f in out.get("folds", [])}
        orphan = f"{MEM_REL}/history/agent-memory-pre-{GEN}-fold-2.md"
        # The interrupted begin (seq 2) wrote F1's `superseded` receipt before its kill, as the spec orders begin:
        # supersede, then snapshot, then the `begun` receipt. F1 reads as superseded by the id that begin held.
        interrupted = f"fold:{AGENT}:{GEN}:2"
        if by_id.get(f1, {}).get("superseded_by") != interrupted:
            v.append(f"status does not show that {f1} was superseded by {interrupted}: {by_id.get(f1)}")
        if by_id.get(f3, {}).get("skipped_orphans") != [orphan]:
            v.append(f"status does not show the orphan snapshot {f3} skipped: {by_id.get(f3)}")
        published = by_id.get(f3, {}).get("published") or {}
        if (published.get("boundary"), published.get("concurrent_carried"), published.get("reconciled")) \
                != (10, 1, True) or not published.get("observed_sha256"):
            v.append(f"status does not show the published fold's boundary, carried lines, reconcile and observed "
                     f"sha256: {published}")
        return v
    finally:
        s.close()


def scenario_commit(tools) -> list:
    """Findings 7 and 9: --commit takes only bytes the tool wrote. The surface, folds.jsonl, every snapshot a receipt
    names (this fold's, a superseded fold's, an orphan a begin skipped) and the entries the folder names with
    --include. A successor's untracked entry that a pin the draft had to carry links to is theirs: listed, never
    committed."""
    s = Scratch()
    try:
        git(s.root, "init", "-q", "-b", "main")
        git(s.root, "config", "user.email", "t@t")
        git(s.root, "config", "user.name", "t")
        for name in ("t106.md", "t107.md"):
            (s.mem / "entries" / name).unlink()
        (s.root / "neighbour.txt").write_text("one\n", encoding="utf-8")
        git(s.root, "add", "-A")
        git(s.root, "commit", "-qm", "seed")
        rc, out, err = s.begin(tools)
        f1 = out["fold"]
        s.begin(tools, env={"TROPO_FOLD_FAULT": "after-snapshot-before-begun"})   # an orphan (seq 2)
        rc, out, err = s.begin(tools)                                              # F3 supersedes F1
        f3 = out["fold"]
        (s.mem / "entries" / "t107.md").write_text("# t107\n\nThe successor's entry.\n", encoding="utf-8")
        s.successor_adds_pin()
        (s.mem / "entries" / "t106.md").write_text("# t106\n\nThe folder's own entry.\n", encoding="utf-8")
        (s.root / "neighbour.txt").write_text("one\ntwo\n", encoding="utf-8")
        rc, out, err = s.fold(tools, "publish", "--fold", f3, "--draft", str(s.draft(folded(s.text()))),
                              "--commit", "--include", f"{MEM_REL}/entries/t106.md")
        if rc != 0 or out.get("status") != "published":
            return [f"publish --commit exited {rc} ({out.get('status')}): {out.get('reason')} {err[-200:]}"]
        v = []
        files = set(git(s.root, "show", "--name-only", "--format=", "HEAD").splitlines())
        hist = f"{MEM_REL}/history/agent-memory-pre-{GEN}-fold-"
        want = {SURFACE_REL, RECEIPTS_REL, hist + "1.md", hist + "2.md", hist + "3.md", f"{MEM_REL}/entries/t106.md"}
        if f"{MEM_REL}/entries/t107.md" in files:
            v.append("the successor's untracked entry entries/t107.md was committed under the fold's trailer")
        for rel in sorted(want - files):
            v.append(f"a file the tool wrote or the folder named was left out of the commit (a snapshot a receipt "
                     f"names must be committed, or folds.jsonl names a path git does not have): {rel}")
        if sorted(files - want - {f"{MEM_REL}/entries/t107.md"}):
            v.append(f"the commit holds files it should not: {sorted(files - want)}")
        if out["commit"].get("not_committed") != [f"{MEM_REL}/entries/t107.md"]:
            v.append(f"the output does not name the linked file it left alone: {out['commit'].get('not_committed')}")
        status = git(s.root, "status", "--porcelain")
        if "?? " + MEM_REL + "/entries/t107.md" not in status or " M neighbour.txt" not in status:
            v.append(f"the successor's entry or the neighbour's change did not stay as it was: {status!r}")
        return v
    finally:
        s.close()


class SuccessorEditAcrossAnInterruption(unittest.TestCase):
    def test_killed_before_the_replace_after_a_successor_pin_is_begun_again(self):
        self.assertEqual([], scenario_killed_before_replace_after_a_successor_pin(TOOLS))

    def test_a_successor_edit_after_the_replace_still_reads_published(self):
        self.assertEqual([], scenario_edited_after_the_replace(TOOLS))

    def test_the_exact_bytes_arm_publishes_a_surface_that_names_no_fold(self):
        self.assertEqual([], scenario_proposed_sha_arm(TOOLS))

    def test_a_boundary_that_moved_since_begin_is_refused(self):
        self.assertEqual([], scenario_boundary_moved(TOOLS))

    def test_a_fold_begun_below_the_surfaces_boundary_is_refused_as_stale(self):
        self.assertEqual([], scenario_stale_at_begin(TOOLS))

    def test_the_stale_check_holds_at_exactly_n_plus_one_and_not_at_n(self):
        self.assertEqual([], scenario_stale_edge(TOOLS))


class BackstopAndStatusReadTheSameReceipts(unittest.TestCase):
    def test_a_state_the_fold_tool_refuses_is_not_read_as_settled_by_the_backstop(self):
        self.assertEqual([], scenario_one_state_set(TOOLS))

    def test_the_curator_row_of_studio_status_shows_fold_debt(self):
        self.assertEqual([], scenario_status_row_shows_fold_debt(TOOLS))

    def test_status_shows_what_every_recorded_field_says(self):
        self.assertEqual([], scenario_status_audit(TOOLS))


class AllocationAndCommit(unittest.TestCase):
    def test_the_allocation_rule_is_the_highest_name_anywhere_plus_one(self):
        self.assertEqual([], scenario_allocation(TOOLS))

    def test_commit_takes_only_bytes_the_tool_wrote_plus_what_the_folder_names(self):
        self.assertEqual([], scenario_commit(TOOLS))

    def test_include_must_name_a_file_inside_the_studio_and_goes_with_commit(self):
        s = Scratch()
        try:
            rc, out, err = s.begin(TOOLS)
            fold = out["fold"]
            draft = str(s.draft(folded(s.text())))
            before = s.tree()
            rc, out, err = s.fold(TOOLS, "publish", "--fold", fold, "--draft", draft, "--include", "x.md")
            self.assertEqual((rc, "only goes with --commit" in str(out.get("reason"))), (10, True), out)
            rc, out, err = s.fold(TOOLS, "publish", "--fold", fold, "--draft", draft, "--commit", "--include",
                                  "../outside.md")
            self.assertEqual(rc, 10, out)
            self.assertIn("not inside the Studio", str(out.get("reason")))
            self.assertEqual(changed(before, s.tree()), [], "a refused --include still wrote something")
        finally:
            s.close()


# ═══════════════════════════════════════ controls ══════════════════════════════════════════════
MF = "lib/memory_fold.py"
FR = "lib/fold_receipts.py"
#: name -> (file, the one line as it stands, its mutant, the scenarios it must turn red, the phrase
#: that names the mechanism removed). Each anchor must occur exactly once.
CONTROLS = {
    "n-at-publish": (MF, '        n = begun["boundary"]\n', "        n = log_prefix(read_bytes(p.log))[0]\n",
                     [scenario_boundary_fixed], "marks the successor's line"),
    "no-snapshot-check": (MF, "        if snapshot_problem:\n", "        if False:\n",
                          [scenario_snapshot_mismatch], "does not match its recorded sha256"),
    "additions-only": (MF, "            if draft_total[line] > cur_total[line]:\n", "            if False:\n",
                       [scenario_concurrent], "resurrects the line the successor deleted was published"),
    "publish-without-reconcile": (
        MF, '        classified = _classify_publishing(p, table, surface_bytes, begun["by"])\n',
        "        classified = []\n", [scenario_direct_retry], "not already published"),
    "no-link-check": (MF, "        if missing:\n", "        if False:\n", [scenario_links],
                      "a draft linking a file not on disk was published"),
    "status-writes": (MF, "_classify_publishing(p, table, surface_bytes, None, write=False)",
                      "_classify_publishing(p, table, surface_bytes, None, write=True)",
                      [scenario_status_readonly], "a status run changed the tree"),
    "recompute-prepared-fields": (MF, "    if first:\n", "    if False:\n",
                                  [scenario_terminal_retry, scenario_frozen_fields], "later UTC day"),
    "begin-outside-lock": (MF, "    with fold_lock(p):\n        rows = read_receipts(p)\n",
                           "    with contextlib.nullcontext():\n        rows = read_receipts(p)\n",
                           [scenario_begin_races_publish_begin_first], "superseded appended after published"),
    "seq-counts-receipts": (
        MF, "        seq = allocate_seq(receipt_seqs, snapshot_seqs)\n",
        '        seq = 1 + sum(1 for r in rows if r["state"] == "begun" and _seq_of(r["fold"], slug, gen))\n',
        [scenario_interrupted_begin], "the orphan's own path"),
    # Beyond the spec's named controls: the lock removed from the other two writing gestures.
    "publish-outside-lock": (MF, "    with fold_lock(p):\n        table = folds_of(read_receipts(p))\n        f = table",
                             "    with contextlib.nullcontext():\n        table = folds_of(read_receipts(p))\n"
                             "        f = table", [scenario_begin_races_publish_publish_first],
                             "published appended after published"),
    "reconcile-outside-lock": (MF, "    with fold_lock(p):\n        table = folds_of(read_receipts(p))\n        classified",
                               "    with contextlib.nullcontext():\n        table = folds_of(read_receipts(p))\n"
                               "        classified", [scenario_reconcile_races_publish],
                               "published appended after published"),
    # T106's review round.
    "unbounded-lock-wait": (MF, "                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)\n",
                            "                fcntl.flock(handle, fcntl.LOCK_EX)\n", [scenario_bounded_lock],
                            "no bound on the wait"),
    "debris-note-dropped": (MF, "            found.append(p.rel(entry))\n", "            pass\n",
                            [scenario_debris], "does not name the debris"),
    "validator-first-repeated-key": (
        "tropo-validate.py",
        "            raw = m.group(1)                  # a repeated key keeps its LAST value, as YAML does\n",
        "            raw = m.group(1) if raw is None else raw\n", [scenario_readers_agree],
        "disagree on shape 'a repeated key, the last wins"),
    # T106's second review round (A209's review 289). Each is the regression a real hand would make, and each
    # scenario it aims at was missing before: no scenario combined a fault point with a successor's edit.
    "no-base-sha": (MF, '    if publishing.get("base_sha256") and sha == publishing["base_sha256"]:\n', "    if False:\n",
                    [scenario_killed_before_replace_after_a_successor_pin], "not begun-not-published"),
    "no-last-fold-arm": (MF, '    if frontmatter(surface_bytes.decode("utf-8", "replace")).get("last_fold") == f["fold"]:\n',
                         "    if False:\n", [scenario_edited_after_the_replace],
                         "after a successor edited the replaced surface"),
    "no-proposed-sha-arm": (MF, '    if sha == publishing.get("proposed_sha256"):\n', "    if False:\n",
                            [scenario_proposed_sha_arm], "exactly what the fold proposed"),
    "no-moved-boundary-check": (MF, '        if moved != begun["prior_boundary"]:\n', "        if False:\n",
                                [scenario_boundary_moved], "a boundary that moved since begin"),
    # A209's mutations M3 and M5 at 4ed05d7fe, each a partial regression that left every behaviour test green:
    # the controls below go red on a scenario's own assertion about a real surface, not on their anchor text.
    "stale-off-by-one-high": (MF, "        if current is not None and current > n:\n",
                              "        if current is not None and current > n + 1:\n", [scenario_stale_edge],
                              "one above N=10, was published"),
    "stale-off-by-one-low": (MF, "        if current is not None and current > n:\n",
                             "        if current is not None and current >= n:\n", [scenario_stale_edge],
                             "exactly N, was refused"),
    "validator-close-fence-no-blanks": (
        "tropo-validate.py", r"""\r?\n---[ \t]*(?:\r?\n|$)'""", r"""\r?\n---(?:\r?\n|$)'""",
        [scenario_readers_agree], "[close fence with trailing blanks]"),
    "validator-open-fence-no-blanks": (
        "tropo-validate.py", r"""r'---[ \t]*\r?\n(.*?)""", r"""r'---\r?\n(.*?)""", [scenario_readers_agree],
        "[open fence with trailing blanks]"),
    "no-stale-check": (MF, "        if current is not None and current > n:\n", "        if False:\n",
                       [scenario_stale_at_begin], "was published, or refused for another reason"),
    "state-set-not-checked": (FR, '        if (not isinstance(row, dict) or row.get("state") not in STATES\n',
                              "        if (not isinstance(row, dict) or False\n", [scenario_one_state_set],
                              "outside the set"),
    "status-ignores-fold-debt": (
        "tropo-studio-status.py",
        """        debt = [(row.get('agent'), d.get('fold') or d.get('detail'), d.get('state'))
                for row in rows for d in (row.get('fold_debt') or [])]
""", "        debt = []\n", [scenario_status_row_shows_fold_debt], "does not show fold debt"),
    "validator-crlf-blind": (
        "tropo-validate.py", r"""r'---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)'""",
        r"""r'---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)'""", [scenario_readers_agree], "[CRLF surface]"),
    "allocation-counts-receipts": (
        MF, "    return max(set(receipt_seqs) | set(snapshot_seqs), default=0) + 1\n",
        "    return 1 + len(set(receipt_seqs))\n", [scenario_allocation], "the orphan's own path"),
    "status-drops-audit": (MF, '        entry["audit"] = _audit(f)\n', '        entry["audit"] = {}\n',
                           [scenario_status_audit], "status does not show"),
    "commit-takes-linked-files": (
        MF, "    not_committed = sorted(_dirty(root, linked))\n",
        "    paths += sorted(_dirty(root, linked))\n    not_committed = []\n", [scenario_commit],
        "was committed under the fold's trailer"),
    "snapshots-not-committed": (MF, "    paths += snapshots\n", "    pass\n", [scenario_commit],
                                "a snapshot a receipt names must be committed"),
}
COPIED = ("tropo-memory-fold.py", "tropo-check-memory-freshness.py", "tropo-commit.py", "tropo-validate.py",
          "tropo-studio-status.py")


def copy_tools(dest: Path) -> Path:
    dest.mkdir(parents=True)
    shutil.copytree(TOOLS / "lib", dest / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    for name in COPIED:
        shutil.copy2(TOOLS / name, dest / name)
    return dest


def run_control(name: str):
    """(exit code, report). 1 CAUGHT for the intended reason; 0 MISSED; 2 refused or void."""
    rel, old, new, scenarios, phrase = CONTROLS[name]
    tmp = Path(tempfile.mkdtemp(prefix=f"memfold-control-{name}-"))
    report = []
    try:
        tools = copy_tools(tmp / "tools")
        for scenario in scenarios:
            baseline = scenario(tools)
            if baseline:
                report.append(f"CONTROL REFUSED: {scenario.__name__} is not green on the unmutated copy: "
                              f"{baseline}")
                return 2, report
        report.append(f"baseline: {', '.join(f.__name__ for f in scenarios)} green on the unmutated copy")
        path = tools / rel
        text = path.read_text(encoding="utf-8")
        hits = text.count(old)
        if hits != 1:
            report.append(f"CONTROL DID NOT APPLY: {name}: the anchor occurs {hits} times in {rel}")
            return 2, report
        mutated = text.replace(old, new, 1)
        path.write_text(mutated, encoding="utf-8")
        if path.read_text(encoding="utf-8") != mutated or mutated == text:
            report.append(f"CONTROL DID NOT APPLY: {name}: {rel} does not hold the mutation")
            return 2, report
        report.append(f"CONTROL APPLIED: {name}: {rel}: {old.strip()!r} -> {new.strip()!r}")
        violations = []
        for scenario in scenarios:
            violations += [f"{scenario.__name__}: {v}" for v in scenario(tools)]
        report += [f"  violation: {v}" for v in violations]
        if not violations:
            report.append(f"MISSED {name}: the scenarios stayed green with the mechanism removed")
            return 0, report
        named = [v for v in violations if phrase in v]
        if not named:
            report.append(f"CONTROL REFUSED: {name} turned red, but for no violation naming {phrase!r}")
            return 2, report
        report.append(f"CAUGHT {name}: {len(violations)} violation(s); the first naming the mechanism: {named[0]}")
        return 1, report
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Controls(unittest.TestCase):
    """Every named control turns its scenario red by the violation that names its mechanism."""

    def test_every_anchor_occurs_exactly_once(self):
        for name, (rel, old, new, scenarios, phrase) in CONTROLS.items():
            with self.subTest(control=name):
                self.assertEqual((TOOLS / rel).read_text(encoding="utf-8").count(old), 1)

    def test_every_control_is_caught_for_its_reason(self):
        for name in CONTROLS:
            with self.subTest(control=name):
                code, report = run_control(name)
                self.assertEqual(code, 1, "\n".join(report))


def control_main(argv: list):
    if "--list-controls" in argv:
        for name, (rel, old, new, scenarios, phrase) in CONTROLS.items():
            print(f"{name}: {rel}; scenarios {', '.join(f.__name__ for f in scenarios)}; must name {phrase!r}")
        return 0
    if "--control" not in argv:
        return None
    i = argv.index("--control")
    name = argv[i + 1] if i + 1 < len(argv) else ""
    if name not in CONTROLS:
        print(f"CONTROL REFUSED: unknown control {name!r}; known: {', '.join(CONTROLS)}")
        return 2
    code, report = run_control(name)
    print("\n".join(report))
    return code


if __name__ == "__main__":
    _code = control_main(sys.argv[1:])
    if _code is not None:
        sys.exit(_code)
    unittest.main(verbosity=2)
