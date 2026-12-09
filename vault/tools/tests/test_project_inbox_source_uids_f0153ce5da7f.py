"""The filing receipt carries the source uid and kind (f0153ce5da7f; Argus A224 evt 3638 and his gate evt 3648).

A project's check of a newly filed source names the source by uid. Activation filing printed the path and not the uid
(`Filed locally (uncommitted): <path>`), so the agent had to open the companion record to learn it. Contract, ruled by
Argus: every file that gets a NEW uid in a pass is a source, and its kind is recorded. The receipt gains one line per
such file: ``  Source uid: <uid> <kind>  <path>``.

* ``filed``: a file the walker filed for the first time.
* ``copy``: a byte-identical copy of a file already governed (the move pass).
* ``revision-candidate``: a returned revision of a working file (the move pass).
* ``new``: a returned file with more than one possible target, filed as new (the move pass).

The uid is the hex word after ``Source uid:``, the kind is the word after it, and the path is everything after the two
spaces that follow, so a machine splits the line whatever the name holds (a comma, an equals sign, a space); the first
form, a one-line list, could not be split when a name held ``, `` or `` = `` (independent review F1). The lines have
their own prefix: the lines the activation test pins line for line (tests/test_project_bring_f015aed07f0d.py,
INTAKE_LINES) are untouched.

The scratch Studio is the project-inbox fixture, run through the real boot command.
"""
import re
import shutil
import unittest
from unittest import mock

from tests import test_project_inbox_on_activation as fixture
from tests import test_project_revision_f015d52162cf as revision

LINE = re.compile(r"  Source uid: ([0-9a-f]{8,12}) (filed|copy|revision-candidate|new)  (.+)")


class _Parsing:
    """Reading the receipt, shared by the two fixtures below."""

    def relative(self, path) -> str:
        return str(path.relative_to(self.root))

    def uid_lines(self, receipt: str) -> list:
        return [text for text in receipt.splitlines() if text.startswith("  Source uid:")]

    def parsed(self, receipt: str) -> dict:
        """path -> (uid, kind), split only by the line's own shape."""
        found = {}
        for text in self.uid_lines(receipt):
            match = LINE.fullmatch(text)
            self.assertIsNotNone(match, f"not a Source uid line: {text!r}")
            found[match.group(3)] = (match.group(1), match.group(2))
        return found

    def uid_of(self, path) -> str:
        companion = path.parent / ".tropo-studio" / (path.name + ".tropo.md")
        return fixture.front(companion)["uid"]


class UidCase(_Parsing, fixture.ProjectInboxActivation):
    """The parent's setup and real boot CLI. Its own test cases are not run here."""


for _name in [n for n in dir(fixture.ProjectInboxActivation) if n.startswith("test_")]:
    setattr(UidCase, _name, None)


class FilingPrintsTheUid(UidCase):
    def test_a_filed_file_gets_one_line_naming_its_uid_and_kind(self):
        receipt = self.activate("R1")
        self.assertEqual(len(self.uid_lines(receipt)), 1, receipt)
        self.assertEqual(self.parsed(receipt), {self.relative(self.drop): (self.uid_of(self.drop), "filed")}, receipt)

    def test_two_files_filed_together_each_get_a_line(self):
        second = self.drop.with_name("Second note.txt")
        second.write_text("A second dropped note.\n")
        receipt = self.activate("R1")
        self.assertEqual(len(self.uid_lines(receipt)), 2, receipt)
        self.assertEqual(self.parsed(receipt),
                         {self.relative(path): (self.uid_of(path), "filed") for path in (self.drop, second)}, receipt)

    def test_awkward_names_still_split_exactly(self):
        # A comma, an equals sign, spaces and a subfolder: the names the one-line list could not be split on.
        folder = self.drop.parent / "sub dir"
        folder.mkdir()
        awkward = [self.drop.with_name("a, b.txt"), self.drop.with_name("x = y.txt"), folder / "deep, one = 2.txt"]
        for path in awkward:
            path.write_text(f"{path.name}\n")
        receipt = self.activate("R1")
        expected = {self.relative(path): (self.uid_of(path), "filed") for path in (self.drop, *awkward)}
        self.assertEqual(self.parsed(receipt), expected, receipt)
        self.assertEqual(len(self.uid_lines(receipt)), len(expected), receipt)

    def test_control_a_pass_that_files_nothing_prints_no_uid_line(self):
        self.activate("R1")
        again = self.activate("R2")
        self.assertEqual(self.uid_lines(again), [], again)

    def test_control_the_pinned_lines_are_exactly_what_they_were(self):
        receipt = self.activate("R1")
        self.assertIn("filed 1", receipt)
        # The whole line, not a substring: appending a uid to it would still contain the path.
        filed = [text for text in receipt.splitlines() if text.startswith("  Filed locally")]
        self.assertEqual(filed, [f"  Filed locally (uncommitted): {self.relative(self.drop)}"], receipt)
        self.assertNotIn("Source uid", re.sub(r"(?m)^  Source uid:.*$", "", receipt))

    def test_a_file_already_governed_is_not_named_again_when_a_new_one_arrives(self):
        self.activate("R1")
        later = self.drop.with_name("Later note.txt")
        later.write_text("A note dropped after the first pass.\n")
        receipt = self.activate("R2")
        self.assertEqual(self.parsed(receipt), {self.relative(later): (self.uid_of(later), "filed")}, receipt)


class MoveCase(_Parsing, revision.RevisionClassification):
    """The revision suite's fixture: a deck with a stable identity, already filed (`R1stable`). Its own tests are not
    run here."""


for _name in [n for n in dir(revision.RevisionClassification) if n.startswith("test_")]:
    setattr(MoveCase, _name, None)


class TheMovePassFilesAreSourcesToo(MoveCase):
    """Files the move pass gives a new uid (a copy, a returned revision, a return with two possible targets) print
    their uid on their own existing line, and now also on a `Source uid:` line with their kind."""

    def test_a_returned_revision_is_named_as_a_revision_candidate(self):
        returned = self.returned_deck()
        receipt = self.activate("R2")
        uid = fixture.front(self.companion_of(returned))["uid"]
        self.assertEqual(self.parsed(receipt), {self.relative(returned): (uid, "revision-candidate")}, receipt)
        self.assertIn(f"Revision candidate locally (uncommitted): {self.relative(returned)} ({uid})", receipt)

    def test_an_identical_copy_is_named_as_a_copy(self):
        copy = self.project / "01-inbox" / "Identical return.pptx"
        shutil.copyfile(self.working, copy)
        receipt = self.activate("R2copy")
        uid = fixture.front(self.companion_of(copy))["uid"]
        self.assertEqual(self.parsed(receipt), {self.relative(copy): (uid, "copy")}, receipt)
        self.assertIn(f"Copied locally (uncommitted): {self.relative(copy)} ({uid})", receipt)

    def test_a_return_with_two_possible_targets_is_named_as_new(self):
        second = self.project / "01-inbox" / "Second working.pptx"
        shutil.copyfile(self.working, second)
        self.activate("R2duplicate")                       # the copy: its own pass
        returned = self.returned_deck()
        receipt = self.activate("R3ambiguous")
        uid = fixture.front(self.companion_of(returned))["uid"]
        self.assertEqual(self.parsed(receipt), {self.relative(returned): (uid, "new")}, receipt)
        self.assertIn(f"Filed as new locally (uncommitted): {self.relative(returned)} ({uid})", receipt)

    def test_an_operation_finished_from_an_interrupted_pass_is_named_when_it_finishes(self):
        """A pass killed after the pair was placed and before its journal line closed leaves an open operation; the
        next pass finishes it inside `apply`. That file got its uid in the interrupted pass, but it is filed, and so
        a source, when this one finishes it: it is named once, and not again by the pass after."""
        from lib import pair_move, project_inbox
        returned = self.returned_deck()
        real = pair_move.append

        def interrupted(path, value):
            if path.name == "move-journal.jsonl" and value.get("done"):
                raise RuntimeError("pair filed before closing the copy operation")
            return real(path, value)

        with mock.patch.object(pair_move, "append", interrupted):
            with self.assertRaises(RuntimeError):
                project_inbox.file_drops(self.root, "researcher", "candidate-fault")
        uid = fixture.front(self.companion_of(returned))["uid"]
        receipt = self.activate("R3retry")
        self.assertEqual(self.parsed(receipt), {self.relative(returned): (uid, "revision-candidate")}, receipt)
        self.assertEqual(self.uid_lines(self.activate("R4")), [])

    def test_control_a_pass_that_mints_nothing_prints_no_line(self):
        again = self.activate("R2none")
        self.assertEqual(self.uid_lines(again), [], again)

    def test_control_the_move_pass_lines_are_exactly_what_they_were(self):
        returned = self.returned_deck()
        receipt = self.activate("R2")
        uid = fixture.front(self.companion_of(returned))["uid"]
        moved = [text for text in receipt.splitlines() if text.startswith("  Revision candidate locally")]
        self.assertEqual(len(moved), 1, receipt)
        self.assertTrue(moved[0].startswith(f"  Revision candidate locally (uncommitted): {self.relative(returned)} ({uid});"),
                        moved[0])
        self.assertNotIn("Source uid", moved[0])


if __name__ == "__main__":
    unittest.main()
