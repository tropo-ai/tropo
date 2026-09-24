"""Actual opt-in roadmap CLI/source/index slice (graph AC2)."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch
import yaml

TESTS = Path(__file__).resolve().parent
#: This Studio's root — tests/ -> tools/ -> vault/ -> root. RuntimeHarness copies
#: real substrate from here into each throwaway Studio.
ROOT_STUDIO = TESTS.parent.parent.parent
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


class LockCase(GroomingCase):
    """Fixture only: a scratch Studio that can drive the REAL native lock.

    Split out of LockLinks so RuntimeHarness can reuse the fixture WITHOUT inheriting
    AC3's test methods. Before the split, running AC12's locked command executed 17 of
    AC3's tests as well, so an AC3 regression would have reported as an AC12 failure —
    one acceptance criterion's verdict silently standing in for another's.
    """
    def setUp(self):
        super().setUp()
        import os, shutil
        from lib import ignition
        self.ignition = ignition
        self.minter = groomer._load_tool('tropo-mint-id.py', '_graph_lock_minter')
        self.pipeline = 'cd1fcd25'
        # THE AUTO-RECEIPT FIXTURE STEP — a MINTED uid, not a production one.
        #
        # This was written as `0c6518ef`, a real dev-pipeline workflow node, while
        # declaring something that node does not declare. The real `0c6518ef` is
        # `verification_class: true` with a real verification_command; the fixture
        # declared no verification_class at all, and the producer's old default
        # silently made it vc:FALSE. So every test here has always exercised the
        # auto-receipt branch while appearing to test the production node, and it
        # read green throughout. It surfaced only when f015aee4cdd5 item 2 made the
        # one default True and AC12 went 6/6 -> 4/6.
        #
        # argus-a187 ruled shape 2 (f0153b719a32): both branches proven, each named
        # for what it covers, and no fixture under a production uid whose declaration
        # disagrees with the real record. This is the auto-receipt half — minted uid,
        # `verification_class: false` stated outright, nothing borrowed. The gated
        # half reads the real node's declaration at test time; see
        # LifecycleObligations.test_the_gated_public_sequence_*.
        #
        # Behaviour is byte-identical to before: `instrument_for_node` returns None
        # for both the old and the minted uid (`0c6518ef` is not in INSTRUMENT_NODES),
        # so the uid carried no behaviour — only a false impression.
        self.step = self.minter.mint(studio_root=self.root)[0]
        self.write(self.pipeline, type='pipeline', status='active', version='2.0.0', children=[self.step])
        self.write(self.step, type='pipeline', subtype='workflow-node', status='active',
                   verification_class=False, exit_criteria=['human: Confirm snapshot'])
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


class LockLinks(LockCase):
    """AC3 — actual native lock/source/index path; later runtime graph gates are not claimed."""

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



class RuntimeHarness(LockCase):
    """A REAL locked dev run, driven through the production runtime CLI.

    LockLinks proves the native lock. This adds the three things the runtime itself
    needs before it will run at all inside a throwaway Studio, each found by driving
    it and reading the refusal rather than by reading its source:

      1. `.tropo/scripts/` — the runtime hard-fails on import without `lib._identity`,
         resolved from `<root>/.tropo/scripts`, which the base fixture never creates.
      2. a git repository — terminal-verify binds evidence to one tested tree and
         refuses outright when `git rev-parse HEAD` fails.
      3. the run folder kept UNTRACKED — `tested_tree.read_tree_identity` reads
         `git status --porcelain --untracked-files=no`, so a tracked run journal the
         runtime then writes to makes the tree dirty and provenance unbindable. This
         mirrors the production state a careful agent reaches by committing before
         running a step.

    ⛔ The git init is guarded to a temp directory. A fixture that ran git in a shared
    checkout once flipped it bare for forty minutes (studio memory f0158f934b60);
    GIT_* is scrubbed from the environment of every git and runtime call here.

    ⚠️ KNOWN HAZARD, stated because it is easy to lose hours to. Each setUp copies
    `vault/tools/*.py`, `lib/` and `.tropo/scripts` FROM THE LIVE STUDIO. In this
    Studio the crew commits to one shared tree all day, so two tests in the same run
    can legitimately snapshot different tool bytes if a peer lands a commit between
    their setUps. One unreproducible result discrepancy was observed on 2026-09-19
    (one full run reported 5 failures / 1 skip where five subsequent runs — three
    isolated, two full — all reported 4 / 2). The mechanism above is a plausible
    explanation and was NOT proved; it is recorded so the next person suspects it
    early rather than hunting their own test first. If results ever disagree across
    runs, check `git log` for peer commits during the run before doubting the tests.
    """

    CONTRACT = {'skips_authorized_upfront': [], 'additional_steps_added': [],
                'trust_overrides': [], 'human_instructions': 'fixture',
                'supersedes_activation': None, 'supersession_reason': None}

    def setUp(self):
        super().setUp()
        import os, shutil, tempfile
        self.clean_env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        shutil.copytree(ROOT_STUDIO / '.tropo' / 'scripts', self.root / '.tropo' / 'scripts')

        root = str(self.root)
        assert '/var/folders/' in root or root.startswith(tempfile.gettempdir()), \
            f'refusing to git-init outside a temp dir: {root}'
        assert not (self.root / '.git').exists(), f'{root} is already a repository'
        self.git('init', '-q', '-b', 'main')
        (self.root / '.git' / 'info').mkdir(parents=True, exist_ok=True)
        # Journals the RUNTIME appends to while the sequence runs. They are not the
        # source under test, and leaving them tracked makes the tested tree go stale
        # mid-sequence: terminal-verify then refuses with "tracked files are modified
        # since <sha>, so the tested tree no longer exists", naming the journal. Each
        # of these was found by driving the sequence and reading the refusal.
        (self.root / '.git' / 'info' / 'exclude').write_text(
            'vault/pipeline-runs/\n'    # run journals
            'vault/events/\n'           # the event bus the runtime emits to
        )
        self.commit_tree()

    def git(self, *argv):
        return subprocess.run(['git', '-C', str(self.root), *argv],
                              env=self.clean_env, capture_output=True, text=True)

    def commit_tree(self):
        """Commit everything tracked and return HEAD. Run journals stay excluded."""
        self.git('add', '-A')
        self.git('-c', 'user.email=fixture@example.invalid', '-c', 'user.name=Fixture',
                 'commit', '-qm', 'fixture', '--allow-empty')
        return self.git('rev-parse', 'HEAD').stdout.strip()

    def runtime(self, activation_uid, *argv):
        """Invoke the runtime at its production entry point."""
        return subprocess.run(
            [sys.executable, '-B', str(self.root / 'vault/tools/9e7003b1.py'),
             '--activation-uid', activation_uid, *argv],
            cwd=self.root, capture_output=True, text=True, env=self.clean_env)

    def locked_run(self):
        """Lock for real, then bootstrap the run's contract. Returns (activation, run)."""
        result = self.lock()
        self.assertEqual(result.returncode, 0, result.stderr)
        activation, _root, run = self.locked_identity()
        contract = self.root / 'contract.yaml'
        contract.write_text(yaml.safe_dump(self.CONTRACT))
        boot = self.runtime(activation, 'bootstrap', '--contract-input', str(contract))
        self.assertEqual(boot.returncode, 0, boot.stderr)
        return activation, run

    def journal(self, run_uid):
        folder = next((self.root / 'vault' / 'pipeline-runs').glob(f'*{run_uid}*'))
        events = []
        for line in (folder / 'run.jsonl').read_text().splitlines():
            line = line.strip()
            if line:
                events.append(json.loads(line))
        return events

    def canonical_receipts(self, run_uid):
        """Count canonical close receipts, through the shared reader's own vocabulary."""
        from lib import close_receipt
        return [e for e in self.journal(run_uid)
                if (e.get('data') or {}).get('receipt_kind') == close_receipt.CANONICAL_RECEIPT_KIND
                or e.get('event') == close_receipt.CLOSE_EVENT]


class BootstrapPreservesWhatSomebodyWrote(RuntimeHarness):
    """f015f19b6aa0 (p1) — re-authoring a run record must never destroy its body.

    IT HAPPENED, IT WAS NOT PREDICTED. 2026-09-19T22:30Z: bootstrapping the graph
    contract's own run silently removed 67 lines from `f015ad3650a6` — the AC12
    projection answer, ~51 lines written forty minutes earlier at argus-a187's
    explicit direction, carrying the route table, the counts over 215 run
    journals and three instrument corrections. Nothing warned; the gesture
    printed the uid and exited 0. Recovered from git only because the record had
    been committed first.

    What makes it worse than a lost paragraph: the direction to write findings ON
    the run record and the consensus to BOOTSTRAP runs are both current crew
    practice, landed the same day. Following both, in that order, destroys the
    first with the second — and the next agent may not have written the content
    and may never know it is gone.

    THIS RUNS THE REAL GESTURE, which the finding's verification demands in those
    words: "proven by running the real gesture on a throwaway Studio and diffing
    the file, not by reading the writer."
    """

    PROSE = (
        "\n\n## A finding written by a human, which must survive a bootstrap\n\n"
        "Route table, 215 run journals, three instrument corrections. If this "
        "sentence is missing after a re-bootstrap, governed bytes were destroyed "
        "silently and exit 0 was reported.\n"
    )

    def run_record_path(self, run_uid):
        hits = sorted((self.root / 'vault' / 'files').glob(f'*{run_uid}*.md'))
        self.assertTrue(hits, f'no governed record for run {run_uid}')
        return hits[0]

    def load_runtime_module(self):
        """The runtime as a module, resolved against THIS fixture's Studio.

        Loaded from the fixture copy, not the live tree, so the helper under test
        is the same bytes the subprocess gestures above just ran.
        """
        import importlib.util
        path = self.root / 'vault' / 'tools' / '9e7003b1.py'
        spec = importlib.util.spec_from_file_location('_runtime_under_test', str(path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            spec.loader.exec_module(module)
        finally:
            os.chdir(cwd)
        return module

    def locked_run_with_prose(self):
        """Lock, write prose on the run record, and STOP — bootstrap is the subject.

        THE SEQUENCE MATTERS AND MY FIRST VERSION HAD IT WRONG. I wrote the prose
        after a full `locked_run()` and re-bootstrapped, which the runtime refuses
        outright ("already has events; a contract is not re-locked in place") — so
        the test proved a guard I was not testing and could never have reproduced
        the incident.

        The real order, which is what the runtime's own comment describes: the
        IGNITION LOCK authors the run's record before bootstrap ("authored this
        run's immutable identity before bootstrap"). Prose lands on that record.
        Then the FIRST bootstrap re-authors the body. No events exist yet, so no
        guard fires, and that is exactly why the incident was silent.
        """
        result = self.lock()
        self.assertEqual(result.returncode, 0, result.stderr)
        activation, _root, run = self.locked_identity()
        path = self.run_record_path(run)
        path.write_text(path.read_text(encoding='utf-8') + self.PROSE, encoding='utf-8')
        self.assertIn(self.PROSE, path.read_text(encoding='utf-8'))
        contract = self.root / 'contract.yaml'
        contract.write_text(yaml.safe_dump(self.CONTRACT))
        return activation, run, path, contract

    def test_the_first_bootstrap_leaves_a_hand_written_section_byte_identical(self):
        activation, _run, path, contract = self.locked_run_with_prose()

        boot = self.runtime(activation, 'bootstrap', '--contract-input', str(contract))
        self.assertEqual(boot.returncode, 0, boot.stderr)

        after = path.read_text(encoding='utf-8')
        if self.PROSE not in after:
            self.fail(
                "THE BOOTSTRAP DESTROYED GOVERNED BYTES. "
                f"{len(self.PROSE.encode('utf-8'))} bytes "
                f"({len(self.PROSE.splitlines())} lines) written on "
                f"{path.name} before the gesture are gone after it, and the "
                f"gesture exited 0. The lost text began: "
                f"{self.PROSE.strip().splitlines()[0]!r}. This is f015f19b6aa0 "
                f"reproduced — Deletion Discipline (0aefe71d) forbids it outright."
            )

    def test_the_discard_is_never_silent(self):
        """Warn-safe (`deb77758`): a gesture that would discard governed bytes says so.

        The record the ignition lock authors carries no preservation marker, so
        this is also the legacy path EVERY run record in the Studio is on today.
        """
        activation, _run, _path, contract = self.locked_run_with_prose()

        boot = self.runtime(activation, 'bootstrap', '--contract-input', str(contract))
        self.assertEqual(boot.returncode, 0, boot.stderr)
        self.assertIn('f015f19b6aa0', boot.stderr,
                      'the preservation happened silently — an agent who did not '
                      'write the prose has no way to know it was nearly lost')
        # argus-a190's ruling on item 1: the body is MACHINE-OWNED, so the warning
        # must not only say "I kept your bytes" — it must say where they belong.
        # A warn-safe gesture that names the problem and not the cure sends the
        # next agent to write prose in the same wrong place.
        self.assertIn('thread.md', boot.stderr,
                      'the warning does not name the cure — prose belongs in '
                      "<run>/thread.md, the capsule's own append-only home")

    def test_the_preserved_block_does_not_compound(self):
        """Once the marker exists, only what is BELOW it is carried forward.

        Asserted on the HELPER rather than by bootstrapping twice, because the
        runtime refuses a second bootstrap outright once the run has events —
        the guard I accidentally tested first. The compounding risk is real
        anyway: any later re-authoring site that calls this helper would grow
        the record by a full generated header each time, and a cure whose output
        compounds is its own defect.
        """
        activation, run, path, contract = self.locked_run_with_prose()
        self.assertEqual(
            self.runtime(activation, 'bootstrap', '--contract-input', str(contract)).returncode,
            0)
        once = path.read_text(encoding='utf-8')

        runtime = self.load_runtime_module()
        generated = "# regenerated\n\nbody\n"
        first, warns = runtime.body_preserving_rewrite(run, generated)
        self.assertEqual(warns, [], 'a marked record still warned about a discard')
        marker_count = first.count(runtime.PRESERVE_MARKER)
        self.assertEqual(marker_count, 1, 'the marker was duplicated')
        self.assertIn(self.PROSE.strip().splitlines()[2], first,
                      'the prose below the marker was not carried forward')
        self.assertNotIn('*v2.0-shape pipeline-run instance', first,
                         'the previous generated header was carried into the '
                         'preserved block — the record compounds on every rewrite')
        self.assertIn(runtime.PRESERVE_MARKER, once)


class RepairDerivesFromTheDeclaredTerminalVocabulary(RuntimeHarness):
    """f015dfd68fa7, argus-a190's ruling on the nine `done` RELEASE runs.

    The §384 repair bound to the DEV close receipt, so nine release runs sitting
    at `status: done` could not be carried: they carry no canonical dev-close.
    I reported that rather than forcing a value, and he checked their journals
    himself before ruling — all nine carry `tropo.release.closed`, which is
    REGISTERED TERMINAL in lib/terminal_events. So a release-aware repair derives
    from a receipt the run actually wrote, and nothing is forced.

    HIS CONSTRAINT, VERBATIM: "you add no list of event names anywhere, because a
    second list is the site that goes stale." The vocabulary here is `is_terminal`
    and `ENDED_WITHOUT_COMPLETING` and nothing else.
    """

    def runtime_module(self):
        import importlib.util
        path = self.root / 'vault' / 'tools' / '9e7003b1.py'
        spec = importlib.util.spec_from_file_location('_repair_runtime', str(path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            spec.loader.exec_module(module)
        finally:
            os.chdir(cwd)
        return module

    def journal_path(self, run_uid):
        folder = next((self.root / 'vault' / 'pipeline-runs').glob(f'*{run_uid}*'))
        return folder / 'run.jsonl'

    def append(self, run_uid, event):
        path = self.journal_path(run_uid)
        path.write_text(path.read_text(encoding='utf-8')
                        + json.dumps(event) + '\n', encoding='utf-8')

    def test_a_run_with_NO_terminal_event_stays_partial_and_untouched(self):
        """THE CONTROL, in the ruling's own words: "A run with none stays partial
        and untouched: that is the control, and it must fire on a seeded run with
        no terminal event."

        Without this, a repair that flipped everything it was pointed at would
        pass every other assertion in this class. The fixture's locked run has
        been bootstrapped and never closed, which is exactly that state.
        """
        activation, run = self.locked_run()
        runtime = self.runtime_module()
        before = self.run_record_bytes(run)

        result = runtime.repair_run_projection_from_receipt(activation, 'fixture-actor')
        self.assertTrue(result.get('partial'),
                        f'a run with no terminal event was repaired anyway: {result}')
        self.assertFalse(result.get('repaired'))
        self.assertEqual(self.run_record_bytes(run), before,
                         'the record changed on a run that should have been left alone')

    def test_activation_superseded_ALONE_never_yields_complete(self):
        """The module's own distinction, which the ruling made binding here.

        A superseded run is OVER — so "is this still running?" must count it —
        and it FINISHED NOTHING, so "did this complete?" must not. Reading one
        question's answer for the other is the family lib/terminal_events exists
        to stop, so the exclusion is asserted rather than assumed from the import.
        """
        activation, run = self.locked_run()
        self.append(run, {'event': 'activation_superseded', 'ts': '2026-01-01T00:00:00Z',
                          'data': {'supersession_reason': 'fixture'}})
        runtime = self.runtime_module()

        result = runtime.repair_run_projection_from_receipt(activation, 'fixture-actor')
        self.assertTrue(result.get('partial'),
                        f'activation_superseded alone produced a completion: {result}')

    def test_a_registered_terminal_event_repairs_and_is_CITED(self):
        """The positive half: derived from what the run actually wrote.

        The citation matters as much as the flip. A record that reads `complete`
        with no provenance is indistinguishable from one a hand edited, which is
        the thing §384 forbids.
        """
        activation, run = self.locked_run()
        self.append(run, {'event': 'tropo.release.closed', 'ts': '2026-08-16T12:19:37Z',
                          'span_id': 'fixturespan01', 'actor': 'fixture-actor'})
        runtime = self.runtime_module()

        result = runtime.repair_run_projection_from_receipt(activation, 'fixture-actor')
        self.assertTrue(result.get('repaired'), f'a registered terminal event did not repair: {result}')
        text = self.run_record_bytes(run).decode('utf-8')
        self.assertIn('status: complete', text)
        self.assertIn('tropo.release.closed', text,
                      'the record does not cite the event it was derived from')
        self.assertIn('fixturespan01', text,
                      'the citation does not carry the span_id — these events have '
                      'no `id`, so the span is what identifies them')

    def run_record_bytes(self, run_uid) -> bytes:
        hits = sorted((self.root / 'vault' / 'files').glob(f'*{run_uid}*.md'))
        self.assertTrue(hits, f'no governed record for run {run_uid}')
        return hits[0].read_bytes()


class StatusVocabularyIsGuardedAtTheWrite(RuntimeHarness):
    """f015dfd68fa7 item 3, ruled by argus-a190: fix the outlier AT THE WRITER.

    Measured: 9 pipeline-runs read `status: done` against a capsule that declares
    active / paused / complete / cancelled.

    THE CENSUS FOR THE LITERAL WRITER CAME BACK EMPTY. Every tool and lib was
    searched for an assignment of `done` to a status; the three hits write a
    dev-spec, an activation ROOT PROJECT (correct for a project) and the loop
    watchdog's `run.state.json`. Both writers that set a pipeline-run's status
    write `complete`. The offending writer is already gone.

    WHICH IS THE ARGUMENT FOR GUARDING THE CHOKEPOINT RATHER THAN A CALL SITE.
    "I could not find the writer" and "there is no writer" are the same grep
    output. `write_vault_entry` is the one path every runtime write takes, so a
    writer I never found — or one added next year — is named the first time it
    writes, without anybody having to remember this finding.
    """

    CAPSULE = 'tropo-pipeline-run.capsule.md'

    def setUp(self):
        super().setUp()
        # The guard reads the enum FROM the capsule, so the fixture needs it.
        # Its absence is not a failure — the first run of this class proved the
        # fallback works by disabling the guard on a Studio with no capsules,
        # which is the intended trade (never break a write) and is pinned below.
        source = ROOT_STUDIO / 'vault' / 'capsules' / self.CAPSULE
        if source.is_file():
            target = self.root / 'vault' / 'capsules'
            target.mkdir(parents=True, exist_ok=True)
            target.joinpath(self.CAPSULE).write_bytes(source.read_bytes())

    def runtime_module(self):
        import importlib.util
        path = self.root / 'vault' / 'tools' / '9e7003b1.py'
        spec = importlib.util.spec_from_file_location('_vocab_runtime', str(path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            spec.loader.exec_module(module)
        finally:
            os.chdir(cwd)
        return module

    def test_the_vocabulary_comes_from_the_capsule_not_from_a_copy(self):
        """A restated list here is the site that goes stale when the enum moves."""
        runtime = self.runtime_module()
        allowed = runtime.capsule_status_enum('pipeline-run')
        self.assertEqual(sorted(allowed),
                         ['active', 'cancelled', 'complete', 'paused'])

    def test_an_undeclared_status_is_NAMED_at_the_write(self):
        runtime = self.runtime_module()
        warns = runtime.warn_on_out_of_vocabulary_status(
            'fixture01', {'type': 'pipeline-run', 'status': 'done'})
        self.assertTrue(warns, "writing `done` on a pipeline-run said nothing")
        self.assertIn('done', warns[0])
        self.assertIn('complete', warns[0], 'the warning does not name the contract')

    def test_a_declared_status_is_silent(self):
        """The false-positive half. A guard that warns on correct writes is noise,
        and noise is how real findings stop being read (t42)."""
        runtime = self.runtime_module()
        for status in ('active', 'paused', 'complete', 'cancelled'):
            self.assertEqual(
                runtime.warn_on_out_of_vocabulary_status(
                    'fixture01', {'type': 'pipeline-run', 'status': status}),
                [], f'the guard warned on the declared status {status!r}')

    def test_a_type_with_no_declared_enum_disables_the_guard(self):
        """An unreadable or absent capsule must not break a write.

        A guard that can refuse — or spam — over its own failure to read a file
        is worse than no guard on a path that runs inside closes.
        """
        runtime = self.runtime_module()
        self.assertEqual(
            runtime.warn_on_out_of_vocabulary_status(
                'fixture01', {'type': 'no-such-type-exists', 'status': 'whatever'}),
            [])


class LifecycleObligations(RuntimeHarness):
    """AC12 — activation and close separate preconditions, authoritative writes and
    read-only postconditions; both close producers preserve one identity and receipt.

    State of each behaviour named BEFORE any code was written, because "the code is
    wrong" and "this was never built" produce an identical red and have opposite
    cures. (a) no test existed / (b) code exists and is wrong / (c) never built.
    """

    def test_every_verification_receipt_site_stamps_provenance(self):
        """The guard that keeps f015aee4cdd5 cured — it enumerates, it does not sample.

        `verification_receipt` is PROVENANCE_BEARING and terminal-verify refuses any
        required receipt without a `tested_commit_sha`, so a single unstamped emit site
        poisons every run that reaches it. The original defect was exactly this: one of
        the sites stamped and the rest did not, for a month.

        **This test exists because the census that found the defect was itself wrong.**
        It reported five emit sites; there are six. The grep that produced it ended in
        `head -12` and silently truncated, so `action_complete_workflow` was missed and
        the cure would have landed at five of six — the same shape as the bug. Counting
        every site here, rather than asserting on a remembered list, is the cure for
        that class: a seventh site added tomorrow fails this test until it stamps.
        """
        source = (self.root / 'vault' / 'tools' / '9e7003b1.py').read_text().splitlines()
        sites = [i for i, line in enumerate(source)
                 if '"verification_receipt", actor' in line]
        self.assertGreaterEqual(len(sites), 6,
                                f'expected at least the 6 known emit sites, found {len(sites)} — '
                                'if a site was removed, update this floor deliberately')
        unstamped = [i + 1 for i in sites
                     if 'stamp_tested_tree' not in '\n'.join(source[max(0, i - 6):i + 20])]
        self.assertEqual(unstamped, [],
                         f'verification_receipt emitted without provenance at line(s) '
                         f'{unstamped}; every site must pass its data through '
                         'stamp_tested_tree or terminal-verify will refuse those runs forever')

    def test_the_harness_reaches_the_runtime(self):
        """GREEN CONTROL. Without this, every red below could just mean a broken fixture.

        Asserts the runtime executed real work on a real run — never that anything passed.

        It asserts the harness's THREE preconditions individually, because mutation
        testing showed an earlier version caught only one of them. Breaking the git
        init, or tracking the run folder, left this control green while the blocker
        test below stayed red — so a future agent curing f015aee4cdd5 would have seen
        red and been unable to tell a failed cure from a broken fixture. Each assert
        here is pinned to one mutation that previously slipped through.
        """
        # precondition 1: the runtime is importable at all (needs .tropo/scripts)
        activation, run = self.locked_run()
        events = [e.get('event') for e in self.journal(run)]
        self.assertIn('run_created', events)
        self.assertIn('activation_contract_locked', events, 'bootstrap did not lock a contract')
        self.assertIn('step_declared', events, 'the run has no declared steps to drive')

        # precondition 2: this scratch Studio is a real repository with a real HEAD
        head = self.git('rev-parse', 'HEAD')
        self.assertEqual(head.returncode, 0,
                         f'the fixture is not a git repository: {head.stderr}')
        self.assertEqual(len(head.stdout.strip()), 40, 'HEAD did not resolve to a commit')

        # precondition 3: the tree identity the runtime binds evidence to is BINDABLE
        # once committed, asked of the runtime's own resolver rather than reimplemented.
        # The commit is the point: the native lock writes tracked source, so a real
        # agent commits before running a step and so must this fixture. Asserting
        # cleanliness WITHOUT committing was this test's own first bug.
        from lib import tested_tree
        self.commit_tree()
        identity = tested_tree.read_tree_identity(self.root)
        self.assertEqual(identity.state, 'clean',
                         f'tree identity unbindable ({identity.state}: {identity.detail}) — '
                         'provenance cannot be stamped, so every close test below is '
                         'untrustworthy regardless of the product')

        # and the runtime actually advances real state
        started = self.runtime(activation, 'step-start', self.step)
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertIn('step_started', [e.get('event') for e in self.journal(run)])

        # precondition 4: the tree SURVIVES the runtime writing its own journal. This
        # is what excluding the run folder actually buys, and it is invisible until
        # the runtime writes. Mutation testing found the earlier control blind here:
        # committing the journal left the tree clean at the assert above and dirty by
        # the time any close ran, which would have made the blocker test below red for
        # a fixture reason while claiming a product reason.
        after_write = tested_tree.read_tree_identity(self.root)
        self.assertEqual(after_write.state, 'clean',
                         f'the runtime writing its own journal dirtied the tree '
                         f'({after_write.detail}) — provenance will be unbindable for '
                         'every subsequent step, for a fixture reason, not a product one')

    def test_a_direct_terminal_verify_with_no_prerequisite_execution_refuses(self):
        """(a) no test existed. Contract §374's second half — this behaviour IS built.

        A terminal-verify on a run whose step never executed must refuse rather than
        manufacture a close. It does: verdict `incomplete_gaps`, no receipt, no
        lifecycle flip.

        ASSERT ON THE WORLD, NOT THE EXIT CODE. My first version of this test asserted
        a non-zero return and failed — because this refusal exits 0 and reports its
        verdict on stdout, while the provenance refusal below exits 1. Two refusals,
        two exit codes. The test was wrong, not the runtime; but the ambiguity is real
        and a caller gating on `$?` alone cannot tell this refusal from a pass, so the
        assertions here name the state that actually changed (or did not).
        """
        activation, run = self.locked_run()
        head = self.commit_tree()
        result = self.runtime(activation, 'terminal-verify', '--tested-sha', head)

        self.assertEqual(self.canonical_receipts(run), [],
                         'a refused terminal-verify wrote a close receipt')
        self.assertEqual(self.fm(self.spec).get('status'), 'locked',
                         'a refused terminal-verify flipped the spec out of locked')
        self.assertEqual(self.fm(run).get('status'), 'active',
                         'a refused terminal-verify flipped the run out of active')
        self.assertIn('incomplete_gaps', (result.stdout or '') + (result.stderr or ''),
                      'the refusal did not name its verdict anywhere a caller can read')

    def test_both_close_producers_resolve_one_receipt_vocabulary(self):
        """(b)->cured by T85. The shared reader exists and all three consumers import it."""
        from lib import close_receipt
        self.assertEqual(close_receipt.CANONICAL_RECEIPT_KIND, 'canonical-dev-close')
        tools = self.root / 'vault' / 'tools'
        for consumer in ('9e7003b1.py', 'tropo-close-dev.py', 'tropo-lock-release-plan.py'):
            self.assertIn('close_receipt', (tools / consumer).read_text(),
                          f'{consumer} does not use the shared close-receipt vocabulary')

    def test_the_public_sequence_reaches_a_close_from_an_unclosed_run(self):
        """(b) CODE IS WRONG — the blocker, with a runnable reproduction.

        Contract §374: the sequence `step-complete -> verify-step -> terminal-verify`
        MUST work from an unclosed real run with no preseeded PASS or receipt. It does
        not. `action_step_complete` emits a verification_receipt carrying no
        `tested_commit_sha`, and terminal-verify refuses that receipt forever
        (task f015aee4cdd5: four of five emit sites stamp no provenance).

        This test is RED on purpose and is the acceptance for that fix. When the cure
        lands it goes green with no edit here.
        """
        activation, run = self.locked_run()
        # ONE commit, before the sequence, and none inside it. Every receipt must bind
        # to the SAME tree or the terminal refuses with "evidence binds to more than one
        # tested tree" — which is correct and is what a mid-sequence commit causes. This
        # mirrors production: commit, then run the steps against that tree.
        head = self.commit_tree()
        started = self.runtime(activation, 'step-start', self.step)
        self.assertEqual(started.returncode, 0, started.stderr)
        completed = self.runtime(activation, 'step-complete', self.step,
                                 '--artifact-links', 'vault/tools/lib/work_graph.py',
                                 '--natural-verdict', 'PASS')
        self.assertEqual(completed.returncode, 0, completed.stderr)

        receipts = [e for e in self.journal(run) if e.get('event') == 'verification_receipt']
        self.assertTrue(receipts, 'step-complete wrote no verification receipt')
        self.assertTrue(
            all((r.get('data') or {}).get('tested_commit_sha') for r in receipts),
            'step-complete wrote a verification_receipt with no tested_commit_sha, so '
            'terminal-verify can never accept this run (f015aee4cdd5)')
        self.assertEqual({(r.get('data') or {}).get('tested_commit_sha') for r in receipts},
                         {head}, 'receipts bound to a tree other than the one under test')

        terminal = self.runtime(activation, 'terminal-verify', '--tested-sha', head)
        self.assertEqual(terminal.returncode, 0,
                         f'the documented public sequence cannot close: {terminal.stderr}')

    #: The production dev-pipeline node the gated case borrows its declaration from.
    #: Named once; its CONTENT is never written here — see `real_node_declaration`.
    PRODUCTION_GATED_NODE = '0c6518ef'

    def real_node_declaration(self, uid=None):
        """Read a production workflow node's declaration from this Studio's record.

        The whole point of f0153b719a32: a fixture that hand-copies a production
        node's declaration is a second copy of one fact, and it drifts the moment
        the node changes. This reads the record, so if `0c6518ef` is re-pointed
        again — as argus-a156 re-pointed its verification_command on 2026-08-24 —
        the fixture follows without anyone remembering to update it.
        """
        uid = uid or self.PRODUCTION_GATED_NODE
        src = ROOT_STUDIO / 'vault' / 'files' / f'{uid}.md'
        self.assertTrue(src.exists(), f'production node {uid} not found at {src}')
        return yaml.safe_load(src.read_text().split('---', 2)[1])

    def test_the_gated_public_sequence_refuses_self_attestation(self):
        """§374 on the branch the production node actually takes — AC12, shape 2.

        The other sequence test covers the vc:false auto-receipt branch. This one
        covers the gated branch, and the two are named apart deliberately: for
        months a single test appeared to cover the production node while silently
        exercising the auto-receipt path, because the fixture wore uid 0c6518ef
        while declaring nothing (f0153b719a32).

        THE CONTROL, which is what this test is for: `--natural-verdict PASS` is
        self-attestation, and §370 says a vc:true step's verdict must come from a
        real source. The refusal is asserted BY NAME. Set the borrowed declaration
        back to "nothing declared" and this assertion fails — an auto-receipt must
        never satisfy a test named for the gated path.
        """
        decl = self.real_node_declaration()
        # If production ever stops being vc:true, this test is no longer testing
        # the gated branch and must say so rather than quietly passing.
        self.assertIs(decl.get('verification_class'), True,
                      f'{self.PRODUCTION_GATED_NODE} is no longer verification_class: true; '
                      'the gated case must be re-pointed at a node that is')
        self.assertTrue(decl.get('verification_command'),
                        f'{self.PRODUCTION_GATED_NODE} declares no verification_command, so '
                        'there is no real verdict source for the gated branch to earn')

        gated = self.minter.mint(studio_root=self.root)[0]
        self.write(gated, type='pipeline', subtype='workflow-node', status='active',
                   verification_class=decl['verification_class'],
                   verification_command=decl['verification_command'],
                   exit_criteria=decl.get('exit_criteria') or [])
        self.write(self.pipeline, type='pipeline', status='active', version='2.0.0',
                   children=[self.step, gated])

        activation, _run = self.locked_run()
        self.commit_tree()
        started = self.runtime(activation, 'step-start', gated)
        self.assertEqual(started.returncode, 0, started.stderr)

        attested = self.runtime(activation, 'step-complete', gated,
                                '--artifact-links', 'vault/tools/lib/work_graph.py',
                                '--natural-verdict', 'PASS')
        self.assertNotEqual(
            attested.returncode, 0,
            'a vc:true step accepted --natural-verdict, so self-attestation reached a '
            'verdict on the gated path (§370)')
        self.assertIn(
            'natural-verdict', (attested.stderr or '') + (attested.stdout or ''),
            'the refusal did not name --natural-verdict, so this test cannot tell the '
            f'gate firing from any other failure. Got: {(attested.stderr or "")[:300]}')

    def test_a_step_declaring_nothing_locks_as_verification_gated(self):
        """f015aee4cdd5 item 2 — the producer's default, read off a real locked run.

        THE CONTROL, which is the point of this test: point `bootstrap` back at a
        literal (`bool(sfm.get("verification_class", False))`) and this goes red,
        naming the stamped value. That is the exact regression a real hand makes —
        not deleting the import, which would break loudly on its own.

        Read through the PRODUCER, not the constant. Asserting
        `verification_class.VERIFICATION_CLASS_DEFAULT is True` would pass while
        bootstrap ignored it entirely — a test satisfied by the thing it is meant
        to check. This drives a real lock and bootstrap and reads what landed in
        the journal.

        Why it matters that this is the producer's default and not a reader's: every
        reader default is DEAD for a normally-bootstrapped run, because bootstrap
        writes `verification_class` as a literal key of every locked step, so the
        key is always present downstream. The readers defaulted True for months and
        never once executed. The producer's False was the only answer that decided
        anything, which is why one fact could have two answers without a single
        wrong verdict to notice it.
        """
        # This fixture's step declares it explicitly (see LockCase.setUp). Strip it:
        # the behaviour under test is what a node that says NOTHING becomes.
        self.write(self.step, type='pipeline', subtype='workflow-node', status='active',
                   exit_criteria=['human: Confirm snapshot'])
        activation, run = self.locked_run()

        declared = [e for e in self.journal(run)
                    if e.get('event') == 'step_declared'
                    and (e.get('data') or {}).get('step_id') == self.step]
        self.assertTrue(declared, 'bootstrap wrote no step_declared for the fixture step')
        stamped = (declared[-1].get('data') or {}).get('verification_class')
        self.assertIs(
            stamped, True,
            f'a step declaring no verification_class locked as {stamped!r}. The one '
            'default (lib/verification_class.py, argus-a186 ruling on f015aee4cdd5) is '
            'True: a node that says nothing about verification gets verified, rather '
            'than being handed an auto-receipt it never earned.')

    def test_an_empty_declaration_resolves_to_the_default(self):
        """metis-g140's finding, as non-author: the empty-declaration branch was unpinned.

        Her control: make `resolve()` return False for an empty declaration. The
        class stayed 8/8 GREEN — so nothing pinned `resolve({})` or `resolve(None)`,
        and the branch could have been flipped silently. The sibling tests all drive
        a step whose declaration EXISTS, so none of them reach this branch.

        It is the branch that matters most: a declaration that is absent or empty is
        exactly the "node that says nothing" argus-a186's ruling is about, and
        `decls.get(step_uid, {})` hands a reader `{}` for any unknown step.
        """
        from lib import verification_class as vc
        self.assertIs(vc.VERIFICATION_CLASS_DEFAULT, True)
        for empty in ({}, None):
            self.assertIs(
                vc.resolve(empty), vc.VERIFICATION_CLASS_DEFAULT,
                f'resolve({empty!r}) did not return the one default. A step whose '
                'declaration is absent or empty must be verification-gated, not '
                'auto-receipted (f015aee4cdd5 item 2).')

    def test_the_verification_class_default_is_declared_exactly_once(self):
        """No second default may exist — it enumerates, it does not sample.

        The defect this closes was not a wrong value, it was TWO values: the writer
        said False and the readers said True, and each site read as deliberate on
        its own. A future site spelling its own literal recreates that silently, so
        the guard is structural and counts rather than spot-checking known lines.

        Deliberately scoped to the two files that build or read a locked step
        declaration. `lib/verification_class.py` is the one place a literal is
        allowed, because it is the declaration.
        """
        owned = (self.root / 'vault/tools/lib/verification_class.py').read_text()
        self.assertIn('VERIFICATION_CLASS_DEFAULT = True', owned,
                      'the one default is not declared where every caller imports it')

        import re
        pattern = re.compile(r"""get\(\s*['"]verification_class['"]\s*,""")
        offenders = []
        for rel in ('vault/tools/9e7003b1.py', '.tropo/scripts/lib/pipeline_test_helpers.py'):
            path = self.root / rel
            if not path.exists():          # the scaffold is absent in a trimmed box
                continue
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if pattern.search(line):
                    offenders.append(f'{rel}:{n}: {line.strip()}')
        self.assertEqual(
            offenders, [],
            'a verification_class default is spelled as a literal outside '
            'lib/verification_class.py, so one fact has two answers again:\n  '
            + '\n  '.join(offenders))

    def test_terminal_verify_twice_produces_at_most_one_canonical_receipt(self):
        """AC4b's trigger measurement — T85's open question, still unreachable.

        SKIPPED, not passed. A close cannot be reached through this route while the
        test above is red, so a green here would assert nothing and read identically
        to a real proof. Removing the skip is the first thing to do when f015aee4cdd5
        lands; the body below is already correct.
        """
        activation, run = self.locked_run()
        head = self.commit_tree()   # one tree for the whole sequence; see the test above
        self.runtime(activation, 'step-start', self.step)
        self.runtime(activation, 'step-complete', self.step,
                     '--artifact-links', 'vault/tools/lib/work_graph.py',
                     '--natural-verdict', 'PASS')
        first = self.runtime(activation, 'terminal-verify', '--tested-sha', head)
        if first.returncode != 0:
            self.skipTest(
                'blocked by f015aee4cdd5: terminal-verify cannot reach a close because '
                f'step-complete stamps no provenance. First refusal: '
                f'{(first.stderr or "").strip().splitlines()[0][:160]}')
        self.assertEqual(len(self.canonical_receipts(run)), 1)
        self.runtime(activation, 'terminal-verify', '--tested-sha', head)
        self.assertEqual(len(self.canonical_receipts(run)), 1,
                         'a second terminal-verify appended a second canonical receipt')


class CloseEvidence(RuntimeHarness):
    """AC4 — both close producers reuse one canonical receipt, recover statuses and
    graph links, and never upgrade an attested close into independent acceptance.

    State of each behaviour named BEFORE any code was written, because "the code is
    wrong" and "this was never built" produce an identical red and have opposite
    cures. Every line is from a command that was run or a site that was read.

      * The SHARED READER exists and is one definition: `lib/close_receipt.py`
        (`find_canonical_receipt`, `CANONICAL_RECEIPT_KIND`). Its own suite,
        `test_close_receipt_one_source_ac4.py`, pins that and is green — after
        talos-t87 removed a second definition that had been copied into
        `tropo-pipeline-run-freshness.py` at its promotion.
      * The NATIVE closer REUSES it — built. `tropo-close-dev.py:473` calls
        `find_canonical_receipt` and, on a hit, prints `already-receipted`, leaves
        the receipt untouched, and completes the projection idempotently.
      * The RUNTIME closer does NOT check before appending — and that is
        DELIBERATE, not an oversight. Its own comment records argus-a185's split
        ruling: the uniqueness guard waits until the harness proves a second close
        is reachable, "because a guard on an unreachable path is dead code that
        looks like protection."

    So the open question is reachability, and it is the reason this class exists
    rather than a uniqueness assertion. talos-t86 measured three consecutive
    terminal-verify runs producing exactly one receipt — but #2 and #3 were refused
    by the STALENESS guard, because the close dirties the tree. That is protection
    by side-effect, and he wrote it down rather than banking it: "Do not build the
    guard on my 'one receipt' number without answering it."

    The test below removes the side-effect by committing between the two runs.
    """

    def _closed_run(self):
        """Drive the documented public sequence to a real close. Returns (activation, run, head)."""
        activation, run = self.locked_run()
        head = self.commit_tree()   # ONE tree for the whole sequence; see LifecycleObligations
        started = self.runtime(activation, 'step-start', self.step)
        self.assertEqual(started.returncode, 0, started.stderr)
        completed = self.runtime(activation, 'step-complete', self.step,
                                 '--artifact-links', 'vault/tools/lib/work_graph.py',
                                 '--natural-verdict', 'PASS')
        self.assertEqual(completed.returncode, 0, completed.stderr)
        terminal = self.runtime(activation, 'terminal-verify', '--tested-sha', head)
        self.assertEqual(terminal.returncode, 0,
                         f'the public sequence did not reach a close: {terminal.stderr}')
        self.assertEqual(len(self.canonical_receipts(run)), 1,
                         'the first close did not produce exactly one canonical receipt')
        return activation, run, head

    def test_a_second_close_is_refused_by_a_SIDE_EFFECT_not_a_uniqueness_guard(self):
        """T85's question, T86's caveat — and the answer is still "not yet answered".

        This test asserts what is actually true, which is narrower than what its
        first draft claimed, and the difference is the point.

        THE TRAP, walked into and measured rather than reasoned about. AC12's
        sibling runs terminal-verify twice WITHOUT committing between, so the
        second meets the STALENESS guard (the close dirties the tree) and the
        single receipt says nothing about uniqueness. The obvious fix is to commit
        between the runs so the tree is clean. It does not work: committing
        *moves* the tree, so the second run is refused by the MULTI-TREE guard
        instead — "this run's evidence binds to more than one tested tree". One
        side-effect is swapped for another and the question survives.

        Measured 2026-09-19 (talos-t87) by probing the refusal text rather than
        trusting a green:

            exit=1  "TERMINAL VERIFY REFUSED (theatre): this run's evidence binds
                     to more than one tested tree — 62b88f8d... plus 26c7843c..."

        So: a second canonical receipt has STILL never been shown reachable, and
        two different guards mask the path. A close either leaves the tree dirty
        or moves it; both are refused before uniqueness is ever consulted. That
        may make the path structurally unreachable, which would vindicate
        argus-a185's deferral — but "may" is not a measurement, and this test does
        not pretend otherwise.

        WHAT THIS TEST THEREFORE PINS: exactly one receipt, AND the fact that the
        refusal came from a tree-identity guard. If a future change makes the
        second run get far enough to be refused for uniqueness — or not refused at
        all — this test notices, which is the whole reason to assert the reason
        and not just the count.
        """
        activation, run, _head = self._closed_run()

        clean_head = self.commit_tree()
        dirty = self.git('status', '--porcelain', '--untracked-files=no').stdout.strip()
        self.assertEqual(dirty, '', f'expected a clean tree after committing; got {dirty[:200]}')

        second = self.runtime(activation, 'terminal-verify', '--tested-sha', clean_head)
        blob = ((second.stderr or '') + (second.stdout or ''))

        self.assertEqual(
            len(self.canonical_receipts(run)), 1,
            'a second terminal-verify appended a SECOND canonical receipt. The fan-in '
            'requires exactly one, and the uniqueness guard deferred at 9e7003b1 '
            '§"the shared name" is now guarding a REACHABLE path — build it. '
            f'exit={second.returncode}; {blob[:300]}')

        self.assertNotEqual(second.returncode, 0,
                            'the second terminal-verify SUCCEEDED; if it can succeed and '
                            'still leave one receipt, the reuse path is doing the work and '
                            'this test should be re-pointed at it')
        self.assertIn(
            'tested tree', blob,
            'the second close was refused, but NOT by a tree-identity guard. Read the '
            'refusal: if it now names receipt uniqueness, the open question is answered '
            'and this test (and the docstring above it) must be rewritten to say so. '
            f'Got: {blob[:400]}')

    def test_the_receipt_counter_can_see_a_second_receipt(self):
        """GREEN CONTROL for the test above. Without it, "exactly one" is unfalsifiable.

        The sibling asserts a second receipt is absent. That assertion is worth
        nothing unless the counter can detect one when it IS present — a blind
        reader and an empty world produce the same number (`f015a7546c60`). This
        plants a second canonical receipt in the journal and requires the count to
        move 1 -> 2.
        """
        _activation, run, _head = self._closed_run()
        self.assertEqual(len(self.canonical_receipts(run)), 1)

        folder = next((self.root / 'vault' / 'pipeline-runs').glob(f'*{run}*'))
        journal = folder / 'run.jsonl'
        from lib import close_receipt as _cr
        journal.write_text(journal.read_text() + json.dumps({
            'event': _cr.CLOSE_EVENT,
            'data': {'receipt_kind': _cr.CANONICAL_RECEIPT_KIND,
                     'tested_commit_sha': 'z' * 40}}) + '\n')

        self.assertEqual(
            len(self.canonical_receipts(run)), 2,
            'the counter cannot see a planted second canonical receipt, so every '
            '"exactly one" in this class is unfalsifiable')

    def _run_record_status(self, run_uid):
        """(status, path) of the pipeline-run's GOVERNED RECORD, from frontmatter.

        Frontmatter ASSERTS, derived reads FIND — the boot rule, and the reason
        f015dfd68fa7's census read every run's own record rather than the index.
        """
        hits = sorted((self.root / 'vault' / 'files').glob(f'*{run_uid}*.md'))
        if not hits:
            return None, None
        text = hits[0].read_text(encoding='utf-8', errors='replace')
        found = re.search(r'^status:\s*(.+)$', text, flags=re.M)
        return (found.group(1).strip().strip('\'"') if found else None), hits[0]

    def test_the_native_close_projects_the_RUN_record_not_only_the_spec(self):
        """f015dfd68fa7's forward fix. §328 says ONE projection sets the dev-spec
        `done` AND its pipeline-run `complete`; §376 says every closure writer
        shares it.

        MEASURED OVER ALL 215 RUN JOURNALS ON THIS STUDIO before any code: the
        spec half fires on every route, 59 of 59. The run half fired 12 times.
        Every run through `complete-workflow` flipped, 9 of 9 — the native close
        left 46 of 50 at `active`. It was never a conditional projection: this
        route did not have that half at all, so boards reading run records showed
        long-finished work as live.

        THE COLLIDING STATE, and it is why this asserts BEFORE as well as after:
        a run that was already `complete` for some other reason passes the "after"
        assertion no matter what the closer does. The before/after pair is the
        only arrangement that attributes the flip to this close.
        """
        activation, run = self.locked_run()
        self.commit_tree()

        before, path = self._run_record_status(run)
        if path is None:
            self.skipTest(f'no governed record for run {run} in this fixture Studio')
        self.assertNotEqual(
            before, 'complete',
            'the run record was ALREADY complete before the close, so this test '
            'cannot attribute anything to the closer')

        closer = self.root / 'vault' / 'tools' / 'tropo-close-dev.py'
        if not closer.exists():
            self.skipTest('tropo-close-dev.py is not present in the fixture Studio')
        native = subprocess.run(
            [sys.executable, '-B', str(closer), '--dev-spec-uid', self.spec,
             '--actor', 'fixture-founder'],
            cwd=self.root, capture_output=True, text=True, env=self.clean_env)
        self.assertEqual(native.returncode, 0,
                         f'the native close failed: {(native.stderr or "")[-600:]}')

        after, _ = self._run_record_status(run)
        self.assertEqual(
            after, 'complete',
            f'the native close left pipeline-run {run} at {after!r}. The dev-spec '
            f'half of the projection fired and the run half did not — which is '
            f'exactly the 46-of-50 defect, still present. stdout: '
            f'{(native.stdout or "")[-400:]}')

    def test_the_native_closer_reuses_the_receipt_the_runtime_wrote(self):
        """AC4's literal claim: BOTH producers, ONE receipt — across the producer seam.

        The two closers are separate programs. This drives the runtime to a real
        close and then runs the native closer at its production entry point over
        the same run, which is the only arrangement in which "both producers reuse
        one canonical receipt" is a statement about anything.

        The native closer's reuse branch is the subject: on a hit it must leave the
        receipt untouched and say so, never weld a second.
        """
        activation, run, _head = self._closed_run()
        before = self.canonical_receipts(run)
        self.assertEqual(len(before), 1)

        closer = self.root / 'vault' / 'tools' / 'tropo-close-dev.py'
        if not closer.exists():
            self.skipTest('tropo-close-dev.py is not present in the fixture Studio')
        native = subprocess.run(
            [sys.executable, '-B', str(closer), '--dev-spec-uid', self.spec,
             '--actor', 'fixture-founder'],
            cwd=self.root, capture_output=True, text=True, env=self.clean_env)

        after = self.canonical_receipts(run)
        self.assertEqual(
            len(after), len(before),
            'the native closer appended a receipt over one the runtime had already '
            f'written — that is two producers, two receipts. stdout: {(native.stdout or "")[-400:]}')
        self.assertEqual(
            before[-1].get('data', {}).get('tested_commit_sha'),
            after[-1].get('data', {}).get('tested_commit_sha'),
            'the surviving receipt is not the original one: its identity changed under reuse')


class PipelineObligations(RuntimeHarness):
    """AC11 — all three graph criteria machine-evaluated through the one obligation
    model and every real caller; skips, policy and command PASS cannot hide a broken
    chain.

    STATE, named before any code: **(c) the criterion dispatch was never built.** The
    census is in `agents/talos/.tropo-capsule/workspace/t86/ac11-13-state-census.md`:
    `graph` appears nowhere in `lib/pipeline_obligations.py`, `graph: work-chain`
    nowhere in the runtime, and `evaluate_criterion`'s own docstring documents a 4-way
    dispatch (DSL / human: / aggregate: / future command:) with no graph branch.

    These tests are therefore RED against an unbuilt mechanism, which is legitimate —
    a red acceptance criterion is a statement of work, and a gate that demanded green
    before the work existed would be actively wrong (`f0150fa5a708`). They are written
    so that the cure turns them green with no edit here.

    ONE PART IS BUILT, and the census was too broad in saying otherwise: the
    ACTIVATION PRECONDITION is enforced by `tropo-lock-dev-spec.py`, which refuses to
    lock a spec whose node declares `graph: work-chain/1 activation` without a
    `references_cycle_brief`. That refusal is proved below. What is missing is the
    criterion's evaluation inside the obligation model.
    """

    CRITERION = 'graph: work-chain/1 activation'

    def declare_graph_node(self, **extra):
        """Redeclare the pipeline node with the graph criterion the contract defines."""
        self.write(self.step, type='pipeline', subtype='workflow-node', status='active',
                   exit_criteria=[self.CRITERION], **extra)

    def test_the_activation_precondition_refuses_an_untraceable_lock(self):
        """GREEN — this half IS built, in the native lock, and it is the control.

        It proves the harness reaches a real gate that can actually refuse. Without a
        passing control here, every red below could equally mean a broken fixture.
        """
        self.declare_graph_node()
        result = self.lock()
        self.assertNotEqual(result.returncode, 0,
                            'a node declaring the activation criterion locked a spec '
                            'with no primary design-brief')
        self.assertIn('work-chain/1', result.stderr)
        self.assertEqual(self.fm(self.spec)['status'], 'draft',
                         'the refused lock still moved the spec out of draft')

    def test_the_activation_precondition_passes_when_the_chain_is_real(self):
        """GREEN — the same gate must also accept, or it is not a gate but a wall."""
        self.declare_graph_node()
        self.patch_spec(references_cycle_brief=self.brief,
                        implementation_brief_uids=[self.brief])
        result = self.lock()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.fm(self.spec)['status'], 'locked')

    def test_a_declared_graph_criterion_is_actually_evaluated(self):
        """(c) NEVER BUILT — the core of AC11, with a runnable reproduction.

        Contract §352: unknown graph versions or missing subject bindings are
        "unsatisfied with a specific diagnostic, never passed as prose or swallowed by
        the ordinary DSL". Today the declared criterion reaches `step_declared` and is
        then absent from the receipt entirely.
        """
        self.declare_graph_node(verification_class=True,
                                verification_command='python3 -c "print(1)"')
        self.patch_spec(references_cycle_brief=self.brief,
                        implementation_brief_uids=[self.brief])
        activation, run = self.locked_run()
        self.commit_tree()
        self.runtime(activation, 'step-start', self.step)
        completed = self.runtime(activation, 'step-complete', self.step,
                                 '--artifact-links', 'vault/tools/lib/work_graph.py')
        self.assertEqual(completed.returncode, 0, completed.stderr)

        receipts = [e for e in self.journal(run) if e.get('event') == 'verification_receipt']
        self.assertTrue(receipts, 'no verification receipt to inspect')
        evaluated = [c.get('criterion') for r in receipts
                     for c in ((r.get('data') or {}).get('per_criterion') or [])]
        self.assertIn(
            self.CRITERION, evaluated,
            'the declared graph criterion was never evaluated — it reached '
            f'step_declared and the receipt records only {evaluated}. A command PASS '
            'hid the chain, which is the exact thing AC11 forbids.')

    def test_an_unknown_graph_version_is_unsatisfied_with_a_diagnostic(self):
        """§352's other half, which nothing exercised until it was asked for.

        "Unknown graph versions or missing subject bindings are unsatisfied with a
        specific diagnostic, never passed as prose or swallowed by the ordinary
        DSL." The swallowing is the real risk: `graph: work-chain/2 activation` is
        not valid DSL either, so a dispatch that returned "not mine" for it would
        hand it to the DSL branch and fail open on a parse error — a future
        contract version reading as a broken criterion rather than an unknown one.

        Written because I built that branch and no test reached it. A branch with
        no caller is the studio's dominant defect family, and authoring one while
        curing another is how it keeps happening.
        """
        from lib import work_graph as wg
        for criterion, expect in (
            ('graph: work-chain/2 activation', 'unknown graph contract version'),
            ('graph: work-chain/1 nonsense', 'unknown graph phase'),
            ('graph: nonsense', 'malformed graph criterion'),
        ):
            parsed = wg.parse_graph_criterion(criterion)
            self.assertIsNotNone(
                parsed, f'{criterion!r} was not recognized as a graph criterion, so it '
                        'falls through to the DSL — exactly what §352 forbids')
            self.assertFalse(parsed.evaluable)
            self.assertIn(expect, parsed.diagnostic)
            result = wg.evaluate_graph_criterion(criterion, subject={'references_cycle_brief': 'x',
                                                                     'implementation_brief_uids': ['x']})
            self.assertEqual(
                result['verdict'], 'fail',
                f'{criterion!r} did not come back unsatisfied; a criterion this evaluator '
                'cannot read must never pass merely because the subject looks healthy')
            self.assertIn(expect, result['rationale'])

        # And a missing subject binding, the other case §352 names by hand.
        missing = wg.evaluate_graph_criterion('graph: work-chain/1 activation', subject=None)
        self.assertEqual(missing['verdict'], 'fail')
        self.assertIn('missing-subject-binding', missing['deficiencies'])

    def test_a_passing_command_does_not_claim_coverage_of_criteria_it_never_read(self):
        """(c) NEVER BUILT — and this is the sharper half.

        The receipt does not merely omit the graph criterion; it reports
        `exit_criteria_coverage: 1.0` while evaluating none of the declared exit
        criteria. Absence would be recoverable. A false claim of full coverage is what
        lets a broken chain ship, because every downstream reader believes it.
        """
        self.declare_graph_node(verification_class=True,
                                verification_command='python3 -c "print(1)"')
        self.patch_spec(references_cycle_brief=self.brief,
                        implementation_brief_uids=[self.brief])
        activation, run = self.locked_run()
        self.commit_tree()
        self.runtime(activation, 'step-start', self.step)
        self.runtime(activation, 'step-complete', self.step,
                     '--artifact-links', 'vault/tools/lib/work_graph.py')

        for receipt in [e for e in self.journal(run)
                        if e.get('event') == 'verification_receipt']:
            data = receipt.get('data') or {}
            declared = {self.CRITERION}
            evaluated = {c.get('criterion') for c in (data.get('per_criterion') or [])}
            coverage = (data.get('rubric_scores') or {}).get('exit_criteria_coverage')
            if coverage == 1.0:
                self.assertTrue(
                    declared <= evaluated,
                    f'receipt claims exit_criteria_coverage 1.0 having evaluated '
                    f'{sorted(evaluated)} against declared {sorted(declared)}')


class FreezeTraceability(RuntimeHarness):
    """AC13 — release freeze checks every ordered fan-in member against its locked
    graph binding and canonical close; any broken trace prevents a new freeze without
    inventing evidence.

    STATE, named before any code: **(c) never built.** `graph_contract_version` and
    `graph_binding` appear zero times in both `tropo-lock-release-plan.py` and
    the freeze tool (since deleted with the old release path; census in
    `agents/talos/.tropo-capsule/workspace/t86/ac11-13-state-census.md`).

    SCOPE, and why half of this AC is a skip rather than a red. Contract §382 puts the
    graph binding at RELEASE LOCK and its verification at FREEZE. The lock refuses
    until every fan-in member is terminal, and a member cannot reach terminal through
    the documented public sequence while `f015aee4cdd5` stands — `step-complete`
    stamps no provenance, so `terminal-verify` refuses forever. **AC13's freeze half is
    therefore transitively blocked by AC12's blocker**, which is a real sequencing fact
    for whoever schedules this work, not a gap in the tests.

    What IS reachable today is the lock's own precondition reporter, and §382 makes a
    specific demand of it: "The first work-chain/1 release lock names any older member
    whose primary intent cannot be resolved, so the author can supply an explicit
    governed amendment before lock, rather than discovering that gap at freeze."
    """

    def load_release_lock(self):
        """Load the release-lock tool FROM THE SCRATCH STUDIO.

        Its `files_dir`/`runs_dir` defaults are Path constants bound AT IMPORT, so a
        module imported from the live tree would read the live vault no matter what
        this fixture does (agent memory t55-path-defaults-bind-at-import). Loading it
        from the scratch Studio is what makes the defaults harmless; the explicit
        arguments below are the belt to that braces.
        """
        import importlib.util
        path = self.root / 'vault' / 'tools' / 'tropo-lock-release-plan.py'
        spec = importlib.util.spec_from_file_location('_release_lock_under_test', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def release_plan(self, **fields):
        self.patch_spec(references_cycle_brief=self.brief,
                        implementation_brief_uids=[self.brief], target_release='9.9.0')
        activation, run = self.locked_run()
        self.commit_tree()
        plan, _ = self.record('release-plan', status='design', target_release='9.9.0',
                              dev_spec_uids=[self.spec], **fields)
        return plan

    def check(self, plan):
        lock = self.load_release_lock()
        return lock.check_release_lock(
            plan, 'fixture-founder',
            files_dir=self.root / 'vault' / 'files',
            runs_dir=self.root / 'vault' / 'pipeline-runs')

    def test_the_lock_precondition_reporter_is_reachable_and_can_refuse(self):
        """GREEN CONTROL. Proves the harness reaches a real gate that really refuses.

        Asserts only that unmet preconditions are reported — never that any pass.
        """
        unmet = self.check(self.release_plan())
        self.assertTrue(unmet, 'the release lock reported no unmet preconditions for a '
                               'plan that is plainly not lockable')
        self.assertTrue(any('lock-members-terminal' in str(u) for u in unmet),
                        f'the reporter did not notice a non-terminal fan-in member: {unmet}')

    def test_the_lock_names_members_whose_primary_intent_cannot_be_resolved(self):
        """(c) NEVER BUILT — §382's demand of the lock, and the reachable half of AC13.

        A member with no resolvable primary design-brief must be NAMED at lock, so the
        author can supply a governed amendment before lock rather than discovering the
        gap at freeze. Today the reporter says nothing about graph traceability at all.
        """
        self.write(self.spec, type='dev-spec', status='draft',
                   acceptance_criteria=[{'id': 'AC1', 'behavior': 'x'}],
                   committed_substrate=[{'target': 'vault/tools/lib/work_graph.py',
                                         'change_class': 'AMENDED'}])
        plan, _ = self.record('release-plan', status='design', target_release='9.9.0',
                              dev_spec_uids=[self.spec])
        unmet = self.check(plan)
        blob = ' '.join(str(u) for u in unmet)
        self.assertTrue(
            any(token in blob for token in
                ('work-chain', 'graph', 'primary brief', 'primary design-brief')),
            'the release lock reported no graph-traceability precondition for a member '
            f'with no resolvable primary brief. It reported only: {blob[:400]}')

    def test_the_lock_captures_a_graph_binding_for_every_fan_in_member(self):
        """(c) NEVER BUILT — §382's binding capture. SKIPPED, not failed.

        `plan_release_lock` writes the binding, and it cannot be reached: the lock
        refuses until every member is terminal, and no member can become terminal while
        f015aee4cdd5 stands. A red here would claim to have exercised a producer that
        never ran; a skip says what is actually true. Remove the skip when AC12's
        blocker lands — the assertion below is already the right one.
        """
        plan = self.release_plan()
        unmet = self.check(plan)
        blocking = [u for u in unmet if 'lock-members-terminal' in str(u)]
        if blocking:
            # WHY THIS SKIP'S REASON CHANGED (talos-t87, 2026-09-20). It used to say
            # "transitively blocked by f015aee4cdd5 — step-complete stamps no
            # provenance". That cure LANDED, and leaving the old words here would
            # have told the next reader that AC12's blocker was still live when it
            # is not. The skip survived the cure for a different reason, and a skip
            # that misnames what is blocking it is worse than a red.
            #
            # What actually blocks it now is fixture reach, not a product defect:
            # this scratch Studio does not satisfy the release lock's own
            # governance preconditions (the covenant floor test is not copied in,
            # ratchet targets are undeclared, and the member is still draft). The
            # assertion below is unchanged and still the right one.
            self.skipTest(
                'the binding capture is not reachable from this fixture: the release '
                'lock refuses on its own governance preconditions before it would '
                'write a graph binding. NOT f015aee4cdd5, which is cured. Blocking '
                f'precondition: {str(blocking[0])[:220]}')
        lock = self.load_release_lock()
        plan_result = lock.plan_release_lock(
            plan, 'fixture-founder',
            files_dir=self.root / 'vault' / 'files',
            runs_dir=self.root / 'vault' / 'pipeline-runs')
        self.assertIn('work-chain/1', json.dumps(plan_result, default=str),
                      'the release lock wrote no graph_contract_version binding')


if __name__ == '__main__':
    unittest.main()
