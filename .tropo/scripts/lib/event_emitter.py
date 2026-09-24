"""event_emitter.py — Shared auto-emission helper for Stream C retrofits (v1.58 C.1-C.7).

Thin wrapper around vault/tools/tropo-emit-event.py emit(). Each choke-point tool
imports auto_emit() and calls it after its substrate write. Non-blocking:
failures are logged to stderr and swallowed so the calling tool's exit code
is never affected by event emission failures.
"""
from __future__ import annotations
import sys
from pathlib import Path

_VAULT_ROOT = Path(__file__).resolve().parents[3]
_TOOLS_DIR = _VAULT_ROOT / "vault" / "tools"
_EMIT_TOOL = _TOOLS_DIR / "tropo-emit-event.py"

# Lazily loaded emit function from vault/tools/tropo-emit-event.py
_emit_fn = None


def _load_emit():
    global _emit_fn
    if _emit_fn is not None:
        return _emit_fn
    try:
        import importlib.util
        # tropo-emit-event.py does `from lib import event_identity`, resolved
        # against vault/tools/lib. Loading it by file path does not put its own
        # directory on sys.path, so that import fails unless we add it here —
        # and because this helper swallows failures by contract, the failure is
        # a silent no-op rather than a crash. Stream C emission was dead this
        # way, unnoticed, from the day the emit tool took that dependency.
        if str(_TOOLS_DIR) not in sys.path:
            sys.path.insert(0, str(_TOOLS_DIR))
        spec = importlib.util.spec_from_file_location("tropo_emit_event", str(_EMIT_TOOL))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _emit_fn = mod.emit
    except Exception as e:
        print(f"WARN: event_emitter could not load tropo-emit-event: {e}", file=sys.stderr)
        _emit_fn = None
    return _emit_fn


def auto_emit(
    event_type: str,
    source: str,
    source_uid: str,
    lifecycle: str = "evergreen",
    subject: str | None = None,
    data: dict | None = None,
    correlationid: str | None = None,
) -> None:
    """Emit one event non-blocking. Swallows all failures — but never SILENTLY.

    NON-BLOCKING IS NOT THE SAME AS SILENT, and that distinction is the whole
    of f0152aba5a10's item 3. Before this, two paths through here reported
    nothing at all:

      * `_load_emit()` returning None — the emitter could not be loaded — was a
        bare `return`. Unavailable and succeeded produced identical output:
        none.
      * the type was never checked against any registry. The primary emit path
        has gated on one since v1.60; this path, which fires from substrate
        gestures, gated on nothing.

    `tropo-archive.py` is the worked example of what that costs: it swallowed
    quietly and landed ZERO events across 2,233 archives while printing [DONE]
    every time (f0157ac98ce8). An audit emission must not fail a release
    authorization — so this still never raises — but a swallowed failure is
    written where a human or a later reader will see it.
    """
    # Same declared source the primary path reads (lib is a namespace package
    # spanning vault/tools/lib and .tropo/scripts/lib). A second list here is
    # the defect this contract removes, so there is not one.
    if str(_TOOLS_DIR) not in sys.path:
        sys.path.insert(0, str(_TOOLS_DIR))
    try:
        from lib import event_types
        registered = event_types.is_registered(event_type)
        for complaint in event_types.check(event_type, data):
            if registered:  # the unregistered complaint is the refusal below
                print(f"WARN: auto_emit — {complaint}", file=sys.stderr)
    except ImportError as e:
        # The registry itself being unreachable means this emission goes out
        # UNGATED — the state that produced 255 live events of a type no gate
        # had ever heard of. It still writes (an unreachable registry must not
        # silence every substrate gesture in the Studio), and it says so.
        registered = None
        _report("ungated", f"auto_emit({event_type!r}) could not reach the type "
                           f"registry, so it was NOT gated: {e}")

    if registered is False:
        # REFUSED, not warned (f0152aba5a10 AC2, found unbuilt by argus-a189 by
        # running it: the first cut warned twice and WROTE the event, because
        # emit() defaults to strict=False). The primary path has refused an
        # unregistered type since the v1.60 ratchet; the bus is append-only, so
        # a type that lands here is permanent. Refusing costs the caller
        # nothing — this still never raises — and every live caller's type was
        # censused as registered before this was switched on.
        _report("refused", f"auto_emit REFUSED unregistered event type {event_type!r} "
                           f"from {source}: NO EVENT WAS WRITTEN. Register the type in "
                           f"vault/tools/lib/event_types.py in the same commit as its writer.")
        return

    fn = _load_emit()
    if fn is None:
        _report("unavailable", f"auto_emit({event_type!r}) wrote NOTHING — the emitter "
                               f"could not be loaded. The gesture that called this has "
                               f"completed; the event has not been recorded.")
        return
    try:
        fn(event_type, source, source_uid, lifecycle,
           subject=subject, data=data, correlationid=correlationid)
    except Exception as e:
        _report("failed", f"auto_emit({event_type!r}) failed (non-blocking), NO EVENT "
                          f"WAS WRITTEN: {e}")


#: The ops-log `event` for each way an auto_emit can end without the event the
#: caller asked for landing gated. `tropo-studio-status.py` reads the prefix.
OPS_EVENT_PREFIX = "auto_emit_"


def _report(kind: str, message: str) -> None:
    """Say it on stderr AND record it where a later reader will pass.

    stderr alone is not a report: real callers run their tools with
    capture_output and print stderr only on a nonzero return code, which a
    non-blocking emit never produces (measured by metis-g141 on f015007cf0c6).
    So each of these also lands one row in the studio-ops log, through the same
    single recorder pinned-evidence drift uses. Never raises.
    """
    recorded = False
    try:
        from lib import event_identity
        recorded = event_identity.record_ops_attention(
            _VAULT_ROOT, runner="auto-emit", event=OPS_EVENT_PREFIX + kind,
            result=message, tool="event_emitter.py")
    except Exception:  # noqa: BLE001 — reporting must never break the caller
        recorded = False
    try:
        tail = "" if recorded else " (and this could NOT be recorded in the studio-ops log)"
        print(f"WARN: {message}{tail}", file=sys.stderr)
    except Exception:  # noqa: BLE001
        pass


def record_tool_telemetry_refused(**payload) -> None:
    """3f38521a: enqueue a refused outcome through the local telemetry lane.

    Deliberately NOT auto_emit: the canonical emitter is synchronous and
    this is the exact call it must never carry. Failures are swallowed —
    the observed tool's behavior is unchanged either way.
    """
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location(
            "tool_telemetry", str(_TOOLS_DIR / "lib" / "tool_telemetry.py"))
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        _mod.record_refused(**payload)
    except Exception as e:  # noqa: BLE001 — never affect the observed tool
        print(f"WARN: telemetry enqueue failed (non-blocking): {e}",
              file=sys.stderr)


def record_tool_telemetry_failed(**payload) -> None:
    """3f38521a: enqueue a failed outcome; same contract as the refused twin."""
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location(
            "tool_telemetry", str(_TOOLS_DIR / "lib" / "tool_telemetry.py"))
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        _mod.record_failed(**payload)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: telemetry enqueue failed (non-blocking): {e}",
              file=sys.stderr)
