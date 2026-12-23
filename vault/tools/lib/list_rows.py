"""list_rows.py — the ONE reader and writer of list data files.

Dev-spec `f0152f241971`, design brief `f015fd68af36` (§2, §8, §9), architecture
calls by argus-a185. Session L1.

WHAT A LIST IS, in one paragraph, because every rule below follows from it: a
governed wrapper at `vault/files/<uid>.md` owns an ordered set of rows living one
JSON object per line at the wrapper's `data_path` under `vault/lists/`. A row
either points at a record (`item_record`) or stands in its own words
(`item_text`).

THE THREE THINGS THIS MODULE REFUSES TO DO, each from a guard rail:

  1. It never copies a record's facts into a row. Rows carry `item_` fields only;
     the record's title, status and owner are read live at display time. Copying
     is how the Studio gets one fact in two homes.

  2. It never answers "is this work open?". That question belongs to
     `lib/open_work.py`, reading RECORDS. This module answers "what is left on
     this list?", reading ROWS. `item_status: done` means this row is done on
     this list — a review can be done while the spec is still a draft.

  3. **It REWRITES the data file in place, in list order. It never appends.**
     This is the one that looks like a performance choice and is not. An
     append-only shared file merges silently: two agents add a row, git unions
     the tails, and nobody sees a conflict. A whole-file rewrite makes a
     concurrent edit a git conflict a human must resolve — which is the point,
     and is why there is deliberately NO `merge=union` rule for `vault/lists/`
     (AC9). The studio-ops log lost five rows to exactly the silent-merge shape
     the week this was written; there the cure was per-writer shards, because
     that file has many writers. A list has one owner and an order that matters,
     so the cure here is the opposite: make the conflict visible.

TOOL-WRITTEN FIELDS ARE NEVER TYPED. `item_added_date`, `item_added_by` and
`item_done_date` come from the clock and the caller (Mike's addition to the
brief). A hand-typed value is a claim the tool never made, so `add` and `set`
refuse them rather than quietly overwriting.
"""

from __future__ import annotations

import errno
import json
import os
import re
import stat
from pathlib import Path
from typing import Any, Iterable, Mapping

from lib.governed_path import UID_HEX_PATTERN

__all__ = [
    "ROW_FIELDS", "TOOL_WRITTEN_ROW_FIELDS", "LIST_HEADER_FIELDS",
    "FINISHED_STATUSES", "SUGGESTED_STATUSES", "LISTS_DIR_REL",
    "DECISIONS_KIND", "DECISION_STATUSES", "DECISION_FINISHED_STATUSES", "finished_statuses",
    "ListRowError", "data_path_for", "read_rows", "write_rows",
    "next_item_id", "order_rows", "validate_row", "row_warnings", "as_list", "working_list",
    "working_list_candidates", "record_facts", "join_row", "SHADOWING_FIELDS",
]

#: Where data files live. One per list, named for the list's uid.
LISTS_DIR_REL = Path("vault") / "lists"

#: Every row field name, brief §2 plus §9's tracker gaps. FIXED: an agent chooses
#: from these and never invents one, so two lists are always readable by one tool.
ROW_FIELDS: tuple[str, ...] = (
    "item_id",            # required
    "item_record", "item_text", "item_rank", "item_group", "item_status",
    "item_due_date", "item_owner", "item_priority", "item_size", "item_verdict",
    "item_why", "item_note", "item_evidence", "item_depends_on", "item_relates_to",
    "item_answer",
    "item_type", "item_tags", "item_parent",          # §9 tracker gaps
    "item_added_date", "item_added_by", "item_done_date",
    "item_basis", "item_changed_at", "item_change_id",  # v1.102 slice f015ead18727
    "item_change_context",                               # what the write knew (Argus A199, 1585)
    "item_close_reason",  # f0151830c105: why a finished row finished (tool-written at done/drop)
    "item_handle",        # f0151830c105: what a waiting row waits on (caller-writable)
    "item_accepted_at",   # f0152774be54 AC22: when a decision came into force (tool-written, UTC)
    "item_superseded_at",  # f0152774be54 AC22: when it went out of force (tool-written, UTC; a later step writes it)
    "item_change_log",    # f0152774be54 AC21: a decisions row's change records, each pointer-only (tool-written)
)

#: Written by the tool from the clock and the caller. Never accepted from a caller.
#: The slice's four (f015ead18727, contract item 6): what the agent acted on, when the
#: row last changed, the identity of that change and what the write knew. Then the close
#: reason (f0151830c105 item 7), which only done and drop write, from --reason.
TOOL_WRITTEN_ROW_FIELDS: frozenset[str] = frozenset(
    {"item_added_date", "item_added_by", "item_done_date",
     "item_basis", "item_changed_at", "item_change_id", "item_change_context",
     "item_close_reason",
     # A decision's in-force period (f0152774be54 AC22): from the UTC clock at the decision
     # gesture, never from a caller, so a later `set` can neither type nor rewrite it.
     "item_accepted_at", "item_superseded_at",
     # A decisions row's change records (f0152774be54 AC21), written in the same file replacement as the change
     # they record, so a send cut off after the write still knows what it owes.
     "item_change_log"}
)

#: Every `list_` header name the template offers. Fixed, for the same reason.
LIST_HEADER_FIELDS: tuple[str, ...] = (
    "list_purpose", "list_fields", "list_order", "list_kind", "list_statuses",
    "list_required_fields", "list_custom_fields", "list_status_source",
    "list_start_date", "list_end_date", "list_source", "list_groomed_date",
)

#: Suggested values for `item_status`; a list may declare others in `list_statuses`.
SUGGESTED_STATUSES: tuple[str, ...] = ("open", "waiting", "done", "dropped")

#: Finished ON THIS LIST — never a statement about the record a row points at.
FINISHED_STATUSES: frozenset[str] = frozenset({"done", "dropped"})

#: `list_kind: decisions` (dev-spec f0152774be54): a project's decision list. Its statuses are
#: fixed, and two of them are finished FOR THIS KIND ONLY. They are deliberately not added to
#: FINISHED_STATUSES, which working lists, boot and compaction recovery read and three test files
#: pin: a working list that uses the word "superseded" keeps that row open, exactly as before.
DECISIONS_KIND = "decisions"
DECISION_STATUSES: tuple[str, ...] = ("proposed", "accepted", "superseded", "declined")
DECISION_FINISHED_STATUSES: frozenset[str] = frozenset({"superseded", "declined"})

#: `list_kind: facts` (Argus f015e647b443): a project's facts list. Its rows hold text quoted from sources whose
#: readers may be narrower than the list's, so only lib/project_facts reads or writes them: `read_rows` refuses a
#: facts data file unless asked with `facts=True`, the rows index skips the kind, and tropo-list.py refuses it.
#: A facts row is known by its `row_type`, a field no other kind declares.
FACTS_KIND = "facts"
FACTS_MARKER = "row_type"
FACTS_OBSERVATION_FIELDS: tuple[str, ...] = (
    "obs_id", "row_type", "source_uid", "source_kind", "source_hash", "extraction_hash", "first_line", "last_line",
    "slice_sha256", "span_text", "claim", "source_date", "source_date_basis", "observed_at", "reader", "request_id",
    "metric_id")
#: Part B1: a metric (a question on one basis), a fact revision, and an independent check of one revision.
FACTS_METRIC_FIELDS: tuple[str, ...] = ("metric_id", "row_type", "question_id", "question", "basis", "unit",
                                        "due_date", "due_event", "author", "recorded_at", "request_id")
FACTS_FACT_FIELDS: tuple[str, ...] = (
    "fact_id", "row_type", "metric_id", "period", "value", "as_of", "origin", "change", "observations", "holds_on",
    "holds_on_list", "holds_on_change", "replaces", "note", "support_fingerprint", "author", "recorded_at", "request_id")
FACTS_CHECK_FIELDS: tuple[str, ...] = ("check_id", "row_type", "fact_id", "checker", "outcome", "reason",
                                       "support_fingerprint", "checked_at", "request_id")
#: Every field a facts list declares (each row is validated against its own type's tuple).
FACTS_ROW_FIELDS: tuple[str, ...] = tuple(dict.fromkeys(
    FACTS_OBSERVATION_FIELDS + FACTS_METRIC_FIELDS + FACTS_FACT_FIELDS + FACTS_CHECK_FIELDS))


def finished_statuses(header: Mapping | None) -> frozenset[str]:
    """The statuses that are finished on THIS list, from its kind: the shared set for every kind,
    and for a list of kind decisions its two finished statuses besides."""
    kind = str((header or {}).get("list_kind") or "").strip()
    if kind == DECISIONS_KIND:
        return FINISHED_STATUSES | DECISION_FINISHED_STATUSES
    return FINISHED_STATUSES


class ListRowError(ValueError):
    """A row or data file the caller must correct. Never raised for an absent file."""


def as_list(value) -> list:
    """Coerce a list-valued `list_` header to a real list.

    A header that SHOULD be a sequence can reach a reader as a string — the
    template's front matter carries comment lines, so a cheap scalar scan wins
    where a YAML parse raises, and `["item_type", "item_group"]` arrives as
    eighteen characters. Iterating that yields CHARACTERS, and the caller then
    reports every letter as a missing required field.

    Found the first time a real list was migrated (AC8, Metis's tracker): the
    fixture's rows all carried both required fields, so the correct output was
    silence, and instead every row printed a needs-list of punctuation. A
    synthetic fixture with a hand-built header would never have shown it.
    """
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    text = str(value).strip()
    if text.startswith("[") and text.endswith("]"):
        try:
            return list(json.loads(text))
        except ValueError:
            text = text[1:-1]
    return [part.strip().strip("'\"") for part in text.split(",") if part.strip()]


def data_path_for(vault_root: Path, list_uid: str) -> Path:
    """The data file a list uid owns. One list, one file, named for the uid."""
    return Path(vault_root) / LISTS_DIR_REL / f"{list_uid}.jsonl"


def read_rows(path: Path, *, facts: bool = False) -> list[dict]:
    """Rows in FILE order. An absent file is an empty list, not an error — a list
    is created empty and stays that way until its first `add`.

    A facts list's data file is refused (ListRowError, naming no row) unless `facts`
    is True: only lib/project_facts, which checks every source's readers, reads it.

    A malformed line RAISES. That is deliberate and differs from the studio-ops
    reader, which counts bad lines: there the file is an append-only log where a
    torn tail must not stop a report, here it is a small owned document whose
    corruption the owner must see before writing over it.
    """
    p = Path(path)
    if not p.is_file():
        return []
    rows: list[dict] = []
    for number, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except ValueError as exc:
            raise ListRowError(f"{p}: line {number} is not JSON ({exc})") from exc
        if not isinstance(value, dict):
            raise ListRowError(f"{p}: line {number} is {type(value).__name__}, not a row object")
        if not str(value.get("item_id") or "").strip():
            raise ListRowError(f"{p}: line {number} has no item_id, which every row requires")
        rows.append(value)
    if not facts and any(FACTS_MARKER in row for row in rows):
        raise ListRowError(f"{p} belongs to a facts list, which only `tropo-project.py facts` reads")
    return rows


def write_rows(path: Path, rows: Iterable[Mapping]) -> Path:
    """Rewrite the whole file, in the order given. NEVER appends — see the module
    docstring: the visible conflict is the feature.

    THE FILE IS REPLACED, NEVER TRUNCATED IN PLACE (task f01526afb440). The rows go to
    a temporary file in the same directory, which is flushed to disk and then renamed
    over the data file. A process killed at any point leaves the old file whole or the
    new one whole, and a reader (`show`) opens one or the other, never a half-written
    file. `Path.write_text` truncated first, so a kill or a read between the truncate
    and the last write found an empty or partial list.

    This makes one write whole. It does not stop two writers each rewriting from rows
    the other never saw: the gestures in tropo-list.py re-read and replace under a lock
    for that."""
    requested = Path(path)
    # A symlinked data file is written THROUGH, as the plain write did: the link stays and its target is replaced.
    # The temporary file lives beside the target, so the rename never crosses a filesystem (independent review R2).
    p = Path(os.path.realpath(requested))
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and not os.access(p, os.W_OK):
        # A read-only data file is a refusal, as it was: a replace needs only the folder to be writable, so this
        # check is what keeps a file made read-only protected (independent review R3).
        raise PermissionError(errno.EACCES, "the list data file is not writable", str(requested))
    payload = "".join(json.dumps(dict(r), sort_keys=True) + "\n" for r in rows)
    temporary = p.parent / f".{p.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp"
    try:
        # A file that exists keeps its mode (a private list stays private); a new file gets 0o666 under the
        # process umask, the mode the plain write gave it.
        try:
            kept = stat.S_IMODE(p.stat().st_mode)
        except FileNotFoundError:
            kept = None
        handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            if kept is not None:
                os.fchmod(stream.fileno(), kept)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, p)
    finally:
        if temporary.exists():
            temporary.unlink()
    return requested


def order_rows(rows: list[dict], list_order: str | None) -> list[dict]:
    """Rows in display order. `added` (or anything unknown) keeps file order.

    Rows missing the ordering field sort LAST rather than first: a row nobody has
    ranked is not the most important row on the list, and sorting `None` to the
    front is the quiet way that happens.
    """
    key = (list_order or "").strip()
    if key not in ("item_rank", "item_due_date"):
        return list(rows)

    def sort_key(row: Mapping):
        value = row.get(key)
        if value is None or value == "":
            return (1, 0 if key == "item_rank" else "", str(row.get("item_id") or ""))
        if key == "item_rank":
            try:
                return (0, float(value), str(row.get("item_id") or ""))
            except (TypeError, ValueError):
                return (1, 0, str(row.get("item_id") or ""))
        return (0, str(value), str(row.get("item_id") or ""))

    return sorted(rows, key=sort_key)


def next_item_id(rows: list[dict], prefix: str = "r") -> str:
    """The next free `<prefix><n>`, one past the highest EXISTING number.

    Never `len(rows) + 1`: a list that has had a row dropped would then reuse an
    id, and a reused id silently re-points every `item_depends_on` that named it.
    """
    highest = 0
    for row in rows:
        raw = str(row.get("item_id") or "")
        if raw.startswith(prefix) and raw[len(prefix):].isdigit():
            highest = max(highest, int(raw[len(prefix):]))
    return f"{prefix}{highest + 1}"


def validate_row(row: Mapping, *, list_header: Mapping | None = None,
                 caller_supplied: bool = True) -> None:
    """Raise `ListRowError` if this row may not be written.

    Checks, in the order a caller hits them:
      * `item_id` present;
      * every key is a known `item_` name, or a declared `list_custom_fields` name;
      * a caller never supplies a tool-written field;
      * `list_required_fields` satisfied (AC3's half of the contract);
      * `item_status` inside `list_statuses` when the list declares them.
    """
    if not str(row.get("item_id") or "").strip():
        raise ListRowError("every row needs an item_id")

    header = dict(list_header or {})
    custom = set()
    for entry in as_list(header.get("list_custom_fields")):
        name = entry.get("name") if isinstance(entry, Mapping) else entry
        if name:
            custom.add(str(name))

    for key in row:
        if key in ROW_FIELDS or key in custom:
            continue
        raise ListRowError(
            f"{key!r} is not a shared row field and is not declared in "
            f"list_custom_fields. The names are fixed on purpose — pick from "
            f"{', '.join(ROW_FIELDS[:6])}… or declare it as a custom field.")

    if caller_supplied:
        typed = sorted(TOOL_WRITTEN_ROW_FIELDS & set(row))
        if typed:
            raise ListRowError(
                f"{', '.join(typed)} is written by the tool from the clock and the "
                f"caller, never typed. A typed value is a claim the tool never made.")

    # list_required_fields and list_statuses are NOT checked here. They are
    # WARN-SAFE (AC3, deb77758): the write proceeds and the operator is told.
    # See `row_warnings`. Raising on them would make a half-filled row
    # unwritable, and the brief's whole point is that a list holds what an agent
    # actually knows right now.


def row_warnings(row: Mapping, *, list_header: Mapping | None = None,
                 list_uid: str | None = None) -> list[str]:
    """Soft problems: the write PROCEEDS and the operator is told (AC3).

    Warn-safe is the studio default (`deb77758`): a refusal must earn its
    existence by naming an irreversible harm, and a row missing a field the list
    prefers is not that. A list exists to hold what an agent knows NOW; refusing
    the row would push the note into a commit message or a bus line, which is
    exactly the un-governed drift lists are meant to end.

    Each warn names the ROW, the FIELD and the LIST, because a warn that says
    only "missing required field" cannot be acted on from a scroll-back.
    """
    header = dict(list_header or {})
    where = f" on list {list_uid}" if list_uid else ""
    item = row.get("item_id", "?")
    warnings: list[str] = []

    for field in as_list(header.get("list_required_fields")):
        if not str(row.get(field) or "").strip():
            warnings.append(
                f"[WARN] row {item}{where}: {field} is required by this list "
                f"(list_required_fields) and is empty — written anyway; show marks it")

    if str(header.get("list_kind") or "").strip() == DECISIONS_KIND:
        # f0152774be54, independent read F5: a decisions row carries exactly one of the four, whatever the
        # list declares. Not refused (warn-safe, deb77758); said loudly, naming the row and the four.
        status = row.get("item_status")
        if status not in DECISION_STATUSES:
            shown = repr(status) if status not in (None, "") else "missing"
            warnings.append(
                f"[WARN] row {item}{where}: this is a decisions list, whose rows carry exactly one of "
                f"{', '.join(DECISION_STATUSES)}; this row's item_status is {shown} — written anyway. "
                f"`tropo-project.py decisions <project> show` lists it as not a decision status, with "
                f"its recorded dates and no in-force period")
        return warnings

    statuses = as_list(header.get("list_statuses"))
    if statuses and row.get("item_status"):
        allowed = [s.get("name") if isinstance(s, Mapping) else s for s in statuses]
        if row["item_status"] not in allowed:
            warnings.append(
                f"[WARN] row {item}{where}: item_status {row['item_status']!r} is not "
                f"one of this list's declared statuses ({', '.join(str(a) for a in allowed)}) "
                f"— written anyway; show marks it")
    return warnings


def working_list(vault_root: Path, agent: str) -> dict:
    """An agent's working list, with EXACTLY THREE outcomes and never a guess.

      `{"outcome": "found",      "uid": ..., "rows": [...]}`
      `{"outcome": "absent",     "uid": None, "rows": []}`
      `{"outcome": "unreadable", "uid": ..., "rows": [], "reason": "..."}`

    THE COLLIDING STATE THIS SHAPE EXISTS FOR, and it is `f0156ff72bc9`'s lesson:
    **"absent" and "could not read" must never print alike.** Absent means the
    agent has no working list and the cure is to make one. Unreadable means the
    list is RIGHT THERE with their work in it and one line is corrupt — and if
    that returns "absent", the agent creates a second working list beside the one
    holding everything they were doing. An unreadable file never degrades to an
    empty `found` either: zero rows for a list that has forty is the same lie
    told more quietly.

    Ambiguity — two working lists for one owner — is deliberately NOT an outcome.
    It is caught at `new`, where the tool can WARN and name both while the author
    is present to fix it; a lookup that returns "ambiguous" pushes that decision
    onto every later reader instead.
    """
    root = Path(vault_root)
    candidates = _working_candidates(root, agent)
    if not candidates:
        return {"outcome": "absent", "uid": None, "rows": []}
    uid, data = candidates[0]
    try:
        rows = read_rows(data)
    except ListRowError as exc:
        return {"outcome": "unreadable", "uid": uid, "rows": [], "reason": str(exc)}
    return {"outcome": "found", "uid": uid, "rows": rows}


def _index_list_wrappers(root: Path) -> list[Path] | None:
    """Paths of every list wrapper the CURRENT index knows, or None without an index.

    The index FINDS (9 ms on this Studio against 243 ms reading all 6,106 records);
    each wrapper's own front matter still ASSERTS owner and kind (contract item 8:
    no per-call read of every record)."""
    index = Path(root) / "vault" / "00-index.jsonl"
    if not index.is_file():
        return None
    paths: list[Path] = []
    try:
        with index.open(encoding="utf-8") as stream:
            for raw in stream:
                if '"list"' not in raw:
                    continue
                row = json.loads(raw)
                if row.get("type") == "list" and row.get("path"):
                    paths.append(Path(root) / row["path"])
    except (OSError, ValueError):
        return None
    return paths


def _working_candidates(root: Path, agent: str) -> list[tuple[str, Path]]:
    """(uid, data_path) for every `list_kind: working` list this agent owns.

    The index names the candidates. ABSENCE IS NEVER TAKEN FROM THE INDEX, though:
    an index that lags a fetch would call a list that exists "absent", and the cure
    for absent is to create a working list, which makes a second one beside the
    agent's real one (the colliding state `working_list` exists to prevent). So when
    the index finds none, every record is read before answering absent.
    """
    indexed = _index_list_wrappers(root)
    if indexed is not None:
        found = _assert_working(root, agent, sorted(indexed))
        if found:
            return found
    files = Path(root) / "vault" / "files"
    return _assert_working(root, agent, sorted(files.glob("*.md")) if files.is_dir() else [])


def _front_scalars(text: str) -> dict[str, str]:
    """Top-level scalars of a list wrapper's front matter. A `#` line is a comment, never a
    field, so the commented `# list_kind: working` every template-minted list keeps is not
    a kind. The one copy: _assert_working, iter_list_wrappers and _scan_working_wrappers all
    read a wrapper here (f0151830c105; sa.skeptic 223, note 5, found three)."""
    head = text.split("---", 2)[1] if text.startswith("---") else ""
    fields: dict[str, str] = {}
    for line in head.splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.split("#")[0].strip().strip("'\"")
    return fields


def _assert_working(root: Path, agent: str, paths) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "type: list" not in text or "list_kind: working" not in text:
            continue
        fields = _front_scalars(text)
        if (fields.get("type") == "list" and fields.get("list_kind") == "working"
                and str(fields.get("owner") or "") == agent):
            uid = str(fields.get("uid") or path.stem)
            found.append((uid, Path(root) / fields.get("data_path", f"vault/lists/{uid}.jsonl")))
    return found


def working_list_candidates(vault_root: Path, agent: str) -> list[str]:
    """Every working-list uid this agent owns. `new` uses it to WARN when a second
    one is about to exist — the moment the author can still fix it."""
    return [uid for uid, _ in _working_candidates(Path(vault_root), agent)]


#: Row fields that deliberately SHADOW a record field (guard rail 1). Both values
#: are shown, labelled, and a difference is marked — an `item_` field never
#: overrides the record's own.
SHADOWING_FIELDS: dict[str, str] = {
    "item_owner": "owner",
    "item_status": "status",
    "item_size": "size",
    "item_due_date": "due_date",
}


def record_facts(vault_root: Path, record_uid: str) -> dict:
    """A record's OWN facts, read LIVE from its source front matter (AC4).

    Never from a copy, and never from the index — the index is a per-clone derived
    product that lags, so a list showing a status from it would break guard rail 1
    through the back door.

    Returns `{}` when the record does not resolve: an absent record is a fact to
    print, not an exception that stops the whole list.
    """
    files = Path(vault_root) / "vault" / "files"
    if not files.is_dir() or not record_uid:
        return {}
    hits = sorted(files.glob(f"*{record_uid}*.md"))
    if not hits:
        return {}
    try:
        text = hits[0].read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    facts: dict[str, Any] = {}
    for line in text[4:text.index("\n---", 3)].splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition(":")
            facts[key.strip()] = value.split("#")[0].strip().strip("'\"")
    return facts


def join_row(vault_root: Path, row: Mapping) -> dict:
    """One row joined to its record, with every shadowed field labelled.

    Returns `{"row", "record", "shadowed", "record_uid", "record_missing"}`. A
    caller renders it; this decides nothing about presentation.
    """
    uid = str(row.get("item_record") or "").strip()
    facts = record_facts(vault_root, uid) if uid else {}
    shadowed: dict[str, dict] = {}
    for item_field, record_field in SHADOWING_FIELDS.items():
        if item_field not in row:
            continue
        theirs = facts.get(record_field)
        mine = row.get(item_field)
        shadowed[item_field] = {
            "row": mine, "record": theirs,
            "differs": theirs is not None and str(theirs) != str(mine),
        }
    return {"row": dict(row), "record": facts, "shadowed": shadowed,
            "record_uid": uid or None, "record_missing": bool(uid) and not facts}


# ---------------------------------------------------------------------------
# AC6 — the rows table. Rows must be queryable ACROSS lists.
#
# The brief's §9 named this the one STRUCTURAL gap the Jira pressure test
# exposed: "mine, not done, by rank" is a question about every list at once, and
# it is the same question a booting agent asks — "what is on my plate?". A
# per-list reader cannot answer it, so the index carries the rows.
#
# The table is DERIVED and disposable, like every other index surface. The data
# files are the truth; this is a projection of them, rebuilt from source.
# ---------------------------------------------------------------------------

LIST_ROWS_SCHEMA = """
CREATE TABLE IF NOT EXISTS list_rows (
    list_uid    TEXT NOT NULL,
    item_id     TEXT NOT NULL,
    item_rank   INTEGER,
    item_status TEXT,
    item_owner  TEXT,
    item_record TEXT,
    item_group  TEXT,
    list_owner  TEXT,
    PRIMARY KEY (list_uid, item_id)
)
"""

LIST_ROWS_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_list_rows_owner ON list_rows(item_owner)",
    "CREATE INDEX IF NOT EXISTS idx_list_rows_list ON list_rows(list_uid)",
    "CREATE INDEX IF NOT EXISTS idx_list_rows_record ON list_rows(item_record)",
)


def iter_list_wrappers(vault_root: Path):
    """(list_uid, list_owner, data_path) for every list wrapper in the vault, except a facts
    list: the rows index never takes its rows (Argus f015e647b443)."""
    files = Path(vault_root) / "vault" / "files"
    if not files.is_dir():
        return
    for path in sorted(files.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "type: list" not in text:
            continue
        fields = _front_scalars(text)
        if fields.get("type") != "list" or fields.get("list_kind") == FACTS_KIND:
            continue
        uid = str(fields.get("uid") or path.stem)
        yield uid, str(fields.get("owner") or ""), Path(vault_root) / fields.get(
            "data_path", f"vault/lists/{uid}.jsonl")


def list_row_tuples(vault_root: Path, only_list_uid: str | None = None) -> list[tuple]:
    """Rows for the table, from SOURCE data files. One list, or every list.

    An unreadable data file contributes NOTHING and does not raise: a corrupt
    list must not take the whole index build down with it. The list's own reader
    (`working_list`) is where that corruption is reported to its owner, loudly
    and by name.
    """
    out: list[tuple] = []
    for uid, owner, data in iter_list_wrappers(vault_root):
        if only_list_uid and uid != only_list_uid:
            continue
        try:
            rows = read_rows(data)
        except ListRowError:
            continue
        for row in rows:
            rank = row.get("item_rank")
            try:
                rank = int(rank) if rank not in (None, "") else None
            except (TypeError, ValueError):
                rank = None
            out.append((
                uid, str(row.get("item_id")), rank,
                row.get("item_status"), row.get("item_owner"),
                row.get("item_record"), row.get("item_group"), owner,
            ))
    return out


def write_list_rows(conn, vault_root: Path, only_list_uid: str | None = None) -> int:
    """Create the table and (re)write rows. Returns the row count written.

    With `only_list_uid`, ONLY that list's rows are replaced — the whole point of
    `--only`: one gesture on one list must not cost a full re-read of every list
    in the vault.
    """
    conn.execute(LIST_ROWS_SCHEMA)
    for statement in LIST_ROWS_INDEXES:
        conn.execute(statement)
    if only_list_uid:
        conn.execute("DELETE FROM list_rows WHERE list_uid = ?", (only_list_uid,))
    else:
        conn.execute("DELETE FROM list_rows")
    tuples = list_row_tuples(vault_root, only_list_uid)
    conn.executemany(
        "INSERT OR REPLACE INTO list_rows VALUES (?,?,?,?,?,?,?,?)", tuples)
    return len(tuples)


def query_mine(conn, agent: str) -> list[dict]:
    """"Mine, not finished, by rank" — across every list (AC6).

    A row is MINE when `item_owner` is me, OR the LIST's owner is me and the row
    names no owner of its own. That second clause is what makes a personal list
    work without stamping an owner on all forty of its rows.

    Finished is `done` or `dropped` — ON THAT LIST. This says nothing about
    whether the record a row points at is open work; that question belongs to
    `lib/open_work.py` and is answered from records (guard rail 2).
    """
    finished = ",".join("?" for _ in sorted(FINISHED_STATUSES))
    cursor = conn.execute(
        f"""
        SELECT list_uid, item_id, item_rank, item_status, item_owner, item_record
          FROM list_rows
         WHERE (item_owner = ?
                OR (list_owner = ? AND (item_owner IS NULL OR item_owner = '')))
           AND (item_status IS NULL OR item_status NOT IN ({finished}))
         ORDER BY CASE WHEN item_rank IS NULL THEN 1 ELSE 0 END, item_rank, item_id
        """,
        (agent, agent, *sorted(FINISHED_STATUSES)),
    )
    keys = ("list_uid", "item_id", "item_rank", "item_status", "item_owner", "item_record")
    return [dict(zip(keys, row)) for row in cursor.fetchall()]


# ---------------------------------------------------------------------------
# v1.102 slice f015ead18727 — THE BASIS: what the agent acted on (contract item 4).
#
# A row records the agent's next action; the basis records what that action was
# decided against, so a later reader can tell "still current" from "the world
# moved under it". It is a READABLE string, never a hash: a warning must be able
# to name the field that changed, old to new, and a hash can only say "different".
#
# WHAT IS IN IT, and the two directions it can be wrong in:
#   * the record's status, state, owner and assignee — its state tuple, NOT the
#     whole file. A roadmap placement rewrites `target_release:` and `modified:`
#     stamps move constantly; a whole-file hash would read every placed row stale
#     at once and turn the mark into noise (false stale).
#   * each dependency target's status and state (a dependency closing matters);
#   * the latest ruling or decision on the record, its member_of chain, or a
#     dependency — a ruling on the parent that reverses the task must mark the row
#     stale (false current, if left out). The vault-entity's inbox project is
#     excluded: 311 records sit in it, and a decision there governs none of them.
# ---------------------------------------------------------------------------

#: How far up member_of the judgment scope reaches. The builder's choice (the spec
#: leaves it open): four covers task -> project -> program -> release plan with one
#: level to spare, and a cycle is visited once whatever the depth.
MEMBER_OF_DEPTH = 4

#: Which events are judgments, and which events are ABOUT a scope, are answered in
#: lib/work_activity (dev-spec f0151830c105 item 3): `is_judgment` (a ruling, a decision,
#: or a row change that carries one), its raw-line hint set, and `about_any`. This module
#: keeps no type list and no join of its own.

#: A governed uid inside free dependency text, whole. The shape is the authority's
#: (lib.governed_path's extraction pattern), never written here: the text is lower-cased
#: before the match, and test_uid_shape_has_one_home found this line carrying the lengths
#: itself (talos-t100, 2026-09-29; the literal was talos-t95's).
_UID_RE = re.compile(rf"(?<![0-9a-z])(?:{UID_HEX_PATTERN})(?![0-9a-z])")
#: A row-id reference (r12). Out of the slice's scope, and the token says so.
_ROW_ID_RE = re.compile(r"(?<![0-9a-z])r\d+(?![0-9a-z])")

BASIS_NONE = "none"
BASIS_SOURCES = ("agent", "write-time")


def dependency_uids(value) -> tuple[list[str], bool]:
    """(governed uids in order, whether any row-id dependency was present).

    `item_depends_on` is stored in several shapes in the wild — a list, JSON in a
    string, prose — so the uids are taken from whatever is there and the rest is
    ignored. Row ids (r12) are reported, not resolved: the slice leaves them out
    and the token records that it did.
    """
    if value is None or value == "":
        return [], False
    if isinstance(value, (list, tuple)):
        text = " ".join(str(v) for v in value)
    else:
        text = str(value)
    seen: list[str] = []
    for match in _UID_RE.findall(text.lower()):
        if match not in seen:
            seen.append(match)
    return seen, bool(_ROW_ID_RE.search(text.lower()))


class _Records:
    """Record front matter, read from source, with the directory listed once.

    `record_facts` globs `vault/files` per call; a basis touches the record, its
    dependencies and its member_of chain, so one listing per computation keeps
    that to a single directory read (contract item 8: no per-call walk of every
    record's contents).
    """

    def __init__(self, vault_root: Path):
        self.root = Path(vault_root)
        files = self.root / "vault" / "files"
        self._names = sorted(p.name for p in files.glob("*.md")) if files.is_dir() else []
        self._cache: dict[str, dict] = {}

    def path(self, uid: str) -> Path | None:
        for name in self._names:
            if uid in name:
                return self.root / "vault" / "files" / name
        return None

    def front(self, uid: str) -> dict:
        """The record's front matter, PARSED AS YAML, with a `_read` state.

        `_read` is `ok`, `missing` (no file for the uid) or `unreadable` (a file whose
        front matter does not parse to a mapping). A line scan was here first and
        was wrong in exactly the way that matters: `member_of:` followed by an
        indented flow list (`["cd1fcd25"]`, the shape the dev-spec template writes)
        read as no parents, so a ruling on the parent read as no judgment at all
        (Metis G147 probe, events 803 and 805; Argus A198's route 1575). Real records
        use block, flow and quoted forms; only a parser reads them alike.
        """
        if uid in self._cache:
            return self._cache[uid]
        path = self.path(uid) if uid else None
        facts: dict[str, Any] = {"_read": "missing"}
        if path is not None:
            facts = {"_read": "unreadable"}
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                text = ""
            if text.startswith("---") and "\n---" in text[3:]:
                from lib import fast_yaml
                try:
                    parsed = fast_yaml.safe_load(text[4:text.index("\n---", 3)])
                except Exception:  # noqa: BLE001 — any parser failure is "unreadable", named
                    parsed = None
                if isinstance(parsed, dict):
                    facts = dict(parsed)
                    facts["_read"] = "ok"
        self._cache[uid] = facts
        return facts

    def scalar(self, uid: str, key: str) -> str | None:
        """One front-matter value as text, or None when absent."""
        value = self.front(uid).get(key)
        return None if value is None else str(value)

    def parents(self, uid: str) -> list[str] | None:
        """`member_of` as uids; [] when there is none; None when it is not a list or a
        single uid (a shape nothing can walk)."""
        value = self.front(uid).get("member_of")
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, (list, tuple)):
            return [str(v).strip() for v in value if str(v).strip()]
        return None


def inbox_project_uid(vault_root: Path) -> str | None:
    """The vault-entity's declared inbox project, or None.

    The index FINDS the vault-entity; its own front matter ASSERTS the field
    (Mike's rule of 2026-08-27, and the minter's own route). With no index, the
    entity is found by reading source files that name `subtype: vault-entity`.
    """
    root = Path(vault_root)
    candidates: list[Path] = []
    index = root / "vault" / "00-index.jsonl"
    if index.is_file():
        try:
            for raw in index.read_text(encoding="utf-8").splitlines():
                if '"vault-entity"' not in raw:
                    continue
                row = json.loads(raw)
                if row.get("subtype") == "vault-entity" and row.get("path"):
                    candidates.append(root / row["path"])
        except (OSError, ValueError):
            candidates = []
    if not candidates:
        files = root / "vault" / "files"
        for path in sorted(files.glob("*.md")) if files.is_dir() else []:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "subtype: vault-entity" in text:
                candidates.append(path)
    declared = []
    from lib import fast_yaml
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        if not text.startswith("---") or "\n---" not in text[3:]:
            continue
        try:
            facts = fast_yaml.safe_load(text[4:text.index("\n---", 3)])
        except Exception:  # noqa: BLE001 — an unparseable entity declares nothing
            continue
        if not isinstance(facts, dict) or facts.get("subtype") != "vault-entity":
            continue
        if str(facts.get("state") or "active").lower() in ("archived", "retired", "deprecated", "cancelled"):
            continue
        if facts.get("inbox_project"):
            declared.append(str(facts["inbox_project"]))
    return declared[0] if len(set(declared)) == 1 else None


#: The member_of chain's reading, named in the token. Only `complete` can ever be
#: current: a chain the walk could not finish is not evidence that no ruling
#: governs the row (Argus A198's route 1575: unreadable, depth-limited and absent
#: are distinct and never read as current).
CHAIN_COMPLETE = "complete"


def walk_scope(vault_root: Path, record_uid: str, depends_on=None, *,
               records: _Records | None = None, depth: int = MEMBER_OF_DEPTH,
               exclude: str | None | object = ...) -> tuple[list[str], str]:
    """(scope, chain) — the uids whose rulings govern a row, and how the walk went.

    Scope: the record, its member_of chain to `depth` (the inbox project excluded,
    a cycle visited once and never raised), and the dependency targets.
    Chain: `complete`; `missing:<uid>` (a uid in the chain has no file);
    `unreadable:<uid>` (its front matter does not parse, or its member_of is not a
    list); or `depth-limited` (parents remained past `depth`). The first failure
    in walk order is the one named.
    """
    records = records or _Records(vault_root)
    inbox = inbox_project_uid(vault_root) if exclude is ... else exclude
    scope: list[str] = []
    chain = CHAIN_COMPLETE

    def keep(uid: str) -> bool:
        if not uid or uid in scope or uid == inbox:
            return False
        scope.append(uid)
        return True

    def note(state: str) -> None:
        nonlocal chain
        if chain == CHAIN_COMPLETE:
            chain = state

    keep(record_uid)
    frontier = [record_uid] if record_uid else []
    for _ in range(depth):
        nxt: list[str] = []
        for uid in frontier:
            read = records.front(uid)["_read"]
            if read != "ok":
                note(f"{read}:{uid}")
                continue
            parents = records.parents(uid)
            if parents is None:
                note(f"unreadable:{uid}")
                continue
            for parent in parents:
                if keep(parent):
                    nxt.append(parent)
        frontier = nxt
        if not frontier:
            break
    else:
        # The loop ran out of depth, not of parents: anything still waiting to be
        # walked has parents of its own the scope never saw.
        if any(records.parents(uid) for uid in frontier if records.front(uid)["_read"] == "ok"):
            note("depth-limited")
        for uid in frontier:
            if records.front(uid)["_read"] != "ok":
                note(f"{records.front(uid)['_read']}:{uid}")
    for dep in dependency_uids(depends_on)[0]:
        keep(dep)
    return scope, chain


def judgment_scope(vault_root: Path, record_uid: str, depends_on=None, **kwargs) -> list[str]:
    """The scope alone; see `walk_scope` for how the walk went."""
    return walk_scope(vault_root, record_uid, depends_on, **kwargs)[0]


def read_judgments(vault_root: Path, scope: Iterable[str], *, own_row=None) -> dict:
    """The latest ruling or decision on any uid in `scope`, FROM THE STREAM FILES.

    Returns `{"status": "ok", "latest": event | None}` or
    `{"status": "unavailable", "reason": ...}`. Unavailable is never read as
    "no judgment": a basis computed over it reads unconfirmed, never current.

    Source (contract item 5 as ruled by argus-a198, evt_b51c083be28ac6fe_00001573):
    the committed event files, ALWAYS, through the Studio's one raw line reader,
    substring-filtered to the two judgment types and parsed only where they match.
    The events index is never a basis source. Item 5 as locked fell back to the
    streams only when the index was incomplete, and AC6 then asserted
    "unconfirmed" with the index deleted: two verdicts for one state. A full scan
    of this Studio's 18 MB of streams takes 0.074 s, so the index buys nothing
    here, and a clone's lagging index can no longer make a basis read wrong.
    """
    return latest_judgment(load_judgments(vault_root), scope, own_row=own_row)


def load_judgments(vault_root: Path) -> dict:
    """Every judgment on the committed bus, read ONCE: `{"status": "ok", "events":
    [...]}` or `{"status": "unavailable", "reason": ...}`. A reader over many rows loads
    once and asks `latest_judgment` per row.

    A judgment is what `work_activity.is_judgment` says it is: a ruling, a decision, or
    a row change that carries a decision (f0151830c105). The raw prefilter is its hint
    set, the three type names, so every row change reaches the payload gate."""
    from lib import event_identity
    from lib.work_activity import JUDGMENT_TYPE_HINTS, is_judgment
    events = []
    try:
        for _source_path, raw in event_identity.iter_raw_event_lines(Path(vault_root)):
            if not any(hint in raw for hint in JUDGMENT_TYPE_HINTS):
                continue
            event = json.loads(raw)
            if isinstance(event, dict) and is_judgment(event):
                events.append(event)
    except (OSError, UnicodeError, ValueError) as exc:
        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}
    return {"status": "ok", "events": events}


def own_row_key(list_uid, row: Mapping) -> tuple[str, str]:
    """The identity a row's own decisions carry: its list's WRAPPER uid and its item id
    (f0151830c105 item 5). Keyed on what no later gesture moves: generated item ids are
    never reused, while item_change_id is rewritten by every change."""
    return (str(list_uid or ""), str(row.get("item_id") or ""))


def _is_own_row_change(event, own_row) -> bool:
    """A row event on this very row: never a change to the row, only its basis."""
    data = event.get("data")
    return (own_row is not None and event.get("type") == "tropo.list.row_changed"
            and isinstance(data, dict)
            and (str(data.get("list") or ""), str(data.get("row") or "")) == tuple(own_row))


def latest_judgment(loaded: dict, scope: Iterable[str], *, own_row=None) -> dict:
    """The latest loaded judgment ABOUT a uid in scope (work_activity.about_any: a work
    reference or a legacy key, never an addressed subject); `{"status", "latest"}` in
    `read_judgments`' shape. `own_row`, from `own_row_key`, skips the row's own decisions,
    which are its basis and never a change to it (f0151830c105 item 5)."""
    if loaded.get("status") != "ok":
        return {"status": "unavailable", "reason": loaded.get("reason")}
    from lib import event_identity
    from lib.work_activity import about_any
    latest = None
    for event in about_any(loaded["events"], scope):
        if _is_own_row_change(event, own_row):
            continue
        key = (str(event.get("time") or ""), event_identity.immutable_event_uid(event))
        if latest is None or key > latest[0]:
            latest = (key, event)
    return {"status": "ok", "latest": latest[1] if latest else None}


def _clean(value) -> str:
    """A token value: never empty, never carrying the token's own separators."""
    text = "" if value is None else str(value).strip()
    return (text or "-").replace(";", ",").replace("=", ":").replace("\n", " ")


def basis_token(vault_root: Path, row: Mapping, *, source: str = "write-time",
                records: _Records | None = None, judgments: dict | None = None,
                loaded: dict | None = None, inbox: str | None | object = ...,
                own_row=None) -> str:
    """The readable basis for a row: `<source>:v=1;record=...;status=...;...`.

    `none` for a row without a record: there is nothing to be current against,
    and the row still leaves history (its event), just no stale mark. `own_row`
    (`own_row_key`) keeps the row's own decisions out of its judgment; a caller that
    omits it gets the first slice's behavior.
    """
    if source not in BASIS_SOURCES:
        raise ValueError(f"basis source must be one of {BASIS_SOURCES}, not {source!r}")
    record = str(row.get("item_record") or "").strip()
    if not record:
        return BASIS_NONE
    records = records or _Records(vault_root)
    facts = records.front(record)
    pairs: list[tuple[str, str]] = [("v", "1"), ("record", record)]
    if facts["_read"] != "ok":
        pairs.append(("record.read", facts["_read"]))
    for key in ("status", "state", "owner"):
        pairs.append((key, _clean(records.scalar(record, key))))
    pairs.append(("assignee", _clean(records.scalar(record, "assigned_to")
                                     or records.scalar(record, "requested_of"))))
    deps, row_deps = dependency_uids(row.get("item_depends_on"))
    for dep in deps:
        read = records.front(dep)["_read"]
        pairs.append((f"dep.{dep}", read if read != "ok" else
                      f"{_clean(records.scalar(dep, 'status'))}/{_clean(records.scalar(dep, 'state'))}"))
    if row_deps:
        pairs.append(("dep.rows", "not-covered"))
    scope, chain = walk_scope(vault_root, record, row.get("item_depends_on"), records=records,
                              exclude=inbox)
    pairs.append(("chain", chain))
    if judgments is None:
        judgments = (latest_judgment(loaded, scope, own_row=own_row) if loaded is not None
                     else read_judgments(vault_root, scope, own_row=own_row))
    if judgments.get("status") != "ok":
        pairs.append(("judgment", "unavailable"))
    elif judgments.get("latest") is None:
        pairs.append(("judgment", "none"))
    else:
        from lib import event_identity
        pairs.append(("judgment", event_identity.immutable_event_uid(judgments["latest"])))
    return f"{source}:" + ";".join(f"{k}={v}" for k, v in pairs)


def parse_basis(token: str | None) -> tuple[str | None, dict]:
    """(source, ordered fields). `none` and empty give (None, {})."""
    text = str(token or "").strip()
    if not text or text == BASIS_NONE:
        return None, {}
    source, _, body = text.partition(":")
    if source not in BASIS_SOURCES:
        return None, {}
    fields: dict[str, str] = {}
    for part in body.split(";"):
        key, sep, value = part.partition("=")
        if sep:
            fields[key] = value
    return source, fields


def basis_diff(old: str | None, new: str | None) -> list[str]:
    """Each field that differs between two tokens, old to new, in token order.

    The source prefix (agent / write-time) is not a difference in the world, so it
    is not reported; `v` changing is. An empty list means the same world.
    """
    _s1, a = parse_basis(old)
    _s2, b = parse_basis(new)
    changes = []
    for key in list(a) + [k for k in b if k not in a]:
        if a.get(key) != b.get(key):
            changes.append(f"{key}: {a.get(key, '(absent)')} -> {b.get(key, '(absent)')}")
    return changes


def same_basis(old: str | None, new: str | None) -> bool:
    """Equal worlds: every field equal, whatever the source prefix."""
    return parse_basis(old)[1] == parse_basis(new)[1] and bool(parse_basis(old)[1])


# ---------------------------------------------------------------------------
# v1.102 slice, contract items 5 and 8: THE ONE POSITION READER (AC6).
#
# Boot, the work page and (in a later contract) recovery all ask "what is this
# agent doing next, on what basis, and who said so?" — through this function, so
# they cannot disagree. HONEST PROVENANCE OVER APPARENT FRESHNESS: a position whose
# basis cannot be confirmed says "unconfirmed"; it never reads "current" because a
# source it needed was missing.
# ---------------------------------------------------------------------------

BASIS_CURRENT = "current"
BASIS_STALE = "stale"
BASIS_UNCONFIRMED = "unconfirmed"
BASIS_NO_RECORD = "none"


def _newer_readable_judgment(before: str | None, after: str | None, loaded: dict | None) -> bool:
    """Prove a newly observed judgment despite incomplete parent discovery.

    A surviving older event is not evidence that the latest ruling disappeared.
    Compare the same event ordering as latest_judgment, using the already-read bus.
    """
    if not after or after in ("none", "unavailable"):
        return False
    if before == "none":
        return True
    if not loaded or loaded.get("status") != "ok":
        return False
    from lib import event_identity
    keys = {event_identity.immutable_event_uid(event):
            (str(event.get("time") or ""), event_identity.immutable_event_uid(event))
            for event in loaded["events"]}
    return before in keys and after in keys and keys[after] > keys[before]


def basis_state(stored: str | None, now: str, *, loaded: dict | None = None) -> tuple[str, list[str]]:
    """(state, what changed) for a row's stored basis against one computed now.

    * `none` — the row has no record: nothing to be current against.
    * `stale` — a field the world could read differs (status, owner, a dependency,
      a newer ruling…). A difference is evidence whatever the token's source.
    * `unconfirmed` — no stored basis; or the world could not be read completely now
      (judgment unavailable, a member_of chain not `complete`, or the record or a
      required dependency unreadable/missing)
      and no readable field differs; or the stored token is `write-time:` (the agent
      never said what it read).
    * `current` — the agent passed what it read, and every field equals the world
      read completely now.
    """
    if now == BASIS_NONE:
        return BASIS_NO_RECORD, []
    source, stored_fields = parse_basis(stored)
    if not stored_fields:
        return BASIS_UNCONFIRMED, ["no basis stored on this row"]
    _s, now_fields = parse_basis(now)
    dependency_gaps = {key: value for key, value in now_fields.items()
                       if key.startswith("dep.") and value in ("missing", "unreadable")}
    incomplete = (now_fields.get("judgment") == "unavailable"
                  or now_fields.get("chain", CHAIN_COMPLETE) != CHAIN_COMPLETE
                  or "record.read" in now_fields or bool(dependency_gaps))
    changes = basis_diff(stored, now)
    if incomplete:
        # A failed read is not a new field value. Keep differences in facts we
        # did read (including a newer judgment), but do not turn unknown data
        # into either a confirmed basis or a fabricated change.
        unreadable_fields = {"chain", "record.read", *dependency_gaps}
        if now_fields.get("judgment") == "unavailable":
            unreadable_fields.add("judgment")
        if (now_fields.get("chain", CHAIN_COMPLETE) != CHAIN_COMPLETE
                and not _newer_readable_judgment(stored_fields.get("judgment"),
                                                 now_fields.get("judgment"), loaded)):
            unreadable_fields.add("judgment")
        if "record.read" in now_fields:
            unreadable_fields.update(("status", "state", "owner", "assignee"))
        changes = [c for c in changes if c.split(":", 1)[0] not in unreadable_fields]
        gaps = []
        if now_fields.get("judgment") == "unavailable":
            gaps.append("judgment=unavailable")
        if now_fields.get("chain", CHAIN_COMPLETE) != CHAIN_COMPLETE:
            gaps.append(f"chain={now_fields['chain']}")
        if "record.read" in now_fields:
            gaps.append(f"record.read={now_fields['record.read']}")
        gaps.extend(f"{key}={value}" for key, value in dependency_gaps.items())
        explanation = f"could not read the world completely: {', '.join(gaps)}"
        return (BASIS_STALE, changes + [explanation]) if changes else (BASIS_UNCONFIRMED, [explanation])
    if changes:
        return BASIS_STALE, changes
    if source != "agent":
        return BASIS_UNCONFIRMED, ["basis written at write time; the agent did not pass what it read"]
    return BASIS_CURRENT, []


def load_row_changes(vault_root: Path) -> dict:
    """Every tropo.list.row_changed on the committed bus, by change id, EARLIEST
    event kept (one change re-sent from two clones has two events; readers take the
    earliest). `{"status": "ok", "by_change": {...}}` or unavailable."""
    from lib import event_identity
    by_change: dict[str, dict] = {}
    try:
        for _source, raw in event_identity.iter_raw_event_lines(Path(vault_root)):
            if "tropo.list.row_changed" not in raw:
                continue
            event = json.loads(raw)
            data = event.get("data") if isinstance(event, dict) else None
            if event.get("type") != "tropo.list.row_changed" or not isinstance(data, dict):
                continue
            change = str(data.get("change_id") or "")
            key = (str(event.get("time") or ""), event_identity.immutable_event_uid(event))
            if change and (change not in by_change or key < by_change[change][0]):
                by_change[change] = (key, event)
    except (OSError, UnicodeError, ValueError) as exc:
        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}
    return {"status": "ok", "by_change": {k: v[1] for k, v in by_change.items()}}


def provenance(row: Mapping, changes: dict) -> dict:
    """Who recorded this row's current state, when, on what basis — or which kind of
    nothing: `recorded`, `unrecorded change` (the row changed and no event carries
    it), `none recorded` (the row predates the event), or `unavailable`."""
    change = str(row.get("item_change_id") or "")
    if changes.get("status") != "ok":
        return {"state": "unavailable", "change_id": change or None, "why": changes.get("reason")}
    if not change:
        return {"state": "none recorded", "change_id": None}
    event = changes["by_change"].get(change)
    if event is None:
        return {"state": "unrecorded change", "change_id": change,
                "changed_at": row.get("item_changed_at")}
    from lib import event_identity
    data = event.get("data") or {}
    source = str(event.get("source") or "")
    event_uid = event_identity.immutable_event_uid(event)
    result = {"state": "recorded", "change_id": change, "event": event_uid,
              "author": source.rsplit("/", 1)[-1] if source.startswith("/agents/") else source,
              "time": event.get("time"), "changed_at": data.get("changed_at"),
              "basis": data.get("basis")}
    # f0151830c105 item 8a: the decision the row's current recorded change carries.
    decision = data.get("decision")
    if isinstance(decision, dict) and str(decision.get("call") or "").strip():
        result["decision"] = {"call": decision.get("call"), "reason": decision.get("reason"),
                              "made_by": decision.get("made_by"), "event": event_uid}
    return result


_STAMP = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?)?\s*(Z|[+-]\d{2}:?\d{2})?$")


def parse_stamp(text):
    """A list or lineage stamp read as a time (UTC), or None when it is not one: a full ISO stamp with or without fractional seconds
    and a Z or an offset, or a bare date (the start of that day). Read as a time, never compared as text: "10:00:00.5Z" is later than
    "10:00:00Z" but sorts before it as text. Python 3.9's `fromisoformat` takes neither a Z nor a fraction of other than 3 or 6 digits,
    so this does not use it."""
    from datetime import datetime, timedelta, timezone
    m = _STAMP.match(str(text or "").strip())
    if not m:
        return None
    year, month, day, hour, minute, second, fraction, zone = m.groups()
    try:
        value = datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0),
                         int((fraction or "0")[:6].ljust(6, "0")), tzinfo=timezone.utc)
        if zone and zone != "Z":
            digits = zone[1:].replace(":", "")
            offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
            value = value - offset if zone[0] == "+" else value + offset
    except (ValueError, OverflowError):
        # An out-of-range stamp (year 1 with an offset, year 9999 with one) is "not a time", never an exception: this runs on
        # every boot and every recovery, and one odd row must not cost the whole working position.
        return None
    return value


def recent_window_start(vault_root: Path, agent: str):
    """Where "recent" begins for an agent's position: the `at` of its PREDECESSOR's `born` line in `agents/<agent>/lineage.jsonl` (this
    generation and the one before it), or this generation's own when it has no predecessor, or None when the lineage cannot say. Only
    `born` lines count; a retire line, a baseline line or a torn line is not a birth. Never raises: a position that cannot find its
    window is read in rank order, as it always was (f0155821f22d, Argus A219 24 Oct 2026)."""
    firsts = {}          # generation -> the stamp of its FIRST birth line (a generation can be born twice in a row)
    try:
        text = (Path(vault_root) / "agents" / str(agent) / "lineage.jsonl").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("t") == "born" and parse_stamp(entry.get("at")) is not None:
            firsts.setdefault(str(entry.get("gen") or ""), str(entry["at"]))
    if not firsts:
        return None
    # The previous DISTINCT generation's first birth, else this generation's own. A second birth line for the generation that is
    # already live (the re-birth of a generation) must not make the window start at it and drop the predecessor's rows.
    stamps = list(firsts.values())
    return stamps[-2] if len(stamps) >= 2 else stamps[-1]


def _row_changed_at(row: Mapping):
    """When a row was last written: its change stamp, else the date it was added, else None."""
    return parse_stamp(row.get("item_changed_at")) or parse_stamp(row.get("item_added_date"))


def _id_number(row: Mapping) -> int:
    digits = re.sub(r"\D", "", str(row.get("item_id") or ""))
    return int(digits) if digits else 0


def open_position(vault_root: Path, agent: str, cap: int | None = None, recent_since: str | None = None) -> dict:
    """An agent's unfinished working-list rows, in list order, each joined live.

    `{"outcome": found|absent|unreadable, "uid", "rows": [...], "open_count": n,
    "cap", "omitted"}`. Each row: its own words and ids, its record's live facts,
    `record_closed` (closed or archived; THE ROW STAYS LISTED, because a follow-up row
    is not finished by its record closing — Metis 791), `basis_state` with what
    changed, and `provenance`. A row with no `item_status` is open (the capsule makes
    status optional, and `add` stamps none).

    `recent_since` (f0155821f22d): a stamp. Rows written at or after it come FIRST, newest first, and the rest follow in rank order;
    the cap applies to the whole sequence. Without it, or with a value that is not a time, the order is rank order exactly as before.
    The facts about the window are on the RESULT (`recent_since`, `recent_count` of all open rows, `recent_ids` of the shown ones),
    never on a row entry, whose shape boot and the roadmap pin. On a long-lived list the ranked rows are the oldest ones: a position
    that is read to recover "what was I doing" must not cut this generation's own rows behind them.
    """
    root = Path(vault_root)
    found = working_list(root, agent)
    result = {"outcome": found["outcome"], "uid": found.get("uid"), "rows": [],
              "open_count": 0, "cap": cap, "omitted": 0}
    if found["outcome"] != "found":
        if found.get("reason"):
            result["reason"] = found["reason"]
        return result
    open_rows = order_rows([r for r in found["rows"]
                            if str(r.get("item_status") or "") not in FINISHED_STATUSES],
                           "item_rank")
    window = parse_stamp(recent_since)
    recent_rows = []
    if window is not None:
        recent_rows = sorted((r for r in open_rows if _row_changed_at(r) is not None and _row_changed_at(r) >= window),
                             key=lambda r: (_row_changed_at(r), _id_number(r)), reverse=True)
        recent_keys = {id(r) for r in recent_rows}
        open_rows = recent_rows + [r for r in open_rows if id(r) not in recent_keys]
        result["recent_since"] = str(recent_since)
        result["recent_count"] = len(recent_rows)
    result["open_count"] = len(open_rows)
    shown = open_rows if cap is None else open_rows[:max(cap, 0)]
    result["omitted"] = len(open_rows) - len(shown)
    if window is not None:
        shown_keys = {id(r) for r in shown}
        result["recent_ids"] = [r.get("item_id") for r in recent_rows if id(r) in shown_keys]
    records = _Records(root)
    inbox = inbox_project_uid(root)
    loaded = load_judgments(root)
    changes = load_row_changes(root)
    for row in shown:
        result["rows"].append(_position_entry(root, found["uid"], row, records=records,
                                              loaded=loaded, changes=changes, inbox=inbox))
    return result


#: Row fields a position entry carries only when the row holds a value (f0151830c105
#: item 8a): C3's recovery and the full boot packet read them from this one reader.
POSITION_OPTIONAL_FIELDS = ("item_note", "item_evidence", "item_handle")


def _position_entry(root: Path, list_uid, row: Mapping, *, records: _Records, loaded: dict,
                    changes: dict, inbox) -> dict:
    """One row as the position reader shows it, joined live: the ONE per-row helper
    under open_position and rows_pointing_at (f0151830c105 item 8a). A row holding none
    of the optional fields and no decision projects exactly as the first slice's did."""
    from lib.open_work import is_closed
    record = str(row.get("item_record") or "").strip()
    now = basis_token(root, row, records=records, loaded=loaded, inbox=inbox,
                      own_row=own_row_key(list_uid, row))
    state, why = basis_state(row.get("item_basis"), now, loaded=loaded)
    entry = {"item_id": row.get("item_id"), "item_rank": row.get("item_rank"),
             "item_status": row.get("item_status"), "item_text": row.get("item_text"),
             "item_why": row.get("item_why"), "item_depends_on": row.get("item_depends_on"),
             "item_record": record or None, "item_basis": row.get("item_basis"),
             "basis_now": now, "basis_state": state, "basis_changes": why,
             "provenance": provenance(row, changes)}
    for field in POSITION_OPTIONAL_FIELDS:
        if row.get(field) not in (None, "", [], {}):
            entry[field] = row.get(field)
    if record:
        read = records.front(record)["_read"]
        facts = {k: records.scalar(record, k) for k in ("title", "type", "status", "state", "owner")}
        entry["record"] = {"read": read, **{k: v for k, v in facts.items() if v is not None}}
        entry["record_closed"] = read == "ok" and is_closed(
            {"status": facts.get("status") or "", "state": facts.get("state") or ""})
    return entry


# ---------------------------------------------------------------------------
# f0151830c105 item 8b: WHOSE ROWS POINT AT THIS RECORD. Read from the list files
# themselves, never from vault/00-index.jsonl or the rows index, which lag every
# other clone's lists after a fetch. Every owner's working lists; finished rows and
# rows on any other kind of list are not pointing rows.
# ---------------------------------------------------------------------------

BASIS_WITHHELD = "withheld"
REBUILD_COMMAND = "python3 vault/tools/tropo-rebuild-index.py --apply"
_POINTING_BASIS_FIELDS = ("item_basis", "basis_now", "basis_changes")


def _scan_working_wrappers(root: Path) -> list[dict]:
    """Every working list wrapper in vault/files/*.md, each asserted from its own front
    matter, for every owner: `{"uid", "owner", "data_path"}`. A file whose read raises
    OSError is `{"path", "error"}`, named by its path and never skipped, because a list
    that could not be read is not a list with no rows."""
    files = root / "vault" / "files"
    found: list[dict] = []
    for path in sorted(files.glob("*.md")) if files.is_dir() else []:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            found.append({"path": path.relative_to(root).as_posix(),
                          "error": f"{type(exc).__name__}: {exc}"})
            continue
        if "type: list" not in text or "list_kind" not in text:
            continue
        fields = _front_scalars(text)
        if fields.get("type") != "list" or fields.get("list_kind") != "working":
            continue
        uid = str(fields.get("uid") or path.stem)
        found.append({"uid": uid, "owner": str(fields.get("owner") or ""),
                      "data_path": root / fields.get("data_path", f"vault/lists/{uid}.jsonl")})
    return found


def _basis_sources(root: Path, row: Mapping, *, records: _Records, inbox) -> set[str]:
    """The uids a row's basis reads, gathered as the work page gathers them: the record,
    its judgment scope and its dependency uids (tropo-render-roadmap.py, the basis
    sources of a working-position row)."""
    record = str(row.get("item_record") or "").strip()
    if not record:
        return set()
    sources = {record, *judgment_scope(root, record, row.get("item_depends_on"),
                                       records=records, exclude=inbox)}
    sources.update(dependency_uids(row.get("item_depends_on"))[0])
    return sources


def working_wrappers(root: Path) -> list[dict]:
    """One scan of every working list wrapper, for a caller that asks `rows_pointing_at`
    about many records in one read-only pass and hands the scan back as `wrappers=`.
    Each scan reads every file in vault/files, so a page that asked once per record read
    the whole vault once per record: 173 scans and 107 of the 115 seconds of one
    `tropo-rebuild-index.py --only` on 2026-12-06 (argus-a224)."""
    return _scan_working_wrappers(Path(root))


def rows_pointing_at(root: Path, record_uid: str, *, cap: int = 20, visible=None,
                     indexed=None, wrappers=None) -> dict:
    """Every unfinished working-list row, whoever owns the list, whose item_record is
    `record_uid` (f0151830c105 item 8b, AC7).

    `{outcome, rows, omitted, unreadable_lists, withheld, unindexed, reason}`:
      found        at least one such row exists: shown, withheld or unindexed
      unavailable  none found, and a list the caller may see could not be read
      none         every list the caller may see was read, and none points here
    Each row is exactly open_position's entry for it plus `owner` and `list`, ordered by
    owner, list uid, then list order; the cap applies after withholding.

    `visible(uids)` returns the visible subset, or None when visibility cannot be known
    (the work page's ViewerContext.visible). Given none, every list may be seen and
    nothing is withheld. Given one:
      * it cannot answer, or it hides the record: `unavailable`, no rows, no counts, no
        list named;
      * a list it cannot see is named nowhere; its rows are counted in `withheld`, and
        a hidden list's read failure never makes the outcome unavailable;
      * a list outside `indexed` (the uids the caller's visibility source holds) is
        withheld the same way but counted in `unindexed`, and `reason` names the
        rebuild command, never the list;
      * a shown row with a hidden or unindexed basis source reads basis_state
        `withheld` and carries none of its basis fields, and a row whose dependency
        names a hidden uid carries no item_depends_on.
    """
    # `root`, as the frozen interface (item 8b) and C5's quoted call name it: a keyword call
    # must work (sa.skeptic 223, note 3).
    root = Path(root)
    record_uid = str(record_uid or "").strip()
    result = {"outcome": "none", "rows": [], "omitted": 0, "unreadable_lists": [],
              "withheld": 0, "unindexed": 0, "reason": None}
    indexed_set = None if indexed is None else set(indexed)

    def hidden(uids) -> set[str]:
        """The uids the viewer may not see (unindexed ones included); empty with no viewer."""
        uids = set(uids)
        if visible is None or not uids:
            return set()
        seen = visible(uids)
        return uids if seen is None else uids - set(seen)

    if visible is not None:
        seen = visible([record_uid])
        if seen is None or record_uid not in set(seen):
            result.update(outcome="unavailable", reason=(
                "viewer visibility could not be resolved" if seen is None
                else "the record is not visible to this viewer"))
            return result

    shown: list[dict] = []
    records = loaded = changes = inbox = None
    # `wrappers`: a scan the caller already made with working_wrappers(root) in this same
    # read-only pass. Absent, this call scans for itself, as it always did.
    for wrapper in (_scan_working_wrappers(root) if wrappers is None else wrappers):
        if "error" in wrapper:
            if visible is None:   # given a viewer, an unreadable wrapper cannot be shown visible
                result["unreadable_lists"].append(
                    {"list": wrapper["path"], "owner": None, "reason": wrapper["error"]})
            continue
        list_uid = wrapper["uid"]
        unindexed_list = visible is not None and indexed_set is not None and list_uid not in indexed_set
        hidden_list = visible is not None and (unindexed_list or bool(hidden([list_uid])))
        try:
            rows = read_rows(wrapper["data_path"])
        except ListRowError as exc:
            if not hidden_list:
                result["unreadable_lists"].append(
                    {"list": list_uid, "owner": wrapper["owner"], "reason": str(exc)})
            continue
        pointing = [row for row in rows
                    if str(row.get("item_record") or "").strip() == record_uid
                    and str(row.get("item_status") or "") not in FINISHED_STATUSES]
        if not pointing:
            continue
        if unindexed_list:
            result["unindexed"] += len(pointing)
            continue
        if hidden_list:
            result["withheld"] += len(pointing)
            continue
        if records is None:
            records, inbox = _Records(root), inbox_project_uid(root)
            loaded, changes = load_judgments(root), load_row_changes(root)
        for row in order_rows(pointing, "item_rank"):
            entry = _position_entry(root, list_uid, row, records=records, loaded=loaded,
                                    changes=changes, inbox=inbox)
            if visible is not None:
                sources = _basis_sources(root, row, records=records, inbox=inbox)
                outside = {uid for uid in sources if indexed_set is not None and uid not in indexed_set}
                # Ruling 1749 (argus-a202, from sa.skeptic 223): a source outside the index is
                # withheld for the index only when a file carries it. A uid no file carries is
                # the chain's own `missing` (the records reader's word), which the basis already
                # states and no rebuild can supply: it neither withholds nor asks for one.
                unindexed_sources = {uid for uid in outside if records.path(uid) is not None}
                if unindexed_sources or hidden(sources - outside):
                    for field in _POINTING_BASIS_FIELDS:
                        entry.pop(field, None)
                    entry["basis_state"] = BASIS_WITHHELD
                    if isinstance(entry.get("provenance"), dict):
                        entry["provenance"] = {k: v for k, v in entry["provenance"].items() if k != "basis"}
                    if unindexed_sources:
                        result["reason"] = (f"rows or basis sources outside this index were withheld; "
                                            f"run {REBUILD_COMMAND}")
                deps = dependency_uids(row.get("item_depends_on"))[0]
                if deps and hidden(deps):
                    entry.pop("item_depends_on", None)
            shown.append({**entry, "owner": wrapper["owner"], "list": list_uid})
    shown.sort(key=lambda entry: (entry["owner"], entry["list"]))
    kept = shown[:max(cap, 0)] if cap is not None else shown
    result["rows"], result["omitted"] = kept, len(shown) - len(kept)
    if result["unindexed"]:
        result["reason"] = (f"{result['unindexed']} row(s) on lists this index has not caught up "
                            f"with were withheld; run {REBUILD_COMMAND}")
    if shown or result["withheld"] or result["unindexed"]:
        result["outcome"] = "found"
    elif result["unreadable_lists"]:
        result["outcome"] = "unavailable"
        result["reason"] = (f"{len(result['unreadable_lists'])} working list(s) could not be read: "
                            + ", ".join(str(item["list"]) for item in result["unreadable_lists"]))
    return result


# ─────────────────────────────────────────────────────────────────────────────
# One send per change (task f015a0d57277; f0152774be54 AC21, Argus A226's ruling).
#
# A change event is looked for and emitted under ONE lock named for the change id,
# by the gesture's own send and by every re-send alike, so two runs that both find
# the event missing cannot both emit it: the second waits, looks, and finds the
# first's. A plain flock on its own file, never the list's lock (released before
# any emit, AC14) and never lock_transaction's, whose callers and probes count
# list-lock waits. A decisions gesture takes it before its file replacement, for a
# change id nobody else can know yet, and holds it until its send is done: a
# re-send that finds it held knows the send is in flight, not lost.
# ─────────────────────────────────────────────────────────────────────────────

CHANGE_LOCK_DIR_REL = Path(".tropo-studio") / "lock-transactions"


class ChangeLockBusy(Exception):
    """Another run holds this change's send lock: its send is in flight."""


def change_lock_path(vault_root: Path, change_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(change_id))
    return Path(vault_root) / CHANGE_LOCK_DIR_REL / f"change-{safe}.lock"


def change_lock(vault_root: Path, change_id: str, timeout_s: float = 0.0):
    """Hold the send lock of one change id; wait up to `timeout_s` (0 tries once), else ChangeLockBusy."""
    import contextlib
    import fcntl
    import time

    @contextlib.contextmanager
    def held():
        path = change_lock_path(vault_root, change_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
        deadline = time.monotonic() + max(0.0, timeout_s)
        try:
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN):
                        raise
                    if time.monotonic() >= deadline:
                        raise ChangeLockBusy(str(change_id)) from exc
                    time.sleep(0.05)
            try:
                yield path
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            os.close(handle)
    return held()
