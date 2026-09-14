#!/usr/bin/env python3
"""Real lifecycle CLIs in throwaway Studios; no production lifecycle writes."""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
if __package__:
    from .test_compact_continue import ContinueFixture, TOOLS, CC, fixture_env
else:
    from test_compact_continue import ContinueFixture, TOOLS, CC, fixture_env

class Fixture(unittest.TestCase):
    def setUp(self):
        self.fx = ContinueFixture(gen='T70')
        self.addCleanup(self.fx.close)
        self.root = self.fx.root
        self.env = fixture_env()
        for name in ('tropo-precompact-snapshot.py', 'tropo-boot-read-observe.py', 'tropo-retire-driver.py'):
            if (TOOLS / name).exists():
                shutil.copy2(TOOLS / name, self.root / 'vault/tools' / name)
        self.run70 = self.run_path('T70')
        self.entry = self.root / 'vault/agents/3031ffa3.md'
        self.entry.write_text(self.entry.read_text().replace('model: fixture-sleeve', 'generation: T70\nstatus: active\nmodel: original'))
    def run_path(self, gen):
        return f'playbook-runs/agent-activation-talos-{gen}-2026-08-12'
    def cli(self, name, *args, env=None, payload=None):
        return subprocess.run([sys.executable, '-B', str(self.root / 'vault/tools' / name), *args],
                              cwd=self.root, env=env or self.env, input=json.dumps(payload) if payload is not None else '',
                              text=True, capture_output=True, timeout=30)
    def ok(self, p):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.loads(p.stdout)
    def birth71(self):
        self.assertEqual(self.ok(self.cli('tropo-lineage.py','--root',str(self.root),'born','--agent','talos','--by','mike','--model','successor'))['generation'],'T71')
        self.fx.write_activation_run(gen='T71',run_uid='run-bbbb')
    def retire(self, gen='T70', *extra):
        return self.cli('tropo-lineage.py','--root',str(self.root),'retire','--agent','talos','--generation',gen,*extra)
    def recover(self, gen='T70', *extra, env=None):
        return self.cli('tropo-compact-continue.py','--studio',str(self.root),'--agent','talos','--generation',gen,'--activation-run',self.run_path(gen),'--json',*extra,env=env)
    def snapshot(self, gen='T70'):
        return self.cli('tropo-precompact-snapshot.py','--studio',str(self.root),'--agent','talos','--generation',gen,'--activation-run',self.run_path(gen),'--json')
    def artifact(self, gen, name):
        return self.root / self.run_path(gen) / 'continuation' / name
    def lineage(self):
        return [json.loads(s) for s in (self.root/'agents/talos/lineage.jsonl').read_text().splitlines()]
    def observer(self, session='native-session'):
        # Actual SessionStart observer production entrypoint, environment output consumed as the harness does.
        observer = next((TOOLS / n for n in ('tropo-boot-read-observe.py','tropo-observe-boot-read.py') if (TOOLS/n).is_file()),None)
        self.assertIsNotNone(observer)
        shutil.copy2(observer,self.root/'vault/tools'/observer.name)
        envfile=self.root/'claude-env'; env=dict(self.env,CLAUDE_ENV_FILE=str(envfile))
        p=self.cli(observer.name,'session-start','--vault-root',str(self.root),env=env,
                   payload=dict(session_id=session,cwd=str(self.root),hook_event_name='SessionStart',source='startup'))
        self.assertEqual(p.returncode,0,p.stderr)
        import shlex
        env=dict(self.env)
        for line in envfile.read_text().splitlines():
            key,value=line.removeprefix('export ').split('=',1);env[key]=shlex.split(value)[0]
        return env
    def bind(self,env,gen='T70'):
        return self.cli('tropo-compact-continue.py','--studio',str(self.root),'--agent','talos','--generation',gen,'--activation-run',self.run_path(gen),'--bind-session',env=env)

class TargetResolution(Fixture):
    def test_bare_target_is_read_only_and_explicit_target_succeeds(self):
        self.birth71(); before=self.fx.lineage_bytes(); entry=self.entry.read_bytes()
        p=self.cli('tropo-lineage.py','--root',str(self.root),'retire','--agent','talos')
        self.assertNotEqual(p.returncode,0);self.assertIn('--generation',p.stderr)
        p=self.cli('tropo-compact-continue.py','--studio',str(self.root),'--agent','talos','--json')
        self.assertEqual(p.returncode,2);self.assertIn('target needed',p.stdout)
        self.assertEqual(before,self.fx.lineage_bytes());self.assertEqual(entry,self.entry.read_bytes())
        self.assertFalse(self.artifact('T70','pending.json').exists())
        packet=self.ok(self.recover());self.assertEqual(packet['generation'],'T70')
        self.assertEqual(packet['identity']['latest_generation'],'T71');self.assertFalse(packet['same_session']);self.assertFalse(packet['same_generation'])
        self.assertEqual(packet['identity']['identity_basis'],'explicit-target')
    def test_run_identity_cross_root_and_ambiguity(self):
        p=self.recover('T70','--activation-run','../outside');self.assertEqual(p.returncode,2)
        self.fx.write_activation_run(gen='T70',suffix='duplicate',run_uid='other-run')
        p=self.cli('tropo-compact-continue.py','--agent','talos','--generation','T70','--studio',str(self.root),'--json')
        self.assertEqual(p.returncode,2);self.assertIn('ambiguous',p.stdout)
        self.assertEqual(self.ok(self.recover())['generation'],'T70')
    def test_missing_target_control_mutation_and_restoration(self):
        self.birth71(); tool=self.root/'vault/tools/lib/lifecycle_target.py'; source=tool.read_text()
        missing="    if not generation:\n        raise TargetError"
        self.assertIn(missing,source)
        def probe():
            return self.cli('tropo-compact-continue.py','--studio',str(self.root),'--agent','talos','--json')
        self.assertEqual(probe().returncode,2)
        tool.write_text(source.replace(missing,"    if not generation:\n        generation = available[-1]\n    if not generation:\n        raise TargetError"))
        self.assertEqual(self.ok(probe())['generation'],'T71')
        tool.write_text(source);self.assertEqual(probe().returncode,2)

    def test_discovered_symlink_cannot_escape_activation_root(self):
        original = self.root / self.run70
        outside = self.root / 'outside-run'
        original.rename(outside)
        original.symlink_to(outside, target_is_directory=True)
        p = self.cli('tropo-compact-continue.py', '--studio', str(self.root),
                     '--agent', 'talos', '--generation', 'T70', '--json')
        self.assertEqual(p.returncode, 2)
        self.assertIn('activation run', p.stdout)
        self.assertFalse((outside / 'continuation').exists())
        original.unlink(); outside.rename(original)
        self.assertEqual(self.ok(self.recover())['generation'], 'T70')

class LateRetirement(Fixture):
    def test_t70_close_preserves_successor_and_repeats_once(self):
        self.birth71(); entry=self.entry.read_bytes(); letter=self.root/'letter.md';letter.write_text('T70 authentic letter')
        first=self.ok(self.retire('T70','--letter',str(letter)));second=self.ok(self.retire('T70','--letter',str(letter)))
        self.assertFalse(first['already_retired']);self.assertTrue(second['already_retired'])
        self.assertEqual(first['retired_at'],second['retired_at']);self.assertEqual(self.entry.read_bytes(),entry)
        self.assertEqual(len([r for r in self.lineage() if r['t']=='retired']),1)
        self.assertFalse((self.root/'agents/talos/transfers/T71.md').exists())
        letter.write_text('conflicting');self.assertNotEqual(self.retire('T70','--letter',str(letter)).returncode,0)
        self.assertEqual((self.root/'agents/talos/transfers/T70.md').read_text(),'T70 authentic letter')
        self.assertEqual(self.ok(self.cli('tropo-lineage.py','--root',str(self.root),'born','--agent','talos','--by','mike'))['generation'],'T72')
    def test_letterless_close_can_recover_practice(self):
        self.ok(self.retire());before=self.fx.lineage_bytes();letter=self.root/'late.md';letter.write_text('late practice')
        self.ok(self.retire('T70','--letter',str(letter)));self.ok(self.retire('T70','--letter',str(letter)))
        self.assertEqual(before,self.fx.lineage_bytes())
        evidence=self.root/'agents/talos/transfers/T70.practice.jsonl'
        self.assertEqual(len(evidence.read_text().splitlines()),1)
    def test_durable_close_crash_retry_repairs_only_own_projection(self):
        for successor in (False,True):
            with self.subTest(successor=successor):
                if successor:
                    self.tearDown_case()
                    self.setUp()
                tool=self.root/'vault/tools/tropo-lineage.py';source=tool.read_text()
                needle='        append(path, record)\n    elif letter_ref'
                self.assertIn(needle,source)
                tool.write_text(source.replace(needle,'        append(path, record)\n        os._exit(91)\n    elif letter_ref'))
                self.assertEqual(self.retire().returncode,91);retired=self.lineage()[-1];tool.write_text(source)
                self.assertIn('status: active',self.entry.read_text())
                if successor:self.birth71()
                entry=self.entry.read_bytes(); result=self.ok(self.retire())
                self.assertEqual(result['retired_at'],retired['at']);self.assertTrue(result['already_retired'])
                if successor:self.assertEqual(self.entry.read_bytes(),entry)
                else:self.assertIn('status: retired',self.entry.read_text());self.assertIn(retired['at'],self.entry.read_text())
                self.assertEqual(len([r for r in self.lineage() if r['t']=='retired']),1)
    def tearDown_case(self):
        self.fx.close()

    def test_lagging_entry_is_reported_as_drift_without_projection(self):
        self.birth71()
        self.entry.write_text(self.entry.read_text().replace('generation: T71', 'generation: T70'))
        before = self.entry.read_bytes()
        result = self.ok(self.retire())
        self.assertIn('drift:', result['projection'])
        self.assertEqual(before, self.entry.read_bytes())

    def test_removing_projection_guard_changes_successor_control(self):
        self.birth71(); before = self.entry.read_bytes()
        script = self.root / 'vault/tools/tropo-lineage.py'; source = script.read_text()
        needle = "    if live['latest_generation'] == gen and entry_gen == gen:"
        self.assertIn(needle, source)
        script.write_text(source.replace(needle, '    if True:'))
        self.ok(self.retire())
        self.assertNotEqual(before, self.entry.read_bytes())
        self.assertIn('status: retired', self.entry.read_text())
        script.write_text(source); self.entry.write_bytes(before)
        self.ok(self.retire())
        self.assertEqual(before, self.entry.read_bytes())

class LifecycleRaces(Fixture):
    def test_simultaneous_born_and_duplicate_close(self):
        script=self.root/'vault/tools/tropo-lineage.py'
        commands=[['born','--agent','talos','--by','mike'],['retire','--agent','talos','--generation','T70'],['retire','--agent','talos','--generation','T70']]
        procs=[subprocess.Popen([sys.executable,'-B',str(script),'--root',str(self.root),*c],cwd=self.root,env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for c in commands]
        for p in procs:
            out,err=p.communicate(timeout=30);self.assertEqual(p.returncode,0,out+err)
        self.assertEqual(len([r for r in self.lineage() if r['t']=='retired']),1)
        self.assertIn('generation: T71',self.entry.read_text());self.assertIn('status: active',self.entry.read_text())
    def test_retire_wins_between_attest_preview_and_write(self):
        self.ok(self.recover());tool=self.root/'vault/tools/tropo-compact-continue.py';source=tool.read_text()
        ready=self.root/'ready';release=self.root/'release'
        injected=f"    Path({str(ready)!r}).touch()\n    while not Path({str(release)!r}).exists():\n        time.sleep(.01)\n"
        # Instrument only timing, retaining the real resolver, locks, CLI and writes.
        start=source.index('def attest_reads');prefix=source[:start];body=source[start:]
        body=body.replace('    lifecycle = targets.lifecycle_lock(root, slug)',injected+'    lifecycle = targets.lifecycle_lock(root, slug)',1);tool.write_text(prefix+body)
        p=subprocess.Popen([sys.executable,'-B',str(tool),'--studio',str(self.root),'--agent','talos','--generation','T70','--attest','--json'],cwd=self.root,env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        deadline=time.time()+10
        while not ready.exists() and time.time()<deadline:time.sleep(.01)
        self.assertTrue(ready.exists());self.ok(self.retire());release.touch();out,err=p.communicate(timeout=20)
        self.assertEqual(p.returncode,2,out+err);self.assertIn('RETIRED',out)
        self.assertFalse(self.artifact('T70','attestation.md').exists())
    def test_attest_wins_before_retirement(self):
        self.ok(self.recover())
        script = self.root / 'vault/tools/tropo-compact-continue.py'; source = script.read_text()
        ready = self.root / 'attest-locked'; release = self.root / 'attest-release'
        needle = '        write_attestation(root, slug, identity, packet.read_list, packet.continuation_uid)'
        barrier = (f"        Path({str(ready)!r}).touch()\n"
                   f"        while not Path({str(release)!r}).exists():\n            time.sleep(.01)\n")
        self.assertIn(needle, source); script.write_text(source.replace(needle, barrier + needle))
        attest = subprocess.Popen([sys.executable, '-B', str(script), '--studio', str(self.root),
            '--agent', 'talos', '--generation', 'T70', '--attest', '--json'], cwd=self.root,
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 10
        while not ready.exists() and time.time() < deadline: time.sleep(.01)
        self.assertTrue(ready.exists())
        close = subprocess.Popen([sys.executable, '-B', str(self.root / 'vault/tools/tropo-lineage.py'),
            '--root', str(self.root), 'retire', '--agent', 'talos', '--generation', 'T70'],
            cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(.1); self.assertIsNone(close.poll(), 'retirement crossed the attestation lifecycle lock')
        release.touch()
        out, err = attest.communicate(timeout=20); self.assertEqual(attest.returncode, 0, out + err)
        self.assertEqual(json.loads(out)['status'], 'attested')
        out, err = close.communicate(timeout=20); self.assertEqual(close.returncode, 0, out + err)
        before = self.artifact('T70', 'attestation.md').read_bytes()
        self.assertEqual(self.recover('T70', '--attest').returncode, 2)
        self.assertEqual(before, self.artifact('T70', 'attestation.md').read_bytes())

    def test_removing_serialization_admits_duplicate_closes(self):
        script = self.root / 'vault/tools/tropo-lineage.py'; source = script.read_text()
        ready = self.root / 'close-ready'; release = self.root / 'close-release'
        needle = '        append(path, record)\n    elif letter_ref'
        barrier = (f"        if not Path({str(ready)!r}).exists():\n"
                   f"            Path({str(ready)!r}).touch()\n"
                   f"            while not Path({str(release)!r}).exists():\n                __import__('time').sleep(.01)\n")
        instrumented = source.replace(needle, barrier + needle)
        self.assertNotEqual(source, instrumented)
        # Only remove the lifecycle serialization mechanism; all authority and append code remains real.
        script.write_text(instrumented.replace('@serialized\ndef cmd_retire', 'def cmd_retire'))
        command = [sys.executable, '-B', str(script), '--root', str(self.root), 'retire', '--agent', 'talos', '--generation', 'T70']
        first = subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 10
        while not ready.exists() and time.time() < deadline: time.sleep(.01)
        self.assertTrue(ready.exists())
        second = subprocess.run(command, cwd=self.root, env=self.env, text=True, capture_output=True, timeout=20)
        self.assertEqual(second.returncode, 0, second.stderr); release.touch()
        out, err = first.communicate(timeout=20); self.assertEqual(first.returncode, 0, out + err)
        self.assertEqual(len([r for r in self.lineage() if r['t'] == 'retired']), 2)
        script.write_text(source)
        before = self.fx.lineage_bytes(); self.ok(self.retire()); self.assertEqual(before, self.fx.lineage_bytes())

class RecoveryIsolation(Fixture):
    def test_interleaved_snapshot_continue_attest_stays_on_run(self):
        snapshot70=self.ok(self.snapshot());self.assertNotIn('continuation_uid',snapshot70)
        first=self.ok(self.recover());self.birth71();self.ok(self.snapshot('T71'));self.ok(self.recover('T71'))
        successor=self.artifact('T71','precompact-snapshot.json').read_bytes()
        result=self.ok(self.recover('T70','--attest'));self.assertEqual(result['continuation_uid'],first['continuation_uid'])
        self.assertEqual(result['generation'],'T70');self.assertEqual(result['identity']['sleeve'],'fixture')
        consumed=json.loads(self.artifact('T70','precompact-snapshot.json').read_text())
        self.assertEqual(consumed['consumed_by'],first['continuation_uid'])
        self.assertEqual(successor,self.artifact('T71','precompact-snapshot.json').read_bytes())
        self.ok(self.recover('T71','--attest'))
        for gen in ('T70','T71'):
            att=self.artifact(gen,'attestation.md').read_text();self.assertIn('"generation": "'+gen+'"',att)
    def test_legacy_artifacts_and_successor_attestation_are_not_authority(self):
        old=self.root/'agents/talos/.tropo-capsule/workspace/precompact-snapshot.json';old.parent.mkdir(parents=True);old.write_text('{"generation":"T71"}')
        governed=self.root/'agents/talos/talos-compact-continue-activation.md';governed.write_text('---\nuid: preserved\n---\nlegacy governed bytes\n')
        before=(old.read_bytes(),governed.read_bytes());packet=self.ok(self.recover());self.assertFalse(packet['snapshot']['present'])
        self.ok(self.recover('T70','--attest'));self.assertEqual(before,(old.read_bytes(),governed.read_bytes()))
    def test_cross_run_artifact_is_rejected(self):
        self.ok(self.snapshot());self.birth71();self.ok(self.snapshot('T71'))
        self.artifact('T70','precompact-snapshot.json').write_bytes(self.artifact('T71','precompact-snapshot.json').read_bytes())
        p=self.recover();self.assertEqual(p.returncode,2);self.assertIn('snapshot identity',p.stdout)

    def test_prior_continuation_attestation_is_not_current_proof(self):
        first = self.ok(self.recover()); self.ok(self.recover('T70', '--attest'))
        second = self.ok(self.recover())
        self.assertNotEqual(first['continuation_uid'], second['continuation_uid'])
        self.assertEqual(second['status'], 'continued-pending-attest')
        self.assertGreater(second['reads_outstanding'], 0)
        script = self.root / 'vault/tools/tropo-compact-continue.py'; source = script.read_text()
        needle = "artifact.get('continuation_uid') != continuation_uid"
        self.assertEqual(source.count(needle), 2)
        script.write_text(source.replace(needle, 'False'))
        self.assertEqual(self.ok(self.recover())['status'], 'continued')
        script.write_text(source)
        self.assertEqual(self.ok(self.recover())['status'], 'continued-pending-attest')
        self.assertEqual(self.ok(self.recover('T70', '--attest'))['status'], 'attested')

class CallerIntegration(Fixture):
    def test_real_observer_bind_hook_and_bare_continue_chain(self):
        env=self.observer();self.ok(self.bind(env));self.ok(self.bind(env));self.birth71()
        payload=dict(session_id=env['TROPO_BOOT_READ_SESSION_ID'],cwd=str(self.root),hook_event_name='PreCompact',trigger='auto')
        snap=self.ok(self.cli('tropo-precompact-snapshot.py','--studio',str(self.root),'--json',payload=payload))
        self.assertEqual(snap['generation'],'T70');self.assertEqual(snap['identity_basis'],'observed-session-binding')
        packet=self.ok(self.cli('tropo-compact-continue.py','--studio',str(self.root),'--agent','talos','--json',env=env))
        self.assertEqual(packet['generation'],'T70');self.assertTrue(packet['same_session']);self.assertTrue(packet['same_generation'])
        self.assertEqual(self.recover('T71',env=env).returncode,2)
        from lib import boot_reads
        rows=[json.loads(s) for s in boot_reads.receipt_path(self.root,env['TROPO_BOOT_READ_SESSION_ID']).read_text().splitlines()]
        self.assertEqual(sum(r['kind']=='generation_binding' for r in rows),1)
    def test_unobserved_hook_and_unsupported_binding_have_explicit_fallback(self):
        resident=self.root/'.tropo/flags/resident.json';resident.parent.mkdir(parents=True,exist_ok=True);resident.write_text('{"agent":"talos","generation":"T70"}')
        p=self.cli('tropo-precompact-snapshot.py','--studio',str(self.root),'--json')
        self.assertEqual(p.returncode,0);self.assertIn('target needed',p.stderr)
        self.assertFalse(self.artifact('T70','precompact-snapshot.json').exists())
        before = self.fx.lineage_bytes()
        p=self.bind(self.env);self.assertEqual(p.returncode,2);self.assertIn('automatic binding unavailable',p.stderr)
        self.assertEqual(before, self.fx.lineage_bytes())
        self.assertIn('explicit target flags cannot create one', p.stderr)
        import shlex
        command = shlex.split(p.stderr.split('without requesting session binding: ', 1)[1].strip())
        self.assertNotIn('--bind-session', command)
        self.assertEqual(command[command.index('--generation') + 1], 'T70')
        self.assertEqual(command[command.index('--activation-run') + 1], self.run_path('T70'))
        result = subprocess.run([sys.executable, *command[1:], '--json'], cwd=self.root,
            env=self.env, text=True, capture_output=True, timeout=30)
        packet = self.ok(result)
        self.assertEqual(packet['identity']['identity_basis'], 'explicit-target')
        self.assertFalse(packet['same_session'])
        self.assertEqual(before, self.fx.lineage_bytes())
    def test_binding_incomplete_boot_then_expired_run(self):
        env=self.observer();run=self.root/self.run70/'run.jsonl';source=run.read_text();run.write_text('\n'.join(source.splitlines()[:2])+'\n')
        self.ok(self.bind(env));p=self.recover(env=env);self.assertEqual(p.returncode,2);self.assertIn('incomplete boot',p.stdout)
        run.write_text(source.replace('run-aaaa','changed-run'));p=self.recover(env=env);self.assertEqual(p.returncode,2);self.assertIn('expired',p.stdout)

    def test_generation_binding_does_not_disturb_read_windows(self):
        env = self.observer()
        from lib import boot_reads
        session = env['TROPO_BOOT_READ_SESSION_ID']
        with boot_reads.journal(self.root, session) as (rows, append):
            append('begin', window_id='existing-window')
        self.ok(self.bind(env))
        with boot_reads.journal(self.root, session) as (rows, append):
            self.assertEqual(boot_reads.active_window(rows)['window_id'], 'existing-window')
            append('reported', window_id='existing-window')
            self.assertIsNone(boot_reads.active_window(rows))
        self.birth71()
        script = self.root / 'vault/tools/lib/lifecycle_target.py'; source = script.read_text()
        needle = 'bound = binding(root, payload, agent) if use_binding else None'
        self.assertIn(needle, source)
        script.write_text(source.replace(needle, 'bound = None'))
        p = self.cli('tropo-compact-continue.py', '--studio', str(self.root), '--agent', 'talos', '--json', env=env)
        self.assertEqual(p.returncode, 2); self.assertIn('target needed', p.stdout)
        script.write_text(source)
        p = self.cli('tropo-compact-continue.py', '--studio', str(self.root), '--agent', 'talos', '--json', env=env)
        self.assertEqual(self.ok(p)['generation'], 'T70')

class ComposedRecovery(Fixture):
    def test_operator_uses_generated_attest_command_then_late_close(self):
        self.ok(self.snapshot());self.birth71();successor=self.entry.read_bytes();packet=self.ok(self.recover())
        import shlex
        command=shlex.split(packet['pointers']['attest_command']);command[0]=sys.executable
        p=subprocess.run(command+['--studio',str(self.root),'--json'],cwd=self.root,env=self.env,text=True,capture_output=True,timeout=30)
        self.assertEqual(self.ok(p)['generation'],'T70')
        letter=self.root/'operator-letter.md';letter.write_text('Recovered T70 work and handoff')
        self.ok(self.retire('T70','--letter',str(letter)));self.assertEqual(successor,self.entry.read_bytes())
        self.assertEqual(self.recover().returncode,2)

if __name__=='__main__':unittest.main()
