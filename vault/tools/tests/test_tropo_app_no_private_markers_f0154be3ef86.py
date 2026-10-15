#!/usr/bin/env python3
"""test_tropo_app_no_private_markers_f0154be3ef86.py — no file the website ships carries a private marker.

The publish gate (tropo-publish-scope-gate.py, rule F5) refuses a split in which any scanned file holds
one of the app-ship declaration's hard private markers as a literal string. That rule ran only when
someone published. On 2026-09-30 the first gate run against the real site found the docs site's own test
fixtures carrying two of the markers (`tests/cases/D-docs-build.ts`, `tests/lib/docs-fixture.ts`), which
had been on main since the docs site landed: the publish path was refused and nothing had said so.

This test applies the gate's own rule (its manifest, its scanned extensions, its allowlist) to every
tracked file under tropo-app/ on every suite run, so a marker written into a shipped file is a red test in
the commit that writes it, not a refusal on publish day. It uses the gate's Manifest, not a copy of the
marker list: the declaration is the one home.
"""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GATE_PATH = ROOT / "vault" / "tools" / "tropo-publish-scope-gate.py"

_spec = importlib.util.spec_from_file_location("tropo_app_markers_gate_under_test", str(GATE_PATH))
gate = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gate
_spec.loader.exec_module(gate)


def tracked_app_files():
    out = subprocess.run(["git", "ls-files", "-z", "tropo-app"], cwd=str(ROOT), capture_output=True)
    if out.returncode != 0:
        return None
    return [p for p in out.stdout.decode("utf-8", errors="replace").split("\0") if p]


class NoPrivateMarkerInShippedFiles(unittest.TestCase):
    def test_no_scanned_app_file_holds_a_hard_marker(self):
        files = tracked_app_files()
        if not files:
            self.skipTest("this checkout has no tropo-app/ under git: nothing here ships as the website")
        manifest = gate.load_manifest(ROOT)
        scanned = 0
        hits = []
        for path in files:
            rel = path[len(manifest.prefix) + 1:]
            if not manifest.scanned_extension(rel) or manifest.is_allowlisted(rel):
                continue
            try:
                text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            scanned += 1
            found = [m for m in manifest.content_markers_hard if m in text]
            if found:
                hits.append(f"{path}: {found}")
        # A rule that scanned nothing passes every file; the count is the guard's own subject.
        self.assertGreater(scanned, 100, f"the rule scanned only {scanned} file(s): the check would prove nothing")
        self.assertEqual(hits, [], "shipped files carry the declaration's private markers as literals; "
                                   "build them from parts at run time instead (the gate refuses them):\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
