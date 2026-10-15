#!/usr/bin/env python3
"""f015be998a98: the event writer and the working-list writer must not mint an id origin already holds.

THE DEFECT, seen twice in one night (T107 at 02:14Z, Argus A209 at 02:10Z). `event_identity.append_stream_event` took
the next id as `max(local_seq) + 1` from the LOCAL stream file, and `list_rows.next_item_id` took `r<max>+1` from the
LOCAL list file. A neighbour's operation on the shared primary rewound the uncommitted tail of a local file, so the next
emit minted an id origin already held; a raw push would have written a duplicate into an append-only stream. Both
cases were caught by a guard in a PUBLISHING script, never by the writer.

THE RULE.
  Stream: if origin/main holds a copy of this stream, the local file must be a PREFIX-EXTENSION of it (every line of
  origin's copy, in order, then local-only lines). A file that is not (rewound, or diverged) never receives a new line:
  the writer refuses, names both line counts, the first line that differs and the way forward, and leaves the file
  byte for byte as it was. The next id is above the highest of local AND origin, and never an id that appears
  anywhere in their union; a duplicate id inside the file is a named refusal.
  Offline or unreadable: warn and proceed from the local maximum. The writer is never refused for lack of a network.
  No origin to compare (not a git Studio, no origin/main, a stream origin has never seen): silent, exactly as before.
  List: the next row id is above the highest of local AND origin, so a rewound list cannot re-mint an id origin holds.

Every case builds a REAL git repository with a real `refs/remotes/origin/main`, so the guard is exercised against
git's own answers, not a stub. Reds at the red commit are ASSERTION or MISSING-MODULE reds: nothing reads origin yet.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

UID = "0123456789abcdef"                      # a 16-hex writer instance
STREAM_REL = f"vault/events/streams/{UID}.jsonl"


def git(root: Path, *args: str, check: bool = True) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
                          capture_output=True, text=True, env=env)
    if check and done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout


def event(seq: int, **extra) -> dict:
    uid = f"evt_{UID}_{seq:08d}"
    return {"specversion": "1.0", "type": "tropo.test", "id": uid, "event_uid": uid, "writer_instance_uid": UID,
            "stream_uid": UID, "local_seq": seq, **extra}


def lines(*seqs: int) -> str:
    return "".join(json.dumps(event(n)) + "\n" for n in seqs)


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="origin-ids-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "vault" / "events" / "streams").mkdir(parents=True)
        (self.root / "vault" / "lists").mkdir(parents=True)

    @property
    def stream(self) -> Path:
        return self.root / STREAM_REL

    def repo(self) -> None:
        git(self.root, "init", "-q", "-b", "main")

    def publish(self, *paths: str) -> None:
        """Commit and make it origin/main, as a fetch of a pushed commit would."""
        git(self.root, "add", "--", *(paths or (".",)))
        git(self.root, "commit", "-q", "-m", "published")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")

    def append(self) -> dict:
        from lib import event_identity
        return event_identity.append_stream_event(self.root, UID, {"type": "tropo.test", "source": "/agents/t"})


class TheStreamExtendsOriginOrItIsNeverWrittenTo(Fixture):
    def test_in_step_the_next_id_is_one_past(self):
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        self.assertEqual(self.append()["event_uid"], f"evt_{UID}_00000004")

    def test_ahead_of_origin_the_next_id_is_above_both(self):
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        self.stream.write_text(lines(1, 2, 3, 4, 5))                       # two unpublished lines of mine
        self.assertEqual(self.append()["event_uid"], f"evt_{UID}_00000006")

    def test_a_rewound_file_is_refused_unchanged_and_the_way_forward_is_named(self):
        from lib import origin_ids
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        self.stream.write_text(lines(1, 2))                                  # a neighbour rewound the tail
        before = self.stream.read_bytes()
        with self.assertRaises(origin_ids.RewoundFile) as raised:
            self.append()
        self.assertEqual(self.stream.read_bytes(), before, "a refused append changed the file")
        text = str(raised.exception)
        for must in ("2 line", "3 line", f"git show origin/main:{STREAM_REL}", "re-emit"):
            self.assertIn(must, text)

    def test_a_diverged_file_is_refused_naming_the_first_line_that_differs(self):
        from lib import origin_ids
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        edited = lines(1, 2, 3).splitlines(keepends=True)
        edited[1] = json.dumps(event(2, extra="rewritten")) + "\n"
        self.stream.write_text("".join(edited) + lines(4))
        before = self.stream.read_bytes()
        with self.assertRaises(origin_ids.RewoundFile) as raised:
            self.append()
        self.assertEqual(self.stream.read_bytes(), before)
        self.assertIn("line 2", str(raised.exception))

    def test_a_duplicate_id_inside_the_file_is_a_named_refusal(self):
        from lib import origin_ids
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        self.stream.write_text(lines(1, 2, 3) + lines(2))                    # an old id reused
        with self.assertRaises(origin_ids.RewoundFile) as raised:
            self.append()
        self.assertIn(f"evt_{UID}_00000002", str(raised.exception))

    def test_an_id_origin_holds_is_never_minted_even_when_local_seq_cannot_say_so(self):
        """A line whose local_seq is missing hides its number from the max; its id is still in the union."""
        self.repo()
        broken = event(4); del broken["local_seq"]
        self.stream.write_text(lines(1, 2, 3) + json.dumps(broken) + "\n")
        self.publish()
        self.assertEqual(self.append()["event_uid"], f"evt_{UID}_00000005")  # max local_seq is 3, so 4 is taken: step over it

    def test_a_stream_whose_ids_skip_a_number_gets_the_highest_id_plus_one(self):
        """A hand repair that drops a line, as the refusal's own way forward tells an operator to, leaves a gap in the
        ids. The next id comes from the highest id the file holds, never from how many lines it holds: ids 1, 2, 4 and 5
        are four lines and the id 5 is taken, so the next is 6, and a line count plus one would mint the 5 again
        (Argus A209's mutation OI3, which stayed green in both allocator suites)."""
        self.repo(); self.stream.write_text(lines(1, 2, 4, 5)); self.publish()
        self.assertEqual(self.append()["event_uid"], f"evt_{UID}_00000006")


class SmallThingsThatWouldHideTheirOwnFailure(Fixture):
    """Gaps the first controls found (OI12, EI2) and two shapes of file the comparison must not call a divergence."""

    def test_a_refusal_does_not_leave_behind_a_file_it_created(self):
        from lib import origin_ids
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        self.stream.unlink()                                                 # the local copy is gone; origin holds it
        with self.assertRaises(origin_ids.RewoundFile):
            self.append()
        self.assertFalse(self.stream.exists(), "a refused append left an empty stream behind")

    def test_a_callers_git_dir_does_not_redirect_the_comparison_to_another_repository(self):
        from lib import origin_ids
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        self.stream.write_text(lines(1, 2))                                  # rewound
        other = Path(tempfile.mkdtemp(prefix="origin-ids-other-")).resolve()
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        git(other, "init", "-q", "-b", "main")
        saved = {k: os.environ.get(k) for k in ("GIT_DIR", "GIT_WORK_TREE")}
        os.environ["GIT_DIR"] = str(other / ".git")                          # a hook or a nested tool leaves this behind
        os.environ["GIT_WORK_TREE"] = str(other)
        try:
            with self.assertRaises(origin_ids.RewoundFile):
                self.append()
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_a_blank_line_inside_the_file_is_not_a_divergence(self):
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        self.stream.write_text(lines(1) + "\n" + lines(2, 3))               # a stray blank line carries no id
        self.assertEqual(self.append()["event_uid"], f"evt_{UID}_00000004")

    def test_crlf_line_endings_on_either_side_are_not_a_divergence(self):
        self.repo(); self.stream.write_bytes(lines(1, 2, 3).replace("\n", "\r\n").encode()); self.publish()
        self.assertEqual(self.append()["event_uid"], f"evt_{UID}_00000004")


class WhatIsNotAnErrorIsNotAWarning(Fixture):
    def append_quietly(self):
        import contextlib, io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            event = self.append()
        return event, err.getvalue()

    def test_not_a_git_studio_is_silent_and_as_before(self):
        self.stream.write_text(lines(1, 2))
        event, err = self.append_quietly()
        self.assertEqual(event["event_uid"], f"evt_{UID}_00000003")
        self.assertEqual(err, "")

    def test_no_origin_ref_is_silent_and_as_before(self):
        self.repo(); self.stream.write_text(lines(1, 2)); git(self.root, "add", "."); git(self.root, "commit", "-q", "-m", "x")
        event, err = self.append_quietly()
        self.assertEqual(event["event_uid"], f"evt_{UID}_00000003")
        self.assertEqual(err, "")

    def test_a_stream_origin_has_never_seen_is_silent_and_as_before(self):
        self.repo(); (self.root / "vault" / "README.md").write_text("x\n"); self.publish()
        self.stream.write_text(lines(1, 2))                                  # new here, absent from origin/main
        event, err = self.append_quietly()
        self.assertEqual(event["event_uid"], f"evt_{UID}_00000003")
        self.assertEqual(err, "")

    def test_a_git_that_cannot_answer_warns_and_proceeds_from_the_local_maximum(self):
        self.repo(); self.stream.write_text(lines(1, 2, 3)); self.publish()
        self.stream.write_text(lines(1, 2, 3, 4))
        saved = os.environ.get("PATH", "")
        os.environ["PATH"] = str(self.root / "no-git-here")                  # git is not found: offline in spirit
        try:
            event, err = self.append_quietly()
        finally:
            os.environ["PATH"] = saved
        self.assertEqual(event["event_uid"], f"evt_{UID}_00000005")
        self.assertIn("could not read origin", err)
        self.assertEqual(err.count("could not read origin"), 1)


class TheListMintsAboveOrigin(Fixture):
    def rows(self, *numbers: int) -> str:
        return "".join(json.dumps({"item_id": f"r{n}", "item_text": f"row {n}", "item_rank": n}) + "\n" for n in numbers)

    def test_a_rewound_list_cannot_remint_an_id_origin_holds(self):
        from lib import origin_ids
        path = self.root / "vault" / "lists" / "aaaa0000aaaa.jsonl"
        self.repo(); path.write_text(self.rows(1, 2, 3, 4, 5)); self.publish()
        path.write_text(self.rows(1, 2, 3))                                  # rewound: r4 and r5 are gone locally
        local_rows = [json.loads(l) for l in path.read_text().splitlines()]
        got = origin_ids.next_row_id(self.root, path, local_rows)
        self.assertEqual(got.item_id, "r6")
        self.assertEqual(got.missing, ["r4", "r5"])

    def test_in_step_and_ahead_are_as_before(self):
        from lib import origin_ids
        path = self.root / "vault" / "lists" / "aaaa0000aaaa.jsonl"
        self.repo(); path.write_text(self.rows(1, 2, 3)); self.publish()
        rows = [json.loads(l) for l in path.read_text().splitlines()]
        self.assertEqual(origin_ids.next_row_id(self.root, path, rows).item_id, "r4")
        path.write_text(self.rows(1, 2, 3, 4, 5))
        rows = [json.loads(l) for l in path.read_text().splitlines()]
        got = origin_ids.next_row_id(self.root, path, rows)
        self.assertEqual((got.item_id, got.missing), ("r6", []))

    def test_no_origin_is_as_before(self):
        from lib import origin_ids
        path = self.root / "vault" / "lists" / "aaaa0000aaaa.jsonl"
        path.write_text(self.rows(1, 2))
        rows = [json.loads(l) for l in path.read_text().splitlines()]
        got = origin_ids.next_row_id(self.root, path, rows)
        self.assertEqual((got.item_id, got.missing), ("r3", []))


if __name__ == "__main__":
    unittest.main()
