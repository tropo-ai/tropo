"""Route 2 conversion (ERM B4, dev-spec f0151e47e6f6, AC10 and AC11): plain answer objects.

    plan(root, manifest)       AC10  whole-batch validation of a conversion manifest; writes and mints nothing
    apply(root, manifest)      AC10  mint, supersede, re-point, register, then the mapping check; a receipt
    repoint(root, mapping, ...)      every mutable reference rewritten, over studio_files(), by retained_reason()
    verify(root, run)          AC10  the mapping check of a completed run, by its own traversal; reads only
    rollback(root, run)        AC11  a completed run undone from its journal, unless a later edit touched a file
    retained_reason(ctx, view, uid, where)   THE ONE retained-exception policy, shared by repoint and verify

ATOMIC, GUARDED, REVERSIBLE (AC11). apply refuses a dirty governed tree (tracked files with uncommitted changes,
Studio state and derived index surfaces aside; a tree git cannot read is unknown, never clean) unless the caller
names --allow-dirty, and then the answer and the receipt say so; takes ONE lock (.tropo-studio/conversion-runs/
.lock) before anything is minted; journals the pre-image (bytes, mode, mtime) of every file it will touch (the old
records, the re-point targets, the derived index surfaces and seals) before the first mint, and each step as it is
taken; and on ANY failure restores every pre-image, removes every record it minted and every file the sealed writer
created, and removes its own journal, so the Studio is byte-identical to its start. It does so by its own transaction
chain (task f01575d7f205): a journaled file is put back only while it still holds what the run itself left there, and
the index only while nothing but the run's own records moved in it; with no other writer that is every file and the
whole index. A file another writer changed during the run is left as that writer left it and named as a conflict;
when another writer may have written the index, no index surface is put back from bytes: the sealed writer removes
the run's own births by uid and re-derives the run's own restored records, and every other row is kept. rollback <run> refuses, naming
the file, when a later edit touched a file the run changed; otherwise it puts every pre-image back, removes every
minted record, and restores the index as the run found it when nothing has written it since (else the sealed
writer re-derives it).

Core capsule Rule 4: a record's type does not change in place. Route 2 converts a Studio's older record (a note,
or a typed record re-minted) by three acts: MINT a new record through the typed minter with `supersedes: <old>`;
SUPERSEDE the old (a typed record gets `status` and `state` archived together; a note gets `state: archived`);
both get `superseded_by: <new>`; and RE-POINT every inbound reference across the whole Studio, then check the
mapping. It selects by manifest (`lib/parties_draft`, the conversion kind): an old uid and the new type and fields
the principal reviewed. It never selects by a Studio's own vocabulary (no `erm_kind`, `subtype`, footer line,
`captured_by` or `is_self` is read to choose a record).

PLAN (AC10) validates the whole batch before anything is spent, and writes and mints nothing. It refuses, naming
the entry and key: an old uid that is not a record of this Studio, or that is already superseded (it carries
`superseded_by`, is archived, or a record already says `supersedes:` it); a new type that is not a locked,
human-mintable type (its capsule locked and its mint registry row `mint_mode: human`); a field the new type's
capsule does not allow; a contact detail in any authored field (B1's shared scan); a collision with an existing
record (a current record of the same party type with an equal folded name or alias, or a shared identifier, and
two entries of the batch that collide with each other); a party type with no name to mint it under; a new
record whose own authored content names a uid the batch converts anywhere but a provenance field (re-pointed, it
would name itself); and a new record whose preview (the type's own template stamped with a placeholder uid, never
a minted one, then filled) fails its type's check family. Every refusal of the batch is reported at once.

APPLY (AC10) runs the plan again, whole, and only then mints: each new record through the Studio's own typed
minter (`tropo-mint-id.py`, in process through its seam `prepare_birth`, with the same checks and arguments its
`--type <type> --author <executive>` gives `mint_file`), whose prepared bytes the journal enrols as born before the
sealed writer persists them with the birth's row in one transaction (task f01575d7f205); then fills it (the entry's fields, `supersedes: <old>`, the batch scope, the
template's sections), checked by the type's check family and the shared contact scan; supersedes each old
record; re-points; registers every changed index source through the sealed writer (one `freshen_many` when each
resolves in a governed home, else the writer's full rebuild, since a governed file deeper in agents/ or docs/
is an index source no targeted refresh reaches); and runs the mapping check. The receipt is
`.tropo-studio/conversion-runs/<run>/receipt.json`.

THE SURFACES (`studio_files`): in a git work tree, every file git tracks and every untracked file it does not
ignore; elsewhere every file on disk; never .git or a build cache. That is governed files at any depth (frontmatter
and body), agents, boards, docs and the nested and non-markdown text files. Re-point walks them; it never selects
by index edges or by a flat glob. A binary or non-UTF-8 file is not a text surface.

THE ONE RETAINED-EXCEPTION POLICY (`retained_reason`), used by repoint() to decide what it may rewrite and by
verify() to classify what remains, so the two cannot disagree. An occurrence of an old uid is retained, and
reported, when it is: (a) identity: the archived original naming itself (its uid line, a person's own principal)
or its file name, or any `supersedes` or `superseded_by` line; (b) the conversion journal and receipt; (c) a
locked or protected carrier: a locked record (status locked, or its lock recorded), an append-only event stream
(vault/events/, the tool log), a list (vault/lists/, a list record), a sealed index surface or its seal (and git
history, never walked), and each row of PROTECTED_CARRIERS: a file its producer says is only appended to, written
once, or sealed by a recorded hash, at that producer's home and under its name (an append-only log, a run's
journal, every file of an archived run, a run's first recovery packet, a handover letter, a fold snapshot, a boot
baseline, an update's apply record), never a shape such as "any .jsonl"; (d) a source or evidence reference: a provenance field (PROVENANCE_KEYS) citing it, or
anywhere in the content of a source or evidence record (an imported original, a record carrying `surfaced_by`, or
a record a provenance field cites that is not itself a typed claim: person, company, interaction, task). Any other
occurrence, in prose, in a nested YAML list or in a sibling file, is a mutable reference: re-point rewrites it
(a link to the old record's file becomes a link to the new record's file), and verify reports it as missed.

VERIFY (AC10) is the mapping check. Its proof that the references moved is its own traversal of every surface,
never the generic dangling check (a reference left on the archived original still resolves): each old uid maps to
the right new record of the right type that says `supersedes`; the old is archived with `superseded_by` (a typed
record by status and state); the subject's name is unchanged; every remaining occurrence is reported by file and
line, retained apart from missed; the index edges to an old uid are read against their source files the same way;
`tropo-validate.py check_uid_cross_references` is a second reading; and the people tool (tropo-people.py) answers
the questions it answered before (every current party's `check`, and the manifest's cases) the same way, an old
uid read as its new one. Exit 1 on any miss.

Each function takes a Studio root and returns ONE plain dict: the `command`, a `status` and, when refused, a
`refusal` (code, cause, way forward, exit code) and the batch's `refusals` by entry. Nothing here prints;
`vault/tools/tropo-convert-notes.py` renders the object or dumps it as JSON.
"""
from __future__ import annotations

import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import yaml

from lib import (curation, fold_receipts, governed_path, memory_surfaces, ops_log, parties_draft, people_index,
                 people_resolve, personal_contact, template_leg)

#: Exit codes: the conversion tool's one table.
EXIT_DONE = 0          # the command did what it says
EXIT_REFUSED = 1       # refused, or the mapping does not hold; with the cause and the way forward
EXIT_USAGE = 2
EXIT_UNUSABLE = 3      # the index is missing or unreadable
REFUSALS = {
    "usage": EXIT_USAGE,
    "index-missing": EXIT_UNUSABLE,
    "index-unreadable": EXIT_UNUSABLE,
    "index-incomplete": EXIT_UNUSABLE,
    "manifest-refused": EXIT_REFUSED,
}
#: The types a party collision is read for: the people tool's party kinds.
PARTY_TYPES = people_index.PARTY_TYPES
#: The placeholder a plan's preview is stamped with: never minted, never written.
PREVIEW_UID = "000000000000"
INDEX_SURFACES = ("vault/00-index.jsonl", "vault/00-archive-index.jsonl")
INDEX_DB = "vault/00-index.sqlite"


# ---- envelopes -------------------------------------------------------------------------------------------
def refused(command: str, code: str, cause: str, way_forward: str, **detail) -> dict:
    refusal = {"code": code, "cause": cause, "way_forward": way_forward, "exit_code": REFUSALS.get(code, EXIT_REFUSED)}
    refusal.update(detail)
    return {"command": command, "status": "REFUSED", "refusal": refusal}


def exit_for(answer: dict) -> int:
    refusal = answer.get("refusal")
    if refusal:
        return int(refusal.get("exit_code", EXIT_REFUSED))
    return int(answer.get("exit_code_hint", EXIT_DONE))


# ---- reading the Studio ----------------------------------------------------------------------------------
def index_rows(root) -> tuple:
    """({uid: row}, None) from both JSON-lines index surfaces, or (None, refusal) when the index cannot be read."""
    rows: dict = {}
    for rel in INDEX_SURFACES:
        path = Path(root) / rel
        if not path.is_file():
            return None, ("index-missing", f"The index surface {rel} is missing.")
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                if isinstance(row, dict) and row.get("uid"):
                    rows.setdefault(str(row["uid"]), dict(row, _surface=rel))
        except (OSError, UnicodeError, ValueError) as exc:
            return None, ("index-unreadable", f"The index surface {rel} cannot be read ({type(exc).__name__}).")
    return rows, None


def read_record(root, rel) -> Optional[dict]:
    """{fm, text, body, path, rel} of one governed file, or None when it is not a readable governed record."""
    path = Path(root) / rel
    try:
        text = path.read_text(encoding="utf-8")
        fm, _fm_text, body = curation.parse_record(text)
    except (OSError, UnicodeError, ValueError, Exception):  # noqa: BLE001 -- an unreadable file is not a record
        return None
    return {"fm": fm, "text": text, "body": body, "path": path, "rel": Path(rel).as_posix()}


def record_of(root, rows: dict, uid: str) -> Optional[dict]:
    """The record that declares `uid`, found at its index path (any depth) and confirmed by its own `uid:`."""
    row = rows.get(uid)
    if not row or not isinstance(row.get("path"), str):
        return None
    rec = read_record(root, row["path"])
    if rec is None or str(rec["fm"].get("uid") or "").strip() != uid:
        return None
    return rec


def superseded_reason(fm: dict) -> Optional[str]:
    """Why a record is already superseded or archived, or None when it is current."""
    if fm.get("superseded_by"):
        return f"it carries superseded_by {fm.get('superseded_by')}"
    if str(fm.get("state") or "") == "archived":
        return "its state is archived"
    if str(fm.get("status") or "") in ("archived", "superseded"):
        return f"its status is {fm.get('status')}"
    return None


def supersedes_index(root, olds) -> dict:
    """{old uid: [uid of a record that says supersedes: old]}, read from the index (read-only): each indexed
    record's own `supersedes` field (its projected frontmatter; the index derives no edge from that field) and any
    typed `supersedes` edge."""
    olds = sorted({str(u) for u in olds if u})
    out: dict = {}
    if not olds:
        return out
    con = sqlite3.connect(f"file:{Path(root) / INDEX_DB}?mode=ro", uri=True)
    try:
        for old in olds:
            for uid, fm_json in con.execute("SELECT uid, fm_json FROM entries WHERE fm_json LIKE ?", (f"%{old}%",)):
                try:
                    fm = json.loads(fm_json or "{}")
                except ValueError:
                    continue
                if isinstance(fm, dict) and old in people_resolve._strings(fm.get("supersedes")) and str(uid) != old:
                    out.setdefault(old, []).append(str(uid))
        for src, dst in con.execute(f"SELECT src_uid, dst_uid FROM edges WHERE rel = 'supersedes' AND dst_uid IN "
                                    f"({', '.join('?' for _ in olds)})", olds):
            if str(src) not in out.get(str(dst), []):
                out.setdefault(str(dst), []).append(str(src))
    finally:
        con.close()
    return out


# ---- the type gate ---------------------------------------------------------------------------------------
def type_refusal(root, type_name: str) -> Optional[str]:
    """None when `type_name` is a locked, human-mintable type of this Studio; else why not."""
    try:
        mintable = template_leg.list_mintable_types(Path(root))
    except template_leg.TemplateLegError as exc:
        return f"the mint registry cannot be read ({exc})"
    if type_name not in mintable:
        return f"{type_name!r} is not a human-mintable type here (the mint registry names {', '.join(mintable)})"
    try:
        decl = template_leg.effective_capsule(Path(root), type_name)
    except template_leg.TemplateLegError as exc:
        return f"no one capsule governs {type_name!r} ({exc})"
    if decl is None or decl.status != "locked":
        return f"the {type_name} capsule is {(decl.status if decl else None) or 'absent'}, not locked"
    return None


def needs_title(root, type_name: str) -> bool:
    """Whether the type's template carries the title token, so the minter is given --title."""
    try:
        return template_leg.declares_title(template_leg.load_mint_template(Path(root), type_name))
    except template_leg.TemplateLegError:
        return False


def mint_title(entry: dict) -> Optional[str]:
    fields = entry.get("fields") or {}
    for key in ("title", "name"):
        value = fields.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


# ---- collisions ------------------------------------------------------------------------------------------
def _labels(fm: dict) -> set:
    return {people_resolve.fold(x) for x in [str(fm.get("name") or fm.get("title") or "")]
            + people_resolve._strings(fm.get("aliases"))} - {""}


def _identifiers(fm: dict) -> set:
    ids = fm.get("identifiers")
    if not isinstance(ids, dict):
        return set()
    return {(str(k).casefold(), people_resolve.normalize_identifier(v)) for k, values in ids.items()
            for v in people_resolve._strings(values) if people_resolve.normalize_identifier(v)}


def collisions(corpus, entries: list) -> list:
    """[(entry name, field, cause)]: each party entry against the current records of its type (the batch's own
    old records left out, since they are superseded by it) and against the other entries of the batch."""
    olds = {e["old"] for e in entries if e.get("old")}
    current = [rec for rec in corpus.party_records() if not rec.archived and rec.uid not in olds]
    out, seen = [], []
    for entry in entries:
        if entry.get("type") not in PARTY_TYPES:
            continue
        fields = dict(entry.get("fields") or {})
        labels, idents = _labels(fields), _identifiers(fields)
        for rec in current:
            if rec.type != entry["type"]:
                continue
            shared = labels & _labels(rec.fm)
            if shared:
                out.append((entry["entry"], "fields.name", f"the {entry['type']} {rec.name} ({rec.uid}) already "
                            f"holds the name {sorted(shared)[0]!r}"))
            ident = idents & _identifiers(rec.fm)
            if ident:
                key, value = sorted(ident)[0]
                out.append((entry["entry"], f"fields.identifiers.{key}", f"the {entry['type']} {rec.name} "
                            f"({rec.uid}) already holds the identifier {key} {value!r}"))
        for other in seen:
            if other["type"] == entry["type"] and (labels & _labels(other["fields"]) or idents & _identifiers(other["fields"])):
                out.append((entry["entry"], "fields.name", f"entry {other['entry']} of this batch mints a "
                            f"{entry['type']} with the same name or identifier"))
        seen.append({"entry": entry["entry"], "type": entry["type"], "fields": fields})
    return out


#: The provenance fields, as the capsules name them: a fact's, affiliation's, role's, owner's or participant's
#: `source`, an interaction's or task's `source` (a uid, or a map whose `uid` is the source), a confirmation's
#: `confirmed_source`, a note's `surfaced_by`. A reference held in one of these cites its record as evidence.
PROVENANCE_KEYS = frozenset({"source", "confirmed_source", "surfaced_by"})


def is_provenance(path: tuple) -> bool:
    """Whether a frontmatter key path (keys and list positions) is a provenance field."""
    keys = [p for p in path if isinstance(p, str)]
    if not keys:
        return False
    return keys[-1] in PROVENANCE_KEYS or (len(keys) >= 2 and keys[-2] == "source" and keys[-1] == "uid")


def token_pattern(uids) -> "re.Pattern":
    """A uid as a token: not part of a longer run of letters or digits."""
    alternatives = "|".join(re.escape(u) for u in sorted(set(uids), key=len, reverse=True))
    return re.compile(rf"(?<![0-9A-Za-z])(?:{alternatives})(?![0-9A-Za-z])")


def _authored_strings(value, path: tuple = ()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _authored_strings(child, path + (str(key),))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _authored_strings(child, path + (index,))
    elif value is not None:
        yield path, str(value)


def self_references(entries: list) -> list:
    """[(entry name, field, uid)]: a converted uid of the batch named by a new record's authored content anywhere
    but a provenance field. Re-pointing would turn it into a reference to the new record itself."""
    olds = [e["old"] for e in entries if e.get("old")]
    if not olds:
        return []
    pattern, out = token_pattern(olds), []
    for entry in entries:
        for path, text in _authored_strings(entry.get("fields") or {}):
            hit = pattern.search(text)
            if hit and not is_provenance(path):
                out.append((entry["entry"], "fields." + ".".join(str(p) if isinstance(p, str) else f"[{p}]"
                                                                for p in path).replace(".[", "["), hit.group(0)))
        for heading, text in (entry.get("sections") or {}).items():
            hit = pattern.search(text)
            if hit:
                out.append((entry["entry"], f"sections.{heading}", hit.group(0)))
    return out


# ---- the preview: the type's own template, stamped with a placeholder, filled, checked ------------------
def preview_frontmatter(root, entry: dict, executive: str, scope: str) -> dict:
    """The frontmatter the new record will carry, from its type's own template stamped with PREVIEW_UID (no uid
    is minted), filled with the entry's fields, `supersedes` and the batch scope. ValueError when it cannot be."""
    leg = template_leg.load_mint_template(Path(root), entry["type"])
    title = mint_title(entry) if template_leg.declares_title(leg) else None
    text = template_leg.stamp(leg, uid=PREVIEW_UID, date=datetime.date.today().isoformat(), author=executive,
                              activation_uid=None, title=title)
    fm = curation.parse_record(text)[0]
    fm.update(json.loads(json.dumps(entry.get("fields") or {})))
    fm["supersedes"] = entry["old"]
    fm["extraction_scope"] = scope
    return fm


def preview_errors(root, corpus, entry: dict, executive: str, scope: str) -> list:
    """The ERROR findings of the type's own check family on the preview (person, company, interaction)."""
    if entry["type"] not in curation.CONFIRMABLE_TYPES:
        return []
    try:
        fm = preview_frontmatter(root, entry, executive, scope)
    except (template_leg.TemplateLegError, ValueError) as exc:
        return [("preview", f"the template cannot be stamped and filled ({exc})")]
    return sorted(curation._type_errors(corpus, Path(root), curation.reader(root), PREVIEW_UID, entry["type"], fm, {}))


# ---- PLAN (AC10) ---------------------------------------------------------------------------------------------
def validate(root, manifest) -> dict:
    """The whole batch, read against the Studio. Writes nothing and mints nothing: no minter is called, no lock
    is taken, no file is opened for writing. Returns {batch, entries, cases, sha256, refusals, records, corpus}."""
    root = Path(root)
    data, sha, refusals = parties_draft.load(manifest)
    out = {"batch": None, "entries": [], "cases": [], "sha256": sha, "refusals": refusals, "records": {},
           "corpus": None, "rows": None}
    if data is None:
        return out
    refusals += parties_draft.validate_sections(data, "conversion")
    batch, problems = parties_draft.validate_batch(data)
    refusals += problems
    entries, problems = parties_draft.validate_conversion_entries(data)
    refusals += problems
    cases, problems = parties_draft.validate_cases(data)
    refusals += problems
    out.update(batch=batch, entries=entries, cases=cases)
    rows, unusable = index_rows(root)
    if rows is None:
        out["unusable"] = unusable
        return out
    corpus = people_index.load_corpus(root, include_archived=True)
    if isinstance(corpus, people_index.Refusal):
        out["unusable"] = (corpus.code if corpus.code in REFUSALS else "index-unreadable", corpus.cause)
        return out
    out.update(rows=rows, corpus=corpus)
    try:
        superseding = supersedes_index(root, [e["old"] for e in entries])
    except sqlite3.Error as exc:
        out["unusable"] = ("index-unreadable", f"The index {INDEX_DB} cannot be queried ({exc}).")
        return out
    executive = (batch or {}).get("executive") or "conversion"
    scope = (batch or {}).get("scope") or parties_draft.DEFAULT_SCOPE
    for entry in entries:
        name, old, type_name = entry["entry"], entry["old"], entry["type"]
        if old:
            rec = record_of(root, rows, old)
            if rec is None:
                refusals.append(parties_draft.refusal(name, "old", "old-missing",
                                                      f"{old} is not a record of this Studio (no indexed file declares it)."))
            else:
                why = superseded_reason(rec["fm"])
                if why is None and superseding.get(old):
                    why = f"{', '.join(sorted(superseding[old]))} already says supersedes: {old}"
                if why:
                    refusals.append(parties_draft.refusal(name, "old", "old-superseded",
                                                          f"{old} is already superseded: {why}."))
                else:
                    out["records"][old] = rec
        if not type_name:
            continue
        why = type_refusal(root, type_name)
        if why:
            refusals.append(parties_draft.refusal(name, "type", "type-not-mintable",
                                                  f"The new type is not a locked human-mintable type: {why}."))
            continue
        allowed = parties_draft.capsule_fields(root, type_name)
        if allowed is not None:
            for field in entry["fields"]:
                if field not in allowed:
                    refusals.append(parties_draft.refusal(name, f"fields.{field}", "field-not-allowed",
                                                          f"The {type_name} capsule does not allow `{field}`."))
        for path, message in parties_draft.contact_findings(type_name, entry["fields"], entry["sections"]):
            refusals.append(parties_draft.refusal(name, path, "holds-contact-detail",
                                                  f"An authored field holds a contact detail: {message}."))
        if needs_title(root, type_name) and not mint_title(entry):
            refusals.append(parties_draft.refusal(name, "fields.name", "no-title",
                                                  f"A {type_name} is minted under its name: give fields.name or fields.title."))
    for name, field, cause in collisions(corpus, [e for e in entries if e["type"] and e["old"]]):
        refusals.append(parties_draft.refusal(name, field, "collision", f"The new record collides: {cause}."))
    for name, field, uid in self_references(entries):
        refusals.append(parties_draft.refusal(name, field, "self-reference",
                                              f"The new record's own content names {uid}, a record this batch converts, "
                                              f"outside a provenance field: re-pointed, it would name itself. Cite it "
                                              f"in a `source` field, or leave it out."))
    if not refusals:
        for entry in entries:
            for check, message in preview_errors(root, corpus, entry, executive, scope):
                refusals.append(parties_draft.refusal(entry["entry"], check, "check-fails",
                                                      f"The new {entry['type']} would fail its checks: {message}."))
    return out


def _actions(validated: dict) -> list:
    """What apply will do, per entry, in words and fields."""
    out = []
    for entry in validated["entries"]:
        rec = validated["records"].get(entry["old"]) or {}
        fm = rec.get("fm") or {}
        typed = str(fm.get("type") or "") != "note"
        out.append({"entry": entry["entry"], "key": entry["key"], "old": entry["old"], "old_type": fm.get("type"),
                    "old_path": rec.get("rel"), "type": entry["type"], "name": mint_title(entry),
                    "fields": sorted(entry["fields"]), "sections": sorted(entry["sections"]),
                    "supersede": (["status", "state", "superseded_by"] if typed else ["state", "superseded_by"]),
                    "says": (f"mint a {entry['type']} {mint_title(entry) or ''} with supersedes: {entry['old']}; "
                             f"archive {entry['old']} ({'status and state' if typed else 'state'}) with superseded_by "
                             f"the new uid").replace("  ", " ")})
    return out


def plan(root, manifest) -> dict:
    """AC10: `plan <conversion-manifest>`. The batch validated whole against the Studio, and what apply will do.
    It writes nothing and mints nothing."""
    validated = validate(root, manifest)
    unusable = validated.get("unusable")
    if unusable:
        code, cause = unusable
        return refused("plan", code, cause, "Rebuild the index (python3 vault/tools/tropo-rebuild-index.py --apply), "
                       "then plan again.")
    if validated["refusals"]:
        return dict(refused("plan", "manifest-refused",
                            f"The manifest is refused at {len(validated['refusals'])} place(s); nothing was written and "
                            f"no uid was minted.", "Correct each entry named and plan again.",
                            refusals=validated["refusals"]),
                    run=(validated["batch"] or {}).get("run"), manifest_sha256=validated["sha256"],
                    minted=[], written=[])
    return {"command": "plan", "status": "PLAN", "refusal": None, "run": validated["batch"]["run"],
            "executive": validated["batch"]["executive"], "scope": validated["batch"]["scope"],
            "manifest_sha256": validated["sha256"], "entries": _actions(validated), "cases": validated["cases"],
            "minted": [], "written": [], "repoint": repoint_preview(root, [e["old"] for e in validated["entries"]]),
            "note": ("A plan writes nothing and mints nothing. apply mints each new record through the typed minter "
                     "after the whole plan passes.")}


# ==== THE SURFACES =============================================================================================
#: Never walked: git's own store (git history is a protected carrier: never rewritten) and build caches.
SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", ".pytest_cache"})
#: The conversion's journals and receipts (Studio state).
RUNS_REL = ".tropo-studio/conversion-runs"
#: The derived index surfaces and their seals, written only by the sealed writer and read through the index edges.
DERIVED_PREFIXES = ("vault/00-", ".tropo-studio/locks/", ".tropo-studio/shards/", "00-tropo-nav/")
DERIVED_FILES = frozenset({".tropo-studio/dirty-counter.json", ".tropo-studio/gardener-wall-clock.json",
                           "vault/capsules/mint-registry.json"})
#: Append-only event streams and lists (protected carriers).
EVENT_STREAM_PREFIXES = ("vault/events/", ".tropo-studio/tool-log/")
LIST_PREFIXES = ("vault/lists/",)


def _git_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def git_files(root) -> Optional[list]:
    """The files git tracks under `root` and the untracked files it does not ignore, relative to `root`; None when
    `root` is not in a git work tree or git cannot answer."""
    try:
        proc = subprocess.run(["git", "--no-optional-locks", "-C", str(root), "ls-files", "-z", "--cached", "--others",
                               "--exclude-standard"], capture_output=True, env=_git_env(), timeout=300)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return sorted({name for name in proc.stdout.decode("utf-8", "surrogateescape").split("\0") if name})


def studio_files(root) -> list:
    """THE SURFACES a conversion promises, as relative paths: in a git work tree, every file git tracks and every
    untracked file it does not ignore (governed files at any depth, frontmatter and body, agents, boards, docs,
    and the nested and non-markdown text files); elsewhere every file on disk. Never .git or a build cache."""
    root = Path(root)
    names = git_files(root)
    if names is None:
        names = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            base = Path(dirpath).relative_to(root)
            names += [(base / name).as_posix() for name in filenames]
    out = []
    for name in sorted(set(names)):
        if set(name.split("/")) & SKIP_DIRS:
            continue
        path = root / name
        if path.is_file() and not path.is_symlink():
            out.append(name)
    return out


def read_text(root, rel) -> Optional[str]:
    """A file's text, or None when it is binary or not UTF-8 (a text surface only)."""
    try:
        data = (Path(root) / rel).read_bytes()
    except OSError:
        return None
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def is_derived(rel: str) -> bool:
    return rel in DERIVED_FILES or rel.startswith(DERIVED_PREFIXES)


# ---- a file's frontmatter, as positions ------------------------------------------------------------------
#: libyaml's safe loader when PyYAML has it (its marks are character offsets, as the pure loader's are).
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class FileView:
    """One text file: its text, its frontmatter mapping (or None), and where each frontmatter scalar sits, so an
    occurrence is placed at a key path (`('facts', 0, 'source')`), in frontmatter text (a comment) or in the body."""

    def __init__(self, rel: str, text: str):
        self.rel, self.text = rel, text
        self.fm, self.fm_start, self.fm_end, self.scalars = None, 0, 0, []
        if not text.startswith("---\n"):
            return
        split = governed_path.split_frontmatter(text)
        if split is None or text[4:4 + len(split.body)] != split.body:
            return
        self.fm_start, self.fm_end = 4, 4 + len(split.body)
        try:
            node = yaml.compose(split.body, Loader=_LOADER)
            fm = yaml.load(split.body, Loader=_LOADER)
        except yaml.YAMLError:
            return
        self.fm = fm if isinstance(fm, dict) else None
        if node is not None:
            self._walk(node, ())
        self.scalars.sort()

    def _walk(self, node, path: tuple) -> None:
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                self.scalars.append((self.fm_start + key.start_mark.index, self.fm_start + key.end_mark.index,
                                     path + (str(key.value), "<key>")))
                self._walk(value, path + (str(key.value),))
        elif isinstance(node, yaml.SequenceNode):
            for index, item in enumerate(node.value):
                self._walk(item, path + (index,))
        elif isinstance(node, yaml.ScalarNode):
            self.scalars.append((self.fm_start + node.start_mark.index, self.fm_start + node.end_mark.index, path))

    @property
    def uid(self) -> Optional[str]:
        value = (self.fm or {}).get("uid")
        return str(value).strip() if value is not None else None

    @property
    def type(self) -> Optional[str]:
        value = (self.fm or {}).get("type")
        return str(value) if value is not None else None

    def where(self, offset: int) -> tuple:
        """('frontmatter', key path), ('frontmatter-text',) or ('body',) for a character offset."""
        if self.fm_start <= offset < self.fm_end:
            for start, end, path in self.scalars:
                if start <= offset < end:
                    return ("frontmatter", path)
            return ("frontmatter-text",)
        return ("body",)

    def line(self, offset: int) -> int:
        return self.text.count("\n", 0, offset) + 1


def provenance_citations(fm) -> set:
    """Every uid a record's provenance fields cite (its sources and evidence)."""
    out = set()
    for path, text in _authored_strings(fm if isinstance(fm, dict) else {}):
        if is_provenance(path) and governed_path.is_governed_uid_shape(text.strip()):
            out.add(text.strip())
    return out


# ==== THE ONE RETAINED-EXCEPTION POLICY (AC10) ================================================================
#: Why an occurrence of an old uid is never rewritten, and reported as retained. These are exactly AC10's (a)
#: to (d); anything else is a mutable reference, which repoint() rewrites and verify() reports when it is left.
RETAINED = {
    "identity": "(a) the record's own uid line, the archived original's file name, or a supersedes or "
                "superseded_by line",
    "run-record": "(b) the conversion journal and receipt",
    "locked-carrier": "(c) a locked record (a locked spec or any record whose lock is recorded)",
    "event-stream": "(c) an append-only event stream",
    "list": "(c) a list's rows or its record",
    "sealed": "(c) a sealed index surface or its seal (written only by the sealed writer; read through its edges)",
    "evidence-reference": "(d) a provenance field citing the record as evidence",
    "evidence-record": "(d) the content of a source or evidence record, which keeps citing what it cited",
}


# ---- (c) the protected carriers, each bound to its producer, at its home and under its name -------------------
#: Argus A215's table (B4 conversion gate, evt 3023: protected-carriers-table.md beside his gate evidence), within
#: AC10 (c), the spec's words unchanged. A file is a protected carrier ONLY where the tool that writes it, or the
#: capsule that governs it, says it is only appended to, written once, or sealed by a recorded hash, and only at the
#: home and under the name that producer uses. There are no shape rules: no "any .jsonl", no "any folder ending
#: -runs", no "any transfers/". A customer's own log, the mutable state of a run that is not archived (run.state.json,
#: run-index.json, definition.md, context.md, artifacts/, continuation/ but for its first recovery packet), any other
#: file in a transfers/ folder, and a copy at another depth are mutable references, which re-point rewrites as AC10
#: promises. The event-stream and list reasons above stay for their folders and are asked first. A path is the
#: Studio-relative, '/'-separated path studio_files() walks; `<x>` is one path segment. Two rows need more than the
#: path, through PolicyContext: row 3 reads an agent's own lineage once; row 2c learns the archived run folders from
#: the governed run records scan() already reads (Argus A215's correction, evt 3042, at Metis's 1815).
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
RETAINED.update(CARRIER_REASONS)
#: Row 1f's home: tropo-import-walker.JOURNAL_RELPATH. The walker is a tool, loaded only by path, so the value is
#: written here and a test reads the walker's own assignment and holds the two equal.
RECONCILER_JOURNAL_REL = ".tropo-studio/reconciler/journal.jsonl"
#: Row 1g's name: the log lib/orient_usage._log_path opens O_APPEND (a literal there; it names no constant).
LIBRARIAN_LOG_NAME = "librarian-log.jsonl"
#: Rows 2a to 2d: a run folder is one segment directly under one of these homes.
RUN_FOLDER_HOMES = ("vault/pipeline-runs", "vault/loop-runs", "playbook-runs")
#: Row 2d's name: tropo-compact-continue.RECOVERY_PACKET_FIRST, in `playbook-runs/<run>/continuation/`. The tool loads
#: only by path, so the value is written here and a test reads the tool's own assignment and holds the two equal.
RECOVERY_PACKET_FIRST_NAME = "recovery-packet-first.json"
#: Row 2a's rollover segment, as its one writer names it: 9e7003b1.append_event's f"run-{next_n:03d}.jsonl", next_n
#: counting from 2 (the first segment is run.jsonl). Its reader, current_jsonl_path, takes whatever run-index.json lists.
RUN_JOURNAL_ROLLOVER = re.compile(r"run-(?:00[2-9]|0[1-9][0-9]|[1-9][0-9]{2,})\.jsonl")
#: Row 4's name: lib/memory_fold's snapshot, f"agent-memory-pre-{gen}-fold-{seq}.md", seq counting from 1.
FOLD_SNAPSHOT_NAME = re.compile(r"agent-memory-pre-[^/]+-fold-[1-9][0-9]*\.md")
#: Row 6's four folders under vault/updates/ (its AGENTS.md: every write goes through the apply-update playbook).
UPDATE_APPLY_FOLDERS = ("pending", "applied", "failed", "receipts")


def _segments(rel: str) -> list:
    return rel.split("/")


def _agent_capsule(parts: list) -> bool:
    """`agents/<agent>/.tropo-capsule/...`: the path's first three segments."""
    return len(parts) > 3 and parts[0] == "agents" and parts[2] == ".tropo-capsule"


def is_lineage_log(rel: str, ctx) -> bool:
    """1a `agents/<agent>/lineage.jsonl`: tropo-lineage.py, "Append a line, read a line. Nothing else."."""
    parts = _segments(rel)
    return len(parts) == 3 and parts[0] == "agents" and parts[2] == "lineage.jsonl"


def is_memory_log(rel: str, ctx) -> bool:
    """1b a file directly in `agents/<agent>/.tropo-capsule/memory/` or `.tropo-studio/memory/` whose name
    lib/memory_surfaces.is_log_name accepts: "Append-only mid-session; never boot-read, at either scope."."""
    parts = _segments(rel)
    home = (len(parts) == 5 and _agent_capsule(parts) and parts[3] == "memory") or \
        (len(parts) == 3 and parts[0] == ".tropo-studio" and parts[1] == "memory")
    return home and memory_surfaces.is_log_name(parts[-1])


def is_fold_receipts(rel: str, ctx) -> bool:
    """1c `agents/<agent>/.tropo-capsule/memory/` + lib/fold_receipts.RECEIPTS_NAME: "one append-only receipt file
    per agent" (the memory capsule)."""
    parts = _segments(rel)
    return len(parts) == 5 and _agent_capsule(parts) and parts[3] == "memory" and parts[4] == fold_receipts.RECEIPTS_NAME


def is_ops_log_shard(rel: str, ctx) -> bool:
    """1d `vault/studio-ops/logs/<writer>.jsonl` (lib/ops_log.LOGS_REL): "A writer appends ONLY to its own shard"."""
    folder, _, name = rel.rpartition("/")
    return folder == ops_log.LOGS_REL.as_posix() and name.endswith(".jsonl") and len(name) > len(".jsonl")


def is_update_history(rel: str, ctx) -> bool:
    """1e `vault/updates/update-history.jsonl`: "one JSON line per applied-or-failed update (append-only)"."""
    return rel == "vault/updates/update-history.jsonl"


def is_reconciler_journal(rel: str, ctx) -> bool:
    """1f `.tropo-studio/reconciler/journal.jsonl` (tropo-import-walker.JOURNAL_RELPATH): its only writer opens it
    for append (producer code, no stated never-edit rule; Metis may strike this row)."""
    return rel == RECONCILER_JOURNAL_REL


def is_librarian_log(rel: str, ctx) -> bool:
    """1g `agents/<agent>/.tropo-capsule/librarian-log.jsonl` and `.tropo-studio/cache/orient/<principal>/
    librarian-log.jsonl`: its only writer opens it O_APPEND (producer code only; Metis may strike this row)."""
    parts = _segments(rel)
    return (len(parts) == 4 and _agent_capsule(parts) and parts[3] == LIBRARIAN_LOG_NAME) or \
        (len(parts) == 5 and parts[:3] == [".tropo-studio", "cache", "orient"] and parts[4] == LIBRARIAN_LOG_NAME)


def _run_folder_file(rel: str) -> Optional[str]:
    """The file's name when `rel` sits directly in a run folder (`<home>/<run>/<name>`), else None."""
    for home in RUN_FOLDER_HOMES:
        if rel.startswith(home + "/"):
            rest = _segments(rel[len(home) + 1:])
            return rest[1] if len(rest) == 2 else None
    return None


def is_run_journal(rel: str, ctx) -> bool:
    """2a `run.jsonl` and its rollover segment directly in a run folder: "Append-only structured event log." and "Do
    not edit prior run.jsonl entries." (the pipeline-run capsule; the loop-run and playbook-run capsules alike)."""
    name = _run_folder_file(rel)
    return name is not None and (name == "run.jsonl" or RUN_JOURNAL_ROLLOVER.fullmatch(name) is not None)


def is_run_thread(rel: str, ctx) -> bool:
    """2b `thread.md` directly in a run folder: "thread.md is conventionally append-only." (the pipeline-run capsule;
    the one hedged row, kept at Metis's review)."""
    return _run_folder_file(rel) == "thread.md"


def _run_folder(rel: str) -> Optional[str]:
    """The run folder (`<home>/<run>`) a file sits in, at any depth below it, else None."""
    for home in RUN_FOLDER_HOMES:
        if rel.startswith(home + "/"):
            rest = _segments(rel[len(home) + 1:])
            return f"{home}/{rest[0]}" if len(rest) >= 2 else None
    return None


#: Row 2c: the record types whose capsules say an archived run's folder is read-only (Rule 5 of each).
ARCHIVED_RUN_RECORD_TYPES = frozenset({"pipeline-run", "playbook-run"})
#: Row 2c: where the Studio's own name is declared (`entity_name`): an older run_folder carries it in front.
STUDIO_IDENTITY_REL = ".tropo/studio-identity.md"


def studio_name(root) -> Optional[str]:
    """The Studio's own name, `entity_name` in .tropo/studio-identity.md (this Studio's is argo-os), or None."""
    rec = read_record(root, STUDIO_IDENTITY_REL) if root is not None else None
    name = rec["fm"].get("entity_name") if rec is not None and isinstance(rec.get("fm"), dict) else None
    return str(name).strip() or None if name is not None else None


def archived_run_folder(rel: str, fm, studio: Optional[str] = None) -> Optional[str]:
    """Row 2c: the run folder a governed record says is archived, or None. The record is a pipeline-run or a
    playbook-run (ARCHIVED_RUN_RECORD_TYPES) with `state: archived`, and its folder is (1) the `run_folder` it names,
    relative to the Studio root (the shape the runtime writes today, 9e7003b1.py: a vault entry, the folder's
    definition.md only "See vault entry"), with a leading `<the Studio's own name>/` dropped; or (2) when it names
    none and is itself a run folder's `definition.md` (the older shape the pipeline-run capsule keeps valid), the
    folder it sits in. Only a folder one segment under a run home counts. An activation record or a loop run is not
    covered (no source says its folder is immutable once archived)."""
    if not isinstance(fm, dict) or str(fm.get("type") or "") not in ARCHIVED_RUN_RECORD_TYPES \
            or str(fm.get("state") or "").strip() != "archived":
        return None
    named = fm.get("run_folder")
    if isinstance(named, str) and named.strip():
        folder = named.strip().strip("/")
        if studio and folder.startswith(studio + "/"):
            folder = folder[len(studio) + 1:]
    elif rel.endswith("/definition.md"):
        folder = rel[:-len("/definition.md")]
    else:
        return None
    return folder if _run_folder(folder + "/definition.md") == folder else None


def is_archived_run_file(rel: str, ctx) -> bool:
    """2c every file in an archived run's folder: "Archived runs are read-only. Post-archival, all files in the run
    folder are immutable." (the pipeline-run capsule; the playbook-run capsule: "once `state: archived`, no further
    writes"). The archived folders are those archived_run_folder reads from the governed run records scan() already
    reads (PolicyContext.archived_runs): no registry, no extra pass. A run whose record is active, or that has none
    (a pointer definition.md, or one that cannot be parsed, is no record), keeps its files mutable."""
    folder = _run_folder(rel)
    return folder is not None and folder in ctx.archived_runs


def is_first_recovery_packet(rel: str, ctx) -> bool:
    """2d `playbook-runs/<run>/continuation/` + tropo-compact-continue.RECOVERY_PACKET_FIRST: "written ONCE and never
    again"; "create-only: a later run must not be able to quietly improve the packet"."""
    parts = _segments(rel)
    return len(parts) == 4 and parts[0] == "playbook-runs" and parts[2] == "continuation" and \
        parts[3] == RECOVERY_PACKET_FIRST_NAME


def is_handover_letter(rel: str, ctx) -> bool:
    """3 `agents/<agent>/transfers/<GEN>.md`, where <GEN> is a generation that agent's own lineage.jsonl holds (its
    rows carry `gen`): tropo-lineage.py writes the letter to `transfers/{gen}.md`, "the destination slot is create-only
    because a letter cannot be reconstructed". Any other name in that folder (AGENTS.md, README.md, <GEN>.receipts.md,
    <GEN>.practice.jsonl, a name no generation holds) and a transfers/ folder anywhere else stay mutable."""
    parts = _segments(rel)
    return len(parts) == 4 and parts[0] == "agents" and parts[2] == "transfers" and parts[3].endswith(".md") and \
        parts[3][:-len(".md")] in ctx.generations(parts[1])


def is_fold_snapshot(rel: str, ctx) -> bool:
    """4 `agents/<agent>/.tropo-capsule/memory/history/agent-memory-pre-<GEN>-fold-<seq>.md`: written create-only by
    the fold's `begin`, its sha256 recorded and checked by `publish` (the memory capsule; lib/memory_fold, O_EXCL)."""
    parts = _segments(rel)
    return len(parts) == 6 and _agent_capsule(parts) and parts[3:5] == ["memory", "history"] and \
        FOLD_SNAPSHOT_NAME.fullmatch(parts[5]) is not None


def is_boot_baseline(rel: str, ctx) -> bool:
    """5 `agents/<agent>/.tropo-capsule/boot-baselines/<GEN>.json`: "A baseline is written once, at a retirement, and
    never again" (lib/orient_boot_current, opened 'xb'; the successor's boot checks its sha256 against the lineage)."""
    parts = _segments(rel)
    return len(parts) == 5 and _agent_capsule(parts) and parts[3] == "boot-baselines" and \
        parts[4].endswith(".json") and len(parts[4]) > len(".json")


def is_update_apply_record(rel: str, ctx) -> bool:
    """6 every file under `vault/updates/{pending,applied,failed,receipts}/`: every write goes through the apply-update
    playbook; applied and failed are never deleted; a receipt holds the pre/post hash manifest of user substrate."""
    parts = _segments(rel)
    return len(parts) >= 4 and parts[0] == "vault" and parts[1] == "updates" and parts[2] in UPDATE_APPLY_FOLDERS


#: THE PROTECTED-CARRIER TABLE: (row, RETAINED key, the predicate), one line per row, in the table's order. Dropping a
#: row is deleting its line (and its predicate, its fixture pair, its pair test and its control); nothing else moves.
PROTECTED_CARRIERS = (
    ("1a", "append-only-log", is_lineage_log),
    ("1b", "append-only-log", is_memory_log),
    ("1c", "append-only-log", is_fold_receipts),
    ("1d", "append-only-log", is_ops_log_shard),
    ("1e", "append-only-log", is_update_history),
    ("1f", "append-only-log", is_reconciler_journal),
    ("1g", "append-only-log", is_librarian_log),
    ("2a", "run-journal", is_run_journal),
    ("2b", "run-journal", is_run_thread),
    ("2c", "archived-run", is_archived_run_file),
    ("2d", "first-recovery-packet", is_first_recovery_packet),
    ("3", "handover-letter", is_handover_letter),
    ("4", "fold-snapshot", is_fold_snapshot),
    ("5", "boot-baseline", is_boot_baseline),
    ("6", "update-apply-record", is_update_apply_record),
)


def protected_carrier(rel: str, ctx) -> Optional[str]:
    """The RETAINED key of the first PROTECTED_CARRIERS row whose predicate accepts `rel` (with the Studio's
    PolicyContext for the rows that read a file of it), or None."""
    for _row, key, accepts in PROTECTED_CARRIERS:
        if accepts(rel, ctx):
            return key
    return None


#: Records that are originals by type: an imported artifact and its extracted text.
IMPORT_ORIGINAL_TYPES = frozenset({"external-artifact", "working-copy"})
#: The typed claim records: a claim cited as a source is still a claim, and its references follow a conversion.
CLAIM_TYPES = frozenset({"person", "company", "interaction", "task"})


class PolicyContext:
    """What the policy needs to know of the Studio: the uids some provenance field cites (evidence records) and the
    run folders an archived run record names (carrier row 2c), both learnt by scan() from the governed records it
    already reads; and, read once and only when a path asks, the generations an agent's own lineage holds (row 3)."""

    def __init__(self, evidence_uids=(), root=None, archived_runs=()):
        self.evidence_uids = frozenset(evidence_uids)
        self.root = Path(root) if root is not None else None
        self.archived_runs = frozenset(archived_runs)
        self._generations: dict = {}

    def generations(self, agent: str) -> frozenset:
        """The `gen` of every row of `agents/<agent>/lineage.jsonl` (the rows tropo-lineage.py appends). A line that
        is not a JSON object with a `gen` is skipped; a missing or unreadable lineage holds no generation."""
        if agent not in self._generations:
            gens = set()
            try:
                lines = (self.root / "agents" / agent / "lineage.jsonl").read_text(encoding="utf-8").splitlines() \
                    if self.root is not None else []
            except (OSError, UnicodeError):
                lines = []
            for line in lines:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("gen"), str) and row["gen"].strip():
                    gens.add(row["gen"].strip())
            self._generations[agent] = frozenset(gens)
        return self._generations[agent]


def _locked(fm: dict) -> bool:
    return str(fm.get("status") or "") == "locked" or bool(fm.get("locked_by")) or bool(fm.get("locked_at"))


def retained_reason(ctx: PolicyContext, view: FileView, uid: str, where: tuple) -> Optional[str]:
    """THE ONE retained-exception policy, used by repoint() to decide what it may rewrite and by verify() to decide
    what a remaining occurrence is: the RETAINED key of an occurrence of the old uid `uid` at `where` in `view`, or
    None when it is a mutable reference."""
    rel, fm = view.rel, view.fm if isinstance(view.fm, dict) else {}
    if where[0] == "filename":
        return "identity" if view.uid == uid else None
    if view.uid == uid and where[0] in ("frontmatter", "frontmatter-text"):
        return "identity"           # the archived original naming itself: its uid line (and a person's own principal)
    if where[0] == "frontmatter":
        path = where[1]
        if path and path[0] in ("supersedes", "superseded_by"):
            return "identity"
    if rel == RUNS_REL or rel.startswith(RUNS_REL + "/"):
        return "run-record"
    if is_derived(rel):
        return "sealed"
    if rel.startswith(EVENT_STREAM_PREFIXES):
        return "event-stream"
    if rel.startswith(LIST_PREFIXES) or view.type == "list":
        return "list"
    carrier = protected_carrier(rel, ctx)
    if carrier is not None:
        return carrier
    if fm and _locked(fm):
        return "locked-carrier"
    if fm and (view.type in IMPORT_ORIGINAL_TYPES or fm.get("surfaced_by")
               or (view.uid in ctx.evidence_uids and view.type not in CLAIM_TYPES)):
        return "evidence-record"
    if where[0] == "frontmatter" and is_provenance(where[1]):
        return "evidence-reference"
    return None


# ---- scanning the surfaces for occurrences ----------------------------------------------------------------
def scan(root, files: list, olds) -> tuple:
    """(views of the files that hold an old uid as a token, PolicyContext) over `files`: one read of each file;
    the evidence uids are read from every governed file's provenance fields on the way, and the archived run folders
    (carrier row 2c) from every governed run record's type, state and run_folder (a record that could be one is
    parsed; nothing else is read for it but the Studio's own name)."""
    pattern = token_pattern(olds)
    views, evidence, archived = [], set(), set()
    studio = studio_name(root)
    for rel in files:
        text = read_text(root, rel)
        if text is None:
            continue
        holds = pattern.search(text) is not None
        run_record = "archived" in text and any(kind in text for kind in ARCHIVED_RUN_RECORD_TYPES)
        if text.startswith("---\n") and (holds or run_record or "source" in text or "surfaced_by" in text):
            view = FileView(rel, text)
            evidence |= provenance_citations(view.fm)
            folder = archived_run_folder(rel, view.fm, studio) if run_record else None
            if folder is not None:
                archived.add(folder)
            if holds:
                views.append(view)
        elif holds:
            views.append(FileView(rel, text))
    return views, PolicyContext(evidence, root, archived)


def occurrences(ctx: PolicyContext, view: FileView, pattern) -> list:
    """Every occurrence of an old uid in a file, each with its place, its line and the policy's reason (None:
    mutable) and that reason's text (RETAINED), so a retained occurrence is reported in words a person reads."""
    out = []
    for match in pattern.finditer(view.text):
        where = view.where(match.start())
        reason = retained_reason(ctx, view, match.group(0), where)
        out.append({"path": view.rel, "line": view.line(match.start()), "uid": match.group(0),
                    "start": match.start(), "end": match.end(), "where": where[0],
                    "key": ".".join(str(p) for p in where[1]) if len(where) > 1 else None,
                    "reason": reason, "reason_text": RETAINED.get(reason)})
    return out


def filename_occurrences(ctx: PolicyContext, root, files: list, olds) -> list:
    """A file named with an old uid: the archived original's own file name is identity; any other is missed."""
    pattern, out = token_pattern(olds), []
    for rel in files:
        match = pattern.search(Path(rel).name)
        if match:
            text = read_text(root, rel)
            view = FileView(rel, text) if text is not None else FileView(rel, "")
            reason = retained_reason(ctx, view, match.group(0), ("filename",))
            out.append({"path": rel, "line": 0, "uid": match.group(0), "where": "filename", "key": None,
                        "reason": reason, "reason_text": RETAINED.get(reason)})
    return out


def repoint_preview(root, olds) -> dict:
    """Plan's reading of the re-point: the files and references it would rewrite and those it retains, by
    the one policy, over the same surfaces, each retained reason with its text. Writes nothing."""
    olds = [o for o in olds if o]
    if not olds:
        return {"files": 0, "references": 0, "retained": 0, "by_file": {}, "retained_by_reason": {},
                "retained_reasons": {}}
    views, ctx = scan(root, studio_files(root), olds)
    pattern = token_pattern(olds)
    by_file, retained, texts = {}, {}, {}
    for view in views:
        for occ in occurrences(ctx, view, pattern):
            if occ["reason"] is None:
                by_file[view.rel] = by_file.get(view.rel, 0) + 1
            else:
                retained[occ["reason"]] = retained.get(occ["reason"], 0) + 1
                texts[occ["reason"]] = occ["reason_text"]
    return {"files": len(by_file), "references": sum(by_file.values()), "retained": sum(retained.values()),
            "by_file": dict(sorted(by_file.items())), "retained_by_reason": dict(sorted(retained.items())),
            "retained_reasons": dict(sorted(texts.items()))}


# ==== RE-POINT ================================================================================================
def _link_target(text: str, end: int) -> Optional[int]:
    """When the uid ending at `end` is the name of a markdown file in a link target (`...<uid>.md`), the offset the
    target starts at; else None."""
    if text[end:end + 3] != ".md" or (end + 3 < len(text) and (text[end + 3].isalnum() or text[end + 3] == "_")):
        return None
    start = end
    while start > 0 and text[start - 1] not in " \t\n()[]<>\"'`|":
        start -= 1
    return start


def _new_target(root, rel: str, target: str, old_rel: Optional[str], new_rel: str) -> str:
    """The link target that names the new record from `rel`: the relative path to it when the target named the
    old record's file, else the target's own folder with the new file's name."""
    folder = (Path(root) / rel).parent
    if old_rel is not None:
        resolved = os.path.normpath(str(folder / target))
        if resolved == os.path.normpath(str(Path(root) / old_rel)):
            return Path(os.path.relpath(str(Path(root) / new_rel), str(folder))).as_posix()
    head = target.rsplit("/", 1)[0] + "/" if "/" in target else ""
    return head + Path(new_rel).name


def rewritten(root, ctx: PolicyContext, view: FileView, mapping: dict, old_paths: dict, new_paths: dict) -> tuple:
    """(new text, the mutable occurrences rewritten, the retained ones) of one file. A raw global replacement is
    never the rule: each occurrence is placed and asked of the policy; a link to the old record's file becomes a
    link to the new record's file."""
    pattern = token_pattern(mapping)
    edits, done, kept = [], [], []
    for occ in occurrences(ctx, view, pattern):
        if occ["reason"] is not None:
            kept.append(occ)
            continue
        new = mapping[occ["uid"]]
        start = _link_target(view.text, occ["end"])
        if start is not None:
            target = view.text[start:occ["end"] + 3]
            edits.append((start, occ["end"] + 3, _new_target(root, view.rel, target, old_paths.get(occ["uid"]),
                                                             new_paths[occ["uid"]])))
        else:
            edits.append((occ["start"], occ["end"], new))
        done.append(occ)
    text = view.text
    for start, end, value in sorted(edits, reverse=True):
        text = text[:start] + value + text[end:]
    return text, done, kept


class ConversionFailure(Exception):
    """A step of apply could not be done; apply stops at the first and restores (AC11)."""

    def __init__(self, code: str, cause: str):
        super().__init__(cause)
        self.code, self.cause = code, cause


def _check_still_a_record(before: FileView, text: str) -> None:
    if before.fm is None:
        return
    after = FileView(before.rel, text)
    if after.fm is None or after.uid != before.uid:
        raise ConversionFailure("repoint-broke-a-record",
                                f"re-pointing {before.rel} would leave its frontmatter unreadable or change its uid")


def repoint(root, mapping: dict, old_paths: dict, new_paths: dict, *, write=None) -> dict:
    """RE-POINT (AC10): every mutable reference to an old uid, across every surface studio_files() walks (not an
    index edge, not a flat glob), rewritten to the new uid by the one policy; every retained occurrence reported.
    `write(rel, old_bytes, new_bytes)` writes one file (apply's journaled writer); None writes nothing (a dry run)."""
    files = studio_files(root)
    views, ctx = scan(root, files, mapping)
    changed, retained = {}, []
    for view in views:
        text, done, kept = rewritten(root, ctx, view, mapping, old_paths, new_paths)
        retained += kept
        if done:
            _check_still_a_record(view, text)
            changed[view.rel] = done
            if write is not None:
                write(view.rel, view.text.encode("utf-8"), text.encode("utf-8"))
    return {"changed": changed, "retained": retained, "files_walked": len(files), "context": ctx}


# ==== MINT, FILL, SUPERSEDE ======================================================================================
def _atomic_write(path: Path, data: bytes) -> None:
    curation._atomic_write(path, data)


_MINTERS: dict = {}


def _minter(root):
    """The Studio's own typed minter (`vault/tools/tropo-mint-id.py` under `root`), loaded in process once per path,
    registered in sys.modules first, as tropo-roadmap.py's `_load_tool` loads it for the same seam."""
    path = (Path(root) / "vault" / "tools" / "tropo-mint-id.py").resolve()
    if str(path) not in _MINTERS:
        name = f"_route2_minter_{abs(hash(str(path)))}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"the typed minter cannot be loaded from {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        _MINTERS[str(path)] = module
    return _MINTERS[str(path)]


class _BirthUnverified(RuntimeError):
    """The sealed writer said success without running the birth's row verification: the transaction committed."""


def mint_one(root, entry: dict, executive: str, *, journal: Optional["Journal"] = None) -> tuple:
    """(uid, relative path): one new record born through the Studio's own typed minter, IN PROCESS (task
    f01575d7f205, Metis G153's 1917), so the run knows the bytes it bore. The minter's seam `prepare_birth` runs
    every birth check and stamps the bytes without persisting anything, with exactly the arguments the minter's CLI
    gave `mint_file` when this ran it as `tropo-mint-id.py --type <type> --author <executive> [--title …]` from the
    Studio root: the type, the author, the title only when the type's template takes one (stripped, as the CLI
    does), the activation from TROPO_ACTIVATION_UID (the CLI's own fallback when no --activation-uid is given), and
    the Studio root RESOLVED (the CLI reached its own real location from __file__, and the seam refuses a root whose
    last component is a link: a Studio named through a link converts as before the cure, job 14). The journal's
    paths are taken against the same resolved root and joined to the root the caller named. The journal enrols the birth with
    `born`, the sha256 of those prepared bytes, BEFORE anything is written (`Journal.prepared`); then the bytes are
    persisted with the birth's row in one sealed-writer transaction (`_persist_birth`). Every refusal, the minter's
    or the sealed writer's, is `mint-failed` in their own words. A file already at the birth's path is not the run's:
    it is refused before persisting, never enrolled and never removed."""
    root = Path(root)
    try:
        minter = _minter(root)
        title = mint_title(entry) if needs_title(root, entry["type"]) else None
        prepared = minter.prepare_birth(entry["type"], author=executive, title=(title.strip() or None) if title else None,
                                        activation_uid=os.environ.get("TROPO_ACTIVATION_UID") or None, studio_root=root.resolve())
    except Exception as exc:  # noqa: BLE001 -- every refusal of the minter's own checks, in its own words
        raise ConversionFailure("mint-failed", f"the typed minter did not mint the {entry['type']} of entry "
                                f"{entry['entry']} ({type(exc).__name__}: {str(exc).strip()[-300:]})") from None
    try:
        rel = Path(prepared.path).relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = None
    if prepared.is_capsule or rel is None or not governed_path.is_governed_uid_shape(prepared.uid):
        raise ConversionFailure("mint-failed", f"the typed minter prepared the {entry['type']} of entry {entry['entry']} "
                                f"as {prepared.path}, which is not a record a conversion can bear (a Studio capsule, or "
                                f"outside the Studio); nothing was written")
    if os.path.lexists(prepared.path):
        raise ConversionFailure("mint-collision", f"{rel} is already there: it is not the run's birth, so the "
                                f"conversion neither writes nor removes it")
    if journal is not None:
        journal.prepared(rel, hashlib.sha256(prepared.text.encode("utf-8")).hexdigest())
    try:
        _persist_birth(minter, prepared)
    except _BirthUnverified as exc:
        if journal is not None:
            journal.created(rel, prepared.uid, entry["entry"])   # committed: its file and row are the run's to remove
        raise ConversionFailure("mint-failed", f"the typed minter's transaction for the {entry['type']} of entry "
                                f"{entry['entry']} committed without its row verification ({exc})") from None
    except Exception as exc:  # noqa: BLE001 -- the sealed writer's refusal, in its own words
        raise ConversionFailure("mint-failed", f"the typed minter did not mint the {entry['type']} of entry "
                                f"{entry['entry']} ({type(exc).__name__}: {str(exc).strip()[-300:]})") from None
    return prepared.uid, rel


def _persist_birth(minter, prepared) -> None:
    """A prepared birth persisted with its row in ONE sealed-writer transaction, exactly as the minter's `mint_file`
    persists a non-capsule canonical birth: `freshen_many` with the prepared bytes as `source_replacements`,
    `require_absent_sources` (a file already at the path is never overwritten), `reconcile_unrelated_mounts`, and
    `post_write_verify` running the minter's own `_verify_minted_index_row`, through the minter's own
    `_load_rebuild_index`. A refusal leaves the source and every derived surface unchanged (the transaction's own
    rollback), and is raised in the sealed writer's words. Only the retry loop and its diagnostics are COPIED, from
    tropo-mint-id.py `mint_file` (its non-capsule branch, about lines 1995 to 2050 at this writing), and THIS COPY
    MUST FOLLOW THAT ONE: four attempts on a concurrent writer's contention, 0.05 s times the attempt between them,
    the no-index hint, the refusal sentence. mint_file's reconciliation print is not copied (this library prints
    nothing); its release page for a release plan is made the same way, by the minter's own function."""
    root, uid, out_path, type_name = prepared.studio_root, prepared.uid, prepared.path, prepared.type_name
    freshener = minter._load_rebuild_index(root)
    diagnostic = ""
    verified = []

    def verify_birth() -> None:
        minter._verify_minted_index_row(root, uid, out_path, type_name)
        verified.append(True)

    for attempt in range(4):                                    # --- copied from mint_file: it must follow it ---
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = freshener.freshen_many(
                (uid,),
                root,
                source_replacements={out_path: prepared.text.encode("utf-8")},
                require_absent_sources=(out_path,),
                reconcile_unrelated_mounts=True,
                post_write_verify=verify_birth,
            )
        diagnostic = (stderr.getvalue() or stdout.getvalue()).strip()
        transient_contention = (
            "changed outside the owned projections" in diagnostic
            or "source inventory incomplete" in diagnostic
        )
        if code == 0 or not transient_contention or attempt == 3:
            break
        time.sleep(0.05 * (attempt + 1))
    if code != 0:
        current_index = root / "vault/00-index.jsonl"
        missing_current = (
            "REFUSAL: required current + archive union surface "
            f"{current_index} is missing"
        )
        if missing_current in diagnostic and not os.path.lexists(current_index):
            diagnostic += (
                "\nThis Studio has no index yet. Run: "
                "python3 vault/tools/tropo-rebuild-index.py --apply --vault-path ."
                "\nThen re-run your mint."
            )
        raise RuntimeError(
            "mint transaction refused; canonical source and all derived "
            f"surfaces remain unchanged"
            + (f": {diagnostic}" if diagnostic else "")
        )                                                       # --- end of the copy ---
    if not verified:
        raise _BirthUnverified("freshener returned success without transactional identity verification")
    if type_name == "release-plan":
        minter._create_release_page(root, uid)


def _fill_sections(text: str, sections: dict) -> str:
    """The template's own `## <heading>` sections given the entry's text; every other byte kept."""
    for heading, value in sections.items():
        pattern = re.compile(rf"(^## {re.escape(heading)}[ \t]*\n)(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
        match = pattern.search(text)
        if match is None:
            raise ConversionFailure("section-missing", f"the template has no section `## {heading}`")
        text = text[:match.start(2)] + value.rstrip("\n") + "\n\n" + text[match.end(2):]
    return text.rstrip("\n") + "\n"


def fill_new(root, entry: dict, uid: str, rel: str, scope: str, corpus) -> tuple:
    """(old bytes, new bytes) of a minted record filled with the entry's fields, `supersedes` and the batch scope,
    checked by its type's check family and the shared contact scan before it is written."""
    root = Path(root)
    changes = json.loads(json.dumps(entry["fields"]))
    changes["supersedes"] = entry["old"]
    changes["extraction_scope"] = scope
    try:
        edit = curation._planned_edit(root, uid, rel, changes, {"supersedes": ("state", "status")})
    except (curation.EditRefused, ValueError, OSError) as exc:
        raise ConversionFailure("fill-failed", f"the new record {uid} cannot be filled: {exc}") from None
    text = edit["new_bytes"].decode("utf-8")
    if entry["sections"]:
        split = governed_path.split_frontmatter(text)
        text = f"---\n{split.body}\n---" + _fill_sections(split.rest, entry["sections"])
    fm, fm_text, body = curation.parse_record(text)
    if fm != edit["new_fm"]:
        raise ConversionFailure("fill-failed", f"the new record {uid} does not hold the planned frontmatter")
    errors = curation._type_errors(corpus, root, curation.reader(root), uid, entry["type"], fm, {})
    if errors:
        raise ConversionFailure("check-fails", f"the new {entry['type']} {uid} fails its checks: "
                                + "; ".join(f"{c}: {m}" for c, m in sorted(errors)))
    found = [m for g, _p, m in personal_contact.scan(fm, body, fm_text, allow_email_work=(entry["type"] == "person"))
             if g == personal_contact.ERROR]
    if found:
        raise ConversionFailure("holds-contact-detail", f"the new record {uid} would hold a contact detail")
    return edit["old_bytes"], text.encode("utf-8")


def supersede_old(root, rec: dict, new_uid: str) -> tuple:
    """(old bytes, new bytes) of the old record superseded: a typed record gets status and state archived together,
    a note gets state archived; both get superseded_by. Only those lines change."""
    typed = str(rec["fm"].get("type") or "") != "note"
    changes = {"state": "archived", "superseded_by": new_uid}
    if typed:
        changes = {"status": "archived", "state": "archived", "superseded_by": new_uid}
    try:
        edit = curation._planned_edit(Path(root), str(rec["fm"]["uid"]), rec["rel"], changes,
                                      {"superseded_by": ("state", "status"), "state": ("status", "type")})
    except (curation.EditRefused, ValueError, OSError) as exc:
        raise ConversionFailure("supersede-failed", f"{rec['rel']} cannot be superseded in place: {exc}") from None
    return edit["old_bytes"], edit["new_bytes"]


# ==== REGISTRATION THROUGH THE SEALED WRITER ===================================================================
def register(root, changed: list) -> dict:
    """The index rows of every changed index source refreshed through the Studio's sealed writer: one targeted
    `freshen_many` when every source resolves in a governed home, else the sealed writer's full rebuild (a
    governed file deeper in agents/ or docs/ is an index source no targeted refresh reaches)."""
    root = Path(root)
    rows, _ = index_rows(root)
    by_path = {row.get("path"): uid for uid, row in (rows or {}).items() if isinstance(row.get("path"), str)}
    uids, outside = [], []
    for rel in sorted(set(changed)):
        uid = by_path.get(rel)
        if uid is None:
            continue
        try:
            resolved = governed_path.resolve_governed_path(uid, root)
        except (governed_path.AmbiguousGovernedPath, governed_path.UnsafeGovernedPath,
                governed_path.FrontmatterTooLong, ValueError):
            resolved = None
        if resolved is not None and resolved.resolve() == (root / rel).resolve():
            uids.append(uid)
        else:
            outside.append(rel)
    if outside:
        proc = subprocess.run([sys.executable, str(root / "vault" / "tools" / "tropo-rebuild-index.py"), "--apply",
                               "--vault-path", "."], cwd=str(root), capture_output=True, text=True)
        return {"writer": "full-rebuild", "refreshed": proc.returncode == 0, "uids": sorted(uids), "outside": outside,
                "said": (proc.stdout + proc.stderr).strip()[-400:]}
    refreshed = curation.refresh_index(root, uids)
    return dict(refreshed, writer="freshen_many", outside=[])


# ==== THE PEOPLE TOOL, BEFORE AND AFTER ==========================================================================
_PEOPLE: dict = {}
#: Answer keys that say where or how fresh, not what: left out of the comparison.
VOLATILE_KEYS = frozenset({"caveats", "path", "paths", "index", "generated_at"})


def _people_tool(root):
    path = (Path(root) / "vault" / "tools" / "tropo-people.py").resolve()
    if str(path) not in _PEOPLE:
        name = f"_route2_people_{abs(hash(str(path)))}"
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            spec.loader.exec_module(module)
        _PEOPLE[str(path)] = module
    return _PEOPLE[str(path)]


def people_answer(root, question: str, name: str) -> dict:
    """The people tool's own answer (tropo-people.py's main, --json) to one question."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        _people_tool(root).main(["--json", "--studio", str(root), question, name])
    return json.loads(out.getvalue())


def _projection(value):
    if isinstance(value, dict):
        return {k: _projection(v) for k, v in sorted(value.items()) if k not in VOLATILE_KEYS}
    if isinstance(value, list):
        return [_projection(v) for v in value]
    return value


def default_cases(root, olds) -> list:
    """`check '<name>'` for every current person and company the people tool sees (the questions the Studio could
    answer before the conversion), in name order."""
    corpus = people_index.load_corpus(Path(root))
    if isinstance(corpus, people_index.Refusal):
        return []
    return sorted({("check", rec.name) for rec in corpus.party_records() if not rec.archived and rec.name})


def answer_cases(root, cases) -> list:
    return [{"question": q, "name": n, "answer": _projection(people_answer(root, q, n))} for q, n in cases]


def _without_own_originals(value, olds: frozenset):
    """An answer with the run's own archived originals taken out of each `excluded` list: the people tool names a
    superseded record it left out, and that line is route 2's own trace, not a different answer."""
    if isinstance(value, dict):
        return {k: ([x for x in v if not (isinstance(x, dict) and x.get("uid") in olds)] if k == "excluded"
                    and isinstance(v, list) else _without_own_originals(v, olds)) for k, v in value.items()}
    if isinstance(value, list):
        return [_without_own_originals(v, olds) for v in value]
    return value


def compare_cases(before: list, after: list, mapping: dict) -> list:
    """The cases whose answer after differs from the answer before with each old uid read as its new uid (and the
    run's own superseded originals, which the people tool lists as excluded, taken out of the answer after)."""
    differ = []
    pattern = token_pattern(mapping) if mapping else None
    olds = frozenset(mapping)
    after_by = {(c["question"], c["name"]): _without_own_originals(c["answer"], olds) for c in after}
    for case in before:
        was = json.dumps(case["answer"], sort_keys=True, ensure_ascii=False)
        if pattern is not None:
            was = pattern.sub(lambda m: mapping[m.group(0)], was)
        now = json.dumps(after_by.get((case["question"], case["name"])), sort_keys=True, ensure_ascii=False)
        if was != now:
            differ.append({"question": case["question"], "name": case["name"], "before": json.loads(was),
                           "after": json.loads(now)})
    return differ


# ==== VERIFY: THE MAPPING CHECK, BY ITS OWN TRAVERSAL ===========================================================
_VALIDATE: dict = {}


def _validator(root):
    path = (Path(root) / "vault" / "tools" / "tropo-validate.py").resolve()
    if str(path) not in _VALIDATE:
        spec = importlib.util.spec_from_file_location(f"_route2_validate_{abs(hash(str(path)))}", path)
        module = importlib.util.module_from_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            spec.loader.exec_module(module)
        _VALIDATE[str(path)] = module
    return _VALIDATE[str(path)]


#: The uid a finding of check_uid_cross_references cites ("... references <uid>"), by the shape lib/governed_path
#: declares (UID_HEX_PATTERN: this is extraction; each captured value is then asked whether it is a uid of the run).
#: Its private copy here was `[0-9a-f]{8,12}`, which also read 9, 10 and 11 characters as a uid (Ruling 2).
CITED_UID = re.compile(rf"references ({governed_path.UID_HEX_PATTERN})\b")


def dangling_reading(root, uids) -> dict:
    """The generic dangling check (`tropo-validate.py check_uid_cross_references`) as a SECOND reading: the
    findings that name a uid of this run. It asks only whether a reference resolves, and a reference left on the
    archived original still resolves, so it is never the proof that references moved."""
    rows, _ = index_rows(root)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            findings, checked, defects = _validator(root).check_uid_cross_references(
                Path(root), set(rows or {}))
    except Exception as exc:  # noqa: BLE001 -- the second reading reports, never decides by crashing
        return {"ran": False, "detail": f"{type(exc).__name__}: {exc}", "findings": [], "checked": 0}
    wanted = set(uids)
    mine = [f for f in findings if "[FAIL]" in f
            and any(target in wanted for target in CITED_UID.findall(f))]
    return {"ran": True, "checked": checked, "defects_in_studio": defects, "findings": mine}


def edge_reading(root, ctx: PolicyContext, olds, views_by_rel: dict) -> tuple:
    """(missed, retained): every index edge whose target is an old uid, read against its source record's file:
    retained when every occurrence of the old uid there is retained by the policy; missed when the file still
    holds a mutable one, holds none (a stale edge), or cannot be found."""
    rows, _ = index_rows(root)
    olds = sorted(set(olds))
    con = sqlite3.connect(f"file:{Path(root) / INDEX_DB}?mode=ro", uri=True)
    try:
        edges = con.execute(f"SELECT src_uid, rel, dst_uid FROM edges WHERE dst_uid IN ({', '.join('?' for _ in olds)})",
                            olds).fetchall()
    finally:
        con.close()
    pattern = token_pattern(olds)
    missed, retained = [], []
    for src, relation, dst in sorted(set(edges)):
        row = (rows or {}).get(src) or {}
        rel = row.get("path") if isinstance(row.get("path"), str) else None
        view = views_by_rel.get(rel) if rel else None
        if view is None and rel:
            text = read_text(root, rel)
            view = FileView(rel, text) if text is not None else None
        edge = {"src": src, "rel": relation, "dst": dst, "path": rel}
        if view is None:
            missed.append(dict(edge, why="the edge's source record cannot be read"))
            continue
        found = [o for o in occurrences(ctx, view, pattern) if o["uid"] == dst]
        if not found:
            missed.append(dict(edge, why="a stale index edge: the file no longer names the old uid"))
        elif any(o["reason"] is None for o in found):
            missed.append(dict(edge, why="the file still holds a mutable reference"))
        else:
            retained.append(dict(edge, reason=sorted({o["reason"] for o in found})))
    return missed, retained


def verify_mapping(root, record: dict) -> dict:
    """THE MAPPING CHECK (AC10), from a run's record (its entries, the people answers before): each old uid maps to
    the right new record, the new record has the right type and says supersedes, the old is archived with
    superseded_by, the subject's name is unchanged; ITS OWN TRAVERSAL of every promised surface reports each
    remaining occurrence of an old uid by file and line, retained (by the one policy) apart from missed; the index
    edges are read the same way; the generic dangling check is a second reading; and the people tool's answers are
    compared with the answers before. Reads only."""
    root = Path(root)
    entries = record["entries"]
    mapping = {e["old"]: e["new"] for e in entries}
    problems = []
    for e in entries:
        new = read_record(root, e["new_path"]) if e.get("new_path") else None
        if new is None or str(new["fm"].get("uid") or "") != e["new"]:
            problems.append({"old": e["old"], "check": "new-exists", "detail": f"the new record {e['new']} is not at {e.get('new_path')}"})
            continue
        if new["fm"].get("type") != e["type"]:
            problems.append({"old": e["old"], "check": "new-type", "detail": f"{e['new']} is a {new['fm'].get('type')}, not a {e['type']}"})
        if str(new["fm"].get("supersedes") or "") != e["old"]:
            problems.append({"old": e["old"], "check": "supersedes", "detail": f"{e['new']} does not say supersedes: {e['old']}"})
        old = read_record(root, e["old_path"])
        ofm = (old or {}).get("fm") or {}
        if str(ofm.get("superseded_by") or "") != e["new"] or ofm.get("state") != "archived":
            problems.append({"old": e["old"], "check": "superseded-by", "detail": f"{e['old']} is not archived with superseded_by {e['new']}"})
        if e.get("typed") and ofm.get("status") != "archived":
            problems.append({"old": e["old"], "check": "status-and-state", "detail": f"{e['old']} is a typed record archived by state without status"})
        now_name = str(new["fm"].get("name") or new["fm"].get("title") or "")
        if e.get("old_name") and now_name != e["old_name"]:
            problems.append({"old": e["old"], "check": "same-subject", "detail": f"{e['old']} was {e['old_name']!r} and {e['new']} is {now_name!r}"})
    files = studio_files(root)
    views, ctx = scan(root, files, mapping)
    pattern = token_pattern(mapping)
    remaining = [o for view in views for o in occurrences(ctx, view, pattern)]
    remaining += filename_occurrences(ctx, root, files, mapping)
    for occ in remaining:
        occ.pop("start", None), occ.pop("end", None)
    missed = [o for o in remaining if o["reason"] is None]
    retained = [o for o in remaining if o["reason"] is not None]
    try:
        edges_missed, edges_retained = edge_reading(root, ctx, mapping, {v.rel: v for v in views})
    except sqlite3.Error as exc:
        edges_missed, edges_retained = [{"src": None, "why": f"the index edges cannot be read ({exc})"}], []
    dangling = dangling_reading(root, list(mapping) + list(mapping.values()))
    after = answer_cases(root, [(c["question"], c["name"]) for c in record.get("cases_before") or []])
    differ = compare_cases(record.get("cases_before") or [], after, mapping)
    ok = not problems and not missed and not edges_missed and not differ and not dangling["findings"]
    return {"ok": ok, "problems": problems, "missed": missed, "retained": retained, "edges_missed": edges_missed,
            "edges_retained": edges_retained, "dangling": dangling, "cases": {"compared": len(after), "differ": differ},
            "surfaces_walked": len(files)}


# ==== APPLY (AC10) ===============================================================================================
def run_dir(root, run: str) -> Path:
    return Path(root) / RUNS_REL / run


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, default=str) + "\n").encode("utf-8"))


def read_receipt(root, run: str) -> Optional[dict]:
    path = run_dir(root, run) / "receipt.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _cases(root, validated: dict) -> list:
    olds = [e["old"] for e in validated["entries"]]
    seen, out = set(), []
    for case in default_cases(root, olds) + [tuple(c) for c in validated["cases"]]:
        if tuple(case) not in seen:
            seen.add(tuple(case))
            out.append(tuple(case))
    return out


# ==== THE JOURNAL, THE LOCK AND THE CLEAN-TREE GUARD (AC11) ======================================================
LOCK_REL = f"{RUNS_REL}/.lock"


def _stat_manifest(root) -> dict:
    """(size, mtime_ns, mode) of every file under the Studio but .git: what a restore is checked against."""
    root, out = Path(root), {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            path = Path(dirpath) / name
            try:
                st = path.lstat()
            except OSError:
                continue
            out[path.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns, st.st_mode)
    return out


def _authored_rows(data: Optional[bytes]) -> dict:
    """{uid: its rows, sorted} of one JSON-lines index surface, each row as the indexer's reader derives it from the
    record's own source: the keys the index writes afterwards (the location and the Gardener pass, which read other
    records: people_index.INDEX_DERIVED_KEYS) left out."""
    out: dict = {}
    for line in (data or b"").decode("utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if isinstance(row, dict) and row.get("uid"):
            out.setdefault(str(row["uid"]), []).append(json.dumps(
                {k: v for k, v in row.items() if k not in people_index.INDEX_DERIVED_KEYS}, sort_keys=True))
    return {uid: sorted(rows) for uid, rows in out.items()}


#: The SQLite index lines a failure's restore compares per uid: (table, its columns, the uid column first).
INDEX_DB_LINES = (("entries", "uid"), ("edges", "src_uid, rel, dst_uid"), ("entries_fts", "uid, title, body"))


def _index_db_lines(path) -> dict:
    """{table: {uid: sha256 of its lines}} of one SQLite index image, opened read-only and immutable (no sidecar
    is created, nothing is written); {} when there is no image. A table the image lacks is left out."""
    if path is None or not Path(path).is_file():
        return {}
    con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        out = {}
        for table, columns in INDEX_DB_LINES:
            try:
                rows = con.execute(f"SELECT {columns} FROM {table}").fetchall()
            except sqlite3.OperationalError:
                continue
            lines: dict = {}
            for row in rows:
                lines.setdefault(str(row[0]), []).append(json.dumps(list(row)))
            out[table] = {uid: hashlib.sha256("\n".join(sorted(v)).encode("utf-8")).hexdigest()
                          for uid, v in lines.items()}
        return out
    finally:
        con.close()


class Journal:
    """THE RUN'S JOURNAL: `.tropo-studio/conversion-runs/<run>/journal.json` and `pre-images/<sha256>`. Before any
    file is touched its pre-image (bytes, mode, mtime) is written here; each step is appended as it is taken. On a
    failure `restore()` puts back every pre-image, removes every record the run minted and every file the sealed
    writer created, and removes the run's own directory, so the Studio is byte-identical to its start, as long as
    nothing but this run wrote: what another writer changed meanwhile is kept and named (`conflicts`,
    `index_report`). On success every pre-image is kept, with the bytes the run left each file in, for rollback.

    THE RUN'S OWN TRANSACTION CHAIN is what this journal records as the run acts, never a snapshot read afterwards:
    the pre-images at `open` (before the first write), each birth by uid at `created` (the minter's child wrote its
    bytes; they are not read back), and each write's `post`, the sha256 of the bytes the run itself passed to its
    own atomic write. A hash read after a subprocess returns can already hold a neighbour's write (Metis G153), so
    the chain never takes one."""

    def __init__(self, root, run: str):
        self.root, self.run = Path(root), run
        self.dir = run_dir(root, run)
        self.files: dict = {}         # rel -> {"pre": sha256 | None (absent), "mode", "mtime_ns", "post": sha256, "kind"}
        self.steps: list = []
        self.minted: list = []
        self.made_dirs: list = []     # directories this run created, outermost first
        self.start: dict = {}
        self.start_dirs: set = set()
        self.conflicts: list = []     # journaled files another writer changed during the run: left as it left them
        self.index_report: Optional[dict] = None   # how restore() treated the index (set by restore)

    # -- the run's own directory --
    def _mkdir(self, path: Path) -> None:
        missing = []
        probe = path
        while not probe.exists():
            missing.append(probe)
            probe = probe.parent
        for directory in reversed(missing):
            directory.mkdir()
            self.made_dirs.append(directory.relative_to(self.root).as_posix())

    def flush(self) -> None:
        _write_json(self.dir / "journal.json", {"run": self.run, "files": self.files, "steps": self.steps,
                                                "minted": self.minted, "made_dirs": self.made_dirs,
                                                "created_derived": getattr(self, "created_derived", {}),
                                                "derived_dirs": sorted(d for d in self.start_dirs if is_derived(d + "/"))})

    def open(self, pre: list) -> None:
        """Record the start, then the pre-image of every file the run will touch that exists now (the old records,
        the re-point targets, the derived index surfaces and seals)."""
        self.start = _stat_manifest(self.root)
        self.start_dirs = {Path(d).relative_to(self.root).as_posix() for d, _s, _f in os.walk(self.root)
                           if ".git" not in Path(d).relative_to(self.root).parts}
        self._mkdir(self.dir / "pre-images")
        for rel in sorted(set(pre)):
            self.capture(rel)
        self.step("open", files=len(self.files))

    def capture(self, rel: str, kind: str = "record") -> None:
        if rel in self.files:
            return
        path = self.root / rel
        if not path.exists():
            self.files[rel] = {"pre": None, "kind": kind}
            return
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        blob = self.dir / "pre-images" / sha
        if not blob.exists():
            _atomic_write(blob, data)
        st = path.stat()
        self.files[rel] = {"pre": sha, "mode": st.st_mode & 0o7777, "mtime_ns": st.st_mtime_ns,
                           "kind": "derived" if is_derived(rel) else kind}

    def step(self, name: str, **detail) -> None:
        self.steps.append(dict(detail, step=name))
        self.flush()

    def prepared(self, rel: str, born: str) -> None:
        """A birth the run is about to persist (task f01575d7f205, Metis G153's 1917), enrolled BEFORE the sealed
        writer's transaction: its pre-image is its absence, and `born` is the sha256 of the bytes the minter's
        `prepare_birth` stamped, taken from that text in memory, never read back from the disk. Until the run's own
        first write to it, the birth is the run's only while it holds exactly those bytes (or is absent: a refused
        transaction left nothing). It is not yet one of the run's minted records: `created` adds it when the
        transaction is done, so a refused birth is never asked of the sealed cleanup."""
        if rel in self.files:
            raise ConversionFailure("mint-collision", f"{rel} is already journaled: it is not a fresh birth")
        self.files[rel] = {"pre": None, "kind": "minted", "born": born}
        self.flush()

    def created(self, rel: str, uid: str, entry: str) -> None:
        """A record the typed minter just created (its pre-image is its absence; `prepared` gave its `born`)."""
        self.files.setdefault(rel, {"pre": None, "kind": "minted"})
        self.minted.append({"entry": entry, "uid": uid, "path": rel})
        self.step("mint", entry=entry, uid=uid, path=rel)

    def write(self, rel: str, old: Optional[bytes], new: bytes) -> None:
        """One file written: its pre-image journaled first; the bytes it was planned from (`old`, what the caller
        read) checked against what the journal expects the file to hold, by the run's own chain (the run's last
        write there, `post`; for a birth before that, `born`, the bytes the minter prepared; else its pre-image),
        and against the disk; written atomically. A file that holds anything else was changed by another writer
        since the journal took it: refused as `changed-underneath`, naming it, before any of it is folded into the
        run's own bytes (task f01575d7f205, Metis G153's 1913 and 1917). A birth with no witness (no `born`, no
        `post`) expects its absence, so its fill is refused rather than taken on trust."""
        path = self.root / rel
        self.capture(rel)
        self.flush()
        entry = self.files[rel]
        expected = entry["post"] if "post" in entry else entry.get("pre")
        if "post" not in entry and "born" in entry:
            expected = entry["born"]
        if old is not None and hashlib.sha256(old).hexdigest() != expected:
            raise ConversionFailure("changed-underneath", f"{rel} was changed by another writer after the conversion "
                                    f"journaled it: it no longer holds " + ("what the conversion last wrote there"
                                                                            if "post" in entry else
                                                                            "the bytes the conversion bore there"
                                                                            if "born" in entry else
                                                                            "its bytes from the start of the run"))
        if old is not None and path.read_bytes() != old:
            raise ConversionFailure("changed-underneath", f"{rel} changed after it was read")
        _atomic_write(path, new)
        self.files[rel]["post"] = hashlib.sha256(new).hexdigest()
        self.step("write", path=rel)

    def seal_posts(self) -> None:
        """Every journaled record file's expected bytes, for rollback's later-edit check, by the run's own chain: the
        `post` the run recorded when it wrote the file is never replaced by the bytes found on disk at the seal (an
        edit that landed after the run's last write is not what the run left), and a file the run journaled and
        never wrote is expected to hold its pre-image (task f01575d7f205, Metis G153's 1913)."""
        for rel, entry in self.files.items():
            if entry.get("kind") != "derived" and "post" not in entry:
                entry["post"] = entry.get("pre")

    def pre_bytes(self, rel: str) -> Optional[bytes]:
        sha = self.files[rel].get("pre")
        return None if sha is None else (self.dir / "pre-images" / sha).read_bytes()

    def _holds_own(self, rel: str) -> bool:
        """Does the journaled file `rel` hold what this run left in it, by the run's own chain? That is the bytes the
        run itself last wrote there (`post`), or its pre-image (the run has not written it, or its write did not
        land), or, for a birth the run has not written since, `born`: the bytes the minter prepared, never a hash
        read after the fact. A uid proves who made a record, not what is in it, so "minted means mine" is gone: a
        birth holding anything else is another writer's, kept with its row and named. Anything else is another
        writer's."""
        entry, path = self.files[rel], self.root / rel
        now = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if "post" in entry:
            return now in (entry.get("pre"), entry["post"])
        return now == entry.get("pre") or ("born" in entry and now == entry["born"])

    def restore(self) -> list:
        """Every pre-image put back and every file the run created removed; returns the paths that are not back as
        they started (empty when the Studio is as it was). A governed file is put back only while it holds what the
        run left in it (`_holds_own`); any other is another writer's, left exactly as it is and named in
        `self.conflicts`. The index: `_restore_index`."""
        self.conflicts = []
        for rel in sorted(self.files):
            entry, path = self.files[rel], self.root / rel
            if entry.get("kind") == "derived":
                continue                         # the index surfaces and seals: _restore_index, under the index lock
            if not self._holds_own(rel):
                self.conflicts.append(rel)       # another writer's bytes: never written over, and named
                continue
            if entry.get("pre") is None:
                if path.exists() or path.is_symlink():
                    path.unlink()
                continue
            data = self.pre_bytes(rel)
            if not path.exists() or path.read_bytes() != data:
                path.parent.mkdir(parents=True, exist_ok=True)
                _atomic_write(path, data)
            os.chmod(path, entry["mode"])
            os.utime(path, ns=(entry["mtime_ns"], entry["mtime_ns"]))
        self.index_report = self._restore_index()
        now = _stat_manifest(self.root)
        created = sorted(rel for rel in set(now) - set(self.start)
                         if rel != LOCK_REL and (is_derived(rel) or rel in self.files or rel.startswith(RUNS_REL + "/")))
        for rel in created:
            if is_derived(rel) or rel in self.conflicts:
                continue      # derived: swept under the index lock when the index was put back, else the sealed writer's
            (self.root / rel).unlink()
        if self.dir.exists():
            shutil.rmtree(self.dir)
        for rel in reversed(self.made_dirs):
            with contextlib.suppress(OSError):
                (self.root / rel).rmdir()
        new_dirs = [Path(d).relative_to(self.root).as_posix() for d, _s, _f in os.walk(self.root)
                    if ".git" not in Path(d).relative_to(self.root).parts]
        for rel in sorted((d for d in new_dirs if d not in self.start_dirs
                           and (is_derived(d + "/") or (d + "/").startswith(RUNS_REL + "/"))), key=len, reverse=True):
            with contextlib.suppress(OSError):
                (self.root / rel).rmdir()      # empty directories the sealed writer created (never one that holds a file)
        for rel in sorted(d for d in self.start_dirs if is_derived(d + "/")):
            (self.root / rel).mkdir(parents=True, exist_ok=True)   # one the sealed writer removed
        after = _stat_manifest(self.root)
        return sorted(rel for rel in set(after) | set(self.start)
                      if rel != LOCK_REL and after.get(rel) != self.start.get(rel))

    # -- the index on a failure (task f01575d7f205) --
    def _restore_index(self) -> dict:
        """THE INDEX ON A FAILURE. Under the sealed writer's own lock (`index_write_lock`, so no index write lands
        between the comparison and the put-back), the index is compared with the run's own transaction chain: every
        row, edge and FTS line of a uid the run did not mint or write must be as the journal's pre-image holds it.
        When it is, and no journaled file is another writer's, nothing but this run wrote the index: every surface
        and seal is put back from its pre-image and every derived file new since the start removed, so the Studio is
        byte-identical to its start. Otherwise another writer may have written the index, and no surface is put back
        from bytes: after the lock is released the sealed writer re-derives the run's own restored records (its
        targeted refresh) and then removes all of the run's own births in ONE batch (`remove_many`; one `--remove`
        per uid is refused for two or more births, so it is not asked); every other row is kept. What the sealed
        writer refuses is kept and reported, never called done."""
        from lib import index_surfaces
        lock_rel = index_surfaces.INDEX_LOCK_RELATIVE_PATH.as_posix()
        report = {"put_back": "journal", "why": [], "moved": [], "removed": [], "refreshed": [], "refused": []}
        why: list = []
        try:
            with index_surfaces.index_write_lock(self.root, recover=False):
                try:
                    moved = self._index_moved(self._own_uids())
                    report["moved"] = sorted(moved)
                    why = self._late_writes() + [said for uid in sorted(moved) for said in moved[uid]]
                except (OSError, UnicodeError, ValueError, sqlite3.Error) as exc:
                    why = [f"the index could not be read against the journal ({type(exc).__name__}: {exc})"]
                if not self.conflicts and not why:
                    self._put_back_index(lock_rel)
            if not self.conflicts and not why:
                if lock_rel not in self.start and (self.root / lock_rel).exists():
                    (self.root / lock_rel).unlink()       # the lock file this restore created, as the sweep would
                return report
        except (index_surfaces.IndexLockTimeout, index_surfaces.IndexSurfaceRefusal) as exc:
            why = [f"the index lock could not be had ({type(exc).__name__}: {exc})"]
        self.conflicts = sorted(set(self.conflicts))
        report["put_back"] = "sealed-writer"
        report["why"] = [f"{rel} was changed by another writer" for rel in self.conflicts] + why
        self._sealed_cleanup(report)
        return report

    def _late_writes(self) -> list:
        """Under the index lock: a journaled file another writer changed after this run put it back (a conflict)."""
        late = [rel for rel in sorted(self.files) if self.files[rel].get("kind") != "derived"
                and rel not in self.conflicts and not self._holds_own(rel)]
        self.conflicts += late
        return [f"{rel} was changed by another writer after the conversion put it back" for rel in late]

    def _own_uids(self) -> set:
        """The uids whose rows this run's own index writes may have changed, from its chain alone: each birth (by
        the uid recorded at mint) and each record whose file the run itself wrote (by its path, as the index rows
        at open and now name it)."""
        written = {rel for rel, entry in self.files.items() if entry.get("kind") != "derived" and "post" in entry}
        owned = {str(m["uid"]) for m in self.minted}
        for rel in INDEX_SURFACES:
            for data in (self._surface_bytes(rel, pre=True), self._surface_bytes(rel, pre=False)):
                for line in (data or b"").decode("utf-8").splitlines():
                    row = json.loads(line) if line.strip() else None
                    if isinstance(row, dict) and row.get("uid") and row.get("path") in written:
                        owned.add(str(row["uid"]))
        return owned

    def _surface_bytes(self, rel: str, *, pre: bool) -> Optional[bytes]:
        """An index surface's bytes in the journal's pre-image (`pre`) or on disk now; None when absent."""
        if pre:
            entry = self.files.get(rel)
            return None if entry is None or entry.get("pre") is None else self.pre_bytes(rel)
        path = self.root / rel
        return path.read_bytes() if path.is_file() else None

    def _index_moved(self, owned: set) -> dict:
        """What in the index is not this run's own, against the chain's pre-image (journaled at open, before the
        run's first write; never a snapshot taken after one of its subprocesses returned). Per uid the run neither
        minted nor wrote: its JSON-lines rows, as the indexer's reader derives them from its own source (the keys
        the index adds afterwards from other records, `people_index.INDEX_DERIVED_KEYS`, left out), on each surface;
        its row in SQLite `entries`; its outbound `edges`; its `entries_fts` line. {uid: one sentence per
        difference}; the answer names each uid (`index.moved`)."""
        found: dict = {}
        for rel in INDEX_SURFACES:
            before = _authored_rows(self._surface_bytes(rel, pre=True))
            now = _authored_rows(self._surface_bytes(rel, pre=False))
            for uid in sorted((set(before) | set(now)) - owned):
                if before.get(uid) != now.get(uid):
                    found.setdefault(uid, []).append(
                        f"{rel}: the row of {uid} " + ("appeared" if uid not in before else
                                                      "disappeared" if uid not in now else "changed"))
        entry = self.files.get(INDEX_DB)
        pre_db = None if entry is None or entry.get("pre") is None else self.dir / "pre-images" / entry["pre"]
        before, now = _index_db_lines(pre_db), _index_db_lines(self.root / INDEX_DB)
        for table in sorted(set(before) | set(now)):
            was, is_ = before.get(table) or {}, now.get(table) or {}
            for uid in sorted((set(was) | set(is_)) - owned):
                if was.get(uid) != is_.get(uid):
                    found.setdefault(uid, []).append(
                        f"{INDEX_DB} {table}: the line(s) of {uid} "
                        + ("appeared" if uid not in was else "disappeared" if uid not in is_ else "changed"))
        return found

    def _put_back_index(self, lock_rel: str) -> None:
        """Under the index lock: every derived surface and seal its pre-image (bytes, mode, mtime), and every derived
        file new since the start removed. The lock file this restore holds is written in place, never replaced."""
        for rel in sorted(rel for rel, entry in self.files.items() if entry.get("kind") == "derived"):
            entry, path = self.files[rel], self.root / rel
            data = self.pre_bytes(rel)
            if data is None:
                continue
            if not path.exists() or path.read_bytes() != data:
                path.parent.mkdir(parents=True, exist_ok=True)
                if rel == lock_rel and path.is_file():
                    with open(path, "r+b") as handle:
                        handle.write(data)
                        handle.truncate()
                else:
                    _atomic_write(path, data)
            os.chmod(path, entry["mode"])
            os.utime(path, ns=(entry["mtime_ns"], entry["mtime_ns"]))
        now = _stat_manifest(self.root)
        for rel in sorted(set(now) - set(self.start)):
            if is_derived(rel) and rel != lock_rel:
                (self.root / rel).unlink()

    def _sealed_cleanup(self, report: dict) -> None:
        """The index left to the sealed writer, in this order (task f01575d7f205, job 18): each record the run wrote
        and put back has its rows re-derived from the restored bytes (the targeted refresh `register` uses), THEN
        every birth of the run whose file the restore removed has its rows removed in ONE batch (`remove_many`).
        The order and the batch are the point: one `--remove` per uid is refused for two or more births, because to
        the sealed writer the other births, and the records put back and not yet sealed again, are changes outside
        that one uid's projection. Nothing else is asked of it, and no command is printed that has not been shown
        to work: a refused batch carries the writer's own last line and no command of ours."""
        put_back = {rel for rel, entry in self.files.items()
                    if entry.get("kind") not in ("derived", "minted") and "post" in entry and rel not in self.conflicts}
        rows, _ = index_rows(self.root)
        uids, outside = [], []
        for uid, row in sorted((rows or {}).items()):
            rel = row.get("path")
            if rel not in put_back:
                continue
            try:
                resolved = governed_path.resolve_governed_path(uid, self.root)
            except (governed_path.AmbiguousGovernedPath, governed_path.UnsafeGovernedPath,
                    governed_path.FrontmatterTooLong, ValueError):
                resolved = None
            (uids if resolved is not None and resolved.resolve() == (self.root / rel).resolve() else outside).append(uid)
        if outside:                       # register()'s own rule: no targeted refresh reaches these; the run asks none
            report["refused"].append({"uids": outside, "asked": False,
                                      "said": "outside a governed home, where the sealed writer's targeted refresh does "
                                              "not reach (register used its full rebuild for the same reason); the "
                                              "conversion runs no general rebuild itself",
                                      "commands": ["python3 vault/tools/tropo-rebuild-index.py --apply --vault-path ."]})
        if uids:
            refreshed = curation.refresh_index(self.root, uids)
            if refreshed.get("refreshed"):
                report["refreshed"] = uids
            else:
                report["refused"].append({"uids": uids, "said": str(refreshed.get("warning") or "")[-400:],
                                          "commands": [f"python3 vault/tools/tropo-rebuild-index.py --only {u}"
                                                       for u in uids]})
        births = [str(born["uid"]) for born in self.minted
                  if born["path"] not in self.conflicts]      # a conflicted birth's file is another writer's: its row stays
        if births:
            code, said = _remove_births_in_one_batch(self.root, births)
            if code == 0:
                report["removed"] = births
            else:
                report["refused"].append({"uids": births, "batch": True, "exit": code, "said": said[-400:]})

    def complete(self) -> None:
        """Success: every journaled file's bytes as the run left it (rollback's later-edit check), and the derived
        files the sealed writer created, so a rollback while the index is as the run left it is exact."""
        self.seal_posts()
        for rel, entry in self.files.items():
            path = self.root / rel
            if entry.get("kind") == "derived":
                entry["post"] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        now = _stat_manifest(self.root)
        self.created_derived = {rel: hashlib.sha256((self.root / rel).read_bytes()).hexdigest()
                                for rel in sorted(set(now) - set(self.start)) if is_derived(rel)}
        self.step("complete", created_derived=self.created_derived)


class Lock:
    """The one conversion lock: `.tropo-studio/conversion-runs/.lock`, created exclusively, removed when released.
    The directories it had to create are removed with it when they are empty."""

    def __init__(self, root):
        self.root, self.path, self.made = Path(root), Path(root) / LOCK_REL, []

    def take(self, what: str) -> Optional[str]:
        probe = self.path.parent
        missing = []
        while not probe.exists():
            missing.append(probe)
            probe = probe.parent
        for directory in reversed(missing):
            directory.mkdir()
            self.made.append(directory)
        try:
            handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            self._tidy()
            try:
                held = self.path.read_text(encoding="utf-8").strip()
            except OSError:
                held = "unreadable"
            return held or "held"
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(f"{what} pid {os.getpid()}\n")
        return None

    def release(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()
        self._tidy()

    def _tidy(self) -> None:
        for directory in reversed(self.made):
            with contextlib.suppress(OSError):
                directory.rmdir()
        self.made = []


def dirty_files(root) -> Optional[list]:
    """The tracked governed files with uncommitted changes (Studio state, derived index surfaces and the conversion's
    own runs left out); None when git cannot say (not a git work tree, or git failed): unknown is never clean."""
    try:
        proc = subprocess.run(["git", "--no-optional-locks", "-C", str(root), "status", "--porcelain=v1", "-z",
                               "--untracked-files=no"], capture_output=True, env=_git_env(), timeout=300)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    from lib import package_state_exclusions
    fields = proc.stdout.decode("utf-8", "surrogateescape").split("\0")
    out, index = [], 0
    while index < len(fields):
        item = fields[index]
        index += 1
        if len(item) < 4:
            continue
        status, rel = item[:2], item[3:]
        if "R" in status or "C" in status:
            index += 1                       # a rename's second path follows
        if is_derived(rel) or rel.startswith(RUNS_REL + "/") or package_state_exclusions.is_studio_state(rel):
            continue
        out.append(rel)
    return sorted(set(out))


def repoint_targets(root, olds) -> list:
    """The files a re-point of `olds` would rewrite now (a mutable occurrence, by the one policy): their pre-images
    are journaled before the first mint."""
    views, ctx = scan(root, studio_files(root), olds)
    pattern = token_pattern(olds)
    return sorted(view.rel for view in views if any(o["reason"] is None for o in occurrences(ctx, view, pattern)))


def derived_files(root) -> list:
    """Every derived index surface and seal that exists now (the sealed writer rewrites them)."""
    root, out = Path(root), []
    for prefix in DERIVED_PREFIXES:
        base = root / prefix.rstrip("/")
        if prefix.endswith("/"):
            if base.is_dir():
                out += [p.relative_to(root).as_posix() for p in base.rglob("*") if p.is_file()]
        else:
            out += [p.relative_to(root).as_posix() for p in base.parent.glob(base.name + "*") if p.is_file()]
    out += [rel for rel in DERIVED_FILES if (root / rel).is_file()]
    return sorted(set(out))


def convert(root, validated: dict, journal: Journal) -> dict:
    """The three acts, in order, each through the journal: mint every new record through the typed minter (the plan
    has passed), fill each, supersede each old record, re-point across every surface, register through the sealed
    writer. Raises at the first step that fails; apply restores."""
    root = Path(root)
    batch, entries = validated["batch"], validated["entries"]
    for entry in entries:
        uid, rel = mint_one(root, entry, batch["executive"], journal=journal)
        journal.created(rel, uid, entry["entry"])
    corpus = people_index.load_corpus(root, include_archived=True)
    if isinstance(corpus, people_index.Refusal):
        raise ConversionFailure("index-unreadable", corpus.cause)
    born = {m["entry"]: m for m in journal.minted}
    write = journal.write
    record_entries = []
    for entry in entries:
        new = born[entry["entry"]]
        old_bytes, new_bytes = fill_new(root, entry, new["uid"], new["path"], batch["scope"], corpus)
        write(new["path"], old_bytes, new_bytes)
        rec = validated["records"][entry["old"]]
        record_entries.append({"entry": entry["entry"], "key": entry["key"], "old": entry["old"], "new": new["uid"],
                               "type": entry["type"], "old_type": rec["fm"].get("type"), "old_path": rec["rel"],
                               "new_path": new["path"], "typed": str(rec["fm"].get("type") or "") != "note",
                               "old_name": str(rec["fm"].get("name") or rec["fm"].get("title") or "")})
    for e in record_entries:
        old_bytes, new_bytes = supersede_old(root, validated["records"][e["old"]], e["new"])
        write(e["old_path"], old_bytes, new_bytes)
    mapping = {e["old"]: e["new"] for e in record_entries}
    moved = repoint(root, mapping, {e["old"]: e["old_path"] for e in record_entries},
                    {e["old"]: e["new_path"] for e in record_entries}, write=write)
    changed = sorted({e["new_path"] for e in record_entries} | {e["old_path"] for e in record_entries} | set(moved["changed"]))
    journal.step("repoint", files=sorted(moved["changed"]))
    registered = register(root, changed)
    journal.step("register", writer=registered.get("writer"), refreshed=registered.get("refreshed"))
    if not registered.get("refreshed"):
        raise ConversionFailure("register-failed", f"the sealed writer did not register the changed records "
                                f"({registered.get('writer')}: {registered.get('warning') or registered.get('said')})")
    return {"entries": record_entries, "mapping": mapping, "changed": changed, "repointed": moved["changed"],
            "retained": moved["retained"], "files_walked": moved["files_walked"], "registered": registered}


def mapping_failure(check: dict) -> Optional[str]:
    """None when the mapping check holds; else one sentence of what it found."""
    if check["ok"]:
        return None
    parts = []
    if check["problems"]:
        parts.append(f"{len(check['problems'])} mapping problem(s) ({check['problems'][0]['detail']})")
    if check["missed"]:
        first = check["missed"][0]
        parts.append(f"{len(check['missed'])} missed reference(s) (first {first['path']}:{first['line']})")
    if check["edges_missed"]:
        parts.append(f"{len(check['edges_missed'])} index edge(s) still on an old uid")
    if check["cases"]["differ"]:
        parts.append(f"{len(check['cases']['differ'])} people-tool answer(s) differ")
    if check["dangling"]["findings"]:
        parts.append(f"{len(check['dangling']['findings'])} dangling reference(s)")
    return "; ".join(parts)


def _public_occurrence(occ: dict) -> dict:
    return {k: occ[k] for k in ("path", "line", "uid", "where", "key", "reason", "reason_text") if k in occ}


def guard(root, allow_dirty: bool) -> tuple:
    """(refusal or None, the dirty files allowed): the clean-tree guard. A dirty governed tree, or one git cannot
    read, is refused unless the caller names --allow-dirty; then the answer and the receipt say so."""
    dirty = dirty_files(root)
    if dirty is None:
        if allow_dirty:
            return None, ["(the tree's state is unknown: git cannot read it)"]
        return ("tree-state-unknown", "Git cannot say whether the governed tree is clean (it is not a git work tree, "
                "or git failed), and unknown is never clean."), []
    if dirty and not allow_dirty:
        return ("dirty-tree", f"{len(dirty)} tracked governed file(s) have uncommitted changes (first: "
                f"{', '.join(dirty[:3])}); route 2 rewrites files across the Studio, so it starts from a clean tree."), dirty
    return None, dirty


def _remove_births_in_one_batch(root, uids: list) -> tuple:
    """(the writer's exit code, what it said) for ONE `remove_many` of the Studio's own sealed writer over every
    birth, loaded and called as `curation.refresh_index` loads and calls `freshen_many`: its output captured, nothing
    raised. The code is None when the call crashed. A removal the writer refuses is reported by the caller, never
    retried here: the refusals this cleanup meets (an uncommitted neighbour, a restored record outside a governed
    home) do not clear by asking again."""
    def tail(text: str, limit: int = 400) -> str:
        """The end of what the writer said, where its remedy is: a quote cut at the front says so with an ellipsis,
        never begins mid-word as if it were whole."""
        return text if len(text) <= limit else "…" + text[-(limit - 1):]
    out = io.StringIO()
    try:
        module = curation._rebuild_module(Path(root))
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = module.remove_many(list(uids), Path(root).resolve())
        return code, tail(out.getvalue().strip())
    except (Exception, SystemExit) as exc:  # noqa: BLE001 -- a removal failure is reported, never raised
        return None, tail(f"{out.getvalue().strip()} {type(exc).__name__}: {exc}".strip())


def _second_writer_said(cause: str, conflicts: list, index: Optional[dict]) -> tuple:
    """(the cause, the way forward) of a failed apply that did not put the whole Studio back: each file another
    writer changed is named; why the index was not put back from the journal, naming each uid whose rows moved
    outside the run's chain; what the sealed writer did; and each cleanup it refused, by uid: a refused cleanup of
    records the run put back with the command that finishes it once the uncommitted files it names are committed or
    set aside; records it could not re-derive with the sealed writer's own remedy, which may itself ask a person to
    adjudicate; and a refused batch removal of the births with the writer's own last line and NO command of ours (a
    per-uid command is refused again for two or more births, however often it is run)."""
    index = index or {}
    parts = [f"The conversion stopped: {cause}. It put back only what still held its own writes"]
    if conflicts:
        parts.append(f"another writer changed {len(conflicts)} file(s) during the run, left exactly as that writer "
                     f"left them, not restored: {', '.join(conflicts[:5])}"
                     + (f" (and {len(conflicts) - 5} more)" if len(conflicts) > 5 else ""))
    if index.get("put_back") == "sealed-writer":
        moved = index.get("moved") or []
        if moved:
            said = (f"the index was not put back from the journal, because the rows of {len(moved)} record(s) this "
                    f"run neither minted nor wrote moved during it ({', '.join(moved[:10])}"
                    + (f" and {len(moved) - 10} more" if len(moved) > 10 else "")
                    + "): another writer wrote them, or the sealed writer's own full rebuild re-derived them, and "
                      "they are kept")
        elif conflicts:
            said = "the index was not put back from the journal, because a file the run journaled is another writer's"
        else:
            said = ("the index was not put back from the journal ("
                    + ("; ".join(index.get("why") or []) or "it could not be compared with the journal") + ")")
        if index.get("removed"):
            said += f"; the sealed writer removed the rows of the record(s) this run minted ({', '.join(index['removed'])})"
        if index.get("refreshed"):
            said += f"; it re-derived the rows of the record(s) this run put back ({', '.join(index['refreshed'])})"
        for r in index.get("refused") or []:
            uids, last = ", ".join(r.get("uids") or []), (r.get("said") or "no diagnostic").splitlines()[-1]
            if r.get("batch"):
                said += (f"; the sealed writer REFUSED the batch removal of {uids}: their files are gone and their rows "
                         f"are still in the index (it said: {last})")
            elif r.get("asked", True):
                said += (f"; the sealed writer REFUSED the cleanup of {uids}, so its rows are still in the index "
                         f"({last}); once the uncommitted files the sealed writer names are committed or set aside, "
                         f"finish it with: {_quoted(r.get('commands') or [])}")
            else:
                said += (f"; the rows of {uids} were not re-derived, so they are as the run left them ({last}); the "
                         f"sealed writer's own remedy is {_quoted(r.get('commands') or [])}, which may itself ask a "
                         f"person to adjudicate: read its purge list before running it")
        parts.append(said)
    way = []
    if conflicts:
        way.append("Read each file named: it holds the other writer's change, which the conversion did not undo; "
                   "keep it, or undo it by hand.")
    refused = index.get("refused") or []
    asked = [c for r in refused if not r.get("batch") and r.get("asked", True) for c in r.get("commands") or []]
    not_asked = [c for r in refused if not r.get("batch") and not r.get("asked", True) for c in r.get("commands") or []]
    if asked:
        way.append("Once the uncommitted files the sealed writer names are committed or set aside, run each cleanup it "
                   "refused: " + _quoted(asked) + ".")
    if not_asked:
        way.append("The rows it did not re-derive wait for the sealed writer's own remedy, " + _quoted(not_asked)
                   + ", which may itself ask a person to adjudicate: read its purge list first.")
    if any(r.get("batch") for r in refused):
        way.append("The births' files are gone and their rows remain in the index: read the sealed writer's last line "
                   "above and its purge list, and a person decides whether to run what it asks.")
    way.append("Read the cause, correct the manifest or the Studio, and plan again.")
    return "; ".join(parts) + ".", " ".join(way)


def _quoted(commands) -> str:
    """Each printed command in backquotes, whole: no sentence ends on a command's last character (a full stop after
    `--vault-path .` reads as `..`, the parent directory)."""
    return ", ".join(f"`{command}`" for command in commands)


def apply(root, manifest, *, allow_dirty: bool = False) -> dict:
    """AC10 and AC11: `apply <conversion-manifest> [--allow-dirty]`. Refused on a dirty governed tree unless the
    caller names --allow-dirty (and the answer says so); takes the one lock; plans again, whole; journals the
    pre-image of every file it will touch before the first mint; mints, fills, supersedes, re-points and registers,
    each step journaled; runs the mapping check. On ANY failure it restores every pre-image and removes every record
    it minted, so the Studio is byte-identical to its start; on success it writes the receipt. When another writer
    changed the Studio during the run, the refusal also names each file left as that writer left it (`conflicts`)
    and says how the index was treated (`index`), and `restored` is false (Journal.restore)."""
    root = Path(root)
    refusal, dirty = guard(root, allow_dirty)
    if refusal is not None:
        return dict(refused("apply", refusal[0], refusal[1], "Commit or set aside the changes first, or name "
                            "--allow-dirty to proceed on this tree (the answer and the receipt will say so)."),
                    dirty=dirty, minted=[], written=[])
    lock = Lock(root)
    held = lock.take("apply")
    if held is not None:
        return refused("apply", "locked", f"Another conversion holds {LOCK_REL} ({held}).",
                       f"Wait for it to finish; if no conversion is running, remove {LOCK_REL} by hand.")
    journal = None
    try:
        data, _sha, _problems = parties_draft.load(manifest)
        run = (parties_draft.validate_batch(data)[0] or {}).get("run") if isinstance(data, dict) else None
        if isinstance(run, str) and parties_draft.RUN_ID.match(run) and run_dir(root, run).exists():
            receipt = read_receipt(root, run)
            code = "run-already-applied" if receipt and receipt.get("complete") else "run-exists"
            return refused("apply", code, f"The run {run} already has a journal or receipt ({RUNS_REL}/{run}); a run "
                           f"is applied once.", f"Name a new run in batch.run, or undo this one with rollback {run}.",
                           run=run)
        validated = validate(root, manifest)
        unusable = validated.get("unusable")
        if unusable:
            return refused("apply", unusable[0], unusable[1], "Rebuild the index, then apply again.")
        if validated["refusals"]:
            return dict(refused("apply", "manifest-refused",
                                f"The manifest is refused at {len(validated['refusals'])} place(s); nothing was written "
                                f"and no uid was minted.", "Correct each entry named, plan again, then apply.",
                                refusals=validated["refusals"]), minted=[], written=[])
        run = validated["batch"]["run"]
        olds = [e["old"] for e in validated["entries"]]
        cases_before = answer_cases(root, _cases(root, validated))
        journal = Journal(root, run)
        journal.open([rec["rel"] for rec in validated["records"].values()] + repoint_targets(root, olds)
                     + derived_files(root))
        journal.step("validated", manifest_sha256=validated["sha256"], allow_dirty=allow_dirty, dirty=dirty)
        done = convert(root, validated, journal)
        check = verify_mapping(root, {"entries": done["entries"], "cases_before": cases_before})
        journal.step("check", ok=check["ok"])
        failure = mapping_failure(check)
        if failure:
            raise ConversionFailure("mapping-check-failed", f"the mapping check does not hold: {failure}")
        snapshot = {"batch": validated["batch"], "entries": validated["entries"], "cases": validated["cases"]}
        receipt = {"run": run, "complete": True, "manifest_sha256": validated["sha256"], "snapshot": snapshot,
                   "snapshot_sha256": parties_draft.digest(snapshot), "executive": validated["batch"]["executive"],
                   "applied_on": datetime.date.today().isoformat(), "allow_dirty": allow_dirty, "dirty": dirty,
                   "entries": done["entries"], "cases_before": cases_before, "changed": done["changed"],
                   "retained_at_apply": [_public_occurrence(o) for o in done["retained"]],
                   "registered": {k: done["registered"].get(k) for k in ("writer", "refreshed", "uids", "outside")}}
        journal.complete()
        _write_json(run_dir(root, run) / "receipt.json", receipt)
    except BaseException as exc:  # noqa: BLE001 -- ANY failure restores the Studio, then is reported (or re-raised)
        unrestored = []
        if journal is not None:
            unrestored = journal.restore()
        if not isinstance(exc, Exception):
            raise
        code = exc.code if isinstance(exc, ConversionFailure) else "step-failed"
        cause = exc.cause if isinstance(exc, ConversionFailure) else f"{type(exc).__name__}: {exc}"
        conflicts = list(journal.conflicts) if journal else []
        index = journal.index_report if journal else None
        if conflicts or (index or {}).get("put_back") == "sealed-writer":
            said, way = _second_writer_said(cause, conflicts, index)
        else:
            said = (f"The conversion stopped: {cause}. Every file it touched is restored and "
                    f"every record it minted removed" + (f", except {', '.join(unrestored[:5])}" if unrestored
                                                         else "") + ".")
            way = "Read the cause, correct the manifest or the Studio, and plan again."
        return dict(refused("apply", code, said, way),
                    run=journal.run if journal else None,
                    minted=[m["uid"] for m in journal.minted] if journal else [],
                    restored=not unrestored and not conflicts,
                    unrestored=unrestored, conflicts=conflicts, index=index, written=[])
    finally:
        lock.release()
    return {"command": "apply", "status": "APPLIED", "refusal": None, "run": run,
            "allow_dirty": allow_dirty, "dirty": dirty if allow_dirty else [],
            "mapping": [{"old": e["old"], "new": e["new"], "type": e["type"], "new_path": e["new_path"],
                         "old_path": e["old_path"]} for e in done["entries"]],
            "minted": [m["uid"] for m in journal.minted], "written": done["changed"],
            "repointed": {rel: len(occs) for rel, occs in sorted(done["repointed"].items())},
            "retained": [_public_occurrence(o) for o in done["retained"]],
            "registered": receipt["registered"], "check": _check_summary(check),
            "journal": f"{RUNS_REL}/{run}/journal.json", "receipt": f"{RUNS_REL}/{run}/receipt.json"}


# ==== ROLLBACK (AC11) ============================================================================================
def _read_journal(root, run: str) -> Optional[dict]:
    try:
        return json.loads((run_dir(root, run) / "journal.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


#: The rollback's index repair when the index has moved on (task f01598a4dbff, job 21): the sealed writer's own
#: targeted calls. Its full rebuild is not used: the writer's shrink floor refuses it when the records the run
#: superseded leave a small archive surface (job 20: 14 to 11 rows, 21.4% against 10%), so the undo was left undone
#: with the index wrong in both directions and that same rebuild printed as the remedy.
ROLLBACK_WRITER = "targeted refresh, then one batch removal"


def _repair_index_after_rollback(root: Path, restored: list, births: list) -> dict:
    """The index when it has moved on since the run, after the records are put back: (1) the targeted refresh
    (`curation.refresh_index`, the sealed writer's `freshen_many`) of every restored record that has an index row and
    sits inside a governed home, which moves a superseded original from the archive surface back to the current one
    with the row it had; THEN (2) every birth the run minted removed in ONE `remove_many`. The records outside a
    governed home that have a row (the writer resolves a uid to `vault/files/<uid>.md`, so its targeted calls do not
    reach them) are named, never guessed at. Nothing is retried and no rebuild is run. `refreshed` is True only
    when every call did its whole job; what was not done is in the answer by uid, with the writer's own words."""
    put_back = {str(rel) for rel in restored}
    rows, _ = index_rows(root)
    uids, outside = [], []
    for uid, row in sorted((rows or {}).items()):
        rel = row.get("path")
        if rel not in put_back:
            continue
        try:
            resolved = governed_path.resolve_governed_path(uid, root)
        except (governed_path.AmbiguousGovernedPath, governed_path.UnsafeGovernedPath,
                governed_path.FrontmatterTooLong, ValueError):
            resolved = None
        (uids if resolved is not None and resolved.resolve() == (root / rel).resolve() else outside).append(uid)
    refresh_ok, refresh_said = True, ""
    if uids:
        refreshed = curation.refresh_index(root, uids)
        refresh_ok, refresh_said = bool(refreshed.get("refreshed")), str(refreshed.get("warning") or "")
    code, said = _remove_births_in_one_batch(root, births) if births else (0, "")
    return {"writer": ROLLBACK_WRITER, "refreshed": refresh_ok and not outside and code == 0,
            "re_derived": uids if refresh_ok else [], "removed": list(births) if code == 0 else [],
            "births_left": [] if code == 0 else list(births), "not_reached": outside,
            "refresh_said": refresh_said[-400:], "said": said}


def _rollback_incomplete_said(registered: dict) -> str:
    """The warning of a rollback whose index repair did not do its whole job: what is still wrong, by uid, what the
    sealed writer said (quoted whole, its last line), and NO command of ours (its full rebuild is the call its shrink
    floor refuses here, so it was not shown to work and is not printed). Never claims a complete undo."""
    parts = ["The records are rolled back, but the index was NOT fully repaired and still disagrees with the files"]
    if registered.get("re_derived"):
        parts.append(f"the sealed writer re-derived the rows of {', '.join(registered['re_derived'])} from the restored files")
    if registered.get("births_left"):
        parts.append(f"{', '.join(registered['births_left'])} (minted by the run, now off disk) "
                     f"{'is' if len(registered['births_left']) == 1 else 'are'} still in the index")
    if registered.get("not_reached"):
        parts.append(f"the rows of {', '.join(registered['not_reached'])} (restored on disk, outside a governed home) were "
                     f"not re-derived: the sealed writer's targeted refresh does not reach them, so they are as the run left them")
    if registered.get("refresh_said"):
        parts.append(f"its targeted refresh of the in-home records was refused ({registered['refresh_said'].splitlines()[-1]})")
    if registered.get("said") and registered.get("births_left"):
        parts.append(f"the sealed writer said: {registered['said'].splitlines()[-1]}")
    parts.append("no command is printed to finish this: the sealed writer's full rebuild, the only call that reaches those "
                 "records, is refused by its shrink floor when they leave a small archive surface and then needs a "
                 "person's adjudication")
    return "; ".join(parts) + "."


def rollback(root, run: str) -> dict:
    """AC11: `rollback <run>`: a completed conversion undone from its journal, while no later edit has touched a file
    it changed. Every changed record file must still hold the bytes the run left (else refused, naming the file, and
    nothing is written); then each is given its pre-image back and each minted record is removed. The index: when
    every derived surface still holds the bytes the run left (nothing has written the index since), the run's own
    pre-images of the index surfaces and seals are put back and the files the sealed writer created removed, so the
    Studio is as the run found it; otherwise the index has moved on, and the sealed writer's own targeted calls
    repair it as far as they reach (`_repair_index_after_rollback`: the restored in-home records re-derived, then
    every birth removed in one batch); what they could not do is said by uid, with the writer's words, and the
    records stay rolled back. The receipt is marked rolled back."""
    root = Path(root)
    lock = Lock(root)
    held = lock.take("rollback")
    if held is not None:
        return refused("rollback", "locked", f"Another conversion holds {LOCK_REL} ({held}).",
                       "Wait for it to finish, then roll back.")
    try:
        receipt, journal = read_receipt(root, run), _read_journal(root, run)
        if receipt is None or journal is None or not receipt.get("complete"):
            return refused("rollback", "no-such-run", f"The run {run} has no complete receipt and journal under "
                           f"{RUNS_REL}/{run}.", "Name a run that apply completed.", run=run)
        if receipt.get("rolled_back"):
            return refused("rollback", "already-rolled-back", f"The run {run} was rolled back on "
                           f"{receipt['rolled_back'].get('on')}.", "Nothing to undo.", run=run)
        records = {rel: entry for rel, entry in journal["files"].items() if entry.get("kind") != "derived"}
        edited = []
        for rel, entry in sorted(records.items()):
            path = root / rel
            now = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
            if now != entry.get("post"):
                edited.append(rel)
        if edited:
            return refused("rollback", "edited-later", f"{edited[0]} was changed after the conversion"
                           + (f" (and {len(edited) - 1} more)" if len(edited) > 1 else "") + "; rolling back would "
                           f"undo that later edit.", "Undo the later edit by hand, or keep the conversion and correct "
                           "forward.", run=run, files=edited)
        blobs = run_dir(root, run) / "pre-images"
        derived = {rel: entry for rel, entry in journal["files"].items() if entry.get("kind") == "derived"}
        created = journal.get("created_derived") or {}

        def holds(rel, sha):
            path = root / rel
            return (hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None) == sha
        # EXACT when the index is as the run left it (no write since): its own pre-images are then the index as the
        # run found it. Otherwise the index has moved on, and the sealed writer re-derives it.
        exact = all(holds(rel, entry.get("post")) for rel, entry in derived.items()) and \
            all(holds(rel, sha) for rel, sha in created.items())
        restored, removed = [], []
        for rel, entry in sorted(({**records, **derived} if exact else records).items()):
            path = root / rel
            if entry.get("pre") is None:
                if path.exists():
                    path.unlink()
                removed.append(rel)
                continue
            _atomic_write(path, (blobs / entry["pre"]).read_bytes())
            os.chmod(path, entry["mode"])
            os.utime(path, ns=(entry["mtime_ns"], entry["mtime_ns"]))
            restored.append(rel)
        if exact:
            for rel in sorted(created):
                with contextlib.suppress(FileNotFoundError):
                    (root / rel).unlink()
                removed.append(rel)
            kept = set(journal.get("derived_dirs") or [])
            for prefix in DERIVED_PREFIXES:
                base = root / prefix.rstrip("/")
                if prefix.endswith("/") and base.is_dir():
                    for directory in sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: len(p.parts),
                                            reverse=True):
                        if directory.relative_to(root).as_posix() not in kept:
                            with contextlib.suppress(OSError):
                                directory.rmdir()
            registered = {"writer": "journal: the index surfaces as the run found them (unchanged since the run)",
                          "refreshed": True}
        else:
            registered = _repair_index_after_rollback(root, restored, [e["new"] for e in receipt.get("entries") or []])
        receipt["rolled_back"] = {"on": datetime.date.today().isoformat(), "restored": restored, "removed": removed,
                                  "registered": registered}
        _write_json(run_dir(root, run) / "receipt.json", receipt)
    finally:
        lock.release()
    out = {"command": "rollback", "status": "ROLLED_BACK", "refusal": None, "run": run, "restored": restored,
           "removed": removed, "registered": registered, "written": restored + removed}
    if not registered["refreshed"]:
        out["warning"] = _rollback_incomplete_said(registered)
    return out


def _check_summary(check: dict) -> dict:
    return {"ok": check["ok"], "problems": check["problems"], "missed": check["missed"],
            "retained": len(check["retained"]), "edges_missed": check["edges_missed"],
            "edges_retained": len(check["edges_retained"]), "dangling": check["dangling"]["findings"],
            "dangling_checked": check["dangling"].get("checked"), "cases_compared": check["cases"]["compared"],
            "cases_differ": check["cases"]["differ"], "surfaces_walked": check["surfaces_walked"]}


# ==== VERIFY (AC10) ==============================================================================================
def verify(root, run: str) -> dict:
    """AC10: `verify <run>`: the mapping check of a completed run, read from its receipt. Reads only; exit 1 when
    any old uid does not map, any mutable reference or index edge is left on an old uid, a people-tool answer
    differs, or the second reading finds a reference of the run dangling."""
    receipt = read_receipt(root, run)
    if receipt is None or not receipt.get("complete"):
        return refused("verify", "no-such-run", f"The run {run} has no complete receipt under {RUNS_REL}/{run}.",
                       "Name a run that apply completed.", run=run)
    check = verify_mapping(Path(root), receipt)
    out = {"command": "verify", "status": "VERIFIED" if check["ok"] else "FAILED", "refusal": None, "run": run,
           "mapping": [{"old": e["old"], "new": e["new"], "type": e["type"]} for e in receipt["entries"]],
           "missed": check["missed"], "retained": check["retained"], "problems": check["problems"],
           "edges_missed": check["edges_missed"], "edges_retained": check["edges_retained"],
           "dangling": check["dangling"], "cases": check["cases"], "surfaces_walked": check["surfaces_walked"],
           "written": []}
    if not check["ok"]:
        out["exit_code_hint"] = EXIT_REFUSED
    return out
