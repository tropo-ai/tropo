"""Actual loop activation + strict gateway; CLI originals with controlled provider only."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'vault/tools')]
from lib import llm,distiller_model_policy as policy_module
from vault.tools.tests.test_orient_completion import PacketStageC,TASK,OVERLAP,cli_module,legacy
from vault.tools.tests.test_metered_model import contract
from vault.tools.tests.test_brake_spend_gateway import gateway


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m


class Activation(unittest.TestCase):
    def test_real_writer_creates_production_contract_accepted_by_strict_gateway(self):
        launcher=load('ac12_launcher',ROOT/'vault/tools/2e5c81d3.py')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'vault/files').mkdir(parents=True)
            # Native definition shape, plus the existing policy fixture's validated values.
            (root/'vault/files/0c938a95.md').write_bytes((ROOT/'vault/files/0c938a95.md').read_bytes())
            policy=contract();output=io.StringIO()
            with mock.patch.object(launcher,'__file__',str(root/'vault/tools/2e5c81d3.py')), \
                 mock.patch.object(policy_module,'resolve_policy',return_value=policy), \
                 mock.patch.object(sys,'argv',['loop-activate','0c938a95']), \
                 mock.patch('builtins.input',side_effect=['3','0.51','5','']),contextlib.redirect_stdout(output):
                launcher.main()
            runs=list((root/'vault/loop-runs').iterdir());self.assertEqual(len(runs),1)
            rows=[json.loads(s) for s in (runs[0]/'run.jsonl').read_text().splitlines()]
            self.assertEqual(rows[1]['loop'],'0c938a95');self.assertEqual(rows[1]['loop_version'],policy.version)
            self.assertEqual(rows[1]['admission_mode'],'production')
            meter=gateway.LoopMeteringGateway();meter.run_dir=runs[0]
            meter._load_contract();self.assertTrue(meter.contract_readable);self.assertTrue(meter.budget_readable)
            self.assertIsNone(meter._validate_distiller_contract(policy,'production'))
            self.assertIn('TROPO_RUN_UID='+rows[0]['run_uid'],output.getvalue())
            self.assertIn('--packet --read',output.getvalue());self.assertNotIn('claude-code --run-dir',output.getvalue())
            original=meter.loop_contract
            for key in ('loop','loop_version','admission_mode'):
                meter.loop_contract={k:v for k,v in original.items() if k!=key}
                with self.assertRaises(Exception):meter._validate_distiller_contract(policy,'production')
            self.assertEqual(json.loads((runs[0]/'gateway_spend.json').read_text()),{'spent_usd':0.0})

    def test_disabled_policy_cannot_create_a_production_run(self):
        launcher=load('ac12_disabled_launcher',ROOT/'vault/tools/2e5c81d3.py')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'vault/files').mkdir(parents=True)
            (root/'vault/files/0c938a95.md').write_bytes((ROOT/'vault/files/0c938a95.md').read_bytes())
            from dataclasses import replace
            policy=replace(contract(),production_enabled=False,disabled_reasons=('fixture closed',))
            with mock.patch.object(launcher,'__file__',str(root/'vault/tools/2e5c81d3.py')),mock.patch.object(policy_module,'resolve_policy',return_value=policy),mock.patch.object(sys,'argv',['loop-activate','0c938a95']),mock.patch('builtins.input',side_effect=AssertionError('should not prompt')):
                with self.assertRaises(SystemExit):launcher.main()
            self.assertFalse((root/'vault/loop-runs').exists())

    def test_launcher_timestamp_is_actual_utc_under_non_utc_timezone(self):
        import subprocess
        from datetime import datetime, timezone
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'vault/files').mkdir(parents=True);(root/'vault/tools').mkdir()
            source=root/'vault/tools/2e5c81d3.py';source.write_bytes((ROOT/'vault/tools/2e5c81d3.py').read_bytes())
            definition={'uid':'abcd1234','type':'loop','name':'timezone-fixture','version':'1.0',
                'goal':{'authored_by':'fixture-human'},'verifier':{'kind':'fixture'},
                'policy':{'kind':'agentic-tool','ref':'abcd1235'},'consequence':{'kind':'fixture'}}
            (root/'vault/files/abcd1234.md').write_text('---\n'+json.dumps(definition)+'\n---\n')
            before=datetime.now(timezone.utc)
            result=subprocess.run([sys.executable,'-B',str(source),'abcd1234'],input='3\n0.51\n5\n\n',
                cwd=root,env={**os.environ,'TZ':'Pacific/Honolulu'},text=True,capture_output=True,timeout=30)
            after=datetime.now(timezone.utc);self.assertEqual(result.returncode,0,result.stderr)
            run=next((root/'vault/loop-runs').iterdir())
            rows=[json.loads(line) for line in (run/'run.jsonl').read_text().splitlines()]
            timestamp=datetime.fromisoformat(rows[0]['time'].replace('Z','+00:00'))
            self.assertLessEqual(before,timestamp);self.assertLessEqual(timestamp,after)
            self.assertEqual(rows[1]['time'],rows[0]['time'])
            self.assertEqual(json.loads((run/'run.state.json').read_text())['started_at'],rows[0]['time'])
            self.assertTrue(run.name.endswith(timestamp.strftime('%Y-%m-%d')))


class Artifacts(PacketStageC):
    def setUp(self):
        super().setUp()
        self.tmp_artifacts=tempfile.TemporaryDirectory(prefix='ac12-originals-');self.addCleanup(self.tmp_artifacts.cleanup)
        self.artifact=Path(self.tmp_artifacts.name)/'responses.jsonl';self.mode='good';self.observed=[]

    def run_cli(self,*flags):
        cli=cli_module();edge_type=cli.MeteredEdge
        def provider(task,messages,**kwargs):
            payload=json.loads(messages[0]['content'])
            content=json.dumps({'brief':'Read the actual fixture source.'})
            if task==cli.stage_c.C2_TASK_CLASS:
                first=payload['survivors'][0];content=json.dumps({'spans':[first['copyable_spans'][0]]})
            if self.mode=='bad-c1' and task==cli.stage_c.C1_TASK_CLASS:content='ORIGINAL_PRIVATE_C1 not json'
            if self.mode=='bad-c2' and task==cli.stage_c.C2_TASK_CLASS:content='ORIGINAL_PRIVATE_C2 not json'
            if self.mode=='wrong-key':content='{"ORIGINAL_PRIVATE_KEY":"x"}'
            if self.mode=='duplicate-key':content='{"ORIGINAL_PRIVATE_DUPLICATE":"x","ORIGINAL_PRIVATE_DUPLICATE":"y"}'
            self.observed.append((task,content))
            model=llm.LOCKED_TASK_MODELS[task] if self.mode!='wrong-model' else 'wrong-model'
            return llm.LockedLLMResponse(text=content,model=model,usage={'input_tokens':float('nan') if self.mode=='bad-usage' else {'credential':'MALFORMED_USAGE_SECRET'} if self.mode=='nested-usage' else 120,'output_tokens':30,
                'cache_read_input_tokens':0,'cache_creation_input_tokens':0,'service_tier':'standard','inference_geo':'not_available'})
        def edge(**kwargs):
            self.edges.append(True)
            return edge_type(studio_root=self.root,run_uid='a180c001',provider_call=provider,policy_resolver=contract,environment={},
                response_observer=kwargs.get('response_observer'))
        out=io.StringIO();err=io.StringIO()
        with mock.patch.object(cli,'ROOT',self.root),mock.patch.object(cli,'FILES',self.root/'vault/files'), \
             mock.patch.object(cli.vp.ViewerProjection,'from_repo_root',return_value=self.projection),mock.patch.object(cli,'_principals',return_value={}), \
             mock.patch.object(cli,'MeteredEdge',side_effect=edge),mock.patch('socket.create_connection',return_value=SimpleNamespace(close=lambda:None)), \
             mock.patch.object(sys,'argv',['tropo-orient.py','--as',legacy.BOB,'--task',TASK,'--terms','quartz','--k','2','--packet','--read',*flags]), \
             contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(),0,out.getvalue()+err.getvalue())
        self.stdout=out.getvalue();self.stderr=err.getvalue();return json.loads(self.stdout)

    def rows(self):return [json.loads(line) for line in self.artifact.read_text().splitlines()]

    def test_success_retains_originals_and_cost_receipts_only_in_private_file(self):
        preview=self.run_cli('--read-artifacts',str(self.artifact));self.assertFalse(self.artifact.exists());self.assertEqual(self.observed,[])
        result=self.run_cli('--yes','--quote-token',preview['read_preview']['quote_token'],'--read-artifacts',str(self.artifact))
        self.assertEqual(result['read']['status'],'read',result.get('read'))
        descriptor=result['read_artifacts'];self.assertEqual(descriptor['status'],'recorded');self.assertEqual(descriptor['responses'],2)
        self.assertEqual(self.artifact.stat().st_mode & 0o777,0o600)
        self.assertEqual(descriptor['sha256'],hashlib.sha256(self.artifact.read_bytes()).hexdigest())
        rows=self.rows();responses=[r for r in rows if r['kind']=='model-response'];receipts=[r for r in rows if r['kind']=='model-receipt']
        self.assertEqual(len(receipts),2);self.assertEqual(len(responses),2)
        replay=next(row for row in rows if row['kind']=='stage-replay-artifacts')
        self.assertEqual([a['kind'] for a in replay['artifacts']][:3],['c1_response','c1_brief','c2_response'])
        self.assertEqual(replay['artifacts'][1]['text'],result['read']['brief'])
        for row,(task,text) in zip(responses,self.observed):
            self.assertEqual(row['artifact']['text'],text);self.assertEqual(row['artifact']['sha256'],hashlib.sha256(text.encode()).hexdigest())
            self.assertEqual(row['task'],task);self.assertEqual(row['policy_uid'],'0c938a95');self.assertEqual(row['run_uid'],'a180c001')
            self.assertEqual(len(row['request_sha256']),64)
        self.assertTrue(all('virtual_key' not in json.dumps(r) and 'api-key' not in json.dumps(r) for r in rows))
        self.assertNotIn('c1_response',self.stdout);self.assertNotIn('Read the actual fixture source.',self.stderr)
        self.assertEqual(rows[-1]['spend'],result['read']['spend'])

    def test_original_bad_c1_c2_and_model_refusal_are_retained_without_stdout_leak(self):
        for mode,count in [('bad-c1',1),('bad-c2',3),('wrong-model',1),('bad-usage',1),('nested-usage',1),('wrong-key',1),('duplicate-key',1)]:
            with self.subTest(mode=mode):
                self.mode=mode;self.artifact=Path(self.tmp_artifacts.name)/(mode+'.jsonl');self.observed=[]
                preview=self.run_cli();result=self.run_cli('--yes','--quote-token',preview['read_preview']['quote_token'],'--read-artifacts',str(self.artifact))
                self.assertEqual(result['read']['status'],'refused')
                self.assertEqual(result['read_artifacts']['responses'],count)
                original=[r for r in self.rows() if r['kind']=='model-response']
                self.assertEqual([r['artifact']['text'] for r in original],[text for _,text in self.observed])
                self.assertNotIn('ORIGINAL_PRIVATE_',self.stdout+self.stderr)
                self.assertNotIn('MALFORMED_USAGE_SECRET',self.artifact.read_text())
                self.assertEqual(self.rows()[-1]['status'],'refused')

    def test_stale_quote_zero_response_and_canonical_or_existing_destinations_refuse(self):
        preview=self.run_cli();quote=preview['read_preview']['quote_token']
        result=self.run_cli('--yes','--quote-token','0'*64,'--read-artifacts',str(self.artifact))
        self.assertIn('read_preflight_refusal',result);self.assertEqual(self.observed,[])
        self.assertEqual(result['read_artifacts']['responses'],0)
        before=self.artifact.read_bytes()
        result=self.run_cli('--yes','--quote-token',quote,'--read-artifacts',str(self.artifact))
        self.assertIn('read_preflight_refusal',result);self.assertEqual(self.artifact.read_bytes(),before)
        result=self.run_cli('--yes','--quote-token',quote,'--read-artifacts',str(self.root/'vault/forbidden.jsonl'))
        self.assertIn('read_preflight_refusal',result);self.assertEqual(self.observed,[]);self.assertEqual(self.edges,[])
        self.assertFalse((self.root/'vault/forbidden.jsonl').exists())

    def test_evidence_write_failure_preserves_spend_and_stops_further_calls(self):
        preview=self.run_cli();quote=preview['read_preview']['quote_token']
        cli=cli_module()
        original=cli._ReadArtifactLog._write
        def broken(handle,row):
            if row.get('kind')=='model-response':
                handle.failed=True
                raise OSError('fixture storage failure')
            return original(handle,row)
        # run_cli loads the CLI afresh; patch its loader to this exact module.
        with mock.patch(__name__+'.cli_module',return_value=cli),mock.patch.object(cli._ReadArtifactLog,'_write',broken):
            result=self.run_cli('--yes','--quote-token',quote,'--read-artifacts',str(self.artifact))
        self.assertEqual(result['read']['status'],'refused')
        self.assertEqual(result['read_artifacts']['status'],'failed')
        self.assertEqual(len(self.observed),1)
        self.assertGreater(result['read']['spend']['reserved_nano_usd'],0)
        self.assertIsNone(result['observations']['model_calls'])

if __name__=='__main__':
    suite=unittest.TestSuite()
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(Activation))
    for name in ['test_success_retains_originals_and_cost_receipts_only_in_private_file','test_original_bad_c1_c2_and_model_refusal_are_retained_without_stdout_leak','test_stale_quote_zero_response_and_canonical_or_existing_destinations_refuse','test_evidence_write_failure_preserves_spend_and_stops_further_calls']:
        suite.addTest(Artifacts(name))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
