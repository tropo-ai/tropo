"""Take the next id above what origin/main already holds (task f015be998a98).

THE DEFECT. The event writer took `max(local_seq) + 1` from the local stream file, and the list writer took
`r<max> + 1` from the local list file. A neighbour's operation on the shared primary can rewind the uncommitted tail
of a local file; the next write then mints an id origin already holds, and a raw push puts a duplicate into an
append-only stream. It happened twice in one night (Talos T107 and Argus A209, 2026-10-06), and both times a guard in
a PUBLISHING script caught it, never the writer.

THE RULE.
  Stream: if origin/main holds a copy of this stream, the local file must be a prefix-extension of it (every line of
  origin's copy, in order, then lines only this tree holds). A file that is not one (rewound, or diverged) never
  receives a new line: `RewoundFile` names both line counts, the first line that differs and the way forward. A
  duplicate id inside the file is refused the same way. The next number is above every id in the union.
  List: rows are edited in place, so a list is not a prefix. Its rule is on ids: the next id is above the highest of
  this file and origin's copy, and a list that lacks an id origin holds is refused by the caller (`RowId.refusal`).
  Nothing to compare (not a git Studio, no origin/main, a file origin has never seen): silent, as before.
  Git cannot answer (not installed, a broken repository, a timeout): ONE warning, and the local maximum is used. The
  writer is never refused for lack of an answer.

WHAT THIS READS. Only the LOCAL `refs/remotes/origin/main`, never the network: a stale ref cannot cause a false
refusal (origin's copy only ever grows by appending), it can only miss a newer line, and a fetch inside a writer would
make every emit wait on the network. `tropo-sync.py` and the emit tool's own push keep the ref fresh.

An allocator only. It writes nothing and repairs nothing: the way forward is named in the refusal.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

ORIGIN_NAME = "origin/main"
ORIGIN_REF = "refs/remotes/origin/main"
GIT_TIMEOUT_SECONDS = 20

_SEQ_TAIL = re.compile(r"_(\d{1,12})$")


class RewoundFile(Exception):
    """The local file is not safe to take an id from. Nothing was written; the message names the way forward.

    `reason` is one of "rewound", "diverged" or "duplicate-id".
    """

    def __init__(self, message: str, *, reason: str, rel: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.rel = rel


class OriginCopy(NamedTuple):
    state: str        # "none" (nothing to compare), "text" (origin's copy), "error" (git could not answer)
    text: str = ""
    why: str = ""


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    # A caller's GIT_DIR / GIT_INDEX_FILE would point git at someone else's repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, env=env,
                          stdin=subprocess.DEVNULL, timeout=GIT_TIMEOUT_SECONDS)


def _rel(root: Path, path: Path) -> str | None:
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return None


def _carries_dot_git(root: Path) -> bool:
    here = Path(root).resolve()
    return any((candidate / ".git").exists() for candidate in (here, *here.parents))


def origin_copy(root: Path, path: Path) -> OriginCopy:
    """What origin/main holds for `path`: its text, nothing to compare, or an honest "could not read"."""
    rel = _rel(root, path)
    if rel is None:
        return OriginCopy("none")
    try:
        inside = _git(root, "rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0:
            if _carries_dot_git(root):
                return OriginCopy("error", why=f"git could not open this repository (exit {inside.returncode})")
            return OriginCopy("none")                                  # not a git Studio
        if inside.stdout.strip() != b"true":
            return OriginCopy("none")
        ref = _git(root, "rev-parse", "--verify", "--quiet", f"{ORIGIN_REF}^{{commit}}")
        if ref.returncode == 1:
            return OriginCopy("none")                                  # no origin/main in this clone
        if ref.returncode != 0:
            return OriginCopy("error", why=f"git rev-parse exited {ref.returncode}")
        listed = _git(root, "ls-tree", ORIGIN_REF, "--", rel)
        if listed.returncode != 0:
            return OriginCopy("error", why=f"git ls-tree exited {listed.returncode}")
        entry = listed.stdout.decode("utf-8", "replace").strip()
        if not entry:
            return OriginCopy("none")                                  # a file origin has never seen
        meta = entry.partition("\t")[0].split()
        if len(meta) != 3 or meta[1] != "blob":
            return OriginCopy("error", why="origin's entry for this path is not a file")
        blob = _git(root, "cat-file", "blob", meta[2])
        if blob.returncode != 0:
            return OriginCopy("error", why=f"git cat-file exited {blob.returncode}")
        return OriginCopy("text", text=blob.stdout.decode("utf-8", "replace"))
    except FileNotFoundError:
        return OriginCopy("error", why="git is not installed")
    except subprocess.TimeoutExpired:
        return OriginCopy("error", why=f"git did not answer in {GIT_TIMEOUT_SECONDS} seconds")
    except OSError as exc:
        return OriginCopy("error", why=f"git could not run: {exc}")


def _warn_unreadable(rel: str, why: str) -> None:
    print(f"WARNING: could not read {ORIGIN_NAME}'s copy of {rel} ({why}); the next id comes from this file "
          f"alone, so an id origin already holds cannot be ruled out.", file=sys.stderr)


def _lines(text_lines) -> list[str]:
    """Lines without their newline, blank lines dropped (a blank line carries no id)."""
    out = []
    for raw in text_lines:
        line = raw.rstrip("\r\n")
        if line.strip():
            out.append(line)
    return out


def _event_id(line: str) -> str:
    try:
        event = json.loads(line)
    except ValueError:
        return ""
    if not isinstance(event, dict):
        return ""
    return str(event.get("event_uid") or event.get("id") or "")


def _event_seq(line: str) -> int:
    """The number an event holds, from `local_seq` or, failing that, from the tail of its own id."""
    try:
        event = json.loads(line)
    except ValueError:
        return 0
    if not isinstance(event, dict):
        return 0
    best = 0
    try:
        best = int(event.get("local_seq", 0))
    except (TypeError, ValueError):
        pass
    tail = _SEQ_TAIL.search(str(event.get("event_uid") or event.get("id") or ""))
    return max(best, int(tail.group(1))) if tail else best


def _refusal(rel: str, reason: str, message: str) -> RewoundFile:
    return RewoundFile(message, reason=reason, rel=rel)


def stream_next_seq(root: Path, path: Path, local_lines) -> int:
    """The next local_seq for a stream, or `RewoundFile` when the file must not be appended to.

    `local_lines` are the lines already read under the stream's lock (newlines allowed).
    """
    rel = _rel(root, path) or Path(path).name
    local = _lines(local_lines)
    seen: dict[str, int] = {}
    for number, line in enumerate(local, 1):
        uid = _event_id(line)
        if not uid:
            continue
        if uid in seen:
            raise _refusal(
                rel, "duplicate-id",
                f"{rel} holds the id {uid} twice (lines {seen[uid]} and {number}), so the file cannot say which "
                f"event an id names. Nothing was written. Way forward: compare it with `git show {ORIGIN_NAME}:{rel}` "
                f"and keep one line per id (a copy first: nothing here repairs a stream for you).")
        seen[uid] = number
    copy = origin_copy(root, path)
    origin: list[str] = []
    if copy.state == "error":
        _warn_unreadable(rel, copy.why)
    elif copy.state == "text":
        origin = _lines(copy.text.split("\n"))
    if origin:
        head = local[:len(origin)]
        if head != origin:
            first = next((i for i, (mine, theirs) in enumerate(zip(local, origin), 1) if mine != theirs), None)
            if first is None:
                first = len(local) + 1
                detail = f"it stops before line {first}, which origin holds"
                reason = "rewound"
            else:
                detail = f"line {first} differs from origin's"
                reason = "diverged"
            raise _refusal(
                rel, reason,
                f"{rel} holds {len(local)} line(s) and {ORIGIN_NAME}'s copy holds {len(origin)} line(s); this file "
                f"is not an extension of origin's copy ({detail}), so an id minted from it could repeat one origin "
                f"already holds. Nothing was written. Way forward: keep a copy of this file (cp {rel} {rel}.mine), "
                f"restore origin's (git show {ORIGIN_NAME}:{rel} > {rel}), then re-emit the events only the copy held.")
    # When origin has a copy, the guard above has just shown its lines are the first lines of `local`, so the highest
    # number in `local` is the highest in the union. When origin has none, or git could not say, local is all there is.
    return max((_event_seq(line) for line in local), default=0) + 1


class RowId(NamedTuple):
    item_id: str
    missing: list          # ids origin's copy holds that this file lacks, lowest first
    refusal: str | None    # a sentence for the caller to refuse with, or None


def _row_ids(lines) -> list[str]:
    ids = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("item_id") is not None:
            ids.append(str(row["item_id"]))
    return ids


def _number(item_id: str, prefix: str) -> int | None:
    if item_id.startswith(prefix) and item_id[len(prefix):].isdigit():
        return int(item_id[len(prefix):])
    return None


def next_row_id(root: Path, path: Path, rows: list, prefix: str = "r") -> RowId:
    """The next `<prefix><n>` above the highest of this list AND origin's copy of it."""
    rel = _rel(root, path) or Path(path).name
    local_ids = [str(row.get("item_id")) for row in rows if isinstance(row, dict) and row.get("item_id") is not None]
    copy = origin_copy(root, path)
    origin_ids: list[str] = []
    if copy.state == "error":
        _warn_unreadable(rel, copy.why)
    elif copy.state == "text":
        origin_ids = _row_ids(_lines(copy.text.split("\n")))
    held = set(local_ids)
    missing = sorted({i for i in origin_ids if i not in held}, key=lambda i: (_number(i, prefix) is None, _number(i, prefix) or 0, i))
    highest = max((n for n in (_number(i, prefix) for i in local_ids + origin_ids) if n is not None), default=0)
    refusal = None
    if missing:
        shown = ", ".join(missing[:8]) + (f" and {len(missing) - 8} more" if len(missing) > 8 else "")
        refusal = (f"{rel} lacks {len(missing)} row id(s) that {ORIGIN_NAME}'s copy holds ({shown}), so a row added "
                   f"here could take an id origin already holds. Nothing was written. Way forward: "
                   f"`git show {ORIGIN_NAME}:{rel}` shows them; keep a copy of this file, restore origin's "
                   f"(git show {ORIGIN_NAME}:{rel} > {rel}), then re-add the rows only the copy held.")
    return RowId(f"{prefix}{highest + 1}", missing, refusal)
