#!/usr/bin/env python3
"""f01580e85346 — a file a command writes through --out or --output is not an input.

On 2026-10-07 tropo-verify refused slices 2+3's AC22 as `not-yet`: the census
command ends `--out vault/tools/tests/fixtures/census_f0154b0493ed.json`, the
checker skipped the `--out` token and read the path after it as a target that
must already exist, and reported PHANTOM-TARGET (metis-g151's native run;
reproduced by argus-a212 with `--at close`). Shell redirects had been exempted
for exactly this reason (argus-a186, 2026-09-19); the option form, the sibling,
had not.

The first cure also required the output's directory to exist. Metis G151's
witness refused it: a writer that creates its own directory exits 0 and was
still reported PHANTOM-TARGET, a false prerequisite in place of the first. The
check cannot know whether a writer makes its directory, so it does not ask.

Each arm names the state that would print the same output, and the control
that tells them apart:
  - written into a directory that exists: no finding (the cure);
  - written into a directory that does not: no finding either (a writer may make it);
  - a missing script beside an --out: still PHANTOM-TARGET for the script;
  - a redirect: unchanged;
  - an output that exists is not evidence the command can run here;
  - the real AC22 at close is clean.

    python3 -m unittest vault.tools.tests.test_verifiability_output_option_f01580e85346
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


CHECK = _load("verifiability_f01580e85346", TOOLS / "tropo-check-spec-verifiability.py")


def _criterion(cid: str, command: str, evidence: str = "run 2026-10-07, green") -> dict:
    return {"id": cid, "behavior": "b",
            "verify": {"method": "automated", "command": command, "evidence": evidence}}


class _Studio(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="verif-out-")
        self.root = Path(self.tmp.name)
        (self.root / "vault" / "files").mkdir(parents=True)
        tests = self.root / "vault" / "tools" / "tests"
        (tests / "fixtures").mkdir(parents=True)
        (tests / "run_census.py").write_text("print('census')\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def spec(self, criteria: list, status: str = "done", uid: str = "f0150000cccc") -> Path:
        fm = {"uid": uid, "type": "dev-spec", "status": status, "capsule_version": "1.12",
              "committed_substrate": [{"target": "x", "change_class": "NEW", "description": "d"}],
              "acceptance_criteria": criteria}
        path = self.root / "vault" / "files" / f"spec-{uid}.md"
        path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n\n# s\n",
                        encoding="utf-8")
        return path

    def findings(self, command: str, at: str = None, status: str = "done",
                 evidence: str = "run 2026-10-07, green") -> list:
        report = CHECK.check_spec(self.spec([_criterion("AC1", command, evidence)], status=status),
                                  self.root, at=at)
        return [(f.kind, f.detail) for f in report.findings]


class OutputOption(_Studio):

    def test_out_into_an_existing_directory_is_not_a_target(self):
        found = self.findings("python3 -B vault/tools/tests/run_census.py --tip a --parent b "
                              "--out vault/tools/tests/fixtures/census_new.json")
        self.assertEqual(found, [])

    def test_output_spelling_is_the_same(self):
        found = self.findings("python3 vault/tools/tests/run_census.py "
                              "--output vault/tools/tests/fixtures/census_new.json")
        self.assertEqual(found, [])

    def test_out_into_a_missing_directory_is_not_a_finding(self):
        found = self.findings("python3 vault/tools/tests/run_census.py "
                              "--out vault/tools/tests/fixturez/census_new.json")
        self.assertEqual(found, [])

    def test_a_missing_script_beside_out_is_still_a_phantom(self):
        found = self.findings("python3 vault/tools/tests/run_absent.py "
                              "--out vault/tools/tests/fixtures/census_new.json")
        self.assertEqual([k for k, _ in found], ["PHANTOM-TARGET"])
        self.assertIn("run_absent.py", found[0][1])
        self.assertNotIn("census_new.json", found[0][1])

    def test_a_redirect_is_unchanged(self):
        found = self.findings("python3 vault/tools/tests/run_census.py "
                              "> vault/tools/tests/fixtures/census_new.txt")
        self.assertEqual(found, [])

    def test_an_existing_output_is_not_evidence_the_command_runs_here(self):
        (self.root / "vault" / "tools" / "tests" / "fixtures" / "census_old.json").write_text("{}")
        phrase = CHECK.RELEASE_ARTIFACT_PHRASES[0]
        criterion = _criterion("AC1", "python3 vault/tools/tests/run_absent.py "
                               "--out vault/tools/tests/fixtures/census_old.json",
                               evidence=f"read from the {phrase}")
        coupled = CHECK._release_coupling(criterion, self.root)
        self.assertEqual(coupled, phrase)


class RealSubject(unittest.TestCase):
    """The criterion the defect was found on. A shipped Studio does not carry the
    crew's specs, so there it is skipped with its reason rather than passed."""

    def test_slices_2_and_3_ac22_is_clean_at_close(self):
        matches = sorted((STUDIO / "vault" / "files").glob("*f0154b0493ed.md"))
        if not matches:
            self.skipTest("spec f0154b0493ed is not in this Studio (a shipped box carries no crew specs)")
        report = CHECK.check_spec(matches[0], STUDIO, at=CHECK.AT_CLOSE, statuses=None)
        ac22 = [(f.kind, f.detail) for f in report.findings if f.criterion == "AC22"]
        self.assertEqual(ac22, [])


if __name__ == "__main__":
    unittest.main()
