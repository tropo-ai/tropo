#!/usr/bin/env python3
"""f0151743324e — the mutation harness, shipped with the tests.

Each mutation puts back one way identity was read out of a byte window, or one way a reader
that stopped early answered "absent". The harness stages a throwaway Studio root (vault/tools
with the whole tests tree, the capsules, .tropo/scripts and a STUDIO.md), applies ONE named
mutation there, and runs ONE named test METHOD. The real tree is never edited. The child
environment is stripped of GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_frontmatter_fence_f0151743324e.py --mutation NAME --test tests.MODULE.CLASS.METHOD
        runs the UNMUTATED method first and exits 2 unless it is green; then:
        exit 0: the method passed under the mutation (MISSED)
        exit 1: it failed BY ASSERTION (caught)
        exit 2: anything else: an error, a timeout, zero tests, an anchor not matching once
    python3 -B vault/tools/tests/mutate_frontmatter_fence_f0151743324e.py --all
        for every mutation: its method and its pair green unmutated, then its method red BY
        ASSERTION and its pair still green; exit 0 only then.
    python3 -B vault/tools/tests/mutate_frontmatter_fence_f0151743324e.py --list

The 64 KB window in both adapters is also planted by test_governed_path's own check
(`python3 -B vault/tools/tests/test_governed_path.py --mutation-check`); here it is planted
against the LOCK, the production entry point C3 was refused at.

A mutation is one or more edits; EVERY edit's anchor must match exactly once. It speaks
tropo-verify's control protocol: `CONTROL APPLIED:` once its edits are in, `CONTROL DID NOT
APPLY:` when an anchor misses, `CONTROL REFUSED:` when the unmutated method is not green, and it
prints the child runner's own `Ran N` and verdict lines so the count is the runner's.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]           # vault/tools
ROOT = TOOLS.parents[1]                                # the Studio
T = "tests.test_frontmatter_fence_f0151743324e."
ROUTED = T + "TheRoutedReadersUseTheOneReader."
LOCK = T + "TheLockPairsALongTestSpec."

#: What each routed reader did before: `^uid:` anywhere in its first 64 KB, body included.
_OWN_REGEX = ("{indent}head = {var}.read_text(encoding=\"utf-8\", errors=\"replace\")[:65536]\n"
              "{indent}if re.search(rf\"^uid:\\s*['\\\"]?{{re.escape(uid)}}['\\\"]?\\s*$\", head, "
              "flags=re.MULTILINE):\n"
              "{indent}    return {var}\n")

# name -> ([(file under vault/tools, anchor, replacement), ...], the method it must turn red, its pair)
MUTATIONS: dict = {
    "window-restored": (            # C3's refusal: the fence past 64 KB is never seen
        [("lib/governed_path.py", "            raw = handle.read(FRONTMATTER_CEILING + 1)\n",
          "            raw = handle.read(65536)\n")],
        LOCK + "test_a_70_kb_test_spec_pairs_and_is_stamped",
        ROUTED + "test_a_uid_line_in_the_body_confirms_nothing"),
    "too-long-reads-as-absent": (   # a reader that stopped early answers None
        [("lib/governed_path.py", "    if len(raw) > FRONTMATTER_CEILING:\n", "    if False:\n")],
        ROUTED + "test_a_block_open_at_the_ceiling_is_named_not_found",
        ROUTED + "test_a_record_past_64_kb_resolves"),
    "release-qualification-own-regex": (
        [("lib/release_qualification.py",
          "        if governed_path._frontmatter_uid(candidate) == uid:\n            return candidate\n",
          _OWN_REGEX.format(indent="        ", var="candidate"))],
        ROUTED + "test_a_uid_line_in_the_body_confirms_nothing",
        ROUTED + "test_a_record_past_64_kb_resolves"),
    "lock-release-plan-own-regex": (
        [("tropo-lock-release-plan.py",
          "        if governed_path._frontmatter_uid(cand) == uid:\n            return cand\n",
          _OWN_REGEX.format(indent="        ", var="cand"))],
        ROUTED + "test_a_uid_line_in_the_body_confirms_nothing",
        ROUTED + "test_a_record_past_64_kb_resolves"),
    "lock-swallows-too-long": (     # the lock's catch-all turns the name back into "does not resolve"
        [("tropo-lock-dev-spec.py", "                        except _gp.FrontmatterTooLong as exc:\n",
          "                        except ZeroDivisionError as exc:\n")],
        LOCK + "test_a_pair_open_at_the_ceiling_is_refused_by_name",
        LOCK + "test_a_70_kb_test_spec_pairs_and_is_stamped"),
    "plan-window-restored": (       # the census's live find: a 4 KB pre-filter skips a plan
        [("lib/roadmap.py",
          "            head = frontmatter_text(candidate)\n"
          "            if head is None or \"dev_spec_uids\" not in head:\n",
          "            head = candidate.read_text(encoding=\"utf-8\", errors=\"replace\")[:4096]\n"
          "            if \"dev_spec_uids\" not in head:\n")],
        T + "TheReleasePlanIsReadToItsFence.test_a_plan_whose_key_sits_past_4_kb_protects_its_specs",
        ROUTED + "test_a_record_past_64_kb_resolves"),
    "rebuild-reads-unread-as-new": (  # the bare path comes back for a record never identified
        # The anchor carries the NEXT line: f015c532bd56 added an 8-space `except FrontmatterTooLong:` whose
        # text contains the 4-space one, so the bare line matched twice and the mutation took nowhere (A205's
        # gate at verify merge 12b42ba6d: 1 of 8 missed).
        [("tropo-rebuild-index.py", "    except FrontmatterTooLong:\n        # f0151743324e:",
          "    except ZeroDivisionError:\n        # f0151743324e:")],
        T + "TheCallersNeverReadTheNameAsAbsent.test_the_rebuild_never_treats_an_unread_record_as_new",
        T + "TheCallersNeverReadTheNameAsAbsent.test_the_runtime_never_writes_a_second_file"),
    "runtime-writes-a-second-file": (  # the write falls back to the bare name
        [("9e7003b1.py", "        if _gp is not None and isinstance(exc, _gp.FrontmatterTooLong):\n",
          "        if False:\n")],
        T + "TheCallersNeverReadTheNameAsAbsent.test_the_runtime_never_writes_a_second_file",
        T + "TheCallersNeverReadTheNameAsAbsent.test_the_rebuild_never_treats_an_unread_record_as_new"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(TOOLS.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    # `lib` has no __init__.py and also spans .tropo/scripts/lib.
    shutil.copytree(ROOT / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=900)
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


def _runner_lines(done: subprocess.CompletedProcess | None) -> list:
    """The child runner's own count and verdict lines, for tropo-verify to read."""
    if done is None:
        return ["(the run timed out)"]
    return [line for line in done.stderr.splitlines()
            if line.startswith(("Ran ", "OK", "FAILED (", "AssertionError"))]


def _apply(tools: Path, name: str) -> tuple:
    """(originals {path: text}, error or None). Every edit's anchor must match exactly once."""
    originals: dict = {}
    for rel, old, new in MUTATIONS[name][0]:
        path = tools / rel
        text = path.read_text(encoding="utf-8")   # a second edit to one file reads the first's result
        originals.setdefault(path, text)          # the restore keeps the file as it was staged
        if text.count(old) != 1:
            _restore(originals)
            return {}, f"an anchor of {name!r} appears {text.count(old)} times in {rel}, not once"
        path.write_text(text.replace(old, new), encoding="utf-8")
    return originals, None


def _restore(originals: dict) -> None:
    for path, text in originals.items():
        path.write_text(text, encoding="utf-8")


def one(name: str, test: str) -> int:
    if name not in MUTATIONS:
        print(f"CONTROL REFUSED: unknown mutation {name!r}; known: {', '.join(MUTATIONS)}")
        return 2
    if test.count(".") < 3:
        print(f"CONTROL REFUSED: name one test METHOD (tests.MODULE.CLASS.METHOD), not {test!r}")
        return 2
    with tempfile.TemporaryDirectory(prefix="mutate-f0151743324e-") as tmp:
        tools = _stage(Path(tmp))
        baseline = _run(tools, test)
        if _verdict(baseline) != 0:
            print(f"CONTROL REFUSED: the unmutated {test} is not green, so a red under the "
                  f"mutation would prove nothing")
            print("\n".join(_runner_lines(baseline)))
            return 2
        _originals, broken = _apply(tools, name)
        if broken:
            print(f"CONTROL DID NOT APPLY: {broken}")
            return 2
        edits = MUTATIONS[name][0]
        print(f"CONTROL APPLIED: {name} ({len(edits)} edit(s) in "
              f"{', '.join(sorted({rel for rel, _o, _n in edits}))})")
        done = _run(tools, test)
        verdict = _verdict(done)
    print("\n".join(_runner_lines(done)))
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed (MISSED)", "FAILED by assertion (caught)",
                                                     "ERROR")[verdict])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f0151743324e-") as tmp:
        tools = _stage(Path(tmp))
        for name, (edits, test, pair) in MUTATIONS.items():
            baselines = {method: _verdict(_run(tools, method)) for method in (test, pair) if method}
            if any(verdict != 0 for verdict in baselines.values()):
                print(f"UNMUTATED NOT GREEN  {name}: {baselines}; a red would prove nothing")
                missed += 1
                continue
            originals, broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}")
                missed += 1
                continue
            try:
                done = _run(tools, test)
                verdict = _verdict(done)
                pair_verdict = _verdict(_run(tools, pair)) if pair else 0
            finally:
                _restore(originals)
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}"
                  + (f"  (pair {pair.rsplit('.', 1)[-1]})" if pair else ""))
            if verdict == 2 and done is not None:
                print(done.stderr[-1500:])
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--mutation")
    parser.add_argument("--test")
    args = parser.parse_args()
    if args.list:
        for name, (edits, test, pair) in MUTATIONS.items():
            print(f"{name:34} {test.rsplit('.', 2)[-2]}.{test.rsplit('.', 1)[-1]}")
        return 0
    if args.all:
        return every()
    if args.mutation and args.test:
        return one(args.mutation, args.test)
    parser.error("give --all, --list, or --mutation NAME --test tests.MODULE.CLASS.METHOD")


if __name__ == "__main__":
    sys.exit(main())
