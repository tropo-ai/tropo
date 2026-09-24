#!/usr/bin/env python3
"""The three things that lived ONLY on the old release path, pinned where they moved to.

Dev-spec f015578a82ba AC3 (argus-a184), built by argus-a189 2026-09-20. The spec's
build order makes this commit 1 of three and says why: *"If this commit is skipped or
partially done, commit 2 destroys the only copies."*

THE THREE WERE IN THREE DIFFERENT STATES, and looked identical from the criterion
(argus-a185's finding, re-measured at the build):

    step_3c_assert_forward_targets          already ported BY COPY to
                                            tropo-release-folder.check_forward_targets
    step_10b_assert_shipped_tests_collect   ported BY DELEGATION — the new program loaded
                                            the OLD file and called the old step, and
                                            that step sits inside the share this spec
                                            deletes. MOVED BY COPY in this commit.
    step_8_write_version                    genuinely unmoved. Now
                                            `tropo-build-release.py --stamp-version`.

EACH HAS A REMOVAL CONTROL, per the spec: take the moved code out of a SCRATCH COPY of
the program and the same planted defect must go unnoticed. If the defect is still caught
with the check removed, something else caught it and the test measures that instead.

Run as a script (the locked command does): `python3 -B vault/tools/tests/test_release_moved_checks.py -v`.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
FOLDER_SRC = TOOLS / "tropo-release-folder.py"
BUILDER_SRC = TOOLS / "tropo-build-release.py"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class _Scratch(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="moved-checks-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.box = self.tmp / "box"
        self.box.mkdir()

    def program_without(self, needle: str, replacement: str, name: str):
        """A scratch COPY of the new release program with one piece of moved code taken
        out. Placed beside a copy of `lib/`, and with NO builder beside it."""
        home = self.tmp / name / "vault" / "tools"
        home.mkdir(parents=True)
        shutil.copytree(TOOLS / "lib", home / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        source = FOLDER_SRC.read_text(encoding="utf-8")
        self.assertEqual(source.count(needle), 1,
                         f"the moved code changed shape; re-aim this control: {needle!r}")
        (home / "tropo-release-folder.py").write_text(source.replace(needle, replacement),
                                                      encoding="utf-8")
        return load(home / "tropo-release-folder.py", f"moved_checks_{name}")


# --------------------------------------------------------------------------- #
# 1 — every shipped shim's target ships  (was step_3c_assert_forward_targets)
# --------------------------------------------------------------------------- #
class ForwardTargetsShip(_Scratch):
    DEAD = "0123abcd"

    def plant_dead_forwarder(self) -> None:
        # Under lib/, where every real forwarder lives and the original step never looked.
        write(self.box, ".tropo/scripts/lib/shim.py",
              f"TARGET = 'vault/tools/{self.DEAD}.py'\n")
        (self.box / "vault" / "tools").mkdir(parents=True)

    def test_a_shim_whose_target_does_not_ship_is_caught(self) -> None:
        folder = load(FOLDER_SRC, "moved_checks_folder_fwd")
        self.plant_dead_forwarder()
        with self.assertRaises(folder.Stop) as caught:
            folder.check_forward_targets(self.box)
        self.assertEqual(caught.exception.check, "forward-targets-ship")
        self.assertIn(self.DEAD, caught.exception.cure)

    def test_a_shim_whose_target_ships_passes_and_says_how_many_it_checked(self) -> None:
        folder = load(FOLDER_SRC, "moved_checks_folder_fwd_ok")
        self.plant_dead_forwarder()
        write(self.box, f"vault/tools/{self.DEAD}.py", "# the target\n")
        self.assertIn("1 shim", folder.check_forward_targets(self.box))

    def test_THE_CONTROL_with_the_moved_check_removed_the_dead_forwarder_ships(self) -> None:
        blind = self.program_without(
            '            if not (tools / f"{uid}.py").is_file():\n',
            '            if False:\n', "no_forward_check")
        self.plant_dead_forwarder()
        self.assertIn("0 dead", blind.check_forward_targets(self.box),
                      "control failed: the dead forwarder was caught with the check removed")


# --------------------------------------------------------------------------- #
# 2 — shipped tests collect IN the box  (was step_10b_assert_shipped_tests_collect)
# --------------------------------------------------------------------------- #
MISSING = "a_dependency_that_does_not_ship_a189"
PLANTED = f"import {MISSING}  # noqa\n\n\ndef test_x():\n    assert True\n"


def pytest_available() -> bool:
    return subprocess.run([sys.executable, "-m", "pytest", "--version"],
                          capture_output=True).returncode == 0


@unittest.skipUnless(pytest_available(), "pytest is not importable here; the check itself "
                     "would answer could-not-run, and that verdict has its own test")
class ShippedTestsCollectInTheBox(_Scratch):

    def plant_uncollectable_module(self) -> None:
        write(self.box, "vault/tools/tests/test_planted.py", PLANTED)

    def test_a_shipped_module_that_cannot_import_in_the_box_is_caught_by_name(self) -> None:
        folder = load(FOLDER_SRC, "moved_checks_folder_collect")
        self.plant_uncollectable_module()
        with self.assertRaises(folder.Stop) as caught:
            folder.check_shipped_tests_collect(self.box)
        self.assertEqual(caught.exception.check, "shipped-tests-collect")
        self.assertIn("test_planted.py", caught.exception.file)

    def test_a_collectable_module_passes_and_says_how_many_it_probed(self) -> None:
        folder = load(FOLDER_SRC, "moved_checks_folder_collect_ok")
        write(self.box, "vault/tools/tests/test_fine.py", "def test_x():\n    assert True\n")
        self.assertEqual(folder.check_shipped_tests_collect(self.box),
                         "1 shipped test module(s) collect in-box")

    def test_the_new_program_no_longer_needs_the_old_file_to_run_this_check(self) -> None:
        """THE MOVE ITSELF. Until this commit the check loaded `tropo-build-release.py` by
        path and called the old step. This copy of the program has NO builder beside it."""
        alone = self.program_without("\n\ndef shipped_test_collection_failures(",
                                     "\n\ndef shipped_test_collection_failures(", "alone")
        self.assertFalse((Path(alone.__file__).parent / "tropo-build-release.py").exists())
        self.plant_uncollectable_module()
        with self.assertRaises(alone.Stop):
            alone.check_shipped_tests_collect(self.box)

    def test_a_dependency_satisfied_from_OUTSIDE_the_box_is_still_caught(self) -> None:
        """argus-a166's measured blindness: under the suite harness, PYTHONPATH pointed at
        the maintainer's tree, the missing dependency resolved from there, and the gate
        passed a box that would fail for a customer."""
        folder = load(FOLDER_SRC, "moved_checks_folder_outside")
        self.plant_uncollectable_module()
        outside = self.tmp / "the-maintainers-tree"
        write(outside, f"{MISSING}.py", "# satisfies the import, from outside the box\n")
        saved = os.environ.get("PYTHONPATH")
        os.environ["PYTHONPATH"] = str(outside)
        try:
            with self.assertRaises(folder.Stop):
                folder.check_shipped_tests_collect(self.box)
        finally:
            if saved is None:
                os.environ.pop("PYTHONPATH", None)
            else:
                os.environ["PYTHONPATH"] = saved

    def test_THE_CONTROL_without_the_isolation_the_outside_dependency_hides_the_defect(self) -> None:
        """The colliding state for the test above is 'caught for some other reason'. Take
        the interpreter's -E out and the very same box must pass."""
        leaky = self.program_without('[sys.executable, "-E", "-m", "pytest", "--collect-only"',
                                     '[sys.executable, "-m", "pytest", "--collect-only"',
                                     "no_isolation")
        self.plant_uncollectable_module()
        outside = self.tmp / "the-maintainers-tree"
        write(outside, f"{MISSING}.py", "# satisfies the import, from outside the box\n")
        saved = os.environ.get("PYTHONPATH")
        os.environ["PYTHONPATH"] = str(outside)
        try:
            self.assertIn("collect in-box", leaky.check_shipped_tests_collect(self.box))
        finally:
            if saved is None:
                os.environ.pop("PYTHONPATH", None)
            else:
                os.environ["PYTHONPATH"] = saved

    def test_THE_CONTROL_with_the_moved_check_removed_the_uncollectable_module_ships(self) -> None:
        blind = self.program_without("        if proc.returncode not in (0, 5):\n",
                                     "        if False:\n", "no_collect_check")
        self.plant_uncollectable_module()
        self.assertIn("collect in-box", blind.check_shipped_tests_collect(self.box),
                      "control failed: the module was caught with the check removed")


# --------------------------------------------------------------------------- #
# 3 — the version stamp  (was step_8_write_version, reachable only via the old main)
# --------------------------------------------------------------------------- #
class TheVersionStampLands(_Scratch):
    """A PRE-COMMIT GESTURE in the working tree, never a build step: the new program
    'writes a version nowhere' (argus-a182's ruling) and checks that the commit is stamped."""

    PREVIOUS, RELEASE = "1.99.0", "1.100.0"

    def setUp(self) -> None:
        super().setUp()
        # Starts from the PREVIOUS version on purpose: a tree that already named the
        # release would make "a stamp landed" and "it was already there" look alike.
        write(self.box, ".tropo/version.md", f"v{self.PREVIOUS}\n")
        write(self.box, "CHANGELOG.md",
              f"# Changelog\n\n## [Unreleased]\n\n## [{self.RELEASE}] - 2026-09-20\n\n"
              f"## [{self.PREVIOUS}] - 2026-09-18\n")

    def stamp(self, version: str, builder: Path = BUILDER_SRC) -> subprocess.CompletedProcess:
        """The real CLI, as a subprocess, aimed at the scratch tree through the one seam the
        builder already has for it (`stamp_version_only(studio_root=)`)."""
        code = ("import importlib.util, sys\n"
                f"sys.path.insert(0, {str(TOOLS)!r})\n"
                f"spec = importlib.util.spec_from_file_location('b', {str(builder)!r})\n"
                "b = importlib.util.module_from_spec(spec); sys.modules['b'] = b\n"
                "spec.loader.exec_module(b)\n"
                f"raise SystemExit(b.stamp_version_only(sys.argv[1], studio_root={str(self.box)!r}))\n")
        return subprocess.run([sys.executable, "-B", "-c", code, version],
                              capture_output=True, text=True, timeout=300)

    def version_file(self) -> bytes:
        return (self.box / ".tropo" / "version.md").read_bytes()

    def test_the_stamp_lands_and_is_the_one_line_contract(self) -> None:
        self.assertEqual(self.version_file(), f"v{self.PREVIOUS}\n".encode())
        done = self.stamp(self.RELEASE)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.version_file(), f"v{self.RELEASE}\n".encode())

    def test_the_stamped_tree_satisfies_the_new_programs_own_version_check(self) -> None:
        """The gesture exists to make `check_version_is_stamped` pass. Both readers it can
        satisfy from here (the file, the changelog heading) are asked through that check's
        own code; the third reader, the briefing notes, has its own stamper and tests."""
        folder = load(FOLDER_SRC, "moved_checks_folder_version")
        with self.assertRaises(folder.Stop) as before:
            folder.check_version_is_stamped(self.box, self.RELEASE)
        self.assertEqual(before.exception.check, "version-file-matches-plan")
        self.stamp(self.RELEASE)
        with self.assertRaises(folder.Stop) as after:
            folder.check_version_is_stamped(self.box, self.RELEASE)
        self.assertEqual(after.exception.check, "briefing-names-version",
                         "after the stamp the version and changelog stops must be behind us")

    def test_the_refusal_that_demands_a_stamp_names_the_command_that_makes_one(self) -> None:
        folder = load(FOLDER_SRC, "moved_checks_folder_refusal")
        with self.assertRaises(folder.Stop) as caught:
            folder.check_version_is_stamped(self.box, self.RELEASE)
        self.assertIn(f"tropo-build-release.py --stamp-version {self.RELEASE}",
                      caught.exception.cure)

    def test_a_string_that_is_not_a_version_is_refused_and_nothing_is_written(self) -> None:
        done = self.stamp("one point two")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(self.version_file(), f"v{self.PREVIOUS}\n".encode())

    def test_it_says_when_the_changelog_section_is_missing_and_never_writes_it(self) -> None:
        changelog = self.box / "CHANGELOG.md"
        before = changelog.read_bytes()
        done = self.stamp("1.101.0")
        self.assertIn("has NO '## [1.101.0]' section", done.stdout)
        self.assertEqual(changelog.read_bytes(), before)

    def test_THE_CONTROL_with_the_moved_code_removed_no_stamp_lands(self) -> None:
        source = BUILDER_SRC.read_text(encoding="utf-8")
        needle = "    target.write_text(f'v{bare}\\n', encoding='utf-8')\n"
        self.assertEqual(source.count(needle), 1, "the stamp's write moved; re-aim this control")
        home = self.tmp / "no_stamp" / "vault" / "tools"
        home.mkdir(parents=True)
        # tropo_roots resolves a Studio as the ancestor holding both .tropo/ and vault/,
        # and the builder imports the other half of the `lib` namespace from there.
        shutil.copytree(TOOLS.parents[1] / ".tropo" / "scripts",
                        self.tmp / "no_stamp" / ".tropo" / "scripts",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(TOOLS / "lib", home / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        blind = home / "tropo-build-release.py"
        blind.write_text(source.replace(needle, "    pass\n"), encoding="utf-8")
        done = self.stamp(self.RELEASE, builder=blind)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.version_file(), f"v{self.PREVIOUS}\n".encode(),
                         "control failed: a stamp landed with the moved code removed")


class TheStampGesturesSurviveMain(_Scratch):
    """metis-g142's condition on this spec, 2026-09-20. The spec deletes the builder's old
    `main()`; the inventory carved out the `--stamp-briefing` branch and nothing else, and
    `--stamp-version` was added INSIDE main afterwards. Deleting main as planned would have
    left `stamp_version_only` defined and uncallable while three refusal messages tell a
    refused operator to run it. So both dispatches moved to `stamp_only_dispatch`, which the
    entry point asks BEFORE main.

    Her control, as she wrote it: delete main in a scratch copy and run `--stamp-version`.
    Colliding state: the gesture "works" because main is still there doing the dispatch.
    """

    MAIN = "def main():\n    # Parse args\n"
    GONE = "def main():\n    raise SystemExit('main() is gone: the Tier A share was deleted')\n"
    ENTRY = ("    _stamp_rc = stamp_only_dispatch(sys.argv)\n"
             "    if _stamp_rc is not None:\n"
             "        raise SystemExit(_stamp_rc)\n")

    def scratch_builder(self, *edits) -> Path:
        home = self.tmp / "studio"
        (home / "vault" / "tools").mkdir(parents=True)
        shutil.copytree(TOOLS / "lib", home / "vault" / "tools" / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(TOOLS.parents[1] / ".tropo" / "scripts", home / ".tropo" / "scripts",
                        ignore=shutil.ignore_patterns("__pycache__"))
        write(home, ".tropo/version.md", "v1.99.0\n")
        source = BUILDER_SRC.read_text(encoding="utf-8")
        for needle, replacement in edits:
            self.assertEqual(source.count(needle), 1, f"the builder changed shape; re-aim: {needle!r}")
            source = source.replace(needle, replacement)
        builder = home / "vault" / "tools" / "tropo-build-release.py"
        builder.write_text(source, encoding="utf-8")
        return builder

    def cli(self, builder: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(builder), *args],
                              capture_output=True, text=True, timeout=300)

    def stamped(self) -> bytes:
        return (self.tmp / "studio" / ".tropo" / "version.md").read_bytes()

    def test_the_stamp_still_works_from_the_command_line_with_main_deleted(self) -> None:
        builder = self.scratch_builder((self.MAIN, self.GONE))
        done = self.cli(builder, "--stamp-version", "1.100.0")
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        self.assertEqual(self.stamped(), b"v1.100.0\n")

    def test_without_a_stamp_flag_the_same_scratch_builder_really_has_no_main(self) -> None:
        """The fixture must be able to express the failure: prove main is gone in it."""
        builder = self.scratch_builder((self.MAIN, self.GONE))
        done = self.cli(builder, "--target", "9.9.9")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("main() is gone", done.stderr + done.stdout)

    def test_THE_CONTROL_with_the_dispatch_left_to_main_the_stamp_dies_with_it(self) -> None:
        """The pre-cure wiring: the entry point asks nothing before main. With main gone the
        gesture must FAIL and write nothing — if it still works, something else is
        dispatching it and the test above proves less than it says."""
        builder = self.scratch_builder((self.MAIN, self.GONE), (self.ENTRY, ""))
        done = self.cli(builder, "--stamp-version", "1.100.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.stamped(), b"v1.99.0\n")

    def test_main_no_longer_dispatches_either_stamp_gesture(self) -> None:
        """Two dispatch sites for one gesture is how the next one gets added to the wrong
        one. `--stamp-briefing` is covered here too: its carve-out is no longer needed."""
        import ast
        tree = ast.parse(BUILDER_SRC.read_text(encoding="utf-8"))
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        named = {c.value for c in ast.walk(main) if isinstance(c, ast.Constant)
                 and isinstance(c.value, str) and c.value.startswith("--stamp-")}
        self.assertEqual(named, set())
        dispatch = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                        and n.name == "stamp_only_dispatch")
        flags = {c.value for c in ast.walk(dispatch) if isinstance(c, ast.Constant)
                 and isinstance(c.value, str) and c.value.startswith("--stamp-")}
        self.assertEqual(flags, {"--stamp-briefing", "--stamp-version"})


if __name__ == "__main__":
    unittest.main()
