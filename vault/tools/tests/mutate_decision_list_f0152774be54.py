#!/usr/bin/env python3
"""Dev-spec f0152774be54 (a project's decision list, lane B steps 2, 3 and 4): the mutation harness.

Each mutation is a slip a person could make in this build, written as that person's slip. The harness copies the tools
and the tests into a throwaway directory, applies ONE named mutation, runs ONE named test there and reports its verdict.
The real tree is never edited. A mutation is CAUGHT only when its test goes red by assertion and its paired control,
in the same class, stays green; a red by error proves nothing and is never counted as caught.

    python3 -B tests/mutate_decision_list_f0152774be54.py --mutation NAME --test DOTTED.TEST
        exit 0 when the test passed, 1 when it failed BY ASSERTION, 2 when it errored, timed out, ran no test,
        or an anchor did not match exactly once.
    python3 -B tests/mutate_decision_list_f0152774be54.py --all
        the unmutated copy must be green, then every mutation must turn its own test red by assertion and leave
        its pair green; exit 0 only then.
    python3 -B tests/mutate_decision_list_f0152774be54.py --only NAME [--only NAME ...]
        as --all for the named mutations, with a baseline of their own tests and pairs.
    python3 -B tests/mutate_decision_list_f0152774be54.py --anchors
        every anchor appears exactly once in this tree; runs no test.
    python3 -B tests/mutate_decision_list_f0152774be54.py --list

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
T = "tests.test_project_decision_list_f0152774be54."
OPEN_VIEW = T + "DeclineAndTheOpenView."
NAMES = T + "ProjectNamesItsDecisionList."
RECORD = T + "RecordAndShow."
LIST_SHOW = T + "ListShowPrintsTheDecisionFields."
PREDATE = T + "ProjectsThatPredateTheList."
DATES = T + "DecisionDates."
LOCK = T + "RecordTakesTheListLockForTheWriteOnly."
JOIN = T + "NewListJoinsAProject."
EDIT = RECORD          # the editability cases run inside RecordAndShow, AC4's class
STATUSES = T + "StatusesOutsideTheFour."
ACCESS = RECORD        # so do the access and disclosure cases
PROPOSE = T + "ProposeWritesOnePointerRow."
REPEAT = T + "RepeatNamesTheExistingProposal."
MESSAGE = T + "OwnerMessageAndKeeperFallback."
CHECKED = T + "CheckedReceiptEvenAtZero."
# PREDATE and DATES above name the extended classes, which now carry step 3's cases too.
AC1 = T + "ConcurrentWritesKeepEveryRow."
AC2 = T + "InterruptedWriteLeavesTheOldFile."
AC14 = T + "LockIsNotHeldAcrossTheEmit."
AC15 = T + "ContentionFailsLoudly."
AC16 = T + "EventFollowsTheRename."
AC17 = T + "StaleTempFileIsHarmless."
AC12 = T + "BoardShowsPointersNotQuotes."
BOARD = "81e168d6.py"
# Argus A226's stale-proposal-warning ruling (8 December 2026).
ORDER = T + "SourceDateOrderIsClearOnly."
STALE = T + "ProposalWarnsOnAClearlyOlderSource."
# Step 4: accept and decline (AC7; AC8's decline half runs in OPEN_VIEW, AC8's own class).
ACCEPT = T + "AcceptIsOneGesture."
# AC21: a decisions list's change events (Argus A226, ac21-decision-change-events.md).
EVENTS = T + "DecisionListsSendChangeEvents."
REWRITE = T + "PlainRewriteWarnsAndIsJournalled."
# Increment 2: a new decision proposed from a filed source (AC19, AC20, and AC6's half).
NEW = T + "ProposeANewDecision."
NEW_BOARD = T + "BoardGroupsProposedNewDecisions."

#: tropo-list.py's one write under the list lock (step 1, task f01526afb440).
_WITH_LOCK = ("    with _list_lock(args, data_path):\n"
              "        rows = rebase(list_rows.read_rows(data_path))\n"
              "        _save(data_path, header, rows)\n")
_TEMPORARY = '    temporary = p.parent / f".{p.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp"\n'
_OPEN_TEMPORARY = "        handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)\n"

_GUESS_FROM_MEMBERS = (
    "    if not text:\n"
    "        files = Path(root) / 'vault' / 'files'\n"
    "        for path in sorted(files.glob('*.md')):\n"
    "            raw = path.read_text(encoding='utf-8', errors='replace')\n"
    "            if 'list_kind: decisions' not in raw:\n"
    "                continue\n"
    "            front = _front(path)\n"
    "            if project_uid in _members(front.get('member_of')):\n"
    "                text = str(front.get('uid'))\n"
    "                break\n")

# name -> (file under vault/tools, [(anchor, replacement), ...], the test it must turn red, its pair that must stay green)
MUTATIONS = {
    # Someone adds "superseded" to the shared finished set, so every working list now hides those rows.
    "status-added-to-the-shared-finished-set": (
        "lib/list_rows.py",
        [('FINISHED_STATUSES: frozenset[str] = frozenset({"done", "dropped"})\n',
          'FINISHED_STATUSES: frozenset[str] = frozenset({"done", "dropped", "superseded"})\n')],
        OPEN_VIEW + "test_CONTROL_a_working_list_with_the_same_rows_shows_them_all",
        OPEN_VIEW + "test_superseded_and_declined_leave_the_open_view_of_a_decisions_list"),
    # Someone makes the decisions finished set apply whatever the list's kind.
    "decision-finished-set-applied-to-every-kind": (
        "lib/list_rows.py",
        [("    if kind == DECISIONS_KIND:\n        return FINISHED_STATUSES | DECISION_FINISHED_STATUSES\n",
          "    return FINISHED_STATUSES | DECISION_FINISHED_STATUSES\n")],
        OPEN_VIEW + "test_CONTROL_an_ordinary_list_with_the_same_rows_shows_them_all",
        OPEN_VIEW + "test_superseded_and_declined_leave_the_open_view_of_a_decisions_list"),
    # Someone filters the open view with the shared set only and forgets the list's kind.
    "open-view-forgets-the-kind": (
        "tropo-list.py",
        [('        ordered = [r for r in ordered if str(r.get("item_status") or "") not in '
          'list_rows.finished_statuses(header)]\n', "")],
        OPEN_VIEW + "test_superseded_and_declined_leave_the_open_view_of_a_decisions_list",
        OPEN_VIEW + "test_CONTROL_a_working_list_with_the_same_rows_shows_them_all"),
    # Someone makes the lookup fall back to the first list among the members when the field is absent.
    "lookup-falls-back-to-the-first-member-list": (
        "lib/project_decisions.py",
        [("    text = \"\" if value is None else str(value).strip()\n    return text or None\n",
          "    text = \"\" if value is None else str(value).strip()\n" + _GUESS_FROM_MEMBERS + "    return text or None\n")],
        NAMES + "test_CONTROL_without_the_field_the_lookup_reports_not_named_and_never_guesses",
        NAMES + "test_the_list_is_found_by_its_name_in_a_project_with_forty_members"),
    # Someone finds the list among the members first and reads the field only when none is found.
    "lookup-reads-the-members-before-the-field": (
        "lib/project_decisions.py",
        [("    text = \"\" if value is None else str(value).strip()\n    return text or None\n",
          "    text = ''\n" + _GUESS_FROM_MEMBERS
          + "    text = text or ('' if value is None else str(value).strip())\n    return text or None\n")],
        NAMES + "test_the_list_is_found_by_its_name_in_a_project_with_forty_members",
        NAMES + "test_CONTROL_a_project_that_names_its_own_list_is_read"),
    # Someone drops the check that the named list belongs to the named project.
    "another-projects-list-followed": (
        "lib/project_decisions.py",
        [('    if project_uid not in _members(header.get("member_of")):\n', "    if False:\n")],
        NAMES + "test_a_project_that_names_another_projects_list_is_refused",
        NAMES + "test_CONTROL_a_project_that_names_its_own_list_is_read"),
    # Someone forgets to pass --member-of to the mint, so the list joins the inbox as before.
    "member-of-falls-to-the-inbox": (
        "tropo-list.py",
        [('    fill = {"member_of": [member_of]} if member_of else None\n', "    fill = None\n")],
        JOIN + "test_member_of_joins_the_named_project",
        JOIN + "test_CONTROL_without_the_flag_the_list_joins_what_it_joined_before"),
    # Someone prints the three fields but forgets the JSON.
    "json-forgets-the-three-fields": (
        "tropo-list.py",
        [('SHOW_JSON_KEYS = ("item_id", "item_text", "item_owner", "item_status", "item_relates_to", "item_evidence",\n'
          '                  "item_why")\n',
          'SHOW_JSON_KEYS = ("item_id", "item_text", "item_owner", "item_status")\n')],
        LIST_SHOW + "test_show_json_carries_the_seven_keys_for_every_row",
        LIST_SHOW + "test_show_prints_relates_to_evidence_and_why"),
    # Someone carries the keys in the JSON but forgets to print them.
    "text-forgets-the-three-fields": (
        "tropo-list.py",
        [('SHOWN_ROW_FIELDS = ("item_relates_to", "item_evidence", "item_why")\n', "SHOWN_ROW_FIELDS = ()\n")],
        LIST_SHOW + "test_show_prints_relates_to_evidence_and_why",
        LIST_SHOW + "test_show_json_carries_the_seven_keys_for_every_row"),
    # Someone writes the recorded decision as a proposal.
    "record-writes-a-proposal": (
        "lib/project_decisions.py",
        [('    row = {"item_text": text, "item_owner": owner, "item_status": "accepted"}\n',
          '    row = {"item_text": text, "item_owner": owner, "item_status": "proposed"}\n')],
        RECORD + "test_record_writes_one_accepted_row_with_text_owner_and_why",
        RECORD + "test_empty_text_is_refused_and_nothing_is_written"),
    # Someone forgets the empty-owner check.
    "empty-owner-accepted": (
        "lib/project_decisions.py",
        [('    owner = _required(owner, "--owner", "who owns the decision")\n', '    owner = str(owner or "")\n')],
        RECORD + "test_empty_owner_is_refused_and_nothing_is_written",
        RECORD + "test_record_writes_one_accepted_row_with_text_owner_and_why"),
    # Someone makes show create the list on first use, as record does.
    "show-creates-the-list": (
        "lib/project_decisions.py",
        [("    list_uid = named_list(root, project_uid)\n    if not list_uid:\n"
          '        return {"project": project_uid, "decision_list": None, "outcome": NOT_NAMED, "rows": []}\n',
          '    list_uid, _created = ensure_named_list(root, project_uid, author="researcher", viewer=viewer)\n')],
        PREDATE + "test_show_says_no_decision_list_is_named_and_files_nothing",
        PREDATE + "test_record_creates_joins_and_names_the_list_on_first_use"),
    # Someone creates the list on first record but never names it in the project record.
    "record-creates-but-never-names": (
        "lib/project_decisions.py",
        [('                                     project_path: project_text.encode("utf-8")},\n',
          "                                     },\n")],
        PREDATE + "test_record_creates_joins_and_names_the_list_on_first_use",
        PREDATE + "test_show_says_no_decision_list_is_named_and_files_nothing"),
    # Someone removes the index lock around creating a missing list.
    "index-lock-removed-around-creation": (
        "lib/project_decisions.py",
        [("    with index_surfaces.index_write_lock(root):\n"
          "        # Look again under the lock: another first record may have named the list meanwhile.\n",
          "    if True:\n"
          "        # Look again under the lock: another first record may have named the list meanwhile.\n")],
        PREDATE + "test_two_first_records_at_once_make_one_list_holding_both_rows",
        PREDATE + "test_record_creates_joins_and_names_the_list_on_first_use"),
    # Someone takes the lock but does not look again under it, so a writer that waited makes a second list.
    "no-second-look-under-the-lock": (
        "lib/project_decisions.py",
        [("        existing = named_list(root, project_uid)\n"
          "        if existing:\n"
          "            _require_list_access(root, project_uid, existing, viewer)\n"
          "            return existing, False\n"
          "        project_path = _require_editable_project(root, project_uid)\n",
          "        project_path = _require_editable_project(root, project_uid)\n")],
        PREDATE + "test_two_first_records_at_once_make_one_list_holding_both_rows",
        PREDATE + "test_record_creates_joins_and_names_the_list_on_first_use"),
    # Someone takes the Studio-wide index lock before looking for the list, on every record (F2).
    "index-lock-taken-before-looking": (
        "lib/project_decisions.py",
        [("    existing = named_list(root, project_uid)\n"
          "    if existing:\n"
          "        _require_list_access(root, project_uid, existing, viewer)\n"
          "        return existing, False\n"
          "    with index_surfaces.index_write_lock(root):\n",
          "    with index_surfaces.index_write_lock(root):\n")],
        T + "RecordTakesTheIndexLockOnlyToCreate.test_a_project_that_names_its_list_records_while_the_index_lock_is_held",
        T + "RecordTakesTheIndexLockOnlyToCreate.test_CONTROL_a_project_with_no_list_waits_for_the_index_lock_to_create_it"),
    # Someone checks the project's editability only when the list is created (F1).
    "editability-checked-only-at-creation": (
        "lib/project_decisions.py",
        [("    _require_editable_project(root, project_uid)\n    list_uid, created = ensure_named_list(",
          "    list_uid, created = ensure_named_list(")],
        EDIT + "test_an_archived_project_is_refused_even_when_it_names_its_list",
        EDIT + "test_an_archived_project_is_refused"),
    # Someone forgets adopt's read-only check (F1).
    "read-only-record-not-checked": (
        "lib/project_decisions.py",
        [("    if not path.stat().st_mode & 0o222:\n", "    if False:\n")],
        EDIT + "test_a_read_only_project_record_is_refused_and_keeps_its_mode",
        EDIT + "test_CONTROL_an_active_writable_local_project_records"),
    # Someone skips the shared editability rule and keeps only the read-only check (F1).
    "editability-rule-skipped": (
        "lib/project_decisions.py",
        [("        require_editable_work_source(front, path, Path(root))\n", "        pass\n")],
        EDIT + "test_an_archived_project_is_refused",
        EDIT + "test_CONTROL_an_active_writable_local_project_records"),
    # Someone appends the key even when an empty one is already there (F3).
    "empty-key-doubled": (
        "lib/project_decisions.py",
        [('    present = FIELD in dict(parse_markdown_bytes(project_text.encode("utf-8")).frontmatter)\n',
          "    present = False\n")],
        PREDATE + "test_an_empty_decision_list_field_is_filled_not_doubled",
        PREDATE + "test_CONTROL_a_record_without_the_key_gains_exactly_one"),
    # Someone prints a multi-line value raw in text show (F4).
    "multi-line-text-printed-raw": (
        "lib/project_decisions.py",
        [('    return text.replace("\\r\\n", "\\n").replace("\\r", "\\n").replace("\\n", "\\n" + CONTINUATION)\n',
          "    return text\n")],
        RECORD + "test_a_multi_line_text_cannot_print_a_line_that_looks_like_a_row",
        RECORD + "test_CONTROL_json_keeps_the_multi_line_text_as_stored"),
    # Someone warns about a wrong status but not about a missing one (F5).
    "missing-status-not-warned": (
        "lib/list_rows.py",
        [("        if status not in DECISION_STATUSES:\n", "        if status and status not in DECISION_STATUSES:\n")],
        STATUSES + "test_a_row_added_with_no_status_warns",
        STATUSES + "test_CONTROL_a_status_among_the_four_is_not_warned"),
    # Someone keeps the dates only for rows whose status has an in-force period (F5).
    "dates-dropped-for-other-statuses": (
        "lib/project_decisions.py",
        [('    view["item_accepted_at"] = row.get("item_accepted_at")\n'
          '    view["item_superseded_at"] = row.get("item_superseded_at")\n'
          '    view["in_force"] = in_force(row)\n',
          '    view["in_force"] = in_force(row)\n'
          '    if view["in_force"] is not None:\n'
          '        view["item_accepted_at"] = row.get("item_accepted_at")\n'
          '        view["item_superseded_at"] = row.get("item_superseded_at")\n')],
        STATUSES + "test_show_keeps_the_recorded_dates_whatever_the_status_says",
        STATUSES + "test_CONTROL_an_accepted_row_shows_its_period"),
    # Someone checks the project's audience in show but forgets the list's (ruling 4): in the one read gate.
    "show-skips-the-list-access": (
        "lib/project_decisions.py",
        [("    _require_access(root, viewer, [project_uid, list_uid], token, subject=subject)\n", "")],
        ACCESS + "test_a_caller_who_sees_the_project_and_not_its_list_is_refused_text_and_json",
        ACCESS + "test_CONTROL_a_permitted_caller_sees_the_rows_in_text_and_json"),
    # The same slip seen through a list reader: every tropo-list view of the list then reads it (Talos, decision 1).
    "gate-skips-the-access-for-list-readers": (
        "lib/project_decisions.py",
        [("    _require_access(root, viewer, [project_uid, list_uid], token, subject=subject)\n", "")],
        ACCESS + "test_every_tropo_list_view_refuses_a_caller_who_may_not_read_the_list_or_its_project",
        ACCESS + "test_CONTROL_tropo_list_show_shows_the_cited_row_to_a_caller_who_may_see_it"),
    # Someone lets tropo-list read a decisions list's stored rows itself, outside the gate (decision 1).
    "list-reader-bypasses-the-gate": (
        "tropo-list.py",
        [('    if header.get("list_kind") != list_rows.DECISIONS_KIND:\n'
          '        return list_rows.order_rows(rows, header.get("list_order"))\n',
          '    return list_rows.order_rows(rows, header.get("list_order"))\n')],
        ACCESS + "test_every_tropo_list_view_refuses_a_caller_who_may_not_read_the_list_or_its_project",
        ACCESS + "test_CONTROL_tropo_list_show_of_another_kind_of_list_is_unchanged"),
    # Someone keeps the record a decision row names, so a reader joins its live title, status and owner (decision 2).
    "decision-row-keeps-its-record": (
        "lib/project_decisions.py",
        [('JOINED_FIELDS = ("item_record",)\n', "JOINED_FIELDS = ()\n")],
        ACCESS + "test_a_decision_row_never_joins_the_record_it_names",
        ACCESS + "test_CONTROL_tropo_list_show_shows_the_cited_row_to_a_caller_who_may_see_it"),
    # Someone asks only about the project, never about the list it names, before record writes (ruling 4).
    "record-never-asks-about-the-list": (
        "lib/project_decisions.py",
        [("    existing = named_list(root, project_uid)\n"
          "    if existing:\n"
          "        _require_list_access(root, project_uid, existing, viewer)\n"
          "        return existing, False\n"
          "    with index_surfaces.index_write_lock(root):\n",
          "    existing = named_list(root, project_uid)\n"
          "    if existing:\n"
          "        _load(root, project_uid, existing)\n"
          "        return existing, False\n"
          "    with index_surfaces.index_write_lock(root):\n"),
         ("    _require_access(root, viewer, [project_uid, list_uid], project_uid)\n    wrapper, header, data_path",
          "    wrapper, header, data_path")],
        ACCESS + "test_a_caller_who_sees_the_project_and_not_its_list_is_refused_text_and_json",
        ACCESS + "test_CONTROL_a_permitted_caller_records"),
    # Someone forgets source disclosure in show: a row citing a source the caller may not see is printed whole.
    "disclosure-skipped": (
        "lib/project_decisions.py",
        [("    return header, [shown.row(row) for row in rows]\n",
          "    return header, [{k: v for k, v in row.items() if k not in JOINED_FIELDS} for row in rows]\n")],
        ACCESS + "test_a_caller_who_keeps_the_list_but_not_a_cited_source_sees_no_restricted_fact",
        ACCESS + "test_CONTROL_a_caller_who_may_see_the_cited_source_sees_the_row"),
    # The same slip seen through a list reader (the gate is the one place the rule lives).
    "disclosure-skipped-for-list-readers": (
        "lib/project_decisions.py",
        [("    return header, [shown.row(row) for row in rows]\n",
          "    return header, [{k: v for k, v in row.items() if k not in JOINED_FIELDS} for row in rows]\n")],
        ACCESS + "test_tropo_list_show_withholds_a_cited_source_the_caller_may_not_see",
        ACCESS + "test_CONTROL_tropo_list_show_shows_the_cited_row_to_a_caller_who_may_see_it"),
    # Someone withholds the stored text and forgets the reason and the evidence.
    "disclosure-withholds-the-text-only": (
        "lib/project_decisions.py",
        [('SOURCE_DERIVED = ("item_text", "item_why", "item_evidence")\n', 'SOURCE_DERIVED = ("item_text",)\n')],
        ACCESS + "test_a_caller_who_keeps_the_list_but_not_a_cited_source_sees_no_restricted_fact",
        ACCESS + "test_CONTROL_a_caller_who_may_see_the_cited_source_sees_the_row"),
    # Someone checks the project's write eligibility and forgets the existing list's (AC4 as amended).
    "read-only-list-not-checked": (
        "lib/project_decisions.py",
        [("    if not Path(wrapper).stat().st_mode & 0o222 or (Path(data_path).exists() and not os.access(data_path, os.W_OK)):\n",
          "    if False:\n")],
        EDIT + "test_a_writable_project_with_a_read_only_list_is_refused",
        EDIT + "test_CONTROL_an_active_writable_local_project_records"),
    # Someone births the list with the template's audience instead of the project's.
    "new-list-gets-the-template-audience": (
        "lib/project_decisions.py",
        [('              "extraction_scope": str(scope or "private"),\n',
          '              "extraction_scope": "argo-reference",\n')],
        ACCESS + "test_CONTROL_a_permitted_first_record_with_no_list_yet_succeeds",
        ACCESS + "test_a_caller_outside_a_project_with_no_list_creates_none"),
    # Someone forgets the caller's access to the project before a first record creates its list (ruling 4).
    "record-skips-the-project-access": (
        "lib/project_decisions.py",
        [("    _require_access(root, viewer, [project_uid], project_uid)\n    _require_editable_project(root, project_uid)\n",
          "    _require_editable_project(root, project_uid)\n")],
        ACCESS + "test_a_caller_outside_a_project_with_no_list_creates_none",
        ACCESS + "test_CONTROL_a_permitted_caller_records"),
    # Someone lets a list join any live record, not only a live project.
    "a-list-joins-a-record-that-is-not-a-project": (
        "lib/mint_fill.py",
        [("                if member_of_is_live is not None and not member_of_is_live(uid):\n",
          "                if type_name != 'list' and member_of_is_live is not None and not member_of_is_live(uid):\n")],
        JOIN + "test_member_of_a_live_record_that_is_not_a_project_is_refused_and_writes_nothing",
        JOIN + "test_member_of_joins_the_named_project"),
    # Someone births a decisions list without declaring its four statuses.
    "decisions-list-born-without-its-statuses": (
        "tropo-list.py",
        [('        return {"list_kind": kind, "list_statuses": list(list_rows.DECISION_STATUSES),\n'
          '                "list_order": "added"}\n',
          '        return {"list_kind": kind, "list_order": "added"}\n')],
        JOIN + "test_kind_decisions_is_born_with_its_four_statuses",
        JOIN + "test_member_of_joins_the_named_project"),
    # Someone shows the row's filing clock when the decision's start was never recorded.
    "filing-clock-for-a-missing-start": (
        "lib/project_decisions.py",
        [('    start = _recorded(row.get("item_accepted_at")) or UNKNOWN\n',
          '    start = (_recorded(row.get("item_accepted_at")) or _recorded(row.get("item_changed_at"))\n'
          '             or row.get("item_added_date") or UNKNOWN)\n')],
        DATES + "test_a_row_with_no_recorded_start_or_end_shows_unknown_never_the_filing_clock",
        DATES + "test_CONTROL_a_row_with_a_recorded_start_shows_it"),
    # Someone shows the row's last edit as the end of a superseded decision.
    "last-edit-for-a-missing-end": (
        "lib/project_decisions.py",
        [('        return {"from": start, "to": _recorded(row.get("item_superseded_at")) or UNKNOWN}\n',
          '        return {"from": start, "to": _recorded(row.get("item_superseded_at"))\n'
          '                or _recorded(row.get("item_changed_at")) or UNKNOWN}\n')],
        DATES + "test_a_row_with_no_recorded_start_or_end_shows_unknown_never_the_filing_clock",
        DATES + "test_show_exposes_the_in_force_period_in_text_and_json"),
    # Someone takes the field out of the tool-written set, so a later set can type over the start.
    "accepted-at-typed-by-a-later-edit": (
        "lib/list_rows.py",
        [('     "item_accepted_at", "item_superseded_at",\n', '     "item_superseded_at",\n')],
        DATES + "test_a_later_edit_leaves_the_period_intact",
        DATES + "test_record_stamps_item_accepted_at_from_the_utc_clock"),
    # Someone lets the caller supply the time.
    "caller-supplies-the-time": (
        "tropo-project.py",
        [('    decisions_record.add_argument("--why", default=None, help="one line of reason")\n',
          '    decisions_record.add_argument("--why", default=None, help="one line of reason")\n'
          '    decisions_record.add_argument("--accepted-at", default=None)\n')],
        DATES + "test_the_record_gesture_takes_no_timestamp_from_the_caller",
        DATES + "test_record_stamps_item_accepted_at_from_the_utc_clock"),
    # Someone stamps the date the row was filed instead of the clock's instant.
    "accepted-at-from-the-filing-date": (
        "lib/project_decisions.py",
        [('        row = {"item_id": f"r{number}", **row, "item_accepted_at": _stamp(_utc_now())}\n',
          '        row = {"item_id": f"r{number}", **row, "item_accepted_at": row["item_added_date"] + "T00:00:00Z"}\n')],
        DATES + "test_a_controlled_clock_is_the_stamp_exactly",
        DATES + "test_CONTROL_a_row_with_a_recorded_start_shows_it"),
    # Someone reads the rows before taking the lock.
    "rows-read-before-the-lock": (
        "lib/project_decisions.py",
        [("        with _list_lock(root, data_path):\n            fresh = list_rows.read_rows(data_path)\n",
          "        fresh = list_rows.read_rows(data_path)\n        with _list_lock(root, data_path):\n")],
        LOCK + "test_a_writer_landing_between_planning_and_the_lock_keeps_its_row",
        LOCK + "test_CONTROL_a_writer_alone_lands_one_row"),
    # Someone holds the lock across the rows-index refresh.
    "lock-held-across-the-index-refresh": (
        "lib/project_decisions.py",
        [('            list_rows.write_rows(data_path, list_rows.order_rows(fresh + [row], header.get("list_order")))\n'
          "        indexed = _refresh_index(root, list_uid)\n",
          '            list_rows.write_rows(data_path, list_rows.order_rows(fresh + [row], header.get("list_order")))\n'
          "            indexed = _refresh_index(root, list_uid)\n")],
        LOCK + "test_the_lock_is_free_during_the_index_refresh",
        LOCK + "test_CONTROL_the_lock_is_held_while_the_file_is_replaced"),
    # Someone takes the shared workspace lock instead of the list's own.
    "workspace-lock-instead-of-the-lists": (
        "lib/project_decisions.py",
        [("timeout_s=LOCK_TIMEOUT_S, path=held))\n", "timeout_s=LOCK_TIMEOUT_S))\n")],
        LOCK + "test_a_held_list_lock_refuses_the_write_loudly_and_writes_nothing",
        LOCK + "test_CONTROL_another_lists_held_lock_does_not_stop_the_write"),

    # ── step 3: propose, the owner message, checked (AC5, AC6, AC9, AC10, AC18, AC22) ──────────────────────────
    # Someone sends the owner message before the visibility check.
    "message-sent-before-the-visibility-check": (
        "lib/project_decisions.py",
        [("    _require_whole_source(_Audience(root), project_uid, list_uid, source, recipient)\n\n", "\n"),
         ('    if sent == "already sent":\n',
          "    _require_whole_source(_Audience(root), project_uid, list_uid, source, recipient)\n"
          '    if sent == "already sent":\n')],
        MESSAGE + "test_the_shared_log_never_carries_a_restricted_source",
        MESSAGE + "test_CONTROL_a_source_every_log_reader_may_see_is_sent_to_the_agent_owner"),
    # Someone writes the receipt before comparing the fingerprint.
    "receipt-written-before-the-fingerprint-is-compared": (
        "lib/project_decisions.py",
        [('    if str(fingerprint or "").strip() != now:\n', "    if False:\n")],
        CHECKED + "test_a_stale_fingerprint_writes_nothing_and_leaves_the_check_open",
        CHECKED + "test_CONTROL_the_current_fingerprint_closes"),
    # Someone puts the source uid on the shared log for a restricted source.
    "restricted-source-on-the-shared-log": (
        "lib/project_decisions.py",
        [("        ordinary = (audience.segment_allows(project, source)\n",
          "        ordinary = True or (audience.segment_allows(project, source)\n")],
        CHECKED + "test_a_source_narrower_than_the_log_keeps_one_scoped_receipt_and_no_shared_event",
        CHECKED + "test_CONTROL_the_same_check_on_a_public_source_writes_the_ordinary_event"),
    # Someone asks who reads the project and forgets who reads its list.
    "list-readers-forgotten": (
        "lib/project_decisions.py",
        [("                   if audience.sees(reader, [project]) or audience.sees(reader, [list_uid])]\n",
          "                   if audience.sees(reader, [project])]\n")],
        PROPOSE + "test_one_reader_of_the_list_excluded_from_the_source_is_refused",
        PROPOSE + "test_CONTROL_a_private_source_in_a_private_project_and_list_is_proposed"),
    # Someone checks that each reader may see the source's uid and skips the whole-source rule.
    "whole-source-rule-skipped": (
        "lib/project_decisions.py",
        [("        return not any(disclosure.declined(path) for path in paths)\n", "        return True\n")],
        PROPOSE + "test_a_visible_source_that_references_a_hidden_record_is_refused_neutrally",
        PROPOSE + "test_CONTROL_the_same_source_with_every_reader_permitted_is_proposed"),
    # NOT A MUTATION HERE, on purpose: "someone forgets the message's recipient". Deleting the recipient's own check
    # leaves every test green, because a recipient is always an agent with a vault/agents identity, and those
    # identities are among the shared log's readers, whose check refuses the same proposal. The recipient check is
    # kept as the spec's explicit clause; the log check subsumes it by construction (builder report, step 3).
    # Someone lets an audience that cannot be determined through.
    "unresolved-audience-passes": (
        "lib/project_decisions.py",
        [("    except Exception as exc:  # noqa: BLE001 - whatever cannot be determined refuses, in the one neutral "
          "sentence\n        raise DecisionListError(UNSAFE) from exc\n",
          "    except Exception:  # noqa: BLE001\n        return\n")],
        PROPOSE + "test_an_audience_that_cannot_be_resolved_is_refused",
        PROPOSE + "test_CONTROL_the_same_source_with_every_reader_permitted_is_proposed"),
    # Someone forgets to look for the existing proposal, so a repeat files a second one.
    "repeat-writes-a-second-proposal": (
        "lib/project_decisions.py",
        [('    """The open proposal that makes this one a repeat (AC6), or None: from this source against this row; or, for a\n',
          '    return None\n    """The open proposal that makes this one a repeat (AC6), or None: from this source against this row; or, for a\n')],
        REPEAT + "test_a_repeat_writes_nothing_and_names_the_existing_row",
        REPEAT + "test_CONTROL_a_different_source_against_the_same_row_writes_a_second_proposal"),
    # Someone makes the proposer the proposal's owner instead of the decision's owner.
    "proposer-becomes-the-owner": (
        "lib/project_decisions.py",
        [('    row = {"item_text": text, "item_owner": decision_owner, "item_status": "proposed",\n',
          '    row = {"item_text": text, "item_owner": actor, "item_status": "proposed",\n')],
        MESSAGE + "test_a_person_owner_under_an_agent_owned_project_falls_back_to_the_project_owner",
        MESSAGE + "test_an_agent_owner_gets_one_message"),
    # Someone hashes the whole file for the lines instead of taking the reader's slice hash.
    "slice-hash-not-the-readers": (
        "lib/project_decisions.py",
        [('            "lines_sha256": str(payload["slice_sha256"]), "source_sha256": str(payload["source_hash"])}\n',
          '            "lines_sha256": str(payload["source_hash"]), "source_sha256": str(payload["source_hash"])}\n')],
        PROPOSE + "test_one_proposed_row_pointing_at_the_accepted_row_with_the_readers_own_hashes",
        PROPOSE + "test_CONTROL_a_changed_source_byte_changes_the_recomputed_hash"),
    # Someone lets propose create the list, as record does.
    "propose-creates-the-list": (
        "lib/project_decisions.py",
        [("    list_uid = named_list(root, project_uid)\n    if not list_uid:\n"
          '        raise DecisionListError(f"project {project_uid}: {NOT_NAMED}. propose creates no list; ',
          "    list_uid, _made = ensure_named_list(root, project_uid, author=actor, viewer=viewer)\n    if not list_uid:\n"
          '        raise DecisionListError(f"project {project_uid}: {NOT_NAMED}. propose creates no list; ')],
        PREDATE + "test_propose_refuses_with_the_same_sentence_and_creates_no_list",
        PREDATE + "test_checked_reports_the_missing_list_and_writes_its_receipt_without_one"),
    # Someone writes no receipt when nothing was proposed.
    "no-receipt-at-zero": (
        "lib/project_decisions.py",
        [("    result.update(receipt=receipt)\n",
          "    result.update(receipt=receipt)\n    if not proposals:\n"
          '        return {**result, "outcome": "checked"}\n')],
        CHECKED + "test_a_permitted_zero_proposal_check_writes_the_ordinary_receipt",
        CHECKED + "test_a_receipt_with_a_proposal_names_it_and_the_case"),
    # Someone writes a fresh receipt on every retry.
    "retry-writes-a-second-receipt": (
        "lib/project_decisions.py",
        [("                event_id = _existing_receipt(root, receipt)\n", "                event_id = None\n")],
        # A closed version's retry is answered before the receipt step (F5); the reuse matters for a close whose
        # state write failed after its event was written, which the F4 case retries.
        CHECKED + "test_F4_a_persistence_failure_on_the_ordinary_path_prints_no_raw_exception",
        CHECKED + "test_a_permitted_zero_proposal_check_writes_the_ordinary_receipt"),
    # Someone shows the filing date when the source records no date of its own.
    "filing-date-as-the-source-date": (
        "lib/project_decisions.py",
        [("        date, basis = UNKNOWN, UNKNOWN\n",
          "        date, basis = _today(), \"inferred\"\n")],
        DATES + "test_CONTROL_an_undated_source_shows_unknown",
        DATES + "test_a_dated_source_shows_its_date_and_basis_on_the_proposal"),
    # Someone withholds a string evidence silently, never saying it is malformed.
    "malformed-evidence-not-reported": (
        "lib/project_decisions.py",
        [('            narrow["item_evidence_malformed"] = True\n', "            pass\n")],
        PROPOSE + "test_a_string_evidence_is_reported_as_malformed_by_the_reader_of_the_row",
        PROPOSE + "test_one_proposed_row_pointing_at_the_accepted_row_with_the_readers_own_hashes"),
    # Someone sends the message to the project's owner first.
    "ladder-upside-down": (
        "lib/project_decisions.py",
        [("    first = _agent(root, decision_owner)\n", "    first = _agent(root, project_owner)\n")],
        MESSAGE + "test_CONTROL_a_source_every_log_reader_may_see_is_sent_to_the_agent_owner",
        MESSAGE + "test_an_agent_owner_gets_one_message"),
    # Someone registers the receipt type without its data keys.
    "receipt-keys-not-declared": (
        "lib/event_types.py",
        [('    "tropo.project.decisions_checked": ("project", "source", "source_sha256", "list", "accepted_rows",\n'
          '                                        "proposals", "notified"),\n', "")],
        CHECKED + "test_the_receipt_type_is_registered_with_its_data_keys",
        CHECKED + "test_a_permitted_zero_proposal_check_writes_the_ordinary_receipt"),
    # ── Argus A225, step3-restricted-sources.md: the shared log's readership includes an unlisted reader ────────
    # Someone counts only the Studio's listed identities as the log's readers, so a receipt names a source the log's
    # unlisted reader may not know.
    "log-census-only-receipt": (
        "lib/project_decisions.py",
        [("    return audience.readers(public=True)\n", "    return audience.readers(public=False)\n")],
        CHECKED + "test_a_source_hidden_only_from_an_unlisted_log_reader_keeps_a_scoped_receipt",
        CHECKED + "test_CONTROL_the_same_source_permitted_to_every_log_reader_writes_the_ordinary_event"),
    # The same slip, seen from the owner message.
    "log-census-only-message": (
        "lib/project_decisions.py",
        [("    return audience.readers(public=True)\n", "    return audience.readers(public=False)\n")],
        MESSAGE + "test_a_source_hidden_only_from_an_unlisted_log_reader_refuses_the_owner_message",
        MESSAGE + "test_CONTROL_the_same_source_with_every_log_reader_permitted_is_sent"),
    # The same slip, seen from a board-only proposal's receipt.
    "log-census-only-board-only": (
        "lib/project_decisions.py",
        [("    return audience.readers(public=True)\n", "    return audience.readers(public=False)\n")],
        MESSAGE + "test_a_person_named_owner_with_no_endpoint_is_a_board_only_proposal",
        MESSAGE + "test_CONTROL_a_fallback_project_owner_message_on_a_permitted_source"),
    # Someone checks the decision owner's message against the log and forgets the fallback project owner's.
    "fallback-message-not-checked": (
        "lib/project_decisions.py",
        [("    _require_whole_source(_Audience(root), project_uid, list_uid, source, recipient)\n",
          "    _require_whole_source(_Audience(root), project_uid, list_uid, source,\n"
          "                          recipient if case == \"owner\" else None)\n")],
        MESSAGE + "test_a_fallback_project_owner_message_that_would_disclose_is_refused",
        MESSAGE + "test_CONTROL_a_fallback_project_owner_message_on_a_permitted_source"),
    # Someone demands a message endpoint for every owner, so a person-owned decision can take no proposal at all.
    "endpoint-required": (
        "lib/project_decisions.py",
        [('    return "undelivered", None\n', '    raise _Unresolved("no endpoint")\n')],
        MESSAGE + "test_a_person_named_owner_with_no_endpoint_is_a_board_only_proposal",
        MESSAGE + "test_CONTROL_a_fallback_project_owner_message_on_a_permitted_source"),
    # ── the independent read of aacf8e6bc4 (rv-s3-scratch/review.md), F1 to F7 ───────────────────────────────
    # F1: someone takes an agents/ folder alone for an agent, so a person's decision refuses every proposal.
    "folder-alone-is-an-agent": (
        "lib/project_decisions.py",
        [('            return {"name": name, "viewer": uid, "address": address}\n    return None\n',
          '            return {"name": name, "viewer": uid, "address": address}\n    raise _Unresolved(name)\n')],
        MESSAGE + "test_F1_a_name_with_an_agents_folder_and_no_identity_is_a_person_on_the_ladder",
        MESSAGE + "test_F1_CONTROL_an_agent_identity_with_its_folder_is_messaged_as_the_owner"),
    # F6: someone reads `metis-g91` as a name nobody has.
    "generation-not-read": (
        "lib/project_decisions.py",
        [("        generation = _GENERATION.match(name)\n", "        generation = None\n")],
        MESSAGE + "test_F6_an_owner_written_with_its_generation_is_that_agent",
        MESSAGE + "test_F6_CONTROL_a_hyphenated_person_name_stays_a_label"),
    # F2: someone reports a message that failed as sent.
    "failed-message-reported-as-sent": (
        "lib/project_decisions.py",
        [("    outcome.update(notified=\"undelivered\", intended=case, message=None,\n",
          "    outcome.update(notified=case, intended=case, message=None,\n")],
        MESSAGE + "test_F2_a_message_that_failed_is_said_truthfully_and_a_repeat_sends_it",
        MESSAGE + "test_F2_CONTROL_a_repeat_after_a_sent_message_sends_nothing"),
    # F2: someone makes a repeat answer "already proposed" and never send the message that was lost.
    "repeat-never-sends-the-lost-message": (
        "lib/project_decisions.py",
        [("    if recipient is None or row_id in _sent_messages(root, project, list_uid):\n", "    if True:\n")],
        MESSAGE + "test_F2_a_message_that_failed_is_said_truthfully_and_a_repeat_sends_it",
        MESSAGE + "test_F2_CONTROL_a_repeat_after_a_sent_message_sends_nothing"),
    # F3: someone leaves the not-refreshed refusal to the state writer, after the receipt event is written.
    "unrefreshed-refused-after-the-receipt": (
        "lib/project_decisions.py",
        [("    if project_check._recorded_fingerprint(record) != now:\n", "    if False:\n")],
        CHECKED + "test_F3_a_file_changed_and_not_refreshed_refuses_before_any_receipt",
        CHECKED + "test_CONTROL_the_current_fingerprint_closes"),
    # F4: someone prints the raw exception, with its paths, to the operator.
    "raw-exception-to-the-operator": (
        "lib/project_decisions.py",
        [('        return {**result, "outcome": "open", "said": f"{source}: {_open_reason(root, result, exc)}"}\n',
          '        return {**result, "outcome": "open", "said": f"{source}: its check stays open ({exc})"}\n')],
        CHECKED + "test_F4_a_persistence_failure_on_the_ordinary_path_prints_no_raw_exception",
        CHECKED + "test_CONTROL_the_current_fingerprint_closes"),
    # F5: someone lets a retry of a closed version write its receipt again.
    "retry-of-a-closed-version-writes-again": (
        "lib/project_decisions.py",
        [("    if state == project_check.CHECKED and record.get(project_check.VERSION_KEY) in (None, now):\n",
          "    if False:\n")],
        CHECKED + "test_F5_a_retry_is_answered_from_the_record_without_taking_the_receipt_path",
        CHECKED + "test_F5_CONTROL_a_first_close_after_a_new_decision_lists_it"),
    # F7: someone lets a proposal cite a source filed in another project.
    "source-from-another-project": (
        "lib/project_decisions.py",
        [("    _require_filed_here(root, project_uid, source)\n", "")],
        PROPOSE + "test_F7_a_source_filed_in_another_project_is_refused",
        PROPOSE + "test_F7_CONTROL_the_same_source_filed_in_this_project_is_proposed"),
    # ── Argus A226's hold on 7e5c0db65a: one proposal, one message; one version, one receipt; an index left pending ──
    # Someone drops the lock from the once-only helper, so two recoveries each look, find nothing and send.
    "once-lock-not-taken-for-the-message": (
        "lib/project_decisions.py",
        [("        stack.enter_context(lock_transaction.exclusive_workspace_lock(timeout_s=ONCE_TIMEOUT_S, path=held))\n",
          "        pass\n")],
        MESSAGE + "test_two_recoveries_of_a_lost_message_send_it_once",
        MESSAGE + "test_F2_CONTROL_a_repeat_after_a_sent_message_sends_nothing"),
    # The same slip, seen from two closes of one source version.
    "once-lock-not-taken-for-the-receipt": (
        "lib/project_decisions.py",
        [("        stack.enter_context(lock_transaction.exclusive_workspace_lock(timeout_s=ONCE_TIMEOUT_S, path=held))\n",
          "        pass\n")],
        CHECKED + "test_two_closes_of_one_version_at_once_keep_one_receipt",
        CHECKED + "test_CONTROL_the_current_fingerprint_closes"),
    # Someone routes the repeat through the once-only send and leaves the first send as it was.
    "first-send-bypasses-the-once": (
        "lib/project_decisions.py",
        [('    sent = _notify_once(root, viewer, recipient, outcome, project=project_uid, list_uid=list_uid, row=row["item_id"],\n'
          "                        relates_to=replaces, source=source, case=case)\n",
          "    event = _send_owner_message(root, viewer, recipient, project=project_uid, list_uid=list_uid,\n"
          '                                row=row["item_id"], relates_to=replaces, source=source, case=case)\n'
          '    outcome.update(message=event.get("id"), recipient=recipient["name"])\n'
          '    sent = "sent"\n')],
        MESSAGE + "test_a_repeat_while_the_first_send_waits_leaves_one_message",
        MESSAGE + "test_an_agent_owner_gets_one_message"),
    # Someone treats a wait that ran out as a message already sent, so the command exits 0 having sent nothing.
    "a-wait-that-ran-out-said-as-sent": (
        "lib/project_decisions.py",
        [("        _message_unsettled(outcome, recipient, row, case, busy.held)\n        return None\n",
          '        return "already sent"\n')],
        MESSAGE + "test_a_send_that_waits_out_another_says_the_row_is_written_and_sends_nothing",
        MESSAGE + "test_F2_CONTROL_a_repeat_after_a_sent_message_sends_nothing"),
    # Someone matches a receipt on every fact again, so a retry after a new decision writes a second one.
    "receipt-look-matches-every-fact": (
        "lib/project_decisions.py",
        [('        if all(event["data"].get(key) == receipt[key] for key in RECEIPT_IDENTITY):\n',
          '        if all(event["data"].get(key) == value for key, value in receipt.items()):\n')],
        CHECKED + "test_a_retry_after_a_new_decision_reuses_the_receipt_of_that_version",
        CHECKED + "test_F4_a_persistence_failure_on_the_ordinary_path_prints_no_raw_exception"),
    # Someone lets a close whose index refresh failed fall through to "its check stays open" again.
    "index-pending-said-as-open": (
        "lib/project_decisions.py",
        [("    except project_check.IndexPending as pending:  # the pair IS written: say what persisted, never \"stays open\"\n"
          "        return {**result, \"outcome\": project_check.CHECKED if pending.landed else \"already checked\",\n"
          "                \"index\": \"pending\", \"said\": f\"{source}: the receipt is kept, and {pending}\"}\n", "")],
        CHECKED + "test_an_index_failure_after_the_close_says_it_is_checked_and_a_retry_repairs_the_index",
        CHECKED + "test_CONTROL_the_current_fingerprint_closes"),
    # Someone answers a retry of a checked version before looking at its index row.
    "already-checked-retry-never-repairs": (
        "lib/project_decisions.py",
        [('        return {**result, **_index_followed(root, source, closed), **({"receipt_note": note} if note else {})}\n',
          '        return {**result, **closed, **({"receipt_note": note} if note else {})}\n')],
        CHECKED + "test_an_index_failure_after_the_close_says_it_is_checked_and_a_retry_repairs_the_index",
        CHECKED + "test_CONTROL_a_retry_whose_index_agrees_refreshes_nothing"),
    # Someone refreshes the index row on every retry, whether it lags or not.
    "already-checked-retry-always-refreshes": (
        "lib/project_check.py",
        [("        stale = stale_index(root, records)\n", "        stale = sorted(records)\n")],
        CHECKED + "test_CONTROL_a_retry_whose_index_agrees_refreshes_nothing",
        CHECKED + "test_an_index_failure_after_the_close_says_it_is_checked_and_a_retry_repairs_the_index"),
    # Someone drops the redraw, so a recorded decision waits for a second command to reach the board.
    "record-leaves-the-board-as-it-was": (
        "tropo-project.py",
        [('        receipt["board"] = refresh_board(root, project, renderer, slug)\n', "")],
        AC12 + "test_a_recorded_decision_is_on_the_board_without_a_second_command",
        AC12 + "test_each_decision_with_its_owner_and_its_proposal_as_a_pointer"),
    # Someone lets a failed redraw raise, so a saved decision reads as refused and gets recorded twice.
    "a-failed-redraw-reads-as-a-failed-record": (
        "tropo-project.py",
        [("    except (Exception, SystemExit) as exc:\n        saved, again = words()\n",
          "    except ZeroDivisionError as exc:\n        saved, again = words()\n")],
        AC12 + "test_a_board_that_cannot_render_leaves_one_saved_decision_and_names_the_retry",
        AC12 + "test_a_recorded_decision_is_on_the_board_without_a_second_command"),
    # Someone redraws after record only, so a proposal or a finished check does not show.
    "propose-leaves-the-board-as-it-was": (
        "tropo-project.py",
        [('        outcome["board"] = refresh_board(root, project, renderer, slug, lambda: proposed_words(outcome))\n', "")],
        AC12 + "test_a_proposal_is_on_the_board_without_a_second_command",
        AC12 + "test_a_recorded_decision_is_on_the_board_without_a_second_command"),
    "checked-leaves-the-board-as-it-was": (
        "tropo-project.py",
        [('    if any(item.get("outcome") in ("checked", "already checked") for item in result["sources"]):\n',
          "    if False:\n")],
        AC12 + "test_a_checked_source_leaves_the_boards_unchecked_list_without_a_second_command",
        AC12 + "test_a_recorded_decision_is_on_the_board_without_a_second_command"),
    # Someone reports the state from before the redraw, so a repaired row still says pending and exits 1.
    "checked-reports-the-state-before-the-redraw": (
        "tropo-project.py",
        [('        settle_index(root, result["sources"])\n', "")],
        AC12 + "test_an_index_row_the_redraw_repairs_is_not_reported_pending",
        AC12 + "test_a_checked_source_leaves_the_boards_unchecked_list_without_a_second_command"),
    # Someone calls a row repaired without looking, so a row that still lags reads as done.
    "a-pending-row-called-repaired-unread": (
        "tropo-project.py",
        [("            follows = project_check.index_follows(root, item[\"source\"])\n", "            follows = True\n")],
        CHECKED + "test_an_index_failure_after_the_close_says_it_is_checked_and_a_retry_repairs_the_index",
        AC12 + "test_an_index_row_the_redraw_repairs_is_not_reported_pending"),
    # Someone reads a missing index as an agreeing one.
    "an-absent-index-read-as-agreement": (
        "lib/project_check.py",
        [('    if path is None or not (Path(root) / "vault/00-index.jsonl").is_file():\n', "    if path is None:\n")],
        AC12 + "test_an_index_that_is_gone_or_lacks_the_row_is_never_read_as_refreshed",
        AC12 + "test_an_index_row_the_redraw_repairs_is_not_reported_pending"),
    # Someone warns for the batch as a whole, so a refused source is told not to be checked again.
    "a-refused-source-counted-as-saved": (
        "tropo-project.py",
        [('    saved = [item for item in items if item.get("outcome") in _RECEIPT_SAVED]\n', "    saved = list(items)\n")],
        AC12 + "test_a_mixed_batch_names_what_is_saved_and_what_still_needs_checking",
        AC12 + "test_a_checked_source_leaves_the_boards_unchecked_list_without_a_second_command"),
    # Argus A226's AC7 hold (8 December 2026): a person answers a proposal by name.
    # Someone resolves the answerer by records only, so an owner with no record cannot answer.
    "a-name-with-no-record-refused": (
        "tropo-project.py",
        [("        if not standalone_studio(root):\n", "        if True:\n")],
        ACCEPT + "test_a_person_with_no_record_accepts_their_own_proposal_by_name",
        ACCEPT + "test_the_minted_founder_accepts_by_name_as_the_principal"),
    # Someone matches principals by their fields and forgets that the founder mint writes the name in the title.
    "founder-title-not-read": (
        "tropo-project.py",
        [('                or name_key(fm.get("title")) == as_founder):\n', "                ):\n")],
        ACCEPT + "test_a_founder_whose_name_has_an_accent_or_an_apostrophe_accepts_by_it",
        OPEN_VIEW + "test_the_minted_founder_declines_by_slug_as_the_principal"),
    # Someone takes an ambiguous name as it was typed.
    "ambiguous-name-taken-as-typed": (
        "tropo-project.py",
        [("        if len(found) > 1:\n", "        if len(found) > 1:\n            found = []\n        if len(found) > 1:\n")],
        ACCEPT + "test_a_name_two_principals_share_is_refused_even_when_it_is_the_owners",
        ACCEPT + "test_a_person_with_no_record_accepts_their_own_proposal_by_name"),
    "mistyped-uid-taken-as-a-name": (
        "tropo-project.py",
        [("        if not name or governed_path.is_governed_uid_shape(name):\n", "        if not name:\n")],
        ACCEPT + "test_CONTROL_a_mistyped_uid_is_not_taken_for_a_name",
        ACCEPT + "test_a_person_with_no_record_accepts_their_own_proposal_by_name"),
    # Someone compares a uid the way a name is compared, so capitals or a stray separator answer for it.
    "uid-owner-compared-as-a-name": (
        "lib/project_decisions.py",
        [("    same = str if governed_path.is_governed_uid_shape(name) else name_key\n", "    same = name_key\n")],
        ACCEPT + "test_an_owner_recorded_as_a_uid_is_never_matched_as_a_name",
        ACCEPT + "test_a_person_with_no_record_accepts_their_own_proposal_by_name"),
    # Someone reads a slug as a name, so a name the slug merely resembles answers for the founder.
    "slug-compared-as-a-name": (
        "tropo-project.py",
        [("name.casefold() in {str(key).casefold() for key in keys", "wanted in {name_key(key) for key in keys")],
        ACCEPT + "test_a_name_that_only_looks_like_the_founders_slug_is_refused",
        ACCEPT + "test_the_minted_founder_accepts_by_name_as_the_principal"),
    "placeholder-slug-admitted": (
        "tropo-project.py",
        [(' if key and str(key) != "founder"}', " if key}")],
        ACCEPT + "test_the_placeholder_slug_is_nobodys_name",
        ACCEPT + "test_the_minted_founder_accepts_by_name_as_the_principal"),
    # Someone trusts the read rule alone, so a Studio with groups takes any name where everyone may read.
    "studio-with-groups-takes-a-bare-name": (
        "tropo-project.py",
        [("        if not standalone_studio(root):\n", "        if False:\n")],
        ACCEPT + "test_a_studio_with_groups_takes_no_bare_name_even_where_everyone_may_read",
        ACCEPT + "test_a_person_with_no_record_accepts_their_own_proposal_by_name"),
    "owner-name-compared-exactly": (
        "lib/project_decisions.py",
        [("    same = str if governed_path.is_governed_uid_shape(name) else name_key\n", "    same = str\n")],
        ACCEPT + "test_a_name_is_the_owners_whatever_its_case_spaces_or_hyphens",
        ACCEPT + "test_the_minted_founder_accepts_by_name_as_the_principal"),
    # Someone drops the break between words, so Ann Alee answers for Anna Lee.
    "word-break-erased": (
        "lib/project_decisions.py",
        [('    return " ".join(word for word in words if word)\n', '    return "".join(word for word in words if word)\n')],
        ACCEPT + "test_the_same_letters_broken_at_another_place_are_another_name",
        ACCEPT + "test_a_name_is_the_owners_whatever_its_case_spaces_or_hyphens"),
    "every-verb-takes-a-bare-name": (
        "tropo-project.py",
        [('        answering = args.decisions_verb in {"accept", "decline"}\n', "        answering = True\n")],
        ACCEPT + "test_CONTROL_the_other_verbs_still_refuse_a_name_with_no_record",
        ACCEPT + "test_a_person_with_no_record_accepts_their_own_proposal_by_name"),
    "decline-left-on-the-old-rule": (
        "tropo-project.py",
        [('        answering = args.decisions_verb in {"accept", "decline"}\n',
          '        answering = args.decisions_verb in {"accept"}\n')],
        OPEN_VIEW + "test_a_person_with_no_record_declines_their_own_proposal_by_name",
        ACCEPT + "test_a_person_with_no_record_accepts_their_own_proposal_by_name"),
    "board-command-name-unquoted": (
        "tropo-project.py",
        [("--as {shlex.quote(slug)} board", "--as {slug} board")],
        ACCEPT + "test_the_board_command_printed_after_an_answer_by_name_runs",
        ACCEPT + "test_a_person_with_no_record_accepts_their_own_proposal_by_name"),
    # Someone gives one instruction for two recoveries, so a lost answer is also told not to be run again.
    "a-lost-answer-told-not-to-rerun": (
        "tropo-project.py",
        [('    if outcome.get("message_error"):\n        return saved, ("The board command only redraws',
          '    if False:\n        return saved, ("The board command only redraws')],
        T + "AcceptIsOneGesture.test_a_lost_answer_and_a_failed_redraw_give_one_instruction_each",
        T + "AcceptIsOneGesture.test_accepting_answers_the_owner_message_as_final"),
    "an-unsent-message-told-not-to-repropose": (
        "tropo-project.py",
        [('    if outcome.get("message_error"):\n        return "the proposal IS recorded"',
          '    if False:\n        return "the proposal IS recorded"')],
        T + "AcceptIsOneGesture.test_an_unsent_proposal_message_and_a_failed_redraw_do_not_contradict",
        T + "AcceptIsOneGesture.test_accepting_answers_the_owner_message_as_final"),
    # Someone sends the owner message for a proposal that was settled while it was being filed.
    "a-settled-proposal-still-messaged": (
        "lib/project_decisions.py",
        [('                if status != "proposed":\n', "                if False:\n")],
        T + "AcceptIsOneGesture.test_a_proposal_settled_before_its_message_is_sent_gets_no_message",
        T + "AcceptIsOneGesture.test_accepting_answers_the_owner_message_as_final"),
    # Someone leaves the worksheet unmounted, so the printed check command does not run.
    "worksheet-not-mounted": (
        "tropo-project.py",
        [('    if args.decisions_verb == "check":\n', '    if args.decisions_verb == "check" and False:\n')],
        T + "PrintedCommandsRun.test_every_printed_command_runs",
        T + "PrintedCommandsRun.test_the_listing_and_the_record_command_printed_for_a_project_with_no_list_run"),
    # F1 and decision 1: someone sends every kind of list through the decisions gate.
    "gate-applied-to-every-kind-of-list": (
        "tropo-list.py",
        [('    if header.get("list_kind") != list_rows.DECISIONS_KIND:\n'
          '        return list_rows.order_rows(rows, header.get("list_order"))\n'
          "    from lib import project_decisions\n", "    from lib import project_decisions\n")],
        ACCESS + "test_CONTROL_tropo_list_show_of_another_kind_of_list_is_unchanged",
        ACCESS + "test_tropo_list_show_withholds_a_cited_source_the_caller_may_not_see"),
    # F2: someone asks the projection about a list before asking whether it exists.
    "dangling-list-said-as-an-access-refusal": (
        "lib/project_decisions.py",
        [("    if _missing(root, list_uid):\n        _load(root, project_uid, list_uid)\n", "")],
        NAMES + "test_a_project_that_names_a_list_that_does_not_exist_says_so_to_a_permitted_caller",
        NAMES + "test_CONTROL_a_project_that_names_its_own_list_is_read"),
    # F3 as ruled: someone lets the row's refusal after the list was created say "Nothing was written".
    "created-list-said-as-nothing-written": (
        "lib/project_decisions.py",
        [("        raise DecisionListError(_after_creation(project_uid, list_uid, why_not)) from exc\n", "        raise\n")],
        PREDATE + "test_a_row_that_cannot_be_written_after_creation_says_the_list_was_created",
        PREDATE + "test_record_creates_joins_and_names_the_list_on_first_use"),
    # A226's gate: someone looks for the file and then writes it, over a row that landed in between.
    "data-file-looked-for-then-written": (
        "lib/project_decisions.py",
        [("    path.parent.mkdir(parents=True, exist_ok=True)\n    try:\n        with open(path, \"x\", encoding=\"utf-8\"):\n"
          "            pass\n    except FileExistsError:\n        pass\n",
          "    if not path.exists():\n        list_rows.write_rows(path, [])\n")],
        PREDATE + "test_a_record_that_lands_while_the_empty_list_file_is_being_made_is_not_lost",
        PREDATE + "test_record_creates_joins_and_names_the_list_on_first_use"),
    # A226's gate: someone catches only the list's own refusals, so a full disk reaches the operator bare.
    "full-disk-on-the-first-row-said-bare": (
        "lib/project_decisions.py",
        [("    except (DecisionListError, OSError) as exc:\n", "    except DecisionListError as exc:\n")],
        PREDATE + "test_a_full_disk_after_creation_says_the_list_was_created",
        PREDATE + "test_a_row_that_cannot_be_written_after_creation_says_the_list_was_created"),
    "full-disk-on-the-empty-file-said-bare": (
        "lib/project_decisions.py",
        [("            raise DecisionListError(_after_creation(project_uid, prepared.uid, exc.strerror or str(exc))) from exc\n",
          "            raise\n")],
        PREDATE + "test_a_full_disk_after_creation_says_the_list_was_created",
        PREDATE + "test_record_creates_joins_and_names_the_list_on_first_use"),
    # R3 as ruled: someone makes the list's data file before its birth commits, so a kill leaves an unnamed one.
    "data-file-made-before-the-birth": (
        "lib/project_decisions.py",
        [("        output = io.StringIO()\n        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):\n"
          "            code = _tool(\"tropo-rebuild-index\")",
          "        create_data_file(root, prepared.uid)\n"
          "        output = io.StringIO()\n        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):\n"
          "            code = _tool(\"tropo-rebuild-index\")"),
         ("            create_data_file(root, prepared.uid)\n", "            pass\n")],
        PREDATE + "test_a_first_record_killed_in_the_birth_leaves_no_decision_outside_a_named_list",
        PREDATE + "test_record_creates_joins_and_names_the_list_on_first_use"),
    # F4: someone resolves the name across the whole index, not among the projects this caller may see.
    "hidden-project-resolved-before-access": (
        "tropo-project.py",
        [("        seen = project_decisions.visible_among(root, viewer, project_candidates(args.project, index))\n",
          "        seen = project_candidates(args.project, index)\n")],
        ACCESS + "test_a_hidden_project_and_a_name_that_matches_nothing_are_refused_alike",
        ACCESS + "test_CONTROL_a_permitted_caller_names_the_project_by_title"),
    # R4: someone counts every project with the title and asks about visibility only when one matches.
    "title-matched-across-hidden-projects": (
        "tropo-project.py",
        [("        seen = project_decisions.visible_among(root, viewer, project_candidates(args.project, index))\n",
          "        seen = project_candidates(args.project, index)\n"
          "        seen = seen if len(seen) != 1 else project_decisions.visible_among(root, viewer, seen)\n")],
        ACCESS + "test_a_hidden_project_sharing_a_title_changes_nothing_for_the_caller",
        ACCESS + "test_CONTROL_a_permitted_caller_names_the_project_by_title"),
    # F5: someone checks only that the list is among the project's, not that it is no other project's.
    "shared-list-followed": (
        "lib/project_decisions.py",
        [("    if any(_is_project(root, uid) for uid in _members(header.get(\"member_of\")) if uid != project_uid):\n",
          "    if False:\n")],
        NAMES + "test_a_list_that_is_a_member_of_two_projects_is_no_projects_list",
        NAMES + "test_CONTROL_a_project_that_names_its_own_list_is_read"),
    # F6: someone reads the list's state and not its status.
    "list-status-archived-not-checked": (
        "lib/project_decisions.py",
        [('    if str(header.get("state") or "") == "archived" or str(header.get("status") or "") == "archived":\n',
          '    if str(header.get("state") or "") == "archived":\n')],
        EDIT + "test_a_list_whose_status_is_archived_is_refused",
        EDIT + "test_CONTROL_an_active_writable_local_project_records"),
    # F6: someone forgets that a locked list takes no row.
    "list-locked-not-checked": (
        "lib/project_decisions.py",
        [('    if str(header.get("status") or "") == "locked":\n', "    if False:\n")],
        EDIT + "test_a_list_whose_status_is_locked_is_refused",
        EDIT + "test_CONTROL_an_active_writable_local_project_records"),
    # Step 1 (AC1): someone deletes the lock call from the write path and keeps the re-read and the replace.
    "lock-call-deleted": (
        "tropo-list.py",
        [(_WITH_LOCK, "    rows = rebase(list_rows.read_rows(data_path))\n    _save(data_path, header, rows)\n")],
        AC1 + "test_eight_concurrent_adds_land_while_each_replace_is_slow",
        AC1 + "test_CONTROL_a_single_writer_still_lands_and_is_fast"),
    # Step 1 (AC2): someone writes the rows into the data file in place, as the plain write did, before the temporary.
    "data-file-written-in-place-first": (
        "lib/list_rows.py",
        [(_OPEN_TEMPORARY, '        p.write_text(payload, encoding="utf-8")\n' + _OPEN_TEMPORARY)],
        AC2 + "test_a_writer_killed_between_the_temporary_file_and_the_rename_leaves_the_file_byte_identical",
        AC2 + "test_CONTROL_the_same_write_uninterrupted_changes_the_file"),
    # Step 1 (AC14): someone takes the lock without a with-block, so it is held to the end: across the emit.
    "lock-held-across-the-emit": (
        "tropo-list.py",
        [(_WITH_LOCK,
          "    _held = _list_lock(args, data_path)\n"
          "    _held.__enter__()\n"
          "    rows = rebase(list_rows.read_rows(data_path))\n"
          "    _save(data_path, header, rows)\n")],
        AC14 + "test_a_second_writer_waits_a_file_write_not_the_slowed_emit",
        AC14 + "test_CONTROL_a_second_writer_does_wait_while_the_lock_is_held"),
    # Step 1 (AC15): someone shortens the contention error to one that names no list.
    "contention-error-names-no-list": (
        "tropo-list.py",
        [("        raise _not_written(data_path, f\"another process held this list's lock ({held}) \"\n"
          "                                      f\"for {LIST_LOCK_TIMEOUT_S:g} seconds\") from exc\n",
          "        raise SystemExit(\"ERROR: another writer held the lock; nothing was written. \"\n"
          "                         \"Run the same command again.\") from exc\n")],
        AC15 + "test_the_error_names_the_list_and_the_file_hash_is_unchanged",
        AC15 + "test_CONTROL_the_same_writer_lands_once_the_lock_is_freed"),
    # Step 1 (AC16): someone sends the change event first and writes the row after it.
    "emit-before-the-rename": (
        "tropo-list.py",
        [(_WITH_LOCK,
          "    _early = (_send_change(list_uid, row, actor, actor_source)\n"
          "              if working and is_change and actor else None)\n" + _WITH_LOCK),
         ("    event_uid, error = _send_change(list_uid, row, actor, actor_source)\n"
          "    _refresh_release_pages(",
          "    event_uid, error = _early or _send_change(list_uid, row, actor, actor_source)\n"
          "    _refresh_release_pages(")],
        AC16 + "test_a_rename_that_fails_sends_no_event",
        AC16 + "test_CONTROL_one_landed_write_sends_exactly_one_matching_event"),
    # Step 1 (AC16): someone makes `set` with no field a no-op, so a lost event is never re-sent.
    "resend-is-a-no-op": (
        "tropo-list.py",
        [("    if not is_change:\n        if not change_id:\n", "    if not is_change:\n        if True:\n")],
        AC16 + "test_a_writer_killed_between_the_replace_and_the_emit_leaves_a_row_the_resend_sends",
        AC16 + "test_CONTROL_one_landed_write_sends_exactly_one_matching_event"),
    # Step 1 (AC17): someone names the temporary file like a data file.
    "temporary-named-like-a-list": (
        "lib/list_rows.py",
        [(_TEMPORARY, '    temporary = p.parent / f"{p.stem}.{os.getpid()}.{os.urandom(4).hex()}.jsonl"\n')],
        AC17 + "test_the_temporary_file_never_matches_the_list_data_pattern",
        AC17 + "test_CONTROL_a_write_with_no_leftover_lands_and_leaves_nothing_beside_the_file"),
    # Step 1 (AC17): someone gives the temporary file one fixed name, so a killed writer's leftover blocks the next.
    "temporary-name-fixed": (
        "lib/list_rows.py",
        [(_TEMPORARY, '    temporary = p.parent / f".{p.name}.tmp"\n')],
        AC17 + "test_a_leftover_temporary_file_does_not_stop_the_next_write",
        AC17 + "test_CONTROL_a_write_with_no_leftover_lands_and_leaves_nothing_beside_the_file"),
    # Step 1 (AC17): ...and, to get past the leftover, opens it for append: the next write carries the killed one's rows.
    "leftover-temporary-reused": (
        "lib/list_rows.py",
        [(_TEMPORARY, '    temporary = p.parent / f".{p.name}.tmp"\n'),
         (_OPEN_TEMPORARY, "        handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o666)\n")],
        AC17 + "test_every_list_reader_counts_the_same_rows_with_a_leftover_beside_the_file",
        AC17 + "test_CONTROL_a_write_with_no_leftover_lands_and_leaves_nothing_beside_the_file"),
    # Step 5 (AC12): someone shows a proposal's own words on the board, "for convenience", and an agent had quoted the
    # cited passage in them.
    "board-shows-the-proposals-words": (
        BOARD,
        [('    return f"{head} — proposed by {by}" + (f" on {when}" if when else "") + f" — {_evidence(row, cite)}"\n',
          '    return (f"{head} — proposed by {by}" + (f" on {when}" if when else "") + f" — {_evidence(row, cite)}"\n'
          '            + f" — {_flat(row.get(\'item_text\'))} — {_flat(row.get(\'item_why\'))}")\n')],
        AC12 + "test_the_board_carries_no_text_of_the_cited_passage_CONTROL_the_reader_does",
        AC12 + "test_each_decision_with_its_owner_and_its_proposal_as_a_pointer"),
    # Step 5 (AC12): someone reads the rows straight from the data file, around the one gate.
    "board-reads-around-the-gate": (
        BOARD,
        [("            _header, rows = project_decisions.readable_rows(root, reader, list_uid, project_uid=project_uid)\n",
          "            from lib import list_rows\n"
          "            rows = list_rows.read_rows(root / 'vault' / 'lists' / f'{list_uid}.jsonl')\n")],
        AC12 + "test_a_proposal_citing_a_source_a_reader_may_not_see_shows_no_pointer",
        AC12 + "test_each_decision_with_its_owner_and_its_proposal_as_a_pointer"),
    # Step 5 (AC12): someone flattens only \n and \r, so a Unicode line separator in a row starts a board line.
    "board-flattens-only-newlines": (
        BOARD,
        [('    return " ".join(_label(value).splitlines()).strip()\n', "    return _label(value).strip()\n")],
        AC12 + "test_no_row_can_forge_the_boards_structure",
        AC12 + "test_an_empty_list_prints_one_line"),
    # Step 5 (AC12): someone sorts the history oldest first.
    "board-history-oldest-first": (
        BOARD,
        [("        for row in sorted(history, key=ended, reverse=True):\n",
          "        for row in sorted(history, key=ended):\n")],
        AC12 + "test_superseded_and_declined_rows_are_a_short_history_newest_first",
        AC12 + "test_each_decision_with_its_owner_and_its_proposal_as_a_pointer"),
    # Step 5 (AC12): someone renders the decisions and forgets the proposals under them.
    "board-forgets-the-proposals": (
        BOARD,
        [('            if str(proposal.get("item_relates_to") or "") == str(row.get("item_id")):\n',
          "            if False:\n")],
        AC12 + "test_each_decision_with_its_owner_and_its_proposal_as_a_pointer",
        AC12 + "test_an_empty_list_prints_one_line"),
    # Argus A226 (stale-proposal-warning-ruling.md), point 2: someone reads a stated offset as UTC.
    "stale-offset-dropped": (
        "lib/project_decisions.py",
        [('            offset = timedelta(hours=hours, minutes=minutes) * (1 if zone[0] == "+" else -1)\n',
          "            offset = timedelta(0)\n")],
        ORDER + "test_an_offset_is_kept_in_both_directions",
        ORDER + "test_CONTROL_a_stated_utc_time_is_compared_as_written"),
    # Point 2: someone reads a date or time with no offset as UTC.
    "stale-unstated-offset-read-as-utc": (
        "lib/project_decisions.py",
        [("            return start - timedelta(hours=_ZONE_AHEAD), start + unit + timedelta(hours=_ZONE_BEHIND)\n",
          "            return start, start + unit\n")],
        ORDER + "test_a_time_without_an_offset_is_ambiguous_by_a_day",
        ORDER + "test_CONTROL_a_stated_utc_time_is_compared_as_written"),
    # Point 2: someone reads a calendar date as the UTC day.
    "stale-calendar-day-read-as-utc": (
        "lib/project_decisions.py",
        [("        if hour is None:\n            unit = timedelta(days=1)\n",
          "        if hour is None:\n            return start, start + timedelta(days=1)\n")],
        ORDER + "test_CONTROL_the_same_day_and_the_day_before_a_morning_acceptance_are_not",
        ORDER + "test_a_calendar_date_days_before_is_clearly_older"),
    # Point 2: someone reads -00:00 (offset unknown) as UTC.
    "stale-unknown-offset-read-as-utc": (
        "lib/project_decisions.py",
        [('        if zone is None or zone.replace(":", "") == "-0000":\n', "        if zone is None:\n")],
        ORDER + "test_a_time_without_an_offset_is_ambiguous_by_a_day",
        ORDER + "test_CONTROL_a_stated_utc_time_is_compared_as_written"),
    # Point 2: someone orders by where each value starts, so a same-day source reads as older.
    "stale-ordered-by-the-earliest-instant": (
        "lib/project_decisions.py",
        [("    return bool(source and accepted and source[1] <= accepted[0])\n",
          "    return bool(source and accepted and source[0] < accepted[0])\n")],
        ORDER + "test_CONTROL_the_same_day_and_the_day_before_a_morning_acceptance_are_not",
        ORDER + "test_a_calendar_date_days_before_is_clearly_older"),
    # Point 2: someone compares an inferred date (the file's name) as if the source stated it.
    "stale-inferred-date-compared": (
        "lib/project_decisions.py",
        [('    older = basis == "stated" and _clearly_older(date, accepted)\n',
          "    older = _clearly_older(date, accepted)\n")],
        STALE + "test_CONTROL_an_inferred_date_gives_no_warning",
        STALE + "test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason"),
    # Point 2: someone takes the pair's date without matching its recorded fingerprint to the cited version.
    "stale-version-not-matched": (
        "lib/project_decisions.py",
        [("    if not cited or facts[0] != facts[1] or facts[0][0] != cited:\n", "    if facts[0] != facts[1]:\n")],
        STALE + "test_CONTROL_a_source_whose_bytes_changed_after_filing_gives_no_warning",
        STALE + "test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason"),
    # Point 2: someone reads the record's date and never asks whether the companion agrees.
    "stale-companion-not-compared": (
        "lib/project_decisions.py",
        [("    if not cited or facts[0] != facts[1] or facts[0][0] != cited:\n",
          "    if not cited or facts[0][0] != cited:\n")],
        STALE + "test_CONTROL_a_malformed_or_disputed_stored_date_gives_no_warning",
        STALE + "test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason"),
    # Point 2: someone dates a legacy decision by its row's creation date.
    "stale-added-date-for-a-missing-accepted-time": (
        "lib/project_decisions.py",
        [('    accepted = target.get("item_accepted_at")\n',
          '    accepted = target.get("item_accepted_at") or target.get("item_added_date")\n')],
        STALE + "test_CONTROL_a_legacy_row_with_no_accepted_time_gives_no_warning",
        STALE + "test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason"),
    # Point 3: someone returns the warning and forgets to save the chronology with the proposal.
    "stale-note-not-saved": (
        "lib/project_decisions.py",
        [('            if note is not None:\n                row["item_note"] = note\n', "")],
        STALE + "test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason",
        STALE + "test_CONTROL_a_newer_source_gives_no_warning"),
    # Point 3: someone saves the note and the show projection drops it, as it drops every optional field.
    "stale-note-dropped-from-show": (
        "lib/project_decisions.py",
        [('    if "withheld" not in row and row.get("item_note") not in (None, ""):\n'
          '        view["item_note"] = row["item_note"]\n', "")],
        STALE + "test_the_owner_sees_the_chronology_on_show_text_and_json",
        STALE + "test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason"),
    # Point 3: someone keeps the note in the gate's narrow view and shows any note it carries (two lines: each layer
    # alone still withholds it).
    "stale-note-shown-to-a-withheld-viewer": (
        "lib/project_decisions.py",
        [('        narrow = {key: row.get(key) for key in CORE_KEYS + ("item_accepted_at", "item_superseded_at")}\n',
          '        narrow = {key: row.get(key) for key in CORE_KEYS + ("item_accepted_at", "item_superseded_at", '
          '"item_note")}\n'),
         ('    if "withheld" not in row and row.get("item_note") not in (None, ""):\n',
          '    if row.get("item_note") not in (None, ""):\n')],
        STALE + "test_a_viewer_withheld_from_the_source_sees_no_note",
        STALE + "test_the_owner_sees_the_chronology_on_show_text_and_json"),
    # Point 1: someone leaves the date rule off `decisions show`.
    "stale-cue-missing-from-show": (
        "lib/project_decisions.py",
        [('            "date_rule": _date_cue(project_uid, actor),\n', "")],
        STALE + "test_show_gives_the_date_rule_and_the_worksheet_before_a_proposal",
        STALE + "test_CONTROL_show_for_a_project_with_no_list_is_as_before"),
    # Point 3: someone shows the saved warning on the first proposal and not on a repeat.
    "stale-repeat-hides-the-saved-warning": (
        "lib/project_decisions.py",
        [('        outcome["date_warning"] = saved\n', "        pass\n")],
        STALE + "test_a_retry_shows_the_saved_warning_and_writes_one_proposal_and_one_message",
        STALE + "test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason"),
    # Point 3: someone returns the warning in the JSON and never prints it.
    "stale-warning-not-printed": (
        "tropo-project.py",
        [('        if outcome.get("date_warning"):  # Argus A226: said, and the proposal stands; its owner sees it on '
          'show\n', "        if False:\n")],
        STALE + "test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason",
        STALE + "test_CONTROL_a_newer_source_gives_no_warning"),
    # ── Step 4: accept and decline (AC7, AC8), each a slip a person could make in this build ──
    # The lock around the pair removed: someone writes the acceptance first and works out the supersession after it.
    "accept-writes-the-pair-in-two-steps": (
        "lib/project_decisions.py",
        [("            changed, instant, superseded = _changes(verb, fresh, row, reason=reason, project_uid=project_uid)\n",
          '            if verb == "accept":\n'
          "                list_rows.write_rows(data_path, [_accepted(r, _stamp(_utc_now())) if r is row else r "
          "for r in fresh])\n"
          "            changed, instant, superseded = _changes(verb, fresh, row, reason=reason, project_uid=project_uid)\n")],
        ACCEPT + "test_a_fault_between_the_two_changes_leaves_both_rows_as_they_were",
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant"),
    # Someone checks the target in the rows read before the lock, so a decision superseded meanwhile is superseded again.
    "accept-checks-the-target-read-before-the-lock": (
        "lib/project_decisions.py",
        [("            changed, instant, superseded = _changes(verb, fresh, row, reason=reason, project_uid=project_uid)\n",
          "            changed, instant, superseded = _changes(verb, rows_then, row, reason=reason, "
          "project_uid=project_uid)\n")],
        ACCEPT + "test_two_accepts_on_one_target_overlapping_the_second_refuses",
        ACCEPT + "test_accept_one_of_two_proposals_then_the_other_refuses_and_the_end_time_stays"),
    # Someone lets any named actor through once the owner does not match.
    "accept-actor-rule-skipped": (
        "lib/project_decisions.py",
        [("    if _answers_to(root, owner, actor=actor, viewer=viewer, asserted=asserted):\n        return \"owner\"\n"
          "    raise DecisionListError(\n",
          "    return \"owner\"\n    raise DecisionListError(\n")],
        ACCEPT + "test_a_wrong_actor_is_refused_and_nothing_is_written",
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant"),
    # Someone takes the first human principal as THE principal when the Studio has several.
    "any-human-passes-as-the-principal": (
        "lib/project_decisions.py",
        [("    return found[0] if len(found) == 1 else None\n", "    return found[0] if found else None\n")],
        ACCEPT + "test_CONTROL_with_two_human_principals_nobody_passes_as_the_principal",
        ACCEPT + "test_the_studio_principal_accepts_a_proposal_it_does_not_own"),
    # Someone checks the owner only, so the Studio principal can never accept.
    "principal-never-passes": (
        "lib/project_decisions.py",
        [("    if principal and str(viewer or \"\") == str(principal):\n        return \"principal\"\n",
          "    if False:\n        return \"principal\"\n")],
        ACCEPT + "test_the_studio_principal_accepts_a_proposal_it_does_not_own",
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant"),
    # Someone reads the clock again for the decision's end, so its end and its successor's start differ.
    "two-clocks-for-the-pair": (
        "lib/project_decisions.py",
        [('    return {**row, "item_status": "superseded", "item_superseded_at": instant, "item_changed_at": instant}\n',
          '    return {**row, "item_status": "superseded", "item_superseded_at": _stamp(_utc_now()), '
          '"item_changed_at": instant}\n')],
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant",
        ACCEPT + "test_a_proposal_that_replaces_nothing_is_accepted_alone"),
    # Someone builds increment 2's acceptance as a replacement too, so a new decision cannot be accepted.
    "accept-requires-a-target": (
        "lib/project_decisions.py",
        [("    target = None\n    if target_id:\n", "    target = None\n    if True:\n")],
        ACCEPT + "test_a_proposal_that_replaces_nothing_is_accepted_alone",
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant"),
    # Someone checks that the proposal is open nowhere, so a declined proposal or a recorded decision is accepted.
    "a-settled-row-settled-again": (
        "lib/project_decisions.py",
        [('    if planned.get("item_status") != "proposed":\n        return _not_open(',
          "    if False:\n        return _not_open("),
         ('        if row.get("item_status") != "proposed":\n            settled = row',
          "        if False:\n            settled = row")],
        ACCEPT + "test_a_declined_proposal_or_a_recorded_decision_cannot_be_accepted",
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant"),
    # Someone changes the rows and forgets the owner message, which then reads as unanswered for ever.
    "settle-leaves-the-message-open": (
        "lib/project_decisions.py",
        [("    _close_message(root, viewer, outcome, project=project_uid, list_uid=list_uid, row=proposal, "
          "result=result)\n", "")],
        ACCEPT + "test_accepting_answers_the_owner_message_as_final",
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant"),
    # Someone answers without the proposal's once-lock, so two runs of one accept each answer the message.
    "answer-not-under-the-once-lock": (
        "lib/project_decisions.py",
        [('    with _once(root, "proposal", list_uid, row):\n        message = _sent_message(root, project, list_uid, row)\n'
          "        if message is None:\n            return \"none sent\", None\n",
          "    with contextlib.nullcontext():\n        message = _sent_message(root, project, list_uid, row)\n"
          "        if message is None:\n            return \"none sent\", None\n")],
        ACCEPT + "test_two_runs_of_one_accept_overlapping_change_the_rows_once_and_answer_once",
        ACCEPT + "test_accepting_answers_the_owner_message_as_final"),
    # Someone lets a failed answer raise, so rows that ARE changed read as a refused accept.
    "a-failed-answer-raises": (
        "lib/project_decisions.py",
        [("    except Exception as exc:  # noqa: BLE001 - the rows ARE written; say so, never REFUSED\n",
          "    except ZeroDivisionError as exc:\n")],
        ACCEPT + "test_a_failed_answer_says_the_rows_are_changed_and_the_same_command_answers_it",
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant"),
    # Someone drops the redraw, so an acceptance waits for a second command to reach the board.
    "accept-leaves-the-board-as-it-was": (
        "tropo-project.py",
        [('    outcome["board"] = refresh_board(root, project, renderer, slug, lambda: settled_words(outcome))\n', "")],
        ACCEPT + "test_the_board_shows_the_acceptance_without_a_second_command",
        ACCEPT + "test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant"),
    # Someone declines and forgets to keep why.
    "decline-keeps-no-reason": (
        "lib/project_decisions.py",
        [('    return {**row, "item_status": "declined", "item_close_reason": reason, "item_done_date": instant[:10],\n',
          '    return {**row, "item_status": "declined", "item_done_date": instant[:10],\n')],
        OPEN_VIEW + "test_decline_sets_declined_with_its_reason_and_the_accepted_row_is_unchanged",
        OPEN_VIEW + "test_superseded_and_declined_leave_the_open_view_of_a_decisions_list"),
    # Someone writes the decline reason onto the decision the proposal was against.
    "decline-writes-the-decision": (
        "lib/project_decisions.py",
        [('        return {str(row["item_id"]): _declined(row, reason, instant)}, instant, None\n',
          '        target = next(r for r in fresh if str(r.get("item_id")) == str(row.get("item_relates_to")))\n'
          '        return {str(row["item_id"]): _declined(row, reason, instant),\n'
          '                str(target["item_id"]): {**target, "item_why": reason}}, instant, None\n')],
        OPEN_VIEW + "test_decline_sets_declined_with_its_reason_and_the_accepted_row_is_unchanged",
        OPEN_VIEW + "test_a_declined_proposal_leaves_the_open_view_and_its_message_is_answered"),
    # Someone shows the decline reason whatever the gate withheld (two lines: each layer alone still withholds it).
    "close-reason-shown-to-a-withheld-viewer": (
        "lib/project_decisions.py",
        [('        narrow = {key: row.get(key) for key in CORE_KEYS + ("item_accepted_at", "item_superseded_at")}\n',
          '        narrow = {key: row.get(key) for key in CORE_KEYS + ("item_accepted_at", "item_superseded_at", '
          '"item_close_reason")}\n'),
         ('    if "withheld" not in row and row.get("item_close_reason") not in (None, ""):\n',
          '    if row.get("item_close_reason") not in (None, ""):\n')],
        OPEN_VIEW + "test_a_viewer_withheld_from_the_cited_source_sees_no_decline_reason",
        OPEN_VIEW + "test_CONTROL_a_viewer_who_may_see_the_source_sees_the_decline_reason"),
    # ── AC21: change events for a decisions list (Argus A226's ruling) ──
    # Someone sends a working list's change without its send lock, as before task f015a0d57277: the double send.
    "working-send-without-the-change-lock": (
        "tropo-list.py",
        [("        with list_rows.change_lock(STUDIO, change_id, LIST_LOCK_TIMEOUT_S):\n"
          "            already = _find_change_event(change_id)\n",
          "        with ExitStack():\n"
          "            already = None\n")],
        EVENTS + "test_a_working_list_change_re_sent_in_its_window_is_sent_once",
        EVENTS + "test_CONTROL_a_working_list_change_whose_event_is_lost_is_still_re_sent_by_its_maker"),
    # Someone takes a decisions change's send lock only at the send, so a re-send in the window cannot tell it is in
    # flight and sends it too.
    "decisions-send-lock-not-held-from-the-write": (
        "lib/project_decisions.py",
        [('        stack.enter_context(list_rows.change_lock(root, record["change_id"], 0.0))\n',
          "        pass\n")],
        EVENTS + "test_same_row_contention_two_actors_each_change_sent_once_and_none_refused",
        EVENTS + "test_an_interrupted_send_survives_a_later_write_and_its_maker_re_sends_it_once"),
    # Someone writes a set's change record over the row's earlier ones, losing a change the log still owes.
    "a-later-write-overwrites-the-owed-record": (
        "tropo-list.py",
        [("            row[project_decisions.LOG_FIELD] = [*(before.get(project_decisions.LOG_FIELD) or []),\n",
          "            row[project_decisions.LOG_FIELD] = [*([]),\n")],
        EVENTS + "test_an_interrupted_send_survives_a_later_write_and_its_maker_re_sends_it_once",
        EVENTS + "test_a_decisions_list_row_write_sends_one_pointer_only_event"),
    # Someone records the accepted proposal and forgets the decision it supersedes.
    "replacement-records-the-proposal-only": (
        "lib/project_decisions.py",
        [("                       for row_id, new in changed.items()]\n",
          "                       for row_id, new in list(changed.items())[:1]]\n")],
        EVENTS + "test_a_replacement_sends_two_events_one_for_each_row_it_changes",
        EVENTS + "test_a_decisions_list_row_write_sends_one_pointer_only_event"),
    # Someone emits the whole change record, not its pointers.
    "event-carries-the-whole-record": (
        "lib/project_decisions.py",
        [("    return {key: record.get(key) for key in EVENT_KEYS}\n", "    return dict(record)\n")],
        EVENTS + "test_a_decisions_list_row_write_sends_one_pointer_only_event",
        EVENTS + "test_CONTROL_the_same_write_on_a_plain_list_sends_no_event"),
    # Someone lets any caller re-send another actor's lost change.
    "anyone-re-sends-a-lost-change": (
        "lib/project_decisions.py",
        [('                if record.get("actor") is not None and str(actor or "") != str(record.get("actor")):\n',
          "                if False:\n")],
        EVENTS + "test_an_interrupted_send_survives_a_later_write_and_its_maker_re_sends_it_once",
        EVENTS + "test_a_decisions_list_row_write_sends_one_pointer_only_event"),
    # ── AC11 ──
    # Someone drops the warning on a plain rewrite of an accepted decision.
    "rewrite-of-an-accepted-decision-not-warned": (
        "tropo-list.py",
        [('        if is_change and before.get("item_status") == "accepted":\n', "        if False:\n")],
        REWRITE + "test_a_plain_set_of_an_accepted_decisions_text_warns_writes_and_is_journalled",
        REWRITE + "test_CONTROL_the_same_set_on_a_row_that_is_not_an_accepted_decision_prints_no_warning"),
    # Someone sends a plain set's change event though nobody was named to attribute it to (Argus A227's hold).
    "no-actor-change-sent-unattributed": (
        "tropo-list.py",
        [("            if not actor:\n                # The write stands, as it did before this build;",
          "            if False:\n                # The write stands, as it did before this build;")],
        REWRITE + "test_a_plain_set_with_no_actor_writes_warns_and_reports_its_event_unrecorded",
        REWRITE + "test_a_plain_set_of_an_accepted_decisions_text_warns_writes_and_is_journalled"),
    # ── a proposal filed after its source's check closed (Argus A226, proposal-after-checked-ruling.md) ──
    # Someone refuses a wrong --replaces without saying what it takes.
    "replaces-refusal-names-no-row-id": (
        "lib/project_decisions.py",
        [('                                "decision list. --replaces takes the row ID the worksheet prints beside each "\n'
          '                                "accepted decision (such as r1), not a list or record uid. Nothing was '
          'written.")\n',
          '                                "decision list. Nothing was written.")\n')],
        PROPOSE + "test_a_replaces_that_is_no_row_id_says_it_takes_the_row_id_the_worksheet_prints",
        PROPOSE + "test_refusals_write_nothing"),
    # Someone writes the later proposal and never looks at the receipt its source's check already kept.
    "later-proposal-not-said-at-propose": (
        "lib/project_decisions.py",
        [('    outcome["receipt_note"] = _receipt_note(root, project_uid, list_uid, source, evidence["source_sha256"],\n'
          '                                            [row["item_id"]])\n',
          '    outcome["receipt_note"] = None\n')],
        CHECKED + "test_a_proposal_filed_after_the_close_is_said_and_the_receipt_is_kept",
        CHECKED + "test_CONTROL_a_proposal_the_receipt_includes_is_said_nothing_more"),
    # Someone answers a second checked with "already checked" alone, hiding the proposal its receipt leaves out.
    "later-proposal-not-said-at-checked-again": (
        "lib/project_decisions.py",
        [("        note = _receipt_note(root, project, list_uid, source, now, later) if list_uid else None\n",
          "        note = None\n")],
        CHECKED + "test_a_proposal_filed_after_the_close_is_said_and_the_receipt_is_kept",
        CHECKED + "test_CONTROL_a_proposal_the_receipt_includes_is_said_nothing_more"),
    # ── increment 2: a new decision from a filed source ──
    # Someone forgets the five-line limit, so a new decision can cite a whole page.
    "new-decision-span-not-limited": (
        "lib/project_decisions.py",
        [("    if not replaces and last - first + 1 > NEW_DECISION_MAX_LINES:\n", "    if False:\n")],
        NEW + "test_a_six_line_span_is_refused_with_nothing_written",
        NEW + "test_CONTROL_five_lines_are_taken"),
    # Someone leaves a new decision with no owner when the proposer names none, instead of the project's owner.
    "new-decision-owner-not-defaulted": (
        "lib/project_decisions.py",
        [('        decision_owner = owner or (str(project_owner).strip() if project_owner not in (None, "") else None)\n',
          '        decision_owner = owner or "unassigned"\n')],
        NEW + "test_without_owner_the_project_records_owner_owns_it_and_is_told",
        NEW + "test_a_named_owner_gets_one_row_with_no_relates_to_and_the_evidence_object"),
    # Someone checks a repeat only against a replaced row, so a new decision proposed twice is written twice.
    "new-decision-never-a-repeat": (
        "lib/project_decisions.py",
        [("        if not replaces and not relates and _overlaps(row, first, last):\n",
          "        if False:\n")],
        REPEAT + "test_increment_2_a_new_decision_from_an_overlapping_span_of_the_same_source_is_a_repeat",
        REPEAT + "test_increment_2_CONTROL_two_different_spans_of_one_source_are_two_proposals"),
    # Someone routes a repeat's unsent message by this run's --owner, not the stored row's owner (Argus A227's hold).
    "repeat-routes-by-the-runs-owner": (
        "lib/project_decisions.py",
        [("            stored_case, stored_recipient = _ladder(root, stored, project_owner)\n",
          "            stored_case, stored_recipient = case, recipient\n")],
        NEW + "test_a_repeat_naming_another_owner_does_not_address_the_proposal_to_them",
        NEW + "test_CONTROL_a_repeat_sends_no_second_message_and_keeps_the_stored_owner"),
    # Someone leaves new decisions among the proposals under no decision in force, with no group of their own.
    "new-decisions-not-grouped-on-the-board": (
        BOARD,
        [('    new = [row for row in proposals if not str(row.get("item_relates_to") or "").strip()]\n',
          "    new = []\n")],
        NEW_BOARD + "test_a_new_proposal_has_its_own_group_above_the_decisions_in_force",
        NEW_BOARD + "test_CONTROL_a_project_with_no_new_proposal_prints_no_such_group"),
    # Someone names every open proposal citing the source, whichever version of it each one cites.
    "later-proposal-named-from-another-version": (
        "lib/project_decisions.py",
        [('                 and isinstance(row.get("item_evidence"), dict) and row["item_evidence"].get("source_sha256") == now]\n',
          "                 ]\n")],
        CHECKED + "test_CONTROL_a_proposal_from_another_version_is_not_named_when_the_checked_one_returns",
        CHECKED + "test_a_proposal_filed_after_the_close_is_said_and_the_receipt_is_kept"),
}


def _stage(work: Path) -> Path:
    tools = work / "studio" / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules", ignore=shutil.ignore_patterns("__pycache__"))
    (tools.parent / "files").mkdir(parents=True)
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    studio = work / "studio"
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    shutil.copy2(SRC.parents[1] / ".gitignore", studio / ".gitignore")
    template = studio / "vault" / "templates" / "root-docs"
    template.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SRC.parent / "templates" / "root-docs" / "gitignore", template / "gitignore")
    return tools


def _run(tools: Path, test: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=5400)  # the whole module is ~30 min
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
    rel, edits, *_ = MUTATIONS[name]
    path = tools / rel
    text = path.read_text(encoding="utf-8")
    for old, new in edits:
        if text.count(old) != 1:
            return f"anchor for {name!r} appears {text.count(old)} times in {rel}, not once"
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    return None


def _first_assertion(done) -> str:
    if done is None:
        return "(timed out)"
    for line in done.stderr.splitlines():
        if line.startswith("AssertionError"):
            return line[:220]
    return "(no assertion line)"


def anchors() -> int:
    bad = 0
    for name, (rel, edits, _test, _pair) in MUTATIONS.items():
        text = (SRC / rel).read_text(encoding="utf-8")
        for old, _new in edits:
            if text.count(old) != 1:
                bad += 1
                print(f"BROKEN ANCHOR  {name}: appears {text.count(old)} times in {rel}")
    print(f"{len(MUTATIONS)} mutations; {bad} anchor(s) not appearing exactly once")
    return 1 if bad else 0


def one(name: str, test: str) -> int:
    with tempfile.TemporaryDirectory(prefix="mutate-f0152774be54-") as tmp:
        tools = _stage(Path(tmp))
        broken = _apply(tools, name)
        if broken:
            print(f"BROKEN MUTATION: {broken}")
            return 2
        done = _run(tools, test)
        verdict = _verdict(done)
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed", "FAILED by assertion", "ERROR")[verdict])
    if verdict == 1:
        print(f"  {_first_assertion(done)}")
    return verdict


def every(only=None) -> int:
    """Every mutation, or with `only` the named ones; the baseline is then their own tests and pairs, not the whole
    module."""
    unknown = sorted(set(only or ()) - set(MUTATIONS))
    if unknown:
        print("no such mutation:", ", ".join(unknown))
        return 2
    chosen = {name: value for name, value in MUTATIONS.items() if not only or name in only}
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f0152774be54-") as tmp:
        tools = _stage(Path(tmp))
        if only:
            tests = sorted({test for _rel, _edits, test, pair in chosen.values() for test in (test, pair) if test})
            base = max(_verdict(_run(tools, test)) for test in tests)
            print("baseline (unmutated copy, the chosen tests and pairs):", "GREEN" if base == 0 else "NOT GREEN",
                  flush=True)
        else:
            base = _verdict(_run(tools, T[:-1]))
            print("baseline (unmutated copy, whole module):", "GREEN" if base == 0 else "NOT GREEN", flush=True)
        if base != 0:
            return 2
        for name, (rel, _edits, test, pair) in chosen.items():
            path = tools / rel
            original = path.read_text(encoding="utf-8")
            broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}", flush=True)
                missed += 1
                continue
            try:
                done = _run(tools, test)
                verdict = _verdict(done)
                pair_verdict = _verdict(_run(tools, pair)) if pair else 0
            finally:
                path.write_text(original, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}  (pair {pair.rsplit('.', 1)[-1]}: "
                  f"{('green', 'red', 'error')[pair_verdict]})", flush=True)
            if verdict == 1:
                print(f"                {_first_assertion(done)}", flush=True)
    print(f"mutations missed: {missed} of {len(chosen)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--mutation", choices=sorted(MUTATIONS))
    parser.add_argument("--test")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--only", action="append", default=[], metavar="NAME",
                        help="as --all, for the named mutations only (repeatable)")
    parser.add_argument("--anchors", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, (_rel, _edits, test, pair) in MUTATIONS.items():
            print(f"{name:45} {test.rsplit('.', 1)[-1]}  | pair {pair.rsplit('.', 1)[-1]}")
        return 0
    if args.anchors:
        return anchors()
    if args.all or args.only:
        return every(args.only)
    if not (args.mutation and args.test):
        parser.error("give --mutation and --test, or --all, --only, --anchors or --list")
    return one(args.mutation, args.test)


if __name__ == "__main__":
    sys.exit(main())
