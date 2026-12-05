#!/usr/bin/env python3
"""f01594d2970e, steps 1 and 2: a stuck primary is named where Mike and the crew look, and the cue stops advising a rebase.

On 28 November 2026 Mike's folder `argo-os/` sat 93 commits behind origin for a month, because two unpushed crew commits from 24 October made
every SessionStart fast-forward refuse. Every crew clone was current; the Studio status report, run from a `.crew/` clone, read its OWN
clone (0 ahead, 0 behind) and said nothing of the primary. The only signal was one SessionStart line whose advice, `git pull --rebase &&
git push`, is wrong for a folder other agents' records live in.

Everything here is real git in a throwaway topology: a bare origin named argo-os.git, a primary clone `argo-os`, and a crew clone
`.crew/talos` beside it. No network, no real Studio.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
STATUS = TOOLS / "tropo-studio-status.py"
SYNC = TOOLS / "tropo-sync.py"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
CURE_MEMORY = "f0152e1c50f1"


def git(cwd, *args, check=True):
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=ENV)
    if check and done.returncode != 0:
        raise AssertionError("git %s failed in %s: %s" % (" ".join(args), cwd, done.stderr))
    return done.stdout.strip()


def commit(repo, name, text, subject):
    (Path(repo) / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", subject)


class Topology:
    """origin (bare) <- primary `argo-os` and crew clone `.crew/talos`, both on main, level."""

    def __init__(self, tmp):
        self.tmp = Path(tmp)
        self.origin = self.tmp / "argo-os.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True, env=ENV)
        seed = self.tmp / "seed"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(seed)], check=True, env=ENV, capture_output=True)
        git(seed, "checkout", "-q", "-b", "main")
        commit(seed, "README", "one\n", "seed")
        git(seed, "push", "-q", "origin", "main")
        self.primary = self.tmp / "argo-os"
        self.crew = self.tmp / ".crew" / "talos"
        self.crew.parent.mkdir()
        for path in (self.primary, self.crew):
            subprocess.run(["git", "clone", "-q", str(self.origin), str(path)], check=True, env=ENV, capture_output=True)
        self.seed = seed

    def origin_moves(self, n=1):
        for i in range(n):
            commit(self.seed, "moved-%d" % i, "x\n", "argus A999: a landed change %d" % i)
        git(self.seed, "push", "-q", "origin", "main")

    def primary_commits_locally(self, subject="vela V87: the loop wave, never pushed"):
        commit(self.primary, "stranded", "y\n", subject)

    def primary_fetches(self):
        git(self.primary, "fetch", "-q", "origin")


class StuckPrimary(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.topo = Topology(self._tmp.name)
        spec = importlib.util.spec_from_file_location("status_primary_subject", STATUS)
        self.status = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.status)
        self.status.NOW = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=3)     # the stranded commit is days old
        self.status.ROOT = str(self.topo.crew)

    def report(self):
        title, lines = self.status.section_git()
        return "\n".join(lines)

    # -- step 1: the report names a stuck primary ------------------------------------------------

    def test_a_primary_that_cannot_fast_forward_is_named_with_its_blocking_commit_and_the_cure(self):
        self.topo.primary_commits_locally()
        self.topo.origin_moves(3)
        self.topo.primary_fetches()
        text = self.report()
        self.assertIn("CANNOT FAST-FORWARD", text)
        self.assertIn("vela V87: the loop wave, never pushed", text, "the blocking commit and its author (named in the subject) are printed")
        self.assertIn("1 local-only", text)
        self.assertIn("behind 3", text)
        self.assertIn("sync argo", text)
        self.assertIn(CURE_MEMORY, text)
        self.assertIn("day", text, "how long the oldest blocking commit has been there")
        self.assertNotIn("git pull --rebase", text, "the report must not hand a shared folder the rebase")

    def test_the_stuck_primary_enters_the_attention_set_the_broadcast_keys_on(self):
        self.topo.primary_commits_locally()
        self.topo.origin_moves(2)
        self.topo.primary_fetches()
        lines, attention = self.status.primary_checkout()
        self.assertIn(("primary-checkout", "diverged"), attention)

    def test_a_primary_that_is_only_behind_is_reported_plainly_and_is_not_attention(self):
        """The negative control for the pair above: behind alone fast-forwards at the next session start."""
        self.topo.origin_moves(2)
        self.topo.primary_fetches()
        text = self.report()
        self.assertIn("primary argo-os", text)
        self.assertIn("behind 2", text)
        self.assertNotIn("CANNOT FAST-FORWARD", text)
        self.assertEqual([], self.status.primary_checkout()[1])

    def test_a_level_primary_is_reported_level_and_is_not_attention(self):
        text = self.report()
        self.assertIn("primary argo-os", text, "the report speaks of the primary even when it is fine: silence was the defect")
        self.assertIn("ahead 0", text)
        self.assertIn("behind 0", text)
        self.assertEqual([], self.status.primary_checkout()[1])

    def test_the_report_run_inside_the_diverged_primary_itself_says_so(self):
        self.topo.primary_commits_locally()
        self.topo.origin_moves(1)
        self.topo.primary_fetches()
        self.status.ROOT = str(self.topo.primary)
        text = self.report()
        self.assertIn("CANNOT FAST-FORWARD", text)
        self.assertIn(("primary-checkout", "diverged"), self.status.primary_checkout()[1])

    def test_a_checkout_that_is_neither_a_crew_clone_nor_the_primary_says_nothing_about_a_primary(self):
        elsewhere = Path(self._tmp.name) / "somewhere-else"
        subprocess.run(["git", "clone", "-q", str(self.topo.origin), str(elsewhere)], check=True, env=ENV, capture_output=True)
        self.status.ROOT = str(elsewhere)
        self.assertEqual(([], []), self.status.primary_checkout())

    def _main(self, json_mode):
        """The real main(), with every section that reads the Studio's own files held still."""
        ss = self.status
        ops = self.topo.crew / "vault" / "studio-ops"        # under ROOT: the report looks for its ops shards there
        ops.mkdir(parents=True, exist_ok=True)
        ss.OPS, ss.ROSTER, ss.LOG = str(ops), str(ops / "roster.json"), str(ops / "log.jsonl")
        Path(ss.ROSTER).write_text(json.dumps({"items": [{"runner": "fixture", "cadence": "daily"}]}))
        recent = (ss.NOW - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        Path(ss.LOG).write_text(json.dumps({"runner": "fixture", "event": "run_complete", "at": recent}) + "\n")
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(sys, "argv", ["status", "--no-emit"] + (["--json"] if json_mode else [])))
            for name in ("section_crew", "section_work", "section_meta", "section_identity", "section_bus", "section_nightly"):
                stack.enter_context(patch.object(ss, name, return_value=(name, ["stable fixture fact"])))
            stack.enter_context(patch.object(ss, "section_disk", return_value=("disk state", ["stable"], [])))
            out = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            self.assertEqual(0, ss.main())
        return out.getvalue()

    def test_the_real_report_carries_a_stuck_primary_in_its_attention_and_its_suggestion(self):
        """main() merges the primary into the attention set the broadcast keys on, and names the right cure for it."""
        self.topo.primary_commits_locally()
        self.topo.origin_moves(2)
        self.topo.primary_fetches()
        data = json.loads(self._main(json_mode=True))
        self.assertIn(["primary-checkout", "diverged"], [list(a) for a in data["attention"]])
        text = self._main(json_mode=False)
        suggestion = [line for line in text.splitlines() if line.strip().startswith("- primary-checkout")]
        self.assertEqual(1, len(suggestion), text)
        self.assertIn("sync argo", suggestion[0])
        self.assertNotIn("run on Mike word", suggestion[0], "the generic suggestion does not fit a stuck folder")

    def test_the_real_report_has_no_primary_attention_when_the_primary_is_level(self):
        data = json.loads(self._main(json_mode=True))
        self.assertNotIn("primary-checkout", [a[0] for a in data["attention"]])

    def test_a_sibling_of_the_same_name_with_another_origin_is_not_the_primary(self):
        other = Path(self._tmp.name) / "other.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(other)], check=True, env=ENV)
        git(self.topo.primary, "remote", "set-url", "origin", str(other))
        self.assertEqual(([], []), self.status.primary_checkout(), "a folder of that name beside the clone is not this Studio's primary")

    def test_a_missing_primary_never_fails_the_report(self):
        import shutil
        shutil.rmtree(self.topo.primary)
        text = self.report()
        self.assertIn("HEAD", text, "the report still prints its own git state")
        self.assertEqual([], self.status.primary_checkout()[1])

    def test_a_primary_whose_git_cannot_be_read_is_reported_as_not_read_and_not_as_nothing(self):
        """A220's should-fix on this gate: the docstring says a primary that cannot be read 'is reported as not read', and the blanket
        `except` returned nothing at all, so a git that hung (the read has a 10-second timeout), a permission error or a corrupt
        object read exactly like 'there is no primary here'. The check that exists to say a folder is wrong must not go quiet when it
        cannot look. It still never raises, and an unreadable primary is NOT the diverged-primary alarm."""
        real = self.status.subprocess.run
        for failure in (subprocess.TimeoutExpired(["git"], 10), PermissionError(13, "Permission denied")):
            with self.subTest(failure=type(failure).__name__):
                def failing(cmd, *a, **k):
                    # fail only the reads aimed at the PRIMARY; the report's own clone must still answer
                    if "-C" in cmd and cmd[cmd.index("-C") + 1] == str(self.topo.primary) and "rev-list" in cmd:
                        raise failure
                    return real(cmd, *a, **k)
                with patch.object(self.status.subprocess, "run", failing):
                    lines, attention = self.status.primary_checkout()
                    report = self.report()
                text = "\n".join(lines)
                self.assertIn("NOT READ", text, "an unreadable primary went unreported")
                self.assertIn(type(failure).__name__, text, "the line must say why it could not read")
                self.assertEqual([], attention, "an unreadable primary is not the diverged-primary alarm")
                self.assertIn("NOT READ", report, "the line must reach the report, not only the function")
                self.assertIn("HEAD", report, "and the report still prints its own git state")


class TheCue(unittest.TestCase):
    """step 2: what tropo-sync tells an agent whose tree cannot fast-forward."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.topo = Topology(self._tmp.name)

    def run_sync(self, root):
        env = {**ENV, "TROPO_ORIGIN": "hook"}
        done = subprocess.run([os.sys.executable, "-B", str(SYNC), "--root", str(root)], capture_output=True, text=True, env=env, timeout=120)
        return done.stdout + done.stderr

    def test_the_diverged_line_keeps_its_counts_and_stops_advising_a_rebase_in_a_shared_folder(self):
        self.topo.primary_commits_locally()
        self.topo.origin_moves(2)
        out = self.run_sync(self.topo.primary)
        self.assertIn("ff-pull: NOT fast-forwarded: 1 unpushed local commit(s) and origin moved 2.", out, "the counts and the opening stay as they were")
        self.assertIn("sync argo", out)
        self.assertIn(CURE_MEMORY, out)
        self.assertIn("other agents", out, "the line says who the advice is NOT for")
        self.assertNotRegex(out, r"Run: git pull --rebase && git push\s*$", "the old unconditional cue is gone")

    def test_a_blocking_modified_file_stops_advising_a_stash_in_a_shared_folder(self):
        commit(self.topo.seed, "shared.txt", "v1\n", "argus A999: add shared.txt")
        git(self.topo.seed, "push", "-q", "origin", "main")
        git(self.topo.primary, "pull", "-q", "--ff-only")
        commit(self.topo.seed, "shared.txt", "v2 from origin\n", "argus A999: change shared.txt")
        git(self.topo.seed, "push", "-q", "origin", "main")
        (self.topo.primary / "shared.txt").write_text("an agent's uncommitted edit\n", encoding="utf-8")
        out = self.run_sync(self.topo.primary)
        self.assertIn("NOT fast-forwarded (a locally modified tracked file", out, "the opening stays as it was")
        self.assertIn("never stash or reset", out)
        self.assertIn(CURE_MEMORY, out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
