#!/usr/bin/env python3
"""f0150d693472: the mutation controls for the retained-home entry guards (A213 2731; Metis G152 1517).

Each mutant is a regression a real hand could make to the rule, an entry guard or a reader, and each must turn its NAMED tests in
test_retained_home_entries_f0150d693472 RED BY AN ASSERTION: every named test must appear among the failures, and no test may error (a red by
import error, crash or timeout proves nothing and counts as a miss). The unmutated copy must be green first, so every red is the mutant's own.

    (a) rule-counts-ancestors         the rule reads the whole path, so a Studio under a same-named ancestor is a retained home
    (b) rule-no-symlink-fallback      a root spelled through a symlink no longer agrees with the path
    (c) rule-outside-counts           a path not under the root is judged by its whole spelling
    (d) rule-counts-the-roots-name    the root's own name counts
    (e) refusal-without-the-path      the sentence does not name what it refused
    (f) refusal-always                a live path is refused too (the over-refusal control)
    (g) ingest-guard-dropped          cmd_ingest's root is not asked
    (h) ingest-says-nothing           no WARN on stderr
    (i) ingest-result-silent          no `retained_home` in the result
    (j) pass-guard-dropped            the ungoverned pass's scan root is not asked
    (k) create-sidecar-guard-dropped  direct create-sidecar is not asked
    (l) create-sidecar-ignores-mount  the Studio root is the base even for a mounted source
    (m) mount-guard-dropped           tropo-folder mount is not asked
    (n) resolve-guard-dropped         tropo-folder reconcile --resolve is not asked
    (o) backfill-sweep-guard-dropped  the marker sweep walks the home
    (p) backfill-binding-dropped      the tool no longer binds the predicate
    (q) trust-catalog-guard-dropped   the mounted sidecar catalog reads the home
    (r) manifest-hidden-rule-dropped  the manifest's hidden-folder rule (the only thing refusing a row in the home) is gone

    env -u PYTHONPATH python3 -B vault/tools/tests/mutate_retained_home_entries_f0150d693472.py [--check]

Works on a throwaway copy of vault/tools (the real tree is never edited). Each anchor must occur EXACTLY once in its file. The copy's file is
restored after every mutant whatever happens, a SIGTERM, SIGINT or SIGHUP included, and the copy is removed at the end. `--check` only verifies
the anchors (count-only, no test run). Exit 0 only when the baseline is green and every mutant is caught.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
TEST = "test_retained_home_entries_f0150d693472"
T = f"tests.{TEST}."
HOME_FILE, WALKER, FOLDER = "lib/legacy_home.py", "tropo-import-walker.py", "tropo-folder.py"
BACKFILL, TRUST = "tropo-backfill-styles.py", "lib/mounted_projection_trust.py"
MANIFEST_LIB = "lib/import_manifest.py"

RULE = "TheRule.test_the_rule_counts_only_components_below_the_studio_root"
ANCESTOR = "EveryWalkerEntry.test_a_studio_under_a_same_named_ancestor_ingests_and_creates_normally"
INGEST_AT = "EveryWalkerEntry.test_an_ingest_root_at_the_home_selects_nothing_and_says_why"
INGEST_IN = "EveryWalkerEntry.test_an_ingest_root_inside_the_home_selects_nothing_and_says_why"
PASS = "EveryWalkerEntry.test_the_ungoverned_pass_rooted_at_or_inside_the_home_emits_nothing_and_says_why"
CREATE = "EveryWalkerEntry.test_create_sidecar_on_a_retained_file_refuses_naming_it_and_writes_nothing"
LIVE_INGEST = "EveryWalkerEntry.test_an_ingest_root_at_a_live_sibling_selects_as_before"
LIVE_CREATE = "EveryWalkerEntry.test_create_sidecar_on_a_live_file_still_works"
LIVE_PINS = [
    LIVE_INGEST, LIVE_CREATE,
    "EveryWalkerEntry.test_the_default_root_still_selects_the_live_file_and_none_of_the_history",
    "EveryWalkerEntry.test_the_ungoverned_pass_rooted_at_a_live_sibling_emits_its_file",
    "EveryWalkerEntry.test_a_mounted_live_source_under_a_same_named_ancestor_is_not_refused",
    "TheFolderToolEntry.test_mount_of_the_live_sibling_still_works",
    "TheFolderToolEntry.test_reconcile_resolve_to_the_live_folder_still_works",
]

# (name, file, old, new, named tests)
MUTATIONS = [
    ("(a) rule-counts-ancestors", HOME_FILE, "            return candidate.relative_to(base).parts\n", "            return candidate.parts\n",
     [RULE, ANCESTOR]),
    ("(b) rule-no-symlink-fallback", HOME_FILE,
     "    for candidate, base in ((path, root), (path.resolve(), root.resolve())):\n",
     "    for candidate, base in ((path, root),):\n",
     ["TheRule.test_a_root_given_through_a_symlink_is_the_same_root"]),
    ("(c) rule-outside-counts", HOME_FILE, "    return ()\n", "    return path.parts\n", [RULE]),
    ("(d) rule-counts-the-roots-name", HOME_FILE, "            return candidate.relative_to(base).parts\n",
     "            return (base.name,) + candidate.relative_to(base).parts\n", [RULE]),
    ("(e) refusal-without-the-path", HOME_FILE,
     '    return (f"{path} is at or inside a retained home ({LEGACY_SIDECARS}/): retained copies are history, never live source, "\n',
     '    return (f"a path is at or inside a retained home ({LEGACY_SIDECARS}/): retained copies are history, never live source, "\n',
     ["TheRule.test_the_refusal_names_the_path_and_the_home_and_a_live_path_has_none", CREATE]),
    ("(f) refusal-always", HOME_FILE, "    if not in_retained_home(path, root):\n        return None\n", "    if False:\n        return None\n",
     [*LIVE_PINS, "TheRule.test_the_refusal_names_the_path_and_the_home_and_a_live_path_has_none"]),
    ("(g) ingest-guard-dropped", WALKER, "    home_refusal = legacy_home.refusal(scan_root, mount_root or studio_root)\n", "    home_refusal = None\n",
     [INGEST_AT, INGEST_IN]),
    ("(h) ingest-says-nothing", WALKER, '    if home_refusal:\n        print(f"WARN: {home_refusal}", file=sys.stderr)\n',
     "    if home_refusal:\n        pass\n", [INGEST_AT, INGEST_IN]),
    ("(i) ingest-result-silent", WALKER, "            **({'retained_home': home_refusal} if home_refusal else {}),\n", "",
     [INGEST_AT, INGEST_IN]),
    ("(j) pass-guard-dropped", WALKER, "    in_home = legacy_home.refusal(scan_root, Path(mount_root) if mount_root else studio_root)\n",
     "    in_home = None\n", [PASS]),
    ("(k) create-sidecar-guard-dropped", WALKER, "    in_home = legacy_home.refusal(source_path, mount_root or studio_root)\n",
     "    in_home = None\n", [CREATE, "EveryWalkerEntry.test_a_mounted_source_in_the_mounts_own_home_refuses"]),
    ("(l) create-sidecar-ignores-mount", WALKER, "    in_home = legacy_home.refusal(source_path, mount_root or studio_root)\n",
     "    in_home = legacy_home.refusal(source_path, studio_root)\n",
     ["EveryWalkerEntry.test_a_mounted_source_in_the_mounts_own_home_refuses"]),
    ("(m) mount-guard-dropped", FOLDER, "    in_home = legacy_home.refusal(folder, root)\n", "    in_home = None\n",
     ["TheFolderToolEntry.test_mount_refuses_a_path_inside_the_studios_retained_home"]),
    ("(n) resolve-guard-dropped", FOLDER,
     "            in_home = legacy_home.refusal(named, root)   # the same entry as `mount`: the named folder becomes the mount's root\n",
     "            in_home = None\n",
     ["TheFolderToolEntry.test_reconcile_resolve_refuses_a_path_inside_the_studios_retained_home"]),
    ("(o) backfill-sweep-guard-dropped", BACKFILL, "        if legacy_home.in_retained_home(Path(root), studio_root):\n", "        if False:\n",
     ["TheOtherReaders.test_the_marker_backfill_sweep_does_not_offer_a_retained_marker_for_mirroring"]),
    ("(p) backfill-binding-dropped", BACKFILL, "from lib import legacy_home  # noqa: E402\n", "",
     ["TheOtherReaders.test_the_tool_binds_the_one_predicate"]),
    ("(q) trust-catalog-guard-dropped", TRUST, "        if legacy_home.in_retained_home(sidecar, mount_root):\n", "        if False:\n",
     ["TheOtherReaders.test_the_mounted_sidecar_catalog_holds_the_live_sidecar_and_not_the_retained_copy"]),
    ("(r) manifest-hidden-rule-dropped", MANIFEST_LIB,
     '        if part.startswith(".") or context.walker.matches_ignore(part, True, context.patterns):\n',
     '        if context.walker.matches_ignore(part, True, context.patterns):\n',
     ["AManifestRowInTheHomeIsRefused.test_a_source_in_the_home_and_the_home_itself_are_refused_by_plan"]),
]


#: Tests that must stay GREEN under a mutant (A213 2731: "the ancestor test must stay green with and without the guard"): a Studio under a
#: same-named ancestor is live whether or not an entry asks the rule, so dropping an entry guard cannot turn it red.
STAYS = {
    "(g) ingest-guard-dropped": [ANCESTOR],
    "(j) pass-guard-dropped": [ANCESTOR],
    "(k) create-sidecar-guard-dropped": [ANCESTOR],
    "(l) create-sidecar-ignores-mount": [ANCESTOR],
}


class Stopped(Exception):
    """A signal arrived: unwind through every finally, which restores the copy."""


def _stop(signum, _frame):
    raise Stopped(f"signal {signum}")


def stage(work: Path) -> Path:
    tools = work / "studio" / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    # The copy's root carries .tropo/ too: the folder tool mints a mount uid through its studio-identity manifest and the batch tool's validator
    # imports .tropo/scripts/lib.
    shutil.copytree(SRC.parents[1] / ".tropo", work / "studio" / ".tropo", ignore=shutil.ignore_patterns("__pycache__", "cache"))
    return tools


def run(tools: Path, telemetry: Path, *tests: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
    env.update({"TROPO_TELEMETRY_ROOT": str(telemetry), "TROPO_ORIGIN": "test"})
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", *tests], cwd=str(tools), env=env,
                              capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


def verdict(cp, named=(), stays=()) -> str:
    """unittest's own summary line and failure headers, never the whole output: an assertion message can quote text that contains 'errors='
    or 'FAIL' and a whole-text match would misread it."""
    if cp is None:
        return "TIMED OUT"
    ran = re.findall(r"^Ran (\d+) tests? in ", cp.stderr, re.M)
    if not ran or int(ran[-1]) == 0:
        return "NO TESTS RAN"
    summary = [ln for ln in cp.stderr.splitlines() if ln.startswith(("OK", "FAILED ("))]
    if not summary:
        return "INDETERMINATE"
    counts = dict((k, int(v)) for k, v in re.findall(r"(\w+)=(\d+)", summary[-1]))
    if counts.get("errors") or counts.get("skipped"):
        return "RED BY ERROR OR SKIP"
    if cp.returncode == 0 and summary[-1].startswith("OK"):
        return "GREEN"
    if cp.returncode != 0 and counts.get("failures"):
        failed = {f"{m.group(2)}.{m.group(1)}"
                  for m in re.finditer(r"^FAIL: (\w+) \(tests\.\w+\.(\w+)\)", cp.stderr, re.M)}
        if any(n not in failed for n in named):
            return "RED, BUT NOT THE NAMED TESTS"
        if any(n in failed for n in stays):
            return "A STAY-GREEN TEST WENT RED"
        return "RED BY ASSERTION"
    return "INDETERMINATE"


def main() -> int:
    check_only = "--check" in sys.argv[1:]
    counts = [(name, (SRC / file).read_text(encoding="utf-8").count(old)) for name, file, old, _new, _t in MUTATIONS]
    broken = [(n, c) for n, c in counts if c != 1]
    print(f"anchors: {len(MUTATIONS)} mutants, {len(MUTATIONS) - len(broken)} occur exactly once, "
          f"{len(broken)} do not{'' if not broken else ': ' + ', '.join(f'{n} x{c}' for n, c in broken)}")
    if check_only or broken:
        return 1 if broken else 0
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _stop)
    work = Path(tempfile.mkdtemp(prefix="mutate-f0150d693472-entries-"))
    telemetry = work / "telemetry"
    telemetry.mkdir()
    try:
        tools = stage(work)
        every_test = sorted({t for *_, named in MUTATIONS for t in named} | {t for ts in STAYS.values() for t in ts})
        baseline = run(tools, telemetry, *(T + t for t in every_test))
        print(f"baseline (unmutated copy, the {len(every_test)} named tests):", verdict(baseline))
        if verdict(baseline) != "GREEN":
            print("" if baseline is None else baseline.stderr[-2000:])
            return 2
        missed = 0
        for name, file, old, new, named in MUTATIONS:
            path = tools / file
            original = path.read_text(encoding="utf-8")
            try:
                path.write_text(original.replace(old, new), encoding="utf-8")
                stays = STAYS.get(name, [])
                cp = run(tools, telemetry, *(T + t for t in [*named, *stays]))
            finally:
                path.write_text(original, encoding="utf-8")
            outcome = verdict(cp, named, stays)
            if outcome != "RED BY ASSERTION":
                missed += 1
            print(f"{outcome:30} {name}")
            for t in named:
                print(f"{'':30}   -> {t.split('.')[-1]}")
            for t in STAYS.get(name, []):
                print(f"{'':30}   (stays green) {t.split('.')[-1]}")
            why = "" if cp is None else next((ln for ln in cp.stderr.splitlines() if ln.startswith("AssertionError")), "")
            if why:
                print(f"{'':30}   {why[:150]}")
        restored = all((tools / f).read_bytes() == (SRC / f).read_bytes() for f in {m[1] for m in MUTATIONS})
        print("copy restored byte-identical after the last mutant:", restored)
        print(f"mutants missed: {missed} of {len(MUTATIONS)}")
        return 1 if missed or not restored else 0
    except Stopped as stop:
        print(f"stopped by {stop}; the copy was restored and is being removed", file=sys.stderr)
        return 130
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
