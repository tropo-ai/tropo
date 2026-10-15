#!/usr/bin/env python3
"""f015064996f3: a Studio-neutral private scope. `private` is the value; `argo-private` stays
its synonym forever, and no stored value is rewritten.

Task f015064996f3 (Mike, 2026-10-03, in A206's walk; studio memory f0154869c23e): "Private
just means it should not ship without warning." The private value was the literal
`argo-private`, another Studio's name, so a customer Studio could not name its own private
records, and the L1 importer (f01541d1e04c) now writes `private` by default. This suite pins
every reader of the private spelling to both spellings, and keeps `external` public in each
class as the control.

    env -u PYTHONPATH TROPO_TELEMETRY_ROOT=$(mktemp -d) TROPO_ORIGIN=test \
        PYTHONPATH=$PWD:$PWD/vault/tools python3 -B vault/tools/tests/test_private_scope_f015064996f3.py -v

WHAT TURNS EACH CLASS RED:
  TheOneSet -> the set loses a spelling; is_private compares without normalizing, or by
      substring; segment re-spells the set instead of importing it.
  EveryCopyIsTheOneSet -> a reader that cannot import the set keeps a copy that drifts.
  TheValidatorAcceptsBothSpellings -> the enum is spelled without `private`; "accept both"
      is done by substring, so an unknown value stops being flagged; `internal` loses its
      definition.
  TheBuildRefusesBothSpellings -> Step 10.0's word matcher knows only `argo-private`.
  TheHarnessFailsBothSpellings -> the sweep or the census knows only `argo-private`.
  TheUpdateCatalogLeavesOutBothSpellings -> the catalog filter compares `== 'argo-private'`.
  TheReleaseManifestAcceptsBothSpellings -> the manifest enum is spelled without `private`.
"""
from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

ZWSP = chr(0x200B)   # a zero-width space, spelled out: no invisible character in this source
SPELLINGS = ("private", "argo-private")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


validator = harness = builder = ship_verdict = update_manifest = release_manifest = None


def setUpModule():
    """The tools load here, not at import: a release box collects every shipped test module
    in-box, and collecting this one must not run the build's own module code."""
    global validator, harness, builder, ship_verdict, update_manifest, release_manifest
    validator = _load("validate_private_scope_f015064996f3", TOOLS / "tropo-validate.py")
    harness = _load("harness_private_scope_f015064996f3",
                    ROOT / ".tropo" / "scripts" / "test-harness-check.py")
    builder = _load("build_private_scope_f015064996f3", TOOLS / "tropo-build-release.py")
    ship_verdict = sys.modules["lib.ship_verdict"]
    update_manifest = _load("update_manifest_private_scope_f015064996f3",
                            TOOLS / "tropo-generate-update-manifest.py")
    release_manifest = _load("release_manifest_private_scope_f015064996f3",
                             TOOLS / "tropo-validate-release-manifest.py")


def record(uid: str, scope_lines: str, *, rtype: str = "note", body: str = "# body\n") -> str:
    return f"---\nuid: {uid}\ntype: {rtype}\n{scope_lines}---\n\n{body}"


# --------------------------------------------------------------------------------------------
# The one set and its predicate
# --------------------------------------------------------------------------------------------

class TheOneSet(unittest.TestCase):

    def test_the_set_is_the_two_spellings_and_segment_imports_it(self):
        private_scope = importlib.import_module("lib.private_scope")
        segment = importlib.import_module("lib.segment")
        self.assertEqual(private_scope.PRIVATE_EXTRACTION_SCOPES, frozenset(SPELLINGS))
        self.assertIs(segment.PRIVATE_EXTRACTION_SCOPES, private_scope.PRIVATE_EXTRACTION_SCOPES,
                      "segment re-exports the one set; it does not spell its own")

    def test_is_private_reads_both_spellings_as_every_scope_reader_normalizes(self):
        segment = importlib.import_module("lib.segment")
        for value in ("private", "argo-private", "Private", "  ARGO-PRIVATE \n",
                      f"pri{ZWSP}vate"):
            with self.subTest(value=value):
                self.assertTrue(segment.is_private(value))

    def test_is_private_is_false_for_every_other_value(self):
        segment = importlib.import_module("lib.segment")
        for value in ("ship", "external", "argo-reference", "internal", "", None,
                      "argo-private-x", "not-private", "privately", "team-private"):
            with self.subTest(value=value):
                self.assertFalse(segment.is_private(value))

    def test_both_spellings_are_not_public_and_external_still_is(self):
        segment = importlib.import_module("lib.segment")
        for value in SPELLINGS:
            with self.subTest(value=value):
                self.assertFalse(segment.is_public_scope(value))
        for value in ("external", "ship"):
            with self.subTest(control=value):
                self.assertTrue(segment.is_public_scope(value))
                self.assertFalse(segment.is_private(value))

    def test_the_word_matcher_finds_a_spelling_inside_raw_text_and_nothing_longer(self):
        private_scope = importlib.import_module("lib.private_scope")
        word = private_scope.PRIVATE_SCOPE_WORD
        for raw in ("private", "argo-private", "!!str private", "[ship, private]",
                    '"argo-private"', "argo-private  # a comment", "ship private"):
            with self.subTest(raw=raw):
                self.assertIsNotNone(word.search(raw))
        for raw in ("ship", "argo-private-x", "not-private", "privately", "argo-reference",
                    "external"):
            with self.subTest(control=raw):
                self.assertIsNone(word.search(raw))


class EveryCopyIsTheOneSet(unittest.TestCase):
    """The harness imports nothing from a Studio (it runs in a stranger's box on the standard
    library alone), so it carries a copy; the enums carry the set itself. Any drift is red."""

    def test_the_harness_copy_is_the_one_set(self):
        private_scope = importlib.import_module("lib.private_scope")
        self.assertEqual(frozenset(harness.PRIVATE_SPELLINGS),
                         private_scope.PRIVATE_EXTRACTION_SCOPES)

    def test_both_enums_hold_the_one_set(self):
        private_scope = importlib.import_module("lib.private_scope")
        for name, enum in (("tropo-validate", validator.VALID_EXTRACTION_SCOPE_VALUES),
                           ("tropo-validate-release-manifest",
                            release_manifest.VALID_EXTRACTION_SCOPES)):
            with self.subTest(enum=name):
                self.assertLessEqual(private_scope.PRIVATE_EXTRACTION_SCOPES, set(enum))


# --------------------------------------------------------------------------------------------
# The validator
# --------------------------------------------------------------------------------------------

class _Vault(unittest.TestCase):

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="private-scope-f015064996f3-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)

    def plant(self, name: str, text: str) -> Path:
        path = self.files / name
        path.write_text(text, encoding="utf-8")
        return path


WORKING_COPY = (
    "---\n"
    "uid: {uid}\n"
    "type: working-copy\n"
    "state: active\n"
    "title: a working copy\n"
    "derived_from: 91c800000002\n"
    "source_filename: note.md\n"
    "source_hash_at_extraction: {h}\n"
    "last_source_hash_seen: {h}\n"
    "hash_function: sha256\n"
    "extraction_tool_version: '1.0'\n"
    "owner: talos\n"
    "extraction_scope: {scope}\n"
    "created: '2026-10-06'\n"
    "modified: '2026-10-06'\n"
    "created_by: test\n"
    "modified_by: test\n"
    "schema_version: 2\n"
    "---\n\nbody\n"
)


class TheValidatorAcceptsBothSpellings(_Vault):

    def test_an_import_entry_written_private_and_a_record_written_argo_private_are_clean(self):
        self.plant("91c800000002.md", record("91c800000002", "extraction_scope: private\n",
                                             rtype="external-artifact"))
        self.plant("91c800000003.md", record("91c800000003", "extraction_scope: argo-private\n"))
        findings, checked, defects = validator.check_extraction_scope_values(self.root)
        self.assertEqual(checked, 2)
        self.assertEqual((findings, defects), ([], 0))

    def test_an_unknown_value_is_still_flagged_by_name(self):
        """Accepting both spellings is not accepting anything that looks private."""
        for n, value in enumerate(("team-private", "privat", "Private", "argo-private-x")):
            self.plant(f"91c80000001{n}.md",
                       record(f"91c80000001{n}", f"extraction_scope: {value}\n"))
        findings, checked, defects = validator.check_extraction_scope_values(self.root)
        self.assertEqual((checked, defects), (4, 4), findings)
        for value in ("team-private", "privat", "Private", "argo-private-x"):
            with self.subTest(value=value):
                self.assertTrue(any(f"extraction_scope={value!r}" in f for f in findings), findings)

    def test_a_working_copy_written_private_passes_and_an_unknown_one_fails(self):
        self.plant("91c800000020.md", WORKING_COPY.format(uid="91c800000020", h="0" * 64,
                                                          scope="private"))
        self.plant("91c800000021.md", WORKING_COPY.format(uid="91c800000021", h="0" * 64,
                                                          scope="team-private"))
        findings, checked, _defects = validator.check_working_copy_schema(self.root)
        self.assertEqual(checked, 2, findings)
        scope_findings = [f for f in findings if "extraction_scope=" in f]
        self.assertEqual(len(scope_findings), 1, findings)
        self.assertIn("[FAIL]", scope_findings[0])
        self.assertIn("'team-private'", scope_findings[0])

    def test_the_enum_defines_every_value_internal_included(self):
        """Task step 1: `internal` had no meaning anyone could find. It is defined where the
        values are, as the company tier for a team vault."""
        source = (TOOLS / "tropo-validate.py").read_text(encoding="utf-8")
        at = source.index("\nVALID_EXTRACTION_SCOPE_VALUES = ")
        paragraph = source[source.rfind("\n\n", 0, at):at]
        for value in ("ship", "argo-reference", "private", "argo-private", "external", "internal"):
            with self.subTest(value=value):
                self.assertIn(f"`{value}`", paragraph)
        self.assertIn("company tier", paragraph)
        self.assertIn("team vault", paragraph)


# --------------------------------------------------------------------------------------------
# The release build's Step 10.0 (the primary instrument)
# --------------------------------------------------------------------------------------------

FIXTURE = "vault/tools/tests/fixtures/d445af8b_verify/pp000001.md"


class TheBuildRefusesBothSpellings(unittest.TestCase):
    """A source tree, a box, and the real verdict gate armed over them, as
    test_build_scope_refusal_f0156dcd2699 arms it."""

    def setUp(self):
        for name in ("SHIP_RESOLVER", "SHIP_CENSUS", "PACKED_SCOPES", "DRY_RUN",
                     "PACKED_PRIVATE_ALLOWED", "PACKED_PRIVATE_ALLOWANCE"):
            self.addCleanup(setattr, builder, name, getattr(builder, name))
        builder.DRY_RUN = False
        builder.PACKED_PRIVATE_ALLOWED, builder.PACKED_PRIVATE_ALLOWANCE = frozenset(), ""
        work = Path(tempfile.mkdtemp(prefix="build-private-scope-f015064996f3-")).resolve()
        self.addCleanup(shutil.rmtree, work, True)
        self.source, self.box = work / "source", work / "box"
        self.source.mkdir()
        self.box.mkdir()
        resolver = ship_verdict.ShipVerdictResolver.from_sources(manifest_rows=[
            ("vault/tools/", ship_verdict.SHIP_AS_IS, None),
            ("vault/files/", ship_verdict.SHIP_AS_IS, None),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            builder.init_ship_verdicts(self.source, resolver=resolver)

    def pack(self, rel: str, text: str) -> None:
        src = self.source / rel
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(text, encoding="utf-8")
        builder.copy_file(str(src), str(self.box / rel), source_tree=str(self.source))
        self.assertTrue((self.box / rel).is_file(), f"fixture premise: the gate ships {rel}")

    def refuse(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                builder.refuse_private_records_packed(str(self.box))
            except SystemExit as stop:
                return stop.code, out.getvalue()
        return None, out.getvalue()

    def test_a_packed_record_written_private_refuses_the_build_by_name(self):
        self.pack(FIXTURE, record("pp000001", "extraction_scope: private\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(f"{FIXTURE} (source {FIXTURE}: extraction_scope private)", out)

    def test_a_packed_record_written_argo_private_still_refuses_the_build(self):
        self.pack(FIXTURE, record("pp000001", "extraction_scope: argo-private\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn(f"{FIXTURE} (source {FIXTURE}: extraction_scope argo-private)", out)

    def test_the_new_spelling_inside_a_value_the_yaml_reader_serializes_refuses(self):
        self.pack("vault/files/pp000002.md",
                  record("pp000002", "extraction_scope: [ship, private]\n"))
        code, out = self.refuse()
        self.assertEqual(code, 1, out)
        self.assertIn("vault/files/pp000002.md", out)

    def test_external_ship_and_a_longer_word_pack_clean(self):
        self.pack("vault/files/pp000003.md", record("pp000003", "extraction_scope: external\n",
                                                     rtype="external-artifact"))
        self.pack("vault/files/pp000004.md", record("pp000004", "extraction_scope: ship\n"))
        self.pack("vault/files/pp000005.md", record("pp000005", "extraction_scope: privateer\n"))
        code, out = self.refuse()
        self.assertIsNone(code, out)


# --------------------------------------------------------------------------------------------
# The release test-harness's check 6 (the second instrument)
# --------------------------------------------------------------------------------------------

CHECK6 = "no private/reference-only scope leaked into vault/files"


class TheHarnessFailsBothSpellings(_Vault):
    """A release-shaped root with the box's own two readers, as
    test_harness_check_scope_f0156dcd2699 builds it."""

    def setUp(self):
        super().setUp()
        lib = self.root / "vault" / "tools" / "lib"
        lib.mkdir(parents=True)
        for name in ("governed_path.py", "python_tool_frontmatter.py"):
            shutil.copy2(TOOLS / "lib" / name, lib / name)

    def plant_at(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def check6(self) -> dict:
        results, _stats = harness.run_checks(self.root)
        found = [r for r in results if r["check"] == CHECK6]
        self.assertEqual(len(found), 1, "fixture premise: check 6 runs, once, by its name")
        return found[0]

    def sweep(self) -> dict:
        return harness.private_scope_sweep(self.root, harness._box_fenced_reader(self.root)[0])

    def test_a_record_written_private_outside_vault_files_fails_by_path(self):
        self.plant_at(FIXTURE, record("pp000001", "extraction_scope: private\n"))
        self.assertEqual([path for path, _scope in self.sweep()["private"]], [FIXTURE])
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn(f"LEAKED: ['{FIXTURE}']", result["detail"])

    def test_the_new_spelling_inside_a_value_it_cannot_read_is_named_leaked(self):
        self.plant_at("vault/templates/pp000006.md",
                      record("pp000006", "extraction_scope: !!str private\n"))
        self.assertEqual([path for path, _scope in self.sweep()["private"]],
                         ["vault/templates/pp000006.md"])

    def test_a_vault_files_entry_written_private_is_leaked_not_merely_not_ship(self):
        self.plant("pp000007.md", record("pp000007", "extraction_scope: private\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("LEAKED: ['pp000007.md']", result["detail"])
        self.assertNotIn("NOT-SHIP", result["detail"])

    def test_argo_private_still_fails_in_both_homes(self):
        self.plant("pp000008.md", record("pp000008", "extraction_scope: argo-private\n"))
        self.plant_at(FIXTURE, record("pp000001", "extraction_scope: argo-private\n"))
        result = self.check6()
        self.assertFalse(result["ok"], result)
        self.assertIn("pp000008.md", result["detail"])
        self.assertIn(FIXTURE, result["detail"])

    def test_external_outside_vault_files_and_ship_inside_pass(self):
        self.plant("pp000009.md", record("pp000009", "extraction_scope: ship\n"))
        self.plant_at("vault/templates/pp000010.md",
                      record("pp000010", "extraction_scope: external\n", rtype="external-artifact"))
        result = self.check6()
        self.assertTrue(result["ok"], result)


# --------------------------------------------------------------------------------------------
# The update catalog and the release manifest
# --------------------------------------------------------------------------------------------

RELEASE = (
    "---\n"
    "uid: {uid}\n"
    "type: release\n"
    "status: shipped\n"
    "release_version: '{version}'\n"
    "{scope}"
    "---\n\nbody\n"
)


class TheUpdateCatalogLeavesOutBothSpellings(_Vault):
    """A release record a private scope marks is test cargo (MindBridge's content releases),
    never a Tropo-OS version a customer is offered."""

    def test_only_the_unmarked_and_ship_releases_are_in_the_catalog(self):
        for uid, version, scope in (("91c800000031", "9.9.1", "extraction_scope: ship\n"),
                                    ("91c800000032", "9.9.2", "extraction_scope: private\n"),
                                    ("91c800000033", "9.9.3", "extraction_scope: argo-private\n"),
                                    ("91c800000034", "9.9.4", "")):
            self.plant(f"{uid}.md", RELEASE.format(uid=uid, version=version, scope=scope))
        catalog = update_manifest.load_release_catalog(self.files)
        self.assertEqual([row["release_version"] for row in catalog], ["9.9.1", "9.9.4"])


class TheReleaseManifestAcceptsBothSpellings(_Vault):

    def scope_findings(self, scope: str) -> list:
        fm = {"uid": "91c800000040", "type": "ship-artifact", "kind": "file",
              "source_mode": "skip", "canonical_source": "vault/files/x.md",
              "extraction_scope": scope}
        entry = release_manifest.ManifestEntry(uid="91c800000040",
                                               path=self.files / "91c800000040.md", fm=fm)
        findings = release_manifest.check_entry(entry, {}, studio_root=self.root)
        return [f for f in findings if f.check_id == "C6-extraction-scope-enum"]

    def test_both_spellings_pass_the_enum(self):
        for scope in SPELLINGS:
            with self.subTest(scope=scope):
                self.assertEqual(self.scope_findings(scope), [])

    def test_an_unknown_value_is_still_p0(self):
        findings = self.scope_findings("team-private")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, "P0")


if __name__ == "__main__":
    unittest.main()
