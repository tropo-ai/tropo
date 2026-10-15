#!/usr/bin/env python3
"""Declared controls for dev-spec f01592f200c8 review round B (argus-a209's pre-gate review,
sa.skeptic 288, findings 2, 3, 6, 7 and the first bullet of 10). Round-B builder for Talos T106.

usage: python3 -B vault/tools/tests/acceptance_control_boot_view_review_f01592f200c8.py <case>

The idiom of acceptance_control_boot_view_f01592f200c8.py: positive -> one named fault -> the
item's own test class must fail. Each case copies vault/tools into a throwaway folder (the agent
and entry folders linked in, read-only), so the tree it runs from is never edited and there is
nothing to restore. The unmutated copy must pass the class first; the fault must place exactly
once; then the fault run's real failing exit status is returned. Exit 126 means the control could
not be established: the positive failed, the fault did not place exactly once, or the fault run
passed. A 126 is never evidence of anything. The class runs with PYTHONPATH unset (the test file
puts its own vault/tools on the path).

Each fault puts back the defect its item fixed, as it stood at 723df7571 or in the writer.
This file is outside the runner's test_*.py glob on purpose: it is an instrument, not a suite.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEST = "vault/tools/tests/test_boot_view_review_f01592f200c8.py"
VIEW = "vault/tools/lib/boot_view.py"
IDENTITY = "vault/tools/lib/boot_identity.py"
BOOT_RUN = "vault/tools/tropo-boot-run.py"

CASES = {
    # Item 1 (finding 2): the Operations section never degrades, whatever it could not read.
    "operations-never-degrades": dict(file=VIEW, cls="OperationsDegradesAlone",
        old="        degraded=bool(unread),\n", new="        degraded=False,\n"),
    # Item 2 (finding 6, task f015f9f14609): split the section body with str.splitlines() again.
    "splitlines-in-assembly": dict(file=VIEW, cls="ByteVerbatimAssembly",
        old="    body = _lines(section.body) if section.body else []\n",
        new="    body = section.body.splitlines() if section.body else []\n"),
    # Item 2 in boot_identity: extract_section splits with str.splitlines() again.
    "splitlines-in-identity": dict(file=IDENTITY, cls="IdentityTextsByteVerbatim",
        old="    lines = _split_lines(text)\n", new="    lines = text.splitlines()\n"),
    # A209's event 2150 (task f015f9f14609): the producer read translates CRLF and a lone CR again.
    "read-text-translates-newlines": dict(file=IDENTITY, cls="IdentityTextsByteVerbatim",
        old='        return path.read_bytes().decode("utf-8")\n',
        new='        return path.read_text(encoding="utf-8")\n'),
    # The same item: the frontmatter fence is found only with a bare "\n", so a CRLF entry has none.
    "frontmatter-fence-lf-only": dict(file=IDENTITY, cls="IdentityTextsByteVerbatim",
        old='_FENCE_OPEN = re.compile(r"---\\r?\\n")\n', new='_FENCE_OPEN = re.compile(r"---\\n")\n'),
    # Task f015f9f14609 in lib/lifecycle_target.py: the journal and lineage reader splits with splitlines() again.
    "rows-split-with-splitlines": dict(file="vault/tools/lib/lifecycle_target.py", cls="JournalRowsSplitAtNewlineOnly",
        old="path.read_text().split('\\n') if s.strip()]", new="path.read_text().splitlines() if s.strip()]"),
    # AC8 (A209's mutation G1-M4 at 008c295e5): the locked 1,800-line limit moves by one, up and down. The tests count the
    # complete rendered part and assert the literal 1800, so each goes red by behaviour.
    "line-limit-up-one": dict(file=VIEW, cls="LineLimitIsTheLockedEighteenHundred",
        old="PART_MAX_LINES = 1800\n", new="PART_MAX_LINES = 1801\n"),
    "line-limit-down-one": dict(file=VIEW, cls="LineLimitIsTheLockedEighteenHundred",
        old="PART_MAX_LINES = 1800\n", new="PART_MAX_LINES = 1799\n"),
    # Task f0158ede5d84: lay the parts out against the SHORTEST header (the one that lists a single part) again, as
    # the 8-round loop did before its first repack: the real header is longer, so it outgrows what was reserved.
    "reserve-the-shortest-header": dict(file=VIEW, cls="PartsAlwaysSettle",
        old="        head = header([[top, top]] * k, continued)\n", new="        head = header([[1, 1]] * k, continued)\n"),
    # Item 3 (finding 7): leave the long-line pointer to assemble(), after Omitted is built and
    # with no reader, as at 723df7571: no file, no file line, nothing in Omitted.
    "pointer-after-omitted": dict(file=VIEW, cls="PointerLocatesItsSource",
        old="    sections = [_place(s, reader, omitted) for s in sections]\n", new=""),
    # Item 4 (finding 3, the false count): the recent events the view does not print go uncounted.
    "recent-counted-as-shown": dict(file=VIEW, cls="RecentActivityCounted",
        old="    if recent:\n", new="    if False:\n"),
    # Item 5 (finding 10, first bullet): the writer renames a journaled field the view prints.
    "rename-journaled-field": dict(file=BOOT_RUN, cls="ChainedSyncJournal",
        old='        "origin_bus_for_agent": result.get("origin_bus_for_agent"),\n',
        new='        "origin_bus": result.get("origin_bus_for_agent"),\n'),
}


def run_class(tree: Path, cls: str) -> int:
    proc = subprocess.run([sys.executable, "-B", TEST, cls], cwd=str(tree), capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin:/usr/local/bin"}, timeout=900)
    names = []
    for ln in proc.stderr.splitlines():
        if ln.startswith(("FAIL:", "ERROR:", "AssertionError:")):
            name = ln.split(" (")[0] if not ln.startswith("AssertionError:") else ln[:400]
            if name not in names:
                names.append(name)
    summary = [ln for ln in proc.stderr.splitlines() if ln.startswith(("Ran ", "OK", "FAILED"))]
    print("  " + "\n  ".join(names + summary))
    return proc.returncode


def copy_tree(dest: Path) -> Path:
    shutil.copytree(ROOT / "vault/tools", dest / "vault/tools", ignore=shutil.ignore_patterns("__pycache__"))
    (dest / "agents").symlink_to(ROOT / "agents", target_is_directory=True)
    (dest / "vault/agents").symlink_to(ROOT / "vault/agents", target_is_directory=True)
    return dest


def main(argv) -> int:
    if len(argv) != 2 or argv[1] not in CASES:
        print("usage: {} <case>\ncases: {}".format(argv[0], ", ".join(CASES)))
        return 2
    case = CASES[argv[1]]
    tmp = Path(tempfile.mkdtemp(prefix="bootview-review-control-"))
    try:
        print("positive: {} on the unmutated copy".format(case["cls"]))
        if run_class(copy_tree(tmp / "positive"), case["cls"]) != 0:
            print("126: the positive failed; the control is not established")
            return 126
        tree = copy_tree(tmp / "fault")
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
        return code
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
