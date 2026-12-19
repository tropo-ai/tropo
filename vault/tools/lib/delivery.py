"""f015b9c72cd2: an event is sent when it is on origin, and the tool that wrote it says which.

`deliver(root, tip, own)` pushes one VERIFIED tip to origin/main and checks origin holds it. It never merges, rebases,
forces or pushes a commit made after the tip it was given.

A push also publishes every unsent commit below the tip, and in a shared folder those are usually someone else's.
They travel only when all of this holds (Argus A228, evt_b51c083be28ac6fe_00004095 and 00004097):

* the Studio grants it: `.tropo-studio/delivery.json` says `"carry_unsent_event_commits": true` (absent is no);
* this is a primary checkout on main, not a linked worktree;
* EVERY commit below is event traffic only: one parent; only lines ADDED to event streams and tool-call logs, at
  least one of them a stream; and no `Delivery: held` line in its message (the author's opt-out).

Anything else is not pushed, and the answer names each commit in the way and why.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import time

SETTING = ".tropo-studio/delivery.json"
HELD = re.compile(r"^Delivery:\s*held\s*$", re.I | re.M)
STREAM = re.compile(r"^vault/events/(streams/[^/]+\.jsonl|00-events\.jsonl)$")
TOOL_LOG = re.compile(r"^\.tropo-studio/tool-log/.+\.jsonl$")
SENT = "SENT (on origin/main)"
MESSAGES = ("tropo.message.sent", "tropo.message.replied")  # what someone is waiting on
SINGLE_LOG = "vault/events/00-events.jsonl"  # every sender's events, before a Studio moves to per-writer streams
LATE_AFTER_S = 180
ALERTED = ".tropo/flags/unsent-alerted.{}.json"


def _git(root, *args, timeout=180):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=timeout)


def _out(done):
    return done.stdout.decode("utf-8", "replace").strip()


def _why(done):
    said = done.stderr.decode("utf-8", "replace").strip().splitlines()
    return (said[-1] if said else f"exit {done.returncode}")[:200]


def has_origin(root, remote="origin", branch="main"):
    """Whether there is anywhere to send: a git tree that has seen `remote/branch`."""
    try:
        return _git(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{branch}").returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _unsent(root, remote, branch):
    """The events (parsed) this folder holds that `remote/branch` (as last fetched) does not, committed or not. None
    when that cannot be told (no origin, or git cannot answer)."""
    root = Path(root)
    if not has_origin(root, remote, branch):
        return None
    try:
        changed = _git(root, "diff", "--no-color", "--unified=0", f"{remote}/{branch}", "--", "vault/events")
        untracked = _git(root, "ls-files", "-z", "--others", "--exclude-standard", "--", "vault/events")
        if changed.returncode or untracked.returncode:
            return None
        added = [line[1:] for line in changed.stdout.decode("utf-8", "replace").splitlines() if line.startswith("+{")]
        for name in untracked.stdout.decode("utf-8", "replace").split("\x00"):
            if STREAM.match(name):
                added += (root / name).read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    found = []
    for line in added:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            found.append(event)
    return found


def _events(text):
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def _local(root, relative, ids):
    """{id: event} for these ids as this folder holds them; the newest line wins."""
    try:
        text = (Path(root) / relative).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    wanted = set(ids)
    return {event["id"]: event for event in _events(text) if event.get("id") in wanted}


def written_stream(root, event_id):
    """The event file (relative to `root`) holding `event_id`, or None. An id of the form evt_<writer>_<n> names its
    writer's stream; a bare number is the single log a Studio uses before it moves to streams (every shipped box)."""
    event_id = str(event_id or "")
    found = re.fullmatch(r"evt_([0-9a-f]+)_\d+", event_id)
    if found:
        relative = f"vault/events/streams/{found.group(1)}.jsonl"
    elif event_id.isdigit():
        relative = "vault/events/00-events.jsonl"
    else:
        return None
    return relative if event_id in _local(root, relative, [event_id]) else None


def on_origin(root, relative, ids, *, remote="origin", branch="main"):
    """Whether `remote/branch` (as last fetched) holds every one of these events: the SAME events, not just the same
    ids, because a bare-number id can be another clone's event. False when git cannot say."""
    mine = _local(root, relative, ids)
    if not ids or set(mine) != set(ids):
        return False
    try:
        done = _git(root, "show", f"{remote}/{branch}:{relative}")
    except (OSError, subprocess.SubprocessError):
        return False
    if done.returncode != 0:
        return False
    theirs = [event for event in _events(done.stdout.decode("utf-8", "replace")) if event.get("id") in mine]
    return all(event in theirs for event in mine.values())


def hand_lead(why):
    """The words before a hand command when the refusal held something else back: that command would publish it, so it
    is never offered as the plain next step. "" for any other failure."""
    return "Only if everything named is meant to be published: " if "may not travel" in why else ""


def send_advice(root, *, remote="origin", branch="main"):
    """The hand command for an event that is committed and unsent. Pushing HEAD publishes every unsent commit, so the
    ones that are not events are named first, on `branch` or off it."""
    command = f"git fetch {remote} && git merge --no-edit {remote}/{branch} && git push {remote} HEAD:{branch}"
    try:
        listed = _git(root, "rev-list", "--no-merges", f"{remote}/{branch}..HEAD")
        others = [c for c in _out(listed).split() if not_event_traffic(root, c)]
        if not others:
            return command
        named = "; ".join(_out(_git(root, "log", "-1", "--format=%h %s", c))[:60] for c in others[:3])
    except (OSError, subprocess.SubprocessError):
        return command
    return (f"pushing would also publish {len(others)} commit(s) that are not events ({named}). Only if they are meant "
            f"for {branch}: {command}")


def shared_log_blocker(root, relative, ids, *, rev=None, remote="origin", branch="main"):
    """Why the shared log may not travel for `ids` alone, or "". `rev` reads the copy a commit holds (what a push would
    publish) instead of the working file. Fails closed: a copy that cannot be read is a reason, never an empty answer."""
    ref = f"{remote}/{branch}"
    try:
        if rev is None:
            mine = (Path(root) / relative).read_bytes().decode("utf-8")
        else:
            held = _git(root, "show", f"{rev}:{relative}")
            if held.returncode != 0:
                raise OSError(_why(held))
            mine = held.stdout.decode("utf-8")
        done = _git(root, "show", f"{ref}:{relative}")
        if done.returncode == 0:
            theirs = done.stdout.decode("utf-8")
        else:
            listed = _git(root, "ls-tree", "--name-only", ref, "--", relative)
            if listed.returncode != 0 or listed.stdout.strip():
                raise OSError(_why(done))
            theirs = ""  # origin has no such file yet
    except (OSError, UnicodeError, subprocess.SubprocessError) as error:
        return f"the shared log could not be read ({type(error).__name__}), so it may not travel"
    have = Counter(line for line in theirs.splitlines() if line.strip())
    others, wanted = [], set(ids)
    for line in mine.splitlines():
        if not line.strip():
            continue
        if have[line] > 0:
            have[line] -= 1
            continue
        try:
            event = json.loads(line)
            if event.get("id") not in wanted:
                others.append(f"{event.get('id')} from {event.get('source')}")
        except (ValueError, AttributeError, TypeError):
            others.append("a line that cannot be read")
    if not others:
        return ""
    return (f"the shared log holds {len(others)} other unsent event(s) that may not travel with this one "
            f"({'; '.join(others[:3])}); this Studio does not grant carrying them ({SETTING})")


@contextmanager
def _writer_lock(path, wait=30.0):
    """The lock every writer of the single log takes to append (tropo-emit-event), so nothing is added between the
    check and the commit. Local only: never held across the network."""
    import fcntl  # the emit tool already requires it
    with open(path, "a+", encoding="utf-8") as handle:
        until = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    raise
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def send_written(root, sender, relative, ids, *, message=False, remote="origin", branch="main"):
    """Deliver events that are ALREADY written: commit the one event file and push it, or push the commit an earlier try
    made, or find origin already holds them. It never writes an event, so running it again cannot post one twice.
    Returns (sent, text, sha): `sha` names the unsent commit when there is one.

    `message` is an ordinary message, delivered as it was before (f015b9c72cd2). Anything else, on the single log that
    every sender shares, may not take other unsent lines with it unless the Studio's carry grant covers them
    (Argus A228, evt_b51c083be28ac6fe_00004140): it is refused before anything is committed.

    Accepted residual (evt_b51c083be28ac6fe_00004145): a writer that ignores the writers' lock can add a line between the
    check and the commit. The push is still refused, but a local, unpushed commit then holds that line."""
    sent, text, sha = _send_written(Path(root), sender, relative, ids, message, remote, branch)
    if not sent:
        # Another run may have delivered these while this one failed (a rejected or timed-out push): say what is true now.
        try:
            _git(root, "fetch", "-q", remote)
        except (OSError, subprocess.SubprocessError):
            pass
        if on_origin(root, relative, ids, remote=remote, branch=branch):
            return True, SENT, ""
    return sent, text, sha


def _send_written(root, sender, relative, ids, message, remote, branch):
    from lib import scoped_commit
    integration = scoped_commit.integrate_before_commit(root, remote, branch)
    if on_origin(root, relative, ids, remote=remote, branch=branch):
        return True, SENT, ""
    if not integration.ok:
        return False, integration.detail[:200], ""
    held = _git(root, "show", f"HEAD:{relative}")
    mine = _local(root, relative, ids)  # ONE read: these files run to thousands of events (Argus A228, 4153)
    wanted = set(ids)
    there = ([e for e in _events(held.stdout.decode("utf-8", "replace")) if e.get("id") in wanted]
             if held.returncode == 0 else [])
    committed = held.returncode == 0 and set(mine) == wanted and all(event in there for event in mine.values())
    guarded = not message and relative == SINGLE_LOG and not (carry_granted(root) and is_primary(root))
    made = None
    if not committed:
        try:
            with _writer_lock(root / relative) if guarded else nullcontext():
                blocker = shared_log_blocker(root, relative, ids, remote=remote, branch=branch) if guarded else ""
                if blocker:
                    return False, blocker, ""
                made = scoped_commit.commit_paths(root, [relative], f"{sender}: send {' '.join(ids)}")
        except OSError as error:
            return False, f"the shared log could not be locked ({type(error).__name__}), so nothing was committed", ""
    if made and made.status not in (scoped_commit.COMMITTED, scoped_commit.NOTHING):
        return False, f"not committed ({made.detail[:160]})", ""
    fresh = made.sha if made else ""
    listed = _git(root, "log", "--format=%H%x00%s", f"{remote}/{branch}..HEAD", "--", relative)
    unsent = [line.partition("\x00")[::2] for line in _out(listed).splitlines()]  # newest first
    # Its own commits are the one made just now, and one an earlier try of this same send made (named for one of these
    # ids, and event traffic only). Anything else below travels by the carry rules, which this does not widen.
    own = [sha for sha, subject in unsent if sha == fresh or (
        subject.startswith(f"{sender}: send ") and set(subject.split()) & set(ids)
        and not_event_traffic(root, sha) is None)]
    tip = fresh or (own[0] if own else (unsent[0][0] if unsent else ""))
    if not tip:
        return False, f"{relative} has nothing to commit and no unsent commit, yet origin does not hold the event", ""
    if guarded:  # what would actually be published, whoever committed it and whenever a line arrived
        blocker = shared_log_blocker(root, relative, ids, rev=tip, remote=remote, branch=branch)
        if blocker:
            return False, blocker, tip
    sent, text = deliver(root, tip, own, remote=remote, branch=branch)
    return sent, text, ("" if sent else tip)


def _by_sender(events):
    found = {}
    for event in events:
        sender = str(event.get("source") or "unknown").rsplit("/", 1)[-1]
        found[sender] = found.get(sender, 0) + 1
    return found


def unsent_events(root, remote="origin", branch="main"):
    """{sender: count} of the events that never left, or None when that cannot be told."""
    events = _unsent(root, remote, branch)
    return None if events is None else _by_sender(events)


def overdue(root, watcher, remote="origin", branch="main", *, now=None):
    """The local alert (Argus A228's condition: a blocked send must be seen without waiting for origin, which by
    definition does not move). {sender: count} of MESSAGES unsent for over LATE_AFTER_S that this watcher has not been
    told about, and records that it now has; None when there are none. Reads only; pushes nothing."""
    events = _unsent(root, remote, branch)
    if not events:
        return None
    now = now or datetime.now(timezone.utc)
    told_file = Path(root) / ALERTED.format(watcher)
    try:
        told = set(json.loads(told_file.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        told = set()
    late = []
    for event in events:
        if event.get("type") not in MESSAGES or str(event.get("id")) in told:
            continue
        try:
            sent_at = datetime.strptime(str(event.get("time")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            sent_at = None  # a time that cannot be read is not a reason to stay quiet
        if sent_at is None or (now - sent_at).total_seconds() > LATE_AFTER_S:
            late.append(event)
    if not late:
        return None
    try:
        told_file.parent.mkdir(parents=True, exist_ok=True)
        told_file.write_text(json.dumps(sorted(told | {str(e.get("id")) for e in late})), encoding="utf-8")
    except OSError:
        pass  # told again next time is better than not told
    return _by_sender(late)


def unsent_line(root):
    """The status report's line about events that never left, or None when there are none to report."""
    found = unsent_events(root)
    if not found:
        return None
    who = ", ".join(f"{name} {count}" for name, count in sorted(found.items()))
    return (f"  !! NOT SENT: {sum(found.values())} event(s) in this folder are not on origin/main as last fetched "
            f"({who}). Each sender: commit your stream file with tropo-commit.py --push.")


def carry_granted(root):
    try:
        said = json.loads((Path(root) / SETTING).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(said, dict) and said.get("carry_unsent_event_commits") is True


def is_primary(root):
    done = _git(root, "rev-parse", "--absolute-git-dir", "--git-common-dir")
    lines = _out(done).splitlines()
    if done.returncode != 0 or len(lines) != 2:
        return False
    common = Path(lines[1])
    return Path(lines[0]).resolve() == (common if common.is_absolute() else Path(root) / common).resolve()


def not_event_traffic(root, commit):
    """Why `commit` may not travel with someone else's push, or None when it is event traffic only."""
    meta = _git(root, "log", "-1", "--format=%P%x00%B", commit)
    if meta.returncode != 0:
        return "it could not be read"
    parents, _, message = _out(meta).partition("\x00")
    if len(parents.split()) != 1:
        return "it is a merge"
    if HELD.search(message):
        return "its author held it back (Delivery: held)"
    listed = _git(root, "diff-tree", "--no-commit-id", "--name-status", "--no-renames", "-r", "-z", commit)
    if listed.returncode != 0:
        return "its changes could not be read"
    parts = listed.stdout.decode("utf-8", "replace").split("\x00")
    streams = 0
    for status, path in zip(parts[0::2], parts[1::2]):
        if not (STREAM.match(path) or TOOL_LOG.match(path)):
            return f"it also changes {path}"
        if status not in ("A", "M"):
            return f"it removes or retypes {path}"
        if status == "M":
            before, after = _git(root, "show", f"{commit}^:{path}"), _git(root, "show", f"{commit}:{path}")
            if before.returncode or after.returncode or not after.stdout.startswith(before.stdout):
                return f"it edits lines already in {path}"
        streams += bool(STREAM.match(path))
    return None if streams else "it carries no event"


def deliver(root, tip, own, *, remote="origin", branch="main"):
    """Push `tip` to `remote/branch`. `own` are the full shas this caller made. Returns (sent, text): `text` is
    `SENT (on origin/main)`, naming any commit carried, or the reason nothing was sent."""
    root = Path(root)
    ref = f"{remote}/{branch}"
    from lib import scoped_commit
    wrong_studio = scoped_commit.crew_refusal(root)
    if wrong_studio:
        return False, wrong_studio
    try:
        if _out(_git(root, "symbolic-ref", "-q", "--short", "HEAD")) != branch:
            return False, f"this folder is not on {branch}"
        fetched = _git(root, "fetch", "-q", remote)
        if fetched.returncode != 0:
            return False, f"fetch from {remote} failed: {_why(fetched)}"
        behind = _git(root, "rev-list", "--count", f"{tip}..{ref}")
        if behind.returncode != 0:
            return False, f"could not compare with {ref}: {_why(behind)}"
        if _out(behind) != "0":
            return False, f"{ref} moved and this folder has not integrated it"
        listed = _git(root, "rev-list", "--reverse", f"{ref}..{tip}")
        if listed.returncode != 0:
            return False, f"could not list the unsent commits: {_why(listed)}"
        others = [c for c in _out(listed).split() if c not in set(own)]
        carried = []
        if others:
            blocked = []
            if not carry_granted(root):
                blocked.append(f"this Studio does not grant carrying other commits ({SETTING})")
            elif not is_primary(root):
                blocked.append("this is a linked worktree, not the shared folder")
            for commit in others:
                label = _out(_git(root, "log", "-1", "--format=%h %an: %s", commit))
                carried.append(label)
                reason = not_event_traffic(root, commit)
                if reason:
                    blocked.append(f"{label} ({reason})")
            if blocked:
                return False, (f"{len(others)} earlier commit(s) are unsent and may not travel with this one: "
                               + "; ".join(blocked[:5]))
        pushed = _git(root, "push", "-q", remote, f"{tip}:refs/heads/{branch}")
        if pushed.returncode != 0:
            return False, f"the push was rejected: {_why(pushed)}"
        _git(root, "fetch", "-q", remote)
        if _git(root, "merge-base", "--is-ancestor", tip, ref).returncode != 0:
            return False, f"the push reported success but {ref} does not hold the commit"
    except (OSError, subprocess.SubprocessError) as error:
        return False, f"git could not be run ({type(error).__name__})"
    return True, SENT + (f"; carried: {'; '.join(carried)}" if carried else "")
