#!/usr/bin/env python3
"""Governed filename slugging and index-free UID resolution (dev-spec 74f85939).

Every behavioural case lives in `fixtures/governed-path-vectors.json`, which the
TypeScript adapter executes too. Neither implementation is the other's oracle;
both answer to the vectors. Cases added here that are not in the vectors would
be Python-only behaviour, which is exactly the drift the shared file exists to
prevent — so the vector-driven tests below assert the file's contents rather
than restating them.

The mutation tests are the governing proof, per the spec's Acceptance section:
each fallback / index-independence / anchoring mutation must make a named test
fail. They are written as adversarial plants over a throwaway Studio root and
never touch the live Vault.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
VECTORS = TOOLS / "tests" / "fixtures" / "governed-path-vectors.json"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gp = _load("governed_path_under_test", TOOLS / "lib" / "governed_path.py")


def _vectors() -> dict:
    return json.loads(VECTORS.read_text(encoding="utf-8"))


class SharedVectorFileTests(unittest.TestCase):
    """The contract file itself, before anything that reads it."""

    def test_the_vector_file_exists_and_declares_all_three_sections(self) -> None:
        data = _vectors()
        for section in ("slug_from_title", "governed_filename", "resolve"):
            self.assertIn(section, data, f"vectors are missing {section}")
            self.assertTrue(data[section], f"{section} is empty")

    def test_every_case_is_named_so_a_failure_says_which_one(self) -> None:
        data = _vectors()
        for section in ("slug_from_title", "governed_filename", "resolve"):
            for case in data[section]:
                self.assertIn("name", case, f"unnamed case in {section}: {case}")


class SlugVectorTests(unittest.TestCase):
    def test_the_latin_ranges_are_the_ones_the_vector_file_declares(self) -> None:
        """f015224bcb77: one fact in three places (this module, the TypeScript adapter, the vector file).
        Each suite compares its own copy with the file's, so they cannot drift apart unnoticed."""
        self.assertEqual([list(r) for r in gp.LATIN_RANGES], _vectors()["latin_letter_ranges"])

    def test_the_latin_ranges_are_a_script_table_from_one_unicode_version(self) -> None:
        """f015224bcb77, Metis G151 correction 3: the table is every code point whose Script is Latin in
        Scripts.txt of one named Unicode version, less a-z and A-Z (never dropped, so never a loss). So its rows
        are sorted and disjoint, and it leaves out the two Common signs inside Latin-1 (multiplication and
        division), which the earlier block-range table took in and needed a letter-category test to throw back
        out. The version and the code point count are declared once in the vector file and compared here; the
        TypeScript suite (GP1-m) checks the same table against its runtime's own Script property, which Python's
        unicodedata cannot give."""
        rows = [tuple(r) for r in gp.LATIN_RANGES]
        self.assertEqual(rows, sorted(rows))
        for (_, hi), (next_lo, _) in zip(rows, rows[1:]):
            self.assertLess(hi, next_lo, f"row ending {hi:#x} overlaps the next")
        for lo, hi in rows:
            self.assertLessEqual(lo, hi)
            for cp in (*range(0x41, 0x5B), *range(0x61, 0x7B), 0xD7, 0xF7):
                self.assertFalse(lo <= cp <= hi, f"U+{cp:04X} is not a Latin letter outside a-z, row {lo:#x}-{hi:#x}")
        source = _vectors()["latin_letter_ranges_source"]
        self.assertEqual(gp.LATIN_RANGES_UNICODE, source["unicode_version"])
        self.assertEqual(sum(hi - lo + 1 for lo, hi in rows), source["code_points"])

    def test_a_person_with_an_accent_is_minted_under_the_folded_name(self) -> None:
        """The writer entry point, not only slug_from_title: with readable minting on, José Zambrano is
        jose-zambrano-<uid>.md, and a title that loses a Latin letter is named for its uid alone."""
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / ".tropo-studio" / "readable-filenames.json"
            flag.parent.mkdir(parents=True)
            flag.write_text('{"enabled": true, "schema_version": 1}', encoding="utf-8")
            self.assertEqual(gp.mint_basename("b7c2d491", "José Zambrano", tmp), "jose-zambrano-b7c2d491.md")
            self.assertEqual(gp.mint_basename("b7c2d491", "Łukasz Żółć", tmp), "b7c2d491.md")
            # Metis G151 correction 3: a Latin modifier letter is a Latin letter with no plain form.
            self.assertEqual(gp.mint_basename("b7c2d491", "MᶜDonald", tmp), "b7c2d491.md")

    def test_slug_matches_every_shared_vector(self) -> None:
        for case in _vectors()["slug_from_title"]:
            with self.subTest(case=case["name"]):
                self.assertEqual(
                    gp.slug_from_title(case["title"]), case["slug"],
                    f"slug vector {case['name']!r} disagrees with the shared contract")

    def test_slug_never_exceeds_sixty_characters(self) -> None:
        """Asserted as a property, not only through the truncation cases."""
        for case in _vectors()["slug_from_title"]:
            slug = gp.slug_from_title(case["title"])
            if slug is not None:
                with self.subTest(case=case["name"]):
                    self.assertLessEqual(len(slug), 60)

    def test_slug_output_is_always_in_the_permitted_alphabet(self) -> None:
        import re
        allowed = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
        for case in _vectors()["slug_from_title"]:
            slug = gp.slug_from_title(case["title"])
            if slug is not None:
                with self.subTest(case=case["name"]):
                    self.assertRegex(slug, allowed)


class GovernedFilenameVectorTests(unittest.TestCase):
    def test_filename_matches_every_shared_vector(self) -> None:
        for case in _vectors()["governed_filename"]:
            with self.subTest(case=case["name"]):
                self.assertEqual(
                    gp.governed_filename(case["uid"], case["title"]),
                    case["filename"])

    def test_the_uid_is_always_the_anchored_suffix(self) -> None:
        """Identity lives in the suffix. A slug is decoration in front of it."""
        for case in _vectors()["governed_filename"]:
            with self.subTest(case=case["name"]):
                name = gp.governed_filename(case["uid"], case["title"])
                self.assertTrue(
                    name == f"{case['uid']}.md"
                    or name.endswith(f"-{case['uid']}.md"),
                    f"{name} does not carry {case['uid']} as an anchored suffix")


def _content(value) -> str:
    """A vector's file content: a string, or {before, repeat, times, after} for a file too
    large to write out in the vector file (f0151743324e). Expanded the same way in
    tropo-app/tests/governed-path-vectors.ts."""
    if isinstance(value, str):
        return value
    return value["before"] + value["repeat"] * value["times"] + value["after"]


class _Studio:
    """A throwaway Studio root. The live Vault is never touched."""

    def __init__(self, files: dict):
        self._tmp = tempfile.TemporaryDirectory(prefix="governed-path-")
        self.root = Path(self._tmp.name).resolve()
        for rel, content in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_content(content), encoding="utf-8")

    def close(self) -> None:
        self._tmp.cleanup()


class FilenameGuardVectorTests(unittest.TestCase):
    """P0-1: the UID gate applies to the WRITER entry point too.

    `governed_filename` had no validator, so a traversal-shaped uid produced
    `../../secret.md` and a writer would have created it there.
    """

    def test_filename_guards_match_every_shared_vector(self) -> None:
        for case in _vectors()["filename_guards"]:
            with self.subTest(case=case["name"]):
                if case["raises"] == "UNSAFE":
                    with self.assertRaises(gp.UnsafeGovernedPath):
                        gp.governed_filename(case["uid"], "Some Title")
                else:
                    gp.governed_filename(case["uid"], "Some Title")

    def test_a_traversal_uid_never_yields_a_traversal_filename(self) -> None:
        for bad in ("../../secret", "a/b", "..", "./x"):
            with self.subTest(uid=bad):
                with self.assertRaises(gp.UnsafeGovernedPath):
                    gp.governed_filename(bad, None)


class HomeEscapeTests(unittest.TestCase):
    """P0-2 second half: a governed HOME that is itself a symlink outward.

    Candidate-under-home passes trivially when the home escaped, so the home is
    canonicalized and required to stay under the real Studio root.
    """

    def test_a_home_symlinked_outside_the_studio_is_not_searched(self) -> None:
        studio = _Studio({"vault/agents/keep.md": "x\n"})
        self.addCleanup(studio.close)
        outside = studio.root.parent / f"outside-{studio.root.name}"
        outside.mkdir(parents=True, exist_ok=True)
        (outside / "secret-jj000001.md").write_text(
            "---\nuid: jj000001\n---\nsecret\n", encoding="utf-8")
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        files_home = studio.root / "vault" / "files"
        try:
            files_home.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this filesystem")
        self.assertIsNone(
            gp.resolve_governed_path("jj000001", studio.root),
            "vault/files pointed outside the Studio and was searched anyway — "
            "every candidate under an escaped home passes containment while "
            "every byte returned is outside")


class HomeIsALocationNotAPointerTests(unittest.TestCase):
    """A declared home that is a symlink to ANOTHER home inside the Studio.

    "Under the root" is not enough: `vault/files -> vault/agents` resolves
    inside the Studio and passes every containment check, while every agent
    record is served as a `vault/files` candidate and two homes silently
    become one. (Argus A145 third review.)
    """

    def test_a_home_symlinked_to_another_home_inside_the_studio_is_refused(self) -> None:
        studio = _Studio({
            "vault/agents/talos-ll000001.md": "---\nuid: ll000001\n---\nagent record\n",
        })
        self.addCleanup(studio.close)
        files_home = studio.root / "vault" / "files"
        try:
            files_home.symlink_to(studio.root / "vault" / "agents",
                                  target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this filesystem")

        found = gp.resolve_governed_path("ll000001", studio.root, home="vault/files")
        self.assertIsNone(
            found,
            "vault/files was a symlink to vault/agents and served an agent "
            "record as a files candidate — a governed home is a location, not "
            "a pointer to one")

    def test_the_real_home_still_resolves_the_control(self) -> None:
        studio = _Studio({
            "vault/agents/talos-ll000002.md": "---\nuid: ll000002\n---\nx\n",
        })
        self.addCleanup(studio.close)
        self.assertIsNotNone(
            gp.resolve_governed_path("ll000002", studio.root, home="vault/agents"),
            "control: a real, unsymlinked home must still resolve")


class FlagVectorTests(unittest.TestCase):
    def test_flag_matches_every_shared_vector(self) -> None:
        for case in _vectors()["flag"]:
            with self.subTest(case=case["name"]):
                files = {} if case["content"] is None else {gp.FLAG_PATH: case["content"]}
                studio = _Studio(files)
                self.addCleanup(studio.close)
                self.assertEqual(
                    gp.readable_minting_enabled(studio.root), case["enabled"],
                    f"flag vector {case['name']!r} disagrees with the shared contract")


class GuardVectorTests(unittest.TestCase):
    """Path containment (P0-2, Argus A145 review).

    Platform routes pass user-controlled identifiers into this resolver. Without
    UID-shape validation and a governed-home allowlist that is a local-file
    -disclosure surface, not a resolver.
    """

    def test_guards_match_every_shared_vector(self) -> None:
        studio = _Studio({"vault/files/aa000001.md": "---\nuid: aa000001\n---\nb\n"})
        self.addCleanup(studio.close)
        for case in _vectors()["guards"]:
            with self.subTest(case=case["name"]):
                kwargs = {"home": case["home"]} if case.get("home") else {}
                if case["raises"] == "UNSAFE":
                    with self.assertRaises(gp.UnsafeGovernedPath):
                        gp.resolve_governed_path(case["uid"], studio.root, **kwargs)
                else:
                    gp.resolve_governed_path(case["uid"], studio.root, **kwargs)

    def test_a_symlink_escaping_the_home_is_not_followed(self) -> None:
        """A file inside the home whose real path is outside it.

        Containment is checked on the RESOLVED path for exactly this: the
        directory listing looks entirely normal, and the bytes returned would
        be someone else's.
        """
        studio = _Studio({"outside/secret-hh000001.md": "---\nuid: hh000001\n---\nsecret\n"})
        self.addCleanup(studio.close)
        (studio.root / "vault" / "files").mkdir(parents=True, exist_ok=True)
        link = studio.root / "vault" / "files" / "innocent-hh000001.md"
        try:
            link.symlink_to(studio.root / "outside" / "secret-hh000001.md")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this filesystem")
        self.assertIsNone(
            gp.resolve_governed_path("hh000001", studio.root),
            "a symlink out of the governed home was followed — the listing "
            "looks normal and the bytes belong to someone else")

    def test_an_absolute_literal_outside_the_homes_is_refused(self) -> None:
        studio = _Studio({"outside/secret-hh000002.md": "---\nuid: hh000002\n---\nx\n"})
        self.addCleanup(studio.close)
        self.assertIsNone(
            gp.resolve_governed_path(
                "hh000002", studio.root,
                literal=studio.root / "outside" / "secret-hh000002.md"),
            "an absolute literal outside every governed home was read")


class FeatureFlagTests(unittest.TestCase):
    """Fail-closed, and only writers ever ask."""

    def _flag(self, content: str | None):
        files = {} if content is None else {gp.FLAG_PATH: content}
        studio = _Studio(files)
        self.addCleanup(studio.close)
        return gp.readable_minting_enabled(studio.root)

    def test_missing_malformed_and_wrong_typed_flags_all_read_false(self) -> None:
        for label, content in [
            ("missing", None),
            ("empty", ""),
            ("malformed json", "{not json"),
            ("json but not an object", "[]"),
            ("enabled as a string", '{"enabled": "true"}'),
            ("enabled as 1", '{"enabled": 1}'),
            ("no enabled key", '{"schema_version": 1}'),
        ]:
            with self.subTest(flag=label):
                self.assertFalse(self._flag(content), f"{label} must read false")

    def test_only_a_real_boolean_true_enables(self) -> None:
        self.assertTrue(self._flag('{"enabled": true, "schema_version": 1}'))

    def test_the_live_studio_flag_matches_the_ruled_flip(self) -> None:
        # Enabled TRUE since the 3d430852 row's flip (T54 step 13,
        # 2026-08-31). This test asserted Phase-1 false until that ruling
        # retired the premise — one fact, two readers, one updated: the flag
        # flipped while this assertion was left behind (found red at the T55
        # Stage B part-2 baseline, pre-existing at T54's close).
        root = TOOLS.parents[1]
        self.assertTrue(
            gp.readable_minting_enabled(root),
            "the live studio flag must be TRUE — flipped per the 3d430852 row "
            "(T54 step 13); false here means the flag artifact regressed")


class ResolveVectorTests(unittest.TestCase):
    def test_resolution_matches_every_shared_vector(self) -> None:
        for case in _vectors()["resolve"]:
            with self.subTest(case=case["name"]):
                studio = _Studio(case["files"])
                self.addCleanup(studio.close)
                kwargs = {}
                if case.get("home"):
                    kwargs["home"] = case["home"]
                if case.get("literal"):
                    kwargs["literal"] = studio.root / case["literal"]
                if case.get("literal_absolute_outside"):
                    kwargs["literal"] = studio.root / case["literal_absolute_outside"]

                if case["expect"] == "AMBIGUOUS":
                    with self.assertRaises(Exception, msg=(
                        "two files claiming one uid must fail LOUDLY — picking "
                        "one silently is how the wrong body gets indexed")):
                        gp.resolve_governed_path(case["uid"], studio.root, **kwargs)
                    continue
                if case["expect"] == "TOO_LONG":
                    with self.assertRaises(gp.FrontmatterTooLong, msg=(
                        "an identity read that stopped at the ceiling must be named, "
                        "never answered as no such record")):
                        gp.resolve_governed_path(case["uid"], studio.root, **kwargs)
                    continue

                got = gp.resolve_governed_path(case["uid"], studio.root, **kwargs)
                if case["expect"] is None:
                    self.assertIsNone(got)
                else:
                    self.assertIsNotNone(
                        got, f"expected {case['expect']}, resolved nothing")
                    self.assertEqual(
                        Path(got).resolve(),
                        (studio.root / case["expect"]).resolve())


class IndexIndependenceTests(unittest.TestCase):
    """AC5 / AC10. The reason this resolver exists at all.

    This studio's index froze for hours on 2026-08-07. If opening a governed
    file had required the index, there would have been no vault to repair it
    with. Resolution is a directory scan and must stay one.
    """

    def test_resolution_works_with_no_index_present_at_all(self) -> None:
        studio = _Studio({
            "vault/files/readable-cc000001.md": "---\nuid: cc000001\n---\nbody\n",
        })
        self.addCleanup(studio.close)
        self.assertFalse((studio.root / "vault" / "00-index.jsonl").exists())
        got = gp.resolve_governed_path("cc000001", studio.root)
        self.assertEqual(
            Path(got).name, "readable-cc000001.md",
            "resolution must not need the index — that is the whole contract")

    def test_resolution_survives_a_deliberately_corrupt_index(self) -> None:
        studio = _Studio({
            "vault/files/readable-cc000002.md": "---\nuid: cc000002\n---\nbody\n",
            "vault/00-index.jsonl": "{ this is not json at all\n",
        })
        self.addCleanup(studio.close)
        got = gp.resolve_governed_path("cc000002", studio.root)
        self.assertIsNotNone(got, "a corrupt index must be irrelevant, not fatal")

    def test_the_library_does_not_import_any_index_module(self) -> None:
        """The mechanism assertion behind the two behavioural tests above.

        Both would still pass on an implementation that imported the index and
        merely happened not to need it in the fixture. Mutation AC10 re-adds
        the import; this is what catches it.
        """
        source = (TOOLS / "lib" / "governed_path.py").read_text(encoding="utf-8")
        for forbidden in ("index_surfaces", "00-index", "sqlite3",
                          "tropo-rebuild-index", "rebuild_index"):
            self.assertNotIn(
                forbidden, source,
                f"governed_path.py references {forbidden!r}. Resolution must be "
                f"a directory scan: the index is exactly the thing that is "
                f"unavailable when you most need to open a file (254a360b)")


class AnchoringTests(unittest.TestCase):
    """The negative half. An unanchored glob is the subtle way this breaks."""

    def test_a_longer_stem_ending_in_the_uid_is_not_a_match(self) -> None:
        studio = _Studio({
            "vault/files/xxxxdd000001.md": "---\nuid: xxxxdd000001\n---\nbody\n",
        })
        self.addCleanup(studio.close)
        self.assertIsNone(
            gp.resolve_governed_path("dd000001", studio.root),
            "'*<uid>.md' matched where only '<uid>.md' or '*-<uid>.md' may. "
            "That silently binds one record to another record's file")

    def test_the_hyphen_before_the_uid_is_required(self) -> None:
        studio = _Studio({
            "vault/files/reportdd000002.md": "---\nuid: reportdd000002\n---\nb\n",
        })
        self.addCleanup(studio.close)
        self.assertIsNone(gp.resolve_governed_path("dd000002", studio.root))

    def test_anchoring_rejects_even_when_the_frontmatter_agrees(self) -> None:
        """The only test that can actually see the anchor, and it exists
        because the first version of this suite could not.

        Every other negative here is refused twice over — by the missing hyphen
        AND by a frontmatter UID that does not match. So the unanchored-glob
        mutant passed all thirteen of them: the frontmatter check caught the
        file that the anchor should have. A plant that green-lights the mutant
        is measuring something other than what its name claims.

        This file's frontmatter DOES declare the uid, so the frontmatter check
        cannot reject it. Only the required hyphen can. Drop the anchor from
        `suffix` and this is the test that goes red.
        """
        studio = _Studio({
            "vault/files/xxxxdd000003.md": "---\nuid: dd000003\n---\nbody\n",
        })
        self.addCleanup(studio.close)
        self.assertIsNone(
            gp.resolve_governed_path("dd000003", studio.root),
            "'xxxx<uid>.md' resolved for <uid>. The convention is '<uid>.md' or "
            "'<slug>-<uid>.md'; an unanchored glob binds arbitrary filenames to "
            "a UID and the collision is silent")


# --------------------------------------------------------------------------
# CLI modes locked by the spec's acceptance criteria (AC9-AC12).
#
# They live in the test file rather than a tool because they ARE the
# acceptance runner: AC10's mutation check must prove each plant actually
# applied before trusting that it failed, and AC9's forward-only check must
# read the real diff rather than a summary of it.
# --------------------------------------------------------------------------

LIB = TOOLS / "lib" / "governed_path.py"
TS_LIB = TOOLS.parents[1] / "tropo-app" / "lib" / "governed-path.ts"

#: Each plant is (label, file, find, replace). A mutation that does not change
#: the file is reported as NOT APPLIED and fails the run — a plant that never
#: landed proves nothing, and a green result from one is worse than no result.
_MUTATIONS = [
    ("fallback removed — only the literal path is tried", LIB,
     'suffix = f"-{uid}.md"', 'suffix = f"-{uid}.md.disabled"'),
    ("index dependency introduced (AC10)", LIB,
     "import json\nimport os\nimport re", "import json\nimport os\nimport re\nimport sqlite3"),
    ("suffix glob widened past the hyphen anchor", LIB,
     'suffix = f"-{uid}.md"', 'suffix = f"{uid}.md"'),
    # Re-aimed with f0151743324e: this and the containment plant stopped applying when the
    # scan moved into a nested scan() (metis-g138's listing), and the index plant when
    # `import os` joined the imports; the check had exited 1 on NOT APPLIED since.
    ("exact match skips frontmatter verification (P0-1)", LIB,
     "                if _frontmatter_uid(candidate) != uid:\n                    continue",
     "                if False:\n                    continue"),
    # f0151743324e moved the fence loop into frontmatter_text, which returns the block, so the
    # plant hands back the unclosed block as if it were closed: the same removed requirement.
    ("closed-frontmatter requirement dropped", LIB,
     '    return None  # never closed: a truncated file, not frontmatter',
     '    return "\\n".join(body)'),
    ("uid shape validation removed (P0-2)", LIB,
     "    if not uid or len(uid) > _UID_MAX or not _UID_OK.match(uid):",
     "    if False:"),
    ("home allowlist removed (P0-2)", LIB,
     "        if home not in GOVERNED_HOMES:", "        if False:"),
    ("containment check removed (P0-2)", LIB,
     "                if not _contained(candidate, directory):\n                    continue",
     "                if False:\n                    continue"),
    ("ambiguity resolved silently instead of raising", LIB,
     "    if len(found) > 1:", "    if False:"),
    ("60-character truncation removed", LIB,
     "    if len(slug) > SLUG_MAX:", "    if False:"),
    ("explicit whitespace class swapped for native \\s", LIB,
     '_WS = r"[ \\t\\n\\r\\f\\v\\u0085\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff]"',
     '_WS = r"\\s"'),
    # Re-aimed with f01566e2bc2a slice 5: the reader became read_readable_flag, which names a
    # state for every file, and the verdict is `state == "on"`. Reading open is any failure state
    # (absent, unreadable, malformed) counted as enabled; the bool plant drops the bool test.
    ("feature flag reads open instead of closed", LIB,
     '        return FlagState(name == "on", name, str(path), reason, raw)',
     '        return FlagState(name in ("on", "absent", "unreadable", "malformed"), name, str(path), reason, raw)'),
    ("flag accepts a boolean schema_version (bool==1 divergence)", LIB,
     "    return not isinstance(schema, bool) and isinstance(schema, (int, float)) and schema == 1",
     "    return isinstance(schema, (int, float)) and schema == 1"),
    ("home may be a symlink as long as it lands under root", LIB,
     "        if real_home != real_root / rel:",
     "        if real_home != real_root and real_root not in real_home.parents:"),
    ("writer entry point loses its uid gate (P0-1)", LIB,
     "    _validate_uid(uid)\n    slug = slug_from_title(title)",
     "    slug = slug_from_title(title)"),
    ("home filtering removed entirely (P0-2)", LIB,
     "        if real_home != real_root / rel:\n            continue",
     "        if False:\n            continue"),
    ("literal short-circuits collision detection again", LIB,
     "            real = _canonical(candidate)\n            if real is not None:\n                found.append(real)",
     "            real = _canonical(candidate)\n            if real is not None:\n                return real"),
    ("literal containment check removed", LIB,
     "                and any(_contained(candidate, hp) for _, hp in homes)):",
     "                and True):"),
    ("frontmatter fence accepts a non-delimiter opening line", LIB,
     'if not lines or lines[0].rstrip("\\r") != "---":',
     'if not lines or not lines[0].startswith("---"):'),
    # f0151743324e: the window C3's 70.8 KB test-spec outgrew, and blindness read as absence.
    ("identity read restored to a 64 KB window (f0151743324e)", LIB,
     "            raw = handle.read(FRONTMATTER_CEILING + 1)",
     "            raw = handle.read(65536)"),
    ("a block still open at the ceiling reads as absent (f0151743324e)", LIB,
     "    if len(raw) > FRONTMATTER_CEILING:\n        raise FrontmatterTooLong(",
     "    if False:\n        raise FrontmatterTooLong("),
    # f015224bcb77: folding Latin diacritics, and the bare-uid fallback for a dropped Latin letter.
    ("diacritic fold removed: accents are dropped again", LIB,
     "    folded = _fold_diacritics(title.lower())\n", "    folded = title.lower()\n"),
    ("Latin fallback removed: a half-slug again", LIB,
     "    if _loses_a_latin_letter(folded):\n        return None\n", ""),
    # Re-aimed for Metis G151's correction 3: the classifier is membership in the Script=Latin table alone, so
    # the three plants that anchored on the letter-category test now anchor on the table and the bare membership.
    ("fallback widened to every dropped letter: CJK titles lose their Latin slug", LIB,
     "        if any(low <= code <= high for low, high in LATIN_RANGES):",
     '        if code > 0x7F and unicodedata.category(ch).startswith("L"):'),
    ("a Latin block missing from the range table", LIB,
     "(0x1E00, 0x1EFF),", ""),
    ("composed form kept: NFC instead of NFD", LIB,
     'unicodedata.normalize("NFD", text)', 'unicodedata.normalize("NFC", text)'),
    ("x and division sign counted as letters: the Latin-1 rows tidied into the whole block", LIB,
     "(0x00C0, 0x00D6), (0x00D8, 0x00F6), (0x00F8, 0x00FF),", "(0x00C0, 0x00FF),"),
    # f015224bcb77, Metis G151 correction 3: the table is Scripts.txt's Script=Latin, not a set of blocks.
    ("Phonetic Extensions Supplement row dropped: MᶜDonald is a half-name again", LIB,
     "(0x1D80, 0x1DBE),", ""),
    ("the Latin spacing modifier row dropped", LIB,
     "(0x02B0, 0x02B8), ", ""),
    ("a Latin row runs on through Greek and Coptic: Greek counted Latin", LIB,
     "(0x0250, 0x02AF),", "(0x0250, 0x03FF),"),
    ("the Supplement row runs to its block end and takes Greek U+1DBF", LIB,
     "(0x1D80, 0x1DBE),", "(0x1D80, 0x1DBF),"),
    ("compatibility forms folded (NFKD): MᶜDonald becomes mcdonald, a Roman numeral xii", LIB,
     'unicodedata.normalize("NFD", text)', 'unicodedata.normalize("NFKD", text)'),
    ("the letter-category test restored: Roman numerals and letters past Unicode 13 dropped again", LIB,
     "        if any(low <= code <= high for low, high in LATIN_RANGES):",
     '        if any(low <= code <= high for low, high in LATIN_RANGES) and unicodedata.category(ch).startswith("L"):'),
]

#: The TypeScript adapter is mutated too. A mutation set that only exercises
#: one of two implementations proves the contract for one language and asserts
#: it for the other — which is exactly the gap the shared vectors exist to
#: close. (Argus A145 review.)
_TS_MUTATIONS = [
    ("ts: suffix glob widened past the hyphen anchor", TS_LIB,
     "const suffix = `-${uid}.md`;", "const suffix = `${uid}.md`;"),
    ("ts: writer entry point loses its uid gate", TS_LIB,
     "  validateUid(uid);\n  const slug = slugFromTitle(title);",
     "  const slug = slugFromTitle(title);"),
    ("ts: home filtering removed entirely", TS_LIB,
     "    .filter(({ rel, dir }) => canonical(dir) === path.join(root, rel))",
     "    .filter(() => true)"),
    ("ts: flag ignores schema_version", TS_LIB,
     "      raw.enabled === true &&\n      raw.schema_version === 1",
     "      raw.enabled === true"),
    ("ts: home may be a symlink as long as it lands under root", TS_LIB,
     "    .filter(({ rel, dir }) => canonical(dir) === path.join(root, rel))",
     "    .filter(({ dir }) => { const rh = canonical(dir); return rh !== null && (rh === root || rh.startsWith(root + path.sep)); })"),
    ("ts: frontmatter fence accepts a non-delimiter opening line", TS_LIB,
     'if (lines.length === 0 || lines[0].replace(/\\r$/, "") !== "---") return null;',
     'if (lines.length === 0 || !lines[0].startsWith("---")) return null;'),
    ("ts: literal containment check removed", TS_LIB,
     "      homes.some((dir) => contained(candidate, dir))", "      true"),
    ("ts: identity read restored to a 64 KB window (f0151743324e)", TS_LIB,
     "const want = Math.min(fs.fstatSync(fd).size, FRONTMATTER_CEILING + 1);",
     "const want = Math.min(fs.fstatSync(fd).size, 65536);"),
    ("ts: a block still open at the ceiling reads as null (f0151743324e)", TS_LIB,
     "  if (raw.length > FRONTMATTER_CEILING) {", "  if (false) {"),
    # f015224bcb77, the same rule in the other language.
    ("ts: diacritic fold removed: accents are dropped again", TS_LIB,
     "  const folded = foldDiacritics(title.toLowerCase());\n", "  const folded = title.toLowerCase();\n"),
    ("ts: Latin fallback removed: a half-slug again", TS_LIB,
     "  if (losesALatinLetter(folded)) return null;\n", ""),
    # Re-aimed for Metis G151's correction 3, as the Python three above.
    ("ts: fallback widened to every dropped letter: CJK titles lose their Latin slug", TS_LIB,
     "LATIN_RANGES.some(([low, high]) => code >= low && code <= high)) return true;",
     "code > 0x7f && /^\\p{L}$/u.test(ch)) return true;"),
    ("ts: a Latin block missing from the range table", TS_LIB,
     "[0x1e00, 0x1eff],", ""),
    ("ts: composed form kept: NFC instead of NFD", TS_LIB,
     'text.normalize("NFD")', 'text.normalize("NFC")'),
    ("ts: x and division sign counted as letters: the Latin-1 rows tidied into the whole block", TS_LIB,
     "[0x00c0, 0x00d6], [0x00d8, 0x00f6], [0x00f8, 0x00ff],", "[0x00c0, 0x00ff],"),
    # f015224bcb77, Metis G151 correction 3, the same plants in the other language.
    ("ts: Phonetic Extensions Supplement row dropped: MᶜDonald is a half-name again", TS_LIB,
     "[0x1d80, 0x1dbe],", ""),
    ("ts: the Latin spacing modifier row dropped", TS_LIB,
     "[0x02b0, 0x02b8], ", ""),
    ("ts: a Latin row runs on through Greek and Coptic: Greek counted Latin", TS_LIB,
     "[0x0250, 0x02af],", "[0x0250, 0x03ff],"),
    ("ts: the Supplement row runs to its block end and takes Greek U+1DBF", TS_LIB,
     "[0x1d80, 0x1dbe],", "[0x1d80, 0x1dbf],"),
    ("ts: compatibility forms folded (NFKD): MᶜDonald becomes mcdonald, a Roman numeral xii", TS_LIB,
     'text.normalize("NFD")', 'text.normalize("NFKD")'),
    ("ts: the letter-category test restored: Roman numerals dropped again", TS_LIB,
     "LATIN_RANGES.some(([low, high]) => code >= low && code <= high)) return true;",
     "LATIN_RANGES.some(([low, high]) => code >= low && code <= high) && /^\\p{L}$/u.test(ch)) return true;"),
]


def _run_suite() -> bool:
    import subprocess
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(TOOLS / "tests"),
         "-p", "test_governed_path.py", "-t", str(TOOLS.parents[1])],
        capture_output=True, text=True,
    )
    return proc.returncode == 0


def _run_ts_suite() -> bool:
    import subprocess
    app = TOOLS.parents[1] / "tropo-app"
    proc = subprocess.run(
        ["npx", "tsx", "tests/governed-path-vectors.ts"],
        capture_output=True, text=True, cwd=str(app),
    )
    return proc.returncode == 0


def _mutation_check() -> int:
    """AC10 — prove each plant applies, then require it to fail its suite."""
    originals = {LIB: LIB.read_text(encoding="utf-8"),
                 TS_LIB: TS_LIB.read_text(encoding="utf-8")}
    plants = [(m, _run_suite) for m in _MUTATIONS] + \
             [(m, _run_ts_suite) for m in _TS_MUTATIONS]
    failures = []
    print(f"mutation check: {len(plants)} plants "
          f"({len(_MUTATIONS)} python, {len(_TS_MUTATIONS)} typescript)\n")
    try:
        for (label, target, find, replace), runner in plants:
            source = originals[target]
            if find not in source:
                failures.append(f"NOT APPLIED (anchor missing): {label}")
                print(f"  [ANCHOR GONE] {label}")
                continue
            mutated = source.replace(find, replace, 1)
            if mutated == source:
                failures.append(f"NOT APPLIED (no change): {label}")
                print(f"  [NO CHANGE  ] {label}")
                continue
            target.write_text(mutated, encoding="utf-8")
            try:
                survived = runner()
            finally:
                target.write_text(source, encoding="utf-8")
            if survived:
                failures.append(f"SURVIVED: {label}")
                print(f"  [SURVIVED   ] {label}")
            else:
                print(f"  [caught     ] {label}")
    finally:
        for target, source in originals.items():
            target.write_text(source, encoding="utf-8")

    if not _run_suite():
        failures.append("the python suite is not green after restoring every mutation")
    if not _run_ts_suite():
        failures.append("the typescript suite is not green after restoring every mutation")
    print()
    if failures:
        for line in failures:
            print(f"FAIL: {line}")
        print("\nA surviving mutation means the guard it removes is untested. A "
              "plant that did not apply means the check measured nothing.")
        return 1
    print(f"all {len(plants)} mutations applied and were caught in both "
          f"languages; both suites green after restore")
    return 0


def _assert_forward_only(base_ref: str) -> int:
    """AC9 — nothing existing is renamed or rewritten by this build."""
    import subprocess
    allowed_prefixes = (
        "vault/tools/lib/governed_path.py",
        "vault/tools/tests/test_governed_path.py",
        "vault/tools/tests/fixtures/governed-path-vectors.json",
        "tropo-app/lib/governed-path.ts",
        "tropo-app/tests/governed-path-vectors.ts",
        "tropo-app/tests/test-qa.ts",
        ".tropo-studio/readable-filenames.json",
        "vault/files/74f85939.md",
    )
    governed_homes = tuple(f"{h}/" for h in gp.GOVERNED_HOMES)
    proc = subprocess.run(
        ["git", "diff", "--name-status", "-M", base_ref, "HEAD"],
        capture_output=True, text=True, cwd=str(TOOLS.parents[1]),
    )
    if proc.returncode != 0:
        print(f"FAIL: cannot diff against {base_ref}: {proc.stderr.strip()}")
        return 1
    problems = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        status, paths = parts[0], parts[1:]
        if status.startswith(("R", "C")):
            if any(p.startswith(governed_homes) for p in paths):
                problems.append(f"{status}: {' -> '.join(paths)} (governed file moved)")
            continue
        for path_ in paths:
            if path_.startswith(governed_homes) and not path_.startswith(allowed_prefixes):
                problems.append(f"{status}: {path_} (pre-existing governed content edited)")
    if problems:
        print("FAIL: this build is forward-only; these are not:")
        for p in problems:
            print(f"  {p}")
        return 1
    print(f"forward-only: no governed rename and no out-of-scope governed edit since {base_ref}")
    return 0


def _phase(name: str) -> int:
    """AC11/AC12 — the observable difference the flag makes, and nothing else."""
    root = TOOLS.parents[1]
    enabled = gp.readable_minting_enabled(root)
    if name == "resolver-only":
        if enabled:
            print("FAIL: phase resolver-only requires readable minting DISABLED; "
                  "the live flag is true")
            return 1
        print("phase resolver-only: flag false, writers still emit <uid>.md, "
              "both shapes resolve")
        return 0 if _run_suite() else 1
    if name == "mint-enabled":
        # Asserted on a throwaway root, and on the BASENAME a writer would
        # actually choose — not merely on the flag's value. Reading the flag
        # correctly and still minting the wrong name is the failure this is
        # for. (Argus A145 review.)
        studio = _Studio({
            gp.FLAG_PATH: '{"enabled": true, "schema_version": 1}',
            "vault/files/keep-b7c2d491.md": "---\nuid: b7c2d491\n---\nx\n",
        })
        try:
            before = sorted(p.name for p in (studio.root / "vault" / "files").iterdir())
            got = gp.mint_basename("b7c2d491", "Weekly Status Update", studio.root)
            if got != "weekly-status-update-b7c2d491.md":
                print(f"FAIL: enabled:true minted {got!r}, not the readable shape")
                return 1
            if gp.mint_basename("b7c2d491", "!!!", studio.root) != "b7c2d491.md":
                print("FAIL: an unusable title must still degrade to the bare shape")
                return 1
            (studio.root / gp.FLAG_PATH).write_text(
                '{"enabled": false, "schema_version": 1}', encoding="utf-8")
            got = gp.mint_basename("b7c2d491", "Weekly Status Update", studio.root)
            if got != "b7c2d491.md":
                print(f"FAIL: disabling the flag left minting at {got!r}")
                return 1
            after = sorted(p.name for p in (studio.root / "vault" / "files").iterdir())
            if before != after:
                print(f"FAIL: an existing file moved: {before} -> {after}")
                return 1
        finally:
            studio.close()
        print("phase mint-enabled: enabled:true mints readable, false restores bare, "
              "no existing file moves")
        return 0
    print(f"FAIL: unknown phase {name!r}")
    return 1




class ShapeAuthorityTests(unittest.TestCase):
    """3d430852 Stage A step 1: the shape authority. Both flat-hex shapes are
    first-class forever; ONE generation constant (still 8 — Stage A changes no
    observable output); anchored-suffix parsing with the frontmatter-decides
    contract. Vector-driven so the TS adapter proves parity against the same
    cases when step 2 lands."""

    @classmethod
    def setUpClass(cls):
        vectors = json.loads(
            (Path(__file__).parent / "fixtures" / "governed-path-vectors.json")
            .read_text(encoding="utf-8"))
        cls.v = vectors["shape_authority"]

    def test_the_generation_constant_matches_the_shared_vector(self):
        self.assertEqual(gp.MINT_HEX_LEN, self.v["mint_hex_len"])

    def test_uid_shape_accepts_both_shapes_and_refuses_the_rest(self):
        for case in self.v["uid_shape"]:
            self.assertEqual(gp.uid_shape(case["uid"]), case["shape"], case)

    def test_is_governed_uid_shape_is_membership(self):
        for case in self.v["uid_shape"]:
            self.assertEqual(gp.is_governed_uid_shape(case["uid"]),
                             case["shape"] is not None, case)

    def test_is_legacy_uid(self):
        for case in self.v["is_legacy_uid"]:
            self.assertEqual(gp.is_legacy_uid(case["uid"]), case["legacy"], case)

    def test_new_uids_must_match_the_generation_constant(self):
        for case in self.v["new_uid_is_valid_shape"]:
            self.assertEqual(gp.new_uid_is_valid_shape(case["uid"]),
                             case["valid"], case)

    def test_parse_anchored_uid(self):
        for case in self.v["parse_anchored_uid"]:
            expect = None
            if case["uid"] is not None:
                expect = (case["slug"], case["uid"])
            self.assertEqual(gp.parse_anchored_uid(case["filename"]), expect,
                             case)

    def test_both_shapes_resolve_unchanged(self):
        """The authority adds shapes without touching resolution: a planted
        12-hex slug-named record resolves exactly like an 8-hex one, with the
        frontmatter deciding in both cases."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "vault" / "files"
            home.mkdir(parents=True)
            uid12 = "1a2b3c4d5e6f"
            p12 = home / f"example-record-{uid12}.md"
            p12.write_text(
                f"---\nuid: {uid12}\ntitle: Example Record\n---\n\nbody\n",
                encoding="utf-8")
            resolved = gp.resolve_governed_path(uid12, root)
            self.assertEqual(resolved, p12.resolve())
            self.assertIsNone(gp.resolve_governed_path("ffffffffffff", root))
            # A slug that LIES about the uid is refused by the frontmatter gate.
            p_lie = home / f"other-record-{uid12}.md"
            p_lie.write_text(
                "---\nuid: 99999999\n---\n\nbody\n", encoding="utf-8")
            resolved = gp.resolve_governed_path(uid12, root)
            self.assertEqual(resolved, p12.resolve())

    def test_stage_b_composite_matches_the_shared_vectors(self):
        """3d430852 Stage B (dormant): prefix predicate, composite arithmetic,
        and the LOUD guard — proven without activating generation. At the flip
        this same test proves the guard opens, because MINT_HEX_LEN then
        equals the vector block's mint_hex_len."""
        v = self.v["stage_b_composite"]
        self.assertEqual(gp.COMPOSITE_PREFIX_HEX_LEN,
                         v["composite_prefix_hex_len"])
        for p in v["prefix_valid"]:
            self.assertTrue(gp.is_composite_mint_prefix(p), p)
        for p in v["prefix_invalid"]:
            self.assertFalse(gp.is_composite_mint_prefix(p), p)
        for c in v["composite_examples"]:
            self.assertEqual(c["prefix"] + c["local"], c["uid"], c)
            self.assertEqual(len(c["uid"]), v["mint_hex_len"], c)
        # The guard, with a deterministic token_hex so the refusal is the only
        # thing under test.
        sentinel = lambda n: "3c4d5e6f"
        if gp.MINT_HEX_LEN != v["mint_hex_len"]:
            with self.assertRaises(RuntimeError):
                gp.composite_uid(v["prefix_valid"][0], token_hex=sentinel)
        else:
            got = gp.composite_uid(v["prefix_valid"][0], token_hex=sentinel)
            self.assertEqual(got, v["prefix_valid"][0] + "3c4d5e6f")
        # A bad prefix is refused at EVERY stage — at Stage A by the dormancy
        # guard (which fires first), at Stage B by the prefix predicate.
        if gp.MINT_HEX_LEN != v["mint_hex_len"]:
            with self.assertRaises(RuntimeError):
                gp.composite_uid(v["prefix_invalid"][0], token_hex=sentinel)
        else:
            with self.assertRaises(ValueError):
                gp.composite_uid(v["prefix_invalid"][0], token_hex=sentinel)


class GovernedListingTests(unittest.TestCase):
    """A listing replaces the per-UID glob and nothing else (task f015f142e521).

    The boot packet resolves about 14,500 UIDs in one run, and listing a home
    of 5,800 files once per UID was 56% of a 148-second boot. These tests hold
    the two halves of the promise: the same answers, and one listing.
    """

    @staticmethod
    def _record(uid: str) -> str:
        return f"---\nuid: {uid}\ntitle: a record\n---\nbody\n"

    def _studio(self, files: dict) -> _Studio:
        studio = _Studio(files)
        self.addCleanup(studio.close)
        return studio

    @staticmethod
    def _rest(studio: _Studio) -> None:
        """Put every home's last change ten seconds in the past, as a Studio at rest is.

        Without this, a fixture that creates a home microseconds before listing it
        is inside the slack, and every 'after the listing' test would pass on the
        slack clause alone, never on the mtime clause that production relies on
        (sa.skeptic 176, finding 1).
        """
        rested = time.time_ns() - 10_000_000_000 + 123_456_789
        for rel in gp.GOVERNED_HOMES:
            directory = studio.root / rel
            if directory.is_dir():
                gp.os.utime(directory, ns=(rested, rested))

    def test_every_shared_resolve_vector_answers_the_same_through_a_listing(self) -> None:
        for case in _vectors()["resolve"]:
            with self.subTest(case=case["name"]):
                studio = self._studio(case["files"])
                kwargs = {"listing": gp.GovernedListing(studio.root)}
                if case.get("home"):
                    kwargs["home"] = case["home"]
                if case.get("literal"):
                    kwargs["literal"] = studio.root / case["literal"]
                if case.get("literal_absolute_outside"):
                    kwargs["literal"] = studio.root / case["literal_absolute_outside"]
                if case["expect"] == "AMBIGUOUS":
                    with self.assertRaises(gp.AmbiguousGovernedPath):
                        gp.resolve_governed_path(case["uid"], studio.root, **kwargs)
                    continue
                if case["expect"] == "TOO_LONG":
                    with self.assertRaises(gp.FrontmatterTooLong):
                        gp.resolve_governed_path(case["uid"], studio.root, **kwargs)
                    continue
                got = gp.resolve_governed_path(case["uid"], studio.root, **kwargs)
                if case["expect"] is None:
                    self.assertIsNone(got)
                else:
                    self.assertIsNotNone(got, f"expected {case['expect']}, resolved nothing")
                    self.assertEqual(Path(got).resolve(), (studio.root / case["expect"]).resolve())

    def test_an_undeclared_home_is_still_refused_through_a_listing(self) -> None:
        studio = self._studio({"vault/files/a-aaaa1111.md": self._record("aaaa1111")})
        with self.assertRaises(gp.UnsafeGovernedPath):
            gp.resolve_governed_path("aaaa1111", studio.root, home="etc",
                                     listing=gp.GovernedListing(studio.root))

    def test_many_uids_list_each_home_once(self) -> None:
        uids = [f"{n:08x}" for n in range(1, 41)]
        studio = self._studio({f"vault/files/rec-{uid}.md": self._record(uid) for uid in uids})
        self._rest(studio)
        listed: list[str] = []
        real_scandir = gp.os.scandir

        def counting(directory):
            listed.append(str(directory))
            return real_scandir(directory)

        gp.os.scandir = counting
        self.addCleanup(setattr, gp.os, "scandir", real_scandir)
        listing = gp.GovernedListing(studio.root)
        for uid in uids:
            self.assertIsNotNone(gp.resolve_governed_path(uid, studio.root, listing=listing))
        self.assertEqual(
            listed, [str(studio.root / "vault/files")],
            "forty UIDs through one listing must list the home once; listing it per "
            "UID is the 56% this class exists to remove")

    def test_a_rename_after_the_listing_is_still_found(self) -> None:
        studio = self._studio({"vault/files/old-title-bbbb2222.md": self._record("bbbb2222")})
        self._rest(studio)
        listing = gp.GovernedListing(studio.root)
        first = gp.resolve_governed_path("bbbb2222", studio.root, listing=listing)
        self.assertEqual(first.name, "old-title-bbbb2222.md")
        first.rename(first.with_name("new-title-bbbb2222.md"))
        again = gp.resolve_governed_path("bbbb2222", studio.root, listing=listing)
        self.assertIsNotNone(again, "a retitle after the listing was taken hid the record")
        self.assertEqual(again.name, "new-title-bbbb2222.md")

    def test_a_record_created_after_the_listing_is_still_found(self) -> None:
        studio = self._studio({"vault/files/first-cccc3333.md": self._record("cccc3333")})
        self._rest(studio)
        listing = gp.GovernedListing(studio.root)
        self.assertIsNotNone(gp.resolve_governed_path("cccc3333", studio.root, listing=listing))
        (studio.root / "vault/files/later-dddd4444.md").write_text(self._record("dddd4444"), encoding="utf-8")
        self.assertIsNotNone(
            gp.resolve_governed_path("dddd4444", studio.root, listing=listing),
            "only a current listing may answer not-found")

    def test_a_change_inside_one_tick_of_a_coarse_clock_is_still_seen(self) -> None:
        """A filesystem whose mtime is whole seconds and does not move on the second write."""
        studio = self._studio({"vault/files/first-eeee5555.md": self._record("eeee5555")})
        listing = gp.GovernedListing(studio.root)
        real_stat = gp.os.stat
        frozen = (time.time_ns() // 1_000_000_000) * 1_000_000_000  # a whole second, as HFS+ or ext3 stamps

        class _Coarse:
            def __init__(self, status):
                self.st_ino, self.st_mtime_ns = status.st_ino, frozen

        listing._stat = lambda path: _Coarse(real_stat(path))  # the clock never ticks again
        listing._seen = None
        listing.current()
        self.assertIsNotNone(gp.resolve_governed_path("eeee5555", studio.root, listing=listing))
        (studio.root / "vault/files/later-ffff6666.md").write_text(self._record("ffff6666"), encoding="utf-8")
        self.assertIsNotNone(
            gp.resolve_governed_path("ffff6666", studio.root, listing=listing),
            "a table listed within the slack of a whole-second mtime must be listed again before it is believed")

    def test_a_governed_home_made_after_the_listing_is_searched(self) -> None:
        """sa.skeptic 175, finding 1: `homes` was frozen at construction; a genesis Studio grows them."""
        studio = self._studio({"vault/files/a-aaaa1111.md": self._record("aaaa1111")})
        listing = gp.GovernedListing(studio.root)
        self.assertIsNotNone(gp.resolve_governed_path("aaaa1111", studio.root, listing=listing))
        later = studio.root / "vault/skills/s-cccc3333.md"
        later.parent.mkdir(parents=True)
        later.write_text(self._record("cccc3333"), encoding="utf-8")
        got = gp.resolve_governed_path("cccc3333", studio.root, listing=listing)
        self.assertIsNotNone(got, "a home created after the listing was never searched")
        self.assertEqual(got.name, "s-cccc3333.md")

    def test_a_second_claimant_after_the_listing_still_raises(self) -> None:
        """sa.skeptic 175, finding 2: handing back one of two files silently is the harm Ambiguous exists for."""
        studio = self._studio({"vault/files/a-dddd4444.md": self._record("dddd4444"),
                               "vault/agents/keep.md": "not a record\n"})
        self._rest(studio)  # at rest, so only the moved mtime can make the second claimant visible
        listing = gp.GovernedListing(studio.root)
        self.assertEqual(gp.resolve_governed_path("dddd4444", studio.root, listing=listing).name, "a-dddd4444.md")
        (studio.root / "vault/agents/b-dddd4444.md").write_text(self._record("dddd4444"), encoding="utf-8")
        with self.assertRaises(gp.AmbiguousGovernedPath):
            gp.resolve_governed_path("dddd4444", studio.root, listing=listing)

    def test_an_empty_slug_is_refused_through_a_listing_as_by_the_glob(self) -> None:
        """sa.skeptic 175, finding 3: `-<uid>.md` is a hyphen with no slug in front of it."""
        studio = self._studio({"vault/files/-eeee7777.md": self._record("eeee7777")})
        self.assertIsNone(gp.resolve_governed_path("eeee7777", studio.root), "the glob path's length guard refuses it")
        self.assertIsNone(
            gp.resolve_governed_path("eeee7777", studio.root, listing=gp.GovernedListing(studio.root)),
            "the listing must refuse exactly what the glob refuses")

    def test_a_home_replaced_by_a_link_is_put_through_the_home_checks_again(self) -> None:
        """A governed home is a location, not a pointer: a swap after the listing must not be remembered as safe."""
        studio = self._studio({"vault/files/a-abab1212.md": self._record("abab1212"),
                               "vault/agents/z-cdcd3434.md": self._record("cdcd3434")})
        listing = gp.GovernedListing(studio.root)
        self.assertIsNotNone(gp.resolve_governed_path("abab1212", studio.root, listing=listing))
        files = studio.root / "vault/files"
        files.rename(studio.root / "vault/files-moved")
        files.symlink_to(studio.root / "vault/agents")
        self.assertIsNone(
            gp.resolve_governed_path("cdcd3434", studio.root, home="vault/files", listing=listing),
            "a home that became a link is refused through a listing, as the glob path refuses it")
        self.assertIsNone(gp.resolve_governed_path("cdcd3434", studio.root, home="vault/files"))

    def test_on_a_fine_clock_a_table_listed_within_the_slack_is_listed_again_and_a_rested_one_is_not(self) -> None:
        """The branch a real APFS or ext4 Studio takes: the 20 ms slack, not the 2 s one."""
        studio = self._studio({"vault/files/a-1a1a2b2b.md": self._record("1a1a2b2b")})
        real_stat, real_scandir = gp.os.stat, gp.os.scandir
        listed: list[str] = []

        def counting(directory):
            listed.append(str(directory))
            return real_scandir(directory)

        class _Fine:
            def __init__(self, status, mtime_ns):
                self.st_ino, self.st_mtime_ns = status.st_ino, mtime_ns

        gp.os.scandir = counting
        self.addCleanup(setattr, gp.os, "scandir", real_scandir)
        for age_ns, expected_listings, why in ((5_000_000, 2, "changed 5 ms ago: inside the 20 ms slack, listed again"),
                                               (30_000_000, 1, "changed 30 ms ago: at rest, listed once")):
            with self.subTest(why=why):
                listed.clear()
                listing = gp.GovernedListing(studio.root)
                changed_at = time.time_ns() - age_ns  # one fixed last change, not a clock that keeps moving
                listing._stat = lambda path, changed_at=changed_at: _Fine(real_stat(path), changed_at)
                listing._seen = None
                for _ in range(2):
                    self.assertIsNotNone(gp.resolve_governed_path("1a1a2b2b", studio.root, listing=listing))
                self.assertEqual(expected_listings, listed.count(str(studio.root / "vault/files")), why)

    def test_a_listed_name_whose_frontmatter_changed_identity_is_refused(self) -> None:
        studio = self._studio({"vault/files/rec-abab7777.md": self._record("abab7777")})
        listing = gp.GovernedListing(studio.root)
        path = gp.resolve_governed_path("abab7777", studio.root, listing=listing)
        path.write_text(self._record("cdcd8888"), encoding="utf-8")
        self.assertIsNone(
            gp.resolve_governed_path("abab7777", studio.root, listing=listing),
            "the name proposes, the frontmatter decides: a listing changes neither")

    def test_a_listing_of_another_studio_proposes_nothing_here(self) -> None:
        here = self._studio({"vault/files/rec-1212aaaa.md": self._record("1212aaaa")})
        elsewhere = self._studio({"vault/files/rec-3434bbbb.md": self._record("3434bbbb")})
        got = gp.resolve_governed_path("1212aaaa", here.root, listing=gp.GovernedListing(elsewhere.root))
        self.assertEqual(got.name, "rec-1212aaaa.md")


if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--mutation-check" in argv:
        sys.exit(_mutation_check())
    if "--assert-forward-only" in argv:
        base = argv[argv.index("--base-ref") + 1] if "--base-ref" in argv else "origin/main"
        sys.exit(_assert_forward_only(base))
    if "--phase" in argv:
        sys.exit(_phase(argv[argv.index("--phase") + 1]))
    unittest.main(verbosity=1)
