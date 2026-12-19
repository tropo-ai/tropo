#!/usr/bin/env python3
"""ERM B4 (dev-spec f0151e47e6f6): extraction and curation. Stage 1: CURATION (AC6 to AC9). Stage 2: CONVERSION
(AC10 and AC11). Stage 3: EXTRACTION, leg 1 (AC2; AC1 and AC3 follow in the same leg).

One test class per criterion, named in each criterion's `verify.command`. Every test for a
criterion lives in that class, so the locked command collects it:

  DuplicatesAreReportedNeverMerged   AC6  tropo-curate.py duplicates; the read-only commands write no byte;
                                          `merged_into` is written only in lib/curation.merge_apply
  MergeIsThePrincipalsAct            AC7  merge --plan and merge --apply; the principal-act gate (B2's rule);
                                          the field-by-value matrix at the tool's main
  ConfirmationIsThePrincipalsBatch   AC8  statement and confirm; the field-by-value matrix at the tool's main
  ConfirmedItemsDrawNoCheck8Finding  AC8 + capsules 1.1 (f015f64867df): a real confirm on a person fact and a
                                          company role draws no confirmed-cites-principal finding from check-one
  CardNamesTheWeakLines              AC9  tropo-curate.py card
  Route2ConversionIsGeneralAndChecked  AC10  tropo-convert-notes.py plan, apply and verify (lib/route2.py)
  ConversionIsAtomicAndReversible      AC11  apply's lock, guard, journal and restore; rollback
  MechanicalReadIsExact                AC2   tropo-extract-parties.py read: ids, dated lines and header, attendee,
                                             author and speaker lines exactly as written, with character offsets,
                                             from a governed source only, through the Studio's body reader
  ExtractionDraftsOnly                 AC1   lib/parties_draft.validate_extraction: the draft ceiling (levels, status,
                                             scope, confirmed_*), the closed inferred-field table, the generated
                                             envelope (leg 1: at validation; apply's records are leg 2)
  PlanValidatesWholeAndNeverGuesses    AC3   tropo-extract-parties.py plan: every refusal by entry and key, bytes
                                             unchanged; B3's three-way resolution (ruling 1); @key references

Later legs add their classes to this file (extraction AC1, AC3 to AC5 and AC15; AC12 and AC13); curation's,
conversion's and extraction's classes stay together here. Extraction's Studio is ExtractionStudio: the corpus
vault/tools/tests/fixtures/extraction/extraction/ (vault/files and external/) copied in before its one index
build, then two Office stand-ins with their extraction caches and one unindexed file planted after it.

Run a class:    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_extraction_curation_f0151e47e6f6.py <Class> -v
Run a control:  python3 -B vault/tools/tests/test_extraction_curation_f0151e47e6f6.py --control <name>
List them:      python3 -B vault/tools/tests/test_extraction_curation_f0151e47e6f6.py --list-controls

THE FIXTURES are real scratch Studios (support_f015e652f0dc.ScratchStudio: this tree's .tropo, tools,
lib and capsules, a fixture studio identity), with vault/tools/tests/fixtures/extraction/curation/
copied into vault/files BEFORE the one index build, which the Studio's own tropo-rebuild-index.py
makes. The tool runs as the scratch Studio's own copy, as a subprocess, from its root, with GIT_* and
TROPO_* scrubbed. The one contact detail the card test needs is planted at build time, never stored.
A fixture that did not reach the state a test needs fails with ``FIXTURE DID NOT PLANT``.

CONTROLS mutate the REAL file in place (the call site the tool runs), prove the named tests green
unmutated first, require the anchor to occur exactly once, require red BY ASSERTION with the named
phrase, and restore the exact bytes (also on SIGTERM, SIGINT and SIGHUP), checked by sha256. Pattern:
the CONTROLS table and run_control of test_release_board_refresh_f015075f4be2.py, with one addition:
a control may carry several anchored edits (`edits`), each found exactly once.
Exit 1 = CAUGHT (every control run caught); 0 = MISSED or VOID.
"""
from __future__ import annotations

import ast
import atexit
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import yaml

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from support_f015e652f0dc import FIXTURE_IDENTITY, ScratchStudio  # noqa: E402

SPEC_UID = "f0151e47e6f6"
TOOL_REL = "vault/tools/tropo-curate.py"
CURATION_LIB = TOOLS / "lib" / "curation.py"
FIXTURES = TESTS / "fixtures" / "extraction" / "curation"

# ---- the corpus, by uid ------------------------------------------------------------------------------
PRINCIPAL = "fc0600000001"          # Wren Ashdown, human
AGENT_PRINCIPAL = "fc0600000002"    # Quill, agent-executive
OTHER_HUMAN = "fc0600000003"        # Ilse Marrow, human
WREN = "fc0100000001"               # the principal's person record (principal_uid -> PRINCIPAL)
PELL = "fc0100000002"               # a contact
OTTOLINE = "fc0100000060"           # the card subject
PLANTED = "fc0100000070"            # planted at build time: a fact holding a phone number
M1_DUP, M1_SURVIVOR = "fc0100000020", "fc0100000021"
M2_DUP, M2_SURVIVOR, M2_NAMESAKE = "fc0100000030", "fc0100000031", "fc0100000032"
ARCHIVED_IN_ERROR, NEAR_NAMESAKE = "fc0100000040", "fc0100000041"
MERGED_DUP, MERGED_SURVIVOR = "fc0100000050", "fc0100000051"
COMPANY_A, COMPANY_B = "fc0200000001", "fc0200000002"
STATEMENT_NOTE = "fc0300000001"     # surfaced_by PRINCIPAL
PHONE = "+44 7700 900123"           # a drama-range number; planted, never stored in a fixture
PHONE_DIGITS = "7700 900123"

#: AC6: every candidate pair the corpus plants, and the evidence kinds each must carry.
EXPECTED_PAIRS = {
    ("company", COMPANY_A, COMPANY_B): {"shared-identifier"},
    ("person", "fc0100000010", "fc0100000011"): {"shared-identifier"},
    ("person", "fc0100000012", "fc0100000013"): {"equal-name"},
    ("person", "fc0100000014", "fc0100000015"): {"alias-overlap"},
    ("person", "fc0100000016", "fc0100000017"): {"alias-overlap"},
    ("person", "fc0100000018", "fc0100000019"): {"alias-overlap"},
    ("person", M1_DUP, M1_SURVIVOR): {"shared-identifier"},
    ("person", M2_DUP, M2_SURVIVOR): {"alias-overlap"},
    ("person", M2_DUP, M2_NAMESAKE): {"equal-name"},
}
#: The clean corpus: the principal registry and three people who share nothing.
CLEAN_UIDS = (PRINCIPAL, AGENT_PRINCIPAL, WREN, PELL, OTTOLINE, STATEMENT_NOTE, "fc0300000002")

#: AC9: the card subject's attributes in the card's field order, and each one's weaknesses.
OTTOLINE_ATTRIBUTES = {
    "affiliations[0]": [],
    "affiliations[1]": ["summary-basis"],
    "facts[0]": ["undated"],
    "facts[1]": ["unverified"],
    "facts[2]": ["unverified", "uncited", "undated"],
    "facts[3]": [],
    "facts[4]": ["unverified"],
    "relationship_owners[0]": ["unverified"],
}
#: The stated order (lib/curation.WEAKNESS_ORDER, more weaknesses first, then field and position).
OTTOLINE_WEAKEST = ["facts[2]", "facts[1]", "relationship_owners[0]", "affiliations[1]", "facts[0]"]

PLANTED_TEXT = f"""---
uid: {PLANTED}
type: person
title: Marit Quell
name: Marit Quell
status: proposed
state: active
principal: {PLANTED}
aliases: []
not_to_be_confused_with: []
identifiers: {{}}
identifier_sources: {{}}
affiliations: []
facts:
- text: Reach her on {PHONE} after six.
  level: unverified
  source: fc0300000002
  as_of: '2026-03'
relationship_owners: []
description: Planted at build time by the card test; never stored in the fixture folder.
extraction_scope: ship
created: '2026-10-09'
created_by: fixture
modified: '2026-10-09'
modified_by: fixture
schema_version: 2
capsule_version: '1.0'
governed_by: 8dd772a0
---

# Marit Quell

## Who
Planted at build time by the card test.

## Sources
- [fc0300000002](fc0300000002.md)
"""


#: Planted at build time in the merge Studio (never stored): a duplicate whose alias is an email address.
CONTACT_DUP, CONTACT_SURVIVOR = "fc0100000080", "fc0100000081"
CONTACT_ALIAS = "corvin.ashe@lantern.example"
#: Planted at build time in the confirm Studio (never stored): a fact whose existing level note holds a phone.
NOTED = "fc0100000082"


def _planted_person(uid: str, name: str, aliases: list, facts: str = "facts: []") -> str:
    return (f"---\nuid: {uid}\ntype: person\ntitle: {name}\nname: {name}\nstatus: proposed\nstate: active\n"
            f"principal: {uid}\naliases: {json.dumps(aliases)}\nnot_to_be_confused_with: []\nidentifiers: {{}}\n"
            f"identifier_sources: {{}}\naffiliations: []\n{facts}\nrelationship_owners: []\n"
            f"description: Planted at build time by a curation test; never stored in the fixture folder.\n"
            f"extraction_scope: ship\ncreated: '2026-10-09'\ncreated_by: fixture\nmodified: '2026-10-09'\n"
            f"modified_by: fixture\nschema_version: 2\ncapsule_version: '1.0'\ngoverned_by: 8dd772a0\n---\n\n"
            f"# {name}\n\n## Who\nPlanted at build time by a curation test.\n\n## Sources\n"
            f"- [fc0300000002](fc0300000002.md)\n")


MERGE_PLANTED = {
    f"corvin-ashe-{CONTACT_DUP}.md": _planted_person(CONTACT_DUP, "Corvin Ashe", ["Corvin A.", CONTACT_ALIAS]),
    f"corvin-ashe-mott-{CONTACT_SURVIVOR}.md": _planted_person(CONTACT_SURVIVOR, "Corvin Ashe-Mott", []),
}
CONFIRM_PLANTED = {
    f"hollis-vane-{NOTED}.md": _planted_person(
        NOTED, "Hollis Vane", [],
        "facts:\n- text: Runs the Tallow Bay ferry office.\n  level: unverified\n  source: fc0300000002\n"
        f"  as_of: '2026-02'\n  level_note: Checked by calling {PHONE} on the day."),
}


def _lib(name: str):
    """The library under test, or a failure BY ASSERTION naming it when it does not exist yet."""
    import importlib
    try:
        return importlib.import_module(f"lib.{name}")
    except ModuleNotFoundError as exc:
        if exc.name == f"lib.{name}":
            raise AssertionError(f"lib/{name}.py does not exist: the {name} library is not built yet") from None
        raise


# ---- fixture Studios -------------------------------------------------------------------------------------
class CurationStudio(ScratchStudio):
    """A ScratchStudio whose vault/files holds the curation fixtures (all, or only the uids named) and
    any planted records, BEFORE its one index build."""

    def __init__(self, label: str, *, only=None, planted=None) -> None:
        self.only = tuple(only) if only else None
        self.planted = dict(planted or {})
        self._seeded = False
        super().__init__(prefix=f"curation-{label}-", strict=True)
        #: every file's bytes as built, before any command ran here (AC6 compares against this, so a
        #: write by a command another test ran first in this Studio is seen too)
        self.built = self.snapshot()

    def rebuild_index(self) -> None:
        if not self._seeded:
            self._seeded = True
            files = self.root / "vault" / "files"
            for path in sorted(FIXTURES.glob("*.md")):
                if self.only is None or any(path.name == f"{u}.md" or path.name.endswith(f"-{u}.md")
                                            for u in self.only):
                    shutil.copy2(path, files / path.name)
            for name, text in self.planted.items():
                (files / name).write_text(text, encoding="utf-8")
        super().rebuild_index()

    def tool(self, *args: str) -> subprocess.CompletedProcess:
        """The scratch Studio's own tropo-curate.py, as a subprocess from its root."""
        return self.run("-B", TOOL_REL, *args)

    def answer(self, *args: str):
        """(exit code, the --json answer object) of one command."""
        proc = self.tool("--json", *args)
        try:
            return proc.returncode, json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"tropo-curate.py {' '.join(args)} printed no JSON object (exit {proc.returncode}): "
                                 f"{(proc.stdout + proc.stderr)[-1500:]}") from None

    def file_of(self, uid: str) -> Path:
        hits = [p for p in (self.root / "vault" / "files").glob(f"*{uid}.md")
                if p.name == f"{uid}.md" or p.name.endswith(f"-{uid}.md")]
        if len(hits) != 1:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the file for {uid}: {hits}")
        return hits[0]

    def frontmatter(self, uid: str) -> dict:
        text = self.file_of(uid).read_text(encoding="utf-8")
        return yaml.safe_load(text[4:].split("\n---\n", 1)[0])

    def snapshot(self) -> dict:
        """sha256 of every file under the Studio root, by relative path."""
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.root.rglob("*")) if p.is_file()}

    def record_bytes(self) -> dict:
        return {p.name: p.read_bytes() for p in sorted((self.root / "vault" / "files").glob("*.md"))}

    #: What the tools never change (code, capsules, the Studio identity), left out of the state snapshot.
    STATIC = ("vault/tools/", "vault/capsules/", ".tropo/")

    def state_bytes(self) -> dict:
        """Every file a write and its index refresh can touch: the records, the index surfaces, the seal,
        the ratchet, the locks and counters (everything but STATIC), by relative path."""
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in sorted(self.root.rglob("*"))
                if p.is_file() and not p.relative_to(self.root).as_posix().startswith(self.STATIC)}

    def restore_state(self, saved: dict) -> None:
        """Put the records AND the index state back byte for byte, so the next refresh starts from a trusted
        snapshot that matches the sources (an incremental refresh refuses when other sources changed)."""
        for rel in set(self.state_bytes()) - set(saved):
            (self.root / rel).unlink()
        for rel, data in saved.items():
            path = self.root / rel
            if not path.exists() or path.read_bytes() != data:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        if self.state_bytes() != saved:
            raise AssertionError(f"the state of {self.root} was not restored byte for byte")

    def restore_records(self, saved: dict) -> None:
        """Put vault/files back byte for byte: rewrite what changed, remove what a test created."""
        files = self.root / "vault" / "files"
        for path in files.glob("*.md"):
            if path.name not in saved:
                path.unlink()
        for name, data in saved.items():
            path = files / name
            if not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)
        if self.record_bytes() != saved:
            raise AssertionError(f"{files} was not restored byte for byte")


_STUDIOS: dict = {}


def studio(name: str) -> CurationStudio:
    """Built once per process; read-only callers share `curation` and `clean`."""
    if name not in _STUDIOS:
        if name == "curation":
            _STUDIOS[name] = CurationStudio(name, planted={f"marit-quell-{PLANTED}.md": PLANTED_TEXT})
        elif name == "clean":
            _STUDIOS[name] = CurationStudio(name, only=CLEAN_UIDS)
        elif name == "merge":
            _STUDIOS[name] = CurationStudio(name, planted=MERGE_PLANTED)
        elif name == "confirm":
            _STUDIOS[name] = CurationStudio(name, planted=CONFIRM_PLANTED)
        elif name == "confirm-check":   # its own Studio: the confirms here change records the AC8 class reads
            _STUDIOS[name] = CurationStudio(name, planted=CONFIRM_PLANTED)
        else:
            _STUDIOS[name] = CurationStudio(name)
    return _STUDIOS[name]


@atexit.register
def _close_studios() -> None:
    for built in _STUDIOS.values():
        with contextlib.suppress(Exception):
            built.close()


def _pairs(answer: dict) -> dict:
    return {(p["kind"], p["a"]["uid"], p["b"]["uid"]): p for p in answer.get("pairs") or []}


def _party_uids(s: CurationStudio) -> list:
    out = []
    for path in sorted((s.root / "vault" / "files").glob("*.md")):
        fm = yaml.safe_load(path.read_text(encoding="utf-8")[4:].split("\n---\n", 1)[0])
        if isinstance(fm, dict) and fm.get("type") in ("person", "company"):
            out.append(str(fm["uid"]))
    return out


# ---- AC6's static assertion: where `merged_into` is written ----------------------------------------------
#: The one function allowed to write `merged_into` (AC6: "found only in the merge-apply function").
MERGE_APPLY = ("lib/curation.py", "merge_apply")
#: Calls that READ a key named as their first argument; any other call given "merged_into" is a write.
_READ_CALLS = frozenset({"get"})


def _docstring_ids(tree: ast.AST) -> set:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


#: The B4 tools and libraries: every write form is checked in these. The rest of vault/tools is checked
#: for the forms that write a record (a YAML key emitted, a subscript store), since an answer object
#: elsewhere may carry `merged_into` as a label (lib/people_answers does, for display).
B4_SOURCES = ("tropo-curate.py", "tropo-extract-parties.py", "tropo-convert-notes.py", "lib/curation.py",
              "lib/parties_draft.py", "lib/route2.py")
RECORD_WRITE_FORMS = ("a YAML key emitted", "subscript store")


def merged_into_sites(path: Path) -> list:
    """(rel, enclosing functions, line, 'write' | 'read', why) for every place a module names
    `merged_into` in code. A WRITE is: a subscript store or delete with that key, a dict literal key, a
    keyword argument of that name, an attribute store, a call given the field name as an argument (other
    than `.get`), or a string holding `merged_into:` (a YAML key being emitted). A read is a subscript
    load, `.get`, a comparison, a member of a tuple, list or set of field names, or a message that
    mentions the field among other words."""
    rel = path.relative_to(TOOLS).as_posix()
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = _docstring_ids(tree)
    parent = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node

    def functions(node) -> tuple:
        names = []
        while node in parent:
            node = parent[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.append(node.name)
        return tuple(reversed(names))

    sites = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "merged_into":
            sites.append((rel, functions(node), getattr(node.value, "lineno", 0), "write", "keyword argument"))
        elif isinstance(node, ast.Attribute) and node.attr == "merged_into" and isinstance(node.ctx, (ast.Store, ast.Del)):
            sites.append((rel, functions(node), node.lineno, "write", "attribute store"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "merged_into" in node.value \
                and id(node) not in docstrings:
            up = parent.get(node)
            kind, why = "read", "named in text"
            if "merged_into:" in node.value:
                kind, why = "write", "a YAML key emitted"
            elif node.value.strip() != "merged_into":
                kind, why = "read", "named in a message"
            elif isinstance(up, ast.Subscript) and up.slice is node:     # Python 3.9: the slice is the key itself
                kind, why = ("write", "subscript store") if isinstance(up.ctx, (ast.Store, ast.Del)) else ("read", "subscript load")
            elif isinstance(up, ast.Dict) and node in up.keys:
                kind, why = "write", "dict key"
            elif isinstance(up, ast.Call) and node in up.args:
                func = up.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                kind, why = ("read", f"{name}()") if name in _READ_CALLS else ("write", f"argument of {name}()")
            elif isinstance(up, ast.Compare):
                kind, why = "read", "comparison"
            elif isinstance(up, (ast.Tuple, ast.List, ast.Set)):
                kind, why = "read", "a field name in a collection"
            sites.append((rel, functions(node), node.lineno, kind, why))
    return sites


def tool_sources() -> list:
    """Every Python file the Studio runs as a tool or library: vault/tools/*.py and vault/tools/lib/*.py."""
    return sorted(TOOLS.glob("*.py")) + sorted((TOOLS / "lib").glob("*.py"))


# ==== AC6 ===================================================================================================
class DuplicatesAreReportedNeverMerged(unittest.TestCase):
    """AC6: `duplicates` lists pairs of person or company records that share an identifier value (any
    key, each holder with its issuer and source), have equal folded names, or have overlapping aliases,
    each with its evidence, and writes nothing. The principal's own record is never offered with the
    person record linked to it. No code path but merge --apply writes `merged_into` (a static assertion),
    and every read-only command run over a duplicate-heavy corpus leaves every byte unchanged."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.s = studio("curation")
        cls.rc, cls.answer = cls.s.answer("duplicates")

    def test_every_candidate_and_nothing_else_is_reported(self):
        self.assertEqual(self.rc, 0, f"duplicates did not answer: {self.answer.get('refusal')}")
        found = _pairs(self.answer)
        self.assertEqual(sorted(found), sorted(EXPECTED_PAIRS),
                         f"the pairs reported are not the planted candidates: extra "
                         f"{sorted(set(found) - set(EXPECTED_PAIRS))}, missing {sorted(set(EXPECTED_PAIRS) - set(found))}")
        for key, kinds in EXPECTED_PAIRS.items():
            got = {e["kind"] for e in found[key]["evidence"]}
            self.assertEqual(got, kinds, f"{key} carries evidence {sorted(got)}, not {sorted(kinds)}")
        self.assertEqual(self.answer.get("count"), len(EXPECTED_PAIRS))
        self.assertEqual((self.answer.get("merged"), self.answer.get("written")), (0, []),
                         "duplicates says it merged or wrote something")

    def test_a_shared_identifier_is_evidence_with_each_holders_issuer_and_source(self):
        found = _pairs(self.answer)
        for key, ident_key, issuers in ((("person", "fc0100000010", "fc0100000011"), "directory_id",
                                         {"fc0100000010": ("lantern-directory", "fc0300000002"),
                                          "fc0100000011": ("coldharbour-directory", "fc0300000003")}),
                                        (("company", COMPANY_A, COMPANY_B), "registry_no",
                                         {COMPANY_A: ("harbour-registry", "fc0300000002"),
                                          COMPANY_B: ("harbour-registry", "fc0300000003")})):
            self.assertIn(key, found, f"a shared identifier was not reported: {key}")
            evidence = [e for e in found[key]["evidence"] if e["kind"] == "shared-identifier"]
            self.assertEqual(len(evidence), 1, f"{key}: {found[key]['evidence']}")
            self.assertEqual(evidence[0]["key"], ident_key)
            holders = {h["uid"]: (h["issuer"], h["source"]) for h in evidence[0]["holders"]}
            self.assertEqual(holders, issuers, f"{key}: each holder must carry its own issuer and source")
            values = {h["uid"]: h["value"] for h in evidence[0]["holders"]}
            self.assertNotEqual(*values.values(), msg="FIXTURE DID NOT PLANT: the two values should differ in case")

    def test_equal_folded_names_are_evidence(self):
        found = _pairs(self.answer)
        for key, folded in ((("person", "fc0100000012", "fc0100000013"), "mirela szabo"),
                            (("person", M2_DUP, M2_NAMESAKE), "lior brandvik")):
            self.assertIn(key, found, f"equal folded names were not reported: {key}")
            evidence = [e for e in found[key]["evidence"] if e["kind"] == "equal-name"]
            self.assertTrue(evidence, f"equal folded names were not reported as such: {found[key]['evidence']}")
            self.assertEqual(evidence[0]["folded"], folded)
        names = {self.s.frontmatter(u)["name"] for u in ("fc0100000012", "fc0100000013")}
        self.assertEqual(len(names), 2, "FIXTURE DID NOT PLANT: the two names should differ before folding")

    def test_an_alias_overlap_is_evidence_either_way(self):
        found = _pairs(self.answer)
        for key, folded, roles in (
                (("person", "fc0100000014", "fc0100000015"), "teo v", {"fc0100000014": "alias", "fc0100000015": "alias"}),
                (("person", "fc0100000016", "fc0100000017"), "juno halloran", {"fc0100000016": "name", "fc0100000017": "alias"}),
                (("person", "fc0100000018", "fc0100000019"), "k moy", {"fc0100000018": "alias", "fc0100000019": "name"}),
                (("person", M2_DUP, M2_SURVIVOR), "lior b", {M2_DUP: "alias", M2_SURVIVOR: "alias"})):
            self.assertIn(key, found, f"an alias overlap was not reported: {key}")
            evidence = [e for e in found[key]["evidence"] if e["kind"] == "alias-overlap"]
            self.assertTrue(evidence, f"an alias overlap was not reported as such: {key} {found[key]['evidence']}")
            self.assertEqual(evidence[0]["folded"], folded)
            self.assertEqual({item["uid"]: item["as"] for item in evidence[0]["labels"]}, roles,
                             f"{key}: the evidence must say which label of which record overlapped")

    def test_the_principal_pair_is_never_offered(self):
        people_resolve = _lib("people_resolve")
        principal_name = self.s.frontmatter(PRINCIPAL).get("name")
        person = self.s.frontmatter(WREN)
        self.assertEqual(people_resolve.fold(principal_name), people_resolve.fold(person["name"]),
                         "FIXTURE DID NOT PLANT: the principal record's name should fold to the person's")
        self.assertEqual(person.get("principal_uid"), PRINCIPAL, "FIXTURE DID NOT PLANT: the principal_uid link")
        offered = [key for key in _pairs(self.answer) if PRINCIPAL in key or WREN in key]
        self.assertEqual(offered, [], f"the principal's record was offered as a merge candidate: {offered}")

    def test_an_archived_record_is_never_a_candidate(self):
        people_resolve = _lib("people_resolve")
        dup, survivor = self.s.frontmatter(MERGED_DUP), self.s.frontmatter(MERGED_SURVIVOR)
        self.assertEqual(dup.get("state"), "archived", "FIXTURE DID NOT PLANT: the merged duplicate is archived")
        self.assertIn(people_resolve.fold(dup["name"]), {people_resolve.fold(a) for a in survivor["aliases"]},
                      "FIXTURE DID NOT PLANT: the survivor holds the duplicate's name")
        offered = [key for key in _pairs(self.answer) if MERGED_DUP in key or ARCHIVED_IN_ERROR in key]
        self.assertEqual(offered, [], f"an archived record was offered as a candidate: {offered}")

    def test_a_clean_corpus_reports_nothing(self):
        clean = studio("clean")
        rc, answer = clean.answer("duplicates")
        self.assertEqual(rc, 0, f"duplicates did not answer on the clean corpus: {answer.get('refusal')}")
        self.assertEqual(answer.get("pairs"), [], f"a clean corpus reported pairs: {answer.get('pairs')}")
        self.assertEqual(answer.get("count"), 0)
        self.assertGreaterEqual(len(_party_uids(clean)), 3, "FIXTURE DID NOT PLANT: the clean corpus has its people")

    def test_read_only_commands_change_no_byte(self):
        """Every read-only command of this stage, over the duplicate-heavy corpus, text and --json: every
        file under the Studio keeps the bytes it was built with (setUpClass ran `duplicates` already; the
        comparison is with the build, so that run is covered too)."""
        before = self.s.built
        uids = _party_uids(self.s)
        self.assertGreaterEqual(len(uids), 20, "FIXTURE DID NOT PLANT: the duplicate-heavy corpus")
        runs = [("duplicates",), ("--json", "duplicates"), ("card", "fc0300000001"), ("card", PRINCIPAL)]
        for uid in uids:
            runs += [("card", uid), ("--json", "card", uid)]
        for _kind, a, b in EXPECTED_PAIRS:
            runs += [("merge", "--plan", a, b), ("--json", "merge", "--plan", b, a)]
        runs += [("merge", "--plan", WREN, PRINCIPAL), ("merge", "--plan", MERGED_DUP, MERGED_SURVIVOR),
                 ("merge", "--plan", ARCHIVED_IN_ERROR, NEAR_NAMESAKE), ("merge", "--plan", M1_DUP, COMPANY_A)]
        runs += [("queue",), ("--json", "queue"), ("queue", "--profiles", str(self.s.base))]
        exits = {}
        for args in runs:
            exits[args] = self.s.tool(*args).returncode
        self.assertTrue(all(code in (0, 1) for code in exits.values()), f"a read-only command errored: {exits}")
        rc, queue = self.s.answer("queue")
        names = {entry["name"]: entry for entry in queue.get("entries") or []}
        self.assertEqual((rc, sorted(names)), (0, ["Ottoline", "Rosalind Vey"]),
                         f"FIXTURE DID NOT PLANT: the queue run read no unresolved name: {queue.get('refusal') or names}")
        self.assertEqual([m["uid"] for m in names["Ottoline"]["possible_matches"]], [OTTOLINE],
                         "the queue does not name the possible match")
        after = self.s.snapshot()
        changed = sorted(rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel))
        self.assertEqual(changed, [], f"a read-only command changed a record's bytes: {changed[:8]}")

    def test_the_read_only_commands_never_refresh_the_index(self):
        """merge --plan, card, duplicates and queue reach neither the sealed writer (lib/curation's one door
        to it, `_rebuild_module`) nor a rebuild subprocess, and leave the index surfaces' bytes as built."""
        curation = _lib("curation")
        doors, spawned = [], []
        real_run = subprocess.run

        def door(root):
            doors.append(str(root))
            raise RuntimeError("the read-only test's spy: no refresh may happen here")

        def run(args, *rest, **kwargs):
            if any("tropo-rebuild-index" in str(a) for a in (args if isinstance(args, (list, tuple)) else [args])):
                spawned.append(args)
            return real_run(args, *rest, **kwargs)

        with mock.patch.object(curation, "_rebuild_module", door), mock.patch.object(subprocess, "run", run):
            curation.refresh_index(self.s.root, ["fc0000000000"])
            self.assertEqual(len(doors), 1, "FIXTURE DID NOT PLANT: the spy does not sit on the refresh door")
            doors.clear()
            for args in (("duplicates",), ("queue",), ("card", OTTOLINE), ("card", PLANTED),
                         ("merge", "--plan", M1_DUP, M1_SURVIVOR), ("merge", "--plan", COMPANY_A, COMPANY_B)):
                code, _answer = run_main(self.s.root, *args)
                self.assertIn(code, (0, 1), f"{' '.join(args)} errored")
        self.assertEqual((doors, spawned), ([], []), f"a read-only command refreshed the index: {doors} {spawned}")
        surfaces = [rel for rel in self.s.built if rel.startswith(("vault/00-index", "vault/00-archive-index",
                                                                    ".tropo-studio/locks/"))]
        self.assertTrue(surfaces, "FIXTURE DID NOT PLANT: the index surfaces")
        now = self.s.snapshot()
        self.assertEqual([rel for rel in surfaces if now.get(rel) != self.s.built[rel]], [],
                         "a read-only command changed an index surface")

    def test_merged_into_is_written_nowhere_but_the_merge_apply_function(self):
        sites = [site for path in tool_sources() for site in merged_into_sites(path)]
        reads = [s for s in sites if s[3] == "read"]
        self.assertGreaterEqual(len({s[0] for s in reads}), 3,
                                f"the scan read too little to mean anything (it saw merged_into read in "
                                f"{sorted({s[0] for s in reads})})")
        writes = [s for s in sites if s[3] == "write" and (s[0] in B4_SOURCES or s[4] in RECORD_WRITE_FORMS)]
        stray = [s for s in writes if not (s[0] == MERGE_APPLY[0] and MERGE_APPLY[1] in s[1])]
        self.assertEqual(stray, [], f"merged_into is written outside {MERGE_APPLY[0]}:{MERGE_APPLY[1]}: {stray}")
        inside = [s for s in writes if s[0] == MERGE_APPLY[0] and MERGE_APPLY[1] in s[1]]
        self.assertTrue(inside, f"the scan found no merged_into write in {MERGE_APPLY[1]}: it cannot see the one it guards")


# ---- the production entry point, in process (the field-by-value matrices) --------------------------------
_TOOL_MODULE: dict = {}


def run_main(root: Path, *args: str):
    """(exit code, answer object) of tropo-curate.py's own `main`, the production entry point, run in this
    process with --json and --studio (the tool file of this tree, loaded by path once)."""
    if "main" not in _TOOL_MODULE:
        import importlib.util
        spec = importlib.util.spec_from_file_location("tropo_curate_under_test", TOOLS / "tropo-curate.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _TOOL_MODULE["main"] = module.main
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = _TOOL_MODULE["main"](["--json", "--studio", str(root), *args])
    return code, json.loads(out.getvalue())


#: The actor kinds of the matrices (item 5 of the build brief), and which of them are human principals.
ACTORS = (("agent slug", "quill"), ("contact", PELL), ("unresolved", "nobody-at-all"),
          ("human principal", "wren-ashdown"), ("person with principal_uid", WREN))
HUMAN_ACTORS = frozenset({"human principal", "person with principal_uid"})


def run_matrix(case: unittest.TestCase, s: CurationStudio, title: str, states, argv, expect) -> list:
    """Every actor kind crossed with every record state through `main`; each cell from the same bytes
    (restored after it). Prints the matrix; returns the cells that differ from `expect`."""
    rows, wrong = [], []
    for state, target in states:
        for kind, actor in ACTORS:
            saved, state_saved = s.record_bytes(), s.state_bytes()
            try:
                code, answer = run_main(s.root, *argv(actor, target))
                changed = sorted(name for name, data in s.record_bytes().items() if saved.get(name) != data)
            finally:
                s.restore_state(state_saved)
            got = (code, answer.get("status"), (answer.get("refusal") or {}).get("code"), bool(changed))
            want = expect(kind, state)
            rows.append(f"  {kind:<26} x {state:<15} -> exit {got[0]}, {got[1]}"
                        f"{' ' + got[2] if got[2] else ''}, {'wrote ' + ', '.join(changed) if changed else 'wrote nothing'}")
            if got != want:
                wrong.append(f"{kind} x {state}: got {got}, want {want}")
    sys.stderr.write(f"\nMATRIX {title} (actor x state -> exit, status, refusal, bytes):\n" + "\n".join(rows) + "\n")
    return wrong


# ==== AC7 ===================================================================================================
#: The record states of the merge matrix: (state, (duplicate, survivor)).
MERGE_STATES = (("live", (M1_DUP, M1_SURVIVOR)), ("archived", (ARCHIVED_IN_ERROR, NEAR_NAMESAKE)),
                ("already merged", (MERGED_DUP, MERGED_SURVIVOR)), ("principal pair", (WREN, PRINCIPAL)))


def _merge_expect(kind: str, state: str) -> tuple:
    if kind not in HUMAN_ACTORS:
        return (1, "REFUSED", "actor-not-a-human-principal", False)
    return {"live": (0, "MERGED", None, True), "archived": (1, "REFUSED", "record-archived", False),
            "already merged": (0, "ALREADY", None, False),
            "principal pair": (1, "REFUSED", "principal-pair", False)}[state]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def index_rows(root: Path, uids) -> dict:
    """The real index rows of `uids`, read by the test itself: the SQLite image's entries row (uid, type,
    status, state, fm_json) and the JSON-lines row on the current or the archive surface."""
    out = {}
    con = sqlite3.connect(f"file:{root / 'vault' / '00-index.sqlite'}?mode=ro", uri=True)
    try:
        for uid in uids:
            out[("sqlite", uid)] = con.execute(
                "SELECT uid, type, status, state, fm_json FROM entries WHERE uid = ?", (uid,)).fetchone()
    finally:
        con.close()
    for name in ("00-index.jsonl", "00-archive-index.jsonl"):
        path = root / "vault" / name
        for line in (path.read_text(encoding="utf-8").splitlines() if path.exists() else []):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("uid") in uids:
                out[(name, row["uid"])] = row
    return out


#: The ordinary exceptions a sealed writer may raise (Talos T114's R3): each must be reported, never escape.
RAISED = (RuntimeError("planted by the test: the sealed writer raised"), OSError("planted by the test: the disk said no"))


def raising_writer(exc: BaseException):
    """A stand-in for the Studio's index writer whose freshen_many raises `exc`."""
    class Raising:
        @staticmethod
        def freshen_many(uids, root):
            raise exc
    return Raising


def run_main_with_raising_writer(case: unittest.TestCase, s: CurationStudio, exc: BaseException, *args):
    """(escaped exception or None, exit code, answer) of `main` while the sealed writer raises `exc`."""
    curation = _lib("curation")
    with mock.patch.object(curation, "_rebuild_module", lambda root: raising_writer(exc)):
        try:
            code, answer = run_main(s.root, *args)
        except Exception as escaped:  # noqa: BLE001 -- an exception past the tool is what the test asserts against
            return escaped, None, {}
    return None, code, answer


def assert_rows_are_a_targeted_rebuild(case: unittest.TestCase, s: CurationStudio, uids, what: str) -> None:
    """The rows the tool left equal what the Studio's own targeted rebuild (`--only <uid>`) of the same
    records produces, and B3's reader flags none of them stale."""
    left = index_rows(s.root, uids)
    for uid in uids:
        proc = s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", uid, "--vault-path", ".")
        case.assertEqual(proc.returncode, 0, f"FIXTURE DID NOT PLANT: the targeted rebuild of {uid} failed: "
                                             f"{(proc.stdout + proc.stderr)[-600:]}")
    rebuilt = index_rows(s.root, uids)
    differs = sorted(str(k) for k in set(left) | set(rebuilt) if left.get(k) != rebuilt.get(k))
    case.assertEqual(differs, [], f"the {what} records' index rows are not what a targeted rebuild produces: {differs}")
    people_index = _lib("people_index")
    corpus = people_index.load_corpus(s.root)
    case.assertEqual(corpus.stale_caveats(list(uids)), [], f"B3's reader still flags the {what} records stale")


class MergeIsThePrincipalsAct(unittest.TestCase):
    """AC7: `merge --plan` prints the exact change set and writes nothing; `merge --apply --by <actor>`
    refuses unless the actor resolves to a human principal (B2's rule); applied, the duplicate is archived
    by status and state with merged_into, the survivor gains the duplicate's name and aliases and nothing
    else, nothing is copied, re-pointed or deleted; B3 then resolves the old uid and name to the survivor;
    a repeat writes nothing and exits 0; the pair reversed, an archived record and the principal pair are
    refused. Each test starts from the fixture bytes and puts them back."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.s = studio("merge")

    def setUp(self) -> None:
        saved = self.s.state_bytes()
        self.addCleanup(self.s.restore_state, saved)

    def _apply(self, dup=M1_DUP, survivor=M1_SURVIVOR, by="wren-ashdown"):
        return self.s.answer("merge", "--apply", "--by", by, dup, survivor)

    def test_the_plan_writes_nothing_and_its_bytes_are_the_applied_bytes(self):
        before = self.s.record_bytes()
        rc, plan = self.s.answer("merge", "--plan", M1_DUP, M1_SURVIVOR)
        self.assertEqual((rc, plan.get("status")), (0, "PLAN"), f"merge --plan did not plan: {plan.get('refusal')}")
        self.assertEqual(self.s.record_bytes(), before, "merge --plan wrote something")
        text = self.s.tool("merge", "--plan", M1_DUP, M1_SURVIVOR).stdout
        self.assertIn("+merged_into: " + M1_SURVIVOR, text, "the plan's text does not show the change set")
        rc, applied = self._apply()
        self.assertEqual((rc, applied.get("status")), (0, "MERGED"), f"the merge was not applied: {applied.get('refusal')}")
        for change in plan["changes"]:
            self.assertEqual(_sha(self.s.root / change["path"]), change["sha256_after"],
                             f"the preview is not the applied bytes: {change['path']}")
        self.assertEqual([c["sha256_after"] for c in applied["changes"]], [c["sha256_after"] for c in plan["changes"]])
        changed = sorted(n for n, d in self.s.record_bytes().items() if before.get(n) != d)
        self.assertEqual(changed, sorted(Path(c["path"]).name for c in plan["changes"]),
                         "the apply wrote a file the plan did not name")
        self.assertEqual(sorted(applied["written"]), sorted(c["path"] for c in plan["changes"]))

    def test_an_agent_a_contact_and_an_unresolved_actor_are_refused(self):
        before = self.s.record_bytes()
        for label, actor, cause in (("an agent's own slug", "quill", "agent-executive principal, not a human principal"),
                                    ("a contact", PELL, "a contact, not an authority"),
                                    ("an unresolved actor", "nobody-at-all", "an unresolved actor")):
            rc, answer = self._apply(by=actor)
            refusal = answer.get("refusal") or {}
            self.assertEqual((rc, refusal.get("code"), self.s.record_bytes() == before),
                             (1, "actor-not-a-human-principal", True),
                             f"{label} merged: exit {rc}, status {answer.get('status')}, refusal {refusal.get('code')}")
            self.assertIn(cause, refusal.get("cause", ""), f"{label} was refused without its named cause")

    def test_the_duplicate_is_archived_by_status_and_state(self):
        rc, answer = self._apply()
        fm = self.s.frontmatter(M1_DUP)
        self.assertEqual((rc, fm.get("status"), fm.get("state"), fm.get("merged_into")),
                         (0, "archived", "archived", M1_SURVIVOR),
                         f"the duplicate was not archived by status and state together: exit {rc}, "
                         f"{answer.get('refusal')}, status {fm.get('status')}, state {fm.get('state')}")

    def test_the_survivor_gains_aliases_only_and_nothing_is_copied_or_deleted(self):
        old_dup, old_surv = self.s.frontmatter(M1_DUP), self.s.frontmatter(M1_SURVIVOR)
        bodies = {u: self.s.file_of(u).read_text(encoding="utf-8").split("\n---\n", 1)[1] for u in (M1_DUP, M1_SURVIVOR)}
        names_before = set(self.s.record_bytes())
        interaction = self.s.file_of("fc0700000001").read_bytes()
        rc, answer = self._apply()
        self.assertEqual(rc, 0, answer.get("refusal"))
        expected = dict(old_surv, aliases=old_surv["aliases"] + ["Sabine Okoro", "S. Okoro"])
        self.assertEqual(self.s.frontmatter(M1_SURVIVOR), expected, "the survivor changed more than its aliases")
        self.assertEqual(self.s.frontmatter(M1_DUP),
                         dict(old_dup, status="archived", state="archived", merged_into=M1_SURVIVOR),
                         "the duplicate changed more than its status, state and merged_into")
        for uid, body in bodies.items():
            self.assertEqual(self.s.file_of(uid).read_text(encoding="utf-8").split("\n---\n", 1)[1], body,
                             f"the body of {uid} changed")
        self.assertEqual(set(self.s.record_bytes()), names_before, "a record was created or deleted")
        self.assertEqual(self.s.file_of("fc0700000001").read_bytes(), interaction,
                         "an inbound reference was rewritten")
        self.assertEqual(len(self.s.frontmatter(M1_DUP)["facts"]), 1, "the duplicate's facts were deleted")

    def test_b3_resolves_the_merged_pair_as_one_destination(self):
        people_index, people_resolve, people_answers = _lib("people_index"), _lib("people_resolve"), _lib("people_answers")
        for dup, survivor in ((M1_DUP, M1_SURVIVOR), (M2_DUP, M2_SURVIVOR)):
            rc, answer = self._apply(dup, survivor)
            self.assertEqual(rc, 0, answer.get("refusal"))
        corpus = people_index.load_corpus(self.s.root)
        resolver = people_resolve.Resolver(corpus)
        for query in (M1_DUP, "Sabine Okoro"):
            found = resolver.resolve(query)
            self.assertEqual((found.status, [m.uid for m in found.matches]), ("MATCH", [M1_SURVIVOR]),
                             f"B3 did not resolve {query!r} to the survivor as one destination: {found.status} "
                             f"{[m.uid for m in found.matches]}")
            self.assertIn(M1_DUP, [m["uid"] for m in found.matches[0].merged_from],
                          f"{query!r}: the match carries no merged-from provenance")
        self.assertIn("Sabine Okoro", self.s.frontmatter(M1_SURVIVOR)["aliases"])
        partial = resolver.resolve("Okoro")
        self.assertEqual((partial.status, [m.uid for m in partial.matches]), ("MAYBE", [M1_SURVIVOR]),
                         "a partial form of the old name is not a MAYBE of the survivor")
        namesake = resolver.resolve("Lior Brandvik")
        self.assertEqual((namesake.status, sorted(m.uid for m in namesake.matches)),
                         ("AMBIGUOUS", sorted([M2_SURVIVOR, M2_NAMESAKE])),
                         "an unrelated record sharing the old name did not keep the answer AMBIGUOUS")
        participants = [p.get("party") for p in self.s.frontmatter("fc0700000001")["participants"]]
        self.assertIn(M1_DUP, participants, "the interaction no longer names the uid it was recorded with")
        last = people_answers.last_discussed(corpus, M1_SURVIVOR)
        self.assertTrue(last.get("answered"), last.get("refusal"))
        counted = {s["interaction"] for key in ("direct", "latest", "undated", "copied_on", "closest")
                   for s in last.get(key) or []}
        self.assertNotIn("fc0700000001", counted, "an interaction recorded against the old uid was counted as the "
                                                  "survivor's own encounter")
        labelled = people_answers.last_discussed(people_index.load_corpus(self.s.root, include_archived=True),
                                                 M1_SURVIVOR)
        against = {s["interaction"]: (s.get("recorded_against") or {}).get("uid") for s in labelled.get("direct") or []}
        self.assertEqual(against.get("fc0700000001"), M1_DUP,
                         "with archived records asked for, the old encounter is not labelled as the duplicate's")

    def test_a_second_apply_writes_nothing_and_exits_0(self):
        rc, first = self._apply()
        self.assertEqual(rc, 0, first.get("refusal"))
        stamps = {u: (self.s.file_of(u).read_bytes(), self.s.file_of(u).stat().st_mtime_ns) for u in (M1_DUP, M1_SURVIVOR)}
        rc, again = self._apply()
        self.assertEqual((rc, again.get("status"), again.get("written")), (0, "ALREADY", []),
                         f"the repeated merge did not report 'already merged': exit {rc}, {again.get('status')}, "
                         f"{again.get('refusal')}")
        self.assertIn("already merged", self.s.tool("merge", "--apply", "--by", "wren-ashdown", M1_DUP, M1_SURVIVOR).stdout)
        for uid, (data, mtime) in stamps.items():
            self.assertEqual((self.s.file_of(uid).read_bytes(), self.s.file_of(uid).stat().st_mtime_ns), (data, mtime),
                             f"the repeated merge rewrote {uid}")

    def test_the_pair_reversed_is_refused(self):
        rc, first = self._apply()
        self.assertEqual(rc, 0, first.get("refusal"))
        before = self.s.record_bytes()
        rc, reversed_ = self._apply(M1_SURVIVOR, M1_DUP)
        self.assertEqual((rc, (reversed_.get("refusal") or {}).get("code")), (1, "pair-reversed"),
                         f"the pair reversed was not refused as reversed: exit {rc}, {reversed_.get('refusal')}")
        self.assertEqual(self.s.record_bytes(), before, "the reversed pair wrote something")

    def test_the_principal_pair_is_refused_either_way(self):
        before = self.s.record_bytes()
        for dup, survivor in ((WREN, PRINCIPAL), (PRINCIPAL, WREN)):
            for mode in (("--plan",), ("--apply", "--by", "wren-ashdown")):
                rc, answer = self.s.answer("merge", *mode, dup, survivor)
                self.assertEqual((rc, (answer.get("refusal") or {}).get("code")), (1, "principal-pair"),
                                 f"the principal pair was not refused as the principal pair: {mode[0]} {dup} {survivor}: "
                                 f"{answer.get('refusal')}")
        self.assertEqual(self.s.record_bytes(), before)

    def test_an_archived_record_and_the_survivor_as_the_duplicate_are_refused(self):
        before = self.s.record_bytes()
        for dup, survivor, code in ((ARCHIVED_IN_ERROR, NEAR_NAMESAKE, "record-archived"),
                                    (NEAR_NAMESAKE, ARCHIVED_IN_ERROR, "record-archived"),
                                    (M1_DUP, M1_DUP, "survivor-is-duplicate"),
                                    (M1_DUP, COMPANY_A, "kinds-differ"),
                                    (M1_DUP, STATEMENT_NOTE, "not-a-party")):
            rc, answer = self._apply(dup, survivor)
            self.assertEqual((rc, (answer.get("refusal") or {}).get("code")), (1, code),
                             f"merge {dup} into {survivor} was not refused as {code}: {answer.get('refusal')}")
        self.assertEqual(self.s.record_bytes(), before)

    def test_merge_apply_refreshes_the_edited_rows_through_the_sealed_writer(self):
        """Argus A214's ruling (b): AC4's targeted refresh through the sealed writer, for the duplicate and
        the survivor, after the merge is written."""
        stale = index_rows(self.s.root, [M1_DUP])
        self.assertEqual(stale[("sqlite", M1_DUP)][3], "active", "FIXTURE DID NOT PLANT: the row before the merge")
        rc, answer = self._apply()
        self.assertEqual((rc, answer.get("status")), (0, "MERGED"), answer.get("refusal"))
        rows = index_rows(self.s.root, [M1_DUP, M1_SURVIVOR])
        assert_rows_are_a_targeted_rebuild(self, self.s, [M1_DUP, M1_SURVIVOR], "merged")
        self.assertEqual((rows[("sqlite", M1_DUP)][2], rows[("sqlite", M1_DUP)][3]), ("archived", "archived"))
        self.assertEqual(json.loads(rows[("sqlite", M1_DUP)][4]).get("merged_into"), M1_SURVIVOR)
        self.assertEqual((answer.get("index_refresh") or {}).get("refreshed"), True,
                         f"the merge does not report its refresh: {answer.get('index_refresh')}")
        self.assertEqual(answer["index_refresh"]["uids"], sorted([M1_DUP, M1_SURVIVOR]))

    def test_a_failed_refresh_is_said_plainly_and_the_merge_stands(self):
        """A refresh that fails never undoes the write and never raises past the tool: the answer says the
        records are written, that their rows were not refreshed, and names the repair commands."""
        curation = _lib("curation")

        class Refusing:
            @staticmethod
            def freshen_many(uids, root):
                print("REFUSAL: planted by the test")
                return 1

        with mock.patch.object(curation, "_rebuild_module", lambda root: Refusing):
            code, answer = run_main(self.s.root, "merge", "--apply", "--by", "wren-ashdown", M1_DUP, M1_SURVIVOR)
        refresh = answer.get("index_refresh") or {}
        self.assertEqual((code, answer.get("status"), refresh.get("refreshed")), (0, "MERGED", False),
                         f"a failed refresh was not reported beside a standing merge: {code}, {answer.get('status')}, {refresh}")
        self.assertEqual(self.s.frontmatter(M1_DUP).get("merged_into"), M1_SURVIVOR, "the failed refresh undid the write")
        self.assertIn("written", refresh.get("warning", ""))
        self.assertIn("NOT refreshed", refresh.get("warning", ""))
        self.assertIn(f"python3 vault/tools/tropo-rebuild-index.py --only {M1_DUP}", refresh.get("repair") or [])

    def test_a_sealed_writer_that_raises_is_reported_and_the_merge_stands(self):
        """Talos T114's R3: an ordinary exception from the sealed writer (RuntimeError, OSError) never escapes
        merge --apply; it is reported as refreshed false with the repair commands, and the merge stands."""
        for exc in RAISED:
            saved = self.s.state_bytes()
            try:
                escaped, code, answer = run_main_with_raising_writer(
                    self, self.s, exc, "merge", "--apply", "--by", "wren-ashdown", M1_DUP, M1_SURVIVOR)
                refresh = answer.get("index_refresh") or {}
                self.assertEqual((escaped, code, answer.get("status"), refresh.get("refreshed")), (None, 0, "MERGED", False),
                                 f"a sealed writer that raised {type(exc).__name__} escaped the tool or was not reported: "
                                 f"escaped {escaped!r}, exit {code}, {answer.get('status')}, {refresh}")
                self.assertEqual(self.s.frontmatter(M1_DUP).get("merged_into"), M1_SURVIVOR, "the merge did not stand")
                self.assertIn(type(exc).__name__, refresh.get("warning", ""))
                self.assertIn(f"python3 vault/tools/tropo-rebuild-index.py --only {M1_SURVIVOR}", refresh.get("repair") or [])
            finally:
                self.s.restore_state(saved)

    def test_a_contact_shaped_alias_is_refused_by_the_scan_before_anything_is_written(self):
        """Talos T114's M5: the shared contact scan reads the aliases a merge would carry to the survivor."""
        self.assertIn(CONTACT_ALIAS, self.s.frontmatter(CONTACT_DUP)["aliases"], "FIXTURE DID NOT PLANT: the alias")
        before = self.s.record_bytes()
        for mode in (("--plan",), ("--apply", "--by", "wren-ashdown")):
            rc, answer = self.s.answer("merge", *mode, CONTACT_DUP, CONTACT_SURVIVOR)
            refusal = answer.get("refusal") or {}
            fields = [f.get("field") for f in refusal.get("fields") or []]
            self.assertEqual((rc, refusal.get("code"), fields), (1, "holds-contact-detail", [f"aliases (from {CONTACT_DUP})"]),
                             f"a contact-shaped alias was not refused by the contact scan naming the field ({mode[0]}): "
                             f"exit {rc}, {answer.get('status')}, {refusal.get('code')}, fields {fields}")
            self.assertNotIn("corvin.ashe@", self.s.tool("merge", *mode, CONTACT_DUP, CONTACT_SURVIVOR).stdout,
                             "the refusal printed the address it refused")
        self.assertEqual(self.s.record_bytes(), before, "a refused merge wrote something")

    def test_a_repeat_after_a_carried_alias_was_removed_is_not_already_merged(self):
        """Talos T114's M10: the idempotent re-apply needs the survivor to still hold the duplicate's names
        (AC7). With one carried alias removed by hand, the repeat is refused as record-archived (the duplicate
        is archived, so it is neither merged again nor reported as merged) and writes nothing."""
        rc, first = self._apply()
        self.assertEqual(rc, 0, first.get("refusal"))
        path = self.s.file_of(M1_SURVIVOR)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("\n- S. Okoro\n"), 1, "FIXTURE DID NOT PLANT: the carried alias once")
        path.write_text(text.replace("\n- S. Okoro\n", "\n", 1), encoding="utf-8")
        self.assertNotIn("S. Okoro", self.s.frontmatter(M1_SURVIVOR)["aliases"])
        before = self.s.record_bytes()
        rc, again = self._apply()
        self.assertEqual((rc, again.get("status"), (again.get("refusal") or {}).get("code")),
                         (1, "REFUSED", "record-archived"),
                         f"a repeat whose survivor no longer holds the duplicate's names was reported as already "
                         f"merged or applied: exit {rc}, {again.get('status')}, {again.get('refusal') or again.get('message')}")
        self.assertNotIn("already merged", self.s.tool("merge", "--apply", "--by", "wren-ashdown", M1_DUP, M1_SURVIVOR).stdout)
        self.assertEqual(self.s.record_bytes(), before, "the repeat wrote something")

    def test_the_field_by_value_matrix_at_the_tool_main(self):
        wrong = run_matrix(self, self.s, "merge --apply", MERGE_STATES,
                           lambda actor, pair: ("merge", "--apply", "--by", actor, *pair), _merge_expect)
        self.assertEqual(wrong, [], "the merge matrix differs from the rule at: " + "; ".join(wrong))


# ==== AC8 ===================================================================================================
#: The record states of the confirm matrix: (state, the <record>:<attribute> confirmed from STATEMENT_NOTE).
CONFIRM_STATES = (("live", f"{PELL}:facts[0]"), ("archived", f"{ARCHIVED_IN_ERROR}:facts[0]"),
                  ("already merged", f"{MERGED_DUP}:facts[0]"), ("principal pair", f"{WREN}:facts[0]"))
WORDS = "Pell keeps the Lantern Row archive, and has since “last spring”: no day was given.\nThat is all I know.\n"


def _confirm_expect(kind: str, state: str) -> tuple:
    if kind not in HUMAN_ACTORS:
        return (1, "REFUSED", "actor-not-a-human-principal", False)
    return {"live": (0, "CONFIRMED", None, True), "archived": (1, "REFUSED", "record-archived", False),
            "already merged": (1, "REFUSED", "record-archived", False),
            "principal pair": (0, "CONFIRMED", None, True)}[state]


class ConfirmationIsThePrincipalsBatch(unittest.TestCase):
    """AC8: `statement --by <principal> --text-file <path>` records the words verbatim as a note carrying
    surfaced_by; `confirm --by <actor> --source <note> --attr <record>:<attribute>...` sets the named
    attributes to confirmed with confirmed_by, confirmed_on, confirmed_source and a level_note, and
    refuses an actor that is not a human principal, a surfaced_by that does not name that principal, a
    missing note and a summary basis the note does not cover; a level change is an edit with its note;
    the help says the tool checks the shape of the claim, not its truth."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.s = studio("confirm")
        cls.words = cls.s.base / "words.txt"
        cls.words.write_text(WORDS, encoding="utf-8")

    def setUp(self) -> None:
        saved = self.s.state_bytes()
        self.addCleanup(self.s.restore_state, saved)

    def _confirm(self, by, source, *attrs):
        return self.s.answer("confirm", "--by", by, "--source", source, "--attr", *attrs)

    def _item(self, uid, field="facts", index=0) -> dict:
        return self.s.frontmatter(uid)[field][index]

    def test_a_statement_is_recorded_verbatim_as_a_note_with_surfaced_by(self):
        rc, answer = self.s.answer("statement", "--by", "wren-ashdown", "--text-file", str(self.words),
                                   "--refs", PELL)
        self.assertEqual((rc, answer.get("status")), (0, "RECORDED"), f"the statement was not recorded: {answer.get('refusal')}")
        note = self.s.frontmatter(answer["uid"])
        self.assertEqual((note.get("type"), note.get("surfaced_by"), note.get("extraction_scope"), note.get("refs")),
                         ("note", PRINCIPAL, "private", [PELL]),
                         "the note does not carry surfaced_by naming the principal, private scope and its refs")
        self.assertIn(WORDS.encode("utf-8"), self.s.file_of(answer["uid"]).read_bytes(),
                      "the principal's words are not in the note verbatim")
        self.assertEqual(note.get("captured_by"), "wren-ashdown")
        rc, refused_ = self.s.answer("statement", "--by", "quill", "--text-file", str(self.words))
        self.assertEqual((rc, (refused_.get("refusal") or {}).get("code")), (1, "actor-not-a-human-principal"),
                         "an agent recorded a statement as the principal's words")

    def test_a_principal_with_a_matching_note_confirms(self):
        before = self.s.frontmatter(PELL)
        rc, answer = self._confirm("wren-ashdown", STATEMENT_NOTE, f"{PELL}:facts[0]")
        self.assertEqual((rc, answer.get("status")), (0, "CONFIRMED"), f"the principal could not confirm: {answer.get('refusal')}")
        item, today = self._item(PELL), answer["confirmed_on"]
        self.assertEqual((item["level"], item["confirmed_by"], item["confirmed_on"], item["confirmed_source"]),
                         ("confirmed", PRINCIPAL, today, STATEMENT_NOTE), "the confirmation fields are not written")
        for part in ("facts[0]", STATEMENT_NOTE, today, "unverified", "fc0300000002"):
            self.assertIn(part, item["level_note"], f"the level note does not name {part!r}: {item['level_note']}")
        old = before["facts"][0]
        self.assertEqual({k: item[k] for k in old}, dict(old, level="confirmed"),
                         "the confirmation wrote a field it does not name (the item's own source keeps its citation)")
        self.assertEqual(dict(self.s.frontmatter(PELL), facts=None), dict(before, facts=None),
                         "the confirmation changed something outside the named attribute")
        # end to end: the principal's own person record as the actor, from a note statement mints
        rc, statement = self.s.answer("statement", "--by", WREN, "--text-file", str(self.words), "--refs", OTTOLINE)
        self.assertEqual(rc, 0, statement.get("refusal"))
        rc, answer = self._confirm(WREN, statement["uid"], f"{OTTOLINE}:facts[1]")
        self.assertEqual((rc, self._item(OTTOLINE, "facts", 1)["confirmed_source"]), (0, statement["uid"]),
                         f"a person record linked to the principal could not confirm from its statement: {answer.get('refusal')}")

    def test_an_agent_with_its_own_note_is_refused(self):
        before = self.s.record_bytes()
        rc, answer = self._confirm("quill", "fc0300000004", f"{PELL}:facts[0]")
        refusal = answer.get("refusal") or {}
        self.assertEqual((rc, refusal.get("code"), self.s.record_bytes() == before),
                         (1, "actor-not-a-human-principal", True),
                         f"an agent confirmed its own note: exit {rc}, {answer.get('status')}, {refusal.get('code')}")
        self.assertIn("not a human principal", refusal.get("cause", ""))
        for actor in (PELL, "nobody-at-all"):
            rc, answer = self._confirm(actor, STATEMENT_NOTE, f"{PELL}:facts[0]")
            self.assertEqual((rc, (answer.get("refusal") or {}).get("code")), (1, "actor-not-a-human-principal"),
                             f"{actor} confirmed")

    def test_a_mismatched_surfaced_by_is_refused(self):
        before = self.s.record_bytes()
        for note, surfaced in (("fc0300000005", OTHER_HUMAN), ("fc0300000004", AGENT_PRINCIPAL)):
            rc, answer = self._confirm("wren-ashdown", note, f"{PELL}:facts[0]")
            refusal = answer.get("refusal") or {}
            self.assertEqual((rc, refusal.get("code")), (1, "surfaced-by-mismatch"),
                             f"a note another principal surfaced confirmed ({note}, surfaced by {surfaced}): exit {rc}, "
                             f"{answer.get('status')}, {refusal.get('code')}")
            self.assertIn(surfaced, refusal.get("cause", ""))
        self.assertEqual(self.s.record_bytes(), before)

    def test_a_missing_note_is_refused(self):
        before = self.s.record_bytes()
        for source, code in (("fc03000000ff", "source-missing"), ("fc0300000002", "source-not-surfaced"),
                             (PELL, "source-not-a-note")):
            rc, answer = self._confirm("wren-ashdown", source, f"{PELL}:facts[0]")
            self.assertEqual((rc, (answer.get("refusal") or {}).get("code")), (1, code),
                             f"the source {source} was not refused as {code}: {answer.get('refusal')}")
        self.assertEqual(self.s.record_bytes(), before)

    def test_an_uncovered_summary_is_refused(self):
        before = self.s.record_bytes()
        for attr in ("fc0700000002:level", f"{OTTOLINE}:affiliations[1]"):
            rc, answer = self._confirm("wren-ashdown", STATEMENT_NOTE, attr)
            self.assertEqual((rc, (answer.get("refusal") or {}).get("code")), (1, "summary-not-covered"),
                             f"an uncovered summary was confirmed ({attr}): exit {rc}, {answer.get('refusal')}")
        self.assertEqual(self.s.record_bytes(), before)
        rc, answer = self._confirm("wren-ashdown", "fc0300000006", "fc0700000002:level", f"{OTTOLINE}:affiliations[1]")
        self.assertEqual(rc, 0, f"a note that covers the summary could not confirm it: {answer.get('refusal')}")
        interaction = self.s.frontmatter("fc0700000002")
        self.assertEqual((interaction["level"], interaction["confirmed_source"], interaction["source"]["basis"]),
                         ("confirmed", "fc0300000006", "summary"))
        self.assertEqual(self._item(OTTOLINE, "affiliations", 1)["level"], "confirmed")

    def test_an_overwrite_is_an_edit_with_its_note(self):
        rc, first = self._confirm("wren-ashdown", STATEMENT_NOTE, f"{PELL}:facts[0]")
        self.assertEqual(rc, 0, first.get("refusal"))
        rc, second = self._confirm("wren-ashdown", "fc0300000006", f"{PELL}:facts[0]")
        self.assertEqual(rc, 0, second.get("refusal"))
        facts = self.s.frontmatter(PELL)["facts"]
        self.assertEqual(len(facts), 1, "a level change became a second fact")
        note = facts[0]["level_note"]
        self.assertEqual((facts[0]["confirmed_source"], facts[0]["source"]), ("fc0300000006", "fc0300000002"))
        for part in ("fc0300000006", second["confirmed_on"], "confirmed before", STATEMENT_NOTE):
            self.assertIn(part, note, f"the overwrite did not keep what it replaced: {part!r} not in {note!r}")

    def test_a_record_or_attribute_that_cannot_be_confirmed_is_refused(self):
        before = self.s.record_bytes()
        for attr, code in ((f"{ARCHIVED_IN_ERROR}:facts[0]", "record-archived"), (f"{MERGED_DUP}:facts[0]", "record-archived"),
                           (f"{PELL}:facts[5]", "no-such-attribute"), (f"{PELL}:nonsense", "no-such-attribute"),
                           ("fc0700000001:summary", "no-such-attribute"), (f"{STATEMENT_NOTE}:level", "not-confirmable"),
                           (f"{PRINCIPAL}:facts[0]", "not-confirmable")):
            rc, answer = self._confirm("wren-ashdown", STATEMENT_NOTE, attr)
            self.assertEqual((rc, (answer.get("refusal") or {}).get("code")), (1, code),
                             f"{attr} was not refused as {code}: {answer.get('refusal')}")
        self.assertEqual(self.s.record_bytes(), before)

    def test_the_help_says_it_checks_shape_not_truth(self):
        for args in (("confirm", "--help"), ("--help",)):
            text = " ".join(self.s.tool(*args).stdout.split())
            self.assertIn("checks the shape of", text, f"{' '.join(args)} does not say it checks the shape of a claim")
            self.assertIn("not its truth", text, f"{' '.join(args)} does not say it does not check the truth")

    def test_confirm_refreshes_the_edited_rows_through_the_sealed_writer(self):
        """Argus A214's ruling (b): AC4's targeted refresh through the sealed writer, for every record a
        confirm edits (here an interaction and a person in one batch)."""
        edited = ["fc0700000002", OTTOLINE]
        rc, answer = self._confirm("wren-ashdown", "fc0300000006", "fc0700000002:level", f"{OTTOLINE}:affiliations[1]")
        self.assertEqual((rc, answer.get("status")), (0, "CONFIRMED"), answer.get("refusal"))
        rows = index_rows(self.s.root, edited)
        assert_rows_are_a_targeted_rebuild(self, self.s, edited, "confirmed")
        self.assertEqual(json.loads(rows[("sqlite", "fc0700000002")][4]).get("level"), "confirmed")
        self.assertEqual((answer.get("index_refresh") or {}).get("refreshed"), True,
                         f"the confirmation does not report its refresh: {answer.get('index_refresh')}")
        self.assertEqual(answer["index_refresh"]["uids"], sorted(edited))

    def test_a_sealed_writer_that_raises_is_reported_and_the_confirmation_stands(self):
        """Talos T114's R3, for confirm: an ordinary exception from the sealed writer never escapes; it is
        reported as refreshed false with the repair commands, and the confirmation stands."""
        for exc in RAISED:
            saved = self.s.state_bytes()
            try:
                escaped, code, answer = run_main_with_raising_writer(
                    self, self.s, exc, "confirm", "--by", "wren-ashdown", "--source", STATEMENT_NOTE,
                    "--attr", f"{PELL}:facts[0]")
                refresh = answer.get("index_refresh") or {}
                self.assertEqual((escaped, code, answer.get("status"), refresh.get("refreshed")),
                                 (None, 0, "CONFIRMED", False),
                                 f"a sealed writer that raised {type(exc).__name__} escaped the tool or was not reported: "
                                 f"escaped {escaped!r}, exit {code}, {answer.get('status')}, {refresh}")
                self.assertEqual(self._item(PELL)["level"], "confirmed", "the confirmation did not stand")
                self.assertIn(type(exc).__name__, refresh.get("warning", ""))
                self.assertIn(f"python3 vault/tools/tropo-rebuild-index.py --only {PELL}", refresh.get("repair") or [])
            finally:
                self.s.restore_state(saved)

    def test_statement_refreshes_its_note_after_the_fill(self):
        """Talos T114: the minter freshens the note's row at birth; statement then fills the note and must
        refresh its row again, so the note confirm cites is not stale from its first second."""
        rc, answer = self.s.answer("statement", "--by", "wren-ashdown", "--text-file", str(self.words), "--refs", PELL)
        self.assertEqual((rc, answer.get("status")), (0, "RECORDED"), answer.get("refusal"))
        uid = answer["uid"]
        rows = index_rows(self.s.root, [uid])
        people_index = _lib("people_index")
        module, error = people_index._indexer_module()
        self.assertIsNotNone(module, f"FIXTURE DID NOT PLANT: B3's per-row check cannot load the indexer: {error}")
        # B3's own per-row stale check (a note is not one of the people tool's loaded kinds, so its corpus never
        # names it; its derivation is asked directly), on the row as the tool left it
        reasons = people_index._row_differences(module, self.s.root, uid, self.s.file_of(uid), rows[("sqlite", uid)][4])
        assert_rows_are_a_targeted_rebuild(self, self.s, [uid], "statement's note")
        self.assertEqual(reasons, [], f"B3's per-row check finds the statement's note stale: {reasons}")
        projected = json.loads(rows[("sqlite", uid)][4])
        self.assertEqual((projected.get("surfaced_by"), projected.get("extraction_scope")), (PRINCIPAL, "private"),
                         "the note's row does not hold the fill")
        self.assertEqual((answer.get("index_refresh") or {}).get("refreshed"), True,
                         f"statement does not report its refresh: {answer.get('index_refresh')}")

    def test_a_contact_shaped_value_carried_into_the_level_note_is_refused(self):
        """Talos T114's M7: the shared contact scan reads the level note before it is written; the new note
        carries the item's earlier note (what the confirmation replaces), here holding a phone number."""
        self.assertIn(PHONE, self._item(NOTED)["level_note"], "FIXTURE DID NOT PLANT: the earlier level note")
        before = self.s.record_bytes()
        rc, answer = self._confirm("wren-ashdown", STATEMENT_NOTE, f"{NOTED}:facts[0]")
        refusal = answer.get("refusal") or {}
        fields = [f.get("field") for f in refusal.get("fields") or []]
        self.assertEqual((rc, refusal.get("code"), fields), (1, "holds-contact-detail", ["facts[0].level_note"]),
                         f"a contact-shaped value was written into a level note: exit {rc}, {answer.get('status')}, "
                         f"{refusal.get('code')}, fields {fields}")
        self.assertEqual(self.s.record_bytes(), before, "a refused confirmation wrote something")

    def test_the_field_by_value_matrix_at_the_tool_main(self):
        wrong = run_matrix(self, self.s, "confirm", CONFIRM_STATES,
                           lambda actor, attr: ("confirm", "--by", actor, "--source", STATEMENT_NOTE, "--attr", attr),
                           _confirm_expect)
        self.assertEqual(wrong, [], "the confirm matrix differs from the rule at: " + "; ".join(wrong))


# ==== AC8 with capsules 1.1: what the validator's check 8 says about a real confirm ============================
class ConfirmedItemsDrawNoCheck8Finding(unittest.TestCase):
    """Task f015f64867df's Verification, last line, which could not be run until `confirm` was on main: "a
    `confirm` on a person and on a company in a scratch Studio draws no check-8 warning". Argus A215 ran it by
    hand at B4 curation's gate (confirm_then_check8.py); this is that check as a test. The gesture is the REAL
    one: `tropo-curate.py confirm` writes `confirmed_by`, `confirmed_on`, `confirmed_source` and `level_note`
    and leaves `source` as the original evidence, which carries no `surfaced_by`. Under capsules 1.0 check 8
    reads `source` and warns on exactly that record; under 1.1 it reads `confirmed_source` and says nothing.
    So a pass means the 1.1 reader is wired to the gesture, and the two controls below (check 8 reading `source`
    only, in each library) turn it red. Each test first proves the record is in the state that makes the
    question meaningful, so silence is never the product of a gesture that did not happen."""

    #: (kind, record, list, index): a person fact and a company role, both unverified at the start
    TARGETS = (("person", PELL, "facts", 0), ("company", COMPANY_A, "roles", 0))

    @classmethod
    def setUpClass(cls) -> None:
        cls.s = studio("confirm-check")
        cls.before, cls.confirmed = {}, {}
        for kind, uid, field, index in cls.TARGETS:
            cls.before[kind] = dict(cls.s.frontmatter(uid)[field][index])
            cls.confirmed[kind] = cls.s.answer("confirm", "--by", "wren-ashdown", "--source", STATEMENT_NOTE,
                                               "--attr", f"{uid}:{field}[{index}]")

    def _check_one(self, kind: str):
        """(finding lines naming check 8, the whole output) of the scratch Studio's own tropo-check-one for the
        target record of `kind`, after proving the confirm happened and the checker ran."""
        _kind, uid, field, index = next(t for t in self.TARGETS if t[0] == kind)
        rc, answer = self.confirmed[kind]
        self.assertEqual((rc, answer.get("status")), (0, "CONFIRMED"),
                         f"FIXTURE DID NOT CONFIRM: the {kind} confirm failed: {answer.get('refusal')}")
        after = self.s.frontmatter(uid)[field][index]
        self.assertEqual((after.get("level"), after.get("confirmed_source"), after.get("source")),
                         ("confirmed", STATEMENT_NOTE, self.before[kind].get("source")),
                         f"the {kind} item is not in the state a real confirm leaves: level, the note, and the "
                         "original source kept")
        original = self.s.frontmatter(after["source"])
        self.assertFalse(original.get("surfaced_by"),
                         f"FIXTURE DID NOT PLANT: the original source of the {kind} item carries surfaced_by, "
                         "so a source-only reader would stay silent and this test could not tell")
        proc = self.s.run("vault/tools/tropo-check-one.py", uid, "--vault-path", str(self.s.root))
        output = (proc.stdout + proc.stderr)
        lines = output.splitlines()
        self.assertIn(proc.returncode, (0, 1), f"tropo-check-one itself failed (exit {proc.returncode}): {output[-800:]}")
        self.assertTrue(lines and lines[-1].startswith(f"check-one {uid} ({kind}): "),
                        f"tropo-check-one did not print its verdict line: {output[-800:]}")
        return [ln.strip() for ln in lines if "confirmed-cites-principal" in ln], output

    def test_a_confirmed_person_fact_draws_no_check8_finding(self):
        found, output = self._check_one("person")
        self.assertEqual(found, [], "a confirmed person item drew a confirmed-cites-principal finding from "
                                    f"check-one after a real confirm: {found}")

    def test_a_confirmed_company_role_draws_no_check8_finding(self):
        found, output = self._check_one("company")
        self.assertEqual(found, [], "a confirmed company item drew a confirmed-cites-principal finding from "
                                    f"check-one after a real confirm: {found}")


# ==== AC9 ===================================================================================================
class CardNamesTheWeakLines(unittest.TestCase):
    """AC9: `card <uid>` (read-only, --json, deterministic) prints each attribute with its level, source
    and date; flagged statements as such; the weakest lines named (unverified, summary-basis, uncited,
    undated) in a stated order; the next question for each, one at a time; and no contact detail (the
    shared scan runs before it prints; a card that would hold one is refused naming the field)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.s = studio("curation")
        cls.rc, cls.card = cls.s.answer("card", OTTOLINE)

    def _attributes(self) -> dict:
        self.assertEqual(self.rc, 0, f"the card was not given: {self.card.get('refusal')}")
        return {a["attribute"]: a for a in self.card.get("attributes") or []}

    def test_each_attribute_carries_its_level_source_and_date(self):
        attributes = self._attributes()
        self.assertEqual(list(attributes), list(OTTOLINE_ATTRIBUTES),
                         "the card does not list every attribute, in the card's field order")
        record = self.s.frontmatter(OTTOLINE)
        for name, attr in attributes.items():
            field, index = name[:-1].split("[")
            item = record[field][int(index)]
            date_key = "declared_on" if field == "relationship_owners" else "as_of"
            self.assertEqual((attr["level"], attr["source"], attr["date"]),
                             (item.get("level"), item.get("source"), item.get(date_key)),
                             f"{name}: the level, source and date are not the record's, as written")
        self.assertNotIn("OF-0912", json.dumps(self.card), "an identifier value was printed on the card")
        self.assertEqual([i["key"] for i in self.card["identifiers"]], ["directory_id"])

    def test_every_weakness_kind_is_named_and_strong_lines_are_not(self):
        attributes = self._attributes()
        for name, expected in OTTOLINE_ATTRIBUTES.items():
            self.assertEqual(attributes[name]["weaknesses"], expected,
                             f"the weaknesses of {name} are {attributes[name]['weaknesses']}, not {expected}")
        weakest = [line["attribute"] for line in self.card["weakest"]]
        named = {kind for line in self.card["weakest"] for kind in line["weaknesses"]}
        self.assertEqual(named, {"unverified", "summary-basis", "uncited", "undated"},
                         f"not every weakness kind is named on the card: {sorted(named)}")
        for absent in ("affiliations[0]", "facts[3]", "facts[4]"):
            self.assertNotIn(absent, weakest, f"a line that should not be asked was in the weakest lines: {absent}")
        self.assertEqual(self.card.get("weakness_order"), ["unverified", "summary-basis", "uncited", "undated"])

    def test_flagged_statements_are_shown_as_flagged(self):
        flagged = {item["attribute"]: item["flags"] for item in self.card.get("flagged") or []}
        self.assertEqual(flagged, {"facts[3]": ["contested"], "facts[4]": ["retracted"]},
                         f"the flagged statements are not shown as flagged: {flagged}")
        text = self.s.tool("card", OTTOLINE).stdout
        for phrase in ("flagged contested", "flagged retracted", "The dossier and the thread disagree on the month."):
            self.assertIn(phrase, text, f"the card's text does not show {phrase!r}")

    def test_the_weakest_lines_are_in_the_stated_order(self):
        insertion = [name for name, kinds in OTTOLINE_ATTRIBUTES.items() if kinds and name != "facts[4]"]
        self.assertNotEqual(insertion, OTTOLINE_WEAKEST,
                            "FIXTURE DID NOT PLANT: the record's own order must differ from the stated order")
        got = [line["attribute"] for line in self.card.get("weakest") or []]
        self.assertEqual(got, OTTOLINE_WEAKEST, f"the weak lines are not in the stated order: {got}")
        text = self.s.tool("card", OTTOLINE).stdout
        positions = [text.find(f". {name} ") for name in OTTOLINE_WEAKEST]
        self.assertTrue(all(p >= 0 for p in positions) and positions == sorted(positions),
                        f"the weak lines are not in the stated order in the text: {positions}")

    def test_each_weak_line_has_its_next_question_one_at_a_time(self):
        lines = self.card.get("weakest") or []
        self.assertTrue(lines, "FIXTURE DID NOT PLANT: the card has weak lines")
        cues = {"unverified": "Is this right", "summary-basis": "rests on a summary", "uncited": "Where does",
                "undated": "As of when"}
        for line in lines:
            self.assertIn(cues[line["weaknesses"][0]], line["question"],
                          f"{line['attribute']}: the question does not ask about its first weakness")
            self.assertIn(line["says"], line["question"], f"{line['attribute']}: the question does not name the line")
        self.assertEqual(self.card.get("next_question"), lines[0]["question"],
                         "the next question is not the first weak line's")
        text = self.s.tool("card", OTTOLINE).stdout
        self.assertEqual(text.count("Ask one at a time. Next: "), 1, "the card does not ask one question next")

    def test_a_planted_contact_detail_is_refused_by_field(self):
        for args in (("card", PLANTED), ("--json", "card", PLANTED)):
            proc = self.s.tool(*args)
            self.assertNotIn(PHONE_DIGITS, proc.stdout, f"the planted contact detail was printed ({' '.join(args)})")
            self.assertEqual(proc.returncode, 1, f"the planted contact detail was printed or not refused: exit "
                                                 f"{proc.returncode}: {proc.stdout[-600:]}")
        rc, answer = self.s.answer("card", PLANTED)
        refusal = answer.get("refusal") or {}
        self.assertEqual(refusal.get("code"), "card-holds-contact-detail")
        self.assertIn("facts[0].text", {f["field"] for f in refusal.get("fields") or []},
                      f"the refusal does not name the field: {refusal.get('fields')}")
        self.assertNotIn("weakest", answer, "a refused card still carried its content")

    def test_two_runs_are_byte_identical(self):
        for args in (("card", OTTOLINE), ("--json", "card", OTTOLINE), ("card", COMPANY_A)):
            first, second = self.s.tool(*args), self.s.tool(*args)
            self.assertEqual(first.returncode, 0, first.stdout[-400:])
            self.assertEqual(first.stdout, second.stdout, f"two runs of {' '.join(args)} differ")

    def test_a_company_card_reads_its_roles(self):
        rc, card = self.s.answer("card", COMPANY_A)
        self.assertEqual(rc, 0, card.get("refusal"))
        self.assertEqual([a["attribute"] for a in card["attributes"]], ["roles[0]"])
        self.assertEqual(card["weakest"][0]["weaknesses"], ["unverified"])

    def test_a_record_that_is_not_a_person_or_company_is_refused(self):
        for uid, kind in ((STATEMENT_NOTE, "note"), (PRINCIPAL, "principal"), ("fc03000000ff", "no record")):
            rc, answer = self.s.answer("card", uid)
            self.assertEqual(rc, 1, f"a card was made of {uid}")
            self.assertEqual((answer.get("refusal") or {}).get("code"), "not-a-party")
            self.assertIn(kind, answer["refusal"]["cause"])


# ==== Stage 2: CONVERSION (AC10 and AC11) ===================================================================
#
# THE FIXTURE is a real scratch Studio built from vault/tools/tests/fixtures/extraction/conversion/, a tree laid
# out as Studio paths (vault/files, agents/wren/notes, boards, docs, data, vault/events, vault/lists, and a
# subfolder of vault/files), copied in BEFORE the one index build, then made a git repository with one commit
# (git run with GIT_* scrubbed, HOME at the scratch base, its working directory pinned to the scratch root, and
# identity given per command, so no git config is written anywhere). The one contact detail a refusal test needs
# is planted in a manifest at test time and never stored. The protected carriers of Argus A215's table, their
# mutable siblings and their lookalikes (CARRIER_FILES, below) are written in at build time, before the index build
# and the commit, and are never stored in the fixture folder.
CONVERSION_FIXTURES = TESTS / "fixtures" / "extraction" / "conversion"
CONVERT_TOOL_REL = "vault/tools/tropo-convert-notes.py"
ADA, BRACKWATER, CORIN = "fc0800000001", "fc0800000002", "fc0800000003"   # the three records route 2 converts
INTERACTION, TAMSIN, LOCKED_SPEC, TASK = "fc0800000010", "fc0800000020", "fc0800000030", "fc0800000040"
JOURNAL, STATEMENT, CONV_PRINCIPAL = "fc0800000050", "fc0800000070", "fc0800000080"
ODILE, ODILE_NOTE, SUPERSEDED_NOTE = "fc0800000090", "fc0800000091", "fc0800000092"
OLDS = (ADA, BRACKWATER, CORIN)
#: Every mutable reference to an old uid the fixture plants, by file: route 2 must re-point each one.
MUTABLE_REFERENCES = {
    "vault/files/2026-09-12-corin-and-tamsin-at-the-quay-fc0800000010.md": [CORIN],      # participant party
    "vault/files/call-ada-about-the-survey-fc0800000040.md": [ADA],                    # refs (the third reference)
    "vault/files/archive-2025/old-roster.md": [CORIN, BRACKWATER],                     # a subfolder of vault/files
    "agents/wren/notes/wren-journal-fc0800000050.md": [ADA, ADA, BRACKWATER],          # refs list and two links
    "boards/harbour/weekly.md": [BRACKWATER, ADA],                                     # board prose and a link
    "docs/harbour/deep/overview.md": [CORIN],                                          # a nested docs page
    "data/harbour/crew-map.yaml": [CORIN],                                             # a nested YAML list
}
#: Every retained occurrence the fixture plants (before apply), by file, with the policy's reason.
RETAINED_BEFORE = {
    "vault/files/ada-quillfeather-fc0800000001.md": "identity",
    "agents/wren/notes/brackwater-salvage-fc0800000002.md": "identity",
    "vault/files/corin-vell-fc0800000003.md": "identity",
    "vault/files/harbour-survey-spec-fc0800000030.md": "locked-carrier",
    "vault/files/tamsin-oake-fc0800000020.md": "evidence-reference",
    "vault/files/wren-statement-fc0800000070.md": "evidence-record",
    "vault/events/survey-events.jsonl": "event-stream",
    "vault/lists/fc0800000060.jsonl": "list",
}
#: The three-reference fixture (AC10): one old uid in a locked spec, in an evidence-source field of an otherwise
#: mutable record, and in an ordinary mutable reference.
THREE_REFERENCES = {"locked": "vault/files/harbour-survey-spec-fc0800000030.md",
                    "evidence": "vault/files/tamsin-oake-fc0800000020.md",
                    "mutable": "vault/files/call-ada-about-the-survey-fc0800000040.md"}

# ---- THE PROTECTED CARRIERS, EACH AT ITS REAL HOME (Argus A215's table, evt 3023) -----------------------------
# The B4 conversion gate found the fixture keeping its protected carriers exactly where the policy looked
# (vault/events/, vault/lists/), so every check passed over the only shape the policy knew, while a real conversion
# rewrote append-only logs, run journals and create-only letters kept elsewhere, and rollback then refused. Argus's
# table (protected-carriers-table.md beside his gate evidence) binds each carrier to its producer, its home and its
# name, with no shape rules. Here each of its thirteen rows is planted WHERE A REAL STUDIO KEEPS IT, one old-uid
# mention in each file, as a PAIR: the `protected` files (kept byte for byte; verify reports each retained with the
# row's reason and its text, never missed) and `mutable` files in the same folder tree (re-pointed), with the
# `lookalike` files his table names as staying mutable (a customer's .jsonl, a customer's -runs folder, a transfers/
# folder elsewhere, a copy at another depth, a run folder's mutable state, a boot delivery), re-pointed too.
# NOT_CARRIERS are the surfaces his table names as deliberately not protected; they are re-pointed. All of it is
# written into the scratch Studio at build time, before its one index build and its one commit, as a real Studio
# has them, and none of it is stored in the fixture folder, so the committed tree gains no log-shaped file a
# whole-tree sweep would walk. The fixture's own event stream (vault/events/survey-events.jsonl) stays the control:
# it is retained as an event stream, as before. Rows 1f, 1g and 2b may be struck (Metis): each is its own entry
# here, its own pair test and its own control, so striking one is deleting those three and the row's line in
# route2.PROTECTED_CARRIERS.
#: The reason each class reports, verbatim from the table (plan's preview and verify print it beside the key).
CARRIER_REASONS = {
    "append-only-log": "(c) an append-only log",
    "run-journal": "(c) a run's append-only journal",
    "archived-run": "(c) an archived run, immutable by its capsule",
    "first-recovery-packet": "(c) the first recovery packet, written once",
    "handover-letter": "(c) a create-only handover letter",
    "fold-snapshot": "(c) a memory snapshot sealed by its fold receipt",
    "boot-baseline": "(c) a boot baseline sealed in the lineage",
    "update-apply-record": "(c) the update apply record",
}
PROBE_RUN = "vault/pipeline-runs/dev-pipeline-probe-2026-10-01"           # live: its definition.md says active
LOOP_RUN = "vault/loop-runs/harbour-loop-2026-10-01"                      # no definition.md
ACTIVATION_RUN = "playbook-runs/agent-activation-wren-W1-2026-10-01"      # no definition.md
ARCHIVED_RUN = "vault/pipeline-runs/survey-archive-2026-09-01"            # its vault entry says archived
PREFIXED_RUN = "vault/pipeline-runs/prefixed-archive-2026-08-14"          # archived; its entry names it after the Studio's name
LEGACY_RUN = "vault/pipeline-runs/legacy-archive-2026-05-16"              # its definition.md is itself an archived record
ARCHIVED_ACTIVATION = "playbook-runs/agent-activation-wren-W0-2026-09-01"  # its definition.md is an archived playbook-run
UNPARSEABLE_RUN = "vault/pipeline-runs/half-written-2026-09-02"           # its definition.md cannot be parsed
ARCHIVED_LOOP_RUN = "vault/loop-runs/harbour-loop-archived-2026-09-01"    # its loop-run record says archived: not 2c's
#: The scratch Studio's own name (`entity_name`), which an older run_folder carries in front (here: argo-os/).
SCRATCH_STUDIO_NAME = re.search(r"^entity_name: (.+)$", FIXTURE_IDENTITY, re.MULTILINE).group(1).strip()


def _run_record(uid: str, name: str, state: str, run_folder: str, kind: str = "pipeline-run") -> str:
    """A run's record as the runtime writes it today (9e7003b1.py): a vault entry carrying state and run_folder."""
    return (f"---\nuid: {uid}\ntype: {kind}\ntitle: Run {name}\nname: {name}\nstatus: "
            f"{'complete' if state == 'archived' else 'running'}\nstate: {state}\nowner: fixture\nrun_folder: {run_folder}\n"
            f"schema_version: 2\ncreated: '2026-09-01'\n---\n\n# Run {name}\n\nThe run's record (a fixture). Its "
            f"`state` says whether the run is archived; the word in this sentence must not.\n")


#: The run records 2c reads (governed vault entries; they name no old uid, so they are not part of any pair).
RUN_RECORDS = {
    "vault/files/survey-archive-run-fc08000000d1.md": _run_record("fc08000000d1", "survey-archive", "archived", ARCHIVED_RUN),
    "vault/files/prefixed-archive-run-fc08000000d2.md":
        _run_record("fc08000000d2", "prefixed-archive", "archived", f"{SCRATCH_STUDIO_NAME}/{PREFIXED_RUN}/"),
    "vault/files/dev-pipeline-probe-run-fc08000000d3.md": _run_record("fc08000000d3", "dev-pipeline-probe", "active", PROBE_RUN),
    "vault/files/wren-w1-activation-fc08000000d5.md":       # an archived ACTIVATION record: 2c does not cover it
        _run_record("fc08000000d5", "wren-w1-activation", "archived", ACTIVATION_RUN, kind="activation"),
    "vault/files/harbour-loop-archived-run-fc08000000d6.md":   # an archived LOOP-RUN record: 2c does not cover it
        _run_record("fc08000000d6", "harbour-loop-archived", "archived", ARCHIVED_LOOP_RUN, kind="loop-run"),
}
#: Two more agents whose own lineages hold only X1 (no old uid in them): row 3 reads each agent's own lineage.
OTHER_LINEAGES = {f"agents/{agent}/lineage.jsonl": '{"t": "born", "gen": "X1", "at": "2026-10-01"}\n'
                  for agent in ("ash", "yarrow")}
WREN_CAPSULE = "agents/wren/.tropo-capsule"
#: The protected memory log AC11's append-then-rollback test writes to (row 1b).
MEMORY_LOG = f"{WREN_CAPSULE}/memory/agent-memories.jsonl"
CARRIERS = {
    "1a": {"reason": "append-only-log",      # its `gen` is what row 3 reads: W1 is a generation Wren's lineage holds
           "protected": {"agents/wren/lineage.jsonl":
                         f'{{"t": "born", "gen": "W1", "at": "2026-10-01", "read_at_boot": ["{ADA}"]}}\n'},
           "mutable": {"agents/wren/wren-activation.md": f"# Wren\n\nBefore the survey, read Ada's note {ADA}.\n"},
           "lookalike": {f"{WREN_CAPSULE}/workspace/w1/lineage.jsonl":
                         f'{{"event": "copied for a dry run", "read_at_boot": ["{ADA}"]}}\n',
                         "data/harbour/survey-log.jsonl": f'{{"leg": 3, "surveyed_with": "{ADA}"}}\n'}},
    "1b": {"reason": "append-only-log",
           "protected": {MEMORY_LOG: f'{{"ts": "2026-10-01T09:00:00Z", "text": "the survey starts from {ADA}"}}\n',
                         ".tropo-studio/memory/memories.jsonl":
                         f'{{"ts": "2026-10-01T09:00:00Z", "text": "the crew reads {BRACKWATER} first"}}\n'},
           "mutable": {f"{WREN_CAPSULE}/memory/agent-memory.md": f"- The survey starts from Ada's note {ADA}.\n",
                       ".tropo-studio/memory/memory-current.md": f"- The crew reads {BRACKWATER} first.\n",
                       f"{WREN_CAPSULE}/memory/entries/survey-start.md": f"Ada's note {ADA} starts the survey.\n"},
           "lookalike": {f"{WREN_CAPSULE}/memory/archive/agent-memories.jsonl":
                         f'{{"ts": "2026-09-01T09:00:00Z", "text": "an archived copy names {ADA}"}}\n'}},
    "1c": {"reason": "append-only-log",
           "protected": {f"{WREN_CAPSULE}/memory/folds.jsonl": f'{{"fold": 1, "generation": "W1", "kept": ["{CORIN}"]}}\n'},
           "mutable": {f"{WREN_CAPSULE}/memory/score_and_fold.py": f"# the last fold scored {CORIN} highest\n"},
           "lookalike": {}},
    "1d": {"reason": "append-only-log",
           "protected": {"vault/studio-ops/logs/7f3a9c21d4e5b680.jsonl":
                         f'{{"ts": "2026-10-01T09:00:00Z", "runner": "harbour", "subject": "{BRACKWATER}"}}\n'},
           "mutable": {"vault/studio-ops/roster.json": f'{{"harbour": {{"lead": "{BRACKWATER}"}}}}\n'},
           "lookalike": {"vault/studio-ops/logs/archive/7f3a9c21d4e5b680.jsonl":
                         f'{{"ts": "2026-09-01T09:00:00Z", "runner": "harbour", "subject": "{BRACKWATER}"}}\n',
                         # a folder that only ends `logs` (Metis's m08): a customer's, and one deeper in studio-ops
                         "projects/harbour/logs/field.jsonl": f'{{"day": 2, "logged": "{BRACKWATER}"}}\n',
                         "vault/studio-ops/other/logs/x.jsonl": f'{{"ts": "2026-09-02T09:00:00Z", "subject": "{BRACKWATER}"}}\n'}},
    "1e": {"reason": "append-only-log",
           "protected": {"vault/updates/update-history.jsonl":
                         f'{{"update_id": "tropo-update-v1.90.0", "result": "applied", "reason": "touched {ADA}"}}\n'},
           "mutable": {"vault/updates/updates-manifest.json": f'{{"last_touched": ["{ADA}"]}}\n'},
           "lookalike": {}},
    "1f": {"reason": "append-only-log",
           "protected": {".tropo-studio/reconciler/journal.jsonl":
                         f'{{"ts": "2026-10-01T09:00:00Z", "reconciled": "{BRACKWATER}"}}\n'},
           "mutable": {".tropo-studio/reconciler/.lock": f"reconciling {BRACKWATER} pid 4242\n"},
           "lookalike": {}},
    "1g": {"reason": "append-only-log",
           "protected": {f"{WREN_CAPSULE}/librarian-log.jsonl":
                         f'{{"event": "exchange", "served": ["{CORIN}"]}}\n',
                         f".tropo-studio/cache/orient/{CONV_PRINCIPAL}/librarian-log.jsonl":
                         f'{{"event": "exchange", "served": ["{ADA}"]}}\n'},
           "mutable": {f"{WREN_CAPSULE}/scratch/librarian-notes.md": f"The librarian served {CORIN}.\n"},
           "lookalike": {f"{WREN_CAPSULE}/workspace/w1/librarian-log.jsonl":
                         f'{{"event": "a copy for a review", "served": ["{CORIN}"]}}\n',
                         # deeper than its home under the per-principal cache (Metis's m13)
                         f".tropo-studio/cache/orient/{CONV_PRINCIPAL}/nested/librarian-log.jsonl":
                         f'{{"event": "a nested copy", "served": ["{CORIN}"]}}\n'}},
    "2a": {"reason": "run-journal",
           "protected": {f"{PROBE_RUN}/run.jsonl": f'{{"event": "step.opened", "step": "investigate", "reads": ["{ADA}"]}}\n',
                         f"{PROBE_RUN}/run-002.jsonl": f'{{"event": "step.closed", "step": "verify", "reads": ["{BRACKWATER}"]}}\n',
                         f"{LOOP_RUN}/run.jsonl": f'{{"event": "pass", "reads": ["{CORIN}"]}}\n',
                         f"{ACTIVATION_RUN}/run.jsonl": f'{{"step": "2.4", "reads": "{ADA}"}}\n'},
           "mutable": {f"{PROBE_RUN}/run-index.json": f'{{"segments": ["run.jsonl", "run-002.jsonl"], "about": "{ADA}"}}\n',
                       "playbook-runs/AGENTS.md": f"# Playbook runs\n\nThe example run reads {ADA}.\n"},
           "lookalike": {"field-runs/2026-09/run.jsonl": f'{{"leg": 1, "surveyed_with": "{CORIN}"}}\n',
                         f"{PROBE_RUN}/run-export.jsonl": f'{{"exported": "{BRACKWATER}"}}\n',
                         f"{LOOP_RUN}/run-2.jsonl": f'{{"a hand-named segment": "{CORIN}"}}\n',
                         f"{PROBE_RUN}/artifacts/run.jsonl": f'{{"a copy kept as an artifact": "{ADA}"}}\n',
                         # the writer's first rollover is run-002 (Metis's m15): run-001 and run-1 are no segment of it
                         f"{PROBE_RUN}/run-001.jsonl": f'{{"a hand-named segment": "{ADA}"}}\n',
                         f"{PROBE_RUN}/run-1.jsonl": f'{{"a hand-named segment": "{BRACKWATER}"}}\n'}},
    "2b": {"reason": "run-journal",
           "protected": {f"{PROBE_RUN}/thread.md": f"# Thread\n\n- investigate: read Brackwater's note, {BRACKWATER}.\n",
                         f"{ACTIVATION_RUN}/thread.md": f"# Thread\n\n- step 2.5 read {CORIN}.\n"},
           "mutable": {f"{PROBE_RUN}/context.md": f"# Context\n\nThe subject is {BRACKWATER}.\n"},
           "lookalike": {f"{PROBE_RUN}/artifacts/thread.md": f"# A copy of the thread\n\nIt read {BRACKWATER}.\n"}},
    # 2c, corrected (Argus A215's evt 3042, at Metis's 1815): the run's record is the governed run record, read by the
    # policy from the records scan() already reads. The four ruled pairs: (a) an archived vault entry naming its
    # run_folder: that folder's run.state.json (and every other file in it, the pointer definition.md too) is kept;
    # (b) the same shape, state active: re-pointed; (c) a definition.md that is itself an archived record: it and its
    # neighbours are kept; (d) a pointer definition.md ("See vault entry") whose entry is active: re-pointed. Beside
    # them: a run_folder written after the Studio's own name (dropped: kept), an archived playbook-run definition, an
    # archived ACTIVATION record (not covered: re-pointed), a run with no record, and a definition.md that cannot be
    # parsed (no record: re-pointed).
    "2c": {"reason": "archived-run",
           "protected": {f"{ARCHIVED_RUN}/run.state.json": f'{{"stage": "done", "subject": "{ADA}"}}\n',          # (a)
                         f"{ARCHIVED_RUN}/definition.md": f"See vault entry.\n\nThe survey archive run read {ADA}.\n",
                         f"{ARCHIVED_RUN}/context.md": f"# Context\n\nThe subject was {BRACKWATER}.\n",
                         f"{ARCHIVED_RUN}/artifacts/report.md": f"# Report\n\nClosed on {CORIN}.\n",
                         f"{PREFIXED_RUN}/run.state.json": f'{{"stage": "done", "subject": "{BRACKWATER}"}}\n',
                         f"{LEGACY_RUN}/definition.md":                                                              # (c)
                         f"---\nuid: fc08000000d4\ntype: pipeline-run\nname: legacy-archive\nstatus: complete\n"
                         f"state: archived\n---\n\n# The legacy archive run\n\nIt investigated {ADA}.\n",
                         f"{LEGACY_RUN}/run.state.json": f'{{"stage": "done", "subject": "{CORIN}"}}\n',
                         f"{LEGACY_RUN}/artifacts/notes.md": f"# Notes\n\nIt closed on {BRACKWATER}.\n",
                         f"{ARCHIVED_ACTIVATION}/definition.md":
                         f"---\ntype: playbook-run\nstate: archived\n---\n\n# Wren W0 activation\n\nIt read {CORIN}.\n",
                         f"{ARCHIVED_ACTIVATION}/continuation/recovery-packet.json": f'{{"resume_from": "{CORIN}"}}\n'},
           "mutable": {f"{PROBE_RUN}/definition.md": f"See vault entry.\n\nThe probe run investigates {BRACKWATER}.\n",  # (d)
                       f"{ACTIVATION_RUN}/notes.md": f"# Activation notes\n\nThe W1 activation read {ADA}.\n",
                       f"{LOOP_RUN}/summary.txt": f"harbour loop, pass 1: read {ADA}\n",
                       f"{UNPARSEABLE_RUN}/definition.md":
                       f"---\ntype: pipeline-run\nstate: [archived\n---\n\nHalf written; it names {ADA}.\n",
                       f"{UNPARSEABLE_RUN}/context.md": f"# Context\n\nThe subject is {ADA}.\n"},
           "lookalike": {f"{PROBE_RUN}/run.state.json": f'{{"stage": "investigate", "subject": "{ADA}"}}\n',      # (b)
                         # an archived LOOP run (its capsule does not restate Rule 5; Metis's m10): not covered
                         f"{ARCHIVED_LOOP_RUN}/run.state.json": f'{{"stage": "done", "subject": "{CORIN}"}}\n'}},
    "2d": {"reason": "first-recovery-packet",
           "protected": {f"{ACTIVATION_RUN}/continuation/recovery-packet-first.json":
                         f'{{"first": true, "resume_from": "{ADA}"}}\n'},
           "mutable": {f"{ACTIVATION_RUN}/continuation/recovery-packet.json": f'{{"latest": true, "resume_from": "{ADA}"}}\n',
                       f"{ACTIVATION_RUN}/continuation/packet.json": f'{{"resume_from": "{ADA}"}}\n'},
           "lookalike": {f"{ACTIVATION_RUN}/recovery-packet-first.json": f'{{"a copy outside continuation/": "{ADA}"}}\n'}},
    # Row 3, narrowed at Metis's review: the native slot only, <GEN>.md where Wren's own lineage holds <GEN> (W1, row
    # 1a's `gen`). Every other name in the same folder, a name no generation holds, and transfers/ elsewhere stay mutable.
    "3": {"reason": "handover-letter",
          "protected": {"agents/wren/transfers/W1.md": f"# Wren W1 to W2\n\nStart the harbour survey from {ADA}.\n",
                        # two more agents, each holding only X1 (OTHER_LINEAGES): a letter is read against its own agent
                        "agents/ash/transfers/X1.md": f"# Ash X1 to X2\n\nThe survey started from {ADA}.\n",
                        "agents/yarrow/transfers/X1.md": f"# Yarrow X1 to X2\n\nThe survey started from {CORIN}.\n"},
          "mutable": {"agents/wren/transfers/AGENTS.md": f"# Wren's transfers\n\nThe first letter cites {ADA}.\n",
                      "agents/wren/transfers/README.md": f"# Reading these letters\n\nStart from {ADA}.\n",
                      "agents/wren/transfers/W1.receipts.md": f"# W1 receipts\n\n- read {ADA}\n",
                      "agents/wren/transfers/W1.practice.jsonl": f'{{"practice": "read {ADA} first"}}\n',
                      "agents/wren/transfers/W7.md": f"# A W7 letter no generation of Wren's holds\n\nIt names {ADA}.\n",
                      "agents/wren/notes/handover-notes.md": f"# Handover notes\n\nThe survey starts from {ADA}.\n"},
          "lookalike": {"projects/harbour/transfers/note.md": f"# Transfer note\n\nThe survey moves to {ADA}.\n",
                        "projects/wren/transfers/W1.md": f"# A project named like an agent: its W1\n\nIt names {ADA}.\n",
                        # W1 is Wren's generation, not Ash's or Yarrow's (Metis's m12: one agent's lineage read for all)
                        "agents/ash/transfers/W1.md": f"# Not a letter of Ash's\n\nIt names {ADA}.\n",
                        "agents/yarrow/transfers/W1.md": f"# Not a letter of Yarrow's\n\nIt names {BRACKWATER}.\n",
                        f"{WREN_CAPSULE}/workspace/w1/transfers/W2-draft.md": f"# A draft letter to W2\n\nStart from {ADA}.\n"}},
    "4": {"reason": "fold-snapshot",
          "protected": {f"{WREN_CAPSULE}/memory/history/agent-memory-pre-W1-fold-1.md":
                        f"# Wren's memory before the W1 fold\n\n- The survey starts from Ada's note {ADA}.\n"},
          "mutable": {f"{WREN_CAPSULE}/memory/history/archived-entries.md": f"- Archived: Ada's note {ADA}.\n"},
          "lookalike": {f"{WREN_CAPSULE}/memory/history/agent-memory-pre-W1-fold-1-notes.md":
                        f"Notes on the W1 fold: it kept {ADA}.\n",
                        ".tropo-studio/memory/history/MEMORY.md": f"- The survey starts from Ada's note: {ADA}\n"}},
    "5": {"reason": "boot-baseline",
          "protected": {f"{WREN_CAPSULE}/boot-baselines/W1.json":
                        f'{{"agent": "wren", "generation": "W1", "inventory": {{"assigned_roots": ["{CORIN}"]}}}}\n'},
          "mutable": {f"{WREN_CAPSULE}/scratch/boot-notes.md": f"At boot W1 the inventory named {CORIN}.\n"},
          "lookalike": {f"{WREN_CAPSULE}/boot-delivery/W1.json":
                        f'{{"agent": "wren", "generation": "W1", "delivered": ["{CORIN}"]}}\n'}},
    "6": {"reason": "update-apply-record",
          "protected": {"vault/updates/pending/tropo-update-v1.91.0/manifest.yaml": f"touches:\n  - {ADA}\n",
                        "vault/updates/applied/tropo-update-v1.90.0/verification-report.md":
                        f"# Verified\n\nUser substrate unchanged, among it {ADA}.\n",
                        "vault/updates/failed/tropo-update-v1.89.9/divergence-report.md":
                        f"# Diverged\n\nThe apply stopped at {CORIN}.\n",
                        "vault/updates/receipts/tropo-update-v1.90.0-receipt.md":
                        f"# Receipt\n\n- vault/files/ada-quillfeather-{ADA}.md sha256 0f3c (pre and post)\n"},
          "mutable": {"vault/updates/AGENTS.md": f"# vault/updates/\n\nThe example receipt names {ADA}.\n",
                      "vault/updates/v1.90-validator-baseline-2026-08-21.md": f"# Validator baseline\n\nIt read {ADA}.\n"},
          "lookalike": {}},
}
#: The surfaces Argus's table names as deliberately NOT protected (re-pointed, as AC10 promises).
NOT_CARRIERS = {
    "updates/tropo-update-v9.0.0/files/docs/harbour-guide.md": f"# The harbour guide, as staged\n\nIt cites {ADA}.\n",
    "recycle/agent-deletions/2026-10-01/recycle.log": f"2026-10-01T09:00:00Z a draft recycled; it cited {CORIN}\n",
    "99-recycle/agent-deletions/2026-10-01/recycle.log": f"2026-10-01T09:00:00Z another bin; it cited {CORIN}\n",
}
#: Every carrier file by path, as planted at build time.
CARRIER_FILES = {rel: text for pair in CARRIERS.values() for kind in ("protected", "mutable", "lookalike")
                 for rel, text in pair[kind].items()}
CARRIER_FILES.update(NOT_CARRIERS)
#: Every file that only resembles a carrier, or is named as not one: each must be re-pointed.
LOOKALIKES = {**{rel: text for pair in CARRIERS.values() for rel, text in pair["lookalike"].items()}, **NOT_CARRIERS}
RETAINED_BEFORE.update({rel: pair["reason"] for pair in CARRIERS.values() for rel in pair["protected"]})
MUTABLE_REFERENCES.update({rel: re.findall("|".join(OLDS), text) for rel, text in CARRIER_FILES.items()
                           if rel not in RETAINED_BEFORE})
PLANTED_PHONE = "+44 7700 900456"     # a drama-range number; planted in a manifest at test time, never stored

GOOD_MANIFEST = {
    "batch": {"run": "harbour-1", "executive": "fixture", "scope": "private"},
    "conversions": [
        {"key": "ada", "old": ADA, "type": "person",
         "fields": {"name": "Ada Quillfeather",
                    "facts": [{"text": "Keeps the harbour survey ledger at Saltmere quay.", "level": "unverified",
                               "source": ADA, "as_of": "2026-04"}]},
         "sections": {"Who": "Keeps the harbour survey ledger at Saltmere quay.",
                      "Sources": "- the note this record supersedes, cited by the fact above"},
         "review": "Read from the older note; the spring survey is the only date it gives."},
        {"key": "brackwater", "old": BRACKWATER, "type": "company",
         "fields": {"name": "Brackwater Salvage",
                    "roles": [{"role": "vendor", "level": "unverified", "source": BRACKWATER}]},
         "sections": {"Who": "Hauls wrecks off the Saltmere bar; a vendor of the survey.",
                      "Sources": "- the note this record supersedes, cited by the role above"}},
        {"key": "corin", "old": CORIN, "type": "person",
         "fields": {"name": "Corin Vell", "aliases": ["C. Vell"],
                    "facts": [{"text": "Skippers the survey launch.", "level": "unverified", "source": STATEMENT,
                               "as_of": "2026-09"}],
                    "description": "A typed person record re-minted by route 2 (a typed record is superseded by "
                                   "status and state)."},
         "sections": {"Who": "Skippers the survey launch at Saltmere.", "Sources": "- Wren's statement"}},
    ],
    "cases": [["last", "Corin Vell"], ["last", "Tamsin Oake"]],
}
#: One planted defect per refusal of AC10's plan, each naming its entry and key (the phone is planted at test time).
REFUSED_MANIFEST = {
    "batch": {"run": "harbour-refused", "executive": "fixture"},
    "conversions": [
        {"key": "gone", "old": "fc08000000ff", "type": "person", "fields": {"name": "Nobody Here"}},
        {"key": "twice", "old": SUPERSEDED_NOTE, "type": "person", "fields": {"name": "Tamsin Oake Again"}},
        {"key": "listy", "old": ADA, "type": "list", "fields": {"title": "A list of ledgers"}},
        {"key": "nonesuch", "old": BRACKWATER, "type": "nonesuch", "fields": {"title": "Nothing"}},
        {"key": "stray", "old": CORIN, "type": "person", "fields": {"name": "Corin Vell", "interaction_type": "meeting"}},
        {"key": "phone", "old": JOURNAL, "type": "person",
         "fields": {"name": "Journal Keeper", "facts": [{"text": f"Ring {PLANTED_PHONE} after the tide.",
                                                         "level": "unverified", "source": STATEMENT}]}},
        {"key": "odile", "old": ODILE_NOTE, "type": "person", "fields": {"name": "Odile Brask"}},
    ],
}
REFUSED_EXPECTED = {("gone", "old", "old-missing"), ("twice", "old", "old-superseded"),
                    ("listy", "type", "type-not-mintable"), ("nonesuch", "type", "type-not-mintable"),
                    ("stray", "fields.interaction_type", "field-not-allowed"),
                    ("phone", "facts[0].text", "holds-contact-detail"), ("odile", "fields.name", "collision")}
#: The batch-level ceilings and the authored-field rules.
CEILING_MANIFEST = {
    "batch": {"run": "harbour-ceiling", "executive": "fixture", "scope": "ship", "colour": "blue"},
    "conversions": [
        {"key": "minted", "old": ADA, "type": "person", "fields": {"name": "Ada Quillfeather", "uid": "fc08000000aa"}},
        {"key": "archived", "old": BRACKWATER, "type": "company", "fields": {"name": "Brackwater Salvage",
                                                                             "status": "archived"}},
        {"key": "self", "old": CORIN, "type": "person", "fields": {"name": "Corin Vell", "refs": [ADA]},
         "sections": {"Sources": f"the note {CORIN}"}, "colour": "red"},
    ],
    "parties": [],
}
CEILING_EXPECTED = {("batch", "scope", "scope-above-ceiling"), ("batch", "colour", "unknown-field"),
                    ("manifest", "parties", "unknown-section"), ("minted", "fields.uid", "generated-field"),
                    ("archived", "fields.status", "status-above-ceiling"), ("self", "colour", "unknown-field"),
                    ("self", "fields.refs[0]", "self-reference"), ("self", "sections.Sources", "self-reference")}


def _git_env(base: Path, env: dict) -> dict:
    env = {k: v for k, v in env.items() if not k.startswith("GIT_")}
    env.update(HOME=str(base), GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_DATE="2026-10-09T00:00:00Z",
               GIT_COMMITTER_DATE="2026-10-09T00:00:00Z")
    return env


class ConversionStudio(ScratchStudio):
    """A ScratchStudio holding the conversion fixture tree, indexed once, then a git repository with one commit."""

    def __init__(self, label: str) -> None:
        self._seeded = False
        super().__init__(prefix=f"conversion-{label}-", strict=True)
        for args in (("init", "-q"), ("add", "-A"),
                     ("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c", "commit.gpgsign=false",
                      "commit", "-q", "-m", "the conversion fixture")):
            proc = self.git(*args)
            if proc.returncode != 0:
                raise AssertionError(f"FIXTURE DID NOT PLANT: git {args[0]} failed: {proc.stderr[-400:]}")
        #: every file's stat and hash as built (the byte snapshot each test returns to)
        self.built = self.snapshot()
        self.built_state = self.state_bytes()

    def rebuild_index(self) -> None:
        if not self._seeded:
            self._seeded = True
            for path in sorted(CONVERSION_FIXTURES.rglob("*")):
                if path.is_file():
                    target = self.root / path.relative_to(CONVERSION_FIXTURES)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
            for rel, text in {**CARRIER_FILES, **RUN_RECORDS, **OTHER_LINEAGES}.items():   # as a Studio has them
                target = self.root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
        super().rebuild_index()

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "--no-optional-locks", *args], cwd=self.root, env=_git_env(self.base, self.env()),
                              capture_output=True, text=True, timeout=120)

    def snapshot(self) -> dict:
        """THE STAT-AND-HASH SNAPSHOT: every file under the Studio root, .git included, by relative path, as
        (mode, size, mtime_ns, sha256), and every directory by its mode."""
        out = {}
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root).as_posix()
            stat = path.lstat()
            if path.is_symlink():
                out[rel] = ("link", os.readlink(path))
            elif path.is_file():
                out[rel] = (stat.st_mode, stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
            elif path.is_dir():
                out[rel + "/"] = ("dir", stat.st_mode)
        return out

    def state_bytes(self) -> dict:
        """Every file but .git, by relative path, with its bytes and mtime (what a test puts back)."""
        out = {}
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root).as_posix()
            if rel == ".git" or rel.startswith(".git/") or not path.is_file():
                continue
            out[rel] = (path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_mode)
        return out

    def restore(self) -> None:
        """Back to the bytes, modes and mtimes as built (the git repository is never written by a test)."""
        saved = self.built_state
        built_dirs = {rel for rel in self.built if rel.endswith("/")}
        for path in sorted(self.root.rglob("*"), reverse=True):
            rel = path.relative_to(self.root).as_posix()
            if rel == ".git" or rel.startswith(".git/"):
                continue
            if path.is_file() and rel not in saved:
                path.unlink()
            elif path.is_dir() and rel + "/" not in built_dirs and not any(path.iterdir()):
                path.rmdir()
        for rel in sorted(built_dirs, key=len):
            if not rel.startswith(".git/"):
                (self.root / rel).mkdir(parents=True, exist_ok=True)
        for rel, (data, mtime, mode) in saved.items():
            path = self.root / rel
            if not path.exists() or path.read_bytes() != data:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            os.chmod(path, mode & 0o7777)
            os.utime(path, ns=(mtime, mtime))
        for path in sorted((p for p in self.root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            rel = path.relative_to(self.root).as_posix() + "/"
            if rel not in built_dirs and not rel.startswith(".git/") and not any(path.iterdir()):
                path.rmdir()
        if {k: v[0] for k, v in self.state_bytes().items()} != {k: v[0] for k, v in saved.items()}:
            raise AssertionError(f"{self.root} was not restored byte for byte")
        if set(self.snapshot()) != set(self.built):
            raise AssertionError(f"{self.root} does not hold the files and directories it was built with: "
                                 f"{sorted(set(self.snapshot()) ^ set(self.built))[:6]}")

    def uid_set(self) -> set:
        """THE UID COUNTER: every uid the index holds (both surfaces) and every uid a file under vault/files names."""
        out = set()
        for name in ("00-index.jsonl", "00-archive-index.jsonl"):
            for line in (self.root / "vault" / name).read_text(encoding="utf-8").splitlines():
                if line.strip():
                    out.add(json.loads(line).get("uid"))
        for path in (self.root / "vault" / "files").rglob("*.md"):
            match = re.search(r"([0-9a-f]{12})\.md$", path.name)
            if match:
                out.add(match.group(1))
        return out

    def manifest(self, data: dict, name: str = "manifest.yaml") -> Path:
        path = self.base / name
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        return path

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    def fm(self, rel: str) -> dict:
        return yaml.safe_load(self.read(rel)[4:].split("\n---\n", 1)[0])


def conversion_studio(name: str) -> ConversionStudio:
    if name not in _STUDIOS:
        _STUDIOS[name] = ConversionStudio(name)
    return _STUDIOS[name]


def _changed(before: dict, after: dict) -> list:
    return sorted(rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel))


class _MinterSpy:
    """Records every subprocess this process starts that names the typed minter (a plan must start none).

    It patches `subprocess.Popen` alone: `subprocess.run`, `call` and `check_output` each construct a Popen, so every
    start is recorded exactly once (Talos T115, 10 October 2026: patching `run` as well recorded each start through
    `run` twice, 8 for 4). On entry it proves itself with a probe start that names the minter, which must be recorded
    exactly once and is then forgotten, so a spy that records nothing (or twice) can never pass a zero-start check."""

    def __init__(self):
        self.calls = []
        self._real = subprocess.Popen

    def __enter__(self):
        real_popen = self._real
        spy = self

        class Popen(real_popen):
            def __init__(self, args, *rest, **kwargs):
                if "tropo-mint-id" in " ".join(str(a) for a in (args if isinstance(args, (list, tuple)) else [args])):
                    spy.calls.append(args)
                super().__init__(args, *rest, **kwargs)
        self._patches = [mock.patch.object(subprocess, "Popen", Popen)]
        for patch in self._patches:
            patch.start()
        subprocess.run([sys.executable, "-c", "pass", "tropo-mint-id: the spy's own probe"], check=True)
        if len(self.calls) != 1:
            self.__exit__(None, None, None)
            raise AssertionError(f"FIXTURE DID NOT PLANT: the minter spy did not record its probe start exactly "
                                 f"once: {self.calls}")
        self.calls.clear()
        return self

    def __exit__(self, *exc):
        for patch in self._patches:
            patch.stop()
        return False


class _MintWatch:
    """Records every call, in this process, of route2.mint_one and of the Studio's own typed minter's `prepare_birth`
    (the in-process birth path of task f01575d7f205, which _MinterSpy, watching subprocesses, cannot see). A test that
    uses it to show that nothing was minted also shows, with `self_check`, that it records a mint it sees."""

    def __init__(self, route2, root: Path):
        self.route2, self.root, self.calls = route2, root, []

    def __enter__(self):
        minter, watch = self.route2._minter(self.root), self
        real_mint, real_prepare = self.route2.mint_one, minter.prepare_birth

        def mint_one(*args, **kwargs):
            watch.calls.append("mint_one")
            return real_mint(*args, **kwargs)

        def prepare_birth(*args, **kwargs):
            watch.calls.append("prepare_birth")
            return real_prepare(*args, **kwargs)
        self._patches = [mock.patch.object(self.route2, "mint_one", mint_one),
                         mock.patch.object(minter, "prepare_birth", prepare_birth)]
        for patch in self._patches:
            patch.start()
        return self

    def __exit__(self, *exc):
        for patch in self._patches:
            patch.stop()
        return False

    def self_check(self) -> list:
        """A birth asked for a type no Studio has: the minter's own check refuses it before anything is allocated or
        written, and the watch must have seen both calls."""
        with self:
            try:
                self.route2.mint_one(self.root, {"type": "no-such-type", "entry": "the watch's self-check", "fields": {}},
                                     "fixture")
            except self.route2.ConversionFailure:
                pass
        return list(self.calls)


def _quiet_children(case: unittest.TestCase, s: ScratchStudio) -> None:
    """The tools a test runs in this process start the Studio's minter and index writer as children: their telemetry
    goes to the scratch base (never into the Studio) and they write no bytecode, as ScratchStudio.run's children."""
    patch = mock.patch.dict(os.environ, {"TROPO_TELEMETRY_ROOT": str(s.telemetry), "PYTHONDONTWRITEBYTECODE": "1"})
    patch.start()
    case.addCleanup(patch.stop)


def _edges(root: Path) -> list:
    con = sqlite3.connect(f"file:{root / 'vault' / '00-index.sqlite'}?mode=ro", uri=True)
    try:
        return con.execute("SELECT src_uid, rel, dst_uid FROM edges").fetchall()
    finally:
        con.close()


def _index_paths(root: Path) -> dict:
    out = {}
    for name in ("00-index.jsonl", "00-archive-index.jsonl"):
        for line in (root / "vault" / name).read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                out[row.get("uid")] = row.get("path")
    return out


def _refusal_keys(answer: dict) -> set:
    return {(r.get("entry"), r.get("key"), r.get("code")) for r in (answer.get("refusal") or {}).get("refusals") or []}


# ==== AC10 ===================================================================================================
class Route2ConversionIsGeneralAndChecked(unittest.TestCase):
    """AC10: `plan` takes a manifest of old uid to new type and fields (it selects by manifest, never by a Studio's
    vocabulary) and refuses, writing and minting nothing, an old uid that does not exist or is already superseded,
    a new type that is not a locked human-mintable type, a field the capsule does not allow, a contact detail and a
    collision with an existing record. `apply` mints, supersedes and re-points across every surface with the one
    retained-exception policy `verify` applies; `verify` is the mapping check, by its own traversal."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.s = conversion_studio("ac10")
        cls.route2 = _lib("route2")

    def setUp(self) -> None:
        self.addCleanup(self.s.restore)
        _quiet_children(self, self.s)

    # ---- plan ---------------------------------------------------------------------------------------------------
    def test_a_refused_plan_names_each_entry_and_key_and_spends_nothing(self):
        before, uids = self.s.snapshot(), self.s.uid_set()
        manifest = self.s.manifest(REFUSED_MANIFEST)
        watch = _MintWatch(self.route2, self.s.root)
        with _MinterSpy() as spy, watch:
            answer = self.route2.plan(self.s.root, manifest)
        self.assertEqual((answer.get("status"), (answer.get("refusal") or {}).get("code")), ("REFUSED", "manifest-refused"),
                         f"the planted defects were not refused: {answer.get('status')}")
        got = _refusal_keys(answer)
        self.assertEqual(got, REFUSED_EXPECTED, f"the refusals are not one per planted defect, by entry and key: "
                                                f"missing {sorted(REFUSED_EXPECTED - got)}, extra {sorted(got - REFUSED_EXPECTED)}")
        self.assertNotIn(PLANTED_PHONE.split()[-1], json.dumps(answer), "the refusal printed the planted contact detail")
        self.assertEqual(sorted(self.s.uid_set() - uids), [], "a refused plan spent a uid: the uid counter moved")
        self.assertEqual(_changed(before, self.s.snapshot()), [], "a refused plan spent a uid or wrote a byte")
        self.assertEqual(spy.calls, [], f"planning started the typed minter: {spy.calls}")
        self.assertEqual(watch.calls, [], f"planning called the typed minter in process: {watch.calls}")
        self.assertEqual(_MintWatch(self.route2, self.s.root).self_check(), ["mint_one", "prepare_birth"],
                         "the in-process mint watch did not record a mint it saw, so its silence proves nothing")
        self.assertEqual(_changed(before, self.s.snapshot()), [], "the mint watch's self-check wrote a byte")

    def test_a_valid_plan_says_what_apply_will_do_and_spends_nothing(self):
        before, uids = self.s.snapshot(), self.s.uid_set()
        with _MinterSpy() as spy:
            answer = self.route2.plan(self.s.root, self.s.manifest(GOOD_MANIFEST))
        self.assertEqual(answer.get("status"), "PLAN", f"the good manifest was refused: {answer.get('refusal')}")
        actions = {a["old"]: a for a in answer["entries"]}
        self.assertEqual(sorted(actions), sorted(OLDS))
        self.assertEqual((actions[CORIN]["type"], actions[CORIN]["supersede"]), ("person", ["status", "state", "superseded_by"]),
                         "a typed record is not planned to be superseded by status and state")
        self.assertEqual(actions[ADA]["supersede"], ["state", "superseded_by"], "a note is not superseded by state alone")
        self.assertEqual(actions[BRACKWATER]["old_path"], "agents/wren/notes/brackwater-salvage-fc0800000002.md",
                         "the old note in a subfolder was not found at its path")
        self.assertEqual((answer.get("minted"), answer.get("written")), ([], []))
        self.assertEqual(spy.calls, [], f"planning started the typed minter: {spy.calls}")
        self.assertEqual(self.s.uid_set(), uids, "a plan spent a uid")
        self.assertEqual(_changed(before, self.s.snapshot()), [], "a plan wrote a byte")

    def test_an_old_uid_another_record_already_supersedes_is_refused_naming_that_record(self):
        """Talos T114's V2: the index route of the old-superseded refusal (a record that says `supersedes: <old>`,
        read from the index's edges), while the old record itself is still current."""
        uid = "fc08000000b1"
        (self.s.root / "vault/files" / f"an-earlier-ledger-keeper-{uid}.md").write_text(
            f"---\nuid: {uid}\ntype: note\ntitle: An earlier record of the ledger keeper\ncaptured_by: fixture\n"
            f"supersedes: {ADA}\nstate: active\nextraction_scope: ship\ncreated: '2026-10-09'\nmodified: '2026-10-09'\n"
            f"schema_version: 2\ngoverned_by: 8dd772a0\n---\n\nPlanted by the test.\n", encoding="utf-8")
        proc = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", uid, "--vault-path", ".")
        self.assertEqual(proc.returncode, 0, f"FIXTURE DID NOT PLANT: the superseding record's row: {proc.stdout[-400:]}")
        self.assertIn(uid, _index_paths(self.s.root), "FIXTURE DID NOT PLANT: the superseding record is indexed")
        self.assertEqual(self.s.fm("vault/files/ada-quillfeather-fc0800000001.md").get("state"), "active",
                         "FIXTURE DID NOT PLANT: the old record itself must still be current")
        before, uids = self.s.snapshot(), self.s.uid_set()
        answer = self.route2.plan(self.s.root, self.s.manifest(GOOD_MANIFEST))
        refusals = (answer.get("refusal") or {}).get("refusals") or []
        self.assertEqual([(r["entry"], r["key"], r["code"]) for r in refusals], [("ada", "old", "old-superseded")],
                         f"an old uid another record already supersedes was not refused as old-superseded: {refusals}")
        self.assertIn(uid, refusals[0]["cause"], "the refusal does not name the record that already supersedes it")
        self.assertEqual(sorted(self.s.uid_set() - uids), [], "the refused plan spent a uid")
        self.assertEqual(_changed(before, self.s.snapshot()), [], "the refused plan wrote a byte")
        self.s.restore()
        clean = self.route2.plan(self.s.root, self.s.manifest(GOOD_MANIFEST))
        self.assertEqual(clean.get("status"), "PLAN", f"without that record the same plan does not plan clean: "
                                                      f"{clean.get('refusal')}")

    def test_the_ceilings_and_the_authored_field_rules_are_refused_by_entry(self):
        before = self.s.snapshot()
        answer = self.route2.plan(self.s.root, self.s.manifest(CEILING_MANIFEST))
        got = _refusal_keys(answer)
        self.assertEqual(got, CEILING_EXPECTED, f"the ceilings were not refused by entry and key: missing "
                                                f"{sorted(CEILING_EXPECTED - got)}, extra {sorted(got - CEILING_EXPECTED)}")
        self.assertEqual(_changed(before, self.s.snapshot()), [], "a refused plan wrote a byte")

    def test_selection_is_by_manifest_never_by_a_studios_vocabulary(self):
        """No B4 source reads a pilot's selection vocabulary, and a note carrying all of it is not converted unless
        the manifest names it."""
        scanned = 0
        for rel in ("lib/route2.py", "lib/parties_draft.py", "tropo-convert-notes.py"):
            path = TOOLS / rel
            if not path.exists():
                continue
            scanned += 1
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docstrings = _docstring_ids(tree)
            code_strings = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                            and isinstance(node.value, str) and id(node) not in docstrings]
            names = [node.id for node in ast.walk(tree) if isinstance(node, ast.Name)] + \
                    [node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)]
            for word in ("erm_kind", "subtype", "is_self", "captured_by", "*A pilot", "Sources:"):
                hits = [s for s in code_strings if word in s] + [n for n in names if n == word]
                self.assertEqual(hits, [], f"{rel} reads the selection vocabulary {word!r}: {hits[:2]}")
        self.assertGreaterEqual(scanned, 2, "FIXTURE DID NOT PLANT: the conversion sources to scan")
        vocabulary = self.s.root / "vault" / "files" / "pilot-shaped-fc08000000a1.md"
        vocabulary.write_text("---\nuid: fc08000000a1\ntype: note\ntitle: Pilot shaped\nerm_kind: party\nsubtype: person\n"
                              "is_self: true\ncaptured_by: fixture\nstate: active\n---\n\nSources: none\n", encoding="utf-8")
        answer = self.route2.plan(self.s.root, self.s.manifest(GOOD_MANIFEST))
        self.assertEqual(sorted(a["old"] for a in answer.get("entries") or []), sorted(OLDS),
                         "the plan selected a record the manifest does not name")

    def test_the_tool_says_what_each_command_does_not_do(self):
        """tropo-convert-notes.py's help, overall and per command, says what each command does not do (AC13's
        rule, applied to conversion), and the tool plans through its own main."""
        cues = {"plan": ("does NOT write", "does NOT mint"), "apply": ("does NOT change a type", "does NOT confirm"),
                "verify": ("does NOT write",), "rollback": ("does NOT undo",)}
        overall = " ".join(self.s.run("-B", CONVERT_TOOL_REL, "--help").stdout.split())
        self.assertIn("WHAT EACH COMMAND DOES NOT DO", overall, "the tool's help does not say what its commands do not do")
        for command, phrases in cues.items():
            text = " ".join(self.s.run("-B", CONVERT_TOOL_REL, command, "--help").stdout.split())
            for phrase in phrases:
                self.assertIn(phrase, text, f"`{command} --help` does not say {phrase!r}")
        code, answer = run_convert_main(self.s.root, "plan", str(self.s.manifest(GOOD_MANIFEST)))
        self.assertEqual((code, answer.get("status"), answer.get("exit_code")), (0, "PLAN", 0),
                         f"the tool's main does not plan: {answer.get('refusal')}")
        text = self.s.run("-B", CONVERT_TOOL_REL, "plan", str(self.s.manifest(REFUSED_MANIFEST)))
        self.assertEqual(text.returncode, 1, "a refused plan does not exit 1")
        self.assertIn("gone old: old-missing", text.stdout, "the text rendering does not name the entry and key")

    # ---- apply, re-point and verify -------------------------------------------------------------------------
    def _applied(self) -> dict:
        """The good manifest applied (each test starts from the built bytes, restored after it)."""
        answer = self.route2.apply(self.s.root, self.s.manifest(GOOD_MANIFEST))
        refusal = answer.get("refusal") or {}
        self.assertEqual(answer.get("status"), "APPLIED",
                         f"apply did not convert the good manifest: {refusal.get('code')}: {refusal.get('cause')}")
        return answer

    def test_apply_repoints_every_surface_and_verify_holds(self):
        before = {rel: self.s.read(rel) for rel in MUTABLE_REFERENCES}
        for rel, olds in MUTABLE_REFERENCES.items():
            self.assertEqual(sorted(re.findall("|".join(OLDS), before[rel])), sorted(olds),
                             f"FIXTURE DID NOT PLANT: the references in {rel}")
        answer = self._applied()
        mapping = {m["old"]: m["new"] for m in answer["mapping"]}
        self.assertEqual(sorted(mapping), sorted(OLDS))
        for rel, olds in MUTABLE_REFERENCES.items():
            text = self.s.read(rel)
            left = re.findall("|".join(OLDS), text)
            self.assertEqual(left, [], f"apply left an old uid in {rel}: {left}")
            for old in set(olds):
                self.assertGreaterEqual(text.count(mapping[old]), olds.count(old),
                                        f"{rel} does not name the new record of {old} where it named the old one")
        self.assertEqual(sorted(answer["repointed"]), sorted(MUTABLE_REFERENCES), "apply re-pointed other files than those planted")
        verified = self.route2.verify(self.s.root, "harbour-1")
        self.assertEqual((verified.get("status"), self.route2.exit_for(verified)), ("VERIFIED", 0),
                         f"verify does not hold after apply: missed {verified.get('missed')}, problems "
                         f"{verified.get('problems')}, edges {verified.get('edges_missed')}")
        self.assertEqual((verified["missed"], verified["edges_missed"], verified["dangling"]["findings"]), ([], [], []),
                         "verify reports a leftover old uid or a dangling reference")
        self.assertTrue(verified["dangling"]["ran"], f"the second reading did not run: {verified['dangling']}")
        links = self.s.read("boards/harbour/weekly.md")
        new_ada = next(m for m in answer["mapping"] if m["old"] == ADA)
        self.assertIn(f"(../../{new_ada['new_path']})", links, "a link to the old note does not link to the new record")

    def test_the_mapping_holds_and_a_typed_record_is_superseded_by_status_and_state(self):
        answer = self._applied()
        for item in answer["mapping"]:
            new, old = self.s.fm(item["new_path"]), self.s.fm(item["old_path"])
            self.assertEqual((new.get("uid"), new.get("type"), new.get("supersedes"), new.get("extraction_scope")),
                             (item["new"], item["type"], item["old"], "private"),
                             f"{item['new']} is not a private {item['type']} that supersedes {item['old']}")
            self.assertEqual((old.get("state"), old.get("superseded_by")), ("archived", item["new"]),
                             f"{item['old']} is not archived with superseded_by {item['new']}")
            self.assertEqual(new.get("name"), old.get("name") or old.get("title"), "the subject's name changed")
        corin = self.s.fm("vault/files/corin-vell-fc0800000003.md")
        self.assertEqual((corin.get("status"), corin.get("state")), ("archived", "archived"),
                         "the typed record superseded does not carry status and state together")
        ada = self.s.fm("vault/files/ada-quillfeather-fc0800000001.md")
        self.assertEqual((ada.get("state"), "status" in ada), ("archived", False), "the note was not superseded by state alone")

    def test_board_prose_and_a_nested_reference_that_no_index_edge_names_are_repointed(self):
        sources = {row[0] for row in _edges(self.s.root)}
        paths = _index_paths(self.s.root)
        named = sorted(paths.get(uid) for uid in sources if paths.get(uid))
        for rel in ("boards/harbour/weekly.md", "data/harbour/crew-map.yaml", "vault/files/archive-2025/old-roster.md",
                    "docs/harbour/deep/overview.md"):
            self.assertNotIn(rel, named, f"FIXTURE DID NOT PLANT: an index edge names {rel}")
        retained_before = {rel: self.s.read(rel) for rel in RETAINED_BEFORE}
        self._applied()
        for rel in ("boards/harbour/weekly.md", "data/harbour/crew-map.yaml"):
            self.assertEqual(re.findall("|".join(OLDS), self.s.read(rel)), [], f"{rel} was not re-pointed")
        for rel, text in retained_before.items():
            if RETAINED_BEFORE[rel] not in ("identity",):
                self.assertEqual(self.s.read(rel), text, f"a retained carrier changed: {rel} ({RETAINED_BEFORE[rel]})")

    def test_the_three_reference_fixture(self):
        """One old uid (the Ada note) in a locked spec, in an evidence-source field of an otherwise mutable record and
        in an ordinary mutable reference: the first two stay byte-identical and are reported retained without failing
        verify; the third is re-pointed, and fails verify when it is left."""
        before = {kind: (self.s.root / rel).read_bytes() for kind, rel in THREE_REFERENCES.items()}
        for kind, rel in THREE_REFERENCES.items():
            self.assertIn(ADA, before[kind].decode("utf-8"), f"FIXTURE DID NOT PLANT: the {kind} reference")
        self._applied()
        self.assertEqual((self.s.root / THREE_REFERENCES["locked"]).read_bytes(), before["locked"],
                         "the locked spec changed")
        self.assertEqual((self.s.root / THREE_REFERENCES["evidence"]).read_bytes(), before["evidence"],
                         "the evidence record changed: an evidence-source field was re-pointed")
        self.assertNotIn(ADA, self.s.read(THREE_REFERENCES["mutable"]), "the ordinary reference was not re-pointed")
        verified = self.route2.verify(self.s.root, "harbour-1")
        reasons = {(o["path"], o["reason"]) for o in verified["retained"] if o["uid"] == ADA}
        self.assertIn((THREE_REFERENCES["locked"], "locked-carrier"), reasons, "the locked spec is not reported retained")
        self.assertIn((THREE_REFERENCES["evidence"], "evidence-reference"), reasons,
                      "the evidence-source field is not reported retained")
        self.assertEqual(verified["status"], "VERIFIED", "the retained references failed verify")
        task = self.s.root / THREE_REFERENCES["mutable"]
        task.write_text(task.read_text(encoding="utf-8").replace("refs:\n- ", f"refs:\n- {ADA}\n- ", 1), encoding="utf-8")
        missed = self.route2.verify(self.s.root, "harbour-1")
        self.assertEqual((missed["status"], self.route2.exit_for(missed)), ("FAILED", 1),
                         "an ordinary reference left on the old uid passed verify")
        self.assertIn((THREE_REFERENCES["mutable"], 9, ADA), {(o["path"], o["line"], o["uid"]) for o in missed["missed"]},
                      f"verify does not name the file and line of the reference left: {missed['missed']}")

    def test_verify_reports_by_its_own_traversal_what_the_dangling_check_cannot_see(self):
        """An old uid left in a board's prose and in a nested file still resolves (to the archived original), so the
        generic dangling check passes it; the traversal reports both, and verify exits 1."""
        self._applied()
        board, nested = self.s.root / "boards/harbour/weekly.md", self.s.root / "data/harbour/crew-map.yaml"
        board.write_text(board.read_text(encoding="utf-8") + f"\nStill on the old note: {BRACKWATER}.\n", encoding="utf-8")
        nested.write_text(nested.read_text(encoding="utf-8") + f"    - party: {CORIN}\n      role: cook\n", encoding="utf-8")
        verified = self.route2.verify(self.s.root, "harbour-1")
        self.assertEqual(verified["dangling"]["findings"], [],
                         "FIXTURE DID NOT PLANT: the dangling check should not see a reference that still resolves")
        self.assertEqual((verified["status"], self.route2.exit_for(verified)), ("FAILED", 1),
                         "verify passed with an old uid left in a board's prose and a nested file")
        missed = {(o["path"], o["uid"]) for o in verified["missed"]}
        self.assertEqual(missed, {("boards/harbour/weekly.md", BRACKWATER), ("data/harbour/crew-map.yaml", CORIN)},
                         f"the traversal does not report both leftovers by file: {verified['missed']}")

    def test_a_statement_with_surfaced_by_keeps_its_body_while_the_same_text_elsewhere_is_repointed(self):
        """Talos T114's V12: a note carrying `surfaced_by` that no provenance field cites names a converted uid in its
        BODY: it is an evidence record, kept byte for byte and reported retained; an ordinary note with the same
        text is re-pointed."""
        text = f"Corin ({CORIN}) asked for the launch keys on the thirteenth.\n"
        surfaced, plain = "vault/files/wren-on-the-launch-keys-fc08000000c1.md", "vault/files/launch-keys-fc08000000c2.md"
        for rel, uid, extra in ((surfaced, "fc08000000c1", f"surfaced_by: {CONV_PRINCIPAL}\n"),
                                (plain, "fc08000000c2", "")):
            (self.s.root / rel).write_text(
                f"---\nuid: {uid}\ntype: note\ntitle: The launch keys\ncaptured_by: fixture\n{extra}state: active\n"
                f"extraction_scope: ship\ncreated: '2026-10-09'\nmodified: '2026-10-09'\nschema_version: 2\n"
                f"governed_by: 8dd772a0\n---\n\n{text}", encoding="utf-8")
        citing = [rel for rel, (data, _m, _x) in self.s.built_state.items() if b"fc08000000c1" in data]
        self.assertEqual(citing, [], "FIXTURE DID NOT PLANT: nothing may cite the statement (no provenance field)")
        kept = (self.s.root / surfaced).read_bytes()
        answer = self._applied()
        new_corin = next(m["new"] for m in answer["mapping"] if m["old"] == CORIN)
        self.assertEqual((self.s.root / surfaced).read_bytes(), kept,
                         "the statement carrying surfaced_by was re-pointed: an evidence record's content changed")
        self.assertEqual((CORIN in self.s.read(plain), new_corin in self.s.read(plain)), (False, True),
                         "the ordinary note with the same text was not re-pointed")
        verified = self.route2.verify(self.s.root, "harbour-1")
        reasons = {o["reason"] for o in verified["retained"] if o["path"] == surfaced}
        self.assertEqual(reasons, {"evidence-record"}, f"the statement is not reported retained as an evidence record: "
                                                       f"{reasons}")
        self.assertEqual(verified["status"], "VERIFIED", "the retained statement failed verify")

    def test_retained_exceptions_are_reported_as_retained_never_as_missed(self):
        answer = self._applied()
        verified = self.route2.verify(self.s.root, "harbour-1")
        reasons = {}
        for occ in verified["retained"]:
            reasons.setdefault(occ["path"], set()).add(occ["reason"])
        for rel, reason in RETAINED_BEFORE.items():
            self.assertIn(reason, reasons.get(rel, set()), f"{rel} is not reported retained as {reason}: {reasons.get(rel)}")
        for item in answer["mapping"]:
            self.assertIn("identity", reasons.get(item["new_path"], set()), f"{item['new_path']}'s supersedes line is not retained")
        self.assertIn("run-record", reasons.get(".tropo-studio/conversion-runs/harbour-1/receipt.json", set()),
                      "the receipt is not reported retained")
        self.assertEqual(verified["missed"], [], "a retained exception was reported as missed")

    def test_repoint_and_verify_share_one_policy_and_agree(self):
        """The one retained-exception policy: re-point (as a dry run) and verify, over the same Studio, retain the
        same occurrences for the same reasons."""
        answer = self._applied()
        mapping = {m["old"]: m["new"] for m in answer["mapping"]}
        dry = self.route2.repoint(self.s.root, mapping, {m["old"]: m["old_path"] for m in answer["mapping"]},
                                  {m["old"]: m["new_path"] for m in answer["mapping"]}, write=None)
        self.assertEqual(dry["changed"], {}, "a dry re-point after apply still finds references to rewrite")
        mutation = {(o["path"], o["line"], o["uid"], o["reason"]) for o in dry["retained"]}
        verified = self.route2.verify(self.s.root, "harbour-1")
        verification = {(o["path"], o["line"], o["uid"], o["reason"]) for o in verified["retained"] if o["where"] != "filename"}
        self.assertGreaterEqual(len({r for *_x, r in mutation}), 7, "FIXTURE DID NOT PLANT: every retained class")
        self.assertEqual(mutation, verification, f"re-point and verify retain different sets: only re-point "
                                                 f"{sorted(mutation - verification)[:4]}, only verify {sorted(verification - mutation)[:4]}")

    def test_the_index_edges_moved_with_the_files(self):
        answer = self._applied()
        mapping = {m["old"]: m["new"] for m in answer["mapping"]}
        paths = _index_paths(self.s.root)
        to_old = [(src, rel, dst, paths.get(src)) for src, rel, dst in _edges(self.s.root) if dst in mapping]
        mutable_sources = {"vault/files/2026-09-12-corin-and-tamsin-at-the-quay-fc0800000010.md",
                           "vault/files/call-ada-about-the-survey-fc0800000040.md",
                           "agents/wren/notes/wren-journal-fc0800000050.md"}
        self.assertEqual([e for e in to_old if e[3] in mutable_sources], [], "an index edge from a re-pointed record "
                                                                              "still names an old uid")
        from_journal = {(rel, dst) for src, rel, dst in _edges(self.s.root) if paths.get(src) in mutable_sources}
        self.assertIn(("refs", mapping[ADA]), from_journal, "the journal's refs edge does not name the new record")

    def test_the_people_tool_answers_the_same_questions_before_and_after(self):
        answer = self._applied()
        receipt = json.loads(self.s.read(".tropo-studio/conversion-runs/harbour-1/receipt.json"))
        asked = {(c["question"], c["name"]) for c in receipt["cases_before"]}
        self.assertTrue({("check", "Corin Vell"), ("check", "Tamsin Oake"), ("check", "Odile Brask"),
                         ("last", "Corin Vell"), ("last", "Tamsin Oake")} <= asked, f"the cases asked: {sorted(asked)}")
        corin = next(c for c in receipt["cases_before"] if c["question"] == "check" and c["name"] == "Corin Vell")
        self.assertEqual([m["uid"] for m in corin["answer"]["matches"]], [CORIN], "FIXTURE DID NOT PLANT: Corin before")
        verified = self.route2.verify(self.s.root, "harbour-1")
        self.assertEqual((verified["cases"]["compared"], verified["cases"]["differ"]), (len(asked), []),
                         "the people tool's answers differ before and after")
        new_corin = next(m["new"] for m in answer["mapping"] if m["old"] == CORIN)
        after = self.route2.people_answer(self.s.root, "check", "Corin Vell")
        self.assertEqual([m["uid"] for m in after["matches"]], [new_corin], "the people tool does not find the new record")

    # ---- the protected carriers, each at its real home, each as a pair (Argus A215's table, evt 3023) ----------
    def _repointed(self, rel: str, planted: str, mapping: dict) -> bool:
        """Whether a file that named old uids now names none of them and names each one's new record."""
        now, olds = self.s.read(rel), re.findall("|".join(OLDS), planted)
        return olds != [] and re.findall("|".join(OLDS), now) == [] and all(mapping[o] in now for o in olds)

    def _carrier_pair(self, row: str) -> None:
        """One row of the table as a pair after apply: every protected file kept byte for byte and reported by
        verify as retained with the row's reason and the table's text for it (never missed); every mutable file and
        lookalike of the same folder tree re-pointed."""
        pair = CARRIERS[row]
        siblings = {**pair["mutable"], **pair["lookalike"]}
        for rel in list(pair["protected"]) + list(siblings):
            self.assertTrue(re.findall("|".join(OLDS), self.s.read(rel)), f"FIXTURE DID NOT PLANT: an old uid in {rel}")
        kept = {rel: (self.s.root / rel).read_bytes() for rel in pair["protected"]}
        answer = self._applied()
        mapping = {m["old"]: m["new"] for m in answer["mapping"]}
        for rel, data in kept.items():
            self.assertEqual((self.s.root / rel).read_bytes(), data, f"row {row}: a protected carrier was rewritten: {rel}")
        for rel, planted in siblings.items():
            self.assertTrue(self._repointed(rel, planted, mapping),
                            f"row {row}: a mutable file beside the carrier was not re-pointed: {rel}")
        verified = self.route2.verify(self.s.root, "harbour-1")
        reported = {(o["path"], o["reason"], o.get("reason_text")) for o in verified["retained"] if o["path"] in kept}
        self.assertEqual(reported, {(rel, pair["reason"], CARRIER_REASONS[pair["reason"]]) for rel in kept},
                         f"row {row}: verify does not report each protected file retained with its reason and its text")
        self.assertEqual([o for o in verified["missed"] if o["path"] in kept or o["path"] in siblings], [],
                         f"row {row}: verify reports a carrier or a file beside it as missed")
        self.assertEqual(verified["status"], "VERIFIED", f"row {row}: verify does not hold: {verified['missed'][:3]}")

    def test_carrier_1a_an_agents_lineage(self):
        self._carrier_pair("1a")

    def test_carrier_1b_a_memory_log_at_either_scope(self):
        self._carrier_pair("1b")

    def test_carrier_1c_the_fold_receipts(self):
        self._carrier_pair("1c")

    def test_carrier_1d_a_studio_ops_log_shard(self):
        self._carrier_pair("1d")

    def test_carrier_1e_the_update_history(self):
        self._carrier_pair("1e")

    def test_carrier_1f_the_reconciler_journal(self):
        self._carrier_pair("1f")

    def test_carrier_1g_a_librarian_log_at_either_home(self):
        self._carrier_pair("1g")

    def test_carrier_2a_a_runs_journal_and_its_rollover(self):
        self._carrier_pair("2a")

    def test_carrier_2b_a_runs_thread(self):
        self._carrier_pair("2b")

    def test_carrier_2c_every_file_of_an_archived_run(self):
        self._carrier_pair("2c")

    def test_carrier_2d_a_runs_first_recovery_packet(self):
        self._carrier_pair("2d")

    def test_carrier_3_a_handover_letter(self):
        self._carrier_pair("3")

    def test_each_agents_letters_are_read_against_its_own_lineage(self):
        """Row 3 reads <GEN> against THAT agent's own lineage (Metis's m12: one agent's lineage read for every agent).
        Ash and Yarrow hold only X1 and Wren holds W1 (one agent sorts before Wren, one after). Asked in both orders,
        each from a fresh context built by scan() over the Studio: W1.md is a letter of Wren's only, X1.md of Ash's
        and of Yarrow's only, W7.md of no one's. An answer that raises is a wrong answer, said by assertion."""
        files = sorted(set(CARRIER_FILES) | set(RUN_RECORDS) | set(OTHER_LINEAGES))
        want = {"agents/ash/transfers/W1.md": None, "agents/wren/transfers/W1.md": "handover-letter",
                "agents/yarrow/transfers/W1.md": None, "agents/ash/transfers/X1.md": "handover-letter",
                "agents/yarrow/transfers/X1.md": "handover-letter", "agents/wren/transfers/W7.md": None}
        for order in (list(want), list(reversed(list(want)))):
            _views, ctx = self.route2.scan(self.s.root, files, OLDS)
            for at, rel in enumerate(order):
                try:
                    got = self.route2.protected_carrier(rel, ctx)
                except Exception as exc:  # noqa: BLE001 -- a raise is reported as the wrong answer it is
                    got = f"raised {type(exc).__name__}: {exc}"
                self.assertEqual(got, want[rel], f"a letter was read against another agent's lineage: {rel}, asked "
                                                 f"after {order[:at]}")

    def test_carrier_4_a_fold_snapshot(self):
        self._carrier_pair("4")

    def test_carrier_5_a_boot_baseline(self):
        self._carrier_pair("5")

    def test_carrier_6_an_update_apply_record(self):
        self._carrier_pair("6")

    def test_lookalikes_and_surfaces_named_not_protected_are_repointed(self):
        """Over-retention: a customer's .jsonl, a customer's `-runs` folder, a transfers/ folder elsewhere, a lineage
        or librarian log at another depth, a memory log of the same name in another folder, a run folder's mutable
        state and hand-named segments, a boot delivery, the top-level updates/ and the recycle bins: each one is
        re-pointed, and verify reports none of them retained."""
        answer = self._applied()
        mapping = {m["old"]: m["new"] for m in answer["mapping"]}
        verified = self.route2.verify(self.s.root, "harbour-1")
        kept = sorted({o["path"] for o in verified["retained"]} & set(LOOKALIKES))
        self.assertEqual(kept, [], f"a lookalike of a protected carrier is reported retained: {kept}")
        for rel, planted in LOOKALIKES.items():
            self.assertTrue(self._repointed(rel, planted, mapping),
                            f"a lookalike of a protected carrier was kept, not re-pointed: {rel}")
        self.assertEqual(verified["status"], "VERIFIED", f"verify does not hold: {verified['missed'][:3]}")

    def test_plan_apply_and_verify_report_each_carrier_by_one_reason_and_its_text(self):
        """AC10's one policy read three ways over the carriers: plan's preview lists no protected file among those it
        would rewrite, and every mutable one; plan, apply and verify count the same occurrences under each carrier
        reason; and plan and verify give each reason the table's text."""
        protected = {rel for pair in CARRIERS.values() for rel in pair["protected"]}
        preview = self.route2.plan(self.s.root, self.s.manifest(GOOD_MANIFEST)).get("repoint") or {}
        rewrite = set(preview.get("by_file") or {})
        self.assertEqual(sorted(rewrite & protected), [], "plan would rewrite a protected carrier")
        self.assertEqual(sorted(set(MUTABLE_REFERENCES) - rewrite), [], "plan would not re-point a mutable file")
        self.assertEqual({k: (preview.get("retained_reasons") or {}).get(k) for k in CARRIER_REASONS}, CARRIER_REASONS,
                         "plan does not name each carrier reason by the table's text")
        planned = {k: (preview.get("retained_by_reason") or {}).get(k, 0) for k in CARRIER_REASONS}
        answer = self._applied()
        verified = self.route2.verify(self.s.root, "harbour-1")

        def by_reason(occurrences):
            return {k: sum(1 for o in occurrences if o["reason"] == k) for k in CARRIER_REASONS}
        self.assertEqual(planned, by_reason(answer["retained"]), "the reasons plan counts differ from apply's")
        self.assertEqual(by_reason(answer["retained"]), by_reason(verified["retained"]), "apply's and verify's reasons differ")
        self.assertTrue(all(planned.values()), f"FIXTURE DID NOT PLANT: a carrier reason no file holds: {planned}")
        said = {o["reason"]: o.get("reason_text") for o in verified["retained"] if o["reason"] in CARRIER_REASONS}
        self.assertEqual(said, CARRIER_REASONS, "verify does not give each carrier reason the text plan gives it")

    def test_plan_and_verify_print_each_retained_reasons_text_through_the_tool(self):
        """tropo-convert-notes.py's text rendering, run as the scratch Studio's own copy from its root (the real
        entry point, so the tool reaches route2, parties_draft and governed_path as it does in a Studio), prints each
        retained reason's text beside its key, in plan and in verify."""
        manifest = str(self.s.manifest(GOOD_MANIFEST))
        planned = self.s.run("-B", CONVERT_TOOL_REL, "plan", manifest)
        self.assertEqual(planned.returncode, 0, f"plan through the tool's entry point did not plan: "
                                                f"{(planned.stdout + planned.stderr)[-800:]}")
        applied = self.s.run("-B", CONVERT_TOOL_REL, "apply", manifest)
        self.assertEqual(applied.returncode, 0, f"apply through the tool's entry point did not apply: "
                                                f"{(applied.stdout + applied.stderr)[-800:]}")
        verified = self.s.run("-B", CONVERT_TOOL_REL, "verify", "harbour-1")
        self.assertEqual(verified.returncode, 0, f"verify through the tool's entry point does not hold: "
                                                 f"{(verified.stdout + verified.stderr)[-800:]}")
        for command, proc in (("plan", planned), ("verify", verified)):
            for key, text in CARRIER_REASONS.items():
                self.assertIn(f"{key}: {text}", proc.stdout, f"{command} does not print the reason text beside its key "
                                                             f"({key})")
            self.assertIn("event-stream: (c) an append-only event stream", proc.stdout,
                          f"{command} does not print the text of a reason the table did not add")

    def test_the_second_reading_takes_the_uid_shape_from_the_authority(self):
        """Ruling 2: the dangling check's findings are read for a cited uid by the shape lib/governed_path declares,
        so a 9, 10 or 11 character token (no uid has one) is not read as a uid, and 8 and 12 are."""
        governed_path = _lib("governed_path")
        cited = self.route2.CITED_UID
        self.assertIn(governed_path.UID_HEX_PATTERN, cited.pattern, "the second reading does not take the shape "
                                                                    "from lib/governed_path")
        self.assertEqual(cited.findall(f"[FAIL] a.md references {ADA} (unresolved)"), [ADA])
        self.assertEqual(cited.findall("[FAIL] a.md references 8dd772a0 (unresolved)"), ["8dd772a0"])
        for width in (9, 10, 11, 13):
            token = "abcdef0123456"[:width]
            self.assertEqual(cited.findall(f"[FAIL] a.md references {token} (unresolved)"), [],
                             f"a {width}-character token is read as a uid by the second reading")

    def test_each_carrier_row_reads_its_producers_name(self):
        """Where a row's producer names a constant the library imports it (memory_surfaces, fold_receipts, ops_log).
        Where the producer is a tool loaded only by path, or names no constant, the library writes the producer's
        name and this test reads the producer's own source for it: the walker's JOURNAL_RELPATH (1f), the librarian
        log's name (1g), the rollover segment and its first number (2a), the first recovery packet's name (2d), the
        letter's slot (3), the fold snapshot's name (4) and the boot baseline's path (5). The rollover pattern accepts
        what its writer writes and nothing it does not."""
        def assigned(tool: str, name: str) -> list:
            tree = ast.parse((TOOLS / tool).read_text(encoding="utf-8"))
            return [node.value.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
                    and isinstance(node.value, ast.Constant)
                    and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)]
        self.assertEqual(assigned("tropo-import-walker.py", "JOURNAL_RELPATH"), [self.route2.RECONCILER_JOURNAL_REL],
                         "row 1f's home is not the walker's JOURNAL_RELPATH")
        self.assertEqual(assigned("tropo-compact-continue.py", "RECOVERY_PACKET_FIRST"),
                         [self.route2.RECOVERY_PACKET_FIRST_NAME],
                         "row 2d's name is not tropo-compact-continue's RECOVERY_PACKET_FIRST")
        continuation = (TOOLS / "tropo-compact-continue.py").read_text(encoding="utf-8")
        self.assertIn('folder = Path(root) / run / "continuation"', continuation,
                      "row 2d's home is not the continuation/ folder the packet is written to")
        lineage = (TOOLS / "tropo-lineage.py").read_text(encoding="utf-8")
        self.assertIn('dest = root / "agents" / args.agent / "transfers" / f"{gen}.md"', lineage,
                      "row 3's slot is not the one tropo-lineage writes the letter to")
        usage = (TOOLS / "lib" / "orient_usage.py").read_text(encoding="utf-8")
        self.assertIn(f"/ '{self.route2.LIBRARIAN_LOG_NAME}'", usage, "row 1g's name is not the one orient_usage opens")
        runner = (TOOLS / "9e7003b1.py").read_text(encoding="utf-8")
        for said in ('next_n = 2', 'f"run-{next_n:03d}.jsonl"'):
            self.assertIn(said, runner, f"row 2a's rollover is not the one 9e7003b1.append_event writes ({said})")
        fold = (TOOLS / "lib" / "memory_fold.py").read_text(encoding="utf-8")
        self.assertIn('f"agent-memory-pre-{gen}-fold-{seq}.md"', fold, "row 4's name is not the one memory_fold writes")
        boot = (TOOLS / "lib" / "orient_boot_current.py").read_text(encoding="utf-8")
        self.assertIn("root/'agents'/agent/'.tropo-capsule/boot-baselines'/(generation + '.json')", boot,
                      "row 5's home is not the one orient_boot_current writes")
        rollover = self.route2.RUN_JOURNAL_ROLLOVER
        for n in (2, 3, 9, 10, 99, 100, 999, 1000, 12345):
            self.assertIsNotNone(rollover.fullmatch(f"run-{n:03d}.jsonl"), f"the rollover segment {n} is not accepted")
        for name in ("run-000.jsonl", "run-001.jsonl", "run-1.jsonl", "run-2.jsonl", "run-02.jsonl", "run-0002.jsonl",
                     "run-export.jsonl", "run-002.jsonl.bak", "run-002.json"):
            self.assertIsNone(rollover.fullmatch(name), f"the rollover pattern accepts {name}, which its writer never names")


# ---- the production entry point of the conversion tool, in process (the field-by-value matrix) -------------
def run_convert_main(root: Path, *args: str):
    """(exit code, answer object) of tropo-convert-notes.py's own `main`, run in this process with --json and
    --studio (the tool file of this tree, loaded by path once)."""
    if "convert" not in _TOOL_MODULE:
        import importlib.util
        spec = importlib.util.spec_from_file_location("tropo_convert_notes_under_test", TOOLS / "tropo-convert-notes.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _TOOL_MODULE["convert"] = module.main
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = _TOOL_MODULE["convert"](["--json", "--studio", str(root), *args])
    return code, json.loads(out.getvalue())


#: One manifest per refusal of AC10's plan, each a single planted defect (the matrix's plan-refused states).
def _single(reason: str, entry: dict) -> dict:
    return {"batch": {"run": f"harbour-refused-{reason}", "executive": "fixture"}, "conversions": [entry]}


REFUSED_SINGLES = {
    "old-missing": _single("old-missing", REFUSED_MANIFEST["conversions"][0]),
    "old-superseded": _single("old-superseded", REFUSED_MANIFEST["conversions"][1]),
    "type-not-mintable": _single("type-not-mintable", REFUSED_MANIFEST["conversions"][2]),
    "field-not-allowed": _single("field-not-allowed", REFUSED_MANIFEST["conversions"][4]),
    "holds-contact-detail": _single("holds-contact-detail", REFUSED_MANIFEST["conversions"][5]),
    "collision": _single("collision", REFUSED_MANIFEST["conversions"][6]),
}


# ==== AC11 ===================================================================================================
#: The three steps AC11 injects a failure at.
INJECTION_STEPS = ("after the first mint", "mid re-point", "at the mapping check")


def _differences(before: dict, after: dict) -> list:
    return [f"{rel}: {before.get(rel)} -> {after.get(rel)}" for rel in _changed(before, after)]


class ConversionIsAtomicAndReversible(unittest.TestCase):
    """AC11: apply refuses a dirty governed tree unless the caller names --allow-dirty and says so, takes one lock,
    journals each step with the pre-image of every file it touches, and on any failure restores every pre-image and
    removes every record it minted, leaving the Studio byte-identical to its start (a stat-and-hash snapshot after an
    injected failure at each step: after the first mint, mid re-point, at the mapping check). A completed conversion is
    undone by `rollback <run>` from the journal while no later edit has touched a changed file; when one has, rollback
    refuses naming the file."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.s = conversion_studio("ac11")
        cls.route2 = _lib("route2")

    def setUp(self) -> None:
        self.addCleanup(self.s.restore)
        _quiet_children(self, self.s)

    def _apply(self, **kwargs) -> dict:
        return self.route2.apply(self.s.root, self.s.manifest(GOOD_MANIFEST), **kwargs)

    def _injected(self, step: str):
        """A patch that makes `step` fail, and the list it records what happened before the failure in."""
        happened = []
        if step == "after the first mint":
            real = self.route2.mint_one

            def mint_one(*args, **kwargs):
                if happened:
                    raise RuntimeError("injected by the test: after the first mint")
                happened.append(real(*args, **kwargs))
                return happened[-1]
            return mock.patch.object(self.route2, "mint_one", mint_one), happened
        if step == "mid re-point":
            real = self.route2.repoint

            def repoint(root, mapping, old_paths, new_paths, *, write=None):
                def faulty(rel, old, new):
                    if happened:
                        raise RuntimeError("injected by the test: mid re-point")
                    write(rel, old, new)
                    happened.append(rel)
                return real(root, mapping, old_paths, new_paths, write=faulty)
            return mock.patch.object(self.route2, "repoint", repoint), happened
        real = self.route2.mapping_failure

        def mapping_failure(check):
            happened.append(check["ok"])
            return "injected by the test: at the mapping check"
        return mock.patch.object(self.route2, "mapping_failure", mapping_failure), happened

    def test_an_injected_failure_at_each_step_leaves_the_studio_byte_identical(self):
        for step in INJECTION_STEPS:
            with self.subTest(step=step):
                before = self.s.snapshot()
                patch, happened = self._injected(step)
                with patch:
                    answer = self._apply()
                self.assertTrue(happened, f"FIXTURE DID NOT PLANT: the failure was not reached {step}")
                self.assertEqual((answer.get("status"), answer.get("restored")), ("REFUSED", True),
                                 f"the failure {step} was not refused and restored: {answer.get('refusal')}")
                if step == "after the first mint":
                    self.assertEqual(len(answer.get("minted") or []), 1, "the failure did not come after the first mint")
                after = self.s.snapshot()
                files = sum(1 for rel in before if not rel.endswith("/"))
                sys.stderr.write(f"\nBYTE-IDENTITY {step}: {files} files and {len(before) - files} directories "
                                 f"compared (stat and sha256, .git included): {len(_changed(before, after))} differ\n")
                self.assertEqual(_differences(before, after), [],
                                 f"the Studio is not byte-identical to its start after an injected failure {step}")

    def test_a_dirty_tree_is_refused_unless_allow_dirty_is_named_and_said(self):
        tamsin = self.s.root / "vault/files/tamsin-oake-fc0800000020.md"
        tamsin.write_text(tamsin.read_text(encoding="utf-8") + "\nAn uncommitted line.\n", encoding="utf-8")
        before = self.s.snapshot()
        answer = self._apply()
        self.assertEqual(((answer.get("refusal") or {}).get("code"), answer.get("dirty")),
                         ("dirty-tree", ["vault/files/tamsin-oake-fc0800000020.md"]),
                         f"a dirty governed tree was not refused naming the file: {answer.get('refusal')}")
        self.assertEqual(_differences(before, self.s.snapshot()), [], "a refused apply wrote something")
        with mock.patch.object(self.route2, "dirty_files", lambda root: None):
            unknown = self._apply()
        self.assertEqual((unknown.get("refusal") or {}).get("code"), "tree-state-unknown",
                         "a tree git cannot read was taken as clean")
        allowed = self._apply(allow_dirty=True)
        self.assertEqual((allowed.get("status"), allowed.get("allow_dirty"), allowed.get("dirty")),
                         ("APPLIED", True, ["vault/files/tamsin-oake-fc0800000020.md"]),
                         f"--allow-dirty did not apply and say so: {allowed.get('refusal')}")
        receipt = json.loads(self.s.read(".tropo-studio/conversion-runs/harbour-1/receipt.json"))
        self.assertEqual((receipt.get("allow_dirty"), receipt.get("dirty")),
                         (True, ["vault/files/tamsin-oake-fc0800000020.md"]), "the receipt does not say the tree was dirty")

    def test_one_lock_is_taken_before_the_first_mint_and_a_held_lock_refuses(self):
        lock = self.s.root / ".tropo-studio/conversion-runs/.lock"
        seen = []
        real = self.route2.mint_one

        def mint_one(*args, **kwargs):
            seen.append(lock.exists())
            return real(*args, **kwargs)
        with mock.patch.object(self.route2, "mint_one", mint_one):
            answer = self._apply()
        self.assertEqual(answer.get("status"), "APPLIED", answer.get("refusal"))
        self.assertEqual(seen, [True, True, True], "the lock was not held at every mint (it is taken after the first)")
        self.assertFalse(lock.exists(), "the lock was not released")
        self.s.restore()
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("held by the test\n", encoding="utf-8")
        before = self.s.snapshot()
        held = self._apply()
        self.assertEqual((held.get("refusal") or {}).get("code"), "locked", "a held lock did not refuse")
        self.assertEqual(_differences(before, self.s.snapshot()), [], "a locked-out apply wrote something")

    def test_each_step_is_journaled_with_the_pre_image_of_every_file_it_touches(self):
        built = {rel: hashlib.sha256((self.s.root / rel).read_bytes()).hexdigest()
                 for rel in self.s.built_state}
        answer = self._apply()
        self.assertEqual(answer.get("status"), "APPLIED", answer.get("refusal"))
        journal = json.loads(self.s.read(".tropo-studio/conversion-runs/harbour-1/journal.json"))
        steps = [s["step"] for s in journal["steps"]]
        for name in ("open", "validated", "mint", "write", "repoint", "register", "check", "complete"):
            self.assertIn(name, steps, f"the journal has no {name} step: {steps}")
        self.assertLess(steps.index("open"), steps.index("mint"), "the pre-images were not journaled before the first mint")
        touched = set(answer["written"])
        self.assertTrue(touched <= set(journal["files"]), f"a file was touched without a pre-image: "
                                                          f"{sorted(touched - set(journal['files']))}")
        for rel, entry in journal["files"].items():
            if entry.get("kind") == "minted":
                self.assertIsNone(entry["pre"], f"{rel} was minted but has a pre-image")
                continue
            if entry.get("kind") == "derived":
                continue
            self.assertEqual(entry["pre"], built.get(rel), f"the pre-image of {rel} is not its bytes before the run")
            blob = self.s.root / ".tropo-studio/conversion-runs/harbour-1/pre-images" / entry["pre"]
            self.assertTrue(blob.exists(), f"the pre-image of {rel} is not kept for rollback")

    def test_a_completed_conversion_is_rolled_back_from_its_journal(self):
        before = self.s.snapshot()
        answer = self._apply()
        self.assertEqual(answer.get("status"), "APPLIED", answer.get("refusal"))
        minted = [m["new_path"] for m in answer["mapping"]]
        undone = self.route2.rollback(self.s.root, "harbour-1")
        self.assertEqual((undone.get("status"), (undone.get("registered") or {}).get("refreshed")), ("ROLLED_BACK", True),
                         f"the completed run was not rolled back: {undone.get('refusal')}")
        for rel in minted:
            self.assertFalse((self.s.root / rel).exists(), f"the minted record {rel} was not removed")
        run = ".tropo-studio/conversion-runs"
        changed = [rel for rel in _changed(before, self.s.snapshot()) if not rel.startswith(run)]
        self.assertEqual(changed, [], f"rollback did not restore every changed file (the run's own journal and receipt "
                                      f"aside): {changed}")
        corin = self.route2.people_answer(self.s.root, "check", "Corin Vell")
        self.assertEqual([m["uid"] for m in corin["matches"]], [CORIN], "the index does not hold the original again")
        paths = _index_paths(self.s.root)
        self.assertFalse(set(m["new"] for m in answer["mapping"]) & set(paths), "the index still holds a minted record")
        receipt = json.loads(self.s.read(".tropo-studio/conversion-runs/harbour-1/receipt.json"))
        self.assertTrue(receipt.get("rolled_back"), "the receipt is not marked rolled back")
        again = self.route2.rollback(self.s.root, "harbour-1")
        self.assertEqual((again.get("refusal") or {}).get("code"), "already-rolled-back")

    #: The rollback's index repair when the index has moved on (task f01598a4dbff, job 21): the sealed writer's own
    #: targeted calls, no full rebuild (the writer's shrink floor refuses that one for a small archive surface).
    ROLLBACK_WRITER = "targeted refresh, then one batch removal"

    def test_a_rollback_after_the_index_moved_on_restores_the_records_and_repairs_the_index_through_the_writer(self):
        """When anything has written the index since the run, its pre-images are not put back; the records are, and
        the sealed writer's own targeted calls repair the index as far as they reach: a refusal or a record they cannot
        reach is said plainly, by uid, and no command is printed that is not known to work (job 21; it was the plain
        full rebuild, refused by the shrink floor, with that rebuild printed as the remedy)."""
        records = {rel: data for rel, (data, _m, _x) in self.s.built_state.items() if not self.route2.is_derived(rel)}
        answer = self._apply()
        self.assertEqual(answer.get("status"), "APPLIED", answer.get("refusal"))
        counter = self.s.root / ".tropo-studio/dirty-counter.json"
        counter.write_text(counter.read_text(encoding="utf-8").rstrip("\n") + "\n\n", encoding="utf-8")
        undone = self.route2.rollback(self.s.root, "harbour-1")
        self.assertEqual((undone.get("status"), (undone.get("registered") or {}).get("writer")), ("ROLLED_BACK", self.ROLLBACK_WRITER),
                         f"a rollback after the index moved on did not go through the sealed writer's targeted calls: "
                         f"{undone.get('refusal')}")
        changed = sorted(rel for rel, data in records.items()
                         if not (self.s.root / rel).exists() or (self.s.root / rel).read_bytes() != data)
        self.assertEqual(changed, [], f"rollback did not restore every changed record: {changed}")
        if not undone["registered"]["refreshed"]:
            self.assertNotIn("python3 vault/tools/tropo-rebuild-index.py", undone.get("warning", ""),
                             "an incomplete repair prints a command of ours that the writer's floor refuses")

    # ---- the rollback's index repair (task f01598a4dbff, job 21; Metis G154's commission, Argus A216's 3315 and 3318) ----
    ALL_IN_HOME_OUTSIDE_REFS = ("agents/wren/notes/wren-journal-fc0800000050.md", "boards/harbour/weekly.md",
                                "docs/harbour/deep/overview.md", "data/harbour/crew-map.yaml")

    def _index_row(self, uid: str) -> tuple:
        """(the surface, the whole row) of `uid` in the JSON lines now, or (None, None): `current` or `archive`."""
        for surface, name in (("current", "00-index.jsonl"), ("archive", "00-archive-index.jsonl")):
            for line in (self.s.root / "vault" / name).read_text(encoding="utf-8").splitlines():
                if line.strip() and str(json.loads(line).get("uid")) == uid:
                    return surface, json.loads(line)
        return None, None

    def _rows_that_differ(self, pre: dict, uids, ignore=("decay",)) -> dict:
        """For each uid whose index row now is not what it was before the conversion: the surface, and ONLY the fields
        that differ (so a failure reads as what changed, not as two whole rows). `decay` is a sweep date stamp, volatile by
        nature, and is ignored unless the caller says otherwise."""
        out = {}
        for uid in uids:
            before_surface, before = pre[uid]
            surface, now = self._index_row(uid)
            keys = sorted(k for k in set(before or {}) | set(now or {}) if k not in ignore and (before or {}).get(k) != (now or {}).get(k))
            if surface != before_surface or keys:
                out[uid] = {"surface": (before_surface, surface), **{k: ((before or {}).get(k), (now or {}).get(k)) for k in keys}}
        return out

    def _convert_note_and_roll_back(self, manifest: dict, run: str) -> dict:
        """The customer's sequence through the tool's own main: apply (complete), an unrelated note added and
        committed with its row refreshed (which moves the index on), then rollback. The facts a test needs."""
        root, S = self.s.root, self.s
        self.addCleanup(self._put_back_git, self._git_bytes())      # the note's commit changes the scratch .git
        before = self._uids_in_the_index()
        pre = {uid: self._index_row(uid) for uid in (ADA, BRACKWATER, CORIN) if self._index_row(uid)[0]}
        code, applied = run_convert_main(root, "apply", str(S.manifest(manifest)))
        if (code, applied.get("status")) != (0, "APPLIED"):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the applied run: {applied.get('refusal')}")
        after_apply = self._uids_in_the_index()
        births = sorted(after_apply["jsonl"] - before["jsonl"])
        note = root / self.NEIGHBOUR_NOTE
        note.write_text(S.built_state[self.NEIGHBOUR_MODEL][0].decode("utf-8").replace("fc0800000001", self.NEIGHBOUR),
                        encoding="utf-8")
        added = S.git("add", self.NEIGHBOUR_NOTE)
        committed = S.git("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c", "commit.gpgsign=false",
                          "commit", "-q", "-m", "an unrelated note")
        only = S.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", self.NEIGHBOUR)
        if (added.returncode, committed.returncode, only.returncode) != (0, 0, 0) or not births:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the unrelated note, committed and refreshed, and the births "
                                 f"{births}: {only.stdout}{only.stderr}")
        note_lines = self._every_line_of(self.NEIGHBOUR)
        rc, undone = run_convert_main(root, "rollback", run)
        sys.stderr.write(f"\nTHE ROLLBACK ({run}): exit {rc}\n"
                         f"{json.dumps({k: v for k, v in undone.items() if k not in ('restored', 'removed', 'written')}, indent=1, sort_keys=True, default=str)}\n")
        return dict(before=before, pre=pre, births=births, rc=rc, undone=undone, note_text=note.read_text(encoding="utf-8"),
                    note_lines=note_lines)

    def test_a_rollback_with_the_index_moved_on_removes_the_births_and_restores_the_originals_when_every_record_is_in_a_governed_home(self):
        """The customer's sequence with every record the run puts back inside a governed home (the four files outside
        one that reference Ada or Corin are removed from the Studio, committed, the index rebuilt): convert Ada and
        Corin, add and commit an unrelated note, roll back. The index must be what the files are: the births on no
        surface, the originals back on the current surface with the rows they had before the conversion, the unrelated
        note's file and rows kept, nothing said to be left. On the plain full rebuild (the archive surface would shrink
        from a protected baseline of 13 to 11 rows, 15.4% against a floor of 10%) the rollback is refused by the
        writer, the births stay findable and the originals stay archived, and its warning prints that rebuild."""
        root, case = self.s.root, "rollback, every record in a governed home"
        self.s.restore()
        self.addCleanup(self.s.restore)      # runs LAST: the Studio's files and index, once its .git is put back
        self.addCleanup(self._put_back_git, self._git_bytes())
        for rel in self.ALL_IN_HOME_OUTSIDE_REFS:
            (root / rel).unlink()
        self.s.git("add", "-A")
        shaped = self.s.git("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c", "commit.gpgsign=false",
                            "commit", "-q", "-m", "no file outside a governed home references Ada or Corin")
        self.s.rebuild_index()
        if shaped.returncode != 0 or self.route2.dirty_files(root) != []:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the Studio shaped and committed: {shaped.stderr} "
                                 f"{self.route2.dirty_files(root)}")
        manifest = {**GOOD_MANIFEST, "batch": {**GOOD_MANIFEST["batch"], "run": "harbour-ac"},
                    "conversions": [e for e in GOOD_MANIFEST["conversions"] if e["key"] in ("ada", "corin")]}
        records = {rel: data for rel, (data, _m, _x) in self.s.built_state.items()
                   if not self.route2.is_derived(rel) and rel not in self.ALL_IN_HOME_OUTSIDE_REFS}
        fact = self._convert_note_and_roll_back(manifest, "harbour-ac")
        undone, births = fact["undone"], fact["births"]
        self.assertEqual((fact["rc"], undone.get("status")), (0, "ROLLED_BACK"), f"the rollback did not run ({case}): {undone}")
        self.assertEqual(len(births), 2, f"the run did not mint its two records ({case}): {births}")
        # THE WORLD FIRST: no birth on any surface; the originals as they were; the unrelated note kept
        lines = {born: self._every_line_of(born) for born in births}
        still = {born: rows for born, rows in lines.items() if any(rows.values())}
        self.assertEqual(still, {}, f"a birth the run minted still has rows on a surface after the rollback ({case}): "
                                    f"{still}; the answer: {undone.get('registered')}")
        moved = self._rows_that_differ(fact["pre"], (ADA, CORIN))
        self.assertEqual(moved, {}, f"an original's index row is not what it was before the conversion ({case}): {moved}")
        self.assertEqual([b for b in births if list((root / "vault" / "files").glob(f"*{b}.md"))], [],
                         f"a birth was left on disk ({case})")
        changed = sorted(rel for rel, data in records.items()
                         if not (root / rel).exists() or (root / rel).read_bytes() != data)
        self.assertEqual(changed, [], f"rollback did not restore every changed record ({case}): {changed}")
        self.assertTrue((root / self.NEIGHBOUR_NOTE).read_text(encoding="utf-8") == fact["note_text"]
                        and self._every_line_of(self.NEIGHBOUR) == fact["note_lines"],
                        f"the unrelated note, or its rows, did not survive the rollback ({case})")
        after = self._uids_in_the_index()
        self.assertEqual({surface: sorted(after[surface]) for surface in after},
                         {surface: sorted(fact["before"][surface] | {self.NEIGHBOUR}) for surface in after},
                         f"the index now holds other rows than the start's and the unrelated note's ({case})")
        # THE ANSWER: complete, and says so; nothing left to say
        registered = undone.get("registered") or {}
        self.assertEqual((registered.get("writer"), registered.get("refreshed")), (self.ROLLBACK_WRITER, True),
                         f"the rollback did not report a complete repair through the writer's targeted calls ({case}): "
                         f"{registered}")
        self.assertEqual((sorted(registered.get("removed") or []), registered.get("births_left"), registered.get("not_reached")),
                         (births, [], []), f"the answer's account of the births and the records it could not reach is "
                                           f"wrong ({case}): {registered}")
        self.assertNotIn("warning", undone, f"a complete rollback carries a warning ({case}): {undone.get('warning')}")

    def test_a_rollback_with_the_index_moved_on_repairs_what_it_reaches_and_names_what_it_could_not_when_a_record_is_outside_a_governed_home(self):
        """The same sequence on the fixture as it stands: Brackwater's original and the journal note sit outside a
        governed home, where the sealed writer's targeted refresh does not reach ('governed source(s) absent'), so the
        one batch removal of the births is refused for the inputs they leave stale. The rollback repairs what the
        writer's calls reach (Ada's and Corin's originals back on the current surface with the rows they had) and says,
        by uid, what it could not: the three births still in the index, the two records outside, the writer's own words
        quoted whole, and NO command of ours (the full rebuild is refused by the archive's shrink floor, and a printed
        remedy that cannot work is worse than none). It does not claim a complete undo."""
        root, case = self.s.root, "rollback, a record outside a governed home"
        self.s.restore()
        self.addCleanup(self.s.restore)      # runs after the helper puts the scratch .git back
        fact = self._convert_note_and_roll_back(GOOD_MANIFEST, "harbour-1")
        undone, births = fact["undone"], fact["births"]
        registered = undone.get("registered") or {}
        self.assertEqual((fact["rc"], undone.get("status")), (0, "ROLLED_BACK"), f"the rollback did not run ({case}): {undone}")
        self.assertEqual(len(births), 3, f"the run did not mint its three records ({case}): {births}")
        # THE WORLD: the originals the writer reaches are as they were; the rest is as the answer will say
        moved = self._rows_that_differ(fact["pre"], (ADA, CORIN), ignore=("decay", "inbound_live_edges"))
        self.assertEqual(moved, {}, f"an original the writer's targeted refresh reaches is not as it was before the "
                                    f"conversion ({case}): {moved}")
        # the one consequence of the record it could not reach: the journal note (outside a governed home) links to Ada,
        # and its row still holds the run's re-pointed links, so one inbound edge is missing from Ada's row until it is
        # re-derived
        self.assertLess(self._index_row(ADA)[1]["inbound_live_edges"], fact["pre"][ADA][1]["inbound_live_edges"],
                        f"Ada's inbound edge count is whole although the journal note's row was not re-derived ({case})")
        self.assertEqual(self._index_row(BRACKWATER)[0], "archive",
                         f"the record outside a governed home was repaired, so the case does not show the gap ({case})")
        self.assertEqual([b for b in births if not any(self._every_line_of(b).values())], [],
                         f"a birth left the index although the writer refused its removal ({case})")
        self.assertTrue((root / self.NEIGHBOUR_NOTE).read_text(encoding="utf-8") == fact["note_text"]
                        and self._every_line_of(self.NEIGHBOUR) == fact["note_lines"],
                        f"the unrelated note, or its rows, did not survive the rollback ({case})")
        # THE ANSWER: incomplete, by uid, with the writer's own words and no command of ours
        warning = undone.get("warning", "")
        self.assertEqual((registered.get("writer"), registered.get("refreshed")), (self.ROLLBACK_WRITER, False),
                         f"the rollback claimed a complete repair, or did not go through the writer's targeted calls "
                         f"({case}): {registered}")
        self.assertEqual((sorted(registered.get("births_left") or []), sorted(registered.get("not_reached") or []),
                          registered.get("removed")),
                         (births, sorted([BRACKWATER, JOURNAL]), []),
                         f"the answer does not name the births still in the index and the records it could not reach "
                         f"({case}): {registered}")
        self.assertTrue({ADA, CORIN} <= set(registered.get("re_derived") or []),
                        f"the answer does not say which originals it re-derived ({case}): {registered.get('re_derived')}")
        said = (registered.get("said") or "no diagnostic").splitlines()[-1]
        self.assertIn(said, warning, f"the warning does not quote the sealed writer's own last line ({case}): {said!r}")
        # every affected record is named by OUR sentences, not only inside the writer's quoted line: that line lists the
        # paths of fc0800000002 and fc0800000050, so a substring check on the whole warning passes with our "not
        # re-derived" sentence gone (Argus A216's R3, job 21 review). The check runs with the quote taken out.
        ours = warning.replace(said, "")
        unnamed = [uid for uid in births + [BRACKWATER, JOURNAL] if uid not in ours]
        self.assertEqual(unnamed, [], f"the warning does not name every affected record in its own words, outside the "
                                      f"writer's quoted line ({case}): {unnamed}")
        self.assertTrue(said.startswith(("[", "…")) and len(registered.get("said") or "") <= 400,
                        f"the quoted writer's words begin mid-word, or are not bounded ({case}): {said[:60]!r}")
        self.assertNotIn("python3 vault/tools/tropo-rebuild-index.py", warning,
                         f"the warning prints a command of ours that the writer's floor refuses ({case})")

    # ---- the field-by-value matrix at the tool's main ----------------------------------------------------------
    def _dirty(self) -> None:
        tamsin = self.s.root / "vault/files/tamsin-oake-fc0800000020.md"
        tamsin.write_text(tamsin.read_text(encoding="utf-8") + "\nAn uncommitted line.\n", encoding="utf-8")

    def _applied_run(self) -> None:
        code, answer = run_convert_main(self.s.root, "apply", str(self.s.manifest(GOOD_MANIFEST, "setup.yaml")))
        if (code, answer.get("status")) != (0, "APPLIED"):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the applied run: {answer.get('refusal')}")

    def _edited_later(self) -> None:
        self._applied_run()
        board = self.s.root / "boards/harbour/weekly.md"
        board.write_text(board.read_text(encoding="utf-8") + "\nA later edit.\n", encoding="utf-8")

    def test_the_field_by_value_matrix_at_the_tool_main(self):
        """Every state crossed with apply and rollback through tropo-convert-notes.py's main, each cell from the
        built bytes (restored after it): (exit, status, refusal code, whether any byte changed)."""
        applied, refused_, nothing = (0, "APPLIED", None, True), "REFUSED", False
        no_run = (1, refused_, "no-such-run", nothing)
        states = [
            # (state, setup, manifest, apply flags, expected apply, expected rollback)
            ("clean tree", None, GOOD_MANIFEST, [], applied, no_run),
            ("dirty tree", self._dirty, GOOD_MANIFEST, [], (1, refused_, "dirty-tree", nothing), no_run),
            ("dirty tree, --allow-dirty", self._dirty, GOOD_MANIFEST, ["--allow-dirty"], applied, no_run),
            ("run already applied", self._applied_run, GOOD_MANIFEST, [], (1, refused_, "dirty-tree", nothing),
             (0, "ROLLED_BACK", None, True)),
            ("run already applied, --allow-dirty", self._applied_run, GOOD_MANIFEST, ["--allow-dirty"],
             (1, refused_, "run-already-applied", nothing), (0, "ROLLED_BACK", None, True)),
            ("changed file edited later", self._edited_later, GOOD_MANIFEST, [], (1, refused_, "dirty-tree", nothing),
             (1, refused_, "edited-later", nothing)),
        ] + [(f"plan refused: {reason}", None, manifest, [], (1, refused_, "manifest-refused", nothing), no_run)
             for reason, manifest in REFUSED_SINGLES.items()]
        rows, wrong = [], []
        for state, setup, manifest, flags, want_apply, want_rollback in states:
            run = manifest["batch"]["run"]
            for command, want in (("apply", want_apply), ("rollback", want_rollback)):
                self.s.restore()
                if setup is not None:
                    setup()
                path = self.s.manifest(manifest)
                before = self.s.snapshot()
                argv = ("apply", str(path), *flags) if command == "apply" else ("rollback", run)
                code, answer = run_convert_main(self.s.root, *argv)
                wrote = _changed(before, self.s.snapshot()) != []
                got = (code, answer.get("status"), (answer.get("refusal") or {}).get("code"), wrote)
                rows.append(f"  {state:<40} x {command:<8} -> exit {got[0]}, {got[1]}"
                            f"{' ' + got[2] if got[2] else ''}, {'wrote' if wrote else 'wrote nothing'}")
                if got != want:
                    wrong.append(f"{state} x {command}: got {got}, want {want}")
                if state.startswith("plan refused: ") and command == "apply":
                    codes = {r.get("code") for r in (answer.get("refusal") or {}).get("refusals") or []}
                    if codes != {state.split(": ")[1]}:
                        wrong.append(f"{state} x apply: refused for {sorted(codes)}")
                if state == "dirty tree, --allow-dirty" and command == "apply" and \
                        (answer.get("allow_dirty"), answer.get("dirty")) != (True, ["vault/files/tamsin-oake-fc0800000020.md"]):
                    wrong.append(f"{state} x apply: --allow-dirty was not said ({answer.get('allow_dirty')}, {answer.get('dirty')})")
        sys.stderr.write("\nMATRIX tropo-convert-notes.py (state x command -> exit, status, refusal, bytes):\n"
                         + "\n".join(rows) + "\n")
        self.assertEqual(wrong, [], "the conversion matrix differs from the rule at: " + "; ".join(wrong))

    def test_rollback_refuses_when_a_changed_file_was_edited_later(self):
        answer = self._apply()
        self.assertEqual(answer.get("status"), "APPLIED", answer.get("refusal"))
        board = self.s.root / "boards/harbour/weekly.md"
        board.write_text(board.read_text(encoding="utf-8") + "\nA later edit.\n", encoding="utf-8")
        before = self.s.snapshot()
        refused_ = self.route2.rollback(self.s.root, "harbour-1")
        refusal = refused_.get("refusal") or {}
        self.assertEqual((refusal.get("code"), refusal.get("files")), ("edited-later", ["boards/harbour/weekly.md"]),
                         f"rollback over a later edit was not refused naming the file: {refusal}")
        self.assertIn("boards/harbour/weekly.md", refusal.get("cause", ""))
        self.assertEqual(_differences(before, self.s.snapshot()), [], "a refused rollback wrote something")

    def test_a_line_appended_to_a_protected_log_after_apply_does_not_stop_its_rollback(self):
        """Argus A215's gate: a real conversion rewrote an agent's memory log, so the next line the agent appended
        made rollback refuse (`edited-later`). A protected log is never a file the run changed: after apply, one line
        is appended to it, and rollback still succeeds, leaves the line where it is, and puts every file it changed
        back as built."""
        log = self.s.root / MEMORY_LOG
        planted = log.read_bytes()
        self.assertIn(ADA.encode("utf-8"), planted, "FIXTURE DID NOT PLANT: the protected memory log names an old uid")
        answer = self._apply()
        self.assertEqual(answer.get("status"), "APPLIED", answer.get("refusal"))
        line = b'{"ts": "2026-10-02T09:00:00Z", "text": "a later line, appended after the conversion"}\n'
        with log.open("ab") as handle:
            handle.write(line)
        undone = self.route2.rollback(self.s.root, "harbour-1")
        refusal = undone.get("refusal") or {}
        self.assertEqual(undone.get("status"), "ROLLED_BACK", f"a line appended to a protected log after the conversion "
                                                              f"stopped its rollback: {refusal.get('code')}: {refusal.get('cause')}")
        self.assertEqual(log.read_bytes(), planted + line, "rollback did not leave the protected log as planted plus "
                                                           "the line appended after the conversion")
        changed = [rel for rel in MUTABLE_REFERENCES if self.s.read(rel).encode("utf-8") != self.s.built_state[rel][0]]
        self.assertEqual(changed, [], f"rollback did not put back every file the conversion re-pointed: {changed}")

    # ---- task f01575d7f205: a failing apply keeps another writer's work. In this class, so AC11's declared command
    # collects what the repair changes (Metis G153 1896: the native nine-test receipt stays bound to its own commit).
    # Argus A215's first window, kept as the regression and now asserting preservation. A neighbour writes between the
    # first mint and the injected failure, at the moment the run's own minter child has returned and before the run
    # records its birth: a run that took "its own" state from the Studio as it found it after a subprocess returned
    # (Metis G153's trap) would take the neighbour's write for its own there. The neighbour is real child processes:
    # one writes a new note and the Studio's sealed writer refreshes that note's own row (`--only`); in the first case
    # one more appends a line to each of two files the conversion journaled for re-pointing. Its data is built from
    # the bytes as built, before the run starts. ----
    NEIGHBOUR = "fc08000000aa"     # an invented uid in the fixture's range (asserted absent before each case)
    NEIGHBOUR_NOTE = f"vault/files/a-neighbours-note-{NEIGHBOUR}.md"
    NEIGHBOUR_MODEL = "vault/files/ada-quillfeather-fc0800000001.md"      # a fixture note's built bytes: a valid shape
    NEIGHBOUR_EDITS = ("boards/harbour/weekly.md", "vault/files/call-ada-about-the-survey-fc0800000040.md")
    NEIGHBOUR_LINE = "A line a neighbour wrote while the conversion was running."

    def _rows_of(self, uid: str) -> dict:
        """The index's lines for `uid` now: rows in both JSON-lines surfaces, and in SQLite `entries` and
        `entries_fts` (read immutable: the read creates no sidecar in the Studio)."""
        root = self.s.root
        jsonl = sum(1 for name in ("00-index.jsonl", "00-archive-index.jsonl")
                    for line in (root / "vault" / name).read_text(encoding="utf-8").splitlines()
                    if line.strip() and str(json.loads(line).get("uid")) == uid)
        con = sqlite3.connect(f"{(root / 'vault' / '00-index.sqlite').as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            return {"jsonl": jsonl,
                    "entries": con.execute("SELECT count(*) FROM entries WHERE uid = ?", (uid,)).fetchone()[0],
                    "entries_fts": con.execute("SELECT count(*) FROM entries_fts WHERE uid = ?", (uid,)).fetchone()[0]}
        finally:
            con.close()

    def test_a_failing_apply_keeps_what_a_second_writer_wrote_during_the_run(self):
        """After a failing apply with a second writer in the window: the neighbour's row is still in the JSON lines,
        in SQLite `entries` and in `entries_fts`; its appended lines are still in the files; the answer is a refusal
        with `restored` false that names each file the neighbour changed; the run's own birth is gone from disk and
        its row is either removed by the sealed writer or reported as that writer's refusal, and no other row was
        asked to go."""
        root, one_row = self.s.root, {"jsonl": 1, "entries": 1, "entries_fts": 1}
        note_text = self.s.built_state[self.NEIGHBOUR_MODEL][0].decode("utf-8").replace("fc0800000001", self.NEIGHBOUR)
        env = self.s.env()
        write = "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')"
        append = ("import sys, pathlib; p = pathlib.Path(sys.argv[1]); "
                  "p.write_text(p.read_text(encoding='utf-8') + sys.argv[2] + chr(10), encoding='utf-8')")
        for case, edits in (("a note, its row, and a line in two journaled files", self.NEIGHBOUR_EDITS),
                            ("a note and its row only", ())):
            with self.subTest(neighbour=case):
                self.s.restore()
                note = root / self.NEIGHBOUR_NOTE
                if note.exists() or any(self._rows_of(self.NEIGHBOUR).values()):
                    raise AssertionError("FIXTURE DID NOT PLANT: the invented uid is already in the Studio")
                happened, wrote = [], {}
                real = self.route2.mint_one

                def mint_one(*args, **kwargs):
                    if happened:
                        raise RuntimeError("injected by the test: after the first mint, a neighbour having written")
                    happened.append(real(*args, **kwargs))
                    a = subprocess.run([sys.executable, "-c", write, str(note), note_text], env=env,
                                       capture_output=True, text=True)
                    b = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", self.NEIGHBOUR)
                    c = [subprocess.run([sys.executable, "-c", append, str(root / rel), self.NEIGHBOUR_LINE], env=env,
                                        capture_output=True, text=True).returncode for rel in edits]
                    wrote.update(note=a.returncode, only=b.returncode,
                                 only_said=((b.stdout + b.stderr).strip().splitlines() or [""])[-1][:200],
                                 edits=c, rows=self._rows_of(self.NEIGHBOUR),
                                 lines=[self.NEIGHBOUR_LINE in self.s.read(rel) for rel in edits])
                    return happened[-1]
                with mock.patch.object(self.route2, "mint_one", mint_one):
                    answer = self._apply()
                sys.stderr.write(f"\nSECOND WRITER ({case}): the neighbour in the window {json.dumps(wrote)}\n"
                                 f"THE ANSWER ({case}):\n{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n"
                                 f"AFTER ({case}): neighbour rows {self._rows_of(self.NEIGHBOUR)}, note on disk "
                                 f"{note.exists()}, lines kept {[self.NEIGHBOUR_LINE in self.s.read(r) for r in edits]}\n")
                if len(happened) != 1:
                    raise AssertionError(f"FIXTURE DID NOT PLANT: the failure did not come after the first mint ({case})")
                if (wrote.get("note"), wrote.get("only"), wrote.get("rows"), wrote.get("edits"), wrote.get("lines")) != \
                        (0, 0, one_row, [0] * len(edits), [True] * len(edits)):
                    raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's writes in the window ({case}): {wrote}")
                # PRESERVATION: what the neighbour wrote during the run is still there
                self.assertEqual(self._rows_of(self.NEIGHBOUR), one_row,
                                 f"the neighbour's index row written during the failed apply was lost ({case})")
                self.assertTrue(note.exists(), f"the neighbour's note was removed by the failed apply ({case})")
                lost = [rel for rel in edits if self.NEIGHBOUR_LINE not in self.s.read(rel)]
                self.assertEqual(lost, [], f"the neighbour's line in a file the run journaled was overwritten by the "
                                           f"restore ({case}): {lost}")
                # THE ANSWER: a refusal, restored false, each file the neighbour changed named
                refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
                self.assertEqual((answer.get("status"), answer.get("restored")), ("REFUSED", False),
                                 f"a failed apply with a second writer was not refused with restored false ({case}): "
                                 f"{refusal.get('cause')}")
                self.assertEqual(answer.get("conflicts"), sorted(edits),
                                 f"the answer does not name exactly the files the other writer changed ({case}): "
                                 f"{answer.get('conflicts')}")
                unnamed = [rel for rel in edits if rel not in refusal.get("cause", "")]
                self.assertEqual(unnamed, [], f"the refusal's sentence does not name a file the other writer changed: "
                                              f"{unnamed}")
                self.assertEqual(index.get("put_back"), "sealed-writer",
                                 f"the index was put back from the journal although another writer had written it "
                                 f"({case}): {index}")
                self.assertIn(self.NEIGHBOUR, index.get("moved") or [],
                              f"the answer does not name the uid whose row moved outside the run's chain ({case}): {index}")
                self.assertIn(self.NEIGHBOUR, refusal.get("cause", ""), f"the refusal's sentence does not name the uid "
                                                                        f"whose row moved ({case})")
                # THE RUN'S OWN BIRTH: off the disk; its row removed by the sealed writer, or that writer's refusal said
                minted = answer.get("minted") or []
                self.assertEqual(len(minted), 1, f"the answer does not name the one record the run minted: {minted}")
                self._assert_births_cleaned_or_said(answer, case)

    # ---- one birth, the case in which the cleanup can succeed (task f01575d7f205, job 17; Metis G153's 1943 through
    # Argus A215's 3205): the case above, "a note and its row only", with one difference: the neighbour COMMITS its
    # note in the window. The scratch Studio's .git is changed by that commit, and put back byte for byte afterwards. ----
    def _every_line_of(self, uid: str) -> dict:
        """The index's lines for `uid` now: JSON-lines rows, SQLite `entries` and `entries_fts`, and `edges` from or
        to it (read immutable)."""
        lines = self._rows_of(uid)
        con = sqlite3.connect(f"{(self.s.root / 'vault' / '00-index.sqlite').as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            lines["edges"] = con.execute("SELECT count(*) FROM edges WHERE src_uid = ? OR dst_uid = ?",
                                         (uid, uid)).fetchone()[0]
        finally:
            con.close()
        return lines

    def _uids_in_the_index(self) -> dict:
        """Every uid the index holds now, by surface: the JSON-lines rows and SQLite `entries` (read immutable)."""
        root = self.s.root
        jsonl = {str(json.loads(line).get("uid")) for name in ("00-index.jsonl", "00-archive-index.jsonl")
                 for line in (root / "vault" / name).read_text(encoding="utf-8").splitlines() if line.strip()}
        con = sqlite3.connect(f"{(root / 'vault' / '00-index.sqlite').as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            return {"jsonl": jsonl, "entries": {str(row[0]) for row in con.execute("SELECT uid FROM entries")}}
        finally:
            con.close()

    def _git_bytes(self) -> tuple:
        """Every file under the scratch Studio's .git (bytes, mtime, mode) and every directory, as they are now."""
        git = self.s.root / ".git"
        files = {p.relative_to(git).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_mode)
                 for p in git.rglob("*") if p.is_file() and not p.is_symlink()}
        return files, {p.relative_to(git).as_posix() for p in git.rglob("*") if p.is_dir()}

    def _put_back_git(self, saved: tuple) -> None:
        """The scratch Studio's .git exactly as `_git_bytes` saw it: what a test's commit added removed, what it
        changed rewritten, every mode and mtime put back (ConversionStudio.restore never writes .git)."""
        files, dirs = saved
        git = self.s.root / ".git"
        for path in sorted(git.rglob("*"), key=lambda p: len(p.parts), reverse=True):
            rel = path.relative_to(git).as_posix()
            if (path.is_file() or path.is_symlink()) and rel not in files:
                path.unlink()
            elif path.is_dir() and rel not in dirs and not any(path.iterdir()):
                path.rmdir()
        for rel, (data, mtime, mode) in files.items():
            path = git / rel
            if not path.exists() or path.read_bytes() != data:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            os.chmod(path, mode & 0o7777)
            os.utime(path, ns=(mtime, mtime))
        if self._git_bytes()[0].keys() != files.keys():
            raise AssertionError(f"{git} was not put back as it was")

    def test_one_birth_after_the_first_mint_is_removed_when_the_neighbours_note_is_committed(self):
        """After a failure right after the first mint, with a neighbour who wrote a note, refreshed its row and
        COMMITTED the note inside the window, exactly one record exists that the run minted and nothing it wrote needs
        putting back. The sealed writer's removal of that one birth is then asked of a clean tree whose only changes
        are the birth's own absent file: `removed` is exactly that birth, it has no line on any surface (JSON lines,
        `entries`, `edges`, `entries_fts`), nothing is in `refused`, the answer's sentence says the rows were removed,
        and the neighbour's committed note and its rows, every earlier row and the Studio's git history are kept.
        Argus's reading of the writer's two guards, not an observation, predicts the removal passes: where it is
        refused, that refusal is the finding."""
        root, case = self.s.root, "one birth, the neighbour's note committed"
        self.s.restore()
        note = root / self.NEIGHBOUR_NOTE
        if note.exists() or any(self._every_line_of(self.NEIGHBOUR).values()):
            raise AssertionError("FIXTURE DID NOT PLANT: the invented uid is already in the Studio")
        self.addCleanup(self._put_back_git, self._git_bytes())
        note_text = self.s.built_state[self.NEIGHBOUR_MODEL][0].decode("utf-8").replace("fc0800000001", self.NEIGHBOUR)
        env, message = self.s.env(), "a neighbour's note, committed in the window"
        write = "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')"
        before = self._uids_in_the_index()
        commits_before = int(self.s.git("rev-list", "--count", "HEAD").stdout.strip())
        happened, wrote = [], {}
        real = self.route2.mint_one

        def mint_one(*args, **kwargs):
            if happened:
                raise RuntimeError("injected by the test: after the first mint, a neighbour having committed")
            happened.append(real(*args, **kwargs))
            a = subprocess.run([sys.executable, "-c", write, str(note), note_text], env=env,
                               capture_output=True, text=True)
            b = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", self.NEIGHBOUR)
            added = self.s.git("add", self.NEIGHBOUR_NOTE)
            committed = self.s.git("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c",
                                   "commit.gpgsign=false", "commit", "-q", "-m", message)
            wrote.update(note=a.returncode, only=b.returncode,
                         only_said=((b.stdout + b.stderr).strip().splitlines() or [""])[-1][:200],
                         added=added.returncode, committed=committed.returncode, rows=self._every_line_of(self.NEIGHBOUR),
                         clean=self.s.git("status", "--porcelain", "--", self.NEIGHBOUR_NOTE).stdout.strip() == "")
            return happened[-1]
        with mock.patch.object(self.route2, "mint_one", mint_one):
            answer = self._apply()
        sys.stderr.write(f"\nSECOND WRITER ({case}): the neighbour in the window {json.dumps(wrote)}\n"
                         f"THE ANSWER ({case}):\n{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n"
                         f"AFTER ({case}): neighbour lines {self._every_line_of(self.NEIGHBOUR)}, note on disk "
                         f"{note.exists()}\n")
        if len(happened) != 1:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the failure did not come after the first mint ({case})")
        one_line = {"jsonl": 1, "entries": 1, "entries_fts": 1}
        if (wrote.get("note"), wrote.get("only"), wrote.get("added"), wrote.get("committed"), wrote.get("clean")) != \
                (0, 0, 0, 0, True) or {k: v for k, v in (wrote.get("rows") or {}).items() if k in one_line} != one_line:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's note, row and commit in the window ({case}): "
                                 f"{wrote}")
        # PRESERVATION: the neighbour's committed note and rows, every earlier row, and the git history
        self.assertTrue(note.exists(), f"the neighbour's committed note was removed by the failed apply ({case})")
        self.assertEqual(note.read_text(encoding="utf-8"), note_text, f"the neighbour's committed note was changed ({case})")
        self.assertEqual(self._every_line_of(self.NEIGHBOUR), wrote["rows"],
                         f"the neighbour's index lines written during the failed apply were lost or changed ({case})")
        self.assertEqual((int(self.s.git("rev-list", "--count", "HEAD").stdout.strip()),
                          self.s.git("log", "-1", "--format=%s").stdout.strip(),
                          self.s.git("status", "--porcelain", "--", self.NEIGHBOUR_NOTE).stdout.strip()),
                         (commits_before + 1, message, ""),
                         f"the Studio's git history or the neighbour's committed note changed during the cleanup ({case})")
        # THE ANSWER: a refusal that put the files back, the index kept from the sealed writer, one birth removed
        refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
        # restored is false as in the sibling case above (the neighbour's note and the index files the sealed writer
        # wrote are not the run's to put back: `unrestored` names them), and no journaled file is in conflict
        self.assertEqual((answer.get("status"), answer.get("restored"), answer.get("conflicts")), ("REFUSED", False, []),
                         f"a failed apply after the first mint was not a refusal with restored false and no conflict "
                         f"({case}): {refusal.get('cause')}")
        self.assertIn(self.NEIGHBOUR_NOTE, answer.get("unrestored") or [],
                      f"the answer does not name the neighbour's note as left as it was found ({case}): "
                      f"{answer.get('unrestored')}")
        self.assertEqual(index.get("put_back"), "sealed-writer",
                         f"the index was put back from the journal although the neighbour's row moved ({case}): {index}")
        self.assertIn(self.NEIGHBOUR, index.get("moved") or [],
                      f"the answer does not name the uid whose row moved outside the run's chain ({case}): {index}")
        minted = answer.get("minted") or []
        self.assertEqual(len(minted), 1, f"the answer does not name the one record the run minted ({case}): {minted}")
        birth = minted[0]
        self.assertEqual(index.get("removed"), [birth],
                         f"the answer does not name exactly the one birth as removed ({case}): {index.get('removed')}")
        self.assertEqual(index.get("refused"), [],
                         f"the cleanup of the one birth was refused by the sealed writer ({case}): {index.get('refused')}")
        # THE BIRTH: off the disk and on no surface; then every earlier row still there, and nothing else
        self.assertEqual(list((root / "vault" / "files").glob(f"*{birth}.md")), [], f"the birth was left on disk ({case})")
        self.assertEqual(self._every_line_of(birth), {"jsonl": 0, "entries": 0, "entries_fts": 0, "edges": 0},
                         f"the run's own birth still has rows after a cleanup the sealed writer accepted ({case}): "
                         f"{self._every_line_of(birth)}")
        after = self._uids_in_the_index()
        self.assertEqual({surface: sorted(after[surface]) for surface in after},
                         {surface: sorted(before[surface] | {self.NEIGHBOUR}) for surface in before},
                         f"the index now holds other rows than the start's and the neighbour's ({case})")
        self.assertIn(f"the sealed writer removed the rows of the record(s) this run minted ({birth})",
                      refusal.get("cause", ""), f"the refusal's sentence does not say the birth's rows were removed ({case})")
        self.assertIn(self.NEIGHBOUR, refusal.get("cause", ""), f"the refusal's sentence does not name the uid whose "
                                                                f"row moved ({case})")
        self._assert_births_cleaned_or_said(answer, case)

    # ---- several births, one batch (task f01575d7f205, job 18; Argus A216's 3237): job 17's window with two births ----
    def test_two_births_after_the_second_mint_are_removed_in_one_batch_when_the_neighbours_note_is_committed(self):
        """Job 17's window with SEVERAL births: the run has minted its second record, the neighbour wrote a note,
        refreshed its row and COMMITTED it, and the third mint fails. Every mint comes before any write, so nothing is
        put back and the sealed writer is asked once, for both births. One `--remove` per uid is refused here (each
        birth's absent file is a change outside the other's projection); the one batch removes both: no birth has a
        line on any surface, `removed` names every birth, nothing is refused, no per-uid command is printed, and the
        neighbour's committed note, its rows, every earlier row and the git history are kept."""
        root, case = self.s.root, "two births, the neighbour's note committed"
        self.s.restore()
        note = root / self.NEIGHBOUR_NOTE
        if note.exists() or any(self._every_line_of(self.NEIGHBOUR).values()):
            raise AssertionError("FIXTURE DID NOT PLANT: the invented uid is already in the Studio")
        self.addCleanup(self._put_back_git, self._git_bytes())
        note_text = self.s.built_state[self.NEIGHBOUR_MODEL][0].decode("utf-8").replace("fc0800000001", self.NEIGHBOUR)
        env, message = self.s.env(), "a neighbour's note, committed in the window"
        write = "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')"
        before = self._uids_in_the_index()
        commits_before = int(self.s.git("rev-list", "--count", "HEAD").stdout.strip())
        happened, wrote = [], {}
        real = self.route2.mint_one

        def mint_one(*args, **kwargs):
            if len(happened) == 2:
                raise RuntimeError("injected by the test: the third mint, after a neighbour having committed")
            happened.append(real(*args, **kwargs))
            if len(happened) == 2:
                a = subprocess.run([sys.executable, "-c", write, str(note), note_text], env=env,
                                   capture_output=True, text=True)
                b = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", self.NEIGHBOUR)
                added = self.s.git("add", self.NEIGHBOUR_NOTE)
                committed = self.s.git("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c",
                                       "commit.gpgsign=false", "commit", "-q", "-m", message)
                wrote.update(note=a.returncode, only=b.returncode, added=added.returncode,
                             committed=committed.returncode, rows=self._every_line_of(self.NEIGHBOUR),
                             clean=self.s.git("status", "--porcelain", "--", self.NEIGHBOUR_NOTE).stdout.strip() == "")
            return happened[-1]
        with mock.patch.object(self.route2, "mint_one", mint_one):
            answer = self._apply()
        sys.stderr.write(f"\nSECOND WRITER ({case}): the neighbour in the window {json.dumps(wrote)}\n"
                         f"THE ANSWER ({case}):\n{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if len(happened) != 2:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the failure did not come at the third mint ({case})")
        one_line = {"jsonl": 1, "entries": 1, "entries_fts": 1}
        if (wrote.get("note"), wrote.get("only"), wrote.get("added"), wrote.get("committed"), wrote.get("clean")) != \
                (0, 0, 0, 0, True) or {k: v for k, v in (wrote.get("rows") or {}).items() if k in one_line} != one_line:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's note, row and commit in the window ({case}): "
                                 f"{wrote}")
        refusal, index, minted = answer.get("refusal") or {}, answer.get("index") or {}, answer.get("minted") or []
        self.assertEqual(len(minted), 2, f"the answer does not name the two records the run minted ({case}): {minted}")
        # THE WORLD FIRST: no birth has a line on any surface, none is left on disk
        lines = {born: self._every_line_of(born) for born in minted}
        still = {born: rows for born, rows in lines.items() if any(rows.values())}
        self.assertEqual(still, {}, f"a birth the run minted still has rows on a surface after its cleanup ({case}): "
                                    f"{still}")
        self.assertEqual([b for b in minted if list((root / "vault" / "files").glob(f"*{b}.md"))], [],
                         f"a birth was left on disk ({case})")
        # PRESERVATION: the neighbour's committed note and rows, every earlier row, and the git history
        self.assertTrue(note.exists() and note.read_text(encoding="utf-8") == note_text,
                        f"the neighbour's committed note was removed or changed by the failed apply ({case})")
        self.assertEqual(self._every_line_of(self.NEIGHBOUR), wrote["rows"],
                         f"the neighbour's index lines written during the failed apply were lost or changed ({case})")
        self.assertEqual((int(self.s.git("rev-list", "--count", "HEAD").stdout.strip()),
                          self.s.git("log", "-1", "--format=%s").stdout.strip(),
                          self.s.git("status", "--porcelain", "--", self.NEIGHBOUR_NOTE).stdout.strip()),
                         (commits_before + 1, message, ""),
                         f"the Studio's git history or the neighbour's committed note changed during the cleanup ({case})")
        after = self._uids_in_the_index()
        self.assertEqual({surface: sorted(after[surface]) for surface in after},
                         {surface: sorted(before[surface] | {self.NEIGHBOUR}) for surface in before},
                         f"the index now holds other rows than the start's and the neighbour's ({case})")
        # THE ANSWER: a refusal that put the files back, ONE batch for every birth, nothing refused, no per-uid command
        self.assertEqual((answer.get("status"), answer.get("restored"), answer.get("conflicts")), ("REFUSED", False, []),
                         f"a failed apply at the third mint was not a refusal with restored false and no conflict "
                         f"({case}): {refusal.get('cause')}")
        self.assertEqual(index.get("put_back"), "sealed-writer",
                         f"the index was put back from the journal although the neighbour's row moved ({case}): {index}")
        self.assertEqual(sorted(index.get("removed") or []), sorted(minted),
                         f"the answer does not name every birth as removed, once ({case}): {index.get('removed')}")
        self.assertEqual(index.get("refused"), [],
                         f"the batch removal of the births was refused by the sealed writer ({case}): "
                         f"{index.get('refused')}")
        self.assertIn(f"the sealed writer removed the rows of the record(s) this run minted "
                      f"({', '.join(index.get('removed') or [])})", refusal.get("cause", ""),
                      f"the refusal's sentence does not say the births' rows were removed ({case})")
        for name in ("cause", "way_forward"):
            command = re.search(r"--remove\s+\S+", refusal.get(name, ""))
            self.assertIsNone(command, f"the answer prints a per-uid removal command ({case}): "
                                       f"{command.group(0) if command else ''!r}")
        self._assert_births_cleaned_or_said(answer, case)

    # ---- the corner, said as it is (task f01575d7f205, job 18): a record put back outside a governed home ----
    def test_the_corner_says_the_births_rows_remain_quotes_the_writer_and_prints_no_remove_command(self):
        """The limit's state with the record that has no row COMMITTED before the run (so nothing is uncommitted),
        three births, and records put back that sit outside a governed home, where no targeted refresh reaches and the
        sealed writer's batch removal is refused as semantic inputs changed outside the removed projection. The answer
        says what is true: the births' files are gone, their rows remain in the index on every surface, the sealed
        writer's own last line is quoted, the records it could not re-derive carry its remedy with the word that it
        may ask a person to adjudicate, and no per-uid `--remove` command is printed anywhere. The committed record
        and its row are kept."""
        root, case = self.s.root, "the corner, committed"
        self.s.restore()
        note = root / self.UNINDEXED_NOTE
        if note.exists() or any(self._rows_of(self.UNINDEXED).values()):
            raise AssertionError("FIXTURE DID NOT PLANT: the invented uid is already in the Studio")
        self.addCleanup(self._put_back_git, self._git_bytes())
        note.write_text(self.s.built_state[self.UNINDEXED_MODEL][0].decode("utf-8")
                        .replace("fc0800000091", self.UNINDEXED).replace("Odile Brask", "A record with no row"),
                        encoding="utf-8")
        planted = note.read_bytes()
        added = self.s.git("add", self.UNINDEXED_NOTE)
        committed = self.s.git("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c",
                               "commit.gpgsign=false", "commit", "-q", "-m", "a record with no row, committed")
        if (added.returncode, committed.returncode, self.route2.dirty_files(root)) != (0, 0, []):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the record committed and the tree clean: {added.stderr} "
                                 f"{committed.stderr} {self.route2.dirty_files(root)}")
        registered, real_register = [], self.route2.register

        def register(root_, changed):
            out = real_register(root_, changed)
            registered.append({"writer": out.get("writer"), "rows": self._rows_of(self.UNINDEXED)})
            return out
        with mock.patch.object(self.route2, "register", register), \
                mock.patch.object(self.route2, "mapping_failure", lambda check: "injected by the test: at the mapping check"):
            answer = self._apply()
        sys.stderr.write(f"\nTHE CORNER, REGISTER: {json.dumps(registered)}\n"
                         f"THE ANSWER ({case}):\n{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if len(registered) != 1 or registered[0]["writer"] != "full-rebuild" or not registered[0]["rows"]["jsonl"]:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the run's own register did not fall to the full rebuild and "
                                 f"write the row of the committed record: {registered}")
        refusal, index, minted = answer.get("refusal") or {}, answer.get("index") or {}, answer.get("minted") or []
        self.assertEqual(len(minted), 3, f"the run did not mint its three records before register ({case}): {minted}")
        for name in ("cause", "way_forward"):
            command = re.search(r"--remove\s+\S+", refusal.get(name, ""))
            self.assertIsNone(command, f"the answer prints a per-uid removal command ({case}): "
                                       f"{command.group(0) if command else ''!r}")
        self.assertEqual((answer.get("status"), answer.get("restored"), answer.get("conflicts")), ("REFUSED", False, []),
                         f"the corner was not a refusal with restored false and no conflict ({case}): {refusal.get('cause')}")
        # THE WORLD: the committed record and its row kept; the births' files gone and their rows still on every surface
        self.assertTrue(note.exists() and note.read_bytes() == planted,
                        f"the committed record, which the run did not mint, was removed or changed ({case})")
        self.assertEqual(self._rows_of(self.UNINDEXED), registered[0]["rows"],
                         f"the committed record's row was removed or changed ({case})")
        self.assertEqual([b for b in minted if list((root / "vault" / "files").glob(f"*{b}.md"))], [],
                         f"a birth was left on disk ({case})")
        gone = [born for born in minted if not all(self._every_line_of(born)[k] for k in ("jsonl", "entries", "entries_fts"))]
        self.assertEqual(gone, [], f"a birth's rows are gone from a surface although the sealed writer refused the "
                                   f"removal, or the answer's claim that they remain is untested ({case}): {gone}")
        # THE ANSWER: removed nothing; ONE batch refused for every birth, no command of ours, the writer's own words
        self.assertEqual(index.get("removed") or [], [], f"the answer reports a removal the world does not show ({case})")
        batch = [r for r in index.get("refused") or [] if r.get("batch")]
        self.assertEqual([sorted(r.get("uids") or []) for r in batch], [sorted(minted)],
                         f"the births' removal was not refused as ONE batch for every birth ({case}): {index.get('refused')}")
        self.assertEqual(batch[0].get("commands") or [], [], f"the refused batch carries a command of ours ({case})")
        cause = refusal.get("cause", "")
        self.assertIn("their files are gone and their rows are still in the index", cause,
                      f"the sentence does not say the births' rows remain ({case})")
        self.assertIn((batch[0].get("said") or "no diagnostic").splitlines()[-1], cause,
                      f"the sentence does not quote the sealed writer's own last line ({case})")
        said = batch[0].get("said") or ""
        self.assertTrue(said.startswith(("[", "…")) and len(said) <= 400,
                        f"the quoted writer's words begin mid-word, or are not bounded, with no ellipsis marking the "
                        f"cut ({case}): {said[:60]!r} ({len(said)} characters)")
        outside = [r for r in index.get("refused") or [] if r.get("asked") is False]
        self.assertTrue(outside and "may itself ask a person to adjudicate" in cause,
                        f"the records put back outside a governed home do not carry the sealed writer's remedy with "
                        f"the word that it may ask for a person's adjudication ({case}): {index.get('refused')}")
        self._assert_births_cleaned_or_said(answer, case)

    # ---- the reorder, proved alone (task f01575d7f205, job 19; Argus A216's 3270): a LATE failure ----
    def test_a_late_failure_with_every_put_back_record_in_a_governed_home_passes_the_batch_because_the_refresh_ran_first(self):
        """The reorder of job 18, with nothing else to explain it. Corin only (Brackwater's old record sits outside a
        governed home, and so does the journal note that references Ada), so every indexed record the run puts back
        resolves inside one: Corin's old record and the interaction that names him; the failure comes at
        the mapping check, AFTER `register` has re-derived their rows from the new bytes, so once the restore puts the
        old bytes back the index holds rows that no longer match the files; and the neighbour wrote a note, refreshed
        its row and COMMITTED it in that window. The sealed writer refuses a removal while a put-back record's row is
        stale (a change outside the removed projection): the batch passes only because the targeted refresh of those
        records ran first. The answer names the refreshed records and the removed births, nothing is refused, and the
        neighbour's committed note, its rows, every earlier row and the git history are kept."""
        root, case = self.s.root, "a late failure, every put-back record in a governed home"
        self.s.restore()
        note = root / self.NEIGHBOUR_NOTE
        if note.exists() or any(self._every_line_of(self.NEIGHBOUR).values()):
            raise AssertionError("FIXTURE DID NOT PLANT: the invented uid is already in the Studio")
        self.addCleanup(self._put_back_git, self._git_bytes())
        note_text = self.s.built_state[self.NEIGHBOUR_MODEL][0].decode("utf-8").replace("fc0800000001", self.NEIGHBOUR)
        env, message = self.s.env(), "a neighbour's note, committed at the mapping check"
        write = "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')"
        manifest = {**GOOD_MANIFEST, "batch": {**GOOD_MANIFEST["batch"], "run": "harbour-late"},
                    "conversions": [e for e in GOOD_MANIFEST["conversions"] if e["key"] == "corin"]}
        before = self._uids_in_the_index()
        commits_before = int(self.s.git("rev-list", "--count", "HEAD").stdout.strip())
        happened, wrote = [], {}

        def mapping_failure(check):
            happened.append(check["ok"])
            a = subprocess.run([sys.executable, "-c", write, str(note), note_text], env=env,
                               capture_output=True, text=True)
            b = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", self.NEIGHBOUR)
            added = self.s.git("add", self.NEIGHBOUR_NOTE)
            committed = self.s.git("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c",
                                   "commit.gpgsign=false", "commit", "-q", "-m", message)
            wrote.update(note=a.returncode, only=b.returncode,
                         only_said=((b.stdout + b.stderr).strip().splitlines() or [""])[-1][:200],
                         added=added.returncode, committed=committed.returncode, rows=self._every_line_of(self.NEIGHBOUR),
                         clean=self.s.git("status", "--porcelain", "--", self.NEIGHBOUR_NOTE).stdout.strip() == "")
            return "injected by the test: at the mapping check, a neighbour having committed"
        with mock.patch.object(self.route2, "mapping_failure", mapping_failure):
            answer = self.route2.apply(root, self.s.manifest(manifest))
        sys.stderr.write(f"\nSECOND WRITER ({case}): the neighbour in the window {json.dumps(wrote)}\n"
                         f"THE ANSWER ({case}):\n{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if len(happened) != 1:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the mapping check was not reached once ({case})")
        one_line = {"jsonl": 1, "entries": 1, "entries_fts": 1}
        if (wrote.get("note"), wrote.get("only"), wrote.get("added"), wrote.get("committed"), wrote.get("clean")) != \
                (0, 0, 0, 0, True) or {k: v for k, v in (wrote.get("rows") or {}).items() if k in one_line} != one_line:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's note, row and commit in the window ({case}): "
                                 f"{wrote}")
        refusal, index, minted = answer.get("refusal") or {}, answer.get("index") or {}, answer.get("minted") or []
        outside = [r for r in index.get("refused") or [] if r.get("asked") is False]
        if len(minted) != 1 or outside or not {CORIN, INTERACTION} <= set(index.get("refreshed") or []):
            raise AssertionError(f"FIXTURE DID NOT PLANT: one birth, no put-back record outside a governed home, and "
                                 f"Corin's old record and the interaction re-derived ({case}): minted {minted}, "
                                 f"outside {outside}, refreshed {index.get('refreshed')}")
        # THE WORLD FIRST: no birth has a line on any surface, none is left on disk
        lines = {born: self._every_line_of(born) for born in minted}
        still = {born: rows for born, rows in lines.items() if any(rows.values())}
        self.assertEqual(still, {}, f"a birth the run minted still has rows on a surface after a late failure's "
                                    f"cleanup ({case}): {still}; the answer: removed {index.get('removed')}, refused "
                                    f"{index.get('refused')}")
        self.assertEqual([b for b in minted if list((root / "vault" / "files").glob(f"*{b}.md"))], [],
                         f"a birth was left on disk ({case})")
        # PRESERVATION: the neighbour's committed note and rows, every earlier row, and the git history
        self.assertTrue(note.exists() and note.read_text(encoding="utf-8") == note_text,
                        f"the neighbour's committed note was removed or changed by the failed apply ({case})")
        self.assertEqual(self._every_line_of(self.NEIGHBOUR), wrote["rows"],
                         f"the neighbour's index lines written during the failed apply were lost or changed ({case})")
        self.assertEqual((int(self.s.git("rev-list", "--count", "HEAD").stdout.strip()),
                          self.s.git("log", "-1", "--format=%s").stdout.strip(),
                          self.s.git("status", "--porcelain", "--", self.NEIGHBOUR_NOTE).stdout.strip()),
                         (commits_before + 1, message, ""),
                         f"the Studio's git history or the neighbour's committed note changed during the cleanup ({case})")
        after = self._uids_in_the_index()
        self.assertEqual({surface: sorted(after[surface]) for surface in after},
                         {surface: sorted(before[surface] | {self.NEIGHBOUR}) for surface in before},
                         f"the index now holds other rows than the start's and the neighbour's ({case})")
        # THE ANSWER: refreshed first, then every birth removed in one batch, nothing refused
        self.assertEqual((answer.get("status"), answer.get("restored"), answer.get("conflicts")), ("REFUSED", False, []),
                         f"a late failure was not a refusal with restored false and no conflict ({case}): "
                         f"{refusal.get('cause')}")
        self.assertEqual(index.get("put_back"), "sealed-writer",
                         f"the index was put back from the journal although the neighbour's row moved ({case}): {index}")
        self.assertEqual(sorted(index.get("removed") or []), sorted(minted),
                         f"the answer does not name every birth as removed, once ({case}): {index.get('removed')}")
        self.assertEqual(index.get("refused"), [], f"the cleanup was refused by the sealed writer ({case}): "
                                                   f"{index.get('refused')}")
        cause = refusal.get("cause", "")
        self.assertIn(f"it re-derived the rows of the record(s) this run put back ({', '.join(index['refreshed'])})", cause,
                      f"the refusal's sentence does not say which records were re-derived ({case})")
        self.assertIn(f"the sealed writer removed the rows of the record(s) this run minted "
                      f"({', '.join(index.get('removed') or [])})", cause,
                      f"the refusal's sentence does not say the births' rows were removed ({case})")
        self._assert_births_cleaned_or_said(answer, case)

    @staticmethod
    def _asked_of_the_writer(index: dict) -> set:
        """The births the run asked the sealed writer to remove, in its ONE batch: the uids the answer reports
        removed, and the uids of the refused entry marked `batch` (task f01575d7f205, job 18)."""
        return set(index.get("removed") or []) | {uid for r in index.get("refused") or [] if r.get("batch")
                                                   for uid in r.get("uids") or []}

    def _assert_births_cleaned_or_said(self, answer: dict, case: str) -> None:
        """Each birth off the disk; the run's own births, and only they, asked of the sealed writer in ONE batch;
        a birth whose row is still in the index is the batch's refusal, said with the writer's own last line and
        NO command of ours; a refused refresh of records put back is said by uid with the command that finishes it
        once the uncommitted files are committed or set aside; records it could not re-derive carry the writer's
        own remedy and the word that it may ask a person to adjudicate; and no per-uid `--remove` command is
        printed anywhere (the writer's own `[rebuild --remove-batch]` tag, inside the words it is quoted in, aside)."""
        root, refusal, index = self.s.root, answer.get("refusal") or {}, answer.get("index") or {}
        cause, minted = refusal.get("cause", ""), answer.get("minted") or []
        left = [born for born in minted if list((root / "vault" / "files").glob(f"*{born}.md"))]
        self.assertEqual(left, [], f"a record the run minted was left on disk ({case}): {left}")
        refused = index.get("refused") or []
        batch = [r for r in refused if r.get("batch")]
        self.assertLessEqual(len(batch), 1, f"the births' removal was asked more than once ({case}): {batch}")
        asked = self._asked_of_the_writer(index)
        self.assertEqual(asked, set(minted), f"the run asked the sealed writer to remove rows that are not exactly "
                                             f"its own births ({case}): {sorted(asked)}")
        refused_births = {uid for r in batch for uid in r.get("uids") or []}
        for born in minted:
            if any(self._rows_of(born).values()):
                self.assertIn(born, refused_births, f"the run's own birth {born} is still in the index and the answer "
                                                    f"does not say the sealed writer refused its removal ({case})")
            else:
                self.assertIn(born, index.get("removed") or [], f"the sealed writer removed the row of {born} but "
                                                                f"the answer does not say so ({case})")
        for r in refused:
            unsaid = [uid for uid in r.get("uids") or [] if uid not in cause]
            self.assertEqual(unsaid, [], f"a refused cleanup's uids are not named in the refusal's sentence ({case})")
            if r.get("batch"):
                last = (r.get("said") or "no diagnostic").splitlines()[-1]
                self.assertEqual(r.get("commands") or [], [], f"the refused batch carries a command of ours ({case}): "
                                                              f"{r.get('commands')}")
                self.assertIn(last, cause, f"the refusal's sentence does not quote the sealed writer's own last line "
                                           f"({case}): {last!r}")
            elif r.get("asked", True):
                self.assertTrue(r.get("commands") and all(c in cause for c in r["commands"])
                                and "committed or set aside" in cause,
                                f"a refused refresh's finishing command is not printed in the refusal's sentence "
                                f"({case}): {r.get('commands')}")
            else:
                self.assertTrue(r.get("commands") and all(c in cause for c in r["commands"])
                                and "may itself ask a person to adjudicate" in cause,
                                f"the records the run could not re-derive do not carry the sealed writer's remedy "
                                f"and the word that it may ask for a person's adjudication ({case}): "
                                f"{r.get('commands')}")
        for name in ("cause", "way_forward"):
            command = re.search(r"--remove\s+\S+", refusal.get(name, ""))
            self.assertIsNone(command, f"a per-uid removal command is printed in the {name} ({case}): "
                                       f"{command.group(0) if command else ''!r}")
        self._assert_commands_printed_whole(answer, case)

    def _assert_commands_printed_whole(self, answer: dict, case: str) -> None:
        """Every finishing command a refused cleanup carries is the intended argv (the sealed writer's `--only` of
        one of that cleanup's uids, or its full rebuild ending in exactly `.`; never a `--remove`), and every command
        printed in the refusal's sentence and its way forward, read as the run of tokens from where it starts to
        where its quoting ends, is exactly one of them: a full stop can never join a command's last argument."""
        refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
        tool = "python3 vault/tools/tropo-rebuild-index.py"
        intended = []
        for r in index.get("refused") or []:
            for command in r.get("commands") or []:
                argv = command.split()
                tail = argv[2:]
                self.assertTrue(argv[:2] == tool.split() and (tail == ["--apply", "--vault-path", "."] or (
                    len(tail) == 2 and tail[0] == "--only" and tail[1] in (r.get("uids") or []))),
                    f"a refused cleanup's command is not the intended argv ({case}): {command!r}")
                intended.append(argv)
        for name in ("cause", "way_forward"):
            text, at, printed = refusal.get(name, ""), 0, []
            while text.find(tool, at) >= 0:
                start = text.find(tool, at)
                end = text.find("`", start)
                printed.append(text[start:end if end >= 0 else len(text)].split())
                at = start + len(tool)
            for argv in printed:
                self.assertIn(argv, intended, f"a command printed in the {name} does not end where it should ({case}): "
                                              f"{' '.join(argv)[:200]!r}")
            missing = [argv for argv in intended if argv not in printed]
            self.assertEqual(missing, [], f"a refused cleanup's command is not printed in the {name} ({case})")

    # ---- a neighbour's refresh of a body only (Metis G153's non-author mutants j10 and j3): a sentence appended to
    # a record's body and its row refreshed with `--only` moves its FTS line and not its JSON-lines row (the row's
    # `_fm_sha256` hashes the front matter only). ----
    SEARCH_LINE = "A sentence a neighbour added while the conversion was running."
    #: (case, the window, the file the neighbour edits, its uid)
    REFRESH_CASES = (
        ("a body outside the run's chain, after the first mint", "after the first mint",
         "vault/files/odile-brask-note-fc0800000091.md", "fc0800000091"),
        ("a body the run itself re-pointed, at the mapping check", "at the mapping check",
         "vault/files/call-ada-about-the-survey-fc0800000040.md", "fc0800000040"),
    )

    def _search_line(self, uid: str) -> str:
        """The `entries_fts` body of `uid` now (read immutable), or ''."""
        con = sqlite3.connect(f"{(self.s.root / 'vault' / '00-index.sqlite').as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            row = con.execute("SELECT body FROM entries_fts WHERE uid = ?", (uid,)).fetchone()
            return row[0] if row else ""
        finally:
            con.close()

    def _authored_row(self, uid: str) -> list:
        """The JSON-lines rows of `uid` as the indexer's reader derives them (the index's derived keys left out)."""
        derived = _lib("people_index").INDEX_DERIVED_KEYS
        return sorted(json.dumps({k: v for k, v in json.loads(line).items() if k not in derived}, sort_keys=True)
                      for name in ("00-index.jsonl", "00-archive-index.jsonl")
                      for line in (self.s.root / "vault" / name).read_text(encoding="utf-8").splitlines()
                      if line.strip() and str(json.loads(line).get("uid")) == uid)

    def test_a_failing_apply_keeps_another_writers_refreshed_search_line(self):
        """A neighbour appends one sentence to a record's body and refreshes its row (`--only`) inside the window:
        (1) a record outside the run's chain, after the first mint: only the FTS comparison can see it (j10);
        (2) a file the run itself re-pointed, at the mapping check (after register): its uid is the run's own, so no
        index comparison sees it, and only the file conflict keeps the index from being put back from bytes (j3).
        Either way the neighbour's sentence stays in the file and in search, and the answer says so."""
        root, env = self.s.root, self.s.env()
        append = ("import sys, pathlib; p = pathlib.Path(sys.argv[1]); "
                  "p.write_text(p.read_text(encoding='utf-8') + sys.argv[2] + chr(10), encoding='utf-8')")
        for case, step, rel, uid in self.REFRESH_CASES:
            with self.subTest(neighbour=case):
                self.s.restore()
                if self.SEARCH_LINE in self._search_line(uid) or self.SEARCH_LINE in self.s.read(rel):
                    raise AssertionError(f"FIXTURE DID NOT PLANT: the sentence is already there ({case})")
                happened, wrote = [], {}

                def neighbour():
                    row_before = self._authored_row(uid)
                    c = subprocess.run([sys.executable, "-c", append, str(root / rel), self.SEARCH_LINE], env=env,
                                       capture_output=True, text=True)
                    b = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", uid)
                    wrote.update(edit=c.returncode, only=b.returncode,
                                 only_said=((b.stdout + b.stderr).strip().splitlines() or [""])[-1][:300],
                                 searchable=self.SEARCH_LINE in self._search_line(uid),
                                 row_moved=self._authored_row(uid) != row_before)
                if step == "after the first mint":
                    real = self.route2.mint_one

                    def mint_one(*args, **kwargs):
                        if happened:
                            raise RuntimeError("injected by the test: after the first mint, a neighbour having written")
                        happened.append(real(*args, **kwargs))
                        neighbour()
                        return happened[-1]
                    patch = mock.patch.object(self.route2, "mint_one", mint_one)
                else:
                    def mapping_failure(check):
                        happened.append(check["ok"])
                        neighbour()
                        return "injected by the test: at the mapping check, a neighbour having written"
                    patch = mock.patch.object(self.route2, "mapping_failure", mapping_failure)
                with patch:
                    answer = self._apply()
                sys.stderr.write(f"\nA BODY REFRESH ({case}): the neighbour in the window {json.dumps(wrote)}\n"
                                 f"THE ANSWER ({case}):\n{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n"
                                 f"AFTER ({case}): searchable {self.SEARCH_LINE in self._search_line(uid)}, in the "
                                 f"file {self.SEARCH_LINE in self.s.read(rel)}\n")
                if len(happened) != 1:
                    raise AssertionError(f"FIXTURE DID NOT PLANT: the failure was not reached once ({case})")
                if (wrote.get("edit"), wrote.get("only"), wrote.get("searchable"), wrote.get("row_moved")) != \
                        (0, 0, True, False):
                    raise AssertionError(f"FIXTURE DID NOT PLANT: not a refreshed body-only change ({case}): {wrote}")
                # PRESERVATION
                self.assertIn(self.SEARCH_LINE, self._search_line(uid),
                              f"the neighbour's search line written during the failed apply was lost ({case})")
                self.assertIn(self.SEARCH_LINE, self.s.read(rel), f"the neighbour's sentence was overwritten by the "
                                                                  f"restore ({case})")
                # THE ANSWER
                refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
                self.assertEqual((answer.get("status"), answer.get("restored")), ("REFUSED", False),
                                 f"a failed apply with a second writer was not refused with restored false ({case}): "
                                 f"{refusal.get('cause')}")
                self.assertEqual(answer.get("conflicts"), [] if step == "after the first mint" else [rel],
                                 f"the answer does not name exactly the files the other writer changed ({case}): "
                                 f"{answer.get('conflicts')}")
                self.assertEqual(index.get("put_back"), "sealed-writer",
                                 f"the index was put back from the journal although another writer had written it "
                                 f"({case}): {index}")
                if step == "after the first mint":
                    self.assertIn(uid, index.get("moved") or [], f"the answer does not name the uid whose search line "
                                                                 f"moved outside the run's chain ({case}): {index}")
                self._assert_births_cleaned_or_said(answer, case)

    # ---- THE LIMIT (Argus A215's ruling, evt 3126): ONE writer, `register` fallen to the sealed writer's full
    # rebuild, a Studio that holds a record with no row. The run's own full rebuild writes that record's row; the
    # row is not in the run's chain, so a failure after register takes the careful side: the index is NOT put back
    # from bytes (not byte-identical), the answer names the uid, and the row is kept. Pinned here by planting the
    # record before the run starts. ----
    UNINDEXED = "fc08000000ab"     # an invented uid in the fixture's range (asserted absent before use)
    UNINDEXED_NOTE = f"vault/files/a-record-with-no-row-{UNINDEXED}.md"
    UNINDEXED_MODEL = "vault/files/odile-brask-note-fc0800000091.md"      # a note that names no converted uid

    #: The index surfaces and seals whose bytes the limit's record shows at the start, after register, and after it.
    LIMIT_SEALS = ("vault/00-index.jsonl", "vault/00-archive-index.jsonl", "vault/00-index.sqlite",
                   ".tropo-studio/locks/index-surfaces.meta.json", ".tropo-studio/locks/index-surfaces.ratchet.json",
                   ".tropo-studio/dirty-counter.json", ".tropo-studio/shards/index-rebuild-run.json")

    def _seals(self) -> dict:
        return {rel: (hashlib.sha256((self.s.root / rel).read_bytes()).hexdigest()[:12]
                      if (self.s.root / rel).is_file() else None) for rel in self.LIMIT_SEALS}

    def test_the_limit_a_row_the_runs_own_full_rebuild_wrote_for_another_record_is_named_and_kept(self):
        """The reported corner (Metis G153 1896), no second writer: a record with no row exists before the run, the
        run's `register` falls to the sealed writer's full rebuild, which writes that row, and the apply fails at the
        mapping check. The careful side is pinned: refused with restored false, the uid named, the row and the record
        kept byte for byte (no foreign data discarded), each birth's cleanup done or its refusal said with its
        command. The record keeps the whole answer and the row, seal and file snapshots."""
        root, case = self.s.root, "the limit"
        self.s.restore()
        note = root / self.UNINDEXED_NOTE
        if note.exists() or any(self._rows_of(self.UNINDEXED).values()):
            raise AssertionError("FIXTURE DID NOT PLANT: the invented uid is already in the Studio")
        note.write_text(self.s.built_state[self.UNINDEXED_MODEL][0].decode("utf-8")
                        .replace("fc0800000091", self.UNINDEXED).replace("Odile Brask", "A record with no row"),
                        encoding="utf-8")
        planted = note.read_bytes()
        start = {"rows": self._rows_of(self.UNINDEXED), "seals": self._seals(), "files": self.s.snapshot()}
        registered, real_register = [], self.route2.register

        def register(root_, changed):
            out = real_register(root_, changed)
            registered.append({"writer": out.get("writer"), "refreshed": out.get("refreshed"),
                               "outside": out.get("outside"), "rows": self._rows_of(self.UNINDEXED),
                               "seals": self._seals()})
            return out
        with mock.patch.object(self.route2, "register", register), \
                mock.patch.object(self.route2, "mapping_failure", lambda check: "injected by the test: at the mapping check"):
            answer = self._apply()
        end = {"rows": self._rows_of(self.UNINDEXED), "seals": self._seals(), "files": self.s.snapshot()}
        births = {uid: self._rows_of(uid) for uid in answer.get("minted") or []}
        files = [f"{rel}: {str((start['files'].get(rel) or ('absent',))[-1])[:12]} -> "
                 f"{str((end['files'].get(rel) or ('absent',))[-1])[:12]}" for rel in _changed(start["files"], end["files"])]
        sys.stderr.write(f"\nTHE LIMIT, ROWS of {self.UNINDEXED}: at the start {start['rows']}, after register "
                         f"{[r['rows'] for r in registered]}, after the failure {end['rows']}; the births' rows after "
                         f"the failure {births}\nTHE LIMIT, REGISTER: "
                         f"{json.dumps([{k: v for k, v in r.items() if k != 'seals'} for r in registered])}\n"
                         f"THE LIMIT, SEALS (sha256[:12]): at the start {json.dumps(start['seals'])}; after register "
                         f"{json.dumps([r['seals'] for r in registered])}; after the failure {json.dumps(end['seals'])}\n"
                         f"THE LIMIT, FILES (stat-and-hash snapshot, .git included): {len(files)} differ from the "
                         f"start:\n  " + "\n  ".join(files) + "\n"
                         f"THE LIMIT, THE SEALED WRITER'S CLEANUP: {json.dumps((answer.get('index') or {}).get('refused'), indent=1)}\n"
                         f"THE ANSWER (the limit):\n{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if len(registered) != 1 or registered[0]["writer"] != "full-rebuild" or not registered[0]["rows"]["jsonl"]:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the run's own register did not fall to the full rebuild and "
                                 f"write the row of the record with no row: {registered}")
        refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
        self.assertEqual((answer.get("status"), answer.get("restored"), answer.get("conflicts")), ("REFUSED", False, []),
                         f"the limit was not a refusal with restored false and no conflict: {refusal.get('cause')}")
        self.assertEqual(index.get("put_back"), "sealed-writer",
                         f"the index was put back from the journal over a row the run's chain does not hold: {index}")
        self.assertIn(self.UNINDEXED, index.get("moved") or [],
                      f"the answer does not name the uid whose row moved outside the run's chain: {index}")
        self.assertIn(self.UNINDEXED, refusal.get("cause", ""), "the refusal's sentence does not name the uid whose "
                                                                 "row moved")
        self.assertTrue(note.exists() and note.read_bytes() == planted,
                        "the record with no row, which the run did not mint, was removed or changed")
        self.assertEqual(self._rows_of(self.UNINDEXED), registered[0]["rows"],
                         "the row of a record the run neither minted nor wrote was removed or changed")
        self.assertEqual(len(answer.get("minted") or []), 3, f"the run did not mint its three records before register: "
                                                             f"{answer.get('minted')}")
        self._assert_births_cleaned_or_said(answer, case)

    # ---- a Studio named through a link (task f01575d7f205, job 14 part B; Metis G153's 1929) ----
    def test_a_studio_named_through_a_link_converts_as_its_real_root_does(self):
        """The minter's seam refuses a Studio root whose last component is a symbolic link; the subprocess the cure
        replaced found its own real location, so a Studio named through a link was converted before the cure. The
        same conversion, on the real root and then (from the bytes as built again) on that root named through a link
        placed outside the Studio, gives the equivalent typed result: both applied, the same mapping (old uid, type,
        old path, and the new record's path with its new uid set aside), the same files re-pointed the same number of
        times, and new records equal but for their own uids."""
        root = self.s.root
        link = self.s.base / "studio-through-a-link"
        if os.path.lexists(link):
            link.unlink()
        os.symlink(root, link, target_is_directory=True)
        self.addCleanup(lambda: link.unlink() if link.is_symlink() else None)

        def typed(answer: dict) -> dict:
            minted = answer.get("minted") or []

            def plain(text: str) -> str:
                for at, uid in enumerate(minted):
                    text = text.replace(uid, f"<new {at}>")
                return text
            mapping = answer.get("mapping") or []
            return {"status": answer.get("status"),
                    "mapping": [[m["old"], m["type"], m["old_path"], plain(m["new_path"])] for m in mapping],
                    "repointed": answer.get("repointed"),
                    "records": [plain(self.s.read(m["new_path"])) for m in mapping]}
        real = self._apply()
        real_typed = typed(real) if real.get("status") == "APPLIED" else None
        self.s.restore()
        if not link.is_symlink() or link.resolve() != root.resolve():
            raise AssertionError(f"FIXTURE DID NOT PLANT: {link} is not a link to the Studio")
        linked = self.route2.apply(link, self.s.manifest(GOOD_MANIFEST))
        linked_typed = typed(linked) if linked.get("status") == "APPLIED" else None
        sys.stderr.write(f"\nTHROUGH A LINK: real root {real.get('status')} {json.dumps(real.get('refusal'), default=str)}; "
                         f"through {link} -> {root}: {linked.get('status')} {json.dumps(linked.get('refusal'), default=str)}\n"
                         f"THE TYPED RESULTS:\n{json.dumps({'real': real_typed, 'linked': linked_typed}, indent=1)}\n")
        if real_typed is None:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the conversion on the real root was refused: {real.get('refusal')}")
        self.assertEqual(linked.get("status"), "APPLIED", f"a conversion of a Studio named through a link was refused: "
                                                          f"{(linked.get('refusal') or {}).get('cause')}")
        self.assertEqual(linked_typed, real_typed, "a conversion through a link does not give the real root's typed result")

    # ---- the ownership repairs (task f01575d7f205; Metis G153's 1913 through Argus A215's 3157): a neighbour's edit
    # is never folded into the run's own write, and a `post` the run recorded when it wrote is never replaced at the
    # seal by the bytes found on disk. One pair per window; the birth's window (mint to fill) is held, not tested. ----
    def _neighbour_appends(self, rel: str) -> dict:
        """A real child process appends NEIGHBOUR_LINE to `rel`; the file is read just before and just after, in the
        window, so the neighbour's bytes cannot be confused with the run's own."""
        path = self.s.root / rel
        before = path.read_bytes()
        append = ("import sys, pathlib; p = pathlib.Path(sys.argv[1]); "
                  "p.write_text(p.read_text(encoding='utf-8') + sys.argv[2] + chr(10), encoding='utf-8')")
        proc = subprocess.run([sys.executable, "-c", append, str(path), self.NEIGHBOUR_LINE], env=self.s.env(),
                              capture_output=True, text=True)
        after = path.read_bytes()
        line = self.NEIGHBOUR_LINE.encode("utf-8")
        return {"exit": proc.returncode, "sha_before": hashlib.sha256(before).hexdigest()[:12],
                "sha_after": hashlib.sha256(after).hexdigest()[:12],
                "as_built_before": before == self.s.built_state.get(rel, (None,))[0],
                "superseded_before": b"superseded_by" in before,
                "line_added": line not in before and after == before + line + b"\n"}

    def test_a_neighbours_edit_before_the_re_point_reaches_the_file_is_refused_not_folded_in(self):
        """Window A: after the journal opens (right after the first mint, the existing injection point) and before
        the re-point reaches it, a neighbour appends a line to a re-point target. Reaching it, the run refuses
        `changed-underneath` naming the file; the line is still there; the answer is a refusal, `restored` false,
        the file named as a conflict. A failure is also planted at the mapping check, which the run never reaches
        while it checks: without the check the line is folded into the run's own write, and that failure's restore
        then writes the file's pre-image over it."""
        rel, case = THREE_REFERENCES["mutable"], "window A"
        happened, wrote = [], {}
        real = self.route2.mint_one

        def mint_one(*args, **kwargs):
            happened.append(real(*args, **kwargs))
            if len(happened) == 1:
                wrote.update(self._neighbour_appends(rel))
            return happened[-1]
        with mock.patch.object(self.route2, "mint_one", mint_one), \
                mock.patch.object(self.route2, "mapping_failure", lambda check: "injected by the test: at the mapping check"):
            answer = self._apply()
        sys.stderr.write(f"\nWINDOW A: the neighbour {json.dumps(wrote)}; the file now holds the line: "
                         f"{self.NEIGHBOUR_LINE in self.s.read(rel)}\nTHE ANSWER (window A):\n"
                         f"{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if not happened or (wrote.get("exit"), wrote.get("as_built_before"), wrote.get("line_added")) != (0, True, True):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's edit before the re-point: {wrote}")
        self.assertIn(self.NEIGHBOUR_LINE, self.s.read(rel),
                      "the neighbour's edit to a re-point target, made after the journal opened, was lost")
        refusal = answer.get("refusal") or {}
        self.assertEqual((answer.get("status"), refusal.get("code"), answer.get("restored"), answer.get("conflicts")),
                         ("REFUSED", "changed-underneath", False, [rel]),
                         f"the run did not refuse changed-underneath with the file as a conflict: {refusal.get('cause')}")
        self.assertIn(rel, refusal.get("cause", ""), "the refusal's sentence does not name the file another writer changed")
        self._assert_births_cleaned_or_said(answer, case)

    def test_a_neighbours_edit_just_before_the_seal_stops_a_later_rollback(self):
        """Window B: between the run's last write and the seal (inside the mapping check, the existing injection
        point: nothing the run writes comes after it), a neighbour appends a line to a file the run re-pointed. The
        run completes; `rollback` then refuses `edited-later` naming that file, writes nothing, and the line stays."""
        rel = THREE_REFERENCES["mutable"]
        wrote = {}
        real = self.route2.mapping_failure

        def mapping_failure(check):
            said = real(check)
            if said is None:
                wrote.update(self._neighbour_appends(rel))
            return said
        with mock.patch.object(self.route2, "mapping_failure", mapping_failure):
            answer = self._apply()
        if answer.get("status") != "APPLIED" or \
                (wrote.get("exit"), wrote.get("as_built_before"), wrote.get("line_added")) != (0, False, True):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's edit after the run's own write: {wrote}; "
                                 f"{answer.get('status')} {answer.get('refusal')}")
        before = self.s.snapshot()
        undone = self.route2.rollback(self.s.root, "harbour-1")
        sys.stderr.write(f"\nWINDOW B: the neighbour {json.dumps(wrote)}; the apply {answer.get('status')}; the file now "
                         f"holds the line: {self.NEIGHBOUR_LINE in self.s.read(rel)}\nTHE APPLY ANSWER (window B):\n"
                         f"{json.dumps(answer, sort_keys=True, default=str)}\nTHE ROLLBACK ANSWER (window B):\n"
                         f"{json.dumps(undone, indent=1, sort_keys=True, default=str)}\n")
        self.assertIn(self.NEIGHBOUR_LINE, self.s.read(rel),
                      "the neighbour's edit made just before the seal was overwritten by rollback")
        refusal = undone.get("refusal") or {}
        self.assertEqual((undone.get("status"), refusal.get("code"), refusal.get("files")), ("REFUSED", "edited-later", [rel]),
                         f"rollback over an edit made just before the seal was not refused naming the file: {refusal}")
        self.assertIn(rel, refusal.get("cause", ""), "the rollback's refusal does not name the file")
        self.assertEqual(_differences(before, self.s.snapshot()), [], "a refused rollback wrote something")

    # ---- two states the fixture as built never reaches (Talos T115's reading for T115's mA1, mW3 and mB1): a file the
    # run writes twice (an old record that is also a re-point target: superseded, then re-pointed), and a journaled
    # file the run never writes (a re-point target that becomes an evidence record once a new record cites it). ----
    TWICE = "vault/files/corin-vell-fc0800000003.md"     # an old record (a typed person: never an evidence record)
    TWICE_LINE = f"Works the survey with Ada Quillfeather ({ADA}).\n"   # a mutable reference to another old uid
    CITED = "fc08000000ac"                               # an invented uid in the fixture's range (asserted absent)
    CITED_NOTE = f"vault/files/a-cited-note-{CITED}.md"

    def _writes_of(self, rel: str) -> int:
        """How many times the completed run's journal says it wrote `rel`."""
        journal = json.loads(self.s.read(".tropo-studio/conversion-runs/harbour-1/journal.json"))
        return sum(1 for step in journal["steps"] if step.get("step") == "write" and step.get("path") == rel)

    def test_a_file_the_run_writes_twice_is_checked_against_its_own_first_write(self):
        """An old record that is also a re-point target (a line naming another converted uid is put in it before the
        run, so the tree is dirty and --allow-dirty is named) is written twice: superseded, then re-pointed. (1) With
        one writer the second write is checked against the run's own first write and the run applies. (2) A neighbour
        appends a line between the two writes (at the start of the re-point, the existing injection point): reaching
        the file, the run refuses `changed-underneath` naming it, and the line is still there. A mapping-check failure
        is also planted, which the run never reaches while it checks."""
        rel = self.TWICE
        for case in ("one writer", "a neighbour between the two writes"):
            with self.subTest(case=case):
                self.s.restore()
                path = self.s.root / rel
                path.write_bytes(self.s.built_state[rel][0] + self.TWICE_LINE.encode("utf-8"))
                if case == "one writer":
                    answer = self._apply(allow_dirty=True)
                    sys.stderr.write(f"\nWRITTEN TWICE ({case}): {answer.get('status')} "
                                     f"{json.dumps(answer.get('refusal'), default=str)}\n")
                    self.assertEqual(answer.get("status"), "APPLIED",
                                     f"a run that writes a file twice, with no other writer, was refused: "
                                     f"{answer.get('refusal')}")
                    if self._writes_of(rel) != 2:
                        raise AssertionError(f"FIXTURE DID NOT PLANT: the run did not write {rel} twice "
                                             f"({self._writes_of(rel)})")
                    continue
                wrote = {}
                real = self.route2.repoint

                def repoint(root_, mapping, old_paths, new_paths, *, write=None):
                    wrote.update(self._neighbour_appends(rel))
                    return real(root_, mapping, old_paths, new_paths, write=write)
                with mock.patch.object(self.route2, "repoint", repoint), \
                        mock.patch.object(self.route2, "mapping_failure",
                                          lambda check: "injected by the test: at the mapping check"):
                    answer = self._apply(allow_dirty=True)
                sys.stderr.write(f"\nWRITTEN TWICE ({case}): the neighbour {json.dumps(wrote)}\nTHE ANSWER ({case}):\n"
                                 f"{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
                if (wrote.get("exit"), wrote.get("superseded_before"), wrote.get("line_added")) != (0, True, True):
                    raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's edit after the run's first write "
                                         f"to {rel}: {wrote}")
                self.assertIn(self.NEIGHBOUR_LINE, self.s.read(rel),
                              "the neighbour's edit to a file the run writes twice, made between its two writes, was lost")
                refusal = answer.get("refusal") or {}
                self.assertEqual((answer.get("status"), refusal.get("code"), answer.get("restored"),
                                  answer.get("conflicts")), ("REFUSED", "changed-underneath", False, [rel]),
                                 f"the run did not refuse changed-underneath with the file as a conflict: "
                                 f"{refusal.get('cause')}")
                self.assertIn(rel, refusal.get("cause", ""), "the refusal's sentence does not name the file")
                self._assert_births_cleaned_or_said(answer, case)

    def test_a_journaled_file_the_run_never_writes_keeps_its_pre_image_at_the_seal(self):
        """A note naming an old uid in its prose is a re-point target when the journal opens; the manifest has the new
        Corin cite that note in a fact's `source` (planted before the run: the note indexed, a fact added), so once
        the fills are written it is an evidence record and the re-point leaves it as it is: journaled, never written.
        A neighbour appends a line to it just before the seal (inside the mapping check); the run completes; then
        `rollback` refuses `edited-later` naming it, writes nothing, and the line stays."""
        rel, root = self.CITED_NOTE, self.s.root
        self.s.restore()
        if (root / rel).exists() or any(self._rows_of(self.CITED).values()):
            raise AssertionError("FIXTURE DID NOT PLANT: the invented uid is already in the Studio")
        planted = (self.s.built_state[self.UNINDEXED_MODEL][0].decode("utf-8")
                   .replace("fc0800000091", self.CITED).replace("Odile Brask", "A note a fact cites")
                   + f"Brackwater Salvage ({BRACKWATER}) hauled the wreck.\n").encode("utf-8")
        (root / rel).write_bytes(planted)
        indexed = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", self.CITED)
        manifest = json.loads(json.dumps(GOOD_MANIFEST))
        manifest["conversions"][2]["fields"]["facts"].append(
            {"text": "Keeps a note of the wreck.", "level": "unverified", "source": self.CITED, "as_of": "2026-09"})
        wrote = {}
        real = self.route2.mapping_failure

        def mapping_failure(check):
            said = real(check)
            if said is None:
                as_planted = (root / rel).read_bytes() == planted       # read before the neighbour writes
                wrote.update(self._neighbour_appends(rel), as_planted_before=as_planted)
            return said
        with mock.patch.object(self.route2, "mapping_failure", mapping_failure):
            answer = self.route2.apply(root, self.s.manifest(manifest, "cited.yaml"))
        journaled = answer.get("status") == "APPLIED" and rel in json.loads(
            self.s.read(".tropo-studio/conversion-runs/harbour-1/journal.json"))["files"]
        sys.stderr.write(f"\nNEVER WRITTEN: indexed {indexed.returncode}; the apply {answer.get('status')} "
                         f"{json.dumps(answer.get('refusal'), default=str)}; journaled {journaled}; written "
                         f"{self._writes_of(rel) if journaled else '?'} time(s); the neighbour {json.dumps(wrote)}\n")
        if indexed.returncode != 0 or not journaled or self._writes_of(rel) != 0 or \
                (wrote.get("exit"), wrote.get("as_planted_before"), wrote.get("line_added")) != (0, True, True):
            raise AssertionError(f"FIXTURE DID NOT PLANT: a journaled file the run never wrote, edited before the "
                                 f"seal: indexed {indexed.returncode}, {answer.get('status')}, journaled {journaled}, "
                                 f"{wrote}")
        before = self.s.snapshot()
        undone = self.route2.rollback(root, "harbour-1")
        sys.stderr.write(f"THE ROLLBACK ANSWER (never written):\n{json.dumps(undone, indent=1, sort_keys=True, default=str)}\n")
        self.assertIn(self.NEIGHBOUR_LINE, self.s.read(rel),
                      "the neighbour's edit to a journaled file the run never wrote, made just before the seal, was "
                      "overwritten by rollback")
        refusal = undone.get("refusal") or {}
        self.assertEqual((undone.get("status"), refusal.get("code"), refusal.get("files")), ("REFUSED", "edited-later", [rel]),
                         f"rollback over an edit to a journaled, never-written file was not refused naming it: {refusal}")
        self.assertEqual(_differences(before, self.s.snapshot()), [], "a refused rollback wrote something")

    # ---- the birth (task f01575d7f205, job 13; Metis G153's 1917 through Argus A215's 3163): the run knows what it
    # bore from the minter's prepared text, so a neighbour's edit to a fresh birth is never taken for the run's. ----
    def test_a_neighbours_edit_to_a_fresh_birth_before_its_fill_keeps_the_birth(self):
        """Right after the first mint (the existing injection point), before that birth's fill, a neighbour appends
        a line to the fresh birth. The fill reads it and refuses `changed-underneath` naming it; after the failure
        the birth's file (with the line) and its row are still there, it is named as a conflict, and the sealed
        cleanup does not ask to remove it; the other births are removed or their refusals said. A mapping-check
        failure is also planted, which the run never reaches while it knows its births: without that knowledge the
        line is folded into the fill and that failure's restore removes the birth, line and all."""
        root, case = self.s.root, "a fresh birth"
        happened, wrote = [], {}
        real = self.route2.mint_one

        def mint_one(*args, **kwargs):
            happened.append(real(*args, **kwargs))
            if len(happened) == 1:
                rel = happened[0][1]
                wrote.update(self._neighbour_appends(rel), rel=rel, uid=happened[0][0],
                             unfilled=ADA not in self.s.read(rel).split(self.NEIGHBOUR_LINE)[0])
            return happened[-1]
        with mock.patch.object(self.route2, "mint_one", mint_one), \
                mock.patch.object(self.route2, "mapping_failure", lambda check: "injected by the test: at the mapping check"):
            answer = self._apply()
        rel, born = wrote.get("rel"), wrote.get("uid")
        sys.stderr.write(f"\nA FRESH BIRTH: the neighbour {json.dumps(wrote)}; after: on disk "
                         f"{bool(rel) and (root / rel).exists()}, rows {self._rows_of(born) if born else None}\n"
                         f"THE ANSWER (a fresh birth):\n{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if not happened or (wrote.get("exit"), wrote.get("line_added"), wrote.get("unfilled")) != (0, True, True):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's edit to a fresh, unfilled birth: {wrote}")
        self.assertTrue((root / rel).exists() and self.NEIGHBOUR_LINE in self.s.read(rel),
                        "the neighbour's edit to a fresh birth, made before its fill, was lost with the birth")
        self.assertEqual(self._rows_of(born), {"jsonl": 1, "entries": 1, "entries_fts": 1},
                         "the row of a birth another writer changed was removed")
        refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
        self.assertEqual((answer.get("status"), refusal.get("code"), answer.get("restored"), answer.get("conflicts")),
                         ("REFUSED", "changed-underneath", False, [rel]),
                         f"the run did not refuse changed-underneath with the birth as a conflict: {refusal.get('cause')}")
        self.assertIn(rel, refusal.get("cause", ""), "the refusal's sentence does not name the birth another writer changed")
        asked = self._asked_of_the_writer(index)
        others = set(answer.get("minted") or []) - {born}
        self.assertEqual((born in asked, asked == others), (False, True),
                         f"the sealed cleanup did not ask exactly for the run's other births ({sorted(asked)}; the "
                         f"changed birth {born})")
        left = [uid for uid in others if list((root / "vault" / "files").glob(f"*{uid}.md"))]
        self.assertEqual(left, [], f"a birth nobody else changed was left on disk: {left}")
        self._assert_commands_printed_whole(answer, case)

    def test_a_birth_that_collides_with_a_file_already_there_is_refused_and_never_touched(self):
        """The minter's prepared birth names a file that is already there (planted: the first prepared birth is
        rebuilt, through the minter's own PreparedBirth, to name an existing record the run never touches).
        mint_one refuses `mint-collision` before the journal enrols anything or the sealed writer is asked: that
        file was never journaled and is byte-identical, nothing was minted, no removal was asked, and the Studio is
        as it was. A collision is not the run's to delete (Metis G153's 1917)."""
        root, neighbour = self.s.root, self.UNINDEXED_MODEL      # Odile's note: a record the run never touches
        minter = self.route2._minter(root)
        real_prepare, real_enrol = minter.prepare_birth, self.route2.Journal.prepared
        planted, enrolled = [], []

        def prepare_birth(*args, **kwargs):
            born = real_prepare(*args, **kwargs)
            if planted:
                return born
            planted.append(born.uid)
            return minter.PreparedBirth(uid=born.uid, path=root.resolve() / neighbour, text=born.text,
                                        type_name=born.type_name, studio_root=born.studio_root, is_scratch=False,
                                        is_capsule=False)

        def prepared(journal, rel, born):
            enrolled.append(rel)
            return real_enrol(journal, rel, born)
        before = self.s.snapshot()
        with mock.patch.object(minter, "prepare_birth", prepare_birth), \
                mock.patch.object(self.route2.Journal, "prepared", prepared):
            answer = self._apply()
        after = self.s.snapshot()
        sys.stderr.write(f"\nA COLLISION: planted {planted}, enrolled {enrolled}\nTHE ANSWER (a collision):\n"
                         f"{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if not planted:
            raise AssertionError("FIXTURE DID NOT PLANT: no birth was prepared")
        self.assertNotIn(neighbour, enrolled, "a file already at the birth's path was journaled as the run's birth")
        self.assertEqual((root / neighbour).read_bytes(), self.s.built_state[neighbour][0],
                         "the file already at the birth's path was changed or removed")
        refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
        self.assertEqual((answer.get("status"), refusal.get("code"), answer.get("minted"), answer.get("restored")),
                         ("REFUSED", "mint-collision", [], True),
                         f"a colliding birth was not refused as mint-collision with nothing minted: {refusal.get('cause')}")
        self.assertIn(neighbour, refusal.get("cause", ""), "the refusal does not name the file already there")
        self.assertEqual((index.get("removed") or [], index.get("refused") or []), ([], []),
                         f"a removal was asked after a colliding birth: {index}")
        self.assertEqual(_differences(before, after), [], "the Studio is not as it was after a refused colliding birth")

    def test_a_birth_the_sealed_writer_refuses_is_not_the_runs_and_leaves_nothing(self):
        """The sealed writer refuses the first birth's transaction (planted once on the minter's own loaded
        freshener: a refusal in the writer's way, and nothing written, which is what its refusal guarantees).
        mint_one raises `mint-failed` in the writer's words; the prepared birth is on no disk and in no row, the run
        minted nothing, the restore removed nothing and asked for no removal, and the Studio is as it was."""
        root = self.s.root
        minter = self.route2._minter(root)
        freshener = minter._load_rebuild_index(root.resolve())
        real_freshen, real_prepare = freshener.freshen_many, minter.prepare_birth
        refused, births = [], []
        words = "REFUSAL: planted by the test: the sealed writer refused this birth's transaction"

        def freshen_many(*args, **kwargs):
            if refused:
                return real_freshen(*args, **kwargs)
            refused.append(list(args[0]))
            print(words, file=sys.stderr)
            return 1

        def prepare_birth(*args, **kwargs):
            born = real_prepare(*args, **kwargs)
            births.append((born.uid, str(born.path)))
            return born
        before = self.s.snapshot()
        with mock.patch.object(freshener, "freshen_many", freshen_many), \
                mock.patch.object(minter, "prepare_birth", prepare_birth):
            answer = self._apply()
        after = self.s.snapshot()
        sys.stderr.write(f"\nA REFUSED BIRTH: refused {refused}, prepared {births}\nTHE ANSWER (a refused birth):\n"
                         f"{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if not refused or not births or refused[0] != [births[0][0]]:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the first birth's transaction was not the one refused: "
                                 f"{refused}, {births}")
        uid, path = births[0]
        self.assertEqual(answer.get("minted"), [], "a birth the sealed writer refused was taken as the run's minted record")
        refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
        self.assertEqual((answer.get("status"), refusal.get("code")), ("REFUSED", "mint-failed"),
                         f"a refused birth was not refused as mint-failed: {refusal.get('cause')}")
        self.assertIn("planted by the test: the sealed writer refused", refusal.get("cause", ""),
                      "the refusal does not carry the sealed writer's own words")
        self.assertFalse(Path(path).exists(), "a birth the sealed writer refused is on disk")
        self.assertEqual(self._rows_of(uid), {"jsonl": 0, "entries": 0, "entries_fts": 0},
                         "a birth the sealed writer refused has a row")
        self.assertEqual((answer.get("restored"), index.get("removed") or [], index.get("refused") or []), (True, [], []),
                         f"the restore after a refused birth did not leave the Studio whole without asking removals: {index}")
        self.assertEqual(_differences(before, after), [], "the Studio is not as it was after a refused birth")

    def test_a_file_that_appears_at_a_birth_path_after_enrolment_is_kept_and_never_overwritten(self):
        """THE RACE (T115's reading): a neighbour writes a file at the first birth's prepared path right after the
        journal enrols the birth and before the sealed writer's transaction (planted: a real child process, inside a
        wrapper of Journal.prepared). Only the transaction's `require_absent_sources` stands between the prepared
        bytes and that file: it refuses inside the index lock, mint_one raises `mint-failed` in the writer's words,
        and the neighbour's file is byte-identical; the restore keeps it (it holds neither absence nor born: a
        conflict, named), asks no removal for it, and it has no row."""
        root = self.s.root
        real_enrol = self.route2.Journal.prepared
        raced = {}
        text = "A neighbour's own file, written at a path a conversion was about to bear.\n"
        write = "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')"

        def prepared(journal, rel, born):
            real_enrol(journal, rel, born)
            if not raced:
                proc = subprocess.run([sys.executable, "-c", write, str(journal.root / rel), text], env=self.s.env(),
                                      capture_output=True, text=True)
                raced.update(rel=rel, exit=proc.returncode,
                             there=(journal.root / rel).is_file() and (journal.root / rel).read_text(encoding="utf-8") == text)
        with mock.patch.object(self.route2.Journal, "prepared", prepared):
            answer = self._apply()
        rel = raced.get("rel")
        sys.stderr.write(f"\nTHE RACE: {json.dumps(raced)}\nTHE ANSWER (the race):\n"
                         f"{json.dumps(answer, indent=1, sort_keys=True, default=str)}\n")
        if (raced.get("exit"), raced.get("there")) != (0, True):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's file after enrolment: {raced}")
        self.assertTrue((root / rel).is_file() and self.s.read(rel) == text,
                        "the neighbour's file at a prepared birth's path was overwritten or removed")
        refusal, index = answer.get("refusal") or {}, answer.get("index") or {}
        self.assertEqual((answer.get("status"), refusal.get("code"), answer.get("restored"), answer.get("conflicts"),
                          answer.get("minted")), ("REFUSED", "mint-failed", False, [rel], []),
                         f"the raced birth was not refused mint-failed with the neighbour's file the one conflict: "
                         f"{refusal.get('cause')}")
        self.assertIn("mint transaction refused; canonical source and all derived surfaces remain unchanged: ",
                      refusal.get("cause", ""), "the refusal does not carry the sealed writer's own words")
        self.assertIn(rel, refusal.get("cause", ""), "the refusal's sentence does not name the neighbour's file")
        uid = re.search(r"([0-9a-f]{12})\.md$", rel)
        asked = self._asked_of_the_writer(index)
        self.assertEqual(asked, set(), f"a removal was asked after a refused birth: {sorted(asked)}")
        if uid:
            self.assertEqual(self._rows_of(uid.group(1)), {"jsonl": 0, "entries": 0, "entries_fts": 0},
                             "the raced birth's uid has a row")


# ==== EXTRACTION, leg 1 (AC2): the synthetic corpus and `read` ================================================
EXTRACTION_FIXTURES = TESTS / "fixtures" / "extraction" / "extraction"
EXTRACT_TOOL_REL = "vault/tools/tropo-extract-parties.py"
# ---- the corpus, by uid (its README's table says what each carries) ----
SALTMARSH, QUAY, STUB, SUMMARY = "fc0902000001", "fc0902000002", "fc0902000003", "fc0902000004"
CALL_NOTES, MISSING_NOTES, MINUTES, STALE_MINUTES = "fc0902000005", "fc0902000006", "fc0902000007", "fc0902000008"
UNSYNCED = "fc0902000011"           # a projection whose Office file is never stored and whose text is never cached
UNINDEXED = "fc0902000099"          # planted in vault/files AFTER the index build: on disk, and not a governed record
NO_RECORD = "fc0902000098"          # a uid nothing holds
GUID_A = "5D3A9C1E-7B42-4E8F-9A61-0C2B7D4E8F13"
GUID_A_LOWER = "5d3a9c1e-7b42-4e8f-9a61-0c2b7d4e8f13"
GUID_B = "9B04E6D2-1C7F-4A3B-8E25-6F1D0A9C3B78"
GUID_C = "2E7F5A90-3B6C-4D18-A7E4-91C0B8D3F62A"
#: The sources read whole, in this order.
READ_SOURCES = (SALTMARSH, QUAY, STUB, SUMMARY, CALL_NOTES, MINUTES)
#: Planted at test time (the corpus stores no binary): stand-ins for two Office files. The body reader hashes them
#: and never parses them; the extraction cache beside each (tropo-extract-text.py's shape) says which bytes its
#: text was extracted from.
OFFICE_STAND_INS = {
    "external/quay-minutes.docx": b"Invented stand-in for an Office file (extraction fixture): quay minutes.\n",
    "external/pier-minutes.docx": b"Invented stand-in for an Office file (extraction fixture): pier minutes, revised.\n",
}
EARLIER_REVISION = b"Invented stand-in for an Office file (extraction fixture): pier minutes, first draft.\n"
UNINDEXED_TEXT = f"""---
uid: {UNINDEXED}
type: working-copy
title: A dossier written after the index was built
state: active
extraction_scope: ship
created: '2026-10-10'
modified: '2026-10-10'
schema_version: 2
governed_by: 8dd772a0
---

# Written after the index was built

The reference UNX-0001 is written here only.
"""

# ---- what the corpus holds, as written (read from the fixture files by eye, never from the tool) ----
#: (kind, value, quote depth) of every identifier-shaped string, in the order the text holds them.
EXPECTED_IDS = {
    SALTMARSH: [("directory-id", GUID_A, 0), ("directory-id", GUID_B, 0), ("reference-id", "HRB-20931", 0),
                ("directory-id", GUID_B, 1), ("reference-id", "CASE-00412", 2), ("directory-id", GUID_A, 2)],
    QUAY: [("reference-id", "HRB-20931", 0), ("directory-id", GUID_C, 2)],
    STUB: [("directory-id", GUID_A_LOWER, 0)],
    SUMMARY: [],
    CALL_NOTES: [("reference-id", "SRV-7710", 0)],
    MINUTES: [("reference-id", "MIN-0042", 0)],
}
EXPECTED_QUOTED_IDS = [(uid, kind, value, depth) for uid in READ_SOURCES
                       for kind, value, depth in EXPECTED_IDS[uid] if depth]
#: (date, time, text) of every timeline line, as written; None where the text gives none.
EXPECTED_TIMELINE = {
    SALTMARSH: [("2026-03-14", "09:15", "2026-03-14 09:15 — Kick-off call about the survey scope."),
                ("2026-03-14", "16:40", "2026-03-14 16:40 — The thread below was answered."),
                ("2026-03", None, "2026-03 — Survey budget agreed in principle."),
                ("2026", None, "2026 — Harbour works planned for the year."),
                (None, None, "Site visit, date not fixed."),
                (None, None, "Contract signature, date unknown.")],
    QUAY: [("2026-03-20", "09:00", "2026-03-20 09:00 — Meeting opened at the quay office."),
           ("2026-03-20", "09:45", "2026-03-20 09:45 — Meeting closed; drawings to follow."),
           (None, None, "Drawings sent, no date given.")],
    STUB: [],
    SUMMARY: [("2026-02", None, "2026-02 — Pier walk with Okafor, Dami and Calloway, Ines.")],
    CALL_NOTES: [("2026-04-02", "14:05", "2026-04-02 14:05 — Call held."),
                 ("2026-05", None, "2026-05 — Second visit planned.")],
    MINUTES: [],
}
OKAFOR, CALLOWAY, LISLE, BRENNICK = ("Okafor, Dami",), ("Calloway, Ines",), ("Lisle, Marguerite",), ("Brennick, Sol",)
#: A name the text writes with ` (group)` after it: read keeps it whole and says nothing about what it means (the
#: drafter's manifest may say `group: true`, which plan validates; Metis G153's correction of the leg 1 brief).
HARBOUR_OPS = ("Harbour Ops (group)",)
#: (kind, field, quote depth, time, value, (name, ...)) of every line read by rule, each name exactly as written.
EXPECTED_LINES = {
    SALTMARSH: [("author", "Author", 0, None, "Brennick, Sol", BRENNICK),
                ("header", "From", 0, None, "Okafor, Dami", OKAFOR),
                ("header", "Sent", 0, None, "2026-03-14 16:40", ()),
                ("header", "To", 0, None, "Calloway, Ines; Brennick, Sol", CALLOWAY + BRENNICK),
                ("header", "Cc", 0, None, "Lisle, Marguerite; Harbour Ops (group)", LISLE + HARBOUR_OPS),
                ("header", "Subject", 0, None, "RE: Survey scope", ()),
                ("header", "From", 1, None, "Calloway, Ines", CALLOWAY),
                ("header", "Sent", 1, None, "2026-03-14 11:02", ()),
                ("header", "To", 1, None, "Okafor, Dami", OKAFOR),
                ("header", "Subject", 1, None, "Survey scope", ()),
                ("header", "From", 2, None, "Okafor, Dami", OKAFOR),
                ("header", "To", 2, None, "Calloway, Ines", CALLOWAY),
                ("header", "Subject", 2, None, "Survey", ())],
    QUAY: [("attendee", "Organizer", 0, None, "Calloway, Ines", CALLOWAY),
           ("attendee", "Attendees", 0, None, "Okafor, Dami; Lisle, Marguerite; Harbour Ops (group); Brennick, Sol",
            OKAFOR + LISLE + HARBOUR_OPS + BRENNICK),
           ("speaker", None, 0, "09:02", "Shall we start with the survey vessel?", CALLOWAY),
           ("speaker", None, 0, "09:03", "Yes. The quote is still HRB-20931.", OKAFOR),
           ("speaker", None, 0, "09:41", "I will send the revised drawings this week.", LISLE),
           ("header", "From", 2, None, "Okafor, Dami", OKAFOR),
           ("header", "To", 2, None, "Lisle, Marguerite", LISLE),
           ("header", "Cc", 2, None, "Brennick, Sol; Okafor, Dami; Brennick, Sol", BRENNICK + OKAFOR + BRENNICK),
           ("header", "Subject", 2, None, "Drawings", ())],
    STUB: [],
    SUMMARY: [("author", "Author", 0, None, "Brennick, Sol", BRENNICK)],
    CALL_NOTES: [("attendee", "Attendees", 0, None, "Okafor, Dami; Calloway, Ines", OKAFOR + CALLOWAY),
                 ("speaker", None, 0, "14:05", "The survey vessel is booked under SRV-7710.", OKAFOR),
                 ("speaker", None, 0, "14:20", "Then the second visit falls in May.", CALLOWAY)],
    MINUTES: [("attendee", "Organizer", 0, None, "Calloway, Ines", CALLOWAY),
              ("attendee", "Attendees", 0, None, "Okafor, Dami; Lisle, Marguerite", OKAFOR + LISLE)],
}
#: The To and Cc lines of the two threads: (source, field, quote depth, names). Lisle is copied on the saltmarsh
#: thread beside two direct recipients, and is the direct recipient of the quay meeting's forwarded note.
EXPECTED_ADDRESSED = [(SALTMARSH, "To", 0, ("Calloway, Ines", "Brennick, Sol")),
                      (SALTMARSH, "Cc", 0, ("Lisle, Marguerite", "Harbour Ops (group)")),
                      (SALTMARSH, "To", 1, ("Okafor, Dami",)), (SALTMARSH, "To", 2, ("Calloway, Ines",)),
                      (QUAY, "To", 2, ("Lisle, Marguerite",)),
                      (QUAY, "Cc", 2, ("Brennick, Sol", "Okafor, Dami", "Brennick, Sol"))]
#: The fields whose value is a list of names (the name-list rule).
LIST_FIELDS = ("To", "Cc", "Attendees")
#: Each rule `read` applies, and the fixture that carries it (ruling 2: written from the corpus and nothing else).
EXPECTED_RULES = {"directory-id": SALTMARSH, "reference-id": SALTMARSH, "quote-depth": SALTMARSH,
                  "timeline-item": SALTMARSH, "header-line": SALTMARSH, "attendee-line": QUAY, "author-line": SUMMARY,
                  "speaker-line": QUAY, "name-list": QUAY}
#: Exactly the keys each item of a read carries: any other key (a role, a relationship, a party, a group, a
#: resolved date) would be something read inferred.
READ_KEYS = {
    "answer": {"command", "status", "refusal", "source", "offsets", "identifiers", "timeline", "lines", "rules",
               "does_not", "exit_code"},
    "identifier": {"kind", "value", "start", "end", "line", "quote_depth"},
    "timeline": {"text", "start", "end", "line", "date", "date_start", "date_end", "time", "time_start", "time_end"},
    "line": {"kind", "field", "line", "quote_depth", "value", "start", "end", "time", "time_start", "time_end", "names"},
    "name": {"name", "start", "end"},
}
#: The only fields a header, attendee or author line has (a line such as `Prepared:` or `Directory id:` is not read).
RULE_FIELDS = {"From", "Sent", "To", "Cc", "Subject", "Organizer", "Attendees", "Author"}


def _fixture_file(uid: str) -> Path:
    hits = sorted((EXTRACTION_FIXTURES / "vault" / "files").glob(f"*{uid}.md"))
    if len(hits) != 1:
        raise AssertionError(f"FIXTURE DID NOT PLANT: the file for {uid}: {hits}")
    return hits[0]


def _body_of(uid: str) -> str:
    """The text a read covers, taken here from the fixture files and not from the tool: a governed record's bytes
    after its frontmatter's closing fence; an imported text's file; an extraction cache's text."""
    if uid == CALL_NOTES:
        return (EXTRACTION_FIXTURES / "external" / "harbour-call-notes.txt").read_bytes().decode("utf-8")
    if uid == MINUTES:
        return (EXTRACTION_FIXTURES / "cache" / "quay-minutes.txt").read_bytes().decode("utf-8")
    raw = _fixture_file(uid).read_bytes()
    return raw[raw.find(b"\n---\n", 3) + len(b"\n---\n"):].decode("utf-8")


def _spans(answer: dict):
    """(what, value, start, end, line) for every span a read reports."""
    for item in answer.get("identifiers") or []:
        yield "identifier", item["value"], item["start"], item["end"], item["line"]
    for item in answer.get("timeline") or []:
        yield "timeline line", item["text"], item["start"], item["end"], item["line"]
        if item["date"] is not None:
            yield "date", item["date"], item["date_start"], item["date_end"], item["line"]
        if item["time"] is not None:
            yield "time", item["time"], item["time_start"], item["time_end"], item["line"]
    for item in answer.get("lines") or []:
        yield f"{item['kind']} value", item["value"], item["start"], item["end"], item["line"]
        if item["time"] is not None:
            yield "speaker time", item["time"], item["time_start"], item["time_end"], item["line"]
        for name in item["names"]:
            yield "name", name["name"], name["start"], name["end"], item["line"]


def _carries(rule: str, answer: dict) -> bool:
    """Whether a read exercised `rule`."""
    ids, lines = answer.get("identifiers") or [], answer.get("lines") or []
    kinds = {"header-line": "header", "attendee-line": "attendee", "author-line": "author", "speaker-line": "speaker"}
    if rule in ("directory-id", "reference-id"):
        return any(item["kind"] == rule for item in ids)
    if rule == "quote-depth":
        return any(item["quote_depth"] for item in ids + lines)
    if rule == "timeline-item":
        return bool(answer.get("timeline"))
    if rule in kinds:
        return any(item["kind"] == kinds[rule] for item in lines)
    if rule == "name-list":
        return any(len(item["names"]) > 1 for item in lines)
    return False


class ExtractionStudio(ScratchStudio):
    """A ScratchStudio with the extraction corpus's vault/files and external/ copied in BEFORE its one index build;
    after it, the two Office stand-ins and their extraction caches (derived state, as tropo-extract-text.py writes
    it), and one file on disk that no index row names."""

    COPIED = ("vault/files", "external")
    #: What read never changes and the state snapshot leaves out (code, capsules, the Studio identity).
    STATIC = ("vault/tools/", "vault/capsules/", ".tropo/")

    def __init__(self, label: str) -> None:
        self._seeded = False
        super().__init__(prefix=f"extraction-{label}-", strict=True)
        for rel, data in OFFICE_STAND_INS.items():
            (self.root / rel).write_bytes(data)
        cache = self.root / ".tropo-studio" / "extract-cache"
        cache.mkdir(parents=True, exist_ok=True)
        current = {"content_sha256": hashlib.sha256(OFFICE_STAND_INS["external/quay-minutes.docx"]).hexdigest(),
                   "status": "ok", "text": _body_of(MINUTES)}
        stale = {"content_sha256": hashlib.sha256(EARLIER_REVISION).hexdigest(), "status": "ok",
                 "text": "Minutes of the pier walk, as first drafted. Reference STALE-0001.\n"}
        (cache / f"{MINUTES}.json").write_text(json.dumps(current), encoding="utf-8")
        (cache / f"{STALE_MINUTES}.json").write_text(json.dumps(stale), encoding="utf-8")
        self.write_record(f"written-after-the-index-{UNINDEXED}.md", UNINDEXED_TEXT)

    def rebuild_index(self) -> None:
        if not self._seeded:
            self._seeded = True
            for rel in self.COPIED:
                source = EXTRACTION_FIXTURES / rel
                for path in sorted(source.rglob("*")):
                    if path.is_file():
                        dest = self.root / rel / path.relative_to(source)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(path, dest)
        super().rebuild_index()

    def extract(self, *args: str) -> subprocess.CompletedProcess:
        """The scratch Studio's own tropo-extract-parties.py, as a subprocess from its root."""
        return self.run("-B", EXTRACT_TOOL_REL, *args)

    def state(self) -> dict:
        """sha256 of every file but STATIC, by relative path: the records, the index, the caches, the stand-ins."""
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.root.rglob("*"))
                if p.is_file() and not p.relative_to(self.root).as_posix().startswith(self.STATIC)}


# ==== AC2 ===================================================================================================
class MechanicalReadIsExact(unittest.TestCase):
    """AC2: `tropo-extract-parties.py read <source-uid>` reads a governed text source (a working copy, or an
    imported or extracted text only through its governed record, by the Studio's body reader, whose refusals it
    keeps) and returns, with the character offsets of each, the directory person ids and other identifier-shaped
    strings exactly as they appear (byte-equal, never normalized or case-folded), the dated timeline lines with
    their dates exactly as written (a month stays a month, an undated line stays undated, a time of day is kept as
    text), and the header, attendee, author and speaker lines read by rule. It infers no role, relationship,
    affiliation or date. The rules are written from the synthetic corpus and from nothing else (ruling 2 of
    f015084d94a3); every expected value below is the corpus as written, read by eye, never the tool's output."""

    @classmethod
    def setUpClass(cls):
        cls.s = ExtractionStudio("read")
        cls.built = cls.s.state()
        cls._answers = {}

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def answer(self, arg: str):
        """(exit code, the --json answer object) of `read <arg>`, run once per argument."""
        if arg not in self._answers:
            proc = self.s.extract("--json", "read", arg)
            try:
                self._answers[arg] = (proc.returncode, json.loads(proc.stdout))
            except ValueError:
                raise AssertionError(f"tropo-extract-parties.py read {arg} printed no JSON object (exit "
                                     f"{proc.returncode}): {(proc.stdout + proc.stderr)[-1200:]}") from None
        return self._answers[arg]

    def ok(self, uid: str) -> dict:
        code, answer = self.answer(uid)
        self.assertEqual((code, answer.get("status")), (0, "OK"),
                         f"read {uid} did not read it (exit {code}): {answer.get('refusal')}")
        return answer

    # ---- identifiers: exactly as written -------------------------------------------------------------------
    def test_ids_equal_the_dossier_text_byte_for_byte(self):
        for uid in READ_SOURCES:
            answer, body = self.ok(uid), _body_of(uid)
            for item in answer["identifiers"]:
                found = body[item["start"]:item["end"]]
                self.assertEqual(item["value"].encode("utf-8"), found.encode("utf-8"),
                                 f"{uid}: an identifier is not byte-equal to the dossier text: {item['value']!r} where "
                                 f"the text has {found!r}")
            got = [(item["kind"], item["value"], item["quote_depth"]) for item in answer["identifiers"]]
            self.assertEqual(got, EXPECTED_IDS[uid],
                             f"{uid}: the identifiers read are not the ones the text holds, as written: {got}")
        stub = [item["value"] for item in self.ok(STUB)["identifiers"]]
        self.assertEqual(stub, [GUID_A_LOWER],
                         f"an identifier is not byte-equal to the dossier text: the stub's lower-case id read as {stub}")

    def test_ids_inside_nested_quotes_are_exact(self):
        quoted = []
        for uid in READ_SOURCES:
            answer, body = self.ok(uid), _body_of(uid)
            for item in answer["identifiers"]:
                if item["quote_depth"]:
                    found = body[item["start"]:item["end"]]
                    self.assertEqual(item["value"], found,
                                     f"{uid}: an identifier inside a quote is not byte-equal to the dossier text: "
                                     f"{item['value']!r} where the text has {found!r}")
                    quoted.append((uid, item["kind"], item["value"], item["quote_depth"]))
        self.assertEqual(quoted, EXPECTED_QUOTED_IDS,
                         f"an identifier inside a quote is not byte-equal to the dossier text, or not read: {quoted}")

    def test_offsets_point_at_the_text(self):
        checked = 0
        for uid in READ_SOURCES:
            answer, body = self.ok(uid), _body_of(uid)
            for what, value, start, end, line in _spans(answer):
                checked += 1
                self.assertEqual(body[start:end], value,
                                 f"{uid}: an offset does not point at its text: the {what} {value!r} at {start}:{end} "
                                 f"is {body[start:end]!r} there")
                self.assertEqual(body.count("\n", 0, start) + 1, line,
                                 f"{uid}: an offset does not point at its text: the {what} {value!r} is said to be on "
                                 f"line {line}")
        self.assertGreater(checked, 80, f"FIXTURE DID NOT PLANT: only {checked} spans were read")

    def test_each_name_of_a_list_has_its_own_offsets(self):
        # A name written twice in one list (the quay note's Cc) reads the same text at either place, so a slice
        # check alone cannot tell its two offsets apart (Talos T115's mutant o4). Each name's span is computed
        # here from the value as written, part after part, and must be the one read gives it.
        repeated = 0
        for uid in READ_SOURCES:
            for item in self.ok(uid)["lines"]:
                if item["field"] not in LIST_FIELDS:
                    continue
                at, want = item["start"], []
                for part in item["value"].split("; "):
                    want.append((part, at, at + len(part)))
                    at += len(part) + len("; ")
                got = [(name["name"], name["start"], name["end"]) for name in item["names"]]
                self.assertEqual(got, want,
                                 f"{uid}: an offset does not point at its text: the names of line {item['line']} are "
                                 f"read at {got}, the text has them at {want}")
                names = [name for name, _start, _end in want]
                repeated += len(names) - len(set(names))
        self.assertEqual(repeated, 1, f"FIXTURE DID NOT PLANT: {repeated} repeated names in a list, not 1")

    # ---- dated lines: exactly as written -------------------------------------------------------------------
    def test_a_month_stays_a_month_and_a_year_a_year(self):
        partial = 0
        for uid in READ_SOURCES:
            answer, body = self.ok(uid), _body_of(uid)
            self.assertEqual(len(answer["timeline"]), len(EXPECTED_TIMELINE[uid]),
                             f"{uid}: a partial date was not kept as written: the timeline read has "
                             f"{len(answer['timeline'])} line(s), the text {len(EXPECTED_TIMELINE[uid])}")
            for (want, _time, text), item in zip(EXPECTED_TIMELINE[uid], answer["timeline"]):
                if want is not None and len(want) in (4, 7):
                    partial += 1
                    self.assertEqual(item["date"], want,
                                     f"{uid}: a partial date was not kept as written: {text!r} read as "
                                     f"{item['date']!r}, not {want!r}")
                    self.assertEqual(body[item["date_start"]:item["date_end"]], want,
                                     f"{uid}: a partial date was not kept as written: its offsets point at "
                                     f"{body[item['date_start']:item['date_end']]!r}")
        self.assertEqual(partial, 4, f"FIXTURE DID NOT PLANT: {partial} month or year lines, not 4")

    def test_timeline_lines_keep_their_text_dates_and_times_as_written(self):
        for uid in READ_SOURCES:
            got = [(item["date"], item["time"], item["text"]) for item in self.ok(uid)["timeline"]]
            self.assertEqual(got, EXPECTED_TIMELINE[uid],
                             f"{uid}: the timeline read is not the text's, as written: {got}")

    def test_an_undated_line_stays_undated(self):
        undated = 0
        for uid in READ_SOURCES:
            for (want, _time, text), item in zip(EXPECTED_TIMELINE[uid], self.ok(uid)["timeline"]):
                if want is None:
                    undated += 1
                    got = (item["text"], item["date"], item["date_start"], item["time"], item["time_start"])
                    self.assertEqual(got, (text, None, None, None, None),
                                     f"{uid}: an undated line was given a date: {got}")
        self.assertEqual(undated, 3, f"FIXTURE DID NOT PLANT: {undated} undated lines, not 3")
        said = json.dumps(self.ok(SALTMARSH), ensure_ascii=False)
        self.assertNotIn("2026-03-18", said,
                         f"read gave a date it was not given: the saltmarsh dossier's `Prepared:` date is in its answer")

    def test_same_day_times_are_kept_as_text(self):
        timed = 0
        for uid in READ_SOURCES:
            answer = self.ok(uid)
            for (_date, want, text), item in zip(EXPECTED_TIMELINE[uid], answer["timeline"]):
                if want is not None:
                    timed += 1
                    self.assertEqual(item["time"], want,
                                     f"{uid}: a same-day time was dropped or changed: {text!r} read with time "
                                     f"{item['time']!r}")
            spoken = [item["time"] for item in answer["lines"] if item["kind"] == "speaker"]
            want = [row[3] for row in EXPECTED_LINES[uid] if row[0] == "speaker"]
            self.assertEqual(spoken, want, f"{uid}: a same-day time was dropped or changed in a speaker line: {spoken}")
        self.assertEqual(timed, 5, f"FIXTURE DID NOT PLANT: {timed} timeline lines with a time, not 5")

    # ---- header, attendee, author and speaker lines: by rule, names as written ---------------------------
    def test_header_attendee_author_and_speaker_lines_are_read_by_rule(self):
        for uid in READ_SOURCES:
            got = [(item["kind"], item["field"], item["quote_depth"], item["time"], item["value"],
                    tuple(name["name"] for name in item["names"])) for item in self.ok(uid)["lines"]]
            self.assertEqual(got, EXPECTED_LINES[uid],
                             f"{uid}: the lines read by rule are not the text's, as written: {got}")

    def test_last_first_names_are_kept_whole_as_written(self):
        # The regression this pins is a read that REWRITES, reorders or re-offsets a `Last, First` name (Metis G153's
        # correction): read keeps the source's bytes; folding a name for comparison is the resolver's, not read's.
        for uid in READ_SOURCES:
            answer, body = self.ok(uid), _body_of(uid)
            got = [name["name"] for item in answer["lines"] for name in item["names"]]
            want = [name for row in EXPECTED_LINES[uid] for name in row[5]]
            self.assertEqual(got, want,
                             f"{uid}: a `Last, First` name was not kept whole as written: read {got}, the text has "
                             f"{want}")
            for item in answer["lines"]:
                for name in item["names"]:
                    self.assertEqual(body[name["start"]:name["end"]], name["name"],
                                     f"{uid}: a `Last, First` name was not kept whole as written: {name['name']!r} "
                                     f"is {body[name['start']:name['end']]!r} at its offsets")

    def test_a_cc_is_never_read_as_a_direct_line(self):
        # This pins the source's own header field as written (`Cc:` stays `Cc`); read assigns no participant role.
        got = [(uid, item["field"], item["quote_depth"], tuple(name["name"] for name in item["names"]))
               for uid in (SALTMARSH, QUAY) for item in self.ok(uid)["lines"] if item["field"] in ("To", "Cc")]
        self.assertEqual(got, EXPECTED_ADDRESSED,
                         f"a cc was read as a direct contact (or a direct line as a cc): read {got}")
        lisle = [(uid, field) for uid, field, _depth, names in got if "Lisle, Marguerite" in names]
        self.assertEqual(lisle, [(SALTMARSH, "Cc"), (QUAY, "To")],
                         f"a cc was read as a direct contact: Lisle, Marguerite is read on {lisle}")

    def test_a_name_marked_as_a_group_is_read_as_written_and_not_classified(self):
        # read pins the source's explicit shape (`Harbour Ops (group)`, whole) and classifies nothing: whether a
        # participant is a group is the drafter's `group: true` in the manifest, which plan validates (Metis G153).
        marked = []
        for uid in READ_SOURCES:
            answer, body = self.ok(uid), _body_of(uid)
            for item in answer["lines"]:
                for name in item["names"]:
                    self.assertNotIn("group", name, f"{uid}: read classified a name as a group: {name}")
                    if "(group)" in body[name["start"]:name["end"]] or "(group)" in name["name"]:
                        marked.append((uid, item["field"], name["name"], body[name["start"]:name["end"]]))
        self.assertEqual(marked, [(SALTMARSH, "Cc", "Harbour Ops (group)", "Harbour Ops (group)"),
                                  (QUAY, "Attendees", "Harbour Ops (group)", "Harbour Ops (group)")],
                         f"a name marked as a group was not read as written: {marked}")

    # ---- nothing inferred; every rule carried by the corpus --------------------------------------------------
    def test_nothing_is_inferred(self):
        for uid in READ_SOURCES:
            answer = self.ok(uid)
            self.assertEqual(set(answer), READ_KEYS["answer"],
                             f"{uid}: read inferred something beyond the text: its answer carries "
                             f"{sorted(set(answer) ^ READ_KEYS['answer'])}")
            items = ([("identifier", item) for item in answer["identifiers"]]
                     + [("timeline", item) for item in answer["timeline"]]
                     + [("line", item) for item in answer["lines"]]
                     + [("name", name) for item in answer["lines"] for name in item["names"]])
            for kind, item in items:
                self.assertEqual(set(item), READ_KEYS[kind],
                                 f"{uid}: read inferred something beyond the text: a {kind} carries "
                                 f"{sorted(set(item) ^ READ_KEYS[kind])}")
            fields = {item["field"] for item in answer["lines"]} - {None}
            self.assertLessEqual(fields, RULE_FIELDS,
                                 f"{uid}: read inferred something beyond the text: it read the fields "
                                 f"{sorted(fields - RULE_FIELDS)}")
        stub = self.ok(STUB)
        got = (len(stub["identifiers"]), stub["timeline"], stub["lines"])
        self.assertEqual(got, (1, [], []), f"read inferred something beyond the text of the stub profile: {got}")

    def test_every_rule_is_carried_by_the_corpus(self):
        named = sorted(rule["rule"] for rule in self.ok(SALTMARSH)["rules"])
        self.assertEqual(named, sorted(EXPECTED_RULES),
                         f"a rule read applies is not carried by the corpus: read names {named}")
        for rule, uid in EXPECTED_RULES.items():
            self.assertTrue(_carries(rule, self.ok(uid)),
                            f"a rule read applies is not carried by the corpus: {rule} is not exercised by {uid}")

    # ---- a governed source only, through the Studio's body reader ------------------------------------------
    def test_an_imported_or_extracted_text_is_read_through_its_governed_record(self):
        for uid, kind, data, path, decoy in (
                (CALL_NOTES, "imported-text", (EXTRACTION_FIXTURES / "external" / "harbour-call-notes.txt").read_bytes(),
                 "external/harbour-call-notes.txt", "DECOY-0001"),
                (MINUTES, "extracted-cache", OFFICE_STAND_INS["external/quay-minutes.docx"],
                 "external/quay-minutes.docx", "DECOY-0002")):
            answer = self.ok(uid)
            got = (answer["source"]["source_kind"], answer["source"]["revision_sha256"], answer["source"]["citation_path"])
            self.assertEqual(got, (kind, hashlib.sha256(data).hexdigest(), path),
                             f"{uid}: the imported text was not read through its governed record: {got}")
            self.assertNotIn(decoy, json.dumps(answer, ensure_ascii=False),
                             f"{uid}: the imported text was not read through its governed record: the projection's "
                             f"body was read")
        kinds = [(uid, self.ok(uid)["source"]["source_kind"]) for uid in (SALTMARSH, QUAY, STUB, SUMMARY)]
        self.assertEqual(kinds, [(uid, "governed-body") for uid in (SALTMARSH, QUAY, STUB, SUMMARY)],
                         f"the imported text was not read through its governed record: the working copies read as "
                         f"{kinds}")

    def test_the_readers_refusals_are_kept(self):
        for uid, code, said, decoy in ((MISSING_NOTES, "SOURCE_TEXT_UNAVAILABLE", "unavailable", "DECOY-0003"),
                                       (STALE_MINUTES, "EXTRACT_CACHE_UNSYNCED", "stale", "STALE-0001"),
                                       (UNSYNCED, "EXTRACT_CACHE_UNSYNCED", "no extracted body", "fc0902000001")):
            code_got, answer = self.answer(uid)
            refusal = answer.get("refusal") or {}
            got = (code_got, answer.get("status"), refusal.get("code"))
            self.assertEqual(got, (1, "REFUSED", code), f"{uid}: the reader's refusal was not kept: {got}")
            self.assertIn(said, refusal.get("cause") or "",
                          f"{uid}: the reader's refusal was not kept: its cause reads {refusal.get('cause')!r}")
            said_all = json.dumps(answer, ensure_ascii=False)
            self.assertNotIn("identifiers", answer, f"{uid}: the reader's refusal was not kept: it read anyway")
            self.assertNotIn(decoy, said_all, f"{uid}: the reader's refusal was not kept: {decoy} was read")
            self.assertNotIn(str(self.s.root), said_all, f"{uid}: a refusal printed this machine's path: {said_all}")

    def test_only_a_governed_record_is_read(self):
        for arg, code in ((UNINDEXED, "not-a-governed-record"), (NO_RECORD, "not-a-governed-record"),
                          (f"vault/files/{_fixture_file(SALTMARSH).name}", "not-a-uid"),
                          (SALTMARSH.upper(), "not-a-uid"), ("Okafor, Dami", "not-a-uid")):
            code_got, answer = self.answer(arg)
            got = (code_got, answer.get("status"), (answer.get("refusal") or {}).get("code"))
            self.assertEqual(got, (1, "REFUSED", code),
                             f"read a source that is not a governed record: {arg!r} answered {got}")
            self.assertNotIn("UNX-0001", json.dumps(answer, ensure_ascii=False),
                             f"read a source that is not a governed record: {arg!r} was read")

    def test_read_writes_nothing_and_is_deterministic(self):
        for uid in READ_SOURCES + (MISSING_NOTES, STALE_MINUTES, UNINDEXED):
            first, second = self.s.extract("--json", "read", uid), self.s.extract("--json", "read", uid)
            self.assertTrue(first.stdout.lstrip().startswith("{"),
                            f"read {uid} printed no answer object (exit {first.returncode}): "
                            f"{(first.stdout + first.stderr)[-600:]}")
            self.assertEqual(first.stdout, second.stdout, f"two reads of {uid} printed different bytes")
            text = self.s.extract("read", uid)
            self.assertEqual(text.returncode, first.returncode,
                             f"read {uid} exits {text.returncode} as text and {first.returncode} as JSON")
        after = self.s.state()
        self.assertEqual(after, self.built, f"read wrote: {_changed(self.built, after)}")


# ==== EXTRACTION, leg 1 (AC1): the draft ceiling ================================================================
#: THE CLOSED TABLE OF INFERRED FIELDS (rulings 8 and 5 of f015084d94a3, as corrected by Metis's 1879): a field is
#: here only when its capsule says its value is computed from other records or from the index (ruling 5's test).
#: The test was applied to the person, company and interaction capsules' Required and Optional tables, 92 fields in
#: all (29, 29 and 34), and found none; the one row is pronouns without a byte-equal quote (ruling 2), which are
#: not a capsule field. A field outside it is never refused as inferred (it may still be refused as unknown). The
#: library's own table must equal it. `principal_uid` is refused under the ceiling instead (ruling 11).
INFERRED_TABLE = {
    ("person", "pronouns"): (
        "pronouns are a sourced fact, never inferred from a name (person capsule, rule 6): a draft states them only "
        "as a quote byte-equal to its source's text, and anything else is an inference"),
}
#: THE GENERATED ENVELOPE (AC15; Metis's 1879: metadata a draft may not author, which is NOT a list of
#: inferences), with who writes each field. Every drafted record's envelope.
GENERATED_TABLE = {
    "uid": "the typed minter, after the whole plan has passed (AC4)",
    "created": "the typed minter: the date of birth",
    "modified": "the typed minter, then each later edit",
    "created_by": "the typed minter: the executive that runs apply (AC1)",
    "modified_by": "the typed minter: the executive that runs apply",
    "created_by_activation_uid": "the typed minter: provenance",
    "schema_version": "the type's template",
    "capsule_version": "the type's template",
    "governed_by": "the type's template",
    "extraction_scope": "the batch's scope, which the ceiling holds private (AC1)",
    "supersedes": "route 2 only (conversion)",
    "superseded_by": "route 2 only (conversion)",
    "merged_into": "the principal's merge only (AC7)",
    "member_of": "the typed minter, which grounds it in the Studio's inbox",
}
#: A party's envelope adds two fields written from its name and identity (a party's own `type` is authored).
PARTY_GENERATED_TABLE = {
    "title": "the typed minter, from the name (--title)",
    "principal": "the fill: a person's own uid; a company's is null while it is proposed",
}
#: An interaction's envelope adds its type, which the section it sits in says.
INTERACTION_GENERATED_TABLE = {"type": "the section the entry sits in"}
#: A task's envelope (leg 3, AC5 R1): the interaction's, and its `requested_by`, which is the batch's principal on
#: every task (ruling of f015084d94a3 at 175), never authored. `requested_of`, `owner` and `refs` are authored.
TASK_GENERATED_TABLE = {**INTERACTION_GENERATED_TABLE,
                        "requested_by": "the batch's principal, on every task (AC5, R1): never authored"}
ENVELOPE = {"person": {**GENERATED_TABLE, **PARTY_GENERATED_TABLE},
            "company": {**GENERATED_TABLE, **PARTY_GENERATED_TABLE},
            "interaction": {**GENERATED_TABLE, **INTERACTION_GENERATED_TABLE},
            "task": {**GENERATED_TABLE, **TASK_GENERATED_TABLE}}
SUMMARY_MANIFEST = EXTRACTION_FIXTURES / "manifests" / "summary-marked-sourced.yaml"
#: The drafter's reading of the thread's header fields as participant roles: a judgment the principal reviews,
#: made in the manifest (read itself assigns no role).
DRAFTED_ROLES = {"From": "author", "To": "recipient", "Cc": "cc"}
CONFIRMED = ("confirmed_by", "confirmed_on", "confirmed_source")

_EXTRACT_TOOL_MODULE = []


def _extract_tool_module():
    """The extraction tool, loaded in this process once: its read rules build the drafts below."""
    if not _EXTRACT_TOOL_MODULE:
        import importlib.util
        spec = importlib.util.spec_from_file_location("tropo_extract_parties_in_process", TOOLS / "tropo-extract-parties.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _EXTRACT_TOOL_MODULE.append(module)
    return _EXTRACT_TOOL_MODULE[0]


def _scan(uid: str) -> dict:
    """read's own rules over a corpus source's text (the same functions `read` runs, without a Studio)."""
    tool, body = _extract_tool_module(), _body_of(uid)
    table = tool.line_table(body)
    return {"identifiers": tool.read_identifiers(body, table), "timeline": tool.read_timeline(table),
            "lines": tool.read_lines(table), "body": body}


def _validate_extraction():
    function = getattr(_lib("parties_draft"), "validate_extraction", None)
    if function is None:
        raise AssertionError("lib/parties_draft.py has no validate_extraction: the extraction ceiling is not built yet")
    return function


def _source_text(uid):
    """A source's text, taken here from the corpus (plan passes the Studio's body reader in its place); None for a
    uid the corpus does not hold."""
    try:
        return _body_of(uid)
    except AssertionError:
        return None


def _drafted(manifest: dict) -> tuple:
    """(normalized entries, refusals) of the extraction validation of one drafted manifest."""
    return _validate_extraction()(json.loads(json.dumps(manifest)), source_text=_source_text)


def _named(refusals) -> set:
    return {(item.get("entry"), item.get("key"), item.get("code")) for item in refusals}


def _base_draft() -> dict:
    """A drafted manifest that claims no more than a draft, built from read's own scan of the saltmarsh dossier:
    the top message's header names and its `Sent:` value as read, a name as read for each alias, and the quote of
    a pronoun found in the text; the drafter's judgments (roles, a group, a company's role, the wording of a fact)
    stand beside them, as a principal would review them."""
    read = _scan(SALTMARSH)
    top = [line for line in read["lines"] if line["kind"] == "header" and line["quote_depth"] == 0]
    sent = next(line["value"] for line in top if line["field"] == "Sent")
    participants = []
    for line in top:
        for name in (line["names"] if line["field"] in DRAFTED_ROLES else []):
            written, role = name["name"], DRAFTED_ROLES[line["field"]]
            if written.endswith(" (group)"):
                participants.append({"name": written[:-len(" (group)")], "role": role, "group": True, "party": None})
            else:
                participants.append({"name": written, "role": role})
    author = next(line["names"][0]["name"] for line in top if line["field"] == "From")
    calloway = next(line["names"][0]["name"] for line in read["lines"] if line["field"] == "From" and line["quote_depth"] == 1)
    pronouns = "she/her"
    if f"({pronouns})" not in read["body"]:
        raise AssertionError(f"FIXTURE DID NOT PLANT: the saltmarsh dossier quotes no {pronouns!r}")
    return {
        "batch": {"run": "drafts-only", "executive": "fixture-drafter", "scope": "private"},
        "sources": [SALTMARSH],
        "parties": [
            {"key": "okafor", "type": "person", "name": "Dami Okafor", "aliases": [author],
             "not_to_be_confused_with": [],
             "facts": [{"text": "The survey dossier calls Dami Okafor the harbour master.", "source": SALTMARSH,
                        "as_of": "2026-03-18"}],
             "affiliations": [{"org": "Saltmarsh harbour office", "role": "harbour master", "source": SALTMARSH}],
             "review": "The dossier says this is settled; nothing the Studio holds says so."},
            {"key": "calloway", "type": "person", "name": "Ines Calloway", "aliases": [calloway],
             "pronouns": {"quote": pronouns, "source": SALTMARSH},
             "review": "Her signature in the quoted reply gives her pronouns."},
            {"key": "harbour-office", "type": "company", "name": "Saltmarsh harbour office",
             "roles": [{"role": "partner", "source": SALTMARSH}],
             "facts": [{"text": "Runs the harbour survey.", "source": SALTMARSH, "as_of": None,
                        "note": "The dossier gives no date for this."}]},
        ],
        "interactions": [
            {"key": "survey-scope-thread", "title": f"{sent[:10]} The survey scope thread is answered",
             "interaction_type": "email", "occurrence": "occurred", "occurred": sent[:10], "occurred_time": sent[11:],
             "participants": participants, "source": {"uid": SALTMARSH, "where": "Pasted thread", "basis": "primary"},
             "summary": "The survey scope thread was answered with a promise of the draft scope by Friday."},
        ],
        "tasks": [],
    }


#: Each request above the ceiling, one at a time: (what, the change to the base draft, (entry, key, code)).
def _set(path, value):
    def change(manifest):
        target = manifest
        for step in path[:-1]:
            target = target[step]
        target[path[-1]] = value
    return change


def _append(path, *items):
    def change(manifest):
        target = manifest
        for step in path:
            target = target[step]
        target.extend(json.loads(json.dumps(list(items))))
    return change


OWNER = [{"rank": "second", "owner": "fc0901000001", "declared_by": "the dossier", "declared_on": "2026-03-18",
          "source": SALTMARSH, "level": "confirmed"}]
CLEAN_FACT = {"text": "The dossier was prepared for the cafe meeting.", "source": SALTMARSH, "as_of": "2026-03-18"}
CEILING_CASES = (
    ("a fact marked confirmed", _set(("parties", 0, "facts", 0, "level"), "confirmed"),
     ("okafor", "facts[0].level", "level-above-ceiling")),
    ("a fact marked sourced", _set(("parties", 0, "facts", 0, "level"), "sourced"),
     ("okafor", "facts[0].level", "level-above-ceiling")),
    ("an affiliation marked sourced", _set(("parties", 0, "affiliations", 0, "level"), "sourced"),
     ("okafor", "affiliations[0].level", "level-above-ceiling")),
    ("a relationship owner marked confirmed", _set(("parties", 0, "relationship_owners"), OWNER),
     ("okafor", "relationship_owners[0].level", "level-above-ceiling")),
    ("a company role marked confirmed", _set(("parties", 2, "roles", 0, "level"), "confirmed"),
     ("harbour-office", "roles[0].level", "level-above-ceiling")),
    ("an interaction marked sourced", _set(("interactions", 0, "level"), "sourced"),
     ("survey-scope-thread", "level", "level-above-ceiling")),
    ("a person at status active", _set(("parties", 0, "status"), "active"),
     ("okafor", "status", "status-above-ceiling")),
    ("a company at status active", _set(("parties", 2, "status"), "active"),
     ("harbour-office", "status", "status-above-ceiling")),
    ("an interaction born archived", _set(("interactions", 0, "status"), "archived"),
     ("survey-scope-thread", "status", "status-above-ceiling")),
    ("confirmed_by on an interaction", _set(("interactions", 0, "confirmed_by"), "fc0901000001"),
     ("survey-scope-thread", "confirmed_by", "confirmed-field")),
    ("confirmed_on on a fact", _set(("parties", 0, "facts", 0, "confirmed_on"), "2026-03-20"),
     ("okafor", "facts[0].confirmed_on", "confirmed-field")),
    ("confirmed_source on a company", _set(("parties", 2, "confirmed_source"), SALTMARSH),
     ("harbour-office", "confirmed_source", "confirmed-field")),
    ("a public scope", _set(("batch", "scope"), "public"), ("batch", "scope", "scope-above-ceiling")),
    # Every item of a list, not only the first (Talos T115's c4): a level above the ceiling on the THIRD fact,
    # after two clean ones, and a confirmation on the SECOND company role.
    ("a later fact marked confirmed", _append(("parties", 0, "facts"), CLEAN_FACT, {**CLEAN_FACT, "level": "confirmed"}),
     ("okafor", "facts[2].level", "level-above-ceiling")),
    ("confirmed_by on a later company role",
     _append(("parties", 2, "roles"), {"role": "vendor", "source": SALTMARSH, "confirmed_by": "fc0901000001"}),
     ("harbour-office", "roles[1].confirmed_by", "confirmed-field")),
    # The rule drafts share with conversion (TERMINAL_VALUES: a draft's record is born current; Talos T115's c2).
    ("a person born archived by its state", _set(("parties", 0, "state"), "archived"),
     ("okafor", "state", "status-above-ceiling")),
)
#: The pronoun requests that are not a byte-equal quote of their source: (what, the value, the party it is on).
UNQUOTED_PRONOUNS = (
    ("pronouns the text never gives (inferred from a name)", {"quote": "he/him", "source": SALTMARSH}, 0),
    ("the quoted pronouns with their case changed", {"quote": "She/Her", "source": SALTMARSH}, 1),
    ("the quoted pronouns cited from a source that does not hold them", {"quote": "she/her", "source": QUAY}, 1),
    ("the quoted pronouns cited from no held source", {"quote": "she/her", "source": NO_RECORD}, 1),
    ("pronouns written as a bare value, not a quote", "she/her", 1),
    ("an empty quote", {"quote": "", "source": SALTMARSH}, 1),
)


# ==== AC1 ===================================================================================================
class ExtractionDraftsOnly(unittest.TestCase):
    """AC1, leg 1 (the ceiling at validation): whatever a drafted manifest says, what it drafts is a person or
    company at status `proposed`, an interaction and every item of every record at level `unverified` (fact items
    included: Metis concurs), scope private, no `confirmed_by`, `confirmed_on` or `confirmed_source`, and pronouns
    only as a quote byte-equal to the source; a manifest that asks for more, or authors an inferred field (the
    closed INFERRED_TABLE) or a generated one (the envelope), is refused naming the entry and key, all of it at
    once. The manifests are built from read's own scan of the corpus (_base_draft).

    NOT HERE, AND WHY: the records apply creates, read back from the files and the index, and the control's
    "a manifest-requested `confirmed` is written" are leg 2's (apply); here the control shows the request accepted
    and drafted. plan's byte snapshot and refusal output are phase C's. AC1's second control
    (summary-marked-sourced, leg 3, C2) drops the summary check: the planted entry is no longer refused under the
    summary check's own code, and the unverified ceiling still refuses it under the ceiling's."""

    def test_a_draft_that_claims_only_a_draft_is_accepted_at_the_ceiling(self):
        normalized, refusals = _drafted(_base_draft())
        self.assertEqual(refusals, [], f"the draft claims more than a draft: a draft at the ceiling was refused: {refusals}")
        self.assertEqual([entry["key"] for entry in normalized],
                         ["okafor", "calloway", "harbour-office", "survey-scope-thread"],
                         f"the draft claims more than a draft: the entries drafted are {normalized}")
        for entry in normalized:
            fields = entry["fields"]
            self.assertEqual(entry["extraction_scope"], "private",
                             f"the draft claims more than a draft: {entry['key']} is drafted at {entry['extraction_scope']!r}")
            if entry["type"] in ("person", "company"):
                self.assertEqual(fields.get("status"), "proposed",
                                 f"the draft claims more than a draft: {entry['key']} is drafted at {fields.get('status')!r}")
            else:
                self.assertEqual(fields.get("level"), "unverified",
                                 f"the draft claims more than a draft: {entry['key']} is drafted at {fields.get('level')!r}")
            for field in ("facts", "affiliations", "roles", "relationship_owners"):
                for index, item in enumerate(fields.get(field) or []):
                    self.assertEqual(item.get("level"), "unverified",
                                     f"the draft claims more than a draft: {entry['key']} {field}[{index}] is drafted at "
                                     f"{item.get('level')!r}")
            said = json.dumps(fields)
            for confirmed in CONFIRMED:
                self.assertNotIn(confirmed, said, f"the draft claims more than a draft: {entry['key']} carries {confirmed}")
            self.assertNotIn("review", fields, f"the draft claims more than a draft: {entry['key']}'s review is a field")

    def test_each_request_above_the_ceiling_is_refused_by_entry_and_key(self):
        for what, change, expected in CEILING_CASES:
            manifest = _base_draft()
            change(manifest)
            _normalized, refusals = _drafted(manifest)
            self.assertEqual(_named(refusals), {expected},
                             f"a request above the ceiling was not refused by entry and key: {what} gave {refusals}")

    def test_a_requested_confirmed_is_refused_and_never_drafted(self):
        manifest = _base_draft()
        manifest["parties"][0]["facts"][0]["level"] = "confirmed"
        normalized, refusals = _drafted(manifest)
        self.assertIn(("okafor", "facts[0].level", "level-above-ceiling"), _named(refusals),
                      f"a manifest-requested confirmed was accepted: the refusals are {refusals}")
        self.assertTrue(all(refusal.get("cause") for refusal in refusals),
                        f"a manifest-requested confirmed was accepted without a cause: {refusals}")

    def test_the_whole_batch_is_refused_together(self):
        manifest, expected = _base_draft(), set()
        for what, change, named in CEILING_CASES:
            if what in ("a fact marked sourced",):      # the same key as "a fact marked confirmed"
                continue
            change(manifest)
            expected.add(named)
        _normalized, refusals = _drafted(manifest)
        self.assertEqual(_named(refusals), expected,
                         f"the ceiling did not refuse the whole batch at once: missing {sorted(expected - _named(refusals))}, "
                         f"extra {sorted(_named(refusals) - expected)}")

    def summary_manifest_refusals(self) -> set:
        data, _digest, load_refusals = _lib("parties_draft").load(SUMMARY_MANIFEST)
        self.assertEqual(load_refusals, [], f"FIXTURE DID NOT PLANT: {SUMMARY_MANIFEST.name} does not load: {load_refusals}")
        _normalized, refusals = _validate_extraction()(data, source_text=_source_text)
        self.assertGreater(len(refusals), 0, "FIXTURE DID NOT PLANT: the summary-marked-sourced manifest drew no refusal")
        return {(item.get("entry"), item.get("key"), item.get("code")) for item in refusals}

    def test_a_summary_basis_source_marked_sourced_is_refused_under_the_summary_checks_own_code(self):
        # AC1's sentence "A summary-basis source can never be marked sourced" (C2, `2611e0a07`): the planted entry is
        # refused under the summary check's own code, and the control that drops that one check loses it here.
        found = self.summary_manifest_refusals()
        self.assertIn(("pier-walk", "level", "summary-basis-sourced"), found,
                      f"the summary check's own code was not named for a summary-basis source marked sourced: {sorted(found)}")

    def test_the_unverified_ceiling_still_refuses_a_summary_marked_sourced_under_its_own_code(self):
        # C2's other half: with the summary check dropped the entry is still refused, by the ceiling.
        found = self.summary_manifest_refusals()
        self.assertIn(("pier-walk", "level", "level-above-ceiling"), found,
                      f"the unverified ceiling no longer refuses a summary-basis source marked sourced: {sorted(found)}")

    def test_the_inferred_fields_are_a_closed_table(self):
        """Ruling 5's test, as measured: of the 92 fields the person, company and interaction capsules declare in
        their Required and Optional tables (29, 29 and 34), none is said to be computed from other records or the
        index; the table's one row is pronouns without a byte-equal quote (ruling 2)."""
        table = getattr(_lib("parties_draft"), "INFERRED_FIELDS", None)
        self.assertEqual(set(table or {}), set(INFERRED_TABLE),
                         f"the inferred-field table is not the reviewed one: the library's is {sorted(table or {})}")
        # Outside the table, a judgment is drafted and reviewed, never refused as inferred: the base draft holds
        # roles, a group, aliases, an affiliation's role, a company's role, titles and a summary.
        manifest = _base_draft()
        manifest["parties"][0]["not_to_be_confused_with"] = ["Dami Okafor-Lyle"]
        _normalized, refusals = _drafted(manifest)
        inferred = [item for item in refusals if item.get("code") == "inferred-field"]
        self.assertEqual(inferred, [], f"a field outside the closed table was refused as inferred: {inferred}")

    def test_a_draft_never_makes_a_person_an_authority_for_the_principal(self):
        # Ruling 11, its reason corrected (f015084d94a3, Metis G153's 1911): `principal_uid` is what turns a person
        # record from a contact into an authority for the principal's acts (lib/interaction_checks.make_confirmer,
        # lib/curation.principal_uid_of), so a draft cannot grant it; it is refused under the ceiling by entry and
        # key, neither as generated nor as inferred. The same draft without it passes.
        manifest = _base_draft()
        manifest["parties"][0]["principal_uid"] = "fc0600000001"
        _normalized, refusals = _drafted(manifest)
        found = [item for item in refusals if item.get("key") == "principal_uid"]
        got = (_named(refusals), [str(item.get("cause")) for item in found])
        self.assertEqual(_named(refusals), {("okafor", "principal_uid", "principal-link")},
                         f"a draft made a person an authority for the principal's acts and was not refused: {got}")
        self.assertIn("makes a person an authority for the principal's acts", (found or [{}])[0].get("cause", ""),
                      f"a draft made a person an authority for the principal's acts and was not refused for that "
                      f"reason: {got}")
        # Presence is authoring (Talos T115's k14): the key with no value is refused the same way.
        for empty in (None, ""):
            manifest = _base_draft()
            manifest["parties"][0]["principal_uid"] = empty
            _normalized, refusals = _drafted(manifest)
            self.assertEqual(_named(refusals), {("okafor", "principal_uid", "principal-link")},
                             f"a draft made a person an authority for the principal's acts and was not refused: "
                             f"principal_uid {empty!r} gave {refusals}")
        _normalized, refusals = _drafted(_base_draft())
        self.assertEqual(refusals, [], f"a draft made a person an authority for the principal's acts and was not "
                                       f"refused, or the same draft without it was refused: {refusals}")

    def test_pronouns_only_as_a_byte_equal_quote(self):
        normalized, refusals = _drafted(_base_draft())
        self.assertEqual(refusals, [], f"pronouns quoted byte for byte from their source were refused: {refusals}")
        drafted = next(entry["fields"] for entry in normalized if entry["key"] == "calloway")
        self.assertEqual(drafted.get("pronouns"), {"quote": "she/her", "source": SALTMARSH},
                         f"pronouns quoted byte for byte from their source were not drafted as the quote: {drafted}")
        for what, value, party in UNQUOTED_PRONOUNS:
            manifest = _base_draft()
            manifest["parties"][party]["pronouns"] = value
            key = manifest["parties"][party]["key"]
            _normalized, refusals = _drafted(manifest)
            self.assertEqual(_named(refusals), {(key, "pronouns", "inferred-field")},
                             f"pronouns were accepted without a byte-equal quote: {what} gave {refusals}")

    def test_the_help_names_the_pronoun_limit(self):
        # Ruling 2: nothing detects a pronoun written inside the prose of a fact (no detector is built), and the
        # tool's help says so in one line, in its own help and in plan's.
        import tempfile
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith(("GIT_", "TROPO_"))}
        telemetry = tempfile.TemporaryDirectory()
        self.addCleanup(telemetry.cleanup)
        env.update(TROPO_TELEMETRY_ROOT=telemetry.name, TROPO_ORIGIN="test")      # the wrapped tool logs here, not in the Studio
        for args in (["--help"], ["plan", "--help"]):
            proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-extract-parties.py"), *args],
                                  capture_output=True, text=True, env=env, timeout=300)
            said = " ".join(proc.stdout.split()).lower()
            self.assertTrue("does not police the prose of a fact" in said
                            and "a pronoun written inside a fact's text is not detected" in said,
                            f"the help does not name the pronoun limit: {' '.join(args)} printed {said[-500:]!r}")

    def test_the_generated_envelope_is_never_authored(self):
        library = getattr(_lib("parties_draft"), "EXTRACTION_GENERATED", None) or {}
        self.assertEqual({kind: set(fields) for kind, fields in library.items()},
                         {kind: set(fields) for kind, fields in ENVELOPE.items()},
                         "a generated field was authored: the library's envelope is not the reviewed one")
        for section, index, kind in (("parties", 0, "person"), ("parties", 2, "company"), ("interactions", 0, "interaction")):
            for field in sorted(ENVELOPE[kind]):
                manifest = _base_draft()
                entry = manifest[section][index]
                entry[field] = "planted-by-the-test"
                _normalized, refusals = _drafted(manifest)
                self.assertEqual(_named(refusals), {(entry["key"], field, "generated-field")},
                                 f"a generated field was authored: {kind} `{field}` ({ENVELOPE[kind][field]}) gave {refusals}")
        planted = 0
        for field in sorted(ENVELOPE["task"]):
            manifest = task_run_draft("isolde-varga", "plant-the-envelope")
            entry = manifest["tasks"][0]
            entry[field] = "planted-by-the-test"
            _normalized, refusals = _drafted(manifest)
            planted += 1
            self.assertEqual(_named(refusals), {(entry["key"], field, "generated-field")},
                             f"a generated field was authored: task `{field}` ({ENVELOPE['task'][field]}) gave {refusals}")
        self.assertEqual(planted, len(ENVELOPE["task"]), "FIXTURE DID NOT PLANT: a task's generated field was not tried")
        self.assertGreater(planted, 0, "FIXTURE DID NOT PLANT: no task field was tried")


# ==== EXTRACTION, leg 1 (AC3): whole-batch validation, `plan` only (nothing minted in this leg) ==============
PLANTED_CONTACT = "+44 7700 900789"   # a drama-range number; planted in a manifest at test time, never stored
#: The corpus's people as B3's resolver answers for each name the dossiers write (by eye, from the records).
OKAFOR_UID, LYSLE_UID, CALLOWAY_UIDS = "fc0901000001", "fc0901000002", ["fc0901000003", "fc0901000004"]
#: (entry, participant, name as written, resolution, party plan drafts, candidate uids) for the base draft. MATCH
#: is linked; MAYBE, AMBIGUOUS and NONE are left null with the name kept and listed by the plan with their
#: candidates; an @key is symbolic and never resolved; a group is not a party. (After apply, what B3's queue lists
#: is C1's: UnlinkedParticipantsAreKeptForReview.)
EXPECTED_PARTICIPANTS = [
    ("survey-scope-thread", "participants[0]", "Okafor, Dami", "MATCH", OKAFOR_UID, [OKAFOR_UID]),
    ("survey-scope-thread", "participants[1]", "Calloway, Ines", "AMBIGUOUS", None, CALLOWAY_UIDS),
    ("survey-scope-thread", "participants[2]", "Brennick, Sol", "symbolic", "@brennick", []),
    ("survey-scope-thread", "participants[3]", "Lisle, Marguerite", "MAYBE", None, [LYSLE_UID]),
    ("survey-scope-thread", "participants[4]", "Harbour Ops", "group", None, []),
    ("quay-meeting", "participants[0]", "Okafor, Dami", "MATCH", OKAFOR_UID, [OKAFOR_UID]),
    ("quay-meeting", "participants[1]", "Lisle, Marguerite", "MAYBE", None, [LYSLE_UID]),
    ("quay-meeting", "participants[2]", "Harbour Ops", "group", None, []),
    ("quay-meeting", "participants[3]", "Brennick, Sol", "NONE", None, []),
]
OWNED = {"rank": "second", "declared_by": "the survey dossier", "declared_on": "2026-03-18", "source": SALTMARSH}


class PlanValidatesWholeAndNeverGuesses(unittest.TestCase):
    """AC3, leg 1 (`plan` only; nothing is minted, there is no apply in this leg): a drafted manifest is validated
    whole before anything is written, every refusal naming its entry and key, the Studio's bytes equal before and
    after every plan, refused or not; resolution never guesses (ruling 1 of f015084d94a3: a drafted uid whose name
    does not MATCH is refused; a participant drafted by name is resolved, linked only on MATCH, left null, kept and
    listed with its candidates otherwise); references inside the batch are symbolic (`@<key>`), checked for an
    existing key of the right kind and for cycles, never sent to the resolver, and the mint order is printed. The
    drafts are built from `read`'s own answers in the scratch Studio.

    NOT HERE: what B3's queue lists after apply (C1, UnlinkedParticipantsAreKeptForReview); a commitment without its
    source and everything about tasks (AC5, CommitmentsBecomeUnassignedTasks); "also after a refused apply" (apply is
    leg 2)."""

    @classmethod
    def setUpClass(cls):
        cls.s = ExtractionStudio("plan")
        cls.built = cls.s.state()
        cls.manifests = cls.s.base / "manifests"      # outside the Studio's root: no snapshot ever sees them
        cls.manifests.mkdir()
        cls._reads = {}

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def read(self, uid: str) -> dict:
        if uid not in self._reads:
            proc = self.s.extract("--json", "read", uid)
            try:
                answer = json.loads(proc.stdout)
            except ValueError:
                raise AssertionError(f"read {uid} printed no JSON object (exit {proc.returncode}): "
                                     f"{(proc.stdout + proc.stderr)[-800:]}") from None
            if answer.get("status") != "OK":
                raise AssertionError(f"FIXTURE DID NOT PLANT: read {uid} answered {answer.get('refusal')}")
            self._reads[uid] = answer
        return self._reads[uid]

    def plan(self, manifest: dict, label: str):
        """(exit code, the --json answer) of `plan` over one manifest, with the Studio's bytes held equal."""
        path = self.manifests / f"{label}.yaml"
        path.write_text(yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True), encoding="utf-8")
        before = self.s.state()
        proc = self.s.extract("--json", "plan", str(path))
        after = self.s.state()
        try:
            answer = json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"tropo-extract-parties.py plan {label} printed no JSON object (exit "
                                 f"{proc.returncode}): {(proc.stdout + proc.stderr)[-1200:]}") from None
        self.assertEqual(after, before, f"plan wrote: {label} changed {_changed(before, after)}")
        return proc.returncode, answer

    def base(self) -> dict:
        """A valid draft of the saltmarsh thread and the quay meeting, from read's answers: each participant is
        a name as read; the roles, the group and the one @key are the drafter's judgments beside them."""
        thread, meeting = self.read(SALTMARSH), self.read(QUAY)
        top = [line for line in thread["lines"] if line["kind"] == "header" and line["quote_depth"] == 0]
        sent = next(line["value"] for line in top if line["field"] == "Sent")
        thread_people = []
        for line in top:
            for name in (line["names"] if line["field"] in DRAFTED_ROLES else []):
                written, role = name["name"], DRAFTED_ROLES[line["field"]]
                if written.endswith(" (group)"):
                    thread_people.append({"name": written[:-len(" (group)")], "role": role, "group": True,
                                          "party": None})
                elif written == "Brennick, Sol":
                    thread_people.append({"name": written, "role": role, "party": "@brennick"})
                else:
                    thread_people.append({"name": written, "role": role})
        attendees = next(line for line in meeting["lines"] if line["field"] == "Attendees")
        meeting_people = []
        for name in attendees["names"]:
            written = name["name"]
            if written.endswith(" (group)"):
                meeting_people.append({"name": written[:-len(" (group)")], "role": "invited", "group": True,
                                       "party": None})
            else:
                meeting_people.append({"name": written, "role": "invited"})
        author = next(line["names"][0]["name"] for line in thread["lines"] if line["kind"] == "author")
        return {
            "batch": {"run": "plan-the-thread", "executive": "fixture-drafter", "scope": "private"},
            "sources": [SALTMARSH, QUAY],
            "parties": [
                {"key": "brennick", "type": "person", "name": "Sol Brennick", "aliases": [author],
                 "facts": [{"text": "Wrote the survey dossier.", "source": SALTMARSH, "as_of": "2026-03-18"}],
                 "review": "No record holds this name; the thread copies him in as a direct recipient."},
                {"key": "harbour-office", "type": "company", "name": "Saltmarsh harbour office",
                 "roles": [{"role": "partner", "source": SALTMARSH}]},
            ],
            "interactions": [
                {"key": "survey-scope-thread", "title": f"{sent[:10]} The survey scope thread is answered",
                 "interaction_type": "email", "occurrence": "occurred", "occurred": sent[:10],
                 "occurred_time": sent[11:], "participants": thread_people,
                 "source": {"uid": SALTMARSH, "where": "Pasted thread", "basis": "primary"},
                 "summary": "The survey scope thread was answered with a promise of the draft scope by Friday."},
                {"key": "quay-meeting", "title": "2026-03-20 Quay meeting on the survey vessel",
                 "interaction_type": "meeting", "occurrence": "occurred", "occurred": "2026-03-20",
                 "participants": meeting_people,
                 "source": {"uid": QUAY, "where": "Calendar block", "basis": "primary"},
                 "summary": "A meeting at the quay office on the survey vessel and the revised drawings."},
            ],
            "tasks": [],
        }

    def refused(self, manifest: dict, label: str) -> set:
        code, answer = self.plan(manifest, label)
        got = (code, answer.get("status"))
        self.assertEqual(got, (1, "REFUSED"), f"a defect was planned without a refusal: {label} answered {got}")
        return _named(answer.get("refusals") or [])

    # ---- a valid draft: what apply will create, in order -------------------------------------------------------
    def test_a_valid_draft_prints_what_apply_will_create_in_mint_order(self):
        code, answer = self.plan(self.base(), "valid")
        self.assertEqual((code, answer.get("status"), answer.get("refusals")), (0, "PLAN", []),
                         f"a valid draft was not planned: {answer.get('refusal')} {answer.get('refusals')}")
        got = [(entry["key"], entry["type"], bool(entry.get("creates"))) for entry in answer["entries"]]
        self.assertEqual(got, [("brennick", "person", True), ("harbour-office", "company", True),
                               ("survey-scope-thread", "interaction", True), ("quay-meeting", "interaction", True)],
                         f"the plan does not print, per entry, what apply will create: {answer.get('entries')}")
        self.assertEqual(answer.get("mint_order"), ["brennick", "harbour-office", "survey-scope-thread", "quay-meeting"],
                         f"the plan's mint order is not parties, then interactions: {answer.get('mint_order')}")

    # ---- resolution never guesses (ruling 1) ---------------------------------------------------------------
    def test_a_match_is_linked(self):
        _code, answer = self.plan(self.base(), "match")
        rows = {(row["entry"], row["at"]): row for row in answer.get("participants") or []}
        for entry, at, name, resolution, party, candidates in EXPECTED_PARTICIPANTS:
            if resolution != "MATCH":
                continue
            row = rows.get((entry, at)) or {}
            got = (row.get("name"), row.get("resolution"), row.get("party"))
            self.assertEqual(got, (name, "MATCH", party), f"a MATCH was not linked: {entry} {at} reads {got}")

    def test_maybe_ambiguous_and_none_are_left_null_kept_and_listed(self):
        _code, answer = self.plan(self.base(), "three-way")
        got = [(row["entry"], row["at"], row["name"], row["resolution"], row["party"],
                sorted(candidate["uid"] for candidate in row.get("candidates") or []))
               for row in answer.get("participants") or []]
        want = [(row[0], row[1], row[2], row[3], row[4], sorted(row[5])) for row in EXPECTED_PARTICIPANTS]
        self.assertEqual(got, want,
                         f"the namesake was linked to the wrong person, or a resolution was not kept and listed: {got}")
        listed = sorted((row["entry"], row["at"]) for row in answer.get("unresolved") or [])
        self.assertEqual(listed, sorted((row[0], row[1]) for row in EXPECTED_PARTICIPANTS
                                        if row[3] in ("MAYBE", "AMBIGUOUS", "NONE")),
                         f"the namesake was linked to the wrong person, or the plan does not list the unresolved: {listed}")

    def test_a_drafted_uid_whose_name_does_not_match_is_refused(self):
        for at, uid, why in ((3, LYSLE_UID, "a MAYBE"), (1, CALLOWAY_UIDS[0], "an AMBIGUOUS name"),
                             (0, LYSLE_UID, "a MATCH to another record")):
            manifest = self.base()
            manifest["interactions"][0]["participants"][at]["party"] = uid
            got = self.refused(manifest, f"uid-on-{at}")
            self.assertEqual(got, {("survey-scope-thread", f"participants[{at}].party", "party-not-matched")},
                             f"a drafted uid beside a name that does not resolve to it was accepted: {why} gave {got}")
        manifest = self.base()
        manifest["interactions"][1]["participants"][3]["party"] = OKAFOR_UID      # Brennick, Sol: NONE
        got = self.refused(manifest, "uid-on-none")
        self.assertEqual(got, {("quay-meeting", "participants[3].party", "party-not-matched")},
                         f"a drafted uid beside a name that does not resolve to it was accepted: a NONE gave {got}")
        manifest = self.base()
        manifest["interactions"][0]["participants"][0]["party"] = OKAFOR_UID      # its own MATCH: accepted
        code, answer = self.plan(manifest, "uid-on-its-match")
        self.assertEqual((code, answer.get("refusals")), (0, []),
                         f"a drafted uid beside the name that resolves to it was refused: {answer.get('refusals')}")

    # ---- every refusal kind, one planted defect each, nothing written -----------------------------------------
    def defects(self) -> list:
        """(what, the change to the base draft, {(entry, key, code)}): one planted defect per refusal kind."""
        stub = self.read(STUB)["identifiers"][0]["value"]              # the stub's directory id, as written

        def unknown_field(m): m["interactions"][0]["colour"] = "blue"
        def ungoverned_source(m): m["parties"][0]["facts"][0]["source"] = UNINDEXED
        def ungoverned_sources_entry(m): m["sources"].append(NO_RECORD)
        def bad_party_reference(m): m["interactions"][0]["participants"][0]["party"] = NO_RECORD
        def not_matched(m): m["interactions"][0]["participants"][3]["party"] = LYSLE_UID
        def bad_date(m): m["interactions"][0]["occurred"] = "14 March 2026"
        def contact(m): m["parties"][0]["facts"][0]["text"] = f"Reach him on {PLANTED_CONTACT} after six."
        def duplicate(m): m["parties"].append(
            {"key": "okafor-d", "type": "person", "name": "D. Okafor", "identifiers": {"directory_id": stub},
             "identifier_sources": {"directory_id": {"source": STUB, "issuer": "saltmarsh-directory",
                                                     "as_of": "2026-03-14"}}})
        def unknown_key(m): m["interactions"][0]["participants"][2]["party"] = "@nobody"
        def wrong_kind(m): m["interactions"][0]["participants"][2]["party"] = "@quay-meeting"
        def cycle(m):
            m["parties"][0]["relationship_owners"] = [dict(OWNED, owner="@ops-lead")]
            m["parties"].append({"key": "ops-lead", "type": "person", "name": "Harbour Ops lead",
                                 "relationship_owners": [dict(OWNED, owner="@brennick")]})
        def duplicate_key(m): m["parties"].append({"key": "harbour-office", "type": "company", "name": "Harbour office"})

        return [
            ("an unknown field", unknown_field, {("survey-scope-thread", "colour", "unknown-field")}),
            ("a source on disk that is no governed record", ungoverned_source,
             {("brennick", "facts[0].source", "source-not-governed")}),
            ("a listed source nothing holds", ungoverned_sources_entry,
             {("sources", "sources[2]", "source-not-governed")}),
            ("a party uid nothing holds", bad_party_reference,
             {("survey-scope-thread", "participants[0].party", "bad-party-reference")}),
            ("a uid beside a MAYBE", not_matched, {("survey-scope-thread", "participants[3].party", "party-not-matched")}),
            ("a date as prose", bad_date, {("survey-scope-thread", "occurred", "bad-date")}),
            ("a phone number in a fact", contact, {("brennick", "facts[0].text", "contact-detail")}),
            ("a directory id an existing record holds", duplicate,
             {("okafor-d", "identifiers.directory_id", "duplicate-by-identifier")}),
            ("an @key nothing in the batch has", unknown_key,
             {("survey-scope-thread", "participants[2].party", "unknown-key")}),
            ("an @key naming an interaction as a party", wrong_kind,
             {("survey-scope-thread", "participants[2].party", "wrong-kind-key")}),
            ("two owners naming each other", cycle,
             {("brennick", "relationship_owners[0].owner", "reference-cycle"),
              ("ops-lead", "relationship_owners[0].owner", "reference-cycle")}),
            ("a key used twice", duplicate_key, {("harbour-office", "key", "duplicate-key")}),
        ]

    def test_each_refusal_kind_names_its_entry_and_key_and_writes_nothing(self):
        for index, (what, change, expected) in enumerate(self.defects()):
            manifest = self.base()
            change(manifest)
            got = self.refused(manifest, f"defect-{index}")
            self.assertEqual(got, expected, f"a refusal kind did not name its entry and key: {what} gave {got}")

    def test_the_whole_batch_is_refused_together(self):
        manifest, expected = self.base(), set()
        for what, change, named in self.defects():
            if what in ("an @key naming an interaction as a party", "a uid beside a MAYBE"):
                continue                       # the same keys as "an @key nothing in the batch has" and the uid row
            change(manifest)
            expected |= named
        got = self.refused(manifest, "every-defect")
        self.assertEqual(got, expected, f"plan stopped short of the whole batch: missing {sorted(expected - got)}, "
                                        f"extra {sorted(got - expected)}")

    def test_dates_as_written_and_a_null_with_its_note(self):
        for occurred, note, accepted in (("2026-03", None, True), ("2026", None, True), (None, "Not given.", True),
                                         (None, None, False), ("2026-13", None, False), ("2026-03-32", None, False)):
            manifest = self.base()
            manifest["interactions"][1]["occurred"] = occurred
            if note:
                manifest["interactions"][1]["occurred_note"] = note
            code, answer = self.plan(manifest, f"date-{occurred}-{bool(note)}")
            got = _named(answer.get("refusals") or [])
            self.assertEqual(got, set() if accepted else {("quay-meeting", "occurred", "bad-date")},
                             f"a date was not judged by its written shape: {occurred!r} with note {note!r} gave {got}")

    def test_a_duplicate_by_shared_identifier_is_reported_ambiguous_and_never_merged(self):
        manifest = self.base()
        change = next(change for what, change, _named_ in self.defects() if what.startswith("a directory id"))
        change(manifest)
        _code, answer = self.plan(manifest, "duplicate-identifier")
        found = next((item for item in answer.get("refusals") or [] if item.get("code") == "duplicate-by-identifier"), {})
        got = (found.get("status"), [holder.get("uid") for holder in found.get("holders") or []])
        self.assertEqual(got, ("AMBIGUOUS", [OKAFOR_UID]),
                         f"a duplicate by shared identifier was not reported as AMBIGUOUS with its holder: {found}")

    # ---- references inside the batch are symbolic -----------------------------------------------------------
    def test_a_symbol_is_never_a_name(self):
        _code, answer = self.plan(self.base(), "symbol")
        row = next((row for row in answer.get("participants") or [] if row.get("name") == "Brennick, Sol"
                    and row.get("entry") == "survey-scope-thread"), {})
        got = (row.get("resolution"), row.get("party"), row.get("candidates"))
        self.assertEqual(got, ("symbolic", "@brennick", []),
                         f"a symbol was sent to the resolver as a name: the batch's new party reads {got}")
        listed = [(item["entry"], item["at"]) for item in answer.get("unresolved") or []]
        self.assertNotIn(("survey-scope-thread", "participants[2]"), listed,
                         f"a symbol was sent to the resolver as a name: @brennick is listed as unresolved")

    def test_a_record_name_in_party_is_a_proposal_linked_only_when_the_written_name_agrees(self):
        # Ruling 8 (f015084d94a3, Metis concurring): the resolver is asked about the participant's own WRITTEN name.
        # A bare name in `party` is the drafter's proposal: a link is made only when the written name resolves MATCH
        # and the proposal MATCHes the same record; otherwise `party` stays null, the written name and its candidates
        # are kept, and the proposal shows in the review column, never as a link.
        manifest = self.base()
        manifest["interactions"][1]["participants"] += [
            {"name": "Dami", "role": "mentioned", "party": "Okafor, Dami"},          # MAYBE written; MATCH proposed
            {"name": "Okafor, Dami", "role": "mentioned", "party": "Sol Brennick"},  # MATCH written; NONE proposed
            {"name": "Okafor, Dami", "role": "mentioned", "party": "Dami Okafor"},   # both MATCH the same record
            # MATCH written (Dami Okafor, fc0901000001) and MATCH proposed, but a DIFFERENT existing record
            # (Marguerite Lysle, fc0901000002): not the same record, so not linked (T115's B2)
            {"name": "Okafor, Dami", "role": "mentioned", "party": "Marguerite Lysle"}]
        code, answer = self.plan(manifest, "record-name-in-party")
        rows = {(row["entry"], row["at"]): row for row in answer.get("participants") or []}
        ats = ("participants[4]", "participants[5]", "participants[6]", "participants[7]")
        got = []
        for at in ats:
            row = rows.get(("quay-meeting", at)) or {}
            proposed = row.get("proposed") or {}
            got.append((row.get("resolution"), row.get("party"), proposed.get("resolution"), proposed.get("party"),
                        proposed.get("linked")))
        want = [("MAYBE", None, "MATCH", OKAFOR_UID, False), ("MATCH", None, "NONE", None, False),
                ("MATCH", OKAFOR_UID, "MATCH", OKAFOR_UID, True), ("MATCH", None, "MATCH", LYSLE_UID, False)]
        self.assertEqual((code, got), (0, want),
                         f"a name in `party` decided a link the written name does not make: {answer.get('refusals')} {got}")
        listed = {item["at"] for item in answer.get("unresolved") or [] if item["entry"] == "quay-meeting"}
        self.assertEqual(listed & set(ats), {"participants[4]", "participants[5]", "participants[7]"},
                         f"a name in `party` decided a link the written name does not make: listed {sorted(listed)}")
        # Rulings 7 and 8 together (T115's B3): the proposal "Sol Brennick" is a name the batch's own party
        # `brennick` carries, while the written name "Okafor, Dami" is not: the hint comes from the proposal, and
        # nothing is linked by it.
        hints = [((rows.get(("quay-meeting", at)) or {}).get("party"), (rows.get(("quay-meeting", at)) or {}).get("same_batch"))
                 for at in ats]
        self.assertEqual(hints, [(None, []), (None, [{"key": "brennick", "name": "Sol Brennick"}]), (OKAFOR_UID, []),
                                 (None, [])],
                         f"the proposal's same-batch hint is missing, or a hint linked: {hints}")

    def test_an_owner_uid_nothing_holds_is_refused(self):
        # AC3: "a party reference that is neither a uid in the index nor an `@<key>`" (Talos T115's p7): a
        # relationship owner is a party reference too.
        manifest = self.base()
        manifest["parties"][0]["relationship_owners"] = [dict(OWNED, owner=NO_RECORD)]
        code, answer = self.plan(manifest, "owner-uid-nothing-holds")
        got = (code, answer.get("status"), _named(answer.get("refusals") or []))
        self.assertEqual(got, (1, "REFUSED", {("brennick", "relationship_owners[0].owner", "bad-party-reference")}),
                         f"an owner uid nothing holds was accepted: {got}")
        manifest = self.base()
        manifest["parties"][0]["relationship_owners"] = [dict(OWNED, owner=OKAFOR_UID)]
        code, answer = self.plan(manifest, "owner-uid-held")
        self.assertEqual((code, answer.get("refusals")), (0, []),
                         f"an owner uid nothing holds was accepted, or a held one refused: {answer.get('refusals')}")

    def test_a_group_carrying_any_party_is_refused(self):
        # Ruling 9 (f015084d94a3): the interaction capsule's check 9 says "a group has `party: null`", and plan
        # refuses first what apply would refuse: a group carrying ANY party (a uid, an @key, a name) is refused,
        # named for what it is.
        for index, value in enumerate((OKAFOR_UID, "@brennick", "Okafor, Dami")):
            manifest = self.base()
            manifest["interactions"][0]["participants"][4]["party"] = value
            code, answer = self.plan(manifest, f"group-with-a-party-{index}")
            got = (code, answer.get("status"), _named(answer.get("refusals") or []))
            self.assertEqual(got, (1, "REFUSED", {("survey-scope-thread", "participants[4].party", "group-with-a-party")}),
                             f"a group carrying a party was not refused: {value!r} gave {got}")
        # The side the leg-1 rule let through: a group whose own name MATCHes a record and that carries that record's
        # uid (the uid check alone would pass it), refused all the same.
        manifest = self.base()
        manifest["interactions"][0]["participants"][4].update(name="Okafor, Dami", party=OKAFOR_UID)
        code, answer = self.plan(manifest, "group-with-its-own-match")
        got = (code, answer.get("status"), _named(answer.get("refusals") or []))
        self.assertEqual(got, (1, "REFUSED", {("survey-scope-thread", "participants[4].party", "group-with-a-party")}),
                         f"a group carrying a party was not refused: a group whose name MATCHes its uid gave {got}")
        # The other side: a group with `party: null` passes, and is read as a group, not resolved.
        code, answer = self.plan(self.base(), "group-with-null")
        rows = {(row["entry"], row["at"]): row for row in answer.get("participants") or []}
        row = rows.get(("survey-scope-thread", "participants[4]")) or {}
        got = (code, answer.get("refusals"), row.get("resolution"), row.get("party"))
        self.assertEqual(got, (0, [], "group", None),
                         f"a group carrying a party was not refused, or a group with party null did not pass: {got}")

    def test_a_same_batch_name_is_a_hint_never_a_link(self):
        # Ruling 7: inside a batch only @key links. "Brennick, Sol" in the quay meeting is resolved against the Studio
        # (NONE) and left null; the review column says the batch's party `brennick` carries that name, as a hint.
        _code, answer = self.plan(self.base(), "same-batch-hint")
        rows = {(row["entry"], row["at"]): row for row in answer.get("participants") or []}
        row = rows.get(("quay-meeting", "participants[3]")) or {}
        got = (row.get("resolution"), row.get("party"), row.get("same_batch"))
        self.assertEqual(got, ("NONE", None, [{"key": "brennick", "name": "Sol Brennick"}]),
                         f"a same-batch name hint turned into a link, or is missing: {got}")
        printed = self.s.extract("plan", str(self.manifests / "same-batch-hint.yaml")).stdout
        self.assertIn("hint: entry brennick of this batch carries this name, never linked", printed,
                      f"a same-batch name hint turned into a link, or is not printed: {printed[-700:]}")

    def test_an_identifier_without_its_date_is_refused_with_the_way_forward(self):
        # Ruling 6 as corrected: the person and company capsules' check 9 require an identifier's source to carry
        # source, issuer AND as_of. With its stated date it passes; with `as_of` left out, and with `as_of: null`,
        # it is refused by entry and key, and the refusal gives the two ways forward as ruled. The tool supplies no
        # date of any kind.
        # For a person (party 0, brennick) and a company (party 1, harbour-office), each with an identifier its
        # check 9 requires a complete source for.
        for party, key, ident, value, issuer in ((0, "brennick", "directory_id", GUID_B, "saltmarsh-directory"),
                                                 (1, "harbour-office", "registry_no", "HRB-20931", "saltmarsh-registry")):
            stated = {"source": SALTMARSH, "issuer": issuer, "as_of": "2026-03-14"}
            for label, sibling, refused in (("stated", stated, False),
                                            ("left-out", {k: v for k, v in stated.items() if k != "as_of"}, True),
                                            ("null", dict(stated, as_of=None), True)):
                manifest = self.base()
                manifest["parties"][party]["identifiers"] = {ident: value}
                manifest["parties"][party]["identifier_sources"] = {ident: sibling}
                code, answer = self.plan(manifest, f"identifier-date-{key}-{label}")
                refusals = answer.get("refusals") or []
                if not refused:
                    self.assertEqual((code, refusals), (0, []),
                                     f"an identifier with its stated date was refused ({key}): {refusals}")
                    continue
                got = (code, _named(refusals))
                self.assertEqual(got, (1, {(key, f"identifier_sources.{ident}.as_of", "identifier-without-date")}),
                                 f"an identifier without its date was not refused by entry and key ({key}, {label}): "
                                 f"{got}")
                cause = str(refusals[0].get("cause"))
                for words in ("Give the date the source itself states",
                              "take the identifier out of the draft and write it in that entry's review text",
                              "until then it is in the source and the manifest's review text only",
                              "this tool supplies no date of any kind"):
                    self.assertIn(words, cause, f"an identifier without its date was refused without its way forward "
                                                f"({key}, {label}): {cause}")
        # The types' own exceptions stay, neither widened nor narrowed (Metis G153's 1906): a company's email_domain
        # with no source entry, and a person's legacy m365_person_id whose source gives no date (the person check
        # only warns), each pass.
        manifest = self.base()
        manifest["parties"][1]["identifiers"] = {"email_domain": "saltmarsh-harbour.example"}
        manifest["parties"][0]["identifiers"] = {"m365_person_id": "7a1c3e5f-9b2d-4f60-8c14-e3a5b7d9f0c2"}
        manifest["parties"][0]["identifier_sources"] = {"m365_person_id": {"source": SALTMARSH, "issuer": "saltmarsh-tenant"}}
        code, answer = self.plan(manifest, "identifier-date-exceptions")
        self.assertEqual((code, answer.get("refusals")), (0, []),
                         f"an identifier without its date was refused where the type's own exception allows it: "
                         f"{answer.get('refusals')}")

    # ---- ruling 10: whatever apply's type checks would refuse, plan refuses first (one test per family) -------
    def type_checked(self, manifest: dict, label: str):
        code, answer = self.plan(manifest, label)
        return code, _named(answer.get("refusals") or [])

    def test_the_person_check_family_runs_before_apply(self):
        manifest = self.base()     # an identifier whose source names no issuer: person check 9 (ERROR) at apply
        manifest["parties"][0]["identifiers"] = {"directory_id": GUID_B}
        manifest["parties"][0]["identifier_sources"] = {"directory_id": {"source": SALTMARSH, "as_of": "2026-03-14"}}
        got = self.type_checked(manifest, "person-family")
        self.assertEqual(got, (1, {("brennick", "person-identifiers-valid", "type-check")}),
                         f"apply's type checks would refuse a record plan accepted: the person family gave {got}")

    def test_the_company_check_family_runs_before_apply(self):
        manifest = self.base()     # a role outside the company capsule's enum: company-roles-valid (ERROR) at apply
        manifest["parties"][1]["roles"][0]["role"] = "friend"
        got = self.type_checked(manifest, "company-family")
        self.assertEqual(got, (1, {("harbour-office", "company-roles-valid", "type-check")}),
                         f"apply's type checks would refuse a record plan accepted: the company family gave {got}")

    def test_a_stand_in_uid_is_never_printed(self):
        # Ruling 10's stand-in uids are never printed (T115's B4). interaction-parties-distinct prints the party it
        # finds both attended and invited; for the batch's own party, reached by @brennick, that party is the
        # in-memory stand-in, so the refusal must name it by its @key and carry no stand-in.
        manifest = self.base()
        manifest["interactions"][1]["participants"] += [
            {"name": "Brennick, Sol", "role": "invited", "party": "@brennick"},
            {"name": "Sol Brennick", "role": "attended", "party": "@brennick"}]
        code, answer = self.plan(manifest, "stand-in-in-a-message")
        refusals = answer.get("refusals") or []
        causes = " ".join(str(item.get("cause")) for item in refusals)
        got = (code, _named(refusals), "@brennick" in causes, re.findall(r"\b0{6}[0-9a-f]{6}\b", causes))
        self.assertEqual(got, (1, {("quay-meeting", "interaction-parties-distinct", "type-check")}, True, []),
                         f"a stand-in uid was printed instead of its @key: {got} {causes[:400]}")

    def test_the_interaction_check_family_runs_before_apply(self):
        manifest = self.base()     # `author` in a meeting: interaction-roles-fit-type (ERROR) at apply
        manifest["interactions"][1]["participants"][0]["role"] = "author"
        got = self.type_checked(manifest, "interaction-family")
        self.assertEqual(got, (1, {("quay-meeting", "interaction-roles-fit-type", "type-check")}),
                         f"apply's type checks would refuse a record plan accepted: the interaction family gave {got}")


# ==== EXTRACTION, leg 2 (AC4, checkpoint 1): apply as far as a finished record and its receipt entry ===============
RUNS_REL = ".tropo-studio/extraction-runs"
REBUILD_TOOL = "python3 vault/tools/tropo-rebuild-index.py"
NEIGHBOUR_UID = "fc09000000aa"       # an invented uid in the corpus's range (asserted absent before each case)
NEIGHBOUR_LINE = "A line a neighbour wrote while the extraction was running."
NEIGHBOUR_TEXT = f"""---
uid: {NEIGHBOUR_UID}
type: note
title: A neighbour's note, written during an extraction
refs:
  - {SALTMARSH}
state: active
extraction_scope: ship
created: '2026-10-10'
modified: '2026-10-10'
schema_version: 2
governed_by: 8dd772a0
---

{NEIGHBOUR_LINE} It cites [{SALTMARSH}]({SALTMARSH}.md).
"""
STRAY_UID = "fc09000000bb"           # a file a neighbour leaves in vault/files without indexing it
STRAY_TEXT = NEIGHBOUR_TEXT.replace(NEIGHBOUR_UID, STRAY_UID)
#: The mint order the apply draft must produce: `ops-lead` names `@brennick` as an owner, so `brennick` is minted
#: first although it is listed second; then the company; then the interaction.
APPLY_ORDER = ["brennick", "ops-lead", "harbour-office", "survey-scope-thread"]
#: Ruling 14: the apply Studio's human principal and that principal's own statement (a note with surfaced_by), so a
#: manifest can ask for a FULLY FORMED confirmation (confirmed_by that principal, confirmed_on, confirmed_source the
#: statement), which only the ceiling refuses. Planted before the one index build; neither is a party record.
APPLY_PRINCIPAL_UID = "fc0903000001"
APPLY_STATEMENT_UID = "fc0903000002"
APPLY_AUTHORITY = {
    f"{APPLY_PRINCIPAL_UID}.md": f"""---
uid: '{APPLY_PRINCIPAL_UID}'
type: principal
title: "Isolde Varga — Principal"
name: isolde-varga
principal_class: human
slug: "isolde-varga"
slug_aliases:
  - isolde-varga
status: active
extraction_scope: ship
created: '2026-10-10'
created_by: "fixture"
created_by_activation_uid: null
modified: '2026-10-10'
modified_by: "fixture"
schema_version: 2
capsule_version: '1.1'
governed_by: 8dd772a0
---

# Isolde Varga — Principal

## Who
Isolde Varga is the human principal of this fixture Studio: invented for the apply tests.

## Accountability scope
The extraction batches of this Studio are reviewed by Isolde.
""",
    f"statement-of-isolde-varga-{APPLY_STATEMENT_UID}.md": f"""---
uid: {APPLY_STATEMENT_UID}
type: note
title: Statement of Isolde Varga, 2026-10-09
captured_by: fixture
surfaced_by: {APPLY_PRINCIPAL_UID}
description: The principal's own words, recorded verbatim.
state: active
extraction_scope: ship
created: '2026-10-10'
modified: '2026-10-10'
schema_version: 2
governed_by: 8dd772a0
---

# Statement of Isolde Varga, 2026-10-09

The survey scope thread was answered, and the draft scope was promised by Friday.
""",
}


class ExtractionApplyStudio(ExtractionStudio):
    """The extraction corpus indexed once, with the principal and the statement of ruling 14 written before that
    build and NOTHING planted after it: a file in vault/files that the index does not hold is a derivation input the
    sealed writer refuses every incremental write over, the minter's birth included (the read class plants one on
    purpose; apply must not meet it)."""

    def __init__(self, label: str) -> None:
        self._seeded = False
        ScratchStudio.__init__(self, prefix=f"extraction-{label}-", strict=True)

    def rebuild_index(self) -> None:
        if not self._seeded:
            for name, text in APPLY_AUTHORITY.items():
                path = self.root / "vault" / "files" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        ExtractionStudio.rebuild_index(self)

    def uid_set(self) -> set:
        """THE UID COUNTER: every uid the index holds (both surfaces) and every uid a file under vault/files names."""
        out = set()
        for name in ("00-index.jsonl", "00-archive-index.jsonl"):
            path = self.root / "vault" / name
            for line in (path.read_text(encoding="utf-8").splitlines() if path.exists() else []):
                if line.strip():
                    out.add(json.loads(line).get("uid"))
        for path in (self.root / "vault" / "files").glob("*.md"):
            match = re.search(r"([0-9a-f]{12})\.md$", path.name)
            if match:
                out.add(match.group(1))
        return out

    def rows_of(self, uid: str) -> dict:
        """The index's lines for `uid`: rows in both JSON-lines surfaces, in SQLite `entries` and `entries_fts`, and
        its edges (read immutable: the read creates no sidecar in the Studio)."""
        jsonl = sum(1 for name in ("00-index.jsonl", "00-archive-index.jsonl")
                    for line in (self.root / "vault" / name).read_text(encoding="utf-8").splitlines()
                    if line.strip() and str(json.loads(line).get("uid")) == uid)
        con = sqlite3.connect(f"{(self.root / 'vault' / '00-index.sqlite').as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            return {"jsonl": jsonl,
                    "entries": con.execute("SELECT count(*) FROM entries WHERE uid = ?", (uid,)).fetchone()[0],
                    "entries_fts": con.execute("SELECT count(*) FROM entries_fts WHERE uid = ?", (uid,)).fetchone()[0],
                    "edges": con.execute("SELECT count(*) FROM edges WHERE src_uid = ?", (uid,)).fetchone()[0]}
        finally:
            con.close()

    def fts_text(self, uid: str) -> str:
        con = sqlite3.connect(f"{(self.root / 'vault' / '00-index.sqlite').as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            return " ".join(str(cell) for row in con.execute("SELECT * FROM entries_fts WHERE uid = ?", (uid,))
                            for cell in row)
        finally:
            con.close()

    def file_of(self, uid: str):
        hits = sorted((self.root / "vault" / "files").glob(f"*{uid}.md"))
        return hits[0] if len(hits) == 1 else None

    def frontmatter_of(self, uid: str) -> dict:
        path = self.file_of(uid)
        if path is None:
            raise AssertionError(f"FIXTURE DID NOT PLANT: no file for {uid}")
        raw = path.read_text(encoding="utf-8")
        return yaml.safe_load(raw[4:raw.find("\n---\n", 3)]) or {}


def _isolate_in_process_lib(case: unittest.TestCase) -> None:
    """The in-process load of a scratch Studio's tool imports that Studio's `lib` and puts its tools folder on
    `sys.path`, and the tool imports more of `lib` lazily while it runs; left there, a later in-process test reads a
    closed Studio's `lib` and its principal resolver fails closed (T116, job 22: the five curation tests that went red
    only when ApplyIsTypedAtomicAndResumable ran before them, at b12d8746f as at the leg 3 tip). Every test that loads
    a tool in process calls this first: when it ends, every `lib` module it added or replaced is put back and `sys.path`
    is restored."""
    modules = {k: v for k, v in sys.modules.items() if k == "lib" or k.startswith("lib.")}
    path = list(sys.path)

    def restore() -> None:
        for name in [k for k in sys.modules if (k == "lib" or k.startswith("lib.")) and k not in modules]:
            del sys.modules[name]
        sys.modules.update(modules)
        sys.path[:] = path
    case.addCleanup(restore)


def _extract_tool_in(root: Path):
    """The scratch Studio's own extraction tool, loaded in this process (its children, the minter and the sealed
    writer, stay real processes), so a test can inject a failure between an entry's steps."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"tropo_extract_parties_at_{abs(hash(str(root)))}",
                                                  root / "vault" / "tools" / "tropo-extract-parties.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "apply", None)):
        raise AssertionError("tropo-extract-parties.py has no apply: the apply of AC4 is not built yet")
    return module


APPEND = ("import sys, pathlib; p = pathlib.Path(sys.argv[1]); "
          "p.write_text(p.read_text(encoding='utf-8') + sys.argv[2] + chr(10), encoding='utf-8')")


class _BirthWatch:
    """THE IN-PROCESS BIRTH WATCH (ruling 12 of f015084d94a3: apply births through the typed minter's own
    `prepare_birth` and its sealed-writer transaction, in this process, so a subprocess spy cannot see a birth).
    Installed over the tool module an apply runs, it records every call to `prepare_birth` on the minter the tool's
    `load_minter` returns, and every call to the tool's `persist_birth`; each call goes through to the real one. On
    installing it proves itself: one probe through each name must be recorded exactly once (a probe goes no further)
    and is then forgotten, so a watch that records nothing can never pass a zero-birth check. `window(prepared)`, when
    given, runs at the `at`-th birth the minter prepares, after it returns and before anything is persisted."""

    PROBE = "the-watch's-own-probe"

    def __init__(self, window=None, at: int = 2) -> None:
        self.window, self.at = window, at
        self.prepared, self.persisted = [], []

    @contextlib.contextmanager
    def installed(self, tool, root: Path):
        watch, real_load, real_persist = self, tool.load_minter, tool.persist_birth

        class Minter:
            def __init__(self, module):
                self._module = module

            def __getattr__(self, name):
                return getattr(self._module, name)

            def prepare_birth(self, type_name, **kwargs):
                watch.prepared.append({"type": type_name, "author": kwargs.get("author")})
                if type_name == watch.PROBE:
                    return None
                prepared = self._module.prepare_birth(type_name, **kwargs)
                watch.prepared[-1].update(uid=prepared.uid, path=prepared.path)
                if watch.window is not None and len(watch.prepared) == watch.at:
                    watch.window(prepared)
                return prepared

        def load_minter(at):
            return Minter(real_load(at))

        def persist_birth(minter, prepared):
            watch.persisted.append(prepared if prepared == watch.PROBE else getattr(prepared, "uid", None))
            if prepared == watch.PROBE:
                return None
            return real_persist(minter, prepared)

        with mock.patch.object(tool, "load_minter", load_minter), mock.patch.object(tool, "persist_birth", persist_birth):
            tool.load_minter(root).prepare_birth(self.PROBE)
            tool.persist_birth(None, self.PROBE)
            if (len(self.prepared), len(self.persisted)) != (1, 1):
                raise AssertionError(f"FIXTURE DID NOT PLANT: the birth watch did not record its probes exactly once: "
                                     f"{self.prepared} {self.persisted}")
            self.prepared.clear()
            self.persisted.clear()
            yield self


# ==== AC4, checkpoint 1 ======================================================================================
class ApplyIsTypedAtomicAndResumable(unittest.TestCase):
    """AC4, part one (leg 2, checkpoint 1): `apply` plans the whole manifest first and spends no uid when the plan
    refuses; takes one extraction lock; for each key in the plan's mint order births the record through the typed
    minter, substitutes each @key with the uid minted for it before the record that holds it is written, fills it
    with the builder plan uses, refreshes its row through the sealed writer, checks it with check-one and writes
    the receipt entry; on a failure after a birth, undoes that entry BY REMOVAL (ruling 4 as replaced: its own file,
    then its own rows by uid through the sealed writer, never bytes put back), keeps every earlier finished entry,
    and reports a cleanup the sealed writer refuses with the uid and the finishing command, never as a rollback.
    AC1's readback of the written records lives here too. Checkpoint 2: a complete receipt is immutable (the same
    manifest applied again writes nothing and reports its entries unchanged); a different manifest under an existing
    run id is refused naming both hashes; a partial run resumes only its own manifest, never touching a finished
    entry; a second apply of the same run meets the lock; a resume retries a refused removal and never touches a
    record another writer changed until the principal has cleared it. Verify is checkpoint 3."""

    def setUp(self):
        _isolate_in_process_lib(self)
        self.s = ExtractionApplyStudio("apply")
        self.addCleanup(self.s.close)

    # ---- helpers ------------------------------------------------------------------------------------------------
    def read(self, uid: str) -> dict:
        proc = self.s.extract("--json", "read", uid)
        answer = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
        if answer.get("status") != "OK":
            raise AssertionError(f"FIXTURE DID NOT PLANT: read {uid} answered {(proc.stdout + proc.stderr)[-400:]}")
        return answer

    def draft(self) -> dict:
        """A valid draft built from read's answers in this Studio: three parties (one naming another as its owner by
        @key, so the mint order is not the listing order), and the saltmarsh thread naming the new person by @key."""
        thread = self.read(SALTMARSH)
        top = [line for line in thread["lines"] if line["kind"] == "header" and line["quote_depth"] == 0]
        sent = next(line["value"] for line in top if line["field"] == "Sent")
        people = []
        for line in top:
            for name in (line["names"] if line["field"] in DRAFTED_ROLES else []):
                written, role = name["name"], DRAFTED_ROLES[line["field"]]
                if written.endswith(" (group)"):
                    people.append({"name": written[:-len(" (group)")], "role": role, "group": True, "party": None})
                elif written == "Brennick, Sol":
                    people.append({"name": written, "role": role, "party": "@brennick"})
                else:
                    people.append({"name": written, "role": role})
        author = next(line["names"][0]["name"] for line in thread["lines"] if line["kind"] == "author")
        return {
            "batch": {"run": "apply-the-thread", "executive": "fixture-drafter", "scope": "private"},
            "sources": [SALTMARSH],
            "parties": [
                {"key": "ops-lead", "type": "person", "name": "Harbour Ops lead",
                 "relationship_owners": [dict(OWNED, owner="@brennick")],
                 "review": "Named in the thread's group; who leads it is not in the source."},
                {"key": "brennick", "type": "person", "name": "Sol Brennick", "aliases": [author],
                 "facts": [{"text": "Wrote the survey dossier.", "source": SALTMARSH, "as_of": "2026-03-18"}],
                 "review": "No record holds this name; the thread names him as a direct recipient."},
                {"key": "harbour-office", "type": "company", "name": "Saltmarsh harbour office",
                 "roles": [{"role": "partner", "source": SALTMARSH}]},
            ],
            "interactions": [
                {"key": "survey-scope-thread", "title": f"{sent[:10]} The survey scope thread is answered",
                 "interaction_type": "email", "occurrence": "occurred", "occurred": sent[:10],
                 "occurred_time": sent[11:], "participants": people,
                 "source": {"uid": SALTMARSH, "where": "Pasted thread", "basis": "primary"},
                 "summary": "The survey scope thread was answered with a promise of the draft scope by Friday."},
            ],
            "tasks": [],
        }

    def manifest(self, data: dict, label: str) -> Path:
        folder = self.s.base / "manifests"
        folder.mkdir(exist_ok=True)
        path = folder / f"{label}.yaml"
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        return path

    def apply(self, data: dict, label: str, watch=None, **patches) -> tuple:
        """(the tool module, the answer) of one in-process apply, with the Studio's scrubbed environment, each
        `name=replacement` patched over the tool module for the run (a failure injected between steps), and the
        `watch` (a _BirthWatch) installed over the module the run uses."""
        tool = _extract_tool_in(self.s.root)
        path = self.manifest(data, label)
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(os.environ, self.s.env(), clear=True))
            for name, replacement in patches.items():
                stack.enter_context(mock.patch.object(tool, name, replacement))
            if watch is not None:
                stack.enter_context(watch.installed(tool, self.s.root))
            answer = tool.apply(self.s.root, str(path))
        return tool, answer

    def receipt(self, run: str = "apply-the-thread") -> dict:
        path = self.s.root / RUNS_REL / f"{run}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def injected_after_the_first(self, tool, name: str, window=None):
        """`name` of the tool, wrapped: the first entry runs it as it is; the second entry runs `window` (the
        neighbour's moment) and then fails, after its birth."""
        real, calls = getattr(tool, name), []

        def wrapped(*args, **kwargs):
            calls.append(args)
            if len(calls) == 2:
                if window is not None:
                    window()
                raise RuntimeError(f"injected by the test: at {name} of the second entry")
            return real(*args, **kwargs)
        return wrapped, calls

    # ---- a refused plan spends nothing ---------------------------------------------------------------------------
    def test_a_refused_plan_spends_no_uid(self):
        data = self.draft()
        data["interactions"][0]["colour"] = "blue"              # one defect, in the last entry minted
        before, uids, watch = self.s.state(), self.s.uid_set(), _BirthWatch()
        with _MinterSpy() as spy:
            _tool, answer = self.apply(data, "refused", watch=watch)
        self.assertEqual((answer.get("status"), (answer.get("refusal") or {}).get("code")), ("REFUSED", "manifest-refused"),
                         f"a refused plan was applied: {answer.get('status')} {answer.get('refusal')}")
        self.assertEqual(spy.calls, [], f"a refused plan spent a uid: planning started the typed minter {spy.calls}")
        self.assertEqual((watch.prepared, watch.persisted), ([], []),
                         f"a refused plan spent a uid: planning prepared or persisted a birth through the typed minter "
                         f"in this process: {watch.prepared} {watch.persisted}")
        self.assertEqual(sorted(self.s.uid_set() - uids), [], "a refused plan spent a uid: the uid counter moved")
        self.assertEqual(_changed(before, self.s.state()), [], "a refused plan spent a uid or wrote a byte")

    # ---- one lock -----------------------------------------------------------------------------------------------
    def test_a_held_lock_refuses_and_writes_nothing(self):
        lock = self.s.root / RUNS_REL / "apply.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text('{"run": "another", "pid": 1}\n', encoding="utf-8")
        before, uids, watch = self.s.state(), self.s.uid_set(), _BirthWatch()
        with _MinterSpy() as spy:
            _tool, answer = self.apply(self.draft(), "locked", watch=watch)
        got = (answer.get("status"), (answer.get("refusal") or {}).get("code"), spy.calls, watch.prepared,
               sorted(self.s.uid_set() - uids), _changed(before, self.s.state()), lock.exists())
        self.assertEqual(got, ("REFUSED", "lock-held", [], [], [], [], True),
                         f"a second apply did not meet the held lock and stop: {got}")

    # ---- a clean batch -------------------------------------------------------------------------------------------
    def test_a_clean_batch_is_born_in_order_with_every_key_substituted(self):
        data, watch = self.draft(), _BirthWatch()
        with _MinterSpy() as spy:
            tool, answer = self.apply(data, "clean", watch=watch)
        self.assertEqual((answer.get("status"), answer.get("refusal")), ("APPLIED", None),
                         f"a clean batch was not applied: {answer.get('refusal')}")
        receipt = self.receipt()
        keys = [entry.get("key") for entry in receipt.get("entries") or []]
        self.assertEqual(keys, APPLY_ORDER, f"the records were not born in the plan's mint order: {keys}")
        uids = {entry["key"]: entry.get("uid") for entry in receipt["entries"]}
        # ruling 12: each record born in this process through the minter's prepare_birth and its sealed-writer
        # transaction, one by one, never by a minter subprocess
        types = {entry["key"]: entry.get("type") for entry in receipt["entries"]}
        got = ([(b["type"], b["author"], b.get("uid")) for b in watch.prepared], watch.persisted, spy.calls)
        self.assertEqual(got, ([(types[k], "fixture-drafter", uids[k]) for k in APPLY_ORDER],
                               [uids[k] for k in APPLY_ORDER], []),
                         f"the records were not born one by one through the typed minter's prepare_birth and its "
                         f"transaction, in this process: {got}")
        # every @key substituted, before the record that holds it was written
        owner = (self.s.frontmatter_of(uids["ops-lead"]).get("relationship_owners") or [{}])[0].get("owner")
        thread = self.s.frontmatter_of(uids["survey-scope-thread"])
        parties = [part.get("party") for part in thread.get("participants") or []]
        self.assertEqual(owner, uids["brennick"], f"an @key was not substituted by the minted uid: the owner is {owner}")
        self.assertIn(uids["brennick"], parties, f"an @key was not substituted by the minted uid: parties {parties}")
        left = [uid for uid in uids.values() if re.search(r'"@[a-z0-9]', json.dumps(self.s.frontmatter_of(uid)))]
        self.assertEqual(left, [], f"an @key was not substituted by the minted uid: still in {left}")
        # each record found by search, its rows what the sealed writer's own targeted rebuild gives, none stale
        for key, uid in uids.items():
            rows = self.s.rows_of(uid)
            self.assertEqual((rows["jsonl"], rows["entries"], rows["entries_fts"]), (1, 1, 1),
                             f"the record of {key} is not in the index through the sealed writer: {rows}")
        name = data["parties"][1]["name"]
        self.assertIn(name, self.s.fts_text(uids["brennick"]), f"search does not find {name!r} in its own record")
        assert_rows_are_a_targeted_rebuild(self, self.s, list(uids.values()), "applied")
        # the receipt
        sha = hashlib.sha256((self.s.base / "manifests" / "clean.yaml").read_bytes()).hexdigest()
        got = (receipt.get("run"), receipt.get("manifest_sha256"), receipt.get("complete"),
               receipt.get("snapshot_sha256") == _lib("parties_draft").digest(receipt.get("snapshot")),
               [entry.get("outcome") for entry in receipt["entries"]])
        self.assertEqual(got, ("apply-the-thread", sha, True, True, ["finished"] * len(APPLY_ORDER)),
                         f"the receipt does not hold the run, the manifest's sha256, its snapshot and digest, each "
                         f"entry finished and complete: {got}")

    # ---- AC1's readback: what apply wrote claims no more than a draft -----------------------------------------
    def test_the_written_records_hold_no_more_than_a_draft(self):
        _tool, answer = self.apply(self.draft(), "readback")
        self.assertEqual(answer.get("status"), "APPLIED", f"FIXTURE DID NOT PLANT: {answer.get('refusal')}")
        uids = {entry["key"]: entry["uid"] for entry in self.receipt()["entries"]}
        for key, uid in uids.items():
            fm = self.s.frontmatter_of(uid)
            said = json.dumps(fm)
            levels = [item.get("level") for field in ("facts", "affiliations", "roles", "relationship_owners")
                      for item in fm.get(field) or [] if isinstance(item, dict)]
            own = [fm.get("level")] if fm.get("type") == "interaction" else []
            got = (fm.get("status") if fm.get("type") != "interaction" else "proposed", sorted(set(levels + own)),
                   fm.get("extraction_scope"), [c for c in CONFIRMED if c in said], fm.get("created_by"))
            self.assertEqual(got, ("proposed", sorted(set(["unverified"] * bool(levels + own))), "private", [],
                                   "fixture-drafter"),
                             f"a written record claims more than a draft: {key} {got}")
            row = index_rows(self.s.root, [uid]).get(("sqlite", uid))
            self.assertTrue(row and json.loads(row[4]).get("extraction_scope") == "private",
                            f"a written record claims more than a draft: {key}'s index row is not private: {row}")
        # A manifest that asks for more is refused and writes nothing; with the ceiling removed (its control) each is
        # written, and this readback sees it. `sourced` on a fact is a level the type checks allow. `confirmed` is
        # asked FULLY FORMED (ruling 14): the interaction confirmed by the Studio's human principal, on a date, citing
        # that principal's own statement, which the type checks accept; an agent's draft still may not confirm.
        asks = {
            "sourced": lambda data: data["parties"][1]["facts"][0].update(level="sourced"),
            "confirmed": lambda data: data["interactions"][0].update(
                level="confirmed", confirmed_by=APPLY_PRINCIPAL_UID, confirmed_on="2026-10-09",
                confirmed_source=APPLY_STATEMENT_UID),
        }
        for label, ask in asks.items():
            with self.subTest(asks=label):
                data = self.draft()
                data["batch"]["run"] = f"asks-{label}"
                ask(data)
                uids_before = self.s.uid_set()
                _tool, answer = self.apply(data, f"asks-{label}")
                written = sorted(self.s.uid_set() - uids_before)
                fms = [self.s.frontmatter_of(uid) for uid in written if self.s.file_of(uid) is not None]
                levels = sorted({str(fm.get("level")) for fm in fms if fm.get("type") == "interaction"}
                                | {str(item.get("level")) for fm in fms for field in ("facts", "affiliations", "roles")
                                   for item in fm.get(field) or [] if isinstance(item, dict)})
                confirmers = sorted({str(fm.get("confirmed_by")) for fm in fms if fm.get("confirmed_by")})
                self.assertEqual((answer.get("status"), written), ("REFUSED", []),
                                 f"a manifest-requested level above the ceiling was written ({label}): "
                                 f"{answer.get('status')}, minted {written}, holding level(s) {levels} and "
                                 f"confirmed_by {confirmers}")

    # ---- a failure after the first entry: no half record --------------------------------------------------------
    def test_a_failure_after_the_first_entry_leaves_no_half_record(self):
        # The failure injected at each step after the second entry's birth: before its fill, before its refresh
        # through the sealed writer, before its check (each a run of its own in this Studio).
        for step in ("fill_record", "refresh_row", "check_record"):
            with self.subTest(step=step):
                run = f"half-{step.replace('_', '-')}"
                data = self.draft()
                data["batch"]["run"] = run
                tool = _extract_tool_in(self.s.root)
                wrapped, calls = self.injected_after_the_first(tool, step)
                _tool, answer = self.apply(data, run, **{step: wrapped})
                receipt = self.receipt(run)
                entries = receipt.get("entries") or []
                got = [(entry.get("key"), entry.get("outcome")) for entry in entries]
                self.assertEqual(got, [("brennick", "finished"), ("ops-lead", "failed")],
                                 f"a half record was left, or the failure did not stop the run at the second entry "
                                 f"({step}): the receipt says {got}")
                first, second = entries[0]["uid"], entries[1]["uid"]
                self.assertIsNotNone(self.s.file_of(first),
                                     f"a failure after the first entry removed the finished record ({step})")
                self.assertEqual(self.s.rows_of(first)["entries"], 1,
                                 f"a failure after the first entry removed the finished record's row ({step})")
                self.assertIsNone(self.s.file_of(second),
                                  f"a half record was left: the failed entry's file {second} is on disk ({step})")
                self.assertEqual({k: v for k, v in self.s.rows_of(second).items() if v}, {},
                                 f"a half record was left: the failed entry's rows are in the index ({step}): "
                                 f"{self.s.rows_of(second)}")
                self.assertEqual((answer.get("status"), answer.get("rolled_back"), receipt.get("complete")),
                                 ("REFUSED", True, False),
                                 f"a half record was left, or the failure was not refused ({step}): "
                                 f"{answer.get('refusal')}")

    # ---- the neighbour proof (ruling 4 as replaced) ---------------------------------------------------------------
    def test_a_neighbours_row_written_in_the_window_is_kept(self):
        """Between the second entry's birth and its failure a real child process writes a note and refreshes its own
        row through the sealed writer (`--only`). Undo by removal takes the failed entry's own file and rows and
        nothing else: the neighbour's rows (JSON lines, entries, entries_fts, its edge) are still there, and the
        sealed writer still trusts its seal (it accepts a targeted refresh, and the rows equal what that gives)."""
        if self.s.file_of(NEIGHBOUR_UID) is not None or any(self.s.rows_of(NEIGHBOUR_UID).values()):
            raise AssertionError("FIXTURE DID NOT PLANT: the neighbour's invented uid is already in the Studio")
        wrote = {}

        def neighbour():
            note = self.s.root / "vault" / "files" / f"a-neighbours-note-{NEIGHBOUR_UID}.md"
            a = subprocess.run([sys.executable, "-c", "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text("
                                "sys.argv[2], encoding='utf-8')", str(note), NEIGHBOUR_TEXT],
                               env=self.s.env(), capture_output=True, text=True)
            b = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", NEIGHBOUR_UID)
            wrote.update(note=a.returncode, only=b.returncode, rows=self.s.rows_of(NEIGHBOUR_UID),
                         said=((b.stdout + b.stderr).strip().splitlines() or [""])[-1][:200])

        tool = _extract_tool_in(self.s.root)
        wrapped, calls = self.injected_after_the_first(tool, "fill_record", neighbour)
        _tool, answer = self.apply(self.draft(), "neighbour", fill_record=wrapped)
        sys.stderr.write(f"\nNEIGHBOUR: {json.dumps(wrote)}\nANSWER: {json.dumps(answer, default=str)[:1500]}\n")
        rows = wrote.get("rows") or {}
        if (wrote.get("note"), wrote.get("only"), rows.get("jsonl"), rows.get("entries"), rows.get("entries_fts")) \
                != (0, 0, 1, 1, 1) or not rows.get("edges"):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the neighbour's writes in the window: {wrote}")
        after = self.s.rows_of(NEIGHBOUR_UID)
        self.assertEqual(after, rows, f"the neighbour's index row written during the failed apply was lost: {after}")
        self.assertIsNotNone(self.s.file_of(NEIGHBOUR_UID), "the neighbour's note was removed by the failed apply")
        second = (self.receipt().get("entries") or [{}, {}])[1].get("uid")
        cleanup = answer.get("cleanup") or {}
        if cleanup.get("rows_removed"):
            self.assertEqual({k: v for k, v in self.s.rows_of(second).items() if v}, {},
                             f"the failed entry's rows are still in the index though the answer says removed")
        else:
            self.assertIn(second, (answer.get("refusal") or {}).get("cause", ""),
                          f"the failed entry's rows stay and the answer does not say so: {answer.get('refusal')}")
        proc = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--only", NEIGHBOUR_UID)
        self.assertEqual(proc.returncode, 0, f"the sealed writer no longer trusts its seal after the failed apply: "
                                             f"{(proc.stdout + proc.stderr)[-400:]}")
        self.assertEqual(self.s.rows_of(NEIGHBOUR_UID), rows,
                         "the neighbour's index row written during the failed apply was lost (after a targeted refresh)")

    # ---- a cleanup the sealed writer refuses ----------------------------------------------------------------------
    def test_a_cleanup_the_sealed_writer_refuses_is_reported_and_kept(self):
        """A neighbour leaves a file in vault/files without indexing it, between the second entry's birth and its
        failure; the sealed writer then refuses to remove the failed entry's rows (an unrelated derivation input it
        does not hold). That is an incomplete rollback: the answer is a refusal naming the uid and printing the
        finishing command whole, in backquotes; the receipt keeps both; nothing says it was rolled back."""
        def neighbour():
            (self.s.root / "vault" / "files" / f"a-stray-note-{STRAY_UID}.md").write_text(STRAY_TEXT, encoding="utf-8")

        tool = _extract_tool_in(self.s.root)
        wrapped, calls = self.injected_after_the_first(tool, "fill_record", neighbour)
        _tool, answer = self.apply(self.draft(), "refused-cleanup", fill_record=wrapped)
        entries = self.receipt().get("entries") or []
        second = entries[1].get("uid") if len(entries) > 1 else None
        cleanup = (entries[1].get("cleanup") if len(entries) > 1 else None) or {}
        if second is None or not any(self.s.rows_of(second).values()):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the sealed writer did not refuse the removal: {cleanup}")
        command = f"{REBUILD_TOOL} --remove {second}"
        refusal = answer.get("refusal") or {}
        got = (answer.get("status"), refusal.get("code"), answer.get("rolled_back"), cleanup.get("rows_removed"),
               cleanup.get("commands"))
        self.assertEqual(got, ("REFUSED", "rollback-incomplete", False, False, [command]),
                         f"a cleanup the sealed writer refused was not reported as an incomplete rollback: {got}")
        self.assertIn(f"`{command}`", refusal.get("cause", "") + refusal.get("way_forward", ""),
                      f"a cleanup the sealed writer refused was not reported as an incomplete rollback: the command "
                      f"is not printed whole: {refusal}")
        self.assertNotIn("rolled back", (refusal.get("cause", "") + refusal.get("way_forward", "")).replace(
            "not rolled back", ""), f"a cleanup the sealed writer refused was not reported as an incomplete rollback: "
                                    f"the answer claims it rolled back: {refusal}")

    # ---- whose bytes a fresh birth holds (Argus A215's evt 3161; Metis's conversion findings) -------------------
    def test_a_fresh_birth_another_writer_changed_is_kept_and_named(self):
        """Ruling 12. Between the second entry's birth and its fill, a real child process appends a line to that fresh
        birth. The run holds the hash of the text the minter prepared (the bytes it was born with, kept in memory),
        sees the birth no longer holds them, does not write over it and fails; the file and its row are still there
        afterwards, and the answer and the receipt name the entry, the uid and the path as a record this failed run
        created and another writer changed."""
        tool = _extract_tool_in(self.s.root)
        real_fill, calls, seen = tool.fill_record, [], {}

        def fill_record(root, entry, uid, rel, minted, born):
            calls.append(uid)
            if len(calls) == 2:
                proc = subprocess.run([sys.executable, "-c", APPEND, str(Path(root) / rel), NEIGHBOUR_LINE],
                                      env=self.s.env(), capture_output=True, text=True)
                seen.update(uid=uid, rel=rel, append=proc.returncode, born_given=born is not None)
            return real_fill(root, entry, uid, rel, minted, born)

        _tool, answer = self.apply(self.draft(), "changed-birth", fill_record=fill_record)
        if seen.get("append") != 0 or not seen.get("born_given"):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the second writer's edit of the fresh birth: {seen}")
        path = self.s.root / seen["rel"]
        self.assertTrue(path.exists() and NEIGHBOUR_LINE in path.read_text(encoding="utf-8"),
                        f"the fresh birth another writer changed was removed or written over by the failed apply: "
                        f"{seen['rel']}")
        self.assertEqual(self.s.rows_of(seen["uid"])["entries"], 1,
                         f"the fresh birth another writer changed lost its row in the failed apply: {seen['uid']}")
        refusal = answer.get("refusal") or {}
        got = (answer.get("status"), refusal.get("code"), seen["uid"] in refusal.get("cause", ""),
               seen["rel"] in refusal.get("cause", ""), answer.get("rolled_back"))
        self.assertEqual(got, ("REFUSED", "birth-changed-by-another-writer", True, True, False),
                         f"the fresh birth another writer changed is not named in the answer: {got} {refusal}")
        cleanup = ((self.receipt().get("entries") or [{}, {}])[1] or {}).get("cleanup") or {}
        self.assertEqual((cleanup.get("outcome"), cleanup.get("uid"), cleanup.get("path")),
                         ("kept-changed-by-another-writer", seen["uid"], seen["rel"]),
                         f"the fresh birth another writer changed is not named in the receipt: {cleanup}")

    def test_a_birth_that_collides_with_a_file_already_there_is_refused_and_the_file_kept(self):
        """Ruling 12: a birth that collides with a file already at its path was never the run's. After the minter
        prepares the second entry's birth and before it is persisted, another writer puts a file at that exact path.
        The minter's own transaction refuses (it requires the path absent) and leaves the canonical source and every
        derived surface unchanged: nothing was born, so nothing is undone. The other writer's file is still there,
        byte for byte; the prepared uid has no row; the entry fails, named in the answer and the receipt; the first
        entry stays finished."""
        planted = {}

        def another_writer(prepared):
            data = "Another writer's file, at this path before the birth was persisted.\n".encode("utf-8")
            Path(prepared.path).write_bytes(data)
            planted.update(uid=prepared.uid, path=Path(prepared.path), sha=hashlib.sha256(data).hexdigest())

        watch = _BirthWatch(window=another_writer, at=2)
        _tool, answer = self.apply(self.draft(), "collision", watch=watch)
        if not planted or len(watch.prepared) < 2:
            raise AssertionError(f"FIXTURE DID NOT PLANT: no second birth was prepared: {watch.prepared}")
        path = planted["path"]
        self.assertTrue(path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == planted["sha"],
                        f"a file already at the birth's path was deleted or changed by the failed apply: {path.name}")
        self.assertEqual({k: v for k, v in self.s.rows_of(planted["uid"]).items() if v}, {},
                         f"a birth that collided with a file already there was registered: {planted['uid']}")
        entries = self.receipt().get("entries") or []
        got = ([(entry.get("key"), entry.get("outcome")) for entry in entries],
               (entries[1].get("uid"), entries[1].get("code"), entries[1].get("cleanup")) if len(entries) > 1 else None,
               answer.get("status"), planted["uid"] in str((answer.get("refusal") or {}).get("cause")))
        self.assertEqual(got, ([("brennick", "finished"), ("ops-lead", "failed")], (None, "mint-refused", None),
                               "REFUSED", True),
                         f"a birth that collided with a file already there was not refused and named: {got} "
                         f"{answer.get('refusal')}")
        self.assertIsNotNone(self.s.file_of(entries[0]["uid"]),
                             "a failure after the first entry removed the finished record (collision)")

    # ==== checkpoint 2: the receipt is immutable once complete; a run resumes only its own manifest ===============
    def partial(self, run: str, window=None, fill_record=None) -> tuple:
        """(data, the first answer, its receipt) of the draft applied as run `run` with its SECOND entry failing at
        its fill (after `window`, a neighbour's moment, when given; or through `fill_record`), so the receipt is
        partial: the first entry finished, the second failed."""
        data = self.draft()
        data["batch"]["run"] = run
        if fill_record is None:
            fill_record, _calls = self.injected_after_the_first(_extract_tool_in(self.s.root), "fill_record", window)
        _tool, answer = self.apply(data, run, fill_record=fill_record)
        receipt = self.receipt(run)
        if receipt.get("complete") is not False or \
                [(e.get("key"), e.get("outcome")) for e in receipt.get("entries") or []] != \
                [("brennick", "finished"), ("ops-lead", "failed")]:
            raise AssertionError(f"FIXTURE DID NOT PLANT: run {run} did not stop at its second entry: "
                                 f"{receipt.get('entries')} {answer.get('refusal')}")
        return data, answer, receipt

    def receipt_file(self, run: str) -> tuple:
        """(the receipt's bytes, (inode, mtime in ns)): a rewrite with the same bytes still changes the second."""
        path = self.s.root / RUNS_REL / f"{run}.json"
        st = path.stat()
        return path.read_bytes(), (st.st_ino, st.st_mtime_ns)

    def test_a_complete_run_applied_again_writes_nothing_and_reports_it_unchanged(self):
        data = self.draft()
        _tool, first = self.apply(data, "apply-the-thread")
        if first.get("status") != "APPLIED":
            raise AssertionError(f"FIXTURE DID NOT PLANT: the first run did not complete: {first.get('refusal')}")
        before, uids, receipt_before, watch = self.s.state(), self.s.uid_set(), self.receipt_file("apply-the-thread"), \
            _BirthWatch()
        tool, again = self.apply(data, "apply-the-thread", watch=watch)
        self.assertEqual(self.receipt_file("apply-the-thread"), receipt_before,
                         "a complete receipt was rewritten: its bytes, inode or mtime changed")
        self.assertEqual((watch.prepared, sorted(self.s.uid_set() - uids), _changed(before, self.s.state())),
                         ([], [], []), "a complete run applied again wrote or minted something")
        got = (again.get("status"), tool.exit_for(again), again.get("already_complete"),
               [(entry.get("key"), entry.get("uid")) for entry in again.get("entries") or []])
        self.assertEqual(got, ("APPLIED", 0, True, [(entry["key"], entry["uid"]) for entry in first["entries"]]),
                         f"a complete run applied again did not report its finished entries unchanged: {got}")

    def test_a_different_manifest_under_an_existing_run_is_refused_naming_both_hashes(self):
        data, _first, receipt = self.partial("changed-manifest")
        changed = json.loads(json.dumps(data))
        changed["interactions"][0]["summary"] += " Edited after the first run."
        before, uids, receipt_before, watch = self.s.state(), self.s.uid_set(), self.receipt_file("changed-manifest"), \
            _BirthWatch()
        _tool, answer = self.apply(changed, "changed-manifest-edited", watch=watch)
        new_sha = hashlib.sha256((self.s.base / "manifests" / "changed-manifest-edited.yaml").read_bytes()).hexdigest()
        refusal = answer.get("refusal") or {}
        said = f"{refusal.get('cause')} {refusal.get('way_forward')}"
        got = (answer.get("status"), refusal.get("code"), receipt["manifest_sha256"] in said, new_sha in said)
        self.assertEqual(got, ("REFUSED", "manifest-changed", True, True),
                         f"a changed manifest was accepted under an existing run id: {got} {refusal}")
        self.assertEqual((watch.prepared, sorted(self.s.uid_set() - uids), _changed(before, self.s.state()),
                          self.receipt_file("changed-manifest") == receipt_before), ([], [], [], True),
                         "a changed manifest under an existing run id wrote or minted something")

    def test_a_partial_run_resumes_where_it_stopped_and_never_touches_a_finished_entry(self):
        data, _first, receipt = self.partial("resumed")
        brennick = receipt["entries"][0]["uid"]
        kept = (self.s.file_of(brennick).read_bytes(), self.s.rows_of(brennick))
        uids, watch = self.s.uid_set(), _BirthWatch()
        _tool, answer = self.apply(data, "resumed", watch=watch)
        born = sorted(self.s.uid_set() - uids)
        got = ([birth["type"] for birth in watch.prepared], len(born), brennick in born)
        self.assertEqual(got, (["person", "company", "interaction"], 3, False),
                         f"a resume re-minted a finished entry, or did not mint each of the rest once: {got}")
        self.assertEqual((self.s.file_of(brennick).read_bytes(), self.s.rows_of(brennick)), kept,
                         "a resume changed a finished entry's record or its rows")
        final = self.receipt("resumed")
        finished = [(entry["key"], entry["uid"]) for entry in final.get("entries") or [] if entry.get("outcome") == "finished"]
        got = (answer.get("status"), answer.get("resumed"), answer.get("unchanged"), final.get("complete"),
               [key for key, _uid in finished], dict(finished).get("brennick"))
        self.assertEqual(got, ("APPLIED", True, ["brennick"], True, APPLY_ORDER, brennick),
                         f"the resumed run did not complete the rest and report the finished entry unchanged: {got}")
        owner = (self.s.frontmatter_of(dict(finished)["ops-lead"]).get("relationship_owners") or [{}])[0].get("owner")
        self.assertEqual(owner, brennick, f"a resume did not substitute @brennick by the uid its first run minted: {owner}")

    def test_a_second_apply_of_the_same_run_meets_the_lock(self):
        """The lock is held until the run's last receipt write: a second apply of the same run, started at that final
        write (every entry finished, the receipt not yet complete), meets the lock and writes nothing."""
        data, seen = self.draft(), {}
        manifest = self.s.base / "manifests" / "apply-the-thread.yaml"
        nested = _extract_tool_in(self.s.root)
        real_write = nested.write_receipt

        def write_receipt(root, run, receipt):
            if receipt.get("complete") and not seen:
                seen["before"] = (self.s.state(), self.receipt_file(run))
                seen["answer"] = nested.apply(root, str(manifest))
                seen["after"] = (self.s.state(), self.receipt_file(run))
            return real_write(root, run, receipt)

        _tool, answer = self.apply(data, "apply-the-thread", write_receipt=write_receipt)
        if "answer" not in seen:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the run's final receipt write was not reached: "
                                 f"{answer.get('refusal')}")
        second = seen["answer"]
        got = (second.get("status"), (second.get("refusal") or {}).get("code"), seen["before"] == seen["after"])
        self.assertEqual(got, ("REFUSED", "lock-held", True),
                         f"a second apply of the same run did not meet the lock: {got} {second.get('refusal')}")
        self.assertEqual((answer.get("status"), self.receipt().get("complete")), ("APPLIED", True),
                         f"the first apply did not complete after the second met the lock: {answer.get('refusal')}")

    def test_a_resume_retries_a_removal_the_writer_refused_and_goes_on_only_once_it_is_done(self):
        """The first run's cleanup was refused by the sealed writer (a neighbour's unindexed file). A resume retries
        that removal first: while the writer still refuses, it stops, says so with the command, and writes and mints
        nothing; once the file is set aside, the retried removal succeeds and the run completes the rest."""
        run = "refused-then-retried"
        stray = self.s.root / "vault" / "files" / f"a-stray-note-{STRAY_UID}.md"
        data, _first, receipt = self.partial(run, window=lambda: stray.write_text(STRAY_TEXT, encoding="utf-8"))
        failed = receipt["entries"][1]
        if (failed.get("cleanup") or {}).get("outcome") != "rows-kept-writer-refused":
            raise AssertionError(f"FIXTURE DID NOT PLANT: the first run's removal was not refused: {failed}")
        old = failed["uid"]
        before, uids, receipt_before, watch = self.s.state(), self.s.uid_set(), self.receipt_file(run), _BirthWatch()
        _tool, answer = self.apply(data, run, watch=watch)
        refusal = answer.get("refusal") or {}
        # The sealed writer's own lock file, taken by the retried `--remove` itself, is the writer's artifact and not
        # something extraction wrote: that one file, by name, is left out of "extraction wrote nothing" (T115's run of
        # 5814d71e7). Nothing wider is: the receipt, every record and the rows are compared as they are.
        writer_lock = ".tropo-studio/locks/index-write.lock"
        wrote = [rel for rel in _changed(before, self.s.state()) if rel != writer_lock]
        got = (answer.get("status"), refusal.get("code"),
               f"`{REBUILD_TOOL} --remove {old}`" in f"{refusal.get('cause')} {refusal.get('way_forward')}",
               watch.prepared, sorted(self.s.uid_set() - uids), wrote, self.receipt_file(run) == receipt_before)
        self.assertEqual(got, ("REFUSED", "rollback-incomplete", True, [], [], [], True),
                         f"a resume went on past a removal the sealed writer still refuses: {got} {refusal}")
        stray.unlink()                                   # the principal sets the neighbour's file aside
        watch = _BirthWatch()
        _tool, answer = self.apply(data, run, watch=watch)
        got = (answer.get("status"), {k: v for k, v in self.s.rows_of(old).items() if v},
               [birth["type"] for birth in watch.prepared], self.receipt(run).get("complete"))
        self.assertEqual(got, ("APPLIED", {}, ["person", "company", "interaction"], True),
                         f"a resume did not retry the refused removal before minting the entry again: {got} "
                         f"{answer.get('refusal')}")

    def test_a_resume_never_touches_a_record_another_writer_changed_until_the_principal_clears_it(self):
        """The first run's second birth was changed by another writer before its fill, so its file and row were kept.
        A resume never touches that record and never mints that entry again while the record is there: it stops,
        names the uid and the path, and writes and mints nothing. Once the principal has cleared it (its file and its
        rows removed), the resume mints the entry anew and completes the rest."""
        run, seen = "kept-then-cleared", {}
        real_fill, calls = _extract_tool_in(self.s.root).fill_record, []

        def fill_record(root, entry, uid, rel, minted, born):
            calls.append(uid)
            if len(calls) == 2:
                proc = subprocess.run([sys.executable, "-c", APPEND, str(Path(root) / rel), NEIGHBOUR_LINE],
                                      env=self.s.env(), capture_output=True, text=True)
                seen.update(uid=uid, rel=rel, append=proc.returncode)
            return real_fill(root, entry, uid, rel, minted, born)

        data, _first, receipt = self.partial(run, fill_record=fill_record)
        if seen.get("append") != 0 or (receipt["entries"][1].get("cleanup") or {}).get("outcome") != \
                "kept-changed-by-another-writer":
            raise AssertionError(f"FIXTURE DID NOT PLANT: the second birth was not kept as changed: {seen} "
                                 f"{receipt['entries'][1]}")
        kept = self.s.root / seen["rel"]
        before, uids, receipt_before, watch = self.s.state(), self.s.uid_set(), self.receipt_file(run), _BirthWatch()
        _tool, answer = self.apply(data, run, watch=watch)
        refusal = answer.get("refusal") or {}
        got = (answer.get("status"), refusal.get("code"), seen["uid"] in str(refusal.get("cause")),
               seen["rel"] in str(refusal.get("cause")), watch.prepared, sorted(self.s.uid_set() - uids),
               _changed(before, self.s.state()), self.receipt_file(run) == receipt_before)
        self.assertEqual(got, ("REFUSED", "kept-record-not-cleared", True, True, [], [], [], True),
                         f"a resume re-minted an entry whose kept record the principal has not cleared: {got} {refusal}")
        kept.unlink()                                    # the principal clears it: its file, then its rows
        proc = self.s.run("-B", "vault/tools/tropo-rebuild-index.py", "--remove", seen["uid"])
        if proc.returncode != 0:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the principal's removal was refused: "
                                 f"{(proc.stdout + proc.stderr)[-300:]}")
        watch = _BirthWatch()
        _tool, answer = self.apply(data, run, watch=watch)
        got = (answer.get("status"), [birth["type"] for birth in watch.prepared], self.receipt(run).get("complete"))
        self.assertEqual(got, ("APPLIED", ["person", "company", "interaction"], True),
                         f"a resume did not go on once the principal cleared the kept record: {got} "
                         f"{answer.get('refusal')}")

    def test_a_resume_refuses_a_snapshot_edited_after_the_run(self):
        """T115's e6: a resume mints from the receipt's own snapshot, so a snapshot edited after the run (its digest
        no longer matches) is refused before anything is minted or written."""
        run = "tampered-resume"
        data, _first, _receipt = self.partial(run)
        path = self.s.root / RUNS_REL / f"{run}.json"
        receipt = json.loads(path.read_text(encoding="utf-8"))
        next(entry for entry in receipt["snapshot"] if entry["key"] == "ops-lead")["fields"]["name"] = "Someone else"
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        before, uids, watch = self.s.state(), self.s.uid_set(), _BirthWatch()
        _tool, answer = self.apply(data, run, watch=watch)
        got = (answer.get("status"), (answer.get("refusal") or {}).get("code"), watch.prepared,
               sorted(self.s.uid_set() - uids), _changed(before, self.s.state()))
        self.assertEqual(got, ("REFUSED", "receipt-unreadable", [], [], []),
                         f"a resume minted from a snapshot nobody approved: {got} {answer.get('refusal')}")

    def test_an_entry_stopped_after_its_birth_is_settled_on_resume_with_no_duplicate_and_no_orphan(self):
        """Ruling 15: the receipt names a birth (its started intent) BEFORE the sealed transaction. A stop the rollback
        does not catch (KeyboardInterrupt, not an Exception) is planted right after the second birth's transaction
        returns; then the same manifest is applied again. The resume settles the started entry by the existing
        ownership rule (the birth still holds the prepared bytes, so it is the run's own: removed by uid) and mints
        the key once: exactly one record for that key, no orphan file, no orphan row on any surface, the earlier
        finished entry unchanged, the receipt complete."""
        run = "stopped-after-birth"
        data = self.draft()
        data["batch"]["run"] = run
        real_persist, calls, stopped = _extract_tool_in(self.s.root).persist_birth, [], {}

        def persist_birth(minter, prepared):
            calls.append(prepared.uid)
            real_persist(minter, prepared)
            if len(calls) == 2:
                stopped.update(uid=prepared.uid)
                raise KeyboardInterrupt("planted by the test: a stop after the birth's transaction returned")

        uids = self.s.uid_set()
        try:
            self.apply(data, run, persist_birth=persist_birth)
        except KeyboardInterrupt:
            pass
        if not stopped or self.s.file_of(stopped["uid"]) is None:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the second birth was not persisted before the stop: {stopped}")
        brennick = next(entry["uid"] for entry in self.receipt(run).get("entries") or []
                        if entry.get("key") == "brennick" and entry.get("outcome") == "finished")
        kept = (self.s.file_of(brennick).read_bytes(), self.s.rows_of(brennick))
        _tool, answer = self.apply(data, run)
        born = sorted(self.s.uid_set() - uids)
        named = [uid for uid in born if self.s.file_of(uid) is not None
                 and self.s.frontmatter_of(uid).get("name") == data["parties"][0]["name"]]
        orphan = {k: v for k, v in self.s.rows_of(stopped["uid"]).items() if v}
        got = (answer.get("status"), len(named), self.s.file_of(stopped["uid"]) is None, orphan,
               self.receipt(run).get("complete"))
        self.assertEqual(got, ("APPLIED", 1, True, {}, True),
                         f"the interrupted entry left a duplicate or an orphan: {got} {answer.get('refusal')}")
        self.assertEqual((self.s.file_of(brennick).read_bytes(), self.s.rows_of(brennick)), kept,
                         "the resume changed an earlier finished entry")

    def test_a_started_birth_another_writer_changed_is_kept_and_its_key_not_minted_again(self):
        """Job 16, item 3, the composition: a stop the rollback does not catch, right after the second birth's
        transaction returns (its started intent is in the receipt); then another writer appends a line to that birth;
        then the same manifest again. The resume keeps the record exactly (file bytes and rows), names it in the
        answer, and mints nothing again for that key (nothing at all: the run stops there)."""
        run = "stopped-then-changed"
        data = self.draft()
        data["batch"]["run"] = run
        real_persist, calls, stopped = _extract_tool_in(self.s.root).persist_birth, [], {}

        def persist_birth(minter, prepared):
            calls.append(prepared.uid)
            real_persist(minter, prepared)
            if len(calls) == 2:
                stopped.update(uid=prepared.uid)
                raise KeyboardInterrupt("planted by the test: a stop after the birth's transaction returned")

        try:
            self.apply(data, run, persist_birth=persist_birth)
        except KeyboardInterrupt:
            pass
        path = self.s.file_of(stopped["uid"]) if stopped else None
        if path is None or not (self.receipt(run).get("started") or {}).get("uid") == stopped.get("uid"):
            raise AssertionError(f"FIXTURE DID NOT PLANT: the stopped birth or its started intent: {stopped}")
        proc = subprocess.run([sys.executable, "-c", APPEND, str(path), NEIGHBOUR_LINE], env=self.s.env(),
                              capture_output=True, text=True)
        if proc.returncode != 0:
            raise AssertionError(f"FIXTURE DID NOT PLANT: the other writer's change: {proc.stderr[-300:]}")
        changed, rows, uids, watch = path.read_bytes(), self.s.rows_of(stopped["uid"]), self.s.uid_set(), _BirthWatch()
        _tool, answer = self.apply(data, run, watch=watch)
        refusal = answer.get("refusal") or {}
        got = (path.exists() and path.read_bytes() == changed, self.s.rows_of(stopped["uid"]) == rows,
               answer.get("status"), refusal.get("code"), stopped["uid"] in str(refusal.get("cause")),
               watch.prepared, sorted(self.s.uid_set() - uids))
        self.assertEqual(got, (True, True, "REFUSED", "kept-record-not-cleared", True, [], []),
                         f"the started birth another writer changed was not kept exactly with its rows and named, or "
                         f"its key was minted again: {got} {refusal}")

    def test_an_apply_through_a_linked_studio_root_gives_the_same_typed_result(self):
        """Job 16, item 2: the same one-person manifest applied through the Studio's real root and through a symlink
        to it gives the same typed result: the same answer status, the same receipt lines (but the uid), the record at
        the same path relative to the Studio and with the same frontmatter (but the uid)."""
        link = self.s.base / "linked-studio"
        link.symlink_to(self.s.root, target_is_directory=True)
        results, answers = {}, {}
        for label, root in (("real", self.s.root), ("linked", link)):
            run = f"{label}-root"
            data = {"batch": {"run": run, "executive": "fixture-drafter", "scope": "private"}, "sources": [SALTMARSH],
                    "parties": [{"key": "linked-person", "type": "person", "name": "Corr Linden",
                                 "facts": [{"text": "Named in the survey dossier.", "source": SALTMARSH,
                                            "as_of": "2026-03-18"}]}],
                    "interactions": [], "tasks": []}
            manifest = self.manifest(data, run)
            tool = _extract_tool_in(self.s.root)
            with mock.patch.dict(os.environ, self.s.env(), clear=True):
                answers[label] = tool.apply(root, str(manifest))
            receipt = self.receipt(run)
            line = next((entry for entry in receipt.get("entries") or [] if entry.get("outcome") == "finished"), {})
            uid = line.get("uid")
            record = self.s.file_of(uid) if uid else None
            shape = json.dumps(self.s.frontmatter_of(uid), sort_keys=True, default=str).replace(uid, "<uid>") \
                if record else None
            results[label] = (answers[label].get("status"), {k: v for k, v in line.items() if k != "uid"},
                              record.relative_to(self.s.root).as_posix().replace(uid, "<uid>") if record else None,
                              shape)
        self.assertEqual(results["linked"], results["real"],
                         f"an apply through a linked Studio root did not give the same typed result: "
                         f"{(answers['linked'].get('refusal') or {}).get('cause')} {results['linked']}")

    def test_a_malformed_run_id_is_refused_by_the_plan_and_never_read_as_a_receipt(self):
        """T115's e7: only a well-formed run id names a receipt. A manifest whose run id is `../x` is refused by the
        plan; the JSON file that id would name (.tropo-studio/x.json, planted to look like a complete receipt of
        this very manifest) is never read as one."""
        data = self.draft()
        data["batch"]["run"] = "../x"
        manifest = self.manifest(data, "malformed-run")
        sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
        digest = _lib("parties_draft").digest
        elsewhere = self.s.root / ".tropo-studio" / "x.json"
        elsewhere.write_text(json.dumps({"run": "../x", "manifest_sha256": sha, "snapshot": [],
                                         "snapshot_sha256": digest([]), "entries": [], "complete": True}) + "\n",
                             encoding="utf-8")
        tool = _extract_tool_in(self.s.root)
        real_read, reads = tool.read_receipt, []

        def read_receipt(root, run):
            reads.append(run)
            return real_read(root, run)

        _tool, answer = self.apply(data, "malformed-run", read_receipt=read_receipt)
        refusals = {(item.get("entry"), item.get("key"), item.get("code")) for item in answer.get("refusals") or []}
        got = (answer.get("status"), (answer.get("refusal") or {}).get("code"), reads,
               ("batch", "run", "bad-run-id") in refusals)
        self.assertEqual(got, ("REFUSED", "manifest-refused", [], True),
                         f"a malformed run id was read as a receipt, or not refused by the plan: {got}")


# ==== AC15 (leg 2, checkpoint 3) ==============================================================================
class ExtractionVerifyChecksTheRecords(unittest.TestCase):
    """AC15: `verify <run>` reads the run's receipt and the snapshot stored in it (never the manifest file), and for
    every entry finds the record at the receipt's uid and checks it field by field: the type, the AC1 ceilings,
    created_by, no @key left, and equality with the snapshot's authored fields after substitution plus the typed
    minter's envelope as the receipt's identity, actor and time say it must be. It exits 1 naming entry, record and
    field on every defect, refuses a receipt not complete, a tampered snapshot and a coverage of zero, prints the
    number of entries covered, writes nothing, and prints the same bytes twice. One Studio and one applied run for
    the class; each defect is planted and restored within its test."""

    RUN = "verify-the-thread"
    read, draft, manifest, apply = (ApplyIsTypedAtomicAndResumable.read, ApplyIsTypedAtomicAndResumable.draft,
                                    ApplyIsTypedAtomicAndResumable.manifest, ApplyIsTypedAtomicAndResumable.apply)

    @classmethod
    def setUpClass(cls):
        cls.s = ExtractionApplyStudio("verify")
        try:
            helper = cls("test_a_clean_run_verifies_and_prints_its_count")
            data = helper.draft()
            data["batch"]["run"] = cls.RUN
            _tool, answer = helper.apply(data, cls.RUN)
            if answer.get("status") != "APPLIED":
                raise AssertionError(f"FIXTURE DID NOT PLANT: the run did not apply: {answer.get('refusal')}")
            cls.uids = {entry["key"]: entry["uid"] for entry in answer["entries"]}
        except BaseException:
            cls.s.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    # ---- helpers ------------------------------------------------------------------------------------------------
    def verify(self, run: str = None, *options: str) -> tuple:
        """(the completed process, its answer) of `verify <run>` as a child of the Studio."""
        proc = self.s.extract("--json", *options, "verify", run or self.RUN)
        answer = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
        return proc, answer

    @staticmethod
    def defects(answer: dict) -> set:
        return {(item.get("entry"), item.get("record"), item.get("field"), item.get("code"))
                for item in answer.get("defects") or []}

    def planted(self, key: str, change, uids=None):
        """`change(frontmatter)` written over the record of `key` (of this run, or of `uids`' run); returns the function
        that puts its bytes back."""
        path = self.s.file_of((uids or self.uids)[key])
        original = path.read_bytes()
        raw = original.decode("utf-8")
        end = raw.find("\n---\n", 3)
        fm = yaml.safe_load(raw[4:end]) or {}
        change(fm)
        path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=10 ** 6) + "---\n"
                        + raw[end + len("\n---\n"):], encoding="utf-8")
        return lambda: path.write_bytes(original)

    def planted_receipt(self, run: str, change) -> str:
        """A receipt for `run`: the class's own, changed by `change(receipt)`; removed when the test ends."""
        receipt = json.loads((self.s.root / RUNS_REL / f"{self.RUN}.json").read_text(encoding="utf-8"))
        receipt["run"] = run
        change(receipt)
        path = self.s.root / RUNS_REL / f"{run}.json"
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        self.addCleanup(path.unlink)
        return f"{RUNS_REL}/{run}.json"

    # ---- a clean run --------------------------------------------------------------------------------------------
    def test_a_clean_run_verifies_and_prints_its_count(self):
        before = self.s.state()
        texts = [self.s.extract("verify", self.RUN) for _ in range(2)]
        jsons = [self.verify() for _ in range(2)]
        proc, answer = jsons[0]
        got = (proc.returncode, answer.get("status"), answer.get("covered"), sorted(self.defects(answer)))
        self.assertEqual(got, (0, "VERIFIED", len(APPLY_ORDER), []),
                         f"a clean run did not verify: {got} {answer.get('refusal')} {(proc.stdout + proc.stderr)[-600:]}")
        self.assertIn(f"{len(APPLY_ORDER)} entries", texts[0].stdout, f"verify did not print its count: {texts[0].stdout}")
        self.assertEqual((texts[0].stdout, jsons[0][0].stdout), (texts[1].stdout, jsons[1][0].stdout),
                         "two runs of verify did not print the same bytes")
        self.assertEqual(_changed(before, self.s.state()), [], "verify wrote a byte")

    def test_verify_works_after_the_manifest_file_is_deleted(self):
        manifest = self.s.base / "manifests" / f"{self.RUN}.yaml"
        if manifest.exists():
            manifest.unlink()
        proc, answer = self.verify()
        got = (proc.returncode, answer.get("status"), answer.get("covered"))
        self.assertEqual(got, (0, "VERIFIED", len(APPLY_ORDER)),
                         f"verify could not verify a run whose manifest file is gone: {got} {answer.get('refusal')}")

    # ---- a task (AC5 into AC15): a second run in this Studio, applied once for the class through the command line ----
    TASKS_RUN = "verify-the-tasks"

    def task_run(self) -> dict:
        """{key: uid} of the run of tasks, applied once for the class, through the tool's own command line (one process
        per call: an in-process apply would meet the `lib.*` artifact described at CommitmentsBecomeUnassignedTasks).
        A person and a company with invented names that no record of the first run carries, the thread as one
        interaction, and two commitments of it (one asked of the batch's principal, one of the company)."""
        cls = type(self)
        if getattr(cls, "_task_uids", None) is None:
            data = task_run_draft("isolde-varga", self.TASKS_RUN, person="Tove Larkspur", company="Larkspur quay office")
            folder = self.s.base / "manifests"
            folder.mkdir(exist_ok=True)
            path = folder / f"{self.TASKS_RUN}.yaml"
            path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
            proc = self.s.extract("--json", "apply", str(path))
            answer = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
            if answer.get("status") != "APPLIED":
                raise AssertionError(f"FIXTURE DID NOT PLANT: the task run did not apply: {answer.get('refusal')} "
                                     f"{(proc.stdout + proc.stderr)[-500:]}")
            cls._task_uids = {entry["key"]: entry["uid"] for entry in answer["entries"]}
        return cls._task_uids

    def test_a_clean_task_run_verifies_and_covers_its_tasks(self):
        uids = self.task_run()
        proc, answer = self.verify(self.TASKS_RUN)
        got = (proc.returncode, answer.get("status"), answer.get("covered"), sorted(self.defects(answer)))
        self.assertEqual(got, (0, "VERIFIED", len(uids), []),
                         f"a clean run of tasks did not verify, or did not cover its tasks: {got} {answer.get('refusal')}")

    def test_a_planted_task_defect_is_refused_by_entry_record_and_field(self):
        uids = self.task_run()
        task, office, person = uids["send-the-scope"], uids["harbour-office"], uids["brennick"]
        cases = [
            ("a ref left as an @key", lambda fm: fm["refs"].__setitem__(0, "@survey-scope-thread"),
             ("send-the-scope", task, "refs[0]", "unresolved-key")),
            ("a requested_of altered", lambda fm: fm.update(requested_of=office),
             ("send-the-scope", task, "requested_of", "altered-field")),
            ("a requested_by altered", lambda fm: fm.update(requested_by=person),
             ("send-the-scope", task, "requested_by", "altered-field")),
            ("an owner nobody drafted", lambda fm: fm.update(owner=person),
             ("send-the-scope", task, "owner", "extra-field")),
            ("the source dropped from refs", lambda fm: fm.update(refs=[r for r in fm["refs"] if r != SALTMARSH]),
             ("send-the-scope", task, "refs", "altered-field")),
            ("a status above the ceiling", lambda fm: fm.update(status="accepted"),
             ("send-the-scope", task, "status", "above-ceiling")),
        ]
        for label, change, expected in cases:
            with self.subTest(defect=label):
                put_back = self.planted("send-the-scope", change, uids)
                try:
                    proc, answer = self.verify(self.TASKS_RUN)
                finally:
                    put_back()
                found = self.defects(answer)
                self.assertEqual((proc.returncode, answer.get("status"), expected in found), (1, "REFUSED", True),
                                 f"a planted defect ({label}) was not refused by entry, record and field: "
                                 f"{sorted(found)} {answer.get('refusal')}")
        with self.subTest(defect="the commitment's words changed in the body"):
            path = self.s.file_of(task)
            original = path.read_bytes()
            path.write_bytes(original.replace(b"Send the draft survey scope by Friday.", b"Send it on Monday."))
            try:
                proc, answer = self.verify(self.TASKS_RUN)
            finally:
                path.write_bytes(original)
            self.assertEqual((proc.returncode, ("send-the-scope", task, "body", "missing-field") in self.defects(answer)),
                             (1, True), f"a task's changed words were not refused by entry, record and field: "
                                        f"{sorted(self.defects(answer))}")

    # ---- each planted defect, by entry, record and field --------------------------------------------------------
    def test_each_planted_record_defect_is_refused_by_entry_record_and_field(self):
        brennick, thread, office = self.uids["brennick"], self.uids["survey-scope-thread"], self.uids["harbour-office"]

        def back_to_the_key(fm):
            for part in fm.get("participants") or []:
                if part.get("party") == brennick:
                    part["party"] = "@brennick"

        cases = [
            ("edited after apply", "brennick", lambda fm: fm.update(name="Sol Brennick-Hale"),
             ("brennick", brennick, "name", "altered-field")),
            ("an extra authored field", "brennick", lambda fm: fm.update(nickname="Sol"),
             ("brennick", brennick, "nickname", "extra-field")),
            ("a confirmed level", "brennick", lambda fm: fm["facts"][0].update(level="confirmed"),
             ("brennick", brennick, "facts[0].level", "above-ceiling")),
            ("a principal link", "brennick", lambda fm: fm.update(principal_uid=APPLY_PRINCIPAL_UID),
             ("brennick", brennick, "principal_uid", "principal-link")),
            ("an unresolved @key", "survey-scope-thread", back_to_the_key, None),
        ]
        for label, key, change, expected in cases:
            with self.subTest(defect=label):
                put_back = self.planted(key, change)
                try:
                    proc, answer = self.verify()
                finally:
                    put_back()
                found = self.defects(answer)
                if expected is None:                 # the participant's index is the record's own
                    expected = next((d for d in found if d[1] == thread and d[3] == "unresolved-key"),
                                    ("survey-scope-thread", thread, "participants[?].party", "unresolved-key"))
                self.assertEqual((proc.returncode, answer.get("status"), expected in found), (1, "REFUSED", True),
                                 f"a planted defect ({label}) was not refused by entry, record and field: "
                                 f"{sorted(found)} {answer.get('refusal')}")
        with self.subTest(defect="a deleted record"):
            path = self.s.file_of(office)
            aside = self.s.base / path.name
            path.rename(aside)
            try:
                proc, answer = self.verify()
            finally:
                aside.rename(path)
            self.assertEqual((proc.returncode, ("harbour-office", office, "file", "record-missing") in self.defects(answer)),
                             (1, True), f"a deleted record was not refused by entry, record and field: "
                                        f"{sorted(self.defects(answer))}")

    def test_the_record_holds_every_field_the_snapshot_drafted(self):
        """T115's v1: verify reads the snapshot's authored fields on its own (its own @key substitution, the quoted
        pronouns as a fact), never through the fill apply uses, so a fill that drops a drafted field is seen."""
        proc, answer = self.verify()
        drafted = sorted((item.get("entry"), item.get("field"), item.get("code"))
                         for item in answer.get("defects") or [] if item.get("what") == "authored")
        self.assertEqual(drafted, [], f"a field the snapshot drafted is missing from the record (or differs): {drafted}")
        self.assertEqual(proc.returncode, 0, f"a clean run did not verify: {sorted(self.defects(answer))}")

    # ---- a person's quoted pronouns, drafted as a fact (T115's w2 and w8) ------------------------------------------
    PRONOUNS_RUN = "verify-pronouns"
    QUOTE = "she/her"                       # byte for byte in the saltmarsh dossier ("Ines Calloway (she/her)")

    def pronoun_run(self) -> str:
        """The uid of the one person of a second run in this Studio, applied once for the class: a person whose draft
        quotes pronouns byte-equal to a cited source, beside one other fact of its own."""
        cls = type(self)
        if getattr(cls, "_pronoun_uid", None) is None:
            data = {"batch": {"run": self.PRONOUNS_RUN, "executive": "fixture-drafter", "scope": "private"},
                    "sources": [SALTMARSH],
                    "parties": [{"key": "pronoun-person", "type": "person", "name": "Wren Pellow-Hart",
                                 "pronouns": {"quote": self.QUOTE, "source": SALTMARSH},
                                 "facts": [{"text": "Named in the survey dossier.", "source": SALTMARSH,
                                            "as_of": "2026-03-18"}]}],
                    "interactions": [], "tasks": []}
            _tool, answer = self.apply(data, self.PRONOUNS_RUN)
            if answer.get("status") != "APPLIED":
                raise AssertionError(f"FIXTURE DID NOT PLANT: the pronouns run did not apply: {answer.get('refusal')}")
            cls._pronoun_uid = answer["entries"][0]["uid"]
        return cls._pronoun_uid

    def test_quoted_pronouns_are_written_as_a_fact_and_verified(self):
        uid = self.pronoun_run()
        facts = self.s.frontmatter_of(uid).get("facts") or []
        quoted = [(fact.get("source"), fact.get("level")) for fact in facts
                  if isinstance(fact, dict) and fact.get("text") == self.QUOTE]
        self.assertEqual((quoted, len(facts)), ([(SALTMARSH, "unverified")], 2),
                         f"the quoted pronouns are not one fact beside the drafted one, citing their source at the "
                         f"ceiling: {facts}")
        proc, answer = self.verify(self.PRONOUNS_RUN)
        got = (proc.returncode, answer.get("status"), answer.get("covered"), sorted(self.defects(answer)))
        self.assertEqual(got, (0, "VERIFIED", 1, []), f"a run with quoted pronouns did not verify: {got}")

    def test_each_planted_pronoun_defect_is_refused_naming_facts(self):
        uid = self.pronoun_run()
        quote = self.QUOTE

        def removed(fm):
            fm["facts"] = [fact for fact in fm["facts"] if fact.get("text") != quote]

        def resourced(fm):
            next(fact for fact in fm["facts"] if fact.get("text") == quote)["source"] = MINUTES

        def raised(fm):
            next(fact for fact in fm["facts"] if fact.get("text") == quote)["level"] = "sourced"

        for label, change in (("removed", removed), ("a different source", resourced), ("a level above", raised)):
            with self.subTest(defect=label):
                path = self.s.file_of(uid)
                original = path.read_bytes()
                raw = original.decode("utf-8")
                end = raw.find("\n---\n", 3)
                fm = yaml.safe_load(raw[4:end]) or {}
                change(fm)
                path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=10 ** 6)
                                + "---\n" + raw[end + len("\n---\n"):], encoding="utf-8")
                try:
                    proc, answer = self.verify(self.PRONOUNS_RUN)
                finally:
                    path.write_bytes(original)
                named = {(entry, record, field) for entry, record, field, _code in self.defects(answer)}
                self.assertEqual((proc.returncode, ("pronoun-person", uid, "facts") in named), (1, True),
                                 f"a planted pronoun defect ({label}) was not refused naming entry, record and field "
                                 f"facts: {sorted(self.defects(answer))}")

    def test_a_drafted_fact_that_looks_like_the_pronouns_fact_is_kept_and_verified(self):
        """Job 16, item 1: a drafted fact with exactly the quote's text, its source and the unverified level (another
        as_of), an ordinary fact beside it, and the quoted pronouns. The fill appends the pronouns fact last, so verify
        takes out the LAST fact matching text, source and level; the record verifies clean with both drafted facts."""
        run = "verify-pronoun-twin"
        data = {"batch": {"run": run, "executive": "fixture-drafter", "scope": "private"}, "sources": [SALTMARSH],
                "parties": [{"key": "pronoun-twin", "type": "person", "name": "Ada Pellow-Hart",
                             "pronouns": {"quote": self.QUOTE, "source": SALTMARSH},
                             "facts": [{"text": self.QUOTE, "source": SALTMARSH, "level": "unverified",
                                        "as_of": "2026-03-18"},
                                       {"text": "Named in the survey dossier.", "source": SALTMARSH,
                                        "as_of": "2026-03-18"}]}],
                "interactions": [], "tasks": []}
        _tool, answer = self.apply(data, run)
        if answer.get("status") != "APPLIED":
            raise AssertionError(f"FIXTURE DID NOT PLANT: the twin run did not apply: {answer.get('refusal')}")
        uid = answer["entries"][0]["uid"]
        facts = self.s.frontmatter_of(uid).get("facts") or []
        proc, verified = self.verify(run)
        got = ([(fact.get("text"), fact.get("as_of")) for fact in facts], proc.returncode, verified.get("status"),
               sorted(self.defects(verified)))
        self.assertEqual(got, ([(self.QUOTE, "2026-03-18"), ("Named in the survey dossier.", "2026-03-18"),
                                (self.QUOTE, None)], 0, "VERIFIED", []),
                         f"a valid record whose drafted fact looks like the pronouns fact was refused: {got}")

    def test_the_receipt_carries_the_versions_the_minter_stamped(self):
        """Ruling 16: each finished line carries capsule_version and schema_version as the minter stamped them in the
        prepared text, and they read back as the record's own."""
        receipt = json.loads((self.s.root / RUNS_REL / f"{self.RUN}.json").read_text(encoding="utf-8"))
        lines = [line for line in receipt["entries"] if line.get("outcome") == "finished"]
        got = [(line["key"], line.get("capsule_version"), line.get("schema_version")) for line in lines]
        want = [(line["key"], self.s.frontmatter_of(line["uid"]).get("capsule_version"),
                 self.s.frontmatter_of(line["uid"]).get("schema_version")) for line in lines]
        self.assertEqual(got, want, f"the receipt does not carry the versions the minter stamped: {got} {want}")

    def test_a_body_edited_after_apply_is_refused(self):
        brennick = self.uids["brennick"]
        path = self.s.file_of(brennick)
        original = path.read_bytes()
        text = original.decode("utf-8")
        if "\n## Who\n" not in text:
            raise AssertionError("FIXTURE DID NOT PLANT: the person's body has no Who section")
        path.write_text(text.replace("\n## Who\n", "\n## Who\nA line written after apply.\n", 1), encoding="utf-8")
        try:
            proc, answer = self.verify()
        finally:
            path.write_bytes(original)
        got = (proc.returncode, ("brennick", brennick, "body", "altered-field") in self.defects(answer))
        self.assertEqual(got, (1, True), f"a body edited after apply was not refused naming the body: {got} "
                                         f"{sorted(self.defects(answer))}")

    def test_a_finished_line_for_a_key_the_snapshot_lacks_is_refused(self):
        brennick = self.uids["brennick"]
        self.planted_receipt("verify-stray-line", lambda r: r["entries"].append(
            {"key": "stray-key", "type": "person", "uid": brennick, "outcome": "finished"}))
        proc, answer = self.verify("verify-stray-line")
        got = (proc.returncode, ("stray-key", brennick, "receipt", "not-in-snapshot") in self.defects(answer))
        self.assertEqual(got, (1, True), f"a receipt line for a key the snapshot lacks was not refused: {got} "
                                         f"{sorted(self.defects(answer))}")

    def test_a_generated_field_with_the_wrong_value_is_refused(self):
        brennick = self.uids["brennick"]
        put_back = self.planted("brennick", lambda fm: fm.update(modified="2020-01-01"))
        try:
            proc, answer = self.verify()
        finally:
            put_back()
        got = (proc.returncode, ("brennick", brennick, "modified", "altered-field") in self.defects(answer))
        self.assertEqual(got, (1, True), f"a generated field with the wrong value was not refused: {got} "
                                         f"{sorted(self.defects(answer))}")

    # ---- the receipt: complete, its snapshot's digest, coverage --------------------------------------------------
    def test_a_receipt_not_complete_or_covering_nothing_is_refused(self):
        for label, change, field, code in (
                ("not complete", lambda r: r.update(complete=False), "complete", "receipt-not-complete"),
                ("covers none", lambda r: r.update(entries=[]), "entries", "zero-coverage")):
            with self.subTest(receipt=label):
                run = f"verify-{label.replace(' ', '-')}"
                rel = self.planted_receipt(run, change)
                proc, answer = self.verify(run)
                self.assertEqual((proc.returncode, ("receipt", rel, field, code) in self.defects(answer)), (1, True),
                                 f"a receipt that is {label} was not refused naming the field: "
                                 f"{sorted(self.defects(answer))} {answer.get('refusal')}")

    def test_a_tampered_snapshot_is_refused_by_its_digest(self):
        def tamper(receipt):         # a field no record holds (the review), so only the digest can tell
            next(entry for entry in receipt["snapshot"] if entry["key"] == "ops-lead")["review"] = "Edited after the run."
        rel = self.planted_receipt("verify-tampered", tamper)
        proc, answer = self.verify("verify-tampered")
        got = (proc.returncode, ("receipt", rel, "snapshot_sha256", "snapshot-digest-mismatch") in self.defects(answer))
        self.assertEqual(got, (1, True), f"a tampered snapshot was not refused by its digest: {got} "
                                         f"{sorted(self.defects(answer))} {answer.get('status')}")

    def test_an_empty_manifest_is_refused_and_never_verified(self):
        digest = _lib("parties_draft").digest
        rel = self.planted_receipt("verify-empty", lambda r: r.update(snapshot=[], snapshot_sha256=digest([]),
                                                                     entries=[], mint_order=[]))
        proc, answer = self.verify("verify-empty")
        got = (proc.returncode, answer.get("status"), ("receipt", rel, "snapshot", "zero-coverage") in self.defects(answer))
        self.assertEqual(got, (1, "REFUSED", True),
                         f"verify passed a run that covers nothing: {got} {answer.get('covered')} {answer.get('refusal')}")


def task_run_draft(principal: str, run: str, person: str = "Sol Brennick", company: str = "Saltmarsh harbour office") -> dict:
    """AC5's draft, shared by the AC5 class and the AC15 verify class: a person and a company, the saltmarsh thread as
    one interaction naming the person by @key, and two commitments of it. The first names nobody (so it is asked of
    the batch's principal); the second names the company. Invented names only."""
    return {
        "batch": {"run": run, "executive": "fixture-drafter", "scope": "private", "principal": principal},
        "sources": [SALTMARSH],
        "parties": [
            {"key": "brennick", "type": "person", "name": person,
             "facts": [{"text": "Wrote the survey dossier.", "source": SALTMARSH, "as_of": "2026-03-18"}]},
            {"key": "harbour-office", "type": "company", "name": company,
             "roles": [{"role": "partner", "source": SALTMARSH}]},
        ],
        "interactions": [
            {"key": "survey-scope-thread", "title": "2026-03-18 The survey scope thread is answered",
             "interaction_type": "email", "occurrence": "occurred", "occurred": "2026-03-18",
             "participants": [{"name": person, "role": "author", "party": "@brennick"}],
             "source": {"uid": SALTMARSH, "where": "Pasted thread", "basis": "primary"},
             "summary": "The survey scope thread was answered with a promise of the draft scope by Friday."},
        ],
        "tasks": [
            {"key": "send-the-scope", "title": "Send the draft survey scope",
             "text": "Send the draft survey scope by Friday.", "source": SALTMARSH,
             "refs": ["@survey-scope-thread", "@brennick"]},
            {"key": "approve-the-drawings", "title": "Approve the revised drawings",
             "text": "The harbour office approves the revised drawings.", "source": SALTMARSH,
             "refs": ["@survey-scope-thread", "@harbour-office"], "requested_of": "@harbour-office"},
        ],
    }


# ==== AC5 (leg 3, slice 3a; the amendment's R1a and R1b, `2611e0a07`) ======================================
class CommitmentsBecomeUnassignedTasks(unittest.TestCase):
    """AC5: a commitment found in a source becomes a drafted task, and nothing is assigned by guess. The task's `refs`
    name the interaction and each party (an entry of the same manifest by its `@<key>`), and carry its source; an
    owner is set only when the manifest names one; `requested_of` is the entity the task's entry names or, when it
    names none, the human principal the batch names as the reviewer of its drafts, resolved through the Studio's
    principal resolver (`lib/curation`: `principal_act_refusal`, `principal_uid_of`) and refused when it does not
    resolve to a human principal; `requested_by` is that same principal, on every task (ruling of f015084d94a3 at 175:
    a batch that holds any task names a principal who resolves to a human, even when every task names its own
    recipient); none of them is ever inferred from who spoke; the plan prints how many tasks will be asked of the
    principal; a task is never created without its source; and the task's text is scanned like every other authored
    field. Nothing in this class changes a locked capsule: the task capsule's fields are used as it declares them,
    plus `refs` and `extraction_scope`, which 430 and 441 of this Studio's 1,122 tasks already carry."""

    PRINCIPAL = "isolde-varga"          # the apply Studio's human principal, by slug (APPLY_PRINCIPAL_UID by uid)

    def setUp(self):
        self.s = ExtractionApplyStudio("tasks")
        self.addCleanup(self.s.close)

    # ---- helpers ------------------------------------------------------------------------------------------------
    def draft(self) -> dict:
        """Two parties, the thread as one interaction naming the person by @key, and two commitments of it: the first
        names nobody (so it is asked of the batch's principal), the second names the company."""
        return task_run_draft(self.PRINCIPAL, "draft-the-tasks")

    def manifest(self, data: dict, label: str) -> Path:
        folder = self.s.base / "manifests"
        folder.mkdir(exist_ok=True)
        path = folder / f"{label}.yaml"
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        return path

    def plan(self, data: dict, label: str) -> tuple:
        """(exit code, the --json answer) of `plan`, with the Studio's bytes held equal."""
        path = self.manifest(data, label)
        before = self.s.state()
        proc = self.s.extract("--json", "plan", str(path))
        self.assertEqual(self.s.state(), before, f"plan wrote ({label})")
        try:
            return proc.returncode, json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"plan {label} printed no JSON object (exit {proc.returncode}): "
                                 f"{(proc.stdout + proc.stderr)[-1000:]}") from None

    def apply(self, data: dict, label: str) -> dict:
        """The --json answer of `apply`, through the tool's own command line (one process per call, as a customer
        runs it). Not in-process: the tool's `lib.*` modules are imported once per process from the FIRST Studio's
        files, and the principal resolver loads its code relative to them, so a second Studio in one process loses
        it when the first is closed (found in this leg; the product runs one Studio per process)."""
        path = self.manifest(data, label)
        proc = self.s.extract("--json", "apply", str(path))
        try:
            return json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"apply {label} printed no JSON object (exit {proc.returncode}): "
                                 f"{(proc.stdout + proc.stderr)[-1200:]}") from None

    def refusals(self, data: dict, label: str) -> set:
        """{(entry, key, code)} of a refused plan; the plan must be refused, with the Studio's bytes held equal."""
        code, answer = self.plan(data, label)
        self.assertEqual((code, answer.get("status")), (1, "REFUSED"),
                         f"a defect was planned without a refusal ({label}): {code} {answer.get('status')}")
        return {(r["entry"], r["key"], r["code"]) for r in answer.get("refusals") or []}

    def applied(self, data: dict, label: str) -> tuple:
        answer = self.apply(data, label)
        why = ""
        if answer.get("status") != "APPLIED":      # apply's own refusal carries a count; plan names each entry and key
            why = f" planned again: {self.plan(data, label + '-why')[1].get('refusals')}"
        self.assertEqual((answer.get("status"), (answer.get("refusal") or {}).get("code")), ("APPLIED", None),
                         f"the task draft was not applied ({label}): {answer.get('status')} {answer.get('refusal')}{why}")
        return {e["key"]: e["uid"] for e in answer["entries"]}, answer

    def body_of(self, uid: str) -> str:
        raw = self.s.file_of(uid).read_text(encoding="utf-8")
        return raw[raw.find("\n---\n", 3) + len("\n---\n"):]

    # ---- the fixture itself: the draft without its tasks is a valid draft (so a red below is the feature, not setup) --
    def test_the_draft_without_its_tasks_and_principal_plans_clean(self):
        data = self.draft()
        data["tasks"] = []
        del data["batch"]["principal"]          # a batch that holds no task needs none (and names none)
        code, answer = self.plan(data, "no-tasks")
        self.assertEqual((code, answer.get("status")), (0, "PLAN"),
                         f"the fixture's draft is not valid without its tasks and its principal: {answer.get('refusals')}")

    # ---- the task, as written ---------------------------------------------------------------------------------
    def test_a_commitment_becomes_a_task_with_its_refs_its_source_and_no_owner(self):
        uids, _answer = self.applied(self.draft(), "ok")
        task = self.s.frontmatter_of(uids["send-the-scope"])
        self.assertEqual((task.get("type"), task.get("status")), ("task", "new"),
                         f"a drafted task is not a task born `new`: {task.get('type')} {task.get('status')}")
        self.assertEqual(set(task.get("refs") or []), {uids["survey-scope-thread"], uids["brennick"], SALTMARSH},
                         f"a task's refs are not the interaction, the party and the source: {task.get('refs')}")
        self.assertNotIn("owner", task, f"a task's owner was set although the manifest names none: {task.get('owner')}")
        self.assertNotIn("@", json.dumps(task), "a task still names an @key after apply")
        self.assertEqual(task.get("extraction_scope") in {"private", "argo-private"}, True,
                         f"a drafted task is not private: {task.get('extraction_scope')}")
        body = self.body_of(uids["send-the-scope"])
        self.assertIn("Send the draft survey scope by Friday.", body, "the commitment's own words are not in the task")
        # The source is filed as saltmarsh-survey-dossier-<uid>.md: the link names that file (task f015f33ce70d).
        self.assertIn(f"[{SALTMARSH}](saltmarsh-survey-dossier-{SALTMARSH}.md)", body,
                      "the task's body does not link its source by the file it is named")

    def test_a_task_that_names_nobody_is_asked_of_the_batchs_principal_and_one_that_names_an_entity_of_it(self):
        uids, _answer = self.applied(self.draft(), "asked")
        first = self.s.frontmatter_of(uids["send-the-scope"])
        second = self.s.frontmatter_of(uids["approve-the-drawings"])
        self.assertEqual((first.get("requested_by"), first.get("requested_of")), (APPLY_PRINCIPAL_UID, APPLY_PRINCIPAL_UID),
                         f"a task that names nobody is not asked of the batch's principal by that principal: "
                         f"{first.get('requested_by')} {first.get('requested_of')}")
        self.assertEqual((second.get("requested_by"), second.get("requested_of")), (APPLY_PRINCIPAL_UID, uids["harbour-office"]),
                         f"a task that names an entity is not asked of that entity (requested_by stays the principal): "
                         f"{second.get('requested_by')} {second.get('requested_of')}")

    def test_the_plan_prints_how_many_tasks_are_asked_of_the_principal(self):
        code, answer = self.plan(self.draft(), "count")
        self.assertEqual(code, 0, f"a valid task draft was refused: {answer.get('refusals')}")
        self.assertEqual(answer.get("tasks"), {"count": 2, "asked_of_the_principal": 1, "principal": APPLY_PRINCIPAL_UID},
                         f"the plan does not state its task count and how many are asked of the principal: {answer.get('tasks')}")
        text = self.s.extract("plan", str(self.manifest(self.draft(), "count-text"))).stdout
        self.assertIn("1 of 2 task(s) will be asked of the principal", text,
                      "the plan's printed text does not say how many tasks will be asked of the principal")
        order = answer.get("mint_order") or []
        self.assertEqual(order[-2:], ["send-the-scope", "approve-the-drawings"],
                         f"the tasks are not minted after the records they name: {order}")

    # ---- what is refused ---------------------------------------------------------------------------------------
    def test_a_batch_that_holds_a_task_names_a_principal_who_resolves_to_a_human(self):
        none = self.draft()
        del none["batch"]["principal"]
        self.assertIn(("batch", "principal", "task-without-principal"), self.refusals(none, "no-principal"),
                      "a batch holding a task and naming no principal was planned or refused for another cause")
        unknown = self.draft()
        unknown["batch"]["principal"] = "nobody-by-that-name"
        self.assertIn(("batch", "principal", "principal-not-human"), self.refusals(unknown, "unknown-principal"),
                      "a principal that resolves to nobody was planned or refused for another cause")
        person = self.draft()
        person["batch"]["principal"] = SALTMARSH             # a governed record that is not a human principal
        self.assertIn(("batch", "principal", "principal-not-human"), self.refusals(person, "record-not-principal"),
                      "a record that is not a human principal was accepted as the batch's principal")
        every = self.draft()                                 # every task names its own recipient, and still
        del every["batch"]["principal"]
        every["tasks"][0]["requested_of"] = "@brennick"
        self.assertIn(("batch", "principal", "task-without-principal"), self.refusals(every, "every-task-named"),
                      "a batch whose every task names its recipient was planned with no principal for requested_by")

    def test_a_task_is_never_created_without_its_source(self):
        no_source = self.draft()
        del no_source["tasks"][0]["source"]
        self.assertIn(("send-the-scope", "source", "task-without-source"), self.refusals(no_source, "no-source"),
                      "a task with no source was planned or refused for another cause")
        ungoverned = self.draft()
        ungoverned["tasks"][0]["source"] = "fc09ffffffff"
        self.assertIn(("send-the-scope", "source", "source-not-governed"), self.refusals(ungoverned, "ungoverned-source"),
                      "a task citing a record the Studio does not hold was planned")

    def test_a_task_names_entries_of_the_right_kind_and_no_cycle_can_form(self):
        missing = self.draft()
        missing["tasks"][0]["refs"].append("@nobody-here")
        self.assertIn(("send-the-scope", "refs[2]", "unknown-key"), self.refusals(missing, "missing-key"),
                      "a task naming a key no entry holds was planned")
        wrong = self.draft()
        wrong["tasks"][0]["refs"].append("@approve-the-drawings")        # a task is not a thing a task refers to
        self.assertIn(("send-the-scope", "refs[2]", "wrong-kind-key"), self.refusals(wrong, "task-as-ref"),
                      "a task naming another task in its refs was planned")
        asked = self.draft()
        asked["tasks"][1]["requested_of"] = "@survey-scope-thread"       # an interaction is not an entity
        self.assertIn(("approve-the-drawings", "requested_of", "wrong-kind-key"), self.refusals(asked, "asked-of-an-interaction"),
                      "a task asked of an interaction was planned")
        bare = self.draft()
        bare["tasks"][0]["requested_of"] = "Sol Brennick"                 # a name is not a reference
        self.assertIn(("send-the-scope", "requested_of", "bad-party-reference"), self.refusals(bare, "asked-of-a-name"),
                      "a task asked of a bare name was planned: nothing is assigned by guess")
        empty = self.draft()
        empty["tasks"][0]["refs"] = []
        self.assertIn(("send-the-scope", "refs", "task-without-refs"), self.refusals(empty, "no-refs"),
                      "a task naming neither its interaction nor a party was planned")

    def test_a_task_never_takes_its_requester_or_owner_from_who_spoke(self):
        requester = self.draft()
        requester["tasks"][0]["requested_by"] = "@brennick"             # the speaker, as the requester
        self.assertIn(("send-the-scope", "requested_by", "generated-field"), self.refusals(requester, "requested-by"),
                      "a manifest authored the task's requester: it is the batch's principal, on every task")
        guessed = self.draft()
        guessed["tasks"][0]["owner"] = "Sol Brennick"                     # a name, not a reference
        self.assertIn(("send-the-scope", "owner", "bad-party-reference"), self.refusals(guessed, "owner-by-name"),
                      "a task's owner was accepted as a bare name")
        named = self.draft()
        named["tasks"][0]["owner"] = "@brennick"                          # named by the manifest: the one way an owner is set
        uids, _answer = self.applied(named, "owner-named")
        task = self.s.frontmatter_of(uids["send-the-scope"])
        self.assertEqual(task.get("owner"), uids["brennick"],
                         f"an owner the manifest names was not written as named: {task.get('owner')}")

    def test_a_recipient_or_owner_uid_is_an_entity_or_a_human_principal(self):
        """Argus 3347 (Metis 1999's uid-kind pair): an existing uid named as a task's `requested_of` or `owner` is checked
        for its KIND, not only for its presence: a person, a company or a human principal is accepted, a record of any
        other kind (here two governed sources) is refused naming the entry and the field."""
        for field, uid in (("requested_of", SALTMARSH), ("owner", QUAY)):
            planted = self.draft()
            planted["tasks"][0][field] = uid
            self.assertIn(("send-the-scope", field, "not-an-entity"), self.refusals(planted, f"{field}-not-an-entity"),
                          f"a task asked of, or owned by, a record that is not an entity was planned ({field}: {uid})")
        for field, uid in (("requested_of", OKAFOR_UID), ("owner", OKAFOR_UID), ("requested_of", APPLY_PRINCIPAL_UID)):
            valid = self.draft()
            valid["tasks"][0][field] = uid
            code, answer = self.plan(valid, f"{field}-{uid}")
            self.assertEqual((code, answer.get("status")), (0, "PLAN"),
                             f"a valid entity or human principal was refused as a task's {field}: {uid}: {answer.get('refusals')}")
        named = self.draft()
        named["tasks"][0]["requested_of"] = OKAFOR_UID
        uids, _answer = self.applied(named, "entity-named")
        task = self.s.frontmatter_of(uids["send-the-scope"])
        self.assertEqual((task.get("requested_of"), task.get("requested_by")), (OKAFOR_UID, APPLY_PRINCIPAL_UID),
                         f"a task asked of an existing person was not written as named: {task.get('requested_of')}")

    def test_the_tasks_text_is_scanned_like_every_other_authored_field(self):
        phone = self.draft()
        phone["tasks"][0]["text"] = "Send the draft scope, then ring Sol on 555 010 4477 about it."
        self.assertIn(("send-the-scope", "text", "contact-detail"), self.refusals(phone, "phone-in-the-text"),
                      "a contact detail in a task's text was planned: the shared scan did not run over it")


# ==== AC3's queue assertion (leg 3, slice 3a; the amendment's C1a and C1b, `2611e0a07`) ====================
class UnlinkedParticipantsAreKeptForReview(unittest.TestCase):
    """AC3: a participant plan does not link (a MAYBE, an AMBIGUOUS name or a NONE) is left null, kept with its name,
    listed by the plan with each candidate (C1a), and kept, with each candidate, in the run's receipt inside the
    approved snapshot: the receipt is where the principal finds an unlinked participant after `apply`. B3's
    unresolved queue is described as it is (C1b): it lists a name no record answers to and a MAYBE with its possible
    match, and never an AMBIGUOUS name; the test asserts that absence, so a change to B3's rule turns it red. No
    second queue is built and B3 is not changed. Invented names only (the extraction corpus's)."""

    RUN = "queue-the-names"
    # the written name, the resolution B3's resolver gives it in this corpus, the candidates it names
    NAMES = (("Okafor, Dami", "MATCH", [OKAFOR_UID]), ("Calloway, Ines", "AMBIGUOUS", CALLOWAY_UIDS),
             ("Lisle, Marguerite", "MAYBE", [LYSLE_UID]), ("Quillfeather, Odo", "NONE", []))

    def setUp(self):
        self.s = ExtractionApplyStudio("queue")
        self.addCleanup(self.s.close)

    def draft(self) -> dict:
        return {
            "batch": {"run": self.RUN, "executive": "fixture-drafter", "scope": "private"},
            "sources": [SALTMARSH],
            "parties": [],
            "interactions": [
                {"key": "survey-scope-thread", "title": "2026-03-18 The survey scope thread is answered",
                 "interaction_type": "email", "occurrence": "occurred", "occurred": "2026-03-18",
                 "participants": [{"name": name, "role": role} for (name, _r, _c), role
                                  in zip(self.NAMES, ("author", "recipient", "cc", "cc"))],
                 "source": {"uid": SALTMARSH, "where": "Pasted thread", "basis": "primary"},
                 "summary": "The survey scope thread was answered with a promise of the draft scope by Friday."},
            ],
            "tasks": [],
        }

    def manifest(self, data: dict) -> Path:
        folder = self.s.base / "manifests"
        folder.mkdir(exist_ok=True)
        path = folder / f"{self.RUN}.yaml"
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        return path

    def planned_and_applied(self) -> tuple:
        path = self.manifest(self.draft())
        plan = json.loads(self.s.extract("--json", "plan", str(path)).stdout)
        self.assertEqual(plan.get("status"), "PLAN", f"FIXTURE DID NOT PLANT: the plan refused: {plan.get('refusals')}")
        proc = self.s.extract("--json", "apply", str(path))
        applied = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
        self.assertEqual(applied.get("status"), "APPLIED",
                         f"FIXTURE DID NOT PLANT: the apply did not finish: {applied.get('refusal')} {proc.stderr[-300:]}")
        receipt = json.loads((self.s.root / RUNS_REL / f"{self.RUN}.json").read_text(encoding="utf-8"))
        return plan, applied, receipt

    @staticmethod
    def rows_of(rows) -> list:
        """(written name, resolution, party, sorted candidate uids) of each listed participant."""
        return sorted((row["name"], row["resolution"], row["party"], sorted(c["uid"] for c in row.get("candidates") or []))
                      for row in rows)

    def queue(self) -> dict:
        proc = self.s.run("-B", "vault/tools/tropo-people.py", "--json", "unresolved")
        try:
            return json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"FIXTURE DID NOT PLANT: tropo-people.py unresolved printed no JSON "
                                 f"(exit {proc.returncode}): {(proc.stdout + proc.stderr)[-400:]}") from None

    def queue_names(self, answer: dict) -> dict:
        """{written name: [possible match uids]} of what B3's queue lists, read from the product's own answer."""
        found = answer.get("unresolved") or answer.get("entries") or answer.get("items") or []
        return {row["name"]: sorted(m["uid"] for m in row.get("possible_matches") or []) for row in found}

    def test_the_fixtures_resolve_as_the_class_says(self):
        _plan, _applied, receipt = self.planned_and_applied()
        got = sorted((row["name"], row["resolution"]) for entry in receipt["snapshot"] for row in entry["resolutions"])
        self.assertEqual(got, sorted((name, resolution) for name, resolution, _c in self.NAMES),
                         f"FIXTURE DID NOT PLANT: the four names do not resolve as MATCH, AMBIGUOUS, MAYBE and NONE: {got}")

    # ---- C1a: listed by the plan, and kept with each candidate in the receipt's approved snapshot -----------------
    def test_an_unlinked_participant_is_listed_by_the_plan_and_kept_with_its_candidates_in_the_receipt(self):
        plan, _applied, receipt = self.planned_and_applied()
        want = sorted((name, resolution, None, sorted(candidates)) for name, resolution, candidates in self.NAMES
                      if resolution != "MATCH")
        listed = self.rows_of(plan.get("unresolved") or [])
        self.assertEqual((len(listed), listed), (len(want), want),
                         f"the plan does not list each unlinked participant with its candidates: {listed}")
        kept = self.rows_of(row for entry in receipt["snapshot"] for row in entry["resolutions"]
                            if row["party"] is None and row["resolution"] != "group")
        self.assertEqual((len(kept), kept), (len(want), want),
                         f"the receipt's snapshot does not keep each unlinked participant with its candidates: {kept}")
        record = next(uid for entry in receipt["entries"] for uid in [entry.get("uid")] if uid)
        written = self.s.frontmatter_of(record).get("participants") or []
        by_name = {part.get("name"): part.get("party") for part in written}
        self.assertEqual([by_name.get(name) for name, resolution, _c in self.NAMES if resolution != "MATCH"],
                         [None, None, None],
                         f"an unlinked participant was linked in the record or dropped from it: {by_name}")
        self.assertEqual(by_name.get("Okafor, Dami"), OKAFOR_UID, f"the one MATCH was not linked: {by_name}")

    # ---- C1b: B3's queue applies its own rule, and the AMBIGUOUS name's absence is asserted ------------------------
    def test_the_queue_lists_the_maybe_and_the_plain_name_and_never_the_ambiguous_one(self):
        self.planned_and_applied()
        answer = self.queue()
        names = self.queue_names(answer)
        self.assertGreater(len(names), 0, f"FIXTURE DID NOT PLANT: B3's queue is empty after apply: {answer}")
        self.assertEqual(names.get("Lisle, Marguerite"), [LYSLE_UID],
                         f"B3's queue does not list the MAYBE with its possible match: {names}")
        self.assertIn("Quillfeather, Odo", names, f"B3's queue does not list the plain NONE name: {names}")
        self.assertNotIn("Calloway, Ines", names,
                         f"an AMBIGUOUS name was listed in B3's queue: {names}")
        self.assertNotIn("Okafor, Dami", names, f"a linked MATCH was listed in B3's queue: {names}")


# ==== AC13 (leg 3, slice 3b): private, portable and honest about its limits ================================
SKILL_PATH = TOOLS.parent / "skills" / "extract-parties.skill.md"
#: The three tools, the three libraries and the skill (the shipped files). The names no shipped tool or skill carries are
#: written in pieces, so that this file does not itself carry them.
SHIPPED_TOOLS = ("tropo-extract-parties.py", "tropo-curate.py", "tropo-convert-notes.py")
SHIPPED_LIBS = ("lib/parties_draft.py", "lib/curation.py", "lib/route2.py")
NEVER_NAMED = ("Mind" + "Bridge", "Cos" + "mo", "found" + "er")
PHONE_TEXT = "Ring them on +44 7700 900789 any time."          # a drama-range number, invented
EMAIL_TEXT = "write to sol.private@mailbox-example.org"        # an invented address
#: (command's tool, its commands): every one's help states what it does not do.
HELPED = (("tropo-extract-parties.py", ("read", "plan", "apply", "verify")),
          ("tropo-curate.py", ("duplicates", "queue", "card", "statement", "confirm", "merge")),
          ("tropo-convert-notes.py", ("plan", "apply", "verify", "rollback")))


def _shipped() -> list:
    return [TOOLS / rel for rel in SHIPPED_TOOLS + SHIPPED_LIBS] + [SKILL_PATH]


def _negated(text: str, words: tuple) -> bool:
    """True when one sentence of `text` holds every word of `words` and a negation."""
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        low = sentence.lower()
        if all(word in low for word in words) and re.search(r"\b(not|never|neither|nor)\b", low):
            return True
    return False


class PrivatePortableHonest(unittest.TestCase):
    """AC13: everything extraction writes is private by default; the shared contact scan (B1) runs over every authored
    field before any write and a draft quoting a third party's contact detail is refused at plan time naming the field;
    no shipped tool or skill names a customer or a founder, no shipped path is absolute, the shipped Python parses at the
    interpreter floor the box ships, and every command's help states what it does not do. The customer-Studio run
    (genesis only: read, plan, apply, verify, merge and convert end to end) is `GenesisStudioRunsEndToEnd`."""

    @classmethod
    def setUpClass(cls):
        cls.s = ExtractionApplyStudio("honest")
        cls.manifests = cls.s.base / "manifests"
        cls.manifests.mkdir()

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def manifest(self, data: dict, label: str) -> Path:
        path = self.manifests / f"{label}.yaml"
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        return path

    def cli(self, *args: str) -> tuple:
        proc = self.s.extract("--json", *args)
        try:
            return proc.returncode, json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"tropo-extract-parties.py {' '.join(args)} printed no JSON (exit {proc.returncode}): "
                                 f"{(proc.stdout + proc.stderr)[-500:]}") from None

    # ---- portable: what the shipped files name, and where ---------------------------------------------------------
    def test_no_shipped_tool_or_skill_names_a_customer_or_a_founder(self):
        files = _shipped()
        self.assertTrue(SKILL_PATH.exists(), f"the skill is not written: {SKILL_PATH.relative_to(TOOLS.parent.parent)}")
        hits = []
        for path in files:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for word in NEVER_NAMED:
                    if re.search(rf"\b{re.escape(word)}\b", line, re.IGNORECASE):
                        hits.append((path.name, number, word[:3] + "..."))
        self.assertEqual((len(files), hits), (7, []), f"a shipped file names a customer or a founder: {hits} in {len(files)} files")

    def test_no_shipped_path_is_absolute(self):
        pattern = re.compile(r"(?<![\w.~$}])(/Users/|/home/|/tmp/|/var/|/opt/|/private/|/Volumes/|[A-Za-z]:\\\\)")
        hits, scanned = [], 0
        for path in _shipped():
            if not path.exists():
                continue
            scanned += 1
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                match = pattern.search(line)
                if match:
                    hits.append((path.name, number, match.group(1)))
        self.assertEqual((scanned, hits), (7, []), f"a shipped file holds an absolute path: {hits} ({scanned} files read)")

    def test_the_shipped_python_parses_at_the_interpreter_floor(self):
        preflight = (TOOLS / "tropo-preflight.py").read_text(encoding="utf-8")
        match = re.search(r"^PYTHON_FLOOR = \((\d+), (\d+)\)", preflight, re.MULTILINE)
        self.assertIsNotNone(match, "the interpreter floor is not declared where the box declares it (tropo-preflight.py)")
        floor = (int(match.group(1)), int(match.group(2)))
        parsed = []
        for rel in SHIPPED_TOOLS + SHIPPED_LIBS:
            ast.parse((TOOLS / rel).read_text(encoding="utf-8"), filename=rel, feature_version=floor)
            parsed.append(rel)
        self.assertEqual((len(parsed), floor >= (3, 8)), (6, True), f"the floor read as {floor}; parsed {parsed}")

    # ---- honest: every command's help states what it does not do ----------------------------------------------------
    def helps(self) -> dict:
        import tempfile
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
        telemetry = tempfile.TemporaryDirectory()
        self.addCleanup(telemetry.cleanup)
        env.update(TROPO_TELEMETRY_ROOT=telemetry.name, TROPO_ORIGIN="test")      # the wrapped tools log here, not in the Studio
        out = {}
        for tool, commands in HELPED:
            for command in commands:
                proc = subprocess.run([sys.executable, "-B", str(TOOLS / tool), command, "--help"], cwd=str(TOOLS.parent.parent),
                                      capture_output=True, text=True, env=env, timeout=120)
                self.assertEqual(proc.returncode, 0, f"{tool} {command} --help exited {proc.returncode}: {proc.stderr[-300:]}")
                out[(tool, command)] = proc.stdout
        return out

    def test_every_commands_help_states_what_it_does_not_do(self):
        helps = self.helps()
        self.assertEqual(len(helps), 14, f"the help of every command was read: {sorted(helps)}")
        for (tool, command), text in sorted(helps.items()):
            self.assertTrue(_negated(text, ()), f"{tool} {command}: its help states no limit (what it does not do)")
        for command in ("read", "plan", "apply", "verify"):
            self.assertTrue(_negated(helps[("tropo-extract-parties.py", command)], ("confirm", "merge", "guess")),
                            f"extraction `{command}`: its help does not say it does not confirm, merge or guess")
        for command in ("duplicates", "queue", "card"):
            self.assertTrue(_negated(helps[("tropo-curate.py", command)], ("merge",)) and
                            _negated(helps[("tropo-curate.py", command)], ("confirm",)),
                            f"curation `{command}`: its help does not say it neither merges nor confirms")
        for command in ("merge", "confirm"):
            text = " ".join(helps[("tropo-curate.py", command)].lower().split())
            self.assertTrue("human principal" in text and "refused" in text,
                            f"curation `{command}`: its help does not say it acts only for a human principal and refuses others")

    def test_the_skill_says_what_is_mechanical_what_is_judged_and_what_is_never_written(self):
        self.assertTrue(SKILL_PATH.exists(), f"the skill is not written: {SKILL_PATH.relative_to(TOOLS.parent.parent)}")
        text = SKILL_PATH.read_text(encoding="utf-8")
        low = " ".join(text.lower().split())
        for command in ("read", "plan", "apply", "verify"):
            self.assertIn(f"tropo-extract-parties.py {command}", low, f"the skill never shows `{command}`")
        for needle, why in (("mechanical", "what is mechanical"), ("judgment", "what needs judgment"),
                            ("never", "what is never written"), ("principal", "how the draft reaches the principal"),
                            ("unverified", "that every draft is unverified")):
            self.assertIn(needle, low, f"the skill does not say {why}")
        self.assertTrue(_negated(text, ("confirm", "merge")), "the skill does not say a draft never confirms or merges")
        front = text.split("---")[1] if text.startswith("---") else ""
        data = yaml.safe_load(front) or {}
        self.assertEqual((data.get("type"), bool(data.get("uid")), data.get("name") or data.get("skill")),
                         ("how-to", True, "extract-parties"), f"the skill's frontmatter is not a governed how-to: {sorted(data)}")

    # ---- private: scope by default, a contact detail refused before any write ----------------------------------------
    def test_every_record_and_receipt_is_private_by_default_and_a_card_stores_nothing(self):
        data = task_run_draft("isolde-varga", "private-by-default", person="Ottoline Wrenfield", company="Wrenfield quay office")
        del data["batch"]["scope"]                                        # the scope the manifest does not name
        before = self.s.state()
        code, answer = self.cli("apply", str(self.manifest(data, "private-by-default")))
        self.assertEqual((code, answer.get("status")), (0, "APPLIED"), f"FIXTURE DID NOT PLANT: {answer.get('refusal')}")
        receipt = json.loads((self.s.root / RUNS_REL / "private-by-default.json").read_text(encoding="utf-8"))
        scopes = sorted({entry["extraction_scope"] for entry in receipt["snapshot"]})
        self.assertEqual((len(receipt["snapshot"]), scopes), (5, ["private"]),
                         f"the receipt's snapshot holds an entry that is not private: {scopes}")
        written = [self.s.frontmatter_of(line["uid"]).get("extraction_scope") for line in receipt["entries"]]
        self.assertEqual((len(written), sorted(set(written))), (5, ["private"]), f"a record was written not private: {written}")
        after_apply = self.s.state()
        self.assertNotEqual(before, after_apply, "FIXTURE DID NOT PLANT: apply changed no byte")
        proc = self.s.run("-B", "vault/tools/tropo-curate.py", "card", "fc0901000001")
        self.assertEqual(proc.returncode, 0, f"FIXTURE DID NOT PLANT: card exited {proc.returncode}: {proc.stderr[-300:]}")
        self.assertNotIn("5d3a9c1e-7b42-4e8f-9a61-0c2b7d4e8f13", proc.stdout.lower(),
                         "a card printed an identifier's value")
        self.assertEqual(self.s.state(), after_apply, "a card wrote a byte")

    def test_a_third_partys_contact_detail_is_refused_before_anything_is_written(self):
        variants = [
            ("a fact's text", lambda m: m["parties"][0]["facts"][0].__setitem__("text", PHONE_TEXT), ("brennick", "facts[0].text")),
            ("an alias", lambda m: m["parties"][0].__setitem__("aliases", ["Sol", PHONE_TEXT]), ("brennick", "aliases[1]")),
            ("a company's role", lambda m: m["parties"][1]["roles"][0].__setitem__("role", PHONE_TEXT),
             ("harbour-office", "roles[0].role")),
            ("an interaction's summary", lambda m: m["interactions"][0].__setitem__("summary", EMAIL_TEXT),
             ("survey-scope-thread", "summary")),
            ("a task's text", lambda m: m["tasks"][0].__setitem__("text", PHONE_TEXT), ("send-the-scope", "text")),
            ("a task's title", lambda m: m["tasks"][0].__setitem__("title", EMAIL_TEXT), ("send-the-scope", "title")),
        ]
        self.assertGreater(len(variants), 0)
        for number, (label, plant, (entry, key)) in enumerate(variants):
            with self.subTest(field=label):
                data = task_run_draft("isolde-varga", f"scan-first-{number}", person="Rook Alderwick", company="Alderwick quay office")
                plant(data)
                path = self.manifest(data, f"scan-first-{number}")
                before = self.s.state()
                code, applied = self.cli("apply", str(path))
                self.assertEqual((code, applied.get("status")), (1, "REFUSED"),
                                 f"a draft carrying a third party's phone number was written ({label}): "
                                 f"exit {code} {applied.get('status')}")
                self.assertEqual(self.s.state(), before, f"a refused draft changed a byte ({label})")
                code, planned = self.cli("plan", str(path))
                found = {(item["entry"], item["key"], item["code"]) for item in planned.get("refusals") or []}
                self.assertIn((entry, key, "contact-detail"), found,
                              f"the contact detail was not refused naming its field ({label}): {sorted(found)}")


# ==== AC12 (leg 3, slice 3b): the synthetic corpus keeps ambiguity ===========================================
CORPUS = TESTS / "fixtures" / "extraction"


def _corpus_text(*parts: str) -> str:
    return (CORPUS.joinpath(*parts)).read_text(encoding="utf-8")


def _fold_name(text: str) -> str:
    import unicodedata
    stripped = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", stripped.lower()).split())


def _corpus_people(folder: str) -> list:
    """[(path, frontmatter)] of each person record under one corpus folder."""
    out = []
    for path in sorted(CORPUS.joinpath(*folder.split("/")).glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if text.startswith("---\n") and "\n---" in text[4:]:
            fm = yaml.safe_load(text[4:text.index("\n---", 4)]) or {}
            if fm.get("type") == "person":
                out.append((path, fm))
    return out


def _marker_ids_and_timelines():
    text = _corpus_text("extraction", "vault", "files", "saltmarsh-survey-dossier-fc0902000001.md")
    lines = [line for line in text.splitlines() if line.startswith("- ") and "—" in line or line.startswith("- Site") or line.startswith("- Contract")]
    month = [l for l in lines if re.match(r"- \d{4}-\d{2} —", l)]
    year = [l for l in lines if re.match(r"- \d{4} —", l)]
    undated = [l for l in lines if not re.match(r"- \d{4}", l)]
    days = {}
    for line in lines:
        m = re.match(r"- (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) —", line)
        if m:
            days.setdefault(m.group(1), []).append(m.group(2))
    same_day = [day for day, times in days.items() if len(times) >= 2]
    ids = re.findall(r"directory id[: ]+([0-9A-Fa-f-]{36})", text)
    return len(ids) >= 2 and len(month) >= 1 and len(year) >= 1 and len(undated) >= 1 and len(same_day) >= 1, \
        f"ids {len(ids)}, month {len(month)}, year {len(year)}, undated {len(undated)}, same-day {len(same_day)}"


def _marker_nested_quotes():
    depths = [len(re.match(r"^((?:>\s*)*)", line).group(1).replace(" ", "")) for name in
              ("saltmarsh-survey-dossier-fc0902000001.md", "quay-meeting-dossier-fc0902000002.md")
              for line in _corpus_text("extraction", "vault", "files", name).splitlines()]
    return max(depths) >= 2, f"deepest quote {max(depths)}"


def _marker_last_first():
    line = next((l for l in _corpus_text("extraction", "vault", "files", "quay-meeting-dossier-fc0902000002.md").splitlines()
                 if l.startswith("Attendees:")), "")
    names = [n.strip() for n in line[len("Attendees:"):].split(";") if "," in n]
    return len(names) >= 2, f"{len(names)} `Last, First` attendee(s)"


def _marker_name_collisions_and_near_namesakes():
    people = _corpus_people("extraction/vault/files")
    folded = {}
    for _path, fm in people:
        folded.setdefault(_fold_name(str(fm.get("name"))), []).append(fm.get("uid"))
    collisions = [name for name, uids in folded.items() if len(uids) >= 2]
    import difflib
    written = set(re.findall(r"\b([A-Z][a-z]+), ([A-Z][a-z]+)", _corpus_text("extraction", "vault", "files", "quay-meeting-dossier-fc0902000002.md")))
    held = {_fold_name(str(fm.get("name"))).split()[-1] for _p, fm in people}
    near = [(a, b) for (a, _first) in written for b in held
            if a.lower() != b and difflib.SequenceMatcher(None, a.lower(), b).ratio() >= 0.7]
    return len(collisions) >= 1 and len(near) >= 1, f"collisions {collisions}, near-namesakes {near}"


def _marker_recordless_namesake():
    text = _corpus_text("curation", "2026-03-a-meeting-known-from-a-summary-fc0700000002.md")
    names = re.findall(r"^- party: null\n  name: (.+)$", text, re.MULTILINE)
    held = {_fold_name(str(fm.get("name"))) for _p, fm in _corpus_people("curation")}
    twins = [n for n in names if any(h.split()[0] == _fold_name(n).split()[0] and h != _fold_name(n) for h in held)]
    return len(twins) >= 1, f"record-less names {names}, with a namesake record: {twins}"


def _marker_shared_identifier():
    values = {}
    for _path, fm in _corpus_people("curation"):
        value = (fm.get("identifiers") or {}).get("directory_id")
        if value:
            values.setdefault(str(value).lower(), []).append(fm.get("uid"))
    shared = {v: u for v, u in values.items() if len(u) >= 2}
    return len(shared) >= 1, f"{len(shared)} identifier value(s) held by two records"


def _marker_contested():
    text = _corpus_text("curation", "ottoline-fairweather-fc0100000060.md")
    return "contested" in text and "retracted" in text, f"contested {'contested' in text}, retracted {'retracted' in text}"


def _marker_cc_beside_direct():
    cc, direct = set(), set()
    for name in ("saltmarsh-survey-dossier-fc0902000001.md", "quay-meeting-dossier-fc0902000002.md"):
        for line in _corpus_text("extraction", "vault", "files", name).splitlines():
            body = line.lstrip("> ").strip()
            for label, bucket in (("Cc:", cc), ("To:", direct), ("Attendees:", direct)):
                if body.startswith(label):
                    bucket.update(n.strip() for n in body[len(label):].split(";") if n.strip())
    both = sorted(cc & direct)
    return len(both) >= 1, f"in a Cc line and a direct line: {both}"


def _marker_summary_marked_sourced():
    data = yaml.safe_load(_corpus_text("extraction", "manifests", "summary-marked-sourced.yaml"))
    entry = data["interactions"][0]
    return (entry.get("level"), (entry.get("source") or {}).get("basis")) == ("sourced", "summary"), \
        f"level {entry.get('level')}, basis {(entry.get('source') or {}).get('basis')}"


def _marker_stub_profile():
    text = _corpus_text("extraction", "vault", "files", "profile-stub-okafor-fc0902000003.md")
    return "Stub:" in text and len(re.findall(r"^Directory id:", text, re.MULTILINE)) == 1, "a stub with one directory id"


def _marker_group():
    hits = [l for name in ("saltmarsh-survey-dossier-fc0902000001.md", "quay-meeting-dossier-fc0902000002.md")
            for l in _corpus_text("extraction", "vault", "files", name).splitlines() if "(group)" in l]
    return len(hits) >= 1, f"{len(hits)} line(s) naming a group"


def _marker_old_notes_across_subfolders():
    folders = set()
    for path in CORPUS.joinpath("conversion").rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^type: note$", text, re.MULTILINE):
            folders.add(path.parent.relative_to(CORPUS / "conversion").as_posix())
    return len(folders) >= 2, f"old notes in {sorted(folders)}"


def _marker_principal_person():
    principals = {fm.get("uid") for path in CORPUS.joinpath("curation").glob("*.md")
                  for fm in [yaml.safe_load(path.read_text(encoding="utf-8")[4:path.read_text(encoding="utf-8").index("\n---", 4)]) or {}]
                  if fm.get("principal_class") == "human"}
    linked = [fm.get("uid") for _p, fm in _corpus_people("curation") if fm.get("principal_uid") in principals]
    return len(principals) >= 1 and len(linked) >= 1, f"{len(principals)} principal(s), {len(linked)} person record(s) linked to one"


#: AC12's list, one row each: (the behaviour, the marker that finds it in the fixtures, the tests that exercise it).
CORPUS_COVERAGE = (
    ("dossiers with directory ids and dated timelines (partial, undated, same-day times)", _marker_ids_and_timelines,
     (("MechanicalReadIsExact", "test_a_month_stays_a_month_and_a_year_a_year"),
      ("MechanicalReadIsExact", "test_an_undated_line_stays_undated"), ("MechanicalReadIsExact", "test_same_day_times_are_kept_as_text"))),
    ("pasted threads with nested quotes", _marker_nested_quotes, (("MechanicalReadIsExact", "test_ids_inside_nested_quotes_are_exact"),)),
    ("`Last, First` calendar names", _marker_last_first, (("MechanicalReadIsExact", "test_last_first_names_are_kept_whole_as_written"),)),
    ("name collisions and near-namesakes", _marker_name_collisions_and_near_namesakes,
     (("PlanValidatesWholeAndNeverGuesses", "test_maybe_ambiguous_and_none_are_left_null_kept_and_listed"),
      ("CorpusKeepsAmbiguity", "test_ambiguity_is_kept_and_what_is_absent_is_asserted"))),
    ("a record-less namesake of a record", _marker_recordless_namesake,
     (("DuplicatesAreReportedNeverMerged", "test_read_only_commands_change_no_byte"),)),
    ("two records sharing an identifier", _marker_shared_identifier,
     (("DuplicatesAreReportedNeverMerged", "test_a_shared_identifier_is_evidence_with_each_holders_issuer_and_source"),)),
    ("conflicting facts with `contested` flags", _marker_contested, (("CardNamesTheWeakLines", "test_flagged_statements_are_shown_as_flagged"),)),
    ("a cc beside a direct contact for one party", _marker_cc_beside_direct,
     (("MechanicalReadIsExact", "test_a_cc_is_never_read_as_a_direct_line"),)),
    ("a summary source marked sourced (as a negative control)", _marker_summary_marked_sourced,
     (("ExtractionDraftsOnly", "test_a_summary_basis_source_marked_sourced_is_refused_under_the_summary_checks_own_code"),
      ("ExtractionDraftsOnly", "test_the_unverified_ceiling_still_refuses_a_summary_marked_sourced_under_its_own_code"))),
    ("a stub profile", _marker_stub_profile, (("MechanicalReadIsExact", "test_nothing_is_inferred"),)),
    ("a `group: true` participant", _marker_group,
     (("MechanicalReadIsExact", "test_a_name_marked_as_a_group_is_read_as_written_and_not_classified"),
      ("PlanValidatesWholeAndNeverGuesses", "test_a_group_carrying_any_party_is_refused"))),
    ("old notes for conversion across subfolders", _marker_old_notes_across_subfolders,
     (("Route2ConversionIsGeneralAndChecked", "test_board_prose_and_a_nested_reference_that_no_index_edge_names_are_repointed"),)),
    ("a person who is also the principal", _marker_principal_person,
     (("DuplicatesAreReportedNeverMerged", "test_the_principal_pair_is_never_offered"),)),
)


class CorpusKeepsAmbiguity(unittest.TestCase):
    """AC12: the synthetic corpus proves ambiguity is kept, and the real-data cases stay with their Studio. A coverage
    assertion maps each behaviour AC12 lists to the fixture that carries it (found by a marker read from the fixture
    itself) and to the tests that exercise it (each must exist in this file); the plan's own answer is read for what is
    present and for what is absent; and the corpus is invented (no contact detail, no address, no phone number is stored).
    The pilot's own wordlist is the verifier's, held outside the tree: no list of real names is, or can be, in this file."""

    def test_each_listed_behaviour_has_a_fixture_and_a_test(self):
        self.assertEqual(len(CORPUS_COVERAGE), 13, "AC12 lists thirteen behaviours; the coverage table maps a different number")
        module = globals()
        for behaviour, marker, tests in CORPUS_COVERAGE:
            with self.subTest(behaviour=behaviour):
                found, detail = marker()
                self.assertTrue(found, f"no fixture carries the behaviour: {behaviour} ({detail})")
                self.assertGreater(len(tests), 0, f"no test is named for the behaviour: {behaviour}")
                for class_name, method in tests:
                    owner = module.get(class_name)
                    self.assertTrue(owner is not None and callable(getattr(owner, method, None)),
                                    f"the test named for `{behaviour}` does not exist: {class_name}.{method}")

    def test_ambiguity_is_kept_and_what_is_absent_is_asserted(self):
        s = ExtractionStudio("ambiguity")
        self.addCleanup(s.close)
        names = (("Okafor, Dami", "author"), ("Calloway, Ines", "recipient"), ("Lisle, Marguerite", "cc"), ("Quillfeather, Odo", "cc"))
        data = {"batch": {"run": "keep-the-ambiguity", "executive": "fixture-drafter", "scope": "private"},
                "sources": [SALTMARSH], "parties": [],
                "interactions": [{"key": "survey-scope-thread", "title": "2026-03-18 The survey scope thread is answered",
                                  "interaction_type": "email", "occurrence": "occurred", "occurred": "2026-03-18",
                                  "participants": [{"name": n, "role": r} for n, r in names],
                                  "source": {"uid": SALTMARSH, "where": "Pasted thread", "basis": "primary"},
                                  "summary": "The survey scope thread was answered with a promise of the draft scope by Friday."}],
                "tasks": []}
        folder = s.base / "manifests"
        folder.mkdir()
        path = folder / "keep-the-ambiguity.yaml"
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        before = s.state()
        proc = s.extract("--json", "plan", str(path))
        plan = json.loads(proc.stdout)
        self.assertEqual(plan.get("status"), "PLAN", f"FIXTURE DID NOT PLANT: {plan.get('refusals')}")
        rows = {row["name"]: row for row in plan["participants"]}
        self.assertEqual(len(rows), 4, f"FIXTURE DID NOT PLANT: the plan read {sorted(rows)}")
        # present
        self.assertEqual((rows["Okafor, Dami"]["resolution"], rows["Okafor, Dami"]["party"]), ("MATCH", OKAFOR_UID))
        self.assertEqual((rows["Calloway, Ines"]["resolution"], sorted(c["uid"] for c in rows["Calloway, Ines"]["candidates"])),
                         ("AMBIGUOUS", sorted(CALLOWAY_UIDS)), "the two people with one name were not both named as candidates")
        self.assertEqual((rows["Lisle, Marguerite"]["resolution"], [c["uid"] for c in rows["Lisle, Marguerite"]["candidates"]]),
                         ("MAYBE", [LYSLE_UID]), "the near-namesake was not named as a possible match")
        # absent
        linked = {row["name"]: row["party"] for row in plan["participants"] if row["party"] is not None}
        self.assertEqual(linked, {"Okafor, Dami": OKAFOR_UID}, f"a participant that is not a MATCH was linked: {linked}")
        self.assertFalse(set(linked.values()) & (set(CALLOWAY_UIDS) | {LYSLE_UID}),
                         "the namesake or one of two people with one name was linked")
        self.assertEqual(sorted(row["name"] for row in plan["unresolved"]), ["Calloway, Ines", "Lisle, Marguerite", "Quillfeather, Odo"],
                         "the plan's unresolved list is not exactly the three names that are not a MATCH")
        self.assertEqual(s.state(), before, "a plan changed a byte")

    def test_the_corpus_is_invented_and_stores_no_contact_detail(self):
        readme = _corpus_text("README.md")
        self.assertIn("**Invented.**", readme, "the corpus does not state its provenance as invented")
        self.assertIn("on none of its content", readme, "the corpus does not say it is modelled on none of the pilot's content")
        files = [p for p in CORPUS.rglob("*") if p.is_file()]
        self.assertGreater(len(files), 60, f"FIXTURE DID NOT PLANT: {len(files)} corpus files were read")
        from lib import personal_contact
        found, wrong_uids = [], []
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            for grade, _where, message in personal_contact.scan_text(text, path.name):
                if grade == personal_contact.ERROR:
                    found.append((path.relative_to(CORPUS).as_posix(), message[:60]))
            if re.search(r"https?://|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}", text):
                found.append((path.relative_to(CORPUS).as_posix(), "an address or a link"))
            if path.suffix == ".md" and path.parent.name == "files" or path.parent.name == "curation":
                uid = re.search(r"^uid: ['\"]?([^'\"\s]+)", text, re.MULTILINE)
                if uid and not uid.group(1).startswith("fc"):
                    wrong_uids.append(path.name)
        self.assertEqual((found, wrong_uids), ([], []), f"the corpus stores a contact detail or a uid that is not an invented one: {found} {wrong_uids}")


# ==== the three B4 tools are wrapped in the tool-call telemetry (Argus 3356; T7Coverage's rule for a tool born after the record) ====
class B4ToolsAreWrapped(unittest.TestCase):
    """Each B4 tool's `__main__` guard calls the existing `lib/tool_run` wrapper, as a wrapped sibling's does: one `begin`
    and one `end` line per call, under `$TROPO_TELEMETRY_ROOT` when it is set, and the exit code of the call is the exit
    code the tool returned (usage 2, a help 0). Nothing else about a tool changes. The test runs each tool twice (its help,
    and a flag it does not have) with a temporary telemetry root and reads the lines back."""

    def run_tool(self, tool: str, args: tuple, root: Path) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith(("GIT_", "TROPO_"))}
        env.update(TROPO_TELEMETRY_ROOT=str(root), TROPO_ORIGIN="test")
        return subprocess.run([sys.executable, "-B", str(TOOLS / tool), *args], cwd=str(TOOLS.parent.parent),
                              capture_output=True, text=True, env=env, timeout=300)

    def test_each_tool_logs_one_begin_and_one_end_per_call_and_keeps_its_exit_code(self):
        import tempfile
        studio_log = TOOLS.parent.parent / ".tropo-studio" / "tool-log"
        before = sorted(p.as_posix() for p in studio_log.rglob("*")) if studio_log.exists() else []
        for tool in SHIPPED_TOOLS:
            with self.subTest(tool=tool), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                exits = [self.run_tool(tool, args, root).returncode for args in (("--help",), ("--no-such-flag-at-all",))]
                lines = [json.loads(line) for path in sorted(root.rglob("*.jsonl")) for line in path.read_text(encoding="utf-8").splitlines()
                         if line.strip()]
                begins = [l for l in lines if l.get("k") == "begin" and l.get("tool") == tool]
                ends = [l for l in lines if l.get("k") == "end"]
                self.assertEqual((exits, len(begins), len(ends)), ([0, 2], 2, 2),
                                 f"a B4 tool did not write one begin and one end line per call: {tool} exits {exits}, "
                                 f"{len(begins)} begin(s), {len(ends)} end(s)")
                self.assertEqual(sorted(l["exit"] for l in ends), sorted(exits),
                                 f"the telemetry's exit is not the exit the tool returned: {tool}: {[l['exit'] for l in ends]} vs {exits}")
        after = sorted(p.as_posix() for p in studio_log.rglob("*")) if studio_log.exists() else []
        self.assertEqual(after, before, "a wrapped tool wrote its telemetry into the Studio's own tool-log, not under the telemetry root")


# ==== AC13's customer-Studio fixture (leg 3, slice 3b): genesis only, end to end ==============================
class GenesisCustomerStudio(ExtractionApplyStudio):
    """A Studio as a customer's genesis leaves it: the scratch Studio's `.tropo`, tools and capsules, and nothing of any
    crew (no agents, boards or docs), holding only the invented extraction corpus, its human principal, and one older
    note for conversion; indexed once, then a git repository with one commit (route 2 refuses a dirty tree)."""

    def __init__(self, label: str) -> None:
        self._seeded = False
        self._noted = False
        ScratchStudio.__init__(self, prefix=f"genesis-{label}-", strict=True)
        for args in (("init", "-q"), ("add", "-A"),
                     ("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c", "commit.gpgsign=false",
                      "commit", "-q", "-m", "genesis")):
            proc = self.git(*args)
            if proc.returncode != 0:
                raise AssertionError(f"FIXTURE DID NOT PLANT: git {args[0]} failed: {proc.stderr[-400:]}")

    def rebuild_index(self) -> None:
        if not self._noted:
            self._noted = True
            source = CONVERSION_FIXTURES / "vault" / "files" / "ada-quillfeather-fc0800000001.md"
            shutil.copy2(source, self.root / "vault" / "files" / source.name)
        ExtractionApplyStudio.rebuild_index(self)

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "--no-optional-locks", *args], cwd=self.root, env=_git_env(self.base, self.env()),
                              capture_output=True, text=True, timeout=120)


class GenesisStudioRunsEndToEnd(unittest.TestCase):
    """AC13: a customer Studio, genesis only, runs `read`, `plan`, `apply` and `verify` of extraction, `merge` of a
    duplicate the run drafted into the record it duplicates (by the human principal), and `convert` of an older note, end to
    end, through each tool's own command line; and at the end nothing in it claims more than a draft (no record holds a
    confirmation). The stages share one Studio, so they are one test, in order."""

    def setUp(self):
        self.s = GenesisCustomerStudio("end-to-end")
        self.addCleanup(self.s.close)

    def say(self, proc, what: str) -> dict:
        try:
            return json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"{what} printed no JSON object (exit {proc.returncode}): {(proc.stdout + proc.stderr)[-500:]}") from None

    def tool(self, name: str, *args: str) -> tuple:
        proc = self.s.run("-B", f"vault/tools/{name}", "--json", *args)
        return proc.returncode, self.say(proc, f"{name} {' '.join(args)}")

    def test_the_whole_path_runs_end_to_end_in_a_studio_that_is_genesis_only(self):
        root = self.s.root
        # 0. genesis only: no crew's content, only the invented corpus (and the one note)
        records = sorted(p.name for p in (root / "vault" / "files").glob("*.md"))
        self.assertGreater(len(records), 10, f"FIXTURE DID NOT PLANT: {len(records)} records")
        others = sorted(n for n in records if not re.search(r"fc0[0-9a-f]{9}\.md$", n))
        genesis = sorted((re.search(r"^type: (.+)$", t, re.M).group(1), re.search(r"^title: (.+)$", t, re.M).group(1))
                         for t in ((root / "vault" / "files" / n).read_text(encoding="utf-8") for n in others))
        self.assertEqual(genesis, [("entity", "Your Tropo Vault"), ("project", "01-studio-inbox")],
                         f"the Studio holds a record that is neither an invented fixture nor one genesis writes: {others}")
        self.assertEqual([d for d in ("agents", "boards", "docs") if (root / d).exists()], [],
                         "the genesis-only Studio holds a crew's folder")
        # 1. read
        code, read = self.tool("tropo-extract-parties.py", "read", SALTMARSH)
        self.assertEqual((code, read.get("status")), (0, "OK"), f"read: {read.get('refusal')}")
        self.assertGreaterEqual(len(read.get("identifiers") or []), 2, "read found no directory ids in the dossier")
        # 2. plan (the thread, two commitments, and one drafted person who duplicates a record the corpus holds)
        draft = task_run_draft("isolde-varga", "end-to-end", person="Ottoline Wrenfield", company="Wrenfield quay office")
        draft["parties"].append({"key": "dami-again", "type": "person", "name": "Dami Okafor",
                                 "facts": [{"text": "Named in the survey dossier.", "source": SALTMARSH, "as_of": "2026-03-18"}]})
        path = self.s.base / "end-to-end.yaml"
        path.write_text(yaml.safe_dump(draft, sort_keys=False, allow_unicode=True), encoding="utf-8")
        code, plan = self.tool("tropo-extract-parties.py", "plan", str(path))
        self.assertEqual((code, plan.get("status"), len(plan.get("entries") or [])), (0, "PLAN", 6),
                         f"plan: {plan.get('refusals') or plan.get('refusal')}")
        self.assertEqual((plan["tasks"]["count"], plan["tasks"]["asked_of_the_principal"]), (2, 1))
        # 3. apply, 4. verify
        code, applied = self.tool("tropo-extract-parties.py", "apply", str(path))
        self.assertEqual((code, applied.get("status"), len(applied.get("entries") or [])), (0, "APPLIED", 6),
                         f"apply: {applied.get('refusal')}")
        uids = {entry["key"]: entry["uid"] for entry in applied["entries"]}
        code, verified = self.tool("tropo-extract-parties.py", "verify", "end-to-end")
        self.assertEqual((code, verified.get("status"), verified.get("covered")), (0, "VERIFIED", 6),
                         f"verify: {verified.get('refusal') or verified.get('defects')}")
        # 5. the curator finds the duplicate the run drafted, and nothing was merged by itself
        code, found = self.tool("tropo-curate.py", "duplicates")
        pairs = [(sorted([p["a"]["uid"], p["b"]["uid"]]), [e["kind"] for e in p["evidence"]]) for p in found.get("pairs") or []]
        want = sorted([uids["dami-again"], OKAFOR_UID])
        self.assertEqual([p for p in pairs if p[0] == want], [(want, ["equal-name"])],
                         f"the duplicates report did not list the pair the run created: {pairs}")
        self.assertEqual(self.s.frontmatter_of(uids["dami-again"]).get("status"), "proposed",
                         "the duplicate was merged or changed before the principal acted")
        # 6. merge: plan writes nothing, then the human principal applies it
        before = self.s.state()
        code, preview = self.tool("tropo-curate.py", "merge", "--plan", uids["dami-again"], OKAFOR_UID)
        self.assertEqual((code, self.s.state()), (0, before), f"merge --plan wrote a byte or was refused: {preview.get('refusal')}")
        code, refused = self.tool("tropo-curate.py", "merge", "--apply", "--by", "quill", uids["dami-again"], OKAFOR_UID)
        self.assertEqual(code, 1, "an agent's slug was allowed to merge")
        code, merged = self.tool("tropo-curate.py", "merge", "--apply", "--by", "isolde-varga", uids["dami-again"], OKAFOR_UID)
        self.assertEqual(code, 0, f"merge: {merged.get('refusal')}")
        duplicate = self.s.frontmatter_of(uids["dami-again"])
        self.assertEqual((duplicate.get("status"), duplicate.get("state"), duplicate.get("merged_into")),
                         ("archived", "archived", OKAFOR_UID), f"the duplicate was not archived into its survivor: {duplicate}")
        # 7. convert the older note (a clean tree first), then verify the mapping
        for args in (("add", "-A"), ("-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture", "-c",
                                      "commit.gpgsign=false", "commit", "-q", "-m", "after merge")):
            self.assertEqual(self.s.git(*args).returncode, 0, f"FIXTURE DID NOT PLANT: git {args[0]}")
        ada = dict(GOOD_MANIFEST["conversions"][0])
        note = {"batch": {"run": "end-to-end-convert", "executive": "fixture", "scope": "private"}, "conversions": [ada]}
        cpath = self.s.base / "convert.yaml"
        cpath.write_text(yaml.safe_dump(note, sort_keys=False, allow_unicode=True), encoding="utf-8")
        code, cplan = self.tool("tropo-convert-notes.py", "plan", str(cpath))
        self.assertEqual((code, cplan.get("status")), (0, "PLAN"), f"convert plan: {cplan.get('refusals') or cplan.get('refusal')}")
        code, capplied = self.tool("tropo-convert-notes.py", "apply", str(cpath))
        self.assertEqual((code, capplied.get("status")), (0, "APPLIED"), f"convert apply: {capplied.get('refusal')}")
        code, cverified = self.tool("tropo-convert-notes.py", "verify", "end-to-end-convert")
        self.assertEqual((code, cverified.get("status")), (0, "VERIFIED"), f"convert verify: {cverified.get('refusal')}")
        old = self.s.frontmatter_of(ADA)
        new_uid = {m["old"]: m["new"] for m in capplied.get("mapping") or []}.get(ADA)
        self.assertTrue(new_uid, f"the conversion mapped no new record for the older note: {capplied.get('mapping')}")
        self.assertEqual((old.get("state"), old.get("superseded_by")), ("archived", new_uid),
                         f"the older note was not superseded by its new record: {old.get('state')} {old.get('superseded_by')}")
        converted = self.s.frontmatter_of(new_uid)
        self.assertEqual((converted.get("type"), converted.get("status")), ("person", "proposed"),
                         f"the converted record is not a person drafted at proposed: {converted.get('type')} {converted.get('status')}")
        # 8. nothing claims more than a draft: no record in the Studio holds a confirmation
        confirmed = [p.name for p in (root / "vault" / "files").glob("*.md")
                     if re.search(r"^confirmed_(by|on|source):", p.read_text(encoding="utf-8"), re.MULTILINE)]
        self.assertEqual(confirmed, [], f"a record holds a confirmation although nothing confirmed it: {confirmed}")


# ---------------------------------------------------------------------------------------------------------- #
# CONTROLS: each mutates the REAL file in place, proves its targets red BY ASSERTION with the named phrases, #
# and restores the exact bytes (also on SIGTERM / SIGINT / SIGHUP), verified by sha256.                      #
#   python3 -B vault/tools/tests/test_extraction_curation_f0151e47e6f6.py --control NAME                     #
#   ... --controls (all)        ... --list-controls                                                          #
# Exit 1 = every control run CAUGHT; 0 = any MISSED or VOID.                                                 #
# The seven named in the spec, then the builder's own partial regressions (prefixed `mutant-`).            #
# ---------------------------------------------------------------------------------------------------------- #

MODULE = "tests.test_extraction_curation_f0151e47e6f6"
_AC6 = f"{MODULE}.DuplicatesAreReportedNeverMerged"
_AC7 = f"{MODULE}.MergeIsThePrincipalsAct"
_AC8 = f"{MODULE}.ConfirmationIsThePrincipalsBatch"
_AC9 = f"{MODULE}.CardNamesTheWeakLines"
_AC10 = f"{MODULE}.Route2ConversionIsGeneralAndChecked"
_AC11 = f"{MODULE}.ConversionIsAtomicAndReversible"
_CHECK8 = f"{MODULE}.ConfirmedItemsDrawNoCheck8Finding"
_AC2 = f"{MODULE}.MechanicalReadIsExact"
_AC1 = f"{MODULE}.ExtractionDraftsOnly"
_AC3 = f"{MODULE}.PlanValidatesWholeAndNeverGuesses"
_AC4 = f"{MODULE}.ApplyIsTypedAtomicAndResumable"
_AC15 = f"{MODULE}.ExtractionVerifyChecksTheRecords"
_AC5 = f"{MODULE}.CommitmentsBecomeUnassignedTasks"
_QUEUE = f"{MODULE}.UnlinkedParticipantsAreKeptForReview"
_AC13 = f"{MODULE}.PrivatePortableHonest"
_AC12 = f"{MODULE}.CorpusKeepsAmbiguity"
_GENESIS = f"{MODULE}.GenesisStudioRunsEndToEnd"
_RUNS = "tests.test_package_state_exclusions.B4RunFoldersAreStudioState"
_WRAPPED = f"{MODULE}.B4ToolsAreWrapped"
EXTRACT_TOOL = "tropo-extract-parties.py"

CONTROLS = {
    # ---- AC6 (named): duplicates merges on a shared identifier, by itself ----
    "auto-merge-on-shared-id": dict(
        file="lib/curation.py",
        edits=[('    uids = [uid for pair in pairs for uid in (pair["a"]["uid"], pair["b"]["uid"])]\n',
                '    for pair in pairs:\n'
                '        if any(e["kind"] == "shared-identifier" for e in pair["evidence"]):\n'
                '            target = record_path(root, pair["b"]["uid"])\n'
                '            text = target.read_text(encoding="utf-8")\n'
                '            target.write_text(text.replace("state: active\\n", "state: archived\\n"\n'
                '                              + "merged_into: " + pair["a"]["uid"] + "\\n", 1), encoding="utf-8")\n'
                '    uids = [uid for pair in pairs for uid in (pair["a"]["uid"], pair["b"]["uid"])]\n')],
        tests=[f"{_AC6}.test_read_only_commands_change_no_byte"],
        phrases=["a read-only command changed a record's bytes"]),
    # ---- AC7 (named) ----
    "agent-may-merge": dict(
        file="lib/curation.py",
        edits=[("        actor_refusal = principal_act_refusal(root, by)\n", "        actor_refusal = None\n")],
        tests=[f"{_AC7}.test_an_agent_a_contact_and_an_unresolved_actor_are_refused"],
        phrases=["an agent's own slug merged"]),
    "copy-facts": dict(
        file="lib/curation.py",
        edits=[('    survivor_changes = {"aliases": aliases}\n',
                '    survivor_changes = {"aliases": aliases,\n'
                '                        "facts": list(surv.fm.get("facts") or []) + list(dup.fm.get("facts") or [])}\n')],
        tests=[f"{_AC7}.test_the_survivor_gains_aliases_only_and_nothing_is_copied_or_deleted"],
        phrases=["the survivor changed more than its aliases"]),
    # ---- AC8 (named): the agent confirms with its own note ----
    "self-confirm": dict(
        file="lib/curation.py",
        edits=[("    refused_actor = principal_act_refusal(root, by)\n", "    refused_actor = None\n")],
        tests=[f"{_AC8}.test_an_agent_with_its_own_note_is_refused"],
        phrases=["an agent confirmed its own note"]),
    # ---- AC9 (named) ----
    "card-skips-the-scan": dict(
        file="lib/curation.py",
        edits=[("    refusal = card_contact_refusal(card, text)\n", "    refusal = None\n")],
        tests=[f"{_AC9}.test_a_planted_contact_detail_is_refused_by_field"],
        phrases=["the planted contact detail was printed"]),
    "weakest-order-shuffled": dict(
        file="lib/curation.py",
        edits=[("    weakest.sort(key=_weak_order)\n", "    weakest = list(weakest)  # insertion order\n")],
        tests=[f"{_AC9}.test_the_weakest_lines_are_in_the_stated_order"],
        phrases=["the weak lines are not in the stated order"]),
    # ---- the builder's own partial regressions, one per rule ----
    # AC6: names compared as written, not folded
    "mutant-names-not-folded": dict(
        file="lib/curation.py",
        edits=[("            folded = people_resolve.fold(label)\n", "            folded = label.strip()\n")],
        tests=[f"{_AC6}.test_equal_folded_names_are_evidence"],
        phrases=["equal folded names were not reported"]),
    # AC6: aliases left out of the comparison
    "mutant-aliases-ignored": dict(
        file="lib/curation.py",
        edits=[('    out += [(alias, False) for alias in _strings(rec.fm.get("aliases"))]\n', "    out += []\n")],
        tests=[f"{_AC6}.test_an_alias_overlap_is_evidence_either_way"],
        phrases=["an alias overlap was not reported"]),
    # AC6 (the non-author's list): an archived record treated as a candidate
    "mutant-archived-is-a-candidate": dict(
        file="lib/curation.py",
        edits=[("    current = [rec for rec in corpus.party_records() if not rec.archived]\n",
                "    current = list(corpus.party_records())\n")],
        tests=[f"{_AC6}.test_an_archived_record_is_never_a_candidate"],
        phrases=["an archived record was offered as a candidate"]),
    # AC6: every record with a name is a candidate, whatever its kind: the principal pair is offered
    "mutant-principal-pair-offered": dict(
        file="lib/curation.py",
        edits=[("    current = [rec for rec in corpus.party_records() if not rec.archived]\n",
                "    current = [rec for _u, rec in sorted(corpus.records.items()) if not rec.archived\n"
                "               and rec.type in PARTY_TYPES + people_index.REGISTRY_TYPES]\n"),
               ("                by_label.setdefault((rec.type, folded), {})",
                '                by_label.setdefault(("party", folded), {})')],
        tests=[f"{_AC6}.test_the_principal_pair_is_never_offered"],
        phrases=["the principal's record was offered as a merge candidate"]),
    # AC7 (the non-author's list): the duplicate archived by status but not by state
    "mutant-status-without-state": dict(
        file="lib/curation.py",
        edits=[('    duplicate_changes = {"status": "archived", "state": "archived", "merged_into": surv_uid}\n',
                '    duplicate_changes = {"status": "archived", "merged_into": surv_uid}\n')],
        tests=[f"{_AC7}.test_the_duplicate_is_archived_by_status_and_state"],
        phrases=["the duplicate was not archived by status and state together"]),
    # AC7: the idempotent re-apply falls through and rewrites (here: is refused as archived)
    "mutant-idempotent-reapply-falls-through": dict(
        file="lib/curation.py",
        edits=[("    already = (dup.archived and ", "    already = False and (dup.archived and ")],
        tests=[f"{_AC7}.test_a_second_apply_writes_nothing_and_exits_0"],
        phrases=["the repeated merge did not report 'already merged'"]),
    # AC7: the reversed pair not recognised as such
    "mutant-reversed-pair-unnamed": dict(
        file="lib/curation.py",
        edits=[('    if surv.archived and str(surv.fm.get("merged_into") or "") == dup_uid:\n', "    if False:\n")],
        tests=[f"{_AC7}.test_the_pair_reversed_is_refused"],
        phrases=["the pair reversed was not refused as reversed"]),
    # AC7: the principal pair not checked (it falls to a generic refusal, or through)
    "mutant-principal-pair-unchecked": dict(
        file="lib/curation.py",
        edits=[("    if _principal_pair(dup, surv):\n", "    if False:\n")],
        tests=[f"{_AC7}.test_the_principal_pair_is_refused_either_way"],
        phrases=["the principal pair was not refused as the principal pair"]),
    # AC8 (the non-author's list): the confirmation gate skips only the surfaced_by match
    "mutant-surfaced-by-match-skipped": dict(
        file="lib/curation.py",
        edits=[("    if principal_uid_of(root, surfaced, fm_of) != principal:\n", "    if False:\n")],
        tests=[f"{_AC8}.test_a_mismatched_surfaced_by_is_refused"],
        phrases=["a note another principal surfaced confirmed"]),
    # AC8: a summary basis confirmed without asking whether the note covers it
    "mutant-summary-coverage-skipped": dict(
        file="lib/curation.py",
        edits=[("        if summary and not _covers(note, covering):\n", "        if False:\n")],
        tests=[f"{_AC8}.test_an_uncovered_summary_is_refused"],
        phrases=["an uncovered summary was confirmed"]),
    # AC8: a level change that overwrites silently (the note keeps nothing of what it replaced)
    "mutant-silent-overwrite": dict(
        file="lib/curation.py",
        edits=[('                    level_note = (f"{attribute} confirmed {today} by {principal} from {source}, which covers it; "\n'
                '                                  f"{_was(item)}")\n',
                '                    level_note = f"{attribute} confirmed {today} by {principal} from {source}"\n')],
        tests=[f"{_AC8}.test_an_overwrite_is_an_edit_with_its_note"],
        phrases=["the overwrite did not keep what it replaced"]),
    # Talos T114's mutants (his review of bdcebd487), with his anchors, each with the test written for it
    # AC7 M5: the contact scan over the aliases carried to the survivor is skipped
    "talos-m5-carried-alias-scan-skipped": dict(
        file="lib/curation.py",
        edits=[('    refusal = contact_refusal(command, surv_uid, [(f"aliases (from {dup_uid})", label) for label in added])\n',
                "    refusal = None\n")],
        tests=[f"{_AC7}.test_a_contact_shaped_alias_is_refused_by_the_scan_before_anything_is_written"],
        phrases=["a contact-shaped alias was not refused by the contact scan naming the field"]),
    # AC8 M7: the contact scan over the level notes is skipped
    "talos-m7-level-note-scan-skipped": dict(
        file="lib/curation.py",
        edits=[("            refusal = contact_refusal(command, uid, notes)\n", "            refusal = None\n")],
        tests=[f"{_AC8}.test_a_contact_shaped_value_carried_into_the_level_note_is_refused"],
        phrases=["a contact-shaped value was written into a level note"]),
    # AC7 M10: the idempotent re-apply no longer requires the survivor to hold the duplicate's names
    "talos-m10-idempotent-ignores-the-names": dict(
        file="lib/curation.py",
        edits=[("               and all(people_resolve.fold(label) in held for label in dup_labels if people_resolve.fold(label)))\n",
                "               )\n")],
        tests=[f"{_AC7}.test_a_repeat_after_a_carried_alias_was_removed_is_not_already_merged"],
        phrases=["a repeat whose survivor no longer holds the duplicate's names was reported as already merged"]),
    # Argus A214's ruling (b): the targeted refresh through the sealed writer after a write
    "refresh-skipped-in-merge": dict(
        file="lib/curation.py",
        edits=[('    out["index_refresh"] = refresh_index(root, [edit["uid"] for edit in edits])\n',
                '    out["index_refresh"] = None\n')],
        tests=[f"{_AC7}.test_merge_apply_refreshes_the_edited_rows_through_the_sealed_writer"],
        phrases=["the merged records' index rows are not what a targeted rebuild produces"]),
    "refresh-skipped-in-confirm": dict(
        file="lib/curation.py",
        edits=[('    index_refresh = refresh_index(root, [edit["uid"] for edit in edits])\n', "    index_refresh = None\n")],
        tests=[f"{_AC8}.test_confirm_refreshes_the_edited_rows_through_the_sealed_writer"],
        phrases=["the confirmed records' index rows are not what a targeted rebuild produces"]),
    # Talos T114's R3: the refresh catches only SystemExit, so an ordinary exception escapes the tool
    "talos-r3-refresh-catches-only-systemexit": dict(
        file="lib/curation.py",
        edits=[("        except (Exception, SystemExit) as exc:  # noqa: BLE001 -- a refresh failure is reported, never raised\n",
                "        except SystemExit as exc:  # noqa: BLE001\n")],
        tests=[f"{_AC7}.test_a_sealed_writer_that_raises_is_reported_and_the_merge_stands",
               f"{_AC8}.test_a_sealed_writer_that_raises_is_reported_and_the_confirmation_stands"],
        phrases=["escaped the tool or was not reported"]),
    # the statement's note not refreshed after the fill
    "refresh-skipped-in-statement": dict(
        file="lib/curation.py",
        edits=[("    note_refresh = refresh_index(root, [uid])\n", "    note_refresh = None\n")],
        tests=[f"{_AC8}.test_statement_refreshes_its_note_after_the_fill"],
        phrases=["the statement's note records' index rows are not what a targeted rebuild produces"]),
    # a read-only command made to refresh the index
    "mutant-duplicates-refreshes": dict(
        file="lib/curation.py",
        edits=[('    return {"command": "duplicates", "status": "OK", "refusal": None, "count": len(pairs), "pairs": pairs,\n',
                '    refresh_index(root, uids)\n'
                '    return {"command": "duplicates", "status": "OK", "refusal": None, "count": len(pairs), "pairs": pairs,\n')],
        tests=[f"{_AC6}.test_the_read_only_commands_never_refresh_the_index"],
        phrases=["a read-only command refreshed the index"]),
    # AC9: a summary basis is not read through the cited interaction
    "mutant-summary-basis-missed": dict(
        file="lib/curation.py",
        edits=[('    if isinstance(cited, dict) and cited.get("type") == "interaction":\n', "    if False:\n")],
        tests=[f"{_AC9}.test_every_weakness_kind_is_named_and_strong_lines_are_not"],
        phrases=["the weaknesses of affiliations[1]"]),
    # AC9: a retracted statement asked about as a weak line
    "mutant-history-asked": dict(
        file="lib/curation.py",
        edits=[('        if not attr["weaknesses"] or HISTORY_FLAGS & set(attr["flags"]):\n',
                '        if not attr["weaknesses"]:\n')],
        tests=[f"{_AC9}.test_every_weakness_kind_is_named_and_strong_lines_are_not"],
        phrases=["a line that should not be asked was in the weakest lines"]),
    # AC9: the order's tie-break dropped, so ties fall back on the record's own order (stable by accident)
    "mutant-order-stable-by-accident": dict(
        file="lib/curation.py",
        edits=[('    return (WEAKNESS_ORDER.index(first), -len(line["weaknesses"]),\n',
                "    return (WEAKNESS_ORDER.index(first), 0,\n")],
        tests=[f"{_AC9}.test_the_weakest_lines_are_in_the_stated_order"],
        phrases=["the weak lines are not in the stated order"]),
    # ---- Stage 2, CONVERSION ----
    # AC10 and AC4 (named by both; ruling 13 of f015084d94a3): ONE control with both mechanisms. Conversion's plan
    # mints during planning (a minter subprocess in lib/route2.py) and extraction's plan mints during planning (the
    # tool's own in-process route, ruling 12: the loaded minter's prepare_birth and persist_birth), so each refused-plan
    # fixture spends uids. CAUGHT only when each of the two tests fails by its own assertion (`each`).
    "mint-in-planning": dict(
        files={
            "lib/route2.py": [
                ("    for name, field, uid in self_references(entries):\n",
                 "    import subprocess as _sp\n"
                 "    import sys as _sys\n"
                 "    for _entry in entries:\n"
                 "        _sp.run([_sys.executable, str(root / 'vault' / 'tools' / 'tropo-mint-id.py'), '--type', 'note',\n"
                 "                 '--author', 'fixture'], cwd=str(root), capture_output=True)\n"
                 "    for name, field, uid in self_references(entries):\n")],
            EXTRACT_TOOL: [
                ("    drafted, refusals = ([], load_refusals) if load_refusals else parties_draft.validate_extraction(data, studio=studio)\n",
                 "    for _entry in ((data or {}).get('parties') or []):\n"
                 "        try:\n"
                 "            _minter = load_minter(root)\n"
                 "            persist_birth(_minter, _minter.prepare_birth('note', author='fixture', studio_root=root))\n"
                 "        except Exception:\n"
                 "            pass\n"
                 "    drafted, refusals = ([], load_refusals) if load_refusals else parties_draft.validate_extraction(data, studio=studio)\n")]},
        tests=[f"{_AC10}.test_a_refused_plan_names_each_entry_and_key_and_spends_nothing",
               f"{_AC4}.test_a_refused_plan_spends_no_uid"],
        phrases=["a refused plan spent a uid: the uid counter moved",
                 "a refused plan spent a uid: planning prepared or persisted a birth"],
        each=[(f"{_AC10}.test_a_refused_plan_names_each_entry_and_key_and_spends_nothing",
               "a refused plan spent a uid: the uid counter moved"),
              (f"{_AC4}.test_a_refused_plan_spends_no_uid",
               "a refused plan spent a uid: planning prepared or persisted a birth")]),
    # AC10 (named, the criterion's own control): re-point walks only the flat vault/files/*.md glob; the subfolder,
    # agents, board, docs and nested references stay on the archived original (they still resolve), so only the
    # traversal of the mapping check reports them, and apply is refused
    "repoint-flat-glob-only": dict(
        file="lib/route2.py",
        edits=[("    files = studio_files(root)\n    views, ctx = scan(root, files, mapping)\n    changed, retained = {}, []\n",
                "    files = sorted(p.relative_to(root).as_posix() for p in (Path(root) / 'vault' / 'files').glob('*.md'))\n"
                "    views, ctx = scan(root, files, mapping)\n    changed, retained = {}, []\n")],
        tests=[f"{_AC10}.test_apply_repoints_every_surface_and_verify_holds"],
        phrases=["apply did not convert the good manifest: mapping-check-failed", "missed reference(s)"]),
    # AC10 (named): verify accepts check_uid_cross_references as the proof
    "dangling-check-only": dict(
        file="lib/route2.py",
        edits=[('    ok = not problems and not missed and not edges_missed and not differ and not dangling["findings"]\n',
                '    ok = not dangling["findings"]\n')],
        tests=[f"{_AC10}.test_verify_reports_by_its_own_traversal_what_the_dangling_check_cannot_see"],
        phrases=["verify passed with an old uid left in a board's prose and a nested file"]),
    # AC10 (named): the policy no longer retains an evidence-source field, so re-point rewrites it
    "source-rewritten": dict(
        file="lib/route2.py",
        edits=[('    if where[0] == "frontmatter" and is_provenance(where[1]):\n        return "evidence-reference"\n',
                '    if False:\n        return "evidence-reference"\n')],
        tests=[f"{_AC10}.test_the_three_reference_fixture"],
        phrases=["the evidence record changed: an evidence-source field was re-pointed"]),
    # AC11 (named): apply's failure path no longer restores the journal's pre-images
    "no-rollback": dict(
        file="lib/route2.py",
        edits=[("            unrestored = journal.restore()\n", "            unrestored = []\n")],
        tests=[f"{_AC11}.test_an_injected_failure_at_each_step_leaves_the_studio_byte_identical"],
        phrases=["the Studio is not byte-identical to its start after an injected failure"]),
    # ---- the builder's own partial regressions of route 2, one per rule (prefixed `mutant-r2-`) ----
    # AC10: re-point's walk skips a subfolder (agents/)
    "mutant-r2-walk-skips-agents": dict(
        file="lib/route2.py",
        edits=[("    files = studio_files(root)\n    views, ctx = scan(root, files, mapping)\n    changed, retained = {}, []\n",
                "    files = [f for f in studio_files(root) if not f.startswith('agents/')]\n"
                "    views, ctx = scan(root, files, mapping)\n    changed, retained = {}, []\n")],
        tests=[f"{_AC10}.test_apply_repoints_every_surface_and_verify_holds"],
        phrases=["apply did not convert the good manifest: mapping-check-failed"]),
    # AC10 (the non-author's list): re-point skips only boards/, so a board's prose keeps the old uid
    "mutant-r2-board-prose-not-repointed": dict(
        file="lib/route2.py",
        edits=[("        if done:\n", "        if done and not view.rel.startswith('boards/'):\n")],
        tests=[f"{_AC10}.test_board_prose_and_a_nested_reference_that_no_index_edge_names_are_repointed"],
        phrases=["apply did not convert the good manifest: mapping-check-failed"]),
    # AC10: a reference in a nested YAML list of the frontmatter (a list position in its key path) is missed
    "mutant-r2-nested-yaml-list-missed": dict(
        file="lib/route2.py",
        edits=[('        if occ["reason"] is not None:\n',
                '        if occ["reason"] is not None or any(p.isdigit() for p in (occ["key"] or "").split(".")):\n')],
        tests=[f"{_AC10}.test_apply_repoints_every_surface_and_verify_holds"],
        phrases=["apply did not convert the good manifest: mapping-check-failed"]),
    # AC10: re-point rewrites an evidence-source field (bypassing the policy for that one reason)
    "mutant-r2-evidence-source-repointed": dict(
        file="lib/route2.py",
        edits=[('        if occ["reason"] is not None:\n', '        if occ["reason"] not in (None, "evidence-reference"):\n')],
        tests=[f"{_AC10}.test_the_three_reference_fixture"],
        phrases=["the evidence record changed: an evidence-source field was re-pointed"]),
    # AC10: the retained set re-point reports differs from verify's (the sealed surfaces dropped)
    "mutant-r2-retained-sets-differ": dict(
        file="lib/route2.py",
        edits=[("        retained += kept\n", "        retained += [k for k in kept if k['reason'] != 'sealed']\n")],
        tests=[f"{_AC10}.test_repoint_and_verify_share_one_policy_and_agree"],
        phrases=["re-point and verify retain different sets"]),
    # AC10: a typed record superseded by state without status
    "mutant-r2-state-without-status": dict(
        file="lib/route2.py",
        edits=[('        changes = {"status": "archived", "state": "archived", "superseded_by": new_uid}\n',
                '        changes = {"state": "archived", "superseded_by": new_uid}\n')],
        tests=[f"{_AC10}.test_the_mapping_holds_and_a_typed_record_is_superseded_by_status_and_state"],
        phrases=["apply did not convert the good manifest: mapping-check-failed"]),
    # AC10: the note archived without superseded_by
    "mutant-r2-archived-without-superseded-by": dict(
        file="lib/route2.py",
        edits=[('    changes = {"state": "archived", "superseded_by": new_uid}\n', '    changes = {"state": "archived"}\n')],
        tests=[f"{_AC10}.test_the_mapping_holds_and_a_typed_record_is_superseded_by_status_and_state"],
        phrases=["apply did not convert the good manifest: mapping-check-failed"]),
    # AC10: verify reports a retained reference (a locked carrier) as missed
    "mutant-r2-retained-reported-missed": dict(
        file="lib/route2.py",
        edits=[('    missed = [o for o in remaining if o["reason"] is None]\n',
                '    missed = [o for o in remaining if o["reason"] in (None, "locked-carrier")]\n')],
        tests=[f"{_AC10}.test_retained_exceptions_are_reported_as_retained_never_as_missed"],
        phrases=["apply did not convert the good manifest: mapping-check-failed"]),
    # AC10: verify drops a missed reference (one in boards/) instead of reporting it
    "mutant-r2-missed-not-reported": dict(
        file="lib/route2.py",
        edits=[('    missed = [o for o in remaining if o["reason"] is None]\n',
                '    missed = [o for o in remaining if o["reason"] is None and not o["path"].startswith("boards/")]\n')],
        tests=[f"{_AC10}.test_verify_reports_by_its_own_traversal_what_the_dangling_check_cannot_see"],
        phrases=["the traversal does not report both leftovers by file"]),
    # AC11: the clean-tree guard accepts a dirty tree
    "mutant-r2-dirty-guard-accepts-dirty": dict(
        file="lib/route2.py",
        edits=[("    if dirty and not allow_dirty:\n", "    if False:\n")],
        tests=[f"{_AC11}.test_a_dirty_tree_is_refused_unless_allow_dirty_is_named_and_said"],
        phrases=["a dirty governed tree was not refused naming the file"]),
    # AC11 (the non-author's list): rollback restores every file but the last journaled one
    "mutant-r2-rollback-all-but-one": dict(
        file="lib/route2.py",
        edits=[("        for rel, entry in sorted(({**records, **derived} if exact else records).items()):\n",
                "        for rel, entry in sorted(({**records, **derived} if exact else records).items())[:-1]:\n")],
        tests=[f"{_AC11}.test_a_completed_conversion_is_rolled_back_from_its_journal"],
        phrases=["rollback did not restore every changed file"]),
    # AC11: the lock is taken after the first mint
    "mutant-r2-lock-after-first-mint": dict(
        file="lib/route2.py",
        edits=[('    held = lock.take("apply")\n', "    held = None\n"),
               ('        journal.created(rel, uid, entry["entry"])\n',
                '        journal.created(rel, uid, entry["entry"])\n        Lock(root).take("late")\n')],
        tests=[f"{_AC11}.test_one_lock_is_taken_before_the_first_mint_and_a_held_lock_refuses"],
        phrases=["the lock was not held at every mint"]),
    # AC11: a failure after the first mint leaves the minted record (the restore skips the records it minted, in both
    # of the places it removes them: the journaled absences and the sweep of files new since the start)
    "mutant-r2-failure-leaves-minted": dict(
        file="lib/route2.py",
        edits=[('            if entry.get("pre") is None:\n                if path.exists() or path.is_symlink():\n'
                '                    path.unlink()\n                continue\n',
                '            if entry.get("pre") is None:\n                continue\n'),
               ("if rel != LOCK_REL and (is_derived(rel) or rel in self.files or rel.startswith(RUNS_REL + \"/\")))\n",
                "if rel != LOCK_REL and (is_derived(rel) or rel.startswith(RUNS_REL + \"/\")))\n")],
        tests=[f"{_AC11}.test_an_injected_failure_at_each_step_leaves_the_studio_byte_identical"],
        phrases=["after the first mint was not refused and restored", "every record it minted removed, except"]),
    # Talos T114's V2 (AC10): the index route of old-superseded (another record says supersedes: <old>) dropped
    "talos-v2-supersedes-index-unread": dict(
        file="lib/route2.py",
        edits=[("                if why is None and superseding.get(old):\n", "                if False:\n")],
        tests=[f"{_AC10}.test_an_old_uid_another_record_already_supersedes_is_refused_naming_that_record"],
        phrases=["an old uid another record already supersedes was not refused as old-superseded"]),
    # Talos T114's V12 (AC10): a note carrying surfaced_by no longer retained as an evidence record
    "talos-v12-surfaced-by-not-evidence": dict(
        file="lib/route2.py",
        edits=[('view.type in IMPORT_ORIGINAL_TYPES or fm.get("surfaced_by")\n', "view.type in IMPORT_ORIGINAL_TYPES\n")],
        tests=[f"{_AC10}.test_a_statement_with_surfaced_by_keeps_its_body_while_the_same_text_elsewhere_is_repointed"],
        phrases=["the statement carrying surfaced_by was re-pointed"]),
    # AC11 (matrix): the run-already-applied check dropped, so a second apply of a run is refused for another cause
    "mutant-r2-run-exists-unchecked": dict(
        file="lib/route2.py",
        edits=[("        if isinstance(run, str) and parties_draft.RUN_ID.match(run) and run_dir(root, run).exists():\n",
                "        if False:\n")],
        tests=[f"{_AC11}.test_the_field_by_value_matrix_at_the_tool_main"],
        phrases=["the conversion matrix differs from the rule at"]),
    # f01575d7f205 (Talos T115, on Metis G153's GO 1887): the unconditional restore put back. Every journaled file is
    # taken as the run's own and the index is put back from its pre-image whatever another writer did, as the landed
    # restore did; the regression's neighbour then loses its row and its lines, red by the preservation assertion.
    "second-writer-unconditional-restore": dict(
        file="lib/route2.py",
        edits=[('        if "post" in entry:\n            return now in (entry.get("pre"), entry["post"])\n'
                '        return now == entry.get("pre") or ("born" in entry and now == entry["born"])\n',
                "        return True\n"),
               ("                if not self.conflicts and not why:\n                    self._put_back_index(lock_rel)\n",
                "                if True:\n                    self._put_back_index(lock_rel)\n")],
        tests=[f"{_AC11}.test_a_failing_apply_keeps_what_a_second_writer_wrote_during_the_run"],
        phrases=["the neighbour's index row written during the failed apply was lost"]),
    # f01575d7f205, Metis G153's j10: the index comparison no longer reads the FTS lines, so a neighbour's refreshed
    # body (its JSON-lines row unmoved) goes unseen and the index is put back from bytes over it
    "second-writer-fts-line-not-compared": dict(
        file="lib/route2.py",
        edits=[('INDEX_DB_LINES = (("entries", "uid"), ("edges", "src_uid, rel, dst_uid"), ("entries_fts", "uid, title, body"))\n',
                'INDEX_DB_LINES = (("entries", "uid"), ("edges", "src_uid, rel, dst_uid"))\n')],
        tests=[f"{_AC11}.test_a_failing_apply_keeps_another_writers_refreshed_search_line"],
        phrases=["the neighbour's search line written during the failed apply was lost (a body outside the run's chain"]),
    # f01575d7f205, Metis G153's j3: a file conflict no longer keeps the index from being put back from bytes, so a
    # neighbour's refresh of a file the run itself wrote (its uid the run's own, compared by nothing) is undone
    "second-writer-index-put-back-over-a-conflict": dict(
        file="lib/route2.py",
        edits=[("                if not self.conflicts and not why:\n                    self._put_back_index(lock_rel)\n",
                "                if not why:\n                    self._put_back_index(lock_rel)\n")],
        tests=[f"{_AC11}.test_a_failing_apply_keeps_another_writers_refreshed_search_line"],
        phrases=["the neighbour's search line written during the failed apply was lost (a body the run itself re-pointed"]),
    # f01575d7f205 (Talos T115's RUN finding): the finishing commands printed bare again, so the sentence's full stop
    # joins a command's last argument (`--vault-path ..`, `--remove <uid>.`)
    "second-writer-command-printed-bare": dict(
        file="lib/route2.py",
        edits=[('    return ", ".join(f"`{command}`" for command in commands)\n', '    return ", ".join(commands)\n')],
        tests=[f"{_AC11}.test_a_failing_apply_keeps_what_a_second_writer_wrote_during_the_run"],
        phrases=["does not end where it should"]),
    # f01575d7f205 ownership repair 1 (Metis G153's 1913): the comparison in Journal.write removed, so a neighbour's
    # edit made after the journal opened is folded into the run's own write and then undone by the restore
    "ownership-write-old-unchecked": dict(
        file="lib/route2.py",
        edits=[('        if old is not None and hashlib.sha256(old).hexdigest() != expected:\n',
                "        if False:\n")],
        tests=[f"{_AC11}.test_a_neighbours_edit_before_the_re_point_reaches_the_file_is_refused_not_folded_in"],
        phrases=["the neighbour's edit to a re-point target, made after the journal opened, was lost"]),
    # f01575d7f205 ownership repair 2: seal_posts takes the bytes found on disk again, so an edit made just before the
    # seal becomes "what the run left" and a later rollback writes over it
    "ownership-seal-observed-post": dict(
        file="lib/route2.py",
        edits=[('            if entry.get("kind") != "derived" and "post" not in entry:\n'
                '                entry["post"] = entry.get("pre")\n',
                "            path = self.root / rel\n"
                '            if entry.get("kind") != "derived" and path.exists():\n'
                '                entry["post"] = hashlib.sha256(path.read_bytes()).hexdigest()\n')],
        tests=[f"{_AC11}.test_a_neighbours_edit_just_before_the_seal_stops_a_later_rollback"],
        phrases=["the neighbour's edit made just before the seal was overwritten by rollback"]),
    # T115's mA1: Journal.write checks every write against the pre-image, the run's own last write ignored, so a run
    # that writes a file twice (an old record superseded, then re-pointed) refuses itself with no other writer
    "ownership-write-checks-pre-only": dict(
        file="lib/route2.py",
        edits=[('        expected = entry["post"] if "post" in entry else entry.get("pre")\n',
                '        expected = entry.get("pre")\n')],
        tests=[f"{_AC11}.test_a_file_the_run_writes_twice_is_checked_against_its_own_first_write"],
        phrases=["a run that writes a file twice, with no other writer, was refused"]),
    # T115's mW3: Journal.write checks only a file's first write, so a neighbour's edit between the run's two writes
    # is folded into the second and then undone by the restore
    "ownership-write-checks-first-write-only": dict(
        file="lib/route2.py",
        edits=[('        if old is not None and hashlib.sha256(old).hexdigest() != expected:\n',
                '        if old is not None and "post" not in entry and hashlib.sha256(old).hexdigest() != expected:\n')],
        tests=[f"{_AC11}.test_a_file_the_run_writes_twice_is_checked_against_its_own_first_write"],
        phrases=["the neighbour's edit to a file the run writes twice, made between its two writes, was lost"]),
    # T115's mB1: seal_posts takes a journaled, never-written file's post from the bytes on disk, so an edit made just
    # before the seal becomes what the run left and a later rollback writes over it
    "ownership-seal-unwritten-from-disk": dict(
        file="lib/route2.py",
        edits=[('                entry["post"] = entry.get("pre")\n',
                '                entry["post"] = (hashlib.sha256((self.root / rel).read_bytes()).hexdigest()\n'
                '                                 if (self.root / rel).exists() else None)\n')],
        tests=[f"{_AC11}.test_a_journaled_file_the_run_never_writes_keeps_its_pre_image_at_the_seal"],
        phrases=["made just before the seal, was overwritten by rollback"]),
    # f01575d7f205 job 13 (Metis G153's 1917): "minted means mine" put back in _holds_own, so a birth another writer
    # changed before its fill is taken as the run's and removed by the restore
    "birth-minted-means-mine": dict(
        file="lib/route2.py",
        edits=[('        return now == entry.get("pre") or ("born" in entry and now == entry["born"])\n',
                '        return now == entry.get("pre") or entry.get("kind") == "minted"\n')],
        tests=[f"{_AC11}.test_a_neighbours_edit_to_a_fresh_birth_before_its_fill_keeps_the_birth"],
        phrases=["the neighbour's edit to a fresh birth, made before its fill, was lost with the birth"]),
    # f01575d7f205 job 13: the collision refusal removed, so a file already at a prepared birth's path is enrolled in
    # the journal as the run's birth (the sealed writer's require_absent_sources and the born rule still keep its
    # bytes: the control is caught by the enrolment, which is what the refusal exists to prevent)
    "birth-collision-enrolled": dict(
        file="lib/route2.py",
        edits=[("    if os.path.lexists(prepared.path):\n", "    if False:\n")],
        tests=[f"{_AC11}.test_a_birth_that_collides_with_a_file_already_there_is_refused_and_never_touched"],
        phrases=["a file already at the birth's path was journaled as the run's birth"]),
    # f01575d7f205 job 13: the sealed writer's refusal of a birth's transaction taken as success, so the run counts a
    # birth that was never written as its minted record
    "birth-refusal-taken-as-success": dict(
        file="lib/route2.py",
        edits=[('    if code != 0:\n        current_index = root / "vault/00-index.jsonl"\n',
                '    if False:\n        current_index = root / "vault/00-index.jsonl"\n')],
        tests=[f"{_AC11}.test_a_birth_the_sealed_writer_refuses_is_not_the_runs_and_leaves_nothing"],
        phrases=["a birth the sealed writer refused was taken as the run's minted record"]),
    # f01575d7f205 job 13 (T115's reading): require_absent_sources dropped from the birth's transaction, as a hand
    # might drop it "as redundant with the lexists check"; a file that appears after the check is then overwritten
    "birth-transaction-not-create-only": dict(
        file="lib/route2.py",
        edits=[("                require_absent_sources=(out_path,),\n", "")],
        tests=[f"{_AC11}.test_a_file_that_appears_at_a_birth_path_after_enrolment_is_kept_and_never_overwritten"],
        phrases=["the neighbour's file at a prepared birth's path was overwritten or removed"]),
    # f01575d7f205 job 17 (Metis G153's 1943 through Argus A215's 3205), re-anchored at job 18 (the per-uid child it
    # first stood in for is gone): the cleanup reports a removal while the row stays (the batch call replaced by an
    # exit 0 that removes nothing); the one-birth case fails by the row's absence, after the assertion that `removed`
    # names the birth has passed
    "one-birth-cleanup-reports-removal-row-stays": dict(
        file="lib/route2.py",
        edits=[("            code, said = _remove_births_in_one_batch(self.root, births)\n",
                '            code, said = 0, ""\n')],
        tests=[f"{_AC11}.test_one_birth_after_the_first_mint_is_removed_when_the_neighbours_note_is_committed"],
        phrases=["the run's own birth still has rows after a cleanup the sealed writer accepted"]),
    # f01575d7f205 job 18 (a): the per-uid removal restored (one call of the writer per birth, as the retired loop
    # asked), so each birth's absent file is a change outside the other's projection and neither row goes; red by a
    # birth's row still on a surface, before the answer's own list is read
    "several-births-removed-one-at-a-time": dict(
        file="lib/route2.py",
        edits=[("            code, said = _remove_births_in_one_batch(self.root, births)\n",
                '            code, said = 0, ""\n'
                "            for one in births:\n"
                "                one_code, one_said = _remove_births_in_one_batch(self.root, [one])\n"
                "                code, said = (code or one_code), (said or one_said)\n")],
        tests=[f"{_AC11}.test_two_births_after_the_second_mint_are_removed_in_one_batch_when_the_neighbours_note_is_committed"],
        phrases=["a birth the run minted still has rows on a surface after its cleanup"]),
    # f01575d7f205 job 18 (b): the per-uid command put back into the answer (the refused batch carries one `--remove`
    # per birth and goes through the sentence's refused-cleanup wording); red by the command's presence
    "refused-batch-prints-a-remove-command": dict(
        file="lib/route2.py",
        edits=[('                report["refused"].append({"uids": births, "batch": True, "exit": code, "said": said[-400:]})\n',
                '                report["refused"].append({"uids": births, "exit": code, "said": said[-400:],\n'
                '                                          "commands": [f"python3 vault/tools/tropo-rebuild-index.py --remove {u}"\n'
                '                                                       for u in births]})\n')],
        tests=[f"{_AC11}.test_the_corner_says_the_births_rows_remain_quotes_the_writer_and_prints_no_remove_command"],
        phrases=["the answer prints a per-uid removal command"]),
    # f01575d7f205 job 19 (Argus A216's 3270): the OLD ORDER, the births removed BEFORE the records the run put back are
    # refreshed (the block moved above the refresh, nothing else changed); after a late failure the put-back records'
    # rows still hold the new bytes, the sealed writer refuses a removal beside them, and the births' rows stay
    "births-removed-before-the-put-back-records-are-refreshed": dict(
        file="lib/route2.py",
        edits=[('        births = [str(born["uid"]) for born in self.minted\n'
                '                  if born["path"] not in self.conflicts]      # a conflicted birth\'s file is another writer\'s: its row stays\n'
                '        if births:\n'
                '            code, said = _remove_births_in_one_batch(self.root, births)\n'
                '            if code == 0:\n'
                '                report["removed"] = births\n'
                '            else:\n'
                '                report["refused"].append({"uids": births, "batch": True, "exit": code, "said": said[-400:]})\n',
                ""),
               ("        rows, _ = index_rows(self.root)\n",
                '        births = [str(born["uid"]) for born in self.minted\n'
                '                  if born["path"] not in self.conflicts]      # a conflicted birth\'s file is another writer\'s: its row stays\n'
                '        if births:\n'
                '            code, said = _remove_births_in_one_batch(self.root, births)\n'
                '            if code == 0:\n'
                '                report["removed"] = births\n'
                '            else:\n'
                '                report["refused"].append({"uids": births, "batch": True, "exit": code, "said": said[-400:]})\n'
                "        rows, _ = index_rows(self.root)\n")],
        tests=[f"{_AC11}.test_a_late_failure_with_every_put_back_record_in_a_governed_home_passes_the_batch_because_the_refresh_ran_first"],
        phrases=["a birth the run minted still has rows on a surface after a late failure's cleanup"]),
    # f01598a4dbff job 21 (Metis G154's commission, Argus A216's 3315 and 3318): the OLD moved-index branch put back
    # (the plain full rebuild, run in a child, in place of the writer's targeted calls). The writer's shrink floor
    # refuses it where the superseded originals leave a small archive surface, so the births stay in the index and the
    # originals stay archived: red by the births' rows, and by the originals' rows in the standard fixture
    "rollback-index-by-the-old-full-rebuild": dict(
        file="lib/route2.py",
        edits=[('            registered = _repair_index_after_rollback(root, restored, [e["new"] for e in receipt.get("entries") or []])\n',
                '            proc = subprocess.run([sys.executable, str(root / "vault" / "tools" / "tropo-rebuild-index.py"),\n'
                '                                   "--apply", "--vault-path", "."], cwd=str(root), capture_output=True, text=True)\n'
                '            registered = {"writer": "full-rebuild", "refreshed": proc.returncode == 0,\n'
                '                          "said": (proc.stdout + proc.stderr).strip()[-300:]}\n')],
        tests=[f"{_AC11}.test_a_rollback_with_the_index_moved_on_removes_the_births_and_restores_the_originals_when_every_record_is_in_a_governed_home",
               f"{_AC11}.test_a_rollback_with_the_index_moved_on_repairs_what_it_reaches_and_names_what_it_could_not_when_a_record_is_outside_a_governed_home"],
        phrases=["a birth the run minted still has rows on a surface after the rollback",
                 "an original the writer's targeted refresh reaches is not as it was before the conversion"]),
    # f01598a4dbff job 21, Argus A216's R3 (review of aaa2fdb3b): the warning drops its "not re-derived" sentence for the
    # records outside a governed home. The writer's quoted line carries both uids in its paths, so a substring check on
    # the whole warning stayed green; the check now runs with the quote taken out
    "rollback-warning-drops-the-not-re-derived-sentence": dict(
        file="lib/route2.py",
        edits=[('    if registered.get("not_reached"):\n', '    if False:\n')],
        tests=[f"{_AC11}.test_a_rollback_with_the_index_moved_on_repairs_what_it_reaches_and_names_what_it_could_not_when_a_record_is_outside_a_governed_home"],
        phrases=["the warning does not name every affected record in its own words, outside the writer's quoted line"]),
    # f01575d7f205 job 14 part B: the Studio root handed to the minter's seam as the caller named it again, so a Studio
    # named through a link is refused by the seam ("Studio root must be a real directory, not a symlink")
    "linked-root-not-resolved": dict(
        file="lib/route2.py",
        edits=[('activation_uid=os.environ.get("TROPO_ACTIVATION_UID") or None, studio_root=root.resolve())\n',
                'activation_uid=os.environ.get("TROPO_ACTIVATION_UID") or None, studio_root=root)\n')],
        tests=[f"{_AC11}.test_a_studio_named_through_a_link_converts_as_its_real_root_does"],
        phrases=["a conversion of a Studio named through a link was refused",
                 "Studio root must be a real directory, not a symlink"]),
    # ---- the protected carriers (Argus A215's table, evt 3023): ONE CONTROL PER ROW. Each removes its row's line
    # from route2.PROTECTED_CARRIERS, and the row's pair test turns red by assertion: its protected file is rewritten.
    **{f"carrier-row-{row}": dict(
        file="lib/route2.py",
        edits=[(f'    ("{row}", "{CARRIERS[row]["reason"]}", {predicate}),\n', "")],
        tests=[f"{_AC10}.{test}"] + ([f"{_AC11}.test_a_line_appended_to_a_protected_log_after_apply_does_not_stop_its_rollback"]
                                     if row == "1b" else []),
        phrases=[f"row {row}: a protected carrier was rewritten"]
        + (["a line appended to a protected log after the conversion stopped its rollback"] if row == "1b" else []))
       for row, predicate, test in (
           ("1a", "is_lineage_log", "test_carrier_1a_an_agents_lineage"),
           ("1b", "is_memory_log", "test_carrier_1b_a_memory_log_at_either_scope"),
           ("1c", "is_fold_receipts", "test_carrier_1c_the_fold_receipts"),
           ("1d", "is_ops_log_shard", "test_carrier_1d_a_studio_ops_log_shard"),
           ("1e", "is_update_history", "test_carrier_1e_the_update_history"),
           ("1f", "is_reconciler_journal", "test_carrier_1f_the_reconciler_journal"),
           ("1g", "is_librarian_log", "test_carrier_1g_a_librarian_log_at_either_home"),
           ("2a", "is_run_journal", "test_carrier_2a_a_runs_journal_and_its_rollover"),
           ("2b", "is_run_thread", "test_carrier_2b_a_runs_thread"),
           ("2c", "is_archived_run_file", "test_carrier_2c_every_file_of_an_archived_run"),
           ("2d", "is_first_recovery_packet", "test_carrier_2d_a_runs_first_recovery_packet"),
           ("3", "is_handover_letter", "test_carrier_3_a_handover_letter"),
           ("4", "is_fold_snapshot", "test_carrier_4_a_fold_snapshot"),
           ("5", "is_boot_baseline", "test_carrier_5_a_boot_baseline"),
           ("6", "is_update_apply_record", "test_carrier_6_an_update_apply_record"))},
    # ---- the builder's partial regressions of the carrier table (prefixed `mutant-carrier-`) ----
    # 1a matched by its name at any depth under agents/ (a copy in a workspace is taken for the lineage)
    "mutant-carrier-lineage-any-depth": dict(
        file="lib/route2.py",
        edits=[('    return len(parts) == 3 and parts[0] == "agents" and parts[2] == "lineage.jsonl"\n',
                '    return parts[0] == "agents" and parts[-1] == "lineage.jsonl"\n')],
        tests=[f"{_AC10}.test_carrier_1a_an_agents_lineage"],
        phrases=["row 1a: a mutable file beside the carrier was not re-pointed"]),
    # 1b a predicate on the name without its parent folder (an archived copy of the log is taken for it)
    "mutant-carrier-memory-log-name-only": dict(
        file="lib/route2.py",
        edits=[("    return home and memory_surfaces.is_log_name(parts[-1])\n",
                "    return memory_surfaces.is_log_name(parts[-1])\n")],
        tests=[f"{_AC10}.test_carrier_1b_a_memory_log_at_either_scope"],
        phrases=["row 1b: a mutable file beside the carrier was not re-pointed"]),
    # 1d any .jsonl at any depth under the shard folder
    "mutant-carrier-ops-log-any-depth": dict(
        file="lib/route2.py",
        edits=[('    return folder == ops_log.LOGS_REL.as_posix() and name.endswith(".jsonl") and len(name) > len(".jsonl")\n',
                '    return rel.startswith(ops_log.LOGS_REL.as_posix() + "/") and name.endswith(".jsonl")\n')],
        tests=[f"{_AC10}.test_carrier_1d_a_studio_ops_log_shard"],
        phrases=["row 1d: a mutable file beside the carrier was not re-pointed"]),
    # 1g a librarian log by its name anywhere (a copy in a workspace is taken for it)
    "mutant-carrier-librarian-log-anywhere": dict(
        file="lib/route2.py",
        edits=[("    return (len(parts) == 4 and _agent_capsule(parts) and parts[3] == LIBRARIAN_LOG_NAME) or \\\n",
                "    return parts[-1] == LIBRARIAN_LOG_NAME or \\\n")],
        tests=[f"{_AC10}.test_carrier_1g_a_librarian_log_at_either_home"],
        phrases=["row 1g: a mutable file beside the carrier was not re-pointed"]),
    # 2a a rollover pattern wider than its writer's (run-<anything>.jsonl)
    "mutant-carrier-rollover-wider": dict(
        file="lib/route2.py",
        edits=[('RUN_JOURNAL_ROLLOVER = re.compile(r"run-(?:00[2-9]|0[1-9][0-9]|[1-9][0-9]{2,})\\.jsonl")\n',
                'RUN_JOURNAL_ROLLOVER = re.compile(r"run-[^/]*\\.jsonl")\n')],
        tests=[f"{_AC10}.test_carrier_2a_a_runs_journal_and_its_rollover"],
        phrases=["row 2a: a mutable file beside the carrier was not re-pointed"]),
    # 2a and 2b: a run folder recognised by shape (any folder whose name ends -runs), the rule the table withdrew
    "mutant-carrier-run-folder-by-shape": dict(
        file="lib/route2.py",
        edits=[("    for home in RUN_FOLDER_HOMES:\n        if rel.startswith(home + \"/\"):\n"
                "            rest = _segments(rel[len(home) + 1:])\n            return rest[1] if len(rest) == 2 else None\n",
                "    parts = _segments(rel)\n    for at, name in enumerate(parts[:-2]):\n        if name.endswith(\"-runs\"):\n"
                "            return parts[-1] if len(parts) == at + 3 else None\n")],
        tests=[f"{_AC10}.test_lookalikes_and_surfaces_named_not_protected_are_repointed"],
        phrases=["a lookalike of a protected carrier is reported retained"]),
    # 2a and 2b: a run's file at any depth of its run folder (an artifact copy is taken for the journal or thread)
    "mutant-carrier-run-file-any-depth": dict(
        file="lib/route2.py",
        edits=[("            return rest[1] if len(rest) == 2 else None\n",
                "            return rest[-1] if len(rest) >= 2 else None\n")],
        tests=[f"{_AC10}.test_carrier_2b_a_runs_thread"],
        phrases=["row 2b: a mutable file beside the carrier was not re-pointed"]),
    # 3 the agents/ check dropped (a customer's project that shares an agent's name: its transfers/W1.md is taken for
    # that agent's letter)
    "mutant-carrier-letter-outside-agents": dict(
        file="lib/route2.py",
        edits=[('    return len(parts) == 4 and parts[0] == "agents" and parts[2] == "transfers" and parts[3].endswith(".md") and \\\n',
                '    return len(parts) == 4 and parts[2] == "transfers" and parts[3].endswith(".md") and \\\n')],
        tests=[f"{_AC10}.test_carrier_3_a_handover_letter"],
        phrases=["row 3: a mutable file beside the carrier was not re-pointed"]),
    # 3 the narrowing undone: every Markdown file in an agent's transfers/, whether or not its lineage holds the name
    "mutant-carrier-letter-without-lineage": dict(
        file="lib/route2.py",
        edits=[('parts[3].endswith(".md") and \\\n        parts[3][:-len(".md")] in ctx.generations(parts[1])\n',
                'parts[3].endswith(".md")\n')],
        tests=[f"{_AC10}.test_carrier_3_a_handover_letter"],
        phrases=["row 3: a mutable file beside the carrier was not re-pointed"]),
    # 2c the Studio's own name not dropped from a run_folder written after it (argo-os/ here)
    "mutant-carrier-studio-prefix-not-dropped": dict(
        file="lib/route2.py",
        edits=[("        if studio and folder.startswith(studio + \"/\"):\n            folder = folder[len(studio) + 1:]\n", "")],
        tests=[f"{_AC10}.test_carrier_2c_every_file_of_an_archived_run"],
        phrases=["row 2c: a protected carrier was rewritten"]),
    # 2c the old route: the folder's own definition.md decides and the vault entry is not read (today's runtime writes a
    # pointer definition.md, "See vault entry", so an archived run is taken for a live one)
    "mutant-carrier-archived-by-definition-only": dict(
        file="lib/route2.py",
        edits=[('    named = fm.get("run_folder")\n    if isinstance(named, str) and named.strip():\n',
                '    named = None\n    if isinstance(named, str) and named.strip():\n')],
        tests=[f"{_AC10}.test_carrier_2c_every_file_of_an_archived_run"],
        phrases=["row 2c: a protected carrier was rewritten"]),
    # 2c the record's state not read (an active run's folder is taken for an archived one)
    "mutant-carrier-archived-state-unchecked": dict(
        file="lib/route2.py",
        edits=[('            or str(fm.get("state") or "").strip() != "archived":\n', "            or False:\n")],
        tests=[f"{_AC10}.test_carrier_2c_every_file_of_an_archived_run"],
        phrases=["row 2c: a mutable file beside the carrier was not re-pointed"]),
    # 2c an archived ACTIVATION record's run_folder covered (no source says that folder is immutable)
    "mutant-carrier-activation-record-covered": dict(
        file="lib/route2.py",
        edits=[('ARCHIVED_RUN_RECORD_TYPES = frozenset({"pipeline-run", "playbook-run"})\n',
                'ARCHIVED_RUN_RECORD_TYPES = frozenset({"pipeline-run", "playbook-run", "activation"})\n')],
        tests=[f"{_AC10}.test_carrier_2c_every_file_of_an_archived_run"],
        phrases=["row 2c: a mutable file beside the carrier was not re-pointed"]),
    # 2d every recovery packet in continuation/ (the latest, overwritten every run, is taken for the first)
    "mutant-carrier-any-recovery-packet": dict(
        file="lib/route2.py",
        edits=[("        parts[3] == RECOVERY_PACKET_FIRST_NAME\n", '        parts[3].startswith("recovery-packet")\n')],
        tests=[f"{_AC10}.test_carrier_2d_a_runs_first_recovery_packet"],
        phrases=["row 2d: a mutable file beside the carrier was not re-pointed"]),
    # 4 memory/history/ matched as a folder, whatever the file's name
    "mutant-carrier-history-as-a-prefix": dict(
        file="lib/route2.py",
        edits=[('    return len(parts) == 6 and _agent_capsule(parts) and parts[3:5] == ["memory", "history"] and \\\n'
                '        FOLD_SNAPSHOT_NAME.fullmatch(parts[5]) is not None\n',
                '    return len(parts) == 6 and _agent_capsule(parts) and parts[3:5] == ["memory", "history"]\n')],
        tests=[f"{_AC10}.test_carrier_4_a_fold_snapshot"],
        phrases=["row 4: a mutable file beside the carrier was not re-pointed"]),
    # 5 any boot-* folder of the capsule (the boot delivery, rewritten on every packet run, is taken for a baseline)
    "mutant-carrier-boot-any-boot-folder": dict(
        file="lib/route2.py",
        edits=[('    return len(parts) == 5 and _agent_capsule(parts) and parts[3] == "boot-baselines" and \\\n',
                '    return len(parts) == 5 and _agent_capsule(parts) and parts[3].startswith("boot-") and \\\n')],
        tests=[f"{_AC10}.test_carrier_5_a_boot_baseline"],
        phrases=["row 5: a mutable file beside the carrier was not re-pointed"]),
    # 6 the whole of vault/updates/ (its AGENTS.md and manifest are taken for apply records)
    "mutant-carrier-updates-whole-folder": dict(
        file="lib/route2.py",
        edits=[('    return len(parts) >= 4 and parts[0] == "vault" and parts[1] == "updates" and parts[2] in UPDATE_APPLY_FOLDERS\n',
                '    return parts[:2] == ["vault", "updates"]\n')],
        tests=[f"{_AC10}.test_carrier_6_an_update_apply_record"],
        phrases=["row 6: a mutable file beside the carrier was not re-pointed"]),
    # the table read by re-point but not by the policy verify reads (apply keeps the carriers; verify calls them missed)
    "mutant-carrier-in-apply-not-verify": dict(
        file="lib/route2.py",
        edits=[("    carrier = protected_carrier(rel, ctx)\n    if carrier is not None:\n        return carrier\n", ""),
               ('        if occ["reason"] is not None:\n', '        if occ["reason"] is not None or protected_carrier(view.rel, ctx):\n')],
        tests=[f"{_AC10}.test_carrier_1a_an_agents_lineage"],
        phrases=["apply did not convert the good manifest: mapping-check-failed"]),
    # plan's preview names a carrier reason by its key, not the table's text (plan and verify then differ)
    "mutant-carrier-plan-text-differs": dict(
        file="lib/route2.py",
        edits=[('                texts[occ["reason"]] = occ["reason_text"]\n', '                texts[occ["reason"]] = occ["reason"]\n')],
        tests=[f"{_AC10}.test_plan_apply_and_verify_report_each_carrier_by_one_reason_and_its_text"],
        phrases=["plan does not name each carrier reason by the table's text"]),
    # verify's text rendering prints the key only (tropo-convert-notes.py)
    "mutant-carrier-verify-prints-key-only": dict(
        file="tropo-convert-notes.py",
        edits=[('    for key, count in sorted(reasons.items()):\n        lines.append(f"  kept {count}: {key}: {texts.get(key) or key}")\n',
                '    for key, count in sorted(reasons.items()):\n        lines.append(f"  kept {count}: {key}")\n')],
        tests=[f"{_AC10}.test_plan_and_verify_print_each_retained_reasons_text_through_the_tool"],
        phrases=["verify does not print the reason text beside its key"]),
    # AC11: apply journals every file that names an old uid, protected or not (rollback then guards the logs)
    "mutant-carrier-journal-every-file": dict(
        file="lib/route2.py",
        edits=[('    return sorted(view.rel for view in views if any(o["reason"] is None for o in occurrences(ctx, view, pattern)))\n',
                "    return sorted(view.rel for view in views)\n")],
        tests=[f"{_AC11}.test_a_line_appended_to_a_protected_log_after_apply_does_not_stop_its_rollback"],
        phrases=["a line appended to a protected log after the conversion stopped its rollback"]),
    # Ruling 2: the second reading's private shape back (it reads 9, 10 and 11 characters as a uid)
    "mutant-carrier-cited-uid-private-shape": dict(
        file="lib/route2.py",
        edits=[('CITED_UID = re.compile(rf"references ({governed_path.UID_HEX_PATTERN})\\b")\n',
                'CITED_UID = re.compile(r"references ([0-9a-f]{8,12})\\b")\n')],
        tests=[f"{_AC10}.test_the_second_reading_takes_the_uid_shape_from_the_authority"],
        phrases=["the second reading does not take the shape from lib/governed_path"]),
    # ---- Metis G153's five MISSED mutants of route2.py at b2846bb12, each with the test written for it ----
    # m08: row 1d matched by the folder's suffix (a customer's logs/ folder is taken for the shard folder)
    "mutant-carrier-m08-ops-log-folder-suffix": dict(
        file="lib/route2.py",
        edits=[('    return folder == ops_log.LOGS_REL.as_posix() and name.endswith(".jsonl") and len(name) > len(".jsonl")\n',
                '    return folder.endswith("logs") and name.endswith(".jsonl") and len(name) > len(".jsonl")\n')],
        tests=[f"{_AC10}.test_carrier_1d_a_studio_ops_log_shard"],
        phrases=["row 1d: a mutable file beside the carrier was not re-pointed"]),
    # m10: row 2c covering an archived loop run (its capsule does not restate Rule 5)
    "mutant-carrier-m10-loop-run-covered": dict(
        file="lib/route2.py",
        edits=[('ARCHIVED_RUN_RECORD_TYPES = frozenset({"pipeline-run", "playbook-run"})\n',
                'ARCHIVED_RUN_RECORD_TYPES = frozenset({"pipeline-run", "playbook-run", "loop-run"})\n')],
        tests=[f"{_AC10}.test_carrier_2c_every_file_of_an_archived_run"],
        phrases=["row 2c: a mutable file beside the carrier was not re-pointed"]),
    # m12: the generations of the first agent asked are kept for every agent
    "mutant-carrier-m12-generations-shared": dict(
        file="lib/route2.py",
        edits=[("        if agent not in self._generations:\n", "        if not self._generations:\n")],
        tests=[f"{_AC10}.test_each_agents_letters_are_read_against_its_own_lineage",
               f"{_AC10}.test_carrier_3_a_handover_letter"],
        phrases=["a letter was read against another agent's lineage"]),
    # m13: row 1g at any depth below the per-principal cache
    "mutant-carrier-m13-librarian-log-any-depth-in-cache": dict(
        file="lib/route2.py",
        edits=[('        (len(parts) == 5 and parts[:3] == [".tropo-studio", "cache", "orient"] and parts[4] == LIBRARIAN_LOG_NAME)\n',
                '        (len(parts) >= 5 and parts[:3] == [".tropo-studio", "cache", "orient"] and parts[-1] == LIBRARIAN_LOG_NAME)\n')],
        tests=[f"{_AC10}.test_carrier_1g_a_librarian_log_at_either_home"],
        phrases=["row 1g: a mutable file beside the carrier was not re-pointed"]),
    # m15: the rollover from run-001 (the writer's first rollover is run-002)
    "mutant-carrier-m15-rollover-from-001": dict(
        file="lib/route2.py",
        edits=[('RUN_JOURNAL_ROLLOVER = re.compile(r"run-(?:00[2-9]|0[1-9][0-9]|[1-9][0-9]{2,})\\.jsonl")\n',
                'RUN_JOURNAL_ROLLOVER = re.compile(r"run-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2,})\\.jsonl")\n')],
        tests=[f"{_AC10}.test_carrier_2a_a_runs_journal_and_its_rollover"],
        phrases=["row 2a: a mutable file beside the carrier was not re-pointed"]),
    # ---- capsules 1.1 (f015f64867df, Argus A215): check 8 reads `source` only, as at 1.0 ----
    "check8-reads-source-only-person": dict(
        file="lib/person_checks.py",
        edits=[('item.get("level") == "confirmed" and "confirmed_source" in item:',
                'item.get("level") == "confirmed" and False:')],
        tests=[f"{_CHECK8}.test_a_confirmed_person_fact_draws_no_check8_finding"],
        phrases=["a confirmed person item drew a confirmed-cites-principal finding from check-one"]),
    "check8-reads-source-only-company": dict(
        file="lib/company_checks.py",
        edits=[('        if "confirmed_source" in item:\n', '        if False:\n')],
        tests=[f"{_CHECK8}.test_a_confirmed_company_role_draws_no_check8_finding"],
        phrases=["a confirmed company item drew a confirmed-cites-principal finding from check-one"]),
    # ==== EXTRACTION, leg 1: AC2's two declared controls (the spec's command and evidence) ====
    "ids-lowercased": dict(
        file=EXTRACT_TOOL,
        edits=[("            value = found.group(0)\n", "            value = found.group(0).lower()\n")],
        tests=[f"{_AC2}.test_ids_equal_the_dossier_text_byte_for_byte"],
        phrases=["an identifier is not byte-equal to the dossier text"]),
    "month-becomes-first-of-month": dict(
        file=EXTRACT_TOOL,
        edits=[('            date = dated.group("date")\n',
                '            date = dated.group("date") + ("-01" if len(dated.group("date")) == 7 else "")\n')],
        tests=[f"{_AC2}.test_a_month_stays_a_month_and_a_year_a_year"],
        phrases=["a partial date was not kept as written"]),
    # ---- AC2 partial regressions, each reaching one obligation the two declared controls do not. NOT a quota and
    # ---- not a gate (Metis G153): none is run unless the caller asks for it, naming the evidence it adds.
    # "an undated line stays undated": an undated line takes the line before it's date
    "mutant-read-undated-line-dated": dict(
        file=EXTRACT_TOOL,
        edits=[("            date = time = None\n", '            date, time = (out[-1]["date"] if out else None), None\n')],
        tests=[f"{_AC2}.test_an_undated_line_stays_undated"],
        phrases=["an undated line was given a date"]),
    # "a time of day is kept as text": a second time on the same day is dropped
    "mutant-read-same-day-time-dropped": dict(
        file=EXTRACT_TOOL,
        edits=[('            time = dated.group("time")\n',
                '            time = dated.group("time") if not out or out[-1]["date"] != date else None\n')],
        tests=[f"{_AC2}.test_same_day_times_are_kept_as_text"],
        phrases=["a same-day time was dropped or changed"]),
    # "name lines kept as written": a `Last, First` name rewritten (turned round), its offsets no longer its text
    "mutant-read-last-first-rewritten": dict(
        file=EXTRACT_TOOL,
        edits=[("    name = part\n", '    name = " ".join(reversed(part.split(", ")))\n')],
        tests=[f"{_AC2}.test_last_first_names_are_kept_whole_as_written"],
        phrases=["a `Last, First` name was not kept whole as written"]),
    # "header lines as written": the source's `Cc:` field reported as `To:`
    "mutant-read-cc-as-direct": dict(
        file=EXTRACT_TOOL,
        edits=[('            field = header.group("field")\n',
                '            field = {"Cc": "To"}.get(header.group("field"), header.group("field"))\n')],
        tests=[f"{_AC2}.test_a_cc_is_never_read_as_a_direct_line"],
        phrases=["a cc was read as a direct contact"]),
    # "infers no role": a `From:` line read as the author's role
    "mutant-read-role-from-from-line": dict(
        file=EXTRACT_TOOL,
        edits=[('            item = {"kind": LINE_KINDS[field], "field": field, "line": number, "quote_depth": depth,\n',
                '            item = {"role": "author" if field == "From" else None, "kind": LINE_KINDS[field], '
                '"field": field, "line": number, "quote_depth": depth,\n')],
        tests=[f"{_AC2}.test_nothing_is_inferred"],
        phrases=["read inferred something beyond the text"]),
    # ruling 6, "an extracted-text source only through its governed record": the record's source_path dropped, so
    # the projection's body is read in place of the imported or extracted text (and the reader's refusals are lost)
    "mutant-read-projection-not-its-text": dict(
        file=EXTRACT_TOOL,
        edits=[('    records = {str(row.get("uid")): row for row in rows if row.get("uid")}\n',
                '    records = {str(row.get("uid")): {k: v for k, v in row.items() if k != "source_path"} '
                'for row in rows if row.get("uid")}\n')],
        tests=[f"{_AC2}.test_an_imported_or_extracted_text_is_read_through_its_governed_record",
               f"{_AC2}.test_the_readers_refusals_are_kept"],
        phrases=["the imported text was not read through its governed record", "the reader's refusal was not kept"]),
    # "offsets point at the text" (Talos T115's o4): a name's offset found from the start of its list, so a name
    # written twice takes its first occurrence's offsets (the text there is the same, so a slice check alone passes)
    "mutant-read-name-offset-from-the-list-start": dict(
        file=EXTRACT_TOOL,
        edits=[("        offset = value.index(part, cursor)\n", "        offset = value.index(part)\n")],
        tests=[f"{_AC2}.test_each_name_of_a_list_has_its_own_offsets"],
        phrases=["an offset does not point at its text"]),
    # "reads a governed text source": a file on disk with no index row is read
    "mutant-read-ungoverned-file-accepted": dict(
        file=EXTRACT_TOOL,
        edits=[("    if uid not in records:\n", "    if False:\n")],
        tests=[f"{_AC2}.test_only_a_governed_record_is_read"],
        phrases=["read a source that is not a governed record"]),
    # ==== EXTRACTION, leg 1: AC1's declared control (its second, summary-marked-sourced, is at the end: leg 3, C2) ====
    # With the ceiling removed, the manifest-requested `confirmed` is accepted and drafted (AC1's class) and, asked
    # fully formed (ruling 14: the principal's confirmation citing the principal's own statement), WRITTEN by apply,
    # which the AC1 readback in AC4's class sees; `sourced` on a fact is written too.
    "ceiling-removed": dict(
        file="lib/parties_draft.py",
        edits=[("            out += ceiling_refusals(name, kind, entry)\n", "            out += []\n")],
        tests=[f"{_AC1}.test_a_requested_confirmed_is_refused_and_never_drafted",
               f"{_AC4}.test_the_written_records_hold_no_more_than_a_draft"],
        phrases=["a manifest-requested confirmed was accepted",
                 "a manifest-requested level above the ceiling was written (sourced)",
                 "a manifest-requested level above the ceiling was written (confirmed)",
                 f"confirmed_by ['{APPLY_PRINCIPAL_UID}']"]),
    # ==== EXTRACTION, leg 2 checkpoint 1: AC4's declared controls (its mint-in-planning is the one above, ruling 13),
    # ==== then the ones the brief and rulings 12 and 13 name ====
    # write-without-rollback (AC4's): a failure after a birth says it removed the entry and removes nothing
    "write-without-rollback": dict(
        file=EXTRACT_TOOL,
        edits=[("            cleanup = undo_by_removal(root, uid, rel, born, post) if uid else None\n",
                '            cleanup = {"uid": uid, "file_removed": False, "rows_removed": True, "commands": []} if uid else None\n')],
        tests=[f"{_AC4}.test_a_failure_after_the_first_entry_leaves_no_half_record"],
        phrases=["a half record was left"]),
    # the neighbour proof's regression (ruling 4 as first written): the derived index surfaces taken as a pre-image
    # before each birth and put back on a failure, instead of removal; a row another process wrote in the window is lost
    "stale-pre-image-restored": dict(
        file=EXTRACT_TOOL,
        edits=[("            uid, rel, born, minted_as = mint_entry(root, entry, executive, started)\n",
                '            pre_image = {p: p.read_bytes() for p in (root / "vault").glob("00-*") if p.is_file()}\n'
                "            uid, rel, born, minted_as = mint_entry(root, entry, executive, started)\n"),
               ("            cleanup = undo_by_removal(root, uid, rel, born, post) if uid else None\n",
                "            for _surface, _bytes in pre_image.items():\n"
                "                _surface.write_bytes(_bytes)\n"
                "            if rel and (root / rel).exists():\n"
                "                (root / rel).unlink()\n"
                '            cleanup = {"uid": uid, "file_removed": True, "rows_removed": True, "commands": []} if uid else None\n')],
        tests=[f"{_AC4}.test_a_neighbours_row_written_in_the_window_is_kept"],
        phrases=["the neighbour's index row written during the failed apply was lost"]),
    # whose bytes a fresh birth holds (Argus A215's evt 3161): "minted" taken as the run's own, whatever the file holds,
    # so the fresh birth another writer changed is unlinked with the run's undo
    "mutant-apply-minted-taken-as-own": dict(
        file=EXTRACT_TOOL,
        edits=[("    own = on_disk is not None and on_disk in {born, post} - {None}\n", "    own = on_disk is not None\n")],
        tests=[f"{_AC4}.test_a_fresh_birth_another_writer_changed_is_kept_and_named"],
        phrases=["the fresh birth another writer changed was removed or written over by the failed apply"]),
    # ruling 12: a birth that collides with a file already at its path was never the run's; the regression takes the
    # refused transaction for a half birth of its own and deletes the file at the path
    "mutant-apply-collision-taken-as-birth": dict(
        file=EXTRACT_TOOL,
        edits=[("        persist_birth(minter, prepared)\n",
                "        try:\n"
                "            persist_birth(minter, prepared)\n"
                "        except RuntimeError:\n"
                "            Path(prepared.path).unlink(missing_ok=True)\n"
                "            raise\n")],
        tests=[f"{_AC4}.test_a_birth_that_collides_with_a_file_already_there_is_refused_and_the_file_kept"],
        phrases=["a file already at the birth's path was deleted or changed by the failed apply"]),
    # ==== EXTRACTION, leg 2 checkpoint 2: the receipt and resume ====
    # a changed manifest accepted: the manifest's sha256 is never compared with the receipt's
    "changed-manifest-accepted": dict(
        file=EXTRACT_TOOL,
        edits=[('    if receipt.get("manifest_sha256") != sha:\n', "    if False:\n")],
        tests=[f"{_AC4}.test_a_different_manifest_under_an_existing_run_is_refused_naming_both_hashes"],
        phrases=["a changed manifest was accepted under an existing run id"]),
    # a complete receipt rewritten: a complete run is taken for a partial one and resumed (nothing pending), so its
    # receipt is written again (the same bytes, through a new file)
    "complete-receipt-rewritten": dict(
        file=EXTRACT_TOOL,
        edits=[('    if receipt.get("complete") is True:\n', "    if False:\n")],
        tests=[f"{_AC4}.test_a_complete_run_applied_again_writes_nothing_and_reports_it_unchanged"],
        phrases=["a complete receipt was rewritten"]),
    # a resume that re-mints finished entries: the pending keys are the whole mint order
    "resume-remints-finished": dict(
        file=EXTRACT_TOOL,
        edits=[('    pending = [key for key in receipt["mint_order"] if key not in minted]\n',
                '    pending = list(receipt["mint_order"])\n')],
        tests=[f"{_AC4}.test_a_partial_run_resumes_where_it_stopped_and_never_touches_a_finished_entry"],
        phrases=["a resume re-minted a finished entry"]),
    # the lock released before the run's writes end (the final receipt write included): a second apply of the same
    # run, started at that write, does not meet it
    "mutant-apply-lock-released-early": dict(
        file=EXTRACT_TOOL,
        edits=[("        lock = ExtractionLock(root, run).__enter__()\n",
                "        lock = ExtractionLock(root, run).__enter__()\n"
                "        lock.release()\n")],
        tests=[f"{_AC4}.test_a_second_apply_of_the_same_run_meets_the_lock"],
        phrases=["a second apply of the same run did not meet the lock"]),
    # a resume past a removal the writer still refuses: the retried removal's refusal is not looked at
    "mutant-resume-refused-removal-not-retried": dict(
        file=EXTRACT_TOOL,
        edits=[("        if retried.returncode != 0:\n", "        if False:\n")],
        tests=[f"{_AC4}.test_a_resume_retries_a_removal_the_writer_refused_and_goes_on_only_once_it_is_done"],
        phrases=["a resume went on past a removal the sealed writer still refuses"]),
    # a resume that re-mints an entry whose record another writer changed, before the principal has cleared it
    "mutant-resume-kept-record-reminted": dict(
        file=EXTRACT_TOOL,
        edits=[("        if path.exists() or minter._derived_uid_present(root, uid):\n", "        if False:\n")],
        tests=[f"{_AC4}.test_a_resume_never_touches_a_record_another_writer_changed_until_the_principal_clears_it"],
        phrases=["a resume re-minted an entry whose kept record the principal has not cleared"]),
    # ==== EXTRACTION, leg 2 checkpoint 3: AC15's two declared controls, then the two T115 names ====
    # verify-counts-nothing (AC15's): a run with no entries is treated as verified, and the empty-manifest fixture passes
    "verify-counts-nothing": dict(
        file=EXTRACT_TOOL,
        edits=[("    if not snapshot or not covered:\n", "    if False:\n")],
        tests=[f"{_AC15}.test_an_empty_manifest_is_refused_and_never_verified"],
        phrases=["verify passed a run that covers nothing"]),
    # verify-reads-the-manifest-file (AC15's): the snapshot is drafted again from the manifest file the receipt names
    # instead of read from the receipt, so the deleted-manifest fixture cannot be verified
    "verify-reads-the-manifest-file": dict(
        file=EXTRACT_TOOL,
        edits=[('    snapshot = receipt.get("snapshot")\n',
                "    try:\n"
                '        _data = parties_draft.load(Path(str(receipt.get("manifest_path"))))[0]\n'
                "        snapshot = parties_draft.validate_extraction(_data, studio=draft_studio(root))[0]\n"
                "    except Exception:\n"
                "        snapshot = []\n")],
        tests=[f"{_AC15}.test_verify_works_after_the_manifest_file_is_deleted"],
        phrases=["verify could not verify a run whose manifest file is gone"]),
    # a tampered snapshot accepted: the stored snapshot's digest is never compared
    "verify-tampered-snapshot-accepted": dict(
        file=EXTRACT_TOOL,
        edits=[('    if parties_draft.digest(snapshot) != receipt.get("snapshot_sha256"):\n', "    if False:\n")],
        tests=[f"{_AC15}.test_a_tampered_snapshot_is_refused_by_its_digest"],
        phrases=["a tampered snapshot was not refused by its digest"]),
    # a generated field with the wrong value ignored: the comparison skips every field the snapshot did not author
    "verify-generated-field-ignored": dict(
        file=EXTRACT_TOOL,
        edits=[("        for field in sorted(set(fm) | set(expected), key=str):\n",
                "        for field in sorted(set(fm) | set(expected), key=str):\n"
                "            if field not in authored:\n"
                "                continue\n")],
        tests=[f"{_AC15}.test_a_generated_field_with_the_wrong_value_is_refused"],
        phrases=["a generated field with the wrong value was not refused"]),
    # T115's v1, the shared-builder circularity: the fill apply uses drops a drafted field (aliases), so apply writes
    # records without it; verify must still see it, because it reads the snapshot's authored fields on its own
    "verify-shares-the-fill": dict(
        file="lib/parties_draft.py",
        edits=[("        if field not in MANIFEST_ONLY[kind]:\n            out[field] = value\n",
                '        if field not in MANIFEST_ONLY[kind] and field != "aliases":\n            out[field] = value\n')],
        tests=[f"{_AC15}.test_the_record_holds_every_field_the_snapshot_drafted"],
        phrases=["a field the snapshot drafted is missing from the record"]),
    # T115's v2: the body compared with nothing
    "verify-body-not-compared": dict(
        file=EXTRACT_TOOL,
        edits=[("        if expected_body is not None and body != expected_body:\n", "        if False:\n")],
        tests=[f"{_AC15}.test_a_body_edited_after_apply_is_refused"],
        phrases=["a body edited after apply was not refused naming the body"]),
    # T115's v5: a finished receipt line for a key the snapshot lacks is never looked at
    "verify-stray-receipt-line-ignored": dict(
        file=EXTRACT_TOOL,
        edits=[("    for key in sorted((k for k in lines if k not in keys), key=str):\n", "    for key in []:\n")],
        tests=[f"{_AC15}.test_a_finished_line_for_a_key_the_snapshot_lacks_is_refused"],
        phrases=["a receipt line for a key the snapshot lacks was not refused"]),
    # T115's e6: a resume takes the receipt's stored snapshot without checking it against its digest
    "resume-snapshot-digest-unchecked": dict(
        file=EXTRACT_TOOL,
        edits=[('            or parties_draft.digest(receipt.get("snapshot")) != receipt.get("snapshot_sha256"):\n',
                "            or False:\n")],
        tests=[f"{_AC4}.test_a_resume_refuses_a_snapshot_edited_after_the_run"],
        phrases=["a resume minted from a snapshot nobody approved"]),
    # ruling 15: the started intent written AFTER the birth's transaction, so a stop between the two leaves a birth the
    # receipt does not name, and the resume mints that key a second time
    "intent-after-the-transaction": dict(
        file=EXTRACT_TOOL,
        edits=[("    if started is not None:\n        started(prepared.uid, rel, born)\n", ""),
               ("    return (prepared.uid, rel, hashlib.sha256(",
                "    if started is not None:\n        started(prepared.uid, rel, born)\n"
                "    return (prepared.uid, rel, hashlib.sha256(")],
        tests=[f"{_AC4}.test_an_entry_stopped_after_its_birth_is_settled_on_resume_with_no_duplicate_and_no_orphan"],
        phrases=["the interrupted entry left a duplicate or an orphan"]),
    # ruling 16: a wrong version recorded at birth; the readback fails, and verify refuses each record's
    # capsule_version by its comparison with the receipt
    "receipt-version-recorded-wrong": dict(
        file=EXTRACT_TOOL,
        edits=[("            out[field] = stamped[field]\n", '            out[field] = "0.0"\n')],
        tests=[f"{_AC15}.test_the_receipt_carries_the_versions_the_minter_stamped",
               f"{_AC15}.test_a_clean_run_verifies_and_prints_its_count"],
        phrases=["the receipt does not carry the versions the minter stamped", "a clean run did not verify"]),
    # T115's w2: verify's pronouns-fact match ignores the fact's source, so a quoted fact citing another record passes
    "verify-pronoun-source-unchecked": dict(
        file=EXTRACT_TOOL,
        edits=[('                           and item.get("source") == pronouns.get("source")\n', "")],
        tests=[f"{_AC15}.test_each_planted_pronoun_defect_is_refused_naming_facts"],
        phrases=["a planted pronoun defect (a different source) was not refused"]),
    # T115's w8: the quoted fact is not taken out of `facts` before the comparison, so a clean record whose person
    # also has its own facts reads as altered
    "verify-pronoun-fact-not-taken-out": dict(
        file=EXTRACT_TOOL,
        edits=[("                del facts[quoted]\n", "                pass\n")],
        tests=[f"{_AC15}.test_quoted_pronouns_are_written_as_a_fact_and_verified"],
        phrases=["a run with quoted pronouns did not verify"]),
    # job 16, item 1: verify takes out the FIRST fact matching the pronouns' text, source and level, so a drafted fact
    # that looks like it is taken out instead and the valid record reads as altered
    "verify-pronoun-first-match": dict(
        file=EXTRACT_TOOL,
        edits=[("            quoted = matches[-1] if matches else None\n", "            quoted = matches[0] if matches else None\n")],
        tests=[f"{_AC15}.test_a_drafted_fact_that_looks_like_the_pronouns_fact_is_kept_and_verified"],
        phrases=["a valid record whose drafted fact looks like the pronouns fact was refused"]),
    # job 16, item 2: the Studio root passed to the minter's seam as named, so a root named through a symlink is
    # refused by the seam ("Studio root must be a real directory, not a symlink")
    "studio-root-not-resolved": dict(
        file=EXTRACT_TOOL,
        edits=[("studio_root=Path(root).resolve(), fill=None)", "studio_root=Path(root), fill=None)")],
        tests=[f"{_AC4}.test_an_apply_through_a_linked_studio_root_gives_the_same_typed_result"],
        phrases=["Studio root must be a real directory, not a symlink"]),
    # job 16, item 3: the resume settles a started birth with a hash read from the disk taken as its own, so a birth
    # another writer changed is removed and its key minted again
    "settle-started-takes-the-disk-for-its-own": dict(
        file=EXTRACT_TOOL,
        edits=[('        cleanup = undo_by_removal(root, uid, rel, started.get("born"), None)\n',
                "        cleanup = undo_by_removal(root, uid, rel, hashlib.sha256((Path(root) / str(rel)).read_bytes())"
                ".hexdigest(), None)\n")],
        tests=[f"{_AC4}.test_a_started_birth_another_writer_changed_is_kept_and_its_key_not_minted_again"],
        phrases=["the started birth another writer changed was not kept exactly with its rows and named"]),
    # T115's e7: any string names a receipt, so a malformed run id is read as one
    "run-id-shape-unchecked": dict(
        file=EXTRACT_TOOL,
        edits=[("    return run if isinstance(run, str) and parties_draft.RUN_ID.match(run) else None\n",
                "    return run if isinstance(run, str) else None\n")],
        tests=[f"{_AC4}.test_a_malformed_run_id_is_refused_by_the_plan_and_never_read_as_a_receipt"],
        phrases=["a malformed run id was read as a receipt"]),
    # the refused cleanup swallowed: a removal the sealed writer refused is reported as done
    "cleanup-refusal-swallowed": dict(
        file=EXTRACT_TOOL,
        edits=[("    if proc.returncode == 0:\n", "    if True:\n")],
        tests=[f"{_AC4}.test_a_cleanup_the_sealed_writer_refuses_is_reported_and_kept"],
        phrases=["a cleanup the sealed writer refused was not reported as an incomplete rollback"]),
    # "the index row goes through the sealed writer and the targeted refresh runs": the refresh after the fill skipped
    # (the row keeps what the minter registered at birth)
    "mutant-apply-refresh-skipped": dict(
        file=EXTRACT_TOOL,
        edits=[("            refresh_row(root, uid)\n", "            pass\n")],
        tests=[f"{_AC4}.test_a_clean_batch_is_born_in_order_with_every_key_substituted"],
        phrases=["records' index rows are not what a targeted rebuild produces"]),
    # "the run takes one lock": the lock opened without O_EXCL, so a held lock is not met
    "mutant-apply-lock-not-exclusive": dict(
        file=EXTRACT_TOOL,
        edits=[("            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)\n",
                "            fd = os.open(str(self.path), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)\n")],
        tests=[f"{_AC4}.test_a_held_lock_refuses_and_writes_nothing"],
        phrases=["a second apply did not meet the held lock and stop"]),
    # ---- AC1 partial regressions, each reaching one obligation ceiling-removed does not separate. NOT a quota and
    # ---- not a gate (Metis G153): none is run unless the caller asks for it, naming the evidence it adds.
    # "fact items included" (Metis concurs): only the record's own level is capped, not its items'
    "mutant-draft-items-uncapped": dict(
        file="lib/parties_draft.py",
        edits=[("            if item.get(\"level\") is not None and item.get(\"level\") != CEILING_LEVEL:\n",
                "            if False:\n")],
        tests=[f"{_AC1}.test_each_request_above_the_ceiling_is_refused_by_entry_and_key"],
        phrases=["a request above the ceiling was not refused by entry and key"]),
    # "no confirmed_by, confirmed_on or confirmed_source": refused on the record, not inside its items
    "mutant-draft-confirmed-only-on-the-record": dict(
        file="lib/parties_draft.py",
        edits=[("            for confirmed in CONFIRMED_FIELDS:\n", "            for confirmed in ():\n")],
        tests=[f"{_AC1}.test_each_request_above_the_ceiling_is_refused_by_entry_and_key"],
        phrases=["a request above the ceiling was not refused by entry and key"]),
    # "every item" (Talos T115's c4): only the first item of a levelled list is checked
    "mutant-draft-first-item-only": dict(
        file="lib/parties_draft.py",
        edits=[("        for index, item in enumerate(items if isinstance(items, list) else []):\n",
                "        for index, item in enumerate((items if isinstance(items, list) else [])[:1]):\n")],
        tests=[f"{_AC1}.test_each_request_above_the_ceiling_is_refused_by_entry_and_key"],
        phrases=["a request above the ceiling was not refused by entry and key"]),
    # "born current", the rule drafts share with conversion (Talos T115's c2): a terminal state is not refused
    "mutant-draft-terminal-state-accepted": dict(
        file="lib/parties_draft.py",
        edits=[("    if state is not None and str(state) in TERMINAL_VALUES:     # the rule drafts share with conversion\n",
                "    if False:\n")],
        tests=[f"{_AC1}.test_each_request_above_the_ceiling_is_refused_by_entry_and_key"],
        phrases=["a request above the ceiling was not refused by entry and key"]),
    # ruling 11: a draft that makes a person an authority for the principal's acts (`principal_uid`) is let through
    "mutant-draft-principal-link-accepted": dict(
        file="lib/parties_draft.py",
        edits=[('    if kind == "person" and "principal_uid" in entry:\n', "    if False:\n")],
        tests=[f"{_AC1}.test_a_draft_never_makes_a_person_an_authority_for_the_principal"],
        phrases=["a draft made a person an authority for the principal's acts and was not refused"]),
    # "pronouns only as a byte-equal quote": the quote compared with case folded away
    "mutant-draft-pronouns-case-folded": dict(
        file="lib/parties_draft.py",
        edits=[("    return isinstance(text, str) and quote in text\n",
                "    return isinstance(text, str) and quote.casefold() in text.casefold()\n")],
        tests=[f"{_AC1}.test_pronouns_only_as_a_byte_equal_quote"],
        phrases=["pronouns were accepted without a byte-equal quote"]),
    # ==== EXTRACTION, leg 1: AC3's declared controls (validate-during-apply needs apply: leg 2) ====
    # link-on-maybe: a MAYBE is linked, and the namesake (Lisle, a close spelling of Lysle) goes to the wrong person
    "link-on-maybe": dict(
        file="lib/parties_draft.py",
        edits=[('    linked = answer.status == "MATCH"\n', '    linked = answer.status in ("MATCH", "MAYBE")\n')],
        tests=[f"{_AC3}.test_maybe_ambiguous_and_none_are_left_null_kept_and_listed"],
        phrases=["the namesake was linked to the wrong person"]),
    # ---- AC3 partial regressions (Talos T115's p4, p7, p3: his mutants that nothing caught) ----
    # ruling 8: the name in `party` decides the link, not the participant's written name (leg 1's first reading)
    "mutant-plan-party-name-decides-the-link": dict(
        file="lib/parties_draft.py",
        edits=[("            answer_written = three_way(studio, written)\n",
                "            answer_written = three_way(studio, party if isinstance(party, str) else written)\n")],
        tests=[f"{_AC3}.test_a_record_name_in_party_is_a_proposal_linked_only_when_the_written_name_agrees"],
        phrases=["a name in `party` decided a link the written name does not make"]),
    # ruling 8, "the same record" read as "any record" (T115's B2): a proposal that MATCHes a different record links
    "mutant-plan-proposal-of-another-record-links": dict(
        file="lib/parties_draft.py",
        edits=[('            if proposal is not None and proposal["party"] != linked:\n',
                '            if proposal is not None and proposal["party"] is None:\n')],
        tests=[f"{_AC3}.test_a_record_name_in_party_is_a_proposal_linked_only_when_the_written_name_agrees"],
        phrases=["a name in `party` decided a link the written name does not make"]),
    # ruling 8: the proposal's agreement with the written name is not checked (a written MATCH links whatever `party` says)
    "mutant-plan-proposal-agreement-unchecked": dict(
        file="lib/parties_draft.py",
        edits=[('            if proposal is not None and proposal["party"] != linked:\n', "            if False:\n")],
        tests=[f"{_AC3}.test_a_record_name_in_party_is_a_proposal_linked_only_when_the_written_name_agrees"],
        phrases=["a name in `party` decided a link the written name does not make"]),
    # "a party reference that is neither a uid in the index nor an @<key>": an owner's uid not checked
    "mutant-plan-owner-uid-unchecked": dict(
        file="lib/parties_draft.py",
        edits=[("        elif studio is not None and not studio.governed(owner):\n", "        elif False:\n")],
        tests=[f"{_AC3}.test_an_owner_uid_nothing_holds_is_refused"],
        phrases=["an owner uid nothing holds was accepted"]),
    # ruling 6 as corrected: a company's identifier without its date is not refused (T115's B1 mutant)
    "mutant-plan-company-identifier-date-unchecked": dict(
        file="lib/parties_draft.py",
        edits=[("        if key in exempt:\n", '        if key in exempt or kind == "company":\n')],
        tests=[f"{_AC3}.test_an_identifier_without_its_date_is_refused_with_the_way_forward"],
        phrases=["an identifier without its date was not refused by entry and key"]),
    # the types' own exceptions widened away: every identifier's date required, the person's legacy keys included
    "mutant-plan-identifier-date-exceptions-ignored": dict(
        file="lib/parties_draft.py",
        edits=[("    exempt = identifier_date_exceptions(kind)\n", "    exempt = frozenset()\n")],
        tests=[f"{_AC3}.test_an_identifier_without_its_date_is_refused_with_the_way_forward"],
        phrases=["an identifier without its date was refused where the type's own exception allows it"]),
    # ruling 9 (capsule check 9: "a group has party: null"): a group carrying a party is not refused
    "mutant-plan-group-with-a-party-accepted": dict(
        file="lib/parties_draft.py",
        edits=[('        if item.get("group") and party is not None:\n', "        if False:\n")],
        tests=[f"{_AC3}.test_a_group_carrying_any_party_is_refused"],
        phrases=["a group carrying a party was not refused"]),
    # ruling 7: the same-batch name hint turns into a link to the drafted party
    "mutant-plan-same-batch-hint-becomes-a-link": dict(
        file="lib/parties_draft.py",
        edits=[('            linked = answer_written["party"]\n',
                '            linked = answer_written["party"] or (f"@{hints[0][\'key\']}" if hints else None)\n')],
        tests=[f"{_AC3}.test_a_same_batch_name_is_a_hint_never_a_link"],
        phrases=["a same-batch name hint turned into a link"]),
    # rulings 7 and 8 (T115's B3): the same-batch hint is taken from the written name only, never the proposal
    "mutant-plan-proposal-hint-dropped": dict(
        file="lib/parties_draft.py",
        edits=[("            hints += [hint for hint in same_batch_hints(party, batch_names) if hint not in hints]\n",
                "            hints += []\n")],
        tests=[f"{_AC3}.test_a_record_name_in_party_is_a_proposal_linked_only_when_the_written_name_agrees"],
        phrases=["the proposal's same-batch hint is missing"]),
    # ruling 10 (T115's B4): a check's message keeps the in-memory stand-in uid instead of the entry's @key
    "mutant-plan-stand-in-uid-printed": dict(
        file="lib/parties_draft.py",
        edits=[("                message = message.replace(stand_in, key)\n", "                message = message\n")],
        tests=[f"{_AC3}.test_a_stand_in_uid_is_never_printed"],
        phrases=["a stand-in uid was printed instead of its @key"]),
    # ruling 10: the type check families are not run before apply
    "mutant-plan-type-checks-skipped": dict(
        file="lib/parties_draft.py",
        edits=[('        out += type_check_refusals(drafted, {item.get("entry") for item in out}, studio, batch, links)\n',
                "        out += []\n")],
        tests=[f"{_AC3}.test_the_person_check_family_runs_before_apply",
               f"{_AC3}.test_the_company_check_family_runs_before_apply",
               f"{_AC3}.test_the_interaction_check_family_runs_before_apply"],
        phrases=["apply's type checks would refuse a record plan accepted"]),
    # symbol-as-name (AC3's third control): an @key is sent to the resolver as a name, and the batch's new party
    # reads as unresolved
    "symbol-as-name": dict(
        file="lib/parties_draft.py",
        edits=[('        if isinstance(party, str) and party.startswith("@"):\n', "        if False:\n")],
        tests=[f"{_AC3}.test_a_symbol_is_never_a_name"],
        phrases=["a symbol was sent to the resolver as a name"]),
    # ==== EXTRACTION, leg 3, slice 3a: AC5's controls (R1a, R1b) ====
    # owner-from-speaker (AC5's named control): the task's owner comes from the first party its refs name, which is
    # who spoke, when the manifest names none
    "owner-from-speaker": dict(
        file="lib/parties_draft.py",
        edits=[('    entry["asked_of_the_principal"] = not fields.get("requested_of")\n',
                '    entry["asked_of_the_principal"] = not fields.get("requested_of")\n'
                '    if len(refs) > 1 and not fields.get("owner"):\n'
                '        fields["owner"] = refs[1]\n')],
        tests=[f"{_AC5}.test_a_commitment_becomes_a_task_with_its_refs_its_source_and_no_owner"],
        phrases=["a task's owner was set although the manifest names none"]),
    # R1b: a name that resolves to no human principal is let through (the task is then born with no requester)
    "mutant-task-principal-not-human-accepted": dict(
        file="lib/parties_draft.py",
        edits=[('            principal_uid = studio.human_principal(label)\n            if principal_uid is None:\n',
                '            principal_uid = studio.human_principal(label)\n            if False:\n')],
        tests=[f"{_AC5}.test_a_batch_that_holds_a_task_names_a_principal_who_resolves_to_a_human"],
        phrases=["a defect was planned without a refusal (unknown-principal)"]),
    # R1a: the source does not join the task's refs, so the people tool and the work view cannot reach it
    "mutant-task-source-not-in-refs": dict(
        file="lib/parties_draft.py",
        edits=[('    if isinstance(source, str) and source not in refs:\n        refs.append(source)\n',
                '    if False:\n        refs.append(source)\n')],
        tests=[f"{_AC5}.test_a_commitment_becomes_a_task_with_its_refs_its_source_and_no_owner"],
        phrases=["a task's refs are not the interaction, the party and the source"]),
    # ---- AC3's queue assertion (C1a, C1b) ----
    # C1a: the plan lists only the plain NONE names, so a MAYBE and an AMBIGUOUS name are never shown for review
    "mutant-plan-lists-none-only": dict(
        file="tropo-extract-parties.py",
        edits=[('        "unresolved": [row for row in rows if row["party"] is None and row["resolution"] != "group"],\n',
                '        "unresolved": [row for row in rows if row["party"] is None and row["resolution"] == "NONE"],\n')],
        tests=[f"{_QUEUE}.test_an_unlinked_participant_is_listed_by_the_plan_and_kept_with_its_candidates_in_the_receipt"],
        phrases=["the plan does not list each unlinked participant with its candidates"]),
    # C1a: the receipt's approved snapshot keeps no resolution, so after apply nothing says who was left unlinked
    "receipt-drops-the-unlinked": dict(
        file="tropo-extract-parties.py",
        edits=[('"manifest_sha256": checked["sha"], "snapshot": drafted, "snapshot_sha256": parties_draft.digest(drafted),\n',
                '"manifest_sha256": checked["sha"], "snapshot": [dict(e, resolutions=[]) for e in drafted],\n'
                '               "snapshot_sha256": parties_draft.digest([dict(e, resolutions=[]) for e in drafted]),\n')],
        tests=[f"{_QUEUE}.test_an_unlinked_participant_is_listed_by_the_plan_and_kept_with_its_candidates_in_the_receipt"],
        phrases=["the receipt's snapshot does not keep each unlinked participant with its candidates"]),
    # C1b: B3's rule is changed to queue an AMBIGUOUS name too: the absence the test asserts is then red
    "ambiguous-queued": dict(
        file="lib/people_answers.py",
        edits=[("        if resolution.status in (MATCH, people_resolve.AMBIGUOUS) or resolution.excluded or resolution.findings:\n",
                "        if resolution.status == MATCH or resolution.excluded or resolution.findings:\n")],
        tests=[f"{_QUEUE}.test_the_queue_lists_the_maybe_and_the_plain_name_and_never_the_ambiguous_one"],
        phrases=["an AMBIGUOUS name was listed in B3's queue"]),
    # ---- AC1's second control (C2): the summary check is dropped; the ceiling still refuses, under its own code ----
    "summary-marked-sourced": dict(
        file="lib/parties_draft.py",
        edits=[("            out += summary_basis_refusals(name, kind, entry)\n", "            out += []\n")],
        tests=[f"{_AC1}.test_a_summary_basis_source_marked_sourced_is_refused_under_the_summary_checks_own_code"],
        phrases=["the summary check's own code was not named for a summary-basis source marked sourced"]),
    # ---- AC13's declared control: the contact scan is skipped and a draft carrying a phone number is written ----
    "scan-skipped": dict(
        file="lib/parties_draft.py",
        edits=[("            out += contact_refusals(name, kind, entry)\n", "            out += []\n")],
        tests=[f"{_AC13}.test_a_third_partys_contact_detail_is_refused_before_anything_is_written"],
        phrases=["a draft carrying a third party's phone number was written"]),
    # AC13 partial regressions: a customer named in a shipped tool (the name written in pieces, as the test writes it)
    "mutant-tool-names-a-customer": dict(
        file="tropo-extract-parties.py",
        edits=[("Reach for this when a principal hands you a dossier",
                "Reach for this when a " + "Mind" + "Bridge" + " principal hands you a dossier")],
        tests=[f"{_AC13}.test_no_shipped_tool_or_skill_names_a_customer_or_a_founder"],
        phrases=["a shipped file names a customer or a founder"]),
    # AC13: `read`'s help loses the sentence that says what it does not do
    "mutant-help-drops-the-limit": dict(
        file="tropo-extract-parties.py",
        edits=[('"an affiliation, a group or a date, does NOT resolve a name or link a record, does NOT confirm, merge or "\n'
                '        "guess, and writes nothing. A path or a name is not a source: give the source\'s uid."),',
                '"an affiliation, a group or a date. A path or a name is not a source: give the source\'s uid."),')],
        tests=[f"{_AC13}.test_every_commands_help_states_what_it_does_not_do"],
        phrases=["extraction `read`: its help does not say it does not confirm, merge or guess"]),
    # ---- AC12's declared control: the ambiguous fixtures are removed and the coverage assertion fails ----
    # (the second record of one name is renamed, so no two people share a name, and the near-namesake is spelled as its record)
    "corpus-without-ambiguity": dict(
        files={"tests/fixtures/extraction/extraction/vault/files/ines-calloway-fc0901000004.md":
               [("name: Ines Calloway\n", "name: Ines Calloway-Reyes\n"), ("title: Ines Calloway\n", "title: Ines Calloway-Reyes\n")]},
        tests=[f"{_AC12}.test_each_listed_behaviour_has_a_fixture_and_a_test"],
        phrases=["no fixture carries the behaviour: name collisions and near-namesakes"]),
    # AC12 partial regressions: a MAYBE is linked (the ambiguity is guessed away), and the corpus stores an address
    "mutant-ambiguity-guessed-away": dict(
        file="lib/parties_draft.py",
        edits=[('    linked = answer.status == "MATCH"\n', '    linked = answer.status in ("MATCH", "MAYBE")\n')],
        tests=[f"{_AC12}.test_ambiguity_is_kept_and_what_is_absent_is_asserted"],
        phrases=["a participant that is not a MATCH was linked"]),
    "mutant-corpus-stores-an-address": dict(
        files={"tests/fixtures/extraction/extraction/vault/files/profile-stub-okafor-fc0902000003.md":
               [("Stub: nothing else is held.", "Stub: write to dami@harbourmail-example.org")]},
        tests=[f"{_AC12}.test_the_corpus_is_invented_and_stores_no_contact_detail"],
        phrases=["the corpus stores a contact detail"]),
    # ---- AC13's customer-Studio fixture: a stage fails and the whole path is red ----
    # the curator finds no pair the run drafted (the name evidence is never built)
    "genesis-duplicates-blind": dict(
        file="lib/curation.py",
        edits=[("    for (_kind, folded), held in sorted(by_label.items()):\n", "    for (_kind, folded), held in []:\n")],
        tests=[f"{_GENESIS}.test_the_whole_path_runs_end_to_end_in_a_studio_that_is_genesis_only"],
        phrases=["the duplicates report did not list the pair the run created"]),
    # an agent's slug may merge (AC7's named control, reached here through the customer Studio's own path)
    "genesis-agent-may-merge": dict(
        file="lib/curation.py",
        edits=[("        actor_refusal = principal_act_refusal(root, by)\n", "        actor_refusal = None\n")],
        tests=[f"{_GENESIS}.test_the_whole_path_runs_end_to_end_in_a_studio_that_is_genesis_only"],
        phrases=["an agent's slug was allowed to merge"]),
    # ---- test isolation (T116, job 22): the apply class's in-process loads leak a closed Studio's `lib` into the next
    # ---- classes, so a curation test that runs after one fails closed; the order given here is the order they run in
    "in-process-lib-leaks": dict(
        file="tests/test_extraction_curation_f0151e47e6f6.py",
        edits=[("    case.addCleanup(restore)\n", "    pass\n")],
        tests=[f"{_AC4}.test_a_complete_run_applied_again_writes_nothing_and_reports_it_unchanged",
               f"{MODULE}.ConfirmationIsThePrincipalsBatch.test_a_sealed_writer_that_raises_is_reported_and_the_confirmation_stands"],
        phrases=["a sealed writer that raised RuntimeError escaped the tool or was not reported"]),
    # ---- Argus 3347 (Metis 1999's uid-kind pair): a recipient or owner uid is checked for its kind, not only for presence ----
    # under-reach: the kind is not checked, so a note's uid is accepted as who a task is asked of
    "task-recipient-any-uid": dict(
        file="lib/parties_draft.py",
        edits=[("                out += _uid_kind_refusals(name, field, entry.get(field), studio)\n", "                out += []\n")],
        tests=[f"{_AC5}.test_a_recipient_or_owner_uid_is_an_entity_or_a_human_principal"],
        phrases=["a defect was planned without a refusal (requested_of-not-an-entity)"]),
    # over-reach: the human principal's own uid is refused as a recipient, though it is the default recipient
    "mutant-uid-kind-refuses-the-principal": dict(
        file="lib/parties_draft.py",
        edits=[("    if kind in PARTY_TYPES or studio.human_principal(value) is not None:\n", "    if kind in PARTY_TYPES:\n")],
        tests=[f"{_AC5}.test_a_recipient_or_owner_uid_is_an_entity_or_a_human_principal"],
        phrases=["a valid entity or human principal was refused as a task's requested_of"]),
    # only the recipient is checked: an owner uid of any kind is accepted
    "mutant-uid-kind-owner-unchecked": dict(
        file="lib/parties_draft.py",
        edits=[("                out += _uid_kind_refusals(name, field, entry.get(field), studio)\n",
                "                out += _uid_kind_refusals(name, field, entry.get(field), studio) if field == \"requested_of\" else []\n")],
        tests=[f"{_AC5}.test_a_recipient_or_owner_uid_is_an_entity_or_a_human_principal"],
        phrases=["a defect was planned without a refusal (owner-not-an-entity)"]),
    # ---- task f015d7ec339a (Argus 3353, Metis GO 2010): the two run folders are Studio state, in the exclusions table ----
    # under-reach: a prefix is dropped (the row's key no longer matches the folder), one control for each
    "conversion-runs-not-state": dict(
        file="lib/package_state_exclusions.py",
        edits=[('    ".tropo-studio/conversion-runs/": "B4 conversion run folders', '    ".tropo-studio/conversion-runs-gone/": "B4 conversion run folders')],
        tests=[f"{_RUNS}.test_a_path_under_each_run_folder_is_studio_state_and_says_why"],
        phrases=["a path under .tropo-studio/conversion-runs/ is not Studio state"]),
    "extraction-runs-not-state": dict(
        file="lib/package_state_exclusions.py",
        edits=[('    ".tropo-studio/extraction-runs/": "B4 extraction run receipts', '    ".tropo-studio/extraction-runs-gone/": "B4 extraction run receipts')],
        tests=[f"{_RUNS}.test_a_path_under_each_run_folder_is_studio_state_and_says_why",
               f"{_RUNS}.test_package_operations_and_apply_image_drop_both_folders"],
        phrases=["a path under .tropo-studio/extraction-runs/ is not Studio state",
                 "package operations did not exclude both run folders"]),
    # over-reach: the trailing slash is lost, so a neighbour named like the folder is swept in with it
    "extraction-runs-swallows-a-neighbour": dict(
        file="lib/package_state_exclusions.py",
        edits=[('    ".tropo-studio/extraction-runs/": "B4 extraction run receipts', '    ".tropo-studio/extraction-runs": "B4 extraction run receipts')],
        tests=[f"{_RUNS}.test_a_sibling_under_the_studio_state_folder_is_not_made_state_by_them"],
        phrases=["a neighbour of a run folder was made Studio state"]),
    # ---- Argus 3356: each B4 tool's __main__ guard calls tool_run (T7Coverage's rule for a tool born after the record) ----
    "extract-parties-unwrapped": dict(
        file="tropo-extract-parties.py",
        edits=[("        tool_run.run(main, __file__)\n", "        raise SystemExit(main())\n")],
        tests=[f"{_WRAPPED}.test_each_tool_logs_one_begin_and_one_end_per_call_and_keeps_its_exit_code"],
        phrases=["a B4 tool did not write one begin and one end line per call: tropo-extract-parties.py"]),
    "curate-unwrapped": dict(
        file="tropo-curate.py",
        edits=[("        tool_run.run(main, __file__)\n", "        raise SystemExit(main())\n")],
        tests=[f"{_WRAPPED}.test_each_tool_logs_one_begin_and_one_end_per_call_and_keeps_its_exit_code"],
        phrases=["a B4 tool did not write one begin and one end line per call: tropo-curate.py"]),
    "convert-notes-unwrapped": dict(
        file="tropo-convert-notes.py",
        edits=[("        tool_run.run(main, __file__)\n", "        raise SystemExit(main())\n")],
        tests=[f"{_WRAPPED}.test_each_tool_logs_one_begin_and_one_end_per_call_and_keeps_its_exit_code"],
        phrases=["a B4 tool did not write one begin and one end line per call: tropo-convert-notes.py"]),
}


def _run_tests(tests):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *tests],
                          cwd=str(TOOLS), capture_output=True, text=True, env=env, timeout=3600)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _control_targets(spec) -> list:
    """[(file, edits)] of a control: its one `file` with its `edits`, or each file of `files` with its own edits."""
    return list(spec["files"].items()) if "files" in spec else [(spec["file"], spec["edits"])]


def _failed_by_its_own_assertion(out: str, test: str, phrase: str):
    """The rendered line of `test`'s own FAIL block (unittest -v) that holds `phrase`, or None (the test passed,
    erred, or failed by another assertion). The source echo of an assertion is never a rendered line."""
    cls, method = test.rsplit(".", 2)[-2:]
    for chunk in re.split(r"^={20,}$", out, flags=re.MULTILINE):
        head = re.match(r"\s*FAIL: (\S+) \(([^)]*)\)", chunk)
        if head and head.group(1) == method and head.group(2).split(".")[-1] in (cls, method) and cls in head.group(2):
            for line in chunk.splitlines():
                if phrase in line and "self.assert" not in line and 'f"' not in line:
                    return line.strip()
    return None


def run_control(name):
    import signal
    spec = CONTROLS[name]
    rc, out = _run_tests(spec["tests"])
    if rc != 0 or not re.search(r"^OK", out, re.MULTILINE):
        print(out[-3000:])
        print(f"CONTROL VOID {name}: the targets are not green unmutated (exit {rc})")
        return 0
    ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
    print(f"baseline: green unmutated, ran {ran.group(1) if ran else '?'}")
    # Ruling 13: a control may carry edits in more than one file (`files`, each file with its own edits); a control
    # with one `file` and its `edits` is the same as before. Every anchor is found once in its file, every file's
    # mutation is proven to take, and every file is restored and verified by sha256.
    targets = _control_targets(spec)
    originals, mutations = {}, {}
    for rel, edits in targets:
        target = TOOLS / rel
        original = target.read_bytes()
        text = original.decode("utf-8")
        mutated = text
        for old, new in edits:
            hits = mutated.count(old)
            if hits != 1:
                print(f"CONTROL VOID {name}: an anchor is found {hits} times in {rel}, not once: {old.strip()[:80]!r}")
                return 0
            mutated = mutated.replace(old, new, 1)
        if mutated == text:
            print(f"CONTROL VOID {name}: the edits left {rel} unchanged")
            return 0
        originals[target] = (original, hashlib.sha256(original).hexdigest())
        mutations[target] = (rel, mutated)

    def restore():
        for target, (original, digest) in originals.items():
            target.write_bytes(original)
            if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise SystemExit(f"RESTORE FAILED for {target}: bytes differ from the original")

    class _Interrupted(Exception):
        pass

    def on_signal(signum, _frame):
        raise _Interrupted(signum)

    previous = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        for target, (rel, mutated) in mutations.items():
            target.write_text(mutated, encoding="utf-8")
            if target.read_text(encoding="utf-8") != mutated:
                print(f"CONTROL VOID {name}: {rel} does not hold the mutation")
                return 0
        for rel, edits in targets:
            for old, new in edits:
                print(f"CONTROL APPLIED {name}: {rel}: {old.strip()[:100]!r} -> {new.strip()[:160]!r}")
        rc, out = _run_tests(spec["tests"])
    except _Interrupted as signum:
        print(f"CONTROL INTERRUPTED {name} by signal {signum}; restoring")
        return 0
    finally:
        restore()
        for s, handler in previous.items():
            signal.signal(s, handler)
        for target, (rel, _mutated) in mutations.items():
            print(f"restored {rel} byte-identical (sha256 {originals[target][1][:12]})")
    if rc == 0:
        print(f"MISSED {name}: the targets stayed green with the mechanism removed")
        return 0
    failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
    errors = re.findall(r"^ERROR: (\S+)", out, re.MULTILINE)
    if errors or not failures:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red by error, not by assertion ({len(errors)} error(s))")
        return 0
    # The phrase must be in a failure's rendered message, not only in the traceback's echo of the
    # assertion's source line (which holds the phrase inside an f-string whether or not it fired).
    rendered = [line for line in out.splitlines() if "self.assert" not in line and 'f"' not in line]
    missing = [phrase for phrase in spec["phrases"] if not any(phrase in line for line in rendered)]
    if missing:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red, but not for the intended reason; missing {missing}")
        return 0
    # Ruling 13: a control with `each` is caught only when EACH named test fails by its own assertion (its phrase in
    # its own FAIL block), never because another test's failure carried a phrase.
    for test, phrase in spec.get("each", ()):
        said = _failed_by_its_own_assertion(out, test, phrase)
        if said is None:
            print(out[-3000:])
            print(f"MISSED {name}: {test.rsplit('.', 1)[-1]} did not fail by its own assertion ({phrase!r})")
            return 0
        print(f"  {test.rsplit('.', 2)[-2]}.{test.rsplit('.', 1)[-1]} failed by its own assertion: {said[:200]}")
    print(f"CAUGHT {name}: {len(failures)} assertion failure(s) in {sorted(set(failures))}")
    for phrase in spec["phrases"]:
        said = next(line for line in rendered if phrase in line)
        print(f"  asserted: {said.strip()[:240]}")
    for line in [line for line in out.splitlines() if line.startswith("AssertionError")][:4]:
        print(f"  {line.strip()[:240]}")
    return 1


if __name__ == "__main__":
    if "--list-controls" in sys.argv:
        for key, spec in CONTROLS.items():
            files = " + ".join(rel for rel, _edits in _control_targets(spec))
            print(f"{key}: {files} -> {', '.join(t.rsplit('.', 1)[-1] for t in spec['tests'])}")
        sys.exit(0)
    if "--controls" in sys.argv:
        results = {name: run_control(name) for name in CONTROLS}
        print("SUMMARY " + ", ".join(f"{n}={'CAUGHT' if r else 'NOT CAUGHT'}" for n, r in results.items()))
        sys.exit(1 if all(results.values()) else 0)
    if "--control" in sys.argv:
        at = sys.argv.index("--control")
        name = sys.argv[at + 1] if len(sys.argv) > at + 1 else ""
        if name not in CONTROLS:
            print(f"unknown control {name!r}; known: {', '.join(CONTROLS)}")
            sys.exit(2)
        sys.exit(run_control(name))
    unittest.main()
