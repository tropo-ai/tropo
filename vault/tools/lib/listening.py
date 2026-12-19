"""v1.106 item 11, tranche one (f015f1a8d513): the listen curve as code, the age of every open request, and the rule
for one warning.

The curve (cf8c3be9, Continuous-Listen) is for wakes that cost a model turn: an agent asks
`tropo-watch.py --curve` how long to sleep. The background watch spends no turn per check and keeps its own 60 s
(Argus A228, evt_b51c083be28ac6fe_00004105).

Nothing here says a wake was missed, and nothing here proves anyone is listening: a commit or a birth proves neither.
The warning rule needs fresh evidence that both ends are live, and no source of that evidence exists yet, so the
studio shows ages with liveness unknown.
"""
from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import re

from lib.governed_path import UID_HEX_PATTERN

#: class -> (seconds between wakes, how many wakes) in order; after the last, AMBIENT.
CURVES = {"executive-class-full-curve": ((60, 5), (300, 6), (1200, 3)),
          "concierge-class-skip-tight-loop": ((300, 6), (1200, 3))}
SILENT = ("sa-class-opt-out", "none")  # opted out: no polling
AMBIENT_S = 3600
FALLBACK_S = 60  # an agent that declares nothing, or nothing readable, keeps what the watch always did
UNSENT_S = 180  # a message left unsent must be seen in three minutes whatever the curve says (item 10)
WARN_AFTER_S = 1800
FRESH_S = 600
FLOOR_S = 30  # the watch's own floor: an override never asks for a busy loop
STATE = ".tropo/flags/listen.{}.{}.json"
TOOLS = Path(__file__).resolve().parents[1]


def declared_class(studio, party_uid):
    """(class or None, "declared" | "absent" | "invalid") from the agent's entry."""
    for path in sorted((Path(studio) / "vault" / "agents").glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if not re.search(r"^party_uid:\s*['\"]?%s['\"]?\s*$" % re.escape(party_uid), text, re.M):
            continue
        said = re.search(r"^continuous_listen:\s*['\"]?([^\s'\"#]+)", text, re.M)
        if not said:
            return None, "absent"
        cls = said.group(1)
        return (cls, "declared") if cls in CURVES or cls in SILENT else (None, "invalid")
    return None, "absent"


def next_interval(cls, since_s, *, turn_costs_minutes=False):
    """Seconds to the next wake, or None for a class that opted out. `since_s` is the age of the newest open request's
    arrival, None when nothing is open. `turn_costs_minutes` (Codex) skips the one-minute phase."""
    if cls in SILENT:
        return None
    if cls not in CURVES:
        return FALLBACK_S
    if since_s is None:
        return AMBIENT_S
    elapsed = 0
    for step, wakes in CURVES[cls]:
        if turn_costs_minutes and step < 300:
            continue
        elapsed += step * wakes
        if since_s < elapsed:
            return step
    return AMBIENT_S


def _when(text):
    try:
        return datetime.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _scanner():
    spec = importlib.util.spec_from_file_location("_listening_check_events", TOOLS / "tropo-check-events.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def open_requests(studio, parties=None, union=None):
    """Every `reply_required` request with no terminal reply, as `check-events` itself decides it: those to or from
    `parties` (uids), or all of them. Read-only, from the events this folder holds."""
    from lib import event_identity
    studio = Path(studio)
    if union is None:
        union = event_identity.load_event_union(studio)
    if parties is None:
        parties = {e.get("subject") for e in union
                   if isinstance(e.get("data"), dict) and e["data"].get("reply_required")} - {None}
        views = (False,)
    else:
        views = (False, True)
    scan = _scanner().scan_unanswered_rr
    found = {}
    for party in sorted(parties):
        for sent in views:
            for event in scan(party, None, list(union), vault_root=studio, sent=sent):
                found[str(event.get("event_uid") or event.get("id"))] = event
    return found


def polling_triggers(studio, party, union=None):
    """(still worth polling for, every request ever asked to or from `party`).

    Worth polling for: an open request, by `check-events`' own rule, that its ADDRESSEE has not replied to or
    acknowledged (cf8c3be9: a reply or an ack ends the polling, final or not). So it is never more than the open
    obligations, which only a final reply closes (`open_requests`).

    Proxy policy (Argus A228, evt 4111): an ack or a progress reply from anyone else ends nothing, because it says
    nothing about whether the one who owes the answer has seen the request. An agent's party and agent-root uids are
    one addressee. A final reply from anyone still closes the obligation, as the inbox already decides, and a closed
    request is not polled."""
    from lib import event_identity
    if union is None:
        union = event_identity.load_event_union(Path(studio))
    answers = _scanner().ANSWERED_TYPES
    heard = {}
    for event in union:
        if event.get("type") in answers:
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            for ref in (event.get("correlationid"), event.get("causationid"), data.get("reply_to_id")):
                if ref:
                    heard.setdefault(str(ref), set()).add(event.get("source_uid"))
    same = identities(studio)
    mine = same.get(party, {party})  # the listener is its party AND its agent-root, asked and asking (evt 4112)
    found = {}
    for uid, event in open_requests(studio, mine, union).items():
        ids = {str(event.get(key)) for key in ("event_uid", "id") if event.get(key)}
        addressee = event.get("subject")
        if not any(heard.get(ref, set()) & same.get(addressee, {addressee}) for ref in ids):
            found[uid] = event
    asked = {str(e.get("event_uid") or e.get("id")): e for e in union
             if isinstance(e.get("data"), dict) and e["data"].get("reply_required")
             and (e.get("source_uid") in mine or e.get("subject") in mine)}
    return found, asked


def _position(uid):
    """(writer, sequence) of an event id: `evt_<writer>_<n>`, or a legacy bare number."""
    said = re.match(r"^evt_(.+)_(\d+)$", uid) or re.match(r"^()(\d+)$", uid)
    return (said.group(1), int(said.group(2))) if said else (uid, 0)


def anchor(studio, slug, generation, pending, asked, *, now):
    """When the newest request worth polling for reached this listener, or None when nothing is pending.

    The record is one high-water sequence per writer and that time, so it stays small however many requests stay
    open, and an old request is never mistaken for a new one (Argus A228: a capped list of ids evicted the oldest and
    then restarted the curve on them). A first listener takes the newest pending request's own time; after that a
    request above its writer's mark is new now, however old its own time (delivered late is new to the listener)."""
    path = Path(studio) / STATE.format(slug, generation or "any")
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        high, at = {str(k): int(v) for k, v in kept["high"].items()}, _when(kept.get("anchor"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        high, at = None, None
    if high is None:
        high = {}
        times = [_when(event.get("time")) for event in pending.values()]
        at = max((t for t in times if t is not None), default=now if pending else None)
    elif any(_position(uid)[1] > high.get(_position(uid)[0], 0) for uid in pending):
        at = now
    for uid in asked:
        writer, sequence = _position(uid)
        high[writer] = max(sequence, high.get(writer, 0))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"high": high, "anchor": at and at.strftime("%Y-%m-%dT%H:%M:%SZ")}),
                        encoding="utf-8")
    except OSError:
        pass  # the next wake works it out again from the events
    return (at or now) if pending else None


def plan(studio, slug, party_uid, generation=None, *, turn_costs_minutes=False, interval=None, now=None,
         triggers=None, unsent=None):
    """What `tropo-watch.py --curve` prints: how long to sleep, and why."""
    now = now or datetime.now(timezone.utc)
    cls, source = declared_class(studio, party_uid)
    pending, asked = triggers if triggers is not None else polling_triggers(studio, party_uid)
    at = anchor(studio, slug, generation, pending, asked, now=now)
    since = None if at is None else (now - at).total_seconds()
    wait = next_interval(cls, since, turn_costs_minutes=turn_costs_minutes)
    if interval is not None:
        wait = max(FLOOR_S, int(interval))
    if unsent and wait is not None:
        wait = min(wait, UNSENT_S)
    return {"agent": slug, "class": cls, "class_source": source, "poll": wait is not None, "next_interval_s": wait,
            "override": interval is not None, "polling_triggers": len(pending),
            "since_newest_s": None if since is None else int(since), "unsent": unsent or {}}


def due_warnings(requests, evidence, told, *, now):
    """The one-warning rule: the ids open longer than WARN_AFTER_S whose BOTH ends have evidence newer than FRESH_S and
    that have not been warned about. `evidence` is {party uid: when it was last seen live}. `told` is updated, so a
    request is warned once. With no evidence there is no warning, never a guess."""
    def live(party):
        at = (evidence or {}).get(party)
        return at is not None and 0 <= (now - at).total_seconds() <= FRESH_S

    due = []
    for uid, event in sorted(requests.items()):
        sent = _when(event.get("time"))
        if (uid in told or sent is None or (now - sent).total_seconds() < WARN_AFTER_S
                or not live(event.get("source_uid")) or not live(event.get("subject"))):
            continue
        due.append(uid)
    told.update(due)
    return due


def identities(studio):
    """{uid: every uid that is the same agent} from the agent entries: its party and its agent-root."""
    found = {}
    for path in sorted((Path(studio) / "vault" / "agents").glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        uids = {said.group(1) for key in ("party_uid", "agent_root_uid")
                for said in [re.search(r"^%s:\s*['\"]?(%s)\b" % (key, UID_HEX_PATTERN), text, re.M)] if said}
        for uid in uids:
            found[uid] = uids
    return found


def names(studio):
    """{party or agent-root uid: agent slug} from the agent entries."""
    found = {}
    for path in sorted((Path(studio) / "vault" / "agents").glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        slug = re.search(r"^agent:\s*['\"]?([a-z0-9._-]+)", text, re.M)
        for key in ("agent_root_uid", "party_uid"):
            said = re.search(r"^%s:\s*['\"]?(%s)\b" % (key, UID_HEX_PATTERN), text, re.M)
            if said and slug:
                found[said.group(1)] = slug.group(1)
    return found


def age_lines(studio, *, now=None, limit=10):
    """The status section: every open request with its id and age, oldest first (`limit=None` for all of them). No
    liveness is claimed."""
    now = now or datetime.now(timezone.utc)
    requests = open_requests(studio)
    if not requests:
        return ["  no request is waiting for a reply"]
    who = names(studio)
    rows = []
    for event in requests.values():
        sent = _when(event.get("time"))
        age = (now - sent).total_seconds() if sent else None
        shown = ("age unknown" if age is None else f"{int(age // 86400)} d" if age >= 86400
                 else f"{int(age // 3600)} h" if age >= 3600 else f"{int(age // 60)} min")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        rows.append((-(age or 0), "  %8s  %s  %s -> %s  %s" % (
            shown, event.get("event_uid") or event.get("id"),
            who.get(event.get("source_uid"), event.get("source_uid") or "?"),
            who.get(event.get("subject"), event.get("subject") or "?"),
            str(data.get("headline") or "(no headline)")[:80])))
    lines = [line for _age, line in sorted(rows)]
    more = []
    if limit is not None and len(lines) > limit:
        more = [f"  ... and {len(lines) - limit} more: tropo-studio-status.py --requests full"]
        lines = lines[:limit]
    return lines + more + ["  whether either end is listening: unknown (nothing proves it yet)"]
