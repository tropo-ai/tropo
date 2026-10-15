"""Vendor references must use the indexer's leading Python metadata boundary."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


BUILD = load('vendor_metadata_builder', 'tropo-build-release.py')
INDEX = load('vendor_metadata_index', 'tropo-rebuild-index.py')
FIXTURE = TOOLS / 'tests/test_tool_catalog_ship_list_f01571591815.py'


class VendorPythonMetadata(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def plant(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_actual_later_manifest_is_not_a_shipped_definition(self):
        path = self.plant('box/vault/tools/tests/fixture.py', FIXTURE.read_text())
        self.assertIsNone(BUILD._vendor_manifest_file_frontmatter(path))
        self.assertEqual(BUILD._vendor_manifest_collect_all_uids(self.root / 'box'), set())
        self.assertIsNone(INDEX.process_tool_file(path))

    def test_real_project_remains_an_outward_vendor_reference(self):
        self.plant('box/vault/tools/tests/fixture.py', FIXTURE.read_text())
        for tree, uid in [('source', 'b2e7d4a9'), ('box', '6c0242e1')]:
            self.plant(f'{tree}/vault/files/{uid}.md', (ROOT / f'vault/files/{uid}.md').read_text())
        shipped = BUILD._vendor_manifest_collect_all_uids(self.root / 'box')
        source = BUILD._vendor_manifest_collect_all_uids(self.root / 'source')
        refs = BUILD._vendor_manifest_collect_referenced_uids(self.root / 'box')
        self.assertIn('b2e7d4a9', (refs - shipped) & source)
        BUILD.step_9c_generate_vendor_ref_manifest(self.root / 'box', 'test', self.root / 'source')
        manifest = json.loads((self.root / 'box/vault/vendor-refs-manifest.json').read_text())
        self.assertEqual(manifest['vendor_refs'], ['b2e7d4a9'])

    def test_later_fixture_cannot_legitimize_an_unknown_source_uid(self):
        self.plant('source/fixture.py', 'import os\nMANIFEST = """---\nuid: deadbeef\nrefs: [cafebabe]\n---\n"""\n')
        self.plant('box/record.md', '---\nuid: abcd1234\nrefs: [deadbeef]\n---\n')
        source = BUILD._vendor_manifest_collect_all_uids(self.root / 'source')
        refs = BUILD._vendor_manifest_collect_referenced_uids(self.root / 'box')
        self.assertEqual(refs & source, set(), 'a Python fixture must not authorize an unknown UID')
        self.assertEqual(BUILD._vendor_manifest_collect_referenced_uids(self.root / 'source'), set())
        BUILD.step_9c_generate_vendor_ref_manifest(self.root / 'box', 'test', self.root / 'source')
        manifest = json.loads((self.root / 'box/vault/vendor-refs-manifest.json').read_text())
        self.assertEqual(manifest['vendor_refs'], [])

    def test_real_tool_and_markdown_metadata_survive(self):
        tool = TOOLS / 'tropo-build-release.py'
        target = self.plant('box/vault/tools/tests/real-tool.py', tool.read_text())
        self.assertEqual(BUILD._vendor_manifest_file_frontmatter(target), INDEX.split_py_docstring_frontmatter(tool.read_text()))
        self.plant('box/record.md', '---\nuid: abcd1234\nrefs: [deadbeef]\n---\n')
        self.assertEqual(BUILD._vendor_manifest_collect_all_uids(self.root / 'box'), {'a1b8c2d4', 'abcd1234'})
        self.assertIn('8dd772a0', BUILD._vendor_manifest_collect_referenced_uids(self.root / 'box'))
        self.assertIsNotNone(INDEX.process_tool_file(target))

    def test_indexer_semantics_preserved_for_both_readers(self):
        fm = 'uid: abcd1234'
        cases = [
            ('#!/usr/bin/python3\n# comment\n\n"""---\n' + fm + '\n---"""', fm),
            ("'''\n---\n" + fm + "\n---\n'''", fm),
            ('"""Intro prose\n---\n' + fm + '\n---\n"""', fm),
            ('"""No metadata"""\nDATA = """---\n' + fm + '\n---"""', None),
            ('import os\n"""---\n' + fm + '\n---"""', None),
            ('r"""---\n' + fm + '\n---"""', None),
            ('"""---\n' + fm + '\n"""', None),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(INDEX.split_py_docstring_frontmatter(text), expected)
                path = self.plant('vector.py', text)
                self.assertEqual(BUILD._vendor_manifest_file_frontmatter(path), expected)


if __name__ == '__main__':
    unittest.main()
