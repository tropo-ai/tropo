#!/usr/bin/env python3
"""---
uid: f01554636b52
name: tropo-orient
type: tool
title: tropo-orient — where a piece of work stands, and the boot context packet
description: Asks the Studio where a piece of work stands and reads the answer in readable names (--task), and builds the boot context packet a booting agent consumes (--boot --packet). Read-shaped; its records are delivery receipts, never claims about the work.
status: active
owner: argus
domain: Orient on a piece of work by uid, or build the boot context packet for an agent and generation.
trigger_description: Reach for this before you scope, design or rule on a governed piece of work you did not author (--task <uid> --as <you>), and at Group 2 of every boot to build your boot view - identity, letter, next work, operations, memory, toolbelt (--boot --as <you> --generation <gen> --view).
spawnable_by: [all-executives]
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-orient.py (--task <uid> | --boot) --as <slug> [--generation <gen>] [--packet] [--bounded] [--json]
script_path: vault/tools/tropo-orient.py
input:
  type: object
  properties:
    task: {type: string}
    boot: {type: boolean}
    as: {type: string}
    generation: {type: string}
    packet: {type: boolean}
    bounded: {type: boolean}
    json: {type: boolean}
output:
  type: object
  properties:
    packet_version: {type: integer}
    view: {type: object}
    evidence: {type: object}
    observations: {type: object}
destructive: false
governance_category: read
created: '2026-08-01'
created_by: metis-g98
modified: '2026-10-04'
modified_by: talos-t105
schema_version: 2
capsule_version: '1.8'
extraction_scope: ship
refs: [f01592f200c8]
belt: true
belt_moment: boot and recover
---

## 1. Intent
Answer where a piece of work stands, and give a booting agent its current context in one packet.
Use --task before scoping or ruling on work you did not author; use --boot at Group 3, after the
fetch and drain. It does not decide anything about the work it describes.

## 2. Invocation Protocol
python3 vault/tools/tropo-orient.py --task <uid> --as <slug>, or, at boot,
python3 vault/tools/tropo-orient.py --boot --as <slug> --generation <gen> --view (the boot view and its
delivery record; --packet --bounded still prints the bounded packet).

## 3. Input / Output
Readable text by default; --json and --packet give the versioned packet (view, evidence,
observations). Every cap in the bounded view says what it left out.

## 4. Governance
Read-shaped. A boot run writes its delivery record (agents/<slug>/.tropo-capsule/boot-delivery/)
and the librarian log, which are receipts of what was delivered, not edits to work records.

## 5. Verification
The packet's delivery status reads delivered; tropo-boot-read-report.py prints the Orient delivery
line for the same generation.

## 6. Failure Modes
| Symptom | Meaning | What to do |
|---|---|---|
| delivery unavailable or stale | a source moved or could not be read | rerun the command it names |
| inventory unavailable | an owned source is not indexed | rebuild that uid with tropo-rebuild-index.py --only |
| timed out | the packet crossed its time cap | use --bounded; see f015664dc168 |

---

tropo-orient.py — ask the studio where a piece of work stands, and read the answer.

WHY THIS EXISTS
---------------
`orient()` has worked since 2026-07-31 and nobody could use it. Two reasons,
both about the reader rather than the engine:

  1. Running it meant an agent writing Python and pasting the result back.
  2. It answers in UIDs. Mike, 2026-08-01: "when I am reading our studio's
     work it has UIDs all over the place and I don't know what the file is
     without clicking a hyperlink (if it even is linkable)."

So this is not new capability. It is the same deterministic core — draw the
circle, rank it — rendered for a person: every item named, every item
explained (why it is in the circle, how far away, how it scored), and every
item linkable.

WITHOUT --read, THIS STILL COSTS NOTHING
----------------------------------------
The default is unchanged and unchanged deliberately: no model is called, no
reservation is made, nothing is spent, and the answer is the same citation list
it has always been. That is the free path, and it stays the default.

WITH --read, IT READS THEM
--------------------------
``--read`` turns on Stage C, the layer that opens the documents and answers
WHAT THEY SAY. It costs real money — a few cents a run — so it is a flag a
person chooses, never a default and never something a policy can switch on. The
paragraph it produces goes at the top of this same output; everything below it
stays exactly as the citation list.

Three things about the read are worth knowing before you use it:

  * **Most runs are partial, and the tool says which parts.** A document has to
    be resolvable, have a governed body under ``vault/files/``, and be ours to
    send before it can be read. Measured over all 91 governed tasks, 42.9% of
    ranked survivors clear that bar. Every one that does not is named in the
    output with the reason — never quietly dropped and never rounded into a
    count the reader has to notice.
  * **A run that can read nothing says so.** It never returns an empty answer,
    and it never puts the citation list under a heading that makes it look like
    something was read. That failure is the dangerous one, because a list of
    documents under a confident heading is indistinguishable from an answer.
  * **Every sentence in quotation marks is the source's own bytes.** The model
    chooses which sentences answer the task; :mod:`lib.span_guard` then throws
    the model's text away and re-cuts the quote from the file. The model's
    typography never reaches this output.

USAGE
-----
    python3 vault/tools/tropo-orient.py --task af6c53df
    python3 vault/tools/tropo-orient.py --task af6c53df --k 12 --as argus
    python3 vault/tools/tropo-orient.py --task af6c53df --board
    python3 vault/tools/tropo-orient.py --task af6c53df --read   # spends money
    python3 vault/tools/tropo-orient.py --task af6c53df --packet --read --structured-read

Checkpoint 5e6652ac. Metis G98, 2026-08-01; reading landed 2026-08-01.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import secrets
import sqlite3
import sys
import textwrap
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "vault" / "tools"))
sys.path.insert(0, str(ROOT / "vault" / "tools" / "lib"))

from lib import daily_spend  # noqa: E402
from lib import distiller  # noqa: E402
from lib import distiller_query  # noqa: E402
from lib import governed_path  # noqa: E402
from lib import index_surfaces  # noqa: E402
from lib import metered_model  # noqa: E402
from lib import orient_stage_c as stage_c  # noqa: E402
from lib import viewer_projection as vp  # noqa: E402
from lib.original_access import for_viewer as original_access_for_viewer
from lib.distiller_model_policy import MODEL_ROUTES  # noqa: E402
from lib.distiller_ranker import SqliteRankIndex  # noqa: E402
from lib.task_circle import SqliteStructuralIndex  # noqa: E402

INDEX_JSONL = ROOT / "vault" / "00-index.jsonl"
ARCHIVE_INDEX_JSONL = ROOT / "vault" / "00-archive-index.jsonl"
INDEX_SQLITE = ROOT / "vault" / "00-index.sqlite"
FILES = ROOT / "vault" / "files"

#: The snapshot token this tool ranks under. One name, because Stage B stamps
#: it at rank and Stage C verifies it at distill (R2) — two spellings of it
#: would be a mismatch nobody could see.
INDEX_AS_OF = "tropo-orient"

#: Party UIDs, so `--as vela` works instead of `--as e97ac0ae`. Resolved from
#: the agent entries at import rather than hard-coded, because a hard-coded
#: roster is a second place for the same fact to live and it will drift.
def _principals() -> dict[str, str]:
    out: dict[str, str] = {}
    agents_dir = ROOT / "vault" / "agents"
    if not agents_dir.is_dir():
        return out
    for path in sorted(agents_dir.glob("*.md")):
        name = key = None
        for line in path.read_text(errors="ignore").splitlines()[:40]:
            if line.startswith("agent:"):
                name = line.split(":", 1)[1].strip().strip("'\"")
            elif line.startswith("party_uid:"):
                key = line.split(":", 1)[1].strip().strip("'\"")
            if name and key:
                out[name] = key
                break
    return out


def _principal_names() -> dict[str, str]:
    """Resolve UID-keyed display names through the Studio identity records."""

    names: dict[str, str] = {}
    agents_dir = ROOT / "vault" / "agents"
    if agents_dir.is_dir():
        for path in sorted(agents_dir.glob("*.md")):
            fields: dict[str, str] = {}
            for line in path.read_text(errors="ignore").splitlines()[:50]:
                if ":" not in line or line[:1].isspace():
                    continue
                key, value = line.split(":", 1)
                fields[key] = value.strip().strip("'\"")
            uid = fields.get("party_uid")
            if uid and governed_path.is_governed_uid_shape(uid):
                title = fields.get("title", "").split("—", 1)[0].strip()
                slug = fields.get("agent", "").strip()
                names[uid] = title or slug.title() or uid

    principal_dir = ROOT / "vault" / "files"
    if principal_dir.is_dir():
        for path in sorted(principal_dir.glob("*.md")):
            head = path.read_text(errors="ignore")[:8192]
            if not re.search(r"^type:\s*['\"]?principal['\"]?\s*$", head, re.MULTILINE):
                continue
            uid_match = re.search(
                r"^uid:\s*['\"]?([0-9a-f]+)['\"]?\s*$", head, re.MULTILINE
            )
            if uid_match is None or not governed_path.is_governed_uid_shape(
                uid_match.group(1)
            ):
                continue
            title_match = re.search(
                r"^title:\s*['\"]?(.+?)['\"]?\s*$", head, re.MULTILINE
            )
            name_match = re.search(
                r"^name:\s*['\"]?(.+?)['\"]?\s*$", head, re.MULTILINE
            )
            label = (
                title_match.group(1).split("—", 1)[0].strip()
                if title_match
                else name_match.group(1).strip() if name_match else uid_match.group(1)
            )
            names[uid_match.group(1)] = label
    return names


def _authority_principal_uids() -> tuple[str, ...]:
    """Read active principal identities from the installed authority generation."""

    pin = ROOT / ".tropo-studio" / "authorities" / "group-authority" / "installed.json"
    try:
        installed = json.loads(pin.read_text())
        directory = ROOT / str(installed["generation_dir"]) / "principals.jsonl"
        rows = [json.loads(line) for line in directory.read_text().splitlines() if line]
    except (OSError, KeyError, TypeError, ValueError):
        return tuple(sorted(set(_principals().values())))
    return tuple(
        sorted(
            {
                str(row["principal_uid"])
                for row in rows
                if row.get("status") == "active"
                and governed_path.is_governed_uid_shape(str(row.get("principal_uid") or ""))
            }
        )
    )


def _records() -> dict[str, dict]:
    """Load metadata from the composed current + archive resolution union."""

    out: dict[str, dict] = {}
    for index_path in (INDEX_JSONL, ARCHIVE_INDEX_JSONL):
        if not index_path.exists():
            continue
        with index_path.open() as handle:
            for line in handle:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                uid = rec.get("uid")
                if uid:
                    out[uid] = rec
    return out


def _all_records() -> dict[str, dict]:
    """Current AND archived index rows — the read path's view of the vault.

    :func:`_records` above reads the same union for the citation list. This
    loader uses the shipped ADR-047 union reader because the paid path already
    receives a Studio root as an injection point in its tests and at runtime.
    Both paths therefore resolve archived and superseded rows as ordinary
    indexed documents.

    So keying eligibility on the current projection would refuse to read most
    of what orient ranks, on the grounds of which projection file a row was
    written to. The governed file is on disk either way. That is the same
    mistake as deriving egress from a publishing label, and it is corrected in
    the same direction: read from the union, decide on the document.

    Routed through the shipped union reader rather than a second glob, because
    keeping that routing in one module is what ADR-047 is for.
    """

    out: dict[str, dict] = {}
    for rec in index_surfaces.load_index_records(ROOT, include_archive=True):
        uid = rec.get("uid")
        if uid:
            out.setdefault(uid, rec)
    return out


class AnchorResolutionError(ValueError):
    """A free-text question could not be anchored honestly."""


def resolve_question_anchor(
    question: str,
    *,
    index_path: Optional[Path] = None,
    studio_root: Optional[Path] = None,
    files_root: Optional[Path] = None,
    records: Optional[Mapping[str, Mapping[str, Any]]] = None,
    visible_uids=None,
    original_access=None,
) -> dict[str, Any]:
    """Resolve prose through FTS, then current mounted extracted bodies.

    The cache fallback exists for the interval between extraction and an index
    rebuild.  It is deliberately bounded to indexed external-artifact records
    and reads each body through Stage C's current-cache validator, so a stale,
    missing or dataless source can never become an answer.
    """

    if not isinstance(question, str) or not question.strip():
        raise AnchorResolutionError("question must be non-empty text")
    terms = tuple(
        term
        for term in distiller_query.normalize_query_terms(question)
        if term not in _TERM_STOPWORDS
    )
    if not terms:
        raise AnchorResolutionError("question has no searchable terms")
    target = Path(index_path or INDEX_SQLITE)
    try:
        with sqlite3.connect(f"file:{target}?mode=ro", uri=True) as conn:
            visible_clause = ""
            search_table = "entries_fts"
            if visible_uids is not None:
                visible_uids = frozenset(visible_uids)
                conn.execute("CREATE TEMP TABLE orient_anchor_visible(uid TEXT PRIMARY KEY)")
                conn.executemany("INSERT INTO orient_anchor_visible VALUES (?)", ((uid,) for uid in visible_uids))
                visible_clause = " AND uid IN (SELECT uid FROM temp.orient_anchor_visible)"
                # FTS BM25 statistics must come from the same authorized corpus;
                # a WHERE clause alone still uses the global hidden-body statistics.
                conn.execute("CREATE VIRTUAL TABLE temp.orient_anchor_fts USING fts5(uid UNINDEXED, title, body)")
                conn.execute("INSERT INTO temp.orient_anchor_fts SELECT uid, title, body FROM entries_fts "
                             "WHERE uid IN (SELECT uid FROM temp.orient_anchor_visible)")
                search_table = "orient_anchor_fts"
            frequencies = []
            for term in terms:
                expression = f'"{term.replace(chr(34), chr(34) * 2)}"'
                count = conn.execute(
                    f"SELECT count(*) FROM {search_table} "
                    f"WHERE {search_table} MATCH ?" + visible_clause,
                    (expression,),
                ).fetchone()[0]
                if count:
                    frequencies.append((int(count), term, expression))
            if frequencies:
                _count, anchor_term, expression = min(frequencies)
                rows = conn.execute(
                    f"SELECT uid, bm25({search_table}) AS score "
                    f"FROM {search_table} WHERE {search_table} MATCH ? " + visible_clause +
                    " ORDER BY score, uid LIMIT 20",
                    (expression,),
                ).fetchall()
            else:
                rows = []
    except sqlite3.Error as exc:
        raise AnchorResolutionError(
            f"studio search index unavailable at {target}: {exc}"
        ) from exc
    for uid, score in rows:
        if isinstance(uid, str) and governed_path.is_governed_uid_shape(uid):
            return {
                "uid": uid,
                "terms": terms,
                "anchor_term": anchor_term,
                "score": float(score),
                "method": "entries_fts",
            }

    root = Path(studio_root or ROOT)
    indexed_records = dict(records) if records is not None else _records()
    reader = stage_c.studio_body_reader(
        root,
        Path(files_root or (root / "vault" / "files")),
        indexed_records,
        original_access=original_access,
    )
    hits: list[tuple[int, int, str, str]] = []
    unavailable: list[stage_c.BodySourceError] = []
    for uid, record in sorted(indexed_records.items()):
        if (
            not governed_path.is_governed_uid_shape(str(uid))
            or record.get("type") != "external-artifact"
            or (visible_uids is not None and uid not in visible_uids)
        ):
            continue
        try:
            text = reader.source(str(uid)).body.decode("utf-8", errors="ignore")
        except stage_c.BodySourceError as error:
            unavailable.append(error)
            continue
        normalized = tuple(distiller_query.normalize_query_terms(text))
        counts = Counter(normalized)
        matched = tuple(term for term in terms if counts.get(term, 0))
        if matched:
            hits.append(
                (
                    len(matched),
                    sum(counts[term] for term in matched),
                    str(uid),
                    min(matched, key=lambda term: (counts[term], term)),
                )
            )
    if hits:
        matched_count, occurrences, uid, anchor_term = min(
            hits, key=lambda hit: (-hit[0], -hit[1], hit[2])
        )
        return {
            "uid": uid,
            "terms": terms,
            "anchor_term": anchor_term,
            "score": float(-(matched_count * 1_000_000 + occurrences)),
            "method": "extracted-cache-current",
        }
    if unavailable:
        codes = ", ".join(sorted({error.code for error in unavailable}))
        raise AnchorResolutionError(
            "no indexed or current extracted body answers the question terms; "
            f"{len(unavailable)} mounted cache record(s) unavailable ({codes})"
        )
    raise AnchorResolutionError(
        "no indexed or current extracted body answers the question terms"
    )


def _describe(member) -> str:
    """Why this item is in the circle, in words rather than field names.

    The relation vocabulary is small and closed, so this is a lookup rather
    than a guess. An unmapped relation falls through to its own name with the
    underscores softened — visible rather than silently blank, because a
    reason nobody can read is the defect this tool exists to fix.
    """

    relation = (getattr(member, "relation", "") or "").strip()
    distance = getattr(member, "distance", None)
    phrase = {
        "member_of-parent":     "sits directly under it",
        "member_of-ancestor":   "is a parent project above it",
        "member_of-child":      "sits inside it",
        "ref-of-task":          "this work references it",
        "ref-to-task":          "it references this work",
        "refs":                 "this work references it",
        "governed_by-of-task":  "governs how this work is done",
        "neighbor-of-task":     "sits beside it in the graph",
        "type-sibling":         "another document of the same kind",
        "walk-hop-from":        "reachable through the graph",
    }.get(relation)
    if phrase is None:
        phrase = relation.replace("_", " ").replace("-", " ") or "related"
    if distance in (None, 0):
        return phrase
    return f"{phrase} · {'1 hop' if distance == 1 else f'{distance} hops'} away"


# B5 (f015b9d7b01d, Implementation Contract 4): nothing orient shows is a claim the disk cannot back. An imported file whose
# ORIGINAL is not on this machine is listed with a plain mark, never omitted and never shown as present; a file whose original
# is here carries no mark at all, so every other item's output is byte-identical to what it was. The check reads the
# filesystem only (a stat of the recorded path); it never opens, hydrates or fetches anything.
from lib.original_mark import original_mark, ORIGINAL_NOT_HERE, ORIGINAL_UNCHECKED
#: The sentence that labels a member whose membership edge was kept from retained records because its original is offline
#: (Contract 3): it is a verified claim about the record, and an honest one about what was NOT re-checked.
OFFLINE_MEMBERSHIP_LABEL = "membership verified from retained records, original offline, companion binding not re-checked"


def _original_mark(rec: Mapping) -> Optional[str]:
    """``None`` when there is nothing to say (not an imported file, no recorded pointer, or the original is here); otherwise
    :data:`ORIGINAL_NOT_HERE`, or :data:`ORIGINAL_UNCHECKED` when the path cannot be stat-ed for a reason other than absence.

    The pointer is the record's ``source_path`` (then ``original_path``): absolute, or relative to the Studio root. The first
    one recorded decides; a record with neither makes no claim either way."""

    return original_mark(rec, ROOT)


def _with_original_mark(entry: dict, rec: Mapping, *, member: bool) -> dict:
    """Add the mark to an item or roster row, and only when there is one. A member whose original is offline is also labelled
    with how its membership was established."""

    mark = _original_mark(rec)
    if mark:
        entry["original"] = mark
        if member and mark == ORIGINAL_NOT_HERE:
            entry["membership"] = OFFLINE_MEMBERSHIP_LABEL
    return entry


# --------------------------------------------------------------------------- #
# READING — Stage C. The only part of this tool that can spend money.          #
# --------------------------------------------------------------------------- #

#: How many documents one read takes. Read off Stage C rather than restated:
#: two copies of a batch size are two batch sizes waiting to disagree. It is
#: also NOT tuned upward to compensate for a low eligibility rate — a bigger
#: circle at a low rate spends more to leave more out.
K_READ = stage_c.K_SURVIVORS

#: The closed vocabulary of reasons a ranked survivor was not read. These are
#: FIELDS, not prose: the renderers consume the list and print one line per
#: entry, so a dropped document cannot be lost in a sentence a reader skims.
#:
#: Three reasons and no fourth. Outside-origin is no longer a reason to drop a
#: document; W5 labels it and lets the existing provider gates decide.
DROP_UNGOVERNED = "no-governed-body"
DROP_BATCH = "outside-the-batch"
DROP_SPEND = "over-the-call-ceiling"

_DROP_SENTENCE = {
    DROP_UNGOVERNED: (
        "the reader found neither a governed body nor a mounted extracted body"
    ),
    DROP_BATCH: f"the reader takes {K_READ} at a time and this one fell outside",
    DROP_SPEND: "adding it would push the one batched call past its spend ceiling",
}

#: The three marks of an outside origin, read off a governed file's own
#: frontmatter. ``source_hash`` is the import walker's provenance stamp: it
#: records the digest of the file the artifact was carried in FROM, so nothing
#: the studio wrote can have one. It is the structural mark of the three —
#: ``type`` and ``extraction_scope`` are labels and an edit can move them.
_IMPORTED_MARKS = (
    re.compile(r"^source_hash:", re.MULTILINE),
    re.compile(r"^type:\s*['\"]?external-artifact['\"]?\s*$", re.MULTILINE),
    re.compile(r"^extraction_scope:\s*['\"]?external['\"]?\s*$", re.MULTILINE),
)


@dataclass(frozen=True)
class MeteredEdge:
    """Where a read's money comes from, and who answers the call.

    Every default here is the real one: the real Studio's spend ledger, the
    real policy, the real provider. The fields exist because Stage C's metered
    edge takes each of them as an injection point, and a test that cannot
    substitute the provider is a test that spends money to run.
    """

    studio_root: Path = ROOT
    run_uid: Optional[str] = None
    provider_call: Any = None
    policy_resolver: Any = None
    clock: Any = None
    reservation_id_factory: Any = None
    environment: Optional[Mapping[str, str]] = None
    response_observer: Any = None


@dataclass(frozen=True)
class _TaskSource:
    """The task's own words, for C1's brief. Duck-typed by Stage C.

    ``body`` is the task's on-disk body cut to whatever the brief's route can
    afford — see :func:`_fit`. ``body_bytes`` and ``body_bytes_total`` travel
    with it so the block can say when the brief was written from part of a task
    rather than all of it; a brief silently written from a third of its task is
    a yardstick nobody knows is short.
    """

    uid: str
    title: str
    body: str
    links: tuple
    body_bytes: int
    body_bytes_total: int


def _imported(uid: str, rec: dict, *, source_bytes=None) -> bool:
    """Did this entry's words come from outside the studio?

    THIS IS NOT ``extraction_scope``, and keeping the two apart is the point.
    ``extraction_scope`` answers "may this go on the website", which is a
    publishing question; it is load-bearing for the website and is not widened
    here. Whether a document may cross to a model provider is a different
    question with a different answer, and deriving one from the other is what
    made 2,400 agent-authored records ineligible for a reason that had nothing
    to do with models.

    So: agent-authored governed content defaults to eligible, because every
    word of it was written by a model in the first place and withholding it now
    protects nothing. What is carved out is content with a genuine outside
    origin — the imported decks, Word files and PDFs — and it is recognised by
    three independent marks, because any one of them can be edited away:

      * the capsule type the importer assigns (``type: external-artifact``),
      * the ``external`` publishing label, and
      * the importer's own ``source_hash`` provenance stamp, which records the
        digest of the file the artifact came in FROM and which nothing the
        studio authored can have.

    Any one mark is enough. They are read from the index row AND from the
    file's own frontmatter, because a governed file with no index row at all is
    still a document with an origin, and the safe answer to "I cannot tell" is
    the one that keeps the bytes at home.
    """

    if rec.get("type") == "external-artifact":
        return True
    if (rec.get("extraction_scope") or "").strip().casefold() == "external":
        return True
    if source_bytes is not None:
        head = source_bytes.decode('utf-8', errors='ignore')[:8192]
        if rec.get('source_hash'):
            return True
    else:
        path = FILES / f"{uid}.md"
        if not path.is_file():
            return False
        head = path.read_text(errors="ignore")[:8192]
    if not head.startswith("---"):
        return False
    fence = head.find("\n---", 3)
    front = head[3:fence if fence > 0 else None]
    return any(mark.search(front) for mark in _IMPORTED_MARKS)


def egress_class(uid: str, records: dict, *, reader=None) -> str:
    """The policy segment class Stage C's egress gate reads for ``uid``.

    Handed to Stage C as its independent ``segment_class_of``. Outside origin
    is a disclosure label, not an automatic egress refusal: audience and
    extraction scope answer different questions. Consent, geo and spend remain
    enforced by the metered edge.

    The governed body is what is classified, so a document with no governed
    body is private by default. That is not an egress judgement about it; there
    is simply nothing to send, and the read set drops it under its own reason
    before this is ever consulted.
    """

    if reader is not None:
        try:
            reader.source(uid)
        except (OSError, ValueError):
            return "private"
        return vp.OS_SEGMENT
    rec = records.get(uid) or {}
    source_path = _text(rec.get("source_path")).strip()
    if not (FILES / f"{uid}.md").is_file() and not source_path:
        return "private"
    return vp.OS_SEGMENT


def _read_set(items: list, records: dict, *, reader=None) -> tuple[list, list]:
    """Split the ranked survivors into what can be read and what cannot.

    Returns ``(uids, dropped)``. Outside-origin records survive this split and
    are labelled by ``_named``. Missing body, batch bound and spend trim remain
    separate because they have separate fixes.

    Note what is NOT a gate. Whether the current index projection carries the
    entry decides nothing — over half the ranked survivors in this vault are
    archived rows, and an archived governed file is a file.
    """

    keep, dropped = [], []
    for item in items:
        uid = item["uid"]
        rec = records.get(uid) or {}
        if reader is not None:
            try:
                reader.source(uid)
                present = True
            except (OSError, ValueError):
                present = False
        else:
            present = (FILES / f"{uid}.md").is_file() or bool(_text(rec.get("source_path")).strip())
        if not present:
            dropped.append({**_named(item, records, reader=reader), "reason": DROP_UNGOVERNED})
        else:
            keep.append(item)
    for item in keep[K_READ:]:
        dropped.append({**_named(item, records, reader=reader), "reason": DROP_BATCH})
    return [item["uid"] for item in keep[:K_READ]], dropped


def _text(value) -> str:
    """One index field as a string, or empty if it is not one.

    Index rows are JSON, and a field that is a list or a null in one row is a
    string in the next. A name is only a name if it is text. Canonical titles
    arrive losslessly from the composed index; callers trim display whitespace
    at the point of use without rereading source files.
    """

    return value if isinstance(value, str) else ""


def _mounted_real_path(rec: Mapping[str, Any]) -> str:
    value = _text(rec.get("source_path")).strip()
    if not value:
        return ""
    source = Path(value).expanduser()
    if not source.is_absolute():
        source = ROOT / source
    return str(source) if source.exists() else ""


#: One held listing of the governed homes per Studio for this run (task f01566e2bc2a).
_WHERE_LISTINGS: dict = {}


def _governed_where(uid: str) -> str:
    """The Studio-relative file carrying `uid` in a governed home, whatever it is called
    today, or "". The Studio is the one FILES lies in, as for the bare check above. Two
    files claiming the uid are named on stderr and "" is returned: orient only reads
    (v1.106 item 7, task f01566e2bc2a)."""
    studio = Path(FILES).parent.parent.resolve()
    try:
        listing = _WHERE_LISTINGS.get(studio)
        if listing is None:
            listing = _WHERE_LISTINGS[studio] = governed_path.GovernedListing(studio)
        found = governed_path.resolve_governed_path(str(uid), studio, listing=listing)
    except governed_path.AmbiguousGovernedPath as exc:
        print(f"note: {uid}: path not chosen: {exc}", file=sys.stderr)
        return ""
    except (governed_path.UnsafeGovernedPath, governed_path.FrontmatterTooLong):
        return ""
    return "" if found is None else found.relative_to(studio).as_posix()


def _named(item: dict, records: dict, *, reader=None, original_access=None, source_declined=False) -> dict:
    """Name the thing, then cite it from the current + archive union.

    ``archived`` travels as a field rather than a suffix on the title, so the
    read renderers can state lifecycle without either renderer parsing a
    display string. The ranked list also reads the union, so archived members
    retain their real title, type, status and governed path there.

    ``where`` is the entry's real path, and it is EMPTY when there is no real
    path to give. The citation list below prints ``vault/files/<uid>.md`` for
    every row because that is the shape it has always had, but next to "this
    is not a governed body" the same string is a contradiction: it names a
    file to explain that the file is not there. An empty ``where`` is how the
    renderers know to say the reason and nothing else.
    """

    uid = item["uid"]
    rec = records.get(uid) or {}
    title = _text(rec.get("title")).strip()
    if not title:
        # Some governed types keep their name in another field. A memory
        # entry's is ``context`` — that is where the type puts its name, not a
        # workaround for a missing one. Printing "an entry no index carries"
        # over a record the index describes in a sentence is the UID habit
        # wearing a different hat, and it renders eight distinct documents as
        # eight copies of the same line.
        title = next(
            (value for value in
             (_text(rec.get("description")).strip(),
              _text(rec.get("context")).strip())
             if value),
            "",
        )
    if not title:
        supplied = _text(item.get("title")).strip()
        title = "" if supplied.endswith("— not in the index") else supplied
    if not title:
        title = ("an entry the index carries under no name" if rec
                 else "an entry no index carries")
    access = original_access or getattr(reader, "original_access", None)
    if getattr(reader, "source_disclosure", None) is not None:
        try:
            source_declined = source_declined or reader.source_declined(uid)
        except (OSError, ValueError):
            pass
    withheld = source_declined or (access is not None and access.withheld(uid, rec))
    real_source = None if withheld else _mounted_real_path(rec)
    where = "" if withheld else real_source or _text(rec.get("path")).strip()
    if not where and not withheld and (FILES / f"{uid}.md").is_file():
        where = f"vault/files/{uid}.md"
    if not withheld and not real_source and not (where and (Path(FILES).parent.parent / where).is_file()):
        # A stale row names a file renamed since, or none (task f01566e2bc2a): the
        # file as it is named today, when one carries the uid.
        where = _governed_where(uid) or where
    content_class = _text(rec.get("content_class")).strip() or "unclassified"
    source_bytes = b'' if withheld else None
    if reader is not None:
        try:
            source_bytes = reader.source(uid).source_bytes
        except (OSError, ValueError):
            source_bytes = b''
    return {
        "uid": uid,
        "title": title,
        "where": where,
        "archived": bool(rec) and index_surfaces.is_archive_record(rec),
        "content_class": content_class,
        "outside_origin": _imported(uid, rec, source_bytes=source_bytes) if reader is not None or withheld else _imported(uid, rec),
    }


@dataclass(frozen=True)
class AdmissionQuote:
    """The one arithmetic result used by preview and local admission."""

    task: str
    model: str
    request_bytes: int
    request_sha256: str
    max_tokens: int
    token_estimate: int
    worst_case_nano_usd: int
    ceiling_nano_usd: int
    admitted: bool


def _admission_quote(
    task: str,
    payload: dict,
    *,
    system: str,
    max_tokens: int,
    response_format: str | None = None,
) -> AdmissionQuote:
    """Price one request through the shipped metered-edge arithmetic.

    Prices the request through the SHIPPED admission arithmetic — the same
    serializer and the same worst-case pricer :mod:`lib.metered_model` uses —
    against the same route ceiling. Nothing about the ceiling is restated here;
    a second copy of it is a second ceiling. The returned object is rendered by
    the preview and read by the local gate, so those surfaces cannot agree by
    coincidence while using different numbers.
    """

    model, ceiling = MODEL_ROUTES[task]
    edge_quote = metered_model.quote_request_admission(
        task,
        [
            {
                "role": "user",
                "content": json.dumps(payload, sort_keys=True, ensure_ascii=False),
            }
        ],
        max_tokens=max_tokens,
        system=system,
        model=model,
        ceiling_nano_usd=ceiling,
        response_format=response_format,
    )
    return AdmissionQuote(
        task=task,
        model=model,
        request_bytes=edge_quote.request_bytes,
        request_sha256=edge_quote.request_sha256,
        max_tokens=max_tokens,
        # Admission deliberately assumes one input token per request byte.
        token_estimate=edge_quote.request_bytes + max_tokens,
        worst_case_nano_usd=edge_quote.worst_case_nano_usd,
        ceiling_nano_usd=ceiling,
        admitted=edge_quote.admitted,
    )


def _admits(
    task: str,
    payload: dict,
    *,
    system: str,
    max_tokens: int,
    response_format: str | None = None,
) -> bool:
    """Compatibility bool, projected from the shared admission quote."""

    return _admission_quote(
        task,
        payload,
        system=system,
        max_tokens=max_tokens,
        response_format=response_format,
    ).admitted


def _fit(uid: str, title: str, body: str, links: tuple) -> Optional[_TaskSource]:
    """Cut the task's body down to what C1's route can afford, or give up.

    The brief runs on the cheap parse route, whose per-call ceiling is spent
    mostly on the edge's fixed request overhead: it admits roughly 2,400 bytes
    of task. Real task bodies run to a median of 1,788 bytes and a p75 of
    4,519, so more than a quarter of them would refuse outright — measured, not
    assumed, and the reason this function exists at all rather than the
    constant that would have shipped instead.

    Returns ``None`` when even an empty body will not admit, which means the
    title or the link list alone has overrun the ceiling. Refusing is right:
    there is no honest brief to write from nothing.
    """

    def fits(candidate: str) -> bool:
        return _admits(
            stage_c.C1_TASK_CLASS,
            {"task_uid": uid, "title": title, "body": candidate,
             "links": list(links)},
            system=stage_c.C1_SYSTEM_PROMPT,
            max_tokens=stage_c.C1_MAX_OUTPUT_TOKENS,
        )

    total = len(body.encode("utf-8"))
    if fits(body):
        return _TaskSource(uid, title, body, links, total, total)
    if not fits(""):
        return None
    low, high = 0, len(body)
    while low < high:
        middle = (low + high + 1) // 2
        if fits(body[:middle]):
            low = middle
        else:
            high = middle - 1
    kept = body[:low].rstrip()
    return _TaskSource(uid, title, kept, links,
                       len(kept.encode("utf-8")), total)


def _affordable(task_uid: str, uids: list, bodies: dict, source_windows=None, response_format=None) -> tuple[list, list]:
    """Trim the batch from the tail until the one C2 call admits.

    Dropping the lowest-ranked first is the only ordering that does not throw
    away the ranking Stage B just computed. Every trim is named, because a
    batch quietly shortened to fit a budget is a partial answer wearing a whole
    one's clothes.
    """

    kept, cut = list(uids), []
    while kept:
        payload = _c2_preview_payload(task_uid, kept, bodies, source_windows)
        if _admits(stage_c.C2_TASK_CLASS, payload,
                   system=stage_c.C2_SYSTEM_PROMPT,
                   max_tokens=stage_c.C2_MAX_OUTPUT_TOKENS,response_format=response_format):
            break
        cut.append(kept.pop())
    return kept, cut


#: The worst-case stand-in for a C1 brief the preview cannot have yet (Lock 3:
#: C1 runs before any survivor body is read, and pricing happens before C1
#: runs at all). Sized to RESPONSE_MAX_BYTES — the one place a real brief's
#: length is already bounded exactly, before it can reach C2 — rather than a
#: second, looser bound on the same fact (W5 AC5, Argus A166 ruling
#: evt_b51c083be28ac6fe_00000350).
_C2_PREVIEW_BRIEF_PLACEHOLDER = "x" * stage_c.RESPONSE_MAX_BYTES


def _c2_preview_payload(task_uid: str, uids: list, bodies: dict, source_windows=None) -> dict:
    return {
        "brief": _C2_PREVIEW_BRIEF_PLACEHOLDER,
        "task_uid": task_uid,
        "survivors": [
            stage_c.model_copy_payload(uid, bodies[uid], stage_c.canonical_copy_windows(
                bodies[uid], source_windows[uid] if source_windows is not None
                else stage_c.select_source_windows(bodies[uid]))[0]) for uid in uids
        ],
    }


def _quote_identity(
    task_uid: str,
    question: Optional[str],
    uids: list[str],
    bodies: Mapping[str, bytes],
    quotes: tuple[AdmissionQuote, ...],
) -> str:
    """Bind approval to this exact anchor, body set and serialized quote."""

    claim = {
        "version": 1,
        "task_uid": task_uid,
        "question": question,
        "documents": [
            {"uid": uid, "body_sha256": hashlib.sha256(bodies[uid]).hexdigest()}
            for uid in uids
        ],
        "requests": [
            {
                "task": quote.task,
                "request_sha256": quote.request_sha256,
                "worst_case_nano_usd": quote.worst_case_nano_usd,
            }
            for quote in quotes
        ],
    }
    return hashlib.sha256(
        json.dumps(claim, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class ReadPreparation:
    """Provider-free read plan shared by preview and execution."""

    records: dict
    uids: tuple[str, ...]
    dropped: tuple[dict, ...]
    reader: stage_c.StudioBodyReader
    bodies: dict[str, bytes]
    source: Optional[_TaskSource]
    quotes: tuple[AdmissionQuote, ...]
    preview: dict
    refusal: Optional[str] = None
    detail: Optional[str] = None
    source_bound: bool = False
    source_windows: Optional[Mapping] = None
    response_format: Optional[str] = None


def prepare_read(
    task_uid: str,
    task_title: str,
    items: list,
    *,
    question: Optional[str] = None,
    records: Optional[dict] = None,
    reader: Optional[stage_c.StudioBodyReader] = None,
    response_format: Optional[str] = None,
    principal: Optional[str] = None,
) -> ReadPreparation:
    """Build and price the exact local body set before any provider call."""

    source_bound = reader is not None
    records = _all_records() if records is None else records
    if reader is None and principal is not None:
        access = original_access_for_viewer(ROOT, vp.ViewerProjection.from_repo_root(ROOT),
                                          vp.Viewer(principal_uid=principal))
        reader = stage_c.studio_body_reader(ROOT, FILES, records, original_access=access)
    task_title = question or (records.get(task_uid) or {}).get("title") or task_title
    uids, dropped = _read_set(items, records, reader=reader) if reader is not None else _read_set(items, records)
    reader = reader or stage_c.studio_body_reader(ROOT, FILES, records)
    if not uids:
        preview = {
            "status": "nothing-readable",
            "count": 0,
            "documents": [],
            "token_estimate": 0,
            "dollar_estimate": 0.0,
            "worst_case_nano_usd": 0,
            "admitted": False,
            "approval_required": False,
            "quotes": [],
        }
        return ReadPreparation(
            records, (), tuple(dropped), reader, {}, None, (), preview
        )

    try:
        if question is not None:
            task_body = question
            links: tuple[str, ...] = ()
        else:
            task_body = reader(task_uid).decode("utf-8", errors="replace")
            links = tuple(
                str(link)
                for link in ((records.get(task_uid) or {}).get("member_of") or ())
            )
        source = _fit(task_uid, task_title, task_body, links)
        if source is None:
            raise ValueError(
                "the task/question identity alone overruns the brief route ceiling"
            )
        bodies = {uid: reader(uid) for uid in uids}
        selected_windows = {uid: stage_c.select_source_windows(body, question, source_title=(records.get(uid) or {}).get("title"))
                            for uid, body in bodies.items()}
        copy_plans = {uid: stage_c.canonical_copy_windows(body, selected_windows[uid])
                      for uid, body in bodies.items()}
        windows = {uid: plan[0] for uid,plan in copy_plans.items()}
        dropped.extend({**item,"reason":"no-copyable-source-runs"} for item in items
                       if item["uid"] in windows and not windows[item["uid"]])
        uids = [uid for uid in uids if windows[uid]]
    except (OSError, ValueError, stage_c.BodySourceError) as error:
        preview = {
            "status": "unavailable",
            "count": 0,
            "documents": [],
            "token_estimate": 0,
            "dollar_estimate": 0.0,
            "worst_case_nano_usd": 0,
            "admitted": False,
            "approval_required": False,
            "quotes": [],
            "refusal": getattr(error, "code", "BODY_UNREADABLE"),
            "detail": str(error),
        }
        return ReadPreparation(
            records,
            (),
            tuple(dropped),
            reader,
            {},
            None,
            (),
            preview,
            preview["refusal"],
            preview["detail"],
        )

    affordable, priced_out = _affordable(task_uid, uids, bodies, windows,response_format)
    by_uid = {item["uid"]: item for item in items}
    dropped.extend(
        {**_named(by_uid[uid], records, reader=reader if source_bound else None), "reason": DROP_SPEND}
        for uid in priced_out
    )
    bodies = {uid: bodies[uid] for uid in affordable}
    c1_payload = {
        "task_uid": task_uid,
        "title": source.title,
        "body": source.body,
        "links": list(source.links),
    }
    quotes: tuple[AdmissionQuote, ...] = ()
    if affordable:
        quotes = (
            _admission_quote(
                stage_c.C1_TASK_CLASS,
                c1_payload,
                system=stage_c.C1_SYSTEM_PROMPT,
                max_tokens=stage_c.C1_MAX_OUTPUT_TOKENS,
            ),
            _admission_quote(
                stage_c.C2_TASK_CLASS,
                _c2_preview_payload(task_uid, affordable, bodies, windows),
                system=stage_c.C2_SYSTEM_PROMPT,
                max_tokens=stage_c.C2_MAX_OUTPUT_TOKENS,
                response_format=response_format,
            ),
        )
    named = []
    for uid in affordable:
        entry = _named(by_uid[uid], records, reader=reader if source_bound else None)
        entry["where"] = reader.citation_path(uid)
        named.append(entry)
    worst = sum(quote.worst_case_nano_usd for quote in quotes)
    preview = {
        "status": "ready" if affordable else "nothing-readable",
        "count": len(affordable),
        "documents": named,
        "token_estimate": sum(quote.token_estimate for quote in quotes),
        "dollar_estimate": worst / 1_000_000_000,
        "worst_case_nano_usd": worst,
        "admitted": bool(quotes) and all(quote.admitted for quote in quotes),
        "approval_required": bool(affordable),
        "quotes": [
            {
                "task": quote.task,
                "model": quote.model,
                "request_bytes": quote.request_bytes,
                "request_sha256": quote.request_sha256,
                "max_tokens": quote.max_tokens,
                "token_estimate": quote.token_estimate,
                "worst_case_nano_usd": quote.worst_case_nano_usd,
                "ceiling_nano_usd": quote.ceiling_nano_usd,
                "admitted": quote.admitted,
            }
            for quote in quotes
        ],
        "source_window_policy": stage_c.SOURCE_WINDOW_POLICY,
        "source_copy_policy": stage_c.SOURCE_COPY_POLICY,
        "source_copy_omissions": {uid:copy_plans[uid][1] for uid in copy_plans if copy_plans[uid][1]},
        "original_window_selection": {uid:stage_c.source_window_payload(uid,bodies[uid],selected_windows[uid])["source_windows"]
                                      for uid in affordable},
        "copyable_spans": {uid:stage_c.source_copy_payload(uid,bodies[uid],windows[uid])["copyable_spans"]
                           for uid in affordable},
        "model_copyable_spans": {uid:stage_c.model_copy_payload(uid,bodies[uid],windows[uid])["copyable_spans"]
                                 for uid in affordable},
        "source_section_intent": {uid: stage_c.source_window_sections(windows[uid]) for uid in affordable},
        "source_windows": {uid: stage_c.source_window_payload(uid, bodies[uid], windows[uid])["source_windows"]
                           for uid in affordable},
        "quote_token": _quote_identity(
            task_uid, question, affordable, bodies, quotes
        ),
        # W5 AC5, third finding (Argus A166 ruling
        # evt_b51c083be28ac6fe_00000350): the declared call shape is C1 + C2
        # plus one shared response-contract or guard repair (ceiling = 3); this
        # figure prices only the first two. Disclosed rather than silently
        # under-shown.
        "priced_calls": 2,
        "declared_call_shape_calls": stage_c.MODEL_CALL_CEILING,
        "pricing_disclosure": (
            "This figure covers C1 + first-pass C2 only (2 of up to "
            f"{stage_c.MODEL_CALL_CEILING} possible calls); Stage C may make "
            "one additional C2-shaped repair call for JSON/schema/UID or "
            "source-span validation failure, sharing one repair allowance; "
            "that call is not priced here."
        ),
    }
    format_refusal=None
    if response_format is not None:
        from lib import llm
        preview['response_format']={'id':response_format,'schema_sha256':llm.STAGE_C_SCHEMA_SHA256}
        try:
            metered_model.validate_response_format_policy(stage_c.C2_TASK_CLASS,response_format,metered_model.resolve_policy(studio_root=ROOT))
        except Exception as error:
            format_refusal=str(error)
            preview.update(admitted=False,refusal='RESPONSE_FORMAT_NOT_ENABLED',detail=format_refusal)
    return ReadPreparation(
        records=records,
        uids=tuple(affordable),
        dropped=tuple(dropped),
        reader=reader,
        bodies=bodies,
        source=source,
        quotes=quotes,
        preview=preview,
        source_bound=source_bound,
        source_windows={uid: windows[uid] for uid in affordable},
        response_format=response_format,
        refusal='RESPONSE_FORMAT_NOT_ENABLED' if format_refusal else None,
        detail=format_refusal,
    )


def _spend(edge: MeteredEdge, policy, run_uid: str) -> dict:
    """What this run actually cost, read back off the spend ledger.

    The ledger and not the receipts, because a refused run has no receipts to
    return — Stage C raises, and C1's cost goes with it — while the ledger
    still holds every reservation the run made. Spend is the ledger's question
    to answer; this only asks it.
    """

    empty = {"spent_nano_usd": 0, "reserved_nano_usd": 0, "calls": []}
    root = Path(edge.studio_root) / metered_model.LEDGER_RELATIVE_PATH
    day = daily_spend.utc_day(edge.clock() if edge.clock else None)
    try:
        ledger = daily_spend.read_ledger(
            root,
            day=day,
            policy_uid=policy.uid,
            policy_version=policy.version,
            daily_ceiling_nano_usd=policy.daily_ceiling_nano_usd,
        )
    except Exception:
        return empty
    calls = []
    for record in ledger["reservations"].values():
        if record.get("run_uid") != run_uid:
            continue
        calls.append({
            "task": record.get("task"),
            "model": record.get("model"),
            "status": record.get("status"),
            "reserved_nano_usd": record.get("worst_case_nano_usd") or 0,
            "spent_nano_usd": record.get("actual_nano_usd") or 0,
        })
    calls.sort(key=lambda call: (call["task"] or "", call["model"] or ""))
    return {
        "spent_nano_usd": sum(call["spent_nano_usd"] for call in calls),
        "reserved_nano_usd": sum(call["reserved_nano_usd"] for call in calls),
        "calls": calls,
    }


def read_block(task_uid: str, task_title: str, items: list,
               viewer, deterministic, index_as_of: str,
               edge: MeteredEdge, *,
               question: Optional[str] = None,
               preparation: Optional[ReadPreparation] = None) -> dict:
    """Run Stage C over the readable survivors and return the block.

    Composes ``orient_deterministic``'s own output with
    :func:`lib.orient_stage_c.run_stage_c` directly rather than through
    ``distiller.orient``. Three reasons, all of them about not spending more or
    answering worse:

      * ``orient()`` hands Stage C the WHOLE ranked list, and Stage C refuses
        the entire run if any member of it may not cross. At today's rates that
        refuses almost every real task. The degraded read Metis ruled for —
        read what is eligible, name what is not — is not expressible there
        without changing ``lib/``, and changing ``lib/`` was not the job.
      * ``orient()`` also runs ``resolve_query`` and ``distill``, whose model
        edges this surface has no output for. Their spend is avoidable, and
        routing around a spend you do not need is not an optimisation.
      * ``distill`` runs AFTER Stage C, so a content-loader fault there discards
        a block that has already been paid for.

    Nothing about Stage C's guarantees is softened by the shorter path: R2's
    stamps, AC5's egress gate, AC7's one-read-per-body and Lock 2's guard are
    all enforced inside ``run_stage_c``, which is where they belong.
    """

    prepared = preparation or prepare_read(
        task_uid, task_title, items, question=question, principal=viewer.principal_uid
    )
    records = prepared.records
    uids = list(prepared.uids)
    dropped = list(prepared.dropped)
    block = {
        "status": "nothing-eligible",
        "considered": len(items),
        "read": [],
        "dropped": dropped,
        "dropped_count": len(dropped),
        "brief": "",
        "spans": [],
        "spend": {"spent_nano_usd": 0, "reserved_nano_usd": 0, "calls": []},
        "refusal": None,
        "detail": None,
        "task_body_bytes": 0,
        "task_body_bytes_total": 0,
        "preview": prepared.preview,
        "egress_report": [],
    }
    if prepared.refusal:
        block["status"] = "refused"
        block["refusal"] = prepared.refusal
        block["detail"] = prepared.detail
        return block
    if not uids:
        return block
    source = prepared.source
    if source is None:
        block["refusal"] = "BRIEF_WILL_NOT_FIT"
        block["detail"] = "the provider-free preparation produced no task brief source"
        block["status"] = "refused"
        return block
    block["task_body_bytes"] = source.body_bytes
    block["task_body_bytes_total"] = source.body_bytes_total
    by_uid = {item["uid"]: item for item in items}
    block["dropped_count"] = len(dropped)
    if not all(quote.admitted for quote in prepared.quotes):
        block["status"] = "refused"
        block["refusal"] = "STAGE_C_SPEND_CEILING"
        block["detail"] = "the shared preview/admission quote exceeds a route ceiling"
        return block

    resolve = edge.policy_resolver or metered_model.resolve_policy
    try:
        policy = resolve()
    except Exception as error:
        block["refusal"] = "POLICY_UNAVAILABLE"
        block["detail"] = str(error)
        block["status"] = "refused"
        return block

    run_uid = edge.run_uid or os.environ.get("TROPO_RUN_UID") or secrets.token_hex(4)  # RUN-RECORD DEFERRAL MARKER (3d430852): run-directory identity, the spec's declared deferral class — not a governed-record mint
    binding = metered_model.RunBinding(
        run_uid=run_uid,
        gateway_url=metered_model.GATEWAY_URL,
        virtual_key=f"sk-virtual-tropo-{run_uid}",
        studio_root=Path(edge.studio_root),
    )
    ledger_root = Path(edge.studio_root) / metered_model.LEDGER_RELATIVE_PATH
    try:
        daily_spend.initialize_ledger(
            ledger_root,
            policy_uid=policy.uid,
            policy_version=policy.version,
            daily_ceiling_nano_usd=policy.daily_ceiling_nano_usd,
            day=daily_spend.utc_day(edge.clock() if edge.clock else None),
        )
    except Exception:
        # Today's ledger already exists, which is the ordinary case on every
        # run after the first of the day. Anything worse than that is not
        # swallowed, only deferred: the reservation two steps down hits the
        # same ledger, and the metered edge refuses it by name. Raising here
        # instead would replace a named refusal with a traceback.
        pass

    block["read"] = list(prepared.preview["documents"])
    # W5 AC5 — the exact figure the human already approved binds the real C2
    # call's admission (Argus A166 ruling evt_b51c083be28ac6fe_00000350): one
    # value, computed once at preview time, passed rather than re-realized.
    c2_approved_ceiling_nano_usd = next(
        (
            quote.worst_case_nano_usd
            for quote in prepared.quotes
            if quote.task == stage_c.C2_TASK_CLASS
        ),
        None,
    )
    try:
        stage = stage_c.run_stage_c(
            task_uid=task_uid,
            task_source=source,
            viewer=viewer,
            visible_segments=frozenset({vp.OS_SEGMENT}),
            index_as_of=index_as_of,
            ranking=distiller.StageBRanking(
                viewer=viewer,
                index_as_of=index_as_of,
                uids=tuple(uids),
                deterministic=deterministic,
            ),
            circle=tuple(
                member.uid for member in deterministic.circle.members
            ),
            # The exact bytes priced and previewed above. Stage C reads this
            # mapping once and shares that read with its model and span guard.
            body_reader=lambda uid: prepared.bodies[uid],
            source_windows=prepared.source_windows,
            response_format=prepared.response_format,
            segment_class_of=lambda uid: egress_class(uid, records, reader=prepared.reader) if prepared.source_bound else egress_class(uid, records),
            run_binding=binding,
            provider_call=edge.provider_call,
            policy_resolver=resolve,
            clock=edge.clock,
            reservation_id_factory=edge.reservation_id_factory,
            environment=edge.environment,
            c2_approved_ceiling_nano_usd=c2_approved_ceiling_nano_usd,
            **({'response_observer':edge.response_observer} if edge.response_observer is not None else {}),
        )
        if edge.response_observer is not None:
            from dataclasses import asdict
            edge.response_observer({'kind':'stage-replay-artifacts',
                'artifacts':[asdict(artifact) for artifact in stage.replay_artifacts],
                'model_calls':[asdict(receipt) for receipt in stage.model_calls]})
    except stage_c.StageCRefusal as refusal:
        block["status"] = "refused"
        block["refusal"] = refusal.reason
        block["detail"] = refusal.message
        block["spend"] = _spend(edge, policy, run_uid)
        return block
    except Exception as error:
        # Past this line a reservation may already be held. A traceback here
        # would take the block down with it and the reader would never learn
        # what today's budget is now carrying, so the failure comes back as a
        # refusal like any other and the ledger is read either way.
        block["status"] = "refused"
        block["refusal"] = "READ_FAILED"
        block["detail"] = f"{type(error).__name__}: {error}"
        block["spend"] = _spend(edge, policy, run_uid)
        return block

    block["status"] = "read"
    block["brief"] = stage.c1_brief
    block["egress_report"] = [
        {"uid": row.uid, "segment_class": row.segment_class}
        for row in stage.egress_report
    ]
    block["spans"] = [
        {
            **_named(by_uid[span.uid], records, reader=prepared.reader if prepared.source_bound else None),
            "where": prepared.reader.citation_path(span.uid),
            # The source's own bytes. The guard threw the model's copy away.
            "text": span.span_text,
            "char_start": span.locator.char_start,
            "char_end": span.locator.char_end,
            "body_sha256": span.locator.body_sha256,
            "source_revision_sha256": prepared.reader.source(span.uid).revision_sha256,
            "domain": "raw-post-frontmatter" if prepared.reader.source(span.uid).source_kind == "governed-body" else "extracted-text",
            "unit": "unicode-codepoint",
        }
        for span in stage.spans
    ]
    block["spend"] = _spend(edge, policy, run_uid)
    return block


# --------------------------------------------------------------------------- #
# Tier-0 deterministic recall (dev-spec 4883fa94 / cascade amendment cd946580). #
# Enumerate exhaustively where it's cheap; select only where it's expensive.    #
# Neither helper calls a model, reads a body, or consults a clock — both are    #
# pure functions of the index rows, so AC6 determinism holds by construction.  #
# --------------------------------------------------------------------------- #
def _when(rec: dict) -> str:
    """The record's modified (or created) date, normalised to YYYY-MM-DD."""

    return str(rec.get("modified") or rec.get("created") or "")[:10]


def _index_clock(records: Mapping) -> str:
    """The newest modified date across the index — the deterministic clock.

    Ages are measured against the substrate's own newest row, never against
    wall-clock now(), so identical commands stay byte-identical (AC6) while a
    stale rendered artifact still reads as exactly how far it lags the index.
    """

    newest = ""
    for rec in records.values():
        when = _when(rec)
        # Only real dates advance the clock — template rows carry literal
        # "[YYYY-MM-DD]" placeholders, and "[" out-sorts every digit.
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", when) and when > newest:
            newest = when
    return newest


def _is_rendered_catalog(rec: dict) -> bool:
    """A rendered-catalog record: derived prose that does not re-render itself
    (the Writing Library TOC class — a73cef23 F6)."""

    if str(rec.get("subtype") or "").strip().lower() == "catalog":
        return True
    tags = {str(t).strip().lower() for t in (rec.get("tags") or ())}
    return bool(tags & {"catalog", "rendered", "front-desk"})


def _catalog_age_days(rec: dict, clock: str) -> Optional[int]:
    """Exact age of a rendered catalog vs the index clock, in days; None when
    the record is not a rendered catalog or either date is unparseable."""

    if not _is_rendered_catalog(rec):
        return None
    import datetime

    try:
        rendered = datetime.date.fromisoformat(_when(rec))
        newest = datetime.date.fromisoformat(clock)
    except ValueError:
        return None
    return (newest - rendered).days


def _is_archived(uid: str, rec: dict, current: Mapping) -> bool:
    """Archived by residence (archive index) OR by lifecycle (state field) —
    a row can sit in the current index with ``state: archived`` (the shells
    that outranked live series on 08-12 did exactly that)."""

    return uid not in current or str(rec.get("state") or "").strip().lower() == "archived"


def _viewer_visible(projection, viewer):
    """Item 9's one adapter (lib/orient_context.visible_adapter) over this answer's own
    projection and viewer, imported where it is used, as _rows_pointing_block does."""
    from lib import orient_context
    return orient_context.visible_adapter(projection, viewer)


def _visible_only(rows: list, visible) -> list:
    """The rows whose uid the viewer may see (f0151830c105 AC8, argus-a202's ruling 1749).

    `visible` is item 9's adapter over the answer's own projection and viewer, or None for
    a caller that passes no viewer. A hidden node is DROPPED and not counted: a count would
    make the number of hidden siblings observable, which viewer_projection forbids and lock
    note 8 accepted for the rows block only. A viewer the adapter cannot resolve sees none."""
    if visible is None or not rows:
        return rows
    seen = visible({row["uid"] for row in rows})
    return [] if seen is None else [row for row in rows if row["uid"] in set(seen)]


def _cited_uids(task: Mapping) -> list:
    """The task record's own outgoing `refs` relations, as its index row records them: a scalar
    `refs:` list, a `relationships:` entry, and the registry alias `references` alike
    (f01519c7da0b, argus-a222's ruling on T11). Read through lib/work_graph.source_relations, the
    one reader that normalizes aliases, so a malformed entry is that reader's diagnostic and is
    not listed."""
    from lib import work_graph

    uid = task.get("uid")
    if not isinstance(uid, str) or not uid:
        return []
    found = work_graph.source_relations(task, source_revision=INDEX_AS_OF)
    return [edge.target_uid for edge in found.relations if edge.predicate == "refs"]


def _one_hop_roster(task_uid: str, governed_ranks: Optional[Mapping] = None, *,
                    visible=None) -> dict:
    """Every node one structural hop from the task — complete for this viewer, never truncated.

    The circle's membership budget cuts in (seed-distance, UID) order, so a
    high-UID live sibling can lose its seat to a low-UID archived shell before
    the ranker ever sees either (the 2026-08-12 miss, a73cef23 F1-corrected).
    This roster is the floor under that cut: names are ~80 bytes each, so the
    complete 1-hop truth is always affordable and always shown. `visible`: see
    _visible_only; the text answer passes its viewer's, so a node the viewer may not
    see is never named here (f0151830c105 AC8).

    One hop is the member_of parents, children and siblings, and the records the
    task itself cites (`_cited_uids`, relation "cited"), because a project's
    `cite` is a relation one hop away (f01519c7da0b). A cited record that is
    already a parent, child or sibling keeps that row and is not listed twice.
    """

    records = _all_records()
    current = _records()
    clock = _index_clock(records)
    ranks = governed_ranks or {}
    task = records.get(task_uid) or {}
    parents = [str(u) for u in (task.get("member_of") or ())]
    rows: dict = {}

    def add(uid: str, relation: str) -> None:
        rec = records.get(uid)
        if rec is None or uid == task_uid or uid in rows:
            return
        rows[uid] = {
            "uid": uid,
            "relation": relation,
            "type": rec.get("type") or "?",
            "status": rec.get("status") or "",
            "modified": _when(rec),
            "title": rec.get("title") or "(untitled)",
            "archived": _is_archived(uid, rec, current),
            # AC7 (lock-break form): the governed rank is DISCLOSED wherever
            # the complete evidence lists a node the ranked view may not show.
            "governed_rank": ranks.get(uid),
            "catalog_age_days": _catalog_age_days(rec, clock),
        }
        _with_original_mark(rows[uid], rec, member=relation == "child")      # B5: no key at all when the original is here

    for parent in parents:
        add(parent, "parent")
    for uid, rec in records.items():
        member_of = [str(u) for u in (rec.get("member_of") or ())]
        if task_uid in member_of:
            add(uid, "child")
        elif parents and any(p in member_of for p in parents):
            add(uid, "sibling")
    for uid in _cited_uids(task):
        add(uid, "cited")
    ordered = _visible_only(sorted(
        rows.values(), key=lambda r: (r["modified"], r["uid"]), reverse=True
    ), visible)
    return {"nodes": ordered, "total": len(ordered)}


#: Tokens too generic to carry a keyword query on their own.
_TERM_STOPWORDS = distiller_query.QUERY_STOPWORDS

#: Keyword hits carried in --json. The COUNT is always honest (``total``); the
#: list is bounded so a generic term cannot balloon the answer. Loud, not silent.
_KEYWORD_JSON_CAP = 200

#: Keyword hits shown in the text rendering (AC3: capped at 40, loudly).
_KEYWORD_TEXT_CAP = 40


def _query_terms(task_rec: dict, extra: tuple) -> tuple:
    """Deterministic term extraction: task title tokens + tags + caller terms."""

    raw = []
    for tok in re.split(r"[^0-9A-Za-z]+", str(task_rec.get("title") or "").lower()):
        if len(tok) >= 4 and tok not in _TERM_STOPWORDS:
            raw.append(tok)
    for tag in (task_rec.get("tags") or ()):
        tag_norm = str(tag).lower().strip()
        if tag_norm:
            raw.append(tag_norm)
        for tok in re.split(r"[^0-9A-Za-z]+", tag_norm):
            if len(tok) >= 4 and tok not in _TERM_STOPWORDS:
                raw.append(tok)
    for term in extra:
        term_norm = str(term).lower().strip()
        if term_norm:
            raw.append(term_norm)
    return tuple(sorted(set(raw)))


def _keyword_hits(task_uid: str, extra_terms: tuple,
                  governed_ranks: Optional[Mapping] = None, *, visible=None) -> dict:
    """Tier-0 keyword recall over the current + archive index rows.

    The 2026-08-12 control (a73cef23 F2): a plain grep over the index found the
    complete live series the circle missed, in sub-second time, for $0. This is
    that grep made structural — always run, never model-dependent. Hits are
    UNRANKED next to the circle: match provenance travels with each hit so the
    reader (or a later Tier-1 triage) judges relevance from evidence. `visible`: see
    _visible_only; hits are filtered before the cap and the count (f0151830c105 AC8).
    """

    records = _all_records()
    current = _records()
    ranks = governed_ranks or {}
    terms = _query_terms(records.get(task_uid) or {}, extra_terms)
    if not terms:
        return {"terms": [], "hits": [], "total": 0}
    hits = []
    for uid, rec in records.items():
        if uid == task_uid:
            continue
        haystacks = (
            ("title", str(rec.get("title") or "").lower()),
            ("description", str(rec.get("description") or "").lower()),
            ("tags", " ".join(str(t).lower() for t in (rec.get("tags") or ()))),
        )
        matched = sorted(
            term for term in terms if any(term in hay for _, hay in haystacks)
        )
        if not matched:
            continue
        hits.append({
            "uid": uid,
            "title": rec.get("title") or "(untitled)",
            "type": rec.get("type") or "?",
            "status": rec.get("status") or "",
            "modified": _when(rec),
            "archived": _is_archived(uid, rec, current),
            "terms_matched": matched,
            "governed_rank": ranks.get(uid),
        })
    hits = _visible_only(hits, visible)
    hits.sort(key=lambda h: (h["modified"], h["uid"]), reverse=True)
    hits.sort(key=lambda h: len(h["terms_matched"]), reverse=True)
    return {"terms": list(terms), "hits": hits[:_KEYWORD_JSON_CAP],
            "total": len(hits)}


def visibility_report(
    *,
    records: Optional[Mapping[str, dict]] = None,
    projection: Optional[vp.ViewerProjection] = None,
    principal_uids: Optional[tuple[str, ...]] = None,
    principal_names: Optional[Mapping[str, str]] = None,
) -> dict:
    """Derive per-principal content-class counts from live group resolution."""

    live_records = dict(records or _all_records())
    live_projection = projection or vp.ViewerProjection.from_repo_root(ROOT)
    uids = principal_uids or _authority_principal_uids()
    names = dict(principal_names or _principal_names())
    principals: dict[str, dict] = {}
    visible_signatures: list[tuple[str, ...]] = []
    for principal_uid in uids:
        result = live_projection.filter_visible_uids(
            live_records.keys(), vp.Viewer(principal_uid=principal_uid)
        )
        if not result.ok:
            principals[principal_uid] = {
                "name": names.get(principal_uid, principal_uid),
                "error": str(result.error),
                "visible_records": None,
                "content_classes": {},
                "missing_content_class": None,
            }
            continue
        visible = tuple(result.value)
        visible_signatures.append(visible)
        classes = Counter(
            _text(live_records[uid].get("content_class")).strip()
            for uid in visible
            if uid in live_records
            and _text(live_records[uid].get("content_class")).strip()
        )
        missing = sum(
            1
            for uid in visible
            if uid in live_records
            and not _text(live_records[uid].get("content_class")).strip()
        )
        principals[principal_uid] = {
            "name": names.get(principal_uid, principal_uid),
            "error": None,
            "visible_records": len(visible),
            "content_classes": dict(sorted(classes.items())),
            "missing_content_class": missing,
        }
    scope_mode = (
        "undifferentiated"
        if visible_signatures
        and len(set(visible_signatures)) == 1
        and len(visible_signatures) > 1
        else "per-principal"
    )
    return {
        "derived_live": True,
        "scope_mode": scope_mode,
        # UID keys are the identity. Names are display-only fields beside them.
        "principals": principals,
    }


#: What the text path's rows block is read from, said with it (dev-spec f0151830c105 AC8).
ROWS_POINTING_BASIS = "working lists on this clone, as --as may see them"


def _index_uids() -> Optional[tuple]:
    """Every uid the index's entries table holds, read as assemble_packet reads its
    candidates; None without a readable index, and then every uid the viewer's projection
    omits counts as hidden rather than unindexed."""
    try:
        with sqlite3.connect(f"file:{INDEX_SQLITE}?mode=ro", uri=True) as conn:
            return tuple(row[0] for row in conn.execute("SELECT uid FROM entries"))
    except sqlite3.Error:
        return None


def _rows_pointing_block(task_uid: str, projection, viewer) -> dict:
    """Every working-list row pointing at the anchor (f0151830c105 item 9), through the
    packet's one visible adapter over THIS answer's projection and viewer: the rest of
    the answer is scoped to --as, and an unscoped block would be the only part of it to
    show another agent's rows, record facts and basis tokens."""
    from lib import list_rows, orient_context
    block = list_rows.rows_pointing_at(ROOT, task_uid,
                                       visible=orient_context.visible_adapter(projection, viewer),
                                       indexed=_index_uids())
    return {**block, "basis": ROWS_POINTING_BASIS}


def _rows_pointing_lines(block: dict) -> list:
    lines = ["", f"  WORKING-LIST ROWS POINTING HERE — {block.get('basis') or ROWS_POINTING_BASIS}"]
    outcome = block.get("outcome")
    if outcome == "none":
        lines.append("  none: no unfinished row on a working list you may see points here")
    elif outcome == "unavailable":
        lines.append(f"  unavailable: {block.get('reason')}")
    for row in block.get("rows") or []:
        lines.append(f"  - {row.get('owner')} · list {row.get('list')} · row {row.get('item_id')}:"
                     f" {row.get('item_text') or ''}")
        if row.get("item_why"):
            lines.append(f"      why: {row['item_why']}")
        provenance = row.get("provenance") or {}
        decision = provenance.get("decision") or {}
        lines.append(f"      basis: {row.get('basis_state')}"
                     + (f" · decided: {decision.get('call')} ({decision.get('made_by')})" if decision else ""))
    if block.get("omitted"):
        lines.append(f"  {block['omitted']} more not shown (cap)")
    if block.get("withheld"):
        lines.append(f"  {block['withheld']} row(s) on lists you may not see: withheld")
    if block.get("unindexed"):
        lines.append(f"  {block['unindexed']} row(s) on lists this index has not caught up with: "
                     f"withheld; {block.get('reason')}")
    return lines


def orient(task_uid: str, k: int, principal: str,
           edge: Optional[MeteredEdge] = None,
           draw_budget: Optional[int] = None,
           extra_terms: tuple = (),
           question: Optional[str] = None,
           read_preparation: Optional[ReadPreparation] = None) -> dict:
    projection = vp.ViewerProjection.from_repo_root(ROOT)
    circle_index = SqliteStructuralIndex(INDEX_SQLITE, index_as_of=INDEX_AS_OF)
    rank_index = SqliteRankIndex(INDEX_SQLITE)
    viewer = vp.Viewer(principal_uid=principal)

    # AC1 (4883fa94): the circle's membership budget is DECOUPLED from the
    # display count. Display-k as the draw budget let (seed-distance, UID)
    # membership order decide the contest before the ranker ran — "best first"
    # was only true among the UID-lucky. Draw wide, rank everything, show k.
    draw = max(int(draw_budget), k) if draw_budget else max(8 * k, 256)

    result = distiller.orient_deterministic(
        task_uid, viewer, draw,
        projection=projection, circle_index=circle_index, rank_index=rank_index,
    )
    if not result.ok:
        return {"ok": False, "error": str(result.error)}

    records = _all_records()
    original_access = original_access_for_viewer(ROOT, projection, viewer)
    disclosure_reader = stage_c.StudioBodyReader(ROOT, FILES, records, original_access=original_access)
    declined_sources = set()

    def declined(uid):
        try:
            if disclosure_reader.source_declined(uid):
                declined_sources.add(uid)
        except (OSError, ValueError):
            pass  # ordinary source-resolution failures retain their existing handling
        return uid in declined_sources
    clock = _index_clock(records)
    ranked_items = []
    relation_of: dict = {}          # uid -> the circle's inclusion relation; read only to label a member's offline original (B5)
    for item in getattr(result.value, "items", ()):
        uid = getattr(item, "uid", "?")
        rec = records.get(uid, {})
        ranked = getattr(item, "ranked_member", None)
        circle_member = getattr(item, "circle_member", None)
        relation_of[uid] = getattr(circle_member, "relation", None)
        distance = getattr(circle_member, "distance", None)
        ranked_items.append({
            "uid": uid,
            # Compatibility fallback for older deterministic producers. The
            # current circle admits entries-backed members only and reports
            # unresolved edge targets through reference_observations instead.
            "title": rec.get("title") or f"{uid} — not in the index",
            "type": rec.get("type") or "unindexed",
            "status": rec.get("status") or "",
            "modified": _when(rec),
            "why": _describe(circle_member),
            "score": round(float(getattr(ranked, "score", 0) or 0), 3),
            "distance": distance,
            "stale": bool((rec.get("decay") or {}).get("stale")),
            "catalog_age_days": _catalog_age_days(rec, clock),
            "indexed": bool(rec),
            "where": _named({"uid": uid}, records, original_access=original_access,
                            source_declined=declined(uid))["where"],
            "content_class": _text(rec.get("content_class")).strip()
            or "unclassified",
        })
    # Governed-ranker order, exactly (4883fa94 lock-break, AC1): orchestration
    # must not become a second ranker, so there is NO post-sort here — not by
    # distance, not by recency. What the ranker ordered is what displays; the
    # roster and keyword sections below carry the complete evidence with each
    # node's governed rank disclosed (AC7), which is where a far-ranked live
    # node stays visible.
    items = ranked_items[:k]
    if question is not None and not any(item["uid"] == task_uid for item in items):
        rec = records.get(task_uid) or {}
        named_anchor = _named({"uid": task_uid}, records, original_access=original_access,
                              source_declined=declined(task_uid))
        items = [
            {
                "uid": task_uid,
                "title": named_anchor["title"],
                "type": rec.get("type") or "unindexed",
                "status": rec.get("status") or "",
                "modified": _when(rec),
                "why": "matched the question in the deterministic full-text index",
                "score": 0.0,
                "distance": 0,
                "stale": bool((rec.get("decay") or {}).get("stale")),
                "catalog_age_days": _catalog_age_days(rec, clock),
                "indexed": bool(rec),
                "where": named_anchor["where"],
                "content_class": named_anchor["content_class"],
            },
            *items,
        ][:k]
    # B5: an imported file whose original is not on this machine is marked as such (no mark when it is here). Marks are added
    # to the DISPLAYED items only, after the ranker has ordered them; nothing here reorders anything.
    for it in items:
        rec = records.get(it["uid"]) or {}
        if it['uid'] in declined_sources:
            it['original'] = 'cannot be opened for this viewer'
        elif original_access.withheld(it["uid"], rec):
            it["original"] = "original cannot be shown to this viewer"
        else:
            _with_original_mark(it, rec, member=relation_of.get(it["uid"]) == "member_of-child")
    governed_ranks = {it["uid"]: n for n, it in enumerate(ranked_items, 1)}
    observations = [
        {
            "raw_target": getattr(observation, "raw_target", ""),
            "via": getattr(observation, "via", ""),
            "relation": getattr(observation, "relation", ""),
            "provenance": getattr(observation, "provenance", ""),
            "distance": getattr(observation, "distance", None),
            "classification": getattr(observation, "classification", ""),
        }
        for observation in getattr(result.value, "reference_observations", ())
    ]
    answer = {"ok": True, "task": task_uid,
              "task_title": question or (records.get(task_uid) or {}).get("title") or "(unknown)",
              "question": question,
              "anchor": {
                  "uid": task_uid,
                  "title": (records.get(task_uid) or {}).get("title") or "(unknown)",
                  "method": "entries_fts" if question is not None else "explicit-uid",
              },
              "items": items,
              "rows_pointing_at": _rows_pointing_block(task_uid, projection, viewer),
              "ranked_total": len(ranked_items),
              "k": k,
              "draw_budget": draw,
              # Scoped to --as like `items` (f0151830c105 AC8, ruling 1749): hidden nodes
              # are dropped uncounted. `visibility` below stays unscoped, by design.
              "one_hop": _one_hop_roster(task_uid, governed_ranks,
                                         visible=_viewer_visible(projection, viewer)),
              "keyword_recall": _keyword_hits(task_uid, extra_terms, governed_ranks,
                                              visible=_viewer_visible(projection, viewer)),
              "reference_observations": observations,
              "visibility": visibility_report(
                  records=records, projection=projection
              )}
    # The paid branch, and the only one. Without ``edge`` the answer above is
    # the same deterministic citation + observation answer and no metered edge
    # is constructed, let alone reached — "did this cost money?" is answerable
    # from whether the key below is present at all. Observations are never
    # passed to read_block: Stage C receives ranked members only.
    if edge is not None:
        answer["read"] = read_block(
            task_uid, answer["task_title"], items,
            viewer, result.value, INDEX_AS_OF, edge,
            question=question, preparation=read_preparation,
        )
    return answer


def _usd(nano: int) -> str:
    return f"${nano / 1_000_000_000:.4f}"


#: What each metered call was FOR, in the reader's words rather than the policy
#: route's. "parse-query" and "distill" are the spend policy's names for two
#: model routes; neither of them tells Mike which part of the answer he paid
#: for.
_CALL_PURPOSE = {
    stage_c.C1_TASK_CLASS: "reading the task and writing the brief",
    stage_c.C2_TASK_CLASS: "choosing which sentences answer it",
}


def _spend_lines(spend: dict) -> list:
    """What the read cost, always stated, including when it cost nothing."""

    spent, reserved = spend["spent_nano_usd"], spend["reserved_nano_usd"]
    if not spend["calls"]:
        return ["  Nothing was spent — no model was reached."]
    lines = []
    if spent:
        lines.append(
            f"  This read cost {_usd(spent)}. {_usd(reserved)} was held "
            f"against today's budget to cover it."
        )
    else:
        lines.append(
            f"  Nothing was spent. {_usd(reserved)} was held against today's "
            f"budget and stays held, because the call was made and did not "
            f"come back."
        )
    for call in spend["calls"]:
        purpose = _CALL_PURPOSE.get(call["task"], call["task"] or "a model call")
        lines.append(
            f"    · {purpose} — {call['model']} — {_usd(call['spent_nano_usd'])}"
        )
    return lines


#: Archived entries are ordinary resolvable members in both the ranked list and
#: the read block. Carry the lifecycle note without claiming the union-backed
#: list below lost their metadata.
_ARCHIVED_NOTE = "archived"


def _cite(entry: dict) -> str:
    """One entry's path line, with the archive note when it needs one."""

    return entry["where"] + (f" · {_ARCHIVED_NOTE}" if entry["archived"] else "")


def _dropped_lines(read: dict) -> list:
    """Every survivor that was not read, one line each, by name.

    Driven off the list rather than the count, so a document cannot go missing
    from the roster while the number still looks right — and so the roster
    cannot be skimmed past the way a sentence can.
    """

    dropped = read["dropped"]
    if not dropped:
        return []
    lines = [f"  {len(dropped)} of the {read['considered']} were not read:"]
    for entry in dropped:
        lines.append(f"    · {entry['title']}")
        reason = _DROP_SENTENCE[entry["reason"]]
        lines.append(
            f"      {entry['where']} — {reason}" if entry["where"]
            else f"      {reason}"
        )
    return lines


def _count(n: int) -> str:
    """"1 document" / "3 documents". A tool that says "The 1 documents" is
    reporting a template, and a reader hears the template rather than the
    number."""

    return f"{n} document" if n == 1 else f"{n} documents"


def _crossed(read: dict) -> bool:
    """Did the survivor bodies actually leave this machine?

    C1 sends the task's own words and nothing else; no survivor body crosses
    until C2. So a run that stopped at C1 opened its documents from disk and
    sent none of them, and the difference is the one fact in a refused block
    a reader might act on. Read off the spend calls, because a body crossing
    the edge and a reservation against that route are the same event.
    """

    return any(call["task"] == stage_c.C2_TASK_CLASS
               for call in read["spend"]["calls"])


def _roster_head(read: dict) -> str:
    """What happened to the documents the read opened, in one phrase."""

    documents = _count(len(read["read"]))
    if read["status"] == "read":
        return f"the {documents} this was read from:"
    if _crossed(read):
        return f"the {documents} this had sent when it stopped:"
    return f"the {documents} this had opened, and had not sent, when it stopped:"


def _roster_lines(read: dict) -> list:
    """The documents that were actually opened, named.

    Not the same list as the quotes. A batched read opens every document it
    can afford and the model quotes from whichever ones answer; the rest were
    still read and still paid for, and a reader judging the answer needs to
    know which documents were in front of it. Present on a refused run too,
    where it says what had crossed — or had not — when the run stopped.
    """

    if not read["read"]:
        return []
    head = _roster_head(read)
    lines = [f"  {head[0].upper()}{head[1:]}"]
    for entry in read["read"]:
        lines.append(
            f"    · {entry['title']} [{entry.get('content_class', 'unclassified')}]"
        )
        lines.append(f"      {_cite(entry)}")
    return lines


def _read_lines(read: dict) -> list:
    """Stage C's answer, above the citation list.

    Three shapes, and the difference between them is the whole point. A run
    that read something leads with what it says. A run that could read nothing
    says exactly that, in those words, and never lets the citation list stand
    under a heading that implies an answer — a list of documents under a
    confident heading is indistinguishable from a distilled one. A run that was
    refused names the gate that refused it.
    """

    lines = [""]
    if read["status"] == "read":
        lines.append(f"  WHAT THEY SAY — read from {len(read['read'])} of "
                     f"{_count(read['considered'])}")
        lines.append("")
        lines.extend(
            textwrap.wrap(read["brief"], width=76,
                          initial_indent="  ", subsequent_indent="  ")
        )
        lines.append("")
        for span in read["spans"]:
            lines.extend(
                textwrap.wrap(f"“{span['text']}”", width=74,
                              initial_indent="    ", subsequent_indent="    ")
            )
            lines.append(
                f"        — {span['title']} "
                f"[{span.get('content_class', 'unclassified')}]"
            )
            lines.append(
                f"          {span['where']}, characters "
                f"{span['char_start']}–{span['char_end']}"
            )
            if span["archived"]:
                lines.append(f"          {_ARCHIVED_NOTE}")
            lines.append("")
        if not read["spans"]:
            lines.append("  The brief is above; no sentence in those documents "
                         "survived the guard,")
            lines.append("  so there is nothing here quoted from them.")
            lines.append("")
    elif read["status"] == "nothing-eligible":
        lines.append("  NOTHING HERE WAS READ")
        lines.append("")
        lines.append("  No survivor was eligible to be read. The picture below "
                     "is where to look;")
        lines.append("  it has not been read and it is not an answer.")
        lines.append("")
    else:
        lines.append("  THE READ DID NOT HAPPEN")
        lines.append("")
        lines.extend(
            textwrap.wrap(f"{read['refusal']} — {read['detail']}", width=76,
                          initial_indent="  ", subsequent_indent="  ")
        )
        lines.append("")
        lines.append("  Nothing below has been read. It is where to look, not "
                     "what they say.")
        lines.append("")
    lines.extend(_roster_lines(read))
    if read["read"]:
        lines.append("")
    lines.extend(_dropped_lines(read))
    if read["dropped"]:
        lines.append("")
    if read["task_body_bytes_total"] > read["task_body_bytes"] > 0:
        lines.append(
            f"  The brief was written from the first {read['task_body_bytes']} "
            f"of the task's {read['task_body_bytes_total']} bytes — the brief's"
        )
        lines.append("  route cannot afford the whole of it.")
        lines.append("")
    lines.extend(_spend_lines(read["spend"]))
    lines.append("")
    return lines


def render_librarian_feed(answer: dict, body_budget: int) -> str:
    """Librarian L1 (d317f532 AC1): one feedable artifact — the deterministic
    evidence exactly as rendered, then the bodies of the top-ranked governed
    documents up to ``body_budget`` characters. Content past the budget is
    NAMED, never silently dropped. Deterministic given the index snapshot:
    same inputs, byte-identical artifact."""

    if "packet" in answer:
        from lib.orient_context import ContextPacket, render_packet_feed
        payload = answer["packet"]
        return render_packet_feed(ContextPacket(json.dumps(payload["evidence"]),
                                                json.dumps(payload["observations"])))
    parts = [
        "# LIBRARIAN FEED — orientation evidence + governed bodies\n",
        f"task: {answer['task']} · {answer.get('task_title', '')}\n",
        "contract: you are a session librarian. You never write. You answer\n"
        "only with citations by UID from THIS feed. If the answer is not in\n"
        "your context, say 'not in my context' — never guess. You inherit\n"
        "AGENT-ORIENTATION's boundaries: an index row is a pointer; absence\n"
        "of evidence here is not evidence of absence in the studio.\n",
        "\n## EVIDENCE (deterministic tiers — where to look and why)\n",
        render_text(answer),
        "\n## BODIES — top-ranked governed documents, in ranked order\n",
    ]
    spent = 0
    included, excluded = [], []
    # The task's own body ALWAYS leads — a task is not its own graph
    # neighbour, so ranking alone omits the one document every question
    # is about. Found by the librarian's first honest "not in my context"
    # (2026-08-15, first live exchange).
    task_uid = str(answer.get("task", ""))
    task_path = FILES / f"{task_uid}.md"
    if task_path.is_file():
        body = task_path.read_text(encoding="utf-8", errors="replace")
        if len(body) <= body_budget:
            spent += len(body)
            included.append(task_uid)
            parts.append(
                f"\n### {task_uid} · vault/files/{task_uid}.md · THE TASK "
                f"ITSELF — read first\n\n{body}\n"
            )
        else:
            excluded.append((task_uid, "task body alone exceeds the budget"))
    for item in answer.get("items", ()):
        uid = item.get("uid", "")
        path = FILES / f"{uid}.md"
        if not path.is_file():
            excluded.append((uid, "no governed body under vault/files"))
            continue
        body = path.read_text(encoding="utf-8", errors="replace")
        if spent + len(body) > body_budget:
            excluded.append((uid, f"body budget ({body_budget} chars) reached"))
            continue
        spent += len(body)
        included.append(uid)
        parts.append(
            f"\n### {uid} · vault/files/{uid}.md · {item.get('type','?')}"
            f" · {item.get('status','?')}\n\n{body}\n"
        )
    parts.append(
        f"\n## FEED LEDGER — honest accounting\n"
        f"bodies included: {len(included)} ({', '.join(included) or 'none'})\n"
        f"body characters: {spent} of budget {body_budget}\n"
    )
    if excluded:
        parts.append("excluded, by name — ask your executive to feed these "
                     "separately if needed:\n")
        for uid, why in excluded:
            parts.append(f"  - {uid}: {why}\n")
    else:
        parts.append("excluded: none\n")
    parts.append("\nThe evidence section's one-hop roster is COMPLETE for this viewer; the "
                 "bodies above are a budgeted selection. Cite accordingly.\n")
    return "".join(parts)


def render_text(answer: dict) -> str:
    if not answer["ok"]:
        return f"orient could not answer: {answer['error']}"
    lines = [
        "",
        f"  WHERE THIS STANDS — {answer['task_title']}",
        f"  {answer['task']}",
    ]
    # AC1 + AC8 (4883fa94): both budgets and the tiers that ran, stated up top,
    # and the claim's scope stated with them — this is orientation evidence,
    # never an answer to the caller's substantive task.
    tier = ("deterministic tiers + read tier below"
            if "read" in answer else "deterministic tiers only — 0 model calls")
    if answer.get("draw_budget"):
        lines.append(
            f"  drew up to {answer['draw_budget']} candidates, ranked "
            f"{answer.get('ranked_total', len(answer['items']))}, showing top "
            f"{len(answer['items'])} — {tier}"
        )
        lines.append(
            "  orientation evidence only — selecting evidence does not answer"
            " the caller's task"
        )
    if answer.get("read_preflight_refusal"):
        lines.extend([
            "",
            "  THE READ DID NOT HAPPEN — " + answer["read_preflight_refusal"],
        ])
    if "read" in answer:
        lines.extend(_read_lines(answer["read"]))
    lines.extend([
        "",
        f"  {len(answer['items'])} documents make up the picture, best first.",
        "",
    ])
    for n, it in enumerate(answer["items"], 1):
        flag = "  ⚠ flagged stale" if it["stale"] else ""
        when = f"  ·  {it['modified']}" if it.get("modified") else ""
        lines.append(f"  {n:2}. {it['title']}")
        lines.append(f"      {it['type']}{'  ·  ' + it['status'] if it['status'] else ''}{when}  ·  {it['why']}{flag}")
        lines.append(f"      vault/files/{it['uid']}.md")
        if it.get("original"):                          # B5: only an imported file whose original is not on this machine
            lines.append(f"      original {it['original']}")
            if it.get("membership"):
                lines.append(f"      {it['membership']}")
        lines.append("")
    one_hop = answer.get("one_hop") or {}
    if one_hop.get("nodes"):
        lines.append(
            f"  ONE HOP FROM THIS — all {one_hop['total']} nodes, complete for this viewer and"
        )
        lines.append("  newest first, with governed rank disclosed when drawn.")
        lines.append("  The ranked picture above is a selection; this is the whole neighbourhood"
                     " this viewer may see.")
        lines.append("")
        for row in one_hop["nodes"]:
            arch = "  [archived]" if row["archived"] else ""
            when = row["modified"] or "undated"
            rank = row.get("governed_rank")
            ranked = (f" · governed rank {rank}" if rank
                      else " · unranked (outside the draw)")
            age = row.get("catalog_age_days")
            catalog = (f" · rendered catalog, {age} days behind the newest index row"
                       if age is not None else "")
            offline = f" · original {row['original']}" if row.get("original") else ""     # B5
            lines.append(
                f"  - {row['uid']}  {row['relation']:7}  {row['type']}"
                f" · {row['status'] or '?'} · {when}{ranked}{catalog}{offline}{arch}"
            )
            lines.append(f"      {row['title']}")
        lines.append("")
    if answer.get("rows_pointing_at"):
        lines.extend(_rows_pointing_lines(answer["rows_pointing_at"]))
        lines.append("")
    recall = answer.get("keyword_recall") or {}
    if recall.get("terms"):
        shown = recall["hits"][:_KEYWORD_TEXT_CAP]
        lines.append(
            f"  KEYWORD HITS — deterministic, unranked. {recall['total']} rows"
        )
        lines.append(
            f"  match the task's own words; showing {len(shown)}."
        )
        lines.append(f"  terms: {', '.join(recall['terms'])}")
        lines.append("")
        for hit in shown:
            arch = "  [archived]" if hit["archived"] else ""
            when = hit["modified"] or "undated"
            rank = hit.get("governed_rank")
            ranked = f" · governed rank {rank}" if rank else ""
            lines.append(
                f"  - {hit['uid']}  {hit['type']} · {hit['status'] or '?'}"
                f" · {when}{ranked}{arch}  ({', '.join(hit['terms_matched'])})"
            )
            lines.append(f"      {hit['title']}")
        if recall["total"] > len(shown):
            lines.append(
                f"  … and {recall['total'] - len(shown)} more not shown —"
                " tighten with --terms."
            )
        lines.append("")
    observations = answer.get("reference_observations", ())
    if observations:
        lines.append("  REFERENCE OBSERVATIONS — not indexed or ranked")
        lines.append("")
        for observation in observations:
            distance = observation.get("distance")
            hops = "" if distance is None else (
                "1 hop" if distance == 1 else f"{distance} hops"
            )
            details = " · ".join(
                value
                for value in (
                    observation.get("classification") or "unresolved-reference",
                    observation.get("provenance") or "",
                    hops,
                )
                if value
            )
            lines.append(f"  - {observation.get('raw_target', '')}")
            lines.append(f"      {details}")
        lines.append("")
    if "read" not in answer:
        lines.append("  This says where to look and why. It does not say what they say —")
        lines.append("  that is Stage C, and it runs on --read. Checkpoint 5e6652ac.")
    elif answer["read"]["status"] == "read":
        lines.append("  Every sentence in quotation marks above is the source's own bytes,")
        lines.append("  cut from the file by the guard — never the model's words. It chose")
        lines.append("  which sentences; the files said them. Checkpoint 5e6652ac.")
    else:
        lines.append("  Nothing above was read. This is where to look and why, which is not")
        lines.append("  the same thing as an answer. Checkpoint 5e6652ac.")
    lines.append("")
    suggestion = answer.get('read_suggestion') or {}
    if suggestion.get('status') == 'suggested':
        lines[3:3] = ['', '  Optional model-assisted reading', '  '+suggestion['message'],
                      '  Preview: '+suggestion['action']['cli_command'], '']
    return "\n".join(lines)


def _board_read(read: dict) -> str:
    """The same read, in the same three shapes, for the board.

    Renders from the same block the text renderer consumes, so the two surfaces
    cannot come to different conclusions about what was read or what was left
    out. New content is escaped; the citation rows below are left exactly as
    they were, because changing how an existing row is emitted would change the
    free path's output.
    """

    def esc(value) -> str:
        return html.escape(str(value), quote=False)

    # The read's own styles travel with the read, so a board rendered without
    # it is byte-for-byte the board that shipped.
    parts = ["""<style>
 .read{margin-bottom:38px}
 .read .eyebrow.warn{color:var(--fg2)}
 .brief{font-size:17px;color:var(--fg);margin:14px 0 22px}
 blockquote{border-left:2px solid var(--ember);padding:2px 0 2px 16px;margin:0 0 18px;
  font-size:16px;color:var(--fg)}
 blockquote cite{display:block;font-family:var(--mono);font-size:11.5px;
  color:var(--fg3);font-style:normal;margin-top:8px}
 blockquote cite a{color:var(--fg3)}
 .drop-head{font-family:var(--mono);font-size:11.5px;color:var(--fg3);
  margin:22px 0 8px;text-transform:uppercase;letter-spacing:.08em}
 ul.drops{list-style:none}
 ul.drops li{border-top:1px solid var(--line);padding:10px 0 10px 0}
 ul.drops li:before{content:none}
 ul.drops b{font-size:14px;color:var(--fg2);font-weight:500}
 .spend{font-family:var(--mono);font-size:11.5px;color:var(--fg3);margin-top:20px}
</style>
<section class="read">"""]
    if read["status"] == "read":
        parts.append(
            f'<div class="eyebrow">◑ &nbsp;what they say — read from '
            f'{len(read["read"])} of {_count(read["considered"])}</div>'
        )
        parts.append(f'<p class="brief">{esc(read["brief"])}</p>')
        for span in read["spans"]:
            parts.append(
                f'<blockquote>{esc(span["text"])}'
                f'<cite>{esc(span["title"])} &nbsp;·&nbsp; '
                f'<a href="../../{esc(span["where"])}">'
                f'{esc(span["where"])}</a> &nbsp;·&nbsp; '
                f'characters {span["char_start"]}–{span["char_end"]}'
                + (f' &nbsp;·&nbsp; {esc(_ARCHIVED_NOTE)}' if span["archived"] else "")
                + "</cite></blockquote>"
            )
        if not read["spans"]:
            parts.append(
                '<p class="brief">No sentence in those documents survived the '
                "guard, so nothing here is quoted from them.</p>"
            )
    elif read["status"] == "nothing-eligible":
        parts.append('<div class="eyebrow warn">◒ &nbsp;nothing here was read</div>')
        parts.append(
            '<p class="brief">No survivor was eligible to be read. What follows '
            "is where to look. It has not been read and it is not an answer.</p>"
        )
    else:
        parts.append('<div class="eyebrow warn">◒ &nbsp;the read did not happen</div>')
        parts.append(
            f'<p class="brief">{esc(read["refusal"])} — {esc(read["detail"])}. '
            "Nothing below has been read.</p>"
        )
    if read["read"]:
        parts.append(
            f'<p class="drop-head">{esc(_roster_head(read))}</p>'
            '<ul class="drops">'
        )
        for entry in read["read"]:
            parts.append(
                f'<li><b>{esc(entry["title"])}</b>'
                f'<span class="m">{esc(_cite(entry))}</span></li>'
            )
        parts.append("</ul>")
    if read["dropped"]:
        parts.append(
            f'<p class="drop-head">{len(read["dropped"])} of the '
            f'{read["considered"]} were not read:</p><ul class="drops">'
        )
        for entry in read["dropped"]:
            reason = esc(_DROP_SENTENCE[entry["reason"]])
            parts.append(
                f'<li><b>{esc(entry["title"])}</b><span class="m">'
                + (f'{esc(entry["where"])} — {reason}' if entry["where"]
                   else reason)
                + "</span></li>"
            )
        parts.append("</ul>")
    spend = read["spend"]
    parts.append(
        f'<p class="spend">{esc(" ".join(line.strip() for line in _spend_lines(spend)))}</p>'
    )
    parts.append("</section>\n")
    return "\n".join(parts)


def render_board(answer: dict) -> str:
    rows = "\n".join(
        f'<li><a href="{html.escape(str(it.get("where") or "../../vault/files/" + str(it["uid"]) + ".md"), quote=True)}">'
        f'<b>{html.escape(str(it["title"]))}</b></a>'
        f'<span class="m">{html.escape(str(it["type"]))}'
        f'{html.escape(" · " + str(it["status"])) if it["status"] else ""}'
        f' · {html.escape(str(it["why"]))}'
        f'{" · flagged stale" if it["stale"] else ""}</span></li>'
        for it in answer["items"]
    )
    observation_rows = "\n".join(
        "<li>"
        f'<b><code>{html.escape(str(observation.get("raw_target", "")))}</code></b>'
        f'<span class="m">{html.escape(str(observation.get("classification") or "unresolved-reference"))}'
        f' · {html.escape(str(observation.get("provenance") or ""))}'
        f' · {html.escape(str(observation.get("distance")))} hop'
        f'{"s" if observation.get("distance") != 1 else ""}</span>'
        "</li>"
        for observation in answer.get("reference_observations", ())
    )
    observations_section = ""
    if observation_rows:
        observations_section = f"""
<section class="observations">
<h2>Reference observations</h2>
<p>Visible references that are not indexed documents. They were not ranked.</p>
<ul>
{observation_rows}
</ul>
</section>"""
    task_title = html.escape(str(answer["task_title"]))
    task_uid = html.escape(str(answer["task"]))
    read = _board_read(answer["read"]) if "read" in answer else ""
    if "read" not in answer:
        footer = (
            "This says where to look and why, drawn from the studio's own graph.<br>\n"
            "It does not say what these documents say — that is Stage C, and it runs on --read.<br>\n"
            "Checkpoint 5e6652ac · no model was called · nothing was spent"
        )
    elif answer["read"]["status"] == "read":
        footer = (
            "Every quotation above is the source's own bytes, cut from the file by the guard.<br>\n"
            "The model chose which sentences; the files said them.<br>\n"
            "Checkpoint 5e6652ac · "
            + html.escape(_usd(answer["read"]["spend"]["spent_nano_usd"]), quote=False)
            + " spent"
        )
    else:
        footer = (
            "Nothing above was read. This is where to look and why, which is not an answer.<br>\n"
            "Checkpoint 5e6652ac · "
            + html.escape(_usd(answer["read"]["spend"]["spent_nano_usd"]), quote=False)
            + " spent"
        )
    if "packet" in answer:
        evidence = answer["packet"]["evidence"]
        read += "<section><h2>Captured source context</h2>" + "".join(
            '<h3><a href="' + html.escape(block["locator"], quote=True) + '">'
            + html.escape(block["uid"]) + '</a></h3><p>'
            + html.escape(block["source_kind"] + " · " + block["revision_sha256"])
            + '</p>'
            + ('<p>Chunk: ' + html.escape(block['chunk_id']) + '</p>' if block.get('chunk_id') else '')
            + '<p>Preceding context: ' + html.escape((block.get('context_window') or {}).get('preceding', '')) + '</p>'
            + '<pre style="white-space:pre-wrap">' + html.escape(block["text"]) + '</pre>'
            + '<p>Following context: ' + html.escape((block.get('context_window') or {}).get('following', '')) + '</p>'
            for block in evidence["blocks"]) + "</section>"
        footer = (f"Complete available-index recall: {evidence['recall']['complete']}; "
                  f"{evidence['recall']['total']} candidates. Source completeness/freshness unknown.<br>"
                  f"Pruning: {html.escape(evidence['pruning']['status'])} for selected bodies; "
                  f"{evidence['pruning'].get('unexamined_count', 'unknown')} inventory entries unexamined; "
                  f"body_rot_screened={evidence['pruning']['body_rot_screened']}.<br>"
                  + ("Model read status: " + html.escape(answer['read']['status'])
                     + ". See the read result and spend above."
                     if 'read' in answer else "No model was called."))
    suggestion = answer.get('read_suggestion') or {}
    if suggestion.get('status') == 'suggested':
        read = ('<section data-orient-read-suggestion><h2>Optional model-assisted reading</h2><p>'
                + html.escape(suggestion['message']) + '</p><pre>'
                + html.escape(suggestion['action']['cli_command']) + '</pre></section>') + read
    return f"""<!doctype html>
<html lang="en" data-theme="dark"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Where this stands — {task_title}</title>
<style>
 :root{{--bg:#0A0D12;--surf:#161A21;--fg:#EDEFF2;--fg2:#B7BCC4;--fg3:#8C95A1;
  --line:#3A414C;--ember:#FF5E1A;
  --sans:"Inter Tight",system-ui,sans-serif;--mono:"JetBrains Mono",ui-monospace,Menlo,monospace;
  --disp:"Space Grotesk","Inter Tight",system-ui,sans-serif}}
 *{{box-sizing:border-box;margin:0;padding:0}}
 body{{background:var(--bg);color:var(--fg);font-family:var(--sans);line-height:1.55;
  max-width:860px;margin:0 auto;padding:52px 26px 96px}}
 .eyebrow{{font-family:var(--mono);font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:var(--ember)}}
 h1{{font-family:var(--disp);font-size:clamp(28px,4.4vw,42px);font-weight:700;letter-spacing:-.03em;
  line-height:1.08;margin:14px 0 8px}}
 .sub{{font-family:var(--mono);font-size:12px;color:var(--fg3);margin-bottom:34px}}
 ol{{list-style:none;counter-reset:i}}
 li{{counter-increment:i;border-top:1px solid var(--line);padding:16px 0 16px 44px;position:relative}}
 li:before{{content:counter(i);position:absolute;left:0;top:16px;font-family:var(--mono);
  font-size:12px;color:var(--fg3)}}
 li a{{color:var(--fg);text-decoration:none;font-size:17px;border-bottom:1px solid transparent}}
 li a:hover{{border-bottom-color:var(--ember)}}
 .m{{display:block;font-family:var(--mono);font-size:11.5px;color:var(--fg3);margin-top:6px}}
 section.observations{{margin-top:38px}}
 section.observations h2{{font-family:var(--disp);font-size:20px;margin-bottom:6px}}
 section.observations p{{color:var(--fg2);font-size:14px;margin-bottom:12px}}
 section.observations code{{font-family:var(--mono);font-size:13px}}
 footer{{margin-top:44px;padding-top:18px;border-top:1px solid var(--line);
  font-family:var(--mono);font-size:11.5px;color:var(--fg3);line-height:1.8}}
</style></head><body>
<div class="eyebrow">◐ &nbsp;orient</div>
<h1>Where this stands</h1>
<div class="sub">{task_title} &nbsp;·&nbsp; {task_uid} &nbsp;·&nbsp; {len(answer['items'])} documents, best first</div>
{read}<ol>
{rows}
</ol>
{observations_section}
<footer>
{footer}
</footer>
</body></html>"""


def _preview_lines(preview: Mapping[str, Any]) -> list[str]:
    """Human-readable provider disclosure, rendered before any provider call."""

    lines = [
        "  PROVIDER READ PREVIEW",
        f"  {preview.get('count', 0)} document(s) · "
        f"{preview.get('token_estimate', 0):,} estimated tokens · "
        f"{_usd(int(preview.get('worst_case_nano_usd', 0)))} worst-case",
    ]
    if preview.get('response_format'):
        lines.append('  Response format: constrained JSON with the fixed source-span schema.')
    for document in preview.get("documents", ()):
        lines.append(
            f"    · {document['title']} [{document.get('content_class', 'unclassified')}]"
        )
        lines.append(f"      {document['where']}")
    if not preview.get("admitted"):
        lines.append("  The shared admission result refuses this request.")
        if preview.get('refusal'):
            lines.append(f"  {preview['refusal']}: {preview.get('detail','')}")
    return lines


def _approval_from_tty(preview: Mapping[str, Any]) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        answer = input("  Proceed with this provider read? Type YES [default NO]: ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip() == "YES"


def current_question_anchor(root, question, principal, *, as_result=False):
    """Legacy resolver over the current visible UID set, before FTS counts/rank."""
    from lib import orient_context as oc
    projection = vp.ViewerProjection.from_repo_root(root)
    viewer = vp.Viewer(principal_uid=principal)
    try:
        with sqlite3.connect(f"file:{Path(root)/'vault/00-index.sqlite'}?mode=ro", uri=True) as conn:
            candidates = tuple(row[0] for row in conn.execute("SELECT uid FROM entries"))
            visible = projection.filter_visible_uids(candidates, viewer)
            if not visible.ok:
                raise AnchorResolutionError('current question authority unavailable')
            records = oc._records(conn, frozenset(visible.value))
    except sqlite3.Error as exc:
        raise AnchorResolutionError('current question index unavailable') from exc
    access = original_access_for_viewer(root, projection, viewer)
    admitted = {uid for uid in visible.value if not access.withheld(uid, records.get(uid) or {})}
    resolved = resolve_question_anchor(question, index_path=Path(root)/'vault/00-index.sqlite',
        studio_root=root, files_root=Path(root)/'vault/files', records=records,
        visible_uids=admitted, original_access=access)
    if resolved['uid'] not in admitted:
        raise AnchorResolutionError('current question has no visible anchor')
    return resolved if as_result else resolved['uid']


def model_read_suggestion(args, principal, *, packet=None, answer=None):
    """A discoverability hint only: never price, reserve, contact or invoke a model."""
    import shlex
    result = {'status':'not_offered', 'reason':'no-readable-governed-selection',
              'governed_source_count':0, 'pricing':'not_requested', 'action':None}
    if args.boot or not (args.task or args.question):
        result['reason'] = 'task-or-question-required'
        return result
    readable = set()
    if packet is not None:
        ev = packet.evidence
        if ev['anchor'].get('status') != 'resolved' or not ev['anchor'].get('uid'):
            result['reason'] = 'visible-governed-anchor-required'
            return result
        selected = set(ev['selected_uids'])
        captured = {row['uid'] for row in ev['body_states'] if row['status']=='captured'}
        readable = {block['uid'] for block in ev['blocks']
            if block.get('delivery_tier')=='governed' and block.get('uid') in selected & captured
            and isinstance(block.get('text'),str) and block['text'].strip()}
    elif answer and answer.get('ok'):
        # Legacy CLI keeps its existing answer/ranking. Reuse the source reader
        # only for visible selected bodies; failure to read never fails retrieval.
        try:
            projection = vp.ViewerProjection.from_repo_root(ROOT)
            viewer = vp.Viewer(principal_uid=principal)
            selected = [row['uid'] for row in answer.get('items', [])]
            visible = projection.filter_visible_uids(selected, viewer)
            reader = stage_c.StudioBodyReader(ROOT, FILES, _all_records(),
                original_access=original_access_for_viewer(ROOT, projection, viewer))
            for uid in visible.value if visible.ok else ():
                try:
                    if reader.source(uid).body.strip(): readable.add(uid)
                except (OSError, ValueError): pass
        except (OSError, ValueError, sqlite3.Error): pass
    if not readable:
        return result
    command = ['python3', str(Path(__file__).resolve()), '--as', args.as_agent, '--read']
    if packet is not None:
        command += ['--root', str(ROOT), '--packet']
    else:
        command += ['--json']
    command += ['--task', args.task] if args.task else ['--question', args.question]
    command += ['--k', str(args.k), '--body-budget', str(args.body_budget)]
    if args.terms: command += ['--terms', args.terms]
    if packet is not None:
        for uid in args.include_uid: command += ['--include-uid', uid]
        for uid in args.exclude_uid: command += ['--exclude-uid', uid]
        if args.history: command += ['--history']
        if args.ranking_time: command += ['--ranking-time', args.ranking_time]
        if args.reach_source: command += ['--reach-source', args.reach_source, '--reach-corpus', args.reach_corpus]
    elif args.draw_budget is not None:
        command += ['--draw-budget', str(args.draw_budget)]
    result.update(status='suggested', reason='readable-governed-context', governed_source_count=len(readable),
        message=f'Model-assisted reading may help select relevant passages from these {len(readable)} readable source(s). Preview availability, exact documents and estimated cost first; a model runs only after you approve.',
        action={'kind':'preview', 'requires_approval':True, 'cli_command':shlex.join(command)})
    return result


def prepare_packet_read(packet, *, response_format=None):
    """Price only the packet's captured/pruning-approved governed body set."""
    from lib import orient_context as oc
    context = oc.current_read_context(packet)
    ev = packet.evidence
    task_uid = ev['anchor']['uid']
    if not task_uid or ev['anchor']['status'] != 'resolved':
        raise ValueError('packet read requires a real visible governed anchor')
    captured = {row['uid'] for row in ev['body_states'] if row['status'] == 'captured'}
    if not ev.get('query') and task_uid not in captured:
        raise ValueError('task brief body was not captured in this packet; include its context before read')
    selected = [row for row in ev['inventory'] if row['uid'] in ev['selected_uids'] and row['uid'] in captured]
    prepared = prepare_read(task_uid, (context.records.get(task_uid) or {}).get('title') or task_uid,
        selected, question=ev.get('query'), records=context.records, reader=context.reader,response_format=response_format)
    # The existing quote already binds exact model request bytes and ceilings.
    # Add only this selected set's source/pruning/scope semantics, never activity,
    # the unselected index inventory or transient invocation observations.
    relevant = set(prepared.uids) | ({task_uid} if not ev.get('query') else set())
    claim = {'version':'orient-packet-read/1', 'provider_quote':prepared.preview.get('quote_token'),
        'task_uid':task_uid, 'query':ev.get('query'), 'viewer':ev['viewer'],
        'scope':ev['scope'], 'k':ev['k'], 'body_budget':ev['body_budget'],
        'sources':[{ 'uid':uid, 'revision_sha256':context.captures[uid].revision_sha256,
                    'pruning':next((d for d in ev['pruning']['decisions'] if d['uid']==uid), None)}
                   for uid in sorted(relevant)]}
    if prepared.preview.get('quote_token'):
        prepared.preview['quote_token'] = hashlib.sha256(json.dumps(claim,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    prepared.preview['packet_scope'] = {'include_uids':ev['scope']['include_uids'],
        'exclude_uids':ev['scope']['exclude_uids'], 'history':ev['scope']['history']}
    external = ev.get('external_blocks', []) + [b for b in ev.get('blocks', []) if b.get('delivery_tier') != 'governed']
    prepared.preview['external_excluded'] = {'count':len(external),
        'reason':'External reach grants permit local reading only; these blocks are not included in the provider read.'}
    prepared.preview['source_revalidation'] = 'required-at-approval'
    return prepared, selected, context


class _ReadArtifactLog:
    """Explicit private operational JSONL, containing native ReplayArtifact values."""
    def __init__(self, requested, packet):
        from lib.orient_session import _cache_path
        self.path = _cache_path(ROOT, requested)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os,'O_NOFOLLOW',0), 0o600)
        self.handle = os.fdopen(fd,'w',encoding='utf-8')
        self.failed = False
        self.responses = 0
        ev = packet.evidence
        try:
            self._write({'schema':'orient-stage-c-artifacts/1', 'kind':'source-context',
                'request_id':json.loads(packet.observations_json)['request_id'],
                'task':ev['anchor'], 'query':ev.get('query'), 'viewer':ev['viewer'],
                'scope':ev['scope'], 'snapshot':ev['snapshot'], 'selected_uids':ev['selected_uids'],
                'pruning':ev['pruning'], 'external_source_count':len(ev.get('external_blocks',[]))})
        except Exception:
            self.handle.close()
            raise

    def _write(self, row):
        try:
            self.handle.write(json.dumps(row,sort_keys=True,ensure_ascii=False,allow_nan=False)+'\n')
            self.handle.flush();os.fsync(self.handle.fileno())
        except Exception:
            self.failed = True
            raise

    def observe(self, value):
        from dataclasses import asdict
        value = dict(value)
        try:
            if value.get('kind') == 'model-response':
                text = value.pop('text')
                if not isinstance(value.get('response_model'),str):
                    value['response_model'] = {'invalid_type':type(value.get('response_model')).__name__}
                # Invalid usage still belongs to the original response evidence;
                # retain its scalar representation without changing edge validation.
                if isinstance(value.get('usage'),dict):
                    for key, item in list(value['usage'].items()):
                        numeric = key not in ('service_tier','inference_geo')
                        if (numeric and type(item) not in (int,float,bool)) or (not numeric and not isinstance(item,str)):
                            value['usage'][key] = {'invalid_type':type(item).__name__}
                            continue
                        try: json.dumps(item,allow_nan=False)
                        except (TypeError,ValueError):
                            value['usage'][key] = {'invalid_type':type(item).__name__,
                                'value':str(item) if isinstance(item,(float,int,bool)) else None}
                if isinstance(text,str):
                    artifact = stage_c.ReplayArtifact(
                        kind='c1_response' if value['task']==stage_c.C1_TASK_CLASS else 'c2_response',
                        text=text, sha256=hashlib.sha256(text.encode('utf-8')).hexdigest())
                    value['artifact'] = asdict(artifact)
                else:
                    value['artifact'] = {'status':'no-text-response','observed_type':type(text).__name__}
                self._write(value)
                self.responses += 1
            else:
                self._write(value)
        except Exception:
            self.failed = True
            raise

    def finish(self, result):
        read = result.get('read') or {}
        try:
            self._write({'kind':'outcome', 'status':read.get('status','not-executed'),
                'refusal':read.get('refusal') or result.get('read_preflight_refusal'),
                'detail':read.get('detail'), 'spend':read.get('spend'), 'responses':self.responses})
        except Exception:
            pass
        finally:
            try: self.handle.close()
            except OSError: self.failed = True
        digest = None
        try: digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        except OSError: self.failed = True
        return {'status':'failed' if self.failed else 'recorded', 'path':str(self.path),
                'sha256':digest, 'responses':self.responses}


def current_packet_paid_read(packet, args):
    """Same approval/quote/gateway/metered edge, over the one captured packet."""
    from lib import orient_context as oc, orient_usage
    result = {}
    artifacts = None
    try:
        if getattr(args,'read_artifacts',None) and args.yes:
            artifacts = _ReadArtifactLog(args.read_artifacts, packet)
        from lib import llm
        prepared, items, context = prepare_packet_read(packet,
            response_format=llm.STAGE_C_JSON_FORMAT if getattr(args,'structured_read',False) else None)
        preview = prepared.preview
        result.update(read_preview=preview, approval_required=bool(preview.get('approval_required')))
        if artifacts is not None:
            artifacts._write({'kind':'preview', 'preview':preview})
        preview_text = '\n'.join(_preview_lines(preview))
        if args.yes:
            print(preview_text, file=sys.stderr)
        quote_matches = not args.yes or (isinstance(args.quote_token,str) and isinstance(preview.get('quote_token'),str)
            and secrets.compare_digest(args.quote_token,preview['quote_token']))
        if not quote_matches:
            result['read_preflight_refusal'] = 'The provider preview is missing, stale, or tampered; request and approve a fresh quote. No model was called or spend reserved.'
            return result
        approved = args.yes and quote_matches
        # Packet/JSON is the machine path: no implicit terminal prompt or read.
        if not args.packet and not args.json and not args.yes and preview.get('admitted'):
            print(preview_text)
            approved = bool(preview.get('approval_required')) and _approval_from_tty(preview)
        if approved and preview.get('admitted'):
            oc.validate_read_context(packet)
            import socket
            try:
                socket.create_connection(('127.0.0.1',8080),timeout=1.0).close()
            except OSError:
                result['read_preflight_refusal'] = 'The local metering gateway is unavailable; no model was called or spend reserved.'
                return result
            # Do not rerank or reopen bodies after approval. The existing Stage C
            # guard receives the same reader/bytes and original circle/viewer.
            oc.validate_read_context(packet)
            if artifacts is not None:
                artifacts._write({'kind':'source-window-inputs', 'policy':stage_c.SOURCE_WINDOW_POLICY,
                    'source_copy_policy':stage_c.SOURCE_COPY_POLICY,
                    'sources':[{**stage_c.source_window_payload(uid, prepared.bodies[uid], prepared.source_windows[uid]),
                        **stage_c.source_copy_payload(uid, prepared.bodies[uid], prepared.source_windows[uid]),
                        'model_payload':stage_c.model_copy_payload(uid, prepared.bodies[uid], prepared.source_windows[uid]),
                        'source_section_intent':stage_c.source_window_sections(prepared.source_windows[uid]),
                        'source_revision_sha256':prepared.reader.source(uid).revision_sha256,
                        'domain':'raw-post-frontmatter' if prepared.reader.source(uid).source_kind == 'governed-body' else 'extracted-text',
                        'unit':'unicode-codepoint'} for uid in prepared.uids]})
            ev = packet.evidence
            result['read'] = read_block(ev['anchor']['uid'], (context.records.get(ev['anchor']['uid']) or {}).get('title') or '',
                items, context.viewer, context.deterministic, ev['snapshot']['identity'],
                MeteredEdge(studio_root=ROOT, **({'response_observer':artifacts.observe} if artifacts else {})),
                question=ev.get('query'), preparation=prepared)
            result['approval_required'] = False
            orient_usage.record_observation(ROOT, principal=context.viewer.principal_uid, caller=args.caller,
                event='tier-executed', request_id=json.loads(packet.observations_json)['request_id'],
                task_uid=ev['anchor']['uid'], details={'tier':'stage-c','status':result['read']['status'],
                    'spend':result['read']['spend']})
    except (ValueError, OSError, sqlite3.Error) as error:
        result['read_preflight_refusal'] = str(error)
        result.setdefault('approval_required',False)
    finally:
        if artifacts is not None:
            result['read_artifacts'] = artifacts.finish(result)
    return result


def _current_packet_output(args, principal, extra_terms):
    """Current deterministic consumer path; all requested outputs share one capture."""
    from lib.orient_context import assemble_packet, compatibility_answer, render_packet_feed, ContextPacket, _canonical
    from lib import orient_usage
    request_id = None
    try:
        if principal == args.as_agent:
            from lib.orient_boot_current import principal_for
            try:
                principal = principal_for(ROOT, args.as_agent)
            except ValueError:
                pass  # An explicit principal UID is also a supported viewer.
        if (args.reach_source or args.reach_corpus) and (args.boot or args.session_action or args.feedback_json is not None or args.feedback_file is not None):
            raise ValueError('reach selection is supported on explicit task/question packets only')
        if args.feedback_json is not None or args.feedback_file is not None:
            raw = args.feedback_json if args.feedback_json is not None else (
                sys.stdin.read() if args.feedback_file == '-' else Path(args.feedback_file).read_text())
            feedback = json.loads(raw)
            if not isinstance(feedback, dict) or set(feedback) != {'request_id', 'used_chunk_uids', 'unused_chunk_uids'}:
                raise ValueError('feedback requires exactly request_id, used_chunk_uids and unused_chunk_uids')
            result = orient_usage.submit_feedback(ROOT, principal=principal, **feedback)
            print(json.dumps(result, indent=1))
            return 1 if result['status'] == 'unavailable' else 0
        # Bind a single request timestamp here, not inside the deterministic ranker.
        # A replay-supplied date is retained verbatim as an explicit input.
        from datetime import datetime, timezone
        ranking_time = args.ranking_time if args.ranking_time is not None else datetime.now(timezone.utc).isoformat()
        ranking_time_source = 'caller-supplied' if args.ranking_time is not None else 'request-start'
        task_uid = args.task
        if args.question and not task_uid:
            try:
                task_uid = current_question_anchor(ROOT, args.question, principal)
            except AnchorResolutionError:
                pass  # Retrieval remains useful; feedback will name its missing anchor.
        admitted_task = None
        if task_uid:
            visible_task = vp.ViewerProjection.from_repo_root(ROOT).filter_visible_uids((task_uid,), vp.Viewer(principal_uid=principal))
            if visible_task.ok and task_uid in visible_task.value:
                admitted_task = task_uid
        invocation = orient_usage.record_observation(ROOT, principal=principal, caller=args.caller,
            event='invoked', task_uid=admitted_task, details={'action':args.session_action or ('boot' if args.boot else 'packet'),
                'ranking_reference_time':ranking_time,'ranking_reference_time_source':ranking_time_source})
        request_id = invocation['request_id']
        packet = None
        no_packet = args.session_action in ('cache-lookup', 'cache-invalidate', 'cache-close', 'librarian-ask', 'librarian-close')
        if args.boot:
            from lib.orient_boot_current import orient_current_boot, record_boot_delivery
            packet = orient_current_boot(ROOT, agent=args.as_agent, generation=args.generation,
                k=args.k, body_budget=args.body_budget, ranking_time=ranking_time)
        elif not no_packet:
            if not (args.task or args.question):
                raise ValueError('this session action requires --task, --question or --boot')
            packet = assemble_packet(ROOT, task_uid=task_uid, question=args.question,
                principal=principal, terms=extra_terms, include_uids=args.include_uid,
                exclude_uids=args.exclude_uid, history=args.history, k=args.k,
                body_budget=args.body_budget, ranking_time=ranking_time,
                reach_source=args.reach_source, reach_corpus=args.reach_corpus, capture_read_context=args.read,
                explicit_task_context=bool(args.task))
        if packet is not None:
            obs = json.loads(packet.observations_json)
            obs['request_id'] = request_id
            obs['ranking_reference_time_source'] = ranking_time_source
            packet = ContextPacket(packet.evidence_json, _canonical(obs), packet._chunk_snapshot, packet._read_context)
        if args.boot:
            principal = packet.evidence['viewer']['principal_uid']
        if args.session_action:
            from lib.orient_session import dispatch_session
            result = dispatch_session(ROOT, action=args.session_action, session_id=args.session,
                principal=principal, packet=packet, query=args.session_query,
                cache_path=args.cache_path, codex_executable=args.codex_executable)
            print(json.dumps(result, indent=1))
            return 0 if result.get('status') not in ('error', 'unsupported', 'unavailable') else 1
    except (ValueError, sqlite3.Error, OSError) as error:
        orient_usage.record_observation(ROOT, principal=principal, caller=args.caller, event='error',
            request_id=request_id, task_uid=locals().get('admitted_task'), details={'error_type':type(error).__name__})
        answer = {"ok": False, "error": str(error)}
        print(json.dumps(answer) if args.json or args.packet else render_text(answer))
        if args.boot and args.view:
            _view_unavailable(args, str(error))
        return 1
    try:
        paid = current_packet_paid_read(packet, args) if args.read else {}
        if paid.get('read'):
            obs = json.loads(packet.observations_json)
            obs.update(model_calls=None, stage_c={'status':paid['read']['status'], 'spend':paid['read']['spend']})
            packet = ContextPacket(packet.evidence_json, _canonical(obs), packet._chunk_snapshot, packet._read_context)
        packet = orient_usage.record_packet_delivery(ROOT, packet, caller='boot' if args.boot else args.caller, prepared=True)
        answer = compatibility_answer(packet)
        answer.update(paid)
        answer['packet'].update(paid)
        suggestion = model_read_suggestion(args, principal, packet=packet) if not args.read else None
        if suggestion:
            answer['read_suggestion'] = suggestion
            answer['packet']['read_suggestion'] = suggestion
        feed = render_packet_feed(packet)
        if suggestion and suggestion['status']=='suggested':
            feed = ('## Optional model-assisted reading\n\n' + suggestion['message'] + '\n\nPreview: `' + suggestion['action']['cli_command'] + '`\n\n') + feed
        if paid.get('read'):
            feed += '\n' + '\n'.join(_read_lines(paid['read']))
        elif paid.get('read_preview'):
            feed += '\n' + '\n'.join(_preview_lines(paid['read_preview']))
        if paid.get('read_preflight_refusal'):
            feed += '\nProvider read unavailable: ' + paid['read_preflight_refusal'] + '\n'

        if args.boot:
            feed = '# Current boot context\n\n```json\n' + json.dumps(packet.evidence['current_boot'], indent=2) + '\n```\n\n' + feed
        if args.for_librarian:
            path = Path(args.for_librarian)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(feed, encoding="utf-8")
            answer["packet"]["observations"]["feed_written"] = str(path)
        if args.board:
            path = ROOT / "boards" / "metis" / f"orient-{answer['task'] or 'question'}.html"
            path.parent.mkdir(parents=True, exist_ok=True)
            page = render_board(answer)
            if args.boot:
                page = page.replace('</body>', '<section><h2>Current boot</h2><pre>' + html.escape(json.dumps(packet.evidence['current_boot'], indent=2)) + '</pre></section></body>')
            path.write_text(page, encoding="utf-8")
            answer["packet"]["observations"]["board_written"] = str(path)
        if args.view:
            pass  # the view's receipt prints after the delivery record exists (f01592f200c8)
        elif args.packet:
            output = answer["packet"]
            if args.bounded:
                from lib.orient_boot_current import bounded_boot_view
                output = bounded_boot_view(ROOT, output)
            elif args.inventory_limit is not None:
                page = packet.page(args.inventory_offset, args.inventory_limit)
                output["evidence"]["inventory"] = page["items"]
                output["inventory_page"] = {key: value for key, value in page.items() if key != "items"}
            print(json.dumps(output, indent=1))
        elif args.json:
            print(json.dumps(answer, indent=1))
        else:
            print(feed)
        sys.stdout.flush()
        orient_usage.record_observation(ROOT, principal=principal, caller='boot' if args.boot else args.caller,
            event='packet-delivered', request_id=request_id, task_uid=locals().get('admitted_task'))
        if args.boot:
            record = record_boot_delivery(ROOT, packet)
            if args.view:
                return _write_boot_view(args, answer["packet"], record)
        return 0
    except (OSError, ValueError) as error:
        orient_usage.record_observation(ROOT, principal=principal, caller=args.caller, event='error',
            request_id=request_id, task_uid=locals().get('admitted_task'), details={'error_type':type(error).__name__})
        print(json.dumps({'ok':False,'error':str(error)}), file=sys.stderr)
        if args.boot and args.view:
            _view_unavailable(args, str(error))
        return 1


def _activation_run(agent: str, generation: str, explicit=None):
    """The Studio-relative run folder Operations reads: the one the caller names (a continuation is
    bound to its run, A209's pre-gate review 8), else this agent's generation's newest by name, or None.
    A named run that is not a folder under playbook-runs/ is refused rather than silently replaced."""
    if explicit:
        named = (ROOT / explicit).resolve()
        runs_dir = (ROOT / "playbook-runs").resolve()
        if runs_dir not in named.parents or not named.is_dir():
            raise ValueError(f"--activation-run {explicit!r} is not a run folder under playbook-runs/")
        return str(named.relative_to(ROOT.resolve()))
    runs = sorted(p for p in (ROOT / "playbook-runs").glob(f"agent-activation-{agent}-{generation}-*") if p.is_dir())
    return str(runs[-1].relative_to(ROOT)) if runs else None


def _presence_witnesses(rows: dict) -> dict:
    """{Studio-relative path: witness} for sources the view could not take bytes from. `absent` for a
    file that was not there; for one that exists but the builder could not read (not UTF-8, say), the
    sha256 of its bytes, so a later repair or edit moves it; `unreadable` when even the bytes cannot be read."""
    import hashlib
    from lib.orient_boot_current import ABSENT_WITNESS, UNREADABLE_WITNESS
    out = {}
    for rel, row in rows.items():
        if row.get("status") == "absent":
            out[rel] = ABSENT_WITNESS
            continue
        try:
            out[rel] = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
        except OSError:
            out[rel] = UNREADABLE_WITNESS
    return out


def _view_unavailable(args, reason: str) -> None:
    """The packet could not be built, so no view can be: write the stub the builder would have
    written on its own failure (status unavailable, the reason, the full pre-slice read list), so
    the predecessor's boot-view.md, one file per agent and not per generation, is never left in
    place for this boot to read as current (A209's pre-gate review 5). Prints the same loud line."""
    from lib import boot_view, lifecycle_target
    agent, generation = args.as_agent, args.generation or "<generation>"
    try:
        run = _activation_run(agent, generation, getattr(args, "activation_run", None))
    except ValueError:
        run = None
    text = boot_view.stub(agent=agent, generation=generation, operation=args.view_operation,
                          activation_run=run, reason="the boot packet could not be built: " + reason)
    path = boot_view.view_path(ROOT, agent)
    try:
        lifecycle_target.atomic_write(path, text)
    except OSError as error:
        print(f"BOOT VIEW UNAVAILABLE for {agent} {generation}: the packet failed ({reason}) and the stub could not "
              f"be written ({error}); delete {path.relative_to(ROOT)} before trusting it.", file=sys.stderr)
        return
    print(f"BOOT VIEW UNAVAILABLE for {agent} {generation}: the packet failed ({reason}). A stub is at "
          f"{path.relative_to(ROOT)}; read the pre-slice list it names.", file=sys.stderr)


def _write_boot_view(args, packet_dict, record) -> int:
    """--view (f01592f200c8 step 3): write the boot view atomically and bind it into the
    delivery record this boot just wrote: its path, whole-file sha256, schema, status and
    degraded sections, the build time and packet request id, and every source the view read
    in source_revisions, so a source edited later turns the Orient delivery line stale.

    The run journal is read for Operations and deliberately NOT bound: every later milestone
    appends to it, which would mark every boot's delivery stale at its own Group 5 line.

    A builder failure writes a stub view (status unavailable, the reason, the full pre-slice
    read list), records it as such, prints one loud line and exits 1: never a silent stale view."""
    import hashlib
    from datetime import datetime, timezone
    from lib import boot_view, lifecycle_target
    from lib.orient_boot_current import _delivery_path, _json
    agent, generation = record["agent"], record["generation"]
    run = None
    path = boot_view.view_path(ROOT, agent)
    failure = None
    try:
        run = _activation_run(agent, generation, getattr(args, "activation_run", None))
        view = boot_view.build(ROOT, packet_dict, agent=agent, generation=generation,
                               operation=args.view_operation, activation_run=run)
        text, status, degraded, parts = view.text, view.status, view.degraded_sections, view.parts
        sources = {rel: s for rel, s in view.sources.items() if s.get("sha256")}
        # A209's review 9 (corrected, evt 2134): a source with no bytes (absent) or none the builder could
        # read is bound by a PRESENCE WITNESS, so its later appearance or repair goes stale; and the run
        # journal is bound by the PREFIX the view read (length and sha256), so a later append stays fresh
        # (every milestone appends) and a rewrite of what the view read goes stale.
        journal_rel = (run.rstrip("/") + "/run.jsonl") if run else None
        journal = sources.pop(journal_rel, None) if journal_rel else None
        witnesses = _presence_witnesses({rel: s for rel, s in view.sources.items() if not s.get("sha256")})
    except Exception as error:  # noqa: BLE001  the stub says why; the boot reads the old list
        failure = f"{type(error).__name__}: {error}"
        text = boot_view.stub(agent=agent, generation=generation, operation=args.view_operation,
                              activation_run=run, reason=failure)
        status, degraded, parts, sources = "unavailable", list(boot_view.REQUIRED), [[1, text.count("\n")]], {}
        journal_rel, journal, witnesses = None, None, {}
    lifecycle_target.atomic_write(path, text)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    rel = str(path.relative_to(ROOT))
    record["built_at"] = datetime.now(timezone.utc).isoformat()
    record["packet_request_id"] = record.get("request_id")
    record["source_revisions"][str(path)] = digest
    for source, row in sorted(sources.items()):
        record["source_revisions"][str(ROOT / source)] = row["sha256"]
    for source, witness in sorted(witnesses.items()):
        record["source_revisions"][str(ROOT / source)] = witness
    record.pop("run_journal", None)
    if journal:
        record["run_journal"] = dict(path=str(ROOT / journal_rel), length=journal["bytes"], sha256=journal["sha256"])
    # `sources` names the keys this view bound, so a packet rerun can carry exactly them forward
    # (orient_boot_current._carry_bound_view) without taking the packet's own revisions for the view's.
    record["view"] = dict(path=rel, sha256=digest, schema=boot_view.SCHEMA, status=status, degraded_sections=degraded,
                          operation=args.view_operation,
                          sources=[str(path)] + [str(ROOT / source) for source in sorted({**sources, **witnesses})])
    lifecycle_target.atomic_write(_delivery_path(ROOT, agent, generation), _json(record))
    if failure:
        print(f"BOOT VIEW UNAVAILABLE for {agent} {generation}: {failure}. A stub is at {rel}; read the "
              f"pre-slice list it names.")
        return 1
    ranges = ", ".join(f"lines {a}-{b}" for a, b in parts)
    print(f"boot view: {rel} ({status}{'; degraded: ' + ', '.join(degraded) if degraded else ''}; "
          f"{text.count(chr(10))} lines, {len(text.encode('utf-8'))} bytes; sha256 {digest[:12]})")
    print(f"read every part: {ranges}")
    return 0


def main() -> int:
    global ROOT
    parser = argparse.ArgumentParser(
        description="Ask the studio where a piece of work stands.")
    anchor = parser.add_mutually_exclusive_group(required=False)
    anchor.add_argument("--boot", action="store_true", help="current generation boot context; no historical reconstruction")
    parser.add_argument("--generation", help="issued generation; otherwise requires actual session binding")
    parser.add_argument("--root", type=Path, help="explicit Studio root for current packet consumers")
    feedback = parser.add_mutually_exclusive_group()
    feedback.add_argument("--feedback-json", help="explicit request_id and ordered used/unused chunk lists")
    feedback.add_argument("--feedback-file", help="same feedback JSON from a file, or '-' for stdin")
    parser.add_argument("--read-artifacts", help="explicit private create-only JSONL for native original responses, hashes and receipts (including failed parses); writes only with --packet --read --yes; ordinary output returns a descriptor only")
    parser.add_argument("--structured-read",action="store_true",help="request the policy-enabled fixed Stage C JSON format with --packet --read")
    parser.add_argument("--caller", choices=('orient', 'cockpit', 'boot', 'scope'), default='orient')
    parser.add_argument("--session")
    parser.add_argument("--session-action", choices=("cache-open", "cache-refresh", "cache-lookup", "cache-invalidate", "cache-close", "librarian-start", "librarian-refresh", "librarian-ask", "librarian-close"))
    parser.add_argument("--session-query")
    parser.add_argument("--cache-path")
    parser.add_argument("--reach-source", help="explicit installed local export source; requires --reach-corpus")
    parser.add_argument("--reach-corpus", help="explicit installed export corpus; never grants access")
    parser.add_argument("--codex-executable", help="explicit host executable; only used by requested Librarian actions")
    anchor.add_argument("--task", help="uid of the work to orient on")
    anchor.add_argument(
        "--question",
        help="plain-language question; resolves to an anchor through deterministic FTS",
    )
    parser.add_argument("--k", type=int, default=8, help="how many documents (default 8)")
    parser.add_argument("--as", dest="as_agent", default="mike",
                        help="who is asking — an agent name, or 'mike' (default)")
    parser.add_argument("--board", action="store_true",
                        help="also write a readable board under boards/<agent>/")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--packet", action="store_true", help="current source-bound deterministic packet")
    parser.add_argument("--include-uid", action="append", default=[], help="include a visible UID in this retrieval")
    parser.add_argument("--exclude-uid", action="append", default=[], help="exclude a visible UID from this read selection")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--history", action="store_true", help="include historical records as history")
    scope.add_argument("--current", action="store_true", help="current read selection (default packet scope)")
    parser.add_argument("--ranking-time", help="fixed ISO reference for replay; otherwise bound once at request start")
    parser.add_argument("--inventory-offset", type=int, default=0)
    parser.add_argument("--inventory-limit", type=int, help="page packet inventory; never limits discovery")
    parser.add_argument("--bounded", action="store_true",
                        help="with --boot --packet: print the boot view (current_boot plus a capped window of "
                             "activity addressed to the agent) instead of the full packet; delivery is recorded identically")
    parser.add_argument("--view", action="store_true",
                        help="with --boot: write the boot view to agents/<slug>/.tropo-capsule/boot-view.md, "
                             "bind it into the delivery record and print a receipt (f01592f200c8)")
    parser.add_argument("--view-operation", choices=("activate", "continue"), default="activate",
                        help="with --view: the operation the view is for (continue rebuilds it after compaction)")
    parser.add_argument("--activation-run", default=None, metavar="PATH",
                        help="with --view: the Studio-relative activation run folder whose journal Operations reads "
                             "(a continuation passes the run it is bound to; the default is the newest run folder "
                             "of this generation, by name)")
    parser.add_argument(
        "--read", action="store_true",
        help="PREVIEWS a provider read and asks before any call. Off by default.")
    parser.add_argument(
        "--yes", action="store_true",
        help="explicitly approve the --read preview (required for non-interactive calls)")
    parser.add_argument(
        "--quote-token",
        help="bind non-interactive approval to the previously displayed preview",
    )
    parser.add_argument(
        "--draw-budget", type=int, default=None,
        help="how many candidates the circle may admit before ranking "
             "(default max(8*k, 256); clamped to at least k). The display "
             "count stays --k; this widens the contest, not the answer.")
    parser.add_argument(
        "--terms", default="",
        help="extra keyword-recall terms, comma-separated, alongside the "
             "task's own title and tags.")
    parser.add_argument(
        "--for-librarian", dest="for_librarian", default=None, metavar="PATH",
        help="Librarian L1 (d317f532): write the deterministic evidence plus "
             "top-ranked governed bodies to PATH as one feedable artifact. "
             "No model calls; implies the free path.")
    parser.add_argument(
        "--body-budget", type=int, default=400_000,
        help="--for-librarian only: total body characters included before the "
             "cap names what it excluded (default 400000).")
    args = parser.parse_args()
    if args.root:
        ROOT = args.root.resolve()
    if not (args.task or args.question or args.boot or args.session_action or args.feedback_json is not None or args.feedback_file is not None):
        parser.error("one of --task, --question, --boot or --session-action is required")
    if args.session_action and not args.session:
        parser.error("--session-action requires --session")
    if args.codex_executable and not (args.session_action or '').startswith('librarian-'):
        parser.error("--codex-executable requires an explicit Librarian action")
    if args.read_artifacts and (not args.read or not args.packet):
        parser.error("--read-artifacts requires the current --packet --read path")
    if args.structured_read and not (args.packet and args.read):
        parser.error("--structured-read requires --packet --read")
    if args.yes and not args.read:
        parser.error("--yes is valid only with --read")
    if args.quote_token and not args.yes:
        parser.error("--quote-token is valid only with --yes")
    if args.for_librarian and args.read:
        parser.error("--for-librarian is the free path and cannot be combined with --read")

    people = _principals()
    people.setdefault("mike", "7b921d17")
    principal = people.get(args.as_agent, args.as_agent)
    extra_terms = tuple(t for t in (s.strip() for s in args.terms.split(",")) if t)
    current_packet = (args.feedback_json is not None or args.feedback_file is not None or args.reach_source or args.reach_corpus or args.boot or args.session_action or args.packet or args.include_uid or args.exclude_uid or args.history
                      or args.current or args.ranking_time or args.for_librarian
                      or args.inventory_limit is not None)
    if args.root and not current_packet:
        parser.error("--root is supported on the current packet/boot/session path; add --packet")
    if args.bounded and not (args.boot and args.packet):
        parser.error("--bounded is the boot view; it requires --boot --packet")
    if args.bounded and args.inventory_limit is not None:
        parser.error("--bounded omits the inventory; page the full packet with --inventory-limit instead")
    if args.view and not args.boot:
        parser.error("--view is the boot view; it requires --boot")
    if args.view and (args.packet or args.json or args.board or args.for_librarian):
        parser.error("--view prints a receipt and writes the view; drop --packet, --json, --board and --for-librarian")
    if args.activation_run and not args.view:
        parser.error("--activation-run is read only by --view")
    if current_packet:
        if args.read and (args.boot or args.session_action or args.feedback_json is not None or args.feedback_file is not None):
            parser.error("paid reads require a current task/question packet; boot/session/feedback never invoke a paid read")
        if args.inventory_offset < 0 or (args.inventory_limit is not None and args.inventory_limit < 1):
            parser.error("inventory offset must be nonnegative and limit positive")
        if args.draw_budget is not None:
            parser.error("--draw-budget is the legacy circle bound; current packets enumerate full recall and use inventory pagination")
        return _current_packet_output(args, principal, extra_terms)
    question = args.question.strip() if args.question else None
    if question is not None:
        try:
            resolved = current_question_anchor(ROOT, question, principal, as_result=True)
        except AnchorResolutionError as error:
            answer = {"ok": False, "error": str(error), "question": question}
            print(json.dumps(answer, indent=1) if args.json else render_text(answer))
            return 1
        task_uid = resolved["uid"]
        extra_terms = tuple(sorted(set((*extra_terms, *resolved["terms"]))))
    else:
        task_uid = str(args.task)
        if not governed_path.is_governed_uid_shape(task_uid):
            parser.error("--task must be a governed UID")

    # AC1: always run the free path first. No read flag means no preparation,
    # no pricing, no edge construction and no spend mutation.
    answer = orient(
        task_uid,
        args.k,
        principal,
        draw_budget=args.draw_budget,
        extra_terms=extra_terms,
        question=question,
    )
    if args.read and answer.get("ok"):
        prepared = prepare_read(
            task_uid,
            answer["task_title"],
            answer["items"],
            question=question,
            principal=principal,
        )
        preview = prepared.preview
        answer["read_preview"] = preview
        answer["approval_required"] = bool(preview.get("approval_required"))

        # Positive ordering evidence: the preview is emitted before approval
        # and before the gateway/provider edge can even be constructed.
        preview_text = "\n".join(_preview_lines(preview))
        if args.json:
            if args.yes:
                print(preview_text, file=sys.stderr)
        else:
            print(preview_text)

        quote_matches = True
        if args.yes:
            expected_token = preview.get("quote_token")
            quote_matches = (
                isinstance(args.quote_token, str)
                and isinstance(expected_token, str)
                and secrets.compare_digest(args.quote_token, expected_token)
            )
            if not quote_matches:
                answer["read_preflight_refusal"] = (
                    "the provider preview is missing, stale, or tampered; "
                    "request a fresh preview and approve its quote token. "
                    "No model was called, nothing was reserved, nothing was spent."
                )
        approved = (args.yes and quote_matches) or (
            bool(preview.get("admitted"))
            and bool(preview.get("approval_required"))
            and not args.json
            and _approval_from_tty(preview)
        )
        if approved and preview.get("admitted"):
            # The read tier is gateway-brokered. This check is deliberately
            # after preview + approval and before edge construction.
            import socket

            try:
                socket.create_connection(("127.0.0.1", 8080), timeout=1.0).close()
            except OSError:
                answer["read_preflight_refusal"] = (
                    "the local metering gateway is not accepting on "
                    "127.0.0.1:8080. Start it and approve the same preview "
                    "again. No model was called, nothing was reserved, nothing "
                    "was spent."
                )
            else:
                answer = orient(
                    task_uid,
                    args.k,
                    principal,
                    MeteredEdge(),
                    draw_budget=args.draw_budget,
                    extra_terms=extra_terms,
                    question=question,
                    read_preparation=prepared,
                )
                answer["read_preview"] = preview
                answer["approval_required"] = False
    if not args.read and answer.get('ok'):
        answer['read_suggestion'] = model_read_suggestion(args, principal, answer=answer)
    if args.json:
        print(json.dumps(answer, indent=1))
        return 0 if answer["ok"] else 1
    print(render_text(answer))
    if args.for_librarian and answer["ok"]:
        feed_path = Path(args.for_librarian)
        feed_path.parent.mkdir(parents=True, exist_ok=True)
        feed_path.write_text(render_librarian_feed(answer, args.body_budget))
        print(f"  librarian feed: {feed_path}\n")
    if args.board and answer["ok"]:
        out = ROOT / "boards" / "metis" / f"orient-{task_uid}.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_board(answer))
        print(f"  board: {out.relative_to(ROOT)}\n")
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
