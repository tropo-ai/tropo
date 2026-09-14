"""One shared C2 repair for response data or source guards; no live providers."""
import hashlib,json,sys,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'vault/tools')]
from lib import orient_stage_c as stage
from vault.tools.tests.test_orient_stage_c import StageCCase

UID='aaaa0001'
TEXT='The label is "stable".'
BAD='{"spans":[{"uid":"aaaa0001","span_text":"The label is "stable"."}]}'
GOOD={'spans':[{'uid':UID,'span_text':TEXT}]}
BAD_GUARD={'spans':[{'uid':UID,'span_text':'A fabricated statement.'}]}


class SharedRepair(StageCCase):
    BODIES={UID:TEXT}

    def scripted(self,*responses):
        provider=self.provider();provider.script(stage.C2_TASK_CLASS,responses);return provider

    def test_malformed_first_valid_repair_preserves_original_cost_and_exact_sources(self):
        provider=self.scripted(BAD,GOOD);observed=[]
        result=self.run_stage_c(provider=provider,response_observer=observed.append)
        self.assertEqual(len(provider.calls),3);self.assertEqual(len(result.model_calls),3)
        self.assertEqual(result.spans[0].span_text,TEXT);self.assertEqual(self.corpus.reads,[UID])
        calls=[json.loads(c['messages'][0]['content']) for c in provider.calls if c['task']==stage.C2_TASK_CLASS]
        self.assertEqual(calls[0]['survivors'],calls[1]['survivors']);self.assertEqual(calls[0]['brief'],calls[1]['brief'])
        self.assertEqual(calls[1]['response_contract_error'],'invalid-json-or-wrapper')
        self.assertNotIn('rejected_spans',calls[1])
        artifacts=[a for a in result.replay_artifacts if getattr(a,'kind',None)=='c2_response']
        self.assertEqual(artifacts[0].text,BAD);self.assertEqual(artifacts[0].sha256,hashlib.sha256(BAD.encode()).hexdigest())
        metrics={a.kind:a.value for a in result.replay_artifacts if isinstance(a,stage.ReplayMetric)}
        self.assertEqual(metrics['c2_response_contract_repairs'],1)
        self.assertEqual(metrics['c2_response_contract_rejects'],1)
        self.assertEqual(metrics['span_guard_repairs'],0);self.assertEqual(metrics['span_guard_rejects'],0)
        failures=[r for r in observed if r['kind']=='c2-response-contract-refusal']
        self.assertEqual(len(failures),1);self.assertEqual(failures[0]['attempt'],1)
        self.assertEqual(failures[0]['response_sha256'],hashlib.sha256(BAD.encode()).hexdigest())
        receipts=[r for r in observed if r['kind']=='model-receipt'];self.assertEqual(len(receipts),3)

    def test_malformed_both_refuses_at_three_and_retains_both_failure_records(self):
        provider=self.scripted(BAD,BAD,GOOD);observed=[]
        with self.assertRaises(stage.StageCRefusal) as e:self.run_stage_c(provider=provider,response_observer=observed.append)
        self.assertEqual(e.exception.reason,stage.REASON_RESPONSE_CONTRACT);self.assertEqual(len(provider.calls),3)
        failures=[r for r in observed if r['kind']=='c2-response-contract-refusal']
        self.assertEqual([r['attempt'] for r in failures],[1,2])
        self.assertTrue(all(r['response_sha256']==hashlib.sha256(BAD.encode()).hexdigest() for r in failures))

    def test_contract_repair_then_bad_guard_never_buys_a_fourth_call(self):
        provider=self.scripted(BAD,BAD_GUARD,GOOD)
        with self.assertRaises(stage.StageCRefusal) as e:self.run_stage_c(provider=provider)
        self.assertEqual(e.exception.reason,stage.REASON_SPAN_GUARD);self.assertEqual(len(provider.calls),3)

    def test_guard_repair_then_malformed_response_never_buys_a_fourth_call(self):
        provider=self.scripted(BAD_GUARD,BAD,GOOD)
        with self.assertRaises(stage.StageCRefusal) as e:self.run_stage_c(provider=provider)
        self.assertEqual(e.exception.reason,stage.REASON_RESPONSE_CONTRACT);self.assertEqual(len(provider.calls),3)

    def test_schema_and_uid_validation_use_the_same_one_repair(self):
        for bad in ({'spans':'wrong'}, {'spans':[{'uid':'a'*64,'span_text':TEXT}]}):
            with self.subTest(bad=bad):
                provider=self.scripted(bad,GOOD)
                result=self.run_stage_c(provider=provider)
                self.assertEqual(len(provider.calls),3);self.assertEqual(result.spans[0].span_text,TEXT)

    def test_existing_guard_repair_accounting_and_no_repair_success_stay_unchanged(self):
        provider=self.scripted(BAD_GUARD,GOOD);result=self.run_stage_c(provider=provider)
        metrics={a.kind:a.value for a in result.replay_artifacts if isinstance(a,stage.ReplayMetric)}
        self.assertEqual(metrics['span_guard_repairs'],1);self.assertNotIn('c2_response_contract_repairs',metrics)
        self.assertEqual(len(provider.calls),3)
        provider=self.scripted(GOOD);self.run_stage_c(provider=provider);self.assertEqual(len(provider.calls),2)

    def test_c1_failure_and_model_admission_denials_never_trigger_repair(self):
        provider=self.scripted(GOOD);provider.script(stage.C1_TASK_CLASS,[BAD])
        with self.assertRaises(stage.StageCRefusal):self.run_stage_c(provider=provider)
        self.assertEqual(len(provider.calls),1)
        normal=stage._ModelEdge.text
        for reason in (stage.REASON_SPEND_CEILING,stage.REASON_SEGMENT_EGRESS,
                       stage.REASON_MODEL_SUBSTITUTION,stage.REASON_MODEL_EDGE):
            attempts=[];provider=self.scripted(GOOD)
            def denied(edge,**kwargs):
                attempts.append(kwargs['task'])
                if kwargs['task']==stage.C2_TASK_CLASS:
                    raise stage.StageCRefusal(reason,'not valid JSON is still an admission denial')
                return normal(edge,**kwargs)
            with self.subTest(reason=reason),mock.patch.object(stage._ModelEdge,'text',new=denied):
                with self.assertRaises(stage.StageCRefusal) as e:self.run_stage_c(provider=provider)
                self.assertEqual(e.exception.reason,reason)
            self.assertEqual(attempts,[stage.C1_TASK_CLASS,stage.C2_TASK_CLASS]);self.assertEqual(len(provider.calls),1)

    def test_removing_repair_budget_restores_the_original_two_call_refusal(self):
        provider=self.scripted(BAD,GOOD)
        with mock.patch.object(stage,'REPAIR_RETRY_BUDGET',0):
            with self.assertRaises(stage.StageCRefusal) as e:self.run_stage_c(provider=provider)
        self.assertEqual(e.exception.reason,stage.REASON_RESPONSE_CONTRACT);self.assertEqual(len(provider.calls),2)

    def test_failure_evidence_write_error_stops_before_repair(self):
        provider=self.scripted(BAD,GOOD)
        def fail(row):
            if row['kind']=='c2-response-contract-refusal':raise OSError('synthetic evidence failure')
        with self.assertRaises(stage.StageCRefusal) as e:self.run_stage_c(provider=provider,response_observer=fail)
        self.assertEqual(e.exception.reason,stage.REASON_MODEL_EDGE);self.assertEqual(len(provider.calls),2)


if __name__=='__main__':unittest.main()
