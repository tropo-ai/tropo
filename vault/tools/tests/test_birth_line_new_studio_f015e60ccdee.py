"""f015e60ccdee: a new Studio's first real birth, from a built box through its first recovery.

Real package build, real setup (`--po`, the founder, the bootstrap broadcast, the first-agent offer, `--accept cal`),
then the one thing only the owner does: put the folder in git and push it. Nothing here commits or pushes for the
tools after that. Argus A228, evt_b51c083be28ac6fe_00004173.

    python3 -B -m pytest vault/tools/tests/test_birth_line_new_studio_f015e60ccdee.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parents[1])]
from vault.tools.tests import test_companion_genesis_and_boot as genesis  # noqa: E402

LOG = "vault/events/00-events.jsonl"


class ANewStudiosFirstBirth(unittest.TestCase):
    """Borrows the package fixture's helpers without inheriting (and re-running) its own tests."""
    @classmethod
    def setUpClass(cls):
        genesis.BuiltW6Package.setUpClass()

    @classmethod
    def tearDownClass(cls):
        genesis.BuiltW6Package.tearDownClass()

    def setUp(self):
        self.box = genesis.BuiltW6Package("test_genesis_offline")

    def run_in(self, studio, *args):
        env = {k: v for k, v in os.environ.items()  # this session's own bindings are not the new Studio's
               if not k.startswith(("GIT_", "TROPO_", "CLAUDE_ENV_"))}
        return subprocess.run(list(args), cwd=str(studio), capture_output=True, text=True, timeout=600,
                              stdin=subprocess.DEVNULL, env=env)

    def tool(self, studio, name, *args, code=0):
        done = self.run_in(studio, sys.executable, f"vault/tools/{name}", *args)
        self.assertEqual(code, done.returncode, f"{name} {args}: {done.stdout[-600:]}{done.stderr[-600:]}")
        return done

    def git(self, studio, *args):
        done = self.run_in(studio, "git", *args)
        self.assertEqual(0, done.returncode, f"git {args}: {done.stderr}")
        return done.stdout

    def log(self, text):
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def set_up(self, name):
        studio = self.box.fixture_studio(name, po_fixture=False)
        self.box.first_boot(studio)
        self.tool(studio, "tropo-genesis-companions.py", "--studio", ".", "--po")
        self.box.mint_founder(studio)
        for kind, headline in (("tropo.broadcast.crew", "studio bootstrapped"), ("tropo.message.sent", "first offer")):
            self.tool(studio, "tropo-emit-event.py", "--type", kind, "--source", "/agents/po", "--as", "po",
                      "--lifecycle", "evergreen", "--data", json.dumps({"headline": headline, "body": "b"}))
        done, _payload = self.box.run_genesis(studio, accept="cal")
        self.assertEqual(0, done.returncode, done.stderr[-800:])
        self.assertFalse((studio / ".git").exists(), "setup leaves a plain folder")
        return studio

    def owner_first_push(self, studio, *, leave_out=()):
        remote = studio.parent / (studio.name + "-remote.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
        self.git(studio, "init", "-q", "-b", "main")
        self.git(studio, "config", "user.email", "owner@example.com")
        self.git(studio, "config", "user.name", "owner")
        self.git(studio, "remote", "add", "origin", str(remote))
        self.git(studio, "add", "-A")
        for path in leave_out:
            self.git(studio, "rm", "-q", "--cached", path)
        self.git(studio, "commit", "-q", "-m", "my studio")
        self.git(studio, "push", "-q", "-u", "origin", "main")

    def claim(self, studio):
        done = self.tool(studio, "tropo-lineage.py", "born", "--agent", "cal", "--by", "owner")
        return json.loads(done.stdout.splitlines()[0])

    def test_setup_then_first_push_then_first_birth_and_recovery_are_all_sent(self):
        studio = self.set_up("new-studio")
        self.owner_first_push(studio)
        born = self.claim(studio)
        self.assertFalse([note for note in born["notes"] if "NOT SENT" in note], born)
        generation = born["generation"]

        def births(text):
            return [e["id"] for e in self.log(text) if e.get("source") == "/agents/cal"
                    and (e.get("data") or {}).get("t") == "born"]
        here = births((studio / LOG).read_text())
        self.assertEqual(2, len(here), "the setup's placeholder birth and the real one")
        self.git(studio, "fetch", "-q")
        self.assertEqual(here, births(self.git(studio, "show", f"origin/main:{LOG}")))

        opened = self.tool(studio, "tropo-boot-run.py", "open", "--agent", "cal", "--generation", generation)
        folder = next(line.split()[-1] for line in opened.stdout.splitlines() if line.strip().startswith("run:"))
        self.tool(studio, "tropo-boot-run.py", "close", "--agent", "cal", "--generation", generation)
        recover = ("--agent", "cal", "--generation", generation, "--activation-run", folder, "--json")
        self.run_in(studio, sys.executable, "vault/tools/tropo-compact-continue.py", *recover)
        done = self.run_in(studio, sys.executable, "vault/tools/tropo-compact-continue.py", *recover, "--attest")
        said = json.loads(done.stdout)
        self.assertEqual((0, "emitted"), (done.returncode, said.get("broadcast")), said)

    def test_a_first_push_that_leaves_the_log_out_is_said_at_the_first_birth(self):
        """The one case left: the owner publishes the Studio without its event log."""
        studio = self.set_up("log-left-out")
        self.owner_first_push(studio, leave_out=(LOG,))
        born = self.claim(studio)
        [note] = [note for note in born["notes"] if "NOT SENT" in note]
        self.assertIn("may not travel", note)


if __name__ == "__main__":
    unittest.main()
