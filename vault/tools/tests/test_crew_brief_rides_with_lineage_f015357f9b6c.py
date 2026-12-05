#!/usr/bin/env python3
"""f015357f9b6c (R2): `born` and `retire` commit the crew brief they render, in the same commit as the lineage line.

THE DEFECT (T119's check, 14 Oct 2026, r2-finding.md): of the 12 most recent commits that added a lineage line, 0 held
`00-crew-brief.md`. `retire` rendered the brief (`rerender_crew_brief`, step 6b) and left it dirty for whichever commit
came next; `born` did not render it at all. The brief is a deterministic function of the lineage, so a clone that
renders it after a lineage change produces bytes any other clone would produce; the collisions came from WHEN it was
committed. A dirty `00-crew-brief.md` after every retirement was one of the derived files that blocked T118's
fast-forwards. A218 (evt_b51c083be28ac6fe_00003496): yes, commit the crew brief with born and retire; minimal.

WHAT IS PROVED, by outcome, in a Studio with a real git origin (birth) and a real git repository (close):
  * a birth's commit holds the brief, rendered AFTER the lineage line (it names the newborn), and leaves it clean;
  * a close's commit holds the brief, rendered after the retirement row, and leaves it clean;
  * no brief, no renderer, or a renderer that fails: the commit is exactly what it was before, nothing is refused;
  * a birth that will not commit (--no-commit, a side branch) does not run the renderer or touch the brief;
  * a neighbour's dirty and staged files stay out of the commit that now carries the brief;
  * a close finished in two runs (the brief rendered by the first, the commit made by the second) still commits it.

The renderer in the fixture is a stub standing in for `vault/tools/6510afc7.py`: it writes the brief from every agent's
lineage, deterministically, and leaves a marker file each time it runs.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import test_birth_pushes_f01562c7263e as bp  # noqa: E402  (its Studio: a work clone on main with a bare origin)
import test_one_call_retirement as oc  # noqa: E402  (its ScratchStudio and SharedTreeGit)

BRIEF = "00-crew-brief.md"
RENDERER_REL = "vault/tools/6510afc7.py"
MARKER = "render-ran.marker"

RENDERER = '''\
import json, pathlib, sys
root = pathlib.Path.cwd()
lines = ["# Crew brief (fixture)"]
for lineage in sorted((root / "agents").glob("*/lineage.jsonl")):
    rows = [json.loads(x) for x in lineage.read_text().splitlines() if x.strip()]
    last = rows[-1]
    lines.append("- %s: %s %s" % (lineage.parent.name, last["gen"], "retired" if last["t"] == "retired" else "live"))
(root / "00-crew-brief.md").write_text("\\n".join(lines) + "\\n")
with open(root / "render-ran.marker", "a") as marker:
    marker.write("x")
print("rendered", len(lines) - 1)
'''
FAILING_RENDERER = '''\
import pathlib, sys
root = pathlib.Path.cwd()
(root / "00-crew-brief.md").write_text("HALF A BRIEF\\n")
with open(root / "render-ran.marker", "a") as marker:
    marker.write("x")
print("boom", file=sys.stderr)
sys.exit(3)
'''


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, env=env)


class BirthStudio(bp.Studio):
    """The birth fixture, plus a brief and (optionally) a renderer, committed and pushed so the tree starts clean."""

    def __init__(self, *, brief=True, renderer=RENDERER):
        super().__init__()
        if brief:
            self.put(BRIEF, "# Crew brief (fixture)\n- metis: none\n")
        if renderer is not None:
            self.put(RENDERER_REL, renderer)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "brief and renderer")
        git(self.root, "push", "-q", "origin", "main")
        bp_clean = git(self.root, "status", "--porcelain").stdout.strip()
        assert not bp_clean, f"FIXTURE DID NOT PLANT a clean tree: {bp_clean}"

    def ran(self) -> bool:
        return (self.root / MARKER).exists()

    def origin_brief(self) -> str:
        return git(self.origin, "show", f"main:{BRIEF}").stdout


class BirthCommitsTheBrief(unittest.TestCase):

    def setUp(self):
        self.addCleanup(lambda: [s.close() for s in self.studios])
        self.studios = []

    def studio(self, **kwargs) -> BirthStudio:
        s = BirthStudio(**kwargs)
        self.studios.append(s)
        return s

    def test_the_birth_commit_holds_the_brief_rendered_after_the_lineage_line(self):
        s = self.studio()
        rc, out, err = s.born()
        self.assertEqual(0, rc, err[-300:])
        want = {bp.LINEAGE_REL, bp.ENTRY_REL, bp.STREAM_REL, BRIEF}
        self.assertEqual(want, s.origin_files(), "the birth commit does not hold the brief with its lineage line")
        self.assertIn("metis: G1 live", s.origin_brief(), "the committed brief was rendered before the lineage line")
        self.assertEqual("", git(s.root, "status", "--porcelain", "--", BRIEF).stdout.strip(), "the brief was left dirty")
        self.assertEqual((s.root / BRIEF).read_text(), s.origin_brief())

    def test_a_studio_with_no_brief_commits_exactly_its_three_paths(self):
        s = self.studio(brief=False)
        rc, out, err = s.born()
        self.assertEqual(0, rc, err[-300:])
        self.assertEqual({bp.LINEAGE_REL, bp.ENTRY_REL, bp.STREAM_REL}, s.origin_files())
        self.assertFalse(s.ran(), "the renderer ran in a Studio with no brief")

    def test_a_studio_with_a_brief_and_no_renderer_commits_exactly_its_three_paths(self):
        s = self.studio(renderer=None)
        rc, out, err = s.born()
        self.assertEqual(0, rc, err[-300:])
        self.assertEqual({bp.LINEAGE_REL, bp.ENTRY_REL, bp.STREAM_REL}, s.origin_files())

    def test_a_renderer_that_fails_costs_the_birth_nothing_and_commits_no_brief(self):
        s = self.studio(renderer=FAILING_RENDERER)
        rc, out, err = s.born()
        self.assertEqual(0, rc, "a failing renderer refused a birth: " + err[-300:])
        self.assertTrue(s.ran(), "the failing renderer never ran, so this test proves nothing")
        self.assertTrue(s.origin_has_line(), "the lineage line did not reach origin")
        self.assertEqual({bp.LINEAGE_REL, bp.ENTRY_REL, bp.STREAM_REL}, s.origin_files(),
                         "half a brief was committed")
        self.assertIn("crew brief", " ".join(out.get("notes", [])) + err, "the failure was not said out loud")

    def test_no_commit_does_not_run_the_renderer_or_touch_the_brief(self):
        s = self.studio()
        before = (s.root / BRIEF).read_text()
        rc, out, err = s.born(bp.TOOL, "--no-commit")
        self.assertEqual(0, rc, err[-300:])
        self.assertFalse(s.ran(), "--no-commit ran the renderer")
        self.assertEqual(before, (s.root / BRIEF).read_text())

    def test_a_side_branch_birth_does_not_run_the_renderer(self):
        s = self.studio()
        git(s.root, "checkout", "-q", "-b", "side")
        rc, out, err = s.born()
        self.assertEqual(0, rc, err[-300:])
        self.assertFalse(s.ran(), "a birth that commits nothing rendered a brief")

    def test_a_neighbours_files_stay_out_of_the_commit_that_carries_the_brief(self):
        s = self.studio()
        s.put("neighbour.txt", "two\n", append=True)
        s.put("staged.txt", "staged\n")
        git(s.root, "add", "staged.txt")
        s.put("scratch.txt", "untracked\n")
        rc, out, err = s.born()
        self.assertEqual(0, rc, err[-300:])
        self.assertEqual({bp.LINEAGE_REL, bp.ENTRY_REL, bp.STREAM_REL, BRIEF}, s.origin_files())
        status = git(s.root, "status", "--porcelain").stdout
        for needle in (" M neighbour.txt", "A  staged.txt", "?? scratch.txt"):
            self.assertIn(needle, status)


class CloseCommitsTheBrief(oc.ScratchStudio):
    """A close in a git repository: the one-call retirement, with a tracked brief and a renderer.
    (ScratchStudio, not SharedTreeGit: inheriting that class would re-run its own tests here.)"""

    RENDERER_TEXT = RENDERER

    def setUp(self) -> None:
        super().setUp()
        self._init_repo()
        self._arm(self.RENDERER_TEXT)

    def _git(self, *args: str):
        return git(self.root, *args)

    def _init_repo(self) -> None:
        for cmd in (("init", "-q", "-b", "main", "."), ("config", "user.email", "t@t"), ("config", "user.name", "t")):
            self._git(*cmd)
        (self.root / "seed.txt").write_text("seed\n", encoding="utf-8")
        self._git("add", "seed.txt")
        self._git("commit", "-qm", "seed")

    def _arm(self, renderer) -> None:
        (self.root / BRIEF).write_text("# Crew brief (fixture)\n- zephyr: none\n", encoding="utf-8")
        if renderer is not None:
            (self.root / RENDERER_REL).write_text(renderer, encoding="utf-8")
        self._git("add", BRIEF)
        self._git("commit", "-qm", "brief")
        marker = self.root / MARKER
        if marker.exists():
            marker.unlink()

    def head_files(self) -> set:
        return set(self._git("show", "--name-only", "--format=", "HEAD").stdout.split())

    def brief_status(self) -> str:
        return self._git("status", "--porcelain", "--", BRIEF).stdout.strip()

    def test_the_close_commit_holds_the_brief_rendered_after_the_retirement_row(self):
        self.retire("--body", "x")
        self.assertIn("agents/zephyr/lineage.jsonl", self.head_files())
        self.assertIn(BRIEF, self.head_files(), "the close left the rendered brief out of its commit")
        self.assertIn("zephyr: Z1 retired", self._git("show", f"HEAD:{BRIEF}").stdout)
        self.assertEqual("", self.brief_status(), "the brief was left dirty after the close")

    def test_a_close_with_no_renderer_commits_no_brief(self):
        (self.root / RENDERER_REL).unlink()
        payload, _ = self.retire("--body", "x")
        step = [s for s in payload["steps"] if s["step"] == "crew-brief"][0]
        self.assertEqual("absent", step["status"])
        self.assertNotIn(BRIEF, self.head_files())
        self.assertIn("agents/zephyr/lineage.jsonl", self.head_files())

    def test_a_close_whose_render_failed_commits_no_brief_and_still_closes(self):
        (self.root / RENDERER_REL).write_text(FAILING_RENDERER, encoding="utf-8")
        payload, _ = self.retire("--body", "x")
        step = [s for s in payload["steps"] if s["step"] == "crew-brief"][0]
        self.assertEqual("failed", step["status"])
        self.assertTrue((self.root / MARKER).exists(), "the failing renderer never ran, so this proves nothing")
        self.assertNotIn(BRIEF, self.head_files(), "half a brief was committed")
        self.assertEqual("retired", self.last_row()["t"])

    def test_a_close_finished_in_two_runs_still_commits_the_brief(self):
        """The first run renders and journals the brief but commits nothing (--no-commit); the second finishes the close."""
        self.retire("--body", "x", "--no-commit")
        self.assertTrue((self.root / MARKER).exists(), "the first run did not render, so this proves nothing")
        self.assertTrue(self.brief_status(), "the first run left no dirty brief to deliver, so this proves nothing")
        self.retire("--body", "x")
        self.assertIn(BRIEF, self.head_files(), "the brief rendered by the first run was never committed")
        self.assertEqual("", self.brief_status())

    def test_a_second_close_run_leaves_the_committed_brief_alone(self):
        self.retire("--body", "x")
        committed = self._git("show", f"HEAD:{BRIEF}").stdout
        self.retire("--body", "x")
        self.assertEqual(committed, self._git("show", f"HEAD:{BRIEF}").stdout)
        self.assertEqual("", self.brief_status())

    def test_a_neighbours_dirty_file_stays_out_of_the_close_that_carries_the_brief(self):
        (self.root / "collaborator-work.txt").write_text("mid-edit\n", encoding="utf-8")
        self.retire("--body", "x")
        self.assertIn(BRIEF, self.head_files())
        self.assertNotIn("collaborator-work.txt", self.head_files())


if __name__ == "__main__":
    unittest.main()
