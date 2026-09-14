"""Project the publisher's existing closure evidence; never author a close."""
from __future__ import annotations

from lib.journal_event import run_journal_event_type as event_type
from lib.release_receipt import PUBLISHER_TOOL_UID, PUBLISHER_TOOL_SOURCE

IDENTITY_FIELDS = {
    "release_pipeline_run_uid": "pipeline_run_uid",
    "release_activation_uid": "activation_uid",
    "release_plan_uid": "subject_uid",
    "release_entry_uid": "release_entry_uid",
    "activation_root_uid": "activation_root_uid",
}


def closed_evidence(events, state, *, publish_steps, publisher, pipeline_uid):
    """Return (bound evidence, diagnostic), without changing any input.

    Publication is observed by the publisher. A generic author assertion,
    another run's row or an ambiguous declaration is not that observation.
    The caller validates the receipt on disk before persisting the projection.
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
    if close.get("actor") not in (publisher, PUBLISHER_TOOL_UID) and not (
            close.get("source") == PUBLISHER_TOOL_SOURCE
            and close.get("source_uid") == PUBLISHER_TOOL_UID):
        return None, "closure is an author assertion, not publisher evidence"
    sha = str(data.get("receipt_sha256") or "")
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha) or not data.get("transaction_id"):
        return None, "closure has no receipt digest or transaction identity"
    published = [row for row in events[:position]
                 if event_type(row) == "tropo.release.published"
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
    steps = sorted(set(publish_steps) & declared)
    if len(steps) != 1:
        return None, "closure has no unique declared publish binding"
    step = steps[0]
    if state.get("run_status") not in ("active", "paused", "complete"):
        return None, "closure conflicts with terminal run lifecycle"
    if state.get("step_status", {}).get(step) not in ("declared", "started", "verified"):
        return None, "closure conflicts with publish step lifecycle"
    lifecycle = {"step_started", "step_completed", "step_failed", "step_skipped",
                 "step_reverify_opened", "step_reopened", "step_redeclared",
                 "step_criteria_amended", "pause_started", "pause_resumed", "status_changed"}
    if any(event_type(row) in lifecycle for row in events[position + 1:]):
        return None, "run lifecycle changed after publication closure"
    return {"step": step, "event": close}, "publisher closure recognized"


def apply_closed_evidence(state, evidence):
    """The same projection is used by event replay and persistent recovery."""
    step, close = evidence["step"], evidence["event"]
    state["step_status"][step] = "verified"
    state["run_status"] = "complete"
    state["current_step"] = None
    state.setdefault("step_evidence", {})[step] = close
    state["release_close"] = evidence
