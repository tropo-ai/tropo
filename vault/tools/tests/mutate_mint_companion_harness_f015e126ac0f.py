#!/usr/bin/env python3
"""f015e126ac0f phase 2: the mutation controls for the box harness's mint companion rule and the
one registry reader, shipped with the tests.

Each mutation puts back one way check 6 of `.tropo/scripts/test-harness-check.py`, or the
registry's one reader, could go wrong: the harness ignoring the companion index (the old
behaviour), a directory exemption, the sha check, the path check, the symlink checks, an
unreadable registry exempting every template (the dangerous one), a registry failure left
unsaid, template_leg parsing the registry itself again (a second parse), the mint modules
loaded with bytecode on, and two hands on the mint template home (Argus A209's ruling on phase
2's residual): the home test dropped, and the home compared without its separator. The harness
stages a throwaway Studio root (vault/tools without its
tests, this one test module, .tropo/scripts, vault/capsules, whose registry the one-reader tests
read, and an empty vault/files, its mint output home), so the real tree is never edited. For each
mutation it:

  1. asserts EVERY edit's anchor occurs exactly once in the staged file;
  2. asserts the unmutated suite (tests.test_mint_companion_harness_f015e126ac0f) is green;
  3. applies the edits and runs the suite again, which must go red BY ASSERTION in every test
     the mutation names (a failure, never an error);
  4. restores the staged file always: on success, on failure, on Ctrl-C and on SIGTERM.

    python3 -B vault/tools/tests/mutate_mint_companion_harness_f015e126ac0f.py --all
        every mutation; exit 0 only when each is caught.
    python3 -B vault/tools/tests/mutate_mint_companion_harness_f015e126ac0f.py --mutation NAME
        one; exit 0 caught, 1 missed, 2 refused (an anchor not matching once, a red baseline).
    python3 -B vault/tools/tests/mutate_mint_companion_harness_f015e126ac0f.py --list

The child environment is stripped of GIT_*, TROPO_* and PYTHONPATH.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]           # vault/tools
ROOT = TOOLS.parents[1]                                # the Studio
MODULE = "test_mint_companion_harness_f015e126ac0f"
CHECKER = ".tropo/scripts/test-harness-check.py"
LEG = "vault/tools/lib/template_leg.py"
LIB = "vault/tools/lib/mint_companion.py"
PASSES = "ABoundCompanionPasses."
JUDGED = "EverythingElseFailsCheck6AsBefore."
UNUSABLE = "ARegistryOrModuleItCannotUseRecognisesNothing."
SANITISED = "TheSanitisedBoxIsJudgedByItsOwnRegistry."
AGREE = "TheHarnessAndTheBuilderAgree."
READER = "TheOneReader."
QUIET = "TheCheckWritesNothingIntoTheBox."
HOME = "ARowBindsOnlyInTheMintTemplateHome."

#: The sweep's one line that applies the role rule.
_SWEEP_RULE = "        if companions and classifier.is_visible_mint_companion(root, path, companions):\n"
_REALPATH_CHECK = ('        if os.path.realpath(path_text) != os.path.join(os.path.realpath(root_text), '
                   '*key.split("/")):\n            return False\n')
#: companion_index's home test: the comment above it stays when a hand drops it.
_HOME_TEST = '        if not key.startswith(MINT_TEMPLATE_HOME + "/"):\n            continue\n'
#: The registry failures, each of which must still fail the template and say why.
_UNUSABLE_REGISTRY = (
    UNUSABLE + "test_a_missing_registry_recognises_nothing_and_says_so",
    UNUSABLE + "test_an_unreadable_registry_recognises_nothing_and_says_so",
    UNUSABLE + "test_a_registry_that_is_not_json_recognises_nothing_and_says_so",
    UNUSABLE + "test_a_box_without_the_registry_reader_recognises_nothing_and_says_so",
    UNUSABLE + "test_a_box_without_the_classifier_recognises_nothing_and_says_so",
)

# name -> ([(file under the staged root, anchor, replacement), ...], (Class.method that must FAIL, ...))
MUTATIONS: dict = {
    "harness-ignores-the-index": (   # the old behaviour: a bound template judged by what it mints
        [(CHECKER, _SWEEP_RULE, "        if False:\n")],
        (PASSES + "test_a_bound_sha_matching_private_default_template_passes_and_is_named",
         SANITISED + "test_a_template_the_sanitiser_rewrote_and_re_pinned_is_recognised",
         AGREE + "test_the_harness_recognises_what_step_10_0_recognises")),
    "harness-exempts-by-directory": (   # anything in the templates directory passes
        [(CHECKER, _SWEEP_RULE, '        if rel.startswith("vault/capsules/templates/"):\n')],
        (JUDGED + "test_a_private_person_record_at_a_template_like_path_fails",
         JUDGED + "test_an_unbound_template_in_the_templates_directory_fails")),
    "sha-check-dropped": (           # a bound path passes whatever its bytes are
        [(LIB, "        return digest == expected\n", "        return True\n")],
        (JUDGED + "test_a_bound_template_edited_so_its_sha_differs_fails",
         SANITISED + "test_a_template_tampered_after_the_pin_is_not_recognised")),
    "path-check-dropped": (          # the bound bytes pass at any path
        [(LIB, "        expected = index.get(key)\n        if expected is None:\n            return False\n",
          "        expected = None\n"),
         (LIB, "        return digest == expected\n", "        return digest in index.values()\n")],
        (JUDGED + "test_the_bound_bytes_at_another_path_fail",)),
    "symlink-check-dropped": (       # a link at the bound path passes the bytes it points at
        [(LIB, _REALPATH_CHECK, ""),
         (LIB, "os.O_RDONLY | _NO_FOLLOW | _NON_BLOCK", "os.O_RDONLY | _NON_BLOCK")],
        (JUDGED + "test_a_symlink_at_the_bound_path_to_a_private_record_with_its_bytes_fails",)),
    "unreadable-registry-exempts-every-template": (   # the dangerous one: no registry, no judging
        [(CHECKER, _SWEEP_RULE,
          "        if (classifier.is_visible_mint_companion(root, path, companions) if companions\n"
          '                else rel.endswith(".template.md")):\n')],
        _UNUSABLE_REGISTRY),
    "registry-failure-unsaid": (     # check 6 hides why it recognised no companion
        [(CHECKER, '        if sweep["no_companion"]:\n', "        if False:\n")],
        _UNUSABLE_REGISTRY),
    "template-leg-parses-the-registry-again": (   # a second parse beside the shared reader
        [(LEG, "        rows, raw = _registry_rows.read_registry(vault_root)\n"
               "    except _registry_rows.MintRegistryError as exc:\n",
          "        raw = (vault_root / MINT_REGISTRY_REL).read_bytes()\n"
          '        rows = json.loads(raw.decode("utf-8"))["types"]\n'
          "    except (OSError, ValueError, KeyError) as exc:\n")],
        (READER + "test_template_leg_calls_the_shared_reader",)),
    "mint-modules-write-bytecode": (   # the observer leaves the mint modules' bytecode in the box
        [(CHECKER, "    sys.dont_write_bytecode = True   # the mint modules too: check 6 leaves the box "
                   "as found\n", "    pass\n")],
        (QUIET + "test_loading_the_mint_modules_leaves_no_bytecode",)),
    "home-check-dropped": (          # a hand-edited box registry binds a private record anywhere
        [(LIB, _HOME_TEST, "")],
        (HOME + "test_a_row_binding_a_private_person_record_outside_the_home_fails_check6",
         HOME + "test_a_row_binding_a_file_in_a_directory_named_like_the_home_fails_check6",
         AGREE + "test_both_bind_only_in_the_home_through_one_companion_index")),
    "home-without-separator": (      # a directory named like the home binds
        [(LIB, 'key.startswith(MINT_TEMPLATE_HOME + "/")', "key.startswith(MINT_TEMPLATE_HOME)")],
        (HOME + "test_a_row_binding_a_file_in_a_directory_named_like_the_home_fails_check6",
         AGREE + "test_both_bind_only_in_the_home_through_one_companion_index")),
}

#: A failing test's report line, a subTest's `(name='value')` suffix included.
_REPORTED = re.compile(r"^(FAIL|ERROR): (\w+) \([\w.]+\.(\w+)\)(?: \(.*\))?$", re.M)


class _Terminated(BaseException):
    """SIGTERM, raised so every `finally` below restores before the process ends."""


def _on_sigterm(_signum, _frame):
    raise _Terminated()


def _stage(work: Path) -> Path:
    """The staged root's vault/tools. The builder and the harness resolve the Studio from their
    own location; the fixtures copy the note capsule and template from it; the one-reader tests
    read its registry, which template_leg proves current against every capsule there."""
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(TOOLS, tools, symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "tests"))
    (tools / "tests").mkdir()
    for name in ("__init__.py", f"{MODULE}.py"):
        shutil.copy2(TOOLS / "tests" / name, tools / "tests" / name)
    shutil.copytree(ROOT / ".tropo" / "scripts", studio / ".tropo" / "scripts", symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "vault" / "capsules", studio / "vault" / "capsules", symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    (studio / "vault" / "files").mkdir()
    return tools


def _suite(tools: Path) -> dict:
    """{ran, failed: {Class.method}, errored: {Class.method}, green, tail} for one run."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "TROPO_")) and k != "PYTHONPATH"}
    try:
        done = subprocess.run([sys.executable, "-B", "-m", "unittest", f"tests.{MODULE}"],
                              cwd=tools, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return {"ran": 0, "failed": set(), "errored": set(), "green": False,
                "tail": "(the run timed out)"}
    ran = re.findall(r"^Ran (\d+) test", done.stderr, re.M)
    failed = {f"{cls}.{method}" for kind, method, cls in _REPORTED.findall(done.stderr)
              if kind == "FAIL"}
    errored = {f"{cls}.{method}" for kind, method, cls in _REPORTED.findall(done.stderr)
               if kind == "ERROR"}
    count = int(ran[-1]) if ran else 0
    return {"ran": count, "failed": failed, "errored": errored,
            "green": done.returncode == 0 and count > 0 and not failed and not errored,
            "tail": "\n".join(done.stderr.splitlines()[-3:])}


def _apply(root: Path, name: str):
    """(originals {path: text}, None) with every edit applied, or ({}, why) with none applied."""
    originals: dict = {}
    for rel, old, new in MUTATIONS[name][0]:
        path = root / rel
        text = path.read_text(encoding="utf-8")   # a second edit to one file reads the first's result
        originals.setdefault(path, text)
        if text.count(old) != 1:
            _restore(originals)
            return {}, f"an anchor of {name!r} occurs {text.count(old)} times in {rel}, not once"
        path.write_text(text.replace(old, new), encoding="utf-8")
    return originals, None


def _restore(originals: dict) -> None:
    for path, text in originals.items():
        path.write_text(text, encoding="utf-8")
    for path, text in originals.items():
        if path.read_text(encoding="utf-8") != text:
            raise SystemExit(f"RESTORE FAILED: {path} differs from its staged text")


def _control(tools: Path, name: str) -> int:
    """0 caught, 1 missed, 2 refused. Restores the staged files on every way out."""
    root = tools.parents[1]
    edits, expected = MUTATIONS[name]
    for rel, old, _new in edits:
        found = (root / rel).read_text(encoding="utf-8").count(old)
        if found != 1:
            print(f"CONTROL DID NOT APPLY  an anchor of {name!r} occurs {found} times in {rel}, "
                  f"not once")
            return 2
    baseline = _suite(tools)
    if not baseline["green"]:
        print(f"CONTROL REFUSED  {name}: the unmutated suite is not green, so a red would prove "
              f"nothing\n{baseline['tail']}")
        return 2
    originals, broken = _apply(root, name)
    if broken:
        print(f"CONTROL DID NOT APPLY  {broken}")
        return 2
    try:
        mutated = _suite(tools)
    finally:
        _restore(originals)
    missing = [test for test in expected if test not in mutated["failed"]]
    errored = [test for test in expected if test in mutated["errored"]]
    extra = sorted((mutated["failed"] | mutated["errored"]) - set(expected))
    caught = not missing
    label = "RED (caught)" if caught else ("RED BY ERROR" if errored else "GREEN (MISSED)")
    print(f"{label:15} {name}  ->  {', '.join(test.split('.', 1)[1] for test in expected)}"
          + (f"  [also red: {', '.join(t.split('.', 1)[1] for t in extra)}]" if extra else "")
          + ("" if caught else f"  [not failed by assertion: {', '.join(missing)}]"))
    return 0 if caught else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--mutation")
    args = parser.parse_args()
    if args.list:
        for name, (_edits, expected) in MUTATIONS.items():
            print(f"{name:42} {', '.join(test.split('.', 1)[1] for test in expected)}")
        return 0
    if args.mutation and args.mutation not in MUTATIONS:
        print(f"CONTROL REFUSED: unknown mutation {args.mutation!r}; known: {', '.join(MUTATIONS)}")
        return 2
    if not (args.all or args.mutation):
        parser.error("give --all, --list, or --mutation NAME")
    signal.signal(signal.SIGTERM, _on_sigterm)
    names = list(MUTATIONS) if args.all else [args.mutation]
    verdicts = {}
    try:
        with tempfile.TemporaryDirectory(prefix="mutate-harness-f015e126ac0f-") as tmp:
            tools = _stage(Path(tmp))
            for name in names:
                verdicts[name] = _control(tools, name)
    except _Terminated:
        print("TERMINATED: every staged file was restored and the staged root removed")
        return 2
    missed = sum(1 for verdict in verdicts.values() if verdict != 0)
    print(f"mutations missed: {missed} of {len(names)}")
    if not args.all:
        return verdicts[names[0]]
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
