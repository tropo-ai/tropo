#!/usr/bin/env python3
"""Actual backlog/bridge consumers follow extraction, admission and mint authority."""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import governed_path as authority


def load_consumer(filename):
    # Fresh module objects prevent a future-width compiled regex leaking into
    # another test; no production module or authority file is rewritten.
    spec = importlib.util.spec_from_file_location("uid_consumer_" + filename, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def future_authority():
    width = max(authority.UID_SHAPES) + 4
    history = (*authority.MINT_HEX_HISTORY, width)
    shapes = frozenset(history)
    pattern = "|".join("[0-9a-fA-F]{%d}" % n for n in sorted(shapes, reverse=True))
    with mock.patch.multiple(authority, MINT_HEX_HISTORY=history, UID_SHAPES=shapes,
                             MINT_HEX_LEN=width, UID_HEX_PATTERN=pattern):
        yield width


class UIDAuthorityConsumers(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix="uid-authority-consumers-")
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name).resolve()
        (self.root / "vault/files").mkdir(parents=True)
        self.bridge = self.bridge_in_scratch()

    def bridge_in_scratch(self):
        module = load_consumer("tropo-evidence-bridge.py")
        module.STUDIO = str(self.root)
        module.FILES = str(self.root / "vault/files")
        return module

    def ledger(self, module, uids):
        path = self.root / "ledger.md"
        path.write_text("---\ngroomed_at: '2026-09-24'\n---\n## Summary\n"
                        "| [aaaaaaaa](ignored.md) | ignored |\n## Actual theme\n" +
                        "".join(f"| [{uid}]({uid}.md) | row |\n" for uid in uids))
        return module.parse_ledger(path)

    def mint_result(self, module, output, code=0):
        result = subprocess.CompletedProcess([], code, stdout=output, stderr="minter diagnostic")
        with mock.patch.object(module.subprocess, "run", return_value=result) as run:
            try:
                return module._mint()
            finally:
                run.assert_called_once()
                self.assertTrue(run.call_args.args[0][1].endswith("tropo-mint-id.py"))

    def test_backlog_extracts_but_does_not_admit_uppercase(self):
        backlog = load_consumer("tropo-backlog.py")
        valid = ["a" * width for width in sorted(authority.UID_SHAPES)]
        upper = "B" * authority.MINT_HEX_LEN
        match = backlog.ROW.match(f"| [{upper}](evidence.md) |")
        self.assertIsNotNone(match, "shared extraction intentionally includes uppercase")
        self.assertEqual(match.group(1), upper)
        date, rows = self.ledger(backlog, valid + [upper, "c" * 10, "z" * 12])
        self.assertEqual(date, "2026-09-24")
        self.assertEqual(rows, dict.fromkeys(valid, "Actual theme"))
        with self.assertRaisesRegex(SystemExit, "no .* rows under a theme"):
            self.ledger(backlog, [upper, "bad-id"])

    def test_pointer_uid_precedence_and_file_fallback_remain_distinct(self):
        for width in sorted(authority.UID_SHAPES):
            uid = "a" * width
            (self.root / uid).write_text("ordinary same-named file")
            self.assertFalse(self.bridge._resolves(uid), "a valid UID must not fall through to a file")
            (self.root / "vault/files" / f"evidence-{uid}.md").write_text("evidence")
            self.assertTrue(self.bridge._resolves(uid))
        for pointer in ("B" * authority.MINT_HEX_LEN, "c" * 10, "not-a-uid"):
            with self.subTest(pointer=pointer):
                (self.root / "vault/files" / f"evidence-{pointer}.md").write_text("not admissible as UID")
                self.assertFalse(self.bridge._resolves(pointer))
                (self.root / pointer).write_text("actual ordinary file")
                self.assertTrue(self.bridge._resolves(pointer), "invalid UID text retains actual-file fallback")
        evidence = self.root / "evidence.txt"
        evidence.write_text("report")
        self.assertTrue(self.bridge._resolves("evidence.txt"))
        self.assertTrue(self.bridge._resolves(str(evidence)))
        self.assertFalse(self.bridge._resolves("missing.txt"))

    def test_mint_requires_current_lowercase_width_and_successful_process(self):
        current = "a" * authority.MINT_HEX_LEN
        self.assertEqual(self.mint_result(self.bridge, "minter chatter\n" + current + "\n"), current)
        invalid = ["", "B" * authority.MINT_HEX_LEN, "z" * authority.MINT_HEX_LEN, "a" * 10]
        invalid += ["a" * width for width in authority.UID_SHAPES if width != authority.MINT_HEX_LEN]
        for output in invalid:
            with self.subTest(output=output), self.assertRaisesRegex(SystemExit, "could not mint a uid"):
                self.mint_result(self.bridge, output)
        with self.assertRaisesRegex(SystemExit, "minter diagnostic"):
            self.mint_result(self.bridge, current, code=7)

    def test_future_width_backlog_inherits_extraction_and_admission(self):
        old_shapes = authority.UID_SHAPES
        with future_authority() as width:
            backlog = load_consumer("tropo-backlog.py")
            accepted = ["a" * n for n in sorted(authority.UID_SHAPES)]
            _, rows = self.ledger(backlog, accepted + ["B" * width])
            self.assertEqual(rows, dict.fromkeys(accepted, "Actual theme"))
        self.assertEqual(authority.UID_SHAPES, old_shapes)

    def test_future_width_pointer_keeps_uid_lookup_precedence(self):
        with future_authority() as width:
            bridge = self.bridge_in_scratch()
            for n in sorted(authority.UID_SHAPES):
                uid = "d" * n
                (self.root / "vault/files" / f"record-{uid}.md").write_text("evidence")
                self.assertTrue(bridge._resolves(uid))
            uid = "e" * width
            (self.root / uid).write_text("ordinary file must not substitute for governed lookup")
            self.assertFalse(bridge._resolves(uid))

    def test_future_width_mint_changes_while_historical_uids_stay_readable(self):
        previous = authority.MINT_HEX_LEN
        with future_authority() as width:
            bridge = self.bridge_in_scratch()
            self.assertEqual(self.mint_result(bridge, "a" * width), "a" * width)
            for old in authority.UID_SHAPES - {width}:
                self.assertTrue(authority.is_governed_uid_shape("a" * old))
                with self.subTest(old_width=old), self.assertRaises(SystemExit):
                    self.mint_result(bridge, "a" * old)
        self.assertEqual(authority.MINT_HEX_LEN, previous)


if __name__ == "__main__":
    unittest.main()
