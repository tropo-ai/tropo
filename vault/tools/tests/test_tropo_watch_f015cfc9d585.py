"""f015cfc9d585 — tropo-watch: wake only for events addressed to you, never touching the tree.

Task f0154b0aa652. Every test runs the production entry point (`python3 tropo-watch.py`)
against a real fixture: a bare origin, a watcher clone and a peer clone that pushes event
lines. The lines carry the emitter's own key layout, copied from real stream lines
(specversion, type, source, time, source_uid, lifecycle, subject, [correlationid], data,
id, event_uid, writer_instance_uid, stream_uid, local_seq), with neutral text. The same
filter already ran on the live Studio: T92's script, and this tool's first run woke for
Argus's five messages to talos and skipped talos T93's own birth broadcast in the same range.

WHAT TURNS EACH TEST RED (mutate_tropo_watch_f015cfc9d585.py makes each edit and requires
the red):

  test_my_own_birth_broadcast_does_not_wake_me -> delete the own-party branch in wakes().
  test_a_peer_commit_with_nothing_for_me_does_not_wake_me -> wake on any subject.
  test_a_message_to_my_agent_root_wakes_me -> drop the agent-root axis.
  test_a_predecessor_message_wakes_me -> exclude every own-party event.
  test_the_watch_expires_with_exit_3 -> return 0 at expiry.
  test_a_wake_leaves_head_index_and_tree_untouched -> merge origin/main after fetching.
  test_flash_wakes_only_when_asked -> ignore --flash.
  test_rewritten_history_is_compared_by_event_id -> skip the id comparison on a
        non-fast-forward, so an old event addressed to me is reported again.
  test_a_severity_free_broadcast_wakes_only_with_broadcasts -> ignore --broadcasts.
  test_a_failed_diff_is_an_error_not_nothing -> read a failed git read as its empty output.
  test_a_git_call_past_its_timeout_exits_2_not_1 -> let TimeoutExpired escape.

Hardening after Argus A196's gate of fe3da8af5 (talos-t94): (a) a failed git read is an
error, (b) a git timeout is an error with exit 2, (c) --broadcasts.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / 'tropo-watch.py'
PY = sys.executable
TALOS, ROOT, ARGUS = '34cf0f1c', '123e12e7', 'cdf9b3ad'
ENTRY_UID = 'f0150000c0de'
WRITER = '0123456789abcdef'


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'TROPO_TOOL_PARENT'}


def _git(repo, *args):
    cp = subprocess.run(['git', '-C', str(repo), '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
                         *args], capture_output=True, text=True, env=_env(), timeout=60)
    if cp.returncode != 0:
        raise AssertionError(f'fixture git {args} failed: {cp.stderr}')
    return cp.stdout.strip()


def _event(seq, kind, source_uid, subject, data, correlation=None):
    ev = {'specversion': '1.0', 'type': kind, 'source': '/agents/fixture',
          'time': '2026-09-26T12:%02d:00Z' % (seq % 60), 'source_uid': source_uid,
          'lifecycle': 'evergreen', 'subject': subject}
    if correlation:
        ev['correlationid'] = correlation
    ev.update({'data': data, 'id': f'evt_{WRITER}_{seq:08d}', 'event_uid': f'evt_{WRITER}_{seq:08d}',
               'writer_instance_uid': WRITER, 'stream_uid': WRITER, 'local_seq': seq})
    return json.dumps(ev)


class _Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='tropo-watch-test-'))
        self.origin = self.tmp / 'origin.git'
        self.peer = self.tmp / 'peer'
        self.studio = self.tmp / 'studio'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(self.origin)], env=_env(), check=True)
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.peer)], env=_env(), check=True,
                       capture_output=True)
        _git(self.peer, 'checkout', '-q', '-b', 'main')
        (self.peer / 'agents' / 'talos').mkdir(parents=True)
        (self.peer / 'agents' / 'talos' / 'talos-activation.md').write_text(f'---\nagent_uid: {ENTRY_UID}\n---\n')
        (self.peer / 'vault' / 'agents').mkdir(parents=True)
        (self.peer / 'vault' / 'agents' / f'{ENTRY_UID}.md').write_text(
            f'---\nuid: {ENTRY_UID}\nagent: talos\nparty_uid: {TALOS}\nagent_root_uid: {ROOT}\n---\n')
        (self.peer / 'vault' / 'events' / 'streams').mkdir(parents=True)
        self.stream = self.peer / 'vault' / 'events' / 'streams' / f'{WRITER}.jsonl'
        # The base already holds a message addressed to talos: nothing may report it again.
        self.stream.write_text(_event(1, 'tropo.message.sent', ARGUS, TALOS,
                                      {'from': 'argus-a1', 'headline': 'an old message', 'body': 'old'}) + '\n')
        _git(self.peer, 'add', '-A')
        _git(self.peer, 'commit', '-q', '-m', 'base')
        _git(self.peer, 'push', '-q', 'origin', 'main')
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.studio)], env=_env(), check=True,
                       capture_output=True)
        self.base = _git(self.studio, 'rev-parse', 'HEAD')
        self.seq = 10

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def push(self, kind, source_uid, subject, data, touch_other_file=False):
        self.seq += 1
        with self.stream.open('a') as fh:
            fh.write(_event(self.seq, kind, source_uid, subject, data) + '\n')
        if touch_other_file:
            (self.peer / 'boards.txt').write_text(f'render {self.seq}\n')
        _git(self.peer, 'add', '-A')
        _git(self.peer, 'commit', '-q', '-m', f'event {self.seq}')
        _git(self.peer, 'push', '-q', 'origin', 'main')
        return f'evt_{WRITER}_{self.seq:08d}'

    def watch(self, *extra, timeout=60):
        env = _env()
        env.update(TROPO_ORIGIN='test', TROPO_TELEMETRY_ROOT=str(self.tmp / 'telemetry'))
        return subprocess.run([PY, str(TOOL), '--as', 'talos', '--studio', str(self.studio), *extra],
                              capture_output=True, text=True, env=env, timeout=timeout)

    def once(self, *extra):
        return self.watch('--once', '--since', self.base, *extra)


class WhoWakesMe(_Fixture):
    def test_a_message_to_my_party_wakes_me(self):
        eid = self.push('tropo.message.sent', ARGUS, TALOS, {'from': 'argus-a1', 'headline': 'a question for talos'})
        cp = self.once('--generation', 'T93')
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn(eid, cp.stdout)
        self.assertIn('a question for talos', cp.stdout)
        self.assertNotIn(f'evt_{WRITER}_00000001', cp.stdout, 'an event already in the base was reported again')

    def test_a_message_to_my_agent_root_wakes_me(self):
        eid = self.push('tropo.message.sent', ARGUS, ROOT, {'from': 'argus-a1', 'headline': 'to the agent root'})
        cp = self.once('--generation', 'T93')
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn(eid, cp.stdout)

    def test_my_own_birth_broadcast_does_not_wake_me(self):
        self.push('tropo.broadcast.crew', TALOS, TALOS,
                  {'category': 'crew-state', 'agent': 'talos', 'gen': 'T93', 't': 'born', 'headline': 'talos T93 was born'})
        cp = self.once('--generation', 'T93')
        self.assertEqual(cp.returncode, 3, cp.stdout + cp.stderr)

    def test_a_peer_commit_with_nothing_for_me_does_not_wake_me(self):
        self.push('tropo.message.sent', TALOS, ARGUS, {'from': 'talos-t93', 'headline': 'to argus'},
                  touch_other_file=True)
        self.push('tropo.message.sent', ARGUS, 'e97ac0ae', {'from': 'argus-a1', 'headline': 'to vela'})
        cp = self.once('--generation', 'T93')
        self.assertEqual(cp.returncode, 3, cp.stdout + cp.stderr)

    def test_a_predecessor_message_wakes_me(self):
        eid = self.push('tropo.message.sent', TALOS, TALOS, {'from': 'talos-t92', 'headline': 'a correction to my letter'})
        cp = self.once('--generation', 'T93')
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn(eid, cp.stdout)

    def test_without_a_generation_my_own_party_never_wakes_me(self):
        self.push('tropo.message.sent', TALOS, TALOS, {'from': 'talos-t92', 'headline': 'a correction'})
        cp = self.once()
        self.assertEqual(cp.returncode, 3, cp.stdout + cp.stderr)

    def test_flash_wakes_only_when_asked(self):
        eid = self.push('tropo.broadcast.crew', ARGUS, ARGUS, {'severity': 'flash', 'headline': 'stop the line'})
        self.assertEqual(self.once('--generation', 'T93').returncode, 3)
        cp = self.once('--generation', 'T93', '--flash')
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn(eid, cp.stdout)


class ItNeverTouchesTheTree(_Fixture):
    def test_a_wake_leaves_head_index_and_tree_untouched(self):
        before = (_git(self.studio, 'rev-parse', 'HEAD'), _git(self.studio, 'ls-files', '-s'),
                  _git(self.studio, 'status', '--porcelain'), (self.studio / 'vault/events/streams' / f'{WRITER}.jsonl').read_bytes())
        self.push('tropo.message.sent', ARGUS, TALOS, {'from': 'argus-a1', 'headline': 'wake'})
        cp = self.once('--generation', 'T93')
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        after = (_git(self.studio, 'rev-parse', 'HEAD'), _git(self.studio, 'ls-files', '-s'),
                 _git(self.studio, 'status', '--porcelain'), (self.studio / 'vault/events/streams' / f'{WRITER}.jsonl').read_bytes())
        self.assertEqual(before, after, 'the watch changed HEAD, the index or the working tree')

    def test_rewritten_history_is_compared_by_event_id(self):
        # A local commit the origin never saw: --since it is not an ancestor of origin/main.
        (self.studio / 'local.txt').write_text('local only\n')
        _git(self.studio, 'add', 'local.txt')
        _git(self.studio, 'commit', '-q', '-m', 'local only')
        since = _git(self.studio, 'rev-parse', 'HEAD')
        eid = self.push('tropo.message.sent', ARGUS, TALOS, {'from': 'argus-a1', 'headline': 'new since'})
        cp = self.watch('--once', '--since', since, '--generation', 'T93')
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn(eid, cp.stdout)
        self.assertNotIn(f'evt_{WRITER}_00000001', cp.stdout, 'the old message was reported again')


class Broadcasts(_Fixture):
    """Hardening (c): the v1.101 freeze broadcast had category release, no severity and
    an empty subject, so --flash could not wake the release gatekeeper for it."""

    FREEZE = {'category': 'release', 'headline': 'v1.101 candidate source frozen; final build next'}

    def test_a_severity_free_broadcast_wakes_only_with_broadcasts(self):
        eid = self.push('tropo.broadcast.crew', ARGUS, '', self.FREEZE)
        self.assertEqual(self.once('--generation', 'T93').returncode, 3)
        self.assertEqual(self.once('--generation', 'T93', '--flash').returncode, 3)
        cp = self.once('--generation', 'T93', '--broadcasts')
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn(eid, cp.stdout)

    def test_my_own_broadcast_never_wakes_me_even_with_broadcasts(self):
        self.push('tropo.broadcast.crew', TALOS, TALOS, {'t': 'born', 'headline': 'talos T93 was born'})
        cp = self.once('--generation', 'T93', '--broadcasts')
        self.assertEqual(cp.returncode, 3, cp.stdout + cp.stderr)


class GitFailures(_Fixture):
    """Hardening (a) and (b): a git read that fails or times out is an ERROR (exit 2),
    never "nothing arrived" (exit 3), which is the silent-miss direction for a watch."""

    def setUp(self):
        super().setUp()
        real = shutil.which('git')
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        shim = self.bin / 'git'
        # Our calls are `git -C <studio> <subcommand> ...`, so the subcommand is $3.
        shim.write_text('#!/bin/sh\n'
                        'if [ "$3" = "$WATCH_TEST_FAIL" ]; then echo "fatal: planted failure" >&2; exit 128; fi\n'
                        'if [ "$3" = "$WATCH_TEST_SLOW" ]; then sleep 8; fi\n'
                        f'exec "{real}" "$@"\n')
        shim.chmod(0o755)

    def watch_with(self, *extra, **plant):
        env = _env()
        env.update(TROPO_ORIGIN='test', TROPO_TELEMETRY_ROOT=str(self.tmp / 'telemetry'),
                   PATH=f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}", **plant)
        return subprocess.run([PY, str(TOOL), '--as', 'talos', '--studio', str(self.studio), '--once',
                               '--since', self.base, '--generation', 'T93', *extra],
                              capture_output=True, text=True, env=env, timeout=90)

    def test_a_failed_diff_is_an_error_not_nothing(self):
        self.push('tropo.message.sent', ARGUS, TALOS, {'from': 'argus-a1', 'headline': 'you would miss this'})
        cp = self.watch_with(WATCH_TEST_FAIL='diff')
        self.assertEqual(cp.returncode, 2, cp.stdout + cp.stderr)
        self.assertIn('git diff', cp.stderr)
        self.assertIn('not "nothing arrived"', cp.stderr)

    def test_a_git_call_past_its_timeout_exits_2_not_1(self):
        self.push('tropo.message.sent', ARGUS, TALOS, {'from': 'argus-a1', 'headline': 'slow'})
        cp = self.watch_with('--git-timeout', '3', WATCH_TEST_SLOW='merge-base')
        self.assertEqual(cp.returncode, 2, cp.stdout + cp.stderr)
        self.assertIn('git merge-base took longer than 3 s', cp.stderr)

    def test_the_shim_passes_everything_else_through(self):
        """The control for the two above: with nothing planted, the same watch wakes."""
        eid = self.push('tropo.message.sent', ARGUS, TALOS, {'from': 'argus-a1', 'headline': 'plain'})
        cp = self.watch_with()
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn(eid, cp.stdout)


class Bounds(_Fixture):
    def test_the_watch_expires_with_exit_3(self):
        started = time.monotonic()
        cp = self.watch('--max', '2s', '--generation', 'T93', timeout=90)
        self.assertEqual(cp.returncode, 3, cp.stdout + cp.stderr)
        self.assertIn('nothing for talos in 2 s', cp.stdout)
        self.assertLess(time.monotonic() - started, 60)

    def test_an_interval_below_the_floor_is_raised_and_said(self):
        cp = self.watch('--interval', '5', '--max', '1s', timeout=90)
        self.assertIn('below the 30 s floor', cp.stdout)
        self.assertEqual(cp.returncode, 3, cp.stdout + cp.stderr)

    def test_an_unknown_agent_is_an_error_not_a_quiet_watch(self):
        env = _env()
        env.update(TROPO_ORIGIN='test', TROPO_TELEMETRY_ROOT=str(self.tmp / 'telemetry'))
        cp = subprocess.run([PY, str(TOOL), '--as', 'nobody', '--studio', str(self.studio), '--once'],
                            capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(cp.returncode, 2)
        self.assertIn('no unique party_uid', cp.stderr)


if __name__ == '__main__':
    unittest.main()
