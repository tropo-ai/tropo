"""f015302aa06b: in the candidate lane, one refusal reads as one red, and the upload proof can fail.

Two nightly runs (35220425270 on 17 September, 36240415686 on 26 September) had ONE real
refusal each, in the source-tree gates, and showed more reds than that. Two steps under a
bare `if: always()` ran without the box they read. "Keep what the gates wrote" crashed on
the missing manifest, and the fetch-back failed with "Artifact not found".

The same run exposed a worse defect in the step after them. "Compare the fetched artifact
against its own manifest" pipes Python into tee, and Actions runs `run:` under `bash -e`
with no pipefail, so its exit was tee's: 0, whatever Python did. The run log shows
`shell: /usr/bin/bash -e {0}`, a FileNotFoundError traceback, and the step green. The
check that exists to fail loudly on an incomplete upload could not fail at all.

These tests run the compare step's own shell the way Actions runs it, and check that every
step a condition names exists, earlier in the file. GitHub evaluates a misspelled step id
as empty without complaint, so `steps.fetchh.outcome == 'success'` silently never runs.

Steps are found by what they do, never by position or name.

WHAT TURNS EACH TEST RED (run by the evidence harness beside this task's build):
  test_the_compare_step_fails_when_a_described_file_is_missing -> drop `set -o pipefail`.
  test_an_artifact_without_its_manifest_is_refused_not_a_traceback -> drop the guard.
  test_steps_that_need_a_box_name_the_step_that_makes_it -> put back a bare `always()`.
  test_every_step_id_a_condition_reads_is_declared_earlier -> misspell an id.

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_candidate_lane_cascade_f015302aa06b.py -v
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[3]
LANE = STUDIO / ".github" / "workflows" / "candidate.yml"
BOX_ARTIFACT = "candidate-${{ github.sha }}"


@unittest.skipUnless(LANE.is_file(), "no candidate lane in this tree (a release box ships no .github/)")
class LaneCascade(unittest.TestCase):

    # ---- finding steps by what they do -------------------------------------------------

    def _steps(self) -> list:
        import yaml  # noqa: PLC0415

        return yaml.safe_load(LANE.read_text(encoding="utf-8"))["jobs"]["candidate"]["steps"]

    def _one(self, what: str, predicate) -> dict:
        hits = [s for s in self._steps() if predicate(s)]
        self.assertEqual(len(hits), 1, f"expected exactly one step that {what}; found {len(hits)}")
        return hits[0]

    def _build(self):
        return self._one("builds the candidate box",
                         lambda s: "tropo-build-candidate-box.py --out" in str(s.get("run") or ""))

    def _copy(self):
        return self._one("copies the sealed box for the gates",
                         lambda s: 'cp -a "${RUNNER_TEMP}/candidate/box"' in str(s.get("run") or ""))

    def _keep_delta(self):
        return self._one("keeps what the gates wrote",
                         lambda s: "scratch-delta.json" in str(s.get("run") or ""))

    def _keep_box(self):
        return self._one("uploads the box",
                         lambda s: str(s.get("uses", "")).startswith("actions/upload-artifact")
                         and (s.get("with") or {}).get("name") == BOX_ARTIFACT)

    def _fetch(self):
        return self._one("fetches the box back",
                         lambda s: str(s.get("uses", "")).startswith("actions/download-artifact")
                         and (s.get("with") or {}).get("name") == BOX_ARTIFACT)

    def _compare(self):
        return self._one("compares the fetched artifact with its manifest",
                         lambda s: '"artifact-check")' in str(s.get("run") or ""))

    # ---- the conditions ----------------------------------------------------------------

    def test_every_step_id_a_condition_reads_is_declared_earlier(self):
        steps = self._steps()
        seen, reads = set(), []
        for step in steps:
            for ref in re.findall(r"steps\.([A-Za-z_][\w-]*)\.", str(step.get("if") or "")):
                reads.append(ref)
                self.assertIn(ref, seen, f"{step.get('name')!r} reads steps.{ref}, which no EARLIER "
                              f"step declares; GitHub reads it as empty and never says so")
            if step.get("id"):
                seen.add(step["id"])
        self.assertGreaterEqual(len(reads), 4, f"the conditions read too few step ids to test: {reads}")

    def test_steps_that_need_a_box_name_the_step_that_makes_it(self):
        build, copy, keep_box, fetch = self._build(), self._copy(), self._keep_box(), self._fetch()
        for producer in (build, copy, keep_box, fetch):
            self.assertTrue(producer.get("id"), f"{producer.get('name')!r} needs an id its readers can name")
        needs = {
            "keep what the gates wrote": (self._keep_delta(), [f"steps.{copy['id']}.outcome != 'skipped'"]),
            "fetch the box back": (fetch, [f"steps.{build['id']}.outcome == 'success'",
                                           f"steps.{keep_box['id']}.outcome == 'success'"]),
            "compare it with its manifest": (self._compare(), [f"steps.{fetch['id']}.outcome == 'success'"]),
        }
        for what, (step, clauses) in needs.items():
            cond = str(step.get("if") or "")
            with self.subTest(step=what):
                self.assertIn("always()", cond, "it must still run after a LATER failure, as before")
                for clause in clauses:
                    self.assertIn(clause, cond, f"a bare always() runs it with no box: {cond!r}")

    # ---- the compare step's own shell, the way Actions runs it -------------------------

    def _artifact(self, tmp: Path, *, files: dict, drop: tuple = (), manifest: bool = True) -> Path:
        """${RUNNER_TEMP}/artifact-check as the fetch leaves it: the manifest and box/."""
        root = tmp / "artifact-check"
        for rel, text in files.items():
            if rel in drop:
                continue
            path = root / "box" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        root.mkdir(parents=True, exist_ok=True)
        if manifest:
            (root / "CANDIDATE-BOX-MANIFEST.json").write_text(
                json.dumps({"files": {rel: "0" * 64 for rel in files}}), encoding="utf-8")
        return root

    def _run_compare(self, tmp: Path) -> subprocess.CompletedProcess:
        """No `shell:` is named in the lane, so Actions runs `bash -e {0}`: -e, NO pipefail."""
        summary = tmp / "summary.md"
        summary.write_text("", encoding="utf-8")
        env = dict(os.environ, RUNNER_TEMP=str(tmp), GITHUB_STEP_SUMMARY=str(summary))
        return subprocess.run(["bash", "--noprofile", "--norc", "-e", "-c", self._compare()["run"]],
                              cwd=STUDIO, env=env, capture_output=True, text=True, timeout=120)

    FILES = {"AGENTS.md": "a\n", ".tropo/boot-config.md": "k\n", "vault/tools/tool.py": "V = 1\n"}

    def test_a_complete_artifact_passes(self):
        """The control: the harness reaches the success path, so a red below is the check's."""
        with tempfile.TemporaryDirectory(prefix="lane-compare-") as tmp:
            self._artifact(Path(tmp), files=self.FILES)
            proc = self._run_compare(Path(tmp))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Every described file is present", proc.stdout)

    def test_the_compare_step_fails_when_a_described_file_is_missing(self):
        with tempfile.TemporaryDirectory(prefix="lane-compare-") as tmp:
            self._artifact(Path(tmp), files=self.FILES, drop=(".tropo/boot-config.md",))
            proc = self._run_compare(Path(tmp))
            summary = (Path(tmp) / "summary.md").read_text(encoding="utf-8")
        self.assertNotEqual(proc.returncode, 0, "a lost file must fail the step, not only print REFUSED")
        self.assertIn("REFUSED", summary)
        self.assertIn(".tropo/boot-config.md", summary)

    def test_an_artifact_without_its_manifest_is_refused_not_a_traceback(self):
        with tempfile.TemporaryDirectory(prefix="lane-compare-") as tmp:
            self._artifact(Path(tmp), files=self.FILES, manifest=False)
            proc = self._run_compare(Path(tmp))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED: the kept artifact carries no CANDIDATE-BOX-MANIFEST.json", proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
