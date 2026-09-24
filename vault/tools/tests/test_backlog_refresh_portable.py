#!/usr/bin/env python3
"""The shipped backlog refresh reads any Studio's own ledger, and names what to pass when it has none.

f015c2cefa04 (argus-a194, 2026-09-24): tropo-backlog.py ships by the explicit FILE row in b2e7d4a9 and
takes no default ledger. This module is stdlib unittest so it runs as a plain script inside a copied
box (`python3 test_backlog_refresh_portable.py`); a pytest module run that way executes zero tests and
exits 0. Every case builds a stranger's Studio in a temporary directory and drives the real tool
through --studio. It reads no record of the Studio it sits in.
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tropo-backlog.py"
LEDGER_UID = "c0ffee000001"
REFUSAL = ("tropo-backlog: pass --ledger <uid of your backlog ledger note> "
           "(a governed note whose rows start with a [uid](file) link)")

# Ledger rows (all under one theme), and the index as the stranger's Studio sees it today.
KEPT = "abc000000001"      # open, untouched since the groom: no verdict
EDITED = "abc000000002"    # open, edited after groomed_at: CHANGED
FINISHED = "abc000000003"  # now done: GONE
SHELVED = "abc000000004"   # archived at source, status left open: GONE
VANISHED = "abc000000005"  # no longer in the index: GONE
FRESH = "abc000000006"     # open, not in the ledger: NEW
CLOSED_NEW = "abc000000007"  # done and not in the ledger: not NEW
GROOMED_AT = "2026-03-10"
INDEX = [
    (KEPT, "task", "active", "active", "kept row", "2026-03-01"),
    (EDITED, "design-brief", "design", "active", "edited row", "2026-03-12"),
    (FINISHED, "task", "done", "active", "finished row", "2026-03-11"),
    (SHELVED, "dev-spec", "draft", "archived", "shelved row", "2026-03-05"),
    (FRESH, "task", "new", "active", "a new open record", "2026-03-14"),
    (CLOSED_NEW, "task", "done", "active", "closed and never groomed", "2026-03-14"),
]


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


class PortableBacklogRefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="backlog-refresh-portable-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        files = self.root / "vault" / "files"
        files.mkdir(parents=True)
        body = [
            "---", f"uid: '{LEDGER_UID}'", "type: note", f"groomed_at: '{GROOMED_AT}'", "---", "",
            "# Our backlog", "", "## How to use it", "",
            "| [abc0000000ff](x.md) | a row under a non-theme heading is not a ledger row |", "",
            "## Customer work", "", "| Record | What |", "|---|---|",
        ]
        body += [f"| [{u}]({u}.md) | something |" for u in (KEPT, EDITED, FINISHED, SHELVED, VANISHED)]
        (files / f"our-backlog-{LEDGER_UID}.md").write_text("\n".join(body) + "\n", encoding="utf-8")
        self.index = self.root / "vault" / "00-index.sqlite"
        con = sqlite3.connect(str(self.index))
        con.execute("CREATE TABLE entries (uid TEXT, type TEXT, status TEXT, state TEXT, "
                    "title TEXT, modified TEXT)")
        con.executemany("INSERT INTO entries VALUES (?,?,?,?,?,?)", INDEX)
        con.commit()
        con.close()

    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), "refresh", "--studio", str(self.root), *args],
            capture_output=True, text=True, timeout=30, env=_env())

    def test_the_tool_is_present_beside_this_module(self):
        self.assertTrue(TOOL.is_file(), f"tropo-backlog.py is absent: {TOOL}")

    def test_new_changed_and_gone_against_a_strangers_ledger(self):
        proc = self.run_tool("--ledger", LEDGER_UID, "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        rep = json.loads(proc.stdout)
        self.assertEqual(rep["ledger"], f"vault/files/our-backlog-{LEDGER_UID}.md")
        self.assertEqual(rep["groomed_at"], GROOMED_AT)
        self.assertEqual(rep["ledger_rows"], 5)
        self.assertEqual([r["uid"] for r in rep["new"]], [FRESH])
        self.assertEqual([r["uid"] for r in rep["changed"]], [EDITED])
        self.assertEqual(sorted(r["uid"] for r in rep["gone"]), sorted([FINISHED, SHELVED, VANISHED]))

    def test_the_human_report_names_each_verdict(self):
        proc = self.run_tool("--ledger", LEDGER_UID)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("NEW — open, not in the ledger: 1", proc.stdout)
        self.assertIn("CHANGED — edited after the last groom: 1", proc.stdout)
        self.assertIn("GONE — now terminal, archived or missing: 3", proc.stdout)
        self.assertIn(FRESH, proc.stdout)

    def test_no_ledger_flag_refuses_in_one_sentence(self):
        proc = self.run_tool()
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(proc.stderr.strip().splitlines(), [REFUSAL])
        self.assertEqual(proc.stdout, "")

    def test_an_unknown_ledger_uid_names_where_it_looked(self):
        proc = self.run_tool("--ledger", "c0ffee000099")
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("no ledger record ending in c0ffee000099.md under vault/files/", proc.stderr)

    def test_a_missing_index_names_the_rebuild_command(self):
        self.index.unlink()
        proc = self.run_tool("--ledger", LEDGER_UID)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("vault/00-index.sqlite is absent", proc.stderr)
        self.assertIn("python3 vault/tools/tropo-rebuild-index.py --apply", proc.stderr)


if __name__ == "__main__":
    unittest.main()
