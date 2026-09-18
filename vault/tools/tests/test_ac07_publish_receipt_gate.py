"""AC7 at the Publish boundary: the receipt set is the sole Verify authority.

V6, V7, V10 and V14 of the preflight matrix. The claim is not that a bundle
resolver works — that is proved next door in the vocabulary suite — but that
the real `cmd_fire` path consults it, that the legacy cold-walk file no longer
authorises anything, and that the gate runs before the first outward byte.

Structural against the real script, for the same reason the AC6-final weld
tests are: firing needs a staged release, a pinned remote, a TTY and live
credentials, and what AC7 actually claims here is checkable without any of
them. The mutations A148 named — remove the gate from cmd_fire, leave
_require_cold_walk_clearance in either path — are what these have to catch.
"""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
PUBLISH = TOOLS / "tropo-publish-release.py"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def source() -> str:
    return PUBLISH.read_text(encoding="utf-8")


def function(name: str):
    for node in ast.walk(ast.parse(source())):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    return None


def calls_in(name: str) -> set:
    node = function(name)
    if node is None:
        return set()
    found = set()
    for inner in ast.walk(node):
        if isinstance(inner, ast.Call):
            target = inner.func
            if isinstance(target, ast.Name):
                found.add(target.id)
            elif isinstance(target, ast.Attribute):
                found.add(target.attr)
    return found


# f01509d2252a AC9: FireConsultsTheReceiptSet and TheGateResolvesRealReleaseIdentity
# asserted require_ac7_receipt_set, which the release folder's proof replaced (fire-proof).
# Their successor is test_publish_reads_folder.py.


class TheLegacyColdWalkFileAuthorisesNothing(unittest.TestCase):

    def test_neither_stage_nor_fire_calls_it(self):
        """V10: the old verdict file is not a parallel authority.

        It was written by build Step 10.6 BEFORE the zip existed, so it
        attested to a walk over an artefact that had not been produced — and
        it was one instrument standing in for four. Two definitions of "walk
        passed" means the weaker one decides, because it is the one that runs
        first.
        """
        for command in ("cmd_stage", "cmd_fire"):
            with self.subTest(command=command):
                self.assertNotIn(
                    "_require_cold_walk_clearance", calls_in(command),
                    f"{command} still consults the legacy cold-walk verdict",
                )

    def test_it_is_called_from_nowhere_at_all(self):
        text = source()
        calls = text.count("_require_cold_walk_clearance(")
        definition = text.count("def _require_cold_walk_clearance(")
        self.assertEqual(
            calls, definition,
            "the legacy clearance is still invoked somewhere; retained for "
            "reading v1 releases is fine, retained as a live authority is not",
        )

    def test_the_retained_definition_says_why_it_is_kept(self):
        node = function("_require_cold_walk_clearance")
        self.assertIsNotNone(node)
        doc = ast.get_docstring(node) or ""
        self.assertIn("SUPERSEDED", doc)
        # Whitespace-insensitive: the phrase wraps across lines in the source,
        # and an assertion that breaks when a docstring is reflowed is testing
        # the formatter rather than the claim.
        self.assertIn("called from nowhere", " ".join(doc.lower().split()))


if __name__ == "__main__":
    unittest.main()
