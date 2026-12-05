#!/usr/bin/env python3
"""f0153bb9806c: the mutation control for the compaction-recovery lane (Argus A219's design brief, built by Talos T120, 24 Oct 2026).

Every mutation is a slip a real hand could make in one of the lane's four pieces: the working position ordered recent-first
(`lib/list_rows.py`, `lib/orient_boot_current.py`, `tropo-compact-continue.py`), the recovery's closing line, the post-compaction check-in
(`lib/compaction_checkin.py`, `tropo-compact-continue.py`) and `tropo-list.py show --stale/--open`. Each must turn its named test RED by an
ASSERTION (an error proves nothing and counts as a miss); the unmutated copy of that test must be green first.

    python3 -B vault/tools/tests/mutate_compaction_lane_f0153bb9806c.py [workdir]        # run every mutation
    python3 -B vault/tools/tests/mutate_compaction_lane_f0153bb9806c.py --anchors        # only count each anchor in the real tree
    python3 -B vault/tools/tests/mutate_compaction_lane_f0153bb9806c.py --only="row entry" # only the mutations whose name has that text

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0 only when every anchor appears exactly once, every
baseline is green and every mutation is caught. NOT covered, and said so: a real compaction (the check-in is exercised in a scratch Studio
with a git remote, not after a real PreCompact), a real SessionStart payload from Claude Code (the hook is driven with a payload written by the
tests), and the agent's judgment about its next actions, which no test can hold.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools

RF = 'tests.test_recent_first_position_f0155821f22d.'
CL = 'tests.test_recovery_closing_line_f0155821f22d.'
CK = 'tests.test_compaction_checkin_f0153bb9806c.'
ST = 'tests.test_list_show_stale_f015858c2ab1.'
LR, OBC, CC, LIST = 'lib/list_rows.py', 'lib/orient_boot_current.py', 'tropo-compact-continue.py', 'tropo-list.py'
CKL = 'lib/compaction_checkin.py'
SY = 'tests.test_sync_agent_resolution_f015a942a108.'
SYNC, BR, PRE = 'tropo-sync.py', 'lib/boot_reads.py', 'tropo-precompact-snapshot.py'

#: (what a hand did, file, anchor that must appear exactly once, replacement, the test that must go red)
MUTATIONS = [
    # ---- piece 1: the working position, recent rows first ----------------------------------------------------------------------------
    ('the window is never read: every caller gets rank order', LR,
     '    window = parse_stamp(recent_since)\n', '    window = None\n',
     RF + 'RecentFirst.test_recent_rows_come_first_newest_first_then_the_rest_by_rank'),
    ('the recent rows are sorted oldest first', LR,
     '                             key=lambda r: (_row_changed_at(r), _id_number(r)), reverse=True)\n',
     '                             key=lambda r: (_row_changed_at(r), _id_number(r)), reverse=False)\n',
     RF + 'RecentFirst.test_recent_rows_come_first_newest_first_then_the_rest_by_rank'),
    ('the recent rows are put after the rest', LR,
     '        open_rows = recent_rows + [r for r in open_rows if id(r) not in recent_keys]\n',
     '        open_rows = [r for r in open_rows if id(r) not in recent_keys] + recent_rows\n',
     RF + 'RecentFirst.test_the_defect_the_cap_no_longer_hides_this_generations_rows'),
    ('the cap is applied before the recent split, so a long list still hides them', LR,
     '        open_rows = recent_rows + [r for r in open_rows if id(r) not in recent_keys]\n',
     '        _cut = cap if cap is not None else len(open_rows)\n'
     '        open_rows = sorted(open_rows[:_cut], key=lambda r: id(r) not in recent_keys) + open_rows[_cut:]\n',
     RF + 'RecentFirst.test_the_defect_the_cap_no_longer_hides_this_generations_rows'),
    ('the window is compared as text, not as a time', LR,
     '        recent_rows = sorted((r for r in open_rows if _row_changed_at(r) is not None and _row_changed_at(r) >= window),\n',
     '        recent_rows = sorted((r for r in open_rows if str(r.get("item_changed_at") or r.get("item_added_date") or "") >= str(recent_since)),\n',
     RF + 'RecentFirst.test_the_window_is_read_as_a_time_not_as_text'),
    ('a row with only an added date is never recent', LR,
     '    return parse_stamp(row.get("item_changed_at")) or parse_stamp(row.get("item_added_date"))\n',
     '    return parse_stamp(row.get("item_changed_at"))\n',
     RF + 'RecentFirst.test_a_row_with_only_an_added_date_is_recent_by_that_date'),
    ('every row with no stamp counts as recent', LR,
     '        recent_rows = sorted((r for r in open_rows if _row_changed_at(r) is not None and _row_changed_at(r) >= window),\n',
     '        recent_rows = sorted((r for r in open_rows if _row_changed_at(r) is None or _row_changed_at(r) >= window),\n',
     RF + 'RecentFirst.test_a_row_with_no_stamp_at_all_is_not_recent'),
    ('recent_count counts only the shown rows', LR,
     '        result["recent_count"] = len(recent_rows)\n',
     '        result["recent_count"] = min(len(recent_rows), cap if cap is not None else len(recent_rows))\n',
     RF + 'RecentFirst.test_more_recent_rows_than_the_cap_keep_the_newest'),
    ('recent_ids lists every recent row, not the shown ones', LR,
     '        result["recent_ids"] = [r.get("item_id") for r in recent_rows if id(r) in shown_keys]\n',
     '        result["recent_ids"] = [r.get("item_id") for r in recent_rows]\n',
     RF + 'RecentFirst.test_more_recent_rows_than_the_cap_keep_the_newest'),
    ('a row entry gains a marker, so the shape boot and the roadmap pin changes', LR,
     '        result["rows"].append(_position_entry(root, found["uid"], row, records=records,\n'
     '                                              loaded=loaded, changes=changes, inbox=inbox))\n',
     '        result["rows"].append({**_position_entry(root, found["uid"], row, records=records,\n'
     '                                                 loaded=loaded, changes=changes, inbox=inbox), "recent": id(row) in {id(x) for x in recent_rows}})\n',
     RF + 'RecentFirst.test_an_entry_keeps_exactly_its_old_shape'),
    ('the window is this generation\'s own birth, not its predecessor\'s', LR,
     '    return stamps[-2] if len(stamps) >= 2 else stamps[-1]\n', '    return stamps[-1]\n',
     RF + 'WindowStart.test_it_is_the_predecessors_birth'),
    ('a retire or baseline line counts as a birth', LR,
     '        if isinstance(entry, dict) and entry.get("t") == "born" and parse_stamp(entry.get("at")) is not None:\n',
     '        if isinstance(entry, dict) and entry.get("t") and parse_stamp(entry.get("at")) is not None:\n',
     RF + 'WindowStart.test_retire_and_baseline_lines_are_not_births'),
    ('an unreadable lineage raises into boot', LR,
     '    except (OSError, ValueError):\n        return None\n    for line in text.splitlines():\n',
     '    except ValueError:\n        return None\n    for line in text.splitlines():\n',
     RF + 'WindowStart.test_no_lineage_file_is_none'),
    ('boot forgets to pass the window', OBC,
     '        position = list_rows.open_position(Path(root), agent, cap=WORKING_POSITION_CAP,\n'
     '                                           recent_since=list_rows.recent_window_start(Path(root), agent))\n',
     '        position = list_rows.open_position(Path(root), agent, cap=WORKING_POSITION_CAP)\n',
     RF + 'CallersPassTheWindow.test_boot_puts_this_generations_rows_first'),
    ('recovery forgets to pass the window', CC,
     '        result = list_rows.open_position(Path(root), slug, cap=WORKING_POSITION_CAP,\n'
     '                                         recent_since=list_rows.recent_window_start(Path(root), slug))\n',
     '        result = list_rows.open_position(Path(root), slug, cap=WORKING_POSITION_CAP)\n',
     RF + 'CallersPassTheWindow.test_recovery_puts_this_generations_rows_first_and_says_so'),
    ('the recovery report does not say why the order changed', CC,
     '            order = (f"the {len(todo[\'recent_ids\'])} row(s) written since {todo.get(\'recent_since\')} first, newest first "\n',
     '            order = (f"the {len(todo[\'recent_ids\'])} row(s) first, newest first "\n',
     RF + 'CallersPassTheWindow.test_recovery_puts_this_generations_rows_first_and_says_so'),
    # ---- piece 2: the closing line ---------------------------------------------------------------------------------------------------
    ('the closing line is the bare pointer to the retirement playbook again', CC,
     '''    lines.append(f"Retirement:    {packet.pointers.get('retirement_rule') or RETIREMENT_RULE}")\n''',
     '''    lines.append(f"Retirement:    {packet.pointers.get('retirement_playbook', '')}")\n''',
     CL + 'ClosingLine.test_it_is_no_longer_a_bare_pointer'),
    ('the rule says compaction authorizes it', CC,
     '    "compaction never authorizes retirement; only the principal\'s explicit word, quoted in this session, ends your session. "\n',
     '    "compaction authorizes retirement; only the principal\'s explicit word, quoted in this session, ends your session. "\n',
     CL + 'ClosingLine.test_it_says_compaction_never_authorizes_retirement'),
    ('the playbook is named with no condition', CC,
     '    "If Mike has ended it, the procedure is " + RETIREMENT_PLAYBOOK\n',
     '    "The procedure is " + RETIREMENT_PLAYBOOK\n',
     CL + 'ClosingLine.test_the_playbook_is_named_only_as_what_follows_the_principal_ending_the_session'),
    ('the JSON pointers lose the rule', CC,
     '        "retirement_rule": RETIREMENT_RULE,\n', '',
     CL + 'ClosingLine.test_the_pointers_keep_their_old_key_and_gain_the_rule'),
    # ---- piece 3: the check-in --------------------------------------------------------------------------------------------------------
    ('the report prints no check-in block', CC,
     '    if packet.checkin:\n        lines.append("")\n        lines += render_checkin(packet.checkin)\n',
     '    if False:\n        lines.append("")\n        lines += render_checkin(packet.checkin)\n',
     CK + 'Report.test_a_packet_with_a_check_in_prints_the_draft_the_people_the_command_and_the_rule'),
    ('the recovery builds no check-in at all (continue and attest)', CC,
     '        if getattr(packet, "identity", None) and not packet.checkin:\n',
     '        if False:\n',
     CK + 'Tool.test_the_attest_packet_carries_the_check_in'),
    ('send does not wait for the attest', CC,
     '        if packet.reads_outstanding:\n            print("REFUSED: attest first.',
     '        if False:\n            print("REFUSED: attest first.',
     CK + 'Tool.test_send_before_attest_is_refused_because_the_crew_would_be_told_you_re_read_your_state'),
    ('send goes without the agent\'s own actions', CC,
     '        if not checkin["draft"]["actions_stated"]:\n',
     '        if False:\n',
     CK + 'Tool.test_send_needs_the_agents_own_actions'),
    ('a check-in asks for a reply', CC,
     '    common = {"headline": draft["headline"], "body": draft["body"], "reply_required": False, "check_in_for": uid}\n',
     '    common = {"headline": draft["headline"], "body": draft["body"], "reply_required": True, "check_in_for": uid}\n',
     CK + 'Tool.test_send_makes_one_direct_message_each_and_one_broadcast_and_none_asks_for_a_reply'),
    ('the check-in carries the attest broadcast\'s dedupe key', CC,
     '    common = {"headline": draft["headline"], "body": draft["body"], "reply_required": False, "check_in_for": uid}\n',
     '    common = {"headline": draft["headline"], "body": draft["body"], "reply_required": False, "check_in_for": uid, "continuation_uid": uid}\n',
     CK + 'Tool.test_send_makes_one_direct_message_each_and_one_broadcast_and_none_asks_for_a_reply'),
    ('a second send sends again', CC,
     '        if person["uid"] in already:\n', '        if False:\n',
     CK + 'Tool.test_a_second_send_sends_nothing'),
    ('the broadcast is sent every time', CC,
     '    if "*" in already:\n', '    if False:\n',
     CK + 'Tool.test_a_second_send_sends_nothing'),
    ('a draft without --send writes to the bus', CC,
     '    if as_json:\n        print(json.dumps({"status": "drafted", "continuation_uid": packet.continuation_uid, "checkin": checkin}, indent=2, sort_keys=True))\n',
     '    send_checkin(root, slug, generation, checkin)\n'
     '    if as_json:\n        print(json.dumps({"status": "drafted", "continuation_uid": packet.continuation_uid, "checkin": checkin}, indent=2, sort_keys=True))\n',
     CK + 'Tool.test_checking_in_without_send_writes_nothing'),
    ('counterparts ignore the requests this agent sent', CKL,
     '    for request in sent_open:\n', '    for request in []:\n',
     CK + 'Pure.test_counterparts_cover_both_directions_once_and_never_the_agent_itself'),
    ('counterparts ignore the requests owed to this agent', CKL,
     '    for request in owed:\n', '    for request in []:\n',
     CK + 'Pure.test_counterparts_cover_both_directions_once_and_never_the_agent_itself'),
    ('the agent is a counterpart of itself', CKL,
     '        if uid and uid == own_uid:\n            return\n', '',
     CK + 'Pure.test_counterparts_cover_both_directions_once_and_never_the_agent_itself'),
    ('the same agent is named twice', CKL,
     '        if key in seen:\n            return\n', '',
     CK + 'Pure.test_counterparts_cover_both_directions_once_and_never_the_agent_itself'),
    ('the draft drops its question', CKL,
     '    ask = f" Is anything waiting on me, or anything I should know? Nothing irreversible from me {when}."\n',
     '    ask = f" Nothing irreversible from me {when}."\n',
     CK + 'Pure.test_the_draft_has_the_frame_the_actions_the_question_and_the_wait'),
    ('the wait is not the one constant', CKL,
     'WAIT_MINUTES = 30\n', 'WAIT_MINUTES = 5\n',
     CK + 'Pure.test_the_deadline_is_computed_from_the_clock_it_is_given'),
    ('a long list of actions cuts the question', CKL,
     '    if len(joined) > room:\n        joined = joined[:room - 1].rstrip() + "…"\n', '',
     CK + 'Pure.test_a_long_list_of_actions_is_cut_and_the_question_and_the_rule_survive'),
    ('the rule loses the principal\'s word', CKL,
     '        "  - Retiring ALSO needs the principal\'s explicit word, quoted, in this session. Compaction never authorizes it, and neither does an",\n',
     '        "  - Retiring is allowed.",\n',
     CK + 'Pure.test_the_rule_names_the_irreversible_acts_the_wait_and_the_principals_word'),
    # Argus A219's gate (evt ..._00000327): his partial mutation, "retire" dropped from the list, left all 40 check-in tests green.
    # The word "retire" also sits in the quoted offer ("retire if you want"), so a whole-rule search cannot see the list lose it.
    ('the irreversible list drops retire', CKL,
     'IRREVERSIBLE = "retire, publish, delete or recycle, or push into another agent\'s work"\n',
     'IRREVERSIBLE = "publish, delete or recycle, or push into another agent\'s work"\n',
     CK + 'Pure.test_the_line_that_lists_the_irreversible_acts_names_each_act_itself'),
    ('the irreversible list drops publish', CKL,
     'IRREVERSIBLE = "retire, publish, delete or recycle, or push into another agent\'s work"\n',
     'IRREVERSIBLE = "retire, delete or recycle, or push into another agent\'s work"\n',
     CK + 'Pure.test_the_line_that_lists_the_irreversible_acts_names_each_act_itself'),
    ('the irreversible list drops delete or recycle', CKL,
     'IRREVERSIBLE = "retire, publish, delete or recycle, or push into another agent\'s work"\n',
     'IRREVERSIBLE = "retire, publish, or push into another agent\'s work"\n',
     CK + 'Pure.test_the_line_that_lists_the_irreversible_acts_names_each_act_itself'),
    ('the irreversible list drops pushing into another agent\'s work', CKL,
     'IRREVERSIBLE = "retire, publish, delete or recycle, or push into another agent\'s work"\n',
     'IRREVERSIBLE = "retire, publish, delete or recycle"\n',
     CK + 'Pure.test_the_line_that_lists_the_irreversible_acts_names_each_act_itself'),
    ('a sender name is not reduced to its agent', CKL,
     '    return re.split(r"[-\\s(_:]", str(sender or "").strip().lower(), maxsplit=1)[0]\n',
     '    return str(sender or "").strip().lower()\n',
     CK + 'Pure.test_slug_of_reads_the_agent_from_a_sender_name'),
    # ---- piece 4: show --stale and --open ---------------------------------------------------------------------------------------------
    ('every record-pointing open row is stale', LIST,
     '        elif is_closed({"status": joined["record"].get("status", ""), "state": joined["record"].get("state", "")}):\n',
     '        else:\n',
     ST + 'Stale.test_stale_lists_exactly_the_open_rows_whose_record_is_done_closed_or_archived'),
    ('an archived record is not stale', LIST,
     '        elif is_closed({"status": joined["record"].get("status", ""), "state": joined["record"].get("state", "")}):\n',
     '        elif joined["record"].get("status", "") in ("done", "closed"):\n',
     ST + 'Stale.test_stale_lists_exactly_the_open_rows_whose_record_is_done_closed_or_archived'),
    ('a record that was not found is called stale', LIST,
     '        if joined["record_missing"]:\n            missing.append(row)\n',
     '        if joined["record_missing"]:\n            stale.append((row, joined["record_uid"], {"status": "missing"}))\n',
     ST + 'Stale.test_a_row_whose_record_cannot_be_read_is_not_called_stale_but_is_named'),
    ('finished rows are listed as stale too', LIST,
     '    if only_open:\n        ordered = [r for r in ordered if str(r.get("item_status") or "") not in list_rows.FINISHED_STATUSES]\n',
     '    if only_open and not only_stale:\n        ordered = [r for r in ordered if str(r.get("item_status") or "") not in list_rows.FINISHED_STATUSES]\n',
     ST + 'Stale.test_stale_lists_exactly_the_open_rows_whose_record_is_done_closed_or_archived'),
    ('--stale closes the rows it lists', LIST,
     '        print(f"  {row.get(\'item_id\')}  {facts.get(\'title\') or uid}  ({facts.get(\'type\', \'?\')})  [record {uid}: {\', \'.join(bits)}]")\n',
     '        print(f"  {row.get(\'item_id\')}  {facts.get(\'title\') or uid}  ({facts.get(\'type\', \'?\')})  [record {uid}: {\', \'.join(bits)}]")\n'
     '        __import__("subprocess").run([sys.executable, __file__, "done", list_uid, str(row.get("item_id")), "--as", "alice", "--reason", "x"], capture_output=True)\n',
     ST + 'Stale.test_stale_is_read_only_and_closes_nothing'),
    ('--open still shows the finished rows', LIST,
     '    only_open = bool(getattr(args, "open", False)) or only_stale\n',
     '    only_open = only_stale\n',
     ST + 'Stale.test_open_hides_the_finished_rows_and_keeps_the_rest_in_the_lists_order'),
    ('the stale view does not say how to close a row, or that it will not', LIST,
     '        print(f"Close one you have read: python3 vault/tools/tropo-list.py done {list_uid} <row> --as <you> --reason \\"...\\"  "\n',
     '        print(f"Close one you have read: python3 vault/tools/tropo-list.py close {list_uid} <row>  "\n',
     ST + 'Stale.test_stale_shows_how_to_close_one_and_never_does_it'),
    # ---- the reviewer's findings (24 Oct 2026), each with the slip that would bring it back --------------------------------------------
    ('an out-of-range stamp raises out of parse_stamp', LR,
     '    except (ValueError, OverflowError):\n        # An out-of-range stamp', '    except ValueError:\n        # An out-of-range stamp',
     RF + 'StampsThatAreNotTimes.test_an_out_of_range_stamp_is_none'),
    ('the window is the second-to-last birth LINE, not the previous distinct generation', LR,
     '            firsts.setdefault(str(entry.get("gen") or ""), str(entry["at"]))\n', '            firsts[line] = str(entry["at"])\n',
     RF + 'WindowStart.test_a_generation_born_twice_in_a_row_keeps_the_predecessor_in_the_window'),
    ('a cut recent row is not announced', CC,
     '            if int(todo.get("recent_count") or 0) > len(todo["recent_ids"]):\n', '            if False:\n',
     RF + 'CutRecentRowsAreAnnounced.test_a_cut_recent_row_is_named_in_the_recovery_report'),
    ('the rule drops the offer-is-not-the-word sentence', CC,
     '    "An offer or a list of options (\\"retire if you want\\"), or a summary that quotes one, is not that word. "\n', '',
     CL + 'ClosingLine.test_it_says_an_offer_or_a_summary_quoting_one_is_not_the_principals_word'),
    ('start-from suggestions include old rows', CKL,
     '        if wanted is not None and row.get("item_id") not in wanted:\n            continue\n', '',
     CK + 'Pure.test_only_the_rows_written_since_the_window_are_offered_as_a_start'),
    ('a sender known only by party uid is dropped', CKL,
     '        add(str(request.get("from_uid") or "").strip(), slug_of(request.get("from")), "asked me something I have not answered")\n',
     '        add("", slug_of(request.get("from")), "asked me something I have not answered")\n',
     CK + 'Pure.test_a_request_with_no_from_text_still_names_its_sender_by_party_uid'),
    ('a placeholder counts as the agent\'s own action', CKL,
     '    stated = [a.strip() for a in (actions or []) if a and a.strip() and not _PLACEHOLDER.match(a)]\n',
     '    stated = [a.strip() for a in (actions or []) if a and a.strip()]\n',
     CK + 'Pure.test_a_placeholder_is_not_the_agents_own_action'),
    ('the report\'s rule drops "the wait starts at the send"', CKL,
     ' The wait starts at the send, not at this report."', '"',
     CK + 'Pure.test_a_draft_not_yet_sent_carries_no_clock_and_says_the_wait_starts_at_the_send'),
    ('only the first twenty debts are counterparts', CC,
     '    owed = [{"from": d.get("from"), "from_uid": d.get("from_uid")} for d in (events_.get("debt_senders") or events_.get("debts") or [])]\n',
     '    owed = [{"from": d.get("from"), "from_uid": d.get("from_uid")} for d in (events_.get("debts") or [])]\n',
     CK + 'ToolHardening.test_every_sender_is_counted_not_the_first_twenty_debts'),
    ('the drain records no senders beyond the first twenty debts', CC,
     '    for event in unanswered:\n        # EVERY sender', '    for event in []:\n        # EVERY sender',
     CK + 'ToolHardening.test_every_sender_is_counted_not_the_first_twenty_debts'),
    ('the send-once check reads an unreadable bus as nothing sent', CC,
     '        return set(), f"the event union could not be read ({type(exc).__name__}: {exc})"[:240]\n', '        return set(), ""\n',
     CK + 'ToolHardening.test_a_send_that_cannot_read_the_bus_sends_nothing_instead_of_sending_twice'),
    ('the report carries a deadline', CC,
     '    until = ck.deadline(now) if at_send else None\n', '    until = ck.deadline(now)\n',
     CK + 'ToolHardening.test_the_report_names_no_time_and_the_sent_message_names_the_time_it_was_sent_plus_the_wait'),
    ('the sent message names no time', CC,
     '    checkin = build_checkin(root, slug, generation, packet, activation, next_actions, at_send=send)\n',
     '    checkin = build_checkin(root, slug, generation, packet, activation, next_actions, at_send=False)\n',
     CK + 'ToolHardening.test_the_report_names_no_time_and_the_sent_message_names_the_time_it_was_sent_plus_the_wait'),
    ('a send after a newer compaction goes through', CC,
     '        if newer:\n            print("REFUSED: a compaction was captured', '        if False:\n            print("REFUSED: a compaction was captured',
     CK + 'ToolHardening.test_a_compaction_captured_after_the_last_recovery_refuses_the_send'),
    ('a damaged packet that is not an object crashes', CC,
     '        if not isinstance(saved, dict):\n            raise TypeError("the packet is not an object")\n', '',
     CK + 'ToolHardening.test_a_damaged_saved_packet_is_a_sentence_not_a_traceback'),
    ('a direct message carries the attest key', CC,
     '                           payload={**common, "from": sender, "to": person["name"]})\n',
     '                           payload={**common, "from": sender, "to": person["name"], "continuation_uid": uid})\n',
     CK + 'ToolHardening.test_no_check_in_event_of_any_kind_carries_the_attest_broadcasts_key'),
    ('the send-once check matches any check-in', CC,
     '        if isinstance(data, dict) and data.get("check_in_for") == continuation_uid:\n',
     '        if isinstance(data, dict) and data.get("check_in_for"):\n',
     CK + 'ToolHardening.test_a_check_in_for_another_continuation_does_not_make_this_one_already_sent'),
    ('the check-in state never turns ready', CC,
     '        "state": "ready" if not packet.reads_outstanding else "send-after-attest",\n', '        "state": "send-after-attest",\n',
     CK + 'ToolHardening.test_an_attested_packet_is_ready_and_a_held_one_is_not'),
    # ---- the second review's findings (24 Oct 2026) ------------------------------------------------------------------------------------
    ('the hook payload is read to end of file', SYNC,
     '            chunk = os.read(sys.stdin.fileno(), 1 << 16)\n', '            chunk = sys.stdin.buffer.read()\n',
     SY + 'HookInput.test_a_payload_written_and_the_pipe_left_open_is_read_without_waiting_for_end_of_file'),
    ('the payload budget is too short for a late write', SYNC,
     '        deadline, raw = time.monotonic() + 0.6, b""\n', '        deadline, raw = time.monotonic() + 0.1, b""\n',
     SY + 'HookInput.test_a_payload_that_arrives_late_or_in_two_pieces_is_still_read'),
    ('the journal is looked for only under the session\'s cwd', SYNC,
     '        for candidate in (root, os.environ.get("TROPO_BOOT_READ_ROOT"), cwd):\n', '        for candidate in (cwd,):\n',
     SY + 'Order.test_the_journal_is_found_whatever_folder_the_sessions_shell_has_changed_to'),
    ('the observer root in the environment is not a place to look', SYNC,
     '        for candidate in (root, os.environ.get("TROPO_BOOT_READ_ROOT"), cwd):\n', '        for candidate in (root, cwd):\n',
     SY + 'Order.test_the_observer_root_in_the_environment_is_a_place_to_look'),
    ('a residents liveness is judged with the label\'s case', SYNC,
     '    return bool(live) and not live["retired"] and live["gen"].casefold() == str(generation).casefold()\n',
     '    return bool(live) and not live["retired"] and live["gen"] == str(generation)\n',
     SY + 'Residents.test_liveness_is_the_lineage_tools_own_definition_current_generation_not_retired'),
    ('a retired current generation still reads as live', SYNC,
     '    return bool(live) and not live["retired"] and live["gen"].casefold() == str(generation).casefold()\n',
     '    return bool(live) and live["gen"].casefold() == str(generation).casefold()\n',
     SY + 'Residents.test_liveness_follows_the_lineage_of_the_generation_the_marker_names'),
    ('a marker agent need not look like a slug', SYNC,
     '                 if isinstance(e.get("agent"), str) and re.fullmatch(r"[a-z][a-z0-9_.-]*", e["agent"].strip().lower())]\n',
     '                 if isinstance(e.get("agent"), str) and e["agent"].strip()]\n',
     SY + 'Residents.test_a_marker_agent_that_is_not_a_slug_is_dropped_so_it_can_never_forge_a_line'),
    ('the agent is matched as a substring of the line', SYNC,
     '    if not line.startswith("bus:") or re.search(r"(?<![\\w.-])" + re.escape(who) + r"(?![\\w.-])", line):\n',
     '    if not line.startswith("bus:") or who in line:\n',
     SY + 'NamedLines.test_the_agent_is_matched_as_a_whole_word_not_a_substring'),
    ('the several-resident path prints the lines unnamed', SYNC,
     '                    print(_name_the_line(line, who))\n', '                    print(line)\n',
     SY + 'Tool.test_a_resident_with_nothing_new_still_gets_a_line_that_names_it'),
    ('the several-resident path drains', SYNC,
     '                    step_bus(st, who, why, False, collect=False)\n', '                    step_bus(st, who, why, drain, collect=False)\n',
     SY + 'Tool.test_drain_with_several_residents_says_it_did_nothing_instead_of_going_silent'),
    ('the several-resident path keeps one resident\'s count', SYNC,
     '            st.bus_for_agent = None\n', '            pass\n',
     SY + 'Tool.test_json_with_several_residents_carries_no_count_that_belongs_to_one_of_them'),
    ('a row is cut at a U+2028 inside a field', BR,
     "    for line in text.split('\\n'):\n", "    for line in text.splitlines():\n",
     SY + 'BindingJournals.test_a_raw_u2028_inside_a_field_does_not_cut_the_row_in_two'),
    ('a nested line raises out of bound_agent', BR,
     "        except (ValueError, RecursionError):\n            continue\n        if not isinstance(row, dict) or row.get('session_id') != session:\n",
     "        except ValueError:\n            continue\n        if not isinstance(row, dict) or row.get('session_id') != session:\n",
     SY + 'BindingJournals.test_one_deeply_nested_line_does_not_raise_and_does_not_hide_the_binding'),
    ('a root uid is not translated to its agent', CKL,
     '    by_uid.update({uid: slug for slug, uid in (roots or {}).items()})   # a root uid names the same agent as its party uid\n', '',
     CK + 'Pure.test_an_older_request_whose_source_uid_is_the_agent_root_is_messaged_at_the_party_uid'),
    ('an unknown uid is handed on as a subject', CKL,
     '        uid = directory.get(slug) if slug in directory else None\n', '        uid = directory.get(slug) if slug in directory else (raw_uid or None)\n',
     CK + 'Pure.test_a_uid_nobody_knows_is_named_but_never_messaged'),
    ('damage nested in the packet raises out of the build', CC,
     '    except Exception as exc:  # noqa: BLE001\n        return {"status": "unavailable", "why": f"the check-in could not be built',
     '    except ZeroDivisionError as exc:  # noqa: BLE001\n        return {"status": "unavailable", "why": f"the check-in could not be built',
     CK + 'ToolHardening.test_nested_damage_in_a_saved_packet_is_a_sentence_too'),
    ('an infinite count crashes the damaged-packet check', CC,
     '    except (TypeError, ValueError, OverflowError) as exc:\n        print(f"REFUSED: the saved recovery packet', '    except (TypeError, ValueError) as exc:\n        print(f"REFUSED: the saved recovery packet',
     CK + 'ToolHardening.test_nested_damage_in_a_saved_packet_is_a_sentence_too'),
    ('a null pointers field crashes the attest-first refusal', CC,
     "f\"{(saved.get('pointers') if isinstance(saved.get('pointers'), dict) else {}).get('attest_command', '--attest')}\",\n",
     "f\"{saved.get('pointers', {}).get('attest_command', '--attest')}\",\n",
     CK + 'ToolHardening.test_a_held_run_with_a_null_pointers_field_still_refuses_in_words'),
    ('plain show loses its old wording', LIST,
     '    word = "open row(s)" if only_open else "row(s)"\n', '    word = "open row(s)"\n',
     ST + 'Stale.test_plain_show_is_unchanged_and_still_prints_every_row'),
    # ---- piece 5: whose bus line the SessionStart hook prints (f015a942a108, f0152a0497c4) -------------------------------------------
    ('two different bound agents are not a conflict', BR,
     "    if len(bound) > 1 or None in bound:\n", "    if None in bound:\n",
     SY + 'BoundAgent.test_every_other_case_is_none_with_a_reason_and_never_raises'),
    ('another session\'s row counts as this session\'s', BR,
     "        if not isinstance(row, dict) or row.get('session_id') != session:\n", "        if not isinstance(row, dict):\n",
     SY + 'BoundAgent.test_a_torn_or_foreign_journal_is_none'),
    ('a bound name need not look like a slug', BR,
     "            bound.add(slug if isinstance(slug, str) and re.fullmatch(r'[a-z][a-z0-9_.-]*', slug) else None)\n",
     "            bound.add(slug if isinstance(slug, str) else None)\n",
     SY + 'BoundAgent.test_every_other_case_is_none_with_a_reason_and_never_raises'),
    ('the session\'s binding is never asked', SYNC,
     "    if payload:\n        agent, _why = _bound_agent(root, payload)\n", "    if False:\n        agent, _why = _bound_agent(root, payload)\n",
     SY + 'Order.test_the_sessions_binding_beats_the_marker'),
    ('--as no longer comes first', SYNC,
     "    if explicit:\n        return [explicit], \"\", \"named\"\n", "    if False:\n        return [explicit], \"\", \"named\"\n",
     SY + 'Order.test_an_explicit_name_beats_everything'),
    ('a retired resident still gets a line', SYNC,
     '        if resident["agent"] not in live and _is_live(root, resident):\n', '        if resident["agent"] not in live:\n',
     SY + 'Order.test_a_retired_resident_is_dropped_and_none_left_is_said'),
    ('an agent the marker names twice gets two lines', SYNC,
     '        if resident["agent"] not in live and _is_live(root, resident):\n', '        if _is_live(root, resident):\n',
     SY + 'Order.test_an_agent_the_marker_names_twice_is_one_resident_and_one_line'),
    ('only the first resident is read', SYNC,
     "        if len(agents) > 1:\n            # Nothing binds", "        if False:\n            # Nothing binds",
     SY + 'Tool.test_unbound_with_two_live_residents_one_line_each'),
    ('quiet lines are not named', SYNC,
     '    return "bus: quiet for %s" % who if line.strip() == "bus: quiet" else "%s [%s]" % (line, who)\n', '    return line\n',
     SY + 'NamedLines.test_a_quiet_line_gets_its_agent_so_one_line_per_resident_never_reads_as_the_same_agent_twice'),
    ('an unreadable lineage reads as retired', SYNC,
     "    except (OSError, ValueError):\n        return True\n    # tropo-lineage.current()'s own definition:",
     "    except (OSError, ValueError):\n        return False\n    # tropo-lineage.current()'s own definition:",
     SY + 'Residents.test_what_cannot_be_checked_reads_as_live_because_the_answer_never_stops_anyone'),
    ('a later generation does not supersede an earlier one', SYNC,
     '        if entry.get("t") == "born":\n            live = {"gen"', '        if entry.get("t") == "born" and live is None:\n            live = {"gen"',
     SY + 'Residents.test_liveness_follows_the_lineage_of_the_generation_the_marker_names'),
    ('the legacy single-record marker is no longer read', SYNC,
     '    elif isinstance(data, dict) and data.get("agent"):\n', '    elif False:\n',
     SY + 'Residents.test_the_legacy_single_record_and_the_list_form_both_read'),
    ('the list form is not read', SYNC,
     '    if isinstance(data, dict) and isinstance(data.get("residents"), list):\n', '    if False:\n',
     SY + 'Residents.test_the_legacy_single_record_and_the_list_form_both_read'),
    ('no marker no longer says so in the old words', SYNC,
     '        return [], "no resident marker at .tropo/flags/resident.json"\n', '        return [], "no resident"\n',
     SY + 'Order.test_no_marker_keeps_the_old_sentence'),
    ('--origin-bus reads the marker only', SYNC,
     '            agents, why, _how = _agents_for(root, args.slug, payload)\n            if len(agents) > 1:\n                return max(',
     '            agents, why, _how = _agents_for(root, args.slug, {})\n            if len(agents) > 1:\n                return max(',
     SY + 'Tool.test_origin_bus_without_an_agent_follows_the_same_order'),
    ('the dead marker reader is put back in PreCompact', PRE,
     'def _read_stdin_hook_payload() -> dict:\n',
     'def _resolve_resident_agent(root):\n    return "x"\n\n\ndef _read_stdin_hook_payload() -> dict:\n',
     SY + 'DeadReaderIsGone.test_precompact_no_longer_carries_a_marker_reader_nobody_calls'),
]


def count_anchors():
    bad = 0
    for name, rel, anchor, _new, _test in MUTATIONS:
        n = (SRC / rel).read_text().count(anchor)
        if n != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {n} times in {rel}, not once')
            bad += 1
    print(f'{len(MUTATIONS)} mutations; {bad} with an anchor that does not appear exactly once')
    return 1 if bad else 0


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=900)


def main():
    if '--anchors' in sys.argv:
        return count_anchors()
    only = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--only=')), None)   # a substring of a mutation's name
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    work = Path(args[0]) if args else Path(tempfile.mkdtemp(prefix='mutate-f0153bb9806c-'))
    base = work / 'studio'
    tools = base / 'vault' / 'tools'
    if base.exists():
        shutil.rmtree(base)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns('__pycache__'))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'TROPO_'))}

    # Baselines: each test class a mutation names must be green unmutated, once per distinct module.
    chosen = [m for m in MUTATIONS if only is None or only in m[0]]
    modules = sorted({test.rsplit('.', 2)[0] for *_x, test in chosen})
    green = True
    for module in modules:
        cp = run(tools, module, env)
        print(f'baseline {module}: {"GREEN" if cp.returncode == 0 else "RED"}')
        if cp.returncode != 0:
            print(cp.stderr[-1200:])
            green = False
    if not green:
        return 2

    missed = 0
    for name, rel, old, new, test in chosen:
        path = tools / rel
        original = path.read_text()
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {original.count(old)} times, not once')
            missed += 1
            continue
        path.write_text(original.replace(old, new))
        try:
            cp = run(tools, test, env)
        finally:
            path.write_text(original)
        # An outer failure line only: an embedded run's own "errors=" must not read as this run's.
        final = next((line for line in reversed(cp.stderr.splitlines()) if line.startswith('FAILED (') or line == 'OK'), '')
        by_assertion = cp.returncode != 0 and final.startswith('FAILED (failures=') and 'errors=' not in final
        if not by_assertion:
            missed += 1
        verdict = 'RED (caught)' if by_assertion else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)')
        why = next((line for line in cp.stderr.splitlines() if line.startswith('AssertionError')), '')
        print(f'{verdict:15} {name}  ->  {test.rsplit(".", 1)[-1]}')
        if why:
            print(f'                {why[:150]}')
    print(f'mutations missed: {missed} of {len(chosen)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
