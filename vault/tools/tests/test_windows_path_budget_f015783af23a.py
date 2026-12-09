#!/usr/bin/env python3
"""Windows path budget (task f015783af23a): the release zip and every rebuild.

Windows' built-in Extract All refused the release zip because paths under
00-tropo-nav ran past 260 UTF-16 units once the destination folder was
prepended. Leaving entries out of the zip is not enough: one rebuild on the
unpacked box regenerates them from record titles, and a customer's own titles
do the same. So the budget lives in two places, both read from
lib/windows_paths.py:

  * the navigation generator sizes every path it writes to the whole-path
    budget (not only per name);
  * the release candidate phase refuses a box holding any path over the limit
    under a declared destination, naming every such path.

The required control: two nested projects and a note, every name
inside the per-name cap, then the rebuild's navigation pass; the resulting
path fits and its link reaches the record.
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

from lib import build_guards  # noqa: E402
from lib import release_gates  # noqa: E402
from lib import windows_paths  # noqa: E402

REHYDRATE_PATH = TOOLS / "tropo-rehydrate.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


REHYDRATE = _load("tropo_rehydrate_windows_budget", REHYDRATE_PATH)
BUDGET = windows_paths.studio_relative_budget()

# The regeneration control: components of 110 and 107 units, each
# inside the per-name cap, made a 284-unit Studio-relative path.
PROJECT_ONE = ("Planning the regional volunteer coordination programme for the spring "
               "community festival and its follow-up events")
PROJECT_TWO = ("Logistics workstream for vendors, permits, accessibility arrangements "
               "and the shuttle schedule for the main day")
NOTE = "Shuttle timetable draft v2"


class _Studio(unittest.TestCase):
    """A synthetic Studio with an index and project tree, as the rebuild leaves them."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="win-budget-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / ".tropo").mkdir()
        (self.root / ".tropo" / "boot-config.md").write_text("# boot\n", encoding="utf-8")
        (self.root / "vault" / "files").mkdir(parents=True)
        self.rows: list[dict] = []

    def record(self, uid: str, title: str, *, kind: str = "note", parents=(), state="active"):
        (self.root / "vault" / "files" / f"{uid}.md").write_text(
            f"---\nuid: '{uid}'\ntitle: \"{title}\"\n---\n# {title}\n", encoding="utf-8")
        self.rows.append({"uid": uid, "title": title, "type": kind, "state": state,
                          "member_of": list(parents), "subsystem_hub": []})

    def rehydrate(self) -> subprocess.CompletedProcess:
        """The navigation pass exactly as tropo-rebuild-vault.py runs it."""
        vault = self.root / "vault"
        (vault / "00-index.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in self.rows), encoding="utf-8")
        (vault / "00-project-tree.jsonl").write_text(
            "".join(json.dumps({"uid": r["uid"]}) + "\n"
                    for r in self.rows if r["type"] == "project"), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        done = subprocess.run(
            [sys.executable, str(REHYDRATE_PATH), "00-tropo-nav", "--vault-path", str(self.root)],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def nav_entries(self):
        return [(rel, is_dir) for rel, is_dir in windows_paths.tree_entries(self.root)
                if rel.startswith("00-tropo-nav/")]

    def assert_fits(self):
        entries = self.nav_entries()
        self.assertTrue(entries)
        over = [(windows_paths.utf16_units(rel), rel) for rel, _d in entries
                if windows_paths.utf16_units(rel) > BUDGET]
        self.assertEqual(over, [], "navigation paths over the %d-unit Studio budget" % BUDGET)
        self.assertEqual(windows_paths.path_problems(entries, replaced=build_guards.replaced_on_upgrade), [])
        for rel, _d in entries:
            for part in rel.split("/"):
                self.assertLessEqual(len(part.encode("utf-8")), REHYDRATE.NAV_COMPONENT_MAX_BYTES)

    def leaves(self, uid: str, tree: str = "00-tropo-all"):
        return sorted((self.root / "00-tropo-nav" / tree).rglob(f"{uid} — *.md"))


class RequiredControl(_Studio):
    def test_two_nested_projects_and_a_note_fit_and_the_link_works(self):
        self.record("aaaa1111bbbb", PROJECT_ONE, kind="project")
        self.record("cccc2222dddd", PROJECT_TWO, kind="project", parents=["aaaa1111bbbb"])
        self.record("eeee3333ffff", NOTE, parents=["cccc2222dddd"])
        # Every name is inside the per-name cap; only the whole path was ever long.
        for title in (PROJECT_ONE, PROJECT_TWO, NOTE):
            self.assertLess(len(title.encode("utf-8")), REHYDRATE.NAV_COMPONENT_MAX_BYTES)
        natural = windows_paths.utf16_units(
            "00-tropo-nav/00-tropo-all/%s/%s/eeee3333ffff — %s.md" % (PROJECT_ONE, PROJECT_TWO, NOTE))
        self.assertGreater(natural, BUDGET)

        self.rehydrate()

        self.assert_fits()
        leaves = self.leaves("eeee3333ffff")
        self.assertEqual(len(leaves), 1)
        leaf = leaves[0]
        self.assertTrue(os.path.samefile(leaf, self.root / "vault" / "files" / "eeee3333ffff.md"))
        self.assertIn("Shuttle timetable", leaf.read_text(encoding="utf-8"))
        # Nested where the projects are, under readable names.
        rel = leaf.relative_to(self.root / "00-tropo-nav" / "00-tropo-all")
        self.assertEqual(len(rel.parts), 3)
        self.assertTrue(rel.parts[0].startswith("Planning the regional"))
        self.assertTrue(rel.parts[1].startswith("Logistics workstream"))
        # Each project folder holds its own anchor record.
        self.assertEqual(len(list((leaf.parent.parent).glob("aaaa1111bbbb — *.md"))), 1)
        self.assertEqual(len(list(leaf.parent.glob("cccc2222dddd — *.md"))), 1)


class GeneratorBudget(_Studio):
    def test_short_names_are_left_alone(self):
        self.record("aaaa0000aaaa", "Hello Tropo", kind="project")
        self.record("bbbb0000bbbb", "Event plan", kind="project", parents=["aaaa0000aaaa"])
        self.record("cccc0000cccc", "Guest list", parents=["bbbb0000bbbb"])
        self.rehydrate()
        self.assertTrue((self.root / "00-tropo-nav" / "00-tropo-all" / "Hello Tropo" / "Event plan"
                         / "cccc0000cccc — Guest list.md").is_file())

    def test_seven_levels_of_long_titles_still_fit_and_link(self):
        parent = None
        for depth in range(7):
            uid = "%012x" % (0xabc000000000 + depth)
            self.record(uid, "Level %d project with a long descriptive working title for the team" % depth,
                        kind="project", parents=[parent] if parent else [])
            parent = uid
        self.record("dddd4444eeee", "A note at the bottom of a deep tree " * 4, parents=[parent])
        self.rehydrate()
        self.assert_fits()
        leaves = self.leaves("dddd4444eeee")
        self.assertEqual(len(leaves), 1)
        self.assertTrue(os.path.samefile(leaves[0], self.root / "vault" / "files" / "dddd4444eeee.md"))

    def test_project_under_two_parents_fits_under_both(self):
        self.record("aaaa5555aaaa", "Short", kind="project")
        self.record("bbbb5555bbbb", PROJECT_ONE, kind="project")
        self.record("cccc5555cccc", PROJECT_TWO, kind="project", parents=["aaaa5555aaaa", "bbbb5555bbbb"])
        self.record("dddd5555dddd", NOTE, parents=["cccc5555cccc"])
        self.rehydrate()
        self.assert_fits()
        self.assertEqual(len(self.leaves("dddd5555dddd")), 2)

    def test_the_same_project_has_the_same_name_in_every_view(self):
        self.record("aaaa1111bbbb", PROJECT_ONE, kind="project")
        self.record("cccc2222dddd", PROJECT_TWO, kind="project", parents=["aaaa1111bbbb"])
        self.record("eeee3333ffff", NOTE, parents=["cccc2222dddd"])
        self.rehydrate()
        views = [leaf.relative_to(self.root / "00-tropo-nav" / tree)
                 for tree in ("00-tropo-all", "00-tropo-active")
                 for leaf in self.leaves("eeee3333ffff", tree)]
        self.assertEqual(len(views), 2)
        self.assertEqual(views[0], views[1])

    def test_component_unit_cap_keeps_a_readable_prefix_and_a_digest(self):
        name = REHYDRATE.navigation_component(PROJECT_ONE, identity="aaaa1111bbbb", max_units=40)
        self.assertLessEqual(windows_paths.utf16_units(name), 40)
        self.assertTrue(name.startswith("Planning the"))
        self.assertRegex(name, r" …~[0-9a-f]{8}$")
        self.assertEqual(name, REHYDRATE.navigation_component(
            PROJECT_ONE, identity="aaaa1111bbbb", max_units=40))
        # A name that already fits the unit cap is unchanged.
        self.assertEqual(REHYDRATE.navigation_component("Short", identity="x", max_units=40), "Short")

    def test_units_are_counted_as_windows_counts_them(self):
        # One astral character is one character, four UTF-8 bytes, two UTF-16 units.
        self.assertEqual(windows_paths.utf16_units("\U0001F600"), 2)
        name = REHYDRATE.navigation_component("\U0001F600" * 40, identity="y", max_units=30)
        self.assertLessEqual(windows_paths.utf16_units(name), 30)


class Budget(unittest.TestCase):
    def test_declared_destinations_and_budget(self):
        self.assertEqual(windows_paths.MAX_PATH_UNITS, 260)
        # The tightest destination every entry lands under is the update staging folder.
        self.assertEqual(BUDGET, 259 - windows_paths.utf16_units(windows_paths.UPGRADE_STAGING_PREFIX))
        self.assertIn("\\Downloads\\", windows_paths.FIRST_INSTALL_PREFIX)
        self.assertIn("\\image\\", windows_paths.UPGRADE_STAGING_PREFIX)

    def test_an_archive_path_that_fits_alone_but_not_under_the_destination_is_named(self):
        fits_alone = "00-tropo-nav/" + "a" * (200 - len("00-tropo-nav/"))
        fits = "00-tropo-nav/" + "b" * (BUDGET - len("00-tropo-nav/"))
        self.assertLess(len(fits_alone), 259)
        problems = windows_paths.path_problems([(fits_alone, False), (fits, False)],
                                               replaced=build_guards.replaced_on_upgrade)
        self.assertTrue(problems)
        self.assertTrue(all(p.startswith(fits_alone) for p in problems))
        self.assertTrue(any("upgrade image" in p for p in problems))
        self.assertTrue(any("first install" in p for p in problems))

    def test_directories_leave_room_for_an_8_3_name(self):
        rel = "d" * (259 - 60 - 5)  # fits as a file under the first-install prefix
        self.assertFalse([p for p in windows_paths.path_problems([(rel, False)])
                          if "first install" in p])
        self.assertTrue([p for p in windows_paths.path_problems([(rel, True)])
                         if "first install" in p])

    def test_backup_destination_applies_to_replaced_files_only(self):
        rel = "vault/" + "c" * 165
        replaced = build_guards.replaced_on_upgrade
        self.assertFalse(windows_paths.path_problems([(rel, False)], replaced=lambda p: False))
        self.assertTrue(windows_paths.path_problems([(rel, False)], replaced=replaced))
        nav = "00-tropo-nav/" + "c" * 158
        self.assertFalse(replaced(nav))
        self.assertFalse(windows_paths.path_problems([(nav, False)], replaced=replaced))


def _load_preflight():
    return _load("release_preflight_windows_budget", TOOLS / "tropo-release-preflight.py")


class BuildGate(unittest.TestCase):
    GATE = "build-windows-path-budget"

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="win-gate-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.box = self.tmp / "box"
        (self.box / "vault" / "files").mkdir(parents=True)
        (self.box / "vault" / "files" / "a.md").write_text("x\n")

    def test_clean_box_passes_and_a_planted_long_path_is_named(self):
        self.assertEqual(build_guards.windows_path_problems(self.box), [])
        deep = self.box / "00-tropo-nav" / "00-tropo-all" / ("p" * 120)
        deep.mkdir(parents=True)
        planted = deep / ("n" * 60 + ".md")
        planted.write_text("x\n")
        problems = build_guards.windows_path_problems(self.box)
        self.assertTrue(problems)
        self.assertTrue(any(p.startswith("00-tropo-nav/00-tropo-all/%s/%s" % ("p" * 120, "n" * 60))
                            for p in problems), problems)

    def test_gate_is_registered_at_candidate_and_refuses_the_planted_path(self):
        preflight = _load_preflight()
        registry = preflight.build_registry()
        self.assertIn(self.GATE, [g.gate_id for g in registry.gates_for_phase("candidate")])
        self.assertNotIn(self.GATE, [g.gate_id for g in registry.gates_for_phase("lock-static")])
        outcomes = {o.gate_id: o for o in registry.run_phase("candidate", {"extracted_tree": str(self.box)})}
        self.assertEqual(outcomes[self.GATE].verdict, release_gates.VERDICT_PASS)
        planted = self.box / "00-tropo-nav" / ("q" * 200 + ".md")
        planted.parent.mkdir(parents=True)
        planted.write_text("x\n")
        outcomes = {o.gate_id: o for o in registry.run_phase("candidate", {"extracted_tree": str(self.box)})}
        self.assertEqual(outcomes[self.GATE].verdict, release_gates.VERDICT_REFUSED)
        self.assertIn("q" * 200, outcomes[self.GATE].detail)

    def test_build_guards_does_not_import_lib(self):
        source = (TOOLS / "lib" / "build_guards.py").read_text(encoding="utf-8")
        for module in ("build_guards.py", "windows_paths.py"):
            text = (TOOLS / "lib" / module).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(?m)^\s*(from lib\b|import lib\b)", module)
        self.assertIn("windows_paths.py", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
