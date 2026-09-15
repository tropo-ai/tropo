"""Explicit candidate-source builder boundary (f0152093984e); no actual release."""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS), str(TESTS.parent)]
import test_f1_step14a_candidate_reuse as reuse


class OperatorCandidateSource(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='operator-source-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.build = reuse._load('operator_candidate_build', reuse.BUILD)
        self.cbox = reuse._load('operator_candidate_box', reuse.CBOX)
        self.source, _ = reuse._git_tree(self.tmp)
        (self.source/'.tropo').mkdir(); (self.source/'vault').mkdir()
        (self.source/'.tropo/version.md').write_text('version: 9.9.9\n')
        (self.source/'vault/.keep').write_text('')
        reuse.git_env.git_run('add', '-A', cwd=self.source)
        reuse.git_env.git_run('commit', '-qm', 'Studio fixture', cwd=self.source)
        self.head = self.build._build_guards.git_tree_commit(str(self.source))
        self.out = reuse._candidate_dir(self.tmp, self.cbox, self.head)
        with contextlib.redirect_stdout(io.StringIO()): self.cbox.seal_archive(self.out)
        self.operator = self.tmp/'operator'; self.operator.mkdir()
        self.binding = {'schema':'release-source-binding/1','source_root':str(self.source),
                        'source_commit':self.head,'metadata_root':str(self.operator),
                        'metadata_commit':'b'*40,'metadata_sha256':'c'*64,
                        'native_authority':{'identity':'fixture-only'}}

    def explicit(self, **kwargs):
        return self.build._explicit_candidate_source(str(self.source), str(self.out), '9.9.9', **kwargs)

    def test_explicit_source_is_eligible_and_default_does_not_probe(self):
        self.assertEqual(self.explicit(), self.source.resolve())
        with mock.patch.object(self.build, 'candidate_archive_reusable', side_effect=AssertionError('default probed')):
            self.assertIsNone(self.build._explicit_candidate_source(None,None,None))

    def test_wrong_modes_and_missing_arguments_refuse(self):
        for flags in ({'preflight':True},{'dry_run':True},{'bump':'patch'}):
            with self.subTest(flags=flags), self.assertRaises(self.build.release_package.PackageRefusal):
                self.explicit(**flags)
        for source, candidate, target in [('',self.out,'9.9.9'),(self.source,None,'9.9.9'),
                                          (self.source,self.out,None),(self.source,self.out,'wrong')]:
            with self.assertRaises(self.build.release_package.PackageRefusal):
                self.build._explicit_candidate_source(source,candidate,target)

    def test_dirty_source_and_changed_archive_refuse(self):
        (self.source/'keep.txt').write_text('changed')
        with self.assertRaises(self.build.release_package.PackageRefusal): self.explicit()
        (self.source/'keep.txt').write_text('one\n')
        with (self.out/self.cbox.ARCHIVE_NAME).open('ab') as handle: handle.write(b'drift')
        with self.assertRaises(self.build.release_package.PackageRefusal): self.explicit()

    def test_cli_invalid_explicit_source_stops_before_any_build_step(self):
        argv=['build','--target','9.9.9','--candidate-source-root',str(self.source),
              '--reuse-candidate-box',str(self.out),'--preflight']
        with mock.patch.object(sys,'argv',argv), \
             mock.patch.object(self.build,'stage6_package_authority',side_effect=AssertionError('mutation path')), \
             mock.patch.object(self.build,'run_build_preflight',create=True,side_effect=AssertionError('assembly')), \
             mock.patch.object(self.build,'_record_build_refusal',side_effect=AssertionError('refusal write')), \
             contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            self.build.main()
        self.assertEqual(error.exception.code,2)

    def test_reuse_revalidates_explicit_source_and_never_falls_back(self):
        self.explicit()
        (self.source/'keep.txt').write_text('changed after initial admission')
        with mock.patch.object(self.build,'_extract_sealed_archive',side_effect=AssertionError('wrote build')), \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaises(self.build.release_package.PackageRefusal):
            self.build._reuse_candidate_box(self.out,'9.9.9',self.tmp/'build',self.tmp/'dist','act',source_root=self.source)

    def test_reuse_retains_archive_and_operator_source_provenance(self):
        build_dir=self.tmp/'build'; dist=self.tmp/'dist'; calls=[]
        with mock.patch.object(self.build.tropo_roots,'STUDIO_ROOT',str(self.operator)), \
             mock.patch.object(self.build,'step_3c_assert_forward_targets',side_effect=lambda root:calls.append(('forward',root))), \
             mock.patch.object(self.build,'step_10b_assert_shipped_tests_collect',side_effect=lambda root:calls.append(('tests',root))), \
             mock.patch.object(self.build,'step_10_9_candidate_gates',return_value=self.binding) as gates, \
             mock.patch.object(self.build,'_write_publish_pending_marker') as marker, \
             contextlib.redirect_stdout(io.StringIO()):
            result=self.build._reuse_candidate_box(self.out,'9.9.9',build_dir,dist,'act',source_root=self.source)
            self.assertEqual(self.build.tropo_roots.STUDIO_ROOT,str(self.operator))
        self.assertEqual(result['source_binding'],self.binding)
        self.assertEqual(result['operator_root'],str(self.operator))
        self.assertEqual(result['source_commit'],self.head)
        self.assertEqual((dist/'tropo-os-v9.9.9.zip').read_bytes(),(self.out/self.cbox.ARCHIVE_NAME).read_bytes())
        self.assertEqual([c[0] for c in calls],['forward','tests'])
        self.assertEqual(gates.call_args.kwargs['source_root'],self.source)
        marker.assert_called_once_with('9.9.9')

    def test_candidate_gate_context_rows_and_outer_claim_share_exact_binding(self):
        preflight=self.build._load_release_preflight(); registry=preflight.build_registry()
        outcomes=[preflight.GateOutcome(g.gate_id,preflight.VERDICT_PASS,'fixture')
                  for g in registry.gates_for_phase('candidate')]
        context={'source_tree':str(self.source),'tree_commit':self.head,
                 'extracted_tree':str(self.out/'box'),'source_binding':self.binding}
        with mock.patch.object(self.build,'_load_release_preflight',return_value=preflight), \
             mock.patch.object(preflight,'build_registry',return_value=registry), \
             mock.patch.object(registry,'run_phase',return_value=outcomes), \
             mock.patch.object(preflight.gate_inputs,'build_context',return_value=context) as make, \
             mock.patch.object(self.build,'_release_run_identity',return_value=(None,'plan','run')), \
             mock.patch.object(self.build,'_release_run_folder',return_value=None), \
             mock.patch.object(self.build.tropo_roots,'STUDIO_ROOT',str(self.operator)), \
             contextlib.redirect_stdout(io.StringIO()):
            got=self.build.step_10_9_candidate_gates(self.out/'box','act',self.tmp/'dist',version_string='9.9.9',source_root=self.source)
        self.assertEqual(got,self.binding)
        self.assertEqual(make.call_args.args[:2],(self.operator,'plan'))
        self.assertEqual(make.call_args.kwargs['source_root'],self.source)
        claims=json.loads((self.tmp/'dist'/self.build.PRE_SEAL_CLAIMS_FILENAME).read_text())
        self.assertEqual(claims['source_binding'],self.binding)
        self.assertTrue(claims['outcomes'])
        self.assertTrue(all(r['source_binding']==self.binding for r in claims['outcomes']))


    def test_native_candidate_event_preserves_every_reuse_binding_field(self):
        runtime=mock.Mock()
        runtime.read_vault_entry.return_value={'frontmatter':{'run_folder':'run'}}
        runtime.read_events.return_value=[]
        runtime.make_event.side_effect=lambda *a,**k:{'data':k['data']}
        identity=SimpleNamespace(run_uid='run',activation_uid='act',binding=lambda:{'run_uid':'run'})
        reused={'archive':'archive.zip','archive_sha256':'a'*64,'manifest':'manifest.json',
                'source_binding':self.binding,'source_root':str(self.source),
                'source_commit':self.head,'operator_root':str(self.operator),
                'operator_commit':'b'*40}
        with mock.patch.object(self.build,'_load_pipeline_runtime',return_value=runtime), \
             mock.patch.object(self.build,'_refresh_run_state'), \
             mock.patch.object(self.build.tropo_roots,'STUDIO_ROOT',str(self.operator)), \
             contextlib.redirect_stdout(io.StringIO()):
            self.build.stage6_freeze_package(identity,self.out/self.cbox.ARCHIVE_NAME,'9.9.9',reused=reused)
        self.assertEqual(runtime.make_event.call_args.kwargs['data']['reused_candidate_archive'],reused)
        self.assertEqual(runtime.append_event.call_args.args[0],self.operator/'run')


    def test_same_archive_retry_requires_same_explicit_source_binding(self):
        runtime=mock.Mock();runtime.read_vault_entry.return_value={'frontmatter':{'run_folder':'run'}}
        runtime.read_events.return_value=[]
        identity=SimpleNamespace(run_uid='run',activation_uid='act')
        archive=self.out/self.cbox.ARCHIVE_NAME
        digest=self.build.release_package.hash_final_zip(archive)
        for binding in (None,dict(self.binding,metadata_sha256='d'*64),self.binding):
            existing={'candidate_sha256':digest,'reused_candidate_archive':{'source_binding':binding}}
            with mock.patch.object(self.build,'_load_pipeline_runtime',return_value=runtime), \
                 mock.patch.object(self.build.release_package,'active_candidate',return_value=existing), \
                 contextlib.redirect_stdout(io.StringIO()):
                if binding==self.binding:
                    self.assertEqual(self.build.stage6_freeze_package(identity,archive,'9.9.9',
                        reused={'source_binding':self.binding}),digest)
                else:
                    with self.assertRaises(self.build.release_package.PackageRefusal):
                        self.build.stage6_freeze_package(identity,archive,'9.9.9',reused={'source_binding':self.binding})
        with mock.patch.object(self.build,'_load_pipeline_runtime',return_value=runtime), \
             mock.patch.object(self.build.release_package,'active_candidate',return_value={'candidate_sha256':digest}), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.build.stage6_freeze_package(identity,archive,'9.9.9'),digest)
        runtime.append_event.assert_not_called()


    def test_main_changelog_uses_candidate_source_before_operator_mutation(self):
        argv=['build','--target','9.9.9','--candidate-source-root',str(self.source),
              '--reuse-candidate-box',str(self.out)]
        with mock.patch.object(sys,'argv',argv), \
             mock.patch.object(self.build.tropo_roots,'STUDIO_ROOT',str(self.operator)), \
             mock.patch.object(self.build,'check_changelog',side_effect=RuntimeError('stop before build')) as check, \
             mock.patch.object(self.build,'stage6_package_authority') as authority, \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError,'stop before build'):
            self.build.main()
        self.assertEqual(check.call_args.args,('9.9.9',self.source/'CHANGELOG.md'))
        authority.assert_not_called()


if __name__=='__main__': unittest.main()
