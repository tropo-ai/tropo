#!/usr/bin/env python3
"""Declared acceptance controls for dev-spec f01592f200c8 (Agent Lifecycle v4 slice 1). Talos T105.

usage: python3 -B vault/tools/tests/acceptance_control_boot_view_f01592f200c8.py <case>

Shape (A194's and Metis G146's): positive -> one named fault -> the AC's own test class must
fail. Each case copies vault/tools into a throwaway folder (the agent and entry folders the
live cases read are linked in, read-only), so the tree it runs from is never edited and there
is nothing to restore. The unmutated copy must pass the class first; the fault must place
exactly once; then the fault run's real failing exit status is returned, so tropo-verify reads
`control_expect: fail` from the bytes. Exit 126 means the control could not be established: the
positive failed, the fault did not place exactly once, or the fault run passed. A 126 is never
evidence of anything.

Each fault is the regression a real hand would make, not the clean removal of a mechanism.
This file is outside the runner's test_*.py glob on purpose: it is an instrument, not a suite.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEST = "vault/tools/tests/test_boot_view_f01592f200c8.py"
VIEW = "vault/tools/lib/boot_view.py"
OBC = "vault/tools/lib/orient_boot_current.py"
ORIENT = "vault/tools/tropo-orient.py"

CASES = {
    # AC1: render the whole identity file instead of its section texts.
    "include-status-notes": dict(file=VIEW, cls="IdentityWholeOnceHistoryHome",
        old='        out.append(_verbatim(s.text))\n',
        new='        out.append((reader.root / s.source).read_text(encoding="utf-8"))\n'),
    # AC2: keep the bounded view's path-and-digest letter, with no text.
    "letter-path-only": dict(file=VIEW, cls="LetterVerbatimOrStated",
        old='    return Section("Letter", outcome, _verbatim(text), source=rel, pieces=[(rel, "letter", text)])\n',
        new='    return Section("Letter", outcome, "", source=rel)\n'),
    # AC3: an unavailable inventory's empty rows read as found-empty.
    "unavailable-reads-empty": dict(file=VIEW, cls="NextWorkOneReader",
        old='    if inventory_status == "unavailable":\n        return "unavailable: {}"',
        new='    if False:\n        return "unavailable: {}"'),
    # AC4: report the first attempt's outcome.
    "first-attempt-wins": dict(file=VIEW, cls="OperationsFinalOutcome",
        old="        final = attempts[-1]\n", new="        final = attempts[0]\n"),
    # AC5: cut studio memory at a byte budget instead of at the tier boundary.
    "memory-first-n-bytes": dict(file=VIEW, cls="MemoryCurrentTier",
        old="        tier, rest = _studio_current_tier(text)\n",
        new="        tier, rest = text[:120], _studio_current_tier(text)[1]\n"),
    # AC7: withhold a part without listing it.
    "omit-from-omitted": dict(file=VIEW, cls="NothingWithheldSilently",
        old="    for w in texts.withheld:\n",
        new='    for w in [w for w in texts.withheld if w["part"] != "§Status-Notes"]:\n'),
    # AC8: truncate an oversized section rather than chunk it.
    "truncate-over-budget": dict(file=VIEW, cls="FitsTheReader",
        old="        continued.append(s.name)\n        for ln in lines:\n",
        new="        continued.append(s.name)\n        for ln in lines[:1000]:\n"),
    # AC10: drop the view status from the delivery results.
    "drop-view-status-propagation": dict(file=OBC, cls="DeliveryBindsView",
        old="        if view:\n            out['view'] = dict(view)\n", new=""),
    # AC12: attest whatever the re-derived list and pathnames hold, never the offering.
    "attest-current-pathname": dict(file="vault/tools/tropo-compact-continue.py", cls="ContinuationReadsOfferedView",
        old='    changes = []\n    if offered.get("mode") != now.get("mode"):\n',
        new='    return []\n    changes = []\n    if offered.get("mode") != now.get("mode"):\n'),
    # AC6: one tool the fast path runs loses belt: true; the coverage test must name it. (Renamed from
    # "drop-belt-tool" by the cutover assembly: the two parents of the merge each defined that key with a different
    # fault, and a dict literal keeps only the last, which silently dropped this one.)
    "drop-belt-tool-sync": dict(file="vault/tools/tropo-sync.py", cls="ToolbeltRoutesEveryMoment",
        old="belt: true\nbelt_moment: talk to the crew\n", new="belt_moment: talk to the crew\n"),
    # AC9: one undispositioned line telling an agent to read the Studio Map, in a Boot-Extension.
    "undispositioned-read-line": dict(file="vault/agents/3031ffa3.md",
        cls="ReadContractOneCommit.test_every_route_line_naming_a_dropped_read_has_a_reviewed_disposition",
        old="## Group 2 Additions (Context Loading)\n",
        new="## Group 2 Additions (Context Loading)\n\n- Read `docs/tropo-studio-map.md` whole at every boot.\n"),
    # AC13: the plain soul command, payload and all, back in the fast path.
    "fast-path-plain-soul": dict(file=".tropo/boot-fast-path.md", cls="SoulDeliveredOnce",
        old="soul --agent <slug> --terse`", new="soul --agent <slug>`"),
    # AC11: swallow the builder's error and leave the previous view in place.
    "swallow-builder-error": dict(file=ORIENT, cls="DegradationLoudAndLocal",
        old='        failure = f"{type(error).__name__}: {error}"\n        text = boot_view.stub(',
        new='        return 0\n        text = boot_view.stub('),
    # AC6: one tool the fast path runs (tropo-studio-status, which today's fast path names; not the exempted
    # crew-brief renderer, A209 evt 2132) loses belt: true; the coverage test must name it.
    "drop-belt-tool": dict(file="vault/tools/tropo-studio-status.py", cls="ToolbeltRoutesEveryMoment",
        old="belt: true\nbelt_moment: boot and recover\n", new="belt_moment: boot and recover\n"),
    # AC10 (A209 review 4): a packet rerun is a second writer of the delivery record and drops the view binding.
    "packet-rerun-drops-view": dict(file=OBC, cls="DeliveryRecordSingleView",
        old="    _carry_bound_view(root, path, record)\n", new=""),
    # AC10 (A209 review 9, corrected evt 2134): a source absent or unreadable at build time is not witnessed.
    "drop-presence-witness": dict(file=ORIENT, cls="ViewSourcesAreBound",
        old='        witnesses = _presence_witnesses({rel: s for rel, s in view.sources.items() if not s.get("sha256")})\n',
        new="        witnesses = {}\n"),
    # AC10 (same): the run journal bound by its whole sha256, so every later milestone turns the line stale.
    "bind-the-whole-journal": dict(file=ORIENT, cls="ViewSourcesAreBound",
        old="        journal = sources.pop(journal_rel, None) if journal_rel else None\n", new="        journal = None\n"),
    # AC11 (A209 review 5): a packet failure leaves the predecessor's view in place, with no stub.
    "packet-failure-keeps-old-view": dict(file=ORIENT, cls="PacketFailureWritesAStub",
        old="        print(json.dumps(answer) if args.json or args.packet else render_text(answer))\n"
            "        if args.boot and args.view:\n            _view_unavailable(args, str(error))\n",
        new="        print(json.dumps(answer) if args.json or args.packet else render_text(answer))\n"),
    # AC12 (A209 review 8, gate condition): the continuation stops telling orient which run it is bound to.
    "continue-drops-bound-run": dict(file="vault/tools/tropo-compact-continue.py", cls="ContinuationReadsOfferedView",
        old='    if activation_run:\n        argv += ["--activation-run", str(activation_run)]\n', new=""),
    # AC12 (same): orient ignores the run it is told and takes the newest folder by name.
    "orient-ignores-bound-run": dict(file=ORIENT, cls="OperationsReadsItsBoundRun",
        old='        run = _activation_run(agent, generation, getattr(args, "activation_run", None))\n        view = boot_view.build(',
        new='        run = _activation_run(agent, generation)\n        view = boot_view.build('),
    # AC6: the dated exemption is deleted by the cutover (condition 3), so its control ("stale-exemption": the
    # exempted tool joins the belt and the exemption stays) has no premise left. It is replaced, not dropped: the
    # formerly exempt crew-brief renderer, named by the fast path, must now FAIL the coverage check.
    "exempt-tool-named-by-the-boot": dict(file=".tropo/boot-fast-path.md", cls="ToolbeltRoutesEveryMoment",
        old="- **First-boot tour:**",
        new="- **Crew brief:** `python3 vault/tools/6510afc7.py` re-renders it.\n- **First-boot tour:**"),
    # AC4 (A209's mutation G1-M1 at 008c295e5): Operations sorts the attempts by their TEXT, so attempt 10 sorts before 2.
    "attempts-sorted-as-text": dict(file=VIEW, cls="OperationsFinalOutcome",
        old='        attempts = sorted(by_op[op], key=lambda r: r.get("attempt") or 0)\n',
        new='        attempts = sorted(by_op[op], key=lambda r: str(r.get("attempt") or 0))\n'),
    # AC11 (G1-M5): the stub's list of unread sections loses one name; the six are written out in the test.
    "stub-loses-toolbelt": dict(file=VIEW, cls="DegradationLoudAndLocal",
        old='REQUIRED = ("Identity", "Letter", "Next work", "Operations", "Memory", "Toolbelt")\n',
        new='REQUIRED = ("Identity", "Letter", "Next work", "Operations", "Memory")\n'),
    # Job 25 (Argus 3366): the belt is what the tools declare, not a pinned 31. A tool added after the pin (tropo-people.py) goes
    # missing from the belt; the old `31 == len(entries)` would have read 31 and passed, the derived comparison names the file.
    # (the one test, not the class: ToolbeltV2's other tests read git history and .tropo files a throwaway copy does not carry)
    "belt-skips-a-later-tool": dict(file="vault/tools/tropo-generate-capability-catalogs.py",
        cls="ToolbeltV2.test_membership_moves_exactly_as_ruled_and_smoke_stays",
        expect=("the belt differs from what the tools declare", "tropo-people.py"),
        old='            fm["_kind"] = "tool"\n            entries.append(fm)\n',
        new='            fm["_kind"] = "tool"\n            if src.stem != "tropo-people":\n                entries.append(fm)\n'),
}

LAST_STDERR = [""]   # the stderr of the last run_class, for a case's `expect`


def run_class(tree: Path, cls: str) -> int:
    proc = subprocess.run([sys.executable, "-B", TEST, cls], cwd=str(tree), capture_output=True, text=True,
                          env={"PYTHONPATH": ".:vault/tools", "PATH": "/usr/bin:/bin:/usr/local/bin"}, timeout=900)
    names = []
    for ln in proc.stderr.splitlines():
        if ln.startswith(("FAIL:", "ERROR:")):
            name = ln.split(" (")[0]
            if name not in names:
                names.append(name)
    summary = [ln for ln in proc.stderr.splitlines() if ln.startswith(("Ran ", "OK", "FAILED"))]
    print("  " + "\n  ".join(names + summary))
    LAST_STDERR[0] = proc.stderr
    return proc.returncode


def copy_tree(dest: Path, fault_file: str = "") -> Path:
    """vault/tools and the two boot files are copied (a fault may edit them); the agent folders,
    entries, canon and entry routes are linked read-only, except the entries folder when a fault
    edits an entry, which is then copied."""
    shutil.copytree(ROOT / "vault/tools", dest / "vault/tools", ignore=shutil.ignore_patterns("__pycache__"))
    (dest / ".tropo").mkdir(parents=True)          # AC6 reads the two boot files the fast path and digest are
    for rel in (".tropo/boot-fast-path.md", ".tropo/boot-digest.md"):
        shutil.copy2(ROOT / rel, dest / rel)
    (dest / "agents").symlink_to(ROOT / "agents", target_is_directory=True)
    if fault_file.startswith("vault/agents/"):
        shutil.copytree(ROOT / "vault/agents", dest / "vault/agents")
    else:
        (dest / "vault/agents").symlink_to(ROOT / "vault/agents", target_is_directory=True)
    (dest / "vault/playbooks").symlink_to(ROOT / "vault/playbooks", target_is_directory=True)
    for rel in ("CLAUDE.md", "AGENTS.md", "START-TROPO.md"):
        if (ROOT / rel).exists():
            (dest / rel).symlink_to(ROOT / rel)
    return dest


def main(argv) -> int:
    if len(argv) != 2 or argv[1] not in CASES:
        print("usage: {} <case>\ncases: {}".format(argv[0], ", ".join(CASES)))
        return 2
    case = CASES[argv[1]]
    tmp = Path(tempfile.mkdtemp(prefix="bootview-control-"))
    try:
        print("positive: {} on the unmutated copy".format(case["cls"]))
        if run_class(copy_tree(tmp / "positive", case["file"]), case["cls"]) != 0:
            print("126: the positive failed; the control is not established")
            return 126
        tree = copy_tree(tmp / "fault", case["file"])
        path = tree / case["file"]
        text = path.read_text(encoding="utf-8")
        if text.count(case["old"]) != 1:
            print("126: the fault {!r} places {} times in {}, not once".format(argv[1], text.count(case["old"]),
                                                                              case["file"]))
            return 126
        path.write_text(text.replace(case["old"], case["new"], 1), encoding="utf-8")
        print("fault: {} placed in {}; {} must fail".format(argv[1], case["file"], case["cls"]))
        code = run_class(tree, case["cls"])
        if code == 0:
            print("126: the fault run passed; the test cannot see this regression")
            return 126
        missing = [text for text in case.get("expect", ()) if text not in LAST_STDERR[0]]
        if missing:
            print("126: the fault run is red, but not for the reason this control names: its failure lacks {!r}".format(missing))
            return 126
        return code
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
