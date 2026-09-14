"""Actual opt-in roadmap CLI/source/index slice (graph AC2)."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch
import yaml

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS), str(TESTS.parent)]
from test_roadmap_grooming import GroomingCase, groomer
from lib import roadmap as R
from lib import work_graph


class ExplicitContext(GroomingCase):
    def setUp(self):
        super().setUp()
        self.minter = groomer._load_tool('tropo-mint-id.py', '_graph_groomer_minter')
        self.home, self.home_path = self.record('project', title='Real work home', member_of=[])
        self.dep, self.dep_path = self.record('task', title='Prerequisite', status='done')

    def record(self, kind, **fields):
        uid = self.minter.mint(studio_root=self.root)[0]
        fm = {'uid': uid, 'type': kind, 'title': 'Fixture', 'status': 'active',
              'state': 'active', 'extraction_scope': 'argo-reference', **fields}
        path = self.files / f'context-fixture-{uid}.md'
        raw = '---\n' + yaml.safe_dump(fm, sort_keys=False) + '---\n\n# Body\n\nKeep body exactly.\n'
        path.write_text(raw)
        return uid, path

    def source(self, uid):
        return R._split_frontmatter(R.resolve_record(uid, self.root).read_text())

    def indexed_edges(self, uid):
        with sqlite3.connect(self.root / 'vault/00-index.sqlite') as conn:
            return set(conn.execute('SELECT rel,dst_uid FROM edges WHERE src_uid=?', (uid,)))

    def snapshots(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*')
                if p.is_file() and (p.is_relative_to(self.files) or p.name.startswith('00-index'))}

    def create(self, *flags):
        code, output = self.run_cli('add', 'Context task', '--release', '1.0', *flags)
        self.assertEqual(0, code, output)
        roadmap = self.roadmap()
        self.assertEqual(1, len(roadmap.rows), output)
        return roadmap.rows[0].record, output

    def test_actual_new_add_writes_home_dependency_and_index(self):
        uid, output = self.create('--home', self.home, '--depends-on', self.dep)
        fm = self.source(uid)
        self.assertEqual([self.home], fm['member_of'], output)
        relation = fm['relationships'][-1]
        self.assertEqual({'rel': 'depends_on', 'to': self.dep,
                         'written_by': groomer.ROADMAP_PRODUCER_UID,
                         'basis': 'tropo-roadmap --depends-on'}, relation)
        self.assertIn(('member_of', self.home), self.indexed_edges(uid))
        self.assertIn(('depends_on', self.dep), self.indexed_edges(uid))
        self.assertNotEqual('blocked', fm['status'])
        self.assertEqual('done', self.source(self.dep)['status'])
        self.assertIn('Explicit work context applied', output)

    def test_default_birth_and_row_set_preserve_r1_membership_status(self):
        uid, output = self.create()
        before = self.source(uid)
        parent = self.source(before['member_of'][0])
        owner = self.source(parent['owner'])
        self.assertEqual(owner['inbox_project'], before['member_of'][0])
        self.assertNotIn('relationships', before)
        self.run_cli('set', uid, '--release', '2.0')
        after = self.source(uid)
        self.assertEqual(before['member_of'], after['member_of'])
        self.assertEqual(before['status'], after['status'])
        self.assertNotIn('relationships', after)

    def test_context_edit_preserves_existing_body_bytes(self):
        uid, _ = self.create()
        path = R.resolve_record(uid, self.root)
        prefix = path.read_bytes().split(b'\n---\n', 1)[0] + b'\n---\n'
        body = b'\n# User body\r\nKeep these bytes exactly.\r\n'
        path.write_bytes(prefix + body)
        code, output = self.run_cli('set', uid, '--home', self.home)
        self.assertEqual(0, code, output)
        self.assertEqual(body, path.read_bytes().split(b'\n---\n', 1)[1])

    def test_set_preserves_other_parents_comments_body_and_author_edges(self):
        uid, _ = self.create()
        other, _ = self.record('project', member_of=[])
        path = R.resolve_record(uid, self.root)
        text = path.read_text()
        fm = self.source(uid)
        text = groomer._context_patch_text(text, fm, {**fm, 'member_of': fm['member_of'] + [other]})
        text = text.replace('member_of:', '# membership rationale\nmember_of:', 1)
        # Preserve an already authored dependency in its legacy spelling.
        text = text.replace('\n---\n', '\nrelationships:\n  - {rel: depends-on, to: '+self.dep+', basis: author-choice} # keep edge comment\n# unrelated trailing comment\n---\n', 1)
        path.write_text(text)
        body = text.split('\n---\n', 1)[1]
        code, output = self.run_cli('set', uid, '--home', self.home, '--depends-on', self.dep)
        self.assertEqual(0, code, output)
        after = path.read_text()
        result = self.source(uid)
        self.assertEqual([self.home, other], result['member_of'], output)
        self.assertEqual(1, len(result['relationships']))
        self.assertIn('basis: author-choice} # keep edge comment', after)
        self.assertIn('# membership rationale', after)
        self.assertIn('# unrelated trailing comment', after)
        self.assertEqual(body, after.split('\n---\n', 1)[1])
        before_retry = self.snapshots()
        self.run_cli('set', uid, '--home', self.home, '--depends-on', self.dep)
        self.assertEqual(before_retry, self.snapshots())

    def test_append_preserves_block_and_flow_relationships(self):
        for existing in ('relationships:\n  - {rel: refs, to: '+self.home+'} # authored\n',
                         'relationships: [{rel: refs, to: '+self.home+'}] # authored\n'):
            with self.subTest(existing=existing):
                uid, path = self.record('task')
                text = path.read_text().replace('\n---\n', '\n'+existing+'---\n', 1)
                path.write_text(text)
                code, output = self.run_cli('add', uid, '--release', '1.0', '--depends-on', self.dep)
                self.assertEqual(0, code, output)
                self.assertEqual(2, len(self.source(uid)['relationships']), output)
                self.assertIn('# authored', path.read_text())
                self.assertIn(('depends_on', self.dep), self.indexed_edges(uid))

    def test_protected_semantic_request_is_all_or_none_row_only_still_works(self):
        uid, path = self.record('dev-spec', status='locked')
        self.create()
        before = self.snapshots()
        code, output = self.run_cli('add', uid, '--release', '2.0', '--home', self.home)
        self.assertEqual(0, code)
        self.assertIn('protected', output)
        self.assertIn('not applied', output)
        self.assertEqual(before, self.snapshots())
        code, output = self.run_cli('add', uid, '--release', '2.0')
        self.assertEqual(0, code, output)
        self.assertIn(uid, [r.record for r in self.roadmap().rows])
        self.assertEqual(before[str(path.relative_to(self.root))], path.read_bytes())

    def test_invalid_home_and_dependency_refuse_without_source_or_index_write(self):
        uid, _ = self.create()
        archived, _ = self.record('project', state='archived')
        hub, _ = self.record('subsystem-hub')
        mounted, _ = self.record('project', mount_uid=self.home)
        for flags in (('--home', archived), ('--home', hub), ('--home', mounted),
                      ('--home', uid), ('--home', 'not-a-uid'),
                      ('--depends-on', uid), ('--depends-on', hub), ('--depends-on', 'missing')):
            with self.subTest(flags=flags):
                before = self.snapshots()
                code, output = self.run_cli('set', uid, '--release', '9.0', *flags)
                self.assertEqual(0, code, output)
                self.assertIn('not applied', output)
                self.assertEqual(before, self.snapshots())

    def test_cycle_and_unavailable_dependency_closure_are_distinct(self):
        uid, _ = self.create()
        for target, expected in ((uid, 'cycle'), ('not-a-source', 'unavailable')):
            text = self.dep_path.read_text()
            text = text.replace('\n---\n', '\nrelationships:\n  - {rel: depends_on, to: '+target+'}\n---\n', 1)
            original = self.dep_path.read_bytes()
            self.dep_path.write_text(text)
            before = self.snapshots()
            code, output = self.run_cli('set', uid, '--depends-on', self.dep)
            self.assertEqual(0, code, output)
            self.assertIn(expected, output)
            self.assertEqual(before, self.snapshots())
            self.dep_path.write_bytes(original)
        self.run_cli('set', uid, '--depends-on', self.dep)
        self.assertIn(('depends_on', self.dep), self.indexed_edges(uid))

    def test_transaction_failure_rolls_back_all_requested_sources_and_index(self):
        uid, _ = self.create()
        before = self.snapshots()
        original_load = groomer._load_tool
        def load(filename, alias):
            module = original_load(filename, alias)
            if filename == 'tropo-rebuild-index.py':
                original = module.freshen_many
                def fail(*args, **kwargs):
                    def broken_verify():
                        raise RuntimeError('injected post-write failure')
                    kwargs['post_write_verify'] = broken_verify
                    return original(*args, **kwargs)
                module.freshen_many = fail
            return module
        with patch.object(groomer, '_load_tool', side_effect=load), self.assertRaises(RuntimeError):
            self.run_cli('set', uid, '--release', '2.0', '--home', self.home, '--depends-on', self.dep)
        self.assertEqual(before, self.snapshots())
        self.run_cli('set', uid, '--release', '2.0', '--home', self.home, '--depends-on', self.dep)
        self.assertIn(('member_of', self.home), self.indexed_edges(uid))
        self.assertIn(('depends_on', self.dep), self.indexed_edges(uid))

    def test_pipeline_home_membership_cycle_and_unreadable_targets(self):
        uid, _ = self.create()
        pipeline, path = self.record('pipeline', member_of=[])
        self.run_cli('set', uid, '--home', pipeline)
        self.assertIn(pipeline, self.source(uid)['member_of'])
        cyclic, cyclic_path = self.record('project', member_of=[uid])
        before = self.snapshots()
        _, output = self.run_cli('set', uid, '--home', cyclic)
        self.assertIn('membership cycle', output)
        self.assertEqual(before, self.snapshots())
        self.dep_path.chmod(0)
        try:
            _, output = self.run_cli('set', uid, '--depends-on', self.dep)
            self.assertIn('unavailable', output)
        finally:
            self.dep_path.chmod(0o644)
        self.assertEqual(before, self.snapshots())

    def test_invalid_first_add_writes_no_task_roadmap_or_index(self):
        before = self.snapshots()
        code, output = self.run_cli('add', 'Invalid context birth', '--release', '1.0', '--home', self.dep)
        self.assertEqual(0, code, output)
        self.assertIn('not applied', output)
        self.assertEqual(before, self.snapshots())
        self.assertFalse(R.select_active_roadmap(self.root).has_roadmap)

    def test_first_add_transaction_failure_leaves_no_orphan_birth(self):
        before = self.snapshots()
        original_load = groomer._load_tool
        def load(filename, alias):
            module = original_load(filename, alias)
            if filename == 'tropo-rebuild-index.py':
                original = module.freshen_many
                def fail(*args, **kwargs):
                    def broken_verify():
                        raise RuntimeError('injected birth post-write failure')
                    kwargs['post_write_verify'] = broken_verify
                    return original(*args, **kwargs)
                module.freshen_many = fail
            return module
        with patch.object(groomer, '_load_tool', side_effect=load), self.assertRaises(RuntimeError):
            self.run_cli('add', 'Atomic new work', '--release', '1.0', '--home', self.home, '--depends-on', self.dep)
        self.assertEqual(before, self.snapshots())
        self.assertFalse(R.select_active_roadmap(self.root).has_roadmap)

    def test_subprocess_cli_and_no_new_bus_event(self):
        command = [sys.executable, '-B', str(TESTS.parent/'tropo-roadmap.py'), '--studio-root', str(self.root),
                   'add', 'Subprocess context', '--release', '1.0', '--home', self.home,
                   '--depends-on', self.dep, '--no-render']
        run = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(0, run.returncode, run.stdout+run.stderr)
        uid = self.roadmap().rows[0].record
        self.assertEqual([self.home], self.source(uid)['member_of'])
        self.assertIn(('depends_on', self.dep), self.indexed_edges(uid))
        self.assertEqual([], list((self.root/'vault/events').rglob('*.jsonl')))


class LockLinks(GroomingCase):
    """Actual native lock/source/index path; later runtime graph gates are not claimed."""
    def setUp(self):
        super().setUp()
        import os, shutil
        from lib import ignition
        self.ignition = ignition
        self.minter = groomer._load_tool('tropo-mint-id.py', '_graph_lock_minter')
        self.pipeline = 'cd1fcd25'
        self.step = '0c6518ef'
        self.write(self.pipeline, type='pipeline', status='active', version='2.0.0', children=[self.step])
        self.write(self.step, type='pipeline', subtype='workflow-node', status='active', exit_criteria=['human: Confirm snapshot'])
        self.brief, _ = self.record('design-brief')
        self.task, _ = self.record('task')
        self.spec, self.spec_path = self.record('dev-spec', status='draft',
            acceptance_criteria=[{'id':'AC1','behavior':'the explicit chain is source-bound'}],
            committed_substrate=[{'target':'vault/tools/lib/work_graph.py','change_class':'AMENDED'}])
        baseline = os.environ.get('GRAPH_LOCK_SOURCE_ROOT')
        if baseline:
            for name in ('tropo-lock-dev-spec.py', 'lib/ignition.py', 'lib/work_graph.py'):
                shutil.copy2(Path(baseline)/'vault/tools'/name, self.root/'vault/tools'/name)

    def write(self, uid, **fm):
        path = self.files/f'{uid}.md'
        path.write_text('---\n'+yaml.safe_dump(dict(uid=uid,title='Native lock fixture',state='active',**fm),sort_keys=False)+'---\n\n# Exact body\nKeep this prose.\n')
        return path

    def record(self, kind, **fm):
        uid = self.minter.mint(studio_root=self.root)[0]
        return uid, self.write(uid,type=kind,status=fm.pop('status','active'),**fm)

    def patch_spec(self, **fields):
        fm = self.fm(self.spec)
        fm.update(fields)
        return self.write(self.spec,**{k:v for k,v in fm.items() if k not in ('uid','title','state')})

    def fm(self, uid):
        return yaml.safe_load((self.files/f'{uid}.md').read_text().split('---',2)[1])

    def sources(self):
        return {str(p.relative_to(self.root)):p.read_bytes() for p in self.files.glob('*.md')}

    def lock(self, *args, fault=None):
        import os
        command=[sys.executable,'-B',str(self.root/'vault/tools/tropo-lock-dev-spec.py'),
                 '--dev-spec-uid',self.spec,'--locked-by','fixture-founder',*args]
        if os.environ.get('GRAPH_LOCK_DISABLE_LINKS') and fault is None:
            fault = "original=m._plan_lock_graph;m._plan_lock_graph=lambda path,*a:(path.read_text(),*original(path,*a)[1:])"
        if fault:
            loader = ("import importlib.util,sys;from pathlib import Path;"
                + f"sys.path.insert(0,{str(self.root/'vault/tools')!r});"
                + f"s=importlib.util.spec_from_file_location('lockdev',{str(self.root/'vault/tools/tropo-lock-dev-spec.py')!r});"
                + "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
                + fault + ";sys.exit(m.main())")
            command=[sys.executable,'-B','-c',loader,*command[3:]]
        return subprocess.run(command,cwd=self.root,capture_output=True,text=True,
                              env={k:v for k,v in os.environ.items() if not k.startswith('GIT_')})

    def locked_identity(self):
        activation=self.fm(self.spec)['dev_spec_activation_uid']
        runs=[self.fm(p.stem) for p in self.files.glob('*.md') if self.fm(p.stem).get('type')=='pipeline-run']
        self.assertEqual(len(runs),1)
        return activation,runs[0]['activation_root_uid'],runs[0]['uid']

    def repair_surfaces(self):
        paths=list(self.files.glob('*.md'))
        paths.extend((self.root/'vault').glob('00-*'))
        paths.extend((self.root/'vault/pipeline-runs').rglob('*'))
        paths.extend((self.root/'.tropo-studio/lock-transactions').rglob('*'))
        return {str(path.relative_to(self.root)):path.read_bytes() for path in paths if path.is_file()}

    def edit_source(self, source_uid, **updates):
        path=self.files/f'{source_uid}.md'
        text=path.read_text()
        fm=yaml.safe_load(text.split('---',2)[1])
        fm.update(updates)
        path.write_text('---\n'+yaml.safe_dump(fm,sort_keys=False)+'---'+text.split('---',2)[2])

    def test_repair_refuses_each_contradictory_immutable_binding_without_writes(self):
        self.patch_spec(references_cycle_brief=self.brief)
        locked=self.lock();self.assertEqual(locked.returncode,0,locked.stderr)
        activation,root,run=self.locked_identity()
        cases=[
            (activation,'pipeline_run_uid',self.task),
            (activation,'dev_spec_uid',self.task),
            (activation,'activation_root_project',self.task),
            (activation,'pipeline',self.task),
            (activation,'pipeline_uid',self.task),
            (activation,'agent_root',self.task),
            (activation,'activation_class','other'),
            (activation,'agent_class','other'),
            (activation,'type','project'),
            (activation,'member_of',[self.task]),
            (root,'uid',self.task),
            (root,'type','activation'),
            (root,'activated_by_pipeline',self.task),
            (root,'member_of',[self.task]),
            (root,'dev_spec_uid',self.task),
            (run,'pipeline_version','99.0'),
            (run,'type','task'),
            (run,'substrate_authored_by',self.task),
            (run,'acceptance_criteria_sha256','0'*64),
            (run,'committed_substrate_sha256','0'*64),
        ]
        for uid,field,value in cases:
            with self.subTest(uid=uid,field=field):
                path=self.files/f'{uid}.md';original=path.read_bytes()
                try:
                    self.edit_source(uid,**{field:value})
                    before=self.repair_surfaces()
                    repaired=self.lock('--repair-index')
                    self.assertEqual(repaired.returncode,1,repaired.stdout+repaired.stderr)
                    self.assertIn(field,repaired.stdout+repaired.stderr)
                    self.assertEqual(self.repair_surfaces(),before)
                finally:
                    path.write_bytes(original)
        restored=self.lock('--repair-index')
        self.assertEqual(restored.returncode,0,restored.stdout+restored.stderr)
        self.assertEqual(self.locked_identity(),(activation,root,run))

    def test_repair_refuses_changed_spec_components_and_snapshot_without_writes(self):
        self.patch_spec(references_cycle_brief=self.brief)
        self.assertEqual(self.lock().returncode,0)
        _,_,run=self.locked_identity()
        for field,value in (('acceptance_criteria',[{'id':'AC1','behavior':'different contract'}]),
                            ('committed_substrate',[{'target':'other.py','change_class':'NEW'}])):
            with self.subTest(field=field):
                original=self.spec_path.read_bytes()
                try:
                    self.edit_source(self.spec,**{field:value})
                    before=self.repair_surfaces()
                    result=self.lock('--repair-index')
                    self.assertEqual(result.returncode,1,result.stdout+result.stderr)
                    self.assertIn(field,result.stdout+result.stderr)
                    self.assertEqual(before,self.repair_surfaces())
                finally:
                    self.spec_path.write_bytes(original)
        path=self.root/self.fm(run)['run_folder']/'declaration-snapshot.json'
        original=path.read_bytes()
        try:
            value=json.loads(original);value['acceptance_criteria_sha256']='0'*64
            path.write_text(json.dumps(value))
            before=self.repair_surfaces();result=self.lock('--repair-index')
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            self.assertIn('snapshot',result.stdout+result.stderr)
            self.assertEqual(before,self.repair_surfaces())
        finally:
            path.write_bytes(original)

    def test_repair_allows_completed_lifecycle_editorial_changes_and_additional_parents(self):
        home,_=self.record('project')
        self.patch_spec(references_cycle_brief=self.brief)
        self.assertEqual(self.lock().returncode,0)
        activation,root,run=self.locked_identity()
        for uid in (self.spec,activation,root,run):
            self.edit_source(uid,status='done',state='archived',title='Later editorial title',
                             owner='later-owner',modified='2027-01-01',final_commit='f'*40)
            path=self.files/f'{uid}.md'
            path.write_bytes(path.read_bytes()+b'\nLater lifecycle note.\n')
        self.edit_source(root,member_of=[self.pipeline,home])
        self.edit_source(activation,member_of=[root,home])
        before=self.sources()
        result=self.lock('--repair-index')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(self.sources(),before)
        self.assertEqual(self.locked_identity(),(activation,root,run))
        self.assertTrue({('member_of',self.pipeline),('member_of',home)} <= self.edges(root))

    def test_repair_of_reused_legacy_identity_does_not_invent_unwritten_fields(self):
        activation,_=self.record('activation',dev_spec_uid=self.spec)
        root,rp=self.record('project',activation_uid=activation)
        self.write(activation,type='activation',status='active',dev_spec_uid=self.spec,
                   activation_root_project=root)
        self.patch_spec(references_cycle_brief=self.brief)
        locked=self.lock();self.assertEqual(locked.returncode,0,locked.stderr)
        identities=self.locked_identity();before=self.sources()
        repaired=self.lock('--repair-index')
        self.assertEqual(repaired.returncode,0,repaired.stdout+repaired.stderr)
        self.assertEqual(self.sources(),before)
        self.assertEqual(self.locked_identity(),identities)
        self.assertNotIn('activated_by_pipeline',self.fm(root))
        self.assertNotIn('pipeline_run_uid',self.fm(activation))

    def edges(self, uid):
        with sqlite3.connect(self.root/'vault/00-index.sqlite') as conn:
            return set(conn.execute('SELECT rel,dst_uid FROM edges WHERE src_uid=?',(uid,)))

    def test_explicit_links_root_parent_and_original_component_digests_reach_index(self):
        # Recognized local intake, exactly as the accepted groomer authors it.
        task,_=self.run_cli('add','Intake discovery','--release','1.0')
        rm=self.roadmap(); inbox=self.fm(rm.rows[0].record)['member_of'][0]
        self.patch_spec(implementation_brief_uids=[self.brief,self.task], member_of=[inbox])
        before=self.spec_path.read_text(); digests=self.ignition.spec_component_digests(before)
        result=self.lock()
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        self.assertIn('index-refreshed',result.stdout)
        activation,root,run=self.locked_identity()
        self.assertEqual(self.fm(self.spec)['member_of'],[self.pipeline])
        self.assertEqual(self.fm(root)['member_of'],[self.pipeline])
        self.assertEqual(self.ignition.spec_component_digests(self.spec_path.read_text()),digests)
        for key in ('acceptance_criteria_sha256','committed_substrate_sha256'):
            self.assertEqual(self.fm(run)[key],digests[key])
        self.assertTrue({('implements',self.brief),('implements',self.task)} <= self.edges(self.spec))
        self.assertIn(('member_of',self.pipeline),self.edges(root))
        with sqlite3.connect(self.root/'vault/00-index.sqlite') as conn:
            self.assertTrue(conn.execute('SELECT uid FROM entries WHERE uid=?',(self.brief,)).fetchone())
        self.assertEqual(before.split('---',2)[2],self.spec_path.read_text().split('---',2)[2])
        self.assertTrue(all(e['written_by']=='aeb2df3d' for e in self.fm(self.spec)['relationships']))

    def test_scalar_intake_membership_moves_without_changing_source_body(self):
        self.run_cli('add','Find intake','--release','1.0')
        inbox=self.fm(self.roadmap().rows[0].record)['member_of'][0]
        self.patch_spec(member_of=inbox,references_cycle_brief=self.brief)
        before=self.spec_path.read_text().split('---',2)[2]
        result=self.lock();self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.fm(self.spec)['member_of'],[self.pipeline])
        self.assertEqual(before,self.spec_path.read_text().split('---',2)[2])

    def test_default_brief_and_preserved_authored_edge_no_generic_ref_inference(self):
        self.patch_spec(references_cycle_brief=self.brief,refs=[self.task],
            relationships=[{'rel':'implements','to':self.brief,'basis':'authored','written_by':'existing'}])
        result=self.lock();self.assertEqual(result.returncode,0,result.stderr)
        edges=self.fm(self.spec)['relationships'];self.assertEqual(len(edges),1)
        self.assertEqual(edges[0]['basis'],'authored')
        self.assertNotIn(('implements',self.task),self.edges(self.spec))

    def test_absent_intent_and_explicit_empty_remain_legal_under_legacy_contract(self):
        self.patch_spec(implementation_brief_uids=[],refs=[self.brief])
        result=self.lock();self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotIn('relationships',self.fm(self.spec))
        self.assertNotIn(('implements',self.brief),self.edges(self.spec))

    def test_conflicting_authored_or_tool_edges_refuse_all_source_writes(self):
        for by in ('author','aeb2df3d'):
            for intent in ([],[self.brief]):
                self.patch_spec(implementation_brief_uids=intent,relationships=[{'rel':'implements','to':self.task,'written_by':by}])
                before=self.sources();result=self.lock()
                self.assertNotEqual(result.returncode,0,result.stdout)
                self.assertIn('conflicts with existing implements',result.stderr)
                self.assertEqual(self.sources(),before)

    def test_invalid_targets_refuse_before_any_cycle_is_minted(self):
        wrong,_=self.record('note')
        mounted,_=self.record('design-brief',mount_uid=self.task)
        missing=self.minter.mint(studio_root=self.root)[0]
        for target in ('not-a-uid',missing,wrong,mounted,self.spec):
            self.patch_spec(implementation_brief_uids=[target])
            before=self.sources();result=self.lock()
            self.assertNotEqual(result.returncode,0,result.stdout)
            self.assertEqual(self.sources(),before)

    def test_work_chain_gate_only_when_declared_and_requires_primary_and_nonempty(self):
        self.write(self.step,type='pipeline',status='active',exit_criteria=['graph: work-chain/1 activation'])
        self.patch_spec(implementation_brief_uids=[self.task])
        before=self.sources();result=self.lock()
        self.assertIn('primary design-brief',result.stderr);self.assertEqual(before,self.sources())
        self.patch_spec(references_cycle_brief=self.brief,implementation_brief_uids=[])
        before=self.sources();result=self.lock()
        self.assertIn('empty implementation chain',result.stderr);self.assertEqual(before,self.sources())
        self.patch_spec(implementation_brief_uids=[self.brief])
        result=self.lock();self.assertEqual(result.returncode,0,result.stderr)

    def test_specific_existing_parents_and_reused_root_bytes_are_preserved(self):
        home,_=self.record('project')
        activation,ap=self.record('activation',dev_spec_uid=self.spec)
        root,rp=self.record('project',activation_uid=activation)
        self.write(activation,type='activation',status='active',dev_spec_uid=self.spec,activation_root_project=root)
        original=rp.read_bytes()
        self.patch_spec(member_of=[home],references_cycle_brief=self.brief)
        result=self.lock();self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.fm(self.spec)['member_of'],[home]);self.assertEqual(rp.read_bytes(),original)
        self.assertEqual(self.locked_identity()[:2],(activation,root))

    def test_projection_failure_commits_source_and_retry_repairs_without_second_identity(self):
        self.patch_spec(references_cycle_brief=self.brief)
        result=self.lock(fault="m._refresh_lock_projection=lambda *a:(False,'injected projection failure')")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('source-committed/index-stale',result.stdout)
        identities=self.locked_identity();before=self.sources()
        ordinary=self.lock();self.assertNotEqual(ordinary.returncode,0)
        repaired=self.lock('--repair-index');self.assertEqual(repaired.returncode,0,repaired.stderr)
        self.assertEqual(identities,self.locked_identity());self.assertEqual(before,self.sources())
        self.assertIn(('implements',self.brief),self.edges(self.spec))
        self.assertEqual(self.lock('--repair-index').returncode,0)

    def test_crash_after_source_commit_then_repair_never_mints_a_second_run(self):
        self.patch_spec(references_cycle_brief=self.brief)
        result=self.lock(fault="m._refresh_lock_projection=lambda *a:(_ for _ in ()).throw(SystemExit(86))")
        self.assertEqual(result.returncode,86,result.stderr)
        identities=self.locked_identity();before=self.sources()
        repaired=self.lock('--repair-index');self.assertEqual(repaired.returncode,0,repaired.stderr)
        self.assertEqual(before,self.sources());self.assertEqual(identities,self.locked_identity())
        self.assertIn(('implements',self.brief),self.edges(self.spec))

    def test_repair_refuses_changed_identity_and_draft_without_transaction(self):
        self.assertNotEqual(self.lock('--repair-index').returncode,0)
        self.patch_spec(references_cycle_brief=self.brief)
        self.assertEqual(self.lock().returncode,0)
        self.patch_spec(dev_spec_activation_uid=self.task)
        before=self.sources();result=self.lock('--repair-index')
        self.assertNotEqual(result.returncode,0);self.assertEqual(before,self.sources())

    def test_known_existing_run_or_other_pipeline_is_not_replaced(self):
        activation,_=self.record('activation',dev_spec_uid=self.spec,pipeline_run_uid=self.task)
        before=self.sources();result=self.lock()
        self.assertNotEqual(result.returncode,0);self.assertIn('second run',result.stderr)
        self.assertEqual(before,self.sources())
        self.write(activation,type='activation',status='active',dev_spec_uid=self.spec,pipeline=self.task)
        before=self.sources();result=self.lock()
        self.assertNotEqual(result.returncode,0);self.assertIn('another pipeline',result.stderr)
        self.assertEqual(before,self.sources())

    def test_requested_pipeline_is_the_rendered_home_and_snapshot_identity(self):
        other,_=self.record('pipeline',version='7.0.0',children=[self.step])
        self.patch_spec(references_cycle_brief=self.brief)
        result=self.lock('--pipeline-uid',other);self.assertEqual(result.returncode,0,result.stderr)
        _,root,run=self.locked_identity()
        self.assertEqual(self.fm(root)['member_of'],[other]);self.assertEqual(self.fm(run)['pipeline'],other)



if __name__ == '__main__':
    unittest.main()
