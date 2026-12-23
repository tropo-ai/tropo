#!/usr/bin/env python3
"""v1.106 item 4 (task f015dc3a3e55, Argus A228's ruling evt_b51c083be28ac6fe_00004134): the release-board type, its
template and its page skeleton stay out of the download, and a Studio that already has them keeps them.

Two halves, and each fails without the other:

  1. The ship manifest rules the three paths DENY, so no new box carries them.
  2. lib/package_state_exclusions lists the same three, so an upgrade neither replaces nor deletes them. An update deletes
     what the new image no longer lists, so the DENY rows alone would remove an owner's edited copies.

The built box is proven in test_candidate_builder_parity.py, which builds a real one. A box view rendered from the source
Studio (the Map's --box mode) leaves the same three out.

WHAT TURNS EACH CLASS RED:
  BoxViewOfTheSourceStudio  -> --box stops filtering, or its staleness check stops passing box mode on.
  ManifestRulesTheSetOut    -> drop a DENY row from the manifest (the control shows each path then ships, once the board
                               command's own scope is off the record too: that scope is a second guard, tested alone).
  ExclusionListHoldsTheSet  -> drop a path from WITHDRAWN_REASONS.
  UpgradeKeepsLegacyCopies  -> drop a path from WITHDRAWN_REASONS (the control does it with a patch and sees the delete).

    python3 -B vault/tools/tests/test_release_board_stays_out_f015dc3a3e55.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import ship_verdict as sv  # noqa: E402

MANIFEST = ROOT / "vault" / "files" / "b2e7d4a9.md"

#: The three files an earlier box shipped and no box carries now.
WITHDRAWN = (
    "vault/capsules/argo-os-release-board.capsule.md",
    "vault/capsules/templates/release-board.template.md",
    "vault/templates/release-board.page.html",
)
#: Release-board material that is product and still ships.
KEPT = (
    "boards/_formats/release-board.html",
    "vault/files/release-board-the-shipped-definition-f015aeba18cf.md",
    "vault/tools/lib/release_board_refresh.py",
    "vault/skills/tropo-regenerate-board.md",
)
#: The command that draws the page, its library and its test (f0154c62203d): Studio only, and never in any box.
STUDIO_ONLY = (
    "vault/tools/tropo-release-board.py",
    "vault/tools/lib/release_board.py",
    "vault/tools/tests/test_release_board_f0154c62203d.py",
)
#: The refresh skill was already kept out, by its record's own scope. It stays that way.
ALREADY_OUT = "vault/skills/tropo-refresh-release-board.md"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


psx = _load("psx_release_board", TOOLS / "lib" / "package_state_exclusions.py")


def _applier():
    return _load("tropo_apply_image_release_board", TOOLS / "tropo-apply-image.py")


class ManifestRulesTheSetOut(unittest.TestCase):
    """The ship manifest, read the way the build reads it. Runs in the source Studio only: the manifest does not ship."""

    @classmethod
    def setUpClass(cls):
        if not MANIFEST.is_file():
            raise unittest.SkipTest("the ship manifest (vault/files/b2e7d4a9.md) is not in this tree, so this is not the "
                                    "source Studio")
        cls.resolver = sv.build_resolver(str(ROOT))

    def test_premise_the_files_are_in_the_source_studio(self):
        missing = [rel for rel in WITHDRAWN + KEPT + (ALREADY_OUT,) if not (ROOT / rel).is_file()]
        self.assertEqual([], missing, "a path under test is not in the source: the verdicts below would be about nothing")

    def test_each_of_the_three_is_denied_by_its_own_file_row(self):
        for rel in WITHDRAWN:
            with self.subTest(path=rel):
                decision = self.resolver.resolve(rel)
                self.assertEqual((sv.DENY, "file"), (decision.verdict, decision.grain), repr(decision))

    def test_the_command_that_draws_the_page_is_denied_by_its_own_file_rows(self):
        self.assertEqual([], [rel for rel in STUDIO_ONLY if not (ROOT / rel).is_file()], "premise: they are in the source")
        for rel in STUDIO_ONLY:
            with self.subTest(path=rel):
                decision = self.resolver.resolve(rel)
                self.assertEqual((sv.DENY, "file"), (decision.verdict, decision.grain), repr(decision))
                self.assertFalse(psx.is_studio_state(rel), "no box carried it, so there is no copy to protect")
        self.assertIn("\nextraction_scope: argo-reference\n", (ROOT / STUDIO_ONLY[0]).read_text(encoding="utf-8"))

    def _without_the_rows(self, *tool_scope):
        """The resolver with every row under test removed. The board command's own index record is replaced by
        `tool_scope`, so the answer never depends on whether this checkout's index has seen the command."""
        artifacts, scoped = [], []
        for name in ("00-index.jsonl", "00-archive-index.jsonl"):
            index = ROOT / "vault" / name
            if index.is_file():
                more_artifacts, more_scoped = sv.load_index_rows(index)
                artifacts += more_artifacts
                scoped += more_scoped
        rows = sv.load_root_manifest(ROOT)
        denied = WITHDRAWN + STUDIO_ONLY
        without = [row for row in rows if row[0] not in denied]
        self.assertEqual(len(denied), len(rows) - len(without), "the manifest must hold each row exactly once")
        scoped = [row for row in scoped if row.get("path") != STUDIO_ONLY[0]]
        scoped += [{"path": STUDIO_ONLY[0], "extraction_scope": scope} for scope in tool_scope]
        return sv.ShipVerdictResolver.from_sources(artifacts, without, scoped)

    def test_control_without_its_row_each_of_the_three_ships(self):
        """Folder rules admit each path, so with no scope on record the rows are what keeps it out."""
        resolver = self._without_the_rows()
        for rel in WITHDRAWN + STUDIO_ONLY:
            with self.subTest(path=rel):
                self.assertEqual(sv.SHIP_AS_IS, resolver.resolve(rel).verdict)

    def test_the_command_is_also_denied_by_its_own_scope(self):
        """The second guard: once the index holds the command's record, its scope denies it without the row."""
        decision = self._without_the_rows("argo-reference").resolve(STUDIO_ONLY[0])
        self.assertEqual((sv.DENY, "folder"), (decision.verdict, decision.grain), repr(decision))

    def test_the_rest_of_the_release_board_material_still_ships(self):
        for rel in KEPT:
            with self.subTest(path=rel):
                self.assertEqual(sv.SHIP_AS_IS, self.resolver.resolve(rel).verdict)

    def test_the_refresh_skill_is_still_out(self):
        self.assertEqual(sv.DENY, self.resolver.resolve(ALREADY_OUT).verdict)


class BoxViewOfTheSourceStudio(unittest.TestCase):
    """The Map's --box mode over a Studio that still has the files must show what a box would."""

    @classmethod
    def setUpClass(cls):
        if not MANIFEST.is_file():
            raise unittest.SkipTest("not the source Studio")
        tests = str(TOOLS / "tests")
        if tests not in sys.path:
            sys.path.insert(0, tests)
        import test_v195_spine_a_render as spine  # its fixture: the Map's real inputs, copied to a temp Studio

        cls.spine = spine
        cls._tmp = tempfile.TemporaryDirectory(prefix="release-board-map-")
        cls.studio = spine.make_studio(Path(cls._tmp.name), with_derived=True)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_a_box_view_neither_lists_the_type_nor_goes_stale_against_itself(self):
        self.assertTrue((self.studio / WITHDRAWN[0]).is_file(), "premise: the fixture Studio has the type")
        boxed = self.spine.render_of(self.studio, "--box")
        self.assertIn("tropo-release.capsule.md", boxed, "premise: the box view lists capsules")
        self.assertNotIn("release-board.capsule.md", boxed)
        checked = self.spine.run_tool("--vault-path", str(self.studio), "--box", "--check-stale")
        self.assertEqual(0, checked.returncode, checked.stdout + checked.stderr)

    def test_the_studios_own_view_still_lists_it(self):
        self.assertIn("release-board.capsule.md", self.spine.render_of(self.studio))


class AMissingListRefusesTheBoxView(unittest.TestCase):
    """Without the list the renderer cannot know what a box leaves out. It says so; it never reads it as empty
    (Metis G164's planted mistake I4 on item 4's gate)."""

    def test_box_mode_refuses_and_names_the_missing_list(self):
        renderer = _load("render_map_release_board", TOOLS / "tropo-render-studio-map.py")
        with tempfile.TemporaryDirectory() as empty, mock.patch.object(renderer, "TOOLS_DIR", Path(empty)):
            with self.assertRaises(renderer.RenderInputError) as said:
                renderer.withdrawn_from_box()
        self.assertIn("package_state_exclusions.py", str(said.exception))


class ExclusionListHoldsTheSet(unittest.TestCase):

    def test_each_of_the_three_is_never_replaced_or_deleted(self):
        for rel in WITHDRAWN:
            for spelled in (rel, "./" + rel):
                with self.subTest(path=spelled):
                    self.assertTrue(psx.is_studio_state(spelled))

    def test_each_says_why_in_its_own_words(self):
        for rel in WITHDRAWN:
            with self.subTest(path=rel):
                reason = psx.why_excluded(rel)
                self.assertIn("no longer in the download", reason)
                self.assertIn("never replaces or deletes", reason)

    def test_the_rest_of_the_release_board_material_still_updates(self):
        for rel in KEPT:
            with self.subTest(path=rel):
                self.assertFalse(psx.is_studio_state(rel))


SHIPPED_BEFORE = {rel: f"as shipped: {rel}\n" for rel in WITHDRAWN}
RETIRED_OS_FILE = "vault/tools/retired-tool.py"


def _manifest(path: Path, files: dict, version: str) -> Path:
    payload = {"schema": "tropo.image-manifest/v1", "version": version, "file_count": len(files),
               "files": {rel: {"sha256": hashlib.sha256(text.encode()).hexdigest(), "bytes": len(text.encode())}
                         for rel, text in files.items()}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")
    return path


def _write(base: Path, files: dict) -> None:
    for rel, text in files.items():
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_bytes(text.encode("utf-8"))


def _studio_and_image(root: Path, holds=WITHDRAWN, edited=WITHDRAWN, image_extra=None):
    """An installed Studio whose box listed the three, and a newer image that does not. `holds` is what is still on disk
    (a partial legacy install), `edited` what the owner changed."""
    studio, image = root / "studio", root / "image"
    on_disk = {rel: SHIPPED_BEFORE[rel] + ("the owner's own change\n" if rel in edited else "") for rel in holds}
    on_disk.update({"vault/tools/tool.py": "x = 0\n", RETIRED_OS_FILE: "old\n"})
    _write(studio, on_disk)
    image_files = dict({"vault/tools/tool.py": "x = 1\n"}, **(image_extra or {}))
    _write(image, image_files)
    _manifest(image / "tropo-image-manifest.json", image_files, "9.9.0")
    prior = _manifest(root / "prior-manifest.json",
                      dict(SHIPPED_BEFORE, **{"vault/tools/tool.py": "x = 0\n", RETIRED_OS_FILE: "old\n"}), "9.8.0")
    return studio, image, prior


def _bytes(studio: Path) -> dict:
    return {rel: (studio / rel).read_bytes() if (studio / rel).is_file() else None for rel in WITHDRAWN}


class UpgradeKeepsLegacyCopies(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="release-board-upgrade-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()

    def test_edited_and_unedited_copies_survive_two_upgrades_unchanged(self):
        applier = _applier()
        studio, image, prior = _studio_and_image(self.root, edited=WITHDRAWN[1:])
        before = _bytes(studio)
        plan = applier.plan(image_dir=image, studio_dir=studio, prior_manifest=prior)
        self.assertEqual("full", plan["mode"])
        self.assertIn(RETIRED_OS_FILE, plan["delete"], "premise: this plan does delete what a box stopped listing")
        for rel in WITHDRAWN:
            self.assertNotIn(rel, plan["delete"])
            self.assertNotIn(rel, plan["replace"])
        self.assertEqual("success", applier.apply(image_dir=image, studio_dir=studio, prior_manifest=prior)["outcome"])
        self.assertEqual(before, _bytes(studio))
        self.assertFalse((studio / RETIRED_OS_FILE).exists(), "premise: the upgrade itself ran")
        # The second upgrade reads the manifest the first one installed.
        self.assertEqual("success", applier.apply(image_dir=image, studio_dir=studio)["outcome"])
        self.assertEqual(before, _bytes(studio))

    def test_a_partial_legacy_install_gets_nothing_back(self):
        applier = _applier()
        studio, image, prior = _studio_and_image(self.root, holds=WITHDRAWN[:1], edited=())
        before = _bytes(studio)
        self.assertEqual([None, None], [before[rel] for rel in WITHDRAWN[1:]], "premise: two are absent")
        self.assertEqual("success", applier.apply(image_dir=image, studio_dir=studio, prior_manifest=prior)["outcome"])
        self.assertEqual(before, _bytes(studio))

    def test_an_image_that_still_carried_them_writes_none(self):
        applier = _applier()
        studio, image, prior = _studio_and_image(self.root, holds=(), edited=(),
                                                 image_extra={rel: "newer\n" for rel in WITHDRAWN})
        self.assertEqual("success", applier.apply(image_dir=image, studio_dir=studio, prior_manifest=prior)["outcome"])
        self.assertEqual(dict.fromkeys(WITHDRAWN), _bytes(studio))

    def test_control_without_the_list_the_upgrade_deletes_an_edited_copy(self):
        applier = _applier()
        exclusions = applier.package_state_exclusions
        real = exclusions.is_studio_state

        def without_the_three(path):
            return False if exclusions._normalise(path) in WITHDRAWN else real(path)

        studio, image, prior = _studio_and_image(self.root)
        with mock.patch.object(exclusions, "is_studio_state", without_the_three):
            applier.apply(image_dir=image, studio_dir=studio, prior_manifest=prior)
        self.assertEqual(dict.fromkeys(WITHDRAWN), _bytes(studio))


if __name__ == "__main__":
    unittest.main(verbosity=2)
