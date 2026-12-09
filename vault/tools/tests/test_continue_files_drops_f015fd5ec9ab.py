"""f015fd5ec9ab: "Let's continue this project" files what was dropped in that project's inbox.

A file a person drops into a project's `01-inbox/` was filed only by the activation of the agent whose bound home is
that project. The concierge has no bound home, so a project a person made was nobody's, and its drops were never
filed. `tropo-project.py --as <actor> continue <project>` is the explicit continuation of one selected project: it
resolves the project's home and the acting identity as `bring` does, applies bring's access rule and its shared
checkout rule, files that home's pending drops through the one filing function (`lib/project_inbox.file_project`),
and renders and names the project board. Through the real command line, in fixture Studios whose every file is
invented (the two-project fixture of the activation suite, with a concierge agent `po` added, whose own home is
neither project).

The receipt, pinned here so the tests can say what they mean (stdout, one fact per line):

- `continue: <title> (<uid>) at <home>`, first;
- then the filing receipt exactly as `file_project` gives it (`<home>: filed N, already governed N, refreshed N`,
  its `Filed locally`, `Source uid:` and other lines), or, when nothing was filed and the receipt has nothing more to
  say, the one line `no new drops: nothing is waiting to be filed in <home>` (with how many were filed before);
- or, when the drops could not be filed, `still pending: <reason>` and then `  retry: <the exact command>`;
- or, refused before anything was filed, `nothing filed: <reason>` (and the retry line);
- `board: <the board's path>`, last, once the drops were filed or are still pending.

Exit 0 when the drops are filed or there are none; 1 when any is still pending or the call was refused.

    python3 -B -m unittest tests.test_continue_files_drops_f015fd5ec9ab        (from vault/tools)
"""
from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests import test_project_inbox_on_activation as inbox_tests  # noqa: E402
from tests.test_project_inbox_on_activation import PROJECT, SIBLING, front  # noqa: E402
from tests.test_project_bring_f015aed07f0d import (  # noqa: E402
    LOCKS, STRICT, assert_unique, changes, cli, freshen, head, public_project, shared_checkout, snapshot)

CONCIERGE = "po"
SALE = "summer festival"                     # the selected project: no agent's home
SALE_HOME = "projects/summer festival"
TRANSCRIPT = SALE_HOME + "/01-inbox/meeting transcript.md"
WORKSHOP_HOME = "projects/spring workshop"  # the sibling: the researcher agent's own home
GUEST = WORKSHOP_HOME + "/01-inbox/Guest speaker.pptx"
TRANSCRIPT_BYTES = b"# Invented planning meeting\n\nAn invented transcript: stalls, a raffle, two volunteers.\n"
RETRY = re.compile(r"^\s*retry: (python3 vault/tools/tropo-project\.py .+)$", re.M)


def companion(relative):
    head_, _, name = relative.rpartition("/")
    return head_ + "/.tropo-studio/" + name + ".tropo.md"


class Fixture:
    """The activation suite's two governed projects, the selected project's inbox holding one Markdown drop (Mike's
    case: a meeting transcript copied into the inbox), and a concierge agent `po` whose own root is no project."""

    def __init__(self, case: unittest.TestCase):
        fx = inbox_tests.ProjectInboxActivation()
        fx.setUp()
        case.addCleanup(fx.doCleanups)
        self.fx, self.root, self.studio = fx, fx.root, fx.studio
        po = self.root / "agents/po"
        po.mkdir(parents=True)
        (po / "po-activation.md").write_text(
            '---\ntype: agent-activation-pointer\nagent: po\nagent_root_uid: "aaaa00000045"\n'
            'agent_uid: "aaaa00000046"\n---\n')
        (self.studio.files / "aaaa00000045.md").write_text(
            '---\nuid: "aaaa00000045"\ntype: project\ntitle: Concierge root\nstate: active\nstatus: active\n'
            'schema_version: 2\n---\n')
        (self.root / "vault/agents/aaaa00000046.md").write_text(
            '---\nuid: "aaaa00000046"\ntype: agent\nagent: po\nagent_root_uid: "aaaa00000045"\n'
            'member_of: ["aaaa00000045"]\n---\n')
        freshen(self, "aaaa00000045", "aaaa00000046")
        (self.root / SALE_HOME / "01-inbox/Summer speaker.pptx").unlink()
        self.plant(TRANSCRIPT, TRANSCRIPT_BYTES)

    def plant(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def run(self, *args, actor=CONCIERGE, prelude=None):
        return cli(self.root, *args, actor=actor, prelude=prelude)

    def cont(self, project=SALE, actor=CONCIERGE, prelude=None):
        return self.run("continue", project, actor=actor, prelude=prelude)

    def filed_uid(self, relative, project=None):
        """The uid `relative` is filed under (companion, one Vault record, one JSONL row, one SQLite entry, each a
        member of `project`), or None when it has no companion."""
        side = self.root / companion(relative)
        if not side.is_file():
            return None
        uid = str(front(side)["uid"])
        record = self.studio.files / f"{uid}.md"
        assert record.is_file(), f"{relative} has a companion but no Vault record"
        assert front(record)["original_path"] == relative, (relative, front(record))
        if project:
            assert project in front(record)["member_of"], (relative, front(record)["member_of"])
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            assert db.execute("SELECT COUNT(*) FROM entries WHERE uid=?", (uid,)).fetchone() == (1,), (
                f"{relative} ({uid}) has no index entry")
        return uid

    def person(self):
        """An invented person, Pat, as the bring suite plants one."""
        self.plant("vault/files/aaaa00000050.md",
                   b'---\nuid: "aaaa00000050"\ntype: principal\nprincipal_class: human\nstatus: active\n'
                   b'state: active\nname: "Pat Example"\nslug_aliases: [pat]\nschema_version: 2\n---\n'
                   b'An invented person.\n')
        freshen(self, "aaaa00000050")


def out(result):
    return result.stdout + "\n" + result.stderr


def body(result):
    """The stdout lines between the `continue:` header and the `board:` line."""
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    return [line for line in lines if not line.startswith(("continue:", "board:"))]


class TheConciergeRoute(unittest.TestCase):
    """The case Vela observed (V91): a project nobody's home, a Markdown drop, the concierge."""

    def test_the_concierge_files_a_drop_in_a_project_that_is_not_its_home(self):
        f = Fixture(self)
        result = f.cont()
        uid = f.filed_uid(TRANSCRIPT, project=SIBLING)
        self.assertIsNotNone(uid, "continue did not file the drop:\n" + out(result))
        self.assertEqual(result.returncode, 0, out(result))
        self.assertTrue(result.stdout.startswith(f"continue: {SALE} ({SIBLING}) at {SALE_HOME}\n"), result.stdout)
        # The filing receipt as it comes, every line of it, in order.
        self.assertIn(f"{SALE_HOME}: filed 1, already governed 0, refreshed 0\n", result.stdout)
        self.assertIn(f"  Filed locally (uncommitted): {TRANSCRIPT}\n", result.stdout)
        self.assertIn(f"  Source uid: {uid} filed  {TRANSCRIPT}\n", result.stdout)
        board = f"{SALE_HOME}/{SALE}-board.md"
        self.assertEqual(result.stdout.strip().splitlines()[-1], f"board: {board}", result.stdout)
        self.assertIn("meeting transcript", (f.root / board).read_text(), "the board does not show the filed drop")
        assert_unique(f.root)

    def test_control_the_concierges_own_activation_files_nothing_there(self):
        """The route the playbook named: the concierge's activation files no project, so the drop stays unfiled."""
        f = Fixture(self)
        sys.path.insert(0, str(TOOLS))
        from lib import project_inbox
        self.assertIsNone(project_inbox._project_home(f.root, CONCIERGE), "the fixture gave the concierge a home")
        f.fx.activate("P1", agent=CONCIERGE)
        self.assertIsNone(f.filed_uid(TRANSCRIPT), "the concierge's activation filed the drop")


class OnlyTheSelectedProject(unittest.TestCase):
    def test_a_sibling_projects_drop_is_untouched(self):
        f = Fixture(self)
        before = snapshot(f.root / WORKSHOP_HOME)
        result = f.cont()
        self.assertIsNotNone(f.filed_uid(TRANSCRIPT, project=SIBLING), out(result))
        self.assertEqual(changes(before, snapshot(f.root / WORKSHOP_HOME)), [],
                         "continuing one project changed its sibling")
        self.assertIsNone(f.filed_uid(GUEST), "the sibling's drop was filed")
        self.assertNotIn(WORKSHOP_HOME, result.stdout, "the receipt names the sibling")

    def test_control_the_siblings_drop_is_filed_when_it_is_the_one_selected(self):
        f = Fixture(self)
        result = f.cont("spring workshop")
        self.assertIsNotNone(f.filed_uid(GUEST, project=PROJECT), out(result))
        self.assertIsNone(f.filed_uid(TRANSCRIPT), "the unselected project's drop was filed")


class ContinuingAgain(unittest.TestCase):
    def test_a_second_continue_files_nothing_twice(self):
        f = Fixture(self)
        f.cont()
        uid = f.filed_uid(TRANSCRIPT, project=SIBLING)
        self.assertIsNotNone(uid, "the first continue did not file the drop")
        records = sorted(p.name for p in f.studio.files.glob("*.md"))
        again = f.cont()
        self.assertEqual(again.returncode, 0, out(again))
        self.assertEqual(f.filed_uid(TRANSCRIPT, project=SIBLING), uid, "the drop changed identity")
        self.assertEqual(sorted(p.name for p in f.studio.files.glob("*.md")), records, "a second record was made")
        self.assertNotIn("Source uid:", again.stdout, "the second continue reported a filing")
        self.assertEqual(body(again), [f"no new drops: nothing is waiting to be filed in {SALE_HOME} "
                                       "(1 filed before)"], again.stdout)
        assert_unique(f.root)

    def test_control_a_second_continue_files_a_new_drop_once(self):
        f = Fixture(self)
        f.cont()
        first = f.filed_uid(TRANSCRIPT, project=SIBLING)
        later = SALE_HOME + "/01-inbox/volunteer list.md"
        f.plant(later, b"Invented volunteers: Ana, Bo.\n")
        again = f.cont()
        uid = f.filed_uid(later, project=SIBLING)
        self.assertIsNotNone(uid, out(again))
        self.assertIn(f"{SALE_HOME}: filed 1, already governed 1, refreshed 0\n", again.stdout)
        self.assertEqual(re.findall(r"Source uid: (\w+)", again.stdout), [uid], again.stdout)
        self.assertEqual(f.filed_uid(TRANSCRIPT, project=SIBLING), first)
        assert_unique(f.root)


class APendingDrop(unittest.TestCase):
    """A drop that cannot be read (still open elsewhere, or locked) cannot be filed."""

    def locked(self, f):
        path = f.root / TRANSCRIPT
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        return path

    def test_a_drop_that_cannot_be_filed_says_why_and_how_to_retry(self):
        f = Fixture(self)
        self.locked(f)
        result = f.cont()
        self.assertIsNone(f.filed_uid(TRANSCRIPT), "an unreadable drop was filed")
        pending = [line for line in result.stdout.splitlines() if line.startswith("still pending: ")]
        self.assertEqual(len(pending), 1, "no visible reason the drop is still pending:\n" + out(result))
        self.assertIn("meeting transcript.md", pending[0])
        self.assertIn("permission denied", pending[0].lower(), pending[0])
        self.assertEqual(RETRY.findall(result.stdout),
                         [f"python3 vault/tools/tropo-project.py --as {CONCIERGE} continue {SIBLING}"], result.stdout)
        self.assertNotIn("Filed locally", result.stdout)
        self.assertNotIn("Source uid:", result.stdout)
        self.assertNotIn("no new drops", result.stdout)
        self.assertEqual(result.returncode, 1, out(result))

    def test_control_the_printed_retry_files_it_once_the_cause_is_removed(self):
        f = Fixture(self)
        path = self.locked(f)
        first = f.cont()
        retry = RETRY.findall(first.stdout)
        self.assertEqual(len(retry), 1, "no retry command:\n" + out(first))
        os.chmod(path, 0o644)
        words = shlex.split(retry[0])
        self.assertEqual(words[:2], ["python3", "vault/tools/tropo-project.py"], retry)
        self.assertEqual(words[2], "--as", retry)
        result = cli(f.root, *words[4:], actor=words[3])
        uid = f.filed_uid(TRANSCRIPT, project=SIBLING)
        self.assertIsNotNone(uid, "the retry did not file the drop:\n" + out(result))
        self.assertEqual(result.returncode, 0, out(result))
        self.assertIn(f"  Source uid: {uid} filed  {TRANSCRIPT}\n", result.stdout)
        assert_unique(f.root)


class ASharedCheckout(unittest.TestCase):
    """bring's rule (AC11): an agent syncs first; a person has no supported sync, so their call files nothing."""

    def shared(self, f, reachable):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return shared_checkout(f, Path(tmp.name), reachable=reachable)

    def test_a_persons_call_in_a_shared_checkout_files_nothing_and_says_why(self):
        f = Fixture(self)
        f.person()
        self.shared(f, reachable=True)
        before_head = head(f.root)
        before = snapshot(f.root, skip=(LOCKS,))
        result = f.cont(actor="pat")
        self.assertIsNone(f.filed_uid(TRANSCRIPT), "a person's call filed in an unsynced shared checkout")
        self.assertEqual(changes(before, snapshot(f.root, skip=(LOCKS,))), [], "the call changed the Studio")
        self.assertEqual(head(f.root), before_head, "a sync ran in someone's name")
        self.assertFalse((f.root / ".git/FETCH_HEAD").exists(), "a sync ran in someone's name")
        refused = [line for line in result.stdout.splitlines() if line.startswith("nothing filed: ")]
        self.assertEqual(len(refused), 1, "the refusal is not said:\n" + out(result))
        self.assertIn("sync", refused[0])
        self.assertIn("project agent's session", refused[0])
        self.assertEqual(result.returncode, 1, out(result))

    def test_an_agents_call_whose_sync_fails_files_nothing_and_says_why(self):
        f = Fixture(self)
        self.shared(f, reachable=False)
        result = f.cont(actor="researcher")
        self.assertIsNone(f.filed_uid(TRANSCRIPT), "filed in a checkout not confirmed current")
        refused = [line for line in result.stdout.splitlines() if line.startswith("nothing filed: ")]
        self.assertEqual(len(refused), 1, "the refusal is not said:\n" + out(result))
        self.assertIn("not confirmed current", refused[0])
        self.assertEqual(result.returncode, 1, out(result))

    def test_control_an_agents_call_syncs_first_then_files(self):
        f = Fixture(self)
        origin = self.shared(f, reachable=True)
        result = f.cont(actor="researcher")
        self.assertEqual(head(f.root), head(origin), "the checkout was not brought current:\n" + out(result))
        self.assertIsNotNone(f.filed_uid(TRANSCRIPT, project=SIBLING), out(result))
        self.assertEqual(result.returncode, 0, out(result))


class TheAccessRule(unittest.TestCase):
    """bring's rule: the actor must see the project (the B4a fixture resolver, the STRICT prelude, under which an
    actor outside the fixture's team sees only records the reserved `os` segment carries)."""

    def test_an_actor_who_may_not_see_the_project_is_refused_and_nothing_changes(self):
        f = Fixture(self)
        before = snapshot(f.root, skip=(LOCKS,))
        result = f.cont(actor="researcher", prelude=STRICT)
        self.assertEqual(changes(before, snapshot(f.root, skip=(LOCKS,))), [], "a refused call changed the Studio")
        refused = [line for line in result.stdout.splitlines() if line.startswith("nothing filed: ")]
        self.assertEqual(len(refused), 1, "the refusal is not said:\n" + out(result))
        self.assertIn("no project you can see is named", refused[0])  # was "unavailable to this actor" (round 3)
        self.assertNotIn("board:", result.stdout)
        self.assertEqual(result.returncode, 1, out(result))

    def test_control_the_same_actor_files_once_the_project_is_public(self):
        f = Fixture(self)
        public_project(f, SIBLING)
        result = f.cont(actor="researcher", prelude=STRICT)
        self.assertIsNotNone(f.filed_uid(TRANSCRIPT, project=SIBLING), out(result))
        self.assertEqual(result.returncode, 0, out(result))

    # Round 3 (the coordinator's read of b6adeef459): a caller who may not see a project learns nothing of it.

    def unseen(self, f, typed):
        result = cli(f.root, "continue", typed, actor="researcher", prelude=STRICT)
        return result, result.stdout.replace(repr(typed), "<typed>").replace(shlex.quote(typed), "<typed>")

    def test_a_project_the_caller_may_not_see_reads_like_a_name_that_matches_nothing(self):
        f = Fixture(self)
        # A reason the project's own checks would give (an unreadable move journal) must not reach this caller.
        f.plant(SALE_HOME + "/.tropo-studio/move-journal.jsonl", b"not a journal\n")
        hidden, hidden_text = self.unseen(f, "projects/summer festival")
        missing, missing_text = self.unseen(f, "projects/no such project")
        self.assertEqual(hidden_text, missing_text, "a hidden project reads unlike a name that matches nothing")
        self.assertEqual(hidden.returncode, missing.returncode)
        for leak in (SIBLING, "continue:", "journal", "board:"):
            self.assertNotIn(leak, out(hidden), f"the unseen caller learned {leak!r}")
        self.assertEqual(RETRY.findall(hidden.stdout),
                         ["python3 vault/tools/tropo-project.py --as researcher continue 'projects/summer festival'"],
                         hidden.stdout)

    def test_control_a_permitted_caller_gets_the_header_and_the_uid(self):
        f = Fixture(self)
        public_project(f, SIBLING)
        result = cli(f.root, "continue", "projects/summer festival", actor="researcher", prelude=STRICT)
        self.assertTrue(result.stdout.startswith(f"continue: {SALE} ({SIBLING}) at {SALE_HOME}\n"), out(result))


class TheBoardIsARead(unittest.TestCase):
    def test_board_alone_files_nothing(self):
        f = Fixture(self)
        records = sorted(p.name for p in f.studio.files.glob("*.md"))
        result = f.run("board", SALE)
        self.assertEqual(result.returncode, 0, out(result))
        self.assertIsNone(f.filed_uid(TRANSCRIPT), "board filed the drop")
        self.assertFalse((f.root / SALE_HOME / "01-inbox/.tropo-studio").exists(), "board governed the inbox")
        self.assertEqual(sorted(p.name for p in f.studio.files.glob("*.md")), records, "board made a record")

    def test_control_continue_then_board_shows_the_drop(self):
        f = Fixture(self)
        f.cont()
        result = f.run("board", SALE)
        self.assertEqual(result.returncode, 0, out(result))
        self.assertIn("meeting transcript", (f.root / SALE_HOME / f"{SALE}-board.md").read_text())


class NoDrops(unittest.TestCase):
    def test_no_drops_at_all_says_so_in_one_line(self):
        f = Fixture(self)
        (f.root / TRANSCRIPT).unlink()
        result = f.cont()
        self.assertEqual(result.returncode, 0, out(result))
        self.assertEqual(body(result), [f"no new drops: nothing is waiting to be filed in {SALE_HOME}"],
                         result.stdout)
        self.assertEqual(result.stdout.strip().splitlines()[-1], f"board: {SALE_HOME}/{SALE}-board.md")

    def test_control_a_filed_drop_edited_since_is_reported_not_called_none(self):
        """Added after the mutation harness missed a slip: nothing new filed is not the same as nothing to say."""
        f = Fixture(self)
        f.cont()
        uid = f.filed_uid(TRANSCRIPT, project=SIBLING)
        (f.root / TRANSCRIPT).write_bytes(TRANSCRIPT_BYTES + b"Added later: the raffle moves to noon.\n")
        result = f.cont()
        self.assertEqual(result.returncode, 0, out(result))
        self.assertNotIn("no new drops", result.stdout, result.stdout)
        self.assertIn(f"{SALE_HOME}: filed 0, already governed 1, refreshed 1\n", result.stdout, out(result))
        self.assertIn(f"  Refreshed locally (uncommitted): {TRANSCRIPT}\n", result.stdout)
        self.assertEqual(f.filed_uid(TRANSCRIPT, project=SIBLING), uid)

    def test_control_with_a_drop_it_does_not_say_none(self):
        f = Fixture(self)
        result = f.cont()
        self.assertNotIn("no new drops", result.stdout, result.stdout)
        self.assertIn(f"{SALE_HOME}: filed 1", result.stdout, out(result))


class TheInstructions(unittest.TestCase):
    """What an inexpensive model told only "Let's continue the summer festival." reads, and that it runs."""

    ACTIVATE = TOOLS.parents[1] / ".tropo/concierge/activate.md"
    PLAYBOOK = TOOLS.parents[0] / "playbooks/57a87001.md"

    def return_paragraph(self):
        found = [p for p in self.ACTIVATE.read_text().split("\n\n") if p.startswith("On a project return")]
        self.assertEqual(len(found), 1, "activate.md has no single 'On a project return' paragraph")
        return found[0]

    def test_the_concierge_is_told_to_run_continue_and_relay_every_line(self):
        text = self.return_paragraph()
        commands = re.findall(r"`(python3 vault/tools/tropo-project\.py [^`]*continue[^`]*)`", text)
        self.assertEqual(len(commands), 1, "the paragraph shows no single continue command: " + text)
        self.assertIn("every line", text, "the paragraph does not ask for every receipt line")
        self.assertIn("still pending", text, "the paragraph does not say what to do with a pending drop")

    def test_the_concierges_command_as_written_files_the_drop(self):
        command = re.findall(r"`(python3 vault/tools/tropo-project\.py [^`]*continue[^`]*)`", self.return_paragraph())
        self.assertEqual(len(command), 1)
        words = shlex.split(command[0])[2:]
        self.assertEqual(words[0], "--as")
        filled = [SALE if re.fullmatch(r"<[^>]+>", w) else w for w in words]
        f = Fixture(self)
        result = cli(f.root, *filled[2:], actor=filled[1])
        self.assertIsNotNone(f.filed_uid(TRANSCRIPT, project=SIBLING), out(result))

    def test_bring_of_a_file_outside_the_studio_names_the_continue_that_files_it(self):
        """Added after the red commit: bring's refusal of an outside file named only the agent's activation, which
        files nothing in a project that is no agent's home. Its locked words (f0153d07e8cd AC7, pinned by the bring
        suite) stay; the continue command is added to them."""
        f = Fixture(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        outside = Path(tmp.name) / "notes from home.md"
        outside.write_bytes(b"Invented notes written at home.\n")
        refusal = f.run("bring", SALE, "--named", str(outside), "--json")
        named = re.findall(r"python3 vault/tools/tropo-project\.py --as (\S+) continue (\w+)", refusal.stdout)
        self.assertEqual(set(named), {(CONCIERGE, SIBLING)}, refusal.stdout)  # its reason and its relay line
        dropped = SALE_HOME + "/01-inbox/notes from home.md"
        f.plant(dropped, outside.read_bytes())
        result = cli(f.root, "continue", named[0][1], actor=named[0][0])
        self.assertIsNotNone(f.filed_uid(dropped, project=SIBLING), out(result))

    def test_the_paragraph_says_the_whole_project_folder_is_filed_and_names_not_filed(self):
        """Review F3 and F2: loose files anywhere in the project's folder are filed, not only its inbox, and a file
        continue leaves alone on purpose is named on a `not filed:` line the concierge must treat as unfiled."""
        text = self.return_paragraph()
        self.assertIn("anywhere in that project's folder", text)
        self.assertIn("`not filed:`", text)

    def test_the_paragraph_says_a_skip_on_purpose_is_not_changed_by_a_retry(self):
        """Round 4: `still pending:` and `nothing filed:` get the printed retry; `not filed:` is left out on purpose,
        so the person fixes what it says and the same continue command is run again."""
        text = self.return_paragraph()
        sentence = [s for s in re.split(r"(?<=\.)\s+", text) if "`not filed:`" in s]
        self.assertEqual(len(sentence), 1, text)
        self.assertNotIn("`still pending:`", sentence[0])
        self.assertIn("no retry changes", sentence[0])
        self.assertIn("same continue command", sentence[0])

    def test_the_playbook_no_longer_promises_the_next_activation(self):
        text = self.PLAYBOOK.read_text()
        self.assertNotIn("the next activation files it", text)
        sentence = [s for s in re.split(r"(?<=\.)\s+", text) if "drops it into the project's `01-inbox/`" in s]
        self.assertEqual(len(sentence), 1, "the playbook no longer says where a file from outside goes")
        self.assertIn("continue", sentence[0])


# ================================================================================================================ #
# The independent review of 603bbb2eba (rv-d-scratch/review.md): each finding red first, with its paired control.   #
# ================================================================================================================ #

INBOX = SALE_HOME + "/01-inbox/"


class SomeFiledSomePending(unittest.TestCase):
    """Review F1: three drops, one unreadable. The two that were filed are named with their `Source uid:` lines (the
    check of a filed source hangs on them; a later pass calls them already governed and never names them), then the
    pending one with its reason and the retry."""

    def three(self, f, lock=True):
        f.plant(INBOX + "a notes.md", b"Invented notes A.\n")
        f.plant(INBOX + "c plan.md", b"Invented plan C.\n")
        locked = f.plant(INBOX + "b locked.md", b"Invented draft B.\n")
        (f.root / TRANSCRIPT).unlink()
        if lock:
            os.chmod(locked, 0)
            self.addCleanup(os.chmod, locked, 0o644)

    def test_the_drops_filed_beside_a_pending_one_are_named_with_their_uids(self):
        f = Fixture(self)
        self.three(f)
        result = f.cont()
        a, c = f.filed_uid(INBOX + "a notes.md", SIBLING), f.filed_uid(INBOX + "c plan.md", SIBLING)
        self.assertTrue(a and c, "the readable drops were not filed:\n" + out(result))
        self.assertIsNone(f.filed_uid(INBOX + "b locked.md"))
        self.assertIn(f"  Source uid: {a} filed  {INBOX}a notes.md\n", result.stdout, out(result))
        self.assertIn(f"  Source uid: {c} filed  {INBOX}c plan.md\n", result.stdout, out(result))
        self.assertIn(f"  Filed locally (uncommitted): {INBOX}a notes.md, {INBOX}c plan.md\n", result.stdout)
        lines = result.stdout.splitlines()
        pending = [n for n, line in enumerate(lines) if line.startswith("still pending: ")]
        self.assertEqual(len(pending), 1, result.stdout)
        self.assertIn("b locked.md", lines[pending[0]])
        self.assertLess(max(n for n, line in enumerate(lines) if "Source uid:" in line), pending[0],
                        "the filed drops must come before the pending reason")
        self.assertEqual(RETRY.findall(result.stdout),
                         [f"python3 vault/tools/tropo-project.py --as {CONCIERGE} continue {SIBLING}"])
        self.assertEqual(result.returncode, 1, out(result))

    def test_each_drop_that_cannot_be_filed_gets_one_plain_line_with_what_to_fix(self):
        f = Fixture(self)
        self.three(f)
        second = f.plant(INBOX + "d locked too.md", b"Invented draft D.\n")
        os.chmod(second, 0)
        self.addCleanup(os.chmod, second, 0o644)
        result = f.cont()
        self.assertEqual(
            [line for line in result.stdout.splitlines() if line.startswith("still pending: ")],
            [f"still pending: {INBOX}{name}: permission denied. Check this account can read the file and write its "
             "folder, then continue again" for name in ("b locked.md", "d locked too.md")], result.stdout)
        for raw in ("[(", "Errno", "failed inbox files"):
            self.assertNotIn(raw, result.stdout)

    def test_control_activations_own_output_for_the_same_failure_is_unchanged(self):
        """Activation still says only its warning, as it did before (it prints no partial receipt)."""
        f = Fixture(self)
        for name, data in (("a notes.md", b"A\n"), ("c plan.md", b"C\n"), ("b locked.md", b"B\n")):
            f.plant(WORKSHOP_HOME + "/01-inbox/" + name, data)
        locked = f.root / WORKSHOP_HOME / "01-inbox/b locked.md"
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o644)
        said_ = f.fx.activate("R1")
        self.assertIn("[WARN] project inbox: failed inbox files: [('projects/spring workshop/01-inbox/b locked.md'",
                      said_)
        self.assertNotIn("Filed locally", said_)
        self.assertNotIn("Source uid:", said_)


class SkippedOnPurpose(unittest.TestCase):
    """Review F2: a file intake never files (a link, a `~` draft) is named with why, not passed over as nothing."""

    def test_a_link_and_a_tilde_draft_are_named_not_filed_with_why(self):
        f = Fixture(self)
        f.cont()
        os.symlink(f.root / TRANSCRIPT, f.root / INBOX / "transcript link.md")
        f.plant(INBOX + "~draft.md", b"An invented draft.\n")
        result = f.cont()
        self.assertNotIn("nothing is waiting", result.stdout, result.stdout)
        skipped = [line for line in result.stdout.splitlines() if line.startswith("not filed: ")]
        self.assertEqual(len(skipped), 2, result.stdout)
        link = next(line for line in skipped if "transcript link.md" in line)
        draft = next(line for line in skipped if "~draft.md" in line)
        self.assertIn("link", link.split("transcript link.md", 1)[1])
        self.assertIn("rename", draft)
        self.assertIsNone(f.filed_uid(INBOX + "~draft.md"))

    def test_control_hidden_files_and_the_board_are_not_named(self):
        f = Fixture(self)
        f.cont()
        f.plant(INBOX + ".DS_Store", b"invented finder bytes")
        result = f.cont()
        self.assertNotIn("not filed:", result.stdout, result.stdout)
        self.assertEqual(body(result), [f"no new drops: nothing is waiting to be filed in {SALE_HOME} "
                                        "(1 filed before)"], result.stdout)

    # Round 4 (Argus A225's gate of de3cf438aa): a folder an explicit ignore rule excludes is named once, with why.

    def test_an_ignored_inbox_folder_is_named_once_and_its_file_files_when_the_rule_goes(self):
        f = Fixture(self)
        f.cont()
        (f.root / ".tropoignore").write_text("committee-drafts/\n")
        agenda = INBOX + "committee-drafts/agenda.md"
        f.plant(agenda, b"Invented committee agenda.\n")
        f.plant(INBOX + "minutes.md", b"Invented minutes.\n")  # an ordinary drop beside it
        result = f.cont()
        self.assertEqual(result.returncode, 0, out(result))
        self.assertIsNotNone(f.filed_uid(INBOX + "minutes.md", project=SIBLING), out(result))
        self.assertIsNone(f.filed_uid(agenda), "the ignored folder's file was filed")
        self.assertNotIn("nothing is waiting", result.stdout, result.stdout)
        skipped = [line for line in result.stdout.splitlines() if line.startswith("not filed: ")]
        self.assertEqual(skipped, [line for line in skipped if "committee-drafts/" in line], result.stdout)
        self.assertEqual(len(skipped), 1, result.stdout)
        self.assertIn(".tropoignore", skipped[0])
        self.assertNotIn("agenda.md", result.stdout, "the ignored folder's contents were listed")
        (f.root / ".tropoignore").unlink()
        after = f.cont()
        uid = f.filed_uid(agenda, project=SIBLING)
        self.assertIsNotNone(uid, out(after))
        self.assertEqual(re.findall(r"Source uid: (\w+)", after.stdout), [uid], after.stdout)
        self.assertNotIn("not filed:", after.stdout)
        self.assertNotIn("Source uid:", f.cont().stdout, "the agenda was filed twice")

    def test_control_hidden_and_kernel_folders_stay_quiet(self):
        """A hidden folder is left alone without a word. A kernel-named folder (`archive`) is not excluded inside a
        project at all (project intake applies only the explicit rules), so it is filed, not named."""
        f = Fixture(self)
        f.cont()
        (f.root / ".tropoignore").write_text("committee-drafts/\n")
        f.plant(INBOX + ".cache/notes.md", b"Invented cache.\n")
        f.plant(INBOX + "archive/old.md", b"Invented archive.\n")
        result = f.cont()
        self.assertNotIn("not filed:", result.stdout, result.stdout)
        self.assertIsNone(f.filed_uid(INBOX + ".cache/notes.md"))
        self.assertIsNotNone(f.filed_uid(INBOX + "archive/old.md", project=SIBLING), out(result))
        again = f.cont()
        self.assertEqual(body(again), [f"no new drops: nothing is waiting to be filed in {SALE_HOME} "
                                       "(2 filed before)"], again.stdout)


class AHeldDrop(unittest.TestCase):
    """Review F6: a drop an interrupted bring still holds is said as still pending, with the retry."""

    def held(self, f):
        f.plant("fair-notes/agenda.md", b"Invented agenda.\n")
        command = ["bring", SALE, "--named", "fair-notes/agenda.md"]
        cli(f.root, *command, actor=CONCIERGE, env={"TROPO_BRING_FAULT": "after-link"})
        self.assertTrue((f.root / INBOX / "agenda.md").is_file(), "the fixture left no held destination")
        return command

    def test_a_held_drop_is_still_pending_with_its_reason_and_the_retry(self):
        f = Fixture(self)
        self.held(f)
        result = f.cont()
        pending = [line for line in result.stdout.splitlines() if line.startswith("still pending: ")]
        self.assertEqual(len(pending), 1, result.stdout)
        self.assertIn(INBOX + "agenda.md", pending[0])
        self.assertIn("interrupted bring", pending[0])
        self.assertEqual(len(RETRY.findall(result.stdout)), 1, result.stdout)
        self.assertEqual(result.returncode, 1, out(result))

    def test_control_once_the_bring_is_finished_nothing_is_pending(self):
        f = Fixture(self)
        command = self.held(f)
        cli(f.root, *command, actor=CONCIERGE)
        result = f.cont()
        self.assertNotIn("still pending", result.stdout, result.stdout)
        self.assertEqual(result.returncode, 0, out(result))


class RetriesThatCanWork(unittest.TestCase):
    def shared(self, f, reachable):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return shared_checkout(f, Path(tmp.name), reachable=reachable)

    def test_a_persons_refusal_in_a_shared_checkout_prints_a_retry_as_an_agent_that_files(self):
        """Review F5: the person cannot sync, so the retry names the concierge, an agent whose sync can."""
        f = Fixture(self)
        f.person()
        origin = self.shared(f, reachable=True)
        refused = f.cont(actor="pat")
        retry = RETRY.findall(refused.stdout)
        self.assertEqual(retry, [f"python3 vault/tools/tropo-project.py --as {CONCIERGE} continue {SIBLING}"],
                         refused.stdout)
        words = shlex.split(retry[0])
        result = cli(f.root, *words[4:], actor=words[3])
        self.assertEqual(head(f.root), head(origin), out(result))
        self.assertIsNotNone(f.filed_uid(TRANSCRIPT, project=SIBLING), out(result))

    def test_control_an_agents_failed_sync_retries_as_the_same_agent(self):
        f = Fixture(self)
        self.shared(f, reachable=False)
        result = f.cont(actor="researcher")
        self.assertEqual(RETRY.findall(result.stdout),
                         [f"python3 vault/tools/tropo-project.py --as researcher continue {SIBLING}"], result.stdout)

    def test_an_actor_that_does_not_resolve_says_nothing_filed_and_what_to_do(self):
        """Review (not checked there): a Studio upgraded from before the concierge had a record."""
        f = Fixture(self)
        before = snapshot(f.root, skip=(LOCKS,))
        result = f.cont(actor="nobody-here")
        self.assertEqual(changes(before, snapshot(f.root, skip=(LOCKS,))), [])
        # Round 3: an actor that does not resolve has not been shown to see the project, so no header, no uid.
        self.assertNotIn("continue:", result.stdout, out(result))
        self.assertNotIn(SIBLING, out(result))
        refused = [line for line in result.stdout.splitlines() if line.startswith("nothing filed: ")]
        self.assertEqual(len(refused), 1, out(result))
        self.assertEqual(RETRY.findall(result.stdout),
                         [f"python3 vault/tools/tropo-project.py --as nobody-here continue '{SALE}'"])
        self.assertIn("nobody-here", refused[0])
        self.assertIn("tropo-genesis-companions.py --studio . --po", refused[0])
        self.assertEqual(result.returncode, 1)

    def test_control_the_concierge_resolves(self):
        f = Fixture(self)
        result = f.cont()
        self.assertNotIn("nothing filed", result.stdout, out(result))


if __name__ == "__main__":
    unittest.main()
