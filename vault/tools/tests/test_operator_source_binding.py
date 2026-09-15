"""Independent source/live-metadata binding controls; synthetic temp Studios only.

Native release identity, fan-in digest, key mint and key reader run unchanged.
No live release is touched. Runner/build-call spies are explicitly isolated causal
controls, never evidence that an actual release package was built or authorized.
"""
import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / 'vault/tools'
sys.path[:0] = [str(TOOLS), str(ROOT / '.tropo/scripts')]
from lib import fan_in, release_gate_inputs as inputs, release_gates

PLAN, ACT, RUN, ROOT_UID, MEMBER = ('ab000001', 'ab000002', 'ab000003', 'ab000004', 'ab000005')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def write_fm(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('---\n' + yaml.safe_dump(value, sort_keys=False) + '---\n\nSynthetic fixture.\n')


def git(root, *args):
    result = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '-c', 'user.name=Fixture',
                             '-c', 'user.email=fixture@example.invalid', *args],
                            cwd=root, capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout.strip()


def snapshot(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file() and '.git' not in p.parts}


class NativeOperatorSourceBinding(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='operator-binding-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.source = self.tmp / 'source'
        self.metadata = self.tmp / 'metadata'
        for root in (self.source, self.metadata):
            (root / '.tropo').mkdir(parents=True)
            (root / 'vault/files').mkdir(parents=True)
            (root / '.tropo/version.md').write_text('version: 9.9.9\n')
            (root / 'vault/.keep').write_text('fixture\n')
            git(root, 'init', '-q')
        self.auth_path = self.metadata / '.tropo/scripts/lib/release_authorization.py'
        self.auth_path.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / '.tropo/scripts/lib/release_authorization.py', self.auth_path)
        self.auth = load('independent_binding_native_authorization', self.auth_path)
        self.run_dir = self.metadata / 'vault/pipeline-runs' / ('release-pipeline-' + RUN + '-2026-01-01')
        self.run_dir.mkdir(parents=True)
        (self.run_dir / 'declaration-snapshot.json').write_text('{}\n')
        (self.run_dir / 'run.state.json').write_text(json.dumps({'pipeline_run_uid': RUN, 'run_nonce': '1' * 32}))
        events = [{'event': 'run_created', 'trace_id': ACT,
                   'data': {'pipeline': '634913c2', 'pipeline_run_uid': RUN}}]
        events += [{'event': 'step_completed', 'trace_id': ACT, 'step': step, 'data': {}}
                   for step in (self.auth.DOC_TRIGGER_STEP, self.auth.TEST_TRIGGER_STEP)]
        self.journal = self.run_dir / 'run.jsonl'
        self.journal.write_text(''.join(json.dumps(e) + '\n' for e in events))
        write_fm(self.metadata / ('vault/files/' + ACT + '.md'),
                 {'uid': ACT, 'type': 'activation', 'pipeline_run_uid': RUN,
                  'activation_root_uid': ROOT_UID, 'pipeline_uid': '634913c2'})
        self.run_fm = {'uid': RUN, 'type': 'pipeline-run', 'pipeline': '634913c2',
                       'activation': ACT, 'release_plan_uid': PLAN,
                       'run_folder': str(self.run_dir.relative_to(self.metadata))}
        write_fm(self.metadata / ('vault/files/' + RUN + '.md'), self.run_fm)
        row = fan_in.FanInRow(dev_spec_uid=MEMBER, dev_spec_sha256='a' * 64,
                             activation_uid='ab000006', pipeline_run_uid='ab000007',
                             tested_final_commit='b' * 40, completion_receipt_sha256='c' * 64,
                             acceptance_evidence_sha256='d' * 64)
        self.manifest_path = self.run_dir / 'fan-in-manifest.json'
        self.manifest_path.write_text(fan_in.render_manifest([row], PLAN))
        self.plan_fm = {'uid': PLAN, 'type': 'release-plan', 'status': 'locked',
                        'release_version': '9.9.9', 'release_activation_uid': ACT,
                        'fan_in_digest': fan_in.manifest_digest([row]), 'dev_spec_uids': [MEMBER],
                        'fan_in_manifest_ref': str(self.manifest_path.relative_to(self.metadata))}
        self.plan_path = self.metadata / ('vault/files/' + PLAN + '.md')
        write_fm(self.plan_path, self.plan_fm)
        self.member_path = self.metadata / ('vault/files/' + MEMBER + '.md')
        self.member_fm = {'uid': MEMBER, 'type': 'dev-spec', 'status': 'done',
                          'acceptance_criteria': [{'id': 'AC1', 'behavior': 'fixture behavior',
                                                  'verify': {'method': 'manual', 'command': 'Inspect fixture'}}]}
        write_fm(self.member_path, self.member_fm)
        # A real stale-index surface: the source entry must override this row.
        (self.metadata / 'vault/00-index.jsonl').write_text(json.dumps(self.member_fm) + '\n')
        self.key = self.auth.mint_key(ACT)  # Native key in the temp fixture only.
        for root in (self.source, self.metadata):
            git(root, 'add', '-A')
            git(root, 'commit', '-qm', 'Synthetic fixture')
        self.source_head = git(self.source, 'rev-parse', 'HEAD')
        self.metadata_head = git(self.metadata, 'rev-parse', 'HEAD')
        self.runner = load('independent_source_binding_runner', TOOLS / 'tropo-release-run.py')
        self.preflight = load('independent_source_binding_preflight', TOOLS / 'tropo-release-preflight.py')

    def context(self, **extra):
        kwargs = dict(version_string='9.9.9', activation_uid=ACT, source_root=self.source)
        kwargs.update(extra)
        return inputs.build_context(self.metadata, PLAN, **kwargs)

    def evidence(self, binding, *, verdict='pass', gate_id='fixture-gate'):
        path = self.run_dir / release_gates.PREFLIGHT_EVIDENCE_FILENAME
        with path.open('a') as handle:
            handle.write(json.dumps({'phase': 'lock-static', 'gate_id': gate_id,
                                    'tree_commit': self.source_head, 'verdict': verdict,
                                    'source_binding': binding}) + '\n')

    def test_native_identity_fanin_key_and_source_metadata_split(self):
        before = snapshot(self.metadata)
        context = self.context()
        self.assertEqual(context['source_tree'], str(self.source))
        self.assertEqual(context['shipped_tool_corpus'], str(self.source))
        self.assertEqual(context['member_states'], {MEMBER: 'done'})
        binding = context['source_binding']
        self.assertEqual(binding['source_commit'], self.source_head)
        self.assertEqual(binding['metadata_commit'], self.metadata_head)
        self.assertEqual(binding['native_authority']['release_pipeline_run_uid'], RUN)
        self.assertEqual(binding['native_authority']['key']['fingerprint'], self.key['fingerprint'])
        self.assertEqual(snapshot(self.metadata), before)
        # The actual key gate must read metadata, not the keyless pinned source.
        result = self.preflight._build_activation_key(context)
        self.assertEqual(result.verdict, self.preflight.VERDICT_PASS, result.detail)

    def test_default_one_root_does_not_demand_native_authority(self):
        context = inputs.build_context(self.source)
        self.assertNotIn('source_binding', context)
        self.assertNotIn('metadata_root', context)
        self.assertEqual(context['source_tree'], str(self.source))

    def test_dirty_missing_or_incomplete_explicit_source_refuses(self):
        for source in (self.tmp / 'missing', ''):
            with self.subTest(source=source), self.assertRaises(inputs.GateInputError):
                self.context(source_root=source)
        (self.source / 'new.txt').write_text('dirty\n')
        with self.assertRaises(inputs.GateInputError): self.context()

    def test_missing_key_and_foreign_key_identity_refuse(self):
        path = self.run_dir / self.auth.KEY_FILENAME
        raw = path.read_bytes()
        path.rename(path.with_suffix('.held'))
        with self.assertRaises(inputs.GateInputError): self.context()
        path.write_bytes(raw)
        changed = json.loads(raw); changed['run_uid'] = 'ab999999'; path.write_text(json.dumps(changed))
        with self.assertRaises(inputs.GateInputError): self.context()

    def test_native_identity_mismatch_and_fanin_tamper_refuse(self):
        changed = dict(self.run_fm); changed['activation'] = 'ab999999'
        write_fm(self.metadata / ('vault/files/' + RUN + '.md'), changed)
        with self.assertRaises(inputs.GateInputError): self.context()
        write_fm(self.metadata / ('vault/files/' + RUN + '.md'), self.run_fm)
        manifest = json.loads(self.manifest_path.read_text()); manifest['rows'][0]['dev_spec_sha256'] = 'e' * 64
        self.manifest_path.write_text(json.dumps(manifest))
        with self.assertRaises(inputs.GateInputError): self.context()

    def test_slug_named_live_plan_uses_existing_canonical_identity(self):
        # Actual release plan f015a8996524 has this filename class.
        self.plan_path.rename(self.plan_path.with_name('release-plan-' + PLAN + '.md'))
        context = self.context()
        self.assertEqual(context['source_binding']['native_authority']['release_plan_uid'], PLAN)

    def test_same_head_member_edit_invalidates_preflight_and_restoration_matches(self):
        old = self.context()['source_binding']; self.evidence(old)
        changed = copy.deepcopy(self.member_fm); changed['status'] = 'locked'
        write_fm(self.member_path, changed)
        new = self.context()['source_binding']
        self.assertEqual(git(self.metadata, 'rev-parse', 'HEAD'), self.metadata_head)
        self.assertNotEqual(old['metadata_sha256'], new['metadata_sha256'])
        with self.assertRaises(ValueError):
            self.runner.require_clean_lock_static(self.run_dir, self.source_head, source_binding=new)
        write_fm(self.member_path, self.member_fm)
        self.assertEqual(self.context()['source_binding'], old)
        self.runner.require_clean_lock_static(self.run_dir, self.source_head, source_binding=old)

    def test_same_head_removing_criteria_cannot_reuse_stale_index_declaration(self):
        old = self.context()['source_binding']; self.evidence(old)
        changed = copy.deepcopy(self.member_fm); changed['acceptance_criteria'] = []
        write_fm(self.member_path, changed)
        new = self.context()['source_binding']
        self.assertNotEqual(new['metadata_sha256'], old['metadata_sha256'])
        with self.assertRaises(ValueError):
            self.runner.require_clean_lock_static(self.run_dir, self.source_head, source_binding=new)

    def test_legitimate_journal_append_and_preflight_write_do_not_stale_binding(self):
        old = self.context()['source_binding']; self.evidence(old)
        with self.journal.open('a') as handle:
            handle.write(json.dumps({'event': 'status_changed', 'trace_id': ACT, 'data': {'status': 'active'}}) + '\n')
        new = self.context()['source_binding']
        self.assertEqual(new, old)
        self.runner.require_clean_lock_static(self.run_dir, self.source_head, source_binding=new)

    def test_native_mint_prefix_tamper_still_refuses(self):
        rows = [json.loads(line) for line in self.journal.read_text().splitlines()]
        rows[1]['step'] = 'ab999999'
        self.journal.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        with self.assertRaises(inputs.GateInputError): self.context()

    def test_missing_nonce_refuses_without_repairing_metadata_during_preflight(self):
        path = self.run_dir / 'run.state.json'
        state = json.loads(path.read_text()); state.pop('run_nonce'); path.write_text(json.dumps(state))
        before = snapshot(self.metadata)
        with self.assertRaises(inputs.GateInputError): self.context()
        self.assertEqual(snapshot(self.metadata), before, 'read-only context repaired damaged run state')

    def test_evidence_reader_rejects_wrong_run_mixed_snapshot_and_latest_refusal(self):
        binding = self.context()['source_binding']; self.evidence(binding)
        changed = copy.deepcopy(binding); changed['native_authority']['release_pipeline_run_uid'] = 'ab999999'
        self.evidence(changed, gate_id='another-gate')
        with self.assertRaises(ValueError):
            self.runner.require_clean_lock_static(self.run_dir, self.source_head, source_binding=binding)
        self.evidence(binding, gate_id='another-gate')
        self.evidence(binding, verdict='refused')
        with self.assertRaises(ValueError):
            self.runner.require_clean_lock_static(self.run_dir, self.source_head, source_binding=binding)

    def test_shared_evidence_writer_preserves_exact_binding_and_legacy_absence(self):
        registry = self.preflight.build_registry()
        gate = registry.gates_for_phase('lock-static')[0]
        outcome = release_gates.GateOutcome(gate.gate_id, 'pass', 'isolated row-writer control')
        binding = self.context()['source_binding']
        release_gates.write_evidence(self.run_dir, 'lock-static', [outcome], registry,
                                    tree_commit=self.source_head, source_binding=binding)
        row = json.loads((self.run_dir / release_gates.PREFLIGHT_EVIDENCE_FILENAME).read_text().splitlines()[-1])
        self.assertEqual(row['source_binding'], binding)
        self.assertNotIn('source_binding', release_gates.evidence_row(gate, outcome, tree_commit=self.source_head))

    def test_runner_forwards_split_only_after_real_binding_check(self):
        binding = self.context()['source_binding']; self.evidence(binding)
        context = self.runner.RunContext(self.metadata, PLAN, self.run_dir, ACT,
                                         version='9.9.9', candidate_box=self.tmp / 'sealed-candidate',
                                         candidate_source_root=self.source)
        calls = []
        # This spy proves argv/admission sequencing only; no builder runs.
        def builder_spy(): calls.append(list(sys.argv)); return 0
        self.assertIsNone(self.runner._adapt_build_release(builder_spy, context))
        self.assertIn('--candidate-source-root', calls[0]); self.assertIn(str(self.source), calls[0])
        changed = copy.deepcopy(self.member_fm); changed['status'] = 'locked'; write_fm(self.member_path, changed)
        with self.assertRaises(ValueError): self.runner._adapt_build_release(builder_spy, context)
        self.assertEqual(len(calls), 1)


if __name__ == '__main__': unittest.main()
