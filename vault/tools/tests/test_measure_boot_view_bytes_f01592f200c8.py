#!/usr/bin/env python3
"""AC15 of f01592f200c8, part (a): the measurement script takes its two commits from the commit under test.

The criterion's command used to read `--before <pre-landing commit> --after <landing commit>`, and tropo-verify hands a command to
`/bin/bash -c`, so the angle brackets were redirections and no verifier could bind them (A210's native-pilot packet, section 3; Mike's
word, 2026-10-07: "yes"). The script now defaults `--after` to HEAD and `--before` to HEAD^1, resolved in the tree it runs in, and
tropo-verify runs the criterion in a worktree at the landing merge, so HEAD^1 is the pre-landing main. Explicit flags still override.

What this file holds:
  * with no flags, in a repository whose HEAD is a landing-style merge, the script resolves exactly HEAD^1 (the first parent, which is
    NOT the commit two back) and HEAD;
  * the same defaults are what `--before` and `--after` fall back to, and an explicit flag overrides each;
  * a revision that names no commit stops the run, naming it;
  * the CONTROL: the same check against a copy of the script whose default is HEAD~2 fails, and against a copy that swaps the two
    fails too (a check that cannot fail proves nothing).
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("measure_boot_view_bytes_f01592f200c8.py")
DEFAULTS_LINE = 'DEFAULT_BEFORE, DEFAULT_AFTER = "HEAD^1", "HEAD"\n'


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
    env.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})
    return env


def _git(repo: Path, *args) -> str:
    done = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=str(repo), capture_output=True, text=True, env=_env())
    assert done.returncode == 0, f"git {' '.join(args)} failed in {repo}: {done.stderr.strip()}"
    return done.stdout.strip()


def landing_repo(base: Path) -> dict:
    """A repository whose HEAD is a --no-ff merge of a side branch onto main: `first` and `main_tip` are on main, `side` is the branch
    commit, `merge` is HEAD. HEAD^1 is `main_tip`; HEAD~2 is `first`; HEAD^2 is `side`: all different."""
    repo = base / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    shas = {}
    for name, branch in (("first", None), ("main_tip", None)):
        (repo / f"{name}.txt").write_text(name)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", name)
        shas[name] = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "side", shas["first"])
    (repo / "side.txt").write_text("side")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "side")
    shas["side"] = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--no-ff", "-m", "landing", "side")
    shas["merge"] = _git(repo, "rev-parse", "HEAD")
    shas["repo"] = repo
    return shas


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_defaults(script: Path, shas: dict) -> None:
    """Raise AssertionError unless `script`, given no flags in the landing repository, resolves (HEAD^1, HEAD) there."""
    module = load(script, "measure_under_check")
    got = module.commits([], cwd=shas["repo"])
    want = (shas["main_tip"], shas["merge"])
    assert got == want, f"with no flags the script resolved {got}, not (HEAD^1, HEAD) = {want}"


class TheDefaultsAreTheCommitUnderTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="measure-defaults-")
        self.addCleanup(self._tmp.cleanup)
        self.shas = landing_repo(Path(self._tmp.name).resolve())
        _planted = {self.shas["first"], self.shas["main_tip"], self.shas["side"], self.shas["merge"]}
        self.assertEqual(len(_planted), 4, "premise: the fixture's four commits are four different commits")
        self.assertEqual(_git(self.shas["repo"], "rev-parse", "HEAD^1"), self.shas["main_tip"], "premise: HEAD^1 is the main tip")
        self.assertNotEqual(_git(self.shas["repo"], "rev-parse", "HEAD~2"), self.shas["main_tip"], "premise: HEAD~2 is another commit")

    def test_with_no_flags_it_resolves_head_caret_one_and_head(self):
        check_defaults(SCRIPT, self.shas)

    def test_the_script_names_the_defaults_it_documents(self):
        module = load(SCRIPT, "measure_constants")
        self.assertEqual((module.DEFAULT_BEFORE, module.DEFAULT_AFTER), ("HEAD^1", "HEAD"))

    def test_an_explicit_flag_overrides_its_default_and_leaves_the_other(self):
        module = load(SCRIPT, "measure_override")
        repo = self.shas["repo"]
        self.assertEqual(module.commits(["--before", self.shas["first"]], cwd=repo), (self.shas["first"], self.shas["merge"]))
        self.assertEqual(module.commits(["--after", self.shas["side"]], cwd=repo), (self.shas["main_tip"], self.shas["side"]))
        self.assertEqual(module.commits(["--before", self.shas["first"], "--after", self.shas["side"]], cwd=repo),
                         (self.shas["first"], self.shas["side"]))

    def test_a_name_that_is_no_commit_stops_the_run_and_names_it(self):
        module = load(SCRIPT, "measure_unresolved")
        with self.assertRaises(SystemExit) as caught:
            module.commits(["--before", "no-such-revision"], cwd=self.shas["repo"])
        self.assertIn("no-such-revision", str(caught.exception))

    def test_the_cli_with_no_flags_does_not_refuse_for_missing_arguments(self):
        """The old script made both flags required, so this exact command exited 2 before it measured anything."""
        done = subprocess.run(["python3", "-B", str(SCRIPT), "--help"], capture_output=True, text=True, env=_env(), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("default HEAD^1", done.stdout)
        self.assertIn("default HEAD)", done.stdout)


class TheControlTurnsTheCheckRed(unittest.TestCase):
    """The check above is only worth having if it fails when the default is wrong. Each case runs it against a COPY of the script
    with one change and requires the AssertionError; the baseline (no change) must pass first, so a red here is the change's."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="measure-control-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.shas = landing_repo(self.base)

    def mutated(self, name: str, replacement: str) -> Path:
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(text.count(DEFAULTS_LINE), 1, "premise: the defaults line is found exactly once")
        copy = self.base / f"{name}.py"
        copy.write_text(text.replace(DEFAULTS_LINE, replacement, 1), encoding="utf-8")
        return copy

    def test_the_unchanged_copy_passes_so_a_red_below_is_the_changes(self):
        check_defaults(self.mutated("unchanged", DEFAULTS_LINE), self.shas)

    def test_head_tilde_two_is_caught(self):
        copy = self.mutated("tilde_two", 'DEFAULT_BEFORE, DEFAULT_AFTER = "HEAD~2", "HEAD"\n')
        with self.assertRaises(AssertionError) as caught:
            check_defaults(copy, self.shas)
        self.assertIn("with no flags the script resolved", str(caught.exception))

    def test_the_second_parent_is_caught(self):
        copy = self.mutated("second_parent", 'DEFAULT_BEFORE, DEFAULT_AFTER = "HEAD^2", "HEAD"\n')
        with self.assertRaises(AssertionError):
            check_defaults(copy, self.shas)

    def test_the_two_defaults_swapped_are_caught(self):
        copy = self.mutated("swapped", 'DEFAULT_BEFORE, DEFAULT_AFTER = "HEAD", "HEAD^1"\n')
        with self.assertRaises(AssertionError):
            check_defaults(copy, self.shas)


if __name__ == "__main__":
    unittest.main()
