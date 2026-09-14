#!/usr/bin/env python3
"""v1.96 upgrade defect on real bytes (Vela V82, MindBridge, 2026-09-13).

Three guards, each proven causally:

1. The applier's delete set keeps a record the prior box shipped when the
   customer's own records still reference it (the v1.90 starter vault-entity
   that owned the customer's root projects).
2. Genesis restores a Studio's own vault-entity from an update backup instead
   of minting a second one.
3. A Studio born before the v1.94 composite flip can re-issue its mint_prefix
   through a real command; studio_id and existing uids are unchanged.

Plus the whole path on the MindBridge shape: legacy prefix, prior manifest
shipping the entity, customer project owned by it -> apply -> rebuild ->
exactly one vault-entity, the customer's ownership chain intact.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


applier = _load("v196_upgrade_tropo_apply_image", TOOLS / "tropo-apply-image.py")
mint_id = _load("v196_upgrade_tropo_mint_id", TOOLS / "tropo-mint-id.py")
rebuild = _load("v196_upgrade_tropo_rebuild_index", TOOLS / "tropo-rebuild-index.py")

ENTITY_UID = "7c3a8e91"
INBOX_UID = "2d5f9b04"
ENTITY = f"vault/files/{ENTITY_UID}.md"
INBOX = f"vault/files/{INBOX_UID}.md"
RETIRED_TOOL = "vault/tools/retired-tool.py"

ENTITY_BODY = (
    "---\n"
    f"uid: {ENTITY_UID}\n"
    "type: entity\n"
    "subtype: vault-entity\n"
    "title: Your Tropo Vault\n"
    "state: active\n"
    "status: active\n"
    f"inbox_project: {INBOX_UID}\n"
    "extraction_scope: ship\n"
    "created: '2026-07-01'\n"
    "modified: '2026-07-01'\n"
    "schema_version: 2\n"
    "---\n# Your Tropo Vault\n"
)
INBOX_BODY = (
    "---\n"
    f"uid: {INBOX_UID}\n"
    "type: project\n"
    "title: 01-studio-inbox\n"
    f"owner: {ENTITY_UID}\n"
    "state: active\n"
    "status: active\n"
    "member_of: []\n"
    "extraction_scope: ship\n"
    "created: '2026-07-01'\n"
    "modified: '2026-07-01'\n"
    "schema_version: 2\n"
    "---\n# 01-studio-inbox\n"
)


def _customer_project(uid: str = "abf0de49", owner: str = ENTITY_UID) -> str:
    return (
        "---\n"
        f"uid: {uid}\n"
        "type: project\n"
        "title: mindbridge\n"
        f"owner: {owner}\n"
        "state: active\n"
        "status: active\n"
        "member_of: []\n"
        "created: '2026-07-02'\n"
        "modified: '2026-07-02'\n"
        "schema_version: 2\n"
        "---\n# mindbridge\n"
    )


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _prior_manifest(root: Path, files: dict) -> Path:
    payload = {
        "schema": "tropo.image-manifest/v1",
        "version": "1.90.0",
        "file_count": len(files),
        "files": {
            rel: {"sha256": hashlib.sha256(t.encode()).hexdigest(), "bytes": len(t)}
            for rel, t in files.items()
        },
    }
    path = root / "prior-manifest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _minimal_studio(root: Path) -> None:
    _write(root, "STUDIO.md",
           "---\nuid: 5747d1a0\ntier: vault\nvault_name: Upgrade Fixture\n---\n# Fixture\n")
    (root / ".tropo").mkdir(parents=True, exist_ok=True)


def _vault_entities(root: Path) -> list[str]:
    found = []
    for path in (root / "vault" / "files").glob("*.md"):
        text = path.read_text(encoding="utf-8")
        end = text.find("\n---", 3)
        if text.startswith("---") and "subtype: vault-entity" in text[:end]:
            found.append(path.stem)
    return sorted(found)


def _legacy_manifest(root: Path, prefix: str = "fe2a8") -> dict:
    data = mint_id.mint_studio_identity(root=root)
    data["mint_prefix"] = prefix
    data["studio_id"] = "30228f6c"
    mint_id._write_manifest(root / ".tropo" / "studio-identity.md", data)
    return data


class DeleteSetKeepsReferencedRecords(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="v196-delete-set-")
        self.root = Path(self._tmp.name).resolve()
        self.studio = self.root / "studio"
        self.image = self.root / "image"
        _write(self.image, "README.md", "new box\n")
        self.shipped = {ENTITY: ENTITY_BODY, INBOX: INBOX_BODY,
                        RETIRED_TOOL: "print('old')\n", "README.md": "old\n"}
        for rel, text in self.shipped.items():
            _write(self.studio, rel, text)
        self.prior = _prior_manifest(self.root, self.shipped)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_referenced_shipped_record_is_kept_and_warned(self) -> None:
        _write(self.studio, "vault/files/abf0de49.md", _customer_project())
        result = applier.plan(self.image, self.studio, self.prior)
        self.assertNotIn(ENTITY, result["delete"])
        self.assertIn(ENTITY, result["retained"])
        self.assertTrue(any(ENTITY_UID in w and "abf0de49" in w
                            for w in result["warnings"]), result["warnings"])

    def test_without_a_customer_reference_it_is_still_deleted(self) -> None:
        # The control: same studio minus the customer project. The entity is
        # referenced only by the inbox (itself leaving) and by itself.
        result = applier.plan(self.image, self.studio, self.prior)
        self.assertIn(ENTITY, result["delete"])
        self.assertIn(INBOX, result["delete"])
        self.assertEqual(result["retained"], [])

    def test_unreferenced_os_files_still_delete(self) -> None:
        _write(self.studio, "vault/files/abf0de49.md", _customer_project())
        result = applier.plan(self.image, self.studio, self.prior)
        self.assertIn(RETIRED_TOOL, result["delete"])

    def test_a_kept_record_keeps_what_it_points_at(self) -> None:
        # Only the entity is referenced by the customer; its inbox_project:
        # must follow it, or the kept entity grounds new work on nothing.
        _write(self.studio, "vault/files/abf0de49.md", _customer_project())
        result = applier.plan(self.image, self.studio, self.prior)
        self.assertEqual(result["retained"], sorted([ENTITY, INBOX]))

    def test_a_customer_member_of_keeps_the_inbox(self) -> None:
        _write(self.studio, "vault/files/f0151111aaaa.md",
               "---\nuid: f0151111aaaa\ntype: task\ntitle: t\n"
               f"member_of:\n  - {INBOX_UID}\n---\n# t\n")
        result = applier.plan(self.image, self.studio, self.prior)
        self.assertIn(INBOX, result["retained"])

    def test_apply_leaves_the_record_on_disk_and_names_it(self) -> None:
        _write(self.studio, "vault/files/abf0de49.md", _customer_project())
        receipt = applier.apply(self.image, self.studio, self.prior)
        self.assertTrue((self.studio / ENTITY).is_file())
        self.assertFalse((self.studio / RETIRED_TOOL).exists())
        self.assertEqual(receipt["retained_referenced"], sorted([ENTITY, INBOX]))

    def test_update_machinery_is_not_a_customer_reference(self) -> None:
        # Real MindBridge bytes: an old update's applied copy of an OS file
        # named a retired playbook and kept it alive.
        _write(self.studio,
               "vault/updates/applied/tropo-update-v1.86.0/files/vault/files/abf0de49.md",
               _customer_project())
        result = applier.plan(self.image, self.studio, self.prior)
        self.assertIn(ENTITY, result["delete"])
        self.assertEqual(result["retained"], [])

    def test_body_mention_is_not_a_reference(self) -> None:
        _write(self.studio, "vault/files/abf0de49.md",
               _customer_project(owner="aaaaaaaa") + f"\nsee {ENTITY_UID}\n")
        result = applier.plan(self.image, self.studio, self.prior)
        self.assertIn(ENTITY, result["delete"])


class GenesisRestoresInsteadOfMintingASecond(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="v196-genesis-")
        self.root = Path(self._tmp.name).resolve()
        _minimal_studio(self.root)
        _write(self.root, "vault/files/abf0de49.md", _customer_project())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _plant_backup(self) -> None:
        backup = "vault/updates/backups/20260913T144920/"
        _write(self.root, backup + ENTITY, ENTITY_BODY)
        _write(self.root, backup + INBOX, INBOX_BODY)

    def test_backup_entity_is_restored_not_reminted(self) -> None:
        self._plant_backup()
        self.assertEqual(rebuild.rebuild_index(self.root, True), 0)
        self.assertEqual(_vault_entities(self.root), [ENTITY_UID])
        self.assertTrue((self.root / INBOX).is_file())

    def test_without_a_backup_genesis_mints_as_before(self) -> None:
        # The control: removing the backup is the only change, and the verdict flips.
        self.assertEqual(rebuild.rebuild_index(self.root, True), 0)
        entities = _vault_entities(self.root)
        self.assertEqual(len(entities), 1)
        self.assertNotEqual(entities, [ENTITY_UID])

    def test_restore_never_overwrites_a_live_file(self) -> None:
        self._plant_backup()
        live_inbox = _write(self.root, INBOX, INBOX_BODY + "\ncustomer edit\n")
        self.assertEqual(rebuild.rebuild_index(self.root, True), 0)
        self.assertIn("customer edit", live_inbox.read_text(encoding="utf-8"))


class LegacyPrefixReissue(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="v196-prefix-")
        self.root = Path(self._tmp.name).resolve()
        _minimal_studio(self.root)
        (self.root / "vault" / "files").mkdir(parents=True, exist_ok=True)
        self.before = _legacy_manifest(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_legacy_prefix_refuses_and_names_the_command(self) -> None:
        with self.assertRaises(mint_id.StudioIdentityError) as caught:
            mint_id.mint(kind="file", studio_root=self.root)
        self.assertIn("--reissue-legacy-prefix", str(caught.exception))

    def test_reissue_gives_a_composite_prefix_and_keeps_studio_id(self) -> None:
        data, changed = mint_id.reissue_legacy_mint_prefix(root=self.root)
        self.assertTrue(changed)
        self.assertTrue(mint_id.gp.is_composite_mint_prefix(data["mint_prefix"]))
        self.assertEqual(data["studio_id"], "30228f6c")
        self.assertEqual(data["legacy_mint_prefix"], "fe2a8")
        reread = mint_id.read_studio_identity(root=self.root)
        self.assertEqual(reread["mint_prefix"], data["mint_prefix"])
        [uid] = mint_id.mint(kind="file", studio_root=self.root)
        self.assertTrue(uid.startswith(data["mint_prefix"]))

    def test_reissue_accepts_a_manifest_without_entity_name(self) -> None:
        # MindBridge's real manifest predates both the flip and entity_name.
        manifest = self.root / ".tropo" / "studio-identity.md"
        data = dict(self.before)
        data.pop("entity_name", None)
        mint_id._write_manifest(manifest, data)
        identity, changed = mint_id.reissue_legacy_mint_prefix(root=self.root)
        self.assertTrue(changed)
        self.assertEqual(identity["studio_id"], "30228f6c")
        self.assertTrue(mint_id.read_studio_identity(root=self.root)["entity_name"])

    def test_reissue_is_idempotent(self) -> None:
        first, _ = mint_id.reissue_legacy_mint_prefix(root=self.root)
        manifest = self.root / ".tropo" / "studio-identity.md"
        bytes_after_first = manifest.read_bytes()
        second, changed = mint_id.reissue_legacy_mint_prefix(root=self.root)
        self.assertFalse(changed)
        self.assertEqual(second["mint_prefix"], first["mint_prefix"])
        self.assertEqual(manifest.read_bytes(), bytes_after_first)


class RebuildReissuesLegacyPrefix(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="v196-rebuild-prefix-")
        self.root = Path(self._tmp.name).resolve()
        _minimal_studio(self.root)
        _write(self.root, ENTITY, ENTITY_BODY)
        _legacy_manifest(self.root)
        self.history = self.root / "vault" / "updates" / "update-history.jsonl"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_rebuild_reissues_once_and_records_it(self) -> None:
        self.assertEqual(rebuild.rebuild_index(self.root, True), 0)
        identity = mint_id.read_studio_identity(root=self.root)
        self.assertTrue(mint_id.gp.is_composite_mint_prefix(identity["mint_prefix"]))
        self.assertEqual(identity["studio_id"], "30228f6c")
        rows = [json.loads(l) for l in self.history.read_text().splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["event"], "mint-prefix-reissued")
        self.assertEqual(rows[0]["legacy_mint_prefix"], "fe2a8")
        self.assertEqual(rows[0]["mint_prefix"], identity["mint_prefix"])
        self.assertEqual(rebuild.rebuild_index(self.root, True), 0)
        self.assertEqual(len(self.history.read_text().splitlines()), 1)

    def test_no_genesis_leaves_the_prefix_alone(self) -> None:
        # The control: the release build's in-box rebuild must not touch identity.
        self.assertEqual(rebuild.rebuild_index(self.root, True, no_genesis=True), 0)
        self.assertEqual(mint_id.read_studio_identity(root=self.root)["mint_prefix"], "fe2a8")
        self.assertFalse(self.history.exists())


class MindBridgeShapeEndToEnd(unittest.TestCase):
    """The live sequence: a v1.90 Studio with a legacy prefix, whose root
    project is owned by the shipped entity, applies a box that no longer ships
    it, then rebuilds. Before the fix the apply deleted the entity and the
    rebuild aborted on the prefix while trying to mint a second one."""

    def test_apply_then_rebuild_keeps_one_entity_and_the_owner_chain(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v196-e2e-") as tmp:
            root = Path(tmp).resolve()
            studio, image = root / "studio", root / "image"
            _minimal_studio(studio)
            _legacy_manifest(studio)
            shipped = {ENTITY: ENTITY_BODY, INBOX: INBOX_BODY}
            for rel, text in shipped.items():
                _write(studio, rel, text)
            _write(studio, "vault/files/abf0de49.md", _customer_project())
            _write(image, "README.md", "v1.97 box\n")
            prior = _prior_manifest(root, shipped)

            receipt = applier.apply(image, studio, prior)
            self.assertIn(ENTITY, receipt["retained_referenced"])
            self.assertEqual(rebuild.rebuild_index(studio, True), 0)
            self.assertEqual(_vault_entities(studio), [ENTITY_UID])
            identity = mint_id.read_studio_identity(root=studio)
            self.assertTrue(mint_id.gp.is_composite_mint_prefix(identity["mint_prefix"]))
            [uid] = mint_id.mint(kind="file", studio_root=studio)
            self.assertTrue(uid.startswith(identity["mint_prefix"]))


if __name__ == "__main__":
    unittest.main()
