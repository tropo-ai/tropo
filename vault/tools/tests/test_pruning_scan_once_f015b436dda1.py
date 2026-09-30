#!/usr/bin/env python3
"""f015b436dda1: the vault-wide pruning scan does its per-scan work once, and no result changes.

Ruled by argus-a202 after C4 landed (`1f7cac3e8`): T98's lean, fixes inside `check_pruning_vault`
that change no result, then a quiet re-measure. Built by talos-t98. Three are in; (B), a sharper
pre-check, is left out, with the reason in the task record.

  (A) each frontmatter text is parsed once per process: a memo keyed on the loader class and the
      text's sha256, deep-copied in and out, never holding a failure, bounded;
  (C) `active_policy_candidates` once per scan, from the records the scan was given, not once per
      carrier (281 carriers times 6,934 records on Argo);
  (D) each directory's symlink status asked once per scan, not once per file.

    cd vault/tools && python3 -m unittest tests.test_pruning_scan_once_f015b436dda1 -v

WHAT TURNS EACH TEST RED (tests/mutate_pruning_scan_once_f015b436dda1.py):
  TheResultIsUnchanged -> any fix changes a scan's result: `repr`, per carrier, against the same
      scan with the three fixes patched out, over a carrier set with five outcome classes, a
      symlinked root and an index the sources contradict (A202's condition: 281 of 281 on Argo,
      run here as a test).
  TheMemoIsNeverShared -> the memo hands out, or keeps, an object a caller holds; lets two texts
      share a key; answers a swapped loader from another loader's parse; remembers a failure; or
      grows without bound.
  ThePoliciesAreTheScansOwn -> the candidates outlive a scan, or come from anywhere but the records
      the scan was given: a policy switch inside one batch must reach every carrier.
  TheSymlinkStatusIsTheScansOwn -> a directory's status outlives the scan that asked.
  TheSavingIsReal -> a fix is removed: a text parsed twice, the candidates computed per carrier, or
      the walk asking a directory twice in one scan.
"""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import shutil
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
for entry in (str(TOOLS), str(STUDIO)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from lib import index_surfaces, pruning_contract  # noqa: E402
from lib.gardener import CLOSURE_REVIEW_KEY  # noqa: E402
from vault.tools.tests.test_gardener_verdict import (  # noqa: E402
    OTHER_POLICY_UID,
    POLICY_UID,
    TARGET_UID,
    IsolatedVault,
)
from vault.tools.tests.test_refresh_pruning_scope_f015e11d3817 import TaskVault  # noqa: E402

_spec = importlib.util.spec_from_file_location("rebuild_f015b436dda1", TOOLS / "tropo-rebuild-index.py")
REBUILD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(REBUILD)

VALID, EDITED, OLD_VERSION = "a1a1a1a1", "a2a2a2a2", "a3a3a3a3"
IN_AGENTS, NESTED = "a4a4a4a4", "a5a5a5a5"
DUPLICATE, STALE_ROW, NO_SOURCE, LINKED = "a7a7a7a7", "a8a8a8a8", "a9a9a9a9", "b1b1b1b1"


@contextlib.contextmanager
def quiet():
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        yield


@contextlib.contextmanager
def fixes_off():
    """The scan as it was before f015b436dda1: every parse uncached, the policy candidates
    recomputed for each carrier from its records, every path component asked."""
    real_evaluate = pruning_contract.evaluate_pruning_contract
    real_symlink = pruning_contract._has_symlink_component

    def evaluate_recomputing(*args, policies=None, **kwargs):
        return real_evaluate(*args, **kwargs)

    def symlink_uncached(path, vault_root, seen_dirs=None):
        return real_symlink(path, vault_root)

    # Looked up at call time, so a counter patched onto the uncached parser sees these calls too.
    with mock.patch.object(pruning_contract, "parse_frontmatter_mapping",
                           lambda text: pruning_contract._parse_frontmatter_uncached(text)), \
            mock.patch.object(pruning_contract, "evaluate_pruning_contract", evaluate_recomputing), \
            mock.patch.object(pruning_contract, "_has_symlink_component", symlink_uncached):
        yield


def union(root: Path) -> list:
    """The records the Gardener pass hands the scan (`_apply_gardener_to_fresh_records`)."""
    return index_surfaces.load_index_records(root, include_archive=True, require_complete_union=True)


class CarrierSet:
    """IsolatedVault's stamped carrier grown into a set whose scan results differ.

    Each carrier is a copy of the stamped source under a new uid (the block names no uid or path),
    shaped after stamping. The shapes that need an index their source then contradicts are planted
    after the rebuild: a row whose source lost its block, a row with no source, a second file
    claiming an indexed uid, and a root (`vault/capsules`) that is a symlink."""

    def __init__(self, test: unittest.TestCase):
        self.vault = IsolatedVault()
        test.addCleanup(self.vault.close)
        self.root = self.vault.root
        self.vault.stamp()
        stamped = self.vault.target.read_text(encoding="utf-8")
        files = self.root / "vault" / "files"

        def plant(path: Path, uid: str, text: str = stamped) -> Path:
            assert text.count(f"uid: {TARGET_UID}\n") == 1, "fixture premise: one uid line"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.replace(f"uid: {TARGET_UID}\n", f"uid: {uid}\n", 1), encoding="utf-8")
            return path

        assert stamped.count("judge_version: 1.0.0\n") == 1, "fixture premise: one version line"
        plant(files / f"{VALID}.md", VALID)
        plant(files / f"{EDITED}.md", EDITED, stamped + "An edit after the stamp.\n")
        plant(files / f"{OLD_VERSION}.md", OLD_VERSION,
              stamped.replace("judge_version: 1.0.0\n", "judge_version: 0.9.0\n"))
        plant(self.root / "vault" / "agents" / f"{IN_AGENTS}.md", IN_AGENTS)
        plant(self.root / "agents" / "talos" / "deep" / f"{NESTED}.md", NESTED)
        for uid in (STALE_ROW, NO_SOURCE, DUPLICATE):
            plant(files / f"{uid}.md", uid)
        with quiet():
            self.vault.override(confirm=lambda _prompt: True)
            rc = REBUILD.rebuild_index(self.root, True)
        if rc != 0:
            raise AssertionError(f"fixture rebuild failed with exit {rc}")
        stale = files / f"{STALE_ROW}.md"
        text = stale.read_text(encoding="utf-8")
        start = text.index("pruning:\n")
        stale.write_text(text[:start] + text[text.index("---\n", start):], encoding="utf-8")
        (files / f"{NO_SOURCE}.md").unlink()
        plant(files / f"{DUPLICATE}-copy.md", DUPLICATE)
        self.elsewhere = self.root / "elsewhere"
        plant(self.elsewhere / f"{LINKED}.md", LINKED)
        self.capsules = self.root / "vault" / "capsules"
        self.capsules.symlink_to(self.elsewhere, target_is_directory=True)

    def uids(self) -> set:
        return {VALID, EDITED, OLD_VERSION, IN_AGENTS, NESTED, DUPLICATE, STALE_ROW, NO_SOURCE,
                TARGET_UID}


def outcome(result) -> tuple:
    return (bool(result.findings), result.t1_current, result.policy_current, result.override_current)


class TheResultIsUnchanged(unittest.TestCase):
    """Every entry point's result, `repr` per carrier, equals the same scan with the fixes out."""

    def setUp(self):
        self.fixture = CarrierSet(self)
        self.root = self.fixture.root

    def assert_unchanged(self, scan):
        on = scan()
        with fixes_off():
            off = scan()
        self.assertEqual(len(on), len(off))
        for mine, theirs in zip(on, off):
            self.assertEqual(repr(mine), repr(theirs))
        return on

    def test_the_vault_scan_is_unchanged(self):
        results = self.assert_unchanged(lambda: pruning_contract.check_pruning_vault(self.root))
        self.assertEqual(len(results), 10, "fixture premise: ten results (two for the duplicate)")
        self.assertEqual({r.uid for r in results}, self.fixture.uids())
        self.assertGreaterEqual(len({outcome(r) for r in results}), 5,
                                "fixture premise: five outcome classes, so equality compares much")
        self.assertNotIn(LINKED, {r.uid for r in results}, "a carrier under a symlinked root counted")

    def test_the_gardener_path_is_unchanged(self):
        records = union(self.root)
        results = self.assert_unchanged(
            lambda: pruning_contract.check_pruning_vault(self.root, current_records=records))
        self.assertTrue(any(r.policy_current for r in results), "fixture premise: a current policy")

    def test_the_scoped_check_is_unchanged(self):
        records = union(self.root)
        results = self.assert_unchanged(
            lambda: pruning_contract.check_pruning_records(self.root, records, self.fixture.uids()))
        self.assertTrue(any(r.policy_current for r in results), "fixture premise: a current policy")
        self.assertTrue(any(r.findings for r in results), "fixture premise: a finding")


class TheMemoIsNeverShared(unittest.TestCase):
    """(A): a parse is remembered, never an object a caller can reach."""

    TEXT = "uid: c1c1c1c1\npruning:\n  verdict: superseded\n  locator:\n    start_byte: 11\n"
    PARSED = {"uid": "c1c1c1c1", "pruning": {"verdict": "superseded", "locator": {"start_byte": 11}}}

    def setUp(self):
        pruning_contract._STRICT_MEMO.clear()
        self.addCleanup(pruning_contract._STRICT_MEMO.clear)

    def test_a_callers_edit_never_reaches_the_next_caller(self):
        first = pruning_contract.parse_frontmatter_mapping(self.TEXT)      # a miss: parsed, kept
        first["pruning"]["locator"]["start_byte"] = 99
        first["added"] = True
        second = pruning_contract.parse_frontmatter_mapping(self.TEXT)     # a hit
        self.assertEqual(second, self.PARSED, "the first caller's edit reached the memo")
        second["pruning"]["verdict"] = "keep"
        third = pruning_contract.parse_frontmatter_mapping(self.TEXT)
        self.assertEqual(third, self.PARSED, "a hit handed out the memo's own object")

    def test_two_texts_are_two_parses(self):
        """The key names the text. (A collision breaks the Gardener writer's own re-parse before
        any scan runs, so the scan tests would go red by error; this one fails by assertion.)"""
        other = self.TEXT.replace("superseded", "keep")
        self.assertEqual(pruning_contract.parse_frontmatter_mapping(self.TEXT), self.PARSED)
        self.assertEqual(pruning_contract.parse_frontmatter_mapping(other)["pruning"]["verdict"], "keep")
        self.assertEqual(len(pruning_contract._STRICT_MEMO), 2)

    def test_a_swapped_loader_is_never_answered_from_another_loaders_parse(self):
        """C4's plant set swaps `_UniqueKeyLoader` to compare two loaders on one text."""
        self.assertEqual(pruning_contract.parse_frontmatter_mapping(self.TEXT), self.PARSED)

        class Refusing(pruning_contract._UniqueKeyLoader):
            def construct_document(self, node):
                raise pruning_contract.PruningContractError("the swapped loader refuses")

        with mock.patch.object(pruning_contract, "_UniqueKeyLoader", Refusing):
            with self.assertRaises(pruning_contract.PruningContractError):
                pruning_contract.parse_frontmatter_mapping(self.TEXT)

    def test_a_failure_is_never_remembered(self):
        broken = "uid: c1c1c1c1\nuid: d2d2d2d2\n"
        for _ in range(2):
            with self.assertRaises(pruning_contract.PruningContractError):
                pruning_contract.parse_frontmatter_mapping(broken)
        self.assertEqual(pruning_contract._STRICT_MEMO, {})

    def test_the_memo_is_bounded(self):
        with mock.patch.object(pruning_contract, "_STRICT_MEMO_MAX", 3):
            for number in range(7):
                pruning_contract.parse_frontmatter_mapping(f"uid: {number:08d}\n")
                self.assertLessEqual(len(pruning_contract._STRICT_MEMO), 3)

    #: C4's 2000-deep plant: libyaml builds it without recursing, and it is pinned by value
    #: (test_c4_boot_cost_f01591b39b87). `copy.deepcopy` recurses once per level.
    DEEP = "uid: c1c1c1c1\nx: " + "[" * 2000 + "]" * 2000 + "\n"

    @staticmethod
    def depth(value) -> int:
        """Walked iteratively: `==` and `repr` recurse as deep as the value."""
        levels = 0
        while isinstance(value, list):
            levels, value = levels + 1, (value[0] if value else None)
        return levels

    def test_a_value_too_deep_to_copy_is_handed_out_as_parsed(self):
        """Found by the seam sweep: the memo's copy raised on the plant C4 pins by value."""
        try:
            pruning_contract._parse_frontmatter_uncached(self.DEEP)
        except pruning_contract.PruningContractError:
            self.skipTest("this machine's loader refuses the depth, so the memo has nothing to copy")
        for call in (1, 2):
            try:
                parsed = pruning_contract.parse_frontmatter_mapping(self.DEEP)
            except RecursionError:
                self.fail(f"call {call}: the memo's copy failed on a value the parse accepts")
            self.assertEqual(sorted(parsed), ["uid", "x"])
            self.assertEqual(self.depth(parsed["x"]), 2000)
        self.assertEqual(len(pruning_contract._STRICT_MEMO), 0, "a value too deep to copy was kept")

    def test_a_hit_that_cannot_be_copied_parses_again(self):
        """A hit copies from its caller's stack depth, which can be deeper than the store's."""
        self.assertEqual(pruning_contract.parse_frontmatter_mapping(self.TEXT), self.PARSED)

        def refusing(value, memo=None):
            raise RecursionError("maximum recursion depth exceeded (simulated)")

        with mock.patch.object(pruning_contract.copy, "deepcopy", refusing):
            try:
                again = pruning_contract.parse_frontmatter_mapping(self.TEXT)
            except RecursionError:
                self.fail("a hit that could not be copied was not parsed again")
        self.assertEqual(again, self.PARSED)


def _switched(records: list) -> list:
    """The records a batch installs for a policy switch: the active policy archived, the other made
    active. A deep copy: the fixture's own index rows are left as they were."""
    out = copy.deepcopy(records)
    for row in out:
        if row.get("uid") == POLICY_UID:
            row["status"], row["state"] = "archived", "archived"
        elif row.get("uid") == OTHER_POLICY_UID:
            row["status"], row["state"] = "active", "active"
    return out


class ThePoliciesAreTheScansOwn(unittest.TestCase):
    """(C): once per scan, from the records that scan was given; never from an earlier scan, and
    never from the index on disk while a batch holds newer rows."""

    def setUp(self):
        self.fixture = CarrierSet(self)
        self.root = self.fixture.root

    def assert_switch_seen(self, scan):
        records = union(self.root)
        before = {r.uid: r.policy_current for r in scan(records)}
        self.assertTrue(before[VALID], "fixture premise: VALID reads the policy as current")
        switched = _switched(records)
        after = scan(switched)
        with fixes_off():
            reference = scan(switched)
        self.assertEqual([repr(r) for r in after], [repr(r) for r in reference])
        stale = {r.uid for r in after if any(f.code == "PRUNING_POLICY_STALE" for f in r.findings)}
        self.assertIn(VALID, stale, "a policy switch in the scan's own records was not seen")

    def test_a_policy_switch_in_the_scans_records_reaches_every_carrier(self):
        self.assert_switch_seen(
            lambda records: pruning_contract.check_pruning_vault(self.root, current_records=records))

    def test_the_scoped_check_sees_it_too(self):
        uids = self.fixture.uids()
        self.assert_switch_seen(
            lambda records: pruning_contract.check_pruning_records(self.root, records, uids))


class APolicySwitchInsideOneBatch(unittest.TestCase):
    """The production entry point: `freshen_many` installs the whole batch, then runs ONE Gardener
    pass. A batch of only the two policy records must still change the carrier's row, exactly as a
    full rebuild does, although the index on disk still holds the old policy during the pass."""

    def test_the_carriers_row_equals_a_full_rebuilds(self):
        vault = TaskVault()
        self.addCleanup(vault.close)
        vault.stamp()
        root = vault.root

        def row():
            return next(r for r in index_surfaces.load_index_records(root, include_archive=True)
                        if r.get("uid") == TARGET_UID)

        with quiet():
            self.assertEqual(REBUILD.rebuild_index(root, True), 0)
        self.assertIsNotNone(row().get(CLOSURE_REVIEW_KEY),
                             "fixture premise: the carrier holds a closure-review candidate")
        for path, old, new in ((vault.policy, "active", "archived"),
                               (vault.other_policy, "archived", "active")):
            text = path.read_text(encoding="utf-8")
            text = text.replace(f"status: {old}", f"status: {new}", 1)
            path.write_text(text.replace(f"state: {old}", f"state: {new}", 1), encoding="utf-8")
        with quiet():
            self.assertEqual(REBUILD.freshen_many([POLICY_UID, OTHER_POLICY_UID], root), 0)
        batch = json.dumps(row(), sort_keys=True)
        self.assertIsNone(row().get(CLOSURE_REVIEW_KEY), "the batch's pass read a stale policy")
        with quiet():
            self.assertEqual(REBUILD.rebuild_index(root, True), 0)
        self.assertEqual(batch, json.dumps(row(), sort_keys=True))


class TheSymlinkStatusIsTheScansOwn(unittest.TestCase):
    """(D): a directory's status is asked once per scan and never carried to the next."""

    def test_a_root_that_becomes_a_symlink_is_seen_by_the_next_scan(self):
        fixture = CarrierSet(self)
        fixture.capsules.unlink()
        shutil.copytree(fixture.elsewhere, fixture.capsules)
        first = {r.uid for r in pruning_contract.check_pruning_vault(fixture.root)}
        self.assertIn(LINKED, first, "fixture premise: a real vault/capsules is scanned")
        shutil.rmtree(fixture.capsules)
        fixture.capsules.symlink_to(fixture.elsewhere, target_is_directory=True)
        second = {r.uid for r in pruning_contract.check_pruning_vault(fixture.root)}
        self.assertNotIn(LINKED, second, "a directory's status outlived the scan that asked")


class TheSavingIsReal(unittest.TestCase):
    """Each fix is in: removing one turns its test red. The premise of each is that the scan with
    the fixes out repeats the work, so the count below compares something."""

    def setUp(self):
        self.fixture = CarrierSet(self)
        self.root = self.fixture.root
        pruning_contract._STRICT_MEMO.clear()
        self.addCleanup(pruning_contract._STRICT_MEMO.clear)

    def count_parses(self) -> Counter:
        texts: Counter = Counter()
        real = pruning_contract._parse_frontmatter_uncached

        def counting(text):
            texts[text] += 1
            return real(text)

        with mock.patch.object(pruning_contract, "_parse_frontmatter_uncached", counting):
            pruning_contract.check_pruning_vault(self.root)
        return texts

    def test_each_frontmatter_text_is_parsed_once(self):
        with fixes_off():
            before = self.count_parses()
        self.assertGreater(max(before.values()), 1, "fixture premise: the old scan re-parses")
        pruning_contract._STRICT_MEMO.clear()
        after = self.count_parses()
        self.assertEqual(set(after), set(before))
        self.assertEqual(max(after.values()), 1, "a frontmatter text was parsed twice in one scan")

    def count_policy_computations(self, scan) -> int:
        calls = []
        real = pruning_contract.active_policy_candidates

        def counting(records):
            calls.append(1)
            return real(records)

        with mock.patch.object(pruning_contract, "active_policy_candidates", counting):
            scan()
        return len(calls)

    def test_the_policy_candidates_are_computed_once_per_scan(self):
        records = union(self.root)
        scans = (lambda: pruning_contract.check_pruning_vault(self.root, current_records=records),
                 lambda: pruning_contract.check_pruning_records(self.root, records, self.fixture.uids()))
        for scan in scans:
            with fixes_off():
                self.assertGreater(self.count_policy_computations(scan), 2,
                                   "fixture premise: the old scan computes them per carrier")
            self.assertEqual(self.count_policy_computations(scan), 1)

    def test_the_walk_asks_each_directory_once(self):
        """The walk's check runs once per eligible file (10,004 on Argo), so that is where (D)
        lands. The per-carrier path checks still ask their own few components uncached: a few
        hundred `lstat`s on Argo, not worth threading the memo through three more signatures."""
        asked: Counter = Counter()
        walking: list = []
        real_is_symlink = Path.is_symlink

        def counting(path):
            if walking and walking[-1]:
                asked[path] += 1
            return real_is_symlink(path)

        def run():
            installed = pruning_contract._has_symlink_component   # fixes_off's, when it is on

            def check(path, vault_root, seen_dirs=None):
                walking.append(seen_dirs is not None)   # the walk passes its scan's memo
                try:
                    return installed(path, vault_root, seen_dirs)
                finally:
                    walking.pop()

            asked.clear()
            with mock.patch.object(pruning_contract, "_has_symlink_component", check), \
                    mock.patch.object(Path, "is_symlink", counting):
                pruning_contract.check_pruning_vault(self.root)
            return {path: n for path, n in asked.items() if path.is_dir()}

        with fixes_off():
            self.assertGreater(max(run().values()), 1, "fixture premise: the old walk re-asks")
        self.assertEqual(max(run().values()), 1, "the walk asked a directory twice in one scan")


if __name__ == "__main__":
    unittest.main(verbosity=2)
