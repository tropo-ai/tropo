"""A project's decision list: find it by name, create it, record a decision, show it.

Dev-spec f0152774be54, lane B step 2 and the `record` and `show` halves of step 3. `propose`,
`accept`, `decline`, `checked`, the owner message, the receipt event, the rewrite warning and
change events are later steps and are deliberately absent here: nothing below prints success for
a gesture that was not built.

THE NAME IS THE ONLY WAY TO THE LIST. A project record names its decision list in one field,
`decision_list`, whose value is the list's uid (the precedent is `status_board` and
`primary_collection`, which name another record by uid). `named_list` reads that field and
nothing else. No reader guesses a list from the project's members: a project of forty members
can hold several lists, and the evidence reader's member listing once stopped at 25 rows without
saying so, so a list found "by membership" is a list found by luck. A project without the field
says "no decision list named".

THE AUTHORITY BOUNDARY (Mike, 7 December 2026, in the spec's "When a project decision becomes
Studio-wide"). A gesture acts inside the named project only. Its rows are resolved through that
project's own decision list, which must be a list of kind decisions and a member of that project
and of no other project; a field that names any other list is refused, never followed into another
project.

THE WRITE is step 1's discipline (task f01526afb440): plan outside the lock; under the list's own
lock (`.tropo-studio/lock-transactions/list-<uid>.lock`, the one tropo-list.py takes for the same
list) re-read the rows, add the one row to them as they are, and replace the file; the rows-index
refresh runs after the lock is released.

DATES (AC22, the record half): `record` writes `item_accepted_at` once, from the UTC clock, inside
the lock, as ISO 8601 with Z. No gesture here takes a timestamp from its caller, and the field is
tool-written in lib/list_rows, so `tropo-list.py set` can neither type nor rewrite it. `show`
exposes the in-force period: an accepted row runs from its start to "open"; a superseded row from
its start to its end; a start or end that was never recorded is "unknown", never the filing date
or the row's last change.
"""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import unicodedata
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from lib import governed_path, list_rows, lock_transaction
from lib.project_inbox import _tool
from lib.pruning_contract import parse_markdown_bytes

__all__ = ["FIELD", "NOT_NAMED", "DecisionListError", "named_list", "ensure_named_list",
           "prepare_with_new_list", "create_data_file", "record", "show", "render_text", "in_force"]

#: The project record's field that names its decision list.
FIELD = "decision_list"
#: What every reader says when a project names none (AC18).
NOT_NAMED = "no decision list named"
#: How long `record` waits for the list's lock before it fails having written nothing.
LOCK_TIMEOUT_S = 30.0
#: The seven keys every row of `show` carries (AC4).
CORE_KEYS = ("item_id", "item_text", "item_owner", "item_status", "item_relates_to", "item_evidence", "item_why")
UNKNOWN = "unknown"
OPEN = "open"

TOOLS = Path(__file__).resolve().parents[1]


class DecisionListError(ValueError):
    """A decision-list gesture that must not proceed; the message says what, and that nothing was written."""


def _utc_now() -> datetime:
    """The one clock the decision dates read. A test controls it here; a caller never supplies it."""
    return datetime.now(timezone.utc)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _today() -> str:
    return _utc_now().strftime("%Y-%m-%d")


# ── finding the list ──────────────────────────────────────────────────────────────────────────


def _front(path: Path) -> dict:
    return dict(parse_markdown_bytes(path.read_bytes(), path).frontmatter)


def _record_path(root: Path, uid: str, what: str) -> Path:
    path = governed_path.resolve_governed_path(str(uid), Path(root))
    if path is None or not path.is_file():
        raise DecisionListError(f"{what} {uid} has no record in this Studio. Nothing was written.")
    return path


def _members(value) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [value.strip()]
    return [str(item).strip() for item in value]


def named_list(root: Path, project_uid: str):
    """The uid the project record names in `decision_list`, or None when it names none.

    Reads that one field of the project's own record and nothing else: never its members, never
    the index. A project uid with no record raises DecisionListError."""
    value = _front(_record_path(root, project_uid, "project")).get(FIELD)
    text = "" if value is None else str(value).strip()
    return text or None


def _load(root: Path, project_uid: str, list_uid: str) -> tuple:
    """(wrapper path, header, data path) for the list the project names, after checking that it is
    a list of kind decisions and a member of that project. Anything else is refused by name: a
    gesture never follows the field into another project's list."""
    root = Path(root)
    wrapper = governed_path.resolve_governed_path(str(list_uid), root)
    if wrapper is None or not wrapper.is_file():
        raise DecisionListError(f"project {project_uid} names {list_uid} as its decision list, and no record "
                                f"{list_uid} exists. Nothing was written.")
    header = _front(wrapper)
    if header.get("type") != "list" or str(header.get("list_kind") or "") != list_rows.DECISIONS_KIND:
        raise DecisionListError(f"project {project_uid} names {list_uid} as its decision list, and {list_uid} is "
                                f"not a list of kind decisions. Nothing was written.")
    if project_uid not in _members(header.get("member_of")):
        raise DecisionListError(f"project {project_uid} names {list_uid} as its decision list, and {list_uid} is "
                                f"not a member of {project_uid}. A project's gestures act on its own list only. "
                                f"Nothing was written.")
    # A decision binds its own project only: a list that is a member of another project as well is no project's
    # list (independent read F5). The other project is not named; the caller may not be able to see it.
    if any(_is_project(root, uid) for uid in _members(header.get("member_of")) if uid != project_uid):
        raise DecisionListError(f"project {project_uid} names {list_uid} as its decision list, and {list_uid} is "
                                f"a member of another project as well. A decision binds only its own project. "
                                f"Nothing was written.")
    relative = str(header.get("data_path") or "").strip() or list_rows.data_path_for(Path("."), str(list_uid)).as_posix()
    data_path = root / relative
    lists = (root / list_rows.LISTS_DIR_REL).resolve()
    if data_path.resolve().parent != lists:
        raise DecisionListError(f"decision list {list_uid}'s data_path {relative!r} is not under "
                                f"{list_rows.LISTS_DIR_REL.as_posix()}. Nothing was written.")
    return wrapper, header, data_path


def _is_project(root: Path, uid: str) -> bool:
    path = governed_path.resolve_governed_path(str(uid), Path(root))
    try:
        return path is not None and path.is_file() and _front(path).get("type") == "project"
    except Exception:  # noqa: BLE001 - a member that cannot be read is not counted as a project
        return False


def _missing(root: Path, list_uid: str) -> bool:
    wrapper = governed_path.resolve_governed_path(str(list_uid), Path(root))
    return wrapper is None or not wrapper.is_file()


# ── who may read, and what may be written ─────────────────────────────────────────────────────

#: The one sentence a caller outside the audience is given, for the project and for its list alike: it
#: names no list, row or reason, so a refusal tells nobody more than they could already see.
UNAVAILABLE = "is unavailable to this caller"


def _projection(root: Path):
    """The viewer projection the project board and `link` use, read from this Studio's sources."""
    from lib.viewer_projection import SourceGraphSource, ViewerProjection
    return ViewerProjection.from_repo_root(Path(root), graph=SourceGraphSource(Path(root)))


def _visible(root: Path, viewer: str, uids, projection=None) -> bool:
    """Whether the caller can read every one of `uids`, asked about these records only: never the whole
    index, which takes minutes on a large Studio. An audience that cannot be resolved is a no."""
    from lib.viewer_projection import Viewer
    wanted = [str(uid) for uid in uids]
    if not viewer:
        return False
    try:
        result = (projection or _projection(root)).filter_visible_uids(wanted, Viewer(str(viewer)))
    except Exception:  # noqa: BLE001 - an audience that cannot be resolved is a refusal, never a pass
        return False
    return bool(result.ok) and not set(wanted) - set(result.value)


def visible_among(root: Path, viewer, uids) -> list:
    """Those of `uids` the caller can read, in the order given; none when the audience cannot be resolved."""
    from lib.viewer_projection import Viewer
    wanted = [str(uid) for uid in uids]
    if not viewer or not wanted:
        return []
    try:
        result = _projection(root).filter_visible_uids(wanted, Viewer(str(viewer)))
    except Exception:  # noqa: BLE001 - an audience that cannot be resolved shows nothing
        return []
    seen = set(result.value) if result.ok else set()
    return [uid for uid in wanted if uid in seen]


def _require_access(root: Path, viewer: str, uids, token: str, *, subject: str = "project") -> None:
    """The caller (`viewer`, a governed principal or agent uid) can read every one of `uids`, by the
    viewer projection (Argus A225's ruling 4); else the neutral refusal, naming only what the caller named."""
    if not _visible(root, viewer, uids):
        raise DecisionListError(f"{subject} {token} {UNAVAILABLE}. Nothing was written.")


def _require_list_access(root: Path, project_uid: str, list_uid: str, viewer: str) -> None:
    """The caller can read the project's named list, which is then checked as its own decision list.

    Every caller has already been let read the project, so a field naming a list that does not exist is said
    as that, never as an access refusal (independent read F2)."""
    if _missing(root, list_uid):
        _load(root, project_uid, list_uid)
    _require_access(root, viewer, [project_uid, list_uid], project_uid)
    _load(root, project_uid, list_uid)


def _require_editable_project(root: Path, project_uid: str) -> Path:
    """The project record, after the editability rule `adopt` and `link` apply to it: a local, readable,
    governed project that is not archived, locked, mounted or protected (lib/work_graph
    require_editable_work_source), and whose file is not read-only (adopt's own check). A decision is a
    write to the project, so a project those verbs will not edit takes none (independent read F1)."""
    from lib.work_graph import WorkContextError, require_editable_work_source
    path = _record_path(root, project_uid, "project")
    front = _front(path)
    if front.get("type") != "project":
        raise DecisionListError(f"{project_uid} is not a project. Nothing was written.")
    try:
        require_editable_work_source(front, path, Path(root))
    except WorkContextError as exc:
        raise DecisionListError(f"project {project_uid} takes no decision: {exc}. Nothing was written.") from exc
    if not path.stat().st_mode & 0o222:
        raise DecisionListError(f"project {project_uid} takes no decision: its record is read-only. "
                                f"Nothing was written.")
    return path


def _require_writable_list(list_uid: str, header: dict, wrapper: Path, data_path: Path) -> None:
    """The decision list itself may take a row: a local, live record (not mounted, not archived) whose
    wrapper and data file are not read-only (AC4 as amended: an existing list's write eligibility)."""
    import os
    if header.get("mount_uid") or header.get("source_mount_uid"):
        raise DecisionListError(f"decision list {list_uid} is mounted, outside writable local scope. "
                                f"Nothing was written.")
    if str(header.get("state") or "") == "archived" or str(header.get("status") or "") == "archived":
        raise DecisionListError(f"decision list {list_uid} is archived. Nothing was written.")
    if str(header.get("status") or "") == "locked":
        raise DecisionListError(f"decision list {list_uid} is locked. Nothing was written.")
    if not Path(wrapper).stat().st_mode & 0o222 or (Path(data_path).exists() and not os.access(data_path, os.W_OK)):
        raise DecisionListError(f"decision list {list_uid} is read-only. Nothing was written.")


# ── creating the list ─────────────────────────────────────────────────────────────────────────


class ListBirth:
    """A decision list's prepared birth: the minter's uid and canonical path, and the text stamped
    from its prepared text (the minter's PreparedBirth is immutable, so the stamp is carried here).
    Nothing is written until the caller's one transaction."""

    __slots__ = ("uid", "path", "text")

    def __init__(self, uid: str, path: Path, text: str) -> None:
        self.uid, self.path, self.text = uid, Path(path), text


def _purpose(title: str, project_uid: str) -> str:
    return (f"The decisions in force for the project {title} ({project_uid}): one row per decision, in the "
            f"decider's words, with its owner. Anyone acting on the project reads it first; a proposed change "
            f"never alters a decision until that decision's owner accepts it.")


def prepare_with_new_list(root: Path, project_uid: str, project_text: str, *, author: str):
    """(project text naming its new list, the list's PreparedBirth): one list of kind decisions,
    member of the project, stamped as `tropo-list.py new --kind decisions` stamps one. Nothing is
    written; the caller births both in ONE index transaction, so a project and the field naming
    its list land together or not at all.

    The member_of fill is applied without the minter's liveness check, because a project being
    born with its list is not yet live; the caller has read the project from its own record."""
    from lib import mint_fill
    project = dict(parse_markdown_bytes(project_text.encode("utf-8"), project_uid).frontmatter)
    if project.get("type") != "project":
        raise DecisionListError(f"{project_uid} is not a project. Nothing was written.")
    if str(project.get(FIELD) or "").strip():
        raise DecisionListError(f"project {project_uid} already names a decision list. Nothing was written.")
    title = str(project.get("title") or project_uid)
    owner = str(project.get("owner") or author)
    mint = _tool("tropo-mint-id")
    tropo_list = _tool("tropo-list")
    prepared = mint.prepare_birth("list", title=f"{title} decisions", author=author, studio_root=Path(root))
    text = mint_fill.apply("list", prepared.text, {"member_of": [project_uid]})
    relative = list_rows.data_path_for(Path("."), prepared.uid).as_posix()
    # The list's audience is the project's (AC4 as amended: the proposed list's access is the project's):
    # the project's own effective scope, explicit or derived, never the template's default.
    from lib.gardener import resolve_effective_scope
    scope, _backfilled = resolve_effective_scope(
        {**project, "path": prepared.path.relative_to(Path(root).resolve()).as_posix()})
    fields = {"owner": owner, "data_path": relative,
              "extraction_scope": str(scope or "private"),
              "list_purpose": _purpose(title, project_uid)}
    fields.update(tropo_list.kind_fields(list_rows.DECISIONS_KIND))
    text = tropo_list.stamp_front_matter(text, **fields)
    text = tropo_list.fill_purpose_text(text, _purpose(title, project_uid)) or text
    return _with_field(project_text, prepared.uid), ListBirth(prepared.uid, prepared.path, text)


def _with_field(project_text: str, list_uid: str) -> str:
    """The project record's text naming its list in `decision_list: '<uid>'`: an empty key already
    there is filled in place (a second key would make the record ambiguous YAML), else the line is
    added as the last front-matter line. Every other byte is kept."""
    import re
    if not project_text.startswith("---\n") or "\n---" not in project_text[3:]:
        raise DecisionListError("the project record has no front matter to name its list in. Nothing was written.")
    end = project_text.index("\n---", 3)
    head, rest = project_text[:end], project_text[end:]
    present = FIELD in dict(parse_markdown_bytes(project_text.encode("utf-8")).frontmatter)
    if present:
        head, count = re.subn(rf"^{FIELD}:[^\n]*$", f"{FIELD}: '{list_uid}'", head, count=1, flags=re.M)
        if count != 1:
            raise DecisionListError(f"the project record's {FIELD} key is not one plain line that can be filled. "
                                    f"Nothing was written.")
        updated = head + rest
    else:
        updated = head + f"\n{FIELD}: '{list_uid}'" + rest
    if dict(parse_markdown_bytes(updated.encode("utf-8")).frontmatter).get(FIELD) != list_uid:
        raise DecisionListError("the project record's front matter could not carry the field. Nothing was written.")
    return updated


def create_data_file(root: Path, list_uid: str) -> Path:
    """The list's empty data file, made once: an existing file is never rewritten here.

    Created EXCLUSIVELY, in one step. The list is named before this file exists, so another record can already be
    writing its row under the list's lock; a look followed by a write replaced that row with nothing (Argus A226's
    gate on 0149939d38). An empty file needs no content, so creating it only when absent is the whole write."""
    path = list_rows.data_path_for(Path(root), list_uid)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8"):
            pass
    except FileExistsError:
        pass
    return path


def ensure_named_list(root: Path, project_uid: str, *, author: str, viewer: str) -> tuple:
    """(list uid, created): the project's named decision list, created first when the project names
    none (AC18: a project that predates this build). A named list is found without the index lock;
    a missing one is looked for again and created under it, so two first records on one project make
    one list, not two. The caller (`viewer`) must be able to read the list it is given.

    A list created here is EMPTY: the wrapper and the project's field are born in one index
    transaction, and the empty data file is made only after it commits. No decision text is ever
    written before the list that holds it is named, so a process killed anywhere in the birth leaves
    no decision outside a named list (Talos T127, on the independent read of a07a80bd8d, R3)."""
    from lib import index_surfaces
    root = Path(root)
    # Look first: a project that already names its list never waits for the Studio-wide index lock,
    # which the other project verbs hold for their whole run (independent read F2).
    existing = named_list(root, project_uid)
    if existing:
        _require_list_access(root, project_uid, existing, viewer)
        return existing, False
    with index_surfaces.index_write_lock(root):
        # Look again under the lock: another first record may have named the list meanwhile.
        existing = named_list(root, project_uid)
        if existing:
            _require_list_access(root, project_uid, existing, viewer)
            return existing, False
        project_path = _require_editable_project(root, project_uid)
        project_text, prepared = prepare_with_new_list(root, project_uid,
                                                       project_path.read_text(encoding="utf-8"), author=author)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = _tool("tropo-rebuild-index").freshen_many(
                [prepared.uid, project_uid], root,
                source_replacements={prepared.path: prepared.text.encode("utf-8"),
                                     project_path: project_text.encode("utf-8")},
                require_absent_sources=(prepared.path,))
        if code:
            raise DecisionListError(f"the decision list for {project_uid} was not created: "
                                    f"{output.getvalue().strip()[-400:]}. Nothing was written.")
        try:
            create_data_file(root, prepared.uid)
        except OSError as exc:
            raise DecisionListError(_after_creation(project_uid, prepared.uid, exc.strerror or str(exc))) from exc
        return prepared.uid, True


# ── writing a row ─────────────────────────────────────────────────────────────────────────────


@contextmanager
def _list_lock(root: Path, data_path: Path):
    """The list's OWN lock, the file tropo-list.py takes for the same list, waited for up to
    LOCK_TIMEOUT_S. A wait that runs out is a loud failure with nothing written."""
    relative = lock_transaction.LOCK_JOURNAL_DIR.relative_to(lock_transaction.VAULT_ROOT)
    held = Path(root) / relative / f"list-{Path(data_path).stem}.lock"
    stack = ExitStack()
    try:
        stack.enter_context(lock_transaction.exclusive_workspace_lock(timeout_s=LOCK_TIMEOUT_S, path=held))
    except lock_transaction.LockContention as exc:
        raise DecisionListError(
            f"decision list {Path(data_path).stem} was not written: another process held its lock "
            f"({held.relative_to(Path(root)).as_posix()}) for {LOCK_TIMEOUT_S:g} seconds. Nothing was written; "
            f"run the same command again.") from exc
    with stack:
        yield


def _refresh_index(root: Path, list_uid: str) -> bool:
    """The rows index follows the write, after the lock. A failure warns and never undoes the row."""
    tool = TOOLS / "tropo-rebuild-index.py"
    command = f"python3 vault/tools/tropo-rebuild-index.py --only {list_uid}"
    try:
        done = subprocess.run([sys.executable, "-B", str(tool), "--only", list_uid, "--vault-path", str(root)],
                              capture_output=True, text=True, timeout=300, cwd=str(root))
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"WARN: rows index not refreshed for {list_uid} ({type(exc).__name__}); the row IS written. "
              f"Re-run: {command}", file=sys.stderr)
        return False
    if done.returncode != 0 or "[WARN] list_rows not refreshed" in (done.stdout + done.stderr):
        print(f"WARN: rows index not refreshed for {list_uid}; the row IS written. Re-run: {command}\n"
              f"  {(done.stderr or done.stdout).strip()[-300:]}", file=sys.stderr)
        return False
    return True


def _required(value, flag: str, what: str) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise DecisionListError(f"record needs {flag}: {what}. Nothing was written.")
    return text


def record(root: Path, project_uid: str, *, text, owner, actor: str, viewer: str, why=None) -> dict:
    """One accepted row in the project's decision list, in the decider's words, with its owner.

    In a project that names no decision list the list is created, joined to the project and named
    in its record first (AC18). Before anything is written, and so leaving no partial effect when it
    refuses: an empty text or owner, or an explicitly empty --why; a caller (`viewer`, the actor's
    governed uid) who cannot read the project or its named list; a project the other project verbs
    will not edit; a list that is mounted, archived or locked. A direct decision cites no source, so
    no source is read.

    A list created here is created empty, and the row is then written as for any list, under the list's
    lock, after the same access and write-eligibility checks on the new list. When the row cannot be
    written after the list was created, the refusal says exactly that: the list was created and named,
    no decision was recorded, run the same command again."""
    root = Path(root)
    text = _required(text, "--text", "the decision, in the decider's words")
    owner = _required(owner, "--owner", "who owns the decision")
    if why is not None:
        why = _required(why, "--why", "one line of reason, or leave --why out")
    actor = _required(actor, "--as", "who is recording it")
    _require_access(root, viewer, [project_uid], project_uid)
    _require_editable_project(root, project_uid)
    list_uid, created = ensure_named_list(root, project_uid, author=actor, viewer=viewer)
    try:
        return _write_row(root, project_uid, list_uid, created, text=text, owner=owner, why=why, actor=actor,
                          viewer=viewer)
    except (DecisionListError, OSError) as exc:
        if not created:
            raise
        why_not = getattr(exc, "strerror", None) or str(exc)
        raise DecisionListError(_after_creation(project_uid, list_uid, why_not)) from exc


def _after_creation(project_uid: str, list_uid: str, why: str) -> str:
    """The refusal of a row that could not be written into a list this call created: true about both."""
    reason = why.split(" Nothing was written", 1)[0].rstrip(" .;")
    return (f"decision list {list_uid} was created and named in project {project_uid}'s record, and no decision "
            f"was recorded: {reason}. Run the same command again.")


def _write_row(root: Path, project_uid: str, list_uid: str, created: bool, *, text, owner, why, actor, viewer) -> dict:
    # A list just created was born with the project's audience (prepare_with_new_list); asked again here,
    # before any row, so a list the caller could not read is never written through.
    _require_access(root, viewer, [project_uid, list_uid], project_uid)
    wrapper, header, data_path = _load(root, project_uid, list_uid)
    _require_writable_list(list_uid, header, wrapper, data_path)

    # Planned outside the lock: the next id above this list AND origin's copy of it (f015be998a98).
    from lib import origin_ids
    planned = origin_ids.next_row_id(root, data_path, list_rows.read_rows(data_path))
    if planned.refusal:
        raise DecisionListError(planned.refusal)
    row = {"item_text": text, "item_owner": owner, "item_status": "accepted"}
    if why is not None:
        row["item_why"] = why
    row["item_added_date"] = _today()
    row["item_added_by"] = actor

    with ExitStack() as held:
        with _list_lock(root, data_path):
            fresh = list_rows.read_rows(data_path)
            number = max(int(planned.item_id[1:]), int(list_rows.next_item_id(fresh)[1:]))
            row = {"item_id": f"r{number}", **row, "item_accepted_at": _stamp(_utc_now())}
            records = [log_change({}, row, list_uid, changed_at=row["item_accepted_at"], actor=actor,
                                  tool="tropo-project", sender=_sender(viewer, project_uid))]
            list_rows.validate_row(row, list_header=header, caller_supplied=False)
            hold_fresh(root, held, records)
            list_rows.write_rows(data_path, list_rows.order_rows(fresh + [row], header.get("list_order")))
        indexed = _refresh_index(root, list_uid)
        result = {"project": project_uid, "decision_list": list_uid, "created_list": created, "row": row["item_id"],
                  "item_status": "accepted", "item_accepted_at": row["item_accepted_at"],
                  "index": "refreshed" if indexed else "pending", "persistence": "uncommitted"}
        said_events(result, list_uid, records, *send_held(root, records))
    return finish_said(result) if result.get("event_said") else result


def _sender(viewer, project_uid: str) -> str:
    """Who the project tool emits as: the caller's governed identity when it has one, else the project."""
    return str(viewer) if governed_path.is_governed_uid_shape(str(viewer or "")) else str(project_uid)


# ── showing the list ──────────────────────────────────────────────────────────────────────────


def _recorded(value):
    """A recorded instant as written, or None when there is none or it is not a time."""
    if value in (None, "") or list_rows.parse_stamp(value) is None:
        return None
    return str(value)


def in_force(row: dict):
    """The row's in-force period, `{"from", "to"}`, or None for a row that has none (a proposal, a
    declined row). A missing endpoint is "unknown": it is never filled from the filing date or the
    row's last change, which say when the ROW was written, not when the decision held."""
    status = str(row.get("item_status") or "")
    start = _recorded(row.get("item_accepted_at")) or UNKNOWN
    if status == "accepted":
        return {"from": start, "to": OPEN}
    if status == "superseded":
        return {"from": start, "to": _recorded(row.get("item_superseded_at")) or UNKNOWN}
    return None


def _row_view(row: dict) -> dict:
    """The seven keys, the recorded dates whatever the status says (a plain `tropo-list` write can set
    a status outside the four; the dates it recorded stay readable, independent read F5), and the
    in-force period, None for a row that has none."""
    view = {key: row.get(key) for key in CORE_KEYS}
    view["item_accepted_at"] = row.get("item_accepted_at")
    view["item_superseded_at"] = row.get("item_superseded_at")
    view["in_force"] = in_force(row)
    for key in ("withheld", "item_evidence_malformed"):
        if row.get(key):
            view[key] = row[key]
    # The chronology `propose` saved (Argus A226, ruling 3), only as the gate let it out: a row withheld from this
    # caller carries no note, because the note is about its cited source.
    if "withheld" not in row and row.get("item_note") not in (None, ""):
        view["item_note"] = row["item_note"]
    # Why a proposal was declined (`decline --reason`), under the same rule: a row the gate withheld keeps none of it,
    # because a reason given against a cited passage can repeat it.
    if "withheld" not in row and row.get("item_close_reason") not in (None, ""):
        view["item_close_reason"] = row["item_close_reason"]
    return view


def show(root: Path, project_uid: str, *, viewer: str, actor=None) -> dict:
    """Every row of the project's named decision list, in list order, each with the seven keys, its
    recorded dates and its in-force period. Writes nothing; a project that names no list reports that
    and is not given one. The caller (`viewer`) must be able to read the project and its named list
    before any row is read (Argus A225's ruling 4); otherwise DecisionListError, naming no list. The
    rows come from `readable_rows`, the one gate. A found list carries `date_rule`, the shared rule on
    dates and the worksheet that shows a source's own date, for the caller `actor` (Argus A226, ruling 1)."""
    root = Path(root)
    _require_access(root, viewer, [project_uid], project_uid)
    list_uid = named_list(root, project_uid)
    if not list_uid:
        return {"project": project_uid, "decision_list": None, "outcome": NOT_NAMED, "rows": []}
    _header, rows = readable_rows(root, viewer, list_uid, project_uid=project_uid)
    return {"project": project_uid, "decision_list": list_uid, "outcome": "found",
            "date_rule": _date_cue(project_uid, actor),
            "rows": [_proposal_facts(root, _row_view(row)) for row in rows]}


def _project_of(root: Path, list_uid: str):
    """The one project a list is a member of, or None when it is a member of none or of several."""
    wrapper = governed_path.resolve_governed_path(str(list_uid), Path(root))
    if wrapper is None or not wrapper.is_file():
        return None
    projects = [uid for uid in _members(_front(wrapper).get("member_of")) if _is_project(root, uid)]
    return projects[0] if len(projects) == 1 else None


def readable_rows(root: Path, viewer, list_uid: str, *, project_uid: str | None = None) -> tuple:
    """THE ONE GATE for reading a decision list: (header, the rows this caller may read), in list order, or
    DecisionListError. Every reader of a list of kind decisions gets its rows here: `decisions show`, and
    every `tropo-list.py` view (show, --json, --open, --stale, render). No other code applies the rule.

    1. Access first: the caller (`viewer`, a governed uid; None when no caller was named) must be able to
       read the list AND its project, else the neutral refusal, naming only what the caller named (the
       project for `decisions show`, the list for a list reader). A list in no project, or in several, has
       no project to check and is refused the same way to a list reader.
    2. Then disclosure per row (`_Disclosure`): a row citing a source the caller may not see keeps only what
       derives from no source.
    3. A decision row never carries the record its `item_record` names into any view: no reader joins that
       record's title, status, owner or uid onto a decision (Talos T127, R2)."""
    root = Path(root)
    if project_uid is None:
        subject, token = "list", str(list_uid)
        project_uid = _project_of(root, list_uid)
        if project_uid is None:
            raise DecisionListError(f"{subject} {token} {UNAVAILABLE}. Nothing was written.")
    else:
        subject, token = "project", str(project_uid)
        if _missing(root, list_uid):
            # This caller has been let read the project, so a dangling field is said as that (F2).
            _load(root, project_uid, list_uid)
    _require_access(root, viewer, [project_uid, list_uid], token, subject=subject)
    _wrapper, header, data_path = _load(root, project_uid, list_uid)
    rows = list_rows.order_rows(list_rows.read_rows(data_path), header.get("list_order"))
    shown = _Disclosure(root, viewer)
    return header, [shown.row(row) for row in rows]


#: The source-derived fields of a row (AC4 as amended): withheld together when its cited source may not be shown.
SOURCE_DERIVED = ("item_text", "item_why", "item_evidence")
#: What a decision row never carries out of the gate: the record it names, which a reader would join live.
JOINED_FIELDS = ("item_record",)


class _Disclosure:
    """Source disclosure at read time (AC4 as amended): a row that cites a source (`item_evidence`) shows
    its stored text, reason and evidence only when this caller may see that source and the source is not
    declined by lib/source_disclosure (whole-source refusal for protected references), in text and JSON
    alike. Otherwise those three fields are withheld and the row says only that, with the module's own
    sentence: no title, uid, line or reason of the source escapes. A row that cites nothing (every row
    `record` writes) is shown as stored. Evidence that names no governed source cannot be checked, so it
    is withheld too. One projection per show; each check asks about the cited source alone."""

    def __init__(self, root: Path, viewer: str) -> None:
        self.root, self.viewer = Path(root), viewer
        self._projection = None
        self._seen: dict = {}

    def _allowed(self, source) -> bool:
        if source in self._seen:
            return self._seen[source]
        allowed = False
        if isinstance(source, str) and governed_path.is_governed_uid_shape(source):
            if self._projection is None:
                self._projection = _projection(self.root)
            if _visible(self.root, self.viewer, [source], self._projection):
                from lib.source_disclosure import for_viewer
                from lib.viewer_projection import Viewer
                try:
                    path = governed_path.resolve_governed_path(source, self.root)
                    allowed = path is not None and not for_viewer(
                        self.root, self._projection, Viewer(str(self.viewer))).declined(path)
                except Exception:  # noqa: BLE001 - a source that cannot be judged is not shown
                    allowed = False
        self._seen[source] = allowed
        return allowed

    def row(self, row: dict) -> dict:
        """The stored row as this caller may read it: without the record it names, and, when it cites a source
        this caller may not see, with only the seven keys (text, reason and evidence None), its dates and
        `withheld`."""
        kept = {key: value for key, value in row.items() if key not in JOINED_FIELDS}
        evidence = kept.get("item_evidence")
        if evidence in (None, "", [], {}):
            return kept
        source = evidence.get("source") if isinstance(evidence, dict) else None
        if self._allowed(source):
            return kept
        from lib.source_disclosure import DECLINED_MESSAGE
        narrow = {key: row.get(key) for key in CORE_KEYS + ("item_accepted_at", "item_superseded_at")}
        if not isinstance(evidence, dict):
            narrow["item_evidence_malformed"] = True
        return {**narrow, **{key: None for key in SOURCE_DERIVED}, "withheld": DECLINED_MESSAGE}


#: Where a continuation line of a multi-line value starts in text `show`: deeper than any row line, so
#: no value can print a line that reads as another row (independent read F4). JSON keeps the value as stored.
CONTINUATION = " " * 8


def _flat(value) -> str:
    import json
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\n" + CONTINUATION)


def render_text(result: dict) -> str:
    """`show` as a person reads it."""
    project = result["project"]
    if not result.get("decision_list"):
        return (f"project {project}: {NOT_NAMED}. `python3 vault/tools/tropo-project.py decisions {project} "
                f"record --text \"...\" --owner <name>` creates and names one with its first decision.")
    rows = result.get("rows") or []
    lines = [f"project {project}: decision list {result['decision_list']}, {len(rows)} row(s)"]
    lines.extend(_cue_lines(result.get("date_rule")))
    if not rows:
        lines.append("  no decisions are recorded")
    for row in rows:
        status = row.get("item_status")
        label = (str(status) if status in list_rows.DECISION_STATUSES
                 else f"{status if status not in (None, '') else 'no status'}: not a decision status")
        words = f"(withheld: {row['withheld']})" if row.get("withheld") else (row.get("item_text") or "")
        lines.append(f"  {_flat(row['item_id'])}  [{_flat(label)}]  {_flat(words)}")
        lines.append(f"      item_owner: {_flat(row.get('item_owner') or '(none)')}")
        for key in ("item_relates_to", "item_evidence", "item_why"):
            if row.get(key) not in (None, "", [], {}):
                lines.append(f"      {key}: {_flat(row[key])}")
        if row.get("item_close_reason") not in (None, ""):
            lines.append(f"      item_close_reason: {_flat(row['item_close_reason'])}")
        lines.extend(_proposal_lines(row))
        if row.get("in_force"):
            lines.append(f"      in force: {row['in_force']['from']} to {row['in_force']['to']}")
        else:
            for key in ("item_accepted_at", "item_superseded_at"):
                if row.get(key):
                    lines.append(f"      {key}: {_flat(row[key])} (recorded; this status has no in-force period)")
    return "\n".join(lines)


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# Step 3: propose (with --replaces), the owner message, checked and its receipt (f0152774be54 AC5, AC6,
# AC9, AC10, AC18, AC22). Appended as its own section so step 2's fixes merge around it.
#
# WHO READS WHAT A PROPOSAL WRITES (AC5, AC10; Argus A225's rulings 1 and 2; Talos's sizing note). Before
# any row or message, `propose` asks, of the records involved only (never the whole index): every actual
# reader of the project or of its list (principal records, the agents' identities, installed group
# members and the anonymous public reader, as the board enumerates them) and every actual message
# recipient may see the WHOLE source (the viewer projection shows its uid; the segment rule says it is at
# least as wide as the project; lib/source_disclosure does not decline it). The owner message rides the
# shared event log, whose readers are the Studio's known readers AND an unlisted reader (the board's
# public-reader sentinel): a census of known identities cannot prove the log's audience closed, and no
# Studio setting establishes it (Argus A225, step3-restricted-sources.md, ruling 2). The message is sent
# only when every one of them may know every field it carries and their association; otherwise the
# proposal is refused before its first effect, for the fallback project owner's message as for the
# decision owner's (ruling 1). The same readership decides whether `checked` may publish its ordinary
# receipt (`_log_readers`). Anything that fails
# or cannot be resolved refuses with one neutral sentence (UNSAFE). An owner name that is no agent of this
# Studio stays an ownership label and adds no recipient.
#
# THE RECEIPT (AC9 as amended). `checked` compares the fingerprint the worksheet printed with the source's
# bytes now BEFORE anything is written; a stale one writes nothing. The ordinary event is written only
# when every reader of the shared log may know every field and their association; otherwise the
# source-scoped receipt is kept on the source's own pair (project_check.mark_checked), and only when every
# reader of that source may know every field it carries. When neither can be kept the check stays open and
# the operator is told so in one neutral sentence (PENDING).
# ═════════════════════════════════════════════════════════════════════════════════════════════════

import json as _json  # noqa: E402
import os as _os  # noqa: E402
import re as _re  # noqa: E402

__all__ += ["propose", "checked", "UNSAFE", "PENDING", "RECEIPT_TYPE", "MESSAGE_KIND"]

#: The receipt's registered event type (lib/event_types.py, REQUIRED_DATA_KEYS).
RECEIPT_TYPE = "tropo.project.decisions_checked"
#: What marks an owner message as a decision proposal's, in its data.
MESSAGE_KIND = "decision-proposal"
#: The board's anonymous reader (81e168d6.project_visibility): a reader of every public project.
PUBLIC_READER = "project-board-public-reader"
#: The one sentence every visibility refusal of `propose` prints: no reader, no source fact, no reason.
UNSAFE = ("the proposal was not filed: what it would write cannot be shown safely to everyone who would read it, "
          "or who they are cannot be determined. Nothing was written.")
#: The one sentence an operator is given when no permitted receipt can be kept (AC9 as amended).
PENDING = ("no receipt could be kept where only readers entitled to all of it can read it, so its check stays open. "
           "Nothing was written.")
#: The three notification cases of AC10, in ladder order.
NOTIFIED_CASES = ("owner", "project-owner", "undelivered")
#: The longest span, in lines, a proposal that replaces nothing may cite (AC19): a decision is a sentence or two, and a
#: longer span is a summary of the source, not a pointer at the decision in it.
NEW_DECISION_MAX_LINES = 5
#: An owner name that can be an agent's folder name.
_AGENT_NAME = _re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


class _Unresolved(Exception):
    """An audience, a recipient or a record that cannot be determined: always a refusal, never a pass."""


def _needed(value, verb: str, flag: str, what: str) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise DecisionListError(f"{verb} needs {flag}: {what}. Nothing was written.")
    return text


class _Audience:
    """One viewer projection, and the Studio's known readers, asked about a few named records only."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.projection = _projection(self.root)
        self._rows = None
        self._readers = None

    def rows(self) -> dict:
        if self._rows is None:
            from lib.original_access import index_rows
            try:
                self._rows = {str(row.get("uid")): row for row in index_rows(self.root) if isinstance(row, dict)}
            except OSError as exc:
                raise _Unresolved(str(exc)) from exc
        return self._rows

    def readers(self, *, public: bool) -> list:
        """Every reader the Studio knows: principal and agent records, the agents' identity entries, and the members
        of every installed group (the board's enumeration), with the anonymous public reader when `public`."""
        if self._readers is None:
            known = {uid for uid, row in self.rows().items() if row.get("type") in ("principal", "agent")}
            for path in sorted((self.root / "vault" / "agents").glob("*.md")):
                try:
                    uid = _front(path).get("uid")
                except Exception:  # noqa: BLE001 - an identity that cannot be read is an unknown reader
                    raise _Unresolved(path.name)
                if uid:
                    known.add(str(uid))
            resolver = getattr(self.projection, "_resolver", None)
            if resolver is not None:
                for group in resolver.active_uids:
                    result = resolver.resolve_members(group)
                    if not result.ok:
                        raise _Unresolved(str(result.error))
                    known.update(str(member) for member in result.value)
            self._readers = sorted(known)
        return sorted(set(self._readers) | ({PUBLIC_READER} if public else set()))

    def sees(self, reader: str, uids) -> bool:
        from lib.viewer_projection import Viewer
        wanted = [str(uid) for uid in uids if uid]
        result = self.projection.filter_visible_uids(wanted, Viewer(str(reader)))
        if not result.ok:
            raise _Unresolved(str(result.error))
        return not set(wanted) - set(result.value)

    def source_paths(self, source: str) -> list:
        """The source's own record file and, for a filed source, its original: what the whole-source rule reads."""
        path = governed_path.resolve_governed_path(str(source), self.root)
        if path is None or not Path(path).is_file():
            raise _Unresolved(source)
        paths = [Path(path)]
        front = _front(Path(path))
        original = front.get("source_path") or front.get("original_path")
        if front.get("type") == "external-artifact" and original:
            candidate = Path(str(original))
            candidate = candidate if candidate.is_absolute() else self.root / candidate
            if candidate.exists():
                paths.append(candidate)
        return paths

    def shown_whole(self, reader: str, source: str, paths) -> bool:
        """The reader may see the source's uid, and the whole-source rule shows it to them."""
        if not self.sees(reader, [source]):
            return False
        from lib.source_disclosure import SourceDisclosure
        from lib.viewer_projection import Viewer

        def visible(uids):
            result = self.projection.filter_visible_uids(tuple(uids), Viewer(str(reader)))
            if not result.ok:
                raise _Unresolved(str(result.error))
            return set(result.value)
        disclosure = SourceDisclosure(self.root, visible, rows=self.rows())
        return not any(disclosure.declined(path) for path in paths)

    def segment_allows(self, project: str, source: str) -> bool:
        """The segment rule: the source is at least as wide as the project."""
        from lib.work_graph import membership_segment_allows
        rows = self.rows()
        if project not in rows or source not in rows:
            raise _Unresolved("not current")
        return bool(membership_segment_allows(rows[project], rows[source], self.root))

    def every_reader_may_know(self, readers, project: str, list_uid, source: str, paths) -> bool:
        """Each of `readers` may see the project, the list (when there is one) and the whole source."""
        if not readers:
            raise _Unresolved("no readers")
        records = [project] + ([list_uid] if list_uid else [])
        return all(self.sees(reader, records) and self.shown_whole(reader, source, paths) for reader in readers)


#: An owner written with its generation (`metis-g91`, `researcher-r12`): the agent's name, a hyphen, a short letter
#: prefix and the generation number.
_GENERATION = _re.compile(r"^(?P<agent>[a-z0-9][a-z0-9_-]*?)-[a-z]{1,3}\d+$")


def _agent_identity(root: Path, name: str):
    """The recipient for exactly this agent name: an `agents/<name>/` folder AND a `vault/agents` identity saying
    `agent: <name>` (a retired agent counts). Either alone is no agent: `agents/mike/` holds a person's notes."""
    if not _AGENT_NAME.match(name) or not (Path(root) / "agents" / name).is_dir():
        return None
    for path in sorted((Path(root) / "vault" / "agents").glob("*.md")):
        try:
            snapshot = parse_markdown_bytes(path.read_bytes(), path)
            front = governed_path.identifiers_as_text(dict(snapshot.frontmatter), snapshot.frontmatter_text)
        except Exception:  # noqa: BLE001 - an identity that cannot be read names nobody
            continue
        if str(front.get("agent") or "") == name and front.get("uid"):
            uid = str(front["uid"])
            party = str(front.get("party_uid") or "")
            address = party if governed_path.is_governed_uid_shape(party) else uid
            from lib import agent_viewer
            # `viewer` is who the access authority knows this agent as (the one rule, lib/agent_viewer.py), so an agent
            # answering as itself and an owner written as the agent's name compare like with like (f01516ae26fd).
            return {"name": name, "viewer": agent_viewer.viewer_uid(root, {"uid": uid, "party_uid": party}),
                    "address": address, "record": uid}
    return None


def _agent(root: Path, name):
    """`{"name", "viewer", "address"}` when `name` names an agent of this Studio, else None: the name is then a person
    or a label, takes the next rung of the ladder and adds no recipient (AC10). An agent is a name with BOTH an
    `agents/<name>/` folder and an agent identity (independent read F1). An owner written with its generation
    (`metis-g91`) is that agent (F6)."""
    name = str(name or "").strip()
    found = _agent_identity(root, name)
    if found is None:
        generation = _GENERATION.match(name)
        if generation:
            found = _agent_identity(root, generation.group("agent"))
    return found


def _ladder(root: Path, decision_owner, project_owner):
    """(case, recipient or None): the decision's owner when an agent, else the project's owner when an agent, else
    nobody (AC10). The project's owner stands in for the keeper the Studio does not have."""
    first = _agent(root, decision_owner)
    if first:
        return "owner", first
    second = _agent(root, project_owner)
    if second:
        return "project-owner", second
    return "undelivered", None


def _emitter(root: Path):
    """The strict event writer, every binding on this Studio's root (never this tree's own bus)."""
    from lib.orient_usage import _strict_emitter
    return _strict_emitter(root)


# ── once per identity (Argus A226's gate on 7e5c0db65a) ─────────────────────────────────────────────────────────────
#
# A look at the log, an emit and a record are separate steps, so two runs that interleave between them each found
# nothing and each emitted: one proposal sent its owner two messages (a first send and a recovery, or two recoveries),
# and one source version got two receipts. Every path that sends a proposal's message or writes a version's receipt
# therefore looks, emits and records under ONE lock named for the stable identity: the proposal's list and row, or the
# source and its fingerprint. It is its own file, never the list's lock, which is released before any emit (AC14).

#: How long a send or a close waits for another run of the same one before it fails loudly, having written nothing.
ONCE_TIMEOUT_S = LOCK_TIMEOUT_S


class _OnceBusy(Exception):
    """Another run held this identity's lock for ONCE_TIMEOUT_S; this run looked at and wrote nothing under it."""

    def __init__(self, held: str) -> None:
        super().__init__(held)
        self.held = held


def _once_path(root: Path, kind: str, *identity) -> Path:
    """The lock file for one stable identity: `proposal` with the list and row, or `receipt` with the source and its
    fingerprint."""
    relative = lock_transaction.LOCK_JOURNAL_DIR.relative_to(lock_transaction.VAULT_ROOT)
    name = "-".join(_re.sub(r"[^A-Za-z0-9_.]", "_", str(part)) for part in (kind, *identity))
    return Path(root) / relative / f"once-{name}.lock"


@contextmanager
def _once(root: Path, kind: str, *identity):
    """Held around look, emit and record for one identity, by the first send and by every recovery alike: a second run
    waits, then looks and finds the first's. A send that fails inside it has written nothing and releases it, so the
    same command can try again. A wait that runs out raises _OnceBusy."""
    held = _once_path(root, kind, *identity)
    stack = ExitStack()
    try:
        stack.enter_context(lock_transaction.exclusive_workspace_lock(timeout_s=ONCE_TIMEOUT_S, path=held))
    except lock_transaction.LockContention as exc:
        raise _OnceBusy(held.relative_to(Path(root)).as_posix()) from exc
    with stack:
        yield


def _addressable(root: Path, address: str) -> bool:
    """Whether the event log would take `address` as a message's subject (its own address-side guard, which passes
    every address when the Studio registers no party uids)."""
    emit = _emitter(root)
    try:
        party = emit.__globals__["_registered_party_uids"]()
    except Exception:  # noqa: BLE001 - the guard fails open on an unreadable registry; so does this question
        return True
    return not party or address in party


def _log_readers(audience: _Audience) -> list:
    """Who may read the shared event log: every identity the Studio lists, and an unlisted reader (the board's
    public-reader sentinel), because nothing establishes that the log's audience is closed (Argus A225,
    step3-restricted-sources.md, ruling 2). Whatever is published there must be permitted to all of them."""
    return audience.readers(public=True)


def _require_whole_source(audience: _Audience, project: str, list_uid: str, source: str, recipient) -> None:
    """AC5 and AC10, before any effect: every reader of the project or its list, the message's recipient, and the
    shared log's readers when a message is to be sent, may see the whole source. Else UNSAFE."""
    try:
        paths = audience.source_paths(source)
        if not audience.segment_allows(project, source):
            raise _Unresolved("segment")
        readers = [reader for reader in audience.readers(public=True)
                   if audience.sees(reader, [project]) or audience.sees(reader, [list_uid])]
        if not readers:
            raise _Unresolved("no reader of the project")
        if not all(audience.shown_whole(reader, source, paths) for reader in readers):
            raise _Unresolved("a reader")
        if recipient is not None:
            if not audience.every_reader_may_know([recipient["viewer"]], project, list_uid, source, paths):
                raise _Unresolved("the recipient")
            if not audience.every_reader_may_know(_log_readers(audience), project, list_uid, source, paths):
                raise _Unresolved("the log")
            if not _addressable(audience.root, recipient["address"]):
                raise _Unresolved("the address")
    except DecisionListError:
        raise
    except Exception as exc:  # noqa: BLE001 - whatever cannot be determined refuses, in the one neutral sentence
        raise DecisionListError(UNSAFE) from exc


def _cite(root: Path, viewer: str, source: str, first: int, last: int) -> dict:
    """The evidence object, from the Studio's own evidence reader re-reading the span as the proposer: its slice hash
    and source hash, never values this module computes. A span it cannot cite is refused."""
    tool = Path(root) / "vault" / "tools" / "tropo-evidence.py"
    if not tool.is_file():
        raise DecisionListError("this Studio has no evidence reader (vault/tools/tropo-evidence.py), so no span can "
                                "be cited. Nothing was written.")
    try:
        done = subprocess.run([sys.executable, "-B", str(tool), "--as", str(viewer), "cite", str(source), str(first),
                               str(last), "--json"], cwd=str(root), capture_output=True, text=True, timeout=300)
        payload = _json.loads(done.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        done, payload = None, {}
    if done is None or done.returncode != 0 or not isinstance(payload, dict) or not payload.get("ok"):
        said = payload.get("message") if isinstance(payload, dict) else None
        raise DecisionListError(f"the reader cannot cite lines {first}-{last} of {source} for this caller"
                                + (f" ({said})" if said else "") + ". Nothing was written.")
    if payload.get("source_kind") not in ("markdown", "imported-text"):
        raise DecisionListError(f"lines {first}-{last} of {source} are not lines of a Markdown or text original, so "
                                "they cannot be cited in a proposal. Nothing was written.")
    return {"source": str(source), "first_line": int(first), "last_line": int(last),
            "lines_sha256": str(payload["slice_sha256"]), "source_sha256": str(payload["source_hash"])}


def _cited_source(row: dict):
    evidence = row.get("item_evidence")
    return evidence.get("source") if isinstance(evidence, dict) else None


def _overlaps(row: dict, first: int, last: int) -> bool:
    evidence = row.get("item_evidence")
    try:
        return int(evidence["first_line"]) <= last and first <= int(evidence["last_line"])
    except (TypeError, KeyError, ValueError):
        return False


def _existing_proposal(rows, replaces, source: str, first: int = 0, last: int = 0):
    """The open proposal that makes this one a repeat (AC6), or None: from this source against this row; or, for a
    proposal that replaces nothing (increment 2), from this source, replacing nothing, over an overlapping span."""
    for row in rows:
        if row.get("item_status") != "proposed" or _cited_source(row) != source:
            continue
        relates = str(row.get("item_relates_to") or "")
        if replaces and relates == replaces:
            return row
        if not replaces and not relates and _overlaps(row, first, last):
            return row
    return None


def _target(rows, replaces: str, project_uid: str) -> dict:
    row = next((r for r in rows if str(r.get("item_id")) == replaces), None)
    if row is None or row.get("item_status") != "accepted":
        raise DecisionListError(f"--replaces {replaces} is not an accepted decision of project {project_uid}'s "
                                "decision list. --replaces takes the row ID the worksheet prints beside each "
                                "accepted decision (such as r1), not a list or record uid. Nothing was written.")
    return row


def _span(value, flag: str) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        number = 0
    if number < 1:
        raise DecisionListError(f"propose needs {flag} as a line number of 1 or more. Nothing was written.")
    return number


def propose(root: Path, project_uid: str, *, replaces, text, source, first_line, last_line, why, actor: str,
            viewer: str, owner=None) -> dict:
    """One proposed row, in the named project's own list, and at most one owner message with a reply required (AC5,
    AC6, AC10). With `replaces` the row proposes a change to that accepted decision and its owner is that row's.
    Without it (increment 2, AC19) the row proposes a new decision: no item_relates_to, owner `owner` or else the
    project record's owner, and a span of at most NEW_DECISION_MAX_LINES lines. A repeat (same source, same row, still
    open; or, replacing nothing, same source and an overlapping span) writes nothing and names the existing proposal.
    Refused before any effect, writing nothing: an empty text, reason or actor; `owner` given with `replaces`; no owner
    for a new decision; a new decision's span over the limit; a project that names no list (AC18, and no list is
    created); a caller who cannot read the project or its list; a project or list that takes no write; a row that is
    not an accepted decision; a span the reader cannot cite for the caller; and, in one neutral sentence, a source that
    some reader of what would be written may not see whole, or a readership that cannot be determined.

    The result carries `dates` (the cited version's stored date and basis, the target's accepted time, and whether the
    source is clearly older) and `date_warning`, the chronology saved in the row's `item_note` when it is, else None.
    A warning asks no confirmation: the proposal is written either way (Argus A226). A new decision has no target to
    compare with, so both are None."""
    root = Path(root)
    replaces = str(replaces or "").strip() or None
    owner = str(owner or "").strip() or None
    if replaces and owner:
        raise DecisionListError("propose takes --owner only for a new decision (no --replaces): a proposed change is "
                                "owned by the decision it would replace. Nothing was written.")
    text = _needed(text, "propose", "--text", "the decision as the source would change it")
    source = _needed(source, "propose", "--source <uid>", "the filed source the change comes from")
    why = _needed(why, "propose", "--why", "one line of reason")
    actor = _needed(actor, "propose", "--as", "who is proposing")
    first, last = _span(first_line, "--first-line"), _span(last_line, "--last-line")
    if last < first:
        raise DecisionListError("propose needs --last-line at or after --first-line. Nothing was written.")
    if not replaces and last - first + 1 > NEW_DECISION_MAX_LINES:
        raise DecisionListError(f"a new decision cites at most {NEW_DECISION_MAX_LINES} lines, the lines that state "
                                f"it; lines {first}-{last} are {last - first + 1}. Cite the sentence that states the "
                                "decision. Nothing was written.")
    _require_access(root, viewer, [project_uid], project_uid)
    list_uid = named_list(root, project_uid)
    if not list_uid:
        raise DecisionListError(f"project {project_uid}: {NOT_NAMED}. propose creates no list; the first decisions "
                                "record creates it. Nothing was written.")
    _require_list_access(root, project_uid, list_uid, viewer)
    project_path = _require_editable_project(root, project_uid)
    wrapper, header, data_path = _load(root, project_uid, list_uid)
    _require_writable_list(list_uid, header, wrapper, data_path)
    project_owner = _front(project_path).get("owner")
    if replaces:
        decision_owner = _target(list_rows.read_rows(data_path), replaces, project_uid).get("item_owner")
    else:
        decision_owner = owner or (str(project_owner).strip() if project_owner not in (None, "") else None)
        if not decision_owner:
            raise DecisionListError(f"project {project_uid} records no owner, so a new decision proposed here needs "
                                    "--owner <name>: who accepts or declines it. Nothing was written.")
    _require_filed_here(root, project_uid, source)
    evidence = _cite(root, viewer, source, first, last)
    try:
        case, recipient = _ladder(root, decision_owner, project_owner)
    except _Unresolved as exc:
        raise DecisionListError(UNSAFE) from exc
    owners = (decision_owner, project_owner)

    def repeat(row: dict) -> dict:
        # The existing row's owner routes its message, never this run's --owner (Argus A227's hold on 8b94ffeb22).
        stored = row.get("item_owner")
        try:
            stored_case, stored_recipient = _ladder(root, stored, project_owner)
        except _Unresolved as exc:
            raise DecisionListError(UNSAFE) from exc
        outcome = _repeat(root, viewer, row, project=project_uid, list_uid=list_uid, replaces=replaces,
                          source=source, case=stored_case, recipient=stored_recipient)
        outcome["item_owner"] = stored
        if owner and name_key(owner) != name_key(stored):
            outcome["said"] += (f"; --owner {owner} differs from the proposal's recorded owner {stored} and does not "
                                "change it: the recorded owner accepts or declines it")
        return outcome
    existing = _existing_proposal(list_rows.read_rows(data_path), replaces, source, first, last)
    if existing:
        return repeat(existing)
    _require_whole_source(_Audience(root), project_uid, list_uid, source, recipient)

    from lib import origin_ids
    planned = origin_ids.next_row_id(root, data_path, list_rows.read_rows(data_path))
    if planned.refusal:
        raise DecisionListError(planned.refusal)
    row = {"item_text": text, "item_owner": decision_owner, "item_status": "proposed",
           **({"item_relates_to": replaces} if replaces else {}), "item_evidence": evidence, "item_why": why,
           "item_added_date": _today(), "item_added_by": actor}
    again = None
    dates = note = None
    sending = ExitStack()
    with _list_lock(root, data_path):
        fresh = list_rows.read_rows(data_path)  # the rows as they are now, under the list's own lock
        held = _target(fresh, replaces, project_uid) if replaces else None
        again = _existing_proposal(fresh, replaces, source, first, last)
        if again is None:
            number = max(int(planned.item_id[1:]), int(list_rows.next_item_id(fresh)[1:]))
            row = {"item_id": f"r{number}", **row}
            # The date check (Argus A226, ruling 2): the target as read under this lock, the cited version's own date.
            # A new decision has no target, so nothing to compare.
            if held is not None:
                dates, note = _date_finding(root, source, evidence, held, replaces)
            if note is not None:
                row["item_note"] = note
            records = [log_change({}, row, list_uid, changed_at=_stamp(_utc_now()), actor=actor, tool="tropo-project",
                                  sender=_sender(viewer, project_uid))]
            list_rows.validate_row(row, list_header=header, caller_supplied=False)
            hold_fresh(root, sending, records)
            list_rows.write_rows(data_path, list_rows.order_rows(fresh + [row], header.get("list_order")))
    if again is not None:   # another writer filed it meanwhile: a repeat, handled outside the lock
        return repeat(again)
    # The rows index, the change event and the message follow the write, after the lock is released.
    with sending:
        indexed = _refresh_index(root, list_uid)
        outcome = {"project": project_uid, "decision_list": list_uid, "outcome": "proposed", "row": row["item_id"],
                   "relates_to": replaces, "item_owner": row["item_owner"], "evidence": evidence, "notified": case,
                   "message": None, "index": "refreshed" if indexed else "pending", "persistence": "uncommitted",
                   "dates": dates, "date_warning": note}
        said_events(outcome, list_uid, records, *send_held(root, records))
    outcome["receipt_note"] = _receipt_note(root, project_uid, list_uid, source, evidence["source_sha256"],
                                            [row["item_id"]])
    if recipient is None:
        outcome["said"] = _no_endpoint(owners)
        return finish_said(outcome)
    sent = _notify_once(root, viewer, recipient, outcome, project=project_uid, list_uid=list_uid, row=row["item_id"],
                        relates_to=replaces, source=source, case=case)
    if sent == "already sent":
        outcome["said"] = (f"the proposal {row['item_id']} is written; its message to {recipient['name']} was already "
                           "sent by another run of this proposal")
    return finish_said(outcome)


def _notify_once(root: Path, viewer: str, recipient: dict, outcome: dict, *, project: str, list_uid: str, row: str,
                 relates_to: str, source: str, case: str):
    """The proposal's one owner message: sent unless the log already holds it, looked for and sent under the proposal's
    own lock (`_once`), by the first send and every repeat alike. Updates `outcome` truthfully and returns "sent",
    "already sent", "settled" (accepted or declined before it could be sent: none is sent, since nothing would answer
    it), or None when this run sent nothing (the send failed, or another run held the lock throughout).

    `accept` and `decline` change the row BEFORE they take this lock to answer, so a status read inside it cannot miss
    them: either it still reads proposed and their answer comes after this send, or it reads settled."""
    try:
        with _once(root, "proposal", list_uid, row):
            earlier = _sent_message(root, project, list_uid, row)
            if earlier is None:
                status = _row_status(root, project, list_uid, row)
                if status != "proposed":
                    outcome.update(notified="not sent: settled", recipient=recipient["name"])
                    outcome["said"] = (f"the proposal {row} is written and was already {status} before its message to "
                                       f"{recipient['name']} could be sent, so no message was sent")
                    return "settled"
            event = earlier or _send_owner_message(root, viewer, recipient, project=project, list_uid=list_uid,
                                                   row=row, relates_to=relates_to, source=source, case=case)
    except _OnceBusy as busy:
        _message_unsettled(outcome, recipient, row, case, busy.held)
        return None
    except Exception as exc:  # noqa: BLE001 - the row IS written; say so truthfully, never REFUSED
        _message_not_sent(outcome, recipient, row, case, exc)
        return None
    notified = ((earlier or {}).get("data") or {}).get("notified") or case
    outcome.update(message=event.get("id") or event.get("event_uid"), notified=notified, recipient=recipient["name"])
    return "already sent" if earlier else "sent"


def _row_status(root: Path, project: str, list_uid: str, row: str):
    """The row's status as the list holds it now, or None when the list holds no such row."""
    _wrapper, _header, data_path = _load(root, project, list_uid)
    return next((str(item.get("item_status")) for item in list_rows.read_rows(data_path)
                 if str(item.get("item_id")) == str(row)), None)


def _message_unsettled(outcome: dict, recipient: dict, row: str, case: str, held: str) -> None:
    """Another run of the same proposal held its lock past the bound: the row is written, this run sent nothing, and
    the other may be sending it. Said so, loudly (a message error, so the command exits non-zero)."""
    outcome.update(notified="undetermined", intended=case, message=None,
                   message_error=f"another run of this proposal held its lock ({held}) for {ONCE_TIMEOUT_S:g} seconds")
    outcome["said"] = (f"the proposal {row} is written, and this run did not send its message to {recipient['name']}: "
                       f"another run of the same proposal held its lock ({held}) for {ONCE_TIMEOUT_S:g} seconds and "
                       "may be sending it; run the same propose again, which sends it only if none was sent")


def _no_endpoint(owners) -> str:
    decision_owner, project_owner = (str(owner or "(none)") for owner in owners)
    return (f"neither the decision's owner ({decision_owner}) nor the project's owner ({project_owner}) is an agent of "
            "this Studio (an agent identity with its agents/ folder), so no message was sent: tell the owner in "
            "person; the project board shows the proposal waiting for them")


def _message_not_sent(outcome: dict, recipient: dict, row: str, case: str, exc: Exception) -> None:
    """The row is written and its required message is not: said truthfully (nobody was notified), with how to finish
    (the same propose again sends it, AC6's repeat), and the failure's kind only, never its text (which may carry
    paths)."""
    outcome.update(notified="undelivered", intended=case, message=None,
                   message_error=f"the owner message to {recipient['name']} could not be written to the event log "
                                 f"({type(exc).__name__})")
    outcome["said"] = (f"the proposal {row} is written, and its message to {recipient['name']} was NOT sent "
                       f"({type(exc).__name__}); run the same propose again to send it")


def _sent_messages(root: Path, project: str, list_uid) -> dict:
    """row -> the case its owner message names, for every proposal message this project's list has sent."""
    sent = {}
    for event in _bus(root, MESSAGE_KIND):
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if (event.get("type") == "tropo.message.sent" and data.get("kind") == MESSAGE_KIND
                and data.get("project") == project and data.get("list") == list_uid
                and data.get("notified") in NOTIFIED_CASES):
            sent[str(data.get("row"))] = data["notified"]
    return sent


def _sent_message(root: Path, project: str, list_uid, row: str):
    """The owner message this proposal row has already sent, or None: what `_notify_once` looks for under its lock."""
    for event in _bus(root, MESSAGE_KIND):
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if (event.get("type") == "tropo.message.sent" and data.get("kind") == MESSAGE_KIND
                and data.get("project") == project and data.get("list") == list_uid
                and str(data.get("row")) == str(row) and data.get("notified") in NOTIFIED_CASES):
            return event
    return None


def _repeat(root: Path, viewer: str, row: dict, *, project: str, list_uid: str, replaces: str, source: str, case: str,
            recipient) -> dict:
    """AC6's repeat: no second row. When the existing proposal's required message was never sent (an earlier write
    of it failed), it is sent now, after the same whole-source rule as a first proposal (independent read F2), and
    through the same once-only send as the first (`_notify_once`): a look here only spares the audience check."""
    row_id = str(row["item_id"])
    outcome = {"project": project, "decision_list": list_uid, "outcome": "already proposed", "row": row_id,
               "relates_to": replaces, "message": None,
               "said": (f"{row_id} already proposes a change to {replaces} from this source" if replaces else
                        f"{row_id} already proposes a new decision from overlapping lines of this source")
               + "; no row was written"}
    # The chronology the first proposal saved, shown again as saved (Argus A226, ruling 3); nothing is recomputed.
    saved = row.get("item_note")
    if isinstance(saved, str) and saved.startswith(NOTE_PREFIX):
        outcome["date_warning"] = saved
    if recipient is None or row_id in _sent_messages(root, project, list_uid):
        return outcome
    _require_whole_source(audience=_Audience(root), project=project, list_uid=list_uid, source=source,
                          recipient=recipient)
    sent = _notify_once(root, viewer, recipient, outcome, project=project, list_uid=list_uid, row=row_id,
                        relates_to=replaces, source=source, case=case)
    if sent == "sent":
        outcome["said"] += f"; its message to {recipient['name']}, never sent before, was sent now"
    return outcome


def _require_filed_here(root: Path, project_uid: str, source: str) -> None:
    """A proposal cites a source filed in its own project, the one its check can close (independent read F7)."""
    from lib import project_check
    refused = DecisionListError(f"{source} is not a source filed in this project, so a proposal here cannot cite it. "
                                "Nothing was written.")
    try:
        _sidecar, _entry, record, _companion = project_check._pair(root, source)
    except ValueError:
        raise refused from None
    if not project_check.in_project(root, project_uid, record):
        raise refused


def _send_owner_message(root: Path, sender: str, recipient: dict, *, project: str, list_uid: str, row: str,
                        relates_to: str, source: str, case: str) -> dict:
    """One message event with a reply required, carrying pointers only: never the proposed text, its reason or any
    line of the source."""
    data = {"work": project, "kind": MESSAGE_KIND, "project": project, "list": list_uid, "row": row,
            "relates_to": relates_to, "source": source, "notified": case, "reply_required": True,
            "to": recipient["name"],
            "headline": (f"A change is proposed to decision {relates_to} of project {project}" if relates_to else
                         f"A new decision is proposed in project {project}"),
            "body": (f"Row {row} of decision list {list_uid} proposes "
                     + (f"replacing decision {relates_to}" if relates_to else "a new decision")
                     + f", citing source {source}. Read it with: python3 vault/tools/tropo-project.py decisions "
                       f"{project} show --as {recipient['name']}. The decision's owner accepts or declines it.")}
    sender = sender if governed_path.is_governed_uid_shape(str(sender)) else project
    return _emitter(root)("tropo.message.sent", "/tools/tropo-project", sender, "evergreen",
                          subject=recipient["address"], data=data)


# ── the receipt ───────────────────────────────────────────────────────────────────────────────────


def _bus(root: Path, needle: str):
    """Every event on this Studio's log whose line mentions `needle`, parsed. Read-only."""
    for stream in sorted((Path(root) / "vault" / "events").rglob("*.jsonl")):
        try:
            with stream.open(encoding="utf-8") as handle:
                for line in handle:
                    if needle not in line:
                        continue
                    try:
                        event = _json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        yield event
        except OSError:
            continue


def _notified(root: Path, project: str, list_uid, proposals):
    """Which AC10 case applied to each proposal, read from what was sent: the case its owner message names, or
    `undelivered` when none was sent. None when nothing was proposed; one value when they agree."""
    if not proposals:
        return None
    sent = _sent_messages(root, project, list_uid)
    cases ={row: sent.get(row, "undelivered") for row in proposals}
    values = set(cases.values())
    return values.pop() if len(values) == 1 else cases


#: What makes two ordinary receipts one close (AC9 as amended: one receipt per source version): the project, its list,
#: the source and its version. The rows and proposals a receipt lists are what that close found, not which close it is.
RECEIPT_IDENTITY = ("project", "list", "source", "source_sha256")


def _existing_receipt(root: Path, receipt: dict):
    """The id of the ordinary receipt already written for this version of this source in this project's list (a retry,
    or a run that waited for another, reuses it, even when the list has changed since), or None."""
    for event in _bus(root, receipt["source"]):
        if event.get("type") != RECEIPT_TYPE or not isinstance(event.get("data"), dict):
            continue
        if all(event["data"].get(key) == receipt[key] for key in RECEIPT_IDENTITY):
            return event.get("id") or event.get("event_uid")
    return None


def _reused_facts(root: Path, event_id, receipt: dict) -> dict:
    """The facts the reused receipt carries, which the result reports (they may predate a change to the list)."""
    from lib import project_check
    data = (project_check.find_receipt_event(root, event_id) or {}).get("data") or {}
    return {key: data.get(key, receipt.get(key)) for key in receipt}


def _receipt_note(root: Path, project: str, list_uid, source: str, version: str, rows) -> str | None:
    """A proposal filed after its source's check closed (Argus A226, proposal-after-checked-ruling.md): the sentence
    saying the ordinary receipt already kept for this version of this source does not include `rows` (proposal row IDs
    the caller can see), or None when no such receipt is kept or it includes them all. Read-only: the receipt stays
    as the record of what the check found when it closed, and the proposal stays valid."""
    from lib import project_check
    event_id = _existing_receipt(root, {"project": project, "list": list_uid, "source": source,
                                        "source_sha256": version})
    if event_id is None:
        return None
    kept = ((project_check.find_receipt_event(root, event_id) or {}).get("data") or {}).get("proposals") or []
    missing = [str(row) for row in rows if str(row) not in kept]
    if not missing:
        return None
    return (f"{source}: the receipt {event_id} for this version was kept when its check closed, and it does not "
            f"include proposal {', '.join(missing)}; that receipt stays as it was, and the proposal stands")


def _index_followed(root: Path, source: str, closed: dict) -> dict:
    """A version already checked: its index row is repaired first when an earlier close left it pending (filing AC4,
    Argus A226's gate on 7e5c0db65a), and the answer says what was written."""
    from lib import project_check
    try:
        refreshed = project_check.repair_index(root, [source])
    except project_check.IndexPending as pending:
        return {**closed, "index": "pending",
                "said": f"{source}: this version is already checked and no receipt was written; {pending}"}
    except Exception as exc:  # noqa: BLE001 - the index lock or its files could not be read: said, never REFUSED
        return {**closed, "index": "pending",
                "said": f"{source}: this version is already checked and no receipt was written; whether its index row "
                        f"agrees could not be looked at now ({type(exc).__name__}); run the same command again"}
    if refreshed:
        return {**closed, "index": "refreshed",
                "said": f"{source}: this version is already checked; its index row, left pending by an earlier close, "
                        "is refreshed now"}
    return closed


def _keep_unmarked_receipt(root: Path, source: str, receipt: dict) -> None:
    """AC18: a source that carries no decision-check state (filed before the project named a list) still keeps its
    scoped receipt, on its own pair, through the one atomic pair write; its state is left as it is."""
    from lib import import_pair, index_surfaces, project_check
    with index_surfaces.index_write_lock(Path(root).resolve()):
        sidecar, entry, record, _companion = project_check._pair(root, source)
        if record.get(project_check.STATE_KEY):
            raise ValueError(f"{source} is marked for a decision check; its close keeps the receipt")
        text = _json.dumps({key: receipt[key] for key in project_check.RECEIPT_KEYS}, sort_keys=True,
                           separators=(",", ":"))
        import_pair.patch_pair(sidecar, entry, {project_check.RECEIPT_KEY: text})


def _check_one(root: Path, audience: _Audience, project: str, list_uid, rows, source: str, fingerprint: str,
               actor: str, viewer: str) -> dict:
    from lib import project_check
    result = {"source": source}
    not_here = f"{source} is not a source filed in this project; no receipt was written for it"
    try:
        _sidecar, _entry, record, companion = project_check._pair(root, source)
    except ValueError:
        return {**result, "outcome": "refused", "said": not_here}
    # The same reader rule the worksheet that printed this command applies (project_check.Audience).
    if not project_check.Audience(root, viewer).may_read(source, record) or \
            not project_check.in_project(root, project, record):
        return {**result, "outcome": "refused", "said": not_here}
    now = project_check.content_fingerprint(root, record)
    if now is None:
        return {**result, "outcome": "refused",
                "said": f"{source}'s file is not on this machine, so no version of it can be closed; no receipt was "
                        "written"}
    if str(fingerprint or "").strip() != now:
        return {**result, "outcome": "refused",
                "said": f"{source}'s content is not the version the fingerprint names; no receipt was written and its "
                        "check stays open. Run the worksheet again and check what it lays out now"}
    # Every other refusal of the close runs here too, before anything is written (independent read F3), and a version
    # already closed is answered without writing a second receipt (F5).
    closed = _close_refusal(source, record, companion, now, root)
    if closed is not None and closed.get("outcome") == "already checked":
        # A proposal filed after the close is named, from rows as the one gate lets this caller read them. Only one
        # citing the version being checked: a proposal from another version is not this check's (Argus A227).
        shown = _Disclosure(root, viewer)
        later = [str(row.get("item_id")) for row in map(shown.row, rows)
                 if row.get("item_status") == "proposed" and _cited_source(row) == source
                 and isinstance(row.get("item_evidence"), dict) and row["item_evidence"].get("source_sha256") == now]
        note = _receipt_note(root, project, list_uid, source, now, later) if list_uid else None
        return {**result, **_index_followed(root, source, closed), **({"receipt_note": note} if note else {})}
    if closed is not None:
        return {**result, **closed}
    proposals = [str(row.get("item_id")) for row in rows
                 if row.get("item_status") == "proposed" and _cited_source(row) == source]
    receipt = {"project": project, "source": source, "source_sha256": now, "list": list_uid,
               "accepted_rows": [str(row.get("item_id")) for row in rows if row.get("item_status") == "accepted"],
               "proposals": proposals, "notified": _notified(root, project, list_uid, proposals)}
    result.update(receipt=receipt)
    try:
        paths = audience.source_paths(source)
        ordinary = (audience.segment_allows(project, source)
                    and audience.every_reader_may_know(_log_readers(audience), project, list_uid, source,
                                                       paths))
    except Exception:  # noqa: BLE001 - a log audience that cannot be determined gets no identifying event
        ordinary, paths = False, None
    # Look, emit and record under the version's own lock (`_once`): two closes of one version make one receipt.
    try:
        with _once(root, "receipt", source, now):
            if ordinary:
                event_id = _existing_receipt(root, receipt)
                if event_id is None:
                    result.update(kind="event")
                    event = _emitter(root)(RECEIPT_TYPE, "/tools/tropo-project", project, "evergreen",
                                           data={"work": project, **receipt})
                    event_id = event.get("id")
                else:
                    result.update(receipt=_reused_facts(root, event_id, receipt))
                result.update(kind="event", event=event_id)
                state = project_check.mark_checked(root, source, now, event_id=event_id)
            else:
                # The scoped receipt lives on the source's own pair: every reader of the source must be entitled to
                # all of it (project, list, rows and outcome).
                try:
                    entitled = paths is not None and all(
                        audience.sees(reader, [project] + ([list_uid] if list_uid else []))
                        for reader in audience.readers(public=True) if audience.sees(reader, [source]))
                except Exception:  # noqa: BLE001
                    entitled = False
                if not entitled:
                    return {"source": source, "outcome": "open", "said": f"{source}: {PENDING}"}
                result.update(kind="scoped")
                state = project_check.mark_checked(root, source, now, receipt=receipt)
                if state == "not marked":
                    _keep_unmarked_receipt(root, source, receipt)
    except _OnceBusy as busy:
        return {"source": source, "outcome": "busy",
                "said": f"{source}: another run is closing this version now (it held {busy.held} for "
                        f"{ONCE_TIMEOUT_S:g} seconds), so this run wrote no receipt and left its check as it was; run "
                        "the same command again to see the outcome"}
    except project_check.IndexPending as pending:  # the pair IS written: say what persisted, never "stays open"
        return {**result, "outcome": project_check.CHECKED if pending.landed else "already checked",
                "index": "pending", "said": f"{source}: the receipt is kept, and {pending}"}
    except Exception as exc:  # noqa: BLE001 - the operator is authorized for this source: the true reason, no raw text
        return {**result, "outcome": "open", "said": f"{source}: {_open_reason(root, result, exc)}"}
    return {**result, "outcome": state}


def _close_refusal(source: str, record: dict, companion: dict, now: str, root=None):
    """None when the close may go on; else the outcome that answers it without writing anything: every refusal
    `project_check.mark_checked` would make after a receipt is written, asked before one is (independent read F3), and
    a version already closed (F5: a retry writes nothing, even if the list has changed since)."""
    from lib import project_check
    state = record.get(project_check.STATE_KEY)
    if companion.get(project_check.STATE_KEY) != state:
        return {"outcome": "refused",
                "said": f"{source}: its record and its companion disagree on its decision-check state, so no receipt "
                        "was written and its check stays open; the next activation repairs the pair"}
    if state == project_check.UNREADABLE:
        return {"outcome": "refused",
                "said": f"{source} is text-unreadable: its text cannot be read yet, so no receipt was written and its "
                        "check stays open; once its text can be read, run the worksheet and check it"}
    if state == project_check.UNCHECKED and root is not None:
        partial = project_check.partial_reason(root, source, record)
        if partial:  # a v1.106 `unchecked` workbook of labels: its figures were never read (independent read 2, F1)
            return {"outcome": "refused",
                    "said": f"{source}: {project_check.incomplete_text(record, partial)}, so no receipt was written "
                            "and its check stays open"}
    if project_check._recorded_fingerprint(record) != now:
        return {"outcome": "refused",
                "said": f"{source}'s file changed since it was filed and is not refreshed yet, so no receipt was "
                        "written and its check stays open; the next activation refreshes it, then run the worksheet "
                        "again and check what it lays out"}
    if state == project_check.CHECKED and record.get(project_check.VERSION_KEY) in (None, now):
        return {"outcome": "already checked",
                "said": f"{source}: this version is already checked; nothing was written"}
    return None


def _open_reason(root: Path, result: dict, exc: Exception) -> str:
    """Why a close stays open, truthfully, for an operator the reader rule already admitted (independent read F4): a
    refusal of the state's one writer in its own words, else what failed to be written, by kind. Never the raw text of
    an unexpected failure, which may carry paths."""
    if isinstance(exc, ValueError) and not isinstance(exc, DecisionListError):
        said = str(exc)
        for prefix in {str(Path(root)), str(Path(root).resolve())}:
            said = said.replace(prefix + "/", "").replace(prefix, "the Studio")
        return f"{said}; its check stays open"
    kind = type(exc).__name__
    if result.get("kind") == "event" and result.get("event"):
        return (f"the receipt event is written, but the source's check state could not be written ({kind}); its check "
                "stays open. Run the same command again: it reuses that receipt")
    if result.get("kind") == "event":
        return f"the receipt event could not be written ({kind}); nothing was written and its check stays open"
    return (f"the scoped receipt could not be written to the source's record ({kind}); nothing was written and its "
            "check stays open")


def checked(root: Path, project_uid: str, *, sources, actor: str, viewer: str) -> dict:
    """Close the check of each (source, fingerprint) pair (AC9; filing spec AC4, AC7): one receipt per source, for
    the content version the worksheet laid out, including when no proposal was filed. A project that names no list
    reports that and still writes each receipt, with no list, rows or proposals (AC18); no list is created."""
    root = Path(root)
    actor = _needed(actor, "checked", "--as", "who ran the check")
    pairs = list(sources)
    if not pairs:
        raise DecisionListError("checked needs --source <uid> --fingerprint <sha256>, once for each source. "
                                "Nothing was written.")
    _require_access(root, viewer, [project_uid], project_uid)
    list_uid = named_list(root, project_uid)
    rows = []
    if list_uid:
        _require_list_access(root, project_uid, list_uid, viewer)
        _wrapper, header, data_path = _load(root, project_uid, list_uid)
        rows = list_rows.order_rows(list_rows.read_rows(data_path), header.get("list_order"))
    audience = _Audience(root)
    results = [_check_one(root, audience, project_uid, list_uid, rows, str(source), str(fingerprint or ""), actor,
                          viewer) for source, fingerprint in pairs]
    return {"project": project_uid, "decision_list": list_uid,
            "outcome": "found" if list_uid else NOT_NAMED, "sources": results}


# ── what a proposal shows (AC22, and a malformed evidence value) ────────────────────────────────────


def _proposal_facts(root: Path, view: dict) -> dict:
    """A row that cites a source carries that source's recorded `source_date` and `source_date_basis` (unknown when
    the source records none or cannot be read); a withheld row carries neither. `view` is a row as the one gate let
    it out: malformed evidence is said there, where the stored value is still seen."""
    if "withheld" in view:
        return {**view, "source_date": None, "source_date_basis": None}
    evidence = view.get("item_evidence")
    if isinstance(evidence, dict):
        date, basis = UNKNOWN, UNKNOWN
        try:
            path = governed_path.resolve_governed_path(str(evidence.get("source")), Path(root))
            front = _front(Path(path)) if path is not None else {}
            if front.get("source_date_basis") in ("stated", "inferred") and front.get("source_date"):
                date, basis = str(front["source_date"]), str(front["source_date_basis"])
        except Exception:  # noqa: BLE001 - unavailable metadata is unknown
            pass
        view = {**view, "source_date": date, "source_date_basis": basis}
    return view


def _proposal_lines(row: dict) -> list:
    lines = []
    if row.get("item_evidence_malformed"):
        lines.append("      item_evidence: malformed (stored as something other than an evidence object; no reader "
                     "can check it)")
    if row.get("source_date_basis"):
        lines.append(f"      source date: {row.get('source_date')} (basis {row.get('source_date_basis')})")
    if row.get("item_note") not in (None, ""):
        lines.append(f"      item_note: {_flat(row['item_note'])}")
    return lines


# ── the date check at proposal (Argus A226, stale-proposal-warning-ruling.md, 8 December 2026) ──────────────────────
#
# 1. `show` carries the shared date rule (project_check.DATE_RULE) and points at the worksheet, where a source's own date
#    is: `show` has no selected source, so the instruction is generic. 2. `propose` compares the cited version's stored
#    STATED date with the accepted time of the exact target row, read under the list's lock, each at its own precision
#    and offset, and finds a stale source only when the order is clear. 3. The finding is returned with both dates and
#    saved in the proposal's `item_note`, apart from the person's reason; the gate's disclosure rule decides who sees it.
#    The proposal is written either way, and the owner message stays pointer-only.

#: What every saved chronology begins with: how a repeat recognises the note `propose` wrote.
NOTE_PREFIX = "Date check at proposal:"

#: One whole ISO date, or date and time at minute, second or fractional precision, with an offset or none. Nothing
#: else is a date here: a value that does not match in full is no evidence (the shared reader's rule, project_check).
_INSTANT = _re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,9}))?)?"
                       r"(Z|[+-]\d{2}:?\d{2})?)?")
#: Every clock offset in use lies between UTC-12 and UTC+14: a date or time written without an offset may be any of them.
_ZONE_AHEAD, _ZONE_BEHIND = 14, 12


def _moment_range(value):
    """(earliest, latest) as UTC datetimes: the instants `value` can name at its own precision (a day, a minute, a
    second, a fraction), widened by every zone when it states no offset (or `-00:00`, which says the offset is unknown);
    the latest is exclusive. None for anything that is not one whole, possible date or stamp: a missing value, a value
    YAML retyped to a date and time (its written precision is gone), a malformed or impossible one."""
    from datetime import date, timedelta
    if isinstance(value, date) and not isinstance(value, datetime):
        value = value.isoformat()
    if not isinstance(value, str):
        return None
    match = _INSTANT.fullmatch(value)
    if not match:
        return None
    year, month, day, hour, minute, second, fraction, zone = match.groups()
    try:
        start = datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0),
                         int((fraction or "0")[:6].ljust(6, "0")), tzinfo=timezone.utc)
        if hour is None:
            unit = timedelta(days=1)
        elif second is None:
            unit = timedelta(minutes=1)
        elif fraction is None:
            unit = timedelta(seconds=1)
        else:
            unit = timedelta(microseconds=10 ** (6 - min(len(fraction), 6)))
        if zone is None or zone.replace(":", "") == "-0000":
            return start - timedelta(hours=_ZONE_AHEAD), start + unit + timedelta(hours=_ZONE_BEHIND)
        offset = timedelta(0)
        if zone != "Z":
            hours, minutes = int(zone[1:3]), int(zone[-2:])
            if hours > 23 or minutes > 59:
                return None
            offset = timedelta(hours=hours, minutes=minutes) * (1 if zone[0] == "+" else -1)
        return start - offset, start - offset + unit
    except (ValueError, OverflowError):
        return None


def _clearly_older(source_date, accepted_at) -> bool:
    """True only when every instant the source's date can name is before every instant the accepted time can name.
    Same-day ambiguity, an unstated offset that leaves the order open, and a missing or malformed value are False."""
    source, accepted = _moment_range(source_date), _moment_range(accepted_at)
    return bool(source and accepted and source[1] <= accepted[0])


def _cited_version_date(root: Path, source: str, evidence) -> tuple:
    """(date, basis) both files of the source's pair record for the version the citation names, or (None, "unknown").

    The pair's date describes the version whose fingerprint it records, so it describes the cited version only when
    that fingerprint, on both files, is the citation's `source_sha256`. A pair that cannot be read, two files that
    disagree on the fingerprint, the date or the basis, and another version all give unknown."""
    from lib import project_check
    cited = evidence.get("source_sha256") if isinstance(evidence, dict) else None
    try:
        _sidecar, _entry, record, companion = project_check._pair(root, source)
    except Exception:  # noqa: BLE001 - a pair that cannot be read now dates nothing
        return None, UNKNOWN
    facts = [(project_check._recorded_fingerprint(front), front.get(project_check.DATE_KEY),
              front.get(project_check.BASIS_KEY)) for front in (record, companion)]
    if not cited or facts[0] != facts[1] or facts[0][0] != cited:
        return None, UNKNOWN
    _fingerprint, date, basis = facts[0]
    if basis not in (project_check.STATED, project_check.INFERRED) or date in (None, ""):
        return None, UNKNOWN
    return date, basis


def _date_finding(root: Path, source: str, evidence: dict, target: dict, replaces: str) -> tuple:
    """(the dates the result reports, the chronology to save, or None): the cited version's stored date and basis, the
    target row's recorded accepted time, and whether the source is clearly older. Only a STATED date is compared; a
    row's creation date and a source's filing day are never comparison evidence. Called under the list's lock, with
    the target as read there."""
    accepted = target.get("item_accepted_at")
    accepted = accepted if isinstance(accepted, str) and accepted else None
    try:
        date, basis = _cited_version_date(root, source, evidence)
        older = basis == "stated" and _clearly_older(date, accepted)
    except Exception:  # noqa: BLE001 - the date check describes a proposal; failing, it never refuses one
        date, basis, older = None, UNKNOWN, False
    dates = {"source_date": None if date is None else str(date), "source_date_basis": basis, "accepted_at": accepted,
             "clearly_older": older}
    if not older:
        return dates, None
    note = (f"{NOTE_PREFIX} source {source}, as cited (sha256 {evidence.get('source_sha256')}), states its own date as "
            f"{date} (basis stated); decision {replaces}, which this proposal would replace, was accepted at "
            f"{accepted}. The source is clearly older than that decision. Rule on dates: a decision that came later "
            "than a source it seems to contradict stands. The decision's owner accepts or declines this proposal.")
    return dates, note


def _date_cue(project_uid: str, actor) -> dict:
    """What `show` says before a proposal: the shared date rule, and where a source's own date is read."""
    from lib import project_check
    actor = actor or "<your-name>"
    return {"rule": project_check.DATE_RULE,
            "instruction": ("A source's own date is not shown here. Before proposing a change to a decision, read the "
                            "source's date and basis on its worksheet, compare it with the decision's accepted time "
                            "under this rule, and propose only where the rule allows."),
            "worksheet": f"{project_check.PROJECT_TOOL} decisions {project_uid} check --source <source-uid> --as {actor}",
            "unchecked": project_check.listing_command(project_uid, actor)}


def _cue_lines(cue) -> list:
    if not isinstance(cue, dict):
        return []
    return [cue["rule"], f"{cue['instruction']} Worksheet: {cue['worksheet']} (unchecked sources: {cue['unchecked']})"]


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# Step 4: accept and decline (f0152774be54 AC7, AC8; the date half of AC22). Appended as its own section.
#
# ONE GESTURE, ONE WRITE. `accept` changes two rows when the proposal replaces a decision: the proposal becomes
# accepted and the decision it names becomes superseded, both at one instant from the UTC clock. Both changes are
# made to the rows as read UNDER the list's own lock, and land in ONE replacement of the file (lib/list_rows
# write_rows: a temp file and a rename). A fault anywhere before that rename leaves the file as it was, so the
# two rows change together or not at all. A proposal that replaces nothing (increment 2) is accepted alone.
#
# LOOK, CHANGE AND RECORD UNDER ONE LOCK. What was read before the lock only plans: under it the proposal must still
# be open and, for a replacement, its target still accepted; otherwise the gesture refuses, having changed neither
# row and leaving the owner message open (the owner can decline, or propose against the decision now in force).
#
# THE ACTOR. `--as` names who acts; it is asserted, never proof of identity. The gesture refuses a name that is
# neither the proposal's owner (its item_owner, as the name was given, as resolved, or as that agent's identity)
# nor the Studio principal (its sole active human principal, the one `--as` falls back to; a Studio with none or
# several has nobody who passes as principal). This catches mistakes, not malice; nothing here claims more.
# In a standalone Studio the owner may be a person with no record: tropo-project's `answering_identity` then hands the
# name in as the viewer, and it can pass only as that owner. A Studio with groups takes no such name.
#
# THE OWNER MESSAGE. After the write, outside the list's lock (AC14), the proposal's reply-required message, when one
# was sent, is answered as final: one `tropo.message.replied` correlated to it, pointers only (project, list, row,
# outcome), never the proposal's text, its reason or the decline reason. It is looked for and written under the
# proposal's own once-lock, the one its send takes, so two runs answer it once. A reply that cannot be written is
# said truthfully: the rows ARE changed, the message is NOT answered, and the same command answers it.
#
# THE SCOPE. Rows are found through the named project's own decision list only (Mike's 7 December rule): a principal
# accepting a project proposal changes that project's list and nothing else, never another project's list that
# happens to use the same row ids, and never a Studio decision record.
# ═════════════════════════════════════════════════════════════════════════════════════════════════

__all__ += ["accept", "decline", "studio_principal", "ANSWER_KIND"]

#: What marks the reply that closes a proposal's owner message, in its data.
ANSWER_KIND = "decision-proposal-answer"
#: What each gesture leaves an open proposal as.
SETTLED_AS = {"accept": "accepted", "decline": "declined"}
_DOING = {"accept": "accepting", "decline": "declining"}


def studio_principal(root: Path):
    """The Studio principal's governed uid: its SOLE active human principal, the one tropo-roadmap's `resolve_actor`
    takes when no `--as` is given. None when the Studio has none, or several (then nobody passes as the principal,
    and only a proposal's owner may settle it), or when the principal records cannot be read."""
    from lib.import_owner import active_human_principals
    try:
        found = active_human_principals(Path(root))
    except Exception:  # noqa: BLE001 - a principal that cannot be determined is nobody's pass
        return None
    return found[0] if len(found) == 1 else None


def name_key(value) -> str:
    """A person's name as it is compared: its words, ignoring case. Spaces, hyphens and underscores are one separator,
    and the break between two words is never erased (Argus A226: Anna Lee is not Ann Alee)."""
    words = _re.split(r"[\s_-]+", unicodedata.normalize("NFC", str(value or "")).casefold())
    return " ".join(word for word in words if word)


def _answers_to(root: Path, owner, *, actor, viewer, asserted) -> bool:
    """Whether the asserted actor is the name `owner` holds: that name as given with --as, the slug or governed uid it
    resolved to, or, for an owner that is an agent of this Studio (with or without its generation), that agent's
    identity. An owner recorded as a uid is matched exactly: a uid is never read as a name."""
    name = str(owner or "").strip()
    if not name_key(name):
        return False
    same = str if governed_path.is_governed_uid_shape(name) else name_key
    if same(name) in {same(value) for value in (asserted, actor, viewer) if value}:
        return True
    try:
        agent = _agent(root, name)
        mine = _agent(root, str(actor or "").strip())       # the answering agent's own record uid and address are it too
    except Exception:  # noqa: BLE001 - an owner that cannot be resolved is not this actor
        return False
    if mine and same(name) in {same(value) for value in (mine.get("record"), mine.get("address")) if value}:
        return True
    return bool(agent) and str(agent["viewer"]) == str(viewer)


def _require_actor(root: Path, row: dict, verb: str, *, actor, viewer, asserted, principal) -> str:
    """"owner" or "principal": who the asserted actor is to this proposal; otherwise the refusal, writing nothing."""
    if principal and str(viewer or "") == str(principal):
        return "principal"
    owner = row.get("item_owner")
    if _answers_to(root, owner, actor=actor, viewer=viewer, asserted=asserted):
        return "owner"
    raise DecisionListError(
        f"{asserted} may not {verb} proposal {row.get('item_id')}: only its owner ({owner or 'none recorded'}) or the "
        "Studio principal may. --as takes the name of the person who gave the answer; it is asserted, not proof of "
        "identity. "
        "Nothing was written.")


def _proposal_row(rows, proposal: str, project_uid: str) -> dict:
    row = next((r for r in rows if str(r.get("item_id")) == proposal), None)
    if row is None:
        raise DecisionListError(f"{proposal} is not a row of project {project_uid}'s decision list. Nothing was written.")
    return row


def _was_proposal(row: dict) -> bool:
    """A row that came from `propose`: it cites a source or names the decision it would replace."""
    return row.get("item_evidence") not in (None, "", [], {}) or row.get("item_relates_to") not in (None, "")


def _accepted(row: dict, instant: str) -> dict:
    """The proposal as the gesture leaves it: accepted from `instant`, its text, owner and evidence as they are."""
    return {**row, "item_status": "accepted", "item_accepted_at": instant, "item_changed_at": instant}


def _superseded(row: dict, instant: str) -> dict:
    """The decision a proposal replaces, as the gesture leaves it: superseded at the same instant the proposal is
    accepted. Its text, owner and reason are not written."""
    return {**row, "item_status": "superseded", "item_superseded_at": instant, "item_changed_at": instant}


def _declined(row: dict, reason: str, instant: str) -> dict:
    """The proposal as decline leaves it: declined, with the reason, when, and nothing else changed."""
    return {**row, "item_status": "declined", "item_close_reason": reason, "item_done_date": instant[:10],
            "item_changed_at": instant}


def _ceased(row: dict, target_id: str, target) -> DecisionListError:
    now = (target or {}).get("item_status") if target is not None else None
    said = f"is {now} now, not accepted" if now else "is no longer a row of this list"
    return DecisionListError(
        f"proposal {row.get('item_id')} would replace decision {target_id}, which {said}. Neither row was changed and "
        f"the owner message stays open: the owner can decline {row.get('item_id')}, or propose against the decision "
        "now in force. Nothing was written.")


def _changes(verb: str, fresh, row: dict, *, reason, project_uid: str) -> tuple:
    """(the changed rows by id, the instant, the superseded target's id or None): the gesture's change to the rows as
    read under the lock. Raises before anything is written when a replacement's target is no longer accepted."""
    instant = _stamp(_utc_now())
    if verb == "decline":
        return {str(row["item_id"]): _declined(row, reason, instant)}, instant, None
    target_id = str(row.get("item_relates_to") or "").strip()
    target = None
    if target_id:
        target = next((r for r in fresh if str(r.get("item_id")) == target_id), None)
        if target is None or target.get("item_status") != "accepted":
            raise _ceased(row, target_id, target)
    changed = {str(row["item_id"]): _accepted(row, instant)}
    if target is not None:
        changed[target_id] = _superseded(target, instant)
    return changed, instant, target_id or None


def accept(root: Path, project_uid: str, *, proposal, actor: str, viewer: str, asserted) -> dict:
    """AC7: one verb for both kinds of proposal. Under the list's lock, the open proposal becomes accepted and, when it
    replaces a decision that is still accepted, that decision becomes superseded, at one instant, in one write; a
    proposal that replaces nothing becomes accepted alone. Then its owner message is answered as final.

    Refused before any effect, writing nothing: an empty --proposal or --as; a project that names no list (no list is
    created); a caller who cannot read the project or its list; a project or list that takes no write; a row that is
    not in the named project's list; an asserted actor who is neither the proposal's owner nor the Studio principal; a
    proposal that is not open; a replacement whose target is not accepted as read under the lock."""
    return _settle(root, project_uid, "accept", proposal=proposal, reason=None, actor=actor, viewer=viewer,
                   asserted=asserted)


def decline(root: Path, project_uid: str, *, proposal, reason, actor: str, viewer: str, asserted) -> dict:
    """AC8: under the list's lock the open proposal becomes declined with its reason; no other row is written, so the
    decision it would have replaced keeps all seven fields. Then its owner message is answered as final. Refuses as
    `accept` does, and an empty reason."""
    reason = _needed(reason, "decline", "--reason", "why the proposal is declined")
    return _settle(root, project_uid, "decline", proposal=proposal, reason=reason, actor=actor, viewer=viewer,
                   asserted=asserted)


def _settle(root: Path, project_uid: str, verb: str, *, proposal, reason, actor, viewer, asserted) -> dict:
    root = Path(root)
    proposal = _needed(proposal, verb, "--proposal <row>", "the proposed row to settle")
    asserted = _needed(asserted, verb, "--as", f"who is {_DOING[verb]} it, by name")
    _require_access(root, viewer, [project_uid], project_uid)
    list_uid = named_list(root, project_uid)
    if not list_uid:
        raise DecisionListError(f"project {project_uid}: {NOT_NAMED}. {verb} creates no list; the first decisions "
                                "record creates it. Nothing was written.")
    _require_list_access(root, project_uid, list_uid, viewer)
    _require_editable_project(root, project_uid)
    wrapper, header, data_path = _load(root, project_uid, list_uid)
    _require_writable_list(list_uid, header, wrapper, data_path)
    principal = studio_principal(root)
    who = dict(actor=actor, viewer=viewer, asserted=asserted, principal=principal)

    # Planned outside the lock: a row that is not there, a row that is not an open proposal and a wrong actor are
    # answered without waiting for it. Nothing read here is written: under the lock every check is made again.
    rows_then = list_rows.read_rows(data_path)
    planned = _proposal_row(rows_then, proposal, project_uid)
    if planned.get("item_status") != "proposed":
        return _not_open(root, verb, planned, project=project_uid, list_uid=list_uid, viewer=viewer, who=who)
    acting_as = _require_actor(root, planned, verb, **who)

    settled = None
    sending = ExitStack()
    with _list_lock(root, data_path):
        fresh = list_rows.read_rows(data_path)  # the rows as they are now, under the list's own lock
        row = _proposal_row(fresh, proposal, project_uid)
        if row.get("item_status") != "proposed":
            settled = row   # another run settled it meanwhile: answered outside the lock
        else:
            acting_as = _require_actor(root, row, verb, **who)   # the owner as it stands now
            changed, instant, superseded = _changes(verb, fresh, row, reason=reason, project_uid=project_uid)
            # One record per row changed: a replacement changes two rows, so two records, in this one write.
            by_id = {str(r.get("item_id")): r for r in fresh}
            records = [log_change(by_id[row_id], new, list_uid, changed_at=instant, actor=asserted,
                                  tool="tropo-project", sender=_sender(viewer, project_uid))
                       for row_id, new in changed.items()]
            for new in changed.values():
                list_rows.validate_row(new, list_header=header, caller_supplied=False)
            hold_fresh(root, sending, records)
            list_rows.write_rows(data_path, list_rows.order_rows(
                [changed.get(str(r.get("item_id")), r) for r in fresh], header.get("list_order")))
    if settled is not None:
        return _not_open(root, verb, settled, project=project_uid, list_uid=list_uid, viewer=viewer, who=who)

    # The rows index, the change events and the owner message follow the write, after the lock is released.
    with sending:
        indexed = _refresh_index(root, list_uid)
        sent_failed = send_held(root, records)
    result = SETTLED_AS[verb]
    outcome = {"project": project_uid, "decision_list": list_uid, "outcome": result, "row": proposal,
               "as": acting_as, "actor": asserted, "index": "refreshed" if indexed else "pending",
               "persistence": "uncommitted"}
    if verb == "accept":
        outcome.update(superseded=superseded, item_accepted_at=instant,
                       item_superseded_at=instant if superseded else None)
        said = (f"proposal {proposal} is accepted and decision {superseded} is superseded, both at {instant}"
                if superseded else f"proposal {proposal} is accepted at {instant}; it replaces no decision")
    else:
        outcome.update(reason=reason)
        said = f"proposal {proposal} is declined; no other row was changed"
    outcome["said"] = said
    said_events(outcome, list_uid, records, *sent_failed)
    _close_message(root, viewer, outcome, project=project_uid, list_uid=list_uid, row=proposal, result=result)
    return finish_said(outcome)


def _not_open(root: Path, verb: str, row: dict, *, project: str, list_uid: str, viewer: str, who: dict) -> dict:
    """A proposal that is not open. When this very gesture already settled it (the same verb, run again) and its owner
    message is still unanswered (an earlier answer failed, or another run is mid-way), no row is changed and the message
    is answered now, for the same actors the gesture admits: the outcome is `already accepted` or `already declined`.
    Anything else is refused, nothing written."""
    status = row.get("item_status")
    row_id = str(row.get("item_id"))
    result = SETTLED_AS[verb]
    if status == result and (verb == "decline" or _was_proposal(row)) and _unanswered(root, project, list_uid, row_id):
        acting_as = _require_actor(root, row, verb, **who)
        outcome = {"project": project, "decision_list": list_uid, "outcome": f"already {result}", "row": row_id,
                   "as": acting_as, "actor": who.get("asserted"),
                   "said": f"proposal {row_id} is already {result}; no row was changed"}
        _close_message(root, viewer, outcome, project=project, list_uid=list_uid, row=row_id, result=result)
        return outcome
    shown = status if status not in (None, "") else "without a status"
    raise DecisionListError(f"{row_id} is {shown}, not an open proposal: only a proposed row can be {result}. "
                            "Nothing was written.")


def _answer_of(root: Path, message: dict):
    """The final reply that answers `message`, or None. The correlation the drain reads (correlationid, causationid or
    data.reply_to_id) against either of the message's identities."""
    from lib import event_identity
    keys = {str(value) for value in (event_identity.immutable_event_uid(message), message.get("id")) if value}
    for key in keys:
        for event in _bus(root, key):
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            linked = event.get("correlationid") or event.get("causationid") or data.get("reply_to_id")
            if event.get("type") == "tropo.message.replied" and data.get("final") is True and str(linked) in keys:
                return event
    return None


def _unanswered(root: Path, project: str, list_uid: str, row: str) -> bool:
    message = _sent_message(root, project, list_uid, row)
    return message is not None and _answer_of(root, message) is None


def _send_answer(root: Path, sender: str, message: dict, *, project: str, list_uid: str, row: str, result: str) -> dict:
    """The final reply: pointers the message itself carried, and the outcome. Never a proposal's text, its reason, the
    decline reason or a line of the source."""
    from lib import event_identity
    key = event_identity.immutable_event_uid(message)
    data = {"work": project, "kind": ANSWER_KIND, "project": project, "list": list_uid, "row": row,
            "outcome": result, "final": True, "reply_to_id": key,
            "body": (f"Proposal {row} of decision list {list_uid} is {result}. Read the list with: python3 "
                     f"vault/tools/tropo-project.py decisions {project} show --as <you>.")}
    sender = sender if governed_path.is_governed_uid_shape(str(sender)) else project
    return _emitter(root)("tropo.message.replied", "/tools/tropo-project", sender, "evergreen", data=data,
                          correlationid=key)


def _answer_once(root: Path, viewer: str, *, project: str, list_uid: str, row: str, result: str) -> tuple:
    """(what happened, the reply's id or None): looked for and written under the proposal's once-lock, the one its
    owner message's send takes, so two runs answer it once and an answer never overtakes a send in progress."""
    with _once(root, "proposal", list_uid, row):
        message = _sent_message(root, project, list_uid, row)
        if message is None:
            return "none sent", None
        earlier = _answer_of(root, message)
        if earlier is not None:
            return "already answered", earlier.get("id") or earlier.get("event_uid")
        event = _send_answer(root, viewer, message, project=project, list_uid=list_uid, row=row, result=result)
        return "answered", event.get("id") or event.get("event_uid")


def _close_message(root: Path, viewer: str, outcome: dict, *, project: str, list_uid: str, row: str,
                   result: str) -> None:
    """Answer the proposal's owner message and say what happened in `outcome`, truthfully: a failure is said with its
    kind only (never its text, which may carry paths), as a `message_error`, and the rows stay as written."""
    try:
        said, reply = _answer_once(root, viewer, project=project, list_uid=list_uid, row=row, result=result)
    except _OnceBusy as busy:
        outcome.update(message="not answered", reply=None,
                       message_error=f"another run of this proposal held its lock ({busy.held}) for "
                                     f"{ONCE_TIMEOUT_S:g} seconds")
        outcome["said"] += (f"; its owner message was NOT answered by this run: another run of the same proposal held "
                            f"its lock for {ONCE_TIMEOUT_S:g} seconds. Run the same command again: it changes no row "
                            "and answers the message if it is still open")
        return
    except Exception as exc:  # noqa: BLE001 - the rows ARE written; say so, never REFUSED
        outcome.update(message="not answered", reply=None,
                       message_error=f"the answer to the owner message could not be written to the event log "
                                     f"({type(exc).__name__})")
        outcome["said"] += (f"; its owner message was NOT answered ({type(exc).__name__}). Run the same command "
                            "again: it changes no row and answers the message")
        return
    outcome.update(message=said, reply=reply)
    outcome["said"] += {"answered": "; its owner message is answered as final",
                        "already answered": "; its owner message was already answered",
                        "none sent": "; no owner message was sent for it, so none is answered"}[said]


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# AC21: a decisions list's change events (Argus A226, ac21-decision-change-events.md, 8 December 2026).
#
# ONE POINTER-ONLY RECORD PER CHANGED ROW. Every write to a list of kind decisions, by `tropo-list.py` or by a
# project gesture, appends to each row it changes one record in `item_change_log`: list, row, change id, change time,
# status, the changed field NAMES and the asserted actor. Never the decision's words, its reason, its owner, a note or
# its evidence. The record is written in the SAME file replacement as the change, so a writer cut off between the
# write and the send leaves the change knowing what it owes, and a later change of the row appends its own record and
# never overwrites one still owed.
#
# EVERY CHANGE GOES TO THE SHARED LOG as one `tropo.list.row_changed` event carrying exactly the record's pointers.
# No audience check decides it: the release owner ruled restricted-reader privacy off this release's bar, and the
# destination check first built here was deleted at that word (8 December 2026).
#
# ONE SEND PER CHANGE. The writer takes the change's send lock (lib/list_rows change_lock) for its fresh id inside
# the list lock, before the file is replaced, and holds it, outside the list lock, through the index refresh and the
# send. A re-send (`tropo-list.py set <list> <row>` with no field) that finds the lock held leaves the change to the
# run sending it; one that takes it looks for the event first and emits only when none exists, under the original
# identity, time and attribution.
#
# THE ACTOR. A project gesture is emitted by the project tool (`/tools/tropo-project`, the governed identity of the
# caller when there is one, else the project), and the name given with --as is carried apart, as `actor`: asserted,
# not proof of identity. A tropo-list gesture is emitted as tropo-list emits any row change, by its --as agent.
# ═════════════════════════════════════════════════════════════════════════════════════════════════

__all__ += ["ROW_CHANGED", "LOG_FIELD", "change_record", "send_held",
            "resend_row", "change_history"]

ROW_CHANGED = "tropo.list.row_changed"
LOG_FIELD = "item_change_log"
#: What a decisions-list change event carries, and nothing else.
EVENT_KEYS = ("list", "row", "change_id", "changed_at", "status", "fields", "actor")
#: The one tool-written field that is part of what a change IS (as in tropo-list).
_TOOL_WRITTEN_BUT_CHANGES = frozenset({"item_close_reason"})


def changed_names(before: dict, after: dict) -> list:
    """The names of the fields a change altered, tool stamps excluded (a close reason counts, as in tropo-list)."""
    stamps = set(list_rows.TOOL_WRITTEN_ROW_FIELDS) - _TOOL_WRITTEN_BUT_CHANGES
    keys = (set(before) | set(after)) - stamps
    return sorted(key for key in keys if before.get(key) != after.get(key))


def _change_id(list_uid: str, row_id: str, changed_at: str, names) -> str:
    import hashlib
    payload = _json.dumps([str(list_uid), str(row_id), str(changed_at), list(names)], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def change_record(list_uid: str, row_id: str, *, changed_at: str, status, names, actor: str, tool: str,
                  change_id: str | None = None, sender: str | None = None) -> dict:
    """One change's record, as it is kept on the row: the event's pointers, and who emits it."""
    record = {"list": str(list_uid), "row": str(row_id),
              "change_id": change_id or _change_id(list_uid, row_id, changed_at, names),
              "changed_at": str(changed_at), "status": status, "fields": list(names),
              "actor": None if actor in (None, "") else str(actor),
              "tool": tool}
    if sender:
        record["sender"] = str(sender)
    return record


def log_change(before: dict, after: dict, list_uid: str, *, changed_at: str, actor: str, tool: str,
               sender: str | None = None) -> dict:
    """Append this change's record to `after`, keeping every record `before` holds; returns the record."""
    record = change_record(list_uid, str(after.get("item_id")), changed_at=changed_at, status=after.get("item_status"),
                           names=changed_names(before, after), actor=actor, tool=tool, sender=sender)
    after[LOG_FIELD] = [*(before.get(LOG_FIELD) or []), record]
    return record


def hold_fresh(root: Path, stack: ExitStack, records) -> None:
    """Take the send lock of each new change, without waiting: its id is new, so no other run can hold it. Called inside
    the list lock, before the file is replaced; held by `stack` until the send is done."""
    for record in records:
        stack.enter_context(list_rows.change_lock(root, record["change_id"], 0.0))


def _event_data(record: dict) -> dict:
    return {key: record.get(key) for key in EVENT_KEYS}


def sender_for(root: Path, actor, project_uid: str) -> str:
    """The governed identity a tool emits a change as: the actor's, as tropo-project resolves it, else `project_uid`
    (for a list in no project, the caller passes the list's own uid)."""
    try:
        viewer = _tool("tropo-project").actor_identity(Path(root), str(actor), None)[0] if actor else None
    except Exception:  # noqa: BLE001 - an actor with no governed identity is carried as a name only
        viewer = None
    return _sender(viewer, project_uid)


def _emit_change(root: Path, record: dict) -> str:
    """Emit one change's event through the strict writer, as the tool that made it (`/tools/<tool>`) with the governed
    sender its record names; the asserted name rides in data.actor. Its id, or an exception."""
    tool = record.get("tool") if record.get("tool") in ("tropo-project", "tropo-list") else "tropo-list"
    event = _emitter(root)(ROW_CHANGED, f"/tools/{tool}", record.get("sender"), "evergreen", data=_event_data(record))
    return str(event.get("id") or event.get("event_uid"))


def find_change(root: Path, change_id: str):
    """The id of the earliest event on this Studio's log carrying this change id, or None."""
    found = None
    for event in _bus(root, str(change_id)):
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if event.get("type") == ROW_CHANGED and data.get("change_id") == change_id:
            key = (str(event.get("time") or ""), str(event.get("id") or event.get("event_uid")))
            found = key if found is None or key < found else found
    return found[1] if found else None


def send_held(root: Path, records) -> tuple:
    """({change id: event id}, {change id: failure kind}) for this gesture's own new changes, whose send locks it has
    held since before its write: no other run can have sent them, so none is looked for."""
    sent, failed = {}, {}
    for record in records:
        try:
            sent[record["change_id"]] = _emit_change(root, record)
        except Exception as exc:  # noqa: BLE001 - the row IS written; the failure is said, never REFUSED
            failed[record["change_id"]] = type(exc).__name__
    return sent, failed


def resend_row(root: Path, list_uid: str, row: dict, actor) -> list:
    """Finish every change of this row that the bus still owes: [(change id, outcome, detail)], outcome one of
    `recorded` (an event exists), `in flight` (another run holds its send lock), `re-sent`, `not yours` (only the actor
    the record names re-sends it, as on a working list), or `failed`. Writes no row."""
    results = []
    for record in row.get(LOG_FIELD) or []:
        if not isinstance(record, dict):
            continue
        change = str(record.get("change_id"))
        try:
            with list_rows.change_lock(root, change, 0.0):
                existing = find_change(root, change)
                if existing:
                    results.append((change, "recorded", existing))
                    continue
                if record.get("actor") is not None and str(actor or "") != str(record.get("actor")):
                    results.append((change, "not yours", record.get("actor")))
                    continue
                if not actor and record.get("actor") is None:
                    results.append((change, "failed", "no actor"))
                    continue
                # A change written with no actor (a plain set with no --as and no TROPO_AGENT) is sent, as a working
                # list's is, by whoever re-sends it, under that asserted name; its id and time stay the original.
                try:
                    results.append((change, "re-sent", _emit_change(root, {**record, "actor": record.get("actor")
                                                                             or str(actor)})))
                except Exception as exc:  # noqa: BLE001
                    results.append((change, "failed", type(exc).__name__))
        except list_rows.ChangeLockBusy:
            results.append((change, "in flight", None))
    return results


def change_history(root: Path, viewer, list_uid: str, *, project_uid: str | None = None) -> list:
    """Every change record of the list, oldest first, through the one gate (`readable_rows`): a caller who may not read
    the list gets DecisionListError; a row withheld from this caller shows none. Each record carries the event that
    holds it (`event`), or None while the bus still owes it."""
    _header, rows = readable_rows(root, viewer, list_uid, project_uid=project_uid)
    history = []
    for row in rows:
        for record in row.get(LOG_FIELD) or []:
            if isinstance(record, dict):
                entry = {key: record.get(key) for key in EVENT_KEYS}
                entry["event"] = find_change(root, str(record.get("change_id")))
                history.append(entry)
    return sorted(history, key=lambda entry: str(entry.get("changed_at")))


def said_events(outcome: dict, list_uid: str, records, sent: dict, failed: dict) -> None:
    """Put the gesture's change events in its outcome, truthfully: the events sent and, for a send that failed,
    `event_error` with the command that finishes it (the rows ARE written)."""
    outcome["change_events"] = sorted(sent.values())
    if failed:
        rows = sorted({record["row"] for record in records if record["change_id"] in failed})
        actor = next(record["actor"] for record in records if record["change_id"] in failed)
        commands = "; ".join(f"python3 vault/tools/tropo-list.py set {list_uid} {row} --as {shlex_quote(actor)}"
                             for row in rows)
        outcome["event_error"] = (f"the change event of row(s) {', '.join(rows)} could not be written to the event log "
                                  f"({', '.join(sorted(set(failed.values())))})")
        outcome["event_said"] = (f"its change event was NOT sent. Send it with: {commands} (it changes no row and "
                                 "sends only what is missing)")


def finish_said(outcome: dict) -> dict:
    """The outcome's words with an unsent change event said last, after whatever the message step said."""
    extra = outcome.pop("event_said", None)
    if extra:
        said = outcome.get("said")
        outcome["said"] = f"{said}; {extra}" if said else f"the change IS written; {extra}"
    return outcome


def shlex_quote(value: str) -> str:
    import shlex
    return shlex.quote(str(value))
