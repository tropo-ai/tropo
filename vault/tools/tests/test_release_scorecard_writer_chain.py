"""Release measurement through its real writers; only outward boundaries are fakes."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import shutil
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
STUDIO = TOOLS.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(TOOLS))
import test_release_plan_lock_end_to_end as lock_fixture
import test_promote_is_one_gesture as promotion_fixture

pub = promotion_fixture.pub
runtime = promotion_fixture.RUNTIME
release = promotion_fixture.ORCHESTRATOR
lock = lock_fixture.rl


def digest_files(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


class WriterChain(unittest.TestCase):
    def setUp(self):
        self.fixture = lock_fixture.ReleaseLockEndToEnd()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.tmp
        (self.root / "vault/tools").mkdir(parents=True, exist_ok=True)
        # Presence is the lock writer's optional transport discovery. Only the
        # external emit transport is replaced; lock construction and invocation
        # of its scope writer remain production code.
        (self.root / "vault/tools/tropo-emit-event.py").write_text("# fixture transport")
        (self.root / "vault/events/streams").mkdir(parents=True)
        (self.root / ".tropo-studio/telemetry/shards").mkdir(parents=True)
        (self.root / ".tropo-studio/telemetry/shards/fixture.jsonl").write_text("")
        shutil.copyfile(STUDIO / ".tropo/release-refusal-baseline.json",
                        self.root / ".tropo/release-refusal-baseline.json")
        self.output = io.StringIO()
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(contextlib.redirect_stdout(self.output))
        self.stack.enter_context(contextlib.redirect_stderr(self.output))

    def emit_transport(self, command, **kwargs):
        self.assertEqual(Path(command[1]), self.root / "vault/tools/tropo-emit-event.py")
        self.assertEqual(Path(kwargs['cwd']), self.root)
        row = {"type": command[command.index("--type") + 1],
               "time": "2026-01-01T00:00:00Z",
               "data": json.loads(command[command.index("--data") + 1])}
        (self.root / "vault/events/streams/fixture.jsonl").write_text(json.dumps(row) + "\n")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def run_lock(self, remove=False):
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(lock.subprocess, "run", side_effect=self.emit_transport))
            if remove:
                stack.enter_context(patch.object(lock, "_emit_scope_locked"))
            code, message = lock.lock_release_plan("b1a00001", "fixture-principal",
                                                   self.fixture.files, self.fixture.runs)
        self.assertEqual(code, 0, message)
        self.plan = lock.read_entry("b1a00001", self.fixture.files)["frontmatter"]
        self.run_uid = self.plan['release_pipeline_run_uid']
        run_fm = lock.read_entry(self.run_uid, self.fixture.files)['frontmatter']
        self.run = self.root / run_fm['run_folder']
        self.identity = release._identity(self.run)
        # This test does not simulate bootstrap: its output is the prerequisite
        # consumed by the bare producer. Lock->bootstrap itself is exercised by
        # test_release_plan_lock_end_to_end.
        (self.run / "run.state.json").write_text(json.dumps(
            {'activation_uid': self.plan['release_activation_uid'], 'run_status': 'active'}))

    def run_bare(self, remove=None):
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(release, "_chokepoint_mint_uid", return_value="aabbccddeeff"))
            stack.enter_context(patch.object(release, "cmd_status", return_value=0))
            stack.enter_context(patch.object(release, "cmd_fire", return_value=release.EXIT_REFUSED))
            if remove:
                stack.enter_context(patch.object(release, remove))
            release.main(["--vault", str(self.root), "--release-plan-uid", "b1a00001"])

    # run_fire and the five tests that drove pub.cmd_fire into the real-fire scorecard
    # (release_fire_authorized from the publisher's run-journal recorder) left with
    # dev-spec f01509d2252a AC9: fire no longer records into a run, and the scorecard's
    # measurements go on Argus A183's follow-on (ruling 4). The lock and bare producers
    # and the read-only card are still proved below.

    def card(self):
        return release._assemble_real_fire_scorecard(self.identity, self.run, self.root, '9.8.7')

    def test_removing_bare_partial_writer_is_detected(self):
        self.run_lock()
        self.run_bare(remove='_write_scorecard_so_far')
        self.assertFalse((self.run / 'scorecard-so-far.json').exists())

    def test_read_only_cli_never_stamps_or_fires(self):
        self.run_lock()
        self.run_bare()
        before = digest_files(self.root)
        output = io.StringIO()
        with patch.object(release, '_record_orchestrator_invoked', side_effect=AssertionError('stamp')), \
             patch.object(release, '_write_scorecard_so_far', side_effect=AssertionError('write')), \
             patch.object(release, 'cmd_fire', side_effect=AssertionError('fire')), \
             contextlib.redirect_stdout(output):
            self.assertEqual(release.main(['--vault', str(self.root), '--release-plan-uid',
                                           'b1a00001', '--scorecard-only']), 0)
        card = json.loads(output.getvalue())
        self.assertIn('release_fire_authorized', card['gestures']['detail'])
        self.assertEqual(digest_files(self.root), before)

    def test_wrong_run_bus_record_cannot_fill_a_gap(self):
        self.run_lock()
        bus = self.root / 'vault/events/streams/fixture.jsonl'
        row = json.loads(bus.read_text())
        row['data']['pipeline_run_uid'] = 'ffffffffffff'
        bus.write_text(json.dumps(row) + '\n')
        self.run_bare()
        self.assertIsNone(self.card()['timestamps']['scope_locked_at'])
        self.assertIn('release_scope_locked', self.card()['gestures']['detail'])

    def test_legacy_bus_is_read_by_both_readers(self):
        self.run_lock()
        source = self.root / 'vault/events/streams/fixture.jsonl'
        source.rename(self.root / 'vault/events/00-events.jsonl')
        self.run_bare()
        self.assertIsNotNone(self.card()['timestamps']['scope_locked_at'])
        self.assertNotIn('release_scope_locked', self.card()['gestures']['detail'])


class ReceiptMoments(unittest.TestCase):
    def setUp(self):
        import test_release_close_recognition as fixture
        self.fixture_module = fixture
        self.fixture = fixture.CloseRecognition()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.identity = {"pipeline_run_uid": fixture.RUN}

    def test_validated_publication_receipt_supplies_actual_observed_times(self):
        f = self.fixture
        stamps = release._journal_timestamps(f.run, self.identity, f.root)
        self.assertEqual(stamps['primary_live_at'], '2026-09-09T20:00:00Z')
        self.assertEqual(stamps['all_targets_live_at'], '2026-09-09T21:00:00Z')
        # Its timestamp does not turn into a missing human authorization.
        self.assertIsNone(release._human_gesture_moments(
            f.run, self.identity, f.root)['release_fire_authorized'])

    def test_missing_or_other_run_receipt_cannot_supply_completion(self):
        f = self.fixture
        wrong = release._journal_timestamps(f.run, {'pipeline_run_uid': 'ffffffffffff'}, f.root)
        self.assertIsNone(wrong['all_targets_live_at'])
        receipt = f.root / 'vault/events/release-receipts' / (f.sha + '.json')
        receipt.rename(f.root / 'missing-receipt.json')
        absent = release._journal_timestamps(f.run, self.identity, f.root)
        self.assertIsNone(absent['all_targets_live_at'])


if __name__ == '__main__':
    unittest.main()
