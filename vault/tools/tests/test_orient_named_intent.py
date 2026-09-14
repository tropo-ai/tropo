#!/usr/bin/env python3
"""Named-query intent through the actual packet, on unrelated source fixtures."""
import sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parents[1])]
import unittest
import json
import sqlite3
from unittest import mock
from vault.tools.tests.test_orient_completion import RecallFixture, BODY, GRAPH, META, DENIED
from lib import distiller_query as dq

class NamedIntent(RecallFixture):
    def test_phrase_order_punctuation_subtitle_and_generic_negatives(self):
        for title in ['Urban Sensor Handbook', 'Urban Sensor Handbook — Field edition']:
            self.assertTrue(dq.named_query_evidence('Use the URBAN Sensor Handbook, please.', {'title':title})['titles'])
        for query in ['Sensor Urban Handbook', 'Urban coastal Sensor field Handbook', 'Urban weather handbook']:
            self.assertFalse(dq.named_query_evidence(query, {'title':'Urban Sensor Handbook'})['titles'])
        self.assertFalse(dq.named_query_evidence('Use the handbook', {'title':'Handbook'})['titles'])

    def test_whole_symbolic_tag_not_fragment_or_body_text(self):
        for query in ('What failed for X7?', 'What failed for X7.', 'What failed for X7. Next question'):
            self.assertEqual(dq.named_query_evidence(query, {'tags':['X7']})['tags'], ['X7'])
        for query, record in [('X70 status',{'tags':['X7']}), ('X7 status',{'tags':['prefix-X7']}), ('X7 status',{'body':'X7'}), ('X7.2 status',{'tags':['X7']}), ('X7/2 status',{'tags':['X7']})]:
            self.assertFalse(dq.named_query_evidence(query,record)['tags'])

    def test_actual_index_json_tag_column_preserves_authored_label(self):
        for r in self.records:
            r['tags']=['X7'] if r['uid']==BODY else []
        self.build()
        with sqlite3.connect(self.db) as conn:
            conn.execute('ALTER TABLE entries ADD COLUMN tags TEXT')
            for r in self.records:
                conn.execute('UPDATE entries SET tags=? WHERE uid=?',(json.dumps(r['tags']),r['uid']))
        scores=[]
        for question in ('What failed in X7?', 'What failed in X7.'):
            result=self.packet(task_uid=None,question=question,terms=()).evidence
            row=next(r for r in result['inventory'] if r['uid']==BODY)
            self.assertEqual(row['feature_evidence']['retrieval_match']['kind'],'named-tag')
            self.assertEqual(row['feature_evidence']['retrieval_match']['named_query']['tags'],['X7'])
            scores.append(row['score'])
        self.assertEqual(scores[0],scores[1])

    def test_leading_topic_labels_use_actual_frontmatter_and_not_middle_fragments(self):
        for r in self.records:
            r['tags']=['X7-phase-2'] if r['uid']==BODY else []
        self.build()
        packet=self.packet(task_uid=None,question='Why did X7 fail?',terms=()).evidence
        row=next(r for r in packet['inventory'] if r['uid']==BODY)
        evidence=row['feature_evidence']['retrieval_match']
        self.assertEqual(evidence['kind'],'named-topic')
        self.assertEqual(evidence['named_query']['tag_matches'],[{'authored_tag':'X7-phase-2','matched_label':'x7','basis':'leading-topic'}])
        self.assertFalse(evidence['explicit_selection'])
        for query, tag in [('X7.2?', 'X7-phase-2'), ('X7?', 'prefix-X7'), ('X7?', 'X70-phase-2')]:
            self.assertFalse(dq.named_query_evidence(query,{'tags':[tag]})['tags'])

    def test_named_title_beats_broad_body_and_removal_reverses_actual_order(self):
        question='Which Urban Sensor Handbook should guide a new operating procedure and which checks must it preserve?'
        self.records=[r for r in self.records if r['uid'] in (BODY,GRAPH)]
        for r in self.records:
            r.update(status='active',state='active')
            if r['uid']==BODY:r.update(title='Urban Sensor Handbook',type='note',body='Sensor reference.\n')
            else:r.update(title='Operating checks',type='capsule',body=(question+'\n')*20)
        self.build()
        kwargs=dict(task_uid=None,question=question,terms=(),k=1)
        actual=self.packet(**kwargs).evidence
        self.assertEqual(actual['selected_uids'],[BODY])
        with mock.patch.object(dq,'named_query_evidence',return_value={'titles':[],'tags':[]}):
            removed=self.packet(**kwargs).evidence
        self.assertEqual(removed['selected_uids'],[GRAPH])
        self.assertEqual(self.packet(**kwargs).evidence['selected_uids'],[BODY])
        winner=actual['inventory'][0]
        self.assertEqual(winner['feature_evidence']['retrieval_match']['kind'],'named-title')
        self.assertFalse(winner['feature_evidence']['retrieval_match']['explicit_selection'])
        self.assertAlmostEqual(winner['score'],sum(winner['contributions'].values()))

    def test_multiple_named_labels_stay_visible_hidden_label_cannot_change_rank(self):
        for r in self.records:
            r['tags']=['X7'] if r['uid'] in (BODY,META,DENIED) else []
            if r['uid'] in (BODY,META):r['body']='A current issue.\n'
        self.build()
        args=dict(task_uid=None,question='What failed in X7?',terms=(),k=8)
        before=self.packet(**args).evidence
        rows={r['uid']:r for r in before['inventory']}
        for uid in (BODY,META):
            self.assertEqual(rows[uid]['feature_evidence']['retrieval_match']['kind'],'named-tag')
        self.assertNotIn(DENIED,rows)
        self.records=[r for r in self.records if r['uid']!=DENIED]
        self.build()
        self.assertEqual(before,self.packet(**args).evidence)

if __name__=='__main__':unittest.main(verbosity=2)
