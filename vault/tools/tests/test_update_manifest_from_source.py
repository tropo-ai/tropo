#!/usr/bin/env python3
"""f01509d2252a AC10: the update list is generated from source.

Every run here is the production entry point, `tropo-generate-update-manifest.py`
as a subprocess, inside a scratch studio that holds the tool, its two library
modules and release entries, and no `vault/00-index.jsonl` or
`00-archive-index.jsonl` at all. A generator that still read the index would find
nothing there and name no current release, so each assertion on `current` is also
the control for the mechanism.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]
REAL_FILES = TOOLS.parent / "files"
INDEXES = ("00-index.jsonl", "00-archive-index.jsonl")


def _entry(version, status, *, state="active", scope="ship", uid="e0000001"):
    return (f"---\nuid: '{uid}'\ntype: release\ntitle: 'Tropo-OS v{version}'\n"
            f"description: 'Release ''{version}'' notes'\nrelease_version: '{version}'\n"
            f"status: {status}\nstate: {state}\nextraction_scope: {scope}\n---\n\nBody.\n")


class ScratchStudio:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".tropo").mkdir()
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)
        lib = self.root / "vault" / "tools" / "lib"
        lib.mkdir(parents=True)
        self.tool = self.root / "vault" / "tools" / "tropo-generate-update-manifest.py"
        shutil.copy2(TOOLS / self.tool.name, self.tool)
        # The generator's by-path lib helpers; private_scope.py since f015064996f3 (the
        # catalog leaves out a release record of either private spelling).
        for name in ("tropo_roots.py", "fast_yaml.py", "private_scope.py"):
            shutil.copy2(TOOLS / "lib" / name, lib / name)

    def run(self):
        for name in INDEXES:
            assert not (self.root / "vault" / name).exists(), f"{name} exists in the scratch studio"
        out = self.root / "manifest.json"
        env = dict(os.environ, NEXT_PUBLIC_SUPABASE_URL="https://example.supabase.co")
        result = subprocess.run([sys.executable, str(self.tool), "--out", str(out)],
                                cwd=str(self.root), env=env, capture_output=True, text=True,
                                timeout=120)
        if result.returncode != 0:
            raise AssertionError(f"generator exit {result.returncode}: {result.stderr}")
        return json.loads(out.read_text(encoding="utf-8")), result.stderr


class UpdateManifestFromSource(unittest.TestCase):
    def setUp(self):
        self.studio = ScratchStudio()
        self.addCleanup(self.studio.tmp.cleanup)

    def test_discriminators_and_archive_from_front_matter(self):
        files = self.studio.files
        (files / "a1.md").write_text(_entry("1.1.0", "shipped", state="archived", uid="a1"))
        (files / "a2.md").write_text(_entry("1.2.0", "shipped", uid="a2"))
        (files / "a3.md").write_text(_entry("1.3.0", "pre-ship", uid="a3"))
        (files / "a4.md").write_text(_entry("9.0.0", "shipped", scope="argo-private", uid="a4"))
        (files / "a5.md").write_text(_entry("mos-v13.0", "shipped", uid="a5"))
        (files / "a6.md").write_text("---\ntype: release\nrelease_version: [unclosed\n---\n")
        manifest, stderr = self.studio.run()
        self.assertEqual(manifest["current"], "1.2.0")
        self.assertEqual([u["version"] for u in manifest["updates"]], ["1.1.0", "1.2.0"])
        self.assertEqual(manifest["updates"][1]["description"], "Release '1.2.0' notes")
        self.assertIn("a6.md", stderr)

    def test_a_flip_in_the_file_is_read_on_the_next_run(self):
        entry = self.studio.files / "b1.md"
        (self.studio.files / "b0.md").write_text(_entry("1.0.0", "shipped", uid="b0"))
        entry.write_text(_entry("1.1.0", "pre-ship", uid="b1"))
        self.assertEqual(self.studio.run()[0]["current"], "1.0.0")
        entry.write_text(_entry("1.1.0", "shipped", uid="b1"))
        self.assertEqual(self.studio.run()[0]["current"], "1.1.0")

    def test_real_release_entries_without_either_index(self):
        copied = 0
        expected = []
        for path in sorted(REAL_FILES.glob("*.md")):
            text = path.read_text(encoding="utf-8", errors="replace")
            match = re.match(r"^---\r?\n(.*?\r?\n)---", text, re.DOTALL)
            if not match or not re.search(r"^type:\s*['\"]?release['\"]?\s*$", match.group(1), re.M):
                continue
            shutil.copy2(path, self.studio.files / path.name)
            copied += 1
            fm = yaml.safe_load(match.group(1))
            version = str(fm.get("release_version") or "").lstrip("v")
            if (fm.get("status") == "shipped" and fm.get("extraction_scope") != "argo-private"
                    and re.fullmatch(r"\d+\.\d+\.\d+", version)):
                expected.append(tuple(int(p) for p in version.split(".")))
        self.assertGreater(copied, 100)
        self.assertTrue((self.studio.files / "72800309.md").is_file())
        manifest, _ = self.studio.run()
        self.assertEqual(manifest["current"], ".".join(map(str, max(expected))))
        self.assertIn("1.84.1", [u["version"] for u in manifest["updates"]])


if __name__ == "__main__":
    unittest.main()
