#!/usr/bin/env python3
"""f015064996f3: the team-vault publisher holds private records back, and says so.

Mike, 2026-10-03 (task f015064996f3, studio memory f0154869c23e): private means "never ships
silently", not "never leaves". `tropo-publish.py` sent only public scopes and dropped the rest
into a held-back COUNT: a private record stayed home without a word. Now each private record,
either spelling, is held back by default and named in a loud warning (uid, scope and file,
with the count), and the run neither sends it nor refuses. The receipt keeps its locked v1
shape (.tropo/schema/publish-manifest-schema.md): the private records sit in `held_back` with
uid, scope and segment, as before, and no key is added. `external` and `ship` still cross
(the control), and a record held back for any other reason is counted as before, not named
as private.

Not built here, and why (the builder's report carries it): the brief asked for an explicit
confirm flag that sends private records. A team branch that holds a private record is refused
by this publisher's own history walk on every later publish (test_bounce2 in
test_two_machine_sovereignty_44badb55) and by every teammate's tropo-mount pull, so the flag
needs that covenant changed first.

    env -u PYTHONPATH TROPO_TELEMETRY_ROOT=$(mktemp -d) TROPO_ORIGIN=test \
        PYTHONPATH=$PWD:$PWD/vault/tools python3 -B vault/tools/tests/test_publish_holds_private_f015064996f3.py -v

WHAT TURNS EACH TEST RED: the hold keyed on one spelling; the warning printed only when
something crosses; the warning naming every held-back record as private; the receipt gaining
a key or a held-back path; the publisher refusing the run instead of holding.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

PUBLISH_PATH = TOOLS / "tropo-publish.py"
SPELLINGS = ("private", "argo-private")
#: The receipt's top-level keys, as the locked v1 schema documents them
#: (.tropo/schema/publish-manifest-schema.md §Top-level shape).
RECEIPT_V1_KEYS = {
    "team_vault_uid", "team_vault_root", "remote", "branch", "crossed", "held_back_count",
    "held_back", "path_refusals", "environment_assertions", "applied", "new_commit", "parent",
    "ancestry_proof", "push_output", "note",
}


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


publish = walker = validator = None


def setUpModule():
    global publish, walker, validator
    publish = _load("publish_holds_private_f015064996f3", PUBLISH_PATH)
    walker = _load("walker_holds_private_f015064996f3", TOOLS / "tropo-import-walker.py")
    validator = _load("validate_holds_private_f015064996f3", TOOLS / "tropo-validate.py")


def _git(*args, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    assert result.returncode == 0, f"git {args} failed: {result.stderr}"
    return result.stdout.strip()


MANIFEST = (
    "---\n"
    "uid: aaaabbbb\n"
    "vault_uid: team01\n"
    "kind: team\n"
    "owner: mike\n"
    "audience: 12345678\n"
    "remote: local\n"
    "prefix_policy:\n"
    "  references: 32067bea\n"
    "publish_policy:\n"
    "  publishers: [mike]\n"
    "curation_policy:\n"
    "  mode: gardener\n"
    "  cadence: daily\n"
    "curator: mike\n"
    "version: 1.0.0\n"
    "status: active\n"
    "contract:\n"
    "  registered_types: [note]\n"
    "  capsule_versions: {core: \"1.0\"}\n"
    "  capabilities: []\n"
    "regulated_acceptance:\n"
    "  accepted: false\n"
    "---\n# Team Vault Manifest\n"
)


def make_team_vault(root: Path) -> Path:
    """Turn `root` into a git-initted team-vault root with a schema-valid manifest, as
    test_two_machine_sovereignty_44badb55 builds one."""
    (root / ".tropo").mkdir(parents=True, exist_ok=True)
    (root / "vault" / "files").mkdir(parents=True, exist_ok=True)
    (root / ".tropo" / "vault-manifest.md").write_text(MANIFEST, encoding="utf-8")
    _git("init", "-q", cwd=root)
    _git("config", "user.email", "fixture@test.local", cwd=root)
    _git("config", "user.name", "fixture", cwd=root)
    return root


def commit_all(root: Path) -> None:
    _git("add", "-A", cwd=root)
    _git("commit", "-q", "-m", "fixture", cwd=root)


def write_record(root: Path, name: str, uid: str, scope, *, rtype: str = "note",
                 title: str = "a title", body: str = "content") -> Path:
    path = root / "vault" / "files" / name
    scope_line = f"extraction_scope: {scope}\n" if scope is not None else ""
    path.write_text(f'---\nuid: "{uid}"\ntype: {rtype}\ntitle: "{title}"\n{scope_line}---\n{body}\n',
                    encoding="utf-8")
    return path


def blob_contains(repo: Path, needle: str) -> bool:
    listing = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch-all-objects",
                              "--batch-check"], capture_output=True, text=True, timeout=30)
    for line in listing.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "blob":
            shown = subprocess.run(["git", "-C", str(repo), "cat-file", "-p", parts[0]],
                                   capture_output=True, text=True, timeout=10)
            if needle in shown.stdout:
                return True
    return False


class _Team(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="publish-private-f015064996f3-")).resolve()
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        self.remote = self.tmp / "remote.git"
        _git("init", "-q", "--bare", str(self.remote), cwd=self.tmp)

    def run_publish(self, team: Path, *, apply: bool = False):
        """(receipt, stderr) through the library entry point."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            receipt = publish.run_publish(
                team_vault_root=team, remote=str(self.remote), branch="team-main", apply=apply,
                committer_name=publish.FEDERATION_COMMITTER_NAME,
                committer_email=publish.FEDERATION_COMMITTER_EMAIL,
            )
        return receipt, err.getvalue()

    def run_cli(self, team: Path, *extra: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
        env["TROPO_ORIGIN"] = "test"
        env["TROPO_TELEMETRY_ROOT"] = str(self.tmp / "telemetry")
        return subprocess.run([sys.executable, "-B", str(PUBLISH_PATH), "--team-vault-root",
                               str(team), "--remote", str(self.remote), *extra],
                              capture_output=True, text=True, timeout=120, env=env)


class ThePublisherHoldsPrivateRecordsAndSaysSo(_Team):

    def setUp(self):
        super().setUp()
        self.team = make_team_vault(self.tmp / "team")
        write_record(self.team, "shipped-note-c0000001.md", "c0000001", "ship")
        write_record(self.team, "imported-c0000002.md", "c0000002", "external",
                     rtype="external-artifact")
        write_record(self.team, "salary-review-c0000003.md", "c0000003", "private",
                     title="Salary review", body="PRIVATE BODY NEUTRAL")
        write_record(self.team, "board-notes-c0000004.md", "c0000004", "argo-private",
                     title="Board notes", body="PRIVATE BODY ARGO")
        write_record(self.team, "reference-c0000005.md", "c0000005", "argo-reference")
        commit_all(self.team)

    def test_both_spellings_are_held_back_and_external_and_ship_cross(self):
        receipt, _err = self.run_publish(self.team)
        self.assertEqual(sorted(r["uid"] for r in receipt["crossed"]), ["c0000001", "c0000002"])
        held = {r["uid"]: r["extraction_scope"] for r in receipt["held_back"]}
        self.assertEqual({uid: scope for uid, scope in held.items() if scope in SPELLINGS},
                         {"c0000003": "private", "c0000004": "argo-private"})

    def test_each_private_record_is_named_in_a_loud_warning_with_the_count(self):
        _receipt, err = self.run_publish(self.team)
        self.assertIn("HELD BACK", err)
        self.assertIn("2 private record(s)", err)
        for uid, scope, name in (("c0000003", "private", "salary-review-c0000003.md"),
                                 ("c0000004", "argo-private", "board-notes-c0000004.md")):
            with self.subTest(uid=uid):
                line = next((ln for ln in err.splitlines() if uid in ln), "")
                self.assertIn(f"extraction_scope: {scope}", line, err)
                self.assertIn(f"vault/files/{name}", line, err)

    def test_a_record_held_back_for_another_reason_is_not_named_private(self):
        receipt, err = self.run_publish(self.team)
        self.assertNotIn("c0000005", err)
        self.assertIn("c0000005", [r["uid"] for r in receipt["held_back"]])

    def test_the_receipt_keeps_its_v1_shape_and_leaks_no_path_title_or_body(self):
        receipt, _err = self.run_publish(self.team)
        self.assertLessEqual(set(receipt), RECEIPT_V1_KEYS,
                             "the receipt gained a key its locked v1 schema does not document")
        self.assertEqual(receipt["held_back_count"], len(receipt["held_back"]))
        for row in receipt["held_back"]:
            self.assertEqual(set(row), {"uid", "extraction_scope", "segment"})
        text = json.dumps(receipt, default=str)
        for leak in ("salary-review", "Salary review", "PRIVATE BODY", "board-notes"):
            with self.subTest(leak=leak):
                self.assertNotIn(leak, text)

    def test_the_hold_neither_sends_nor_refuses_a_real_apply(self):
        result = self.run_cli(self.team, "--apply")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("HELD BACK", result.stderr)
        self.assertIn("2 private record(s)", result.stderr)
        self.assertIn("[APPLIED] 2 file(s) crossed", result.stdout)
        self.assertFalse(blob_contains(self.remote, "PRIVATE BODY"),
                         "a private body reached the team remote")

    def test_the_warning_is_given_when_nothing_crosses(self):
        only = make_team_vault(self.tmp / "only-private")
        write_record(only, "c0000006.md", "c0000006", "private")
        commit_all(only)
        receipt, err = self.run_publish(only)
        self.assertEqual(receipt["crossed"], [])
        self.assertIn("HELD BACK", err)
        self.assertIn("1 private record(s)", err)
        self.assertIn("c0000006", err)

    def test_no_private_record_means_no_warning(self):
        clean = make_team_vault(self.tmp / "clean")
        write_record(clean, "c0000007.md", "c0000007", "ship")
        write_record(clean, "c0000008.md", "c0000008", "argo-reference")
        commit_all(clean)
        receipt, err = self.run_publish(clean)
        self.assertEqual([r["uid"] for r in receipt["held_back"]], ["c0000008"])
        self.assertNotIn("HELD BACK", err)


# --------------------------------------------------------------------------------------------
# A customer Studio, genesis only, writes `private` (task Verification, third bullet)
# --------------------------------------------------------------------------------------------

GENESIS_INBOX = """---
uid: f01500000a01
type: project
title: 01-studio-inbox
owner: f01500000a02
state: active
status: active
lifecycle: standing
member_of: []
slug: 01-studio-inbox
created: '2026-10-06'
created_by: genesis-bootstrap
modified: '2026-10-06'
modified_by: genesis-bootstrap
schema_version: 2
---

# 01-studio-inbox
"""

GENESIS_ENTITY = """---
uid: f01500000a02
type: entity
subtype: vault-entity
title: Your Tropo Vault
name: your-vault
state: active
status: active
inbox_project: f01500000a01
created: '2026-10-06'
created_by: genesis-bootstrap
modified: '2026-10-06'
modified_by: genesis-bootstrap
schema_version: 2
---

# Your Tropo Vault
"""


class ACustomerStudioWritesPrivate(_Team):

    def setUp(self):
        super().setUp()
        from lib import index_surfaces
        self.studio = self.tmp / "customer-studio"
        files = self.studio / "vault" / "files"
        files.mkdir(parents=True)
        (self.studio / ".tropo-studio").mkdir()
        (files / "f01500000a01.md").write_text(GENESIS_INBOX, encoding="utf-8")
        (files / "f01500000a02.md").write_text(GENESIS_ENTITY, encoding="utf-8")
        vault = self.studio / "vault"
        for name, row in ((index_surfaces.CURRENT_INDEX_NAME,
                           {"uid": "f01500000a01", "state": "active"}),
                          (index_surfaces.ARCHIVE_INDEX_NAME,
                           {"uid": "f01500000af2", "state": "archived", "status": "done"})):
            (vault / name).write_text(json.dumps(row) + "\n", encoding="utf-8")
        index_surfaces.route_record(self.studio, {"uid": "f01500000a02", "state": "active"})
        folder = self.studio / "04-external-work" / "notes"
        folder.mkdir(parents=True)
        (folder / "plan.md").write_text("CUSTOMER PRIVATE PLAN\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            walker.cmd_create_sidecar(
                types.SimpleNamespace(source=str(folder / "plan.md"), run_uid=None,
                                      executive="test", mount_uid=None, mount_root=None),
                self.studio,
            )
        entries = [p for p in files.glob("*.md")
                   if "\ntype: external-artifact\n" in p.read_text(encoding="utf-8")]
        self.assertEqual(len(entries), 1, "fixture premise: the walker wrote one import entry")
        self.entry = entries[0]
        # The control: an import from a mount, which the walker scopes `external`.
        write_record(self.studio, "f01500000a09.md", "f01500000a09", "external",
                     rtype="external-artifact", body="MOUNTED PUBLIC")

    def test_the_walker_writes_private_and_the_validator_is_clean_on_it(self):
        text = self.entry.read_text(encoding="utf-8")
        self.assertIn("\nextraction_scope: private\n", text)
        findings, checked, defects = validator.check_extraction_scope_values(
            self.studio, customer_mode=True, image_manifest_paths=set())
        self.assertEqual(checked, 2)
        self.assertEqual((findings, defects), ([], 0))

    def test_the_publisher_holds_the_import_back_with_the_warning_and_external_crosses(self):
        make_team_vault(self.studio)
        commit_all(self.studio)
        receipt, err = self.run_publish(self.studio)
        entry_uid = next(line.split(":", 1)[1].strip().strip("'\"")
                         for line in self.entry.read_text().splitlines()
                         if line.startswith("uid:"))
        self.assertEqual([r["uid"] for r in receipt["held_back"]
                          if r["extraction_scope"] in SPELLINGS], [entry_uid])
        self.assertEqual([r["uid"] for r in receipt["crossed"]], ["f01500000a09"])
        self.assertIn("HELD BACK", err)
        self.assertIn(entry_uid, err)
        self.assertIn(f"vault/files/{self.entry.name}", err)
        for genesis in ("f01500000a01", "f01500000a02"):
            with self.subTest(genesis=genesis):
                self.assertNotIn(genesis, err, "a scope-less genesis record is not private")


if __name__ == "__main__":
    unittest.main()
