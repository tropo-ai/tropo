#!/usr/bin/env python3
"""The identifier-field set has ONE home, and both reference walkers import it.

The defect (Metis evt 1121, diagnosis bde6beb03): the v1.102 candidate's packaged self-test went red on five
closed tasks. `close_change_id` (tropo-close-task.py writes the first 12 hex characters of a SHA-256) is
uid-shaped, and two mirrored reference walkers each kept their OWN copy of the set of fields to skip:
tropo-validate.py check_uid_cross_references and tropo-build-release.py _vendor_manifest_walk_for_uids. Neither
copy had the new field, so the validator reported five broken references that were not references.

The cure is one set, lib/identifier_fields.py IDENTIFIER_FIELDS, imported by both. These cases pin: the set's
contents (field names only, never values); both readers skip every member at every nesting depth; a genuinely
dangling reference in an ordinary field is STILL flagged by both; and no second copy of the set exists.

    python3 -B vault/tools/tests/test_identifier_fields_one_set.py -v
Controls (each is a regression a real hand would make and must turn its case red by assertion):
    python3 -B vault/tools/tests/mutate_identifier_fields_one_set.py --all
"""
from __future__ import annotations

import ast
import importlib.util
import re
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import identifier_fields  # noqa: E402

#: A value with the shape of a uid and NO real meaning. The real close_change_id values from the failing box are
#: data and are not listed anywhere in this change.
LOOKS_LIKE_A_UID = "0123456789ab"
DANGLING = "ffffffff0000"

#: THE CONTRACT, declared here on purpose and not read back from the shared set. A walker case that looped over
#: identifier_fields.IDENTIFIER_FIELDS would lose a field the moment the set lost it, and pass (the control
#: set-drops-close-change-id found exactly that in the first version of these cases). This is the test-side
#: declaration of which fields the readers must skip; the tests directory is outside the census of copies.
CONTRACT_FIELDS = ("tropo_agent_id", "registry_uid", "close_change_id")


def load(name: str, alias: str):
    spec = importlib.util.spec_from_file_location(alias, TOOLS / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_VALIDATE = None
_BUILD = None


def validator():
    global _VALIDATE
    if _VALIDATE is None:
        _VALIDATE = load("tropo-validate.py", "tv_identifier_fields")
    return _VALIDATE


def builder():
    global _BUILD
    if _BUILD is None:
        _BUILD = load("tropo-build-release.py", "tb_identifier_fields")
    return _BUILD


class TheSharedSet(unittest.TestCase):
    def test_it_names_exactly_the_three_identifier_fields(self):
        self.assertIsInstance(identifier_fields.IDENTIFIER_FIELDS, frozenset)
        self.assertEqual(identifier_fields.IDENTIFIER_FIELDS, {"tropo_agent_id", "registry_uid", "close_change_id"})

    def test_it_holds_field_names_never_values(self):
        for member in identifier_fields.IDENTIFIER_FIELDS:
            self.assertRegex(member, r"^[a-z][a-z_]*$", f"{member!r} is not a field name")
            self.assertIsNone(re.fullmatch(r"[0-9a-f]{8}|[0-9a-f]{12}", member))

    def test_both_readers_hold_the_shared_object_not_a_copy(self):
        self.assertIs(validator().IDENTIFIER_FIELDS, identifier_fields.IDENTIFIER_FIELDS)
        self.assertIs(builder().IDENTIFIER_FIELDS, identifier_fields.IDENTIFIER_FIELDS)
        self.assertFalse(hasattr(builder(), "_VENDOR_MANIFEST_IDENTITY_FIELDS"), "the builder's mirror copy is back")


class TheValidatorWalker(unittest.TestCase):
    """check_uid_cross_references over a small Studio."""

    def _findings(self, **records):
        tv = validator()
        with tempfile.TemporaryDirectory(prefix="t-identifier-fields-") as tmp:
            root = Path(tmp)
            files = root / "vault" / "files"
            files.mkdir(parents=True)
            for uid, body in records.items():
                (files / f"{uid}.md").write_text(f"---\nuid: {uid}\ntype: task\n{body}---\nbody\n", encoding="utf-8")
            findings, _checked, defects = tv.check_uid_cross_references(root, set(records))
        return findings, defects

    def test_every_identifier_field_is_skipped_at_the_top_level_and_nested(self):
        for field in CONTRACT_FIELDS:
            with self.subTest(field=field):
                findings, defects = self._findings(
                    f015aaaa0001=f"{field}: {LOOKS_LIKE_A_UID}\n",
                    f015aaaa0002=f"history:\n  - {field}: {LOOKS_LIKE_A_UID}\n    note: kept\n")
                self.assertEqual(defects, 0, f"{field} was read as a broken reference: {findings}")
                self.assertFalse(any(LOOKS_LIKE_A_UID in line for line in findings), findings)

    def test_a_dangling_reference_in_an_ordinary_field_is_still_flagged(self):
        # Independent of the identifier fields on purpose: this pins over-reach alone, so a mutation that changes
        # which fields are skipped cannot turn it red for the wrong reason.
        findings, defects = self._findings(f015aaaa0001=f"refs:\n  - {DANGLING}\n",
                                           f015aaaa0002="note: nothing to see\n")
        self.assertEqual(defects, 1, findings)
        self.assertTrue(any("f015aaaa0001" in line and DANGLING in line and "refs[0]" in line for line in findings),
                        findings)


class TheBuilderWalker(unittest.TestCase):
    """_vendor_manifest_walk_for_uids: the collection that becomes the box's vendor-ref manifest."""

    def _hits(self, frontmatter: dict):
        hits: list = []
        builder()._vendor_manifest_walk_for_uids(frontmatter, hits, at_root=True)
        return hits

    def test_every_identifier_field_is_skipped_at_the_top_level_and_nested(self):
        for field in CONTRACT_FIELDS:
            with self.subTest(field=field):
                hits = self._hits({"uid": "f015aaaa0001", field: LOOKS_LIKE_A_UID,
                                   "history": [{field: LOOKS_LIKE_A_UID, "note": "kept"}]})
                self.assertNotIn(LOOKS_LIKE_A_UID, hits, f"{field} would be listed in the vendor manifest")

    def test_a_dangling_reference_in_an_ordinary_field_is_still_collected(self):
        hits = self._hits({"uid": "f015aaaa0001", "refs": [DANGLING]})   # over-reach alone, as in the validator case
        self.assertIn(DANGLING, hits)


def second_copies(tools_dir: Path) -> list:
    """Every place outside lib/identifier_fields.py and outside the tests that holds a COPY of the set: a set,
    list, tuple or frozenset()/set()/tuple()/list() literal naming at least two of the identifier fields.
    A field name used on its own (`get_scalar(fm, "tropo_agent_id")`) is a use, not a copy. `file:line` strings."""
    names = set(identifier_fields.IDENTIFIER_FIELDS)
    owner = tools_dir / "lib" / "identifier_fields.py"
    found = []
    for path in sorted(tools_dir.rglob("*.py")):
        rel = path.relative_to(tools_dir)
        if path == owner or "tests" in rel.parts or "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, OSError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
                members = {e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
                if len(members & names) >= 2:
                    found.append(f"{rel.as_posix()}:{node.lineno}")
    return found


class TheCensus(unittest.TestCase):
    def test_no_second_copy_of_the_set_exists(self):
        self.assertEqual(second_copies(TOOLS), [], "a second copy of the identifier-field set grew back")

    def test_the_census_sees_a_planted_copy_and_ignores_a_single_use(self):
        with tempfile.TemporaryDirectory(prefix="t-identifier-census-") as tmp:
            tools = Path(tmp) / "tools"
            (tools / "lib").mkdir(parents=True)
            (tools / "lib" / "identifier_fields.py").write_text("X = frozenset({'tropo_agent_id', 'registry_uid'})\n")
            (tools / "tropo-use.py").write_text("def f(fm, get):\n    return get(fm, 'tropo_agent_id')\n")
            self.assertEqual(second_copies(tools), [])
            (tools / "tropo-copy.py").write_text("SKIP = frozenset({'tropo_agent_id', 'registry_uid'})\n")
            self.assertEqual(second_copies(tools), ["tropo-copy.py:1"])
            (tools / "tropo-tuple.py").write_text("SKIP = ('registry_uid', 'close_change_id', 'other')\n")
            self.assertEqual(second_copies(tools), ["tropo-copy.py:1", "tropo-tuple.py:1"])


if __name__ == "__main__":
    unittest.main()
