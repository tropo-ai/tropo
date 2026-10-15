"""f01574fd949d — two of Orpheus O45's four small people-tool findings, by the product's own code.

Item 3: a stale-index caveat named the WRONG DIRECTION. The indexer keeps an empty map as the text
'{}' and drops a non-empty nested map, so a person whose `identifiers: {}` gained an identifier
derives no `identifiers` key at all; the stale check then read "a stored key the reader no longer
derives" as a removal. The reproduction here is the indexer's own `process_file` and the people
library's own `_row_differences`, not a stub: a stub would model the branch I imagined.

Item 2: `brief --as-of` is a label, not a view of the past (Metis G153's ruling, evt
evt_18a966e2925916eb_00001685). Three sites say what the date is (the tool's record, its help text
and its argparse help); they must say the same thing, because one fact declared in three places is
the Studio's dominant defect family.

Run:  env -u PYTHONPATH python3 -B vault/tools/tests/test_people_small_findings_f01574fd949d.py -v
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import people_index  # noqa: E402

UID = "fe0500000099"


def person(**extra):
    """A minimal person file as front matter; `extra` lines are written verbatim after the fixed ones."""
    lines = ["---", f"uid: '{UID}'", "type: person", 'title: "Stale Wording"', 'name: "Stale Wording"',
             "status: active", "state: active", "extraction_scope: argo-reference"]
    lines += [line for line in extra.get("lines", [])]
    lines += ["---", "", "body", ""]
    return "\n".join(lines)


class StaleCaveatNamesNoWrongDirection(unittest.TestCase):
    """AC (item 3): an identifier ADDED to a person must not read as removed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="people-stale-wording-")
        self.root = Path(self.tmp.name)
        self.path = self.root / "vault" / "files" / "stale-wording-fe0500000099.md"
        self.path.parent.mkdir(parents=True)
        self.module, error = people_index._indexer_module()
        self.assertIsNone(error, f"the indexer must load for this test to mean anything: {error}")

    def tearDown(self):
        self.tmp.cleanup()

    def _index(self, text):
        """Write the file, then store the row the indexer's own reader derives from it, as the index does."""
        self.path.write_text(text, encoding="utf-8")
        derived = self.module.process_file(self.path)
        self.assertIsInstance(derived, dict, "the indexer derived no row from the fixture")
        # the index writes the location after the reader, as INDEX_DERIVED_KEYS says
        derived["path"] = self.path.resolve().relative_to(self.root.resolve()).as_posix()
        return json.dumps(derived, default=str)

    def _differences(self, stored_json):
        return people_index._row_differences(self.module, self.root, UID, self.path, stored_json)

    def test_a_current_row_has_no_differences(self):
        stored = self._index(person(lines=["identifiers: {}", "identifier_sources: {}"]))
        self.assertEqual(self._differences(stored), [])

    def test_the_fixture_reproduces_the_indexers_shape_the_finding_rests_on(self):
        """The empty map is stored as text and the non-empty one is not stored at all: if the indexer ever
        changes this, the next test stops meaning what it says, and this one says so first."""
        empty = json.loads(self._index(person(lines=["identifiers: {}"])))
        self.assertEqual(empty.get("identifiers"), "{}")
        filled = json.loads(self._index(person(lines=["identifiers:", "  linkedin: 'https://example.test/in/a'"])))
        self.assertNotIn("identifiers", filled)

    def test_an_identifier_added_after_the_row_was_indexed_is_not_called_removed(self):
        stored = self._index(person(lines=["identifiers: {}", "identifier_sources: {}"]))
        self.path.write_text(person(lines=["identifiers:", "  linkedin: 'https://example.test/in/a'",
                                           "identifier_sources:", "  linkedin: 'fe0500000098'"]), encoding="utf-8")
        reasons = self._differences(stored)
        self.assertTrue(reasons, "an edited file must read as stale")
        self.assertFalse([r for r in reasons if "removed" in r], f"a wrong-direction reason survives: {reasons}")
        named = [r for r in reasons if r.startswith("identifiers ")]
        self.assertEqual(named, ["identifiers is no longer in what the indexer derives from the file"])

    def test_a_scalar_key_deleted_from_the_file_is_still_reported_by_name(self):
        stored = self._index(person(lines=["role: advisor"]))
        self.path.write_text(person(), encoding="utf-8")
        reasons = self._differences(stored)
        self.assertEqual([r for r in reasons if r.startswith("role ")],
                         ["role is no longer in what the indexer derives from the file"])

    def test_a_scalar_key_added_to_the_file_still_says_added(self):
        stored = self._index(person())
        self.path.write_text(person(lines=["role: advisor"]), encoding="utf-8")
        self.assertEqual([r for r in self._differences(stored) if r.startswith("role ")],
                         ["role was added since the row was indexed"])

    def test_a_scalar_key_changed_in_the_file_still_says_changed(self):
        stored = self._index(person(lines=["role: advisor"]))
        self.path.write_text(person(lines=["role: investor"]), encoding="utf-8")
        self.assertEqual([r for r in self._differences(stored) if r.startswith("role ")],
                         ["role changed since the row was indexed"])


class AsOfIsALabelInEverySiteThatSaysWhatItIs(unittest.TestCase):
    """AC (item 2): the tool's record, its help text and its argparse help say the same thing."""

    PHRASE = re.compile(r"records dated after it are still shown")
    TOOL = TOOLS / "tropo-people.py"

    def test_the_tool_record_the_help_text_and_the_brief_help_all_say_it(self):
        source = self.TOOL.read_text(encoding="utf-8")
        record = re.search(r"as_of:\s*\{[^}]*\}", source)
        self.assertIsNotNone(record, "the tool record's as_of line moved")
        self.assertRegex(record.group(0), self.PHRASE)
        # the module help text wraps lines, so compare with whitespace collapsed
        flat = re.sub(r"\s+", " ", source)
        self.assertRegex(flat, r"--as-of \(YYYY-MM-DD, default today\) is printed as the input used and is the only "
                               r"date it reads, so the same records and date give the same bytes\. "
                               r"It is a label, not a view of the past: records dated after it are still shown\.")
        import tempfile
        with tempfile.TemporaryDirectory() as telemetry:      # the wrapped tool logs here, never into this tree's tool-log
            out = subprocess.run([sys.executable, "-B", str(self.TOOL), "brief", "--help"], capture_output=True,
                                 text=True, timeout=60,
                                 env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home()),
                                      "TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
        self.assertEqual(out.returncode, 0, out.stderr[-300:])
        self.assertRegex(re.sub(r"\s+", " ", out.stdout), self.PHRASE)


if __name__ == "__main__":
    unittest.main()
