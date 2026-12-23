"""File idle inbox drops when the activating agent has a governed project home.

`file_project` files one project's home, keyed by project and actor; activation's `_file_drops` finds the home by
agent and calls it for the whole home, and `bring` (f0153d07e8cd) calls it for the files it brought.
"""
from __future__ import annotations

import importlib.util
from functools import partial
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

from lib import boot_identity, governed_path, index_surfaces
from lib.folder_ancestry import nearest_governed_folder_uid


class PartlyFiled(ValueError):
    """A pass that filed some files and failed others: the text is the failure, `receipt` what the pass filed and
    `failed` the (path, reason) of each file it could not file."""

    def __init__(self, message, receipt, failed=()):
        super().__init__(message)
        self.receipt = receipt
        self.failed = list(failed)


def _front(path: Path):
    import yaml
    block = governed_path.frontmatter_text(path)
    metadata = yaml.load(block, Loader=yaml.BaseLoader) if block else None
    return metadata if isinstance(metadata, dict) else {}


def _tool(name: str):
    path = Path(__file__).resolve().parents[1] / (name + ".py")
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _project_home(studio, agent):
    activation = boot_identity.find_activation_file(studio, agent)
    if activation is None:
        return None
    pointer = _front(activation)

    def record(uid, home):
        if isinstance(uid, str) and governed_path.is_governed_uid_shape(uid):
            path = governed_path.resolve_governed_path(uid, studio, home=home)
            if path:
                return _front(path)
        return {}

    identity = record(pointer.get("agent_uid"), "vault/agents")
    root_uid = pointer.get("agent_root_uid") or identity.get("agent_root_uid")
    root = record(root_uid, "vault/files")
    if root and root.get("type") != "project":
        raise ValueError(f"agent root {root_uid} is not a project")
    if identity and (identity.get("type") != "agent" or identity.get("agent") != agent
                     or identity.get("agent_root_uid", root_uid) != root_uid):
        raise ValueError("activation pointer and agent identity disagree")
    candidates = {root_uid}
    for metadata in (root, identity):
        parents = metadata.get("member_of") or []
        candidates.update([parents] if isinstance(parents, str) else parents)
    homes = []
    for uid in candidates:
        project = root if uid == root_uid else record(uid, "vault/files")
        path = Path(project.get("original_path") or "")
        if project.get("type") != "project" or path.parent != Path("projects"):
            continue
        marker = studio / path / ".tropo-studio/.tropo-folder.md"
        marker_data = _front(marker) if marker == marker.resolve() else {}
        if marker_data.get("uid") != uid or marker_data.get("type") != "project":
            raise ValueError(f"project {uid} has no matching folder marker at {path}")
        homes.append(studio / path)
    if len(homes) > 1:
        raise ValueError("the agent belongs to multiple governed project homes")
    return next(iter(homes), None)


def _check_folder(studio, project, folder):
    if folder == project:
        return  # The binding validates the project root before intake.
    metadata = folder / ".tropo-studio"
    marker = metadata / ".tropo-folder.md"
    if folder != folder.resolve() or metadata.is_symlink() or marker.is_symlink():
        raise ValueError(f"linked inbox folder or metadata at {folder}")
    if marker.exists():
        header = _front(marker)
        uid = header.get("uid")
        relative = str(folder.relative_to(studio))
        if (not isinstance(uid, str) or not governed_path.is_governed_uid_shape(uid)
                or header.get("original_path") != relative or header.get("type") != "project"):
            raise ValueError(f"folder marker does not identify {relative}")
        parent = nearest_governed_folder_uid(folder, boundary=project, read_frontmatter=_front)
        from lib.pair_move import memberships
        if not parent or parent not in memberships(header):
            raise ValueError(f"folder marker has the wrong parent at {relative}")
        mirror = governed_path.resolve_governed_path(uid, studio, home="vault/files")
        literal = studio / "vault/files" / f"{uid}.md"
        if literal.is_symlink() or (literal.exists() and not mirror):
            raise ValueError(f"folder mirror {uid} has a conflicting Vault path")
        if mirror:
            record = _front(mirror)
            if record.get("original_path") != relative or parent not in memberships(record):
                raise ValueError(f"folder mirror {uid} belongs to a different folder or parent")


def _shared_checkout(studio):
    if not any((p / ".git").exists() for p in (studio, *studio.parents)):
        return False
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    result = subprocess.run(["git", "remote"], cwd=studio, env=env, text=True,
                            capture_output=True, check=True, timeout=5)
    return bool(result.stdout.strip())


def identity(studio, project, walker, pairs, destination, content=None):
    """The move machinery's identity verdict for one file at `destination` in `project`, read-only: `pair_move.classify`'s
    rules for a file with no companion, applied to this file alone. `content` is where its bytes are now (the source,
    before a move). Returns (kind, matching records): "new", "live" (the bytes of a governed file that is in place),
    "orphan" (the bytes of one governed file that has left its place), "ambiguous" (of several), or "drifted" (a
    governed file of this name is missing from the project). Revision candidate/ambiguity verdicts come from
    pair_move.revision_match, the same classifier used by ordinary activation."""
    from lib import pair_move
    content = Path(content or destination)
    orphans = [p for p in pairs if not (studio / p["original_path"]).exists()]
    live = [p for p in pairs if (studio / p["original_path"]).is_file()]
    hashes = {}

    def matches(meta):
        if destination.suffix.lower() != Path(meta["original_path"]).suffix.lower():
            return False
        method = meta.get("hash_function")
        key = (method, meta.get("source_filename") if method == "stable-id" else None)
        if key not in hashes:
            hashes[key] = walker.compute_hash(content, filename=key[1], hash_function=method)
        value, used = hashes[key]
        return value == meta.get("source_hash") and used == meta.get("hash_function")
    hits = [meta for meta in orphans if matches(meta)]
    if hits:
        return ("orphan" if len(hits) == 1 else "ambiguous"), hits
    drifted = [meta for meta in orphans if pair_move.inside(studio / meta["original_path"], [project])
               and meta.get("source_filename") == destination.name]
    if drifted:
        return "drifted", drifted
    revision_kind, revision_choices = pair_move.revision_match(studio, project, walker, pairs, destination,
                                                             content=content)
    if revision_kind in {"revision-candidate", "revision-ambiguous"}:
        return revision_kind, revision_choices
    copies = [meta for meta in live if studio / meta["original_path"] != destination and matches(meta)]
    return ("live", copies) if copies else ("new", [])


def _authorized(studio, project, walker, actor_uid, actor_slug, only, excluded, minted=None, source_fields=None):
    """Check the authorized batch, then file it through the scoped shared classifier/writer."""
    from lib import pair_move
    from lib.held_paths import held_paths
    for operation in pair_move.open_operations(project / ".tropo-studio/move-journal.jsonl").values():
        protected = ([pair_move.parse_markdown_bytes(operation["record_before"].encode()).frontmatter["uid"]]
                     if operation.get("folder") else
                     [r["to"] for r in operation.get("relations", [])] if operation.get("copy") else [operation["uid"]])
        if set(protected) - pair_move.visible(studio, actor_uid, [{"uid": uid} for uid in protected]):
            raise ValueError("pending operation is outside your access; an actor with visibility and writable "
                             "access to both homes must act")
    held = held_paths(project, studio, actor_slug)
    pairs = pair_move.indexed_pairs(studio)
    allowed, receipt = [], []
    for path in sorted(only):
        relative = path.relative_to(studio).as_posix()
        if not pair_move.inside(path, [project]) or path.is_symlink() or not path.is_file():
            excluded[path] = "not a regular file in the project"
        elif relative in held:
            excluded[path] = f"held: {held[relative]}"
            receipt.append(f"Held {relative}: {held[relative]}")
        elif pair_move.sidecar(path).exists():
            allowed.append(path)  # filed before: intake refreshes it and repairs its index rows
        else:
            kind, _ = identity(studio, project, walker, pairs, path)
            if kind in {"new", "revision-candidate", "revision-ambiguous"}:
                allowed.append(path)
            else:
                excluded[path] = f"its identity is now {kind}, not new; it was not filed"
    if allowed:
        for path in allowed:
            _check_folder(studio, project, path.parent)
        allowed, filed_receipt = pair_move.apply(studio, project, walker,
            _tool('tropo-rebuild-index').freshen_many, actor=actor_slug, viewer=actor_uid,
            writable_homes=[project], only=set(allowed), excluded=excluded, minted=minted,
            source_fields=source_fields)
        receipt.extend(filed_receipt)
    return allowed, receipt


def file_drops(studio: Path, agent: str, run_uid: str, *, synced=False):
    receipt = _file_drops(studio, agent, run_uid, synced=synced)
    project = _project_home(studio, agent)
    if project is not None and not (_shared_checkout(studio) and not synced):
        try:
            uid = _front(project / ".tropo-studio/.tropo-folder.md")["uid"]
            board = _tool("81e168d6").render_local_board(studio, uid)
            if board["uncommitted"]:
                receipt = (receipt or "") + "\n  Project board (uncommitted): " + ", ".join(board["uncommitted"])
        except Exception as exc:
            print(f"[WARN] project board: {exc}", file=sys.stderr)
    return receipt


def _file_drops(studio: Path, agent: str, run_uid: str, *, synced=False):
    """Return the scoped intake receipt, or None for an agent without a project inbox."""
    project = _project_home(studio, agent)
    if project is None:
        return None
    inbox = project / "01-inbox"
    if _shared_checkout(studio) and not synced:
        return f"{inbox.relative_to(studio)} deferred until boot sync confirms this checkout is current"
    # The agent's slug is also its visibility principal here: pair_move.visible resolves a slug to the agent_uid its
    # activation pointer carries, exactly as activation intake always has.
    from lib.project_check import Tally
    checks = Tally(pass_closes=True)  # the pass closes it as before; kept here to read what it filed (f015a2ba031c)
    try:
        receipt = file_project(studio, project, agent, agent, run_uid, checks=checks)
    except PartlyFiled as exc:  # what did file is read too, and the failure is raised as before
        exc.receipt = read_after_filing(studio, checks, agent, exc.receipt)
        raise
    # `file_project`'s own lock was the outermost here and is released: read the text of what it filed (slice 2).
    return read_after_filing(studio, checks, agent, receipt)


def read_after_filing(studio, checks, agent, receipt):
    """The receipt with its check lines rebuilt from the states after the read after filing (lib/read_after_filing),
    and its summary line added. A read that cannot run at all is said; the filing stands."""
    from lib import read_after_filing as reading
    try:
        done = reading.after_filing(studio, checks, agent, agent, receipt=receipt or None)
    except Exception as exc:  # noqa: BLE001 - the filing stands either way; say it, with the retry
        return (receipt or "") + (f"\n{reading.SUMMARY_PREFIX} not run ({exc}); every file stays filed. Read them "
                                  "with: python3 vault/tools/tropo-extract-text.py sync") if checks.unread else receipt
    text = done.text if receipt else receipt
    lines = done.lines()
    return (text or "") + "".join("\n" + line for line in lines) if lines else text


def file_project(studio: Path, home: Path, actor_uid: str, actor_slug: str, run_uid, *, only=None, excluded=None,
                 notes=None, checks=None):
    """File the loose files of the project at `home` and return the intake receipt.

    `home` is a bound project home (`_project_home`'s binding): the caller has checked it. `actor_slug` is the
    walker's owner and the name receipts give; `actor_uid` is whose visibility applies. With `only` None the whole
    home is scanned and the move machinery (`pair_move.apply`) runs over it first, as activation always has.

    With `only`, a set of paths in the home (bring's authorized batch), the whole-home move pass does not run:
    nothing outside the batch is moved, relinked, copied or marked. Its read-only safety checks run on the batch
    instead (`_authorized`): a pending move outside the actor's access refuses, a held path is not filed, and a path
    whose identity is no longer new is not filed. Every path left unfiled is named in `excluded` with its reason,
    and every other loose file in the home waits for the next activation's ordinary scan. With a list `notes`, the
    move machinery's own receipt lines for the batch are added to it, so the caller can relay what activation says.

    THE CHECK AT FILING (f01588146fda) is set here, the one step both routes reach: every file this pass gives a new
    uid is born with its decision-check state (when the project's named list holds an accepted decision) and its own
    date and basis (lib/project_check.Filing, handed to the walker's create and the move pass). The receipt gains a
    `  Decision check:` line after each `Source uid:` line (at most ten, then one line naming the listing command), or
    one line saying why nothing was marked. With `checks`, a `lib.project_check.Tally` the caller keeps for its whole
    run (bring, which may file several batches), the lines go there instead: the bound and the closing line count
    across the run, and the caller closes the tally once (`Tally.close()`) and prints its lines."""
    project, agent = home, actor_slug
    inbox = project / "01-inbox"
    check_folder = partial(_check_folder, studio, project)
    if inbox.exists():
        check_folder(inbox)
    relative = str(project.relative_to(studio))
    work_project = _front(project / ".tropo-studio/.tropo-folder.md")["uid"]
    args = SimpleNamespace(root=relative, executive=agent, run_uid=run_uid, work_project=work_project)
    # Keep simultaneous activations from minting two identities for a drop. The
    # walker and batch writer reenter the same lock within this process.
    with index_surfaces.index_write_lock(studio):
        db_path = studio / "vault/00-index.sqlite"
        if not db_path.is_file() or index_surfaces.trusted_index_provenance_schema(studio) != 3:
            raise ValueError("the Studio's current incremental index is unavailable")
        walker = _tool("tropo-import-walker")
        walker._mint_mod_iw.set_studio_root(studio)
        from lib import pair_move
        from lib.held_paths import Unreadable, held_paths
        try:
            held_paths(project, studio)
        except Unreadable as exc:
            if only is not None and excluded is not None:
                excluded.update({path: str(exc) for path in only})
            return str(exc)  # this project cannot tell what is held: it files nothing this time, and says so
        freshen = _tool('tropo-rebuild-index').freshen_many
        minted = []  # (path, uid, label) of every file the move pass gave a new uid, for the `Source uid:` lines
        from lib.project_check import Filing
        # Reads the named list's files; writes no list. With a caller's tally (bring's run), the bound of ten and the
        # closing line hold across all of the caller's passes, and the caller closes it once.
        checking = Filing(studio, work_project, agent, tally=checks)
        if only is None:
            allowed, move_receipt = pair_move.apply(
                studio, project, walker, freshen,
                actor=agent, writable_homes=[project], minted=minted, source_fields=checking.fields)
        else:
            allowed, move_receipt = _authorized(studio, project, walker, actor_uid, agent, only,
                                                {} if excluded is None else excluded, minted,
                                                source_fields=checking.fields)
            if notes is not None:
                notes.extend(move_receipt)
        args.intake_files = set(allowed)
        args.source_fields = checking.fields
        created, already, _, failed, _, refusal = walker.ingest_files(
            args, studio, check_folder=check_folder)
        if refusal:
            raise ValueError(refusal)
        # A prior boot can have placed a pair before its index refresh. Include
        # those UIDs on retry without reminting or reindexing a healthy inbox.
        expected = {}
        changed = set()
        refreshed = []
        reopened = []  # checked sources whose content changed in this pass (f01588146fda; Argus A225 ruling 3)
        deferred = []
        created_uids = {}  # the uid of each file this pass filed, for the receipt's `Source uids:` line
        pending_indexes = set()
        from lib.import_apply import refresh_source, source_refresh_view, SourceChanged
        refresh_entries = [_front((studio / name).parent / ".tropo-studio" / ((studio / name).name + ".tropo.md"))
                           for name in already]
        refresh_view = source_refresh_view(studio, uids={entry["uid"] for entry in refresh_entries})
        refresh_visible = pair_move.visible(studio, actor_uid, refresh_entries)

        def queue_indexes(uids, root):
            pending_indexes.update(uids)
            return 0
        new_files = set(created)
        for name in [*created, *already]:
            source = studio / name
            metadata = source.parent / ".tropo-studio"
            sidecar = metadata / (source.name + ".tropo.md")
            folder = _front(metadata / ".tropo-folder.md")
            entry = _front(sidecar)
            parents = pair_move.memberships(entry)
            if entry.get("original_path") != name or folder["uid"] not in parents:
                raise ValueError(f"sidecar has the wrong origin or folder at {name}")
            if work_project not in parents:
                # Older manual imports declare only their physical folder. A
                # project activation keeps that UID and adds its retrieval edge.
                from lib.pruning_contract import parse_markdown_bytes
                from lib.work_graph import patch_context_text
                record = governed_path.resolve_governed_path(entry["uid"], studio, home="vault/files")
                if not record or _front(record).get("original_path") != name:
                    raise ValueError(f"missing or mismatched Vault record for {name}")
                for path in (record, sidecar):
                    raw = path.read_bytes()
                    before = parse_markdown_bytes(raw).frontmatter
                    after = dict(before, member_of=list(dict.fromkeys([*pair_move.memberships(before), work_project])))
                    if path.with_suffix(path.suffix + ".tmp").is_symlink():
                        raise ValueError(f"linked staging file beside {path}")
                    walker.write_rendered_projection(path, patch_context_text(raw.decode(), before, after))
                entry = _front(sidecar)
                changed.add(entry["uid"])
            if name in new_files:
                created_uids[name] = entry["uid"]
            if name not in new_files:
                if entry["uid"] in refresh_visible:
                    try:
                        if refresh_source(studio, source, walker, queue_indexes, actor=agent, view=refresh_view):
                            refreshed.append(name)
                            if entry.get("decision_check") == "checked" and checking.state_of(entry["uid"]) != "checked":
                                reopened.append(entry["uid"])  # its content changed: a new version to check
                    except SourceChanged as exc:
                        deferred.append(f"{name}: {exc}")
            for header in (entry, folder):
                uid = header.get("uid")
                if not isinstance(uid, str) or not governed_path.is_governed_uid_shape(uid):
                    raise ValueError(f"invalid UID while filing {name}")
                expected[uid] = (header["original_path"], pair_move.memberships(header))
                if name in new_files:
                    changed.add(uid)
        refresh = set(pending_indexes)
        if expected:
            rows = {r["uid"]: r for r in index_surfaces.read_jsonl_strict(
                studio / "vault" / index_surfaces.CURRENT_INDEX_NAME) if r.get("uid") in expected}
            with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
                for uid, (origin, parents) in expected.items():
                    edges = db.execute(
                        "SELECT dst_uid FROM entries JOIN edges ON src_uid=uid "
                        "WHERE uid=? AND rel='member_of'", (uid,)).fetchall()
                    if (uid not in changed and {edge[0] for edge in edges} == set(parents)
                            and rows.get(uid, {}).get("member_of") == parents):
                        continue
                    record = governed_path.resolve_governed_path(uid, studio, home="vault/files")
                    if not record or _front(record).get("original_path") != origin:
                        raise ValueError(f"missing or mismatched Vault record for {origin}")
                    refresh.add(uid)
                    # The walker updates the folder's Members section with the
                    # pair. Recover its row in the same transaction on retry.
                    refresh.update(parent for parent in parents if parent in expected)
        if refresh:
            try:
                status = freshen(refresh, studio)
            except Exception as exc:
                raise ValueError(f"index refresh pending for {', '.join(sorted(refresh))}: {exc}") from exc
            if status:
                raise ValueError(f"index refresh pending for {', '.join(sorted(refresh))}")
        receipt = f"{relative}: filed {len(created)}, already governed {len(already)}"
        receipt += f", refreshed {len(refreshed)}"
        if refreshed:
            receipt += "\n  Refreshed locally (uncommitted): " + ", ".join(refreshed)
        if deferred:
            receipt += "\n  Deferred: " + "; ".join(deferred)
        if created:
            receipt += "\n  Filed locally (uncommitted): " + ", ".join(created)
        # New lines with their own prefix: the lines the activation tests pin (`project inbox:`, `Filed locally`, ...)
        # are untouched. The check of a filed source names it by uid (f0153ce5da7f, Argus A224 evt 3638, and his gate
        # evt 3648: every file that gets a new uid in a pass is a source, its kind recorded). One line per file, then:
        # `  Source uid: <uid> <kind>  <path>`. The uid is the hex word after "Source uid: ", the kind is the word
        # after it (`filed` for a file the walker filed; `copy`, `revision-candidate` or `new` for one the move pass
        # minted), and the path is everything after the two spaces that follow, so a machine splits it whatever the
        # name holds.
        for name in created:
            if name in created_uids:
                receipt += f"\n  Source uid: {created_uids[name]} filed  {name}"
                receipt += checking.line(created_uids[name])
        for name, uid, label in minted:
            receipt += f"\n  Source uid: {uid} {label}  {name}"
            receipt += checking.line(uid)
        for uid in reopened:
            receipt += checking.line(uid)
        receipt += checking.closing()  # '' with a caller's tally: the caller closes it after its last pass
        if move_receipt:
            receipt += '\n  ' + '\n  '.join(move_receipt)
        # The same message as before; what this pass did file rides with it (f015fd5ec9ab).
        if failed:
            raise PartlyFiled(f"failed inbox files: {failed}", receipt, failed)
        return receipt
