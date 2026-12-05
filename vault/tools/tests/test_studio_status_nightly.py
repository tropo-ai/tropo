#!/usr/bin/env python3
"""Morning status behavior at real producer/reader seams, with isolated IO.

GitHub and verify-channel subprocess results are fixtures. The status function,
cache writer/reader, and main() signature calculation are actual production code.
No real credentials, events, or network are used.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'tropo-studio-status.py'


class NightlyStatus(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('nightly_status_subject', SCRIPT)
        self.status = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.status)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.version = self.root / '.tropo/version.md'
        self.version.parent.mkdir()
        self.version.write_text('1.95.0\n')
        self.cache = self.root / '.tropo/flags/nightly-status.json'
        self.status.ROOT = str(self.root)
        self.status.NOW = dt.datetime(2026, 9, 7, 12, tzinfo=dt.timezone.utc)
        self.calls = []
        self.conclusion = 'success'
        self.run_status = 'completed'
        self.sha = 'abcdef1234567890'
        self.no_runs = False
        self.steps = None            # the red run's steps as `gh run view --json jobs` reports them; None: that call fails
        self.channel = subprocess.CompletedProcess([], 0, '', '')
        self.process_patch = patch.object(self.status.subprocess, 'run', side_effect=self._process)
        self.process_patch.start()
        self.addCleanup(self.process_patch.stop)

    def _list_calls(self):
        return [call for call in self.calls if call[:3] == ['gh', 'run', 'list']]

    def _process(self, command, **kwargs):
        self.calls.append(command)
        if command[:3] == ['gh', 'run', 'list']:
            # A run id only for a red run: the id wakes the rehearsal-artifact reader, which these older cases never modelled.
            runs = [] if self.no_runs else [dict(conclusion=self.conclusion, status=self.run_status,
                createdAt='2026-09-07T10:00:00Z', headSha=self.sha, url='https://example.invalid/run/1',
                databaseId=1 if self.steps is not None or self.conclusion in ('failure', 'cancelled') else None)]
            return subprocess.CompletedProcess(command, 0, json.dumps(runs), '')
        if command[:3] == ['gh', 'run', 'download']:
            return subprocess.CompletedProcess(command, 1, '', 'no artifact named candidate-rehearsal')
        if command[:3] == ['gh', 'run', 'view']:
            if self.steps is None:
                return subprocess.CompletedProcess(command, 1, '', 'HTTP 502: bad gateway')
            return subprocess.CompletedProcess(command, 0, json.dumps({'jobs': [{'steps': self.steps}]}), '')
        if 'verify-channel' in command:
            return self.channel
        raise AssertionError(f'unexpected subprocess: {command}')

    def _credentials(self):
        path = self.root / 'tropo-app/.env.local'
        path.parent.mkdir()
        path.write_text('NEXT_PUBLIC_SUPABASE_URL=fixture\nSUPABASE_SECRET_KEY=fixture\n')

    def _lines(self):
        title, lines = self.status.section_nightly()
        self.assertEqual(title, 'nightly candidate lane')
        return '\n'.join(lines)

    def test_a_run_on_another_branch_never_stands_in_for_mains_nightly(self):
        """f015302aa06b. The fake models GitHub's own filter: the newest run on any branch
        is a red dispatch on a test branch, and main's newest is green. The status line
        must describe main."""
        def github(command, **kwargs):
            self.calls.append(command)
            if command[:3] != ['gh', 'run', 'list']:
                raise AssertionError(f'unexpected subprocess: {command}')
            main_run = dict(conclusion='success', status='completed', createdAt='2026-09-07T07:00:00Z',
                            headSha='aaaa1111main', url='https://example.invalid/run/main')
            branch_run = dict(conclusion='failure', status='completed', createdAt='2026-09-07T11:00:00Z',
                              headSha='bbbb2222test', url='https://example.invalid/run/test')
            branch = command[command.index('--branch') + 1] if '--branch' in command else None
            runs = [main_run] if branch == 'main' else [branch_run] if branch is None else []
            return subprocess.CompletedProcess(command, 0, json.dumps(runs), '')
        self.process_patch.stop()
        with patch.object(self.status.subprocess, 'run', side_effect=github):
            lines = self._lines()
        self.process_patch.start()
        self.assertIn('candidate lane: ok', lines)
        self.assertIn('aaaa1111m', lines)
        self.assertNotIn('bbbb2222', lines)

    def test_unexpired_cache_avoids_repeat_query(self):
        self._lines()
        self.status.NOW += dt.timedelta(hours=2, minutes=59)
        self.assertIn('cached', self._lines())
        self.assertEqual(len(self.calls), 1)

    def test_cache_expires_at_three_hours(self):
        self._lines()
        self.status.NOW += dt.timedelta(hours=3)
        self.conclusion = 'failure'
        self.assertIn('FAILURE', self._lines())
        # a red run also asks which step failed (f0159658133f): the cache is measured by the run LISTINGS
        self.assertEqual(len(self._list_calls()), 2)

    def test_future_dated_cache_is_a_miss(self):
        self._lines()
        record = json.loads(self.cache.read_text())
        record['at'] = (self.status.NOW + dt.timedelta(days=1)).isoformat()
        self.cache.write_text(json.dumps(record))
        self.conclusion = 'failure'
        self.assertIn('FAILURE', self._lines())
        self.assertEqual(len(self._list_calls()), 2)

    def test_version_change_invalidates_cache_and_checks_new_version(self):
        self._credentials()
        self.assertIn('v1.95.0', self._lines())
        self.version.write_text('1.96.0\n')
        self.calls.clear()
        self.assertIn('v1.96.0', self._lines())
        channel_calls = [call for call in self.calls if 'verify-channel' in call]
        self.assertEqual(len(channel_calls), 1)
        self.assertEqual(channel_calls[0][-2:], ['--version', '1.96.0'])

    def test_legacy_cache_without_version_key_is_refreshed(self):
        self._lines()
        record = json.loads(self.cache.read_text())
        record.pop('version', None)
        self.cache.write_text(json.dumps(record))
        self.conclusion = 'failure'
        self.assertIn('FAILURE', self._lines())

    def test_never_run_still_reports_local_checks_and_caches(self):
        self.no_runs = True
        lines = self._lines()
        self.assertIn('NEVER RUN', lines)
        self.assertIn('fire credentials: NOT FOUND', lines)
        self.assertIn('live channel: skipped', lines)
        self.assertTrue(self.cache.is_file())
        self._lines()
        self.assertEqual(len(self.calls), 1)

    def test_never_run_with_credentials_still_checks_live_channel(self):
        self.no_runs = True
        self._credentials()
        lines = self._lines()
        self.assertIn('NEVER RUN', lines)
        self.assertIn('live channel: ok', lines)
        self.assertEqual(len(self.calls), 2)

    def test_failure_reason_on_stderr_survives_stdout_banner(self):
        self._credentials()
        self.channel = subprocess.CompletedProcess([], 1, 'Verifying release channel\n',
                                                   'RED: published manifest cannot be fetched\n')
        lines = self._lines()
        self.assertIn('published manifest cannot be fetched', lines)
        self.assertNotIn('see verify-channel', lines)

    def test_unknown_network_result_never_becomes_green(self):
        with patch.object(self.status.subprocess, 'run', side_effect=subprocess.TimeoutExpired('gh', 8)):
            self.assertIn('candidate lane: UNKNOWN', self._lines())
        self.assertNotIn('last build green', self._lines())

    # f0159658133f: 15 nightly runs died at a SETUP step in about 45 seconds, and the report said "the box did not build clean
    # from HEAD" for all of them: a claim about the code, made by a lane that never looked at it.
    LANE = ['Check out HEAD', "Python at the studio's declared floor", 'Install declared dependencies',
            'Preflight — can this machine run the toolchain at all', 'Source-tree gates', 'Build the candidate box from HEAD']

    def _red_run(self, failed, conclusion='failure'):
        """A run that went red at `failed`: the steps before it passed, the steps after it were skipped."""
        self.conclusion = conclusion
        position = self.LANE.index(failed)
        self.steps = [{'name': name, 'conclusion': 'success' if i < position else 'failure' if i == position else 'skipped',
                       'number': i + 1} for i, name in enumerate(self.LANE)]
        return self._lines()

    def test_a_lane_that_died_at_setup_says_it_never_looked_at_the_code(self):
        lines = self._red_run("Python at the studio's declared floor")
        self.assertIn("Python at the studio's declared floor", lines, "the report must name the step the lane died at")
        self.assertIn('before it looked at the code', lines)
        self.assertNotIn('did not build clean', lines, "a lane that never reached the build made a claim about the build")

    def test_a_lane_that_failed_the_build_says_the_box_did_not_build_clean(self):
        lines = self._red_run('Build the candidate box from HEAD')
        self.assertIn('did not build clean from HEAD', lines)
        self.assertIn('Build the candidate box from HEAD', lines, "the report names the step that failed")
        self.assertNotIn('before it looked at the code', lines)

    def test_a_source_tree_gate_failure_is_a_verdict_on_the_commit_not_a_setup_failure(self):
        """The first unattended run of these gates refused on a machine-path leak already on main: that is the lane working."""
        lines = self._red_run('Source-tree gates')
        self.assertIn('did not build clean from HEAD', lines)
        self.assertIn('Source-tree gates', lines)
        self.assertNotIn('before it looked at the code', lines)

    def test_where_the_lane_died_changes_what_the_report_says(self):
        """The instrument must not be blind to where the run died: two different steps, two different sentences."""
        said = {}
        for step in self.LANE:
            self.status.NOW += dt.timedelta(hours=3)          # past the cache, so each run is read fresh
            lines = self._red_run(step).splitlines()
            at = next(i for i, line in enumerate(lines) if 'candidate lane: !!' in line)
            said[step] = lines[at + 1].replace(step, '<STEP>')   # the sentence under the red line, the step's own name aside
        for s in self.LANE[:4]:
            for t in self.LANE[4:]:
                self.assertNotEqual(said[s], said[t], f'a death at "{s}" and a death at "{t}" print the same sentence: {said[s]}')

    def test_a_red_run_whose_steps_cannot_be_read_claims_neither_a_build_verdict_nor_a_setup_death(self):
        self.conclusion = 'failure'
        self.steps = None                                    # gh run view fails
        lines = self._lines()
        self.assertIn('FAILURE', lines)
        self.assertIn('which step failed could not be read', lines)
        self.assertNotIn('did not build clean', lines)
        self.assertNotIn('before it looked at the code', lines)

    def test_a_run_that_was_cancelled_names_no_failing_step_and_claims_no_verdict(self):
        self.conclusion = 'cancelled'
        self.steps = [{'name': name, 'conclusion': 'success' if i < 2 else 'cancelled', 'number': i + 1} for i, name in enumerate(self.LANE)]
        lines = self._lines()
        self.assertIn('CANCELLED', lines)
        self.assertIn('no step is recorded as failed', lines)
        self.assertNotIn('did not build clean', lines)

    def test_the_step_names_the_report_classifies_are_the_names_the_workflow_has(self):
        """A check nothing runs reports green forever: rename a step in candidate.yml and the report would silently stop
        recognising setup. Every name this fixture uses, and every prefix the report matches, is a step of the real lane."""
        workflow = (Path(__file__).resolve().parents[3] / '.github/workflows/candidate.yml').read_text(encoding='utf-8')
        import re
        names = [m.strip().strip('"\'') for m in re.findall(r'^\s*- name:\s*(.+)$', workflow, flags=re.M)]
        for step in self.LANE:
            self.assertIn(step, names, f'the fixture names a step the workflow does not have: {step}')
        for prefix in self.status.CANDIDATE_SETUP_STEPS:
            self.assertTrue(any(n.startswith(prefix) for n in names), f'the report classifies a step the workflow lacks: {prefix}')
        self.assertIn(self.status.CANDIDATE_BUILD_STEP, names)

    def _main_report(self):
        ss = self.status
        ops = self.root / 'vault/studio-ops'
        ops.mkdir(parents=True, exist_ok=True)
        ss.OPS, ss.ROSTER, ss.LOG = str(ops), str(ops / 'roster.json'), str(ops / 'log.jsonl')
        Path(ss.ROSTER).write_text(json.dumps({'items': [{'runner': 'fixture', 'cadence': 'daily'}]}))
        Path(ss.LOG).write_text(json.dumps({'runner': 'fixture', 'event': 'run_complete',
                                          'at': '2026-09-07T11:00:00Z'}) + '\n')
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(sys, 'argv', ['status', '--no-emit', '--json']))
            for name in ('section_crew', 'section_git', 'section_work', 'section_meta', 'section_identity', 'section_bus'):
                stack.enter_context(patch.object(ss, name, return_value=(name, ['stable fixture fact'])))
            output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            self.assertEqual(ss.main(), 0)
            return json.loads(output.getvalue())

    def test_actual_report_signature_ignores_cache_age_and_candidate_age(self):
        first = self._main_report()
        self.status.NOW += dt.timedelta(hours=1)
        cached = self._main_report()
        self.assertNotEqual(first['sections'], cached['sections'])
        self.assertEqual(first['signature'], cached['signature'])
        self.status.NOW += dt.timedelta(hours=2)  # real refresh at TTL, older display age
        refreshed = self._main_report()
        self.assertEqual(first['signature'], refreshed['signature'])

    def test_actual_report_signature_changes_with_result(self):
        first = self._main_report()
        self.status.NOW += dt.timedelta(hours=3)
        self.conclusion = 'failure'
        changed = self._main_report()
        self.assertNotEqual(first['signature'], changed['signature'])

    def test_actual_report_signature_changes_with_commit(self):
        first = self._main_report()
        self.status.NOW += dt.timedelta(hours=3)
        self.sha = '123456789abcdef0'
        changed = self._main_report()
        self.assertNotEqual(first['signature'], changed['signature'])

    def test_running_candidate_signature_ignores_age_but_tracks_status_and_commit(self):
        self.conclusion = None
        self.run_status = 'queued'
        first = self._main_report()
        self.status.NOW += dt.timedelta(hours=3)
        older = self._main_report()
        self.assertEqual(first['signature'], older['signature'])
        self.status.NOW += dt.timedelta(hours=3)
        self.run_status = 'in_progress'
        running = self._main_report()
        self.assertNotEqual(older['signature'], running['signature'])
        self.status.NOW += dt.timedelta(hours=3)
        self.sha = '123456789abcdef0'
        next_commit = self._main_report()
        self.assertNotEqual(running['signature'], next_commit['signature'])

    def test_unreadable_version_keeps_report_available_and_channel_unknown(self):
        self._credentials()
        for data in (b'\xff', b''):
            with self.subTest(version_bytes=data):
                self.version.write_bytes(data)
                if self.cache.exists():
                    self.cache.unlink()
                self.calls.clear()
                lines = self._lines()
                self.assertIn('candidate lane: ok', lines)
                self.assertIn('live channel: UNKNOWN (installed version unavailable)', lines)
                self.assertFalse(any('verify-channel' in call for call in self.calls))


if __name__ == '__main__':
    unittest.main(verbosity=2)
