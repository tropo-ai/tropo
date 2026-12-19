#!/usr/bin/env python3
"""The read observer and the lifecycle target accept an agent's `.crew/<slug>` clone (f015eb7acf96).

ONE-AGENT-ONE-CLONE (d2bb4dda v1.2.0) puts every co-resident agent in
`<parent>/.crew/<slug>`, while the session hook runs in the folder the human
launched from and records THAT as the observed root. Until 2026-09-13 both
observer-backed readers — `boot_reads.report` and `lifecycle_target.observed_session`
— compared the two with plain equality, so a clone boot got no read window and no
session binding, and once retirement read the same binding (the lifecycle repair,
f5b4fad56) a clone retire refused too. Three Talos boots and one retire paid it.

The cure is one predicate, `boot_reads.same_studio`, asked by both readers, with
the receipt journal staying at the observed home. Every case here builds a REAL
scratch primary with a bare origin and a REAL `git clone` under `.crew/<slug>`,
points the hook environment at the primary the way the SessionStart hook does,
and drives the shipped entry points from the clone: `report --begin`, a Read
observation of a clone file, the report itself, `bind`, `resolve` on the
binding, and `tropo-lineage.py retire` with no `--generation`.

Each case names the mutation that must turn it red.

    python3 -B vault/tools/tests/test_observer_clone_root_f015eb7acf96.py
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
from lib import boot_reads as br  # noqa: E402
from lib import lifecycle_target as lt  # noqa: E402

LINEAGE_TOOL = TOOLS / 'tropo-lineage.py'
SLUG = 'talos'
GEN = 'T1'
SESSION = 'session-clone-A'


def fixture_env():
    return {k: v for k, v in os.environ.items()
            if not k.startswith(('GIT_', 'TROPO_BOOT_READ_')) and k != 'CLAUDE_ENV_FILE'}


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True,
                          check=True, env=fixture_env())


def write(root, rel, content):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding='utf-8')
    return p


class CloneStudio(unittest.TestCase):
    """A primary with a bare origin, and its `.crew/talos` clone of that origin."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='observer-clone-')
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.origin = base / 'origin.git'
        git(base, 'init', '--bare', '-q', str(self.origin))
        self.primary = base / 'argo-os'
        self.primary.mkdir()
        git(self.primary, 'init', '-q')
        git(self.primary, 'config', 'user.email', 'fixture@example.invalid')
        git(self.primary, 'config', 'user.name', 'fixture')
        write(self.primary, 'x.md', 'one\ntwo\nthree\n')
        write(self.primary, 'y.md', 'other\n')
        git(self.primary, 'add', '-A')
        git(self.primary, 'commit', '-q', '-m', 'seed')
        git(self.primary, 'remote', 'add', 'origin', str(self.origin))
        git(self.primary, 'push', '-q', 'origin', 'HEAD:main')
        (base / '.crew').mkdir()
        self.clone = base / '.crew' / SLUG
        git(base, 'clone', '-q', str(self.origin), str(self.clone))
        self.envpatch = patch.dict(os.environ, {
            **fixture_env(),
            'TROPO_BOOT_READ_SESSION_ID': SESSION,
            'TROPO_BOOT_READ_ROOT': str(self.primary),
            'TROPO_BOOT_READ_HARNESS': 'claude'}, clear=True)
        self.envpatch.start()
        self.addCleanup(self.envpatch.stop)
        #: The SessionStart hook, as it runs: in the launch folder, before any agent.
        br.observe('session-start', dict(session_id=SESSION, cwd=str(self.primary),
                                          hook_event_name='SessionStart', source='startup'),
                   self.primary)
        self.manifest = 'manifest.md'
        write(self.clone, self.manifest,
              '## Boot Protocol\n<!-- tropo-boot-read {"id": "x", "path": "x.md", "applicability": "required"} -->\n'
              '<!-- tropo-boot-read {"id": "y", "path": "y.md", "applicability": "required"} -->\n')

    def report_args(self, root, **over):
        fields = dict(vault_root=str(root), harness='claude', session_id=None, receipt=None,
                      manifest=self.manifest, agent=None, begin=False, window_id=None, audit=False)
        fields.update(over)
        return argparse.Namespace(**fields)

    def journal_rows(self, root):
        path = br.receipt_path(root, SESSION)
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()] \
            if path.is_file() else []

    def cli(self, tool, *args, payload=None, env=None):
        return subprocess.run([sys.executable, '-B', str(TOOLS / tool), *args],
                              cwd=self.clone, env=env or os.environ.copy(),
                              input=json.dumps(payload) if payload is not None else '',
                              capture_output=True, text=True, timeout=30)

    def ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_actual_begin_read_report_bind_cli_round_trip(self):
        """Controlled native-shaped Read input; not a live harness observation."""
        common = ('--vault-root', str(self.clone), '--manifest', self.manifest, '--json')
        begin = self.ok(self.cli('tropo-boot-read-report.py', *common, '--begin'))
        self.assertEqual(begin['status'], 'begun')
        target = self.clone / 'x.md'
        payload = dict(session_id=SESSION, cwd=str(self.primary), hook_event_name='PostToolUse',
                       tool_name='Read', tool_use_id='cli-read', tool_input=dict(file_path=str(target)),
                       tool_response=dict(type='text', file=dict(content=target.read_text(),
                           startLine=1, numLines=3, totalLines=3, filePath=str(target))))
        read = self.cli('tropo-boot-read-observe.py', 'post-read', '--vault-root',
                        str(self.primary), payload=payload)
        self.assertEqual(read.returncode, 0, read.stderr)
        report = self.ok(self.cli('tropo-boot-read-report.py', *common,
                                 '--window-id', begin['window_id']))
        self.assertEqual((report['observed'], report['done'], report['due']), (1, 1, 2))
        gen = self.born(self.clone)
        run = self.activation_run(self.clone, gen)
        (self.clone / 'vault').mkdir(exist_ok=True)
        bound = self.ok(self.cli('tropo-compact-continue.py', '--studio', str(self.clone),
                                '--agent', SLUG, '--generation', gen, '--activation-run', run,
                                '--bind-session', '--json'))
        self.assertEqual(bound['status'], 'bound')
        self.assertEqual(bound['work_root'], str(self.clone))
        self.assertFalse(br.receipt_path(self.clone, SESSION).exists())
        self.assertEqual(sum(r['kind'] == 'generation_binding'
                             for r in self.journal_rows(self.primary)), 1)

    # -- the predicate ------------------------------------------------------

    def test_same_studio_admits_the_clone_and_nothing_else(self):
        """Mutation: return `observed == work` alone (the pre-fix equality)."""
        base = self.primary.parent
        self.assertTrue(br.same_studio(self.primary, self.primary))
        self.assertTrue(br.same_studio(self.primary, self.clone))
        self.assertTrue(br.same_studio(self.primary, self.clone, agent=SLUG))
        self.assertFalse(br.same_studio(self.primary, self.clone, agent='vela'),
                         "one agent's clone must not pass as another's")
        sibling = base / 'other'
        git(base, 'clone', '-q', str(self.origin), str(sibling))
        self.assertFalse(br.same_studio(self.primary, sibling), 'a sibling outside .crew/ is not admitted')
        foreign_origin = base / 'foreign.git'
        git(base, 'init', '--bare', '-q', str(foreign_origin))
        foreign = base / '.crew' / 'vela'
        git(base, 'clone', '-q', str(self.origin), str(foreign))
        git(foreign, 'remote', 'set-url', 'origin', str(foreign_origin))
        self.assertFalse(br.same_studio(self.primary, foreign),
                         'a .crew clone of a different origin is not this Studio')
        elsewhere = base / 'elsewhere' / '.crew' / SLUG
        elsewhere.parent.mkdir(parents=True)
        git(base, 'clone', '-q', str(self.origin), str(elsewhere))
        self.assertFalse(br.same_studio(self.primary, elsewhere),
                         "a .crew clone beside a different parent is not this Studio's")
        self.assertFalse(br.same_studio(self.primary, self.primary / 'vault'), 'a subfolder is not admitted')

    # -- the read observer, from the clone ---------------------------------

    def test_a_begin_from_the_clone_journals_at_the_observed_home(self):
        """Before: `root differs from hook environment`. Now the window opens, the
        journal stays under the PRIMARY (where the hook wrote session_start), the
        begin row names the clone as its work root, and nothing is written under
        the clone. Mutation: journal at the work root instead of the home."""
        result = br.report(self.report_args(self.clone, begin=True))
        self.assertEqual(result['status'], 'begun')
        rows = self.journal_rows(self.primary)
        begins = [r for r in rows if r['kind'] == 'begin']
        self.assertEqual(len(begins), 1)
        self.assertEqual(begins[0]['work_root'], str(self.clone))
        self.assertEqual(begins[0]['root'], str(self.primary))
        self.assertFalse((self.clone / '.tropo' / 'flags').exists(), 'the clone grew a journal of its own')

    def test_reads_of_clone_files_are_observed_and_reported_from_the_clone(self):
        """The PostToolUse hook runs in the launch folder with the primary as its
        root, and the agent reads files INSIDE the clone by absolute path. The
        observation resolves the path against the window's work root, and the
        report from the clone counts it. Mutation: resolve against the hook's
        root alone (the read raises, nothing is recorded, the report reads 0/2)."""
        token = br.report(self.report_args(self.clone, begin=True))['window_id']
        target = self.clone / 'x.md'
        raw = target.read_text(encoding='utf-8')
        payload = dict(session_id=SESSION, cwd=str(self.primary), hook_event_name='PostToolUse',
                       tool_name='Read', tool_use_id='t1',
                       tool_input=dict(file_path=str(target)),
                       tool_response=dict(type='text', file=dict(
                           content=raw, startLine=1, numLines=3, totalLines=3, filePath=str(target))))
        self.assertEqual(br.observe('post-read', payload, self.primary), 'Read observation recorded')
        reads = [r for r in self.journal_rows(self.primary) if r['kind'] == 'read']
        self.assertEqual([r['path'] for r in reads], ['x.md'])
        self.assertEqual(reads[0]['coverage'], 'verified')
        result = br.report(self.report_args(self.clone, window_id=token))
        self.assertEqual(result['observed'], 1)
        self.assertEqual(result['done'], 1)
        self.assertEqual(result['due'], 2)
        by_id = {item['id']: item['status'] for item in result['items']}
        self.assertEqual(by_id['x'], br.STATUS_FULL)
        self.assertEqual(by_id['y'], br.STATUS_SKIPPED)

    def test_the_primary_is_unchanged_and_a_stranger_is_still_refused(self):
        """The resident's own boot behaves exactly as before, and a folder that is
        neither the primary nor its `.crew` clone still gets the old refusal."""
        write(self.primary, self.manifest, (self.clone / self.manifest).read_text(encoding='utf-8'))
        result = br.report(self.report_args(self.primary, begin=True))
        self.assertEqual(result['status'], 'begun')
        begins = [r for r in self.journal_rows(self.primary) if r['kind'] == 'begin']
        self.assertNotIn('work_root', begins[-1], 'a begin from the primary names no separate work root')
        stranger = self.primary.parent / 'other'
        git(self.primary.parent, 'clone', '-q', str(self.origin), str(stranger))
        write(stranger, self.manifest, (self.clone / self.manifest).read_text(encoding='utf-8'))
        with self.assertRaisesRegex(ValueError, 'root differs from hook environment'):
            br.report(self.report_args(stranger, begin=True))

    # -- the lifecycle target, from the clone ------------------------------

    def activation_run(self, root, generation=GEN, complete=True):
        run_dir = root / 'playbook-runs' / f'agent-activation-{SLUG}-{generation.lower()}-2026-09-13'
        run_dir.mkdir(parents=True, exist_ok=True)
        rows = [dict(event='run_created', run_uid='b2f05647', agent=SLUG, generation=generation,
                     vault_root=str(root), timestamp='2026-09-13T01:05:40Z', status='active'),
                dict(event='activation_entry_opened', generation=generation, timestamp='2026-09-13T01:05:40Z')]
        if complete:
            rows.append(dict(event='milestone_fired', milestone='Talos Active', group='Group 5',
                             timestamp='2026-09-13T01:08:00Z', run_status='complete'))
        (run_dir / 'run.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
        return run_dir.relative_to(root).as_posix()

    def born(self, root):
        out = subprocess.run([sys.executable, str(LINEAGE_TOOL), '--root', str(root), 'born',
                              '--agent', SLUG, '--by', 'mike', '--model', 'test-sleeve'],
                             # f0155e5606f1 (talos-t135, 2026-12-16): the harness was launched in the primary, as its
                             # SessionStart hook would say; a crew clone may not be written without that.
                             capture_output=True, text=True,
                             env={**fixture_env(), 'TROPO_BOOT_READ_ROOT': str(self.primary)}, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)['generation']

    def test_the_session_binds_from_the_clone_and_resolves_on_the_binding(self):
        """`observed_session(clone)` finds the primary's journal; `bind` writes the
        generation binding there; `resolve(use_binding=True)` — the retire path —
        answers the bound generation with identity_basis observed-session-binding.
        Mutation: `observed_journal` requires equality with the hook root."""
        self.assertEqual(lt.observed_session(self.clone), SESSION)
        gen = self.born(self.clone)
        run = self.activation_run(self.clone, gen)
        bound = lt.bind(self.clone, SLUG, gen, run)
        self.assertEqual(bound['status'], 'bound')
        rows = self.journal_rows(self.primary)
        self.assertEqual([r['generation'] for r in rows if r['kind'] == 'generation_binding'], [gen])
        #: The lifecycle LOCK is per work root and belongs under the clone; the
        #: receipt JOURNAL is per session and stays at the observed home.
        self.assertFalse(br.receipt_path(self.clone, SESSION).exists(),
                         'the clone grew a receipt journal of its own')
        identity = lt.resolve(self.clone, SLUG, None, use_binding=True)
        self.assertEqual(identity['gen'], gen)
        self.assertEqual(identity['identity_basis'], 'observed-session-binding')
        self.assertEqual(identity['activation_run']['path'], run)

    def test_another_agents_clone_cannot_bind_this_agents_generation(self):
        """The slug check: Vela's clone, same origin, asks to bind Talos. Refused.
        Mutation: drop the `agent` check in `same_studio`."""
        base = self.primary.parent
        vela = base / '.crew' / 'vela'
        git(base, 'clone', '-q', str(self.origin), str(vela))
        # f0155e5606f1 (talos-t135, 2026-12-16): the guard now refuses a talos birth in vela's folder, so the record this
        # case needs there is written directly.
        gen = 'T1'
        write(vela, f'agents/{SLUG}/lineage.jsonl', json.dumps({'t': 'born', 'gen': gen, 'at': '2026-09-13T01:00:00Z', 'by': 'mike'}) + '\n')
        run = self.activation_run(vela, gen)
        with self.assertRaisesRegex(lt.TargetError, 'observed session/root'):
            lt.bind(vela, SLUG, gen, run)
        self.assertEqual([r for r in self.journal_rows(self.primary) if r['kind'] == 'generation_binding'], [])

    def test_retire_from_the_clone_needs_no_explicit_generation(self):
        """The refusal T75 hit, through the real tool: `tropo-lineage.py retire
        --agent talos --letter …` from the clone, with no `--generation`, on a
        session bound from the clone. Before: `unsupported or mismatched observed
        session/root`. Now the lineage line lands on the binding's generation and
        the letter is placed. Mutation: any of the above."""
        gen = self.born(self.clone)
        run = self.activation_run(self.clone, gen)
        lt.bind(self.clone, SLUG, gen, run)
        letter = write(self.clone, 'letter.md', '# to the successor\n')
        out = subprocess.run([sys.executable, str(LINEAGE_TOOL), '--root', str(self.clone), 'retire',
                              '--agent', SLUG, '--letter', str(letter), '--note', 'clone retire'],
                             capture_output=True, text=True, env=os.environ.copy(), timeout=60)
        self.assertEqual(out.returncode, 0, f'stdout={out.stdout}\nstderr={out.stderr}')
        result = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(result['generation'], gen)
        self.assertEqual(result['identity_basis'], 'observed-session-binding')
        self.assertTrue((self.clone / 'agents' / SLUG / 'transfers' / f'{gen}.md').is_file())
        lineage = (self.clone / 'agents' / SLUG / 'lineage.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual(json.loads(lineage[-1])['t'], 'retired')


class NativePreCompact(unittest.TestCase):
    """Actual CLI, controlled native payload, isolated clone and launch journal.

    This is fixture evidence, never a claim that Codex emitted Claude hooks.
    """
    cli = CloneStudio.cli
    ok = CloneStudio.ok
    born = CloneStudio.born
    activation_run = CloneStudio.activation_run
    journal_rows = CloneStudio.journal_rows

    def setUp(self):
        CloneStudio.setUp(self)
        from test_compact_continue import ContinueFixture
        from types import SimpleNamespace
        self.gen = self.born(self.clone)
        self.run = self.activation_run(self.clone, self.gen)
        (self.primary / 'agents').mkdir()
        (self.clone / '.tropo-studio/registries').mkdir(parents=True)
        ContinueFixture.write_registry(SimpleNamespace(root=self.clone))
        dest = self.clone / 'vault/tools'
        shutil.copytree(TOOLS / 'lib', dest / 'lib')
        for name in (*ContinueFixture.TOOL_SET, 'tropo-precompact-snapshot.py',
                     'tropo-boot-read-report.py', 'tropo-boot-read-observe.py'):
            shutil.copy2(TOOLS / name, dest / name)
        self.bound = lt.bind(self.clone, SLUG, self.gen, self.run)
        # Real successor birth and activation; the old session must remain G1.
        self.successor = self.born(self.clone)
        self.successor_run = self.activation_run(self.clone, self.successor)
        self.other = self.primary.parent / '.crew/vela'
        git(self.primary.parent, 'clone', '-q', str(self.origin), str(self.other))
        write(self.other, 'agents/vela/lineage.jsonl', '{"t":"born","gen":"V1"}\n')
        write(self.primary, 'agents/talos/lineage.jsonl',
              (self.clone / 'agents/talos/lineage.jsonl').read_text())
        self.primary_run = self.activation_run(self.primary, self.gen)
        self.payload = dict(session_id=SESSION, cwd=str(self.primary), hook_event_name='PreCompact',
                            transcript_path='/controlled-fixture/transcript.jsonl',
                            trigger='auto', custom_instructions='')

    def fingerprints(self):
        from test_compact_continue import tree_fingerprint
        return {str(root): tree_fingerprint(root) for root in (self.primary, self.clone, self.other)}

    def snapshot(self, **payload_changes):
        return self.cli('tropo-precompact-snapshot.py', '--studio', str(self.primary), '--json',
                        payload=dict(self.payload, **payload_changes))

    def edit_binding(self, **fields):
        path = br.receipt_path(self.primary, SESSION)
        data = self.journal_rows(self.primary)
        row = next(r for r in data if r['kind'] == 'generation_binding')
        row.update(fields)
        path.write_text(''.join(json.dumps(r) + '\n' for r in data))

    def refuse_without_writes(self, **payload_changes):
        before = self.fingerprints()
        result = self.snapshot(**payload_changes)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        # The wording gained a clause when f015cdfd8a8a added attempt
        # recording; 'wrote nothing' is still the head of it, and it is
        # still TRUE for this case — a mismatched invocation resolves no
        # target, so there is nowhere attributable to record an attempt
        # and none is written. The fingerprint assertion below is what
        # actually holds that line.
        self.assertIn('degraded, wrote nothing', result.stderr)
        self.assertEqual(self.fingerprints(), before)
        return result

    def test_native_primary_hook_writes_clone_and_recovery_uses_same_run(self):
        before = self.fingerprints()
        body = self.ok(self.snapshot())
        self.assertEqual((body['generation'], body['latest_generation']), (self.gen, self.successor))
        self.assertEqual(body['run_identity_hash'], self.bound['run_identity_hash'])
        self.assertEqual(body['activation_run'], self.run)
        self.assertEqual(body['trigger'], 'auto')
        target = self.clone / self.run / 'continuation/precompact-snapshot.json'
        self.assertEqual(json.loads(target.read_text()), body)
        self.assertFalse((self.primary / self.run / 'continuation').exists())
        self.assertFalse((self.clone / self.successor_run / 'continuation').exists())
        after = self.fingerprints()
        self.assertEqual(before[str(self.primary)], after[str(self.primary)])
        self.assertEqual(before[str(self.other)], after[str(self.other)])
        changed = {p for p in set(before[str(self.clone)]) | set(after[str(self.clone)])
                   if before[str(self.clone)].get(p) != after[str(self.clone)].get(p)}
        self.assertEqual(changed, {self.run + '/continuation/precompact-snapshot.json',
                                   self.run + '/continuation/recovery.lock'})
        packet = self.ok(self.cli('tropo-compact-continue.py', '--studio', str(self.clone),
                                 '--agent', SLUG, '--json'))
        self.assertEqual(packet['generation'], self.gen)
        self.assertTrue(packet['same_session'])
        self.assertTrue(packet['same_generation'])
        self.assertEqual(packet['snapshot']['data']['run_identity_hash'], body['run_identity_hash'])
        self.assertEqual(packet['snapshot']['data']['activation_run'], self.run)
        after = self.fingerprints()
        self.assertEqual(before[str(self.primary)], after[str(self.primary)])
        self.assertEqual(before[str(self.other)], after[str(self.other)])
        successor_prefix = self.successor_run + '/'
        self.assertEqual({p: v for p, v in before[str(self.clone)].items() if p.startswith(successor_prefix)},
                         {p: v for p, v in after[str(self.clone)].items() if p.startswith(successor_prefix)})
        self.assertEqual(before[str(self.clone)]['agents/talos/lineage.jsonl'],
                         after[str(self.clone)]['agents/talos/lineage.jsonl'])

    def test_wrong_session_root_and_subagent_refuse_without_writes(self):
        for changes in (dict(session_id='unobserved'), dict(cwd=str(self.clone)),
                        dict(agent_id='child'), dict(hook_event_name='PostToolUse')):
            with self.subTest(changes=changes):
                self.refuse_without_writes(**changes)

    def test_native_payload_can_resolve_without_hook_environment(self):
        result = self.cli('tropo-precompact-snapshot.py', '--studio', str(self.primary), '--json',
                          payload=self.payload, env=fixture_env())
        body = self.ok(result)
        self.assertEqual(body['generation'], self.gen)
        self.assertEqual(body['run_identity_hash'], self.bound['run_identity_hash'])
        self.assertTrue((self.clone / self.run / 'continuation/precompact-snapshot.json').is_file())
        self.assertFalse((self.primary / self.run / 'continuation').exists())

    def test_another_valid_session_cannot_replace_environment_session(self):
        other_session = 'another-observed-session'
        br.observe('session-start', dict(session_id=other_session, cwd=str(self.primary),
                                         hook_event_name='SessionStart'), self.primary)
        with patch.dict(os.environ, {'TROPO_BOOT_READ_SESSION_ID': other_session}):
            lt.bind(self.clone, SLUG, self.gen, self.run)
        self.assertIn('hook session mismatch',
                      self.refuse_without_writes(session_id=other_session).stderr)

    def test_foreign_origin_rejected_after_binding(self):
        git(self.clone, 'remote', 'set-url', 'origin', str(self.primary.parent / 'foreign.git'))
        self.refuse_without_writes()

    def test_bound_other_agent_clone_and_invalid_slug_refuse(self):
        for fields in (dict(work_root=str(self.other)), dict(agent='vela'), dict(agent='../talos')):
            with self.subTest(fields=fields):
                self.edit_binding(**dict(self.bound, **fields))
                self.refuse_without_writes()

    def test_stale_generation_run_and_hash_refuse(self):
        for fields in (dict(generation='G999'), dict(activation_run=self.successor_run),
                       dict(run_identity_hash='changed'), dict(work_root='../talos')):
            with self.subTest(fields=fields):
                self.edit_binding(**dict(self.bound, **fields))
                self.refuse_without_writes()

    def test_conflicting_root_binding_refuses(self):
        with br.journal(self.primary, SESSION) as (rows, append):
            row = {k: self.bound[k] for k in ('agent', 'generation', 'activation_run', 'run_identity_hash')}
            append('generation_binding', **row, work_root=str(self.primary))
        self.assertIn('conflicting generation bindings', self.refuse_without_writes().stderr)

    def test_old_clone_binding_does_not_guess_from_slug_or_window(self):
        path = br.receipt_path(self.primary, SESSION)
        rows = self.journal_rows(self.primary)
        next(r for r in rows if r['kind'] == 'generation_binding').pop('work_root')
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        self.refuse_without_writes()
        with br.journal(self.primary, SESSION) as (_, append):
            append('begin', window_id='old-clone-window', work_root=str(self.clone))
        self.assertIn('missing work root', self.refuse_without_writes().stderr)

    def test_conflicting_bind_does_not_mutate_journal(self):
        before = br.receipt_path(self.primary, SESSION).read_bytes()
        fields = {k: self.bound[k] for k in ('agent', 'generation', 'activation_run', 'run_identity_hash')}
        with self.assertRaisesRegex(ValueError, 'conflicting generation binding'):
            br.bind_generation(self.primary, SESSION, fields)
        self.assertEqual(br.receipt_path(self.primary, SESSION).read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
