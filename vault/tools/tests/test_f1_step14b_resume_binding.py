#!/usr/bin/env python3
"""Actual resume and trusted reader context; no provider or public operation.

F1_SIGNOFF_SOURCE_ROOT may select an unchanged checkout for red-before proof.
Only fixture roots are written. Expensive work is represented by completion
rows; the lock, bootstrap, pause/resume CLI, append and every reader are real.
"""
from __future__ import annotations
import copy
import importlib.util
import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock
import yaml

ROOT = Path(os.environ.get('F1_SIGNOFF_SOURCE_ROOT', Path(__file__).resolve().parents[3]))
sys.path[:0] = [str(ROOT/'vault/tools/tests'), str(ROOT/'vault/tools'), str(ROOT/'.tropo/scripts')]
import f1_s7_cases as composed
from lib import signoff_targets as targets
from lib import release_authorization as authorization
from lib import release_package
FIRE = targets.PUBLIC_FIRE_STEP
HUMAN = 'mike-maziarz'
QUESTION = 'human: Approve this specific encounter result'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ActualResumeBindings(unittest.TestCase):
    def studio(self, *, same_operation=True, complete_secondary=True, primary=None, secondary_eligible=False):
        s = composed.ComposedStudio(self, claims=False)
        primary = primary or composed.HARNESS
        if primary != FIRE:
            for uid in (composed.HARNESS, composed.COLD):
                path = s.files/(uid+'.md')
                text = path.read_text(); end = text.index('\n---', 4)
                fm = yaml.safe_load(text[4:end])
                fm['exit_criteria'] = [QUESTION]
                if secondary_eligible and uid == composed.COLD:
                    fm['depends_on_steps'] = []
                if same_operation:
                    fm['instructions_ref'] = '6f3d2a18'
                    fm['verification_command'] = None
                path.write_text('---\n'+yaml.safe_dump(fm, sort_keys=False)+'---'+text[end+4:])
        for uid in ('7b921d17','cdf9b3ad'):
            shutil.copy2(ROOT/'vault/files'/(uid+'.md'), s.files/(uid+'.md'))
        s.lock(); s.bootstrap(); s.run('candidate')
        completed = [primary]
        if primary != FIRE and complete_secondary:
            completed.append(composed.COLD)
        for uid in completed:
            self.append(s, {'event':'step_completed', 'actor':composed.ACTOR, 'step':uid,
                            'span_id':'fixture-'+uid, 'data':{}})
        s.run('project')
        s.run('cli','pause','--reason','fixture decision offered','--step',primary)
        return s

    def append(self, s, row):
        with (s.run_dir/'run.jsonl').open('a') as handle:
            handle.write(json.dumps(row)+'\n')

    def resume(self, s, ids=None, **kw):
        argv=['cli','resume','--confirmation-granted-by',HUMAN]
        if ids is not None: argv += ['--satisfies-criteria',','.join(ids)]
        return s.run(*argv, expect=kw.get('expect'))

    def answer(self, s):
        return [r for r in s.rows() if r.get('event')=='human_signoff'][-1]

    def test_actual_resume_records_one_equivalent_offered_answer_with_complete_identity(self):
        s=self.studio()
        ids=[composed.HARNESS+'#0',composed.COLD+'#0']
        result=self.resume(s,ids)
        self.assertEqual(result.returncode,0,result.stderr)
        answer=self.answer(s); data=answer['data']
        self.assertEqual(data['satisfies_criteria'],ids)
        self.assertEqual(data['release_run_uid'],s.run_uid)
        self.assertEqual(data['release_activation_uid'],s.activation_uid)
        self.assertEqual(answer['trace_id'],s.activation_uid)
        self.assertEqual(answer['actor'],HUMAN)
        self.assertEqual(data['signer_principal_uid'],'7b921d17')
        self.assertEqual(data['declaration_digest'],s.frontmatter(s.run_uid)['declaration_digest'])
        self.assertEqual(data['candidate_sha256'],release_package.active_candidate(s.rows(),s.run_uid)['candidate_sha256'])
        self.assertEqual(s.rows()[-1]['event'],'pause_resumed')
        self.assertEqual(s.rows()[-1]['actor'],composed.ACTOR)
        self.assertEqual(len([r for r in s.rows() if r.get('event')=='human_signoff']),1)
        engine=load('actual_resume_engine',s.root/'vault/tools/9e7003b1.py')
        decls=engine.get_step_declarations(s.rows())
        for uid in (composed.HARNESS,composed.COLD):
            self.assertFalse(engine._step_has_pending_human_criterion(uid,decls[uid],s.rows()))
            self.assertEqual(engine.evaluate_criterion(QUESTION,{}, {},run_events=s.rows(),
                owning_step=uid,criterion_index=0,declarations=decls)['verdict'],'pass')
        s.assert_production_untouched()

    def test_actual_resume_accepts_equivalent_currently_eligible_secondary(self):
        s=self.studio(complete_secondary=False, secondary_eligible=True)
        engine=load('eligible_resume_engine',s.root/'vault/tools/9e7003b1.py')
        _activation, _pr, _folder, rows, state=engine.load_run(s.activation_uid)
        decls=engine.get_step_declarations(rows)
        self.assertEqual(state['step_status'][composed.COLD],'declared')
        eligible=engine.compute_eligible_steps(dict(state,run_status='active'),decls,
                                               events=rows,activation_uid=s.activation_uid,
                                               applicability=engine._policy_applicability(state))
        self.assertIn(composed.COLD,eligible)
        result=self.resume(s,[composed.HARNESS+'#0',composed.COLD+'#0'])
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.answer(s)['data']['satisfies_criteria'],
                         [composed.HARNESS+'#0',composed.COLD+'#0'])
        s.assert_production_untouched()

    def test_actual_resume_refuses_each_bad_request_without_any_journal_append(self):
        for label in ('ineligible','different-operation','future-index','machine','empty-target','invalidated','missing-snapshot'):
            with self.subTest(label=label):
                s=self.studio(same_operation=label!='different-operation',complete_secondary=label!='ineligible')
                ids=[composed.HARNESS+'#0',composed.COLD+'#0']
                if label=='future-index': ids[-1]=composed.COLD+'#99'
                if label=='machine': ids[-1]=FIRE+'#1'
                if label=='empty-target': ids[-1]=''
                if label=='invalidated':
                    sha=release_package.active_candidate(s.rows(),s.run_uid)['candidate_sha256']
                    self.append(s,{'event':'tropo.release.candidate_invalidated','data':{
                        'release_run_uid':s.run_uid,'candidate_sha256':sha}})
                if label=='missing-snapshot':
                    (s.run_dir/'declaration-snapshot.json').rename(s.run_dir/'snapshot-unavailable.json')
                if label=='ineligible':
                    self.assertEqual(s.state()['step_status'][composed.COLD],'declared')
                    self.assertNotIn(composed.COLD,s.state()['eligible_steps'])
                before=(s.run_dir/'run.jsonl').read_bytes()
                result=self.resume(s,ids)
                self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertEqual((s.run_dir/'run.jsonl').read_bytes(),before)
                s.assert_production_untouched()

    def test_every_release_reader_rejects_each_wrong_or_missing_binding(self):
        s=self.studio(primary=FIRE)
        result=self.resume(s)
        self.assertEqual(result.returncode,0,result.stderr)
        rows=s.rows(); answer=self.answer(s); sha=answer['data']['candidate_sha256']
        engine=load('bound_reader_engine',s.root/'vault/tools/9e7003b1.py')
        ship=load('bound_reader_ship',ROOT/'vault/tools/tropo-ship.py')
        decls=engine.get_step_declarations(rows)
        original=(s.run_dir/'run.jsonl').read_bytes()
        for field in ('baseline','candidate_sha256','release_run_uid','release_activation_uid',
                      'declaration_digest','trace_id','missing-run','missing-criteria','actor'):
            with self.subTest(field=field):
                altered=copy.deepcopy(rows)
                signed=next(r for r in reversed(altered) if r.get('event')=='human_signoff')
                if field=='trace_id':signed['trace_id']='deadbeef'
                elif field=='actor': signed['actor']='unregistered-signer';signed['data']['signed_by']=HUMAN
                elif field=='missing-run':signed['data'].pop('release_run_uid',None)
                elif field=='missing-criteria':signed['data'].pop('satisfies_criteria',None)
                elif field!='baseline':signed['data'][field]='b'*64 if 'sha256' in field or 'digest' in field else 'deadbeef'
                (s.run_dir/'run.jsonl').write_text('\n'.join(json.dumps(r) for r in altered)+'\n')
                good=field=='baseline'
                # Pending retains its narrower verdict policy; identity checks must still agree.
                if field!='actor':
                    self.assertEqual(engine._step_has_pending_human_criterion(FIRE,decls[FIRE],altered),not good)
                evaluated=engine.evaluate_criterion(decls[FIRE]['exit_criteria'][0],{}, {},run_events=altered,
                                                     owning_step=FIRE,criterion_index=0,declarations=decls)
                self.assertEqual(evaluated['verdict']=='pass',good,evaluated)
                if field!='actor': # shadow keeps its existing non-driver policy, separate from principal registry
                    self.assertEqual(bool(ship.human_go(altered,sha,run_folder=s.run_dir)),good)
                self.assertEqual(authorization._has_human_signoff(s.run_dir),good)
        (s.run_dir/'run.jsonl').write_bytes(original)
        s.assert_production_untouched()

    def test_every_producer_binding_marker_refuses_incomplete_answers_without_legacy_fallback(self):
        s=self.studio(primary=FIRE)
        result=self.resume(s)
        self.assertEqual(result.returncode,0,result.stderr)
        rows=s.rows(); answer=self.answer(s); sha=answer['data']['candidate_sha256']
        engine=load('marker_reader_engine',s.root/'vault/tools/9e7003b1.py')
        ship=load('marker_reader_ship',ROOT/'vault/tools/tropo-ship.py')
        decls=engine.get_step_declarations(rows)
        # Derive the table from what the actual producer emitted, not from the discriminator.
        legacy_keys={'verdict','step','signed_by','signer_principal_uid','notes'}
        markers=sorted(set(answer['data'])-legacy_keys)
        self.assertIn('candidate_sha256',markers)
        for marker in ['legacy']+markers:
            with self.subTest(marker=marker):
                altered=copy.deepcopy(rows)
                signed=next(r for r in reversed(altered) if r.get('event')=='human_signoff')
                original=copy.deepcopy(signed['data'])
                signed['data']={k:v for k,v in original.items() if k in legacy_keys}
                if marker!='legacy':
                    signed['data'][marker]='b'*64 if marker=='candidate_sha256' else original[marker]
                (s.run_dir/'run.jsonl').write_text('\n'.join(json.dumps(r) for r in altered)+'\n')
                good=marker=='legacy'
                self.assertEqual(targets.is_new_format(signed),not good)
                self.assertEqual(engine._step_has_pending_human_criterion(FIRE,decls[FIRE],altered),not good)
                verdict=engine.evaluate_criterion(decls[FIRE]['exit_criteria'][0],{}, {},run_events=altered,
                                                   owning_step=FIRE,criterion_index=0,declarations=decls)
                self.assertEqual(verdict['verdict']=='pass',good,verdict)
                self.assertEqual(bool(ship.human_go(altered,sha,run_folder=s.run_dir)),good)
                self.assertEqual(authorization._has_human_signoff(s.run_dir),good)
        s.assert_production_untouched()

    def test_settled_compatibility_cannot_authorize_a_new_or_foreign_candidate(self):
        source=ROOT/'vault/pipeline-runs/release-pipeline-f015af4a6a0a-2026-09-05'
        import tempfile
        with tempfile.TemporaryDirectory(prefix='settled-signoff-') as temp:
            folder=Path(temp)/'run';shutil.copytree(source,folder)
            journal=folder/'run.jsonl';original=journal.read_bytes()
            rows=[json.loads(line) for line in original.decode().splitlines() if line.strip()]
            self.assertTrue(authorization._has_human_signoff(folder,'f015637f34b1'))
            for label in ('foreign-close','new-candidate','invalidated','reopened-fire'):
                with self.subTest(label=label):
                    altered=copy.deepcopy(rows)
                    if label=='foreign-close':
                        for r in altered:
                            if (r.get('event') or r.get('type'))=='tropo.release.closed':
                                r['data']['release_pipeline_run_uid']='deadbeef'
                    elif label=='reopened-fire':
                        altered.append({'event':'step_reopened','step':FIRE,'data':{}})
                    else:
                        active=release_package.active_candidate(altered,'f015af4a6a0a')
                        altered.append({'event':'tropo.release.candidate_invalidated','data':{
                            'release_pipeline_run_uid':'f015af4a6a0a','candidate_sha256':active['candidate_sha256']}})
                        if label=='new-candidate':
                            altered.append({'event':'tropo.release.candidate_built','data':dict(active,candidate_sha256='b'*64)})
                    journal.write_text('\n'.join(json.dumps(r) for r in altered)+'\n')
                    self.assertFalse(authorization._has_human_signoff(folder,'f015637f34b1'))
            journal.write_bytes(original)
            self.assertEqual(journal.read_bytes(),original)


if __name__=='__main__': unittest.main()
