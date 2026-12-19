"""Tests for tropo-work-record-hygiene.py (f01583a5be60, Mike-directed permanent fix).

The three obligations of the record's Verification section, plus the empty-input
control (f015d7e90844) that is part of the build, not a follow-up:
  must-catch        — all 8 self-contradicting shapes from the 2026-09-20 tree are named
  must-not-overreach — a correctly-closed record and a live open record are NOT named
  empty-input       — a population of zero is exit 4, a verdict distinct from clean (0)
"""

import subprocess
import sys
import textwrap
import unittest
from datetime import date, timedelta
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / 'tropo-work-record-hygiene.py'
STUDIO = Path(__file__).resolve().parents[3]


def rec(uid, **fm):
    lines = ['---', f'uid: {uid}']
    for k, v in fm.items():
        lines.append(f'{k}: {v}')
    lines += ['---', '', f'# {uid}', '']
    return '\n'.join(lines)


class HygieneCheckTest(unittest.TestCase):
    def run_tool(self, root):
        return subprocess.run(
            [sys.executable, str(TOOL), '--root', str(root)],
            capture_output=True, text=True, timeout=120,
            env={'PATH': '/usr/bin:/bin', 'PYTHONPATH': str(STUDIO / 'vault' / 'tools')},
        )

    def fixture(self, records):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix='wrh-test-'))
        files = tmp / 'vault' / 'files'
        files.mkdir(parents=True)
        for name, body in records.items():
            (files / name).write_text(body)
        return tmp

    def test_must_catch_all_eight_shapes(self):
        """The 8 demonstrably-terminal shapes from the 2026-09-20 tree are all named."""
        specs = {f'{u}.md': rec(u, type='dev-spec', status='locked',
                                build_status='mike-signed-accepted',
                                closed_at="'2026-07-30'", state='archived',
                                modified="'2026-08-11'")
                 for u in ('77184178', '8c21f26a', '1a04bf0e')}
        notes = {f'{u}.md': rec(u, type='note', status='active', state='archived',
                                modified="'2026-07-03'")
                 for u in ('71472692', 'c9b8ada1', 'f2aaf3c0', '4496553c', '609f3ff8')}
        out = self.run_tool(self.fixture({**specs, **notes}))
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        for uid in list(specs) + list(notes):
            self.assertIn(uid[:-3], out.stdout, f'{uid} not named')

    def test_must_not_over_reach(self):
        """Correctly-closed and genuinely-live records are not named."""
        fx = self.fixture({
            'closed-ok.md': rec('closed-ok', type='task', status='done',
                                closed_at="'2026-09-01'", state='done',
                                modified="'2026-09-01'"),
            'live.md': rec('live', type='task', status='active', state='active',
                           modified=f"'{(date.today() - timedelta(days=15)).isoformat()}'"),
            # type-native settled statuses are not open claims (archived article ≠ defect)
            'article.md': rec('article', type='kb-article', status='published',
                              state='archived', modified="'2026-08-01'"),
        })
        out = self.run_tool(fx)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn('closed-ok', out.stdout)
        self.assertNotIn('live.md', out.stdout)
        self.assertNotIn('article', out.stdout)
        self.assertIn('0 of 3', out.stdout)  # the success print carries its denominator

    def test_empty_input_is_its_own_verdict(self):
        """Zero population must NOT read as clean — exit 4, distinct print (the
        channel-tier lesson: a loop ran green for months over nothing)."""
        out = self.run_tool(self.fixture({}))
        self.assertEqual(out.returncode, 4, out.stdout + out.stderr)
        self.assertIn('EMPTY-INPUT', out.stdout)
        self.assertNotIn('0 of 0', out.stdout)  # 0-of-0 must never print as clean

    def test_face2_groups_by_owner_with_age(self):
        fx = self.fixture({
            'old.md': rec('old', type='task', status='new', state='active',
                          owner='vela', modified="'2026-05-01'"),
        })
        out = self.run_tool(fx)
        self.assertEqual(out.returncode, 3)
        self.assertIn('owner vela: 1', out.stdout)
        self.assertIn('old', out.stdout)


if __name__ == '__main__':
    unittest.main()
