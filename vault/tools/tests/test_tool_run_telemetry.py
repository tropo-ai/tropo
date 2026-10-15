#!/usr/bin/env python3
"""Tool-call log: acceptance suite for locked dev-spec f0159d2e3913.

One class per criterion, named as the criteria's verify commands name them, so the
locked record is executable. Everything runs against real tools, surrogate Studios
and throwaway git clones; nothing here may touch the working Studio's own
`.tropo-studio/tool-log/`.

TWO RULES EVERY TEST OBEYS.

1. ISOLATION BY DEFAULT. `_Tmp.setUp` points THIS process at a temporary
   TROPO_TELEMETRY_ROOT with TROPO_ORIGIN=test, and every child gets an explicit
   root unless the test is one of the three that must not inherit it (T1's
   interactive case, T4(a), T12), each of which runs its tool inside a surrogate
   Studio so the fallback log is a temp directory too.

2. THE REAL MODULES, NEVER COPIES. Fake tools put this checkout's vault/tools on
   sys.path and import lib.tool_run from there, and surrogate Studios copy this
   checkout's lib/. The v1.101 controls fault the real files, so a suite that ran
   against a copy would pass under every fault.

Fake tools live at <surrogate>/vault/tools/<name>.py: a tool's Studio is
`Path(tool_file).resolve().parents[2]`, and the clone id is read there. Without a root
the first call creates it (T1's fresh-Studio proof); under a root the Studio is never
touched and an absent id is the machine folder `redirected`. surrogate() gives each
Studio a clone id, as every real Studio has, so redirected lines carry a real id.

Metis G146's six findings at e8eef81e4 each have a regression that is red without the
fix: T6 (tropo-commit with a corrupt identity; no repair), T11 (legal JSON of the
wrong types), T1 (fresh-Studio capture, redirected isolation), T10 (a wrapped tool
copied alone degrades), T7 (every guard degrades; the codemod writes that form).

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_tool_run_telemetry.py -v
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
STUDIO = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import clone_instance, tool_log   # noqa: E402

#: Variables a child must not inherit from whatever shell ran this suite.
AMBIENT = ("TROPO_BOOT_READ_SESSION_ID", "TROPO_BOOT_READ_HARNESS", "TROPO_BOOT_READ_ROOT",
           "CODEX_SESSION_ID", "CODEX_THREAD_ID", "TROPO_RUN_UID", "TROPO_TOOL_PARENT",
           "TROPO_ORIGIN", "TROPO_TELEMETRY_ROOT", "PYTHONPROFILEIMPORTTIME", "CLAUDE_ENV_FILE")
MONTH = time.strftime("%Y-%m", time.gmtime())
EPOCH = "2000-01-01"

FAKE_TOOL = textwrap.dedent('''\
    #!/usr/bin/env python3
    """
    ---
    uid: {uid}
    ---
    """
    import os, signal, subprocess, sys
    sys.path.insert(0, {tools!r})

    def main():
        sys.stdout.write({stdout!r})
        sys.stderr.write({stderr!r})
        {body}

    if __name__ == "__main__":
        from lib import tool_run
        tool_run.{entry}(main, __file__)
    ''')


def surrogate(base: Path, name: str = "studio", *, identity=True, log=False) -> Path:
    """A throwaway Studio. `identity`: it has a clone id, as every real Studio does
    (the wrapper only reads it). `log`: its own .tropo-studio/tool-log/ already exists,
    which is what opts a Studio in when TROPO_TELEMETRY_ROOT is not set."""
    root = base / name
    (root / "vault" / "tools").mkdir(parents=True, exist_ok=True)
    if identity:
        clone_instance.load_or_create_clone_instance_uid(root)
    if log:
        (root / ".tropo-studio" / "tool-log").mkdir(parents=True, exist_ok=True)
    return root


def write_tool(studio: Path, name: str, *, body="return 0", stdout="", stderr="",
               entry="run", uid="abcd1234") -> Path:
    path = studio / "vault" / "tools" / name
    path.write_text(FAKE_TOOL.format(uid=uid, tools=str(TOOLS), stdout=stdout, stderr=stderr,
                                     body=body, entry=entry), encoding="utf-8")
    return path


def child_env(root=None, **extra) -> dict:
    """os.environ minus GIT_* and every ambient telemetry/session variable, plus
    `root` as TROPO_TELEMETRY_ROOT and origin test when a root is given."""
    env = {k: v for k, v in os.environ.items() if k not in AMBIENT and not k.startswith("GIT_")}
    env["PYTHONPATH"] = os.pathsep.join([str(STUDIO), str(TOOLS)])
    if root is not None:
        env["TROPO_TELEMETRY_ROOT"] = str(root)
        env["TROPO_ORIGIN"] = "test"
    for key, value in extra.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return env


def run(tool: Path, env: dict, *argv, cwd=None, timeout=120):
    return subprocess.run([sys.executable, "-B", str(tool), *argv], env=env, cwd=cwd,
                          capture_output=True, text=True, timeout=timeout)


def shard_files(log_dir: Path) -> list:
    return sorted(Path(log_dir).glob("*/*.jsonl"))


def log_lines(log_dir: Path) -> list:
    """Every line under a tool-log directory, parsed, in shard then file order."""
    out = []
    for shard in shard_files(log_dir):
        out.extend(json.loads(s) for s in shard.read_text(encoding="utf-8").splitlines() if s)
    return out


def tree_listing(path: Path) -> dict:
    """sha256 of every file under `path` (empty when absent): the before/after check."""
    import hashlib
    if not path.is_dir():
        return {}
    return {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.rglob("*")) if p.is_file()}


_DRAIN = None


def drainer():
    global _DRAIN
    if _DRAIN is None:
        spec = importlib.util.spec_from_file_location("drain_under_test",
                                                      TOOLS / "tropo-drain-tool-telemetry.py")
        _DRAIN = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_DRAIN)
    return _DRAIN


def report_of(studio: Path, root=None, **kw) -> dict:
    """The real report(), in process. `root` redirects the log; None reads `studio`'s own."""
    kw.setdefault("since", EPOCH)
    with mock.patch.dict(os.environ, {"TROPO_TELEMETRY_ROOT": str(root)} if root else {}):
        if root is None:
            os.environ.pop("TROPO_TELEMETRY_ROOT", None)
        return drainer().report(studio, **kw)


def plant(path: Path, *rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")


def begin_row(i, *, tool="planted.py", sess=None, harness="unknown", at="2026-01-15T00:00:00Z"):
    return {"k": "begin", "v": 1, "i": i, "tool": tool, "sess": sess, "harness": harness,
            "origin": "test", "at": at}


def end_row(i, at="2026-01-15T00:00:01Z"):
    return {"k": "end", "v": 1, "i": i, "out": "succeeded", "exit": 0, "ms": 3, "at": at}


def session_row(sess, agent, generation, harness="claude", at="2026-01-15T00:00:00Z"):
    return {"k": "session", "v": 1, "sess": sess, "harness": harness, "agent": agent,
            "generation": generation, "at": at}


class _Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="t-tool-log-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.root = self.tmp / "root"            # the children's TROPO_TELEMETRY_ROOT
        self.log = self.root / "tool-log"
        patcher = mock.patch.dict(os.environ, {
            "TROPO_TELEMETRY_ROOT": str(self.tmp / "in-process"), "TROPO_ORIGIN": "test"})
        patcher.start()
        self.addCleanup(patcher.stop)


# ---------------------------------------------------------------------------------
class T1BeginEnd(_Tmp):
    """AC1: one begin and one end line per call, exact keys, context-correct origin."""

    BEGIN_KEYS = {"k", "v", "i", "tool", "sess", "harness", "origin", "at"}
    END_KEYS = {"k", "v", "i", "out", "exit", "ms", "at"}

    def test_a_successful_call_writes_one_begin_and_one_end_sharing_one_id(self):
        studio = surrogate(self.tmp)
        tool = write_tool(studio, "t1-success.py", stdout="ok\n")
        proc = run(tool, child_env(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        shards = shard_files(self.log)
        self.assertEqual([s.name for s in shards], [f"unbound-{MONTH}.jsonl"])
        self.assertEqual(shards[0].parent.name, clone_instance.load_or_create_clone_instance_uid(studio))
        begin, end = log_lines(self.log)
        self.assertEqual(set(begin), self.BEGIN_KEYS)
        self.assertEqual(set(end), self.END_KEYS)
        self.assertEqual((begin["k"], end["k"]), ("begin", "end"))
        self.assertEqual(begin["i"], end["i"])
        self.assertEqual((begin["tool"], begin["sess"], begin["harness"]), ("t1-success.py", None, "unknown"))
        self.assertEqual((end["out"], end["exit"]), ("succeeded", 0))

    def test_the_machine_directory_is_event_identitys_clone_id(self):
        from lib import event_identity
        studio = surrogate(self.tmp)
        run(write_tool(studio, "t1-machine.py"), child_env(self.root))
        self.assertEqual([p.name for p in self.log.iterdir()],
                         [event_identity.load_or_create_clone_instance_uid(studio)])

    def test_origin_follows_the_context(self):
        cases = [
            ("test", {"TROPO_ORIGIN": "test"}, {}),
            ("hook", {"TROPO_ORIGIN": "hook"}, {}),
            ("loop", {"TROPO_ORIGIN": None, "TROPO_RUN_UID": "f0159d2e3913"}, {"run": "f0159d2e3913"}),
        ]
        for n, (origin, extra, keys) in enumerate(cases):
            with self.subTest(origin=origin):
                root = self.tmp / f"root-{n}"
                studio = surrogate(self.tmp, f"studio-{n}")
                proc = run(write_tool(studio, "t1-origin.py"), child_env(root, **extra))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                begin = log_lines(root / "tool-log")[0]
                self.assertEqual(begin["origin"], origin)
                self.assertEqual(set(begin), self.BEGIN_KEYS | set(keys))
                for key, value in keys.items():
                    self.assertEqual(begin[key], value)

    def test_interactive_with_both_variables_cleared_logs_inside_the_surrogate(self):
        """Not isolated by design: the fallback log is the tool's own Studio, which
        opted in because its .tropo-studio/tool-log/ exists."""
        studio = surrogate(self.tmp, log=True)
        proc = run(write_tool(studio, "t1-interactive.py"), child_env())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        own = studio / ".tropo-studio" / "tool-log"
        begin, end = log_lines(own)
        self.assertEqual(begin["origin"], "interactive")
        self.assertEqual(shard_files(own)[0].parent.name,
                         clone_instance.load_or_create_clone_instance_uid(studio))

    def test_a_fresh_studio_logs_its_first_call(self):
        """Metis's proof (evt 685; Argus A195's replacement ruling): one fresh Studio,
        no identity file, no binding, no TROPO_* variables, one wrapped call: exactly one
        begin and one end line under a newly created machine directory, and the identity
        file now exists. Capture is automatic, never opt-in."""
        studio = surrogate(self.tmp, identity=False)
        identity = studio / clone_instance.WRITER_INSTANCE_REL
        self.assertFalse(identity.exists())
        proc = run(write_tool(studio, "t1-fresh.py"), child_env())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(identity.is_file(), "the first call must create the clone id")
        own = studio / ".tropo-studio" / "tool-log"
        self.assertEqual([p.name for p in own.iterdir()], [clone_instance.read_clone_instance_uid(studio)])
        self.assertEqual([r["k"] for r in log_lines(own)], ["begin", "end"])

    def test_two_fresh_non_test_studios_sharing_a_root_stay_two_machines(self):
        """Metis evt 689: `redirected` is TEST-ONLY. Two fresh Studios, one shared custom
        TROPO_TELEMETRY_ROOT, interactive calls: two distinct machine folders, each the
        Studio's own canonical clone id, created on the first call."""
        shared = self.tmp / "shared-root"
        studios = [surrogate(self.tmp, f"fresh-{n}", identity=False) for n in (1, 2)]
        for studio in studios:
            proc = run(write_tool(studio, "t1-shared.py"), child_env(shared, TROPO_ORIGIN=None))
            self.assertEqual(proc.returncode, 0, proc.stderr)
        ids = [clone_instance.read_clone_instance_uid(s) for s in studios]
        self.assertTrue(all(ids) and ids[0] != ids[1], ids)
        self.assertEqual(sorted(p.name for p in (shared / "tool-log").iterdir()), sorted(ids))
        self.assertEqual({r["origin"] for r in log_lines(shared / "tool-log") if r["k"] == "begin"},
                         {"interactive"})

    def test_a_redirected_call_creates_nothing_in_the_studio(self):
        """A TEST run under TROPO_TELEMETRY_ROOT leaves the Studio tree untouched: with no
        clone id the machine folder is the literal `redirected`, which no real (hex) id
        can equal."""
        studio = surrogate(self.tmp, identity=False)
        tool = write_tool(studio, "t1-redirected.py")
        before = tree_listing(studio)
        proc = run(tool, child_env(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(tree_listing(studio), before, "a redirected call wrote inside the Studio")
        self.assertEqual([p.name for p in self.log.iterdir()], [tool_log.REDIRECTED_MACHINE])
        self.assertEqual([r["k"] for r in log_lines(self.log)], ["begin", "end"])
        real = clone_instance.load_or_create_clone_instance_uid(surrogate(self.tmp, "other"))
        self.assertRegex(real, r"^[0-9a-f]{16}$")
        self.assertNotRegex(tool_log.REDIRECTED_MACHINE, r"^[0-9a-f]+$",
                            "`redirected` must never collide with a real hex clone id")

    def test_a_claude_session_gets_its_own_shard(self):
        studio = surrogate(self.tmp)
        run(write_tool(studio, "t1-session.py"), child_env(
            self.root, TROPO_BOOT_READ_HARNESS="claude", TROPO_BOOT_READ_SESSION_ID="abc-123"))
        self.assertEqual([s.name for s in shard_files(self.log)], ["claude-abc-123.jsonl"])
        self.assertEqual({(r["sess"], r.get("harness")) for r in log_lines(self.log) if r["k"] == "begin"},
                         {("abc-123", "claude")})


# ---------------------------------------------------------------------------------
class T2NonSuccess(_Tmp):
    """AC2: failed, failed, interrupted; the tool's own exit, stderr and exception
    propagate unchanged; no-end-observed versus open-at-last-sync."""

    def _pair(self, body):
        studio = surrogate(self.tmp)
        wrapped = write_tool(studio, "t2-wrapped.py", body=body)
        plain = self.tmp / "t2-plain.py"
        plain.write_text(f"import sys\n\ndef main():\n    {body}\n\nif __name__ == '__main__':\n"
                         "    sys.exit(main())\n", encoding="utf-8")
        return run(plain, child_env(self.root)), run(wrapped, child_env(self.root))

    def _end(self):
        ends = [r for r in log_lines(self.log) if r["k"] == "end"]
        self.assertEqual(len(ends), 1, ends)
        return ends[0]

    def test_nonzero_exit_ends_failed_with_the_exact_code(self):
        a, b = self._pair("return 3")
        self.assertEqual((a.returncode, b.returncode), (3, 3))
        self.assertEqual((self._end()["out"], self._end()["exit"]), ("failed", 3))

    def test_an_uncaught_exception_ends_failed_and_still_propagates(self):
        a, b = self._pair("raise ValueError('boom')")
        self.assertEqual(a.returncode, b.returncode)
        self.assertEqual(a.stderr.splitlines()[-1], b.stderr.splitlines()[-1])
        self.assertEqual(b.stderr.splitlines()[-1], "ValueError: boom")
        self.assertEqual((self._end()["out"], self._end()["exit"]), ("failed", None))

    def test_keyboard_interrupt_ends_interrupted_and_propagates(self):
        a, b = self._pair("raise KeyboardInterrupt")
        self.assertEqual(a.returncode, b.returncode)
        self.assertEqual(a.stderr.splitlines()[-1], b.stderr.splitlines()[-1])
        self.assertEqual((self._end()["out"], self._end()["exit"]), ("interrupted", None))

    def test_a_killed_call_reads_open_at_last_sync_then_no_end_observed(self):
        studio = surrogate(self.tmp)
        killed = write_tool(studio, "t2-killed.py", body="os.kill(os.getpid(), signal.SIGKILL)")
        proc = run(killed, child_env(self.root))
        self.assertEqual(proc.returncode, -signal.SIGKILL)
        rows = log_lines(self.log)
        self.assertEqual([r["k"] for r in rows], ["begin"], "the begin must precede main()")
        rep = report_of(studio, self.root)
        self.assertEqual(rep["outcomes"], {"open-at-last-sync": 1})
        self.assertEqual(rep["no_end_observed"], [])
        self.assertEqual([c["i"] for c in rep["open_at_last_sync"]], [rows[0]["i"]])
        # Another call in the same shard: the killed begin is no longer last.
        run(write_tool(studio, "t2-after.py"), child_env(self.root))
        rep = report_of(studio, self.root)
        self.assertEqual([c["i"] for c in rep["no_end_observed"]], [rows[0]["i"]])
        self.assertEqual(rep["open_at_last_sync"], [])
        self.assertEqual(rep["tools"]["t2-killed.py"]["outcomes"], {"no-end-observed": 1})
        self.assertEqual(rep["tools"]["t2-after.py"]["outcomes"], {"succeeded": 1})


# ---------------------------------------------------------------------------------
class T3Nesting(_Tmp):
    """AC3: a child tool's begin line names its parent's call id via TROPO_TOOL_PARENT."""

    def test_the_child_begin_names_the_parent_call(self):
        studio = surrogate(self.tmp)
        child = write_tool(studio, "t3-child.py")
        parent = write_tool(studio, "t3-parent.py", body=(
            f"subprocess.run([sys.executable, '-B', {str(child)!r}], check=True)\n    return 0"))
        proc = run(parent, child_env(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        begins = {r["tool"]: r for r in log_lines(self.log) if r["k"] == "begin"}
        self.assertEqual(set(begins), {"t3-parent.py", "t3-child.py"})
        self.assertNotIn("parent", begins["t3-parent.py"])
        self.assertEqual(begins["t3-child.py"].get("parent"), begins["t3-parent.py"]["i"],
                         "the child must name the PARENT's call id")


# ---------------------------------------------------------------------------------
class T4TestIsolation(_Tmp):
    """AC4: runner, direct run and pytest run all leave the live log untouched."""

    LIVE = STUDIO / ".tropo-studio" / "tool-log"

    def test_a_the_real_runner_exports_its_own_root_and_origin_test(self):
        # The surrogate HAS its own log folder, so a runner that exported nothing
        # would visibly write there instead of silently writing nowhere.
        studio = surrogate(self.tmp, log=True)
        tool = write_tool(studio, "t4-probe.py")
        suite = self.tmp / "suite_probe.py"
        suite.write_text(textwrap.dedent(f'''\
            import subprocess, sys
            subprocess.run([sys.executable, "-B", {str(tool)!r}], check=True)
            print("Ran 1 test")
            print("OK")
            '''), encoding="utf-8")
        spec = importlib.util.spec_from_file_location("runner_under_test", TOOLS / "tropo-run-suites.py")
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        # Cleared in the test's own environment first, or an inherited value would
        # mask a runner that exports nothing.
        os.environ.pop("TROPO_TELEMETRY_ROOT", None)
        os.environ.pop("TROPO_ORIGIN", None)
        result = runner.run_one(suite, timeout=120)       # THE PRODUCTION BOUNDARY
        self.assertEqual(result["status"], "green", result)
        exported = Path(runner._telemetry_root_for_suites()) / "tool-log"
        self.addCleanup(shutil.rmtree, exported.parent, True)
        own = studio / ".tropo-studio" / "tool-log"
        self.assertEqual(tree_listing(own), {}, "lines reached the surrogate's own log")
        rows = log_lines(exported)
        self.assertTrue(rows, f"the runner did not export its root: {exported}")
        self.assertEqual({r["origin"] for r in rows if r["k"] == "begin"}, {"test"})

    def test_b_a_direct_run_of_a_live_tool_suite_leaves_the_live_log_identical(self):
        before = tree_listing(self.LIVE)
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(STUDIO), str(TOOLS)]))
        proc = subprocess.run([sys.executable, "-B", str(TESTS / "test_observer_clone_root_f015eb7acf96.py")],
                              cwd=STUDIO, env=env, capture_output=True, text=True, timeout=600)
        self.assertEqual(proc.returncode, 0, proc.stderr[-1500:])
        self.assertEqual(tree_listing(self.LIVE), before, "a direct suite run changed the live log")
        self.assertTrue(log_lines(Path(os.environ["TROPO_TELEMETRY_ROOT"]) / "tool-log"),
                        "the suite's live-tool calls must land in the carried root, or this is vacuous")

    def test_c_a_pytest_run_is_isolated_by_conftest(self):
        """A tool in a Studio that HAS its own log folder, spawned under pytest with a
        copied environment: conftest's root must receive its lines, not that folder."""
        studio = surrogate(self.tmp, log=True)
        tool = write_tool(studio, "t4-pytest-probe.py")
        suite = self.tmp / "pytest-suite"
        suite.mkdir()
        shutil.copy2(TESTS / "conftest.py", suite / "conftest.py")
        (suite / "test_spawn.py").write_text(textwrap.dedent(f'''\
            import os, subprocess, sys
            from pathlib import Path

            def test_spawn_a_wrapped_tool_with_a_copied_environment():
                env = os.environ.copy()
                done = subprocess.run([sys.executable, "-B", {str(tool)!r}],
                                      env=env, capture_output=True, text=True)
                assert done.returncode == 0, done.stderr
                assert os.environ["TROPO_ORIGIN"] == "test"
                assert list((Path(os.environ["TROPO_TELEMETRY_ROOT"]) / "tool-log").glob("*/*.jsonl"))
            '''), encoding="utf-8")
        before = tree_listing(self.LIVE)
        proc = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                               str(suite)], cwd=suite, env=child_env(), capture_output=True,
                              text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-800:])
        self.assertIn("1 passed", proc.stdout)
        self.assertEqual(tree_listing(self.LIVE), before, "a pytest run changed the live log")
        self.assertEqual(tree_listing(studio / ".tropo-studio" / "tool-log"), {},
                         "the spawned tool wrote its own Studio's log under pytest")


# ---------------------------------------------------------------------------------
class T5BodyFree(_Tmp):
    """AC5: no argv, streams, paths or environment values; the fixed-key screen."""

    def _valid_begin(self, **over):
        row = begin_row("a" * 32, tool="t5-tool.py", sess="s-1", harness="claude")
        row.update(over)
        return row

    def test_a_planted_credential_session_and_argv_token_never_reach_the_log(self):
        studio = surrogate(self.tmp)
        tool = write_tool(studio, "t5-planted.py", stdout="stdout-marker\n", stderr="stderr-marker\n")
        secret = "sk-ant-planted-argv-token"
        for n, session in enumerate(("AKIA0123456789ABCDEF", "aKiA0123456789ABCDEF")):
            proc = run(tool, child_env(self.root, TROPO_BOOT_READ_HARNESS="claude",
                                       TROPO_BOOT_READ_SESSION_ID=session, SUPER_SECRET=secret),
                       "--token", secret)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        names = [s.name for s in shard_files(self.log)]
        self.assertEqual(names, [f"unbound-{MONTH}.jsonl"], "a credential-shaped id named a shard")
        blob = "".join(s.read_text(encoding="utf-8") for s in shard_files(self.log))
        for leak in ("AKIA", "aKiA", secret, "--token", "stdout-marker", "stderr-marker", str(self.tmp)):
            self.assertNotIn(leak, blob)
        self.assertEqual({r["sess"] for r in log_lines(self.log) if r["k"] == "begin"}, {None})

    def test_the_screen_keeps_legal_lines_and_refuses_everything_else(self):
        good = self._valid_begin()
        self.assertEqual(tool_log._screen("begin", dict(good)), good)
        refused = {
            "undeclared argv key": dict(good, argv=["--token", "x"]),
            "undeclared stdout key": dict(good, stdout="secret output"),
            "missing key": {k: v for k, v in good.items() if k != "origin"},
            "a path as the tool": dict(good, tool="/etc/passwd"),
            "free text as the time": dict(good, at="yesterday"),
            "an unknown harness": dict(good, harness="bash"),
            "an unknown origin": dict(good, origin="cron"),
            "a malformed parent": dict(good, parent="not-a-call-id"),
            "a kind mismatch": dict(good, k="end"),
            "a boolean exit": dict(end_row("a" * 32), exit=True),
            "a negative duration": dict(end_row("a" * 32), ms=-1),
            "a session key on an end": dict(end_row("a" * 32), sess="s-1"),
        }
        for label, row in refused.items():
            with self.subTest(label):
                kind = "end" if "exit" in row else "begin"
                self.assertIsNone(tool_log._screen(kind, row))
                self.assertIsNone(tool_log._line(kind, row))

    def test_credential_prefixed_session_and_run_ids_become_null(self):
        for sess in ("AKIA0123456789ABCDEF", "ghp-0123", "SK-ANT-x", "tok-abc"):
            with self.subTest(sess=sess):
                expected = None if sess.lower().startswith(("akia", "sk-ant-", "sk-")) else sess
                self.assertEqual(tool_log._screen("begin", self._valid_begin(sess=sess))["sess"], expected)
        self.assertIsNone(tool_log._screen("begin", self._valid_begin(run="tok_abcdef12"))["run"])
        self.assertEqual(tool_log._screen("begin", self._valid_begin(run="f0159d2e3913"))["run"], "f0159d2e3913")

    def test_a_refused_line_writes_nothing(self):
        target = self.tmp / "screened" / "x.jsonl"
        wrote = tool_log._append(lambda: target, lambda: tool_log._line("begin", self._valid_begin(argv="x")))
        self.assertFalse(wrote)
        self.assertFalse(target.exists())


# ---------------------------------------------------------------------------------
class T6InertRecorder(_Tmp):
    """AC2/T6: an unwritable log leaves exit and output byte-identical."""

    def test_an_unwritable_root_changes_neither_exit_nor_output(self):
        studio = surrogate(self.tmp)
        tool = write_tool(studio, "t6-tool.py", stdout="payload\n", stderr="warn\n")
        good = run(tool, child_env(self.root))
        blocked = self.tmp / "blocked-root"
        blocked.write_text("a file where the log root must be", encoding="utf-8")
        bad = run(tool, child_env(blocked))
        self.assertEqual((bad.returncode, bad.stdout, bad.stderr), (good.returncode, good.stdout, good.stderr))
        self.assertEqual(bad.returncode, 0)

    def test_an_unreadable_clone_id_changes_neither_exit_nor_output(self):
        studio = surrogate(self.tmp, identity=False)
        tool = write_tool(studio, "t6-noid.py", stdout="payload\n")
        (studio / ".tropo-studio").write_text("a file where the Studio state folder must be")
        proc = run(tool, child_env(self.root))
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "payload\n", ""))

    def test_a_corrupt_clone_id_writes_no_line_and_is_never_repaired(self):
        studio = surrogate(self.tmp, log=True)
        identity = studio / clone_instance.WRITER_INSTANCE_REL
        identity.write_text("{")
        tool = write_tool(studio, "t6-corrupt.py", stdout="payload\n")
        for env in (child_env(), child_env(self.root)):
            proc = run(tool, env)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "payload\n", ""))
        self.assertEqual(identity.read_text(), "{", "the writer identity was regenerated or repaired")
        self.assertEqual(log_lines(studio / ".tropo-studio" / "tool-log") + log_lines(self.log), [])

    def _commit_studio(self, *, log: bool) -> Path:
        """Metis's reproduction (boards/metis/v1101/tool-log-review-e8eef81e4.py): a
        throwaway Studio with lib/, tropo-commit.py and the registry, and one file."""
        from git_env import git_run, init_repo
        studio = surrogate(self.tmp, f"commit-{log}", identity=False, log=log)
        shutil.copytree(TOOLS / "lib", studio / "vault" / "tools" / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(TOOLS / "tropo-commit.py", studio / "vault" / "tools" / "tropo-commit.py")
        shutil.copytree(STUDIO / "vault" / "schema", studio / "vault" / "schema")
        (studio / "note.txt").write_text("seed\n")
        init_repo(studio)
        git_run("add", "--", "note.txt", cwd=studio)
        git_run("commit", "-q", "-m", "seed", "--", "note.txt", cwd=studio)
        return studio

    def test_tropo_commit_commits_whatever_the_clone_id_holds(self):
        """Metis's finding 1: a corrupt identity ('{') made tropo-commit exit 1 and
        commit nothing. Discovery and carry are inert: the ordinary commit proceeds,
        and where there is a log to carry, one `tool-log: skipped (...)` line says why not."""
        from git_env import git_run
        good = json.dumps({"writer_instance_seed": "0123456789abcdef"})
        for log in (False, True):
            studio = self._commit_studio(log=log)
            identity = studio / clone_instance.WRITER_INSTANCE_REL
            identity.parent.mkdir(parents=True, exist_ok=True)
            for case, text in (("positive", good), ("corrupt_identity", "{"), ("restored", good)):
                with self.subTest(log=log, case=case):
                    identity.write_text(text)
                    (studio / "note.txt").write_text(case + "\n")
                    head = git_run("rev-parse", "HEAD", cwd=studio).stdout
                    done = run(studio / "vault" / "tools" / "tropo-commit.py", child_env(),
                               "-m", f"verification {case}", "--", "note.txt", cwd=studio)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                    self.assertNotEqual(git_run("rev-parse", "HEAD", cwd=studio).stdout, head)
                    self.assertEqual(git_run("show", "HEAD:note.txt", cwd=studio).stdout, case + "\n")
                    skipped = [l for l in done.stdout.splitlines() if "tool-log: skipped" in l]
                    # The positive run's own begin line created the log, so the corrupt
                    # case always has something it declines to carry, and says so once.
                    self.assertEqual(len(skipped), 1 if case == "corrupt_identity" else 0, done.stdout)
                    self.assertEqual(identity.read_text(), text, "the identity was rewritten")

    def test_a_lost_line_is_counted_in_process(self):
        before = tool_log.counters()["failed"]
        blocked = self.tmp / "blocked"
        blocked.write_text("x", encoding="utf-8")
        wrote = tool_log._append(lambda: blocked / "m" / "s.jsonl",
                                 lambda: tool_log._line("end", end_row("b" * 32)))
        self.assertFalse(wrote)
        self.assertEqual(tool_log.counters()["failed"], before + 1)


# ---------------------------------------------------------------------------------
class T7Coverage(_Tmp):
    """AC6: static coverage accounts for every top-level script; the live pair holds.

    The 140 is the v1.101 migration RECORD, frozen (f015b667013a). The live rule is 0
    unwrapped with no count pinned on the directory, because a count pinned on a
    growing directory turns every new tool into a hand edit no gate announces."""

    DRAIN = TOOLS / "tropo-drain-tool-telemetry.py"
    NAMED_EXCEPTIONS = {"vault/tools/loop_metering_gateway.py",
                        "vault/tools/test_enum_check.py",
                        "vault/tools/tropo-distiller-model-edge.py",
                        "vault/tools/tropo-navblock-strip.py"}      # git's process filter
    INVOKED = "tropo-list.py"            # `--help` exits inside parse_args, harmlessly
    NOT_INVOKED = "tropo-boot-run.py"
    REPRESENTATIVES = ("tropo-boot-run.py", "tropo-check-publish-state.py",
                       "tropo-generate-update-manifest.py", "tropo-smoke.py")

    def _json(self, proc):
        try:
            return json.loads(proc.stdout)
        except ValueError:
            self.fail(f"not JSON (rc={proc.returncode}): {proc.stdout[-300:]!r} {proc.stderr[-600:]}")

    def test_static_coverage_pins_the_140_record_and_names_any_unwrapped(self):
        from lib import guard_codemod as gc
        proc = run(self.DRAIN, child_env(self.root), "coverage", "--json")
        cov = self._json(proc)
        self.assertEqual([u["path"] for u in cov["unwrapped"]], [],
                         f"UNWRAPPED top-level scripts: {cov['unwrapped']}")
        record = json.loads((STUDIO / gc.MANIFEST_REL).read_text(encoding="utf-8"))
        self.assertEqual((record["population_size"], record["counts"]["wrapped"]), (140, 136),
                         "the v1.101 migration record is frozen history; it never grows")
        born = cov["manifest"]["born_wrapped"]
        self.assertEqual(cov["total"], len(record["scripts"]) + len(born))
        self.assertEqual(cov["wrapped"], record["counts"]["wrapped"] + len(born))
        self.assertEqual(set(cov["named_exceptions"]), self.NAMED_EXCEPTIONS)
        self.assertEqual(cov["missing_named_exceptions"], [])
        self.assertEqual(cov["non_degrading"], [], "a wrapped guard cannot run without lib/")
        self.assertTrue(cov["accounted"])
        self.assertEqual(cov["manifest"]["drift"], [],
                         f"guard-manifest.json disagrees with the live census: {cov['manifest']['drift']}")
        self.assertTrue(cov["covered"])
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])

    def test_coverage_names_an_unwrapped_script_in_a_surrogate_studio(self):
        tools = self.tmp / "studio" / "vault" / "tools"
        tools.mkdir(parents=True)
        head = "import sys\n\ndef main():\n    return 0\n\nif __name__ == \"__main__\":\n"
        (tools / "wrapped-tool.py").write_text(
            head + "    from lib import tool_run\n    tool_run.run(main, __file__)\n", encoding="utf-8")
        (tools / "forgotten-tool.py").write_text(head + "    sys.exit(main())\n", encoding="utf-8")
        proc = run(self.DRAIN, child_env(self.root), "coverage", "--json",
                   "--studio-root", str(self.tmp / "studio"))
        cov = self._json(proc)
        self.assertEqual(proc.returncode, 1, "an unwrapped script must fail coverage")
        self.assertEqual((cov["total"], cov["wrapped"]), (2, 1))
        self.assertEqual([u["path"] for u in cov["unwrapped"]], ["vault/tools/forgotten-tool.py"])

    def test_live_pair_invoked_once_appears_and_uninvoked_does_not(self):
        """In a surrogate Studio (AC6): one wrapped tool invoked once, one never."""
        studio = surrogate(self.tmp)
        invoked = write_tool(studio, "t7-invoked.py")
        write_tool(studio, "t7-never.py")
        ran = run(invoked, child_env(self.root))
        self.assertEqual(ran.returncode, 0, ran.stderr[-400:])
        proc = run(self.DRAIN, child_env(self.root), "report", "--json", "--studio-root", str(studio))
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        rep = self._json(proc)
        self.assertEqual(Path(rep["root"]).resolve(), self.log.resolve())
        self.assertEqual(rep["tools"]["t7-invoked.py"]["count"], 1)
        self.assertEqual(rep["tools"]["t7-invoked.py"]["outcomes"], {"succeeded": 1})
        self.assertEqual(rep["tools"]["t7-invoked.py"]["origins"], {"test": 1})
        self.assertNotIn("t7-never.py", rep["tools"])
        self.assertIn("t7-never.py", rep["never_invoked"])
        self.assertNotIn("t7-invoked.py", rep["never_invoked"])

    def test_already_wrapped_shapes_are_never_reclassified_or_rewrapped(self):
        from lib import guard_codemod as gc
        head = "import sys\n\ndef main():\n    return 0\n\nif __name__ == \"__main__\":\n"
        imp = "    from lib import tool_run\n"
        shapes = {
            "run": head + imp + "    tool_run.run(main, __file__)\n",
            "run_bare": head + imp + "    tool_run.run_bare(main, __file__)\n",
            "run-ki": (head + "    try:\n        from lib import tool_run\n"
                       "        tool_run.run(main, __file__)\n"
                       "    except KeyboardInterrupt:\n        sys.exit(130)\n"),
        }
        degrade = ("    try:\n        from lib import tool_run\n    except ImportError:\n"
                   "        tool_run = None\n    if tool_run:\n        tool_run.{entry}(main, __file__)\n"
                   "    else:\n        {fallback}\n")
        degrading = {
            "run": head + degrade.format(entry="run", fallback="sys.exit(main())"),
            "run_bare": head + degrade.format(entry="run_bare", fallback="main()"),
        }
        for kind, text in list(shapes.items()) + [(k + " (degrades)", t) for k, t in degrading.items()]:
            with self.subTest(kind=kind):
                live = gc.classify_source(text)
                self.assertEqual((live["status"], live["wrapped_kind"]), ("wrapped", kind.split(" ")[0]))
                self.assertEqual(live["degrades"], kind.endswith("(degrades)"))
                with self.assertRaises(gc.Refused):
                    gc.plan_rewrite(f"{kind}.py", text)
        wrong = head + degrade.format(entry="run", fallback="main()")
        self.assertEqual(gc.classify_source(wrong)["status"], "unwrapped",
                         "a fallback that discards main's return is not the pre-wrap dialect")
        for name in self.REPRESENTATIVES:
            with self.subTest(representative=name):
                text = (TOOLS / name).read_text(encoding="utf-8")
                live = gc.classify_source(text)
                self.assertEqual((live["status"], live["degrades"]), ("wrapped", True))
                with self.assertRaises(gc.Refused):
                    gc.plan_rewrite(name, text)

    def test_every_guard_import_sits_inside_the_main_guard(self):
        """AC10's structural half: no tool gains a module-level tool_run import."""
        import ast
        for path in sorted(TOOLS.glob("*.py")):
            with self.subTest(tool=path.name):
                for node in ast.parse(path.read_text(encoding="utf-8")).body:
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        names = {a.name for a in node.names}
                        self.assertNotIn("tool_run", names, f"{path.name}: module-level tool_run import")

    def test_codemod_twice_first_reproduces_the_tree_second_changes_nothing(self):
        """On a surrogate copy of every top-level script with the 129 codemod guards
        UNWRAPPED back to their manifest dialect: --apply reproduces this checkout byte for
        byte, and a second --apply changes nothing. The record's rows are looked up by
        path, so a tool born after the record is copied as it is and never raises."""
        from lib import guard_codemod as gc
        manifest = json.loads((STUDIO / gc.MANIFEST_REL).read_text(encoding="utf-8"))
        recorded = {r["path"]: r for r in manifest["scripts"]}
        root = self.tmp / "studio"
        (root / "vault" / "tools").mkdir(parents=True)
        (root / gc.MANIFEST_REL).parent.mkdir(parents=True)
        for rel in (gc.MANIFEST_REL, gc.BASELINE_REL):
            shutil.copy2(STUDIO / rel, root / rel)
        import ast
        unwrapped = 0
        for src in sorted(TOOLS.glob("*.py")):
            text = src.read_text(encoding="utf-8")
            row = recorded.get(f"vault/tools/{src.name}")
            if row is not None and row["wrapped_by"] == "codemod":
                # Unwrap the degrade block back to its else branch: the original statement.
                self.assertEqual(text.count(gc.IMPORT_LINE), 1, src.name)
                guard = gc._guards(ast.parse(text))[0]
                tries = [n for n in ast.walk(guard) if gc._is_degrade_try(n)]
                ifs = [n for n in ast.walk(guard) if isinstance(n, ast.If) and isinstance(n.test, ast.Name)
                       and n.test.id == "tool_run"]
                self.assertEqual((len(tries), len(ifs)), (1, 1), src.name)
                lines = text.splitlines(keepends=True)
                fallback = ifs[0].orelse[0]
                original = [l[4:] if l.startswith("    ") else l
                            for l in lines[fallback.lineno - 1:fallback.end_lineno]]
                text = "".join(lines[:tries[0].lineno - 1] + original + lines[ifs[0].end_lineno:])
                unwrapped += 1
            (root / "vault" / "tools" / src.name).write_text(text, encoding="utf-8")
        self.assertEqual(unwrapped, 128)          # 129 less tropo-navblock-strip.py, never wrapped
        codemod = [sys.executable, "-B", str(TOOLS / "lib" / "guard_codemod.py")]
        first = subprocess.run(codemod + ["--apply", "--root", str(root)],
                               capture_output=True, text=True, timeout=300, env=child_env(self.root))
        self.assertEqual(first.returncode, 0, first.stdout[-1500:] + first.stderr[-800:])
        self.assertIn("files changed: 128 (planned 128)", first.stdout)
        for src in sorted(TOOLS.glob("*.py")):
            self.assertEqual((root / "vault" / "tools" / src.name).read_bytes(), src.read_bytes(),
                             f"{src.name}: the first --apply did not reproduce this checkout")
        self.assertEqual((root / gc.MANIFEST_REL).read_bytes(), (STUDIO / gc.MANIFEST_REL).read_bytes())
        second = subprocess.run(codemod + ["--apply", "--root", str(root)],
                                capture_output=True, text=True, timeout=300, env=child_env(self.root))
        self.assertEqual(second.returncode, 0, second.stdout[-1500:])
        self.assertIn("files changed: 0 (planned 0)", second.stdout)
        check = subprocess.run(codemod + ["--check", "--root", str(root)],
                               capture_output=True, text=True, timeout=300, env=child_env(self.root))
        self.assertEqual(check.returncode, 0, check.stdout[-800:])
        self.assertIn("RECONCILED: 85 + 33 + 13 + 2 = 133 rewritable (132 wrapped + 0 pending", check.stdout)
        self.assertIn("1 guarded named exception never wrapped (tropo-navblock-strip.py)", check.stdout)

    BORN_HEAD = "import sys\n\ndef main():\n    return 0\n\nif __name__ == \"__main__\":\n"
    BORN_WRAPPED = BORN_HEAD + ("    try:\n        from lib import tool_run\n    except ImportError:\n"
                                "        tool_run = None\n    if tool_run:\n"
                                "        tool_run.run(main, __file__)\n    else:\n        sys.exit(main())\n")
    BORN_UNWRAPPED = BORN_HEAD + "    sys.exit(main())\n"

    def test_a_tool_born_after_the_record_is_reported_when_wrapped_and_refused_when_not(self):
        """f015b667013a's pair control, on both readers of the record (the codemod's
        --check and the drainer's coverage), in a surrogate holding this checkout's
        scripts and record: a new tool born wrapped passes and is named BORN, and the
        record is untouched; a new tool with an unwrapped sys.exit(main()) guard is
        refused by both."""
        from lib import guard_codemod as gc
        root = self.tmp / "studio"
        (root / "vault" / "tools").mkdir(parents=True)
        (root / gc.RECORD_DIR_REL).mkdir(parents=True)
        for rel in (gc.MANIFEST_REL, gc.BASELINE_REL):
            shutil.copy2(STUDIO / rel, root / rel)
        for src in sorted(TOOLS.glob("*.py")):
            shutil.copy2(src, root / "vault" / "tools" / src.name)
        record_before = (root / gc.MANIFEST_REL).read_bytes()
        codemod = [sys.executable, "-B", str(TOOLS / "lib" / "guard_codemod.py"), "--root", str(root)]
        cover = [sys.executable, "-B", str(self.DRAIN), "coverage", "--json", "--studio-root", str(root)]
        env = child_env(self.root)
        born = root / "vault" / "tools" / "t94-born-tool.py"

        born.write_text(self.BORN_WRAPPED, encoding="utf-8")
        check = subprocess.run(codemod + ["--check"], capture_output=True, text=True, timeout=300, env=env)
        self.assertEqual(check.returncode, 0, check.stdout[-1500:])
        self.assertIn("BORN    vault/tools/t94-born-tool.py  [run]", check.stdout)
        self.assertIn("manifest vault/tools/lib/guard_codemod_record/guard-manifest.json: current",
                      check.stdout)
        cov = self._json(subprocess.run(cover, capture_output=True, text=True, timeout=300, env=env))
        # Membership, never equality: real tools born after the record are copied too.
        self.assertIn("vault/tools/t94-born-tool.py", cov["manifest"]["born_wrapped"])
        self.assertEqual(cov["manifest"]["drift"], [])
        self.assertTrue(cov["covered"])
        self.assertEqual((root / gc.MANIFEST_REL).read_bytes(), record_before, "the record grew")

        born.write_text(self.BORN_UNWRAPPED, encoding="utf-8")
        check = subprocess.run(codemod + ["--check"], capture_output=True, text=True, timeout=300, env=env)
        self.assertEqual(check.returncode, 1, check.stdout[-1500:])
        self.assertIn("REFUSED: vault/tools/t94-born-tool.py: not in the v1.101 record and not wrapped",
                      check.stdout)
        proc = subprocess.run(cover, capture_output=True, text=True, timeout=300, env=env)
        cov = self._json(proc)
        self.assertEqual(proc.returncode, 1, "an unwrapped born tool must fail coverage")
        self.assertEqual([u["path"] for u in cov["unwrapped"]], ["vault/tools/t94-born-tool.py"])
        self.assertFalse(cov["covered"])
        # Argus A197's G2: an unwrapped born tool is never listed as born-wrapped, and it
        # reads as drift. Without these, dropping the drainer's `and live[path] == "wrapped"`
        # left this pair green while coverage printed "BORN ... wrapped at birth".
        self.assertNotIn("vault/tools/t94-born-tool.py", cov["manifest"]["born_wrapped"])
        self.assertIn("vault/tools/t94-born-tool.py", [d["path"] for d in cov["manifest"]["drift"]])

    def test_the_git_process_filter_is_never_wrapped_and_a_checkout_writes_no_line(self):
        """T91 evt 602 / Argus ruling: tropo-navblock-strip.py is this repository's git
        process filter, so git itself runs it during checkout. It stays byte-identical to
        its pre-wrap guard, and a checkout across the log's landing, in a throwaway
        clone with the filter configured, completes cleanly and writes no line."""
        from lib import guard_codemod as gc
        live = gc.classify_source((TOOLS / "tropo-navblock-strip.py").read_text(encoding="utf-8"))
        self.assertEqual(live["status"], "unwrapped", "the git filter must never be wrapped")
        self.assertNotIn("tool_run", (TOOLS / "tropo-navblock-strip.py").read_text(encoding="utf-8"))
        from git_env import git_run
        clone = self.tmp / "filter-clone"
        git_run("clone", "-q", "--shared", "--no-checkout", str(STUDIO), str(clone), cwd=self.tmp,
                timeout=600)
        filt = f"python3 {TOOLS / 'tropo-navblock-strip.py'} --process"
        git_run("config", "filter.navblockstrip.process", filt, cwd=clone)
        env = child_env(self.root)          # were the filter wrapped, its lines would land here
        pre_log = "3d9ba2f05"               # the spec's lock commit on main, before the log existed
        tip = git_run("rev-parse", "HEAD", cwd=STUDIO).stdout.strip()
        for target in (pre_log, tip, pre_log):
            with self.subTest(checkout=target):
                done = subprocess.run(["git", "-C", str(clone), "checkout", "-q", "--detach", target],
                                      env=env, capture_output=True, text=True, timeout=900)
                self.assertEqual(done.returncode, 0, done.stderr[-1500:])
                self.assertEqual(git_run("status", "--porcelain", "--untracked-files=no", cwd=clone).stdout, "")
        self.assertEqual(tree_listing(self.log), {}, "the git filter wrote a tool-log line")
        self.assertFalse((clone / ".tropo-studio" / "tool-log").exists())

    def test_a_hand_guard_is_wrapped_only_when_every_path_passes_the_call(self):
        from lib import guard_codemod as gc
        head = "import sys\n\ndef main():\n    return 0\n\nif __name__ == \"__main__\":\n"
        imp = "    from lib import tool_run\n"
        wrapped = (head + "    flag = '--soft' in sys.argv\n    def _cli():\n        return main()\n"
                   + imp + "    tool_run.run(_cli, __file__)\n")
        self.assertEqual(gc.classify_source(wrapped)["status"], "wrapped")
        unwrapped = {
            "a call before the wrap": head + "    print('x')\n" + imp + "    tool_run.run(main, __file__)\n",
            "a raise before the wrap": (head + "    if len(sys.argv) > 5:\n        raise SystemExit(3)\n"
                                        + imp + "    tool_run.run(main, __file__)\n"),
            "a call after run_bare": head + imp + "    tool_run.run_bare(main, __file__)\n    print('x')\n",
            "a conditional wrap": head + imp + "    if sys.argv:\n        tool_run.run(main, __file__)\n",
        }
        for label, text in unwrapped.items():
            with self.subTest(unwrapped=label):
                live = gc.classify_source(text)
                self.assertEqual((live["status"], live["live_dialect"]), ("unwrapped", gc.MULTI))


# ---------------------------------------------------------------------------------
class T8Overhead(_Tmp):
    """AC9: wrapper import plus the begin and end appends add at most 20 ms p95 over 50
    cold runs of a no-op wrapped tool, paired against an unwrapped twin, with no session
    variables and with a Claude session's variables set; lib.event_identity is never
    imported. The clock runs INSIDE each child, from just before the wrapper import to
    the moment SystemExit leaves tool_run.run(), so launch and teardown fall outside it
    on both sides. The first measured run is the result: no retry, no expectedFailure.
    """

    REPS = 50
    BUDGET_MS = 20.0
    CLOCK_HEAD = ("import sys, time\n"
                  "start = time.perf_counter_ns()\n"
                  "try:\n")
    CLOCK_TAIL = ("\nexcept SystemExit:\n"
                  "    elapsed = time.perf_counter_ns() - start\n"
                  "    print(elapsed, 'lib.event_identity' in sys.modules)\n"
                  "    raise\n")

    @staticmethod
    def _p95(samples):
        return sorted(samples)[int(0.95 * (len(samples) - 1))]

    def _tools(self, delay_s=0.0):
        studio = surrogate(self.tmp, "t8-studio")
        clone_instance.load_or_create_clone_instance_uid(studio)   # a real Studio has one
        twin = self.tmp / "t8-twin.py"
        twin.write_text(self.CLOCK_HEAD + "    def main(): return 0\n    sys.exit(main())\n"
                        + self.CLOCK_TAIL, encoding="utf-8")
        body = (f"    sys.path.insert(0, {str(TOOLS)!r})\n"
                "    from lib import tool_run\n")
        if delay_s:
            body += ("    from lib import tool_log\n"
                     "    _append = tool_log._append\n"
                     "    def _slow(path, line):\n"
                     f"        time.sleep({delay_s!r})\n"
                     "        return _append(path, line)\n"
                     "    tool_log._append = _slow\n")
        body += "    def main(): return 0\n    tool_run.run(main, __file__)\n"
        wrapped = studio / "vault" / "tools" / ("t8-slow.py" if delay_s else "t8-noop.py")
        wrapped.write_text(self.CLOCK_HEAD + body + self.CLOCK_TAIL, encoding="utf-8")
        return twin, wrapped, studio

    def _measure(self, twin, wrapped, env):
        deltas, imported = [], set()
        for _ in range(self.REPS):
            a = run(twin, env, timeout=60)
            b = run(wrapped, env, timeout=60)
            self.assertEqual((a.returncode, b.returncode), (0, 0), (a.stderr, b.stderr))
            a_ns, _ = a.stdout.split()
            b_ns, b_ei = b.stdout.split()
            imported.add(b_ei)
            deltas.append((int(b_ns) - int(a_ns)) / 1e6)
        return {"p95": self._p95(deltas), "first": deltas[0], "min": min(deltas), "max": max(deltas),
                "event_identity_imported": imported}

    def _arm(self, label, extra, shard):
        twin, wrapped, studio = self._tools()
        root = self.tmp / f"root-{label}"
        m = self._measure(twin, wrapped, child_env(root, **extra))
        print(f"\n[AC9 {label}] in-child paired p95 {m['p95']:.3f} ms over {self.REPS} cold runs "
              f"(first {m['first']:.3f}, min {m['min']:.3f}, max {m['max']:.3f}); budget {self.BUDGET_MS} ms",
              file=sys.stderr)
        rows = log_lines(root / "tool-log")
        self.assertEqual([s.name for s in shard_files(root / "tool-log")], [shard])
        self.assertEqual(sum(r["k"] == "begin" for r in rows), self.REPS, "a timed run lost its begin")
        self.assertEqual(sum(r["k"] == "end" for r in rows), self.REPS, "a timed run lost its end")
        self.assertEqual(m["event_identity_imported"], {"False"}, "the wrapper imported lib.event_identity")
        self.assertLessEqual(m["p95"], self.BUDGET_MS, f"{label} p95 {m['p95']:.3f} ms exceeds the budget")

    def test_cold_no_session_within_budget(self):
        self._arm("no session", {}, f"unbound-{MONTH}.jsonl")

    def test_cold_claude_session_within_budget(self):
        self._arm("claude session", {"TROPO_BOOT_READ_HARNESS": "claude",
                                     "TROPO_BOOT_READ_SESSION_ID": "t8-claude-session",
                                     "TROPO_BOOT_READ_ROOT": str(self.tmp)},
                  "claude-t8-claude-session.jsonl")

    def test_a_25ms_delay_in_the_append_is_detected(self):
        """The clock's own control: a sleep inside _append must land inside the clock."""
        twin, slow, _ = self._tools(delay_s=0.025)
        m = self._measure(twin, slow, child_env(self.root))
        print(f"\n[AC9 delay control +25 ms per append] p95 {m['p95']:.3f} ms", file=sys.stderr)
        self.assertGreater(m["p95"], self.BUDGET_MS, "a 25 ms append delay was not detected")


# ---------------------------------------------------------------------------------
def _continue_fixture(test, *, log=False):
    """test_compact_continue's real throwaway Studio (lineage, activation run, git
    remote), plus the telemetry registry and the SessionStart observer. With `log`, the
    Studio already has a clone id and its log folder, as one that bound in an earlier
    session does; without it, --bind-session is what creates them."""
    from test_compact_continue import ContinueFixture
    fx = ContinueFixture()
    test.addCleanup(fx.close)
    shutil.copytree(STUDIO / "vault" / "schema", fx.root / "vault" / "schema", dirs_exist_ok=True)
    for name in ("tropo-boot-read-observe.py", "tropo-commit.py", "tropo-drain-tool-telemetry.py"):
        shutil.copy2(TOOLS / name, fx.root / "vault" / "tools" / name)
    if log:
        clone_instance.load_or_create_clone_instance_uid(fx.root)
        (fx.root / ".tropo-studio" / "tool-log").mkdir(parents=True, exist_ok=True)
    return fx


def _fixture_env():
    from test_compact_continue import fixture_env
    return fixture_env()        # no GIT_*, no TROPO_*: the log lives in the fixture's tree


def _observe(root: Path, session: str) -> dict:
    """The real SessionStart observer, its environment file consumed as the harness does."""
    import shlex
    envfile = root / f"claude-env-{session}"
    base = _fixture_env()
    done = subprocess.run([sys.executable, "-B", str(root / "vault/tools/tropo-boot-read-observe.py"),
                           "session-start", "--vault-root", str(root)],
                          cwd=root, env=dict(base, CLAUDE_ENV_FILE=str(envfile)), text=True,
                          capture_output=True, timeout=60,
                          input=json.dumps(dict(session_id=session, cwd=str(root),
                                                hook_event_name="SessionStart", source="startup")))
    assert done.returncode == 0, done.stderr
    env = dict(base)
    for line in envfile.read_text().splitlines():
        key, value = line[len("export "):].split("=", 1) if line.startswith("export ") else line.split("=", 1)
        env[key] = shlex.split(value)[0]
    assert env.get("TROPO_BOOT_READ_SESSION_ID") == session, env
    return env


def _cc(root: Path, env: dict, *argv):
    return subprocess.run([sys.executable, "-B", str(root / "vault/tools/tropo-compact-continue.py"), *argv],
                          cwd=root, env=env, capture_output=True, text=True, timeout=120)


def _bind(fx, env):
    return _cc(fx.root, env, "--studio", str(fx.root), "--agent", "talos", "--generation", fx.gen,
               "--activation-run", f"playbook-runs/agent-activation-talos-{fx.gen}-2026-08-12",
               "--bind-session")


def _without_log_module(env: dict) -> dict:
    """`env` with no PYTHONPATH, for a fixture whose lib/tool_log.py was deleted. `lib`
    is a namespace package, so a PYTHONPATH entry holding another Studio's vault/tools
    (the runner exports this checkout's, absolute) lends a child that Studio's
    tool_log, and the deletion tests nothing (measured by T92 under the runner)."""
    return {k: v for k, v in env.items() if k != "PYTHONPATH"}


def _assert_log_module_absent(test, root: Path, env: dict):
    """The precondition, measured in the child's own environment: lib.tool_log cannot
    be imported from `root`'s vault/tools."""
    probe = subprocess.run([sys.executable, "-B", "-c", "import lib.tool_log"],
                           cwd=root / "vault" / "tools", env=env, capture_output=True,
                           text=True, timeout=60)
    test.assertNotEqual(probe.returncode, 0,
                        "lib.tool_log still imports here: the fixture did not remove it")


class T9ReadTimeAttribution(_Tmp):
    """AC7: the agent is joined at read time from durable session lines."""

    def test_the_bound_session_attributes_every_matching_call_anywhere(self):
        fx = _continue_fixture(self, log=True)     # calls before the bind are logged too
        root, sid = fx.root, "t9-bound-session"
        env = _observe(root, sid)
        before = _cc(root, env, "--print-trigger")                 # a call BEFORE the bind
        self.assertEqual(before.returncode, 0, before.stderr)
        bound = _bind(fx, env)
        self.assertEqual(bound.returncode, 0, bound.stderr)
        result = json.loads(bound.stdout)
        self.assertEqual(result["status"], "bound")
        self.assertEqual(result.get("tool_log_session_line"), "written")
        log = root / ".tropo-studio" / "tool-log"
        sessions = [r for r in log_lines(log) if r["k"] == "session"]
        self.assertEqual([(s["harness"], s["sess"], s["agent"], s["generation"]) for s in sessions],
                         [("claude", sid, "talos", fx.gen)])
        after = _cc(root, env, "--print-trigger")
        self.assertEqual(after.returncode, 0, after.stderr)
        # The same session's call on ANOTHER machine, with no session line of its own.
        other = log / "0123456789abcdef" / f"claude-{sid}.jsonl"
        plant(other, begin_row("c" * 32, tool="elsewhere.py", sess=sid, harness="claude"),
              end_row("c" * 32))
        # Unbound, codex, and ambiguous calls.
        stranger = _cc(root, dict(env, TROPO_BOOT_READ_SESSION_ID="t9-other-session"), "--print-trigger")
        self.assertEqual(stranger.returncode, 0, stranger.stderr)
        codex = {k: v for k, v in _fixture_env().items()}
        codex["CODEX_THREAD_ID"] = "t9-codex-thread"
        self.assertEqual(_cc(root, codex, "--print-trigger").returncode, 0)
        amb = log / "0123456789abcdef" / "claude-t9-amb.jsonl"
        plant(amb, session_row("t9-amb", "talos", "T41"), session_row("t9-amb", "talos", "T42"),
              begin_row("d" * 32, tool="amb.py", sess="t9-amb", harness="claude"), end_row("d" * 32))
        # The report must never consult lineage, resident markers or the binding journal.
        shutil.rmtree(root / "agents" / "talos")
        for journal in (root / ".tropo" / "flags").glob("boot-read-receipt-*.jsonl"):
            journal.unlink()
        rep = report_of(root)
        label = f"talos {fx.gen}"
        matching = [r for r in log_lines(log) if r["k"] == "begin" and r["sess"] == sid]
        self.assertGreaterEqual(len(matching), 4)          # before, bind, after, elsewhere
        self.assertEqual(rep["agents"].get(label), len(matching), rep["agents"])
        self.assertEqual(rep["machines"]["0123456789abcdef"]["agents"], {label: 1, "ambiguous": 1})
        unknown = {(g["harness"], g["sess"]): g["calls"] for g in rep["attribution"]["unknown"]}
        self.assertEqual(unknown.get(("claude", "t9-other-session")), 1)
        self.assertEqual(unknown.get(("codex", "t9-codex-thread")), 1)
        amb_groups = rep["attribution"]["ambiguous"]
        self.assertEqual([(g["sess"], g["bindings"]) for g in amb_groups],
                         [("t9-amb", ["talos T41", "talos T42"])])

    def test_a_rebind_writes_a_later_line_that_reads_as_one_binding(self):
        fx = _continue_fixture(self)
        env = _observe(fx.root, "t9-rebind")
        for _ in range(2):
            done = _bind(fx, env)
            self.assertEqual(json.loads(done.stdout).get("tool_log_session_line"), "written", done.stderr)
        log = fx.root / ".tropo-studio" / "tool-log"
        self.assertEqual(sum(r["k"] == "session" for r in log_lines(log)), 2)
        rep = report_of(fx.root)
        self.assertEqual(rep["attribution"]["ambiguous"], [])
        self.assertEqual(set(rep["agents"]) - {"unknown"}, {f"talos {fx.gen}"})

    def test_session_key_is_one_function_for_writer_and_report(self):
        self.assertEqual(tool_log.session_key({"TROPO_BOOT_READ_HARNESS": "claude",
                                               "TROPO_BOOT_READ_SESSION_ID": "s-1"}), ("claude", "s-1"))
        self.assertEqual(tool_log.session_key({"TROPO_BOOT_READ_SESSION_ID": "s-1"}), ("unknown", None))
        self.assertEqual(tool_log.session_key({"CODEX_SESSION_ID": "c-2"}), ("codex", "c-2"))
        self.assertEqual(tool_log.session_key({"CODEX_THREAD_ID": "t-1", "CODEX_SESSION_ID": "c-2"}),
                         ("codex", "t-1"))
        self.assertEqual(tool_log.session_key({"TROPO_BOOT_READ_HARNESS": "claude",
                                               "TROPO_BOOT_READ_SESSION_ID": "has space"}), ("claude", None))

    def test_an_unimportable_tool_log_skips_the_session_line_and_the_bind_stands(self):
        """Argus A195's ruling on T91's review finding 3 (evt 1413): in a Studio whose
        lib/tool_log.py is missing (a partial checkout, a copied tool) the bind still
        succeeds, exits 0 and names the skipped session line. Red before the ruling:
        the import raised after the binding was recorded and the command exited 1."""
        fx = _continue_fixture(self)
        (fx.root / "vault" / "tools" / "lib" / "tool_log.py").unlink()
        with mock.patch.dict(os.environ):
            os.environ.pop("PYTHONPATH", None)      # _without_log_module, for the observer too
            env = _observe(fx.root, "t9-no-log")
        _assert_log_module_absent(self, fx.root, env)
        done = _bind(fx, env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["status"], "bound")
        self.assertTrue(result["tool_log_session_line"].startswith("skipped: tool_log unavailable: "),
                        result["tool_log_session_line"])
        self.assertFalse((fx.root / ".tropo-studio" / "tool-log").exists())


# ---------------------------------------------------------------------------------
class T10ExitSemantics(_Tmp):
    """AC8: exit and output byte-identical across the wrap, per dialect."""

    DIALECTS = [
        ("sys.exit", "sys.exit(main())", "tool_run.run(main, __file__)"),
        ("raise SystemExit", "raise SystemExit(main())", "tool_run.run(main, __file__)"),
        ("bare call", "main()", "tool_run.run_bare(main, __file__)"),
        ("KeyboardInterrupt wrapper",
         "try:\n        sys.exit(main())\n    except KeyboardInterrupt:\n        sys.exit(130)",
         "try:\n        tool_run.run(main, __file__)\n    except KeyboardInterrupt:\n        sys.exit(130)"),
    ]
    TWIN = textwrap.dedent('''\
        import sys
        {imports}

        def main():
            sys.stdout.write({stdout!r})
            sys.stderr.write({stderr!r})
            {body}

        if __name__ == "__main__":
            {guard}
        ''')

    def _pair(self, label, unwrapped, wrapped, *, body, stdout="out-marker\n", stderr="err-marker\n"):
        slug = "".join(c for c in label if c.isalnum()).lower()
        studio = surrogate(self.tmp, f"studio-{slug}")
        before = self.tmp / f"before_{slug}.py"
        after = studio / "vault" / "tools" / f"after_{slug}.py"
        for path, guard, imports in ((before, unwrapped, ""),
                                     (after, wrapped, f"sys.path.insert(0, {str(TOOLS)!r})\n"
                                                      "from lib import tool_run")):
            path.write_text(self.TWIN.format(imports=imports, stdout=stdout, stderr=stderr,
                                             body=body, guard=guard), encoding="utf-8")
        root = self.tmp / f"root-{slug}"
        return run(before, child_env(root)), run(after, child_env(root)), root / "tool-log"

    def test_every_dialect_is_byte_identical_across_the_wrap(self):
        for label, unwrapped, wrapped in self.DIALECTS:
            for body in ("return 0", "return 7", "return {'truthy': True}"):
                with self.subTest(dialect=label, body=body):
                    a, b, _ = self._pair(label, unwrapped, wrapped, body=body)
                    self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr),
                                     f"{label}: exit or output changed across the wrap")

    def test_the_bare_dialect_discards_a_truthy_return_exactly_as_before(self):
        a, b, log = self._pair("bare call", "main()", "tool_run.run_bare(main, __file__)",
                               body="return {'truthy': True}", stderr="")
        self.assertEqual((a.returncode, b.returncode), (0, 0))
        self.assertEqual((a.stdout, a.stderr), (b.stdout, b.stderr))
        end = [r for r in log_lines(log) if r["k"] == "end"][0]
        self.assertEqual((end["out"], end["exit"]), ("succeeded", 0))

    def test_the_named_bare_representative_returns_truthy_and_exits_zero(self):
        """vault/tools/tropo-generate-update-manifest.py, named by AC8."""
        out = self.tmp / "manifest.json"
        proc = run(TOOLS / "tropo-generate-update-manifest.py",
                   child_env(self.root, NEXT_PUBLIC_SUPABASE_URL="https://surrogate.invalid"),
                   "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        self.assertIn("Written to", proc.stdout, "the run must REACH main's return")
        self.assertTrue(out.is_file())

    #: Tools that ran standalone before the wrap (45 of 137 at baseline 3d9ba2f05, by
    #: `--help` from an empty folder), one or more per guard form.
    STANDALONE = (("tropo-smoke.py", "try-KeyboardInterrupt, hand, stdlib-only"),
                  ("tropo-boot-run.py", "raise SystemExit, hand"),
                  ("tropo-preflight.py", "try-KeyboardInterrupt, codemod"),
                  ("tropo-test.py", "sys.exit, codemod"),
                  ("tropo-sweep-stale-roots.py", "bare call, codemod"),
                  ("tropo-render-architecture-review.py", "raise SystemExit, lambda, codemod"),
                  ("tropo-office-styles.py", "multi-statement, run_bare"))

    def test_a_wrapped_tool_copied_alone_runs_exactly_as_before(self):
        """Argus A195 ruling 6 (Metis's smoke and boot-run regressions): copied into an
        empty folder with no lib/ beside it, a wrapped tool degrades to its pre-wrap
        dialect. Exit and output equal the same tool run in place, and baseline main's."""
        for name, dialect in self.STANDALONE:
            with self.subTest(tool=name, dialect=dialect):
                alone = self.tmp / f"alone-{name}"
                alone.mkdir()
                shutil.copy2(TOOLS / name, alone / name)
                env = child_env(self.root, PYTHONPATH=None)
                copied = run(alone / name, env, "--help", cwd=alone)
                in_place = run(TOOLS / name, env, "--help", cwd=alone)
                self.assertNotIn("ModuleNotFoundError", copied.stderr)
                self.assertEqual((copied.returncode, copied.stdout, copied.stderr),
                                 (in_place.returncode, in_place.stdout, in_place.stderr))

    def test_keyboard_interrupt_dialect_keeps_its_own_exit_code(self):
        label, unwrapped, wrapped = self.DIALECTS[3]
        a, b, log = self._pair(label, unwrapped, wrapped, body="raise KeyboardInterrupt")
        self.assertEqual((a.returncode, b.returncode), (130, 130))
        self.assertEqual((a.stdout, a.stderr), (b.stdout, b.stderr))
        self.assertEqual([r["out"] for r in log_lines(log) if r["k"] == "end"], ["interrupted"])


class T10StampPath(_Tmp):
    """AC8: the build tool's stamp-only dispatch runs inside the wrapper, recorded,
    with its exit unchanged."""

    BUILDER = TOOLS / "tropo-build-release.py"
    GUARD_LINE = "\nif __name__ == '__main__':\n"
    #: The guard as 4259336f4 shipped it: the stamp exits BEFORE the wrapper.
    PRE_FIX_GUARD = ("\nif __name__ == '__main__':\n"
                     "    _stamp_rc = stamp_only_dispatch(sys.argv)\n"
                     "    if _stamp_rc is not None:\n"
                     "        raise SystemExit(_stamp_rc)\n"
                     "    from lib import tool_run\n"
                     "    tool_run.run_bare(main, __file__)\n")

    def _scratch_builder(self, *, pre_fix: bool) -> Path:
        home = surrogate(self.tmp, "studio-pre-fix" if pre_fix else "studio")
        shutil.copytree(TOOLS / "lib", home / "vault" / "tools" / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(STUDIO / ".tropo" / "scripts", home / ".tropo" / "scripts",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(STUDIO / "vault" / "schema", home / "vault" / "schema")
        (home / ".tropo" / "version.md").write_text("v1.99.0\n", encoding="utf-8")
        source = self.BUILDER.read_text(encoding="utf-8")
        if pre_fix:
            self.assertEqual(source.count(self.GUARD_LINE), 1, "the builder's guard moved; re-aim")
            source = source[:source.index(self.GUARD_LINE)] + self.PRE_FIX_GUARD
        builder = home / "vault" / "tools" / self.BUILDER.name
        builder.write_text(source, encoding="utf-8")
        return builder

    def _ends(self, root):
        rows = log_lines(Path(root) / "tool-log")
        ids = {r["i"] for r in rows if r["k"] == "begin" and r["tool"] == self.BUILDER.name}
        return [(r["out"], r["exit"]) for r in rows if r["k"] == "end" and r["i"] in ids]

    def test_a_successful_stamp_is_recorded(self):
        builder = self._scratch_builder(pre_fix=False)
        done = run(builder, child_env(self.root), "--stamp-version", "1.100.0")
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        self.assertEqual((builder.parents[2] / ".tropo" / "version.md").read_bytes(), b"v1.100.0\n")
        self.assertEqual(self._ends(self.root), [("succeeded", 0)])

    def test_a_refused_stamp_is_recorded_with_its_exact_exit_code(self):
        builder = self._scratch_builder(pre_fix=False)
        done = run(builder, child_env(self.root), "--stamp-version", "not-a-version")
        self.assertEqual(done.returncode, 2, done.stderr[-600:])
        self.assertEqual(self._ends(self.root), [("failed", 2)])

    def test_the_pre_fix_guard_exits_identically_and_records_nothing(self):
        fixed, old = self._scratch_builder(pre_fix=False), self._scratch_builder(pre_fix=True)
        old_root = self.tmp / "root-pre-fix"
        for argv in (["--stamp-version", "1.100.0"], ["--stamp-version", "not-a-version"]):
            with self.subTest(argv=argv):
                new_run = run(fixed, child_env(self.root), *argv)
                old_run = run(old, child_env(old_root), *argv)
                self.assertEqual((old_run.returncode, old_run.stdout, old_run.stderr),
                                 (new_run.returncode, new_run.stdout, new_run.stderr))
        self.assertEqual(self._ends(old_root), [], "the pre-fix guard recorded a stamp")
        self.assertEqual(len(self._ends(self.root)), 2)


class T10CommitNothing(_Tmp):
    """AC8: tropo-commit.py with nothing named to commit reports NOTHING and exits 0,
    whatever the log holds."""

    EXPECTED = "NOTHING TO COMMIT: every named path already matches HEAD; nothing was touched\n"

    def test_nothing_to_commit_stays_nothing_with_a_dirty_log(self):
        from git_env import git_run, init_repo
        studio = surrogate(self.tmp, log=True)     # this Studio keeps a log
        shutil.copytree(TOOLS / "lib", studio / "vault" / "tools" / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(STUDIO / "vault" / "schema", studio / "vault" / "schema")
        shutil.copy2(TOOLS / "tropo-commit.py", studio / "vault" / "tools" / "tropo-commit.py")
        (studio / ".gitignore").write_text(".tropo-studio/event-writer-instance.json\n")
        (studio / "x.txt").write_text("unchanged\n")
        init_repo(studio)
        git_run("add", "-A", cwd=studio)
        git_run("commit", "-q", "-m", "base", cwd=studio)
        head = git_run("rev-parse", "HEAD", cwd=studio).stdout
        env = child_env()               # no root: the log lives in this repository's tree
        tool = studio / "vault" / "tools" / "tropo-commit.py"
        for attempt in range(2):        # the second run finds the first run's lines untracked
            with self.subTest(attempt=attempt):
                done = run(tool, env, "-m", "nothing", "--", "x.txt", cwd=studio)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, self.EXPECTED, ""))
        self.assertEqual(git_run("rev-parse", "HEAD", cwd=studio).stdout, head)
        status = git_run("status", "--porcelain", "--untracked-files=all", cwd=studio).stdout
        self.assertIn(".tropo-studio/tool-log/", status, "the log must hold uncommitted lines here")


# ---------------------------------------------------------------------------------
class T11ReaderRobustness(_Tmp):
    """AC11: distinct call ids, partial tails, unreadable lines, parallel writers."""

    def _shard(self, machine="1111111111111111", name="unbound-2026-01.jsonl"):
        return self.log / machine / name

    def test_a_shard_whose_lines_appear_twice_counts_each_call_once(self):
        studio = surrogate(self.tmp)
        shard = self._shard()
        for n in range(3):
            plant(shard, begin_row(f"{n:032x}", tool="dup.py"), end_row(f"{n:032x}"))
        shard.write_bytes(shard.read_bytes() * 2)
        log = tool_log.read_log(self.log)
        self.assertEqual(log["stats"]["duplicates"], 6)
        rep = report_of(studio, self.root)
        self.assertEqual(rep["calls"], 3)
        self.assertEqual(rep["tools"]["dup.py"]["count"], 3)
        self.assertEqual(rep["tools"]["dup.py"]["outcomes"], {"succeeded": 3})

    def test_a_partial_tail_is_skipped_and_counted(self):
        for tail in (json.dumps(end_row("0" * 32)), '{"k":"end","v":1,"i":"'):
            with self.subTest(tail=tail):
                shutil.rmtree(self.log, ignore_errors=True)
                shard = self._shard()
                plant(shard, begin_row("0" * 32))
                with open(shard, "a", encoding="utf-8") as fh:
                    fh.write(tail)                               # no newline
                log = tool_log.read_log(self.log)
                self.assertEqual((log["stats"]["partial_tail"], log["stats"]["unreadable"]), (1, 0))
                self.assertEqual([l["row"]["k"] for l in log["lines"]], ["begin"])
                self.assertEqual(log["last_ids"], {"0" * 32})

    def test_legal_json_of_the_wrong_types_is_unreadable_never_a_crash(self):
        """Metis's finding 2: a non-final {"k": []} made read_log raise TypeError."""
        bad = {"k as list": {"k": []}, "k as dict": {"k": {}}, "k as int": {"k": 1},
               "k as null": {"k": None}, "i as int": dict(begin_row("5" * 32), i=5),
               "ms as string": dict(end_row("5" * 32), ms="3"), "a bare list": [1, 2],
               "a bare string": "begin"}
        for label, row in bad.items():
            with self.subTest(label):
                shutil.rmtree(self.log, ignore_errors=True)
                shard = self._shard()
                shard.parent.mkdir(parents=True)
                shard.write_text(json.dumps(row) + "\n", encoding="utf-8")     # not the last line
                plant(shard, begin_row("1" * 32))
                log = tool_log.read_log(self.log)
                self.assertEqual(log["stats"]["unreadable"], 1)
                self.assertEqual([l["row"]["i"] for l in log["lines"]], ["1" * 32])
                self.assertEqual(report_of(surrogate(self.tmp), self.root)["calls"], 1)

    def test_a_malformed_line_that_is_not_last_is_unreadable_never_dropped_silently(self):
        shard = self._shard()
        plant(shard, begin_row("1" * 32))
        with open(shard, "a", encoding="utf-8") as fh:
            fh.write("{not json\n")
            fh.write(json.dumps(dict(begin_row("2" * 32), argv="x")) + "\n")   # illegal key
        plant(shard, end_row("1" * 32))
        log = tool_log.read_log(self.log)
        self.assertEqual(log["stats"]["unreadable"], 2)
        self.assertEqual([l["row"]["k"] for l in log["lines"]], ["begin", "end"])

    def test_eight_parallel_writers_produce_1600_whole_begin_lines(self):
        studio = surrogate(self.tmp)
        clone_instance.load_or_create_clone_instance_uid(studio)
        tool_file = studio / "vault" / "tools" / "t11-writer.py"
        script = self.tmp / "writer.py"
        script.write_text(textwrap.dedent(f'''\
            import os, sys
            sys.path.insert(0, {str(TOOLS)!r})
            from lib import tool_log
            for _ in range(200):
                tool_log.begin(os.urandom(16).hex(), {str(tool_file)!r})
            '''), encoding="utf-8")
        env = child_env(self.root, TROPO_BOOT_READ_HARNESS="claude", TROPO_BOOT_READ_SESSION_ID="t11")
        procs = [subprocess.Popen([sys.executable, "-B", str(script)], env=env) for _ in range(8)]
        self.assertEqual([p.wait(timeout=300) for p in procs], [0] * 8)
        shards = shard_files(self.log)
        self.assertEqual([s.name for s in shards], ["claude-t11.jsonl"])
        raw = shards[0].read_bytes()
        self.assertTrue(raw.endswith(b"\n"))
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(len(rows), 1600)
        self.assertEqual({r["k"] for r in rows}, {"begin"})
        self.assertEqual(len({r["i"] for r in rows}), 1600)
        self.assertEqual(tool_log.read_log(self.log)["stats"]["unreadable"], 0)

    def test_a_line_legal_when_written_stays_legal_whatever_the_reader_registry_says(self):
        """Argus A195's ruling on T91's review finding 1 (evt 1413; Metis reproduced it,
        evt 695): the writer's credential screen is the privacy gate, and the reader
        checks keys and shapes only. A session, begin and end written by the real writer
        under the real registry read back as one attributed call when the reader's
        registry is missing, and when it gained a prefix matching the session after the
        write. Red before the ruling: the two lines carrying the session id (session and
        begin) read unreadable, the end line alone survives, and no call is attributed."""
        studio = surrogate(self.tmp)
        sid, label = "abc-123", "talos T92"
        env = child_env(self.root, TROPO_BOOT_READ_HARNESS="claude", TROPO_BOOT_READ_SESSION_ID=sid)
        self.assertEqual(tool_log.write_session(studio, "talos", "T92", env), "written")
        done = run(write_tool(studio, "t11-registry.py"), env)
        self.assertEqual(done.returncode, 0, done.stderr)
        written = report_of(studio, self.root)
        self.assertEqual((written["calls"], written["agents"].get(label)), (1, 1), written["agents"])
        registry = json.loads((STUDIO / tool_log.REGISTRY_REL).read_text(encoding="utf-8"))
        registry["credential_token_prefixes"] = list(registry["credential_token_prefixes"]) + ["abc"]
        grown = self.tmp / "grown-registry.json"
        grown.write_text(json.dumps(registry), encoding="utf-8")
        arms = {"the registry missing": self.tmp / "absent" / "tool-telemetry-registry.json",
                "a matching prefix added after the write": grown}
        for arm, registry_path in arms.items():
            with self.subTest(arm), mock.patch.object(tool_log, "REGISTRY_REL", registry_path), \
                    mock.patch.object(tool_log, "_PREFIXES", []):
                # The changed policy is in force: the writer would now write this session as null.
                self.assertEqual(tool_log.session_key(env), ("claude", None))
                log = tool_log.read_log(self.log)
                self.assertEqual((log["stats"]["unreadable"], len(log["lines"])), (0, 3), log["stats"])
                rep = report_of(studio, self.root)
                self.assertEqual((rep["calls"], rep["agents"].get(label)), (1, 1), rep["agents"])
                self.assertEqual(rep["attribution"]["unknown"], [])


# ---------------------------------------------------------------------------------
class T12TwoClone(_Tmp):
    """AC12: a bare origin, two clones, real tropo-commit.py and the real retirement
    close; B's calls reach A through an ordinary pull. GIT_* scrubbed, cwd pinned."""

    def _git(self, cwd, *args):
        done = subprocess.run(["git", "-C", str(cwd), *args], cwd=str(cwd), env=_fixture_env(),
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, f"git {args}: {done.stderr}")
        return done.stdout

    def _begin_ids(self, log):
        return {r["i"]: r for r in log_lines(log) if r["k"] == "begin"}

    def test_b_calls_reach_a_through_commit_retirement_close_and_pull(self):
        fx = _continue_fixture(self)
        B, gen = fx.root, fx.gen
        (B / ".gitignore").write_text(".tropo-studio/event-writer-instance.json\n")
        self._git(B, "add", "-A")
        self._git(B, "commit", "-q", "-m", "fixture: tools for the tool-call log")
        self._git(B, "push", "-q", "origin", "main")
        A = fx.tmp / "clone-a"
        self._git(fx.tmp, "clone", "-q", str(fx.remote), str(A))
        env0 = _fixture_env()
        envB = _observe(B, "t12-session")
        self.assertEqual(json.loads(_bind(fx, envB).stdout).get("tool_log_session_line"), "written")
        self.assertEqual(_cc(B, envB, "--print-trigger").returncode, 0)
        b_machine = clone_instance.load_or_create_clone_instance_uid(B)
        b_log = B / ".tropo-studio" / "tool-log"
        a_log = A / ".tropo-studio" / "tool-log"
        commit = B / "vault" / "tools" / "tropo-commit.py"

        (B / "work.txt").write_text("one\n")
        done = run(commit, envB, "-m", "b work", "--push", "--", "work.txt", cwd=B)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("CARRIED tool-call log", done.stdout)
        self._git(A, "pull", "-q", "--ff-only")
        rep = report_of(A)
        label = f"talos {gen}"
        self.assertIn(b_machine, rep["machines"], "B's machine never reached A")
        # B's first wrapped call (the SessionStart observer, unbound) created its clone id
        # and log; then the bind, the trigger and the commit ran in the bound session.
        bound = [r for r in log_lines(a_log) if r["k"] == "begin" and r["sess"] == "t12-session"]
        self.assertEqual(sorted(r["tool"] for r in bound),
                         ["tropo-commit.py", "tropo-compact-continue.py", "tropo-compact-continue.py"])
        self.assertEqual(rep["machines"][b_machine]["agents"], {label: 3, "unknown": 1},
                         rep["machines"][b_machine])
        self.assertEqual([c["tool"] for c in rep["open_at_last_sync"]], ["tropo-commit.py"])
        self.assertEqual(rep["no_end_observed"], [])

        # A second bound call, an unbound call, a planted previous-month unbound shard,
        # then the retirement close's commit_and_push.
        self.assertEqual(_cc(B, envB, "--print-trigger").returncode, 0)
        self.assertEqual(_cc(B, env0, "--print-trigger").returncode, 0)
        prev = time.strftime("%Y-%m", time.gmtime(time.time() - 40 * 86400))
        plant(b_log / b_machine / f"unbound-{prev}.jsonl",
              begin_row("e" * 32, tool="tropo-compact-continue.py", at=f"{prev}-15T00:00:00Z"),
              end_row("e" * 32, at=f"{prev}-15T00:00:01Z"))
        (B / "work2.txt").write_text("two\n")
        close = subprocess.run([sys.executable, "-B", "-c", textwrap.dedent('''\
            import importlib.util, json, sys
            from pathlib import Path
            root = Path(sys.argv[1])
            spec = importlib.util.spec_from_file_location("lineage_under_test",
                                                          root / "vault/tools/tropo-lineage.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            print(json.dumps(module.commit_and_push(root, ["work2.txt"], "retirement close (fixture)")))
            '''), str(B)], cwd=B, env=env0, capture_output=True, text=True, timeout=120)
        self.assertEqual(close.returncode, 0, close.stderr)
        self.assertEqual(json.loads(close.stdout.splitlines()[-1])["status"], "pushed", close.stdout)
        self._git(A, "pull", "-q", "--ff-only")
        in_b = self._begin_ids(b_log)
        in_a = self._begin_ids(a_log)
        self.assertLessEqual(set(in_b), set(in_a), "a B call is missing from A after the close")
        self.assertIn("e" * 32, in_a, "the previous-month shard did not travel")
        rep = report_of(A)
        mine = rep["machines"][b_machine]
        bound_calls = sum(1 for r in in_b.values() if r["sess"] == "t12-session")
        self.assertEqual(mine["agents"].get(label), bound_calls)
        self.assertEqual(rep["open_at_last_sync"], [])

    def test_a_carried_path_outside_the_repository_is_skipped_and_named(self):
        fx = _continue_fixture(self)
        B = fx.root
        (B / ".gitignore").write_text(".tropo-studio/event-writer-instance.json\n")
        self._git(B, "add", "-A")
        self._git(B, "commit", "-q", "-m", "fixture: tools for the tool-call log")
        outside = fx.tmp / "outside-root"
        b_machine = clone_instance.load_or_create_clone_instance_uid(B)
        stray = outside / "tool-log" / b_machine / "unbound-2026-01.jsonl"
        plant(stray, begin_row("f" * 32), end_row("f" * 32))
        env = dict(_fixture_env(), TROPO_TELEMETRY_ROOT=str(outside))
        self.assertEqual(tool_log.carry_paths(B, B, env), ([], [f"outside this repository: {stray}"]))
        (B / "work3.txt").write_text("three\n")
        done = run(B / "vault" / "tools" / "tropo-commit.py", env, "-m", "outside", "--", "work3.txt", cwd=B)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(done.stdout.startswith("COMMITTED"), done.stdout)
        self.assertIn(f"tool-log: skipped (outside this repository: {stray})", done.stdout)

    def _committed_fixture(self, *, without_tool_log=False):
        fx = _continue_fixture(self)
        B = fx.root
        if without_tool_log:            # a partial checkout: the module never reached this tree
            (B / "vault" / "tools" / "lib" / "tool_log.py").unlink()
        (B / ".gitignore").write_text(".tropo-studio/event-writer-instance.json\n")
        self._git(B, "add", "-A")
        self._git(B, "commit", "-q", "-m", "fixture: tools for the tool-call log")
        self._git(B, "push", "-q", "origin", "main")
        return B

    def _git_shim(self) -> dict:
        """PATH and settings for a git that fails ONE carry step with exit 128 when
        T12_FAIL names it ('status' or 'rev-parse') and is the real git otherwise. The
        carry's status is the one naming the log's own pathspec, so the commit's own
        status calls still reach the real git."""
        real = shutil.which("git")
        self.assertTrue(real, "git is required")
        shim = self.tmp / "git-shim"
        shim.mkdir(exist_ok=True)
        (shim / "git").write_text(textwrap.dedent('''\
            #!/bin/sh
            case "$T12_FAIL:$*" in
              "status:"*" status "*"-- .tropo-studio/tool-log/"*|"rev-parse:"*" rev-parse --show-toplevel"*)
                echo "fatal: test shim failed git $T12_FAIL" >&2; exit 128;;
            esac
            exec "$T12_REAL_GIT" "$@"
            '''), encoding="utf-8")
        (shim / "git").chmod(0o755)
        return {"PATH": f"{shim}{os.pathsep}{os.environ.get('PATH', '')}", "T12_REAL_GIT": real}

    def test_a_carry_whose_git_fails_is_a_named_skip_and_the_commit_proceeds(self):
        """Argus A195's ruling on T91's review finding 2 (evt 1413): when the carry's git
        status (or its rev-parse, the same blind spot two lines up) fails, nothing is
        carried, the reason is named, and the commit proceeds. Red before the ruling: a
        failed status read as 'nothing changed' and named nothing; a failed rev-parse
        named every file 'outside this repository'."""
        B = self._committed_fixture()
        b_machine = clone_instance.load_or_create_clone_instance_uid(B)
        shard = B / ".tropo-studio" / "tool-log" / b_machine / "unbound-2026-01.jsonl"
        plant(shard, begin_row("a" * 32), end_row("a" * 32))
        env, shim = _fixture_env(), self._git_shim()
        # The fixture can say yes: through the shim, unfailed, the changed shard is carried.
        with mock.patch.dict(os.environ, shim):
            self.assertEqual(tool_log.carry_paths(B, B, env), ([str(shard.resolve())], []))
        for fail in ("status", "rev-parse"):
            with self.subTest(fail=fail), mock.patch.dict(os.environ, dict(shim, T12_FAIL=fail)):
                self.assertEqual(tool_log.carry_paths(B, B, env), ([], [f"git {fail} failed: 128"]))
        (B / "work4.txt").write_text("four\n")
        done = run(B / "vault" / "tools" / "tropo-commit.py", dict(env, **shim, T12_FAIL="status"),
                   "-m", "the carry's status fails", "--", "work4.txt", cwd=B)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(done.stdout.startswith("COMMITTED"), done.stdout)
        self.assertIn("tool-log: skipped (git status failed: 128)", done.stdout)
        self.assertNotIn("CARRIED", done.stdout)
        self.assertEqual(self._git(B, "show", "--name-only", "--format=", "HEAD").split(), ["work4.txt"])

    def test_an_unimportable_tool_log_is_a_named_skip_and_both_callers_still_commit(self):
        """Argus A195's ruling on T91's review finding 3 (evt 1413) for the retirement
        close, plus tropo-commit.py's carry: the same unguarded import at a third site,
        found by listing every import of the module (T92). With lib/tool_log.py missing,
        each caller commits, pushes where it pushes, and names the skipped carry. Red
        before the ruling: tropo-commit exited 1 without committing, and the close
        reported its commit failed."""
        B = self._committed_fixture(without_tool_log=True)
        env = _without_log_module(_fixture_env())
        _assert_log_module_absent(self, B, env)
        (B / "work5.txt").write_text("five\n")
        # --push: B publishes its own earlier commit before the close (argus-a208's ruling on
        # f01562c7263e, evt 2052 part 4). This test's subject is the named tool-log skip, not
        # publication; a close that meets an unpushed commit it did not make now commits, does not
        # push, and WARNs (test_birth_pushes_f01562c7263e covers that case).
        done = run(B / "vault" / "tools" / "tropo-commit.py", env, "-m", "no log module", "--push", "--",
                   "work5.txt", cwd=B)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(done.stdout.startswith("COMMITTED"), done.stdout)
        self.assertIn("tool-log: skipped (tool_log unavailable: ", done.stdout)
        self.assertEqual(self._git(B, "show", "--name-only", "--format=", "HEAD").split(), ["work5.txt"])
        (B / "work6.txt").write_text("six\n")
        close = subprocess.run([sys.executable, "-B", "-c", textwrap.dedent('''\
            import importlib.util, json, sys
            from pathlib import Path
            root = Path(sys.argv[1])
            spec = importlib.util.spec_from_file_location("lineage_under_test",
                                                          root / "vault/tools/tropo-lineage.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            print(json.dumps(module.commit_and_push(root, ["work6.txt"], "retirement close (fixture)")))
            '''), str(B)], cwd=B, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(close.returncode, 0, close.stderr)
        report = json.loads(close.stdout.splitlines()[-1])
        self.assertEqual(report["status"], "pushed", report)
        self.assertIn("tool-log: skipped (tool_log unavailable: ", report["detail"])
        self.assertEqual(self._git(B, "show", "--name-only", "--format=", "HEAD").split(), ["work6.txt"])


# ---------------------------------------------------------------------------------
class T13NeverShips(_Tmp):
    """AC13: the tool-log folder is per-studio state that no box or package carries."""

    REL = ".tropo-studio/tool-log/0123456789abcdef/claude-s-1.jsonl"

    def test_why_excluded_names_the_tool_log_rule(self):
        from lib import package_state_exclusions as pse
        self.assertTrue(pse.is_studio_state(self.REL))
        reason = pse.why_excluded(self.REL)
        self.assertNotEqual(reason, pse.why_excluded("somewhere/not-a-rule.md"))
        self.assertIn("tool-call log", reason)
        self.assertIn("f0159d2e3913", reason)

    def test_the_apply_image_state_filter_drops_a_tool_log_file(self):
        image, target = self.tmp / "image", self.tmp / "target"
        for rel in ("vault/os-file.md", self.REL):
            (image / rel).parent.mkdir(parents=True, exist_ok=True)
            (image / rel).write_text("x\n")
        target.mkdir()
        spec = importlib.util.spec_from_file_location("apply_image_under_test", TOOLS / "tropo-apply-image.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        plan = module.plan(image, target, None)
        self.assertIn("vault/os-file.md", plan["replace"])
        self.assertNotIn(self.REL, plan["replace"])
        self.assertIn(self.REL, plan["skip"])

    def test_the_skeleton_the_box_is_built_from_holds_no_tool_log_path(self):
        skeleton = STUDIO / "vault" / "templates" / ".tropo-studio-skeleton"
        self.assertTrue(skeleton.is_dir())
        self.assertEqual([p for p in skeleton.rglob("*") if "tool-log" in p.as_posix()], [])


# ---------------------------------------------------------------------------------
class T14ExpectedSources(_Tmp):
    """AC14: the window and the existing --expect-host population."""

    DRAIN = TOOLS / "tropo-drain-tool-telemetry.py"
    M1, M2, M3 = "1111111111111111", "2222222222222222", "3333333333333333"

    def _plant(self):
        plant(self.log / self.M1 / "unbound-2026-01.jsonl",
              begin_row("1" * 32, at="2026-01-05T00:00:00Z"), end_row("1" * 32, at="2026-01-05T00:00:01Z"),
              begin_row("2" * 32, at="2026-01-11T08:00:00Z"), end_row("2" * 32, at="2026-01-11T08:00:02Z"),
              begin_row("3" * 32, at="2026-01-19T09:00:00Z"), end_row("3" * 32, at="2026-01-19T09:00:05Z"),
              begin_row("4" * 32, at="2026-02-01T00:00:00Z"))
        plant(self.log / self.M3 / "unbound-2026-01.jsonl",
              begin_row("5" * 32, at="2026-01-12T00:00:00Z"), end_row("5" * 32, at="2026-01-12T00:00:01Z"))

    def _report(self, *extra):
        proc = run(self.DRAIN, child_env(self.root), "report", "--json",
                   "--since", "2026-01-10", "--until", "2026-01-20", *extra)
        self.assertEqual(proc.returncode, 0, proc.stderr[-600:])
        return json.loads(proc.stdout)

    def test_expected_machines_are_observed_or_named_unobserved(self):
        self._plant()
        rep = self._report("--expect-host", self.M1, "--expect-host", self.M2)
        src = rep["sources"]
        self.assertTrue(src["population_given"])
        self.assertEqual(src["expected"][self.M1],
                         {"first": "2026-01-11T08:00:00Z", "last": "2026-01-19T09:00:05Z"})
        self.assertIsNone(src["expected"][self.M2])
        self.assertEqual(src["expected_but_unobserved"], [self.M2])
        self.assertIn(self.M3, src["observed_not_expected"])
        self.assertNotIn(self.M1, src["observed_not_expected"])
        self.assertEqual(rep["calls"], 3, "the window must bound what is counted")

    def test_without_a_population_no_coverage_is_claimed(self):
        self._plant()
        src = self._report()["sources"]
        self.assertFalse(src["population_given"])
        self.assertIsNone(src["expected_but_unobserved"])
        self.assertIsNone(src["observed_not_expected"])
        self.assertIn("no source population was given", src["note"])
        self.assertEqual(set(src["observed"]), {self.M1, self.M3})


if __name__ == "__main__":
    unittest.main()
