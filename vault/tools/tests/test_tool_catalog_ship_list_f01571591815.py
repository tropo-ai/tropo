#!/usr/bin/env python3
"""f01571591815: the tool catalog lists tools by the ship list, not by extraction_scope.

WHAT WENT WRONG. `.tropo/tool-catalog.md` selected tools from the index by `extraction_scope: ship`.
Whether a file ships is the ship manifest's call (`lib/ship_verdict`'s resolver, the one the box
build consumes), and the two readers disagreed: `tropo-check-memory-freshness.py` declares
`extraction_scope: argo-reference` and ships by an explicit FILE row, so it was absent from the
catalog; `tropo-render-studio-map.py` had no tool frontmatter at all, so it had no index row.

THE FIXTURE. A small studio whose index and ROOT MANIFEST (`vault/files/b2e7d4a9.md`) are written
here, so every row's verdict is chosen, not inherited from this Studio's live manifest:

    shipped      extraction_scope: ship, inside a folder the manifest ships        -> listed
    reference    extraction_scope: argo-reference, shipped by an explicit FILE row  -> listed
    withheld     extraction_scope: ship, but the manifest rules the file DENY       -> NOT listed
    unlisted     extraction_scope: argo-reference, no FILE row                      -> NOT listed
    deprecated   extraction_scope: ship, status: deprecated                         -> NOT listed

THE CONTROL. `Control` loads a copy of the generator with the ship-list selection reverted to the
old scope test and asserts the very same checks FAIL on it, so a green here means the selection is
what produced the answer and not the fixture's luck.

Run: PYTHONPATH=$PWD:$PWD/vault/tools TROPO_TELEMETRY_ROOT=$(mktemp -d) TROPO_ORIGIN=test \
     python3 -B vault/tools/tests/test_tool_catalog_ship_list_f01571591815.py -v
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
GENERATOR = TOOLS / "tropo-generate-capability-catalogs.py"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

SHIPPED = "f015a1a1a1a1"
REFERENCE = "f015b2b2b2b2"
WITHHELD = "f015c3c3c3c3"
UNLISTED = "f015d4d4d4d4"
DEPRECATED = "f015e5e5e5e5"

MANIFEST = """\
---
uid: b2e7d4a9
type: ship-manifest
---

# Fixture root manifest

```yaml ship-manifest
vault/tools/: SHIP-AS-IS
vault/tools/tropo-fixture-reference.py: SHIP-AS-IS
vault/tools/tropo-fixture-withheld.py: DENY
```
"""


def _row(uid: str, name: str, scope: str, status: str = "active") -> dict:
    return {
        "uid": uid, "type": "tool", "title": f"{name} — Tool", "status": status,
        "extraction_scope": scope, "path": f"vault/tools/{name}.py",
        "domain": f"{name} domain", "script_path": f"vault/tools/{name}.py",
        "cli_command": f"python3 vault/tools/{name}.py",
        "trigger_description": f"Reach for {name} when the fixture says so; a fixture trigger line.",
    }


ROWS = [
    _row(SHIPPED, "tropo-fixture-shipped", "ship"),
    _row(REFERENCE, "tropo-fixture-reference", "argo-reference"),
    _row(WITHHELD, "tropo-fixture-withheld", "ship"),
    _row(UNLISTED, "tropo-fixture-unlisted", "argo-reference"),
    _row(DEPRECATED, "tropo-fixture-deprecated", "ship", status="deprecated"),
]


def make_studio(tmp: Path) -> Path:
    root = tmp / "studio"
    (root / "vault" / "files").mkdir(parents=True)
    (root / ".tropo").mkdir()
    (root / "vault" / "00-index.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in ROWS), encoding="utf-8")
    (root / "vault" / "files" / "b2e7d4a9.md").write_text(MANIFEST, encoding="utf-8")
    return root


def load_generator(source: str | None = None, name: str = "catalogs_for_f01571591815"):
    """The generator as a module: from its own file, or from `source` (the control's mutant)."""
    if source is None:
        spec = importlib.util.spec_from_file_location(name, str(GENERATOR))
    else:
        scratch = Path(tempfile.mkdtemp(prefix="mutant-generator-"))
        path = scratch / "tropo-generate-capability-catalogs.py"
        path.write_text(source, encoding="utf-8")
        spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def check_selection(case: unittest.TestCase, generator, root: Path) -> None:
    """The fixture's whole claim, as assertions. The control runs these on a mutant and expects a failure."""
    listed = {t["uid"] for t in generator.collect_tools(root)}
    case.assertIn(SHIPPED, listed, "a shipped tool is missing from the catalog")
    case.assertIn(REFERENCE, listed,
                  "an argo-reference tool that ships by an explicit FILE row is missing from the catalog")
    case.assertNotIn(WITHHELD, listed,
                     "a tool that is extraction_scope: ship but ruled DENY by the ship manifest is in the catalog")
    case.assertNotIn(UNLISTED, listed, "a non-ship tool with no ship row is in the catalog")
    case.assertNotIn(DEPRECATED, listed, "a deprecated tool is in the catalog")


class CatalogSelectsByShipList(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="tool-catalog-ship-list-"))
        cls.root = make_studio(cls.tmp)
        cls.g = load_generator()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_selection_follows_the_manifest_not_the_scope_declaration(self):
        check_selection(self, self.g, self.root)

    def test_the_rendered_catalog_names_exactly_the_shipped_tools(self):
        text = self.g.emit_tool_catalog(self.g.collect_tools(self.root))
        for name in ("tropo-fixture-shipped", "tropo-fixture-reference"):
            self.assertIn(f"vault/tools/{name}.py", text, name)
        for name in ("tropo-fixture-withheld", "tropo-fixture-unlisted", "tropo-fixture-deprecated"):
            self.assertNotIn(name, text, name)
        self.assertIn("**2 tools** registered", text)

    def test_the_header_names_the_ship_list_as_the_source(self):
        text = self.g.emit_tool_catalog([])
        self.assertNotIn("extraction_scope:ship", text.split("---", 2)[1],
                         "the catalog's source line still says it filters by extraction_scope")
        self.assertIn("ship list", text.split("---", 2)[1])

    def test_a_studio_with_no_manifest_lists_only_what_scope_alone_ships(self):
        """No ROOT MANIFEST means no path-designated rule; the resolver's last resort is record scope,
        so a bare studio still catalogues its `extraction_scope: ship` tools and nothing else."""
        bare = Path(tempfile.mkdtemp(prefix="tool-catalog-no-manifest-"))
        try:
            root = make_studio(bare)
            (root / "vault" / "files" / "b2e7d4a9.md").unlink()
            listed = {t["uid"] for t in self.g.collect_tools(root)}
            self.assertEqual({SHIPPED, WITHHELD}, listed)
        finally:
            shutil.rmtree(bare, ignore_errors=True)

    def test_no_index_means_no_tools(self):
        empty = Path(tempfile.mkdtemp(prefix="tool-catalog-no-index-"))
        try:
            (empty / "vault").mkdir()
            (empty / ".tropo").mkdir()
            self.assertEqual([], self.g.collect_tools(empty))
        finally:
            shutil.rmtree(empty, ignore_errors=True)


class Control(unittest.TestCase):
    """Remove the ship-list selection and the fixture's checks must go red."""

    #: The one line the fix puts the decision in. Reverting it is "the selection removed".
    SELECTION = '    return resolver.resolve(rec.get("path") or rec.get("script_path") or "").ships\n'
    REVERTED = '    return rec.get("extraction_scope") == "ship"\n'

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="tool-catalog-control-"))
        cls.root = make_studio(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    #: The subtler regression: the ship list stays, and scope is allowed to add to it again.
    UNIONED = ('    return resolver.resolve(rec.get("path") or rec.get("script_path") or "").ships '
               'or rec.get("extraction_scope") == "ship"\n')

    def mutant(self, replacement: str | None = None):
        source = GENERATOR.read_text(encoding="utf-8")
        self.assertEqual(1, source.count(self.SELECTION),
                         "the ship-list selection line is not in the generator exactly once: the control "
                         "would mutate nothing and pass for the wrong reason")
        return load_generator(source.replace(self.SELECTION, replacement or self.REVERTED),
                              name="mutant_catalogs_f01571591815")

    def test_a_scope_that_adds_to_the_ship_list_lists_the_withheld_tool_and_is_caught(self):
        mutant = self.mutant(self.UNIONED)
        listed = {t["uid"] for t in mutant.collect_tools(self.root)}
        self.assertIn(REFERENCE, listed)
        self.assertIn(WITHHELD, listed)
        with self.assertRaises(AssertionError) as caught:
            check_selection(self, mutant, self.root)
        self.assertIn("ruled DENY by the ship manifest is in the catalog", str(caught.exception))

    def test_with_the_selection_reverted_to_scope_the_withheld_tool_is_listed(self):
        listed = {t["uid"] for t in self.mutant().collect_tools(self.root)}
        self.assertIn(WITHHELD, listed)
        self.assertNotIn(REFERENCE, listed)

    def test_the_fixture_checks_fail_on_the_mutant(self):
        with self.assertRaises(AssertionError) as caught:
            check_selection(self, self.mutant(), self.root)
        self.assertIn("argo-reference tool that ships by an explicit FILE row", str(caught.exception))


class TheTwoToolsTheTaskNamed(unittest.TestCase):
    """The verification the task names, against this tree's committed catalog and tool sources."""

    CATALOG = ROOT / ".tropo" / "tool-catalog.md"

    def test_the_catalog_lists_check_memory_freshness(self):
        self.assertGreaterEqual(self.CATALOG.read_text(encoding="utf-8").count("check-memory-freshness"), 1)

    def test_the_catalog_lists_render_studio_map(self):
        self.assertGreaterEqual(self.CATALOG.read_text(encoding="utf-8").count("render-studio-map"), 1)

    def test_the_checker_keeps_its_own_scope_declaration(self):
        """The generator reads the ship list; the author's declaration is not flipped to satisfy it."""
        head = (TOOLS / "tropo-check-memory-freshness.py").read_text(encoding="utf-8")[:4000]
        self.assertRegex(head, r"(?m)^extraction_scope: argo-reference\b")


class RenderStudioMapIsAGovernedTool(unittest.TestCase):
    """`tropo-render-studio-map.py` carries tool frontmatter the indexer reads, with a minted uid."""

    REL = "vault/tools/tropo-render-studio-map.py"

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("indexer_for_f01571591815", str(TOOLS / "tropo-rebuild-index.py"))
        cls.indexer = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.indexer
        spec.loader.exec_module(cls.indexer)
        cls.records = cls.indexer.collect_vault_tools_records(ROOT, None)
        rows = [r for r in cls.records if r.get("path") == cls.REL]
        cls.row = rows[0] if rows else None

    def test_the_indexer_reads_it_as_a_tool_record(self):
        self.assertIsNotNone(self.row, f"no tool record for {self.REL}: it has no governed frontmatter")
        self.assertEqual("tool", self.row.get("type"))

    def test_the_record_meets_the_tool_capsule(self):
        row = self.row or {}
        self.assertRegex(str(row.get("uid", "")), r"^f015[0-9a-f]{8}$", "uid is not a minted 12-hex uid")
        self.assertTrue(str(row.get("title", "")).startswith("render-studio-map"), row.get("title"))
        self.assertEqual("active", row.get("status"))
        self.assertEqual("cli", row.get("transport"))
        self.assertEqual(self.REL, row.get("script_path"))
        self.assertIn(self.REL, str(row.get("cli_command", "")))
        self.assertEqual("d5e1b4a3", str(row.get("governed_by")))
        self.assertIn("ship", {str(row.get("extraction_scope"))}, "the renderer ships; its scope must say so")
        self.assertTrue(row.get("created") and row.get("created_by"), "provenance pair missing")
        trigger = str(row.get("trigger_description", ""))
        self.assertTrue(50 <= len(trigger) <= 600, f"trigger_description is {len(trigger)} chars; capsule says 50..600")

    def test_the_name_is_the_script_stem_as_the_capsule_requires(self):
        """tool capsule d5e1b4a3 check 6: for `cli`, `name` equals the script filename stem. The indexer's
        row drops `name`, so this reads the docstring block the indexer reads."""
        import yaml
        from lib.python_tool_frontmatter import tool_frontmatter
        block = tool_frontmatter((ROOT / self.REL).read_text(encoding="utf-8"))
        self.assertIsNotNone(block, "no frontmatter block in the module docstring")
        text = block if isinstance(block, str) else block[0]
        self.assertEqual("tropo-render-studio-map", yaml.safe_load(text).get("name"))

    def test_the_uid_is_minted_once_and_no_other_record_holds_it(self):
        row = self.row or {}
        same = [r.get("path") for r in self.records if r.get("uid") == row.get("uid")]
        self.assertEqual([self.REL], same, "the uid is shared with another tool record")

    def test_help_prints_the_prose_and_not_the_governed_frontmatter(self):
        """The module docstring now opens with the tool's frontmatter; argparse must be given only the prose
        after it, or `--help` begins with a YAML block. A partial regression (description=__doc__) was not
        caught by the builder's tests: found by Argus A209's own mutation M3."""
        import subprocess
        out = subprocess.run([sys.executable, "-B", str(ROOT / self.REL), "--help"], cwd=str(ROOT),
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(0, out.returncode, out.stderr[-300:])
        self.assertNotIn("uid: f01534aab09a", out.stdout)
        self.assertNotRegex(out.stdout, r"(?m)^---$")
        self.assertIn("DERIVED RENDER", out.stdout)


if __name__ == "__main__":
    unittest.main()
