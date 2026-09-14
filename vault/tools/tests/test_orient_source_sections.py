"""Unrelated authored-section intent controls; no actual gold or providers."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock
sys.path[:0]=[str(Path(__file__).resolve().parents[3]),str(Path(__file__).resolve().parents[1])]
from lib import orient_stage_c as stage
from vault.tools.tests import test_orient_source_windows as windows

TITLE='Mariner Operations Manual v7.2.docx'
QUERY='In the Mariner Operations Manual v7.2, what recovery procedure prevents restart failure?'
DECOY='Mariner Operations Manual v7.2 explains actual source outcomes and what recovery procedure prevents restart failure. '
PASSAGE='The operator must isolate the amber relay before the turbine restarts.'
def source(heading='2.3 Recovery Procedures'):
    return ('# Mariner Operations Manual v7.2\n'+DECOY*250+'\n\n'+heading+'\n\n'+PASSAGE+'\n\n2.4 Routine Logs\n\n'+DECOY*200).encode()


class NamedSections(unittest.TestCase):
    def select(self,raw,query=QUERY):return stage.select_source_windows(raw,query,source_title=TITLE)
    def test_named_plural_section_beats_document_title_decoys_and_removal_reverses(self):
        raw=source();chosen=self.select(raw)
        self.assertIn(PASSAGE,stage.source_window_payload('aaaa0001',raw,chosen)['body'])
        sections=stage.source_window_sections(chosen)
        self.assertEqual([s['heading_text'] for s in sections],['2.3 Recovery Procedures'])
        with mock.patch.object(stage,'_named_source_sections',return_value=()):
            old=self.select(raw)
        self.assertNotIn(PASSAGE,stage.source_window_payload('aaaa0001',raw,old)['body'])
        self.assertLessEqual(len(stage.source_window_payload('aaaa0001',raw,chosen)['body'].encode()),8000)

    def test_atx_numbered_punctuation_and_source_exact_heading_maps(self):
        for heading in ('## Recovery Procedures','## 2.3 Recovery Procedures','2.3 Recovery Procedures:'):
            with self.subTest(heading=heading):
                raw=source(heading);chosen=self.select(raw)
                payload=stage.source_window_payload('aaaa0001',raw,chosen)
                self.assertIn(PASSAGE,payload['body'])
                for section in stage.source_window_sections(chosen):
                    self.assertEqual(raw.decode()[section['heading_start']:section['heading_end']],section['heading_text'])
                self.assertTrue(any(row.get('named_sections') for row in payload['source_windows']))
                # Heading text is not duplicated outside the capped provider body.
                self.assertNotIn('heading_text',json.dumps(payload['source_windows']))

    def test_title_generic_ordinary_prose_and_fenced_headings_do_not_gain_priority(self):
        for heading in ('Recovery','2.3 Mariner Operations Manual v7.2','The recovery procedures are ordinary prose.',
                        '```text\n2.3 Recovery Procedures\n```','2.3 Cooling Systems'):
            with self.subTest(heading=heading):
                raw=source(heading)
                self.assertEqual(stage.source_window_sections(self.select(raw)),[])
                with mock.patch.object(stage,'_named_source_sections',return_value=()):legacy=self.select(raw)
                self.assertEqual(self.select(raw),legacy)

    def test_section_ends_at_peer_heading_and_nested_heading_keeps_parent_scope(self):
        text='## Recovery Procedures\nPrepare.\n### Relay Details\nInspect.\n## Routine Logs\nIgnore.'
        sections=stage._named_source_sections(text,QUERY,TITLE)
        self.assertEqual(len(sections),1)
        self.assertEqual(sections[0].section_end,text.index('## Routine Logs'))

    def test_native_repair_reuses_exact_named_window_payload(self):
        fixture=windows.NativePipeline();fixture.setUp();self.addCleanup(fixture.doCleanups)
        raw=source();chosen=self.select(raw)
        provider=fixture.provider()
        provider.script(stage.C2_TASK_CLASS,[{'spans':[{'uid':'aaaa0001','span_text':'Not in source.'}]},
            {'spans':[{'uid':'aaaa0001','span_text':PASSAGE}]}])
        result=fixture.run_stage_c(provider=provider,body_reader=lambda uid:raw,
                                  source_windows={'aaaa0001':chosen})
        payloads=[json.loads(call['messages'][0]['content']) for call in provider.calls if call['task']==stage.C2_TASK_CLASS]
        self.assertEqual(len(payloads),2)
        self.assertEqual(payloads[0]['survivors'],payloads[1]['survivors'])
        self.assertNotIn('section_intent',payloads[0]['survivors'][0])
        self.assertTrue(stage.source_copy_payload('aaaa0001',raw,
            stage.canonical_copy_windows(raw,chosen)[0])['section_intent'])
        self.assertEqual(result.spans[0].locator.char_start,raw.decode().index(PASSAGE))
        self.assertEqual(len(provider.calls),3)

    def test_utf8_and_unsent_exact_source_stay_guarded(self):
        raw=source().replace(b'amber','ambré'.encode());chosen=self.select(raw)
        payload=stage.source_window_payload('aaaa0001',raw,chosen)
        self.assertLessEqual(len(payload['body'].encode()),8000)
        unsent='A secret unsent instruction appears only at the far end.'
        raw+=('\n2.5 Other Information\n'+DECOY*80+unsent).encode()
        chosen=self.select(raw)
        self.assertNotIn(unsent,stage.source_window_payload('aaaa0001',raw,chosen)['body'])
        guarded,rejected=stage._guard_batch((stage._SpanProposal('aaaa0001',unsent),),{'aaaa0001':raw},{'aaaa0001':chosen})
        self.assertEqual(guarded,[]);self.assertEqual(len(rejected),1)


class NativeNamedSection(windows.PacketWindows):
    # Reuse the actual CLI/capture/metered/guard assertions with unrelated body,
    # plus the original stale-quote and parse-refusal artifact controls.
    def setUp(self):
        super().setUp()
        self.patches=[mock.patch.object(windows,'DEEP',source()),mock.patch.object(windows,'TARGET',PASSAGE),
                      mock.patch.object(windows,'QUERY',QUERY)]
        for patch in self.patches:patch.start();self.addCleanup(patch.stop)
        raw=self.path.read_text();header=raw[:raw.index('---',4)+3]
        import re
        header=re.sub(r'(?m)^title:.*$', 'title: '+TITLE, header)
        self.path.write_text(header+'\n'+source().decode())
        import sqlite3
        with sqlite3.connect(self.fixture.db) as db:
            db.execute('UPDATE entries_fts SET body=? WHERE uid=?',(source().decode(),windows.OVERLAP))
            row=next(row for row in self.fixture.records if row['uid']==windows.OVERLAP)
            row['title']=TITLE
            db.execute('UPDATE entries SET title=?,fm_json=? WHERE uid=?',(TITLE,json.dumps(row),windows.OVERLAP))


if __name__=='__main__':unittest.main()
