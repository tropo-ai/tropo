"""One selected project home; no whole-Studio reconciliation."""
from __future__ import annotations

import contextlib
import hashlib
import io
import os
from pathlib import Path
import re
import shlex

import yaml

from lib import governed_path, import_pair
from lib.project_inbox import _tool
from lib.pruning_contract import parse_markdown_bytes
from lib.viewer_projection import Viewer
from lib.work_graph import require_editable_work_source


def front(path):
    return parse_markdown_bytes(path.read_bytes()).frontmatter


def fault(point):
    if os.environ.get('TROPO_PROJECT_FAULT') == point:
        raise RuntimeError('interrupted project operation: ' + point)


#: A home folder named from the title is capped (task f015783af23a): the board
#: path projects/<name>/<name>-board.md carries the name twice, and a Studio
#: extracted under Downloads on Windows has about 199 units for it. 60 leaves
#: room for the files people drop in the inbox. A typed --slug and an existing
#: home are never changed.
HOME_NAME_MAX = 60
HOME_NAME_DIGEST = 8


def title_home_name(title):
    """The home folder name a title gives a new project, capped to HOME_NAME_MAX.

    A capped name keeps the title's start and ends in a digest of the full
    title, so two long titles that start alike get different homes. A name
    that is still taken is refused by check_home, which asks for --slug.
    """
    name = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
    if len(name) <= HOME_NAME_MAX:
        return name
    digest = hashlib.sha256(title.encode('utf-8')).hexdigest()[:HOME_NAME_DIGEST]
    return name[:HOME_NAME_MAX - HOME_NAME_DIGEST - 1].rstrip('-') + '-' + digest


def home_path(root, title, slug=None):
    name = slug if slug is not None else title_home_name(title)
    if not name or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name):
        raise ValueError('supply --slug with a nonempty lowercase name separated by hyphens')
    home = root / 'projects' / name
    if home.resolve() != home:
        raise ValueError('project home must not traverse a symlink')
    return home


def marker_path(home):
    return home / '.tropo-studio/.tropo-folder.md'


def check_home(home, uid=None, *, fixed=False):
    if home.exists():
        marker = marker_path(home)
        if not uid or not marker.is_file() or marker.resolve() != marker or front(marker).get('uid') != uid:
            if fixed:
                raise ValueError('the recorded project home is occupied by another identity; restore its matching '
                                 'folder marker or repair the record original_path after verifying its real home. '
                                 '--slug does not relocate an already homed project; nothing changed')
            raise ValueError('project slug is occupied; choose another with --slug (nothing changed)')


def freshen(root, uids, replacements=None, create=False):
    with contextlib.redirect_stdout(io.StringIO()):
        code = _tool('tropo-rebuild-index').freshen_many(
            list(uids), root, source_replacements=replacements,
            require_absent_sources=tuple(replacements) if create else None)
    if code:
        raise ValueError('project index refresh pending; repeat the same command')


def write_marker(home, uid, title, parents, root):
    marker = marker_path(home)
    if marker.exists():
        if front(marker).get('uid') != uid:
            raise ValueError('project marker has another identity')
        return
    marker.parent.mkdir(parents=True, exist_ok=True)
    data = dict(uid=uid, type='project', title=title, member_of=parents,
                original_path=str(home.relative_to(root)), state='active', status='active')
    import_pair._place(import_pair._stage(marker, ('---\n' + yaml.safe_dump(data, sort_keys=False) + '---\n').encode()), marker)


def ensure_inbox(root, home, actor):
    inbox = home / '01-inbox'
    if inbox.resolve() != inbox:
        raise ValueError('project inbox must not traverse a symlink')
    inbox.mkdir(exist_ok=True)
    walker = _tool('tropo-import-walker')
    walker._mint_mod_iw.set_studio_root(root)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        uid, _ = walker._ensure_import_folder(root, inbox, owner=actor)
    freshen(root, [uid])
    return uid


def move_preflight(root, old, home, actor, author, projection, index):
    """Prove the carried identities before renaming the selected tree."""
    from lib import pair_move
    tree = old if old.exists() else home
    carried = []
    seen = set()
    for path in tree.rglob('*'):
        if path.is_symlink():
            raise ValueError('selected project contains a linked path; nothing moved')
        if path.is_file() and (path.name == '.tropo-folder.md' or path.name.endswith('.tropo.md')):
            meta = front(path)
            if meta.get('uid'):
                if meta['uid'] in seen:
                    raise ValueError('selected project has a duplicate carried identity; restore its single authoritative path before adoption')
                seen.add(meta['uid'])
                carried.append(meta)
                canonical = governed_path.resolve_governed_path(meta['uid'], root)
                if not canonical or not canonical.stat().st_mode & 0o222:
                    raise ValueError('selected project has an unavailable writable record')
                original = root / str(meta.get('original_path') or '')
                if not pair_move.inside(original, [old, home]):
                    raise ValueError('selected project carries an identity outside its writable homes')
                physical = (path.parent.parent if path.name == '.tropo-folder.md'
                            else path.parent.parent / path.name.removesuffix('.tropo.md'))
                relative = physical.relative_to(tree)
                if original not in {old / relative, home / relative}:
                    raise ValueError('selected project metadata does not bind its carried original')
                if path.name != '.tropo-folder.md':
                    parent_marker = marker_path(path.parent.parent)
                    parent_uid = front(parent_marker).get('uid') if parent_marker.is_file() else None
                    parents = pair_move.memberships(meta)
                    if not parent_uid or not parents or parents[0] != parent_uid:
                        raise ValueError('selected project pair has a primary home outside its carried folder')
    selected = {m['uid'] for m in carried}
    # Include authoritative records whose companion is missing, and freshly
    # imported records not yet in SQLite. Neither visibility nor repair relies
    # on a stale derived row; sources remain the authority.
    selected.update(uid for uid, row in index.items()
                    if row.get('original_path') and pair_move.inside(root / row['original_path'], [old, home]))
    readable = projection.filter_visible_uids(selected, Viewer(actor))
    if not readable.ok or selected - set(readable.value):
        raise ValueError('selected project contains unavailable context; nothing moved')
    try:
        freshen(root, sorted(selected))
    except Exception as exc:
        command = 'python3 vault/tools/tropo-rebuild-index.py --only ' + shlex.quote(front(marker_path(tree))['uid'])
        raise ValueError('targeted selected-source index refresh was refused; no folder moved. '
                         'Run ' + command + ' --vault-path ' + shlex.quote(str(root)) +
                         ' for the index diagnostic and follow its recovery instruction; '
                         'adoption will not run a full rebuild') from exc
    walker = _tool('tropo-import-walker')
    walker._mint_mod_iw.set_studio_root(root)
    plan, _ = pair_move.classify(root, tree, walker, writable_homes=[old, home],
                                 visible_uids=pair_move.visible(root, actor, pair_move.indexed_pairs(root)))
    problems = []
    planned_paths = {item['path'] for item in plan}
    for uid in selected:
        row = index.get(uid, {})
        if row.get('type') != 'external-artifact' or not row.get('original_path'):
            continue
        original = root / row['original_path']
        physical = tree / original.relative_to(old) if original.is_relative_to(old) else original
        if physical.is_file() and physical not in planned_paths:
            problems.append(str(physical.relative_to(root)) + ': governed original is excluded by intake rules; '
                            'remove its ignore rule or restore its governed path before retrying adopt')
    for item in plan:
        path, kind = item['path'], item['kind']
        if kind in {'in place', 'new'} or (kind == 'moved' and pair_move.sidecar(path).is_file()):
            continue
        relative = str(path.relative_to(root))
        if kind == 'missing sidecar':
            remedy = ('restore the existing companion ' + str(pair_move.sidecar(path).relative_to(root)) +
                      ' from backup (keep its UID; do not mint a replacement), then retry adopt')
        elif kind == 'copy' and not pair_move.sidecar(path).exists():
            remedy = ('explicitly govern this copy first: python3 vault/tools/tropo-import-walker.py '
                      '--studio-root ' + shlex.quote(str(root)) + ' create-sidecar --source ' +
                      shlex.quote(str(path)) + ' --executive ' + shlex.quote(author) + '; then retry adopt')
        else:
            remedy = 'restore the matching original and companion at this path, or move the ungoverned duplicate outside the selected folder while retaining its bytes, then retry adopt'
        problems.append(relative + ': ' + kind + '; ' + remedy)
    if problems:
        raise ValueError('project was not moved. Resolve selected files:\n' + '\n'.join(problems))


def require_resume_home(root, old, home, uid):
    if old.is_dir() or home.is_dir():
        return
    candidates = []
    for marker in (root / 'projects').glob('*/.tropo-studio/.tropo-folder.md'):
        if marker.resolve() == marker and front(marker).get('uid') == uid:
            candidates.append(marker.parent.parent.name)
    if len(candidates) > 1:
        raise ValueError('multiple homes carry this project identity; preserve them and restore a single authoritative home before retrying')
    remedy = ('; resume with ' + ' or '.join('adopt ' + uid + ' --slug ' + shlex.quote(name)
                                           for name in candidates)) if candidates else '; restore the selected folder before retrying'
    raise ValueError('neither the legacy folder nor the requested home exists; nothing changed' + remedy)


def receipt(root, uid, home, inbox, renderer, changed, *, render=True):
    from lib.project_bring import NAMED_MEANS
    return dict(project=uid, home=str(home.relative_to(root)), inbox=inbox,
                board=renderer.render_local_board(root, uid, apply=render), changed=changed,
                persistence='uncommitted',
                next='Bring in the files the person already has for it: python3 vault/tools/tropo-project.py bring '
                     + uid + ' --named <file> for each file they named (filed now), or --inferred <path> to '
                     'preview files you found, then --confirm <token> <path>... once they say yes. '
                     + NAMED_MEANS + ' '
                     'Intake also runs on the next activation of an agent appointed to this project. '
                     'Appointment is optional: add this project UID to the selected agent record member_of binding.')


def matches(root, title, actor, renderer, index):
    search = _tool('tropo-vault-search')
    search.VAULT_ROOT, search.INDEX_PATH, search.FILES_DIR = root, root / 'vault/00-index.jsonl', root / 'vault/files'
    # Search scores all record types: cap only after filtering to projects,
    # otherwise common words in capsules can crowd out an exact title.
    hits = search.search(title, limit=2**63 - 1)
    candidates = [r for r in hits if r.get('type') == 'project' and r['uid'] in index
                  and all(word in str(r['title']).casefold() for word in title.casefold().split())]
    visible = []
    for row in candidates:
        try:
            _, projection = renderer.project_visibility(root, row['uid'], index)
            result = projection.filter_visible_uids([row['uid']], Viewer(actor))
            if result.ok and row['uid'] in result.value:
                visible.append(row)
        except ValueError:
            continue
    return visible


#: What `new` says first, in its help and on its receipt (f015ea409aa1): a plain agent creates a project from the
#: tool's help alone and never opens Start a Project, so the step it would miss is named where it cannot miss it.
NEW_SETUP = ('Then finish the setup, Start a Project Step 3 (vault/playbooks/57a87001.md): check for an existing '
             'charter and to-do list before creating either, then write the charter and give the project its to-do '
             'list.')


def new_project(root, title, parent, slug, distinct, actor, author, renderer, index):
    """`new`: the project, or the matches that stand in its way. A receipt for a project leads with the setup step;
    `adopt` and a list of matches say what they always said."""
    result = _new_project(root, title, parent, slug, distinct, actor, author, renderer, index)
    if result.get('next'):
        result['next'] = NEW_SETUP + ' ' + result['next']
    return result


def _new_project(root, title, parent, slug, distinct, actor, author, renderer, index):
    if not title.strip():
        raise ValueError('project name must not be blank')
    candidates = matches(root, title, actor, renderer, index)
    if candidates and not distinct:
        exact = [row for row in candidates if str(row['title']).casefold() == title.casefold()]
        if len(exact) == 1:
            uid = exact[0]['uid']
            current = index[uid].get('original_path', '')
            if current.startswith('projects/'):
                home = renderer.local_home(root, index[uid])
                inbox = marker_path(home / '01-inbox') if home else None
                if (inbox and inbox.is_file() and inbox.resolve() == inbox
                        and (home / (home.name + '-board.md')).is_file()):
                    return receipt(root, uid, home, front(inbox)['uid'], renderer, False, render=False)
                return adopt_project(root, uid, None, actor, author, renderer, index)
        return dict(changed=False, matches=[dict(project=r['uid'], title=r['title'],
                    command='python3 vault/tools/tropo-project.py adopt ' + shlex.quote(r['uid']))
                    for r in (exact or candidates)])
    home = home_path(root, title, slug)
    check_home(home)
    mint = _tool('tropo-mint-id')
    if parent is None:
        parent, refusal = mint._resolve_inbox_project(root)
        if not parent:
            raise ValueError('supply --member-of for the project parent: ' + str(refusal))
    if parent not in index or index[parent].get('type') != 'project':
        raise ValueError('project parent is unavailable')
    _, projection = renderer.project_visibility(root, parent, index)
    readable = projection.filter_visible_uids([parent], Viewer(actor))
    if not readable.ok or parent not in readable.value:
        raise ValueError('project parent is unavailable')
    prepared = mint.prepare_birth('project', title=title, author=author, studio_root=root,
                                  fill={'member_of': [parent]})
    # Before anything is written: an actor the access authority does not know cannot see the project it is about to
    # create, and the refusal after the write used to leave a half-made project behind (f01516ae26fd).
    # The same input the projection builds for this record once it is indexed (SourceGraphSource.record): the scope the
    # record DECLARES (the project template may stamp one) and the synthesized path, not the path it will sit at.
    declared = parse_markdown_bytes(prepared.text.encode()).frontmatter.get('extraction_scope')
    segment = projection.segment_of_new_record(
        {'uid': prepared.uid, 'extraction_scope': declared or None, 'path': f'vault/files/{prepared.uid}.md'}, root)
    seen = projection.visible_segments(Viewer(actor)) if segment is not None else None
    if seen is not None and seen.ok and segment not in seen.value:
        raise ValueError('the new project would be unavailable to this actor, so nothing was written: the access '
                         f'authority does not give {actor} the segment the project is born into')
    # Dev-spec f0152774be54 AC3: the project is born with its decision list, a list of kind decisions that is a
    # member of it, and names that list in its `decision_list` field. One transaction births both, so a project never
    # exists without the field naming its list, and the field never names a list that does not exist.
    from lib import project_decisions
    project_text, decisions = project_decisions.prepare_with_new_list(root, prepared.uid, prepared.text, author=author)
    freshen(root, [prepared.uid, decisions.uid],
            {prepared.path: project_text.encode(), decisions.path: decisions.text.encode()}, create=True)
    project_decisions.create_data_file(root, decisions.uid)
    index = renderer.source_index(root)
    result = adopt_project(root, prepared.uid, home.name, actor, author, renderer, index)
    result['decision_list'] = decisions.uid
    return result


def adopt_project(root, uid, slug, actor, author, renderer, index):
    record = index[uid]
    path = governed_path.resolve_governed_path(uid, root)
    try:
        _, projection = renderer.project_visibility(root, uid, index)
        visible = projection.filter_visible_uids([uid], Viewer(actor))
    except Exception as exc:
        raise ValueError('project is unavailable to this actor') from exc
    if not visible.ok or uid not in visible.value:
        raise ValueError('project is unavailable to this actor')
    require_editable_work_source(record, path, root)
    if not path.stat().st_mode & 0o222:
        raise ValueError('project record is read-only')
    old_rel = record.get('original_path')
    if old_rel and not (old_rel.startswith('projects/') or old_rel.startswith('04-external-work/')):
        raise ValueError('only record-only or local legacy folder projects can be adopted')
    home = (root / old_rel) if old_rel and old_rel.startswith('projects/') else home_path(root, record['title'], slug)
    if home.resolve() != home:
        raise ValueError('project home must not traverse a symlink')
    check_home(home, uid, fixed=bool(old_rel and old_rel.startswith('projects/')))
    changed = not home.exists() or old_rel != str(home.relative_to(root))
    moves = []
    if old_rel and old_rel.startswith('04-external-work/'):
        old = root / old_rel
        if old.resolve() != old:
            raise ValueError('legacy home must not traverse a symlink')
        require_resume_home(root, old, home, uid)
        move_preflight(root, old, home, actor, author, projection, index)
        if old.exists():
            if home.exists():
                raise ValueError('both legacy and destination homes exist; preserve both for repair')
            if front(marker_path(old)).get('uid') != uid:
                raise ValueError('legacy marker does not identify selected project')
            home.parent.mkdir(parents=True, exist_ok=True)
            old.rename(home)
        # Rename carries the sole marker, including all originals and journals.
        fault('after-marker')
        walker = _tool('tropo-import-walker')
        walker._mint_mod_iw.set_studio_root(root)
        from lib import pair_move
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            _, moves = pair_move.apply(root, home, walker, _tool('tropo-rebuild-index').freshen_many,
                                       actor=actor, writable_homes=[old, home])
        if any(message.startswith('Pending ') for message in moves):
            raise ValueError('selected project move is pending; preserve the home and retry after resolving its pairs')
    else:
        write_marker(home, uid, record['title'], record.get('member_of', []), root)
        fault('after-marker')
    inbox = ensure_inbox(root, home, author)
    fault('before-record')
    updates = {'original_path': str(home.relative_to(root))}
    if old_rel and old_rel.startswith('04-external-work/') and record.get('folder_marker_path'):
        updates['folder_marker_path'] = str(marker_path(home).relative_to(root))
    if front(path).get('original_path') != updates['original_path']:
        updates['modified'] = _tool('tropo-import-walker').now_date()
        import_pair.patch_location(path, updates)
    import_pair.patch_location(marker_path(home), {'original_path': str(home.relative_to(root))})
    freshen(root, [uid])
    result = receipt(root, uid, home, inbox, renderer, changed)
    result['moves'] = moves
    return result
