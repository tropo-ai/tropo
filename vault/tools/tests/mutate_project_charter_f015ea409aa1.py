#!/usr/bin/env python3
"""f015ea409aa1: the controls for the charter exception (f01588146fda AC1 as amended).

Each mutation is a slip a person could make in the exception. The runner is the check at filing's own
(`mutate_check_at_filing_f01588146fda`): it copies the tools into a throwaway Studio, applies one mutation there, and
requires the named test to turn red by assertion while its pair stays green. The real tree is never edited.

    python3 -B tests/mutate_project_charter_f015ea409aa1.py --all        (from vault/tools)
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutate_check_at_filing_f01588146fda as runner  # noqa: E402

CHECK, PAIR, MOVE, APPLY = ("lib/project_check.py", "lib/import_pair.py", "lib/pair_move.py", "lib/import_apply.py")
T = "tests.test_project_charter_f015ea409aa1."
IS, NOT, KEPT = T + "TheCharterIsNotEvidence.", T + "EverythingElseIsStillEvidence.", T + "TheExemptionIsRecorded."
NOLIST = T + "NoDecisionListNothingChanges."
FILED = IS + "test_the_marked_charter_is_filed_and_not_marked"

runner.MUTATIONS = {
    "any-file-name-may-be-the-charter": (
        [(CHECK, 'if source.name != "README.md" or source.is_symlink()', "if source.is_symlink()")],
        NOT + "test_the_line_on_another_file_is_marked", FILED),
    "any-projects-uid-counts": (
        [(CHECK, "return uid if said == [uid] else None", "return uid if said else None")],
        NOT + "test_a_charter_copied_from_another_project_is_marked", FILED),
    "one-of-several-lines-is-enough": (
        [(CHECK, "return uid if said == [uid] else None", "return uid if uid in said else None")],
        NOT + "test_a_line_that_says_two_things_is_marked", FILED),
    "recorded-where-nothing-was-due": (
        [(CHECK, "if self.due and charter_of(path) == str(self.project):",
          "if charter_of(path) == str(self.project):")],
        NOLIST + "test_a_readme_filed_where_nothing_was_due_is_never_marked_by_losing_its_line", FILED),
    "an-edit-never-looks-again": (
        [(CHECK, "    fields.update(exemption_lost(root, uid, source, record))\n", "")],
        IS + "test_removing_the_line_restores_the_check_at_the_next_refresh",
        IS + "test_an_edited_charter_stays_unmarked"),
    "a-move-never-looks-again": (
        [(MOVE, "            updates.update(exemption_lost(studio, meta['uid'], path, front(record)))\n", "")],
        KEPT + "test_a_charter_moved_off_its_place_is_due_a_check", FILED),
    "a-re-render-drops-the-record": (
        [(APPLY, '        kept["decision_check_exempt"] = _text(front["decision_check_exempt"])',
          "        pass")],
        KEPT + "test_a_full_re_render_keeps_the_record", FILED),
    "the-record-is-never-written": (
        [(PAIR, "        lines += f\"decision_check_exempt: {_bare_or_quoted(meta['decision_check_exempt'], quote)}\\n\"",
          "        pass")],
        KEPT + "test_the_record_is_on_both_files_and_only_where_a_check_was_due", FILED),
}

if __name__ == "__main__":
    sys.exit(runner.main())
