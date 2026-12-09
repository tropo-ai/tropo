#!/usr/bin/env python3
"""
---
uid: f015b1e62bcc
title: "tropo-evidence - look up, open and cite governed evidence through one viewer-checked route"
name: tropo-evidence
type: tool
status: active
owner: talos
created: 2026-12-03
created_by: talos-t123
extraction_scope: ship
dev_spec_uid: f0150e5461af
domain: "Agent-facing evidence lookup: raw FTS5 search, title and path search, lines within a record, numbered reads, graph neighbours, and re-verified citations, all filtered by the viewer before anything is counted, ranked or read."
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-evidence.py --as <principal> {search|titles|within|read|edges|cite} ... [--json]"
script_path: vault/tools/tropo-evidence.py
destructive: false
audit_required: false
writes_scope: []
governance_category: read-only
schema_version: 2
trigger_description: "Reach for this when answering a person's question from the Studio's own records: search with the question's words, look inside a record, read the lines that answer, and cite them with a link the person can click."
tags:
- search
- evidence
- citation
- viewer
---

Look up, open and cite governed evidence, as one viewer sees it (dev-spec f0150e5461af).

    tropo-evidence.py --as <principal> search '<FTS5 expression>'     (or: search --any "<words>")
    tropo-evidence.py --as <principal> titles '<regex>'
    tropo-evidence.py --as <principal> within <uid> '<regex>'
    tropo-evidence.py --as <principal> read <uid> <start> [<count>]
    tropo-evidence.py --as <principal> edges <uid> [--type <record type>]
    tropo-evidence.py --as <principal> cite <uid> <start> <end> [--token <token>] [--lines]

Every verb also takes --json.

THE VIEWER COMES FIRST. The viewer is resolved once through lib/viewer_projection (the same Viewer and
filter_visible_uids Orient's packet path uses). Every verb restricts its candidates to the records that viewer may
see before any ranking, count, snippet, body read or edge walk. A projection that cannot be read refuses the call
and nothing from the index is printed. Only current records count: a record with no row in vault/00-index.jsonl
(an archived one, say) is treated exactly like a hidden or unknown uid, and those three refuse with the same words.

SEARCH passes the FTS5 expression unchanged to MATCH (phrases, AND, OR, NOT, prefixes, NEAR, column filters),
restricted in the same query to the visible records, and shows the first 10. The order is a local score computed
only from visible records, never the index's corpus-wide bm25: for each positive term t of the expression,
(3 x occurrences in the title + occurrences in the body) x ln(1 + N / df(t)), where N is the number of visible
records and df(t) the number of visible records matching t; a term no visible record holds counts zero. Occurrences
are FTS5's own (fts5vocab), so they follow the table's tokenizer exactly. Ties go to the lower uid. No score is
printed. --any "a b" is a convenience for '"a" OR "b"'.

TITLES matches a case-insensitive regex against title and path (up to 35, in index order). EDGES lists up to 25
visible neighbours with their relation and direction. EDGES --type keeps only neighbours of one record type (an exact,
case-sensitive match on the index's type), before the cap. With --json, edges also carries `more`: how many visible
relation rows the cap left out (a neighbour held by two relations counts twice, as the cap counts). The text output
stays silent about the cap (task f01548b648a3).

WITHIN and READ use the record's readable text:
  * a governed record: its whole file, frontmatter included, so line numbers are the ones the file shows;
  * an imported text original (.md, .txt): the original file, whole;
  * an imported binary (deck, document, sheet, PDF): the extracted text from the landed cache, through the landed
    cache validator. Its coordinates are extracted-text lines, never lines or pages of the original. A missing or
    stale extraction refuses and names the cure, tropo-extract-text.py sync.
Lines split on newline only. within returns up to 24 lines of up to 520 characters; read prints up to 65 lines
(45 by default) of up to 1,400 characters, with the source kind, the span, the source hash (the file, or the
original binary), the extraction hash (for extracted text), the sha256 of the printed slice, and a cite token.

CITE re-reads the span before it vouches for it. It needs no earlier read. Given --token from a read, it also
refuses unless the source hash, the extraction hash and the slice hash still match that read. It never emits a
citation it did not just verify. CITE --lines also prints the cited lines (at most 65; `lines_more` says how many
the span holds beyond that), from the same source, after the same viewer, source and token checks, so a source the
viewer may not read prints no line.

LINKS come from one emitter, lib/evidence_link: a markdown link to the verified absolute path (the original, for an
imported record), percent-encoded once, never with a fragment. --json also carries that path as data. Span
coordinates are always separate fields.

WHOSE FILE IS IT. A record's own file is found by the Studio's own identity rule and nothing weaker:
lib.governed_path.resolve_governed_path first, and outside the governed homes the index path only when that file
names itself by the record's uid (its frontmatter `uid` as the indexer reads it, else its anchored name) with no
symlink on the way.

An imported record's original is judged by every owner it has, wherever it lives and however its path is spelled
(`original_owners`). Its owners are: the uid its own frontmatter declares, read by the indexer's own reader
(tropo-rebuild-index.py), with the strict reader (lib/roadmap) and the resolver's reader (lib/governed_path) beside
it; its pair's companion sidecar, under every name the file has; every current record whose own file is the same
file (st_dev, st_ino); and every current row that names the same file as its original, by any name it gives it
(its `source_path` and `original_path`, and, for a row that names its sidecar, those fields as the sidecar spells
them, `../<name>`, and the sidecar's own). A bare anchored file name owns nothing, and an archived row owns nothing.
A file with more than one hard link is read only when every link is a name the index gives it (a current row's, or
an archived row's, which names but owns nothing); a link no row names leaves its owner unknown. The route is not a
filesystem discovery service: it never lists or searches a folder for other names.
The original is read, linked or counted only when every owner other than the import is a current record this viewer
may see. An owner that cannot be known withholds it: a uid key no reader can parse, a frontmatter too long to read,
a companion that is a cloud placeholder. A withheld original reads "the original belongs to another record and
cannot be shown here" in list rows, and read, within and cite refuse in the same words, whoever the owner is. A
file nothing owns reads, wherever it is. A cloud placeholder is never opened: when the original itself is one, the
placeholder check runs first and it refuses exactly as the landed reader always has (MOUNTED_SOURCE_DATALESS), and a
picture's import shows its wrapper.
Known gap: a file that is no record but holds other records' text (the index, the extracted-text cache, a board) is
owned by no one; it is not printable as text, since only Markdown and plain-text originals are read as text.

Read-only in what it reads: it changes no record, index or cache, makes no model call and opens no network
connection. The tool-run wrapper (lib/tool_run) appends a begin line and an end line to the Studio's tool log for
each call: the tool's name, outcome, exit code and timing, never its arguments.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # read-only: not even a bytecode cache

import argparse  # noqa: E402
import hashlib  # noqa: E402
import importlib.util  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import sqlite3  # noqa: E402
import stat  # noqa: E402
import unicodedata  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Optional  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
TOOLS = ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import evidence_link  # noqa: E402
from lib.original_access import OriginalAccess, original_owners, file_identity  # noqa: E402
from lib.source_disclosure import SourceDisclosure, DECLINED_MESSAGE  # noqa: E402
from lib import governed_path  # noqa: E402
from lib import viewer_projection as vp  # noqa: E402
from lib.original_mark import original_mark  # noqa: E402

INDEX_SQLITE = ROOT / "vault" / "00-index.sqlite"
INDEX_JSONL = ROOT / "vault" / "00-index.jsonl"
FILES = ROOT / "vault" / "files"
# The measured helper's caps (g159-dev-reader/search.py).
MAX_SEARCH, MAX_TITLES, MAX_EDGES = 10, 35, 25
MAX_WITHIN_LINES, WITHIN_CUT = 24, 520
READ_DEFAULT, READ_MAX, READ_CUT = 45, 65, 1400

#: The helper's snippet call, unchanged.
SNIPPET = "snippet(entries_fts, 2, '[', ']', ' " + chr(0x2026) + " ', 30)"
#: FTS5's indexed columns, and the weight of a title occurrence against a body one.
SCORED_COLUMNS = ("title", "body")
ALL_COLUMNS = frozenset(("uid", "title", "body"))
TITLE_WEIGHT = 3

TOKEN_VERSION = "ev1"
MARKDOWN, IMPORTED_TEXT, EXTRACTED_TEXT = "markdown", "imported-text", "extracted-text"
FILE_LINES, EXTRACTED_LINES = "file lines", "extracted-text lines"
SOURCE_WORDS = {
    MARKDOWN: "markdown (the record's own file, read whole)",
    IMPORTED_TEXT: "imported text (the original file, read whole)",
    EXTRACTED_TEXT: "extracted text of the original (its lines are extracted-text lines, never lines or pages "
                    "of the original)",
}

NOT_VISIBLE = "No visible current record has that uid. Check the uid, or find the record again with search or titles."
NOT_VISIBLE_CITE = ("No visible current record has that uid, so nothing was cited. Find the record again and run a "
                    "fresh `read` before citing.")
FRESH_READ = "Run a fresh `read` and cite what it shows."
#: An import whose original has an owner this viewer may not see, one that is not current, or one that cannot be
#: known: one wording for all three and for every viewer, so it says nothing about which (E4).
ORIGINAL_WITHHELD = "the original belongs to another record and cannot be shown here"
ORIGINAL_WITHHELD_MESSAGE = ("The original belongs to another record and cannot be shown here, so nothing was read or "
                             "cited.")
EXTRACT_CURE = "run `python3 vault/tools/tropo-extract-text.py sync`, then a fresh `read`"
_EXTRACTION_CODES = frozenset(("EXTRACT_CACHE_UNSYNCED", "EXTRACT_CACHE_UNUSABLE", "EXTRACTOR_UNAVAILABLE"))
_MISSING_CODES = frozenset(("MOUNTED_SOURCE_MISSING", "MOUNTED_SOURCE_DATALESS", "SOURCE_TEXT_UNAVAILABLE",
                            "GOVERNED_SOURCE_UNRESOLVED"))


class Refusal(Exception):
    """A refusal that names the rule that made it."""

    def __init__(self, code: str, message: str, **extra) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra


@dataclass(frozen=True)
class Source:
    """One record's readable text and where it came from."""

    kind: str
    lines: tuple
    source_hash: str
    extraction_hash: Optional[str]
    link: evidence_link.Link
    original: Optional[str]
    original_note: Optional[str] = None  # why an imported record's original is not named, when it is not

    @property
    def coordinates(self) -> str:
        return EXTRACTED_LINES if self.kind == EXTRACTED_TEXT else FILE_LINES


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def split_lines(text: str) -> tuple:
    """Lines as an editor numbers them: newline only, never U+2028 or a form feed; a final newline ends the last
    line instead of opening an empty one."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return tuple(lines)


def slice_sha(lines, start: int, end: int) -> str:
    """The sha256 of the printed slice: lines start..end, each cut as read prints it, joined with newline."""
    return _sha("\n".join(line[:READ_CUT] for line in lines[start - 1:end]).encode("utf-8"))


def _title(row: dict, uid: str) -> str:
    title = row.get("title")
    return str(title) if title not in (None, "") else uid


def _is_imported(row: dict) -> bool:
    if (row.get("type") or "") != "external-artifact":
        return False
    return any(isinstance(row.get(key), str) and row.get(key).strip() for key in ("source_path", "original_path"))


def _original_path(row: dict) -> Optional[str]:
    """The original an imported record points at (source_path, then original_path), absolute: the one resolver every
    verb uses, the landed reader's own rule (StudioBodyReader: `~` expanded, a relative path under the Studio)."""
    for key in ("source_path", "original_path"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            path = Path(value).expanduser()
            return str(path if path.is_absolute() else ROOT / path)
    return None


# --------------------------------------------------------------------------- #
# The FTS5 expression's positive terms (Implementation 3).                     #
# --------------------------------------------------------------------------- #
def _bareword_char(ch: str) -> bool:
    return ord(ch) > 127 or ch.isalnum() or ch in "_\x1a"


def lex(expression: str) -> list:
    """FTS5 query tokens: ("STRING", text), ("WORD", text) or (punctuation, punctuation)."""
    tokens, i, n = [], 0, len(expression)
    while i < n:
        ch = expression[i]
        if ch == '"':
            j, buffer = i + 1, []
            while j < n:
                if expression[j] == '"':
                    if j + 1 < n and expression[j + 1] == '"':
                        buffer.append('"')
                        j += 2
                        continue
                    break
                buffer.append(expression[j])
                j += 1
            tokens.append(("STRING", "".join(buffer)))
            i = j + 1
        elif _bareword_char(ch):
            j = i
            while j < n and _bareword_char(expression[j]):
                j += 1
            tokens.append(("WORD", expression[i:j]))
            i = j
        else:
            if ch in "():*^+,{}-":
                tokens.append((ch, ch))
            i += 1
    return tokens


class _TermParser:
    """Collects (token, columns or None, prefix) for every positive term.

    Terms are every bare word and every word of a phrase (tokenized by the table's own tokenizer), a prefix term's
    last word, the words of a NEAR group, and column-filtered terms restricted to their columns. Terms under NOT are
    left out; ^ and the NEAR distance are set aside. Precedence is FTS5's: NOT binds tightest, then AND (explicit or
    implicit), then OR."""

    def __init__(self, tokens: list, tokenize) -> None:
        self.tokens, self.i, self.tokenize, self.terms = tokens, 0, tokenize, []

    def peek(self, ahead: int = 0) -> tuple:
        k = self.i + ahead
        return self.tokens[k] if k < len(self.tokens) else (None, None)

    def take(self) -> tuple:
        token = self.peek()
        self.i += 1
        return token

    def parse(self) -> list:
        while self.i < len(self.tokens):
            before = self.i
            self.expr(None, False)
            if self.i == before:
                self.take()
        return self.terms

    def expr(self, columns, excluded) -> None:
        self.and_expr(columns, excluded)
        while self.peek() == ("WORD", "OR"):
            self.take()
            self.and_expr(columns, excluded)

    def and_expr(self, columns, excluded) -> None:
        self.not_expr(columns, excluded)
        while True:
            kind, value = self.peek()
            if kind is None or kind == ")" or (kind, value) == ("WORD", "OR"):
                return
            if (kind, value) == ("WORD", "AND"):
                self.take()
            before = self.i
            self.not_expr(columns, excluded)
            if self.i == before:
                self.take()

    def not_expr(self, columns, excluded) -> None:
        self.primary(columns, excluded)
        while self.peek() == ("WORD", "NOT"):
            self.take()
            self.primary(columns, True)

    def column_filter(self):
        start, negate = self.i, False
        if self.peek()[0] == "-":
            negate = True
            self.take()
        kind, value = self.peek()
        if kind == "WORD" and self.peek(1)[0] == ":":
            names = {value.lower()}
            self.take()
            self.take()
        elif kind == "{":
            self.take()
            names = set()
            while self.peek()[0] == "WORD":
                names.add(self.take()[1].lower())
            if self.peek()[0] == "}":
                self.take()
            if self.peek()[0] != ":":
                self.i = start
                return None
            self.take()
        else:
            self.i = start
            return None
        return frozenset(ALL_COLUMNS - names) if negate else frozenset(names)

    def primary(self, columns, excluded) -> None:
        chosen = self.column_filter()
        if chosen is not None:
            columns = chosen if columns is None else frozenset(columns & chosen)
        kind, value = self.peek()
        if kind == "(":
            self.take()
            self.expr(columns, excluded)
            if self.peek()[0] == ")":
                self.take()
            return
        if (kind, value) == ("WORD", "NEAR") and self.peek(1)[0] == "(":
            self.take()
            self.take()
            while self.peek()[0] in ("WORD", "STRING", "^"):
                self.phrase(columns, excluded)
            if self.peek()[0] == ",":
                self.take()
                if self.peek()[0] == "WORD":
                    self.take()
            if self.peek()[0] == ")":
                self.take()
            return
        self.phrase(columns, excluded)

    def phrase(self, columns, excluded) -> None:
        if self.peek()[0] == "^":
            self.take()
        while True:
            kind, value = self.peek()
            if kind not in ("WORD", "STRING") or (kind == "WORD" and value in ("AND", "OR", "NOT")):
                return
            self.take()
            prefix = False
            if self.peek()[0] == "*":
                self.take()
                prefix = True
            words = self.tokenize(value)
            if not excluded:
                for k, word in enumerate(words):
                    self.terms.append((word, columns, prefix and k == len(words) - 1))
            if self.peek()[0] != "+":
                return
            self.take()


def scoring_terms(expression: str, tokenize) -> list:
    """The expression's positive terms, de-duplicated in order of first appearance."""
    tokens = lex(expression)
    try:
        terms = _TermParser(tokens, tokenize).parse()
    except Exception:  # noqa: BLE001 - FTS5 accepted the expression; never fail the search on our reading of it
        terms = [(word, None, False) for kind, value in tokens
                 if kind in ("WORD", "STRING") and value not in ("AND", "OR", "NOT", "NEAR")
                 for word in tokenize(value)]
    seen, unique = set(), []
    for term in terms:
        if term not in seen:
            seen.add(term)
            unique.append(term)
    return unique


def any_expression(words: str) -> str:
    """--any: each word quoted as an FTS5 string, joined with OR."""
    return " OR ".join('"' + word.replace('"', '""') + '"' for word in words.split())


# --------------------------------------------------------------------------- #
# The route: one viewer, one projection, one index.                            #
# --------------------------------------------------------------------------- #
def resolve_principal(value: str) -> str:
    """--as is self-asserted, as in Orient: a principal uid, or an agent name resolved by Orient's own rule."""
    if re.fullmatch(r"[0-9a-f]{8}|[0-9a-f]{12}", value):
        return value
    try:
        from lib.orient_boot_current import principal_for
        return str(principal_for(ROOT, value))
    except Exception:  # noqa: BLE001 - an unresolvable name is a viewer with no group, never an error that leaks
        return value


class Route:
    def __init__(self, principal: str) -> None:
        self.viewer = vp.Viewer(principal_uid=resolve_principal(principal))
        try:
            self.projection = vp.ViewerProjection.from_repo_root(ROOT)
        except Exception as error:  # noqa: BLE001 - fail closed
            raise Refusal("projection-unavailable", f"the viewer projection could not be read: {error}")
        self._rows: Optional[dict] = None
        self._conn: Optional[sqlite3.Connection] = None
        self._listing = None
        self._original_access = OriginalAccess(ROOT, self.visible, self.rows)
        self._source_disclosure = SourceDisclosure(ROOT, self.visible, self.rows)
        self.visible(())  # the viewer comes first: an unreadable projection refuses before anything is read

    # -- visibility --------------------------------------------------------------
    def visible(self, uids) -> set:
        result = self.projection.filter_visible_uids(tuple(uids), self.viewer)
        if not result.ok:
            raise Refusal("projection-unavailable",
                          f"the viewer projection could not resolve what this viewer may see: {result.error}")
        return set(result.value)

    def rows(self) -> dict:
        """Current records, uid -> vault/00-index.jsonl row, in file order."""
        if self._rows is None:
            rows: dict = {}
            try:
                with INDEX_JSONL.open(encoding="utf-8") as handle:
                    for line in handle:
                        if not line.strip():
                            continue
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue  # an unreadable row is not a current record
                        uid = row.get("uid") if isinstance(row, dict) else None
                        if isinstance(uid, str) and uid and uid not in rows:
                            rows[uid] = row
            except OSError as error:
                raise Refusal("index-unavailable", f"the current index could not be read: {error}")
            self._rows = rows
        return self._rows

    def visible_rows(self) -> tuple:
        rows = self.rows()
        return rows, self.visible(rows.keys())

    def record(self, uid: str, *, cite: bool = False) -> dict:
        """The current row for a uid this viewer may see; otherwise one refusal for hidden, unknown and not current."""
        rows = self.rows()
        visible = self.visible((uid,) if uid in rows else ())
        if uid not in visible or uid not in rows:
            raise Refusal("not-visible", NOT_VISIBLE_CITE if cite else NOT_VISIBLE)
        return rows[uid]

    def connect(self) -> sqlite3.Connection:
        if self._conn is None:
            if not INDEX_SQLITE.is_file():
                raise Refusal("index-unavailable", "the Studio's index has not been built here")
            self._conn = sqlite3.connect(INDEX_SQLITE.resolve().as_uri() + "?mode=ro", uri=True)
            found = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name IN ('entries_fts', 'edges')").fetchall()
            if len(found) < 2:
                raise Refusal("index-unavailable", "the Studio's index has no full-text or edge table")
        return self._conn

    # -- where a record's text lives ---------------------------------------------
    def listing(self):
        if self._listing is None:
            self._listing = governed_path.GovernedListing(ROOT)
        return self._listing

    def own_file(self, uid: str, row: dict) -> Optional[Path]:
        """The record's own file, by the Studio's own identity rule.

        lib.governed_path.resolve_governed_path decides first. Two files claiming the uid, a uid it refuses as
        unsafe, or an identity it cannot read is the file not being on this machine: nothing falls through. Only
        when it finds nothing is the index path tried (a tool, a capsule, a memory entry or a document lives outside
        the governed homes), and then only by the same identity rule: the file's own top-level frontmatter `uid`,
        else its anchored name, with no symlink on the way."""
        literal = row.get("path")
        try:
            found = governed_path.resolve_governed_path(uid, ROOT, literal=literal, listing=self.listing())
        except (governed_path.AmbiguousGovernedPath, governed_path.UnsafeGovernedPath,
                governed_path.FrontmatterTooLong):
            return None  # never guess
        if found is not None:
            return Path(found)
        return _verified_index_path(uid, literal)

    def original_withheld(self, uid: str, original: Optional[str]) -> bool:
        return self._original_access.original_withheld(uid, original)

    def source_declined(self, uid: str, row: dict) -> bool:
        paths = [self.own_file(uid, row)]
        if _is_imported(row):
            # Resolve and authorize the actual original before inspecting its metadata.
            original = _original_path(row)
            if not self.original_withheld(uid, original):
                paths.append(original)
        return any(self._source_disclosure.declined(path) for path in paths)

    def row_link(self, uid: str, row: dict) -> evidence_link.Link:
        """The one destination a list row prints: the original for an imported record, else the record's file."""
        if self.source_declined(uid, row):
            return evidence_link.source_declined()
        title = _title(row, uid)
        if _is_imported(row):
            if self.original_withheld(uid, _original_path(row)):
                return evidence_link.Link(None, None, ORIGINAL_WITHHELD)
            row = _with_resolved_original(row)  # one resolver: the row checks the file read would read
            mark = original_mark(row, ROOT)
            if mark:
                return evidence_link.Link(None, None, f"original {mark}")
            return evidence_link.link(_original_path(row), title, uid=uid, original=True)
        path = self.own_file(uid, row)
        if path is None:
            return evidence_link.not_linked(original=False)
        return evidence_link.link(str(path), title, uid=uid)

    def source(self, uid: str, row: dict) -> Source:
        """The record's readable text, read now."""
        if self.source_declined(uid, row):
            raise Refusal("source-declined", DECLINED_MESSAGE)
        title = _title(row, uid)
        if _is_imported(row) and self.original_withheld(uid, _original_path(row)):
            raise Refusal("original-withheld", ORIGINAL_WITHHELD_MESSAGE)
        if _is_imported(row) and governed_path.is_governed_uid_shape(uid):
            # The landed reader decides: an imported text original read raw, or an extracted-text cache checked
            # against its original by the landed validator. Anything else falls through to the record's own file.
            from lib.orient_stage_c import BodySourceError, StudioBodyReader
            try:
                body = StudioBodyReader(ROOT, FILES, {uid: row}).source(uid)
            except BodySourceError as error:
                raise _body_refusal(error)
            except (OSError, ValueError) as error:
                raise Refusal("source-missing", f"the original could not be read ({error}). {FRESH_READ}")
            if body.source_kind in ("imported-text", "extracted-cache"):
                link = evidence_link.link(os.path.realpath(body.citation_path), title, uid=uid, original=True)
                text = _decode(body.body)
                note = None if link.path else link.note
                if body.source_kind == "imported-text":
                    return Source(IMPORTED_TEXT, split_lines(text), str(body.revision_sha256), None, link, link.path,
                                  note)
                return Source(EXTRACTED_TEXT, split_lines(text), str(body.revision_sha256), _sha(body.body),
                              link, link.path, note)
        path = self.own_file(uid, row)
        if path is None:
            raise Refusal("source-missing", f"the record's file is not on this machine. {FRESH_READ}")
        try:
            raw = path.read_bytes()
        except OSError as error:
            raise Refusal("source-missing", f"the record's file could not be read ({error.strerror}). {FRESH_READ}")
        link = evidence_link.link(str(path), title, uid=uid)
        if not _is_imported(row):
            return Source(MARKDOWN, split_lines(_decode(raw)), _sha(raw), None, link, None)
        # An import nothing extracts (a picture): the lines are its own wrapper's, linked as read, and the original
        # it stands for is named beside them, checked exactly as its list row checks it.
        named = self.row_link(uid, row)
        return Source(MARKDOWN, split_lines(_decode(raw)), _sha(raw), None, link, named.path,
                      None if named.path else named.note)


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Refusal("source-unreadable", f"the readable text is not UTF-8 ({error.reason} at byte {error.start})")


def _body_refusal(error) -> Refusal:
    """A landed reader's refusal, under the rule it names; the reader's own code travels as `reason`."""
    if error.code in _EXTRACTION_CODES:
        return Refusal("extraction-unavailable",
                       f"{error.message}. The extracted text is missing or stale: {EXTRACT_CURE}.", reason=error.code)
    if error.code in _MISSING_CODES:
        return Refusal("source-missing", f"{error.message}. {FRESH_READ}", reason=error.code)
    return Refusal("source-unreadable", f"{error.message}. {FRESH_READ}", reason=error.code)


# --------------------------------------------------------------------------- #
# Whose file is it: identity as the Studio's readers read it, and the owners   #
# of an imported record's original wherever it lives.                         #
# --------------------------------------------------------------------------- #
def _declared_uid(path: Path) -> Optional[str]:
    """The uid a file names itself by, by the indexer's own rule: the uid its frontmatter declares (`file_identity`),
    when every reader that reads one reads the same; else, when it declares nothing, its anchored file name. The name
    proposes and the frontmatter decides, so a file that declares something is never named by its file name, and a
    file whose readers disagree names nothing."""
    found = file_identity(ROOT, path)
    if found.uids:
        return next(iter(found.uids)) if len(found.uids) == 1 else None
    if found.unknown:
        return None
    anchored = governed_path.parse_anchored_uid(path.name)
    return anchored[1] if anchored else None


def _verified_index_path(uid: str, literal) -> Optional[Path]:
    """A record outside the governed homes (a tool, a capsule, a memory entry, a document): its index path, only if
    that file lies inside the Studio with no symlink on the way and names itself `uid` (`_declared_uid`)."""
    if not isinstance(literal, str) or not literal.strip() or evidence_link.has_control(literal):
        return None
    relative = Path(literal)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    candidate = ROOT
    for part in relative.parts:
        candidate = candidate / part
        if candidate.is_symlink():
            return None  # governed_path refuses a link out of a home; no link is followed here either
    root = Path(os.path.realpath(ROOT))
    real = Path(os.path.realpath(candidate))
    if root not in real.parents or not real.is_file():
        return None
    declared = _declared_uid(real)
    return real if declared == uid else None


def _with_resolved_original(row: dict) -> dict:
    """The row with its original as one absolute path (`_original_path`), so the B5 mark checks the file read reads."""
    original = _original_path(row)
    return dict(row, source_path=original, original_path=None) if original else row


# --------------------------------------------------------------------------- #
# The verbs.                                                                   #
# --------------------------------------------------------------------------- #
def _row(route: Route, uid: str, row: dict, **extra) -> dict:
    link = route.row_link(uid, row)
    out = {"uid": uid, "title": row.get("title"), "type": row.get("type")}
    out.update(extra)
    out.update({"link": link.link, "path": link.path, "link_note": link.note})
    return out


class _Tokenizer:
    """The index's own tokenizer, run on a query word: a one-row temporary FTS5 table built with the same tokenize
    option as entries_fts, read back through fts5vocab."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'entries_fts'").fetchone()
        found = re.search(r"tokenize\s*=\s*('(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|[\w]+)", (sql or [""])[0] or "", re.I)
        option = f", tokenize={found.group(1)}" if found else ""
        conn.execute(f"CREATE VIRTUAL TABLE temp.evidence_tok USING fts5(x{option})")
        conn.execute("CREATE VIRTUAL TABLE temp.evidence_tokv USING fts5vocab(temp, evidence_tok, instance)")

    def __call__(self, text: str) -> list:
        self.conn.execute("DELETE FROM temp.evidence_tok")
        self.conn.execute("INSERT INTO temp.evidence_tok(rowid, x) VALUES (1, ?)", (text,))
        return [row[0] for row in self.conn.execute("SELECT term FROM temp.evidence_tokv ORDER BY offset")]


def _term_match(token: str, columns, prefix: bool) -> str:
    quoted = '"' + token.replace('"', '""') + '"' + (" *" if prefix else "")
    if columns is None:
        return quoted
    return "{" + " ".join(sorted(columns)) + "} : " + quoted


def verb_search(route: Route, args) -> dict:
    if (args.expression is None) == (args.any is None):
        raise Refusal("usage", "give either one FTS5 expression or --any \"<words>\"")
    expression = any_expression(args.any) if args.any is not None else args.expression
    if not expression.strip():
        raise Refusal("fts5-error", "the expression is empty")
    rows, visible = route.visible_rows()
    conn = route.connect()
    conn.execute("CREATE TEMP TABLE evidence_visible(uid TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO temp.evidence_visible VALUES (?)", ((uid,) for uid in sorted(visible)))
    restricted = "uid IN (SELECT uid FROM temp.evidence_visible)"
    try:
        hits = conn.execute(f"SELECT rowid, uid, {SNIPPET} FROM entries_fts WHERE entries_fts MATCH ? AND {restricted}",
                            (expression,)).fetchall()
    except sqlite3.OperationalError as error:
        raise Refusal("fts5-error", f"FTS5 refused the expression: {error}")
    candidates: dict = {}
    for rowid, uid, snippet in hits:
        if uid in visible and uid not in candidates:
            candidates[uid] = (rowid, snippet)
    scores = {uid: 0.0 for uid in candidates}
    if candidates:
        terms = scoring_terms(expression, _Tokenizer(conn))
        conn.execute("CREATE VIRTUAL TABLE temp.evidence_vocab USING fts5vocab(main, entries_fts, instance)")
        uid_of = {rowid: uid for uid, (rowid, _snippet) in candidates.items()}
        n_visible = len(visible)
        for token, columns, prefix in terms:
            counted = SCORED_COLUMNS if columns is None else tuple(c for c in SCORED_COLUMNS if c in columns)
            if not counted:
                continue
            df = conn.execute(f"SELECT count(DISTINCT uid) FROM entries_fts WHERE entries_fts MATCH ? AND {restricted}",
                              (_term_match(token, columns, prefix),)).fetchone()[0]
            if not df:
                continue  # no visible record holds the term: it counts zero
            weight = math.log(1 + n_visible / df)
            if prefix:
                upper = token[:-1] + chr(ord(token[-1]) + 1)
                instances = conn.execute("SELECT doc, col FROM temp.evidence_vocab WHERE term >= ? AND term < ?",
                                         (token, upper))
            else:
                instances = conn.execute("SELECT doc, col FROM temp.evidence_vocab WHERE term = ?", (token,))
            occurrences: dict = {}
            for doc, col in instances:
                uid = uid_of.get(doc)
                if uid is not None and col in counted:
                    occurrences[(uid, col)] = occurrences.get((uid, col), 0) + 1
            for uid in candidates:
                title = occurrences.get((uid, "title"), 0)
                body = occurrences.get((uid, "body"), 0)
                scores[uid] += (TITLE_WEIGHT * title + body) * weight
    ordered = sorted(candidates, key=lambda uid: (-scores[uid], uid))[:MAX_SEARCH]
    return {"rows": [_row(route, uid, rows[uid], snippet=candidates[uid][1]) for uid in ordered]}


def verb_titles(route: Route, args) -> dict:
    try:
        pattern = re.compile(args.pattern, re.I)
    except re.error as error:
        raise Refusal("bad-pattern", f"the regex does not compile: {error}")
    rows, visible = route.visible_rows()
    found = []
    for uid, row in rows.items():
        if uid in visible and pattern.search(str(row.get("title", "")) + " " + str(row.get("path", ""))):
            found.append(_row(route, uid, row))
            if len(found) >= MAX_TITLES:
                break
    return {"rows": found}


def verb_edges(route: Route, args) -> dict:
    route.record(args.uid)
    rows = route.rows()
    conn = route.connect()
    pairs = conn.execute("SELECT src_uid, rel, dst_uid FROM edges WHERE src_uid = ? OR dst_uid = ?",
                         (args.uid, args.uid)).fetchall()
    neighbours = {(dst if src == args.uid else src) for src, _rel, dst in pairs}
    visible = route.visible(uid for uid in neighbours if uid in rows)
    found = set()
    kind = getattr(args, "type", None)
    for src, rel, dst in pairs:
        other, direction = (dst, "out") if src == args.uid else (src, "in")
        if other in visible and other in rows:
            if kind is not None and str(rows[other].get("type") or "") != kind:
                continue  # --type filters before the cap, on visible rows only
            found.add((str(rel), direction, other))
    ordered = sorted(found)
    # `more` counts only rows the viewer may see: how many the 25-row cap left out. The text output never prints it.
    return {"uid": args.uid,
            "rows": [_row(route, other, rows[other], rel=rel, direction=direction)
                     for rel, direction, other in ordered[:MAX_EDGES]],
            "more": max(0, len(ordered) - MAX_EDGES)}


def _source_fields(uid: str, row: dict, source: Source) -> dict:
    return {"uid": uid, "title": row.get("title"), "source_kind": source.kind, "coordinates": source.coordinates}


def _link_fields(source: Source) -> dict:
    return {"original": source.original, "original_note": source.original_note, "link": source.link.link,
            "path": source.link.path, "link_note": source.link.note}


def verb_within(route: Route, args) -> dict:
    try:
        pattern = re.compile(args.pattern, re.I)
    except re.error as error:
        raise Refusal("bad-pattern", f"the regex does not compile: {error}")
    row = route.record(args.uid)
    source = route.source(args.uid, row)
    lines = [{"line": n, "text": line[:WITHIN_CUT]} for n, line in enumerate(source.lines, 1)
             if pattern.search(line)][:MAX_WITHIN_LINES]
    out = _source_fields(args.uid, row, source)
    out.update(_link_fields(source))
    out["lines"] = lines
    return out


def make_token(uid: str, kind: str, source_hash: str, extraction_hash, start: int, end: int, slice_hash: str) -> str:
    fields = [uid, kind, source_hash, extraction_hash, start, end, slice_hash]
    digest = _sha(json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return ":".join((TOKEN_VERSION, uid, kind, source_hash, extraction_hash or "none", str(start), str(end),
                     slice_hash, digest))


def parse_token(token: str):
    """(uid, kind, source_hash, extraction_hash, start, end, slice_sha256), or None for a token that is not one."""
    prefix = TOKEN_VERSION + ":"
    if not isinstance(token, str) or not token.startswith(prefix):
        return None
    parts = token[len(prefix):].rsplit(":", 7)
    if len(parts) != 8:
        return None
    uid, kind, source_hash, extraction_hash, start, end, slice_hash, digest = parts
    if not (start.isdigit() and end.isdigit()):
        return None
    fields = (uid, kind, source_hash, None if extraction_hash == "none" else extraction_hash, int(start), int(end),
              slice_hash)
    if make_token(*fields).rsplit(":", 1)[1] != digest:
        return None
    return fields


def verb_read(route: Route, args) -> dict:
    count = READ_DEFAULT if args.count is None else args.count
    if count > READ_MAX:
        raise Refusal("count-over-limit", f"read prints at most {READ_MAX} lines; ask for {READ_MAX} or fewer")
    start = args.start
    if start < 1 or count < 1:
        raise Refusal("bad-span", "read starts at line 1 or later and prints 1 line or more")
    row = route.record(args.uid)
    source = route.source(args.uid, row)
    if start > len(source.lines):
        raise Refusal("bad-span", f"the readable text has {len(source.lines)} lines; start at or before that")
    end = min(len(source.lines), start + count - 1)
    slice_hash = slice_sha(source.lines, start, end)
    out = _source_fields(args.uid, row, source)
    out.update({"start": start, "end": end, "source_hash": source.source_hash,
                "extraction_hash": source.extraction_hash, "slice_sha256": slice_hash})
    out.update(_link_fields(source))
    out["token"] = make_token(args.uid, source.kind, source.source_hash, source.extraction_hash, start, end,
                              slice_hash)
    out["lines"] = [{"line": n, "text": source.lines[n - 1][:READ_CUT]} for n in range(start, end + 1)]
    return out


def verb_cite(route: Route, args) -> dict:
    start, end = args.start, args.end
    if start < 1 or end < start:
        raise Refusal("bad-span", "a span runs from a first line of 1 or more to a last line at or after it")
    row = route.record(args.uid, cite=True)
    source = route.source(args.uid, row)
    if end > len(source.lines):
        raise Refusal("bad-span", f"the readable text has {len(source.lines)} lines; the span ends after it. "
                                  f"{FRESH_READ}")
    slice_hash = slice_sha(source.lines, start, end)
    if args.token is not None:
        bound = parse_token(args.token)
        if bound is None or bound[0] != args.uid or bound[4:6] != (start, end):
            raise Refusal("token-mismatch", "the token is not from a read of this record and span. " + FRESH_READ)
        if bound[1:4] != (source.kind, source.source_hash, source.extraction_hash) or bound[6] != slice_hash:
            raise Refusal("source-changed", "the source has changed since that read, so nothing was cited. "
                          + FRESH_READ)
    out = _source_fields(args.uid, row, source)
    out.update({"start": start, "end": end, "source_hash": source.source_hash,
                "extraction_hash": source.extraction_hash, "slice_sha256": slice_hash})
    out.update(_link_fields(source))
    if getattr(args, "lines", False):
        # The lines come from the same `source` that `read` prints from, after the viewer, source and token checks
        # above have all passed, so a source the viewer may not read never reaches here. Capped as `read` is.
        shown = min(end, start + READ_MAX - 1)
        out["lines"] = [{"line": n, "text": source.lines[n - 1][:READ_CUT]} for n in range(start, shown + 1)]
        if shown < end:
            out["lines_more"] = end - shown
    return out


VERBS = {"search": verb_search, "titles": verb_titles, "within": verb_within, "read": verb_read,
         "edges": verb_edges, "cite": verb_cite}


# --------------------------------------------------------------------------- #
# Output.                                                                      #
# --------------------------------------------------------------------------- #
def _shown(entry: dict) -> str:
    """A row's destination, or its title and the reason it has none."""
    if entry.get("link"):
        return entry["link"]
    return f"{entry.get('title') or entry.get('uid')} ({entry.get('link_note')})"


def render_text(verb: str, payload: dict) -> str:
    out = []
    if verb in ("search", "titles", "edges"):
        for entry in payload["rows"]:
            lead = f"{entry['rel']} {entry['direction']}  " if verb == "edges" else ""
            out.append(f"{lead}{entry['uid']}  {entry.get('type') or '?'}  {_shown(entry)}")
            if verb == "search":
                out.append("    " + " ".join(str(entry.get("snippet") or "").split("\n")))
        if not payload["rows"]:
            out.append("(no matches)")
        return "\n".join(out) + "\n"
    out.append(_shown(payload))
    out.append(f"uid: {payload['uid']}")
    out.append(f"source: {SOURCE_WORDS[payload['source_kind']]}")
    out.append(f"coordinates: {payload['coordinates']}")
    if payload.get("original"):
        out.append(f"original: {payload['original']}")
    elif payload.get("original_note"):
        out.append(f"original: ({payload['original_note']})")
    if verb in ("read", "cite"):
        out.append(f"span: {payload['start']}-{payload['end']}")
        out.append(f"source_hash: {payload['source_hash']}")
        out.append(f"extraction_hash: {payload['extraction_hash'] or 'none'}")
        out.append(f"slice_sha256: {payload['slice_sha256']}")
    if verb == "read":
        out.append(f"token: {payload['token']}")
    if verb in ("within", "read"):
        if not payload["lines"]:
            out.append("(no matching lines)")
        out.extend(f"{entry['line']} {entry['text']}" for entry in payload["lines"])
    elif verb == "cite" and payload.get("lines"):  # only with --lines
        out.extend(f"{entry['line']} {entry['text']}" for entry in payload["lines"])
        if payload.get("lines_more"):
            more = payload["lines_more"]
            out.append(f"({more} more {'line' if more == 1 else 'lines'} in the span {'is' if more == 1 else 'are'} "
                       f"not printed; --lines prints at most {READ_MAX})")
    return "\n".join(out) + "\n"


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print one JSON object")
    parser = argparse.ArgumentParser(
        prog="tropo-evidence.py",
        description="Look up, open and cite governed evidence, filtered by the viewer first.")
    parser.add_argument("--as", dest="viewer", required=True, metavar="PRINCIPAL",
                        help="who is asking: a principal uid, or an agent name")
    verbs = parser.add_subparsers(dest="verb", metavar="VERB")
    verbs.required = True
    search = verbs.add_parser("search", parents=[common], help="raw FTS5 expression, 10 visible rows")
    search.add_argument("expression", nargs="?", help="an FTS5 expression, passed unchanged")
    search.add_argument("--any", metavar="WORDS", help='convenience: each word quoted, joined with OR')
    titles = verbs.add_parser("titles", parents=[common], help="regex over title and path, 35 visible rows")
    titles.add_argument("pattern")
    within = verbs.add_parser("within", parents=[common], help="regex over one record's lines, 24 lines")
    within.add_argument("uid")
    within.add_argument("pattern")
    read = verbs.add_parser("read", parents=[common], help="numbered lines, 45 by default and 65 at most")
    read.add_argument("uid")
    read.add_argument("start", type=int)
    read.add_argument("count", type=int, nargs="?")
    edges = verbs.add_parser("edges", parents=[common], help="visible neighbours, 25 rows")
    edges.add_argument("uid")
    edges.add_argument("--type", metavar="TYPE",
                       help="keep only neighbours of this record type, before the 25-row cap; --json also says "
                            "how many visible rows the cap left out (`more`)")
    cite = verbs.add_parser("cite", parents=[common], help="re-read a span and cite it")
    cite.add_argument("uid")
    cite.add_argument("start", type=int)
    cite.add_argument("end", type=int)
    cite.add_argument("--token", help="a token from read; refuses unless the source still matches it")
    cite.add_argument("--lines", action="store_true",
                      help="also print the cited lines, through the same viewer check as read (at most 65)")
    return parser


def _utf8(arg) -> bool:
    """An argument the shell passed as valid UTF-8 (one that was not arrives holding surrogate escapes)."""
    try:
        str(arg).encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    given = list(sys.argv[1:] if argv is None else argv)
    if not all(_utf8(arg) for arg in given):
        verb = next((arg for arg in given if arg in VERBS), None)
        message = "an argument is not valid UTF-8, so nothing was looked up"
        if "--json" in given:
            print(json.dumps({"ok": False, "verb": verb, "refusal": "bad-argument", "message": message}, indent=1))
        else:
            print(f"refused (bad-argument): {message}", file=sys.stderr)
        return 1
    args = build_parser().parse_args(argv)
    try:
        payload = VERBS[args.verb](Route(args.viewer), args)
    except Refusal as refusal:
        if args.json:
            body = {"ok": False, "verb": args.verb, "refusal": refusal.code, "message": refusal.message}
            body.update(refusal.extra)
            print(json.dumps(body, ensure_ascii=False, indent=1))
        else:
            print(f"refused ({refusal.code}): {refusal.message}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"ok": True, "verb": args.verb, **payload}, ensure_ascii=False, indent=1))
    else:
        sys.stdout.write(render_text(args.verb, payload))
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
