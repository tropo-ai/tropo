#!/usr/bin/env python3
"""f015be998a98, through the real callers: `tropo-emit-event.py` and `tropo-list.py add`.

The library cases live in test_origin_ids_f015be998a98.py. This file runs the two PRODUCTION ENTRY POINTS in a
scratch Studio that is a real git repository with a real `refs/remotes/origin/main`, because a guard on a library
function proves nothing about the door people walk through (the pin: test the production entry point in the crew's
real topology). Both doors must refuse a file that origin has moved past, name why, and leave the file byte for byte
as it was; and neither may change what it did before when origin is in step, behind, absent or unreadable.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parents[2]
sys.path[:0] = [str(TESTS), str(TESTS.parent)]

import test_event_ledger_distributed_identity as ledger  # noqa: E402  (the streams-enabled fixture it already owns)
from test_list_first_build import ListStudio  # noqa: E402


def git(root: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
                          capture_output=True, text=True, env=env)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout


def publish(root: Path, *paths: str) -> None:
    """Commit just these paths and point origin/main at the commit, as a fetch of a push would."""
    git(root, "add", "--", *paths)
    git(root, "commit", "-q", "-m", "published")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")


class EmitStudio(unittest.TestCase):
    """A streams-enabled Studio in a real git repo, with the real emit tool and its lib/ copied in."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="origin-ids-emit-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "studio"
        ledger._prepare_clone(self.root)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "legacy epoch")
        ledger._write_cutover_marker(self.root, git(self.root, "rev-parse", "HEAD").strip())
        tools = self.root / "vault" / "tools"
        tools.mkdir(parents=True)
        for script in (ROOT / "vault" / "tools").glob("*.py"):
            shutil.copy2(script, tools / script.name)
        shutil.copytree(ROOT / "vault" / "tools" / "lib", tools / "lib")

    def emit(self, body: str = "x", *, path: str | None = None) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
        if path is not None:
            env["PATH"] = path
        return subprocess.run(
            [sys.executable, "-B", str(self.root / "vault" / "tools" / "tropo-emit-event.py"),
             "--type", "tropo.broadcast.crew", "--source", "/systems/probe", "--source-uid", "abcd1234",
             "--lifecycle", "ephemeral", "--data", json.dumps({"body": body})],
            cwd=self.root, capture_output=True, text=True, env=env)

    def emit_ok(self, n: int) -> list[str]:
        ids = []
        for i in range(n):
            done = self.emit(f"e{i}")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            ids.append(json.loads(done.stdout)["event_uid"])
        return ids

    @property
    def stream(self) -> Path:
        found = sorted((self.root / "vault" / "events" / "streams").glob("*.jsonl"))
        self.assertEqual(len(found), 1, found)
        return found[0]

    @property
    def rel(self) -> str:
        return self.stream.relative_to(self.root).as_posix()

    def seq_of(self, event_uid: str) -> int:
        return int(event_uid.rsplit("_", 1)[1])


class EmitDoor(EmitStudio):
    def test_in_step_with_origin_the_next_id_is_one_past(self):
        self.emit_ok(3); publish(self.root, self.rel)
        self.assertEqual(self.seq_of(self.emit_ok(1)[0]), 4)

    def test_ahead_of_origin_the_next_id_is_one_past_the_local_file(self):
        self.emit_ok(3); publish(self.root, self.rel)
        self.emit_ok(2)
        self.assertEqual(self.seq_of(self.emit_ok(1)[0]), 6)

    def test_no_origin_ref_emits_as_before_and_says_nothing_about_origin(self):
        ids = self.emit_ok(2)
        done = self.emit("again")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.seq_of(ids[-1]) + 1, self.seq_of(json.loads(done.stdout)["event_uid"]))
        self.assertNotIn("origin", done.stderr)

    def test_a_rewound_stream_is_refused_by_the_real_door_and_nothing_is_written(self):
        self.emit_ok(3); publish(self.root, self.rel)
        kept = self.stream.read_text().splitlines(keepends=True)[:2]
        self.stream.write_text("".join(kept))                                # a neighbour rewound the tail
        before = self.stream.read_bytes()
        done = self.emit("must not be written")
        self.assertNotEqual(done.returncode, 0, "the emit door minted an id origin already holds:\n" + done.stdout)
        self.assertEqual(self.stream.read_bytes(), before, "a refused emit changed the stream")
        self.assertTrue(done.stderr.startswith("ERROR:"), done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        for must in ("2 line", "3 line", f"git show origin/main:{self.rel}", "re-emit"):
            self.assertIn(must, done.stderr)
        self.assertEqual(done.stdout.strip(), "", "a refused emit printed an event id")

    # No "git cannot answer" case at THIS door, on purpose: with git off the PATH the emit tool already stops in its own
    # cutover check ("this Studio carries .git but the git executable cannot run"), before any id is taken. That branch
    # of the allocator is reached by the library caller in test_origin_ids_f015be998a98.py and by the list door below.


class ListDoor(unittest.TestCase):
    """`tropo-list.py add` in the Studio fixture the list suite already uses, made a git repository."""

    def setUp(self) -> None:
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        git(self.root, "init", "-q", "-b", "main")
        made = self.tool("new", "--title", "Origin fixture", "--as", "fixture-agent")
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        self.uid = made.stdout.splitlines()[0].split()[2]
        self.data = self.root / "vault" / "lists" / f"{self.uid}.jsonl"
        self.rel = self.data.relative_to(self.root).as_posix()

    def tool(self, *argv: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
        return subprocess.run([sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), *argv],
                              cwd=self.root, capture_output=True, text=True, env=env)

    def add(self, text: str, *extra: str) -> subprocess.CompletedProcess:
        return self.tool("add", self.uid, "--text", text, "--as", "fixture-agent", *extra)

    def ids(self) -> list[str]:
        return [json.loads(line)["item_id"] for line in self.data.read_text().splitlines() if line.strip()]

    def add_ok(self, n: int) -> None:
        for i in range(n):
            done = self.add(f"row {i}")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_in_step_and_ahead_are_as_before(self):
        self.add_ok(3); publish(self.root, self.rel)
        self.add_ok(1)
        self.assertEqual(self.ids(), ["r1", "r2", "r3", "r4"])
        self.add_ok(1)
        self.assertEqual(self.ids()[-1], "r5")

    def test_no_origin_ref_is_as_before(self):
        self.add_ok(2)
        self.assertEqual(self.ids(), ["r1", "r2"])

    def test_a_rewound_list_is_refused_by_the_real_door_and_nothing_is_written(self):
        self.add_ok(3); publish(self.root, self.rel)
        kept = self.data.read_text().splitlines(keepends=True)[:2]
        self.data.write_text("".join(kept))                                  # r3 is gone locally, origin holds it
        before = self.data.read_bytes()
        done = self.add("must not be written")
        self.assertNotEqual(done.returncode, 0, "the list door re-minted an id origin holds:\n" + done.stdout)
        self.assertEqual(self.data.read_bytes(), before, "a refused add changed the list")
        self.assertIn("r3", done.stdout + done.stderr)
        self.assertIn(f"git show origin/main:{self.rel}", done.stdout + done.stderr)
        self.assertNotIn("Traceback", done.stdout + done.stderr)

    def test_an_explicit_id_origin_holds_is_refused_too(self):
        self.add_ok(3); publish(self.root, self.rel)
        self.data.write_text("".join(self.data.read_text().splitlines(keepends=True)[:2]))
        before = self.data.read_bytes()
        done = self.add("typed id", "--item-id", "r3")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.data.read_bytes(), before)

    def test_an_unreadable_origin_warns_and_the_add_still_goes_in(self):
        self.add_ok(3); publish(self.root, self.rel)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
        env["PATH"] = str(self.root / "no-git-here")
        done = subprocess.run([sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), "add", self.uid,
                               "--text", "offline", "--as", "fixture-agent"],
                              cwd=self.root, capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.ids()[-1], "r4")
        self.assertEqual((done.stdout + done.stderr).count("could not read origin"), 1, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
