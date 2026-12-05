#!/usr/bin/env python3
"""Open ordinary activation runs in a scratch Studio with two governed projects."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile

import yaml

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests.test_index_lifecycle import FixtureStudio, rebuild

DECK = TOOLS / "tests/fixtures/project-inbox-activation.pptx"
PROJECT = "aaaa00000041"
SIBLING = "aaaa00000042"


def front(path):
    return yaml.safe_load(path.read_text().split("---", 2)[1])


def snapshot(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def before_board_pointer(data, name):
    """Remove exactly the expected P pointer, never another file or its tail."""
    if name != Path(PROJECT + '.md') or b'<!-- tropo:local-board -->' not in data:
        return data
    pointer = (b'\n\n<!-- tropo:local-board -->\n'
               b'[Project board](../../projects/spring%20workshop/spring%20workshop-board.md)\n'
               b'<!-- /tropo:local-board -->\n')
    assert data.endswith(pointer) and data.count(b'<!-- tropo:local-board -->') == 1
    return data[:-len(pointer)] + b'\n'


def without_board_pointers(files):
    return {name: before_board_pointer(data, name) for name, data in files.items()}


class ProjectInboxActivation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.studio = FixtureStudio(Path(tmp.name))
        self.root = self.studio.root
        self.projects = self.root / "projects"
        self.project = self.seed_project("spring workshop", PROJECT)
        self.sibling = self.seed_project("summer festival", SIBLING)
        agent = self.root / "agents/researcher"
        agent.mkdir(parents=True)
        (agent / "researcher-activation.md").write_text(
            '---\ntype: agent-activation-pointer\nagent: researcher\nagent_root_uid: "aaaa00000043"\n'
            'agent_uid: "aaaa00000044"\n---\n')
        (self.studio.files / "aaaa00000043.md").write_text(
            f'---\nuid: "aaaa00000043"\ntype: project\ntitle: Agent root\nmember_of: ["{PROJECT}"]\n---\n')
        identities = self.root / "vault/agents"
        identities.mkdir()
        (identities / "aaaa00000044.md").write_text(
            f'---\nuid: "aaaa00000044"\ntype: agent\nagent: researcher\n'
            f'agent_root_uid: "aaaa00000043"\nmember_of: ["aaaa00000043", "{PROJECT}"]\n---\n')
        # A real Studio tracks the portable markers under projects/. The
        # index-only fixture ignores every directory named .tropo-studio.
        ignores = self.root / ".gitignore"
        ignores.write_text(ignores.read_text().replace(".tropo-studio/\n", "/.tropo-studio/\n"))
        subprocess.run(["git", "add", "agents", "projects", "vault/agents"], cwd=self.root, check=True)
        self.studio.commit_sources("two existing governed projects")
        with contextlib.redirect_stdout(io.StringIO()):
            self.studio.prime()
        self.drop = self.project / "01-inbox/Guest speaker.pptx"
        self.companion = self.drop.parent / ".tropo-studio" / (self.drop.name + ".tropo.md")
        shutil.copyfile(DECK, self.drop)
        shutil.copyfile(DECK, self.sibling / "01-inbox/Summer speaker.pptx")
        self.sibling_before = snapshot(self.sibling)

    def seed_project(self, name, uid):
        folder = self.projects / name
        marker = folder / ".tropo-studio/.tropo-folder.md"
        marker.parent.mkdir(parents=True)
        (folder / "01-inbox").mkdir()
        source = (
            f'---\nuid: "{uid}"\ntype: project\ntitle: "{name}"\nstate: active\n'
            f'status: active\nowner: researcher\noriginal_path: "projects/{name}"\n'
            f'folder_marker_path: "projects/{name}/.tropo-studio/.tropo-folder.md"\n'
            'created: "2026-07-26"\nschema_version: 2\n---\n')
        marker.write_text(source)
        (self.studio.files / f"{uid}.md").write_text(source)
        return folder

    def activate(self, generation, agent="researcher", action="open", expected_code=0, studio=None):
        studio = studio or self.root
        env = dict(os.environ, TROPO_TELEMETRY_ROOT=str(studio / ".tropo-studio/telemetry"))
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-boot-run.py"),
                               "--studio", str(studio), action, "--agent", agent,
                               "--generation", generation], cwd=studio, env=env,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, expected_code, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def assert_sql_membership(self, links):
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            for member, parents in links:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM entries WHERE uid=?", (member,)).fetchone(), (1,))
                found = db.execute("SELECT dst_uid FROM edges WHERE src_uid=? AND rel='member_of'",
                                   (member,)).fetchall()
                self.assertCountEqual([edge[0] for edge in found], parents)

    def test_ordinary_activation_files_one_deck_and_repeat_preserves_identity(self):
        with zipfile.ZipFile(self.drop) as deck:
            self.assertIn(b"Spring Workshop", deck.read("ppt/slides/slide1.xml"))
        originals = snapshot(self.studio.files)
        first = self.activate("R1")
        self.assertTrue(self.companion.is_file(), first)
        self.assertNotIn("[WARN]", first)
        self.assertIn("filed 1", first)
        file_uid = front(self.companion)["uid"]
        inbox_uid = front(self.drop.parent / ".tropo-studio/.tropo-folder.md")["uid"]
        record = front(self.studio.files / f"{file_uid}.md")
        self.assertEqual(record["type"], "external-artifact")
        self.assertEqual((self.root / record["original_path"]).read_bytes(), DECK.read_bytes())
        self.assertEqual(hashlib.sha256(self.drop.read_bytes()).hexdigest(),
                         "a56ff8e305850aa4361efa15253af97c9fef08937fb55c75d439345a62d20e3f")
        self.assertEqual(record["member_of"], [inbox_uid, PROJECT])
        self.assertEqual(front(self.companion)["member_of"], record["member_of"])
        self.assertIn("Filed locally (uncommitted):", first)
        self.assertEqual(front(self.studio.files / f"{inbox_uid}.md")["member_of"], [PROJECT])
        after = snapshot(self.studio.files)
        self.assertEqual(set(after) - set(originals), {Path(f"{file_uid}.md"), Path(f"{inbox_uid}.md")})
        self.assertTrue(all(before_board_pointer(after[name], name) == data for name, data in originals.items()))
        project_files = snapshot(self.project)
        index = self.studio.current_surface.read_bytes()
        rows = [json.loads(line) for line in index.splitlines()]
        links = [(file_uid, [inbox_uid, PROJECT]), (inbox_uid, [PROJECT])]
        for member, parents in links:
            self.assertEqual([r["member_of"] for r in rows if r["uid"] == member], [parents])
        self.assert_sql_membership(links)
        self.assertIn("filed 0, already governed 1", self.activate("R2"))
        self.assertEqual(snapshot(self.project), project_files)
        self.assertEqual(snapshot(self.sibling), self.sibling_before)
        self.assertEqual(snapshot(self.studio.files), after)
        self.assertEqual(self.studio.current_surface.read_bytes(), index)
        self.assert_sql_membership(links)

    def test_activation_retries_index_failure_after_companion_creation(self):
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            db.execute("ALTER TABLE entries_fts RENAME TO interrupted_fts")
        first = self.activate("R1")
        self.assertTrue(self.companion.exists(), first)
        self.assertIn("[WARN] project inbox", first)
        self.assertNotIn("filed 1", first)
        uid = front(self.companion)["uid"]
        inbox_uid = front(self.drop.parent / ".tropo-studio/.tropo-folder.md")["uid"]
        before = snapshot(self.studio.files)
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            self.assertIsNone(db.execute("SELECT uid FROM entries WHERE uid=?", (uid,)).fetchone())
            db.execute("ALTER TABLE interrupted_fts RENAME TO entries_fts")
        retry = self.activate("R1")
        self.assertIn("[EXISTS]", retry)
        self.assertNotIn("[WARN]", retry)
        self.assertEqual(front(self.companion)["uid"], uid)
        self.assert_sql_membership([(uid, [inbox_uid, PROJECT]), (inbox_uid, [PROJECT])])
        self.assertEqual(without_board_pointers(snapshot(self.studio.files)), without_board_pointers(before))
        self.assertEqual(snapshot(self.sibling), self.sibling_before)

    def test_activation_retries_nonzero_refresh_without_reporting_a_filing(self):
        # The real batch writer catches this abort while preparing its SQLite
        # image and returns 1. The earlier import has already placed the pair.
        db_path = self.root / "vault/00-index.sqlite"
        with sqlite3.connect(db_path) as db:
            db.execute("""
                CREATE TRIGGER refuse_project_edge BEFORE INSERT ON edges
                WHEN NEW.rel = 'member_of'
                BEGIN
                    SELECT RAISE(ABORT, 'fixture refused membership insert');
                END
            """)
        first = self.activate("R1")
        self.assertIn("[rebuild --batch] REFUSAL: fixture refused membership insert", first)
        uid = front(self.companion)["uid"]
        inbox = front(self.companion.parent / ".tropo-folder.md")["uid"]
        pending = ", ".join(sorted([uid, inbox]))
        self.assertIn(f"[WARN] project inbox: index refresh pending for {pending}\n", first)
        self.assertNotIn("filed 1", first)
        self.assertNotIn("Filed locally", first)
        record = self.studio.files / f"{uid}.md"
        self.assertEqual(front(record)["uid"], uid)
        self.assertEqual((self.root / front(record)["original_path"]).read_bytes(), DECK.read_bytes())
        vault_before_retry = snapshot(self.studio.files)
        project_before_retry = snapshot(self.project)
        with sqlite3.connect(db_path) as db:
            self.assertEqual(db.execute("SELECT uid FROM entries WHERE uid IN (?, ?)",
                                        (uid, inbox)).fetchall(), [])
            db.execute("DROP TRIGGER refuse_project_edge")
        retry = self.activate("R1")
        self.assertIn("[EXISTS]", retry)
        self.assertIn("filed 0, already governed 1", retry)
        self.assertNotIn("[WARN]", retry)
        self.assertEqual(without_board_pointers(snapshot(self.studio.files)), without_board_pointers(vault_before_retry))
        project_after_retry = snapshot(self.project)
        board_path = Path(self.project.name + "-board.md")
        self.assertTrue(project_after_retry.pop(board_path).startswith(b"# spring workshop"))
        self.assertEqual(project_after_retry, project_before_retry)
        self.assertEqual(snapshot(self.sibling), self.sibling_before)
        links = [(uid, [inbox, PROJECT]), (inbox, [PROJECT])]
        rows = [json.loads(line) for line in self.studio.current_surface.read_bytes().splitlines()]
        for member, parents in links:
            self.assertEqual([r["member_of"] for r in rows if r["uid"] == member], [parents])
        self.assert_sql_membership(links)

    def test_activation_does_not_follow_input_links(self):
        (self.drop.parent / "outside.pptx").symlink_to(self.sibling / "01-inbox/Summer speaker.pptx")
        (self.drop.parent / "outside").symlink_to(self.sibling / "01-inbox", target_is_directory=True)
        self.assertIn("filed 1", self.activate("R1"))
        self.assertEqual(snapshot(self.sibling), self.sibling_before)
        self.assertFalse((self.companion.parent / "outside.pptx.tropo.md").exists())

    def test_shared_activation_waits_for_successful_sync(self):
        # Only local filesystem remotes. The normal sync tool actually fetches
        # and integrates upstream before the first membership can be written.
        remote_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(remote_tmp.cleanup)
        origin = Path(remote_tmp.name) / "upstream"
        git = ["git", "-C", str(self.root)]
        subprocess.run([*git, "branch", "-M", "main"], check=True)
        subprocess.run([*git, "clone", "-q", str(self.root), str(origin)], check=True)
        upstream = ["git", "-C", str(origin)]
        subprocess.run([*upstream, "-c", "user.name=fixture", "-c", "user.email=f@example.org",
                        "commit", "-q", "--allow-empty", "-m", "advance shared main"], check=True)
        subprocess.run([*git, "remote", "add", "origin", str(origin) + "-unavailable"], check=True)
        tools = self.root / "vault/tools"
        tools.mkdir(exist_ok=True)
        shutil.copyfile(TOOLS / "tropo-sync.py", tools / "tropo-sync.py")
        self.assertIn("deferred until boot sync", self.activate("R1"))
        self.assertFalse(self.companion.exists())
        self.assertIn("fetch-failed", self.activate("R1", action="sync", expected_code=1))
        self.assertFalse(self.companion.exists())
        subprocess.run([*git, "remote", "set-url", "origin", str(origin)], check=True)
        result = self.activate("R1", action="sync")
        self.assertIn("fast-forwarded", result)
        self.assertIn("filed 1", result)
        uid = front(self.companion)["uid"]
        inbox = front(self.drop.parent / ".tropo-studio/.tropo-folder.md")["uid"]
        self.assert_sql_membership([(uid, [inbox, PROJECT]), (inbox, [PROJECT])])
        self.assertIn("filed 0", self.activate("R1", action="sync"))
        self.assertEqual(snapshot(self.sibling), self.sibling_before)

    def test_plain_studio_files_at_open_without_initializing_git(self):
        (self.root / ".git").rename(self.root / "git-metadata-away")
        self.assertIn("filed 1", self.activate("R1"))
        self.assertFalse((self.root / ".git").exists())

    def test_activation_reuses_filing_integrated_from_another_checkout(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        peer = Path(tmp.name).resolve() / "peer"
        git = ["git", "-C", str(self.root)]
        subprocess.run([*git, "branch", "-M", "main"], check=True)
        subprocess.run([*git, "clone", "-q", str(self.root), str(peer)], check=True)
        peer_git = ["git", "-C", str(peer)]
        subprocess.run([*peer_git, "remote", "remove", "origin"], check=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rebuild.rebuild_index(peer, True, reconcile=True), 0)
        peer_drop = peer / self.drop.relative_to(self.root)
        peer_drop.parent.mkdir(exist_ok=True)
        shutil.copyfile(DECK, peer_drop)
        self.assertIn("filed 1", self.activate("P1", studio=peer))
        peer_uid = front(peer / self.companion.relative_to(self.root))["uid"]
        subprocess.run([*peer_git, "add", "projects", "vault/files"], check=True)
        subprocess.run([*peer_git, "-c", "user.name=fixture", "-c", "user.email=f@example.org",
                        "commit", "-qm", "Peer committed the deck and its filing"], check=True)
        subprocess.run([*git, "remote", "add", "origin", str(peer)], check=True)
        sync = self.root / "vault/tools/tropo-sync.py"
        sync.parent.mkdir(exist_ok=True)
        shutil.copyfile(TOOLS / sync.name, sync)
        self.assertIn("deferred until boot sync", self.activate("R1"))
        self.assertFalse(self.companion.exists())
        result = self.activate("R1", action="sync")
        self.assertIn("fast-forwarded", result)
        self.assertIn("filed 0, already governed 1", result)
        self.assertEqual(front(self.companion)["uid"], peer_uid)
        inbox = front(self.drop.parent / ".tropo-studio/.tropo-folder.md")["uid"]
        self.assert_sql_membership([(peer_uid, [inbox, PROJECT]), (inbox, [PROJECT])])
        self.assertEqual(snapshot(self.sibling), self.sibling_before)

    def test_activation_keeps_identity_of_preexisting_folder_only_import(self):
        subprocess.run([sys.executable, str(TOOLS / "tropo-import-walker.py"),
                        "--studio-root", str(self.root), "ingest", "--root",
                        str(self.drop.parent.relative_to(self.root)), "--executive", "researcher"],
                       cwd=self.root, capture_output=True, text=True, check=True,
                       env=dict(os.environ, TROPO_MINT_STUDIO_ROOT=str(self.root),
                                TROPO_TELEMETRY_ROOT=str(self.root / ".tropo-studio/telemetry")))
        old = front(self.companion)
        uid, inbox = old["uid"], old["member_of"][0]
        self.assertEqual(old["member_of"], [inbox])
        result = self.activate("R1")
        self.assertNotIn("[WARN]", result)
        self.assertEqual(front(self.companion)["uid"], uid)
        self.assertEqual(front(self.companion)["member_of"], [inbox, PROJECT])
        self.assertEqual(front(self.studio.files / f"{uid}.md")["member_of"], [inbox, PROJECT])
        self.assert_sql_membership([(uid, [inbox, PROJECT]), (inbox, [PROJECT])])

    def test_diagnostic_leaves_idle_drop_in_place_without_suggesting_global_reconciliation(self):
        result = subprocess.run([sys.executable, str(TOOLS / "tropo-scan-import-state.py"),
                                 "--studio-root", str(self.root), "--json"], cwd=self.root,
                                capture_output=True, text=True, check=True,
                                env=dict(os.environ, TROPO_TELEMETRY_ROOT=str(self.root / ".tropo-studio/telemetry")))
        report = json.loads(result.stdout)
        self.assertIn("projects/", report["standing_paths"])
        self.assertNotIn("projects/", report["orphan_paths"])
        self.assertEqual(report["trigger_recommendation"], "no-action")
        self.assertFalse(self.companion.exists())

    def test_unbound_agent_leaves_both_projects_alone(self):
        before = snapshot(self.projects)
        self.activate("G1", agent="visitor")
        self.assertEqual(snapshot(self.projects), before)

    def test_ambiguous_assignment_warns_without_filing_either_inbox(self):
        identity = self.root / "vault/agents/aaaa00000044.md"
        identity.write_text(identity.read_text().replace(f'"{PROJECT}"]', f'"{PROJECT}", "{SIBLING}"]'))
        before = snapshot(self.projects)
        self.assertIn("multiple governed project homes", self.activate("R1"))
        self.assertEqual(snapshot(self.projects), before)

    def test_linked_metadata_warns_without_writing_to_sibling(self):
        self.companion.parent.symlink_to(self.sibling / ".tropo-studio", target_is_directory=True)
        before = snapshot(self.studio.files)
        self.assertIn("[WARN] project inbox", self.activate("R1"))
        self.assertEqual(snapshot(self.studio.files), before)
        self.assertEqual(snapshot(self.sibling), self.sibling_before)


if __name__ == "__main__":
    unittest.main()
