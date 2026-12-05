#!/usr/bin/env python3
"""f0158d7f062c — the publisher's one public question cannot be answered by input the person never meant as an answer, and a long
silent check never looks like a hang.

THE DEFECT. On 15 October Mike ran `tropo-publish-release.py promote --version 1.103.0`. The preflight re-ran `tropo-release-folder.py
--verify`, which printed nothing for about 35 minutes because `promote` captures its output; he took the silence for a hang. When the
question `Fire v1.103.0 to GitHub + Supabase? ... [y/N]:` came, `promote` exited without publishing: input typed ahead of the question (a
trailing newline from a paste, or an Enter pressed to see whether the tool was alive) was read by `input()` as an empty answer, and an
empty answer is No. The guard worked, so nothing was published by mistake, but the founder's one public act was refused by a keystroke
he never meant as an answer, and he waited through the same 35 minutes again.

WHAT IS PROVED, AND HOW.
  - The prompts run for real under a PSEUDO-TERMINAL, in a child process, with bytes written to the master before the question exists and
    after it appears: a newline typed ahead is discarded and the later `y` is the answer; with only the early newline the question keeps
    waiting; with nothing typed ahead there is no notice; an Enter AFTER the question is still No; the suite-reason question does the same;
    one blank line stands before the question; and a piped (non-TTY) stdin is refused exactly as before.
  - The heartbeat runs through the REAL `fire-proof` gate with a fake slow `--verify` tool: a line appears every interval while it runs,
    the gate still passes with the tool's own `verified:` line, a timeout kills the child and raises, and a closed stdout cannot kill the check.

NOT COVERED, and said so: a person's real terminal emulator and a real 35-minute verify (the interval is patched to one second), and
Windows, which has no termios (the flush is skipped there by design, and the default-No rule is unchanged).

Controls: mutate_publish_prompt_f0158d7f062c.py.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
SCRIPT = TOOLS / "tropo-publish-release.py"
NOTICE = "(earlier keystrokes discarded)"
STANDING = "(anything typed before this question is ignored)"

#: Runs in a child process whose stdin, stdout and stderr are the slave side of a pseudo-terminal.
CHILD = r'''
import importlib.util, sys
spec = importlib.util.spec_from_file_location("publish_under_test", sys.argv[1])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
print("  · suites: " + "x" * 200, flush=True)          # the long line the fire prints just before it asks
if sys.argv[2] == "confirm":
    answer = module._confirm_tty("Fire v9.9.9 to GitHub + Supabase? This is the one public act.")
    print("RESULT confirm=%s" % answer, flush=True)
else:
    answer = module._ask_suite_reason()
    print("RESULT reason=%r" % (answer,), flush=True)
'''


def load_publisher():
    spec = importlib.util.spec_from_file_location("publish_in_process", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Terminal:
    """A child on a pseudo-terminal. `typed_ahead` is written before the question exists; `type()` after it appears."""

    def __init__(self, which: str, typed_ahead: bytes = b""):
        self.master, slave = pty.openpty()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.proc = subprocess.Popen([sys.executable, "-B", "-c", CHILD, str(SCRIPT), which], stdin=slave, stdout=slave,
                                     stderr=slave, close_fds=True, env=env)
        os.close(slave)
        self.seen = b""
        if typed_ahead:
            os.write(self.master, typed_ahead)

    def read_until(self, marker: bytes, timeout: float = 90.0) -> bool:
        deadline = time.monotonic() + timeout
        while marker not in self.seen and time.monotonic() < deadline:
            self.pump(0.2)
        return marker in self.seen

    def pump(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            ready, _, _ = select.select([self.master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(self.master, 4096)
                except OSError:
                    return
                if not chunk:
                    return
                self.seen += chunk

    def type(self, data: bytes) -> None:
        try:
            os.write(self.master, data)
        except OSError:
            pass        # the child already exited (the old code answered the question from the early newline): the RESULT line decides

    def finish(self, timeout: float = 30.0) -> str:
        end = time.monotonic() + timeout
        while self.proc.poll() is None and time.monotonic() < end:
            self.pump(0.2)
        self.pump(0.3)
        if self.proc.poll() is None:
            self.proc.kill()
        os.close(self.master)
        return self.seen.decode("utf-8", "replace")


class TypedAheadInput(unittest.TestCase):
    def terminal(self, which, typed_ahead=b""):
        term = Terminal(which, typed_ahead)
        self.addCleanup(lambda: term.proc.poll() is None and term.proc.kill())
        return term

    def test_a_newline_typed_before_the_question_is_not_the_answer(self):
        term = self.terminal("confirm", typed_ahead=b"\n")
        self.assertTrue(term.read_until(b"[y/N]:"), term.seen.decode("utf-8", "replace"))
        term.type(b"y\n")
        out = term.finish()
        self.assertIn("RESULT confirm=True", out, "the typed-ahead newline answered the question")
        self.assertIn(NOTICE, out, "the person is told their earlier keystrokes were discarded")

    def test_with_only_an_early_newline_the_question_keeps_waiting(self):
        term = self.terminal("confirm", typed_ahead=b"\n")
        self.assertTrue(term.read_until(b"[y/N]:"))
        term.pump(1.5)
        self.assertIsNone(term.proc.poll(), "the question was answered by input that was discarded")
        self.assertNotIn("RESULT", term.seen.decode("utf-8", "replace"))
        term.type(b"n\n")
        self.assertIn("RESULT confirm=False", term.finish())

    def test_nothing_typed_early_still_says_typing_ahead_is_ignored_and_a_plain_y_answers(self):
        term = self.terminal("confirm")
        self.assertTrue(term.read_until(b"[y/N]:"))
        term.type(b"y\n")
        out = term.finish()
        self.assertIn("RESULT confirm=True", out)
        self.assertNotIn(NOTICE, out, "nothing was discarded that could be detected")
        self.assertIn(STANDING, out, "the standing line is printed every time (a half-typed line cannot be detected)")

    def test_a_half_typed_y_is_discarded_and_the_notice_says_it_does_not_count(self):
        """The reviewer's scenario: `y` typed during the wait with no Enter. A terminal in line mode shows select nothing until Enter,
        yet the flush drops it, so the person sees a `y` on screen that the tool will not use. The Enter after the question is then an
        empty answer, which is No. What must hold: the loss is not silent."""
        term = self.terminal("confirm", typed_ahead=b"y")
        self.assertTrue(term.read_until(b"[y/N]:"))
        term.type(b"\n")
        out = term.finish()
        self.assertIn("RESULT confirm=False", out)
        self.assertIn(STANDING, out, "a discarded half-typed line must not be silent")

    def test_half_typed_junk_does_not_poison_a_later_answer(self):
        term = self.terminal("confirm", typed_ahead=b"abc")
        self.assertTrue(term.read_until(b"[y/N]:"))
        term.type(b"y\n")
        out = term.finish()
        self.assertIn("RESULT confirm=True", out, "the half-typed junk was glued onto the answer")
        self.assertIn(STANDING, out)

    def test_an_enter_after_the_question_is_still_no(self):
        term = self.terminal("confirm")
        self.assertTrue(term.read_until(b"[y/N]:"))
        term.type(b"\n")
        self.assertIn("RESULT confirm=False", term.finish())

    def test_anything_but_y_is_still_no(self):
        for reply in (b"n\n", b"yes\n", b"x\n"):
            with self.subTest(reply=reply):
                term = self.terminal("confirm")
                self.assertTrue(term.read_until(b"[y/N]:"))
                term.type(reply)
                self.assertIn("RESULT confirm=False", term.finish())

    def test_the_suite_reason_question_discards_typed_ahead_input_too(self):
        term = self.terminal("reason", typed_ahead=b"\n")
        self.assertTrue(term.read_until(b"Reason to publish with this suite state:"))
        term.type(b"a known cause, filed\n")
        out = term.finish()
        self.assertIn("RESULT reason='a known cause, filed'", out, "the early newline became the reason")
        self.assertIn(NOTICE, out)

    def test_one_blank_line_stands_directly_before_the_question_with_or_without_a_discard(self):
        for typed_ahead, line in ((b"", STANDING), (b"\n", NOTICE)):
            with self.subTest(typed_ahead=typed_ahead):
                term = self.terminal("confirm", typed_ahead=typed_ahead)
                self.assertTrue(term.read_until(b"[y/N]:"))
                term.type(b"n\n")
                out = term.finish().replace("\r\n", "\n")
                self.assertIn("x" * 200 + f"\n  {line}\n\nFire v9.9.9", out,
                              f"the layout is the suites line, one line saying what happened to typing ahead, one blank line, "
                              f"then the question: {out[-330:]!r}")
                self.assertNotIn("\n\n\nFire", out, "more than one blank line")

    def test_a_stdin_with_no_usable_file_descriptor_still_gets_the_question(self):
        """The reviewer's finding 1: the existing suite_evidence_folder tests replace stdin with a bare namespace that has isatty and no
        fileno. The flush is best effort and must never stop the question from being asked."""
        import types
        module = load_publisher()

        def broken(error):
            def fileno():
                raise error
            return fileno

        shapes = {
            "no fileno at all": types.SimpleNamespace(isatty=lambda: True),
            "fileno raises AttributeError": types.SimpleNamespace(isatty=lambda: True, fileno=broken(AttributeError("nope"))),
            "fileno raises TypeError": types.SimpleNamespace(isatty=lambda: True, fileno=broken(TypeError("nope"))),
            "fileno raises ValueError": types.SimpleNamespace(isatty=lambda: True, fileno=broken(ValueError("closed"))),
            "fileno raises io.UnsupportedOperation": types.SimpleNamespace(isatty=lambda: True,
                                                                           fileno=broken(io.UnsupportedOperation("fileno"))),
        }
        for name, stdin in shapes.items():
            shown = io.StringIO()
            with self.subTest(name), mock.patch.object(sys, "stdin", stdin), contextlib.redirect_stdout(shown):
                try:
                    with mock.patch("builtins.input", return_value="y"):
                        answered = module._confirm_tty("Fire?")
                    with mock.patch("builtins.input", return_value="a reason"):
                        reason = module._ask_suite_reason()
                    with mock.patch("builtins.input", return_value=""):
                        empty = module._confirm_tty("Fire?")
                except Exception as exc:  # noqa: BLE001 — a crash is the failure being tested for, reported as one
                    self.fail(f"the question was never asked: it crashed with {exc!r}")
                self.assertIs(True, answered)
                self.assertEqual("a reason", reason)
                self.assertIs(False, empty, "the default is still No")
                self.assertIn("could not clear earlier keystrokes", shown.getvalue(), "the person is told the flush did not happen")
                self.assertNotIn(STANDING, shown.getvalue(), "the line must not claim typing ahead is ignored when it was not flushed")

    def test_a_flush_the_terminal_refuses_is_reported_not_claimed(self):
        """The second review's finding: when tcflush itself fails on a real terminal the line used to say typing ahead is ignored, which
        is false exactly then. The answer is still asked, and still No by default."""
        import termios
        module = load_publisher()
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        stdin = os.fdopen(slave, "r")
        self.addCleanup(stdin.close)
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", stdin), contextlib.redirect_stdout(out), \
                mock.patch.object(termios, "tcflush", side_effect=termios.error(5, "Input/output error")):
            with mock.patch("builtins.input", return_value="y"):
                self.assertIs(True, module._confirm_tty("Fire?"))
            with mock.patch("builtins.input", return_value=""):
                self.assertIs(False, module._confirm_tty("Fire?"), "the default is still No")
        shown = out.getvalue()
        self.assertEqual(2, shown.count("could not clear earlier keystrokes"))
        self.assertNotIn(STANDING, shown)
        self.assertNotIn(NOTICE, shown)

    def test_a_piped_stdin_is_refused_as_before(self):
        module = load_publisher()
        err = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("y\n")), contextlib.redirect_stderr(err):
            self.assertFalse(module._confirm_tty("Fire?"))
            self.assertIsNone(module._ask_suite_reason())
        self.assertEqual(2, err.getvalue().count("not a TTY"))


class Heartbeat(unittest.TestCase):
    def setUp(self):
        self.module = load_publisher()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def fake_verify(self, seconds: float, exit_code: int = 0) -> Path:
        script = self.tmp / "fake_release_folder.py"
        script.write_text(f"import sys, time\ntime.sleep({seconds})\nprint('verified: fake folder ok')\nsys.exit({exit_code})\n")
        return script

    def test_the_proof_gate_prints_a_line_every_interval_while_the_verify_runs(self):
        gates = self.module._load_release_preflight()
        verify = self.module._pre_outward_fire_verifiers(gates)["fire-proof"]
        out = io.StringIO()
        with mock.patch.object(self.module, "RELEASE_FOLDER_TOOL", self.fake_verify(3.4)), \
                mock.patch.object(self.module, "HEARTBEAT_SECONDS", 1, create=True), contextlib.redirect_stdout(out):
            outcome = verify({"frozen_package": str(self.tmp / "folder" / "release.zip")})
        beats = [line for line in out.getvalue().splitlines() if "elapsed" in line]
        self.assertGreaterEqual(len(beats), 2, f"a 3.4 s silent verify printed {len(beats)} heartbeat line(s): {out.getvalue()!r}")
        self.assertEqual(gates.VERDICT_PASS, outcome.verdict, outcome.detail)
        self.assertIn("verified: fake folder ok", outcome.detail)
        first = out.getvalue().splitlines()[0]
        self.assertIn("tropo-release-folder.py --verify", first, "the first line says what is running")
        self.assertIn("started", first, "the first line comes at the start, not after the first interval")
        self.assertNotIn("elapsed", first)

    def test_the_proof_gate_still_runs_the_verify_through_subprocess_run(self):
        """The seam the existing preflight tests patch (test_publish_reads_folder's `preflight(verify_rc=...)` fakes subprocess.run for
        this gate). A first version of the heartbeat called Popen directly, went round that seam, ran the real `--verify`, and turned
        `test_the_roster_is_the_eight_world_gates_plus_fire_proof` red."""
        gates = self.module._load_release_preflight()
        verify = self.module._pre_outward_fire_verifiers(gates)["fire-proof"]
        fake = subprocess.CompletedProcess(["x"], 0, stdout="verified: via the seam\n", stderr="")
        with mock.patch.object(self.module.subprocess, "run", return_value=fake) as run, \
                mock.patch.object(self.module, "HEARTBEAT_SECONDS", 1, create=True), contextlib.redirect_stdout(io.StringIO()):
            outcome = verify({"frozen_package": str(self.tmp / "folder" / "release.zip")})
        self.assertEqual(1, run.call_count)
        self.assertIn("--verify", run.call_args[0][0])
        # The options matter as much as the command: a 30-minute child must not read the founder's terminal (stdin=DEVNULL), must
        # still be bounded (1800 s), and must still be captured as text.
        kwargs = run.call_args.kwargs
        self.assertIs(subprocess.DEVNULL, kwargs.get("stdin"))
        self.assertEqual(1800, kwargs.get("timeout"))
        self.assertIs(True, kwargs.get("capture_output"))
        self.assertIs(True, kwargs.get("text"))
        self.assertEqual(gates.VERDICT_PASS, outcome.verdict, outcome.detail)
        self.assertIn("verified: via the seam", outcome.detail)

    def test_the_heartbeat_stops_when_the_check_ends(self):
        script = self.tmp / "short.py"
        script.write_text("import time\ntime.sleep(1.5)\nprint('done')\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.module._run_with_heartbeat([sys.executable, str(script)], label="short", timeout=30, interval=1,
                                            stdin=subprocess.DEVNULL)
            lines_at_return = len(out.getvalue().splitlines())
            time.sleep(2.6)
            lines_later = len(out.getvalue().splitlines())
        self.assertEqual(lines_at_return, lines_later, "the heartbeat kept printing after the check had ended")

    def test_a_failing_verify_still_refuses_with_its_own_words(self):
        gates = self.module._load_release_preflight()
        verify = self.module._pre_outward_fire_verifiers(gates)["fire-proof"]
        with mock.patch.object(self.module, "RELEASE_FOLDER_TOOL", self.fake_verify(0.2, exit_code=1)), \
                mock.patch.object(self.module, "HEARTBEAT_SECONDS", 1, create=True), contextlib.redirect_stdout(io.StringIO()):
            outcome = verify({"frozen_package": str(self.tmp / "folder" / "release.zip")})
        self.assertEqual(gates.VERDICT_REFUSED, outcome.verdict)
        self.assertIn("verified: fake folder ok", outcome.detail)

    def test_the_helper_returns_what_subprocess_run_returns(self):
        script = self.tmp / "talk.py"
        script.write_text("import sys\nprint('to out')\nprint('to err', file=sys.stderr)\nsys.exit(3)\n")
        with contextlib.redirect_stdout(io.StringIO()):
            done = self.module._run_with_heartbeat([sys.executable, str(script)], label="talk", timeout=30, interval=1,
                                                   stdin=subprocess.DEVNULL)
        self.assertEqual((3, "to out\n", "to err\n"), (done.returncode, done.stdout, done.stderr))

    def test_a_timeout_kills_the_child_and_raises(self):
        pidfile = self.tmp / "pid"
        script = self.tmp / "sleeper.py"
        script.write_text(f"import os, time\nopen({str(pidfile)!r}, 'w').write(str(os.getpid()))\ntime.sleep(20)\n")
        with contextlib.redirect_stdout(io.StringIO()):
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                self.module._run_with_heartbeat([sys.executable, str(script)], label="sleeper", timeout=2, interval=1,
                                                stdin=subprocess.DEVNULL)
            took = time.monotonic() - started
        self.assertLess(took, 15, "the timeout did not stop the wait")
        pid = int(pidfile.read_text())
        time.sleep(0.3)
        with self.assertRaises(ProcessLookupError, msg="the timed-out child is still running"):
            os.kill(pid, 0)

    def test_a_closed_stdout_cannot_kill_the_check(self):
        class Closed:
            def write(self, _text):
                raise BrokenPipeError("stdout went away")

            def flush(self):
                raise BrokenPipeError("stdout went away")

        script = self.tmp / "quiet.py"
        script.write_text("import time\ntime.sleep(2.5)\nprint('done')\n")
        try:
            with contextlib.redirect_stdout(Closed()):
                done = self.module._run_with_heartbeat([sys.executable, str(script)], label="quiet", timeout=30, interval=1,
                                                       stdin=subprocess.DEVNULL)
        except OSError as exc:
            self.fail(f"a stdout that had gone away killed the check it was reporting on: {exc!r}")
        self.assertEqual((0, "done\n"), (done.returncode, done.stdout))


if __name__ == "__main__":
    unittest.main()
