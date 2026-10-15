#!/usr/bin/env python3
"""C7 f0151ea6799c: the mutation harness, shipped with the tests (the slice-harness shape).

Each mutation is a regression a real hand could make, and each removes one mechanism C7
exists for. The harness copies vault/tools, the capsules and every surface the tests read
into a throwaway Studio, applies ONE named mutation there, and runs the named test. The real
tree is never edited. For `fastpath-edited-unstamped` the copy carries every source of BOTH
boot derivations at its path, so the derivation gate reaches the self-fingerprint check
instead of failing on a missing source.

    python3 -B tests/mutate_c7_fold_readers_f0151ea6799c.py --mutation NAME --test TEST
        exit 0: the test passed under the mutation (MISSED)
        exit 1: it failed BY ASSERTION (caught)
        exit 2: anything else: an error, a timeout, zero tests, an anchor that does not
                match exactly once, or the test not green on the UNMUTATED copy first
                (a red that was already red proves nothing)

    python3 -B tests/mutate_c7_fold_readers_f0151ea6799c.py --all
        the unmutated baseline (both suites) must be green, then every mutation must turn
        its own test red BY ASSERTION and leave its pair green; exit 0 only then.

Run from vault/tools.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]           # vault/tools
ROOT = TOOLS.parents[1]                                # the Studio
T = "tests.test_c7_fold_readers_f0151ea6799c."
F = "tests.test_memory_freshness_f015."
SUITES = ("tests.test_c7_fold_readers_f0151ea6799c", "tests.test_memory_freshness_f015")

# name -> (file relative to the Studio root, anchor, replacement, the test it must turn red, its pair)
MUTATIONS = {
    "fastpath-edited-unstamped": (         # one word of the fast-path body changed, no re-stamp
        # Re-anchored by f01592f200c8's cutover: the old step 4 sentence is gone; the cut fast path's one memory
        # line carries the word, and it is one the pair test (FastPath.test_fold_after_close_stated) does not assert.
        ".tropo/boot-fast-path.md",
        "No step may shrink an existing memory file.",
        "No step may shrink any existing memory file.",
        T + "FastPath.test_derivations_fresh",
        T + "FastPath.test_fold_after_close_stated"),
    # The re-pointed FastPath tests (f01592f200c8's cutover): one mutation for each of the two that read the cut fast
    # path's memory line and the canonical playbook's curation paragraph, and one for the backstop half.
    "fastpath-fold-sentence-dropped": (    # the memory line stops saying each agent folds its own surface after close
        ".tropo/boot-fast-path.md",
        "each agent folds its own surface after its close",
        "each agent's surface is curated by the weekly sweep",
        T + "FastPath.test_fold_after_close_stated",
        T + "FastPath.test_old_mechanism_sentence_absent"),
    "canon-old-mechanism-back": (          # the canon's curation paragraph gains the old mechanism sentence
        "vault/playbooks/99341618.md",
        "Read the surface as it stands and proceed.",
        "Read the surface as it stands and proceed. Curation is the weekly fleet-ops sweep.",
        T + "FastPath.test_old_mechanism_sentence_absent",
        T + "FastPath.test_fold_after_close_stated"),
    "canon-backstop-dropped": (            # the canon stops calling the sweep the backstop
        "vault/playbooks/99341618.md",
        "is the backstop for a surface its agent did not fold",
        "is for a surface its agent did not fold",
        T + "FastPath.test_fold_after_close_stated",
        T + "FastPath.test_old_mechanism_sentence_absent"),
    "loop-old-exit-criterion": (           # the old exit criterion back in the live list
        "vault/files/4a895e0f.md",
        "    - The sweep folds only surfaces their own agents did not fold after close; it never "
        "re-folds a surface its agent folded since the last sweep\n",
        "    - No agent's memory-fold decision was made during that agent's own retirement\n",
        T + "LoopEntry.test_old_exit_criterion_not_live",
        T + "LoopEntry.test_v1_0_0_note_unchanged"),
    "curator-normal-mode": (               # "the normal mode" back beside trigger: weekly-sweep
        "agents/sa/sa.memory-curator/sa.memory-curator.md",
        "- **`trigger: weekly-sweep`** — **the backstop** (v2.1).",
        "- **`trigger: weekly-sweep`** — **the normal mode.**",
        T + "CuratorClass.test_weekly_sweep_is_backstop",
        T + "CuratorClass.test_concision_rules_carried"),
    "talos-stale-framing": (               # Talos's old Group 2 item 2 restored
        "vault/agents/3031ffa3.md",
        "Curation happens at close: you fold your own surface as the step after your retirement "
        "broadcast (`f015c1cfcda2`, Mike 2026-09-26), and the weekly sweep is the backstop for a "
        "surface its agent did not fold. A boot only ever reads the sweep's schedule line in the "
        "status report.",
        "Curation is the weekly fleet-ops sweep on Mike's word; a boot only ever reads the "
        "schedule line in the status report.",
        T + "SkillAndSweep.test_no_stale_framing_in_entries",
        T + "SkillAndSweep.test_skill_step_5b_births_one_line_pins"),
    "freshness-reads-generation": (        # the reader takes generation, not last_curated_generation
        "vault/tools/tropo-check-memory-freshness.py",
        '        return fm["last_curated_generation"], "last_curated_generation"\n',
        '        return fm.get("generation"), "last_curated_generation"\n',
        F + "FoldGenerationTruth.test_stale_count_from_fold_generation",
        F + "FoldGenerationTruth.test_fallback_is_labelled_approximate"),
    "numbered-only-counter": (             # the numbered-only pin regex restored
        "vault/tools/tropo-validate.py",
        "    tom_entry_re = _re.compile(r'^(?:\\d+\\.|[-*])[ \\t]', _re.MULTILINE)\n",
        "    tom_entry_re = _re.compile(r'^\\d+\\.[ \\t]', _re.MULTILINE)\n",
        T + "PinCounter.test_bullet_pins_count",
        T + "PinCounter.test_over_32_kb_still_errors"),
    "bound-literal": (                     # 32 * 1024 written back into check_agent_memory_bound
        "vault/tools/tropo-validate.py",
        "    ERROR_SIZE = memory_surfaces.SURFACE_HARD_BYTES\n",
        "    ERROR_SIZE = 32 * 1024\n",
        T + "BoundsOneHome.test_no_literal_bounds",
        T + "BoundsOneHome.test_capsule_states_the_hard_max"),
    # AC6 as amended (A201 ruling 1685, Mike's yes 2026-09-28): the two controls the test-spec
    # f015477b1cf9 declares (argus-a202, 82a8efb90), then one more of the builder's own.
    "spec-version-filter-restored": (      # the old filter, as it was: anything but 3.0 leaves silently
        "vault/tools/tropo-validate.py",
        "        if spec_version and spec_version != '3.0':\n"
        "            # [INFO], the vocabulary every reader of this output already knows: reported,\n"
        "            # never a defect (studio_debt_classes.FINDING_RE).\n"
        "            findings.append(f'[INFO] {rel} — skipped: spec_version {spec_version} is not 3.0; '\n"
        "                            f'not checked (a skip is never silent — C7 AC6)')\n"
        "            continue\n",
        "        if spec_version != '3.0':\n"
        "            continue\n",
        T + "PinCounter.test_unversioned_surface_is_checked",
        # The pair is a 3.0 surface: the restored filter must leave it counted as before
        # (sa.skeptic 217, note 7: this mutation now matches the test-spec's "skipped silently").
        T + "PinCounter.test_bullet_pins_count"),
    "explicit-version-counted": (          # the explicit-version skip removed: a 2.0 surface is counted
        "vault/tools/tropo-validate.py",
        "        if spec_version and spec_version != '3.0':\n"
        "            # [INFO], the vocabulary every reader of this output already knows: reported,\n"
        "            # never a defect (studio_debt_classes.FINDING_RE).\n"
        "            findings.append(f'[INFO] {rel} — skipped: spec_version {spec_version} is not 3.0; '\n"
        "                            f'not checked (a skip is never silent — C7 AC6)')\n"
        "            continue\n",
        "",
        T + "PinCounter.test_explicit_older_version_skipped_with_line",
        T + "PinCounter.test_unversioned_surface_is_checked"),
    "skip-is-silent": (                    # not declared on the test-spec: the skip prints nothing
        "vault/tools/tropo-validate.py",
        "            findings.append(f'[INFO] {rel} — skipped: spec_version {spec_version} is not 3.0; '\n"
        "                            f'not checked (a skip is never silent — C7 AC6)')\n",
        "            pass\n",
        T + "PinCounter.test_explicit_older_version_skipped_with_line",
        T + "PinCounter.test_unversioned_surface_is_checked"),
}


def _derivation_sources() -> list[str]:
    """Every path both boot derivations fingerprint, read from their own frontmatter."""
    paths = []
    for rel in (".tropo/boot-fast-path.md", ".tropo/boot-digest.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        fm = yaml.safe_load(text[4:text.index("\n---", 4)])
        paths.append(rel)
        paths += [src["path"] for src in fm.get("sources_fingerprint") or []]
    return paths


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(TOOLS.parent / "capsules", studio / "vault" / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(TOOLS.parent / "agents", studio / "vault" / "agents")
    shutil.copytree(ROOT / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    for rel in _derivation_sources() + [
            "vault/files/4a895e0f.md",
            "agents/sa/sa.memory-curator/sa.memory-curator.md",
            "vault/skills/tropo-memory-write.md"]:
        target = studio / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done: subprocess.CompletedProcess | None) -> int:
    """0 passed, 1 failed by assertion, 2 anything else (error, timeout, zero tests)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [line for line in lines if line.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        return 0
    summary = [line for line in lines if line.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def _apply(studio: Path, rel: str, old: str, new: str) -> str | None:
    """Apply one mutation; return the original text, or None when the anchor is not unique."""
    path = studio / rel
    original = path.read_text(encoding="utf-8")
    if original.count(old) != 1:
        return None
    path.write_text(original.replace(old, new), encoding="utf-8")
    return original


def one(name: str, test: str) -> int:
    if name not in MUTATIONS:
        print(f"unknown mutation {name!r}; known: {', '.join(MUTATIONS)}")
        return 2
    rel, old, new, _own, _pair = MUTATIONS[name]
    with tempfile.TemporaryDirectory(prefix="mutate-c7-") as tmp:
        tools = _stage(Path(tmp))
        studio = tools.parents[1]
        base = _verdict(_run(tools, test))
        if base != 0:
            print(f"UNMUTATED NOT GREEN  {test}: a red under the mutation would prove nothing")
            return 2
        if _apply(studio, rel, old, new) is None:
            print(f"BROKEN MUTATION   {name}: anchor does not appear exactly once in {rel}")
            return 2
        done = _run(tools, test)
        verdict = _verdict(done)
    label = {0: "GREEN (MISSED)", 1: "RED (caught)", 2: "RED BY ERROR"}[verdict]
    print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    if verdict == 2 and done is not None:
        print(done.stderr[-2000:])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-c7-") as tmp:
        tools = _stage(Path(tmp))
        studio = tools.parents[1]
        for suite in SUITES:
            done = _run(tools, suite)
            base = _verdict(done)
            print(f"baseline (unmutated copy) {suite.rsplit('.', 1)[-1]}:",
                  "GREEN" if base == 0 else "NOT GREEN")
            if base != 0:
                # Name what is red, so a halted --all says why (sa.skeptic 212, note 7).
                failing = [ln for ln in (done.stderr if done else "").splitlines()
                           if ln.startswith(("FAIL: ", "ERROR: "))]
                for line in failing or ["(no FAIL/ERROR line: a timeout or a load error)"]:
                    print(f"  {line}")
                print("no mutation was run: a red under a mutation proves nothing "
                      "while the unmutated copy is already red")
                return 2
        for name, (rel, old, new, test, pair) in MUTATIONS.items():
            original = _apply(studio, rel, old, new)
            if original is None:
                print(f"BROKEN MUTATION   {name}: anchor does not appear exactly once in {rel}")
                missed += 1
                continue
            try:
                verdict = _verdict(_run(tools, test))
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                (studio / rel).write_text(original, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--mutation")
    parser.add_argument("--test")
    args = parser.parse_args()
    if args.all:
        return every()
    if args.mutation and args.test:
        return one(args.mutation, args.test)
    parser.error("give --all, or --mutation NAME --test TEST")


if __name__ == "__main__":
    sys.exit(main())
