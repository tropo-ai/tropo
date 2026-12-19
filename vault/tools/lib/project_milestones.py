"""Mark a milestone of a governed project file, and verify one (locked dev-spec f015d8ac0dc6).

A milestone is an exact copy of one project file's bytes beside it, named `<stem> — <label><ext>`, governed at once by
the import pair writer with its own uid, `derived_from` the working file, `version_role: milestone`, its label, its
`content_sha256` and the working file's audience. Every refusal comes before any write. The caller holds the index
write lock.

THE JOURNAL (Contract 2). Before any byte of the copy is written, the operation is appended to the project's
`.tropo-studio/milestone-journal.jsonl` by the move journal's writer (`lib.pair_move.append`): its id, the source uid,
the source digest, the label, the target path and the reserved uid. Once the pair and both index rows are written, a
line `{"id": ..., "done": true}` closes it. The copy is staged as `.<target name>.<reserved uid>.<pid>.<count>.tmp`
beside the target (`import_pair._stage` of `<target name>.<reserved uid>`), so the journal line alone names every staging
file of its operation; that staging file stays, a hard link to the final file, until the line is closed.

The same command finds its open operation and finishes it (AC10 as amended at 7891de9d2). It finds it by the source's uid
and the label, never by where the working file stands now, and finishes it at the operation's own journaled target
(f0159a1ef4a2): a working file renamed or moved between a crash and the retry changes the name a NEW mark would get,
not the copy this one journaled. A journaled target outside the project that holds the journal is never written; the mark
refuses and `--abandon` closes the line. When the final name is free,
a staging file of THIS operation (the reserved uid is in its name, so another operation's never qualifies) whose digest
is the journaled one IS the marked bytes: it takes the final name, and the working file is neither read nor written.
When no such staging file exists (missing, or its bytes differ), the copy restarts from the working file only if that
still holds the journaled digest; otherwise the mark refuses, naming what changed and the `--abandon` command that gives
it up. A file at the final name is completed only on evidence that this operation installed it: a regular file that is
the same file as a surviving staging file of this operation and holds the journaled bytes (digest and path alone cannot
tell an unrelated byte-identical copy). Anything else at that name is refused, naming it, with nothing written. A
refusal before the final name is taken takes this run's own journal line back, so the refused mark leaves the tree as
it was. While a line is open, every step that files or adopts a new file leaves its target and staging files alone
(`open_targets`, which they ask through lib/held_paths). `abandon` (`milestone ... --abandon`) closes an open line as
abandoned and removes its staging files, touching nothing else.

Every file found at one of the milestone's names, at the pre-check, at the exclusive create or on a retry, gets one
sentence, `a file already exists at <path>; nothing marked`: the path is the actor's own composition, and nothing is
said of what is there, so a record the actor may not see is refused exactly as an ungoverned file is.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import unicodedata
import uuid

from lib import governed_path, import_pair, pair_move
from lib.pair_move import memberships
from lib.project_inbox import _tool
from lib.pruning_contract import parse_markdown_bytes
from lib.work_graph import require_editable_work_source

UNAVAILABLE = "file is unavailable to this actor"
NOT_A_PROJECT_FILE = "not a governed project file with an original"
MAX_LABEL = 80
MOUNT_REGISTRY = ".tropo-studio/folder-mounts.json"
JOURNAL_NAME = "milestone-journal.jsonl"
#: Why an open operation's target is held from every filing step (lib/held_paths), as their receipts say.
HOLD = "an interrupted milestone is waiting for its retry"


def clean_label(label):
    text = (label or "").strip()
    if not 1 <= len(text) <= MAX_LABEL:
        raise ValueError(f"a milestone label is 1 to {MAX_LABEL} characters")
    if "/" in text or "\\" in text or os.sep in text or (os.altsep and os.altsep in text):
        raise ValueError("a milestone label holds no path separator")
    if any(unicodedata.category(char) == "Cc" for char in text):
        raise ValueError("a milestone label holds no control character")
    return text


def _front(path):
    return parse_markdown_bytes(path.read_bytes()).frontmatter if path.is_file() else {}


def _visible(root, uids, actor):
    from lib.viewer_projection import SourceGraphSource, Viewer, ViewerProjection
    try:
        projection = ViewerProjection.from_repo_root(root, graph=SourceGraphSource(root))
        result = projection.filter_visible_uids(list(uids), Viewer(actor))
    except Exception as exc:
        raise ValueError(UNAVAILABLE) from exc
    if not result.ok or set(result.value) != set(uids):
        raise ValueError(UNAVAILABLE)


def _in_mount(root, source):
    registry = root / MOUNT_REGISTRY
    if not registry.exists():
        return False
    try:
        mounts = json.loads(registry.read_text(encoding="utf-8"))["mounts"]
        homes = [Path(row["path"]).resolve() for row in mounts.values()]
    except Exception as exc:
        raise ValueError("the folder-mount registry is unreadable; nothing marked") from exc
    return any(source == home or home in source.parents for home in homes)


def _pair(root, uid, record, need_source=True):
    """The (source, companion, companion metadata) of a governed local pair, or NOT_A_PROJECT_FILE. `need_source=False`
    lets a source that is simply not there pass (never one that is not a regular file): the file a person renamed or
    moved before an activation has told the Studio, which a retry of an interrupted mark or its abandon must still reach
    (f0159a1ef4a2)."""
    origin, pointer = record.get("original_path"), record.get("source_sidecar")
    if (record.get("type") != "external-artifact" or not isinstance(origin, str) or not isinstance(pointer, str)
            or not origin.startswith("projects/")):
        raise ValueError(NOT_A_PROJECT_FILE)
    source = root / origin
    companion = source.parent / ".tropo-studio" / (source.name + ".tropo.md")
    unusable = not source.is_file() and (need_source or os.path.lexists(source))
    if (root / pointer != companion or source.resolve() != source or not source.is_relative_to(root)
            or unusable or companion.resolve() != companion or not companion.is_file()):
        raise ValueError(NOT_A_PROJECT_FILE)
    front = _front(companion)
    if str(front.get("uid")) != uid or front.get("original_path") != origin:
        raise ValueError(NOT_A_PROJECT_FILE)
    return source, companion, front


def _project_of(root, origin, parents, index):
    """The one governed project (not a plain folder mirror) that holds `origin` and that the file is a direct member
    of. A project is under projects/ and either carries no `mirror_of` or is the home itself, projects/<slug>:
    adopting a legacy folder leaves `mirror_of` on the project's own record (f01540e5f66e, A222's ruling). Inbox
    and inner folder mirrors sit deeper, so they stay excluded."""
    found = []
    for uid in parents:
        row = index.get(uid) or {}
        home = row.get("original_path")
        if (row.get("type") == "project" and isinstance(home, str) and home.startswith("projects/")
                and (not row.get("mirror_of") or Path(home).parent == Path("projects"))
                and Path(home) in Path(origin).parents):
            found.append(uid)
    if len(found) != 1:
        raise ValueError(NOT_A_PROJECT_FILE)
    return found[0]


def _read_stable(source):
    def signature(stat):
        return stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size

    before = source.stat()
    data = source.read_bytes()
    if signature(source.stat()) != signature(before):
        raise ValueError("the working file changed while it was read; nothing marked")
    return data


class _Damaged(Exception):
    """The milestone journal cannot be read as operations; the text is the reason, in a few words."""


def _journal_operations(journal):
    """The journal's open operations by id, read by the move journal's reader (`pair_move.open_operations`, which skips
    a torn last line); `_Damaged` when a line cannot be read as an operation."""
    try:
        operations = pair_move.open_operations(journal)
    except OSError as exc:
        raise _Damaged(exc.strerror or type(exc).__name__) from exc
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise _Damaged("a damaged line") from exc
    if not all(isinstance(op.get("target"), str) and isinstance(op.get("uid"), str) for op in operations.values()):
        raise _Damaged("an open line that names no target")
    return operations


def _studio_path(path, studio):
    try:
        return Path(path).relative_to(studio).as_posix()
    except ValueError:
        return Path(path).resolve().relative_to(Path(studio).resolve()).as_posix()


def open_targets(project_home, studio, actor=None):
    """{studio-relative path: reason} for each open operation of the project's milestone journal (the reason is `HOLD`
    with the two ways out, `_hold_reason`): its target and every staging file its line names. A closed line or no journal holds nothing. The one reader of the journal that the
    filing steps ask, through `lib/held_paths`; a journal it cannot read raises `held_paths.Unreadable`."""
    journal = Path(project_home) / ".tropo-studio" / JOURNAL_NAME
    if not os.path.lexists(journal):
        return {}
    try:
        operations = _journal_operations(journal)
    except _Damaged as exc:
        from lib.held_paths import Unreadable
        project, path = _studio_path(project_home, studio), _studio_path(journal, studio)
        raise Unreadable(f"{project}: milestone journal unreadable ({exc}) at {path}; nothing in this project was "
                         f"filed this time. To file anyway, move it aside ({shlex.join(['mv', path, path + '.damaged'])}); "
                         "a half-made milestone copy will then be filed as an ordinary file.") from exc
    held = {}
    for operation in operations.values():
        reason = _hold_reason(operation, actor, studio)
        held[operation["target"]] = reason
        for path in _staged(Path(studio) / operation["target"], operation["uid"]):
            held[_studio_path(path, studio)] = reason
    return held


def open_notices(project_home, studio, actor=None):
    """{studio-relative path: reason} for the TARGET of each open operation, one per operation and never its staging
    files: what an activation's receipt names even when nothing is on disk at the target yet (a kill that left only the
    hidden staging file; the amended AC10 evidence: the receipt names the hold). The same journal reader as
    `open_targets`, which raises `held_paths.Unreadable` for a damaged journal and is asked first by every caller; this
    one returns nothing for it."""
    journal = Path(project_home) / ".tropo-studio" / JOURNAL_NAME
    if not os.path.lexists(journal):
        return {}
    try:
        operations = _journal_operations(journal)
    except _Damaged:
        return {}
    return {operation["target"]: _hold_reason(operation, actor, studio) for operation in operations.values()}


def _open_operation(journal, uid, label, root):
    """This source's open operation for `label`: the first line journaled for `uid` and `label` with no line closing it.
    It is found by whose copy it is and what the copy is called, NEVER by where the working file stands now: a person may
    rename the working file or move it into a subfolder between a crash and the retry, and an activation then moves its
    record while the uid stays (f0159a1ef4a2). The operation's own journaled target says where its copy goes. A journal
    that cannot be read refuses, naming it, the reason and the cure."""
    try:
        operations = _journal_operations(journal)
    except _Damaged as exc:
        path = journal.relative_to(root).as_posix()
        raise ValueError(f"the milestone journal is unreadable ({exc}) at {path}; nothing marked. To mark anyway, move "
                         f"it aside ({shlex.join(['mv', path, path + '.damaged'])}) and run the same command again") from exc
    for operation in operations.values():
        if (operation.get("source_uid"), operation.get("label")) == (uid, label):
            return operation
    return None


def _journaled_target(root, journal, operation):
    """(the path, its studio-relative name) where this operation journaled its copy, or None when that name leaves the
    project that holds the journal. The line is trusted for the copy's place only inside its own project: a retry writes
    there, and an abandon removes staging files beside it."""
    home = journal.parent.parent
    relative = operation["target"]
    if os.path.isabs(relative) or ".." in Path(relative).parts or ".tropo-studio" in Path(relative).parts:
        return None
    target = root / relative
    if target == home or not target.is_relative_to(home) or target.parent.resolve() != target.parent:
        return None
    return target, relative


def _withdraw(journal, created, operation):
    """Take this run's own line back out of the journal, where under the index write lock it is the last line: the
    journal is as it was before the mark."""
    line = (json.dumps(operation) + "\n").encode()
    now = journal.read_bytes()
    if created and now == line:
        journal.unlink()
    elif now.endswith(line):
        os.truncate(journal, len(now) - len(line))


def _named(folder, prefix):
    """The files `import_pair._stage` staged in `folder` under `prefix`: `<prefix><pid>.<count>.tmp`."""
    pattern = re.compile(re.escape(prefix) + r"\d+\.\d+\.tmp")
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return []
    return [folder / name for name in sorted(names) if pattern.fullmatch(name)]


def _staged(target, uid):
    """Every staging file of the operation that reserved `uid`, by the name only its journal line gives."""
    return _named(target.parent, f".{target.name}.{uid}.")


def _installed_by(target, staged, digest):
    """True only when the file at `target` is the one this operation linked there: a regular file, never a link, that is
    the same file as a surviving staging file of this operation and holds the journaled bytes."""
    placed = os.lstat(target)
    if not stat.S_ISREG(placed.st_mode):
        return False
    if not any(os.path.samestat(placed, os.lstat(path)) for path in staged):
        return False
    return hashlib.sha256(target.read_bytes()).hexdigest() == digest


def _holds(path, digest):
    """True only for a regular file, never a link, that holds the bytes of `digest`."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode) and hashlib.sha256(path.read_bytes()).hexdigest() == digest
    except FileNotFoundError:
        return False


def _milestone_command(uid, label, slug=None, abandon=False):
    """The `milestone` command line for this source and label, as a refusal or a receipt prints it: with `--as <slug>` when
    the actor is known, and `--abandon` to give an interrupted mark up."""
    argv = ["python3", "vault/tools/tropo-project.py", *(["--as", slug] if slug else []), "milestone", uid, "--name", label]
    return shlex.join(argv + (["--abandon"] if abandon else []))


def _abandon_command(slug, uid, label):
    return _milestone_command(uid, label, slug, abandon=True)


def _may_see(studio, actor, uid):
    """True only when `actor` may see the record `uid`, by the visibility decision an activation applies to every uid it
    prints (`pair_move.visible`). An actor the step cannot name, or a decision that cannot be read, may not."""
    if not actor:
        return False
    try:
        return uid in pair_move.visible(Path(studio), actor, [{"uid": uid}])
    except Exception:
        return False


def _hold_reason(operation, actor=None, studio=None):
    """Why an open operation's target is held, as every receipt prints it, and, for an actor who may see the working
    file, the two ways out (f0159a1ef4a2): the same `milestone` command finishes it, and `--abandon` gives it up, with
    `--as <actor>`. The command names the working file's uid, so it is shown only to an actor the visibility decision
    lets see that file; anyone else, and a step that cannot name its actor, gets the plain reason, which names no uid.
    What the journal merely says is never printed as a command unless a mark could have written it (a uid's shape, a
    label `clean_label` leaves as it is); a line that fails that holds with the plain reason."""
    uid, label = operation.get("source_uid"), operation.get("label")
    if not (isinstance(uid, str) and isinstance(label, str) and re.fullmatch(r"[0-9a-f]{8}|[0-9a-f]{12}", uid)):
        return HOLD
    if not _may_see(studio, actor, uid):
        return HOLD
    try:
        if clean_label(label) != label:
            return HOLD
    except ValueError:
        return HOLD
    return f"{HOLD} (to finish it run: {_milestone_command(uid, label, actor)}; to give it up add --abandon)"


def _copy(target, data, operation, *, withdraw, taken):
    """Stage `data` under this operation's staging name, compare it with the journaled digest, and take the final name by
    an exclusive create. A failure before the final name is taken removes the staging file and calls `withdraw`."""
    try:
        staged = import_pair._stage(target.with_name(f"{target.name}.{operation['uid']}"), data)
    except BaseException:
        withdraw()
        raise
    try:
        if hashlib.sha256(staged.read_bytes()).hexdigest() != operation["source_sha256"]:
            raise ValueError("the staged copy does not match the working file's bytes; nothing marked")
        # A hard link takes the final name exclusively: it never replaces a file that appeared meanwhile.
        os.link(staged, target)
    except BaseException as exc:
        # A signal can arrive after link(2) placed the copy but before Python
        # leaves the try block. Placement already happened in that case: keep
        # the staging link as ownership evidence and leave the journal open.
        # Withdrawing here would orphan an exact copy and make retry mint again.
        try:
            placed = os.lstat(target)
        except FileNotFoundError:
            installed = False
        else:
            installed = stat.S_ISREG(placed.st_mode) and os.path.samestat(placed, os.lstat(staged))
        if installed:
            raise
        import_pair._discard([staged])
        withdraw()
        if isinstance(exc, FileExistsError):
            raise taken(target) from exc
        raise


def _prepare(root, uid, label, actor, slug, index, require_writable, need_source=True):
    """Every check a mark makes before its journal, and the names it would write: (label, source, companion, front,
    record, project, folder_uid, scope, target, target_companion, relative, journal). Refuses before any write. The
    names are those a NEW mark would write, from where the working file stands; an open operation keeps its own."""
    label = clean_label(label)
    record = index.get(uid)
    if not record:
        raise ValueError(UNAVAILABLE)
    _visible(root, [uid], actor)
    source, companion, front = _pair(root, uid, record, need_source)
    if (any(meta.get(key) for meta in (record, front) for key in ("mount_uid", "source_mount_uid"))
            or _in_mount(root, source)):
        raise ValueError("the file is inside a mount; nothing marked")
    parents = memberships(record)
    if memberships(front) != parents:
        raise ValueError(NOT_A_PROJECT_FILE)
    project = _project_of(root, record["original_path"], parents, index)
    _visible(root, [uid, project], actor)
    require_editable_work_source(index[project], governed_path.resolve_governed_path(project, root), root)
    require_writable(root, record, actor, slug, index, sidecar=companion, home=index[project])
    folder_uid = str(_front(source.parent / ".tropo-studio" / import_pair.MARKER_NAME).get("uid") or "")
    if not folder_uid or set(parents) != {folder_uid, project}:
        raise ValueError("the working file carries memberships a milestone cannot copy; nothing marked")
    scope = record.get("extraction_scope")
    if not isinstance(scope, str) or not scope:
        raise ValueError("the working file declares no audience; nothing marked")
    target = source.with_name(f"{source.stem} — {label}{source.suffix}")
    target_companion = companion.with_name(target.name + ".tropo.md")
    relative = target.relative_to(root).as_posix()
    journal = root / str(index[project].get("original_path")) / ".tropo-studio" / JOURNAL_NAME
    return (label, source, companion, front, record, project, folder_uid, scope, target, target_companion, relative,
            journal)


def abandon(root, uid, label, actor, slug, index, *, require_writable):
    """Give up the open operation of this name (`milestone ... --abandon`): close its line as abandoned and remove its
    staging files. Nothing else is touched: not the working file, not any file at the milestone's names. The checks
    are a mark's; with no open line it refuses and writes nothing. Return the receipt."""
    root = Path(root)
    label, _source, _c, _f, _r, _p, _fo, _s, _target, _tc, _relative, journal = _prepare(
        root, uid, label, actor, slug, index, require_writable, need_source=False)
    operation = _open_operation(journal, uid, label, root)
    if operation is None:
        raise ValueError("no interrupted mark of this name is open; nothing abandoned")
    pair_move.append(journal, {"id": operation["id"], "done": True, "abandoned": True})
    place = _journaled_target(root, journal, operation)
    if place is not None:  # the operation's own staging files, wherever the working file stands now; none outside its project
        import_pair._discard(_staged(place[0], operation["uid"]))
    return dict(abandoned=operation["target"], uid=operation["uid"], label=label, persistence="uncommitted")


def mark(root, uid, label, actor, slug, index, *, require_writable, freshen):
    """Mark `uid` as a milestone named `label`, or finish the open journaled operation of that name; return the receipt.
    Every refusal comes before any write."""
    root = Path(root)
    (label, source, companion, front, record, project, folder_uid, scope, target, target_companion, relative,
     journal) = _prepare(root, uid, label, actor, slug, index, require_writable, need_source=False)
    if front.get('version_role') == 'version':
        raise ValueError('an earlier version is frozen; mark the working file instead')

    def taken(path):
        # One sentence for every file at one of the milestone's names: the path is the actor's own composition (a file
        # they may see, and the label they typed), and nothing about what is there is said.
        return ValueError(f"a file already exists at {path.relative_to(root).as_posix()}; nothing marked")

    operation = _open_operation(journal, uid, label, root)
    resumed = operation is not None
    if not resumed and not source.is_file():
        raise ValueError(NOT_A_PROJECT_FILE)  # a new mark needs the working file where its record says it is
    if resumed:
        # The operation's OWN place, not where the working file stands now (f0159a1ef4a2): its journaled target, the
        # companion beside it, and the folder that target sits in, which is the copy's membership. The working file may
        # have been renamed or moved since the crash; the journaled copy stays where it was journaled.
        place = _journaled_target(root, journal, operation)
        if place is None:
            raise ValueError("the interrupted mark's journaled target is outside this project; nothing marked. To give up "
                             "this mark, run: " + _abandon_command(slug, uid, label))
        target, relative = place
        target_companion = target.parent / ".tropo-studio" / (target.name + ".tropo.md")
        folder_uid = str(_front(target.parent / ".tropo-studio" / import_pair.MARKER_NAME).get("uid") or "")
        if not folder_uid:
            raise ValueError(f"the folder of the interrupted mark ({Path(relative).parent.as_posix()}) is gone or holds no "
                             "folder record; nothing marked. To give up this mark, run: " + _abandon_command(slug, uid, label))
    if not resumed:
        for path in (target, target_companion):
            if os.path.lexists(path):
                raise taken(path)
        data = _read_stable(source)
        walker = _tool("tropo-import-walker")
        walker._mint_mod_iw.set_studio_root(root)
        new_uid = walker.generate_uid()
        if os.path.lexists(import_pair.entry_path(root, new_uid)):
            raise ValueError("the minted uid already has a record; nothing marked")
        operation = dict(id=uuid.uuid4().hex, source_uid=uid, source_sha256=hashlib.sha256(data).hexdigest(),
                         label=label, target=relative, uid=new_uid)
        created = not os.path.lexists(journal)
        pair_move.append(journal, operation)  # journaled before any byte of the copy is written
        _copy(target, data, operation, withdraw=lambda: _withdraw(journal, created, operation), taken=taken)
    else:
        staged = _staged(target, operation["uid"])
        placed = os.path.lexists(target)
        if placed and not _installed_by(target, staged, operation["source_sha256"]):
            raise taken(target)
        if os.path.lexists(target_companion) and (str(_front(target_companion).get("uid")) != operation["uid"]
                                                  or _front(target_companion).get("original_path") != relative):
            raise taken(target_companion)
        if not placed:
            marked = [path for path in staged if _holds(path, operation["source_sha256"])]
            if marked:
                # This operation's staged bytes are the marked bytes: they take the final name, exclusively, and the
                # working file is not read, so an edit made since the crash is the person's and stays theirs.
                try:
                    os.link(marked[0], target)
                except FileExistsError:
                    raise taken(target)
            else:
                if not source.is_file():
                    raise ValueError(
                        "the working file is not where its record says it is (it was renamed or moved), and this mark's "
                        "staged copy is missing or does not match it; nothing marked. Once an activation has found the "
                        "file the same command finishes this mark. To give up this mark, run: "
                        + _abandon_command(slug, uid, label))
                data = _read_stable(source)
                if hashlib.sha256(data).hexdigest() != operation["source_sha256"]:
                    raise ValueError(
                        "the working file no longer matches the journaled digest, and this mark's staged copy is "
                        "missing or does not match it; nothing marked. To give up this mark, run: "
                        + _abandon_command(slug, uid, label))
                import_pair._discard(staged)  # missing or mismatched: the copy restarts from the unchanged working file
                _copy(target, data, operation, withdraw=lambda: None, taken=taken)
        walker = _tool("tropo-import-walker")
        walker._mint_mod_iw.set_studio_root(root)
    new_uid, digest = operation["uid"], operation["source_sha256"]

    preserve_pair(root, target, operation, front, project, folder_uid, scope, slug, walker, freshen,
                  role="milestone", label=label)
    pair_move.append(journal, {"id": operation["id"], "done": True})
    entry = import_pair.entry_path(root, new_uid, title=import_pair.source_slug_title(target.name))
    litter = (_named(target_companion.parent, f".{target_companion.name}.") + _named(entry.parent, f".{entry.name}.")
              if resumed else [])
    import_pair._discard(_staged(target, new_uid) + litter)
    return dict(milestone=relative, uid=new_uid, content_sha256=digest, derived_from=uid, label=label,
                persistence="uncommitted")


def preserve_pair(root, target, operation, front, project, folder_uid, scope, slug, walker, freshen,
                  *, role, label=None):
    """Govern an exact journal-owned copy, shared by milestones and earlier versions."""
    new_uid, digest, uid = operation['uid'], operation['source_sha256'], operation['source_uid']
    relative = target.relative_to(root).as_posix()
    target_companion = target.parent / '.tropo-studio' / (target.name + '.tropo.md')
    helpers = walker._pair_render_helpers()
    facts = target.stat()
    source_hash, hash_function = walker.compute_hash(target)
    styles, _skipped = walker._extract_import_styles(target)
    today = walker.now_date()
    # Contract 3: the audience fields the source's own sidecar DECLARES are copied to the milestone's sidecar as written,
    # beside the vault record's (the record is what the readers read; a sidecar declares nothing unless a person did).
    declared = {key: value for key, value in front.items()
                if key == "extraction_scope" or "segment" in key or "access" in key}
    meta = import_pair.pair_metadata(
        uid=new_uid, title=target.name, owner=front.get("owner"), description=str(front.get("description") or ""),
        scope=scope, source_hash=source_hash, hash_function=hash_function, parent=folder_uid, work_project=project,
        # The indexer makes an edge of a relation, never of the top-level field.
        relations=[{"rel": "derived_from", "to": uid}], declared_audience=declared or None,
        content_sha256=digest, derived_from=uid, version_role=role, milestone_label=label,
        source_filename=target.name, source_size_bytes=facts.st_size,
        source_mtime=datetime.fromtimestamp(facts.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        sidecar_source_path=f"../{target.name}", source_path=relative, original_path=relative,
        sidecar_ref=target_companion.relative_to(root).as_posix(), governance="tier-1-sidecar",
        original_styles=styles, status="active", created=today, created_by=slug, modified=today, modified_by=slug,
        schema_version=2)
    import_pair.write_pair(root, target_companion, meta, helpers)
    freshen(root, new_uid)
    if (_front(import_pair.entry_path(root, folder_uid)).get("mirror_of") == folder_uid
            and import_pair.rebuild_members(root, folder_uid, walker._build_mirror_members_section(root, folder_uid),
                                            modified=today, modified_by=slug, helpers=helpers)):
        freshen(root, folder_uid)


def verify(root, uid, actor, index):
    """`intact <digest>` or `changed since marked <marked> -> <now>`: a report, never a gate."""
    root = Path(root)
    record = index.get(uid)
    if not record:
        raise ValueError(UNAVAILABLE)
    _visible(root, [uid], actor)
    if record.get("version_role") != "milestone":
        raise ValueError("not a milestone")
    if not os.path.lexists(root / str(record.get("original_path") or "")):
        raise ValueError(f"the milestone's file is missing: {record.get('original_path')}")
    source, _companion, front = _pair(root, uid, record)
    if front.get("version_role") != "milestone" or not front.get("content_sha256"):
        raise ValueError("the milestone's companion carries no marked digest")
    marked = str(front["content_sha256"])
    now = hashlib.sha256(source.read_bytes()).hexdigest()
    return f"intact {now}" if now == marked else f"changed since marked {marked} -> {now}"
