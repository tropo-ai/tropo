#!/usr/bin/env python3
"""`ingest` reports every index row the sealed writer refused, by name, in its exit code.

Task f015e7123ab1 (L1), fix 4: MindBridge's ingest side-finding (a), built in their
``9d1cb10`` (``_INDEX_ROW_REFUSALS``, ``index_rows_unwritten``) and re-derived here.

The defect this pins: ``cmd_ingest`` runs each new file's ``create-sidecar`` with
stdout and stderr captured into a buffer and then drops the buffer. Once index rows
go through the sealed writer (fix 1), a refusal is warn-safe: the sidecar and entry
are written, the row is not, and a WARN is printed. Inside ingest that WARN went
into the dropped buffer, so the sweep reported success over rows that never landed.
MindBridge's version reported the count and the first reason, and exited 0; the L1
brief asks for every refused row by name and an exit code that reflects it.

Fixture: a sealed index whose seal is then broken by a raw append (the state every
plain import left behind before fix 1), and a folder of two new files. Ingest
writes three rows (the folder mirror and two projections); the sealed writer refuses
all three.

* **JSON names every refused row** dies if refusals are dropped, counted only, or
  not attributed to the file whose import produced them;
* **text names every refused row** dies if the human summary keeps only a count or
  the first reason;
* **the CLI exit code reflects it** dies if ingest still exits 0 over unwritten rows;
* **the create-sidecar warning reaches stderr** dies if the captured output is still
  discarded;
* **a clean ingest reports none and exits 0** is the control: the report must not
  fire on a healthy index.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import index_surfaces  # noqa: E402

SPEC = importlib.util.spec_from_file_location(
    "tropo_import_walker_ingest_refusal_contract",
    TOOLS / "tropo-import-walker.py",
)
WALKER = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = WALKER
SPEC.loader.exec_module(WALKER)

FILES = ("alpha.md", "beta.md")
FOLDER = "Board pack"


def _make_studio(root: Path, *, break_seal: bool) -> None:
    (root / ".tropo-studio").mkdir()
    vault = root / "vault"
    (vault / "files").mkdir(parents=True)
    seed = {
        index_surfaces.CURRENT_INDEX_NAME: {"uid": "91c8000000f1", "state": "active"},
        index_surfaces.ARCHIVE_INDEX_NAME: {
            "uid": "91c8000000f2", "state": "archived", "status": "done",
        },
    }
    for name, row in seed.items():
        (vault / name).write_text(json.dumps(row) + "\n")
    index_surfaces.route_record(root, {"uid": "91c8000000ff", "state": "active"})
    if break_seal:
        with (vault / index_surfaces.CURRENT_INDEX_NAME).open("a") as f:
            f.write(json.dumps({"uid": "91c8000000aa", "type": "document"}) + "\n")
    folder = root / "04-external-work" / FOLDER
    folder.mkdir(parents=True)
    for name in FILES:
        (folder / name).write_text(f"{name}\n")


def _ingest_args(**overrides):
    base = dict(root="04-external-work", dry_run=False, json=False, run_uid=None,
                executive="test", mount_uid=None, mount_root=None)
    base.update(overrides)
    return types.SimpleNamespace(**base)


class IngestReportsRefusedRowsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="walker_ingest_refusal_")
        self.addCleanup(self._tmp.cleanup)
        self.studio = Path(self._tmp.name).resolve()

    def _ingest(self, *, break_seal: bool, as_json: bool):
        _make_studio(self.studio, break_seal=break_seal)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = WALKER.cmd_ingest(_ingest_args(json=as_json), self.studio)
        return rc, out.getvalue(), err.getvalue()

    def _sidecar_uids(self) -> dict:
        """file name -> uid the sidecar recorded; the folder marker's uid under ''."""
        import yaml
        uids = {}
        studio_dir = self.studio / "04-external-work" / FOLDER / ".tropo-studio"
        for path in studio_dir.iterdir():
            text = path.read_text(encoding="utf-8")
            front = yaml.safe_load(text[4:text.find("\n---", 4)])
            key = "" if path.name == ".tropo-folder.md" else path.name[: -len(".tropo.md")]
            uids[key] = str(front["uid"])
        return uids

    def test_json_names_every_refused_row_and_the_file_that_produced_it(self):
        rc, out, _err = self._ingest(break_seal=True, as_json=True)
        summary = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(summary["created"], 2, "sidecar creation must not be blocked")
        unwritten = summary["index_rows_unwritten"]
        uids = self._sidecar_uids()
        expected = {
            (uids[""], "project", FOLDER),
            (uids["alpha.md"], "external-artifact", "alpha.md"),
            (uids["beta.md"], "external-artifact", "beta.md"),
        }
        self.assertEqual({(u["uid"], u["type"], u["title"]) for u in unwritten}, expected)
        for row in unwritten:
            with self.subTest(uid=row["uid"]):
                self.assertIn("trusted index-surface metadata", row["reason"])
                self.assertTrue(row["file"].startswith(f"04-external-work/{FOLDER}/"), row)
        self.assertEqual(rc, WALKER.INGEST_EXIT_INDEX_ROWS_UNWRITTEN)
        self.assertNotEqual(rc, 0)

    def test_text_names_every_refused_row(self):
        rc, out, _err = self._ingest(break_seal=True, as_json=False)
        uids = self._sidecar_uids()
        self.assertIn("3 index row(s) NOT written", out)
        for key in ("", "alpha.md", "beta.md"):
            with self.subTest(uid=uids[key]):
                self.assertIn(uids[key], out)
        for title in (FOLDER, "alpha.md", "beta.md"):
            self.assertIn(title, out)
        self.assertIn("tropo-rebuild-index.py --reconcile --apply", out)
        self.assertNotEqual(rc, 0)

    def test_the_create_sidecar_warning_reaches_stderr(self):
        _rc, _out, err = self._ingest(break_seal=True, as_json=True)
        warns = [line for line in err.splitlines() if line.startswith("WARN: index row for ")]
        self.assertEqual(len(warns), 3, err)

    def test_the_cli_exit_code_reflects_unwritten_rows(self):
        _make_studio(self.studio, break_seal=True)
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        result = subprocess.run(
            [sys.executable, "-B", str(TOOLS / "tropo-import-walker.py"),
             "--studio-root", str(self.studio), "ingest", "--json", "--executive", "test-owner"],
            text=True, capture_output=True, check=False, env=env,
        )
        self.assertEqual(result.returncode, WALKER.INGEST_EXIT_INDEX_ROWS_UNWRITTEN,
                         result.stdout + result.stderr)
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(len(summary["index_rows_unwritten"]), 3)

    def test_a_clean_ingest_reports_none_and_exits_zero(self):
        rc, out, err = self._ingest(break_seal=False, as_json=True)
        summary = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(summary["created"], 2)
        self.assertEqual(summary["index_rows_unwritten"], [])
        self.assertEqual(rc, 0)
        self.assertNotIn("WARN: index row for", err)


if __name__ == "__main__":
    unittest.main()
