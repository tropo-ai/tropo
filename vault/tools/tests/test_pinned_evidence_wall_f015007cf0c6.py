#!/usr/bin/env python3
"""f015007cf0c6 — the records the event cutover marker pins, and the walls around them.

Every emit verifies the bytes of the records `.tropo/event-streams-v2.enabled` names
(lib/event_identity.load_cutover_marker). An edit to one of them stopped every emit
in the Studio twice, both times on f15a9b85, and both times the first thing that
noticed was somebody else's failed emit. These tests hold the three cheap walls
(argus-a187, 2026-09-19):

  the validator     runs the emit's own check and reports drift as an ERROR with the
                    file and the restore, before anyone's emit fails
  the close tool    refuses to close a pinned record, naming the harm, before it
                    writes a byte (closing means editing the spec)
  the refusal       the emit's own refusal carries the restore, at both sites

The adopted fourth piece warns and continues emitting while the validator still
reports an ERROR until the pinned evidence is restored.

    python3 -m unittest vault.tools.tests.test_pinned_evidence_wall_f015007cf0c6
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parent.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import event_identity  # noqa: E402


def _load(name: str, path: Path, argv0: str = None):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    saved = sys.argv
    sys.argv = [argv0 or path.name]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = saved
    return module


VALIDATE = _load("validate_for_pinned_wall", TOOLS / "tropo-validate.py")
CLOSE = _load("close_dev_for_pinned_wall", TOOLS / "tropo-close-dev.py")


class ValidatorSeesDriftFirst(unittest.TestCase):

    def test_this_studio_reads_intact_and_names_the_pinned_records(self):
        level, line = VALIDATE.check_cutover_evidence_intact(STUDIO)
        self.assertEqual(level, "PASS", line)
        self.assertIn("f15a9b85", line)

    def test_drift_is_an_error_carrying_the_emits_own_words(self):
        """Colliding state: 'intact' and 'the check never ran' would both print nothing
        alarming. The emit's refusal is forced here, and the validator must say ERROR."""
        refusal = RuntimeError("cutover evidence hash mismatch: vault/files/f15a9b85.md"
                               + event_identity.PINNED_EVIDENCE_GUIDANCE)
        with mock.patch.object(event_identity, "load_cutover_marker", side_effect=refusal):
            level, line = VALIDATE.check_cutover_evidence_intact(STUDIO)
        self.assertEqual(level, "ERROR")
        self.assertIn("f15a9b85.md", line)
        self.assertIn("git checkout", line)

    def test_a_studio_without_a_marker_has_nothing_pinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(VALIDATE.check_cutover_evidence_intact(Path(tmp))[0], "INFO")


class CloseRefusesAPinnedRecord(unittest.TestCase):

    def test_the_pinned_set_is_read_from_the_marker(self):
        self.assertEqual(CLOSE.pinned_evidence_uids(STUDIO), {"f15a9b85", "5a195c76", "de9ac53c"})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(CLOSE.pinned_evidence_uids(root), set())
            (root / ".tropo").mkdir()
            (root / ".tropo" / "event-streams-v2.enabled").write_text(json.dumps(
                {"dev_spec_uid": "aaaa1111", "test_spec_uid": "bbbb2222", "audit_uid": "cccc3333"}))
            self.assertEqual(CLOSE.pinned_evidence_uids(root), {"aaaa1111", "bbbb2222", "cccc3333"})

    def test_the_stop_comes_before_any_write(self):
        """Structural, because the real close writes the spec in several places: the stop
        must sit ahead of the first of them. Control: move it below `spec_path =` and
        this goes red."""
        source = (TOOLS / "tropo-close-dev.py").read_text(encoding="utf-8")
        main = source[source.index("def main() -> int:"):]
        self.assertLess(main.index("if spec_uid in pinned_evidence_uids():"),
                        main.index("    spec_path = gp.resolve_governed_path("))


class TheRefusalCarriesTheCure(unittest.TestCase):

    def test_both_refusal_sites_append_the_restore(self):
        source = (TOOLS / "lib" / "event_identity.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("+ PINNED_EVIDENCE_GUIDANCE"), 2)
        self.assertIn("git checkout", event_identity.PINNED_EVIDENCE_GUIDANCE)
        self.assertIn("emit WARNS and keeps writing", event_identity.PINNED_EVIDENCE_GUIDANCE)
        self.assertIn("validator ERRORS", event_identity.PINNED_EVIDENCE_GUIDANCE)

    def test_real_emit_warns_and_writes_while_validator_reports_error(self):
        import test_event_ledger_distributed_identity as fixtures
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = fixtures.DistributedEventIdentityTests._prepare_event_cli_sandbox(self, root)
            pinned = root / "vault/files/f15a9b85.md"
            pinned.write_text(pinned.read_text() + "\nChanged pinned bytes.\n")
            proc = subprocess.run(
                [sys.executable, str(tools / "tropo-emit-event.py"), "--type", "tropo.message.sent",
                 "--source", "/agents/argus", "--as", "argus", "--lifecycle", "evergreen",
                 "--subject", "cdf9b3ad", "--data", '{"body":"still deliver despite evidence drift"}'],
                cwd=root, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("WARN", proc.stderr)
            self.assertIn("git checkout", proc.stderr)
            emitted = json.loads(proc.stdout)
            rows = [json.loads(line) for stream in (root / "vault/events/streams").glob("*.jsonl")
                    for line in stream.read_text().splitlines() if line.strip()]
            self.assertTrue(any(row["event_uid"] == emitted["event_uid"] for row in rows))
            level, message = VALIDATE.check_cutover_evidence_intact(root)
            self.assertEqual(level, "ERROR")
            self.assertIn("git checkout", message)


if __name__ == "__main__":
    unittest.main()
