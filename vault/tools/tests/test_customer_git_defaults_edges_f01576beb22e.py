#!/usr/bin/env python3
"""f01576beb22e, the edges (Talos T107's first-hand pass over the builder's tip 14ef05004).

The builder's 31 cases (test_customer_git_defaults_f01576beb22e.py) left seven one-line
slips unnoticed: each was applied to the tip and no test turned red. Each case below is
the test that makes one of them red, and each says which slip it answers.

  tool, GitDefaultsToolEdges
    G7   a `.gitignore` whose last line has no newline: the header must not be glued onto it
    G8   a CRLF file stays CRLF
    G9   the rewritten file keeps its permission bits (mkstemp creates 0600)
    G10  a symlinked `.gitignore` is refused, never replaced
    G6   an exported GIT_DIR must not redirect the tracked-path check at another repository
  update walk, UpdateWalkStagingEdges
    G14  a planned path with a glob character stages that file and no neighbour
    G15  a plan none of whose paths is ignored still commits (check-ignore exits 1)

The helpers are the builder's own; nothing here edits his file.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_customer_git_defaults_f01576beb22e as base  # noqa: E402
from git_env import git_run, scrubbed_env  # noqa: E402


class GitDefaultsToolEdges(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="git-defaults-edges-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = self.tmp / "studio"
        (self.studio / ".tropo").mkdir(parents=True)
        self.template = self.tmp / "image" / ".gitignore"
        self.template.parent.mkdir()
        shutil.copyfile(base.TEMPLATE, self.template)

    @property
    def gitignore(self) -> Path:
        return self.studio / ".gitignore"

    def _ok(self, *extra: str):
        proc = base._run_tool(self.studio, self.template, *extra)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    def test_a_file_without_a_trailing_newline_keeps_its_last_rule_whole(self):
        self.gitignore.write_bytes(b"secret-notes/\n*.log")
        self._ok("--apply")
        after = self.gitignore.read_bytes()
        self.assertTrue(after.startswith(b"secret-notes/\n*.log\n"), after[:80])
        lines = after.decode("utf-8").splitlines()
        self.assertEqual(lines[:2], ["secret-notes/", "*.log"], "the header was glued onto the last rule")
        self.assertEqual(lines[2], "", "the promised blank line between the customer's rules and the header")
        self.assertTrue(lines[3].startswith("# Tropo machine-scope defaults"), lines[3])

    def test_a_crlf_file_is_appended_in_crlf(self):
        before = b"secret-notes/\r\n*.log\r\n"
        self.gitignore.write_bytes(before)
        self._ok("--apply")
        after = self.gitignore.read_bytes()
        self.assertTrue(after.startswith(before))
        added = after[len(before):]
        self.assertTrue(added.strip(), "nothing was appended")
        self.assertNotIn(b"\n", added.replace(b"\r\n", b""), "a bare LF in a CRLF file")

    def test_the_rewritten_file_keeps_its_permission_bits(self):
        self.gitignore.write_text("secret-notes/\n", encoding="utf-8")
        os.chmod(self.gitignore, 0o664)
        self._ok("--apply")
        self.assertEqual(self.gitignore.stat().st_mode & 0o777, 0o664)

    def test_a_symlinked_gitignore_is_refused_and_its_target_left_alone(self):
        real = self.tmp / "elsewhere.txt"
        real.write_text("mine\n", encoding="utf-8")
        os.symlink(real, self.gitignore)
        proc = base._run_tool(self.studio, self.template, "--apply")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertTrue(self.gitignore.is_symlink(), "the symlink was replaced by a regular file")
        self.assertEqual(real.read_text(encoding="utf-8"), "mine\n")

    def test_an_exported_git_dir_does_not_redirect_the_tracked_path_check(self):
        """scrubbed_env refuses redirect variables, so the variable is added after it. The tool only
        runs a read-only ls-files, and the other repository is a contained fixture."""
        base._fixture_repo(self.studio)
        base._touch(self.studio, ".tropo/flags/resident.json")
        git_run("add", "-A", cwd=self.studio)
        git_run("commit", "-q", "-m", "studio", cwd=self.studio)
        other = base._fixture_repo(self.tmp / "other")
        base._touch(other, "vault/00-index.jsonl")
        git_run("add", "-A", cwd=other)
        git_run("commit", "-q", "-m", "other", cwd=other)
        env = scrubbed_env()
        env["GIT_DIR"] = str(other / ".git")
        proc = subprocess.run([sys.executable, "-B", str(base.TOOL), "--studio", str(self.studio),
                               "--template", str(self.template)], env=env, capture_output=True,
                              text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        rm = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("git rm --cached")]
        self.assertEqual(len(rm), 1, proc.stdout)
        self.assertIn(".tropo/flags/resident.json", rm[0])
        self.assertNotIn("vault/00-index.jsonl", rm[0], "the check read the other repository's index")


class UpdateWalkStagingEdges(unittest.TestCase):
    """The walk's Step 7 staging block, verbatim from the playbook, in a contained repository."""

    def setUp(self) -> None:
        self.text = base.PLAYBOOK.read_text(encoding="utf-8")
        self.tmp = Path(tempfile.mkdtemp(prefix="walk-edges-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _block(self) -> str:
        blocks = re.findall(r"^```bash\n(.*?)^```", self.text, re.S | re.M)
        block = [b for b in blocks if '"$STAGING/plan.json"' in b and "git commit" in b]
        self.assertEqual(len(block), 1, "Step 7 has no single staging block that reads the plan")
        lines = block[0].splitlines(keepends=True)
        end = next(i for i, ln in enumerate(lines) if "git commit" in ln)
        return "".join(lines[: end + 1])

    def _repo(self, tracked, plan) -> Path:
        repo = base._fixture_repo(self.tmp / "studio")
        for rel in tracked:
            base._touch(repo, rel)
        git_run("add", "-A", cwd=repo)
        git_run("commit", "-q", "-m", "before the apply", cwd=repo)
        staging = self.tmp / "staging"
        staging.mkdir()
        import json
        (staging / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        return repo

    def _run(self, repo: Path):
        return subprocess.run(["bash", "-c", self._block()], cwd=str(repo),
                              env=scrubbed_env({"STAGING": str(self.tmp / "staging")}),
                              capture_output=True, text=True, timeout=120)

    def _committed(self, repo: Path) -> list:
        shown = git_run("show", "--no-renames", "--name-only", "--format=", "HEAD", cwd=repo).stdout
        return sorted(line for line in shown.splitlines() if line)

    def test_a_glob_character_in_a_planned_path_stages_only_that_file(self):
        repo = self._repo(["a*b.txt", "axb.txt", "vault/updates/update-history.jsonl"],
                          {"replace": ["a*b.txt"], "delete": []})
        (repo / "a*b.txt").write_text("changed\n", encoding="utf-8")
        (repo / "axb.txt").write_text("changed too, and not in the plan\n", encoding="utf-8")
        proc = self._run(repo)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self._committed(repo), ["a*b.txt"], "a glob in the plan swept in a neighbour")

    def test_a_plan_none_of_whose_paths_is_ignored_still_commits(self):
        """No .gitignore here, so `git check-ignore` exits 1 (nothing ignored): the block must read
        that as 'stage them all', not as a failure."""
        repo = self._repo(["a.txt", "vault/updates/update-history.jsonl"],
                          {"replace": ["a.txt"], "delete": []})
        head = git_run("rev-parse", "HEAD", cwd=repo).stdout
        (repo / "a.txt").write_text("replaced\n", encoding="utf-8")
        proc = self._run(repo)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotEqual(git_run("rev-parse", "HEAD", cwd=repo).stdout, head, "nothing was committed")
        self.assertEqual(self._committed(repo), ["a.txt"])

    # -- Argus A209's call 3 (2026-10-06): the block needs `git add --pathspec-from-file`, Git 2.25 -------------

    def _with_git_version(self, version: str):
        """Run the staging block with a `git` first on PATH that reports `version` and otherwise runs the real one."""
        repo = self._repo(["a.txt", "vault/updates/update-history.jsonl"], {"replace": ["a.txt"], "delete": []})
        (repo / "a.txt").write_text("replaced\n", encoding="utf-8")
        bindir = self.tmp / "fake-bin"
        bindir.mkdir()
        fake = bindir / "git"
        fake.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo "git version $FAKE_GIT_VERSION"; exit 0; fi\n'
                        'exec "$REAL_GIT" "$@"\n', encoding="utf-8")
        fake.chmod(0o755)
        env = scrubbed_env({"STAGING": str(self.tmp / "staging"), "FAKE_GIT_VERSION": version,
                            "REAL_GIT": shutil.which("git")})
        env["PATH"] = f"{bindir}{os.pathsep}{env['PATH']}"      # scrubbed_env pins its own PATH: put the fake first after it
        head = git_run("rev-parse", "HEAD", cwd=repo).stdout
        proc = subprocess.run(["bash", "-c", self._block()], cwd=str(repo), env=env,
                              capture_output=True, text=True, timeout=120)
        return repo, head, proc

    def test_a_git_older_than_2_25_stops_the_walk_before_it_stages_anything(self):
        for version in ("2.17.1", "2.9.5", "2.24.9", "1.8.3"):
            with self.subTest(git=version):
                self.setUp()
                repo, head, proc = self._with_git_version(version)
                self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertIn("2.25", proc.stderr, "the refusal must name the version it needs")
                self.assertEqual(git_run("rev-parse", "HEAD", cwd=repo).stdout, head, "a commit was made")

    def test_git_2_25_and_newer_pass_the_gate(self):
        for version in ("2.25.0", "2.25.1", "2.39.3 (Apple Git-145)", "2.100.0", "3.0.1"):
            with self.subTest(git=version):
                self.setUp()
                repo, head, proc = self._with_git_version(version)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertNotEqual(git_run("rev-parse", "HEAD", cwd=repo).stdout, head, "nothing was committed")


class LargeTrackedSetPipeline(unittest.TestCase):
    """Argus A209's call 2 (2026-10-06): a Studio whose first commit swept in thousands of generated files made the
    tool print one 540 KB `git rm --cached` line. Past 100 tracked paths it prints the count, ten paths and a
    pipeline that runs; up to 100 the single command line stays as it was."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="git-defaults-big-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = self.tmp / "studio"
        self.template = self.tmp / "image" / ".gitignore"
        self.template.parent.mkdir()
        shutil.copyfile(base.TEMPLATE, self.template)

    def _commit_studio(self, nav: int, customer: str = "") -> int:
        """A repository whose first commit swept in `nav` nav-tree files (the first has a space in its name), the
        resident marker and one file the Studio owns. Returns how many machine-scope paths are tracked."""
        base._fixture_repo(self.studio)
        base._touch(self.studio, "00-tropo-nav/node 000.md")
        for i in range(1, nav):
            base._touch(self.studio, f"00-tropo-nav/node-{i:04d}.md")
        base._touch(self.studio, ".tropo/flags/resident.json")
        base._touch(self.studio, "notes.md")
        if customer:
            (self.studio / ".gitignore").write_text(customer, encoding="utf-8")
        git_run("add", "-A", cwd=self.studio)
        git_run("commit", "-q", "-m", "first commit, before any ignore rule", cwd=self.studio)
        return nav + 1

    def _dry_run(self):
        proc = base._run_tool(self.studio, self.template)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    @staticmethod
    def _line_starting(proc, prefix: str):
        found = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith(prefix)]
        return found

    def _tracked(self) -> set:
        return set(git_run("ls-files", "-z", cwd=self.studio).stdout.split("\0")) - {""}

    def test_past_a_hundred_paths_the_tool_prints_a_count_ten_paths_and_a_runnable_pipeline(self):
        tracked = self._commit_studio(150)
        proc = self._dry_run()
        self.assertIn(f"[TRACKED] {tracked} machine-scope path(s)", proc.stdout)
        self.assertLess(max(len(ln) for ln in proc.stdout.splitlines()), 2000,
                        "a line carrying every path came back")
        self.assertEqual(self._line_starting(proc, "git rm --cached --"), [], "the full line was printed")
        sample = [ln for ln in proc.stdout.splitlines() if f"first 10 of {tracked}:" in ln]
        self.assertEqual(len(sample), 1, proc.stdout)
        self.assertEqual(len(shlex.split(sample[0].split(":", 1)[1])), 10)
        pipeline = self._line_starting(proc, "git ls-files -z --cached --ignored --exclude-from=")
        self.assertEqual(len(pipeline), 1, proc.stdout)
        self.assertIn("| xargs -0 git rm --cached --", pipeline[0])
        run = subprocess.run(["bash", "-c", pipeline[0]], cwd=str(self.studio), env=scrubbed_env(),
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self._tracked(), {"notes.md"}, "the pipeline did not untrack exactly the machine-scope files")
        self.assertTrue((self.studio / "00-tropo-nav" / "node 000.md").is_file(), "a file was deleted from disk")
        self.assertTrue((self.studio / ".tropo/flags/resident.json").is_file())

    def test_up_to_a_hundred_paths_the_single_command_line_stays(self):
        tracked = self._commit_studio(99)
        self.assertEqual(tracked, 100)
        proc = self._dry_run()
        self.assertEqual(len(self._line_starting(proc, "git rm --cached --")), 1, proc.stdout)
        self.assertEqual(self._line_starting(proc, "git ls-files -z"), [], "the pipeline came back at exactly 100")

    def test_one_past_a_hundred_switches_to_the_pipeline(self):
        tracked = self._commit_studio(100)
        self.assertEqual(tracked, 101)
        proc = self._dry_run()
        self.assertEqual(self._line_starting(proc, "git rm --cached --"), [], proc.stdout)
        self.assertEqual(len(self._line_starting(proc, "git ls-files -z")), 1, proc.stdout)

    def test_an_owners_opt_out_is_carried_into_the_pipeline(self):
        self._commit_studio(150, customer="!.tropo/flags/\n")
        proc = self._dry_run()
        pipeline = self._line_starting(proc, "git ls-files -z --cached --ignored --exclude-from=")
        self.assertEqual(len(pipeline), 1, proc.stdout)
        self.assertIn("!.tropo/flags/", pipeline[0])
        run = subprocess.run(["bash", "-c", pipeline[0]], cwd=str(self.studio), env=scrubbed_env(),
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        tracked = self._tracked()
        self.assertIn(".tropo/flags/resident.json", tracked, "an opted-out path was untracked")
        self.assertFalse([p for p in tracked if p.startswith("00-tropo-nav/")], "the nav files stayed tracked")


if __name__ == "__main__":
    unittest.main(verbosity=2)
