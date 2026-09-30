#!/usr/bin/env python3
"""f01509f60b0b — has_top_level_pruning answers without parsing when no key could be `pruning`.

THE COST, measured by talos-t96 on 2026-09-27 in the v1.102 case-1 after-measurement
(boards/talos/v1102/case1-after.md). A single-record index refresh (`tropo-rebuild-index.py
--only`, which every working-list gesture runs) calls the gardener pass, and that calls
check_pruning_vault. It asked has_top_level_pruning of every eligible file, which parsed
each file's front matter with pure-Python YAML: about 8,600 parses (45 s) for 281 files
that carry the key. The list gesture went from 0.09 s to 42 s.

The pre-check: no `pruning` bytes and no backslash means no key can decode to `pruning`
(a YAML escape needs a backslash). Measured on the live vault: 22.0 s -> 3.0 s, and no
file's answer changed (agents/talos/.tropo-capsule/workspace/t96/case1-after/).

    cd vault/tools && python3 -B -m unittest tests.test_pruning_precheck_f01509f60b0b -v

WHAT TURNS IT RED: tests/mutate_pruning_precheck_f01509f60b0b.py --all.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import pruning_contract as pc  # noqa: E402


def front(body: str) -> bytes:
    return ("---\n" + body + "---\n\n# body\n").encode("utf-8")


class TheAnswerIsUnchanged(unittest.TestCase):
    """Every shape of the key is still found, and the word elsewhere is still not a key."""

    def test_a_plain_top_level_key_is_found(self):
        self.assertTrue(pc.has_top_level_pruning(front("uid: x\npruning:\n  keep: 1\n")))

    def test_a_quoted_key_is_found(self):
        self.assertTrue(pc.has_top_level_pruning(front('uid: x\n"pruning": {}\n')))

    def test_a_yaml_escaped_key_is_still_found(self):
        """The one way a key can be `pruning` without the bytes spelling it: an escape,
        which needs a backslash, so the parse still runs."""
        self.assertTrue(pc.has_top_level_pruning(front('uid: x\n"pr\\u0075ning": 1\n')))

    def test_the_word_only_in_a_value_is_not_a_key(self):
        self.assertFalse(pc.has_top_level_pruning(front("uid: x\ntitle: about pruning\n")))

    def test_malformed_front_matter_still_falls_back_to_the_line_regex(self):
        self.assertTrue(pc.has_top_level_pruning(front("pruning: [unclosed\n")))
        self.assertFalse(pc.has_top_level_pruning(front("title: [unclosed\n")))

    def test_no_front_matter_is_still_false(self):
        self.assertFalse(pc.has_top_level_pruning(b"# no front matter\n"))


class TheParseIsSkippedWhereItCannotMatter(unittest.TestCase):

    def test_front_matter_without_the_word_or_a_backslash_is_answered_without_parsing(self):
        with mock.patch.object(pc, "parse_frontmatter_mapping",
                               side_effect=AssertionError("parsed a record that cannot "
                                                          "carry the key")):
            self.assertFalse(pc.has_top_level_pruning(front("uid: x\ntitle: plain\n")))

    def test_a_backslash_anywhere_still_parses(self):
        """Conservative on purpose: any backslash (a Windows path, a regex) parses."""
        with mock.patch.object(pc, "parse_frontmatter_mapping",
                               return_value={"title": "c:\\x"}) as parse:
            self.assertFalse(pc.has_top_level_pruning(front('title: "c:\\\\x"\n')))
        parse.assert_called_once()


if __name__ == "__main__":
    unittest.main()
