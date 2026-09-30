#!/usr/bin/env python3
"""v1.102 slice f015ead18727 — the mutation harness, shipped with the tests.

Each mutation is a regression a real hand could make, and each removes one mechanism the
slice exists for. The harness copies the tools (and the slice's test modules with the
fixture module they import) into a throwaway directory, applies ONE named mutation, runs
ONE named test there, and exits with that test's verdict. The real tree is never edited.

    python3 -B tests/mutate_v1102_slice_f015ead18727.py --mutation NAME --test DOTTED.TEST
        exit 0 when the test passed, 1 when it failed BY ASSERTION, 2 when it errored,
        timed out, or the mutation's anchor did not match exactly once (a red by crash
        proves nothing, so it is never reported as a caught mutation).
    python3 -B tests/mutate_v1102_slice_f015ead18727.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red
        by assertion (and, where one is named, leave its pair green); exit 0 only then.
    python3 -B tests/mutate_v1102_slice_f015ead18727.py --list

Run from vault/tools (the spec's control commands do).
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
S = "tests.test_v1102_slice_f015ead18727."
C = "tests.test_v1102_slice_two_clones_f015ead18727."

# name -> (file under vault/tools, anchor, replacement, the test it must turn red, its pair or None)
MUTATIONS = {
    "whole-file-hash": (
        "lib/list_rows.py",
        '    pairs: list[tuple[str, str]] = [("v", "1"), ("record", record)]\n',
        '    pairs: list[tuple[str, str]] = [("v", "1"), ("record", record)]\n'
        '    _p = records.path(record)\n'
        '    import hashlib as _h\n'
        '    pairs.append(("file", _h.sha256(_p.read_bytes()).hexdigest()[:12] if _p else "-"))\n',
        S + "BasisToken.test_a_placement_or_a_modified_stamp_leaves_it_equal",
        S + "BasisToken.test_a_status_state_owner_or_assignee_change_changes_it_and_is_named"),
    "scope-record-only": (
        "lib/list_rows.py",
        '    scope, chain = walk_scope(vault_root, record, row.get("item_depends_on"), records=records,\n'
        '                              exclude=inbox)\n',
        '    scope, chain = [record], CHAIN_COMPLETE\n',
        S + "BasisToken.test_a_ruling_on_the_parent_changes_it_and_a_decision_on_the_inbox_does_not",
        None),
    "inbox-in-scope": (
        "lib/list_rows.py",
        "    inbox = inbox_project_uid(vault_root) if exclude is ... else exclude\n",
        "    inbox = None\n",
        S + "BasisToken.test_a_ruling_on_the_parent_changes_it_and_a_decision_on_the_inbox_does_not",
        # Not the cycle test: its expected scope omits the inbox too, so it rightly
        # turns red here as well and could not tell this mutation from another.
        S + "BasisToken.test_a_dependency_closing_with_no_judgment_changes_it"),
    "member-of-spelling-dropped": (
        "lib/list_rows.py",
        "            return [value.strip()] if value.strip() else []\n",
        "            return []\n",
        S + "BasisToken.test_every_yaml_spelling_of_member_of_gives_one_token_and_keeps_the_parent_ruling",
        S + "BasisToken.test_a_dependency_closing_with_no_judgment_changes_it"),
    "chain-always-complete": (
        "lib/list_rows.py",
        "        nonlocal chain\n        if chain == CHAIN_COMPLETE:\n            chain = state\n",
        "        return None\n",
        S + "BasisToken.test_a_chain_that_cannot_be_walked_is_named_never_complete",
        S + "BasisToken.test_every_yaml_spelling_of_member_of_gives_one_token_and_keeps_the_parent_ruling"),
    "trust-unreadable-streams": (
        "lib/list_rows.py",
        '                events.append(event)\n'
        '    except (OSError, UnicodeError, ValueError) as exc:\n'
        '        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}\n',
        '                events.append(event)\n'
        '    except (OSError, UnicodeError, ValueError) as exc:\n'
        '        return {"status": "ok", "events": []}\n',
        # AC6's control as amended (was trust-missing-index): a reader that trusted a
        # source it could not read would read current here.
        S + "OpenPosition.test_unreadable_streams_are_unconfirmed",
        S + "OpenPosition.test_the_events_index_deleted_changes_nothing"),
    "fields-typeable": (            # re-aimed for f0151830c105: item_close_reason follows the four
        "lib/list_rows.py",
        '     "item_basis", "item_changed_at", "item_change_id", "item_change_context",\n',
        '',
        S + "ToolWrittenFields.test_a_caller_supplying_one_is_refused_by_name",
        None),
    # --- step 2: the gesture's event ---------------------------------------------------
    "emit-removed": (
        "tropo-list.py",
        "    event_uid, error = _emit_row_changed(actor, data)\n",
        '    event_uid, error = "unrecorded", ""\n',
        S + "RowChangeEvent.test_each_altering_gesture_writes_exactly_one_event_with_a_new_change_id",
        # Not the alters-nothing test: it needs a recorded event to find, so it rightly
        # turns red too. The row's own stamps do not depend on the emit.
        S + "PreparedUpdate.test_without_basis_the_token_carries_write_time"),
    "date-precision-identity": (
        "tropo-list.py",
        '    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")\n',
        '    return datetime.now(timezone.utc).strftime("%Y-%m-%d")\n',
        S + "RowChangeEvent.test_two_different_changes_within_one_second_write_two_events",
        S + "RowChangeEvent.test_each_altering_gesture_writes_exactly_one_event_with_a_new_change_id"),
    "skip-index-refresh": (         # re-aimed for f0151830c105: a decision alone is a change too
        "tropo-list.py",
        "    if is_change:\n        _refresh_rows_index(list_uid)\n",
        "",
        S + "RowsIndexFresh.test_after_done_the_index_shows_the_new_status_without_a_full_rebuild",
        None),
    "resend-ignores-recorded": (
        "tropo-list.py",
        "        existing = _find_change_event(change_id)\n",
        "        existing = None\n",
        S + "RetryIdentity.test_a_lost_event_is_re_sent_once_with_its_original_change_id_and_time",
        None),
    "conflict-dropped": (           # re-aimed for f0151830c105: the decision and headline follow it
        "tropo-list.py",
        '                                      **({"conflict": conflict} if conflict else {}),\n',
        '',
        S + "PreparedUpdate.test_a_stale_basis_warns_naming_each_change_and_the_newer_ruling_and_exits_0",
        S + "PreparedUpdate.test_an_equal_basis_prints_nothing_and_records_no_conflict"),
    # --- step 3: the reader and the boot block ------------------------------------------
    "write-time-reads-current": (
        "lib/list_rows.py",
        '    if source != "agent":\n',
        '    if False:\n',
        S + "OpenPosition.test_a_write_time_basis_is_unconfirmed_even_when_the_world_matches",
        S + "OpenPosition.test_an_agent_basis_equal_to_the_world_reads_current_with_its_provenance"),
    "dependency-read-quality-ignored": (
        "lib/list_rows.py",
        '                  or "record.read" in now_fields or bool(dependency_gaps))\n',
        '                  or "record.read" in now_fields)\n',
        S + "OpenPosition.test_a_missing_required_dependency_cannot_confirm_the_basis",
        S + "OpenPosition.test_an_agent_basis_equal_to_the_world_reads_current_with_its_provenance"),
    "lost-parent-judgment-treated-as-change": (
        "lib/list_rows.py",
        '        if (now_fields.get("chain", CHAIN_COMPLETE) != CHAIN_COMPLETE\n',
        '        if (False and now_fields.get("chain", CHAIN_COMPLETE) != CHAIN_COMPLETE\n',
        S + "OpenPosition.test_losing_parent_scope_does_not_fabricate_a_removed_ruling",
        S + "OpenPosition.test_a_newer_readable_ruling_stays_stale_when_parent_scope_is_lost"),
    "newer-readable-judgment-ignored": (
        "lib/list_rows.py",
        '    return before in keys and after in keys and keys[after] > keys[before]\n',
        '    return False\n',
        S + "OpenPosition.test_a_newer_readable_ruling_stays_stale_when_parent_scope_is_lost",
        S + "OpenPosition.test_an_older_surviving_ruling_is_not_a_change_when_parent_scope_is_lost"),
    "first-readable-judgment-ignored": (
        "lib/list_rows.py",
        '    if before == "none":\n        return True\n',
        '',
        S + "OpenPosition.test_a_first_readable_ruling_stays_stale_when_parent_scope_is_lost",
        S + "OpenPosition.test_losing_parent_scope_does_not_fabricate_a_removed_ruling"),
    "record-closed-drops-row": (    # re-aimed for f0151830c105: the entry is the shared helper's
        "lib/list_rows.py",
        '        result["rows"].append(_position_entry(root, found["uid"], row, records=records,\n'
        '                                              loaded=loaded, changes=changes, inbox=inbox))\n',
        '        entry = _position_entry(root, found["uid"], row, records=records,\n'
        '                                loaded=loaded, changes=changes, inbox=inbox)\n'
        '        if not entry.get("record_closed"):\n            result["rows"].append(entry)\n',
        S + "OpenPosition.test_a_row_whose_record_closed_stays_listed_and_is_marked",
        None),
    "bounded-drops-position": (
        "lib/orient_boot_current.py",
        "            'working_position': _lean_position(full_boot.get('working_position'), text_chars)}\n",
        "            'working_position': None}\n",
        S + "BootBlock.test_the_bounded_view_carries_the_position_capped_at_20_with_the_cut_stated",
        S + "BootBlock.test_the_full_packet_carries_the_same_rows_with_their_tokens"),
    # --- step 4: the work page ------------------------------------------------------------
    "render-into-roadmap": (
        "tropo-render-roadmap.py",
        '    "work-view": (WORK_VIEW_DEFINITION, Path("boards") / "local" / "work.html"),\n',
        '    "work-view": (WORK_VIEW_DEFINITION, Path("boards") / "roadmap.html"),\n',
        S + "WorkView.test_the_page_is_never_committed_and_the_roadmap_is_not_rewritten",
        None),
    "viewer-bypassed": (
        "tropo-render-roadmap.py",
        "            elif visible is None or record_uid not in visible:\n",
        "            elif False:\n",
        S + "WorkView.test_a_record_the_viewer_cannot_see_never_reaches_the_page",
        S + "WorkView.test_an_unreadable_list_reads_unavailable_and_a_missing_one_reads_absent"),
    "unresolved-viewer-grants-all": (
        "tropo-render-roadmap.py",
        '        return ("<p class=\'warn\'>Working-list contents and record facts withheld: "\n'
        '                "viewer visibility is unavailable. Render with an authorized viewer.</p>" + source_note)\n',
        '        visible = set(names)\n',
        S + "WorkView.test_without_a_viewer_record_facts_are_withheld",
        S + "WorkView.test_each_active_agents_unfinished_rows_render_on_read_with_sources_and_time"),
    "hidden-list-metadata-visible": (
        "tropo-render-roadmap.py",
        '        if not position.get("uid") or position["uid"] not in visible:\n',
        '        if False:\n',
        S + "WorkView.test_hidden_unreadable_lists_do_not_disclose_uid_or_read_failure",
        S + "WorkView.test_an_unreadable_list_reads_unavailable_and_a_missing_one_reads_absent"),
    "hidden-basis-visible": (
        "tropo-render-roadmap.py",
        '            if basis_sources[id(row)].issubset(visible):\n',
        '            if True:\n',
        S + "WorkView.test_basis_facts_require_visibility_of_the_record_and_its_dependencies",
        S + "WorkView.test_each_active_agents_unfinished_rows_render_on_read_with_sources_and_time"),
    "unreadable-list-reads-empty": (
        "tropo-render-roadmap.py",
        '        if outcome == "unreadable":\n',
        '        if False:\n',
        S + "WorkView.test_an_unreadable_list_reads_unavailable_and_a_missing_one_reads_absent",
        S + "WorkView.test_each_active_agents_unfinished_rows_render_on_read_with_sources_and_time"),
    "local-gitignore-missing": (
        "tropo-render-roadmap.py",
        "        _ensure_local_folder(out_dir)\n",
        "        pass\n",
        S + "WorkView.test_the_page_is_never_committed_and_the_roadmap_is_not_rewritten",
        None),
    # --- route 1585: a re-send carries what the write knew ------------------------------
    "resend-drops-conflict": (      # re-aimed for f0151830c105: one emit site, so the RE-SEND's
        "tropo-list.py",            # input loses the conflict and a first emit keeps it
        "    event_uid, error = _send_change(list_uid, row, actor, actor_source)\n",
        "    event_uid, error = _send_change(list_uid, row if is_change else {\n"
        '        **row, "item_change_context": {k: v for k, v in context.items() if k != "conflict"}},\n'
        "        actor, actor_source)\n",
        S + "RetryIdentity.test_a_stale_update_whose_event_was_lost_re_sends_what_the_write_knew",
        S + "RetryIdentity.test_a_lost_event_is_re_sent_once_with_its_original_change_id_and_time"),
    "resend-reattributes": (        # re-aimed for f0151830c105: the check is _resend_blocker's
        "tropo-list.py",
        "    if recorded_actor and actor != recorded_actor:\n",
        "    if False:\n",
        S + "RetryIdentity.test_a_re_send_by_another_agent_is_refused_rather_than_misattributed",
        S + "RetryIdentity.test_a_lost_event_is_re_sent_once_with_its_original_change_id_and_time"),
    # --- step 5: the two-clone cases (the spec's AC9 and AC10 controls, by the same edits) --
    "emit-removed-across-clones": (
        "tropo-list.py",
        "    event_uid, error = _emit_row_changed(actor, data)\n",
        '    event_uid, error = "unrecorded", ""\n',
        C + "CaseOne.test_provenance_present",
        C + "CaseOne.test_n2_reaches_the_second_clone"),
    "scope-record-only-across-clones": (
        "lib/list_rows.py",
        '    scope, chain = walk_scope(vault_root, record, row.get("item_depends_on"), records=records,\n'
        '                              exclude=inbox)\n',
        '    scope, chain = [record], CHAIN_COMPLETE\n',
        C + "CaseFive.test_parent_ruling_marks_stale",
        C + "CaseFive.test_a_placement_of_the_same_record_does_not_mark_it_stale"),
    "actor-unknown": (
        "tropo-list.py",
        '        return str(header["owner"]), "list-owner"\n    return None, None\n',
        '        return str(header["owner"]), "list-owner"\n    return "unknown", "as"\n',
        S + "Registration.test_an_unresolvable_actor_never_emits_as_unknown",
        None),
}


def _stage(work: Path) -> Path:
    tools = work / "studio" / "vault" / "tools"
    if tools.exists():
        shutil.rmtree(tools)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    # The tests read the capsules (the events capsule for AC11, the task and list
    # capsules and templates for the surrogate's index build).
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    # The composed fixture renders the actual governed definition, not the
    # renderer's fallback. Keep this dependency explicit in the mutation copy.
    (tools.parent / "files").mkdir(parents=True)
    definition = "work-view-the-shipped-definition-f015f8a74a55.md"
    shutil.copy2(SRC.parent / "files" / definition, tools.parent / "files" / definition)
    # The whole test tree, not a hand-kept list: the AC7 boot tests reuse the orient
    # fixture, which imports its sibling test modules through the vault.tools package.
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    # A Studio root is an ancestor holding .tropo/ and vault/, and `lib` also spans
    # .tropo/scripts/lib (the same bring-up mutate_scratch_receipt_f0158ebfa5d0 does).
    studio = work / "studio"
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
    path = tools / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        return f"anchor for {name!r} appears {text.count(old)} times in {rel}, not once"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return None


def one(name: str, test: str) -> int:
    with tempfile.TemporaryDirectory(prefix="mutate-f015ead18727-") as tmp:
        tools = _stage(Path(tmp))
        broken = _apply(tools, name)
        if broken:
            print(f"BROKEN MUTATION: {broken}")
            return 2
        verdict = _verdict(_run(tools, test))
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed", "FAILED by assertion", "ERROR")[verdict])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f015ead18727-") as tmp:
        tools = _stage(Path(tmp))
        base = max(_verdict(_run(tools, S[:-1])), _verdict(_run(tools, C[:-1])))
        print("baseline (unmutated copy, both modules):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, (rel, old, new, test, pair) in MUTATIONS.items():
            path = tools / rel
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
            print(f"{name:26} {test}")
        return 0
    if args.all:
        return every()
    if not (args.mutation and args.test):
        parser.error("give --mutation and --test, or --all, or --list")
    return one(args.mutation, args.test)


if __name__ == "__main__":
    sys.exit(main())
