"""The post-compaction check-in: a compacted agent tells the crew it is back, what it is about to do, and asks what it is missing,
before it does anything irreversible (design brief f0153bb9806c, layer 1; Mike's idea of 24 October 2026, folded by Argus A219 with
Talos T120's compaction retrospective).

WHY. After a compaction an agent has its notes and not its memory, and the notes read as its own. T120's summary carried a
misreading of Mike's words ("retire cleanly if you want", an offer) forward as the next step, and only Mike's quoted words let the
agent see the gap. A check-in publishes the next action BEFORE it is taken, where another reader can stop it. The machine makes sure
the message happens and drafts its frame; the agent supplies the judgment (its next actions) and sends it.

WHAT THIS MODULE IS. Pure functions plus one directory read (`crew_directory`). No bus, no writes. `tropo-compact-continue.py` reads
its packet, calls these, prints the draft and sends it (`--check-in --next ... --send`). A printed rule, not a refusal: nothing here
stops the agent, and a sentence beats a gate until the failure recurs (Talos's retrospective, Argus A219's ruling).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

from lib.governed_path import UID_HEX_PATTERN  # the one home of the governed-uid shape (f015497b46d3)

#: Open question 1 of the brief: long enough for a live peer's watch to wake and answer, short enough not to strand work.
#: Mike may set another number; this is the one place it lives.
WAIT_MINUTES = 30

#: What waits for an answer or the clock. Reversible work goes on.
IRREVERSIBLE = "retire, publish, delete or recycle, or push into another agent's work"

#: The event body budget: the emit tool warns, and does not refuse, past 500 characters (a lesson of T117's, T120's).
BODY_BUDGET = 470

NO_ACTIONS = '(not stated yet: pass --next "..." once per action)'

#: The send command printed in a report carries `--next "<action 1>"`. Copied as it stands it must not count as the agent's own actions.
_PLACEHOLDER = re.compile(r"^\s*<[^<>]*>\s*$")

_AGENT = re.compile(r"^agent:\s*(.+)$", re.MULTILINE)
_PARTY = re.compile(r"^party_uid:\s*(%s)" % UID_HEX_PATTERN, re.MULTILINE)
_ROOT = re.compile(r"^agent_root_uid:\s*(%s)" % UID_HEX_PATTERN, re.MULTILINE)


def crew_directory(root: Path) -> dict:
    """`{agent slug: party uid}` from the unified entries in `vault/agents/*.md` (their `agent:` and `party_uid:` lines), the same
    source `tropo-check-events.py` resolves a name from. A file that does not read, or names no party, is left out; never raises."""
    out = {}
    try:
        files = sorted((Path(root) / "vault" / "agents").glob("*.md"))
    except OSError:
        return out
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        slug, party = _AGENT.search(text), _PARTY.search(text)
        if slug and party:
            out.setdefault(slug.group(1).strip().strip("\"'").lower(), party.group(1))
    return out


def crew_roots(root: Path) -> dict:
    """`{agent slug: agent_root_uid}` from the same unified entries. An older request names its sender by the AGENT ROOT uid in
    `source_uid` (54 reply_required events on the bus do), and the emit guard accepts only a PARTY uid as a subject: the root uid is
    translated through this, never handed on."""
    out = {}
    try:
        files = sorted((Path(root) / "vault" / "agents").glob("*.md"))
    except OSError:
        return out
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        slug, found = _AGENT.search(text), _ROOT.search(text)
        if slug and found:
            out.setdefault(slug.group(1).strip().strip("\"'").lower(), found.group(1))
    return out


def slug_of(sender: str) -> str:
    """The agent slug in an event's `from` text: "argus-a219" and "argus (A219)" and "Argus" are all "argus"."""
    return re.split(r"[-\s(_:]", str(sender or "").strip().lower(), maxsplit=1)[0]


def next_action_candidates(rows: Iterable[dict], limit: int = 3, chars: int = 120, recent_ids=None) -> list:
    """Rows of the working position, one line each, as a start for the agent to correct. Never the agent's judgment.

    With `recent_ids` (the ids the position shows first because they were written since the window) ONLY those rows are offered: the
    message exists to stop old rows being read as the current position, and the top-ranked rows of a long list are the old ones. With
    no recent rows, none are offered. With `recent_ids` None (no window known) the first rows are offered, as the position shows them."""
    wanted = None if recent_ids is None else set(recent_ids)
    out = []
    for row in rows:
        if len(out) >= limit:
            break
        if wanted is not None and row.get("item_id") not in wanted:
            continue
        text = " ".join(str(row.get("item_text") or "").split())
        if not text:
            continue
        out.append(f"{row.get('item_id')}: {text[:chars]}{'…' if len(text) > chars else ''}")
    return out


def counterparts(owed: Iterable[dict], sent_open: Iterable[dict], directory: dict, own_uid: str = "", roots: Optional[dict] = None) -> list:
    """The agents the draft goes to directly: those with an open conversation with this one, in either direction.

    `owed` are the unanswered requests addressed to this agent (each with `from`, the sender's name); `sent_open` are this agent's own
    requests with no terminal reply yet (each with `subject`, the addressee's party uid). `directory` is `crew_directory`. Each
    counterpart appears once; the agent itself never appears; one whose uid is unknown appears with `uid` None (it is named, and
    covered by the broadcast, and not messaged directly)."""
    by_uid = {uid: slug for slug, uid in directory.items()}
    by_uid.update({uid: slug for slug, uid in (roots or {}).items()})   # a root uid names the same agent as its party uid
    seen, out = set(), []

    def add(raw_uid: str, name: str, why: str) -> None:
        # Identity is the AGENT. A uid (party or root) is translated to its agent, then to that agent's PARTY uid, the only thing a
        # message may be addressed to; a uid nobody knows is named and never used as a subject.
        slug = by_uid.get(raw_uid) or name
        uid = directory.get(slug) if slug in directory else None
        key = uid or f"name:{slug or raw_uid}"
        if not (slug or raw_uid):
            return
        if uid and uid == own_uid:
            return
        if key in seen:
            return
        seen.add(key)
        out.append({"uid": uid, "name": slug or raw_uid, "why": why})

    for request in owed:
        # A request with no `from` text still names its sender by `source_uid`; without this it was dropped, and the agent waiting for
        # the answer was never messaged.
        add(str(request.get("from_uid") or "").strip(), slug_of(request.get("from")), "asked me something I have not answered")
    for request in sent_open:
        add(str(request.get("subject") or "").strip(), "", "I asked them something that is still open")
    return out


def deadline(now: Optional[datetime] = None) -> str:  # the wait ends WAIT_MINUTES after the moment this is called: call it at the send
    """When the wait ends: now plus WAIT_MINUTES, computed here and never typed (a clock is a claim)."""
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return (moment + timedelta(minutes=WAIT_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")


def draft(agent: str, generation: str, actions: Optional[list], people: list, until: Optional[str]) -> dict:
    """The message: `{headline, body, to, actions_stated}`. `actions` empty or None reads as not stated, and so does a placeholder
    like `<action 1>`. `until` is the moment the wait ends, computed AT THE SEND; None (a draft in a report, nothing sent yet) says the
    wait begins when the message goes out. The body is cut to fit BODY_BUDGET by shortening the actions, never the question or the rule."""
    stated = [a.strip() for a in (actions or []) if a and a.strip() and not _PLACEHOLDER.match(a)]
    when = f"until you answer or {until} ({WAIT_MINUTES} minutes after this message)" if until else (
        f"until you answer or {WAIT_MINUTES} minutes after this message goes out")
    ask = f" Is anything waiting on me, or anything I should know? Nothing irreversible from me {when}."
    frame = f"{agent} {generation} is back after a compaction. My next actions: "
    room = max(BODY_BUDGET - len(frame) - len(ask), 40)
    joined = "; ".join(f"{i}. {a}" for i, a in enumerate(stated, 1)) if stated else NO_ACTIONS
    if len(joined) > room:
        joined = joined[:room - 1].rstrip() + "…"
    return {
        "headline": f"{agent} {generation} is back after a compaction; next actions inside; is anything waiting on me?",
        "body": frame + joined + "." + ask,
        "to": [p["name"] for p in people],
        "actions_stated": bool(stated),
    }


def rule_lines(until: Optional[str] = None) -> list:
    """The printed rule, the same words wherever it appears. The clock starts when the check-in is SENT: before that the wait has
    not begun, and an agent that never sends has not satisfied it by letting time pass (a reviewer's finding, 24 Oct 2026)."""
    clock = (f"until the check-in has gone out and someone answers or {until} ({WAIT_MINUTES} minutes after it went out) passes"
             if until else f"until the check-in has gone out and someone answers or {WAIT_MINUTES} minutes after it went out pass")
    return [
        "While you wait for an answer (a rule, not a refusal):",
        "  - Ordinary, reversible work goes on.",
        f"  - Nothing irreversible ({IRREVERSIBLE}) {clock}. The wait starts at the send, not at this report.",
        "  - Retiring ALSO needs the principal's explicit word, quoted, in this session. Compaction never authorizes it, and neither does an",
        "    offer or a list of options (\"retire if you want\") or a summary that quotes one: the words must END the session, and be the",
        "    principal's own, said now.",
    ]
