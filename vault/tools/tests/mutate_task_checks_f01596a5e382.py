#!/usr/bin/env python3
"""v1.106 item 9 f01596a5e382 — the mutation harness for test_task_checks_f01596a5e382.py.

One planted mistake per test, each a regression a real hand could make, each removing one
mechanism the item exists for. The shape is mutate_v1102_rest_b_f0153c38450b.py's: copy
vault/tools, the capsules and .tropo/scripts into a throwaway Studio, apply ONE mutation, run
ONE test method there, and read its verdict. The real tree is never edited. A red by error,
timeout or zero tests is never counted as caught.

    python3 -B vault/tools/tests/mutate_task_checks_f01596a5e382.py --all
        the unmutated module must be green; then every control must turn its method red by
        assertion; exit 0 only then.
    python3 -B vault/tools/tests/mutate_task_checks_f01596a5e382.py --mutation NAME --test DOTTED.METHOD
    python3 -B vault/tools/tests/mutate_task_checks_f01596a5e382.py --list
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
MODULE = "tests.test_task_checks_f01596a5e382"
T = MODULE + "."
CLOSE = "tropo-close-task.py"
LIB = "lib/task_checks.py"

# name -> (file under vault/tools, anchor (must match exactly once), replacement)
MUTATIONS = {
    "headline-summary-dropped": (
        CLOSE, "                                 checked[\"headline_part\"]),\n",
        "                                 \"\"),\n"),
    "criterion-text-on-bus": (
        CLOSE, "            \"reply_required\": False, \"work\": uid,\n",
        "            \"reply_required\": False, \"work\": uid, \"criteria\": crit[\"criteria\"],\n"),
    "unresolved-checker-trusted": (
        LIB, "    if party is None:\n        return [f\"the checker {checker!r} does not resolve",
        "    if False:\n        return [f\"the checker {checker!r} does not resolve"),
    "doer-compared-by-string": (
        LIB, "        if mine & people.identities(doer):\n",
        "        if str(name).lower() == str(doer).lower():\n"),
    "result-hash-not-compared": (
        LIB, "            if now != str(item[\"sha256\"]).lower():\n",
        "            if False:\n"),
    "not-yet-hidden": (
        LIB, "        if line[\"verdict\"] in (\"pass\", \"not_applicable\"):\n",
        "        if line[\"verdict\"] in (\"pass\", \"not_applicable\", \"not_yet\"):\n"),
    "prose-split-into-bullets": (
        LIB, "    if prose or not bullets:\n",
        "    if not bullets:\n"),
    "section-stores-no-summary": (
        CLOSE, "    lines += [f\"- {key}: {json.dumps(values[key], ensure_ascii=False)}\" for key in SECTION_KEYS]\n",
        "    lines += [f\"- {key}: {json.dumps(re.sub(r' [(]checks by [^)]*[)]', '', values[key]) "
        "if key == 'headline' else values[key], ensure_ascii=False)}\" for key in SECTION_KEYS]\n"),
    "summary-without-receipt": (
        LIB, "    if receipt is not None:\n        result[\"headline_part\"]",
        "    if True:\n        result[\"headline_part\"]"),
    "gaps-not-stored": (
        CLOSE, "\"check_gaps\": checked[\"check_gaps\"],\n",
        "\"check_gaps\": [],\n"),
    "delegated-counts-as-party": (
        LIB, "    if review == \"delegated\":\n        return [DELEGATED_PROOF]\n",
        "    if False:\n        return [DELEGATED_PROOF]\n"),
    "untraced-receipt-trusted": (
        LIB, "    if event is None:\n        return [missing]\n",
        "    if False:\n        return [missing]\n"),
    "trace-ignores-source": (
        LIB, "                and str(event.get(\"source_uid\") or \"\").lower() == str(checker_party).lower()):\n",
        "                ):\n"),
    "trace-ignores-receipt-hash": (
        LIB, "        if (data[REVIEW_KEY].get(\"receipt_sha256\") == receipt_sha\n",
        "        if (True\n"),
    "unbound-pass-trusted": (
        LIB, "        return None, [\"no bound evidence: the receipt's looked_at names nothing with a hash\"]\n",
        "        return None, []\n"),
    "closer-not-a-doer": (
        LIB, "    out = [(\"closer\", closer)]\n",
        "    out = []\n"),
    "round-not-bound": (
        LIB, "    if isinstance(got, bool) or got != round_now:\n",
        "    if False:\n"),
    "unreadable-receipt-skipped": (
        CLOSE, "        raise Refusal(f\"--verdicts: {exc}.\")\n",
        "        return None, None\n"),
    "non-object-receipt-refused": (
        LIB, "    return receipt, hashlib.sha256(raw).hexdigest()\n",
        "    if not isinstance(receipt, dict):\n"
        "        raise ReceiptUnreadable(\"the receipt is not a JSON object\")\n"
        "    return receipt, hashlib.sha256(raw).hexdigest()\n"),
    "note-ignored": (
        LIB, "        reason = note if note else f\"the task was closed {resolution}\"\n",
        "        reason = f\"the task was closed {resolution}\"\n"),
    "preview-digest-shortened": (
        CLOSE, "digest {crit['digest']}, review round",
        "digest {crit['digest'][:16]}, review round"),
    "person-words-unchecked": (
        LIB, "            if not _on_boundaries(words, data):\n",
        "            if False:\n"),
    "summary-after-title": (
        CLOSE, "    return f\"{uid} closed {resolution} by {closed_by}{checks}: {folded}\"\n",
        "    return f\"{uid} closed {resolution} by {closed_by}: {folded}{checks}\"\n"),
    # --- fix round (talos-t137's planted mistakes and an independent reader) ------------------
    "person-line-skips-checker-proof": (
        LIB, "            problems.extend(line_only)\n",
        "            if c[\"method\"] != \"person\":\n                problems.extend(line_only)\n"),
    "person-words-from-a-doer": (
        LIB, "            elif doer:\n                problems.append(f\"{said_in} was sent by",
        "            elif False:\n                problems.append(f\"{said_in} was sent by"),
    "person-not-named": (
        LIB, "            if not any(_on_boundaries(spelling, data) for spelling in spellings):\n",
        "            if False:\n"),
    "words-as-substring": (
        LIB, "    pattern = re.compile(r\"(?<!\\w)\" + re.escape(needle.strip()) + r\"(?!\\w)\", re.I)\n",
        "    pattern = re.compile(re.escape(needle.strip()), re.I)\n"),
    "person-may-be-a-doer": (
        LIB, "        if doer:\n            problems.append(f\"the person {person!r} is the",
        "        if False:\n            problems.append(f\"the person {person!r} is the"),
    "same-session-trusted": (
        LIB, "    if recorded_session and closing_session and recorded_session == closing_session:\n",
        "    if False:\n"),
    "unobservable-session-unsaid": (
        LIB, "        checks[\"session\"] = f\"not observable: {side} session gave no session id\"\n",
        "        checks[\"session\"] = \"a different harness session from the close\"\n"),
    "slug-dash-unlinked": (
        LIB, "        found |= {slug for slug in self.slugs() if name.startswith(slug + \"-\")}\n",
        "        pass\n"),
    "unknown-doer-trusted": (
        LIB, "    if unknown:\n        return [f\"independence",
        "    if False:\n        return [f\"independence"),
    "near-heading-unsaid": (
        LIB, "which is not read)\" if near else \"\"))",
        "which is not read)\" if False else \"\"))"),
    "assigned-to-not-a-doer": (
        LIB, "    for key in (\"assigned_to\", \"processor\"):\n",
        "    for key in (\"processor\",):\n"),
    "commit-not-compared": (
        LIB, "            elif full != str(item[\"commit\"]).lower():\n",
        "            elif False:\n"),
    "pass-without-evidence": (
        LIB, "            elif reported == \"pass\" and not str(given.get(\"evidence\") or \"\").strip():\n",
        "            elif False:\n"),
    "doubled-verdicts-trusted": (
        LIB, "    if doubled:\n        problems.append(",
        "    if False:\n        problems.append("),
    "stray-verdict-trusted": (
        LIB, "    if stray:\n        problems.append(",
        "    if False:\n        problems.append("),
    "unparseable-line-skipped": (
        LIB, "                return None, f\"{source} holds a line that does not parse ({exc})\"\n",
        "                continue\n"),
}

S, D, R = T + "ScopeTests.", T + "DelegatedAndUntraced.", T + "ReopenAndRefusals."
P, N, G = T + "PersonWords.", T + "SessionsAndNames.", T + "UntestedGuards."
CONTROLS = (
    ("headline-summary-dropped", S + "test_1_a_passing_party_review_records_pass_and_names_the_checker"),
    ("criterion-text-on-bus", S + "test_1_a_passing_party_review_records_pass_and_names_the_checker"),
    ("unresolved-checker-trusted", S + "test_2_a_checker_the_studio_cannot_resolve_is_unchecked"),
    ("doer-compared-by-string", S + "test_3_the_closer_under_another_spelling_is_unchecked"),
    ("result-hash-not-compared", S + "test_4_a_criterion_or_a_result_edited_after_the_review_is_unchecked"),
    ("not-yet-hidden", S + "test_5_a_not_yet_line_stays_visible_on_the_closed_record"),
    ("prose-split-into-bullets", S + "test_6_legacy_prose_is_one_verbatim_block_and_no_section_records_no_pass"),
    ("section-stores-no-summary", S + "test_7_a_failed_event_is_resent_from_the_stored_section_with_no_receipt_read"),
    ("summary-without-receipt", S + "test_8_a_close_with_no_receipt_behaves_as_today_plus_the_warning"),
    ("gaps-not-stored", S + "test_9_a_second_reader_given_only_the_record_finds_the_gap"),
    ("delegated-counts-as-party", D + "test_a_delegated_review_is_kept_as_reported_and_recorded_unchecked"),
    ("untraced-receipt-trusted", D + "test_a_receipt_nobody_recorded_is_unchecked"),
    ("trace-ignores-source", D + "test_a_record_planted_under_another_party_is_unchecked"),
    ("trace-ignores-receipt-hash", D + "test_a_receipt_edited_after_it_was_recorded_is_unchecked"),
    ("unbound-pass-trusted", D + "test_a_pass_without_bound_evidence_is_unchecked"),
    ("closer-not-a-doer", D + "test_one_agent_studio"),
    ("round-not-bound", R + "test_a_reopen_starts_a_new_round"),
    ("unreadable-receipt-skipped", R + "test_a_missing_or_unreadable_receipt_is_refused_and_writes_nothing"),
    ("non-object-receipt-refused", R + "test_a_readable_receipt_with_a_defect_closes"),
    ("note-ignored", R + "test_rejected_and_cancelled_record_not_applicable_with_the_reason"),
    ("preview-digest-shortened", R + "test_show_criteria_writes_nothing_and_matches_the_close"),
    ("person-words-unchecked", T + "PersonWords.test_a_persons_words_count_only_where_they_are_recorded"),
    ("summary-after-title", T + "LegacyReaders.test_readers_of_the_close_read_it_as_before"),
    ("person-line-skips-checker-proof", P + "test_a_person_line_needs_everything_every_line_needs"),
    ("person-words-from-a-doer", P + "test_a_person_line_needs_everything_every_line_needs"),
    ("person-not-named", P + "test_a_persons_words_count_only_where_they_are_recorded"),
    ("words-as-substring", P + "test_a_persons_words_count_only_where_they_are_recorded"),
    ("person-may-be-a-doer", P + "test_a_doer_cannot_be_the_person"),
    ("same-session-trusted", N + "test_a_review_recorded_from_the_closers_own_session_is_unchecked"),
    ("unobservable-session-unsaid", N + "test_a_pass_says_what_it_rests_on_and_an_unobservable_session_is_named"),
    ("slug-dash-unlinked", N + "test_a_doer_spelled_slug_dash_anything_or_unresolvable_cannot_be_told_from_the_checker"),
    ("unknown-doer-trusted", N + "test_a_doer_spelled_slug_dash_anything_or_unresolvable_cannot_be_told_from_the_checker"),
    ("near-heading-unsaid", N + "test_a_near_heading_is_named_and_not_read"),
    ("assigned-to-not-a-doer", G + "test_assigned_to_is_a_doer"),
    ("commit-not-compared", G + "test_a_looked_at_commit_that_moved_is_unchecked"),
    ("pass-without-evidence", G + "test_receipt_line_defects"),
    ("doubled-verdicts-trusted", G + "test_receipt_line_defects"),
    ("stray-verdict-trusted", G + "test_receipt_line_defects"),
    ("unparseable-line-skipped", G + "test_an_unparseable_bus_line_leaves_the_review_unchecked"),
)


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC.parent / "capsules", studio / "vault" / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    # The tests copy the tool-telemetry registry into each fixture: lib/tool_log screens a
    # harness session id against it.
    registry = Path("vault") / "schema" / "tool-telemetry-registry.json"
    (studio / registry).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SRC.parents[1] / registry, studio / registry)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    return tools


def _run(tools: Path, test: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done) -> int:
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


def _apply(tools: Path, name: str):
    rel, old, new = MUTATIONS[name]
    path = tools / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        return f"anchor for {name!r} appears {text.count(old)} times in {rel}, not once"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return None


def one(name: str, test: str) -> int:
    if name not in MUTATIONS or not test.rsplit(".", 1)[-1].startswith("test_"):
        print(f"CONTROL REFUSED: unknown mutation {name!r} or --test is not one method")
        return 2
    with tempfile.TemporaryDirectory(prefix="mutate-f01596a5e382-") as tmp:
        tools = _stage(Path(tmp))
        if _verdict(_run(tools, test)) != 0:
            print(f"CONTROL REFUSED: the unmutated {test} is not green")
            return 2
        broken = _apply(tools, name)
        if broken:
            print(f"CONTROL DID NOT APPLY: {broken}")
            return 2
        verdict = _verdict(_run(tools, test))
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed", "FAILED by assertion", "ERROR")[verdict])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f01596a5e382-") as tmp:
        tools = _stage(Path(tmp))
        base = _verdict(_run(tools, MODULE))
        print("baseline (unmutated copy, the whole module):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, test in CONTROLS:
            path = tools / MUTATIONS[name][0]
            original = path.read_text(encoding="utf-8")
            broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}")
                missed += 1
                continue
            try:
                verdict = _verdict(_run(tools, test))
            finally:
                path.write_text(original, encoding="utf-8")
            missed += verdict != 1
            label = "RED (caught)" if verdict == 1 else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR"
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    print(f"controls missed: {missed} of {len(CONTROLS)} ({len(MUTATIONS)} mutations)")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--mutation")
    parser.add_argument("--test")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, test in CONTROLS:
            print(f"{name:30} {test}")
        return 0
    if args.all:
        return every()
    if not (args.mutation and args.test):
        parser.error("give --mutation and --test, or --all, or --list")
    return one(args.mutation, args.test)


if __name__ == "__main__":
    sys.exit(main())
