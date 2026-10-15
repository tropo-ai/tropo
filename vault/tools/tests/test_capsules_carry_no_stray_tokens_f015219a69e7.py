#!/usr/bin/env python3
"""Every capsule passes the stray mint-token scan that check-one runs on it (f015219a69e7 landing).

At the Studio-types integration gate (argus-a212, 2026-10-07) the capsule of capsules
failed its own check: its v1.3 amendment note quoted two scaffold tokens as bare text
in its frontmatter (`name: <<MINT:title>>`, `created_by_activation_uid:
<<MINT:activation_uid>>`), outside every code span and fence, and `tropo-check-one.py
38c63381` reported both as MALFORMED-MINT. Ninety-four tests and thirty-nine controls
passed; none read the capsule the way check-one does. The note was fixed by putting the
quotes in code spans.

The pair names the state that prints the same output and the control that tells them apart:
  - a bare token in frontmatter prose is reported;
  - the same token in a code span is not;
  - every capsule in this Studio carries none.

    python3 -m unittest vault.tools.tests.test_capsules_carry_no_stray_tokens_f015219a69e7
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))

from lib import template_leg  # noqa: E402

TYPE_RE = re.compile(r"^type:\s*(\S+)", re.M)
NOTE = 'v1_9_amendment_note: "the scaffold gains {quote} (AC5)"'


def _capsule(note_line: str) -> str:
    return ("---\nuid: f0150000dddd\ntype: capsule-definition\n" + note_line + "\n---\n\n"
            "# x\n\n## §Template\n\n~~~markdown\n---\nname: \"<<MINT:title>>\"\n---\n~~~\n")


class ThePair(unittest.TestCase):

    def test_a_bare_token_in_frontmatter_prose_is_reported(self):
        text = _capsule(NOTE.format(quote="name: <<MINT:title>>"))
        self.assertEqual(template_leg.find_stray_mint_tokens(text, "capsule-definition"),
                         ["<<MINT:title>>"])

    def test_the_same_token_in_a_code_span_is_not(self):
        text = _capsule(NOTE.format(quote="`name: <<MINT:title>>`"))
        self.assertEqual(template_leg.find_stray_mint_tokens(text, "capsule-definition"), [])


class EveryCapsuleHere(unittest.TestCase):

    def test_no_capsule_carries_a_stray_token(self):
        capsules = sorted((STUDIO / "vault" / "capsules").glob("*.capsule.md"))
        self.assertTrue(capsules, "no capsules found: this test read nothing")
        for path in capsules:
            text = path.read_text(encoding="utf-8")
            match = TYPE_RE.search(text)
            with self.subTest(capsule=path.name):
                self.assertEqual(
                    template_leg.find_stray_mint_tokens(text, match.group(1) if match else None), [])


if __name__ == "__main__":
    unittest.main()
