#!/usr/bin/env python3
"""f0150fa5a708 — the lock-time verifiability check, defaulted by status, marker-aware, name-aware, wired at the lock.

On 2026-09-19, 10 of 13 locked verify commands on f015053eb8c7 named test
classes that did not exist. The check that should have said so existed
(`tropo-check-spec-verifiability.py`, argus-a157) and could not have: it
confirmed the test FILE and never looked at the class the command loads, and
nothing ran it at the lock. Metis G139 ruled the build; argus-a186 built it.

Each arm names the state that would print the same output, and the control
that tells them apart:
  - by-status default: a locked spec gets the lock checks, a done spec the close checks;
  - the v1.12 marker: at lock it exempts a criterion from existence, at close it does not;
  - PHANTOM-NAME: "the file exists" and "the file defines the class" no longer print alike;
  - a `cd` before a dotted selector resolves where the command runs (the false
    finding on f0152aba5a10 AC1 was this);
  - arguments after a non-test script are its CLI, not test names;
  - the lock prints the findings as WARN and proceeds, and a missing checker never blocks.

    python3 -m unittest vault.tools.tests.test_verifiability_at_lock_f0150fa5a708
"""
from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

import yaml

TOOLS = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


CHECK = _load("verifiability_f0150fa5a708", TOOLS / "tropo-check-spec-verifiability.py")
LOCK = _load("tropo_lock_dev_spec_f0150fa5a708", TOOLS / "tropo-lock-dev-spec.py")
MARKER = CHECK.FORM_VERIFIED_MARKER


def _criterion(cid: str, command: str, evidence: str = "run 2026-09-19, green") -> dict:
    return {"id": cid, "behavior": "b",
            "verify": {"method": "automated", "command": command, "evidence": evidence}}


class _Studio(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="verif-lock-")
        self.root = Path(self.tmp.name)
        (self.root / "vault" / "files").mkdir(parents=True)
        tests = self.root / "vault" / "tools" / "tests"
        tests.mkdir(parents=True)
        (tests / "test_real.py").write_text(
            "import unittest\n\nclass Present(unittest.TestCase):\n"
            "    def test_ok(self):\n        pass\n", encoding="utf-8")
        (self.root / "vault" / "tools" / "tropo-cli.py").write_text("print('cli')\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def spec(self, criteria: list, status: str = "locked", uid: str = "f0150000bbbb") -> Path:
        fm = {"uid": uid, "type": "dev-spec", "status": status, "capsule_version": "1.12",
              "committed_substrate": [{"target": "x", "change_class": "NEW", "description": "d"}],
              "acceptance_criteria": criteria}
        path = self.root / "vault" / "files" / f"spec-{uid}.md"
        path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n\n# s\n",
                        encoding="utf-8")
        return path

    def kinds(self, path: Path, at=None, statuses=("locked", "done")) -> list:
        report = CHECK.check_spec(path, self.root, at, statuses)
        return [] if report is None else [(f.criterion, f.kind) for f in report.findings]


class DefaultByStatus(_Studio):

    def test_locked_gets_the_lock_checks_and_done_the_close_checks(self) -> None:
        self.assertEqual(CHECK.phase_for_status("locked"), CHECK.AT_LOCK)
        self.assertEqual(CHECK.phase_for_status("done"), CHECK.AT_CLOSE)

    def test_a_locked_spec_building_its_own_test_is_not_a_phantom(self) -> None:
        """The false-finding generator this default removes: a whole-Studio run
        used to flag a locked spec's own future deliverables."""
        cmd = "python3 -m unittest vault.tools.tests.test_not_built_yet"
        path = self.spec([_criterion("AC1", cmd, f"{MARKER}.")], status="locked")
        self.assertEqual(self.kinds(path), [])
        # Control: the same spec, done. At close there is no exemption.
        path = self.spec([_criterion("AC1", cmd, f"{MARKER}.")], status="done")
        self.assertEqual(self.kinds(path), [("AC1", "PHANTOM-TARGET")])


class MarkerAtLock(_Studio):

    CMD = "python3 -m unittest vault.tools.tests.test_not_built_yet"

    def test_with_the_marker_a_missing_target_is_form_verified(self) -> None:
        path = self.spec([_criterion("AC1", self.CMD, f"{MARKER}.")])
        self.assertEqual(self.kinds(path, CHECK.AT_LOCK), [])

    def test_without_the_marker_it_claims_a_run_so_it_must_exist(self) -> None:
        path = self.spec([_criterion("AC1", self.CMD, "green")])
        self.assertEqual(self.kinds(path, CHECK.AT_LOCK), [("AC1", "PHANTOM-TARGET")])

    def test_a_spec_authored_before_v112_keeps_the_original_lock_rule(self) -> None:
        """The rule applies to criteria authored at v1.12+ (capsule Rule 5); an
        older spec had no marker to write, and at lock its unbuilt targets are the
        normal state (argus-a157's design, pinned by test_spec_verifiability_v192)."""
        path = self.spec([_criterion("AC1", self.CMD, "green")])
        text = path.read_text().replace("capsule_version: '1.12'", "capsule_version: '1.11'")
        path.write_text(text)
        self.assertIn("'1.11'", text)
        self.assertEqual(self.kinds(path, CHECK.AT_LOCK), [])
        self.assertEqual(self.kinds(path, CHECK.AT_CLOSE), [("AC1", "PHANTOM-TARGET")])


class PhantomName(_Studio):

    def test_a_class_the_file_does_not_define_is_named(self) -> None:
        path = self.spec([
            _criterion("AC1", "python3 -B vault/tools/tests/test_real.py Missing -v"),
            _criterion("AC2", "python3 -m unittest vault.tools.tests.test_real.AlsoMissing"),
        ])
        self.assertEqual(sorted(self.kinds(path, CHECK.AT_CLOSE)),
                         [("AC1", "PHANTOM-NAME"), ("AC2", "PHANTOM-NAME")])

    def test_the_colliding_state_a_class_that_exists_is_not(self) -> None:
        """"The file exists" printed the same as "the file defines the class"; this is the pair."""
        path = self.spec([
            _criterion("AC1", "python3 -B vault/tools/tests/test_real.py Present -v"),
            _criterion("AC2", "python3 -m unittest vault.tools.tests.test_real.Present.test_ok"),
        ])
        self.assertEqual(self.kinds(path, CHECK.AT_CLOSE), [])

    def test_arguments_to_a_non_test_script_are_its_cli(self) -> None:
        path = self.spec([_criterion("AC1", "python3 vault/tools/tropo-cli.py Retire HEAD --uid x")])
        self.assertEqual(self.kinds(path, CHECK.AT_CLOSE), [])


class GitPathspecsAreNotFiles(_Studio):
    """Seen on the world at the first real lock after the wiring (metis-g139,
    list spec f0152f241971 AC9): a path handed to git is a pathspec, not a file
    the command needs."""

    def test_a_pathspec_given_to_git_is_not_a_phantom(self) -> None:
        path = self.spec([_criterion(
            "AC1", "git check-attr merge -- vault/lists/example.jsonl")])
        self.assertEqual(self.kinds(path, CHECK.AT_LOCK), [])

    def test_control_a_missing_file_after_the_git_segment_is_still_named(self) -> None:
        path = self.spec([_criterion(
            "AC1", "git check-attr merge -- vault/lists/example.jsonl && "
                   "python3 vault/tools/tests/test_gone.py")])
        self.assertEqual(self.kinds(path, CHECK.AT_LOCK), [("AC1", "PHANTOM-TARGET")])


class RedirectTargetsAreWritten(_Studio):
    """Found by checking A157's baseline entries by hand (f5790777 AC4): a file
    the command writes cannot be expected to exist before it runs."""

    #: Relative, so it resolves inside the throwaway Studio and cannot exist.
    #: The first version used /tmp/after.txt, which happened to exist on the
    #: author's machine (left from 2026-09-15): the control stayed green because
    #: the path RESOLVED, not because the redirect was skipped. Two states, one
    #: output, caught only because the control was run.
    OUT = "results/written-by-the-command.txt"

    def test_an_output_redirect_is_not_a_phantom(self) -> None:
        self.assertFalse((self.root / self.OUT).exists())
        path = self.spec([_criterion(
            "AC1", f"python3 vault/tools/tropo-cli.py > {self.OUT} 2>&1")])
        self.assertEqual(self.kinds(path, CHECK.AT_CLOSE), [])

    def test_control_the_file_it_reads_is_still_checked(self) -> None:
        path = self.spec([_criterion(
            "AC1", f"python3 vault/tools/tropo-cli.py > {self.OUT} 2>&1; "
                   "python3 vault/tools/tests/test_gone.py")])
        self.assertEqual(self.kinds(path, CHECK.AT_CLOSE), [("AC1", "PHANTOM-TARGET")])

    def test_an_absolute_path_is_the_machines_not_the_studios(self) -> None:
        """Same verdict on every machine: a path outside the Studio is not checked,
        whether or not this machine happens to have it."""
        missing = f"/nonexistent-{self.root.name}/script.py"
        path = self.spec([_criterion("AC1", f"python3 {missing}")])
        self.assertEqual(self.kinds(path, CHECK.AT_CLOSE), [])


class CdBeforeADottedSelector(_Studio):

    def test_the_module_resolves_where_the_command_runs(self) -> None:
        path = self.spec([_criterion(
            "AC1", "cd vault/tools && python3 -m unittest tests.test_real")])
        self.assertEqual(self.kinds(path, CHECK.AT_CLOSE), [])

    def test_control_a_missing_module_under_the_cd_is_still_named(self) -> None:
        path = self.spec([_criterion(
            "AC1", "cd vault/tools && python3 -m unittest tests.test_gone")])
        self.assertEqual(self.kinds(path, CHECK.AT_CLOSE), [("AC1", "PHANTOM-TARGET")])


class WiredAtTheLock(_Studio):

    def test_the_lock_prints_findings_on_a_draft_and_proceeds(self) -> None:
        path = self.spec([_criterion(
            "AC1", "python3 -B vault/tools/tests/test_real.py Missing -v")], status="draft")
        with redirect_stderr(io.StringIO()):
            lines = LOCK.warn_what_verifiability_will_say(path, self.root)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("PHANTOM-NAME", lines[0])
        self.assertIn("locking anyway", lines[0])

    def test_a_clean_draft_prints_nothing(self) -> None:
        path = self.spec([_criterion(
            "AC1", "python3 -B vault/tools/tests/test_real.py Present -v")], status="draft")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(LOCK.warn_what_verifiability_will_say(path, self.root), [])

    def test_a_missing_checker_warns_and_never_blocks(self) -> None:
        """A cached module must not mask the failure: clear it, then make the load fail."""
        path = self.spec([], status="draft")
        with mock.patch.dict(sys.modules), \
                mock.patch.object(importlib.util, "spec_from_file_location",
                                  side_effect=FileNotFoundError("checker gone")), \
                redirect_stderr(io.StringIO()):
            sys.modules.pop("_lock_spec_verifiability", None)
            lines = LOCK.warn_what_verifiability_will_say(path, self.root)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("verifiability preview unavailable", lines[0])


if __name__ == "__main__":
    unittest.main()
