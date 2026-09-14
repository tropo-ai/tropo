"""Publisher closure projects into runner state; every fixture has a scratch root."""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import inspect
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import release_receipt as rr


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


engine = load('close_recognition_runtime', '9e7003b1.py')
runner = load('close_recognition_runner', 'tropo-release-run.py')
RUN, ACTIVATION, PLAN, ENTRY, ROOT_UID = ('abc00001', 'abc00002', 'abc00003', 'abc00004', 'abc00005')
STEP = 'abc00006'  # Deliberately differs from the product's current publish UID.
PIPELINE = engine.RELEASE_PIPELINE_ROOT_UID


def row(kind, data=None, **kwargs):
    return dict(event=kind, ts='2026-09-09T22:00:00Z', data=data or {}, **kwargs)


class CloseRecognition(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {k: v for k, v in os.environ.items()
                                                       if not k.startswith('GIT_')}, clear=True))
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='release-close-'))).resolve()
        (self.root / '.tropo').mkdir()
        self.run = self.root / 'vault/pipeline-runs/fixture'
        self.run.mkdir(parents=True)
        self.tools = self.root / 'vault/tools'
        self.tools.mkdir()
        self.bindings = self.tools / 'tropo-publish-release.py'
        self.bindings.write_text("PIPELINE_BINDINGS = ({'step_uid': '" + STEP + "', 'kind': 'tool', "
                                 "'entry': 'tropo-publish-release.py:cmd_fire'},)\n")
        self.stack.enter_context(patch.object(engine, '_TOOLS_DIR', self.tools))
        self.stack.enter_context(patch.object(engine, 'VAULT_ROOT', self.root))
        self.identity = dict(release_pipeline_run_uid=RUN, release_activation_uid=ACTIVATION,
                             release_plan_uid=PLAN, release_entry_uid=ENTRY, activation_root_uid=ROOT_UID)
        receipt = rr.make_release_receipt(version='9.8.7', tag='v9.8.7',
                    public_url='https://github.com/tropo-ai/tropo/releases/tag/v9.8.7',
                    remote_main_sha='a' * 40, remote_tag_sha='a' * 40,
                    release_object_tag='v9.8.7',
                    release_object_url='https://github.com/tropo-ai/tropo/releases/tag/v9.8.7',
                    release_object_published_at='2026-09-09T20:00:00Z',
                    release_object_is_draft=False, published_at='2026-09-09T20:00:00Z',
                    verify_live_at='2026-09-09T21:00:00Z')
        receipt.update(self.identity, schema_version=rr.SCHEMA_VERSION_V2,
                       transaction_id='fixture-close', package_sha256='a' * 64,
                       fan_in_digest='b' * 64,
                       public_asset_observations=[{'url': 'https://example.invalid/release.zip',
                                                   'observed_sha256': 'a' * 64}])
        self.sha = rr.write_release_receipt(self.root, receipt)
        self.close_data = dict(self.identity, transaction_id='fixture-close', receipt_sha256=self.sha)
        self.events = [row('run_created', dict(pipeline_uid=PIPELINE, pipeline_run_uid=RUN,
                       activation_uid=ACTIVATION, subject_uid=PLAN, release_entry_uid=ENTRY,
                       activation_root_uid=ROOT_UID)),
                       row('step_declared', {'step_id': STEP}, step=STEP),
                       row('tropo.release.published', {'receipt_sha256': self.sha}, actor=rr.PUBLISHER_TOOL_UID),
                       row('tropo.release.closed', self.close_data, actor='tropo-publish-release.py', span_id='closure-span')]
        self.state = dict(pipeline_run_uid=RUN, activation_uid=ACTIVATION, pipeline_uid=PIPELINE,
                          run_status='active', step_status={STEP: 'declared', 'other': 'verified'},
                          current_step='other', run_nonce='keep-me', custom='keep-this-too',
                          eligible_steps=[STEP], pause_resumed_pending=[])
        self.entry = {'frontmatter': {'uid': RUN, 'status': 'done', 'pipeline': PIPELINE}}
        self.stack.enter_context(patch.object(engine, 'read_vault_entry', return_value=self.entry))
        self.stack.enter_context(patch.object(runner, '_load_tool', return_value=engine))
        self.write()

    def write(self):
        (self.run / 'run.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in self.events))
        (self.run / 'run.state.json').write_text(json.dumps(self.state) + '\n')

    def state_now(self):
        return json.loads((self.run / 'run.state.json').read_text())

    def assert_closed(self):
        state = self.state_now()
        self.assertEqual((state['run_status'], state['step_status'][STEP], state['current_step']),
                         ('complete', 'verified', None))
        self.assertEqual(state['step_evidence'][STEP], self.events[-1])
        self.assertEqual(state['run_nonce'], 'keep-me')
        self.assertEqual(state['custom'], 'keep-this-too')
        self.assertEqual(state['step_status']['other'], 'verified')
        self.assertEqual(state['eligible_steps'], [])

    def test_recovery_command_and_retry_preserve_journal_and_state_bytes(self):
        journal = (self.run / 'run.jsonl').read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(runner.main(['--recognize-close', str(self.run)]), 0)
        self.assert_closed()
        path = self.run / 'run.state.json'
        first, mtime = path.read_bytes(), path.stat().st_mtime_ns
        result = engine.recognize_release_close(self.run)
        self.assertTrue(result['recognized'])
        self.assertFalse(result['changed'])
        self.assertEqual((first, mtime), (path.read_bytes(), path.stat().st_mtime_ns))
        self.assertEqual(journal, (self.run / 'run.jsonl').read_bytes())

    def test_started_and_both_event_envelopes(self):
        self.state['step_status'][STEP] = 'started'
        for r in self.events[-2:]:
            r['type'] = r.pop('event')
            r['source'] = rr.PUBLISHER_TOOL_SOURCE
            r['source_uid'] = rr.PUBLISHER_TOOL_UID
            r.pop('actor')
        self.write()
        self.assertTrue(engine.recognize_release_close(self.run)['recognized'])
        self.assert_closed()

    def test_replay_uses_the_same_close_and_causal_removal_turns_red(self):
        state = engine.derive_state(self.events)
        self.assertEqual((state['run_status'], state['step_status'][STEP], state['current_step']),
                         ('complete', 'verified', None))
        with patch.object(engine, '_release_close_evidence', return_value=(None, 'removed')):
            mutant = engine.derive_state(self.events)
            self.assertNotEqual(mutant['run_status'], 'complete')

    def test_dry_run_writes_nothing(self):
        before = (self.run / 'run.state.json').read_bytes()
        result = engine.recognize_release_close(self.run, dry_run=True)
        self.assertTrue(result['would_change'])
        self.assertFalse(result['changed'])
        self.assertEqual(before, (self.run / 'run.state.json').read_bytes())

    def test_contradictions_are_diagnostics_and_leave_bytes_unchanged(self):
        mutations = {
            'no close': lambda: self.events.pop(),
            'duplicate close': lambda: self.events.append(copy.deepcopy(self.events[-1])),
            'author close': lambda: self.events[-1].update(actor='argus'),
            'author publication': lambda: self.events[-2].update(actor='argus'),
            'another run': lambda: self.events[-1]['data'].update(release_pipeline_run_uid='abc99999'),
            'another pipeline': lambda: self.events[0]['data'].update(pipeline_uid='abc99999'),
            'transaction mismatch': lambda: self.events[-1]['data'].update(transaction_id='different'),
            'state mismatch': lambda: self.state.update(activation_uid='abc99999'),
            'cancelled': lambda: self.state.update(run_status='cancelled'),
            'failed publish': lambda: self.state['step_status'].update({STEP: 'failed'}),
            'entry still active': lambda: self.entry['frontmatter'].update(status='active'),
            'no binding': lambda: self.bindings.write_text('PIPELINE_BINDINGS = ()\n'),
            'post-close lifecycle': lambda: self.events.append(row('step_started', step=STEP)),
        }
        original_events, original_state = copy.deepcopy(self.events), copy.deepcopy(self.state)
        binding = self.bindings.read_text()
        for label, mutate in mutations.items():
            with self.subTest(label=label):
                self.events, self.state = copy.deepcopy(original_events), copy.deepcopy(original_state)
                self.entry['frontmatter']['status'] = 'done'
                self.bindings.write_text(binding)
                mutate()
                self.write()
                before = (self.run / 'run.state.json').read_bytes()
                result = engine.recognize_release_close(self.run)
                self.assertFalse(result['recognized'], result)
                self.assertTrue(result['diagnostic'])
                self.assertEqual(before, (self.run / 'run.state.json').read_bytes())

    def test_the_close_clears_the_two_policy_keys_and_nothing_else(self):
        """F1 step 5a (Argus A179 correction 4): a closed release has nothing
        left to halt on, so `policy_context` and `policy_nodes` leave with the
        eligible steps — and ONLY those two. The walker halts on a STALE or
        POLICY_PENDING node whatever the run status, so a published release that
        kept its policy keys would keep handing an operator commands for a run
        that is over.

        The pair is planted in the state file in the shape
        `release_applicability.policy_projection` writes, with a node carrying a
        next_action, so the removal is measured on the real keys and not on a
        placeholder. Every other key the fixture pins survives, which is what
        makes this a targeted pop rather than a rebuild that happens to drop
        them.

        Mutation that must turn it red: delete the two
        `updated.pop("policy_...", None)` lines in `recognize_release_close`.
        """
        self.state['policy_context'] = {'status': 'VERIFIED', 'reason': '', 'recovery': None}
        self.state['policy_nodes'] = {
            'bc6b17ec': {'state': 'POLICY_PENDING',
                         'reason': 'excluded and not yet recorded for these bytes',
                         'next_action': 'python3 vault/tools/9e7003b1.py '
                                        '--activation-uid ' + ACTIVATION
                                        + ' apply-policy-skip external-test'},
            'c6b61fb9': {'state': 'STALE', 'reason': 'passed on retired bytes',
                         'next_action': 'reverify-step c6b61fb9'},
        }
        self.write()
        result = engine.recognize_release_close(self.run)
        self.assertTrue(result['recognized'], result)
        self.assertTrue(result['changed'], result)
        state = self.state_now()
        self.assertNotIn('policy_context', state,
                         'a closed release kept its policy context')
        self.assertNotIn('policy_nodes', state,
                         'a closed release kept per-node policy obligations')
        self.assert_closed()
        self.assertEqual(
            set(self.state) - set(state), {'policy_context', 'policy_nodes'},
            'the close dropped a key it was not asked to drop')

    def test_missing_receipt_keeps_state_unchanged(self):
        receipt = self.root / 'vault/events/release-receipts' / (self.sha + '.json')
        receipt.rename(receipt.with_suffix('.absent'))
        before = (self.run / 'run.state.json').read_bytes()
        result = engine.recognize_release_close(self.run)
        self.assertFalse(result['recognized'])
        self.assertIn('receipt', result['diagnostic'])
        self.assertEqual(before, (self.run / 'run.state.json').read_bytes())

    def test_real_saga_call_and_removed_integration_control(self):
        activation = {'frontmatter': {'uid': ACTIVATION}}
        events = self.events[:-1]
        self.events = events
        self.write()
        with patch.object(engine, 'load_run', return_value=(activation, self.entry, self.run, events, {})), \
             patch.object(engine, '_reads_terminal', return_value=True):
            result = engine.action_close_release(ACTIVATION, 'tropo-publish-release.py', self.sha, 'fixture-close')
        self.events = engine.read_events(self.run)
        self.assertTrue(result['runner_close']['recognized'])
        self.assert_closed()
        # Retry the same real saga with only its recognition call removed.
        # Existing journal and receipt still pass, but the same world assertion reds.
        self.write()
        namespace = dict(engine.__dict__)
        source = inspect.getsource(engine.action_close_release).replace(
            'runner_close = recognize_release_close(run_folder)',
            "runner_close = {'recognized': True}")
        with patch.object(engine, 'load_run', return_value=(activation, self.entry, self.run, self.events, {})), \
             patch.object(engine, '_reads_terminal', return_value=True):
            namespace.update(load_run=engine.load_run, _reads_terminal=engine._reads_terminal)
            exec(compile(source, '<close-call-removed>', 'exec'), namespace)
            namespace['action_close_release'](ACTIVATION, 'tropo-publish-release.py', self.sha, 'fixture-close')
        with self.assertRaises(AssertionError):
            self.assert_closed()

    def test_runner_integration_removed_does_not_repair_state(self):
        namespace = dict(runner.__dict__)
        source = inspect.getsource(runner.main).replace(
            'result = recognize_release_close(args.recognize_close, dry_run=args.dry_run)',
            "result = {'recognized': True}")
        exec(compile(source, '<runner-call-removed>', 'exec'), namespace)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(namespace['main'](['--recognize-close', str(self.run)]), 0)
        with self.assertRaises(AssertionError):
            self.assert_closed()


if __name__ == '__main__':
    unittest.main()
