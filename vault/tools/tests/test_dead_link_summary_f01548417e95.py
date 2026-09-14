#!/usr/bin/env python3
"""A full rebuild reports its dead links once, not once per line.

Task f01548417e95 (v1.97 roadmap C5). On a pristine v1.96.0 box,
`tropo-rebuild-index.py --apply` printed 1,251 lines before the concierge
spoke, 1,188 of them `[WARN] mentions parser: dead link to <uid> found in
<uid>`: prose mentions of Tropo-internal uids the box does not carry. The
index was correct; the front door apologized.

The cure is at the source (shape 1): the mentions parser still drops every
dead link from the graph and a full rebuild still warns, but once, with the
count and the flag that lists every one. Warn-safe (exit 0, never a refusal)
and no signal hidden: `--apply --list-dead-links` prints each source/target
pair in the old line format.

Every test drives the production entry point, `tropo-rebuild-index.py`, as a
subprocess on a fixture Studio.
"""
from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"

LIVE_A = "a1000001"
LIVE_B = "a1000002"
MISSING_1 = "d0000001"
MISSING_2 = "d0000002"

PER_LINE = "] mentions parser: dead link to "
SUMMARY = "[WARN] mentions parser: "


def _record(uid: str, body: str) -> str:
    return (
        "---\n"
        f"uid: '{uid}'\n"
        "type: note\n"
        f"title: Fixture {uid}\n"
        "state: active\n"
        "---\n\n"
        f"{body}\n"
    )


class DeadLinkSummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        (self.root / ".tropo").mkdir()
        (self.root / "vault" / "files").mkdir(parents=True)
        # --apply ends by regenerating the mint registry, which needs the dir.
        (self.root / "vault" / "capsules").mkdir()
        tools = self.root / "vault" / "tools"
        tools.mkdir()
        for name in (
            "tropo-rebuild-index.py",
            "tropo-generate-relations-header.py",
            "tropo-navblock-strip.py",
            "tropo-generate-mint-registry.py",
            "tropo-mint-id.py",
        ):
            shutil.copy2(TOOLS / name, tools / name)
        shutil.copytree(TOOLS / "lib", tools / "lib")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write(self, uid: str, body: str) -> None:
        path = self.root / "vault" / "files" / f"{uid}.md"
        path.write_text(_record(uid, body), encoding="utf-8")

    def _dead_link_fixture(self) -> None:
        # A mentions MISSING_1 twice and MISSING_2 once; B mentions MISSING_1
        # and the live record A. Distinct dead pairs: 3, over 2 targets, found
        # in 2 files. The duplicate A->MISSING_1 is one pair, not two.
        self._write(
            LIVE_A,
            f"See [one](../files/{MISSING_1}.md), again {MISSING_1}.md, "
            f"and [two](../files/{MISSING_2}.md).",
        )
        self._write(
            LIVE_B,
            f"See [gone](../files/{MISSING_1}.md) and [a](../files/{LIVE_A}.md).",
        )

    def _rebuild(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                str(self.root / "vault" / "tools" / "tropo-rebuild-index.py"),
                "--apply",
                "--skip-rehydrate",
                "--no-genesis",
                "--vault-path",
                str(self.root),
                *extra,
            ],
            cwd=self.root,
            text=True,
            capture_output=True,
            check=False,
            timeout=300,
        )

    def _lines(self, result: subprocess.CompletedProcess) -> list[str]:
        return (result.stdout + result.stderr).splitlines()

    def test_full_rebuild_warns_once_with_count_and_lister(self) -> None:
        self._dead_link_fixture()
        result = self._rebuild()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        lines = self._lines(result)

        per_line = [line for line in lines if PER_LINE in line]
        self.assertEqual(per_line, [], output)

        summaries = [line for line in lines if SUMMARY in line]
        self.assertEqual(len(summaries), 1, output)
        summary = summaries[0]
        self.assertIn("3 dead link(s) to 2 uid(s)", summary)
        self.assertIn("found in 2 file(s)", summary)
        self.assertIn("informational", summary)
        self.assertIn(
            "python3 vault/tools/tropo-rebuild-index.py --apply --list-dead-links",
            summary,
        )
        self.assertEqual(sum("[WARN]" in line for line in lines), 1, output)

    def test_list_flag_prints_every_dead_link_pair_then_summary(self) -> None:
        self._dead_link_fixture()
        result = self._rebuild("--list-dead-links")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        lines = self._lines(result)

        per_line = sorted(line.strip() for line in lines if PER_LINE in line)
        self.assertEqual(
            per_line,
            sorted(
                f"[WARN] mentions parser: dead link to {target} found in {src}"
                for src, target in (
                    (LIVE_A, MISSING_1),
                    (LIVE_B, MISSING_1),
                    (LIVE_A, MISSING_2),
                )
            ),
            output,
        )
        summaries = [line for line in lines if SUMMARY in line and PER_LINE not in line]
        self.assertEqual(len(summaries), 1, output)
        self.assertIn("3 dead link(s) to 2 uid(s)", summaries[0])
        self.assertIn("listed above", summaries[0])

    def test_dead_links_stay_out_of_the_graph_live_mentions_stay_in(self) -> None:
        self._dead_link_fixture()
        result = self._rebuild()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with sqlite3.connect(self.root / "vault" / "00-index.sqlite") as conn:
            mentions = set(
                conn.execute(
                    "SELECT src_uid, dst_uid FROM edges WHERE rel = 'mentions'"
                ).fetchall()
            )
        self.assertEqual(mentions, {(LIVE_B, LIVE_A)})

    def test_no_dead_links_prints_no_summary(self) -> None:
        self._write(LIVE_A, f"See [b](../files/{LIVE_B}.md).")
        self._write(LIVE_B, "No links.")
        result = self._rebuild()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertNotIn("mentions parser", output)


if __name__ == "__main__":
    unittest.main()
