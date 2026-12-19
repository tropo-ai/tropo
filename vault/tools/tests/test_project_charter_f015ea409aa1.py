"""f015ea409aa1: the project's own charter is filed like any source and is not marked for a decision check.

The charter is exactly `<home>/README.md` whose front matter says `charter_for: <this project's uid>`, once and as
one plain value. Anything else named README is evidence and is marked as before (Argus A228,
evt_b51c083be28ac6fe_00004090). Every file here is invented; the Studios are the check-at-filing fixtures.

    python3 -B -m pytest vault/tools/tests/test_project_charter_f015ea409aa1.py
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests import test_check_at_filing_f01588146fda as filing  # noqa: E402
from tests import test_project_inbox_on_activation as fixture  # noqa: E402

PROJECT, SIBLING = fixture.PROJECT, fixture.SIBLING
HOME, INBOX = filing.HOME, filing.INBOX
CHARTER = HOME + "/README.md"
ABSENT = ("<absent>", "<absent>")
UNCHECKED = ("unchecked", "unchecked")


def text(*header, body="## Purpose\n\nChoose a venue for the invented spring workshop.\n"):
    front = "".join(line + "\n" for line in header)
    return (f"---\n{front}---\n\n" if header else "") + "# Spring workshop\n\n" + body


MARKED = f"charter_for: {PROJECT}"


class _Charter(filing._Studio):
    def setUp(self):
        super().setUp()
        self.name_list(filing.accepted(3))
        self._run = 0

    def file(self):
        """File what is waiting, by the route an activation takes."""
        self._run += 1
        return self.activate(f"C{self._run}")

    def state(self, relative):
        return self.both(self.uid_at(relative))

    def assert_exempt(self, receipt):
        uid = self.uid_at(CHARTER)
        self.assertEqual(self.both(uid), ABSENT, receipt)
        self.assertNotIn(uid, "\n".join(self.check_lines(receipt)), receipt)


class TheCharterIsNotEvidence(_Charter):
    def test_the_marked_charter_is_filed_and_not_marked(self):
        self.plant(CHARTER, text(MARKED))
        receipt = self.file()
        self.assertIn(f"filed  {CHARTER}", receipt)
        self.assert_exempt(receipt)

    def test_a_quoted_uid_names_the_project_too(self):
        self.plant(CHARTER, text(f'charter_for: "{PROJECT}"'))
        self.assert_exempt(self.file())

    def test_an_edited_charter_stays_unmarked(self):
        self.plant(CHARTER, text(MARKED))
        self.file()
        self.plant(CHARTER, text(MARKED, body="## Purpose\n\nThe venue is chosen.\n"))
        receipt = self.file()
        self.assertIn("Refreshed locally", receipt)
        self.assert_exempt(receipt)

    def test_removing_the_line_restores_the_check_at_the_next_refresh(self):
        self.plant(CHARTER, text(MARKED))
        self.assert_exempt(self.file())
        self.plant(CHARTER, text(body="## Purpose\n\nNo longer a charter.\n"))
        receipt = self.file()
        self.assertEqual(self.state(CHARTER), UNCHECKED, receipt)

    def test_another_projects_uid_restores_the_check_at_the_next_refresh(self):
        self.plant(CHARTER, text(MARKED))
        self.assert_exempt(self.file())
        self.plant(CHARTER, text(f"charter_for: {SIBLING}", body="## Purpose\n\nCopied over.\n"))
        receipt = self.file()
        self.assertEqual(self.state(CHARTER), UNCHECKED, receipt)


class EverythingElseIsStillEvidence(_Charter):
    def test_a_readme_brought_by_name_is_marked_even_with_the_line(self):
        self.plant("fair-notes/README.md", text(MARKED))
        out = self.bring_named("fair-notes/README.md")
        self.assertEqual(self.state(INBOX + "/README.md"), UNCHECKED, out)

    def test_a_readme_at_the_home_root_without_the_line_is_marked(self):
        self.plant(CHARTER, text())
        receipt = self.file()
        self.assertEqual(self.state(CHARTER), UNCHECKED, receipt)

    def test_a_charter_copied_from_another_project_is_marked(self):
        self.plant(CHARTER, text(f"charter_for: {SIBLING}"))
        receipt = self.file()
        self.assertEqual(self.state(CHARTER), UNCHECKED, receipt)

    def test_the_line_on_another_file_is_marked(self):
        for relative in (HOME + "/notes.md", INBOX + "/README.md"):
            with self.subTest(relative):
                self.plant(relative, text(MARKED, body=f"## Purpose\n\n{relative}\n"))
                receipt = self.file()
                self.assertEqual(self.state(relative), UNCHECKED, receipt)

    def test_a_line_that_says_two_things_is_marked(self):
        self.plant(CHARTER, text(f"charter_for: {SIBLING}", MARKED))
        receipt = self.file()
        self.assertEqual(self.state(CHARTER), UNCHECKED, receipt)

    def test_a_list_of_uids_is_marked(self):
        self.plant(CHARTER, text(f"charter_for: [{PROJECT}, {SIBLING}]"))
        receipt = self.file()
        self.assertEqual(self.state(CHARTER), UNCHECKED, receipt)

    def test_adding_the_line_later_does_not_clear_an_existing_mark(self):
        self.plant(CHARTER, text())
        self.file()
        self.plant(CHARTER, text(MARKED))
        receipt = self.file()
        self.assertEqual(self.state(CHARTER), UNCHECKED, receipt)


class TheExemptionIsRecorded(_Charter):
    """Argus A228, evt_b51c083be28ac6fe_00004092: a record of a prior exemption only."""

    def exempt(self, relative):
        uid = self.uid_at(relative)
        return self.both(uid, "decision_check_exempt")

    def test_the_record_is_on_both_files_and_only_where_a_check_was_due(self):
        self.plant(CHARTER, text(MARKED))
        self.plant(HOME + "/notes.md", text())
        self.file()
        self.assertEqual(self.exempt(CHARTER), ("charter", "charter"))
        self.assertEqual(self.exempt(HOME + "/notes.md"), ABSENT)

    def test_adding_the_line_back_does_not_clear_the_mark_it_earned(self):
        self.plant(CHARTER, text(MARKED))
        self.file()
        self.plant(CHARTER, text(body="## Purpose\n\nThe line is gone.\n"))
        self.file()
        self.assertEqual(self.exempt(CHARTER), ABSENT)
        self.plant(CHARTER, text(MARKED, body="## Purpose\n\nThe line is back.\n"))
        receipt = self.file()
        self.assertEqual(self.state(CHARTER), UNCHECKED, receipt)
        self.assertEqual(self.exempt(CHARTER), ABSENT)

    def test_a_charter_moved_off_its_place_is_due_a_check(self):
        self.plant(CHARTER, text(MARKED))
        self.file()
        uid = self.uid_at(CHARTER)
        (self.root / CHARTER).rename(self.root / INBOX / "old charter.md")
        receipt = self.file()
        self.assertEqual(self.uid_at(INBOX + "/old charter.md"), uid, receipt)
        self.assertEqual(self.both(uid), UNCHECKED, receipt)
        self.assertEqual(self.both(uid, "decision_check_exempt"), ABSENT, receipt)

    def test_a_full_re_render_keeps_the_record(self):
        from lib import import_apply, import_pair
        self.plant(CHARTER, text(MARKED))
        self.file()
        uid = self.uid_at(CHARTER)
        front = fixture.front(self.root / filing.companion_of(CHARTER))
        kept = import_apply.check_fields(front)
        self.assertEqual(kept.get("decision_check_exempt"), "charter", kept)
        self.assertNotIn("decision_check", kept)
        self.assertIn("decision_check_exempt: charter\n", import_pair._check_lines(kept, str))
        self.assertIn("decision_check_exempt", import_pair.PAIR_KEYS)
        self.assertEqual(self.entry(uid).get("decision_check_exempt"), "charter")


class NoDecisionListNothingChanges(filing._Studio):
    """A project that names no decision list: no check was due, so nothing is recorded and an edit marks nothing."""

    def test_a_readme_filed_where_nothing_was_due_is_never_marked_by_losing_its_line(self):
        self.plant(CHARTER, text(MARKED))
        self.activate("N1")
        uid = self.uid_at(CHARTER)
        self.assertEqual(self.both(uid, "decision_check_exempt"), ABSENT)
        self.name_list(filing.accepted(3))
        self.plant(CHARTER, text(body="## Purpose\n\nEdited after the list was made.\n"))
        receipt = self.activate("N2")
        self.assertEqual(self.both(uid), ABSENT, receipt)


# The inherited fixtures' own cases belong to their own files.
for _name in [n for n in dir(fixture.ProjectInboxActivation) if n.startswith("test_")]:
    setattr(_Charter, _name, None)


if __name__ == "__main__":
    unittest.main()
