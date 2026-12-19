"""scoped_commit.py — commit exactly the named paths in a tree other agents share.

THE INCIDENT THIS CLOSES
------------------------
2026-09-23, about 17:45Z. argus-a193 ran `git add -- <nine paths>` and then
`git commit -- <nine paths>`. In between, metis-g145, working live in the same
tree, ran `git add <her four files>` and a bare `git commit -m`. A bare commit
takes the WHOLE shared index, so her commit 6a84f219c carried his nine boot
files under her name, and his own commit then failed on her index.lock. The
day before, talos-t89's `git add -A` swept an uncommitted argus-a192 edit the
same way (A192's letter), and argus-a189 lost a staged rename to another
agent's commit.

Nobody broke the doctrine. WAKE-DISCIPLINE says agents sharing a tree "commit
by pathspec", and every one of them believed they had. The phrase has two
readings, and every commit site in this Studio used the wrong one: `git add --
<paths>` followed by a bare `git commit`. The add is scoped; the commit is not.
tropo-lineage's retirement close says "PATHSPEC ONLY" in its docstring and did
exactly this; so did the night job's landing leg, and the backstop helper whose
docstring promises staging "without sweeping foreign work". One fact (what gets
committed), two readers (the add and the commit), one of them scoped: the
Studio's dominant defect family, in its own commit path.

THE MECHANISM
-------------
1. New files are marked intent-to-add (`git add -N`): an index entry with NO
   content. Another agent's bare commit skips such an entry, so the moment
   between marking and committing cannot leak a new file into their commit.
   Measured on git 2.39.5; pinned by a test that turns red on any git where it
   stops being true.
2. `git commit --only` with the paths: git builds a temporary index from HEAD
   plus exactly these paths' working-tree content, commits that, and updates
   only these paths in the shared index, all while holding the index lock.
   Whatever anyone else has staged stays staged: not committed, not lost.
3. Contention on a git lock is retried with backoff for a bounded time and then
   reported by name. A lock file is never deleted here: it may be a live agent's.
4. The receipt is read from the commit git reports making (never from HEAD
   afterwards, which a neighbour may already have moved) and the commit is
   checked to touch nothing outside the named paths. That check has its own
   control: a test swaps in a bare commit and requires the check to refuse it.

What this does NOT cure: an agent who runs `git commit -a` or `git add -A` still
takes everyone's work, and a file marked intent-to-add counts as tracked to
`commit -a`. Those are already forbidden in WAKE-DISCIPLINE; this module makes
the permitted path the easy one. Built by argus-a193 at Mike's word, 2026-09-23.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

#: Environment variables that point git at a different repository or index.
#: Dropped from every call: this module's contract is "the repository at root",
#: and an inherited GIT_INDEX_FILE would commit from an index nobody can see.
#: (Same list as vault/tools/tests/git_env.py, where the 2026-09-02 bare-repo
#: incident is recorded.)
REDIRECT_VARS = frozenset({
    'GIT_DIR',
    'GIT_WORK_TREE',
    'GIT_INDEX_FILE',
    'GIT_OBJECT_DIRECTORY',
    'GIT_ALTERNATE_OBJECT_DIRECTORIES',
    'GIT_COMMON_DIR',
    'GIT_NAMESPACE',
    'GIT_CEILING_DIRECTORIES',
    'GIT_DISCOVERY_ACROSS_FILESYSTEM',
})

DEFAULT_LOCK_WAIT_S = 30.0

#: Result statuses. `ok` is committed or nothing; everything else did not commit.
COMMITTED = 'committed'
NOTHING = 'nothing'
PLANNED = 'planned'            # dry run: nothing touched
REFUSED = 'refused'            # a named path is unusable; nothing touched
LOCK_TIMEOUT = 'lock-timeout'  # a git lock stayed held past the budget
FAILED = 'failed'              # git refused for another reason (hook, error)
SCOPE_VIOLATION = 'scope-violation'  # a commit landed with a path nobody named


@dataclass
class CommitResult:
    status: str
    detail: str = ''
    sha: str = ''
    #: (status letter, path) pairs READ FROM THE COMMIT after it landed, or the
    #: plan's expected pairs for a dry run.
    changes: list = field(default_factory=list)
    #: new files this call marked intent-to-add.
    marked_new: list = field(default_factory=list)
    #: paths someone else had staged, which this call left staged and uncommitted.
    others_staged: list = field(default_factory=list)
    #: plan-versus-commit differences worth saying out loud (a file changed mid-commit).
    notes: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status in (COMMITTED, NOTHING, PLANNED)


class _Refusal(Exception):
    pass


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in REDIRECT_VARS}
    env['GIT_OPTIONAL_LOCKS'] = '0'     # reads never take the index lock from a neighbour
    env['GIT_LITERAL_PATHSPECS'] = '1'  # a filename with * or [ is a name, not a pattern
    env['LC_ALL'] = 'C'                 # lock contention is read from git's message text
    return env


def _git(root: Path, *args: str, stdin: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        ['git', '-C', str(root), *args],
        input=stdin, env=_env(), capture_output=True, text=True, timeout=timeout,
    )


def _nul(paths) -> str:
    return ''.join(p + '\0' for p in paths)


def _split_nul(out: str) -> list:
    return [p for p in out.split('\0') if p]


def _is_lock_contention(cp: subprocess.CompletedProcess) -> bool:
    err = (cp.stderr or '') + (cp.stdout or '')
    # git's lockfile message ("Unable to create '<x>.lock': File exists") covers the
    # index and every ref; "but expected" is HEAD moving between read and update.
    return ".lock': File exists" in err or 'but expected' in err


def _retrying(run, deadline: float):
    """Run `run()` until it succeeds, fails for a non-lock reason, or time runs out.

    Returns (completed_process, timed_out)."""
    delay = 0.1
    while True:
        cp = run()
        if cp.returncode == 0 or not _is_lock_contention(cp):
            return cp, False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return cp, True
        time.sleep(min(delay, remaining))
        delay = min(delay * 2, 2.0)


def _tail(cp: subprocess.CompletedProcess, n: int = 400) -> str:
    return ((cp.stderr or '') + (cp.stdout or '')).strip()[-n:]


def normalize(root: Path, paths) -> list:
    """Repo-relative POSIX paths, in order, deduplicated. Raises _Refusal.

    Absolute paths must sit inside root. Parent directories are resolved (so a
    symlinked temp dir still matches) but the final component is not, because a
    tracked symlink is a path in its own right."""
    real_root = Path(os.path.realpath(root))
    out, seen = [], set()
    for raw in paths:
        text = str(raw)
        if not text.strip():
            raise _Refusal('an empty path was named')
        candidate = Path(text)
        if candidate.is_absolute():
            parent = Path(os.path.realpath(candidate.parent))
            full = parent / candidate.name
            try:
                rel = full.relative_to(real_root)
            except ValueError:
                raise _Refusal(f'{text!r} is outside the repository at {root}')
            candidate = rel
        if '..' in candidate.parts:
            raise _Refusal(f'{text!r} climbs out with ".."; name the path inside the repository')
        posix = candidate.as_posix()
        while posix.startswith('./'):
            posix = posix[2:]
        posix = posix.rstrip('/')
        if not posix or posix == '.':
            raise _Refusal(f'{text!r} names the whole repository; this tool commits named paths only')
        if posix not in seen:
            seen.add(posix)
            out.append(posix)
    return out


def in_scope(path: str, scope) -> bool:
    return any(path == s or path.startswith(s + '/') for s in scope)


def _landed_deletion(root: Path, path: str) -> str:
    """The short sha of the commit that deleted `path`, when that deletion is the MOST RECENT
    change to `path` on HEAD; otherwise ''.

    Asked only for a path the caller names as a possible landed deletion (commit_paths'
    `landed_deletions`; the recycle's printed commit step names its source there). Re-running
    that step after a later step failed, or after another commit swept the deletion first,
    meets a path that matches nothing, and refusing it as a typo stopped a recovery one step
    from done (P1 f01510831290, argus-a201's re-verification). For every OTHER caller a path
    that matches nothing is a typo and refuses the whole call, as it always has: a deletion
    anywhere in HEAD's history matches about 57% of Argo's 5.6k deleted paths, and a partial
    commit with a NOTE is what _plan promises never to make (argus-a202, item 1)."""
    found = _git(root, 'log', '-1', '--format=%h', '--name-status', '--no-renames', 'HEAD', '--', path)
    if found.returncode != 0:
        return ''
    lines = [line for line in found.stdout.splitlines() if line.strip()]
    if len(lines) < 2 or lines[1].split('\t', 1)[0] != 'D':
        return ''
    return lines[0].strip()


def _plan(root: Path, scope: list, landed_ok=frozenset()):
    """(expected [(letter, path)], untracked_new [path], landed [(path, sha)]) or raises _Refusal.

    Touches nothing. A path that matches nothing (a typo) or only an ignored file
    refuses the WHOLE call, so a commit is never a partial of what was asked. The one
    exception is a path the caller named in `landed_ok` whose most recent change on HEAD
    is its deletion: that deletion has landed, so it is returned in `landed`, and the
    caller says so."""
    listed = _git(root, 'ls-files', '-z', '--others', '--exclude-standard', '--', *scope)
    if listed.returncode != 0:
        raise _Refusal('could not list untracked files: ' + _tail(listed))
    untracked = _split_nul(listed.stdout)

    cached = _git(root, 'ls-files', '-z', '--cached', '--', *scope)
    in_head = _git(root, 'ls-tree', '-r', '-z', '--name-only', 'HEAD', '--', *scope)
    known = set(_split_nul(cached.stdout)) | set(_split_nul(in_head.stdout))

    missing, ignored = [], []
    for p in scope:
        full = root / p
        exists = os.path.lexists(full)
        if any(k == p or k.startswith(p + '/') for k in known):
            continue
        if any(u == p or u.startswith(p + '/') for u in untracked):
            continue
        if not exists:
            missing.append(p)
        elif not full.is_dir():
            ignored.append(p)
        # an existing directory holding only ignored files commits nothing: not a refusal
    landed = [(p, sha) for p, sha in ((p, _landed_deletion(root, p)) for p in missing if p in landed_ok)
              if sha]
    missing = [p for p in missing if p not in {path for path, _ in landed}]
    if missing:
        raise _Refusal('these paths match nothing in the working tree, the index or HEAD '
                       '(a typo?): ' + ', '.join(missing))
    if ignored:
        raise _Refusal('these paths are ignored by .gitignore and are never forced: ' + ', '.join(ignored))

    diff = _git(root, 'diff', '-z', '--name-status', '--no-renames', 'HEAD', '--', *scope)
    if diff.returncode != 0:
        raise _Refusal('could not diff against HEAD: ' + _tail(diff))
    fields = _split_nul(diff.stdout)
    expected = {}
    for letter, path in zip(fields[0::2], fields[1::2]):
        expected[path] = letter[:1]
    for path in untracked:
        expected.setdefault(path, 'A')
    return sorted(((v, k) for k, v in expected.items()), key=lambda t: t[1]), untracked, landed


def _mark_intent_to_add(root: Path, files: list, deadline: float):
    """Mark new files with an index entry that carries NO content (`git add -N`).

    This is the step that keeps the window before the commit safe: a neighbour's
    bare commit skips these entries. A plain `git add` here would stage content
    and reopen the incident. Returns (completed_process, timed_out)."""
    return _retrying(lambda: _git(root, 'add', '--intent-to-add', '--pathspec-from-file=-',
                                  '--pathspec-file-nul', stdin=_nul(files)), deadline)


def _run_commit(root: Path, message: str, files: list) -> subprocess.CompletedProcess:
    """The one commit this module makes: exactly `files`, the paths the plan found.

    Never the paths as the caller named them. `git commit --only` refuses the WHOLE
    commit when any pathspec matches nothing git knows, and a named directory can
    legitimately hold nothing committable (empty, or only ignored files). The first
    version passed the names through, and the one-call retirement close, which names
    `vault/agents` and `vault/events`, silently committed nothing in its own suite:
    found by metis-g145's non-author run, 2026-09-23. A module-level seam on purpose:
    the scope check's control replaces it with a bare commit and requires a refusal."""
    return _git(root, 'commit', '--only', '-m', message,
                '--pathspec-from-file=-', '--pathspec-file-nul', stdin=_nul(files))


_COMMIT_LINE = re.compile(r'^\[[^\]]*?([0-9a-f]{7,40})\]', re.M)


def _unmark(root: Path, marked: list, deadline: float) -> str:
    """Take back intent-to-add entries this call made, after a failed commit."""
    if not marked:
        return ''
    cp, _ = _retrying(lambda: _git(root, 'reset', '-q', '--pathspec-from-file=-',
                                   '--pathspec-file-nul', stdin=_nul(marked)),
                      max(deadline, time.monotonic() + 5))
    if cp.returncode != 0:
        return f' The intent-to-add marks on {len(marked)} new file(s) could not be taken back: {_tail(cp, 160)}'
    return f' The intent-to-add marks on {len(marked)} new file(s) were taken back; they are untracked again.'


def crew_refusal(root) -> str:
    """v1.106 item 13: why this tree may not be written from here, or "". Loaded by path, as this module is."""
    path = Path(__file__).with_name('crew_guard.py')
    if not path.is_file():
        return ''
    import importlib.util
    spec = importlib.util.spec_from_file_location('tropo_crew_guard', path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard.refusal(root)


def commit_paths(root, paths, message: str, *, lock_wait: float = DEFAULT_LOCK_WAIT_S,
                 dry_run: bool = False, landed_deletions=()) -> CommitResult:
    """Commit exactly `paths` (files or directories) from the working tree.

    Never stages content into the shared index, never commits anything outside
    `paths`, and never deletes a lock file. See the module docstring for why.

    `landed_deletions`: named paths whose deletion may already be committed. Each one
    whose most recent change on HEAD is its deletion is reported as already landed
    instead of refused as a typo. With none given, a path that matches nothing refuses
    the whole call, exactly as before (P1 f01510831290, argus-a202 item 1)."""
    root = Path(root)
    top = _git(root, 'rev-parse', '--show-toplevel')
    if top.returncode != 0:
        return CommitResult(REFUSED, f'not a git work tree: {root}')
    root = Path(top.stdout.strip())
    wrong_studio = crew_refusal(root)
    if wrong_studio:
        return CommitResult(REFUSED, wrong_studio + ' Nothing was staged or committed.')
    if _git(root, 'rev-parse', '--verify', '-q', 'HEAD').returncode != 0:
        return CommitResult(REFUSED, 'the repository has no commits yet; make the first one by hand')
    if not dry_run and not (message or '').strip():
        return CommitResult(REFUSED, 'a commit message is required')

    try:
        scope = normalize(root, paths)
        if not scope:
            raise _Refusal('no paths were named')
        landed_ok = frozenset(normalize(root, landed_deletions)) if landed_deletions else frozenset()
        if landed_ok - set(scope):
            raise _Refusal('a landed deletion must also be named as a path to commit: '
                           + ', '.join(sorted(landed_ok - set(scope))))
        expected, untracked, landed = _plan(root, scope, landed_ok)
    except _Refusal as refusal:
        return CommitResult(REFUSED, str(refusal) + ' Nothing was staged or committed.')

    staged = _git(root, 'diff', '--cached', '-z', '--name-only')
    others = [p for p in _split_nul(staged.stdout) if not in_scope(p, scope)]
    already = [f'already landed (deleted in {sha}): {path}' for path, sha in landed]

    if not expected:
        return CommitResult(NOTHING, 'every named path already matches HEAD; nothing was touched',
                            others_staged=others, notes=already)
    if dry_run:
        return CommitResult(PLANNED, f'{len(expected)} path(s); nothing was staged or committed',
                            changes=expected, others_staged=others, notes=already)

    deadline = time.monotonic() + lock_wait
    marked = []
    if untracked:
        cp, timed_out = _mark_intent_to_add(root, untracked, deadline)
        if cp.returncode != 0:
            detail = f'marking new files failed: {_tail(cp)} Nothing was committed.'
            if timed_out:
                return CommitResult(LOCK_TIMEOUT, detail + " The lock was left in place: it may be a live agent's.",
                                    others_staged=others)
            return CommitResult(FAILED, detail, others_staged=others)
        marked = list(untracked)

    files = [path for _, path in expected]
    cp, timed_out = _retrying(lambda: _run_commit(root, message, files), deadline)
    if cp.returncode != 0:
        # A neighbour may have committed these very paths while we waited. (`diff HEAD`
        # counts intent-to-add entries as additions, so a pending new file is never "nothing".)
        if _git(root, 'diff', '--quiet', 'HEAD', '--', *scope).returncode == 0 and not timed_out:
            return CommitResult(NOTHING, 'the named paths already match HEAD (committed meanwhile?)',
                                others_staged=others)
        undo = _unmark(root, marked, deadline)
        if timed_out:
            return CommitResult(LOCK_TIMEOUT, f'a git lock stayed held for {lock_wait:g}s: {_tail(cp, 200)} '
                                              'Nothing was committed and the lock was left in place: it may be a '
                                              'live agent\'s.' + undo, others_staged=others)
        return CommitResult(FAILED, f'git commit refused: {_tail(cp)} Nothing was committed.' + undo,
                            others_staged=others)

    found = _COMMIT_LINE.search(cp.stdout or '')
    if not found:
        return CommitResult(FAILED, 'git reported success but printed no commit line; check `git log` '
                                    'before trusting anything: ' + _tail(cp, 200), others_staged=others)
    full = _git(root, 'rev-parse', '--verify', '-q', found.group(1) + '^{commit}')
    sha = full.stdout.strip()
    listed = _git(root, 'diff-tree', '--root', '-r', '-z', '--no-commit-id', '--name-status',
                  '--no-renames', sha)
    fields = _split_nul(listed.stdout)
    changes = [(letter[:1], path) for letter, path in zip(fields[0::2], fields[1::2])]

    outside = [p for _, p in changes if not in_scope(p, scope)]
    if outside:
        return CommitResult(SCOPE_VIOLATION, f'commit {sha[:12]} carries {len(outside)} path(s) nobody named: '
                                             + ', '.join(outside[:20]) + '. Do not push it; inspect it.',
                            sha=sha, changes=changes, marked_new=marked, others_staged=others)

    notes = list(already)
    planned = {p for _, p in expected}
    landed = {p for _, p in changes}
    if planned - landed:
        notes.append('planned but not in the commit (changed back meanwhile?): '
                     + ', '.join(sorted(planned - landed)[:20]))
    if landed - planned:
        notes.append('in the commit but not planned (changed meanwhile?): '
                     + ', '.join(sorted(landed - planned)[:20]))
    return CommitResult(COMMITTED, f'{len(changes)} path(s), all of them named', sha=sha, changes=changes,
                        marked_new=marked, others_staged=others, notes=notes)


# --------------------------------------------------------------------------- #
# commit_blobs: commit PREPARED BYTES through a private index (f0154b0493ed)   #
# --------------------------------------------------------------------------- #
#
# commit_paths above takes each named path's WORKING-TREE bytes (`git commit
# --only`), so a neighbour's uncommitted paragraph in a shared file rides along,
# and a blob prepared in the shared index is ignored. The retirement close needs
# the opposite: it computes the bytes it OWNS for each path (HEAD's blob plus
# only what it wrote) and must commit exactly those, leaving every neighbour's
# committed, staged and uncommitted work as it found it.
#
# Modelled on lib/authority_chain.py (_index_write_lock, _prepare_signing_tree,
# _prepare_published_index, _publish_verified_commit, _restore_exact_index),
# INCLUDING ITS LOCK AND ITS ORDER (review 285 R1, spec v0.5): one conventional
# index lock is held from the shared-index snapshot to the end of publication;
# the prepared shared index is installed FIRST and the ref is moved LAST; if the
# ref is refused the saved index is restored exactly. Nothing that can fail the
# transaction follows the ref update, so no failure leaves a new HEAD over an old
# index, and a failure is never reported as rolled back once the ref has moved.

#: THE ORDER OF THE TRANSACTION, one auditable line. v0.5 (review 285 R1): take
#: the index lock, snapshot the shared index, prepare its replacement, install it,
#: and move the ref last. v0.4 moved the ref first and took the lock afterwards,
#: which leaves an interval where HEAD holds the commit while the shared index
#: still describes the previous tree and nothing stops an ordinary `git commit`
#: from reversing it; the control `ref-before-index` restores that order.
COMMIT_BLOBS_ORDER = ("lock", "snapshot", "commit", "prepare", "install", "ref")


def _git_raw(root: Path, *args: str, stdin: bytes | None = None, env: dict | None = None,
             timeout: int = 120) -> subprocess.CompletedProcess:
    """Bytes in, bytes out: a blob is bytes and must never pass through a text decode."""
    return subprocess.run(['git', '-C', str(root), *args], input=stdin,
                          env=env if env is not None else _env(), capture_output=True,
                          timeout=timeout)


def _raw_tail(cp: subprocess.CompletedProcess, n: int = 300) -> str:
    out = (cp.stderr or b'') + (cp.stdout or b'')
    return out.decode('utf-8', 'replace').strip()[-n:]


def _stage_entry(root: Path, path: str, env: dict) -> tuple | None:
    """(mode, sha) of `path` at stage 0 in the index `env` names; None when absent;
    ('unmerged', '') when the path has conflict stages."""
    cp = _git_raw(root, 'ls-files', '--stage', '-z', '--', path, env=env)
    if cp.returncode != 0:
        raise _Refusal(f'could not read the index entry of {path}: {_raw_tail(cp)}')
    entries = [e for e in cp.stdout.decode('utf-8', 'replace').split('\0') if e]
    found = []
    for entry in entries:
        meta, _, name = entry.partition('\t')
        if name != path:
            continue
        mode, sha, stage = meta.split()
        found.append((mode, sha, stage))
    if not found:
        return None
    if len(found) > 1 or found[0][2] != '0':
        return ('unmerged', '')
    return (found[0][0], found[0][1])


def _tree_entry(root: Path, commit: str, path: str) -> tuple | None:
    cp = _git_raw(root, 'ls-tree', '-z', commit, '--', path)
    if cp.returncode != 0:
        raise _Refusal(f'could not read {path} in {commit[:12]}: {_raw_tail(cp)}')
    for entry in cp.stdout.decode('utf-8', 'replace').split('\0'):
        meta, _, name = entry.partition('\t')
        if name == path:
            mode, kind, sha = meta.split()
            if kind != 'blob':
                raise _Refusal(f'{path} is a {kind} in {commit[:12]}, not a file; this commits files only')
            return (mode, sha)
    return None


def _index_env(index_file: Path) -> dict:
    env = _env()
    env['GIT_INDEX_FILE'] = str(index_file)
    return env


def commit_blobs(root, blobs: dict, message: str, expected_head: str, *,
                 lock_wait: float = 10.0, fault=None) -> CommitResult:
    """Commit exactly `blobs` ({studio-relative path: bytes}) on top of `expected_head`.

    The commit is built in a PRIVATE index (`read-tree <expected_head>`, one
    `update-index --cacheinfo` per prepared blob, `write-tree`, `commit-tree`), so no
    working-tree byte and no other staged entry can reach it. The shared index is
    then updated for exactly the committed paths, and only where its entry still
    equals the old HEAD's blob: a path someone staged differently keeps its staged
    entry and is named in `notes`. Working-tree files are never written.

    `fault`, when given, is called with a named point ('before-index-install',
    'after-index-install') so a test can pause or stop the transaction there; it is
    the caller's hook, never read from the environment here.

    Returns a CommitResult: COMMITTED (sha set; the ref moved), NOTHING (the blobs
    already equal `expected_head`), REFUSED (a path is unusable; nothing touched),
    LOCK_TIMEOUT (the index lock stayed held; never deleted here), or FAILED, whose
    detail always says whether anything was published."""
    import shutil
    import stat
    import tempfile

    fault = fault or (lambda point: None)
    root = Path(root)
    top = _git(root, 'rev-parse', '--show-toplevel')
    if top.returncode != 0:
        return CommitResult(REFUSED, f'not a git work tree: {root}')
    root = Path(top.stdout.strip())
    wrong_studio = crew_refusal(root)
    if wrong_studio:
        return CommitResult(REFUSED, wrong_studio + ' Nothing was staged or committed.')
    if not (message or '').strip():
        return CommitResult(REFUSED, 'a commit message is required')
    head = _git(root, 'rev-parse', '--verify', '-q', f'{expected_head}^{{commit}}')
    if head.returncode != 0:
        return CommitResult(REFUSED, f'expected HEAD {expected_head!r} is not a commit; nothing was touched')
    expected = head.stdout.strip()
    try:
        if not blobs:
            raise _Refusal('no paths were named')
        prepared = {}
        for named, raw in blobs.items():
            path = normalize(root, [named])[0]
            if not isinstance(raw, (bytes, bytearray)):
                raise _Refusal(f'{path}: a prepared blob must be bytes')
            if path in prepared:
                raise _Refusal(f'{path} was named twice')
            prepared[path] = bytes(raw)
        old_entries = {p: _tree_entry(root, expected, p) for p in prepared}
    except _Refusal as refusal:
        return CommitResult(REFUSED, str(refusal) + ' Nothing was staged or committed.')

    git_dir = _git(root, 'rev-parse', '--git-dir')
    index_rel = _git(root, 'rev-parse', '--git-path', 'index')
    if git_dir.returncode != 0 or index_rel.returncode != 0:
        return CommitResult(FAILED, 'could not locate the git directory; nothing was published')
    git_dir = Path(git_dir.stdout.strip())
    git_dir = git_dir if git_dir.is_absolute() else root / git_dir
    index_path = Path(index_rel.stdout.strip())
    index_path = index_path if index_path.is_absolute() else root / index_path
    lock_path = index_path.with_name(index_path.name + '.lock')

    state = {'fd': None, 'txn': None, 'saved': None, 'installed': False, 'moved': False,
             'commit': None, 'kept': [], 'notes': []}

    def blob_sha(path):
        cp = _git_raw(root, 'hash-object', '-w', '--stdin', stdin=prepared[path])
        if cp.returncode != 0:
            raise _Refusal(f'could not write the blob for {path}: {_raw_tail(cp)}')
        return cp.stdout.decode().strip()

    def make_commit():
        """The private index and the commit object: nothing shared is touched."""
        try:
            txn = state['txn'] or Path(tempfile.mkdtemp(prefix='tropo-close-', dir=str(git_dir)))
        except OSError as error:
            raise _NotPublished(f'could not make a transaction folder in {git_dir}: {error}. '
                                f'HEAD and the shared index are unchanged.')
        state['txn'] = txn
        private = txn / 'private.index'
        env = _index_env(private)
        try:
            cp = _git_raw(root, 'read-tree', expected, env=env)
            if cp.returncode != 0:
                raise _Refusal(f'could not read {expected[:12]} into a private index: {_raw_tail(cp)}')
            shas = {}
            for path in prepared:
                shas[path] = blob_sha(path)
                mode = (old_entries[path] or ('100644', ''))[0]
                cp = _git_raw(root, 'update-index', '--add', '--cacheinfo', f'{mode},{shas[path]},{path}',
                              env=env)
                if cp.returncode != 0:
                    raise _Refusal(f'could not place {path} in the private index: {_raw_tail(cp)}')
            tree = _git_raw(root, 'write-tree', env=env)
            if tree.returncode != 0:
                raise _Refusal(f'write-tree failed: {_raw_tail(tree)}')
            tree = tree.stdout.decode().strip()
            old_tree = _git(root, 'rev-parse', f'{expected}^{{tree}}').stdout.strip()
            if tree == old_tree:
                raise _Nothing()
            made = _git_raw(root, 'commit-tree', tree, '-p', expected, '-F', '-',
                            stdin=message.encode('utf-8'))
            if made.returncode != 0:
                raise _Refusal(f'commit-tree failed: {_raw_tail(made)}')
        except _Refusal as refusal:
            raise _NotPublished(f'{refusal}. HEAD and the shared index are unchanged.')
        state['commit'] = made.stdout.decode().strip()
        state['shas'] = shas

    def take_lock():
        deadline = time.monotonic() + lock_wait
        delay = 0.05
        while True:
            try:
                state['fd'] = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                return
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise _LockHeld(f'the index lock {lock_path} is held by another operation '
                                    f'(waited {lock_wait:g}s); it was left in place: it may be a live '
                                    f"agent's. Nothing was published.")
                time.sleep(delay)
                delay = min(delay * 2, 0.5)
            except OSError as error:
                raise _NotPublished(f'could not take the index lock {lock_path}: {error}. '
                                    f'HEAD and the shared index are unchanged.')

    def snapshot():
        existed = index_path.exists()
        state['saved'] = (existed, index_path.read_bytes() if existed else b'',
                          stat.S_IMODE(index_path.stat().st_mode) if existed else 0o644)

    def prepare():
        """The replacement shared index: the saved one, with exactly each committed path
        set to the new blob where its entry still equals the old HEAD's blob."""
        existed, content, mode = state['saved']
        txn = state['txn']
        target = txn / 'prepared.index'
        if existed:
            target.write_bytes(content)
            os.chmod(target, mode)
        else:
            cp = _git_raw(root, 'read-tree', expected, env=_index_env(target))
            if cp.returncode != 0:
                raise _NotPublished(f'could not initialise a replacement index: {_raw_tail(cp)}')
        env = _index_env(target)
        for path in prepared:
            current = _stage_entry(root, path, env)
            if current != old_entries[path]:
                state['kept'].append(path)
                continue
            mode_bits = (old_entries[path] or ('100644', ''))[0]
            cp = _git_raw(root, 'update-index', '--add', '--cacheinfo',
                          f"{mode_bits},{state['shas'][path]},{path}", env=env)
            if cp.returncode != 0:
                raise _NotPublished(f'could not prepare {path} in the replacement index: {_raw_tail(cp)}')
        state['prepared'] = target

    def install():
        fault('before-index-install')
        try:
            os.replace(state['prepared'], index_path)
        except OSError as error:
            raise _NotPublished(f'could not install the prepared index at {index_path}: {error}. '
                                f'HEAD and the shared index are unchanged.')
        state['installed'] = True

    def move_ref():
        subject = message.strip().splitlines()[0][:200]
        cp = _git(root, 'update-ref', '-m', f'commit: {subject}', 'HEAD', state['commit'], expected)
        if cp.returncode != 0:
            raise _RefRefused(_tail(cp, 300))
        state['moved'] = True

    def restore():
        """The saved index, exactly (bytes and mode), when the ref did not move."""
        if not state['installed']:
            return 'the shared index was never replaced'
        state['restored'] = True
        existed, content, mode = state['saved']
        try:
            if not existed:
                index_path.unlink()
            else:
                back = state['txn'] / 'restore.index'
                back.write_bytes(content)
                os.chmod(back, mode)
                os.replace(back, index_path)
            return 'the shared index was restored exactly'
        except OSError as error:
            return f'THE SHARED INDEX COULD NOT BE RESTORED ({error}); inspect {index_path}'

    steps = {'lock': take_lock, 'snapshot': snapshot, 'commit': make_commit, 'prepare': prepare,
             'install': install, 'ref': move_ref}
    result = None
    try:
        published = 0
        for step in COMMIT_BLOBS_ORDER:
            steps[step]()
            if step in ('install', 'ref'):
                published += 1
                if published == 1:
                    # Between the two publication writes, whichever the order runs first.
                    fault('after-index-install')
        changes = [('M' if old_entries[p] else 'A', p) for p in prepared]
        notes = []
        if state['kept']:
            notes.append('kept staged (the shared entry differed from the old HEAD, so it was left '
                         'as someone staged it): ' + ', '.join(state['kept']))
        result = CommitResult(COMMITTED, f'{len(prepared)} path(s) committed from prepared blobs',
                              sha=state['commit'], changes=changes, others_staged=list(state['kept']),
                              notes=notes)
    except _Nothing:
        result = CommitResult(NOTHING, 'the prepared blobs already equal HEAD; nothing was touched')
    except _LockHeld as held:
        result = CommitResult(LOCK_TIMEOUT, str(held))
    except _NotPublished as failure:
        if state['moved']:
            # The ref already moved (only an order that moves it first can get here): the
            # commit IS published, and that is said, never reported as rolled back.
            result = CommitResult(COMMITTED, f'published {state["commit"][:12]}, but: {failure}',
                                  sha=state['commit'], notes=[str(failure)])
        else:
            result = CommitResult(FAILED, f'not published: {failure} {restore()}.')
    except _RefRefused as refused:
        result = CommitResult(FAILED, f'not published: the ref update was refused ({refused}); HEAD '
                                      f'moved after {expected[:12]} was read. {restore()}. The commit '
                                      f'{state["commit"][:12]} exists but is on no branch.')
    except Exception as error:  # noqa: BLE001 — a git that hangs or a disk that fails mid-step
        if state['moved']:
            result = CommitResult(COMMITTED, f'published {state["commit"][:12]}, but: {error}',
                                  sha=state['commit'], notes=[f'{type(error).__name__}: {error}'])
        else:
            result = CommitResult(FAILED, f'not published: {type(error).__name__}: {error}. {restore()}.')
    finally:
        # Spec step 6, "refused OR ERRORS" (sa.skeptic 290 finding 5): ANY exit between the
        # index install and the ref update (an interrupt included, which no except above
        # catches) restores the saved index while the lock is still held, so the close's blobs
        # are never left staged over the old HEAD for a neighbour's next commit to publish.
        if state['installed'] and not state['moved'] and not state.get('restored'):
            state['notes'].append(f'interrupted between the index install and the ref update: {restore()}')
        released = True
        if state['fd'] is not None:
            try:
                os.close(state['fd'])
            except OSError:
                pass
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as error:
                released = False
                state['notes'].append(f'THE INDEX LOCK COULD NOT BE RELEASED ({error}): {lock_path} is '
                                      f'still in place and blocks every git writer until it is removed')
        if state['txn'] is not None:
            shutil.rmtree(state['txn'], ignore_errors=True)
    if result is not None and not released:
        result.notes = list(result.notes) + state['notes']
        result.detail += ' ' + ' '.join(state['notes'])
    return result


class _Nothing(Exception):
    pass


class _LockHeld(Exception):
    pass


class _NotPublished(Exception):
    pass


class _RefRefused(Exception):
    pass


def head_state(root) -> tuple:
    """Where this tree's HEAD is, asked BEFORE anything is committed: ('branch', name),
    ('detached', None) or ('unknown', None) when `root` is not a git work tree or git cannot
    answer. 'unknown' is never a reason to refuse here: commit_paths refuses a non-repository
    in its own words, and a question about git must not invent a second refusal.

    f0158609acd0: tropo-commit used to find out which branch it was on only at push time,
    after the commit had already landed on whatever branch the shared tree was checked out on
    (2026-09-28, argus-a203 onto vela-v85's C5 branch)."""
    root = Path(root)
    try:
        inside = _git(root, 'rev-parse', '--is-inside-work-tree', timeout=30)
        if inside.returncode != 0 or inside.stdout.strip() != 'true':
            return 'unknown', None
        named = _git(root, 'symbolic-ref', '-q', '--short', 'HEAD', timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 'unknown', None
    name = named.stdout.strip()
    if named.returncode == 0 and name:
        return 'branch', name
    return ('detached', None) if named.returncode == 1 else ('unknown', None)


def push_fast_forward(root, remote: str = 'origin', branch: str = 'main') -> tuple:
    """Push HEAD to remote/branch only as a fast-forward. Returns (pushed: bool, detail).

    Never rebases, merges, retries onto a moved remote, or forces: a shared tree
    is dirty with other agents' work, and integrating is a decision, not a step."""
    root = Path(root)
    wrong_studio = crew_refusal(root)
    if wrong_studio:
        return False, f'not pushed: {wrong_studio}'
    current = _git(root, 'symbolic-ref', '-q', '--short', 'HEAD')
    if current.stdout.strip() != branch:
        return False, f'not pushed: this tree is on {current.stdout.strip() or "a detached HEAD"}, not {branch}'
    fetched = _git(root, 'fetch', '-q', remote, timeout=180)
    if fetched.returncode != 0:
        return False, f'not pushed: fetch from {remote} failed: {_tail(fetched, 200)}'
    behind = _git(root, 'rev-list', '--count', f'HEAD..{remote}/{branch}')
    if behind.returncode != 0:
        return False, f'not pushed: could not compare with {remote}/{branch}: {_tail(behind, 200)}'
    if behind.stdout.strip() != '0':
        return False, (f'not pushed: {remote}/{branch} has {behind.stdout.strip()} commit(s) this tree lacks. '
                       'Nothing was rebased, merged or forced; integrate, then push. ' + recovery_hint())
    pushed = _git(root, 'push', '-q', remote, f'HEAD:{branch}', timeout=180)
    if pushed.returncode != 0:
        return False, f'not pushed: {_tail(pushed, 200)}'
    return True, f'pushed to {remote}/{branch}'


def recovery_hint() -> str:
    """What to do when this tree has commits of its own and origin has moved on. Generic on purpose:
    this module ships to every Studio, so it names no crew path and no helper script (A218's gate on
    R5, evt_b51c083be28ac6fe_00003487; an earlier cut named a crew workspace script when it existed).
    Never run for the caller: this module does not rebase, merge or force (push_fast_forward's contract)."""
    return ('Recovery, only when every unpushed commit is yours: integrate by hand (git pull --rebase), '
            'then push. This tool never rebases or merges for you.')


@dataclass
class Integration:
    """What `integrate_before_commit` found and did, before anything was staged."""
    #: False only when origin is ahead and this tree cannot fast-forward to it: nothing may be committed.
    ok: bool = True
    detail: str = ''
    #: lines worth saying out loud (a failed fetch, a fast-forward that happened).
    notes: list = field(default_factory=list)
    #: commits this tree holds that origin/main lacks, counted before any commit of ours.
    ahead: int = 0
    #: commits origin/main holds that this tree lacks (0 once a fast-forward has happened).
    behind: int = 0
    #: up to five of the ahead commits, as "sha9 subject".
    ahead_commits: list = field(default_factory=list)


def integrate_before_commit(root, remote: str = 'origin', branch: str = 'main') -> Integration:
    """Learn where origin is BEFORE committing (f015d2d0d7a7; mirrors tropo-lineage's commit_and_push,
    f01562c7263e). `tropo-commit --push` used to commit, then fetch, then refuse the push because origin
    had moved: the commit already existed, so a shared tree was left ahead of origin and behind it at
    once. Now:

    * the fetch DECIDES NOTHING (argus-a208's G1): a failed fetch is said, and every check below runs
      against the last-known origin/main, so being offline never lets a neighbour's commit through;
    * AHEAD of origin: no fast-forward is possible or needed and the COMMIT is allowed (A218, evt
      3478: only a push publishes a neighbour's work, and refusing the commit would block offline work
      after one commit). The caller must not push: `ahead_commits` names what would have ridden along;
    * BEHIND only: fast-forward, and when git refuses (a local edit is in the way) `ok` is False and
      the files git named are in `detail`: commit nothing, so the tree can still fast-forward.

    Never rebases, merges, resets or forces. Offline or a tree that has never seen origin/main: no
    comparison is possible, and the push step keeps its own check."""
    root = Path(root)
    ref = f'{remote}/{branch}'
    out = Integration()
    wrong_studio = crew_refusal(root)
    if wrong_studio:
        out.ok, out.detail = False, wrong_studio + ' Nothing was fetched, staged or committed.'
        return out
    try:
        fetched = _git(root, 'fetch', '-q', remote, timeout=180)
        problem = '' if fetched.returncode == 0 else _tail(fetched, 160)
    except (OSError, subprocess.SubprocessError) as error:
        problem = type(error).__name__
    if problem:
        out.notes.append(f'could not fetch {remote} ({problem}); compared with the last-known {ref}')
    try:
        if _git(root, 'rev-parse', '--verify', '--quiet', f'refs/remotes/{ref}', timeout=30).returncode != 0:
            return out
        behind = _git(root, 'rev-list', '--count', f'HEAD..{ref}', timeout=30)
        ahead = _git(root, 'rev-list', '--count', f'{ref}..HEAD', timeout=30)
        if behind.returncode != 0 or ahead.returncode != 0:
            out.notes.append(f'could not compare this tree with {ref}; nothing was integrated')
            return out
        out.behind, out.ahead = int(behind.stdout.strip() or 0), int(ahead.stdout.strip() or 0)
        if out.ahead:
            listed = _git(root, 'log', '--max-count=5', '--format=%H %s', f'{ref}..HEAD', timeout=30)
            out.ahead_commits = [f'{line[:9]} {line[41:]}' for line in listed.stdout.splitlines() if line.strip()]
            return out
        if out.behind:
            merged = _git(root, 'merge', '--ff-only', '--quiet', ref, timeout=120)
            if merged.returncode != 0:
                lines = (merged.stderr or '').splitlines()
                said = [line.strip() for line in lines if line.strip()]
                in_the_way = [line.strip() for line in lines if line.startswith('\t')]
                cause = (said[0] if said else f'exit {merged.returncode}')[:160]
                if in_the_way:
                    cause += ': ' + ', '.join(in_the_way[:3])
                out.ok = False
                out.detail = (f'{ref} has {out.behind} commit(s) this tree lacks and it cannot fast-forward to them '
                              f'({cause}). Nothing was staged or committed: a commit here would leave this tree unable '
                              'to fast-forward for everyone sharing it. Integrate (git pull --ff-only, or tropo-sync), '
                              'then run this again.')
                return out
            out.notes.append(f'fast-forwarded {out.behind} commit(s) from {ref} before committing')
            out.behind = 0
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        out.notes.append(f'could not compare this tree with {ref} ({type(error).__name__}); nothing was integrated')
    return out


def ahead_detail(root, integration: Integration, remote: str = 'origin', branch: str = 'main') -> str:
    """The NOT PUSHED line for a commit made on a tree that was ahead of origin: names what a push
    would have published, and says so when origin has moved too."""
    ref = f'{remote}/{branch}'
    shown = integration.ahead_commits
    more = f' and {integration.ahead - len(shown)} more' if integration.ahead > len(shown) else ''
    text = (f'this tree was {integration.ahead} commit(s) ahead of {ref} before this commit ({"; ".join(shown)}{more}): '
            "a push would publish them, and in a shared tree they are usually someone else's. This commit is local only. "
            'If they are yours, push them (git push origin main); otherwise set them aside first.')
    if integration.behind:
        text += f' {ref} also has {integration.behind} commit(s) this tree lacks (diverged). ' + recovery_hint()
    return text
