#!/usr/bin/env python3
"""Activation discovery survives an unrelated legacy journal (task f0156977c6a0).

`lifecycle_target.activation` with no named run reads every journal under
playbook-runs/. It parsed each one strictly, so a single historical journal whose
first line is plain text (`agent-retire-vela-v51-2026-05-24`) refused discovery for
every agent and generation: `tropo-compact-continue.py` without `--activation-run`,
and every other caller resolving without a named run. Historical journals are
append-only machine records and are never edited to make a reader pass.

The cure decides from the folder name, which needs nothing from the bad file,
whether an unreadable journal could hold the requested run. In the 2026-09-17 census
of playbook-runs/, every run `activation` accepted (131 of 131) sat in a folder named
agent-activation-<agent>-<generation>-<date>, the generation's case varying. A bad
journal under any other name is skipped and named. One under the requested target's
name still refuses, a named run stays strict, and ambiguity still refuses.

Every case drives the real CLI in a throwaway Studio (ContinueFixture) and names the
mutation of the fixture's own lifecycle_target.py that turns it red.

    python3 -m pytest -q vault/tools/tests/test_activation_discovery_legacy_journal_f0156977c6a0.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from contextlib import contextmanager

if __package__:
    from .test_compact_continue import CC, GEN, SLUG, ContinueCase, fixture_env
else:
    from test_compact_continue import CC, GEN, SLUG, ContinueCase, fixture_env

LEGACY = 'playbook-runs/agent-retire-vela-v51-2026-05-24/run.jsonl'
# The production shape, reproduced (never read from production): a plain-text header, then JSON rows.
LEGACY_TEXT = ('2026-05-24T10:37:49Z | retire_run_created | vela-v51\n'
               '{"event":"milestone_fired","milestone":"Signal Secured","group":"Group 0",'
               '"status_card_flipped_to":"RETIRING","timestamp":"2026-05-24T10:43:14Z"}\n')
RUN = f'playbook-runs/agent-activation-{SLUG}-{GEN}-2026-08-12'
GUARD = '            if _may_hold_run((entry.name, p.name), agent, generation):\n'
PRE_CURE = '            if True:\n'   # every unreadable journal refuses, as before the cure
SKIP_ALL = '            if False:\n'  # the over-broad cure: every unreadable discovered journal skipped


class LegacyJournalDiscovery(ContinueCase):

    def studio(self):
        fx = self.fixture()
        legacy = fx.root / LEGACY
        legacy.parent.mkdir(parents=True)
        legacy.write_text(LEGACY_TEXT, encoding='utf-8')
        return fx

    def cli(self, fx, *args):
        """compact-continue for talos T41; without --activation-run it discovers."""
        return subprocess.run(
            [sys.executable, '-B', str(fx.root / 'vault/tools/tropo-compact-continue.py'),
             '--studio', str(fx.root), '--agent', SLUG, '--generation', GEN, *args],
            cwd=str(fx.root), env=fixture_env(), capture_output=True, text=True, timeout=120)

    def reason(self, proc):
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)['reason']

    @contextmanager
    def mutated(self, fx, replacement):
        lib = fx.root / 'vault/tools/lib/lifecycle_target.py'
        source = lib.read_text(encoding='utf-8')
        self.assertEqual(source.count(GUARD), 1)
        lib.write_text(source.replace(GUARD, replacement), encoding='utf-8')
        try:
            yield
        finally:
            lib.write_text(source, encoding='utf-8')

    def test_unrelated_legacy_journal_is_skipped_and_named(self):
        """Red under PRE_CURE: the legacy journal refuses discovery again."""
        fx = self.studio()
        found = CC.targets.activation(fx.root, SLUG, GEN)
        self.assertEqual(found['run_uid'], 'run-aaaa')
        self.assertEqual([s['path'] for s in found['skipped_journals']], [LEGACY])
        self.assertIn('Extra data', found['skipped_journals'][0]['reason'])

        proc = self.cli(fx, '--json')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        packet = json.loads(proc.stdout)
        self.assertEqual(packet['activation_run']['path'], RUN)
        self.assertEqual(packet['activation_run']['skipped_journals'], found['skipped_journals'])
        human = self.cli(fx)
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn(f'Skipped:       {LEGACY} (unreadable; not named for this target:', human.stdout)

        attested = self.cli(fx, '--attest', '--json')
        self.assertEqual(attested.returncode, 0, attested.stdout + attested.stderr)
        self.assertEqual(json.loads(attested.stdout)['status'], 'attested')
        [broadcast] = fx.broadcasts()
        self.assertEqual(broadcast['data']['activation_run']['run_uid'], 'run-aaaa')
        self.assertNotIn('skipped_journals', broadcast['data']['activation_run'])
        self.assertEqual((fx.root / LEGACY).read_text(encoding='utf-8'), LEGACY_TEXT)

        with self.mutated(fx, PRE_CURE):
            self.assertTrue(self.reason(self.cli(fx, '--json')).startswith(f'invalid journal {fx.root / LEGACY}:'))
        self.assertEqual(self.cli(fx, '--json').returncode, 0)

    def test_malformed_journal_for_requested_target_still_refuses(self):
        """Red under SKIP_ALL: discovery would continue on run-aaaa past the target's bad journal."""
        fx = self.studio()
        # Lower-case generation in the name, as 16 accepted production runs are named.
        mine = f'playbook-runs/agent-activation-{SLUG}-{GEN.lower()}-2026-08-13'
        (fx.root / mine).mkdir(parents=True)
        (fx.root / mine / 'run.jsonl').write_text('2026-08-13T00:00:00Z | run_created | talos-t41\n', encoding='utf-8')

        reason = self.reason(self.cli(fx, '--json'))
        self.assertTrue(reason.startswith(f'invalid journal {fx.root / mine}/run.jsonl:'), reason)
        self.assertIn(f'skipped unreadable journals not named for {SLUG} {GEN}: {LEGACY}', reason)
        self.assertTrue(self.reason(self.cli(fx, '--json', '--activation-run', mine)).startswith('invalid journal'))
        self.assertFalse((fx.root / RUN / 'continuation').exists())

        with self.mutated(fx, SKIP_ALL):
            self.assertEqual(self.cli(fx, '--json').returncode, 0)
        self.assertTrue(self.reason(self.cli(fx, '--json')).startswith(f'invalid journal {fx.root / mine}/run.jsonl:'))

    def test_two_valid_runs_still_refuse_as_ambiguous(self):
        """Red under PRE_CURE: the legacy journal's refusal hides the ambiguity."""
        fx = self.studio()
        fx.write_activation_run(gen=GEN, complete=True, suffix='2026-08-13', run_uid='run-bbbb')

        reason = self.reason(self.cli(fx, '--json'))
        self.assertIn('ambiguous', reason)
        self.assertIn('--activation-run', reason)
        self.assertIn(LEGACY, reason)
        for suffix in ('2026-08-12', '2026-08-13'):
            self.assertFalse((fx.root / f'playbook-runs/agent-activation-{SLUG}-{GEN}-{suffix}/continuation').exists())
        exact = self.cli(fx, '--json', '--activation-run', RUN)
        self.assertEqual(exact.returncode, 0, exact.stdout + exact.stderr)
        self.assertEqual(json.loads(exact.stdout)['activation_run']['run_uid'], 'run-aaaa')

        with self.mutated(fx, PRE_CURE):
            reason = self.reason(self.cli(fx, '--json'))
            self.assertNotIn('ambiguous', reason)
            self.assertTrue(reason.startswith('invalid journal'), reason)
        self.assertIn('ambiguous', self.reason(self.cli(fx, '--json')))

    def test_unrelated_journal_with_a_non_object_row_is_skipped(self):
        """A row that parses but is not an object crashed discovery with AttributeError; red under PRE_CURE."""
        fx = self.fixture()
        odd = 'playbook-runs/release-cold-2026-05-01'
        (fx.root / odd).mkdir(parents=True)
        (fx.root / odd / 'run.jsonl').write_text('null\n{"event": "run_created"}\n', encoding='utf-8')

        proc = self.cli(fx, '--json')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        skipped = json.loads(proc.stdout)['activation_run']['skipped_journals']
        self.assertEqual(skipped, [dict(path=f'{odd}/run.jsonl', reason='a row is not a JSON object')])
        self.assertIn('not a JSON object', self.reason(self.cli(fx, '--json', '--activation-run', odd)))
        with self.mutated(fx, PRE_CURE):
            self.assertIn('not a JSON object', self.reason(self.cli(fx, '--json')))


class NameRule(unittest.TestCase):
    """The evidence the cure reads when a journal cannot be parsed: the folder name alone."""

    def test_only_the_requested_activation_folder_name_can_hold_the_run(self):
        may = CC.targets._may_hold_run
        for names in (('agent-activation-argus-A183-2026-09-16',),
                      ('agent-activation-argus-a183-2026-09-16',),
                      ('agent-activation-argus-A183',),
                      ('a-link', 'agent-activation-argus-A183-2026-09-16')):
            self.assertTrue(may(names, 'argus', 'A183'), names)
        for names in (('agent-activation-argus-A18-2026-09-16',),
                      ('agent-activation-argus-A1830-2026-09-16',),
                      ('agent-retire-argus-A183-2026-09-17',),
                      ('agent-retire-vela-v51-2026-05-24',),
                      ('pipeline-activate-183eefeb',)):
            self.assertFalse(may(names, 'argus', 'A183'), names)
        self.assertFalse(may(('agent-activation-foo-bar-G1-2026-01-01',), 'foo', 'G1'))
        self.assertTrue(may(('agent-activation-foo-bar-G1-2026-01-01',), 'foo-bar', 'G1'))
        self.assertTrue(may(('agent-retire-vela-v51-2026-05-24',), None, 'A183'))


if __name__ == '__main__':
    unittest.main()
