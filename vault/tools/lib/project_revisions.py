"""Explicit decisions over already-filed revision candidates (f015d52162cf, slice A).

The module entry point owns the index lock. Intake classification and CLI dispatch
are deliberately separate. Journal-owned staging links prove placement ownership;
equal bytes alone never establish ownership of a taken name.
"""
from datetime import datetime
import hashlib
import os
from pathlib import Path
import uuid

from lib import import_apply, import_pair, index_surfaces, pair_move
from lib import project_milestones as milestones
from lib.held_paths import held_paths
from lib.project_inbox import _tool

JOURNAL_NAME = 'revision-journal.jsonl'


def _digest(path):
    return hashlib.sha256(milestones._read_stable(path)).hexdigest()


def _fault(point):
    """Named interruption boundaries for synthetic recovery tests."""


def _working_changed(root, source, journal):
    # Once a copy or swap has happened, a third digest is the person's new
    # work. Do not restore bytes or silently release this operation's holds.
    # Slice A has no abandon command: this condition requires explicit recovery
    # review, and retry is supported only once a journaled digest is present.
    return ValueError(f'working file changed: {source.relative_to(root)}; '
                      f'revision remains open at {journal.relative_to(root)}; '
                      'a third digest needs explicit recovery review, not automatic repair')


def _operations(journal):
    try:
        return pair_move.open_operations(journal)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError('revision journal is unreadable; nothing changed') from exc


def open_targets(project_home, studio, actor=None):
    """Paths reserved by open revision decisions, shared with every intake door."""
    from lib.held_paths import Unreadable, owned
    held = {}
    home, studio = Path(project_home), Path(studio)
    journal = home / '.tropo-studio' / JOURNAL_NAME
    try:
        operations = _operations(journal)
    except (ValueError, AttributeError) as exc:
        raise Unreadable(f'revision journal unreadable at {journal}; nothing in this project was filed') from exc
    for op in operations.values():
        if not isinstance(op.get('target'), str) or not isinstance(op.get('uid'), str):
            raise Unreadable(f'revision journal has an incomplete reservation at {journal}; nothing was filed')
        if op['id'] in owned():
            continue
        for key in ('working_path', 'candidate_path', 'target', 'returned'):
            if op.get(key):
                held[op[key]] = 'an interrupted revision is waiting for its retry'
                path = Path(studio) / op[key]
                if (not path.is_relative_to(home) or path.parent.resolve() != path.parent
                        or '..' in Path(op[key]).parts or Path(op[key]).is_absolute()):
                    raise Unreadable(f'revision journal has a path outside its project at {journal}; nothing was filed')
                for staging in milestones._named(path.parent, '.' + path.name + '.'):
                    held[staging.relative_to(studio).as_posix()] = held[op[key]]
                for staging in milestones._staged(path, op['uid']):
                    held[staging.relative_to(studio).as_posix()] = held[op[key]]
        for staging in milestones._staged(Path(studio) / op['target'], op['uid']):
            held[staging.relative_to(studio).as_posix()] = 'an interrupted revision is waiting for its retry'
    return held


def _next_name(folder, stem, suffix, *, reserved=()):
    number = 1
    while True:
        path = folder / (stem + (f' ({number})' if number > 1 else '') + suffix)
        companion = path.parent / '.tropo-studio' / (path.name + '.tropo.md')
        if path not in reserved and not os.path.lexists(path) and not os.path.lexists(companion):
            return path
        number += 1


def _narrower(root, working, candidate):
    from lib.viewer_projection import SourceGraphSource, ViewerProjection
    projection = ViewerProjection.from_repo_root(root, graph=SourceGraphSource(root))
    left, right = projection._segment_of(working['uid']), projection._segment_of(candidate['uid'])
    if right == projection._os_segment or left == right:
        return False
    if left == projection._os_segment:
        return True
    if projection._standalone_root is None:
        result = projection._reach(left, right)
        if not result.ok:
            raise ValueError('audience could not be verified; nothing changed')
        return not result.value
    # Resident-only Studios have no group authority. Equal scope and owner have
    # the same readers; the public OS segment is readable by every resident.
    if right == projection._os_segment:
        return False
    return left != right or working.get('owner') != candidate.get('owner')


def _check(root, uid, actor, slug, index, cli):
    prepared = milestones._prepare(root, uid, 'revision', actor, slug, index, cli.require_writable)
    return prepared


def _state(root, sidecar, uid, state, freshen):
    # Same pair patch helper used by cleanup; neither stamps nor authored fields change.
    import_pair.patch_location(sidecar, {'revision_state': state})
    import_pair.patch_location(import_pair.entry_path(root, uid), {'revision_state': state})
    freshen(root, uid)


def decide(root, verb, uid, *, candidate_uid=None, slug=None, confirm_audience=False):
    """Make or decline a decision under the normal actor/home rule and index lock."""
    root = Path(root).resolve()
    cli = _tool('tropo-project')
    with index_surfaces.index_write_lock(root):
        index = _tool('81e168d6').source_index(root)
        actor, slug = cli.actor_identity(root, slug, index)
        if verb == 'decline':
            prepared = _check(root, uid, actor, slug, index, cli)
            source, sidecar, front = prepared[1:4]
            # The sidecar is authority. A decline whose record/index write was
            # interrupted is safely repeatable after rechecking authorization.
            if front.get('revision_state') not in ('candidate', 'declined') or not any(
                    r.get('rel') == 'revises' for r in front.get('relations', [])):
                raise ValueError('not a waiting revision candidate')
            home = root / index[prepared[5]]['original_path']
            if source.relative_to(root).as_posix() in {**held_paths(home, root, slug), **open_targets(home, root)}:
                raise ValueError('the candidate is held by an interrupted operation')
            _state(root, sidecar, uid, 'declined', cli._freshen)
            return dict(uid=uid, revision_state='declined', persistence='uncommitted')
        if verb != 'current':
            raise ValueError('expected current or decline')
        return _current(root, uid, candidate_uid, actor, slug, index, cli, confirm_audience)


def _current(root, uid, candidate_uid, actor, slug, index, cli, confirm_audience):
    prepared = _check(root, uid, actor, slug, index, cli)
    _, source, companion, front, working, project, _, scope, *_ = prepared
    home = root / index[project]['original_path']
    journal = home / '.tropo-studio' / JOURNAL_NAME
    operations = _operations(journal)
    operation = next((op for op in operations.values() if
                      (op.get('source_uid'), op.get('candidate_uid')) == (uid, candidate_uid)), None)
    milestones._visible(root, [uid, candidate_uid], actor)
    candidate = index.get(candidate_uid) or {}
    returned_source, returned_companion, returned_front = milestones._pair(root, candidate_uid, candidate)
    if milestones._project_of(root, candidate['original_path'], pair_move.memberships(candidate), index) != project:
        raise ValueError('candidate is in another project')
    if working.get('version_role') or front.get('version_role') or any(
            r.get('rel') == 'revises' for r in front.get('relations', [])):
        raise ValueError('a milestone, version or candidate is not a working file')
    if not any(r.get('rel') == 'revises' and r.get('to') == uid for r in returned_front.get('relations', [])):
        raise ValueError('candidate does not revise this working file')
    if returned_front.get('revision_state') != 'candidate' and not (
            operation and returned_front.get('revision_state') == 'chosen'):
        raise ValueError('candidate is already chosen or declined')
    if _narrower(root, working, candidate) and not confirm_audience:
        raise ValueError('choosing would show the candidate content to the working file readers; confirm audience')
    own_paths = {operation.get(key) for key in ('working_path', 'candidate_path', 'target', 'returned')} if operation else set()
    # The shared source may register this module after slice B. Its own hold is
    # exempt, but milestone/other providers at the same path remain binding.
    from lib import held_paths as hold_module
    external_holds = {}
    for provider in hold_module._sources():
        if provider is not open_targets:
            external_holds.update(provider(home, root, slug))
    for op in operations.values():
        if operation is None or op['id'] != operation['id']:
            external_holds.update({op[key]: 'another revision holds this path' for key in
                                  ('working_path', 'candidate_path', 'target', 'returned') if op.get(key)})
    paths = {source.relative_to(root).as_posix(), returned_source.relative_to(root).as_posix()} | own_paths
    if any(path in external_holds for path in paths):
        raise ValueError('path is held by another operation')
    walker = _tool('tropo-import-walker')
    walker._mint_mod_iw.set_studio_root(root)
    resumed = operation is not None
    journal_created = not os.path.lexists(journal)
    if operation is not None:
        if _digest(source) not in (operation['source_sha256'], operation['candidate_sha256']):
            raise _working_changed(root, source, journal)
        if _digest(returned_source) != operation['candidate_sha256']:
            raise ValueError('candidate changed since the decision')
    if operation is None:
        keeping = home if source.is_relative_to(home / '01-inbox') else source.parent
        stamp = datetime.now().strftime('%Y-%m-%d %H%M')
        reserved = {root / path for path in external_holds}
        version = _next_name(keeping, source.stem + ' — before ' + stamp, source.suffix, reserved=reserved)
        returned = _next_name(keeping, returned_source.stem + ' — returned ' + stamp, returned_source.suffix,
                              reserved=reserved | {version})
        folder_uid = str(milestones._front(keeping / '.tropo-studio' / import_pair.MARKER_NAME).get('uid') or '')
        if not folder_uid:
            raise ValueError('keeping place has no folder record; nothing changed')
        operation = dict(id=uuid.uuid4().hex, source_uid=uid, candidate_uid=candidate_uid,
                         uid=walker.generate_uid(), source_sha256=_digest(source),
                         candidate_sha256=_digest(returned_source), target=version.relative_to(root).as_posix(),
                         returned=returned.relative_to(root).as_posix(), working_path=working['original_path'],
                         candidate_path=candidate['original_path'], old_folder=pair_move.memberships(returned_front)[0])
        pair_move.append(journal, operation)
    version = root / operation['target']
    returned = root / operation['returned']
    for path in (version, returned):
        if not path.is_relative_to(home) or path.parent.resolve() != path.parent:
            raise ValueError('journaled destination is outside the project')
    version_companion = version.parent / '.tropo-studio' / (version.name + '.tropo.md')
    try:
        if os.path.lexists(version_companion) and milestones._front(version_companion).get('uid') != operation['uid']:
            raise ValueError('version companion belongs to another file')
        staged = milestones._staged(version, operation['uid'])
        if os.path.lexists(version):
            if not milestones._installed_by(version, staged, operation['source_sha256']):
                raise ValueError('version name belongs to another file')
        else:
            if _digest(source) != operation['source_sha256']:
                raise ValueError(f'working file changed: {source.relative_to(root)}')
            milestones._copy(version, source.read_bytes(), operation, withdraw=lambda: None,
                             taken=lambda p: ValueError('version name was taken; retry required'))
    except BaseException:
        staged = milestones._staged(version, operation['uid'])
        if not resumed and not (os.path.lexists(version) and
                                milestones._installed_by(version, staged, operation['source_sha256'])):
            # No byte owned by this choice reached its final name. Withdraw the
            # new reservation, leaving a concurrently arrived stranger alone.
            milestones._withdraw(journal, journal_created, operation)
            import_pair._discard(staged)
        raise
    folder_uid = str(milestones._front(version.parent / '.tropo-studio' / import_pair.MARKER_NAME)['uid'])
    milestones.preserve_pair(root, version, operation, front, project, folder_uid, scope, slug,
                             walker, cli._freshen, role='version')
    _fault('version')
    current_digest = _digest(source)
    if current_digest == operation['source_sha256']:
        data = milestones._read_stable(returned_source)
        if hashlib.sha256(data).hexdigest() != operation['candidate_sha256']:
            raise ValueError('candidate changed since the decision')
        import_pair._discard(milestones._staged(source, operation['uid']))
        staged_swap = import_pair._stage(source.with_name(f"{source.name}.{operation['uid']}"), data)
        if _digest(source) != operation['source_sha256']:
            import_pair._discard([staged_swap])
            raise _working_changed(root, source, journal)
        os.replace(staged_swap, source)
    elif current_digest != operation['candidate_sha256']:
        raise _working_changed(root, source, journal)
    if _digest(source) != operation['candidate_sha256']:
        raise ValueError('working file does not hold chosen bytes')
    _fault('swap')
    import_apply.refresh_source(root, source, walker,
        lambda uids, studio: _tool('tropo-rebuild-index').freshen_many(list(uids), studio), actor=slug)
    _state(root, returned_companion, candidate_uid, 'chosen', cli._freshen)
    _fault('chosen')
    _move(root, returned_source, returned_companion, returned, candidate_uid, project, folder_uid,
          operation, walker, cli)
    for working_path in {source, root / operation['working_path']}:
        import_pair._discard(milestones._staged(working_path, operation['uid']))
    pair_move.append(journal, {'id': operation['id'], 'done': True})
    import_pair._discard(milestones._staged(version, operation['uid']))
    return dict(uid=uid, working=source.relative_to(root).as_posix(),
                version=operation['target'], version_uid=operation['uid'],
                content_sha256=operation['source_sha256'], candidate=operation['returned'],
                revision_state='chosen', persistence='uncommitted',
                note='Any edits made meanwhile are kept in the preserved version.')


def _move(root, source, companion, target, uid, project, folder_uid, operation, walker, cli):
    target_companion = target.parent / '.tropo-studio' / (target.name + '.tropo.md')
    if source != target:
        if os.path.lexists(target):
            if not os.path.samefile(source, target):
                raise ValueError('returned name belongs to another file')
        else:
            os.link(source, target)
        if os.path.lexists(target_companion):
            if milestones._front(target_companion).get('uid') != uid:
                raise ValueError('returned companion belongs to another file')
        else:
            # Exclusive placement, with a separate companion inode: old metadata
            # remains readable until the target record has been refreshed.
            staged = import_pair._stage(target_companion, companion.read_bytes())
            try:
                os.link(staged, target_companion)
            finally:
                import_pair._discard([staged])
    _fault('move')
    relative = target.relative_to(root).as_posix()
    common = dict(original_path=relative, source_filename=target.name,
                  member_of=list(dict.fromkeys([folder_uid, project])))
    import_pair.patch_location(target_companion, dict(common, source_path='../' + target.name))
    import_pair.patch_location(import_pair.entry_path(root, uid), dict(common, source_path=relative,
        source_sidecar=target_companion.relative_to(root).as_posix()), link=walker._projection_link)
    cli._freshen(root, uid)
    _fault('move-record')
    if source != target:
        source.unlink()
        companion.unlink()
    # A crash after the record moved may make the retry start at target. The
    # old link still belongs to this operation only while its inode matches.
    old = root / operation['candidate_path']
    old_companion = old.parent / '.tropo-studio' / (old.name + '.tropo.md')
    if old != target and os.path.lexists(old):
        if not os.path.samefile(old, target):
            raise ValueError('old candidate path now belongs to another file')
        if old_companion.exists() and milestones._front(old_companion).get('uid') != uid:
            raise ValueError('old candidate companion now belongs to another file')
        old.unlink()
    if old != target and old_companion.exists():
        old_front = milestones._front(old_companion)
        if old_front.get('uid') != uid or old_front.get('original_path') != operation['candidate_path']:
            raise ValueError('old candidate companion now belongs to another file')
        old_companion.unlink()
    for folder in {operation['old_folder'], folder_uid}:
        import_pair.rebuild_members(root, folder, walker._build_mirror_members_section(root, folder),
            modified=walker.now_date(), modified_by='revision', helpers=walker._pair_render_helpers())
        cli._freshen(root, folder)
