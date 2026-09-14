"""Canonical source copy entries; controlled model responses, no providers."""
import hashlib,json,sys,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'vault/tools')]
from lib import orient_stage_c as stage,span_guard
from vault.tools.tests.test_orient_stage_c import StageCCase
from vault.tools.tests.test_orient_completion import cli_module

UID='aaaa0001'
TEXT='Heading\nAlpha protects access. Beta covers recovery. Gamma records lineage. Delta retains history.'

def plan(text):
    raw=text.encode();selected=stage.select_source_windows(raw)
    return raw,stage.canonical_copy_windows(raw,selected)


class CopyEntries(unittest.TestCase):
    def test_four_sentence_failure_becomes_two_exact_copy_entries(self):
        raw,(windows,omitted)=plan(TEXT)
        bad=stage._SpanProposal(UID,TEXT)
        accepted,rejected=stage._guard_batch((bad,),{UID:raw},{UID:stage.select_source_windows(raw)})
        self.assertFalse(accepted);self.assertEqual(len(rejected),1)
        payload=stage.source_copy_payload(UID,raw,windows)
        self.assertNotIn('body',payload);self.assertEqual(len(payload['copyable_spans']),2)
        proposals=stage._proposals_from(stage.parse_model_json(json.dumps({'spans':[
            {'uid':UID,'span_text':text} for text in payload['copyable_spans']]}),field='c2'))
        accepted,rejected=stage._guard_batch(proposals,{UID:raw},{UID:windows})
        self.assertEqual(len(accepted),2);self.assertFalse(rejected);self.assertFalse(omitted)
        for value in accepted:self.assertEqual(raw.decode()[value.locator.char_start:value.locator.char_end],value.span_text)

    def test_heading_and_literal_escape_copied_as_json_without_cleanup(self):
        text=r'2.4 Label'+ '\n' +r'Quartz \U2014 remains stable.'
        raw,(windows,_)=plan(text);entries=stage.source_copy_payload(UID,raw,windows)['copyable_spans']
        self.assertEqual(entries,[text])
        parsed=stage._proposals_from(stage.parse_model_json(json.dumps({'spans':[
            {'uid':UID,'span_text':text} for text in entries]}),field='c2'))
        self.assertTrue(stage._guard_batch(parsed,{UID:raw},{UID:windows})[0])
        cut=stage._SpanProposal(UID,text.split('\n')[1])
        self.assertFalse(stage._guard_batch((cut,),{UID:raw},{UID:windows})[0])

    def test_oversized_sentinel_is_omitted_from_sent_text_and_guard_domain(self):
        sentinel='PRIVATE-SENTINEL '+('x'*700)+'.'
        raw,(windows,omissions)=plan('First valid sentence.\n\n'+sentinel+'\n\nLast valid sentence.')
        payload=stage.source_copy_payload(UID,raw,windows)
        self.assertNotIn('PRIVATE-SENTINEL',json.dumps(payload))
        self.assertIn('source-sentence-byte-bound',{r['reason'] for r in omissions})
        self.assertTrue(all(not w.char_start<=raw.decode().index(sentinel)<w.char_end for w in windows))
        accepted,rejected=stage._guard_batch((stage._SpanProposal(UID,sentinel),),{UID:raw},{UID:windows})
        self.assertFalse(accepted);self.assertEqual(len(rejected),1)

    def test_partial_fragment_does_not_become_a_claimed_sent_window(self):
        raw=b'An entire sentence requires its prefix. Another sentence follows.'
        text=raw.decode();w=stage.SourceWindow(10,len(text),text[10:],hashlib.sha256(raw[10:]).hexdigest(),hashlib.sha256(raw).hexdigest())
        windows,omissions=stage.canonical_copy_windows(raw,(w,))
        self.assertEqual(windows[0].text,'Another sentence follows.')
        self.assertEqual(omissions[0]['reason'],'partial-source-sentence')
        self.assertFalse(stage._guard_batch((stage._SpanProposal(UID,'An entire sentence requires its prefix.'),),{UID:raw},{UID:windows})[0])

    def test_bad_source_mutation_and_closed_output_schema_still_refuse(self):
        raw,(windows,_)=plan(TEXT)
        with self.assertRaises(ValueError):stage.source_copy_payload(UID,raw+b' changed',windows)
        with self.assertRaises(stage.StageCRefusal):stage._proposals_from(stage.parse_model_json(
            json.dumps({'spans':[{'uid':UID,'span_text':'Alpha.','start':0}]}),field='c2'))
        for proposal in (stage._SpanProposal('ffff0000',windows[0].text),stage._SpanProposal(UID,'A fabricated claim.')):
            self.assertFalse(stage._guard_batch((proposal,),{UID:raw},{UID:windows})[0])
        self.assertFalse(stage._guard_batch((stage._SpanProposal(UID,windows[0].text),),{UID:raw},{UID:()})[0])

    def test_copy_plan_idempotent_and_payload_priced_exactly(self):
        raw,(windows,_)=plan(TEXT);again,omitted=stage.canonical_copy_windows(raw,windows)
        self.assertEqual(again,windows);self.assertFalse(omitted)
        cli=cli_module();payload=cli._c2_preview_payload('bbbb0000',[UID],{UID:raw},{UID:windows})
        self.assertEqual(payload['survivors'],[stage.model_copy_payload(UID,raw,windows)])
        original=cli._admission_quote(stage.C2_TASK_CLASS,payload,system=stage.C2_SYSTEM_PROMPT,max_tokens=stage.C2_MAX_OUTPUT_TOKENS)
        altered=json.loads(json.dumps(payload));altered['survivors'][0]['copyable_spans'][0]['span_text']+=' changed'
        changed=cli._admission_quote(stage.C2_TASK_CLASS,altered,system=stage.C2_SYSTEM_PROMPT,max_tokens=stage.C2_MAX_OUTPUT_TOKENS)
        self.assertNotEqual(original.request_sha256,changed.request_sha256)
        self.assertLessEqual(sum(len(w.text.encode())+2 for w in windows)-2,stage.PER_BODY_INPUT_BYTE_CAP)

    def test_heading_outside_copy_runs_is_only_hash_metadata_in_c2(self):
        heading='# OUTSIDE-HEADING-SENTINEL '+('H'*120)
        body=' '.join(['A '+('x'*596)+'.']*13+['Z '+('y'*128)+'.'])
        text=heading+'\n\n'+body
        raw=text.encode();start=len(heading)+2;end=len(text)
        section=stage.SourceSection(heading,0,len(heading),end,'atx')
        selected=(stage.SourceWindow(start,end,text[start:],hashlib.sha256(text[start:].encode()).hexdigest(),
                    hashlib.sha256(raw).hexdigest(),(section,)),)
        windows,omitted=stage.canonical_copy_windows(raw,selected)
        payload=stage.source_copy_payload(UID,raw,windows)
        self.assertNotIn('OUTSIDE-HEADING-SENTINEL',json.dumps(payload))
        self.assertNotIn('heading_text',payload['section_intent'][0])
        self.assertEqual(payload['section_intent'][0]['heading_sha256'],hashlib.sha256(heading.encode()).hexdigest())
        self.assertIn(heading,[r['heading_text'] for r in stage.source_window_sections(windows)])
        source_bytes_sent=sum(len(t.encode()) for t in payload['copyable_spans'])
        self.assertLessEqual(source_bytes_sent,8000)
        self.assertGreater(source_bytes_sent+len(heading.encode()),8000)
        accepted,rejected=stage._guard_batch((stage._SpanProposal(UID,heading),),{UID:raw},{UID:windows})
        self.assertFalse(accepted);self.assertTrue(rejected)


class CopyPipeline(StageCCase):
    BODIES={UID:TEXT}

    def copy_edge(self,repair_first=False):
        recording=self.provider();calls=[]
        def provider(task,messages,**kwargs):
            payload=json.loads(messages[0]['content'])
            if task==stage.C2_TASK_CLASS:
                calls.append(payload)
                items=[item for source in payload['survivors'] for item in source.get('copyable_spans',[])]
                if (repair_first and len(calls)==1) or not items:items=[{'uid':UID,'span_text':TEXT}]
                recording.script(task,[{'spans':items}])
            return recording(task,messages,**kwargs)
        return provider,calls

    def test_direct_copy_removes_boundary_failure_and_removal_restores_it(self):
        provider,calls=self.copy_edge();result=self.run_stage_c(provider=provider,body_reader=lambda uid:TEXT.encode())
        self.assertEqual(len(result.spans),2);self.assertEqual(len(calls),1)
        def remove(uid,body,windows):return stage.source_window_payload(uid,body,windows)
        provider,calls=self.copy_edge()
        with mock.patch.object(stage,'model_copy_payload',side_effect=remove):
            with self.assertRaises(stage.StageCRefusal) as refused:self.run_stage_c(provider=provider,body_reader=lambda uid:TEXT.encode())
        self.assertEqual(refused.exception.reason,stage.REASON_SPAN_GUARD)

    def test_one_repair_copies_same_entries_and_retains_question_coverage_instruction(self):
        provider,calls=self.copy_edge(repair_first=True);result=self.run_stage_c(provider=provider,body_reader=lambda uid:TEXT.encode())
        self.assertEqual(len(result.spans),2);self.assertEqual(len(calls),2)
        self.assertEqual(calls[0]['survivors'],calls[1]['survivors'])
        self.assertIn('rejected_spans',calls[1])
        self.assertIn('distinct requested parts',stage.C2_SYSTEM_PROMPT)


class ProposalOrder(StageCCase):
    BODIES={'aaaa0001':'Alpha early. Alpha late.',
            'aaaa0002':'Beta early. Beta late.'}

    def run_order(self,initial,repair=None):
        provider=self.provider()
        batches=[{'spans':initial}]+([{'spans':repair}] if repair is not None else [])
        provider.script(stage.C2_TASK_CLASS,batches)
        result=self.run_stage_c(provider=provider,ranking=self.ranking(uids=('aaaa0001','aaaa0002')))
        return result,provider

    @staticmethod
    def proposal(uid,text):return {'uid':uid,'span_text':text}

    def test_priority_survives_source_rank_and_offset_and_old_sort_reverses_it(self):
        items=[self.proposal('aaaa0002','Beta late.'),self.proposal('aaaa0001','Alpha late.'),
               self.proposal('aaaa0002','Beta early.')]
        result,provider=self.run_order(items)
        self.assertEqual([(s.uid,s.span_text) for s in result.spans],[(r['uid'],r['span_text']) for r in items])
        self.assertEqual(len(provider.calls),2)
        normal=stage._ordered_unique
        def old_sort(guarded,survivors):
            rank={uid:i for i,uid in enumerate(survivors)}
            return tuple(sorted(normal(guarded,survivors),key=lambda s:(rank[s.uid],s.locator.char_start)))
        with mock.patch.object(stage,'_ordered_unique',side_effect=old_sort):
            old,_=self.run_order(items)
        self.assertNotEqual([(s.uid,s.span_text) for s in old.spans],[(s.uid,s.span_text) for s in result.spans])
        self.assertEqual({(s.uid,s.locator.body_sha256,s.locator.char_start,s.locator.char_end) for s in old.spans},
                         {(s.uid,s.locator.body_sha256,s.locator.char_start,s.locator.char_end) for s in result.spans})

    def test_repair_appends_new_evidence_without_reordering_or_repeating_initial(self):
        first=self.proposal('aaaa0002','Beta late.');second=self.proposal('aaaa0001','Alpha early.')
        new=self.proposal('aaaa0002','Beta early.')
        result,provider=self.run_order([first,second,self.proposal('aaaa0001','Absent statement.')],
                                       [second,new,first,new])
        self.assertEqual([(s.uid,s.span_text) for s in result.spans],[(x['uid'],x['span_text']) for x in (first,second,new)])
        self.assertEqual(len(provider.calls),3)
        self.assertEqual(len(result.spans),len({(s.uid,s.locator.body_sha256,s.locator.char_start,s.locator.char_end) for s in result.spans}))

    def test_failed_repair_preserves_earlier_valid_evidence(self):
        valid=self.proposal('aaaa0002','Beta late.');bad=self.proposal('aaaa0001','Absent statement.')
        result,provider=self.run_order([valid,bad],[bad])
        self.assertEqual([(s.uid,s.span_text) for s in result.spans],[('aaaa0002','Beta late.')])
        self.assertEqual(len(provider.calls),3)


class IdentifierView(unittest.TestCase):
    def test_literal_source_fences_parse_and_guard_without_normalizing_data(self):
        text='The source quotes ```json {"ok":true} ``` as literal documentation.'
        raw,(windows,_)=plan(text);item=stage.model_copy_payload(UID,raw,windows)['copyable_spans'][0]
        response=json.dumps({'spans':[item]})
        for message in (response,'```json\n'+response+'\n```'):
            parsed=stage.parse_model_json(message,field='c2')
            proposals=stage._proposals_from(parsed)
            accepted,rejected=stage._guard_batch(proposals,{UID:raw},{UID:windows})
            self.assertFalse(rejected);self.assertEqual(accepted[0].span_text,text)
            self.assertEqual(parsed.original_text,message)
        normal=stage._unwrap_one_fence
        def old_marker_count(message,field):
            markers=message.count('```')
            if markers and not (markers==2 and message.startswith('```json\n') and message.endswith('```')):
                raise stage.StageCRefusal(stage.REASON_RESPONSE_CONTRACT,'old marker-count refusal')
            return normal(message,field)
        with mock.patch.object(stage,'_unwrap_one_fence',side_effect=old_marker_count):
            self.assertEqual(stage.parse_model_json('{"spans":[]}',field='c2').value,{'spans':[]})
            with self.assertRaises(stage.StageCRefusal):stage.parse_model_json(response,field='c2')
        wrong=stage._SpanProposal(UID,text.replace('true','false'))
        self.assertFalse(stage._guard_batch((wrong,),{UID:raw},{UID:windows})[0])

    def test_strict_json_negative_controls_survive_boundary_only_unwrapping(self):
        valid='{"spans":[]}'
        for bad in ('```JSON\n'+valid+'\n```','```json\n'+valid,
                    '```json\n'+valid+'\n```\n```json\n'+valid+'\n```',
                    '```json\n```json\n'+valid+'\n```\n```',
                    '{"spans":[],"spans":[]}','{"spans":[],"extra":true}',
                    '{"spans":NaN}','{"spans":Infinity}',
                    valid+' prose','prose '+valid,
                    json.dumps({'spans':[{'uid':UID,'span_text':'x'*4096}]})):
            with self.subTest(bad=bad[:40]):
                with self.assertRaises(stage.StageCRefusal):
                    stage.parse_model_json(bad,field='c2')

    def test_complete_objects_keep_source_membership_and_machine_provenance(self):
        raw,(windows,_)=plan(TEXT)
        machine=stage.source_copy_payload(UID,raw,windows)
        model=stage.model_copy_payload(UID,raw,windows)
        self.assertEqual(set(model),{'uid','copyable_spans'})
        self.assertIn('body_sha256',machine);self.assertIn('source_ranges',machine)
        self.assertIn('section_intent',machine)
        self.assertNotIn(machine['body_sha256'],json.dumps(model))
        for item,coordinates in zip(model['copyable_spans'],machine['source_ranges']):
            self.assertEqual(set(item),{'uid','span_text'});self.assertEqual(item['uid'],UID)
            self.assertIn(item['span_text'],machine['copyable_spans'])
            self.assertEqual(item['span_text'],raw.decode()[coordinates[0]:coordinates[1]])
            proposal=stage._proposals_from(stage.parse_model_json(json.dumps({'spans':[item]}),field='c2'))
            self.assertTrue(stage._guard_batch(proposal,{UID:raw},{UID:windows})[0])
        quote=cli_module()._admission_quote
        common=dict(system=stage.C2_SYSTEM_PROMPT,max_tokens=stage.C2_MAX_OUTPUT_TOKENS)
        before=quote(stage.C2_TASK_CLASS,{'survivors':[machine]},**common)
        after=quote(stage.C2_TASK_CLASS,{'survivors':[model]},**common)
        self.assertNotEqual(before.request_sha256,after.request_sha256)

    def test_hash_uid_still_refused_and_source_text_hash_is_not_scrubbed(self):
        text='The literal '+('a'*64)+' remains source evidence.'
        raw,(windows,_)=plan(text);payload=stage.model_copy_payload(UID,raw,windows)
        item=payload['copyable_spans'][0]
        self.assertIn('a'*64,item['span_text'])
        bad=dict(item,uid=hashlib.sha256(raw).hexdigest())
        with self.assertRaises(stage.StageCRefusal):
            stage._proposals_from(stage.parse_model_json(json.dumps({'spans':[bad]}),field='c2'))
        wrong=dict(item,uid='ffff0000')
        proposals=stage._proposals_from(stage.parse_model_json(json.dumps({'spans':[wrong]}),field='c2'))
        self.assertFalse(stage._guard_batch(proposals,{UID:raw},{UID:windows})[0])


class IdentifierPipeline(StageCCase):
    BODIES={UID:'# Named heading\n\n'+TEXT}

    def test_initial_and_repair_wire_has_no_opaque_metadata_but_private_plan_keeps_it(self):
        raw=self.BODIES[UID].encode();text=raw.decode();heading='# Named heading';start=len(heading)+2
        section=stage.SourceSection(heading,0,len(heading),len(text),'atx')
        selected=(stage.SourceWindow(start,len(text),text[start:],hashlib.sha256(text[start:].encode()).hexdigest(),
                  hashlib.sha256(raw).hexdigest(),(section,)),)
        windows,_=stage.canonical_copy_windows(raw,selected)
        machine=stage.source_copy_payload(UID,raw,windows)
        self.assertTrue(machine['section_intent'])
        recording=self.provider();seen=[]
        def provider(task,messages,**kwargs):
            payload=json.loads(messages[0]['content'])
            if task==stage.C2_TASK_CLASS:
                seen.append(payload)
                rendered=messages[0]['content']
                self.assertNotIn(machine['body_sha256'],rendered)
                self.assertNotIn(machine['section_intent'][0]['heading_sha256'],rendered)
                self.assertNotIn('source_ranges',rendered);self.assertNotIn('section_intent',rendered)
                self.assertEqual(set(payload['survivors'][0]),{'uid','copyable_spans'})
                answer=([{'uid':UID,'span_text':'An absent sentence.'}] if len(seen)==1
                        else payload['survivors'][0]['copyable_spans'])
                recording.script(task,[{'spans':answer}])
            return recording(task,messages,**kwargs)
        result=self.run_stage_c(provider=provider,body_reader=lambda uid:raw,source_windows={UID:selected})
        self.assertEqual(len(seen),2);self.assertEqual(seen[0]['survivors'],seen[1]['survivors'])
        self.assertEqual(len(result.model_calls),3);self.assertTrue(result.spans)
        self.assertEqual(machine,stage.source_copy_payload(UID,raw,windows))


if __name__=='__main__':unittest.main()
