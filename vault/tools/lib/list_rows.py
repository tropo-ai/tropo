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

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

__all__ = [
    "ROW_FIELDS", "TOOL_WRITTEN_ROW_FIELDS", "LIST_HEADER_FIELDS",
    "FINISHED_STATUSES", "SUGGESTED_STATUSES", "LISTS_DIR_REL",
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
)

#: Written by the tool from the clock and the caller. Never accepted from a caller.
TOOL_WRITTEN_ROW_FIELDS: frozenset[str] = frozenset(
    {"item_added_date", "item_added_by", "item_done_date"}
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


def read_rows(path: Path) -> list[dict]:
    """Rows in FILE order. An absent file is an empty list, not an error — a list
    is created empty and stays that way until its first `add`.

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
    return rows


def write_rows(path: Path, rows: Iterable[Mapping]) -> Path:
    """Rewrite the whole file, in the order given. NEVER appends — see the module
    docstring: the visible conflict is the feature."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(dict(r), sort_keys=True) + "\n" for r in rows)
    p.write_text(payload, encoding="utf-8")
    return p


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


def _working_candidates(root: Path, agent: str) -> list[tuple[str, Path]]:
    """(uid, data_path) for every `list_kind: working` list this agent owns."""
    files = Path(root) / "vault" / "files"
    found: list[tuple[str, Path]] = []
    if not files.is_dir():
        return found
    for path in sorted(files.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "type: list" not in text or "list_kind: working" not in text:
            continue
        head = text.split("---", 2)[1] if text.startswith("---") else ""
        fields: dict[str, str] = {}
        for line in head.splitlines():
            if ":" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition(":")
                fields[key.strip()] = value.split("#")[0].strip().strip("'\"")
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
    """(list_uid, list_owner, data_path) for every list wrapper in the vault."""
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
        head = text.split("---", 2)[1] if text.startswith("---") else ""
        fields: dict[str, str] = {}
        for line in head.splitlines():
            if ":" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition(":")
                fields[key.strip()] = value.split("#")[0].strip().strip("'\"")
        if fields.get("type") != "list":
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
