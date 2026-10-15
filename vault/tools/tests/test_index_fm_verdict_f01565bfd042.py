#!/usr/bin/env python3
"""The index records the strict-parse verdict of the rows that mention a trigger word — task f01565bfd042 (A213 2584, 2588, evt 139;
Metis 641).

THE DEFECT: two readers of one fact. `process_file` reads a record's fields with tolerant line matchers, so a file whose front
matter is not valid YAML still gets an ordinary row (`a0e0f101`: `type: note`); the board parser (`roadmap._split_frontmatter`)
reads the same file strictly and calls it unreadable. Nothing in the row said they disagree.

THE CURE under test: every row `process_file` writes whose bytes mention `release-plan` or `roadmap` (the board's candidate test)
carries `_fm_parse` ("ok" or "unreadable"), `_fm_sha256` (the hash of the exact front-matter text that verdict was taken on) and,
when the parse is ok, `_fm_type` (the `type` the strict reader reads: the row's own `type` is the tolerant matcher's and differs
on a tagged, anchored, folded or repeated `type:`), all from `lib/frontmatter_verdict`, which calls `roadmap.frontmatter_slice`
and `roadmap.parse_frontmatter_slice`: the board parser's own cut and parse, not copies. A row that mentions neither word
carries no stamp (it is not a candidate).

What these tests defend, in the order a regression would be cheapest to make:
  1. the verdict equals the board parser's on every shape a mentioning row can exist for (and the hash is of the bytes it parsed);
  2. the hash is of the front matter and of nothing else (an edited body keeps it, an edited front matter changes it);
  3. a front-matter key named like a computed one never reaches the row;
  4. the stamp goes to the rows that mention a word and to no other, by the same two words the board searches for, tested on the
     bytes the index WRITER writes (a real rebuild of a scratch Studio, both index files);
  5. the CENSUS: on every file in THIS vault whose bytes mention `release-plan` or `roadmap`, the index's verdict equals the
     board parser's, and no stamped-ok row hides a file the strict reader types as a plan or a roadmap;
  6. the files that derive the verdict are derivation inputs, so a change to them recomputes every row.

mutate_index_fm_verdict_f01565bfd042.py removes each mechanism in turn and shows these go red.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
# The mutation harness runs these tests against a MUTATED COPY of vault/tools while the census still reads this vault.
TOOLS = Path(os.environ.get("TROPO_TOOLS_UNDER_TEST") or TESTS.parent).resolve()
ROOT = Path(os.environ.get("TROPO_ROOT_UNDER_TEST") or TOOLS.parents[1]).resolve()
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import frontmatter_verdict, index_surfaces, roadmap  # noqa: E402

_REBUILD = {}


def rebuild():
    if "module" not in _REBUILD:
        spec = importlib.util.spec_from_file_location("tropo_rebuild_index_for_fm_verdict", TOOLS / "tropo-rebuild-index.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _REBUILD["module"] = module
    return _REBUILD["module"]


#: Every shape a MENTIONING row can exist for (the indexer's own regex needs `---\n ... \n---`), named for what separates the two
#: readers. Each title carries a trigger word, so each row is a candidate and is stamped.
SHAPES = {
    "clean": "---\nuid: aaaaaa01\ntype: note\ntitle: A plain roadmap note\n---\n\nBody.\n",
    # a0e0f101: `: ` inside a plain scalar, so the YAML is invalid; the tolerant reader sees `type: note` and a title.
    "colon-in-a-plain-title": "---\nuid: aaaaaa02\ntype: note\ntitle: Mentions release-plan and type: roadmap\n---\n\ntype: release-plan\n",
    "unclosed-flow-list": "---\nuid: aaaaaa03\ntype: note\ntitle: Flow roadmap\ntags: [a, b\n---\n\nBody.\n",
    "tab-indented-key": "---\nuid: aaaaaa04\ntype: note\ntitle: Tab roadmap\n\tbad: value\n---\n\nBody.\n",
    # The two cuts differ: the board's slice keeps the newline after the opening fence, the indexer's regex drops it, and a line
    # that merely STARTS with `---` ends the front matter for both.
    "dashes-with-trailing-text": ("---\nuid: aaaaaa05\ntype: note\ntitle: Dashes roadmap\nnote: |\n  text\n--- trailing text\nmore: y\n---\n\nBody\n"),
    "duplicate-keys-are-fine-to-yaml": "---\nuid: aaaaaa06\ntype: note\ntitle: One roadmap\ntitle: Two roadmap\n---\n\nBody.\n",
}

#: Front matter that PARSES, in which the tolerant matcher's `type` and the strict reader's differ (found by probing 17 spellings
#: of a `type:` line against both readers). The strict type is a plan; the row's type is not. name -> (text, strict type).
TYPE_DISAGREEMENTS = {
    "type-with-a-yaml-tag": ("---\nuid: aaaaaa0c\ntype: !!str release-plan\ntitle: Tagged roadmap\n---\n\nBody.\n", "release-plan"),
    "type-with-an-anchor": ("---\nuid: aaaaaa0d\ntype: &t release-plan\ntitle: Anchored roadmap\n---\n\nBody.\n", "release-plan"),
    "type-as-a-folded-scalar": ("---\nuid: aaaaaa0e\ntype: >-\n  release-plan\ntitle: Folded roadmap\n---\n\nBody.\n", "release-plan"),
    "type-repeated-first-is-note": ("---\nuid: aaaaaa0f\ntype: note\ntype: roadmap\ntitle: Repeated roadmap\n---\n\nBody.\n", "roadmap"),
}

#: Front matter that parses and whose strict type needs the board's strip (a quoted value with padding).
TYPE_PADDED = ("---\nuid: aaaaaa10\ntype: \" release-plan \"\ntitle: Padded roadmap\n---\n\nBody.\n", "release-plan")

#: Rows that mention neither word: not candidates for the board's finders, so no stamp, readable or not.
QUIET = {
    "quiet-clean": "---\nuid: aaaaab01\ntype: note\ntitle: A plain note\n---\n\nBody.\n",
    "quiet-unreadable": "---\nuid: aaaaab02\ntype: note\ntitle: Quiet and broken\ntags: [a, b\n---\n\nBody.\n",
    # The FILE mentions the word, the ROW does not: "mentions" is the row's bytes, which is what the board's byte filter reads.
    "word-only-in-the-body": "---\nuid: aaaaab03\ntype: note\ntitle: Body only\n---\n\nThis body talks about the roadmap and a release-plan.\n",
}


def board(text: str):
    """(verdict, the exact string the board parser hands to the YAML loader or None) from `roadmap._split_frontmatter`."""
    seen = []
    real = roadmap.fast_yaml.safe_load

    def spy(front):
        seen.append(front)
        return real(front)

    with mock.patch.object(roadmap.fast_yaml, "safe_load", spy):
        try:
            roadmap._split_frontmatter(text)
            return "ok", seen[0]
        except roadmap.UnreadableRoadmap:
            return "unreadable", (seen[0] if seen else None)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def writer_bytes(row: dict) -> bytes:
    """The line the index writer writes for `row`."""
    return index_surfaces._encode_jsonl_rows([row])


class TheRowCarriesTheBoardParsersVerdict(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fm-verdict-")).resolve()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, True))

    def row(self, name: str, text: str, *, binary: bool = False):
        path = self.tmp / f"{name}.md"
        if binary:
            path.write_bytes(text.encode("utf-8"))
        else:
            path.write_text(text, encoding="utf-8")
        return path, rebuild().process_file(path)

    def stamp(self, row):
        """(_fm_parse, _fm_sha256) of a row that mentions a word; a missing stamp is a failed assertion, never a KeyError."""
        self.assertIn("_fm_parse", row, "the row mentions a trigger word and carries no _fm_parse")
        self.assertIn("_fm_sha256", row, "the row mentions a trigger word and carries no _fm_sha256")
        return row["_fm_parse"], row["_fm_sha256"]

    def test_the_verdict_equals_the_board_parsers_on_every_shape_and_the_hash_is_of_the_bytes_it_parsed(self):
        for name, text in SHAPES.items():
            with self.subTest(shape=name):
                path, row = self.row(name, text)
                self.assertIsNotNone(row, f"{name}: no row was made, so the shape does not test the verdict")
                expected, parsed = board(path.read_text(encoding="utf-8", errors="replace"))
                self.assertEqual(row.get("_fm_parse"), expected,
                                 f"{name}: the index recorded _fm_parse {row.get('_fm_parse')!r} where the board parser says {expected!r}")
                self.assertIsNotNone(parsed, f"{name}: premise, the board parser reached the YAML loader")
                self.assertEqual(row.get("_fm_sha256"), sha(parsed),
                                 f"{name}: _fm_sha256 is not the hash of the exact text the board parser hands to the YAML loader")

    def test_the_unreadable_shapes_are_marked_and_the_clean_ones_are_not(self):
        marked = {}
        for name, text in SHAPES.items():
            marked[name] = self.stamp(self.row(name, text)[1])[0]
        self.assertEqual(marked["clean"], "ok")
        self.assertEqual(marked["duplicate-keys-are-fine-to-yaml"], "ok")
        self.assertEqual(marked["colon-in-a-plain-title"], "unreadable", "the a0e0f101 shape is not marked")
        self.assertEqual(marked["unclosed-flow-list"], "unreadable")
        self.assertEqual(marked["tab-indented-key"], "unreadable")
        self.assertEqual(marked["dashes-with-trailing-text"], "ok")

    def test_the_a0e0f101_shape_keeps_its_tolerant_fields_and_gains_only_the_verdict(self):
        _path, row = self.row("a0e0f101x", SHAPES["colon-in-a-plain-title"])
        self.assertEqual(row["type"], "note", "the tolerant reader's fields must not change")
        self.assertEqual(row["title"], "Mentions release-plan and type: roadmap")
        self.assertEqual(self.stamp(row)[0], "unreadable")

    def test_the_hash_is_of_the_front_matter_and_of_nothing_else(self):
        base = "---\nuid: aaaaaa07\ntype: note\ntitle: Same roadmap front matter\n---\n\n"
        _p, one = self.row("hash-one", base + "A body.\n")
        _p, two = self.row("hash-two", base.replace("aaaaaa07", "aaaaaa08") + "A different body entirely.\n")
        _p, three = self.row("hash-three", base.replace("Same roadmap", "Edited roadmap") + "A body.\n")
        self.assertNotEqual(self.stamp(one)[1], self.stamp(two)[1], "premise: the uid differs, so the front matter differs")
        same = base + "A body.\n"
        _p, again = self.row("hash-again", same)
        _p, other_body = self.row("hash-body", same.replace("A body.", "Another body."))
        self.assertEqual(self.stamp(again)[1], self.stamp(other_body)[1], "an edited body changed the front-matter hash")
        self.assertNotEqual(self.stamp(one)[1], self.stamp(three)[1], "an edited front matter kept the hash")

    def test_the_hash_is_computed_over_the_text_the_board_reads_so_a_file_with_crlf_lines_agrees(self):
        # The board reads with Path.read_text, which translates CRLF to LF; the indexer's own byte regex needs only the opening
        # fence to be `---\n`, so a front matter whose lines end in CRLF still gets a row. The hash must be of the TRANSLATED text,
        # or the board would compute another hash for the same file and never recognise the row.
        raw = b"---\nuid: aaaaaa09\r\ntype: note\r\ntitle: Crlf inner roadmap\r\n---\n\nBody\n"
        path, row = self.row("crlf-inner", raw.decode("utf-8"), binary=True)
        self.assertIsNotNone(row, "premise: the indexer makes a row for this shape")
        translated = path.read_text(encoding="utf-8", errors="replace")
        untranslated = raw.decode("utf-8")
        self.assertNotEqual(frontmatter_verdict.front_sha256(translated), frontmatter_verdict.front_sha256(untranslated),
                            "premise: newline translation changes this file's front-matter hash")
        self.assertEqual(self.stamp(row)[1], frontmatter_verdict.front_sha256(translated),
                         "the row's hash is not of the text the board reads (CRLF translated)")

    def test_ordinary_fm_front_matter_keys_stay_reflected_on_a_quiet_row_and_on_a_mentioning_row(self):
        """Metis 665: the computed keys are underscore-prefixed, so a record whose own front matter has `fm_parse`, `fm_sha256` or
        `fm_type` keeps them as ordinary fields, whether or not its row is stamped."""
        mine = "fm_parse: mine\nfm_sha256: mine\nfm_type: mine\n"
        _p, quiet = self.row("ordinary-quiet", "---\nuid: aaaaaa0b\ntype: note\ntitle: Ordinary\n" + mine + "---\n\nBody.\n")
        for key in ("fm_parse", "fm_sha256", "fm_type"):
            self.assertEqual(quiet.get(key), "mine", f"a front-matter key {key} was lost from a row that carries no stamp")
        self.assertFalse([k for k in quiet if k.startswith("_fm_")], "a quiet row carries a computed key")
        _p, loud = self.row("ordinary-mentioning", "---\nuid: aaaaaa0a\ntype: note\ntitle: Ordinary roadmap\n" + mine + "---\n\nBody.\n")
        for key in ("fm_parse", "fm_sha256", "fm_type"):
            self.assertEqual(loud.get(key), "mine", f"a front-matter key {key} was lost from a stamped row")
        verdict, digest = self.stamp(loud)
        self.assertEqual((verdict, len(digest), loud.get("_fm_type")), ("ok", 64, "note"),
                         "the ordinary fm_* keys changed the computed stamp")

    def test_a_front_matter_key_named_like_a_computed_one_cannot_forge_it(self):
        forged = "_fm_parse: bogus\n_fm_sha256: bogus\n_fm_type: bogus\n"
        _p, quiet = self.row("forge-quiet", "---\nuid: aaaaaa11\ntype: note\ntitle: Forge\n" + forged + "---\n\nBody.\n")
        self.assertFalse([k for k in quiet if k.startswith("_fm_")],
                         "a front-matter key named _fm_* reached a row that carries no stamp")
        _p, loud = self.row("forge-mentioning", "---\nuid: aaaaaa12\ntype: note\ntitle: Forge roadmap\n" + forged + "---\n\nBody.\n")
        verdict, digest = self.stamp(loud)
        self.assertEqual((verdict, len(digest), loud.get("_fm_type")), ("ok", 64, "note"),
                         "a front-matter key named _fm_* replaced a computed value")

    def test_fm_type_is_the_type_the_board_parser_reads_on_every_shape(self):
        shapes = dict(SHAPES)
        shapes.update({name: text for name, (text, _strict) in TYPE_DISAGREEMENTS.items()})
        shapes["type-padded"] = TYPE_PADDED[0]
        for name, text in shapes.items():
            with self.subTest(shape=name):
                path, row = self.row(name, text)
                self.assertIsNotNone(row, f"{name}: no row was made")
                verdict, _digest = self.stamp(row)
                read = path.read_text(encoding="utf-8", errors="replace")
                self.assertEqual(verdict, board(read)[0], f"{name}: the verdict is not the board parser's, so there is no type to compare")
                if verdict == "ok":
                    front = roadmap._split_frontmatter(read)
                    want = str(front.get("type") or "").strip()
                    self.assertIn("_fm_type", row, f"{name}: the parse is ok and the row carries no _fm_type")
                    self.assertEqual(row["_fm_type"], want, f"{name}: _fm_type {row['_fm_type']!r} is not the type the board parser reads")
                else:
                    self.assertNotIn("_fm_type", row, f"{name}: an unreadable front matter has no type to record")

    def test_the_type_the_tolerant_reader_hides_is_recorded_as_the_strict_type(self):
        for name, (text, strict) in TYPE_DISAGREEMENTS.items():
            with self.subTest(shape=name):
                _path, row = self.row(name, text)
                verdict, _digest = self.stamp(row)
                self.assertEqual(verdict, "ok", f"{name}: premise, this front matter parses")
                self.assertNotEqual(row["type"], strict, f"{name}: premise, the row's own type is not the strict one ({row['type']!r})")
                self.assertEqual(row.get("_fm_type"), strict, f"{name}: the strict type {strict!r} is not recorded (_fm_type {row.get('_fm_type')!r})")
        _path, row = self.row("type-padded", TYPE_PADDED[0])
        self.assertEqual(row.get("_fm_type"), TYPE_PADDED[1], "_fm_type is not stripped as the board's finders strip the type")

    def test_every_other_key_of_a_row_is_unchanged_by_the_verdict(self):
        path, row = self.row("others", SHAPES["clean"])
        without = {k: v for k, v in row.items() if k not in ("_fm_parse", "_fm_sha256", "_fm_type")}
        self.assertEqual(sorted(without), ["created", "description", "file_ext", "member_of", "modified", "owner", "schema_version",
                                           "state", "tags", "title", "type", "uid"], "the verdict added more than its three keys")
        self.assertEqual(sorted(k for k in row if k.startswith("_fm_")), ["_fm_parse", "_fm_sha256", "_fm_type"])
        self.assertEqual((frontmatter_verdict.KEY_PARSE, frontmatter_verdict.KEY_SHA256, frontmatter_verdict.KEY_TYPE),
                         ("_fm_parse", "_fm_sha256", "_fm_type"), "the key names are the contract the board reads")


class TheStampGoesToTheRowsThatMentionAWordAndToNoOther(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fm-verdict-mention-")).resolve()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, True))

    def row(self, name: str, text: str):
        path = self.tmp / f"{name}.md"
        path.write_text(text, encoding="utf-8")
        return rebuild().process_file(path)

    def test_a_row_that_mentions_neither_word_carries_no_stamp_readable_or_not(self):
        for name, text in QUIET.items():
            with self.subTest(shape=name):
                row = self.row(name, text)
                self.assertIsNotNone(row, f"{name}: no row was made")
                line = writer_bytes(row)
                self.assertFalse(any(word.encode() in line for word in frontmatter_verdict.TRIGGER_WORDS),
                                 f"{name}: premise, this row's written bytes mention a trigger word")
                self.assertNotIn("_fm_parse", row, f"{name}: a row that is not a candidate carries a verdict")
                self.assertNotIn("_fm_sha256", row)

    def test_each_trigger_word_alone_stamps_the_row_wherever_in_the_row_it_is(self):
        # The word in the title, in the type, in the tags, and in the file name (the row's path): the board's byte filter
        # reads the whole line, so each of these makes the row a candidate.
        cases = {
            "release-plan in the title": ("a-title-aaaac001", "title: A release-plan title\ntags: [x]"),
            "roadmap in the title": ("b-title-aaaac002", "title: A roadmap title\ntags: [x]"),
            "release-plan in the tags": ("c-tags-aaaac003", "title: Tagged\ntags: [release-plan]"),
            "roadmap in the tags": ("d-tags-aaaac004", "title: Tagged\ntags: [roadmap]"),
            "roadmap in the file name": ("roadmap-name-aaaac005", "title: Named\ntags: [x]"),
            "release-plan in the file name": ("release-plan-name-aaaac006", "title: Named\ntags: [x]"),
        }
        for label, (stem, fields) in cases.items():
            with self.subTest(case=label):
                uid = stem.rsplit("-", 1)[-1]
                row = self.row(stem, f"---\nuid: {uid}\ntype: note\n{fields}\n---\n\nBody.\n")
                self.assertIsNotNone(row)
                self.assertIn("_fm_parse", row, f"{label}: a row that mentions a trigger word carries no verdict")
                self.assertEqual(row["_fm_parse"], "ok")

    def test_the_two_words_are_the_boards_and_there_is_one_list_of_them(self):
        self.assertEqual(tuple(frontmatter_verdict.TRIGGER_WORDS), ("release-plan", "roadmap"))

    def test_mentions_is_the_one_predicate_and_the_stamp_decision_goes_through_it(self):
        """A213 2603: if the indexer decided 'mentions' by another test than the board, that would be two readers of one fact."""
        self.assertEqual(frontmatter_verdict.mentions(b'{"title":"a release-plan and a roadmap"}'), ("release-plan", "roadmap"))
        self.assertEqual(frontmatter_verdict.mentions(b'{"title":"nothing here"}'), ())
        self.assertEqual(frontmatter_verdict.mentions(b'{"path":"vault/files/some-roadmap-aaaa0001.md"}'), ("roadmap",))
        self.assertTrue(frontmatter_verdict.row_mentions({"title": "a roadmap"}), "premise: this row mentions a word")
        with mock.patch.object(frontmatter_verdict, "mentions", lambda line: ()):
            self.assertFalse(frontmatter_verdict.row_mentions({"title": "a roadmap"}),
                             "the stamp decision has its own word test: it does not go through mentions()")

    def test_the_word_list_is_read_without_a_yaml_loader(self):
        # The board's cheap path imports this module on EVERY call to read two words; it must not pay for the YAML loader to do it.
        code = ("import sys; sys.path.insert(0, %r); from lib import frontmatter_verdict as fv; "
                "print(fv.TRIGGER_WORDS, 'lib.roadmap' in sys.modules, 'yaml' in sys.modules)" % str(TOOLS))
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "('release-plan', 'roadmap') False False",
                         "importing the verdict module loaded lib.roadmap or the YAML loader")

    def test_the_mention_test_reads_the_bytes_the_index_writer_writes(self):
        rows = [
            {"uid": "aaaa0001", "type": "release-plan", "title": "x"},
            {"uid": "aaaa0002", "type": "note", "title": "talks about the roadmap"},
            {"uid": "aaaa0003", "type": "note", "tags": ["a", "release-plan"]},
            {"uid": "aaaa0004", "type": "note", "path": "vault/files/some-roadmap-aaaa0004.md"},
            {"uid": "aaaa0005", "type": "note", "relations": [{"to": "x", "kind": "roadmap"}]},
            {"uid": "aaaa0006", "type": "note", "roadmap_link": "no value mentions it"},
            {"uid": "aaaa0007", "type": "note", "title": "café — plain"},
            {"uid": "aaaa0008", "type": "note", "title": "road map and release plan, spaced"},
            {"uid": "aaaa0009", "type": "note", "title": "ROADMAP in capitals"},
        ]
        decided = {}
        for row in rows:
            written = any(word.encode() in writer_bytes(row) for word in frontmatter_verdict.TRIGGER_WORDS)
            decided[row["uid"]] = frontmatter_verdict.row_mentions(row)
            self.assertEqual(decided[row["uid"]], written,
                             f"row {row['uid']}: the stamp decision and the writer's bytes disagree (stamp says {decided[row['uid']]})")
        self.assertEqual([uid for uid, mentions in decided.items() if mentions],
                         ["aaaa0001", "aaaa0002", "aaaa0003", "aaaa0004", "aaaa0005", "aaaa0006"],
                         "premise: the battery separates mentioning rows from the rest")

    def test_a_row_that_cannot_be_encoded_is_treated_as_mentioning(self):
        # stamping is the safe side: a reader that finds a stamp can only skip a file it has verified
        self.assertTrue(frontmatter_verdict.row_mentions({"uid": "aaaa0010", "title": object()}))


SCRATCH_ENTRIES = {
    # name: (front matter + body)
    "a-clean-plan-aaaa0001": "---\nuid: aaaa0001\ntype: release-plan\ntitle: A clean plan\nstatus: draft\n---\n\nBody.\n",
    "a0e-shape-aaaa0002": "---\nuid: aaaa0002\ntype: note\ntitle: Mentions release-plan and type: roadmap\n---\n\nBody.\n",
    "plain-aaaa0003": "---\nuid: aaaa0003\ntype: note\ntitle: Plain note\n---\n\nThis body mentions the roadmap only here.\n",
    "broken-aaaa0004": "---\nuid: aaaa0004\ntype: note\ntitle: Broken plain\ntags: [a, b\n---\n\nBody.\n",
    # An archived plan lands in the ARCHIVE index, which the board also reads.
    "an-old-plan-aaaa0005": "---\nuid: aaaa0005\ntype: release-plan\ntitle: An old plan\nstate: archived\n---\n\nBody.\n",
    "an-old-broken-roadmap-aaaa0006": "---\nuid: aaaa0006\ntype: roadmap\ntitle: Old: broken roadmap\nstate: archived\n---\n\nBody.\n",
    # A plan the row's tolerant type does not call one: the strict reader reads `release-plan` through the YAML tag.
    "a-tagged-plan-aaaa0007": "---\nuid: aaaa0007\ntype: !!str release-plan\ntitle: A tagged plan\nstatus: draft\n---\n\nBody.\n",
}


class TheWrittenIndexLinesCarryTheStampOnlyWhereTheRowMentions(unittest.TestCase):
    """A real rebuild of a scratch Studio with this tree's tools, and the lines it WROTE to both index files: a stamp lost, added
    or moved by anything between `process_file` and the writer shows here and nowhere else."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="fm-verdict-studio-")).resolve()
        root = cls.root = cls.tmp / "studio"
        (root / ".tropo").mkdir(parents=True)
        (root / "vault" / "files").mkdir(parents=True)
        tools = root / "vault" / "tools"
        tools.mkdir(parents=True)
        for py_file in TOOLS.glob("*.py"):
            shutil.copy2(py_file, tools / py_file.name)
        shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        capsules = root / "vault" / "capsules"
        (capsules / "templates").mkdir(parents=True)
        shutil.copy2(ROOT / "vault" / "capsules" / "tropo-note.capsule.md", capsules / "tropo-note.capsule.md")
        shutil.copy2(ROOT / "vault" / "capsules" / "templates" / "note.template.md", capsules / "templates" / "note.template.md")
        shutil.copy2(ROOT / ".tropo" / "boot-config.md", root / ".tropo" / "boot-config.md")
        (root / ".tropo" / "studio-identity.md").write_text(
            "---\nstudio_id: beef0000\nmint_prefix: beef\ncreated: '2026-07-26'\nminted_by: fixture\nhq_registered: false\n"
            "schema_version: 1\nentity_name: fm-verdict-fixture-studio\n---\n", encoding="utf-8")
        for name, text in SCRATCH_ENTRIES.items():
            (root / "vault" / "files" / f"{name}.md").write_text(text, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
        cls.done = subprocess.run([sys.executable, "-B", "vault/tools/tropo-rebuild-index.py", "--apply", "--vault-path", "."],
                                  cwd=str(root), env=env, capture_output=True, text=True, timeout=600)
        cls.lines = {}
        for name in ("00-index.jsonl", "00-archive-index.jsonl"):
            path = root / "vault" / name
            cls.lines[name] = path.read_bytes().splitlines() if path.is_file() else []

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def written(self):
        """[(index file name, the line's bytes, its row)] for every row of both index files that process_file made (vault/files)."""
        out = []
        for name, lines in self.lines.items():
            for line in lines:
                row = json.loads(line)
                if str(row.get("path", "")).startswith("vault/files/"):
                    out.append((name, line, row))
        return out

    def by_uid(self, uid):
        for name, line, row in self.written():
            if row.get("uid") == uid:
                return name, line, row
        self.fail(f"premise: the scratch rebuild wrote no row for {uid}; rebuild exit {self.done.returncode}: {self.done.stderr[-400:]}")

    def test_the_scratch_rebuild_ran(self):
        self.assertEqual(self.done.returncode, 0, self.done.stdout[-600:] + self.done.stderr[-600:])
        self.assertGreaterEqual(len(self.written()), len(SCRATCH_ENTRIES), "premise: every entry has a row")

    def test_a_written_line_is_stamped_exactly_when_its_bytes_mention_a_word(self):
        rows = self.written()
        self.assertGreaterEqual(len(rows), len(SCRATCH_ENTRIES))
        for name, line, row in rows:
            with self.subTest(uid=row.get("uid"), index=name):
                mentions = any(word.encode() in line for word in frontmatter_verdict.TRIGGER_WORDS)
                stamped = b'"_fm_parse"' in line
                self.assertEqual(stamped, mentions,
                                 f"{row.get('uid')}: the written line {'mentions' if mentions else 'mentions no'} trigger word "
                                 f"and is {'' if stamped else 'not '}stamped")
                self.assertEqual(b'"_fm_sha256"' in line, stamped, f"{row.get('uid')}: _fm_parse and _fm_sha256 travel together")

    def test_each_scratch_row_carries_the_verdict_the_board_parser_gives_its_file(self):
        expected = {"aaaa0001": "ok", "aaaa0002": "unreadable", "aaaa0003": None, "aaaa0004": None,
                    "aaaa0005": "ok", "aaaa0006": "unreadable", "aaaa0007": "ok"}
        for uid, want in expected.items():
            with self.subTest(uid=uid):
                _name, _line, row = self.by_uid(uid)
                self.assertEqual(row.get("_fm_parse"), want)
                if want is None:
                    self.assertNotIn("_fm_sha256", row)
                    self.assertNotIn("_fm_type", row)
                    continue
                file = next(self.root.glob(f"vault/files/*-{uid}.md"))
                text = file.read_text(encoding="utf-8", errors="replace")
                self.assertEqual(board(text)[0], want, "premise: the board parser agrees with the expectation")
                self.assertEqual(row.get("_fm_sha256"), sha(board(text)[1]), "the written hash is not of the text the board parses")
                if want == "ok":
                    self.assertEqual(row.get("_fm_type"), frontmatter_verdict.strict_type(roadmap._split_frontmatter(text)),
                                     "the written _fm_type is not the type the board parser reads")
                else:
                    self.assertNotIn("_fm_type", row)

    def test_the_computed_keys_are_in_the_sqlite_projection_too(self):
        import sqlite3
        with sqlite3.connect(self.root / "vault" / "00-index.sqlite") as connection:
            found = connection.execute("SELECT fm_json FROM entries WHERE uid=?", ("aaaa0001",)).fetchone()
            quiet = connection.execute("SELECT fm_json FROM entries WHERE uid=?", ("aaaa0003",)).fetchone()
        self.assertTrue(found is not None and found[0] and quiet is not None, "premise: the scratch index has SQLite rows for both uids")
        blob = json.loads(found[0])
        self.assertEqual(blob.get("_fm_parse"), "ok", "the computed verdict is not in the SQLite blob")
        self.assertEqual(len(blob.get("_fm_sha256") or ""), 64)
        self.assertEqual(blob.get("_fm_type"), "release-plan")
        self.assertFalse([k for k in json.loads(quiet[0]) if k.startswith("_fm_")], "a quiet row's SQLite blob carries a computed key")

    def test_the_tool_family_rows_are_not_stamped_by_rule(self):
        """The 4 of 458 (A213 2603): rows of vault/tools/*.py come from process_tool_file, have no front matter at byte 0, and carry no
        verdict; the board reads them from source. This pins the rule, so a change to it is a decision."""
        mentioning = []
        for name, lines in self.lines.items():
            for line in lines:
                row = json.loads(line)
                if str(row.get("path", "")).startswith("vault/tools/") and any(w.encode() in line for w in frontmatter_verdict.TRIGGER_WORDS):
                    mentioning.append(row)
        self.assertTrue(mentioning, "premise: the scratch Studio has tool rows that mention a trigger word")
        self.assertEqual([r["path"] for r in mentioning if "_fm_parse" in r], [], "a tool-family row was stamped")

    def test_the_tagged_plan_is_a_plan_to_the_strict_reader_and_not_to_the_row(self):
        _name, _line, row = self.by_uid("aaaa0007")
        self.assertNotEqual(row.get("type"), "release-plan", "premise: the row's own type does not call it a plan")
        self.assertEqual(row.get("_fm_type"), "release-plan")

    def test_an_archived_row_is_stamped_in_the_archive_index_the_board_also_reads(self):
        for uid in ("aaaa0005", "aaaa0006"):
            with self.subTest(uid=uid):
                name, _line, row = self.by_uid(uid)
                self.assertEqual(name, "00-archive-index.jsonl", f"premise: {uid} is an archived row")
                self.assertIn("_fm_parse", row)

    def test_the_quiet_rows_are_in_the_index_unstamped(self):
        for uid in ("aaaa0003", "aaaa0004"):
            with self.subTest(uid=uid):
                name, line, row = self.by_uid(uid)
                self.assertEqual(name, "00-index.jsonl")
                self.assertNotIn(b'"_fm_parse"', line)


class TheVerdictFilesAreDerivationInputs(unittest.TestCase):
    def test_a_change_to_the_cut_the_parse_or_the_hash_recomputes_every_row(self):
        inputs = rebuild()._DERIVATION_IMPLEMENTATION_PATHS
        for rel in ("vault/tools/lib/frontmatter_verdict.py", "vault/tools/lib/roadmap.py", "vault/tools/lib/fast_yaml.py"):
            with self.subTest(path=rel):
                self.assertIn(rel, inputs, f"{rel} derives the verdict but is not a derivation input: rows built before a change "
                                           f"to it would keep an old verdict")
                self.assertTrue((ROOT / rel).is_file(), f"{rel} is not in this tree")


class TheCensusOfThisVault(unittest.TestCase):
    """Guard 5: on every governed file in THIS vault whose bytes mention `release-plan` or `roadmap`, a row that mentions a word
    carries the board parser's verdict, hash and type, so a reader that skips a row on `_fm_parse == "ok"`, a matching hash and an
    `_fm_type` that is not a trigger word skips exactly the files the strict reader would not call a plan or a roadmap."""

    def mention_files(self):
        out = []
        for home in ("vault/files", "vault/archive"):
            folder = ROOT / home
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.md")):
                try:
                    data = path.read_bytes()
                except OSError:
                    continue
                if any(word.encode() in data for word in frontmatter_verdict.TRIGGER_WORDS):
                    out.append(path)
        return out

    def test_the_index_verdict_equals_the_board_parsers_on_every_mention_file(self):
        files = self.mention_files()
        self.assertGreater(len(files), 50, f"premise: this vault has only {len(files)} files that mention the words; the census "
                                           f"would prove little")
        checked, unindexed, mismatches, hash_wrong, hidden_plans, unstamped, type_wrong = 0, 0, [], [], [], [], []
        quiet_plans = []
        unreadable = stamped = 0
        for path in files:
            row = rebuild().process_file(path)
            if row is None:
                unindexed += 1          # no row: the board's unknown() path reads it from source, as before
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            expected, parsed = board(text)
            checked += 1
            unreadable += expected == "unreadable"
            if not frontmatter_verdict.row_mentions({k: v for k, v in row.items() if k not in ("_fm_parse", "_fm_sha256")}, path.name):
                # a row that mentions no word is not a candidate (today's residual, unchanged): count the strict plans among them
                if expected == "ok" and str(roadmap._split_frontmatter(text).get("type") or "").strip() in ("release-plan", "roadmap"):
                    quiet_plans.append(path.name)
                if "_fm_parse" in row:
                    unstamped.append((path.name, "stamped although it mentions no word"))
                continue
            stamped += 1
            if row.get("_fm_parse") != expected:
                mismatches.append((path.name, row.get("_fm_parse"), expected))
                continue
            if expected == "ok":
                if row.get("_fm_sha256") != frontmatter_verdict.front_sha256(text):
                    hash_wrong.append(path.name)
                strict_type = frontmatter_verdict.strict_type(roadmap._split_frontmatter(text))
                if row.get("_fm_type") != strict_type:
                    type_wrong.append((path.name, row.get("_fm_type"), strict_type))
                if strict_type in frontmatter_verdict.TRIGGER_WORDS and row.get("type") != strict_type:
                    hidden_plans.append((path.name, row.get("type"), strict_type))
        self.assertGreater(stamped, 50, "premise: the census saw only a handful of mentioning rows")
        self.assertEqual(mismatches, [], f"the index verdict differs from the board parser's on {len(mismatches)} of {stamped} "
                                         f"mentioning rows (name, index, board): {mismatches[:5]}")
        self.assertEqual(unstamped, [], f"stamp where the row mentions no word: {unstamped[:5]}")
        self.assertEqual(hash_wrong, [], f"_fm_sha256 is not the hash of the current front matter on {hash_wrong[:5]}")
        self.assertEqual(type_wrong, [], f"_fm_type is not the type the board parser reads on {type_wrong[:5]} (name, index, board)")
        print(f"\ncensus: {checked} indexed files that mention a word in their bytes; {stamped} of them have a row that mentions "
              f"one ({unreadable} unreadable to the board parser among all {checked}); {unindexed} without a row; "
              f"{len(hidden_plans)} strict plans or roadmaps whose row type is something else (their _fm_type says so); "
              f"{len(quiet_plans)} strict plans or roadmaps sit in rows that mention no word (today's disclosed residual)",
              file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
