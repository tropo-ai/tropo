#!/usr/bin/env python3
"""Task f0158ee57013 option 2 — the mutation harness, shipped with the tests.

Each mutation is a regression a real hand could make to the implied-move close, and each removes
one mechanism the task, Argus A204's rulings (a) and (b), or the review on sa.skeptic 232
requires. Round two carries the ten mutations a non-author wrote that the first tests left green
(c10 to c19 there), each as its author wrote it. The staging, the runner and the verdict are
spec B's harness's own (mutate_v1102_rest_b_f0153c38450b), imported rather than copied: a
throwaway Studio, ONE named mutation, ONE named test METHOD, and a red counts only when it is by
assertion. The real tree is never edited.

    python3 -B vault/tools/tests/mutate_close_implied_moves_f0158ee57013.py --mutation NAME --test DOTTED.METHOD
        the method's unmutated baseline must be green; exits 0 when the mutated method passed,
        1 when it failed BY ASSERTION, 2 for anything else (an error, a timeout, zero tests, an
        anchor that did not match exactly once).
    python3 -B vault/tools/tests/mutate_close_implied_moves_f0158ee57013.py --all
        the unmutated module must be green, then every control must turn its method red by
        assertion; exit 0 only then.
    python3 -B vault/tools/tests/mutate_close_implied_moves_f0158ee57013.py --list
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutate_v1102_rest_b_f0153c38450b as base  # noqa: E402  spec B's staging, runner and verdict

MODULE = "tests.test_close_implied_moves_f0158ee57013"
T = MODULE + "."
CLOSE = "tropo-close-task.py"
I, O, E, R, W, C22 = (T + "DoneCloseImpliesTheMoves.", T + "OnlyADoneCloseImpliesMoves.",
                      T + "DoneCloseCompletesEveryAcceptance.", T + "TheRewriteReadsBack.",
                      T + "ReviewRoundTwoCases.", T + "Check22SeesTheImpliedAcceptor.")

# name -> (file under vault/tools, anchor (must match exactly once), replacement)
MUTATIONS = {
    # --- Verification 1 and 2: the implied moves ----------------------------------------------
    "implied-moves-dropped": (
        CLOSE,
        "    implied = implied_moves(machine, status, resolution)\n",
        "    implied = []\n"),
    "implied-moves-unnamed": (
        CLOSE,
        "        \"implied_moves\": [step.move_id for step in implied], \"resolution\": resolution,\n",
        "        \"implied_moves\": [], \"resolution\": resolution,\n"),
    "implied-acceptance-unrecorded": (
        CLOSE,
        "        rows.append({\"accepted_by_uid\": acceptor, \"date_accepted\": day, \"date_completed\": day,\n",
        "        [].append({\"accepted_by_uid\": acceptor, \"date_accepted\": day, \"date_completed\": day,\n"),
    "start-without-processor-unrecorded": (
        CLOSE,
        "    if (accepts or (starts and not live)) and not closer_live:\n",
        "    if accepts and not closer_live:\n"),
    "live-closer-given-a-second-record": (
        CLOSE,
        "    if (accepts or (starts and not live)) and not closer_live:\n",
        "    if accepts or (starts and not live):\n"),
    "acceptor-claimed-on-every-implied-close": (
        CLOSE,
        "          + (\", the closer recorded as the acceptor\" if acceptors[\"recorded\"] else \"\"))\n",
        "          + (\", the closer recorded as the acceptor\" if implied else \"\"))\n"),
    "old-section-resends-null": (
        CLOSE,
        "    data[\"implied_moves\"] = list(data.get(\"implied_moves\") or [])\n",
        ""),
    "accepted-by-as-one-json-line": (
        CLOSE,
        "    if key == \"accepted_by\" and isinstance(value, list) and any(isinstance(row, dict) for row in value):\n",
        "    if False:\n"),
    "block-only-when-every-row-is-a-record": (
        CLOSE,
        "    if key == \"accepted_by\" and isinstance(value, list) and any(isinstance(row, dict) for row in value):\n",
        "    if key == \"accepted_by\" and isinstance(value, list) and all(isinstance(row, dict) for row in value):\n"),
    # reviewer c13, as written: a second clock for the acceptance-record dates
    "second-clock": (
        CLOSE,
        "        front, implied, resolution, actor, party, now.strftime(\"%Y-%m-%d\"), status)\n",
        "        front, implied, resolution, actor, party, utc_now().strftime(\"%Y-%m-%d\"), status)\n"),
    # --- Verification 3: only a done close implies, by one chain, through honourable moves ---
    "implied-for-any-resolution": (
        CLOSE,
        "    if resolution != IMPLYING_RESOLUTION or closes_from(status):\n",
        "    if closes_from(status):\n"),
    "unrecordable-gate-implied": (
        CLOSE,
        "                if move.gate not in IMPLIED_GATES:\n",
        "                if False:\n"),
    # reviewer c10, as written: the gate check reads only the first implied move
    "gate-checked-on-the-first-move-only": (
        CLOSE,
        "            for move in chain:\n                if move.gate not in IMPLIED_GATES:\n",
        "            for move in chain[:1]:\n                if move.gate not in IMPLIED_GATES:\n"),
    "principal-only-move-implied": (
        CLOSE,
        "                if move.principal_only:\n",
        "                if False:\n"),
    # reviewer c11, as written: the two-shortest-chains refusal removed
    "ambiguity-refusal-removed": (
        CLOSE,
        "            if len(arrived) != 1:\n",
        "            if False:\n"),
    # reviewer c12, as written: the search never marks what it has seen
    "search-marks-nothing-seen": (
        CLOSE,
        "        seen.update(state for state, _ in onward)\n",
        "        pass\n"),
    "two-done-moves-unnamed": (
        CLOSE,
        "    if len(moves) > 1:\n",
        "    if False:\n"),
    # --- Ruling (b): owner at the implied accept ----------------------------------------------
    "owner-overwritten": (
        CLOSE,
        "    if accepts and not front.get(\"owner\"):\n",
        "    if accepts:\n"),
    "owner-not-materialized": (
        CLOSE,
        "        result[\"owner\"] = actor      # the slug, as 714 of 723 task owners are written\n",
        "        result[\"owner\"] = None\n"),
    # reviewer c15, as written: owner checked by key presence, not truthiness
    "owner-by-key-presence": (
        CLOSE,
        "    if accepts and not front.get(\"owner\"):\n",
        "    if accepts and \"owner\" not in front:\n"),
    # reviewer c16, adapted to this shape: owner materialized on every done close
    "owner-on-every-done-close": (
        CLOSE,
        "    if accepts and not front.get(\"owner\"):\n",
        "    if not front.get(\"owner\"):\n"),
    # --- The Check 21 gap and ruling (a): every live record completed --------------------------
    "live-records-left-live": (
        CLOSE,
        "        row[\"date_completed\"] = day\n",
        "        continue\n"),
    "other-completed-without-note": (
        CLOSE,
        "            row[\"notes\"] = f\"{row['notes']} {ended}\" if row.get(\"notes\") else ended\n",
        "            pass\n"),
    "other-completed-unnamed": (
        CLOSE,
        "            result[\"warnings\"].append(\n                f\"the live acceptance record of",
        "            [].append(\n                f\"the live acceptance record of"),
    # reviewer c19, adapted to this shape: one warning line for all other acceptors
    "one-warning-for-all-others": (
        CLOSE,
        "            result[\"warnings\"].append(\n                f\"the live acceptance record of",
        "            None if result[\"warnings\"] else result[\"warnings\"].append(\n"
        "                f\"the live acceptance record of"),
    "closer-treated-as-other": (
        CLOSE,
        "        if not _is_closer(row, identities, principal):\n",
        "        if True:\n"),
    "closer-by-party-and-principal-only": (
        CLOSE,
        "    return {str(value).lower() for value in ids if value}\n",
        "    return {str(value).lower() for value in (actor, party, principal) if value}\n"),
    "generation-slug-not-the-closer": (
        CLOSE,
        "    if generation and generation.group(1) in identities:\n",
        "    if False:\n"),
    "closer-matched-case-sensitively": (
        CLOSE,
        "    uid = str(row.get(\"accepted_by_uid\") or \"\").strip().lower()\n",
        "    uid = str(row.get(\"accepted_by_uid\") or \"\").strip()\n"),
    # reviewer c14, as written: no party fallback for a closer with no principal
    "acceptor-without-party-fallback": (
        CLOSE,
        "        acceptor = principal or party\n",
        "        acceptor = principal\n"),
    # reviewer c17, as written: the acceptor uid written bare
    "acceptor-uid-written-bare": (
        CLOSE,
        "        return \"'\" + value.replace(\"'\", \"''\") + \"'\"\n"
        "    return json.dumps(value, ensure_ascii=False, default=_json_default)\n",
        "        return \"'\" + value.replace(\"'\", \"''\") + \"'\"\n"
        "    return str(value) if name == \"accepted_by_uid\" else json.dumps(value, ensure_ascii=False, default=_json_default)\n"),
    # reviewer c18, as written: a non-list accepted_by neither refuses nor warns
    "non-list-accepted-by-unguarded": (
        CLOSE,
        "    if rows is not None and not isinstance(rows, list):\n",
        "    if False:\n"),
    "processor-left-stale": (
        CLOSE,
        "        result[\"processor\"] = []     # every live record is completed: no processor remains (Check 11)\n",
        "        pass\n"),
    # --- The rewrite reads back ---------------------------------------------------------------
    "read-back-unchecked": (
        CLOSE,
        "    new_lines = checked_rewrite(lines, new_lines, front, fields)\n",
        ""),
    "no-whole-render-fallback": (
        CLOSE,
        "    if wrong and \"accepted_by\" in fields:\n",
        "    if False:\n"),
    "comment-or-closer-splits-the-entry": (
        CLOSE,
        "        elif out and out[-1][0] is not None:\n",
        "        elif out and out[-1][0] is not None and (line.startswith((\" \", \"\\t\", \"-\")) or not line.strip()):\n"),
    "unchanged-rows-rendered": (
        CLOSE,
        "    if after == before:\n        return list(chunk)\n",
        "    if after == before:\n        return None\n"),
    "completed-row-rendered": (
        CLOSE,
        "    if not changed <= {\"date_completed\", \"notes\"}:\n",
        "    if True:\n"),
    # --- Check 22 sees what the close writes --------------------------------------------------
    "check-22-blind-to-implied-acceptor": (
        CLOSE,
        "        executors[\"accepted_by\"] = accepted_by\n",
        "        pass\n"),
    "check-22-blind-to-materialized-owner": (
        CLOSE,
        "        executors[\"owner\"] = owner\n",
        "        pass\n"),
    # --- Review round 2 (wf_07348530-4c3): the non-author's survivors, as written where the ---
    # --- code still has their shape, and the gaps and regressions it found ---------------------
    "key-needs-something-after-the-colon": (      # c1, re-spelled on round 3's key pattern
        CLOSE,
        r'''\s*:(?:\s|$)""")''',
        r'''\s*:\s""")'''),
    "narrow-key-pattern": (                        # n1: round 2's narrower pattern restored
        CLOSE,
        r'''(?P<k>[^\s#\-\[\]{},&*!|>'"%@`][^:]*?)''',
        r'''(?P<k>[A-Za-z_][\w-]*?)'''),
    "no-principal-guard-dropped": (                # c2
        CLOSE,
        "    return principal is not None and _resolve_principal_uid(uid, STUDIO) == principal\n",
        "    return _resolve_principal_uid(uid, STUDIO) == principal\n"),
    "generation-number-two-digits": (              # c3
        CLOSE,
        r'''    generation = re.fullmatch(r"([a-z][a-z0-9_.-]*?)-[a-z]\d+", uid)''' + "\n",
        r'''    generation = re.fullmatch(r"([a-z][a-z0-9_.-]*?)-[a-z]\d{1,2}", uid)''' + "\n"),
    "agent-entry-read-too-short": (                # c4, re-spelled: round 3 reads the front matter whole
        CLOSE,
        "        text = path.read_text(encoding=\"utf-8\", errors=\"replace\")\n",
        "        text = path.read_text(encoding=\"utf-8\", errors=\"replace\")[:400]\n"),
    "closer-past-record-blocks-the-closer": (      # c5
        CLOSE,
        "    closer_live = any(_is_closer(row, identities, principal) for row in live)\n",
        "    closer_live = any(_is_closer(row, identities, principal) for row in rows if isinstance(row, dict))\n"),
    "live-without-date-accepted": (                # c6
        CLOSE,
        "    return (isinstance(row, dict) and bool(row.get(\"date_accepted\"))\n",
        "    return (isinstance(row, dict)\n"),
    "principal-only-checked-on-the-first-move-only": (   # c7
        CLOSE,
        "                if move.principal_only:\n",
        "                if chain[0].principal_only:\n"),
    "row-indent-hardcoded": (                      # c8
        CLOSE,
        "    indent = _ROW_START.match(entry[starts[0]]).group(1)\n",
        "    indent = \"  \"\n"),
    "append-forces-whole-render": (                # c9
        CLOSE,
        "    if len(starts) != len(old) or len(rows) < len(old):\n",
        "    if len(starts) != len(old) or len(rows) != len(old):\n"),
    "processor-emptied-only-after-a-live-completion": (   # c10, re-spelled on round 3's condition
        CLOSE,
        "    if isinstance(front.get(\"processor\"), list) and front[\"processor\"]:\n",
        "    if live and isinstance(front.get(\"processor\"), list) and front[\"processor\"]:\n"),
    "blank-line-splits-the-entry": (               # c11
        CLOSE,
        "        elif out and out[-1][0] is not None:\n",
        "        elif out and out[-1][0] is not None and line.strip():\n"),
    "multi-line-notes-check-dropped": (            # c12
        CLOSE,
        r'''        if len(at) != 1 or (following and not re.match(rf"^{re.escape(inner)}[A-Za-z_][\w-]*\s*:",''' + "\n"
        "                                                        lines[following[0]])):\n",
        "        if len(at) != 1:\n"),
    "read-back-checks-fields-only": (              # c13
        CLOSE,
        "    for key in sorted(set(front) | set(data) | set(fields), key=str):\n",
        "    for key in sorted(fields, key=str):\n"),
    "fallback-unchecked": (                        # c14
        CLOSE,
        "        new_lines = rewrite_front_matter(lines, fields, rows_verbatim=False)\n"
        "        wrong = read_back(new_lines, front, fields)\n",
        "        new_lines = rewrite_front_matter(lines, fields, rows_verbatim=False)\n"
        "        wrong = None\n"),
    "non-list-refusal-for-accept-only": (          # replay of c18
        CLOSE,
        "        if accepts or starts:\n",
        "        if accepts:\n"),
    "actor-matched-case-sensitively": (            # replay of c20
        CLOSE,
        "text, re.M | re.I):\n",
        "text, re.M):\n"),
    "nan-never-equals-itself": (                   # n2
        CLOSE,
        "    if isinstance(value, float) and value != value:\n",
        "    if False:\n"),
    "duplicate-key-unnamed": (                     # n3
        CLOSE,
        "    if doubled:\n        raise Refusal(f\"the record carries",
        "    if False:\n        raise Refusal(f\"the record carries"),
    "new-row-under-the-next-keys-comment": (       # n4
        CLOSE,
        "    while last > starts[-1] + 1 and (not entry[last - 1].strip() or entry[last - 1].startswith(\"#\")):\n",
        "    while False:\n"),
    "indented-hash-carried-as-comment": (          # n5
        CLOSE,
        "    return [line for line in lines if not line.strip() or line.startswith(\"#\")]\n",
        "    return [line for line in lines if not line.strip() or line.lstrip().startswith(\"#\")]\n"),
    "doubled-written-key-unchecked": (             # round 3: the harness's own miss, cured
        CLOSE,
        "    doubled = sorted(_doubled_keys(new_lines) & set(fields))\n",
        "    doubled = []\n"),
    # --- Review round 3 (wf_ebc304ae-eec) -----------------------------------------------------
    "processor-guard-round-2-shape": (             # c1: round 2's own guard restored
        CLOSE,
        "    if isinstance(front.get(\"processor\"), list) and front[\"processor\"]:\n",
        "    if changed and isinstance(front.get(\"processor\"), list) and front[\"processor\"]:\n"),
    "tail-dropped": (                              # c3
        CLOSE,
        "    return out + entry[last:]\n",
        "    return out\n"),
    "carried-blank-lines-only": (                  # c5
        CLOSE,
        "    return [line for line in lines if not line.strip() or line.startswith(\"#\")]\n",
        "    return [line for line in lines if not line.strip()]\n"),
    "help-closer-recorded-twice-unsaid": (         # n1
        CLOSE,
        "                    \"closer is never recorded twice, so one already live is only completed. The \"\n",
        "                    \"The \"\n"),
    "help-owner-clause-false": (                   # n5
        CLOSE,
        "                    \"implied accept also sets owner when the task has none. Every live acceptance \"\n",
        "                    \"closer also becomes owner. Every live acceptance \"\n"),
    "capsule-overstates-the-acceptor": (           # c2, c4: the events capsule's own prose
        "../capsules/tropo-events.capsule.md",
        "in the same one write, and names them here.",
        "in the same one write, with the closer recorded as the acceptor, and names them here."),
    "help-overstates-the-acceptor": (              # replay of c5, c9, c21
        CLOSE,
        "                    \"recorded as the acceptor, dated the close's day, when the implied accept runs \"\n"
        "                    \"or when no live acceptance record can be the implied start's processor; the \"\n",
        "                    \"recorded as the acceptor, dated the close's day; the \"\n"),
}

# (mutation, the method it must turn red by assertion)
CONTROLS = (
    ("implied-moves-dropped", I + "test_new_task_closes_done_in_one_call"),
    ("implied-moves-dropped", I + "test_accepted_task_with_no_live_record_records_the_closer"),
    ("implied-moves-unnamed", I + "test_new_task_closes_done_in_one_call"),
    ("implied-moves-unnamed", I + "test_lost_emit_is_resent_with_its_implied_moves"),
    ("implied-acceptance-unrecorded", I + "test_new_task_closes_done_in_one_call"),
    ("start-without-processor-unrecorded", I + "test_accepted_task_with_no_live_record_records_the_closer"),
    ("start-without-processor-unrecorded", I + "test_accepted_task_whose_only_record_is_rejected_records_the_closer"),
    ("live-closer-given-a-second-record", I + "test_a_closer_already_live_at_new_gets_no_second_record"),
    ("acceptor-claimed-on-every-implied-close", I + "test_accepted_task_with_a_live_processor_claims_no_acceptor"),
    ("old-section-resends-null", I + "test_section_from_before_the_key_resends_empty"),
    ("accepted-by-as-one-json-line", I + "test_new_task_closes_done_in_one_call"),
    ("block-only-when-every-row-is-a-record", R + "test_a_mixed_list_rendered_whole_stays_a_block_list"),
    ("second-clock", I + "test_one_clock_for_the_record_and_closed_at"),
    ("implied-for-any-resolution", O + "test_cancel_from_new_is_still_refused"),
    ("unrecordable-gate-implied", O + "test_a_gate_it_cannot_record_refuses"),
    ("gate-checked-on-the-first-move-only", O + "test_the_second_moves_gate_is_checked_too"),
    ("principal-only-move-implied", O + "test_a_principal_only_move_is_never_implied"),
    ("ambiguity-refusal-removed", O + "test_two_shortest_chains_refuse"),
    ("search-marks-nothing-seen", O + "test_a_forward_cycle_terminates"),
    ("two-done-moves-unnamed", O + "test_two_done_moves_refuse_by_name"),
    ("owner-overwritten", I + "test_owner_is_never_overwritten"),
    ("owner-not-materialized", I + "test_new_task_closes_done_in_one_call"),
    ("owner-by-key-presence", I + "test_an_empty_or_null_owner_is_materialized"),
    ("owner-on-every-done-close", I + "test_owner_is_written_only_at_the_implied_accept"),
    ("live-records-left-live", E + "test_every_live_record_is_completed_and_others_are_named"),
    ("other-completed-without-note", E + "test_every_live_record_is_completed_and_others_are_named"),
    ("other-completed-unnamed", E + "test_every_live_record_is_completed_and_others_are_named"),
    ("one-warning-for-all-others", E + "test_one_warning_line_per_other_record"),
    ("closer-treated-as-other", E + "test_every_live_record_is_completed_and_others_are_named"),
    ("closer-by-party-and-principal-only", E + "test_the_closer_by_every_spelling_is_the_closer"),
    ("generation-slug-not-the-closer", E + "test_the_closer_by_every_spelling_is_the_closer"),
    ("closer-matched-case-sensitively", E + "test_the_closer_by_every_spelling_is_the_closer"),
    ("acceptor-without-party-fallback", E + "test_a_closer_with_no_principal"),
    ("acceptor-uid-written-bare", E + "test_an_all_digit_acceptor_reads_back_as_text"),
    ("non-list-accepted-by-unguarded", E + "test_a_non_list_accepted_by"),
    ("processor-left-stale", E + "test_a_materialized_processor_list_is_emptied"),
    ("read-back-unchecked", R + "test_a_rewrite_that_does_not_read_back_refuses"),
    ("no-whole-render-fallback", R + "test_a_row_edit_that_does_not_read_back_is_rendered_whole"),
    ("comment-or-closer-splits-the-entry", R + "test_a_comment_inside_the_block_duplicates_nothing"),
    ("comment-or-closer-splits-the-entry", R + "test_a_multi_line_flow_list_is_rewritten_readably"),
    ("unchanged-rows-rendered", R + "test_hand_comments_on_rows_survive"),
    ("completed-row-rendered", R + "test_hand_comments_on_rows_survive"),
    ("check-22-blind-to-implied-acceptor", C22 + "test_the_implied_acceptor_is_an_executor"),
    ("check-22-blind-to-materialized-owner", C22 + "test_the_materialized_owner_is_an_executor"),
    # review round 2
    ("key-needs-something-after-the-colon", W + "test_a_bare_block_key_line_keeps_its_rows"),
    ("narrow-key-pattern", W + "test_an_unusual_top_level_key_survives_a_close"),
    ("no-principal-guard-dropped", W + "test_a_closer_with_no_principal_never_owns_an_unresolvable_record"),
    ("generation-number-two-digits", E + "test_the_closer_by_every_spelling_is_the_closer"),
    ("agent-entry-read-too-short", W + "test_an_agent_entry_whose_root_sits_deep"),
    ("closer-past-record-blocks-the-closer", W + "test_the_closers_own_rejected_record_is_not_a_processor"),
    ("live-without-date-accepted", W + "test_a_row_never_accepted_is_left_alone"),
    ("principal-only-checked-on-the-first-move-only", W + "test_a_principal_only_start_is_never_implied"),
    ("row-indent-hardcoded", W + "test_column_0_rows_keep_their_form"),
    ("append-forces-whole-render", W + "test_a_new_row_keeps_the_comments_of_the_rows_before_it"),
    ("processor-emptied-only-after-a-live-completion", W + "test_a_stale_processor_list_is_emptied_with_nothing_live"),
    ("blank-line-splits-the-entry", W + "test_a_blank_line_inside_the_block"),
    ("multi-line-notes-check-dropped", W + "test_a_multi_line_notes_row_costs_no_other_comment"),
    ("read-back-checks-fields-only", W + "test_an_unrelated_key_damaged_by_the_rewrite_refuses"),
    ("fallback-unchecked", W + "test_the_whole_render_fallback_is_checked_too"),
    ("non-list-refusal-for-accept-only", W + "test_a_non_list_accepted_by_at_accepted_refuses"),
    ("actor-matched-case-sensitively", W + "test_the_closer_named_in_another_case_is_the_closer"),
    ("nan-never-equals-itself", W + "test_a_nan_value_elsewhere_does_not_refuse"),
    ("duplicate-key-unnamed", W + "test_a_duplicated_written_key_is_named"),
    ("new-row-under-the-next-keys-comment", W + "test_a_new_row_goes_before_the_next_keys_comment"),
    ("indented-hash-carried-as-comment", W + "test_a_replaced_block_scalar_leaves_no_fragment"),
    ("help-overstates-the-acceptor", W + "test_help_names_when_the_closer_is_recorded"),
    ("doubled-written-key-unchecked", W + "test_a_rewrite_that_writes_a_key_twice_refuses"),
    # review round 3
    ("processor-guard-round-2-shape", W + "test_a_stale_processor_list_is_emptied_from_active_too"),
    ("tail-dropped", W + "test_a_new_row_goes_before_the_next_keys_comment"),
    ("carried-blank-lines-only", W + "test_a_hand_comment_after_a_written_key_survives"),
    ("help-closer-recorded-twice-unsaid", W + "test_help_names_when_the_closer_is_recorded"),
    ("help-owner-clause-false", W + "test_help_names_when_the_closer_is_recorded"),
    ("capsule-overstates-the-acceptor", W + "test_the_events_capsule_states_the_same_condition"),
)


def _apply(tools: Path, name: str) -> str | None:
    rel, old, new = MUTATIONS[name]
    path = tools / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        return f"anchor for {name!r} appears {text.count(old)} times in {rel}, not once"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return None


def one(name: str, test: str) -> int:
    """One control in tropo-verify's protocol: CONTROL APPLIED, CONTROL DID NOT APPLY or
    CONTROL REFUSED, then the child runner's own Ran N and verdict lines."""
    if name not in MUTATIONS:
        print(f"CONTROL REFUSED: unknown mutation {name!r}; known: {', '.join(sorted(MUTATIONS))}")
        return 2
    wrong = base._method(test)
    if wrong:
        print(f"CONTROL REFUSED: {wrong}")
        return 2
    with tempfile.TemporaryDirectory(prefix="mutate-f0158ee57013-") as tmp:
        tools = base._stage(Path(tmp))
        baseline_run = base._run(tools, test)
        if base._verdict(baseline_run) != 0:
            print(f"CONTROL REFUSED: the unmutated {test} is not green, so a red under the "
                  f"mutation would prove nothing")
            print("\n".join(base._runner_lines(baseline_run)))
            return 2
        broken = _apply(tools, name)
        if broken:
            print(f"CONTROL DID NOT APPLY: {broken}")
            return 2
        print(f"CONTROL APPLIED: {name} (1 edit in {MUTATIONS[name][0]})")
        done = base._run(tools, test)
        verdict = base._verdict(done)
    print("\n".join(base._runner_lines(done)))
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed", "FAILED by assertion", "ERROR")[verdict])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f0158ee57013-") as tmp:
        tools = base._stage(Path(tmp))
        green = base._verdict(base._run(tools, MODULE))
        print("baseline (unmutated copy, the whole module):", "GREEN" if green == 0 else "NOT GREEN")
        if green != 0:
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
                verdict = base._verdict(base._run(tools, test))
            finally:
                path.write_text(original, encoding="utf-8")
            missed += verdict != 1
            label = ("RED (caught)" if verdict == 1 else "GREEN (MISSED)" if verdict == 0
                     else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    print(f"controls missed: {missed} of {len(CONTROLS)} ({len(MUTATIONS)} mutations)")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--mutation", help="one name --list prints; an unknown one is CONTROL REFUSED")
    parser.add_argument("--test")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, test in CONTROLS:
            print(f"{name:40} {test}")
        return 0
    if args.all:
        return every()
    if not (args.mutation and args.test):
        parser.error("give --mutation and --test, or --all, or --list")
    return one(args.mutation, args.test)


if __name__ == "__main__":
    sys.exit(main())
