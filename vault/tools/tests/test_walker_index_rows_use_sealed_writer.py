#!/usr/bin/env python3
"""The import walker writes index rows through the sealed writer, never a raw append.

Task f015e7123ab1 (L1), fix 1. Re-derived against Argo's walker from MindBridge's
``9d1cb10`` and its test of the same name (3 of 3 red against their old tool).

The defect this pins: ``append_projection_index_row`` and
``append_folder_mirror_index_row`` opened ``vault/00-index.jsonl`` in append mode
and never re-stamped the trust seal (``.tropo-studio/locks/index-surfaces.meta.json``).
Every plain import therefore left the seal describing the old bytes, and the next
sealed write, or ``tropo-rebuild-index.py --only``, refused with "does not match
trusted index-surface metadata" until a full ``--reconcile --apply``.

``SealedRowWriterTests`` (library level, MindBridge's three, plus the name check):

* **projection row leaves the seal valid** and **folder-mirror row leaves the seal
  valid** die if either writer goes back to a raw append; the proof is a follow-up
  sealed write, which is exactly the operation that refused in the field;
* **a refusal is recorded, not raised** dies if the warn-safe contract is lost in
  either direction: an exception would abort ``ingest`` mid-sweep, and a silent
  swallow would let ``ingest`` report success over a row that never landed;
* **the refusal names the row** dies if the record keeps only the uid, because
  ``ingest`` reports refused rows by name.

``PlainImportKeepsTheSealTests`` (end to end): a fixture Studio built and sealed by
the real indexer, one in-tree file imported with ``create-sidecar``, then the strict
reader accepts both surfaces and ``tropo-rebuild-index.py --only`` exits 0 for the
projection and for the folder mirror. This is the field failure, reproduced on
Argo's tree before the fix: ``--only`` exited 1 with the seal refusal.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import index_surfaces  # noqa: E402

SPEC = importlib.util.spec_from_file_location(
    "tropo_import_walker_sealed_writer_contract",
    TOOLS / "tropo-import-walker.py",
)
WALKER = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = WALKER
SPEC.loader.exec_module(WALKER)

FOLDER_UID = "91c800000001"
FILE_UID = "91c800000002"

# The indexer and the siblings it shells out to; the same set the scratch
# studio in test_test_spec_mint_v13.py copies, because the indexer resolves
# its studio from its own location.
_INDEXER_FILES = (
    "tropo-rebuild-index.py",
    "tropo-generate-relations-header.py",
    "tropo-navblock-strip.py",
    "tropo-generate-mint-registry.py",
    "tropo-mint-id.py",
)


def _uids(studio: Path) -> set[str]:
    current = studio / "vault" / index_surfaces.CURRENT_INDEX_NAME
    return {r["uid"] for r in index_surfaces.iter_jsonl(current) if r.get("uid")}


def seed_sealed_surfaces(studio: Path) -> None:
    """Both surfaces non-empty, then one sealed write to stamp a seal to defend.

    No ``.tropo``/``.git`` at this root: the sealed writer's library-fixture branch,
    the same shape MindBridge's test uses. The sealed writer refuses an empty index
    that has no trusted metadata proving it is legitimately empty.
    """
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
    index_surfaces.route_record(
        studio, {"uid": "91c8000000ff", "type": "document", "state": "active"}
    )


def break_the_seal(studio: Path) -> None:
    """A raw append: the JSONL moves on, the seal still describes the old bytes."""
    current = studio / "vault" / index_surfaces.CURRENT_INDEX_NAME
    with current.open("a") as f:
        f.write(json.dumps({"uid": "91c8000000aa", "type": "document"}) + "\n")


class SealedRowWriterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.studio = Path(self._tmp.name).resolve()
        seed_sealed_surfaces(self.studio)
        meta = self.studio / index_surfaces.INDEX_SURFACE_META_RELATIVE_PATH
        self.assertTrue(meta.is_file(), "fixture failed to establish a seal to defend")
        # getattr: on the pre-fix tool this list does not exist, and the seal tests
        # must reach their own assertions there rather than die in setUp.
        self.refusals_before = len(getattr(WALKER, "_INDEX_ROW_REFUSALS", []))

    def _write_projection_row(self) -> None:
        WALKER.append_projection_index_row(
            self.studio, FILE_UID, "note.md", FOLDER_UID,
            "note.md", "04-external-work/x/note.md", owner="test-owner",
        )

    def _write_folder_row(self) -> None:
        WALKER.append_folder_mirror_index_row(
            self.studio, FOLDER_UID, "x", "04-external-work/x",
            "04-external-work/x/.tropo-studio/.tropo-folder.md", owner="test-owner",
        )

    def _assert_seal_still_valid(self) -> None:
        """A later sealed write is what refused in the field; it must not."""
        try:
            index_surfaces.route_record(
                self.studio, {"uid": "91c8000000fe", "type": "document", "state": "active"}
            )
        except index_surfaces.IndexSurfaceRefusal as exc:
            self.fail(f"importer row broke the index seal: {exc}")

    def test_projection_row_leaves_the_seal_valid(self):
        self._write_projection_row()
        self.assertIn(FILE_UID, _uids(self.studio))
        self._assert_seal_still_valid()

    def test_folder_mirror_row_leaves_the_seal_valid(self):
        self._write_folder_row()
        self.assertIn(FOLDER_UID, _uids(self.studio))
        self._assert_seal_still_valid()

    def test_a_refusal_is_recorded_not_raised(self):
        """Break the seal by hand, then write: no exception, no row, one record."""
        break_the_seal(self.studio)

        self._write_projection_row()  # must not raise

        self.assertNotIn(FILE_UID, _uids(self.studio))
        refusals = WALKER._INDEX_ROW_REFUSALS[self.refusals_before:]
        self.assertEqual(len(refusals), 1)
        self.assertEqual(refusals[0][0], FILE_UID)
        self.assertIn("trusted index-surface metadata", refusals[0][1])

    def test_the_refusal_names_the_row(self):
        """ingest reports refused rows by name: the record carries type and title."""
        break_the_seal(self.studio)

        self._write_folder_row()

        refusals = WALKER._INDEX_ROW_REFUSALS[self.refusals_before:]
        self.assertEqual(len(refusals), 1)
        self.assertEqual(refusals[0].uid, FOLDER_UID)
        self.assertEqual(refusals[0].type, "project")
        self.assertEqual(refusals[0].title, "x")


class PlainImportKeepsTheSealTests(unittest.TestCase):
    """End to end in a Studio the real indexer built and sealed."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="walker_sealed_import_")
        cls.studio = Path(cls._tmp.name).resolve()
        root = cls.studio
        (root / ".tropo").mkdir()
        # The indexer mints this studio's genesis pair at its first build, which
        # needs an identity manifest (same shape as test_test_spec_mint_v13.py).
        (root / ".tropo" / "studio-identity.md").write_text(
            "---\n"
            "studio_id: aaaa0000\n"
            "mint_prefix: aaaa\n"
            "created: '2026-07-26'\n"
            "minted_by: fixture\n"
            "hq_registered: false\n"
            "schema_version: 1\n"
            "entity_name: fixture-studio\n"
            "---\n",
            encoding="utf-8",
        )
        (root / "vault" / "files").mkdir(parents=True)
        (root / "vault" / "capsules").mkdir()
        tools = root / "vault" / "tools"
        tools.mkdir()
        for name in _INDEXER_FILES:
            shutil.copy2(TOOLS / name, tools / name)
        shutil.copytree(TOOLS / "lib", tools / "lib")
        folder = root / "04-external-work" / "Board pack"
        folder.mkdir(parents=True)
        (folder / "notes.md").write_text("hello\n", encoding="utf-8")

        cls.env = dict(os.environ)
        cls.env.pop("PYTHONPATH", None)
        init = cls.run_indexer("--apply", "--skip-rehydrate", "--vault-path", str(root))
        if init.returncode != 0:
            raise AssertionError("fixture index build failed:\n" + init.stdout + init.stderr)

        cls.walk = subprocess.run(
            [
                sys.executable, "-B", str(TOOLS / "tropo-import-walker.py"),
                "--studio-root", str(root),
                "create-sidecar", "--source", str(folder / "notes.md"), "--executive", "test-owner",
            ],
            cwd=root, text=True, capture_output=True, check=False, env=cls.env,
        )
        rows = list(index_surfaces.iter_jsonl(root / "vault" / index_surfaces.CURRENT_INDEX_NAME))
        cls.projection_rows = [r for r in rows if r.get("type") == "external-artifact"]
        cls.mirror_rows = [r for r in rows if r.get("mirror_of")]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @classmethod
    def run_indexer(cls, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", str(cls.studio / "vault" / "tools" / "tropo-rebuild-index.py"), *args],
            cwd=cls.studio, text=True, capture_output=True, check=False, env=cls.env,
        )

    def test_the_import_ran_and_indexed_both_rows(self):
        self.assertEqual(self.walk.returncode, 0, self.walk.stdout + self.walk.stderr)
        self.assertEqual(len(self.projection_rows), 1, self.walk.stderr)
        self.assertEqual(len(self.mirror_rows), 1, self.walk.stderr)

    def test_the_strict_reader_accepts_both_surfaces_after_the_import(self):
        for name in (index_surfaces.CURRENT_INDEX_NAME, index_surfaces.ARCHIVE_INDEX_NAME):
            with self.subTest(surface=name):
                try:
                    index_surfaces.read_jsonl_strict(self.studio / "vault" / name)
                except index_surfaces.IndexSurfaceRefusal as exc:
                    self.fail(f"a plain import broke the index trust seal: {exc}")

    def test_targeted_refresh_works_for_the_imported_projection_and_its_folder(self):
        self.assertTrue(self.projection_rows and self.mirror_rows, self.walk.stderr)
        for row in (self.projection_rows[0], self.mirror_rows[0]):
            with self.subTest(uid=row["uid"], type=row.get("type")):
                result = self.run_indexer("--only", row["uid"])
                self.assertEqual(
                    result.returncode, 0,
                    f"tropo-rebuild-index.py --only {row['uid']} refused after a plain "
                    f"import:\n{result.stdout}{result.stderr}",
                )


if __name__ == "__main__":
    unittest.main()
