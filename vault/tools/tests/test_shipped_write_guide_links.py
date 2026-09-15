"""The shipped Vault write guide may only send a reader to files that ship
(f0152601c0ee, dev-spec f015be3da939 AC8).

`vault/AGENTS.md` is `extraction_scope: ship`: it lands in every customer box
and it is the first thing a new user reads before writing anything. Two ways it
can lie, and it did both:

  * a link that resolves nowhere from the guide's own directory — 34 capsule
    links written `vault/capsules/X` from inside `vault/`, which resolve to
    `vault/vault/capsules/X`;
  * a link that resolves HERE but not in a box, because the target is
    `argo-reference` or `argo-private` and never ships — `files/5eb5fd1f.md`
    (walker006 stopped there) and `files/8b3f1d92.md`.

The second class is why this test reads each target's own declared
`extraction_scope` rather than trusting the source tree, where both files
exist (Argus A181's condition on the AC8 guard).

AC8's acceptance is Argus's `ac8_check.py` run by a non-author on the extracted
candidate. This test is the guard that keeps it true between candidates.
"""
import re
import unittest
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[3]
GUIDE = STUDIO / "vault" / "AGENTS.md"
LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")
SCOPE = re.compile(r"^extraction_scope:\s*(\S+)\s*$", re.MULTILINE)
#: Scopes that are withheld from the box (Mike-ruled 2026-08-30, 38f706de).
WITHHELD = {"argo-reference", "argo-private"}


def _relative_links(text):
    return [l for l in LINK.findall(text) if not re.match(r"^[a-z]+://|^mailto:", l)]


class TheShippedWriteGuideOnlyPointsAtFilesThatShip(unittest.TestCase):
    def setUp(self):
        self.text = GUIDE.read_text(encoding="utf-8")
        self.links = _relative_links(self.text)
        #: an empty scan would pass on nothing, which is the failure this guards
        self.assertGreater(len(self.links), 20, "no links inspected")

    def test_the_guide_itself_ships(self):
        self.assertIn("extraction_scope: ship", self.text.split("\n---", 1)[0])

    def test_every_relative_link_resolves_from_the_guides_own_directory(self):
        """A box has no Studio-root context: the reader opens the file and clicks."""
        here = GUIDE.parent
        unresolved = [l for l in self.links if not (here / l).exists()]
        self.assertEqual(unresolved, [], f"{len(unresolved)} link(s) resolve nowhere from vault/")

    def test_no_governed_entry_it_links_to_is_withheld_from_the_box(self):
        """Resolving here is not shipping: read each target's own declaration.

        Scoped to `vault/files/` entries on purpose. Elsewhere the build
        SUBSTITUTES a shipped file at the same path — `.tropo-studio/CAPSULE.md`
        ships the skeleton (911e97ca, not Argo's cdecbde0) and
        `.tropo-studio/operating-principles.md` ships 213eec51 — so Argo's own
        `argo-reference` scope there says nothing about what the box carries.
        Measured on the v1.97 box, 2026-09-14: both paths are present. Governed
        entries are not substituted, which is why both real defects
        (5eb5fd1f, 8b3f1d92) live there.
        """
        here = GUIDE.parent
        withheld = []
        for link in self.links:
            target = here / link
            if not target.is_file() or target.suffix != ".md":
                continue
            if "vault/files" not in target.resolve().as_posix():
                continue
            found = SCOPE.search(target.read_text(encoding="utf-8", errors="replace")[:4000])
            if found and found.group(1).strip().strip("\"'") in WITHHELD:
                withheld.append(f"{link} ({found.group(1).strip()})")
        self.assertEqual(withheld, [], "the shipped guide points at files the box never carries")

    def test_the_two_known_dead_targets_stay_gone(self):
        """5eb5fd1f stopped walker006; 8b3f1d92 is argo-reference."""
        for uid in ("5eb5fd1f", "8b3f1d92"):
            with self.subTest(uid=uid):
                self.assertNotIn(uid, self.text)


class TheSecondShippedCiterAgrees(unittest.TestCase):
    """`.tropo/schema/vault-index-schema.md` cited the same absent spec twice."""

    def test_the_schema_reference_no_longer_cites_the_absent_spec(self):
        schema = (STUDIO / ".tropo" / "schema" / "vault-index-schema.md")
        text = schema.read_text(encoding="utf-8")
        body = text.split("## Example index lines", 1)[0] if "## Example index lines" in text else text
        self.assertNotIn("5eb5fd1f.md", body)


if __name__ == "__main__":
    unittest.main()
