"""Scoped project intake identity planning and restartable pair relocation.

Only indexed pairs are candidates. The user tree is walked once, without links;
classification completes before any write so equal bytes cannot win by walk order.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shlex
import uuid

from lib import import_pair, index_surfaces
from lib.pruning_contract import parse_markdown_bytes


def visible(studio, actor, pairs):
    from lib import boot_identity
    from lib.viewer_projection import Viewer, ViewerProjection
    from lib import agent_viewer
    activation = boot_identity.find_activation_file(studio, actor)
    principal = agent_viewer.agent_uid_of_activation(activation, actor) if activation else actor
    principal = agent_viewer.viewer_uid_of_record(studio, principal)   # an agent record uid -> who the authority knows
    result = ViewerProjection.from_repo_root(studio).filter_visible_uids(
        [p['uid'] for p in pairs], Viewer(principal_uid=principal))
    if not result.ok:
        raise ValueError('project move visibility is unavailable')
    return set(result.value)


def front(path):
    if not path.is_file():
        return {}
    return parse_markdown_bytes(path.read_bytes()).frontmatter


def sidecar(path):
    return path.parent / '.tropo-studio' / (path.name + '.tropo.md')


def authority(studio, metadata):
    return studio / metadata['source_sidecar'] if metadata.get('source_sidecar') else sidecar(studio / metadata['original_path'])


def memberships(meta):
    value = meta.get('member_of') or []
    return [value] if isinstance(value, str) else list(value)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def guard(path, accepted):
    if digest(path.read_bytes()) not in accepted:
        raise ValueError(f'move retry conflict: {path.name} changed after the journal; retained without overwrite')


def inside(path, homes):
    return any(path == home or home in path.parents for home in homes) and path == path.resolve()


def nested_project(studio, folder):
    marker = front(folder / '.tropo-studio/.tropo-folder.md')
    if not marker.get('uid') or marker.get('type') != 'project':
        return False
    record = front(import_pair.entry_path(studio, marker['uid']))
    inbox = front(folder / '01-inbox/.tropo-studio/.tropo-folder.md')
    # Physical folder mirrors are also type:project. A project root has its
    # own project record, not a folder-mirror projection carrying mirror_of.
    return (record.get('type') == 'project' and not record.get('mirror_of')
            and inbox.get('type') == 'project' and marker['uid'] in memberships(inbox))


def _selected_walk(studio, project, walker, patterns, selected):
    """Inspect only selected sources and their ancestors, never another home file."""
    grouped = {}
    for path in sorted(selected):
        if not inside(path, [project]) or not path.is_file():
            raise ValueError('authorized intake source is not a regular file in this project')
        eligible = True
        for folder in [path.parent, *path.parent.parents]:
            if not inside(folder, [project]):
                break
            if (folder / '.tropo-studio').is_symlink():
                raise ValueError(f'linked metadata at {folder}')
            if folder != project and (folder.name.startswith('.')
                    or walker.matches_ignore(folder.name, True, patterns, kernel=False)
                    or nested_project(studio, folder)):
                eligible = False
                break
        if eligible:
            grouped.setdefault(path.parent, []).append(path.name)
    return [(folder, [], names) for folder, names in sorted(grouped.items())]


def user_files(studio, project, walker, *, folders=None, held=None, actor=None, only=None):
    from lib.held_paths import held_paths
    holds = held_paths(project, studio, actor)  # paths an open operation holds: never filed or adopted (f015d8ac0dc6 AC10)
    patterns = walker.parse_tropoignore(studio)
    walk = os.walk(project, followlinks=False) if only is None else _selected_walk(studio, project, walker, patterns, only)
    for directory, dirs, names in walk:
        folder = Path(directory)
        if folders is not None:
            folders.add(folder)
        if (folder / '.tropo-studio').is_symlink():
            raise ValueError(f'linked metadata at {folder}')
        dirs[:] = sorted(d for d in dirs if not d.startswith('.')
                         and not walker.matches_ignore(d, True, patterns, kernel=False)
                         and not (folder / d).is_symlink()
                         and not nested_project(studio, folder / d))
        for name in sorted(names):
            path = folder / name
            if (name.startswith(('.', '~')) or name.endswith(('.tmp', '.tropo.md'))
                    or walker.matches_ignore(name, False, patterns, kernel=False)
                    or walker.is_project_board(path, studio)
                    or path.is_symlink() or not path.is_file()):
                continue
            relative = path.relative_to(studio).as_posix()
            if relative in holds:  # keyed by the whole path; named in apply's receipt
                if held is not None:
                    held[relative] = holds[relative]
                continue
            if sidecar(path).is_symlink():
                raise ValueError(f'linked sidecar at {path}')
            yield path


def indexed_pairs(studio):
    pairs = []
    for row in index_surfaces.read_jsonl_strict(studio / 'vault/00-index.jsonl'):
        origin = row.get('original_path') or ''
        if (row.get('type') != 'external-artifact' or row.get('mount_uid')
                or not origin.startswith(('projects/', '04-external-work/'))):
            continue
        record = import_pair.entry_path(studio, row['uid'])
        meta = front(record)
        if meta and inside(studio / origin, [studio]):
            pairs.append(meta)
    return pairs


def revision_match(studio, project, walker, pairs, destination, *, content=None):
    """One read-only returned-file verdict, reusable before bring moves its bytes.

    Only a distinct live working pair of this project participates. The name
    fallback applies inside its inbox; identity retains the existing hash rule.
    Visibility is applied by the caller to disclosure, never to uniqueness.
    """
    content = Path(content or destination)
    work = front(project / '.tropo-studio/.tropo-folder.md').get('uid')
    matches = []
    hashes = {}
    for meta in pairs:
        origin = studio / meta['original_path']
        if (origin == destination or not origin.is_file() or not inside(origin, [project])
                or work not in memberships(meta) or meta.get('version_role')
                or any(r.get('rel') == 'revises' for r in (meta.get('relations') or []) if isinstance(r, dict))):
            continue
        if destination.suffix.lower() != origin.suffix.lower():
            continue
        method = meta.get('hash_function')
        filename = None
        if method == 'stable-id':
            filename = meta.get('source_filename')
        key = (method, filename)
        if key not in hashes:
            hashes[key] = walker.compute_hash(content, filename=filename, hash_function=method)
        value, used = hashes[key]
        identity = value == meta.get('source_hash') and used == method
        same_name = inside(destination, [project / '01-inbox']) and destination.name == origin.name
        if identity or same_name:
            matches.append(meta)
    if not matches:
        return None, []
    incoming = digest(content.read_bytes())
    identical = [meta for meta in matches if digest((studio / meta['original_path']).read_bytes()) == incoming]
    if identical:
        return 'copy', identical
    if len(matches) != 1:
        return 'revision-ambiguous', matches
    return 'revision-candidate', matches


def mark_revision(studio, uid, working_uid, *, actor):
    """Explicit `revision --of` operation; CLI registration belongs to slice B.

    Uses the same project write/visibility rules and sidecar-authoritative pair
    patches as the decision engine. No filename or identity inference is needed.
    """
    from lib import project_revisions
    from lib.project_inbox import _tool
    from lib.held_paths import held_paths
    studio = Path(studio).resolve()
    with index_surfaces.index_write_lock(studio):
        cli = _tool('tropo-project')
        index = _tool('81e168d6').source_index(studio)
        principal, slug = cli.actor_identity(studio, actor, index)
        candidate = project_revisions._check(studio, uid, principal, slug, index, cli)
        working = project_revisions._check(studio, working_uid, principal, slug, index, cli)
        if uid == working_uid:
            raise ValueError('a file cannot revise itself')
        if candidate[5] != working[5]:
            raise ValueError('candidate and working file must belong to the same project')
        if candidate[3].get('version_role') or candidate[3].get('revision_state') == 'chosen':
            raise ValueError('a milestone, version or chosen candidate cannot be marked as a revision')
        if working[3].get('version_role') or any(
                relation.get('rel') == 'revises' for relation in (working[3].get('relations') or [])):
            raise ValueError('revision target must be a working file')
        if any(relation.get('rel') == 'revises' and relation.get('to') == uid
               for record in index.values() if record.get('type') == 'external-artifact'
               for relation in (record.get('relations') or []) if isinstance(relation, dict)):
            raise ValueError('file already has revisions; reclassifying it would strand their working-file target')
        home = studio / index[candidate[5]]['original_path']
        holds = {**held_paths(home, studio, slug), **project_revisions.open_targets(home, studio, slug)}
        if any(prepared[1].relative_to(studio).as_posix() in holds for prepared in (candidate, working)):
            raise ValueError('a revision path is held by an interrupted operation')
        relations = [relation for relation in (candidate[3].get('relations') or []) if relation.get('rel') != 'revises']
        updates = dict(relations=[*relations, {'rel': 'revises', 'to': working_uid}], revision_state='candidate')
        import_pair.patch_location(candidate[2], updates)
        import_pair.patch_location(import_pair.entry_path(studio, uid), updates)
        cli._freshen(studio, uid)
        return dict(uid=uid, revises=working_uid, revision_state='candidate', persistence='uncommitted')


def classify(studio, project, walker, *, writable_homes, visible_uids=None, held=None, actor=None, only=None):
    files = list(user_files(studio, project, walker, held=held, actor=actor, only=only))
    pairs = indexed_pairs(studio)
    orphans = [p for p in pairs if not (studio / p['original_path']).exists()]
    live = [p for p in pairs if (studio / p['original_path']).is_file()]
    candidates = [p for p in files if not sidecar(p).exists()]
    hash_cache = {}
    def matches(path, meta):
        if path.suffix.lower() != Path(meta['original_path']).suffix.lower():
            return False
        method = meta.get('hash_function')
        filename = meta.get('source_filename') if method == 'stable-id' else None
        key = (path, method, filename)
        if key not in hash_cache:
            hash_cache[key] = walker.compute_hash(path, filename=filename, hash_function=method)
        value, method = hash_cache[key]
        return value == meta.get('source_hash') and method == meta.get('hash_function')
    hits = {p: [m for m in orphans if matches(p, m)] for p in candidates}
    counts = Counter(m['uid'] for values in hits.values() for m in values)
    for path in files:
        carried = front(sidecar(path))
        if carried and not (studio / carried['original_path']).exists():
            counts[carried['uid']] += 1
    plan = []
    for path in files:
        carried = front(sidecar(path))
        if carried:
            old = studio / carried['original_path']
            if old == path:
                kind, choices = 'in place', [carried]
            elif old.is_file() and sidecar(old).is_file():
                kind, choices = 'copy', [carried]
            else:
                kind, choices = ('moved' if counts[carried['uid']] == 1 else 'ambiguous'), [carried]
        else:
            own = [m for m in live if studio / m['original_path'] == path]
            if own:
                plan.append({'path': path, 'kind': 'missing sidecar', 'candidates': own})
                continue
            choices = hits[path]
            if choices:
                kind = ('moved' if len(choices) == 1 and counts[choices[0]['uid']] == 1 else 'ambiguous')
            else:
                choices = [m for m in orphans if inside(studio / m['original_path'], [project])
                           and m.get('source_filename') == path.name]
                kind = 'drifted' if choices else 'new'
                if not choices:
                    # Existing orphan-move matching retains precedence. Only
                    # the live copy/new branch gains returned-revision meaning.
                    revision_kind, revision_choices = revision_match(studio, project, walker, pairs, path)
                    # Identical bytes are filed as before: the rule below names every live file holding them,
                    # a milestone's exact copy included. Only a returned revision is a new verdict.
                    if revision_kind and revision_kind != 'copy':
                        plan.append({'path': path, 'kind': revision_kind, 'candidates': revision_choices})
                        continue
                    choices = ([m for m in live if studio / m['original_path'] != path and matches(path, m)]
                               or revision_choices)
                    if choices:
                        kind = 'copy'
        if kind == 'moved' and (not inside(studio / choices[0]['original_path'], writable_homes)
                               or (visible_uids is not None and choices[0]['uid'] not in visible_uids)):
            kind = 'pending'
        if kind == 'moved' and not sidecar(path).exists() and not authority(studio, choices[0]).exists():
            kind = 'missing sidecar'
        plan.append({'path': path, 'kind': kind, 'candidates': choices})
    return plan, orphans


def patch(path, updates):
    import_pair.patch_location(path, updates)


def append(journal, value):
    journal.parent.mkdir(parents=True, exist_ok=True)
    with journal.open('a') as handle:
        prior = journal.read_bytes()
        if prior and not prior.endswith(b'\n'):
            # Retain the torn bytes in place and append an explicit marker.
            # Readers skip only that exact, hash-bound unterminated tail.
            tail = prior.rsplit(b'\n', 1)[-1]
            handle.write('\n' + json.dumps({'ignored_tail_sha256': digest(tail)}) + '\n')
        handle.write(json.dumps(value) + '\n')
        handle.flush()
        os.fsync(handle.fileno())


def open_operations(journal):
    operations = {}
    lines = journal.read_bytes().splitlines(keepends=True) if journal.exists() else []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.endswith(b'\n') and i == len(lines) - 1:
            break  # No subsequent write can have begun after a torn append.
        if i + 1 < len(lines):
            try:
                repair = json.loads(lines[i + 1])
            except (ValueError, UnicodeDecodeError):
                repair = {}
            if repair.get('ignored_tail_sha256') == digest(line.rstrip(b'\n')):
                i += 2
                continue
        try:
            item = json.loads(line)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError('move journal has a damaged completed line; preserve it for explicit recovery') from exc
        if item.get('done'):
            operations.pop(item['id'], None)
        else:
            operations[item['id']] = item
        i += 1
    return operations


def fault(point):
    if os.environ.get('TROPO_PAIR_MOVE_FAULT') == point:
        raise RuntimeError(f'injected move interruption: {point}')


def finish(studio, journal, operation, walker, freshen, writable_homes):
    source = studio / operation['new']
    old = studio / operation['old']
    if not inside(source, writable_homes) or not inside(old, writable_homes):
        raise ValueError('move journal is outside writable scope')
    destination = sidecar(source)
    previous = studio / operation['sidecar']
    if not inside(destination, writable_homes) or not inside(previous, writable_homes):
        raise ValueError('move sidecar is outside writable scope')
    guard(source, {operation['source_sha256']})
    if operation.get('recovered_sidecar') and not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        import_pair._place(import_pair._stage(destination, operation['recovered_sidecar'].encode()), destination)
    current_sidecar = previous if previous.exists() else destination
    guard(current_sidecar, {operation['sidecar_sha256'], operation['sidecar_after_sha256']})
    record = import_pair.entry_path(studio, operation['uid'])
    guard(record, {operation['record_sha256'], operation['record_after_sha256']})
    if previous != destination and previous.exists():
        if destination.exists():
            raise ValueError('move destination already has a sidecar')
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(previous, destination)
    fault('after-sidecar-rename')
    patch(destination, dict(operation['updates'], source_path='../' + source.name))
    import_pair.patch_location(record, dict(operation['updates'], source_path=operation['new'],
                       source_sidecar=str(destination.relative_to(studio))), link=walker._projection_link)
    fault('after-record-rewrite')
    # The existing member renderer reads the index; refresh the pair first,
    # then refresh the two derived folder records after their Members change.
    if freshen({operation['uid']}, studio):
        raise ValueError('move index refresh pending')
    folders = set(operation['folders'])
    for uid in folders:
        import_pair.rebuild_members(studio, uid, walker._build_mirror_members_section(studio, uid),
                                   modified=walker.now_date(), modified_by=operation['actor'],
                                   helpers=walker._pair_render_helpers())
    fault('before-index-refresh')
    if freshen(folders, studio):
        raise ValueError('move folder index refresh pending')
    append(journal, {'id': operation['id'], 'done': True})


def normalize_folders(studio, project, walker, freshen, actor, writable_homes):
    """Carried folder markers retain their identity; carried copies get a new one."""
    folders = set()
    list(user_files(studio, project, walker, folders=folders))
    for folder in sorted(folders, key=lambda p: (len(p.parts), str(p))):
        if folder == project:
            continue
        marker = folder / '.tropo-studio/.tropo-folder.md'
        meta = front(marker)
        if not meta:
            continue
        old = studio / meta['original_path']
        if old == folder:
            continue
        old_marker = front(old / '.tropo-studio/.tropo-folder.md')
        is_copy = old_marker.get('uid') == meta['uid']
        if ((not is_copy and not inside(old, writable_homes))
                or meta['uid'] not in visible(studio, actor, [meta])):
            continue
        record = import_pair.entry_path(studio, meta['uid'])
        parent, _ = walker._ensure_import_folder(studio, folder.parent, owner=actor)
        updates = dict(original_path=str(folder.relative_to(studio)), source_folder_name=folder.name,
                       member_of=list(dict.fromkeys([parent, *memberships(meta)[1:]])), modified=walker.now_date(), modified_by=actor,
                       moved_from=meta['original_path'])
        if is_copy:
            old_uid = meta['uid']
            updates['uid'] = walker.generate_uid()
            updates['relationships'] = [*meta.get('relationships', []), {'rel': 'copy_of', 'to': old_uid}]
        operation = dict(id=uuid.uuid4().hex, folder=True, folder_copy=is_copy, old=meta['original_path'],
                         new=str(folder.relative_to(studio)), uid=updates.get('uid', meta['uid']),
                         updates=updates, carried_marker=marker.read_text(), record_before=record.read_text())
        journal = project / '.tropo-studio/move-journal.jsonl'
        append(journal, operation)
        finish_folder(studio, journal, operation, freshen, writable_homes)


def finish_folder(studio, journal, operation, freshen, writable_homes):
    folder = studio / operation['new']
    if not inside(folder, writable_homes) or (not operation['folder_copy'] and not inside(studio / operation['old'], writable_homes)):
        raise ValueError('folder journal is outside writable scope')
    marker = folder / '.tropo-studio/.tropo-folder.md'
    # A carried copy's new mirror is named by the switch from its folder's name (slice 4, task f01566e2bc2a); a
    # mirror already placed by an earlier attempt, or a moved folder's own mirror, is written where it is.
    target = import_pair.entry_path(studio, operation['uid'], title=folder.name)
    # Render the derived copy off-path, then place it with its new UID already
    # present. Never expose an extra record carrying the original UID.
    rendered = import_pair.location_bytes(operation['record_before'].encode(),
        dict(operation['updates'], mirror_of=operation['uid'], folder_marker_path=str(marker.relative_to(studio))))
    marker_after = import_pair.location_bytes(operation['carried_marker'].encode(), operation['updates'])
    guard(marker, {digest(operation['carried_marker'].encode()), digest(marker_after)})
    if target.exists():
        guard(target, {digest(operation['record_before'].encode()), digest(rendered)})
    patch(marker, operation['updates'])
    import_pair._place(import_pair._stage(target, rendered), target)
    if freshen({operation['uid']}, studio):
        raise ValueError('carried folder index refresh pending')
    append(journal, {'id': operation['id'], 'done': True})


def _minted_label(operation) -> str:
    """What a journaled copy-kind operation filed, for the receipt's `Source uid:` line (f0153ce5da7f): a revision
    candidate, a copy of a file already governed, or a file filed as new. An operation finished from an earlier
    pass's journal carries no kind of its own, so it is read from its relations (a copy of one of several identical
    files has none, and reads as new: still a source, which is what the line is for)."""
    if operation.get('revision_state') == 'candidate':
        return 'revision-candidate'
    if any(r.get('rel') == 'copy_of' for r in operation.get('relations', [])):
        return 'copy'
    return 'new'


def apply(studio, project, walker, freshen, *, actor, writable_homes, resolution=None,
          only=None, viewer=None, excluded=None, minted=None, source_fields=None):
    """`minted`, when a list is passed, receives `(path relative to the Studio, uid, label)` for every file this pass
    gave a NEW uid (a copy, a revision candidate, a file filed as new, and any such operation finished from an
    earlier journal). A caller that passes nothing sees no difference."""
    if not inside(project, writable_homes):
        raise ValueError('intake project is outside writable scope')
    journal = project / '.tropo-studio/move-journal.jsonl'
    only = None if only is None else frozenset(Path(path) for path in only)
    view_actor = viewer or actor
    operations = open_operations(journal)
    for operation in operations.values():
        if only is not None and (operation.get('folder') or studio / operation.get('new', '') not in only):
            continue
        protected = ([parse_markdown_bytes(operation['record_before'].encode()).frontmatter['uid']]
                     if operation.get('folder') else
                     [r['to'] for r in operation.get('relations', [])] if operation.get('copy') else [operation['uid']])
        if set(protected) - visible(studio, view_actor, [{'uid': uid} for uid in protected]):
            raise ValueError('pending operation is outside your access; an actor with visibility and writable access to both homes must act')
        try:
            if operation.get('folder'):
                finish_folder(studio, journal, operation, freshen, writable_homes)
            elif operation.get('copy'):
                finish_copy(studio, journal, operation, walker, freshen, writable_homes)
                if minted is not None:
                    minted.append((operation['new'], operation['uid'], _minted_label(operation)))
            else:
                finish(studio, journal, operation, walker, freshen, writable_homes)
        except (OSError, ValueError) as exc:
            if any(not inside(studio / operation[key], writable_homes) for key in ('old', 'new') if key in operation):
                raise ValueError('move recovery requires an actor with writable access to both homes; original data retained') from exc
            command = ('python3 vault/tools/tropo-import-walker.py relink ' + shlex.quote(operation['new'])
                       + ' --executive ' + shlex.quote(actor) + ' --abandon-move ' + operation['id'])
            try:
                abandonment_authority(studio, project, operation)
            except ValueError as conflict:
                raise ValueError(f'{exc}; {conflict}; preserve the journal and sidecars for explicit identity repair') from exc
            raise ValueError(f'{exc}; preserve current data and stop this retry with: {command}') from exc
    if only is None:
        normalize_folders(studio, project, walker, freshen, actor, writable_homes)
    visibility = visible(studio, view_actor, indexed_pairs(studio))
    held = {}
    plan, orphans = classify(studio, project, walker, writable_homes=writable_homes, visible_uids=visibility, held=held,
                             actor=actor, only=only)
    if only is not None:
        orphans = []  # named intake does not remove/relink unselected identities
    full_plan = plan
    if resolution:
        selected, requested_uid = resolution
        plan = [item for item in plan if item['path'] == selected]
        if len(plan) != 1:
            raise ValueError('relink requires a file in the bound project user material')
        item = plan[0]
        eligible, as_new = relink_options(studio, item, visibility, writable_homes)
        if requested_uid:
            matches = [p for p in item['candidates'] if p['uid'] == requested_uid and p['uid'] in eligible]
            if len(matches) != 1:
                raise ValueError('relink identity is not an available writable orphan')
            item.update(kind='moved', candidates=matches)
        else:
            if not as_new:
                raise ValueError('relink candidates are outside writable access')
            item['kind'] = 'as-new'
    receipt, allowed = [], []
    for item in plan:
        path, kind, choices = item['path'], item['kind'], item['candidates']
        if only is not None and kind not in {'in place', 'new', 'revision-candidate', 'revision-ambiguous'}:
            if excluded is not None:
                excluded[path] = f'its identity is now {kind}, not new; it was not filed'
            continue
        if kind in {'ambiguous', 'drifted', 'pending', 'missing sidecar'}:
            command = ('python3 vault/tools/tropo-import-walker.py relink '
                       + shlex.quote(str(path.relative_to(studio))) + ' --executive ' + shlex.quote(actor))
            names = [m['uid'] if m['uid'] in visibility else 'a match outside your access' for m in choices]
            eligible, as_new = relink_options(studio, item, visibility, writable_homes)
            commands = [command + ' --uid ' + shlex.quote(uid) for uid in eligible]
            if as_new:
                commands.append(command + ' --as-new')
            reason = 'governed file missing its sidecar; ' if kind == 'missing sidecar' else ''
            action = (' or '.join(commands) if commands else
                      'An actor with visibility and writable access to both the source and destination homes must act')
            receipt.append(f'Pending {path.relative_to(studio)}: ' + reason + ', '.join(dict.fromkeys(names))
                           + '; ' + action)
            continue
        if kind in {'copy', 'as-new', 'revision-candidate', 'revision-ambiguous'}:
            proven = choices[0] if (len(choices) == 1 and choices[0]['uid'] in visibility) else None
            carried = front(sidecar(path))
            if carried and carried['uid'] not in visibility:
                receipt.append(f'Pending {path.relative_to(studio)}: a match outside your access; '
                               'an actor with visibility and writable access to both homes must act')
                continue
            operation = dict(id=uuid.uuid4().hex, copy=True, uid=walker.generate_uid(),
                             new=str(path.relative_to(studio)), actor=actor,
                             work=front(project / '.tropo-studio/.tropo-folder.md')['uid'],
                             source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                             relations=[{'rel': 'copy_of', 'to': proven['uid']}] if proven else [],
                             carried_sidecar=sidecar(path).read_text() if carried else None)
            if kind == 'as-new':
                operation['relations'] = [{'rel': 'possibly_moved_from', 'to': m['uid']} for m in choices
                                          if not (studio / m['original_path']).exists()]
            if kind == 'revision-candidate' and proven:
                operation.update(relations=[{'rel': 'revises', 'to': proven['uid']}], revision_state='candidate')
            elif kind.startswith('revision-'):
                operation['relations'] = []
            if source_fields is not None:
                # The check at filing (f01588146fda): a file this pass gives a new uid is a source. Its state, date and
                # basis are answered now and journaled with the operation, so a pass that finishes it later writes
                # the same values, born with the pair.
                operation['check'] = dict(source_fields(path, operation['uid']) or {})
            append(journal, operation)
            finish_copy(studio, journal, operation, walker, freshen, writable_homes)
            if minted is not None:
                # The kind is known here, so the label is exact (a copy of several identical files is a copy).
                minted.append((operation['new'], operation['uid'],
                               'revision-candidate' if (kind == 'revision-candidate' and proven)
                               else 'copy' if kind == 'copy' else 'new'))
            if kind == 'revision-candidate' and proven:
                receipt.append(f'Revision candidate locally (uncommitted): {operation["new"]} ({operation["uid"]}); '
                               f'revises {proven["uid"]}')
            elif kind.startswith('revision-'):
                seen = [m['uid'] for m in choices if m['uid'] in visibility]
                receipt.append(f'Filed as new locally (uncommitted): {operation["new"]} ({operation["uid"]}); '
                               + ('may revise ' + ', '.join(seen) if seen else 'no visible revision target')
                               + f'; explicit choice: python3 vault/tools/tropo-project.py revision {operation["uid"]}'
                               + ' --of <working-uid>')
            elif kind == 'as-new':
                receipt.append(f'Filed as new locally (uncommitted): {operation["new"]} ({operation["uid"]})')
            else:
                receipt.append(f'Copied locally (uncommitted): {operation["new"]} ({operation["uid"]}); '
                               + (f'copy_of {proven["uid"]}' if proven else
                                  ('a match outside your access' if any(m['uid'] not in visibility for m in choices)
                                   else f'copy of one of {len(choices)} identical files')))
        if kind == 'moved':
            meta = choices[0]
            if meta['uid'] not in visibility or not inside(studio / meta['original_path'], writable_homes):
                raise ValueError('relink requires visible identity and writable source home')
            parent, _ = walker._ensure_import_folder(studio, path.parent, owner=actor)
            work = front(project / '.tropo-studio/.tropo-folder.md')['uid']
            original = studio / meta['original_path']
            previous = sidecar(path) if sidecar(path).exists() else authority(studio, meta)
            record = import_pair.entry_path(studio, meta['uid'])
            recovered = None
            if not previous.exists():
                if not resolution:
                    raise ValueError('missing authority requires explicit relink')
                # A person explicitly chose the retained UID. Save the recovered
                # authority in the operation before placing it, never minting.
                retained = front(record)
                if retained.get('decision_check') == 'checked':
                    # The check at filing (f01588146fda): a scoped receipt is kept on the companion alone, so a
                    # companion rebuilt from the entry cannot carry the proof of the check. Without a durable receipt
                    # the state is never checked: the rebuilt pair is unchecked again, and the board names it.
                    retained = {key: value for key, value in retained.items() if key != 'decision_check_version'}
                    retained['decision_check'] = 'unchecked'
                parents = memberships(retained)
                values = {key: retained[key] for key in import_pair.PAIR_KEYS if key in retained}
                values.update(parent=parents[0], sidecar_source_path='../' + path.name,
                              sidecar_ref=str(sidecar(path).relative_to(studio)), scope=retained.get('extraction_scope'),
                              entry_relpath=str(record.relative_to(studio)))
                recovered = import_pair.render_sidecar(import_pair.pair_metadata(**values),
                                                       walker._pair_render_helpers()).encode()
                # A null value (an unknown `source_date`) is already rendered as the entry holds it; passed here it
                # would read as "remove" (second review of the fix round, F3).
                extras = {key: value for key, value in retained.items()
                          if key not in {'source_sidecar', 'projection_authority', 'source_path'}
                          and value is not None}
                extras['source_path'] = '../' + path.name
                recovered = import_pair.location_bytes(recovered, extras)
                previous = sidecar(path)
            prior_bytes = recovered if recovered is not None else previous.read_bytes()
            digest, method = walker.compute_hash(path)
            old_parents = memberships(meta)
            old_home = studio.joinpath(*Path(meta['original_path']).parts[:2])
            old_work = front(old_home / '.tropo-studio/.tropo-folder.md').get('uid')
            replaced = {old_parents[0] if old_parents else None, old_work}
            retained = [uid for uid in old_parents if uid not in replaced]
            updates = dict(original_path=str(path.relative_to(studio)), source_filename=path.name,
                           source_hash=digest, hash_function=method, source_size_bytes=path.stat().st_size,
                           source_mtime=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                           member_of=list(dict.fromkeys([parent, work, *retained])), moved_from=meta['original_path'],
                           availability='available', source_removed_at=None,
                           modified=walker.now_date(), modified_by=actor)
            if recovered is not None and front(record).get('decision_check') == 'checked':
                # The entry follows its rebuilt companion: unchecked, its checked version dropped (f01588146fda).
                updates.update(decision_check='unchecked', decision_check_version=None)
            # A charter is one only where it is (f015ea409aa1): moved off its project's README.md, it is due a check.
            from lib.project_check import exemption_lost
            updates.update(exemption_lost(studio, meta['uid'], path, front(record)))
            operation = dict(id=uuid.uuid4().hex, uid=meta['uid'], old=meta['original_path'],
                             new=str(path.relative_to(studio)), sidecar=str(previous.relative_to(studio)),
                             sidecar_sha256=hashlib.sha256(prior_bytes).hexdigest(),
                             record_sha256=hashlib.sha256(record.read_bytes()).hexdigest(),
                             source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                             folders=sorted(({parent, work} | replaced) - {None}), updates=updates, actor=actor)
            if recovered is not None:
                operation['recovered_sidecar'] = recovered.decode()
            operation['sidecar_after_sha256'] = hashlib.sha256(import_pair.location_bytes(
                prior_bytes, dict(updates, source_path='../' + path.name))).hexdigest()
            operation['record_after_sha256'] = hashlib.sha256(import_pair.location_bytes(
                record.read_bytes(), dict(updates, source_path=operation['new'],
                source_sidecar=str(sidecar(path).relative_to(studio))), link=walker._projection_link)).hexdigest()
            append(journal, operation)
            fault('after-journal')
            finish(studio, journal, operation, walker, freshen, writable_homes)
            receipt.append(f'Moved locally (uncommitted): {operation["old"]} -> {operation["new"]} ({meta["uid"]})')
        allowed.append(path)
    from lib.held_paths import held_notices
    named = ({**held_notices(project, studio, actor), **held} if only is None else held)
    if excluded is not None:
        excluded.update({studio / path: f'held: {reason}' for path, reason in held.items()})
    receipt.extend(f'Held {path}: {reason}' for path, reason in sorted(named.items()))
    matched = {m['uid'] for item in full_plan for m in item['candidates']
               if item['kind'] in {'moved', 'ambiguous', 'drifted', 'pending', 'missing sidecar'}}
    for meta in orphans:
        if resolution and meta['uid'] not in {m['uid'] for item in plan for m in item['candidates']}:
            continue
        old = studio / meta['original_path']
        if meta['uid'] in matched or not inside(old, writable_homes) or meta['uid'] not in visibility:
            continue
        if meta.get('availability') == 'unavailable':
            continue
        companion = authority(studio, meta)
        if not inside(companion, writable_homes) or (companion.exists() and front(companion).get('uid') != meta['uid']):
            raise ValueError('removed source has a missing or conflicting sidecar')
        updates = dict(availability='unavailable', source_removed_at=walker.now_date())
        patch(import_pair.entry_path(studio, meta['uid']), updates)
        if companion.exists():
            patch(companion, updates)
        if freshen({meta['uid']}, studio):
            raise ValueError('removed source index refresh pending')
        receipt.append(f'Removed source retained: {meta["uid"]} ({meta["original_path"]})')
    for item in plan:
        if item['kind'] == 'in place' and item['candidates'][0].get('availability') == 'unavailable':
            meta = item['candidates'][0]
            updates = dict(availability='available', source_removed_at=None)
            patch(import_pair.entry_path(studio, meta['uid']), updates)
            patch(sidecar(item['path']), updates)
            if freshen({meta['uid']}, studio):
                raise ValueError('returned source index refresh pending')
    return allowed, receipt


def relink_options(studio, item, visibility, writable_homes):
    path = item['path']
    carried = front(sidecar(path))
    eligible = []
    for meta in item['candidates']:
        old = studio / meta['original_path']
        if (meta['uid'] in visibility and inside(old, writable_homes)
                and (not old.exists() or (old == path and not carried))
                and (not carried or carried.get('uid') == meta['uid'])):
            eligible.append(meta['uid'])
    as_new = (item['kind'] != 'missing sidecar' and item['kind'] != 'in place'
              and all(m['uid'] in visibility and inside(studio / m['original_path'], writable_homes)
                      for m in item['candidates']))
    return eligible, as_new


def relink(args, studio):
    from lib import project_inbox
    actor = args.executive
    if not actor:
        raise ValueError('relink needs --executive naming the bound actor, as printed in the receipt')
    project = project_inbox._project_home(studio, actor)
    source = studio / args.file
    if project is None or not inside(source, [project]):
        raise ValueError('relink destination is outside the actor writable home')
    from lib.held_paths import Holds
    relative, reason = Holds(studio, actor).of(source)  # a path an open operation holds is not user material while held
    if reason:
        raise ValueError(f'held {relative}: {reason}; nothing relinked')
    with index_surfaces.index_write_lock(studio):
        walker = project_inbox._tool('tropo-import-walker')
        walker._mint_mod_iw.set_studio_root(studio)
        if getattr(args, 'abandon_move', None):
            abandon(studio, project, walker, project_inbox._tool('tropo-rebuild-index').freshen_many,
                    actor, source, args.abandon_move)
            return
        # The check at filing (f01588146fda): a file this relink gives a new uid (--as-new) is a source like any other,
        # born with its state, date and basis, and named on a check line (independent review F1).
        from lib.project_check import Filing
        checking = Filing(studio, front(project / '.tropo-studio/.tropo-folder.md')['uid'], actor)
        minted = []
        _, receipt = apply(studio, project, walker, project_inbox._tool('tropo-rebuild-index').freshen_many,
                           actor=actor, writable_homes=[project], resolution=(source, args.uid), minted=minted,
                           source_fields=checking.fields)
        for _path, uid, _label in minted:
            checking.line(uid)
        checking.closing()
        receipt = receipt + list(checking.printed)  # with their own two-space prefix, as every route prints them
    print('\n'.join(receipt))


def abandon(studio, project, walker, freshen, actor, source, operation_id):
    journal = project / '.tropo-studio/move-journal.jsonl'
    operation = open_operations(journal).get(operation_id)
    if not operation or studio / operation['new'] != source:
        raise ValueError('no pending operation for this file and operation id')
    if any(not inside(studio / operation[key], [project]) for key in ('old', 'new') if key in operation):
        raise ValueError('abandon requires writable access to both homes')
    retained_authority = abandonment_authority(studio, project, operation)
    if not operation.get('folder') and not operation.get('copy'):
        if operation['uid'] not in visible(studio, actor, [{'uid': operation['uid']}]):
            raise ValueError('pending move is outside your access')
        record = import_pair.entry_path(studio, operation['uid'])
        if front(record).get('uid') != operation['uid']:
            raise ValueError('record identity changed; no data changed')
        # The source may have moved again. Retain its sole authority at its
        # actual location, so the next normal classification can find it.
        import_pair.patch_location(record, {'source_sidecar': str(retained_authority.relative_to(studio))}, link=walker._projection_link)
        if freshen({operation['uid']}, studio):
            raise ValueError('abandon index refresh pending')
    append(journal, {'id': operation_id, 'done': True, 'abandoned': True, 'actor': actor})
    print('Stopped the conflicted retry; original files and existing identity metadata were retained. Run ordinary activation to reclassify current locations.')


def abandonment_authority(studio, project, operation):
    source = studio / operation['new']
    record = import_pair.entry_path(studio, operation['uid'])
    if operation.get('folder') or operation.get('copy'):
        candidate = source / '.tropo-studio/.tropo-folder.md' if operation.get('folder') else sidecar(source)
        if candidate.exists() and front(candidate).get('uid') == operation['uid']:
            if front(record).get('uid') != operation['uid']:
                raise ValueError('the placed authority needs its projection repaired before abandonment')
        elif record.exists():
            raise ValueError('the record and authority disagree; no safe abandonment is available')
        return candidate
    candidates = {studio / operation['sidecar'], sidecar(source)}
    present = [p for p in candidates if p.exists()]
    if (len(present) != 1 or front(present[0]).get('uid') != operation['uid']
            or not inside(present[0], [project]) or front(record).get('uid') != operation['uid']):
        raise ValueError('the sole authority cannot be identified without a person; no safe abandonment is available')
    return present[0]


def finish_copy(studio, journal, operation, walker, freshen, writable_homes):
    path = studio / operation['new']
    if not inside(path, writable_homes):
        raise ValueError('copy journal is outside writable scope')
    guard(path, {operation['source_sha256']})
    companion = sidecar(path)
    existing = front(companion)
    # A copy's record that exists is used where it is. A missing one whose placed sidecar (the authority) names its
    # file is written there, so that claim stays true; else it is named as the pair writer names a new record: by
    # the switch, from the source file's name (slice 4, task f01566e2bc2a).
    record = import_pair.entry_path(studio, operation['uid'], title=import_pair.source_slug_title(path.name))
    if not record.exists() and existing.get('uid') == operation['uid']:
        claimed = import_pair.sidecar_entry_claim(companion, operation['uid'])
        if claimed is not None:
            record = record.parent / claimed
    if existing.get('uid') == operation['uid'] and not record.exists():
        # A process can die after placing our authoritative sidecar. Derive the
        # missing projection from it; do not overwrite edits to that authority.
        parents = memberships(existing)
        values = {key: existing[key] for key in import_pair.PAIR_KEYS if key in existing}
        values.update(parent=parents[0], work_project=operation['work'],
                      sidecar_source_path=existing['source_path'], source_path=operation['new'],
                      sidecar_ref=str(companion.relative_to(studio)), scope=walker.import_scope(None))
        metadata = import_pair.pair_metadata(**values)
        rendered = import_pair.render_entry(metadata, walker._pair_render_helpers()).encode()
        rendered = import_pair.location_bytes(rendered, {'member_of': parents})
        import_pair._place(import_pair._stage(record, rendered), record)
    placed = existing.get('uid') == operation['uid'] and front(record).get('uid') == operation['uid']
    if not placed:
        if operation.get('carried_sidecar'):
            guard(companion, {digest(operation['carried_sidecar'].encode())})
        elif companion.exists() or record.exists():
            raise ValueError('copy retry conflict: destination gained an identity; retained without overwrite')
    parent, action = walker._ensure_import_folder(studio, path.parent, owner=operation['actor'])
    if not placed:
        revision = {'revision_state': operation['revision_state']} if operation.get('revision_state') else {}
        if operation.get('check'):
            revision['source_fields'] = lambda _path, _uid: dict(operation['check'])
        walker._create_import_pair(studio, path, companion, parent, action,
                                   owner=operation['actor'], executive=operation['actor'],
                                   work_project=operation['work'], uid=operation['uid'], relations=operation['relations'],
                                   **revision)
    if freshen({operation['uid'], parent}, studio):
        raise ValueError('copy index refresh pending')
    append(journal, {'id': operation['id'], 'done': True})
