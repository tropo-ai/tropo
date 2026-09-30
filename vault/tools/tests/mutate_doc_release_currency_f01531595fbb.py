#!/usr/bin/env python3
"""v1.102 documentation release currency f01531595fbb — the mutation harness, shipped with the tests.

Each mutation is a regression a real hand could make, and each removes one mechanism the spec
exists for. The harness copies the tools, the capsules the tests read, and the test tree into a
throwaway directory, applies ONE named mutation, runs ONE named test there, and exits with that
test's verdict. The real tree is never edited. Same shape as the slice harness
(tests/mutate_v1102_slice_f015ead18727.py).

    python3 -B tests/mutate_doc_release_currency_f01531595fbb.py --mutation NAME --test DOTTED.TEST
        exit 0 when the test passed, 1 when it failed BY ASSERTION, 2 when it errored, timed
        out, ran no test, or the mutation's anchor did not match exactly once (a red by crash
        proves nothing, so it is never reported as a caught mutation).
    python3 -B tests/mutate_doc_release_currency_f01531595fbb.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red by
        assertion and leave its pair green; exit 0 only then.
    python3 -B tests/mutate_doc_release_currency_f01531595fbb.py --list

Run from vault/tools (the spec's control commands do). AC8 and AC9 are uncontrolled by design
(they read the real docs and git history), so the baseline runs the classes a mutation can reach.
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
T = "tests.test_doc_release_currency_f01531595fbb."
BASELINE = [T + c for c in ("CapsuleDeclares", "ValidatorSource", "WindowArithmetic", "ExitInvariance",
                            "MainRunsTheSection", "ValidatorCustomer", "MapLabels", "FingerprintCovers",
                            "ReadersAgree", "MalformedRecord")]

# name -> (file relative to vault/tools, anchor, replacement, the test it must turn red, its pair or None)
MUTATIONS = {
    "capsule-window-removed": (
        "../capsules/tropo-kb-article.capsule.md",
        "verification_window_releases: 3\n",
        "",
        T + "CapsuleDeclares.test_window_declared_once",
        T + "WindowArithmetic.test_boundary_pair"),
    "unverified-not-warned": (
        "tropo-validate.py",
        "        if state != 'within':\n            per_doc.append(f'{rel} — {detail}')\n",
        "        if state not in ('within', 'unverified'):\n            per_doc.append(f'{rel} — {detail}')\n",
        T + "ValidatorSource.test_unverified_document_warns",
        T + "ValidatorSource.test_each_not_current_state_warns_with_its_reason"),
    "window-inclusive": (
        "tropo-validate.py",
        "    if behind > window:\n",
        "    if behind >= window:\n",
        T + "WindowArithmetic.test_boundary_pair",
        T + "WindowArithmetic.test_unquoted_float_is_unreadable_not_one_point_one"),
    "crash-prints-fail": (
        "tropo-validate.py",
        "        print(f'[WARN] documentation release currency could not run:",
        "        print(f'[FAIL] documentation release currency could not run:",
        T + "ExitInvariance.test_forced_exception_keeps_exit",
        T + "ExitInvariance.test_warnings_keep_exit"),
    # Added at the non-Opus build review (Fable 5.1): nothing proved main() runs the section.
    "section-unwired": (
        "tropo-validate.py",
        "    total_warnings += run_documentation_release_currency_section(\n"
        "        vault, customer_mode=bool(getattr(args, 'customer', False) or getattr(args, 'release', False)))\n",
        "    total_warnings += 0\n",
        T + "MainRunsTheSection.test_source_and_customer_modes",
        T + "ExitInvariance.test_warnings_keep_exit"),
    "summary-always": (
        "tropo-validate.py",
        "    if customer_mode and (not_current or problems or unlistable):\n",
        "    if customer_mode:\n",
        T + "ValidatorCustomer.test_all_current_yields_no_warn",
        T + "ValidatorCustomer.test_not_current_yields_one_summary_warn_above_the_cap"),
    "label-ignores-stamp": (
        "tropo-render-studio-map.py",
        '    if record["verified"]:\n',
        "    if False:\n",
        T + "MapLabels.test_stamped_and_unstamped_labels",
        T + "MapLabels.test_rootless_render_labels_nothing"),
    "fingerprint-input-removed": (
        "tropo-render-studio-map.py",
        '        inputs.append((f"doc-currency@map+links[{len(currency_rows) - 1}]", _hash_rows(currency_rows)))\n',
        "",
        T + "FingerprintCovers.test_verified_at_change_goes_stale",
        T + "MapLabels.test_map_verification_line_reads_the_three_fields"),
    # Added for review 208 (Sol, reproduced by Metis G147): two false-clean cases.
    "unreadable-file-skipped": (
        "tropo-validate.py",
        "                out.append((path, None, exc.__class__.__name__))\n                continue\n",
        "                continue\n",
        T + "ValidatorSource.test_a_persistent_read_error_warns_and_counts",
        T + "ValidatorSource.test_population_is_shipped_active_kb_article_and_how_to"),
    "malformed-date-accepted": (
        "tropo-validate.py",
        "    if not doc_currency_valid_at(values['verified_at']):\n",
        "    if False:\n",
        T + "MalformedRecord.test_malformed_date_is_unreadable",
        T + "MalformedRecord.test_malformed_name_is_unreadable"),
    "malformed-name-accepted": (
        "tropo-validate.py",
        "    if not doc_currency_valid_by(values['verified_by']):\n",
        "    if False:\n",
        T + "MalformedRecord.test_malformed_name_is_unreadable",
        # The date test, not the real-names test: widening acceptance can never turn real names
        # red, so that pair was green vacuously (review 210). The date test discriminates.
        T + "MalformedRecord.test_malformed_date_is_unreadable"),
    # The mirror: a hand "hardening" the name check into a character allowlist turns real names
    # into false reds. This replacement is the rule O41 first wrote, before Metis's disposition.
    "name-rule-ascii-only": (
        "tropo-validate.py",
        "    return bool(text) and text[0] not in '[{' and any(ch.isalpha() for ch in text)\n",
        "    return bool(re.match(r\"^[A-Za-z][A-Za-z0-9 ._'@-]{0,79}$\", text))\n",
        T + "MalformedRecord.test_real_names_in_any_script_read",
        T + "MalformedRecord.test_malformed_name_is_unreadable"),
    # The renderer's regression is its pre-208 rule written back: release shape only.
    "renderer-accepts-malformed": (
        "tropo-render-studio-map.py",
        "    verified = verification_complete(release, at, by)\n",
        "    verified = bool(release and at and by and _DOC_CURRENCY_SEMVER_RE.match(release.strip()))\n",
        T + "MalformedRecord.test_renderer_labels_malformed_record_not_verified",
        T + "MapLabels.test_stamped_and_unstamped_labels"),
    # The Map's own as-of line is a second renderer reader of the same rule (review 210).
    "map-asof-accepts-malformed": (
        "tropo-render-studio-map.py",
        "    if not verification_complete(release, at, by):\n        return \"\"\n",
        "    if not (release and at and by and _DOC_CURRENCY_SEMVER_RE.match(release.strip())):\n        return \"\"\n",
        T + "MalformedRecord.test_renderer_labels_malformed_record_not_verified",
        T + "MapLabels.test_map_verification_line_reads_the_three_fields"),
    # Added for review 210 (Fable 5.1): the 208 false-clean one level up, and a reader split.
    "unlistable-folder-silent": (
        "tropo-validate.py",
        "            unlistable.append((base.relative_to(vault).as_posix(), exc.__class__.__name__))\n"
        "            return\n",
        "            return\n",
        T + "ValidatorSource.test_an_unlistable_folder_warns",
        T + "ValidatorSource.test_lister_matches_glob_on_a_readable_tree"),
    "broken-symlink-skipped": (
        "tropo-validate.py",
        "                if path.is_symlink() and not path.exists():\n"
        "                    out.append((path, None, 'broken symlink'))\n",
        "",
        T + "ValidatorSource.test_a_dangling_symlink_is_counted",
        T + "ValidatorSource.test_a_persistent_read_error_warns_and_counts"),
    "renderer-strict-decode": (
        "tropo-render-studio-map.py",
        "        text = Path(path).read_text(encoding=\"utf-8\", errors=\"replace\")\n"
        "    except OSError:\n",
        "        text = Path(path).read_text(encoding=\"utf-8\")\n"
        "    except (OSError, UnicodeDecodeError):\n",
        T + "ReadersAgree.test_an_undecodable_byte_reads_alike",
        T + "MapLabels.test_stamped_and_unstamped_labels"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    # `lib` also spans .tropo/scripts/lib, the same bring-up the slice harness does.
    scripts = SRC.parents[1] / ".tropo" / "scripts"
    if scripts.is_dir():
        shutil.copytree(scripts, studio / ".tropo" / "scripts",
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
    """0 passed, 1 failed by assertion, 2 anything else (error, timeout, zero tests)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [l for l in lines if l.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        return 0
    summary = [l for l in lines if l.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def _apply(tools: Path, name: str) -> str | None:
    rel, old, new, *_ = MUTATIONS[name]
    path = (tools / rel).resolve()
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        return f"anchor for {name!r} appears {text.count(old)} times in {rel}, not once"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return None


def one(name: str, test: str) -> int:
    with tempfile.TemporaryDirectory(prefix="mutate-f01531595fbb-") as tmp:
        tools = _stage(Path(tmp))
        broken = _apply(tools, name)
        if broken:
            print(f"BROKEN MUTATION: {broken}")
            return 2
        done = _run(tools, test)
        verdict = _verdict(done)
        if verdict == 1 and done is not None:
            failing = [l for l in done.stderr.splitlines() if l.startswith(("FAIL:", "AssertionError"))]
            for line in failing[:4]:
                print(f"  {line}")
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed", "FAILED by assertion", "ERROR")[verdict])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f01531595fbb-") as tmp:
        tools = _stage(Path(tmp))
        base = max(_verdict(_run(tools, cls)) for cls in BASELINE)
        print("baseline (unmutated copy, controlled classes):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, (rel, _old, _new, test, pair) in MUTATIONS.items():
            path = (tools / rel).resolve()
            original = path.read_text(encoding="utf-8")
            broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}")
                missed += 1
                continue
            try:
                verdict = _verdict(_run(tools, test))
                pair_verdict = _verdict(_run(tools, pair)) if pair else 0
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
    parser.add_argument("--mutation", choices=sorted(MUTATIONS))
    parser.add_argument("--test")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, (_rel, _o, _n, test, _p) in MUTATIONS.items():
            print(f"{name:28} {test}")
        return 0
    if args.all:
        return every()
    if not (args.mutation and args.test):
        parser.error("give --mutation and --test, or --all, or --list")
    return one(args.mutation, args.test)


if __name__ == "__main__":
    sys.exit(main())
