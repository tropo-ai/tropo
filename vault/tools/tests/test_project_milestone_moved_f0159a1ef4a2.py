"""f0159a1ef4a2: a milestone mark interrupted, whose working deck is then renamed (P-A) or moved into a subfolder (P-B)
before the retry, with or without an ordinary activation between (the activation moves the working record; its uid stays
the same). Found by Argus A222's gate of PR 44 at b65406774; the probes are his
(agents/argus/.tropo-capsule/workspace/a222/probe-pr44/test_argus_a222_probe.py), here with assertions, and Vela V89's
installed cases (a) no activation and (b) an activation between.

The outcome, by Metis G158's ruling on the task: the same command reaches the original journaled operation by the
source's uid and the label, never by where the working deck stands now, and FINISHES it at its journaled target with its
reserved uid, or refuses and lets `--abandon` close that exact line. Never a second milestone, never a hold that no
command clears.

The fixtures and the crash runner are the milestone file's (`Stranded`); this file adds the cases.

    python3 -m pytest vault/tools/tests/test_project_milestone_moved_f0159a1ef4a2.py -q
"""
import hashlib
import json
import os
import re
import shlex
import sys
import subprocess
import unittest
from pathlib import Path

from tests import test_project_inbox_on_activation as fixture
from tests import test_project_milestone_f015d8ac0dc6 as ms

LABEL = ms.LABEL
TOOLS = ms.TOOLS


class Moved(ms.Stranded):
    """A mark killed inside its run, then whatever the person does to the working deck, through the real CLIs."""

    def interrupted(self, step="linked"):
        """The one open line and the working record's memberships. Killed after the final name ("linked"), the half-made
        copy stands at its journaled name with its staging link; killed after the staging copy ("staged"), only the
        staging file exists."""
        self.crash_at(step)
        operation = self.open_operation()
        target = self.target_for()
        self.assertEqual(step == "linked", target.is_file(), "premise: the half-made copy stands only past the final name")
        self.assertEqual(1, len(self.staging()), "premise: its staging file")
        self.assertEqual(self.relative(target), operation["target"], "premise: the line journals that name")
        return operation, target, fixture.front(self.studio.files / f"{self.uid}.md")["member_of"]

    def rename(self):  # P-A: a person renames the deck in Finder
        moved = self.working.with_name("Guest speaker v2.pptx")
        os.rename(self.working, moved)
        return moved

    def move(self):  # P-B: a person drops the deck into a subfolder
        folder = self.working.parent / "presented"
        folder.mkdir()
        moved = folder / self.working.name
        os.rename(self.working, moved)
        return moved

    def activated(self, moved, target):
        """An ordinary activation: it moves the working record to where the deck stands now, its uid unchanged, and names
        the hold once."""
        receipt = self.activate("R2")
        self.assertEqual(self.relative(moved), self.recorded_path(), "premise: the activation moved the working record")
        self.assertEqual([self.held_line(target)], self.held_lines(receipt), receipt)
        return receipt

    def recorded_path(self):
        return fixture.front(self.studio.files / f"{self.uid}.md")["original_path"]

    def abandon_cli(self, expected_code=0):
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root), "--as",
                               "researcher", "milestone", self.uid, "--name", LABEL, "--abandon"],
                              cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(expected_code, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def milestone_rows(self):
        """Every governed milestone of the working deck, from the current index surface."""
        rows = [json.loads(line) for line in self.studio.current_surface.read_text().splitlines()]
        return sorted(row["uid"] for row in rows if row.get("derived_from") == self.uid and row.get("version_role") == "milestone")

    def milestone_files(self):
        """Every visible file of the project named like this mark's copy."""
        return sorted(self.relative(path) for path in self.project.rglob("*")
                      if f" — {LABEL}" in path.name and not path.name.startswith(".") and ".tropo-studio" not in path.parts)

    def quiet_tree(self):
        return {path: data for path, data in self.tree().items() if path != ms.LOCK}

    def assert_finished(self, operation, out, moved, working_before, members, recorded):
        """The retry's end state: the journaled uid, bytes and place on all four surfaces, the line closed, one milestone;
        the working deck where it stands untouched, and its record naming `recorded`."""
        target = self.target_for()
        relative = self.relative(target)
        self.assertEqual({"milestone": relative, "uid": operation["uid"], "content_sha256": operation["source_sha256"],
                          "derived_from": self.uid, "label": LABEL, "persistence": "uncommitted"}, json.loads(out), out)
        self.assertEqual({key: [operation["uid"]] for key in ("companion", "record", "jsonl", "sqlite")}, self.claims(relative))
        self.assertEqual([operation["uid"]], self.milestone_rows(), "one milestone of this deck, the journaled one")
        self.assertEqual([relative], self.milestone_files(), "no second copy beside the deck's new name")
        self.assertEqual(operation["source_sha256"], hashlib.sha256(target.read_bytes()).hexdigest(), "the marked bytes")
        self.assertEqual(f"intact {operation['source_sha256']}\n", self.verify(operation["uid"]))
        self.assert_no_open_line()
        self.assertIn({"id": operation["id"], "done": True}, self.operations(), "the operation is closed as done")
        self.assertEqual([], self.staging(), "no staging file of this operation is left")
        # the copy belongs where it was journaled, with the working file's audience: the folder it sits in and the project
        folder = fixture.front(target.parent / ".tropo-studio" / ".tropo-folder.md")["uid"]
        working = fixture.front(self.studio.files / f"{self.uid}.md")
        for surface in (fixture.front(self.companion_of(target)), fixture.front(self.studio.files / f"{operation['uid']}.md"),
                        self.jsonl_rows(operation["uid"])[0]):
            self.assertEqual([folder, members[1]], surface["member_of"], "the folder it sits in, and the working file's project")
        for surface in (fixture.front(self.studio.files / f"{operation['uid']}.md"), self.jsonl_rows(operation["uid"])[0]):
            self.assertEqual(working["extraction_scope"], surface["extraction_scope"], "the working file's audience")
        self.assertEqual(working_before, self.facts_of(moved), "the working deck, where it stands now, is not read, written or touched")
        self.assertEqual(recorded, working["original_path"])

    # ---- the retry finishes at the journaled target ----

    def finishes_after(self, how):
        """An activation between the crash and the retry: it moved the working record and names the hold."""
        operation, target, members = self.interrupted()
        moved = getattr(self, how)()
        working_before = self.facts_of(moved)
        self.activated(moved, target)
        self.assertTrue(self.unclaimed(target), "premise: the half-made copy is no one's yet")
        out = self.milestone()
        self.assert_finished(operation, out, moved, working_before, members, self.relative(moved))
        self.assertEqual([], self.held_lines(self.activate("R3")), "a closed line is named no more")
        self.assertEqual({key: [operation["uid"]] for key in ("companion", "record", "jsonl", "sqlite")},
                         self.claims(self.relative(target)), "the next activation leaves the one milestone as it is")
        self.assertEqual([operation["uid"]], self.milestone_rows())

    def test_a_renamed_deck_the_same_command_finishes_the_journaled_milestone_at_its_journaled_target(self):
        self.finishes_after("rename")

    def test_a_moved_deck_the_same_command_finishes_the_journaled_milestone_at_its_journaled_target(self):
        self.finishes_after("move")

    def finishes_before_any_activation(self, how):
        """No activation between: the record still names the old path. The staged bytes are the marked bytes, so the
        retry needs no working deck at all."""
        operation, target, members = self.interrupted()
        moved = getattr(self, how)()
        working_before = self.facts_of(moved)
        out = self.milestone()
        self.assert_finished(operation, out, moved, working_before, members, self.relative(self.working))
        # the activation that follows moves the working record, and names no hold: the line is closed
        self.assertEqual([], self.held_lines(self.activate("R2")))
        self.assertEqual(self.relative(moved), self.recorded_path())
        self.assertEqual({key: [operation["uid"]] for key in ("companion", "record", "jsonl", "sqlite")},
                         self.claims(self.relative(target)))
        self.assertEqual([operation["uid"]], self.milestone_rows())
        self.assertEqual([self.relative(target)], self.milestone_files())

    def test_a_renamed_deck_before_any_activation_the_same_command_finishes_from_the_staged_bytes(self):
        self.finishes_before_any_activation("rename")

    def test_a_moved_deck_before_any_activation_the_same_command_finishes_from_the_staged_bytes(self):
        self.finishes_before_any_activation("move")

    def restarts_from_the_deck_where_it_stands(self, how):
        """Killed after the staging copy, the staging file then lost: the copy restarts from the working deck, which the
        Studio can only find once an activation has moved its record."""
        operation, target, members = self.interrupted("staged")
        [staged] = self.staging()
        staged.unlink()
        moved = getattr(self, how)()
        working_before = self.facts_of(moved)
        before = self.quiet_tree()
        out = self.milestone(expected_code=1)
        self.assertTrue(out.startswith("REFUSED: the working file is not where its record says it is (it was renamed or "
                                       "moved), and this mark's staged copy is missing or does not match it; nothing "
                                       "marked. Once an activation has found the file the same command finishes this "
                                       "mark. To give up this mark, run: "), out)
        self.assertIn("--abandon", out)
        self.assertEqual(before, self.quiet_tree(), "the refusal wrote nothing")
        self.activated(moved, target)
        out = self.milestone()
        self.assert_finished(operation, out, moved, working_before, members, self.relative(moved))

    def test_a_renamed_deck_with_its_staged_copy_gone_refuses_before_an_activation_and_restarts_after_it(self):
        self.restarts_from_the_deck_where_it_stands("rename")

    def test_a_moved_deck_with_its_staged_copy_gone_refuses_before_an_activation_and_restarts_after_it(self):
        self.restarts_from_the_deck_where_it_stands("move")

    # ---- --abandon reaches that exact line wherever its target is, with or without an activation between ----

    def abandons(self, how, activate_first):
        operation, target, _members = self.interrupted()
        moved = getattr(self, how)()
        working_before = self.facts_of(moved)
        if activate_first:
            self.activated(moved, target)
        placed = self.facts_of(target)
        proc = self.abandon_cli()
        self.assertEqual({"abandoned": self.relative(target), "uid": operation["uid"], "label": LABEL,
                          "persistence": "uncommitted"}, json.loads(proc.stdout))
        self.assertEqual({"id": operation["id"], "done": True, "abandoned": True}, self.operations()[-1])
        self.assert_no_open_line()
        self.assertEqual([], self.staging(), "its staging link is gone")
        self.assertEqual(placed, self.facts_of(target), "the half-made copy is left, the person's file")
        self.assertEqual(working_before, self.facts_of(moved), "the working deck is not touched")
        self.assertEqual([], self.milestone_rows(), "no milestone was made")
        self.assertEqual([self.relative(target)], self.milestone_files(), "no second copy")
        self.assertEqual([], self.held_lines(self.activate("R3")), "the closed line is named no more")
        self.assertEqual("REFUSED: no interrupted mark of this name is open; nothing abandoned\n",
                         self.abandon_cli(expected_code=1).stderr, "and there is nothing left to abandon")

    def test_a_renamed_deck_abandon_closes_the_line_it_names_and_touches_nothing_else(self):
        self.abandons("rename", activate_first=True)

    def test_a_moved_deck_abandon_closes_the_line_it_names_and_touches_nothing_else(self):
        self.abandons("move", activate_first=True)

    def test_a_renamed_deck_before_any_activation_abandon_closes_the_line_all_the_same(self):
        self.abandons("rename", activate_first=False)

    def test_a_moved_deck_before_any_activation_abandon_closes_the_line_all_the_same(self):
        self.abandons("move", activate_first=False)

    # ---- the Held line names the verbs, and each works as printed ----

    def printed_commands(self, receipt):
        """The two commands the activation's one Held line prints: finish it, and give it up."""
        [line] = self.held_lines(receipt)
        found = re.search(r"\(to finish it run: (?P<finish>.+); to give it up add --abandon\)\Z", line)
        self.assertTrue(found, line)
        return found["finish"], found["finish"] + " --abandon"

    def test_the_held_line_names_a_finish_command_that_works_as_printed(self):
        operation, target, members = self.interrupted()
        moved = self.rename()
        working_before = self.facts_of(moved)
        finish, _abandon = self.printed_commands(self.activated(moved, target))
        proc = self.run_named(finish)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assert_finished(operation, proc.stdout, moved, working_before, members, self.relative(moved))

    def test_the_held_line_names_a_give_up_command_that_works_as_printed(self):
        operation, target, _members = self.interrupted()
        moved = self.move()
        _finish, abandon = self.printed_commands(self.activated(moved, target))
        proc = self.run_named(abandon)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual({"id": operation["id"], "done": True, "abandoned": True}, self.operations()[-1])
        self.assert_no_open_line()
        self.assertEqual([], self.held_lines(self.activate("R3")), "the closed line is named no more")

    def test_a_journal_line_no_mark_could_have_written_holds_with_the_plain_reason_and_prints_no_command(self):
        """The journal is a file a person can edit: a uid or label that is not what a mark writes is never printed as a
        command in a receipt."""
        operation, target, _members = self.interrupted()
        self.edit_open_line(label="presented\x1b[31m 3 December")
        receipt = self.activate("R2")
        self.assertEqual([f"Held {self.relative(target)}: {ms.HOLD}"], self.held_lines(receipt), receipt)
        self.edit_open_line(label=LABEL, source_uid="x; rm -rf /")
        receipt = self.activate("R3")
        self.assertEqual([f"Held {self.relative(target)}: {ms.HOLD}"], self.held_lines(receipt), receipt)

    # ---- a new mark still needs the deck where its record says it is ----

    def test_a_new_mark_of_a_renamed_deck_before_any_activation_still_refuses_as_it_always_did(self):
        """Unchanged by this repair (green on b65406774 too): with no open line there is nothing to resume, and a new mark
        needs the working deck where its record says it is."""
        self.rename()
        before = self.quiet_tree()
        self.assertEqual("REFUSED: not a governed project file with an original\n", self.milestone(expected_code=1))
        self.assertEqual(before, self.quiet_tree(), "nothing was written")

    def test_an_abandon_with_no_open_line_for_a_renamed_deck_says_so_and_writes_nothing(self):
        """Changed by this repair: abandon needs no working deck, so with a deck the record no longer finds and no open
        line it answers the question it was asked (b65406774 said "not a governed project file with an original")."""
        self.rename()
        before = self.quiet_tree()
        proc = self.abandon_cli(expected_code=1)
        self.assertEqual(("", "REFUSED: no interrupted mark of this name is open; nothing abandoned\n"), (proc.stdout, proc.stderr))
        self.assertEqual(before, self.quiet_tree(), "nothing was written")

    # ---- the journaled target is trusted only inside the project that holds the journal ----

    def edit_open_line(self, **changes):
        lines = [json.loads(text) for text in self.journal().read_text().splitlines()]
        [open_line] = [line for line in lines if "target" in line]
        open_line.update(changes)
        self.journal().write_text("".join(json.dumps(line) + "\n" for line in lines))
        return open_line

    OUTSIDE = "vault/escape — presented 3 December.pptx"

    def outside_the_project(self):
        """The open line's target edited to a name in the Studio but outside the project, with a file beside it that is
        named exactly like one of this operation's staging files."""
        operation, _target, _members = self.interrupted()
        litter = self.root / f"vault/.escape — presented 3 December.pptx.{operation['uid']}.1.1.tmp"
        litter.write_bytes(b"not this project's")
        self.edit_open_line(target=self.OUTSIDE)
        return operation, litter

    def test_a_journaled_target_outside_the_project_the_retry_refuses_by_name_and_writes_nothing(self):
        self.outside_the_project()
        before = self.quiet_tree()
        out = self.milestone(expected_code=1)
        self.assertTrue(out.startswith("REFUSED: the interrupted mark's journaled target is outside this project; "
                                       "nothing marked. To give up this mark, run: "), out)
        self.assertIn("--abandon", out)
        self.assertEqual(before, self.quiet_tree(), "the refusal wrote nothing")
        self.assertFalse((self.root / self.OUTSIDE).exists())

    def test_a_journaled_target_outside_the_project_abandon_closes_the_line_and_touches_no_file_there(self):
        operation, litter = self.outside_the_project()
        proc = self.abandon_cli()
        self.assertEqual(self.OUTSIDE, json.loads(proc.stdout)["abandoned"])
        self.assertEqual({"id": operation["id"], "done": True, "abandoned": True}, self.operations()[-1])
        self.assert_no_open_line()
        self.assertTrue(litter.is_file(), "no file outside the project was removed")
        self.assertEqual(b"not this project's", litter.read_bytes())

    def test_a_journaled_target_whose_folder_is_gone_refuses_by_name_and_abandon_closes_it(self):
        operation, _target, _members = self.interrupted()
        gone = self.relative(self.working.parent / "gone" / self.target_for().name)
        self.edit_open_line(target=gone)
        before = self.quiet_tree()
        out = self.milestone(expected_code=1)
        self.assertTrue(out.startswith("REFUSED: the folder of the interrupted mark ("), out)
        self.assertIn(") is gone or holds no folder record; nothing marked. To give up this mark, run: ", out)
        self.assertIn("--abandon", out)
        self.assertNotIn("Traceback", out)
        self.assertEqual(before, self.quiet_tree(), "the refusal wrote nothing")
        proc = self.abandon_cli()
        self.assertEqual(gone, json.loads(proc.stdout)["abandoned"])
        self.assert_no_open_line()


# ---- the audience of the Held reason: a command and a uid only for an actor who may see the source -------------------------

class HeldAudience(ms.TwoReaders, ms.Stranded):
    """Argus A222's P-E on 6234a9203 and Metis G158's merge blocker (evt 526): the Held reason names the working deck's uid
    and a command that acts on it, so it is shown only to an actor the established visibility decision lets see that deck
    (`pair_move.visible`, which `apply` already uses for every uid it prints). Anyone else, and a step that does not know
    its actor, gets the reason as it was before the commands were added: the path and the sentence, no uid, no label of
    the deck's, no command."""

    def strand(self):
        self.share_the_project()
        self.install_two_readers()
        self.crash_at("linked")
        return self.open_operation(), self.relative(self.target_for())

    def reasons(self, actor):
        from lib.held_paths import held_notices, held_paths
        return held_notices(self.project, self.root, actor), held_paths(self.project, self.root, actor)

    def assert_plain(self, reasons, key):
        notices, held = reasons
        for surface in (notices, held):
            self.assertEqual(ms.HOLD, surface[key])
            self.assertNotIn(self.uid, surface[key])
            self.assertNotIn("tropo-project", surface[key])
            self.assertNotIn("--abandon", surface[key])

    def test_an_actor_who_may_see_the_deck_is_given_both_commands_with_its_own_as(self):
        _operation, key = self.strand()
        for actor in ("researcher", ms.PRIVILEGED):
            notices, held = self.reasons(actor)
            command = f"python3 vault/tools/tropo-project.py --as {actor} milestone {self.uid} --name {shlex.quote(LABEL)}"
            expected = f"{ms.HOLD} (to finish it run: {command}; to give it up add --abandon)"
            self.assertEqual(expected, notices[key], actor)
            self.assertEqual(expected, held[key], actor)

    def test_an_ordinary_principal_who_may_not_see_the_deck_gets_the_plain_reason_only(self):
        _operation, key = self.strand()
        self.assert_plain(self.reasons(ms.ORDINARY), key)

    def test_an_actor_the_step_cannot_name_gets_the_plain_reason_only(self):
        _operation, key = self.strand()
        self.assert_plain(self.reasons(None), key)

    def test_an_actor_whose_visibility_cannot_be_read_gets_the_plain_reason_only(self):
        _operation, key = self.strand()
        from unittest import mock
        from lib import pair_move
        with mock.patch.object(pair_move, "visible", side_effect=ValueError("project move visibility is unavailable")):
            self.assert_plain(self.reasons("researcher"), key)


# ---- the control: each slip below turns its named tests red --------------------------------------------------------------

REACHED = ms.REACHED
MOVED = "Moved::"
AUDIENCE = "HeldAudience::"
PLAIN = "AssertionError: 'an interrupted milestone is waiting for its retry' != "
FINISH_ACTIVATED = (
    MOVED + "test_a_renamed_deck_the_same_command_finishes_the_journaled_milestone_at_its_journaled_target",
    MOVED + "test_a_moved_deck_the_same_command_finishes_the_journaled_milestone_at_its_journaled_target")
FINISH_STALE = (
    MOVED + "test_a_renamed_deck_before_any_activation_the_same_command_finishes_from_the_staged_bytes",
    MOVED + "test_a_moved_deck_before_any_activation_the_same_command_finishes_from_the_staged_bytes")
ABANDON_ACTIVATED = (
    MOVED + "test_a_renamed_deck_abandon_closes_the_line_it_names_and_touches_nothing_else",
    MOVED + "test_a_moved_deck_abandon_closes_the_line_it_names_and_touches_nothing_else")
ABANDON_STALE = (
    MOVED + "test_a_renamed_deck_before_any_activation_abandon_closes_the_line_all_the_same",
    MOVED + "test_a_moved_deck_before_any_activation_abandon_closes_the_line_all_the_same")
RESTART = (
    MOVED + "test_a_renamed_deck_with_its_staged_copy_gone_refuses_before_an_activation_and_restarts_after_it",
    MOVED + "test_a_moved_deck_with_its_staged_copy_gone_refuses_before_an_activation_and_restarts_after_it")
TARGET_KEYED = ("    if operation is not None and operation.get(\"target\") != {relative}:\n"
                "        @REACHED@\n"
                "        operation = None\n")


class ControlTheMovedDeckTestsAreLoadBearing(ms.AC8EachPartIsLoadBearing):
    """The milestone file's mutation harness, pointed at this file's tests. Each slip below, applied to a throwaway copy of
    the tools, turns its named tests red BY ASSERTION, the mutated code must have run, and the restored copy is green
    again. (a) and (b) restore the target-keyed match this repair removed, in `mark` and in `abandon`: someone who thinks
    "the same name" means the name the working deck composes today. (c) trusts a journaled target anywhere in the Studio.
    (d) makes a missing working deck refuse a resumed mark or an abandon again, as an activation-less rename did. (e) reads
    a working deck that is not there."""

    MODULE = Path(__file__).name
    TEST_FILES = (*ms.AC8EachPartIsLoadBearing.TEST_FILES, "test_project_milestone_f015d8ac0dc6.py")
    MUTATIONS = {
        "a": ("someone matches the open operation by the target the working deck's path composes today, in mark",
              "lib/project_milestones.py",
              "    resumed = operation is not None\n",
              TARGET_KEYED.format(relative="relative") + "    resumed = operation is not None\n",
              FINISH_ACTIVATED, "AssertionError: {'mil["),
        "b": ("someone matches the open operation by the target the working deck's path composes today, in abandon",
              "lib/project_milestones.py",
              "    if operation is None:\n"
              "        raise ValueError(\"no interrupted mark of this name is open; nothing abandoned\")\n",
              TARGET_KEYED.format(relative="_relative") + "    if operation is None:\n"
              "        raise ValueError(\"no interrupted mark of this name is open; nothing abandoned\")\n",
              ABANDON_ACTIVATED, "0 != 1 : REFUSED: no interrupted mark of this name is open; nothing abandoned"),
        "c1": ("someone trusts a journaled target anywhere in the Studio, in mark",
               "lib/project_milestones.py",
               "    if target == home or not target.is_relative_to(home) or target.parent.resolve() != target.parent:\n"
               "        return None\n",
               "    @REACHED@\n"
               "    if target == home or target.parent.resolve() != target.parent:\n"
               "        return None\n",
               (MOVED + "test_a_journaled_target_outside_the_project_the_retry_refuses_by_name_and_writes_nothing",),
               "REFUSED: the folder of the interrupted mark (vault) is gone or holds no folder record"),
        "c2": ("someone trusts a journaled target anywhere in the Studio, in abandon",
               "lib/project_milestones.py",
               "    if target == home or not target.is_relative_to(home) or target.parent.resolve() != target.parent:\n"
               "        return None\n",
               "    @REACHED@\n"
               "    if target == home or target.parent.resolve() != target.parent:\n"
               "        return None\n",
               (MOVED + "test_a_journaled_target_outside_the_project_abandon_closes_the_line_and_touches_no_file_there",),
               "False is not true : no file outside the project was removed"),
        "d1": ("someone makes a working deck that is not at its record refuse a resumed mark again",
               "lib/project_milestones.py",
               "     journal) = _prepare(root, uid, label, actor, slug, index, require_writable, need_source=False)\n",
               "     journal) = _prepare(root, uid, label, actor, slug, index, require_writable, need_source=True)\n"
               "    @REACHED@\n",
               FINISH_STALE, "1 != 0 : REFUSED: not a governed project file with an original"),
        "d2": ("someone makes a working deck that is not at its record refuse an abandon again",
               "lib/project_milestones.py",
               "    label, _source, _c, _f, _r, _p, _fo, _s, _target, _tc, _relative, journal = _prepare(\n"
               "        root, uid, label, actor, slug, index, require_writable, need_source=False)\n"
               "    operation = _open_operation(journal, uid, label, root)\n"
               "    if operation is None:\n",
               "    @REACHED@\n"
               "    label, _source, _c, _f, _r, _p, _fo, _s, _target, _tc, _relative, journal = _prepare(\n"
               "        root, uid, label, actor, slug, index, require_writable, need_source=True)\n"
               "    operation = _open_operation(journal, uid, label, root)\n"
               "    if operation is None:\n",
               ABANDON_STALE, "0 != 1 : REFUSED: not a governed project file with an original"),
        "e": ("someone reads the working deck without asking whether it is there",
              "lib/project_milestones.py",
              "                if not source.is_file():\n"
              "                    raise ValueError(\n",
              "                @REACHED@\n"
              "                if False:\n"
              "                    raise ValueError(\n",
              RESTART, "False is not true : REFUSED: [Errno 2] No such file or directory"),
        "f1": ("someone prints the commands without asking whether the actor may see the working file",
               "lib/project_milestones.py",
               "    if not _may_see(studio, actor, uid):\n        return HOLD\n",
               "    @REACHED@\n",
               (AUDIENCE + "test_an_ordinary_principal_who_may_not_see_the_deck_gets_the_plain_reason_only",
                AUDIENCE + "test_an_actor_the_step_cannot_name_gets_the_plain_reason_only",
                AUDIENCE + "test_an_actor_whose_visibility_cannot_be_read_gets_the_plain_reason_only"), PLAIN),
        "f2": ("someone lets a step that cannot name its actor see the working file",
               "lib/project_milestones.py",
               "    if not actor:\n        return False\n",
               "    if not actor:\n        @REACHED@\n        return True\n",
               (AUDIENCE + "test_an_actor_the_step_cannot_name_gets_the_plain_reason_only",), PLAIN),
        "f3": ("someone treats a visibility decision that cannot be read as permission",
               "lib/project_milestones.py",
               "    except Exception:\n        return False\n",
               "    except Exception:\n        @REACHED@\n        return True\n",
               (AUDIENCE + "test_an_actor_whose_visibility_cannot_be_read_gets_the_plain_reason_only",), PLAIN),
    }

    def test_control_a_the_retry_matches_by_the_target_now_composed_goes_red(self):
        self.check_mutation("a")

    def test_control_b_the_abandon_matches_by_the_target_now_composed_goes_red(self):
        self.check_mutation("b")

    def test_control_c_a_journaled_target_outside_the_project_is_trusted_goes_red(self):
        self.check_mutation("c1")  # at the retry's refusal
        self.check_mutation("c2")  # at the file abandon would remove

    def test_control_d_a_deck_the_record_does_not_find_refuses_a_resumed_mark_or_abandon_goes_red(self):
        self.check_mutation("d1")  # the retry
        self.check_mutation("d2")  # the abandon

    def test_control_e_a_missing_working_deck_is_read_goes_red(self):
        self.check_mutation("e")

    def test_control_f_the_commands_shown_to_an_actor_who_may_not_see_the_deck_goes_red(self):
        self.check_mutation("f1")  # no visibility check at all
        self.check_mutation("f2")  # an actor the step cannot name may see
        self.check_mutation("f3")  # a decision that cannot be read is permission


# the inherited tests belong to the milestone file's own mutations: hide them from the runner here
for _name in [n for n in dir(ms.AC8EachPartIsLoadBearing) if n.startswith("test_")]:
    setattr(ControlTheMovedDeckTestsAreLoadBearing, _name, None)


if __name__ == "__main__":
    unittest.main()
