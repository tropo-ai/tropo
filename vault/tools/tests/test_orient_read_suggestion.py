"""Visible read suggestions never perform pricing, inference or spend on the free path."""
from pathlib import Path
import contextlib
import io
import json
import shlex
import sys
import unittest
from unittest import mock
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'vault/tools')]
from vault.tools.tests.test_orient_completion import TruthfulUsage, TASK, legacy, cli_module

class ReadSuggestion(TruthfulUsage):
    # Reuse fixture only; run named tests below instead of inherited usage tests.
    def test_actual_free_cli_offers_visible_preview_without_pricing_gateway_or_spend(self):
        cli=cli_module();out=io.StringIO()
        with mock.patch.object(cli,'ROOT',self.root), mock.patch.object(cli.vp.ViewerProjection,'from_repo_root',return_value=self.projection), \
             mock.patch.object(cli,'_principals',return_value={}), \
             mock.patch.object(cli,'prepare_read',side_effect=AssertionError('free pricing')), \
             mock.patch.object(cli,'MeteredEdge',side_effect=AssertionError('free edge')), \
             mock.patch('socket.create_connection',side_effect=AssertionError('free gateway')), \
             mock.patch.object(sys,'argv',['tropo-orient.py','--as',legacy.BOB,'--task',TASK,'--packet']), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(),0)
        payload=json.loads(out.getvalue());offer=payload['read_suggestion']
        self.assertEqual(offer['status'],'suggested');self.assertEqual(offer['pricing'],'not_requested')
        self.assertGreater(offer['governed_source_count'],0)
        command=shlex.split(offer['action']['cli_command'])
        self.assertIn('--read',command);self.assertIn('--packet',command);self.assertNotIn('--yes',command)
        self.assertNotIn('--quote-token',command);self.assertEqual(command[command.index('--task')+1],TASK)
        self.assertEqual(payload['observations']['model_calls'],0)
        self.assertEqual(self.events(),[])
        self.assertFalse((self.root/'vault/loop-runs/.model-spend').exists())
        # Execute the supplied preview command through the actual CLI, with only
        # fixture-root/principal authority supplied; pricing is now explicitly chosen.
        argv=command[2:];out=io.StringIO()
        with mock.patch.object(cli,'ROOT',self.root),mock.patch.object(cli,'FILES',self.root/'vault/files'), \
             mock.patch.object(cli.vp.ViewerProjection,'from_repo_root',return_value=self.projection),mock.patch.object(cli,'_principals',return_value={}), \
             mock.patch.object(cli,'MeteredEdge',side_effect=AssertionError('unapproved edge')),mock.patch('socket.create_connection',side_effect=AssertionError('unapproved gateway')), \
             mock.patch.object(sys,'argv',['tropo-orient.py',*argv]),contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(),0)
        preview=json.loads(out.getvalue());self.assertIn('read_preview',preview);self.assertNotIn('read',preview)
        self.assertTrue(preview['read_preview']['quote_token'])
        self.assertFalse((self.root/'vault/loop-runs/.model-spend').exists())
        out=io.StringIO()
        with mock.patch.object(cli,'ROOT',self.root),mock.patch.object(cli.vp.ViewerProjection,'from_repo_root',return_value=self.projection), \
             mock.patch.object(cli,'_principals',return_value={}),mock.patch.object(cli,'prepare_read',side_effect=AssertionError('free pricing')), \
             mock.patch('socket.create_connection',side_effect=AssertionError('free gateway')), \
             mock.patch.object(sys,'argv',['tropo-orient.py','--as',legacy.BOB,'--task',TASK,'--current']),contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(),0)
        self.assertTrue(out.getvalue().startswith('## Optional model-assisted reading'))

    def test_unmatched_empty_and_excluded_context_get_no_false_offer(self):
        for args in [('--question','no-such-phrase-zzzz'),('--task',TASK,'--k','0'),('--task',TASK,'--k','0','--exclude-uid',TASK)]:
            result=self.cli(*args,'--packet');offer=result['read_suggestion']
            self.assertEqual(offer['status'],'not_offered',result)
            self.assertIsNone(offer['action']);self.assertEqual(offer['governed_source_count'],0)
        self.assertEqual(self.events(),[])

    def test_human_feed_and_board_show_suggestion_and_empty_mode_does_not(self):
        cli=cli_module();packet=self.packet(k=2)
        args=type('Args',(),dict(boot=False,task=TASK,question=None,as_agent=legacy.BOB,k=2,body_budget=400000,
            terms='quartz',include_uid=[],exclude_uid=[],history=False,ranking_time=None,reach_source=None,draw_budget=None))()
        suggestion=cli.model_read_suggestion(args,legacy.BOB,packet=packet)
        from lib.orient_context import compatibility_answer
        answer=compatibility_answer(packet);answer['read_suggestion']=suggestion
        with mock.patch.object(cli,'ROOT',self.root),mock.patch.object(cli,'FILES',self.root/'vault/files'), \
             mock.patch.object(cli.vp.ViewerProjection,'from_repo_root',return_value=self.projection), \
             mock.patch.object(cli,'_all_records',return_value={row['uid']:row for row in self.records}):
            legacy_offer=cli.model_read_suggestion(args,legacy.BOB,answer=answer)
        self.assertEqual(legacy_offer['status'],'suggested')
        self.assertIn('--json',shlex.split(legacy_offer['action']['cli_command']))
        self.assertIn('Optional model-assisted reading',cli.render_text(answer))
        self.assertIn('data-orient-read-suggestion',cli.render_board(answer))

if __name__=='__main__':
    names=['test_actual_free_cli_offers_visible_preview_without_pricing_gateway_or_spend',
           'test_unmatched_empty_and_excluded_context_get_no_false_offer',
           'test_human_feed_and_board_show_suggestion_and_empty_mode_does_not']
    result=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(ReadSuggestion(name) for name in names))
    raise SystemExit(not result.wasSuccessful())
