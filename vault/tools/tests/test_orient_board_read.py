"""Actual packet CLI and board HTML retain paid results; controlled model only."""
import html
import sys
import unittest
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parents[1])]
from vault.tools.tests import test_ac12_runtime as runtime
from vault.tools.tests.test_orient_completion import cli_module, TASK


class BoardReadTruth(unittest.TestCase):
    def fixture(self):
        fixture=runtime.Artifacts();fixture.setUp();self.addCleanup(fixture.doCleanups)
        return fixture

    def page(self, result):
        return Path(result['observations']['board_written']).read_text()

    def test_approved_packet_board_retains_guarded_read_and_real_spend(self):
        f=self.fixture();preview=f.run_cli('--board')
        self.assertEqual(f.observed,[])
        self.assertIn('No model was called.',self.page(preview))
        result=f.run_cli('--board','--yes','--quote-token',preview['read_preview']['quote_token'])
        page=self.page(result);self.assertEqual(result['read']['status'],'read')
        self.assertEqual(len(f.observed),2)
        self.assertIn('<blockquote>',page)
        self.assertIn(html.escape(result['read']['brief']),page)
        self.assertIn('Captured source context',page)
        self.assertIn(cli_module()._usd(result['read']['spend']['spent_nano_usd']),page)
        self.assertNotIn('No model was called.',page)
        self.assertNotIn('Recency tuning and use capture pending',page)
        self.assertIn('Model read status: read.',page)

    def test_paid_refusal_and_unreconciled_call_keep_result_and_spend(self):
        for mode in ('bad-c2','bad-usage'):
            with self.subTest(mode=mode):
                f=self.fixture();f.mode=mode;preview=f.run_cli('--board')
                result=f.run_cli('--board','--yes','--quote-token',preview['read_preview']['quote_token'])
                page=self.page(result);read=result['read']
                self.assertEqual(read['status'],'refused');self.assertTrue(f.observed)
                self.assertIn(html.escape(read['refusal']),page)
                self.assertIn('Model read status: refused.',page)
                self.assertNotIn('No model was called.',page)
                self.assertIn('Captured source context',page)
                self.assertIn(' '.join(line.strip() for line in cli_module()._spend_lines(read['spend'])),html.unescape(page))
                self.assertNotIn('ORIGINAL_PRIVATE_',page)
                if mode=='bad-usage':self.assertGreater(read['spend']['reserved_nano_usd'],0)
                else:self.assertGreater(read['spend']['spent_nano_usd'],0)

    def test_free_packet_board_and_stale_approval_make_no_model_call(self):
        f=self.fixture()
        free=f.cli('--task',TASK,'--packet','--board')
        self.assertIn('No model was called.',self.page(free))
        self.assertNotIn('Recency tuning and use capture pending',self.page(free))
        stale=f.run_cli('--board','--yes','--quote-token','0'*64)
        self.assertIn('read_preflight_refusal',stale)
        self.assertNotIn('read',stale)
        self.assertEqual(f.observed,[]);self.assertEqual(f.edges,[])
        self.assertIn('No model was called.',self.page(stale))


if __name__=='__main__':unittest.main(verbosity=2)
