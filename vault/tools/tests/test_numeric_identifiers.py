"""An identifier made only of digits stays the text that was written.

YAML reads a bare all-digit word as a number, and one starting with 0 as a
base-8 number with different digits. First run wrote two records that way, and
project creation then refused every project.
"""
from pathlib import Path
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import governed_path
from lib.project_inbox import _tool
from tests import test_project_inbox_on_activation as inbox_tests

PLAIN = "123456789012"
# Starts with 0 and uses only 0 to 7: YAML reads this as base 8.
ZERO = "012345670123"
# Reads as a base-2 number.
BINARY = "0b1010101010"


def load(text):
    return governed_path.identifiers_as_text(yaml.safe_load(text), text)


class ReadAsText(unittest.TestCase):
    def test_each_numeric_form_comes_back_as_written(self):
        for uid in (PLAIN, ZERO, BINARY, "12345678", "01234567"):
            for key in governed_path.IDENTIFIER_KEYS:
                with self.subTest(uid=uid, key=key):
                    block = f"{key}: {uid}  # note\ntype: principal"
                    self.assertNotEqual(yaml.safe_load(block)[key], uid)
                    self.assertEqual(load(block)[key], uid)

    def test_other_values_are_left_alone(self):
        block = (f"uid: '{PLAIN}'\nowner: 7\nparty_uid: person\nschema_version: 12345678\n"
                 f"agent_uid: 1234567890\nitem:\n  agent_root_uid: {PLAIN}")
        self.assertEqual(load(block), yaml.safe_load(block))

    def test_a_key_written_twice_is_not_guessed(self):
        block = f"uid: {PLAIN}\nuid: {ZERO}"
        self.assertEqual(load(block), yaml.safe_load(block))

    def test_the_mint_still_refuses_to_write_a_bare_numeric_identifier(self):
        minter = _tool("tropo-mint-id")
        for uid in (PLAIN, ZERO):
            with self.subTest(uid=uid):
                record = f"---\nuid: {uid}\ntype: project\ncapsule_version: '1'\n---\nBody.\n"
                with self.assertRaisesRegex(ValueError, "identity mismatch"):
                    minter._validate_stamped_instance(
                        record, uid=uid, type_name="project", capsule_version="1")


class Minting(unittest.TestCase):
    NUMBERS = ("123456789012", "012345670123", "089999999999", "1234e5678901", "0b1010101010")
    TEXT = ("f01512345678", "12345678901a", "0123456789ab", "ee1234567890", "1e2345678e90")

    def test_the_forms_a_yaml_reader_takes_for_numbers(self):
        for uid in self.NUMBERS:
            with self.subTest(uid=uid):
                self.assertTrue(governed_path.loads_as_number(uid))
        for uid in self.TEXT:
            with self.subTest(uid=uid):
                self.assertFalse(governed_path.loads_as_number(uid))
                self.assertEqual(yaml.safe_load(uid), uid)

    def test_a_number_shaped_identifier_is_drawn_again(self):
        minter = _tool("tropo-mint-id")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "vault/files").mkdir(parents=True)
        # A Studio whose issued prefix is digits only: the local part decides.
        minter._write_manifest(root / minter.STUDIO_IDENTITY_REL, dict(
            studio_id="1234abcdef01", mint_prefix="1234", created="2026-01-01",
            minted_by="fixture", hq_registered=False, schema_version=1, entity_name="Fixture"))
        draws = iter(("56789012", "e5678901", "5678901a"))
        with mock.patch.object(minter.secrets, "token_hex", side_effect=lambda n: next(draws)):
            self.assertEqual(minter.mint(1, studio_root=root), ["12345678901a"])


class LockToolIdentifiers(unittest.TestCase):
    def test_the_lock_tools_draw_again_too(self):
        minter = _tool("tropo-mint-id")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "vault/files").mkdir(parents=True)
        minter._write_manifest(root / minter.STUDIO_IDENTITY_REL, dict(
            studio_id="0123abcdef01", mint_prefix="0123", created="2026-01-01",
            minted_by="fixture", hq_registered=False, schema_version=1, entity_name="Fixture"))
        for name in ("tropo-lock-dev-spec", "tropo-lock-release-plan"):
            with self.subTest(tool=name):
                module = _tool(name)
                draws = iter((ZERO, "01234567012a"))
                with mock.patch.object(governed_path, "composite_uid", lambda prefix: next(draws)):
                    self.assertEqual(module._mint_uid(root / "vault/files"), "01234567012a")


class FirstRunRecords(unittest.TestCase):
    def test_principal_and_agent_root_are_written_as_text(self):
        genesis = _tool("tropo-genesis-companions")
        spec = genesis.PO_SPEC
        for uid in (PLAIN, ZERO, "aaaa00000001"):
            identity = {"uid": uid, "party_uid": uid, "agent_root_uid": uid}
            for build in (genesis._principal_record, genesis._agent_root_record):
                with self.subTest(uid=uid, record=build.__name__):
                    text = build(spec, identity, "2026-01-01", uid).decode("utf-8")
                    # A plain YAML reader, with no help, must see the text.
                    header = yaml.safe_load(text.split("---\n")[1])
                    self.assertEqual((header["uid"], header["owner"]), (uid, uid))

    def test_agent_entry_written_bare_is_reread_as_written(self):
        genesis = _tool("tropo-genesis-companions")
        for uid in (PLAIN, ZERO):
            with self.subTest(uid=uid):
                text = f"---\nuid: {uid}\nparty_uid: {uid}\nagent_root_uid: {uid}\n---\n"
                header = genesis._frontmatter(text, Path("entry.md"))
                self.assertEqual({header[k] for k in ("uid", "party_uid", "agent_root_uid")}, {uid})


class ExistingStudio(unittest.TestCase):
    """Records already on disk with bare numeric identifiers."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "vault/files").mkdir(parents=True)

    def record(self, uid, name, extra=""):
        path = self.root / "vault/files" / f"{uid}.md"
        path.write_text(f"---\nuid: {uid}\ntype: principal\nname: {name}\nowner: {uid}\n"
                        f"{extra}---\n\nBody.\n")

    def test_project_source_list_keeps_both_forms(self):
        self.record(PLAIN, "one")
        self.record(ZERO, "two")
        found = _tool("81e168d6").source_index(self.root)
        self.assertEqual(sorted(found), [ZERO, PLAIN])
        for uid, header in found.items():
            self.assertEqual((header["uid"], header["owner"]), (uid, uid))

    def test_principal_lookup_returns_the_written_identifier(self):
        self.record(ZERO, "two")
        roadmap = _tool("tropo-roadmap")
        for requested in ("two", ZERO):
            with self.subTest(requested=requested):
                self.assertEqual(roadmap.resolve_actor(self.root, requested), (ZERO, "two"))

    def test_project_actor_lookup_returns_the_written_identifier(self):
        project = _tool("tropo-project")
        (self.root / "vault/agents").mkdir()
        for uid, agent in ((PLAIN, "one"), (ZERO, "two")):
            (self.root / "vault/agents" / f"{uid}.md").write_text(
                f"---\nuid: {uid}\ntype: agent\nagent: {agent}\n---\n\nBody.\n")
            for requested in (agent, uid):
                with self.subTest(requested=requested):
                    self.assertEqual(project.actor_identity(self.root, requested, {}), (uid, agent))


class ProjectCreation(unittest.TestCase):
    """Vela's reproduction: a bare numeric principal, then project creation."""

    def test_new_project_with_a_bare_numeric_principal(self):
        for uid in (PLAIN, ZERO):
            with self.subTest(uid=uid):
                self.create_beside(uid)

    def create_beside(self, uid):
        fixture = inbox_tests.ProjectInboxActivation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        shutil.copytree(TOOLS.parent / "capsules", fixture.root / "vault/capsules", dirs_exist_ok=True)
        subprocess.run(["git", "add", "vault/capsules"], cwd=fixture.root, check=True)
        fixture.studio.commit_sources("mint templates")
        with contextlib.redirect_stdout(io.StringIO()):
            fixture.studio.prime()
        (fixture.studio.files / f"{uid}.md").write_text(
            f"---\nuid: {uid}\ntype: principal\nname: helper\nprincipal_class: agent-companion\n"
            "status: active\nstate: active\nextraction_scope: argo-private\nowner: researcher\n"
            "---\n\nBody.\n")
        env = dict(os.environ, TROPO_TELEMETRY_ROOT=str(fixture.root / ".tropo-studio/telemetry"))
        indexed = subprocess.run(
            [sys.executable, str(TOOLS / "tropo-rebuild-index.py"), "--only", uid, "--apply",
             "--vault-path", str(fixture.root)], capture_output=True, text=True, env=env)
        self.assertEqual(indexed.returncode, 0, indexed.stdout + indexed.stderr)
        made = subprocess.run(
            [sys.executable, str(TOOLS / "tropo-project.py"), "--studio", str(fixture.root),
             "--as", "researcher", "new", "Empty Workshop"], capture_output=True, text=True, env=env)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        self.assertTrue((fixture.root / json.loads(made.stdout)["home"]).is_dir())
        # The record check reads a bare numeric record's identifier as written.
        (fixture.studio.files / f"{uid}.md").write_text(
            f"---\nuid: {uid}\ntype: project\ntitle: Old root\nowner: researcher\nstatus: active\n"
            "state: active\nmember_of: []\n---\n\nBody.\n")
        checked = subprocess.run(
            [sys.executable, str(TOOLS / "tropo-check-one.py"), uid, "--vault-path", str(fixture.root)],
            capture_output=True, text=True, env=env)
        self.assertIn(f"check-one {uid} (project)", checked.stdout)
        self.assertNotIn("STAMPED-IDENTITY", checked.stdout)


if __name__ == "__main__":
    unittest.main()
