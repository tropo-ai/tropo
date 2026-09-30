"""f0153556a395: `tropo-navblock-strip.py --install` in a git worktree.

A `git worktree add` checkout has no config of its own. The installer, run in one,
registered that worktree's copy of the filter in the MAIN checkout's .git/config and
printed "LOCAL only". Removing the worktree then broke git for every checkout of the
repository. Measured by talos-t94: with the registered script gone, `git add` on a filtered
file dies with "fatal: the remote end hung up unexpectedly" (rc 128), nothing staged.

Every test runs the real tool, copied into a throwaway repository, with GIT_* scrubbed and
no global or system git config. The fixture asserts its own git directory is inside its
temp folder before anything runs: a git fixture that leaks into the shared checkout is how
this Studio once had its .git/config flipped bare for forty minutes (f0158f934b60).

WHAT TURNS EACH TEST RED (the evidence harness beside this task's build runs each):
  linked-worktree detection removed        -> the worktree-install tests and the end-to-end one
  equality with the main copy -> "within"  -> the nested-worktree test
  the dangling-script check removed        -> test_verify_fails_when_the_registered_script_is_gone
  the linked-worktree warning removed      -> test_verify_warns_on_a_script_inside_a_linked_worktree
  the message names the checkout's folder  -> the worktree-install test (it names the main's file)
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REAL_TOOLS = Path(__file__).resolve().parents[1]
TOOL = "tropo-navblock-strip.py"
HEADER = "tropo-generate-relations-header.py"
KEY = "filter.navblockstrip.process"
NAV = "<!-- nav-block:start -->\nderived, never committed\n<!-- nav-block:end -->\n"

ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    cp = subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                         *args], cwd=str(cwd), capture_output=True, text=True, env=ENV, timeout=120)
    if check and cp.returncode != 0:
        raise AssertionError(f"fixture git {args} failed ({cp.returncode}): {cp.stderr}")
    return cp


class InstallAcrossWorktrees(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="navblock-wt-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.main = self.tmp / "main"
        tools = self.main / "vault" / "tools"
        tools.mkdir(parents=True)
        for name in (TOOL, HEADER):
            shutil.copy2(REAL_TOOLS / name, tools / name)
        (self.main / "vault" / "files").mkdir()
        (self.main / "vault" / "files" / "a.md").write_text("a\n", encoding="utf-8")
        (self.main / ".gitattributes").write_text("vault/files/*.md filter=navblockstrip\n", encoding="utf-8")
        git(self.main, "init", "-q", "-b", "main")
        git(self.main, "add", ".gitattributes", "vault")
        git(self.main, "commit", "-q", "-m", "base")
        common = (self.main / git(self.main, "rev-parse", "--git-common-dir").stdout.strip()).resolve()
        self.assertTrue(common.is_relative_to(self.tmp), f"fixture git dir escaped its temp folder: {common}")
        # The filter's imports, beside the main copy only (untracked): the registered copy
        # has to be able to run, and only the main copy is ever meant to be registered.
        (tools / "lib").symlink_to(REAL_TOOLS / "lib", target_is_directory=True)
        self.wt = self.tmp / "wt"
        git(self.main, "worktree", "add", "-q", str(self.wt))

    # ---- helpers -----------------------------------------------------------------------

    def run_tool(self, checkout: Path, flag: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(checkout / "vault" / "tools" / TOOL), flag],
                              cwd=str(checkout), capture_output=True, text=True, env=ENV, timeout=120)

    def registered(self, checkout: Path = None) -> str:
        return git(checkout or self.main, "config", "--get", KEY, check=False).stdout.strip()

    def command_for(self, checkout: Path) -> str:
        script = (checkout / "vault" / "tools" / TOOL).resolve()
        return f"python3 {shlex.quote(str(script))} --process"

    def config_bytes(self) -> bytes:
        return (self.main / ".git" / "config").read_bytes()

    # ---- --install ---------------------------------------------------------------------

    def test_install_in_the_main_checkout_registers_its_own_copy(self):
        """The control: the unchanged path, so a red below is the worktree logic's."""
        proc = self.run_tool(self.main, "--install")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.registered(), self.command_for(self.main))

    def test_install_in_a_linked_worktree_registers_the_main_checkouts_copy(self):
        proc = self.run_tool(self.wt, "--install")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.registered(), self.command_for(self.main))
        self.assertNotIn(str(self.wt), self.registered())
        self.assertIn(str((self.main / ".git" / "config").resolve()), proc.stdout,
                      "the message names the file git actually wrote, not the worktree's folder")
        self.assertIn("shared by every worktree", proc.stdout)

    def test_install_in_a_linked_worktree_writes_nothing_when_the_main_copy_is_registered(self):
        self.assertEqual(self.run_tool(self.main, "--install").returncode, 0)
        before = self.config_bytes()
        proc = self.run_tool(self.wt, "--install")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Nothing written", proc.stdout)
        self.assertEqual(self.config_bytes(), before)

    def test_install_in_a_linked_worktree_repairs_a_registration_into_another_worktree(self):
        wt2 = self.tmp / "wt2"
        git(self.main, "worktree", "add", "-q", str(wt2))
        git(self.main, "config", KEY, self.command_for(wt2))
        proc = self.run_tool(self.wt, "--install")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.registered(), self.command_for(self.main))

    def test_a_worktree_inside_the_main_folder_is_not_mistaken_for_the_main_copy(self):
        """Claude Code can put worktrees under the main checkout (.claude/worktrees/...), so
        a registered script "within the main checkout's folder" may be a worktree's copy."""
        nested = self.main / ".claude" / "worktrees" / "n"
        git(self.main, "worktree", "add", "-q", str(nested))
        git(self.main, "config", KEY, self.command_for(nested))
        proc = self.run_tool(nested, "--install")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("Nothing written", proc.stdout)
        self.assertEqual(self.registered(), self.command_for(self.main))

    def test_install_refuses_in_a_worktree_when_the_main_checkout_has_no_copy(self):
        (self.main / "vault" / "tools" / TOOL).unlink()
        proc = self.run_tool(self.wt, "--install")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("would break git for every checkout", proc.stderr)
        self.assertEqual(self.registered(), "", "nothing may be registered")

    def test_removing_the_worktree_after_its_install_leaves_git_working_in_main(self):
        """The harm itself, end to end: install from the worktree, remove the worktree, and
        stage a file in main. The staged blob must be stripped, which proves the filter RAN
        (a green add with the filter silently skipped would prove nothing)."""
        self.assertEqual(self.run_tool(self.wt, "--install").returncode, 0)
        git(self.main, "worktree", "remove", "--force", str(self.wt))
        target = self.main / "vault" / "files" / "b.md"
        target.write_text("# b\n\n" + NAV + "body\n", encoding="utf-8")
        added = git(self.main, "add", "vault/files/b.md", check=False)
        self.assertEqual(added.returncode, 0, f"git add died in main: {added.stderr}")
        staged = git(self.main, "show", ":vault/files/b.md").stdout
        self.assertNotIn("nav-block:start", staged, "the filter did not run")
        self.assertIn("body", staged)

    def test_a_clone_installs_its_own_copy_and_leaves_its_origin_alone(self):
        clone = self.tmp / "clone"
        git(self.tmp, "clone", "-q", str(self.main), str(clone))
        before = self.config_bytes()
        proc = self.run_tool(clone, "--install")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.registered(clone), self.command_for(clone))
        self.assertEqual(self.config_bytes(), before, "a clone's install never touches its origin")

    # ---- --verify-install --------------------------------------------------------------

    def test_verify_fails_when_the_registered_script_is_gone(self):
        git(self.main, "config", KEY, f"python3 {shlex.quote(str(self.tmp / 'gone' / TOOL))} --process")
        proc = self.run_tool(self.main, "--verify-install")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("does not exist", proc.stderr)

    def test_verify_warns_on_a_script_inside_a_linked_worktree(self):
        git(self.main, "config", KEY, self.command_for(self.wt))
        proc = self.run_tool(self.main, "--verify-install")
        self.assertEqual(proc.returncode, 0, "a working registration still passes")
        self.assertIn("[WARN]", proc.stderr)
        self.assertIn(str(self.wt), proc.stderr)

    def test_verify_passes_quietly_on_the_main_copy(self):
        self.assertEqual(self.run_tool(self.main, "--install").returncode, 0)
        proc = self.run_tool(self.main, "--verify-install")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[PASS]", proc.stdout)
        self.assertNotIn("[WARN]", proc.stderr)


if __name__ == "__main__":
    unittest.main()
