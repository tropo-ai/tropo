"""Synthetic source-window controls; no gold sources or live model calls."""
import hashlib
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock
sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parents[1])]
from lib import orient_stage_c as stage
from vault.tools.tests.test_orient_stage_c import StageCCase
from vault.tools.tests.test_orient_completion import cli_module

UID = 'aaaa0001'
TARGET = 'The zirconium pressure valve requires a cobalt gasket before restart.'
DECOY = 'The garden has ordinary stones beside the northern path. '
DEEP = (DECOY * 400 + '\n\n' + TARGET + '\n\n' + DECOY * 80).encode()
QUERY = 'Which cobalt gasket does the zirconium pressure valve require for restart?'


class Selection(unittest.TestCase):
    def test_deep_relevance_and_removal_control_preserve_original_bytes(self):
        selected = stage.select_source_windows(DEEP, QUERY)
        payload = stage.source_window_payload(UID, DEEP, selected)
        self.assertIn(TARGET, payload['body'])
        self.assertNotIn(TARGET, stage.capped_body(DEEP))
        self.assertNotIn(TARGET, stage.source_window_payload(UID, DEEP, stage.select_source_windows(DEEP))['body'])
        self.assertEqual(selected, stage.select_source_windows(DEEP, QUERY))
        for window in selected:
            self.assertEqual(DEEP.decode()[window.char_start:window.char_end], window.text)
            self.assertEqual(window.body_sha256, hashlib.sha256(DEEP).hexdigest())
        for row in payload['source_windows']:
            self.assertEqual(payload['body'][row['input_char_start']:row['input_char_end']],
                             DEEP.decode()[row['char_start']:row['char_end']])

    def test_utf8_cap_and_discontiguous_ranges(self):
        phrase = 'Zirconium cobalt façade valve pressure. '
        text = ('élève paisible. '*800 + phrase*30 + 'garden decoy. '*1000 + phrase*30 + 'quiet café. '*900)
        raw = text.encode()
        windows = stage.select_source_windows(raw, QUERY)
        payload = stage.source_window_payload(UID, raw, windows)
        self.assertLessEqual(len(payload['body'].encode()), 8000)
        self.assertGreater(len(windows), 1)
        self.assertTrue(any(a.char_end < b.char_start for a,b in zip(windows, windows[1:])))
        self.assertEqual(payload['body'].encode().decode(), payload['body'])

    def test_mutated_hash_text_and_local_coordinate_plan_refuse(self):
        windows = stage.select_source_windows(DEEP, QUERY)
        first = windows[0]
        self.assertGreater(first.char_start, 8000)
        for bad in (replace(first, char_start=0, char_end=len(first.text)),
                    replace(first, text=first.text+'x'), replace(first, sha256='0'*64),
                    replace(first, body_sha256='0'*64)):
            with self.subTest(bad=bad.char_start), self.assertRaises(ValueError):
                stage.source_window_payload(UID, DEEP, (bad,))
        with self.assertRaises(ValueError):
            stage.source_window_payload(UID, DEEP+b' changed', windows)

    def test_guard_rejects_unsent_correct_guess_and_gap_bridge(self):
        windows = stage.select_source_windows(DEEP, QUERY)
        proposal = stage._SpanProposal(UID, TARGET)
        accepted, rejected = stage._guard_batch((proposal,), {UID:DEEP}, {UID:windows})
        self.assertEqual(rejected, [])
        span = accepted[0]
        self.assertEqual(span.locator.char_start, DEEP.decode().index(TARGET))
        self.assertGreater(span.locator.char_start, 8000)
        self.assertEqual(span.locator.body_sha256, hashlib.sha256(DEEP).hexdigest())
        accepted, rejected = stage._guard_batch((proposal,), {UID:DEEP}, {UID:stage.select_source_windows(DEEP)})
        self.assertEqual(accepted, []); self.assertEqual(len(rejected), 1)
        # Two selected sentences separated by an omitted sentence cannot be joined.
        raw=b'Alpha begins. Hidden middle. Beta ends.'
        text=raw.decode(); digest=hashlib.sha256(raw).hexdigest()
        windows=tuple(stage.SourceWindow(text.index(piece),text.index(piece)+len(piece),piece,
            hashlib.sha256(piece.encode()).hexdigest(),digest) for piece in ('Alpha begins.','Beta ends.'))
        accepted,rejected=stage._guard_batch((stage._SpanProposal(UID,'Alpha begins. Beta ends.'),),{UID:raw},{UID:windows})
        self.assertEqual(accepted, []); self.assertEqual(len(rejected), 1)

    def test_short_and_empty_query_preserve_legacy_prefix(self):
        for raw in (b'Short source.', DEEP):
            for query in (None, '', 'the and of'):
                windows=stage.select_source_windows(raw,query)
                self.assertEqual(stage.source_window_payload(UID,raw,windows)['body'],stage.capped_body(raw))


class NativePipeline(StageCCase):
    BODIES = {UID: DEEP.decode()}

    def test_actual_c2_receives_exact_preview_windows_and_absolute_guard(self):
        windows={UID:stage.select_source_windows(DEEP,QUERY)}
        provider=self.provider(spans=[{'uid':UID,'span_text':TARGET}])
        result=self.run_stage_c(provider=provider,source_windows=windows,body_reader=lambda uid:DEEP)
        payload=json.loads(next(call['messages'][0]['content'] for call in provider.calls if call['task']==stage.C2_TASK_CLASS))
        preview=cli_module()._c2_preview_payload('aaaa0000',[UID],{UID:DEEP},windows)
        self.assertEqual(payload['survivors'],preview['survivors'])
        self.assertNotIn('survivors',json.loads(provider.calls[0]['messages'][0]['content']))
        self.assertEqual(result.spans[0].span_text,TARGET)
        self.assertEqual(result.spans[0].locator.char_start,DEEP.decode().index(TARGET))
        self.assertEqual(len(provider.calls),2)

    def test_repair_reuses_windows_and_unsent_guess_refuses(self):
        windows={UID:stage.select_source_windows(DEEP,QUERY)}
        provider=self.provider()
        provider.script(stage.C2_TASK_CLASS,[{'spans':[{'uid':UID,'span_text':'A made up response.'}]},
                                           {'spans':[{'uid':UID,'span_text':TARGET}]}])
        result=self.run_stage_c(provider=provider,source_windows=windows,body_reader=lambda uid:DEEP)
        self.assertEqual(result.spans[0].span_text,TARGET)
        payloads=[json.loads(call['messages'][0]['content']) for call in provider.calls if call['task']==stage.C2_TASK_CLASS]
        self.assertEqual(len(payloads),2); self.assertEqual(payloads[0]['survivors'],payloads[1]['survivors'])
        self.assertEqual(len(provider.calls),3)
        # Removal control: same actual full source and provider answer, old prefix.
        provider=self.provider(spans=[{'uid':UID,'span_text':TARGET}])
        with self.assertRaises(stage.StageCRefusal) as caught:
            self.run_stage_c(provider=provider,body_reader=lambda uid:DEEP)
        self.assertEqual(caught.exception.reason,stage.REASON_SPAN_GUARD)

    def test_model_supplied_local_offsets_are_not_authoritative(self):
        provider=self.provider(spans=[{'uid':UID,'span_text':TARGET,'char_start':0,'char_end':len(TARGET)}])
        with self.assertRaises(stage.StageCRefusal) as caught:
            self.run_stage_c(provider=provider,source_windows={UID:stage.select_source_windows(DEEP,QUERY)},body_reader=lambda uid:DEEP)
        self.assertEqual(caught.exception.reason,stage.REASON_RESPONSE_CONTRACT)


from vault.tools.tests import test_orient_completion as completion
from vault.tools.tests.test_orient_completion import TASK, OVERLAP, legacy


class PacketWindows(unittest.TestCase):
    def setUp(self):
        self.fixture = completion.PacketStageC()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.path = self.root / next(row['path'] for row in self.fixture.records if row['uid'] == OVERLAP)
        raw = self.path.read_text()
        header = raw[:raw.index('---', 4)+3]
        self.path.write_text(header+'\n'+DEEP.decode())
        import sqlite3
        with sqlite3.connect(self.fixture.db) as db:
            db.execute('UPDATE entries_fts SET body=? WHERE uid=?',(DEEP.decode(),OVERLAP))
        self.sent = []
        self.edges = []
        import tempfile
        private = tempfile.TemporaryDirectory(prefix='source-window-artifacts-')
        self.addCleanup(private.cleanup)
        self.artifact = Path(private.name) / 'inputs.jsonl'

    def run_cli(self, *flags, mutate=None, wrong_response=False):
        import contextlib
        import io
        from types import SimpleNamespace
        from lib import llm
        from vault.tools.tests.test_metered_model import contract
        cli = cli_module()
        edge_type = cli.MeteredEdge
        def provider(task, messages, **kwargs):
            payload = json.loads(messages[0]['content'])
            self.sent.append((task,payload))
            result = {'brief':'Find the requested source sentences.'}
            if task == stage.C2_TASK_CLASS:
                found = next(row for row in payload['survivors']
                             if any(TARGET in item['span_text'] for item in row['copyable_spans']))
                result = {'spans':[{'uid':found['uid'],'span_text':TARGET}]}
            return llm.LockedLLMResponse(text='not json' if wrong_response else json.dumps(result),
                model=llm.LOCKED_TASK_MODELS[task],usage={'input_tokens':100,'output_tokens':20,
                'cache_read_input_tokens':0,'cache_creation_input_tokens':0,
                'service_tier':'standard','inference_geo':'not_available'})
        def edge(**kwargs):
            self.edges.append(True)
            return edge_type(studio_root=self.root,run_uid='a180c001',provider_call=provider,
                policy_resolver=contract,environment={},response_observer=kwargs.get('response_observer'))
        def gateway(*args,**kwargs):
            if mutate: mutate()
            return SimpleNamespace(close=lambda:None)
        out=io.StringIO()
        with mock.patch.object(cli,'ROOT',self.root), mock.patch.object(cli,'FILES',self.root/'vault/files'), \
             mock.patch.object(cli.vp.ViewerProjection,'from_repo_root',return_value=self.fixture.projection), \
             mock.patch.object(cli,'_principals',return_value={}), mock.patch.object(cli,'MeteredEdge',side_effect=edge), \
             mock.patch('socket.create_connection',side_effect=gateway), \
             mock.patch.object(sys,'argv',['tropo-orient.py','--as',legacy.BOB,'--packet','--read',
                '--question',QUERY,'--include-uid',OVERLAP,'--k','2',*flags]), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(),0,out.getvalue())
        return json.loads(out.getvalue())

    def test_actual_preview_private_input_c2_and_source_locator_agree(self):
        preview = self.run_cli()
        self.assertEqual(self.sent,[])
        result = self.run_cli('--yes','--quote-token',preview['read_preview']['quote_token'],
                              '--read-artifacts',str(self.artifact))
        self.assertEqual(result['read']['status'],'read',result.get('read'))
        self.assertEqual(result['read_preview'],preview['read_preview'])
        sent = next(payload for task,payload in self.sent if task == stage.C2_TASK_CLASS)
        rows = [json.loads(row) for row in self.artifact.read_text().splitlines()]
        retained = next(row for row in rows if row['kind'] == 'source-window-inputs')
        self.assertLess(rows.index(retained),next(i for i,row in enumerate(rows) if row['kind']=='model-response'))
        self.assertEqual(self.artifact.stat().st_mode & 0o777,0o600)
        for source in retained['sources']:
            provider_source = next(row for row in sent['survivors'] if row['uid']==source['uid'])
            self.assertEqual(source['model_payload'],provider_source)
            self.assertEqual([item['span_text'] for item in provider_source['copyable_spans']],source['copyable_spans'])
            self.assertIn('body_sha256',source)
            self.assertIn('source_ranges',source)
            self.assertEqual(source['source_windows'],preview['read_preview']['source_windows'][source['uid']])
        span=result['read']['spans'][0]
        self.assertEqual(span['text'],TARGET)
        self.assertEqual(span['char_start'],DEEP.decode().index(TARGET))
        self.assertEqual(span['body_sha256'],hashlib.sha256(DEEP).hexdigest())
        self.assertEqual(span['source_revision_sha256'],hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(span['domain'],'raw-post-frontmatter')
        self.assertEqual(span['unit'],'unicode-codepoint')

    def test_source_race_and_stale_window_quote_make_zero_calls(self):
        preview = self.run_cli()
        old = self.path.read_bytes()
        self.path.write_bytes(old+b'\nA new ending.\n')
        stale = self.run_cli('--yes','--quote-token',preview['read_preview']['quote_token'])
        self.assertIn('read_preflight_refusal',stale)
        self.assertEqual(self.sent,[]); self.assertEqual(self.edges,[])
        self.path.write_bytes(old)
        race = self.run_cli('--yes','--quote-token',preview['read_preview']['quote_token'],
                            mutate=lambda:self.path.write_bytes(old+b' changed'))
        self.assertIn('read_preflight_refusal',race)
        self.assertEqual(self.sent,[]); self.assertEqual(self.edges,[])

    def test_changed_copy_entry_renderer_invalidates_quote_before_any_call(self):
        preview=self.run_cli()
        normal=stage.source_copy_payload
        def changed(*args,**kwargs):
            result=normal(*args,**kwargs)
            result['copyable_spans']=result['copyable_spans'][1:]
            result['source_ranges']=result['source_ranges'][1:]
            return result
        with mock.patch.object(stage,'source_copy_payload',side_effect=changed):
            result=self.run_cli('--yes','--quote-token',preview['read_preview']['quote_token'])
        self.assertIn('read_preflight_refusal',result)
        self.assertEqual(self.sent,[]);self.assertEqual(self.edges,[])

    def test_selected_inputs_survive_c1_parse_refusal(self):
        preview=self.run_cli()
        result=self.run_cli('--yes','--quote-token',preview['read_preview']['quote_token'],
                            '--read-artifacts',str(self.artifact),wrong_response=True)
        self.assertEqual(result['read']['status'],'refused')
        rows=[json.loads(row) for row in self.artifact.read_text().splitlines()]
        self.assertEqual(len([row for row in rows if row['kind']=='source-window-inputs']),1)
        self.assertEqual(result['read_artifacts']['responses'],1)


if __name__ == '__main__':
    unittest.main()
