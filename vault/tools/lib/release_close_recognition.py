"""Project the publisher's existing closure evidence; never author a close."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

from lib import governed_path
from lib.journal_event import run_journal_event_type as event_type
from lib.release_receipt import PUBLISHER_TOOL_UID, PUBLISHER_TOOL_SOURCE

IDENTITY_FIELDS = {
    "release_pipeline_run_uid": "pipeline_run_uid",
    "release_activation_uid": "activation_uid",
    "release_plan_uid": "subject_uid",
    "release_entry_uid": "release_entry_uid",
    "activation_root_uid": "activation_root_uid",
}

PUBLISHED_EVENT = "tropo.release.published"


def bus_publications(receipt_sha256: str, *, vault_root, tools_dir) -> list:
    """The bus's tropo.release.published events for one receipt.

    The ONE reader of a v3 publication (f015bdbc89e3): the close saga's
    published_event_verified step and the replay's recognizer both call it. The v3
    publisher emits the published event to the bus only (its run-journal mirror is a
    stub), so a run-folder-only read refuses every v3 close. The bus is read through
    the existing reader, tropo-query-events.py's query_jsonl, over `vault_root`'s event
    union. An unreadable bus RAISES: the close refuses by name and the replay records
    a diagnostic; neither reads it as "no event"."""
    from lib import event_identity
    spec = importlib.util.spec_from_file_location(
        "_close_query_events", Path(tools_dir) / "tropo-query-events.py")
    query = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(query)
    bus = query.query_jsonl(PUBLISHED_EVENT, None, None, 10 ** 9, None,
                            event_union=event_identity.load_event_union(Path(vault_root)))
    return [ev for ev in bus
            if str((ev.get("data") or {}).get("receipt_sha256") or "") == receipt_sha256]


def union_by_id(events, extra) -> list:
    """`events` then each of `extra` not already present, one copy per event id: an
    event present in both places counts once; two distinct events stay two."""
    out = list(events)
    seen = {str(ev.get("id")) for ev in out if ev.get("id")}
    for ev in extra:
        key = str(ev.get("id") or "")
        if key and key in seen:
            continue
        seen.add(key)
        out.append(ev)
    return out


_AGENT = re.compile(r"^agent:\s*(.+)$", re.MULTILINE)
# The uid shape comes from its one home (lib/governed_path), never written here.
_PARTY = re.compile(r"^party_uid:\s*(%s)\s*$" % governed_path.UID_HEX_PATTERN, re.MULTILINE)


def party_uid_for_agent(vault_root, slug) -> str | None:
    """The ONE stable party uid of the agent whose unified entry (vault/agents/*.md)
    names `slug`, case-insensitively, or None. Unknown, unreadable, an entry with no
    party, or AMBIGUOUS (entries naming the slug disagree on the party) all read as
    None, never as a match (Metis G146, evt 724). The same contract
    tropo-emit-event.py and tropo-check-events.py each carry a private copy of;
    convergence is f0158540f491."""
    name = str(slug or "").strip().strip("'\"").lower()
    folder = Path(vault_root) / "vault" / "agents"
    if not name or not folder.is_dir():
        return None
    parties = set()
    for path in sorted(folder.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None   # an unreadable registry cannot prove the match is unique
        agent = _AGENT.search(text)
        if agent and agent.group(1).strip().strip("'\"").lower() == name:
            party = _PARTY.search(text)
            if not party:
                return None
            parties.add(party.group(1))
    return parties.pop() if len(parties) == 1 else None


def closed_evidence(events, state, *, publish_steps, publisher, pipeline_uid,
                    bus_events=(), authorizer=None, verified_v3=False):
    """Return (bound evidence, diagnostic), without changing any input.

    Publication is observed by the publisher. A generic author assertion,
    another run's row or an ambiguous declaration is not that observation.
    The caller validates the receipt on disk before persisting the projection.

    f015bdbc89e3, for a v3 release (every one of which replayed as active after its
    close): `bus_events` are the bus's publications for the closure's receipt (the
    caller passes them for a v3 receipt only), counted with the run folder's, one copy
    per event id. `authorizer` is the party of the run seed's `authorized_by`, the
    principal who opened the release run, recorded in the committed journal before any
    close: the close its release owner issues through the engine (AC8 of f015a38bde4e)
    is that party's, not an author assertion. Any other non-publisher actor still is.
    A run that declares no steps at all (a v3 run's journal is its seed plus its
    closure) completes with no step to verify, but ONLY when the caller has verified and
    bound its v3 receipt (`verified_v3`, Metis G146 evt 727): with the receipt missing or
    tampered, a publisher close mirrored in the run folder must not complete through
    this path. Without that, and for every run that declares steps, the publish-binding
    rule applies.
    """
    closes = [(i, row) for i, row in enumerate(events)
              if event_type(row) == "tropo.release.closed"]
    if not closes:
        return None, "no release closure event"
    if len(closes) != 1:
        return None, "ambiguous release closure events"
    position, close = closes[0]
    data = close.get("data") or {}
    created = [row.get("data") or {} for row in events[:position]
               if event_type(row) == "run_created"]
    if len(created) != 1:
        return None, "closure has no unique run identity"
    identity = created[0]
    if str(identity.get("pipeline_uid") or identity.get("pipeline") or "") != pipeline_uid:
        return None, "closure belongs to an unrelated pipeline"
    for field, seed_field in IDENTITY_FIELDS.items():
        if not data.get(field) or str(data[field]) != str(identity.get(seed_field) or ""):
            return None, "closure disagrees with run identity: " + field
    by_publisher = close.get("actor") in (publisher, PUBLISHER_TOOL_UID) or (
        close.get("source") == PUBLISHER_TOOL_SOURCE
        and close.get("source_uid") == PUBLISHER_TOOL_UID)
    by_authorizer = bool(authorizer) and close.get("actor") == authorizer
    if not (by_publisher or by_authorizer):
        return None, "closure is an author assertion, not publisher evidence"
    sha = str(data.get("receipt_sha256") or "")
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha) or not data.get("transaction_id"):
        return None, "closure has no receipt digest or transaction identity"
    published = [row for row in union_by_id(events[:position], bus_events)
                 if event_type(row) == PUBLISHED_EVENT
                 and (row.get("data") or {}).get("receipt_sha256") == sha]
    if len(published) != 1:
        return None, "closure has no unique preceding publication for its receipt"
    row = published[0]
    if not (row.get("actor") == PUBLISHER_TOOL_UID or (
            row.get("source") == PUBLISHER_TOOL_SOURCE
            and row.get("source_uid") == PUBLISHER_TOOL_UID)):
        return None, "publication is an author assertion, not publisher evidence"
    declared = {str((row.get("data") or {}).get("step_id"))
                for row in events[:position] if event_type(row) == "step_declared"}
    if declared or not verified_v3:
        steps = sorted(set(publish_steps) & declared)
        if len(steps) != 1:
            return None, "closure has no unique declared publish binding"
        step = steps[0]
    else:
        step = None   # seed-only, and its v3 receipt verified and bound by the caller
    if state.get("run_status") not in ("active", "paused", "complete"):
        return None, "closure conflicts with terminal run lifecycle"
    if step is not None and state.get("step_status", {}).get(step) not in (
            "declared", "started", "verified"):
        return None, "closure conflicts with publish step lifecycle"
    lifecycle = {"step_started", "step_completed", "step_failed", "step_skipped",
                 "step_reverify_opened", "step_reopened", "step_redeclared",
                 "step_criteria_amended", "pause_started", "pause_resumed", "status_changed"}
    if any(event_type(row) in lifecycle for row in events[position + 1:]):
        return None, "run lifecycle changed after publication closure"
    return {"step": step, "event": close}, "publisher closure recognized"


def apply_closed_evidence(state, evidence):
    """The same projection is used by event replay and persistent recovery. A run with
    no declared steps gets no step entry: nothing fictional is projected."""
    step, close = evidence["step"], evidence["event"]
    if step is not None:
        state["step_status"][step] = "verified"
        state.setdefault("step_evidence", {})[step] = close
    state["run_status"] = "complete"
    state["current_step"] = None
    state["release_close"] = evidence
