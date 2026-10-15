#!/usr/bin/env python3
"""f015e595b56b: fetch, integrate and drain was a sentence agents follow and a hook only
Claude runs. `tropo-sync.py` is the one portable command, and it must not print a quiet
LOCAL bus as if it were current when the checkout is behind origin.

The fixtures are REAL: a bare remote, two real clones (an author and a reader), real
`git`, the real `tropo-sync.py`, `tropo-check-events.py` and `lib/` copied into every
clone. Only the work-view renderer is a stub that records how the refresh was called
(the real renderer through a real hook is the C5 suite's job, and stays its job).

Each check that matters is a plain function so it can be run twice: against the real
tool, where it must pass, and under a MUTATION of the mechanism it names, where it must
FAIL. The mutations are named where they are applied.
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
HOOK = ROOT / ".claude" / "hooks" / "ff-pull-origin.sh"

PARTY, AGENT_ROOT = "aaaaaaaa", "bbbbbbbb"
STREAM = "1111111111111111"

STUB_RENDERER = '''#!/usr/bin/env python3
import json, sys
argv = sys.argv[1:]
root = argv[argv.index("--studio-root") + 1]
with open(root + "/refresh-calls.jsonl", "a") as fh:
    fh.write(json.dumps(argv) + "\\n")
print("refresh scheduled (stub)")
'''


#: tropo-sync.py is wrapped in the tool-call log (dev-spec f0159d2e3913; task f01532ac7ba0). The log is redirected here, with the
#: test origin, so a call leaves a fixture clone untouched (an unwrapped clone has no machine id yet, and the wrapper would
#: otherwise create `.tropo-studio/` in it): these checks are about what the tool itself writes.
_TELEMETRY = tempfile.mkdtemp(prefix="sync-telemetry-")
atexit.register(shutil.rmtree, _TELEMETRY, True)


def _env():
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") and k not in ("TROPO_TELEMETRY_ROOT", "TROPO_ORIGIN")}
    env.update(TROPO_TELEMETRY_ROOT=_TELEMETRY, TROPO_ORIGIN="test")
    return env


def git(cwd, *args, check=True):
    r = subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
        cwd=str(cwd), env=_env(), capture_output=True, text=True, timeout=120,
    )
    if check and r.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), r.stderr))
    return r


def make_event(seq, subject, headline, reply_required=False):
    """A real CloudEvents line in the shape lib.event_identity reads."""
    uid = "evt_%s_%08d" % (STREAM, seq)
    return json.dumps({
        "specversion": "1.0", "type": "tropo.message.sent", "source": "/agents/bob",
        "time": "2026-10-03T12:00:%02dZ" % (seq % 60), "source_uid": "cccccccc",
        "lifecycle": "evergreen", "subject": subject, "id": uid, "event_uid": uid,
        "writer_instance_uid": STREAM, "stream_uid": STREAM, "local_seq": str(seq),
        "data": {"from": "bob", "to": "alice", "headline": headline, "body": headline,
                 "reply_required": reply_required},
    })


def build_seed(dest: Path) -> Path:
    """A minimal studio: the real tools (no tests), one agent, one benign event."""
    seed = dest / "seed"
    shutil.copytree(TOOLS, seed / "vault" / "tools",
                    ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc"))
    (seed / "vault" / "tools" / "tropo-render-roadmap.py").write_text(STUB_RENDERER)
    (seed / "vault" / "agents").mkdir(parents=True)
    (seed / "vault" / "agents" / "aaaa0001.md").write_text(
        "---\nuid: aaaa0001\nagent: alice\nparty_uid: %s\nagent_root_uid: %s\n---\n# Alice\n" % (PARTY, AGENT_ROOT))
    (seed / "vault" / "events" / "streams").mkdir(parents=True)
    (seed / "vault" / "events" / "streams" / (STREAM + ".jsonl")).write_text(
        make_event(1, "dddddddd", "unrelated") + "\n")
    (seed / ".tropo" / "flags").mkdir(parents=True)
    (seed / ".tropo" / "flags" / "resident.json").write_text(json.dumps({"agent": "alice"}))
    (seed / "notes.txt").write_text("shared line\n")
    (seed / ".gitignore").write_text("refresh-calls.jsonl\n__pycache__/\n")
    git(seed, "init", "-q", "-b", "main")
    git(seed, "add", ".")
    git(seed, "commit", "-qm", "seed")
    return seed


class Fixture(object):
    """seed -> bare remote -> author clone + reader clone, rebuilt per test from a
    pre-built bare remote (built once per class)."""

    base_remote = None
    _tmp = None

    @classmethod
    def build_once(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name)
        seed = build_seed(base)
        cls.base_remote = base / "base.git"
        git(base, "clone", "-q", "--bare", str(seed), str(cls.base_remote))

    @classmethod
    def drop(cls):
        if cls._tmp:
            cls._tmp.cleanup()

    def __init__(self, tmp: Path):
        self.remote = tmp / "remote.git"
        shutil.copytree(self.base_remote, self.remote)
        self.author = tmp / "author"
        self.reader = tmp / "reader"
        git(tmp, "clone", "-q", str(self.remote), str(self.author))
        git(tmp, "clone", "-q", str(self.remote), str(self.reader))

    def author_pushes_event(self, seq, headline, reply_required=False, extra_file=None):
        stream = self.author / "vault" / "events" / "streams" / (STREAM + ".jsonl")
        with stream.open("a") as fh:
            fh.write(make_event(seq, PARTY, headline, reply_required) + "\n")
        paths = ["vault/events/streams/%s.jsonl" % STREAM]
        if extra_file:
            (self.author / extra_file[0]).write_text(extra_file[1])
            paths.append(extra_file[0])
        git(self.author, "add", *paths)
        git(self.author, "commit", "-qm", "event %d" % seq)
        git(self.author, "push", "-q", "origin", "main")

    def refresh_calls(self, clone=None):
        f = (clone or self.reader) / "refresh-calls.jsonl"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []


def sync(clone: Path, *args, mutation=None, env=None):
    """Run the clone's own tropo-sync.py. `mutation` is Python source run after import
    and before main(), so a control can remove a mechanism in a subprocess."""
    tool = clone / "vault" / "tools" / "tropo-sync.py"
    if mutation is None:
        argv = [sys.executable, str(tool), "--as", "alice", *args]
    else:
        driver = (
            "import importlib.util, sys\n"
            "spec = importlib.util.spec_from_file_location('ts', %r)\n"
            "ts = importlib.util.module_from_spec(spec); sys.modules['ts'] = ts; spec.loader.exec_module(ts)\n"
            "%s\n"
            "sys.exit(ts.main(%r))\n" % (str(tool), mutation, ["--as", "alice", *args])
        )
        argv = [sys.executable, "-c", driver]
    return subprocess.run(argv, cwd=str(clone), env=env if env is not None else _env(), capture_output=True, text=True, timeout=300)


# ---------------------------------------------------------------------------
# The checks (plain functions, so a control can run them under a mutation)
# ---------------------------------------------------------------------------


def check_refresh_runs_after_integrating(fx: Fixture, **kw):
    fx.author_pushes_event(2, "hello", reply_required=True)
    out = sync(fx.reader, **kw)
    assert out.returncode == 0, (out.returncode, out.stdout, out.stderr)
    assert "ff-pull: fast-forwarded 1 commit(s)" in out.stdout, out.stdout
    calls = fx.refresh_calls()
    assert len(calls) == 1, ("the registered refresh did not run", calls, out.stdout)
    assert "--not-integrated" not in calls[0] and "--fetch-succeeded" in calls[0], calls


def check_stale_bus_shows_what_origin_holds(fx: Fixture, **kw):
    git(fx.reader, "commit", "--allow-empty", "-qm", "local, unpushed")
    fx.author_pushes_event(2, "you were asked a question", reply_required=True)
    out = sync(fx.reader, **kw)
    assert out.returncode == 1, (out.returncode, out.stdout)
    assert "ff-pull: NOT fast-forwarded: 1 unpushed local commit(s) and origin moved 1." in out.stdout, out.stdout
    assert "bus: STALE LOCAL VIEW" in out.stdout, out.stdout
    assert "origin has 1 new for alice, 1 reply_required unanswered" in out.stdout, out.stdout
    assert "show 0 and 0" in out.stdout, out.stdout


class TropoSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Fixture.build_once()

    @classmethod
    def tearDownClass(cls):
        Fixture.drop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    # -- the sequence, state by state -----------------------------------------

    def test_a_current_checkout_says_so_and_refreshes(self):
        out = sync(self.fx.reader)
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertIn("ff-pull: current at", out.stdout)
        self.assertIn("bus: quiet", out.stdout)
        self.assertEqual(1, len(self.fx.refresh_calls()))

    def test_a_behind_checkout_fast_forwards_and_reports_the_bus_from_it(self):
        check_refresh_runs_after_integrating(self.fx)
        out = sync(self.fx.reader)  # second run: already current, bus now holds the event
        self.assertIn("bus: 1 new for alice, 1 reply_required unanswered", out.stdout)

    def test_the_fast_forward_moves_head_to_origin_and_nothing_else(self):
        self.fx.author_pushes_event(2, "hello")
        before = git(self.fx.reader, "rev-parse", "HEAD").stdout.strip()
        sync(self.fx.reader)
        after = git(self.fx.reader, "rev-parse", "HEAD").stdout.strip()
        origin = git(self.fx.reader, "rev-parse", "origin/main").stdout.strip()
        self.assertNotEqual(before, after)
        self.assertEqual(origin, after)

    def test_a_checkout_with_unpushed_commits_is_labelled_and_not_current(self):
        check_stale_bus_shows_what_origin_holds(self.fx)
        calls = self.fx.refresh_calls()
        self.assertEqual(1, len(calls))
        self.assertIn("--not-integrated", calls[0], "a not-integrated refresh must say so")

    def test_the_old_reader_calls_the_same_state_quiet_and_that_is_the_defect(self):
        """THE PAIR. The same checkout, the same moment: the production count says
        `bus: quiet` because it reads local streams; the new tool shows the message."""
        git(self.fx.reader, "commit", "--allow-empty", "-qm", "local, unpushed")
        self.fx.author_pushes_event(2, "you were asked a question", reply_required=True)
        old = subprocess.run(
            [sys.executable, str(self.fx.reader / "vault/tools/tropo-check-events.py"), "--as", "alice", "--count-only"],
            cwd=str(self.fx.reader), env=_env(), capture_output=True, text=True)
        self.assertEqual("bus: quiet", old.stdout.strip(), "the control must reproduce the false silence")
        new = sync(self.fx.reader)
        self.assertNotIn("bus: quiet", new.stdout)
        self.assertIn("1 reply_required unanswered", new.stdout)

    def test_a_local_edit_that_origin_also_changed_blocks_the_integrate_and_survives(self):
        (self.fx.reader / "notes.txt").write_text("my local edit\n")
        self.fx.author_pushes_event(2, "hello", extra_file=("notes.txt", "origin edit\n"))
        head = git(self.fx.reader, "rev-parse", "HEAD").stdout.strip()
        out = sync(self.fx.reader)
        self.assertEqual(1, out.returncode)
        self.assertIn("NOT fast-forwarded (a locally modified tracked file", out.stdout)
        self.assertIn("ff-pull: git said:", out.stdout)
        self.assertIn("bus: STALE LOCAL VIEW", out.stdout)
        self.assertEqual("my local edit\n", (self.fx.reader / "notes.txt").read_text(), "a local edit was touched")
        self.assertEqual(head, git(self.fx.reader, "rev-parse", "HEAD").stdout.strip(), "HEAD moved")

    def test_origin_bus_lists_the_messages_and_writes_nothing_into_the_tree(self):
        git(self.fx.reader, "commit", "--allow-empty", "-qm", "local, unpushed")
        self.fx.author_pushes_event(2, "the repair instruction", reply_required=True)
        status_before = git(self.fx.reader, "status", "--porcelain").stdout
        files_before = sorted(p.name for p in (self.fx.reader / "vault/events/streams").iterdir())
        out = sync(self.fx.reader, "--origin-bus")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertIn("1 of them not in your local streams", out.stdout)
        self.assertIn("the repair instruction", out.stdout)
        self.assertIn("[reply_required]", out.stdout)
        self.assertEqual(status_before, git(self.fx.reader, "status", "--porcelain").stdout)
        self.assertEqual(files_before, sorted(p.name for p in (self.fx.reader / "vault/events/streams").iterdir()))

    def test_a_live_origin_bus_call_writes_only_its_two_bookkeeping_files_and_says_so(self):
        """Task f01532ac7ba0 (Argus 3366 and 3370): `--origin-bus` printed "nothing was written to this tree", and that was true until the
        tool was wrapped in the tool-call log (dev-spec f0159d2e3913). A LIVE call (no telemetry root, no test origin) now appends its
        own entry under .tropo-studio/tool-log/ and, in a checkout with no machine id yet, writes that id
        (.tropo-studio/event-writer-instance.json). Those two are tool_log's own OBSERVATIONAL_PATHS, the sentence names both, and
        nothing else is written."""
        sys.path.insert(0, str(TOOLS))
        try:
            from lib import tool_log
        finally:
            sys.path.remove(str(TOOLS))
        self.fx.author_pushes_event(2, "the repair instruction", reply_required=True)
        live = {k: v for k, v in _env().items() if k not in ("TROPO_TELEMETRY_ROOT", "TROPO_ORIGIN")}
        before = set(git(self.fx.reader, "status", "--porcelain", "--untracked-files=all").stdout.splitlines())
        out = sync(self.fx.reader, "--origin-bus", env=live)
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        for named in ("this call's own tool-log entry under .tropo-studio/tool-log/",
                      "its machine id file .tropo-studio/event-writer-instance.json"):
            self.assertIn(named, out.stdout, "the sentence does not name: %s" % named)
        self.assertIn("(nothing was written to this tree but ", out.stdout)
        after = set(git(self.fx.reader, "status", "--porcelain", "--untracked-files=all").stdout.splitlines())
        written = sorted(line[3:] for line in after - before)
        self.assertGreater(len(written), 0, "the live call wrote nothing, so the sentence names things that are not there")
        outside = [path for path in written if not tool_log.is_observational(path)]
        self.assertEqual([], outside, "a live call wrote outside tool_log's observational paths: %s" % outside)
        self.assertIn(".tropo-studio/event-writer-instance.json", written, "a fresh clone's first call did not write its machine id")
        self.assertTrue(any(path.startswith(".tropo-studio/tool-log/") for path in written), "the call wrote no tool-log entry")

    def test_a_failed_fetch_is_said_and_marks_the_bus_a_local_view(self):
        git(self.fx.reader, "remote", "set-url", "origin", str(self.fx.reader / "no-such-remote"))
        out = sync(self.fx.reader)
        self.assertEqual(1, out.returncode)
        self.assertIn("ff-pull: fetch failed (offline?); tree left as is", out.stdout)
        self.assertIn("(local view; fetch failed)", out.stdout)
        self.assertEqual([], self.fx.refresh_calls(), "nothing was fetched, so there is nothing to refresh against")

    def test_off_main_the_tree_is_left_alone(self):
        git(self.fx.reader, "switch", "-q", "-c", "feature")
        out = sync(self.fx.reader)
        self.assertEqual(1, out.returncode)
        self.assertIn("ff-pull: on feature, not main; left alone", out.stdout)
        self.assertEqual([], self.fx.refresh_calls())

    def test_no_agent_named_is_a_sentence_not_a_traceback(self):
        (self.fx.reader / ".tropo/flags/resident.json").unlink()
        out = subprocess.run([sys.executable, str(self.fx.reader / "vault/tools/tropo-sync.py")],
                             cwd=str(self.fx.reader), env=_env(), capture_output=True, text=True)
        self.assertIn("bus: unknown (no resident marker", out.stdout)
        self.assertNotIn("Traceback", out.stdout + out.stderr)

    # -- controls: remove the mechanism, the verdict must flip ----------------

    def test_control_without_the_registered_refresh_the_refresh_check_fails(self):
        with self.assertRaises(AssertionError):
            check_refresh_runs_after_integrating(self.fx, mutation="ts.AFTER_INTEGRATE = ()")

    def test_control_if_origin_is_read_as_empty_the_stale_check_fails(self):
        """Mutation: the origin reader returns nothing, so the tool would report the
        stale view with no messages in it, which is the false silence again."""
        with self.assertRaises(AssertionError):
            check_stale_bus_shows_what_origin_holds(
                self.fx, mutation="ts.origin_view = lambda root, slug: ts.OriginView([], [], 0, 0, 0)")

    def test_control_if_no_event_file_is_exported_from_origin_the_stale_check_fails(self):
        """Mutation: nothing is exported from origin, so the union it loads is empty."""
        with self.assertRaises(AssertionError):
            check_stale_bus_shows_what_origin_holds(
                self.fx, mutation="ts._export_origin_events = lambda root, dest: None")

    def test_control_the_stale_check_passes_against_the_real_tool(self):
        """The control's baseline: the same check is green unmutated, so a red above
        means the mutation took, not that the fixture could never pass."""
        check_stale_bus_shows_what_origin_holds(self.fx)

    # -- parity with the hook while the hook still exists --------------------

    def _hook_lines(self, clone):
        env = _env()
        env["CLAUDE_PROJECT_DIR"] = str(clone)
        out = subprocess.run(["sh", str(HOOK)], cwd=str(clone), env=env, capture_output=True, text=True, timeout=300)
        return [l for l in out.stdout.splitlines() if l.startswith(("ff-pull:", "bus:"))]

    def test_the_tool_prints_the_hooks_lines_for_a_current_checkout(self):
        shutil.copytree(self.fx.reader, self.fx.reader.parent / "reader2")
        hook = self._hook_lines(self.fx.reader.parent / "reader2")
        out = sync(self.fx.reader)
        tool = [l for l in out.stdout.splitlines() if l.startswith(("ff-pull:", "bus:"))]
        self.assertEqual(hook, tool)

    def test_the_hook_is_a_call_of_the_tool_so_it_reports_the_stale_bus_too(self):
        """Parity in the state that used to hide messages. The old hook printed the
        local `bus: quiet` here; reduced to a call of the tool it prints what origin holds."""
        git(self.fx.reader, "commit", "--allow-empty", "-qm", "local, unpushed")
        shutil.copytree(self.fx.reader, self.fx.reader.parent / "reader2")
        self.fx.author_pushes_event(2, "you were asked a question", reply_required=True)
        hook = self._hook_lines(self.fx.reader.parent / "reader2")
        out = sync(self.fx.reader)
        tool = [l for l in out.stdout.splitlines() if l.startswith(("ff-pull:", "bus:"))]
        self.assertEqual(hook, tool)
        self.assertTrue(any(l.startswith("bus: STALE LOCAL VIEW") for l in hook), hook)

    def test_the_hook_carries_no_git_logic_of_its_own(self):
        """The two cannot drift if the hook cannot fetch, merge or stash by itself.
        MUTATION (verdict flips): add `git merge` to the hook and this fails."""
        body = [l for l in HOOK.read_text().splitlines() if not l.lstrip().startswith("#")]
        code = "\n".join(body)
        for forbidden in ("git fetch", "git merge", "git stash", "git pull", "git rev-list"):
            self.assertNotIn(forbidden, code)
        self.assertIn("tropo-sync.py", code)

    def test_the_tool_prints_the_hooks_lines_after_a_fast_forward(self):
        shutil.copytree(self.fx.reader, self.fx.reader.parent / "reader2")
        self.fx.author_pushes_event(2, "hello", reply_required=True)
        hook = self._hook_lines(self.fx.reader.parent / "reader2")
        out = sync(self.fx.reader)
        tool = [l for l in out.stdout.splitlines() if l.startswith(("ff-pull:", "bus:"))]
        self.assertEqual(hook, tool)

        def normalized(clone):
            # the tool resolves symlinks (/var -> /private/var on macOS); the hook does not
            return [a.replace(str(clone.resolve()), "<root>").replace(str(clone), "<root>")
                    for a in self.fx.refresh_calls(clone)[0]]

        self.assertEqual(normalized(self.fx.reader.parent / "reader2"), normalized(self.fx.reader),
                         "the refresh must be called the same way")


if __name__ == "__main__":
    unittest.main()
