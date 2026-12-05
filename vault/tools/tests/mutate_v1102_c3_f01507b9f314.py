#!/usr/bin/env python3
"""v1.102 C3 (f01507b9f314, test-spec f015dcc2cb2e): the mutation harness, shipped with the tests.

Each of the 122 named mutations puts back one regression the test-spec names, in the built code:
recovery's own rows and caps, an attest that empties or copies its packet or rebuilds inside the
lock, a drain that hides or re-consumes messages, decisions read by headline, unbounded pipeline
claims, an incomplete or over-attested read list, `resume` where nothing is known, and handle
reading by tail, substring, content or clock. It stages a throwaway Studio root (vault/tools with
the whole tests tree, vault/capsules, .tropo/scripts and a STUDIO.md), applies ONE mutation there,
and runs ONE named test METHOD. The fixtures copy tools from the tree they are loaded from, so
every fixture Studio runs the mutated copy. The real tree is never edited; the child environment
is stripped of GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_v1102_c3_f01507b9f314.py --mutation NAME --test tests.test_v1102_c3_f01507b9f314.CLASS.METHOD
        runs the UNMUTATED method first and exits 2 unless it is green; then:
        exit 0: the method passed under the mutation (MISSED)
        exit 1: it failed BY ASSERTION (caught)
        exit 2: anything else: an error, a timeout, zero tests, an anchor not matching once
    python3 -B vault/tools/tests/mutate_v1102_c3_f01507b9f314.py --all
        for every mutation: its method and its pair green unmutated, then its method red BY
        ASSERTION and its pair still green; exit 0 only then.
    python3 -B vault/tools/tests/mutate_v1102_c3_f01507b9f314.py --list

A mutation is one or more edits, and EVERY edit's anchor must match exactly once. Three are two
edits because one edit alone changes nothing a reader can see: `rebuild-inside-lock` moves a call,
`count-failure-reads-quiet` covers the missing counter and the failed one, and `handle-escapes-root`
must also classify by the path's tail, since the reader's path rule already refuses what leaves the
root. It speaks tropo-verify's control protocol: `CONTROL APPLIED:` once its edits are in,
`CONTROL DID NOT APPLY:` when an anchor misses, `CONTROL REFUSED:` when the unmutated method is not
green, and it prints the child runner's own `Ran N` and verdict lines so the count is the runner's.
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
T = "tests.test_v1102_c3_f01507b9f314."
P1, P2, P3, P4 = (T + c + "." for c in ("RecoveryReadsThePosition", "AttestKeepsThePosition",
                                        "EveryMessageShown", "DecisionsWithText"))
P5, P6, P7, P8 = (T + c + "." for c in ("BoundedPipelineClaims", "ReadListComplete",
                                        "UnknownIsUnknown", "OperationHandles"))
CC, PS, OH = "tropo-compact-continue.py", "tropo-precompact-snapshot.py", "lib/operation_handles.py"

#: Moved by f0155821f22d: the call now also passes the recent-first window (three lines, the first a comment). The mutants below replace the
#: whole of it, so each still swaps the adapter for its regression.
_OPEN_POSITION = ("        # f0155821f22d: the rows this generation and its predecessor wrote come first, so a long list's cap cannot cut them.\n"
                  "        result = list_rows.open_position(Path(root), slug, cap=WORKING_POSITION_CAP,\n"
                  "                                         recent_since=list_rows.recent_window_start(Path(root), slug))\n")
_REBUILT = ('        (packet.working_position, packet.recent_commits, packet.git["commits"],\n'
            '         packet.snapshot_state, packet.pointers) = rebuilt\n')
_BODY = "    return renderer(data)\n"   # event_text's renderer, loaded under a guard (sa.skeptic 227)
_REFERENCES = ('    item["references"] = [{"uid": uid, "join": join}\n'
               '                          for uid, join in event_types.references(event).items()]\n')
_ATTEMPT_BRANCH = ('    if attempt.get("present"):\n        record = attempt.get("record") or {}\n'
                   '        beside = (')
_PARTS = "    parts = PurePosixPath(str(path)).parts\n"
_DONE_CHECK = '    if last_status and last_status[1].startswith("[DONE]"):\n'
# clear_after_print's two writes, in the order ruling 1 fixes: the move, then the spool's rewrite.
_MOVE = ('        if moved:\n'
         '            with withheld_path(root, activation).open("a", encoding="utf-8") as handle:\n'
         '                handle.write("\\n".join(moved) + "\\n")\n')
_REWRITE = ('        if kept:\n'
            '            targets.atomic_write(path, "\\n".join(kept) + "\\n")\n'
            '        else:\n'
            '            delete_spool(root, activation)\n')

# name -> ([(file under vault/tools, anchor, replacement), ...], the method it must turn red, its pair)
MUTATIONS: dict = {
    # ---- AC1: recovery reads the position boot reads -----------------------------------------
    "adapter-bypassed": ([(CC, _OPEN_POSITION,
        '        result = list_rows.working_list(Path(root), slug)\n'
        '        if result.get("outcome") == "found":\n'
        '            _open = [r for r in result["rows"] if str(r.get("item_status") or "") not in {"done", "dropped"}]\n'
        '            result = {**result, "rows": list_rows.order_rows(_open, "item_rank")[:WORKING_POSITION_CAP],\n'
        '                      "open_count": len(_open), "omitted": max(len(_open) - WORKING_POSITION_CAP, 0)}\n')],
        P1 + "test_boot_and_recovery_agree", P1 + "test_working_list_outcomes_read_differently"),
    "tail-preview": ([(CC, '        for item in items:\n            rec = f" [{item[\'item_record\']}]" if item.get("item_record") else ""\n',
                       '        for item in items[-6:]:\n            rec = f" [{item[\'item_record\']}]" if item.get("item_record") else ""\n')],
        P1 + "test_report_leads_with_the_top_rows", P1 + "test_boot_and_recovery_agree"),
    "unreadable-reads-absent": ([(CC, '            "status": "unavailable", "outcome": "unreadable",\n',
                                  '            "status": "unavailable", "outcome": "absent",\n')],
        P1 + "test_working_list_outcomes_read_differently", P1 + "test_boot_and_recovery_agree"),
    "row-fields-not-rendered": ([(CC,
        '            provenance = item.get("provenance") or {}\n'
        '            lines.append(f"                   basis {item.get(\'basis_state\')}; provenance "\n'
        '                         f"{provenance.get(\'state\') if isinstance(provenance, dict) else provenance}")\n'
        '            if item.get("item_note"):\n'
        '                lines.append(f"                   note: {item[\'item_note\']}")\n'
        '            if item.get("item_evidence"):\n'
        '                lines.append(f"                   evidence: {item[\'item_evidence\']}")\n', "")],
        P1 + "test_report_leads_with_the_top_rows", P1 + "test_boot_and_recovery_agree"),
    "cut-count-dropped": ([(CC,
        '                 f"(boot\'s WORKING_POSITION_CAP), {todo.get(\'cut\', 0)} of "\n'
        '                 f"{todo.get(\'open_count\')} open row(s) cut"]\n',
        '                 f"(boot\'s WORKING_POSITION_CAP)"]\n')],
        P1 + "test_report_leads_with_the_top_rows", P1 + "test_boot_and_recovery_agree"),
    "private-finished-set": ([(CC, _OPEN_POSITION,
        '        _found = list_rows.working_list(Path(root), slug)\n'
        '        result = {"outcome": _found["outcome"], "uid": _found.get("uid"), "rows": [], "open_count": 0,\n'
        '                  "omitted": 0, **({"reason": _found["reason"]} if _found.get("reason") else {})}\n'
        '        if _found["outcome"] == "found":\n'
        '            _open = list_rows.order_rows([r for r in _found["rows"]\n'
        '                                          if str(r.get("item_status") or "") not in {"done", "dropped"}], "item_rank")\n'
        '            _shown = _open[:WORKING_POSITION_CAP]\n'
        '            result.update(open_count=len(_open), omitted=len(_open) - len(_shown))\n'
        '            _records, _inbox = list_rows._Records(Path(root)), list_rows.inbox_project_uid(Path(root))\n'
        '            _loaded, _changes = list_rows.load_judgments(Path(root)), list_rows.load_row_changes(Path(root))\n'
        '            result["rows"] = [list_rows._position_entry(Path(root), _found["uid"], r, records=_records,\n'
        '                              loaded=_loaded, changes=_changes, inbox=_inbox) for r in _shown]\n')],
        P1 + "test_finished_statuses_come_from_list_rows", P1 + "test_boot_and_recovery_agree"),
    "second-cap": ([(CC, _OPEN_POSITION,
        "        result = list_rows.open_position(Path(root), slug, cap=25)\n")],
        P1 + "test_boot_and_recovery_agree", P1 + "test_working_list_outcomes_read_differently"),

    # ---- AC2: the attested packet keeps the position -----------------------------------------
    "attest-empties-packet": ([(CC, _REBUILT, "        pass\n")],
        P2 + "test_attested_packet_has_the_position", P3 + "test_attest_consumes_nothing"),
    "attest-copies-first-packet": ([(CC, _REBUILT,
        '        _first = json.loads((root / activation["path"] / "continuation" / RECOVERY_PACKET_FIRST)\n'
        '                            .read_text(encoding="utf-8"))\n'
        '        packet.working_position = _first.get("working_position") or {}\n'
        '        packet.recent_commits = _first.get("recent_commits") or []\n'
        '        packet.snapshot_state = _first.get("snapshot_state") or {}\n'
        '        packet.pointers = _first.get("pointers") or {}\n')],
        P2 + "test_second_compaction_keeps_the_current_position", P2 + "test_attested_packet_has_the_position"),
    "rebuild-inside-lock": ([
        (CC, "    rebuilt = rebuild_position(root, slug, identity, generation)\n", "    rebuilt = None\n"),
        (CC, '        accounted = packet.events.pop("accounted", [])\n',   # re-aimed: the call is two lines now
         '        accounted = packet.events.pop("accounted", [])\n'
         "        rebuilt = rebuild_position(root, slug, identity, generation)\n")],
        P2 + "test_rebuild_runs_outside_the_lifecycle_lock", P2 + "test_attested_packet_has_the_position"),

    # ---- AC3: every drained message is shown -----------------------------------------------
    "attest-drains-again": ([(CC, "    arrivals = arrivals_since(root, slug)\n",
        "    arrivals = arrivals_since(root, slug)\n    drain_events(root, slug, local_only=False)\n")],
        P3 + "test_attest_consumes_nothing", P3 + "test_every_drained_event_is_printed"),
    "refusal-drops-drained": ([(CC, '        drained = getattr(exc, "drained_events", None)\n',
                                "        drained = None\n")],
        P3 + "test_refusal_prints_what_it_drained", P3 + "test_every_drained_event_is_printed"),
    "count-only-output": ([(CC,
        "    for event in drained:\n"
        "        lines.append(f\"  - {event.get('time')} from {event.get('from')} [{event.get('type')}] \"\n"
        "                     f\"{event.get('id')}\")\n"
        "        lines += _indented(event.get(\"text\") or \"(no text in any shared body field)\", \"      \")\n",
        '    lines.append(f"  ({len(drained)} new event(s))")\n')],
        P3 + "test_every_drained_event_is_printed", P3 + "test_seen_events_are_not_printed_as_new"),
    "failed-drain-reads-quiet": ([(CC, '    elif status == "ok":\n', "    elif True:\n")],
        P3 + "test_drain_outcomes_read_differently", P3 + "test_every_drained_event_is_printed"),
    "count-failure-reads-quiet": ([
        (CC, '        result.update(outcome="absent", why=f"{tool.name} not found; arrivals since are not known")\n',
         '        result.update(outcome="quiet", new=0, unanswered=0)\n'),
        (CC, "                         f\"{(proc.stderr or '').strip()[:200]}\")\n        return result\n",
         "                         f\"{(proc.stderr or '').strip()[:200]}\")\n"
         "        result.update(outcome=\"quiet\", new=0, unanswered=0)\n        return result\n")],
        P3 + "test_attest_sources_read_differently", P3 + "test_attest_consumes_nothing"),
    "refusal-print-journal-only": ([(CC,   # re-aimed at the interrupt-window cure's refusal branch
        '        exc.drained_events = bounded["printed"]\n',
        '        if "journal" in str(exc):\n            exc.drained_events = bounded["printed"]\n')],
        P3 + "test_refusal_prints_what_it_drained", P3 + "test_every_drained_event_is_printed"),
    "refusal-breaks-json": ([(CC, '            refusal = {"status": "refused", "reason": str(exc)}\n',
        '            print_drained(drained or [], sys.stdout)\n'
        '            refusal = {"status": "refused", "reason": str(exc)}\n')],
        P3 + "test_refusal_output_keeps_its_shape", P3 + "test_every_drained_event_is_printed"),
    "journal-cleared-before-print": ([(CC,   # re-aimed at the bounded amendment's clear list
        "            packet.accounted_to_clear = list(accounted)\n",
        "            clear_journal(root, slug, generation, activation)\n"
        "            delete_spool(root, activation)\n")],
        P3 + "test_journal_cleared_only_after_print", P3 + "test_attest_consumes_nothing"),
    "attest-packet-drops-spool": ([(CC, '        "drained_events": bounded["printed"],\n',   # re-aimed
                                    '        "drained_events": [],\n')],
        P3 + "test_second_compaction_attest_keeps_its_spool", P3 + "test_every_drained_event_is_printed"),
    "drained-text-truncated": ([(CC, _BODY,
        "    return renderer(data)[:120]\n")],
        P3 + "test_drained_text_is_printed_in_full", P3 + "test_every_drained_event_is_printed"),
    "prints-seen-as-new": ([(CC,
        '    new_events = [e for e in raw.get("new_events") or [] if isinstance(e, dict)]\n',
        '    new_events = [e for e in (raw.get("new_events") or []) + (raw.get("unanswered_reply_required") or [])\n'
        '                  if isinstance(e, dict)]\n')],
        P3 + "test_seen_events_are_not_printed_as_new", P3 + "test_every_drained_event_is_printed"),
    "body-fields-copied": ([(CC, _BODY,
        '    return next((str(data[f]) for f in ("headline", "subject_text", "body", "text", "summary")\n'
        '                 if data.get(f)), "")\n')],
        P3 + "test_body_fields_are_imported", P3 + "test_every_drained_event_is_printed"),
    "attest-debts-zero": ([(CC,
        '        "unanswered_reply_required": (arrivals["unanswered"] if counted\n'
        '                                      else continued.get("unanswered_reply_required") or 0),\n',
        '        "unanswered_reply_required": 0,\n')],
        P3 + "test_attest_broadcast_carries_the_debts", P3 + "test_attest_consumes_nothing"),
    "spool-overwritten-by-empty-drain": ([(CC, '    with path.open("a", encoding="utf-8") as handle:\n',
                                           '    with path.open("w", encoding="utf-8") as handle:\n')],
        P3 + "test_second_continue_keeps_the_spool", P3 + "test_every_drained_event_is_printed"),
    "spool-deleted-while-journal-kept": ([(CC,   # re-aimed at the renamed clear guard
        '    if getattr(packet, "accounted_to_clear", None) is not None:\n',
        '    if packet.status == "attested-degraded":\n        delete_spool(root, packet.activation_run)\n'
        '    if getattr(packet, "accounted_to_clear", None) is not None:\n')],
        P3 + "test_spool_outlives_a_degraded_attest", P3 + "test_journal_cleared_only_after_print"),
    # ---- AC3's bounded amendment (argus-a204 on Mike's word, 2026-09-28) ------------------
    "print-all-drained": ([(CC,   # the build at 0f71b3805: every drained event printed; re-aimed
        "    printed = timed[:room] + untimed[:DRAINED_PRINT_CAP]\n"
        "    overflow = timed[room:] + untimed[DRAINED_PRINT_CAP:]\n",
        "    printed, overflow = eligible + history, []\n    history = []\n")],
        P3 + "test_never_drained_clone_prints_this_generation",
        P3 + "test_line_appended_after_the_read_survives"),
    "withheld-unnamed": ([(CC,   # the floor and the cap, with no named lines
        '    for name, events in (("history", history), ("overflow", overflow)):\n',
        "    for name, events in ():\n")],
        P3 + "test_withheld_events_are_named", P3 + "test_line_appended_after_the_read_survives"),
    "no-born-floor": ([(CC,   # the cap alone
        "        elif born_at is not None and stamp < born_at:\n", "        elif False:\n")],
        P3 + "test_history_is_named_not_printed", P3 + "test_line_appended_after_the_read_survives"),
    "clear-printed-only": ([(CC,   # attest clears only what it printed: named history drips
        "            packet.accounted_to_clear = list(accounted)\n",
        '            packet.accounted_to_clear = [e.get("id") for e in packet.events.get("drained_events") or []]\n')],
        P3 + "test_second_attest_shows_no_history", P3 + "test_line_appended_after_the_read_survives"),
    # -- sa.skeptic 231, ruling 6: the NOTEs folded into the bounded round --------------------
    "json-refusal-drops-born": ([(CC,   # the --json refusal as built at 661225cf1
        '                refusal["drained_born_known"] = bounded.get("born_known")\n'
        '                refusal["drained_born"] = bounded.get("born_text")\n', "")],
        P3 + "test_json_refusal_says_whether_born_at_is_known", P3 + "test_refusal_output_keeps_its_shape"),
    "overflow-why-baked-at-import": ([(CC,   # the f-string, evaluated once at import
        '    "overflow": "this generation\'s events beyond the newest {cap}",\n',
        '    "overflow": f"this generation\'s events beyond the newest {DRAINED_PRINT_CAP}",\n')],
        P3 + "test_overflow_why_names_the_cap_in_force", P3 + "test_withheld_events_are_named"),
    "withheld-times-sorted-as-text": ([(CC,   # oldest/newest from the raw strings
        "        stamped = sorted((e for e in events if event_stamp(e) is not None), key=event_stamp)\n",
        '        stamped = sorted((e for e in events if e.get("time")), key=lambda e: str(e.get("time")))\n')],
        P3 + "test_withheld_times_are_read_not_sorted_as_text",
        P3 + "test_print_drained_history_is_newest_first_by_the_parsed_stamp"),
    "history-sorted-as-text": ([(CC,   # --print-drained history ordered by the raw string;
        # re-aimed at print_withheld's union sort (r1), which decides the printed order
        "    members.sort(key=lambda e: event_stamp(e) or floor, reverse=True)\n",
        '    members.sort(key=lambda e: str(e.get("time") or ""), reverse=True)\n')],
        P3 + "test_print_drained_history_is_newest_first_by_the_parsed_stamp",
        P3 + "test_withheld_times_are_read_not_sorted_as_text"),
    "undated-first-over-the-cap": ([(CC,   # the cap sliced from the front of dated + undated
        "    printed = timed[:room] + untimed[:DRAINED_PRINT_CAP]\n"
        "    overflow = timed[room:] + untimed[DRAINED_PRINT_CAP:]\n",
        "    printed, overflow = eligible[:DRAINED_PRINT_CAP], eligible[DRAINED_PRINT_CAP:]\n")],
        P3 + "test_undated_events_are_not_the_first_over_the_cap", P3 + "test_withheld_events_are_named"),
    "malformed-spool-hides-failed-drain": ([(CC,   # the drain note on the events outcome only
        '        if spool.get("drain_failed") and outcome != "drain-failed":\n',
        '        if outcome == "events" and spool.get("drain_failed"):\n')],
        P3 + "test_a_failed_drain_is_named_beside_a_malformed_spool",
        P3 + "test_a_failed_continue_drain_is_not_known_at_attest"),

    # ---- AC4: decisions carry their text ---------------------------------------------------
    "headline-only": ([(CC, '    item["references"] = [{"uid": uid, "join": join}\n',
        '    _data = event.get("data") if isinstance(event.get("data"), dict) else {}\n'
        '    item["text"] = str(_data.get("headline") or _data.get("subject") or "")\n'
        '    item["references"] = [{"uid": uid, "join": join}\n')],
        P4 + "test_decision_shows_call_and_reason", P4 + "test_row_gestures_do_not_crowd_out_decisions"),
    "row-changes-crowd-out": ([(CC,
        "    if not (event_type in messaging or judgment or event_type == TASK_CLOSED):\n        return None\n",
        "")],
        P4 + "test_row_gestures_do_not_crowd_out_decisions", P4 + "test_decision_shows_call_and_reason"),
    "empty-reads-read": ([(CC,
        '    if items and not any(str(item.get("text") or "").strip() for item in items):\n',
        "    if False:\n")],
        P4 + "test_all_empty_reads_unavailable", P4 + "test_decision_shows_call_and_reason"),
    "unreadable-stream-skipped": ([(CC,
        '                result["unreadable_streams"].append(\n'
        '                    {"stream": stream.relative_to(root).as_posix(),\n'
        '                     "error": f"{type(exc).__name__}: {exc}"[:200]})\n'
        '                continue\n',
        "                continue\n")],
        P4 + "test_decision_outcomes_read_differently", P4 + "test_decision_shows_call_and_reason"),
    "work-ref-reads-data-work": ([(CC, _REFERENCES,
        '    _work = (event.get("data") or {}).get("work") if isinstance(event.get("data"), dict) else None\n'
        '    item["references"] = [{"uid": _work, "join": "work-reference"}] if _work else []\n')],
        P4 + "test_work_reference_carries_its_join_kind", P4 + "test_decision_shows_call_and_reason"),
    "messages-means-sent-only": ([(CC, "        messaging = check_events_module(root).MESSAGING_TYPES\n",
                                   '        messaging = {"tropo.message.sent"}\n')],
        P4 + "test_decision_shows_call_and_reason", P4 + "test_row_gestures_do_not_crowd_out_decisions"),

    # ---- AC5: pipeline claims are bounded; commits claimed in the crew's form ------------------
    "no-born-at-floor": ([(PS,
        "        elif stamp < born_at:\n"
        "            bound = f\"acted before this generation's born_at ({born.get('born_at_text')})\"\n", "")],
        P5 + "test_predecessor_run_is_history", P5 + "test_pipeline_outcomes_read_differently"),
    "no-age-limit": ([(PS,
        "        elif age > PIPELINE_CURRENT_MAX_AGE_HOURS:\n"
        "            bound = f\"acted more than {PIPELINE_CURRENT_MAX_AGE_HOURS} h ago\"\n", "")],
        P5 + "test_old_run_in_this_generation_is_history", P5 + "test_pipeline_outcomes_read_differently"),
    "scan-failure-reads-none": ([(CC,
        '    if pipeline.get("outcome") == "unavailable" or pipeline.get("status") == "unavailable":\n'
        "        return f\"UNAVAILABLE, the scan did not run — {pipeline.get('why')}\"\n", "")],
        P5 + "test_pipeline_outcomes_read_differently", P5 + "test_predecessor_run_is_history"),
    "crew-subject-form-unread": ([(CC, '               (f"{slug} {generation}:", f"{slug}-{generation}:"))\n',
                                   '               (f"{slug}-{generation}:",))\n')],
        P5 + "test_commits_carry_author_and_claim_the_crew_form", P5 + "test_predecessor_run_is_history"),
    "resolved-means-found": ([(PS,
        '        result["note"] += (f"; {len(named)} run(s) name this agent and none is current: the "\n',
        '        result["resolved"] = True\n'
        '        result["note"] += (f"; {len(named)} run(s) name this agent and none is current: the "\n')],
        P5 + "test_resolved_means_a_current_run", P5 + "test_commits_carry_author_and_claim_the_crew_form"),
    "first-candidate-only": ([(PS,
        '        named.append({"run_dir": run_dir, "ts": last_match_ts, "stamp": stamp, "age": age,\n'
        '                      "bound": bound})\n',
        '        named.append({"run_dir": run_dir, "ts": last_match_ts, "stamp": stamp, "age": age,\n'
        '                      "bound": bound})\n        break\n')],
        P5 + "test_the_current_run_is_found_behind_a_newer_one", P5 + "test_pipeline_outcomes_read_differently"),
    "history-by-mtime": ([(PS, '        newest = max(named, key=lambda c: c["stamp"] or oldest)\n',
                           "        newest = named[0]\n")],
        P5 + "test_history_names_the_newest_action", P5 + "test_predecessor_run_is_history"),
    "snapshot-line-prints-raw": ([(CC, '            lines.append(f"  pipeline:      {pipeline_sentence(pipeline)}")\n',
                                   '            lines.append(f"  pipeline:      {json.dumps(pipeline)[:100]}")\n')],
        P5 + "test_predecessor_run_is_history", P5 + "test_old_run_in_this_generation_is_history"),
    "date-only-born-at-unbounded": ([(CC,
        '            return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc), True\n',
        "            return None, False\n")],
        P5 + "test_date_only_born_at_reads_as_start_of_day", P5 + "test_predecessor_run_is_history"),
    "missing-born-at-reads-current": ([(PS,
        "        if born_at is None:\n"
        "            bound = \"this generation's born_at is unknown, so no run reads current\"\n",
        "        if born_at is None:\n"
        "            bound = None if age is not None and age <= PIPELINE_CURRENT_MAX_AGE_HOURS else \"old\"\n")],
        P5 + "test_missing_born_at_never_reads_current", P5 + "test_old_run_in_this_generation_is_history"),
    "git-failure-reads-empty": ([(CC,
        '    if proc.returncode != 0:\n        inside = run(["git", "rev-parse", "--is-inside-work-tree"], root)\n',
        '    if proc.returncode != 0:\n        return [], {"state": "none", "why": "the log is empty"}\n')],
        P5 + "test_commit_outcomes_read_differently", P5 + "test_commits_carry_author_and_claim_the_crew_form"),

    # ---- AC6: the read list is complete and honest ------------------------------------------
    "studio-index-missing": ([(CC,
        '    read_list.append(\n        {\n            "path": studio_rel,\n            "role": "studio-index",\n'
        '            "why": "the studio memory index — crew-class pins every executive shares "\n'
        '                   "(attested with drift: a crewmate\'s write after attest makes it outstanding)",\n'
        '        }\n    )\n', "")],
        P6 + "test_studio_memory_is_read", P6 + "test_letter_is_optional_at_recovery"),
    "letter-required-at-recovery": ([(CC, '                "optional": True,\n                "attest": False,\n', "")],
        P6 + "test_letter_is_optional_at_recovery", P6 + "test_studio_memory_is_read"),
    "trail-ignores-born-at": ([
        (CC, '            if str(line["generation"]).upper() == gen.upper():\n', "            if True:\n"),
        (CC, "        placed = _since_born(stamp_text, born)\n", "        placed = True\n")],
        P6 + "test_session_trail_since_born_at", P6 + "test_studio_memory_is_read"),
    "unreadable-source-reads-absent": ([(CC,
        '    if not path.exists():\n        return "absent", "source file is absent; it cannot be read or attested"\n',
        '    if not path.is_file():\n        return "absent", "source file is absent; it cannot be read or attested"\n')],
        P6 + "test_memory_sources_read_differently", P6 + "test_session_trail_since_born_at"),
    "trail-attested": ([(CC, '    entry = {"path": rel, "role": "trail", "attest": False, "outcome": "absent",\n',
                         '    entry = {"path": rel, "role": "trail", "outcome": "absent",\n')],
        P6 + "test_trail_is_shown_not_attested", P6 + "test_letter_is_optional_at_recovery"),
    "studio-index-drift-silent": ([(CC,
        "            continue  # absent, optional or shown-only: no attestation duty (the one rule)\n",
        "            continue  # absent, optional or shown-only: no attestation duty (the one rule)\n"
        '        if item.get("role") == "studio-index":\n            continue\n')],
        P6 + "test_studio_index_drift_is_named", P6 + "test_studio_memory_is_read"),
    "trail-date-only-by-day": ([(CC, '        if line.get("generation") not in (None, ""):\n', "        if False:\n")],
        P6 + "test_trail_selects_by_generation", P6 + "test_session_trail_since_born_at"),
    "trail-unbounded-merged": ([(CC, "        elif placed is None:\n            unplaced.append(shown)\n",
                                 "        elif placed is None:\n            selected.append(shown)\n")],
        P6 + "test_trail_names_lines_it_cannot_bound", P6 + "test_session_trail_since_born_at"),

    # ---- AC7: recovery says unknown when it cannot know --------------------------------------
    "unknown-reads-resume": ([(CC,
        '        "kind": "unknown",\n        "why": "neither a precompact snapshot nor an attempt record was found"\n',
        '        "kind": "resume",\n        "why": "neither a precompact snapshot nor an attempt record was found"\n')],
        P7 + "test_no_evidence_reads_unknown", P7 + "test_evidence_still_decides"),
    "unknown-always": ([(CC, '    data = (snapshot.get("data") or {}) if snapshot.get("present") else {}\n',
        '    if not attempt.get("present"):\n'
        '        return {"kind": "unknown", "why": "neither a precompact snapshot nor an attempt record was found",\n'
        '                "evidence": None}\n'
        '    data = (snapshot.get("data") or {}) if snapshot.get("present") else {}\n')],
        P7 + "test_evidence_still_decides", P7 + "test_no_evidence_reads_unknown"),
    "attempt-reads-resume": ([(CC, _ATTEMPT_BRANCH,
        '    if attempt.get("present") and not snapshot.get("present"):\n'
        '        return {"kind": "resume", "why": "no precompact snapshot on disk", "evidence": None}\n'
        + _ATTEMPT_BRANCH)],
        P7 + "test_evidence_still_decides", P7 + "test_no_evidence_reads_unknown"),
    "attempt-read-only-without-snapshot": ([(CC, _ATTEMPT_BRANCH,
        _ATTEMPT_BRANCH.replace('if attempt.get("present"):',
                                'if attempt.get("present") and not snapshot.get("present"):'))],
        P7 + "test_evidence_still_decides", P7 + "test_attempt_record_reaches_the_broadcast"),
    "attempt-not-wired-to-broadcast": ([(CC,
        "    kind = continuation_kind(packet.snapshot or {}, attempt, packet.continuation_uid)\n",
        "    kind = continuation_kind(packet.snapshot or {}, {}, packet.continuation_uid)\n")],
        P7 + "test_attempt_record_reaches_the_broadcast", P7 + "test_no_evidence_reads_unknown"),

    # ---- AC8: running operations are read from their handles --------------------------------
    "tail-scan-only": ([(OH, '        text = target.read_text(encoding="utf-8", errors="replace")\n',
                         '        text = target.read_text(encoding="utf-8", errors="replace")[-400:]\n')],
        P8 + "test_mid_file_shutdown_is_finished", P8 + "test_response_line_is_not_a_shutdown"),
    "substring-shutdown": ([(OH, "        elif line.startswith(SHUTDOWN):\n", "        elif SHUTDOWN in line:\n")],
        P8 + "test_response_line_is_not_a_shutdown", P8 + "test_mid_file_shutdown_is_finished"),
    "any-done-finishes": ([(OH, _DONE_CHECK,
        '    if any(line.startswith("[DONE]") for line in text.splitlines()):\n')],
        P8 + "test_the_last_status_line_decides", P8 + "test_mid_file_shutdown_is_finished"),
    "run-exists-reads-finished": ([(OH, "    return _result(OPEN, BOOT_RUN, _cite(handle, last) if last\n",
                                    "    return _result(FINISHED, BOOT_RUN, _cite(handle, last) if last\n")],
        P8 + "test_a_boot_run_is_read_to_completion", P8 + "test_other_formats_are_unrecognised_never_guessed"),
    "any-jsonl-is-a-boot-run": ([(OH, _PARTS,
        _PARTS + '    if parts and parts[-1] == "run.jsonl":\n        return BOOT_RUN\n')],
        P8 + "test_other_formats_are_unrecognised_never_guessed", P8 + "test_a_boot_run_is_read_to_completion"),
    "absent-reads-open": ([(OH, '        return _result(ABSENT, SA_RECORD, f"{handle}: no such record")\n',
                            '        return _result(OPEN, SA_RECORD, f"{handle}: no such record")\n')],
        P8 + "test_a_missing_or_unreadable_handle_is_never_finished", P8 + "test_mid_file_shutdown_is_finished"),
    "handle-state-not-rendered": ([(CC,
        '            if item.get("item_handle"):\n'
        "                lines.append(f\"                   handle {item['item_handle']}: \"\n"
        "                             f\"{item.get('handle_sentence')}\")\n",
        '            if item.get("item_handle"):\n                pass\n')],
        P8 + "test_recovery_prints_each_handle_state_distinctly", P8 + "test_mid_file_shutdown_is_finished"),
    "shutdown-hides-failure": ([(OH, _DONE_CHECK,
        '    if last_shutdown and not (last_status and last_status[1].startswith("[DONE]")):\n'
        "        return _result(FINISHED, SA_RECORD, _cite(handle, last_shutdown))\n" + _DONE_CHECK)],
        P8 + "test_failure_then_shutdown_reads_failed", P8 + "test_mid_file_shutdown_is_finished"),
    "substring-done": ([
        (OH, "        if line.startswith(TASK_STATUS_MARKERS):\n",
         '        if line.startswith(TASK_STATUS_MARKERS) or "[DONE]" in line:\n'),
        (OH, _DONE_CHECK, '    if last_status and "[DONE]" in last_status[1]:\n')],
        P8 + "test_response_naming_done_is_not_done", P8 + "test_response_line_is_not_a_shutdown"),
    "any-md-with-markers-is-a-record": ([(OH, _PARTS,
        _PARTS + '    if parts and parts[-1].endswith(".md"):\n        return SA_RECORD\n')],
        P8 + "test_other_formats_are_unrecognised_never_guessed", P8 + "test_mid_file_shutdown_is_finished"),
    "milestone-shape-is-a-boot-run": ([(OH, "    fmt = classify(pure)\n",
        "    fmt = classify(pure)\n"
        '    _journal = Path(root) / pure if pure.name == "run.jsonl" else Path(root) / pure / "run.jsonl"\n'
        "    if fmt is None and _journal.is_file() and '\"run_created\"' in _journal.read_text() \\\n"
        "            and '\"milestone_fired\"' in _journal.read_text():\n"
        "        fmt = BOOT_RUN\n")],
        P8 + "test_other_formats_are_unrecognised_never_guessed", P8 + "test_a_boot_run_is_read_to_completion"),
    "stale-reads-finished": ([(OH, "    target = Path(root) / pure\n",
        "    target = Path(root) / pure\n    import time as _time\n"
        '    _journal = target if target.is_file() else target / "run.jsonl"\n'
        "    if _journal.is_file() and _time.time() - _journal.stat().st_mtime > 3 * 86400:\n"
        '        return _result(FINISHED, fmt, f"{handle}: idle past the threshold")\n')],
        P8 + "test_a_quiet_handle_stays_open", P8 + "test_mid_file_shutdown_is_finished"),
    "handle-escapes-root": ([
        (OH, '    if pure.is_absolute() or ".." in pure.parts or handle.startswith("~"):\n', "    if False:\n"),
        (OH, _PARTS, "    parts = PurePosixPath(str(path)).parts[-5:]\n")],
        P8 + "test_handles_resolve_under_the_root", P8 + "test_mid_file_shutdown_is_finished"),
    "run-status-text-match": ([(OH, '            if row.get("run_status") == "complete":\n',
                                "            if '\"run_status\": \"complete\"' in line:\n")],
        P8 + "test_a_compact_complete_row_reads_finished", P8 + "test_a_boot_run_is_read_to_completion"),
    "shutdown-without-done-finishes": ([(OH,
        "        return _result(CLOSED_WITHOUT_DONE, SA_RECORD, _cite(handle, last_shutdown))\n",
        "        return _result(FINISHED, SA_RECORD, _cite(handle, last_shutdown))\n")],
        P8 + "test_shutdown_without_done_is_not_finished", P8 + "test_failure_then_shutdown_reads_failed"),
    "no-handle-unlabelled": ([(CC,
        '    elif str(row.get("item_status") or "") == "waiting":\n'
        "        entry[\"handle_sentence\"] = operation_handles.NO_HANDLE\n", "")],
        P8 + "test_a_waiting_row_without_a_handle_says_so", P8 + "test_recovery_prints_each_handle_state_distinctly"),

    # -- sa.skeptic 227 (talos-t99): the attest surface's three findings and its hollow tests --
    "failed-drain-reads-empty": ([(CC,
        '        if spool["outcome"] == "none":\n            spool.update(outcome="drain-failed", why=drain_failed)\n',
        "")],
        P3 + "test_a_failed_continue_drain_is_not_known_at_attest", P3 + "test_attest_sources_read_differently"),
    "journal-drops-drain-error": ([(CC,
        '            "state", "drain_status", "error", "new_events", "unanswered_reply_required", "debts", "debt_senders")}\n',
        '            "state", "drain_status", "new_events", "unanswered_reply_required", "debts", "debt_senders")}\n')],
        P3 + "test_a_failed_continue_drain_is_not_known_at_attest", P3 + "test_attest_broadcast_carries_the_debts"),
    "torn-line-hides-the-rest": ([(CC,
        '            result["bad_lines"].append(f"{rel}:{number} does not parse ({exc})")\n            continue\n',
        '            result.update(outcome="malformed", why=f"{rel}:{number} does not parse ({exc})")\n'
        '            return result\n')],
        P3 + "test_a_torn_spool_line_hides_no_event_and_is_kept", P3 + "test_attest_sources_read_differently"),
    "keep-branch-clears-all": ([(CC, "        if kept:\n", "        if False:\n")],
        P3 + "test_a_torn_spool_line_hides_no_event_and_is_kept", P3 + "test_journal_cleared_only_after_print"),
    "renderer-load-unguarded": ([(CC,
        "    except Exception as exc:  # noqa: BLE001 - a missing renderer must not lose a drained message\n",
        "    except ZeroDivisionError as exc:  # noqa: BLE001\n")],
        P3 + "test_attest_shows_a_drained_event_when_check_events_will_not_load",
        P3 + "test_every_drained_event_is_printed"),
    "systemexit-escapes-the-loader": ([(CC,
        "        except BaseException as exc:  # noqa: BLE001 - a SystemExit at import too\n",
        "        except Exception as exc:  # noqa: BLE001\n")],
        P3 + "test_attest_shows_a_drained_event_when_check_events_will_not_load",
        P3 + "test_every_drained_event_is_printed"),
    "debts-source-unnamed": ([(CC,
        '        "unanswered_source": "count-only (live)" if counted else "the continue drain (journal)",\n',
        '        "unanswered_source": "count-only (live)",\n')],
        P3 + "test_debts_fall_back_to_the_journal_and_say_so", P3 + "test_attest_broadcast_carries_the_debts"),
    "drained-time-dropped": ([(CC,
        "        lines.append(f\"  - {event.get('time')} from {event.get('from')} [{event.get('type')}] \"\n",
        "        lines.append(f\"  - from {event.get('from')} [{event.get('type')}] \"\n")],
        P3 + "test_every_drained_event_is_printed", P3 + "test_drained_text_is_printed_in_full"),

    # -- sa.skeptic 231 (argus-a204 ruling 1, and ruling 6's --print-drained): named stays printable --
    "print-drained-spool-only": ([(CC,   # the command at 2b51a13b3: it reads the spool alone
        "    moved = read_withheld(root, activation, name)\n",
        '    moved = {"path": "(not read)", "exists": False, "events": [], "bad_lines": []}\n')],
        P3 + "test_the_attest_report_command_prints_what_it_named", P3 + "test_withheld_events_are_named"),
    "clear-drops-named": ([(CC, "        if moved:\n", "        if False:\n")],   # the clear at 2b51a13b3
        P3 + "test_the_attest_report_command_prints_what_it_named",
        P3 + "test_second_attest_shows_no_history"),
    "move-unsaid-on-the-line": ([(CC,
        "                     f\"{group['oldest']}, newest {group['newest']}; all in {group['spool']} (an \"\n"
        "                     f\"attested attest moves them to {WITHHELD_NAME} beside it); \"\n",
        "                     f\"{group['oldest']}, newest {group['newest']}; all in {group['spool']}; \"\n")],
        P3 + "test_the_attest_report_command_prints_what_it_named", P3 + "test_withheld_events_are_named"),
    "print-drained-ignores-json": ([(CC, '    if as_json:\n        print(json.dumps({"class": name, "count": len(members), "why": withheld_why(name),\n',
                                       '    if False:\n        print(json.dumps({"class": name, "count": len(members), "why": withheld_why(name),\n')],
        P3 + "test_print_drained_honours_json", P3 + "test_withheld_events_are_named"),

    # -- sa.skeptic 231 (argus-a204), ruling 3: each amended clause of AC3 with a control -----
    "refusal-json-drops-withheld": ([(CC,
        '                refusal["drained_withheld"] = bounded.get("withheld") or []\n', "")],
        P3 + "test_json_refusal_names_the_withheld", P3 + "test_refusal_output_keeps_its_shape"),
    "refusal-stderr-unbounded": ([(CC,
        "                print_drained(drained, sys.stderr, bounded)\n",
        "                print_drained(drained, sys.stderr)\n")],
        P3 + "test_stderr_refusal_names_the_withheld", P3 + "test_refusal_output_keeps_its_shape"),
    "escaping-error-unbounded": ([(CC,   # re-aimed at _print_on_escape (argus-a204's 1915 cure)
        '        print_drained(bounded["printed"], sys.stderr, bounded)\n        return\n',
        '        print_drained(bounded["printed"], sys.stderr)\n        return\n')],
        P3 + "test_escaping_error_prints_by_the_rule", P3 + "test_refusal_prints_what_it_drained"),
    "nothing-withheld-unsaid": ([(CC,
        '        lines.append("  withheld:    none: every drained event is printed above")\n',
        "        pass\n")],
        P3 + "test_nothing_withheld_says_so", P3 + "test_history_is_named_not_printed"),
    "born-unknown-unsaid": ([(CC, '    if not bounded.get("born_known"):\n', "    if False:\n")],
        P3 + "test_unknown_born_at_prints_every_event_and_says_so", P3 + "test_history_is_named_not_printed"),
    "date-only-born-unknown-in-drain": ([(CC,
        '    born_at = born.get("born_at") if born.get("known") else None\n',
        '    born_at = born.get("born_at") if born.get("known") and not born.get("date_only") else None\n')],
        P3 + "test_date_only_born_row_bounds_the_drain_at_start_of_day",
        P3 + "test_history_is_named_not_printed"),
    "undated-dropped": ([(CC, "            undated.append(entry)\n", "            pass\n")],
        P3 + "test_undated_event_is_printed_never_hidden", P3 + "test_every_drained_event_is_printed"),

    # -- sa.skeptic 231 (argus-a204), ruling 2: the append and the clear share spool.lock -----
    # (design A with the graft ruled in sa.skeptic 235: the spool's own lock, file IO only)
    "append-takes-no-lock": ([(CC,   # the build at 2b51a13b3: append_spool took no lock
        "    lock, unlocked = acquire_spool_lock(root, activation, wait=SPOOL_LOCK_WAIT)\n",
        '    lock, unlocked = None, ""\n')],
        P3 + "test_line_appended_during_the_clear_survives",
        P3 + "test_line_appended_after_the_read_survives"),
    "unlocked-append-dropped": ([(CC,   # a lock not had in time costs the lines, not the lock
        "    lock, unlocked = acquire_spool_lock(root, activation, wait=SPOOL_LOCK_WAIT)\n",
        "    lock, unlocked = acquire_spool_lock(root, activation, wait=SPOOL_LOCK_WAIT)\n"
        "    if unlocked:\n        return spool_path(root, activation), unlocked\n")],
        P3 + "test_append_past_the_lock_wait_still_appends", P3 + "test_second_continue_keeps_the_spool"),
    "unlocked-append-unreported": ([(CC, "    return path, unlocked\n", '    return path, ""\n')],
        P3 + "test_an_unlocked_append_says_so", P3 + "test_every_drained_event_is_printed"),
    "spool-lock-kept": ([(CC,   # the append's lock never let go: kept alive past the return
        "        release_spool_lock(lock)\n",
        '        globals().setdefault("_SPOOL_LOCKS_KEPT", []).append(lock)\n')],
        P3 + "test_the_append_lets_go_of_the_spool_lock",
        P3 + "test_append_past_the_lock_wait_still_appends"),
    "clear-spool-lock-spans-the-journal-clear": ([(CC,   # the lock taken before the journal clear
        "        clear_journal(root, packet.agent, packet.generation, activation)\n"
        "        path = spool_path(root, activation)\n"
        "        # spool.lock around the spool's IO only (ruling 2): from here to the replace or unlink.\n"
        "        spool_lock, unlocked = acquire_spool_lock(root, activation, wait=SPOOL_LOCK_WAIT)\n",
        "        spool_lock, unlocked = acquire_spool_lock(root, activation, wait=SPOOL_LOCK_WAIT)\n"
        "        clear_journal(root, packet.agent, packet.generation, activation)\n"
        "        path = spool_path(root, activation)\n")],
        P3 + "test_the_spool_lock_is_held_around_the_spool_io_only",
        P3 + "test_line_appended_during_the_clear_survives"),
    "spool-lock-is-recovery-lock": ([(CC,   # design A without the graft: the append and the
        'SPOOL_LOCK_NAME = "spool.lock"\n',   # clear's spool IO wait on the lock attest holds
        'SPOOL_LOCK_NAME = "recovery.lock"\n')],   # across the emit, a continue across its build
        P3 + "test_the_spool_lock_is_held_around_the_spool_io_only",
        P3 + "test_every_drained_event_is_printed"),
    "clear-goes-on-without-the-lock": ([(CC,   # a clear that timed out rewrites the spool anyway
        "        if unlocked:   # the whole spool stays for the next attest: a repeat, never a loss\n",
        "        if False:\n")],
        P3 + "test_a_clear_without_the_spool_lock_keeps_the_spool",
        P3 + "test_line_appended_during_the_clear_survives"),

    # -- sa.skeptic 235's review of the round (c2-c10), folded by talos-t101: each a realistic ----
    # regression that kept every method green at 5ae6e5ac0
    "clear-moves-after-rewrite": ([(CC, _MOVE + _REWRITE, _REWRITE + _MOVE)],   # c2
        P3 + "test_a_clear_interrupted_after_its_rewrite_keeps_the_named_lines",
        P3 + "test_the_attest_report_command_prints_what_it_named"),
    "withheld-overwritten-per-clear": ([(CC,   # c3: each clear's move replaces the last one's
        '            with withheld_path(root, activation).open("a", encoding="utf-8") as handle:\n',
        '            with withheld_path(root, activation).open("w", encoding="utf-8") as handle:\n')],
        P3 + "test_a_later_clear_keeps_what_an_earlier_one_moved",
        P3 + "test_the_attest_report_command_prints_what_it_named"),
    "withheld-read-only-when-spool-lacks-class": ([(CC,   # c4: ruling 1's words read literally
        "    moved = read_withheld(root, activation, name)\n",
        "    moved = read_withheld(root, activation, name)\n"
        '    if members:\n        moved = {**moved, "events": [], "bad_lines": []}\n')],
        P3 + "test_print_drained_unions_the_spool_and_the_withheld_file",
        P3 + "test_print_drained_honours_json"),
    "line-in-both-files-shown-twice": ([(CC,   # c5: the cross-file de-duplication off
        '        if event.get("id") and event.get("id") in seen:\n', "        if False:\n")],
        P3 + "test_a_line_left_in_both_files_prints_once",
        P3 + "test_the_attest_report_command_prints_what_it_named"),
    "withheld-duplicates-shown": ([(CC,   # c6: the withheld file's own copies not de-duplicated
        '        seen.add(event.get("id"))\n', "        pass\n")],
        P3 + "test_repeated_moves_print_each_event_once",
        P3 + "test_the_attest_report_command_prints_what_it_named"),
    "room-unclamped": ([(CC,   # c7: room goes negative, so timed[:room] slices from the end
        "    room = max(DRAINED_PRINT_CAP - len(untimed), 0)\n",
        "    room = DRAINED_PRINT_CAP - len(untimed)\n")],
        P3 + "test_more_undated_events_than_the_cap_print_no_dated_one",
        P3 + "test_undated_events_are_not_the_first_over_the_cap"),
    "escaping-path-catches-exception-only": ([(CC,   # c8: an interrupt passes by unprinted
        "    except BaseException:\n        _print_on_escape(",
        "    except Exception:\n        _print_on_escape(")],
        P3 + "test_an_interrupt_after_the_drain_prints_what_it_consumed",
        P3 + "test_escaping_error_prints_by_the_rule"),
    "drain-note-malformed-only": ([(CC,   # c9: the opposite narrowing to the round's control
        '        if spool.get("drain_failed") and outcome != "drain-failed":\n',
        '        if spool.get("drain_failed") and outcome == "malformed":\n')],
        P3 + "test_a_later_failed_drain_is_named_beside_spooled_events",
        P3 + "test_a_failed_drain_is_named_beside_a_malformed_spool"),
    "named-kept-on-packet": ([(CC,   # c10: the id map serialised into the packet
        '        named = packet.events.pop("named", {})\n',
        '        named = packet.events.get("named", {})\n')],
        P3 + "test_the_ids_attest_clears_and_moves_stay_off_the_packet",
        P3 + "test_the_attest_report_command_prints_what_it_named"),
    "accounted-kept-on-packet": ([(CC,   # c10's sibling, uncontrolled before this round too
        '        accounted = packet.events.pop("accounted", [])\n',
        '        accounted = packet.events.get("accounted", [])\n')],
        P3 + "test_the_ids_attest_clears_and_moves_stay_off_the_packet",
        P3 + "test_the_attest_report_command_prints_what_it_named"),

    # -- sa.skeptic 238 (fable, non-author) on the fold: realistic partial regressions the fold's
    # own tests missed, each now a control on the test it extended
    "withheld-class-replaced-on-move": ([(CC, _MOVE,   # 238 finding 1: a "de-duplicating" move
        '        if moved:\n'
        '            withheld = withheld_path(root, activation)\n'
        '            moving = {json.loads(line)["class"] for line in moved}\n'
        '            earlier = [line for line in (withheld.read_text(encoding="utf-8").splitlines()\n'
        '                                         if withheld.is_file() else [])\n'
        '                       if line.strip() and json.loads(line).get("class") not in moving]\n'
        '            targets.atomic_write(withheld, "\\n".join(earlier + moved) + "\\n")\n')],
        P3 + "test_a_later_clear_keeps_what_an_earlier_one_moved",
        P3 + "test_the_attest_report_command_prints_what_it_named"),
    "ids-popped-only-when-emitted": ([   # 238 finding 2: "pop where used", on the emitted path only
        (CC, '        accounted = packet.events.pop("accounted", [])\n'
             '        named = packet.events.pop("named", {})\n', ""),
        (CC, '            packet.named_to_move = dict(named)\n'
             '            packet.accounted_to_clear = list(accounted)\n',
             '            packet.named_to_move = dict(packet.events.pop("named", {}))\n'
             '            packet.accounted_to_clear = list(packet.events.pop("accounted", []))\n')],
        P3 + "test_the_ids_attest_clears_and_moves_stay_off_the_packet",
        P3 + "test_the_attest_report_command_prints_what_it_named"),
    # -- argus-a204's 1915 on metis-g149's 1054: the protection covers the whole window --------
    "protection-opens-after-the-bound": ([(CC,   # the order before the cure: the print rule
        "    spool = bounded = None\n    try:\n",   # runs outside the protection
        "    spool = None\n    bounded = _drain_bound(summary, root, slug, generation, activation)\n    try:\n")],
        P3 + "test_an_interrupt_at_any_step_after_the_drain_loses_no_message",
        P3 + "test_an_interrupt_after_the_drain_prints_what_it_consumed"),
    "escape-never-retries-the-spool": ([(CC,   # an append the error interrupted stays unwritten
        "    if spool is None:\n        try:\n            append_spool(root, activation, prepared_events[1])\n",
        "    if False:\n        try:\n            append_spool(root, activation, prepared_events[1])\n")],
        P3 + "test_an_interrupt_at_any_step_after_the_drain_loses_no_message",
        P3 + "test_an_interrupt_after_the_drain_prints_what_it_consumed"),
    "empty-spool-short-circuit": ([(CC,   # 238 finding 3: an empty spool read as an empty class
        "    spool = read_spool(root, activation)\n    members = []\n",
        "    spool = read_spool(root, activation)\n"
        '    if spool["outcome"] == "none":\n'
        '        print(f"No drained events to print ({name}): {spool[\'path\']} is empty")\n'
        "        return 0\n"
        "    members = []\n")],
        P3 + "test_print_drained_unions_the_spool_and_the_withheld_file",
        P3 + "test_print_drained_honours_json"),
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
    with tempfile.TemporaryDirectory(prefix="mutate-f01507b9f314-") as tmp:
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


def every(names=None) -> int:
    names = list(names or MUTATIONS)
    missed = 0
    baselines: dict = {}   # one unmutated run per method, shared by every mutation that names it
    with tempfile.TemporaryDirectory(prefix="mutate-f01507b9f314-") as tmp:
        tools = _stage(Path(tmp))
        for name in names:
            edits, test, pair = MUTATIONS[name]
            for method in (test, pair):
                if method not in baselines:
                    baselines[method] = _verdict(_run(tools, method))
            if baselines[test] != 0 or baselines[pair] != 0:
                print(f"UNMUTATED NOT GREEN  {name}: {test.rsplit('.', 1)[-1]}={baselines[test]} "
                      f"{pair.rsplit('.', 1)[-1]}={baselines[pair]}; a red would prove nothing")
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
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                _restore(originals)
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}  (pair {pair.rsplit('.', 1)[-1]})",
                  flush=True)
            if verdict == 2 and done is not None:
                print(done.stderr[-1500:])
    print(f"mutations missed: {missed} of {len(names)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--only", nargs="+", help="with --all: just these mutations")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--mutation")
    parser.add_argument("--test")
    args = parser.parse_args()
    if args.list:
        for name, (edits, test, pair) in MUTATIONS.items():
            print(f"{name:36} {test.rsplit('.', 2)[-2]}.{test.rsplit('.', 1)[-1]}")
        print(f"{len(MUTATIONS)} mutations")
        return 0
    if args.all:
        return every(args.only)
    if args.mutation and args.test:
        return one(args.mutation, args.test)
    parser.error("give --all, --list, or --mutation NAME --test tests.MODULE.CLASS.METHOD")


if __name__ == "__main__":
    sys.exit(main())
