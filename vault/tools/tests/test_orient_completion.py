#!/usr/bin/env python3
"""A1 first recall slice. Unimplemented AC classes are deliberately absent."""
from __future__ import annotations
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / 'vault/tools'
sys.path[:0] = [str(ROOT), str(TOOLS)]
from vault.tools.tests import test_distiller as legacy
from vault.tools.tests import tsx_runtime
from lib import orient_context as oc, orient_stage_c as stage, normalized_body_hash as hashes
from lib import distiller_query as dq

MANIFEST = json.loads((Path(__file__).parent / 'fixtures/orient-completion/recall/manifest.json').read_text())
TASK = MANIFEST['task']
GRAPH, BODY, META, OVERLAP, HISTORY, DENIED = [r['uid'] for r in MANIFEST['records'][1:]]


def cli_module():
    spec = importlib.util.spec_from_file_location('orient_completion_cli', TOOLS / 'tropo-orient.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class RecallFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.roots = legacy._RootFactory()
        self.addCleanup(self.roots.cleanup)
        self.records = copy.deepcopy(MANIFEST['records'])
        self.build()

    def build(self):
        (self.root / 'vault/files').mkdir(parents=True, exist_ok=True)
        self.db = self.root / 'vault/00-index.sqlite'
        if self.db.exists():
            self.db.unlink()
        conn = sqlite3.connect(self.db)
        conn.execute('CREATE TABLE entries(uid TEXT PRIMARY KEY, title TEXT, type TEXT, status TEXT, state TEXT, path TEXT, extraction_scope TEXT, fm_json TEXT)')
        conn.execute('CREATE TABLE edges(src_uid TEXT, rel TEXT, dst_uid TEXT)')
        conn.execute('CREATE VIRTUAL TABLE entries_fts USING fts5(uid UNINDEXED, title, body)')
        self.fx = legacy._OrientFixture(self.roots)
        for rec in self.records:
            self.fx.node(rec['uid'], legacy.PRIV_ALICE if rec.get('hidden') else legacy.TEAM,
                         type_=rec['type'], status=rec['status'], state=rec.get('state', 'active'))
            path = self.root / rec['path']
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('---\nuid: ' + rec['uid'] + '\ntype: ' + rec['type'] + '\n---\n' + rec['body'])
            conn.execute('INSERT INTO entries VALUES (?,?,?,?,?,?,?,?)',
                (rec['uid'],rec['title'],rec['type'],rec['status'],rec.get('state','active'),rec['path'],'argo-reference',json.dumps(rec)))
            conn.execute('INSERT INTO entries_fts VALUES (?,?,?)',(rec['uid'],rec['title'],rec['body']))
        ids = {r['uid'] for r in self.records}
        for src, rel, dst in MANIFEST['edges']:
            if src in ids and dst in ids:
                self.fx.rel(src,dst,rel)
                conn.execute('INSERT INTO edges VALUES (?,?,?)',(src,rel,dst))
        conn.commit()
        conn.close()
        # Scoped imported readers require the complete current ownership index and its parser.
        (self.root / 'vault/00-index.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in self.records))
        tools = self.root / 'vault/tools'
        if not tools.exists():
            tools.symlink_to(TOOLS, target_is_directory=True)
        self.projection = self.fx.projection()

    def packet(self, **kwargs):
        args = dict(task_uid=TASK, principal=legacy.BOB, viewer=legacy.bob(),
                    projection=self.projection, terms=('quartz',), k=8,
                    ranking_time=MANIFEST['ranking_time'])
        args.update(kwargs)
        return oc.assemble_packet(self.root, **args)

    def cli(self, *args, expect=0):
        cli = cli_module()
        output = io.StringIO()
        with mock.patch.object(cli, 'ROOT', self.root), \
             mock.patch.object(cli.vp.ViewerProjection, 'from_repo_root', return_value=self.projection), \
             mock.patch.object(cli, '_principals', return_value={}), \
             mock.patch.object(sys, 'argv', ['tropo-orient.py', '--as', legacy.BOB, *args]), \
             contextlib.redirect_stdout(output):
            code = cli.main()
        self.assertEqual(code, expect, output.getvalue())
        return json.loads(output.getvalue())


class RecallAndSources(RecallFixture):
    def test_complete_graph_metadata_body_union_reaches_actual_cli_packet(self):
        payload = self.cli('--task',TASK,'--terms','quartz','--packet')
        ev = payload['evidence']
        rows = {row['uid']:row for row in ev['inventory']}
        self.assertEqual(set(rows),set(MANIFEST['must_recall']))
        self.assertEqual(rows[GRAPH]['match_sources'],['graph'])
        self.assertEqual(rows[BODY]['match_sources'],['body-fts'])
        self.assertEqual(rows[META]['match_sources'],['metadata'])
        self.assertEqual(rows[OVERLAP]['match_sources'],['graph','body-fts'])
        self.assertTrue(ev['recall']['complete'])
        self.assertEqual(ev['snapshot']['source_completeness'],'unknown')
        self.assertEqual(ev['pruning']['body_rot_screened'],False)
        self.assertIsNone(ev['usage']['used'])
        self.assertEqual(payload['observations']['model_calls'],0)

    def test_titled_task_and_one_home_sources_reach_json_feed_and_board_together(self):
        feed = self.root / 'feed.md'
        payload = self.cli('--task',TASK,'--terms','quartz','--packet','--json','--board','--for-librarian',str(feed))
        blocks = {block['uid']:block for block in payload['evidence']['blocks']}
        self.assertIn(TASK,blocks)
        self.assertIn(OVERLAP,blocks)
        for uid in (TASK,OVERLAP):
            rec = next(r for r in self.records if r['uid']==uid)
            self.assertEqual(blocks[uid]['locator'],str(self.root / rec['path']))
            self.assertEqual(blocks[uid]['text'],rec['body'])
            self.assertIn(rec['body'],feed.read_text())
        board = Path(payload['observations']['board_written'])
        self.assertIn(str(self.root / self.records[4]['path']),board.read_text())

    def test_json_and_feed_compose_without_packet_flag_and_budget_is_explicit(self):
        feed=self.root/'bounded-feed.md'
        payload=self.cli('--task',TASK,'--json','--for-librarian',str(feed),'--body-budget','0')
        self.assertTrue(payload['ok'])
        self.assertTrue(feed.exists())
        ev=payload['packet']['evidence']
        self.assertEqual(ev['blocks'],[])
        self.assertEqual(next(s for s in ev['body_states'] if s['uid']==TASK)['reason'],'body-budget')

    def test_no_provider_is_called_on_normal_or_missing_channel_paths(self):
        from lib import metered_model
        with mock.patch.object(metered_model,'call',side_effect=AssertionError('unexpected provider')):
            self.packet()
            with sqlite3.connect(self.db) as conn:
                conn.execute('DROP TABLE entries_fts')
            self.packet()

    def test_k_does_not_bound_recall_and_inventory_can_be_paged(self):
        for n in range(300):
            uid = f'f015bb{n:06x}'
            self.records.append(dict(uid=uid,title='Quartz extra',type='note',status='active',path=f'vault/files/{uid}.md',body='A bounded body.\n'))
        self.build()
        small, large = self.packet(k=1), self.packet(k=8)
        self.assertEqual(small.evidence['inventory'],large.evidence['inventory'])
        self.assertEqual(small.evidence['recall']['total'],306)
        self.assertEqual(len(small.evidence['selected_uids']),1)
        all_rows=[]
        offset=0
        while True:
            page=small.page(offset,37)
            all_rows.extend(page['items'])
            if page['next_offset'] is None:
                break
            offset=page['next_offset']
        self.assertEqual(all_rows,small.evidence['inventory'])

    def test_denied_matches_and_explicit_seeds_leave_no_trace(self):
        baseline=self.packet().evidence_json
        seeded=self.packet(include_uids=(DENIED,),exclude_uids=(DENIED,)).evidence_json
        self.assertEqual(baseline,seeded)
        self.assertNotIn(DENIED,baseline)
        self.assertNotIn('secret',baseline)
        self.records=[r for r in self.records if r['uid']!=DENIED]
        self.build()
        self.assertEqual(baseline,self.packet().evidence_json)

    def test_denied_malformed_metadata_cannot_change_packet_or_cli(self):
        packet_before=self.packet().evidence_json
        cli_before=self.cli('--task',TASK,'--terms','quartz','--packet','--ranking-time',MANIFEST['ranking_time'])['evidence']
        for malformed in ('{', '[]'):
            with sqlite3.connect(self.db) as conn:
                conn.execute('UPDATE entries SET fm_json=? WHERE uid=?',(malformed,DENIED))
            with self.subTest(metadata=malformed,surface='packet'):
                self.assertEqual(self.packet().evidence_json,packet_before)
            with self.subTest(metadata=malformed,surface='cli'):
                self.assertEqual(self.cli('--task',TASK,'--terms','quartz','--packet','--ranking-time',MANIFEST['ranking_time'])['evidence'],cli_before)

    def test_visible_malformed_metadata_still_refuses_packet_and_cli(self):
        for malformed in ('{', '[]'):
            with self.subTest(metadata=malformed):
                with sqlite3.connect(self.db) as conn:
                    conn.execute('UPDATE entries SET fm_json=? WHERE uid=?',(malformed,BODY))
                with self.assertRaisesRegex(ValueError,'index metadata'):
                    self.packet()
                result=self.cli('--task',TASK,'--terms','quartz','--packet',expect=1)
                self.assertFalse(result['ok'])
                self.assertIn('index metadata',result['error'])
                self.assertNotIn('evidence',result)

    def test_unresolved_authority_still_refuses_packet_and_cli(self):
        # A real projection with no resolved authority must never acquire a
        # permissive fallback from the consumer's metadata ordering change.
        self.projection=legacy.ViewerProjection(self.projection._graph)
        with self.assertRaisesRegex(ValueError,'viewer projection unavailable'):
            self.packet()
        result=self.cli('--task',TASK,'--packet',expect=1)
        self.assertFalse(result['ok'])
        self.assertEqual(result['error'],'viewer projection unavailable')

    def test_unresolved_anchor_retains_available_body_and_metadata_recall(self):
        ev=self.cli('--task','deadbeef','--terms','quartz','--packet')['evidence']
        self.assertIsNone(ev['anchor']['uid'])
        self.assertTrue({BODY,META,OVERLAP}.issubset({r['uid'] for r in ev['inventory']}))
        ev2=self.cli('--question','quartz','--packet')['evidence']
        self.assertEqual(ev2['anchor']['uid'],META)
        self.assertEqual(ev2['anchor']['status'],'resolved')
        self.assertIn(BODY,{r['uid'] for r in ev2['inventory']})

    def test_missing_fts_is_partial_and_does_not_erase_graph_or_metadata(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute('DROP TABLE entries_fts')
        ev=self.packet().evidence
        self.assertFalse(ev['recall']['complete'])
        self.assertEqual(ev['recall']['channels']['body-fts'],'unavailable')
        self.assertTrue({GRAPH,META}.issubset({r['uid'] for r in ev['inventory']}))
        self.assertNotIn(BODY,{r['uid'] for r in ev['inventory']})

    def test_index_only_reference_stays_an_observation_and_consumes_no_body_slot(self):
        baseline=self.packet().evidence
        ghost='deadbeef'
        self.fx._node_root[ghost]=self.roots.manifest_root(legacy.TEAM)
        self.fx.rel(TASK,ghost,'refs')
        self.projection=self.fx.projection()
        with sqlite3.connect(self.db) as conn:
            conn.execute('INSERT INTO edges VALUES (?,?,?)',(TASK,'refs',ghost))
        ev=self.packet().evidence
        self.assertEqual(ev['inventory'],baseline['inventory'])
        self.assertEqual(ev['selected_uids'],baseline['selected_uids'])
        self.assertEqual([r['raw_target'] for r in ev['reference_observations']],[ghost])
        self.assertNotIn(ghost,{r['uid'] for r in ev['body_states']})

    def test_body_channel_fault_changes_consumer_and_restore_recovers(self):
        baseline=self.packet().evidence
        with mock.patch.object(dq.SqliteQueryIndex,'search_body_uids',return_value=()):
            fault=self.packet().evidence
        self.assertIn(BODY,{r['uid'] for r in baseline['inventory']})
        self.assertNotIn(BODY,{r['uid'] for r in fault['inventory']})
        self.assertEqual(baseline,self.packet().evidence)

    def test_source_capture_is_immutable_and_changed_locator_is_unavailable(self):
        records={r['uid']:r for r in self.records}
        reader=stage.StudioBodyReader(self.root,self.root/'vault/files',records)
        source=reader.source(TASK)
        self.assertIs(reader.source(TASK),source)
        self.assertEqual(source.body,hashes.post_fence_body_bytes_from_bytes(source.source_bytes))
        path=Path(source.citation_path)
        path.write_bytes(path.read_bytes()+b'Changed after capture.\n')
        ev=self.packet(body_reader=reader).evidence
        self.assertNotIn(TASK,{b['uid'] for b in ev['blocks']})
        self.assertEqual(next(s for s in ev['body_states'] if s['uid']==TASK)['status'],'unavailable')
        fresh=self.packet().evidence
        self.assertIn('Changed after capture.',next(b for b in fresh['blocks'] if b['uid']==TASK)['text'])

    def test_pinned_evidence_is_deterministic_and_defensively_immutable(self):
        first,second=self.packet(),self.packet()
        self.assertEqual(first.evidence_json,second.evidence_json)
        self.assertNotEqual(first.observations_json,second.observations_json)
        copy=first.evidence
        copy['inventory'].clear()
        self.assertTrue(first.evidence['inventory'])
        self.assertEqual(first.evidence['snapshot']['identity'],second.evidence['snapshot']['identity'])


class EventActivity(RecallFixture):
    def write_events(self, *events):
        folder = self.root / 'vault/events/streams'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'aaaaaaaaaaaaaaaa.jsonl').write_text(
            ''.join(json.dumps(event) + '\n' for event in events))

    def event(self, seq, **overrides):
        uid = 'evt_aaaaaaaaaaaaaaaa_' + str(seq).zfill(8)
        event = dict(specversion='1.0', id=uid, event_uid=uid,
                     type='tropo.message.sent', source='/agents/sender',
                     source_uid=legacy.ALICE, lifecycle='evergreen',
                     time='2026-09-13T12:00:' + str(seq).zfill(2) + 'Z',
                     subject=TASK, data={'body': 'progress', 'reply_required': True})
        event.update(overrides)
        return event

    def test_cli_shows_nonterminal_progress_then_actual_terminal_reply_without_writes(self):
        request = self.event(1)
        progress = self.event(2, type='tropo.message.replied', subject=legacy.ALICE,
            causationid=request['event_uid'], data={'body': 'working', 'final': False})
        self.write_events(request, progress)
        before = {str(p):p.read_bytes() for p in (self.root/'vault/events').rglob('*') if p.is_file()}
        first = self.cli('--task',TASK,'--packet')['evidence']['activity']
        self.assertEqual(first['status'],'complete')
        self.assertEqual(first['count'],2)
        self.assertEqual(first['events'][0]['request_state'],'progress')
        self.assertEqual(first['events'][1]['correlation'],request['event_uid'])
        self.assertEqual(before,{str(p):p.read_bytes() for p in (self.root/'vault/events').rglob('*') if p.is_file()})
        terminal = self.event(3,type='tropo.message.replied',subject=legacy.ALICE,
            correlationid=request['event_uid'],data={'body':'done','final':True})
        self.write_events(request,progress,terminal)
        second = self.packet().evidence['activity']
        self.assertEqual(second['events'][0]['request_state'],'answered')
        self.assertEqual(second['count'],3)

    def test_hidden_segments_unrelated_references_and_duplicate_events(self):
        visible = self.event(1)
        hidden = self.event(2, segment=legacy.PRIV_ALICE, data={'body':'secret'})
        unrelated = self.event(3,subject=DENIED,data={'body':'unrelated'})
        self.write_events(visible,hidden,unrelated,visible)
        activity = self.packet().evidence['activity']
        self.assertEqual(activity['count'],1)
        self.assertNotIn('secret',json.dumps(activity))
        self.assertNotIn(DENIED,json.dumps(activity))

    def test_additive_viewer_addressed_scope_and_reader_removal_change_packet(self):
        addressed = self.event(1,subject=legacy.BOB,data={'body':'to viewer'})
        self.write_events(addressed)
        baseline=self.packet().evidence
        self.assertEqual(baseline['activity']['count'],1)
        with mock.patch.object(oc,'_event_activity',return_value={'status':'not-executed','events':[]}):
            broken=self.packet().evidence
        self.assertNotEqual(baseline['activity'],broken['activity'])
        self.assertNotEqual(baseline['snapshot']['identity'],broken['snapshot']['identity'])
        self.assertEqual(baseline,self.packet().evidence)

    def test_conflicting_event_identity_reports_unavailable_not_empty_complete(self):
        event=self.event(1)
        changed=copy.deepcopy(event);changed['data']['body']='changed'
        self.write_events(event,changed)
        activity=self.packet().evidence['activity']
        self.assertEqual(activity['status'],'unavailable')
        self.assertIsNone(activity['count'])


class RankingAndScope(RecallFixture):
    def test_scores_reconstruct_from_existing_one_ranker(self):
        ev=self.packet(k=1).evidence
        self.assertEqual([r['score'] for r in ev['inventory']],sorted([r['score'] for r in ev['inventory']],reverse=True))
        for row in ev['inventory']:
            self.assertEqual(row['score'],sum(row['contributions'][name] for name in ev['ranking']['contribution_order']))
        self.assertEqual(ev['ranking']['profile_id'],'orient-current-ranking/4')
        self.assertEqual(ev['ranking']['contribution_order'][-2:],['recency','retrieval_match'])
        for row in ev['inventory']:
            for name,value in row['feature_values'].items():
                self.assertEqual(row['contributions'][name],ev['ranking']['profile'][name]*value)
        self.assertIn(HISTORY,{r['uid'] for r in ev['inventory']})

    def test_explicit_scope_is_visible_reversible_and_never_changes_sources(self):
        before={str(p):p.read_bytes() for p in self.root.rglob('*.md')}
        baseline=self.packet().evidence
        changed=self.packet(exclude_uids=(GRAPH,),include_uids=(HISTORY,)).evidence
        self.assertEqual(changed['scope']['exclude_uids'],[GRAPH])
        self.assertNotIn(GRAPH,changed['selected_uids'])
        self.assertIn(HISTORY,changed['selected_uids'])
        self.assertTrue(next(r for r in changed['inventory'] if r['uid']==HISTORY)['historical'])
        self.assertFalse(next(r for r in changed['inventory'] if r['uid']==HISTORY)['current_authority'])
        self.assertEqual(baseline,self.packet().evidence)
        self.assertEqual(before,{str(p):p.read_bytes() for p in self.root.rglob('*.md')})

    def test_cli_history_current_and_explicit_selection_controls(self):
        current=self.cli('--task',TASK,'--packet','--current')['evidence']
        history=self.cli('--task',TASK,'--packet','--history')['evidence']
        self.assertNotIn(HISTORY,current['selected_uids'])
        self.assertIn(HISTORY,history['selected_uids'])
        explicit=self.cli('--task',TASK,'--packet','--include-uid',BODY,'--exclude-uid',GRAPH)['evidence']
        self.assertIn(BODY,explicit['selected_uids'])
        self.assertNotIn(GRAPH,explicit['selected_uids'])

    def update_metadata(self, updates):
        for record in self.records:
            if record['uid'] in updates:record.update(updates[record['uid']])
        self.build()
        import yaml
        for record in self.records:
            front={k:v for k,v in record.items() if k not in {'path','body','hidden'}}
            (self.root/record['path']).write_text('---\n'+yaml.safe_dump(front,sort_keys=False)+'---\n'+record['body'])

    def test_recency_dates_are_explicit_bounded_unknown_safe_and_never_suppress(self):
        from lib import distiller_ranker as ranker
        reference='2026-09-13T00:00:00Z'
        for value,expected,reason in (
            ('2026-09-13',1.0,None),('2026-08-29',.5,None),('2026-08-01',0.0,None),
            (None,0.0,'modified-time-unavailable'),('bad-date',0.0,'modified-time-unavailable'),
            ('2026-09-14',0.0,'future-modified-time'),(float('nan'),0.0,'modified-time-unavailable')):
            raw,detail=ranker.recency_feature(oc.ranking_timestamp(value),oc.ranking_timestamp(reference))
            self.assertEqual(raw,expected)
            self.assertEqual(detail['reason'],reason)
            self.assertLessEqual(raw*ranker.RECENCY_CAP,.05)
        self.assertEqual(ranker.recency_feature(oc.ranking_timestamp('2026-09-13'),oc.ranking_timestamp(None))[1]['reason'],'reference-time-unavailable')
        self.update_metadata({GRAPH:{'modified':'2026-08-29'},BODY:{'modified':'2026-09-14'},META:{'modified':'garbled'}})
        evidence=self.packet(k=8,ranking_time=reference).evidence
        rows={r['uid']:r for r in evidence['inventory']}
        self.assertAlmostEqual(rows[GRAPH]['contributions']['recency'],.025)
        self.assertEqual(rows[BODY]['contributions']['recency'],0)
        self.assertEqual(rows[META]['contributions']['recency'],0)
        self.assertEqual(rows[BODY]['feature_evidence']['recency']['reason'],'future-modified-time')
        self.assertIn(GRAPH,evidence['selected_uids'])
        import os
        for record in self.records:os.utime(self.root/record['path'],(0,0))
        self.assertEqual(evidence,self.packet(k=8,ranking_time=reference).evidence)

    def test_explicit_reference_beats_recent_high_degree_generic_hub(self):
        hub='f015aaa00008'
        self.records.append(dict(uid=hub,title='Generic governance hub',type='subsystem-hub',status='active',state='active',
            path='vault/files/generic-hub-'+hub+'.md',body='General guidance.\n',modified='2026-09-13'))
        self.update_metadata({GRAPH:{'modified':'2020-01-01'}})
        for uid in (TASK,BODY,META):
            self.fx.rel(uid,hub,'governed_by')
            with sqlite3.connect(self.db) as conn:conn.execute('INSERT INTO edges VALUES (?,?,?)',(uid,'governed_by',hub))
        self.projection=self.fx.projection()
        evidence=self.packet(k=8,ranking_time='2026-09-13T00:00:00Z').evidence
        rows={r['uid']:r for r in evidence['inventory']}
        self.assertEqual(rows[hub]['feature_values']['connectivity'],1.0)
        self.assertEqual(rows[hub]['feature_values']['recency'],1.0)
        self.assertTrue(rows[GRAPH]['feature_evidence']['retrieval_match']['declared_reference'])
        self.assertGreater(rows[GRAPH]['score'],rows[hub]['score'])
        self.assertLess(rows[GRAPH]['rank'],rows[hub]['rank'])

    def test_match_strengths_and_feature_removal_change_the_actual_order(self):
        from lib import distiller_ranker as ranker
        evidence=self.packet(k=8).evidence
        rows={r['uid']:r for r in evidence['inventory']}
        self.assertEqual(rows[BODY]['feature_evidence']['retrieval_match']['kind'],'lexical')
        self.assertEqual(rows[META]['feature_evidence']['retrieval_match']['kind'],'lexical')
        self.assertEqual(rows[BODY]['feature_values']['relation'],ranker.RELATION_STRUCTURAL)
        self.assertEqual(rows[BODY]['feature_evidence']['retrieval_match']['title_tag_coverage'],0)
        self.assertGreater(rows[META]['feature_evidence']['retrieval_match']['title_tag_coverage'],0)
        self.assertGreater(rows[META]['feature_values']['retrieval_match'],rows[BODY]['feature_values']['retrieval_match'])
        self.assertLess(rows[META]['rank'],rows[BODY]['rank'])
        normal=ranker.retrieval_match_feature
        with mock.patch.object(ranker,'retrieval_match_feature',side_effect=lambda *a:(0.0,normal(*a)[1])):
            fault=self.packet(k=8).evidence
        changed={r['uid']:r for r in fault['inventory']}
        self.assertEqual(changed[META]['score'],changed[BODY]['score'])
        self.assertLess(changed[BODY]['rank'],changed[META]['rank'])
        self.assertEqual(evidence,self.packet(k=8).evidence)

    def test_recency_feature_removal_flips_order_with_uid_tie_restore(self):
        from lib import distiller_ranker as ranker
        # Make the two source-only query matches structurally and lexically equal.
        self.update_metadata({BODY:{'title':'Matching quartz','modified':'2026-07-01'},
                              META:{'title':'Matching quartz','body':'Quartz is in this body.\n','modified':'2026-09-13'}})
        normal=self.packet(k=8,ranking_time='2026-09-13T00:00:00Z').evidence
        rows={r['uid']:r for r in normal['inventory']}
        self.assertLess(rows[META]['rank'],rows[BODY]['rank'])
        feature=ranker.recency_feature
        with mock.patch.object(ranker,'recency_feature',side_effect=lambda *a:(0.0,feature(*a)[1])):
            fault=self.packet(k=8,ranking_time='2026-09-13T00:00:00Z').evidence
        rows={r['uid']:r for r in fault['inventory']}
        self.assertEqual(rows[BODY]['score'],rows[META]['score'])
        self.assertLess(rows[BODY]['rank'],rows[META]['rank'])
        self.assertEqual(normal,self.packet(k=8,ranking_time='2026-09-13T00:00:00Z').evidence)

    def test_hidden_metadata_never_enters_ranking_context_or_feature_output(self):
        captured=[]
        normal=oc.distiller.orient_deterministic
        def inspect(*args,**kwargs):
            context=kwargs['ranking_context'];captured.append(context)
            self.assertNotIn(DENIED,context.modified);self.assertNotIn(DENIED,context.matches)
            return normal(*args,**kwargs)
        with mock.patch.object(oc.distiller,'orient_deterministic',side_effect=inspect):
            evidence=self.packet(k=1).evidence
        self.assertEqual(len(captured),1)
        self.assertNotIn(DENIED,json.dumps(evidence))
        self.assertEqual(evidence['recall']['total'],len(MANIFEST['must_recall']))
        self.assertGreater(evidence['recall']['total'],len(evidence['selected_uids']))

    def test_legacy_ranker_bytes_match_frozen_pre_context_implementation(self):
        import types
        from lib import distiller_ranker as ranker
        frozen=json.loads((Path(__file__).parent/'fixtures/orient-completion/ranking/legacy-result.json').read_text())
        members=tuple(types.SimpleNamespace(uid=uid,relation=relation) for uid,relation in
                      ((GRAPH,'ref-of-task'),(BODY,'query-seed'),(META,'governed_by-of-task')))
        circle=types.SimpleNamespace(members=members)
        records={r['uid']:r for r in self.records}
        after=ranker.rank_circle(circle,TASK,legacy.bob(),projection=self.projection,index=ranker.InMemoryRankIndex(records))
        self.assertTrue(after.ok)
        self.assertEqual(frozen['canonical'],after.value.canonical())
        self.assertEqual(frozen['weights'],after.value.weights.as_dict())
        self.assertEqual(set(after.value.members[0].contributions),set(ranker.FEATURE_NAMES))
        context=ranker.RankingContext(legacy.bob(),'2026-09-13T00:00:00Z',{},
            {BODY:{'body':True}},'fixture')
        new=ranker.rank_circle(circle,TASK,legacy.bob(),projection=self.projection,
            index=ranker.InMemoryRankIndex(records),ranking_context=context)
        self.assertTrue(new.ok)
        self.assertEqual(frozen['body_relation'],1.0)
        self.assertEqual(new.value.member(BODY).breakdown.relation,.5)
        result=json.loads(new.value.canonical())
        for member in result['members']:
            self.assertEqual(member['score'],sum(member['contributions'][name] for name in ranker.CURRENT_FEATURE_NAMES))

    def test_default_cockpit_cli_binds_request_time_and_fixed_replay_overrides_it(self):
        import datetime
        before=datetime.datetime.now(datetime.timezone.utc)
        self.update_metadata({GRAPH:{'modified':before.date().isoformat()}})
        actual=self.cli('--task',TASK,'--packet','--caller','cockpit')
        after=datetime.datetime.now(datetime.timezone.utc)
        reference=actual['evidence']['ranking']['reference_time']
        parsed=datetime.datetime.fromisoformat(reference)
        self.assertLessEqual(before,parsed);self.assertLessEqual(parsed,after)
        self.assertEqual(actual['observations']['ranking_reference_time_source'],'request-start')
        row=next(r for r in actual['evidence']['inventory'] if r['uid']==GRAPH)
        self.assertGreater(row['contributions']['recency'],0)
        self.assertEqual(row['feature_evidence']['recency']['reference_time'],reference)
        replay='2020-01-01T00:00:00Z'
        fixed=self.cli('--task',TASK,'--packet','--caller','cockpit','--ranking-time',replay)
        self.assertEqual(fixed['evidence']['ranking']['reference_time'],replay)
        self.assertEqual(fixed['observations']['ranking_reference_time_source'],'caller-supplied')
        row=next(r for r in fixed['evidence']['inventory'] if r['uid']==GRAPH)
        self.assertEqual(row['contributions']['recency'],0)
        self.assertEqual(row['feature_evidence']['recency']['reason'],'future-modified-time')
        pure=self.packet(k=8,ranking_time=None).evidence
        self.assertIsNone(pure['ranking']['reference_time'])
        self.assertTrue(all(r['contributions']['recency']==0 for r in pure['inventory']))

    def test_equal_current_features_keep_stable_uid_ties(self):
        self.update_metadata({BODY:{'title':'Matching quartz','body':'Quartz source.\n','modified':'2026-09-12T20:00:00-04:00'},
                              META:{'title':'Matching quartz','body':'Quartz source.\n','modified':'2026-09-13T00:00:00Z'}})
        first=self.packet(k=8,ranking_time='2026-09-13T00:00:00Z').evidence
        second=self.packet(k=8,ranking_time='2026-09-13T00:00:00Z').evidence
        self.assertEqual(first,second)
        rows={r['uid']:r for r in first['inventory']}
        self.assertEqual(rows[BODY]['score'],rows[META]['score'])
        self.assertLess(rows[BODY]['rank'],rows[META]['rank'])

    def test_current_profile_matches_portable_runtime_contract(self):
        from lib import distiller_ranker as ranker
        declared=json.loads((Path(__file__).parent/'fixtures/orient-completion/ranking/runtime-profile.json').read_text())
        current=ranker.current_profile_definition()
        self.assertEqual(current['id'],declared['id'])
        self.assertEqual(current['retrieval_match']['named_query']['value'],declared['named_label_value'])
        for key in ('base_weights','structural_prior','recency'):
            self.assertEqual(current[key],declared[key])
        self.assertEqual(current['retrieval_match']['weight'],declared['retrieval_match_weight'])

    def test_v2_original_question_beats_connected_hub_without_anchor_intent_leak(self):
        hub='f015aaa00008'
        self.records.append(dict(uid=hub,title='General governance hub',type='subsystem-hub',status='active',state='active',
            path='vault/files/general-hub-'+hub+'.md',body='This procedure offers generic guidance.\n',modified='2026-09-13'))
        self.update_metadata({BODY:{'title':'Oriole lattice protocol','body':'The oriole lattice retuning procedure is specified here.\n'}})
        for uid in (TASK,GRAPH,META):
            self.fx.rel(uid,hub,'governed_by')
            with sqlite3.connect(self.db) as conn:conn.execute('INSERT INTO edges VALUES (?,?,?)',(uid,'governed_by',hub))
        self.projection=self.fx.projection()
        evidence=self.packet(task_uid=TASK,question='What is the oriole lattice retuning procedure?',
            explicit_task_context=False,k=8).evidence
        rows={r['uid']:r for r in evidence['inventory']}
        self.assertNotIn('titled',evidence['ranking']['lexical_context']['query_terms'])
        self.assertGreater(rows[BODY]['score'],rows[hub]['score'])
        self.assertGreater(rows[BODY]['feature_values']['retrieval_match'],rows[hub]['feature_values']['retrieval_match'])
        self.assertTrue(rows[GRAPH]['feature_evidence']['retrieval_match']['declared_reference'])
        self.assertIsNone(rows[GRAPH]['feature_evidence']['retrieval_match']['override_basis'])
        self.assertEqual(rows[GRAPH]['feature_values']['retrieval_match'],0)
        self.assertEqual(rows[GRAPH]['feature_values']['relation'],1)
        explicit=self.packet(task_uid=TASK,question='What is the oriole lattice retuning procedure?',
            explicit_task_context=True,k=8).evidence
        explicit_graph=next(r for r in explicit['inventory'] if r['uid']==GRAPH)
        self.assertEqual(explicit_graph['feature_values']['retrieval_match'],1)
        self.assertEqual(explicit_graph['feature_evidence']['retrieval_match']['override_basis'],'declared-reference-in-explicit-task')

    def test_v2_visible_rarity_title_tags_and_structural_bound_are_inspectable(self):
        from lib import distiller_ranker as ranker
        updates={r['uid']:{'body':r['body']+' Common token.\n'} for r in self.records}
        updates[BODY]={'title':'General note','body':'Common marker rarecue.\n'}
        updates[META]={'title':'Rarecue','tags':['marker'],'body':'Common marker rarecue.\n'}
        self.update_metadata(updates)
        evidence=self.packet(task_uid=None,question='common marker rarecue',terms=(),k=8).evidence
        context=evidence['ranking']['lexical_context'];rows={r['uid']:r for r in evidence['inventory']}
        self.assertGreater(context['document_frequencies']['common'],context['document_frequencies']['rarecue'])
        self.assertEqual(rows[BODY]['feature_evidence']['retrieval_match']['any_field_coverage'],1)
        self.assertEqual(rows[META]['feature_evidence']['retrieval_match']['any_field_coverage'],1)
        self.assertGreater(rows[META]['score'],rows[BODY]['score'])
        profile=evidence['ranking']['profile']
        self.assertLessEqual(sum(max(0,profile[name]) for name in ranker.FEATURE_NAMES),.20+1e-12)
        self.assertAlmostEqual(profile['decay']/profile['layer'],ranker.DEFAULT_WEIGHTS.decay/ranker.DEFAULT_WEIGHTS.layer)
        for row in evidence['inventory']:
            feature=row['feature_evidence']['retrieval_match']
            if feature['override_basis'] is None:
                expected=.85*feature['any_field_coverage']+.15*feature['title_tag_coverage']
                self.assertAlmostEqual(row['feature_values']['retrieval_match'],expected)
            self.assertEqual(row['score'],sum(row['contributions'][name] for name in ranker.CURRENT_FEATURE_NAMES))

    def test_v2_hidden_content_cannot_change_document_frequencies_or_strength(self):
        question='quartz calibration'
        before=self.packet(task_uid=None,question=question,k=8).evidence
        with sqlite3.connect(self.db) as conn:
            conn.execute('UPDATE entries_fts SET body=?,title=? WHERE uid=?',('quartz calibration '*200,'quartz calibration',DENIED))
            rec=next(r for r in self.records if r['uid']==DENIED)
            bad=dict(rec,type='external-artifact',source_path='/unavailable/secret.docx')
            conn.execute('UPDATE entries SET fm_json=? WHERE uid=?',(json.dumps(bad),DENIED))
        class GuardedReader(stage.StudioBodyReader):
            def source(self,uid):
                if uid==DENIED:raise AssertionError('hidden source decoded')
                return super().source(uid)
        reader=GuardedReader(self.root,self.root/'vault/files',{r['uid']:r for r in self.records})
        after=self.packet(task_uid=None,question=question,k=8,body_reader=reader).evidence
        self.assertEqual(before,after)
        self.assertNotIn(DENIED,json.dumps(after))

    def install_office_body(self, *, text='The cerulean calibrator requires a verified pressure check.', uid=BODY):
        import zipfile
        source=self.root/'external'/'opaque-manual.docx';source.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(source,'w') as archive:
            archive.writestr('word/document.xml','<document><text>'+text+'</text></document>')
        self.update_metadata({uid:{'title':'Opaque manual','type':'external-artifact','source_path':str(source),
            'body':'# Projection\n\nProxyonlyneedle wrapper text.\n'}})
        extractor=stage._extractor_module()
        extractor.cache_write(self.root,uid,{'uid':uid,'content_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'source_filename':source.name,'status':'ok','chars':len(text),'text':text,'extracted_by':'fixture'})
        return source,extractor

    def test_v2_office_body_only_recall_precedes_k_and_reuses_capture(self):
        source,extractor=self.install_office_body()
        class CountingReader(stage.StudioBodyReader):
            def __init__(self,*args):super().__init__(*args);self.captures={}
            def source(self,uid):
                if uid not in self._sources:self.captures[uid]=self.captures.get(uid,0)+1
                return super().source(uid)
        reader=CountingReader(self.root,self.root/'vault/files',{r['uid']:r for r in self.records})
        with mock.patch.object(extractor,'extract',side_effect=AssertionError('re-extraction forbidden')):
            evidence=self.packet(task_uid=None,question='cerulean calibrator',k=1,body_reader=reader).evidence
        self.assertEqual(evidence['selected_uids'],[BODY])
        row=next(r for r in evidence['inventory'] if r['uid']==BODY)
        self.assertIn('request-local-imported-body',row['match_sources'])
        self.assertNotIn('body-fts',row['match_sources'])
        self.assertEqual(row['match'],'source-body')
        self.assertEqual(reader.captures[BODY],1)
        block=next(b for b in evidence['blocks'] if b['uid']==BODY)
        self.assertEqual(block['text'],reader._sources[BODY].body.decode())
        self.assertEqual(block['source_kind'],'extracted-cache')
        self.assertEqual(block['revision_sha256'],hashlib.sha256(source.read_bytes()).hexdigest())
        item=next(r for r in evidence['ranking']['lexical_context']['body_evidence']['sources'] if r['uid']==BODY)
        self.assertEqual(item['body_sha256'],hashlib.sha256(block['text'].encode()).hexdigest())
        with sqlite3.connect(self.db) as conn:
            indexed=conn.execute('SELECT body FROM entries_fts WHERE uid=?',(BODY,)).fetchone()[0]
        self.assertIn('Proxyonlyneedle',indexed)
        self.assertNotIn('cerulean',indexed)
        cli=self.cli('--question','cerulean calibrator','--packet','--k','1')
        self.assertEqual(cli['evidence']['selected_uids'],[BODY])

    def test_v2_stale_office_cache_and_proxy_text_are_not_body_matches(self):
        source,_extractor=self.install_office_body()
        wrapper=self.packet(task_uid=None,question='proxyonlyneedle',k=1).evidence
        self.assertNotIn(BODY,[r['uid'] for r in wrapper['inventory']])
        source.write_bytes(source.read_bytes()+b'changed')
        stale=self.packet(task_uid=None,question='cerulean calibrator',k=1).evidence
        self.assertNotIn(BODY,[r['uid'] for r in stale['inventory']])
        self.assertFalse(stale['recall']['complete'])
        item=next(r for r in stale['ranking']['lexical_context']['body_evidence']['sources'] if r['uid']==BODY)
        self.assertEqual(item['status'],'unavailable')
        self.assertEqual(item['reason'],'EXTRACT_CACHE_UNSYNCED')

    def test_v2_standalone_text_uses_source_not_projection(self):
        source=self.root/'external'/'instrument-notes.txt';source.parent.mkdir(parents=True,exist_ok=True)
        source.write_text('The heliograph stabilizer needs a ceramic spindle.')
        self.update_metadata({BODY:{'title':'Instrument notes','type':'external-artifact','source_path':str(source),
            'body':'# Projection\n\nUnrelated wrapper.\n'}})
        evidence=self.packet(task_uid=None,question='heliograph ceramic spindle',k=1).evidence
        self.assertEqual(evidence['selected_uids'],[BODY])
        block=next(b for b in evidence['blocks'] if b['uid']==BODY)
        self.assertEqual(block['source_kind'],'imported-text')
        self.assertEqual(block['text'],source.read_text())
        self.assertEqual(block['revision_sha256'],hashlib.sha256(source.read_bytes()).hexdigest())


class PruningConsumption(RecallFixture):
    """AC3's actual packet/CLI consumer; stamps are immutable fixture inputs."""
    spec=json.loads((Path(__file__).parent/'fixtures/orient-completion/pruning/manifest.json').read_text())

    def setUp(self):
        super().setUp()
        self.records.extend([
            dict(uid=self.spec['policy_uid'],title='Pruning policy',type='loop',status='active',state='active',
                 runner='gardener-body-judge',version=self.spec['judge_version'],
                 path='vault/files/pruning-policy-'+self.spec['policy_uid']+'.md',body='Policy fixture.\n'),
            dict(uid=self.spec['human_uid'],title='Human principal',type='principal',status='active',state='active',
                 principal_class='human',path='vault/files/human-principal-'+self.spec['human_uid']+'.md',body='Principal fixture.\n')])
        self.rebuild_sources()

    def rebuild_sources(self):
        import yaml
        self.build()
        (self.root/'STUDIO.md').write_text('---\nuid: '+self.spec['origin_studio']+'\n---\n')
        for record in self.records:
            fm={key:value for key,value in record.items() if key not in {'body','hidden','path'}}
            (self.root/record['path']).write_text('---\n'+yaml.safe_dump(fm,sort_keys=False)+'---\n'+record['body'])

    def stamp(self, uid=OVERLAP, *, verdict='finished', keep=False, edit=None):
        import yaml
        from lib import pruning_contract as pc
        path=self.root/next(r['path'] for r in self.records if r['uid']==uid)
        snapshot=pc.parse_markdown_bytes(path.read_bytes(),path)
        span=snapshot.body.decode().strip()
        start=snapshot.body.index(span.encode())
        block=dict(verdict=verdict,evidence_span=span,
            evidence_locator=dict(body_sha256=hashlib.sha256(snapshot.body).hexdigest(),start_byte=start,end_byte=start+len(span.encode())),
            judge_policy_uid=self.spec['policy_uid'],judge_version=self.spec['judge_version'],
            judge_prompt_sha256='a'*64,origin_studio=self.spec['origin_studio'],judged_at=self.spec['judged_at'],
            confidence=self.spec['confidence'],normalized_body_hash_judged=hashlib.sha256(hashes.normalized_body_bytes_from_bytes(snapshot.raw)).hexdigest())
        if keep:
            block['override']=dict(action='keep',by=self.spec['human_uid'],at=self.spec['judged_at'],reason='Required retained context.')
        if edit:
            edit(block)
        fm=dict(snapshot.frontmatter,pruning=block)
        path.write_bytes(('---\n'+yaml.safe_dump(fm,sort_keys=False)+'---\n').encode()+snapshot.body)
        return path

    @staticmethod
    def decision(evidence, uid=OVERLAP):
        return next(d for d in evidence['pruning']['decisions'] if d['uid']==uid)

    def test_actual_cli_excludes_each_terminal_verdict_and_refills_in_rank_order(self):
        baseline=self.packet(k=2).evidence
        before_ranks={r['uid']:(r['rank'],r['score']) for r in baseline['inventory']}
        self.assertIn(OVERLAP,baseline['selected_uids'])
        for verdict in self.spec['terminal_verdicts']:
            with self.subTest(verdict=verdict):
                self.stamp(verdict=verdict)
                before={str(p):p.read_bytes() for p in self.root.rglob('*.md')}
                feed=self.root/'pruning-feed.txt'
                payload=self.cli('--task',TASK,'--terms','quartz','--packet','--k','2','--for-librarian',str(feed),'--board')
                ev=payload['evidence']
                self.assertNotIn(OVERLAP,ev['selected_uids'])
                self.assertEqual(len(ev['selected_uids']),2)
                self.assertEqual(ev['selected_uids'],[GRAPH,TASK])
                self.assertEqual({r['uid']:(r['rank'],r['score']) for r in ev['inventory']},before_ranks)
                excluded=next(r for r in ev['pruning']['exclusions'] if r['uid']==OVERLAP)
                self.assertEqual(excluded['reason'],'pruning:'+verdict)
                self.assertEqual(excluded['rank'],before_ranks[OVERLAP][0])
                self.assertNotIn(OVERLAP,{b['uid'] for b in ev['blocks']})
                self.assertNotIn(self.records[4]['body'],feed.read_text())
                self.assertIn('pruning:'+verdict,feed.read_text())
                self.assertIn('Pruning: partial',Path(payload['observations']['board_written']).read_text())
                self.assertEqual(before,{str(p):p.read_bytes() for p in self.root.rglob('*.md')})

    def test_valid_keep_override_wins_without_a_new_confidence_threshold(self):
        self.stamp(keep=True)
        ev=self.cli('--task',TASK,'--packet','--k','2')['evidence']
        decision=self.decision(ev)
        self.assertIn(OVERLAP,ev['selected_uids'])
        self.assertEqual(decision['effective_verdict'],'keep')
        self.assertTrue(decision['override_current'])
        self.assertTrue(decision['body_rot_screened'])
        self.assertEqual(decision['reason'],'keep-override')

    def test_valid_keep_survives_stale_policy_without_a_full_screening_claim(self):
        self.stamp(keep=True,edit=lambda block:block.update(judge_version='obsolete'))
        ev=self.packet(k=2).evidence
        decision=self.decision(ev)
        self.assertIn(OVERLAP,ev['selected_uids'])
        self.assertTrue(decision['override_current'])
        self.assertEqual(decision['effective_verdict'],'keep')
        self.assertFalse(decision['body_rot_screened'])
        self.assertIn('keep-override',decision['reason'])
        self.assertIn('PRUNING_POLICY_STALE',decision['reason'])

    def test_stale_malformed_invalid_policy_and_evidence_remain_unknown_eligible(self):
        changes=[
            ('PRUNING_T2_STALE',lambda b:b.update(normalized_body_hash_judged='0'*64)),
            ('PRUNING_T1_STALE',lambda b:b['evidence_locator'].update(body_sha256='0'*64)),
            ('PRUNING_SHAPE',lambda b:b.pop('evidence_span')),
            ('PRUNING_EVIDENCE',lambda b:b.update(evidence_span='Wrong evidence.')),
            ('PRUNING_POLICY_STALE',lambda b:b.update(judge_version='obsolete')),
            ('PRUNING_OVERRIDE_AUTHORITY',lambda b:b.update(override=dict(action='keep',by='deadbeef',at=self.spec['judged_at'],reason='Unknown principal.'))),
            ('PRUNING_ORIGIN_POLICY_UNRESOLVED',lambda b:b.update(origin_studio='ffffffff'))]
        for code,edit in changes:
            with self.subTest(code=code):
                self.stamp(edit=edit)
                ev=self.packet(k=2).evidence
                decision=self.decision(ev)
                self.assertIn(OVERLAP,ev['selected_uids'])
                self.assertEqual(decision['status'],'unknown')
                self.assertFalse(decision['body_rot_screened'])
                self.assertIn(code,decision['reason'])

    def test_ambiguous_or_unresolved_policy_is_unknown_not_a_drop(self):
        policy=copy.deepcopy(self.records[-2])
        policy.update(uid='f015cc000003',path='vault/files/second-policy-f015cc000003.md')
        self.records.append(policy)
        self.rebuild_sources()
        self.stamp()
        ev=self.packet(k=2).evidence
        self.assertIn(OVERLAP,ev['selected_uids'])
        self.assertIn('PRUNING_POLICY_STALE',self.decision(ev)['reason'])
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE entries SET status='inactive' WHERE type='loop'")
        ev=self.packet(k=2).evidence
        self.assertIn(OVERLAP,ev['selected_uids'])
        self.assertIn('PRUNING_POLICY_STALE',self.decision(ev)['reason'])

    def test_explicit_history_and_required_context_remain_accessible(self):
        self.stamp()
        for flags in (('--history',),('--include-uid',OVERLAP)):
            with self.subTest(flags=flags):
                ev=self.cli('--task',TASK,'--packet','--k','2',*flags)['evidence']
                self.assertIn(OVERLAP,ev['selected_uids'])
                self.assertEqual(self.decision(ev)['exception'],'explicit-history')
                row=next(r for r in ev['inventory'] if r['uid']==OVERLAP)
                self.assertTrue(row['historical'])
                self.assertFalse(row['current_authority'])
        self.stamp(TASK)
        ev=self.packet(k=2).evidence
        self.assertIn(TASK,{b['uid'] for b in ev['blocks']})
        self.assertEqual(self.decision(ev,TASK)['exception'],'task-context')
        for kind in self.spec['required_types']:
            with self.subTest(kind=kind):
                next(r for r in self.records if r['uid']==GRAPH)['type']=kind
                self.rebuild_sources()
                self.stamp(GRAPH)
                ev=self.packet(k=8).evidence
                self.assertIn(GRAPH,ev['selected_uids'])
                self.assertEqual(self.decision(ev,GRAPH)['exception'],'required-identity-charter-transfer')

    def test_screening_is_complete_only_for_every_selected_body_and_names_unexamined(self):
        self.stamp(OVERLAP,keep=True)
        self.stamp(TASK,keep=True)
        complete=self.packet(k=1).evidence
        self.assertTrue(complete['pruning']['body_rot_screened'])
        self.assertEqual(complete['pruning']['status'],'complete')
        self.assertEqual(complete['pruning']['selected_screened_count'],2)
        self.assertEqual(complete['pruning']['selected_unknown_count'],0)
        self.assertGreater(complete['pruning']['unexamined_count'],0)
        self.assertTrue(all(b['pruning']['body_rot_screened'] for b in complete['blocks']))
        # An actual source mutation makes the task's old stamp stale.
        path=self.root/self.records[0]['path']
        path.write_bytes(path.read_bytes()+b'New unjudged material.\n')
        partial=self.packet(k=1).evidence
        self.assertFalse(partial['pruning']['body_rot_screened'])
        self.assertEqual(partial['pruning']['selected_unknown_count'],1)
        budgeted=self.packet(k=1,body_budget=0).evidence
        self.assertFalse(budgeted['pruning']['body_rot_screened'])
        self.assertEqual(budgeted['pruning']['selected_screened_count'],0)

    def test_absent_verdict_stays_unjudged_and_no_provider_or_stamp_write_occurs(self):
        from lib import metered_model
        before={str(p):p.read_bytes() for p in self.root.rglob('*.md')}
        with mock.patch.object(metered_model,'call',side_effect=AssertionError('unexpected judge/provider')):
            ev=self.packet(k=2).evidence
        self.assertEqual(self.decision(ev)['status'],'unjudged')
        self.assertFalse(ev['pruning']['body_rot_screened'])
        self.assertGreater(ev['pruning']['selected_unknown_count'],0)
        self.assertEqual(before,{str(p):p.read_bytes() for p in self.root.rglob('*.md')})

    def test_one_source_capture_supplies_actual_evaluator_and_returned_body(self):
        from lib import pruning_contract as pc
        self.stamp(keep=True)
        class CountingReader(stage.StudioBodyReader):
            def __init__(inner):
                super().__init__(self.root,self.root/'vault/files',{r['uid']:r for r in self.records})
                inner.calls={}
            def source(inner,uid):
                inner.calls[uid]=inner.calls.get(uid,0)+1
                return super().source(uid)
        reader=CountingReader()
        original=pc.evaluate_pruning_contract
        calls=[]
        def evaluate(**kwargs):
            calls.append(kwargs)
            return original(**kwargs)
        with mock.patch.object(pc,'evaluate_pruning_contract',side_effect=evaluate):
            ev=self.packet(k=2,body_reader=reader).evidence
        self.assertTrue(all(count==1 for count in reader.calls.values()))
        call=next(c for c in calls if c['uid']==OVERLAP)
        block=next(b for b in ev['blocks'] if b['uid']==OVERLAP)
        self.assertEqual(call['body'].decode(),block['text'])
        self.assertEqual(call['current_t1'],block['body_sha256'])
        self.assertEqual(call['current_t2'],block['normalized_body_sha256'])

    def test_changed_pruned_source_cannot_leave_stale_suppression_or_quote(self):
        path=self.stamp()
        class RacingReader(stage.StudioBodyReader):
            def source(inner,uid):
                source=super().source(uid)
                if uid==TASK:
                    path.write_bytes(path.read_bytes()+b'New current work.\n')
                return source
        reader=RacingReader(self.root,self.root/'vault/files',{r['uid']:r for r in self.records})
        ev=self.packet(k=1,body_reader=reader).evidence
        self.assertIn(OVERLAP,ev['selected_uids'])
        self.assertEqual(self.decision(ev)['reason'],'source-changed')
        self.assertFalse(self.decision(ev)['body_rot_screened'])
        self.assertNotIn(OVERLAP,{b['uid'] for b in ev['blocks']})
        self.assertNotIn(OVERLAP,{r['uid'] for r in ev['pruning']['exclusions']})
        fresh=self.packet(k=1).evidence
        self.assertIn('New current work.',next(b for b in fresh['blocks'] if b['uid']==OVERLAP)['text'])


class ChunkProvenance(RecallFixture):
    """Actual packet/CLI chunks and current-authority mapping consumer."""
    config=json.loads((Path(__file__).parent/'fixtures/orient-completion/chunks/manifest.json').read_text())

    def setUp(self):
        super().setUp()
        self.install_authority()

    def install_authority(self, *, private_leaves=False, alice_private=False):
        from vault.tools.tests import test_b4a_audience_integration as auth
        from lib import audience_gate
        from lib.audience_context import MountAudienceBinding
        self.auth=auth
        groups=[auth._group(auth.MIKE_GROUP_UID,'personal',members=[legacy.BOB],owner=legacy.BOB),
                auth._group(legacy.TEAM_GROUP,'team',members=[legacy.BOB,legacy.ALICE],owner=legacy.BOB)]
        bindings=[]
        pairs=[(legacy.TEAM,legacy.TEAM_GROUP)]
        if alice_private:
            private='a0000003'
            groups[1]=auth._group(legacy.TEAM_GROUP,'team',members=[legacy.BOB,legacy.ALICE],owner=legacy.BOB,includes=[private])
            groups.append(auth._group(private,'alice-private',members=[legacy.ALICE],owner=legacy.ALICE))
            pairs.append((legacy.PRIV_ALICE,private))
        if private_leaves:
            for code,group in zip(('leafa','leafb'),self.config['private_groups']):
                groups.append(auth._group(group,code,members=[legacy.BOB],owner=legacy.BOB))
                pairs.append((code,group))
            self.fx._node_root[BODY]=self.roots.manifest_root('leafa')
            self.fx._node_root[META]=self.roots.manifest_root('leafb')
        for code,group in pairs:
            root=self.roots.manifest_root(code)
            raw=f'---\nvault_uid: {code}\naudience: {group}\n---\n'.encode()
            (root/'.tropo/vault-manifest.md').write_bytes(raw)
            bindings.append(MountAudienceBinding(code,code+'/.tropo/vault-manifest.md',hashlib.sha256(raw).hexdigest(),group))
        auth._install_on_disk(self.root,groups,[auth._claim(legacy.BOB),auth._claim(legacy.ALICE)])
        self.policy=audience_gate.load_policy(self.root,mount_bindings=bindings)
        self.projection=legacy.ViewerProjection.from_resolver(self.fx.projection()._graph,
            self.policy.resolver,audience_context=self.policy.context)

    def long_source(self, uid=BODY):
        paragraph=self.config['paragraph']
        body='\n\n'.join('# '+self.config['repeated_heading']+'\n\n'+paragraph for _ in range(self.config['repeat_count']))+'\n'
        record=next(r for r in self.records if r['uid']==uid)
        path=self.root/record['path']
        path.write_text('---\nuid: '+uid+'\ntype: note\n---\n'+body)
        return path,body

    def mapping(self, packet, chunk_ids=None, **kwargs):
        from lib import orient_usage
        return orient_usage.resolve_chunk_mapping(packet,chunk_ids,viewer=kwargs.pop('viewer',legacy.bob()),
            projection=kwargs.pop('projection',self.projection),**kwargs)

    def test_actual_cli_returns_distinct_stable_contextual_chunks_and_trusted_mapping(self):
        path,body=self.long_source()
        feed=self.root/'chunks-feed.txt'
        payload=self.cli('--task',BODY,'--packet','--k','1','--for-librarian',str(feed),'--board')
        ev=payload['evidence']
        chunks=[b for b in ev['blocks'] if b['uid']==BODY]
        self.assertGreater(len(chunks),2)
        self.assertEqual(len(chunks),len({b['chunk_id'] for b in chunks}))
        self.assertEqual(ev['chunk_mapping']['status'],'trusted',ev['chunk_mapping'])
        for block in chunks:
            self.assertEqual(body[block['char_start']:block['char_end']],block['text'])
            self.assertEqual(block['domain_sha256'],hashlib.sha256(body.encode()).hexdigest())
            self.assertLessEqual(len(block['text'].encode()),600)
            context=block['context_window']
            for name in ('preceding','following'):
                coordinates=context[name+'_span']
                self.assertEqual(context[name],body[slice(*coordinates)] if coordinates else '')
            quote=block['verified_span']
            self.assertEqual(quote['text'],body[quote['char_start']:quote['char_end']])
            self.assertIn(block['chunk_id'],feed.read_text())
        board=Path(payload['observations']['board_written']).read_text()
        self.assertIn(chunks[1]['chunk_id'],board)
        self.assertIn('Preceding context:',board)
        again=self.cli('--task',BODY,'--packet','--k','1')['evidence']
        self.assertEqual([b['chunk_id'] for b in chunks],[b['chunk_id'] for b in again['blocks'] if b['uid']==BODY])
        self.assertIsNone(ev['usage']['used'])

    def test_source_change_invalidates_old_mapping_and_changes_ids(self):
        from lib import orient_usage
        path,_=self.long_source()
        packet=self.packet(task_uid=BODY,k=1)
        old={b['chunk_id'] for b in packet.evidence['blocks'] if b['uid']==BODY}
        self.assertEqual(self.mapping(packet)['status'],'trusted')
        path.write_bytes(path.read_bytes()+b'New source sentence.\n')
        refused=self.mapping(packet)
        self.assertEqual(refused['diagnostic']['code'],'SOURCE_STALE')
        self.assertEqual(refused['mapping'],[])
        current=self.packet(task_uid=BODY,k=1)
        self.assertFalse(old & {b['chunk_id'] for b in current.evidence['blocks'] if b['uid']==BODY})

    def test_caller_segment_claim_and_deserialized_packet_cannot_attest(self):
        packet=self.packet(k=2)
        ev=packet.evidence
        self.assertEqual(self.mapping(packet)['status'],'trusted')
        ev['blocks'][0]['segment']='os'
        forged=oc.ContextPacket(oc._canonical(ev),packet.observations_json,packet._chunk_snapshot)
        result=self.mapping(forged)
        self.assertEqual(result['diagnostic']['code'],'SNAPSHOT_MISMATCH')
        self.assertEqual(result['mapping'],[])
        reconstructed=oc.ContextPacket(packet.evidence_json,packet.observations_json)
        self.assertEqual(self.mapping(reconstructed)['diagnostic']['code'],'SNAPSHOT_UNTRUSTED')
        self.assertEqual(self.mapping(packet,['unknown-chunk'])['diagnostic']['code'],'CHUNK_UNKNOWN')

    def test_frontmatter_segment_is_not_its_own_authority(self):
        path=self.root/next(r['path'] for r in self.records if r['uid']==BODY)
        path.write_text(path.read_text().replace('type: note','type: note\nsegment: os'))
        packet=self.packet(task_uid=BODY,k=1)
        result=self.mapping(packet)
        self.assertEqual(result['status'],'trusted',result)
        rows=[row for row in result['mapping'] if row['source_uid']==BODY]
        self.assertTrue(rows)
        self.assertTrue(all(row['derived_segment']==legacy.TEAM and row['segment']==legacy.TEAM_GROUP for row in rows))

    def test_legacy_numeric_uid_reaches_actual_packet_mapping(self):
        uid=self.config['legacy_uid']
        self.records.append(dict(uid=uid,title='Legacy quartz source',type='note',status='active',
            path=f'vault/files/legacy-{uid}.md',body='Legacy source remains supported.\n'))
        self.build();self.install_authority()
        ev=self.cli('--task',uid,'--packet','--k','1')['evidence']
        self.assertIn(uid,{b['source_uid'] for b in ev['blocks']})
        self.assertEqual(ev['chunk_mapping']['status'],'trusted',ev['chunk_mapping'])

    def test_real_office_cache_keeps_extracted_domain_and_rejects_stale_cache_reuse(self):
        import shutil,yaml
        uid='abcdef12'
        source=self.root/'exports/reference.docx';source.parent.mkdir()
        shutil.copyfile(TOOLS/'tests/fixtures/orient-completion/local-export/reference.docx',source)
        extractor=stage._extractor_module()
        text=extractor._ooxml(source)
        self.assertTrue(text)
        record=dict(uid=uid,title='Imported Office source',type='external-artifact',status='published',
            source_path=str(source),content_class='imported-external',path=f'vault/files/imported-{uid}.md',body='Pointer only.\n')
        self.records.append(record);self.build();self.install_authority()
        pointer=self.root/record['path']
        pointer.write_text('---\n'+yaml.safe_dump({k:v for k,v in record.items() if k not in {'path','body'}})+'---\n'+record['body'])
        cached=dict(uid=uid,content_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                    source_filename=source.name,status='ok',chars=len(text),text=text)
        extractor.cache_write(self.root,uid,cached)
        packet=self.packet(include_uids=(uid,),k=8)
        imported=[block for block in packet.evidence['blocks'] if block['uid']==uid]
        self.assertTrue(imported)
        self.assertEqual(self.mapping(packet)['status'],'trusted')
        for block in imported:
            self.assertEqual(block['domain'],'extracted-text')
            self.assertEqual(block['source_kind'],'extracted-cache')
            self.assertTrue(block['imported_origin'])
            self.assertEqual(block['locator'],str(source))
            self.assertEqual(block['text'],text[block['char_start']:block['char_end']])
        extractor.cache_write(self.root,uid,{**cached,'text':text+' Changed cache text.'})
        self.assertEqual(self.mapping(packet)['diagnostic']['code'],'SOURCE_STALE')

    def test_packet_delivery_and_mapping_emit_no_usage_or_provider_call(self):
        from lib import distiller_capture,metered_model
        with mock.patch.object(distiller_capture,'capture_usage',side_effect=AssertionError('inferred use')), \
             mock.patch.object(metered_model,'call',side_effect=AssertionError('provider call')):
            packet=self.packet(k=1)
            self.assertEqual(self.mapping(packet)['status'],'trusted')
        self.assertIsNone(packet.evidence['usage']['used'])
        self.assertFalse(list((self.root/'vault/events').rglob('*.jsonl')))

    def test_current_viewer_boundary_is_rechecked_without_old_segment_cache(self):
        packet=self.packet(task_uid=BODY,k=1)
        self.assertEqual(self.mapping(packet)['status'],'trusted')
        wrong=self.mapping(packet,viewer=legacy.alice())
        self.assertEqual(wrong['diagnostic']['code'],'VIEWER_MISMATCH')
        # Mutate the real graph's source-root binding while keeping the old
        # projection object: a cached segment must not authorize reuse.
        self.projection._graph._roots[BODY]=self.roots.manifest_root(legacy.PRIV_ALICE)
        denied=self.mapping(packet)
        self.assertEqual(denied['diagnostic']['code'],'ACCESS_DENIED')
        self.assertEqual(denied['mapping'],[])

    def test_incomparable_private_leaves_yield_no_trusted_mapping(self):
        self.install_authority(private_leaves=True)
        packet=self.packet(k=8)
        result=self.mapping(packet)
        self.assertEqual(result['status'],'unavailable')
        self.assertEqual(result['diagnostic']['code'],'SEGMENTS_INCOMPARABLE')
        self.assertEqual(result['mapping'],[])
        self.assertTrue(packet.evidence['blocks'])

    def test_private_segment_hint_cannot_grant_another_principals_leaf(self):
        self.install_authority(alice_private=True)
        forged=legacy.Viewer(principal_uid=legacy.BOB,private_segment_uid=legacy.PRIV_ALICE)
        with self.assertRaisesRegex(ValueError,'ACCESS_DENIED'):
            self.packet(task_uid=DENIED,viewer=forged,k=0)
        allowed=self.packet(task_uid=DENIED,viewer=legacy.alice(),principal=legacy.ALICE,k=0)
        self.assertEqual(allowed.evidence['chunk_mapping']['status'],'trusted')

    def test_changed_mount_audience_pin_is_not_reused(self):
        packet=self.packet(k=1)
        manifest=self.roots.manifest_root(legacy.TEAM)/'.tropo/vault-manifest.md'
        manifest.write_bytes(manifest.read_bytes()+b'# changed since pin\n')
        result=self.mapping(packet)
        self.assertEqual(result['diagnostic']['code'],'MOUNT_STALE')
        self.assertEqual(result['mapping'],[])

    def test_unavailable_current_authority_yields_no_trusted_rows(self):
        from lib import audience_gate
        packet=self.packet(k=1)
        (self.root/audience_gate.INSTALLED_RELATIVE).write_text('{}')
        result=self.mapping(packet)
        self.assertEqual(result['diagnostic']['code'],'AUTHORITY_UNAVAILABLE')
        self.assertEqual(result['mapping'],[])

    def test_unverified_local_namespace_is_labelled_and_not_a_trusted_mapping(self):
        uid='abcdef13'
        self.records.append(dict(uid=uid,title='Local namespace source',type='note',status='active',
            path=f'vault/files/{uid}.md',body='Exact local evidence.\n',extraction_scope='ship'))
        self.build()
        self.fx._node_root[uid]=self.roots.os_root()
        self.fx._records[uid]['extraction_scope']='ship'
        self.install_authority()
        path=self.root/f'vault/files/{uid}.md'
        path.write_text('---\nuid: '+uid+'\ntype: note\nextraction_scope: ship\n---\nExact local evidence.\n')
        packet=self.packet(task_uid=uid,k=0)
        block=next(b for b in packet.evidence['blocks'] if b['uid']==uid)
        self.assertEqual(block['source_namespace_status'],'local-path-only')
        self.assertEqual(self.mapping(packet)['diagnostic']['code'],'NAMESPACE_UNVERIFIED')

    def test_located_adapter_preserves_legacy_type_and_reconstructs_repeated_text(self):
        from lib import distiller_content as content
        body='# Same\n\nCafé λ.\n\nCafé λ.\n\n# Same\n\nCafé λ.\n'
        legacy_spans=content.chunk_body(BODY,body,max_chunk_bytes=16)
        located=content.chunk_body(BODY,body,max_chunk_bytes=16,with_coordinates=True)
        self.assertTrue(all(type(s) is content.ContentSpan for s in legacy_spans))
        self.assertTrue(all(type(s) is content.LocatedContentSpan for s in located))
        self.assertEqual([(s.source_uid,s.span_anchor,s.text) for s in legacy_spans],
                         [(s.source_uid,s.span_anchor,s.text) for s in located])
        self.assertEqual(len({(s.char_start,s.char_end) for s in located}),len(located))
        for span in located:
            self.assertEqual(span.text,body[span.char_start:span.char_end])

    def test_legacy_numeric_uid_and_domain_namespace_are_identity_inputs(self):
        from lib.distiller_edge import source_bound_chunks
        raw='Café λ is exact. Another sentence.\n'.encode()
        def chunks(namespace='vault:team1',domain='raw-post-frontmatter'):
            return source_bound_chunks(source_uid=self.config['legacy_uid'],source_namespace=namespace,
                revision_sha256=hashlib.sha256(raw).hexdigest(),domain=domain,body_bytes=raw)[0]
        first=chunks()[0]
        self.assertEqual(first.source_uid,self.config['legacy_uid'])
        self.assertNotEqual(first.chunk_id,chunks(domain='extracted-text')[0].chunk_id)
        self.assertNotEqual(first.chunk_id,chunks(namespace='vault:team2')[0].chunk_id)
        self.assertEqual(first.chunk_id,chunks()[0].chunk_id)

    def test_oversized_sentence_is_named_not_silently_cropped(self):
        record=next(r for r in self.records if r['uid']==BODY)
        path=self.root/record['path']
        path.write_text('---\nuid: '+BODY+'\ntype: note\n---\n'+'x'*700+'.\n\nShort valid sentence.\n')
        ev=self.packet(task_uid=BODY,k=1).evidence
        self.assertFalse(ev['chunking']['complete'])
        self.assertTrue(any(o['code']=='SPAN_BYTE_BOUND' for o in ev['chunking']['omissions']))
        self.assertTrue(all(len(b['text'].encode())<=600 for b in ev['blocks']))
        self.assertFalse(any('x'*700 in b['text'] for b in ev['blocks']))


class TruthfulUsage(RecallFixture):
    """Real delivered-set consumer, strict append and canonical visibility reader."""
    config = ChunkProvenance.config
    install_authority = ChunkProvenance.install_authority

    def setUp(self):
        super().setUp()
        self.install_authority()
        from lib import orient_usage
        self.usage = orient_usage

    def deliver(self, packet=None):
        packet = packet or self.packet(k=2)
        return self.usage.record_packet_delivery(self.root, packet, caller='fixture', projection=self.projection)

    def feedback(self, packet, used=None, unused=None, **kwargs):
        ranked = [b['chunk_id'] for b in packet.evidence['blocks'] if b['delivery_tier']=='governed']
        return self.usage.submit_feedback(self.root, principal=legacy.BOB,
            request_id=json.loads(packet.observations_json)['request_id'],
            used_chunk_uids=ranked[:1] if used is None else used,
            unused_chunk_uids=ranked[1:] if unused is None else unused,
            projection=self.projection, **kwargs)

    def events(self):
        from lib import event_identity
        return event_identity.load_event_union(self.root)

    def logs(self):
        path=self.usage._log_path(self.root,legacy.BOB,self.projection)
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_real_cli_complete_feedback_emits_once_and_canonical_reader_sees_it(self):
        from lib import distiller_capture
        payload=self.cli('--task',TASK,'--terms','quartz','--packet','--caller','cockpit')
        feedback=payload['observations']['usage_feedback']
        self.assertEqual(feedback['status'],'pending')
        ranked=feedback['governed_chunk_uids']
        self.assertGreater(len(ranked),1)
        self.assertEqual(self.events(),[])
        submitted=dict(request_id=feedback['request_id'],used_chunk_uids=ranked[:1],unused_chunk_uids=ranked[1:])
        result=self.cli('--feedback-json',json.dumps(submitted),'--json')
        self.assertEqual(result['status'],'recorded',result)
        self.assertEqual(self.cli('--feedback-json',json.dumps(submitted),'--json'),result)
        events=self.events()
        self.assertEqual(len(events),1)
        event=events[0]
        self.assertEqual(event['type'],distiller_capture.USAGE_EVENT_TYPE)
        self.assertEqual(event['segment'],legacy.TEAM)
        self.assertEqual(set(event['data']),{'task_uid','viewer_principal_uid','index_as_of','operation','used_chunk_uids','unused_chunk_uids'})
        self.assertEqual(event['data']['used_chunk_uids'],ranked[:1])
        self.assertEqual(event['data']['unused_chunk_uids'],ranked[1:])
        loader=importlib.util.spec_from_file_location('orient_usage_query',TOOLS/'tropo-query-events.py')
        query=importlib.util.module_from_spec(loader);loader.loader.exec_module(query)
        public=query.query_jsonl(None,None,None,100,None,event_union=events)
        visible=query.query_jsonl(None,None,None,100,None,event_union=events,viewer=legacy.bob(),projection=self.projection)
        self.assertEqual(public,[])
        self.assertEqual(len(visible),1)
        self.assertEqual(visible[0]['data'],event['data'])

    def test_partial_unknown_duplicate_and_out_of_order_stay_pending(self):
        packet=self.deliver()
        ranked=[b['chunk_id'] for b in packet.evidence['blocks']]
        self.assertGreater(len(ranked),1)
        for used,unused in (([],[]),(ranked[:1],[]),(['chunk:unknown'],[]),
                (ranked[:1],ranked), (ranked[:1]*2,ranked[1:]),(ranked[::-1],[])):
            with self.subTest(used=used,unused=unused):
                result=self.feedback(packet,used,unused)
                self.assertEqual(result['status'],'pending',result)
        self.assertEqual(self.events(),[])
        pending=[row for row in self.logs() if row['event']=='feedback-pending']
        self.assertEqual(len(pending),6)
        self.assertTrue(all(row['use'] is None for row in pending))
        self.assertEqual(pending[1]['used_chunk_uids'],ranked[:1])

    def test_actual_mapping_removal_prevents_capture_and_restore_passes(self):
        packet=self.deliver()
        with mock.patch.object(self.usage,'resolve_chunk_mapping',return_value={
                'status':'unavailable','mapping':[], 'diagnostic':{'code':'MAPPING_REMOVED'}}):
            result=self.feedback(packet)
        self.assertEqual(result['status'],'unavailable')
        self.assertEqual(result['diagnostic']['code'],'MAPPING_REMOVED')
        self.assertEqual(self.events(),[])
        self.assertEqual(self.feedback(packet)['status'],'recorded')
        self.assertEqual(len(self.events()),1)

    def test_source_changed_and_viewer_mismatch_never_emit(self):
        packet=self.deliver()
        root=next(r for r in self.records if r['uid']==TASK)
        path=self.root/root['path']; original=path.read_bytes();path.write_bytes(original+b'\nchanged source\n')
        result=self.feedback(packet)
        self.assertEqual(result['status'],'unavailable',result)
        self.assertEqual(self.events(),[])
        path.write_bytes(original)
        result=self.usage.submit_feedback(self.root,principal=legacy.ALICE,
            request_id=json.loads(packet.observations_json)['request_id'],used_chunk_uids=[],unused_chunk_uids=[],projection=self.projection)
        self.assertEqual(result['status'],'unavailable')
        self.assertEqual(self.events(),[])
        self.assertEqual(self.feedback(packet)['status'],'recorded')

    def test_no_delivery_or_forged_packet_cannot_bind_feedback(self):
        packet=self.packet(k=1)
        result=self.feedback(packet)
        self.assertEqual(result['status'],'unavailable')
        copied=oc.ContextPacket(packet.evidence_json,packet.observations_json)
        observed=self.deliver(copied)
        self.assertEqual(json.loads(observed.observations_json)['usage_feedback']['status'],'unavailable')
        self.assertEqual(self.feedback(packet)['status'],'unavailable')
        self.assertEqual(self.events(),[])

    def test_external_chunks_are_only_feedback_observations(self):
        packet=self.packet(k=1);ev=packet.evidence
        ev['external_blocks']=[{'chunk_id':'external:search:1','delivery_tier':'external','text':'External private answer'}]
        encoded=oc._canonical(ev)
        packet=oc.ContextPacket(encoded,packet.observations_json,self.usage._issue_snapshot(self.root,encoded))
        packet=self.deliver(packet)
        ranked=[b['chunk_id'] for b in ev['blocks'] if b['delivery_tier']=='governed']
        result=self.feedback(packet,[ranked[0],'external:search:1'],ranked[1:])
        self.assertEqual(result['status'],'recorded',result)
        self.assertNotIn('external:search:1',json.dumps(self.events()))
        self.assertEqual(self.logs()[-1]['external_feedback']['used'],['external:search:1'])

    def test_log_scope_and_delivery_never_infer_use_or_duplicate_bodies(self):
        from lib import distiller_capture,metered_model
        with mock.patch.object(distiller_capture,'capture_usage',side_effect=AssertionError('inferred use')), \
             mock.patch.object(metered_model,'call',side_effect=AssertionError('provider call')):
            payload=self.cli('--task',TASK,'--packet')
        rows=self.logs()
        self.assertEqual([r['event'] for r in rows],['invoked','packet-prepared','packet-delivered'])
        self.assertEqual(rows[0]['request_id'],rows[1]['request_id'])
        self.assertTrue(all(r['useful'] is None and r['use'] is None and r['cost'] is None for r in rows))
        self.assertTrue(all('text' not in b for b in rows[1]['feedback_context']['blocks']))
        self.assertIsNone(rows[-1]['question'])
        self.assertIsNone(rows[-1]['est_tokens_saved'])
        self.assertIsNone(payload['evidence']['usage']['used'])
        self.assertEqual(self.events(),[])
        path=self.usage._log_path(self.root,legacy.BOB,self.projection)
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        with self.assertRaises(ValueError):self.usage._log_path(self.root,'../other',self.projection)

    def test_current_revocation_and_incomparable_segments_are_unrecorded(self):
        packet=self.deliver(self.packet(task_uid=BODY,k=1))
        self.projection._graph._roots[BODY]=self.roots.manifest_root(legacy.PRIV_ALICE)
        result=self.feedback(packet)
        self.assertEqual(result['status'],'unavailable',result)
        self.assertEqual(self.events(),[])
        self.build();self.install_authority(private_leaves=True)
        packet=self.deliver(self.packet(k=8))
        result=self.feedback(packet)
        self.assertEqual(result['status'],'unavailable',result)
        self.assertEqual(self.events(),[])

    def test_prepared_but_failed_delivery_has_no_feedback_authority(self):
        packet=self.packet(k=1)
        prepared=self.usage.record_packet_delivery(self.root,packet,caller='fixture',projection=self.projection,prepared=True)
        self.assertEqual(self.feedback(prepared)['status'],'unavailable')
        self.assertEqual(self.events(),[])
        cli=cli_module();out=io.StringIO()
        sink=self.root/'directory-not-file';sink.mkdir()
        with mock.patch.object(cli,'ROOT',self.root), \
             mock.patch.object(cli.vp.ViewerProjection,'from_repo_root',return_value=self.projection), \
             mock.patch.object(cli,'_principals',return_value={}), \
             mock.patch.object(sys,'argv',['tropo-orient.py','--as',legacy.BOB,'--task',TASK,'--packet','--for-librarian',str(sink)]), \
             contextlib.redirect_stdout(out),contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(),1)
        self.assertEqual(out.getvalue(),'')
        self.assertFalse(any(r['event']=='packet-delivered' for r in self.logs()))
        self.assertTrue(any(r['event']=='error' for r in self.logs()))
        self.assertEqual(self.events(),[])

    def test_stdin_feedback_and_supplied_usage_observations(self):
        packet=self.deliver()
        ranked=[b['chunk_id'] for b in packet.evidence['blocks']]
        feedback=dict(request_id=json.loads(packet.observations_json)['request_id'],
            used_chunk_uids=[],unused_chunk_uids=ranked)
        with mock.patch.object(sys,'stdin',io.StringIO(json.dumps(feedback))):
            result=self.cli('--feedback-file','-','--json')
        self.assertEqual(result['status'],'recorded',result)
        actual={'input_tokens':18,'output_tokens':7}
        observed=self.usage.record_observation(self.root,principal=legacy.BOB,caller='session',event='session-result',
            projection=self.projection,details={'host_usage':actual,'cost':0.0003,'model_calls':None})
        self.assertEqual(observed['status'],'recorded')
        self.assertEqual(self.logs()[-1]['host_usage'],actual)
        self.assertEqual(self.logs()[-1]['cost'],0.0003)
        self.assertIsNone(self.logs()[-1]['est_tokens_saved'])
        with self.assertRaises(ValueError):self.usage._log_path(self.root,'dddddddd',self.projection)

    def test_real_boot_and_scope_use_the_existing_agent_exchange_log(self):
        from vault.tools.tests.test_orient_adoption import BootFixture
        fixture=BootFixture();fixture.setUp()
        try:
            fixture.boot()
            result=fixture.command('tropo-scope.py','--root',str(fixture.root),
                '--existing','abcd0001','--as','sage','--json')
            self.assertEqual(json.loads(result.stdout)['scope_status'],'delivered')
            log=fixture.root/'agents/sage/.tropo-capsule/librarian-log.jsonl'
            rows=[json.loads(line) for line in log.read_text().splitlines()]
            self.assertTrue(any(r['caller']=='boot' and r['event']=='packet-delivered' for r in rows))
            self.assertTrue(any(r['caller']=='scope' and r['event']=='packet-delivered' for r in rows))
            self.assertTrue(all(r['use'] is None for r in rows))
            self.assertFalse((fixture.root/'.tropo-studio/cache/orient/7b921d17/librarian-log.jsonl').exists())
        finally:fixture.doCleanups()

    def test_cache_refresh_is_observed_without_claiming_packet_delivery_or_use(self):
        from lib import orient_session
        packet=self.packet(k=1)
        with mock.patch.object(orient_session.orient_usage.vp.ViewerProjection,'from_repo_root',return_value=self.projection):
            result=orient_session.dispatch_session(self.root,action='cache-open',session_id='observed',
                principal=legacy.BOB,packet=packet,cache_path=str(self.root/'agents/sage/.tropo-capsule/session-cache/db.sqlite'))
        self.assertEqual(result['status'],'ready')
        rows=self.logs()
        self.assertEqual([r['event'] for r in rows],['invoked','cache-refresh'])
        self.assertEqual(rows[-1]['details']['model_calls'],0)
        self.assertEqual(rows[-1]['details']['delivered_chunk_count'],0)
        self.assertTrue(all(r['use'] is None for r in rows))
        self.assertEqual(self.events(),[])

    def test_question_feedback_uses_a_real_visible_anchor(self):
        payload=self.cli('--question','quartz','--packet','--caller','cockpit')
        anchor=payload['evidence']['anchor']
        offer=payload['observations']['usage_feedback']
        self.assertEqual(anchor['status'],'resolved')
        self.assertIn(anchor['uid'],self.projection.filter_visible_uids([r['uid'] for r in self.records],legacy.bob()).value)
        self.assertEqual(offer['status'],'pending')
        ranked=offer['governed_chunk_uids']
        result=self.cli('--feedback-json',json.dumps(dict(request_id=offer['request_id'],
            used_chunk_uids=ranked[:1],unused_chunk_uids=ranked[1:])))
        self.assertEqual(result['status'],'recorded',result)
        self.assertEqual(self.events()[0]['data']['task_uid'],anchor['uid'])
        self.assertEqual(self.events()[0]['subject'],anchor['uid'])

    def test_unresolvable_and_hidden_only_questions_offer_no_false_feedback(self):
        hidden=next(r for r in self.records if r['uid']==DENIED)
        hidden.update(title='cobaltkey',body='cobaltkey is private evidence.')
        self.build();self.install_authority()
        for question in ('no-such-question-word-zzzz', 'cobaltkey'):
            payload=self.cli('--question',question,'--packet','--caller','cockpit')
            self.assertIsNone(payload['evidence']['anchor']['uid'])
            offer=payload['observations']['usage_feedback']
            self.assertEqual(offer['status'],'unavailable')
            self.assertEqual(offer['diagnostic']['code'],'FEEDBACK_ANCHOR_UNAVAILABLE')
            self.assertNotIn(DENIED,json.dumps(payload))
            self.assertNotIn(DENIED,json.dumps(self.logs()))
        self.assertEqual(self.events(),[])

    def test_logged_metadata_contains_no_nested_source_text_and_reconstructs(self):
        # Multiple chunks ensure nonempty neighbouring text exists to remove.
        body='# Sensitive heading text\n\n'+('This source sentence is private textual context. '*30)
        record=next(r for r in self.records if r['uid']==TASK)
        (self.root/record['path']).write_text('---\nuid: '+TASK+'\ntype: task\n---\n'+body)
        packet=self.deliver(self.packet(k=8))
        block=next(b for b in packet.evidence['blocks'] if b['uid']==TASK)
        self.assertTrue(block['verified_span']['text'])
        self.assertTrue(block['context_window']['following'])
        prepared=next(r for r in self.logs() if 'feedback_context' in r)
        logged=json.dumps(prepared)
        self.assertNotIn('This source sentence',logged)
        self.assertNotIn('Sensitive heading text',logged)
        def check(value):
            if isinstance(value,dict):
                self.assertFalse(set(value) & {'text','body','preceding','following','span_anchor','evidence_span'})
                for item in value.values():check(item)
            elif isinstance(value,list):
                for item in value:check(item)
        check(prepared['feedback_context']['blocks'])
        saved=next(b for b in prepared['feedback_context']['blocks'] if b['chunk_id']==block['chunk_id'])
        self.assertEqual(saved['verified_span']['char_start'],block['verified_span']['char_start'])
        self.assertEqual(saved['context_window']['following_span'],block['context_window']['following_span'])
        self.assertEqual(self.feedback(packet)['status'],'recorded')
        self.assertEqual(len(self.events()),1)

    def test_feedback_log_failure_does_not_block_packet_output(self):
        with mock.patch.object(self.usage,'_open_log',side_effect=OSError('read-only observation home')):
            payload=self.cli('--task',TASK,'--packet')
        self.assertEqual(payload['observations']['usage_feedback']['status'],'unavailable')
        self.assertTrue(payload['evidence']['blocks'])
        self.assertEqual(self.events(),[])


class Compatibility(unittest.TestCase):
    """New direct consumer checks; existing legacy suites retain their own assertions."""
    def test_strict_committed_history_missing_snapshot_cannot_borrow_current_state(self):
        from vault.tools.tests import test_distiller_orient as old
        fixture = old.BootOrientCase(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        first, _, _ = fixture.run_boot()
        second, _, _ = fixture.run_boot()
        self.assertTrue(first.ok, first.error)
        self.assertEqual(first.value, second.value)
        self.assertFalse(first.value.observe_all)
        self.assertIn('Living-Transfer', first.value.living_transfer)
        good = fixture.git.run('rev-parse', 'HEAD').stdout.strip()
        fixture.git.run('rm', 'vault/boot-orientation-snapshot.json')
        missing = fixture.git.commit('remove committed snapshot for compatibility control')
        broken, _, _ = fixture.run_boot(as_of=missing)
        self.assertFalse(broken.ok)
        self.assertEqual(broken.error.field, 'boot_snapshot.bytes')
        fixture.git.run('checkout', good, '--', 'vault/boot-orientation-snapshot.json')
        restored = fixture.git.commit('restore committed snapshot')
        replay, _, _ = fixture.run_boot(as_of=restored)
        self.assertTrue(replay.ok, replay.error)
        self.assertEqual(first.value.ranked_open_work.uids(), replay.value.ranked_open_work.uids())

    def test_legacy_orientation_defaults_stay_deterministic_and_model_free(self):
        from vault.tools.tests import test_distiller_orient as old
        from lib import llm, metered_model
        fixture = old.OrientChassisCase(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        with mock.patch.object(llm, 'call_locked', side_effect=AssertionError('default model invocation')), \
             mock.patch.object(metered_model, 'call', side_effect=AssertionError('default metered invocation')):
            first, first_reads = fixture.orient()
            second, second_reads = fixture.orient()
        self.assertTrue(first.ok, first.error)
        self.assertEqual(first.value, second.value)
        self.assertEqual(first.value.query_seeds.uids, ('query001',))
        self.assertTrue(first.value.query_seeds.fallback_used)
        self.assertTrue(first.value.distillation.fallback_used)
        self.assertIsNone(first.value.distillation.capture_id)
        self.assertEqual(first.value.distillation.capture_status, 'pending')

    def test_original_source_classification_and_paid_preparation_are_local_and_unspent(self):
        from vault.tools.tests import test_orient_tool_read as old
        from lib import llm, metered_model
        fixture = old.ToolCase(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        files = lambda: {str(p): p.read_bytes() for p in fixture.fx.root.rglob('*') if p.is_file()}
        before = files()
        with mock.patch.object(llm, 'call_locked', side_effect=AssertionError('preview called a provider')), \
             mock.patch.object(metered_model, 'call', side_effect=AssertionError('preview spent')):
            prepared = old.tool.prepare_read('aa000001', 'Source inspection',
                [old.item('aa000001'), old.item('bb000002')])
        self.assertEqual(prepared.preview['count'], 2)
        self.assertTrue(prepared.preview['approval_required'])
        self.assertEqual(prepared.bodies['aa000001'].decode(), old.FIXTURE['aa000001']['body'])
        self.assertEqual(old.tool.egress_class('aa000001', fixture.records), old.vp.OS_SEGMENT)
        self.assertTrue(old.tool._imported('bb000002',fixture.records['bb000002']))
        self.assertEqual(before, files(), 'preparation wrote a source or reserved spend')
        raw = (fixture.fx.root/'vault/files/aa000001.md').read_bytes()
        (fixture.fx.root/'vault/files/aa000001.md').write_bytes(raw.replace(b'It is ours', b'It remains ours'))
        changed = old.tool.prepare_read('aa000001', 'Source inspection', [old.item('aa000001')])
        self.assertNotEqual(prepared.bodies['aa000001'], changed.bodies['aa000001'])
        (fixture.fx.root/'vault/files/aa000001.md').write_bytes(raw)
        restored = old.tool.prepare_read('aa000001', 'Source inspection', [old.item('aa000001'),old.item('bb000002')])
        self.assertEqual(prepared.preview, restored.preview)


class ComposedPath(unittest.TestCase):
    """One native scratch Studio; success values always come from real consumers."""
    def setUp(self):
        from vault.tools.tests.test_orient_adoption import BootFixture
        from lib import orient_usage, orient_session, orient_reach, orient_boot_current
        self.f = BootFixture(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.root = self.f.root
        self.usage, self.session, self.reach, self.boot = orient_usage, orient_session, orient_reach, orient_boot_current
        self.principal = '7b921d17'
        scratch = tempfile.TemporaryDirectory(prefix='composed-cache-export-')
        self.addCleanup(scratch.cleanup); self.scratch = Path(scratch.name).resolve()
        self.cache = self.scratch/'cache.sqlite'
        self.extra = self.root/'vault/files/abcd0002.md'
        self.extra.write_text('---\nuid: abcd0002\ntitle: Unrelated body source\ntype: note\nstatus: active\nstate: active\n---\nQuartz union-only evidence.\n')
        self.rebuild()

    def rebuild(self):
        self.f.command('tropo-rebuild-index.py','--vault-path',str(self.root),'--apply','--skip-rehydrate')

    def command(self, *args, expected=0):
        return json.loads(self.f.command('tropo-orient.py','--root',str(self.root),'--as',self.principal,*args,expected=expected).stdout)

    def packet(self, **kwargs):
        return oc.assemble_packet(self.root,task_uid='abcd0001',principal=self.principal,terms=('quartz',),**kwargs)

    def open_store(self):
        store=self.session.SessionStore.open(self.root,'composed',self.session.Viewer(self.principal),self.cache)
        self.addCleanup(store.close);return store

    def install_export(self):
        import shutil
        export=self.scratch/'export';export.mkdir()
        shutil.copyfile(Path(__file__).parent/'fixtures/orient-completion/local-export/note.txt',export/'note.txt')
        path=self.root/self.reach.INSTALLED_CONFIG
        path.write_text(json.dumps({'version':1,'protected_roots':[],'sources':[{
            'source_id':'composed-export','export_root':str(export),
            'documents':[{'path':'note.txt','corpus_id':'operations'}],
            'permissions':[{'principal':self.principal,'corpus_id':'operations',
                'context':'sanitized-fixture-export','allowed_paths':['note.txt']}]}]}))
        return export

    def authorized_events(self):
        from lib.orient_boot_current import _module
        from lib import event_identity, viewer_projection as vp
        union=event_identity.load_event_union(self.root)
        query=_module('tropo-query-events')
        projection=vp.ViewerProjection.from_repo_root(self.root)
        visible=query.query_jsonl(None,None,None,100,None,event_union=union,
            viewer=vp.Viewer(principal_uid=self.principal),projection=projection)
        public=query.query_jsonl(None,None,None,100,None,event_union=union)
        return union,visible,public

    def test_native_scope_source_change_cache_export_feedback_and_authorized_reader(self):
        scoped=json.loads(self.f.command('tropo-scope.py','--root',str(self.root),'--new','design-brief',
            '--title','New quartz inquiry','--context','abcd0001','--author','sage-g1','--as','sage','--json').stdout)
        self.assertEqual(scoped['scope_status'],'delivered')
        self.assertTrue(Path(scoped['minted']['path']).is_file())
        ev=scoped['packet']['evidence']
        self.assertEqual(ev['anchor']['uid'],'abcd0001')
        self.assertIn('abcd0002',{r['uid'] for r in ev['inventory']})
        self.assertTrue(ev['recall']['complete'])
        self.assertIn('Quartz current complete body.',''.join(b['text'] for b in ev['blocks']))
        opened=self.command('--task','abcd0001','--packet','--session','flow','--session-action','cache-open','--cache-path',str(self.cache))
        self.assertEqual(opened['status'],'ready')
        self.f.work.write_text(self.f.work.read_text().replace('current complete','changed current exact'))
        stale=self.command('--session','flow','--session-action','cache-lookup','--cache-path',str(self.cache),expected=1)
        self.assertEqual(stale['status'],'unavailable')
        self.assertEqual(stale['blocks'],[])
        fresh=self.command('--task','abcd0001','--packet','--session','flow','--session-action','cache-refresh','--cache-path',str(self.cache))
        self.assertEqual(fresh['status'],'ready')
        warm=self.command('--session','flow','--session-action','cache-lookup','--cache-path',str(self.cache))
        self.assertIn('changed current exact',''.join(b['text'] for b in warm['blocks']))
        self.assertEqual(warm['source_revalidation'],'current')
        export=self.install_export();before={p.name:p.read_bytes() for p in export.iterdir()}
        reached=self.command('--task','abcd0001','--terms','cobalt','--packet',
            '--reach-source','composed-export','--reach-corpus','operations')
        self.assertIn('continuity desk',reached['evidence']['external_blocks'][0]['text'])
        offer=reached['observations']['usage_feedback'];self.assertEqual(offer['status'],'pending')
        governed=offer['governed_chunk_uids'];external=offer['external_chunk_uids']
        self.assertTrue(governed and external)
        before_events=self.authorized_events()[0]
        from lib import distiller_capture, event_identity
        self.assertFalse([e for e in before_events if e['type']==distiller_capture.USAGE_EVENT_TYPE])
        feedback=dict(request_id=offer['request_id'],used_chunk_uids=governed[:1]+external,
                      unused_chunk_uids=governed[1:])
        captured=self.command('--feedback-json',json.dumps(feedback),'--json')
        self.assertEqual(captured['status'],'recorded',captured)
        union,visible,public=self.authorized_events()
        events=[e for e in visible if event_identity.immutable_event_uid(e)==captured['event_uid']]
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['data']['task_uid'],'abcd0001')
        self.assertEqual(events[0]['data']['used_chunk_uids'],governed[:1])
        self.assertFalse(set(external)&set(events[0]['data']['used_chunk_uids']))
        self.assertNotIn(captured['event_uid'],{event_identity.immutable_event_uid(e) for e in public})
        self.assertEqual(before,{p.name:p.read_bytes() for p in export.iterdir()})

    def test_source_resolver_union_and_pruning_removals_change_real_packet(self):
        baseline=self.packet().evidence
        self.assertIn('abcd0002',{r['uid'] for r in baseline['inventory']})
        with sqlite3.connect(self.root/'vault/00-index.sqlite') as conn:conn.execute('DROP TABLE entries_fts')
        missing=self.packet().evidence
        self.assertFalse(missing['recall']['complete'])
        self.assertNotIn('abcd0002',{r['uid'] for r in missing['inventory']})
        self.rebuild()
        self.assertIn('abcd0002',{r['uid'] for r in self.packet().evidence['inventory']})
        with mock.patch.object(oc.StudioBodyReader,'source_path',side_effect=ValueError('removed source resolver')):
            no_source=self.packet().evidence
        self.assertEqual(no_source['blocks'],[])
        self.assertTrue(self.packet().evidence['blocks'])
        # Use the accepted stamp builder only to author immutable fixture inputs.
        spec=PruningConsumption.spec
        import yaml
        (self.root/'STUDIO.md').write_text('---\nuid: '+spec['origin_studio']+'\n---\n')
        policy=self.root/f"vault/files/{spec['policy_uid']}.md"
        policy.write_text('---\n'+yaml.safe_dump(dict(uid=spec['policy_uid'],title='Policy',type='loop',status='active',
            state='active',runner='gardener-body-judge',version=spec['judge_version']))+'---\nPolicy fixture.\n')
        stamp_fixture=type('StampInputs',(),{})();stamp_fixture.root=self.root;stamp_fixture.spec=spec
        stamp_fixture.records=[{'uid':'abcd0002','path':'vault/files/abcd0002.md'}]
        PruningConsumption.stamp(stamp_fixture,uid='abcd0002')
        self.rebuild()
        screened=self.packet().evidence
        self.assertNotIn('abcd0002',screened['selected_uids'])
        self.assertEqual(next(d for d in screened['pruning']['decisions'] if d['uid']=='abcd0002')['status'],'valid')
        with mock.patch.object(oc.pc,'evaluate_pruning_contract',side_effect=ValueError('removed pruning evaluator')):
            removed=self.packet().evidence
        self.assertNotEqual(screened['pruning'],removed['pruning'])
        self.assertIn('abcd0002',removed['selected_uids'])
        self.assertNotIn('abcd0002',self.packet().evidence['selected_uids'])

    def test_cache_reach_and_trusted_mapping_removals_change_actual_verdicts(self):
        store=self.open_store();packet=self.packet()
        self.assertEqual(store.refresh(packet)['status'],'ready')
        self.assertEqual(store.lookup()['status'],'ok')
        with mock.patch.object(self.usage,'revalidate_chunk_manifest',side_effect=ValueError('removed cache revalidator')):
            with self.assertRaisesRegex(ValueError,'removed cache revalidator'):store.lookup()
        self.assertEqual(store.lookup()['status'],'ok')
        self.install_export()
        args=dict(question='cobalt',reach_source='composed-export',reach_corpus='operations')
        self.assertTrue(self.packet(**args).evidence['external_blocks'])
        with mock.patch.object(self.reach,'load_installed_adapter',return_value=None):
            absent=self.packet(**args).evidence
        self.assertEqual(absent['external_blocks'],[])
        self.assertEqual(absent['external']['status'],'source_not_configured')
        self.assertTrue(self.packet(**args).evidence['external_blocks'])
        delivered=self.usage.record_packet_delivery(self.root,packet,caller='composed')
        offer=json.loads(delivered.observations_json)['usage_feedback'];ranked=offer['governed_chunk_uids']
        feedback=dict(principal=self.principal,request_id=offer['request_id'],used_chunk_uids=ranked,unused_chunk_uids=[])
        with mock.patch.object(self.usage,'resolve_chunk_mapping',side_effect=ValueError('removed trusted mapper')):
            refused=self.usage.submit_feedback(self.root,**feedback)
        self.assertEqual(refused['status'],'unavailable')
        self.assertEqual(self.usage.submit_feedback(self.root,**feedback)['status'],'recorded')

    def require_cockpit_runner(self):
        """f0152a0e62ae: skip, naming why, when `node --import tsx` cannot run here (a clone or a capture without tropo-app/node_modules).
        Called after every assertion that needs no runner, so those still run; with the runner present nothing changes."""
        reason=tsx_runtime.unavailable_reason(TOOLS.parents[1]/'tropo-app')
        if reason: self.skipTest(reason)

    def test_actual_external_packet_is_not_silently_omitted_by_cockpit(self):
        self.install_export()
        reached=self.command('--task','abcd0001','--terms','cobalt','--packet',
            '--reach-source','composed-export','--reach-corpus','operations')
        self.assertEqual(reached['evidence']['external']['status'],'ok')
        self.assertIn('continuity desk',reached['evidence']['external_blocks'][0]['text'])
        reached_path=self.scratch/'reached.json';reached_path.write_text(json.dumps(reached))
        boot_path=self.scratch/'boot.json';boot_path.write_text(json.dumps(self.f.boot()))
        self.require_cockpit_runner()
        import subprocess,os
        result=subprocess.run(['node','--import','tsx','tests/a180-composed-schema.tsx'],cwd=TOOLS.parents[1]/'tropo-app',
            env={**os.environ,'ORIENT_FIXTURE_ROOT':str(self.root),'ORIENT_BOOT_PACKET':str(boot_path),
                 'ORIENT_EXTERNAL_PACKET':str(reached_path)},capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)

    def test_boot_callback_and_real_cockpit_consume_the_packet_schema(self):
        boot=self.f.boot();self.assertTrue(boot['evidence']['current_boot'])
        from lib import boot_reads
        def report():
            output=io.StringIO()
            argv=['boot-read-report','--vault-root',str(self.root),'--agent','sage','--generation','G1','--harness','codex','--json']
            with mock.patch.object(sys,'argv',argv),contextlib.redirect_stdout(output):
                code=boot_reads.report_main(self.root)
            self.assertEqual(code,0);return json.loads(output.getvalue())
        self.assertEqual(report()['orient_delivery']['status'],'delivered')
        with mock.patch.object(self.boot,'ensure_boot_delivery',side_effect=ImportError('removed boot callback')):
            missing=report()
        self.assertEqual(missing['orient_delivery']['status'],'unavailable')
        self.assertEqual(report()['orient_delivery']['status'],'delivered')
        boot_path=self.scratch/'boot.json';boot_path.write_text(json.dumps(boot))
        self.require_cockpit_runner()
        import subprocess,os
        result=subprocess.run(['node','--import','tsx','tests/a180-composed-schema.tsx'],cwd=TOOLS.parents[1]/'tropo-app',
            env={**os.environ,'ORIENT_FIXTURE_ROOT':str(self.root),'ORIENT_BOOT_PACKET':str(boot_path)},capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
        self.assertIn('same-schema',result.stdout)


class PacketStageC(PruningConsumption):
    """Current packet to actual Stage C with only the existing fake model edge."""
    def setUp(self):
        super().setUp()
        ChunkProvenance.install_authority(self)
        (self.root/'.tropo').mkdir(exist_ok=True)
        self.sent=[]
        self.edges=[]

    def paid_cli(self, *args, mutate_at_gateway=None):
        import types
        from lib import llm
        cli=cli_module();edge_type=cli.MeteredEdge
        def provider(task,messages,**kwargs):
            payload=json.loads(messages[0]['content']);self.sent.append((task,payload))
            content={'brief':'What does the current source say?'}
            if task==cli.stage_c.C2_TASK_CLASS:
                first=payload['survivors'][0]
                content={'spans':[first['copyable_spans'][0]]}
            return llm.LockedLLMResponse(text=json.dumps(content),model=llm.LOCKED_TASK_MODELS[task],
                usage={'input_tokens':120,'output_tokens':30,'cache_read_input_tokens':0,
                       'cache_creation_input_tokens':0,'service_tier':'standard','inference_geo':'not_available'})
        def edge(**kwargs):
            self.edges.append(True)
            from vault.tools.tests.test_metered_model import contract
            return edge_type(studio_root=self.root,run_uid='a180c001',provider_call=provider,
                policy_resolver=contract,environment={})
        def gateway(*args,**kwargs):
            if mutate_at_gateway:mutate_at_gateway()
            return types.SimpleNamespace(close=lambda:None)
        output=io.StringIO()
        with mock.patch.object(cli,'ROOT',self.root),mock.patch.object(cli,'FILES',self.root/'vault/files'), \
             mock.patch.object(cli.vp.ViewerProjection,'from_repo_root',return_value=self.projection), \
             mock.patch.object(cli,'_principals',return_value={}), \
             mock.patch.object(cli,'MeteredEdge',side_effect=edge),mock.patch('socket.create_connection',side_effect=gateway), \
             mock.patch.object(cli,'orient',side_effect=AssertionError('legacy rerank after packet')), \
             mock.patch.object(sys,'argv',['tropo-orient.py','--as',legacy.BOB,'--packet','--read',*args]), \
             contextlib.redirect_stdout(output),contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(),0,output.getvalue())
        return json.loads(output.getvalue())

    def test_unapproved_preview_prices_only_pruned_captured_source_with_zero_calls(self):
        self.stamp()
        result=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        self.assertEqual(result['packet_version'],oc.PACKET_VERSION)
        self.assertEqual([r['uid'] for r in result['read_preview']['documents']],[GRAPH,TASK])
        self.assertTrue(result['approval_required'])
        self.assertTrue(result['read_preview']['quote_token'])
        self.assertNotIn('read',result)
        self.assertEqual(self.sent,[]);self.assertEqual(self.edges,[])
        self.assertFalse((self.root/'vault/loop-runs/.model-spend').exists())
        self.assertNotIn(OVERLAP,{b['uid'] for b in result['evidence']['blocks']})

    def test_approved_actual_stage_c_uses_exact_priced_bodies_and_guarded_spans(self):
        self.stamp()
        preview=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        result=self.paid_cli('--task',TASK,'--terms','quartz','--k','2','--yes','--quote-token',preview['read_preview']['quote_token'])
        self.assertEqual(result['read']['status'],'read',result.get('read'))
        sent=next(payload for task,payload in self.sent if task==stage.C2_TASK_CLASS)
        self.assertEqual([r['uid'] for r in sent['survivors']],[GRAPH,TASK])
        self.assertEqual(result['read_preview']['quote_token'],preview['read_preview']['quote_token'])
        self.assertNotIn('read',result['evidence'])
        for span in result['read']['spans']:
            source=stage.StudioBodyReader(self.root,self.root/'vault/files',{r['uid']:r for r in self.records}).source(span['uid'])
            body=source.body.decode()
            self.assertEqual(body[span['char_start']:span['char_end']],span['text'])
        self.assertEqual(len(self.edges),1)

    def test_quote_ignores_observation_activity_and_unselected_source(self):
        first=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        from lib.orient_usage import _strict_emitter
        _strict_emitter(self.root)(event_type='tropo.message.sent',source='/tools/test-fixture',source_uid='ca90f098',
            lifecycle='ephemeral',subject='dddddddd',data={'body':'Unrelated activity.'},strict=True)
        path=self.root/next(r['path'] for r in self.records if r['uid']==META)
        path.write_text(path.read_text()+'\nUnrelated unselected body revision.\n')
        second=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        self.assertNotEqual(first['observations']['request_id'],second['observations']['request_id'])
        self.assertEqual(first['read_preview']['quote_token'],second['read_preview']['quote_token'])
        self.assertEqual(self.sent,[])

    def test_stale_body_scope_and_pruning_quotes_refuse_before_edge(self):
        first=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        quote=first['read_preview']['quote_token']
        original=(self.root/next(r['path'] for r in self.records if r['uid']==OVERLAP)).read_bytes()
        for change,args in (
            (lambda: (self.root/next(r['path'] for r in self.records if r['uid']==OVERLAP)).write_bytes(original+b'\nChanged selected source.\n'),()),
            (lambda:None,('--exclude-uid',OVERLAP)),
            (lambda:self.stamp(),()),
        ):
            (self.root/next(r['path'] for r in self.records if r['uid']==OVERLAP)).write_bytes(original)
            change()
            result=self.paid_cli('--task',TASK,'--terms','quartz','--k','2',*args,'--yes','--quote-token',quote)
            self.assertIn('read_preflight_refusal',result)
            self.assertNotIn('read',result)
            self.assertEqual(self.sent,[]);self.assertEqual(self.edges,[])

    def test_approval_source_race_refuses_after_gateway_before_reservation(self):
        preview=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        path=self.root/next(r['path'] for r in self.records if r['uid']==OVERLAP)
        result=self.paid_cli('--task',TASK,'--terms','quartz','--k','2','--yes','--quote-token',preview['read_preview']['quote_token'],
            mutate_at_gateway=lambda:path.write_bytes(path.read_bytes()+b'\nChanged at approval.\n'))
        self.assertIn('read_preflight_refusal',result)
        self.assertEqual(self.edges,[]);self.assertEqual(self.sent,[])

    def test_revoked_source_visibility_at_approval_never_reaches_edge(self):
        preview=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        def revoke():
            self.projection._graph._roots[OVERLAP]=self.roots.manifest_root(legacy.PRIV_ALICE)
        result=self.paid_cli('--task',TASK,'--terms','quartz','--k','2','--yes','--quote-token',preview['read_preview']['quote_token'],
            mutate_at_gateway=revoke)
        self.assertIn('read_preflight_refusal',result)
        self.assertEqual(self.edges,[]);self.assertEqual(self.sent,[])

    def test_keep_history_unknown_and_pruning_removal_control_change_actual_preview(self):
        self.stamp()
        original=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        self.assertNotIn(OVERLAP,[d['uid'] for d in original['read_preview']['documents']])
        history=self.paid_cli('--task',TASK,'--terms','quartz','--k','2','--include-uid',OVERLAP)
        self.assertIn(OVERLAP,[d['uid'] for d in history['read_preview']['documents']])
        self.stamp(keep=True)
        kept=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        self.assertIn(OVERLAP,[d['uid'] for d in kept['read_preview']['documents']])
        self.stamp(edit=lambda value:value.update(judge_version='stale-fixture-version'))
        unknown=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        self.assertIn(OVERLAP,[d['uid'] for d in unknown['read_preview']['documents']])
        self.stamp()
        normal=oc._source_pruning
        def remove(*args,**kwargs):
            result=normal(*args,**kwargs);result.update(eligible=True);return result
        with mock.patch.object(oc,'_source_pruning',side_effect=remove):
            fault=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        self.assertIn(OVERLAP,[d['uid'] for d in fault['read_preview']['documents']])
        restored=self.paid_cli('--task',TASK,'--terms','quartz','--k','2')
        self.assertEqual(restored['read_preview']['quote_token'],original['read_preview']['quote_token'])

    def test_question_resolves_visible_anchor_and_unmatched_has_no_provider_offer(self):
        result=self.paid_cli('--question','quartz','--k','2')
        self.assertEqual(result['evidence']['anchor']['status'],'resolved')
        self.assertTrue(result['read_preview']['quote_token'])
        missing=self.paid_cli('--question','no-such-phrase-zzzz','--k','2')
        self.assertIsNone(missing['evidence']['anchor']['uid'])
        self.assertIn('read_preflight_refusal',missing)
        self.assertNotIn('read_preview',missing)
        self.assertEqual(self.sent,[])

    def test_external_reach_is_disclosed_and_never_sent_by_approved_read(self):
        from lib import orient_reach
        with tempfile.TemporaryDirectory(prefix='a180-paid-export-') as folder:
            export=Path(folder).resolve()
            (export/'reference.txt').write_text('Quartz external-only material must stay local.')
            config={'version':1,'protected_roots':[],'sources':[{'source_id':'reference-export',
                'export_root':str(export),'documents':[{'path':'reference.txt','corpus_id':'reference',
                    'original_locator':'https://example.invalid/reference'}],
                'permissions':[{'principal':legacy.BOB,'corpus_id':'reference','context':'fixture-local-export',
                    'allowed_paths':['reference.txt']}]}]}
            path=self.root/orient_reach.INSTALLED_CONFIG;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(config))
            flags=('--task',TASK,'--terms','quartz','--k','2','--reach-source','reference-export','--reach-corpus','reference')
            preview=self.paid_cli(*flags)
            self.assertEqual(len(preview['evidence']['external_blocks']),1)
            self.assertEqual(preview['read_preview']['external_excluded']['count'],1)
            self.assertIn('not included',preview['read_preview']['external_excluded']['reason'])
            result=self.paid_cli(*flags,'--yes','--quote-token',preview['read_preview']['quote_token'])
            self.assertEqual(result['read']['status'],'read',result.get('read'))
            self.assertNotIn('external-only material',json.dumps(self.sent))
            self.assertIsNone(result['observations']['model_calls'])
            self.assertEqual(result['observations']['stage_c']['status'],'read')

    def test_reader_snapshot_is_reused_and_serialized_context_is_untrusted(self):
        class CountingReader(stage.StudioBodyReader):
            def __init__(self,*args):super().__init__(*args);self.captures={}
            def source(self,uid):
                if uid not in self._sources:self.captures[uid]=self.captures.get(uid,0)+1
                return super().source(uid)
        reader=CountingReader(self.root,self.root/'vault/files',{r['uid']:r for r in self.records})
        packet=self.packet(k=2,body_reader=reader,capture_read_context=True)
        cli=cli_module()
        with mock.patch.object(cli,'ROOT',self.root),mock.patch.object(cli,'FILES',self.root/'vault/files'):
            prepared,_,context=cli.prepare_packet_read(packet)
        self.assertIs(prepared.reader,reader)
        self.assertIs(context.reader,reader)
        self.assertTrue(all(count==1 for count in reader.captures.values()))
        for uid,body in prepared.bodies.items():self.assertEqual(body,context.captures[uid].body)
        serialized=oc.ContextPacket(packet.evidence_json,packet.observations_json,packet._chunk_snapshot)
        with self.assertRaises(ValueError):cli.prepare_packet_read(serialized)


if __name__=='__main__':
    unittest.main()
