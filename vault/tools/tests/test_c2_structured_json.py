"""Fixed C2 schema capability, exact transport binding and terminal stops; offline."""
import copy,hashlib,json,sys,unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'vault/tools')]
from lib import llm,metered_model,daily_spend,distiller_model_policy as policy,orient_stage_c as stage
from vault.tools.tests.test_llm import FakeSdk,context
from vault.tools.tests.test_distiller_model_policy import PolicyFixture
from vault.tools.tests import test_brake_spend_gateway as gateway_tests
from vault.tools.tests.test_brake_spend_gateway import DISTILLER_DAY,RUN_UID
from vault.tools.tests.test_orient_stage_c import StageCCase
from vault.tools.tests import test_orient_completion as completion

FMT=llm.STAGE_C_JSON_FORMAT
MESSAGES=[{'role':'user','content':'Unrelated "quoted" input.'}]


class FixedFormat(unittest.TestCase):
    def test_native_index_reflection_keeps_flat_capability_fields(self):
        import importlib.util,tempfile
        spec=importlib.util.spec_from_file_location('structured_index_probe',ROOT/'vault/tools/tropo-rebuild-index.py')
        module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'0c938a95.md'
            path.write_text('---\nuid: 0c938a95\ntype: loop\nresponse_formats:\n  - stage-c-spans/1\nresponse_format_schema_sha256: '+llm.STAGE_C_SCHEMA_SHA256+'\n---\nPolicy fixture.\n')
            row=module.process_file(path)
            self.assertEqual(row['response_formats'],[FMT]);self.assertEqual(row['response_format_schema_sha256'],llm.STAGE_C_SCHEMA_SHA256)
    def test_default_and_frozen_canary_requests_remain_identical(self):
        for task in ('parse-query','distill'):
            expected={'model':llm.LOCKED_TASK_MODELS[task],'max_tokens':64,'messages':MESSAGES,'system':'fixed',
                      **dict(llm.LOCKED_TASK_REQUEST_CONTROLS[task])}
            raw=json.dumps(expected,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()
            self.assertEqual(llm.serialize_locked_request(task,MESSAGES,max_tokens=64,system='fixed'),raw)
            self.assertEqual(llm.serialize_locked_request(task,MESSAGES,max_tokens=64,system='fixed',response_format=None),raw)
        self.assertEqual(metered_model.canary_request_hashes(),{
            'parse-query':'0e1f56e65d48d38eb7f8e2d844407752306426613a8cd5ea4289c1a583ff5454',
            'distill':'1a6765fd1317aeab230546e6d642e724871b939efdcad716b4a028f01aa06b2c'})

    def test_schema_is_fixed_detached_and_rejected_on_other_route_or_tampering(self):
        config=llm.locked_output_config('distill',FMT)
        config['format']['schema']['additionalProperties']=True
        self.assertFalse(llm.locked_output_config('distill',FMT)['format']['schema']['additionalProperties'])
        for task,fmt in [('parse-query',FMT),('distill','arbitrary'),('distill',{})]:
            with self.assertRaises(ValueError):llm.serialize_locked_request(task,MESSAGES,max_tokens=64,response_format=fmt)
        raw=llm.serialize_locked_request('distill',MESSAGES,max_tokens=64,response_format=FMT)
        self.assertEqual(llm.validate_locked_request_body('distill',json.loads(raw)),raw)
        for mutation in ('extra','schema','bool-int'):
            value=json.loads(raw)
            if mutation=='extra':value['extra_body']={}
            if mutation=='schema':value['output_config']['format']['schema']['properties']['other']={'type':'string'}
            if mutation=='bool-int':value['output_config']['format']['schema']['additionalProperties']=0
            with self.assertRaises(ValueError):llm.validate_locked_request_body('distill',value)

    def test_sdk_quote_and_validator_agree_without_rewriting_originals(self):
        sdk=FakeSdk();text='{"spans":[{"uid":"aaaa0001","span_text":"A \\"quote\\"."}]}'
        from types import SimpleNamespace
        response=sdk.response(llm.LOCKED_TASK_MODELS['distill'],content=[SimpleNamespace(type='text',text=text)])
        sdk.create.return_value=response
        with mock.patch.dict('sys.modules',{'anthropic':sdk.module}):
            result=llm.call_locked('distill',MESSAGES,max_tokens=64,system='fixed',metering_context=context('distill'),response_format=FMT)
        wire={k:v for k,v in sdk.create.call_args.kwargs.items() if k!='extra_headers'}
        canonical=llm.validate_locked_request_body('distill',wire)
        quote=metered_model.quote_request_admission('distill',MESSAGES,max_tokens=64,system='fixed',
            model=llm.LOCKED_TASK_MODELS['distill'],ceiling_nano_usd=250000000,response_format=FMT)
        self.assertEqual(len(canonical),quote.request_bytes);self.assertEqual(hashlib.sha256(canonical).hexdigest(),quote.request_sha256)
        self.assertEqual(result.text,text);self.assertEqual(result.stop_reason,'end_turn')
        self.assertTrue(quote.admitted)

    def test_canonical_policy_capability_requires_matching_source_index_and_schema(self):
        fx=PolicyFixture();self.addCleanup(fx.close)
        # The fixture now mirrors the real policy, which has declared the C2 format since f2982250ff (A180, 13 Sep 2026); start from the
        # pre-capability shape (source and row both silent) so the test still proves the capability is only read when both agree.
        fx.mutate(lambda v:v.update(response_formats=[],response_format_schema_sha256=None))
        fx.policy_row['response_formats']=[];fx.policy_row['response_format_schema_sha256']=None;fx.write_index()
        self.assertEqual(policy.resolve_policy(studio_root=fx.root).response_formats,())
        value,body=fx.frontmatter();cap=[FMT]
        value['response_formats']=cap;value['response_format_schema_sha256']=llm.STAGE_C_SCHEMA_SHA256;fx.write_frontmatter(value,body)
        with self.assertRaises(policy.PolicyError):policy.resolve_policy(studio_root=fx.root)
        fx.policy_row['response_formats']=cap;fx.policy_row['response_format_schema_sha256']=llm.STAGE_C_SCHEMA_SHA256;fx.write_index()
        resolved=policy.resolve_policy(studio_root=fx.root)
        self.assertEqual(resolved.response_formats,(FMT,))
        self.assertFalse(resolved.production_enabled) # capability never substitutes for production/egress gates
        value['response_format_schema_sha256']='a'*64;fx.write_frontmatter(value,body)
        with self.assertRaises(policy.PolicyError):policy.resolve_policy(studio_root=fx.root)


class GatewayFormat(unittest.TestCase):
    def setUp(self):
        self.fx=gateway_tests.TestDistillerReservationBinding();self.fx.setUp();self.addCleanup(self.fx.tearDown)
        normal=self.fx._policy
        self.fx._policy=lambda mode='production':replace(normal(mode),response_formats=(FMT,))

    def prepared(self,rid='a1b2c3d4',bound=True):
        meter=self.fx._distiller_meter();flow=self.fx._distiller_flow(reservation_id=rid,task='distill')
        raw=llm.serialize_locked_request('distill',[{'role':'user','content':'{}'}],max_tokens=32,response_format=FMT)
        flow.request.content=raw
        q=metered_model.quote_request_admission('distill',[{'role':'user','content':'{}'}],max_tokens=32,system=None,
            model=llm.LOCKED_TASK_MODELS['distill'],ceiling_nano_usd=250000000,response_format=FMT)
        daily_spend.reserve(meter.daily_spend_root,day=DISTILLER_DAY,policy_uid='0c938a95',policy_version=policy.POLICY_VERSION,
            daily_ceiling_nano_usd=policy.DAILY_CEILING_NANO_USD,reservation_id=rid,run_uid=RUN_UID,task='distill',
            model=llm.LOCKED_TASK_MODELS['distill'],segment_classes=('os',),worst_case_nano_usd=q.worst_case_nano_usd,
            **({'request_sha256':q.request_sha256} if bound else {}))
        return meter,flow,q

    def test_exact_structured_quote_claims_at_native_gateway(self):
        meter,flow,q=self.prepared();meter.request(flow);self.assertIsNone(flow.response)
        record=daily_spend.read_ledger(meter.daily_spend_root,day=DISTILLER_DAY,policy_version=policy.POLICY_VERSION)['reservations']['a1b2c3d4']
        self.assertEqual(record['status'],'claimed');self.assertEqual(record['request_sha256'],q.request_sha256)

    def test_stripping_schema_from_bound_request_refuses_before_upstream(self):
        meter,flow,q=self.prepared();value=json.loads(flow.request.content);del value['output_config']
        flow.request.content=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
        self.fx._assert_distiller_flow_refused_before_upstream(meter,flow)

    def test_same_cost_message_tampering_and_unbound_structured_reservation_refuse(self):
        meter,flow,q=self.prepared();value=json.loads(flow.request.content);value['messages'][0]['content']='[]'
        flow.request.content=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
        self.fx._assert_distiller_flow_refused_before_upstream(meter,flow)
        # Separate fixture preserves the original test reservation and evidence.
        other=GatewayFormat();other.setUp()
        try:
            meter,flow,q=other.prepared(bound=False)
            other.fx._assert_distiller_flow_refused_before_upstream(meter,flow)
        finally:other.doCleanups()

    def test_disabled_policy_refuses_even_valid_schema_and_hash(self):
        meter,flow,q=self.prepared();meter.policy_resolver=lambda:replace(self.fx._policy(),response_formats=())
        self.fx._assert_distiller_flow_refused_before_upstream(meter,flow)


class StructuredStage(StageCCase):
    def test_capability_absent_stops_before_c1_or_reservation(self):
        provider=self.provider()
        with self.assertRaises(stage.StageCRefusal) as e:self.run_stage_c(provider=provider,response_format=FMT)
        self.assertEqual(e.exception.reason,'STAGE_C_RESPONSE_FORMAT_NOT_ENABLED');self.assertEqual(provider.calls,[])

    def test_refusal_truncation_and_missing_stop_reason_are_terminal_with_originals(self):
        allowed=replace(self.fx.policy(),response_formats=(FMT,))
        for stop,reason in [('refusal','STAGE_C_PROVIDER_REFUSAL'),('max_tokens','STAGE_C_OUTPUT_TRUNCATED'),
                            (None,'STAGE_C_STOP_REASON_UNAVAILABLE'),({'invalid':'metadata'},'STAGE_C_STOP_REASON_UNAVAILABLE')]:
            provider=self.provider();observed=[]
            def edge(task,messages,**kwargs):
                result=provider(task,messages,**kwargs)
                return replace(result,stop_reason=stop if task==stage.C2_TASK_CLASS else 'end_turn')
            with self.subTest(stop=stop),self.assertRaises(stage.StageCRefusal) as e:
                self.run_stage_c(provider=edge,response_format=FMT,policy_resolver=lambda:allowed,response_observer=observed.append)
            self.assertEqual(e.exception.reason,reason);self.assertEqual(len(provider.calls),2)
            response=[r for r in observed if r['kind']=='model-response'][-1]
            self.assertEqual(response['stop_reason'],stop)
            self.assertEqual(len([r for r in observed if r['kind']=='model-receipt']),2)

    def test_structured_success_uses_same_schema_for_c2_and_preserves_source_guard(self):
        allowed=replace(self.fx.policy(),response_formats=(FMT,));provider=self.provider();formats=[]
        def edge(task,messages,**kwargs):
            formats.append((task,kwargs.get('response_format')))
            return replace(provider(task,messages,**kwargs),stop_reason='end_turn')
        result=self.run_stage_c(provider=edge,response_format=FMT,policy_resolver=lambda:allowed)
        self.assertTrue(result.spans)
        self.assertEqual(formats,[(stage.C1_TASK_CLASS,None),(stage.C2_TASK_CLASS,FMT)])

    def test_structured_guard_repair_keeps_format_and_three_call_ceiling(self):
        allowed=replace(self.fx.policy(),response_formats=(FMT,));provider=self.provider();formats=[]
        provider.script(stage.C2_TASK_CLASS,[{'spans':[{'uid':'aaaa0001','span_text':'Absent source.'}]},
            {'spans':[]}])
        def edge(task,messages,**kwargs):
            formats.append((task,kwargs.get('response_format')))
            return replace(provider(task,messages,**kwargs),stop_reason='end_turn')
        with self.assertRaises(stage.StageCRefusal) as e:
            self.run_stage_c(provider=edge,response_format=FMT,policy_resolver=lambda:allowed)
        self.assertEqual(e.exception.reason,stage.REASON_SPAN_GUARD)
        self.assertEqual(formats,[(stage.C1_TASK_CLASS,None),(stage.C2_TASK_CLASS,FMT),(stage.C2_TASK_CLASS,FMT)])


class StructuredPreview(unittest.TestCase):
    def test_actual_cli_opt_in_prices_schema_and_denied_capability_calls_nothing(self):
        fx=completion.PacketStageC('test_unapproved_preview_prices_only_pruned_captured_source_with_zero_calls')
        fx.setUp();self.addCleanup(fx.doCleanups)
        from vault.tools.tests.test_metered_model import contract
        base=fx.paid_cli('--task',completion.TASK,'--k','2')
        with mock.patch.object(metered_model,'resolve_policy',return_value=replace(contract(),response_formats=(FMT,))):
            preview=fx.paid_cli('--task',completion.TASK,'--k','2','--structured-read')
        self.assertTrue(preview['read_preview']['admitted'])
        self.assertEqual(preview['read_preview']['response_format']['id'],FMT)
        self.assertNotEqual(base['read_preview']['quote_token'],preview['read_preview']['quote_token'])
        self.assertEqual(base['read_preview']['documents'],preview['read_preview']['documents'])
        with mock.patch.object(metered_model,'resolve_policy',return_value=contract()):
            denied=fx.paid_cli('--task',completion.TASK,'--k','2','--structured-read')
        self.assertFalse(denied['read_preview']['admitted']);self.assertEqual(denied['read_preview']['refusal'],'RESPONSE_FORMAT_NOT_ENABLED')
        self.assertEqual(fx.sent,[]);self.assertEqual(fx.edges,[])


if __name__=='__main__':unittest.main()
