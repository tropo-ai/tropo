#!/usr/bin/env python3
"""f015e11d3817: a single-record index refresh evaluates pruning for that record only.

Filed by argus-a201 in answer to T96's question on f01509f60b0b; built by talos-t97. The `--only`
path writes one row, yet its Gardener pass ran `check_pruning_vault` over every eligible source
file: two thirds of a list gesture's cost, although the path's own docstring said "no source-tree
scan". Now the closure-review derivation evaluates the fresh UID only (`check_pruning_records`),
with the whole index union still in memory for override-principal lookups. `--batch` and the full
rebuild keep the vault-wide scan.

    cd vault/tools && python3 -m unittest tests.test_refresh_pruning_scope_f015e11d3817 -v

WHAT TURNS EACH TEST RED (tests/mutate_refresh_pruning_scope_f015e11d3817.py):
  ReadsOnlyItsOwnFile -> the Gardener evaluates the whole vault again, or the refresh stops
      passing its scope.
  ANoBlockRecordReadsOnlyItsOwnFile -> the refresh scopes only records that carry a block, or the
      scoped check walks the vault for other files claiming its UIDs (argus-a202's gate, evt 1721:
      neither was seen by any suite before this class).
  ScopedRowEqualsFullRow -> the scoped check drops the record's own source file.
  EligibilityParity -> the walker's roots change and the single-file check does not.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
for entry in (str(TOOLS), str(STUDIO)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from lib import index_surfaces, pruning_contract  # noqa: E402
from lib.gardener import CLOSURE_REVIEW_KEY  # noqa: E402  (the module that writes the row field)
from vault.tools.tests.test_gardener_verdict import (  # noqa: E402
    HUMAN_UID,
    TARGET_UID,
    IsolatedVault,
)

_spec = importlib.util.spec_from_file_location("rebuild_f015e11d3817", TOOLS / "tropo-rebuild-index.py")
REBUILD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(REBUILD)


@contextlib.contextmanager
def quiet():
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        yield


class TaskVault(IsolatedVault):
    """IsolatedVault whose target is a TASK, with the task capsule copied in.

    The Gardener derives closure-review candidates, and so evaluates pruning at all, only for a
    type with a lifecycle pairing; `document`, the base fixture's type, has none. Without this
    subclass every assertion below would pass vacuously, because the evaluation would never run.
    """

    def _write_target(self):
        super()._write_target()
        text = self.target.read_text(encoding="utf-8")
        assert text.count("type: document\n") == 1, "fixture premise: the base target is a document"
        self.target.write_text(text.replace("type: document\n", "type: task\n"), encoding="utf-8")
        capsules = self.root / "vault" / "capsules"
        capsules.mkdir(parents=True, exist_ok=True)
        shutil.copy2(STUDIO / "vault" / "capsules" / "tropo-task.capsule.md", capsules)


def _vault(test: unittest.TestCase, *, override: bool = False) -> TaskVault:
    fixture = TaskVault()
    test.addCleanup(fixture.close)
    fixture.stamp()
    if override:
        fixture.override(confirm=lambda _prompt: True)
    return fixture


NO_BLOCK_UID = "66666666"


def _plain_task(fixture: TaskVault) -> Path:
    """A second task, with no pruning block, beside the fixture's carrier; indexed by a full rebuild.

    This is the common `--only` subject: most refreshed records carry no block at all."""
    plain = fixture.root / "vault" / "files" / f"{NO_BLOCK_UID}.md"
    plain.write_text(
        "---\n"
        f"uid: {NO_BLOCK_UID}\n"
        "type: task\n"
        "title: A task with no pruning block\n"
        "description: The common single-record refresh subject.\n"
        "status: active\n"
        "state: active\n"
        "owner: test\n"
        "created: '2026-07-17'\n"
        "modified: '2026-07-17'\n"
        "modified_by: fixture\n"
        "schema_version: 2\n"
        "---\n"
        "# A task with no pruning block\n",
        encoding="utf-8",
    )
    with quiet():
        rc = REBUILD.rebuild_index(fixture.root, True)
    if rc != 0:
        raise AssertionError(f"fixture rebuild failed with exit {rc}")
    return plain


def _rows(root: Path) -> dict:
    return {
        record["uid"]: json.dumps(record, sort_keys=True, separators=(",", ":"))
        for record in index_surfaces.load_index_records(root, include_archive=True)
        if record.get("uid")
    }


class ReadsOnlyItsOwnFile(unittest.TestCase):
    """An `--only` refresh reads no other source file for pruning (the task's first check)."""

    def test_an_only_refresh_reads_no_other_source_file_for_pruning(self):
        fixture = _vault(self)
        seen = []
        real = pruning_contract._path_carries_pruning

        def counting(path):
            seen.append(Path(path).resolve())
            return real(path)

        with mock.patch.object(pruning_contract, "_path_carries_pruning", counting), quiet():
            rc = REBUILD.freshen_one(TARGET_UID, fixture.root)
        self.assertEqual(rc, 0)
        self.assertTrue(seen, "the pruning evaluation never ran, so this test would prove nothing")
        self.assertEqual(set(seen), {fixture.target.resolve()},
                         "an --only refresh read other source files for pruning")


class ANoBlockRecordReadsOnlyItsOwnFile(unittest.TestCase):
    """The same for a record with NO pruning block, beside a carrier (argus-a202's gate, evt 1721).

    The evaluation still runs for it (its own file is read to learn it carries no block), and two
    regressions stayed invisible to every suite until this test: a scope given only to records that
    carry a block, and a vault walk inside the scoped check. The walk reads through `_source_uid`,
    never `_path_carries_pruning`, so the walker is watched on its own."""

    def test_a_record_with_no_pruning_block_reads_only_its_own_file(self):
        fixture = _vault(self)
        plain = _plain_task(fixture)
        seen, walks = [], []
        real_read = pruning_contract._path_carries_pruning
        real_walk = pruning_contract.iter_eligible_markdown

        def reading(path):
            seen.append(Path(path).resolve())
            return real_read(path)

        def walking(vault_root):
            walks.append(Path(vault_root))
            return real_walk(vault_root)

        with mock.patch.object(pruning_contract, "_path_carries_pruning", reading), \
                mock.patch.object(pruning_contract, "iter_eligible_markdown", walking), quiet():
            rc = REBUILD.freshen_one(NO_BLOCK_UID, fixture.root)
        self.assertEqual(rc, 0)
        self.assertIn(plain.resolve(), seen,
                      "the pruning evaluation never reached this record, so this test would prove nothing")
        self.assertEqual(walks, [], "an --only refresh of a record with no pruning block walked the vault")
        self.assertEqual(set(seen), {plain.resolve()},
                         "an --only refresh of a record with no pruning block read other source files")


class ScopedRowEqualsFullRow(unittest.TestCase):
    """S2 AC-10 still holds: the row an `--only` refresh writes equals the row a full rebuild
    derives, for a pruning carrier, an override-bearing record and a record with no block."""

    def assert_only_equals_full(self, fixture: TaskVault, uids):
        with quiet():
            self.assertEqual(REBUILD.rebuild_index(fixture.root, True), 0)
        full = _rows(fixture.root)
        for uid in uids:
            with quiet():
                self.assertEqual(REBUILD.freshen_one(uid, fixture.root), 0)
            self.assertEqual(_rows(fixture.root)[uid], full[uid], f"--only row differs for {uid}")
        return full

    def test_a_pruning_carrier_with_a_closure_candidate(self):
        fixture = _vault(self)
        full = self.assert_only_equals_full(fixture, [TARGET_UID, HUMAN_UID])
        self.assertIn(CLOSURE_REVIEW_KEY, json.loads(full[TARGET_UID]),
                      "fixture premise: the carrier's row carries a closure-review candidate, so "
                      "the equality above compares pruning-derived bytes")

    def test_an_override_bearing_record(self):
        fixture = _vault(self, override=True)
        result = pruning_contract.check_pruning_records(
            fixture.root, index_surfaces.load_index_records(fixture.root, include_archive=True),
            {TARGET_UID})
        self.assertTrue(result and result[0].override_current, "fixture premise: a current override")
        self.assert_only_equals_full(fixture, [TARGET_UID])


class EligibilityParity(unittest.TestCase):
    """`_is_eligible_markdown` answers for one file what `iter_eligible_markdown` answers by walking:
    the scoped check and the full scan must agree on which files can carry a block. The two are
    one fact written twice, so a root changed in one and not the other fails here."""

    PLANTED = (
        "vault/files/a.md", "vault/files/.hidden.md", "vault/files/sub/b.md",
        "vault/agents/c.md", "vault/agents/sub/d.md",
        "agents/e.md", "agents/talos/f.md", "agents/talos/.tropo-capsule/memory/g.md",
        "vault/capsules/i.md", "vault/capsules/sub/j.md",
        "boards/k.md", "vault/l.md", "l.md", "vault/files/m.txt", "vault/files/n.MD",
    )

    def test_the_single_file_check_agrees_with_the_walker(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        for rel in self.PLANTED:
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("---\nuid: 77777777\n---\n", encoding="utf-8")
        (root / "vault" / "files" / "dir.md").mkdir()
        walked = set(pruning_contract.iter_eligible_markdown(root))
        eligible = {rel for rel in self.PLANTED
                    if pruning_contract._is_eligible_markdown(root / rel, root)}
        self.assertEqual(len(eligible), 7, "fixture premise: seven planted files are eligible")
        self.assertEqual({path.relative_to(root).as_posix() for path in walked}, eligible)
        self.assertFalse(pruning_contract._is_eligible_markdown(root / "vault/files/dir.md", root))


if __name__ == "__main__":
    unittest.main(verbosity=2)
