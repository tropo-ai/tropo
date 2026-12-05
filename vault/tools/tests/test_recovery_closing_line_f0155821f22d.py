#!/usr/bin/env python3
"""f0155821f22d (part 2, Argus A219's ruling of 24 Oct 2026): the recovery's closing `Retirement:` line says that compaction never
authorizes retirement, instead of pointing at the retirement playbook.

THE DEFECT. `tropo-compact-continue.py` ended its output with `Retirement:    vault/playbooks/e2c7d185.md`. The doctrine digest says an
auto-compact warning "routes here, never to retirement" and that only the principal explicitly ending a session retires an agent. An
agent whose compaction summary named a closing step read that last line as a pointer to the procedure. T120 was preparing to retire
when Mike stopped it (24 Oct 2026). The cure is a printed sentence, not a gate: nothing here refuses anything.

    python3 -B vault/tools/tests/test_recovery_closing_line_f0155821f22d.py

Controls: mutate_recovery_closing_line_f0155821f22d.py.
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_SPEC = importlib.util.spec_from_file_location("cc_closing_line", TOOLS / "tropo-compact-continue.py")
CC = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = CC
_SPEC.loader.exec_module(CC)

PLAYBOOK = "vault/playbooks/e2c7d185.md"


def report() -> str:
    packet = CC.Packet(agent="alice", generation="A1")
    packet.pointers = CC.recovery_pointers("alice", "A1", {"path": "playbook-runs/x"})
    return CC.render_human(packet)


def closing_line() -> str:
    lines = [line for line in report().splitlines() if line.startswith("Retirement:")]
    assert len(lines) == 1, f"expected exactly one Retirement: line, found {len(lines)}"
    return lines[0]


class ClosingLine(unittest.TestCase):
    def test_it_says_compaction_never_authorizes_retirement(self):
        line = closing_line().lower()
        self.assertIn("compaction never authorizes retirement", line)

    def test_it_names_who_does_and_how(self):
        line = closing_line()
        self.assertIn("principal's explicit word", line)
        self.assertIn("quoted", line)
        self.assertIn("this session", line)

    def test_the_playbook_is_named_only_as_what_follows_the_principal_ending_the_session(self):
        line = closing_line()
        self.assertIn(PLAYBOOK, line, "the procedure is still findable")
        self.assertRegex(line, r"(?i)if (mike|the principal) has ended (it|the session)", "and only on that condition")
        self.assertLess(line.index("never authorizes"), line.index(PLAYBOOK), "the rule comes before the pointer")

    def test_it_says_an_offer_or_a_summary_quoting_one_is_not_the_principals_word(self):
        line = closing_line().lower()
        self.assertIn("an offer or a list of options", line)
        self.assertIn("a summary that quotes one", line)

    def test_it_is_no_longer_a_bare_pointer(self):
        for line in report().splitlines():
            self.assertIsNone(re.match(r"^Retirement:\s+vault/playbooks/e2c7d185\.md\s*$", line), "the old bare pointer is back")

    def test_the_pointers_keep_their_old_key_and_gain_the_rule(self):
        pointers = CC.recovery_pointers("alice", "A1", {"path": "playbook-runs/x"})
        self.assertEqual(PLAYBOOK, pointers.get("retirement_playbook"), "consumers of the JSON packet still find the playbook under its key")
        self.assertIn("retirement_rule", pointers, "the rule rides in the packet too")
        self.assertIn("compaction never authorizes retirement", str(pointers.get("retirement_rule")).lower())

    def test_the_line_is_in_the_printed_report_of_a_real_recovery_too(self):
        """The same pointers feed continue and attest, and the report a real run PRINTS ends on the rule, not the bare pointer."""
        sys.path.insert(0, str(TOOLS / "tests"))
        import test_compact_continue as base
        fx = base.ContinueFixture()
        self.addCleanup(fx.close)
        for extra in ((), ("--attest",)):
            proc = subprocess.run([sys.executable, str(fx.root / "vault" / "tools" / "tropo-compact-continue.py"), "--agent", base.SLUG,
                                   "--generation", fx.gen, *extra], cwd=str(fx.root), env=base.fixture_env(), capture_output=True, text=True)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            line = [l for l in proc.stdout.splitlines() if l.startswith("Retirement:")]
            self.assertEqual(1, len(line), proc.stdout[-600:])
            self.assertIn("compaction never authorizes retirement", line[0].lower())
            self.assertNotRegex(line[0], r"^Retirement:\s+vault/playbooks/e2c7d185\.md\s*$")


if __name__ == "__main__":
    unittest.main()
