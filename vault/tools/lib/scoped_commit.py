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


def push_fast_forward(root, remote: str = 'origin', branch: str = 'main') -> tuple:
    """Push HEAD to remote/branch only as a fast-forward. Returns (pushed: bool, detail).

    Never rebases, merges, retries onto a moved remote, or forces: a shared tree
    is dirty with other agents' work, and integrating is a decision, not a step."""
    root = Path(root)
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
                       'Nothing was rebased, merged or forced; integrate, then push.')
    pushed = _git(root, 'push', '-q', remote, f'HEAD:{branch}', timeout=180)
    if pushed.returncode != 0:
        return False, f'not pushed: {_tail(pushed, 200)}'
    return True, f'pushed to {remote}/{branch}'
