#!/usr/bin/env python3
"""f015dbf0551c — the source-level controls for the re-derived fire harness.

FireIntegrationTests simulates a removed call site inside the test (skip_checkpoint).
These mutate cmd_fire itself: each removes one mechanism the fire's journal proof rests
on. The harness copies the tools, capsules and tests into a throwaway Studio, applies ONE
named mutation there, runs its test and the pair that must stay green, and restores. The
real tree is never edited.

    python3 -B tests/mutate_release_adapters_v190_f015dbf0551c.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red
        BY ASSERTION and leave its pair green; exit 0 only then. A red by error, a timeout,
        zero tests, a skip, or an anchor that does not match exactly once is never caught.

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

SRC = Path(__file__).resolve().parents[1]           # vault/tools
T = "tests.test_release_adapters_v190.FireIntegrationTests."

# name -> (file under vault/tools, anchor, replacement, the test it must turn red, its pair)
MUTATIONS = {
    "fire-drops-a-call-site": (            # the record's control: one wire_checkpoint gone
        "tropo-publish-release.py",
        '    wire_checkpoint(journal, "release_entry_projection", context)\n',
        "    pass\n",
        T + "test_cmd_fire_journals_every_wired_act_site",
        T + "test_the_fire_wires_exactly_the_four_ruling_4_left_it"),
    "success-gate-removed": (              # a fire the saga cannot describe reads success
        "tropo-publish-release.py",
        "    if missing:\n        saga_state = _saga().current_state(journal)\n",
        "    if False:\n        saga_state = _saga().current_state(journal)\n",
        T + "test_removed_wire_call_site_refuses_success_exit",
        T + "test_cmd_fire_journals_every_wired_act_site"),
    "wired-list-shrinks": (                # the gate stops asking for the served read-back
        "tropo-publish-release.py",
        '    "site_prepare", "release_entry_projection", "site_ref", "site_endpoint",\n',
        '    "site_prepare", "release_entry_projection", "site_ref",\n',
        T + "test_the_fire_wires_exactly_the_four_ruling_4_left_it",
        T + "test_no_op_adapter_on_the_real_path_refuses_success_exit"),
    # The census's one other red: test_ac06's window anchor, re-pointed to the gate that
    # replaced the activation-key call. The re-pointed window must still reach the code.
    "builder-refusal-continues": (         # the stage-6 refusal warns and proceeds
        "tropo-build-release.py",
        "            _record_build_refusal('gate-refused', 'policy-gate', 'retryable')\n"
        "            # refusal: priced/false-success",
        "            _record_build_refusal('gate-refused', 'policy-gate', 'retryable')\n"
        "            continue  # refusal: priced/false-success",
        "tests.test_ac06_final_package_entry_weld.ThePackagePathConsultsTheFreezeGate"
        ".test_a_refusal_exits_nonzero_rather_than_warning",
        "tests.test_ac06_final_package_entry_weld.ThePackagePathConsultsTheFreezeGate"
        ".test_the_gate_has_no_omission_bypass"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    # lib/tool_telemetry reads vault/schema/tool-telemetry-registry.json at import.
    shutil.copytree(SRC.parent / "schema", tools.parent / "schema",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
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
    """0 passed, 1 failed by assertion, 2 anything else (error, timeout, zero tests, a skip)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [line for line in lines if line.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        return 2 if any("skipped=" in line for line in lines if line.startswith("OK")) else 0
    summary = [line for line in lines if line.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f015dbf0551c-") as tmp:
        tools = _stage(Path(tmp))
        # Every module a mutation below targets must be green unmutated, or a red
        # under mutation proves nothing about the mutation.
        base = max(_verdict(_run(tools, module)) for module in
                   ("tests.test_release_adapters_v190", "tests.test_ac06_final_package_entry_weld"))
        print("baseline (unmutated copy, both modules):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, (rel, old, new, test, pair) in MUTATIONS.items():
            path = tools / rel
            original = path.read_text(encoding="utf-8")
            if original.count(old) != 1:
                print(f"BROKEN MUTATION   {name}: anchor appears {original.count(old)} times in {rel}")
                missed += 1
                continue
            path.write_text(original.replace(old, new), encoding="utf-8")
            try:
                verdict = _verdict(_run(tools, test))
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                path.write_text(original, encoding="utf-8")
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
    args = parser.parse_args()
    if args.all:
        return every()
    parser.error("give --all")


if __name__ == "__main__":
    sys.exit(main())
