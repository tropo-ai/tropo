"""f01540e5f66e (Metis G159; Argus A222's ruling of 3 December 2026, as amended): an adopted project marks.

Adopting a legacy folder leaves `mirror_of: <own uid>` on the project's record. A file's project is therefore
a `type: project` record under projects/ that carries no `mirror_of` OR is the home itself, projects/<slug>.
Inbox and inner-folder mirrors sit deeper and are never a file's project. Everything here goes through the
real commands, and the deck is filed by an ordinary activation, in a fixture Studio.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests import test_project_inbox_on_activation as inbox
from tests.test_project_new_adopt_f0157a7fe3de import _tool, cli

TOOLS = Path(__file__).resolve().parents[1]
DECK = inbox.DECK
ROOT_UID, IDENT_UID = "aaaa00000043", "aaaa00000044"
SIDE_UID = "aaaa00000061"
LABEL = "Presented 10 April"
REFUSAL = "not a governed project file with an original"


class Studio(inbox.ProjectInboxActivation):
    """The activation fixture, plus the mint templates the project commands need."""

    def setUp(self):
        super().setUp()
        shutil.copytree(TOOLS.parent / "capsules", self.root / "vault/capsules", dirs_exist_ok=True)
        subprocess.run(["git", "add", "vault/capsules"], cwd=self.root, check=True)
        self.studio.commit_sources("mint templates")
        with contextlib.redirect_stdout(io.StringIO()):
            self.studio.prime()

    # ---- gestures -----------------------------------------------------------------------------
    def appoint(self, uid):
        """The agent leaves the fixture's first project and belongs to `uid` alone (one home per agent)."""
        root = self.studio.files / (ROOT_UID + ".md")
        root.write_text('---\nuid: "%s"\ntype: project\ntitle: Agent root\nmember_of: ["%s"]\n---\n' % (ROOT_UID, uid))
        (self.root / "vault/agents" / (IDENT_UID + ".md")).write_text(
            '---\nuid: "%s"\ntype: agent\nagent: researcher\nagent_root_uid: "%s"\nmember_of: ["%s", "%s"]\n---\n'
            % (IDENT_UID, ROOT_UID, ROOT_UID, uid))
        self.freshen(ROOT_UID)

    def freshen(self, uid):
        self.tool("tropo-rebuild-index.py", "--only", uid, "--vault-path", ".")

    def tool(self, name, *args, expected=0):
        env = dict(os.environ, TROPO_TELEMETRY_ROOT=str(self.root / ".tropo-studio/telemetry"))
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / name), *args], cwd=self.root, env=env,
                              capture_output=True, text=True, timeout=180)
        if expected is not None:
            self.assertEqual(proc.returncode, expected, "%s %s\n%s%s" % (name, args, proc.stdout, proc.stderr))
        return proc

    def verb(self, verb, *args, expected=0):
        proc = self.tool("tropo-project.py", "--studio", str(self.root), "--as", "researcher", verb, *args,
                         expected=None)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def ingest(self, folder):
        """The walker, as a person's loose folder meets it: it mints the folder's record and its mirror mark."""
        walker = _tool("tropo-import-walker")
        walker._mint_mod_iw.set_studio_root(self.root)
        walker.ingest_files(SimpleNamespace(root=str(folder.relative_to(self.root)), executive="researcher"), self.root)
        uids = [inbox.front(path)["uid"] for path in folder.rglob(".tropo-studio/*.md")]
        _tool("tropo-rebuild-index").freshen_many(sorted(set(uids)), self.root)

    def adopt_loose_folder(self, slug="spring-fair", before_ingest=None):
        """The installed route: a loose folder, ingested, then adopted. Returns (home, project uid, held uid)."""
        home = self.root / "04-external-work" / slug
        home.mkdir(parents=True)
        shutil.copyfile(DECK, home / "source.pptx")
        if before_ingest:
            before_ingest(home)
        self.ingest(home)
        for sub in sorted(p for p in home.iterdir() if p.is_dir() and not p.name.startswith(".")):
            self.ingest(sub)
        uid = inbox.front(home / ".tropo-studio/.tropo-folder.md")["uid"]
        self.assertEqual(self.record(uid).get("mirror_of"), uid, "the scenario: the walker's folder mark")
        cli(self, "adopt", uid)
        project = self.root / "projects" / slug
        self.assertEqual(self.record(uid).get("mirror_of"), uid, "the scenario: adopt keeps the mirror mark")
        return project, uid, inbox.front(project / ".tropo-studio/source.pptx.tropo.md")["uid"]

    def drop_and_activate(self, project, generation, name="Guest talk.pptx"):
        drop = project / "01-inbox" / name
        shutil.copyfile(DECK, drop)
        self.activate(generation)
        companion = drop.parent / ".tropo-studio" / (drop.name + ".tropo.md")
        self.assertTrue(companion.is_file(), "the activation did not file %s" % drop)
        return drop, inbox.front(companion)["uid"]

    def record(self, uid):
        return inbox.front(self.studio.files / (uid + ".md"))

    def check_mark(self, working, uid):
        """Mark, and hold the milestone to its digest and label."""
        digest = hashlib.sha256(working.read_bytes()).hexdigest()
        receipt = self.verb("milestone", uid, "--name", LABEL)
        found = json.loads(re.search(r"^\{.*\}$", receipt, re.M).group(0))
        copy, new_uid = self.root / found["milestone"], found["uid"]
        self.assertEqual(hashlib.sha256(copy.read_bytes()).hexdigest(), digest)
        self.assertEqual(self.verb("verify", new_uid), "intact %s\n" % digest)
        self.assertEqual(self.record(new_uid).get("milestone_label"), LABEL)
        return copy, new_uid, digest

    def refused(self, uid):
        self.assertIn(REFUSAL, self.verb("milestone", uid, "--name", LABEL, expected=1))

    def change_membership(self, working, uid, old, new=None):
        """Drop or replace one membership in BOTH homes of a file's memberships, its record and its companion. The
        mark refuses a disagreement between them before it looks for a project, which would make a refusal hollow."""
        companion = working.parent / ".tropo-studio" / (working.name + ".tropo.md")
        for path in (self.studio.files / (uid + ".md"), companion):
            text, line = path.read_text(), '  - "%s"\n' % old
            self.assertEqual(text.count(line), 1, "%s does not list %s once" % (path.name, old))
            path.write_text(text.replace(line, '  - "%s"\n' % new if new else ""))
        self.freshen(uid)
        self.assertEqual(self.record(uid).get("member_of"), inbox.front(companion).get("member_of"))


for _name in [n for n in dir(inbox.ProjectInboxActivation) if n.startswith("test_")]:
    setattr(Studio, _name, None)


class TheThreeLegs(Studio):
    """Mark, edit, rename, return, verify: for the adopted home, the same home without the mark, and a new one."""

    def journey(self, project):
        deck, uid = self.drop_and_activate(project, "R1")
        copy, new_uid, digest = self.check_mark(deck, uid)
        deck.write_bytes(deck.read_bytes() + b"\nan edit made after the talk\n")
        self.activate("R2")
        renamed = deck.with_name("Guest talk, revised.pptx")
        deck.rename(renamed)
        self.activate("R3")
        self.activate("R4")  # the return visit
        self.assertEqual(self.record(uid).get("original_path"), renamed.relative_to(self.root).as_posix())
        self.assertEqual(self.verb("verify", new_uid), "intact %s\n" % digest)
        self.assertEqual(self.record(new_uid).get("milestone_label"), LABEL)
        self.assertEqual(hashlib.sha256(copy.read_bytes()).hexdigest(), digest)

    def test_leg_a_adopted_and_unmodified(self):
        project, project_uid, _held = self.adopt_loose_folder()
        self.appoint(project_uid)
        before = (self.studio.files / (project_uid + ".md")).read_bytes()
        self.journey(project)
        self.assertEqual(self.record(project_uid).get("mirror_of"), project_uid)
        self.assertIn(b"mirror_of", before, "a record adopted by the earlier code, marked with no rewrite")

    def test_leg_b_the_mirror_mark_stripped(self):
        project, project_uid, _held = self.adopt_loose_folder()
        record = self.studio.files / (project_uid + ".md")
        text = record.read_text()
        self.assertEqual(len(re.findall(r"(?m)^mirror_of:.*\n", text)), 1)
        record.write_text(re.sub(r"(?m)^mirror_of:.*\n", "", text))
        self.freshen(project_uid)
        self.appoint(project_uid)
        self.journey(project)

    def test_leg_c_a_newly_created_project(self):
        uid_of_project = cli(self, "new", "Spring Gala")["project"]
        self.appoint(uid_of_project)
        self.journey(self.root / "projects/spring-gala")

    def test_a_file_the_folder_already_held_when_it_was_adopted(self):
        project, project_uid, held_uid = self.adopt_loose_folder()
        self.appoint(project_uid)
        self.check_mark(project / "source.pptx", held_uid)


class TheControls(Studio):
    def adopted_with_a_subfolder(self):
        def before(home):
            (home / "presented").mkdir()
            shutil.copyfile(DECK, home / "presented" / "old talk.pptx")
        project, project_uid, _held = self.adopt_loose_folder(before_ingest=before)
        self.appoint(project_uid)
        folder_uid = inbox.front(project / "presented/.tropo-studio/.tropo-folder.md")["uid"]
        self.assertEqual(self.record(folder_uid).get("mirror_of"), folder_uid, "the scenario: a plain folder mirror")
        deck_uid = inbox.front(project / "presented/.tropo-studio/old talk.pptx.tropo.md")["uid"]
        parents = self.record(deck_uid).get("member_of")
        self.assertIn(folder_uid, parents, parents)
        self.assertIn(project_uid, parents, parents)
        return project, project_uid, folder_uid, deck_uid

    def test_a_file_in_a_subfolder_resolves_to_exactly_its_project(self):
        project, _project_uid, _folder_uid, deck_uid = self.adopted_with_a_subfolder()
        self.check_mark(project / "presented/old talk.pptx", deck_uid)

    def test_a_plain_folder_mirror_alone_is_never_the_files_project(self):
        project, project_uid, folder_uid, deck_uid = self.adopted_with_a_subfolder()
        # The file now names only the subfolder mirror, and no project.
        self.change_membership(project / "presented/old talk.pptx", deck_uid, project_uid)
        self.assertEqual(self.record(deck_uid).get("member_of"), [folder_uid])
        self.refused(deck_uid)

    def test_a_file_that_names_only_another_project_is_refused(self):
        project, project_uid, source_uid = self.adopt_loose_folder()
        self.appoint(project_uid)
        self.change_membership(project / "source.pptx", source_uid, project_uid, inbox.PROJECT)
        self.assertNotIn(project_uid, self.record(source_uid).get("member_of"))
        self.refused(source_uid)

    def test_a_deeper_project_without_the_mirror_mark_marks_as_it_did(self):
        side = self.seed_project("spring workshop/side event", SIDE_UID)
        self.freshen(SIDE_UID)
        shutil.copyfile(DECK, side / "side talk.pptx")
        self.ingest(side)
        self.assertIsNone(self.record(SIDE_UID).get("mirror_of"))
        deck_uid = inbox.front(side / ".tropo-studio/side talk.pptx.tropo.md")["uid"]
        self.assertIn(SIDE_UID, self.record(deck_uid).get("member_of"))
        self.check_mark(side / "side talk.pptx", deck_uid)


if __name__ == "__main__":
    unittest.main()
