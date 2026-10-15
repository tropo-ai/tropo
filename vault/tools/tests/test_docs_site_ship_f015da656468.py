#!/usr/bin/env python3
"""test_docs_site_ship_f015da656468.py — the docs ship in every box unchanged, the Handbook retires,
and the compaction page is a trigger surface.

Pairs dev-spec f015da656468 (AC8, AC9, AC12) and test-spec f01578028a3f. Written by talos-t101.

  ShipSelection     AC8, selection half: the real ship list (tropo-ship-list.py) at the tested
                    commit selects the navigation document and every docs article SHIP-AS-IS at
                    their own vault/files paths. Uncontrolled by design: it reads the real tree.
  BoxBodyUnchanged  AC8, sanitiser half: the box build's own Step 10 runs on copies of every docs
                    source and changes none of them, while a fixture carrying "development dogfood" does
                    change (the step ran). Every STEP10_REPLACEMENTS pattern is in the docs
                    boundary's refusal list (tropo-app/lib/docs-refusals.json), so a phrase added
                    to the box sanitiser turns this red until the docs refuse it too.
  HandbookRetired   AC9: c92ae197 archived, superseded by the navigation, no longer ship; its history
                    copy matches the Handbook's last written bytes; the Studio Map resources name the
                    documentation; the Map render and the boot derivations are fresh; no shipped file
                    names the Handbook as current outside an explicit list of history lines.
  CompactionTrigger AC12: the compaction page quotes TRIGGER_LINE, is a declared markdown surface,
                    and the validator's trigger check names no finding for it.

ROOT is this file's Studio (parents[3]), so tests/mutate_docs_gate_f015da656468.py can run these
classes inside a throwaway copy of the Studio subset they read (Contract 13).
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

NAV_UID = "f015e2d4c58d"
REFUSALS = ROOT / "tropo-app" / "lib" / "docs-refusals.json"
COMPACTION_PAGE = "vault/files/my-ai-session-was-compacted-f015c99b27b1.md"
HANDBOOK_UID = "c92ae197"
HANDBOOK_SOURCE = "library/the-tropo-handbook.md"
HISTORY_COPY = "library/handbook-history/the-tropo-handbook.md"
MAP_RESOURCES = "vault/templates/root-docs/studio-map-resources.md"
UID_FILE_RE = re.compile(r"(?:^|-)(f015[0-9a-f]{8}|[0-9a-f]{8})\.md$")
HANDBOOK_NAMED = re.compile(r"c92ae197|the-tropo-handbook\.md|\btropo handbook\b", re.I)

#: AC9's explicit list: shipped lines that name the Handbook as HISTORY, not as current. Each entry
#: is (path, a substring of the line). A hit outside this list fails, and an entry that matches no
#: line fails too, so the list cannot quietly go stale.
HANDBOOK_HISTORY_LINES = [
    ("vault/files/1aba710c.md", "v1.4 → v1.6 catch-up"),
    ("vault/files/1aba710c.md", "v1.7 ship: NEW how-tropo-subsystems-work.md"),
    ("vault/files/fbb13cca.md", "| 1.0.2 | 2026-04-27 |"),
    ("vault/files/f87e33f0.md", "Tropo Handbook (c92ae197) body sweep (7 → 0)"),
    # The reverse link tropo-archive writes on a successor (supersedes), per orpheus-o42's archive of
    # c92ae197 at 823d0f149: a relation to the retired record, not a claim that it is current.
    ("vault/files/tropo-docs-navigation-f015e2d4c58d.md", "- c92ae197"),
]

#: The shipped Architecture Review at its stable path (dev-spec f01513370a02). Its v5 edition had one
#: history line naming the Handbook (a count of vault/files "at `26be7d6f2`" beside a symlink to it);
#: v6 names the Handbook on no line, so it needs no exemption. The scan must still have READ it: a
#: Review missing from the ship list would pass the scan by never being looked at.
REVIEW = "docs/architecture-review/tropo-l1-architecture-review.md"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def split_frontmatter(text: str) -> tuple[dict, str]:
    m = re.match(r"---\n(.*?)\n---(?:\n|$)", text, re.S)
    if not m:
        return {}, text
    return (yaml.safe_load(m.group(1)) or {}), text[m.end():]


def vault_file_for(uid: str) -> str:
    names = [p.name for p in (ROOT / "vault" / "files").iterdir() if (m := UID_FILE_RE.search(p.name)) and m.group(1) == uid]
    if len(names) != 1:
        raise AssertionError(f"{uid}: {len(names)} files in vault/files claim it ({names})")
    return f"vault/files/{names[0]}"


def docs_sources() -> list[tuple[str, str]]:
    """(uid, Studio-relative path) for the navigation document and every page it lists."""
    nav_rel = vault_file_for(NAV_UID)
    fm, _ = split_frontmatter((ROOT / nav_rel).read_text(encoding="utf-8"))
    uids = [str(fm["docs_home"])]
    for section in fm["docs_nav"]:
        uids += [str(p["uid"]) for p in section["pages"] if "uid" in p]
    return [(NAV_UID, nav_rel)] + [(uid, vault_file_for(uid)) for uid in uids]


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, check=True).stdout.strip()


@lru_cache(maxsize=1)
def ship_rows() -> tuple[dict, ...]:
    """The real packing list at the tested commit, from the tool the box assembly consumes."""
    commit = _git("rev-parse", "HEAD")
    git_dir = _git("rev-parse", "--path-format=absolute", "--git-common-dir")
    with tempfile.TemporaryDirectory(prefix="docs-ship-rows-") as tmp:
        out = Path(tmp) / "rows.jsonl"
        subprocess.run(
            [sys.executable, str(TOOLS / "tropo-ship-list.py"), commit, "--out", str(out), "--repo", git_dir],
            cwd=str(ROOT), capture_output=True, text=True, check=True, timeout=600,
        )
        return tuple(json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip())


class ShipSelection(unittest.TestCase):
    def test_navigation_and_every_docs_article_ship_as_is_at_their_own_paths(self):
        rows = ship_rows()
        sources = docs_sources()
        self.assertGreaterEqual(len(sources), 2, "the navigation lists no pages")
        for uid, rel in sources:
            with self.subTest(uid=uid):
                mine = [r for r in rows if r.get("uid") == uid]
                self.assertEqual(len(mine), 1, f"{uid} appears {len(mine)} times in the ship list")
                self.assertEqual(mine[0]["from"], rel)
                self.assertEqual(mine[0]["to"], rel)
                self.assertEqual(mine[0]["verdict"], "SHIP-AS-IS")


def changed_by_sanitiser(box: Path, originals: dict[str, bytes]) -> set[str]:
    """The copies whose bytes Step 10 changed."""
    changed = set()
    for rel, before in originals.items():
        if (box / rel).read_bytes() != before:
            changed.add(rel)
    return changed


class BoxBodyUnchanged(unittest.TestCase):
    FIXTURE = "vault/files/fixture-dogfood-f015a0000099.md"

    def setUp(self):
        self.builder = _load("docs_ship_builder_under_test", TOOLS / "tropo-build-release.py")
        self.builder.DRY_RUN = False
        leg = self.builder._load_vault_lib("docs_ship_template_leg", "template_leg.py")
        self.box = Path(tempfile.mkdtemp(prefix="docs-box-")).resolve()
        self.addCleanup(shutil.rmtree, self.box, True)
        # Contract 13: Step 10's template-leg pass reads vault/capsules and raises TemplateLegError
        # on a bare directory, so the fixture carries a real capsule, its template and a registry.
        (self.box / "vault" / "files").mkdir(parents=True)
        (self.box / "vault" / "capsules" / "templates").mkdir(parents=True)
        for rel in ("vault/capsules/tropo-list.capsule.md", "vault/capsules/templates/list.template.md"):
            shutil.copyfile(ROOT / rel, self.box / rel)
        (self.box / "vault/capsules/mint-registry.json").write_bytes(leg.build_mint_registry_bytes(self.box))
        self.originals: dict[str, bytes] = {}
        for _uid, rel in docs_sources():
            data = (ROOT / rel).read_bytes()
            (self.box / rel).write_bytes(data)
            self.originals[rel] = data
        fixture = b"---\nuid: 'f015a0000099'\ntype: kb-article\nextraction_scope: ship\n---\n\nthe development dogfood run.\n"
        (self.box / self.FIXTURE).write_bytes(fixture)
        self.originals[self.FIXTURE] = fixture

    def test_step10_changes_no_docs_source_and_does_change_the_fixture(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.builder.step_10_sanitize_argo_identity(str(self.box))
        self.assertEqual(changed_by_sanitiser(self.box, self.originals), {self.FIXTURE})

    def test_every_step10_pattern_is_refused_by_the_docs_boundary(self):
        refusals = json.loads(REFUSALS.read_text(encoding="utf-8"))
        have = {(p["source"], p["flags"]) for p in refusals["box_sanitiser"]["patterns"]}
        self.assertGreater(len(self.builder.STEP10_REPLACEMENTS), 0)
        for pattern, _replacement in self.builder.STEP10_REPLACEMENTS:
            with self.subTest(pattern=pattern.pattern):
                self.assertIn((pattern.pattern, "i" if pattern.flags & re.I else ""), have)


class HandbookRetired(unittest.TestCase):
    def test_handbook_record_archived_superseded_and_not_shipped(self):
        fm, _ = split_frontmatter((ROOT / "vault" / "files" / f"{HANDBOOK_UID}.md").read_text(encoding="utf-8"))
        self.assertEqual(fm.get("state"), "archived")
        self.assertEqual(str(fm.get("superseded_by")), NAV_UID)
        self.assertNotEqual(fm.get("extraction_scope"), "ship")
        reasons = []
        for stream in (ROOT / "vault" / "events").rglob("*.jsonl"):
            for line in stream.read_text(encoding="utf-8", errors="replace").splitlines():
                if HANDBOOK_UID not in line or "tropo.entry.archived" not in line:
                    continue
                event = json.loads(line)
                data = event.get("data") or {}
                if event.get("type") == "tropo.entry.archived" and data.get("uid") == HANDBOOK_UID and str(data.get("reason") or "").strip():
                    reasons.append(data["reason"])
        self.assertTrue(reasons, "no tropo.entry.archived event with a reason for c92ae197")

    def test_history_copy_matches_the_handbooks_last_bytes_and_says_why(self):
        base = _git("log", "-1", "--format=%H", "--diff-filter=AM", "--", HANDBOOK_SOURCE)
        self.assertTrue(base, f"no commit ever wrote {HANDBOOK_SOURCE}")
        base_bytes = subprocess.run(["git", "show", f"{base}:{HANDBOOK_SOURCE}"], cwd=str(ROOT), capture_output=True, check=True).stdout
        _base_fm, base_body = split_frontmatter(base_bytes.decode("utf-8"))
        fm, body = split_frontmatter((ROOT / HISTORY_COPY).read_text(encoding="utf-8"))
        self.assertEqual(body, base_body)
        for key in ("retired_from", "retired_at", "retired_by", "reason"):
            self.assertTrue(str(fm.get(key) or "").strip(), f"the history copy lacks {key}")

    def test_studio_map_resources_name_the_documentation_not_the_handbook(self):
        text = (ROOT / MAP_RESOURCES).read_text(encoding="utf-8")
        self.assertIsNone(HANDBOOK_NAMED.search(text), "the Studio Map resources still name the Handbook")
        self.assertRegex(text, re.compile(r"tropo documentation", re.I))

    def test_map_fresh_and_boot_derivations_fresh(self):
        r = subprocess.run([sys.executable, str(TOOLS / "tropo-render-studio-map.py"), "--check-stale"], cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("STALE", r.stdout)
        validator = _load("docs_ship_validator", TOOLS / "tropo-validate.py")
        findings, _checked, defects = validator.check_boot_derivation_fresh(ROOT)
        self.assertEqual(defects, 0, findings)

    def test_no_shipped_file_names_the_handbook_as_current(self):
        offenders, used, scanned = [], set(), set()
        for row in ship_rows():
            rel = row["from"]
            if rel == f"vault/files/{HANDBOOK_UID}.md":
                continue  # the record itself: the first test proves it no longer ships
            path = ROOT / rel
            if not path.is_file():
                continue
            scanned.add(rel)
            for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if not HANDBOOK_NAMED.search(line):
                    continue
                exempt = [i for i, (p, s) in enumerate(HANDBOOK_HISTORY_LINES) if p == rel and s in line]
                if exempt:
                    used.update(exempt)
                else:
                    offenders.append(f"{rel}:{n}: {line.strip()[:120]}")
        self.assertIn(REVIEW, scanned, "the shipped Architecture Review was not among the files scanned")
        self.assertEqual(offenders, [], "shipped lines name the Handbook as current")
        unused = [HANDBOOK_HISTORY_LINES[i] for i in range(len(HANDBOOK_HISTORY_LINES)) if i not in used]
        self.assertEqual(unused, [], "history exemptions that match no shipped line; remove them")


class CompactionTrigger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cc = _load("docs_ship_compact_continue", TOOLS / "tropo-compact-continue.py")
        cls.validator = _load("docs_ship_validator_trigger", TOOLS / "tropo-validate.py")

    def test_page_carries_trigger_line(self):
        text = (ROOT / COMPACTION_PAGE).read_text(encoding="utf-8")
        norm = self.validator._normalize_trigger_text
        self.assertIn(norm(self.cc.TRIGGER_LINE), norm(text))

    def test_page_is_a_declared_markdown_surface(self):
        self.assertEqual(self.cc.TRIGGER_SURFACES.get(COMPACTION_PAGE), "markdown")

    def test_validator_names_no_finding_for_the_page(self):
        findings, checked, _defects = self.validator.check_compact_continue_trigger_copy(ROOT)
        self.assertGreater(checked, 0)
        self.assertEqual([f for f in findings if COMPACTION_PAGE in f], [])


if __name__ == "__main__":
    unittest.main()
