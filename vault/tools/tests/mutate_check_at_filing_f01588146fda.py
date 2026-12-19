#!/usr/bin/env python3
"""f01588146fda: the mutation harness for the check at filing.

Each mutation is a slip a person could make in the code the suite guards, written as a sentence about that person.
The harness copies the tools, capsules and tests into a throwaway Studio, applies ONE named mutation there (one or
two edits), runs the test that must turn red and a pair that must stay green, and restores. The real tree is never
edited.

    python3 -B tests/mutate_check_at_filing_f01588146fda.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red BY ASSERTION and leave
        its pair green; exit 0 only then. A red by error, a timeout, zero tests, a skip, or an anchor that does not
        match exactly once is never caught.

    python3 -B tests/mutate_check_at_filing_f01588146fda.py --only <name> [--only <name> ...]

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
SUITE = "tests.test_check_at_filing_f01588146fda"
T = SUITE + "."
AC1 = T + "FilingMarksTheSourceUnchecked."
AC2 = T + "NothingToCheckSetsNothing."
AC3 = T + "WorksheetIsCompleteAndReadOnly."
AC4 = T + "ReceiptClosesTheState."
AC5 = T + "BoardListsUncheckedSources."
AC6 = T + "UnreadableTextIsItsOwnState."
AC9 = T + "EndToEndInAScratchStudio."
AC10 = T + "StateHasOneWriter."
AC11 = T + "UnreadableBecomesUnchecked."
AC12 = T + "ManyFilesPrintABoundedList."
AC13 = T + "SourceDateAndBasis."

WALKER = "tropo-import-walker.py"
BOARD = "81e168d6.py"
INBOX, CHECK, PAIR, APPLY, MOVE = ("lib/project_inbox.py", "lib/project_check.py", "lib/import_pair.py",
                                   "lib/import_apply.py", "lib/pair_move.py")

# name -> (edits [(file under vault/tools, anchor, replacement), ...], the test it must turn red, its pair)
MUTATIONS = {
    "bring-sets-it-and-the-inbox-route-is-forgotten": (   # someone sets the state in bring and forgets the inbox route
        [(INBOX, "        args.source_fields = checking.fields\n",
          "        args.source_fields = checking.fields if only is not None else None\n")],
        AC1 + "test_a_file_dropped_in_the_inbox_is_marked_unchecked_at_the_next_activation",
        AC1 + "test_bring_by_name_marks_the_source_unchecked_and_prints_the_command"),
    "the-inbox-sets-it-and-bring-is-forgotten": (         # the converse: the hook only on the activation route
        [(INBOX, "        args.source_fields = checking.fields\n",
          "        args.source_fields = checking.fields if only is None else None\n")],
        AC1 + "test_bring_inferred_then_confirmed_marks_the_source_unchecked",
        AC1 + "test_a_file_dropped_in_the_inbox_is_marked_unchecked_at_the_next_activation"),
    "the-move-pass-sources-are-forgotten": (              # someone sets it on the walker's files and not on copies
        [(MOVE, "            if source_fields is not None:\n", "            if False:\n")],
        AC1 + "test_a_copy_the_move_pass_files_is_a_source_too",
        AC1 + "test_a_file_dropped_in_the_inbox_is_marked_unchecked_at_the_next_activation"),
    "the-check-line-printed-before-the-uid-line": (       # someone prints the new line above the line it follows
        [(INBOX, '                receipt += f"\\n  Source uid: {created_uids[name]} filed  {name}"\n'
                 "                receipt += checking.line(created_uids[name])\n",
          "                receipt += checking.line(created_uids[name])\n"
          '                receipt += f"\\n  Source uid: {created_uids[name]} filed  {name}"\n')],
        AC1 + "test_a_file_dropped_in_the_inbox_is_marked_unchecked_at_the_next_activation",
        AC1 + "test_bring_by_name_marks_the_source_unchecked_and_prints_the_command"),
    "the-key-is-not-rendered": (                          # someone declares the key and forgets to render it
        [(PAIR, "    return lines + _check_lines(meta, quote, sidecar=sidecar)\n", "    return lines\n")],
        AC1 + "test_a_file_dropped_in_the_inbox_is_marked_unchecked_at_the_next_activation",
        AC2 + "test_no_named_list_sets_no_state_on_the_inbox_route_and_explains"),
    # Increment 2 (the release owner's ruling, evt_18a966e2925916eb_00002785): any named list marks its sources.
    "a-list-with-no-accepted-row-marks-nothing": (        # someone keeps the replace case's "has decisions in force"
        [(CHECK, "        self.due = bool(self.list_uid)\n",
          "        self.due = bool(self.list_uid) and self.accepted != 0\n")],
        AC2 + "test_a_named_list_with_no_accepted_row_marks_the_source_and_says_so_plainly",
        AC2 + "test_control_a_project_that_names_a_list_prints_neither_explanation"),
    "a-list-with-no-accepted-row-checked-against-0": (    # someone prints the count whatever it is
        [(CHECK, "            elif self.accepted == 0:\n", "            elif False:\n")],
        AC2 + "test_a_named_list_with_no_accepted_row_marks_the_source_and_says_so_plainly",
        AC2 + "test_control_a_project_that_names_a_list_prints_neither_explanation"),
    "a-project-with-no-list-marks-sources": (             # someone marks every filed source, list or not
        [(CHECK, "        self.due = bool(self.list_uid)\n", "        self.due = True\n")],
        AC2 + "test_no_named_list_sets_no_state_on_the_inbox_route_and_explains",
        AC2 + "test_control_a_project_that_names_a_list_prints_neither_explanation"),
    "the-explanation-printed-even-with-a-list": (         # someone prints the no-list sentence whatever the project has
        [(CHECK, "        if tally.sources and not self.list_uid:\n", "        if tally.sources:\n")],
        AC2 + "test_control_a_project_that_names_a_list_prints_neither_explanation",
        AC2 + "test_no_named_list_sets_no_state_on_the_inbox_route_and_explains"),
    "the-worksheet-stops-at-twenty-five": (               # the reader's old silent cap, back in the worksheet
        [(CHECK, "        for row in in_force:\n", "        for row in in_force[:25]:\n")],
        AC3 + "test_forty_of_forty_accepted_rows_are_printed_in_list_order",
        AC3 + "test_open_proposals_are_listed_with_the_row_or_span_they_concern"),
    "the-worksheet-forgets-the-open-proposals": (         # so two notes restating one decision make two proposals
        [(CHECK, "        for row in proposals:\n", "        for row in []:\n")],
        AC3 + "test_open_proposals_are_listed_with_the_row_or_span_they_concern",
        AC3 + "test_forty_of_forty_accepted_rows_are_printed_in_list_order"),
    "a-rerender-keeps-only-the-old-keys": (               # someone lets a re-render keep only the old keys
        [(APPLY, "        checks = check_fields(front)\n", "        checks = {}\n")],
        AC4 + "test_the_state_survives_a_full_pair_rerender",
        AC4 + "test_closing_moves_the_source_from_unchecked_to_checked_in_both_files"),
    "the-rule-on-dates-dropped": (                        # someone trims the worksheet back to the dates alone
        [(CHECK, "        out(DATE_RULE)\n", "")],
        AC3 + "test_the_rule_on_dates_is_printed_not_only_the_dates",
        AC3 + "test_the_source_and_both_closing_commands_are_printed"),
    "the-rule-dropped-the-dates-kept-three-ages": (       # the same slip, on the older, newer and undated sources
        [(CHECK, "        out(DATE_RULE)\n", "")],
        AC3 + "test_older_newer_and_undated_sources_each_get_the_rule_beside_the_dates_and_every_row",
        AC13 + "test_the_worksheet_shows_the_source_date_beside_each_decisions_acceptance"),
    "the-rule-keeps-only-its-first-clause": (             # the undated / uncertain-order half is cut
        [(CHECK, '             "later and stands: do not propose changing it, and still close the check. If the source is undated, or "\n'
                 '             "the order of the two dates is uncertain, judge the source\'s content on its merits; an undated source "\n'
                 '             "can still warrant a proposal.")\n',
          '             "later and stands: do not propose changing it, and still close the check.")\n')],
        AC3 + "test_older_newer_and_undated_sources_each_get_the_rule_beside_the_dates_and_every_row",
        AC3 + "test_forty_of_forty_accepted_rows_are_printed_in_list_order"),
    "showing-the-worksheet-closes-the-check": (           # someone takes "laid out" for "checked"
        [(CHECK, "        laid.append((uid, record, lines))\n",
          "        laid.append((uid, record, lines))\n"
          "        _move(root, uid, CHECKED, (UNCHECKED,))\n")],
        AC3 + "test_it_writes_nothing",
        AC3 + "test_forty_of_forty_accepted_rows_are_printed_in_list_order"),
    "an-unreadable-source-reconciled-without-a-change": (   # AC11's write taken on a source that is still unreadable
        [(CHECK, "        if record.get(STATE_KEY) == UNREADABLE and readable_text(root, uid, record) is not None:\n",
          "        if record.get(STATE_KEY) == UNREADABLE:\n")],
        AC3 + "test_a_source_whose_readability_has_not_changed_is_not_written",
        AC3 + "test_it_writes_nothing"),
    "the-worksheet-needs-the-direct-project-edge": (      # someone trusts the edge a re-render drops
        [(CHECK, "        if not audience.may_read(uid, record) or not in_project(root, project_uid, record):\n",
          '        if not audience.may_read(uid, record) or project_uid not in (record.get("member_of") or []):\n')],
        AC4 + "test_the_state_survives_a_full_pair_rerender",
        AC3 + "test_a_source_not_filed_in_the_project_is_refused"),
    "the-board-lists-checked-sources-too": (              # a closed check never leaves the board
        [(CHECK, "    waiting = sorted((r for r in sources if r.get(STATE_KEY) == UNCHECKED),\n",
          "    waiting = sorted((r for r in sources if r.get(STATE_KEY) in (UNCHECKED, CHECKED)),\n")],
        AC5 + "test_two_filed_sources_appear_then_one_closes_and_the_board_names_exactly_the_other",
        AC6 + "test_the_board_says_so_in_its_own_words"),
    "a-word-file-is-marked-unchecked": (                  # someone marks every source unchecked, readable or not
        [(CHECK, "    return UNCHECKED if readable_text(root, uid, {\"source_path\": relative}) is not None else UNREADABLE\n",
          "    return UNCHECKED\n")],
        AC6 + "test_a_word_file_with_no_extracted_text_is_marked_text_unreadable",
        AC6 + "test_control_the_same_text_as_markdown_is_marked_unchecked"),
    "the-record-then-its-companion": (                    # someone patches the record and then its companion
        [(CHECK, "        import_pair.patch_pair(sidecar, entry, updates, sidecar_only=kept)\n",
          "        import_pair.patch_location(sidecar, {**updates, **kept})\n"
          "        import_pair.patch_location(entry, updates)\n")],
        AC10 + "test_a_fault_between_the_two_files_leaves_both_with_the_old_state",
        AC10 + "test_control_without_the_fault_both_carry_the_new_state"),
    "the-readable-move-patches-one-file-then-the-other": (   # the same slip in AC11's move
        [(CHECK, "        import_pair.patch_pair(sidecar, entry, {STATE_KEY: new, VERSION_KEY: companion.get(VERSION_KEY)})\n",
          "        import_pair.patch_location(sidecar, {STATE_KEY: new})\n"
          "        import_pair.patch_location(entry, {STATE_KEY: new})\n")],
        AC10 + "test_a_fault_while_text_becomes_readable_leaves_both_files_text_unreadable",
        AC10 + "test_control_without_the_fault_both_carry_the_new_state"),
    "a-receipt-closes-an-unreadable-source": (            # someone lets any receipt close any state
        [(CHECK, "        if state == UNREADABLE:\n            raise ValueError(",
          "        if False:\n            raise ValueError("),
         (CHECK, '        if state not in (UNCHECKED, CHECKED):\n            return "not marked"\n',
          '        if state not in (UNCHECKED, CHECKED, UNREADABLE):\n            return "not marked"\n')],
        AC10 + "test_a_text_unreadable_source_is_not_closed_by_a_receipt",
        AC10 + "test_control_without_the_fault_both_carry_the_new_state"),
    "the-worksheet-never-wakes-a-readable-source": (      # AC11 forgotten on the worksheet
        [(CHECK, "        if record.get(STATE_KEY) == UNREADABLE and refresh_unreadable(root, [uid]):\n",
          "        if False:\n")],
        AC11 + "test_the_next_worksheet_call_moves_it_to_unchecked",
        AC11 + "test_control_a_source_still_unreadable_stays_text_unreadable_after_both_calls"),
    "the-board-never-wakes-a-readable-source": (          # AC11 forgotten on the board
        [(CHECK, "        refresh_unreadable(root, shown, pending=failed)\n", "")],
        AC11 + "test_the_next_board_render_moves_it_and_lists_it_as_unchecked",
        AC11 + "test_the_next_worksheet_call_moves_it_to_unchecked"),
    "a-preview-render-writes-the-pair": (                 # apply=False moves the source anyway
        [(CHECK, "    if apply:  # a preview render writes nothing, the pair included\n",
          "    if True:\n")],
        T + "UnreadableBecomesUnchecked.test_a_board_render_that_applies_nothing_moves_nothing",
        T + "UnreadableBecomesUnchecked.test_the_board_command_moves_it_while_holding_the_index_lock"),
    "a-raised-index-error-read-as-open": (                # only a non-zero return counted; a raised read error escapes
        [(CHECK, "        raise IndexPending(pending, landed=landed) from raised\n", "        raise\n")],
        AC4 + "test_a_close_whose_index_writer_raises_says_it_is_checked_and_a_retry_repairs_it",
        AC4 + "test_a_close_whose_index_refresh_failed_says_it_is_checked_and_a_retry_repairs_the_index"),
    "the-board-file-never-calls-the-section": (           # the section built and tested, and never wired into the board
        [(BOARD, "    out += board_lines(root, project_uid, members, visible=lambda uids: set(uids) & allowed, "
                 "link=link_to, apply=apply,\n                       pending=index_pending)\n", "")],
        AC11 + "test_the_board_command_moves_it_while_holding_the_index_lock",
        AC11 + "test_the_next_board_render_moves_it_and_lists_it_as_unchecked"),
    "the-board-file-drops-the-decisions": (               # AC9's last step: the proposal never shown under its decision
        [(BOARD, "        out += decisions_section(project_uid, list_uid, rows, cite=cite, problem=problem, "
                 "list_shown=list_shown)\n", "")],
        AC9 + "test_file_board_worksheet_propose_close_and_board_again",
        AC11 + "test_the_board_command_moves_it_while_holding_the_index_lock"),
    "every-check-line-printed": (                         # the bound forgotten: two hundred lines for a folder
        [(CHECK, "        if len(self.printed) >= MAX_PRINTED:\n", "        if False:\n")],
        AC12 + "test_a_folder_of_thirty_prints_ten_check_lines_and_one_more_line",
        AC12 + "test_control_a_folder_of_ten_prints_ten_and_no_more_line"),
    "the-file-time-dates-the-source": (                   # someone takes the modification time when nothing is stated
        [(CHECK, "    return inferred\n\n\ndef _dated(record):\n",
          "    return (datetime.date.fromtimestamp(path.stat().st_mtime).isoformat(), INFERRED)\n\n\n"
          "def _dated(record):\n")],
        AC13 + "test_a_deadline_or_the_file_time_never_establishes_the_date",
        AC13 + "test_a_calendar_date_stays_a_calendar_date"),
    "a-deadline-in-the-body-dates-the-source": (          # someone reads the whole text for a date
        [(CHECK, '    if found == "doubt":\n        return None, UNKNOWN\n',
          '    found = found or next((s[2] for s in _date_spans(text)), None)\n'
          '    if found == "doubt":\n        return None, UNKNOWN\n')],
        AC13 + "test_a_deadline_or_the_file_time_never_establishes_the_date",
        AC13 + "test_a_calendar_date_stays_a_calendar_date"),
    # -- the independent review's findings (Talos, 7 December) ------------------------------------------------- #
    "relink-as-new-forgets-the-source": (                 # F1: the route the receipt itself prints
        [(MOVE, "                           source_fields=checking.fields)\n",
          "                           source_fields=None)\n")],
        AC1 + "test_a_file_filed_as_new_through_relink_is_marked_unchecked",
        AC1 + "test_a_file_dropped_in_the_inbox_is_marked_unchecked_at_the_next_activation"),
    "any-heading-is-the-title": (                         # F2: a heading further down taken as the title
        [(CHECK, '        if found is None and path.suffix.lower() in (".md", ".markdown") and re.match(r"^#\\s", first):\n'
                 '            found = _title_date(first[1:].strip().rstrip("#").strip(), today)\n',
          '        heading = next((l for l in lines if l.lstrip().startswith("#")), "")\n'
          '        if found is None and heading:\n'
          '            found = _title_date(heading.lstrip("#").strip(), today)\n')],
        AC13 + "test_a_heading_further_down_reads_unknown",
        AC13 + "test_control_a_title_date_a_date_line_and_an_email_header_read_stated"),
    "a-texts-first-line-is-its-title": (                  # F2: a text file's first line read as a title
        [(CHECK, '        if found is None and path.suffix.lower() in (".md", ".markdown") and re.match(r"^#\\s", first):\n',
          '        if found is None and first.strip():\n')],
        AC13 + "test_a_texts_first_sentence_is_not_its_title",
        AC13 + "test_control_a_title_date_a_date_line_and_an_email_header_read_stated"),
    "a-date-inside-a-phrase-counts": (                    # F2: "Follow-up to the 1 October 2026 meeting"
        [(CHECK, '    return "doubt"                                     # the date sits inside a phrase\n',
          '    return _not_ahead(stamp, today) or "doubt"\n')],
        AC13 + "test_a_date_inside_a_phrase_about_something_else_reads_unknown",
        AC13 + "test_control_a_title_date_a_date_line_and_an_email_header_read_stated"),
    "the-word-before-the-date-ignored": (                 # F2: "Meeting moved to 3 March 2026"
        [(CHECK, '        if not _meeting_words(head[:between.start()], most=3):\n            return "doubt"\n',
          '        if False:\n            return "doubt"\n')],
        AC13 + "test_a_date_inside_a_phrase_about_something_else_reads_unknown",
        AC13 + "test_control_a_title_date_a_date_line_and_an_email_header_read_stated"),
    "a-date-after-the-filing-day-accepted": (             # F2: "Launch day: 1 March 2027"
        [(CHECK, "    return value if value and value[:10] <= today.isoformat() else None\n", "    return value\n")],
        AC13 + "test_a_date_later_than_the_filing_day_reads_unknown",
        AC13 + "test_control_a_title_date_a_date_line_and_an_email_header_read_stated"),
    "the-remedy-always-names-the-extractor": (            # F4
        [(CHECK, "    if Path(name).suffix.lower() in EXTRACTABLE_SUFFIXES:\n", "    if True:\n")],
        AC6 + "test_a_type_the_extractor_cannot_read_is_not_promised_the_extractor",
        AC6 + "test_control_a_word_files_remedy_is_the_extraction_sync"),
    "a-missing-data-file-is-an-empty-list": (             # F6
        [(CHECK, '    if not data.is_file():\n        raise ValueError(f"its data file',
          '    if False:\n        raise ValueError(f"its data file')],
        AC2 + "test_a_named_list_whose_data_file_is_missing_marks_the_source_and_says_so",
        AC2 + "test_an_empty_list_whose_data_file_exists_marks_the_source"),
    "the-move-before-membership": (                       # F7
        [(CHECK, "    laid, refused = [], []\n", "    refresh_unreadable(root, source_uids)\n    laid, refused = [], []\n")],
        AC11 + "test_a_source_of_another_project_is_refused_before_its_state_moves",
        AC11 + "test_the_next_worksheet_call_moves_it_to_unchecked"),
    "the-next-read-dropped": (                            # F8
        [(CHECK, "            if len(lines) > READ_MAX:  # one read shows 65 lines (independent review F8)\n",
          "            if False:\n")],
        AC3 + "test_a_source_longer_than_one_read_names_its_length_and_the_next_read",
        AC3 + "test_the_source_and_both_closing_commands_are_printed"),
    "a-gone-file-called-unreadable": (                    # F10
        [(CHECK, "        if not _file_present(root, record):\n            refused.append(",
          "        if False:\n            refused.append(")],
        AC3 + "test_a_source_whose_file_is_gone_is_refused_in_those_words",
        AC6 + "test_the_worksheet_refuses_to_lay_it_out_as_checkable"),
    # -- a check belongs to a content version (Argus A225 ruling 3) --------------------------------------------- #
    "changed-content-keeps-its-check": (                  # the activation refresh forgets the reset
        [(APPLY, "            reset_for_new_content(studio, uid, sidecar, record, source)\n", "            pass\n")],
        AC4 + "test_changed_content_returns_a_checked_source_to_unchecked_with_its_date_refreshed",
        AC4 + "test_control_a_touch_or_an_identical_refile_keeps_the_check"),
    "a-rerender-of-changed-content-keeps-its-check": (    # the full re-render forgets it
        [(APPLY, "            checks.update(fields_for_new_content(self.studio_root, target.uid, source, front))\n",
          "            pass\n")],
        AC4 + "test_a_full_pair_rerender_of_changed_content_returns_it_to_unchecked",
        AC4 + "test_the_state_survives_a_full_pair_rerender"),
    "a-close-ignores-the-fingerprint": (                  # a receipt for earlier bytes clears later ones
        [(CHECK, '        if str(fingerprint or "") != now:\n', "        if False:\n")],
        AC4 + "test_a_close_naming_another_version_is_refused",
        AC4 + "test_closing_moves_the_source_from_unchecked_to_checked_in_both_files"),
    "a-close-compared-outside-the-lock": (                # compare, then wait for the lock to write
        [(CHECK, "    root = Path(root).resolve()\n    with index_surfaces.index_write_lock(root):\n"
                 "        sidecar, entry, record, companion = _pair(root, source_uid)\n",
          "    import contextlib\n    root = Path(root).resolve()\n    with contextlib.nullcontext():\n"
          "        sidecar, entry, record, companion = _pair(root, source_uid)\n")],
        AC4 + "test_a_close_racing_a_refresh_of_changed_content_is_refused",
        AC4 + "test_control_a_close_racing_a_touch_is_kept"),
    # -- AC3 and AC4 as revised: the durable receipt, the viewer rules ------------------------------------------ #
    "a-close-without-a-receipt": (                        # the state moved on the caller's word alone
        [(CHECK, "        scoped = _proof(root, source_uid, now, event_id, receipt, record)\n", "        scoped = None\n")],
        AC4 + "test_without_a_durable_receipt_the_state_never_becomes_checked",
        AC4 + "test_a_retry_reconciles_the_state_from_the_receipt_and_the_current_fingerprint"),
    "an-old-receipt-closes-a-new-version": (              # the receipt's version never compared
        [(CHECK, '        if data.get("source") != source_uid or data.get("source_sha256") != fingerprint:\n',
          '        if data.get("source") != source_uid:\n')],
        AC4 + "test_an_old_receipt_cannot_close_a_new_version",
        AC4 + "test_a_retry_reconciles_the_state_from_the_receipt_and_the_current_fingerprint"),
    "the-scoped-receipt-written-after-the-state": (       # the receipt in a second write: a fault leaves it out
        [(CHECK, "        import_pair.patch_pair(sidecar, entry, updates, sidecar_only=kept)\n",
          "        import_pair.patch_pair(sidecar, entry, updates)\n        if kept:\n"
          "            import_pair.patch_location(sidecar, kept)\n")],
        AC4 + "test_a_fault_after_the_state_is_placed_never_leaves_it_checked_without_its_receipt",
        AC4 + "test_a_scoped_zero_proposal_receipt_survives_a_rebuild_for_an_authorized_reader"),
    "a-rerender-drops-the-scoped-receipt": (              # a re-render keeps only the older check keys
        [(APPLY, '    for key in ("decision_check_version", "decision_check_receipt"):  # the closed version and its '
                 'scoped receipt\n', '    for key in ():\n')],
        AC4 + "test_a_scoped_zero_proposal_receipt_survives_a_rebuild_for_an_authorized_reader",
        AC4 + "test_the_state_survives_a_full_pair_rerender"),
    "the-scoped-receipt-shown-to-anyone": (               # the receipt read without the viewer rules
        [(CHECK, "    if not companion.get(RECEIPT_KEY) or not Audience(root, actor).may_read(source_uid, record):\n",
          "    if not companion.get(RECEIPT_KEY):\n")],
        AC4 + "test_a_reader_outside_the_sources_audience_gets_no_scoped_receipt",
        AC4 + "test_a_scoped_zero_proposal_receipt_survives_a_rebuild_for_an_authorized_reader"),
    "the-board-trusts-an-old-check": (                    # a checked state hides bytes nobody checked
        [(CHECK, "    if (state == CHECKED and record.get(VERSION_KEY)\n",
          "    if (False and record.get(VERSION_KEY)\n")],
        AC4 + "test_a_checked_source_whose_file_changed_is_named_again_before_any_refresh",
        AC5 + "test_two_filed_sources_appear_then_one_closes_and_the_board_names_exactly_the_other"),
    "the-worksheet-ignores-the-reader": (                 # AC3: source facts for anyone who names the uid
        [(CHECK, "        if not audience.may_read(uid, record) or not in_project(root, project_uid, record):\n",
          "        if not in_project(root, project_uid, record):\n")],
        AC3 + "test_a_reader_outside_the_audience_learns_no_source_fact_from_the_worksheet",
        AC3 + "test_a_permitted_operator_receives_the_closing_fingerprint"),
    "the-refusal-names-the-hidden-title": (               # AC3: the refusal itself leaks the title
        [(CHECK, "        if not audience.may_read(uid, record) or not in_project(root, project_uid, record):\n"
                 "            refused.append((uid, None,",
          "        if not audience.may_read(uid, record) or not in_project(root, project_uid, record):\n"
          "            refused.append((uid, record,")],
        AC3 + "test_a_reader_outside_the_audience_learns_no_source_fact_from_the_worksheet",
        AC3 + "test_a_permitted_operator_receives_the_closing_fingerprint"),
    # -- the second independent read (Talos T127, brief-fixes-2) ------------------------------------------------ #
    "rows-citing-a-hidden-source-shown-whole": (          # F1: the viewer rules asked about the named source alone
        [(CHECK, "    return source is not None and not audience.may_cite(source)\n", "    return False\n")],
        AC3 + "test_a_row_citing_a_source_the_reader_may_not_see_shows_no_text_reason_or_evidence",
        AC3 + "test_control_a_reader_who_may_see_the_cited_source_sees_the_row_whole"),
    "evidence-naming-no-record-is-readable": (            # lead's review: unverifiable evidence shown to a reader
        [(CHECK, "            self._cited[source] = path is not None and self.may_read(source, _front(path), path)\n",
          "            self._cited[source] = path is None or self.may_read(source, _front(path), path)\n")],
        AC3 + "test_a_row_citing_a_uid_with_no_record_is_withheld_even_from_a_permitted_reader",
        AC3 + "test_control_a_reader_who_may_see_the_cited_source_sees_the_row_whole"),
    "the-list-read-without-asking": (                     # F1: the decision list laid out for a reader it is hidden from
        [(CHECK, "    if not audience.sees([project_uid, list_uid]):\n", "    if False:\n")],
        AC3 + "test_a_caller_who_may_not_read_the_project_or_its_list_is_shown_none_of_it",
        AC3 + "test_a_permitted_operator_receives_the_closing_fingerprint"),
    "the-board-section-ignores-its-audience": (           # F1: the section names whatever member it is handed
        [(CHECK, '        if str(record.get("uid")) == uid and audience.may_read(uid, record, path):\n',
          '        if str(record.get("uid")) == uid:\n')],
        AC5 + "test_the_section_names_no_source_its_audience_may_not_see",
        AC5 + "test_control_an_audience_that_may_see_both_sees_both"),
    "the-listing-trusts-the-stored-state": (              # F2: the board's answer, but not the listing's
        [(CHECK, "    sources = {uid: dict(record, **{STATE_KEY: effective_state(root, record)})  # the one answer (F2)\n"
                 "               for uid, record in readable_sources().items()}\n",
          "    sources = readable_sources()\n")],
        AC4 + "test_the_listing_and_the_worksheet_give_the_boards_answer_for_a_changed_file",
        AC4 + "test_control_an_unchanged_checked_source_reads_checked_on_all_three"),
    "the-worksheet-prints-the-stored-state": (            # F2: `checked` beside a close that is refused
        [(CHECK, "            out(f\"  state {effective_state(root, record) or 'not marked'}  lines {len(lines)}  "
                 "{_dated(record)}\")\n",
          "            out(f\"  state {record.get(STATE_KEY) or 'not marked'}  lines {len(lines)}  {_dated(record)}\")\n")],
        AC4 + "test_the_listing_and_the_worksheet_give_the_boards_answer_for_a_changed_file",
        AC4 + "test_control_an_unchanged_checked_source_reads_checked_on_all_three"),
    # -- the closed title pattern (Talos, on the second review of the fix round) ------------------------------ #
    # The anchors of the next two follow the line as the longer-titles change rewrote it (the heading's words are now
    # the line-under-title shape's doubt words, inner hyphens split); each mutation is the same slip as before.
    "a-kind-word-anywhere-in-the-title": (                # "Meeting postponed — 2026-03-10" read as a meeting heading
        [(CHECK, '    return words[-1] in _KINDS and not _NOT_THIS_RECORD & {part for word in words[:-1] for part in '
                 'word.split("-")}\n',
          '    return bool(_KINDS & set(words)) and not _NOT_THIS_RECORD & {part for word in words[:-1] for part in '
          'word.split("-")}\n')],
        AC13 + "test_a_title_date_is_stated_only_in_the_closed_meeting_heading_shapes",
        AC13 + "test_control_the_closed_shapes_read_stated"),
    "the-next-meeting-is-this-meeting": (                 # "Last meeting, 3 March 2026" dates the note
        [(CHECK, '    return words[-1] in _KINDS and not _NOT_THIS_RECORD & {part for word in words[:-1] for part in '
                 'word.split("-")}\n',
          "    return words[-1] in _KINDS\n")],
        AC13 + "test_a_title_date_is_stated_only_in_the_closed_meeting_heading_shapes",
        AC13 + "test_control_the_closed_shapes_read_stated"),
    "any-number-of-words-before-the-kind": (              # "Board and staff meeting notes, 3 March 2026"
        [(CHECK, "    if not 1 <= len(words) <= most or not all(_WORD.fullmatch(word) for word in words):\n",
          "    if not words or not all(_WORD.fullmatch(word) for word in words):\n")],
        AC13 + "test_a_title_date_is_stated_only_in_the_closed_meeting_heading_shapes",
        AC13 + "test_control_the_closed_shapes_read_stated"),
    "a-date-opening-the-title-needs-no-kind": (           # "2026-03-03 deadline for the memo"
        [(CHECK, '        if not _meeting_words(rest.rstrip(), most=2):\n            return "doubt"\n',
          '        if False:\n            return "doubt"\n')],
        AC13 + "test_a_title_date_is_stated_only_in_the_closed_meeting_heading_shapes",
        AC13 + "test_control_the_closed_shapes_read_stated"),
    "words-may-follow-a-leading-dates-kind": (            # "2026-03-03 planning meeting moved"
        [(CHECK, "        if not _meeting_words(rest.rstrip(), most=2):\n",
          '        if not _meeting_words(" ".join(rest.split()[:2]), most=2):\n')],
        AC13 + "test_a_title_date_is_stated_only_in_the_closed_meeting_heading_shapes",
        AC13 + "test_control_the_closed_shapes_read_stated"),
    "a-later-email-dated-by-its-name": (                  # F3 note: a later Date header read as no header at all
        [(CHECK, '    return _not_ahead(mailed, today) or "doubt"\n', "    return _not_ahead(mailed, today)\n")],
        AC13 + "test_an_email_dated_after_the_filing_day_is_unknown_not_dated_by_its_file_name",
        AC13 + "test_control_a_title_date_a_date_line_and_an_email_header_read_stated"),
    "a-manifest-import-keeps-the-old-check": (            # F4: the preserved-sidecar path forgets the reset
        [(APPLY, "            checks.update(fields_for_new_content(self.studio_root, uid, source, front))\n",
          "            pass\n")],
        AC4 + "test_a_manifest_import_over_a_changed_filed_source_resets_its_check",
        AC4 + "test_control_a_manifest_import_over_an_unchanged_filed_source_keeps_its_check"),
    "a-receipt-of-another-project-closes": (              # F6: the receipt's project and list never compared
        [(CHECK, '        _same_project(root, source_uid, record, data, f"receipt {event_id}")\n', ""),
         (CHECK, '    _same_project(root, source_uid, record, receipt, "the scoped receipt")\n', "")],
        AC4 + "test_a_receipt_naming_another_project_or_another_list_closes_nothing",
        AC4 + "test_closing_moves_the_source_from_unchecked_to_checked_in_both_files"),
    "an-old-scoped-receipt-reads-as-current": (           # F6: a reset receipt read as the current version's
        [(CHECK, "    closed = (companion.get(VERSION_KEY) if effective_state(root, record) == CHECKED\n",
          "    closed = (companion.get(VERSION_KEY) if True\n")],
        AC4 + "test_a_scoped_receipt_read_after_a_reset_says_it_belongs_to_an_earlier_version",
        AC4 + "test_a_scoped_zero_proposal_receipt_survives_a_rebuild_for_an_authorized_reader"),
    "the-scoped-receipt-in-the-index-rows": (             # F6: the receipt kept on the record the index reads
        [(CHECK, "        import_pair.patch_pair(sidecar, entry, updates, sidecar_only=kept)\n",
          "        import_pair.patch_pair(sidecar, entry, {**updates, **kept})\n")],
        AC4 + "test_the_scoped_receipt_is_kept_out_of_the_index_rows",
        AC4 + "test_a_scoped_zero_proposal_receipt_survives_a_rebuild_for_an_authorized_reader"),
    "a-torn-pair-refused-for-ever": (                     # F6: a kill between the two placements, and no way back
        [(CHECK, "        state = _agreed(record, companion)  # a torn pair reads as not checked, and the write below repairs it\n",
          "        state = _agreed(record, companion)\n        if _torn(record, companion):\n"
          '            raise ValueError("the record and the companion disagree")\n')],
        AC4 + "test_a_retry_after_a_kill_between_the_two_file_writes_repairs_the_pair",
        AC4 + "test_control_a_retry_on_a_pair_that_agrees_writes_nothing"),
    "each-bring-batch-counts-its-own-ten": (              # F6: the bound per filing pass, not per bring
        [(INBOX, "        checking = Filing(studio, work_project, agent, tally=checks)\n",
          "        checking = Filing(studio, work_project, agent)\n"),
         (INBOX, "        receipt += checking.closing()  # '' with a caller's tally: the caller closes it after its last pass\n",
          "        receipt += checking.closing()\n        if checks is not None:\n"
          "            checks.lines.extend(checking.printed)\n")],
        AC12 + "test_one_bring_that_files_two_batches_prints_ten_check_lines_and_one_more_line_in_all",
        AC12 + "test_control_a_folder_of_ten_prints_ten_and_no_more_line"),
    "each-bring-batch-explains-again": (                  # F6: the same slip, on the one-time "no list" line
        [(INBOX, "        checking = Filing(studio, work_project, agent, tally=checks)\n",
          "        checking = Filing(studio, work_project, agent)\n"),
         (INBOX, "        receipt += checking.closing()  # '' with a caller's tally: the caller closes it after its last pass\n",
          "        receipt += checking.closing()\n        if checks is not None:\n"
          "            checks.lines.extend(checking.printed)\n")],
        AC2 + "test_one_bring_that_files_two_batches_explains_once",
        AC2 + "test_no_named_list_on_the_bring_route_explains_too"),
    "a-markdown-file-told-its-kind-cannot-be-read": (     # F6: the remedy for a .md that is not UTF-8
        [(CHECK, "    if Path(name).suffix.lower() in TEXT_SUFFIXES:\n        # A Markdown",
          "    if False:\n        # A Markdown")],
        AC6 + "test_a_markdown_or_text_file_that_is_not_utf8_is_told_so",
        AC6 + "test_a_type_the_extractor_cannot_read_is_not_promised_the_extractor"),
    # -- the second review of the fix round (Talos T127) ------------------------------------------------------ #
    "a-rebuilt-companion-keeps-the-check": (              # 1: the rebuild copies `checked` with no receipt to back it
        [(MOVE, "                if retained.get('decision_check') == 'checked':\n", "                if False:\n"),
         (MOVE, "            if recovered is not None and front(record).get('decision_check') == 'checked':\n",
          "            if False:\n")],
        AC4 + "test_a_companion_rebuilt_from_the_record_returns_a_checked_source_to_unchecked",
        AC4 + "test_control_a_move_that_keeps_its_companion_keeps_the_check_and_its_receipt"),
    "the-null-date-round-trip-unfixed": (                 # 2: a null date read as "remove", and removal refused
        [(MOVE, "                          and value is not None}\n", "                          }\n"),
         (PAIR, "        if (key in parsed.frontmatter) == (key in metadata) and parsed.frontmatter.get(key) == "
                "metadata.get(key):\n",
          "        if parsed.frontmatter.get(key) == metadata.get(key):\n")],
        AC4 + "test_a_relink_of_an_undated_source_with_a_lost_companion_completes",
        AC4 + "test_a_companion_rebuilt_from_the_record_returns_a_checked_source_to_unchecked"),
    "a-torn-pair-trusts-the-record": (                    # 4: the record's `checked` wins over the companion's reset
        [(CHECK, '    if state == CHECKED:\n        name = record.get("source_sidecar")\n',
          '    if False:\n        name = record.get("source_sidecar")\n')],
        AC4 + "test_a_pair_torn_the_other_way_reads_unchecked_everywhere_and_a_close_repairs_it",
        AC4 + "test_control_an_unchanged_checked_source_reads_checked_on_all_three"),
    "evidence-without-a-source-shown": (                  # 5: a mapping with no usable source read as "cites nothing"
        [(CHECK, '    return source if isinstance(source, str) and source else ""\n',
          "    return source if isinstance(source, str) and source else None\n")],
        AC3 + "test_evidence_that_names_no_source_is_withheld_even_from_a_permitted_reader",
        AC3 + "test_control_a_reader_who_may_see_the_cited_source_sees_the_row_whole"),
    "the-board-names-a-hidden-list": (                    # 6: the list uid printed to any board audience
        [(CHECK, "    shown = bool(list_uid) and audience.sees([list_uid])  # the list is named only to an audience that "
                 "may see it\n",
          "    shown = True\n")],
        AC5 + "test_the_section_does_not_name_a_list_its_audience_may_not_see",
        AC5 + "test_control_an_audience_that_may_see_the_list_is_told_its_uid"),
    "a-mounted-projection-carries-the-receipt": (         # 7: folder reconcile's projection copies the whole sidecar
        [(WALKER, "        'decision_check_receipt': '',\n", "")],
        AC4 + "test_a_mounted_projection_never_carries_the_scoped_receipt",
        AC4 + "test_the_scoped_receipt_is_kept_out_of_the_index_rows"),
    # -- Argus A225's gate on 476be1ecb4 ---------------------------------------------------------------------- #
    "a-second-check-overwrites-the-first": (              # AC4: the only proof of version 1 replaced by version 2's
        [(CHECK, "            kept[RECEIPT_KEY] = _with_receipt(companion, scoped)\n",
          "            kept[RECEIPT_KEY] = scoped\n")],
        AC4 + "test_a_second_completed_check_keeps_the_first_checks_receipt",
        AC4 + "test_control_one_check_keeps_one_receipt"),
    "a-retry-adds-a-second-copy": (                       # AC4: the repair re-adds the receipt it already kept
        [(CHECK, "    if receipt not in history:\n        history.append(receipt)\n",
          "    history.append(receipt)\n")],
        AC4 + "test_a_retry_after_a_kill_between_the_two_file_writes_repairs_the_pair",
        AC4 + "test_control_one_check_keeps_one_receipt"),
    "the-single-form-unreadable": (                       # AC4: the receipt object earlier builds wrote is dropped
        [(CHECK, "    kept = [kept] if isinstance(kept, dict) else kept\n", "")],
        AC4 + "test_a_receipt_in_the_single_form_already_written_stays_readable",
        AC4 + "test_control_one_check_keeps_one_receipt"),
    "a-folded-date-continuation-dropped": (               # AC13: the offset on the next line is lost
        [(CHECK, '            seen[-1] = (seen[-1][0], f"{seen[-1][1]} {line.strip()}".strip())\n', "")],
        AC13 + "test_a_folded_email_date_header_keeps_its_offset",
        AC13 + "test_control_the_same_header_on_one_line_keeps_its_offset"),
    "an-impossible-clock-accepted": (                     # AC13: 2026-03-03T25:30Z stored as stated
        [(CHECK, "    return (int(hour) <= 23 and int(minute) <= 59 and int(second or 0) <= 59\n",
          "    return True or (int(hour) <= 23 and int(minute) <= 59 and int(second or 0) <= 59\n")],
        AC13 + "test_an_impossible_explicit_time_is_unknown_on_every_route",
        AC13 + "test_control_a_possible_time_and_a_date_alone_keep_their_precision"),
    # -- Argus A225's pre-check of 2e548cd5a6 ----------------------------------------------------------------- #
    "an-impossible-email-offset-normalised": (            # "+0560" read as +06:00
        [(CHECK, '    if not date or not _valid_clock(f"T{clock}{offset}"):\n', "    if not date:\n")],
        AC13 + "test_an_impossible_email_offset_is_unknown",
        AC13 + "test_control_an_ordinary_half_hour_offset_is_kept"),
    "the-first-of-two-email-dates-taken": (               # two Date headers that disagree, the first believed
        [(CHECK, '    if len({" ".join(value.split()) for name, value in seen if name == key}) > 1:\n',
          "    if False:\n")],
        AC13 + "test_two_dates_that_disagree_are_unknown_on_every_route",
        AC13 + "test_control_one_folded_date_and_two_identical_dates_read_stated"),
    "the-first-of-two-date-keys-taken": (                 # the same slip in frontmatter
        [(CHECK, "            if len(set(stated)) > 1:\n", "            if False:\n")],
        AC13 + "test_two_dates_that_disagree_are_unknown_on_every_route",
        AC13 + "test_control_one_folded_date_and_two_identical_dates_read_stated"),
    "the-first-of-two-date-lines-taken": (                # the same slip on the Date: line route
        [(CHECK, '        if found not in (None, "doubt") and len(others) > 1:\n', "        if False:\n")],
        AC13 + "test_two_dates_that_disagree_are_unknown_on_every_route",
        AC13 + "test_control_one_folded_date_and_two_identical_dates_read_stated"),
    # -- Argus A226's gate on 2d0fd07572: a date is a whole value or nothing ----------------------------------- #
    "date-lines-compared-without-their-first-word": (     # "Date:2026-03-02" loses its value in the comparison
        [(CHECK, 'others = {" ".join(line.strip()[len("date:"):].split()) for line in block',
          'others = {" ".join(line.split()[1:]) for line in block')],
        AC13 + "test_the_a226_cases_hold_on_the_inbox_route",
        AC13 + "test_control_one_folded_date_and_two_identical_dates_read_stated"),
    "an-email-date-matched-by-its-start": (               # trailing words read past
        [(CHECK, "    match = _MAIL_DATE.fullmatch(value)\n", "    match = _MAIL_DATE.match(value)\n")],
        AC13 + "test_an_email_date_that_is_not_one_whole_value_is_unknown",
        AC13 + "test_control_an_email_date_keeps_exactly_what_it_states"),
    "email-headers-cut-at-sixty": (                       # a second Date far down a long header block unseen
        [(CHECK, "    for line in lines:\n        if not line.strip():\n",
          "    for line in lines[:60]:\n        if not line.strip():\n")],
        AC13 + "test_an_email_date_that_is_not_one_whole_value_is_unknown",
        AC13 + "test_control_an_email_date_keeps_exactly_what_it_states"),
    "a-minute-stamp-gains-seconds": (                     # a precision the source did not state
        [(CHECK, 'clock = f"{int(hour):02d}:{minute}" + (f":{second}" if second else "")',
          'clock = f"{int(hour):02d}:{minute}" + (f":{second or \'00\'}")')],
        AC13 + "test_control_an_email_date_keeps_exactly_what_it_states",
        AC13 + "test_an_email_date_that_is_not_one_whole_value_is_unknown"),
    "a-malformed-date-key-ignored": (                     # an unclosed quote passed over
        [(CHECK, "            if not all(keyed):\n                return None, UNKNOWN\n",
          "            keyed = [match for match in keyed if match]\n")],
        AC13 + "test_a_frontmatter_date_that_is_not_one_whole_value_is_unknown",
        AC13 + "test_control_a_whole_frontmatter_value_reads_stated"),
    "a-folded-month-looked-up-bare": (                    # a month only case folding matched raises mid-filing
        [(CHECK, "_valid(year, _MONTHS.get(month.lower(), 0), day)", "_valid(year, _MONTHS[month.lower()], day)")],
        AC13 + "test_a_month_only_the_case_folding_matches_is_unknown_not_a_crash",
        AC13 + "test_control_an_email_date_keeps_exactly_what_it_states"),
    "an-empty-date-key-ignored": (                        # an empty second key passed over
        [(CHECK, "            if len(set(stated)) > 1:\n",
          "            if len(set(filter(None, stated))) > 1:\n"),
         (CHECK, "                value = stated[0]\n",
          "                value = next(filter(None, stated))\n")],
        AC13 + "test_a_frontmatter_date_that_is_not_one_whole_value_is_unknown",
        AC13 + "test_control_a_whole_frontmatter_value_reads_stated"),
    # ── Argus A226's hold on 7e5c0db65a: a pair write whose index refresh failed ─────────────────────────────────
    "a-pending-index-said-as-an-open-check": (            # the report no longer says the pair IS checked
        [(CHECK, "        raise IndexPending(pending, landed=landed)\n",
          "        raise ValueError(f\"the decision-check state of {', '.join(pending)} is written; its index row is "
          "pending\")\n")],
        AC4 + "test_a_close_whose_index_refresh_failed_says_it_is_checked_and_a_retry_repairs_the_index",
        AC4 + "test_closing_moves_the_source_from_unchecked_to_checked_in_both_files"),
    "a-retry-of-a-checked-version-leaves-the-index": (    # "already checked" answered before the index row is looked at
        [(CHECK, "            repair_index(root, [source_uid])  # an earlier close whose index refresh failed: its row "
                 "follows now\n", "")],
        AC4 + "test_a_close_whose_index_refresh_failed_says_it_is_checked_and_a_retry_repairs_the_index",
        AC4 + "test_control_a_retry_on_a_pair_that_agrees_writes_nothing"),
    "every-retry-refreshes-the-index": (                  # the repair refreshes whether the row lags or not
        [(CHECK, "        stale = stale_index(root, records)\n", "        stale = sorted(records)\n")],
        AC4 + "test_control_a_retry_on_a_pair_that_agrees_writes_nothing",
        AC4 + "test_a_close_whose_index_refresh_failed_says_it_is_checked_and_a_retry_repairs_the_index"),
    "the-board-never-repairs-the-index": (                # the next render draws the pair and leaves the row stale
        [(CHECK, "            repair_index(root, [uid for uid in shown if uid not in failed])\n", "            pass\n")],
        AC11 + "test_a_board_render_whose_index_refresh_failed_says_what_persisted_and_the_next_repairs_it",
        AC11 + "test_a_preview_render_repairs_no_index_row"),
    "a-preview-render-repairs-the-index": (               # the repair taken outside `apply`
        [(CHECK, "    if apply:  # a preview render writes nothing, the pair included\n",
          "    repair_index(root, shown)\n    if apply:  # a preview render writes nothing, the pair included\n")],
        AC11 + "test_a_preview_render_repairs_no_index_row",
        AC11 + "test_a_board_render_whose_index_refresh_failed_says_what_persisted_and_the_next_repairs_it"),
    "a-pending-move-aborts-the-render": (                 # the board left as it was, the pair already moved
        [(CHECK, "        if failed and pending is None:\n            raise IndexPending(failed)\n"
                 "        if pending is not None:\n            pending.update(failed)\n",
          "        if failed:\n            raise IndexPending(failed)\n")],
        AC11 + "test_a_board_render_whose_index_refresh_failed_says_what_persisted_and_the_next_repairs_it",
        AC11 + "test_the_next_board_render_moves_it_and_lists_it_as_unchecked"),
    # -- four pasted date shapes (Metis G161, into v1.105; task f015b67e4413) ------------------------------------ #
    "a-memo-date-needs-a-clock": (                        # 1: "Date: 2 June 2026" in a header block read as no date
        [(CHECK, "    return _mail_stamp(value) or _client_stamp(value) or _calendar_date(value) or _iso_stamp(value)\n",
          "    return _mail_stamp(value) or _client_stamp(value) or _iso_stamp(value)\n")],
        AC13 + "test_an_email_date_with_no_clock_reads_its_calendar_date",
        AC13 + "test_pasted_mail_client_dates_read_stated"),
    "a-memo-date-read-by-its-start": (                    # 1: "Date: 2 June 2026 or so" read past its end
        [(CHECK, "    return iso if (start, end) == (0, len(value)) else None\n", "    return iso\n")],
        AC13 + "test_an_email_calendar_date_that_is_not_one_whole_value_is_unknown",
        AC13 + "test_an_email_date_with_no_clock_reads_its_calendar_date"),
    "a-client-date-matched-by-its-start": (               # 2: "... 10:00 AM GMT+2" read as GMT
        [(CHECK, "    match = _CLIENT_DATE.fullmatch(value)\n", "    match = _CLIENT_DATE.match(value)\n")],
        AC13 + "test_pasted_mail_client_near_misses_stay_unknown",
        AC13 + "test_pasted_mail_client_dates_read_stated"),
    "twelve-am-read-as-noon": (                           # 2: 12:05 AM stored as 12:05
        [(CHECK, '        hour = hour % 12 + (12 if half.lower() == "pm" else 0)\n',
          '        hour = hour + (12 if half.lower() == "pm" and hour != 12 else 0)\n')],
        AC13 + "test_a_twelve_hour_clock_is_converted_at_midnight_and_noon",
        AC13 + "test_a_zone_abbreviation_with_no_fixed_meaning_gives_no_offset"),
    "pm-not-added": (                                     # 2: 1:05 PM stored as 01:05
        [(CHECK, '        hour = hour % 12 + (12 if half.lower() == "pm" else 0)\n', "        hour = hour % 12\n")],
        AC13 + "test_a_twelve_hour_clock_is_converted_at_midnight_and_noon",
        AC13 + "test_a_zone_abbreviation_with_no_fixed_meaning_gives_no_offset"),
    "a-client-minute-stamp-gains-seconds": (              # 2: "at 10:00 AM" stored as 10:00:00
        [(CHECK, 'clock = f"{hour:02d}:{minute}" + (f":{second}" if second else "")',
          'clock = f"{hour:02d}:{minute}" + (f":{second or \'00\'}")')],
        AC13 + "test_pasted_mail_client_dates_read_stated",
        AC13 + "test_an_email_date_with_no_clock_reads_its_calendar_date"),
    "an-impossible-twelve-hour-clock-accepted": (         # 2: 13:00 PM and 0:30 AM read as times
        [(CHECK, "        if not 1 <= hour <= 12:\n            return None\n", "")],
        AC13 + "test_pasted_mail_client_near_misses_stay_unknown",
        AC13 + "test_a_twelve_hour_clock_is_converted_at_midnight_and_noon"),
    "a-loose-zone-given-an-offset": (                     # 2: BST given its summer offset, IST its Indian one
        [(CHECK, '_ZONES = {"gmt": "+0000",', '_ZONES = {"bst": "+0100", "ist": "+0530", "gmt": "+0000",')],
        AC13 + "test_a_zone_abbreviation_with_no_fixed_meaning_gives_no_offset",
        AC13 + "test_pasted_mail_client_dates_read_stated"),
    "any-word-after-the-clock-a-zone": (                  # 2: "10:00:00 AM TBC" read as a time in some zone
        [(CHECK, "        elif zone.lower() not in _LOOSE_ZONES or zone != zone.upper():\n            return None\n", "")],
        AC13 + "test_pasted_mail_client_near_misses_stay_unknown",
        AC13 + "test_a_zone_abbreviation_with_no_fixed_meaning_gives_no_offset"),
    "the-rfc-form-read-as-a-client-form": (               # 2: the client reader takes any RFC value it can, CEST too
        [(CHECK, "    if not (at or half or m2):\n        return None\n", "")],
        AC13 + "test_pasted_mail_client_near_misses_stay_unknown",
        AC13 + "test_pasted_mail_client_dates_read_stated"),
    "the-weekday-not-compared": (                         # 2 and 4: "Wed, Jun 2, 2026" believed
        [(CHECK, "    return number is not None and datetime.date.fromisoformat(iso).isoweekday() == number\n",
          "    return True\n")],
        AC13 + "test_pasted_mail_client_near_misses_stay_unknown",
        AC13 + "test_pasted_mail_client_dates_read_stated"),
    "the-forwarding-line-not-skipped": (                  # 2: Gmail's and Apple Mail's pasted blocks read as no block
        [(CHECK, "    if lines and _FORWARDED.fullmatch(lines[0].strip()):\n", "    if False:\n")],
        AC13 + "test_pasted_mail_client_dates_read_stated",
        AC13 + "test_an_email_date_with_no_clock_reads_its_calendar_date"),
    "date-and-sent-both-believed": (                      # 2: a Date and a Sent in one block, the Date taken
        [(CHECK, '    if "date" in headers and "sent" in headers:\n        return "doubt"\n', "")],
        AC13 + "test_pasted_mail_client_near_misses_stay_unknown",
        AC13 + "test_pasted_mail_client_dates_read_stated"),
    "a-sent-line-needs-no-block": (                       # 2: "From" and "Sent" alone read as Outlook's block
        [(CHECK, '(key == "sent" and not ({"to", "subject"} & set(headers)))', "False")],
        AC13 + "test_from_and_date_near_misses_stay_unknown",
        AC13 + "test_from_and_date_alone_read_stated"),
    "from-and-date-need-a-to-or-subject": (               # 3: the old rule kept, From plus Date read as no block
        [(CHECK, '    if "from" not in headers:\n        return None\n',
          '    if "from" not in headers or not ({"to", "subject"} & set(headers)):\n        return None\n')],
        AC13 + "test_from_and_date_alone_read_stated",
        AC13 + "test_an_email_date_with_no_clock_reads_its_calendar_date"),
    "the-line-under-the-title-never-read": (              # 4: the new reader written and not called
        [(CHECK, "        if found is None:\n            found = _under_title_date(lines, today)\n", "")],
        AC13 + "test_a_date_under_a_meeting_title_reads_stated",
        AC13 + "test_from_and_date_alone_read_stated"),
    "any-first-line-a-meeting-title": (                   # 4: "Venue options" over a date read as a meeting's
        [(CHECK, "    return words[-1] in _RECORD_KINDS and not _NOT_THIS_RECORD & set(words[:-1])\n",
          "    return True\n")],
        AC13 + "test_a_date_near_a_meeting_title_that_is_not_its_own_stays_unknown",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "a-deadline-title-a-meeting-title": (                 # 4: "Deadline notes", "Prior meeting" over a date
        [(CHECK, '_NOT_THIS_RECORD = _NOT_THIS_ONE | frozenset(("prior", "upcoming", "future", "deadline", '
                 '"deadlines", "due"))\n', "_NOT_THIS_RECORD = _NOT_THIS_ONE\n")],
        AC13 + "test_a_date_near_a_meeting_title_that_is_not_its_own_stays_unknown",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "a-date-further-down-under-the-title": (              # 4: the first date-only line anywhere, not the line under
        [(CHECK, "    at, line = filled[1]\n",
          "    at, line = next((pair for pair in filled[1:] if _day_line(pair[1])), filled[1])\n")],
        AC13 + "test_a_date_near_a_meeting_title_that_is_not_its_own_stays_unknown",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "a-date-in-a-sentence-under-the-title": (             # 4: "We met on 2 June 2026 and agreed." dates the note
        [(CHECK, '        return "doubt" if labelled or _looks_dated(line) else None\n',
          '        return "doubt" if labelled else next((span[2] for span in _date_spans(line)), None)\n')],
        AC13 + "test_a_date_near_a_meeting_title_that_is_not_its_own_stays_unknown",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "a-second-date-under-the-title-ignored": (            # 4: two dates that disagree, the first believed
        # The anchor follows the line as the meeting-line cure rewrote it (it compares the day, `day`, not `iso`).
        [(CHECK, "        if (again and _day_line(again.group(1)) != day) or _day_line(other.strip()) not in (None, day):\n",
          "        if False:\n")],
        AC13 + "test_a_date_near_a_meeting_title_that_is_not_its_own_stays_unknown",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "a-later-date-under-the-title-accepted": (            # 4: a date after the filing day
        [(CHECK, '    return _not_ahead(iso, today) or "doubt"\n', "    return iso\n")],
        AC13 + "test_a_date_near_a_meeting_title_that_is_not_its_own_stays_unknown",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    # 4, its meeting line (Argus A226's hold at 207d7797f4: "Thursday 4 June 2026, 7:00 pm, club room").
    "the-meeting-line-never-read": (                      # the new reader written and not called
        [(CHECK, "(_day_line(line) or _meeting_line(line))", "_day_line(line)")],
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "a-meeting-line-time-dropped": (                      # the line read, its clock thrown away: the date alone stored
        [(CHECK, "    return _clock_stamp(iso, hour, minute, second, half, zone)\n", "    return iso\n")],
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "the-day-compared-as-a-stamp": (                      # an agreeing Date line under a meeting line read as doubt
        [(CHECK, "    day = iso[:10]\n", "    day = iso\n")],
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "a-bare-space-before-the-clock": (                    # "4 June 2026 7:00 pm" read as the form
        [(CHECK, r"(.+?)(?:\s*,\s*|\s+at\s+)(\d{1,2})", r"(.+?)(?:\s*,\s*|\s+at\s+|\s+)(\d{1,2})")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "the-meeting-weekday-not-compared": (                 # "Wednesday 4 June 2026, 7:00 pm" believed
        [(CHECK, "    if not iso or not _weekday_agrees(weekday, iso):\n", "    if not iso:\n")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-one-digit-hour-read-as-24-hour": (                 # "7:00" with no AM or PM stored as morning
        [(CHECK, "    if not half and len(hour) == 1:\n        return None\n", "")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-deadline-after-the-clock-believed": (              # "7:00 pm, papers due" read as a place
        [(CHECK, "    if words & _NOT_A_PLACE or words & _DAY_AFTER_THE_CLOCK:\n",
          "    if words & _DAY_AFTER_THE_CLOCK:\n")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-change-after-the-clock-believed": (                # the list kept to deadlines: "postponed", "TBC" are places
        [(CHECK, ', "to",\n                          "till", "or"))\n', "))\n")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-final-full-stop-loses-the-date": (                 # "…, 7:00 pm, club room." read as no date
        [(CHECK, "    line = _unstopped(line)\n", "")],
        AC13 + "test_a_full_stop_ending_the_date_line_changes_nothing",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-later-line-keeps-its-full-stop": (                 # a second, different date ending in "." goes unseen
        [(CHECK, "    for other in map(_unstopped, map(str.strip, itertools.takewhile(str.strip, lines[at + 1:]))):\n",
          "    for other in map(str.strip, itertools.takewhile(str.strip, lines[at + 1:])):\n")],
        AC13 + "test_a_full_stop_ending_the_date_line_changes_nothing",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-meeting-line-keeps-its-own-narrower-words": (      # "7:00 pm, prior session" read as a place
        [(CHECK, "_NOT_A_PLACE = _NOT_THIS_RECORD | frozenset(", "_NOT_A_PLACE = _NOT_THIS_ONE | frozenset(")],
        AC13 + "test_a_meeting_line_naming_another_meeting_after_the_clock_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "following-and-not-after-the-clock-believed": (       # "7:00 pm, not held" read as a place
        [(CHECK, 'frozenset(("following", "previously", "by",', 'frozenset(("by",')],
        AC13 + "test_a_meeting_line_naming_another_meeting_after_the_clock_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-weekday-after-the-clock-believed": (               # "7:00 pm, Friday" read as a place
        [(CHECK, "    if words & _NOT_A_PLACE or words & _DAY_AFTER_THE_CLOCK:\n", "    if words & _NOT_A_PLACE:\n")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "any-text-after-the-clock-a-place": (                 # "club room, 9:00 pm" read as a place
        [(CHECK, '    if place is not None and not all(_VENUE.fullmatch(part.strip()) for part in place.split(",")):\n'
                 "        return None\n", "")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "one-venue-part-is-enough": (                         # "club room, date provisional" read as a place
        [(CHECK, "not all(_VENUE.fullmatch(part.strip())", "not any(_VENUE.fullmatch(part.strip())")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-title-weekday-not-compared": (                     # "Friday meeting" over a Thursday's date
        [(CHECK, '    if _title_weekday_disagrees(filled[0][1], iso):\n        return "doubt"\n', "")],
        AC13 + "test_a_weekday_in_the_meeting_part_of_a_title_must_agree_with_the_date",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "the-name-before-the-separator-read-as-the-day": (    # "Friday Club: planning meeting" loses its date
        [(CHECK, "_TITLE_SEPARATOR.split(text)[-1].lower())", "text.lower())")],
        AC13 + "test_a_weekday_in_the_meeting_part_of_a_title_must_agree_with_the_date",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "any-doubt-word-drops-the-file-name-date": (          # "Next steps" loses its file name's date
        [(CHECK, "    parts = _TITLE_SEPARATOR.split(text.lower())\n",
          '    if _NOT_THIS_RECORD & set(re.findall(r"[^\\W\\d_]+", text.lower())):\n        return True\n'
          "    parts = _TITLE_SEPARATOR.split(text.lower())\n")],
        AC13 + "test_ordinary_headings_keep_their_file_name_date_on_the_bring_route",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-doubted-date-in-the-title-ignored": (              # "Offsite: maybe Friday" over a dated file name
        [(CHECK, "        if _NOT_THIS_RECORD & set(said) and (_TITLE_DAYS & set(said) or _DAY_OF_MONTH.search(part)):\n"
                 "            return True\n", "")],
        AC13 + "test_a_dated_file_name_under_a_title_that_doubts_the_event_reads_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-called-off-part-ignored": (                        # "Planning meeting - cancelled" keeps its file name date
        [(CHECK, "    return named and any(said and set(said) <= _NOT_THIS_RECORD for said in words)\n",
          "    return False\n")],
        AC13 + "test_ordinary_headings_keep_their_file_name_date_on_the_bring_route",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-held-date-believed": (                             # "Pencilled planning meeting" over a date
        [(CHECK, '_NOT_THIS_RECORD |= frozenset(("pending", "awaiting", "hold", "pencilled", "penciled", "perhaps", '
                 '"possibly",\n                               "provisionally", "tentatively", "might", "postpone", '
                 '"cancel", "cancellation",\n                               "reschedule"))\n', "")],
        AC13 + "test_a_title_that_only_holds_or_may_move_the_meeting_leaves_its_date_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-doubted-event-believed": (                         # "Proposed meeting" over a date; "provisional room"
        [(CHECK, '_NOT_THIS_RECORD |= frozenset(("proposed", "provisional", "tentative", "unconfirmed", "possible", '
                 '"potential",\n                               "planned", "suggested", "maybe", "cancelled", '
                 '"canceled", "postponed", "rescheduled",\n                               "moved", "not", "tbc", '
                 '"tbd"))\n', "")],
        AC13 + "test_a_title_that_doubts_the_meeting_leaves_its_date_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-hyphen-hides-a-doubt-title": (                     # "Not-confirmed meeting" read as a meeting's title
        [(CHECK, '    if _NOT_THIS_RECORD & {part for word in words[:-1] for part in word.split("-")}:  '
                 '# "Not-confirmed meeting"\n        return False\n', "")],
        AC13 + "test_a_title_that_doubts_the_meeting_leaves_its_date_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-sentence-ending-in-a-venue-word-believed": (       # "7:00 pm, submissions at library" read as a place
        [(CHECK, '_NOT_A_PLACE |= frozenset(("at", "for", "of", "on", "in", "close", "closes", "closing"))\n', "")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-hyphen-hides-a-doubt-word": (                      # "7:00 pm, not-booked room" read as a place
        [(CHECK, 're.split(r"[\\s,-]+", f"{zone or \'\'} {place or \'\'}")',
          're.split(r"[\\s,]+", f"{zone or \'\'} {place or \'\'}")')],
        AC13 + "test_a_meeting_line_naming_another_meeting_after_the_clock_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-second-date-in-the-meeting-line-believed": (       # "7:00 pm, hall, 5 June 2026": the first date taken
        [(CHECK, "    if not match or len(_date_spans(line)) != 1 or _NUMERIC.search(line):\n",
          "    if not match or _NUMERIC.search(line):\n")],
        AC13 + "test_a_second_date_is_refused_even_by_a_wider_venue_rule",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "a-second-meeting-line-ignored": (                    # 7:00 pm, then 8:00 pm in the same block: the first believed
        [(CHECK, '        if _meeting_line(other.strip()) not in (None, iso):\n            return "doubt"\n', "")],
        AC13 + "test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    # -- longer meeting titles (Metis G161, into v1.105) ----------------------------------------------------- #
    "a-longer-title-never-split": (                       # "Garden Club: planning meeting" read as no title
        [(CHECK, "    parts = _TITLE_SEPARATOR.split(text)\n", "    parts = [text]\n")],
        AC13 + "test_a_longer_meeting_title_over_a_date_reads_stated",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "a-title-label-not-a-word": (                         # "Q3 planning meeting" read as no title
        [(CHECK, "    if not all(_WORD.fullmatch(word) or _LABEL.fullmatch(word) for word in words):\n",
          "    if not all(_WORD.fullmatch(word) for word in words):\n")],
        AC13 + "test_a_longer_meeting_title_over_a_date_reads_stated",
        AC13 + "test_a_date_under_a_meeting_title_reads_stated"),
    "any-words-before-the-separator-a-name": (            # "Bring papers to: planning meeting" read as a title
        [(CHECK, "(len(parts) == 2 and not _title_name(parts[0]))", "False")],
        AC13 + "test_a_longer_title_outside_the_shape_stays_unknown",
        AC13 + "test_a_longer_meeting_title_over_a_date_reads_stated"),
    "a-name-of-any-length": (                             # a five-word name before the colon read as a name
        [(CHECK, "    return 1 <= len(words) <= 4 and not _NOT_A_PLACE", "    return 1 <= len(words) and not _NOT_A_PLACE")],
        AC13 + "test_a_longer_title_outside_the_shape_stays_unknown",
        AC13 + "test_a_longer_meeting_title_over_a_date_reads_stated"),
    "a-doubt-word-in-the-name-believed": (                # "Proposed Club: planning meeting" read as a title
        [(CHECK, '    return 1 <= len(words) <= 4 and not _NOT_A_PLACE & {part.lower() for word in words for part in '
                 'word.split("-")}\n', "    return 1 <= len(words) <= 4\n")],
        AC13 + "test_a_doubt_word_on_either_side_of_a_title_separator_leaves_the_date_unknown",
        AC13 + "test_a_longer_meeting_title_over_a_date_reads_stated"),
    "two-separators-read-as-one": (                       # "Garden Club: planning meeting: notes" read as a title
        [(CHECK, "    if len(parts) > 2 or (len(parts) == 2 and not _title_name(parts[0])):\n",
          "    if len(parts) >= 2 and not _title_name(parts[0]):\n")],
        AC13 + "test_a_longer_title_outside_the_shape_stays_unknown",
        AC13 + "test_a_longer_meeting_title_over_a_date_reads_stated"),
    "a-label-beside-a-month-read": (                      # "4 June planning meeting" read as a title
        [(CHECK, "    return not (any(_LABEL.fullmatch(word) for word in words)\n"
                 "                and {word.lower() for word in words} & (set(_MONTHS) | set(_WEEKDAYS)))\n",
          "    return True\n")],
        AC13 + "test_a_longer_title_outside_the_shape_stays_unknown",
        AC13 + "test_a_longer_meeting_title_over_a_date_reads_stated"),
    "a-heading-doubt-word-believed": (                    # "# Proposed meeting 4 June 2026" read as stated
        [(CHECK, '    return words[-1] in _KINDS and not _NOT_THIS_RECORD & {part for word in words[:-1] for part in '
                 'word.split("-")}\n',
          "    return words[-1] in _KINDS and not _NOT_THIS_ONE & set(words[:-1])\n")],
        AC13 + "test_a_date_inside_a_heading_that_doubts_the_event_reads_unknown",
        AC13 + "test_control_the_closed_shapes_read_stated"),
    "a-doubting-title-dated-by-its-file-name": (          # "2026-02-03 proposed.txt" under "Tentative meeting"
        [(CHECK, '        if found is None and _doubting_title(first):\n            found = "doubt"\n', "")],
        AC13 + "test_a_dated_file_name_under_a_title_that_doubts_the_event_reads_unknown",
        AC13 + "test_an_email_dated_after_the_filing_day_is_unknown_not_dated_by_its_file_name"),
    "any-first-line-a-doubting-title": (                  # a first sentence with "not" in it loses its file's date
        [(CHECK, '    if not re.match(r"#{1,6}\\s", line.strip()) and (len(text.split()) > 8 or text.endswith(".")):\n'
                 "        return False\n", "")],
        AC13 + "test_a_dated_file_name_under_a_title_that_doubts_the_event_reads_unknown",
        AC13 + "test_an_email_dated_after_the_filing_day_is_unknown_not_dated_by_its_file_name"),
    "dotted-pm-not-read": (                               # "7:00 p.m." read as no clock
        [(CHECK, r"(?:\s*([ap]m|[ap]\.m\.))?", r"(?:\s*([ap]m))?")],
        AC13 + "test_a_clock_written_with_dots_reads_like_am_and_pm",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "dotted-pm-read-as-am": (                             # "7:00 p.m." stored as 07:00
        [(CHECK, '    half = half.replace(".", "") if half else half   # "p.m." is "pm"\n', "")],
        AC13 + "test_a_clock_written_with_dots_reads_like_am_and_pm",
        AC13 + "test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time"),
    "the-stop-of-pm-taken-for-a-full-stop": (             # "…, 7:00 p.m." loses its last dot and its date
        [(CHECK, '    if text.endswith("..") or re.search(r"(?<![^\\W_])[ap]\\.m\\.\\Z", text, re.I):\n',
          '    if text.endswith(".."):\n')],
        AC13 + "test_a_clock_written_with_dots_reads_like_am_and_pm",
        AC13 + "test_a_full_stop_ending_the_date_line_changes_nothing"),
    "a-double-stop-after-pm-read": (                      # "…, 7:00 p.m.." read as "7:00 p.m."
        [(CHECK, '    if text.endswith("..") or re.search(', "    if re.search(")],
        AC13 + "test_a_clock_written_with_dots_reads_like_am_and_pm",
        AC13 + "test_a_full_stop_ending_the_date_line_changes_nothing"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    # `tropo-import-batch.py refresh --studio-root <fixture>` mints its journal row's uid with the studio identity of
    # the TOOL's own tree, not the fixture's (found here; reported). A real Studio always has one, so the copy does too.
    identity = SRC.parents[1] / ".tropo" / "studio-identity.md"
    if identity.is_file():
        shutil.copyfile(identity, studio / ".tropo" / "studio-identity.md")
    return tools


def _run(tools: Path, test: str) -> "subprocess.CompletedProcess | None":
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done: "subprocess.CompletedProcess | None") -> int:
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


def _judged(tools: Path, test: str) -> int:
    """A verdict, with one retry of anything but a pass or a red by assertion: on a loaded machine a fixture can time
    out (independent review F9), and a timeout says nothing about the mutant. A second non-verdict stays one."""
    verdict = _verdict(_run(tools, test))
    if verdict == 2:
        print(f"  (retrying {test.rsplit('.', 1)[-1]}: not a pass and not a red by assertion)", flush=True)
        verdict = _verdict(_run(tools, test))
    return verdict


def every(only=None) -> int:
    chosen = {name: value for name, value in MUTATIONS.items() if not only or name in only}
    unknown = sorted(set(only or ()) - set(MUTATIONS))
    if unknown:
        print("no such mutation:", ", ".join(unknown))
        return 2
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f01588146fda-") as tmp:
        tools = _stage(Path(tmp))
        tests = sorted({test for _edits, test, pair in chosen.values() for test in (test, pair)})
        greens = [_judged(tools, test) for test in tests]
        print("baseline (unmutated copy):", "GREEN" if set(greens) == {0} else "NOT GREEN")
        if set(greens) != {0}:
            for test, verdict in zip(tests, greens):
                if verdict:
                    print("  not green:", test)
            return 2
        for name, (edits, test, pair) in chosen.items():
            originals = {}
            broken = None
            for rel, old, _new in edits:
                text = originals.get(rel)
                if text is None:
                    text = originals[rel] = (tools / rel).read_text(encoding="utf-8")
                if text.count(old) != 1:
                    broken = f"anchor appears {text.count(old)} times in {rel}: {old[:60]!r}"
                    break
            if broken:
                print(f"BROKEN MUTATION   {name}: {broken}")
                missed += 1
                continue
            for rel, old, new in edits:
                path = tools / rel
                path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
            try:
                verdict = _judged(tools, test)
                pair_verdict = _judged(tools, pair)
            finally:
                for rel, text in originals.items():
                    (tools / rel).write_text(text, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}  |  pair {pair.rsplit('.', 1)[-1]}", flush=True)
    print(f"mutations missed: {missed} of {len(chosen)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--only", action="append", default=[])
    args = parser.parse_args()
    if args.all or args.only:
        return every(args.only)
    parser.error("give --all or --only <name>")


if __name__ == "__main__":
    sys.exit(main())
