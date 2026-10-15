#!/usr/bin/env python3
"""test_publish_gate_docs_f015da656468.py — the site publish gate refuses a stale docs snapshot.

Pairs dev-spec f015da656468 AC11 part 2 and test-spec f01578028a3f. The docs build records, per
page, the path and sha256 of every source it was built from (tropo-app/scripts/build-docs-content.ts
writes them into docs-manifest.json). tropo-publish-scope-gate.py reads that manifest at the pinned
commit with git only and refuses the publish, naming the page, when a recorded source is missing or
its bytes' sha256 differs, and when the manifest's page list is not exactly the navigation
document's at the pin (empty, partial, duplicated, or disagreeing; metis-g149 and reader 241, evt
1945: an emptied page list once passed as "0 pages checked" beside a populated snapshot).

Every fixture is a THROWAWAY git repo (a real git init, real commits, a real tropo-app/ prefix and a
copy of the real app-ship declaration), run through the real gate end to end: run_gate, which does
the real git subtree split and the real scan. Nothing points at the real Studio.

Controls (test-spec): python3 -B tests/mutate_docs_gate_f015da656468.py --mutation gate-skips-docs
--test tests.test_publish_gate_docs_f015da656468.StaleSnapshotRefused removes the docs rule, and
--mutation coverage-not-bound --test tests.test_publish_gate_docs_f015da656468 makes the gate iterate
the recorded pages only; each must turn its tests red by assertion.
"""
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GATE_PATH = ROOT / "vault" / "tools" / "tropo-publish-scope-gate.py"
REAL_MANIFEST = ROOT / ".tropo" / "app-ship.manifest.md"

_spec = importlib.util.spec_from_file_location("publish_gate_docs_under_test", str(GATE_PATH))
gate = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gate
_spec.loader.exec_module(gate)

HOME = "vault/files/docs-home-f015a0000000.md"
PAGE = "vault/files/page-a-f015a0000001.md"
NAV = "vault/files/tropo-docs-navigation-f015e2d4c58d.md"
SNAPSHOT = "tropo-app/app/(web)/docs-content"
URL = "/docs/guides/page-a"

NAV_BYTES = (
    b"---\nuid: 'f015e2d4c58d'\ntype: document\ndocs_home: f015a0000000\ndocs_nav:\n"
    b"  - title: Guides\n    segment: guides\n    pages:\n      - {uid: f015a0000001, slug: page-a}\n"
    b"---\n\n# Navigation\n"
)


def _git(*args, cwd):
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    assert r.returncode == 0, f"git {args} failed: {r.stderr}"
    return r.stdout.strip()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class DocsGateFixture:
    """A throwaway repo holding a docs home and page, the navigation, and a snapshot built from them.

    `pages` rewrites the manifest's page list (given the two correct records); `with_nav` and
    `with_snapshot` leave the navigation or the snapshot out."""

    def __init__(self, with_snapshot=True, with_nav=True, pages=None):
        self.dir = Path(tempfile.mkdtemp(prefix="docs-gate-"))
        _git("init", cwd=self.dir)
        _git("config", "user.email", "talos@argo.test", cwd=self.dir)
        _git("config", "user.name", "Talos T101", cwd=self.dir)
        _git("config", "commit.gpgsign", "false", cwd=self.dir)
        (self.dir / ".tropo").mkdir()
        shutil.copyfile(REAL_MANIFEST, self.dir / ".tropo" / "app-ship.manifest.md")
        self.write("tropo-app/package.json", b'{"name": "tropo-app"}\n')
        self.home = b"---\nuid: 'f015a0000000'\ntitle: \"Docs\"\n---\n\n# Docs\n\nStart here.\n"
        self.page = b"---\nuid: 'f015a0000001'\ntitle: \"Page A\"\n---\n\n# Page A\n\nA plain paragraph.\n"
        self.nav = NAV_BYTES
        self.write(HOME, self.home)
        self.write(PAGE, self.page)
        if with_nav:
            self.write(NAV, self.nav)
        if with_snapshot:
            nav_source = {"path": NAV, "sha256": _sha(self.nav)}
            records = [
                {"url": "/docs", "file": "f015a0000000.md", "uid": "f015a0000000", "generated": None,
                 "sources": [{"path": HOME, "sha256": _sha(self.home)}, nav_source]},
                {"url": URL, "file": "f015a0000001.md", "uid": "f015a0000001", "generated": None,
                 "sources": [{"path": PAGE, "sha256": _sha(self.page)}, nav_source]},
            ]
            if pages is not None:
                records = pages(records)
            self.write(f"{SNAPSHOT}/f015a0000000.md", b"---\ntitle: \"Docs\"\n---\n\n# Docs\n\nStart here.\n")
            self.write(f"{SNAPSHOT}/f015a0000001.md", b"---\ntitle: \"Page A\"\n---\n\n# Page A\n\nA plain paragraph.\n")
            manifest = {"schema": "tropo.docs-manifest/v1", "count": len(records), "integrity": "fixture",
                        "files": [], "pages": records}
            self.write(f"{SNAPSHOT}/docs-manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())
        self.fresh = self.commit("snapshot built from these sources")

    def write(self, rel, data: bytes):
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def commit(self, msg):
        _git("add", "-A", cwd=self.dir)
        _git("commit", "-m", msg, cwd=self.dir)
        return _git("rev-parse", "HEAD", cwd=self.dir)

    def gate(self, commit):
        # The page scans (f0154be3ef86) come back clean: these cases judge the docs snapshot, and this
        # fixture has no app to build. test_publish_gate_page_scans_f0154be3ef86.py covers the scans.
        clean = gate.SitePayloads(
            privacy={"scan": "privacy", "cases": [{"id": "PR1-a", "passed": True, "findings": [], "routes": ["/"]}]},
            voice={"scan": "voice", "cases": [{"id": "PR2-a", "passed": True, "findings": [], "routes": ["/"]}],
                   "exempt_routes": []},
            checked="page scans: stubbed clean (this fixture has no app to build)",
            routes=["/"],
        )
        return gate.run_gate(self.dir, commit, lambda root, commit, prefix: clean)

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def _fixture(case, **kwargs):
    f = DocsGateFixture(**kwargs)
    case.addCleanup(f.cleanup)
    return f


class FreshSnapshotPasses(unittest.TestCase):
    def test_fresh_snapshot_passes_and_says_what_it_checked(self):
        f = _fixture(self)
        r = f.gate(f.fresh)
        self.assertEqual(r.violations, [])
        self.assertEqual(r.exit_code, gate.EXIT_CLEAN)
        self.assertIn("2 page(s) against the navigation's 2, 4 recorded source(s) checked", r.docs_checked or "")

    def test_no_navigation_and_no_snapshot_is_no_docs_in_words(self):
        f = _fixture(self, with_snapshot=False, with_nav=False)
        r = f.gate(f.fresh)
        self.assertEqual(r.exit_code, gate.EXIT_CLEAN, r.violations)
        self.assertTrue((r.docs_checked or "").startswith("no docs at pinned commit"), r.docs_checked)


class StaleSnapshotRefused(unittest.TestCase):
    def test_changed_source_refused_naming_the_page(self):
        f = _fixture(self)
        f.write(PAGE, f.page + b"\nOne line the snapshot never saw.\n")
        stale = f.commit("edit the page, do not rebuild the snapshot")
        r = f.gate(stale)
        self.assertEqual(r.exit_code, gate.EXIT_VIOLATION)
        named = [v for v in r.violations if v.startswith(f"STALE DOCS PAGE {URL}:") and PAGE in v and "changed" in v]
        self.assertEqual(len(named), 1, r.violations)

    def test_removed_source_refused_naming_the_page(self):
        f = _fixture(self)
        _git("rm", "-q", PAGE, cwd=f.dir)
        stale = f.commit("remove the page, do not rebuild the snapshot")
        r = f.gate(stale)
        self.assertEqual(r.exit_code, gate.EXIT_VIOLATION)
        named = [v for v in r.violations if v.startswith(f"STALE DOCS PAGE {URL}:") and PAGE in v and "missing" in v]
        self.assertEqual(len(named), 1, r.violations)


class CoverageBoundToNavigation(unittest.TestCase):
    def _refused(self, f, *needles):
        r = f.gate(f.fresh)
        self.assertEqual(r.exit_code, gate.EXIT_VIOLATION, r.docs_checked)
        for needle in needles:
            self.assertTrue(any(needle in v for v in r.violations), f"no violation names {needle!r}: {r.violations}")
        return r

    def test_empty_page_list_refused_naming_every_page(self):
        f = _fixture(self, pages=lambda recs: [])
        self._refused(f, "page uid f015a0000000 is in the navigation", "page uid f015a0000001 is in the navigation")

    def test_empty_page_list_with_a_changed_source_refused(self):
        # metis-g149's probe exactly: pages [] beside a changed source once exited 0, "0 page(s) checked".
        f = _fixture(self, pages=lambda recs: [])
        f.write(PAGE, f.page + b"\nChanged after the snapshot.\n")
        stale = f.commit("change a source; the page list is empty")
        r = f.gate(stale)
        self.assertEqual(r.exit_code, gate.EXIT_VIOLATION, r.docs_checked)
        self.assertTrue(any("f015a0000001" in v for v in r.violations), r.violations)

    def test_partial_page_list_refused_naming_the_missing_page(self):
        f = _fixture(self, pages=lambda recs: recs[:1])
        self._refused(f, "page uid f015a0000001 is in the navigation")

    def test_duplicated_page_refused(self):
        f = _fixture(self, pages=lambda recs: recs + [recs[1]])
        self._refused(f, "page uid f015a0000001 is recorded 2 times")

    def test_page_not_in_the_navigation_refused(self):
        def extra(recs):
            rec = dict(recs[1], url="/docs/guides/other", uid="f015a0000009", file="f015a0000009.md")
            return recs + [rec]
        f = _fixture(self, pages=extra)
        self._refused(f, "page /docs/guides/other (uid f015a0000009) is in")

    def test_page_that_does_not_record_the_navigation_refused(self):
        def drop_nav(recs):
            recs[1] = dict(recs[1], sources=[s for s in recs[1]["sources"] if s["path"] != NAV])
            return recs
        f = _fixture(self, pages=drop_nav)
        self._refused(f, f"page {URL} does not record the navigation")

    def test_navigation_listing_pages_without_a_snapshot_refused(self):
        f = _fixture(self, with_snapshot=False)
        self._refused(f, "DOCS NOT BUILT")

    def test_snapshot_without_a_navigation_refused(self):
        f = _fixture(self, with_nav=False)
        self._refused(f, "DOCS WITHOUT NAVIGATION")


class ReadsThePinnedCommit(unittest.TestCase):
    def test_a_later_stale_head_does_not_refuse_the_fresh_pin(self):
        f = _fixture(self)
        f.write(PAGE, f.page + b"\nEdited after the pin.\n")
        f.commit("stale HEAD")
        r = f.gate(f.fresh)
        self.assertEqual(r.exit_code, gate.EXIT_CLEAN, r.violations)


if __name__ == "__main__":
    unittest.main()
