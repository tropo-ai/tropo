#!/usr/bin/env python3
"""
---
uid: 2573f6dd
name: tropo-recycle
type: tool
status: active
owner: talos
domain: "Soft-delete gesture for vault/files/ entries."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-recycle.py"
script_path: vault/tools/tropo-recycle.py
spawnable_by:
  - all-executives
input:
  type: object
  description: "See tool usage for argument details"
created: 2026-05-27
created_by: talos-t10
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
schema_version: 2
trigger_description: "Soft-delete governed entries (mv to recycle/). Never use rm."
belt: true
belt_moment: create and change records
extraction_scope: ship
title: "tropo-recycle — Soft-delete governed vault entries"
belt_invocation: "python3 vault/tools/tropo-recycle.py <uid>"
belt_example: "python3 vault/tools/tropo-recycle.py 8f6ea459 --reason \"superseded\""
---
"""

"""Soft-delete gesture for vault/files/ entries.

Mvs target UIDs from vault/files/<uid>.md to
recycle/agent-deletions/<YYYY-MM-DD>/<uid>.md with a one-line log entry.

Discipline: never `rm` files in vault/files/; always use this gesture.
Recovery is `mv` back. Surfaced by the v1.35.0 critical incident — bash
`grep -l <keyword> | xargs rm` cleanup pattern deleted load-bearing brief
and spec because they described the feature the keyword named.

Usage:
  python3 tropo-recycle.py <uid> [<uid> ...] [--reason <text>]
  cat uids.txt | python3 tropo-recycle.py --stdin [--reason <text>]

Exit codes:
  0  All targets recycled
  1  Partial — some targets failed (missing or unwritable); see stderr
  2  Usage error
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import NamedTuple, Optional

VAULT_ROOT = Path(__file__).resolve().parents[2]
VAULT_FILES = VAULT_ROOT / "vault" / "files"
RECYCLE_ROOT = VAULT_ROOT / "recycle"
INDEX = VAULT_ROOT / "vault" / "00-index.jsonl"
ARCHIVE_INDEX = VAULT_ROOT / "vault" / "00-archive-index.jsonl"
TODAY = time.strftime("%Y-%m-%d")
NOW = time.strftime("%Y-%m-%dT%H:%M:%S")

_UID_RE = re.compile(r'\b([0-9a-f]{8}(?:[0-9a-f]{4})?)\b')  # accepts-both (3d430852)


def uid_search_paths(vault_root: Optional[Path] = None) -> "list":
    # Optional[...] rather than PEP-604 `Path | None`: this tool SHIPS, and the
    # supported floor is Python 3.9 (the stock macOS interpreter), where `X | None`
    # in a signature raises at import. `from __future__ import annotations` is the
    # usual cure and is not available here — the module carries a second docstring
    # before the imports, so a __future__ import is a SyntaxError. Caught by the
    # release build's ship-floor gate, which I had broken this morning.
    """Directories a bare ``<uid>`` may resolve in — discovered, not enumerated.

    This was a hardcoded pair (vault/files/, vault/session-agents/) and each entry
    on it was added after someone hit the gap: V56 added session-agents when a
    retirement had no gesture, and 2c6afe9e was filed when a Green City agent entry
    SKIPped as "source not found". At that point vault/agents/, vault/capsules/,
    vault/entities/ and vault/playbooks/ all held UID-named entries the gesture
    could not reach, so adding the one directory the finding named would have left
    three instances of the same bug behind it.

    "Never rm; always the gesture" has no carve-out for a directory nobody thought
    of, so the lookup asks a question instead of consulting a list: every immediate
    subdirectory of vault/ is a candidate root. A directory added next year is
    covered the day it exists. vault/files/ stays first — it holds ~99% of entries,
    so the common case resolves on the first probe, and the order is deterministic.
    """
    root = (vault_root or VAULT_ROOT) / "vault"
    files_dir = root / "files"
    if not root.is_dir():
        return [files_dir]
    others = sorted(p for p in root.iterdir() if p.is_dir() and p != files_dir)
    return [files_dir, *others]


def _find_inbound_refs(target_uid: str) -> list[str]:
    """Scan the current+archive union for entries referencing ``target_uid``.

    ADR-047 hides history from default retrieval, never from preservation
    guards.  An archived reference still makes destructive recycling unsafe.
    """
    if not INDEX.exists() and not ARCHIVE_INDEX.exists():
        return []
    refs: list[str] = []
    seen_referrers: set[str] = set()
    for index_path in (INDEX, ARCHIVE_INDEX):
        if not index_path.exists():
            continue
        for raw_line in index_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            rec_uid = rec.get("uid", "")
            if rec_uid == target_uid or rec_uid in seen_referrers:
                continue  # skip self + impossible cross-surface duplicates
            ref_list = rec.get("refs") or []
            if isinstance(ref_list, str):
                ref_list = [ref_list]
            if target_uid in [str(r) for r in ref_list]:
                path = rec.get("path") or f"vault/files/{rec_uid}.md"
                title = rec.get("title", rec_uid)[:60]
                refs.append(f"{path} ({title!r})")
                seen_referrers.add(rec_uid)
    return refs


#: Filed by argus-a201 at P1's gate (R2): without git, the uncommitted-inputs rule in
#: lib/index_surfaces.py refuses every shrink override, although tropo-rebuild-index.py
#: says that rule cannot apply without git. Until it is cured, no printed override
#: clears a shrink refusal in such a Studio, and the recovery says so.
NO_GIT_SHRINK_TASK = "f015b4f74b73"


def _git(root: Path, *args: str):
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None


def _git_backed(root: Optional[Path] = None) -> bool:
    """A Studio whose tree git tracks: its index rebuild refuses while a tracked source
    is deleted and uncommitted, which is exactly what a recycle leaves behind.

    Decided the way tropo-rebuild-index decides git authority (`git -C <root> rev-parse
    HEAD`), never by a `.git` at the root: a Studio nested inside a repository has no
    `.git` of its own, and it got the no-git recovery, whose printed --apply then refused
    on the recycle's own uncommitted deletion (P1 re-verification, argus-a202 item 4)."""
    done = _git(root or VAULT_ROOT, "rev-parse", "HEAD")
    return bool(done is not None and done.returncode == 0)


def _blocking_paths(refusal: str) -> list:
    """The paths a source-completeness refusal names, in its own order.

    tropo-rebuild-index renders each as `<path> [<reason>]`, joined by ", ". A path may
    hold spaces (Argo tracks 210 such paths), so an entry runs from its separator to its
    " [", never only its last word (P1 re-verification, argus-a202 item 5)."""
    if "blocking paths" not in refusal:
        return []
    tail = refusal.split("blocking paths", 1)[1]
    tail = tail.split(":", 1)[1] if ":" in tail else tail
    return [match.group(1) for match in re.finditer(r"\s*(.+?) \[[^\]]+\](?:,|\.|;|$)", tail)]


def _as_words(paths) -> str:
    """Paths in a by-hand step: one that holds a space is quoted, so its end is plain."""
    import shlex
    return ", ".join(shlex.quote(p) if " " in p else p for p in paths)


def _commit_step(uid: str, paths, landed=()) -> str:
    """Paths relative to the Studio root, where the step runs: tropo-commit resolves a relative
    path from the current directory, so the same step works in a Studio nested in a repository.

    `landed`: the recycled sources among `paths`. Each is passed as `--landed-deletion`, so
    running the step a second time, after its deletion landed, reports it as already landed
    instead of refusing it as a typo. The relaxation is asked for by name, here only; every
    other tropo-commit call keeps the typo guard (argus-a202's re-verification, item 1)."""
    import shlex
    flags = "".join(f" --landed-deletion {shlex.quote(p)}" for p in landed)
    return (f'python3 vault/tools/tropo-commit.py -m "recycle {uid}: land the soft-delete '
            f'before the index rebuild"{flags} -- {" ".join(shlex.quote(p) for p in paths)}')


def _head_tracks(path: str, root: Optional[Path] = None) -> bool:
    """Whether HEAD holds `path` (Studio-relative; `ls-tree` reads it from the Studio root, so a
    Studio nested in a repository asks correctly). A source minted after the last commit and
    recycled before the next was never tracked: naming it in the commit step refused that step
    on its FIRST run as a typo (argus-a202's re-verification, item 4)."""
    done = _git(root or VAULT_ROOT, "ls-tree", "--name-only", "HEAD", "--", path)
    return bool(done is not None and done.returncode == 0 and done.stdout.strip())


def _bin_companions(paths, root: Optional[Path] = None) -> dict:
    """For each blocking path that is a recycled source (`vault/files/<name>`): its copy in
    the bin and that day's recycle.log. Landing only the source left the earlier recycle's
    bin copy untracked (P1 re-verification, the seq and shrink flows; argus-a202 item 1)."""
    root = root or VAULT_ROOT
    bins = root / "recycle" / "agent-deletions"
    found = {}
    for path in paths:
        if not path.startswith("vault/files/"):
            continue
        name = Path(path)
        pattern = f"{name.stem}.[0-9][0-9][0-9][0-9][0-9][0-9]{name.suffix}"
        copies = sorted(bins.glob(f"*/{name.name}")) + sorted(bins.glob(f"*/{pattern}"))
        extra = []
        for copy in copies:
            extra += [copy.relative_to(root).as_posix(), (copy.parent / "recycle.log").relative_to(root).as_posix()]
        if extra:
            found[path] = list(dict.fromkeys(extra))
    return found


#: Seconds the shrink guard's own dry run may take (a full dry run of Argo: about 30 s).
SHRINK_ASK_TIMEOUT_S = 300


class ShrinkVerdict(NamedTuple):
    """What the shrink guard said when asked whether a plain full --apply would pass it."""
    refuses: bool       # the guard's own preflight refused on the shrink floor
    line: str           # its refusal line; or, when it could not answer, why
    asked: bool = True  # False: the dry run could not answer (a timeout, another refusal)


def _ask_the_shrink_guard(root: Optional[Path] = None) -> ShrinkVerdict:
    """The shrink guard's own verdict on a plain full --apply: a dry run of the rebuild (no
    --apply), which writes nothing and preflights BOTH surfaces exactly as --apply does. The
    rebuild's provenance refusal applies to --apply only, so the dry run answers even while
    this recycle's deletion is uncommitted, and the shrink verdict never depends on that proof.

    This replaced a forecast that re-modelled the guard (the current surface only, and only
    rows whose file is gone). The rebuild preflights current and archive separately and counts
    a move between surfaces as a drop, so the forecast disagreed with it on archive recycles and
    surface moves, and its printed --apply re-refused (argus-a202's re-verification, item 2)."""
    import subprocess
    root = root or VAULT_ROOT
    script = root / "vault" / "tools" / "tropo-rebuild-index.py"
    try:
        done = subprocess.run([sys.executable, str(script), "--vault-path", str(root)], cwd=str(root),
                              capture_output=True, text=True, timeout=SHRINK_ASK_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        return ShrinkVerdict(False, f"its dry run did not finish: {exc}", asked=False)
    text = done.stderr + "\n" + done.stdout
    refusal = next((line.strip() for line in text.splitlines()
                    if "would shrink from protected baseline" in line), "")
    if refusal:
        return ShrinkVerdict(True, refusal)
    if done.returncode == 0:
        return ShrinkVerdict(False, "")
    first = next((line.strip() for line in done.stderr.splitlines() if line.strip()),
                 f"exit {done.returncode}")
    return ShrinkVerdict(False, f"its dry run refused first: {first}", asked=False)


def _no_git_shrink_note(verdict: Optional[ShrinkVerdict] = None) -> str:
    said = f"; the guard, asked by its own dry run: {verdict.line}" if verdict and verdict.refuses else ""
    return (f"without git, no shrink override can succeed here: lib/index_surfaces.py refuses every "
            f"floor lowering as derived from uncommitted inputs (task {NO_GIT_SHRINK_TASK}){said}. "
            f"The rows stay live until that is cured, or until enough recycled files are restored "
            f"from recycle/agent-deletions/ to bring the drop under the guard.")


#: Said wherever git may name paths that are not this recycle's.
SHARED_TREE_NOTE = ("if the rebuild names other paths, land or revert them first; in a shared tree "
                    "they may be another agent's work in progress, so ask, and never commit them for it")


def _guard_of(refusal: str) -> str:
    """Which guard refused, read from its own words."""
    if "would shrink from protected baseline" in refusal:
        return "shrink guard"
    if ("source inventory incomplete" in refusal
            or "exact derivation provenance is unavailable" in refusal):
        return "source-inventory guard"
    if "run a full --apply" in refusal:   # the drift guard, and any index refusal --remove re-raises
        return ("derivation-input guard" if "semantic derivation inputs changed" in refusal
                else "index refusal")
    return "unrecognised refusal"


def index_refusal_recovery(uid: str, refusal: str, *, git_backed: bool = False,
                           commit_paths=(), landed=(), companions=None, blocking=None,
                           shrink_verdict: Optional[ShrinkVerdict] = None) -> tuple:
    """(guard, steps, notes) for a refused `rebuild --remove` (f01510831290 item 2; gate R1-R3).

    `steps` are commands to run in order, exactly as printed; `notes` are what no
    command can say. Every printed step must be able to succeed (argus-a201's gate):

    - The recovery differs by guard, and re-running `--remove` cures none of them
      (T96: it said "run --remove by hand" for both, while the drift refusal it quoted
      said "run a full --apply").
    - R1: in a git-backed Studio the recycle's own deletion is uncommitted, and every
      rebuild refuses on it ("[deleted tracked source/input]"). So step 1 commits the
      recycle by pathspec; only then does the guard's own command succeed.
    - R2: without git, no shrink override can succeed (NO_GIT_SHRINK_TASK). Say so;
      never print a command that re-refuses.
    - R3: the source-inventory guard is known, not "unrecognised": land the named
      paths, then a full rebuild. `--remove` never cures it.
    - The commit step names THIS recycle's paths only. Every other path a refusal names
      becomes its own "land or revert" step: in a shared tree those are usually another
      agent's uncommitted work, and committing them under this recycle's name is the
      exact harm tropo-commit exists to prevent (measured on Argo 2026-09-28: a recycle's
      source-inventory refusal named the crew brief and three agents' files).
    - Re-verification (argus-a202's five): another recycle's source path is landed WITH its
      bin copy and log (`companions`), or its bin copy stays untracked.
    - The last re-verification (argus-a202, item 2): the final step is decided by the shrink
      guard ITSELF (`shrink_verdict`, its own dry run), never by a re-model of it. When the
      guard says a plain --apply would refuse, the final step in git is the adjudicated
      override the rebuild names, and without git there is no final command at all, only a
      note that is true. When the guard could not answer, the --apply is printed with a note
      that says so. `landed` names the recycled sources in `commit_paths`: the commit step
      passes them as `--landed-deletion`, so it can run twice (item 1).
    """
    rebuild = "python3 vault/tools/tropo-rebuild-index.py"
    override = (f"adjudicate the shrink, then: {rebuild} --apply --allow-index-shrink "
                "--shrink-authorization-uid <UID> --shrink-evidence-uid <UID>")
    own = list(dict.fromkeys(commit_paths))
    others = []
    for path in dict.fromkeys(_blocking_paths(refusal) if blocking is None else blocking):
        others += [path, *(companions or {}).get(path, [])]
    others = [p for p in dict.fromkeys(others) if p not in own]
    land_others = ([f"land or revert these first (not this recycle's): {_as_words(others)}"]
                   if others else [])
    land = land_others + ([_commit_step(uid, own, [p for p in landed if p in own])]
                          if (git_backed and own) else [])
    shared = [SHARED_TREE_NOTE] if git_backed else []
    guard = _guard_of(refusal)
    if guard == "unrecognised refusal":
        return (guard, land + [f"read the refusal, then retry: {rebuild} --remove {uid}"], shared)
    if shrink_verdict is not None and shrink_verdict.refuses:
        if not git_backed:
            return (guard, land_others, [_no_git_shrink_note(shrink_verdict)])
        said = f"the shrink guard, asked by its own dry run, refuses a plain --apply: {shrink_verdict.line}"
        return (guard, land + [override], shared + [said])
    notes = list(shared)
    if shrink_verdict is None or not shrink_verdict.asked:
        why = shrink_verdict.line if shrink_verdict is not None else "it was not asked"
        then = (f"then: {override}" if git_backed else _no_git_shrink_note())
        notes.append(f"the shrink guard could not say whether that --apply passes it ({why}); if it "
                     f"refuses on the shrink guard, {then}")
    return (guard, land + [f"{rebuild} --apply"], notes)


def _report_refused(uid: str, refusal: str) -> None:
    """The soft-delete completed and the index row did not go: a partial result, said at once.

    Stdout carries it, because stdout is what an operator and a calling agent read. The exit
    code is unchanged for now: a distinct code (the ruling's other half) would break
    lib/lock_transaction and tropo-folder, which read any non-zero as "not recycled" (caller
    audit, T95), so their fixes land first. The recovery is NOT printed here: it comes once,
    for the whole call, from _report_recovery."""
    first_line = next((line for line in refusal.splitlines() if line.strip()), "(no refusal text)")
    print(f"INDEX REMOVAL REFUSED {uid}: the file is recycled, but its index row is still live.")
    print(f"  refused by: {_guard_of(refusal)}: {first_line.strip()}")
    print(f"ERROR: {uid}'s index removal failed: {refusal.strip()}", file=sys.stderr)


def _report_recovery(refused: list, moved: list) -> None:
    """ONE recovery for the whole call, printed after its last recycle (argus-a202's
    re-verification, item 3). A recovery printed per refusal went stale as soon as the next
    recycle in the same call changed the tree: without git, the first block printed an
    --apply that could not succeed.

    `refused`: (uid, refusal) in order; the last refusal is the tree's state now, so it names
    the guard. `moved`: every path this call's recycles moved, refused or not; in git each
    one is uncommitted and blocks every rebuild, so the one commit step lands them all. A
    source HEAD never tracked is left out of it (item 4), and each tracked source is passed
    as a landed deletion, so the step can run twice (item 1). The final step is decided by
    the shrink guard's own dry run (item 2).

    The `recovery` label carries ONLY commands, runnable exactly as printed. A step in
    words (land or revert another path; adjudicate a shrink) prints as a `by-hand` step,
    numbered in the same order, and when nothing is runnable the line says so without
    wearing the label (argus-a202's re-verification, item 3 of the round before)."""
    git_backed = _git_backed()
    uids = [uid for uid, _ in refused]
    refusal = refused[-1][1]
    sources = {path for path in moved if not path.startswith("recycle/")}
    own = [path for path in dict.fromkeys(moved)
           if path not in sources or (git_backed and _head_tracks(path))]
    blocking = list(dict.fromkeys(path for _, text in refused for path in _blocking_paths(text)))
    verdict = None
    if _guard_of(refusal) != "unrecognised refusal":   # that recovery never reads the verdict
        print("asking the shrink guard for its own verdict (a dry run of the rebuild; about 30 s "
              "on a large Studio)...", file=sys.stderr)
        verdict = _ask_the_shrink_guard()
    guard, steps, notes = index_refusal_recovery(
        " ".join(uids), refusal, git_backed=git_backed, commit_paths=own,
        landed=[path for path in own if path in sources], companions=_bin_companions(blocking),
        blocking=blocking, shrink_verdict=verdict)
    if len(refused) > 1:
        print(f"RECOVERY for {len(refused)} refused index removals ({', '.join(uids)}), "
              f"read from the last refusal ({guard}):")
    for number, step in enumerate(steps, 1):
        label = "recovery" if step.startswith("python3 ") else "by-hand"
        print(f"  {label} step {number}: {step}" if len(steps) > 1 else f"  {label}:   {step}")
    if not any(step.startswith("python3 ") for step in steps):
        print("  no recovery command this tool can print: see the note")
    for note in notes:
        print(f"  note:       {note}")
    print("Recovery: " + (" THEN ".join(steps) or "none printable") + "".join(f"\nNote: {n}" for n in notes),
          file=sys.stderr)


def _remove_from_index(uid: str) -> Optional[str]:
    """Governed Autonomy S2 (bba40cd7): write-owns-its-update, deletion side --
    soft-deleted entries must not linger as live index rows until the next full
    rebuild. Calls `rebuild --remove` (the deletion counterpart to `--only`,
    since recycle's whole point is that the source file no longer exists to
    re-derive from). Best-effort but loud on failure: the refusal is returned for
    the caller to report, and None when the row went (or there is no rebuild)."""
    rebuild_script = VAULT_ROOT / "vault" / "tools" / "tropo-rebuild-index.py"
    if not rebuild_script.is_file():
        return None
    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, str(rebuild_script), "--remove", uid],
            cwd=str(VAULT_ROOT), capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            return f"(exit {result.returncode}) {result.stderr.strip()}"
    except Exception as e:
        return f"crashed: {e}"
    return None


def recycle_uid(uid: str, reason: str, dest_dir: Path, moved: Optional[list] = None) -> tuple[bool, str]:
    """Soft-delete by UID — searches uid_search_paths() for <uid>.md.

    `moved`, when given, receives the Studio-relative paths this gesture changed (the
    source it deleted, the recycle-bin copy, the log), so a refused index removal can
    name exactly what to commit (P1 gate R1).

    S6 fix (v1.80): also accepts an explicit path argument when ``uid`` contains
    a path separator. This lets callers outside vault/files/ (e.g. vault/playbooks/,
    vault/tools/, templated folders) use the same soft-delete discipline without
    requiring the file to live in one of the predefined search directories.
    The ``uid`` token in that case is the full or relative-to-vault-root path;
    the UID is extracted from the filename stem for the log entry.
    """
    # S6: if the argument looks like a path (contains '/' or '.md'), resolve it directly.
    if "/" in uid or uid.endswith(".md"):
        # Explicit path mode
        raw_path = uid.rstrip("/")
        # S6(c) fix (v1.85, 66b6f3e8): try the path exactly as given FIRST — a caller
        # may name a non-.md governed artifact directly (e.g. vault/00-graph-registry.jsonl,
        # a vault/tools/*.py script). Pre-fix, this branch unconditionally forced a `.md`
        # suffix onto every non-.md arg, so `foo.jsonl` was searched for as `foo.jsonl.md`
        # (never exists) and silently SKIPped — "never rm, always tropo-recycle.py" has no
        # markdown-only carve-out (SELF-HEALING.md), so any governed file must resolve.
        # Only fall back to appending `.md` for a genuinely bare/extension-less path (the
        # original S6 convenience: `agents/sa/foo/foo` -> `agents/sa/foo/foo.md`).
        path_variants = [raw_path]
        if not raw_path.endswith(".md") and not Path(raw_path).suffix:
            path_variants.append(raw_path + ".md")
        src = None
        # S6(b) fix (v1.80): also try the canonical search dirs as bases — so a bare
        # `<uid>.md` arg with no directory component (which is path-shaped per the `.md`
        # suffix, and therefore no longer pre-stripped in main()) still resolves the same
        # way it always has.
        for base in [VAULT_ROOT, Path.cwd(), *uid_search_paths()]:
            for variant in path_variants:
                candidate = base / variant if not Path(variant).is_absolute() else Path(variant)
                if candidate.exists():
                    src = candidate
                    break
            if src is not None:
                break
        if src is None:
            return False, f"  SKIP {uid}: explicit path not found on disk"
        # Use the stem as the UID token for the log entry
        uid = src.stem
    else:
        search_paths = uid_search_paths()
        # BARE FAST PATH, then SLUG-ANCHORED. Until 2026-09-02 this searched for
        # `<uid>.md` and nothing else, so every readable-named governed file — which is
        # what `tropo-mint-id.py --title` now produces — was invisible to the canonical
        # deletion path. The canonical AUTHORING path was making files the canonical
        # DELETION path could not address by uid, and the failure was quiet: SKIP,
        # `Recycled 0/1`, exit 0. Deletion Discipline (0aefe71d) says never `rm`, always
        # recycle, so the honest end of that road is somebody reaching for `rm` — the one
        # thing the discipline exists to prevent. Filed by argus-a167 (f0150ba5074d) after
        # recycling a probe one minute after minting it.
        #
        # `*-<uid>.md` plus an exact `-<uid>` stem check is ANCHORING, not parsing: the
        # uid is already known here, so there is nothing to infer and no second filename
        # parser is introduced. `_governed_fp` in the rebuild learned this same resolution
        # when readable minting shipped; the recycler is the third reader of "what a
        # governed file is called" and was the one nobody migrated.
        matches = [d / f"{uid}.md" for d in search_paths if (d / f"{uid}.md").exists()]
        for d in search_paths:
            for candidate in sorted(d.glob(f"*-{uid}.md")):
                if candidate.stem.endswith(f"-{uid}") and candidate not in matches:
                    matches.append(candidate)
        if len(matches) > 1:
            # UIDs are unique by OS invariant, so two homes for one UID is drift, and
            # picking the first silently would soft-delete a file the caller did not name.
            where = ", ".join(str(m.relative_to(VAULT_ROOT)) for m in matches)
            return False, (
                f"  REFUSED {uid}: resolves in {len(matches)} directories ({where}). "
                f"Pass the explicit path of the one you mean."
            )
        if not matches:
            searched = ", ".join(str(p.relative_to(VAULT_ROOT)) for p in search_paths)
            return False, f"  SKIP {uid}: source not found (searched: {searched})"
        src = matches[0]
    # Non-.md governed artifacts keep their real extension in the recycle bin (a .jsonl
    # file silently renamed to .md would misrepresent its own type); the existing <uid>.md
    # convention is unchanged for the primary markdown case (both explicit-path .md hits
    # and every bare-UID lookup, which only ever resolves a <uid>.md candidate above).
    # PRESERVE THE READABLE NAME. The explicit-path branch above sets `uid = src.stem`,
    # so a slug-named file recycled BY PATH lands in the bin under its full readable
    # name. If the uid branch forced `<uid>.md` the same file would land under two
    # different names depending on which argument the caller used — one fact, two
    # behaviours, in the tool whose whole job is that nothing is lost.
    dest_name = src.name
    dest = dest_dir / dest_name
    if dest.exists():
        suffix = time.strftime("%H%M%S")
        dest = dest_dir / f"{Path(dest_name).stem}.{suffix}{Path(dest_name).suffix}"
    try:
        src.rename(dest)
    except OSError as e:
        return False, f"  FAIL {uid}: {e}"
    log_entry = (
        f"{NOW}\tuid:{uid}\treason:{reason}"
        f"\tmoved_from:{src.relative_to(VAULT_ROOT)}"
        f"\tmoved_to:{dest.relative_to(VAULT_ROOT)}\n"
    )
    log_path = dest_dir / "recycle.log"
    with log_path.open("a") as f:
        f.write(log_entry)
    if moved is not None:
        moved.extend(p.relative_to(VAULT_ROOT).as_posix() for p in (src, dest, log_path))
    return True, f"  RECYCLED {uid} → {dest.relative_to(VAULT_ROOT)}"


def main():
    parser = argparse.ArgumentParser(
        description="Soft-delete vault/files/<uid>.md entries to recycle/agent-deletions/<date>/.",
        epilog="Vault deletion discipline: never `rm` files in vault/files/; "
               "always use this gesture. Recovery is mv back.",
    )
    parser.add_argument("uids", nargs="*", help="8-hex UID(s) to recycle (one or more)")
    parser.add_argument("--stdin", action="store_true", help="Read UIDs from stdin (one per line)")
    parser.add_argument("--reason", default="agent-cleanup",
                        help="Free-text reason for the log entry")
    parser.add_argument("--force", action="store_true",
                        help="Skip inbound-ref guard and recycle even if referenced (use with care)")
    args = parser.parse_args()

    uids = list(args.uids)
    if args.stdin:
        uids.extend(line.strip() for line in sys.stdin if line.strip())
    if not uids:
        parser.error("provide UIDs as args, --stdin, or both")

    dest_dir = RECYCLE_ROOT / "agent-deletions" / TODAY
    dest_dir.mkdir(parents=True, exist_ok=True)

    successes = 0
    failures = 0
    moved_by_this_call: list = []   # every path this call's recycles moved (P1 item 3)
    refused: list = []              # (uid, refusal) for each index removal refused
    for raw in uids:
        # S6(b) fix (v1.80): do NOT reduce path-shaped args ('/' or trailing '.md') to a
        # bare UID stem here — recycle_uid()'s explicit-path branch (S6 fix) needs the
        # original path intact to detect and resolve it. The prior pre-strip stripped
        # every such arg down to a bare stem BEFORE recycle_uid ever saw it, so that
        # branch (recycle_uid lines ~105-132) was permanently unreachable dead code:
        # `agents/sa/foo/foo.md` became `foo`, which then fails recycle_uid's bare-UID
        # lookup (no search dir has `foo.md`) instead of resolving the real path.
        #
        # `uid_str` below is a SEPARATE bare-UID derivation used only for the inbound-ref
        # guard (which needs an 8-hex UID to look up in the index) and for event logging;
        # it does not affect what gets passed to recycle_uid.
        uid_str = raw.rsplit("/", 1)[-1]
        if uid_str.endswith(".md"):
            uid_str = uid_str[:-3]

        # S7 (2784b2d8, v1.80): inbound-ref guard — refuse to recycle a node that other
        # vault entries reference. The guard is fail-loud (lists the referencing entries)
        # so the caller can resolve the references before recycling, preserving lineage.
        # Bypass with --force if the references have already been resolved / are stale.
        if not args.force:
            # Only check 8-hex UIDs (not explicit paths whose stem isn't itself a UID)
            if re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", uid_str):  # accepts-both
                inbound = _find_inbound_refs(uid_str)
                if inbound:
                    print(f"  REFUSED {uid_str}: referenced by {len(inbound)} vault entry/entries "
                          f"(S7 inbound-ref guard). Resolve references before recycling, or use --force.",
                          file=sys.stderr)
                    for ref in inbound[:5]:
                        print(f"    → {ref}", file=sys.stderr)
                    if len(inbound) > 5:
                        print(f"    ... and {len(inbound) - 5} more", file=sys.stderr)
                    failures += 1
                    continue

        moved: list = []
        ok, msg = recycle_uid(raw, args.reason, dest_dir, moved=moved)
        print(msg, file=(sys.stdout if ok else sys.stderr))
        if ok:
            successes += 1
            moved_by_this_call += moved
            if re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", uid_str):  # accepts-both
                refusal = _remove_from_index(uid_str)
                if refusal:
                    _report_refused(uid_str, refusal)
                    refused.append((uid_str, refusal))
            # C.3 — Stream C auto-emission: tropo.substrate.recycled (v1.58)
            try:
                _scripts = Path(__file__).resolve().parents[2] / ".tropo" / "scripts"
                if str(_scripts) not in sys.path:
                    sys.path.insert(0, str(_scripts))
                from lib.event_emitter import auto_emit
                auto_emit("tropo.substrate.recycled", "/tools/tropo-recycle", "123e12e7",
                          lifecycle="evergreen",
                          data={"uid": uid_str, "reason": args.reason})
            except Exception:
                pass
        else:
            failures += 1

    if refused:
        _report_recovery(refused, moved_by_this_call)
    print(
        f"\nRecycled {successes}/{len(uids)} UIDs to "
        f"{dest_dir.relative_to(VAULT_ROOT)}",
        file=sys.stderr,
    )
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
