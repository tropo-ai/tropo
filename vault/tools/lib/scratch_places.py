"""Which places on disk are an agent's scratch: the one reader both callers share (f0158eb7bc6f).

PURE AT EVERY DEPTH, by ruling (Argus A196, event 1512, condition 3). It lists a few folders
and reads small files git itself writes (<repo>/.git/worktrees/<id>/gitdir and HEAD). It
starts no child process, loads no module by path, opens no index, walks no tree and measures
no size. That is what lets tropo-lineage.py retire call capture_receipt() BEFORE its append,
where nothing outward may be reached (test_lineage.py, talos-t46's guard, which reads this
file too). tropo-scratch.py calls places() and adds state (clean, on origin, size) on top.

A list of places is not a state census (Argus A196, condition 1): the receipt says what it
measured and what it did not, and names the tool that measures the rest.
"""
import hashlib
import json
import os
import re
from pathlib import Path

NOT_MEASURED = ['size', 'clean_or_dirty', 'on_origin']
STATE_FROM = 'python3 vault/tools/tropo-scratch.py --agent {slug}'


WORD = r'(^|[/._-])%s([/._-]|$)'
#: A generation tag as a whole word, never a version: in `v1.101-candidate` the `v1` is
#: followed by `.<digit>`, which makes it a version (Argus A196's gate, C1).
TAG = r'(?:^|[/._-])([a-z]+\d+)(?!\.\d)(?=[/._-]|$)'


def _lineage_tags(path):
    """The generation tags born in one lineage file, lowercased (t93, g146)."""
    tags = set()
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            gen = str(row.get('gen') or '') if isinstance(row, dict) else ''
            if row.get('t') == 'born' and re.match(r'[A-Za-z]+\d+$', gen):
                tags.add(gen.lower())
    return tags


def crew_generations(studio):
    """{slug: {generation tags}} for every agent with a lineage in this Studio."""
    agents = Path(studio) / 'agents'
    out = {}
    if agents.is_dir():
        for name in sorted(os.listdir(agents)):
            lineage = agents / name / 'lineage.jsonl'
            if lineage.is_file():
                out[name.lower()] = _lineage_tags(lineage)
    return out


def _near(path, parent, studio_name):
    """The part of a path that can name an agent. Below the Studio's parent (and not inside
    the Studio's own folder): the last two segments of the relative path, so a hidden folder
    counts (.talos-t83/base, .crew/talos-wt). Anywhere else: the folder's own name only. The
    folders a place merely sits in never count: `tropo-studios` must not make everything
    Tropo's (Argus A196, C3), and neither may a temp or session folder above a worktree."""
    path, parent = os.path.normpath(str(path)), os.path.normpath(str(parent))
    if path.startswith(parent + os.sep):
        parts = os.path.relpath(path, parent).split(os.sep)
        if parts and parts[0] == studio_name:
            parts = parts[1:]
        return '/'.join(parts[-2:])
    return os.path.basename(path)


def names_agent(path, branch, slug, crew, parent='', studio_name=''):
    """Is this worktree the agent's? `crew` is crew_generations(studio). Argus A196, C1-C3:

    1. The agent's own name, as a whole word, near the end of the path or in the branch.
    2. Otherwise another agent's name there makes the place that agent's.
    3. Otherwise a generation tag in the folder's own name or the branch counts only when
       this agent's lineage holds it and no other lineage does (Metis and Stratus share G,
       Talos and Tropo share T), and never when it is a version (v1.101). Anywhere else in
       a full path a tag collides with hex segments of session ids (`-a205-` in a uuid)."""
    slug = slug.lower()
    near = f'{_near(path, parent, studio_name)}\n{branch or ""}'.lower()
    if re.search(WORD % re.escape(slug), near, re.M):
        return True
    if any(re.search(WORD % re.escape(other), near, re.M) for other in crew if other != slug):
        return False
    own = crew.get(slug, set())
    others = set()
    for other, tags in crew.items():
        if other != slug:
            others |= tags
    where = f'{os.path.basename(os.path.normpath(str(path)))}\n{branch or ""}'.lower()
    return any(tag in own and tag not in others for tag in re.findall(TAG, where, re.M))


def _read(path, limit=4096):
    """A small file's text, stripped; None when it does not exist. Any other failure raises:
    a registration that cannot be read must never read as one that is not there (C5)."""
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as fh:
            return fh.read(limit).strip()
    except FileNotFoundError:
        return None


def registered_worktrees(repo):
    """The worktrees git has registered for `repo`, read from <repo>/.git/worktrees/<id>/.

    `gitdir` names the worktree's .git file (so its folder is the parent); `HEAD` names its
    branch, or holds a bare commit when detached. A gitdir whose target is gone is a
    registration that `git worktree prune` would clear. A registry or entry that cannot be
    read comes back as {'path', 'unreadable': reason}, never as nothing."""
    admin = Path(repo) / '.git' / 'worktrees'
    if not admin.is_dir():
        return []
    try:
        names = sorted(os.listdir(admin))
    except OSError as error:
        return [{'path': str(admin), 'unreadable': f'cannot list worktree registrations: {error}'}]
    out = []
    for name in names:
        entry = admin / name
        try:
            gitdir = _read(entry / 'gitdir')
            head = _read(entry / 'HEAD') or ''
        except OSError as error:
            out.append({'path': str(entry), 'unreadable': f'cannot read registration {name}: {error}'})
            continue
        if not gitdir:
            continue
        target = Path(gitdir) if os.path.isabs(gitdir) else (entry / gitdir)
        branch = head[len('ref: refs/heads/'):] if head.startswith('ref: refs/heads/') else None
        out.append({'path': str(Path(os.path.normpath(str(target))).parent), 'branch': branch,
                    'head': None if branch else (head[:9] or None), 'prunable': not target.exists()})
    return out


def places(studio, slug):
    """Every place on disk that is this agent's scratch: a list of {path (absolute), kind,
    branch, head[, error]}. kind is clone, hidden-folder, worktree, prunable or unreadable.
    Every worktree registered to the agent's own clone counts, named or not (C4)."""
    studio = Path(studio).resolve()
    parent = studio.parent
    crew = crew_generations(studio)
    rows, seen = [], set()

    def add(path, kind, branch=None, head=None, error=None):
        key = os.path.normpath(str(path))
        if key not in seen:
            seen.add(key)
            row = {'path': key, 'kind': kind, 'branch': branch, 'head': head}
            if error:
                row['error'] = error
            rows.append(row)

    clones = []
    crewdir = parent / '.crew'
    if crewdir.is_dir():
        for name in sorted(os.listdir(crewdir)):
            child = crewdir / name
            if (name == slug or name.startswith(slug + '-')) and (child / '.git').is_dir():
                clones.append(child)
                add(child, 'clone')
    for name in sorted(os.listdir(parent)):
        if name.startswith('.' + slug + '-') and (parent / name).is_dir():
            add(parent / name, 'hidden-folder')
    for repo in [studio] + clones:
        own_clone = repo != studio
        for wt in registered_worktrees(repo):
            if 'unreadable' in wt:
                add(wt['path'], 'unreadable', error=wt['unreadable'])
                continue
            if not own_clone and not names_agent(wt['path'], wt['branch'] or '', slug, crew,
                                                 parent, studio.name):
                continue
            add(wt['path'], 'prunable' if wt['prunable'] else 'worktree',
                wt['branch'] or ('detached' if wt['head'] else None), wt['head'])
    return sorted(rows, key=lambda r: r['path'])


def shown(path, parent):
    """A path relative to the Studio's parent where it can be; else absolute with the home
    folder written as ~, so no machine's home prefix is ever recorded (condition b)."""
    path, parent = os.path.normpath(str(path)), os.path.normpath(str(parent))
    if path == parent or path.startswith(parent + os.sep):
        return os.path.relpath(path, parent)
    home = os.path.normpath(os.path.expanduser('~'))
    if home not in ('', '/') and (path == home or path.startswith(home + os.sep)):
        return '~' + path[len(home):]
    return path


def capture_receipt(studio, slug, generation, at=None):
    """Write agents/<slug>/.tropo-capsule/scratch/<GEN>.json and return the retire line's
    scratch_receipt. Raises on any failure; the caller records it as unavailable."""
    studio = Path(studio).resolve()
    parent = studio.parent
    found = places(studio, slug)
    receipt = {'agent': slug, 'gen': generation, 'at': at, 'measured': 'places',
               'not_measured': NOT_MEASURED, 'state_from': STATE_FROM.format(slug=slug),
               'parent': parent.name,
               'places': [dict(row, path=shown(row['path'], parent)) for row in found]}
    raw = (json.dumps(receipt, indent=1, sort_keys=True) + '\n').encode('utf-8')
    rel = Path('agents') / slug / '.tropo-capsule' / 'scratch' / f'{generation}.json'
    dest = studio / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + '.tmp')
    tmp.write_bytes(raw)
    os.replace(tmp, dest)
    return {'path': rel.as_posix(), 'sha256': hashlib.sha256(raw).hexdigest(),
            'status': 'captured', 'measured': 'places'}
