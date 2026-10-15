#!/usr/bin/env python3
"""ERM B3 (dev-spec f01506d061f0): the people tool. Phase 1: the index reader and the resolver.

One test class per criterion this phase builds, named in each criterion's `verify.command`:

  ReadsTheIndexThenTheRecords           AC1  lib/people_index.py (phase 2: the per-row stale check)
  IdentityResolvesWithItsBasis          AC2  lib/people_resolve.py
  SharedIdentifiersAreAmbiguous         AC3  lib/people_resolve.py
  ThePrincipalIsDerived                 AC4  lib/people_resolve.py over the principal registry
  IntroductionChainReachesThePrincipal  AC5  lib/people_answers.py (phase 2)
  LastDiscussedUsesTheOneDefinition     AC6  lib/people_answers.py through lib/direct_contact.py
  OwnersAreDeclaredNeverInferred        AC7  lib/people_answers.py
  OpenItemsAreLinkedOrLabelled          AC8  lib/people_answers.py over the task capsule's lifecycle
  AnswersAreStructured                  AC11 vault/tools/tropo-people.py: --json, the one renderer, the exits
  UnresolvedQueueIsDefinedAndDeterministic  AC13 the unresolved queue
  AuditCoversEveryRecordKind            AC10 the audit
  BriefIsDeterministicAndScanned        AC9  the briefing: six answer objects, --as-of, boards/ only, scanned
  CorpusAndPortability                  AC12 the coverage map, the reference's 22 cases, the shipped grep, the 3.9 floor
  TheBuildStaysInItsSubstrate           AC14 static facts: the diff, no capsule, imported never copied, the tool record

Run a class:   PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_people_tool_f01506d061f0.py <Class> -v
Run a control: python3 -B vault/tools/tests/test_people_tool_f01506d061f0.py --control <name>
List them:     python3 -B vault/tools/tests/test_people_tool_f01506d061f0.py --list-controls

THE INDEX IS ALWAYS A REAL BUILD. Every fixture Studio is a scratch Studio built from this tree
(support_f015e652f0dc.ScratchStudio: its .tropo, tools, lib and capsules), with a folder of
vault/tools/tests/fixtures/people/ copied into its vault/files BEFORE its one index build, which
the Studio's own tropo-rebuild-index.py makes. No test writes the index in the reader's shape.
A test that must break the index (missing, unreadable, incomplete) breaks a copy of a real build
and restores it byte for byte.

INDEX BUILDS. A Studio is built once per process and reused by every test that does not change
it: `world` (read-only), `world-mutable` (the AC1 tests that edit a record, add an unindexed one
or break the index, each restoring what it changed), `registry-none`, `registry-two`,
`registry-seed-only`, `registry-archived`, one bare Studio in which the real minter registers a
founder (the fixture principal's shape is checked against it), one `world` Studio for the per-row
stale test (it refreshes a row through the indexer and is thrown away), `answers` (world/ with
answers/ on top, read-only) and `answers-mutable` (the AC8 test that edits the task capsule,
restoring it). Phase 3 adds `structured` (world/ and answers/, then records born through the real
minter and filled by hand, then a second full build), `queue` (world/, answers/ and queue/) and
`audit` (world/ with planted records). Phase 4 adds `chains` (world/ and chains/: Argus A212's AC5
fixtures A and B), `brief` (world/ and brief/), `brief-planted` (the same, with records built from
parts at run time), `scale-small` (world/ and 12 people from the scale generator) and `minted-now`
(world/, where the real minter writes a task and `open` is asked at once). The identity-tier pins
add one real index build with eight planted people (three of them the alias-folding pins of Metis
G152's review 1441: no build of their own). `brief-header` (world/ and brief/, three people whose
only contact-bearing datum is an identifier KEY) is the one build of the header-line pin. The whole
file: 21 builds.
One class alone:
ReadsTheIndexThenTheRecords 4, IdentityResolvesWithItsBasis 2, SharedIdentifiersAreAmbiguous 1,
ThePrincipalIsDerived 6, IntroductionChainReachesThePrincipal 3, LastDiscussedUsesTheOneDefinition 2,
OwnersAreDeclaredNeverInferred 1, OpenItemsAreLinkedOrLabelled 2, AnswersAreStructured 5,
UnresolvedQueueIsDefinedAndDeterministic 1, AuditCoversEveryRecordKind 2, BriefIsDeterministicAndScanned 3,
CorpusAndPortability 5, TheBuildStaysInItsSubstrate 0.

THE SCALE MEASUREMENT (AC12; bulk, never a gate, never run by the suite):
  python3 -B vault/tools/tests/test_people_tool_f01506d061f0.py --measure-scale [--people 2000] [--interactions 4000]

CONTROLS. A control removes one mechanism and must turn the class naming it red BY ASSERTION.
They run through support_f015e652f0dc's staged driver: the COMMITTED tip is checked out in a
throwaway worktree, the class must be green there unmutated, every edit is applied by an anchor
that must occur exactly once and must change the file, and the class is run again. The real tree
is never written, so it never needs restoring (SIGTERM included: the driver's cleanup runs on it).
Exit codes: 1 caught (the expected verdict), 0 missed, 2 could not aim or errored.

A library that is not built yet fails these tests by assertion (`_lib` names it), never by error.
"""
from __future__ import annotations

import ast
import atexit
import contextlib
import importlib
import importlib.util
import io
import itertools
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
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

from support_f015e652f0dc import ScratchStudio  # noqa: E402
from support_f015e652f0dc import control_main as _staged_control_main  # noqa: E402

TEST_REL = "vault/tools/tests/test_people_tool_f01506d061f0.py"
SPEC_UID = "f01506d061f0"
FIXTURES = TESTS / "fixtures" / "people"
SEED = ROOT / "vault" / "files" / "4b6e2c8a.md"
INDEX_LIB = TOOLS / "lib" / "people_index.py"
RESOLVE_LIB = TOOLS / "lib" / "people_resolve.py"
ANSWERS_LIB = TOOLS / "lib" / "people_answers.py"
INDEX_REL = Path("vault") / "00-index.sqlite"

FOUNDER = "fe0600000001"
PRIYA = "fe0100000001"

#: The reader's four record kinds (AC1: "person, company, interaction and task candidates").
KINDS = ("person", "company", "interaction", "task")


def _lib(name: str):
    """The library under test, or a failure BY ASSERTION naming it when it does not exist yet."""
    try:
        return importlib.import_module(f"lib.{name}")
    except ModuleNotFoundError as exc:
        if exc.name == f"lib.{name}":
            raise AssertionError(f"lib/{name}.py does not exist: the {name} library is not built yet") from None
        raise


def _index():
    return _lib("people_index")


def _resolve():
    return _lib("people_resolve")


# ---- fixture Studios -----------------------------------------------------------------------------
class PeopleStudio(ScratchStudio):
    """A ScratchStudio whose vault/files holds fixture folders (copied in order, a later one on top
    of an earlier one) BEFORE its one index build."""

    def __init__(self, folder, *, label: str | None = None, with_seed: bool = False,
                 planted: dict | None = None) -> None:
        """`planted`: file name -> text written beside the fixtures before the build (records the
        tests build from parts at run time, such as the audit's planted contact details)."""
        self.folders = (folder,) if isinstance(folder, str) else tuple(folder)
        self.with_seed = with_seed
        self.planted = dict(planted or {})
        self._seeded = False
        super().__init__(prefix=f"people-{label or '-'.join(self.folders)}-", strict=True)

    def rebuild_index(self) -> None:
        if not self._seeded:
            self._seeded = True
            files = self.root / "vault" / "files"
            for folder in self.folders:
                for path in sorted((FIXTURES / folder).glob("*.md")):
                    shutil.copy2(path, files / path.name)
            if self.with_seed:
                shutil.copy2(SEED, files / SEED.name)
            for name, text in self.planted.items():
                (files / name).write_text(text, encoding="utf-8")
        super().rebuild_index()

    @property
    def index(self) -> Path:
        return self.root / INDEX_REL

    def file_of(self, uid: str) -> Path:
        hits = [p for p in (self.root / "vault" / "files").glob(f"*{uid}.md")
                if p.name == f"{uid}.md" or p.name.endswith(f"-{uid}.md")]
        if len(hits) != 1:
            raise AssertionError(f"fixture file for {uid}: {hits}")
        return hits[0]


_STUDIOS: dict = {}


def studio(name: str) -> PeopleStudio:
    """Built once per process; read-only callers share it."""
    if name not in _STUDIOS:
        if name == "world-mutable":
            _STUDIOS[name] = PeopleStudio("world", label="world-mutable")
        elif name in ("answers", "answers-mutable"):
            _STUDIOS[name] = PeopleStudio(("world", "answers"), label=name)
        elif name == "queue":
            _STUDIOS[name] = PeopleStudio(("world", "answers", "queue"), label=name)
        elif name == "chains":
            _STUDIOS[name] = PeopleStudio(("world", "chains"), label=name)
        elif name == "registry-seed-only":
            _STUDIOS[name] = PeopleStudio(name, with_seed=True)
        else:
            _STUDIOS[name] = PeopleStudio(name)
    return _STUDIOS[name]


@atexit.register
def _close_studios() -> None:
    for built in _STUDIOS.values():
        with contextlib.suppress(Exception):
            built.close()


def index_rows(root: Path) -> list:
    """The test's own read of the index: (uid, type, status, state, fm_json) for every row."""
    con = sqlite3.connect(f"file:{root / INDEX_REL}?mode=ro", uri=True)
    try:
        return con.execute("SELECT uid, type, status, state, fm_json FROM entries").fetchall()
    finally:
        con.close()


def frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    return yaml.safe_load(text[4:].split("\n---\n", 1)[0])


def _spy_connect(statements: list, opened: list):
    real = sqlite3.connect

    def connect(*args, **kwargs):
        opened.append((args, kwargs))
        con = real(*args, **kwargs)
        con.set_trace_callback(statements.append)
        return con
    return connect


def _code_strings(tree: ast.AST) -> list:
    """Every string constant in a module that is not a docstring."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docstrings.add(id(body[0].value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def _called_names(tree: ast.AST) -> set:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                names.add(func.attr)
                if isinstance(func.value, ast.Name):
                    names.add(f"{func.value.id}.{func.attr}")
            elif isinstance(func, ast.Name):
                names.add(func.id)
    return names


def _parse(path: Path) -> ast.AST:
    if not path.is_file():
        raise AssertionError(f"{path.relative_to(ROOT)} does not exist yet")
    return ast.parse(path.read_text(encoding="utf-8"))


class _Preserve:
    """Restore a scratch-Studio file byte for byte (and its times), or remove one a test created."""

    def __init__(self, case: unittest.TestCase, path: Path) -> None:
        self.path = path
        self.existed = path.exists()
        if self.existed:
            self.data = path.read_bytes()
            st = path.stat()
            self.times = (st.st_atime_ns, st.st_mtime_ns)
        case.addCleanup(self.restore)

    def restore(self) -> None:
        for extra in (Path(str(self.path) + "-journal"), Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm")):
            if extra.exists() and self.path.suffix == ".sqlite":
                extra.unlink()
        if self.existed:
            self.path.write_bytes(self.data)
            os.utime(self.path, ns=self.times)
            if self.path.read_bytes() != self.data:
                raise AssertionError(f"{self.path} was not restored byte for byte")
        elif self.path.exists():
            self.path.unlink()


def _set_mtime(path: Path, ns: int) -> None:
    os.utime(path, ns=(ns, ns))


def _uids(records) -> set:
    return {r.uid for r in records}


def record(case: unittest.TestCase, corpus, uid: str):
    """A loaded record, or a failure BY ASSERTION naming the uid the reader did not load."""
    case.assertIn(uid, corpus.records, f"{uid} was not loaded")
    return corpus.records[uid]


def _match_uids(resolution) -> list:
    return [m.uid for m in resolution.matches]


# ==== AC1 ===========================================================================================
class ReadsTheIndexThenTheRecords(unittest.TestCase):
    """AC1: candidates come from the SQLite index (type and state), every assertion from the record
    file read through lib/governed_path and the real YAML loader; a stale record is read from disk
    and named; archived and superseded records are left out unless asked for, labelled; a merged
    party resolves to its survivor by one hop, a chain or a cycle is a named finding; interactions
    keep the uid they were recorded with; an unusable index is a named refusal (exit 3) with the
    refresh command; companies and interactions load as well as people."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.world = studio("world")
        cls.mutable = studio("world-mutable")

    # -- candidates come from the index ------------------------------------------------------------
    def test_candidates_come_from_an_index_query_opened_read_only(self):
        idx = _index()
        statements, opened = [], []
        with mock.patch.object(sqlite3, "connect", _spy_connect(statements, opened)):
            corpus = idx.load_corpus(self.world.root)
        self.assertIsInstance(corpus, idx.Corpus, f"not a corpus: {getattr(corpus, 'cause', corpus)}")
        self.assertTrue(opened, "the reader never opened the SQLite index")
        target = str(self.world.root / INDEX_REL)
        self.assertTrue(any(target in str(args[0]) and "mode=ro" in str(args[0]) for args, _kw in opened),
                        f"the index was not opened read-only: {opened}")
        selects = [s for s in statements
                   if re.search(r"\bFROM\s+entries\b", s, re.I) and re.search(r"\btype\s+IN\s*\(", s, re.I)
                   and re.search(r"\bstate\b", s)]
        self.assertTrue(selects, f"no SELECT over entries by type and state was run: {statements}")
        # the complete set the index holds, read by the test itself, against what the reader loaded:
        # by default every current row and the archived parties (merges resolve through them), and
        # the archived interactions and tasks only when asked for
        every = idx.load_corpus(self.world.root, include_archived=True)
        rows = index_rows(self.world.root)
        for kind in KINDS:
            current = {uid for uid, typ, _s, state, _fm in rows if typ == kind and state != "archived"}
            archived = {uid for uid, typ, _s, state, _fm in rows if typ == kind and state == "archived"}
            self.assertTrue(current, f"the fixture world has no current {kind} in the index")
            want = current | (archived if kind in ("person", "company") else set())
            got = {uid for uid, rec in corpus.records.items() if rec.type == kind}
            self.assertEqual(got, want, f"{kind}: loaded {sorted(got ^ want)} differently from the index")
            got_all = {uid for uid, rec in every.records.items() if rec.type == kind}
            self.assertEqual(got_all, current | archived, f"{kind} with include_archived: {sorted(got_all ^ (current | archived))}")
        self.assertNotIn("fe0400000004", corpus.records, "an archived task was read by default")
        self.assertIn("fe0400000004", every.records)

    def test_a_file_that_is_not_in_the_index_is_never_a_candidate(self):
        idx, res = _index(), _resolve()
        path = self.mutable.root / "vault" / "files" / "unindexed-ulla-fe0900000001.md"
        _Preserve(self, path)
        text = (FIXTURES / "world" / "ada-lindqvist-fe0500000004.md").read_text(encoding="utf-8")
        text = text.replace("fe0500000004", "fe0900000001").replace("Ada Lindqvist", "Ulla Unindexed")
        path.write_text(text, encoding="utf-8")
        statements, opened = [], []
        with mock.patch.object(sqlite3, "connect", _spy_connect(statements, opened)):
            corpus = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(corpus, idx.Corpus)
        self.assertNotIn("fe0900000001", corpus.records, "a file the index does not hold became a candidate")
        self.assertEqual(res.Resolver(corpus).resolve("Ulla Unindexed").status, res.NONE)
        self.assertTrue([s for s in statements
                         if re.search(r"\bFROM\s+entries\b", s, re.I) and re.search(r"\btype\s+IN\s*\(", s, re.I)],
                        "the candidates were not selected through the index")

    def test_every_assertion_is_read_from_the_record_file(self):
        idx = _index()
        corpus = idx.load_corpus(self.world.root)
        self.assertIsInstance(corpus, idx.Corpus)
        fm_json = {uid: json.loads(fmj) for uid, _t, _s, _st, fmj in index_rows(self.world.root)}
        for uid in (PRIYA, "fe0500000006", "fe0500000002", "fe0200000002", "fe0400000003", "fe0100000003"):
            rec = record(self, corpus, uid)
            path = self.world.root / rec.path
            self.assertTrue(path.is_file(), f"{uid}: {rec.path} is not the record's file")
            self.assertEqual(rec.fm, frontmatter(path), f"{uid}: the loaded frontmatter is not the file's")
        # the index's projection is not the record: it drops nested maps and flattens lists of maps
        self.assertNotIn("identifiers", fm_json[PRIYA], "the fixture no longer shows the index projection's loss")
        self.assertEqual(record(self, corpus, PRIYA).fm["identifiers"]["email_work"], "priya.anand@northfield.example")
        part = record(self, corpus, "fe0200000002").fm["participants"][0]
        self.assertIsInstance(part, dict, "a participant was read from the index projection, not the file")
        self.assertIsInstance(fm_json["fe0200000002"]["participants"][0], str)
        # slug-prefixed and bare names both resolve through governed_path
        self.assertTrue(record(self, corpus, "fe0500000006").path.endswith("mara-kvist-fe0500000006.md"))
        self.assertTrue(record(self, corpus, "fe0500000002").path.endswith("/fe0500000002.md"))
        self.assertEqual(record(self, corpus, "fe0500000002").fm["name"], "李明")

    def test_a_record_edited_after_indexing_is_read_from_disk_and_named_stale(self):
        idx, res = _index(), _resolve()
        path = self.mutable.file_of("fe0500000004")
        _Preserve(self, path)
        index_ns = self.mutable.index.stat().st_mtime_ns
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("aliases: []\n"), 1)
        path.write_text(text.replace("aliases: []\n", "aliases:\n- Countess Lindqvist\n"), encoding="utf-8")
        _set_mtime(path, index_ns + 5_000_000_000)
        corpus = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(corpus, idx.Corpus)
        self.assertEqual(record(self, corpus, "fe0500000004").fm.get("aliases"), ["Countess Lindqvist"],
                         "the record was not read as it is on disk")
        stale = [c for c in corpus.caveats if c.get("kind") == "index_stale" and c.get("uid") == "fe0500000004"]
        self.assertTrue(stale, f"no index_stale caveat names the edited record: {corpus.caveats}")
        self.assertIn("fe0500000004", stale[0]["path"])
        answer = res.Resolver(corpus).resolve("Countess Lindqvist")
        self.assertEqual((answer.status, _match_uids(answer)), (res.MATCH, ["fe0500000004"]))
        self.assertTrue([c for c in answer.caveats if c.get("kind") == "index_stale" and c.get("uid") == "fe0500000004"],
                        "the answer does not carry the stale caveat naming the record it used")
        # an unedited record carries no caveat
        self.assertFalse([c for c in corpus.caveats if c.get("kind") == "index_stale" and c.get("uid") == PRIYA])

    def test_a_selection_field_changed_on_disk_is_stale_whatever_the_file_time(self):
        idx = _index()
        index_ns = self.mutable.index.stat().st_mtime_ns
        # a typed column the index holds (status and state) ...
        path = self.mutable.file_of("fe0100000008")   # Bram Okafor
        _Preserve(self, path)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("status: active\nstate: active\n"), 1)
        path.write_text(text.replace("status: active\nstate: active\n", "status: archived\nstate: archived\n"),
                        encoding="utf-8")
        _set_mtime(path, index_ns - 60_000_000_000)   # older than the index: only the fields can tell
        # ... and a scalar the index projects into fm_json (the principal link)
        rook = self.mutable.file_of("fe0500000052")
        _Preserve(self, rook)
        text = rook.read_text(encoding="utf-8")
        self.assertEqual(text.count("principal_uid: fe0600000002\n"), 1)
        rook.write_text(text.replace("principal_uid: fe0600000002\n", "principal_uid: fe0600000001\n"), encoding="utf-8")
        _set_mtime(rook, index_ns - 60_000_000_000)
        corpus = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(corpus, idx.Corpus)
        rec = record(self, corpus, "fe0100000008")
        self.assertTrue(rec.archived, "the record was not read as archived from disk")
        self.assertNotIn("fe0100000008", _uids(corpus.persons), "an archived-on-disk record is still a current candidate")
        stale = [c for c in corpus.caveats if c.get("kind") == "index_stale" and c.get("uid") == "fe0100000008"]
        self.assertTrue(stale, "the index row's state disagrees with the file and no caveat names it")
        self.assertTrue(any("state" in r for r in stale[0]["reasons"]), stale[0])
        self.assertEqual(record(self, corpus, "fe0500000052").fm.get("principal_uid"), "fe0600000001")
        linked = [c for c in corpus.caveats if c.get("kind") == "index_stale" and c.get("uid") == "fe0500000052"]
        self.assertTrue(linked, "the index's principal_uid disagrees with the file and no caveat names it")
        self.assertTrue(any("principal_uid" in r for r in linked[0]["reasons"]), linked[0])
        self.assertFalse(any("modified after" in r for r in linked[0]["reasons"]), "the file time was not older")

    # -- archived and superseded --------------------------------------------------------------------
    def test_archived_and_superseded_are_left_out_by_default_and_brought_in_labelled(self):
        idx, res = _index(), _resolve()
        out_by_default = {"fe0500000040", "fe0500000041", "fe0500000011", "fe0500000013",
                          "fe0500000020", "fe0500000021", "fe0500000030", "fe0500000031"}
        corpus = idx.load_corpus(self.world.root)
        self.assertIsInstance(corpus, idx.Corpus)
        self.assertFalse(out_by_default & _uids(corpus.persons),
                         f"left in by default: {sorted(out_by_default & _uids(corpus.persons))}")
        self.assertIn("fe0500000042", _uids(corpus.persons))
        self.assertNotIn("fe0400000004", _uids(corpus.tasks), "an archived task is a default candidate")
        every = idx.load_corpus(self.world.root, include_archived=True)
        persons = {r.uid: r for r in every.persons}
        self.assertTrue(out_by_default <= set(persons), f"not brought in: {sorted(out_by_default - set(persons))}")
        self.assertTrue(persons["fe0500000040"].archived)
        self.assertIn("archived", persons["fe0500000040"].archived_reason)
        self.assertTrue(persons["fe0500000041"].archived, "superseded_by is not labelled")
        self.assertIn("superseded_by", persons["fe0500000041"].archived_reason)
        self.assertIn("fe0500000042", persons["fe0500000041"].archived_reason)
        self.assertFalse(persons["fe0500000042"].archived)
        self.assertIn("fe0400000004", _uids(every.tasks))
        # resolution follows the same rule
        ruth = res.Resolver(corpus).resolve("Ruth Okonkwo")
        self.assertEqual(ruth.status, res.NONE)
        self.assertEqual([e["uid"] for e in ruth.excluded], ["fe0500000040"], "the left-out record is not named")
        ruth_all = res.Resolver(every).resolve("Ruth Okonkwo")
        self.assertEqual((ruth_all.status, _match_uids(ruth_all)), (res.MATCH, ["fe0500000040"]))
        self.assertTrue(ruth_all.matches[0].archived, "brought in, but not labelled archived")
        sven = res.Resolver(corpus).resolve("Sven Aalto")
        self.assertEqual((sven.status, _match_uids(sven)), (res.MATCH, ["fe0500000042"]))
        sven_all = res.Resolver(every).resolve("Sven Aalto")
        self.assertEqual(sven_all.status, res.AMBIGUOUS)
        self.assertEqual(sorted(_match_uids(sven_all)), ["fe0500000041", "fe0500000042"])
        labelled = {m.uid: m for m in sven_all.matches}
        self.assertTrue(labelled["fe0500000041"].archived)
        self.assertIn("superseded_by", labelled["fe0500000041"].archived_reason)

    def test_company_interaction_and_task_records_are_loaded(self):
        idx, res = _index(), _resolve()
        corpus = idx.load_corpus(self.world.root)
        self.assertIsInstance(corpus, idx.Corpus)
        self.assertEqual(_uids(corpus.companies), {"fe0100000003", "fe0500000060"})
        ported = {f"fe02000000{n:02d}" for n in range(1, 21)}
        self.assertTrue(ported <= _uids(corpus.interactions), sorted(ported - _uids(corpus.interactions)))
        self.assertEqual(_uids(corpus.tasks), {"fe0400000001", "fe0400000002", "fe0400000003", "fe0400000005"})
        halden = res.Resolver(corpus).resolve("Halden")
        self.assertEqual((halden.status, _match_uids(halden)), (res.MATCH, ["fe0100000003"]))
        self.assertEqual(halden.matches[0].kind, "company")

    def test_interactions_keep_the_participant_uid_they_were_recorded_with(self):
        idx = _index()
        for include in (False, True):
            corpus = idx.load_corpus(self.world.root, include_archived=include)
            self.assertIsInstance(corpus, idx.Corpus)
            for uid, want in (("fe0700000001", ["fe0500000011", PRIYA]), ("fe0700000002", [PRIYA, "fe0500000010"])):
                participants = record(self, corpus, uid).fm.get("participants")
                self.assertIsInstance(participants, list)
                self.assertTrue(all(isinstance(p, dict) for p in participants), f"{uid}: participants are not mappings")
                self.assertEqual([p.get("party") for p in participants], want,
                                 f"{uid}: the participant uids are not the ones it was recorded with")

    # -- merged parties -----------------------------------------------------------------------------
    def test_a_merged_party_resolves_to_its_survivor_by_one_hop(self):
        idx, res = _index(), _resolve()
        corpus = idx.load_corpus(self.world.root)
        resolver = res.Resolver(corpus)
        by_uid = resolver.resolve("fe0500000011")
        self.assertEqual((by_uid.status, _match_uids(by_uid)), (res.MATCH, ["fe0500000010"]))
        self.assertEqual(by_uid.basis, "merged from Tilde Brand")
        self.assertEqual(by_uid.matches[0].sentence, "was Tilde Brand, merged into Tilde Brandt")
        self.assertEqual([m["uid"] for m in by_uid.matches[0].merged_from], ["fe0500000011"])
        old_name = resolver.resolve("Tilde Brand")
        self.assertEqual((old_name.status, _match_uids(old_name)), (res.MATCH, ["fe0500000010"]),
                         "the duplicate and its survivor are not one destination")
        self.assertEqual([m["uid"] for m in old_name.matches[0].merged_from], ["fe0500000011"],
                         "the old name's match carries no merged-from provenance")
        by_id = resolver.resolve("NF-CRM-0311")
        self.assertEqual((by_id.status, _match_uids(by_id)), (res.MATCH, ["fe0500000010"]))
        self.assertEqual(by_id.basis, "merged from Tilde Brand")
        partial = resolver.resolve("Tilde")
        self.assertEqual((partial.status, _match_uids(partial)), (res.MAYBE, ["fe0500000010"]))
        self.assertTrue(partial.basis.startswith("part of"), partial.basis)
        namesake = resolver.resolve("Ines Moreau")
        self.assertEqual(namesake.status, res.AMBIGUOUS, "the redirect hid an unrelated record with the name")
        self.assertEqual(sorted(_match_uids(namesake)), ["fe0500000012", "fe0500000014"])
        self.assertEqual(resolver.resolve("Inès Moreau").status, res.AMBIGUOUS)
        step = corpus.merge_target("fe0500000011")
        self.assertEqual((step.survivor, step.finding), ("fe0500000010", None))

    def test_a_chain_or_a_cycle_is_a_named_finding_never_a_loop(self):
        idx, res = _index(), _resolve()
        corpus = idx.load_corpus(self.world.root)
        resolver = res.Resolver(corpus)
        chain = resolver.resolve("fe0500000020")
        self.assertEqual(chain.status, res.REFUSED, "a two-hop chain was followed or hidden")
        self.assertEqual([f["kind"] for f in chain.findings], ["merge-chain"])
        self.assertEqual(chain.findings[0]["uids"], ["fe0500000020", "fe0500000021", "fe0500000022"])
        self.assertEqual(chain.refusal["code"], "merge-chain")
        self.assertEqual([f["kind"] for f in resolver.resolve("NF-CRM-0520").findings], ["merge-chain"])
        one_hop = resolver.resolve("fe0500000021")
        self.assertEqual((one_hop.status, _match_uids(one_hop)), (res.MATCH, ["fe0500000022"]))
        self.assertEqual(one_hop.basis, "merged from Pelle Arnason")
        cycle = resolver.resolve("Cato Lind")
        self.assertEqual(cycle.status, res.REFUSED)
        self.assertEqual([f["kind"] for f in cycle.findings], ["merge-cycle"])
        self.assertEqual(sorted(cycle.findings[0]["uids"]), ["fe0500000030", "fe0500000031"])
        both_sides = resolver.resolve("Cato")
        self.assertEqual((both_sides.status, [f["kind"] for f in both_sides.findings]), (res.REFUSED, ["merge-cycle"]),
                         "a cycle reached from both of its records is one finding")
        # the chain's start also matches by name beside its survivor: the dead end is not hidden
        both = resolver.resolve("Pell Arnason")
        self.assertNotEqual(both.status, res.MATCH)
        self.assertIn("merge-chain", [f["kind"] for f in both.findings])
        step = corpus.merge_target("fe0500000020")
        self.assertIsNone(step.survivor)
        self.assertEqual(step.finding["kind"], "merge-chain")

    # -- the index refuses by name --------------------------------------------------------------------
    def _assert_refused(self, result, code):
        idx = _index()
        self.assertIsInstance(result, idx.Refusal, f"not refused: {type(result).__name__}")
        self.assertEqual((result.status, result.code, result.exit_code), ("REFUSED", code, 3))
        self.assertIn("tropo-rebuild-index.py --apply", result.way_forward)
        self.assertTrue(result.cause.strip())

    def test_a_missing_index_is_a_named_refusal_never_a_walk(self):
        idx = _index()
        db = self.mutable.index
        _Preserve(self, db)
        away = db.with_name("00-index.sqlite.away")
        os.replace(db, away)
        self.addCleanup(lambda: away.exists() and os.replace(away, db))
        self._assert_refused(idx.load_corpus(self.mutable.root), "index-missing")

    def test_an_unreadable_index_is_a_named_refusal(self):
        idx = _index()
        db = self.mutable.index
        _Preserve(self, db)
        db.write_bytes(b"this is not a database, it only sits where the index should be\n" * 64)
        self._assert_refused(idx.load_corpus(self.mutable.root), "index-unreadable")

    def test_an_incomplete_index_is_a_named_refusal(self):
        idx = _index()
        db = self.mutable.index
        for statement in ("ALTER TABLE entries RENAME TO entries_gone",
                          "ALTER TABLE entries RENAME COLUMN fm_json TO fm_text",
                          "DELETE FROM entries"):
            with self.subTest(statement=statement):
                keep = _Preserve(self, db)
                try:
                    con = sqlite3.connect(str(db))
                    con.execute(statement)
                    con.commit()
                    con.close()
                    self._assert_refused(idx.load_corpus(self.mutable.root), "index-incomplete")
                finally:
                    keep.restore()   # each statement starts from the real build, also after a failure

    # -- the task lifecycle is the capsule's ----------------------------------------------------------
    def test_the_task_lifecycle_is_read_from_the_task_capsule(self):
        idx = _index()
        lm = _lib("lifecycle_machine")
        capsule = self.mutable.root / "vault" / "capsules" / "tropo-task.capsule.md"
        corpus = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(corpus, idx.Corpus)
        machine = lm.parse_capsule_lifecycle_machine(capsule)
        self.assertEqual(corpus.task_lifecycle.terminal, {s.value for s in machine.states if s.terminal})
        self.assertEqual(corpus.task_lifecycle.terminal, {"closed"})
        self.assertEqual(corpus.task_lifecycle.open, {"new", "accepted", "active"})
        self.assertEqual(tuple(corpus.task_lifecycle.states), lm.canonical_enum_for_field(capsule, "state")[0])
        # a Studio whose capsule declares another terminal status: the reader follows the capsule
        _Preserve(self, capsule)
        text = capsule.read_text(encoding="utf-8")
        anchor = "{value: accepted, label: Accepted, terminal: false}"
        self.assertEqual(text.count(anchor), 1)
        capsule.write_text(text.replace(anchor, "{value: accepted, label: Accepted, terminal: true}"), encoding="utf-8")
        edited = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(edited, idx.Corpus)
        self.assertEqual(edited.task_lifecycle.terminal, {"accepted", "closed"},
                         "the reader keeps its own status list instead of the capsule's")

    # -- the corpus is real records, and the shared code is imported ----------------------------------
    def test_the_corpus_is_ported_whole_and_passes_the_shipped_checks(self):
        names = sorted(p.name for p in (FIXTURES / "world").glob("fe0[1-4]*.md"))
        counts = {prefix: sum(1 for n in names if n.startswith(prefix)) for prefix in ("fe01", "fe02", "fe03", "fe04")}
        self.assertEqual(counts, {"fe01": 16, "fe02": 20, "fe03": 9, "fe04": 5}, "the reference world is not whole")
        person_checks, company_checks, interaction_checks = (
            _lib("person_checks"), _lib("company_checks"), _lib("interaction_checks"))
        for family in (person_checks.run_all_person_checks, company_checks.run_all_company_checks,
                       interaction_checks.run_all_interaction_checks):
            findings, n, defects = family(self.world.root)
            self.assertGreater(n, 0, f"{family.__name__} checked nothing")
            self.assertEqual(defects, 0, f"{family.__name__}: {[f for f in findings if f.startswith('[ERROR]')]}")

    def test_no_code_walks_the_files_for_candidates_and_the_shared_code_is_imported(self):
        for path in (INDEX_LIB, RESOLVE_LIB):
            tree = _parse(path)
            called = _called_names(tree)
            walking = called & {"glob", "rglob", "iterdir", "walk", "listdir", "scandir", "os.walk", "os.listdir",
                                "os.scandir", "glob.glob", "glob.iglob"}
            self.assertFalse(walking, f"{path.name} lists directories: {sorted(walking)}")
            literal = [s for s in _code_strings(tree) if "vault/files" in s]
            self.assertFalse(literal, f"{path.name} names vault/files in code: {literal}")
            defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
            copied = defined & {"resolve_governed_path", "split_frontmatter", "frontmatter_text",
                                "parse_capsule_lifecycle_machine", "canonical_enum_for_field", "direct_contact",
                                "scan", "_is_active_principal", "safe_load"}
            self.assertFalse(copied, f"{path.name} re-defines a shared function: {sorted(copied)}")
            fences = [s for s in _code_strings(tree) if s.startswith(("^---", "\\A---", "---\n"))]
            self.assertFalse(fences, f"{path.name} splits frontmatter itself: {fences}")
        tree = _parse(INDEX_LIB)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "lib":
                imported |= {a.name for a in node.names}
        self.assertTrue({"governed_path", "lifecycle_machine"} <= imported, imported)
        self.assertIn("resolve_governed_path", _called_names(tree))
        self.assertTrue({"connect", "sqlite3.connect"} & _called_names(tree))

    # -- phase 2, Part 00 (Talos T110's MR9): a file that now declares another type ----------------------
    def test_a_record_whose_file_now_declares_another_type(self):
        """Not a loaded type (a string, or not a type name at all, such as a list): left out, and the
        record-type-changed caveat names the uid, the path, what the index said and what the file says.
        Another LOADED type (person to company): kept under the type the file declares, read as it is
        on disk, and named stale by its type (the choice pinned here)."""
        idx = _index()
        path = self.mutable.file_of("fe0100000008")   # Bram Okafor, indexed as a person
        _Preserve(self, path)
        original = path.read_text(encoding="utf-8")
        self.assertEqual(original.count("type: person\n"), 1)
        older = self.mutable.index.stat().st_mtime_ns - 60_000_000_000
        for declared, written in (("note", "type: note\n"), (["person", "note"], "type:\n- person\n- note\n")):
            with self.subTest(declares=declared):
                path.write_text(original.replace("type: person\n", written), encoding="utf-8")
                _set_mtime(path, older)
                corpus = idx.load_corpus(self.mutable.root)
                self.assertIsInstance(corpus, idx.Corpus)
                self.assertNotIn("fe0100000008", corpus.records, f"a file declaring {declared!r} was kept")
                named = [c for c in corpus.caveats if c.get("kind") == "record-type-changed"
                         and c.get("uid") == "fe0100000008"]
                self.assertEqual(len(named), 1, f"the left-out record is not named: {corpus.caveats}")
                self.assertEqual((named[0].get("indexed_as"), named[0].get("declares")), ("person", declared))
                self.assertTrue(str(named[0].get("path")).endswith("fe0100000008.md"))
        path.write_text(original.replace("type: person\n", "type: company\n"), encoding="utf-8")
        _set_mtime(path, older)
        corpus = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(corpus, idx.Corpus)
        self.assertEqual(record(self, corpus, "fe0100000008").type, "company",
                         "a file that moved between two loaded types is not kept under the type it declares")
        self.assertIn("fe0100000008", _uids(corpus.companies))
        self.assertNotIn("fe0100000008", _uids(corpus.persons))
        stale = [c for c in corpus.caveats if c.get("kind") == "index_stale" and c.get("uid") == "fe0100000008"]
        self.assertTrue(stale and any(r.startswith("type ") for r in stale[0]["reasons"]), stale)

    # -- phase 2, Part 0: a row is stale by what the indexer derives from it now -----------------------
    def _row_stale(self, corpus, uid):
        return [c for c in corpus.stale_caveats([uid]) if c.get("kind") == "index_stale" and c.get("uid") == uid]

    def test_a_record_edited_before_another_row_is_refreshed_is_still_named_stale(self):
        """The defect the phase-1 check had: one database mtime moves with every single-row refresh,
        so after record B is refreshed the database is newer than record A's edited file. Decided per
        row instead: A's row is re-derived by the indexer's own reader and compared."""
        idx, res = _index(), _resolve()
        built = PeopleStudio("world", label="stale-per-row")
        self.addCleanup(built.close)
        path = built.file_of("fe0500000004")
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("aliases: []\n"), 1)
        path.write_text(text.replace("aliases: []\n", "aliases:\n- Countess Lindqvist\n"), encoding="utf-8")
        refresh = built.run("vault/tools/tropo-rebuild-index.py", "--apply", "--only", "fe0100000008", "--vault-path", ".")
        self.assertEqual(refresh.returncode, 0, (refresh.stdout + refresh.stderr)[-1200:])
        self.assertGreater(built.index.stat().st_mtime_ns, path.stat().st_mtime_ns,
                           "the single-row refresh did not leave the database newer than the edited file")
        corpus = idx.load_corpus(built.root)
        self.assertIsInstance(corpus, idx.Corpus)
        answer = res.Resolver(corpus).resolve("Countess Lindqvist")
        self.assertEqual((answer.status, _match_uids(answer)), (res.MATCH, ["fe0500000004"]))
        stale = [c for c in answer.caveats if c.get("kind") == "index_stale" and c.get("uid") == "fe0500000004"]
        self.assertTrue(stale, "a record edited before another row's refresh is not named stale")
        self.assertTrue(any("aliases" in r for r in stale[0]["reasons"]), stale[0])
        self.assertFalse(self._row_stale(corpus, "fe0100000008"), "the freshly refreshed row is named stale")

    def test_a_row_equal_to_what_the_indexer_derives_is_never_named_stale(self):
        idx = _index()
        corpus = idx.load_corpus(self.world.root, include_archived=True)
        self.assertIsInstance(corpus, idx.Corpus)
        uids = sorted(corpus.records)
        indexed = {row[0] for row in index_rows(self.world.root) if row[1] in KINDS + ("principal",)}
        self.assertEqual(set(uids), indexed, "the test does not check every row the reader loads")
        self.assertEqual(corpus.stale_caveats(uids), [], "a freshly built row reads as stale")

    def test_a_file_touched_after_indexing_with_its_row_unchanged_is_not_stale(self):
        """Orpheus O44's walk, reproduced (Talos T110's design error, his word): the real minter writes
        a task's file just AFTER its own index step, so the file is newer than the database while its
        row is exactly what the indexer derives. A file touched after indexing is re-derived at load;
        when its row is equal it is current, never stale. (The phase-1 database-wide mtime reason
        named it stale; it is now a doubt-only fallback, the next test.)"""
        idx = _index()
        path = self.mutable.file_of("fe0100000006")          # Wen Castellanos, content unchanged
        _Preserve(self, path)
        _set_mtime(path, self.mutable.index.stat().st_mtime_ns + 5_000_000_000)
        corpus = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(corpus, idx.Corpus)
        self.assertFalse([c for c in corpus.caveats if c.get("kind") == "index_stale" and c.get("uid") == WEN],
                         "a file touched after indexing, its row unchanged, is named stale at load")
        self.assertEqual(self._row_stale(corpus, WEN), [])
        # the case Orpheus met: a task minted by the real writer, asked about at once
        built = PeopleStudio("world", label="minted-now")
        self.addCleanup(built.close)
        minted = built.run("vault/tools/tropo-mint-id.py", "--type", "task", "--author", "fixture",
                           "--title", "Call Gerrit Valdez about the prospect list")
        self.assertEqual(minted.returncode, 0, minted.stderr[-800:])
        uid = minted.stdout.strip()
        proc = run_tool(built, "open", "Gerrit Valdez", "--json")
        answer = json.loads(proc.stdout)
        self.assertIn(uid, [t["task"] for t in answer["found_by_name"]], "the minted task is not found")
        self.assertFalse([c for c in answer["caveats"] if c.get("kind") == "index_stale" and c.get("uid") == uid],
                         "the task the real minter just wrote is named stale")

    def test_the_mtime_reason_stands_only_when_the_row_cannot_be_derived(self):
        """The doubt fallback: when the indexer cannot be loaded, a row cannot be re-derived, so it is
        not proven current: stale, and a file touched after indexing also carries the mtime reason."""
        idx = _index()
        path = self.mutable.file_of("fe0100000006")
        _Preserve(self, path)
        _set_mtime(path, self.mutable.index.stat().st_mtime_ns + 5_000_000_000)
        with mock.patch.object(idx, "_indexer_module", return_value=(None, "simulated: the indexer did not load")):
            corpus = idx.load_corpus(self.mutable.root)
            self.assertIsInstance(corpus, idx.Corpus)
            touched = self._row_stale(corpus, WEN)
            untouched = self._row_stale(corpus, PRIYA)
        self.assertTrue(touched, "a touched row that cannot be re-derived is not named stale")
        reasons = touched[0]["reasons"]
        self.assertTrue(any("could not be re-derived" in r for r in reasons), reasons)
        self.assertIn("the file was modified after the index was built", reasons)
        self.assertTrue(untouched, "an untouched row that cannot be re-derived is proven current")
        self.assertNotIn("the file was modified after the index was built", untouched[0]["reasons"])

    def test_a_removed_key_a_changed_key_and_a_moved_file_each_name_the_row_stale(self):
        idx = _index()
        files = self.mutable.root / "vault" / "files"
        older = self.mutable.index.stat().st_mtime_ns - 60_000_000_000   # only the row comparison can tell
        removed = self.mutable.file_of("fe0100000014")      # Gerrit Valdez: drop not_to_be_confused_with
        _Preserve(self, removed)
        text = removed.read_text(encoding="utf-8")
        self.assertEqual(text.count("not_to_be_confused_with:\n- Garrit Vandenberg\n"), 1)
        removed.write_text(text.replace("not_to_be_confused_with:\n- Garrit Vandenberg\n", ""), encoding="utf-8")
        _set_mtime(removed, older)
        changed = self.mutable.file_of("fe0100000009")      # Lucia Fenn: a changed description
        _Preserve(self, changed)
        text = changed.read_text(encoding="utf-8")
        self.assertEqual(text.count("description: A Northfield director.\n"), 1)
        changed.write_text(text.replace("description: A Northfield director.\n",
                                        "description: A Northfield director and its chair.\n"), encoding="utf-8")
        _set_mtime(changed, older)
        moved_from = files / "jose-garcia-fe0500000001.md"
        moved_to = files / "jose-garcia-moved-fe0500000001.md"
        self.assertTrue(moved_from.is_file())
        os.replace(moved_from, moved_to)
        self.addCleanup(lambda: moved_to.exists() and os.replace(moved_to, moved_from))
        _set_mtime(moved_to, older)
        corpus = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(corpus, idx.Corpus)
        for uid, word in (("fe0100000014", "not_to_be_confused_with"), ("fe0100000009", "description"),
                          ("fe0500000001", "moved")):
            with self.subTest(uid=uid):
                stale = self._row_stale(corpus, uid)
                self.assertTrue(stale, f"{uid}: the row no longer derived from its file is not named stale")
                self.assertTrue(any(word in r for r in stale[0]["reasons"]), stale[0])
        self.assertEqual(record(self, corpus, "fe0500000001").fm.get("name"), "José García")

    def test_a_body_only_edit_is_not_seen_and_no_answer_reads_the_body(self):
        """DOCUMENTED: the index row holds the frontmatter, so a body-only edit changes no row the
        indexer derives and is not named stale. That is safe only because nothing an answer asserts
        comes from a record's body: the resolver and the answers never read `.body`. Phase 3: the ONE
        permitted reader is the audit (AC10 scans the text of tasks), which reads the body as loaded
        from the file now, never from the index, so the row check's blindness cannot touch it."""
        idx = _index()
        path = self.mutable.file_of("fe0100000006")         # Wen Castellanos
        _Preserve(self, path)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("\n## Who\n"), 1)
        path.write_text(text.replace("\n## Who\n", "\n## Who\nA new line in the body only.\n"), encoding="utf-8")
        _set_mtime(path, self.mutable.index.stat().st_mtime_ns - 60_000_000_000)
        corpus = idx.load_corpus(self.mutable.root)
        self.assertIsInstance(corpus, idx.Corpus)
        self.assertEqual(self._row_stale(corpus, "fe0100000006"), [], "a body-only edit is now seen: update the doc")
        for path, permitted in ((RESOLVE_LIB, set()), (ANSWERS_LIB, {"audit"})):
            readers = {f.name for f in ast.walk(_parse(path)) if isinstance(f, ast.FunctionDef)
                       and any(isinstance(n, ast.Attribute) and n.attr == "body" for n in ast.walk(f))}
            self.assertLessEqual(readers, permitted, f"{path.name}: {sorted(readers - permitted)} read a record body")
        module_level = [n.lineno for n in _parse(ANSWERS_LIB).body if not isinstance(n, (ast.FunctionDef, ast.ClassDef))
                        and any(isinstance(m, ast.Attribute) and m.attr == "body" for m in ast.walk(n))]
        self.assertEqual(module_level, [])

    def test_no_answer_reads_fm_json_beyond_candidate_selection(self):
        """fm_json is a lossy projection (phase 1's finding): it serves candidate selection and the
        stale check only. Every function that touches it is named here; the resolver and the answers
        touch it nowhere."""
        allowed = {INDEX_LIB: {"_candidate_rows", "_capsule_rows", "_projection", "_stale_reasons",
                               "_task_lifecycle", "load_corpus", "_row_differences", "_check_row"},
                   RESOLVE_LIB: set(), ANSWERS_LIB: set()}
        watched = ("fm_json", "_projection", "_index_rows")
        for path, permitted in allowed.items():
            tree = _parse(path)
            users = set()
            for func in ast.walk(tree):
                if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for node in ast.walk(func):
                    names = []
                    if isinstance(node, ast.Name):
                        names.append(node.id)
                    elif isinstance(node, ast.Attribute):
                        names.append(node.attr)
                    elif isinstance(node, ast.arg):
                        names.append(node.arg)
                    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                        names.extend(w for w in watched if w in node.value)
                    if any(name in watched for name in names):
                        users.add(func.name)
                        break
            self.assertTrue(users <= permitted, f"{path.name}: {sorted(users - permitted)} read fm_json beyond "
                                                f"candidate selection (permitted: {sorted(permitted)})")
        module_level = [n for n in _parse(ANSWERS_LIB).body if "fm_json" in ast.dump(n)]
        self.assertEqual(module_level, [])

    def test_every_refusal_code_is_in_the_one_table(self):
        """Talos T110's ruling 4: the refusal codes, accepted, listed in one table with their exits."""
        idx = _index()
        self.assertEqual(dict(idx.REFUSALS) if hasattr(idx, "REFUSALS") else None, {
            "index-missing": 3, "index-unreadable": 3, "index-incomplete": 3,
            "task-lifecycle-unavailable": 3,
            "query-has-no-letters": 1, "merge-chain": 1, "merge-cycle": 1, "merge-target-invalid": 1,
            "no-human-principal": 1, "principal-has-no-person-record": 1, "party-is-the-principal": 1,
            "usage": 2, "not-built": 2,
            # phase 4, AC9: the briefing's two refusals (a destination outside boards/ is the caller's
            # usage; a briefing that would hold a contact detail could not be given)
            "out-not-contained": 2, "brief-holds-contact-detail": 1})
        used = set()
        for path in (INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB) + ((TOOL,) if TOOL.is_file() else ()):
            tree = _parse(path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) in (
                        "_refusal", "refusal") and node.args and isinstance(node.args[0], ast.Constant):
                    used.add(node.args[0].value)
        self.assertTrue(used, "no refusal call was found")
        self.assertLessEqual(used, set(idx.REFUSALS), f"refusals outside the table: {sorted(used - set(idx.REFUSALS))}")


# ==== AC2 ===========================================================================================
class IdentityResolvesWithItsBasis(unittest.TestCase):
    """AC2: uid; any identifier; exact name or alias; `Last, First`; a unique partial name is MAYBE
    `part of`, never MATCH; a close spelling is MAYBE `close to`. States are exactly MATCH, MAYBE,
    AMBIGUOUS and NONE, each answer carries its basis; Unicode folding; an all-symbol query is a named
    refusal; a non-Latin name is compared as its folded text. The resolver never prints."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.world = studio("world")
        # Real records and a real index; each pin selects its stated candidate set after load.
        template = frontmatter(FIXTURES / "world" / "mara-quist-fe0500000005.md")
        planted = {}
        # 6 to 8: the alias-folding pins (Metis G152's review 1441). Spelled with escapes so no editor can normalize them: a
        # PRECOMPOSED accent, an accent and a diaeresis on later tokens, and a COMPATIBILITY form (a fullwidth capital) that only NFKD maps
        # to a plain letter. No name here is accented, so only the ALIAS comparison can match the plain query.
        for number, name, aliases in ((1, "Alex", []), (2, "Alex Benton", []),
                                      (3, "Benton, Alex", []),
                                      (4, "Robin Vale", ["Benton, Alex"]), (5, "Alex", []),
                                      (6, "Rowan Probe", ["José"]), (7, "Sable Probe", ["Zoë Näsman"]),
                                      (8, "Wren Probe", ["Ａlex Fold"])):
            uid = f"fe0c0000000{number}"
            fm = dict(template, uid=uid, principal=uid, title=name, name=name, aliases=aliases,
                      identifiers={}, identifier_sources={}, description="Identity tier fixture.")
            planted[f"{uid}.md"] = "---\n" + yaml.safe_dump(fm, allow_unicode=True) + "---\n"
        cls.tiers = PeopleStudio("world", label="identity-tiers", planted=planted)
        cls.addClassCleanup(cls.tiers.close)

    def tier_resolver(self, *numbers):
        idx, res = _index(), _resolve()
        corpus = idx.load_corpus(self.tiers.root)
        self.assertIsInstance(corpus, idx.Corpus)
        wanted = {f"fe0c0000000{number}" for number in numbers}
        self.assertTrue(wanted <= set(corpus.records))
        corpus.records = {uid: rec for uid, rec in corpus.records.items() if uid in wanted}
        return res.Resolver(corpus)

    def resolver(self):
        idx, res = _index(), _resolve()
        corpus = idx.load_corpus(self.world.root)
        self.assertIsInstance(corpus, idx.Corpus)
        return res, res.Resolver(corpus)

    def test_the_states_are_exactly_four_and_each_carries_its_basis(self):
        res, resolver = self.resolver()
        self.assertEqual(tuple(res.STATES), ("MATCH", "MAYBE", "AMBIGUOUS", "NONE"))
        cases = {
            "Gerrit Valdez": (res.MATCH, ["fe0100000014"], "name"),
            "Garrit Valdez": (res.MATCH, ["fe0100000014"], 'alias "Garrit Valdez"'),
            "Valdez": (res.MAYBE, ["fe0100000014"], 'part of "Gerrit Valdez"'),
            "Gerit Valdez": (res.MAYBE, ["fe0100000014"], 'close to "Gerrit Valdez"'),
        }
        for query, (status, uids, basis) in cases.items():
            with self.subTest(query=query):
                answer = resolver.resolve(query)
                self.assertEqual((answer.status, _match_uids(answer), answer.basis), (status, uids, basis))
                self.assertTrue(all(m.basis for m in answer.matches))
        garrit = resolver.resolve("Garrit")
        self.assertEqual(garrit.status, res.AMBIGUOUS)
        self.assertEqual(sorted(_match_uids(garrit)), ["fe0100000014", "fe0100000015"])
        none = resolver.resolve("Hanna Keller")
        self.assertEqual((none.status, none.matches), (res.NONE, []))
        self.assertTrue(none.basis)
        notes = [m.not_to_be_confused_with for m in resolver.resolve("Garrit Valdez").matches]
        self.assertEqual(notes, [["Garrit Vandenberg"]])

    def test_exact_alex_beats_a_partial_on_another_destination(self):
        answer = self.tier_resolver(1, 2).resolve("Alex")
        self.assertEqual((answer.status, _match_uids(answer), answer.basis),
                         ("MATCH", ["fe0c00000001"], "name"))
        self.assertEqual([m.basis for m in answer.matches], ["name"])
        self.assertEqual(answer.caveats, [], "a lower tier is not a caveat")
        # Retain the former flag pin's alias fixture, now under the settled tier order.
        _res, resolver = self.resolver()
        priya = resolver.resolve("Priya")
        self.assertEqual((priya.status, _match_uids(priya), priya.basis),
                         ("MATCH", [PRIYA], 'alias "Priya"'))

    def test_exact_name_or_alias_beats_last_first(self):
        for number, basis in ((3, "name"), (4, 'alias "Benton, Alex"')):
            with self.subTest(exact=number):
                answer = self.tier_resolver(2, number).resolve("Benton, Alex")
                self.assertEqual((answer.status, _match_uids(answer), answer.basis),
                                 ("MATCH", [f"fe0c0000000{number}"], basis))
                self.assertEqual([m.basis for m in answer.matches], [basis])
                self.assertEqual(answer.caveats, [], "a lower tier is not a caveat")

    def test_two_exact_alex_destinations_are_ambiguous(self):
        answer = self.tier_resolver(1, 5).resolve("Alex")
        self.assertEqual((answer.status, _match_uids(answer), answer.basis),
                         ("AMBIGUOUS", ["fe0c00000001", "fe0c00000005"], "name"))
        self.assertEqual([m.basis for m in answer.matches], ["name", "name"])

    def test_last_first_alone_matches_with_its_basis(self):
        answer = self.tier_resolver(2).resolve("Benton, Alex")
        self.assertEqual((answer.status, _match_uids(answer), answer.basis),
                         ("MATCH", ["fe0c00000002"], "Last, First"))
        self.assertEqual([m.basis for m in answer.matches], ["Last, First"])

    def test_partial_alone_is_maybe_part_of(self):
        answer = self.tier_resolver(2).resolve("Benton")
        self.assertEqual((answer.status, _match_uids(answer), answer.basis),
                         ("MAYBE", ["fe0c00000002"], 'part of "Alex Benton"'))
        self.assertEqual([m.basis for m in answer.matches], ['part of "Alex Benton"'])

    def test_close_spelling_alone_is_maybe_close_to(self):
        answer = self.tier_resolver(2).resolve("Bentonx")
        self.assertEqual((answer.status, _match_uids(answer), answer.basis),
                         ("MAYBE", ["fe0c00000002"], 'close to "Alex Benton"'))
        self.assertEqual([m.basis for m in answer.matches], ['close to "Alex Benton"'])

    def test_a_known_limit_virama_and_thai_tone_marks_fold_together(self):
        """DOCUMENTS A LIMIT, not a guarantee (Talos T110's ruling 5): the fold drops nonspacing marks,
        as AC2 says, so two names that differ only by an Indic virama or a Thai tone mark compare equal.
        The corpus README names the limit; if the fold changes, this test and the README change with it."""
        res, _resolver = self.resolver()
        for left, right in (("अन्ना", "अनना"), ("แม่", "แม")):
            with self.subTest(left=left, right=right):
                self.assertNotEqual(left, right)
                self.assertEqual(res.fold(left), res.fold(right))
                self.assertTrue(res.fold(left), "a non-Latin name folded to nothing")
        readme = (FIXTURES / "README.md").read_text(encoding="utf-8")
        self.assertIn("virama", readme)
        self.assertIn("tone mark", readme)

    def test_the_comparison_order(self):
        res, resolver = self.resolver()
        uid_first = resolver.resolve("fe0100000010")
        self.assertEqual((uid_first.status, _match_uids(uid_first), uid_first.basis), (res.MATCH, ["fe0100000010"], "uid"),
                         "an identifier value beat the uid")
        key_first = resolver.resolve("oda.brekke")
        self.assertEqual((key_first.status, _match_uids(key_first)), (res.MATCH, ["fe0500000050"]))
        self.assertEqual(key_first.basis, "identifier chat_handle", "a name beat the identifier")
        self.assertEqual(key_first.matches[0].identifier["issuer"], "northfield-chat")
        self.assertEqual(key_first.matches[0].identifier["source"], "fe0300000010")
        exact_first = resolver.resolve("Wen Castelanos")
        self.assertEqual((exact_first.status, exact_first.basis), (res.MATCH, 'alias "Wen Castelanos"'))
        part_before_close = resolver.resolve("Castelanos")
        self.assertEqual((part_before_close.status, part_before_close.basis), (res.MAYBE, 'part of "Wen Castelanos"'))
        last_first = resolver.resolve("Lindqvist, Ada")
        self.assertEqual((last_first.status, _match_uids(last_first), last_first.basis),
                         (res.MATCH, ["fe0500000004"], "Last, First"))
        by_mail = resolver.resolve("WEN.CASTELLANOS@halden-capital.example")
        self.assertEqual((by_mail.status, _match_uids(by_mail), by_mail.basis),
                         (res.MATCH, ["fe0100000006"], "identifier email_work"))
        by_guid = resolver.resolve("36133d1b-3422-57cb-99a5-31b966018774")
        self.assertEqual((by_guid.status, _match_uids(by_guid), by_guid.basis),
                         (res.MATCH, ["fe0100000012"], "identifier m365_person_id"))

    def test_jules_is_maybe_because_another_jules_has_no_record(self):
        res, resolver = self.resolver()
        named = [p for p in record(self, resolver.corpus, "fe0200000019").fm["participants"]
                 if p.get("name") == "Jules Fagerberg"]
        self.assertEqual([p.get("party") for p in named], [None], "the record-less namesake is not in the fixture")
        jules = resolver.resolve("Jules")
        self.assertEqual(jules.status, res.MAYBE, "a first name that is part of an unrecorded person answered as a match")
        self.assertEqual(_match_uids(jules), ["fe0100000016"])
        self.assertEqual(jules.basis, 'part of "Jules Fagerlund"')
        for query, uid in (("Valdez", "fe0100000014"), ("Fenn", "fe0100000009"), ("Okafor", "fe0100000008")):
            with self.subTest(query=query):
                answer = resolver.resolve(query)
                self.assertEqual((answer.status, _match_uids(answer)), (res.MAYBE, [uid]))
                self.assertTrue(answer.basis.startswith("part of"))
        self.assertEqual(resolver.resolve("Jules Fagerlund").status, res.MATCH)

    def test_names_are_folded_for_comparison_only(self):
        res, resolver = self.resolver()
        for query in ("Jose Garcia", "JOSÉ GARCÍA", "José García", "jose  garcia"):
            with self.subTest(query=query):
                answer = resolver.resolve(query)
                self.assertEqual((answer.status, _match_uids(answer), answer.basis), (res.MATCH, ["fe0500000001"], "name"))
        self.assertEqual(record(self, resolver.corpus, "fe0500000001").fm["name"], "José García", "the stored name changed")
        self.assertEqual([m.name for m in resolver.resolve("José García").matches], ["José García"])
        self.assertEqual(resolver.resolve("Garcia").status, res.MAYBE)
        self.assertEqual(res.fold("José García"), res.fold("Jose Garcia"))

    def test_an_alias_is_folded_like_a_name_so_an_accented_alias_matches_its_plain_query(self):
        """Metis G152's review 1441 (Argus 2637): removing the Unicode folding for ALIASES only, with case, punctuation and whitespace
        handling kept, still passed all 15 tests of this class. The name pin above puts the accent on a NAME; an alias is compared in a
        different place (`is_name` False), so nothing pinned that its accent is folded too. Each alias here is accented or a compatibility
        form that only folding maps to the plain query, on records whose NAMES are plain: the answer must be a MATCH on the alias tier, with
        the alias as written as its basis, and the stored alias is not changed. Without the folding the same queries are MAYBE or NONE."""
        res = _resolve()
        cases = (("fe0c00000006", "jose", "José"), ("fe0c00000006", "JOSE", "José"),
                 ("fe0c00000007", "zoe nasman", "Zoë Näsman"), ("fe0c00000008", "alex fold", "Ａlex Fold"))
        for uid, query, alias in cases:
            with self.subTest(query=query, alias=alias):
                resolver = self.tier_resolver(int(uid[-1]))
                answer = resolver.resolve(query)
                self.assertEqual((answer.status, _match_uids(answer), answer.basis), (res.MATCH, [uid], f'alias "{alias}"'))
                self.assertEqual(record(self, resolver.corpus, uid).fm["aliases"], [alias], "the stored alias changed")

    def test_a_non_latin_name_is_compared_as_its_folded_text(self):
        res, resolver = self.resolver()
        self.assertEqual(res.fold("李明"), "李明")
        self.assertNotEqual(res.fold("李明"), res.fold("王芳"))
        for query, uid in (("李明", "fe0500000002"), ("王芳", "fe0500000003"), ("Li Ming", "fe0500000002")):
            with self.subTest(query=query):
                answer = resolver.resolve(query)
                self.assertEqual((answer.status, _match_uids(answer)), (res.MATCH, [uid]))
        self.assertEqual(resolver.resolve("李").status, res.NONE, "a non-Latin query matched an unrelated name")

    def test_an_all_symbol_query_is_a_named_refusal(self):
        res, resolver = self.resolver()
        for query in ("!!! ---", "@#$%", "  ", "…"):
            with self.subTest(query=query):
                answer = resolver.resolve(query)
                self.assertEqual(answer.status, res.REFUSED, f"{query!r} answered {answer.status}")
                self.assertEqual(answer.refusal["code"], "query-has-no-letters")
                self.assertTrue(answer.refusal["cause"] and answer.refusal["way_forward"])

    def test_a_single_token_typo_is_maybe_close_to(self):
        res, resolver = self.resolver()
        typo = resolver.resolve("Valdes")
        self.assertEqual((typo.status, _match_uids(typo)), (res.MAYBE, ["fe0100000014"]))
        self.assertTrue(typo.basis.startswith("close to"), typo.basis)
        self.assertEqual(resolver.resolve("Castellanoz").status, res.MAYBE)

    def test_the_resolution_is_a_structured_object_and_the_resolver_never_prints(self):
        res, resolver = self.resolver()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            answers = [resolver.resolve(q) for q in ("Gerrit Valdez", "Valdez", "Garrit", "nobody here", "!!!", "me")]
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""), "the resolver printed")
        for answer in answers:
            data = json.loads(json.dumps(answer.to_dict()))
            self.assertTrue({"status", "query", "basis", "matches", "shared_identifiers", "findings", "caveats",
                             "excluded", "refusal"} <= set(data), sorted(data))
            for match in data["matches"]:
                self.assertTrue({"uid", "name", "kind", "basis"} <= set(match))
        tree = _parse(RESOLVE_LIB)
        self.assertFalse(_called_names(tree) & {"print", "sys.stdout.write", "sys.stderr.write", "write"},
                         "the resolver library writes output")
        self.assertFalse([s for s in _code_strings(tree) if s in ("stdout", "stderr")])


# ==== AC3 ===========================================================================================
class SharedIdentifiersAreAmbiguous(unittest.TestCase):
    """AC3: an identifier value held by two records answers AMBIGUOUS for either of them, whether the
    query was the identifier, either name or an alias, naming the other record and the shared key and
    its source; the map covers every key; a value in another case or inside a list still collides."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.world = studio("world")

    def resolver(self):
        idx, res = _index(), _resolve()
        corpus = idx.load_corpus(self.world.root)
        self.assertIsInstance(corpus, idx.Corpus)
        return res, res.Resolver(corpus)

    def _assert_shared(self, answer, uids, key, value):
        res = _resolve()
        self.assertEqual(answer.status, res.AMBIGUOUS, f"{answer.query!r} answered {answer.status}")
        self.assertEqual(sorted(_match_uids(answer)), sorted(uids))
        shared = [s for s in answer.shared_identifiers if s["key"] == key]
        self.assertEqual(len(shared), 1, answer.shared_identifiers)
        self.assertEqual(shared[0]["value"], value)
        holders = {h["uid"]: h for h in shared[0]["holders"]}
        self.assertEqual(sorted(holders), sorted(uids))
        for holder in holders.values():
            self.assertEqual(holder["source"], "fe0300000010")
            self.assertTrue(holder["issuer"])

    def test_a_list_valued_duplicate_in_another_case_by_key_name_and_alias(self):
        res, resolver = self.resolver()
        for query in ("DIR-7781", "dir-7781", " Dir-7781 ", "Mara Quist", "Mara Kvist", "M. Quist"):
            with self.subTest(query=query):
                self._assert_shared(resolver.resolve(query), ["fe0500000005", "fe0500000006"], "directory_id", "dir-7781")
        quist = resolver.resolve("Mara Quist")
        others = [m.basis for m in quist.matches if m.uid == "fe0500000006"]
        self.assertEqual(len(others), 1, "the other record is not named")
        self.assertIn("directory_id", others[0], "the other record is not named with the shared key")

    def test_an_upper_case_duplicate_by_key_and_by_each_name(self):
        res, resolver = self.resolver()
        for query in ("nils.berg@lakeshore-ventures.example", "Nils Berg", "Nils Bergh"):
            with self.subTest(query=query):
                answer = resolver.resolve(query)
                self.assertEqual(answer.status, res.AMBIGUOUS)
                self.assertEqual(sorted(_match_uids(answer)), ["fe0500000007", "fe0500000008"])
                self.assertEqual([s["key"] for s in answer.shared_identifiers], ["email_work"])

    def test_partial_and_close_queries_keep_the_basis_but_shared_identifiers_are_ambiguous(self):
        _res, resolver = self.resolver()
        for query, basis in (("Quist", 'part of "Mara Quist"'), ("Quistx", 'close to "Mara Quist"')):
            with self.subTest(query=query):
                answer = resolver.resolve(query)
                self._assert_shared(answer, ["fe0500000005", "fe0500000006"], "directory_id", "dir-7781")
                self.assertEqual(answer.basis, basis)
                self.assertEqual({m.uid: m.basis for m in answer.matches}, {
                    "fe0500000005": basis,
                    "fe0500000006": "shares identifier directory_id with Mara Quist"})

    def test_the_identifier_map_covers_every_key_of_every_record(self):
        res, resolver = self.resolver()
        keys = set()
        for rec in resolver.corpus.records.values():
            if rec.type in ("person", "company"):
                keys |= set((rec.fm.get("identifiers") or {}).keys())
        self.assertTrue({"m365_person_id", "email_work", "email_domain", "crm_id", "directory_id", "chat_handle",
                         "legacy_id"} <= keys)
        self.assertEqual(resolver.identifier_keys(), keys, "the identifier map does not cover every key")
        crm = resolver.resolve("nf-crm-0042")
        self.assertEqual((crm.status, _match_uids(crm), crm.basis), (res.MATCH, ["fe0500000001"], "identifier crm_id"))
        domain = resolver.resolve("halden-capital.example")
        self.assertEqual((domain.status, _match_uids(domain)), (res.MATCH, ["fe0100000003"]))

    def test_a_record_with_no_shared_identifier_still_matches(self):
        res, resolver = self.resolver()
        for query, uid in (("Wen Castellanos", "fe0100000006"), ("Tilde Brand", "fe0500000010"),
                           ("8c8786c3-2eca-552b-9166-ad3d69638a41", PRIYA)):
            with self.subTest(query=query):
                answer = resolver.resolve(query)
                self.assertEqual((answer.status, _match_uids(answer), answer.shared_identifiers), (res.MATCH, [uid], []))


# ==== AC4 ===========================================================================================
class ThePrincipalIsDerived(unittest.TestCase):
    """AC4: 'me' resolves through the principal registry: the person whose principal_uid names the
    Studio's human principal. None is a named refusal saying how to create the record (exit 1), never
    'no conversation on record'; two records are AMBIGUOUS naming both; the shipped seed is not one."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.world = studio("world")
        cls.none = studio("registry-none")
        cls.two = studio("registry-two")
        cls.seed_only = studio("registry-seed-only")
        cls.archived = studio("registry-archived")

    def answer(self, built, query="me"):
        idx, res = _index(), _resolve()
        corpus = idx.load_corpus(built.root)
        self.assertIsInstance(corpus, idx.Corpus)
        resolver = res.Resolver(corpus)
        return res, corpus, (resolver.principal() if query is None else resolver.resolve(query))

    def test_the_registered_principal_resolves_to_its_one_person_record(self):
        _res, corpus, _me = self.answer(self.world)
        for query in ("me", "Me", None):
            with self.subTest(query=query):
                res, corpus, me = self.answer(self.world, query)
                self.assertEqual((me.status, _match_uids(me)), (res.MATCH, [PRIYA]))
                self.assertEqual(me.basis, "principal registry")
                self.assertIn(FOUNDER, me.matches[0].basis, "the match does not name the principal it was derived from")
        humans = [r.uid for r in corpus.human_principals()]
        self.assertEqual(humans, [FOUNDER], "the agent principal counted as the human principal")
        self.assertEqual(record(self, corpus, FOUNDER).type, "principal", "the registry record was not read from its file")
        rook = record(self, corpus, "fe0500000052")
        self.assertEqual(rook.fm["principal_uid"], "fe0600000002")

    def test_no_person_record_for_the_principal_is_a_named_refusal(self):
        res, corpus, me = self.answer(self.none)
        self.assertEqual(me.status, res.REFUSED, f"the absent principal answered {me.status}")
        self.assertNotEqual(me.status, res.NONE)
        self.assertEqual((me.refusal["code"], me.refusal["exit_code"]), ("principal-has-no-person-record", 1))
        self.assertIn(FOUNDER, me.refusal["cause"])
        self.assertIn("tropo-mint-id.py --type person", me.refusal["way_forward"])
        self.assertIn("principal_uid", me.refusal["way_forward"])
        self.assertEqual(me.matches, [])
        self.assertEqual(res.Resolver(corpus).resolve("Gerrit Valdez").status, res.MATCH)

    def test_two_person_records_for_the_principal_are_ambiguous_naming_both(self):
        res, _corpus, me = self.answer(self.two)
        self.assertEqual(me.status, res.AMBIGUOUS)
        self.assertEqual(sorted(_match_uids(me)), [PRIYA, "fe0500000070"])
        self.assertEqual(me.basis, "principal registry")

    def test_the_shipped_seed_is_not_the_principal(self):
        res, corpus, me = self.answer(self.seed_only)
        indexed = {row[0]: row[1] for row in index_rows(self.seed_only.root)}
        self.assertEqual(indexed.get("4b6e2c8a"), "entity", "the shipped seed is not in the index")
        self.assertEqual(record(self, corpus, PRIYA).fm["principal_uid"], "4b6e2c8a")
        self.assertEqual(me.status, res.REFUSED, f"the seed answered {me.status}")
        self.assertEqual(me.refusal["code"], "no-human-principal")
        self.assertEqual(me.refusal["exit_code"], 1)
        self.assertTrue(me.refusal["way_forward"])
        self.assertEqual(corpus.human_principals(), [])

    def test_an_archived_person_naming_the_principal_is_never_the_principal(self):
        """Talos T110's MR6: archived party rows are always loaded (merges resolve through them), so an
        archived duplicate whose principal_uid names the principal is in the corpus. It is never counted
        or named as the principal; with include_archived it is listed in `excluded`, labelled."""
        idx, res = _index(), _resolve()
        corpus = idx.load_corpus(self.archived.root)
        self.assertIsInstance(corpus, idx.Corpus)
        dup = record(self, corpus, "fe0500000071")
        self.assertTrue(dup.archived)
        self.assertEqual(dup.fm.get("principal_uid"), FOUNDER)
        me = res.Resolver(corpus).principal()
        self.assertEqual((me.status, _match_uids(me)), (res.MATCH, [PRIYA]),
                         "an archived person was counted as the principal")
        self.assertEqual(me.excluded, [], "the archived record is named although archived records were not asked for")
        every = idx.load_corpus(self.archived.root, include_archived=True)
        listed = res.Resolver(every).principal()
        self.assertEqual((listed.status, _match_uids(listed)), (res.MATCH, [PRIYA]))
        self.assertEqual([e["uid"] for e in listed.excluded], ["fe0500000071"])
        self.assertIn("never the principal", listed.excluded[0]["why"])

    def test_the_fixture_principal_has_the_shape_the_minter_registers(self):
        bare = ScratchStudio(prefix="people-minted-founder-")
        self.addCleanup(bare.close)
        code = ("import importlib.util, sys, pathlib; root = pathlib.Path.cwd(); "
                "sys.path.insert(0, str(root / 'vault' / 'tools')); "
                "spec = importlib.util.spec_from_file_location('mint', root / 'vault' / 'tools' / 'tropo-mint-id.py'); "
                "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
                "uid, path, minted = m.mint_founder_principal('Priya Anand', root); "
                "print(path)")
        proc = bare.run("-c", code)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        minted = frontmatter(Path(proc.stdout.strip().splitlines()[-1]))
        fixture = frontmatter(FIXTURES / "world" / f"{FOUNDER}.md")
        self.assertEqual(sorted(fixture), sorted(minted), "the fixture principal is not in the minted shape")
        for key in ("type", "principal_class", "slug", "status", "title"):
            self.assertEqual(fixture[key], minted[key], key)


# ==== phase 2: the answers (AC5 to AC8), over world/ with answers/ on top ==============================
ODILE, TOMAS, WEN, BRAM, LUCIA, HAMID = ("fe0100000004", "fe0100000005", "fe0100000006", "fe0100000008",
                                         "fe0100000009", "fe0100000010")


def _answers():
    return _lib("people_answers")


class _AnswersCase(unittest.TestCase):
    """Shared by the four answer classes: one read-only Studio, world/ with answers/ on top."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.answers_studio = studio("answers")

    def ask(self, question: str, query: str, *, include_archived: bool = False, built=None) -> dict:
        idx, ans = _index(), _answers()
        corpus = idx.load_corpus((built or self.answers_studio).root, include_archived=include_archived)
        self.assertIsInstance(corpus, idx.Corpus)
        answer = getattr(ans, question)(corpus, query)
        self.assertIsInstance(answer, dict, f"{question} returned {type(answer).__name__}, not a plain object")
        json.dumps(answer)   # a plain object: what --json will print
        return answer

    def answered(self, question: str, query: str, **kw) -> dict:
        answer = self.ask(question, query, **kw)
        self.assertEqual((answer.get("status"), answer.get("answered")), ("MATCH", True),
                         f"{question} {query!r}: {answer.get('status')} {answer.get('refusal')}")
        return answer


def _ids(items) -> list:
    return [item.get("interaction") or item.get("task") for item in items]


#: chains/ (Argus A212's AC5 ruling): fixture A (the admissible chain) and fixture B (Metis's case).
DANA_A, ALEX_A, VESNA = "fe0a00000001", "fe0a00000002", "fe0a00000003"
DANA_B, ALEX_B, RAFE = "fe0a00000011", "fe0a00000012", "fe0a00000013"
CHAIN_A1, CHAIN_A2, CHAIN_B1, CHAIN_B2 = "fe0b00000001", "fe0b00000002", "fe0b00000011", "fe0b00000012"


class IntroductionChainReachesThePrincipal(_AnswersCase):
    """AC5: who introduced me to X walks a chain to the principal (a step counts only when X is
    `introduced` in an introduction; step N's introduced-to must be step N+1's introducer, else a
    gap, never joined), says whom X was introduced to otherwise, lists several chains oldest first
    (an undated step last), and carries each step's date as recorded, level and source basis.

    THE RULING ON WHAT A STEP IS: Argus A212, evt 2486 (agents/argus/.tropo-capsule/workspace/a212/
    ruling-b3-ac5-chain.md), on Metis G151's question (evt 433 and 442). EVERY counted step introduces
    X: the walk follows X, and "(or the next link)" names X at each link of that walk; it admits no
    step whose introduced person is someone else. Joining on the handoff predicate alone would read
    "Dana introduced you to Alex" as part of "who introduced you to X", an inference the spec forbids.
    Fixture A (`chains/`, the admissible two-step chain) and fixture B (Metis's case, NEGATIVE: the
    first introduction is of the principal) pin it; the control `handoff-only-join` joins on the
    handoff alone and B's assertion fails."""

    def chains(self, answer) -> list:
        return [[s["interaction"] for s in chain["steps"]] for chain in answer["chains"]]

    def test_the_chains_corpus_is_real_records(self):
        """Fixtures A and B were born through the real minter (fixtures/people/README.md), and the
        shared check families pass them on a real index build."""
        built = studio("chains")
        for family in (_lib("person_checks").run_all_person_checks,
                       _lib("interaction_checks").run_all_interaction_checks):
            findings, n, defects = family(built.root)
            self.assertGreater(n, 0)
            self.assertEqual(defects, 0, f"{family.__name__}: {[f for f in findings if f.startswith('[ERROR]')]}")

    def test_fixture_a_the_admissible_two_step_chain(self):
        """Argus A212's fixture A: Dana introduces X to Alex (2026-03-01), then Alex introduces X to the
        principal (2026-04-10): that chain, oldest first, its endpoint the principal, no gap, each step
        with its level and basis."""
        answer = self.answered("introduction_chain", "Vesna Kolar", built=studio("chains"))
        self.assertEqual(self.chains(answer), [[CHAIN_A1, CHAIN_A2]])
        self.assertIs(answer["introduced_to_principal"], True)
        self.assertEqual((answer["gaps"], answer["elsewhere"], answer["introduced_to_others"]), ([], [], []))
        first, second = answer["chains"][0]["steps"]
        self.assertEqual(([p["uid"] for p in first["introducer"]], first["introduced"]["uid"],
                          [p["uid"] for p in first["introduced_to"]]), ([DANA_A], VESNA, [ALEX_A]))
        self.assertEqual(([p["uid"] for p in second["introducer"]], second["introduced"]["uid"],
                          [p["uid"] for p in second["introduced_to"]]), ([ALEX_A], VESNA, [PRIYA]))
        self.assertEqual((first["occurred"], first["level"], first["basis"]), ("2026-03-01", "sourced", "primary"))
        self.assertEqual((second["occurred"], second["level"], second["basis"]), ("2026-04-10", "unverified", "summary"))
        self.assertEqual(answer["principal"]["uid"], PRIYA)

    def test_fixture_b_an_introduction_of_someone_else_is_never_a_link(self):
        """Metis's case, NEGATIVE (Argus A212's fixture B): Dana introduces the PRINCIPAL to Alex, then
        Alex introduces X to the principal. The answer is ONE step; Dana's introduction is not an
        introduction of X, so it is neither in the chain nor a gap, and nothing names Dana."""
        built = studio("chains")
        answer = self.answered("introduction_chain", "Rafe Halloran", built=built)
        self.assertEqual(self.chains(answer), [[CHAIN_B2]], "an introduction of someone else joined the chain")
        self.assertIs(answer["introduced_to_principal"], True)
        self.assertEqual((answer["gaps"], answer["elsewhere"], answer["introduced_to_others"]), ([], [], []))
        step = answer["chains"][0]["steps"][0]
        self.assertEqual(([p["uid"] for p in step["introducer"]], step["introduced"]["uid"],
                          [p["uid"] for p in step["introduced_to"]]), ([ALEX_B], RAFE, [PRIYA]))
        printed = json.dumps(answer)
        for absent in ("Dana", DANA_B, CHAIN_B1):
            self.assertNotIn(absent, printed, f"the answer names {absent}")
        text = run_tool(built, "intro", "Rafe Halloran")
        self.assertEqual(text.returncode, 0, text.stderr[-500:])
        self.assertNotIn("Dana", text.stdout)

    def test_the_answers_corpus_is_real_records(self):
        person_checks, company_checks, interaction_checks = (
            _lib("person_checks"), _lib("company_checks"), _lib("interaction_checks"))
        for family in (person_checks.run_all_person_checks, company_checks.run_all_company_checks,
                       interaction_checks.run_all_interaction_checks):
            findings, n, defects = family(self.answers_studio.root)
            self.assertGreater(n, 0)
            self.assertEqual(defects, 0, f"{family.__name__}: {[f for f in findings if f.startswith('[ERROR]')]}")

    def test_a_two_step_chain_is_walked_to_the_principal(self):
        answer = self.answered("introduction_chain", "Ferdinand Lowe")
        self.assertIs(answer["introduced_to_principal"], True)
        self.assertEqual(self.chains(answer), [["fe0200000001", "fe0200000002"]])
        first, second = answer["chains"][0]["steps"]
        self.assertEqual(([p["name"] for p in first["introducer"]], [p["name"] for p in first["introduced_to"]]),
                         (["Corin Vasquez"], ["Odile Marsh"]))
        self.assertEqual(([p["uid"] for p in second["introducer"]], [p["uid"] for p in second["introduced_to"]]),
                         ([ODILE], [PRIYA]))
        self.assertEqual(first["introduced"]["uid"], "fe0100000012")
        for step, when in ((first, "2026-03-04"), (second, "2026-03-05")):
            self.assertEqual((step["occurred"], step["undated"], step["level"], step["basis"], step["flags"]),
                             (when, False, "unverified", "summary", []))
            self.assertEqual(step["source"], "fe0300000007")
        self.assertEqual((answer["gaps"], answer["elsewhere"]), ([], []))
        self.assertEqual(answer["principal"]["uid"], PRIYA)
        self.assertEqual((answer["party"]["uid"], answer["basis"]), ("fe0100000012", "name"))

    def test_a_single_step(self):
        answer = self.answered("introduction_chain", "Marisol Quade")
        self.assertEqual(self.chains(answer), [["fe0200000009"]])
        self.assertEqual([p["name"] for p in answer["chains"][0]["steps"][0]["introducer"]], ["Odile Marsh"])

    def test_an_introduction_to_someone_else_says_whom_and_none_to_the_principal(self):
        answer = self.answered("introduction_chain", "Leif Sandberg")
        self.assertIs(answer["introduced_to_principal"], False)
        self.assertEqual(answer["chains"], [], "an introduction to a third party answered as the principal's")
        self.assertEqual(_ids(answer["elsewhere"]), ["fe0900000001", "fe0900000006"])
        self.assertEqual(sorted(p["uid"] for p in answer["introduced_to_others"]), sorted([TOMAS, HAMID]))

    def test_a_broken_chain_is_a_gap_never_joined(self):
        answer = self.answered("introduction_chain", "Mira Holt")
        self.assertEqual(self.chains(answer), [["fe0900000003"]], "a broken chain was joined")
        self.assertEqual([(g["unjoined"], g["before"]) for g in answer["gaps"]], [("fe0900000002", "fe0900000003")])
        self.assertTrue(answer["gaps"][0]["message"])
        self.assertIs(answer["introduced_to_principal"], True)

    def test_being_introduced_to_or_copied_is_not_an_introduction(self):
        for query in ("Oskar Brenn", "Odile Marsh", "Ingrid Soderberg"):
            with self.subTest(query=query):
                answer = self.answered("introduction_chain", query)
                self.assertEqual((answer["chains"], answer["elsewhere"], answer["introduced_to_principal"]),
                                 ([], [], False))

    def test_several_chains_oldest_first_and_an_undated_step_last(self):
        answer = self.answered("introduction_chain", "Noor Haddad")
        self.assertEqual(self.chains(answer), [["fe0900000004"], ["fe0900000005"]])
        undated = answer["chains"][1]["steps"][0]
        self.assertEqual((undated["occurred"], undated["undated"]), (None, True))

    def test_no_principal_is_the_principal_refusal(self):
        answer = self.ask("introduction_chain", "Gerrit Valdez", built=studio("registry-none"))
        self.assertEqual(answer["status"], "REFUSED")
        self.assertIs(answer["answered"], False)
        self.assertEqual(answer["refusal"]["code"], "principal-has-no-person-record")
        self.assertNotIn("chains", answer)

    def test_a_partial_name_is_not_answered(self):
        answer = self.ask("introduction_chain", "Ferdinand")
        self.assertEqual((answer["status"], answer["answered"]), ("MAYBE", False))
        self.assertNotIn("chains", answer)


class LastDiscussedUsesTheOneDefinition(_AnswersCase):
    """AC6: direct contact is lib.direct_contact.direct_contact and nothing else; a cc is copied on,
    never discussion; scheduled and invited-only never count; `latest` is the set no direct
    interaction is definitely later than (a month is a month), never grouped, never ordered by the
    free-string time; listed by uid as display order. The survivor's own contact only, unless
    archived parties are asked for (then labelled as the archived party's)."""

    def latest(self, answer) -> list:
        return _ids(answer["latest"])

    def test_a_cc_is_copied_on_and_a_direct_email_counts_in_both_directions(self):
        answer = self.answered("last_discussed", "Elin Varga")
        self.assertEqual(sorted(_ids(answer["direct"])), ["fe0900000010", "fe0900000011"])
        self.assertEqual(self.latest(answer), ["fe0900000010"])
        self.assertEqual(_ids(answer["copied_on"]), ["fe0900000013"], "copied on is not its own field")
        self.assertIs(answer["order_established"], True)
        self.assertEqual(answer["closest"], [])

    def test_the_shared_function_decides_what_counts(self):
        dc = _lib("direct_contact")
        with mock.patch.object(dc, "direct_contact", lambda interaction, a, b: True):
            everything = self.answered("last_discussed", "Elin Varga")
        self.assertEqual(self.latest(everything), ["fe0900000013"], "a stub for the shared function changed nothing")
        with mock.patch.object(dc, "direct_contact", lambda interaction, a, b: False):
            nothing = self.answered("last_discussed", "Elin Varga")
        self.assertEqual((nothing["latest"], nothing["direct"]), ([], []))
        self.assertIs(nothing["no_direct_contact"], True)

    def test_no_code_but_the_shared_function_decides_direct_contact(self):
        for path in (INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB):
            words = [s for s in _code_strings(_parse(path)) if s in ("attended", "author", "recipient")]
            self.assertEqual(words, [], f"{path.name} names a direct-contact role in code: {words}")
        tree = _parse(ANSWERS_LIB)
        aliases = [a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "lib"
                   for a in n.names if a.name == "direct_contact"]
        self.assertEqual(len(aliases), 1, "lib.direct_contact is not imported as a module")
        self.assertIn(f"{aliases[0]}.direct_contact", _called_names(tree),
                      "the shared function is not called through its module (a stub could not replace it)")

    def test_scheduled_and_invited_only_never_count(self):
        saga = self.answered("last_discussed", "Saga Lindholm")
        self.assertEqual((saga["direct"], saga["latest"]), ([], []))
        self.assertEqual(_ids(saga["meeting_set"]), ["fe0900000014"])
        self.assertEqual(_ids(saga["closest"]), ["fe0900000014"])
        hamid = self.answered("last_discussed", "Hamid Aziz")
        self.assertEqual((hamid["direct"], _ids(hamid["invited_only"])), ([], ["fe0200000020"]))
        self.assertIs(hamid["no_direct_contact"], True)
        self.assertEqual(hamid["closest"][0]["roles"], {"principal": ["invited"], "party": ["invited"]})
        gerrit = self.answered("last_discussed", "Gerrit Valdez")
        self.assertEqual(self.latest(gerrit), ["fe0200000013"])
        self.assertEqual(_ids(gerrit["meeting_set"]), ["fe0700000003"])
        self.assertEqual(_ids(gerrit["invited_only"]), ["fe0200000011"])

    def test_a_same_day_pair_is_a_tie_listed_by_uid_whatever_the_time_strings(self):
        answer = self.answered("last_discussed", "Tove Rasmussen")
        self.assertEqual(self.latest(answer), ["fe0900000015", "fe0900000016"])
        self.assertEqual([s["occurred_time"] for s in answer["latest"]], ["17:00", "09:00"])
        self.assertEqual((answer["order_established"], answer["display_order"]), (False, "uid"))

    def test_a_month_beside_a_day_inside_it_is_a_tie_and_a_later_month_is_ordered(self):
        uma = self.answered("last_discussed", "Uma Bergstrand")
        self.assertEqual(self.latest(uma), ["fe0900000017", "fe0900000018"])
        self.assertEqual([s["occurred"] for s in uma["latest"]], ["2026-08", "2026-08-14"], "a month was rewritten")
        vik = self.answered("last_discussed", "Vik Dahlgren")
        self.assertEqual(self.latest(vik), ["fe0900000020"])
        self.assertIs(vik["order_established"], True)

    def test_the_three_record_case_under_every_input_order(self):
        answer = self.answered("last_discussed", "Wim Faber")
        self.assertEqual(self.latest(answer), ["fe0900000022", "fe0900000023"])
        self.assertEqual(_ids(answer["undated"]), ["fe0900000024"])
        ans, idx = _answers(), _index()
        corpus = idx.load_corpus(self.answers_studio.root)
        items = [ans.interaction_statement(record(self, corpus, uid))
                 for uid in ("fe0900000021", "fe0900000022", "fe0900000023")]
        for order in itertools.permutations(items):
            with self.subTest(order=[i["interaction"] for i in order]):
                self.assertEqual(_ids(ans.latest_set(list(order))), ["fe0900000022", "fe0900000023"])

    def test_the_survivor_counts_its_own_direct_contact_only(self):
        default = self.answered("last_discussed", "Tilde Brandt")
        self.assertEqual(self.latest(default), ["fe0700000002"],
                         "the merged duplicate's encounter counted as the survivor's own")
        self.assertTrue(all(s["recorded_against"] is None for s in default["direct"]))
        every = self.answered("last_discussed", "Tilde Brandt", include_archived=True)
        self.assertEqual(self.latest(every), ["fe0700000001"])
        label = every["latest"][0]["recorded_against"]
        self.assertEqual((label["uid"], label["archived"], label["merged_into"]), ("fe0500000011", True, "fe0500000010"))

    def test_no_direct_contact_lists_up_to_three_closest_with_their_roles(self):
        answer = self.answered("last_discussed", "Marisol Quade")
        self.assertIs(answer["no_direct_contact"], True)
        self.assertEqual(answer["latest"], [])
        self.assertEqual(_ids(answer["closest"]), ["fe0200000009", "fe0200000007", "fe0200000006"])
        self.assertEqual([s["roles"] for s in answer["closest"]], [
            {"principal": ["introduced_to"], "party": ["introduced"]},
            {"principal": ["attended"], "party": ["mentioned"]},
            {"principal": ["recipient"], "party": ["mentioned"]}])

    def test_no_principal_is_the_principal_refusal(self):
        answer = self.ask("last_discussed", "Gerrit Valdez", built=studio("registry-none"))
        self.assertEqual((answer["status"], answer["refusal"]["code"]), ("REFUSED", "principal-has-no-person-record"))
        self.assertNotIn("latest", answer, "an absent principal answered as 'no conversation on record'")

    def test_no_free_string_time_takes_part_in_any_ordering(self):
        tree = _parse(ANSWERS_LIB)
        users = sorted({f.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)
                        and any(isinstance(n, ast.Constant) and n.value == "occurred_time" for n in ast.walk(f))})
        self.assertEqual(users, ["interaction_statement"], "occurred_time is read beyond the displayed statement")


class OwnersAreDeclaredNeverInferred(_AnswersCase):
    """AC7: declared owners ranked (ultimate first), each with level, declarer and date; superseded
    or retracted shown flagged and not current; contested shown contested; a departed warning for an
    owner whose affiliations are all former; else the organization's owners labelled 'through <org>'
    (covering this person not declared); else 'No owner declared.'; never inferred."""

    def owners(self, answer) -> list:
        return [(o["rank"], o["owner"]["uid"]) for o in answer["owners"]]

    def test_owners_are_ranked_with_level_declarer_and_date(self):
        halden = self.answered("owners", "Halden Capital")
        self.assertEqual(halden["kind"], "declared")
        self.assertEqual(self.owners(halden), [("ultimate", ODILE), ("second", TOMAS)])
        first = halden["owners"][0]
        self.assertEqual((first["level"], first["declared_by"], first["declared_on"], first["source"], first["current"]),
                         ("confirmed", "principal", "2026-05-20", "fe0300000001", True))
        elin = self.answered("owners", "Elin Varga")
        self.assertEqual(self.owners(elin), [("ultimate", "fe0100000016"), ("second", TOMAS)],
                         "the owners are in the file's order, not ranked")

    def test_a_superseded_or_retracted_owner_is_flagged_and_not_current(self):
        tide = self.answered("owners", "Tidewater Capital")
        self.assertEqual(self.owners(tide), [("ultimate", BRAM), ("ultimate", LUCIA), ("second", HAMID)])
        self.assertEqual([o["current"] for o in tide["owners"]], [False, True, True])
        self.assertEqual(tide["owners"][0]["flags"], ["superseded"])
        self.assertEqual(tide["current_owners"], [LUCIA, HAMID])
        lake = self.answered("owners", "Lakeshore Ventures")
        current_ultimate = [o["owner"]["uid"] for o in lake["owners"] if o["rank"] == "ultimate" and o["current"]]
        self.assertEqual(current_ultimate, [TOMAS], "the handover reports more than one current ultimate owner")
        self.assertEqual([o["flags"] for o in lake["owners"] if o["owner"]["uid"] == ODILE], [["retracted"]])

    def test_a_contested_owner_is_shown_contested(self):
        tide = self.answered("owners", "Tidewater Capital")
        self.assertEqual([o["contested"] for o in tide["owners"]], [False, False, True])
        self.assertEqual(tide["owners"][2]["flag_note"], "Two sources disagree.")
        self.assertEqual([o["contested"] for o in self.answered("owners", "Elin Varga")["owners"]], [False, True])

    def test_an_owner_whose_affiliations_are_all_former_carries_a_departed_warning(self):
        lake = self.answered("owners", "Lakeshore Ventures")
        self.assertEqual({o["owner"]["uid"]: o["departed"] for o in lake["owners"]},
                         {ODILE: False, TOMAS: False, "fe0800000020": True})

    def test_without_owners_the_organizations_owners_come_through_it(self):
        wen = self.answered("owners", "Wen Castellanos")
        self.assertEqual((wen["kind"], wen["owners"], wen["statement"]), ("through-organization", [], None))
        self.assertEqual([(t["org"], t["company"]["uid"], t["covers_this_person"]) for t in wen["through"]],
                         [("Halden Capital", "fe0100000003", "not declared")])
        self.assertEqual([(o["rank"], o["owner"]["uid"]) for o in wen["through"][0]["owners"]],
                         [("ultimate", ODILE), ("second", TOMAS)])

    def test_no_owner_anywhere_says_so(self):
        gerrit = self.answered("owners", "Gerrit Valdez")
        self.assertEqual((gerrit["kind"], gerrit["owners"], gerrit["through"], gerrit["statement"]),
                         ("none", [], [], "No owner declared."))

    def test_nothing_is_inferred_from_interactions(self):
        marisol = self.answered("owners", "Marisol Quade")
        self.assertEqual(marisol["kind"], "none", "an owner was inferred for a party with interactions but no declaration")
        tree = _parse(ANSWERS_LIB)
        owner_funcs = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and "owner" in f.name]
        self.assertTrue(owner_funcs)
        for func in owner_funcs:
            reads = {n.attr for n in ast.walk(func) if isinstance(n, ast.Attribute)} | {
                n.value for n in ast.walk(func) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            self.assertFalse(reads & {"interactions", "participants"}, f"{func.name} reads interactions")


class OpenItemsAreLinkedOrLabelled(_AnswersCase):
    """AC8: a task is open when its status is not terminal in the task capsule's lifecycle and its
    state is active; linked when the party's uid is in its refs; a title-only mention is a labelled
    guess, whole words only, names and aliases of five letters or more, never a first name two
    records share; closed and archived tasks are excluded."""

    def test_a_linked_task_names_the_party_through_its_refs(self):
        gerrit = self.answered("open_items", "Gerrit Valdez")
        self.assertEqual(_ids(gerrit["linked"]), ["fe0400000003"])
        self.assertEqual((gerrit["linked"][0]["link"], gerrit["found_by_name"]), ("refs", []))
        tide = self.answered("open_items", "Tidewater Capital")
        self.assertEqual(_ids(tide["linked"]), ["fe0400000010"])

    def test_a_task_that_only_names_the_party_is_a_labelled_guess(self):
        ferdinand = self.answered("open_items", "Ferdinand Lowe")
        self.assertEqual((ferdinand["linked"], _ids(ferdinand["found_by_name"])), ([], ["fe0400000005"]))
        guess = ferdinand["found_by_name"][0]
        self.assertEqual((guess["link"], guess["matched"]), ("found by name, not linked", "Ferdinand Lowe"))
        odile = self.answered("open_items", "Odile Marsh")
        # the ported fe0400000001 ("Reply to Marisol Quade while Odile is travelling") names her too
        self.assertEqual(_ids(odile["found_by_name"]), ["fe0400000001", "fe0400000012"],
                         "a substring that is not a word matched (fe0400000008, Odilette), or a whole word did not")

    def test_whole_words_and_a_first_name_two_records_share(self):
        anand = self.answered("open_items", "Priya Anand")
        self.assertEqual(anand["found_by_name"], [], "Priyanka or a shared first name was taken for the principal")
        anders = self.answered("open_items", "Priya Anders")
        self.assertEqual(_ids(anders["found_by_name"]), ["fe0400000006"])

    def test_an_alias_shorter_than_five_letters_never_matches(self):
        self.assertEqual(self.answered("open_items", "Wen Castellanos")["found_by_name"], [])

    def test_closed_and_archived_tasks_are_excluded(self):
        hamid = self.answered("open_items", "Hamid Aziz")
        self.assertEqual(_ids(hamid["linked"]), ["fe0400000009"], "a closed task is listed as open")
        odile = self.answered("open_items", "Odile Marsh", include_archived=True)
        self.assertNotIn("fe0400000013", _ids(odile["linked"]), "a task whose state is archived is listed as open")
        gerrit = self.answered("open_items", "Gerrit Valdez", include_archived=True)
        self.assertNotIn("fe0400000004", _ids(gerrit["linked"]))

    def test_a_status_is_terminal_when_the_task_capsule_says_so(self):
        hamid = self.answered("open_items", "Hamid Aziz")
        self.assertEqual((hamid["lifecycle"]["terminal"], hamid["lifecycle"]["open"]),
                         (["closed"], ["accepted", "active", "new"]))
        built = studio("answers-mutable")
        capsule = built.root / "vault" / "capsules" / "tropo-task.capsule.md"
        _Preserve(self, capsule)
        text = capsule.read_text(encoding="utf-8")
        anchor = "{value: accepted, label: Accepted, terminal: false}"
        self.assertEqual(text.count(anchor), 1)
        capsule.write_text(text.replace(anchor, "{value: accepted, label: Accepted, terminal: true}"), encoding="utf-8")
        variant = self.answered("open_items", "Hamid Aziz", built=built)
        self.assertEqual(variant["lifecycle"]["terminal"], ["accepted", "closed"])
        self.assertEqual(variant["linked"], [], "a status the capsule marks terminal is listed as open")

    def test_a_task_recorded_against_a_merged_duplicate_comes_in_only_when_asked_labelled(self):
        """Talos T110's ruling 4, one rule for AC5, AC6 and AC8: a task whose refs name the archived
        duplicate merged into the party is never the party's own; with include_archived it is brought
        in, labelled recorded_against the archived party."""
        default = self.answered("open_items", "Tilde Brandt")
        self.assertNotIn("fe0400000015", _ids(default["linked"]) + _ids(default["found_by_name"]))
        every = self.answered("open_items", "Tilde Brandt", include_archived=True)
        brought = [t for t in every["linked"] if t["task"] == "fe0400000015"]
        self.assertEqual(len(brought), 1, "the duplicate's task is not brought in with include_archived")
        label = brought[0].get("recorded_against") or {}
        self.assertEqual((label.get("uid"), label.get("archived"), label.get("merged_into")),
                         ("fe0500000011", True, "fe0500000010"))
        self.assertEqual(brought[0]["link"], "refs")
        own = [t for t in every["linked"] if t["task"] != "fe0400000015"]
        self.assertTrue(all(t.get("recorded_against") is None for t in own))

    def test_no_task_lifecycle_is_a_named_refusal(self):
        idx, ans = _index(), _answers()
        corpus = idx.load_corpus(self.answers_studio.root)
        self.assertIsInstance(corpus, idx.Corpus)
        corpus.task_lifecycle = None
        answer = ans.open_items(corpus, "Hamid Aziz")
        self.assertEqual((answer["status"], answer["refusal"]["code"], answer["refusal"]["exit_code"]),
                         ("REFUSED", "task-lifecycle-unavailable", 3))
        self.assertNotIn("linked", answer)


# ==== phase 3: the tool (AC11), the unresolved queue (AC13), the audit (AC10) ==========================
TOOL = TOOLS / "tropo-people.py"
TOOL_REL = "vault/tools/tropo-people.py"
PROFILES = FIXTURES / "profiles"
UMA = "fe0800000013"
#: Values the audit plants, built from parts so that no committed file holds a contact detail. The
#: numbers are the reserved fictional ranges (a UK drama number, a US 555-01 number).
UK_PHONE = "+44 20 " + "7946 " + "0958"
US_PHONE = "212-" + "555-" + "0142"
PERSONAL_ADDRESS = "marisol.quade" + "@" + "gmail" + ".com"
COMPANY_ADDRESS = "deals" + "@" + "harbour-light.example"
_DROP = object()


def _tool():
    """The tool module under test, or a failure BY ASSERTION when it is not built yet."""
    if not TOOL.is_file():
        raise AssertionError(f"{TOOL_REL} does not exist yet: the tool is not built")
    spec = importlib.util.spec_from_file_location("_tropo_people_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_tool(built, *args, cwd=None) -> subprocess.CompletedProcess:
    """The fixture Studio's own copy of the tool, run from its root as the spec writes the commands."""
    if not (built.root / TOOL_REL).is_file():
        raise AssertionError(f"{TOOL_REL} is not in the fixture Studio: the tool is not built yet")
    script = TOOL_REL if cwd is None else str(built.root / TOOL_REL)
    return subprocess.run([sys.executable, "-B", script, *args], cwd=cwd or built.root, env=built.env(),
                          capture_output=True, text=True, timeout=600)


def _snapshot(root: Path) -> dict:
    """Every file under a Studio with its size and modification time: what 'never writes' compares."""
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            status = os.stat(path)
            out[path] = (status.st_size, status.st_mtime_ns)
    return out


def _mint(built, kind: str, title: str) -> Path:
    """A record born through the real writer, tropo-mint-id.py, in the fixture Studio."""
    proc = built.run("vault/tools/tropo-mint-id.py", "--type", kind, "--author", "fixture", "--title", title)
    if proc.returncode != 0:
        raise AssertionError(f"the minter refused {kind} {title!r}: {(proc.stdout + proc.stderr)[-600:]}")
    found = re.search(r"^path: (.+)$", proc.stderr, re.M)
    if not found:
        raise AssertionError(f"the minter named no path: {proc.stderr[-400:]}")
    return Path(found.group(1).strip())


def _fill(path: Path, **fields) -> str:
    """Fill a minted record's frontmatter by hand (what an author does after the mint); its uid."""
    text = path.read_text(encoding="utf-8")
    head, body = text[4:].split("\n---\n", 1)
    fm = yaml.safe_load(head)
    for key, value in fields.items():
        if value is _DROP:
            fm.pop(key, None)
        else:
            fm[key] = value
    path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000) + "---\n" + body,
                    encoding="utf-8")
    return str(fm["uid"])


class _ToolCase(unittest.TestCase):
    def tool_json(self, built, *args, expect=None):
        proc = run_tool(built, *args, "--json")
        self.assertNotIn("Traceback", proc.stderr, proc.stderr[-1500:])
        try:
            obj = json.loads(proc.stdout)
        except ValueError:
            self.fail(f"--json did not print ONE object: {proc.stdout[:300]!r} {proc.stderr[-300:]!r}")
        self.assertIsInstance(obj, dict)
        if expect is not None:
            self.assertEqual(proc.returncode, expect, f"{args}: exit {proc.returncode}, {obj.get('refusal')}")
        return obj, proc


def _structured_studio() -> PeopleStudio:
    """world/ and answers/, plus a person and three interactions born through the real writer and
    filled by hand: an unknown level, a missing required field (no `occurred`), and a statement whose
    source basis is a summary while its level says sourced. Then a full rebuild of the real index."""
    if "structured" not in _STUDIOS:
        built = PeopleStudio(("world", "answers"), label="structured")
        _STUDIOS["structured"] = built
        gil = _fill(_mint(built, "person", "Gil Moreno"))
        parts = [{"party": gil, "name": "Gil Moreno", "role": "author"},
                 {"party": PRIYA, "name": "Priya Anand", "role": "recipient"}]
        source = {"uid": "fe0300000010", "where": "the export", "basis": "summary"}
        built.planted_uids = {
            "gil": gil,
            "unknown-level": _fill(_mint(built, "interaction", "2026-09-02 Gil Moreno writes to Priya"),
                                   interaction_type="email", occurrence="occurred", occurred="2026-09-02",
                                   participants=parts, source=source, level="probable",
                                   summary="Gil wrote to Priya."),
            "missing-field": _fill(_mint(built, "interaction", "2026-09-04 Gil Moreno writes to Priya again"),
                                   interaction_type="email", occurrence="occurred", occurred=_DROP,
                                   participants=parts, source=source, level="unverified",
                                   summary="Gil wrote to Priya again."),
            "summary-sourced": _fill(_mint(built, "interaction", "2026-09-03 Gil Moreno writes to Priya once more"),
                                     interaction_type="email", occurrence="occurred", occurred="2026-09-03",
                                     participants=parts, source=source, level="sourced",
                                     summary="Gil wrote to Priya once more."),
        }
        built.rebuild_index()
    return _STUDIOS["structured"]


class AnswersAreStructured(_ToolCase):
    """AC11: every command takes --json and prints ONE object (status, basis, matches, its own
    fields, caveats); the text is that object rendered by ONE renderer that takes nothing else; exit 0
    an answer, 1 could not answer, 2 usage, 3 the data or the index is unusable, from the one table;
    a data problem is a caveat naming the record, never an exception."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.answers_studio = studio("answers")
        cls.structured = _structured_studio()

    def test_every_command_answers_in_both_forms_with_its_exit(self):
        tool = _tool()
        cases = [(("check", "Gerrit Valdez"), 0, "MATCH"), (("check", "Valdez"), 1, "MAYBE"),
                 (("check", "Priya"), 0, "MATCH"), (("check", "Mara Quist"), 1, "AMBIGUOUS"),
                 (("check", "Hanna Keller"), 1, "NONE"),
                 (("check", "!!!"), 1, "REFUSED"), (("show", "Wen Castellanos"), 0, "MATCH"),
                 (("intro", "Ferdinand Lowe"), 0, "MATCH"), (("intro", "Odile Marsh"), 0, "MATCH"),
                 (("last", "Gerrit Valdez"), 0, "MATCH"), (("last", "me"), 1, "REFUSED"),
                 (("owner", "Halden Capital"), 0, "MATCH"), (("owner", "Gerrit Valdez"), 0, "MATCH"),
                 (("open", "Gerrit Valdez"), 0, "MATCH"), (("unresolved",), 0, "MATCH"), (("audit",), 0, "MATCH"),
                 (("brief", "Wen Castellanos", "--as-of", "2026-10-07"), 0, "MATCH")]
        for args, code, status in cases:
            with self.subTest(args=args):
                obj, _proc = self.tool_json(self.answers_studio, *args, expect=code)
                self.assertEqual((obj.get("status"), obj.get("exit_code")), (status, code))
                for key in ("question", "status", "basis", "matches", "caveats", "answered", "refusal"):
                    self.assertIn(key, obj)
                self.assertTrue(all(set(m) == {"uid", "name", "kind"} for m in obj["matches"]), obj["matches"])
                text = run_tool(self.answers_studio, *args)
                self.assertEqual(text.returncode, code, "the text form exits differently from the --json form")
                self.assertEqual(text.stdout, tool.render(obj) + "\n", "the text is not the rendering of the object")

    def test_the_text_is_rendered_from_the_object_alone(self):
        tree = _parse(TOOL)
        functions = {f.name: f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)}
        self.assertIn("render", functions, "the tool has no renderer")
        render = functions["render"]
        params = render.args
        self.assertEqual(([a.arg for a in params.args], params.vararg, params.kwarg, params.kwonlyargs),
                         (["answer"], None, None, []), "the renderer takes more than the object")
        forbidden = {"people_index", "people_resolve", "people_answers", "load_corpus", "Resolver", "corpus",
                     "sqlite3", "governed_path", "open", "Path", "STUDIO_ROOT"}
        for name, func in functions.items():
            if name == "render" or name.startswith("_render"):
                used = {n.id for n in ast.walk(func) if isinstance(n, ast.Name)} | {
                    n.attr for n in ast.walk(func) if isinstance(n, ast.Attribute)}
                self.assertFalse(used & forbidden, f"{name} reads beyond the object: {sorted(used & forbidden)}")

    def test_the_exit_codes_come_from_the_one_table(self):
        idx = _index()
        self.assertEqual((getattr(idx, "EXIT_ANSWERED", None), getattr(idx, "EXIT_UNANSWERED", None),
                          getattr(idx, "EXIT_USAGE", None), getattr(idx, "EXIT_UNUSABLE", None)), (0, 1, 2, 3))
        with tempfile.TemporaryDirectory(prefix="people-no-index-") as empty:
            (Path(empty) / "vault").mkdir()
            for args in (("check", "X"), ("show", "X"), ("intro", "X"), ("last", "X"), ("owner", "X"),
                         ("open", "X"), ("unresolved",), ("audit",), ("brief", "X", "--as-of", "2026-10-07")):
                with self.subTest(args=args):
                    obj, _ = self.tool_json(self.answers_studio, *args, "--studio", empty, expect=3)
                    self.assertEqual((obj["status"], obj["refusal"]["code"]), ("REFUSED", "index-missing"))
        for args, code in ((("bogus",), "usage"), (("last",), "usage"), ((), "usage"),
                           (("brief", "Wen Castellanos", "--as-of", "2026-13-01"), "usage")):
            with self.subTest(args=args):
                obj, _ = self.tool_json(self.answers_studio, *args, expect=2)
                self.assertEqual(obj["refusal"]["code"], code)
        # phase 4: brief is built; a registered command that is not built would still say so (exit 2)
        self.assertEqual(getattr(_tool(), "NOT_BUILT", None), {}, "a registered command is not built")
        tree = _parse(TOOL)
        literal_exits = [n.lineno for n in ast.walk(tree)
                         if (isinstance(n, ast.Return) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, int))
                         or (isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == "exit"
                             and n.args and isinstance(n.args[0], ast.Constant))]
        self.assertEqual(literal_exits, [], "the tool retypes an exit code instead of reading the one table")

    def test_a_data_problem_is_a_caveat_naming_the_record_never_an_exception(self):
        planted = self.structured.planted_uids
        obj, proc = self.tool_json(self.structured, "last", "Gil Moreno", expect=0)
        kinds = {(c.get("kind"), c.get("uid"), c.get("check")) for c in obj["caveats"]}
        self.assertIn(("data", planted["unknown-level"], "interaction-level-valid"), kinds)
        self.assertIn(("data", planted["missing-field"], "interaction-occurrence-valid"), kinds)
        self.assertIn(("summary-basis-marked-sourced", planted["summary-sourced"], "interaction-summary-not-sourced"),
                      kinds)
        self.assertEqual(_ids(obj["latest"]), [planted["summary-sourced"]])
        for args in (("show", "Gil Moreno"), ("intro", "Gil Moreno"), ("check", "Gil Moreno"), ("owner", "Gil Moreno"),
                     ("open", "Gil Moreno")):
            with self.subTest(args=args):
                self.tool_json(self.structured, *args, expect=0)

    def test_the_caveat_kinds_the_criterion_names(self):
        tide, _ = self.tool_json(self.answers_studio, "owner", "Tidewater Capital", expect=0)
        kinds = {(c.get("kind"), c.get("owner")) for c in tide["caveats"]}
        self.assertTrue({("flagged", BRAM), ("contested", HAMID)} <= kinds, kinds)
        lake, _ = self.tool_json(self.answers_studio, "owner", "Lakeshore Ventures", expect=0)
        kinds = {(c.get("kind"), c.get("owner")) for c in lake["caveats"]}
        self.assertTrue({("flagged", ODILE), ("departed", "fe0800000020")} <= kinds, kinds)

    def test_a_maybe_is_a_guess_never_printed_as_a_match(self):
        tool = _tool()
        obj, _ = self.tool_json(self.answers_studio, "check", "Jules", expect=1)
        self.assertEqual((obj["status"], [m["uid"] for m in obj["matches"]]), ("MAYBE", ["fe0100000016"]))
        self.assertEqual(tool.render(obj).splitlines()[0],
                         'No record is called "Jules". A guess, not a match: Jules Fagerlund (part of "Jules Fagerlund").')
        last, _ = self.tool_json(self.answers_studio, "last", "Jules", expect=1)
        self.assertEqual((last["status"], last["answered"]), ("MAYBE", False))
        self.assertNotIn("latest", last)

    def test_the_named_command_forms_run_from_the_studio_root(self):
        obj, _ = self.tool_json(self.answers_studio, "check", "Garrit Valdez", expect=0)
        self.assertEqual([m["uid"] for m in obj["matches"]], ["fe0100000014"])
        elsewhere = run_tool(self.answers_studio, "check", "Jules", "--json", cwd=self.answers_studio.base)
        self.assertEqual(elsewhere.returncode, 1, elsewhere.stderr[-600:])
        self.assertEqual(json.loads(elsewhere.stdout)["status"], "MAYBE")

    def test_every_object_carries_one_of_the_five_status_words(self):
        """AC11, as Argus pinned it exactly (evt 2513, agreed by Metis 477; it corrects evt 2509 for the
        violating audit and replaces Talos T110's phase-4 reading that allowed null): EVERY command's
        object carries one of the five status words. The studio-wide commands, case by case:
          1. a CLEAN audit: MATCH, exit 0;
          2. an audit WITH violations: REFUSED, exit 1, its COMPLETE report kept (violations, checked,
             result FAIL) and `answered` true (it ran and produced its report);
          3. `unresolved`, empty and non-empty: MATCH, exit 0;
        all three with basis 'studio-wide, no party query' and `matches` empty; and
          4. unusable data (no index): REFUSED with its refusal, exit 3.
        Every object carries the one generic success flag `answered`."""
        statuses = {"MATCH", "MAYBE", "AMBIGUOUS", "NONE", "REFUSED"}
        studio_wide = {"unresolved", "audit"}
        empty, violated = studio("registry-none"), _audit_studio()
        cases = [(self.answers_studio, ("check", "Gerrit Valdez")), (self.answers_studio, ("check", "Jules")),
                 (self.answers_studio, ("show", "Wen Castellanos")), (self.answers_studio, ("intro", "Ferdinand Lowe")),
                 (self.answers_studio, ("last", "Priya")), (self.answers_studio, ("owner", "Nobody Here")),
                 (self.answers_studio, ("open", "Gerrit Valdez")), (self.answers_studio, ("unresolved",)),
                 (self.answers_studio, ("audit",)), (self.answers_studio, ("brief", "Wen Castellanos")),
                 (self.answers_studio, ("bogus",)), (self.answers_studio, ()),
                 (empty, ("unresolved",)), (violated, ("audit",))]
        seen = {}
        for built, args in cases:
            with self.subTest(args=args, studio=built.folders):
                obj, proc = self.tool_json(built, *args)
                self.assertIn("answered", obj, "the object has no answered key")
                self.assertIsInstance(obj["answered"], bool)
                self.assertIn(obj.get("status"), statuses, f"{obj.get('question')}: status {obj.get('status')!r}")
                if obj.get("question") in studio_wide:
                    self.assertEqual((obj["basis"], obj["matches"], obj["answered"]),
                                     ("studio-wide, no party query", [], True))
                    case = (obj["question"], bool(obj.get("entries")) if obj["question"] == "unresolved"
                            else obj.get("result"))
                    seen[case] = (obj["status"], proc.returncode)
                    if case == ("audit", "FAIL"):
                        self.assertTrue(obj["violations"] and set(obj["checked"]) == {"person", "company",
                                                                                      "interaction", "task"},
                                        "a refused audit lost its report")
        self.assertEqual(seen, {("unresolved", True): ("MATCH", 0), ("unresolved", False): ("MATCH", 0),
                                ("audit", "PASS"): ("MATCH", 0), ("audit", "FAIL"): ("REFUSED", 1)})
        with tempfile.TemporaryDirectory(prefix="people-no-index-") as unusable:
            (Path(unusable) / "vault").mkdir()
            for args in (("unresolved",), ("audit",)):
                with self.subTest(args=args, studio="no index"):
                    obj, _ = self.tool_json(self.answers_studio, *args, "--studio", unusable, expect=3)
                    self.assertEqual((obj["status"], obj["refusal"]["code"]), ("REFUSED", "index-missing"))

    def test_the_help_names_the_stub_profile_reading(self):
        """Talos T110's phase-4 ruling 3: the stub-profile reading is accepted as a reading, and the
        argument is the whole contract, so --help says it."""
        proc = run_tool(self.answers_studio, "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        text = " ".join(proc.stdout.split())
        self.assertIn("a stub profile is a file with no content in the folder --profiles names", text)
        self.assertIn("keyed by its folded file name", text)

    def test_the_help_says_what_linked_means(self):
        """Orpheus O44's walk: `open` says "linked", and the help must say what a link is."""
        proc = run_tool(self.answers_studio, "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        text = " ".join(proc.stdout.split())
        self.assertIn("a task is linked when the person's or company's uid is in its refs", text)
        self.assertIn("a task whose title only names them is a guess, labelled found by name, not linked", text)

    def test_no_absolute_path_and_no_name_the_spec_forbids(self):
        for path in (TOOL, INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB):
            text = _parse(path) and path.read_text(encoding="utf-8")
            for word in ("/Users/", "/home/", "MindBridge", "Cosmo", "Maziarz"):
                self.assertNotIn(word.lower(), text.lower(), f"{path.name} holds {word!r}")


QUEUE = [
    # key, spellings, interactions, distinct sources, first, latest, roles, stub profiles, possible match
    ("kemal arslan", ["Kemal Arslan", "kemal arslan"], 4, 3, "2026-03-03", "2026-04", ["attended", "recipient"], [], []),
    ("rosa pellegrini", ["Rosa Pellegrini"], 3, 3, "2026-03-01", "2026-04-02", ["mentioned", "recipient"], [], []),
    # fewer interactions than Dagny Holm, more distinct sources: ranked first by sources
    ("edda lund", ["Edda Lund"], 2, 2, "2026-04", "2026-05", ["attended"], [], []),
    ("dagny holm", ["Dagny Holm"], 3, 1, "2026-04", "2026-04", ["attended", "recipient"], [], []),
    ("bergstrand", ["Bergstrand"], 1, 1, "2026-04-11", "2026-04-11", ["mentioned"], [], [UMA]),
    ("hanna keller", ["Hanna Keller"], 1, 1, "2026-03-03", "2026-03-03", ["cc"], [], []),
    ("jules fagerberg", ["Jules Fagerberg"], 1, 1, "2026-02-10", "2026-02-10", ["attended"], [], []),
    ("ola brandvold", ["Ola Brandvold"], 1, 1, "2026-03-12", "2026-03-12", ["attended"], ["ola-brandvold.md"], []),
    ("rosalind pike", [], 0, 0, None, None, [], ["rosalind-pike.md"], []),
]


class UnresolvedQueueIsDefinedAndDeterministic(_ToolCase):
    """AC13: names in interactions without a record (a party-less participant, a stub profile with no
    content), one entry per person keyed by the folded name with its spellings; counts of
    interactions and distinct sources, first and latest dates kept partial, roles; ranked by sources,
    interactions, folded name; groups, resolving names (archived and merged included) never listed; a
    unique partial or close match named as a possible match, never merged; the queue never writes."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.queue_studio = studio("queue")

    def queue(self, *extra):
        obj, proc = self.tool_json(self.queue_studio, "unresolved", "--profiles", str(PROFILES), *extra, expect=0)
        return obj, proc

    @staticmethod
    def project(entry) -> tuple:
        return (entry["key"], entry["spellings"], entry["interactions"], entry["sources"], entry["first"],
                entry["latest"], entry["roles"], entry["stub_profiles"],
                [m["uid"] for m in entry["possible_matches"]])

    def test_the_whole_queue_in_order(self):
        obj, _ = self.queue()
        self.assertEqual([self.project(e) for e in obj["entries"]], QUEUE,
                         "the queue is not exactly this list, in this order (absent entries count as much as present)")

    def test_what_is_never_listed(self):
        obj, _ = self.queue()
        keys = [e["key"] for e in obj["entries"]]
        for absent in ("the okafor family", "other northfield leaders", "northfield board members and halden leaders",
                       "ruth okonkwo", "tilde brand", "gerrit valdez", "priya anand"):
            with self.subTest(absent=absent):
                self.assertNotIn(absent, keys)

    def test_one_entry_per_person_whatever_the_spelling(self):
        obj, _ = self.queue()
        kemal = [e for e in obj["entries"] if e["key"] == "kemal arslan"]
        self.assertEqual(len(kemal), 1, "two spellings of one name became two entries")
        self.assertEqual(kemal[0]["spellings"], ["Kemal Arslan", "kemal arslan"])

    def test_a_possible_match_is_named_and_nothing_is_written(self):
        before = _snapshot(self.queue_studio.root)
        obj, _ = self.queue()
        self.assertEqual(_snapshot(self.queue_studio.root), before, "the queue wrote to the Studio")
        berg = [e for e in obj["entries"] if e["key"] == "bergstrand"]
        self.assertEqual(len(berg), 1, "the partial-name entry is not keyed by its folded name")
        self.assertEqual([(m["uid"], m["basis"]) for m in berg[0]["possible_matches"]],
                         [(UMA, 'part of "Uma Bergstrand"')])

    def test_the_same_bytes_on_every_run(self):
        first, _ = self.queue()
        again = run_tool(self.queue_studio, "unresolved", "--profiles", str(PROFILES), "--json")
        self.assertEqual(again.stdout, json.dumps(first, ensure_ascii=False, indent=2) + "\n")
        text = [run_tool(self.queue_studio, "unresolved", "--profiles", str(PROFILES)).stdout for _ in range(2)]
        self.assertEqual(text[0], text[1])

    def test_without_profiles_no_stub_is_read(self):
        obj, _ = self.tool_json(self.queue_studio, "unresolved", expect=0)
        self.assertEqual([self.project(e) for e in obj["entries"]],
                         [q[:7] + ([],) + q[8:] for q in QUEUE if q[0] != "rosalind pike"])

    def test_an_empty_queue_is_a_sentence(self):
        """Orpheus O44's walk: with nothing to list, the text is a sentence, never a header ending in a
        colon over nothing. The object is unchanged: `entries` is an empty list."""
        tool = _tool()
        obj, _ = self.tool_json(self.queue_studio, "unresolved", expect=0)
        empty = dict(obj, entries=[])
        lines = tool.render(empty).splitlines()
        self.assertEqual(lines, ["No name appears without a record."])
        self.assertEqual(empty["entries"], [])


def _audit_studio() -> PeopleStudio:
    if "audit" not in _STUDIOS:
        task = {"uid": "fe0400000099", "type": "task", "title": f"Call Marisol on {UK_PHONE} or write to {PERSONAL_ADDRESS}",
                "status": "new", "state": "active", "requested_by": FOUNDER, "requested_of": FOUNDER, "refs": [],
                "extraction_scope": "argo-private", "created": "2026-10-07", "created_by": "fixture",
                "modified": "2026-10-07", "modified_by": "fixture", "schema_version": 2, "capsule_version": "4.10",
                "governed_by": "8dd772a0"}
        company = {"uid": "fe0800000099", "type": "company", "title": "Harbour Light Partners",
                   "name": "Harbour Light Partners", "status": "proposed", "state": "active", "principal": None,
                   "aliases": [], "not_to_be_confused_with": [], "identifiers": {"email_work": COMPANY_ADDRESS},
                   "identifier_sources": {}, "roles": [], "facts": [], "relationship_owners": [],
                   "extraction_scope": "argo-private", "created": "2026-10-07", "created_by": "fixture",
                   "modified": "2026-10-07", "modified_by": "fixture", "schema_version": 2, "capsule_version": "1.0",
                   "governed_by": "8dd772a0"}

        def record(fm, body):
            return "---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000) + "---\n\n" + body

        _STUDIOS["audit"] = PeopleStudio("world", label="audit", planted={
            "fe0400000099.md": record(task, f"# {task['title']}\n\nHer other number is {US_PHONE}.\n"),
            "fe0800000099.md": record(company, "# Harbour Light Partners\n\n## Who\nA planted company.\n")})
    return _STUDIOS["audit"]


class AuditCoversEveryRecordKind(_ToolCase):
    """AC10: the audit runs the shared person, company and interaction check families over the corpus
    and the shared contact scan over the titles and text of the tasks the tool can return, reports
    each violation by record and field, and exits 1 on any; a work address passes only on a person."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.clean = studio("answers")
        cls.planted = _audit_studio()

    def test_a_clean_corpus_passes(self):
        obj, _ = self.tool_json(self.clean, "audit", expect=0)
        self.assertEqual((obj["result"], obj["violations"]), ("PASS", []))
        self.assertTrue(all(obj["checked"].get(kind, 0) > 0 for kind in ("person", "company", "interaction", "task")),
                        obj["checked"])

    def test_a_task_holding_contact_details_fails_by_record_and_field(self):
        obj, proc = self.tool_json(self.planted, "audit", expect=1)
        self.assertEqual(obj["result"], "FAIL")
        on_task = sorted((v["field"], v["check"]) for v in obj["violations"] if v["uid"] == "fe0400000099")
        # the title holds a UK number and a personal address; the body repeats the title as its heading
        # and adds a US number, so the body carries all three
        self.assertEqual([field for field, _check in on_task], ["body", "body", "body", "title", "title"],
                         "the task's title and body are not each named, one violation per detail")
        for value in (UK_PHONE, US_PHONE, PERSONAL_ADDRESS, COMPANY_ADDRESS):
            self.assertNotIn(value, proc.stdout, "the audit printed the contact detail it found")

    def test_a_work_address_passes_only_on_a_person(self):
        obj, _ = self.tool_json(self.planted, "audit", expect=1)
        company = [v for v in obj["violations"] if v["uid"] == "fe0800000099"]
        self.assertTrue(any(v["field"] == "identifiers.email_work" for v in company), company)
        persons = [v for v in obj["violations"] if v.get("kind") == "person"]
        self.assertEqual(persons, [], "a person's work address was reported")

    def test_the_shared_rules_are_imported_never_copied(self):
        tree = _parse(ANSWERS_LIB)
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "lib"
                    for a in n.names}
        self.assertTrue({"personal_contact", "person_checks", "company_checks", "interaction_checks"} <= imported,
                        imported)
        used = {f"{n.value.id}.{n.attr}" for n in ast.walk(tree)
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
        self.assertTrue({"personal_contact.scan", "person_checks.run_all_person_checks",
                         "company_checks.run_all_company_checks",
                         "interaction_checks.run_all_interaction_checks"} <= used,
                        "the audit does not run the shared families and the shared scan")
        self.assertIn("personal_contact.scan", _called_names(tree))
        for path in (TOOL, INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB):
            assigned = {t.id for n in ast.walk(_parse(path)) if isinstance(n, ast.Assign) for t in n.targets
                        if isinstance(t, ast.Name)}
            self.assertFalse(assigned & {"PHONE", "EMAIL", "PHONE_RE", "EMAIL_RE"}, f"{path.name} keeps its own rule")

    def test_the_audit_never_writes(self):
        before = _snapshot(self.planted.root)
        self.tool_json(self.planted, "audit", expect=1)
        self.assertEqual(_snapshot(self.planted.root), before, "the audit wrote to the Studio")


# ==== AC9: the briefing =============================================================================
NORTHFIELD, HALDEN, INGRID = "fe0500000060", "fe0100000003", "fe0100000007"
MARISOL, ILSE, TOR = "fe0100000013", "fe0a00000031", "fe0a00000021"
PLANTED_DIRECT = "fe0b10000001"
HALDEN_SEAT = "Halden Capital (inference, Unverified)"
TOR_REPRESENTS = "Northfield (inferred from the board papers, not confirmed)"
SECTIONS = ("who", "organization", "board", "how_you_met", "where_you_stand", "what_is_open", "who_owns",
            "recent_history", "copied_on", "flagged_statements", "not_known")
BRIEF_SRC = "fe0300000010"


def _brief_studio() -> PeopleStudio:
    """world/ and brief/ (a board seat at an organization no company record carries)."""
    if "brief" not in _STUDIOS:
        _STUDIOS["brief"] = PeopleStudio(("world", "brief"), label="brief")
    return _STUDIOS["brief"]


def _brief_planted_studio() -> PeopleStudio:
    """world/ and brief/, plus three things built from parts at run time, never stored (the corpus's
    rule for contact details): a direct email whose summary holds a phone (the brief must refuse,
    naming it); the reference's dossier note with the personal address and mobile it held (the
    reference's AC20: they must never reach a briefing); and Tor Ekberg, a LEGAL record (it passes the
    person check families) whose seat's `represents` string says it was inferred: printed exactly as
    recorded, never parsed into a label (Metis's settlement of finding 9, relayed by Talos T110)."""
    if "brief-planted" not in _STUDIOS:
        def record(fm, body):
            return "---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000) + "---\n\n" + body
        prov = {"extraction_scope": "argo-private", "created": "2026-10-07", "created_by": "fixture",
                "modified": "2026-10-07", "modified_by": "fixture", "schema_version": 2, "capsule_version": "1.0",
                "governed_by": "8dd772a0"}
        summary = f"Wen asked Priya to call her on {UK_PHONE} about the board pack."
        email = {"uid": PLANTED_DIRECT, "type": "interaction", "title": "2026-06-02 Wen Castellanos writes to Priya",
                 "status": "active", "state": "active", "interaction_type": "email", "occurrence": "occurred",
                 "occurred": "2026-06-02",
                 "participants": [{"party": WEN, "name": "Wen Castellanos", "role": "author"},
                                  {"party": PRIYA, "name": "Priya Anand", "role": "recipient"}],
                 "source": {"uid": BRIEF_SRC, "where": "the export", "basis": "summary"}, "level": "unverified",
                 "summary": summary, **prov}
        tor = {"uid": TOR, "type": "person", "title": "Tor Ekberg", "name": "Tor Ekberg", "status": "active",
               "state": "active", "principal": TOR, "aliases": [], "not_to_be_confused_with": [], "identifiers": {},
               "identifier_sources": {},
               "affiliations": [{"org": "Halden Capital", "role": "Board observer", "level": "unverified",
                                 "represents": TOR_REPRESENTS, "source": BRIEF_SRC}],
               "facts": [], "relationship_owners": [], "description": "Holds an observer seat at Halden Capital.",
               **prov}
        dossier = (FIXTURES / "world" / "fe0300000008.md").read_text(encoding="utf-8")
        dossier += f"\nHer own address is {PERSONAL_ADDRESS} and her mobile {US_PHONE}.\n"
        _STUDIOS["brief-planted"] = PeopleStudio(("world", "brief"), label="brief-planted", planted={
            f"{PLANTED_DIRECT}.md": record(email, f"# {email['title']}\n\n## What happened\n{summary}\n"),
            f"{TOR}.md": record(tor, f"# Tor Ekberg\n\n## Who\nHolds an observer seat at Halden Capital.\n\n"
                                     f"## Sources\n- [{BRIEF_SRC}]({BRIEF_SRC}.md)\n"),
            "fe0300000008.md": dossier})
    return _STUDIOS["brief-planted"]


#: The three people of the first-line pin: the key of each one's one identifier is the only thing that differs, and the briefing is asked
#: for by the identifier's VALUE (reg-77xx), so the first line reads `<name> (person), matched on identifier <KEY>.`
HEADER_CLEAN_KEY, HEADER_EMAIL_KEY, HEADER_PHONE_KEY = "registry-id", PERSONAL_ADDRESS, UK_PHONE
HEADER_PEOPLE = (("fe0d00000001", "Key Probe Clean", HEADER_CLEAN_KEY, "reg-7741"),
                 ("fe0d00000002", "Key Probe Mail", HEADER_EMAIL_KEY, "reg-7742"),
                 ("fe0d00000003", "Key Probe Phone", HEADER_PHONE_KEY, "reg-7743"))


def _brief_header_studio() -> PeopleStudio:
    """world/ and brief/, plus three people built at run time (never stored: the corpus's rule for contact details) whose ONLY
    contact-bearing datum is the KEY of an identifier. The first line of a briefing, `<name> (<kind>), matched on <basis>.`, repeats
    every other datum it carries in the body; the basis of an identifier match is `identifier <key>` and the brief's body lists no
    identifier, so the key is printed on the first line and nowhere else (Metis G152's reachability finding, T112's probe)."""
    if "brief-header" not in _STUDIOS:
        prov = {"extraction_scope": "argo-private", "created": "2026-10-07", "created_by": "fixture", "modified": "2026-10-07",
                "modified_by": "fixture", "schema_version": 2, "capsule_version": "1.0", "governed_by": "8dd772a0"}
        planted = {}
        for uid, name, key, value in HEADER_PEOPLE:
            fm = {"uid": uid, "type": "person", "title": name, "name": name, "status": "active", "state": "active", "principal": uid,
                  "aliases": [], "not_to_be_confused_with": [], "identifiers": {key: value}, "identifier_sources": {key: BRIEF_SRC},
                  "affiliations": [], "facts": [], "relationship_owners": [], "description": "A first-line probe record.", **prov}
            planted[f"{uid}.md"] = ("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000) + "---\n\n"
                                    f"# {name}\n\n## Who\nA first-line probe record.\n")
        _STUDIOS["brief-header"] = PeopleStudio(("world", "brief"), label="brief-header", planted=planted)
    return _STUDIOS["brief-header"]


def _parents(tree: ast.AST) -> dict:
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


class BriefIsDeterministicAndScanned(_ToolCase):
    """AC9, under Talos T110's phase-4 rulings: the briefing composes SIX answer objects (introduction
    chain, last discussed, owners, open items, profile, board), all built in lib/people_answers, and
    reads no record and no index itself; `--as-of` is its one clock input; it is rendered under boards/
    only (default boards/local/people/<uid>-<as-of>.md, never committed by the tool), after the shared
    contact scan; the board lists every current seat at the organization with `represents` exactly as
    recorded, and what it cannot see (a seat whose organization resolves to no company) is named under
    what is not known."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.built = _brief_studio()
        cls.planted = _brief_planted_studio()
        cls.header = _brief_header_studio()

    def brief(self, built, *args, expect=0):
        return self.tool_json(built, "brief", *args, expect=expect)

    def written(self, built, obj) -> Path:
        self.assertTrue(obj.get("written"), f"nothing was written: {obj.get('refusal')}")
        return built.root / obj["written"]

    # ---- the FIRST LINE is scanned too (Metis G152's review 1441, Argus 2637 as corrected by 2639) --------------------------
    def test_the_first_line_is_the_only_place_an_identifier_key_is_printed(self):
        """THE PREMISE OF THE PIN BELOW, held by its own test. A briefing is scanned as one text; a scan that skips its first line (Metis's
        exact mutation, `text.partition(chr(10))[2]`) changes an answer only for a datum that appears on the first line and nowhere
        after it. The name, a matched alias and a merged duplicate's old name are all repeated in the body, so a contact detail in any of
        them is seen either way; an identifier KEY is not (the body lists no identifier). If a later change prints the key in the body
        this test fails first and says so: the pin below would then pass under the mutation and pin nothing."""
        uid, name, key, value = HEADER_PEOPLE[0]
        obj, _ = self.brief(self.header, value, "--as-of", "2026-10-07")
        text = self.written(self.header, obj).read_text(encoding="utf-8")
        self.assertEqual(text.split("\n")[0], f"{name} (person), matched on identifier {key}.")
        self.assertEqual(text.count(key), 1, "the identifier key is printed beyond the first line: the first-line pin no longer isolates "
                                              "the first line, and the header-skip control has no teeth")

    def test_a_contact_detail_that_sits_only_on_the_first_line_never_reaches_a_briefing(self):
        for what, (uid, name, key, value) in (("an email address as the identifier key", HEADER_PEOPLE[1]),
                                              ("a phone number as the identifier key", HEADER_PEOPLE[2])):
            with self.subTest(what=what):
                before = _snapshot(self.header.root)
                obj, proc = self.brief(self.header, value, "--as-of", "2026-10-07", expect=1)
                self.assertEqual((obj["status"], obj["refusal"]["code"]), ("REFUSED", "brief-holds-contact-detail"))
                self.assertNotIn("written", obj)
                # The refusal is raised only when the TEXT scan finds the detail; the object scan then names where it sits in the answer.
                # The first line's datum is the match basis, so it is among the fields named.
                self.assertIn("who.party.basis", [item["field"] for item in obj["refusal"]["fields"]])
                # What must never happen is a WRITTEN briefing holding it: no file for this person appears under boards/ or anywhere else.
                self.assertEqual(_snapshot(self.header.root), before, "a refused briefing wrote into the Studio")
                self.assertEqual(sorted(p.name for p in (self.header.root / "boards").rglob(f"{uid}*")), [],
                                 "a briefing file exists for a person whose first line holds a contact detail")

    # ---- deterministic ------------------------------------------------------------------------------
    def test_one_date_gives_the_same_bytes_and_another_changes_only_the_header(self):
        first, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07")
        self.assertEqual(first["written"], f"boards/local/people/{WEN}-2026-10-07.md")
        one = self.written(self.built, first).read_bytes()
        again, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07")
        self.assertEqual(self.written(self.built, again).read_bytes(), one, "the same records and date differ")
        later, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-08")
        other = self.written(self.built, later).read_text(encoding="utf-8").splitlines()
        lines = one.decode("utf-8").splitlines()
        self.assertEqual(len(other), len(lines))
        differing = [(a, b) for a, b in zip(lines, other) if a != b]
        self.assertEqual(len(differing), 1, differing)
        self.assertIn("2026-10-07", differing[0][0])
        self.assertIn("2026-10-08", differing[0][1])
        self.assertEqual((first["as_of"], later["as_of"]), ("2026-10-07", "2026-10-08"))

    def test_the_date_defaults_to_today_and_is_printed(self):
        import datetime as _dt
        today = _dt.date.today().isoformat()
        obj, _ = self.brief(self.built, "Wen Castellanos")
        self.assertEqual(obj["as_of"], today)
        self.assertIn(f"As of {today}", self.written(self.built, obj).read_text(encoding="utf-8"))

    def test_no_clock_is_read_but_the_default_date(self):
        clocks = {"today", "now", "utcnow", "time", "time_ns", "monotonic", "perf_counter", "localtime", "gmtime"}

        def readers(path):
            return sorted({func.name for func in ast.walk(_parse(path)) if isinstance(func, ast.FunctionDef)
                           for n in ast.walk(func) if isinstance(n, ast.Call)
                           and getattr(n.func, "attr", getattr(n.func, "id", None)) in clocks})
        self.assertEqual(readers(TOOL), ["_as_of"], "the tool reads a clock beyond the default date")
        for path in (INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB):
            self.assertEqual(readers(path), [], f"{path.name} reads a clock")

    # ---- rendered under boards/ only ------------------------------------------------------------------
    def test_a_destination_outside_boards_is_refused_before_anything_is_written(self):
        boards = self.built.root / "boards" / "local"
        boards.mkdir(parents=True, exist_ok=True)
        outside = Path(tempfile.mkdtemp(prefix="people-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        link = boards / "escape"
        link.symlink_to(outside, target_is_directory=True)
        self.addCleanup(link.unlink)
        before = _snapshot(self.built.root)
        # a path with '..' is refused even when it would land inside boards/: the rule is the path's form
        for out in ("vault/files/brief.md", "boards/../vault/files/brief.md", "boards/local/../local/brief.md",
                    "boards/local/escape/brief.md", str(outside / "brief.md")):
            with self.subTest(out=out):
                obj, proc = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07", "--out", out, expect=2)
                self.assertEqual((obj["status"], obj["refusal"]["code"]), ("REFUSED", "out-not-contained"))
                self.assertEqual(obj["refusal"]["path"], out, "the refusal does not name the path given")
                self.assertNotIn("written", obj)
        self.assertEqual(_snapshot(self.built.root), before, "a refused destination wrote into the Studio")
        self.assertEqual(sorted(outside.iterdir()), [], "a refused destination wrote outside boards/")
        inside, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07", "--out",
                               "boards/local/people/before-the-call.md")
        self.assertEqual(inside["written"], "boards/local/people/before-the-call.md")

    # ---- scanned before it is written ---------------------------------------------------------------
    def test_a_planted_contact_detail_stops_the_write_naming_the_field(self):
        before = _snapshot(self.planted.root)
        obj, proc = self.brief(self.planted, "Wen Castellanos", "--as-of", "2026-10-07", expect=1)
        self.assertEqual((obj["status"], obj["refusal"]["code"]), ("REFUSED", "brief-holds-contact-detail"))
        named = {(f.get("record"), f.get("field", "").rsplit(".", 1)[-1]) for f in obj["refusal"]["fields"]}
        self.assertIn((PLANTED_DIRECT, "summary"), named)
        self.assertEqual(_snapshot(self.planted.root), before, "the briefing was written")
        self.assertNotIn("7946", proc.stdout, "the refusal printed the contact detail")
        text = run_tool(self.planted, "brief", "Wen Castellanos", "--as-of", "2026-10-07")
        self.assertEqual(text.returncode, 1)
        self.assertNotIn("7946", text.stdout)

    def test_personal_details_in_a_source_never_reach_a_briefing(self):
        """The reference's AC20, ported: the dossier note holds Marisol's personal address and mobile
        (planted from parts); no answer reads a note, so the briefing is written without them."""
        obj, _ = self.brief(self.planted, "Marisol Quade", "--as-of", "2026-10-07")
        text = self.written(self.planted, obj).read_text(encoding="utf-8")
        self.assertIs(obj["where_you_stand"]["no_direct_contact"], True)
        self.assertIn("No direct contact with Marisol Quade is on record", text)
        for detail in (PERSONAL_ADDRESS, US_PHONE, "0142"):
            self.assertNotIn(detail, text)

    # ---- the board ----------------------------------------------------------------------------------
    def test_a_directors_briefing_shows_the_whole_board(self):
        """The reference's AC5 case, ported: Wen Castellanos, a Northfield director, is briefed with the
        five-person board, the Halden seats marked by `represents` exactly as recorded."""
        obj, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07")
        self.assertEqual([(b["company"]["uid"], b["org"]) for b in obj["board"]], [(NORTHFIELD, "Northfield")])
        seats = {s["holder"]["uid"]: s for s in obj["board"][0]["seats"]}
        self.assertEqual(set(seats), {WEN, INGRID, BRAM, LUCIA, HAMID})
        self.assertEqual({uid: s["represents"] for uid, s in seats.items()},
                         {WEN: HALDEN_SEAT, INGRID: HALDEN_SEAT, BRAM: None, LUCIA: None, HAMID: None})
        self.assertEqual({s["inferred"] for s in seats.values()}, {False},
                         "a label was read from the represents string")
        text = self.written(self.built, obj).read_text(encoding="utf-8")
        self.assertIn("## The board of Northfield", text)
        self.assertEqual(text.count(f"represents {HALDEN_SEAT}"), 2)
        self.assertEqual(text.count("represents: none recorded"), 3)
        self.assertNotIn("(inferred)", text)
        about = {o["org"]: o for o in obj["organization"]}
        self.assertIn("A private equity owner of Northfield.",
                      [f["text"] for f in about["Halden Capital"]["about"]["facts"]])
        owned = obj["who_owns"]
        self.assertEqual((owned["kind"], owned["through"][0]["company"]["uid"]), ("through-organization", HALDEN))
        self.assertEqual([(o["rank"], o["owner"]["uid"]) for o in owned["through"][0]["owners"]],
                         [("ultimate", ODILE), ("second", TOMAS)])

    def test_a_seat_whose_organization_has_no_record_is_named_as_not_known(self):
        """Talos T110's ruling 2: what the board cannot see is visible. Ilse Dunmore's seat names
        'Northfeld', which resolves to no company: she is counted and named under what is not known,
        never silently left off the board."""
        obj, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07")
        unseen = [n for n in obj["not_known"] if n["kind"] == "board-seats-unresolved"]
        self.assertEqual(len(unseen), 1, obj["not_known"])
        self.assertEqual((unseen[0]["count"], [h["holder"]["uid"] for h in unseen[0]["seats"]],
                          [h["org"] for h in unseen[0]["seats"]]), (1, [ILSE], ["Northfeld"]))
        self.assertNotIn(ILSE, {s["holder"]["uid"] for s in obj["board"][0]["seats"]})
        self.assertIn("Ilse Dunmore", self.written(self.built, obj).read_text(encoding="utf-8"))

    def test_the_inferred_label_comes_from_the_statement_never_the_string(self):
        """Metis's settlement of finding 9 (relayed by Talos T110): `represents` is printed exactly as
        recorded. Tor Ekberg is a LEGAL record (the person check families pass it) whose represents
        string says it was inferred: the string is printed whole, and no label is read from it (no
        legal level or flag says inferred, so none is added). The Halden seats show the same (the
        board test asserts it)."""
        findings, _n, _defects = _lib("person_checks").run_all_person_checks(self.planted.root)
        self.assertEqual([f for f in findings if TOR in f and f.startswith("[ERROR]")], [],
                         "the fixture is not a legal person record")
        obj, _ = self.brief(self.planted, "Tor Ekberg", "--as-of", "2026-10-07")
        seats = obj["board"][0]["seats"]
        self.assertEqual([(s["holder"]["uid"], s["represents"], s["level"], s["inferred"]) for s in seats],
                         [(TOR, TOR_REPRESENTS, "unverified", False)])
        text = self.written(self.planted, obj).read_text(encoding="utf-8")
        self.assertIn(f"represents {TOR_REPRESENTS} [unverified;", text)
        self.assertNotIn("(inferred)", text)
        self.assertNotIn(("data", TOR), {(c.get("kind"), c.get("uid")) for c in obj["caveats"]})

    def test_the_organization_is_resolved_once_per_corpus(self):
        """Talos T110's ruling 2: the org-to-company resolution is built once per corpus (a cache), never
        a resolve per person per call."""
        idx, ans, res = _index(), _answers(), _resolve()
        corpus = idx.load_corpus(self.built.root)
        orgs = {a.get("org") for p in corpus.persons for a in (p.fm.get("affiliations") or [])
                if isinstance(a, dict) and isinstance(a.get("org"), str)}
        real, calls = res.Resolver.resolve, collections_counter()

        def spy(resolver, query):
            calls[query] += 1
            return real(resolver, query)
        self.assertTrue(hasattr(ans, "board"), "people_answers has no board answer")
        with mock.patch.object(res.Resolver, "resolve", spy):
            for _ in range(2):
                ans.board(corpus, "Wen Castellanos")
        resolved = {q: n for q, n in calls.items() if q in orgs}
        self.assertTrue(resolved, "no organization was resolved")
        self.assertEqual(set(resolved.values()), {1}, f"an organization was resolved more than once: {resolved}")

    def test_seat_words_are_whole_words(self):
        ans = _answers()
        self.assertTrue(hasattr(ans, "is_seat"), "people_answers has no seat-word rule")
        for role, seat in (("Board member", True), ("board  MEMBER", True), ("Director", True),
                           ("Non-executive director", True), ("Co-chair", True), ("Board observer", True),
                           ("Chairman", False), ("directory editor", False), ("Senior Advisor", False),
                           ("role not stated", False), (None, False)):
            with self.subTest(role=role):
                self.assertIs(ans.is_seat(role), seat)

    # ---- the sections, the composition, never a record -------------------------------------------
    def test_the_sections_come_in_the_spec_order(self):
        wen, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07")
        self.assertEqual(wen["sections"], list(SECTIONS))
        halden, _ = self.brief(self.built, "Halden Capital", "--as-of", "2026-10-07")
        self.assertEqual(halden["sections"], [s for s in SECTIONS if s != "board"])
        titles = ["## Who", "## The organization", "## The board of Northfield", "## How you met",
                  "## Where you stand", "## What is open", "## Who owns", "## Recent history", "## Copied on",
                  "## Flagged statements", "## What is not known"]
        text = self.written(self.built, wen).read_text(encoding="utf-8")
        positions = [text.find(title) for title in titles]
        self.assertNotIn(-1, positions, list(zip(titles, positions)))
        self.assertEqual(positions, sorted(positions), "the sections are out of the spec's order")

    def test_a_company_briefing_works(self):
        obj, _ = self.brief(self.built, "Halden Capital", "--as-of", "2026-10-07")
        self.assertEqual((obj["who"]["party"]["uid"], obj["who"]["party"]["kind"]), (HALDEN, "company"))
        self.assertIsNone(obj["board"])
        self.assertEqual([o["company"]["uid"] for o in obj["organization"]], [HALDEN])
        self.assertIn("A private equity owner of Northfield.",
                      [f["text"] for f in obj["organization"][0]["about"]["facts"]])
        self.assertEqual([(o["rank"], o["owner"]["uid"]) for o in obj["who_owns"]["owners"]],
                         [("ultimate", ODILE), ("second", TOMAS)])
        self.assertTrue(self.written(self.built, obj).is_file())

    def test_the_briefing_reads_no_record_and_no_index(self):
        """A briefing is a render of answer objects, never a second reading of the records: `briefing`
        and every `_brief*` helper pass the corpus only INTO the six answers, and touch no record field,
        no index, no file."""
        answers = {"profile", "board", "introduction_chain", "last_discussed", "owners", "open_items"}
        tree = _parse(ANSWERS_LIB)
        parents = _parents(tree)
        composers = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)
                     and (f.name == "briefing" or f.name.startswith("_brief"))]
        self.assertIn("briefing", {f.name for f in composers}, "people_answers has no briefing")
        for func in composers:
            for node in ast.walk(func):
                if isinstance(node, ast.Name) and node.id == "corpus" and not isinstance(parents.get(node), ast.arguments):
                    call = parents.get(node)
                    self.assertTrue(isinstance(call, ast.Call) and node in call.args
                                    and getattr(call.func, "id", None) in answers,
                                    f"{func.name} uses the corpus beyond asking an answer (line {node.lineno})")
                self.assertFalse(isinstance(node, ast.Attribute) and node.attr in ("fm", "body", "records"),
                                 f"{func.name} reads a record field (line {getattr(node, 'lineno', '?')})")
                self.assertFalse(isinstance(node, ast.Name) and node.id in (
                    "people_index", "governed_path", "sqlite3", "open", "Path", "personal_contact"),
                    f"{func.name} reaches past the answers (line {getattr(node, 'lineno', '?')})")

    def test_it_is_never_a_record_and_never_a_source(self):
        vault = self.built.root / "vault"
        before = _snapshot(vault)
        con = sqlite3.connect(f"file:{self.built.index}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        finally:
            con.close()
        obj, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07")
        self.assertTrue(obj["written"].startswith("boards/local/people/"), obj["written"])
        self.assertEqual(_snapshot(vault), before, "the briefing wrote under vault/")
        con = sqlite3.connect(f"file:{self.built.index}?mode=ro", uri=True)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM entries").fetchone()[0], rows)
        finally:
            con.close()
        corpus = _index().load_corpus(self.built.root)
        self.assertFalse([r for r in corpus.records.values() if "boards" in str(r.path)], "a briefing became a source")

    def test_the_json_object_carries_the_sections_as_fields(self):
        tool = _tool()
        obj, _ = self.brief(self.built, "Wen Castellanos", "--as-of", "2026-10-07")
        for key in SECTIONS + ("as_of", "sections", "built_from"):
            self.assertIn(key, obj)
        self.assertEqual(sorted(obj["built_from"]), sorted(
            ["profile", "board", "introduction_chain", "last_discussed", "owners", "open_items"]))
        text = run_tool(self.built, "brief", "Wen Castellanos", "--as-of", "2026-10-07")
        self.assertEqual(text.stdout, tool.render(obj) + "\n")


def collections_counter():
    import collections
    return collections.Counter()


# ==== AC12: the corpus and its portability ==========================================================
#: AC12's list: the behaviours the reference left untested, each needing a fixture (verbatim).
AC12_BEHAVIOURS = (
    "a misspelling", "a unique partial name", "the `me` alias", "a cc or bcc touching the principal",
    "a scheduled meeting", "a departed owner", "a level note", "undated interactions", "mixed date precision",
    "two records sharing an identifier", "a basis and level mismatch", "a task holding personal details",
    "accented and non-Latin names", "an unknown level", "a company briefing", "a stub profile",
    "a `group: true` participant", "one name spelled two ways", "each error exit")
#: Fixtures built at run time (from parts, or born through the real minter and filled), never stored:
#: ref -> the builder in this module that makes them.
RUNTIME_FIXTURES = {
    "runtime:structured/summary-sourced": "_structured_studio",
    "runtime:structured/unknown-level": "_structured_studio",
    "runtime:audit/fe0400000099": "_audit_studio",
    "runtime:no-index": "AnswersAreStructured.test_the_exit_codes_come_from_the_one_table",
    "runtime:usage": "AnswersAreStructured.test_the_exit_codes_come_from_the_one_table",
}
#: AC12's coverage: each behaviour, the fixtures that carry it, and the test that asserts it. EVERY
#: fixture named must be present: the reference's port alone (world/'s ported records and its two
#: profiles) covers none of these behaviours whole.
COVERAGE = {
    "a misspelling": [("world/fe0100000014", "IdentityResolvesWithItsBasis.test_a_single_token_typo_is_maybe_close_to"),
                      ("brief/fe0a00000031", "BriefIsDeterministicAndScanned."
                                             "test_a_seat_whose_organization_has_no_record_is_named_as_not_known")],
    "a unique partial name": [("world/fe0200000019", "IdentityResolvesWithItsBasis."
                                                     "test_jules_is_maybe_because_another_jules_has_no_record"),
                              ("queue/fe0910000002", "UnresolvedQueueIsDefinedAndDeterministic."
                                                     "test_a_possible_match_is_named_and_nothing_is_written")],
    "the `me` alias": [("world/fe0600000001", "ThePrincipalIsDerived."
                                              "test_the_registered_principal_resolves_to_its_one_person_record"),
                       ("world/fe0500000052", "ThePrincipalIsDerived."
                                              "test_the_registered_principal_resolves_to_its_one_person_record")],
    "a cc or bcc touching the principal": [("answers/fe0900000012", "LastDiscussedUsesTheOneDefinition."
                                            "test_a_cc_is_copied_on_and_a_direct_email_counts_in_both_directions"),
                                           ("answers/fe0900000013", "LastDiscussedUsesTheOneDefinition."
                                            "test_a_cc_is_copied_on_and_a_direct_email_counts_in_both_directions")],
    "a scheduled meeting": [("world/fe0700000003", "LastDiscussedUsesTheOneDefinition."
                                                   "test_scheduled_and_invited_only_never_count"),
                            ("answers/fe0900000014", "LastDiscussedUsesTheOneDefinition."
                                                     "test_scheduled_and_invited_only_never_count")],
    "a departed owner": [("answers/fe0800000020", "OwnersAreDeclaredNeverInferred."
                          "test_an_owner_whose_affiliations_are_all_former_carries_a_departed_warning")],
    "a level note": [("brief/fe0b20000001", "CorpusAndPortability.test_a_level_note_travels_with_its_statement")],
    "undated interactions": [("answers/fe0900000005", "IntroductionChainReachesThePrincipal."
                                                      "test_several_chains_oldest_first_and_an_undated_step_last"),
                             ("answers/fe0900000024", "LastDiscussedUsesTheOneDefinition."
                                                      "test_the_three_record_case_under_every_input_order")],
    "mixed date precision": [("answers/fe0900000022", "LastDiscussedUsesTheOneDefinition."
                                                      "test_the_three_record_case_under_every_input_order"),
                             ("answers/fe0900000017", "LastDiscussedUsesTheOneDefinition."
                              "test_a_month_beside_a_day_inside_it_is_a_tie_and_a_later_month_is_ordered")],
    "two records sharing an identifier": [("world/fe0500000005", "SharedIdentifiersAreAmbiguous."
                                           "test_a_list_valued_duplicate_in_another_case_by_key_name_and_alias"),
                                          ("world/fe0500000006", "SharedIdentifiersAreAmbiguous."
                                           "test_a_list_valued_duplicate_in_another_case_by_key_name_and_alias")],
    "a basis and level mismatch": [("runtime:structured/summary-sourced", "AnswersAreStructured."
                                    "test_a_data_problem_is_a_caveat_naming_the_record_never_an_exception")],
    "a task holding personal details": [("runtime:audit/fe0400000099", "AuditCoversEveryRecordKind."
                                         "test_a_task_holding_contact_details_fails_by_record_and_field")],
    "accented and non-Latin names": [("world/fe0500000001", "IdentityResolvesWithItsBasis."
                                                            "test_names_are_folded_for_comparison_only"),
                                     ("world/fe0500000002", "IdentityResolvesWithItsBasis."
                                                            "test_a_non_latin_name_is_compared_as_its_folded_text"),
                                     ("world/fe0500000003", "IdentityResolvesWithItsBasis."
                                                            "test_a_non_latin_name_is_compared_as_its_folded_text")],
    "an unknown level": [("runtime:structured/unknown-level", "AnswersAreStructured."
                          "test_a_data_problem_is_a_caveat_naming_the_record_never_an_exception")],
    "a company briefing": [("world/fe0100000003", "BriefIsDeterministicAndScanned.test_a_company_briefing_works"),
                           ("world/fe0500000060", "BriefIsDeterministicAndScanned."
                                                  "test_a_directors_briefing_shows_the_whole_board")],
    "a stub profile": [("profiles/rosalind-pike.md", "UnresolvedQueueIsDefinedAndDeterministic."
                                                     "test_the_whole_queue_in_order"),
                       ("profiles/gerrit-valdez.md", "UnresolvedQueueIsDefinedAndDeterministic."
                                                     "test_what_is_never_listed")],
    "a `group: true` participant": [("queue/fe0910000001", "UnresolvedQueueIsDefinedAndDeterministic."
                                                           "test_what_is_never_listed")],
    "one name spelled two ways": [("queue/fe0910000001", "UnresolvedQueueIsDefinedAndDeterministic."
                                                         "test_one_entry_per_person_whatever_the_spelling")],
    "each error exit": [("registry-none/fe0600000001", "ThePrincipalIsDerived."
                                                       "test_no_person_record_for_the_principal_is_a_named_refusal"),
                        ("runtime:usage", "AnswersAreStructured.test_the_exit_codes_come_from_the_one_table"),
                        ("runtime:no-index", "AnswersAreStructured.test_the_exit_codes_come_from_the_one_table")],
}
#: The reference's own synthetic fixture, as ported (README.md, Provenance): its parties, interactions,
#: source notes and tasks (world/fe01 to fe04) and its two profiles (ola.md, renamed; priya-anand.md).
REFERENCE_PORT = re.compile(r"^world/fe0[1-4][0-9a-f]{8}(\.md)?$|^profiles/(ola-brandvold|priya-anand)\.md$")
#: Founder, sibling-Studio and product names the shipped files must not carry, and absolute paths.
FORBIDDEN_NAMES = re.compile(r"mindbridge|cosmo|maziarz|\bmike\b", re.IGNORECASE)
ABSOLUTE_PATH = re.compile(r"(?:^|[^A-Za-z0-9_.:/-])/(?:Users|home|private|var|tmp|Volumes|opt)/|\b[A-Za-z]:\\\\")
#: Python 3.10+ forms and calls the floor (3.9) rejects or the brief names.
NEWER_NODES = ("Match", "TryStar", "TypeAlias")
NEWER_CALLS = ("removeprefix", "removesuffix", "pairwise", "bit_count", "aiter", "anext")
#: The standard-library modules the tool and its libraries import, beside the Studio's own lib/ and the
#: YAML library the Studio already requires.
ALLOWED_IMPORTS = frozenset({"__future__", "argparse", "collections", "contextlib", "dataclasses", "datetime",
                             "difflib", "importlib", "io", "json", "os", "pathlib", "re", "sqlite3", "sys",
                             "typing", "unicodedata", "yaml", "lib"})


def _resolvable(name: str) -> bool:
    if "." in name:
        cls, method = name.split(".", 1)
        return hasattr(globals().get(cls), method)
    return callable(globals().get(name))


def _fixture_inventory() -> set:
    """Every fixture the corpus holds ('folder/uid' for a record, 'folder/file' for any file) and every
    run-time fixture whose builder exists."""
    found = set()
    for folder in sorted(p for p in FIXTURES.iterdir() if p.is_dir()):
        for path in folder.iterdir():
            found.add(f"{folder.name}/{path.name}")
            tail = path.stem.rsplit("-", 1)[-1]
            if re.fullmatch(r"fe[0-9a-f]{10}", tail):
                found.add(f"{folder.name}/{tail}")
    found |= {ref for ref, builder in RUNTIME_FIXTURES.items() if _resolvable(builder)}
    return found  # the inventory


def _shipped_files() -> list:
    return [TOOL, INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB] + sorted(p for p in FIXTURES.rglob("*") if p.is_file())


class CorpusAndPortability(_ToolCase):
    """AC12: the corpus and the portability are part of the deliverable. Every behaviour the reference
    left untested has its fixtures and its test (COVERAGE); the reference's 21 cases and its negative
    control are ported, as facts, with their provenance (test_the_reference_cases); the shipped files
    carry no founder, sibling-Studio or product name and no absolute path; the tool and its libraries
    hold to the Python 3.9 floor and import the standard library, the Studio's lib/ and YAML only.
    The scale measurement (2,000 people) is `--measure-scale`, never run by the suite: it is bulk, and
    it reports latency, never a verdict."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.world = studio("world")

    def test_every_behaviour_the_reference_left_untested_has_its_fixture(self):
        self.assertEqual(sorted(COVERAGE), sorted(AC12_BEHAVIOURS), "COVERAGE and AC12's list differ")
        inventory = _fixture_inventory()
        missing, untested = [], []
        for behaviour in AC12_BEHAVIOURS:
            for ref, test in COVERAGE[behaviour]:
                if ref not in inventory:
                    missing.append((behaviour, ref))
                if not _resolvable(test):
                    untested.append((behaviour, test))
        self.assertEqual(untested, [], "a behaviour names a test that does not exist")
        self.assertEqual(missing, [], "a behaviour has lost its fixture")

    def test_a_level_note_travels_with_its_statement(self):
        """AC12's 'a level note' (brief/fe0b20000001): the interaction capsule's level_note, what the
        level covers and what it does not, rides with the statement into the object and the text."""
        built = _brief_studio()
        note = "The export shows the email was sent; it does not show that Priya read it."
        obj, proc = self.tool_json(built, "last", "Ilse Dunmore", expect=0)
        self.assertEqual([(s["interaction"], s["level"], s["level_note"]) for s in obj["latest"]],
                         [("fe0b20000001", "sourced", note)])
        text = run_tool(built, "last", "Ilse Dunmore")
        self.assertIn(f"level note: {note}", text.stdout)

    def test_the_reference_cases(self):
        """The reference's 21 cases (its expected.yaml) and its negative control (NC1), ported as FACTS
        on the answer objects, never its wording ("a different implementation should reproduce the same
        FACTS", the reference's own note). All 22 ported. What changed in the port, and why:
        AC12's profile is ola-brandvold.md (the reference's ola.md, renamed: Talos T110's ruling 3);
        AC13's meetings are invitations on record (the port gave the reference's two invite-only
        meetings `occurrence: occurred` with `invited` roles), so they are listed as invited only, never
        as contact; AC20's and NC1's personal details are planted from parts at run time (the port
        redacted them; the corpus stores none), AC20's in the dossier note, NC1's on a planted task."""
        brief_planted, audit = _brief_planted_studio(), _audit_studio()

        def titles(items):
            return [i.get("title") for i in items or []]

        cases = [
            ("AC1", self.world, ("intro", "Ferdinand Lowe"), 0, lambda o: (
                [[(s["introducer"][0]["name"], s["introduced_to"][0]["name"], s["occurred"], s["level"])
                  for s in c["steps"]] for c in o["chains"]],
                [[("Corin Vasquez", "Odile Marsh", "2026-03-04", "unverified"),
                  ("Odile Marsh", "Priya Anand", "2026-03-05", "unverified")]])),
            ("AC2", self.world, ("last", "Marisol Quade"), 0, lambda o: (
                (o["no_direct_contact"], o["latest"], bool(o["closest"])), (True, [], True))),
            ("AC3", self.world, ("owner", "Halden Capital"), 0, lambda o: (
                [(w["rank"], w["owner"]["name"], w["level"]) for w in o["owners"]],
                [("ultimate", "Odile Marsh", "confirmed"), ("second", "Tomas Reyes", "confirmed")])),
            ("AC4", self.world, ("open", "Gerrit Valdez"), 0, lambda o: (
                (titles(o["linked"]), [t for t in titles(o["linked"]) + titles(o["found_by_name"])
                                        if "pricing sheet" in t], o["found_by_name"]),
                (["Attend Gerrit Valdez's first one or two prospect meetings"], [], []))),
            ("AC5", self.world, ("brief", "Wen Castellanos", "--as-of", "2026-10-07"), 0, lambda o: (
                ("A private equity owner of Northfield." in [f["text"] for i in o["organization"] if i["about"]
                                                              for f in i["about"]["facts"]],
                 [b["org"] for b in o["board"]],
                 sorted(s["holder"]["name"] for b in o["board"] for s in b["seats"]
                        if s["represents"] and "Halden Capital" in s["represents"]),
                 [(t["org"], t["owners"][0]["rank"], t["owners"][0]["owner"]["name"]) for t in o["who_owns"]["through"]],
                 "owner-coverage" in [n["kind"] for n in o["not_known"]], "not_known" in o["sections"]),
                (True, ["Northfield"], ["Ingrid Soderberg", "Wen Castellanos"],
                 [("Halden Capital", "ultimate", "Odile Marsh")], True, True))),
            ("AC6", self.world, ("check", "Hanna Keller"), 1, lambda o: (
                (o["status"], [(u["key"], u["interactions"]) for u in o["unrecorded"]]),
                ("NONE", [("hanna keller", 1)]))),
            ("AC7", self.world, ("check", "Garrit Valdez"), 0, lambda o: (
                (o["status"], [m["name"] for m in o["matches"]], o["party"]["not_to_be_confused_with"]),
                ("MATCH", ["Gerrit Valdez"], ["Garrit Vandenberg"]))),
            ("AC8", self.world, ("check", "Garrit"), 1, lambda o: (
                (o["status"], sorted(m["name"] for m in o["matches"])),
                ("AMBIGUOUS", ["Garrit Vandenberg", "Gerrit Valdez"]))),
            # The reference's ambiguity reading is superseded by Argus A212's settled AC2 tiers:
            # Priya is an exact alias; the other person's partial name is a lower tier.
            ("AC9", self.world, ("check", "Priya"), 0, lambda o: (
                (o["status"], [m["name"] for m in o["matches"]], o["basis"]),
                ("MATCH", ["Priya Anand"], 'alias "Priya"'))),
            ("AC10", self.world, ("check", "wen.castellanos@halden-capital.example"), 0, lambda o: (
                (o["status"], [m["name"] for m in o["matches"]], o["basis"]),
                ("MATCH", ["Wen Castellanos"], "identifier email_work"))),
            ("AC11", self.world, ("check", "36133d1b-3422-57cb-99a5-31b966018774"), 0, lambda o: (
                (o["status"], [m["name"] for m in o["matches"]], o["basis"]),
                ("MATCH", ["Ferdinand Lowe"], "identifier m365_person_id"))),
            ("AC12", self.world, ("check", "Ola Brandvold", "--profiles", str(PROFILES)), 1, lambda o: (
                (o["status"], [u["stub_profiles"] for u in o["unrecorded"]]), ("NONE", [["ola-brandvold.md"]]))),
            ("AC13", self.world, ("last", "Hamid Aziz"), 0, lambda o: (
                (o["no_direct_contact"], o["latest"], [i["interaction"] for i in o["invited_only"]]),
                (True, [], ["fe0200000020"]))),
            ("AC14", self.world, ("last", "Gerrit Valdez"), 0, lambda o: (
                ([(i["interaction"], i["occurred"]) for i in o["latest"]],
                 [i["interaction"] for i in o["latest"] if i["occurrence"] == "scheduled"]),
                ([("fe0200000013", "2026-05-04")], []))),
            ("AC15", self.world, ("check", "Wen Castelanos"), 0, lambda o: (
                (o["status"], [m["name"] for m in o["matches"]], o["basis"]),
                ("MATCH", ["Wen Castellanos"], 'alias "Wen Castelanos"'))),
            ("AC16", self.world, ("unresolved",), 0, lambda o: (
                {"rosa pellegrini", "kemal arslan", "ola brandvold", "hanna keller"} <= {e["key"] for e in o["entries"]},
                True)),
            ("AC17", self.world, ("owner", "Gerrit Valdez"), 0, lambda o: (
                (o["kind"], o["statement"]), ("none", "No owner declared."))),
            ("AC18", self.world, ("intro", "Odile Marsh"), 0, lambda o: (
                (o["chains"], o["introduced_to_principal"]), ([], False))),
            ("AC19", self.world, ("open", "Ferdinand Lowe"), 0, lambda o: (
                [(t["title"], t["link"]) for t in o["found_by_name"]],
                [("Prepare the Ferdinand Lowe 90-day plan review", "found by name, not linked")])),
            ("AC20", brief_planted, ("brief", "Marisol Quade", "--as-of", "2026-10-07"), 0, lambda o: (
                (o["where_you_stand"]["no_direct_contact"],
                 [d for d in (PERSONAL_ADDRESS, US_PHONE) if d in (brief_planted.root / o["written"]).read_text()]),
                (True, []))),
            ("AC21", self.world, ("audit",), 0, lambda o: (o["result"], "PASS")),
            ("NC1", audit, ("audit",), 1, lambda o: (
                (o["result"], {("task", v["field"]) for v in o["violations"] if v["uid"] == "fe0400000099"} >= {
                    ("task", "title"), ("task", "body")}), ("FAIL", True))),
        ]
        self.assertEqual(len(cases), 22, "the reference's 21 cases and its negative control")
        for case, built, args, code, fact in cases:
            with self.subTest(case=case):
                obj, _proc = self.tool_json(built, *args, expect=code)
                got, want = fact(obj)
                self.assertEqual(got, want, f"{case}: the reference's fact does not hold")

    def test_the_shipped_files_carry_no_forbidden_name_and_no_absolute_path(self):
        files = _shipped_files()
        self.assertGreater(len(files), 100, "the corpus was not read")
        found = []
        for path in files:
            text = path.read_text(encoding="utf-8")
            found += [(path.relative_to(ROOT).as_posix(), m.group(0)) for pattern in (FORBIDDEN_NAMES, ABSOLUTE_PATH)
                      for m in pattern.finditer(text)]
        self.assertEqual(found, [])

    def test_the_tool_and_its_libraries_hold_to_the_python_3_9_floor(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 9))
        problems = []
        for path in (TOOL, INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB):
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, feature_version=(3, 9))
            name = path.name
            future = any(isinstance(n, ast.ImportFrom) and n.module == "__future__"
                         and any(a.name == "annotations" for a in n.names) for n in tree.body)
            annotations = set()
            for node in ast.walk(tree):
                for ann in ([node.annotation] if isinstance(node, (ast.arg, ast.AnnAssign)) and node.annotation
                            else [node.returns] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                            and node.returns else []):
                    annotations |= set(ast.walk(ann))
            for node in ast.walk(tree):
                kind = type(node).__name__
                if kind in NEWER_NODES:
                    problems.append((name, node.lineno, kind))
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr) and (
                        node not in annotations or not future) and all(
                        isinstance(side, ast.Name) and side.id in ("int", "str", "float", "bool", "dict", "list",
                                                                   "tuple", "set", "bytes", "Path", "None")
                        or isinstance(side, ast.Constant) and side.value is None for side in (node.left, node.right)):
                    problems.append((name, node.lineno, "X | Y evaluated at run time"))
                if isinstance(node, ast.Attribute) and node.attr in NEWER_CALLS:
                    problems.append((name, node.lineno, node.attr))
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "zip" and any(
                        k.arg == "strict" for k in node.keywords):
                    problems.append((name, node.lineno, "zip(strict=)"))
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "dataclass" and any(
                        k.arg in ("slots", "kw_only") for k in node.keywords):
                    problems.append((name, node.lineno, "dataclass(slots/kw_only)"))
                modules = ([a.name for a in node.names] if isinstance(node, ast.Import)
                           else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                for module in modules:
                    top = module.split(".")[0]
                    if top not in ALLOWED_IMPORTS:
                        problems.append((name, node.lineno, f"imports {module}"))
                if isinstance(node, ast.ImportFrom) and node.module == "lib":
                    problems += [(name, node.lineno, f"lib.{a.name} is not the Studio's")
                                 for a in node.names if not (TOOLS / "lib" / f"{a.name}.py").is_file()]
        self.assertEqual(problems, [], "beyond the Python 3.9 floor, or beyond stdlib + lib/ + yaml")

    def test_the_scale_generator_writes_real_records(self):
        """The scale generator (`--measure-scale` runs it at 2,000 people; the suite never does) checked
        small: the same seed gives the same bytes, and its records pass the shipped check families on a
        real index build."""
        small = scale_records(people=12, interactions=30)
        self.assertEqual(small, scale_records(people=12, interactions=30), "the generator is not deterministic")
        kinds = collections_counter()
        for name, text in small.items():
            fm = yaml.safe_load(text.split("---\n", 2)[1])
            self.assertTrue(name.endswith(f"{fm['uid']}.md"), name)
            kinds[fm["type"]] += 1
        self.assertEqual((kinds["person"], kinds["interaction"]), (12, 30))
        built = PeopleStudio("world", label="scale-small", planted=small)
        _STUDIOS["scale-small"] = built
        for family in (_lib("person_checks").run_all_person_checks, _lib("company_checks").run_all_company_checks,
                       _lib("interaction_checks").run_all_interaction_checks):
            findings, n, defects = family(built.root)
            self.assertEqual(defects, 0, f"{family.__name__}: {[f for f in findings if f.startswith('[ERROR]')][:5]}")
        obj, _ = self.tool_json(built, "audit", expect=0)
        self.assertEqual(obj["result"], "PASS")


# ---- the scale measurement (AC12): written here, run only by --measure-scale (bulk; never a gate) ----
SCALE_SEED = 20261007
_SYLLABLES = ("ka", "lo", "mi", "ren", "sa", "to", "vel", "dra", "nis", "or", "pel", "quin", "ta", "bo", "ri", "sen")


def _scale_name(rng, words: int = 2) -> str:
    return " ".join("".join(rng.choice(_SYLLABLES) for _ in range(rng.randint(2, 3))).capitalize()
                    for _ in range(words))


def scale_records(people: int = 2000, interactions: int = 4000, *, companies: int = 50, seed: int = SCALE_SEED) -> dict:
    """{file name: record text}: synthetic persons, companies, source notes and interactions, invented
    names only, the same bytes for the same arguments. Uids start fe2 (people), fe3 (companies), fe4
    (notes) and fe5 (interactions), beside the world/ the measurement layers them on."""
    import random
    rng = random.Random(seed)
    prov = {"extraction_scope": "argo-private", "created": "2026-10-07", "created_by": "fixture",
            "modified": "2026-10-07", "modified_by": "fixture", "schema_version": 2, "capsule_version": "1.0",
            "governed_by": "8dd772a0"}

    def put(out, fm, body):
        out[f"{fm['uid']}.md"] = ("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000)
                                  + "---\n\n" + body)

    out, notes = {}, [f"fe4{i:09x}" for i in range(20)]
    for uid in notes:
        put(out, {"uid": uid, "type": "note", "title": f"Synthetic source {uid}", "captured_by": "fixture",
                  "description": "A synthetic source for the scale measurement.", "state": "active",
                  "extraction_scope": "argo-private", "created": "2026-10-07", "modified": "2026-10-07",
                  "schema_version": 2, "governed_by": "8dd772a0"},
            "A synthetic source for the scale measurement. It holds no contact details.\n")
    orgs = []
    for i in range(companies):
        uid, name = f"fe3{i:09x}", _scale_name(rng) + " Group"
        orgs.append(name)
        put(out, dict({"uid": uid, "type": "company", "title": name, "name": name, "status": "active",
                       "state": "active", "principal": PRIYA, "aliases": [], "not_to_be_confused_with": [],
                       "identifiers": {}, "identifier_sources": {}, "roles": [], "facts": [],
                       "relationship_owners": [], "description": "A synthetic company."}, **prov),
            f"# {name}\n\n## Who\nA synthetic company.\n\n## Sources\n- [{notes[0]}]({notes[0]}.md)\n")
    persons = []
    for i in range(people):
        uid, name = f"fe2{i:09x}", _scale_name(rng)
        persons.append((uid, name))
        role = rng.choice(("Board member", "Director of operations", "Analyst", "Advisor", "role not stated"))
        put(out, dict({"uid": uid, "type": "person", "title": name, "name": name, "status": "active",
                       "state": "active", "principal": uid, "aliases": [], "not_to_be_confused_with": [],
                       "identifiers": {}, "identifier_sources": {},
                       "affiliations": [{"org": rng.choice(orgs), "role": role, "level": "unverified",
                                         "source": rng.choice(notes)}],
                       "facts": [], "relationship_owners": [], "description": "A synthetic person."}, **prov),
            f"# {name}\n\n## Who\nA synthetic person.\n\n## Sources\n- [{notes[0]}]({notes[0]}.md)\n")
    for i in range(interactions):
        uid = f"fe5{i:09x}"
        kind = rng.choice(("email", "meeting", "call"))
        other = rng.choice(persons)
        month = rng.randint(1, 9)
        occurred = f"2026-{month:02d}" if rng.random() < 0.2 else f"2026-{month:02d}-{rng.randint(1, 28):02d}"
        if kind == "email":
            parts = [(PRIYA, "Priya Anand", "author"), (other[0], other[1], "recipient")]
        else:
            parts = [(PRIYA, "Priya Anand", "attended"), (other[0], other[1], "attended")]
        if rng.random() < 0.1:
            parts.append((None, _scale_name(rng), "mentioned"))
        title = f"{occurred} {kind} with {other[1]}"
        summary = f"A synthetic {kind} with {other[1]}."
        put(out, dict({"uid": uid, "type": "interaction", "title": title, "status": "active", "state": "active",
                       "interaction_type": kind, "occurrence": "occurred", "occurred": occurred,
                       "participants": [{"party": p, "name": n, "role": r} for p, n, r in parts],
                       "source": {"uid": rng.choice(notes), "where": "the export", "basis": "summary"},
                       "level": "unverified", "summary": summary, "description": summary}, **prov),
            f"# {title}\n\n## What happened\n{summary}\n")
    return out


def measure_scale(people: int = 2000, interactions: int = 4000, samples: int = 20) -> int:
    """Build world/ plus the generated records into one scratch Studio (a REAL index build, timed), then
    time each question over a sample of people, in process and through the tool. Prints; never a gate."""
    import random
    import statistics
    import time
    records = scale_records(people=people, interactions=interactions)
    started = time.perf_counter()
    built = PeopleStudio("world", label=f"scale-{people}", planted=records)
    build_seconds = time.perf_counter() - started
    idx, ans = _index(), _answers()
    started = time.perf_counter()
    corpus = idx.load_corpus(built.root)
    load_seconds = time.perf_counter() - started
    names = [yaml.safe_load(t.split("---\n", 2)[1])["name"] for n, t in sorted(records.items()) if n.startswith("fe2")]
    sample = random.Random(SCALE_SEED).sample(names, min(samples, len(names)))
    print(f"scale: {people} people, {interactions} interactions, {len(records)} generated records")
    print(f"  index build (world/ + generated): {build_seconds:.1f} s; load_corpus: {load_seconds:.2f} s")
    questions = (("check", lambda q: ans.check(corpus, q)), ("last", lambda q: ans.last_discussed(corpus, q)),
                 ("intro", lambda q: ans.introduction_chain(corpus, q)), ("owner", lambda q: ans.owners(corpus, q)),
                 ("open", lambda q: ans.open_items(corpus, q)), ("show", lambda q: ans.profile(corpus, q)),
                 ("board", lambda q: ans.board(corpus, q)),
                 ("brief (composed)", lambda q: ans.briefing(corpus, q, "2026-10-07")))
    for label, ask in questions:
        times = []
        for query in sample:
            started = time.perf_counter()
            ask(query)
            times.append(time.perf_counter() - started)
        print(f"  {label:<18} min {min(times) * 1000:8.1f} ms  median {statistics.median(times) * 1000:8.1f} ms  "
              f"max {max(times) * 1000:8.1f} ms  ({len(times)} queries)")
    for label, ask in (("unresolved", lambda: ans.unresolved(corpus)), ("audit", lambda: ans.audit(corpus))):
        started = time.perf_counter()
        ask()
        print(f"  {label:<18} {time.perf_counter() - started:8.2f} s (once)")
    for args in (("last", sample[0]), ("brief", sample[0], "--as-of", "2026-10-07"), ("unresolved",)):
        started = time.perf_counter()
        proc = run_tool(built, *args, "--json")
        print(f"  tool {' '.join(args[:1]):<13} {time.perf_counter() - started:8.2f} s end to end (exit {proc.returncode})")
    built.close()
    return 0


# ==== AC14: the build stays inside its substrate (static facts; no index build) ======================
TOOL_UID = "f01510457251"
#: The spec's committed_substrate (f01506d061f0), each path with the spec entry it is.
SUBSTRATE = {
    "vault/tools/tropo-people.py": "the people tool (NEW)",
    "vault/tools/lib/people_index.py": "the index reader (NEW)",
    "vault/tools/lib/people_resolve.py": "identity resolution (NEW)",
    "vault/tools/lib/people_answers.py": "the answers (NEW)",
    "vault/tools/tests/fixtures/people/": "the synthetic corpus (NEW, a folder)",
    TEST_REL: "the suite (NEW)",
}
#: Not substrate and never shipped: the builder's record, in the coordinator's workspace.
BUILDER_RECORD = "agents/talos/.tropo-capsule/workspace/t110/f01506d061f0-builder-p1-report.md"
#: B1's and B2's shared libraries (AC14): imported, never copied.
SHARED_LIBS = ("person_checks", "personal_contact", "company_checks", "interaction_checks", "direct_contact")
#: A catalog the tool must not enter by itself (the Toolbelt is Metis's decision, AC14).
CATALOG_MARKS = ("belt", "catalog", "00-index.jsonl", "00-archive-index.jsonl", "tropo-studio-map")


def _git(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


def _branch_changes(case: unittest.TestCase) -> list:
    """(status, path) for every tracked path that differs between the branch's merge base with
    origin/main and the working tree: what this build adds or changes, committed or not."""
    base = _git("merge-base", "HEAD", "origin/main")
    if base.returncode != 0:
        case.skipTest(f"SKIPPED, NOT PASSED: no merge base with origin/main here ({base.stderr.strip()[:200]}); "
                      "the containment check did not run")
    if _git("cat-file", "-e", f"{base.stdout.strip()}:{TOOL_REL}").returncode == 0:
        case.skipTest("SKIPPED, NOT PASSED: B3 already exists at the merge base; its NEW-file scope is a "
                      "pre-landing peer check. Replay the bound build candidate to verify that historical scope.")
    diff = _git("diff", "--name-status", "--no-renames", base.stdout.strip())
    case.assertEqual(diff.returncode, 0, diff.stderr[-500:])
    rows = [line.split("\t", 1) for line in diff.stdout.splitlines() if line.strip()]
    case.assertTrue(rows, "the branch changes nothing: the containment check has nothing to read")
    return [(status, path) for status, path in rows]


def _build_evidence(path: str) -> bool:
    """Non-product evidence, per A213's B3 gate ruling. Identity and memory paths are not exempt."""
    from lib import tool_log
    return bool(re.fullmatch(r"agents/[^/]+/\.tropo-capsule/workspace/.+", path)) or tool_log.is_observational(path)


def _scope_violations(changes) -> tuple:
    outside, not_added = [], []
    for status, path in changes:
        if _build_evidence(path):
            continue
        in_substrate = path in SUBSTRATE or any(path.startswith(p) for p in SUBSTRATE if p.endswith("/"))
        if not in_substrate:
            outside.append((status, path))
        elif status != "A":
            not_added.append((status, path))
    return outside, not_added


def _body_dumps(path: Path) -> dict:
    """{normalized body: function name} for every function with two statements or more after its
    docstring. The body is compared with its identifiers as written: a copy that renames its
    variables is outside what this check sees (named, not hidden)."""
    out = {}
    for func in ast.walk(_parse(path)):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = list(func.body)
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                and isinstance(body[0].value.value, str):
            body = body[1:]
        if len(body) >= 2:
            out[ast.dump(ast.Module(body=body, type_ignores=[]), include_attributes=False)] = func.name
    return out


class TheBuildStaysInItsSubstrate(unittest.TestCase):
    """AC14's static facts (its verdict is Metis's peer review; these are the checks a machine can
    make): the diff adds only the spec's substrate; no capsule changes; B1's and B2's libraries are
    imported, never copied; the tool carries its tool record and enters no catalog by itself."""

    def test_the_diff_adds_only_the_substrate(self):
        outside, not_added = _scope_violations(_branch_changes(self))
        self.assertEqual(outside, [], "the build changes files outside the spec's substrate list")
        self.assertEqual(not_added, [], "a substrate file is changed, not added (every entry is NEW)")

    def test_evidence_exemption_keeps_product_and_identity_changes_visible(self):
        from lib import tool_log
        allowed = [("A", TOOL_REL), ("M", BUILDER_RECORD),
                   ("A", "agents/reviewer/.tropo-capsule/workspace/proof.json"),
                   ("M", tool_log.OBSERVATIONAL_PATHS[0] + "fixture/run.jsonl"),
                   ("A", tool_log.OBSERVATIONAL_PATHS[1])]
        self.assertEqual(_scope_violations(allowed), ([], []))
        forbidden = [("A", "vault/tools/lib/unlisted_product.py"),
                     ("M", "agents/reviewer/.tropo-capsule/memory/agent-memory.md"),
                     ("M", ".tropo/toolbelt.md")]
        self.assertEqual(_scope_violations(allowed + forbidden), (forbidden, []),
                         "the evidence exemption hid a product, identity or catalog change")
        self.assertEqual(_scope_violations([("M", TOOL_REL)]), ([], [("M", TOOL_REL)]),
                         "the evidence exemption hid a non-NEW substrate change")

    def test_no_capsule_changes(self):
        touched = [(s, p) for s, p in _branch_changes(self)
                   if p.startswith("vault/capsules/") or p.endswith(".capsule.md") or "/capsules/" in p]
        self.assertEqual(touched, [], "the build adds or amends a capsule (AC14: it adds none and amends none)")

    def test_b1_and_b2_libraries_are_imported_never_copied(self):
        """The copied-body check: no function in the tool or its three libraries has the body of a
        function in B1's or B2's shared libraries; and the answers import every one of them."""
        shared = {}
        for name in SHARED_LIBS:
            for dump, func in _body_dumps(TOOLS / "lib" / f"{name}.py").items():
                shared[dump] = f"{name}.{func}"
        self.assertGreater(len(shared), 20, "the shared libraries were not read")
        copies = []
        for path in (TOOL, INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB):
            for dump, func in _body_dumps(path).items():
                if dump in shared:
                    copies.append(f"{path.name}:{func} is {shared[dump]}")
        self.assertEqual(copies, [], "a shared function's body is copied instead of imported")
        imported = {alias.name for node in ast.walk(_parse(ANSWERS_LIB)) if isinstance(node, ast.ImportFrom)
                    and node.module == "lib" for alias in node.names}
        self.assertTrue(set(SHARED_LIBS) <= imported, sorted(set(SHARED_LIBS) - imported))

    def test_the_tool_carries_its_record_and_the_approved_belt_entry(self):
        from lib import python_tool_frontmatter
        text = python_tool_frontmatter.tool_frontmatter(TOOL.read_text(encoding="utf-8"))
        self.assertIsNotNone(text, "the tool's module docstring carries no tool record")
        record = yaml.safe_load(text)
        expected = {"uid": TOOL_UID, "name": "tropo-people", "type": "tool", "status": "active", "owner": "talos",
                    "transport": "cli", "implementation_kind": "python-script", "script_path": TOOL_REL,
                    "governance_category": "read", "governed_by": "d5e1b4a3", "member_of": ["8dd772a0"],
                    "extraction_scope": "ship", "schema_version": 2, "created_by": "talos-t110",
                    "spawnable_by": ["all-executives", "all-companions"]}
        self.assertEqual({key: record.get(key) for key in expected}, expected)
        self.assertEqual(str(record.get("created")), "2026-10-07")
        for key in ("domain", "trigger_description", "cli_command", "input", "output"):
            self.assertTrue(record.get(key), f"the tool record has no {key}")
        # Metis's AC14 decision (event557, people-toolbelt-decision.md) supersedes the provisional no-belt pin.
        expected_belt = {"belt": True, "belt_moment": "find and read",
                         "belt_invocation": "python3 vault/tools/tropo-people.py check '<name>' --json",
                         "belt_example": "python3 vault/tools/tropo-people.py brief '<name>' --as-of YYYY-MM-DD"}
        self.assertEqual({k: record.get(k) for k in expected_belt}, expected_belt,
                         "the Toolbelt declaration differs from Metis's approved entry")
        entered = [(s, p) for s, p in _branch_changes(self)
                   if not _build_evidence(p) and any(mark in p.lower() for mark in CATALOG_MARKS)]
        self.assertEqual(entered, [], "the build writes a catalog")
        for path in (TOOL, INDEX_LIB, RESOLVE_LIB, ANSWERS_LIB):
            # the string literals only: a comment cannot write a catalog ("A BELT" in a comment of the
            # resolver means belt and braces)
            parsed = _parse(path)
            metadata_doc = parsed.body[0].value if path == TOOL and isinstance(parsed.body[0], ast.Expr) else None
            literals = [n.value.lower() for n in ast.walk(parsed)
                        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n is not metadata_doc]
            named = sorted({m for m in ("00-index.jsonl", "belt", "catalog") for text in literals if m in text})
            self.assertEqual(named, [], f"{path.name} names a catalog it could write")


# ==== controls ======================================================================================
IDX = "vault/tools/lib/people_index.py"
RES = "vault/tools/lib/people_resolve.py"
ANS = "vault/tools/lib/people_answers.py"
AC1, AC2, AC3, AC4 = ("ReadsTheIndexThenTheRecords", "IdentityResolvesWithItsBasis",
                      "SharedIdentifiersAreAmbiguous", "ThePrincipalIsDerived")
AC5, AC6, AC7, AC8 = ("IntroductionChainReachesThePrincipal", "LastDiscussedUsesTheOneDefinition",
                      "OwnersAreDeclaredNeverInferred", "OpenItemsAreLinkedOrLabelled")
AC10, AC11, AC13 = ("AuditCoversEveryRecordKind", "AnswersAreStructured", "UnresolvedQueueIsDefinedAndDeterministic")
AC14 = "TheBuildStaysInItsSubstrate"
AC9 = "BriefIsDeterministicAndScanned"
AC12 = "CorpusAndPortability"

#: name -> (class, [(file, anchor, replacement)], what the control removes). Every edit is in the code
#: under test (the caller), never in a helper it calls; every anchor must occur exactly once.
CONTROLS: dict = {
    # ---- AC1, the spec's control, and the phase-1 stand-in for its second -------------------------
    "walk-the-files": (AC1, [(
        IDX, "        rows = _candidate_rows(con, include_archived)\n",
        "        rows = [(p.name[:-3].rsplit(\"-\", 1)[-1], \"person\", None, None, None)  # CONTROL walk-the-files\n"
        "                for p in sorted((root / \"vault\" / \"files\").glob(\"*.md\"))]\n")],
        "the index query is replaced by a walk of vault/files: the query spy sees no candidate query and the "
        "unindexed file becomes a candidate"),
    "reader-repoints-participants": (AC1, [(
        IDX, "    lifecycle = _task_lifecycle(root, capsules, caveats)\n",
        "    for _rec in records.values():  # CONTROL reader-repoints-participants\n"
        "        for _part in (_rec.fm.get(\"participants\") or []) if _rec.type == \"interaction\" else []:\n"
        "            _old = records.get(str(_part.get(\"party\")))\n"
        "            if _old is not None and _old.fm.get(\"merged_into\"):\n"
        "                _part[\"party\"] = str(_old.fm[\"merged_into\"])\n"
        "    lifecycle = _task_lifecycle(root, capsules, caveats)\n")],
        "the reader re-points an interaction's participant through merged_into (the phase-1 stand-in for the "
        "spec's survivor-inherits-encounters, which needs the answers of the next phase)"),
    # ---- AC1, the records are read from their files ------------------------------------------------
    "assert-from-the-index-row": (AC1, [(
        IDX, "            fm, body = _read_record_file(path)\n",
        "            fm, body = dict(projected), \"\"  # CONTROL assert-from-the-index-row\n")],
        "the record's fields come from the index's fm_json projection instead of its file"),
    "slug-names-not-resolved": (AC1, [(
        IDX, "            path = governed_path.resolve_governed_path(uid, root, literal=hint, listing=listing)\n",
        "            path = root / \"vault\" / \"files\" / f\"{uid}.md\"  # CONTROL slug-names-not-resolved\n"
        "            path = path if path.is_file() else None\n")],
        "a record is opened only at <uid>.md, not through governed_path, so slug-prefixed files are missed"),
    "index-opened-writable": (AC1, [(
        IDX, "        con = sqlite3.connect(f\"file:{db}?mode=ro\", uri=True)\n",
        "        con = sqlite3.connect(str(db))  # CONTROL index-opened-writable\n")],
        "the index is opened read-write"),
    # ---- AC1, the stale check ----------------------------------------------------------------------
    "stale-check-removed": (AC1, [(
        IDX, "        reasons = _stale_reasons(row, fm, path, index_ns)\n",
        "        reasons = []  # CONTROL stale-check-removed\n")],
        "the selection fields are never compared with the index at load"),
    # phase 4 (Orpheus O44's walk): re-aimed, its old anchor (the unconditional mtime reason) is gone
    "stale-by-fields-only": (AC1, [(
        IDX, "        return path.stat().st_mtime_ns > index_ns\n",
        "        return False  # CONTROL stale-by-fields-only\n")],
        "a file modified after the index was built is not re-derived at load: its edit goes unnamed there"),
    "stale-by-mtime-unconditional": (AC1, [(
        IDX, "        if doubt and uid in self._touched:\n",
        "        if uid in self._touched:  # CONTROL stale-by-mtime-unconditional\n")],
        "the phase-1 mtime reason restored: a file touched after indexing is stale though its row is equal"),
    "mtime-doubt-dropped": (AC1, [(
        IDX, "        if doubt and uid in self._touched:\n",
        "        if False:  # CONTROL mtime-doubt-dropped\n")],
        "a touched row that cannot be re-derived loses the mtime reason beside its doubt"),
    "stale-ignores-columns": (AC1, [(
        IDX, "    for name, raw in zip(COLUMN_FIELDS, (typ, status, state)):\n",
        "    for name, raw in zip((), ()):  # CONTROL stale-ignores-columns\n")],
        "the index's type, status and state columns are not compared with the file"),
    "stale-ignores-projected-fields": (AC1, [(
        IDX, "    for name in PROJECTED_FIELDS:\n",
        "    for name in ():  # CONTROL stale-ignores-projected-fields\n")],
        "the scalars the index projects (merged_into, superseded_by, principal_uid, principal_class) are not "
        "compared with the file"),
    "answer-drops-stale-caveat": (AC1, [(
        RES, "        answer.caveats = self.corpus.stale_caveats(\n"
             "            [m.uid for m in answer.matches] + [f[\"uid\"] for m in answer.matches for f in m.merged_from])\n",
        "        answer.caveats = []  # CONTROL answer-drops-stale-caveat\n")],
        "an answer stops carrying the stale caveat of the record it used"),
    # ---- AC1, archived and superseded ----------------------------------------------------------------
    "archived-left-in": (AC1, [(
        IDX, "                if r.type == kind and (self.include_archived or not r.archived)]\n",
        "                if r.type == kind]  # CONTROL archived-left-in\n")],
        "archived records stay in the visible sets by default"),
    "superseded-kept": (AC1, [(
        IDX, "    if fm.get(\"superseded_by\"):\n",
        "    if False:  # CONTROL superseded-kept\n")],
        "a record with superseded_by whose state stayed active is current"),
    "archived-rows-always": (AC1, [(
        IDX, "    archived_types = current_types if include_archived else PARTY_TYPES\n",
        "    archived_types = current_types  # CONTROL archived-rows-always\n")],
        "the state filter is dropped: archived interactions and tasks are read by default"),
    "company-not-loaded": (AC1, [(
        IDX, "RECORD_TYPES = (\"person\", \"company\", \"interaction\", \"task\")\n",
        "RECORD_TYPES = (\"person\", \"interaction\", \"task\")  # CONTROL company-not-loaded\n")],
        "company records are not loaded (the reference's defect 8)"),
    # ---- AC1, merged parties -------------------------------------------------------------------------
    "merge-not-followed": (AC1, [(
        IDX, "            return MergeStep(survivor=target.uid)\n",
        "            return MergeStep(finding={\"kind\": \"merge-target-invalid\", \"uids\": [start.uid, target.uid],"
        " \"message\": \"control\"})  # CONTROL merge-not-followed\n")],
        "a merged duplicate never reaches its survivor"),
    "merge-follows-two-hops": (AC1, [(
        IDX, "            onward = str(target.fm[\"merged_into\"])\n",
        "            onward = str(target.fm[\"merged_into\"])\n"
        "            if self.get(onward) is not None and not self.get(onward).archived:  # CONTROL merge-follows-two-hops\n"
        "                return MergeStep(survivor=onward)\n")],
        "a two-hop chain is followed instead of named"),
    "merged-pair-is-two-destinations": (AC1, [(
        RES, "                return (\"dest\", step.survivor, rec)\n",
        "                return (\"dest\", rec.uid, rec)  # CONTROL merged-pair-is-two-destinations\n")],
        "the duplicate is its own destination: its old name is ambiguous with the alias its merge installed"),
    # ---- AC1, an unusable index ----------------------------------------------------------------------
    "unusable-index-answers-empty": (AC1, [(
        IDX, "    if isinstance(con, Refusal):\n        return con\n",
        "    if isinstance(con, Refusal):  # CONTROL unusable-index-answers-empty\n"
        "        return Corpus(root=root, include_archived=include_archived, records={}, caveats=[],\n"
        "                      task_lifecycle=None, index_path=\"\")\n")],
        "a missing, unreadable or incomplete index answers with an empty corpus instead of a named refusal"),
    # ---- AC1 (and AC8's ground), the task capsule's lifecycle ---------------------------------------
    "task-states-hard-coded": (AC1, [(
        IDX, "        statuses = tuple((s.value, s.terminal) for s in machine.states)\n",
        "        statuses = ((\"new\", False), (\"accepted\", False), (\"active\", False), (\"closed\", True))"
        "  # CONTROL task-states-hard-coded\n")],
        "the task statuses come back to a hard-coded set instead of the capsule's declaration"),
    # ---- AC2 -------------------------------------------------------------------------------------
    "part-of-is-a-match": (AC2, [(
        RES, "                status = MAYBE if len(part) == 1 else AMBIGUOUS\n",
        "                status = MATCH if len(part) == 1 else AMBIGUOUS  # CONTROL part-of-is-a-match\n")],
        "a unique partial name answers MATCH (the reference's defect 1): 'Jules' answers as Jules Fagerlund"),
    "fold-deletes-letters": (AC2, [(
        RES, "    return \" \".join(\"\".join(ch if ch.isalnum() else \" \" for ch in folded).split())\n",
        "    return \" \".join(\"\".join(ch for ch in str(text).lower().replace(\"_\", \" \").replace(\"-\", \" \")\n"
        "                            if ch in \"abcdefghijklmnopqrstuvwxyz0123456789@. \").split())"
        "  # CONTROL fold-deletes-letters\n")],
        "the reference's normalization returns: everything outside ASCII is deleted, so José García is "
        "'jos garca' and a non-Latin name is empty"),
    "last-first-ignored": (AC2, [(
        RES, "            elif (q_swapped and q_swapped == n_fold) or (n_swapped and n_swapped == folded):\n",
        "            elif False:  # CONTROL last-first-ignored\n")],
        "a 'Last, First' query is not reordered"),
    "close-to-whole-string-only": (AC2, [(
        RES, "    if len(q_tokens) <= len(n_tokens):\n",
        "    if False:  # CONTROL close-to-whole-string-only\n")],
        "close spelling compares whole names only (the reference's difflib), so a single-token typo is NONE"),
    "tiers-merged": (AC2, [(
        RES, '            strong = [k for k in keys if candidates[k]["strength"] == EXACT]\n',
        '            strong = [k for k in keys if candidates[k]["strength"] >= LAST_FIRST]\n')],
        "exact name/alias and Last-First are grouped; the exact-beats-last-first pin fails"),
    "partial-counts-beside-exact": (AC2, [(
        RES, "                chosen = strong\n",
        "                chosen = strong + part  # CONTROL partial-counts-beside-exact\n")],
        "a partial destination competes beside an exact; the Alex exact-beats-partial pin fails"),
    "identifier-before-uid": (AC2, [(
        RES, "        record = self.corpus.get(stripped)\n",
        "        if self._by_value.get(normalize_identifier(stripped)):  # CONTROL identifier-before-uid\n"
        "            return self._finish(text, [(self.corpus.get(h[\"uid\"]), KEY, f\"identifier {h['key']}\", h, 0.0)\n"
        "                                       for h in self._by_value[normalize_identifier(stripped)]], key_level=True)\n"
        "        record = self.corpus.get(stripped)\n")],
        "identifiers are compared before uids"),
    "names-before-identifiers": (AC2, [(
        RES, "        holders = self._by_value.get(normalize_identifier(stripped), [])\n",
        "        named = self._name_hits(stripped, folded)  # CONTROL names-before-identifiers\n"
        "        if any(hit[1] >= LAST_FIRST for hit in named):\n"
        "            return self._finish(text, named, key_level=False)\n"
        "        holders = self._by_value.get(normalize_identifier(stripped), [])\n")],
        "names are compared before identifiers"),
    "symbol-query-compared": (AC2, [(
        RES, "        if not folded:\n",
        "        if False:  # CONTROL symbol-query-compared\n")],
        "a query that folds to nothing is compared instead of refused (the reference matched every name)"),
    # ---- AC3 -------------------------------------------------------------------------------------
    "identifier-only-by-key-query": (AC3, [(
        RES, "        self._apply_shared(answer, chosen)\n",
        "        if key_level:  # CONTROL identifier-only-by-key-query\n"
        "            self._apply_shared(answer, chosen)\n")],
        "the reference's behaviour: a shared identifier is ambiguous only when the query is the key"),
    "identifier-case-sensitive": (AC3, [(
        RES, "    return \" \".join(str(value).split()).casefold()\n",
        "    return \" \".join(str(value).split())  # CONTROL identifier-case-sensitive\n")],
        "identifier values are compared without case folding"),
    "identifier-list-skipped": (AC3, [(
        RES, "                for raw in _strings(value):\n",
        "                for raw in ([] if isinstance(value, list) else _strings(value)):"
        "  # CONTROL identifier-list-skipped\n")],
        "list-valued identifiers are left out of the map (the spec's own partial regression)"),
    "identifier-keys-hard-coded": (AC3, [(
        RES, "            for key, value in ids.items():\n",
        "            for key, value in [(k, v) for k, v in ids.items() if k in (\"email_work\", \"m365_person_id\")]:"
        "  # CONTROL identifier-keys-hard-coded\n")],
        "only the two 0.1 keys are mapped (the reference's hard-coded keys)"),
    # ---- AC4 -------------------------------------------------------------------------------------
    "no-principal-means-no-record": (AC4, [(
        RES, "        if not persons:\n",
        "        if not persons:  # CONTROL no-principal-means-no-record\n"
        "            return Resolution(query=\"me\", status=NONE, basis=\"No conversation on record\")\n")],
        "the absent principal answers 'No conversation on record' (the reference's silently false output)"),
    "principal-any-class": (AC4, [(
        IDX, "            if rec.type not in REGISTRY_TYPES or rec.fm.get(\"principal_class\") != \"human\":\n",
        "            if rec.type not in REGISTRY_TYPES:  # CONTROL principal-any-class\n")],
        "an agent principal counts as the Studio's human principal"),
    "any-principal-uid-is-me": (AC4, [
        (RES, "        if not humans:\n", "        if not humans and False:  # CONTROL any-principal-uid-is-me\n"),
        (RES, "        human_uids = [h.uid for h in humans]\n",
         "        human_uids = [h.uid for h in humans] + [str(r.fm.get(\"principal_uid\")) for r in\n"
         "                                                self.corpus.records.values()\n"
         "                                                if r.type == \"person\" and r.fm.get(\"principal_uid\")]\n")],
        "the principal is guessed from any person's principal_uid, so the shipped seed (or an agent) passes"),
    "two-principal-records-pick-one": (AC4, [(
        RES, "        answer = Resolution(query=\"me\", status=MATCH if len(matches) == 1 else AMBIGUOUS,\n",
        "        answer = Resolution(query=\"me\", status=MATCH,  # CONTROL two-principal-records-pick-one\n")],
        "two person records for the principal answer MATCH"),
    # ==== phase 2 ====================================================================================
    # ---- Part 00: Talos T110's surviving mutants, as controls ------------------------------------
    "archived-person-is-the-principal": (AC4, [(
        RES, "                   if r.type == \"person\" and not r.archived and str(r.fm.get(\"principal_uid\") or \"\") "
             "in human_uids]\n",
        "                   if r.type == \"person\" and str(r.fm.get(\"principal_uid\") or \"\") in human_uids]"
        "  # CONTROL archived-person-is-the-principal\n")],
        "Talos T110's MR6: an archived person naming the principal counts as the principal"),
    "archived-principal-listed-by-default": (AC4, [(
        RES, "        archived_links = [] if not self.include_archived else [\n",
        "        archived_links = [  # CONTROL archived-principal-listed-by-default\n")],
        "an archived person naming the principal is named although archived records were not asked for"),
    "type-changed-record-kept": (AC1, [(
        IDX, "        if not isinstance(kind, str) or kind not in RECORD_TYPES + REGISTRY_TYPES:\n",
        "        if False:  # CONTROL type-changed-record-kept\n")],
        "Talos T110's MR9: a record whose file now declares a type the tool does not load is kept, unnamed"),
    "loaded-kind-change-dropped": (AC1, [(
        IDX, "        if not isinstance(kind, str) or kind not in RECORD_TYPES + REGISTRY_TYPES:\n",
        "        if not isinstance(kind, str) or kind not in RECORD_TYPES + REGISTRY_TYPES or kind != row[1]:"
        "  # CONTROL loaded-kind-change-dropped\n")],
        "a file that moved between two loaded types is left out instead of kept under the type it declares"),
    # ---- Part 0: the per-row stale check (AC1) --------------------------------------------------
    "stale-by-database-mtime-only": (AC1, [(
        IDX, "            self._check_row(uid)\n",
        "            pass  # CONTROL stale-by-database-mtime-only\n")],
        "the mtime-only check restored: no row is re-derived, so an edit before another row's refresh is unseen"),
    "row-check-ignores-removed-keys": (AC1, [(
        IDX, "        if key not in fresh and key not in INDEX_DERIVED_KEYS:\n",
        "        if False:  # CONTROL row-check-ignores-removed-keys\n")],
        "a key removed from the file since indexing is not seen"),
    "row-check-ignores-changed-keys": (AC1, [(
        IDX, "        if key != \"path\" and stored.get(key) != value:\n",
        "        if False:  # CONTROL row-check-ignores-changed-keys\n")],
        "a changed or added key is not seen"),
    "row-check-ignores-moves": (AC1, [(
        IDX, "    if stored.get(\"path\") != relative:\n",
        "    if False:  # CONTROL row-check-ignores-moves\n")],
        "a file that moved since indexing is not seen"),
    "answer-reads-fm-json": (AC1, [(
        ANS, "    declared = _owner_items(corpus, rec)\n",
        "    declared = _owner_items(corpus, rec) or (people_index._projection(corpus._index_rows.get(party))"
        ".get(\"relationship_owners\") or [])  # CONTROL answer-reads-fm-json\n")],
        "an answer reads the index's lossy fm_json projection"),
    "answer-reads-the-body": (AC1, [(
        ANS, "    rec = corpus.get(party)\n    terms = _name_terms(corpus, rec)\n",
        "    rec = corpus.get(party)\n    terms = _name_terms(corpus, rec) if rec.body is not None else []"
        "  # CONTROL answer-reads-the-body\n")],
        "an answer reads a record's body, which the row check cannot see"),
    "refusal-outside-the-table": (AC1, [(
        RES, "                              refusal=_refusal(\"query-has-no-letters\",\n",
        "                              refusal=_refusal(\"query-is-blank\",  # CONTROL refusal-outside-the-table\n")],
        "a refusal code that the one table does not list"),
    # ---- AC5 ------------------------------------------------------------------------------------
    "list-not-chain": (AC5, [(
        ANS, "    ends = [s for s in steps if principal in _uids(s[\"introduced_to\"])]\n",
        "    ends = list(steps)  # CONTROL list-not-chain\n")],
        "every introduction of X is listed without the endpoint test: a third party's introduction answers as "
        "the principal's"),
    "chain-joins-a-gap": (AC5, [(
        ANS, "             and _uids(t[\"introduced_to\"]) & _uids(step[\"introducer\"]) and not _definitely_later(t, step)]\n",
        "             and not _definitely_later(t, step)]  # CONTROL chain-joins-a-gap\n")],
        "a step joins the chain whoever it introduced X to: a broken chain is joined"),
    "introduced-to-counts": (AC5, [(
        ANS, "            if INTRODUCED in _roles(rec.fm, uid):\n",
        "            if {INTRODUCED, INTRODUCED_TO} & set(_roles(rec.fm, uid)):  # CONTROL introduced-to-counts\n")],
        "being introduced_to counts as being introduced"),
    "cc-counts-as-introduction": (AC5, [(
        ANS, "            if INTRODUCED in _roles(rec.fm, uid):\n",
        "            if {INTRODUCED, \"cc\"} & set(_roles(rec.fm, uid)):  # CONTROL cc-counts-as-introduction\n")],
        "being copied on an introduction counts as being introduced"),
    "newest-chain-first": (AC5, [(
        ANS, "    chains.sort(key=lambda c: (c[0][\"undated\"], c[0][\"first_day\"] or \"\", c[0][\"last_day\"] or \"\", "
             "c[0][\"interaction\"]))\n",
        "    chains.sort(key=lambda c: (c[0][\"undated\"], c[0][\"first_day\"] or \"\", c[0][\"last_day\"] or \"\", "
        "c[0][\"interaction\"]), reverse=True)  # CONTROL newest-chain-first\n")],
        "several chains are listed newest first"),
    "undated-chain-first": (AC5, [(
        ANS, "    chains.sort(key=lambda c: (c[0][\"undated\"], c[0][\"first_day\"] or \"\", c[0][\"last_day\"] or \"\", "
             "c[0][\"interaction\"]))\n",
        "    chains.sort(key=lambda c: (not c[0][\"undated\"], c[0][\"first_day\"] or \"\", c[0][\"last_day\"] or \"\", "
        "c[0][\"interaction\"]))  # CONTROL undated-chain-first\n")],
        "an undated step sorts first, not last"),
    "gap-dropped": (AC5, [(
        ANS, "            gaps.append({\"before\": first[\"interaction\"], \"unjoined\": other[\"interaction\"],\n",
        "            continue  # CONTROL gap-dropped\n"
        "            gaps.append({\"before\": first[\"interaction\"], \"unjoined\": other[\"interaction\"],\n")],
        "a step that does not connect is dropped silently instead of named as a gap"),
    # ---- AC6 ------------------------------------------------------------------------------------
    "local-direct-contact-rule": (AC6, [(
        ANS, "            if shared_contact.direct_contact(rec.fm, principal, uid):\n",
        "            if set(principal_roles) & {\"author\", \"recipient\", \"cc\", \"bcc\", \"attended\"} and "
        "set(party_roles) & {\"author\", \"recipient\", \"cc\", \"bcc\", \"attended\"}:"
        "  # CONTROL local-direct-contact-rule\n")],
        "the tool keeps its own direct-contact rule that counts a cc: the cc'd email answers as a direct contact"),
    "order-by-occurred-time": (AC6, [(
        ANS, "    latest = _latest_or_undated(direct)\n",
        "    latest = (lambda xs: sorted(xs, key=lambda s: s[\"occurred_time\"])[-1:]"
        " if len(xs) > 1 and all(s[\"occurred_time\"] for s in xs) else xs)(_latest_or_undated(direct))"
        "  # CONTROL order-by-occurred-time\n")],
        "same-day ties are broken by the free-string time: the disagreeing-strings fixture is ordered, not tied"),
    "group-the-ties": (AC6, [(
        ANS, "    out = [a for a in dated if not any(_definitely_later(b, a) for b in dated if b is not a)]\n",
        "    groups, current = [], []  # CONTROL group-the-ties\n"
        "    for item in sorted(dated, key=lambda i: (i[\"first_day\"], i[\"last_day\"])):\n"
        "        if current and item[\"first_day\"] > max(c[\"last_day\"] for c in current):\n"
        "            groups.append(current)\n"
        "            current = []\n"
        "        current.append(item)\n"
        "    if current:\n"
        "        groups.append(current)\n"
        "    out = groups[-1] if groups else []\n")],
        "overlapping records are grouped transitively: the three-record fixture returns A with B and C"),
    "survivor-inherits-encounters": (AC6, [(
        ANS, "    if corpus.include_archived:\n",
        "    if True:  # CONTROL survivor-inherits-encounters\n")],
        "the archived duplicate's interaction counts as the survivor's own by default (the spec's AC1 control, "
        "deferred to this phase)"),
    "copied-on-dropped": (AC6, [(
        ANS, "               copied_on=_latest_or_undated(copied), meeting_set=_newest_first(meeting_set),\n",
        "               copied_on=[], meeting_set=_newest_first(meeting_set),  # CONTROL copied-on-dropped\n")],
        "the copied_on field is dropped (the spec's own partial regression)"),
    "undated-beside-dated": (AC6, [(
        ANS, "    return latest_set(dated) if dated else sorted(items, key=lambda i: i[\"interaction\"])\n",
        "    return latest_set(dated) + [i for i in items if i[\"undated\"]] if dated else "
        "sorted(items, key=lambda i: i[\"interaction\"])  # CONTROL undated-beside-dated\n")],
        "an undated interaction joins the latest set beside dated ones"),
    "closest-unlabelled": (AC6, [(
        ANS, "                                              roles={\"principal\": principal_roles, \"party\": party_roles})\n",
        "                                              roles=None)  # CONTROL closest-unlabelled\n")],
        "the closest interactions lose the roles that connect them"),
    "meeting-set-dropped": (AC6, [(
        ANS, "                if rec.fm.get(\"occurrence\") == SCHEDULED:\n",
        "                if False:  # CONTROL meeting-set-dropped\n")],
        "a meeting set for later is not shown as one"),
    "invited-only-dropped": (AC6, [(
        ANS, "                elif INVITED_ROLE in principal_roles and INVITED_ROLE in party_roles:\n",
        "                elif False:  # CONTROL invited-only-dropped\n")],
        "an invitation alone is not shown as invited only"),
    "closest-beside-direct": (AC6, [(
        ANS, "               closest=[] if direct else _newest_first(pool)[:CLOSEST_LIMIT])\n",
        "               closest=_newest_first(pool)[:CLOSEST_LIMIT])  # CONTROL closest-beside-direct\n")],
        "the closest view is shown even when there is direct contact"),
    # ---- AC7 ------------------------------------------------------------------------------------
    "count-retracted-owner": (AC7, [(
        ANS, "NOT_CURRENT_FLAGS = frozenset({\"superseded\", \"retracted\"})\n",
        "NOT_CURRENT_FLAGS = frozenset({\"superseded\"})  # CONTROL count-retracted-owner\n")],
        "a retracted owner counts as current: the handover fixture reports two current ultimate owners"),
    "superseded-counts-as-current": (AC7, [(
        ANS, "NOT_CURRENT_FLAGS = frozenset({\"superseded\", \"retracted\"})\n",
        "NOT_CURRENT_FLAGS = frozenset({\"retracted\"})  # CONTROL superseded-counts-as-current\n")],
        "a superseded owner counts as current"),
    "owners-in-file-order": (AC7, [(
        ANS, "    return [owner for _rank, _position, owner in sorted(owners, key=lambda o: (o[0], o[1]))]\n",
        "    return [owner for _rank, _position, owner in sorted(owners, key=lambda o: o[1])]"
        "  # CONTROL owners-in-file-order\n")],
        "owners are listed in the file's order, not ranked"),
    "contested-unflagged": (AC7, [(
        ANS, "\"contested\": \"contested\" in flags,",
        "\"contested\": False,  # CONTROL contested-unflagged\n           ")],
        "a contested owner is not shown as contested"),
    "departed-unwarned": (AC7, [(
        ANS, "\"departed\": _departed(person)}))",
        "\"departed\": False}))  # CONTROL departed-unwarned")],
        "an owner whose affiliations are all former carries no departed warning"),
    "org-fallback-dropped": (AC7, [(
        ANS, "    if not declared:\n",
        "    if False:  # CONTROL org-fallback-dropped\n")],
        "with no owner on the party, the organization's owners are not reported"),
    "owner-inferred-from-interactions": (AC7, [(
        ANS, "    kind = \"declared\" if declared else (\"through-organization\" if through else \"none\")\n",
        "    if not declared and not through:  # CONTROL owner-inferred-from-interactions\n"
        "        counts = collections.Counter(p.get(\"party\") for ix in corpus.interactions for p in "
        "_participants(ix.fm) if any(q.get(\"party\") == party for q in _participants(ix.fm)) and "
        "p.get(\"party\") not in (None, party))\n"
        "        if counts:\n"
        "            declared = [{\"rank\": \"ultimate\", \"owner\": {\"uid\": counts.most_common(1)[0][0], "
        "\"name\": None}, \"level\": \"unverified\", \"declared_by\": None, \"declared_on\": None, \"source\": None, "
        "\"flags\": [], \"flag_note\": None, \"current\": True, \"contested\": False, \"departed\": False}]\n"
        "    kind = \"declared\" if declared else (\"through-organization\" if through else \"none\")\n")],
        "an owner is inferred from who appears most beside the party in interactions"),
    # ---- AC8 ------------------------------------------------------------------------------------
    "substring-name-match": (AC8, [(
        ANS, "        matched = next((label for label, tokens in terms if _whole_words(title, tokens)), None)\n",
        "        matched = next((n for n in [str(rec.fm.get(\"name\"))] + [str(a) for a in rec.fm.get(\"aliases\") or []]"
        " if len(n) > 4 and people_resolve.fold(n) in people_resolve.fold(task.fm.get(\"title\") or \"\")), None)"
        "  # CONTROL substring-name-match\n")],
        "the reference's substring name match returns: the Priyanka and Odilette fixtures are listed as the "
        "party's tasks"),
    "hard-coded-open-list": (AC8, [(
        ANS, "        if status in lifecycle.terminal or state != ACTIVE_STATE or ACTIVE_STATE not in lifecycle.states:\n",
        "        if status not in (\"new\", \"accepted\", \"active\", \"in-progress\", \"open\") or state != ACTIVE_STATE:"
        "  # CONTROL hard-coded-open-list\n")],
        "a fixed set of open statuses returns: the status the capsule marks terminal is listed as open"),
    "state-ignored": (AC8, [(
        ANS, "        if status in lifecycle.terminal or state != ACTIVE_STATE or ACTIVE_STATE not in lifecycle.states:\n",
        "        if status in lifecycle.terminal:  # CONTROL state-ignored\n")],
        "a task's state is not read: an archived task with an open status is listed"),
    "shared-first-name-allowed": (AC8, [(
        ANS, "        if len(tokens) == 1 and firsts[tokens[0]] >= 2:\n",
        "        if False:  # CONTROL shared-first-name-allowed\n")],
        "a first name two records share is matched in titles"),
    "short-alias-allowed": (AC8, [(
        ANS, "        if len(label.strip()) < NAME_MATCH_MIN or not tokens:\n",
        "        if not tokens:  # CONTROL short-alias-allowed\n")],
        "a name or alias shorter than five letters is matched in titles"),
    "refs-ignored": (AC8, [(
        ANS, "        if named is not None:\n",
        "        if False:  # CONTROL refs-ignored\n")],
        "a task that names the party in its refs is not linked"),
    "guess-labelled-as-link": (AC8, [(
        ANS, "            guessed.append(_task_statement(task, GUESS, matched))\n",
        "            linked.append(_task_statement(task, LINKED, matched))  # CONTROL guess-labelled-as-link\n")],
        "a task found only by name is reported as linked"),
    # ==== phase 3 ====================================================================================
    # ---- Part 0: ruling 4, tasks recorded against a merged duplicate (AC8) ----------------------
    "duplicate-tasks-never-brought-in": (AC8, [(
        ANS, "    against = _against(corpus, party)\n    linked, guessed = [], []\n",
        "    against = {party: None}  # CONTROL duplicate-tasks-never-brought-in\n    linked, guessed = [], []\n")],
        "a task recorded against the merged duplicate never comes in, even with include_archived"),
    # ---- AC11: the tool, the one renderer, the exit table ---------------------------------------
    "text-built-separately": (AC11, [(
        TOOL_REL, "    text = json.dumps(answer, ensure_ascii=False, indent=2, default=str) if as_json else render(answer)\n",
        "    text = json.dumps(answer, ensure_ascii=False, indent=2, default=str) if as_json else (\n"
        "        \"\\n\".join(f\"{m.get('name')}: {answer.get('status')}\" for m in answer.get(\"matches\") or [])\n"
        "        or str(answer.get(\"status\")))  # CONTROL text-built-separately\n")],
        "the text is built independently of the object: the field-versus-text consistency test fails"),
    "renderer-reads-the-corpus": (AC11, [(
        TOOL_REL, "def render(answer):\n    \"\"\"The text form of one answer object.\"\"\"\n",
        "def render(answer, corpus=None):  # CONTROL renderer-reads-the-corpus\n"
        "    \"\"\"The text form of one answer object.\"\"\"\n"
        "    if corpus is not None:\n"
        "        answer = dict(answer, records=len(corpus.records))\n")],
        "the renderer takes one more argument and reads the corpus from it"),
    "exit-retyped": (AC11, [(
        TOOL_REL, "        return people_index.REFUSALS[refusal[\"code\"]]\n",
        "        return 1  # CONTROL exit-retyped\n")],
        "the tool retypes one exit number instead of reading the one table"),
    "usage-is-not-two": (AC11, [(
        IDX, "    \"usage\": EXIT_USAGE,\n",
        "    \"usage\": EXIT_UNANSWERED,  # CONTROL usage-is-not-two\n")],
        "a usage error exits 1, not 2"),
    "brief-silently-absent": (AC11, [(
        TOOL_REL, "             \"brief\": \"brief\"}\n",
        "             }  # CONTROL brief-silently-absent\n")],
        "brief is not registered: it disappears into a usage error instead of saying it is not built"),
    "data-problem-raises": (AC11, [(
        ANS, "    out = []\n    # the body is not passed: the checks kept here read the frontmatter alone, and no answer reads a body\n",
        "    if rec.fm.get(\"level\") not in LEVELS:  # CONTROL data-problem-raises\n"
        "        raise ValueError(f\"unknown level {rec.fm.get('level')!r}\")\n"
        "    out = []\n")],
        "a record with an unknown level raises instead of becoming a caveat"),
    "summary-sourced-dropped": (AC11, [(
        ANS, "        if check == SUMMARY_SOURCED:\n",
        "        if False:  # CONTROL summary-sourced-dropped\n")],
        "a summary basis marked sourced is not shown as a caveat"),
    "owner-caveats-dropped": (AC11, [(
        ANS, "    _add(out, _owner_caveats(party, declared))\n",
        "    pass  # CONTROL owner-caveats-dropped\n")],
        "flagged, contested and departed owners carry no caveat"),
    "maybe-printed-as-match": (AC11, [(
        TOOL_REL, "        return [f'No record is called \"{query}\". A guess, not a match: {guesses}.']\n",
        "        return [f\"MATCH: {guesses}.\"]  # CONTROL maybe-printed-as-match\n")],
        "a MAYBE is printed as a match"),
    "matches-not-summarized": (AC11, [(
        ANS, "           \"matches\": [{\"uid\": m.uid, \"name\": m.name, \"kind\": m.kind} for m in resolution.matches],\n",
        "           \"matches\": [m.to_dict() for m in resolution.matches],  # CONTROL matches-not-summarized\n")],
        "matches[] is not the (uid, name, kind) list the criterion names"),
    # ---- AC13: the unresolved queue ---------------------------------------------------------------
    "queue-keyed-by-raw-string": (AC13, [(
        ANS, "            key = people_resolve.fold(name)\n",
        "            key = name  # CONTROL queue-keyed-by-raw-string\n")],
        "the queue is keyed by the raw string: one name spelled two ways becomes two entries"),
    "queue-lists-groups": (AC13, [(
        ANS, "            if part.get(\"group\") or part.get(\"party\") not in (None, \"\") or not isinstance(name, str):\n",
        "            if part.get(\"party\") not in (None, \"\") or not isinstance(name, str):  # CONTROL queue-lists-groups\n")],
        "a group participant is listed as an unresolved person"),
    "queue-lists-archived-names": (AC13, [(
        ANS, "        if resolution.status in (MATCH, people_resolve.AMBIGUOUS) or resolution.excluded or resolution.findings:\n",
        "        if resolution.status in (MATCH, people_resolve.AMBIGUOUS) or resolution.findings:"
        "  # CONTROL queue-lists-archived-names\n")],
        "a name that resolves to an archived record is listed"),
    "queue-ranked-by-interactions-first": (AC13, [(
        ANS, "    entries.sort(key=lambda e: (-e[\"sources\"], -e[\"interactions\"], e[\"key\"]))\n",
        "    entries.sort(key=lambda e: (-e[\"interactions\"], -e[\"sources\"], e[\"key\"]))"
        "  # CONTROL queue-ranked-by-interactions-first\n")],
        "the queue is ranked by interactions before distinct sources"),
    "queue-counts-interactions-as-sources": (AC13, [(
        ANS, "\"sources\": len(item[\"sources\"]),",
        "\"sources\": len(item[\"interactions\"]),  # CONTROL queue-counts-interactions-as-sources\n           ")],
        "distinct sources are counted as interactions"),
    "stub-profiles-ignored": (AC13, [(
        ANS, "                entry(key)[\"stub_profiles\"].add(path.name)\n",
        "                pass  # CONTROL stub-profiles-ignored\n")],
        "a stub profile with no content never enters the queue"),
    "possible-match-dropped": (AC13, [(
        ANS, "                                 if resolution.status == people_resolve.MAYBE else []),\n",
        "                                 if False else []),  # CONTROL possible-match-dropped\n")],
        "an unresolved name that is a partial or close match names no possible match"),
    "partial-date-rewritten": (AC13, [(
        ANS, "        latest = max(dated, key=lambda s: (s[\"last_day\"], s[\"first_day\"], s[\"interaction\"]))[\"occurred\"]"
             " if dated else None\n",
        "        latest = max(dated, key=lambda s: (s[\"last_day\"], s[\"first_day\"], s[\"interaction\"]))[\"last_day\"]"
        " if dated else None  # CONTROL partial-date-rewritten\n")],
        "the latest date is rewritten to a day: a month stops being a month"),
    # ---- AC10: the audit ----------------------------------------------------------------------------
    "audit-parties-only": (AC10, [
        (ANS, "                         (\"company\", company_checks.run_all_company_checks),\n",
         "                         # CONTROL audit-parties-only: the reference's loop, people and interactions\n"),
        (ANS, "    for task in tasks:\n", "    for task in []:  # CONTROL audit-parties-only\n")],
        "the reference's loop returns (people and interactions only): the task fixture passes the audit"),
    "audit-skips-tasks": (AC10, [(
        ANS, "    for task in tasks:\n", "    for task in []:  # CONTROL audit-skips-tasks\n")],
        "the tasks' titles and text are not scanned"),
    "audit-skips-companies": (AC10, [(
        ANS, "                         (\"company\", company_checks.run_all_company_checks),\n",
        "                         # CONTROL audit-skips-companies\n")],
        "the company family is not run: a work address on a company passes"),
    "audit-counts-warnings": (AC10, [(
        ANS, "            if parsed is None or parsed.group(1) != personal_contact.ERROR:\n",
        "            if parsed is None:  # CONTROL audit-counts-warnings\n")],
        "a WARN is counted as a violation: the clean corpus fails"),
    "audit-exits-zero": (AC10, [(
        TOOL_REL, "        return people_index.EXIT_ANSWERED if answer.get(\"result\") == \"PASS\" else people_index.EXIT_VIOLATIONS\n",
        "        return people_index.EXIT_ANSWERED  # CONTROL audit-exits-zero\n")],
        "the audit exits 0 when it finds a violation"),
    # ---- phase 4: Argus A212's AC5 ruling (evt 2486): every counted step introduces X --------------
    "handoff-only-join": (AC5, [(
        ANS, "    chains = [path for end in _oldest_first(ends) for path in _walk_back(end, steps, frozenset())]\n",
        "    links = [_intro_step(r, None) for r in corpus.interactions"
        " if r.fm.get(\"interaction_type\") == INTRODUCTION]  # CONTROL handoff-only-join\n"
        "    chains = [path for end in _oldest_first(ends) for path in _walk_back(end, links, frozenset())]\n")],
        "steps are joined on the handoff alone (introduced-to is the next introducer, whoever was introduced)"),
    # ---- phase 4: AC11's status, as Argus ruled (evt 2509): one of the five words on every object ----
    "null-status": (AC11, [(
        ANS, "    return {\"question\": question, \"query\": None, \"status\": MATCH, \"basis\": STUDIO_WIDE, \"answered\": True,\n",
        "    return {\"question\": question, \"query\": None, \"status\": None, \"basis\": STUDIO_WIDE, \"answered\": True,"
        "  # CONTROL null-status\n")],
        "unresolved and audit carry a null status again (the reading Argus ruled out)"),
    "status-key-dropped": (AC11, [(
        ANS, "    return {\"question\": question, \"query\": None, \"status\": MATCH, \"basis\": STUDIO_WIDE, \"answered\": True,\n",
        "    return {\"question\": question, \"query\": None, \"basis\": STUDIO_WIDE, \"answered\": True,"
        "  # CONTROL status-key-dropped\n")],
        "the studio-wide objects carry no status key"),
    # ---- phase 4: AC14's static facts ---------------------------------------------------------------
    "shared-body-copied": (AC14, [(
        ANS, "_participants = interaction_checks._participants\n",
        "def _participants(fm: dict) -> list:  # CONTROL shared-body-copied\n"
        "    parts = fm.get(\"participants\")\n"
        "    return [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []\n")],
        "B2's participant reader is copied into the answers instead of imported"),
    "shared-lib-edited": (AC14, [(
        "vault/tools/lib/direct_contact.py", "def _wrote_to(writer_roles: set, reader_roles: set) -> bool:\n",
        "def _wrote_to(writer_roles: set, reader_roles: set) -> bool:  # CONTROL shared-lib-edited\n")],
        "the build changes B2's shared library, a file outside the spec's substrate"),
    "capsule-touched": (AC14, [(
        "vault/capsules/tropo-person.capsule.md", "**Affiliation item.** `org` (string), `role` (string), ",
        "**Affiliation item.** `org` (string), `role` (string), `seat` (CONTROL capsule-touched), ")],
        "the build amends a capsule"),
    # The former tool-joins-the-belt control described the provisional state before Metis557.
    "approved-belt-entry-dropped": (AC14, [(
        TOOL_REL, "belt: true\nbelt_moment: find and read\n",
        "belt: false\nbelt_moment: find and read\n")],
        "the approved Toolbelt entry is removed"),
    # ---- phase 4: AC9, the briefing (the spec's two first) ---------------------------------------
    "brief-skips-the-scan": (AC9, [(
        TOOL_REL, "    refusal = _contact_refusal(answer, text)\n",
        "    refusal = None  # CONTROL brief-skips-the-scan\n")],
        "the contact scan is skipped: a briefing holding a phone is written"),
    "out-not-contained": (AC9, [(
        TOOL_REL, "    target = base.resolve()\n",
        "    target = Path(os.path.abspath(base))  # CONTROL out-not-contained\n")],
        "--out is resolved without following symlinks: the escaping link writes outside boards/"),
    "dotdot-allowed": (AC9, [(
        TOOL_REL, "    if \"..\" in given.parts:\n",
        "    if False:  # CONTROL dotdot-allowed\n")],
        "a path holding '..' is accepted when it lands inside boards/"),
    "brief-reads-the-clock": (AC9, [(
        TOOL_REL, "    lines = [f\"As of {answer.get('as_of')}.\"]\n",
        "    lines = [f\"As of {answer.get('as_of')} ({datetime.datetime.now().isoformat()}).\"]"
        "  # CONTROL brief-reads-the-clock\n")],
        "the briefing prints the time it was made: two runs on one date differ"),
    "refused-brief-prints-its-sections": (AC9, [(
        TOOL_REL, "    return {\"question\": \"brief\", \"query\": answer.get(\"query\"), \"as_of\": answer.get(\"as_of\"), "
                  "\"status\": \"REFUSED\",\n",
        "    return dict(answer, status=\"REFUSED\", answered=False, refusal=refusal)"
        "  # CONTROL refused-brief-prints-its-sections\n"
        "    return {\"question\": \"brief\", \"query\": answer.get(\"query\"), \"as_of\": answer.get(\"as_of\"), "
        "\"status\": \"REFUSED\",\n")],
        "a refused briefing still carries its sections: --json prints the contact detail it refused"),
    "brief-written-as-record": (AC9, [(
        TOOL_REL, "BOARDS = \"boards\"\nBRIEF_HOME = (\"boards\", \"local\", \"people\")\n",
        "BOARDS = \"vault\"  # CONTROL brief-written-as-record\nBRIEF_HOME = (\"vault\", \"files\")\n")],
        "the briefing is written among the governed records"),
    "brief-reads-a-record": (AC9, [(
        ANS, "    who = profile(corpus, query)\n    out = _brief_envelope(who, query, as_of)\n",
        "    who = profile(corpus, query)\n    out = _brief_envelope(who, query, as_of)\n"
        "    _record = corpus.get((who.get(\"party\") or {}).get(\"uid\"))  # CONTROL brief-reads-a-record\n")],
        "the briefing reads a record itself instead of only composing answers"),
    "sections-reordered": (AC9, [(
        ANS, "\"where_you_stand\", \"what_is_open\",\n                  \"who_owns\", \"recent_history\"",
        "\"where_you_stand\", \"who_owns\",\n                  \"what_is_open\", \"recent_history\"")],
        "two sections leave the spec's order"),
    "board-is-the-party-alone": (AC9, [(
        ANS, "        seats = [s for s, o in every if o[\"company\"] is not None and o[\"company\"][\"uid\"] == company[\"uid\"]]\n",
        "        seats = [seat]  # CONTROL board-is-the-party-alone\n")],
        "the board shows only the party's own seat"),
    "represents-parsed": (AC9, [(
        ANS, "\"level\": level, \"flags\": flags, \"inferred\": level == INFERRED or INFERRED in flags,",
        "\"level\": level, \"flags\": flags, \"inferred\": \"infer\" in str(item.get(\"represents\") or \"\").lower(),")],
        "the inferred label is read from the represents string"),
    "unresolved-seats-hidden": (AC9, [(
        ANS, "    unresolved = [dict(seat, resolution=org[\"status\"], possible=org[\"possible\"])\n",
        "    unresolved = [] if True else [dict(seat, resolution=org[\"status\"], possible=org[\"possible\"])"
        "  # CONTROL unresolved-seats-hidden\n")],
        "a seat whose organization resolves to no company is left off silently"),
    "org-resolved-per-call": (AC9, [(
        ANS, "    cached = getattr(corpus, \"_people_org_index\", None)\n",
        "    cached = None  # CONTROL org-resolved-per-call\n")],
        "the organizations are resolved again on every call"),
    # ---- phase 4: AC12, the corpus and its portability (the spec's control first) -------------------
    "fixture-has-only-the-reference-cases": (AC12, [(
        TEST_REL, "    return found  # the inventory\n",
        "    return {ref for ref in found if REFERENCE_PORT.match(ref)}"
        "  # CONTROL fixture-has-only-the-reference-cases\n")],
        "the corpus holds only the reference's port: the added fixtures are gone"),
    "level-note-dropped": (AC12, [(
        TOOL_REL, "    if item.get(\"level_note\"):\n",
        "    if False:  # CONTROL level-note-dropped\n")],
        "the text drops a statement's level note"),
    "forbidden-name-shipped": (AC12, [(
        RES, "from lib import people_index\n",
        "from lib import people_index  # ported from the Mind" "Bridge helper (CONTROL forbidden-name-shipped)\n")],
        "a shipped file names a sibling Studio"),
    "floor-construct-used": (AC12, [(
        ANS, "INFERRED = \"inferred\"\n",
        "INFERRED = \"inferred\".removeprefix(\"\")  # CONTROL floor-construct-used\n")],
        "a library uses a call beyond the floor the brief names"),
    # ---- phase 4: Orpheus O44's walk ----------------------------------------------------------------
    "empty-queue-header": (AC13, [(
        TOOL_REL, "    if not entries:\n        return [\"No name appears without a record.\"]\n",
        "    if False:  # CONTROL empty-queue-header\n        return [\"No name appears without a record.\"]\n")],
        "an empty queue prints its header over nothing"),
    "help-silent-on-links": (AC11, [(
        TOOL_REL, "OPEN ITEMS (open): a task is linked when the person's or company's uid is in its refs; a task whose\n",
        "OPEN ITEMS (open): CONTROL help-silent-on-links\n")],
        "the help does not say what a linked task is"),
    "seat-word-substring": (AC9, [(
        ANS, "_SEAT = re.compile(r\"\\b(?:director|board\\s+member|chair|observer)\\b\", re.IGNORECASE)\n",
        "_SEAT = re.compile(r\"(?:director|board\\s+member|chair|observer)\", re.IGNORECASE)  # CONTROL seat-word-substring\n")],
        "a seat word is matched inside another word (Chairman, directory)"),
    # ---- Metis G152's review 1441 (Argus 2637, corrected by 2639): the two partial regressions the first controls missed ------------
    # Both are her EXACT substitutions, reproduced at de6f667dd, where each left the class green (16 and 15 tests).
    "first-line-not-scanned": (AC9, [(
        TOOL_REL, "    in_text = [f for f in personal_contact.scan_text(text, \"the briefing text\") if f[0] == personal_contact.ERROR]\n",
        "    in_text = [f for f in personal_contact.scan_text(text.partition(chr(10))[2], \"the briefing text\")  # CONTROL first-line-not-scanned\n"
        "               if f[0] == personal_contact.ERROR]\n")],
        "the contact scan skips the FIRST line of the briefing and scans the rest (text.partition(chr(10))[2]): a contact detail that sits "
        "only on the first line, an identifier key, is written"),
    "alias-folding-removed": (AC2, [(
        RES, "                folded = fold(label)\n",
        "                folded = fold(label) if is_name else \" \".join(\"\".join(ch if ch.isalnum() else \" \" for ch in str(label).casefold())"
        ".split())  # CONTROL alias-folding-removed\n")],
        "an ALIAS is compared without Unicode folding (no NFKD, no mark removal) while case, punctuation and whitespace handling stay: an "
        "accented alias no longer matches its plain query"),
}


def control_main(argv: list) -> int | None:
    def _terminate(_signum, _frame):
        raise SystemExit(143)   # the staged driver's cleanup (finally) removes its worktree
    signal.signal(signal.SIGTERM, _terminate)
    return _staged_control_main(argv, CONTROLS, TEST_REL)


if __name__ == "__main__":
    if "--measure-scale" in sys.argv:
        # AC12's scale measurement: bulk (one corpus-scale index build), never a gate; Talos runs it in a slot.
        import argparse
        _scale = argparse.ArgumentParser(prog="--measure-scale")
        _scale.add_argument("--people", type=int, default=2000)
        _scale.add_argument("--interactions", type=int, default=4000)
        _scale.add_argument("--samples", type=int, default=20)
        _opts = _scale.parse_args(sys.argv[sys.argv.index("--measure-scale") + 1:])
        sys.exit(measure_scale(_opts.people, _opts.interactions, _opts.samples))
    _code = control_main(sys.argv)
    if _code is not None:
        sys.exit(_code)
    unittest.main()
