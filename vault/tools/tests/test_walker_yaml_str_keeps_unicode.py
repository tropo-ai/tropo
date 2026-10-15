#!/usr/bin/env python3
"""`_yaml_str` writes non-ASCII characters as themselves, not as `\\uXXXX` escapes.

Task f015e7123ab1 (L1), fix 2. Re-derived against Argo's walker from MindBridge's
``ee68f21`` and its regression fix ``c4ccc98`` (their test of the same name).

The defect this pins: the walker quoted every frontmatter string with ``json.dumps``
at its default ``ensure_ascii=True``. A real YAML parser decodes the escapes, but
the readers that matter here do not: the walker's own ``_parse_scalar``, the
validator's and the indexer's ``get_scalar`` all strip the quotes and keep the six
characters ``\\u2019``. A curly apostrophe in a filename therefore read as a missing
source file (MindBridge saw four such files). An astral character (an emoji) was
written as a surrogate pair, which not even PyYAML reassembles.

``YamlStrTests`` (MindBridge's six, plus one found while re-deriving):

* **literal Unicode** dies if ``ensure_ascii`` goes back to its default;
* **YAML line breaks stay escaped** dies if U+0085/U+2028/U+2029 are written raw,
  which a YAML parser folds to a space inside a quoted scalar;
* **lone surrogate does not crash** dies if the UTF-8 guard is dropped;
* **non-strings still quote as JSON** dies on the ``ee68f21`` regression
  (``_yaml_str(None)`` raised; callers pass None and numbers);
* **ASCII unchanged** pins that nothing else moved;
* **characters YAML refuses stay escaped** (Argo, not in MindBridge's fix): DEL,
  the C1 controls and U+FFFE/U+FFFF are outside YAML's printable set. Written raw,
  PyYAML refuses the WHOLE frontmatter ("unacceptable character"), so one such
  character in a filename would make the entry unreadable to the validator and the
  indexer. The old ``json.dumps`` escaped them; ``ensure_ascii=False`` alone does not.

``NonAsciiSourcePathRoundTripTests`` (end to end through ``create-sidecar``): a file
whose name carries a curly apostrophe, an accent, CJK and an emoji is imported; the
sidecar and the entry carry the real characters in their bytes, PyYAML reads them
back exactly, the validator's sidecar pairing check finds the source (the escaped
form reads as a missing file), and the indexer's own scalar reader returns the real
path. A second file whose name carries U+2028 round-trips through PyYAML.

Every non-ASCII character below is built with chr(), so this source is pure ASCII and
holds no invisible character.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


WALKER = _load("tropo_import_walker_yaml_str_contract", "tropo-import-walker.py")

APOSTROPHE = chr(0x2019)            # RIGHT SINGLE QUOTATION MARK, the field case
E_ACUTE = chr(0xE9)
CJK = chr(0x6587) + chr(0x4EF6)     # "file"
ROCKET = chr(0x1F680)               # astral: json.dumps writes a surrogate pair
LINE_BREAKS = (chr(0x85), chr(0x2028), chr(0x2029))
YAML_UNPRINTABLE = (chr(0x7F), chr(0x80), chr(0x92), chr(0x9F), chr(0xFFFE), chr(0xFFFF))
ESCAPED_APOSTROPHE = "\\u2019"      # the six characters the old writer produced
ESCAPED_ROCKET_HIGH = "\\ud83d"


def _round_trip(value: str) -> str:
    return yaml.safe_load(f"source_path: {WALKER._yaml_str(value)}\n")["source_path"]


def _frontmatter_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    end = text.find("\n---", 4)
    assert end != -1, path
    return text[4:end]


class YamlStrTests(unittest.TestCase):
    def test_curly_apostrophe_is_written_literally_and_round_trips(self):
        name = f"04-external-work/Fiona{APOSTROPHE}s notes.md"
        out = WALKER._yaml_str(name)
        self.assertIn(APOSTROPHE, out)
        self.assertNotIn(ESCAPED_APOSTROPHE, out)
        self.assertEqual(_round_trip(name), name)

    def test_accents_cjk_and_emoji_round_trip(self):
        for name in (f"caf{E_ACUTE}.md", f"{CJK}.md", f"plan {ROCKET}.md"):
            with self.subTest(name=ascii(name)):
                self.assertNotIn("\\u", WALKER._yaml_str(name))
                self.assertEqual(_round_trip(name), name)

    def test_yaml_line_breaks_stay_escaped_and_survive(self):
        """U+0085, U+2028, U+2029 fold to a space inside a raw quoted scalar."""
        for ch in LINE_BREAKS:
            with self.subTest(codepoint=hex(ord(ch))):
                name = f"a{ch}b"
                self.assertNotIn(ch, WALKER._yaml_str(name))
                self.assertEqual(_round_trip(name), name)

    def test_characters_yaml_refuses_stay_escaped_and_survive(self):
        """Raw, each of these makes PyYAML refuse the whole document."""
        for ch in YAML_UNPRINTABLE:
            with self.subTest(codepoint=hex(ord(ch))):
                name = f"a{ch}b {APOSTROPHE}"
                out = WALKER._yaml_str(name)
                self.assertNotIn(ch, out)
                self.assertIn(APOSTROPHE, out, "the rest of the value must stay literal")
                self.assertEqual(_round_trip(name), name)

    def test_lone_surrogate_falls_back_to_escapes_instead_of_crashing(self):
        name = "bad" + chr(0xDCFF) + "name"
        out = WALKER._yaml_str(name)
        out.encode("utf-8")  # must be writable
        self.assertEqual(_round_trip(name), name)

    def test_non_string_values_are_still_quoted_as_json(self):
        """Callers pass None (an unmounted folder's mount_uid) and numbers."""
        for value, expected in ((None, "null"), (7, "7"), (True, "true")):
            with self.subTest(value=value):
                self.assertEqual(WALKER._yaml_str(value), expected)

    def test_ascii_output_is_unchanged(self):
        for name in ('plain.md', 'has "quotes" and \\ backslash: colon', "tab\there"):
            with self.subTest(name=name):
                self.assertEqual(WALKER._yaml_str(name), json.dumps(name))
                self.assertEqual(_round_trip(name), name)


class NonAsciiSourcePathRoundTripTests(unittest.TestCase):
    """create-sidecar end to end; the readers are the real ones."""

    NAME = f"Fiona{APOSTROPHE}s caf{E_ACUTE} {CJK} {ROCKET}.md"
    BREAK_NAME = "line" + chr(0x2028) + "break.md"

    @classmethod
    def setUpClass(cls) -> None:
        cls.validator = _load("tropo_validate_yaml_str_contract", "tropo-validate.py")
        cls.indexer = _load("tropo_rebuild_index_yaml_str_contract", "tropo-rebuild-index.py")
        cls._tmp = tempfile.TemporaryDirectory(prefix="walker_unicode_")
        cls.studio = Path(cls._tmp.name).resolve()
        (cls.studio / ".tropo-studio").mkdir()
        (cls.studio / "vault" / "files").mkdir(parents=True)
        cls.folder = cls.studio / "04-external-work" / "Notes"
        cls.folder.mkdir(parents=True)
        cls.imported = {}
        for name in (cls.NAME, cls.BREAK_NAME):
            source = cls.folder / name
            source.write_text("hello\n", encoding="utf-8")
            args = types.SimpleNamespace(
                source=str(source), run_uid=None, executive="test",
                mount_uid=None, mount_root=None,
            )
            WALKER.cmd_create_sidecar(args, cls.studio)
            sidecar = cls.folder / ".tropo-studio" / f"{name}.tropo.md"
            uid = yaml.safe_load(_frontmatter_text(sidecar))["uid"]
            cls.imported[name] = (sidecar, cls.studio / "vault" / "files" / f"{uid}.md")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_sidecar_and_entry_carry_the_real_characters_in_their_bytes(self):
        sidecar, entry = self.imported[self.NAME]
        for path in (sidecar, entry):
            with self.subTest(path=ascii(path.name)):
                front = _frontmatter_text(path)
                self.assertIn(APOSTROPHE, front)
                self.assertIn(ROCKET, front)
                self.assertNotIn(ESCAPED_APOSTROPHE, front)
                self.assertNotIn(ESCAPED_ROCKET_HIGH, front.lower())

    def test_sidecar_and_entry_round_trip_through_yaml(self):
        sidecar, entry = self.imported[self.NAME]
        self.assertEqual(yaml.safe_load(_frontmatter_text(sidecar))["source_path"], f"../{self.NAME}")
        front = yaml.safe_load(_frontmatter_text(entry))
        self.assertEqual(front["source_path"], f"04-external-work/Notes/{self.NAME}")
        self.assertEqual(front["original_path"], f"04-external-work/Notes/{self.NAME}")
        self.assertEqual(front["title"], self.NAME)

    def test_the_validator_finds_the_source_the_sidecar_names(self):
        """The escaped form reads as a missing file to this reader."""
        sidecar, _entry = self.imported[self.NAME]
        findings: list[str] = []
        self.validator._check_sidecar_pair(sidecar, self.folder, self.studio, findings)
        self.assertEqual(findings, [], "a non-ASCII source path read as a missing file")

    def test_the_indexer_reads_the_real_path_from_the_entry(self):
        _sidecar, entry = self.imported[self.NAME]
        self.assertEqual(
            self.indexer.get_scalar(_frontmatter_text(entry), "source_path"),
            f"04-external-work/Notes/{self.NAME}",
        )

    def test_a_yaml_line_break_in_a_filename_round_trips_through_yaml(self):
        sidecar, entry = self.imported[self.BREAK_NAME]
        for path in (sidecar, entry):
            with self.subTest(path=ascii(path.name)):
                self.assertNotIn(chr(0x2028), _frontmatter_text(path))
        self.assertEqual(
            yaml.safe_load(_frontmatter_text(sidecar))["source_path"], f"../{self.BREAK_NAME}"
        )
        self.assertEqual(
            yaml.safe_load(_frontmatter_text(entry))["source_path"],
            f"04-external-work/Notes/{self.BREAK_NAME}",
        )


if __name__ == "__main__":
    unittest.main()
