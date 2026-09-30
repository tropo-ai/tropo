"""f015a160fab5 — tropo-capture: run a command, keep all its output, report its real exit code.

Task f01565d79769. Every test runs the production entry point (`python3 tropo-capture.py`)
in a subprocess and reads back the world it leaves: its exit code, its report and the
output file. No test calls a helper in place of the command line.

WHAT TURNS EACH TEST RED (a negative test must change verdict when its mechanism goes;
mutate_tropo_capture_f015a160fab5.py makes each of these edits and requires the red):

  test_the_commands_own_code_passes_through -> make exit_code_for() return 0.
  test_a_killed_command_reports_its_signal -> return the raw negative returncode instead of
        128+N (the process then exits 256-N, which is not the shell's convention).
  test_a_timeout_stops_the_group_and_exits_124 -> call proc.wait() without the timeout.
  test_left_out_lines_are_announced_and_kept_in_the_file -> delete the OMITTED_MARKER line
        in render_lines(): the output is then cut silently, the defect this tool exists for.
  test_grep_finds_a_line_the_summary_did_not_show -> grep the rendered lines, not the file.
  test_grep_announces_matches_beyond_its_limit -> delete the "more match(es)" line.
  test_sh_splits_words_like_bash -> run --sh under $SHELL instead of bash (needs zsh on the
        machine to show it; the test says so when zsh is absent).
  test_the_command_gets_no_stdin -> drop stdin=subprocess.DEVNULL (the child then waits on
        the caller's stdin and the test fails on its own deadline).
  test_a_stopped_python_child_loses_nothing_buffered -> drop PYTHONUNBUFFERED from the
        child's environment (the scrubbed test env makes the default buffering visible).
  test_sigterm_to_tropo_capture_stops_the_command_it_started -> install no signal handler
        (Argus A196's gate K1: the child runs in its own session, so a stopped wrapper
        orphaned it and left it running unseen).
  test_a_capture_under_nohup_survives_a_hangup -> install the handler over an inherited
        SIG_IGN (Argus A198's gate N1: a hangup then killed a suite started under nohup).
        Its pair, test_a_hangup_to_tropo_capture_stops_the_command_it_started, must stay
        green under that mutation and go red under "no signal handler".
  test_a_usage_error_exits_64_not_2 -> put USAGE_EXIT back to 2.
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / 'tropo-capture.py'
PY = sys.executable


class _Capture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='tropo-capture-test-'))
        self.out = self.tmp / 'out.log'

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cap(self, *args, env_extra=None, stdin=subprocess.DEVNULL, timeout=60, out=True):
        env = {k: v for k, v in os.environ.items() if k not in ('PYTHONUNBUFFERED', 'TROPO_TOOL_PARENT')}
        env.update(TROPO_ORIGIN='test', TROPO_TELEMETRY_ROOT=str(self.tmp / 'telemetry'))
        env.update(env_extra or {})
        argv = [PY, str(TOOL)] + (['--out', str(self.out)] if out else []) + list(args)
        return subprocess.run(argv, capture_output=True, text=True, env=env, stdin=stdin, timeout=timeout)


class ExitCodes(_Capture):
    def test_the_commands_own_code_passes_through(self):
        for code in (0, 1, 3):
            cp = self.cap('--', PY, '-c', f'import sys; print("x"); sys.exit({code})')
            self.assertEqual(cp.returncode, code, cp.stdout + cp.stderr)
            self.assertIn(f"exit:     {code} (the command's own exit code)", cp.stdout)

    def test_a_killed_command_reports_its_signal(self):
        cp = self.cap('--sh', 'echo before; kill -9 $$')
        self.assertEqual(cp.returncode, 137, cp.stdout + cp.stderr)
        self.assertIn('killed by signal 9', cp.stdout)
        self.assertIn('before', self.out.read_text())

    def test_a_timeout_stops_the_group_and_exits_124(self):
        cp = self.cap('--timeout', '1', '--', PY, '-c', 'import time; time.sleep(8)', timeout=30)
        self.assertEqual(cp.returncode, 124, cp.stdout + cp.stderr)
        self.assertIn('timed out after 1 s', cp.stdout)

    def test_a_missing_command_exits_127(self):
        cp = self.cap('--', 'no-such-command-f015a160fab5')
        self.assertEqual(cp.returncode, 127, cp.stdout + cp.stderr)
        self.assertIn('could not start', cp.stdout)


class NothingIsCutSilently(_Capture):
    def test_left_out_lines_are_announced_and_kept_in_the_file(self):
        cp = self.cap('--head', '5', '--tail', '5', '--', PY, '-c',
                      'print("\\n".join("line %d" % i for i in range(1, 1001)))')
        self.assertEqual(cp.returncode, 0, cp.stderr)
        shown = [l for l in cp.stdout.splitlines() if l.startswith('line ')]
        self.assertEqual(shown, ['line %d' % i for i in (1, 2, 3, 4, 5, 996, 997, 998, 999, 1000)])
        self.assertIn('--- 990 line(s) not shown; the full output is in the file above ---', cp.stdout)
        self.assertEqual(len(self.out.read_text().splitlines()), 1000)

    def test_short_output_says_all_lines_shown(self):
        cp = self.cap('--', PY, '-c', 'print("one"); print("two")')
        self.assertIn('--- all 2 line(s) shown ---', cp.stdout)


class FilterAfterCapture(_Capture):
    def test_grep_finds_a_line_the_summary_did_not_show(self):
        cp = self.cap('--head', '2', '--tail', '2', '--grep', '^line 500$', '--', PY, '-c',
                      'print("\\n".join("line %d" % i for i in range(1, 1001)))')
        self.assertIn('500: line 500', cp.stdout)
        self.assertIn('1 matching line(s) in the saved file', cp.stdout)

    def test_grep_announces_matches_beyond_its_limit(self):
        cp = self.cap('--grep', 'line', '--grep-max', '3', '--', PY, '-c',
                      'print("\\n".join("line %d" % i for i in range(1, 11)))')
        self.assertIn('--- 7 more match(es) not shown; grep the file above ---', cp.stdout)


class BashSemantics(_Capture):
    def test_sh_splits_words_like_bash(self):
        zsh = shutil.which('zsh')
        extra = {'SHELL': zsh} if zsh else {}
        cp = self.cap('--sh', 'X="a b"; for w in $X; do echo "$w"; done', env_extra=extra)
        self.assertEqual(self.out.read_text().splitlines(), ['a', 'b'],
                         'the string did not run with bash word splitting'
                         + ('' if zsh else ' (zsh is absent here, so a $SHELL regression cannot show)'))
        self.assertIn("command:  bash -c 'X=", cp.stdout)


class Hygiene(_Capture):
    def test_the_command_gets_no_stdin(self):
        with subprocess.Popen(['sleep', '60'], stdout=subprocess.PIPE) as holder:
            try:
                cp = self.cap('--', PY, '-c', 'import sys; print(repr(sys.stdin.read()))',
                              stdin=holder.stdout, timeout=20)
            except subprocess.TimeoutExpired:
                self.fail('the command waited on the caller\'s stdin instead of getting none')
            finally:
                holder.kill()
        self.assertEqual(self.out.read_text().strip(), "''")

    def test_a_stopped_python_child_loses_nothing_buffered(self):
        cp = self.cap('--timeout', '1', '--', PY, '-c',
                      'import time; print("written before the stop"); time.sleep(8)', timeout=30)
        self.assertEqual(cp.returncode, 124, cp.stdout + cp.stderr)
        self.assertIn('written before the stop', self.out.read_text())


class Interruption(_Capture):
    """Argus A196's gate, K1 and K2: stopping tropo-capture must stop the command it started."""

    def _alive(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def _start(self, ignore_hup=False, go_file=None):
        """Start tropo-capture on a child that records its pid, then wait until it is running.

        The wrapper's signal dispositions are set here, never inherited from whoever runs the
        suite: a shell starts a background job with SIGINT ignored, and since N1 an ignored
        signal stays ignored, so an inherited disposition would decide these tests' verdicts.
        ignore_hup=True starts it the way nohup does. With go_file the child waits for that
        file and then finishes by itself; without it the child sleeps until it is stopped.
        """
        pidfile = self.tmp / 'child.pid'
        wait = ('time.sleep(60)\n' if go_file is None else
                'deadline = time.monotonic() + 30\n'
                f'while not os.path.exists({str(go_file)!r}):\n'
                '    if time.monotonic() > deadline: sys.exit(3)\n'
                '    time.sleep(0.05)\n'
                'print("finished")\n')
        code = ('import os, sys, time\n'
                f'open({str(pidfile)!r}, "w").write(str(os.getpid()))\n' + wait)
        env = {k: v for k, v in os.environ.items() if k not in ('PYTHONUNBUFFERED', 'TROPO_TOOL_PARENT')}
        env.update(TROPO_ORIGIN='test', TROPO_TELEMETRY_ROOT=str(self.tmp / 'telemetry'))

        def dispositions():
            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                signal.signal(sig, signal.SIG_DFL)
            if ignore_hup:
                signal.signal(signal.SIGHUP, signal.SIG_IGN)

        wrapper = subprocess.Popen([PY, str(TOOL), '--out', str(self.out), '--', PY, '-c', code],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                   preexec_fn=dispositions)
        deadline = time.monotonic() + 20
        while not (pidfile.exists() and pidfile.read_text().strip()):
            if time.monotonic() > deadline:
                wrapper.kill()
                self.fail('the command never started')
            time.sleep(0.05)
        child = int(pidfile.read_text())
        # Never leave a child behind, whatever this test finds.
        self.addCleanup(lambda: self._alive(child) and os.kill(child, signal.SIGKILL))
        self.addCleanup(lambda: wrapper.poll() is None and wrapper.kill())
        return wrapper, child

    def _start_then_signal(self, sig):
        wrapper, child = self._start()
        wrapper.send_signal(sig)
        out, err = wrapper.communicate(timeout=30)
        return wrapper.returncode, out, child

    def test_sigterm_to_tropo_capture_stops_the_command_it_started(self):
        rc, out, child = self._start_then_signal(signal.SIGTERM)
        self.assertFalse(self._alive(child), 'the command outlived tropo-capture (orphaned)')
        self.assertEqual(rc, 128 + signal.SIGTERM, out)
        self.assertIn('status:   interrupted', out)

    def test_ctrl_c_to_tropo_capture_stops_the_command_it_started(self):
        rc, out, child = self._start_then_signal(signal.SIGINT)
        self.assertFalse(self._alive(child), 'the command outlived tropo-capture (orphaned)')
        self.assertEqual(rc, 128 + signal.SIGINT, out)
        self.assertIn('status:   interrupted', out)

    # N1, Argus A198's gate: the pair. The same hangup, with SIGHUP live and with it ignored.

    def test_a_hangup_to_tropo_capture_stops_the_command_it_started(self):
        rc, out, child = self._start_then_signal(signal.SIGHUP)
        self.assertFalse(self._alive(child), 'the command outlived tropo-capture (orphaned)')
        self.assertEqual(rc, 128 + signal.SIGHUP, out)
        self.assertIn('status:   interrupted', out)

    def test_a_capture_under_nohup_survives_a_hangup(self):
        go = self.tmp / 'go'
        wrapper, child = self._start(ignore_hup=True, go_file=go)
        wrapper.send_signal(signal.SIGHUP)
        try:
            wrapper.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            pass                        # still running, as nohup promised
        else:
            out, err = wrapper.communicate()
            self.fail(f'a hangup stopped a capture started under nohup (exit {wrapper.returncode}):\n{out}')
        go.write_text('go')
        out, err = wrapper.communicate(timeout=30)
        self.assertEqual(wrapper.returncode, 0, out + err)
        self.assertIn('status:   exited', out)
        self.assertIn('finished', self.out.read_text())


class Usage(_Capture):
    def test_both_sh_and_a_command_is_a_usage_error(self):
        cp = self.cap('--sh', 'true', '--', 'true')
        self.assertEqual(cp.returncode, 64)
        self.assertIn('not both', cp.stderr)

    def test_nothing_to_run_is_a_usage_error(self):
        cp = self.cap()
        self.assertEqual(cp.returncode, 64)
        self.assertIn('nothing to run', cp.stderr)

    def test_an_invalid_grep_refuses_before_running_anything(self):
        cp = self.cap('--grep', '(', '--', PY, '-c', 'print("ran")')
        self.assertEqual(cp.returncode, 64)
        self.assertFalse(self.out.exists(), 'the command ran although the call was invalid')

    def test_a_usage_error_exits_64_not_2(self):
        """2 is what commands most often return; a misused wrapper must be told apart."""
        cp = self.cap('--no-such-option', '--', 'true')
        self.assertEqual(cp.returncode, 64, cp.stderr)
        self.assertEqual(self.cap('--', PY, '-c', 'import sys; sys.exit(2)').returncode, 2)

    def test_the_default_output_file_lands_in_the_temp_folder(self):
        env = {'TMPDIR': str(self.tmp)}
        cp = self.cap('--label', 'where', '--', PY, '-c', 'print("x")', env_extra=env, out=False)
        files = list((self.tmp / 'tropo-capture').glob('*-where-*.log'))
        self.assertEqual(len(files), 1, cp.stdout)
        self.assertIn(str(files[0]), cp.stdout)


if __name__ == '__main__':
    unittest.main()
