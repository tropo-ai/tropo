#!/usr/bin/env python3
"""C4 f01591b39b87: the mutation harness, shipped with the tests (the f015f5a2b4bf shape).

Each mutation is a regression a real hand could make, and each restores or breaks one mechanism
C4 exists for. The harness copies vault/tools, the capsules, .tropo/, the canonical playbook and
every other source both boot derivations fingerprint into a throwaway Studio root, applies ONE
named mutation there (its anchor must match exactly once), and runs ONE named test METHOD. The
real tree is never edited. The source list is read from the two `sources_fingerprint` blocks at
run time, never hand-listed; from .tropo-studio/ only those named files are copied. The Studio
root is derived from this file, because the child environment is stripped of TROPO_*.

Run from the Studio root:

    python3 -B vault/tools/tests/mutate_c4_f01591b39b87.py --mutation NAME --test tests.MODULE.CLASS.METHOD
        runs the UNMUTATED method first and exits 2 unless it is green; then:
        exit 0: the method passed under the mutation (MISSED)
        exit 1: it failed BY ASSERTION (caught)
        exit 2: anything else: an error, a timeout, zero tests, an anchor not matching once

    python3 -B vault/tools/tests/mutate_c4_f01591b39b87.py --all
        for every mutation: its method and its pair green unmutated, then its method red BY
        ASSERTION and its pair still green; exit 0 only then.

The single form speaks tropo-verify's control protocol, as every C4 AC's `verify.control`
runs it: `CONTROL APPLIED:` once the edit is in, `CONTROL DID NOT APPLY:` when the anchor
misses, `CONTROL REFUSED:` when the mutation is unknown or the unmutated method is not green,
and the child runner's own `Ran N` and verdict lines, so a receipt counts what ran instead of
reading `ran None` (orpheus-o41's note on C4's verification, 2026-09-28).

AC3's whole-vault equivalence is never run here: the copied root carries no vault/files.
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
T = "tests.test_c4_boot_cost_f01591b39b87."

# name -> (file relative to the Studio root, anchor, replacement, the method it must turn red, its pair)
MUTATIONS = {
    "restore-recovery": (                  # the orient subprocess back in ensure_boot_delivery
        "vault/tools/lib/orient_boot_current.py",
        "    if not path.is_file():\n"
        "        return result('absent', reason=f'no delivery record at {shown}')\n",
        "    if not path.is_file():\n"
        "        import subprocess\n"
        "        command = [sys.executable, '-B', str(Path(__file__).resolve().parents[1]/'tropo-orient.py'),\n"
        "                   '--root', str(root), '--boot', '--as', agent, '--generation', generation, '--packet']\n"
        "        done = subprocess.run(command, capture_output=True, text=True, timeout=30)\n"
        "        return result('absent', reason=f'no delivery record at {shown}', recovered=done.returncode == 0)\n",
        T + "ReportNeverRebuilds.test_no_packet_or_orient_subprocess",
        T + "ReportNeverRebuilds.test_held_lock_is_unavailable_with_its_holder"),
    "drop-boot-activity": (                # the 09-23 ruling as first written: the boot assembles no activity
        "vault/tools/lib/orient_context.py",
        '            scope_uids = tuple(sorted(activity_scope["work"]))\n',
        '            return {"status": "omitted", "events": [], "count": 0, "cursor_mutated": False,\n'
        '                    "reason": "the boot path drops activity"}\n',
        T + "InboxWindow.test_window_keeps_addressed_request",
        T + "InboxWindow.test_the_non_boot_packet_still_assembles_all_four"),
    "refs-narrowed-to-selection": (        # a row names only the boot's work: (e) loses its record
        "vault/tools/lib/orient_context.py",
        '            named = tuple(sorted(set(scope_uids) | set(activity_scope["work"])))\n',
        "            named = None\n",
        T + "InboxWindow.test_window_keeps_addressed_request",
        T + "InboxWindow.test_the_non_boot_packet_still_assembles_all_four"),
    "filter-removed": (                    # the boot assembles every event in scope again
        "vault/tools/lib/orient_boot_current.py",
        "        ranking_time=ranking_time, activity_scope=activity_scope)\n",
        "        ranking_time=ranking_time)\n",
        T + "InboxWindow.test_boot_assembles_only_eligible",
        T + "InboxWindow.test_window_keeps_addressed_request"),
    "registration-removed": (              # the unique-key constructor not registered on the loader
        "vault/tools/lib/pruning_contract.py",
        "_UniqueKeyLoader.add_constructor(\n"
        "    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,\n"
        "    _construct_unique_mapping,\n"
        ")\n",
        "",
        T + "StrictParser.test_duplicate_key_raises",
        T + "StrictParser.test_loader_base_is_fast_yaml_loader"),
    "local-tag-accepted": (                # a convenience constructor lets the strict loader accept '!foo x'
        "vault/tools/lib/pruning_contract.py",
        "_UniqueKeyLoader.add_constructor(\n"
        "    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,\n"
        "    _construct_unique_mapping,\n"
        ")\n",
        "_UniqueKeyLoader.add_constructor(\n"
        "    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,\n"
        "    _construct_unique_mapping,\n"
        ")\n"
        "_UniqueKeyLoader.add_multi_constructor('!', lambda loader, suffix, node: loader.construct_scalar(node))\n",
        T + "AdversarialPlants.test_every_plant_ends_where_it_is_pinned",
        T + "StrictParser.test_duplicate_key_raises"),
    "withheld-hand-list": (                # argus-a202's RA4 undone: the withheld fields a hand list again
        "vault/tools/lib/orient_boot_current.py",
        "    return {**position, 'rows': rows, 'row_fields_withheld': withheld}\n",
        "    return {**position, 'rows': rows, 'row_fields_withheld': ['item_basis', 'basis_now']}\n",
        T + "WithheldRowFieldsAreDerived.test_a_field_the_reader_adds_is_named_withheld",
        T + "WithheldRowFieldsAreDerived.test_todays_rows_withhold_the_two_basis_tokens"),
    "pointer-edited-unstamped": (          # one BODY byte of the kernel pointer changed, no re-stamp
        ".tropo/playbooks/agent-activation.playbook.md",
        "**Open the read window before the fast-path:**",
        "**Open the read window before the fast path:**",
        T + "KernelPointer.test_derivations_fresh_on_root",
        T + "KernelPointer.test_pointer_names_the_begin_invocation"),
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
    skip = shutil.ignore_patterns("__pycache__", "node_modules")
    shutil.copytree(TOOLS, tools, ignore=skip)
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(TOOLS.parent / "capsules", studio / "vault" / "capsules", ignore=skip)
    shutil.copytree(ROOT / ".tropo", studio / ".tropo", ignore=skip, dirs_exist_ok=True)
    # The canonical playbook, and every other fingerprinted source at its own path; from
    # .tropo-studio/ only the named files, never the folder (about 23 MB).
    for rel in ["vault/playbooks/99341618.md"] + _derivation_sources():
        target = studio / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=900)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done: subprocess.CompletedProcess | None) -> int:
    """0 passed, 1 failed BY ASSERTION, 2 anything else (an error, a timeout, zero tests)."""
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


def _explain(done: subprocess.CompletedProcess | None) -> None:
    if done is not None:
        print(done.stderr[-2000:])


def _runner_lines(done: subprocess.CompletedProcess | None) -> list:
    """The child runner's own count and verdict lines, for tropo-verify to read."""
    if done is None:
        return ["(the run timed out)"]
    return [line for line in done.stderr.splitlines()
            if line.startswith(("Ran ", "OK", "FAILED (", "AssertionError"))]


def one(name: str, test: str) -> int:
    if name not in MUTATIONS:
        print(f"CONTROL REFUSED: unknown mutation {name!r}; known: {', '.join(MUTATIONS)}")
        return 2
    if test.count(".") < 3:
        print(f"CONTROL REFUSED: name one test METHOD (tests.MODULE.CLASS.METHOD), not {test!r}")
        return 2
    rel, old, new, _own, _pair = MUTATIONS[name]
    with tempfile.TemporaryDirectory(prefix="mutate-c4-") as tmp:
        tools = _stage(Path(tmp))
        studio = tools.parents[1]
        baseline = _run(tools, test)
        if _verdict(baseline) != 0:
            print(f"CONTROL REFUSED: the unmutated {test} is not green, so a red under the "
                  f"mutation would prove nothing")
            print("\n".join(_runner_lines(baseline)))
            _explain(baseline)
            return 2
        if _apply(studio, rel, old, new) is None:
            print(f"CONTROL DID NOT APPLY: the anchor of {name!r} does not appear exactly once "
                  f"in {rel}")
            return 2
        print(f"CONTROL APPLIED: {name} (1 edit in {rel})")
        done = _run(tools, test)
        verdict = _verdict(done)
    print("\n".join(_runner_lines(done)))
    label = {0: "GREEN (MISSED)", 1: "RED (caught)", 2: "RED BY ERROR"}[verdict]
    print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    if verdict == 2:
        _explain(done)
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-c4-") as tmp:
        tools = _stage(Path(tmp))
        studio = tools.parents[1]
        for name, (rel, old, new, test, pair) in MUTATIONS.items():
            baselines = {method: _verdict(_run(tools, method)) for method in (test, pair)}
            if any(verdict != 0 for verdict in baselines.values()):
                print(f"UNMUTATED NOT GREEN  {name}: {baselines}; a red would prove nothing")
                missed += 1
                continue
            original = _apply(studio, rel, old, new)
            if original is None:
                print(f"BROKEN MUTATION   {name}: anchor does not appear exactly once in {rel}")
                missed += 1
                continue
            try:
                done = _run(tools, test)
                verdict = _verdict(done)
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                (studio / rel).write_text(original, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}  (pair {pair.rsplit('.', 1)[-1]})")
            if verdict == 2:
                _explain(done)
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
    parser.error("give --all, or --mutation NAME --test tests.MODULE.CLASS.METHOD")


if __name__ == "__main__":
    sys.exit(main())
