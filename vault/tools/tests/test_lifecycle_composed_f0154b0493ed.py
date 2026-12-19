#!/usr/bin/env python3
"""f0154b0493ed AC21: the composed path of a generation's end, on one throwaway Studio.

Steps A (the close) and B (the memory fold) each pass alone; this file runs them together, because
a seam between them is where a defect would live. One scratch Studio (Step A's: a work clone on main
with a REAL bare origin, an emitter stub, the real tropo-check-events), seeded with Step B's memory
folder shaped like a real agent's. The production entry points run as subprocesses; faults are the
named test hooks, never mocks. In order:

  Z1 is born; a message addressed to its party waits, and a neighbour has an uncommitted paragraph in
  the Captain's Log. Z1 retires with a FAILING emitter and a FAILING push URL and a fault after the
  memo write (killed); the retry, both still failing (the memo reconciled, the broadcast failed, the
  commit not pushed); the retry with both working (the broadcast sent once, delivered). The fold is
  begun (it shows the close's memo line unfolded). Z2 is born and pins; Z1's publish carries the pin,
  is killed after the replace, and is reconciled. The backstop (freshness) names the fold as debt
  while it is stalled and shows none after; status shows published. At the end every effect happened
  once, Z2's message is still new to Z2 (nothing consumed it), and origin holds exactly Z1's own close
  content (not the neighbour's paragraph, not the fold, not Z2's pin).

    cd vault/tools && python3 -B tests/test_lifecycle_composed_f0154b0493ed.py
    cd vault/tools && python3 -B tests/test_lifecycle_composed_f0154b0493ed.py --control no-reconcilers
    cd vault/tools && python3 -B tests/test_lifecycle_composed_f0154b0493ed.py --list-controls

CONTROLS follow Step B's contract: a control copies vault/tools to a temporary tree, proves the scenario
green there UNMUTATED, applies its one-line mutations (each asserted to apply exactly once), prints
`CONTROL APPLIED`, runs the scenario again and judges its violations against the phrases that name the
mechanism removed. Exit 1: CAUGHT for the intended reason. Exit 0: MISSED (the scenario stayed green).
Exit 2: `CONTROL REFUSED` or `CONTROL DID NOT APPLY` (the baseline was not green, an anchor did not
occur once, or it went red for another reason). `no-reconcilers` is the spec's control: it removes BOTH
reconcilers (the close's effect reconcile, which finds what an interrupted run left, and the fold's
reconcile command) and must be caught for both reasons; `no-close-reconciler` and `no-fold-reconciler`
prove each half on its own.

Run with PYTHONPATH unset.
"""
from __future__ import annotations

import os
import sys
import tempfile

if not os.environ.get("TROPO_TELEMETRY_ROOT"):
    os.environ["TROPO_TELEMETRY_ROOT"] = tempfile.mkdtemp(prefix="composed-telemetry-")
os.environ["TROPO_ORIGIN"] = "test"

import json  # noqa: E402
import pathlib  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import unittest  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path.insert(0, str(HERE))
import test_close_effects_f0154b0493ed as ca  # noqa: E402  (Step A's scratch Studio, its stubs and counters)
import test_memory_fold_f0154b0493ed as ft  # noqa: E402  (Step B's surface, pins and fault hooks)

AGENT, GEN, SUCC = ca.AGENT, ca.GEN, ca.SUCC
MEM = f"agents/{AGENT}/.tropo-capsule/memory"
RECEIPTS_REL = f"{MEM}/folds.jsonl"
KILL_AFTER_REPLACE = {"TROPO_FOLD_FAULT": "after-replace-before-published"}
SELF = pathlib.Path(__file__).name

#: Step B's surface for this agent: its frontmatter fold fields, three pins that link entry files, the
#: boundary at 1 (the seeded memo log's one line). `ft.folded()` and the pin constants work on it as is.
SURFACE = (ft.SURFACE.replace("agent: talos", f"agent: {AGENT}")
           .replace("generation: T106\n", f"generation: {GEN}\n")
           .replace("last_curated_generation: T105", "last_curated_generation: Z0")
           .replace("last_curated_boundary: 6", "last_curated_boundary: 1")
           .replace("curated_by: talos-t105 (post-retirement self-fold)", "curated_by: zephyr-z0")
           .replace("fold_notes: history/g-t105-fold-notes.md", "fold_notes: history/g-z0-fold-notes.md")
           .replace("# Talos", "# Zephyr"))
assert "talos" not in SURFACE.lower() and "last_curated_boundary: 1\n" in SURFACE and ft.PIN3 in SURFACE


def seeds() -> dict:
    """What the Studio gets beyond Step A's own seeds: Step B's surface and the entry files its pins link
    (the successor's pin links t107.md), and one message addressed to the party, waiting."""
    files = {ca.SURFACE_REL: SURFACE, ca.OTHER_STREAM_REL: ca.ADDRESSED}
    for name in ft.ENTRIES:
        files[f"{MEM}/entries/{name}"] = f"# {name}\n\nThe story behind the pin.\n"
    return files


def fold(s, *args, env=None, timeout=120):
    cmd = [sys.executable, "-B", str(TOOLS / "tropo-memory-fold.py"), "--root", str(s.root), "--json", *args]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=ft.child_env(env))
    return p.returncode, ft._parse(p.stdout), p.stderr


def freshness(s):
    p = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-check-memory-freshness.py"), "--studio", str(s.root),
                        "--agent", AGENT, "--json"], capture_output=True, text=True, timeout=120, env=ft.child_env())
    row = (ft._parse(p.stdout).get("rows") or [{}])[0]
    return p.returncode, row


def fold_label(s, fold_id):
    rc, out, err = fold(s, "status", "--agent", AGENT)
    return next((f["status"] for f in out.get("folds", []) if f["fold"] == fold_id), None)


def party_state(s):
    """The party's drain cursor and receipts, byte for byte: a close or a fold that consumed its events moves them."""
    return tuple(s.bytes(rel) for rel in (f"vault/events/.cursor-{ca.PARTY}.json",
                                          f"vault/events/receipts/{ca.PARTY}.jsonl"))


def origin_close_files(s):
    """Every path a Z1 close commit on ORIGIN carries."""
    files = set()
    for sha in s.close_commits(ref="main", where=s.origin):
        files |= set(ca.git(s.origin, "show", "--name-only", "--format=", sha).split())
    return files


# ═══════════════════════════════════ AC21: the composed path ═══════════════════════════════════
def scenario_composed() -> list:
    s = ca.Studio(real_check_events=True, extra=seeds())
    v = []
    try:
        # ── before anything: Z1 is born (seeded), a message waits for its party, a neighbour has
        #    an uncommitted paragraph in the Captain's Log.
        new_before, probe = ca._count_only(s)
        if not new_before:
            return [f"the addressed message is not new to the party before the close: {probe.stdout} {probe.stderr[-200:]}"]
        party0 = party_state(s)
        s.put(ca.LOG_REL, ca.NEIGHBOUR_PARAGRAPH, append=True)

        # ── the close: a failing emitter and a failing push URL, a fault after the memo write.
        s.emit_mode("fail")
        s.push_url(broken=True)
        r1 = s.retire(*ca.FULL, env={**ca.FAULT, "TROPO_CLOSE_FAULT": "after-memo-write"})
        if r1.rc != 75:
            return [f"the fault after-memo-write did not fire (exit {r1.rc}): {r1.err[-300:]}"]
        if len(s.memo_lines()) != 1:
            v.append(f"after the kill: {len(s.memo_lines())} memo lines carry {ca.CLOSE}, not one")

        # ── the retry, both still failing: the memo is found (reconciled), the broadcast fails, the commit stays local.
        r2 = s.retire(*ca.FULL)
        ca.once_each(s, v, "the retry with a failing emitter and push (memo reconciled, broadcast failed)", broadcast=False)
        if r2.effect("memo").get("outcome") != "reconciled":
            v.append(f"the retry's memo was {r2.effect('memo').get('outcome')!r}, not 'reconciled'")
        if r2.effect("broadcast").get("outcome") != "failed" or s.events():
            v.append(f"the retry's broadcast with a failing emitter was {r2.effect('broadcast').get('outcome')!r} "
                     f"with {len(s.events())} event(s)")
        if r2.out.get("delivery") != "committed-not-pushed":
            v.append(f"the retry with a failing push reported delivery {r2.out.get('delivery')!r}, not committed-not-pushed")

        # ── the retry, both working: the broadcast goes out once and the close is delivered.
        s.emit_mode("ok")
        s.push_url(broken=False)
        r3 = s.retire(*ca.FULL)
        if r3.out.get("delivery") != "delivered":
            v.append(f"the retry with both working was not delivered: {r3.out.get('delivery')!r} {r3.delivery_detail()}")
        if r3.effect("broadcast").get("outcome") != "performed":
            v.append(f"the working retry's broadcast was {r3.effect('broadcast').get('outcome')!r}, not performed")
        ca.once_each(s, v, "the close, delivered")
        # The broadcast sender tries a failing emitter up to three times in one run (by design); what
        # matters is that every call while it failed sent nothing and the working one was asked once.
        calls = (s.read(".test/emit-calls") or "").split()
        if calls.count("ok") != 1 or calls[-1:] != ["ok"] or not calls[:-1] or set(calls[:-1]) != {"fail"}:
            v.append(f"the emitter was called {calls}: wanted failing calls, then exactly one working call")
        if len(s.close_commits()) != 2:
            v.append(f"the close made {len(s.close_commits())} commits, not two (without the broadcast, then with it)")
        if party_state(s) != party0:
            v.append("the close moved the party's cursor or receipts: it consumed events")

        # ── origin holds exactly Z1's own content.
        origin_log = s.origin_file(ca.LOG_REL) or ""
        if origin_log.count(ca.MARK) != 1:
            v.append(f"origin holds {origin_log.count(ca.MARK)} Captain's Log sections of the close, not one")
        if "A neighbour's paragraph" in origin_log:
            v.append("origin holds the neighbour's uncommitted Captain's Log paragraph")
        if "A neighbour's paragraph" not in (s.read(ca.LOG_REL) or ""):
            v.append("the neighbour's paragraph left the work tree")
        if ca.CLOSE not in (s.origin_file(ca.STREAM_REL) or ""):
            v.append("origin lacks the broadcast's event line")
        if s.origin_file(ca.LETTER_REL) != ca.LETTER:
            v.append("origin does not hold the letter, byte for byte")
        # f015357f9b6c (R2, 876796e2ee): the close now commits the crew brief it rendered, so 00-crew-brief.md is its own path, not a neighbour's.
        foreign = origin_close_files(s) & {ca.NEIGHBOUR_STREAM_REL, ca.NEIGHBOUR_ENTRY_REL, "neighbour-staged.txt"}
        if foreign:
            v.append(f"a close commit on origin carries a neighbour's path: {sorted(foreign)}")
        origin_surface = s.origin_file(ca.SURFACE_REL)

        # ── the fold, begun by Z1 after the close; it shows the close's memo line unfolded.
        rc, begun, err = fold(s, "begin", "--agent", AGENT, "--by", f"{AGENT}-{GEN.lower()}")
        if rc != 0 or not begun.get("fold"):
            return v + [f"the fold did not begin (exit {rc}): {begun.get('reason') or begun.get('unparsed') or err[-300:]}"]
        fold_id = begun["fold"]
        want_n = (s.bytes(ca.MEMO_REL) or b"").count(b"\n")
        if begun.get("boundary") != want_n:
            v.append(f"begin fixed N={begun.get('boundary')}, not the log's {want_n} newline-terminated lines")
        if not any(ca.CLOSE in w.get("text", "") for w in begun.get("window", [])):
            v.append(f"begin's unfolded window does not show the close's memo line: {begun.get('window')}")

        # ── Z2 is born and pins; Z1's draft carries the pin.
        b = s.born()
        if b.out.get("generation") != SUCC:
            return v + [f"the successor was not born: {b}"]
        entry_z2, party_z2 = s.bytes(ca.ENTRY_REL), party_state(s)
        text = s.read(ca.SURFACE_REL)
        if text.count(ft.PIN3 + "\n") != 1:
            return v + ["fixture: the surface does not hold the anchor pin once"]
        s.put(ca.SURFACE_REL, text.replace(ft.PIN3 + "\n", ft.PIN3 + "\n" + ft.SUCCESSOR_PIN + "\n"))
        draft = s.base / "draft.md"
        draft.write_text(ft.folded(s.read(ca.SURFACE_REL)), encoding="utf-8")

        # ── the publish, killed after the replace; the backstop sees the stalled fold; reconcile finishes it.
        rc, out, err = fold(s, "publish", "--fold", fold_id, "--draft", str(draft), env=KILL_AFTER_REPLACE)
        if rc != 75:
            return v + [f"the publish was not killed after the replace (exit {rc}): {out.get('reason') or err[-300:]}"]
        if ft.fm_value(s.read(ca.SURFACE_REL), "last_fold") != fold_id:
            v.append("the kill came before the replace: the scenario proves nothing")
        if fold_label(s, fold_id) != "published-unreceipted":
            v.append(f"after the kill status reports {fold_label(s, fold_id)!r}, not published-unreceipted")
        rc, row = freshness(s)
        if fold_id not in [d.get("fold") for d in row.get("fold_debt", [])]:
            v.append(f"the backstop does not name the stalled fold {fold_id} as debt: {row.get('fold_debt')}")
        rc, out, err = fold(s, "reconcile", "--agent", AGENT)
        last = [r for r in _receipts(s) if r.get("fold") == fold_id][-1:]
        if not last or (last[0].get("state"), last[0].get("reconciled")) != ("published", True):
            v.append(f"after reconcile the fold is still not a reconciled published receipt: {last}")
        label = fold_label(s, fold_id)
        if label != "published":
            v.append(f"after reconcile the fold is still {label!r}, status does not show published")
        rc, row = freshness(s)
        if row.get("fold_debt"):
            v.append(f"after reconcile the backstop still shows fold debt: {row.get('fold_debt')}")
        published = s.read(ca.SURFACE_REL)
        if ft.SUCCESSOR_PIN not in published or ft.NEW_PIN not in published:
            v.append("the published surface lost the successor's pin or Z1's own new pin")
        if ft.fm_value(published, "last_curated_boundary") != str(want_n):
            v.append(f"the published surface's boundary is {ft.fm_value(published, 'last_curated_boundary')!r}, not {want_n}")

        # ── the end: every effect once, Z2's message still new to Z2, origin Z1's own content only.
        ca.once_each(s, v, "after the fold")
        new_after, probe = ca._count_only(s)
        if new_after is None or new_after < new_before:
            v.append(f"Z2's message is no longer new to Z2: {new_before} new before, {new_after} after")
        if party_state(s) != party_z2:
            v.append("the fold or its reconcile moved the party's cursor or receipts")
        if s.bytes(ca.ENTRY_REL) != entry_z2:
            v.append(f"{SUCC}'s unified entry changed after its birth")
        if s.origin_file(ca.SURFACE_REL) != origin_surface or ft.NEW_PIN in (s.origin_file(ca.SURFACE_REL) or ""):
            v.append("the fold's bytes reached origin (it publishes to the work tree only)")
        if len(s.close_commits(ref="main", where=s.origin)) != 2:
            v.append(f"origin holds {len(s.close_commits(ref='main', where=s.origin))} close commits, not two")
        return v
    finally:
        s.close()


def _receipts(s):
    text = s.read(RECEIPTS_REL) or ""
    return [json.loads(line) for line in ca._nl_lines(text) if line.strip()]


class ComposedPath(unittest.TestCase):
    maxDiff = None

    def test_the_close_and_the_fold_compose_with_every_effect_once_and_origin_holding_only_z1s_content(self):
        violations = scenario_composed()
        self.assertEqual([], violations, "\nVIOLATIONS:\n" + "\n".join(f"VIOLATION: {v}" for v in violations))


# ═══════════════════════════════════════ controls ═══════════════════════════════════════════════
#: The close's effect runner asks each effect's reconciler what an interrupted earlier run left (memo, log,
#: status note, receipts, broadcast: Step A) and the fold's reconcile command classifies a stalled publish
#: (Step B). Each anchor occurs once.
CLOSE_RECONCILE = ("lib/close_effects.py", "        evidence = reconcile() if reconcile else absent()\n",
                   "        evidence = absent()\n")
FOLD_RECONCILE = ("lib/memory_fold.py",
                  '        classified = _classify_publishing(p, table, read_bytes(p.surface), by or "tropo-memory-fold reconcile")\n',
                  "        classified = []\n")
DUP_MEMO = "duplicated memo"
STILL = "after reconcile the fold is still"
#: name -> (the edits, [the phrases every one of which a violation must name])
CONTROLS = {
    "no-reconcilers": ([CLOSE_RECONCILE, FOLD_RECONCILE], [DUP_MEMO, STILL]),
    "no-close-reconciler": ([CLOSE_RECONCILE], [DUP_MEMO]),
    "no-fold-reconciler": ([FOLD_RECONCILE], [STILL]),
}


def _scenario_in(tools: pathlib.Path):
    """Run the scenario from a copy of the tools, as a subprocess, and return (violations, finished)."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    p = subprocess.run([sys.executable, "-B", str(tools / "tests" / SELF), "--violations"], cwd=str(tools),
                       capture_output=True, text=True, env=env, timeout=1200)
    out = p.stdout.splitlines()
    return [ln[len("VIOLATION: "):] for ln in out if ln.startswith("VIOLATION: ")], any(ln.startswith("SCENARIO DONE") for ln in out), p


def run_control(name: str):
    """(exit code, report). 1 CAUGHT for the intended reasons; 0 MISSED; 2 refused or did not apply."""
    edits, phrases = CONTROLS[name]
    tmp = pathlib.Path(tempfile.mkdtemp(prefix=f"composed-control-{name}-"))
    report = []
    try:
        tools = tmp / "vault" / "tools"
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__"))
        base, finished, p = _scenario_in(tools)
        if base or not finished:
            report.append(f"CONTROL REFUSED: the scenario is not green on the unmutated copy: {base or p.stderr[-400:]}")
            return 2, report
        report.append("baseline: the composed scenario is green on the unmutated copy")
        for rel, old, new in edits:
            path = tools / rel
            text = path.read_text(encoding="utf-8")
            if text.count(old) != 1:
                report.append(f"CONTROL DID NOT APPLY: {name}: the anchor occurs {text.count(old)} times in {rel}")
                return 2, report
            mutated = text.replace(old, new, 1)
            path.write_text(mutated, encoding="utf-8")
            if path.read_text(encoding="utf-8") != mutated or mutated == text:
                report.append(f"CONTROL DID NOT APPLY: {name}: {rel} does not hold the mutation")
                return 2, report
            report.append(f"CONTROL APPLIED: {name}: {rel}: {old.strip()!r} -> {new.strip()!r}")
        violations, finished, p = _scenario_in(tools)
        report += [f"  violation: {v}" for v in violations]
        if not finished:
            report.append(f"CONTROL REFUSED: {name}: the mutated scenario crashed instead of asserting: {p.stderr[-400:]}")
            return 2, report
        if not violations:
            report.append(f"MISSED {name}: the scenario stayed green with the mechanism removed")
            return 0, report
        unnamed = [ph for ph in phrases if not any(ph in v for v in violations)]
        if unnamed:
            report.append(f"CONTROL REFUSED: {name} turned red, but no violation names {unnamed}")
            return 2, report
        report.append(f"CAUGHT {name}: {len(violations)} violation(s), naming every mechanism removed: {phrases}")
        return 1, report
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Controls(unittest.TestCase):
    def test_every_anchor_occurs_exactly_once(self):
        for name, (edits, phrases) in CONTROLS.items():
            for rel, old, new in edits:
                with self.subTest(control=name, file=rel):
                    self.assertEqual((TOOLS / rel).read_text(encoding="utf-8").count(old), 1)


def main(argv):
    if "--list-controls" in argv:
        for name, (edits, phrases) in CONTROLS.items():
            print(f"{name}: {', '.join(rel for rel, _, _ in edits)}; must name {phrases}")
        return 0
    if "--violations" in argv:                    # internal: the control runner's child
        violations = scenario_composed()
        for v in violations:
            print(f"VIOLATION: {v}")
        print(f"SCENARIO DONE {len(violations)} violation(s)")
        return 0
    if "--control" in argv:
        i = argv.index("--control")
        name = argv[i + 1] if i + 1 < len(argv) else ""
        if name not in CONTROLS:
            print(f"CONTROL REFUSED: unknown control {name!r}; known: {', '.join(CONTROLS)}")
            return 2
        code, report = run_control(name)
        print("\n".join(report))
        return code
    return None


if __name__ == "__main__":
    _code = main(sys.argv[1:])
    if _code is not None:
        sys.exit(_code)
    unittest.main(verbosity=2)
