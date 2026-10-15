#!/usr/bin/env python3
"""An ordinary import is private by default: it is not written with a public scope.

Task f015e7123ab1 (L1), fix 3. Re-derived against Argo's walker from MindBridge's
``e614c77`` and its test of the same name, with Mike's ruling on the spelling
(task f015064996f3, 2026-10-03): the Studio-neutral written value is ``private``;
``argo-private`` is accepted as its synonym on read. MindBridge's commit wrote
``argo-private``, the only private value the validator's enum had.

The defect this pins: the walker wrote ``extraction_scope: external`` on the index
row and the vault entry of every ordinary import. ``external`` is one of the two
members of ``lib.segment.PUBLIC_EXTRACTION_SCOPES``, the allowlist ``tropo-publish.py``
uses to decide what crosses to a shared team vault, so every imported file was
eligible to be published by default.

Mounted folders keep ``external``: they declare it in their own mount block and
always have. A re-render from the sidecar keeps the sidecar's own scope, because the
sidecar is the authority and re-rendering an owner-marked private record back to
``external`` would quietly make it publishable again.

Each test fails to a different mutation:

* **the one constant** dies if the default is respelled or made public;
* **index row** dies if the projection row goes back to a public literal;
* **folder-mirror row** dies if the mirror row keeps its own hard-coded spelling;
* **vault entry** dies if the entry template goes back to ``external``;
* **reconcile-apply entry** dies if the second, divergent create path (``_apply_event``)
  keeps a public default;
* **plain import end to end** dies if any of the above regress in the real CLI path;
* **mount stays external** dies if the fix is over-applied and mounts lose their scope;
* **re-render keeps the sidecar's scope** dies if the hard-coded ``external`` returns.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import index_surfaces  # noqa: E402
from lib.segment import is_public_scope  # noqa: E402

SPEC = importlib.util.spec_from_file_location(
    "tropo_import_walker_default_scope_contract",
    TOOLS / "tropo-import-walker.py",
)
WALKER = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = WALKER
SPEC.loader.exec_module(WALKER)

FOLDER_UID = "91c800000001"
FILE_UID = "91c800000002"


def _scope_line(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("extraction_scope:"):
            return line.split(":", 1)[1].strip()
    return ""


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    end = text.find("\n---", 4)
    return yaml.safe_load(text[4:end])


def _seed_sealed_surfaces(studio: Path) -> None:
    vault = studio / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    seed = {
        index_surfaces.CURRENT_INDEX_NAME: {"uid": "91c8000000f1", "state": "active"},
        index_surfaces.ARCHIVE_INDEX_NAME: {
            "uid": "91c8000000f2", "state": "archived", "status": "done",
        },
    }
    for name, row in seed.items():
        (vault / name).write_text(json.dumps(row) + "\n")
    index_surfaces.route_record(studio, {"uid": "91c8000000ff", "state": "active"})


def _rows(studio: Path) -> dict:
    current = studio / "vault" / index_surfaces.CURRENT_INDEX_NAME
    return {r["uid"]: r for r in index_surfaces.iter_jsonl(current) if r.get("uid")}


class ImportsDefaultPrivateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()

    def _render_entry(self, mount_uid=None) -> str:
        return WALKER.render_vault_projection(
            uid=FILE_UID, sidecar_relpath="x/.tropo-studio/note.md.tropo.md",
            source_relpath="04-external-work/x/note.md", title="note.md",
            member_of_uid=FOLDER_UID, source_filename="note.md",
            source_size_bytes=10, source_mtime="2026-09-29T00:00:00Z",
            source_hash="0" * 64, hash_function="sha256",
            original_path="04-external-work/x/note.md", mount_uid=mount_uid, owner="test-owner",
        )

    def _write_sidecar(self, scope_line: str) -> Path:
        d = self.root / ".tropo-studio"
        d.mkdir(exist_ok=True)
        sidecar = d / "note.md.tropo.md"
        sidecar.write_text(
            "---\n"
            'uid: "91c800000010"\n'
            "type: external-artifact-sidecar\n"
            'title: "note.md"\n'
            'source_filename: "note.md"\n'
            f"{scope_line}"
            "---\n\nbody\n"
        )
        (self.root / "note.md").write_text("hello\n")
        return sidecar

    # -- the one constant --------------------------------------------------- #

    def test_the_default_is_the_neutral_private_spelling_and_is_not_public(self):
        self.assertEqual(WALKER.DEFAULT_IMPORT_SCOPE, "private")
        self.assertFalse(is_public_scope(WALKER.DEFAULT_IMPORT_SCOPE))

    # -- ordinary imports are private --------------------------------------- #

    def test_index_row_is_not_written_with_a_public_scope(self):
        _seed_sealed_surfaces(self.root)
        WALKER.append_projection_index_row(
            self.root, FILE_UID, "note.md", FOLDER_UID,
            "note.md", "04-external-work/x/note.md", owner="test-owner",
        )
        scope = _rows(self.root)[FILE_UID]["extraction_scope"]
        self.assertFalse(is_public_scope(scope), f"a fresh import was written as public: {scope!r}")
        self.assertEqual(scope, WALKER.DEFAULT_IMPORT_SCOPE)

    def test_folder_mirror_row_writes_the_one_default(self):
        _seed_sealed_surfaces(self.root)
        WALKER.append_folder_mirror_index_row(
            self.root, FOLDER_UID, "x", "04-external-work/x",
            "04-external-work/x/.tropo-studio/.tropo-folder.md", owner="test-owner",
        )
        self.assertEqual(_rows(self.root)[FOLDER_UID]["extraction_scope"], WALKER.DEFAULT_IMPORT_SCOPE)

    def test_vault_entry_is_not_written_with_a_public_scope(self):
        scope = _scope_line(self._render_entry())
        self.assertFalse(is_public_scope(scope), f"a fresh import was written as public: {scope!r}")
        self.assertEqual(scope, WALKER.DEFAULT_IMPORT_SCOPE)

    def test_reconcile_apply_create_path_writes_the_one_default(self):
        """`_apply_event` is a second creator (importer v2 unifies them); same default."""
        (self.root / ".tropo-studio").mkdir()
        (self.root / "vault" / "files").mkdir(parents=True)
        folder = self.root / "04-external-work" / "x"
        folder.mkdir(parents=True)
        (folder / "note.md").write_text("hello\n")
        event = {"action": "create_sidecar", "path": "04-external-work/x/note.md"}
        ok, err = WALKER._apply_event(self.root, event, "run", "test")
        self.assertTrue(ok, err)
        entry = self.root / "vault" / "files" / f"{event['target_uid']}.md"
        self.assertEqual(_frontmatter(entry)["extraction_scope"], WALKER.DEFAULT_IMPORT_SCOPE)

    def test_a_plain_import_writes_private_on_the_entry_and_both_rows(self):
        (self.root / ".tropo-studio").mkdir()
        _seed_sealed_surfaces(self.root)
        folder = self.root / "04-external-work" / "x"
        folder.mkdir(parents=True)
        (folder / "note.md").write_text("hello\n")
        WALKER.cmd_create_sidecar(
            types.SimpleNamespace(source=str(folder / "note.md"), run_uid=None,
                                  executive="test", mount_uid=None, mount_root=None),
            self.root,
        )
        rows = _rows(self.root)
        projection = [r for r in rows.values() if r.get("type") == "external-artifact"]
        mirror = [r for r in rows.values() if r.get("mirror_of")]
        self.assertEqual(len(projection), 1)
        self.assertEqual(len(mirror), 1)
        entry = self.root / "vault" / "files" / f"{projection[0]['uid']}.md"
        for label, scope in (
            ("entry", _frontmatter(entry)["extraction_scope"]),
            ("projection row", projection[0]["extraction_scope"]),
            ("folder-mirror row", mirror[0]["extraction_scope"]),
        ):
            with self.subTest(surface=label):
                self.assertEqual(scope, WALKER.DEFAULT_IMPORT_SCOPE)
                self.assertFalse(is_public_scope(scope))

    # -- mounts are unchanged ------------------------------------------------ #

    def test_a_mounted_projection_still_declares_external(self):
        """Pinned as current behavior: mounts declare `external`."""
        self.assertEqual(_scope_line(self._render_entry(mount_uid="aa11bb22")), "external")

    def test_a_mounted_folder_mirror_still_declares_external(self):
        block = WALKER._mirror_origin_block("aa11bb22", "x")
        self.assertEqual(_scope_line(block), "external")
        self.assertEqual(WALKER._mirror_origin_block(None, None), "")

    # -- the sidecar is the authority on re-render --------------------------- #

    def test_rerender_keeps_the_scope_the_sidecar_declares(self):
        for declared in ("argo-private", "private"):
            with self.subTest(declared=declared):
                sidecar = self._write_sidecar(f"extraction_scope: {declared}\n")
                text = WALKER.render_projection_from_sidecar(
                    sidecar, self.root / "note.md", "aa11bb22", self.root
                )
                self.assertEqual(_scope_line(text), declared, "a private record was re-rendered as public")

    def test_rerender_of_an_unmarked_sidecar_defaults_private_unless_mounted(self):
        sidecar = self._write_sidecar("")
        plain = WALKER.render_projection_from_sidecar(sidecar, self.root / "note.md", None, None)
        self.assertFalse(is_public_scope(_scope_line(plain)))
        self.assertEqual(_scope_line(plain), WALKER.DEFAULT_IMPORT_SCOPE)
        mounted = WALKER.render_projection_from_sidecar(
            sidecar, self.root / "note.md", "aa11bb22", self.root
        )
        self.assertEqual(_scope_line(mounted), "external")


if __name__ == "__main__":
    unittest.main()
