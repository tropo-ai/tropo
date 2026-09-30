#!/usr/bin/env python3
"""v1.102 C1/C2-rest A (f0151830c105) — the mutation harness, shipped with the tests.

Each mutation is a regression a real hand could make, and each removes one mechanism the
contract exists for. The harness stages a throwaway Studio root as the first slice's harness
does (vault/tools with the whole tests tree and a tests/__init__.py, the capsules, the shipped
work-view definition in vault/files, .tropo/scripts and a STUDIO.md: dev-spec item 10), applies
ONE named mutation there, and runs ONE named test METHOD. The real tree is never edited. The
root is derived from this file; the child environment is stripped of GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_v1102_rest_a_f0151830c105.py --mutation NAME --test tests.MODULE.CLASS.METHOD
        runs the UNMUTATED method first and exits 2 unless it is green; then:
        exit 0: the method passed under the mutation (MISSED)
        exit 1: it failed BY ASSERTION (caught)
        exit 2: anything else: an error, a timeout, zero tests, an anchor not matching once
    python3 -B vault/tools/tests/mutate_v1102_rest_a_f0151830c105.py --all
        for every mutation: its method and its pair green unmutated, then its method red BY
        ASSERTION and its pair still green; exit 0 only then.
    python3 -B vault/tools/tests/mutate_v1102_rest_a_f0151830c105.py --list

A mutation is one or more edits; EVERY edit's anchor must match exactly once. It speaks
tropo-verify's control protocol: `CONTROL APPLIED:` once its edits are in, `CONTROL DID NOT
APPLY:` when an anchor misses, `CONTROL REFUSED:` when the unmutated method is not green,
and it prints the child runner's own `Ran N` and verdict lines so the count is the runner's.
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
T = "tests.test_v1102_rest_a_f0151830c105."

# name -> ([(file under vault/tools, anchor, replacement), ...], the method it must turn red, its pair)
MUTATIONS: dict = {
    # =============================== AC1-AC6 (talos-t98) ===============================
    # --- AC1: a decision rides its row change ---
    "decision-second-event": (      # the gesture also writes a separate tropo.decision.made
        [("tropo-list.py",
          "    event_uid, error = _send_change(list_uid, row, actor, actor_source)\n",
          "    event_uid, error = _send_change(list_uid, row, actor, actor_source)\n"
          "    if decision and event_uid:\n"
          "        import subprocess as _second\n"
          "        _second.run([sys.executable, '-B', str(STUDIO / 'vault' / 'tools' / 'tropo-judgement.py'),\n"
          "                     'decision', '--as', actor, '--work', str(row.get('item_record')),\n"
          "                     '--call', decision['call'], '--reason', decision['reason']],\n"
          "                    capture_output=True, text=True, timeout=120)\n")],
        T + "DecisionRidesTheRowChange.test_one_event_carries_the_decision",
        T + "DecisionRidesTheRowChange.test_a_gesture_without_a_decision_carries_a_headline_and_no_decision"),
    "headline-names-the-list": (    # the headline is the printed verb, which names the list and values
        [("tropo-list.py",
          '                                      "headline": _headline(gesture, row.get("item_id"), changed,\n'
          '                                                            decision)}\n',
          '                                      "headline": verb}\n')],
        T + "DecisionRidesTheRowChange.test_one_event_carries_the_decision",
        T + "DecisionRidesTheRowChange.test_usage_errors_change_no_file"),
    "bare-reason-accepted": (       # set takes --reason without --decision
        [("tropo-list.py",
          '        if reason is not None and gesture in ("add", "set", "rank"):\n',
          "        if False:\n")],
        T + "DecisionRidesTheRowChange.test_usage_errors_change_no_file",
        T + "DecisionRidesTheRowChange.test_owner_warning_only_on_working_lists"),
    "decision-on-queue-accepted": ( # a decision on a list that writes no event is stored and lost
        [("tropo-list.py",
          '    if not working:\n        kind = header.get("list_kind") or "(none)"\n',
          '    if False:\n        kind = header.get("list_kind") or "(none)"\n')],
        T + "DecisionRidesTheRowChange.test_usage_errors_change_no_file",
        T + "DecisionRidesTheRowChange.test_one_event_carries_the_decision"),
    "decision-without-actor-accepted": (  # a decision stored with no maker
        [("tropo-list.py",
          '    if not actor:\n        raise SystemExit("ERROR: --decision with no actor',
          '    if False:\n        raise SystemExit("ERROR: --decision with no actor')],
        T + "DecisionRidesTheRowChange.test_usage_errors_change_no_file",
        T + "DecisionRidesTheRowChange.test_one_event_carries_the_decision"),
    "owner-warning-on-every-list": (  # the owner check ignores list_kind
        [("tropo-list.py",
          "    if working and actor and owner and actor != owner:\n",
          "    if actor and owner and actor != owner:\n")],
        T + "DecisionRidesTheRowChange.test_owner_warning_only_on_working_lists",
        T + "DecisionRidesTheRowChange.test_one_event_carries_the_decision"),
    "judgment-line-top-level-only": (  # the warning's line reads made_by at the top level only
        [("tropo-list.py",
          '        who = (data.get("said_by") or data.get("made_by") or folded.get("made_by")\n',
          '        who = (data.get("said_by") or data.get("made_by")\n')],
        T + "DecisionRidesTheRowChange.test_prepared_update_warning_names_the_decision_maker",
        T + "DecisionRidesTheRowChange.test_owner_warning_only_on_working_lists"),
    # --- AC2: a folded decision is a judgment; an ordinary change is not; never its own row ---
    "judgment-by-type-only": (      # the first slice's two-type list
        [("lib/list_rows.py",
          "            if isinstance(event, dict) and is_judgment(event):\n",
          '            if isinstance(event, dict) and event.get("type") in ("tropo.ruling.recorded", '
          '"tropo.decision.made"):\n')],
        T + "FoldedDecisionIsAJudgment.test_decision_marks_the_other_row_stale",
        T + "FoldedDecisionIsAJudgment.test_ordinary_change_is_not_a_judgment"),
    "every-row-change-is-judgment": (  # row_changed admitted by TYPE
        [("lib/work_activity.py",
          "    return event_type == ROW_CHANGED and _folded_decision(event) is not None\n",
          "    return event_type == ROW_CHANGED\n")],
        T + "FoldedDecisionIsAJudgment.test_ordinary_change_is_not_a_judgment",
        T + "FoldedDecisionIsAJudgment.test_decision_marks_the_other_row_stale"),
    "own-row-exclusion-removed": (  # latest_judgment applies no own-row exclusion
        [("lib/list_rows.py",
          "        if _is_own_row_change(event, own_row):\n            continue\n",
          "")],
        T + "FoldedDecisionIsAJudgment.test_decision_does_not_stale_its_own_row",
        T + "FoldedDecisionIsAJudgment.test_decision_marks_the_other_row_stale"),
    "own-decision-keyed-on-change-id": (  # record 214's rule: holds for one gesture only
        [("lib/list_rows.py",
          '    return (str(list_uid or ""), str(row.get("item_id") or ""))\n',
          '    return (str(list_uid or ""), str(row.get("item_change_id") or ""))\n'),
         ("lib/list_rows.py",
          '            and (str(data.get("list") or ""), str(data.get("row") or "")) == tuple(own_row))\n',
          '            and (str(data.get("list") or ""), str(data.get("change_id") or "")) == tuple(own_row))\n')],
        T + "FoldedDecisionIsAJudgment.test_decision_does_not_stale_its_own_row",
        T + "FoldedDecisionIsAJudgment.test_decision_marks_the_other_row_stale"),
    "own-row-keyed-on-typed-list": (  # data.list and the own-row key take the list as typed
        [("tropo-list.py",
          '    list_uid = str(header.get("uid") or args.list_uid)\n',
          "    list_uid = args.list_uid\n")],
        T + "FoldedDecisionIsAJudgment.test_own_row_holds_through_a_list_prefix",
        T + "FoldedDecisionIsAJudgment.test_decision_does_not_stale_its_own_row"),
    "duplicate-item-id-accepted": (  # add takes an --item-id already on the list
        [("tropo-list.py",
          '    if args.item_id and any(str(existing.get("item_id")) == str(args.item_id) for existing in rows):\n',
          "    if False:\n")],
        T + "FoldedDecisionIsAJudgment.test_duplicate_item_id_is_refused",
        T + "DecisionRidesTheRowChange.test_usage_errors_change_no_file"),
    # --- AC3: a decision is never lost and never back-dated ---
    "decision-dropped-on-no-op": (  # a decision on an unchanged row takes the no-op path
        [("tropo-list.py",
          '    decision_differs = decision is not None and decision != before_context.get("decision")\n',
          "    decision_differs = False\n")],
        T + "DecisionIsNeverLost.test_decision_on_an_unchanged_row_is_recorded",
        T + "DecisionRidesTheRowChange.test_one_event_carries_the_decision"),
    "resend-without-decision": (    # the emit, a re-send included, drops the stored decision
        [("tropo-list.py",
          '                       conflict=context.get("conflict"), decision=context.get("decision"),\n',
          '                       conflict=context.get("conflict"), decision=None,\n')],
        T + "DecisionIsNeverLost.test_resend_carries_the_decision",
        T + "DecisionIsNeverLost.test_resend_carries_the_headline"),
    "headline-rebuilt-at-resend": ( # the re-send composes its headline from the re-send gesture
        [("tropo-list.py",
          '                       headline=context.get("headline"))\n',
          '                       headline=_headline("set", row.get("item_id"), {}, context.get("decision")))\n')],
        T + "DecisionIsNeverLost.test_resend_carries_the_headline",
        T + "DecisionIsNeverLost.test_resend_carries_the_decision"),
    "decision-rides-pending-change": (  # the decision joins the unrecorded change's re-send
        [("tropo-list.py",
          "            event_uid, error = (None, blocker) if blocker else _send_change(\n"
          "                list_uid, before, actor, actor_source)\n",
          "            event_uid, error = (None, blocker) if blocker else _send_change(\n"
          "                list_uid, {**before, 'item_change_context': {**before_context, 'decision': decision}},\n"
          "                actor, actor_source)\n")],
        T + "DecisionIsNeverLost.test_decision_is_never_back_dated",
        T + "DecisionIsNeverLost.test_failed_resend_of_an_ordinary_change_supersedes_it"),
    "pending-overwritten-on-failed-resend": (  # writes over an unrecorded decision
        [("tropo-list.py",
          '            if event_uid is None and before_context.get("decision"):\n',
          "            if False:\n")],
        T + "DecisionIsNeverLost.test_failed_pending_resend_changes_nothing",
        T + "DecisionIsNeverLost.test_decision_is_never_back_dated"),
    "decision-stops-over-ordinary-pending": (  # a failed re-send stops whatever the change holds
        [("tropo-list.py",
          '            if event_uid is None and before_context.get("decision"):\n',
          "            if event_uid is None:\n")],
        T + "DecisionIsNeverLost.test_failed_resend_of_an_ordinary_change_supersedes_it",
        T + "DecisionIsNeverLost.test_decision_is_never_back_dated"),
    "close-reason-not-in-identity": (  # _changed_fields ignores item_close_reason again
        [("tropo-list.py",
          'IDENTITY_TOOL_FIELDS = frozenset({"item_close_reason"})\n',
          "IDENTITY_TOOL_FIELDS = frozenset()\n")],
        T + "DecisionIsNeverLost.test_different_close_reason_is_a_change",
        T + "FinishedRowKeepsItsReason.test_why_survives_the_close"),
    "identical-rerun-decides-twice": (  # the identity check ignores the context's decision
        [("tropo-list.py",
          '    decision_differs = decision is not None and decision != before_context.get("decision")\n',
          "    decision_differs = decision is not None\n")],
        T + "DecisionIsNeverLost.test_identical_rerun_is_only_the_resend",
        T + "DecisionIsNeverLost.test_resend_carries_the_decision"),
    # --- AC4: a finished row keeps its reason ---
    "close-reason-into-why": (      # the reason overwrites item_why
        [("tropo-list.py",
          '        row["item_close_reason"] = args.reason\n',
          '        row["item_close_reason"] = args.reason\n        row["item_why"] = args.reason\n')],
        T + "FinishedRowKeepsItsReason.test_why_survives_the_close",
        T + "FinishedRowKeepsItsReason.test_close_reason_rides_the_row_and_the_event"),
    "close-reason-not-on-event": (  # the row carries the reason and the event does not
        [("tropo-list.py",
          '    if row.get("item_close_reason"):\n        data["close_reason"] = row["item_close_reason"]\n',
          "")],
        T + "FinishedRowKeepsItsReason.test_close_reason_rides_the_row_and_the_event",
        T + "FinishedRowKeepsItsReason.test_why_survives_the_close"),
    "reasonless-close-writes-empty": (  # a close with no --reason writes an empty reason
        [("tropo-list.py", "    if args.reason is not None:\n", "    if True:\n"),
         ("tropo-list.py", '        row["item_close_reason"] = args.reason\n',
          '        row["item_close_reason"] = args.reason or ""\n')],
        T + "FinishedRowKeepsItsReason.test_close_reason_rides_the_row_and_the_event",
        T + "FinishedRowKeepsItsReason.test_why_survives_the_close"),
    "decision-reason-skips-the-row": (  # with --decision, --reason reaches only the decision
        [("tropo-list.py", "    if args.reason is not None:\n",
          "    if args.reason is not None and args.decision is None:\n")],
        T + "FinishedRowKeepsItsReason.test_close_reason_rides_the_row_and_the_event",
        T + "FinishedRowKeepsItsReason.test_why_survives_the_close"),
    "multi-line-reason-accepted": (  # sa.skeptic 223, note 2: a paragraph closes a row
        [("tropo-list.py", '    if reason is not None and "\\n" in reason:\n', "    if False:\n")],
        T + "FinishedRowKeepsItsReason.test_a_multi_line_close_reason_is_refused",
        T + "FinishedRowKeepsItsReason.test_why_survives_the_close"),
    # --- AC5: the one position reader ---
    "provenance-drops-decision": (
        [("lib/list_rows.py",
          '        result["decision"] = {"call": decision.get("call"), "reason": decision.get("reason"),\n'
          '                              "made_by": decision.get("made_by"), "event": event_uid}\n',
          "        pass\n")],
        T + "OnePositionReader.test_boot_shows_the_call",
        T + "OnePositionReader.test_position_carries_note_evidence_and_handle"),
    "position-drops-handle": (      # the shared per-row helper omits item_handle
        [("lib/list_rows.py",
          'POSITION_OPTIONAL_FIELDS = ("item_note", "item_evidence", "item_handle")\n',
          'POSITION_OPTIONAL_FIELDS = ("item_note", "item_evidence")\n')],
        T + "OnePositionReader.test_position_carries_note_evidence_and_handle",
        T + "OnePositionReader.test_boot_shows_the_call"),
    "handle-not-a-row-field": (     # left out of ROW_FIELDS, so --field refuses it
        [("lib/list_rows.py",
          '    "item_handle",        # f0151830c105: what a waiting row waits on (caller-writable)\n',
          "")],
        T + "OnePositionReader.test_handle_is_caller_writable",
        T + "OnePositionReader.test_boot_shows_the_call"),
    # --- AC6: one join, one predicate ---
    "private-join-in-list-rows": (  # list_rows keeps its own join that knows only the work key
        [("lib/list_rows.py",
          '    for event in about_any(loaded["events"], scope):\n',
          '    for event in [e for e in loaded["events"] if (e.get("data") or {}).get("work") in set(scope)]:\n')],
        T + "OneJoinOnePredicate.test_legacy_keyed_parent_ruling_is_found",
        T + "OneJoinOnePredicate.test_row_decision_is_a_judgement"),
    "judgements-by-type-only": (    # judgements() keyed by type again
        [("lib/work_activity.py",
          "        if not is_judgment(event):\n            continue\n",
          '        if event.get("type") not in JUDGEMENT_FIELDS:\n            continue\n')],
        T + "OneJoinOnePredicate.test_row_decision_is_a_judgement",
        T + "OneJoinOnePredicate.test_legacy_keyed_parent_ruling_is_found"),

    # =============================== AC7-AC9 (part B) ===============================

    # AC7: list_rows.rows_pointing_at, called in process. Six of them pair with the green case
    # that a third agent's open row stays found; the viewer branches pair with each other.
    "finished-filter-dropped": (
        [("lib/list_rows.py",
          '                    if str(row.get("item_record") or "").strip() == record_uid\n'
          '                    and str(row.get("item_status") or "") not in FINISHED_STATUSES]\n',
          '                    if str(row.get("item_record") or "").strip() == record_uid]\n')],
        T + "RowsPointingAtARecord.test_finished_rows_are_excluded",
        T + "RowsPointingAtARecord.test_a_third_agents_open_row_stays_found"),
    "non-working-list-included": (
        # A substring kind check: the template's commented `# list_kind: working` line counts.
        [("lib/list_rows.py",
          '        if fields.get("type") != "list" or fields.get("list_kind") != "working":\n',
          '        if fields.get("type") != "list" or "list_kind: working" not in text:\n')],
        T + "RowsPointingAtARecord.test_only_working_lists_count",
        T + "RowsPointingAtARecord.test_a_third_agents_open_row_stays_found"),
    "none-equals-unavailable": (
        # The two outcomes collapse: a list that could not be read reads as none.
        [("lib/list_rows.py",
          '    elif result["unreadable_lists"]:\n        result["outcome"] = "unavailable"\n',
          '    elif False:\n        result["outcome"] = "unavailable"\n')],
        T + "RowsPointingAtARecord.test_none_and_unavailable_are_distinct",
        T + "RowsPointingAtARecord.test_a_third_agents_open_row_stays_found"),
    "unreadable-wrapper-skipped": (
        # The wrapper loop skips an OSError, as iter_list_wrappers does.
        [("lib/list_rows.py",
          '        except OSError as exc:\n'
          '            found.append({"path": path.relative_to(root).as_posix(),\n'
          '                          "error": f"{type(exc).__name__}: {exc}"})\n'
          '            continue\n',
          '        except OSError:\n'
          '            continue\n')],
        T + "RowsPointingAtARecord.test_none_and_unavailable_are_distinct",
        T + "RowsPointingAtARecord.test_a_third_agents_open_row_stays_found"),
    "wrappers-from-index": (
        # Wrapper paths from vault/00-index.jsonl, globbing only when it yields none, as
        # _working_candidates finds its candidates.
        [("lib/list_rows.py",
          '    found: list[dict] = []\n'
          '    for path in sorted(files.glob("*.md")) if files.is_dir() else []:\n',
          '    found: list[dict] = []\n'
          '    from_index = _index_list_wrappers(root)\n'
          '    for path in (sorted(from_index) if from_index else\n'
          '                 sorted(files.glob("*.md")) if files.is_dir() else []):\n')],
        T + "RowsPointingAtARecord.test_list_fetched_without_rebuild_is_read",
        T + "RowsPointingAtARecord.test_a_third_agents_open_row_stays_found"),
    "pointing-row-fields-trimmed": (
        # rows_pointing_at builds its own narrower row instead of the shared helper's entry.
        [("lib/list_rows.py",
          '            entry = _position_entry(root, list_uid, row, records=records, loaded=loaded,\n'
          '                                    changes=changes, inbox=inbox)\n',
          '            entry = {"item_id": row.get("item_id"), "item_text": row.get("item_text"),\n'
          '                     "item_why": row.get("item_why"), "item_record": record_uid,\n'
          '                     "provenance": provenance(row, changes)}\n')],
        T + "RowsPointingAtARecord.test_rows_are_position_entries_in_order",
        T + "RowsPointingAtARecord.test_a_third_agents_open_row_stays_found"),
    "unresolved-viewer-shows-rows": (
        # A visible that returns None is read as no viewer (hidden() reads the same cell).
        [("lib/list_rows.py",
          '    if visible is not None:\n        seen = visible([record_uid])\n',
          '    if visible is not None and visible([record_uid]) is None:\n'
          '        visible = None\n'
          '    if visible is not None:\n        seen = visible([record_uid])\n')],
        T + "RowsPointingAtARecord.test_unresolved_viewer_shows_nothing",
        T + "RowsPointingAtARecord.test_hidden_record_shows_nothing"),
    "hidden-record-shows-rows": (
        # rows_pointing_at never asks whether visible returns record_uid.
        [("lib/list_rows.py",
          '        if seen is None or record_uid not in set(seen):\n',
          '        if seen is None:\n')],
        T + "RowsPointingAtARecord.test_hidden_record_shows_nothing",
        T + "RowsPointingAtARecord.test_unresolved_viewer_shows_nothing"),
    "unreadable-lists-unfiltered": (
        # unreadable_lists and reason name every unreadable list, whatever the viewer sees:
        # an unreadable row file and an unreadable wrapper alike.
        [("lib/list_rows.py",
          '            if visible is None:   # given a viewer, an unreadable wrapper cannot be shown visible\n',
          '            if True:\n'),
         ("lib/list_rows.py",
          '            if not hidden_list:\n',
          '            if True:\n')],
        T + "RowsPointingAtARecord.test_hidden_unreadable_list_is_not_disclosed",
        T + "RowsPointingAtARecord.test_none_and_unavailable_are_distinct"),
    # AC8: both task-orient paths, as subprocesses; the withholding on BootFixture's policy.
    "packet-path-omits-block": (
        [("lib/orient_context.py",
          '            "activity": activity, "rows_pointing_at": rows_pointing,\n',
          '            "activity": activity,\n')],
        T + "BothOrientPaths.test_packet_carries_the_rows",
        T + "BothOrientPaths.test_text_path_carries_the_rows"),
    "packet-shows-denied-rows": (
        # The --packet path calls rows_pointing_at with no viewer.
        [("lib/orient_context.py",
          '        rows_pointing = (list_rows.rows_pointing_at(root, anchor, visible=visible_adapter(projection, viewer),\n'
          '                                                    indexed=candidates)\n',
          '        rows_pointing = (list_rows.rows_pointing_at(root, anchor)\n')],
        T + "PacketViewerScope.test_denied_list_is_withheld_and_counted",
        T + "TextPathViewerScope.test_text_path_withholds_denied_rows"),
    "basis-shown-past-hidden-source": (
        # The basis rule skipped: a row with a denied dependency keeps its basis fields.
        # (Re-aimed with ruling 1749, which split `outside` into sources a file carries.)
        [("lib/list_rows.py",
          '                if unindexed_sources or hidden(sources - outside):\n',
          '                if False:\n')],
        T + "PacketViewerScope.test_hidden_basis_source_withholds_the_basis",
        T + "PacketViewerScope.test_denied_list_is_withheld_and_counted"),
    "hidden-dependency-uid-shown": (
        # The row keeps item_depends_on when it names a denied uid.
        [("lib/list_rows.py",
          '                if deps and hidden(deps):\n                    entry.pop("item_depends_on", None)\n',
          '                if False:\n                    entry.pop("item_depends_on", None)\n')],
        T + "PacketViewerScope.test_hidden_basis_source_withholds_the_basis",
        T + "PacketViewerScope.test_denied_list_is_withheld_and_counted"),
    "unindexed-counted-as-withheld": (
        # rows_pointing_at ignores indexed: a list the index lacks reads as a denied one.
        [("lib/list_rows.py",
          '    indexed_set = None if indexed is None else set(indexed)\n',
          '    indexed_set = None\n')],
        T + "PacketViewerScope.test_list_missing_from_the_index_is_counted_apart",
        T + "PacketViewerScope.test_denied_list_is_withheld_and_counted"),
    "judgement-names-its-row": (
        # judgements() adds the row event's data.list and data.row to a folded decision's entry.
        [("lib/work_activity.py",
          '                     **{field: source.get(field) for field in fields}})\n',
          '                     **{field: source.get(field) for field in fields},\n'
          '                     **({"list": data.get("list"), "row": data.get("row")}\n'
          '                        if event_type == ROW_CHANGED else {})})\n')],
        T + "PacketViewerScope.test_row_event_names_no_hidden_list",
        T + "PacketViewerScope.test_denied_list_is_withheld_and_counted"),
    "text-path-shows-denied-rows": (
        # The text path calls rows_pointing_at with no viewer.
        [("tropo-orient.py",
          '    block = list_rows.rows_pointing_at(ROOT, task_uid,\n'
          '                                       visible=orient_context.visible_adapter(projection, viewer),\n'
          '                                       indexed=_index_uids())\n',
          '    block = list_rows.rows_pointing_at(ROOT, task_uid)\n')],
        T + "TextPathViewerScope.test_text_path_withholds_denied_rows",
        T + "PacketViewerScope.test_denied_list_is_withheld_and_counted"),
    # AC9: composed, in two clones. The gesture writes the row and no event (the first slice's
    # edit, on the ONE emit line, inside _send_change).
    "emit-removed": (
        [("tropo-list.py",
          '    event_uid, error = _emit_row_changed(actor, data)\n',
          '    event_uid, error = "unrecorded", ""\n')],
        T + "ComposedTwoClones.test_decision_reaches_the_other_clone",
        T + "ComposedTwoClones.test_ordinary_change_leaves_the_other_row_current"),

    # ======================= argus-a202's ruling 1749 (talos-t98) ========================
    "one-hop-unscoped": (           # the roster names a sibling --as may not see
        [("tropo-orient.py",
          '              "one_hop": _one_hop_roster(task_uid, governed_ranks,\n'
          '                                         visible=_viewer_visible(projection, viewer)),\n',
          '              "one_hop": _one_hop_roster(task_uid, governed_ranks),\n')],
        T + "TextPathViewerScope.test_a_denied_sibling_is_named_nowhere_in_one_hop",
        T + "TextPathViewerScope.test_text_path_withholds_denied_rows"),
    "keyword-recall-unscoped": (    # a keyword hit names a list --as may not see
        [("tropo-orient.py",
          '              "keyword_recall": _keyword_hits(task_uid, extra_terms, governed_ranks,\n'
          '                                              visible=_viewer_visible(projection, viewer)),\n',
          '              "keyword_recall": _keyword_hits(task_uid, extra_terms, governed_ranks),\n')],
        T + "TextPathViewerScope.test_a_denied_list_sharing_a_title_word_is_no_keyword_hit",
        T + "TextPathViewerScope.test_text_path_withholds_denied_rows"),
    "missing-source-reads-unindexed": (  # a uid no file carries withholds and asks for a rebuild
        [("lib/list_rows.py",
          "                unindexed_sources = {uid for uid in outside if records.path(uid) is not None}\n",
          "                unindexed_sources = outside\n")],
        T + "RowsPointingAtARecord.test_only_a_source_a_file_carries_is_withheld_for_the_index",
        T + "RowsPointingAtARecord.test_a_third_agents_open_row_stays_found"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(TOOLS.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    # The two-clone fixture copies the shipped work-view definition from vault/files.
    (tools.parent / "files").mkdir(parents=True, exist_ok=True)
    definition = "work-view-the-shipped-definition-f015f8a74a55.md"
    shutil.copy2(TOOLS.parent / "files" / definition, tools.parent / "files" / definition)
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
    edits = MUTATIONS[name][0]
    originals: dict = {}
    for rel, old, new in edits:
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
    with tempfile.TemporaryDirectory(prefix="mutate-f0151830c105-") as tmp:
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
    with tempfile.TemporaryDirectory(prefix="mutate-f0151830c105-") as tmp:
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
            print(f"{name:40} {test.rsplit('.', 2)[-2]}.{test.rsplit('.', 1)[-1]}")
        return 0
    if args.all:
        return every()
    if args.mutation and args.test:
        return one(args.mutation, args.test)
    parser.error("give --all, --list, or --mutation NAME --test tests.MODULE.CLASS.METHOD")


if __name__ == "__main__":
    sys.exit(main())
