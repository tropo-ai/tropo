#!/usr/bin/env python3
"""
---
uid: 9e7003b1
name: pipeline-runtime
type: tool
status: active
owner: talos
domain: "pipeline-runtime.py — v1.46.0 sequential-execution companion to pipeline-activate.py."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/9e7003b1.py"
script_path: vault/tools/9e7003b1.py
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
---
"""
from __future__ import annotations

"""pipeline-runtime.py — v1.46.0 sequential-execution companion to pipeline-activate.py.

Authored 2026-05-20 by Argus A76 per v1.46.0 cycle brief MUST-SHIP #4 + design-spec
[2b809e0f] v0.2 LOCKED (Mike-A75 'fire' + 'proceed' authority 2026-05-20).

Sequential-execution architecture (Mike-A75 lock 2026-05-20): pipeline-activate.py
runs first as substrate-authoring layer (preserved unchanged; A67 v1.35.0; 639 LOC).
pipeline-runtime.py reads the activation entry by UID + handles runtime concerns:
activation contract presentation, run.jsonl event writing, structured
verification_receipt enforcement, next-step-eligibility computation, OTel attribute
emission, skip/authorization flow, resumption protocol.

Two-entry vault substrate: pipeline-activate.py's activation entry persists for
substrate-authoring lineage (type:activation, activation_class:pipeline);
pipeline-runtime.py writes its own pipeline-run entry at v2.0-shape with
substrate_authored_by: linking field (type:pipeline-run).

Usage:
    python3 vault/tools/9e7003b1.py \\
        --activation-uid <8-hex> \\
        [--action <verb>] \\
        [action-specific args]

Exit codes:
    0   Success — action completed cleanly; result printed to stdout
    1   Validation failure (activation_uid does not resolve / structural defect)
    2   Runtime authoring failure (filesystem, jsonl write, subprocess)
    3   Argument or environment error
    4   Contract integrity failure (immutable mutation OR ineligible step transition)
    5   Skip-authorization failure (apply-skip without prior auth, etc.)

Per pipeline.capsule v3.0 + pipeline-run.capsule v2.0. Composes with
pipeline-activate.py (sequential predecessor) + tropo-validate.py (validator checks).
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import yaml  # PyYAML

# d996b941 L0c: shared identity resolver — must hard-fail on import (AC-L0c-fail)
_TROPO_SCRIPTS = Path(__file__).resolve().parents[2] / '.tropo' / 'scripts'
if str(_TROPO_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_TROPO_SCRIPTS))
from lib._identity import _resolve_principal_uid, _get_principal_class  # noqa: E402

# Governed-skip obligation resolver (d9ca03fd / d7db77d8). vault/tools on path.
_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
from lib import pipeline_obligations as _obligations  # noqa: E402
# F1 step 14b (ruling f015f679b22e §2): one home for which human criteria a
# signoff answers — both writers resolve targets there, every reader asks it.
from lib import signoff_targets as _signoff  # noqa: E402
# The canonical dev-close receipt vocabulary, shared with tropo-close-dev.py and
# tropo-lock-release-plan.py (f015d02b8a7e). The runtime's own close path names
# close_receipt.CANONICAL_RECEIPT_KIND on the dev_closed receipt it writes, and this
# module never imported it: the reference raised NameError at runtime. It never fired
# because the provenance defect (f015aee4cdd5) stopped terminal-verify long before the
# close, so one bug kept the other unreachable and untested. Found 2026-09-19 by
# talos-t86 the moment the provenance cure let the sequence reach the close.
from lib import close_receipt  # noqa: E402

# f015aee4cdd5 item 2 (argus-a186 ruling, built by talos-t87 2026-09-19): the
# `verification_class` default is declared ONCE and imported by the writer
# (`bootstrap`) and by every defaulting reader. Before this, bootstrap stamped
# False for a node that declared nothing while the readers defaulted True — one
# fact with two answers at the two ends of one journal.
from lib import verification_class as _vclass  # noqa: E402

# §352 (AC11): the ONE graph-criterion grammar and its one pure evaluator. The
# runtime parses nothing itself — it routes, and `work_graph` decides.
from lib import work_graph as _wg  # noqa: E402

# One home for "has this run ended?" — see derive_state's terminal branch.
from lib import terminal_events as _terminal_events  # noqa: E402

#: Terminal events whose RECOGNITION is owned by a dedicated, evidence-checking
#: path rather than by the event's presence alone. `derive_state` must not
#: complete a run for these in the replay loop: the release close is recognized
#: AFTER the loop by `_release_close_evidence` + `apply_closed_evidence`, which
#: require real publisher evidence and produce a diagnostic when it is absent.
#:
#: Learned by breaking it. Teaching the loop the whole terminal vocabulary made
#: `test_replay_uses_the_same_close_and_causal_removal_turns_red` pass with its
#: evidence REMOVED — an existing negative control that could no longer fail,
#: because my branch was a second, evidence-free route to "complete". Two guards
#: where one decides, and the suite can then no longer say which is load-bearing
#: (t44-two-guards-where-one-decides). `is_terminal` stays the one vocabulary;
#: this names the events whose recognition has a stricter owner.
_RECOGNIZER_OWNED_TERMINALS = frozenset({
    "tropo.release.closed",
    "tropo.release.completion_verified",
})

# ---------------------- constants ----------------------

VAULT_ROOT = Path(__file__).resolve().parents[2]

# This tool's own identity, declared once. Both emit sites previously stamped the
# literal 123e12e7, which is "Talos — Agent Root Project" — so every event this
# runtime wrote claimed an agent's lineage record as its origin. The uid below is
# the one this file's own frontmatter declares. One constant rather than the literal
# repeated at each site: a value duplicated at N call sites is corrected at N-1 of
# them eventually, which is how the wrong one survived in two places.
TOOL_SOURCE = "/tools/pipeline-runtime"
TOOL_UID = "9e7003b1"

VAULT_FILES = VAULT_ROOT / "vault" / "files"
PIPELINE_RUNS_FOLDER = VAULT_ROOT / "vault" / "pipeline-runs"
VAULT_INDEX = VAULT_ROOT / "vault" / "00-index.jsonl"
# v1.56 Lane S: relocated to vault/tools/; siblings resolved by UID
_TOOLS = Path(__file__).resolve().parent
TODAY = date.today().isoformat()
SCRIPT_NAME = "pipeline-runtime.py"
SCHEMA_VERSION = 2
EVENT_SIZE_CAP = 10240  # per pipeline-run.capsule v1.4 §Size Limit
TRIGGER_LOCK_TIMEOUT_SECONDS = 5  # fcntl.flock wait budget for dev-spec atomic append

# Exit codes per spec §15
EXIT_SUCCESS = 0
EXIT_VALIDATION = 1
EXIT_RUNTIME = 2
EXIT_ARGS = 3
EXIT_CONTRACT = 4
EXIT_SKIP_AUTH = 5

_PIPELINE_EMIT_UID_RE = re.compile(r"^[0-9a-f]{8}(?:[0-9a-f]{4})?$")  # accepts-both (3d430852)
_PIPELINE_SANDBOX_ENV = "TROPO_PIPELINE_RUNTIME_SANDBOX"


def _emit_pipeline_event(event_type: str, lifecycle: str, data: dict) -> None:
    """Sandbox-aware, fail-loud pipeline event emission (closes 7627b589).

    Root cause this replaces: every one of this engine's 3 auto_emit call sites
    used to fire unconditionally at the real production log. Any test that
    exercised this engine directly (not a mock) permanently wrote fixture-shaped
    events (activation_uid: "act2", etc.) into vault/events/00-events.jsonl --
    append-only, cannot be deleted; 43 such events accumulated before this fix.
    Un-sandboxed tests and un-fakeable receipts are structurally incompatible
    (Argus A130's framing, S1 verification) -- this closes that gap two ways:

    1. Sandbox mode: set TROPO_PIPELINE_RUNTIME_SANDBOX to a run-local file path
       and every pipeline event this engine would emit appends there as one JSON
       line instead -- no production emission happens at all. Test harnesses set
       this; production callers never do.
    2. Fail-loud floor: with no sandbox var set (the production path), any
       activation_uid/pipeline_run_uid in the payload that isn't real 8-hex
       refuses the emission LOUDLY (stderr ERROR, event dropped) instead of
       silently writing a fixture-shaped event to the real log. A test that
       forgets to set the sandbox var now fails loud instead of polluting.
    """
    sandbox_path = os.environ.get(_PIPELINE_SANDBOX_ENV)
    if sandbox_path:
        try:
            sandbox_file = Path(sandbox_path)
            sandbox_file.parent.mkdir(parents=True, exist_ok=True)
            record = {
                "type": event_type,
                "lifecycle": lifecycle,
                "source": "/tools/pipeline-runtime",
                "data": data,
                "sandboxed": True,
            }
            with sandbox_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except Exception as e:
            print(f"WARN: sandboxed pipeline-event emit failed (non-blocking): {e}", file=sys.stderr)
        return

    for key in ("activation_uid", "pipeline_run_uid"):
        value = data.get(key)
        if value is not None and not _PIPELINE_EMIT_UID_RE.match(str(value)):
            print(
                f"ERROR: refusing to emit {event_type!r} to the production event log -- "
                f"{key}={value!r} is not a real 8-hex UID (fixture-shaped). This is the "
                f"7627b589 fail-loud floor: set {_PIPELINE_SANDBOX_ENV} for test runs. "
                f"No event was written.",
                file=sys.stderr,
            )
            return

    try:
        _sp = Path(__file__).resolve().parents[2] / ".tropo" / "scripts"
        if str(_sp) not in sys.path:
            sys.path.insert(0, str(_sp))
        from lib.event_emitter import auto_emit
        auto_emit(event_type, TOOL_SOURCE, TOOL_UID, lifecycle=lifecycle, data=data)
    except Exception:
        pass


# ---------------------- durable-closure completion recording (Check 32 gap-fix) ----------------------
# dev-spec c392d833 (activation 63988cfb; metis-g91 diagnosis 1d689277; Argus A136).
# The durable-closure weld archives an activation root (state:archived). Check 32 —
# Completion Recording Enforcement (2fe61817, tropo-validate.py check_completion_recording)
# — reads the derived event surface and FAILs (ERROR) any state:done/archived work-item
# whose uid has NO correlated completion event: a tropo.cycle.closed whose
# correlationid == that uid. (The `or tropo.message.replied` clause that stood here was
# WITHDRAWN 2026-08-31 by argus-a165 — see note bc3925fd. `data.final: true` is a
# message-thread terminator, 93% of its emissions are messages, and reading it as a work
# completion let a 16-event "Check 23 hygiene pass" silence the gate in one minute. Only
# the ceremony this file emits counts now.) So archiving a root WITHOUT
# emitting its correlated completion event would make every real ship trip Check 32.
# These helpers record that event through the canonical emitter and rebuild the derived
# events-sqlite. Idempotent (no duplicate on re-close); fire only on the archive path.

_TOOL_MODULE_CACHE: dict = {}


def _load_tool_module(mod_name: str, filename: str):
    """Load a sibling tool/lib module by file path (cached).

    Loads the REAL tool logic from vault/tools/ while its data targets are pointed
    (by the caller) at whatever vault this close operates on. vault/tools is made
    import-visible so the loaded module's own `from lib import close_receipt
from lib import event_identity`
    resolves against vault/tools/lib (the `lib` namespace package spans
    .tropo/scripts/lib + vault/tools/lib)."""
    cached = _TOOL_MODULE_CACHE.get(mod_name)
    if cached is not None:
        return cached
    import importlib.util
    if str(_TOOLS) not in sys.path:
        sys.path.insert(0, str(_TOOLS))
    spec = importlib.util.spec_from_file_location(mod_name, str(_TOOLS / filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _TOOL_MODULE_CACHE[mod_name] = module
    return module


def _completion_event_exists(vault_root: Path, correlation_uid: str) -> bool:
    """True iff a tropo.cycle.closed event correlated to this uid already exists
    anywhere in the event union (legacy 00-events.jsonl + per-writer streams).

    Basis for emit idempotency: a re-close of an already-recorded root — including
    the SHA-less-then-ship fill-if-absent second call — must NOT emit a duplicate
    completion event (dev-spec c392d833 Check-32 gap-fix)."""
    try:
        ei = _load_tool_module("pr_event_identity", "lib/event_identity.py")
        for _src, raw in ei.iter_raw_event_lines(vault_root):
            if "tropo.cycle.closed" not in raw:
                continue
            try:
                ev = json.loads(raw)
            except Exception:
                continue
            if (ev.get("type") == "tropo.cycle.closed"
                    and ev.get("correlationid") == correlation_uid):
                return True
    except Exception:
        pass
    return False


def _rebuild_events_sqlite(vault_root: Path) -> None:
    """Regenerate the derived events-sqlite (union of legacy + per-writer streams)
    for vault_root. Check 32 reads a derived events surface, so a bare emit without
    the rebuild leaves that projection stale."""
    rb = _load_tool_module("pr_rebuild_events_sqlite", "tropo-rebuild-events-sqlite.py")
    events_dir = vault_root / "vault" / "events"
    rb.VAULT_ROOT = vault_root
    rb.JSONL_PATH = events_dir / "00-events.jsonl"
    rb.SQLITE_PATH = events_dir / "00-events-index.sqlite"
    rb.rebuild()


def _emit_cycle_closed(vault_root: Path, root_uid: str,
                       activation_uid: str | None = None,
                       final_commit: str | None = None) -> bool:
    """Record the correlated completion event for a durable-closure archive.

    Emits, via the canonical emitter (tropo-emit-event.py), the tropo.cycle.closed
    event that Check 32 (2fe61817) accepts — correlationid == the activation-root
    uid, matching the shape check_completion_recording parses — then rebuilds the
    derived events-sqlite. Without this, a real ship archives its root and then
    trips Check 32 as an ERROR (the gap this fix closes).

    Contract (dev-spec c392d833 gap-fix):
      - IDEMPOTENT: skips if a completion event already exists for this root, so a
        re-close (or the SHA-less-then-ship fill-if-absent second call) emits no
        duplicate.
      - ARCHIVE-PATH ONLY: the caller gates on state:archived; a root that never
        archived is never recorded closed (never mid-run).
      - NON-BLOCKING: the archive already succeeded; an emit failure must not break
        the close — it is logged, not raised (the tropo-sweep-stale-roots.py
        backstop + the Rule-10 terminal-invariant check remain the safety net).

    The emitter's data targets are pointed at vault_root so this records into the
    real Studio in production and into the sandbox fixture under test. In a
    legacy-mode Studio/fixture the event lands in 00-events.jsonl (what Check 32
    scans); in a cutover/streams-mode Studio it lands in the per-writer stream +
    the rebuilt sqlite union.

    Returns True if it emitted, False if it skipped (already recorded) or failed.
    """
    if _completion_event_exists(vault_root, root_uid):
        return False
    try:
        emit_mod = _load_tool_module("pr_emit_event", "tropo-emit-event.py")
        events_dir = vault_root / "vault" / "events"
        emit_mod.VAULT_ROOT = vault_root
        emit_mod.EVENTS_DIR = events_dir
        emit_mod.JSONL_PATH = events_dir / "00-events.jsonl"
        emit_mod.SQLITE_PATH = events_dir / "00-events-index.sqlite"
        emit_mod.AGENTS_DIR = vault_root / "vault" / "agents"
        data: dict = {"work_uid": root_uid, "closed_by": "durable-closure-weld",
                      "dev_cycle": "63988cfb", "final": True}
        if activation_uid:
            data["activation_uid"] = activation_uid
        if final_commit:
            data["final_commit"] = final_commit
        emit_mod.emit("tropo.cycle.closed", TOOL_SOURCE, TOOL_UID,
                      "evergreen", subject=root_uid, correlationid=root_uid, data=data)
        _rebuild_events_sqlite(vault_root)
        return True
    except Exception as e:
        print(f"WARN: durable-closure completion emit failed (non-blocking; the archive "
              f"stands, sweep backstop covers it): {e}", file=sys.stderr)
        return False


# ---------------------- error types ----------------------

class ValidationError(Exception):
    pass

class ContractError(Exception):
    pass

class SkipAuthError(Exception):
    pass

class DSLParseError(Exception):
    pass


# ---------------------- time helpers ----------------------

def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---------------------- UID minting (f9751636 chokepoint) ----------------------
# Delegate to the canonical collision-checked minter at vault/tools/tropo-mint-id.py.
# importlib required because the module name contains hyphens.

import importlib.util as _ilu
_mint_spec = _ilu.spec_from_file_location(
    "_mint_uid_canonical",
    Path(__file__).resolve().parent / "tropo-mint-id.py"
)
_mint_mod = _ilu.module_from_spec(_mint_spec)
_mint_spec.loader.exec_module(_mint_mod)


def load_existing_uids() -> set:
    return _mint_mod.load_existing_uids()


def mint_uid(existing: set) -> str:
    # 796d9330 (ADR-050): delegate to the canonical mint() rather than reimplementing
    # the collision loop; extra_existing merges this caller's session-accumulated set.
    # Improvement over the prior behavior: mint() raises loudly on a collision storm
    # instead of silently falling back to an un-checked wider token_hex(8).
    minted = _mint_mod.mint(1, extra_existing=existing)[0]
    existing.add(minted)
    return minted


def mint_span_id() -> str:
    return secrets.token_hex(8)


def _compute_step_fingerprint(step_uids: set) -> str:
    """d3a58cdf item 2 — derive a step-set fingerprint from the sorted leaf-step UID set.

    A computed fact, not a hand-maintained version field. The fingerprint detects both
    additions AND removals — the version string only caught what authors remembered to bump.
    Format: sha256(NUL-joined sorted UIDs)[:16] (64 bits; collision risk negligible at
    pipeline scales of <1000 steps).
    """
    payload = "\x00".join(sorted(str(uid) for uid in step_uids))
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


# ---------------------- vault entry I/O ----------------------

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n(.*)", re.DOTALL)


def read_vault_entry_at(path: Path) -> dict | None:
    """Read a governed entry from a path already known to be the right file.

    Split out of `read_vault_entry` so the enumerators below — which walk
    `VAULT_FILES.glob("*.md")` and therefore ALREADY hold the file — stop
    inferring a uid from a filename. `path.stem` of `some-slug-f015abcd1234.md`
    is not a uid, so those walks silently skipped every slug-named record: a
    slug-named pipeline-run was invisible to `_find_run_for_activation`
    entirely. The file's own frontmatter carries the real uid; nothing has to
    be guessed from what it is called.
    """
    try:
        text = path.read_text()
    except OSError:
        return None
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return None
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return None
    if not isinstance(fm, dict):
        return None
    return {"frontmatter": fm, "body": m.group(2), "path": path}


def read_vault_entry(uid: str) -> dict | None:
    """Find the file that carries `uid`, whatever it is called today.

    WHY THIS STOPPED BEING A BARE PATH JOIN (task f015001cb087, Argus A179's
    disposition, 2026-09-12). This function used to be
    `VAULT_FILES / f"{uid}.md"` and nothing else, while `<slug>-<uid>.md` is a
    documented, supported filename shape in this Studio. It is also the
    resolver handed to the leg-wait (`release_legs.resolve_leg`), so a
    slug-named attestation produced `LegRefusal: the leg cites an attestation
    that does not resolve` — a refusal that is factually wrong about a file
    sitting on disk, with no hint that a rename would clear it. It fired for
    real on our own v1.96 and was cleared by renaming two files by hand; the
    resolver itself was never touched, which is why the record reads as closed
    and is not.

    IT REUSES `lib.governed_path.resolve_governed_path` RATHER THAN PORTING A
    FALLBACK. `tropo-lock-release-plan.py` already carries a bare-then-glob
    resolver and I proposed copying it; Argus's answer was that copying it
    makes a THIRD reader of "where does a uid live", which is the defect family
    this whole cycle is spent closing. The helper already validates candidate
    frontmatter, containment and ambiguity, so there is one implementation and
    this is a caller of it. Scoped to `home="vault/files"` deliberately: this is
    not the moment to widen a runtime reader to every governed home.

    Absence stays `None` — callers depend on that and it is not an error.
    Ambiguity and unsafe resolution become the runtime's own actionable refusal
    instead of escaping as a stray exception type from a library, because a
    caller that catches nothing would otherwise show an operator a traceback
    where a named contract error belongs.
    """
    from lib.governed_path import (  # noqa: PLC0415
        _UID_MAX, _UID_OK, AmbiguousGovernedPath, UnsafeGovernedPath,
        resolve_governed_path,
    )

    #: A LOOKUP MISS STAYS A MISS. The helper refuses a non-uid-shaped key as
    #: UnsafeGovernedPath, which is right for ITS contract — it also builds
    #: paths for WRITERS, where `../../secret` must never become a filename.
    #: But this function's historical answer to a key with no file behind it
    #: was None, and every caller reads that as "no such record". Letting a
    #: junk key raise would turn misses into crashes in callers that have never
    #: had to catch anything, which is a bigger behaviour change than the bug
    #: being fixed.
    #:
    #: So the shape test runs FIRST, using the helper's OWN rule rather than a
    #: second regex of my own — a private import is the lesser evil against
    #: two definitions of "uid-shaped" drifting apart. A key that is not uid-
    #: shaped is a miss, exactly as before. What still refuses loudly is the
    #: pair that are dangerous rather than merely absent: two files claiming
    #: one uid, and a resolution that escapes its governed home.
    if not uid or len(str(uid)) > _UID_MAX or not _UID_OK.match(str(uid)):
        return None

    try:
        path = resolve_governed_path(uid, VAULT_ROOT, home="vault/files")
    except AmbiguousGovernedPath as exc:
        raise ContractError(
            f"more than one governed file claims uid {uid!r}, so which record "
            f"was meant cannot be decided here: {exc}. Nothing was read.\n"
            f"NEXT — resolve the duplicate: exactly one file may declare a "
            f"given uid in its frontmatter. Read both and recycle or re-mint "
            f"the wrong one (vault/tools/tropo-recycle.py), never delete it."
        ) from exc
    except UnsafeGovernedPath as exc:
        raise ContractError(
            f"the path for uid {uid!r} does not resolve safely inside a "
            f"governed home: {exc}. Nothing was read."
        ) from exc
    except ValueError:
        #: Not a uid at all. The historical behaviour for a junk key was a
        #: missing file, and callers treat that as "no such record"; raising
        #: here would turn a lookup miss into a crash.
        return None

    if path is None:
        return None
    return read_vault_entry_at(path)


def _evidence_ref_resolves(ref: str) -> bool:
    """True when `--evidence-ref` names a record in vault/files: under whatever name it carries today, or, as before,
    a bare `<ref>.md` the entry reader cannot parse.

    v1.106 item 7, slice 3 (task f01566e2bc2a). The check was a bare join, so a slug-named evidence record was refused
    right after `release_legs` had resolved it. Two files claiming the ref raise `ContractError` by name, through
    `read_vault_entry`; a junk ref is a miss, as it was."""
    if read_vault_entry(ref) is not None:
        return True
    return (VAULT_ROOT / "vault" / "files" / f"{ref}.md").is_file()


_UID_BEARING_KEYS = frozenset({
    "uid", "pipeline", "pipeline_uid", "agent_root", "dev_spec_uid", "parent",
    "governed_by", "member_of", "refs", "composes_with", "supersedes", "superseded_by",
    "children", "depends_on_steps", "next_steps", "closes", "related_substrate",
    "triggered_doc_spec_uids", "triggered_test_spec_uids",
    "triggered_doc_activation_uids", "triggered_test_activation_uids",
    "triggered_by_activation", "triggered_by_dev_cycle",
    "triggered_by_release_pipeline", "triggered_spec_uid",
    "triggered_activation_uid", "release_plan_uid", "release_pipeline_run_uid",
})


def _coerce_uid_fields_to_str(fm: dict) -> dict:
    """Ensure UID-bearing frontmatter fields are Python strings before YAML dump.

    yaml.safe_dump writes integer values as bare integers (uid: 37996741), which
    YAML parsers then read back as int — the d3a58cdf whack-a-mole class. This
    coercion makes every write_vault_entry call safe: integers in UID-bearing
    fields become strings, and yaml.safe_dump quotes them correctly.
    """
    out = {}
    for k, v in fm.items():
        if k in _UID_BEARING_KEYS:
            if isinstance(v, int):
                out[k] = str(v)
            elif isinstance(v, list):
                out[k] = [str(i) if isinstance(i, int) else i for i in v]
            else:
                out[k] = v
        else:
            out[k] = v
    return out


class _NoAliasSafeDumper(yaml.SafeDumper):
    """SafeDumper that never emits YAML anchors/aliases (&id001 / *id001).

    Root-cause fix (argus-a115 2026-06-17): when two frontmatter keys share one list object
    (e.g. a pipeline-run's `members` and `member_of`), yaml.safe_dump serializes the second as
    an alias `*id001`. The index regex parser can't resolve aliases, so those edges silently
    vanish from the graph (21 pipeline-run member_of edges were lost this way). Ignoring aliases
    expands every reference to its literal value, so the parser always sees real UIDs.
    """
    def ignore_aliases(self, data):
        return True


_STATUS_ENUM_CACHE: dict[str, frozenset] = {}


def capsule_status_enum(entry_type: str) -> frozenset:
    """The declared `status` vocabulary for a type, READ FROM ITS CAPSULE.

    Not a second copy of the list. The capsule's `enforced_enums.status` is the
    definition; restating it here would make this the site that goes stale the
    next time the vocabulary moves — which is the Studio's dominant defect
    family, and the exact shape of the thing this guard exists to catch.

    An unreadable capsule yields an empty set, which disables the guard rather
    than breaking a write. A guard that can refuse a close over its own failure
    to read a file is worse than no guard.

    WHICH capsule (f015219a69e7 AC6): the one the shared resolver says governs
    the type, never `tropo-<type>` by spelling. Otherwise a tropo- twin that an
    upgrade lands beside a Studio's locked capsule would start enforcing its
    statuses on the Studio's records the moment it arrived. When a Studio's own
    capsule governs, the set is empty: enum enforcement for a Studio type is not
    implemented in this release, and its capsule text says so.
    """
    if entry_type in _STATUS_ENUM_CACHE:
        return _STATUS_ENUM_CACHE[entry_type]
    values: frozenset = frozenset()
    try:
        from lib import template_leg as _template_leg  # noqa: PLC0415
        path = _template_leg.capsule_path_for_type(VAULT_ROOT, entry_type)
        if not path.name.startswith(_template_leg.TROPO_CAPSULE_PREFIX):
            _STATUS_ENUM_CACHE[entry_type] = values
            return values
        text = path.read_text(encoding="utf-8")
        head = text[4:text.index("\n---", 3)]
        declared = (yaml.safe_load(head) or {}).get("enforced_enums") or {}
        found = declared.get("status")
        if isinstance(found, list) and found:
            values = frozenset(str(v) for v in found)
    except Exception:  # noqa: BLE001 — see the docstring
        values = frozenset()
    _STATUS_ENUM_CACHE[entry_type] = values
    return values


def warn_on_out_of_vocabulary_status(uid: str, frontmatter: dict) -> list[str]:
    """Catch a status no capsule declares, AT THE WRITE, whoever the writer is.

    f015dfd68fa7 item 3, ruled by argus-a190: fix the vocabulary outlier AT THE
    WRITER, never by editing records. Measured: 9 pipeline-runs read
    `status: done` against a contract of active/paused/complete/cancelled.

    A CENSUS FOR THE LITERAL WRITER CAME BACK EMPTY. Every tool and lib in this
    Studio was searched for an assignment of `done` to a status; the only three
    hits write a dev-spec, an activation ROOT PROJECT (correct for a project),
    and `run.state.json` in the loop watchdog. Both writers that set a
    pipeline-run's status write `complete`. So the offending writer is already
    gone and the 9 are residue.

    THAT IS EXACTLY WHY THE GUARD IS HERE AND NOT AT A CALL SITE. "I could not
    find the writer" and "there is no writer" are the same grep output, and
    curing the instance I can see is how this class returns. `write_vault_entry`
    is the one chokepoint every runtime write passes through, so a writer I never
    found — or one added next year — is named the first time it writes.

    WARN, NEVER REFUSE. Warn-safe is the default (deb77758) and this path runs
    inside closes; a guard that could block a close over a vocabulary slip would
    do more damage than the slip. It names the value, the contract and the uid,
    and it does not touch the caller's data — silently normalising a value is its
    own defect, one an author would never see.
    """
    entry_type = str(frontmatter.get("type") or "")
    status = frontmatter.get("status")
    if not entry_type or status is None:
        return []
    allowed = capsule_status_enum(entry_type)
    if not allowed or str(status) in allowed:
        return []
    return [f"{uid}: writing {entry_type} status {str(status)!r}, which its capsule "
            f"does not declare — allowed: {', '.join(sorted(allowed))} "
            f"(f015dfd68fa7 item 3). The value is written as given; nothing was "
            f"normalised silently. Fix the writer, not the record."]


PRESERVE_MARKER = (
    "<!-- pipeline-runtime: generated block above. EVERYTHING BELOW THIS LINE IS "
    "PRESERVED across bootstraps and re-authoring (f015f19b6aa0). -->")


def body_preserving_rewrite(uid: str, generated: str) -> tuple[str, list[str]]:
    """Re-author a record's generated body WITHOUT destroying what a human wrote.

    THE MEASURED INCIDENT (f015f19b6aa0, p1, 2026-09-19T22:30Z). `action_bootstrap`
    rewrote `vault/files/<run-uid>.md` from the v2.0 template. Frontmatter was
    carried across; the BODY was replaced wholesale. It silently removed 67 lines
    from `f015ad3650a6` — the AC12 projection answer, ~51 lines written forty
    minutes earlier at argus-a187's explicit direction, carrying the route table,
    the counts over 215 run journals and three instrument corrections. Nothing
    warned. The gesture printed the uid and exited 0.

    That is a destructive write on governed substrate, which Deletion Discipline
    (`0aefe71d`, Mike-pinned) forbids outright. The gesture does not think it is
    deleting anything, which is exactly why it does.

    WHY THIS IS A SHARED HELPER AND NOT A PATCH AT THE BOOTSTRAP. The finding's
    own item 3 says curing one site IS this defect recurring (`f015b0d1834b`).
    The census: FOUR sites in this file write a pipeline-run record. Two pass
    `pr["body"]` straight through and were never destructive (the terminal
    projection and its repair sibling). Two build a body from a template —
    `action_bootstrap` and `trigger-step`'s auto-bootstrap — and both now come
    through here, as must any site added later.

    NEVER DESTROYS, ALWAYS SAYS SO. Warn-safe is the default (`deb77758`): a
    gesture that would discard governed bytes keeps them, names them, and says
    where they went. On a record carrying the marker, only the part below it is
    carried over. On a LEGACY record with no marker the whole existing body is
    preserved verbatim, which can leave the previous generated header sitting in
    the preserved block — the warning says so and says to delete it by hand.
    Preserving something ugly beats deleting something irreplaceable, and a
    heuristic that tried to strip "the bit that looks generated" is how this
    class of bug is reintroduced wearing a tidier coat.

    Returns `(body_to_write, warnings)`.
    """
    entry = read_vault_entry(uid)
    existing = (entry or {}).get("body") or ""
    marked = generated.rstrip() + "\n\n" + PRESERVE_MARKER + "\n"
    if not existing.strip():
        return marked, []

    if PRESERVE_MARKER in existing:
        kept = existing.split(PRESERVE_MARKER, 1)[1]
        if not kept.strip():
            return marked, []
        return marked + kept, []

    kept = existing
    lines = len(kept.splitlines())
    return marked + "\n" + kept, [
        f"{uid}: this record already had a body ({lines} line(s), "
        f"{len(kept.encode('utf-8'))} bytes) and re-authoring would have DESTROYED it "
        f"(f015f19b6aa0). It is preserved verbatim below the generated block — "
        f"nothing was moved and nothing was lost. THE RECORD BODY IS MACHINE-OWNED "
        f"(ruled by argus-a190, 2026-09-20): it is a rendered projection of "
        f"run.jsonl, so agent prose belongs in <run>/thread.md (the capsule's own "
        f"append-only working-memory home) and rulings belong on the governing "
        f"spec. It had no preservation marker, so the previous generated header is "
        f"inside the preserved text — delete that duplicate by hand if you want it "
        f"gone."
    ]


def write_vault_entry(uid: str, frontmatter: dict, body: str, *, atomic: bool = False) -> Path:
    """Write a vault entry, back to the file that already carries this uid.

    THE DUPLICATE THIS CLOSES (Argus A179, 2026-09-12 — the sharpest part of his
    disposition and something I had not seen). Making `read_vault_entry` slug-
    aware without touching this function creates a worse bug than the one it
    fixes: a read resolves `some-slug-f015abcd1234.md`, the caller updates the
    frontmatter, and the write lands in a NEW bare `f015abcd1234.md`. Two files,
    one uid, diverging from that moment — and the next read becomes ambiguous
    and refuses, which is a self-inflicted version of the very failure this task
    exists to remove.

    So an UPDATE goes back to the resolved file. Creation is unchanged: a uid
    with no file yet gets the bare `<uid>.md` name, which is what the minters
    and the native creation path already expect.

    It also carries the vocabulary guard (f015dfd68fa7 item 3) because this is
    the ONE chokepoint every runtime write passes through — see
    `warn_on_out_of_vocabulary_status` for why the guard is here rather than at
    the call site I could find.
    """
    for _vocab_warn in warn_on_out_of_vocabulary_status(uid, frontmatter):
        print(f"[WARN] {_vocab_warn}", file=sys.stderr)
    existing = None
    try:
        from lib import governed_path as _gp  # noqa: PLC0415
    except ImportError:
        _gp = None
    try:
        existing = (_gp.resolve_governed_path(uid, VAULT_ROOT, home="vault/files")
                    if _gp is not None else None)
    except Exception as exc:  # noqa: BLE001
        if _gp is not None and isinstance(exc, _gp.FrontmatterTooLong):
            # f0151743324e: a real file whose identity was not read is not absent. Falling
            # back to the bare name would write a second file for one uid, so the write stops.
            raise
        #: A resolver problem must never stop a write that would otherwise
        #: succeed — ambiguity is surfaced by the READ path, which refuses
        #: loudly. Falling back to the bare name here preserves the historical
        #: behaviour exactly.
        existing = None
    path = existing if existing is not None else VAULT_FILES / f"{uid}.md"
    fm_yaml = yaml.dump(_coerce_uid_fields_to_str(frontmatter),
                        Dumper=_NoAliasSafeDumper,
                        default_flow_style=False, sort_keys=False,
                        allow_unicode=True, width=200)
    content = f"---\n{fm_yaml}---\n{body}"
    if atomic:
        from lib import lock_transaction
        lock_transaction._atomic_write(path, content)
    else:
        path.write_text(content)
    return path


# ---------------------- pipeline definition resolution ----------------------

def _declarations_from_snapshot(run_folder: Path):
    """This run's steps AND their parsed declarations, from its own snapshot.

    Returns (step_uids, nodes) or None when the run predates snapshots, so
    legacy runs keep working unchanged — which is why this is a fallback rather
    than a hard requirement.

    The nodes are parsed from the PINNED BYTES, not re-read from the vault. That
    is the difference between a snapshot that describes a run and one that
    governs it: with the sources edited the run still sees what it started
    under, and with the sources deleted it still runs at all.

    A snapshot that EXISTS but does not verify raises rather than falling back.
    Quietly reverting to the live vault would be the contract swap §1 forbids,
    arriving through the error path instead of the front door.
    """
    path = run_folder / "declaration-snapshot.json"
    if not path.is_file():
        return None
    from lib import ignition as _ig

    loaded = _ig.load_snapshot(path)  # verifies digests; refuses a tampered file
    nodes: dict = {}
    for uid, text in (loaded["declarations"] or {}).items():
        parts = text.split("---", 2)
        if len(parts) < 3:
            continue
        try:
            frontmatter = yaml.safe_load(parts[1]) or {}
        except Exception as exc:
            raise ValidationError(
                f"declaration snapshot for {uid} does not parse: {exc}. The run "
                "cannot execute a contract it cannot read, and falling back to "
                "the live entry would substitute a different one."
            ) from exc
        if isinstance(frontmatter, dict):
            nodes[uid] = frontmatter
    return list(loaded["declared_steps"]), nodes


def resolve_workflow_node_tree(root_uid: str) -> dict:
    """Walks pipeline definition recursively. Returns dict mapping step_uid -> step frontmatter."""
    nodes: dict[str, dict] = {}
    queue = [root_uid]
    seen: set[str] = set()
    while queue:
        uid = queue.pop(0)
        if uid in seen:
            continue
        seen.add(uid)
        entry = read_vault_entry(uid)
        if entry is None:
            raise ValidationError(f"pipeline node UID {uid!r} does not resolve")
        nodes[uid] = entry["frontmatter"]
        children = entry["frontmatter"].get("children") or []
        if isinstance(children, list):
            for child_uid in children:
                # D2 (v1.63): coerce YAML-integer UIDs to str — YAML parses unquoted
                # 8-digit hex-looking ints (e.g. 37996741) as integers, silently
                # dropping them from the step set. Coerce before the isinstance check.
                if isinstance(child_uid, int):
                    child_uid = str(child_uid)
                if isinstance(child_uid, str) and re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", child_uid):  # accepts-both (3d430852)
                    queue.append(child_uid)
    return nodes


def collect_step_nodes(nodes: dict) -> list[str]:
    """Returns step UIDs (leaf nodes — children: empty)."""
    steps = []
    for uid, fm in nodes.items():
        children = fm.get("children")
        if not children:
            steps.append(uid)
    return steps


# ---------------------- run-folder + jsonl ----------------------

def run_folder_for(pipeline_run_entry: dict) -> Path:
    rf = pipeline_run_entry.get("run_folder")
    if not rf:
        raise ValidationError(f"pipeline-run entry missing required run_folder: field")
    return (VAULT_ROOT / rf).resolve()


def current_jsonl_path(run_folder: Path) -> Path:
    """Return current jsonl segment path (run.jsonl or latest run-NNN.jsonl)."""
    index_path = run_folder / "run-index.json"
    if index_path.is_file():
        idx = json.loads(index_path.read_text())
        segments = idx.get("segments", [])
        if segments:
            return run_folder / segments[-1]
    return run_folder / "run.jsonl"


def event_count(jsonl_path: Path) -> int:
    if not jsonl_path.is_file():
        return 0
    with jsonl_path.open() as f:
        return sum(1 for line in f if line.strip())


def append_event(run_folder: Path, event: dict) -> None:
    """Atomic append with fcntl.flock + rollover on size cap (§6 spec)."""
    current = current_jsonl_path(run_folder)
    if current.is_file() and event_count(current) >= EVENT_SIZE_CAP:
        # Rollover
        next_n = 2
        while (run_folder / f"run-{next_n:03d}.jsonl").exists():
            next_n += 1
        new_segment = f"run-{next_n:03d}.jsonl"
        idx_path = run_folder / "run-index.json"
        idx = json.loads(idx_path.read_text()) if idx_path.is_file() else {"segments": ["run.jsonl"]}
        idx["segments"].append(new_segment)
        idx_path.write_text(json.dumps(idx, indent=2))
        current = run_folder / new_segment
    current.touch(exist_ok=True)
    with current.open("a") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(json.dumps(event) + "\n")
            f.flush()
            os.fsync(f.fileno())
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def read_events(run_folder: Path) -> list[dict]:
    """Read all events across all segments."""
    events: list[dict] = []
    idx_path = run_folder / "run-index.json"
    if idx_path.is_file():
        segments = json.loads(idx_path.read_text()).get("segments", ["run.jsonl"])
    else:
        segments = ["run.jsonl"]
    for seg in segments:
        seg_path = run_folder / seg
        if not seg_path.is_file():
            continue
        with seg_path.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return events


def make_event(event_type: str, actor: str, *,
               actor_label: str | None = None,
               step: str | None = None,
               stage: str | None = None,
               data: dict | None = None,
               trace_id: str,
               parent_span_id: str | None = None) -> dict:
    return {
        "event": event_type,
        "ts": now_iso(),
        "actor": actor,
        "actor_label_resolved": actor_label,
        "step": step,
        "stage": stage,
        "data": data or {},
        "schema_version": SCHEMA_VERSION,
        "trace_id": trace_id,
        "span_id": mint_span_id(),
        "parent_span_id": parent_span_id,
    }


def stamp_tested_tree(data: dict, *, subject: str) -> dict:
    """This runtime's binding of `lib.tested_tree.stamp_receipt` to VAULT_ROOT.

    The logic lives in `lib/` because it has callers beyond this file — tropo-verify
    (f015bfb3d2e5) is the next one (placement asked for by argus-a186, 2026-09-19).
    Read `tested_tree.stamp_receipt` for what it does and why it exists; this is a
    one-line adapter so the six emit sites below stay readable.

    A new `verification_receipt` emit site that does not call this is the original
    defect again. `test_every_verification_receipt_site_stamps_provenance` counts the
    sites and fails when they diverge — it enumerates rather than sampling, because
    the census that found the defect reported five sites when there were six.

    f0153d5c0e74 V2 (argus-a187): every emit now reaches the one receipt
    constructor, `lib/verification_receipt.stamp`, which checks the shape (the three
    leading fields, in order; an unknown verdict warns) and then stamps through
    `tested_tree`, exactly as before. The sites' own dicts are unchanged, so the
    events they write are byte-identical; tropo-verify is the constructor's other caller.
    """
    from lib import verification_receipt as _vr
    return _vr.stamp(data, root=VAULT_ROOT, subject=subject)


# ---------------------- state derivation (§6) ----------------------

# 77ec1d61 (v1.94 Stream 5): the cutover before which the exit-code shortcut
# still confers 'verified' (historical runs keep their grades — v1.93's freeze
# was attested under Mike's authority and must not retroactively re-grade),
# and after which a verification_receipt is the only grantor. ISO-Z strings
# compare lexicographically in this schema's uniform format; events with no
# parseable timestamp default to the pre-cutover side (conservative: preserve
# the old grade rather than silently un-verify a legacy row).
RECEIPT_PARITY_CUTOVER_TS = "2026-08-30T00:00:00Z"


def _pre_receipt_parity_cutover(ev: dict, era: dict | None = None) -> bool:
    """77ec1d61's cutover, BOUNDED per 38a0e0a5 — both timestamp gaps, one helper.

    - STREAM POSITION beats the stamp: an event appended after the first
      post-cutover event in its run is post-cutover regardless of its stamp.
      Closes the ts-inversion sibling — a late-appended step_completed
      carrying a forged pre-cutover stamp no longer reopens the exit-code
      shortcut (reproduced by the property suite's generator at sequence 15
      when the honest-sort is removed; that mask retires with this cure).
    - The ts-LESS branch is bounded by RUN ERA: an absent stamp inherits the
      pre-cutover shortcut only when the run itself predates the cutover —
      evidence: the earliest ts-bearing event folded so far. A ts-less
      step_completed in a post-cutover run earns nothing; the writer
      forgetting the stamp is the validator's warning to raise, never a
      grade to keep. 30 of 472 real v1.93-era rows are ts-less in
      pre-cutover runs — they keep their grades (why the absent-field
      default stayed lenient until it could be bounded like this).
    - `era=None` (no context) is the degenerate pre-38a0e0a5 shape kept for
      direct callers/tests: no position evidence, no era evidence.
    """
    era = era or {}
    if era.get("saw_post_cutover_event"):
        return False
    ts = str(ev.get("ts") or "")
    if ts:
        return ts < RECEIPT_PARITY_CUTOVER_TS
    earliest = str(era.get("earliest_ts") or "")
    if earliest:
        return earliest < RECEIPT_PARITY_CUTOVER_TS
    return True


def derive_state(events: list[dict]) -> dict:
    """Fold events left-to-right into current state.

    v1.46.0.1 fix (V48 finding 2026-05-20): per-step `pause_resumed_pending` set
    tracks approval-required steps that have been pause_resumed since their last
    pause_started. action_step_start consults this set to fire step_started
    instead of looping pause_started. Cleared when step_started fires.
    """
    state = {
        "step_status": {},
        "skip_authorizations": {},
        "step_spans": {},  # step_uid -> {started: span_id, completed: span_id, ...}
        "last_step_event": {},
        "run_status": "active",
        "current_step": None,
        "last_event_ts": None,
        "pause_resumed_pending": set(),
        # 38a0e0a5 era context (stream position + run era, folded as-we-go):
        # earliest_ts is the strongest pre-cutover evidence a run can show;
        # saw_post_cutover is the position bound that beats any stamp.
        "era_earliest_ts": None,
        "era_saw_post_cutover": False,
    }
    for i, ev in enumerate(events):
        et = ev.get("event")
        step = ev.get("step")
        state["last_event_ts"] = ev.get("ts")
        # Era snapshot AS-OF-BEFORE this event: the cutover decision at the
        # step_completed branch below must not see the event's own stamp as
        # prior-stream evidence (an event is never "after itself").
        era = {"earliest_ts": state["era_earliest_ts"],
               "saw_post_cutover_event": state["era_saw_post_cutover"]}
        if et == "step_declared":
            sid = ev["data"].get("step_id")
            if sid:
                state["step_status"][sid] = "declared"
        elif et == "step_reverify_opened" and step:
            # v1.93 (argus-a161): the reader for reverify-step. Returns an
            # instrument step whose AC7 receipt named a SUPERSEDED candidate to
            # 'declared' so the verification RE-EXECUTES through the unchanged
            # start/complete/verify path. Deliberately 'declared', not
            # 'completed': re-verification must run, never inherit. The action
            # that writes this event refuses unless the step is verified or
            # skipped (v1.93 endgame, argus-a162), is an instrument node, and
            # holds NO receipt naming the active candidate — so no current green
            # can reach this branch.
            #
            # I emitted this event before writing this reader and the state
            # machine silently ignored it: a writer with no reader, which is the
            # exact defect class this studio spent v1.93 removing. Caught by the
            # step refusing to become eligible.
            state["step_status"][step] = "declared"
            state["step_spans"].pop(step, None)
            state["pause_resumed_pending"].discard(step)
        elif et == "step_started" and step:
            state["step_status"][step] = "started"
            state["step_spans"].setdefault(step, {})["started"] = ev.get("span_id")
            state["current_step"] = step
            # The step has fired for real; clear any pending approval token
            state["pause_resumed_pending"].discard(step)
        elif et == "step_completed" and step:
            natural = (ev.get("data") or {}).get("natural_verdict")
            ev_data = ev.get("data") or {}
            if natural == "pass":
                # v1.66 S1 fix (b): promote to 'verified' ONLY when the verdict
                # comes from a real engine-sourced mechanism — signaled by the
                # presence of 'verification_command_exit_code' in event data (set
                # by the engine's command runner). A bare natural_verdict=pass with
                # no engine evidence stays at 'completed'; it must earn 'verified'
                # via a subsequent verification_receipt (Argus A102 ed04d931 §b).
                #
                # v1.94 Stream 5 (77ec1d61, argus-a163 spec, talos-t53 build): the
                # exit-code signal is engine-sourced but never proved a RECEIPT was
                # emitted — action_step_complete's command path wrote step_completed
                # with an exit code and no verification_receipt, so state said
                # 'verified' while the bus held no receipt. Three live
                # manifestations in v1.93; two were patched narrowly; the third
                # (a vc:true command-passed step) was left for this root fix.
                # Grade-through-receipt chosen: 'verified' has ONE grantor — the
                # verification_receipt fold below. This branch still promotes for
                # PRE-CUTOVER events so historical runs (v1.93's attested freeze
                # among them) do not re-grade; post-cutover, the WRITER emits the
                # receipt in the same transaction, so the fold confers the grade
                # the shortcut used to grant unilaterally.
                if "verification_command_exit_code" in ev_data and _pre_receipt_parity_cutover(ev, era):
                    state["step_status"][step] = "verified"
                else:
                    state["step_status"][step] = "completed"
            else:
                state["step_status"][step] = "completed"
            state["step_spans"].setdefault(step, {})["completed"] = ev.get("span_id")
        elif et == "verification_receipt" and step:
            verdict = (ev.get("data") or {}).get("verdict")
            if verdict == "pass":
                state["step_status"][step] = "verified"
        elif et == "step_criteria_amended" and step:
            # Amending criteria invalidates the prior asserted verification — reset
            # to "completed" so verify-step can compute a real receipt on the new criteria.
            # (Vela V56 00000668 2026-06-01 — closes the asserted-natural_verdict status hole)
            if state["step_status"].get(step) == "verified":
                state["step_status"][step] = "completed"
        elif et == "tropo.release.package_superseded":
            _inv = (ev.get("data") or {}).get("invalidated_steps") or []
            if not isinstance(_inv, (list, tuple, set)):
                _inv = []
            # `.get(key, [])` returned None when the key was present with a JSON
            # null, crashing every action that derives state for that run with a
            # TypeError instead of refusing cleanly. Found by the same recheck.
            for invalidated in _inv:
                if invalidated in state["step_status"]:
                    state["step_status"][invalidated] = "declared"
                    state["step_spans"].pop(invalidated, None)
            state["current_step"] = None
        elif et == "step_reopened" and step:
            # reopen-step (action_reopen_step): the produce step returns to
            # 'declared' ONLY if the journal, up to this row, shows its candidate
            # retired: a tropo.release.candidate_invalidated row after the step's
            # latest completion/receipt, and no candidate_built after that
            # invalidation. A hand-authored reopen over a live candidate leaves
            # the green standing -- the replay guard, same shape as redeclare's.
            _prior_rows = events[:i]
            _last_done = max((i for i, e in enumerate(_prior_rows)
                              if e.get("step") == step
                              and e.get("event") in ("step_completed", "verification_receipt")),
                             default=-1)
            _last_inv = max((i for i, e in enumerate(_prior_rows)
                             if e.get("event") == "tropo.release.candidate_invalidated"),
                            default=-1)
            _built_after = any(e.get("event") == "tropo.release.candidate_built"
                               for e in _prior_rows[_last_inv + 1:]) if _last_inv >= 0 else True
            if step == "8654900a" and _last_inv > _last_done and not _built_after \
                    and state["step_status"].get(step) in ("verified", "completed"):
                state["step_status"][step] = "declared"
                state["step_spans"].pop(step, None)
                state["current_step"] = None
        elif et == "step_redeclared" and step:
            # GUARDRAIL 1, second half -- CORRECTED 2026-08-28 after four
            # independent verifiers refuted the first version of this block AND
            # the comment that stood here.
            #
            # WHAT THE OLD COMMENT CLAIMED, falsely: that replay "ALSO refuses"
            # to honour a redeclare for a step carrying a completion or receipt.
            # It did not. It checked only the immediately-prior REPLAYED status,
            # so two hand-authored lines -- step_started, then step_redeclared --
            # walked a REAL green (a step with a real verification_receipt) to
            # 'declared' and back into eligible_steps, against the UNMUTATED
            # engine. Three of four verifiers reproduced it independently. The
            # false comment was the worse half of the defect: the next reviewer
            # would have trusted it.
            #
            # Both readers now apply the same completion/receipt scan. They are
            # NOT byte-identical, and I am not claiming again that they are:
            # a second G4 recheck proved a divergence on a string-shaped
            # invalidated_steps payload, where derive_state iterates the value
            # (a string yields characters, resetting nothing) while the scan
            # used `step in value` (substring containment on a string, which
            # DID reset). The step stayed 'verified' to one reader while its
            # real completion was scoped out for the other, and the EMITTER
            # would then walk it to 'declared'. Both readers now require a
            # list/tuple/set, so a malformed payload resets nothing anywhere.
            #
            # This is the SECOND false comment I wrote into this block in one
            # day -- the first claimed the replay refused completions when it
            # did not. Both were caught by someone else running something. A
            # comment asserting a property the code does not have is the defect
            # this file keeps producing; state the bound, not the aspiration.
            #
            # HONEST BOUND on what this buys (verifier 2's calibration, and it
            # corrects my own rationale): the journal has NO tamper resistance
            # for a text editor to defeat -- one forged `step_declared` line
            # already returns any step to 'declared' unconditionally, and always
            # has. So this guard is not a defence against forgery. It is a
            # defence against ENGINE BUGS and FUTURE CALLERS emitting this event
            # in a state the emitter would have refused. That is worth having,
            # and it is a smaller claim than the one I made.
            _prior = state["step_status"].get(step)
            _blocked = any(
                (_e.get("step") == step
                 and _e.get("event") in ("step_completed", "verification_receipt"))
                for _e in events[:i]
                if _redeclare_scan_active(events, step, i, _e)
            )
            if _prior in ("started", "declared") and not _blocked:
                state["step_status"][step] = "declared"
                state["step_spans"].pop(step, None)
                if state.get("current_step") == step:
                    state["current_step"] = None
        elif et == "step_failed" and step:
            state["step_status"][step] = "failed"
        elif et == "step_skipped" and step:
            state["step_status"][step] = "skipped"
        elif et == "skip_authorization":
            sid = (ev.get("data") or {}).get("step_id")
            if sid:
                state["skip_authorizations"][sid] = ev.get("span_id")
        elif et == "pause_started":
            state["run_status"] = "paused"
        elif et == "pause_resumed":
            state["run_status"] = "active"
            # Resolve which step this resume is approving. Prefer explicit
            # data.step (v1.46.0.1+ schema); fall back to walking backward to the
            # most recent pause_started to recover the step UID for legacy events.
            paused_step = ev.get("step") or (ev.get("data") or {}).get("step")
            if not paused_step:
                for prior in reversed(events[:i]):
                    if prior.get("event") == "pause_started":
                        paused_step = (prior.get("data") or {}).get("step")
                        break
            if paused_step:
                state["pause_resumed_pending"].add(paused_step)
        elif et == "workflow_complete":
            state["run_status"] = "complete"
        elif et == "status_changed":
            new_status = (ev.get("data") or {}).get("status")
            if new_status:
                state["run_status"] = new_status
        elif _terminal_events.is_terminal(et) and et not in _RECOGNIZER_OWNED_TERMINALS:
            # f015dfd68fa7 / §384, Mike-backed 2026-09-20: a run whose own journal
            # carries its pipeline kind's TERMINAL event is complete, whatever
            # route closed it.
            #
            # Before this, only `workflow_complete` (above) said so, and that is
            # emitted by ONE route. A run closed natively carries `dev_closed` —
            # the canonical close receipt — and derived to `active` forever, so
            # the record and the derived state disagreed on 46 of 50 closed runs.
            #
            # The vocabulary is NOT spelled here. `lib/terminal_events` is the one
            # home for "has this run ended?", derived by measurement over 213 real
            # journals rather than by reading event names: every terminal event
            # scores >=77.8% and every lookalike <=1.4%. A census that knew only
            # `dev_closed` and applied it to every pipeline kind is precisely the
            # error that registry was built to end (f015aee4cdd5 §Correction), and
            # hardcoding a second list here would be that error's next generation.
            state["run_status"] = "complete"
        # 38a0e0a5 era fold — AFTER the branches, so this event's own ts is
        # only ever evidence for the events that FOLLOW it in the stream.
        _era_ts = str(ev.get("ts") or "")
        if _era_ts:
            if state["era_earliest_ts"] is None or _era_ts < state["era_earliest_ts"]:
                state["era_earliest_ts"] = _era_ts
            if _era_ts >= RECEIPT_PARITY_CUTOVER_TS:
                state["era_saw_post_cutover"] = True
        if step:
            state["last_step_event"][step] = ev
    evidence, diagnostic = _release_close_evidence(events, state)
    if evidence:
        from lib.release_close_recognition import apply_closed_evidence
        apply_closed_evidence(state, evidence)
    elif any((ev.get("event") or ev.get("type")) == "tropo.release.closed" for ev in events):
        state["release_close_diagnostic"] = diagnostic
    return state


def _release_close_evidence(events: list[dict], state: dict):
    from lib import release_close_recognition as _rcr
    from lib.release_bindings import declarations_in_source

    publisher = "tropo-publish-release.py"
    closes = [ev for ev in events if (ev.get("event") or ev.get("type")) == "tropo.release.closed"]
    if not closes:
        return None, "no release closure event"
    steps: list = []
    if any((ev.get("event") or ev.get("type")) == "step_declared" for ev in events):
        # Only a run that declares steps binds its close to the publish step; a seed-only
        # run (f015bdbc89e3) has no binding to resolve, so this read cannot block it.
        try:
            declarations = declarations_in_source(_TOOLS_DIR / publisher)
            steps = [str(row["step_uid"]) for row in declarations
                     if row.get("kind") == "tool"
                     and row.get("entry") == publisher + ":cmd_fire"]
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            return None, "cannot resolve publish binding: " + str(exc)
    # f015bdbc89e3: a v3 release's close is read from committed evidence alone, so it
    # replays the same on any clone. The run seed names who opened the release run
    # (authorized_by); a v3 receipt's publication is on the bus. Neither consults the
    # machine-local closure journal.
    seeds = [ev.get("data") or {} for ev in events
             if (ev.get("event") or ev.get("type")) == "run_created"]
    authorizer, bus_events, receipt_gap, verified_v3 = None, [], "", False
    if len(closes) == 1 and len(seeds) == 1:
        data = closes[0].get("data") or {}
        sha = str(data.get("receipt_sha256") or "")
        from lib import release_receipt as _rr
        try:
            receipt = _rr.load_release_receipts(VAULT_ROOT).get(sha) or {}
            if not receipt:
                receipt_gap = f"its receipt {sha[:12]} is not in the receipt store"
        except Exception as exc:  # noqa: BLE001 -- unreadable store: not KNOWN v3; v2 replays as before
            receipt, receipt_gap = {}, f"the receipt store is unreadable ({type(exc).__name__}: {exc})"
        if receipt.get("schema_version") == _rr.SCHEMA_VERSION_V3:
            # The v3 path, and the only one the seed's authorizer may close: the portable
            # receipt binds run, identities and transaction in the replay itself (Metis
            # G146, evt 724); a missing, tampered or foreign receipt refuses here.
            try:
                _closure_binds_receipt(data, str(seeds[0].get("activation_uid") or ""),
                                       str(seeds[0].get("pipeline_run_uid") or ""))
                bus_events = _rcr.bus_publications(sha, vault_root=VAULT_ROOT,
                                                   tools_dir=_TOOLS_DIR)
            except Exception as exc:  # noqa: BLE001 -- replay never raises; it names the gap
                return None, (f"the v3 closure for receipt {sha[:12]} does not bind: "
                              f"{type(exc).__name__}: {exc}")
            authorizer = _rcr.party_uid_for_agent(VAULT_ROOT, seeds[0].get("authorized_by"))
            verified_v3 = True
    evidence, diagnostic = _rcr.closed_evidence(
        events, state, publish_steps=steps, publisher=publisher,
        pipeline_uid=RELEASE_PIPELINE_ROOT_UID, bus_events=bus_events, authorizer=authorizer,
        verified_v3=verified_v3)
    if evidence is None and receipt_gap:
        # A refusal whose real cause is the receipt says so: no v3 or owner path can
        # apply without it. A v2 close never needed the receipt here, and still does not.
        diagnostic = f"{diagnostic}; {receipt_gap}"
    return evidence, diagnostic


def recognize_release_close(run_folder: Path, *, dry_run: bool = False) -> dict:
    """Catch the state projection up to an existing publisher close, idempotently.

    No journal or governed record is authored here. A contradiction leaves all
    bytes untouched and returns a diagnostic; publication has already happened.
    """
    from lib.release_close_recognition import apply_closed_evidence

    path = Path(run_folder) / "run.state.json"
    result = {"recognized": False, "changed": False, "diagnostic": ""}
    try:
        events = read_events(Path(run_folder))
        if not path.exists():
            # A run that was never bootstrapped (a v3 release run: seed plus closure)
            # has no state projection to catch up. Its replay IS the projection, so it
            # is verified the same way and nothing is written (f015bdbc89e3 item 4).
            return _recognize_from_replay(events, result)
        before = path.read_text(encoding="utf-8")
        current = json.loads(before)
        if not isinstance(current, dict) or not isinstance(current.get("step_status"), dict):
            raise ValueError("run state is not a bootstrapped mapping")
        evidence, diagnostic = _release_close_evidence(events, current)
        if not evidence:
            result["diagnostic"] = diagnostic
            return result
        data = evidence["event"]["data"]
        for field, key in (("release_pipeline_run_uid", "pipeline_run_uid"),
                           ("release_activation_uid", "activation_uid")):
            if data[field] != current.get(key):
                raise ValueError("closure disagrees with state identity: " + key)
        if current.get("pipeline_uid") != RELEASE_PIPELINE_ROOT_UID:
            raise ValueError("state belongs to an unrelated pipeline")
        run_uid, activation_uid = current["pipeline_run_uid"], current["activation_uid"]
        _require_closure_agrees(data, run_uid, activation_uid, current["pipeline_uid"])
        updated = json.loads(before)
        apply_closed_evidence(updated, evidence)
        updated["eligible_steps"] = []
        # F1 step 5: a closed release has nothing left to halt on, so the two
        # optional policy keys leave with the eligible steps.
        updated.pop("policy_context", None)
        updated.pop("policy_nodes", None)
        updated["pause_resumed_pending"] = [step for step in updated.get("pause_resumed_pending", [])
                                            if step != evidence["step"]]
        updated["last_event_ts"] = evidence["event"].get("ts") or evidence["event"].get("time")
        changed = updated != current
        if changed and not dry_run:
            temporary = path.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
            temporary.replace(path)
        result.update(recognized=True, changed=changed and not dry_run,
                      would_change=changed, diagnostic=diagnostic, step=evidence["step"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ContractError) as exc:
        result["diagnostic"] = "release closure not projected: " + str(exc)
    return result


#: The pipeline-run record's close. `complete` is the capsule's terminal; `done` is what
#: close-release stamped before f015bdbc89e3 and is still read, never written.
_RUN_RECORD_CLOSED = ("complete", "done")


def _require_closure_agrees(data: dict, run_uid: str, activation_uid: str,
                            pipeline_uid: str) -> None:
    """The pipeline-run record and the receipt on disk agree with the closure event.
    Raises ValueError/ContractError naming the disagreement; shared by the persisted
    and the replay-only recognition so the two cannot verify differently."""
    from lib.release_close_recognition import IDENTITY_FIELDS
    fm = (read_vault_entry(run_uid) or {}).get("frontmatter") or {}
    if (str(fm.get("status") or "").lower() not in _RUN_RECORD_CLOSED
            or fm.get("pipeline") != pipeline_uid):
        raise ValueError("pipeline-run entry does not agree with publisher closure")
    _closure_binds_receipt(data, activation_uid, run_uid)


def _closure_binds_receipt(data: dict, activation_uid: str, run_uid: str) -> bool:
    """The portable receipt on disk binds this closure; returns whether it is v3.

    Shared by the replay and the persisted projection (Metis G146, evt 724: validate
    and bind in replay AND projection), so the two cannot verify differently. The
    receipt is loaded, digest-checked, validated as closure authority and bound to the
    run by _load_and_bind_receipt (a v3 receipt through its release entry). The
    closure's five identities must equal the receipt's. A v2 receipt carries the
    close's transaction id, which must match. A v3 receipt carries the publisher's
    own, so a v3 close's transaction must be the one derived from exactly this run
    and this receipt, as the publisher's close and AC8 both issue it. Raises
    ValueError or ContractError naming the disagreement."""
    from lib.release_close_recognition import IDENTITY_FIELDS
    from lib import release_receipt as _rr
    sha = str(data.get("receipt_sha256") or "")
    receipt = _load_and_bind_receipt(sha, activation_uid, run_uid)
    v3 = receipt.get("schema_version") == _rr.SCHEMA_VERSION_V3
    fields = tuple(IDENTITY_FIELDS) + (() if v3 else ("transaction_id",))
    if any(str(receipt.get(field) or "") != str(data.get(field) or "") for field in fields):
        raise ValueError("publication receipt disagrees with closure identity")
    if v3 and str(data.get("transaction_id") or "") != f"close-release-{run_uid}-{sha[:12]}":
        raise ValueError("closure transaction does not bind this run and receipt")
    return v3


def _recognize_from_replay(events: list[dict], result: dict) -> dict:
    """Recognition for a run with no state file: the replay's projection, verified by
    the same agreement checks as the persisted path, and nothing written."""
    state = derive_state(events)
    evidence = state.get("release_close")
    if not evidence:
        result["diagnostic"] = state.get("release_close_diagnostic") or "no release closure event"
        return result
    seeds = [ev.get("data") or {} for ev in events
             if (ev.get("event") or ev.get("type")) == "run_created"]
    seed = seeds[0] if len(seeds) == 1 else {}
    data = evidence["event"]["data"]
    _require_closure_agrees(data, str(seed.get("pipeline_run_uid") or ""),
                            str(seed.get("activation_uid") or ""),
                            str(seed.get("pipeline_uid") or seed.get("pipeline") or ""))
    result.update(recognized=True, changed=False, would_change=False,
                  diagnostic="publisher closure recognized from the replay (no state file)",
                  step=evidence["step"])
    return result


_GOVERNED_TERMINAL_RUN_STATUSES = frozenset({"cancelled", "superseded"})
_GOVERNED_TERMINAL_ACTIVATION_STATUSES = frozenset(
    {"cancelled", "superseded"}
)


def _governed_terminal_lifecycle(activation: dict,
                                 pipeline_run: dict) -> tuple[str | None, str | None]:
    """Return the governed stop-state for ordinary mutations, if any."""
    afm = activation.get("frontmatter") or {}
    rfm = pipeline_run.get("frontmatter") or {}
    run_status = str(rfm.get("status") or "").strip().lower()
    if run_status in _GOVERNED_TERMINAL_RUN_STATUSES:
        return run_status, "pipeline-run.status"
    activation_status = str(afm.get("status") or "").strip().lower()
    if activation_status in _GOVERNED_TERMINAL_ACTIVATION_STATUSES:
        return activation_status, "activation.status"
    return None, None


def _apply_governed_lifecycle(activation: dict, pipeline_run: dict,
                              state: dict) -> dict:
    """Overlay terminal governed lifecycle onto the event replay projection.

    Events remain authoritative for normal completion and recovery. A governed
    cancellation/supersession is authoritative over an incomplete historical
    event prefix and cannot be replayed back into an active run.
    """
    governed_status, governed_source = _governed_terminal_lifecycle(
        activation, pipeline_run)
    if governed_status:
        state["run_status"] = governed_status
        state["governed_terminal"] = True
        state["governed_lifecycle_source"] = governed_source
    return state


def _get_or_create_run_nonce(run_folder: Path) -> str:
    """Read the run's bootstrap secret nonce from an existing run.state.json, or mint one.

    S9 round-2 fix (v1.80 addendum, f417a577): the nonce is generated with os.urandom
    (not derivable from run_uid/work-shape/timestamps), written into run.state.json's
    `run_nonce` field ONCE — at whichever write is first to touch this folder (i.e.
    bootstrap) — and preserved verbatim by every subsequent write. It is never rewritten
    once present, and it is never included in the minted key (see release_authorization.py).
    """
    state_path = run_folder / "run.state.json"
    if state_path.is_file():
        try:
            existing = json.loads(state_path.read_text())
        except Exception:
            existing = {}
        nonce = existing.get("run_nonce")
        if nonce:
            return str(nonce)
    return os.urandom(16).hex()


# ---------------------- F1 step 5: the bound claim policy ----------------------
#
# Design r4.1 (agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md, its
# §13 amendments binding), authorized by Argus A179 ("PROCEED 5a", 2026-09-12)
# with four corrections. A release run binds its lock's evaluated claim policy
# ONCE, at bootstrap, as a `policy_context_bound` row. Every reader here asks
# that binding, through `release_applicability.bound_policy`, instead of
# re-deriving the policy from a plan or a ledger that keeps moving after the lock.
#
# One status comes out of it, `not_applicable`, and it is DERIVED, never
# journaled: `_apply_policy_overlay` puts it on a node the binding excludes, once
# the exclusion is materialized for the active candidate's bytes and the node's
# own upstream is satisfied. Dev runs, pre-F1 runs and release runs whose binding
# is absent or unverifiable get no overlay, so their state is exactly what
# derive_state says.


class PolicyView:
    """A run's bound claim policy, read once per state derivation.

    `context` is release_applicability's PolicyContext: ABSENT, UNVERIFIABLE,
    DRIFTED or VERIFIED. `applicability` and `selection` exist only for a
    VERIFIED context and are None everywhere else, which is what keeps every
    shared rule below exactly what it was before step 5. `raw_step_status` is
    derive_state's answer before the overlay, kept for the one reader that has to
    see it: the policy-skip writer's raw-status guard.
    """

    __slots__ = ("context", "applicability", "selection", "raw_step_status")

    def __init__(self, context, applicability=None, selection=None,
                 raw_step_status=None):
        self.context = context
        self.applicability = applicability
        self.selection = selection
        self.raw_step_status = dict(raw_step_status or {})


def _policy_drift_recovery(pipeline_run_frontmatter: dict) -> str:
    """The supported ways out of a DRIFTED binding, as every refusal prints them.

    Argus r4.1: "Report the supported recovery command when DRIFTED is shown", and
    add no general rebind gesture. The lock refuses a second lock of one plan
    ("Re-locking is not a retry"), so a policy that really changed leaves through
    the lock tool's own abandonment transaction, which is pre-ship only and
    refuses once anything is public. Inputs only a person can supply are named
    in angle brackets, never invented.
    """
    # F1 step 6: the sentence itself lives in `release_applicability.drift_recovery`
    # so the freeze and fire doors print the same one; this only spells the lock
    # tool's path from where the engine stands.
    from lib import release_applicability as _ra  # noqa: PLC0415
    try:
        lock_tool = "python3 " + str(
            (Path(__file__).resolve().parent / "tropo-lock-release-plan.py")
            .relative_to(Path(VAULT_ROOT).resolve()))
    except (ValueError, OSError):
        lock_tool = "python3 tropo-lock-release-plan.py"
    return _ra.drift_recovery(pipeline_run_frontmatter, lock_tool=lock_tool)


def _render_policy_action(activation_uid: str):
    """node_applicability's (verb, argument) pair, as the command to run.

    The library returns a pair and never argv, because it knows nothing about
    this CLI; the projection needs a line the walker can hand over as it is.
    `apply-policy-skip` needs nothing a person must supply and runs under the
    default --actor (the open question in the step 5a receipt). `apply-skip`
    (the B1 re-record of an excusal for rebuilt bytes) and `reverify-step`
    name their --actor (and reverify its --reason) as the exact missing input,
    never invented (f015f14e32e7 rule 1: the runnable command with known
    arguments, or the exact missing input).
    """
    base = f"{_this_command()} --activation-uid {activation_uid}"

    def render(action) -> str:
        verb, argument = action
        if verb == "reverify-step":
            return (f"{base} reverify-step {argument} --actor <who re-opens it> "
                    f"--reason '<why the receipt must be re-earned>'")
        if verb == "apply-skip":
            #: The re-recorded row is the one the freeze and the publish gate
            #: read (both filter to the shipping digest), so its attester must
            #: be a person, named, not the parser's default (B1 v2 recovery
            #: critic, 2026-09-13). The exact missing input, per rule 1.
            return f"{base} --actor <who re-records it> apply-skip {argument}"
        return f"{base} {verb} {argument}"
    return render


def _authorized_skips(events: list[dict], raw_step_status: dict, activation_uid: str,
                      *, steps=None) -> dict:
    """Steps a person excused through the ordered, NAMED skip chain, with provenance.

    Returns `{step_uid: {"authorized_by", "authorization_span_id"}}` for each
    of `steps` (default: the four instrument nodes) whose raw status is
    `skipped` AND whose chain the obligation resolver accepts (`kind="step"`:
    an ordered request → authorization → skip chain in this activation's
    trace) AND whose authorization names who decided. Anything else is not
    vouched for, and the callers say so.

    F1 step 5a, critic B's B1 (2026-09-12). Design r4.1 §4: every disclosure
    reads authorized-skip status first. THIS is the one predicate for that
    fact (Argus r4.1 correction 1: the valid skip chain with its provenance,
    never a bare label), and both disclosure surfaces read it: `_policy_view`
    hands it to `node_applicability` for the projection, and
    `render_completion_report` uses it for `excused_steps`. Before this the
    projection read nothing and said POLICY_PENDING with a command the writer
    refuses, and the report read derive_state's `skip_authorizations`, which
    accepts any authorization row with no ordering and no trace check — two
    readers of one fact, and on an edited journal they disagreed.

    Costs nothing on a run with no `skipped` step among `steps`: the replay
    index is built only when one exists.
    """
    from lib import release_verify as _rv  # noqa: PLC0415

    status = raw_step_status or {}
    candidates = list(steps) if steps is not None else list(_rv.INSTRUMENT_NODES.values())
    skipped = [str(uid) for uid in candidates if str(status.get(str(uid)) or "") == "skipped"]
    if not skipped:
        return {}
    replay = _obligations.build_activation_replay_index(
        events, get_step_declarations(events), activation_uid)
    out: dict = {}
    for uid in skipped:
        obligation = _obligations.resolve_obligation(
            kind="step", replay=replay, step_status=status, producer_step=uid)
        if obligation["disposition"] != _obligations.SATISFIED_BY_SKIP:
            continue
        #: The resolver decided; this only carries the provenance it decided on.
        #: A chain nobody is named on is not `authorized` there (the read-time
        #: predicate matches `require_ordered_skip_chain`, its own write-time
        #: gate), so no second check here — two guards where one decides would
        #: hide a mutation to either.
        chain = (replay.get("skip_chains") or {}).get(uid) or {}
        out[uid] = {"authorized_by": str((chain.get("authorization") or {})
                                         .get("authorized_by") or "").strip(),
                    "authorization_span_id": str(obligation.get("authorization_span_id") or "")}
    return out


def _policy_view(pipeline_run_frontmatter: dict, events: list[dict],
                 raw_step_status: dict, activation_uid: str) -> PolicyView:
    """Read the run's bound policy and, when it VERIFIES, each instrument's answer.

    Pure over its inputs, and it never raises: write_run_state_json runs this
    after every mutating action, so a refusal here would break every write. A
    verified binding that still cannot be read as a selection is a contradiction
    between two readers of one mapping, and it is reported as DRIFTED. An
    ambiguous candidate stream means no bytes the evidence can be attributed to,
    the same answer render_completion_report gives, so every instrument is read
    from no rows. Authorized human excusals are read from the resolver
    (`_authorized_skips`), so a node a person excused before a rebuild reads
    STALE with the command that re-records the excusal for the new bytes, and
    is never handed a command the writer refuses.
    """
    from lib import release_applicability as _ra  # noqa: PLC0415

    fm = pipeline_run_frontmatter or {}
    run_uid = str(fm.get("uid") or "")
    recovery = _policy_drift_recovery(fm)
    # F1 step 5a correction 1 (Argus, t75-execution-direction.md; skeptic 147):
    # the release/dev decision is made against the pipeline the ACTIVATION
    # declares (the lock wrote it; bootstrap gates on it), with the journal's
    # own run_created row as the fallback — never against the run entry's
    # mutable `pipeline` field alone, which an edit could flip to "dev" and so
    # switch a bound release back to ordinary, unprotected execution. One index
    # read; a missing entry hands the reader no witness rather than a wrong one.
    try:
        _activation_fm = (read_vault_entry(str(activation_uid or "")) or {}).get("frontmatter") or {}
    except Exception:  # noqa: BLE001 -- this reader never raises
        _activation_fm = {}
    declared = _ra.declared_pipeline_uid(_activation_fm, events)
    context = _ra.bound_policy(
        events, fm, activation_uid=str(activation_uid or ""), run_uid=run_uid,
        release_root_uid=RELEASE_PIPELINE_ROOT_UID, recovery=recovery,
        declared_pipeline_uid=declared or None)
    if not context.verified:
        return PolicyView(context, raw_step_status=raw_step_status)

    from lib import release_capsule_contract as _rcc  # noqa: PLC0415
    from lib import release_package as _pkg  # noqa: PLC0415
    from lib import release_verify as _rv  # noqa: PLC0415

    try:
        selection = _rv.selection_from_verified_binding(
            fm.get(_rcc.RUN_POLICY_BINDING_KEY))
    except _rv.VerifyRefusal as exc:
        return PolicyView(
            _ra.PolicyContext(
                _ra.CONTEXT_DRIFTED,
                f"the verified policy binding cannot be read as a selection: {exc}",
                None, recovery),
            raw_step_status=raw_step_status)
    if selection.historical:
        # A plan with no claims is the fixed historical set, and the lock binds
        # it too (release_claims: null, with a policy_binding and its digest),
        # so every release run locked today reads VERIFIED. The design meant
        # those runs to keep today's eligibility exactly (r4.1 §13.6, where
        # they were assumed ABSENT). With nothing excluded the overlay can never
        # act, so the per-node answer is withheld and eligibility stays the
        # inline rule. Measured: the digest clause otherwise read a verified
        # full-validation as STALE in test_release_plan_lock_end_to_end, a new
        # requirement on a run whose policy excludes nothing. Talos T73's
        # engineering call; the question of extending STALE protection to
        # historical runs is Argus's and is in the step 5a receipt.
        return PolicyView(context, None, selection, raw_step_status)
    try:
        candidate = str((_pkg.active_candidate(events, run_uid) or {})
                        .get("candidate_sha256") or "")
    except _pkg.PackageRefusal:
        candidate = ""
    applicability = _rv.node_applicability(
        selection, events, release_run_uid=run_uid,
        candidate_sha256=candidate or None, raw_step_status=raw_step_status,
        authorized_skips=_authorized_skips(events, raw_step_status, activation_uid))
    return PolicyView(context, applicability, selection, raw_step_status)


def _apply_policy_overlay(state: dict, view: PolicyView,
                          step_declarations: dict[str, dict],
                          events: list[dict], activation_uid: str) -> dict:
    """Derive `not_applicable` (design r4.1 §2). Pure: a new state, or the same one.

    A node gets it only when ALL of these hold: its raw status is `declared`; the
    VERIFIED binding excludes it; its exclusion is materialized for the active
    candidate (POLICY_SATISFIED); and every dependency is satisfied under the rule
    eligibility itself uses. That rule is evaluated to a fixpoint, so a chain of
    excluded nodes settles in order and never ahead of an unrun producer.
    """
    if view.applicability is None:
        return state
    from lib import release_legs as _legs  # noqa: PLC0415
    from lib import release_verify as _rv  # noqa: PLC0415

    excluded = set(_rv.omitted_instrument_nodes(view.selection))
    pending = [node for node, answer in view.applicability.items()
               if node in excluded and node in step_declarations
               and answer.state == _rv.NODE_POLICY_SATISFIED
               and state["step_status"].get(node) == "declared"]
    # F1 step 5b (design r4.1 §5): the leg nodes, when the VERIFIED binding
    # requires no leg. No materialization row exists for a leg — the binding
    # itself is the proof (Argus Q2: "legitimate evidence that these legs are
    # not required; no fabricated leg artifact") — so the only conditions are
    # the binding's answer, a declared node, and satisfied upstream, settled in
    # the same fixpoint as the instruments so the join never opens ahead of an
    # unrun producer.
    required_legs, _ = _legs.leg_answer(view.context)
    pending += [node for node in _legs.waived_leg_nodes(required_legs)
                if node in step_declarations and node not in pending
                and state["step_status"].get(node) == "declared"]
    if not pending:
        return state
    overlaid = dict(state)
    overlaid["step_status"] = dict(state["step_status"])
    replay = _obligations.build_activation_replay_index(
        events, step_declarations, activation_uid)
    moved = True
    while moved:
        moved = False
        for node in pending:
            if overlaid["step_status"].get(node) != "declared":
                continue
            deps = step_declarations[node].get("depends_on_steps") or []
            if all(_dependency_satisfied(dep, node, overlaid, step_declarations,
                                         replay, view.applicability)
                   for dep in deps):
                overlaid["step_status"][node] = _obligations.NOT_APPLICABLE_STATUS
                moved = True
    return overlaid


def _overlay_policy(pipeline_run_frontmatter: dict, events: list[dict],
                    state: dict, activation_uid: str) -> dict:
    """Apply the policy overlay to a raw state and attach the view it came from.

    THE wrapper every decision-making derivation goes through: load_run,
    write_run_state_json and terminal-verify's re-derivations (design r4.1 §3).
    `test_every_derivation_reaches_decisions_through_the_policy_wrapper` holds the
    line. The view rides on the state as `policy_view`, so an action that loaded
    the run can refuse on drift and hand eligibility the same applicability
    without deriving twice. write_run_state_json picks its keys, so the view is
    never serialized.
    """
    view = _policy_view(pipeline_run_frontmatter, events,
                        state.get("step_status") or {}, activation_uid)
    overlaid = _apply_policy_overlay(state, view, get_step_declarations(events),
                                     events, activation_uid)
    overlaid["policy_view"] = view
    return overlaid


def _derive_policy_state(pipeline_run_frontmatter: dict, events: list[dict],
                         activation_uid: str) -> dict:
    """derive_state, then the policy overlay: the state a decision reads."""
    return _overlay_policy(pipeline_run_frontmatter, events, derive_state(events),
                           activation_uid)


def _policy_applicability(state: dict):
    """The VERIFIED applicability riding on a loaded state, or None."""
    return getattr(state.get("policy_view"), "applicability", None)


def _refuse_if_policy_drifted(state: dict, action: str) -> None:
    """DRIFTED refuses forward actions (design r4.1 §2, Q7), and names its way out.

    Bound evidence that no longer matches cannot authorize progress. UNVERIFIABLE
    never refuses here: that run never bound, nothing advanced under policy, and
    ordinary behaviour is the right behaviour.
    """
    from lib import release_applicability as _ra  # noqa: PLC0415

    context = getattr(state.get("policy_view"), "context", None)
    if context is not None and context.status == _ra.CONTEXT_DRIFTED:
        raise ContractError(
            f"{action} refused: this release run's bound claim policy has drifted — "
            f"{context.reason}.\n{context.recovery or ''}".rstrip())


def _policy_binding_event(pipeline_run_frontmatter: dict, *, activation_uid: str,
                          run_uid: str, actor: str,
                          parent_span_id: "str | None") -> "dict | None":
    """Bootstrap's policy-binding row: `policy_context_bound`, `..._unbound`, or None.

    THE constructor (design r4.1 §1 and §8). Bootstrap appends what this returns,
    and the AC2 fixture builds its journal through this same function, so a
    fixture row and a production row cannot come apart. None for a dev run and
    for a release run with no F1 fields: nothing is written for either.
    """
    fm = pipeline_run_frontmatter or {}
    if str(fm.get("pipeline") or "") != RELEASE_PIPELINE_ROOT_UID:
        return None
    from lib import release_applicability as _ra  # noqa: PLC0415

    if not _ra.carries_policy_fields(fm):
        return None
    plan_uid = str(fm.get("release_plan_uid") or "").strip()
    plan = read_vault_entry(plan_uid) if plan_uid else None
    payload, unbound_reason = _ra.binding_payload(
        fm, (plan or {}).get("frontmatter") if plan else None,
        activation_uid=activation_uid, run_uid=run_uid,
        release_root_uid=RELEASE_PIPELINE_ROOT_UID)
    return make_event(
        _ra.POLICY_CONTEXT_BOUND_EVENT if payload else _ra.POLICY_CONTEXT_UNBOUND_EVENT,
        actor, trace_id=activation_uid, parent_span_id=parent_span_id,
        data=payload if payload else {"reason": unbound_reason})


def write_run_state_json(run_folder: Path, pipeline_run_entry: dict, state: dict, activation_uid: str) -> None:
    """Overwrite run.state.json with current derived state (§6).

    Carries forward (or mints, on the first/bootstrap write) the per-run `run_nonce` secret
    used by release_authorization.py's S9 fingerprint binding — see _get_or_create_run_nonce.

    F1 step 5 (design r4.1 §3, point 2): the projection is the policy-overlaid
    state. Every caller passes derive_state's raw answer, so applying the overlay
    here reaches all of them. It also carries the two optional keys the walker and
    every external reader use, `policy_context` and `policy_nodes`; a run with no
    bound policy gets neither key, and exactly the projection it had before.
    """
    from lib import release_applicability as _ra  # noqa: PLC0415

    fm = pipeline_run_entry
    events = read_events(run_folder)
    state = _overlay_policy(fm, events, state, activation_uid)
    view = state["policy_view"]
    obj = {
        "schema_version": SCHEMA_VERSION,
        "pipeline_run_uid": fm.get("uid"),
        "run_nonce": _get_or_create_run_nonce(run_folder),
        "activation_uid": activation_uid,
        "substrate_authored_by": fm.get("substrate_authored_by"),
        "pipeline_uid": fm.get("pipeline"),
        "pipeline_version": fm.get("pipeline_version"),
        "current_step": state.get("current_step"),
        "step_status": state.get("step_status", {}),
        "skip_authorizations": state.get("skip_authorizations", {}),
        "pause_resumed_pending": sorted(state.get("pause_resumed_pending", set())),
        "eligible_steps": compute_eligible_steps(
            state,
            get_step_declarations(events),
            events=events,
            activation_uid=activation_uid,
            applicability=view.applicability,
        ),
        "last_event_ts": state.get("last_event_ts"),
        "last_segment_path": str(current_jsonl_path(run_folder).relative_to(VAULT_ROOT)),
        "run_status": state.get("run_status"),
        "supersession_reason": fm.get("supersession_reason"),
        "supersedes_activation": fm.get("supersedes_activation"),
    }
    for key in ("step_evidence", "release_close", "release_close_diagnostic"):
        if key in state:
            obj[key] = state[key]
    obj.update(_ra.policy_projection(view.context, view.applicability,
                                     _render_policy_action(activation_uid)))
    (run_folder / "run.state.json").write_text(json.dumps(obj, indent=2) + "\n")


# ---------------------- eligibility ----------------------

def get_step_declarations(events: list[dict]) -> dict[str, dict]:
    """Return map step_uid -> step_declared event data.

    Prefers the latest step_criteria_amended event over step_declared for any
    step that has been amended (gap-3 fix per Vela V56 00000660 2026-06-01).
    This allows re-authored step criteria to reach an in-flight run without
    re-bootstrapping the whole pipeline-run.
    """
    decls = {}
    for ev in events:
        et = ev.get("event")
        data = ev.get("data") or {}
        if et == "step_declared":
            sid = data.get("step_id")
            if sid:
                decls[sid] = data
        elif et == "step_criteria_amended":
            # Override: latest amendment wins; merge criteria into existing decl
            sid = data.get("step_id")
            if sid and sid in decls:
                amended = dict(decls[sid])
                amended["exit_criteria"] = data.get("exit_criteria", amended.get("exit_criteria", []))
                if "verification_command" in data:
                    if data["verification_command"]:
                        amended["verification_command"] = data["verification_command"]
                    else:
                        # 3d8d4351 AC6: explicit empty is a CLEAR — the key
                        # leaves the declaration, it does not linger as a
                        # command that runs nothing and satisfies everything.
                        amended.pop("verification_command", None)
                decls[sid] = amended
    return decls


#: The instrument answers that mean "this upstream ran on the bytes this release
#: ships, or the bound policy excluded it for those bytes" (design r4.1 §2).
_POLICY_SATISFYING_NODE_STATES = frozenset({"EXECUTED", "POLICY_SATISFIED"})


def _dependency_satisfied(dep_uid, consumer_step: str, state: dict,
                          step_declarations: dict[str, dict], replay,
                          applicability=None) -> bool:
    """Is one dependency edge satisfied? THE rule, for eligibility and the overlay alike.

    Factored out of compute_eligible_steps (F1 step 5, design r4.1 §2) so the
    policy overlay that derives `not_applicable` and the eligibility that starts
    steps can never disagree about upstream.

    With `applicability=None`, which is every dev run, every pre-F1 run and every
    release run whose policy is not VERIFIED, this is the inline rule it replaced,
    exactly (§13.6).

    With a VERIFIED run's applicability, an upstream INSTRUMENT node must also
    have run on the active candidate's bytes (EXECUTED) or be policy-satisfied for
    them, so a `verified` earned on retired bytes (STALE) no longer satisfies.
    Round 3: that digest clause has to live here, or eligibility accepts what the
    overlay rejects. An authorized human skip still satisfies, through the
    resolver's ordered skip chain with its authorization provenance, never
    through a bare EXCUSED label (Argus r4.1 correction 1).
    """
    # v1.63 P0 (Argus A93 2026-06-02): a locked run-contract may carry a UID ref
    # as a YAML int (e.g. 8654900a's dep [37996741]); the string-keyed step_status
    # + declarations won't resolve it. Coerce here so eligibility is robust to int
    # refs in any frozen contract. Part of the int-vs-string UID class (d3a58cdf).
    dep_uid = str(dep_uid)
    dep_status = state["step_status"].get(dep_uid)
    dep_decl = step_declarations.get(dep_uid, {})
    answer = (applicability or {}).get(dep_uid)
    on_active_bytes = answer is None or answer.state in _POLICY_SATISFYING_NODE_STATES
    # vc:false + completed remains a terminal satisfaction for eligibility
    # (auto-receipt race); not a skip outcome.
    if dep_status == "completed" and not dep_decl.get("verification_class"):
        return on_active_bytes
    if replay is not None:
        obl = _obligations.resolve_obligation(
            kind="dependency",
            replay=replay,
            step_status=state["step_status"],
            consumer_step=consumer_step,
            producer_step=dep_uid,
        )
        disposition = obl["disposition"]
        if disposition == _obligations.SATISFIED_BY_SKIP:
            return True
        if disposition == _obligations.SATISFIED_BY_POLICY:
            # Only the overlay produces not_applicable, and only for a VERIFIED run.
            return applicability is not None
        if disposition == _obligations.SATISFIED:
            return on_active_bytes
        return False
    # Fallback when no event stream is available (legacy callers).
    if dep_status == "verified":
        return on_active_bytes
    if dep_status == "skipped" and dep_uid in state["skip_authorizations"]:
        return True
    return False


def compute_eligible_steps(state: dict, step_declarations: dict[str, dict],
                           events: list[dict] | None = None,
                           activation_uid: str | None = None,
                           applicability=None) -> list[str]:
    """Compute set of step UIDs eligible to start (§7 spec).

    Dependency readiness goes through the single obligation resolver
    (d9ca03fd / d7db77d8) when a replay index can be built; the prior
    inline skip rule remains as the no-events fallback. Both live in
    `_dependency_satisfied`, which the F1 step 5 policy overlay shares.

    `applicability` is a VERIFIED release run's per-instrument answer and None
    everywhere else; None leaves this exactly the rule it was (design r4.1 §13.6).
    """
    if state.get("run_status") != "active":
        return []
    replay = None
    if events is not None and activation_uid:
        replay = _obligations.build_activation_replay_index(
            events, step_declarations, activation_uid
        )
    eligible = []
    for step_id, decl in step_declarations.items():
        status = state["step_status"].get(step_id, "declared")
        if status not in ("declared",):
            continue
        deps = decl.get("depends_on_steps") or []
        if all(_dependency_satisfied(dep_uid, step_id, state, step_declarations,
                                     replay, applicability)
               for dep_uid in deps):
            eligible.append(step_id)
    return eligible


# ---------------------- parent_span_id resolution (§6) ----------------------

def find_event_span(events: list[dict], event_type: str, step: str | None = None) -> str | None:
    """Return span_id of most recent matching event."""
    for ev in reversed(events):
        if ev.get("event") != event_type:
            continue
        if step is not None and ev.get("step") != step:
            continue
        return ev.get("span_id")
    return None


# ---------------------- DSL parser (§10) ----------------------

def parse_exit_criterion(criterion_str: str) -> tuple[str, dict]:
    """Tokenize-then-dispatch parser per §10 v0.2 absorption."""
    s = criterion_str.strip()
    if s.startswith("file:"):
        if not s.endswith(".exists"):
            raise DSLParseError(f"file: criterion must end in .exists: {criterion_str!r}")
        path = s[5:-len(".exists")]
        return ("file_exists", {"path": path})
    if "." not in s:
        raise DSLParseError(f"missing '.' in criterion: {criterion_str!r}")
    uid_ref, rest = s.split(".", 1)
    for op in [" contains ", " matches ", " == "]:
        idx = rest.find(op)
        if idx >= 0:
            field = rest[:idx]
            value = rest[idx + len(op):]
            op_name = op.strip()
            if op_name == "==":
                return ("field_equals", {"uid_ref": uid_ref, "field": field, "value": value})
            if op_name == "contains":
                return ("field_contains", {"uid_ref": uid_ref, "field": field, "value": value})
            if op_name == "matches" and field == "body":
                return ("body_matches", {"uid_ref": uid_ref, "pattern": value})
            raise DSLParseError(f"unrecognized operator in criterion: {criterion_str!r}")
    if rest == "exists":
        return ("uid_exists", {"uid_ref": uid_ref})
    # populated op: uid_ref.field populated — passes if field is present and non-empty
    # (non-empty string, non-None, non-empty list). Argus A91 2026-06-01, pipeline.capsule v3.2.
    if rest.endswith(" populated") or rest == "populated":
        field = rest[: -len(" populated")].strip() if rest != "populated" else ""
        if not field:
            raise DSLParseError(f"populated op requires a field name: {criterion_str!r}")
        return ("field_populated", {"uid_ref": uid_ref, "field": field})
    raise DSLParseError(f"unrecognized criterion shape: {criterion_str!r}")


# ---------------------- substrate snapshot (§10) ----------------------

def build_snapshot(criteria: list[str], context_uids: dict) -> dict:
    """Read every UID referenced by any criterion exactly once; cache result."""
    snapshot: dict[str, dict | None] = {}
    for c in criteria:
        try:
            kind, args = parse_exit_criterion(c)
        except DSLParseError:
            continue
        target = None
        if kind in ("uid_exists", "field_equals", "field_contains", "body_matches", "field_populated"):
            ref = args["uid_ref"]
            # Resolve uid_ref via context
            target = resolve_uid_ref(ref, context_uids)
        elif kind == "file_exists":
            continue
        if target and target not in snapshot:
            snapshot[target] = read_vault_entry(target)
    return snapshot


def resolve_uid_ref(ref: str, context: dict) -> str | None:
    """Resolve a DSL uid-ref via context handles per §10."""
    if re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", ref):  # accepts-both
        return ref
    return context.get(ref)


# ---------------------- branch-applicability fix (event 00005650, Talos 2026-07-05) ----------------------
#
# B3-ext close-ceremony defect: step 9d4f7e21 ("update-subsystem-canonical-docs") declares
# exit_criteria `dev_spec.triggered_doc_spec_uids == []` — a literal "no doc-leg was
# triggered" assertion. That's correct for cycles with NO doc leg, but v1.77's dev-spec
# (ba454e56) legitimately triggered a doc leg (triggered_doc_spec_uids: [06552e01]) that
# ran to completion (06552e01 status:archived; its doc-activation 8dafc72e retired). The
# recompute (action_complete_workflow's B3-ext loop, and verify-step) evaluated the
# literal `== []` check against that substrate and failed a cycle that had, in fact,
# satisfied the step's real intent (the cycle's doc-artifact obligation is discharged).
#
# Diagnosis: this is a recompute branch-applicability gap, not a criterion-authoring
# error. `triggered_doc_spec_uids == []` / `triggered_test_spec_uids == []` are really
# shorthand for "this cycle has no outstanding doc/test-leg obligation" — which is true
# either when no leg was ever triggered (list empty) OR when a triggered leg ran to a
# terminal (done/archived) state. The DSL had no way to express the second branch, so
# every consumer of this shape (today: only 9d4f7e21, but the field names are generic
# and reused by future steps) was blindly failing the moment a cycle legitimately used
# the three-pipeline coupling trigger.
#
# Fix scope (Talos's call, not just a 9d4f7e21 special-case): generalize inside
# evaluate_criterion for BOTH triggered_doc_spec_uids and triggered_test_spec_uids —
# any current or future `== []` criterion against these two fields becomes branch-aware.
# This closes the class engine-wide without inventing a new DSL operator or touching the
# step's authored criterion text. A FULLER fix — every recompute-class criterion
# declaring its own branch-applicability as first-class schema, so authors don't rely on
# the engine special-casing specific field names — is a bigger DSL/capsule-grammar
# decision than this ticket's scope; flagged to Argus as a systemic-fix question
# alongside this patch (see Talos's reply on event 00005650).
_TRIGGERED_LEG_FIELDS = frozenset({"triggered_doc_spec_uids", "triggered_test_spec_uids"})
_LEG_TERMINAL_STATUSES = frozenset({"done", "archived"})


def _evaluate_triggered_leg_criterion(criterion: str, field: str, actual, target: str) -> dict:
    """Branch-aware evaluation of `<ref>.<triggered_*_spec_uids> == []`.

    NO-LEG branch (actual empty): passes as before — nothing was triggered, nothing owed.
    LEG-TRIGGERED branch (actual non-empty): passes iff every triggered spec UID resolves
    to a vault entry whose status is terminal (done/archived) — i.e. the leg ran to a real
    completion, not merely "still open" or "triggered and abandoned".
    """
    if not actual:
        return {"criterion": criterion, "verdict": "pass",
                "rationale": f"{field}=[] (no leg triggered — no-leg branch satisfied)",
                "substrate_state_at_check": f"{target}.{field}"}
    pending = []
    for spec_uid in actual:
        spec_entry = read_vault_entry(str(spec_uid))
        spec_status = spec_entry["frontmatter"].get("status") if spec_entry else None
        if spec_status not in _LEG_TERMINAL_STATUSES:
            pending.append({"uid": spec_uid, "status": spec_status})
    if pending:
        return {"criterion": criterion, "verdict": "fail",
                "rationale": f"{field}={list(actual)!r} — leg triggered but not cleanly complete: {pending} "
                             f"(needs status in {sorted(_LEG_TERMINAL_STATUSES)})",
                "substrate_state_at_check": f"{target}.{field}"}
    return {"criterion": criterion, "verdict": "pass",
            "rationale": f"{field}={list(actual)!r} — leg(s) triggered and all resolved to a terminal "
                         f"status ({sorted(_LEG_TERMINAL_STATUSES)}); leg-completed branch satisfied",
            "substrate_state_at_check": f"{target}.{field}"}


def evaluate_criterion(
    criterion: str,
    context_uids: dict,
    snapshot: dict,
    run_events: list[dict] | None = None,  # for human_signoff + aggregate dispatch
    *,
    owning_step: str | None = None,
    criterion_index: int | None = None,
    declarations: dict | None = None,
) -> dict:
    """Returns {criterion, verdict, rationale, substrate_state_at_check}.

    4-way dispatch per criterion shape (Argus A91 6ec09070 2026-06-01):
      1. DSL  — uid_ref.exists / .field==V / .contains V / .body matches P / file:X.exists
      2. human: <event_id_or_step> — passes if a human_signoff event with verdict:accepted exists
      3. aggregate: <key>==<value> — passes if test_aggregate event carries that key=value
      4. (future) command: dispatched via verification_command on the step schema
    """
    # Dispatch 2: human: prefix — check for human_signoff event
    # v1.66 S1 verifier-independence fixes (Argus A102 ed04d931 §1):
    #   (i)  Step-scoped: signoff data.step must match subject (this step's UID)
    #   (ii) Independent: signed_by must differ from the step executor
    #        (no owner self-sign; the self-attestation route Metis 9a8c9adc closed)
    if criterion.strip().startswith("human:"):
        if run_events is None:
            return {"criterion": criterion, "verdict": "error",
                    "rationale": "human: criterion requires run_events context", "substrate_state_at_check": None}
        #: F1 step 14b (ruling f015f679b22e §2): a criterion's OWNING step and the
        #: subject a human expression happens to name are distinct facts. A
        #: caller that knows the owning step and the criterion's position passes
        #: them, and coverage is then decided by `signoff_targets.covers` — the
        #: id `<step>#<index>`, the preserved snapshot's digest, a new-format
        #: answer never read as a legacy scope. A caller that passes nothing
        #: keeps the pre-14b reading (the subject is the text after `human:`).
        legacy_subject = criterion.strip()[len("human:"):].strip()
        subject = owning_step or legacy_subject
        target_id = None
        preserved = declarations
        if owning_step is not None and criterion_index is not None:
            target_id = _signoff.criterion_id(owning_step, int(criterion_index))
            if preserved is None:
                preserved = _signoff.declarations_from_rows(run_events)
        # Find executor of this step (actor who fired step_completed for subject)
        step_executor = None
        for ev in run_events:
            if ev.get("event") == "step_completed" and ev.get("step") == subject:
                step_executor = ev.get("actor")
                break
        # Resolve executor to canonical principal UID for two-label spoof detection
        executor_principal_uid = _resolve_principal_uid(step_executor, VAULT_ROOT) if step_executor else None
        for ev in run_events:
            if ev.get("event") == "human_signoff":
                data = ev.get("data") or {}
                v = data.get("verdict", "")
                if v not in ("accepted", "pass", "approved"):
                    continue
                if target_id is not None:
                    covered, _why = _signoff.covers(
                        ev, target_id, preserved, context=_signoff_context(run_events))
                    if not covered:
                        continue  # not this criterion: another step, a changed snapshot, or malformed
                else:
                    # (i) Step-scope: signoff must be for THIS step (B: scope-less rejected)
                    ev_step = data.get("step") or ev.get("step")
                    if not ev_step:
                        continue  # scope-less signoff rejected (v1.66 S1 fix B)
                    if ev_step != subject:
                        continue  # signoff scoped to a different step
                # (ii) Independence: signer must be a REGISTERED principal (not None)
                # AND must differ from the executor — both enforced at this chokepoint
                # (v1.66 S1 consolidated fix; Argus A102 ed04d931 §1)
                # Trust ONLY ev.actor (engine-stamped author field); never data.signer_principal_uid
                # (agent-writable — forged stamp exploit, Vela V60 5th skeptic, 2026-06-07)
                signed_by = ev.get("actor") or ""
                signer_principal_uid = _resolve_principal_uid(signed_by, VAULT_ROOT)
                if signer_principal_uid is None:
                    continue  # unregistered signer — rejected (closes unregistered-label bypass)
                if executor_principal_uid and signer_principal_uid == executor_principal_uid:
                    continue  # same identity as executor — two-label spoof rejected
                return {"criterion": criterion, "verdict": "pass",
                        "rationale": f"human_signoff found: verdict={v!r} signed_by={signed_by!r} principal={signer_principal_uid!r} (independent of executor {step_executor!r}/{executor_principal_uid!r})",
                        "substrate_state_at_check": "run.jsonl:human_signoff"}
        return {"criterion": criterion, "verdict": "fail",
                "rationale": f"no accepted independent scoped human_signoff for step {subject!r} (must be step-scoped, signed by non-executor registered principal)",
                "substrate_state_at_check": None}

    # Dispatch 3: aggregate: prefix — check test_aggregate event
    if criterion.strip().startswith("aggregate:"):
        if run_events is None:
            return {"criterion": criterion, "verdict": "error",
                    "rationale": "aggregate: criterion requires run_events context", "substrate_state_at_check": None}
        expr = criterion.strip()[len("aggregate:"):].strip()
        # Shape: aggregate: <key> == <value>  OR  aggregate: <key> <= <value>
        import re as _re
        m = _re.match(r"^(.+?)\s*(==|<=|>=|<|>)\s*(.+)$", expr)
        for ev in run_events:
            if ev.get("event") == "test_aggregate":
                data = ev.get("data") or {}
                if m:
                    key, op, expected = m.group(1).strip(), m.group(2), m.group(3).strip()
                    actual = data.get(key)
                    try:
                        ok = eval(f"{repr(actual)} {op} {repr(type(actual)(expected))}")  # type-coerced compare
                    except Exception:
                        ok = str(actual) == expected
                    return {"criterion": criterion, "verdict": "pass" if ok else "fail",
                            "rationale": f"test_aggregate {key}={actual!r} {op} {expected!r} → {'pass' if ok else 'fail'}",
                            "substrate_state_at_check": "run.jsonl:test_aggregate"}
        return {"criterion": criterion, "verdict": "fail",
                "rationale": "no test_aggregate event found in run events",
                "substrate_state_at_check": None}

    # Dispatch 5: graph: work-chain/1 <phase> — §352 (AC11), one grammar, one evaluator.
    #
    # Placed BEFORE the DSL so a graph criterion can never be swallowed as prose.
    # `parse_graph_criterion` returns None only when the criterion is not ours;
    # anything else — including an unknown version or phase — is ours and is
    # answered here with a specific diagnostic, which is §352's explicit
    # requirement ("never passed as prose or swallowed by the ordinary DSL").
    _graph = _wg.parse_graph_criterion(criterion)
    if _graph is not None:
        _subject_uid = context_uids.get("dev_spec")
        _entry = snapshot.get(_subject_uid) if _subject_uid else None
        _subject_fm = (_entry or {}).get("frontmatter")
        # The close phase is a POSTCONDITION (§370): it reads the run's own journal
        # for a canonical close receipt rather than asserting anything about it.
        _close_present = None
        if run_events is not None:
            _close_present = any(
                (e.get("data") or {}).get("receipt_kind") == close_receipt.CANONICAL_RECEIPT_KIND
                or e.get("event") == close_receipt.CLOSE_EVENT
                for e in run_events)
        _res = _wg.evaluate_graph_criterion(
            criterion, subject=_subject_fm, source_revision=_subject_uid,
            close_receipt_present=_close_present)
        # `substrate_state_at_check` stays a STRING here, as every other dispatch
        # returns: the structured view goes in `facts`, which is the shape §352
        # asks for and which no existing consumer reads positionally.
        return {"criterion": criterion,
                "verdict": _res["verdict"],
                "rationale": _res["rationale"],
                "substrate_state_at_check": _subject_uid,
                "facts": _res.get("facts") or {},
                "deficiencies": _res.get("deficiencies") or [],
                "repair_choices": _res.get("repair_choices") or []}

    # Dispatch 1: DSL (original path)
    try:
        kind, args = parse_exit_criterion(criterion)
    except DSLParseError as e:
        return {"criterion": criterion, "verdict": "error",
                "rationale": f"DSL parse failure: {e}", "substrate_state_at_check": None}
    if kind == "file_exists":
        path = args["path"]
        # §10 DSL rider (Talos 2026-07-04, 4f87d056): {handle} substitution for file:
        # criterion paths — the SAME token syntax action_step_complete/action_verify_step
        # already use for verification_command (see build_run_context_uids call sites),
        # applied to the second call site that lacked it. Needed for per-run-instantiated
        # artifact paths (e.g. a per-activation plan substrate file) that a shared step
        # TEMPLATE cannot hardcode a literal UID into. Unresolved tokens are left as-is
        # (so an author typo surfaces as a "missing" file, not a silent wildcard).
        if "{" in path:
            for _h, _v in context_uids.items():
                if _v:
                    path = path.replace("{" + _h + "}", str(_v))
        abs_path = (VAULT_ROOT / path) if not path.startswith("/") else Path(path)
        ok = abs_path.is_file()
        return {"criterion": criterion, "verdict": "pass" if ok else "fail",
                "rationale": f"file {abs_path} {'exists' if ok else 'missing'}",
                "substrate_state_at_check": str(abs_path)}
    ref = args["uid_ref"]
    target = resolve_uid_ref(ref, context_uids)
    if target is None:
        return {"criterion": criterion, "verdict": "error",
                "rationale": f"uid_ref {ref!r} failed to resolve via run context",
                "substrate_state_at_check": None}
    entry = snapshot.get(target)
    if entry is None:
        return {"criterion": criterion, "verdict": "fail",
                "rationale": f"vault entry {target} not present on disk",
                "substrate_state_at_check": target}
    if kind == "uid_exists":
        return {"criterion": criterion, "verdict": "pass",
                "rationale": f"vault entry {target} exists",
                "substrate_state_at_check": target}
    fm = entry["frontmatter"]
    if kind == "field_equals":
        actual = fm.get(args["field"])
        if args["field"] in _TRIGGERED_LEG_FIELDS and args["value"] == "[]":
            return _evaluate_triggered_leg_criterion(criterion, args["field"], actual, target)
        ok = str(actual) == args["value"] or actual == args["value"]
        return {"criterion": criterion, "verdict": "pass" if ok else "fail",
                "rationale": f"{args['field']}={actual!r} (expected {args['value']!r})",
                "substrate_state_at_check": f"{target}.{args['field']}"}
    if kind == "field_contains":
        actual = fm.get(args["field"])
        if not isinstance(actual, list):
            return {"criterion": criterion, "verdict": "fail",
                    "rationale": f"{args['field']} is not a list (got {type(actual).__name__})",
                    "substrate_state_at_check": f"{target}.{args['field']}"}
        ok = args["value"] in actual or any(str(x) == args["value"] for x in actual)
        return {"criterion": criterion, "verdict": "pass" if ok else "fail",
                "rationale": f"{args['field']} {'contains' if ok else 'does not contain'} {args['value']!r}",
                "substrate_state_at_check": f"{target}.{args['field']}"}
    if kind == "field_populated":
        actual = fm.get(args["field"])
        ok = actual is not None and actual != "" and actual != [] and actual != {}
        return {"criterion": criterion, "verdict": "pass" if ok else "fail",
                "rationale": f"{args['field']}={actual!r} ({'non-empty' if ok else 'absent or empty'})",
                "substrate_state_at_check": f"{target}.{args['field']}"}
    if kind == "body_matches":
        body = entry.get("body") or ""
        pattern = args["pattern"]
        # Try substring first; fall back to regex
        ok = pattern in body
        if not ok:
            try:
                ok = bool(re.search(pattern, body))
            except re.error:
                ok = False
        return {"criterion": criterion, "verdict": "pass" if ok else "fail",
                "rationale": f"body {'matches' if ok else 'does not match'} {pattern!r}",
                "substrate_state_at_check": f"{target}.body"}
    return {"criterion": criterion, "verdict": "error",
            "rationale": f"unknown criterion shape: {kind!r}",
            "substrate_state_at_check": None}


def _evaluate_criteria_with_obligations(
    criteria: list[str],
    ctx: dict,
    snapshot: dict,
    events: list[dict],
    state: dict,
    decls: dict[str, dict],
    activation_uid: str,
    consumer_step: str,
) -> list[dict]:
    """Evaluate exit criteria through the single obligation resolver (d9ca03fd).

    Substrate evaluation still runs; when it fails or errors because a producer
    was authorized-skipped, the disposition becomes waived_by_skip /
    satisfied_by_skip rather than a hard error. Unauthorized skip remains error.
    """
    replay = _obligations.build_activation_replay_index(events, decls, activation_uid)
    results = []
    for index, criterion in enumerate(criteria):
        # F1 step 14b: the owning step and the criterion's position travel with
        # the evaluation, so a `human:` criterion is answered by id.
        raw = evaluate_criterion(criterion, ctx, snapshot, run_events=events,
                                 owning_step=consumer_step, criterion_index=index,
                                 declarations=decls)
        obl = _obligations.resolve_obligation(
            kind="criterion",
            replay=replay,
            step_status=state.get("step_status") or {},
            consumer_step=consumer_step,
            criterion=criterion,
            raw_verdict=raw.get("verdict"),
        )
        row = _obligations.criterion_result_from_obligation(obl)
        # Preserve substrate detail when the obligation did not override.
        if obl["disposition"] == _obligations.SATISFIED:
            row["rationale"] = raw.get("rationale") or row["rationale"]
            row["substrate_state_at_check"] = raw.get("substrate_state_at_check")
        elif obl["disposition"] == _obligations.UNSATISFIED and raw.get("rationale"):
            row["rationale"] = raw.get("rationale")
            row["substrate_state_at_check"] = raw.get("substrate_state_at_check")
        results.append(row)
    return results


# ---------------------- pipeline-run discovery ----------------------

def find_pipeline_run_for(activation_uid: str) -> dict | None:
    """Reverse-lookup pipeline-run entry via substrate_authored_by. Scans vault/files/.

    A superseded run yields to a live successor (Metis G109, 2026-08-21, supersession
    pilot): with restart-from-scratch both the wedged run and its fresh replacement
    resolve to the same activation, and glob order returned whichever sorted first —
    aiming terminal-verify/complete-workflow/close-out at the journal the reset had
    just retired. A superseded entry is returned only when no live one exists.
    """
    superseded_fallback = None
    for f in VAULT_FILES.glob("*.md"):
        #: The file is already in hand; its frontmatter carries the real uid.
        #: `f.stem` of a slug-named record is not a uid, so this walk used to
        #: skip every one of them silently (f015001cb087).
        entry = read_vault_entry_at(f)
        if entry is None:
            continue
        fm = entry["frontmatter"]
        if fm.get("type") == "pipeline-run" and fm.get("substrate_authored_by") == activation_uid:
            if fm.get("activation_superseded"):
                superseded_fallback = superseded_fallback or entry
                continue
            return entry
    return superseded_fallback


# Canonical pipeline-definition UIDs (§10 DSL rider, Talos 2026-07-04): doc-pipeline
# and test-pipeline are each a single shared template reused by every triggered
# activation, so their pipeline_uid is stable and safe to special-case below.
_TEST_PIPELINE_UID = "da3f50dc"
_DOC_PIPELINE_UID = "5a4337ff"


def build_run_context_uids(pipeline_run_entry: dict, activation_uid: str) -> dict:
    """Build context-uid map for DSL resolution (§10).

    Named handles available to exit_criteria DSL authors:
      activation          — the activation entry UID
      pipeline             — the pipeline definition UID
      activation_root      — the activation root project UID (first member of pipeline-run)
      dev_spec             — dev_spec_uid from activation frontmatter (dev-pipeline only)
      triggered_doc_spec   — first triggered doc-spec UID (from dev-spec frontmatter)
      triggered_test_spec  — first triggered test-spec UID (from dev-spec frontmatter)
      triggered_doc_activation  — first triggered doc-pipeline activation UID
      triggered_test_activation — first triggered test-pipeline activation UID

      test_spec            — (test-pipeline activations ONLY) this run's OWN test-spec UID
      doc_spec             — (doc-pipeline activations ONLY) this run's OWN doc-spec UID
      triggering_dev_spec  — (test/doc-pipeline activations ONLY) the dev-spec that triggered
                             this cascade — the "reverse" of dev_spec, read from the SAME
                             pipeline_uid/activation_root/dev-cycle chain described below.
      release_plan         — (release-opened legs ONLY) the parent locked release-plan UID
      release_pipeline_run — (release-opened legs ONLY) the parent release pipeline-run UID
      triggering_release_activation — (release-opened legs ONLY) the release activation UID
      run_folder           — the run entry's own run_folder (vault-root-relative path)
      candidate_path       — (release runs) the active candidate_built package path
    Plus any literal 8-hex UID resolves directly.

    §10 DSL rider fix (Talos 2026-07-04, 4f87d056/0fa72100): a doc/test-pipeline's OWN
    activation has no `dev_spec_uid` of its own (that field only exists on the triggering
    DEV activation) — so without this branch, a test-pipeline step's exit_criteria could
    never resolve a handle for "my own test-spec" at all; resolve_uid_ref would return
    None for every non-literal ref regardless of what the criterion author intended.
    Reverse-resolve via the SAME forward edge the dev-side branch above already walks:
    parse the triggering dev-cycle (activation) UID out of `cycle_context`
    ("triggered-by-dev-cycle:<uid>"), read ITS dev_spec_uid, then read that dev-spec's
    own triggered_test_spec_uids/triggered_doc_spec_uids (already pre-populated at
    trigger-step time — see action_trigger_step) — the first entry is this run's own
    spec. This is read-only reverse traversal of edges the engine already writes; it
    does not add a new field or a new criterion SHAPE, only a new context HANDLE.
    """
    fm = pipeline_run_entry["frontmatter"] if "frontmatter" in pipeline_run_entry else pipeline_run_entry
    ctx: dict = {"activation": activation_uid, "pipeline": fm.get("pipeline")}
    members = fm.get("members") or []
    if isinstance(members, list) and members:
        ctx["activation_root"] = members[0]

    # PATH handles, beside the UID handles (talos-t63, 2026-09-06; driver-ruled
    # post-lock inclusion on v1.95). The freeze step 7de2c49f has declared
    # `--run-dir {run_folder} --candidate {candidate_path}` since v1.89 and
    # this map never carried either, so the command reached subprocess with
    # the braces intact and every receipt read exit=4. v1.90, v1.93 and v1.94
    # each amended the step by hand to a shell script. Both values come from
    # data the engine already owns: the run entry's own `run_folder:` and the
    # live candidate_built row in that run's journal.
    #   run_folder      — vault-root-relative, exactly as the entry declares it
    #                     (verdict_cwd resolves to the vault root for these steps)
    #   candidate_path  — the active candidate's package path; absent when no
    #                     candidate is live, so the placeholder stays visible
    #                     and the receipt says so instead of guessing a file
    _rf = fm.get("run_folder")
    if _rf:
        ctx["run_folder"] = str(_rf)
        try:
            _rf_abs = Path(str(_rf))
            if not _rf_abs.is_absolute():
                _rf_abs = VAULT_ROOT / _rf_abs
            if _rf_abs.is_dir():
                from lib import release_package as _rp
                _rows = read_events(_rf_abs)
                _run_uid = str(fm.get("uid") or "")
                _cand = _rp.active_candidate(_rows, _run_uid) if _run_uid else None
                _cp = (_cand or {}).get("package_path") or (_cand or {}).get("candidate_path")
                if _cp:
                    ctx["candidate_path"] = str(_cp)
        except Exception as _exc:  # noqa: BLE001 — a handle we cannot resolve stays unresolved, visibly
            print(f"[WARN] candidate_path handle not resolved for run {fm.get('uid')}: "
                  f"{type(_exc).__name__}: {_exc}", file=sys.stderr)

    # Resolve activation entry for dev_spec_uid + triggered UIDs
    activation_entry = read_vault_entry(activation_uid)
    if activation_entry:
        afm = activation_entry["frontmatter"]
        pipeline_uid = str(fm.get("pipeline") or "")
        triggered_spec_uid = str(
            afm.get("triggered_spec_uid") or fm.get("triggered_spec_uid") or ""
        )
        triggered_pipeline_class = str(
            afm.get("triggered_pipeline_class")
            or fm.get("triggered_pipeline_class")
            or ""
        )
        explicit_spec_handle = None
        if (
            pipeline_uid == _TEST_PIPELINE_UID
            and triggered_pipeline_class == "test-pipeline"
        ):
            explicit_spec_handle = "test_spec"
            expected_spec_type = "test-spec"
        elif (
            pipeline_uid == _DOC_PIPELINE_UID
            and triggered_pipeline_class == "doc-pipeline"
        ):
            explicit_spec_handle = "doc_spec"
            expected_spec_type = "doc-spec"
        else:
            expected_spec_type = None
        if explicit_spec_handle and re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", triggered_spec_uid):  # accepts-both
            explicit_spec = read_vault_entry(triggered_spec_uid)
            if (
                explicit_spec
                and str(explicit_spec["frontmatter"].get("type") or "")
                == expected_spec_type
            ):
                ctx[explicit_spec_handle] = triggered_spec_uid

        release_plan_uid = str(
            afm.get("release_plan_uid") or fm.get("release_plan_uid") or ""
        )
        release_run_uid = str(
            afm.get("release_pipeline_run_uid")
            or fm.get("release_pipeline_run_uid")
            or ""
        )
        release_activation_uid = str(
            afm.get("triggered_by_activation")
            or fm.get("triggered_by_activation")
            or ""
        )
        if re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", release_plan_uid):  # accepts-both
            ctx["release_plan"] = release_plan_uid
        if re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", release_run_uid):  # accepts-both
            ctx["release_pipeline_run"] = release_run_uid
        if re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", release_activation_uid):  # accepts-both
            ctx["triggering_release_activation"] = release_activation_uid

        dev_spec_uid = afm.get("dev_spec_uid")
        if dev_spec_uid:
            ctx["dev_spec"] = dev_spec_uid
            ds = read_vault_entry(dev_spec_uid)
            if ds:
                dsf = ds["frontmatter"]
                doc_specs = dsf.get("triggered_doc_spec_uids") or []
                test_specs = dsf.get("triggered_test_spec_uids") or []
                doc_acts = dsf.get("triggered_doc_activation_uids") or []
                test_acts = dsf.get("triggered_test_activation_uids") or []
                if doc_specs:
                    ctx["triggered_doc_spec"] = doc_specs[0]
                if test_specs:
                    ctx["triggered_test_spec"] = test_specs[0]
                if doc_acts:
                    ctx["triggered_doc_activation"] = doc_acts[0]
                if test_acts:
                    ctx["triggered_test_activation"] = test_acts[0]
        elif explicit_spec_handle not in ctx:
            # This activation IS the triggered doc/test-pipeline run — reverse-resolve
            # its own spec handle + the triggering dev-spec handle (see docstring).
            cycle_context = str(afm.get("cycle_context") or "")
            m = re.search(r"triggered-by-dev-cycle:([0-9a-f]{8}(?:[0-9a-f]{4})?)", cycle_context)  # accepts-both
            if m:
                dev_cycle_uid = m.group(1)
                dev_cycle_entry = read_vault_entry(dev_cycle_uid)
                dc_dev_spec_uid = (dev_cycle_entry["frontmatter"].get("dev_spec_uid")
                                    if dev_cycle_entry else None)
                if dc_dev_spec_uid:
                    dc_ds = read_vault_entry(dc_dev_spec_uid)
                    if dc_ds:
                        ctx["triggering_dev_spec"] = dc_dev_spec_uid
                        dcf = dc_ds["frontmatter"]
                        pipeline_uid = fm.get("pipeline")
                        # d2f8a91c fix pt.2 (Talos T28, 2026-07-09): a dev-spec's
                        # triggered_test_spec_uids/triggered_test_activation_uids grow by one
                        # pair per re-trigger (each re-fire appends, never replaces). Blindly
                        # taking index [0] resolves to the FIRST-EVER triggered spec, not the
                        # spec for THIS activation's own re-trigger — caught live: mount-gate's
                        # 3rd re-trigger (activation b1c3847c, spec 50ce4b13) had its 047c147c
                        # exit_criteria evaluate against ac6e3792 (the original spec from weeks
                        # earlier), reading stale closed_at/acceptance_evidence/stage. Match the
                        # CURRENT activation_uid's own index in the paired activation-uids array
                        # instead; fall back to [0] only if the pairing can't be found (e.g. an
                        # older dev-spec authored before the activation-uids array existed).
                        if pipeline_uid == _TEST_PIPELINE_UID:
                            test_specs = dcf.get("triggered_test_spec_uids") or []
                            test_acts = dcf.get("triggered_test_activation_uids") or []
                            if test_specs:
                                idx = test_acts.index(activation_uid) if activation_uid in test_acts else 0
                                ctx["test_spec"] = test_specs[idx] if idx < len(test_specs) else test_specs[0]
                        elif pipeline_uid == _DOC_PIPELINE_UID:
                            doc_specs = dcf.get("triggered_doc_spec_uids") or []
                            doc_acts = dcf.get("triggered_doc_activation_uids") or []
                            if doc_specs:
                                idx = doc_acts.index(activation_uid) if activation_uid in doc_acts else 0
                                ctx["doc_spec"] = doc_specs[idx] if idx < len(doc_specs) else doc_specs[0]
    return ctx


# ---------------------- bootstrap (action) ----------------------

def _run_has_events(run_folder: "Path | None") -> bool:
    """Has this run been bootstrapped already?

    Under v2 the run ENTRY exists before bootstrap — the lock creates it — so
    the entry's existence stopped being evidence of anything. Events are: a run
    with events has had its contract locked, and re-bootstrapping would rewrite
    a contract already in flight.
    """
    if run_folder is None or not run_folder.is_dir():
        return False
    for path in run_folder.glob("*.jsonl"):
        try:
            if path.stat().st_size > 0:
                return True
        except OSError:
            continue
    return False


def _pending_lock_run_created(run_folder: "Path | None", run_fm: dict) -> dict | None:
    """Return the one lock-authored journal seed this bootstrap may adopt.

    A lock-created run now has a ``run_created`` event before runtime starts,
    because the run exists at lock time and cannot truthfully point at a missing
    journal. That one event is not an activation contract. Runtime may adopt it
    exactly once only when every identity field agrees with the immutable run
    entry and ``bootstrap_pending`` is explicit. Any other event history remains
    a hard re-bootstrap refusal.
    """
    if run_folder is None or not run_folder.is_dir():
        return None
    events = read_events(run_folder)
    if len(events) != 1:
        return None
    event = events[0]
    data = event.get("data") or {}
    expected = {
        "pipeline_run_uid": str(run_fm.get("uid") or ""),
        "activation_uid": str(run_fm.get("activation") or ""),
        "activation_root_uid": str(run_fm.get("activation_root_uid") or ""),
        "pipeline_uid": str(run_fm.get("pipeline") or ""),
    }
    # v1.89 2fae6312: the seed binds to its SUBJECT, which is a dev-spec for a
    # dev cycle and a release-plan for a release. Keying only on dev_spec_uid
    # made a release seed unrecognisable, so runtime refused a run its own lock
    # had just opened — a correct guard reading the wrong field.
    subject_kind = str(data.get("subject_kind") or "").strip()
    if subject_kind == "release-plan":
        expected["subject_uid"] = str(run_fm.get("release_plan_uid") or "")
    elif subject_kind == "dev-spec":
        expected["subject_uid"] = str(run_fm.get("dev_spec_uid") or "")
    else:
        # Historical dialect: no subject_kind, dev-spec by construction.
        expected["dev_spec_uid"] = str(run_fm.get("dev_spec_uid") or "")
    if event.get("event") != "run_created":
        return None
    # THE TRIGGER-STEP SEED (E6): trigger-step auto-creates the doc/test run and
    # seeds ONE run_created carrying {pipeline_uid, pipeline_run_uid,
    # auto_triggered: true} — no bootstrap_pending, no activation binding — so
    # the owner's bootstrap read it as "already has events" and refused, and
    # step-start then refused for want of a contract. Two writers of one seed:
    # the lock-time seed learned the pending dialect at v1.89, the trigger-time
    # seed never did. Measured live on the v1.94 doc leg by orpheus-o38
    # (2026-09-04, run f0151bfa63c7) and by every test-pipeline run before it.
    # An auto-triggered seed whose pipeline and run identity agree with the
    # immutable run entry is adoptable exactly like a lock seed. (argus-a169)
    if data.get("auto_triggered") is True:
        if (str(data.get("pipeline_uid") or "") == str(run_fm.get("pipeline") or "")
                and str(data.get("pipeline_run_uid") or "") == str(run_fm.get("uid") or "")):
            return event
        return None
    if data.get("bootstrap_pending") is not True:
        return None
    if any(str(data.get(key) or "") != value for key, value in expected.items()):
        return None
    return event


def _pipeline_default_trust(pipeline_def, nodes, pipeline_uid):
    """The root's default trust gradient, from the snapshot when the live entry is gone.

    A run whose definition has been deleted must still resolve its own defaults;
    reaching for `pipeline_def["frontmatter"]` unconditionally was an
    UnboundLocalError on the snapshot path and would have been a crash on the
    delete-the-sources case even if it had been defined.
    """
    # Snapshot first, for the same reason as the metadata above: a root edited
    # after the lock must not change the trust gradient a started run executes
    # under.
    root = (nodes or {}).get(pipeline_uid) or {}
    value = root.get("default_trust_gradient")
    if value:
        return value
    if pipeline_def is not None:
        return pipeline_def["frontmatter"].get("default_trust_gradient")
    return None


def action_bootstrap(activation_uid: str, contract_input_path: str | None, dry_run: bool) -> str:
    activation = read_vault_entry(activation_uid)
    if activation is None:
        raise ValidationError(f"activation_uid {activation_uid!r} does not resolve")
    afm = activation["frontmatter"]
    if afm.get("type") != "activation":
        raise ValidationError(f"UID {activation_uid!r} is not type:activation (got {afm.get('type')!r})")
    if afm.get("activation_class") != "pipeline":
        raise ValidationError(f"UID {activation_uid!r} is not activation_class:pipeline")

    # Reject if a pipeline-run already exists for this activation — unless the prior run
    # was superseded via contract-modification (E5 fix v1.53): an amended contract requires
    # a fresh bootstrap; the prior run entry is preserved with activation_superseded:true.
    # V2: THE LOCK ALREADY OPENED THE RUN (argus-a147, third pass).
    #
    # This refused outright whenever a pipeline-run existed, which under v2 is
    # ALWAYS — the dev and release locks create the run, its folder and its
    # declaration snapshot as part of the ignition transaction. So v2 bootstrap
    # could never succeed, and the snapshot-reading branch I added below was
    # unreachable code referencing a `run_folder` that did not exist yet. My
    # tests called the helpers rather than this function, so neither showed up.
    #
    # The correct v2 flow: adopt the run the lock opened. Derive its folder from
    # its own frontmatter, seed the contract from the SNAPSHOT, mint nothing.
    # "Cannot bootstrap twice" becomes a statement about EVENTS — a run with
    # events has already been bootstrapped — rather than about the run entry,
    # which is now expected to exist before bootstrap runs.
    existing = find_pipeline_run_for(activation_uid)
    adopted_run = None
    lock_seeded_run_created = None
    if existing is not None:
        efm = existing["frontmatter"]
        if efm.get("activation_superseded") and efm.get("supersession_reason") in ("contract-modification", "restart-from-scratch"):
            # restart-from-scratch added 2026-08-21 (Metis G109, Mike-authorized supersession
            # pilot): the reason was in mark-superseded's enum from the start but this gate
            # only honored contract-modification — the reset path had never run live.
            print(f"[INFO] prior pipeline-run {efm.get('uid')!r} superseded via "
                  f"{efm.get('supersession_reason')}; allowing re-bootstrap", file=sys.stderr)
        else:
            candidate_folder = run_folder_for(efm)
            if _run_has_events(candidate_folder):
                lock_seeded_run_created = _pending_lock_run_created(
                    candidate_folder, efm
                )
                if lock_seeded_run_created is None:
                    raise ValidationError(
                        f"pipeline-run entry {efm.get('uid')!r} for activation "
                        f"{activation_uid!r} already has events; it has been "
                        "bootstrapped once and a contract is not re-locked in place."
                    )
            adopted_run = existing

    pipeline_uid = afm.get("pipeline_uid")
    if not pipeline_uid:
        raise ValidationError(f"activation entry missing pipeline_uid field")
    # SNAPSHOT FIRST, vault only as the pre-snapshot fallback (argus-a147,
    # second pass). A run that has a declaration snapshot must take its steps
    # from THERE and nowhere else: that is what §1's "executes only its
    # immutable declaration snapshot" means operationally. Reading the live
    # entries when a snapshot exists made the snapshot an artifact nobody
    # consulted — it described the run without governing it, and a run whose
    # source nodes had been edited or deleted would either execute the new
    # definition or fail to start.
    # The folder comes from the adopted run's own frontmatter. A legacy
    # activation with no run has none, and keeps the create-from-live path.
    adopted_folder = (run_folder_for(adopted_run["frontmatter"])
                      if adopted_run is not None else None)
    # Read for its default_trust_gradient below. May legitimately be None on the
    # snapshot path: the whole point is that the run survives its definition
    # being deleted, so the default is applied from the SNAPSHOT's own root
    # declaration when the live entry is gone.
    pipeline_def = read_vault_entry(pipeline_uid)
    from_snapshot = (_declarations_from_snapshot(adopted_folder)
                     if adopted_folder is not None else None)
    if from_snapshot is not None:
        step_uids, nodes = from_snapshot
        missing = [uid for uid in step_uids if uid not in nodes]
        if missing:
            raise ValidationError(
                f"declaration snapshot declares step(s) {', '.join(missing)} but "
                "stores no declaration for them. A run cannot execute a step it "
                "has only the name of."
            )
    else:
        pipeline_def = read_vault_entry(pipeline_uid)
        if pipeline_def is None:
            raise ValidationError(f"pipeline_uid {pipeline_uid!r} does not resolve")
        nodes = resolve_workflow_node_tree(pipeline_uid)
        step_uids = collect_step_nodes(nodes)
    if not step_uids:
        raise ValidationError(f"pipeline {pipeline_uid!r} has no leaf step WorkflowNodes")

    # Build proposed contract (v3.0 schema defaults applied for v2.6-shape steps)
    steps_locked = []
    for step_uid in step_uids:
        sfm = nodes[step_uid]
        steps_locked.append({
            "step_id": step_uid,
            "step_owner_role": sfm.get("step_owner_role") or "unspecified",
            "step_verifier_role": sfm.get("step_verifier_role") or "same-as-executor",
            "verification_class": _vclass.resolve(sfm),
            "depends_on_steps": sfm.get("depends_on_steps") or [],
            "exit_criteria": sfm.get("exit_criteria") or [],
            "trust_level": (sfm.get("trust_level")
                            or _pipeline_default_trust(pipeline_def, nodes, pipeline_uid)
                            or "auto-with-verification"),
            "retry_policy": sfm.get("retry_policy") or {"max_retries": 0, "backoff": "linear"},
            "timeout_hours": sfm.get("timeout_hours") or 24,
            "compensation_step_id": sfm.get("compensation_step_id"),
            "instructions_ref": sfm.get("instructions_ref"),
            # v1.66 S1 fix (Vela V60 captain-mode 2026-06-07, per Argus A102 design-lock
            # event 2239 + finding 7c4e9a1b): carry verification_command + verdict_cwd from
            # the step frontmatter into the locked contract. Without this, get_step_declarations
            # never recovers them and BOTH command sites (action_step_complete ~L1227 +
            # action_verify_step ~L1353) read decl.get("verification_command")=None — so the
            # declared command NEVER runs on a normal activation and the vc:true verdict falls
            # back to same-as-executor self-attestation (the exact Gate-6 hole AC6 caught).
            # step_declared carries data=step (L963), so this propagates to events by construction.
            "verification_command": sfm.get("verification_command"),
            "verdict_cwd": sfm.get("verdict_cwd"),
        })

    # E2 (v1.63): assert every depends_on_steps entry resolves to a locked step.
    # A dangling dep (int UID, missing step, typo) can never be satisfied — catching
    # it here prevents a run that is born structurally blocked. Closes the class:
    # 37996741 was added as an int in substrate, silently dropped by the tree-walker,
    # then locked as a dep on 8654900a → run born with an unsatisfiable dep.
    _step_uid_set = set(s["step_id"] for s in steps_locked)
    for _s in steps_locked:
        for _dep in (_s.get("depends_on_steps") or []):
            _dep_str = str(_dep) if isinstance(_dep, int) else _dep
            if _dep_str not in _step_uid_set:
                raise ValidationError(
                    f"step {_s['step_id']!r} depends_on_steps contains {_dep!r} "
                    f"which is not a declared step in pipeline {pipeline_uid!r}. "
                    f"Fix the pipeline substrate before bootstrapping (E2 v1.63)."
                )

    # B2 (v1.62): refuse bootstrap if ship/close steps carry empty exit_criteria.
    # Ship/close steps are identified as: approval-required trust_level OR verification_class:true.
    # These are the gates that must be specified before a run can meaningfully start.
    hollow_gate_steps = [
        s["step_id"] for s in steps_locked
        if (s.get("trust_level") == "approval-required" or s.get("verification_class"))
        and not s.get("exit_criteria")
    ]
    if hollow_gate_steps:
        raise ValidationError(
            f"Bootstrap refused — ship/close steps have empty exit_criteria (v1.62 B2): "
            f"{hollow_gate_steps}. Populate exit_criteria DSL on these steps before bootstrapping. "
            f"A pipeline with unspecified close criteria cannot be verified — it will fail at "
            f"verify-step and cannot reach workflow_complete. "
            # argus-a187's ruling on f015aee4cdd5 item 2: keep B2 WIDE, and name the cure,
            # "because the next fixture author will hit exactly what you hit". A step that
            # declares nothing is a gate by default now, so the commonest cause of this
            # refusal is a step that was never meant to be verified at all.
            f"NOTE: a step that declares no `verification_class` is verification-gated BY "
            f"DEFAULT (f015aee4cdd5 item 2) — so if one of these was never meant to be "
            f"verified, declare `verification_class: false` on it rather than inventing "
            f"exit_criteria for it."
        )

    # Prompt user for the four contract questions
    responses = collect_contract_responses(contract_input_path, steps_locked)

    contract = {
        "pipeline_uid": pipeline_uid,
        # From the SNAPSHOT's root declaration when the live entry is gone; the
        # run must be able to state the contract version it is executing even
        # after its definition has been deleted.
        "pipeline_version": (
            ((nodes or {}).get(pipeline_uid) or {}).get("version")
            or (pipeline_def["frontmatter"].get("version") if pipeline_def else None)
            or "0.0.0"),
        "cycle_context": afm.get("cycle_context") or "",
        "steps_locked": steps_locked,
        "skips_authorized_upfront": responses.get("skips_authorized_upfront", []),
        "additional_steps_added": responses.get("additional_steps_added", []),
        "trust_overrides": responses.get("trust_overrides", []),
        "human_instructions": responses.get("human_instructions", ""),
        "supersession_reason": responses.get("supersession_reason"),
        "supersedes_activation": responses.get("supersedes_activation"),
    }

    if dry_run:
        print(f"[DRY-RUN] bootstrap: would lock contract for activation {activation_uid!r} "
              f"({len(steps_locked)} steps) — no writes performed", file=sys.stderr)
        print(json.dumps({"dry_run": True, "contract": contract}, indent=2), file=sys.stdout)
        return ""

    # v1.68 S2 — Inbox Transition Protocol activation wire.
    # When a dev-spec is inbox-resident at cycle activation, strip the inbox edge
    # and re-parent to the cycle's activation_root_project (the root UID from the
    # activation entry — SOURCE field is afm.activation_root_project).
    # Idempotent: no-op if the dev-spec is not inbox-resident.
    # Precedent: run_close_out_hook read-mutate-write pattern (9e7003b1.py ~L2256-2308).
    _dev_spec_uid = afm.get("dev_spec_uid")
    _root_uid = (
        afm.get("activation_root_project")
        or (activation_root_list[0] if activation_root_list else None)
    )
    if _dev_spec_uid and _root_uid:
        _ds_entry = read_vault_entry(_dev_spec_uid)
        if _ds_entry:
            _dsf = _ds_entry["frontmatter"]
            _ds_member_of = _dsf.get("member_of") or []
            if isinstance(_ds_member_of, str):
                _ds_member_of = [_ds_member_of]
            # Resolve inbox UIDs (entries with '01-inbox' in title) from the index
            _inbox_uids: set = set()
            try:
                _idx = VAULT_ROOT / "vault" / "00-index.jsonl"
                if _idx.exists():
                    for _raw in _idx.read_text(encoding="utf-8").splitlines():
                        if not _raw.strip():
                            continue
                        try:
                            _e = json.loads(_raw)
                            if isinstance(_e, dict):
                                _t = str(_e.get("title") or _e.get("name") or "").lower()
                                if "01-inbox" in _t or ("01-" in _t and "inbox" in _t):
                                    _inbox_uids.add(_e.get("uid", ""))
                        except Exception:
                            pass
            except Exception:
                pass
            _inbox_in_member_of = [u for u in _ds_member_of if u in _inbox_uids]
            if _inbox_in_member_of:
                _new_member_of = [u for u in _ds_member_of if u not in _inbox_uids]
                if _root_uid not in _new_member_of:
                    _new_member_of.append(_root_uid)
                _dsf["member_of"] = _new_member_of
                _dsf["modified"] = TODAY
                _dsf["modified_by"] = activated_by
                write_vault_entry(_dev_spec_uid, _dsf, _ds_entry.get("body", ""))
                _trans_ev = make_event(
                    "tropo.substrate.modified", activated_by,
                    trace_id=activation_uid, parent_span_id=None,
                    data={
                        "action": "inbox-transition",
                        "uid": _dev_spec_uid,
                        "from": _inbox_in_member_of,
                        "to": _root_uid,
                    }
                )
                # Emit to the vault event log rather than the run folder (not created yet)
                try:
                    _ev_path = VAULT_ROOT / "vault" / "events.jsonl"
                    if _ev_path.exists():
                        with _ev_path.open("a", encoding="utf-8") as _ef:
                            _ef.write(json.dumps(_trans_ev) + "\n")
                except Exception:
                    pass
                print(f"[INFO] inbox-transition: dev-spec {_dev_spec_uid!r} re-parented "
                      f"from inbox(es) {_inbox_in_member_of} to root {_root_uid!r}",
                      file=sys.stderr)

    # Mint pipeline-run UID + create run-folder
    existing_uids = load_existing_uids()
    # ADOPT the run the lock opened; mint only for a legacy activation that has
    # none (argus-a147: "It must not mint another run"). Minting here produced a
    # SECOND run and a second folder, so bootstrap wrote its events somewhere the
    # lock's snapshot did not live — the run and its contract came apart.
    # Bound before the branch, not inside it. I added the adopt path and set
    # this only on that side, so bootstrapping any activation WITHOUT a
    # lock-created run — every activation opened through e337f1dd.py — hit an
    # UnboundLocalError at the `if not run_folder_rel` below. Latent because
    # every bootstrap since has come from the lock, which adopts.
    run_folder_rel = ""
    if adopted_run is not None:
        pipeline_run_uid = adopted_run["frontmatter"].get("uid")
        run_folder_rel = str(adopted_run["frontmatter"].get("run_folder") or "")
    else:
        pipeline_run_uid = mint_uid(existing_uids)
    # SNAPSHOT ROOT WINS when there is one (argus-a147's live-root-leak check,
    # handed to A148). My first version preferred the live entry whenever it
    # existed and fell back to the snapshot only when it was gone — so a run
    # whose root was EDITED after the lock took the edited name, version and
    # trust gradient into its contract metadata. The run executed the pinned
    # steps while describing itself with post-lock values, which is the contract
    # swap §1 forbids, leaking in through the metadata rather than the steps.
    #
    # Deleting the root was covered and editing it was not, because the test
    # deleted. Same shape as every other miss this round: I proved the hard case
    # and left the ordinary one open.
    _snapshot_root = (nodes or {}).get(pipeline_uid) if from_snapshot is not None else None
    _root_fm = _snapshot_root if _snapshot_root else (
        pipeline_def["frontmatter"] if pipeline_def else {})
    pipeline_name = str(_root_fm.get("name", "pipeline")).lower().replace(" ", "-").replace("/", "-")
    pipeline_name = re.sub(r"[^a-z0-9-]", "", pipeline_name) or "pipeline"
    if not run_folder_rel:
        run_folder_rel = f"vault/pipeline-runs/{pipeline_name}-{pipeline_run_uid}-{TODAY}"
    run_folder_abs = VAULT_ROOT / run_folder_rel
    # exist_ok when adopting: the lock already created this folder and put the
    # declaration snapshot in it. Refusing here would reject the very run
    # bootstrap is supposed to take up.
    run_folder_abs.mkdir(parents=True, exist_ok=adopted_run is not None)
    (run_folder_abs / "artifacts").mkdir()

    activation_root = afm.get("activation_root_project") or afm.get("member_of") or []
    if isinstance(activation_root, str):
        activation_root_list = [activation_root]
    elif isinstance(activation_root, list):
        activation_root_list = activation_root
    else:
        activation_root_list = []

    activated_by = afm.get("activated_by") or "user"

    # Author pipeline-run vault entry (v2.0 shape)
    pr_frontmatter = {
        "uid": pipeline_run_uid,
        "type": "pipeline-run",
        "title": f"{_root_fm.get('name', 'pipeline')} — Run {TODAY}",  # R2 nav render-safety (argus-a110 2026-06-12)
        "name": f"{_root_fm.get('name', 'pipeline')} — Run {TODAY}",
        "pipeline": pipeline_uid,
        "pipeline_version": _root_fm.get("version") or "0.0.0",
        "pipeline_step_fingerprint": _compute_step_fingerprint(set(step_uids)),  # d3a58cdf item 2
        "substrate_authored_by": activation_uid,
        "status": "active",
        "state": "active",
        "current_step": None,
        "members": activation_root_list or [],
        "owner": activated_by,
        "principal": activated_by,
        "authorized_by": activated_by,
        "started_at": now_iso(),
        "current_step_entered_at": now_iso(),
        "run_folder": run_folder_rel,
        "member_snapshot_mode": "live",
        "restart_strategy": "manual",
        "schema_version": SCHEMA_VERSION,
        "created": TODAY,
        "created_by": SCRIPT_NAME,
        "modified": TODAY,
        "modified_by": SCRIPT_NAME,
        "member_of": activation_root_list,
        "tags": ["pipeline-run", "v2-0-shape", "v1-46-0"],
    }
    if responses.get("supersedes_activation"):
        pr_frontmatter["supersedes_activation"] = responses["supersedes_activation"]
        pr_frontmatter["supersession_reason"] = responses.get("supersession_reason")
    if adopted_run is not None:
        # The ignition lock authored this run's immutable identity before
        # bootstrap. Add runtime fields around that record; never replace its
        # provenance (digest, activation/spec binding, creator, or run folder).
        # Existing values win on overlap because they are the locked facts.
        pr_frontmatter = {**pr_frontmatter, **adopted_run["frontmatter"]}
    body = f"""# {pr_frontmatter['name']}

*v2.0-shape pipeline-run instance authored by pipeline-runtime.py 2026-05-20.*

**Activation:** [{activation_uid}](../files/{activation_uid}.md)
**Pipeline:** [{pipeline_uid}](../files/{pipeline_uid}.md) v{pr_frontmatter['pipeline_version']}
**Run folder:** `{run_folder_rel}/`

See `run.jsonl` in the run folder for the full event log; `run.state.json` for derived current state.
"""
    # f015f19b6aa0: never re-author over a body somebody wrote. See the helper.
    body, _preserve_warns = body_preserving_rewrite(pipeline_run_uid, body)
    for _w in _preserve_warns:
        print(f"[WARN] {_w}", file=sys.stderr)
    write_vault_entry(pipeline_run_uid, pr_frontmatter, body)

    # Seed run-folder files
    (run_folder_abs / "definition.md").write_text(
        f"# Pipeline-Run Definition\n\nSee vault entry [{pipeline_run_uid}](../../files/{pipeline_run_uid}.md).\n")
    (run_folder_abs / "context.md").write_text(
        f"# Run Context\n\n{afm.get('cycle_context', '')}\n")
    (run_folder_abs / "thread.md").write_text(
        "# LLM Working Memory\n\n*Append-only by convention.*\n")

    # Seed events: run_created + activation_contract_locked + N step_declared
    if lock_seeded_run_created is not None:
        run_created = lock_seeded_run_created
    else:
        run_created = make_event(
            "run_created", activated_by,
            trace_id=activation_uid, parent_span_id=None,
            data={
                "pipeline": pipeline_uid,
                "pipeline_version": pr_frontmatter["pipeline_version"],
                "members": activation_root_list,
                "authorized_by": activated_by,
            },
        )
        append_event(run_folder_abs, run_created)

    contract_event = make_event(
        "activation_contract_locked", activated_by,
        trace_id=activation_uid, parent_span_id=run_created["span_id"],
        data=contract,
    )
    append_event(run_folder_abs, contract_event)

    # F1 step 5 (design r4.1 §1, Argus Q0): bind the lock's evaluated claim
    # policy ONCE, here, after the contract and before any step is declared, so
    # a crash can never leave a declared release run unbound. It copies the
    # lock's digest-verified answer and evaluates nothing: no second policy
    # evaluation, no ledger read, because bootstrap cannot be re-run and a
    # second evaluation could fail for good. A release run that carries F1
    # fields but cannot bind journals WHY, permanently, and then behaves
    # ordinarily. Dev runs and pre-F1 release runs write nothing here.
    _bind_event = _policy_binding_event(
        pr_frontmatter, activation_uid=activation_uid, run_uid=pipeline_run_uid,
        actor=activated_by, parent_span_id=contract_event["span_id"])
    if _bind_event is not None:
        append_event(run_folder_abs, _bind_event)

    for step in steps_locked:
        ev = make_event(
            "step_declared", activated_by,
            step=step["step_id"],
            trace_id=activation_uid, parent_span_id=contract_event["span_id"],
            data=step,
        )
        append_event(run_folder_abs, ev)

    # Write run.state.json (the state writer applies the policy overlay itself)
    events = read_events(run_folder_abs)
    write_run_state_json(run_folder_abs, pr_frontmatter, derive_state(events), activation_uid)

    # C.5 — Stream C auto-emission: tropo.pipeline.bootstrapped (v1.58)
    # Sandbox-aware + fail-loud since 7627b589 -- see _emit_pipeline_event.
    _emit_pipeline_event("tropo.pipeline.bootstrapped", "evergreen",
                         {"activation_uid": activation_uid, "pipeline_run_uid": pipeline_run_uid})

    return pipeline_run_uid


def collect_contract_responses(contract_input_path: str | None, steps_locked: list[dict]) -> dict:
    """Collect responses to the four contract questions (§5)."""
    if contract_input_path:
        with open(contract_input_path) as f:
            text = f.read()
        return yaml.safe_load(text) or {}
    if not sys.stdin.isatty():
        print("ERROR: non-TTY invocation requires --contract-input <path>", file=sys.stderr)
        sys.exit(EXIT_ARGS)
    print("\n=== Activation Contract Proposed ===", file=sys.stderr)
    for s in steps_locked:
        print(f"  {s['step_id']}  owner={s['step_owner_role']}  verifier={s['step_verifier_role']}  "
              f"trust={s['trust_level']}  exit_criteria={len(s['exit_criteria'])}",
              file=sys.stderr)
    try:
        import readline  # noqa: F401
    except ImportError:
        pass
    skips_raw = input("Steps to skip upfront? (newline-separated step_uids; blank = none): ").strip()
    additions_raw = input("Additional steps to add? (y/n; y prompts for free-text JSON spec): ").strip().lower()
    overrides_raw = input("Trust-level overrides? (newline-separated `step_uid:trust_level`; blank = none): ").strip()
    instructions = input("Specific instructions for this activation? (free-text or blank): ").strip()

    skips = []
    if skips_raw:
        for sid in re.split(r"\s+", skips_raw):
            if sid:
                skips.append({"step_id": sid, "authorized_by": "user", "reason": "skip-upfront"})

    additional = []
    if additions_raw == "y":
        extra = input("Paste additional step specs as JSON array (or blank to skip): ").strip()
        if extra:
            try:
                parsed = json.loads(extra)
                if isinstance(parsed, list):
                    additional = parsed
            except json.JSONDecodeError:
                print("WARNING: could not parse additional steps JSON; ignored", file=sys.stderr)

    overrides = []
    if overrides_raw:
        for line in overrides_raw.splitlines():
            if ":" in line:
                sid, level = line.split(":", 1)
                overrides.append({"step_id": sid.strip(), "override_to": level.strip()})

    print("\n=== Locked Contract Echo ===", file=sys.stderr)
    print(f"  skips: {len(skips)}  additions: {len(additional)}  overrides: {len(overrides)}",
          file=sys.stderr)
    print(f"  instructions: {instructions[:80]!r}", file=sys.stderr)
    confirm = input("Confirm and write activation_contract_locked event? (y/n): ").strip().lower()
    if confirm != "y":
        print("ERROR: contract not confirmed", file=sys.stderr)
        sys.exit(EXIT_CONTRACT)

    return {
        "skips_authorized_upfront": skips,
        "additional_steps_added": additional,
        "trust_overrides": overrides,
        "human_instructions": instructions,
    }


# ---------------------- shared bootstrap state ----------------------

def _report_definition_drift(
    pr: dict, run_folder: Path, events: list[dict], activation_uid: str,
) -> None:
    """A started run executes its OWN snapshot. Drift is named, never healed.

    REPLACES `_auto_heal_stale_def` (0a0a6777 §1, Mike-locked; Talos T40).

    CORRECTED 2026-08-09, same day it was written. My first version RAISED on
    drift. That was wrong against the locked spec in a way the spec states twice:

      §1  "A started run executes only its immutable declaration snapshot."
      AC10 "Runtime never auto-heals a started run from current definitions;
            migration manifest 882887c7 records all seven ... as FINISH-V1,
            retire-and-supersede-v2, or cancel-with-reason."

    A run holding a snapshot is INSULATED from definition change — that is what a
    snapshot is for. Refusing it inverts the guarantee: it turns "the definition
    moved" from something the run is protected against into something that bricks
    it. And it makes `finish-v1` unreachable, so a disposition the locked manifest
    is required to offer could never be honored.

    I found this because the refusal turned 8 green tests red (the dry-run banner
    suite, whose fixtures are legacy dev runs). My first instinct was to update
    their expectations to match the new behaviour, which would have buried a
    spec violation under a test edit.

    The real division of labour, which is also Argus A147's boundary-2 language:
      - HAS a snapshot        -> execute the snapshot; drift is informational.
      - has NO snapshot       -> nothing to execute but the current definition,
                                 which is the silent-contract-swap case: refuse.
      - incompatible v1-on-v2 -> the FREEZE manifest's job, not this function's.

    So this reports and never raises. The prohibition the spec actually makes is
    on HEALING, and healing is what is gone.

    The old function detected that the current pipeline definition declared steps
    the run had never seen, and silently emitted `step_declared` for them. It was
    written for a real failure — a notify step added to the dev-pipeline after
    bootstrap that no run ever saw — and it fixed that failure by editing the
    contract of a run already in flight.

    That is the behaviour the two-pipeline split removes. A run whose declared
    steps can change underneath it cannot be verified against anything: dev
    completion binds AC evidence to one unchanged tested-tree SHA, and a contract
    that moves makes that binding a statement about nothing.

    So drift now RAISES, and the message says what to do instead: retire or
    supersede the definition and start a new run. The information the auto-heal
    used to act on silently is still computed and still surfaced — losing the
    detection would trade one silent failure for another.

    Deliberately read-only. It emits nothing and writes nothing, which is also
    why `load_run`'s `dry_run` no longer threads anywhere: the aaf96178 class
    ("a safety flag that does not actually prevent the write") cannot exist in a
    function that never writes.
    """
    pr_fm = pr["frontmatter"]
    pipeline_uid = pr_fm.get("pipeline")
    if not pipeline_uid:
        return

    pipeline_def = read_vault_entry(pipeline_uid)
    if pipeline_def is None:
        # A missing definition is not drift and must not be reported as such.
        # The run still owns its snapshot; that is the point of the snapshot.
        return

    declared = set(get_step_declarations(events).keys())
    if not declared:
        # No snapshot. This is the ONLY genuinely unsafe case: with nothing of
        # its own to execute, the run would silently acquire whatever the
        # definition says today — the exact contract-swap §1 forbids. A run that
        # has not bootstrapped yet is legal, so this is left to the bootstrap
        # path and the freeze rather than raised here.
        return

    try:
        current = set(collect_step_nodes(resolve_workflow_node_tree(pipeline_uid)))
    except Exception as exc:
        # Cannot resolve the current tree. Say so, but do not accuse the run of
        # drifting from a definition we could not read — "I cannot see" is a
        # third outcome and must not be folded into either verdict.
        print(
            f"[WARN] definition-drift check: could not resolve the current step "
            f"list for {pipeline_uid!r}: {exc}. The run's own snapshot is "
            "unaffected and still governs.",
            file=sys.stderr,
        )
        return

    added = sorted(current - declared)
    removed = sorted(declared - current)
    if not added and not removed:
        return

    parts = []
    if added:
        parts.append(f"declares {len(added)} step(s) this run never saw: {', '.join(added)}")
    if removed:
        parts.append(f"no longer declares {len(removed)} step(s) this run holds: {', '.join(removed)}")
    print(
        f"[INFO] definition drift for activation {activation_uid}: pipeline "
        f"{pipeline_uid} " + " and ".join(parts) + ". This run continues on its "
        "OWN declaration snapshot and is unaffected (0a0a6777 §1) — the drift is "
        "reported because the old auto-heal used to act on it silently, and "
        "losing the detection would trade one silent failure for another. To "
        "move work onto the current definition, retire or supersede and start a "
        "NEW run; this one is not edited either way.",
        file=sys.stderr,
    )


#: The governed migration manifest for the two-pipeline split. The frozen set is
#: READ FROM IT rather than copied here, because a second list of the same seven
#: UIDs is a second place for them to drift, and the manifest is already the
#: record stage 8 acts on.
MIGRATION_MANIFEST_UID = "882887c7"

#: Dispositions that still require the old run to be finished under v1 rules. A
#: row that has one is frozen from execution; a row whose disposition has been
#: applied is not.
_FROZEN_DISPOSITIONS = frozenset({"finish-v1", "retire-and-supersede-v2", "cancel-with-reason"})

_MIGRATION_ROW_RE = re.compile(r"^\|\s*`([0-9a-f]{8})`\s*\|.*?\|\s*`?([a-z0-9-]+)`?\s*\|", re.M)


def frozen_activations() -> dict[str, str]:
    """{activation_uid: disposition} for every row of the migration manifest.

    Argus A147's tightening on the two-pipeline build
    (evt_a2267930c7a21c90_00000020): "all seven v1 activations are frozen from
    execution during boundaries 2-7... A run never executes a contract the engine
    no longer honors."

    The seven were all `status: active` when this landed, so the freeze is
    something to ENFORCE rather than something already true. Enforcing it in the
    engine rather than by care is the point: "be careful" is not a mechanism, and
    it fails at the one moment nobody is home.

    Parsed from the manifest table rather than hard-coded. If a row is removed or
    its disposition applied, the freeze lifts for that activation with no code
    change and no chance of the two records disagreeing.

    An unreadable or absent manifest returns None rather than an empty set, and
    the caller fails CLOSED for old dev work — see `_refuse_frozen_activation`.

    My first version returned an empty set here, i.e. a missing manifest silently
    lifted the freeze on all seven. Argus A147 rejected that at the boundary-2
    review and he was right: an unreadable manifest is the moment you know least
    about which runs are safe, and answering "none of them are frozen" is the one
    answer the evidence cannot support.
    """
    entry = read_vault_entry(MIGRATION_MANIFEST_UID)
    if entry is None:
        return None
    body = entry.get("body") or ""
    rows = {}
    for uid, disposition in _MIGRATION_ROW_RE.findall(body):
        if disposition in _FROZEN_DISPOSITIONS:
            rows[uid] = disposition
    return rows


#: The dev-pipeline root whose v1 runs the freeze protects.
DEV_PIPELINE_ROOT_UID = "cd1fcd25"

#: The release-pipeline root. Only its runs may open doc/test legs (AC6): the
#: cascade belongs to the release that will package it.
RELEASE_PIPELINE_ROOT_UID = "634913c2"


def _is_incompatible_v1_dev_run(activation_uid: str) -> str | None:
    """Is this a cd1fcd25 run whose snapshot predates the v2 contract?

    Returns a human reason when it is, else None. Used only when the migration
    manifest cannot be read, to fail CLOSED narrowly instead of either extreme.
    """
    pr = find_pipeline_run_for(activation_uid)
    if pr is None:
        return None
    fm = pr["frontmatter"]
    if fm.get("pipeline") != DEV_PIPELINE_ROOT_UID:
        return None  # unrelated pipeline: not this freeze's business

    version = str(fm.get("pipeline_version") or "").strip()
    major = version.split(".")[0]
    if not major.isdigit():
        return (f"its pipeline_version is {version!r}, which does not name a major "
                "version, so it cannot be shown to be a v2 snapshot")
    if int(major) < 2:
        return (f"its pipeline_version is {version}, a v1 dev-pipeline snapshot, and "
                "the engine now honors the v2 contract")
    return None


def _refuse_frozen_activation(activation_uid: str) -> None:
    """A v1 activation may not execute while its migration row is unapplied.

    CORRECTED on argus-a147's boundary-2 review (evt_a2267930c7a21c90_00000021).
    My first version returned an empty frozen set when the manifest could not be
    read, on the argument that a missing file must not become a studio-wide
    outage. That reasoning was sound about the blast radius and wrong about the
    direction: it made the safest-looking failure the one that lifts the freeze.

    His correction is narrower than either of my options — fail closed for OLD
    DEV WORK ONLY. With no readable manifest, a cd1fcd25 activation that cannot
    prove it holds a v2 snapshot is refused; unrelated pipelines and valid v2
    snapshots keep running. The blast radius stays small AND the incompatible
    case stays refused, which is exactly the risk the freeze exists for.
    """
    frozen = frozen_activations()

    if frozen is None:
        reason = _is_incompatible_v1_dev_run(activation_uid)
        if reason is None:
            return  # unrelated pipeline, or a snapshot that proves it is v2
        raise ValidationError(
            f"FROZEN ACTIVATION {activation_uid}: migration manifest "
            f"{MIGRATION_MANIFEST_UID} is missing or unreadable, and this is a "
            f"dev-pipeline run that cannot be shown to be safe — {reason}. Refusing "
            "narrowly rather than guessing: with no manifest, 'nothing is frozen' is "
            "the one answer the evidence cannot support. Unrelated pipelines and "
            "valid v2 snapshots are unaffected. Cure: restore the manifest, or apply "
            "this run's disposition."
        )

    disposition = frozen.get(activation_uid)
    if not disposition:
        return
    raise ValidationError(
        f"FROZEN ACTIVATION {activation_uid}: this run was started under the v1 "
        f"dev-pipeline definition and migration manifest {MIGRATION_MANIFEST_UID} "
        f"records it as '{disposition}', not yet applied. The two-pipeline split "
        "(0a0a6777) is mid-build, so the engine no longer honors the contract this "
        "run holds — and a run must never execute a contract the engine no longer "
        "honors (argus-a147). Cure: apply this row's disposition at build-order "
        "stage 8, with the terminal evidence the manifest names. Do not edit the "
        "run to make it tick."
    )


def load_run(activation_uid: str, dry_run: bool = False,
             inspection: bool = False,
             recovery: bool = False) -> tuple[dict, dict, Path, list[dict], dict]:
    """Returns (activation_entry, pipeline_run_entry, run_folder, events, state).

    NO LONGER AUTO-HEALS (0a0a6777 §1, Mike-locked; Talos T40 2026-08-09).

    It used to. B1 (v1.54) detected that a run's declared-step set had fallen
    behind an amended pipeline definition and silently emitted the missing
    `step_declared` events — "Self-Healing Path 1 posture: fix-on-see, no
    surfacing to owner", in its own words. That solved a real problem (a notify
    step added post-bootstrap went unseen) by making a started run follow a
    contract it never started under.

    The two-pipeline spec forbids exactly that: "A started run executes only its
    immutable declaration snapshot. Remove silent `_auto_heal_stale_def`
    behavior; contract changes require explicit retirement/supersession and a new
    run." A run whose steps can change underneath it has no contract to verify
    against, which is the whole premise of binding dev completion to one tested
    tree SHA.

    `dry_run` is retained in the signature and now genuinely does nothing here,
    because nothing in this path writes. It stays because every mutating action
    passes it positionally-by-keyword today, and removing a parameter to prove a
    point is how you break twelve call sites for a comment.
    """
    activation = read_vault_entry(activation_uid)
    if activation is None:
        raise ValidationError(f"activation_uid {activation_uid!r} does not resolve")
    # Migration freeze before anything else: a frozen run must not even be
    # loaded into an action, let alone reach the drift check below.
    _refuse_frozen_activation(activation_uid)
    pr = find_pipeline_run_for(activation_uid)
    if pr is None:
        raise ValidationError(f"no pipeline-run entry yet for activation {activation_uid!r}; run --action bootstrap first")
    governed_status, governed_source = _governed_terminal_lifecycle(
        activation, pr)
    if governed_status and not (inspection or recovery):
        raise ContractError(
            f"run {pr['frontmatter'].get('uid')!r} is governed "
            f"{governed_status!r} by {governed_source}; cancelled, superseded, "
            "run/activation records are read-only and cannot advance"
        )
    run_folder = run_folder_for(pr["frontmatter"])
    events = read_events(run_folder)
    # 0a0a6777 §1: a started run executes ONLY its immutable declaration
    # snapshot. Drift is reported, never healed.
    _report_definition_drift(pr, run_folder, events, activation_uid)
    # F1 step 5 (design r4.1 §3, point 1): every action reads the policy-overlaid
    # state, whatever dry_run is, so a loaded action decides on the same
    # `not_applicable` the projection shows, and carries the policy view with it.
    state = _derive_policy_state(pr["frontmatter"], events, activation_uid)
    if not dry_run:
        state = _apply_governed_lifecycle(activation, pr, state)
    return activation, pr, run_folder, events, state


def actor_uid_or_default(args, fallback: str) -> str:
    return getattr(args, "actor", None) or fallback


# ---------------------- dry-run reporting (aaf96178 fix, Talos 2026-07-05) ----------------------

def _dry_run_report(action: str, would_do: str) -> str:
    """Uniform [DRY-RUN] banner for every mutating action.

    Mirrors trigger-step's pre-existing pattern (the only two actions — bootstrap +
    trigger-step — that honored --dry-run before this fix). Printed to stderr (so it
    survives --json stdout capture) AND returned as the action's result string, so
    both the human-readable and --json callers see the banner. Call this ONLY after
    every validation/eligibility check that would also fire on a real run has already
    passed — a dry-run preview must fail exactly like a real run would on a genuine
    contract violation; it should only diverge at the write.
    """
    banner = f"[DRY-RUN] {action}: {would_do} — no writes performed"
    print(banner, file=sys.stderr)
    return banner


# ---------------------- per-action handlers ----------------------

RUNTIME_VERSION = "v1.46.0"  # matches the argparse description string below (main())


def _resolve_verdict_cwd(declared) -> str:
    """Resolve a step's declared `verdict_cwd:` to a directory that exists.

    `vault-root` is a NAMED HANDLE in the step-declaration language, not a path.
    Nothing substituted it, so it reached subprocess as a literal: release run
    bd86ef44 (v1.90.0) ran the freeze-verified step and every receipt came back
    with verdict 'error' and no tested_commit_sha — "FileNotFoundError: [Errno 2]
    No such file or directory: 'vault-root'". Same family as the `{run_folder}` /
    `{candidate_path}` template that was never substituted on the step above it.

    Unresolvable declarations WARN and fall back to the vault root rather than
    refusing (deb77758 WARN-SAFE): the command still runs and the receipt still
    records. Two live steps declare an absolute path from another machine, which
    this also catches instead of crashing them.

    metis-g110, 2026-08-21.
    """
    if not declared:
        return str(VAULT_ROOT)
    raw = str(declared).strip()
    if raw in ("vault-root", "{vault_root}", "{vault-root}"):
        return str(VAULT_ROOT)
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = Path(VAULT_ROOT) / raw
    if candidate.is_dir():
        return str(candidate)
    print(
        f"[WARN] step declares verdict_cwd={raw!r}, which is not a directory on this "
        f"machine. The verification command is NOT relocated to the vault root: it is "
        f"launched against the declared path, fails to start, and the receipt records "
        f"verdict 'error'. A step whose declared working directory does not exist here "
        f"has not been verified here.",
        file=sys.stderr,
    )
    # argus-a166, 2026-09-01 (Mike-directed: "fix the gates that stopped gating").
    #
    # This returned str(VAULT_ROOT), which relocated the command to a directory that
    # DOES exist and let it succeed there — so `verdict_cwd: /path/from/another/machine`
    # plus any command that passes anywhere produced exit 0 and a receipt reading PASS.
    # test_wrong_cwd_repo_reports_fail_not_silent_pass (v1.84.1, the a69fcab3 shape) has
    # been red on that since the fallback landed 2026-08-21.
    #
    # The named-handle substitution above is kept exactly as metis-g110 built it — that
    # half is correct and is the bug she was actually curing (`vault-root` reaching
    # subprocess as a literal). What is withdrawn is only the substitution for a path
    # that genuinely does not exist.
    #
    # WARN-SAFE (deb77758) is not violated: it protects the RUN from crashing, and the
    # run still does not crash — _run_verification_command never raises and resolves any
    # launch failure to verdict 'error' with the exception in stdout_tail. Warn-safe
    # never licensed reporting PASS for a verification that did not happen where it was
    # declared to happen. The receipt still records; it records the truth.
    return raw


def _run_verification_command(command_str: str, cwd: str, timeout: int = 120) -> dict:
    """Governed Autonomy S1 (ef65fccd) corollary 1 — receipts are products of execution.

    Runs a verification_command and returns the canonical forensic shape the dev-spec's
    body names: {command, exit_code, output_sha256, started_at, finished_at,
    runtime_version, verdict, stdout_tail}. This is the ONE place a verification_command
    actually executes for a receipt-bearing call site — action_step_complete and
    action_verify_step both route through this now, so the forensic shape (and any future
    hardening of it) lives in one place, not duplicated per call site.

    output_sha256 hashes the combined stdout+stderr bytes — the auditor's spot
    re-derivation (S1 acceptance criterion 5) re-runs the command and compares BOTH the
    exit code and this hash, so a command that exits 0 but silently changed its output
    is also caught, not just a changed exit code.

    Never raises: timeout and any execution failure both resolve to verdict:'error' with
    the exception recorded in stdout_tail, matching the existing call sites' prior
    except-shape (this is a pure refactor of what each site did inline, not a behavior
    change to the pass/fail/error trichotomy already in place).
    """
    import hashlib as _hashlib
    import shlex as _shlex

    from lib import tested_tree as _tt

    started_at = now_iso()
    cmd_str = str(command_str)
    cmd_parts = _shlex.split(cmd_str)
    argv = ([sys.executable] + cmd_parts) if cmd_parts and cmd_parts[0].endswith(".py") else cmd_parts

    # Boundary-3 (argus-a147): capture tree identity on BOTH sides of execution.
    # One reading before would miss the case the ruling calls out — a tree that
    # moves while the command runs, where each endpoint is individually clean and
    # no single commit describes what actually ran.
    _tree_before = _tt.read_tree_identity(cwd or VAULT_ROOT)
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=cwd)
        verdict = "pass" if result.returncode == 0 else "fail"
        exit_code = result.returncode
        combined_output = (result.stdout or "") + (result.stderr or "")
        stdout_tail = (result.stdout or "")[-300:]
    except subprocess.TimeoutExpired:
        verdict, exit_code, combined_output, stdout_tail = "error", None, "", f"TIMEOUT after {timeout}s"
    except Exception as e:
        verdict, exit_code, combined_output, stdout_tail = "error", None, "", str(e)
    finished_at = now_iso()
    _tree_after = _tt.read_tree_identity(cwd or VAULT_ROOT)
    _identity = _tt.bind_execution(_tree_before, _tree_after)
    if not _identity.is_bindable:
        # WARN, never invent (deb77758). The command ran and its result stands;
        # what this receipt cannot do is claim a tree it cannot substantiate, so
        # it will not satisfy the terminal. Refusing to RUN here would sit on the
        # hottest path in the studio and prevent no harm at this moment — the
        # harm is a mixed-provenance close, and that is where the refusal fires.
        print(
            f"[WARN] verification receipt for {cmd_str!r} carries NO tested_commit_sha "
            f"({_identity.state}: {_identity.detail}). The result is recorded and the "
            "work proceeds, but this receipt cannot serve as terminal evidence "
            "(0a0a6777 AC3). Cure: commit the test subject and re-run.",
            file=sys.stderr,
        )
    return {
        "command": cmd_str,
        "cwd": cwd,  # required for spot re-derivation to re-run faithfully (tropo-validate.py --thorough)
        "exit_code": exit_code,
        "output_sha256": _hashlib.sha256(combined_output.encode("utf-8", "replace")).hexdigest(),
        "started_at": started_at,
        "finished_at": finished_at,
        "runtime_version": RUNTIME_VERSION,
        "verdict": verdict,
        "stdout_tail": stdout_tail,
        **_tt.provenance_fields(_identity),
    }


def action_step_start(activation_uid: str, step_uid: str, actor: str, dry_run: bool = False,
                      deliberate: bool = False) -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    _refuse_if_policy_drifted(state, "step-start")
    decls = get_step_declarations(events)
    if step_uid not in decls:
        raise ValidationError(f"step {step_uid!r} not in activation contract")
    eligible = compute_eligible_steps(state, decls, events=events, activation_uid=activation_uid,
                                      applicability=_policy_applicability(state))
    status = state["step_status"].get(step_uid)
    # F1 step 5, Argus r4.1 recovery boundary: "identify and support the narrow
    # deliberate-execution path". A node the bound policy made not_applicable may
    # still be run on purpose. The overlay admits a node only while its RAW status
    # is declared and only behind satisfied upstream, so this is the same start
    # eligibility allowed before the exclusion was recorded. The event says it was
    # deliberate; a later real PASS outranks the policy row and a FAIL becomes a
    # known failure, through the receipt history both already read.
    deliberate_start = deliberate and status == _obligations.NOT_APPLICABLE_STATUS
    if deliberate_start:
        # Critic A (T73 review, both reproduced): a deliberate start skips
        # eligibility, so it has to carry the two gates eligibility and the
        # writer carry. The run must be active, as for every start; and no
        # package may be frozen, because the freeze closed this release's
        # evidence set (Argus Q8: candidate invalidation where required).
        if state.get("run_status") != "active":
            raise ContractError(
                f"--deliberate refused: this run is {state.get('run_status')!r}, and "
                f"a deliberate start needs an active run, as every start does.")
        from lib import release_package as _pkg_ds  # noqa: PLC0415
        _run_uid_ds = str((pr.get("frontmatter") or {}).get("uid") or "")
        if _pkg_ds.active_frozen_payload(events, _run_uid_ds) is not None:
            raise ContractError(
                f"--deliberate refused: run {_run_uid_ds} carries an active "
                f"package_frozen, and the freeze closed this release's evidence set. "
                f"The tools that superseded and re-froze a package were retired with the old release path (dev-spec f015578a82ba), "
                f"so a frozen run's evidence set cannot be reopened.")
    if deliberate and not deliberate_start:
        raise ContractError(
            f"--deliberate applies only to a step that is NOT APPLICABLE under this "
            f"release's bound claim policy; step {step_uid!r} is {status!r}. Start it "
            f"without the flag.")
    if step_uid not in eligible and not deliberate_start:
        hint = ""
        if status == _obligations.NOT_APPLICABLE_STATUS:
            hint = (" It is NOT APPLICABLE under this release's bound claim policy; "
                    "to run it anyway, on purpose, add --deliberate.")
        raise ContractError(
            f"step {step_uid!r} not eligible (status={status!r}; "
            f"deps not satisfied or already started).{hint}")
    decl = decls[step_uid]
    if dry_run:
        if decl.get("trust_level") == "approval-required" and step_uid not in state.get("pause_resumed_pending", set()):
            return _dry_run_report("step-start", f"would emit pause_started for {step_uid!r} (approval-required)")
        return _dry_run_report(
            "step-start",
            f"would emit step_started for {step_uid!r}" + (" (deliberate)" if deliberate_start else ""))
    # v1.46.0.1 fix (V48 finding 2026-05-20): approval-required steps gate on
    # pause_resumed_pending. First step-start invocation writes pause_started;
    # after pause_resumed clears the gate, the next step-start fires step_started.
    if decl.get("trust_level") == "approval-required" and step_uid not in state.get("pause_resumed_pending", set()):
        ev = make_event("pause_started", actor,
                        trace_id=activation_uid,
                        parent_span_id=find_event_span(events, "step_declared", step_uid),
                        data={"reason": "human-confirmation-required", "step": step_uid})
        append_event(run_folder, ev)
        write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
        return f"paused:{step_uid}"
    parent = find_event_span(events, "step_declared", step_uid)
    start_data = {"step_owner_role": decl.get("step_owner_role")}
    if deliberate_start:
        start_data["deliberate"] = True
        start_data["deliberate_basis"] = (
            "started on purpose although NOT APPLICABLE under the release's bound "
            "claim policy (F1 step 5, Argus r4.1)")
    ev = make_event("step_started", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent,
                    data=start_data)
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return f"started:{step_uid}"


#: The release-pipeline step that DECLARES the wait (finalize-release-history).
#: Everything that produces or freezes the package depends on it, so gating this
#: one step is sufficient and keeps the gate at the point the graph names.
RELEASE_WAIT_STEP_UID = "2e9b1db7"


def _release_leg_records(events: list[dict]) -> dict:
    """Delegates to lib/release_legs so the build reads the same answer.

    Stage 6 gave this a second reader: the package build must consult leg
    state before freezing, and if it derived its own the two could disagree —
    a package frozen against legs this engine still considered open. Moved to
    the library and delegated here rather than copied there.
    """
    from lib import release_legs as _legs

    return _legs.leg_records_from_events(events)


def _assert_release_legs_settled(activation_uid: str, pr: dict, step_uid: str,
                                 events: list[dict], state: dict | None = None) -> dict | None:
    """Refuse to complete the wait step until every REQUIRED leg has settled.

    Only fires for the declared wait step on a RELEASE run, so dev runs and
    every other step are untouched — a gate on a hot path it does not belong to
    is the cost deb77758 warns about. Returns what the wait evaluated (the
    `release_legs` record the step-complete payload carries) or None when it did
    not fire.

    F1 step 5b (design r4.1 §5): which legs are required is the run's VERIFIED
    binding's answer, read from the policy view `load_run` already derived —
    one read, no second derivation — through `release_legs.leg_answer`, the
    same function the package build asks. A run with no verified binding waits
    on both legs, exactly as before. DRIFTED never reaches here: step-complete
    refuses it first (`_refuse_if_policy_drifted`), and `leg_answer` would give
    a drifted context both legs anyway, never fewer.
    """
    if step_uid != RELEASE_WAIT_STEP_UID:
        return None
    if str((pr.get("frontmatter") or {}).get("pipeline") or "") != RELEASE_PIPELINE_ROOT_UID:
        return None

    from lib import release_legs as _legs

    run_uid = str((pr.get("frontmatter") or {}).get("uid") or "")
    context = getattr((state or {}).get("policy_view"), "context", None)
    required, binding_sha256 = _legs.leg_answer(context)
    states = _legs.assert_ready_to_freeze(run_uid, _release_leg_records(events),
                                          read_vault_entry, required=required)
    return _legs.leg_wait_record(required, states, binding_sha256=binding_sha256)


def action_step_complete(activation_uid: str, step_uid: str, artifact_links: list[str], actor: str,
                          natural_verdict: str | None = None, dry_run: bool = False,
                          execution_mode: str = "machine", evidence_ref: str = "") -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    _refuse_if_policy_drifted(state, "step-complete")
    if state["step_status"].get(step_uid) != "started":
        raise ContractError(f"step {step_uid!r} not in 'started' status (got {state['step_status'].get(step_uid)!r})")

    # AC6 WAIT-BEFORE-PACKAGE (0a0a6777). The declared wait step cannot complete
    # until both release legs have settled, and everything downstream of it
    # depends on it — so the package cannot be frozen early.
    #
    # This has a CALLER because the gate having none is the defect I shipped in
    # the very commit that fixed its twin: I wired the trigger belt into the
    # engine and left assert_ready_to_freeze as a library only the tests
    # invoked. A helper nobody calls is not a gate, however well tested.
    leg_wait = _assert_release_legs_settled(activation_uid, pr, step_uid, events, state)

    parent = find_event_span(events, "step_started", step_uid)
    data: dict = {"artifact_links": artifact_links}
    if leg_wait is not None:
        # F1 step 5b: the wait step's completion says which legs it waited on
        # and names the binding that said so (design §5; Argus Q2: "bind the
        # actual proof used into both relevant payloads").
        data["release_legs"] = leg_wait
    decls = get_step_declarations(events)
    decl = decls.get(step_uid, {})

    # Metis ruling guard (2026-08-29), placed BEFORE any journal write: evidence
    # flags on a vc:TRUE instrument step mean the caller is in the wrong lane —
    # those earn their AC7 receipt through verify-step. Refusing here leaves the
    # journal untouched ("nothing was completed" is then literally true).
    if (execution_mode in ("agent", "human") or str(evidence_ref or "").strip()) \
            and _vclass.resolve(decl):
        from lib import release_verify as _rv_vct
        if _rv_vct.instrument_for_node(step_uid) is not None:
            raise ContractError(
                f"step {step_uid!r} is a vc:true instrument: its AC7 receipt is earned "
                f"through verify-step (with the same --execution-mode/--evidence-ref "
                f"flags), not step-complete. Nothing was completed.")

    # Metis ruling (evt_823a851052454a86_00000020, built by talos-t53 2026-08-29),
    # derivation half — placed BEFORE any journal write so every evidence refusal
    # (unresolvable ref, self-signed, wrong run/package) leaves the journal
    # untouched. vc:false instrument steps never pass through verify-step, so
    # their AC7 release-verification-receipt is earned HERE from named evidence,
    # through the same cross-checks verify-step applies. Non-instrument steps
    # ignore the flags entirely (byte-for-byte unchanged); machine mode with a
    # dangling ref also derives nothing — emit only happens on a derived verdict.
    _ac7_ref = str(evidence_ref or "").strip()
    _ac7_verdict = None
    if (execution_mode in ("agent", "human") or _ac7_ref) \
            and not _vclass.resolve(decl):
        from lib import release_verify as _rv_sc
        if _rv_sc.instrument_for_node(step_uid) is not None:
            if execution_mode in ("agent", "human") and not _ac7_ref:
                raise ContractError(
                    f"--execution-mode {execution_mode} requires --evidence-ref: the "
                    f"engine consumes evidence for non-machine instruments, it does "
                    f"not produce it. A receipt claiming {execution_mode} execution "
                    f"with nothing to point at is exactly the synthesized receipt "
                    f"the harness gate refuses.")
            if _ac7_ref:
                _derived = _derive_verdict_from_evidence(
                    pr, events, actor, execution_mode, _ac7_ref)
                _ac7_verdict = _derived.get("verdict", "unknown")

    # v1.63 verification_command: for verification_class:true steps that declare a
    # verification_command, the engine RUNS the command and derives the verdict from
    # the exit code (0=pass, nonzero=fail). Agent-supplied --natural-verdict is
    # refused for these steps — the command output IS the verdict.
    # Closes the vc:true self-attestation hatch (Argus A91 2026-06-01, f0ae00bf).
    # Analogous to B4 closing the vc:false --verification-data-stdin hatch.
    verification_command = decl.get("verification_command")
    # v1.66 S1 fix (a): refuse --natural-verdict on ALL vc:true steps, not just
    # command-bearing ones. A vc:true step's verdict must come from a real source
    # (verification_command exit code, verification_receipt, or accepted human_signoff)
    # — never an agent-typed --natural-verdict. Generalizes the v1.63 command-only
    # refusal (Argus A102 ed04d931 §verdict-state-machine).
    if decl.get("verification_class") and natural_verdict is not None:
        raise ContractError(
            f"step {step_uid!r}: --natural-verdict refused for ALL vc:true steps. "
            f"Verdict must come from a real source: verification_command exit code, "
            f"verification_receipt, or accepted human_signoff. "
            f"(v1.66 S1 state-machine fix (a); ed04d931)"
        )
    if dry_run:
        # Never execute verification_command / behavior scripts under --dry-run: they
        # are arbitrary declared commands whose exit code IS the verdict for some steps,
        # but for others the "verification" command may BE the step's own executor with
        # real substrate side effects. A preview flag must not run unknown external code.
        if decl.get("verification_class") and verification_command:
            detail = f"would run verification_command {verification_command!r} and record step_completed"
        elif decl.get("verification_class"):
            detail = f"would record step_completed (natural_verdict={natural_verdict!r})"
        else:
            detail = "would record step_completed + auto-receipt verification_receipt (verification_class:false)"
        return _dry_run_report("step-complete", f"step {step_uid!r}: {detail}")
    if decl.get("verification_class") and verification_command:
        # Run the verification command; derive verdict from exit code.
        # v1.66 S1 (ed04d931): named-handle substitution + per-step verdict_cwd.
        # S1 Governed Autonomy (ef65fccd) corollary 1: the actual execution + forensic
        # shape (command/exit_code/output_sha256/started_at/finished_at/runtime_version)
        # now lives in the one shared _run_verification_command helper — this is a
        # receipt-of-execution, never an agent-suppliable value (natural_verdict from a
        # CLI caller is refused above, at the vc:true gate, before this branch is reached).
        _vc_str = str(verification_command)
        if "{" in _vc_str:
            _pr = find_pipeline_run_for(activation_uid)
            _ctx = build_run_context_uids(_pr, activation_uid) if _pr else {"activation": activation_uid}
            for _h, _v in _ctx.items():
                if _v:
                    _vc_str = _vc_str.replace("{" + _h + "}", str(_v))
        _verdict_cwd = _resolve_verdict_cwd(decl.get("verdict_cwd"))
        _exec = _run_verification_command(_vc_str, _verdict_cwd)
        cmd_verdict = _exec["verdict"]
        data["natural_verdict"] = cmd_verdict
        data["verification_command_exit_code"] = _exec["exit_code"]
        data["verification_command_stdout_tail"] = _exec["stdout_tail"]
        data["verification_receipt_forensics"] = {
            k: _exec[k] for k in ("command", "cwd", "output_sha256", "started_at",
                                   "finished_at", "runtime_version")
        }
        print(f"  [verification_command] {step_uid}: {cmd_verdict} "
              f"(exit={_exec['exit_code']})", file=sys.stderr)
        # d3a9c1f7 full fix: run behaviors_covered → per-behavior test_executed → real
        # test_aggregate with pass_count/fail_count. Replaces the degenerate total:1 emit
        # from the T13 partial fix. Two sources for behaviors_covered:
        #   (a) inline on step declaration (decl.get("behaviors_covered"))
        #   (b) triggered_test_spec document (test-pipeline path: 05d9ecc5 run-test-substrate)
        #
        # d2f8a91c fix (Talos T28, 2026-07-09): a test-pipeline activation's OWN spec
        # resolves via the reverse-resolution key `test_spec` (build_run_context_uids
        # line ~1011), not `triggered_test_spec` (only populated on the dev-pipeline's
        # forward-looking side). Querying the wrong key silently found nothing here,
        # so this always fell through to the degenerate single-command fallback below —
        # a step declared verification_class:true with a real behaviors_covered test file
        # was "passing" on a no-op `python3 -c "pass"` instead of actually running the
        # test. Caught live: mount-gate's 05d9ecc5 (activation 91c5531a) reported a fake
        # pass:1/total:1 instead of executing test_mount_gate_409ef1cc.py at all.
        _behaviors = list(decl.get("behaviors_covered") or [])
        if not _behaviors:
            _pr2 = find_pipeline_run_for(activation_uid)
            if _pr2:
                _ctx2 = build_run_context_uids(_pr2, activation_uid)
                _ts_uid = _ctx2.get("test_spec") or _ctx2.get("triggered_test_spec")
                if _ts_uid:
                    _ts_entry = read_vault_entry(_ts_uid)
                    if _ts_entry:
                        _behaviors = list(_ts_entry["frontmatter"].get("behaviors_covered") or [])
        if _behaviors:
            _behavior_results = []
            for _bi, _b in enumerate(_behaviors):
                _vmethod = _b.get("verification_method", "unknown")
                _bdesc = _b.get("behavior_description", f"behavior_{_bi + 1}")
                _bpath = str(_b.get("test_substrate_path") or "")
                if _vmethod == "machine_executable_script" and _bpath:
                    _bpath_abs = Path(_bpath) if Path(_bpath).is_absolute() else VAULT_ROOT / _bpath
                    try:
                        _bres = subprocess.run(
                            [sys.executable, str(_bpath_abs)] if _bpath_abs.suffix == ".py"
                            else [str(_bpath_abs)],
                            capture_output=True, text=True, timeout=60,
                            cwd=str(VAULT_ROOT),
                        )
                        _bverdict = "pass" if _bres.returncode == 0 else "fail"
                        _bdata = {
                            "behavior_index": _bi + 1,
                            "behavior_description": _bdesc,
                            "verification_method": _vmethod,
                            "verdict": _bverdict,
                            "exit_code": _bres.returncode,
                            "stdout_tail": (_bres.stdout or "")[-300:],
                            "stderr_tail": (_bres.stderr or "")[-200:],
                            "test_substrate_path": _bpath,
                        }
                    except subprocess.TimeoutExpired:
                        _bverdict = "error"
                        _bdata = {"behavior_index": _bi + 1, "behavior_description": _bdesc,
                                  "verification_method": _vmethod, "verdict": "error",
                                  "rationale": "subprocess timeout (60s)", "test_substrate_path": _bpath}
                    except Exception as _be:
                        _bverdict = "error"
                        _bdata = {"behavior_index": _bi + 1, "behavior_description": _bdesc,
                                  "verification_method": _vmethod, "verdict": "error",
                                  "rationale": str(_be), "test_substrate_path": _bpath}
                else:
                    # Non-machine-executable: deterministic_assertion/structural_check/
                    # agentic_review/manual_walk require agent dispatch — emit skipped.
                    _bverdict = "skipped"
                    _bdata = {
                        "behavior_index": _bi + 1,
                        "behavior_description": _bdesc,
                        "verification_method": _vmethod,
                        "verdict": "skipped",
                        "rationale": f"{_vmethod} not auto-executed by engine; requires agent dispatch",
                        "test_substrate_path": _bpath,
                    }
                _behavior_results.append({"behavior_description": _bdesc, "verdict": _bverdict})
                _te_ev = make_event("test_executed", actor, step=step_uid,
                                    trace_id=activation_uid, data=_bdata)
                append_event(run_folder, _te_ev)
                print(f"  [behavior {_bi + 1}/{len(_behaviors)}] {_bverdict}: {_bdesc[:70]}",
                      file=sys.stderr)
            _pass_count = sum(1 for r in _behavior_results if r["verdict"] == "pass")
            _fail_count = sum(1 for r in _behavior_results if r["verdict"] == "fail")
            _agg_ev = make_event("test_aggregate", actor, step=step_uid,
                                 trace_id=activation_uid,
                                 data={"pass_count": _pass_count, "fail_count": _fail_count,
                                       "total": len(_behavior_results),
                                       "verdict": "pass" if _fail_count == 0 else "fail",
                                       "behaviors": _behavior_results})
            append_event(run_folder, _agg_ev)
        else:
            # No behaviors_covered: fall back to degenerate single-command aggregate for
            # vc:true steps that have a verification_command but no behavior list.
            _agg_passed = 1 if cmd_verdict == "pass" else 0
            _agg_ev = make_event("test_aggregate", actor, step=step_uid,
                                 trace_id=activation_uid,
                                 data={"passed": _agg_passed, "total": 1,
                                       "verdict": cmd_verdict,
                                       "cmd_exit_code": data["verification_command_exit_code"]})
            append_event(run_folder, _agg_ev)
    elif decl.get("verification_class") and natural_verdict:
        data["natural_verdict"] = natural_verdict
    ev = make_event("step_completed", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent, data=data)
    append_event(run_folder, ev)

    # The produce-step verification command mints before this step_completed
    # event exists. Refresh the key from the durable post-completion record so
    # the runtime does not invalidate its own fingerprint immediately.
    if step_uid == "8654900a" and data.get("natural_verdict") == "pass":
        try:
            from lib.release_authorization import mint_key
            mint_key(activation_uid, "produce-release-folder")
        except Exception as exc:
            raise ContractError(
                f"produce-release-folder completed but post-completion key mint failed: {exc}"
            ) from exc

    # 77ec1d61 (v1.94 Stream 5), writer half of grade-through-receipt: when a
    # vc:true command-verified completion fires, the verification_receipt is
    # emitted IN THE SAME TRANSACTION — post-cutover, the receipt fold is the
    # only grantor of 'verified', so the writer must hand it the evidence the
    # old exit-code shortcut used to counterfeit. This is v1.93 manifestation
    # (c) closed at the root: a command-passed instrument step now leaves BOTH
    # the step-level receipt AND (for AC7 instrument nodes) the
    # release-verification-receipt the freeze decider counts. Machine mode
    # only — agent/human evidence routes are unchanged and mutually exclusive
    # with the command branch (evidence flags on a vc:true instrument refuse
    # earlier, at the wrong-lane guard).
    if (decl.get("verification_class") and verification_command
            and data.get("verification_command_exit_code") is not None):
        _cmd_verdict = str(data.get("natural_verdict") or "fail")
        _f = data.get("verification_receipt_forensics") or {}
        # AC11 (§352): a passing command may not claim coverage of criteria it never
        # read. This branch used to record ONE per_criterion entry — the command —
        # and stamp exit_criteria_coverage 1.0 on pass, whatever the step declared.
        # A step declaring `graph: work-chain/1 activation` therefore produced a
        # receipt asserting full coverage having evaluated none of its criteria, and
        # every downstream reader believed it. Absence would have been recoverable;
        # the false claim of coverage is what lets a broken chain ship.
        #
        # The declared criteria are now evaluated through the SAME obligation path
        # every other caller uses (`evaluate_criterion` -> `resolve_obligation`), and
        # coverage is counted from what was actually evaluated.
        _cmd_entry = {
            "criterion": f"verification_command: {verification_command}",
            "verdict": _cmd_verdict,
            "rationale": f"exit={data.get('verification_command_exit_code')}; "
                         f"stdout={data.get('verification_command_stdout_tail')}",
        }
        _declared = list(decl.get("exit_criteria") or [])
        _per_criterion = [_cmd_entry]
        if _declared:
            _ctx_cmd = build_run_context_uids(pr, activation_uid)
            _per_criterion += _evaluate_criteria_with_obligations(
                _declared, _ctx_cmd, build_snapshot(_declared, _ctx_cmd), events, state,
                decls, activation_uid, consumer_step=step_uid)
        _total = len(_per_criterion)
        _passes = sum(1 for p in _per_criterion if p.get("verdict") == "pass")
        ev_cmd_receipt = make_event(
            "verification_receipt", actor, step=step_uid,
            trace_id=activation_uid, parent_span_id=ev["span_id"],
            data=stamp_tested_tree({
                "verifier_role_resolved": "verification_command",
                "verdict": _cmd_verdict,
                "per_criterion": _per_criterion,
                "rubric_scores": {"exit_criteria_coverage": (_passes / _total) if _total else 0.0},
                "overall_rationale": f"verification_command (in-transaction, step-complete): {_cmd_verdict}",
                "forensics": {k: _f[k] for k in (
                    "command", "cwd", "output_sha256", "started_at",
                    "finished_at", "runtime_version") if k in _f},
            }, subject=f"step {step_uid!r} (verification_command)"))
        append_event(run_folder, ev_cmd_receipt)
        from lib import release_verify as _rv_cmd
        if _rv_cmd.instrument_for_node(step_uid) is not None:
            emit_release_verification_receipt(
                run_folder, pr, step_uid, actor, _cmd_verdict,
                execution_mode="machine", evidence_ref="")


    # E2 fix (v1.53): verification_class:false steps are terminal at completed.
    # Auto-emit verification_receipt verdict:pass — no separate verify-step required.
    # Option b per V52 lean: completed IS the verified state when no verification gate exists.
    if not _vclass.resolve(decl):
        # vc-conditional (v1.63 Argus A92 GO event 812): B1 (empty-criteria FAIL) gates
        # vc:true steps only. vc:false steps auto-receipt pass regardless of criteria —
        # they have no verification gate, so criteria are not a ship-condition for them.
        auto_criteria = decl.get("exit_criteria") or []
        auto_verdict = "pass"
        auto_rationale = (
            "verification_class:false — completed is terminal; auto-receipt pass."
            if not auto_criteria else
            "verification_class:false — completed is terminal; criteria declared, auto-receipt pass."
        )
        ev_receipt = make_event("verification_receipt", actor, step=step_uid,
                                trace_id=activation_uid, parent_span_id=ev["span_id"],
                                data=stamp_tested_tree({
                                    "verifier_role_resolved": "same-as-executor",
                                    "verdict": auto_verdict,
                                    "per_criterion": [],
                                    "rubric_scores": {"exit_criteria_coverage": 1.0 if auto_criteria else 0.0},
                                    "overall_rationale": auto_rationale,
                                }, subject=f"step {step_uid!r} (verification_class:false auto-receipt)"))
        append_event(run_folder, ev_receipt)
        # Metis ruling, emission half: the derived verdict (computed before any
        # writes) becomes the AC7 receipt. emit_release_verification_receipt is
        # a no-op (returns False) for non-instrument steps, so ordinary steps
        # never see a receipt either way.
        if _ac7_verdict is not None:
            emit_release_verification_receipt(
                run_folder, pr, step_uid, actor, _ac7_verdict,
                execution_mode=execution_mode, evidence_ref=_ac7_ref)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    # C.5 — Stream C auto-emission: tropo.pipeline.step_completed (v1.58)
    # Sandbox-aware + fail-loud since 7627b589 -- see _emit_pipeline_event.
    _emit_pipeline_event("tropo.pipeline.step_completed", "ephemeral",
                         {"activation_uid": activation_uid, "step_uid": step_uid})
    return f"completed:{step_uid}"


def action_reverify_step(activation_uid: str, step_uid: str, actor: str,
                         reason: str, dry_run: bool = False) -> str:
    """Re-open a VERIFIED instrument step whose receipt names an INVALIDATED candidate.

    v1.93 (argus-a161; metis-g114 ruled the shape, Mike verbatim "approved —
    build the narrow re-verify path").

    THE DEADLOCK THIS COMPLETES. AC7 binds a release-verification receipt to a
    candidate DIGEST. A rebuild supersedes the candidate, which invalidates every
    receipt on the run. But nothing could re-earn one: step-redeclare refuses a
    verified step ("that would erase a green") and verify-step requires
    'completed'. Both refusals are individually correct; composed, a rebuilt
    candidate was unfreezable forever. Discovered at the first real fire, when
    v1.93 rebuilt five times.

    WHY THIS IS COMPLETING THE DESIGN, NOT BYPASSING IT. The freeze gate already
    anticipates a SECOND receipt for the same instrument -- it accepts one that
    self-certifies via supersedes_duplicate_receipt + duplicate_reason. The
    vocabulary for re-verification shipped; only its legitimate writer was
    missing. This is that writer.

    THE NARROWNESS, which is the whole ruling:
      * ONLY a step whose status is 'verified' — or, since argus-a162 (2026-08-29),
        'skipped': a skipped instrument step re-entering verification, which is
        also the repair the B1 projection names for a skip nobody authorized.
      * ONLY an instrument node (the four AC7 instruments; anything else refuses).
      * ONLY when no receipt names the ACTIVE candidate: either the step's
        receipt(s) name candidate(s) that are NOT the active one -- the bytes it
        certified have been superseded -- or it carries NO receipt at all
        (v1.93 endgame: work that genuinely passed but was never recorded --
        emit_release_verification_receipt only fires through action_verify_step,
        and instruments run through other paths never got one). A step verified
        against the CURRENT candidate is refused untouched. NO GREEN IS EVER
        ERASED: this exists solely to (re-)earn a green that either no longer
        exists or was never recorded.
      * It re-opens ONLY. It does not verify, does not judge, and does not write
        a receipt. The operator then runs verify-step, which EXECUTES the
        verification fresh and emits the receipt through the unchanged path.
        Nothing is ever copied forward from the superseded run.
    """
    from lib import release_package as _pkg, release_verify as _rv

    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    status = state["step_status"].get(step_uid)
    if status not in ("verified", "skipped"):
        raise ContractError(
            f"step {step_uid!r} is {status!r}, not 'verified'/'skipped'. re-verify exists "
            f"only to (re-)earn a receipt — for a verified step whose candidate was "
            f"superseded or whose green was never recorded, or (argus-a162, 2026-08-29) "
            f"for a skipped instrument step re-entering verification. A step in any "
            f"other state has nothing to re-earn. Use step-start / step-complete / "
            f"verify-step for a step that has not passed yet."
        )

    instrument = _rv.instrument_for_node(step_uid)
    if instrument is None:
        raise ContractError(
            f"step {step_uid!r} is not one of the AC7 instrument nodes. Only instrument "
            f"steps carry release-verification receipts, so only they can need one "
            f"re-earned."
        )

    run_uid = str((pr.get("frontmatter") or {}).get("uid") or "")
    active = _pkg.active_candidate(events, run_uid)
    active_sha = str((active or {}).get("candidate_sha256") or "")
    if not active_sha:
        raise ContractError(
            f"run {run_uid} has no active candidate, so there are no bytes to "
            f"re-verify against. Build one first."
        )

    prior = [
        (e.get("data") or {}) for e in events
        if str(((e.get("data") or {}).get("receipt_kind")) or "") == _rv.RECEIPT_KIND
        and str(((e.get("data") or {}).get("instrument")) or "") == instrument
        and str(((e.get("data") or {}).get("release_run_uid")) or "") == run_uid
    ]
    # v1.93 endgame (argus-a162, 2026-08-29, built by talos-t53): a verified
    # instrument step with ZERO receipts on this run may now be re-opened too.
    # Only release-harness ever had a receipt emitted (emit_release_verification
    # _receipt fires only through action_verify_step, and pre-passthrough runs
    # -- validation-gate compare run directly, the cold walk -- bypassed it
    # while their work genuinely passed). Zero prior receipts is not "nothing
    # was invalidated"; it is "no green was ever RECORDED". The invariant that
    # must not move is the one below: a receipt naming the ACTIVE candidate
    # refuses untouched. No current green is ever erased either way.
    # v1.95 candidate #3 (metis-g123, 2026-09-07): count only PASSING prior
    # receipts. The guard below protects a current green from being erased; a
    # FAIL receipt is not a green, and treating it as one made a failed
    # instrument permanent — reverify refused ("this green is current" about a
    # fail) while step-redeclare refuses a verified step, so no verb could
    # re-earn it. That contradicts resolve_receipt_set's own v1.90 ruling,
    # recorded in its comments: re-running an instrument after a cure is the
    # only way a failed instrument ever passes, and the harm the rule named was
    # TWO PASSING executions with one record of why. Found live on the v1.95
    # external-test node, whose AC7 receipt read fail because its evidence
    # record carried no verdict field at step-complete time.
    if any(str(r.get("candidate_sha256") or "") == active_sha
           and str(r.get("verdict") or "") in ("pass", "passed")
           for r in prior):
        raise ContractError(
            f"step {step_uid!r} already holds a PASSING {instrument} receipt naming the ACTIVE "
            f"candidate {active_sha[:12]}. Re-verify refuses: this green is current and "
            f"re-opening it would erase a passing result about the bytes actually shipping."
        )

    superseded = sorted({str(r.get("candidate_sha256") or "")[:12] for r in prior})
    ev = make_event("step_reverify_opened", actor, step=step_uid,
                    trace_id=activation_uid,
                    data={"step_uid": step_uid,
                          "instrument": instrument,
                          "previous_status": status,
                          "superseded_candidates": superseded,
                          "active_candidate_sha256": active_sha,
                          "reason": reason,
                          "reopened_by": actor})
    if dry_run:
        return f"[dry-run] would reopen:{step_uid} ({instrument}; previous {status}; receipts named {superseded}, active {active_sha[:12]})"
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return (f"reverify_opened:{step_uid} instrument={instrument} "
            f"superseded={','.join(superseded)} active={active_sha[:12]} "
            f"-- now run step-start, step-complete, verify-step to re-earn the receipt")


def _derive_verdict_from_evidence(pr: dict, events: list, actor: str,
                                  execution_mode: str, evidence_ref: str) -> dict:
    """b3f620fc (argus-a162 spec, talos-t53 build): the evidence-passthrough
    verdict for verify-step. Mirrors the cross-checks tropo-check-harness-
    receipt.py's resolve_evidence() performs — identity, run, package — with
    the identity check genericized: the engine does not know per-instrument
    agents, so it enforces the anti-self-certification contract instead (the
    evidence must name a real executing agent OTHER than the signer).
    Instrument-exact ownership stays the machine-path checker's own check.

    Cross-check failures REFUSE (ContractError) exactly as the checker script
    does; an evidence record whose own verdict is not a pass yields an honest
    fail receipt, not a refusal — a present-but-failing instrument run is a
    real result the journal should carry."""
    ref = str(evidence_ref or "").strip()
    entry = read_vault_entry(ref)
    if entry is None:
        raise ContractError(
            f"--evidence-ref {ref!r} does not resolve to a governed vault "
            f"entry. A ref that resolves to nothing proves nothing.")
    fm = entry.get("frontmatter") or {}
    owner = str(fm.get("owner") or "")
    executed_by = str(fm.get("executed_by") or fm.get("agent") or "")
    identity = (owner or executed_by).strip()
    if not identity:
        raise ContractError(
            f"evidence {ref} names no owner/executed_by. Evidence produced by "
            f"nobody certifies nothing.")
    if identity == str(actor).strip():
        raise ContractError(
            f"evidence {ref} is owned by {identity!r} — the signer themselves. "
            f"The pass-through exists so a different instrument's work signs "
            f"the verdict; self-supplied evidence is the self-attestation "
            f"v1.62 B4 closed.")
    run_uid = str((pr.get("frontmatter") or {}).get("uid") or "")
    from lib import release_package as _pkg_ev
    active = _pkg_ev.active_candidate(events, run_uid)
    active_sha = str((active or {}).get("candidate_sha256") or "")
    if not active_sha:
        raise ContractError(
            "this run has no active candidate; an evidence receipt has to "
            "name the bytes it tested, and there are none.")
    # Both fields must be present AND equal — absence is not agreement (the
    # same shape resolve_evidence() enforces; see its A148 fix-2 note).
    for field, expected, label in (
        ("release_pipeline_run_uid", run_uid, "release run"),
        ("package_sha256", active_sha, "package"),
    ):
        recorded = str(fm.get(field) or "")
        if not recorded:
            raise ContractError(
                f"evidence {ref} names no {label}. Evidence that does not say "
                f"which {label} it covers cannot show the instrument ran "
                f"against this one; absence is not agreement.")
        if recorded != expected:
            raise ContractError(
                f"evidence {ref} records {label} {recorded[:12]} but this run "
                f"has {expected[:12]}; the two do not describe the same run.")
    ev_verdict = str(fm.get("verdict") or "").strip()
    verdict = "pass" if ev_verdict in ("pass", "pass_with_findings") else "fail"
    rationale = (f"evidence {ref}: executed_by={identity}, "
                 f"verdict={ev_verdict or '(absent)'}; run+package cross-checks "
                 f"match ({run_uid[:8]} / {active_sha[:12]})")
    return {
        "verifier_role_resolved": f"{execution_mode}-evidence",
        "verdict": verdict,
        "per_criterion": [{
            "criterion": f"evidence_ref: {ref}",
            "verdict": verdict,
            "rationale": rationale,
        }],
        "rubric_scores": {"exit_criteria_coverage": 1.0 if verdict == "pass" else 0.0},
        "overall_rationale": rationale,
        "evidence": {
            "ref": ref,
            "executed_by": identity,
            "verdict_recorded": ev_verdict,
            "release_pipeline_run_uid": run_uid,
            "package_sha256": active_sha,
        },
    }


def action_verify_step(activation_uid: str, step_uid: str, actor: str,
                       dry_run: bool = False, execution_mode: str = "machine",
                       evidence_ref: str = "", supersedes_duplicate: bool = False,
                       duplicate_reason: str = "") -> str:
    # B4 (v1.62): --verification-data-stdin self-attestation hatch removed. Criteria are
    # always engine-computed against substrate — never accepted as agent-authored prose.
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    _refuse_if_policy_drifted(state, "verify-step")
    if state["step_status"].get(step_uid) not in ("completed",):
        raise ContractError(f"step {step_uid!r} not in 'completed' status (got {state['step_status'].get(step_uid)!r})")
    decls = get_step_declarations(events)
    decl = decls.get(step_uid, {})
    parent = find_event_span(events, "step_completed", step_uid)
    if True:  # always engine-computed (self-attestation hatch removed v1.62 B4)
        # vc-conditional (v1.63 Argus A93 event 865): vc:false steps are not
        # verification-gated — verify-step auto-PASSes them, same as step_complete.
        # B1 (empty-criteria FAIL) gates vc:true steps only.
        if not decl.get("verification_class"):
            data = {
                "verifier_role_resolved": "same-as-executor",
                "verdict": "pass",
                "per_criterion": [],
                "rubric_scores": {"exit_criteria_coverage": 1.0},
                "overall_rationale": "verification_class:false — step is not verification-gated; "
                                     "verify-step auto-passes (vc-conditional, v1.63).",
            }
        else:
            # Same-as-executor: compute per-criterion verdicts against substrate snapshot
            criteria = decl.get("exit_criteria") or []
            # B1 (v1.62): empty exit_criteria → FAIL. A step without declared criteria
            # cannot be verified — it was never specified. Hollow criteria are a pre-condition
            # violation, not a pass. Closes the declarative-not-verified failure class.
            if not criteria:
                data = {
                    "verifier_role_resolved": decl.get("step_verifier_role") or "same-as-executor",
                    "verdict": "fail",
                    "per_criterion": [],
                    "rubric_scores": {"exit_criteria_coverage": 0.0},
                    "overall_rationale": "FAIL — exit_criteria is empty; step was never specified. "
                                         "Populate exit_criteria DSL before verification (v1.62 B1).",
                }
            elif dry_run and decl.get("verification_command") and not (
                execution_mode in ("agent", "human") and str(evidence_ref or "").strip()
            ):
                # DSL-only evaluate_criterion() is pure substrate reads (safe to run for
                # preview); a declared verification_command is an arbitrary external
                # script whose exit code is the verdict — never executed under --dry-run
                # (same rationale as action_step_complete). b3f620fc exception: the
                # evidence-passthrough path derives its verdict from pure reads too, so
                # a dry run CAN state what it would derive — it falls through below.
                data = {
                    "verifier_role_resolved": "verification_command",
                    "verdict": "unknown",
                    "per_criterion": [],
                    "rubric_scores": {"exit_criteria_coverage": 0.0},
                    "overall_rationale": f"[DRY-RUN] would run verification_command "
                                         f"{decl.get('verification_command')!r} — not executed under --dry-run",
                }
            else:
                # Fix (1): pass run_events so human: and aggregate: criteria can dispatch
                # Fix (2): honor verification_command on vc:true steps in verify-step
                # (Vela V56 00000662 2026-06-01 — same dispatch as action_step_complete)
                verification_command = decl.get("verification_command")
                if verification_command and execution_mode in ("agent", "human") \
                        and str(evidence_ref or "").strip():
                    # b3f620fc (argus-a162 spec, talos-t53 build): the flags choose
                    # the path — they are not receipt metadata. When an agent/human
                    # instrument names evidence, the verdict is DERIVED from that
                    # record (resolve_evidence-mirroring cross-checks) and the
                    # verification_command is not executed.
                    data = _derive_verdict_from_evidence(
                        pr, events, actor, execution_mode, evidence_ref)
                elif verification_command:
                    # v1.66 S1 (ed04d931): named-handle substitution + per-step verdict_cwd.
                    # S1 Governed Autonomy (ef65fccd) corollary 1: routes through the same
                    # shared execution helper as action_step_complete, so a re-verify here
                    # produces the identical forensic shape (spot re-derivation compares
                    # command + exit_code + output_sha256 across BOTH call sites the same way).
                    _vc_str = str(verification_command)
                    if "{" in _vc_str:
                        _ctx2 = build_run_context_uids(pr, activation_uid)
                        for _h, _v in _ctx2.items():
                            if _v:
                                _vc_str = _vc_str.replace("{" + _h + "}", str(_v))
                    _verdict_cwd2 = _resolve_verdict_cwd(decl.get("verdict_cwd"))
                    _exec = _run_verification_command(_vc_str, _verdict_cwd2)
                    cmd_verdict = _exec["verdict"]
                    per_criterion = [{
                        "criterion": f"verification_command: {verification_command}",
                        "verdict": cmd_verdict,
                        "rationale": f"exit={_exec['exit_code']}; stdout={_exec['stdout_tail']}",
                    }]
                    # AC11 (§352), SECOND SITE. verify-step's command branch carried the
                    # identical defect to step-complete's: `total = 1` with only the
                    # command in per_criterion, so a passing command stamped
                    # exit_criteria_coverage 1.0 no matter what the step declared.
                    # AC11's tests drive step-complete only, so curing that one alone
                    # would have left this one green-and-wrong — one fact, two readers,
                    # one updated (f015b0d1834b). Found by reading the sibling, not by a
                    # failing test.
                    _declared_vs = list(decl.get("exit_criteria") or [])
                    if _declared_vs:
                        _ctx_vs = build_run_context_uids(pr, activation_uid)
                        per_criterion += _evaluate_criteria_with_obligations(
                            _declared_vs, _ctx_vs, build_snapshot(_declared_vs, _ctx_vs),
                            events, state, decls, activation_uid, consumer_step=step_uid)
                    total = len(per_criterion)
                    passes = sum(1 for p in per_criterion if p.get("verdict") == "pass")
                    data = {
                        "verifier_role_resolved": "verification_command",
                        "verdict": cmd_verdict,
                        "per_criterion": per_criterion,
                        "rubric_scores": {"exit_criteria_coverage": passes / total},
                        "overall_rationale": f"verification_command: {cmd_verdict}",
                        "forensics": {
                            k: _exec[k] for k in ("command", "cwd", "output_sha256", "started_at",
                                                   "finished_at", "runtime_version")
                        },
                    }
                else:
                    ctx = build_run_context_uids(pr, activation_uid)
                    snapshot = build_snapshot(criteria, ctx)
                    per_criterion = _evaluate_criteria_with_obligations(
                        criteria, ctx, snapshot, events, state, decls,
                        activation_uid, consumer_step=step_uid,
                    )
                    # f0153d5c0e74 AC6: only pass is a pass. This roll-up began at
                    # "pass" and demoted only on error/fail, so blind or vacuous read
                    # green. The one roll-up lives in lib/verification_receipt.
                    from lib import verification_receipt as _vr
                    verdict = _vr.rollup(per_criterion)
                    total = len(per_criterion)
                    passes = sum(1 for p in per_criterion if p["verdict"] == "pass")
                    skip_carried = sum(
                        1 for p in per_criterion
                        if p.get("disposition") in (
                            _obligations.SATISFIED_BY_SKIP,
                            _obligations.WAIVED_BY_SKIP,
                        )
                    )
                    # F1 step 5 (design r4.1 §2): a criterion carried by the bound
                    # claim policy reads `pass` for control flow and is EXCLUDED from
                    # coverage, because nothing ran and nothing was examined. A step
                    # whose every criterion is policy-carried has nothing to cover and
                    # reads 1.0, and the rationale says why rather than hiding it.
                    policy_carried = sum(
                        1 for p in per_criterion
                        if p.get("disposition") == _obligations.SATISFIED_BY_POLICY
                    )
                    if policy_carried:
                        counted = total - policy_carried
                        rubric = {"exit_criteria_coverage": (
                            (passes - policy_carried) / counted if counted else 1.0)}
                    else:
                        rubric = {"exit_criteria_coverage": passes / total}
                    data = {
                        "verifier_role_resolved": decl.get("step_verifier_role") or "same-as-executor",
                        "verdict": verdict,
                        "per_criterion": per_criterion,
                        "rubric_scores": rubric,
                        "overall_rationale": (
                            f"{passes}/{total} criteria pass"
                            + (f" ({skip_carried} carried by authorized skip)" if skip_carried else "")
                            + (f" ({policy_carried} carried by claim policy, not counted "
                               f"in coverage)" if policy_carried else "")
                        ),
                    }
    if dry_run:
        return _dry_run_report(
            "verify-step",
            f"step {step_uid!r}: would emit verification_receipt "
            f"verdict={data.get('verdict', 'unknown')!r} ({data.get('overall_rationale', '')})"
        )
    # Provenance (2026-08-21, Metis G109, supersession pilot; factored into
    # stamp_tested_tree 2026-09-19, talos-t86, f015aee4cdd5). This was the ONE site
    # that stamped, and the block's own comment named the vc:false case it did not
    # reach. It is now one helper called by all five emit sites.
    data = stamp_tested_tree(data, subject=f"step {step_uid!r} (verify-step)")
    ev = make_event("verification_receipt", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent, data=data)
    append_event(run_folder, ev)
    # AC7: a Verify instrument also records the canonical release-verification
    # receipt naming the package it tested. No-op for every other step.
    # v1.93 (argus-a161): agent/human instruments must NAME the evidence they
    # consumed. The engine never synthesizes an agent receipt — an unresolvable
    # or absent ref is refused, so "agent-executed" cannot be asserted by a flag
    # alone. This is the guard that keeps the pass-through honest.
    if execution_mode in ("agent", "human"):
        _ref = str(evidence_ref or "").strip()
        if not _ref:
            raise ContractError(
                f"--execution-mode {execution_mode} requires --evidence-ref: the engine "
                f"consumes evidence for non-machine instruments, it does not produce it. "
                f"A receipt claiming {execution_mode} execution with nothing to point at "
                f"is exactly the synthesized receipt the harness gate refuses.")
        if not _evidence_ref_resolves(_ref):
            raise ContractError(
                f"--evidence-ref {_ref!r} does not resolve to vault/files/{_ref}.md. "
                f"The receipt is a claim; the evidence is the proof, and a ref that "
                f"resolves to nothing proves nothing.")
    if supersedes_duplicate and not str(duplicate_reason or "").strip():
        raise ContractError(
            "--supersedes-duplicate requires --duplicate-reason: two receipts for one "
            "instrument is exactly the ambiguity the freeze gate refuses, and a "
            "self-certification that does not say WHY certifies nothing.")
    emit_release_verification_receipt(run_folder, pr, step_uid, actor,
                                      data.get("verdict", "unknown"),
                                      execution_mode=execution_mode,
                                      evidence_ref=evidence_ref,
                                      supersedes_duplicate=supersedes_duplicate,
                                      duplicate_reason=duplicate_reason)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return data.get("verdict", "unknown")


def _prior_skip_rows(events, *, instrument: str, digest: str, run_uid: str,
                     exclude: "dict | None" = None):
    """Every `skipped` receipt this journal already holds for one instrument,
    one run and one set of bytes.

    ONE WALK, TWO CALLERS, AND NO THIRD SPELLING OF "which dict is a receipt".
    This used to be an inline loop inside `_receipt_history_decision` that
    re-implemented `release_verify._receipt_payloads`' envelope precedence (a
    bare receipt mapping, or a run.jsonl row carrying one under `data`) and
    said so in its own comment — a mirror kept honest by hand. It now calls
    that reader, so the two walks cannot disagree because there is only one.
    Everything above the precedence is plain field equality on the four fields
    that make a row about THIS decision; no verdict is interpreted here.
    """
    from lib import release_verify as _rv
    for payload, _row in _rv._receipt_payloads(events):
        if payload is exclude:
            continue
        if str(payload.get("instrument") or "") != instrument:
            continue
        if str(payload.get("candidate_sha256") or "") != digest:
            continue
        if str(payload.get("release_run_uid") or "") != run_uid:
            continue
        if str(payload.get("verdict") or "") != "skipped":
            continue
        yield payload


def _receipt_history_decision(events: list[dict], receipt: dict) -> tuple:
    """F1 §2's ONE scan of a run's receipt history. Three rules, one pass.

    §2 puts three separate sentences on the same journal, and they are answered
    here together rather than at three call sites, because three readers of one
    fact is the defect this file's own action_complete_workflow comment already
    files as the studio's recurring class:

      · "Materialize these rows once through the existing receipt writer when
        preparing freeze; retries reuse matching rows." -> `matching`, the row
        an idempotent retry must REUSE instead of appending beside.
      · "preserve any valid existing PASS for an optional instrument and write
        no policy-skip after it"
      · "An unresolved FAIL blocks automatic policy exclusion; only a verified
        cure or the existing explicit human disposition can resolve it."
        -> `blocker`, both of those, from `blocking_prior_receipt`.

    SCOPED TO `skipped`, AND THAT SCOPE IS LOAD-BEARING. A pass or fail receipt
    is never suppressed by an earlier agreeing row: action_reverify_step exists
    precisely so a cured instrument can report again, and --supersedes-duplicate
    exists so the harness's structurally-necessary second PASS can be written.
    Applying the matching-row rule to those would make both paths silently write
    nothing. §2's "retries reuse matching rows" is about materializing exclusion
    rows, and that is the only verdict this touches.

    THE BLOCKING HALF IS SCOPED TIGHTER STILL, to a claim-policy skip. A human's
    explicit excusal AFTER a failure is not blocked: §2 names it as one of the
    two things that can resolve one ("only a verified cure or the existing
    explicit human disposition"). Only the automatic exclusion is refused.

    `events` is the journal the caller already holds. Deliberately not re-read:
    the verify path already reads it here and twice more through
    write_run_state_json, and a fifth full journal read per verify on a long
    release run is a real cost for a fact already in hand.

    Returns (matching_row_or_None, blocking_row_or_None).
    """
    from lib import release_verify as _rv
    if str(receipt.get("verdict") or "") != "skipped":
        return None, None
    instrument = str(receipt.get("instrument") or "")
    digest = str(receipt.get("candidate_sha256") or "")
    run_uid = str(receipt.get("release_run_uid") or "")
    basis = str(receipt.get("skip_basis") or "").strip()

    if basis == _rv.SKIP_BASIS_CLAIM_POLICY:
        matching = _rv.matching_prior_receipt(events, receipt)
        blocker = _rv.blocking_prior_receipt(events, instrument, digest,
                                             release_run_uid=run_uid)
        #: THE TWO GUARDS USED TO FALL THROUGH EACH OTHER (S4-7).
        #:
        #: `blocking_prior_receipt`'s docstring states, as an ASSUMPTION, that a
        #: standing claim-policy row needs no block because "the policy row is a
        #: retry `matching_prior_receipt` will reuse". `matching_prior_receipt`
        #: deliberately keys on plan identity — "a row that differs only in plan
        #: identity … must not be silently treated as a repeat" — so the two
        #: disagree in exactly one state: same instrument, same run, same bytes,
        #: DIFFERENT plan pointer. Neither guard fires, and the writer appends a
        #: second NOT APPLICABLE row for one decision. Measured: two rows, exit
        #: 0, and the read side has no duplicate rule for policy rows the way it
        #: has one for two agreeing passes, so the earlier disclosure is
        #: silently orphaned and `disclosure_lines` prints only the later plan.
        #:
        #: The assumption is now CHECKED rather than stated, here, where both
        #: answers are already in hand — not by re-deriving either one. If the
        #: retry check found no match and nothing blocks, a standing policy row
        #: for these bytes can only be one that differs on plan identity, and
        #: that is a second decision about one fact, not a retry of it.
        if matching is None and blocker is None:
            blocker = next(
                (row for row in _prior_skip_rows(
                    events, instrument=instrument, digest=digest,
                    run_uid=run_uid, exclude=receipt)
                 if str(row.get("skip_basis") or "").strip()
                 == _rv.SKIP_BASIS_CLAIM_POLICY),
                None)
        return matching, blocker

    #: THE HUMAN EXCUSAL'S HALF, AND WHY IT IS NOT `matching_prior_receipt`.
    #: That helper answers claim-policy rows ONLY, and refuses the question for
    #: anything else on purpose (Argus A179, f015477b850b): §6 requires "a
    #: stronger attempt … for identical bytes/version" to be RETAINED beside the
    #: earlier one, so an execution receipt has no retry identity and asking for
    #: one handed back an old-scenario PASS as the retry of a new-scenario PASS.
    #:
    #: An authorized excusal is neither an execution nor a policy row: apply-skip
    #: is idempotent on its step event and §2 materializes one disclosure per
    #: instrument per digest, so a second apply of the SAME authorized skip must
    #: add no second row. That rule is answered here rather than in a loop back
    #: in `_write_skip_excusal_receipt`, which is what makes this the ONE scan —
    #: and it now discriminates `skip_basis`, which that loop did not. A basis
    #: blind comparison made a policy NOT APPLICABLE row and a human EXCUSED row
    #: for the same instrument and the same bytes look like the same fact, so
    #: whichever landed first suppressed the other; §2 requires both to be
    #: writable and to keep saying different things.
    #:
    #: The run uid is compared too, which the old loop did not do: evidence from
    #: another release does not transfer, and the reader says so at every gate.
    #:
    #: The walk itself is `_prior_skip_rows` — the same one the claim-policy
    #: branch above uses — so this function holds ONE traversal of the journal
    #: and not two, and the envelope precedence is read from
    #: `release_verify._receipt_payloads` rather than mirrored here.
    for payload in _prior_skip_rows(events, instrument=instrument,
                                    digest=digest, run_uid=run_uid,
                                    exclude=receipt):
        if str(payload.get("skip_basis") or "").strip() != basis:
            continue
        return payload, None
    return None, None


def _refuse_on_blocking_receipt(blocker, instrument: str, digest: str) -> None:
    """§2's blocking facts, refused in ONE place.

    Two of them are §2's own (a standing PASS, an unresolved FAIL) and share one
    wording; the third is S4-7's standing claim-policy row under a moved plan,
    worded apart because it names a different next move. All three are spelled
    HERE, so the rule still has one home and the operator one sentence per
    state.

    Both `emit_release_verification_receipt` (the door every caller must pass)
    and `action_apply_policy_skip` (so `--dry-run` diverges from a real run only
    at the write, per _dry_run_report's own contract) consult
    `_receipt_history_decision`. If each also spelled its own refusal, the rule
    would have two homes and the operator two different sentences for the same
    state — the sibling-drift class action_complete_workflow's comment already
    files. One helper, two call sites, one message.
    """
    if blocker is None:
        return
    from lib import release_verify as _rv
    #: The third blocking fact, added by S4-7 and worded apart because the
    #: operator's next move is different. A standing PASS or FAIL is about the
    #: INSTRUMENT's answer; this one is about the PLAN the exclusion derives
    #: from having moved underneath an exclusion already on the record.
    if str(blocker.get("skip_basis") or "").strip() == _rv.SKIP_BASIS_CLAIM_POLICY:
        raise ContractError(
            f"a claim-policy exclusion for {instrument} against "
            f"{str(digest)[:12]} is already on this run's record, derived from "
            f"plan {str(blocker.get('policy_plan_ref') or '(unstated)')} under "
            f"policy {str(blocker.get('policy_version') or '(unstated)')}. The "
            f"row being written names a different plan or policy, so it is a "
            f"SECOND decision about one fact, not the retry §2 lets reuse a "
            f"matching row. §2 materializes the exclusion once; two NOT "
            f"APPLICABLE rows for one instrument leave the earlier disclosure "
            f"orphaned, and no reader downstream would say so. Resolve which "
            f"lock governs this run before applying the exclusion again.")
    raise ContractError(
        f"a claim-policy exclusion for {instrument} cannot be written: this run "
        f"already holds a {str(blocker.get('verdict') or '')!r} receipt for "
        f"{instrument} against {str(digest)[:12]} "
        f"({str(blocker.get('evidence_ref') or '')}). §2: preserve any valid "
        f"existing PASS for an optional instrument and write no policy-skip "
        f"after it; an unresolved FAIL blocks automatic policy exclusion, and "
        f"only a verified cure or the existing explicit human disposition can "
        f"resolve it.")


class _DerivedPolicyRow(dict):
    """§2's claim-policy row, carrying the fact that a DERIVATION produced it.

    A plain dict of five strings is indistinguishable from five strings a
    caller typed, and that is the whole defect this type exists to remove
    (S4-4). §2 puts every claim-policy refusal inside
    `release_verify.policy_skip_row` — a selected instrument, an instrument the
    policy may never exclude, a contract that has not earned first-run
    qualification, a selection that does not survive re-derivation — and then
    says "callers never hand-append substitutes". Before this, the writer took
    the five fields as independent primitives, so a careless second caller
    could assemble a fully-formed NOT APPLICABLE exclusion for an instrument
    the ledger does not qualify and the writer would accept it: measured, and
    `validate_receipt` accepted the result, because shape is all it checks.

    The writer now accepts this type and nothing else. Dict semantics are
    untouched, so the row still compares equal to `policy_skip_row`'s answer
    and every existing reader treats it as the mapping it is.

    NOT A SECOND CHECKER. This re-derives nothing and reads nothing: it is a
    stamp applied at the one place the canonical deriver is called. A caller
    determined to forge one must now name this type in its own source, which is
    a stated, reviewable act rather than an untyped drive-by.
    """


def _derive_policy_skip_row(*args, **kwargs) -> _DerivedPolicyRow:
    """THE only way to obtain a row `emit_release_verification_receipt` accepts.

    One line, and it is `release_verify.policy_skip_row` — §2's one constructor,
    which owns every refusal. This adds no rule of its own; it records that the
    rule ran.
    """
    from lib import release_verify as _rv
    return _DerivedPolicyRow(_rv.policy_skip_row(*args, **kwargs))


#: F1 §6 / step 13: the fields an ADOPTION carries beside the closed receipt schema,
#: additive exactly as skip_basis and supersedes_duplicate_receipt are. `origin` says
#: this row attests EARLIER candidate-only execution; the closed fields keep the
#: ORIGINAL executor and times ("preserving original executor, timestamps,
#: candidate-only origin and the actual binding actor"); attested_by/attested_at are
#: the binding actor's mark; attempt_id and candidate_attempt_ref name the retained
#: artifact and its registered hash so every reader can re-check the same bytes.
ADOPTION_ORIGIN = "candidate-only"
ADOPTION_REQUIRED_FIELDS = ("executor", "started_at", "completed_at", "attempt_id",
                            "evidence_dir", "record_sha256", "execution", "adoption_evidence")


def _apply_attestation(receipt: dict, attestation: dict, actor: str, now: str) -> None:
    """Turn the writer's fresh receipt into an ATTESTATION of earlier execution.

    The receipt keeps its closed schema; what changes is WHOSE execution it records:
    `executor_or_attester` becomes the original executor and `started_at` /
    `completed_at` the original times, because §6 forbids rewriting evidence to claim
    the run existed earlier — and a receipt stamped with the adopter's name and clock
    would be exactly that rewrite. The binding actor is recorded separately.
    """
    if not isinstance(attestation, dict):
        raise ContractError(f"attestation must be a mapping, got {type(attestation).__name__}")
    missing = [key for key in ADOPTION_REQUIRED_FIELDS if not str(attestation.get(key) or "").strip()]
    if missing:
        raise ContractError(
            f"an adoption attestation must carry {', '.join(ADOPTION_REQUIRED_FIELDS)}; missing "
            f"{', '.join(missing)}. §6: the receipt preserves the original executor and timestamps and "
            f"names the candidate-only origin — an attestation without them is a fresh claim in disguise.")
    receipt["executor_or_attester"] = str(attestation["executor"]).strip()
    receipt["started_at"] = str(attestation["started_at"]).strip()
    receipt["completed_at"] = str(attestation["completed_at"]).strip()
    receipt["origin"] = ADOPTION_ORIGIN
    receipt["attested_by"] = str(attestation.get("attested_by") or actor)
    receipt["attested_at"] = str(attestation.get("attested_at") or now)
    receipt["attempt_id"] = str(attestation["attempt_id"]).strip()
    receipt["execution"] = attestation["execution"]
    receipt["adoption_evidence"] = attestation["adoption_evidence"]
    receipt["candidate_attempt_ref"] = {
        "attempt_id": receipt["attempt_id"],
        "evidence_dir": str(attestation["evidence_dir"]).strip(),
        "record_sha256": str(attestation["record_sha256"]).strip(),
    }


def emit_release_verification_receipt(run_folder, pr: dict, step_uid: str,
                                      actor: str, verdict: str,
                                      execution_mode: str = "machine",
                                      evidence_ref: str = "",
                                      supersedes_duplicate: bool = False,
                                      duplicate_reason: str = "",
                                      authorized_by: str = "",
                                      *,
                                      policy_row: "dict | None" = None,
                                      scenario_version: str = "",
                                      attestation: "dict | None" = None) -> bool:
    """Write the one canonical AC7 receipt when a Verify instrument completes.

    `verdict="skipped"` + `authorized_by` writes the founder's EXCUSAL for an
    instrument that did not run (action_apply_skip is the only caller of that
    shape). It is still this one writer: a skip is a receipt with a different
    verdict, not a second vocabulary. Mike-ruled 2026-09-09.

    F1 §2 (f01534a55e2b), the second kind of skip: "The runtime writer in
    9e7003b1.py must accept and validate the optional policy fields and check
    for a matching prior row before append; callers never hand-append
    substitutes." `policy_row` is those optional fields, and
    `_receipt_history_decision` immediately below the candidate binding is that
    check. Both new parameters are KEYWORD-ONLY AND DEFAULTED, so the three
    existing call sites (action_step_complete's two branches and
    action_verify_step) and the excusal path are byte-for-byte unchanged: a
    receipt with no policy row gains no key, and the emitted dict is the same
    dict it was.

    The policy fields are never assembled here from parts, AND THE WRITER NOW
    REFUSES A CALLER THAT ASSEMBLED THEM ELSEWHERE (S4-4). §2 fixes the shape
    of a claim-policy exclusion and `release_verify.policy_skip_row` is its one
    constructor — it re-derives the selection, checks §2's qualification clause
    and composes `evidence_ref`. This used to arrive as five independent string
    keywords, which made "the constructor's answer" and "five strings somebody
    typed" the same thing to this function: a forged NOT APPLICABLE exclusion
    for an unqualified instrument was written and accepted, measured, because
    `validate_receipt` checks shape and not provenance. `policy_row` must now
    be a `_DerivedPolicyRow`, which only `_derive_policy_skip_row` produces and
    which only the canonical deriver can fill. This function owns exactly what
    it has always owned: the instrument, the run, the active candidate's bytes,
    the disclosure stamp, validation and the append — and it no longer accepts
    a policy claim on trust.

    A148 addendum 26 item 3: the receipt VOCABULARY existed and nothing in
    production emitted one, so "four instruments passed against this package"
    was a shape with no producer. The Publish gate would have read an empty set
    forever.

    Only fires for the four declared instrument nodes on a release run. Every
    other step and every dev run is untouched — a gate on a hot path it does
    not belong to is a cost with no matching harm.

    v1.91 S2 (3fb41c99), Argus A155's ruling parts 2/3: binds the ACTIVE
    CANDIDATE, not an active freeze. Verify runs before a freeze can exist
    under the post-split design (freeze requires four passing receipts,
    which requires verify to have already run) — the old
    active_frozen_payload precondition made this function unreachable by
    construction on every real release since the split, confirmed by
    checking the historical record: every real release-verification-receipt
    predates 3fb41c99. No guarantee is lost: the freeze gate re-hashes the
    candidate and requires every receipt to bind that hash before it will
    freeze, so the evidence-to-freeze weld is enforced there, where it can
    be true.

    Returns True when a receipt was written, False when nothing applied — which
    now includes F1 §2's idempotent retry: a matching prior row already records
    this exact fact, so the journal is left exactly as it was.
    """
    from lib import release_package as _pkg, release_verify as _rv

    #: §2's provenance gate, answered BEFORE any other work: a caller holding a
    #: hand-assembled policy claim is refused whether or not the rest of the
    #: preconditions would have passed.
    if policy_row is not None and not isinstance(policy_row, _DerivedPolicyRow):
        raise ContractError(
            f"a claim-policy exclusion was offered as a "
            f"{type(policy_row).__name__} this writer did not derive. §2: "
            f"callers never hand-append substitutes — the row comes from "
            f"`_derive_policy_skip_row` (release_verify.policy_skip_row), which "
            f"is where the selection is re-derived and §2's qualification "
            f"clause is checked. Five fields that merely look right are not a "
            f"policy decision.")

    instrument = _rv.instrument_for_node(step_uid)
    if instrument is None:
        return False
    fm = pr.get("frontmatter") or {}
    if str(fm.get("pipeline") or "") != RELEASE_PIPELINE_ROOT_UID:
        return False

    events = read_events(run_folder)
    run_uid = str(fm.get("uid") or "")
    active = _pkg.active_candidate(events, run_uid)
    if not active or not str(active.get("candidate_sha256") or ""):
        raise ContractError(
            f"step {step_uid} is the {instrument} instrument but this run has "
            f"no active candidate. A verification receipt has to name the "
            f"bytes it tested, and there are none yet."
        )

    # Completing the receipt-check node records a genuine gate execution,
    # not a second execution of the already attested harness scenario.
    if (instrument == 'release-harness' and attestation is None and not supersedes_duplicate
            and str(verdict) in ('pass', 'passed') and execution_mode == 'machine'
            and not evidence_ref and any((e.get('data') or {}).get('origin') == ADOPTION_ORIGIN
                and (e.get('data') or {}).get('instrument') == instrument
                and (e.get('data') or {}).get('release_run_uid') == run_uid
                and (e.get('data') or {}).get('candidate_sha256') == active['candidate_sha256']
                for e in events)):
        checker = _load_tool_module('_existing_adoption_gate', 'tropo-check-harness-receipt.py')
        try:
            prior = checker.find_harness_receipt(events, run_uid, active['candidate_sha256'])
            checker.resolve_evidence(prior, read_vault_entry)
        except checker.HarnessEvidenceRefusal as exc:
            raise ContractError(f'existing adopted execution cannot be preserved: {exc}') from exc
        return False

    now = now_iso()
    receipt = {
        "receipt_kind": _rv.RECEIPT_KIND,
        "instrument": instrument,
        "release_run_uid": run_uid,
        "candidate_sha256": str(active["candidate_sha256"]),
        "verdict": ("pass" if str(verdict) in ("pass", "passed")
                    else "skipped" if str(verdict) == "skipped" else "fail"),
        "executor_or_attester": actor,
        "execution_mode": execution_mode,
        **({"authorized_by": str(authorized_by)} if str(verdict) == "skipped" else {}),
        **({"supersedes_duplicate_receipt": True,
            "duplicate_reason": str(duplicate_reason)} if supersedes_duplicate else {}),
        "evidence_ref": evidence_ref or f"{step_uid}@{now}",
        "started_at": now,
        "completed_at": now,
    }
    #: F1 §2's optional policy fields, additive exactly as
    #: release_verify.Receipt.as_dict already spells them: present only on a
    #: claim-policy exclusion, absent (not empty) on every other receipt, so a
    #: pre-F1 row's bytes are unchanged.
    if policy_row is not None and str(policy_row.get("skip_basis") or "").strip():
        receipt["skip_basis"] = str(policy_row.get("skip_basis") or "").strip()
        receipt["policy_plan_ref"] = str(policy_row.get("policy_plan_ref") or "").strip()
        receipt["policy_version"] = str(policy_row.get("policy_version") or "").strip()
        if str(policy_row.get("excluded_contract_version") or "").strip():
            receipt["excluded_contract_version"] = str(
                policy_row.get("excluded_contract_version") or "").strip()
        if str(policy_row.get("message") or "").strip():
            receipt["message"] = str(policy_row.get("message"))
    if str(scenario_version or "").strip():
        receipt["scenario_version"] = str(scenario_version).strip()
    #: F1 §6 / step 13: an adoption is this same receipt, attesting earlier
    #: candidate-only execution. Only action_adopt_candidate_evidence passes one,
    #: after the complete scenario checker and the independence rules; the writer
    #: itself only insists the attestation is whole and applies it. A pass receipt
    #: with no attestation is byte-for-byte what it was.
    if attestation is not None:
        if str(verdict) not in ("pass", "passed"):
            raise ContractError("an adoption attests a PASS; there is no adopted failure or excusal (§6)")
        _apply_attestation(receipt, attestation, actor, now)

    #: §2's "check for a matching prior row before append", and the two
    #: precedence rules that share the same scan. ONE pass over the events
    #: already in hand — see _receipt_history_decision for why all three live
    #: together and why the scan touches only `skipped`.
    matching, blocker = _receipt_history_decision(events, receipt)
    #: THE BLOCKING RULE IS ANSWERED FIRST, and in the same order at the other
    #: call site (action_apply_policy_skip), because two doors that disagree
    #: about one state are how one fact comes to have two answers. Neither order
    #: writes anything; what differs is what the operator is told. A run that
    #: holds an unresolved FAIL beneath an already-materialized exclusion is a
    #: state somebody has to see, and "already skipped, nothing appended" hides
    #: it behind a cheerful no-op.
    _refuse_on_blocking_receipt(blocker, instrument, str(active["candidate_sha256"]))
    if matching is not None:
        return False
    _rv.validate_receipt(receipt)
    if attestation is not None:
        checker = _load_tool_module('_adoption_append_check', 'tropo-check-harness-receipt.py')
        try:
            standing = checker.find_harness_receipt(events + [{'data': receipt}], run_uid, active['candidate_sha256'])
            if standing.get('evidence_ref') != receipt['evidence_ref']:
                raise checker.HarnessEvidenceRefusal('earlier execution cannot replace the current receipt disposition')
            checker.resolve_evidence(receipt, read_vault_entry)
        except checker.HarnessEvidenceRefusal as exc:
            raise ContractError(f'adoption changed before receipt append: {exc}') from exc
        if _pkg.active_frozen_payload(read_events(run_folder), run_uid) is not None:
            raise ContractError('package froze before adoption receipt append; preparation retained for recovery')
    append_event(run_folder, make_event(
        _rv.RECEIPT_KIND, actor, step=step_uid,
        data=receipt, trace_id=run_uid))
    return True


def action_step_fail(activation_uid: str, step_uid: str, actor: str, failure_phase: str,
                     failure_class: str, disposition: str, error_detail: str,
                     retry_count: int = 0, dry_run: bool = False) -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    parent = find_event_span(events, "step_started", step_uid)
    data = {
        "failure_phase": failure_phase,
        "failure_class": failure_class,
        "disposition": disposition,
        "retry_count": retry_count,
        "error_detail": error_detail,
    }
    if dry_run:
        return _dry_run_report("step-fail", f"would emit step_failed for {step_uid!r} (disposition={disposition!r})")
    ev = make_event("step_failed", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent, data=data)
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return f"failed:{step_uid}:{disposition}"


def _redeclare_scan_active(events, step, upto, candidate) -> bool:
    """Is `candidate` a completion/receipt that still counts against `step`?

    Only events since the step was most recently RESET count. A
    tropo.release.package_superseded (or a fresh step_declared) invalidates a
    step back to 'declared' WITHOUT clearing its history, so scanning the whole
    history permanently un-redeclares any step that ever completed -- reopening,
    for that step, the exact wedge this action exists to close.

    HONEST BOUND, correcting this docstring's first version: two verifiers
    proved that re-wedge on HAND-CONSTRUCTED event shapes, not engine-produced
    ones. A third checked the producer and found that
    release_package.package_superseded_payload() never writes invalidated_steps
    at all, and step_declared is emitted only in the bootstrap loop before any
    step runs. So on every journal this studio currently produces, reset_at is
    the bootstrap index and this scoping changes no verdict. It is defence
    against a payload shape the engine could emit, not one it does emit -- and
    saying otherwise is the same overstatement this file has now produced twice.
    That dead invalidated_steps handler in derive_state is itself worth a
    ruling: if supersession is meant to invalidate steps, it currently does not.
    """
    reset_at = -1
    for j, e in enumerate(events[:upto]):
        et = e.get("event")
        if et == "step_declared" and (e.get("data") or {}).get("step_id") == step:
            reset_at = j
        elif et in ("step_reverify_opened", "step_reopened") and e.get("step") == step:
            # v1.95 candidate #3 (metis-g123, 2026-09-06 16:38Z): reverify-step
            # legitimately returned 4262d5fa to 'declared' (its receipt named
            # the retired candidate); the re-drive refused on a studio-side
            # finding and left it 'started'; step-redeclare then refused because
            # the 13:10Z completion and receipt from the retired candidate still
            # counted -- neither reset verb was a reset HERE. Both are: they are
            # the engine's own ruled returns to 'declared', and only rows after
            # the latest one count. Same for the reopen verb on the produce step.
            reset_at = j
        elif et == "tropo.release.package_superseded":
            _inv = (e.get("data") or {}).get("invalidated_steps") or []
            # A STRING here is not a list of one uid: `step in "f9365ede"` is
            # substring containment, which silently reset the scan while
            # derive_state (iterating the same value character by character)
            # reset nothing. Require a real sequence in both readers.
            if isinstance(_inv, (list, tuple, set)) and step in _inv:
                reset_at = j
    for j, e in enumerate(events[:upto]):
        if e is candidate:
            return j > reset_at
    return True


def action_step_redeclare(activation_uid: str, step_uid: str, actor: str,
                          reason: str, failed_invocation: str,
                          dry_run: bool = False) -> str:
    """Return a STARTED step to DECLARED so its run can proceed.

    3d8d4351 §5 DOCSTRING NARROWING: the redeclare wedge is counted by the
    state fold, but NO scorecard reader consumes it — a release can wedge a
    step and the scorecard reports nothing. That is the true remaining gap;
    this function's docstring previously implied the mechanism was fully
    observed. The friction counter below surfaces the count at emit time so
    the gap is at least VISIBLE per-run.

    THE GAP THIS CLOSES (argus-a160, 2026-08-27, found by wedging a live
    release): a step whose executor fails AFTER step-start has no way back.
    step-start refuses (`status='started'` is not eligible), step-fail moves it
    to `failed` which is equally ineligible, and the only replay path to
    `declared` was `tropo.release.package_superseded` -- a mechanism built for a
    superseded package, whose use here would write a false candidate story into
    the journal. So one argparse error in one executor permanently wedged run
    d445af8b, and would wedge any run at any of its remaining steps.

    Ruled by metis-g113 as release owner over two alternatives she refused in
    writing: package_superseded (wrong mechanism, the exact drift class this
    cycle prosecutes) and abandon-and-restart (raises the principal's gesture
    ledger, re-points live legs, resets the ignition clock mid-measurement, and
    treats an ENGINE GAP as run-specific bad luck).

    GUARDRAIL 1 -- structurally incapable of erasing a green. Re-declaring is
    permitted ONLY from `started`, and ONLY when the step's own event history
    carries no completion and no receipt. It cannot convert a failure into a
    fresh start either: `failed` is not an accepted prior state, so a step that
    was honestly failed stays failed and its disposition stands.

    GUARDRAIL 2 -- the wedge stays on the record. A `step_redeclared` event is
    journaled carrying the reason, the actor, the previous status and the failed
    invocation. Re-declaring is a COST, and a mechanism that let a run quietly
    forget having been stuck would under-report exactly what this release exists
    to measure.

    HONEST GAP, do not delete this until it is closed: NOTHING READS THIS EVENT.
    An earlier version of this docstring claimed "the scorecard's friction tally
    reads it"; three independent verifiers grepped the corpus and found zero
    readers outside this file. The release scorecard schema is
    additionalProperties:false over ten fixed keys with no friction metric. So
    the wedge is journaled and does not yet COUNT. That is a writer with no
    reader -- the exact inverse of the leg_attested defect found the same day,
    and the same sibling-drift family. Filed for v1.94 with the scorecard work;
    stated here rather than implied, because a docstring asserting a consumer
    that does not exist is how the next reviewer gets misled.
    """
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)

    status = state["step_status"].get(step_uid)
    if status is None:
        raise ContractError(
            f"step {step_uid!r} is not in this run; nothing to re-declare")
    if status != "started":
        raise ContractError(
            f"step {step_uid!r} is {status!r}, not 'started'. re-declare exists "
            f"for a step whose executor failed AFTER step-start and left it "
            f"open. It deliberately does not accept 'failed' (that disposition "
            f"stands), 'completed'/'verified' (that would erase a green), or "
            f"'declared' (already runnable)")

    blocking = [
        ev for ev in events
        if ev.get("step") == step_uid
        and ev.get("event") in ("step_completed", "verification_receipt")
        and _redeclare_scan_active(events, step_uid, len(events), ev)
    ]
    if blocking:
        raise ContractError(
            f"step {step_uid!r} carries {len(blocking)} completion/receipt "
            f"event(s); refusing to re-declare. A step that produced a verdict "
            f"is not wedged, and re-declaring it would erase that verdict")

    # GUARDRAIL 2, content half. argparse requires the FLAGS; it does not
    # require them to say anything. Empty and whitespace-only values passed
    # every guard and were written verbatim into the journal, producing exactly
    # the artifact G2 exists to prevent: a wedge on the record with no recorded
    # cause. Checked BEFORE the dry-run return so a dry run fails the same way a
    # real one does. (Verifier 4, proved by real emission.)
    if not (reason or "").strip():
        raise ContractError(
            "--reason must say something; a wedge recorded with no cause is the "
            "artifact guardrail 2 exists to prevent")
    if not (failed_invocation or "").strip():
        raise ContractError(
            "--failed-invocation must name what was invoked and how it failed; "
            "without it the wedge is not auditable")
    # Same discipline for the actor (Argus A160 + T52 recommendation, T53):
    # argparse requires the FLAG for this action; direct API callers bypass
    # argparse, so the action refuses an empty/whitespace actor here too.
    if not (actor or "").strip():
        raise ContractError(
            "--actor must name who is re-declaring; an unattributed wedge "
            "record under-reports exactly what this mechanism exists to measure")

    if dry_run:
        return _dry_run_report(
            "step-redeclare",
            f"would emit step_redeclared for {step_uid!r} "
            f"(status {status!r} -> 'declared'; reason={reason!r})")

    # 3d8d4351 §5: the friction counter. Counted at emit, from the same
    # events list the fold reads — the Nth redeclare of THIS run, surfaced so
    # the unscored gap is visible per-run instead of invisible everywhere.
    _friction = sum(1 for e in events
                    if e.get("event") == "step_redeclared") + 1
    parent = find_event_span(events, "step_started", step_uid)
    ev = make_event("step_redeclared", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent,
                    data={
                        "step_id": step_uid,
                        "previous_status": status,
                        "redeclare_friction_count": _friction,
                        "reason": reason,
                        "failed_invocation": failed_invocation,
                        "redeclared_by": actor,
                    })
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"],
                         derive_state(read_events(run_folder)), activation_uid)
    return f"redeclared:{step_uid}"


PRODUCE_STEP_UID = "8654900a"  # produce-release-folder: the mint+build step


def _last_candidate_invalidation(events: list[dict]) -> dict | None:
    """The newest tropo.release.candidate_invalidated row, or None."""
    last = None
    for ev in events:
        if ev.get("event") == "tropo.release.candidate_invalidated":
            last = ev
    return last


def action_reopen_step(activation_uid: str, step_uid: str, actor: str,
                       reason: str, dry_run: bool = False) -> str:
    """Return the produce step (mint+build, 8654900a) to DECLARED after the run's
    sealed candidate was INVALIDATED on the record -- the narrow verb.

    THE GAP THIS CLOSES (metis-g123, v1.95 candidate #3, 2026-09-06): a run
    whose candidate sealed at the candidate phase and was then blocked by a
    walker (Mike ruling: cure and cut #3) could not rebuild through the ruled
    path. The produce step reads 'verified'; step-redeclare refuses (not
    'started'); reverify-step refuses (not an AC7 instrument node); the
    standalone build is the rehearsal door and refuses at Step 0.4; the runner
    skips terminal steps. v1.93 and v1.94 rebuilt through the standalone door,
    so the runner path had never rebuilt after a seal -- declared-but-not-wired,
    the family. Ruled by the driver: the narrow verb, not a superseding run.

    GUARDRAILS, each a refusal by name:
      * ONLY the produce step. Any other step refuses: this verb exists for one
        step whose verdict is a candidate, and a candidate can be invalidated.
      * ONLY from 'verified' or 'completed' -- there is a green to reopen. A
        'started' step is step-redeclare's case; 'declared' is already runnable.
      * ONLY when the run has NO active candidate: release_package.active_candidate
        must be None, i.e. the sealed one was retired on the record by a
        tropo.release.candidate_invalidated row. The tool that wrote that row by
        hand (`--candidate-only --invalidate-candidate`) was retired with the old
        release path (dev-spec f015578a82ba); a live candidate refuses and says
        so. Invalidating is Mike's ruling on the record; this verb reads it.
      * The invalidation row must be NEWER than the step's most recent
        completion: an old invalidation cannot reopen a later green.
    No green is erased: the completion and receipt rows stand; the reopen row
    stands beside them carrying the previous status, the reason, the retired
    candidate digest and the actor. The replay (derive_state) applies the same
    candidate check, so a hand-authored step_reopened over a live candidate
    leaves the step 'verified'.
    """
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    if step_uid != PRODUCE_STEP_UID:
        raise ContractError(
            f"step {step_uid!r} is not the produce step ({PRODUCE_STEP_UID}); reopen-step "
            f"exists for the mint+build step whose verdict is a candidate. Other steps "
            f"have step-redeclare (wedged after start) or reverify-step (instrument nodes)")
    status = state["step_status"].get(step_uid)
    if status is None:
        raise ContractError(f"step {step_uid!r} is not in this run; nothing to reopen")
    if status not in ("verified", "completed"):
        raise ContractError(
            f"step {step_uid!r} is {status!r}, not 'verified'/'completed'. reopen-step "
            f"exists for a green whose candidate was invalidated; 'started' is "
            f"step-redeclare's case and 'declared' is already runnable")
    from lib import release_package as _pkg
    run_uid = str(pr["frontmatter"].get("uid") or "")
    try:
        live = _pkg.active_candidate(events, run_uid)
    except _pkg.PackageRefusal as exc:
        raise ContractError(f"candidate axis ambiguous; refusing to reopen: {exc}")
    if live is not None:
        raise ContractError(
            f"run {run_uid} still has an active candidate "
            f"{str(live.get('candidate_sha256') or '')[:12]}; reopen-step refuses while a "
            f"candidate is live. The tool that retired a candidate on the record "
            f"(--invalidate-candidate) was retired with the old release path "
            f"(dev-spec f015578a82ba); this verb is kept for historical runs.")
    invalidation = _last_candidate_invalidation(events)
    if invalidation is None:
        raise ContractError(
            f"run {run_uid} has no tropo.release.candidate_invalidated row; a produce "
            f"step is reopened only after its candidate was retired on the record")
    last_done = max((i for i, ev in enumerate(events)
                     if ev.get("step") == step_uid
                     and ev.get("event") in ("step_completed", "verification_receipt")),
                    default=-1)
    if events.index(invalidation) < last_done:
        raise ContractError(
            f"the newest candidate invalidation predates step {step_uid!r}'s latest "
            f"completion; an old invalidation cannot reopen a later green")
    if not (reason or "").strip():
        raise ContractError("--reason must say something; a reopen with no cause is not a record")
    if not (actor or "").strip():
        raise ContractError("--actor must name who is reopening")
    retired = str((invalidation.get("data") or {}).get("candidate_sha256") or "")
    if dry_run:
        return _dry_run_report(
            "reopen-step",
            f"would emit step_reopened for {step_uid!r} (status {status!r} -> 'declared'; "
            f"retired candidate {retired[:12]}; reason={reason!r})")
    parent = find_event_span(events, "step_started", step_uid)
    ev = make_event("step_reopened", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent,
                    data={
                        "step_id": step_uid,
                        "previous_status": status,
                        "reason": reason,
                        "invalidated_candidate_sha256": retired,
                        "reopened_by": actor,
                    })
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"],
                         derive_state(read_events(run_folder)), activation_uid)
    return f"reopened:{step_uid}"


def action_skip_request(activation_uid: str, step_uid: str, actor: str, reason: str,
                         dry_run: bool = False) -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    parent = (find_event_span(events, "step_started", step_uid)
              or find_event_span(events, "step_declared", step_uid))
    if dry_run:
        return _dry_run_report("skip-request", f"would emit skip_request for {step_uid!r} (reason={reason!r})")
    ev = make_event("skip_request", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent,
                    data={"step_id": step_uid, "requested_by": actor, "reason": reason})
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return f"skip_requested:{step_uid}"


def action_authorize_skip(activation_uid: str, step_uid: str, authorized_by: str,
                          conditions: str, actor: str, dry_run: bool = False) -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    # Principal identity (d7db77d8): 8-hex UIDs must resolve to principal/human;
    # non-UID labels remain accepted when non-empty (historical runs used labels).
    if not (authorized_by or "").strip():
        raise SkipAuthError("authorized_by is required")
    if re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", str(authorized_by).strip()):  # accepts-both
        authorizer = read_vault_entry(authorized_by)
        if authorizer is None:
            raise SkipAuthError(
                f"authorized_by {authorized_by!r} does not resolve to a vault entry"
            )
        atype = authorizer["frontmatter"].get("type")
        if atype not in ("principal", "human"):
            raise SkipAuthError(
                f"authorized_by {authorized_by!r} resolves to type:{atype!r}, "
                f"not type:principal (or type:human at v1.47.0+)"
            )
    parent = find_event_span(events, "skip_request", step_uid)
    if parent is None:
        raise SkipAuthError(
            f"no prior skip_request for step {step_uid!r} — "
            "authorization requires an ordered request span (d7db77d8)"
        )
    if dry_run:
        return _dry_run_report("authorize-skip",
                                f"would emit skip_authorization for {step_uid!r} (authorized_by={authorized_by!r})")
    ev = make_event("skip_authorization", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent,
                    data={"step_id": step_uid, "authorized_by": authorized_by, "conditions": conditions})
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return f"skip_authorized:{step_uid}"


def action_apply_skip(activation_uid: str, step_uid: str, actor: str, dry_run: bool = False) -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    decls = get_step_declarations(events)
    replay = _obligations.build_activation_replay_index(events, decls, activation_uid)
    try:
        auth_span = _obligations.require_ordered_skip_chain(replay, step_uid)
    except ValueError as e:
        raise SkipAuthError(str(e)) from e
    #: THE FREEZE CLOSES THE EVIDENCE SET (S4-5), here too. This writer was the
    #: one door that could still move a release run's receipts under a live
    #: freeze (found by the B1 v2 recovery critic, 2026-09-13, once the
    #: projection began naming `apply-skip` as the re-record for rebuilt bytes).
    #: Same reader, same answer as apply-policy-skip's guard; raised before the
    #: dry-run report so --dry-run refuses where a real run refuses.
    from lib import release_package as _pkg, release_verify as _rv  # noqa: PLC0415
    _run_uid = str((pr.get("frontmatter") or {}).get("uid") or "")
    if str((pr.get("frontmatter") or {}).get("pipeline") or "") == RELEASE_PIPELINE_ROOT_UID:
        frozen = _pkg.active_frozen_payload(events, _run_uid)
        if frozen is not None and _rv.instrument_for_node(step_uid) is not None:
            raise ContractError(
                f"run {_run_uid} already carries an active package_frozen "
                f"({str(frozen.get('package_sha256') or '')[:12]}), and the freeze "
                f"is what closed this release's evidence set. An excusal receipt "
                f"appended now would disclose a row the freeze never saw. The tools "
                f"that superseded and re-froze a package were retired with the old "
                f"release path (dev-spec f015578a82ba), so a frozen run's evidence "
                f"set cannot be reopened.")
    if dry_run:
        return _dry_run_report("apply-skip", f"would emit step_skipped for {step_uid!r}")
    # Idempotent on the step event: a step already skipped under this chain is
    # not skipped twice. What may still be missing is the excusal RECEIPT
    # below — the case on the v1.96 run, where the skip landed before the
    # receipt existed as a shape (metis-g128, 2026-09-09).
    already = str((state.get("step_status") or {}).get(step_uid) or "") == "skipped"
    if not already:
        ev = make_event("step_skipped", actor, step=step_uid,
                        trace_id=activation_uid, parent_span_id=auth_span,
                        data={"disposition": "skip_with_authorization",
                              "skip_authorization_span_id": auth_span})
        append_event(run_folder, ev)
    excusal = _write_skip_excusal_receipt(run_folder, pr, step_uid, actor, auth_span)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    head = f"already_skipped:{step_uid}" if already else f"skipped:{step_uid}"
    return head + (f" {excusal}" if excusal else "")


def _write_skip_excusal_receipt(run_folder, pr: dict, step_uid: str, actor: str,
                                auth_span: str) -> str:
    """An authorized skip of an AC7 instrument is a receipt with verdict skipped.

    Mike-ruled 2026-09-09 ("We need that flexibility. I like the warn loudly
    and document as part of the process. I should be warned."). Before this,
    the runtime honored an authorized skip for step dependencies while the
    freeze and the fire counted receipts and refused on three: the skip path
    existed and led to a wall. The excusal now lives in the ONE receipt set
    every reader already resolves, so no reader needs a second source of
    truth. Non-instrument steps and non-release runs write nothing, exactly
    as emit_release_verification_receipt already decides. Returns the loud
    line for the caller's output, or "" when nothing applied.
    """
    from lib import release_package as _pkg, release_verify as _rv
    instrument = _rv.instrument_for_node(step_uid)
    if instrument is None:
        return ""
    fm = pr.get("frontmatter") or {}
    if str(fm.get("pipeline") or "") != RELEASE_PIPELINE_ROOT_UID:
        return ""
    events = read_events(run_folder)
    auth = next((e for e in events
                 if e.get("event") == "skip_authorization" and e.get("span_id") == auth_span), None)
    authorized_by = str(((auth or {}).get("data") or {}).get("authorized_by") or "").strip()
    run_uid = str(fm.get("uid") or "")
    try:
        active = _pkg.active_candidate(events, run_uid)
    except _pkg.PackageRefusal as exc:
        #: B1 v3: `_policy_view` and the report catch this same refusal and
        #: answer "no attributable bytes"; this writer propagated it as a stack
        #: trace through main() in exactly the state the projection's no-command
        #: STALE row was written for. A governed line, not an exception.
        return (f"no excusal receipt for {instrument}: this run's candidate stream "
                f"does not say which bytes are live ({exc}); resolve that before "
                f"any receipt can be bound to bytes")
    sha = str((active or {}).get("candidate_sha256") or "")
    if not sha:
        return (f"no excusal receipt for {instrument}: this run has no active "
                f"candidate yet, and a receipt must name the bytes it excuses")
    #: F1 §2: THE MATCHING-ROW SCAN IS NO LONGER HERE. It used to be this
    #: function's own loop over `events`, matching on receipt_kind + instrument
    #: + candidate_sha256 + verdict=='skipped' — which did NOT discriminate
    #: skip_basis, so a claim-policy NOT APPLICABLE row and this human excusal
    #: for the same instrument and the same bytes were indistinguishable to it
    #: and whichever landed first suppressed the other. §2 requires both to be
    #: writable and to keep saying different things ("Same verdict, opposite
    #: meanings"). The scan now lives once inside the writer
    #: (_receipt_history_decision), discriminates the basis, and this caller
    #: reads its answer off the writer's return value: False means a matching
    #: row — a human excusal with no policy basis, for this instrument and these
    #: bytes — was already there. Every other reason the writer returns False
    #: (non-instrument node, non-release run) is already excluded above.
    wrote = emit_release_verification_receipt(
        run_folder, pr, step_uid, actor, "skipped", execution_mode="human",
        evidence_ref=f"skip_authorization@{auth_span}", authorized_by=authorized_by)
    if not wrote:
        return f"excusal receipt for {instrument} already bound to {sha[:12]}"
    #: THE WORDING HAS ONE HOME, AND IT IS NOT HERE (S4-9). This used to build
    #: its own "⚠ EXCUSED, NOT VERIFIED: …" sentence, which opened identically
    #: to `release_verify.excusal_lines` and then said something different —
    #: two hand-maintained spellings of one fact in one file, the shape §2's
    #: "All consumers share this distinction" exists to stop. The sibling
    #: twenty lines below (action_apply_policy_skip) already builds its row,
    #: validates it and formats through `_rv.disclosure_lines`; this is the
    #: same idiom, not a new one.
    #:
    #: The row is assembled from the values ALREADY passed to the writer above,
    #: never re-read from the journal: a second read of the row just appended
    #: would be a second reader of one fact, and the fields the wording uses
    #: (instrument, bytes, authority, evidence_ref) are this function's own.
    #: The stamp is a single `now_iso()` because §2's disclosure timestamp is
    #: one moment, and `validate_receipt` refuses an interval.
    stamp = now_iso()
    excusal = {
        "receipt_kind": _rv.RECEIPT_KIND,
        "instrument": instrument,
        "release_run_uid": run_uid,
        "candidate_sha256": sha,
        "verdict": "skipped",
        "executor_or_attester": actor,
        "execution_mode": "human",
        "authorized_by": authorized_by,
        "evidence_ref": f"skip_authorization@{auth_span}",
        "started_at": stamp,
        "completed_at": stamp,
    }
    return "\n".join(
        _rv.excusal_lines({instrument: _rv.validate_receipt(excusal)}))


def _current_qualification(vault_root: "Path"):
    """§3's qualification ledger answer, from the S3 orchestration layer.

    Argus's ruling item 5: "Keep the selector pure; compose evidence
    resolution/checking in a separate orchestration layer so a policy/table
    import does not dispatch agents or create a circular policy->checker->policy
    runtime dependency." That layer is
    `lib/release_qualification.current_qualification(vault_root)`, which returns
    a tuple whose first element is the ledger's own answer in one of the three
    shapes `release_verify.qualified_names` reads (a set of instrument names,
    `qualification_report(...)`'s record map, or that map after a JSON round
    trip).

    FAILS CLOSED WHEN THAT LAYER IS ABSENT, and the direction is the whole
    point. release_verify's own note on the argument records why: "qualified=()
    is the SAFE default (everything stays required), so a forgotten argument
    fails closed — that is a deliberate property of T68's design and should be
    preserved." With no ledger, nothing is qualified, every excludable
    instrument stays REQUIRED, and `policy_skip_row` refuses every exclusion.
    An absent ledger can therefore only make this release verify MORE.
    """
    try:
        from lib import release_qualification as _rq
    except ImportError:
        return frozenset(), None
    return _rq.current_qualification(vault_root)


def _this_command() -> str:
    """How an operator actually invokes this tool, computed rather than typed.

    A literal would be one move away from naming a path that does not exist,
    which is the failure F7 (`f0159f5c5663`) found in the release home: a path
    baked in as a constant stops describing the tree. Derived from this file's
    own location under the studio root, so it is right in the primary, in a
    `.crew` clone and in a customer box; falls back to the bare filename only
    if the file sits somewhere VAULT_ROOT does not contain.
    """
    try:
        return f"python3 {Path(__file__).resolve().relative_to(Path(VAULT_ROOT).resolve())}"
    except (ValueError, OSError):
        return f"python3 {Path(__file__).name}"


def _policy_skip_next_lines(name: str, selection, activation_uid: str,
                            actor: str) -> list:
    """What the operator does NEXT, in commands they can paste (f015f14e32e7).

    Mike's direction, 2026-09-12: "State what the command did, whether it
    changed anything, and what to do next ... Never a noun to resolve." Three
    Haiku readers given this surface cold all answered NO to "could I recover
    alone", and the success path was the worst of it — it exits 0 and said
    nothing at all about what to do with the release next.

    DERIVED FROM THE SELECTION ALREADY IN HAND, not from a new reader of the
    journal. The caller has evaluated `selection`; asking a second reader which
    rows exist would be the one-fact-two-readers shape §2 spent this cycle
    removing, and it would let this advisory drift from the writer beside it.
    That bounds what can be said honestly: which instruments this release
    requires and which it does not — never a claim about what is already
    recorded, which only the journal knows.
    """
    others = [i for i in selection.excluded if i != name]
    required = list(selection.selected)
    lines = ["", "NEXT —"]
    if others:
        lines.append(
            f"  · Not required by this release either: {', '.join(sorted(others))}. "
            f"If not already recorded, record each one the same way:")
        lines.extend(
            f"      {_this_command()} --activation-uid {activation_uid} "
            f"--actor {actor} apply-policy-skip {other}"
            for other in sorted(others))
    if required:
        lines.append(
            f"  · This release DOES require {', '.join(sorted(required))}. "
            f"They cannot be excluded by claim policy — each has to actually "
            f"run and pass, or a person has to excuse it on the record "
            f"(authorize-skip), before this release can be frozen.")
    if not others and not required:
        lines.append("  · Nothing further is outstanding for this release's "
                     "instruments.")
    return lines


def _policy_skip_recovery_lines(name: str, activation_uid: str,
                                actor: str) -> list:
    """The two ways forward for a refused claim-policy exclusion, as commands.

    WHY THIS LIVES HERE AND NOT IN THE REFUSAL (task f015f14e32e7). The refusal
    text is `release_verify`'s, and that module has no I/O, no clock and no
    knowledge of this CLI — a command line written there would be a library
    guessing at its caller's argv. So the library keeps saying WHY, and this
    says WHAT TO RUN, the same split `disclosure_lines` already uses.

    WHAT IS DELIBERATELY NOT CLAIMED. There is no single command that runs an
    instrument for real — no `run-release-harness`, and RELEASING.md documents
    none. Mike's rule 1 allows exactly two shapes, "the runnable next command
    with known arguments, or the exact missing input", so the run-it path names
    the step the result lands on and stops. Inventing a plausible command here
    would be the fourth item of his direction — manufacturing a pass so a
    cold-read answers yes — one layer down.

    A Haiku reader given the old wording asked, in as many words, "what does
    'Run it' mean? What command, and where?" These lines are the answer, and
    `test_the_output_names_a_next_command_that_actually_runs` executes the ones
    that are commands rather than trusting that they parse.
    """
    from lib import release_verify as _rv  # noqa: PLC0415
    node = _rv.INSTRUMENT_NODES.get(name, "(unknown node)")
    cmd = f"{_this_command()} --activation-uid {activation_uid} --actor {actor}"
    return [
        "",
        f"TWO WAYS FORWARD for {name} —",
        f"  A. Run it for real, then record the result on step {node}:",
        f"       {cmd} verify-step {node}",
        f"     Running the instrument itself is its own procedure and is NOT a "
        f"single command; this studio documents none, so that part is yours to "
        f"carry out before the command above will have anything to record.",
        f"  B. Excuse it explicitly — a person decides to ship without it. That "
        f"is a DIFFERENT record from a policy exclusion: it says someone chose "
        f"to skip a check this release does need, not that the check was "
        f"unnecessary. Three commands, in order:",
        f"       {cmd} skip-request {node} --reason '<why you are skipping it>'",
        f"       {cmd} authorize-skip {node} --authorized-by '<who decided>'",
        f"       {cmd} apply-skip {node}",
    ]


def _policy_skip_raw_status_refusal(name: str, step_uid: str, raw_status: str,
                                    activation_uid: str) -> str:
    """Why a node with its own history cannot take a claim-policy row, and the way on.

    F1 step 5 (design r4.1 §7 step 7). The guard reads derive_state's RAW status,
    so this names what the journal says already happened to the node and the
    existing command that moves it; it adds no new gesture.
    """
    cmd = f"{_this_command()} --activation-uid {activation_uid}"
    head = (f"{name} (step {step_uid}) is {raw_status!r} in this run's journal, so "
            f"it cannot be recorded as not applicable: its own history already says "
            f"something, and a policy row beside it would contradict that.")
    if raw_status == "started":
        way = (f"If it was started by mistake and its executor never ran, return it "
               f"to declared, then retry:\n"
               f"       {cmd} step-redeclare {step_uid} --reason '<why it is wedged>' "
               f"--failed-invocation '<what was invoked and how it failed>' "
               f"--actor <who>")
    elif raw_status == "failed":
        way = ("A failure stands until it is cured and the instrument re-run, or until "
               "a person excuses it explicitly (skip-request, authorize-skip, "
               "apply-skip). A claim-policy exclusion does not erase a failure.")
    elif raw_status == "skipped":
        way = ("A person already excused it, and that record stays: an exclusion "
               "would relabel 'we chose not to look' as 'nobody needed to look'.")
    elif raw_status == "completed":
        way = ("It has already completed, so there is nothing to exclude: someone "
               "looked and finished, and an exclusion would relabel that as 'nobody "
               "needed to look'. If that completion was on bytes a rebuild retired, "
               "what a rebuild means for a step that verifies nothing is an open "
               "ruling (F1 step 5a receipt, critic B's M1); no command here decides it.")
    else:
        way = ("It has already passed, so there is nothing to exclude. If that pass "
               "was on bytes a rebuild retired, re-open it with reverify-step.")
    return f"{head}\n{way}"


def _policy_skip_no_change(name: str, sha: str, run_uid: str, selection,
                           activation_uid: str, actor: str) -> str:
    """The retry answer: nothing happened, and that is the correct outcome.

    ONE home for it because there are two call sites — the pre-write history
    decision and the writer's own idempotency answer — and they must not come
    to say different things about the same fact.

    The cold-read's complaint was precise: the old text ("§2: retries reuse
    matching rows; nothing appended") exits 0 like a success, and the reader
    could not tell whether that was a success, a failure, or a no-op, nor why
    it was labelled differently from the run before it. So this says the
    outcome first, in words, and says out loud that re-running is safe —
    because an operator who cannot tell will run it again.
    """
    return "\n".join(
        [f"already_policy_skipped:{name}@{sha[:12]}",
         f"NO CHANGE — {name} was ALREADY on the record as excluded from this "
         f"release. This command added nothing.",
         f"WHY — the receipt journal of release run {run_uid} (the record of "
         f"what each check did for this release) already holds a matching "
         f"exclusion row for {name}, against candidate build {sha[:12]} — the "
         f"exact bytes this release would ship. Re-running this command is "
         f"safe and will keep giving this same answer.",
         f"{name} did not run, and this command did not make it run."]
        + _policy_skip_next_lines(name, selection, activation_uid, actor))


def action_apply_policy_skip(activation_uid: str, instrument: str, actor: str,
                             dry_run: bool = False) -> str:
    """F1 §2's claim-policy exclusion — the ONE production door that writes one.

    §2: "Materialize these rows once through the existing receipt writer when
    preparing freeze", and "callers never hand-append substitutes." Before this
    there was no CLI verb in this runtime that could produce a policy skip at
    all, so the only way freeze could have materialized one was by appending a
    row itself — the substitute §2 forbids. This is that verb.

    IT WRITES THE RECEIPT AND NOTHING ELSE. No `step_skipped`, no
    `skip_request`, no `skip_authorization`: ruling item 1 is explicit that
    "Policy applicability is not human excusal, execution, artifact presence or
    qualification" and "Do not synthesize human skip_request/skip_authorization
    events." Making an excluded node non-blocking is S5's derived-applicability
    work on the shared obligation model; a policy row is a DISCLOSURE, and
    disclosing is all this does.

    Every refusal §2 owns is delegated to `release_verify.policy_skip_row`
    rather than re-stated here, because §2's own sentence is that callers do not
    hold this rule: a selected instrument, an instrument claim policy may never
    exclude, a contract that has not earned first-run qualification, a selection
    that does not survive re-derivation from its own claims, and the historical
    fixed set all refuse there, in the words the library already uses. A copy
    here would be the one-fact-two-readers shape release_verify's own header
    names. What this function owns is what only it can know: which run, which
    plan, whose authority, and whether the journal already answers.

    THE AUTHORITY IS READ, NEVER DEFAULTED. §2: `authorized_by` "names the
    actual authority recorded by the plan's lock; it is never invented from a
    default string." So it is read from the locked plan's own `locked_by`,
    reached through the run's `release_plan_uid`, and an absent, empty or
    unconsumed-template value refuses rather than becoming `actor` or "mike".

    DEV RUNS ARE UNTOUCHED, through the same guards every other release-only
    path in this file uses: `release_verify.instrument_for_node` must name a
    real instrument node, and the run's pipeline must be the release root
    634913c2. A dev run with a step that happens to share an instrument node's
    uid refuses and writes nothing (ruling item 1: "Do not generalize policy
    exclusions to dev runs in this cut").
    """
    from lib import release_package as _pkg, release_verify as _rv

    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    fm = pr.get("frontmatter") or {}

    name = str(instrument or "").strip()
    step_uid = _rv.INSTRUMENT_NODES.get(name)
    if step_uid is None or _rv.instrument_for_node(step_uid) is None:
        raise ContractError(
            f"{name!r} is not one of the release instruments "
            f"({', '.join(_rv.INSTRUMENTS)}). The vocabulary is closed because "
            f"AC7 counts it.")
    if str(fm.get("pipeline") or "") != RELEASE_PIPELINE_ROOT_UID:
        raise ContractError(
            f"run {str(fm.get('uid') or '')!r} is not a release run (pipeline "
            f"{str(fm.get('pipeline') or '')!r}, not {RELEASE_PIPELINE_ROOT_UID}). "
            f"A claim policy exists only for a release; ruling item 1 keeps "
            f"policy exclusions off dev runs in this cut.")

    run_uid = str(fm.get("uid") or "")

    #: THE FREEZE CLOSES THE EVIDENCE SET (S4-5). Every other production writer
    #: that can still move a release run's evidence asks
    #: `release_package.active_frozen_payload` first — tropo-build-release.py
    #: refuses a new `candidate_built` under a live freeze, and
    #: the supersede tool (retired with the old release path, f015578a82ba) did and
    #: lib/release_events.py does read the same answer. This writer was added under F1 §2 with the candidate,
    #: authority and qualification checks but without this one, so a claim-policy
    #: exclusion could be appended AFTER the freeze had already counted the
    #: receipts — disclosing a NOT APPLICABLE row the freeze never saw and the
    #: frozen payload's own fan-in never hashed.
    #:
    #: Routed through the canonical reader rather than a local scan for
    #: package_frozen, so supersession ordering has one interpretation. Raised
    #: before the dry-run report, so `--dry-run` refuses exactly where a real run
    #: refuses (_dry_run_report's own contract: "it should only diverge at the
    #: write").
    frozen = _pkg.active_frozen_payload(events, run_uid)
    if frozen is not None:
        raise ContractError(
            f"run {run_uid} already carries an active package_frozen "
            f"({str(frozen.get('package_sha256') or '')[:12]}), and the freeze "
            f"is what closed this release's evidence set. A claim-policy "
            f"exclusion appended now would disclose a row the freeze never saw. "
            f"The tools that superseded and re-froze a package were retired with "
            f"the old release path (dev-spec f015578a82ba), so a frozen run's "
            f"evidence set cannot be reopened.")

    from lib import release_capsule_contract as _rcc  # noqa: PLC0415

    #: AUTHENTICATE THE SNAPSHOT BEFORE DERIVING FROM IT (§2; ruling item 3).
    #:
    #: This action is the first production consumer of the locked run snapshot,
    #: and it re-evaluates the policy from `release_claims` rather than
    #: replaying the stored `selected_instruments` — on the reasoning that
    #: stored data can be edited. But `release_claims` is data in the same
    #: mutable frontmatter and can be edited too, so re-deriving from it closes
    #: nothing on its own: an editor who lowers the claims gets a NOT APPLICABLE
    #: row for an instrument the lock SELECTED.
    #:
    #: Ruling 3 is explicit that "a mutable run field is not self-authenticating"
    #: and that readers use the same policy_binding path. S3 built that reader
    #: and the lock already runs it on its own output; this asks it the same
    #: question before treating the snapshot as a derivation. Placed before
    #: selection_for_run and before the dry-run report, so --dry-run refuses
    #: exactly where a real run refuses.
    #:
    #: F1 step 5 (design r4.1 §7, §13.4): that question is now asked once, by
    #: `release_applicability.bound_policy`, and its answer rides on the loaded
    #: state. The bound context comes FIRST, and it also decides the authority:
    #: what the lock recorded AND bootstrap bound, read from the binding, never
    #: from the plan as it is now. The plan's live status and locked_by move on
    #: (locked -> active -> build -> done) while this command must keep working,
    #: because it is the one the walker's pending halt hands the operator (Argus
    #: Q10: "do not re-read a mutable plan's lifecycle as authority later"). An
    #: ABSENT context is a release run with no F1 fields; it continues to the
    #: library, which refuses the historical fixed set in its own words.
    from lib import release_applicability as _ra  # noqa: PLC0415

    view = state.get("policy_view")
    context = getattr(view, "context", None) or _ra.PolicyContext(_ra.CONTEXT_ABSENT)
    if context.status == _ra.CONTEXT_DRIFTED:
        binding_problems = _rcc.check_run_policy_binding(fm)
        if binding_problems:
            #: The pre-step-5 message, word for word (§13.4), now with its way out.
            raise ContractError(
                f"run {run_uid} carries a claim policy that does not verify, so its "
                f"claims are not a locked derivation (ruling 3: a mutable run field "
                f"is not self-authenticating):\n  " + "\n  ".join(binding_problems)
                + (f"\n{context.recovery}" if context.recovery else ""))
        raise ContractError(
            f"run {run_uid}'s bound claim policy has drifted, so no claim-policy "
            f"exclusion can be written against it: {context.reason}."
            + (f"\n{context.recovery}" if context.recovery else ""))
    if context.status == _ra.CONTEXT_UNVERIFIABLE:
        raise ContractError(
            f"run {run_uid} carries claim-policy fields, but its policy never bound "
            f"at bootstrap: {context.reason}. A claim-policy exclusion names the "
            f"authority the lock recorded and bootstrap bound (§2; design r4.1 "
            f"Q10), and this run has none, so it runs with ordinary behaviour: "
            f"every instrument is required.")
    binding = context.binding or {}
    lock_record = binding.get("lock_record") or {}

    qualified = _current_qualification(VAULT_ROOT)[0]
    try:
        #: §6's planned-candidate branch: "an existing locked run supplies
        #: claims". The run frontmatter IS the runtime policy snapshot (ruling
        #: item 3), and this re-evaluates the policy from its claims rather than
        #: replaying the stored `selected_instruments` — which is data, and data
        #: can be edited. The run branch is named directly rather than reached
        #: through `resolve_selection`, because this caller knows which of the
        #: two contexts it holds and the dispatcher's whole job is to refuse a
        #: caller that does not.
        selection = _rv.selection_for_run(fm, qualified=qualified)
    except _rv.VerifyRefusal as exc:
        #: The library said WHY; this adds WHAT TO RUN (f015f14e32e7 rule 1).
        raise ContractError("\n".join(
            [str(exc)] + _policy_skip_recovery_lines(
                name, activation_uid, actor))) from exc

    #: §2's authority: the lock record bootstrap BOUND (design r4.1 §7, Q10).
    #: binding_payload refused, at bind time, a plan of the wrong type, a status
    #: outside POST_LOCK_STATUSES, a plan naming another run, and an absent or
    #: placeholder locked_by, so a VERIFIED binding always carries a real
    #: authority and nothing here re-reads the plan. An ABSENT run carries none,
    #: and the library refuses it as the historical fixed set before any
    #: authority is consulted.
    plan_uid = str(binding.get("release_plan_uid") or "").strip()
    authorized_by = str(lock_record.get("locked_by") or "").strip()

    active = _pkg.active_candidate(events, run_uid)
    sha = str((active or {}).get("candidate_sha256") or "")
    if not sha:
        raise ContractError(
            f"run {run_uid} has no active candidate. A claim-policy exclusion "
            f"retains the run and candidate digest (§2), and there are no bytes "
            f"yet for it to name.")

    try:
        #: THE one constructor. Every §2 refusal listed in the docstring above
        #: happens inside this call, against the LEDGER's qualification answer
        #: rather than the selection's own field.
        row = _derive_policy_skip_row(
            name, run_uid=run_uid, candidate_sha256=sha, selection=selection,
            qualified=qualified,
            #: §2's plan reference, carrying the locked run snapshot that froze
            #: it: the plan alone cannot say WHICH lock, and ruling item 3 makes
            #: the run frontmatter the runtime policy snapshot.
            policy_plan_ref=f"{plan_uid}@run:{run_uid}",
            evaluator=actor,
            #: Read from the plan's lock above, never defaulted (§2).
            authorized_by=authorized_by,
            #: §2: "evidence_ref is the existing locked snapshot plus policy
            #: identity". The snapshot half is this; policy_skip_row composes
            #: the policy identity onto it.
            evidence_ref=f"run-snapshot:{run_uid}",
            at=now_iso())
    except _rv.VerifyRefusal as exc:
        #: The library said WHY; this adds WHAT TO RUN (f015f14e32e7 rule 1).
        raise ContractError("\n".join(
            [str(exc)] + _policy_skip_recovery_lines(
                name, activation_uid, actor))) from exc

    #: The same scan the writer runs, run here too so that --dry-run fails
    #: exactly where a real invocation would. _dry_run_report's own contract:
    #: "Call this ONLY after every validation/eligibility check that would also
    #: fire on a real run has already passed ... it should only diverge at the
    #: write." ONE helper, two call sites — not two copies of the rule.
    matching, blocker = _receipt_history_decision(events, row)
    _refuse_on_blocking_receipt(blocker, name, sha)
    if matching is not None:
        return _policy_skip_no_change(name, sha, run_uid, selection,
                                      activation_uid, actor)
    #: THE RAW-STATUS GUARD (design r4.1 §7 step 7, §13.4), after the history
    #: scan so a retry is still NO CHANGE. It reads derive_state's own answer, not
    #: the overlay's: a node that has started, failed, been skipped or verified
    #: already has a history, and "no declared claim required this" written
    #: beside it would contradict what the journal says happened.
    raw_status = (getattr(view, "raw_step_status", None) or {}).get(step_uid)
    #: `completed` joined the set at the B1 fix (T74, 2026-09-12): a vc:false
    #: instrument that ran and finished took a policy row beside its completion,
    #: "nobody needed to look" written over "someone looked and finished" — the
    #: F1 §2 conflation in the opposite direction from B1 (blast-radius critic).
    if raw_status in ("started", "failed", "skipped", "verified", "completed"):
        raise ContractError(_policy_skip_raw_status_refusal(
            name, step_uid, raw_status, activation_uid))
    if dry_run:
        return _dry_run_report(
            "apply-policy-skip",
            f"would emit a {_rv.SKIP_BASIS_CLAIM_POLICY} exclusion "
            f"for {name} (node {step_uid}) on run {run_uid} against "
            f"{sha[:12]}, authorized_by={authorized_by!r}, policy "
            f"{selection.policy_version}")

    wrote = emit_release_verification_receipt(
        run_folder, pr, step_uid, actor, "skipped",
        execution_mode=row["execution_mode"],
        evidence_ref=row["evidence_ref"],
        authorized_by=row["authorized_by"],
        #: §2's policy fields travel as the DERIVED ROW, never as loose
        #: strings, so the writer can tell this decision from a hand-typed
        #: imitation of one (S4-4).
        policy_row=row)
    if not wrote:
        return _policy_skip_no_change(name, sha, run_uid, selection,
                                      activation_uid, actor)
    write_run_state_json(run_folder, pr["frontmatter"],
                         derive_state(read_events(run_folder)), activation_uid)
    #: The disclosure wording comes from release_verify.disclosure_lines, the
    #: one home §2 requires every reader to print from — never a local string.
    lines = _rv.disclosure_lines({name: _rv.validate_receipt(row)})
    return "\n".join(
        [f"policy_skipped:{name}@{sha[:12]}",
         f"RECORDED — {name} is now on the record as excluded from this "
         f"release by claim policy.",
         f"CHANGED — one row was added to the receipt journal of release run "
         f"{run_uid}: the record of what each check did for this release. That "
         f"is the only thing that changed; {name} itself still did not run.",
         ""]
        + lines
        + _policy_skip_next_lines(name, selection, activation_uid, actor))


#: F1 step 13: the per-run pointer from an adopted attempt to the governed wrapper minted
#: for it, so a retry REUSES the validated wrapper instead of minting a second record
#: about the same evidence (Argus, decision 2: "Reuse a validated wrapper on retry").
ADOPTION_POINTER_NAME = "candidate-adoption.json"
HARNESS_AGENT_OWNER = "sa.release-test-harness"


def _adoption_pointer(run_folder: Path) -> dict:
    path = Path(run_folder) / ADOPTION_POINTER_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ContractError(f"adoption preparation pointer is unreadable: {path}; preserve it and repair before retry") from exc
    if not isinstance(data, dict):
        raise ContractError(f"adoption preparation pointer is not a mapping: {path}")
    return data


def _mint_adoption_wrapper(run_folder: Path, *, run_uid: str, plan_uid: str, candidate_sha256: str,
                           chosen: dict, record: dict, evidence_dir: Path, record_sha256: str,
                           executor: str, actor: str, contract_version: str, evidence_snapshot: dict) -> str:
    """The governed evidence entry the harness-receipt checker resolves — minted once.

    Argus, decision 2: "Use the existing governed evidence-entry type and native
    minter for the adoption wrapper … It describes earlier execution; it must not
    manufacture execution by its owner label. Preserve actual original executor and
    times, actual attester, exact candidate/scenario and artifact references/hashes."
    So this is a `type: test-run` entry (the harness's own record type, what
    `tropo-check-harness-receipt.py` requires and what `release_verify`'s evidence
    identity names for release-harness), minted with the engine's own `mint_uid`
    and written by `write_vault_entry`. `owner` is the harness class that owns
    test-run records; `executed_by` is the ORIGINAL executor; `attested_by` is the
    binding actor; the record's stages, artifacts and hashes are copied in as a
    description OF the retained evidence, never as a rewrite of it. A retry finds
    the pointer, checks the entry still describes this exact attempt, and reuses it.
    """
    key = f"{str(chosen.get('attempt_id'))}:{record_sha256}"
    pointer = _adoption_pointer(run_folder)
    existing = str(pointer.get(key) or "").strip()
    if not existing:
        aliases = [prior for prior in pointer if prior != key and prior.endswith(':' + record_sha256)]
        if aliases:
            raise ContractError(f'the same retained execution already has preparation {aliases[0]!r}; '
                                'resume that original attempt identity rather than minting another wrapper')
    from lib.governed_path import is_governed_uid_shape
    if existing and not is_governed_uid_shape(existing):
        raise ContractError('adoption preparation pointer has an invalid reserved UID; repair it before retry')
    uid = existing or mint_uid(load_existing_uids())
    now = now_iso()
    stages = record.get("stages") if isinstance(record.get("stages"), dict) else {}
    outcome = record.get("outcome") if isinstance(record.get("outcome"), dict) else {}
    times = record.get("times") if isinstance(record.get("times"), dict) else {}
    adapter = record.get("adapter") if isinstance(record.get("adapter"), dict) else {}
    artifacts = record.get("artifacts") if isinstance(record.get("artifacts"), list) else []
    frontmatter = {
        "uid": uid,
        "type": "test-run",
        "title": (f"Run: three-agent candidate rehearsal ({contract_version}) against candidate "
                  f"{candidate_sha256[:12]} — PASS (adopted)"),
        "description": (f"Attestation of candidate-only three-agent evidence adopted into release run "
                        f"{run_uid}: attempt {chosen.get('attempt_id')} executed by {executor}, "
                        f"bound by {actor}."),
        "status": "done",
        "stage": "done",
        "state": "active",
        "verdict": "pass",
        "owner": HARNESS_AGENT_OWNER,
        "executed_by": executor,
        "execution": record["execution"],
        "adoption_evidence": evidence_snapshot,
        "operator": f"{adapter.get('class') or '?'} / {adapter.get('model') or '?'} (candidate scenario, adopted)",
        "release_pipeline_run_uid": run_uid,
        "release_plan_uid": plan_uid,
        "package_sha256": candidate_sha256,
        "scenario_version": contract_version,
        "harness_mode": "agent-executed candidate-scenario",
        "origin": ADOPTION_ORIGIN,
        "attested_by": actor,
        "attested_at": now,
        "candidate_attempt_ref": {
            "attempt_id": str(chosen.get("attempt_id")),
            "evidence_dir": str(evidence_dir),
            "record_sha256": record_sha256,
        },
        "started_at": str(times.get("started_at") or chosen.get("started_at") or ""),
        "completed_at": str(times.get("completed_at") or chosen.get("completed_at") or ""),
        "run_date": str(times.get("started_at") or chosen.get("started_at") or ""),
        "return_coverage": str(outcome.get("return_coverage") or ""),
        "journeys": {stage: str((stages.get(stage) or {}).get("verdict") or "") for stage in stages},
        "evidence_for_instruments": ["release-harness"],
        "evidence": [str(evidence_dir / str(a.get("path") or "")) for a in artifacts if isinstance(a, dict)],
        "created": now[:10],
        "created_by": actor,
        "modified": now[:10],
        "modified_by": actor,
        "schema_version": 2,
        "governed_by": "8dd772a0",
    }
    rows = "\n".join(f"| {stage} | {str((stages.get(stage) or {}).get('verdict') or '')} |" for stage in stages)
    files = "\n".join(f"- `{a.get('kind')}` {a.get('path')} — sha256 `{a.get('sha256')}`"
                      for a in artifacts if isinstance(a, dict))
    body = "\n".join([
        f"# Run: three-agent candidate rehearsal — adopted attestation",
        "",
        "## Run Context",
        f"- release run `{run_uid}`, plan `{plan_uid}`, candidate `{candidate_sha256}`",
        f"- scenario `{contract_version}`; attempt `{chosen.get('attempt_id')}`; executor `{executor}`",
        f"- original execution {frontmatter['started_at']} → {frontmatter['completed_at']}; adopted {now} by `{actor}`",
        "",
        "## Execution Summary",
        "This record ATTESTS candidate-only execution recorded earlier under "
        f"`{evidence_dir}` (scenario record sha256 `{record_sha256}`). It does not rewrite that evidence "
        "and does not claim the run existed earlier than it did (F1 §6).",
        "",
        "## Assertion Results",
        "| stage | verdict |",
        "|---|---|",
        rows,
        "",
        "## Verdict",
        f"pass — return coverage `{frontmatter['return_coverage']}`",
        "",
        "## Findings",
        "Retained artifacts, with the hashes the checker verified:",
        files,
        "",
    ])
    entry = read_vault_entry(uid)
    if entry is not None:
        old = entry.get('frontmatter') or {}
        if _resolve_principal_uid(str(old.get('attested_by') or ''), VAULT_ROOT) != _resolve_principal_uid(actor, VAULT_ROOT):
            raise ContractError(f'prepared adoption wrapper {uid} belongs to a different binding principal; resume with that principal')
        for field in ('type', 'status', 'stage', 'verdict', 'owner', 'evidence_for_instruments', 'origin', 'release_pipeline_run_uid', 'release_plan_uid', 'package_sha256',
                      'execution', 'adoption_evidence', 'executed_by', 'scenario_version',
                      'candidate_attempt_ref', 'started_at', 'completed_at', 'return_coverage'):
            if old.get(field) != frontmatter.get(field):
                raise ContractError(f'prepared adoption wrapper {uid} disagrees on {field}; preserve it and repair before retry')
        return uid
    if (VAULT_FILES / f'{uid}.md').exists():
        raise ContractError(f'prepared adoption wrapper {uid} is unreadable; no new identity will be minted')
    # The existing pointer is a recoverable reservation. A crash before the
    # wrapper write reuses this UID; a partial wrapper is refused, never replaced.
    from lib import lock_transaction
    pointer[key] = uid
    lock_transaction._atomic_write(Path(run_folder) / ADOPTION_POINTER_NAME,
                                   json.dumps(pointer, indent=2, sort_keys=True) + "\n")
    write_vault_entry(uid, frontmatter, body, atomic=True)
    return uid


def action_adopt_candidate_evidence(activation_uid: str, instrument: str, actor: str,
                                    attempts_path=None, attempt_id=None, dry_run=False) -> str:
    """Serialize adoption reservation/replay/append with the existing source lock.

    write_vault_entry here performs no index transaction. The existing pointer
    reserves an identity across interruption; no cross-store atomicity is claimed.
    """
    from lib import lock_transaction
    try:
        with lock_transaction.exclusive_workspace_lock():
            return _action_adopt_candidate_evidence(activation_uid, instrument, actor,
                attempts_path=attempts_path, attempt_id=attempt_id, dry_run=dry_run)
    except lock_transaction.LockRefusal as exc:
        raise ContractError(f'adoption busy or unavailable; retry without changing identities: {exc}') from exc


def _action_adopt_candidate_evidence(activation_uid: str, instrument: str, actor: str,
                                    attempts_path: "str | None" = None,
                                    attempt_id: "str | None" = None,
                                    dry_run: bool = False) -> str:
    """F1 §6 / step 13: candidate-only evidence becomes ONE attested run-bound receipt.

    §6: "At adoption, the existing release run binds that exact candidate
    manifest/digest, checks the now-known claim policy, required return coverage and
    real-date eligibility and imports only applicable successful candidate evidence
    whose scenario version and complete underlying artifacts pass the current
    checker. The canonical writer creates the run-bound receipt once as an
    attestation to this earlier candidate execution, preserving original executor,
    timestamps, candidate-only origin and the actual binding actor."

    THE ORDER IS THE CONTRACT, and every refusal names its sentence:
      1. a release run, release-harness (the one instrument with candidate-only
         evidence), no active freeze (no evidence moves after the freeze);
      2. the bound policy VERIFIED and release-harness SELECTED — a policy-excluded
         instrument is disclosed, never adopted; the required coverage is the
         binding's `effective_return_mode`, read from the binding, never the caller;
      3. the run's active candidate — the bytes every attempt must name;
      4. the per-run discovery manifest (or --attempts), resolved once by the
         trigger's own loader; the trigger's own selector picks ONE eligible attempt
         and names every rejected one (§6: none suppressed);
      5. the retained scenario record passes the COMPLETE checker
         (`check_scenario_record`): adapter success alone is insufficient (Argus,
         decision 3), and the record's proved coverage must be the coverage the
         attempt claims;
      6. independence: the binding actor is a registered principal, the executor is
         a registered principal, and they are not the same principal — resolved
         with the shared helper, never compared as raw labels (decision 2/4);
      7. history: a matching adoption already on the journal is NO CHANGE (nothing
         appended, nothing minted); a standing PASS or an unresolved FAIL refuses —
         "an unresolved FAIL remains unresolved";
      8. the wrapper: one governed test-run entry, minted once, reused on retry;
      9. ONE receipt through the one writer, as an attestation.
    """
    from lib import release_package as _pkg, release_verify as _rv  # noqa: PLC0415
    from lib import release_applicability as _ra  # noqa: PLC0415
    rehearsal = _load_tool_module("_tropo_candidate_rehearsal_for_adoption", "tropo-candidate-rehearsal.py")

    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    fm = pr.get("frontmatter") or {}
    name = str(instrument or "").strip()
    if name != "release-harness":
        raise ContractError(
            f"adoption is defined for release-harness — the instrument whose evidence a candidate "
            f"lane produces (F1 §5/§6); {name!r} has no candidate-only evidence to adopt.")
    step_uid = _rv.INSTRUMENT_NODES[name]
    if str(fm.get("pipeline") or "") != RELEASE_PIPELINE_ROOT_UID:
        raise ContractError(
            f"run {str(fm.get('uid') or '')!r} is not a release run (pipeline "
            f"{str(fm.get('pipeline') or '')!r}, not {RELEASE_PIPELINE_ROOT_UID}); adoption binds "
            f"candidate evidence to a RELEASE run.")
    run_uid = str(fm.get("uid") or "")
    frozen = _pkg.active_frozen_payload(events, run_uid)
    if frozen is not None:
        raise ContractError(
            f"run {run_uid} already carries an active package_frozen "
            f"({str(frozen.get('package_sha256') or '')[:12]}); the freeze closed this release's evidence "
            f"set and no evidence moves after it. Supersede the package first, adopt, then re-freeze.")

    view = state.get("policy_view")
    context = getattr(view, "context", None) or _ra.PolicyContext(_ra.CONTEXT_ABSENT)
    if context.status != _ra.CONTEXT_VERIFIED:
        raise ContractError(
            f"run {run_uid}'s claim policy reads {context.status}: {context.reason or '(no reason)'}. "
            f"Adoption reads the required return coverage from a VERIFIED binding and this run has none."
            + (f"\n{context.recovery}" if getattr(context, 'recovery', '') else ""))
    binding = context.binding or {}
    #: The binding row's own keys (release_applicability.binding_payload): `selected`,
    #: `excluded`, `effective_return_mode`, `release_plan_uid` — the same row 5b's
    #: leg answer and the policy-skip writer read.
    selected = [str(x) for x in (binding.get("selected") or [])]
    if name not in selected:
        raise ContractError(
            f"{name} is not SELECTED by run {run_uid}'s bound policy (selected: "
            f"{', '.join(selected) or 'none'}); a policy-excluded instrument is disclosed by its "
            f"claim-policy row, never adopted.")
    required_coverage = str(binding.get("effective_return_mode") or "").strip()
    if required_coverage not in rehearsal.COVERAGES:
        raise ContractError(
            f"the binding's effective_return_mode {required_coverage!r} is not one of "
            f"{', '.join(rehearsal.COVERAGES)}; adoption cannot tell what return coverage is required.")
    plan_uid = str(binding.get("release_plan_uid") or "").strip()

    active = _pkg.active_candidate(events, run_uid)
    sha = str((active or {}).get("candidate_sha256") or "")
    if not sha:
        raise ContractError(
            f"run {run_uid} has no active candidate; adoption binds evidence to the run's bytes and "
            f"there are none yet.")

    manifest_path = str(attempts_path or (Path(run_folder) / rehearsal.ATTEMPTS_MANIFEST_NAME))
    try:
        manifest_bytes = Path(manifest_path).read_bytes()
        attempts = rehearsal.load_attempts(manifest_path)
        if Path(manifest_path).read_bytes() != manifest_bytes:
            raise ContractError("attempt discovery changed while being read; retry")
    except rehearsal.RehearsalRefusal as exc:
        raise ContractError(f"{exc.message} {exc.cure}".strip()) from exc
    except OSError as exc:
        raise ContractError(f"attempt manifest unavailable: {manifest_path}: {exc}; nothing adopted") from exc
    if attempt_id:
        named = [a for a in attempts if isinstance(a, dict) and str(a.get("attempt_id") or "") == attempt_id]
        if not named:
            raise ContractError(
                f"no attempt {attempt_id!r} in {manifest_path} (it names "
                f"{', '.join(str(a.get('attempt_id')) for a in attempts if isinstance(a, dict)) or 'none'}).")
        attempts = named
    contract_version = _rv.contract_version_for(name)
    chosen, rejected = rehearsal.select_reusable(
        attempts, candidate_sha256=sha, scenario_version=contract_version,
        required_coverage=required_coverage)
    if chosen is None:
        raise ContractError("\n".join(
            [f"no eligible candidate-only attempt for {name} on run {run_uid} against {sha[:12]} "
             f"(scenario {contract_version}, {required_coverage} coverage required); "
             f"{len(rejected)} attempt(s) considered, each named, none suppressed (§6):"]
            + [f"  · {row}" for row in rejected]
            + ["Missing, failed, obsolete or nonmatching evidence runs again through the selected path: "
               f"python3 vault/tools/tropo-candidate-rehearsal.py evaluate --candidate-sha256 {sha} "
               f"--release-run {run_uid} --required-coverage {required_coverage}"]))

    evidence_dir = Path(str(chosen.get("evidence_dir") or ""))
    if not str(chosen.get("evidence_dir") or ""):
        raise ContractError(
            f"attempt {chosen.get('attempt_id')!r} names no evidence_dir; adoption reads the retained "
            f"scenario record, never the manifest's own summary of it.")
    try:
        record = rehearsal.load_scenario_record(evidence_dir)
    except rehearsal.RehearsalRefusal as exc:
        raise ContractError(f"{exc.message} {exc.cure}".strip()) from exc
    problems = rehearsal.check_scenario_record(
        record, evidence_dir, candidate_sha256=sha, scenario_version=contract_version)
    if problems:
        raise ContractError("\n".join(
            [f"attempt {chosen.get('attempt_id')!r}'s scenario record does not pass the complete checker "
             f"({len(problems)} problem(s)); adapter success alone is insufficient (§5) and nothing is adopted:"]
            + [f"  - {p}" for p in problems]))
    proved = str((record.get("outcome") or {}).get("return_coverage") or "")
    claimed = _rv.RETURN_MODE_COVERAGE.get(str(chosen.get("coverage") or ""), "")
    if proved != claimed:
        raise ContractError(
            f"attempt {chosen.get('attempt_id')!r} claims {chosen.get('coverage')!r} coverage in the manifest "
            f"but its record proves {proved!r}; the manifest is a reference, the record is the evidence.")
    record_sha256 = str(chosen.get("record_sha256") or "").strip()

    execution = record.get('execution')
    if not isinstance(execution, dict) or not execution.get('executor') or not execution.get('executor_principal_uid'):
        raise ContractError('original scenario execution provenance is unavailable; a discovery label cannot supply it')
    executor = str(execution['executor'])
    executor_uid = _resolve_principal_uid(executor, VAULT_ROOT)
    manifest_executor_uid = _resolve_principal_uid(str(chosen.get('executor') or ''), VAULT_ROOT)
    actor_uid = _resolve_principal_uid(actor, VAULT_ROOT)
    if (executor_uid is None or executor_uid != execution['executor_principal_uid']
            or manifest_executor_uid != executor_uid):
        raise ContractError('manifest executor disagrees with original canonical execution identity; nothing adopted')
    if actor_uid is None:
        raise ContractError(f'{actor!r} is not a registered binding principal')
    if actor_uid == executor_uid:
        raise ContractError('self-attestation refused: executor and binding actor resolve to the same principal')
    checker = _load_tool_module('_adoption_checker', 'tropo-check-harness-receipt.py')
    try:
        evidence_snapshot = checker.capture_adoption_evidence(record, evidence_dir)
    except checker.HarnessEvidenceRefusal as exc:
        raise ContractError(str(exc)) from exc

    same_bytes = [ev.get("data") or {} for ev in events
                  if str((ev.get("data") or {}).get("receipt_kind") or "") == _rv.RECEIPT_KIND
                  and str((ev.get("data") or {}).get("instrument") or "") == name
                  and str((ev.get("data") or {}).get("release_run_uid") or "") == run_uid
                  and str((ev.get("data") or {}).get("candidate_sha256") or "") == sha]
    blocker = _rv.blocking_prior_receipt(events, name, sha, release_run_uid=run_uid)
    matching = [data for data in same_bytes if
                data.get('origin') == ADOPTION_ORIGIN and data.get('verdict') == 'pass'
                and data.get('attempt_id') == chosen.get('attempt_id')
                and (data.get('candidate_attempt_ref') or {}).get('record_sha256') == record_sha256]
    if blocker is not None and (not matching or blocker not in matching):
        raise ContractError(f'{name} has standing or conflicting receipt history; unresolved FAIL remains unresolved; nothing adopted')
    if matching:
        try:
            current = checker.find_harness_receipt(events, run_uid, sha)
            checker.resolve_evidence(current, read_vault_entry)
        except checker.HarnessEvidenceRefusal as exc:
            raise ContractError(f'adoption replay refused: {exc}') from exc
        pointer = _adoption_pointer(run_folder)
        key = f"{chosen.get('attempt_id')}:{record_sha256}"
        if key not in pointer:
            pointer[key] = current['evidence_ref']
            from lib import lock_transaction
            lock_transaction._atomic_write(Path(run_folder) / ADOPTION_POINTER_NAME,
                json.dumps(pointer, indent=2, sort_keys=True) + '\n')
        elif pointer[key] != current['evidence_ref']:
            raise ContractError('adoption replay pointer is inconsistent with the canonical receipt; repair the preserved preparation')
        # A prior receipt append can outlive an interrupted derived projection.
        # Replay repairs that projection without another wrapper or receipt.
        write_run_state_json(run_folder, pr['frontmatter'], derive_state(events), activation_uid)
        return (f'already_adopted:{name}@{sha[:12]}\nNO CHANGE — validated original wrapper, receipt and evidence; nothing added')

    #: QUALIFICATION, after every rule the operator can act on has spoken (Argus, 720:
    #: "an empty structural error list must not authorize adoption"). The verifier
    #: answers last so a self-attestation, a standing FAIL or other bytes are named as
    #: themselves; today it names its own unavailability, and a dry run refuses here too.
    unqualified = rehearsal.verify_scenario_evidence(
        record, evidence_dir, candidate_sha256=sha, scenario_version=contract_version)
    if unqualified:
        raise ContractError("\n".join(
            [f"attempt {chosen.get('attempt_id')!r} does not QUALIFY as release-harness evidence; nothing is "
             f"adopted and nothing is minted:"]
            + [f"  - {p}" for p in unqualified]))

    def unchanged():
        if Path(manifest_path).read_bytes() != manifest_bytes:
            raise ContractError("attempt discovery changed before adoption append; retry")
        if hashlib.sha256((evidence_dir / rehearsal.SCENARIO_RECORD_NAME).read_bytes()).hexdigest() != record_sha256:
            raise ContractError('scenario record changed before adoption append; nothing attested')
        if checker.capture_adoption_evidence(record, evidence_dir) != evidence_snapshot:
            raise ContractError('consumed candidate evidence changed before adoption append; nothing attested')
        latest = read_events(run_folder)
        current_fm = (read_vault_entry(run_uid) or {}).get('frontmatter') or {}
        current_activation = (read_vault_entry(activation_uid) or {}).get('frontmatter') or {}
        current_policy = _ra.bound_policy(latest, current_fm, activation_uid=activation_uid,
            run_uid=run_uid, release_root_uid=RELEASE_PIPELINE_ROOT_UID,
            declared_pipeline_uid=_ra.declared_pipeline_uid(current_activation, latest) or None)
        if current_policy.status != _ra.CONTEXT_VERIFIED or current_policy.binding != binding:
            raise ContractError('bound release policy changed before adoption append; retry against the original lock')
        if _pkg.active_frozen_payload(latest, run_uid) is not None:
            raise ContractError('package froze before adoption append; nothing attested')
        candidate = _pkg.active_candidate(latest, run_uid) or {}
        if candidate.get('candidate_sha256') != sha:
            raise ContractError('candidate changed before adoption append; nothing attested')
        if latest != events:
            raise ContractError('run changed before adoption append; retry against current history')
    unchanged()

    if dry_run:
        return _dry_run_report(
            "adopt-candidate-evidence",
            f"would mint (or reuse) the governed test-run wrapper for attempt {chosen.get('attempt_id')} "
            f"({record_sha256[:12]}) and write ONE release-harness PASS attestation on run {run_uid} against "
            f"{sha[:12]}: executor {executor}, original times {chosen.get('started_at')} → "
            f"{chosen.get('completed_at')}, coverage {proved}, attested by {actor}")

    wrapper_uid = _mint_adoption_wrapper(
        run_folder, run_uid=run_uid, plan_uid=plan_uid, candidate_sha256=sha, chosen=chosen,
        record=record, evidence_dir=evidence_dir, record_sha256=record_sha256, executor=executor,
        actor=actor, contract_version=contract_version, evidence_snapshot=evidence_snapshot)
    unchanged()
    wrapper_fm = (read_vault_entry(wrapper_uid) or {}).get("frontmatter") or {}
    times = record.get("times") if isinstance(record.get("times"), dict) else {}
    wrote = emit_release_verification_receipt(
        run_folder, pr, step_uid, actor, "pass",
        execution_mode="agent", evidence_ref=wrapper_uid, scenario_version=contract_version,
        attestation={
            "executor": executor,
            "execution": execution,
            "adoption_evidence": evidence_snapshot,
            "attested_at": wrapper_fm.get("attested_at"),
            "attested_by": wrapper_fm.get("attested_by"),
            "started_at": str(times.get("started_at") or chosen.get("started_at") or ""),
            "completed_at": str(times.get("completed_at") or chosen.get("completed_at") or ""),
            "attempt_id": str(chosen.get("attempt_id")),
            "evidence_dir": str(evidence_dir),
            "record_sha256": record_sha256,
        })
    if not wrote:
        raise ContractError(
            f"the receipt writer wrote nothing for a fresh adoption of attempt {chosen.get('attempt_id')!r}; "
            f"the journal was left as it was and the wrapper {wrapper_uid} stands for reuse.")
    write_run_state_json(run_folder, pr["frontmatter"],
                         derive_state(read_events(run_folder)), activation_uid)
    return "\n".join(
        [f"adopted:{name}@{sha[:12]}",
         f"RECORDED — candidate-only attempt {chosen.get('attempt_id')} is now release evidence for {name} "
         f"on run {run_uid}, as an ATTESTATION: executor {executor}, executed "
         f"{times.get('started_at') or chosen.get('started_at')} → {times.get('completed_at') or chosen.get('completed_at')}, "
         f"coverage {proved}, bound by {actor}.",
         f"CHANGED — one governed test-run record {wrapper_uid} (minted or reused) and one row in the receipt "
         f"journal of release run {run_uid}. The original evidence under {evidence_dir} was not rewritten.",
         f"NEXT — the harness gate verifies it as usual: python3 vault/tools/tropo-check-harness-receipt.py "
         f"--activation-uid {activation_uid}"])


def _signoff_context(events, pr=None, run_folder=None):
    """Resolve a signoff reader's context from the run, never from the answer."""
    if pr is None:
        seeds = [e for e in events if e.get("event") == "run_created"]
        if len(seeds) == 1:
            uid = str((seeds[0].get("data") or {}).get("pipeline_run_uid") or "")
            if uid:
                pr = read_vault_entry(uid)
    fm = (pr or {}).get("frontmatter") or {}
    if run_folder is None and fm:
        run_folder = run_folder_for(fm)
    return _signoff.current_context(events, run_folder=run_folder, run_frontmatter=fm)


def _step_has_pending_human_criterion(step_uid: str, decl: dict, events: list[dict]) -> bool:
    """True if the step has vc:true with at least one 'human:' criterion still unsatisfied.

    Used to gate retro-scoped pause (8275c814) and to extend action_resume's
    signoff-required check beyond trust_level:approval-required.
    """
    if not decl.get("verification_class"):
        return False
    criteria = decl.get("exit_criteria") or []
    if not any(c.strip().startswith("human:") for c in criteria):
        return False
    # F1 step 14b: satisfied only when EVERY human criterion of the step is
    # covered by an accepted signoff, by id against the preserved snapshot
    # (`signoff_targets.covers`): a legacy step-scoped signoff still covers the
    # step it names; a new-format answer covers exactly what it lists.
    def _accepted(ev: dict) -> bool:
        return (ev.get("data") or {}).get("verdict") in ("accepted", "pass", "approved")

    preserved = dict(get_step_declarations(events))
    preserved[step_uid] = criteria
    for cid in _signoff.human_criteria(preserved, step_uid):
        if _signoff.covering_event(events, cid, preserved, accept=_accepted,
                                  context=_signoff_context(events)) is None:
            return True
    return False


def action_pause(activation_uid: str, reason: str, actor: str,
                 step_uid: str | None = None, dry_run: bool = False) -> str:
    """Pause the run.

    With optional --step <uid>: retro-scoped pause for a completed step that has
    a pending human-verification criterion (8275c814). Records data.step on the
    pause_started event so action_resume can emit the step-scoped human_signoff.
    """
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    if step_uid is not None:
        decls = get_step_declarations(events)
        if step_uid not in decls:
            raise ContractError(f"--step {step_uid!r}: step not declared in this run")
        if state["step_status"].get(step_uid) != "completed":
            raise ContractError(
                f"--step {step_uid!r}: step must be in 'completed' status for retro-signoff "
                f"(got {state['step_status'].get(step_uid)!r}); (8275c814)")
        if not _step_has_pending_human_criterion(step_uid, decls[step_uid], events):
            raise ContractError(
                f"--step {step_uid!r}: step has no pending human-verification criterion "
                f"(must be vc:true with an unsatisfied 'human: <step_uid>' exit criterion); "
                f"(8275c814)")
    data: dict = {"reason": reason}
    if step_uid is not None:
        data["step"] = step_uid
    if dry_run:
        return _dry_run_report("pause", f"would emit pause_started (reason={reason!r})"
                                         + (f" scoped to step {step_uid!r}" if step_uid else ""))
    ev = make_event("pause_started", actor,
                    trace_id=activation_uid,
                    parent_span_id=events[-1]["span_id"] if events else None,
                    data=data)
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return "paused"


def _signoff_data(pr: dict, events: list[dict], decls: dict, primary_step: str, *,
                  verdict: str, signed_by: str, signer_principal_uid: str | None,
                  satisfies_criteria: list[str] | None, notes: str | None = None,
                  state: dict | None = None, activation_uid: str | None = None,
                  run_folder: Path | None = None, paused_primary: bool = False) -> dict:
    """The `human_signoff` payload BOTH writers append (F1 step 14b, ruling §2).

    Targets are resolved against the run's PRESERVED declarations through the
    one helper (`signoff_targets.resolve_targets`): the ids named with
    --satisfies-criteria, else every human criterion of the primary step. A
    step that declares no human criterion (an approval-required step gated by
    trust_level alone) keeps the pre-14b payload exactly, so existing
    general/dev signoff behaviour is preserved. One answer for more than one
    criterion is the founder-answer path and requires a registered HUMAN
    principal. On a release run the answer binds the active candidate's bytes
    and the run's declaration digest, so every reader can refuse an answer about
    other bytes or an edited snapshot. A refusal appends nothing.
    """
    legacy = {"verdict": verdict, "step": primary_step, "signed_by": signed_by,
              "signer_principal_uid": signer_principal_uid}
    if notes is not None:
        legacy["notes"] = notes
    if satisfies_criteria is not None and (
            not satisfies_criteria or any(not str(t).strip() for t in satisfies_criteria)):
        raise ContractError("signoff targets contain an empty criterion; nothing recorded")
    targets = [str(t).strip() for t in (satisfies_criteria or [])]
    if not targets:
        targets = list(_signoff.human_criteria(decls, primary_step))
        if not targets:
            return legacy
    try:
        resolved = _signoff.resolve_targets(targets, decls, primary_step=primary_step)
    except _signoff.SignoffTargetRefusal as exc:
        raise ContractError(f"signoff targets refused: {exc}") from exc
    if resolved.is_fanout and _get_principal_class(signer_principal_uid, VAULT_ROOT) != "human":
        raise ContractError(
            f"one answer for {len(resolved.criteria)} criteria ({', '.join(resolved.criteria)}) "
            f"is the founder-answer path and requires a registered HUMAN principal; "
            f"{signed_by!r} is not one (ruling f015f679b22e §2)")
    if state is None:
        # A decision reads the policy-overlaid state, never the raw derivation (design r4.1 §3: the one wrapper). Both
        # callers pass the loaded state today, so this is the fallback for a caller that does not; it is derived through
        # the wrapper under the activation identity this function is given and checks below against the run's own
        # (f015b65d77e8, Argus A228).
        state = _derive_policy_state(pr["frontmatter"], events, activation_uid)
    _refuse_if_policy_drifted(state, "signoff")
    active_state = dict(state, run_status="active")  # pause suspends execution, not the offered decision
    eligible = compute_eligible_steps(
        active_state, decls, events=events, activation_uid=activation_uid,
        applicability=_policy_applicability(state))
    for step in set(resolved.steps):
        offered = ((paused_primary and step == primary_step)
                   or step in eligible
                   or (state.get("step_status", {}).get(step) == "completed"
                       and _step_has_pending_human_criterion(step, decls[step], events)))
        if not offered:
            raise ContractError(f"signoff target {step} is not currently offered or eligible; nothing recorded")
    fm = pr.get("frontmatter") or {}
    context = _signoff_context(events, pr, run_folder)
    if context.get("is_release") and context.get("error"):
        raise ContractError("signoff binding refused: " + context["error"])
    if context.get("is_release") and activation_uid != context.get("release_activation_uid"):
        raise ContractError("signoff activation disagrees with the current run")
    return _signoff.signoff_payload(
        resolved, verdict=verdict, signed_by=signed_by,
        signer_principal_uid=signer_principal_uid, primary_step=primary_step,
        declaration_digest=str(fm.get("declaration_digest") or "") or None,
        candidate_sha256=context.get("candidate_sha256"), context=context, notes=notes)


def action_resume(activation_uid: str, confirmation_granted_by: str | None, actor: str,
                   dry_run: bool = False, satisfies_criteria: list[str] | None = None) -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    if state["run_status"] != "paused":
        raise ContractError(f"run status is {state['run_status']!r}, not paused")
    # v1.46.0.1 fix (V48 finding 2026-05-20): walk back to the most recent
    # pause_started so the pause_resumed event explicitly carries the step UID
    # being approved. Both the event's top-level `step` field and `data.step`
    # populate, so the state-derivation walk can resolve the approval without
    # a separate event-index lookup.
    last_pause = None
    for ev_prior in reversed(events):
        if ev_prior.get("event") == "pause_started":
            last_pause = ev_prior
            break
    parent = last_pause["span_id"] if last_pause else None
    paused_step = (last_pause.get("data") or {}).get("step") if last_pause else None

    # v1.66 S1 fix (c): require a human_signoff event before resuming an
    # approval-required step. An agent cannot self-approve — the signing entity
    # must differ from the caller, and a human_signoff with verdict:accepted must
    # exist in the run events. Closes the paper-gate hole where any agent could
    # resume an approval-required step with 0 real signoffs (Argus A102 ed04d931 §c).
    # 8275c814 extension: also fires for vc:true + pending human: criterion steps
    # (e.g. trust_level:auto-with-verification) to support retro-scoped pause signoffs.
    would_emit_signoff = False
    signoff_ev = None
    if paused_step:
        decls = get_step_declarations(events)
        paused_decl = decls.get(paused_step, {})
        needs_signoff = (
            paused_decl.get("trust_level") == "approval-required" or
            _step_has_pending_human_criterion(paused_step, paused_decl, events)
        )
        if satisfies_criteria is not None and not needs_signoff:
            raise ContractError("--satisfies-criteria requires a currently offered paused human decision; nothing recorded")
        if needs_signoff:
            if not confirmation_granted_by:
                raise ContractError(
                    f"step {paused_step!r} requires --confirmation-granted-by <actor> to resume "
                    f"(trust_level:approval-required or pending human: verification criterion). "
                    f"(v1.66 S1 fix (c); ed04d931; 8275c814)"
                )
            # C: resolve to canonical principal UIDs — closes two-label spoof + unregistered bypass
            granter_uid = _resolve_principal_uid(confirmation_granted_by, VAULT_ROOT)
            caller_uid = _resolve_principal_uid(actor, VAULT_ROOT)
            if granter_uid is None:
                raise ContractError(
                    f"step {paused_step!r} requires --confirmation-granted-by from a registered principal; "
                    f"confirmation_granted_by {confirmation_granted_by!r} does not resolve "
                    f"to a registered type:principal vault entry — only registered principals may sign. "
                    f"(v1.66 S1 consolidated fix; ed04d931; 8275c814)"
                )
            if granter_uid is not None and granter_uid == caller_uid:
                raise ContractError(
                    f"step {paused_step!r}: "
                    f"self-approval refused: {confirmation_granted_by!r} and {actor!r} "
                    f"resolve to the same principal ({granter_uid}). "
                    f"(v1.66 S1 fix (c/C); ed04d931; 8275c814)"
                )
            elif confirmation_granted_by == actor:
                raise ContractError(
                    f"step {paused_step!r}: "
                    f"self-approval refused (confirmation_granted_by must differ from actor). "
                    f"(v1.66 S1 fix (c); ed04d931; 8275c814)"
                )
            # Emit human_signoff event BEFORE pause_resumed (the gate record)
            would_emit_signoff = True
            signoff_ev = make_event("human_signoff", confirmation_granted_by,
                                    step=paused_step,
                                    trace_id=activation_uid, parent_span_id=parent,
                                    data=_signoff_data(
                                        pr, events, decls, paused_step,
                                        verdict="accepted", signed_by=confirmation_granted_by,
                                        signer_principal_uid=granter_uid,
                                        satisfies_criteria=satisfies_criteria, state=state,
                                        activation_uid=activation_uid, run_folder=run_folder,
                                        paused_primary=True))
            if not dry_run:
                append_event(run_folder, signoff_ev)
    if satisfies_criteria is not None and not paused_step:
        raise ContractError("--satisfies-criteria requires a step-scoped pause; nothing recorded")
    data: dict = {}
    if confirmation_granted_by:
        data["confirmation_granted_by"] = confirmation_granted_by
    if paused_step:
        data["step"] = paused_step
    if dry_run:
        detail = "would emit pause_resumed" + (f" for step {paused_step!r}" if paused_step else "")
        if would_emit_signoff:
            detail = f"would emit human_signoff (signed_by={confirmation_granted_by!r}), then " + detail
        return _dry_run_report("resume", detail)
    ev = make_event("pause_resumed", actor,
                    step=paused_step,
                    trace_id=activation_uid, parent_span_id=parent, data=data)
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return "resumed"


TESTED_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _git(vault_root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=str(vault_root),
                         capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise ValidationError(f"git {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout.strip()


#: Event kinds whose provenance the terminal REQUIRES. A run's close rests on
#: these, so a member of this set that cannot say which tree it exercised is the
#: hole boundary 3 exists to shut.
PROVENANCE_BEARING_EVENTS = ("verification_receipt", "mutation_evidence",
                             "completion_receipt")


def _tested_sha_evidence(events: list[dict]) -> set[str]:
    """Every tested-tree SHA any evidence in this run already binds to."""
    seen: set[str] = set()
    for ev in events:
        data = ev.get("data") or {}
        for key in ("tested_commit_sha", "tested_sha", "tested_tree_sha", "final_commit"):
            value = data.get(key)
            if isinstance(value, str) and TESTED_SHA_RE.match(value):
                seen.add(value)
    return seen


def unprovenanced_receipts(events: list[dict]) -> list[dict]:
    """Required receipts that cannot say which tree they exercised.

    THE HOLE THIS CLOSES (argus-a147, boundary 3). Until 2026-08-10 the terminal
    only asked whether the SHAs it could see CONFLICTED. A receipt carrying no
    SHA at all contributed nothing to that set and passed in silence — so a run
    could close having verified half its ACs on an unidentifiable tree, and the
    check designed to catch exactly that reported success.

    "Every required receipt carries one identical SHA" is two claims, and the
    second one is worthless without the first.
    """
    # LATEST receipt per (event, step) governs (2026-08-21, Metis G109, supersession
    # pilot): scanning every receipt ever written made this check's OWN cure — "re-run
    # the affected verifications on a clean tree" — impossible, because the superseded
    # receipt stayed in the append-only journal and flagged forever. A clean re-run now
    # cures its predecessors; cross-tree conflict among the evidence that GOVERNS is
    # still caught by the theatre check, which is unchanged.
    latest: dict[tuple, dict] = {}
    for ev in events:
        if ev.get("event") not in PROVENANCE_BEARING_EVENTS:
            continue
        latest[(ev.get("event"), ev.get("step"))] = ev
    missing: list[dict] = []
    for ev in latest.values():
        data = ev.get("data") or {}
        sha = data.get("tested_commit_sha", data.get("tested_sha"))
        if not (isinstance(sha, str) and TESTED_SHA_RE.match(sha)):
            missing.append({
                "event": ev.get("event"),
                "step": ev.get("step"),
                "state": data.get("tested_tree_state", "absent"),
                "detail": data.get("tested_tree_detail", "no provenance recorded"),
            })
    return missing


def assert_one_unchanged_tested_sha(
    vault_root: Path, events: list[dict], tested_sha: str | None,
) -> str:
    """AC3's binding: all evidence describes ONE tree, and it is still that tree.

    Dev closure is a welded side effect of terminal verification (0a0a6777 §3),
    and the weld is only worth anything if the evidence and the closure describe
    the same thing. Three refusals, which are the spec's own three:

    MISSING - no tested SHA at all. A close with nothing to bind to is a close
    on somebody's word.

    STALE - the supplied SHA is not the tree that exists now. Evidence gathered
    against a different tree does not describe this one, and "it passed earlier"
    is exactly the claim a tested-SHA binding exists to stop being sufficient.
    An uncommitted tracked change counts: the tree under the evidence moved even
    if HEAD did not.

    THEATRE - the run's own evidence binds to more than one SHA. That is not a
    stricter version of stale; it means the ACs were verified against different
    trees and no single tree ever passed all of them. It is the failure that
    looks most like success.
    """
    if not tested_sha:
        raise ValidationError(
            "TERMINAL VERIFY REFUSED: no tested-tree SHA supplied. Dev closure binds "
            "every AC and mutation obligation to ONE 40-hex tested-tree SHA "
            "(0a0a6777 AC3); a close with nothing to bind to is a close on "
            "somebody's word. Pass --tested-sha <40-hex>."
        )
    if not TESTED_SHA_RE.match(tested_sha):
        raise ValidationError(
            f"TERMINAL VERIFY REFUSED: tested SHA {tested_sha!r} is not 40 hex "
            "characters. An abbreviated or tagged reference is not a tree identity."
        )

    # THEATRE IS CHECKED BEFORE STALENESS, and the order is deliberate. Evidence
    # binding to two trees is a defect in the RUN — intrinsic, true regardless of
    # what the working tree looks like right now. Staleness is contingent on the
    # environment. Checking the contingent one first meant a dirty tree masked
    # the intrinsic one, and the theatre test could not reach its own branch.
    # MISSING PROVENANCE, before conflict. A receipt that cannot name its tree is
    # not a weaker form of a conflicting one — it is the case the conflict check
    # is blind to, because absent evidence never disagrees with anything.
    #
    # Fail-closed, harm named (deb77758): a close whose ACs were verified on an
    # unidentifiable tree is a green result that would be believed while wrong,
    # and the release built on it cites provenance that was never established.
    # That is irreversible once published; the receipt cannot be re-provenanced
    # after the fact because the tree it ran against is not recoverable.
    unprovenanced = unprovenanced_receipts(events)
    if unprovenanced:
        lines = [
            f"  - {m['event']}"
            + (f" (step {m['step']})" if m.get("step") else "")
            + f": {m['state']} — {m['detail']}"
            for m in unprovenanced[:6]
        ]
        raise ValidationError(
            "TERMINAL VERIFY REFUSED (missing provenance): "
            f"{len(unprovenanced)} required receipt(s) carry no tested_commit_sha, "
            "so they cannot say which tree they exercised:\n"
            + "\n".join(lines)
            + ("\n  ..." if len(unprovenanced) > 6 else "")
            + "\n\nEvery required AC, mutation and completion receipt must carry ONE "
            "identical 40-hex SHA (0a0a6777 AC3). A receipt with no provenance never "
            "disagrees with the others, so the conflict check cannot see it — which "
            "is exactly how a run closes on evidence gathered against a tree nobody "
            "can name. Cure: commit the test subject and re-run the affected "
            "verifications on a clean tree."
        )

    prior = _tested_sha_evidence(events)
    conflicting = sorted(prior - {tested_sha})
    if conflicting:
        raise ValidationError(
            "TERMINAL VERIFY REFUSED (theatre): this run's evidence binds to more "
            f"than one tested tree — {tested_sha} plus {', '.join(conflicting)}. "
            "The ACs were verified against different trees, so no single tree ever "
            "passed all of them. This is the failure that looks most like success."
        )
    head = _git(vault_root, "rev-parse", "HEAD")
    if head != tested_sha:
        raise ValidationError(
            f"TERMINAL VERIFY REFUSED (stale): evidence binds to {tested_sha}, but "
            f"the tree is now {head}. The evidence describes a different tree than "
            "the one this close would record. Re-run the ACs against the current "
            "tree, or close the tree that was actually tested."
        )

    dirty = _git(vault_root, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        changed = [line[3:] for line in dirty.splitlines()[:5]]
        raise ValidationError(
            "TERMINAL VERIFY REFUSED (stale): tracked files are modified since "
            f"{tested_sha}, so the tested tree no longer exists: "
            + ", ".join(changed)
            + (" ..." if len(dirty.splitlines()) > 5 else "")
            + ". A tested-tree SHA that does not describe the working tree binds "
            "the close to a tree nobody tested."
        )

    return tested_sha


def action_terminal_verify(activation_uid: str, actor: str, dry_run: bool = False,
                           tested_sha: str | None = None) -> str:
    """Terminal verification. On a complete verdict, dev closure is WELDED here.

    v1.46.0 shipped this as an inline verifier that walked the log and emitted
    verifier_findings. 0a0a6777 §3 makes it the terminal contract of dev-pipeline
    v2: there is no close WorkflowNode to run afterwards, because a close step is
    skippable and a skippable close is how runs end up parked, half-closed, or
    closed on evidence describing a tree that was never tested.

    So a `complete` verdict here binds to one unchanged 40-hex tested-tree SHA
    and invokes closure as a side effect. An incomplete verdict changes nothing
    and closes nothing — the weld is on passing, not on running.
    """
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    decls = get_step_declarations(events)
    replay = _obligations.build_activation_replay_index(events, decls, activation_uid)
    gaps = []
    skip_carried = []
    policy_carried = []
    recomputed = []
    ctx = build_run_context_uids(pr, activation_uid)
    for step_id in decls:
        obl = _obligations.resolve_obligation(
            kind="step",
            replay=replay,
            step_status=state["step_status"],
            consumer_step=step_id,
            producer_step=step_id,
        )
        if obl["disposition"] in (
            _obligations.SATISFIED,
            _obligations.SATISFIED_BY_SKIP,
            _obligations.SATISFIED_BY_POLICY,
        ):
            if obl["disposition"] == _obligations.SATISFIED_BY_SKIP:
                skip_carried.append({
                    "step_id": step_id,
                    "disposition": obl["disposition"],
                    "authorization_span_id": obl.get("authorization_span_id"),
                })
            elif obl["disposition"] == _obligations.SATISFIED_BY_POLICY:
                # F1 step 5 (design r4.1 §13.6): nothing ran and nobody excused
                # it; the bound claim policy made the step not applicable.
                policy_carried.append({
                    "step_id": step_id,
                    "disposition": obl["disposition"],
                })
            continue
        # d7db77d8: revalidate already-complete runs instead of returning early.
        # A step stuck at completed (verify errored before skip-awareness) is
        # re-evaluated through the obligation resolver; a clean recompute counts.
        status = state["step_status"].get(step_id)
        if status == "completed":
            decl = decls[step_id]
            criteria = decl.get("exit_criteria") or []
            if criteria and not decl.get("verification_command"):
                snapshot = build_snapshot(criteria, ctx)
                per_criterion = _evaluate_criteria_with_obligations(
                    criteria, ctx, snapshot, events, state, decls,
                    activation_uid, consumer_step=step_id,
                )
                if all(p["verdict"] == "pass" for p in per_criterion):
                    skip_bits = [
                        p for p in per_criterion
                        if p.get("disposition") in (
                            _obligations.SATISFIED_BY_SKIP,
                            _obligations.WAIVED_BY_SKIP,
                        )
                    ]
                    recomputed.append({
                        "step_id": step_id,
                        "per_criterion": per_criterion,
                        "skip_carried": len(skip_bits),
                    })
                    for p in skip_bits:
                        skip_carried.append({
                            "step_id": step_id,
                            "criterion": p.get("criterion"),
                            "disposition": p.get("disposition"),
                            "producer_step": p.get("producer_step"),
                            "authorization_span_id": p.get("authorization_span_id"),
                        })
                    if not dry_run:
                        # Append-only revalidation receipt (does not rewrite history).
                        parent = events[-1]["span_id"] if events else None
                        receipt = make_event(
                            "verification_receipt", actor, step=step_id,
                            trace_id=activation_uid, parent_span_id=parent,
                            data=stamp_tested_tree({
                                "verifier_role_resolved": "terminal-revalidate",
                                "verdict": "pass",
                                "per_criterion": per_criterion,
                                "rubric_scores": {
                                    "exit_criteria_coverage": 1.0,
                                },
                                "overall_rationale": (
                                    "terminal-verify revalidation (d7db77d8); "
                                    f"{len(skip_bits)} criteria carried by authorized skip"
                                ),
                            }, subject=f"step {step_id!r} (terminal-verify revalidation)"),
                        )
                        append_event(run_folder, receipt)
                        events.append(receipt)
                        state = _derive_policy_state(pr["frontmatter"], events, activation_uid)
                    continue
        gaps.append({
            "step_id": step_id,
            "status": status,
            "disposition": obl["disposition"],
            "rationale": obl.get("rationale"),
        })
    # Refresh state after any append-only revalidation receipts.
    if not dry_run and recomputed:
        state = _derive_policy_state(pr["frontmatter"], read_events(run_folder), activation_uid)
        write_run_state_json(run_folder, pr["frontmatter"], state, activation_uid)
    verdict = "complete" if not gaps else "incomplete_gaps"
    data = {
        "verdict": verdict,
        "gaps": gaps,
        "skip_carried": skip_carried,
        "revalidated_steps": [r["step_id"] for r in recomputed],
        "rubric_scores": {
            "step_completion_coverage": (len(decls) - len(gaps)) / max(len(decls), 1),
        },
    }
    if policy_carried:
        data["policy_carried"] = policy_carried
    # AC3: a passing terminal verdict binds to one unchanged tested tree, and the
    # binding is checked BEFORE anything is written. A refusal must leave the run
    # exactly as it found it.
    if verdict == "complete":
        tested_sha = assert_one_unchanged_tested_sha(VAULT_ROOT, events, tested_sha)
        data["tested_sha"] = tested_sha

    if dry_run:
        return _dry_run_report(
            "terminal-verify",
            f"would emit verifier_findings verdict={verdict!r} (gaps={gaps})"
            + (f" and WELD dev closure at tested_sha={tested_sha}" if verdict == "complete" else ""),
        )
    # A153 finding 2026-08-21: a journal ending in an event with no span_id (e.g.
    # dev_spec_lock_repin) made this KeyError on 271d28d7's close. .get, not [].
    parent = events[-1].get("span_id") if events else None
    ev = make_event("verifier_findings", actor,
                    trace_id=activation_uid, parent_span_id=parent, data=data)
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)

    if verdict != "complete":
        # No weld on an incomplete verdict. Running the terminal step is not the
        # same as passing it, and only passing closes anything.
        return verdict

    # ---- the weld ----------------------------------------------------------
    # Journaled first, then applied. If the process dies between the two, the
    # journal is what makes the transaction recoverable rather than a mystery.
    journal = _write_close_journal(activation_uid, tested_sha, actor)
    closed = run_close_out_hook(
        activation, activation["frontmatter"].get("dev_spec_uid"), actor,
        final_commit=tested_sha,
    )
    # THE CANONICAL CLOSE RECEIPT (argus-a147, stage-4 blocker 3).
    #
    # This used to carry the tested SHA and little else, and fan-in consumed it
    # on that basis. A bare {"event": "dev_closed", "tested_sha": ...} line in
    # any *.jsonl under any run folder satisfied it — so the release's provenance
    # rested on a shape trivial to forge and impossible to cross-check.
    #
    # A receipt now states the WHOLE identity it is closing, so a consumer can
    # verify every link resolves and agrees rather than trusting one field:
    # which spec, which activation, which run, which root, which journal, which
    # tree, and which typed evidence says the ACs passed. Any consumer that can
    # only check one of those is checking nothing.
    activation_fm = activation["frontmatter"]
    dev_spec_uid = activation_fm.get("dev_spec_uid")
    close_ev = make_event(
        "dev_closed", actor, trace_id=activation_uid, parent_span_id=ev["span_id"],
        data={
            # f015d02b8a7e: the shared name. The uniqueness GUARD is
            # deliberately not added here yet -- argus-a185's split ruling:
            # it waits until the runtime harness proves a second close is
            # reachable, because a guard on an unreachable path is dead code
            # that looks like protection.
            "receipt_kind": close_receipt.CANONICAL_RECEIPT_KIND,
            "tested_sha": tested_sha,
            "tested_commit_sha": tested_sha,
            # The identity chain, every link named on the receipt itself.
            "dev_spec_uid": dev_spec_uid,
            "activation_uid": activation_uid,
            "pipeline_run_uid": pr["frontmatter"].get("uid"),
            "activation_root_uid": (activation_fm.get("activation_root_project")
                                    or activation_fm.get("activation_root_uid")),
            "pipeline_uid": pr["frontmatter"].get("pipeline"),
            "closed": closed,
            "journal": str(journal.relative_to(VAULT_ROOT)) if journal else None,
            "welded_by": "terminal-verify",
            "verdict": verdict,
            "note": "Closure is a side effect of terminal verification passing "
                    "(0a0a6777 AC3). There is no close WorkflowNode to skip.",
        },
    )
    append_event(run_folder, close_ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return verdict


#: Local, gitignored journal boundary for recoverable terminal transactions
#: (0a0a6777 committed substrate: .tropo-studio/pipeline-close/).
PIPELINE_CLOSE_JOURNAL_DIR = "pipeline-close"


def _write_close_journal(activation_uid: str, tested_sha: str, actor: str) -> Path | None:
    """Record the intent to close BEFORE closing, so a crash is recoverable.

    A close that writes several records is a transaction, and a transaction with
    no journal has no recovery — it has an operator guessing which half happened.
    Local and gitignored on purpose: this is machine-local recovery state, not
    substrate, and shipping one studio's in-flight transaction to another is the
    class of defect the state-exclusion rule exists for.
    """
    try:
        directory = VAULT_ROOT / ".tropo-studio" / PIPELINE_CLOSE_JOURNAL_DIR
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{activation_uid}.json"
        path.write_text(json.dumps({
            "activation_uid": activation_uid,
            "tested_sha": tested_sha,
            "actor": actor,
            "opened_at": now_iso(),
            "state": "opened",
        }, indent=2) + "\n", encoding="utf-8")
        return path
    except OSError as exc:
        # A journal we cannot write is a recovery path we do not have. Say so and
        # refuse rather than closing something we could not record the intent for.
        raise ValidationError(
            f"TERMINAL VERIFY REFUSED: cannot write the close journal ({exc}). "
            "The close is a multi-record transaction and without a journal a crash "
            "midway leaves no way to tell which half happened."
        )


def action_human_signoff(activation_uid: str, verdict: str, notes: str, actor: str,
                          step_uid: str | None = None,
                          satisfies_criteria: list[str] | None = None) -> str:
    """Record a human signoff on a pipeline run.

    v1.66 S1 full verifier-independence (Argus A102 ed04d931 §A/B/C/D):
    A. Read activated_by from ACTIVATION entry (not pipeline-run frontmatter).
    B. Require step_uid — scope-less signoffs rejected.
    C. Resolve actor + executor to canonical principal UIDs — closes two-label spoof.
    D. Any registered type:principal that is NOT the executor may sign.
    """
    if verdict not in ("accepted", "accepted_with_exceptions", "rejected"):
        raise ContractError(f"invalid signoff verdict {verdict!r}")
    # B: require step_uid
    if not step_uid:
        raise ContractError(
            "human_signoff requires --step <step_uid>; scope-less signoffs rejected. "
            "(v1.66 S1 fix B; ed04d931)"
        )
    activation, pr, run_folder, events, state = load_run(activation_uid)
    # A: read activated_by from the ACTIVATION entry, not the pipeline-run entry
    afm = activation["frontmatter"] if activation else {}
    activated_by = afm.get("activated_by") or pr["frontmatter"].get("activated_by") or ""
    # C: resolve both actor and executor to canonical principal UIDs
    signer_uid = _resolve_principal_uid(actor, VAULT_ROOT)
    executor_uid = _resolve_principal_uid(activated_by, VAULT_ROOT)
    # D: signer must be a registered principal
    if signer_uid is None:
        raise ContractError(
            f"human-signoff actor {actor!r} does not resolve to a registered type:principal "
            f"vault entry; only registered principals may sign. (v1.66 S1 fix D; ed04d931)"
        )
    # C+A: reject if same canonical identity as executor (self-sign via any label)
    #
    # v1.93 NARROW EXEMPTION (argus-a161; metis-g114 raised it, Mike verbatim
    # authorization "go now" 2026-08-29 at the terminal, mid-fire).
    #
    # THE CONTRADICTION THIS RESOLVES: the one-prompt design has MIKE commission
    # and drive the release run, so activation 2e9f4dcd carries
    # activated_by: mike. This gate then refused Mike's own signoff as a
    # self-sign — and he is the only human in the company, so the gate became
    # UNSATISFIABLE. An unsatisfiable gate is a false gate: it stops the work it
    # was built to authorise and prevents nothing.
    #
    # WHAT THE GATE IS ACTUALLY FOR: stopping an AGENT from manufacturing its own
    # independent verification. That is untouched below — an agent principal
    # signing its own run still raises, exactly as before.
    #
    # THE DISCRIMINATOR ALREADY EXISTED. `principal_class` is populated on every
    # principal record (human / agent-executive / agent-concierge) and
    # `_get_principal_class` was written for precisely this — its own docstring
    # says "distinguish human principals from agent principals for
    # verifier-independence exemption logic". It was imported here and never
    # used. Metis proposed keying on `subtype: person`; I checked and NO principal
    # carries that field, so that cure would have refused Mike too. I then briefly
    # added `subtype` myself before finding this helper, and reverted it — a
    # second field asserting a fact that already has one is the sibling-drift
    # defect, not a fix.
    if signer_uid == executor_uid and _get_principal_class(signer_uid, VAULT_ROOT) == "human":
        pass  # human commissioned and drives this run; their key IS the consent gate
    elif signer_uid == executor_uid:
        raise ContractError(
            f"human-signoff refused: {actor!r} (resolved: {signer_uid}) is the pipeline "
            f"executor ({activated_by}, resolved: {executor_uid}); signoff must be independent. "
            f"(v1.66 S1 fix A/C; ed04d931)"
        )
    parent = find_event_span(events, "verifier_findings")
    ev = make_event("human_signoff", actor,
                    step=step_uid,
                    trace_id=activation_uid, parent_span_id=parent,
                    data=_signoff_data(pr, events, get_step_declarations(events), step_uid,
                                       verdict=verdict, signed_by=actor,
                                       signer_principal_uid=signer_uid,
                                       satisfies_criteria=satisfies_criteria, notes=notes,
                                       state=state, activation_uid=activation_uid,
                                       run_folder=run_folder))
    append_event(run_folder, ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)
    return f"signoff:{verdict}"


def check_triggered_pipeline_completion(activation_entry: dict) -> tuple[bool, str]:
    """Returns (allowed, reason). Called before action_complete_workflow permits close.

    Per v1.51 three-pipeline coupling: dev-pipeline activation close is blocked until
    all triggered doc-pipeline + test-pipeline activations reach status:done.
    Legacy cycles without dev_spec_uid are grandfathered (WARN, allow close).
    """
    fm = activation_entry["frontmatter"]
    dev_spec_uid = fm.get("dev_spec_uid")
    if not dev_spec_uid:
        print("[WARN] complete-workflow: no dev_spec_uid on activation; "
              "legacy cycle grandfathered per dev-spec.capsule Rule 7", file=sys.stderr)
        return True, "no-dev-spec-grandfathered"

    dev_spec = read_vault_entry(dev_spec_uid)
    if dev_spec is None:
        print(f"[WARN] complete-workflow: dev_spec_uid {dev_spec_uid!r} does not resolve; "
              "skip coupling check", file=sys.stderr)
        return True, "dev-spec-unresolvable"

    dsf = dev_spec["frontmatter"]
    doc_acts = dsf.get("triggered_doc_activation_uids") or []
    test_acts = dsf.get("triggered_test_activation_uids") or []
    all_triggered = list(doc_acts) + list(test_acts)

    if not all_triggered:
        # v1.66 S5 (e26935da): replace blanket-allow with cascade_disposition enforcement.
        # A retroactively-anchored cycle (empty triggers) must prove docs+tests via a
        # structured cascade_disposition. Pre-S5 grandfather (target_release < 1.66.0)
        # exempts from independence requirement (executor-of-record attestation OK).
        _S5_THRESHOLD = (1, 66, 0)
        try:
            _tr = str(dsf.get("target_release") or "0.0.0").lstrip("v")
            _tr_parts = tuple(int(x) for x in _tr.split("."))
            _is_pre_s5 = _tr_parts < _S5_THRESHOLD
        except (ValueError, TypeError):
            _is_pre_s5 = True  # unparseable → be conservative, grandfather

        _cascade = dsf.get("cascade_disposition")
        if _cascade is None:
            _msg = (
                f"retroactive-anchor: dev-spec {dev_spec_uid!r} has empty "
                f"triggered_*_activation_uids and no cascade_disposition; "
                f"close is BLOCKED until cascade_disposition is declared "
                f"(15c085de; e26935da S5)"
            )
            print(f"[BLOCKED] {_msg}", file=sys.stderr)
            return False, _msg

        # Resolve executor identity for independence check
        _activation_fm = activation_entry["frontmatter"] if activation_entry else {}
        _executor_uid = _resolve_principal_uid(_activation_fm.get("activated_by") or "", VAULT_ROOT)

        def _check_leg(leg_name: str) -> tuple[bool, str]:
            """Validate one cascade_disposition leg (doc or test). Returns (ok, reason)."""
            leg = _cascade.get(leg_name) if isinstance(_cascade, dict) else None
            if leg is None:
                # Missing leg: if the other leg covers it, OK; otherwise block
                return False, (f"cascade_disposition.{leg_name} missing; "
                               f"every cascade leg (doc + test) must be declared")
            mode = leg.get("mode") if isinstance(leg, dict) else None
            if mode == "triggered":
                # triggered mode with empty activation list = contradiction
                leg_acts = dsf.get(f"triggered_{leg_name}_activation_uids") or []
                if not leg_acts:
                    return False, (f"cascade_disposition.{leg_name}.mode=triggered "
                                   f"but triggered_{leg_name}_activation_uids is empty — contradiction")
                return True, "triggered"
            elif mode == "attested":
                evidence_ref = leg.get("evidence_ref") if isinstance(leg, dict) else None
                attested_by = leg.get("attested_by") if isinstance(leg, dict) else None
                if not evidence_ref:
                    return False, (f"cascade_disposition.{leg_name}.mode=attested "
                                   f"but evidence_ref missing")
                if not attested_by:
                    return False, (f"cascade_disposition.{leg_name}.mode=attested "
                                   f"but attested_by missing")
                _attester_uid = _resolve_principal_uid(str(attested_by), VAULT_ROOT)
                if _attester_uid is None:
                    return False, (f"cascade_disposition.{leg_name}.attested_by "
                                   f"{attested_by!r} does not resolve to a registered principal")
                if not _is_pre_s5 and _executor_uid and _attester_uid == _executor_uid:
                    return False, (f"cascade_disposition.{leg_name}: self-attestation refused "
                                   f"— attested_by {attested_by!r} resolves to executor "
                                   f"({_executor_uid}); independence required for v1.66+")
                return True, f"attested:{attested_by}"
            else:
                return False, (f"cascade_disposition.{leg_name}.mode={mode!r} unrecognized; "
                               f"must be triggered or attested")

        _ok_doc, _reason_doc = _check_leg("doc")
        _ok_test, _reason_test = _check_leg("test")
        if not _ok_doc:
            print(f"[BLOCKED] cascade-close-gate doc: {_reason_doc}", file=sys.stderr)
            return False, f"cascade-close-gate doc: {_reason_doc}"
        if not _ok_test:
            print(f"[BLOCKED] cascade-close-gate test: {_reason_test}", file=sys.stderr)
            return False, f"cascade-close-gate test: {_reason_test}"
        return True, f"cascade-attested (doc:{_reason_doc} test:{_reason_test})"

    for act_uid in all_triggered:
        act_entry = read_vault_entry(act_uid)
        if act_entry is None:
            return False, f"triggered activation {act_uid!r} does not resolve"
        fmf = act_entry["frontmatter"]
        # 99e52c18 state-disambiguate fix (L1904 2026-06-09): accept status:retired
        # (the canonical activation terminal) AND the status-terminal set as complete.
        # After the state-disambiguate migration, state:done will be replaced by state:active
        # + status:done — so gating on state=="done" would block ALL completed activations.
        # Gate on STATUS-terminal: retired / done / archived cover all legitimate completions.
        # status:retired (249 activations) IS the canonical activation terminal — MUST accept it.
        _terminal_statuses = {"done", "retired", "archived", "shipped", "closed", "complete"}
        if (fmf.get("status") or "").lower() not in _terminal_statuses:
            return False, (f"triggered activation {act_uid!r} not complete "
                           f"(status: {fmf.get('status')!r}, state: {fmf.get('state')!r})")

    # E7 (v1.53): close-gate enforcement — doc-pipeline activations must have orpheus_disposition_signoff
    # on their linked doc-spec before dev-pipeline can complete.
    # WARN-only at v1.53 (grace cycle per doc-spec.capsule v1.0.1 Check 14); ERROR ratchet at v1.54.
    for act_uid in doc_acts:
        act_entry = read_vault_entry(act_uid)
        if act_entry is None:
            continue
        act_fm = act_entry["frontmatter"]
        # Find the linked doc-spec (triggered_doc_spec_uids on the dev-spec)
        if dev_spec_uid:
            ds_entry = read_vault_entry(dev_spec_uid)
            if ds_entry:
                for spec_uid in (ds_entry["frontmatter"].get("triggered_doc_spec_uids") or []):
                    spec_entry = read_vault_entry(spec_uid)
                    if spec_entry is None:
                        continue
                    sfm = spec_entry["frontmatter"]
                    if sfm.get("type") == "doc-spec" and sfm.get("stage") == "done":
                        if not sfm.get("orpheus_disposition_signoff"):
                            print(
                                f"[WARN] E7 close-gate: doc-spec {spec_uid!r} stage:done but "
                                f"orpheus_disposition_signoff missing "
                                f"(WARN at v1.53; ERROR ratchet v1.54+)",
                                file=sys.stderr,
                            )
                            # v1.53 grace: warn but don't block

    return True, "all-triggered-done"


def _auto_bootstrap_triggered_pipeline(
    triggered_activation_uid: str,
    triggered_pipeline_uid: str,
    actor: str,
    *,
    triggered_by_activation: str | None = None,
    triggered_spec_uid: str | None = None,
    triggered_pipeline_class: str | None = None,
    release_plan_uid: str | None = None,
    release_pipeline_run_uid: str | None = None,
) -> str:
    """E6 (v1.53) — auto-write pipeline-run.capsule instance for triggered doc/test pipelines.

    Dev-pipeline gets pipeline-run substrate via explicit operator bootstrap call.
    Triggered doc-pipeline + test-pipeline activations get it automatically at trigger-step
    fire time — no operator action required. Mirrors action_bootstrap without contract negotiation.

    Returns the minted pipeline-run UID, or "" on failure (non-fatal; logged to stderr).
    """
    try:
        act = read_vault_entry(triggered_activation_uid)
        if act is None:
            print(f"[WARN] E6 auto-bootstrap: triggered activation {triggered_activation_uid!r} not found",
                  file=sys.stderr)
            return ""
        pipeline_def = read_vault_entry(triggered_pipeline_uid)
        if pipeline_def is None:
            print(f"[WARN] E6 auto-bootstrap: triggered pipeline {triggered_pipeline_uid!r} not found",
                  file=sys.stderr)
            return ""

        afm = act["frontmatter"]
        pdf = pipeline_def["frontmatter"]
        pipeline_name = pdf.get("name", "pipeline").lower().replace(" ", "-").replace("/", "-")
        pipeline_name = re.sub(r"[^a-z0-9-]", "", pipeline_name) or "pipeline"

        existing_uids = load_existing_uids()
        pr_uid = mint_uid(existing_uids)
        run_folder_rel = f"vault/pipeline-runs/{pipeline_name}-{pr_uid}-{TODAY}"
        run_folder_abs = VAULT_ROOT / run_folder_rel
        run_folder_abs.mkdir(parents=True, exist_ok=True)
        (run_folder_abs / "artifacts").mkdir(exist_ok=True)

        pr_fm = {
            "uid": pr_uid,
            "type": "pipeline-run",
            "title": f"{pdf.get('name', pipeline_name)} — Run {TODAY} (auto-triggered)",  # R2 nav render-safety (argus-a110 2026-06-12)
            "name": f"{pdf.get('name', pipeline_name)} — Run {TODAY} (auto-triggered)",
            "pipeline": triggered_pipeline_uid,
            "pipeline_version": pdf.get("version") or "0.0.0",
            "substrate_authored_by": triggered_activation_uid,
            "triggered_by_activation": triggered_by_activation,
            "triggered_spec_uid": triggered_spec_uid,
            "triggered_pipeline_class": triggered_pipeline_class,
            "release_plan_uid": release_plan_uid,
            "release_pipeline_run_uid": release_pipeline_run_uid,
            "status": "active",
            "state": "active",
            "current_step": None,
            "members": [],
            "owner": actor,
            "principal": actor,
            "authorized_by": actor,
            "started_at": now_iso(),
            "current_step_entered_at": now_iso(),
            "run_folder": run_folder_rel,
            "member_snapshot_mode": "live",
            "restart_strategy": "manual",
            "schema_version": SCHEMA_VERSION,
            "created": TODAY,
            "created_by": SCRIPT_NAME,
            "modified": TODAY,
            "modified_by": SCRIPT_NAME,
            "tags": ["pipeline-run", "v2-0-shape", "auto-triggered", "e6-v1-53"],
        }
        body = f"""# {pr_fm['name']}

*Auto-bootstrapped by pipeline-runtime.py trigger-step (E6 v1.53). No operator bootstrap required.*

**Triggered activation:** [{triggered_activation_uid}](../files/{triggered_activation_uid}.md)
**Pipeline:** [{triggered_pipeline_uid}](../files/{triggered_pipeline_uid}.md) v{pr_fm['pipeline_version']}
**Run folder:** `{run_folder_rel}/`
"""
        # f015f19b6aa0 item 3: this path normally mints a fresh uid, so there is
        # usually nothing to preserve — but "usually" is not a census answer, and
        # a re-trigger over an existing uid would destroy exactly as bootstrap did.
        body, _preserve_warns = body_preserving_rewrite(pr_uid, body)
        for _w in _preserve_warns:
            print(f"[WARN] {_w}", file=sys.stderr)
        write_vault_entry(pr_uid, pr_fm, body)

        (run_folder_abs / "definition.md").write_text(
            f"# Pipeline-Run Definition\n\nSee vault entry [{pr_uid}](../../files/{pr_uid}.md).\n")
        parent_context = (
            f"release-pipeline run {release_pipeline_run_uid}"
            if release_pipeline_run_uid else "dev-pipeline"
        )
        (run_folder_abs / "context.md").write_text(
            f"# Run Context\n\nAuto-triggered by {parent_context} at trigger-step. "
            f"Actor: {actor}.\n")
        (run_folder_abs / "thread.md").write_text(
            "# LLM Working Memory\n\n*Append-only by convention.*\n")

        # Seed run_created event
        run_ev = make_event("run_created", actor,
                            trace_id=triggered_activation_uid, parent_span_id=None,
                            data={"pipeline_uid": triggered_pipeline_uid,
                                  "pipeline_run_uid": pr_uid,
                                  "auto_triggered": True,
                                  # self-describing seed (argus-a169 2026-09-04): the owner's
                                  # bootstrap adopts it; see _pending_lock_run_created
                                  "bootstrap_pending": True,
                                  "activation_uid": triggered_activation_uid,
                                  "subject_kind": triggered_pipeline_class,
                                  "subject_uid": triggered_spec_uid})
        append_event(run_folder_abs, run_ev)
        print(f"  [E6] auto-bootstrapped pipeline-run {pr_uid!r} for triggered {pipeline_name}",
              file=sys.stderr)
        return pr_uid
    except Exception as e:
        print(f"[WARN] E6 auto-bootstrap failed for {triggered_activation_uid!r}: {e}",
              file=sys.stderr)
        return ""


_TRIGGER_STEP_CONTRACTS = {
    "0cf86ea5": ("doc-pipeline", _DOC_PIPELINE_UID, "doc-spec"),
    "4f64ec3c": ("test-pipeline", _TEST_PIPELINE_UID, "test-spec"),
}


def _prepare_release_triggered_spec(
    triggered_spec_uid: str,
    triggered_spec_body: str,
    pipeline_class: str,
    provenance,
) -> tuple[dict, str]:
    """Validate a trigger input and bind it to the existing release identity."""
    match = _FRONTMATTER_RE.match(triggered_spec_body)
    if not match:
        raise ValidationError(
            "triggered spec body must contain valid YAML frontmatter")
    try:
        frontmatter = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        raise ValidationError(f"triggered spec frontmatter is invalid YAML: {exc}")
    if not isinstance(frontmatter, dict):
        raise ValidationError("triggered spec frontmatter must be a mapping")

    expected_type = "doc-spec" if pipeline_class == "doc-pipeline" else "test-spec"
    if str(frontmatter.get("uid") or "") != triggered_spec_uid:
        raise ValidationError(
            f"triggered spec UID mismatch: CLI names {triggered_spec_uid!r}, "
            f"frontmatter names {frontmatter.get('uid')!r}")
    if str(frontmatter.get("type") or "") != expected_type:
        raise ValidationError(
            f"{pipeline_class} requires type:{expected_type}; triggered spec "
            f"{triggered_spec_uid} is type:{frontmatter.get('type')}")
    if frontmatter.get("triggered_by_dev_cycle"):
        raise ValidationError(
            f"release-opened {expected_type} {triggered_spec_uid} declares "
            "triggered_by_dev_cycle; AC6 provenance is release-run/plan, never "
            "two owners"
        )

    bindings = {
        "triggered_by_release_pipeline": provenance.activation_uid,
        "release_plan_uid": provenance.release_plan_uid,
        "release_pipeline_run_uid": provenance.release_run_uid,
    }
    for field, expected in bindings.items():
        declared = frontmatter.get(field)
        if declared is not None and str(declared) != expected:
            raise ValidationError(
                f"triggered spec {triggered_spec_uid} declares {field}="
                f"{declared!r}, not resolved release provenance {expected!r}")
        frontmatter[field] = expected

    fm_yaml = yaml.dump(
        _coerce_uid_fields_to_str(frontmatter),
        Dumper=_NoAliasSafeDumper,
        default_flow_style=False,
        sort_keys=False,
        allow_unicode=True,
        width=200,
    )
    return frontmatter, f"---\n{fm_yaml}---\n{match.group(2)}"


def action_trigger_step(
    activation_uid: str,
    step_uid: str,
    triggered_spec_uid: str,
    triggered_spec_body: str,
    triggered_pipeline_uid: str,
    pipeline_class: str,
    actor: str,
    dry_run: bool = False,
) -> dict:
    """Release Assemble doc/test trigger-step handler.

    Sequence (0a0a6777 AC6, using the existing release-leg provenance):
    1. O_EXCL atomic create of triggered-spec file (race surface 1)
    2. Spawn pipeline-activate.py to open doc/test pipeline activation
    3. Bind the spec, activation, and child run to the release activation/run/plan
    4. Record the leg on the parent release run's event stream
    Returns: {"triggered_spec_uid": ..., "triggered_activation_uid": ...}
    """
    if not re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", triggered_spec_uid):  # accepts-both
        raise ValidationError(f"--triggered-spec-uid must be 8-hex; got {triggered_spec_uid!r}")
    if not re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", triggered_pipeline_uid):  # accepts-both
        raise ValidationError(f"--triggered-pipeline-uid must be 8-hex; got {triggered_pipeline_uid!r}")
    if pipeline_class not in ("doc-pipeline", "test-pipeline"):
        raise ValidationError(
            f"--pipeline-class must be doc-pipeline or test-pipeline; got {pipeline_class!r}")

    contract = _TRIGGER_STEP_CONTRACTS.get(step_uid)
    if contract is None:
        raise ValidationError(
            f"step {step_uid!r} is not a release doc/test trigger step")
    expected_class, expected_pipeline_uid, _expected_spec_type = contract
    if pipeline_class != expected_class or triggered_pipeline_uid != expected_pipeline_uid:
        raise ValidationError(
            f"trigger step {step_uid} requires class={expected_class!r} and "
            f"pipeline={expected_pipeline_uid!r}; got class={pipeline_class!r}, "
            f"pipeline={triggered_pipeline_uid!r}")

    # AC6 RUNTIME BELT (0a0a6777; argus-a148 Stage-5 answer 2, Mike-locked).
    #
    # "Dev runs never trigger them." AC1 already takes the doc/test triggers out
    # of the dev graph, and a graph edit only governs the paths that READ the
    # graph — a leftover call site, a hand-run CLI, or a frozen v1 run still
    # holds the old shape and would open a cascade anyway. Topology and runtime,
    # not either alone.
    #
    # Provenance comes from the PARENT PIPELINE-RUN rather than the activation's
    # own dev-cycle fields (contract §5: trigger provenance generalizes from
    # dev-cycle to parent pipeline-run). That is also what makes the check
    # possible: the activation cannot say which pipeline it belongs to in a way
    # a dev activation would fail, but its run can.
    from lib import release_legs as _legs

    activation, parent_run, parent_run_folder, parent_events, parent_state = load_run(
        activation_uid, dry_run=dry_run)
    provenance = _legs.resolve_release_trigger_provenance(
        activation["frontmatter"], parent_run["frontmatter"],
        RELEASE_PIPELINE_ROOT_UID, read_vault_entry)
    triggered_spec_fm, triggered_spec_body = _prepare_release_triggered_spec(
        triggered_spec_uid, triggered_spec_body, pipeline_class, provenance)

    declarations = get_step_declarations(parent_events)
    eligible = compute_eligible_steps(
        parent_state, declarations, events=parent_events,
        activation_uid=activation_uid,
        applicability=_policy_applicability(parent_state))
    if step_uid not in declarations:
        raise ValidationError(f"step {step_uid!r} not in activation contract")
    if step_uid not in eligible:
        raise ContractError(
            f"trigger step {step_uid!r} is not eligible in release run "
            f"{provenance.release_run_uid!r}")

    # B5 (v1.62): single-cascade idempotency — refuse a second trigger-step for the same
    # pipeline-class on this release run. Exactly one live doc + test activation per run.
    # Closes the v1.61 phantom-duplicate class where re-fires created orphaned cascade activations.
    #
    # STATUS-AWARE FIX (Argus A129 ruling 2026-07-09, event 00006039 — v1.84.1 close-out
    # remediation, same arc as the auto-heal parity fix / 974b08ad): the original check
    # refused on ANY non-empty existing_acts list, forever, regardless of whether those
    # activations were still live. Its own error message promised a remedy ("retire the
    # existing cascade activation first") that the code never actually implemented — neither
    # mark-superseded nor a status-retire mutates this list, so retiring a stuck cascade could
    # never actually unblock a re-trigger. TRUE invariant B5 wants: exactly one ACTIVE cascade
    # per dev-run, not one-ever-for-all-time (confirmed sanctioned pattern: dev-pipeline-
    # 13092876 legitimately re-fired its test trigger 3 times in one run). Fix: filter
    # existing_acts to only NON-terminal (still-live) activations before refusing — mirrors
    # check_triggered_pipeline_completion's own terminal-status set (~L2404) so both checks
    # agree on what "done with this cascade" means. Same class as the terminal-state-awareness
    # fix already landed on the member_of D7 gate (a gate must not count a retired/superseded
    # record the same as a live one).
    existing_acts = [
        str((event.get("data") or {}).get("triggered_activation_uid"))
        for event in parent_events
        if (event.get("data") or {}).get("pipeline_class") == pipeline_class
        and (event.get("data") or {}).get("triggered_activation_uid")
    ]
    # Preserve the historical B5 read path for a grandfathered fixture carrying
    # dev-spec coupling fields, but release mode never writes those fields.
    dev_spec_uid = activation["frontmatter"].get("dev_spec_uid")
    ds_entry = read_vault_entry(str(dev_spec_uid)) if dev_spec_uid else None
    if ds_entry:
        key = ("triggered_doc_activation_uids"
               if pipeline_class == "doc-pipeline"
               else "triggered_test_activation_uids")
        existing_acts.extend(str(uid) for uid in
                             (ds_entry["frontmatter"].get(key) or []))
    _b5_terminal_statuses = {"done", "retired", "archived", "shipped", "closed", "complete"}
    _live_acts = []
    for _act_uid in dict.fromkeys(existing_acts):
        _act_entry = read_vault_entry(_act_uid)
        _act_status = (
            ((_act_entry or {}).get("frontmatter") or {}).get("status") or ""
        ).lower()
        if _act_status not in _b5_terminal_statuses:
            _live_acts.append(_act_uid)
    if _live_acts:
        raise ContractError(
            f"B5 single-cascade refused: {pipeline_class} already has a live "
            f"activation in release run {provenance.release_run_uid}: {_live_acts}. "
            "Retire the existing cascade activation before re-triggering."
        )

    triggered_spec_path = VAULT_FILES / f"{triggered_spec_uid}.md"

    # aaf96178 fix (Talos 2026-07-05): dry-run must short-circuit BEFORE the O_EXCL
    # create below. Pre-fix, this block unconditionally attempted the real atomic
    # file create regardless of dry_run — the ONLY check for dry_run lived further
    # down, after the write had already landed for any triggered_spec_uid that did
    # not already exist on disk. That made trigger-step's own "canonical" dry-run
    # pattern a partial no-op in exactly the class of bug this ticket is about.
    # dry-run inspects current disk state (best-effort; no O_EXCL atomicity needed
    # since nothing is committed) and returns without touching the filesystem.
    if dry_run:
        if triggered_spec_path.is_file():
            existing = read_vault_entry(triggered_spec_uid)
            existing_fm = (existing or {}).get("frontmatter") or {}
            owner = existing_fm.get("release_pipeline_run_uid")
            same_release = (
                str(owner or "") == provenance.release_run_uid
                and str(existing_fm.get("release_plan_uid") or "")
                == provenance.release_plan_uid
            )
            if existing and same_release:
                spec_banner = (f"trigger-step idempotent: {triggered_spec_uid!r} already created "
                                f"by this release run")
            elif owner is None:
                spec_banner = (f"trigger-step would claim orphaned spec {triggered_spec_uid!r} "
                                f"for release run {provenance.release_run_uid!r} (was unowned)")
            else:
                raise ContractError(
                    f"trigger-step collision: {triggered_spec_uid!r} owned by release "
                    f"run {owner!r}, not {provenance.release_run_uid!r}")
        else:
            spec_banner = (f"trigger-step would create spec {triggered_spec_uid!r} "
                            f"({len(triggered_spec_body)} bytes)")
        # Return value must itself carry the "[DRY-RUN]" marker (not just the stderr
        # print), same discipline as _dry_run_report — a caller that only inspects the
        # returned dict (e.g. via --json) previously saw a plain success shape
        # indistinguishable from a real trigger, with no in-band preview signal.
        banner = _dry_run_report(
            "trigger-step",
            f"{spec_banner}; would activate pipeline {triggered_pipeline_uid!r} "
            f"(class={pipeline_class!r}) for release plan "
            f"{provenance.release_plan_uid!r}/run {provenance.release_run_uid!r}",
        )
        return {"dry_run": True, "triggered_spec_uid": triggered_spec_uid,
                "triggered_activation_uid": "dry-run", "banner": banner}

    # Race surface 1: O_EXCL atomic create — fail if another process beat us
    try:
        fd = os.open(str(triggered_spec_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w") as f:
            f.write(triggered_spec_body)
    except FileExistsError:
        existing = read_vault_entry(triggered_spec_uid)
        existing_fm = (existing or {}).get("frontmatter") or {}
        same_release = (
            str(existing_fm.get("release_pipeline_run_uid") or "")
            == provenance.release_run_uid
            and str(existing_fm.get("release_plan_uid") or "")
            == provenance.release_plan_uid
        )
        if existing and same_release:
            print(f"[INFO] trigger-step idempotent: {triggered_spec_uid!r} already created by this release",
                  file=sys.stderr)
            existing_act_uid = existing_fm.get("triggered_activation_uid")
            if existing_act_uid:
                return {"triggered_spec_uid": triggered_spec_uid,
                        "triggered_activation_uid": existing_act_uid}
            raise ContractError(
                f"trigger-step partial failure: {triggered_spec_uid!r} exists (same release) but "
                f"triggered_activation_uid field missing — spec authored but activation not yet spawned; "
                f"manual recovery needed (delete {triggered_spec_uid}.md and retry)"
            )
        owner = existing_fm.get("release_pipeline_run_uid")
        if owner is None:
            print(f"[INFO] trigger-step: claiming orphaned spec "
                  f"{triggered_spec_uid!r} for release run "
                  f"{provenance.release_run_uid!r} (was unowned)", file=sys.stderr)
            orphan_body = (
                f"---\n{yaml.dump(existing_fm, Dumper=_NoAliasSafeDumper, sort_keys=False)}"
                f"---\n{existing.get('body', '')}"
            )
            claimed_fm, claimed_body = _prepare_release_triggered_spec(
                triggered_spec_uid, orphan_body, pipeline_class, provenance)
            write_vault_entry(
                triggered_spec_uid, claimed_fm,
                _FRONTMATTER_RE.match(claimed_body).group(2))
        else:
            raise ContractError(
                f"trigger-step collision: {triggered_spec_uid!r} owned by release run "
                f"{owner!r}, not {provenance.release_run_uid!r}")

    # Spawn pipeline-activate.py for the triggered pipeline class.
    # Pass --rollback-manifest to a trigger-scoped path so pipeline-activate treats
    # itself as a non-root-invocation — bypasses the root-level idempotency guard
    # (which only fires on root calls to prevent operator re-fires, not engine-triggered ones).
    activate_script = _TOOLS / "e337f1dd.py"  # pipeline-activate
    trigger_manifest_dir = (VAULT_ROOT / "playbook-runs"
                            / f"trigger-step-{triggered_pipeline_uid}-{activation_uid[:6]}-{TODAY}")
    trigger_manifest_dir.mkdir(parents=True, exist_ok=True)
    trigger_manifest_path = trigger_manifest_dir / "cascade-rollback.jsonl"
    try:
        result = subprocess.run(
            [sys.executable, str(activate_script),
             "--pipeline-uid", triggered_pipeline_uid,
             "--activated-by", actor,
             "--cycle-context", f"triggered-by-release-run:{provenance.release_run_uid}",
             "--triggered-by-activation", provenance.activation_uid,
             "--triggered-spec-uid", triggered_spec_uid,
             "--triggered-pipeline-class", pipeline_class,
             "--release-plan-uid", provenance.release_plan_uid,
             "--release-pipeline-run-uid", provenance.release_run_uid,
             "--rollback-manifest", str(trigger_manifest_path)],
            capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired:
        raise ContractError("pipeline-activate.py timed out after 30s during trigger-step")
    if result.returncode != 0:
        raise ContractError(
            f"pipeline-activate.py failed (exit {result.returncode}): {result.stderr.strip()}")
    triggered_activation_uid = result.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{8}(?:[0-9a-f]{4})?", triggered_activation_uid):  # accepts-both
        raise ContractError(
            f"pipeline-activate.py returned invalid activation UID: {triggered_activation_uid!r}")

    spec_entry = read_vault_entry(triggered_spec_uid)
    if spec_entry is None:
        raise ContractError(
            f"triggered spec {triggered_spec_uid} disappeared after activation")
    spec_fm = spec_entry["frontmatter"]
    spec_fm["triggered_activation_uid"] = triggered_activation_uid
    spec_fm["modified"] = TODAY
    spec_fm["modified_by"] = SCRIPT_NAME
    write_vault_entry(triggered_spec_uid, spec_fm, spec_entry.get("body", ""))

    # E6 (v1.53): auto-write pipeline-run.capsule instance for the triggered doc/test pipeline.
    # Dev-pipeline gets pipeline-run via explicit operator bootstrap; triggered pipelines get it here.
    triggered_run_uid = _auto_bootstrap_triggered_pipeline(
        triggered_activation_uid, triggered_pipeline_uid, actor,
        triggered_by_activation=provenance.activation_uid,
        triggered_spec_uid=triggered_spec_uid,
        triggered_pipeline_class=pipeline_class,
        release_plan_uid=provenance.release_plan_uid,
        release_pipeline_run_uid=provenance.release_run_uid,
    )
    if not triggered_run_uid:
        raise ContractError(
            f"triggered activation {triggered_activation_uid!r} opened, but its "
            "pipeline-run did not bootstrap; release leg provenance is incomplete"
        )

    # Emit step lifecycle events atomically (pipeline-run.capsule v2.0 §Check 14).
    # trigger-step is a single substrate-changing action; the full step lifecycle
    # (started → completed → verified) fires here because the substrate work is
    # already done above and there is no human-verify gate on a trigger-step.
    activation_entry, pr, run_folder, events, state = load_run(activation_uid)
    artifact_links = [
        f"triggered_spec:{triggered_spec_uid}",
        f"triggered_activation:{triggered_activation_uid}",
    ]
    # step_started
    ev_started = make_event("step_started", actor, step=step_uid,
                            trace_id=activation_uid, parent_span_id=None, data={})
    append_event(run_folder, ev_started)
    # step_completed (with artifact_links pointing to the two new vault entries)
    ev_completed = make_event("step_completed", actor, step=step_uid,
                              trace_id=activation_uid,
                              parent_span_id=ev_started["span_id"],
                              data={
                                  "artifact_links": artifact_links,
                                  "pipeline_class": pipeline_class,
                                  "triggered_spec_uid": triggered_spec_uid,
                                  "triggered_activation_uid": triggered_activation_uid,
                                  "release_plan_uid": provenance.release_plan_uid,
                                  "release_pipeline_run_uid": provenance.release_run_uid,
                              })
    append_event(run_folder, ev_completed)
    # verification_receipt — verdict:pass (trigger-step has no human verify gate;
    # substrate writes above are the verifiable exit criterion)
    ev_receipt = make_event("verification_receipt", actor, step=step_uid,
                            trace_id=activation_uid,
                            parent_span_id=ev_completed["span_id"],
                            data=stamp_tested_tree({
                                "verifier_role_resolved": "same-as-executor",
                                "verdict": "pass",
                                "per_criterion": [],
                                "rubric_scores": {"exit_criteria_coverage": 1.0},
                                "overall_rationale": "trigger-step substrate writes verified: "
                                                     f"spec {triggered_spec_uid} created + "
                                                     f"activation {triggered_activation_uid} spawned",
                            }, subject=f"step {step_uid!r} (trigger-step)"))
    append_event(run_folder, ev_receipt)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)

    return {"triggered_spec_uid": triggered_spec_uid,
            "triggered_activation_uid": triggered_activation_uid,
            "triggered_pipeline_run_uid": triggered_run_uid}


#: Entry types that carry a verdict, so "the ACs passed" is a claim the file
#: can actually make. Mirrors tropo-lock-release-plan's EVIDENCE_TYPES: fan-in
#: is the consumer, and closure writing evidence the consumer rejects would be
#: a weld that produces a fan-in-shaped lie.
ACCEPTANCE_EVIDENCE_TYPES = frozenset({
    "completion-report", "test-spec", "release", "vela-test-plan",
    "verification-report",
})
ACCEPTANCE_PASSING_VERDICTS = frozenset({
    "pass", "passed", "complete", "done", "shipped", "green", "accepted",
})


def discover_acceptance_evidence(dev_spec_uid: str, activation_uid: str) -> list[str]:
    """Typed PASSING evidence bound to this cycle, or an empty list.

    Discovery rather than declaration, because the binding already exists in
    substrate: a paired test-spec names the cycle that triggered it. Requiring
    an author to also hand-list it would make the weld depend on a step someone
    can forget, and a forgotten list is indistinguishable from no evidence.

    Evidence already declared on the dev-spec is honored first — an explicit
    binding is a stronger statement than a discovered one.
    """
    found: list[str] = []
    spec = read_vault_entry(dev_spec_uid)
    declared = (spec or {}).get("frontmatter", {}).get("acceptance_evidence") or []
    for uid in [str(u) for u in declared]:
        if _is_typed_passing_evidence(uid):
            found.append(uid)

    for path in sorted(VAULT_FILES.glob("*.md")):
        uid = path.stem
        if uid in found:
            continue
        entry = read_vault_entry(uid)
        if entry is None:
            continue
        fm = entry["frontmatter"]
        binds_here = (
            str(fm.get("triggered_by_dev_cycle") or "") == str(activation_uid)
            or str(fm.get("triggering_dev_spec") or "") == str(dev_spec_uid)
        )
        if binds_here and _is_typed_passing_evidence(uid, fm):
            found.append(uid)
    return found


def _is_typed_passing_evidence(uid: str, fm: dict | None = None) -> bool:
    if fm is None:
        entry = read_vault_entry(uid)
        if entry is None:
            return False
        fm = entry["frontmatter"]
    if str(fm.get("type") or "") not in ACCEPTANCE_EVIDENCE_TYPES:
        return False
    verdict = str(fm.get("verdict") or fm.get("status") or "").strip().lower()
    return verdict in ACCEPTANCE_PASSING_VERDICTS


def _governed_completion_report_uid(activation_uid: str) -> str:
    """One report per cycle, addressed by the cycle it reports on.

    Derived rather than minted at random so a retry finds the report it already
    wrote instead of creating a second one — the difference between an
    idempotent transaction and a duplicating one.
    """
    return hashlib.sha256(f"completion-report:{activation_uid}".encode()).hexdigest()[:8]


def ensure_releasable_dev_closure(
    activation: dict, dev_spec_uid: str | None, actor: str,
    run_folder: Path, events: list[dict], *, dry_run: bool = False,
    release_run_uid: str = "",
) -> dict:
    """The fan-in weld: done dev-spec + governed report + typed evidence.

    Before this, a real cycle finished with the run complete, the activation
    retired and the root archived, while the dev-spec stayed `locked` with no
    completion report and no acceptance evidence — the exact three bindings
    `gather_row` requires. Fan-in then refused finished work, which is why
    Compact-Continue's genuinely closed cycle could not be released.

    Ordering is deliberate: the report is written BEFORE the dev-spec flip, so a
    crash between them leaves a spec that is still `locked` — refused by fan-in,
    and recoverable by retry — rather than a `done` spec pointing at a report
    that does not exist, which reads as fannable and is not.

    `release_run_uid` is passed straight through to `render_completion_report`,
    which needs it to bind release-verification-receipts to the bytes this run
    actually ships (S4-2). Every caller holds the pipeline-run entry, so it is
    threaded rather than re-resolved here.
    """
    activation_uid = str(activation["frontmatter"].get("uid") or "")
    if not dev_spec_uid:
        return {"skipped": "no dev-spec on this activation"}

    spec_entry = read_vault_entry(dev_spec_uid)
    if spec_entry is None:
        return {"skipped": f"dev-spec {dev_spec_uid} does not resolve"}

    evidence = discover_acceptance_evidence(dev_spec_uid, activation_uid)
    if not evidence:
        raise ValidationError(
            f"CLOSURE REFUSED: dev-spec {dev_spec_uid} has no typed PASSING "
            f"acceptance evidence bound to activation {activation_uid}. The "
            "completion report says the run ENDED; acceptance evidence says the "
            "ACs PASSED, and closing without the second produces a cycle that "
            "fans in looking identical to one that passed. Cure: land the paired "
            f"test-spec at status:done with triggered_by_dev_cycle: {activation_uid}, "
            f"or declare acceptance_evidence on {dev_spec_uid}."
        )

    report_uid = _governed_completion_report_uid(activation_uid)
    plan = {
        "dev_spec_uid": dev_spec_uid,
        "completion_report_uid": report_uid,
        "acceptance_evidence": evidence,
    }
    if dry_run:
        return plan

    spec_fm = spec_entry["frontmatter"]
    already = (
        str(spec_fm.get("status") or "") == "done"
        and str(spec_fm.get("completion_report_uid") or "") == report_uid
        and (VAULT_FILES / f"{report_uid}.md").is_file()
        and list(spec_fm.get("acceptance_evidence") or []) == evidence
    )
    if already:
        plan["converged"] = True
        return plan

    if not (VAULT_FILES / f"{report_uid}.md").is_file():
        write_vault_entry(report_uid, {
            "uid": report_uid,
            "type": "completion-report",
            "title": f"Completion report — {dev_spec_uid} (activation {activation_uid})",
            "status": "done",
            "verdict": "pass",
            "state": "active",
            "reports_on_dev_spec": dev_spec_uid,
            "reports_on_activation": activation_uid,
            "acceptance_evidence": list(evidence),
            "created": TODAY,
            "created_by": actor,
            "modified": TODAY,
            "modified_by": SCRIPT_NAME,
        }, render_completion_report(activation_uid, run_folder, events,
                                    release_run_uid=release_run_uid,
                                    #: A179 item 3 / design r4.1 §4: this caller
                                    #: wants the STRING for the governed entry's
                                    #: body. Its incidental write re-rendered
                                    #: completion-report.md over the one
                                    #: action_complete_workflow had just written
                                    #: — and this call is handed no policy_state,
                                    #: so on a release run the file on disk lost
                                    #: the policy sections. The writer is the
                                    #: terminal; this is a pure preview.
                                    write=False))

    spec_fm["status"] = "done"
    spec_fm["completion_report_uid"] = report_uid
    spec_fm["acceptance_evidence"] = list(evidence)
    spec_fm["modified"] = TODAY
    spec_fm["modified_by"] = SCRIPT_NAME
    write_vault_entry(dev_spec_uid, spec_fm, spec_entry["body"])
    return plan


_POST_TEST_EVIDENCE_SPEC_KEYS = frozenset({
    "acceptance_evidence", "cascade_disposition", "modified", "modified_by",
})


def _parse_governed_entry_text(text: str, path: str) -> tuple[dict, str]:
    match = _FRONTMATTER_RE.match(text)
    if match is None:
        raise ValidationError(
            f"POST-TEST EVIDENCE REFUSED: {path} has no parseable frontmatter")
    try:
        frontmatter = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        raise ValidationError(
            f"POST-TEST EVIDENCE REFUSED: {path} has invalid YAML: {exc}") from exc
    if not isinstance(frontmatter, dict):
        raise ValidationError(
            f"POST-TEST EVIDENCE REFUSED: {path} frontmatter is not an object")
    return frontmatter, match.group(2)


def _git_file_at(vault_root: Path, commit: str, path: str) -> str:
    return _git(vault_root, "show", f"{commit}:{path}")


def assert_post_test_evidence_descendant(
    tested_sha: str, head: str, dev_spec_uid: str, activation_uid: str,
) -> None:
    """Accept only a proven post-test evidence layer above the tested tree.

    A verification report cannot name the commit containing itself without an
    infinite amend/re-test loop. The safe shape is therefore two-layered:

      tested tree -> immutable report + dev-spec evidence binding -> close

    This is not an ancestry escape hatch. Every committed byte between the
    receipt and HEAD is classified semantically: new passing verification
    reports must name the receipt's tested commit, and existing dev-specs may
    change only their evidence/cascade metadata while retaining their bodies.
    Any executable, product, schema, lifecycle, or arbitrary markdown change
    refuses. The generated dirty counter is admitted only for its monotonic
    counter field.
    """
    ancestry = subprocess.run(
        ["git", "merge-base", "--is-ancestor", tested_sha, head],
        cwd=str(VAULT_ROOT), capture_output=True, text=True, timeout=60,
    )
    if ancestry.returncode != 0:
        raise ValidationError(
            f"POST-TEST EVIDENCE REFUSED: tested tree {tested_sha[:12]} is not "
            f"an ancestor of current HEAD {head[:12]}")

    raw_delta = _git(
        VAULT_ROOT, "diff", "--name-status", "--no-renames",
        f"{tested_sha}..{head}",
    )
    changes: list[tuple[str, str]] = []
    for line in raw_delta.splitlines():
        pieces = line.split("\t", 1)
        if len(pieces) != 2:
            raise ValidationError(
                f"POST-TEST EVIDENCE REFUSED: cannot classify git delta line {line!r}")
        changes.append((pieces[0], pieces[1]))
    if not changes:
        raise ValidationError(
            "POST-TEST EVIDENCE REFUSED: HEAD differs from the tested SHA but "
            "the committed delta is empty")

    changed_specs: dict[str, dict] = {}
    reports: dict[str, dict] = {}
    for status, path in changes:
        if path == ".tropo-studio/dirty-counter.json":
            if status != "M":
                raise ValidationError(
                    f"POST-TEST EVIDENCE REFUSED: dirty counter change is {status}, not M")
            try:
                old_counter = json.loads(_git_file_at(VAULT_ROOT, tested_sha, path))
                new_counter = json.loads(_git_file_at(VAULT_ROOT, head, path))
            except (json.JSONDecodeError, ValidationError) as exc:
                raise ValidationError(
                    f"POST-TEST EVIDENCE REFUSED: cannot validate {path}: {exc}") from exc
            changed_keys = {
                key for key in set(old_counter) | set(new_counter)
                if old_counter.get(key) != new_counter.get(key)
            }
            old_writes = old_counter.get("writes_since_full_rebuild")
            new_writes = new_counter.get("writes_since_full_rebuild")
            if changed_keys != {"writes_since_full_rebuild"} or not (
                isinstance(old_writes, int) and isinstance(new_writes, int)
                and new_writes >= old_writes
            ):
                raise ValidationError(
                    f"POST-TEST EVIDENCE REFUSED: {path} changed beyond its "
                    "monotonic writes_since_full_rebuild projection")
            continue

        match = re.fullmatch(r"vault/files/([0-9a-f]{8}(?:[0-9a-f]{4})?)\.md", path)  # accepts-both
        if match is None:
            raise ValidationError(
                f"POST-TEST EVIDENCE REFUSED: {path} is not governed evidence metadata")
        uid = match.group(1)
        current_fm, current_body = _parse_governed_entry_text(
            _git_file_at(VAULT_ROOT, head, path), path)
        entry_type = str(current_fm.get("type") or "")

        if status == "A":
            verdict = str(
                current_fm.get("verdict") or current_fm.get("status") or ""
            ).strip().lower()
            if entry_type != "verification-report" or verdict not in (
                ACCEPTANCE_PASSING_VERDICTS
            ):
                raise ValidationError(
                    f"POST-TEST EVIDENCE REFUSED: new {path} is not a passing "
                    "verification-report")
            if str(current_fm.get("uid") or "") != uid:
                raise ValidationError(
                    f"POST-TEST EVIDENCE REFUSED: {path} UID disagrees with its filename")
            if str(current_fm.get("tested_commit") or "") != tested_sha:
                raise ValidationError(
                    f"POST-TEST EVIDENCE REFUSED: {path} names tested_commit "
                    f"{current_fm.get('tested_commit')!r}, not receipt tree {tested_sha}")
            reports[uid] = current_fm
            continue

        if status != "M" or entry_type != "dev-spec":
            raise ValidationError(
                f"POST-TEST EVIDENCE REFUSED: {path} ({status}, type {entry_type!r}) "
                "is not a new verification report or an evidence-only dev-spec amendment")
        old_fm, old_body = _parse_governed_entry_text(
            _git_file_at(VAULT_ROOT, tested_sha, path), path)
        if str(old_fm.get("type") or "") != "dev-spec" or old_body != current_body:
            raise ValidationError(
                f"POST-TEST EVIDENCE REFUSED: {path} changes dev-spec identity or body")
        changed_keys = {
            key for key in set(old_fm) | set(current_fm)
            if old_fm.get(key) != current_fm.get(key)
        }
        disallowed = changed_keys - _POST_TEST_EVIDENCE_SPEC_KEYS
        if disallowed:
            raise ValidationError(
                f"POST-TEST EVIDENCE REFUSED: {path} changes non-evidence fields "
                f"{sorted(disallowed)}")
        changed_specs[uid] = current_fm

    if dev_spec_uid not in changed_specs:
        raise ValidationError(
            f"POST-TEST EVIDENCE REFUSED: target dev-spec {dev_spec_uid} has no "
            "committed evidence-only amendment above the tested tree")
    for report_uid, report in reports.items():
        bound_spec = str(report.get("triggering_dev_spec") or "")
        if bound_spec not in changed_specs:
            raise ValidationError(
                f"POST-TEST EVIDENCE REFUSED: report {report_uid} binds dev-spec "
                f"{bound_spec!r}, which has no paired evidence-only amendment")
        bound_activation = str(report.get("triggered_by_dev_cycle") or "")
        if bound_spec == dev_spec_uid and bound_activation != activation_uid:
            raise ValidationError(
                f"POST-TEST EVIDENCE REFUSED: report {report_uid} binds activation "
                f"{bound_activation!r}, not {activation_uid}")

    target_evidence = {
        str(uid) for uid in changed_specs[dev_spec_uid].get("acceptance_evidence") or []
    }
    target_reports = {
        uid for uid, report in reports.items()
        if str(report.get("triggering_dev_spec") or "") == dev_spec_uid
        and str(report.get("triggered_by_dev_cycle") or "") == activation_uid
    }
    if not target_reports or not target_reports.issubset(target_evidence):
        raise ValidationError(
            f"POST-TEST EVIDENCE REFUSED: dev-spec {dev_spec_uid} does not bind "
            "its new, matching verification report")


def assert_canonical_provenance_exists(
    activation_uid: str, dev_spec_uid: str | None, run_uid: str, run_folder: Path,
) -> None:
    """Refuse to close a cycle whose tested tree nobody has named (2175f969).

    The first live dogfood of the fan-in weld reached full terminal state — run
    complete, activation retired, root archived, dev-spec done with its report
    and evidence — and `gather_row` still refused, because the canonical
    `dev_closed` receipt that binds those claims to a tested tree is written by
    terminal-verify, which had never run. The instance was repairable; the
    ORDER was not enforced, so every later cycle could reach terminal state
    unfannable and discover it at release-lock time, when the cycle is closed
    and the repair is archaeology.

    Fail-closed by ruling. This may not invent provenance — a runtime cannot
    know a tree was tested, and asserting it would be the false-completion class
    the receipt exists to prevent — and it may not warn-and-close, because a
    warning on a terminal act is a warning nobody is left to act on.

    Zero-step cycles are not exempt. Naming the tested tree is one gesture, and
    the cycle that hit this in production was exactly a zero-step cycle.
    """
    reader = _load_release_lock_reader()
    if reader is None:
        # The consumer's own reader is the authority on what it will accept. If
        # it cannot be loaded, refuse rather than guess a weaker rule: a close
        # that guesses is the thing being prevented.
        raise ValidationError(
            "CLOSE REFUSED: cannot load the release-lock reader to verify "
            "canonical close provenance, so this close cannot know whether the "
            "cycle it is about to make terminal is fannable."
        )
    try:
        receipt = reader.read_canonical_close_receipt(
            str(dev_spec_uid), str(activation_uid), str(run_uid), VAULT_FILES)
        # THE RECEIPT MUST DESCRIBE THE TREE BEING CLOSED. The reader validates
        # the identity chain — spec, activation, run, root — but any 40-hex
        # string satisfies its SHA check, so a receipt from an earlier tree
        # passes it while describing work that has since moved. Closing on that
        # would bind a release to provenance for something else.
        tested = str(receipt.get("tested_commit_sha") or receipt.get("tested_sha") or "")
        head = ""
        try:
            head = _git(VAULT_ROOT, "rev-parse", "HEAD").strip()
        except Exception:
            head = ""  # no repository: the tree cannot be compared, not a defect
        if head and tested and tested != head:
            try:
                assert_post_test_evidence_descendant(
                    tested, head, str(dev_spec_uid), activation_uid)
            except ValidationError as evidence_refusal:
                raise ValidationError(
                    f"CLOSE REFUSED: the canonical receipt names tested tree "
                    f"{tested[:12]}, but this working tree is {head[:12]}, and the "
                    "committed delta is not a canonical post-test evidence layer. "
                    "The close would otherwise attest untested product changes.\n"
                    f"  Evidence-layer check: {evidence_refusal}\n"
                    f"  Cure: re-run terminal-verify against the current tree, or "
                    f"restore a committed delta containing only matching typed "
                    "verification evidence and its dev-spec bindings."
                ) from evidence_refusal
    except ValidationError:
        raise
    except Exception as refusal:
        raise ValidationError(
            f"CLOSE REFUSED: no canonical dev-close receipt binds dev-spec "
            f"{dev_spec_uid} / activation {activation_uid} / run {run_uid} to a "
            f"tested tree, so closing now would produce a cycle that is done and "
            f"cannot be released. Reader says: {refusal}\n"
            f"  Cure: python3 vault/tools/9e7003b1.py --activation-uid "
            f"{activation_uid} --actor <you> terminal-verify --tested-sha <40-hex>\n"
            f"  A zero-step cycle runs the same gesture; there is no exemption, "
            f"because a tree nobody named is a tree nobody tested."
        ) from refusal


def _load_release_lock_reader():
    """The fan-in consumer's own receipt reader, loaded by path.

    Read from the consumer rather than reimplemented here, so "what counts as
    provenance" has one definition. A second copy would drift, and the drift
    would be invisible until a release refused work this close had blessed.
    """
    try:
        # Resolved next to THIS tool, not under VAULT_ROOT: the studio supplies
        # the data being closed, the toolbelt supplies the code doing the
        # closing. Reading the tool out of the operated studio broke every
        # sandboxed run, where VAULT_ROOT is a fixture with no toolbelt.
        spec = _ilu.spec_from_file_location(
            "tropo_lock_release_plan_for_close_gate",
            str(Path(__file__).resolve().parent / "tropo-lock-release-plan.py"),
        )
        if spec is None or spec.loader is None:
            return None
        module = _ilu.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.VAULT_FILES = VAULT_FILES
        module.VAULT_ROOT = VAULT_ROOT
        return module
    except Exception as exc:
        # Surfaced, not swallowed: a silent None here reads as "no reader
        # available" and the caller refuses, which is safe — but it would hide
        # a real import break behind a confusing refusal. This module aliases
        # importlib as _ilu, and a bare `importlib.util` reference here raised
        # NameError into exactly that silence.
        print(f"[WARN] close gate could not load the release-lock reader: {exc}",
              file=sys.stderr)
        return None


def action_converge_dev_closure(activation_uid: str, actor: str,
                                dry_run: bool = False) -> dict:
    """Make an ALREADY-CLOSED cycle fannable, without inventing history.

    Cycles that closed before this weld existed are complete in every way the
    runtime tracked at the time: run complete, activation retired, root
    archived. Only the three fan-in bindings are absent. Re-running the whole
    terminal transaction on them is not available — the gates are written for a
    live run — so convergence reads the evidence that already exists and writes
    only what was missing.

    It cannot manufacture a pass: with no typed passing evidence it refuses,
    exactly as a live closure would.
    """
    activation = read_vault_entry(activation_uid)
    if activation is None:
        raise ValidationError(f"activation {activation_uid} does not resolve")
    afm = activation["frontmatter"]
    dev_spec_uid = afm.get("dev_spec_uid")
    run = _find_run_for_activation(activation_uid)
    if run is None:
        raise ValidationError(
            f"no pipeline-run resolves for activation {activation_uid}, so there "
            "is no canonical log to report from"
        )
    run_folder = run_folder_for(run["frontmatter"])
    events = read_events(run_folder) if run_folder and run_folder.is_dir() else []
    return ensure_releasable_dev_closure(
        activation, dev_spec_uid, actor, run_folder, events, dry_run=dry_run,
        release_run_uid=str(run["frontmatter"].get("uid") or ""))


def _find_run_for_activation(activation_uid: str) -> dict | None:
    for path in sorted(VAULT_FILES.glob("*.md")):
        #: Path-based: a slug-named pipeline-run was invisible here entirely,
        #: so an activation whose run carried a readable filename found no run
        #: at all (f015001cb087).
        entry = read_vault_entry_at(path)
        if entry is None:
            continue
        fm = entry["frontmatter"]
        if fm.get("type") != "pipeline-run":
            continue
        if str(fm.get("activation") or fm.get("substrate_authored_by") or "") == activation_uid:
            return entry
    return None


def run_close_out_hook(activation: dict, dev_spec_uid: str | None, actor: str,
                       final_commit: str | None = None) -> list[str]:
    """B6 (v1.62): Pipeline completion close-out hook — DURABLE CLOSURE (v1.90).

    On close/ship, closes the work items a cycle produced AND archives its
    activation root as a guaranteed side-effect (the symmetric mirror of the
    ADR-052 lock→open weld):
    - activation_root_project → status:done + state:archived + final_commit=<ship SHA>
    - triggered_doc/test activation entries → status:retired (cascade activations land here)

    Returns list of closed UIDs for the completion report.
    Per design-brief 81595822 (Mike-A88 directive 2026-05-29).

    ── Option-A SUPERSESSION (dev-spec c392d833, activation 63988cfb; metis-g91
       diagnosis 1d689277; Argus A136 spec, 2026-07-22) ────────────────────────
    This hook now sets the root state:archived and stamps final_commit on close.
    That SUPERSEDES "Option A" (99e52c18, 2026-06-09), which deliberately set
    status:done but LEFT state:active so a completed root stayed visible on the
    active board. Option A caused sprawl: 93 activation roots were found stuck
    state:active studio-wide (dev 81% closed / test 17% / doc 9%) because closing
    was coupled to nothing — the honor-system close step was the only writer and
    nothing forced it to run. state IS visibility; a *shipped* cycle's root
    belongs archived, not cluttering active views, and the board/list work-lens
    (metis-g91) already separates real active work from scaffolding, so
    archived-on-ship loses no signal. Reversible: state:archived is the canonical
    tropo-archive.py discipline (archived_at/archived_by stamped the same way), so
    `tropo-archive.py <root> --unarchive` cleanly reverses a mistaken close.

    IDEMPOTENT: re-running on an already-archived + stamped root is a no-op — no
    error, no re-stamp (dev-spec c392d833 AC2). The weld fires from BOTH the
    pipeline complete-workflow path (no SHA) AND the build-release ship path
    (with the ship SHA), so the second run must not overwrite or error. If an
    earlier close archived the root without a SHA, a later ship-path close fills
    final_commit in (fill-if-absent); an existing final_commit is never
    overwritten (a hand-typed or earlier-stamped value stands).

    final_commit: the ship SHA (build-release passes `git rev-parse HEAD` at
    build time). None on the pipeline complete-workflow path, which still
    archives; the ship-path close then stamps.
    """
    closed: list[str] = []
    afm = activation["frontmatter"]

    # Close + ARCHIVE the activation root project (durable-closure weld; supersedes Option A).
    root_uid = afm.get("activation_root_project")
    if root_uid:
        root = read_vault_entry(root_uid)
        if root:
            rfm = root["frontmatter"]
            already_archived = rfm.get("state") == "archived"
            already_stamped = bool(rfm.get("final_commit"))
            # Idempotency guard: a fully-closed root (archived AND stamped) is a
            # no-op on re-run — no error, no re-stamp (dev-spec c392d833 AC2).
            if not (already_archived and already_stamped):
                changed = False
                if rfm.get("status") not in ("done", "retired", "archived"):
                    rfm["status"] = "done"      # completion recorded in status (kept as-is)
                    changed = True
                if not already_archived:
                    rfm["state"] = "archived"   # SUPERSEDES Option A's leave-state:active
                    # Mirror tropo-archive.py's provenance so --unarchive reverses cleanly.
                    rfm["archived_at"] = TODAY
                    rfm["archived_by"] = SCRIPT_NAME
                    changed = True
                if final_commit and not already_stamped:
                    rfm["final_commit"] = final_commit  # stamp the ship SHA (fill-if-absent)
                    changed = True
                if changed:
                    rfm["modified"] = TODAY
                    rfm["modified_by"] = SCRIPT_NAME
                    write_vault_entry(root_uid, rfm, root["body"])
                    closed.append(root_uid)

            # DURABLE-CLOSURE completion recording (dev-spec c392d833 Check-32 gap-fix).
            # Once the root is archived, record the correlated tropo.cycle.closed
            # completion event + rebuild the events-sqlite so Check 32 (2fe61817)
            # sees the close — otherwise a real ship archives the root and then trips
            # completion-recording as an ERROR. Gated on state:archived, so it fires
            # ONLY on the archive/terminal path, never mid-run. Idempotent + non-
            # blocking (see _emit_cycle_closed): re-close emits no duplicate.
            if rfm.get("state") == "archived":
                _emit_cycle_closed(VAULT_ROOT, root_uid,
                                   activation_uid=afm.get("uid"),
                                   final_commit=rfm.get("final_commit"))

    # Retire triggered cascade activations
    if dev_spec_uid:
        ds = read_vault_entry(dev_spec_uid)
        if ds:
            dsf = ds["frontmatter"]
            all_triggered = (
                list(dsf.get("triggered_doc_activation_uids") or []) +
                list(dsf.get("triggered_test_activation_uids") or [])
            )
            for tuid in all_triggered:
                tact = read_vault_entry(tuid)
                if tact and tact["frontmatter"].get("status") not in ("retired", "done"):
                    tfm = tact["frontmatter"]
                    tfm["status"] = "retired"
                    tfm["closure_reason"] = "cascade-complete-closeout-hook"
                    tfm["retired_at"] = TODAY
                    tfm["modified"] = TODAY
                    tfm["modified_by"] = SCRIPT_NAME
                    write_vault_entry(tuid, tfm, tact["body"])
                    closed.append(tuid)

    return closed



def _workflow_completed(activation_uid: str):
    """Has this activation's run reached workflow_complete?

    True / False when a live run exists; None when there is no run at all.
    None is NOT a failure — close-out is deliberately standalone so the
    release-ship path can invoke it with no run folder, and a cycle with no
    run has no evidence to corrupt.
    """
    try:
        _, _, _, events, _ = load_run(activation_uid, inspection=True)
    except Exception:
        return None
    if not events:
        return None
    return any(str(e.get("event")) == "workflow_complete" for e in events)


def action_close_out(activation_uid: str, actor: str, final_commit: str | None = None,
                     dry_run: bool = False) -> dict:
    """Durable-closure weld entry point (dev-spec c392d833, activation 63988cfb).

    Close + archive the activation root for a shipped cycle and stamp
    final_commit=<ship SHA>. STANDALONE: it does not require a live pipeline-run /
    run folder, so the release-ship path (tropo-build-release.py) can invoke it
    directly as a guaranteed side-effect of shipping — no honor-system step to
    forget. Idempotent + fill-if-absent per run_close_out_hook. Never adds a
    global single-active-root lock; it closes exactly this one root at its ship.
    """
    # ORDERING GUARD (A153, Mike-directed 2026-08-21). close-out STAMPS
    # final_commit. Run before complete-workflow, that stamp binds a SECOND
    # tested tree onto a run whose evidence already named one, and the run
    # then reads as `theatre` to the release fan-in: it can be superseded but
    # never repaired. It is a one-way door and it had no sign on it. SEVEN of
    # eight v1.90 close candidates were wedged this way in one afternoon, by
    # two executives independently, an hour apart, each doing the obvious
    # thing. Documentation was not enough; this is the wall.
    #
    # SCOPED TO THE HARM, deliberately not wider (deb77758): refuse ONLY when
    # a live run exists AND has not completed. No run at all -> proceed, which
    # preserves the standalone release-ship invocation this tool exists to
    # serve. A refusal that also blocked the standalone path would be the
    # same over-scoping defect one layer up.
    if _workflow_completed(activation_uid) is False:
        raise ValidationError(
            f"CLOSE-OUT REFUSED (out of order): activation {activation_uid} has a live "
            "pipeline-run that has NOT reached workflow_complete. close-out stamps "
            "final_commit, which would bind a second tested tree onto evidence that "
            "already names one; the run would then read as theatre to the release "
            "fan-in and could only be superseded, never repaired. "
            "Cure: run complete-workflow first, then close-out.")

    activation = read_vault_entry(activation_uid)
    if activation is None:
        print(f"close-out: activation {activation_uid!r} not found — nothing to close",
              file=sys.stderr)
        return {"activation": activation_uid, "found": False, "closed": []}
    dev_spec_uid = activation["frontmatter"].get("dev_spec_uid")
    root_uid = activation["frontmatter"].get("activation_root_project")
    if dry_run:
        return {"activation": activation_uid, "found": True, "dry_run": True,
                "would_archive_root": root_uid, "final_commit": final_commit,
                "note": "would set root state:archived + final_commit + retire cascade activations"}
    closed = run_close_out_hook(activation, dev_spec_uid, actor, final_commit=final_commit)
    return {"activation": activation_uid, "found": True,
            "activation_root_project": root_uid, "final_commit": final_commit,
            "closed": closed}


#: What each record type reads as once a release has closed over it.
_TERMINAL_STATUSES = ("done", "closed", "archived", "retired", "shipped", "cancelled",
                      "complete")   # the pipeline-run capsule's own terminal (f015bdbc89e3)


def _reads_terminal(uid: str) -> bool:
    """Does this entry actually read closed, right now, on disk?

    Asked after stamping rather than inferred from the stamp returning without
    error. The question closure has to answer is not "did we try" but "is it
    closed", and those diverge exactly when it matters.
    """
    entry = read_vault_entry(uid)
    if entry is None:
        return False
    status = str((entry.get("frontmatter") or {}).get("status") or "").lower()
    return status in _TERMINAL_STATUSES


def _stamp_terminal_status(uid: str, terminal: str, actor: str) -> bool:
    """Move one governed entry to its terminal status. Idempotent."""
    entry = read_vault_entry(uid)
    if entry is None:
        return False
    current = str((entry.get("frontmatter") or {}).get("status") or "").lower()
    if current in _TERMINAL_STATUSES:
        return False
    path = entry.get("path")
    if not path:
        return False
    try:
        text = Path(path).read_text(encoding="utf-8")
        end = text.find("\n---", 3)
        if not text.startswith("---") or end < 0:
            return False
        head, tail = text[:end], text[end:]
        if f"status: {current}" in head:
            head = head.replace(f"status: {current}", f"status: {terminal}", 1)
        else:
            head = head + f"\nstatus: {terminal}"
        head += f"\nclosed_by: {actor}\nclosed_at: '{now_iso()[:10]}'"
        Path(path).write_text(head + tail, encoding="utf-8")
        return True
    except OSError:
        return False


def _load_and_bind_receipt(receipt_sha256: str, activation_uid: str,
                           run_uid: str) -> dict:
    """Load the v2 receipt and require it to name this exact release.

    BLOCKER 5. Closure previously took a sha on the command line and never
    read the receipt behind it, so it closed whatever run the activation
    pointed at — a receipt for an entirely different release would have closed
    this one just as willingly, and the records would have looked correct
    afterwards.

    All five identity fields must be present and the two that this call already
    knows must agree. A receipt missing any of them cannot bind a closure to an
    artefact, which is the only thing that makes closure evidence rather than
    bookkeeping.
    """
    from lib import release_receipt as _rr

    try:
        receipts = _rr.load_release_receipts(VAULT_ROOT)
    except _rr.ReleaseReceiptError as exc:
        raise ContractError(f"release receipts are unreadable: {exc}") from exc

    receipt = receipts.get(receipt_sha256)
    if receipt is None:
        raise ContractError(
            f"no release receipt {receipt_sha256[:12]} exists. Closure records "
            f"a publication; without the receipt there is nothing to record "
            f"and nothing to bind the closed records to."
        )

    try:
        receipt = _rr.assert_closure_authority(receipt, purpose="release closure")
    except _rr.ReleaseReceiptError as exc:
        raise ContractError(str(exc)) from exc

    # v3 moved four of the five identities off the receipt and onto the release entry
    # it names (f015a38bde4e): bind through the entry, then check the same five below.
    if receipt.get("schema_version") == _rr.SCHEMA_VERSION_V3:
        receipt = _bind_v3_receipt_to_entry(receipt, activation_uid, run_uid)

    required = ("release_plan_uid", "release_entry_uid",
                "release_activation_uid", "release_pipeline_run_uid",
                "activation_root_uid")
    missing = [field for field in required if not str(receipt.get(field) or "")]
    if missing:
        raise ContractError(
            f"receipt {receipt_sha256[:12]} names no {', '.join(missing)}; a "
            f"closure cannot be bound to a release it cannot identify"
        )

    for field, expected, label in (
        ("release_activation_uid", activation_uid, "activation"),
        ("release_pipeline_run_uid", run_uid, "run"),
    ):
        if str(receipt[field]) != expected:
            raise ContractError(
                f"receipt {receipt_sha256[:12]} names {label} "
                f"{receipt[field]}, but this closure is for {expected}. A "
                f"receipt from another release does not close this one."
            )
    return receipt


def _require_equal(field: str, expected, actual) -> None:
    """One equality in a v3 closure binding. A mismatch, or a value the release entry
    does not record, refuses naming the field (f015a38bde4e), so nothing closes."""
    if expected in (None, "") or str(expected) != str(actual):
        raise ContractError(
            f"the v3 receipt does not bind to this release: {field} is {actual!r} but "
            f"the release records {expected!r}. A closure binds to exactly one release; "
            f"nothing was closed."
        )


def _bind_v3_receipt_to_entry(receipt: dict, activation_uid: str, run_uid: str) -> dict:
    """A v3 receipt's five closure identities, derived from the release entry it names.

    v3 carries only release_entry_uid of the five; the plan (shipped_release_plan),
    activation, run and root live on that entry, beside its release_proof and
    release_confirmation. The receipt must agree with the entry on version,
    release_commit, zip_sha256 and content_sha256 (release_proof) and zip_sha256
    (release_confirmation); the entry must name this closure's activation and run; and
    the run's run_created must name this entry. Every check goes through
    _require_equal. Returned in the v2 shape the rest of the closure consumes."""
    entry_uid = str(receipt.get("release_entry_uid") or "")
    entry = read_vault_entry(entry_uid) if entry_uid else None
    if entry is None:
        raise ContractError(
            f"the v3 receipt names release entry {entry_uid or '(none)'}, which does not "
            f"exist; a closure cannot bind to a release it cannot read")
    fm = entry.get("frontmatter") or {}
    proof = fm.get("release_proof") if isinstance(fm.get("release_proof"), dict) else {}
    confirmation = (fm.get("release_confirmation")
                    if isinstance(fm.get("release_confirmation"), dict) else {})
    _require_equal("version", proof.get("version"), receipt.get("version"))
    _require_equal("release_commit", proof.get("release_commit"), receipt.get("release_commit"))
    _require_equal("zip_sha256", proof.get("zip_sha256"), receipt.get("zip_sha256"))
    _require_equal("content_sha256", proof.get("content_sha256"), receipt.get("content_sha256"))
    _require_equal("release_confirmation.zip_sha256", confirmation.get("zip_sha256"),
                   receipt.get("zip_sha256"))
    _require_equal("release_activation_uid", fm.get("release_activation_uid"), activation_uid)
    _require_equal("release_pipeline_run_uid", fm.get("release_pipeline_run_uid"), run_uid)
    run_entry = read_vault_entry(run_uid) or {}
    created = next((ev for ev in read_events(run_folder_for(run_entry.get("frontmatter") or {}))
                    if str(ev.get("event") or ev.get("type") or "") == "run_created"), {})
    _require_equal("run_created.release_entry_uid",
                   (created.get("data") or {}).get("release_entry_uid"), entry_uid)
    return dict(receipt,
                release_plan_uid=str(fm.get("shipped_release_plan") or ""),
                release_activation_uid=str(fm.get("release_activation_uid") or ""),
                release_pipeline_run_uid=str(fm.get("release_pipeline_run_uid") or ""),
                activation_root_uid=str(fm.get("activation_root_uid") or ""))


def _all_release_plan_entries() -> list:
    """Every release-plan entry, for the canonical reservation check."""
    out = []
    files = VAULT_ROOT / "vault" / "files"
    if not files.is_dir():
        return out
    for path in files.glob("*.md"):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if "type: release-plan" not in text:
            continue
        entry = read_vault_entry_at(path)
        if entry is not None:
            out.append(entry)
    return out


def _closure_event_exists(run_folder, receipt_sha256: str) -> bool:
    """Is the closure event actually in the run right now?

    Read back from the run rather than inferred from having called the
    emitter. Exactly one is legal; more than one means something emitted twice
    and this cannot say which is authoritative, so it reads false and the step
    stays unrecorded rather than blessing a duplicate.
    """
    from lib import release_closure as _c

    matches = [ev for ev in read_events(run_folder)
               if _c._event_type(ev) == _c.CLOSED_EVENT
               and str((ev.get("data") or {}).get("receipt_sha256") or "") == receipt_sha256]
    return len(matches) == 1


def _published_events_for_close(run_folder, receipt_sha256: str, *, v3: bool) -> list:
    """The events the closure's published_event_verified step reads: the run folder's,
    and, for a v3 receipt only, the bus's tropo.release.published events for this
    receipt, one copy per id.

    The v3 publisher emits the published event to the bus only (its run-journal
    mirror is a stub), and v1.100.1's run holds only run_created (skeptic 181 B1), so a
    run-folder-only read refuses every v3 close. The bus is read through the existing
    reader, tropo-query-events.py's query_jsonl over this engine's VAULT_ROOT. An event
    present in both places counts once (deduplicated by event id); two distinct
    published events for one receipt are still two, and the one-event check refuses.
    An unreadable bus refuses a v3 close by name rather than reading as no event
    (f015a38bde4e).

    A v2 receipt reads the run folder exactly as before: its published event is in
    the run journal, so a v2 close never needed the bus reader, and a Studio that
    carries none (the companions suite's fixture) still closes (Argus A195 evt 1455)."""
    from lib import release_close_recognition as _rcr
    events = list(read_events(run_folder))
    if not v3:
        return events
    try:
        bus = _rcr.bus_publications(receipt_sha256, vault_root=VAULT_ROOT,
                                    tools_dir=Path(__file__).resolve().parent)
    except Exception as exc:  # noqa: BLE001 -- named, then refused; never a silent miss
        raise ContractError(
            f"the event bus could not be read for the published event of receipt "
            f"{receipt_sha256[:12]}: {type(exc).__name__}: {exc}") from exc
    # One reader, one union rule (f015bdbc89e3): the replay's recognizer calls the same two.
    return _rcr.union_by_id(events, bus)


def action_close_release(activation_uid: str, actor: str, receipt_sha256: str,
                          transaction_id: str, dry_run: bool = False) -> dict:
    """AC8: close a release from its public receipt, recoverably.

    The distinct sibling of `close-out`. That one closes a DEV cycle at its
    ship and is idempotent by filling absent fields. This one closes a RELEASE
    after the single outward act, and it cannot be idempotent that way: the
    published event and the closure event each happen exactly once, so a
    second run has to discover what already happened rather than redo it.

    Every gate here refuses rather than proceeding on doubt, because the
    release is already public by the time this runs. The worst outcome is not
    a failed close — it is records that say a release closed cleanly when
    nobody verified the bytes it shipped.
    """
    from lib import fan_in as _fan_in, release_closure as _closure, release_receipt as _rr

    activation, pr, run_folder, events, state = load_run(
        activation_uid, dry_run=dry_run, recovery=True)
    run_uid = str((pr.get("frontmatter") or {}).get("uid") or "")
    pipeline = str((pr.get("frontmatter") or {}).get("pipeline") or "")
    if pipeline != RELEASE_PIPELINE_ROOT_UID:
        raise ContractError(
            f"close-release refuses run {run_uid}: it belongs to pipeline "
            f"{pipeline or '(unset)'}, not the release pipeline "
            f"{RELEASE_PIPELINE_ROOT_UID}. Dev cycles close through close-out."
        )

    if dry_run:
        journal = _closure.read_journal(VAULT_ROOT, run_uid)
        return {"run": run_uid, "dry_run": True,
                "remaining": _closure.resume_point(journal)}

    # Journal the intent BEFORE the first mutation. A close that writes several
    # records is a transaction, and one with no journal has no recovery.
    journal = _closure.open_or_resume_journal(
        VAULT_ROOT, run_uid, receipt_sha256, transaction_id)

    # BLOCKER 5: load the receipt this closure claims to be closing against and
    # require it to name the same world. Previously nothing read the receipt at
    # all — closure took a sha on the command line and closed whatever run the
    # activation pointed at, so a receipt for another release would have closed
    # this one just as happily.
    receipt = _load_and_bind_receipt(receipt_sha256, activation_uid, run_uid)
    plan_uid = str(receipt["release_plan_uid"])
    entry_uid = str(receipt["release_entry_uid"])
    root_uid = str(receipt["activation_root_uid"])

    # BLOCKER 8: resume by remaining steps rather than replaying.
    #
    # Each step is (verify, perform). If the journal says done, the world is
    # checked and the step skipped. If the world already proves the effect but
    # the journal missed it — a crash between doing and journalling — that is
    # recorded as recovered completion, not treated as a contradiction. Only a
    # journal that claims done over a world that disagrees refuses.
    #
    # The previous version replayed from the top and turned the commonest
    # recovery case, world-ahead-of-journal, into a refusal.
    closed: list = []

    def _close_substrate() -> None:
        closed.extend(run_close_out_hook(
            activation, activation["frontmatter"].get("dev_spec_uid"),
            actor, final_commit=None) or [])
        # AC7 (weld batch cb194126): a correlated close event for EVERY record this
        # path moves terminal, companions included — not just the root.
        #
        # Check 32 requires a correlated completion event for any work-item in a
        # terminal state. This loop stamps five, and only the root archive ever got
        # an event, so closing a cycle minted four silent terminal records every
        # time. The v1.87 build gate found fifteen of them and refused, and the cure
        # was hand-written events after the fact. Mike's ruling: the close path emits
        # the event for every record it archives, because a customer's studio would
        # mint the same silent archives the first time they closed a cycle.
        #
        # _emit_cycle_closed is idempotent (skips when a correlated event exists) and
        # non-blocking (the stamp already succeeded; a failed emit is logged, and the
        # sweep backstop covers it). Both properties are what make it safe to call
        # per-record on a path that runs after a release is already public.
        # The run's terminal is the pipeline-run capsule's `complete` (its enforced enum is
        # active/paused/complete/cancelled; `done` is only a rollup name), f015bdbc89e3.
        for uid, terminal in ((plan_uid, "done"), (entry_uid, "done"),
                              (root_uid, "archived"), (run_uid, "complete"),
                              (activation_uid, "retired")):
            if _stamp_terminal_status(uid, terminal, actor):
                closed.append(uid)
                _emit_cycle_closed(VAULT_ROOT, uid, activation_uid=activation_uid)

    def _substrate_is_closed() -> bool:
        # All five, re-read. The earlier check omitted the entry and the root.
        return all(_reads_terminal(uid) for uid in
                   (plan_uid, entry_uid, root_uid, run_uid, activation_uid))

    members = list((read_vault_entry(plan_uid) or {}).get(
        "frontmatter", {}).get("dev_spec_uids") or [])

    def _every_member_free() -> bool:
        plans = [dict((e.get("frontmatter") or {}),
                      uid=str((e.get("frontmatter") or {}).get("uid") or ""))
                 for e in _all_release_plan_entries()]
        return not any(_fan_in.find_conflicting_reservation(str(m), plans, "")
                       for m in members)

    def _emit_closure() -> None:
        append_event(run_folder, make_event(
            _closure.CLOSED_EVENT, actor,
            data={"receipt_sha256": receipt_sha256,
                  "transaction_id": transaction_id,
                  "release_pipeline_run_uid": run_uid,
                  "release_plan_uid": plan_uid,
                  "release_entry_uid": entry_uid,
                  "activation_root_uid": root_uid,
                  "release_activation_uid": activation_uid},
            trace_id=run_uid))

    saga = [
        ("receipt_verified", lambda: bool(receipt), lambda: None),
        ("published_event_verified",
         lambda: bool(_closure.assert_one_published_event(
             _published_events_for_close(
                 run_folder, receipt_sha256,
                 v3=receipt.get("schema_version") == _rr.SCHEMA_VERSION_V3),
             receipt_sha256)),
         lambda: None),
        ("substrate_closed", _substrate_is_closed, _close_substrate),
        ("reservations_released", _every_member_free, lambda: None),
        ("closure_event_emitted",
         lambda: _closure_event_exists(run_folder, receipt_sha256),
         _emit_closure),
    ]

    recovered: list = []
    for name, verify, perform in saga:
        if name in journal.completed:
            if not verify():
                raise ContractError(
                    f"close-release refuses run {run_uid}: the journal records "
                    f"{name!r} as done and the world disagrees. Evidence is "
                    f"preserved; this is not a state to guess past."
                )
            continue
        if verify():
            # World ahead of journal: the effect landed and the crash happened
            # before the stamp. Recovery, not contradiction.
            recovered.append(name)
            journal = _closure.record_step(VAULT_ROOT, journal, name,
                                           verify=verify)
            continue
        perform()
        journal = _closure.record_step(VAULT_ROOT, journal, name, verify=verify)

    completion = _reconcile_run_completion(run_uid, run_folder, receipt_sha256)
    runner_close = recognize_release_close(run_folder)
    if not runner_close["recognized"]:
        print("[WARN] " + runner_close["diagnostic"], file=sys.stderr)
    return {"run": run_uid, "closed": closed, "receipt_sha256": receipt_sha256,
            "transaction_id": transaction_id, "journal_state": journal.state,
            "run_completion": completion, "runner_close": runner_close}


def _reconcile_run_completion(run_uid: str, run_folder: Path, receipt_sha256: str) -> dict:
    """The pipeline-run record agrees with its closure event: `status: complete` and
    `completed_at` taken from that event's own timestamp (f015bdbc89e3).

    Runs after the saga, so the closure event exists. Idempotent: a record already
    complete with that completed_at is untouched. A record stamped `done` by an earlier
    close (not in the capsule's enum) is moved to `complete`; this is how an idempotent
    re-run of the same close reconciles a release closed before this fix, with no new
    run event. Only the status and completed_at lines change; the closure event, the
    actor and the journal are read, never written."""
    closes = [ev for ev in read_events(run_folder)
              if (ev.get("event") or ev.get("type")) == "tropo.release.closed"
              and str((ev.get("data") or {}).get("receipt_sha256") or "") == receipt_sha256]
    if len(closes) != 1:
        return {"reconciled": False, "reason": f"{len(closes)} closure events for the receipt"}
    completed_at = str(closes[0].get("ts") or closes[0].get("time") or "")
    if not completed_at:
        return {"reconciled": False, "reason": "the closure event carries no timestamp"}
    entry = read_vault_entry(run_uid) or {}
    fm, path = entry.get("frontmatter") or {}, entry.get("path")
    if not path:
        return {"reconciled": False, "reason": "no pipeline-run record"}
    current = str(fm.get("status") or "").lower()
    if current not in ("done", "complete"):
        return {"reconciled": False, "reason": f"pipeline-run status {current!r} is not a close"}
    if current == "complete" and str(fm.get("completed_at") or "") == completed_at:
        return {"reconciled": True, "changed": False, "completed_at": completed_at}
    text = Path(path).read_text(encoding="utf-8")
    end = text.find("\n---", 3)
    if not text.startswith("---") or end < 0:
        return {"reconciled": False, "reason": "pipeline-run record has no front matter"}
    head, tail = text[:end], text[end:]
    head, n = re.subn(r"^status:[^\n]*$", "status: complete", head, count=1, flags=re.M)
    if n != 1:
        return {"reconciled": False, "reason": "pipeline-run record has no status line"}
    line = f"completed_at: '{completed_at}'"
    head, n = re.subn(r"^completed_at:[^\n]*$", line, head, count=1, flags=re.M)
    if n == 0:
        head += "\n" + line
    Path(path).write_text(head + tail, encoding="utf-8")
    return {"reconciled": True, "changed": True, "completed_at": completed_at,
            "from_status": current}


def _terminal_event_for_kind(events: list[dict]) -> dict | None:
    """The run's own terminal event, from the ONE declared source, or None.

    argus-a190's ruling on f015dfd68fa7's nine `done` RELEASE runs: derive
    `complete` per pipeline kind through `lib/terminal_events`, and "you add no
    list of event names anywhere, because a second list is the site that goes
    stale". So the vocabulary is `is_terminal` and `ENDED_WITHOUT_COMPLETING`,
    never a name written here.

    `activation_superseded` ALONE NEVER YIELDS COMPLETE, and that exclusion is
    the module's own distinction rather than a rule invented at this call site:
    a superseded run is OVER, so "is this still running?" must count it, and it
    FINISHED NOTHING, so "did this complete?" must not. The module also records a
    real ordering from the corpus — `dev_closed` followed by
    `activation_superseded` — so supersession cannot be read as abandonment
    either. Taking the FIRST completing terminal event keeps both true.
    """
    for event in events:
        if not isinstance(event, dict):
            continue
        name = event.get("event")
        if (_terminal_events.is_terminal(name)
                and name not in _terminal_events.ENDED_WITHOUT_COMPLETING):
            return event
    return None


def repair_run_projection_from_receipt(activation_uid: str, actor: str,
                                       dry_run: bool = False,
                                       mode: str = "repair") -> dict:
    """§384 repair AND §376 forward projection: terminal status from the receipt.

    ONE FUNCTION, TWO CALLERS, WHICH IS THE CONTRACT ITSELF. §376 says every
    closure writer shares one receipt-bound projection, and the measured defect
    (f015dfd68fa7) was that they did not: `complete-workflow` flipped the
    pipeline-run record 9 times out of 9, while the native close left 46 of 50 at
    `active`. Not conditional — the native path never had this half at all.

    `mode="close"` is the FORWARD fix, called by `tropo-close-dev.py` right after
    it writes its own canonical receipt. `mode="repair"` is the backfill for runs
    that closed weeks ago. The only difference is the provenance wording: calling
    a live close a "repair" would put a false story in the record.

    IT EMITS NO EVENT ON EITHER PATH, and that is deliberate rather than lazy.
    `derive_state` learned the shared terminal vocabulary (lib/terminal_events),
    so a run carrying `dev_closed` ALREADY replays to complete — only the record
    was behind. Emitting `workflow_complete` from the native close would also
    erase the route distinction other readers depend on ("a run closed natively
    carries dev_closed"), and on the repair path it would be the fabricated
    retrospective authority §384 forbids.

    NOT a close. These runs closed weeks ago and their receipts are already in
    their journals; this finishes the projection that never ran, from facts the
    receipt already carries. It appends NO events, which is the whole point —
    stamping a `workflow_complete` today onto a run that completed in August is
    the "fabricated retrospective authority" §384 forbids.

    That is why it is a sibling of `project_run_terminal` rather than a call to
    it: the forward writer's transaction is indivisible BECAUSE a live close must
    keep the record and the derived state in step. Here the derived state needs
    nothing — `derive_state` learned the shared terminal vocabulary
    (lib/terminal_events), so these runs already replay to complete from the
    `dev_closed` they have carried all along. Only the record was behind.

    Returns a result dict; writes nothing when `dry_run`.

    A run with NO canonical close receipt is left EXACTLY as it is and reported
    `partial` — §384's other half. That is the control: it must come out unchanged.
    """
    activation, pr, run_folder, events, state = load_run(activation_uid, inspection=True)
    receipt = close_receipt.find_canonical_receipt(run_folder)
    fm = pr["frontmatter"]
    uid = fm.get("uid")

    terminal_event = None
    if receipt is None:
        terminal_event = _terminal_event_for_kind(events)
        if terminal_event is None:
            return {"run_uid": uid, "repaired": False, "partial": True,
                    "reason": "no canonical close receipt and no registered terminal "
                              "event for this run's kind in its journal; nothing to "
                              "derive a terminal projection from"}
    if str(fm.get("status") or "") == "complete":
        return {"run_uid": uid, "repaired": False, "partial": False,
                "reason": "already complete; repair is idempotent"}

    # Every fact below comes off the RECEIPT, never off the clock. These receipts
    # carry no event id (measured: keys are actor/data/event/trace_id/ts), so the
    # derivation is named by what actually exists rather than by a field the
    # contract's wording assumed.
    source = receipt if receipt is not None else terminal_event
    data = source.get("data") or {}
    closed_at = str(source.get("ts") or source.get("time") or "")
    closed_by = str(source.get("actor") or data.get("closed_by") or "")
    tested = str(data.get("tested_commit_sha") or data.get("tested_sha") or "")
    was = fm.get("status")

    if dry_run:
        return {"run_uid": uid, "repaired": False, "would_repair": True,
                "from_status": was, "closed_at": closed_at, "closed_by": closed_by}

    fm["status"] = "complete"
    if closed_at:
        fm["completed_at"] = closed_at
    if receipt is not None:
        provenance = (
            f"canonical close receipt ({close_receipt.CLOSE_EVENT}, "
            f"receipt_kind: {close_receipt.CANONICAL_RECEIPT_KIND}) at "
            f"{closed_at or 'unknown time'}"
            + (f" by {closed_by}" if closed_by else "")
            + (f", tested {tested[:12]}" if tested else "")
        )
    else:
        # THE EVENT IS CITED BY WHAT IT ACTUALLY CARRIES. The ruling said "cites
        # that event's id"; measured on the nine, these events have no `id` —
        # their keys are actor / data / event / span_id / stage / step / ts. So
        # the citation names the span_id, and says so, rather than printing an
        # empty field for an id nobody writes. This is the same correction the
        # receipt path already carries one branch above, for the same reason.
        marker = str(terminal_event.get("span_id") or "")
        provenance = (
            f"registered terminal event {terminal_event.get('event')!r} "
            f"(lib/terminal_events) at {closed_at or 'unknown time'}"
            + (f", span_id {marker}" if marker else ", no span_id on the event")
            + (f" by {closed_by}" if closed_by else "")
        )
    if mode == "close":
        fm["projection_from"] = provenance
        fm["projection_note"] = (
            f"terminal status projected at the close itself, from the canonical "
            f"receipt this close wrote; status was {was!r}. No event was appended "
            f"— derive_state already replays this run to complete from its "
            f"{close_receipt.CLOSE_EVENT} (f015dfd68fa7, §376)."
        )
    else:
        # THE NOTE MUST NAME THE BRANCH IT CAME FROM. It said "canonical close
        # receipt" unconditionally, and I ran it over nine RELEASE runs that have
        # none — writing a false provenance sentence into nine governed records
        # beside a `projection_repaired_from` that correctly named a terminal
        # event. One fact, two fields, and I updated only one: the family this
        # very task exists to cure, committed by me while curing it. Caught by
        # reading the record after the run instead of trusting the summary.
        source_phrase = ("the run's canonical close receipt" if receipt is not None
                         else f"the run's registered terminal event "
                              f"{terminal_event.get('event')!r}")
        fm["projection_repaired_from"] = provenance
        fm["projection_repaired_note"] = (
            f"projection repaired from {source_phrase}; status was "
            f"{was!r}. The close itself is unchanged and no event was appended "
            f"(f015dfd68fa7, §384)."
        )
    fm["modified"] = TODAY
    fm["modified_by"] = SCRIPT_NAME
    write_vault_entry(uid, fm, pr["body"])
    from lib import projection_refresh as _projection_refresh
    warns = _projection_refresh.freshen([uid], studio_root=VAULT_ROOT)
    return {"run_uid": uid, "repaired": True, "from_status": was,
            "closed_at": closed_at, "closed_by": closed_by, "warns": warns}


def project_run_terminal(pr: dict, run_folder, activation_uid: str, actor: str,
                         events: list[dict], *, parent=None) -> tuple:
    """§328/§376 — the ONE receipt-bound projection of a run's terminal state.

    Returns `(workflow_complete_event, status_changed_event, run_frontmatter, warns)`.

    WHY THIS IS ONE FUNCTION AND NOT THREE STEPS A CALLER SEQUENCES
    ---------------------------------------------------------------
    "Run status" is TWO surfaces, not one (argus-a188, 2026-09-19, checking this
    extraction before it was written):

      * the governed record's `fm["status"]` — a DIRECT WRITE
      * `run.state.json`'s `run_status` — DERIVED, by replaying the event stream

    They agreed only because all three gestures lived inside
    `action_complete_workflow` and fired together. A close route that took half of
    this — the frontmatter write without both events — would leave the record
    reading `complete` while the derived state replays to `active`, and because
    run.state.json is rebuilt FROM the stream it would disagree again on every
    rebuild, not once. So the unit is the whole transaction, in this order, and no
    caller can take part of it.

    WHAT IT CURES
    -------------
    Measured over this Studio's 215 run journals (f015dfd68fa7): every run closed
    through `complete-workflow` flipped its record to `complete` — 9 of 9 — while
    the native `dev_closed` route left 46 of 50 at `active`. §376 requires every
    closure writer to share one receipt-bound projection; there was exactly one
    writer, on one route, and the other routes never reached it. This is that
    writer, extracted so they can.

    THE REFRESH IS PART OF THE TRANSACTION (§322, AC6)
    --------------------------------------------------
    The runtime carried no index refresh of any spelling, so a close wrote
    governed source and left the projection stale with nothing downstream to fix
    it. It now refreshes through the SAME shared helper the native closer uses
    (`lib/projection_refresh`), rather than growing a second copy of that warn
    text. Source success is never undone by a refresh failure: warns are returned
    for the caller to print, never raised.
    """
    ev = make_event("workflow_complete", actor,
                    trace_id=activation_uid, parent_span_id=parent,
                    data={"terminal_state": "complete",
                          "final_verifier_findings_ref": find_event_span(events, "verifier_findings")})
    append_event(run_folder, ev)
    status_ev = make_event("status_changed", actor,
                           trace_id=activation_uid, parent_span_id=ev["span_id"],
                           data={"status": "complete"})
    append_event(run_folder, status_ev)
    # Flip pipeline-run frontmatter status active -> complete
    fm = pr["frontmatter"]
    fm["status"] = "complete"
    fm["completed_at"] = now_iso()
    fm["modified"] = TODAY
    fm["modified_by"] = SCRIPT_NAME
    write_vault_entry(fm["uid"], fm, pr["body"])
    from lib import projection_refresh as _projection_refresh
    warns = _projection_refresh.freshen([fm.get("uid")], studio_root=VAULT_ROOT)
    return ev, status_ev, fm, warns


def action_complete_workflow(activation_uid: str, actor: str, dry_run: bool = False) -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)

    # F1 step 5 (design r4.1 §2, Q7): a drifted binding cannot authorize the
    # close. Reported in this action's parseable BLOCKED form (E1, v1.53), not as
    # a ContractError, because build-release greps for "BLOCKED:".
    try:
        _refuse_if_policy_drifted(state, "complete-workflow")
    except ContractError as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        print(f"BLOCKED: {exc}")
        sys.exit(5)

    # B3 (v1.62): assert every step carries a real verification_receipt before workflow_complete.
    # (A94 2026-06-02, 5th sibling-drift fix): a step is terminal if verified OR a skip that
    # carries an authorization — mirroring L1511's skipped-is-terminal logic, but TIGHTER:
    # an UNauthorized skip still blocks (the completion gate must not pass an un-sanctioned skip).
    # The skipped-is-terminal logic had landed at L1511 but not here at its sibling. Systematic
    # sibling-drift class (rebuild-ledger / action_verify_step / compute_eligible_steps / int-vs-string
    # / this) -> filed for Talos's shared-helper sweep at d3a58cdf.
    decls = get_step_declarations(events)
    #: THE ONE PREDICATE for an authorized skip (F1 step 5a B1, T74): the
    #: resolver's ordered, named chain through `_authorized_skips`, the same
    #: answer the projection and the completion report read. This gate used to
    #: read derive_state's `skip_authorizations`, which accepts any authorization
    #: row with no ordering, no trace check and no name — so after the other two
    #: readers moved, this GATE was the loosest of three readers of one fact, and
    #: the comment above claiming "TIGHTER" had become false. Measured on all
    #: 200 real runs: the stricter predicate flips no real chain.
    _status_map = state.get("step_status", {})
    skip_auths = _authorized_skips(
        events, _status_map, activation_uid,
        steps=[uid for uid, st in _status_map.items() if st == "skipped"])
    unverified = [
        uid for uid, status in _status_map.items()
        if uid in decls
        and not (status == "verified" or (status == "skipped" and uid in skip_auths)
                 # F1 step 5 (design r4.1 Q4, minimal B3): the derived status the
                 # policy overlay gives a node the bound claim policy excluded,
                 # materialized and behind satisfied upstream. Only a VERIFIED
                 # release run can carry it; no dev run ever does.
                 or status == _obligations.NOT_APPLICABLE_STATUS)
    ]
    if unverified:
        print(f"BLOCKED: assert_all_steps_verified — steps not yet verified: {unverified} (v1.62 B3)",
              file=sys.stderr)
        print(f"BLOCKED: assert_all_steps_verified — steps not yet verified: {unverified} (v1.62 B3)")
        sys.exit(5)

    # B3-extension (v1.62 Argus A91 2026-06-01): for verification_class:true steps that were
    # "verified" via an agent-written natural_verdict (not an explicit verification_receipt),
    # recompute criteria against substrate if trust_level is auto or deterministic.
    # This closes the soft-attestation hole where an agent types natural_verdict:pass on
    # criteria that the engine can compute — same shape as the removed --verification-data-stdin
    # hatch but inside the gate rather than the verify-step command.
    ctx = build_run_context_uids(pr, activation_uid)
    for step_uid, decl in decls.items():
        if not decl.get("verification_class"):
            continue  # only vc:true steps
        trust = decl.get("trust_level", "auto-with-verification")
        if trust not in ("auto-with-verification", "auto"):
            continue  # approval-required steps use human judgment; skip
        # Check if this step has only a natural_verdict "receipt" (no explicit verification_receipt)
        has_explicit_receipt = any(
            ev.get("event") == "verification_receipt" and ev.get("step") == step_uid
            for ev in events
        )
        has_natural_verdict = any(
            ev.get("event") == "step_completed" and ev.get("step") == step_uid
            and (ev.get("data") or {}).get("natural_verdict") in ("pass", "fail")
            for ev in events
        )
        if has_explicit_receipt or not has_natural_verdict:
            continue  # already has a real receipt, or no natural_verdict to recompute
        # Recompute: engine evaluates the criteria against current substrate
        criteria = decl.get("exit_criteria") or []
        if not criteria:
            continue  # empty criteria already handled by B1
        snapshot = build_snapshot(criteria, ctx)
        # d2f8a91c fix pt.3 (Talos T28, 2026-07-09): evaluate_criterion's 4th positional
        # param (run_events) is required for human:/aggregate: dispatch but was omitted
        # here, so any recomputed step with an aggregate: criterion always errored —
        # caught live: mount-gate's 05d9ecc5 (a genuinely PASSING real test_aggregate
        # already in the log) errored at workflow_complete instead of reading it.
        # d9ca03fd: recompute also goes through the single obligation resolver so an
        # authorized producer skip waives dependent criteria here too.
        per_criterion = _evaluate_criteria_with_obligations(
            criteria, ctx, snapshot, events, state, decls,
            activation_uid, consumer_step=step_uid,
        )
        # f0153d5c0e74 AC6: the same one roll-up as verify-step, never a second copy.
        from lib import verification_receipt as _vr
        verdict = _vr.rollup(per_criterion)
        total = len(per_criterion)
        passes = sum(1 for p in per_criterion if p["verdict"] == "pass")
        receipt_ev = make_event(
            "verification_receipt", actor, step=step_uid,
            trace_id=activation_uid, parent_span_id=None,
            data=stamp_tested_tree({
                "verifier_role_resolved": "engine-recomputed-at-close",
                "verdict": verdict,
                "per_criterion": per_criterion,
                "rubric_scores": {"exit_criteria_coverage": passes / total if total else 0.0},
                "overall_rationale": (
                    f"B3-extension: engine-recomputed at workflow_complete (replaced agent-written "
                    f"natural_verdict; {passes}/{total} criteria pass) (Argus A91 2026-06-01)"
                ),
            }, subject=f"step {step_uid!r} (engine-recomputed at workflow_complete)")
        )
        if not dry_run:
            append_event(run_folder, receipt_ev)
        events.append(receipt_ev)
        print(f"  [{'DRY-RUN ' if dry_run else ''}B3-ext] engine-recomputed {step_uid}: {verdict} "
              f"({passes}/{total} criteria)", file=sys.stderr)
        if verdict != "pass":
            print(f"BLOCKED: B3-extension recompute — step {step_uid!r} fails criteria (v1.62 B3-ext)",
                  file=sys.stderr)
            sys.exit(5)

    # Three-pipeline coupling enforcement (v1.51): refuse close if triggered activations not done.
    # E1 fix (v1.53): emit parseable BLOCKED: line + sys.exit(5) instead of raising ContractError.
    # build-release.py greps for "BLOCKED:" prefix; ContractError was swallowed silently (exit 137).
    allowed, reason = check_triggered_pipeline_completion(activation)
    if not allowed:
        print(f"BLOCKED: complete-workflow coupling enforcement — {reason}", file=sys.stderr)
        print(f"BLOCKED: complete-workflow coupling enforcement — {reason}")
        sys.exit(5)

    # aaf96178 fix (Talos 2026-07-05): all real gates (B3, B3-ext, three-pipeline
    # coupling) have now run — a dry-run preview must fail exactly like a real
    # complete-workflow on a genuine gate failure (sys.exit(5) above already fires
    # identically either way). Only the terminal writes below are skipped.
    # THE FAN-IN GATE RUNS BEFORE ANY TERMINAL WRITE. A cycle with no typed
    # passing evidence must refuse while nothing has moved; discovering that
    # after the run is complete and the activation retired would leave a closed
    # cycle that can never be released and never be re-closed.
    _dev_spec_uid = activation["frontmatter"].get("dev_spec_uid")
    try:
        # PROVENANCE BEFORE CLOSE (2175f969), checked before the bundle gate and
        # before any terminal write, because the cheapest refusal is the one
        # that happens while nothing has moved.
        if _dev_spec_uid:
            assert_canonical_provenance_exists(
                activation_uid, _dev_spec_uid,
                str(pr["frontmatter"].get("uid") or ""), run_folder)
        _releasable = ensure_releasable_dev_closure(
            activation, _dev_spec_uid, actor, run_folder, events, dry_run=True,
            release_run_uid=str(pr["frontmatter"].get("uid") or ""))
    except ValidationError as refusal:
        # Same shape as every other close gate: a parseable BLOCKED line and a
        # non-zero exit, because build-release greps for the prefix and a raised
        # exception was historically swallowed as exit 137.
        print(f"BLOCKED: complete-workflow fan-in gate — {refusal}", file=sys.stderr)
        print(f"BLOCKED: complete-workflow fan-in gate — {refusal}")
        sys.exit(5)

    # RETRY IS CONVERGENCE, NOT REPETITION. A second close of an already-complete
    # run must say what it did rather than re-running a transaction whose gates
    # assume a live run: "did not duplicate" is also true of a close that refused
    # and changed nothing, and those are different outcomes for the caller.
    if not dry_run and str(pr["frontmatter"].get("status") or "") == "complete":
        converged = ensure_releasable_dev_closure(
            activation, _dev_spec_uid, actor, run_folder, events,
            release_run_uid=str(pr["frontmatter"].get("uid") or ""))
        print(f"  [converged] terminal bundle already present or completed: "
              f"{converged}", file=sys.stderr)
        return "workflow_complete (converged)"

    if dry_run:
        _bundle = (
            f", flip dev-spec {_releasable['dev_spec_uid']!r} to done, mint governed "
            f"completion report {_releasable['completion_report_uid']!r}, and bind "
            f"acceptance evidence {_releasable['acceptance_evidence']}"
            if _releasable.get("dev_spec_uid") else ""
        )
        return _dry_run_report(
            "complete-workflow",
            f"all close gates pass for {activation_uid!r} — would emit workflow_complete, "
            f"flip pipeline-run {pr['frontmatter'].get('uid')!r} status to complete, retire "
            f"activation {activation_uid!r}, render completion-report.md, run the close-out "
            f"hook{_bundle}"
        )

    parent = find_event_span(events, "human_signoff") or (events[-1]["span_id"] if events else None)
    ev, status_ev, fm, _refresh_warn = project_run_terminal(
        pr, run_folder, activation_uid, actor, events, parent=parent)
    for _w in _refresh_warn:
        print(f"[WARN] {_w}", file=sys.stderr)
    # v1.47.0.1 fix-on-see (argus-a76 2026-05-20 per inbox note c3b8a7e1):
    # Also close the v1.4-shape activation entry pipeline-activate.py wrote.
    # Pre-fix: pipeline-runtime activation entries accumulated as status:active
    # indefinitely (only mark_superseded closed them); workflow_complete didn't.
    # Resulted in ADR-016 substrate violations at build pre-flight when
    # validate-capability-membership.py found multiple status:active entries
    # for agent slug `pipeline-runtime` (Vela V47 catch 2026-05-18 — 3 stale
    # entries cleaned via fix-on-see).
    afm = activation["frontmatter"]
    afm["status"] = "retired"
    afm["closure_reason"] = "pipeline-complete"
    afm["retired_at"] = TODAY
    afm["modified"] = TODAY
    afm["modified_by"] = SCRIPT_NAME
    write_vault_entry(activation_uid, afm, activation["body"])
    write_run_state_json(run_folder, fm, derive_state(read_events(run_folder)), activation_uid)

    # B7 (v1.62): render completion report from run.jsonl
    #: The run identity `load_run` resolved, not the activation's — it is what
    #: binds the release receipts to the bytes this run ships (S4-2).
    _release_run_uid = str(fm.get("uid") or "")
    _report = render_completion_report(activation_uid, run_folder, events,
                                       release_run_uid=_release_run_uid,
                                       policy_state=_derive_policy_state(
                                           fm, events, activation_uid))
    print(f"  [completion-report] written to {run_folder}/completion-report.md", file=sys.stderr)

    # B6 (v1.62): close-out hook — auto-mark completed work items done
    dev_spec_uid = afm.get("dev_spec_uid")
    _close_out_uids = run_close_out_hook(activation, dev_spec_uid, actor)
    if _close_out_uids:
        print(f"  [close-out] marked done: {_close_out_uids}", file=sys.stderr)

    # The releasable bundle (a54b9889 C0): report first, then the dev-spec flip.
    _welded = ensure_releasable_dev_closure(
        activation, dev_spec_uid, actor, run_folder, events,
        release_run_uid=_release_run_uid)
    if _welded.get("dev_spec_uid"):
        print(f"  [fan-in] dev-spec {_welded['dev_spec_uid']} done; report "
              f"{_welded['completion_report_uid']}; evidence "
              f"{_welded['acceptance_evidence']}", file=sys.stderr)

    # C.5 — Stream C auto-emission: tropo.pipeline.closed (v1.58)
    # Sandbox-aware + fail-loud since 7627b589 -- see _emit_pipeline_event.
    _emit_pipeline_event("tropo.pipeline.closed", "evergreen",
                         {"activation_uid": activation_uid,
                          "pipeline_run_uid": pr["frontmatter"].get("uid")})
    return "workflow_complete"


def _receipt_disclosure_lines(payloads: list[dict]) -> list[str]:
    """F1 §2's one grouped NOT APPLICABLE / NOT RUN disclosure, in the one home.

    §2: "Print one grouped NOT APPLICABLE / NOT RUN disclosure at freeze,
    carrying the same data through fire and final reporting", and "All consumers
    share this distinction: runtime receipt writer, freeze, publisher/promote,
    shadow ship, harness checker, progress/status and reporting." This file is
    the "final reporting" consumer, and the two wordings are NOT spelled here:
    `release_verify.disclosure_lines` is the one home, so the report, the freeze
    and the fire cannot come to say different things about the same row.

    THE ONE RULE APPLIED HERE is §2's precedence: "A prior explicit skip remains
    explicitly excused unless superseded by real passing execution", so a policy
    row that lands after a human's excusal is later but not stronger and does
    not displace it. That rule's authority is `resolve_receipt_set`, which
    enforces it for the freeze and the fire; it is mirrored here, on the
    library's own `is_policy_excluded` / `is_explicitly_excused` predicates,
    because a completion report must not REFUSE the way a gate does — and every
    call into `resolve_receipt_set` can refuse (missing instrument, failing
    verdict, mode rule), which would leave a run with a real failure unable to
    render a report at all.
    """
    from lib import release_verify as _rv
    history: dict = {}
    for payload in payloads:
        try:
            receipt = _rv.validate_receipt(payload)
        except Exception:
            #: An unreadable row cannot be ranked against readable ones. It is
            #: not silently green either — it has no disclosure line, and the
            #: gates still refuse it where refusing is the operator's next move.
            continue
        history.setdefault(receipt.instrument, []).append(receipt)
    winners: dict = {}
    for instrument, rows in history.items():
        rows.sort(key=lambda r: str(r.completed_at or ""))
        winner = rows[-1]
        if winner.is_policy_excluded:
            excusals = [r for r in rows[:-1] if r.is_explicitly_excused]
            if excusals:
                winner = excusals[-1]
        winners[instrument] = winner
    return _rv.disclosure_lines(winners)


def _criterion_truth(criteria: list, per_criterion: list) -> tuple:
    """Per-criterion truth for a run with a BOUND claim policy (A179 item 3).

    Returns `(coverage_text, criterion_lines, carried)`.

    Argus A179: "The report still prints plain checkmarks and Coverage:100% for
    policy-carried criteria ... Render NOT APPLICABLE / NOT RUN per criterion,
    zero examined criteria as coverage N/A, and keep policy satisfaction
    separate from execution." Measured on the fixture before this: a step whose
    one criterion was carried by the bound policy rendered

        - Criteria declared: 1  Coverage: 100%
          ✓ `triggered_test_spec.uid populated` → pass

    — the same two glyphs a criterion that was actually examined and actually
    passed prints. Nothing ran.

    THREE DISPOSITIONS, THREE LINES. A per_criterion row whose disposition is
    `satisfied_by_policy` reads NOT APPLICABLE: it is `pass` for control flow
    (`criterion_result_from_obligation`) and that verdict is deliberately not
    shown here, because control flow is not examination. A DECLARED criterion
    with no row at all reads NOT RUN — today it rendered as nothing, so a step
    verified by a `verification_command` silently dropped every criterion it
    declared. Everything else is examined, and keeps its ✓/✗ and its verdict.

    COVERAGE IS A FRACTION OF EXAMINED CRITERIA, never of declared ones, and a
    policy-carried criterion is in neither the numerator nor the denominator.
    With nothing examined there is no fraction to print, so the line says N/A
    and how many the policy carried, rather than the 1.0 that
    `rubric_scores.exit_criteria_coverage` still stores for compatibility
    (`action_verify_step` :8083-8086; other readers of that field are
    unchanged, and this function reads none of it).

    Rows that name no declared criterion — `verification_command: …`,
    `evidence_ref: …` — are examined and render after the declared ones.
    """
    pending = list(per_criterion)
    rendered: list[dict] = []
    for criterion in criteria:
        match = None
        for row in pending:
            if (row.get("criterion") or row.get("expression")) == criterion:
                match = row
                break
        if match is None:
            rendered.append({"expression": criterion, "kind": "not_run"})
            continue
        pending.remove(match)
        rendered.append({"expression": criterion, "row": match})
    for row in pending:
        rendered.append({"expression": row.get("expression")
                         or row.get("criterion", "?"), "row": row})

    lines = []
    examined = 0
    passes = 0
    carried = 0
    for item in rendered:
        expr = item["expression"]
        row = item.get("row")
        if row is None:
            lines.append(f"  ? `{expr}` → NOT RUN")
            continue
        if row.get("disposition") == _obligations.SATISFIED_BY_POLICY:
            carried += 1
            lines.append(f"  — `{expr}` → NOT APPLICABLE (claim policy)")
            continue
        verdict = row.get("verdict", "?")
        examined += 1
        if verdict == "pass":
            passes += 1
        lines.append(f"  {'✓' if verdict == 'pass' else '✗'} `{expr}` → {verdict}")

    coverage_text = (f"Coverage: {passes}/{examined}" if examined else
                     f"Coverage: N/A (0 examined; {carried} carried by claim policy)")
    return coverage_text, lines, carried


def render_completion_report(activation_uid: str, run_folder: Path,
                             events: list[dict], *,
                             release_run_uid: str = "",
                             policy_state: "dict | None" = None,
                             write: bool = True) -> str:
    """B7 (v1.62): Render a per-step completion report from run.jsonl.

    Produces a human-readable summary of:
    - Every step: status, verdict, per-criterion breakdown, artifact links
    - Overall pass/fail counts and rubric coverage
    - Close-out items

    Per completion-report.capsule schema (v1.62 Lane A).
    Called at workflow_complete and renderable on-demand.

    `release_run_uid` IS THE RUN THIS REPORT IS ABOUT, and without it no
    release-verification-receipt is read (S4-2). This function acquired a
    consumer of those receipts without acquiring the binding they carry: every
    other reader of the row type asks whether the bytes it names are the bytes
    about to ship — `resolve_receipt_set` asks it as a refusal,
    `blocking_prior_receipt` as a non-refusing filter, and the row's own
    producer resolves the live digest through `release_package.active_candidate`
    before it writes. This one treated "a row exists in this journal" as "a row
    describes this release". Because `candidate_invalidated` + `candidate_built`
    is the SUPPORTED response to changed source, a journal legitimately
    accumulates receipts for retired bytes, and they were read as current:
    measured, a NOT APPLICABLE row for candidate A flipped a run shipping
    candidate B from FAIL to PASS, while `resolve_receipt_set` on the same
    evidence refused outright. The caller holds the run identity `load_run`
    resolved; the default drops every release receipt, which is the conservative
    direction — nodes read Unverified and Overall reads FAIL.

    `write=False` IS A PURE PREVIEW (design r4.1 §4, case 7; A179 item 3): the
    report string is returned and NOTHING is written — not completion-report.md,
    not anything else under the run folder or the studio root. It is the same
    contract the dry-run verbs hold, measured the same way, by `tree_hash` over
    every file under the scratch root. `ensure_releasable_dev_closure` takes it:
    that caller wants the STRING, for the body of the governed completion-report
    entry it mints, and its incidental write landed a SECOND render over the one
    `action_complete_workflow` had just written — a render that is handed no
    `policy_state`, so on a release run the file on disk lost the Claim Policy
    section and the policy-truthful criterion lines the terminal had produced.
    `action_complete_workflow` keeps `write=True`; it is the writer.
    """
    from lib import release_package as _pkg_report, release_verify as _rv_report

    decls: dict[str, dict] = {}
    step_status: dict[str, str] = {}
    step_artifacts: dict[str, list] = {}
    step_verdicts: dict[str, dict] = {}
    #: F1 §2's "final reporting" consumer. Collected in the same pass; ranked
    #: and worded by _receipt_disclosure_lines below.
    release_receipts: list[tuple] = []

    for ev in events:
        et = ev.get("event") or ev.get("type", "")
        step = ev.get("step")
        data = ev.get("data") or {}
        if et == "step_declared" and step:
            decls[step] = data
        elif et == "step_completed" and step:
            step_status[step] = "completed"
            step_artifacts[step] = data.get("artifact_links") or []
            # Per pipeline-run.capsule Rule 8: verification_class:true steps may be
            # verified via natural_verdict in step_completed (no explicit receipt needed).
            # The completion report must honor this path so it agrees with the close gate.
            # (Argus A91 2026-06-01 substrate analysis; Option A fix for run 1db53550 gap.)
            nat = data.get("natural_verdict")
            if nat in ("pass", "fail"):
                step_status[step] = "verified"
                step_verdicts[step] = {
                    "verifier_role_resolved": "natural-verdict",
                    "verdict": nat,
                    "per_criterion": [],
                    "rubric_scores": {"exit_criteria_coverage": 1.0 if nat == "pass" else 0.0},
                    "overall_rationale": f"natural_verdict:{nat} from step_completed (pipeline-run.capsule Rule 8)",
                }
        elif et == "verification_receipt" and step:
            step_status[step] = "verified"
            step_verdicts[step] = data
        elif et == _rv_report.RECEIPT_KIND and step:
            #: KEYED ON THE INSTRUMENT'S OWN NODE, NOT ON THE ENVELOPE (S4-6).
            #: `release_verify` resolves instrument identity from the payload's
            #: `instrument` everywhere it reads these rows; this branch keyed on
            #: the envelope's `step`, a second convention, so a row whose
            #: envelope pointed at an unrelated declared node marked THAT node
            #: not-applicable — measured. Today's single writer derives both
            #: from one step_uid and they cannot disagree; a row where they do
            #: is not evidence about any node this report can trust, so it is
            #: dropped rather than attributed to either.
            node = _rv_report.INSTRUMENT_NODES.get(str(data.get("instrument") or ""))
            if node and node == step:
                release_receipts.append((node, data))
        elif et == "step_failed" and step:
            step_status[step] = "failed"

    #: S4-2 — WHICH OF THESE ROWS ARE ABOUT THE BYTES THIS RELEASE SHIPS.
    #: Resolved ONCE, here, through `release_package.active_candidate` — the
    #: same canonical reader the producer of these rows already calls before it
    #: writes, and the same one the freeze uses — so producer and report agree
    #: about which bytes are live by construction rather than by two
    #: implementations happening to match. No candidate-lifecycle rule is
    #: restated: invalidation ordering and the two-live-candidates refusal stay
    #: inside that reader.
    #:
    #: One filter at the one collection point serves all three consumers below
    #: (the classification loop, the per-step line, and
    #: `_receipt_disclosure_lines`), so no third mirror of the precedence rule
    #: is created — each keeps its one rule and simply receives a narrower list.
    #:
    #: `PackageRefusal` is caught SPECIFICALLY, never bare `Exception`: an
    #: ambiguous candidate stream means the evidence set does not say which
    #: bytes it describes, which is "no attributable bytes", while a bare catch
    #: would swallow a real defect. A completion report must not refuse the way
    #: a gate does, so the answer is an empty set and a FAIL, not an exception.
    live_candidate = ""
    if release_run_uid:
        try:
            live_candidate = str(
                (_pkg_report.active_candidate(events, release_run_uid)
                 or {}).get("candidate_sha256") or "")
        except _pkg_report.PackageRefusal:
            live_candidate = ""
    release_receipts = [
        (node, data) for node, data in release_receipts
        if live_candidate
        and str(data.get("candidate_sha256") or "") == live_candidate
        and str(data.get("release_run_uid") or "") == release_run_uid
    ]

    #: F1 §2 — THE TWO KINDS OF SKIP, TOLD APART. Before this the renderer had
    #: no branch for release-verification-receipt at all (it keys on the
    #: dev-pipeline's generic `verification_receipt` name), so a claim-policy
    #: exclusion and a founder's excusal both rendered as a step that never
    #: reported: status "declared", verdict "—", counted Unverified. Same line
    #: for "no declared claim required this" and "a human chose not to look",
    #: which is the one conflation §2 exists to prevent.
    #:
    #: Only `skipped` rows are read here. A pass or fail release receipt is
    #: already accounted for by the generic receipt the same transaction writes,
    #: and re-grading it from a second source would be a second reader of one
    #: fact.
    policy_excluded_steps: set = set()
    excused_steps: set = set()
    #: B1 v3: the receipt scan answers "which excusals name the bytes this
    #: release ships"; under a bound context WHO excused a step is the
    #: resolver's answer alone (below), and these two sets are compared so the
    #: report can say an excusal stands but is not yet recorded for these bytes.
    excused_on_bytes: set = set()
    excused_unrecorded: set = set()
    unauthorized_skips: set = set()
    for node, payload in release_receipts:
        if str(payload.get("verdict") or "") != "skipped":
            continue
        if str(payload.get("skip_basis") or "").strip() == _rv_report.SKIP_BASIS_CLAIM_POLICY:
            policy_excluded_steps.add(node)
        else:
            excused_on_bytes.add(node)
    excused_steps |= excused_on_bytes
    #: §2's precedence, the same one _receipt_disclosure_lines applies: "A prior
    #: explicit skip remains explicitly excused unless superseded by real
    #: passing execution." A policy row beside a human excusal for the same node
    #: does not relabel "we chose not to look" as "nobody needed to look".
    #: F1 step 5 (design r4.1 §3, point 4): a caller holding the policy-overlaid
    #: state hands it in, and the report reads the ONE derived status rather than
    #: inferring applicability from receipts on its own — so a node with a
    #: policy row whose upstream is still unsatisfied reads declared here too.
    #: Authorized skip is read first (§4: "the report and every disclosure check
    #: authorized-skip status first"), so a human excusal whose receipt named
    #: bytes a rebuild retired still reads EXCUSED. With no policy_state (every
    #: caller before step 5, and every dev-closure report) nothing here changes.
    _bound_status = getattr(getattr((policy_state or {}).get("policy_view"), "context", None),
                            "status", "ABSENT")
    if policy_state is not None and _bound_status != "ABSENT":
        # Only for a run with a claim policy (critic A, T73): a dev or pre-F1
        # run's report keeps its old wording exactly.
        _overlaid = policy_state.get("step_status") or {}
        #: The ONE predicate for an authorized skip (F1 step 5a, critic B's B1):
        #: the resolver's ordered, named chain through `_authorized_skips`, the
        #: same answer the projection reads. This used to test membership in
        #: derive_state's `skip_authorizations`, which accepts any authorization
        #: row with no ordering and no trace check, so on an edited journal this
        #: report said "excused (authorized)" while the projection said BLOCKED.
        #: v3: the resolver's answer REPLACES the receipt seed here rather than
        #: joining it — a planted excusal row with no chain behind it must not
        #: read excused (the projection now reads it BLOCKED), and an excusal
        #: whose receipt names retired bytes is still excused but is said to be
        #: not yet recorded for these bytes, which is what the projection's
        #: STALE row says in its own words.
        _skipped = {uid for uid, st in _overlaid.items() if st == "skipped"}
        _authorized = set(_authorized_skips(
            events, _overlaid, activation_uid, steps=sorted(_skipped)))
        excused_steps = set(_authorized)
        excused_unrecorded = _authorized - excused_on_bytes
        unauthorized_skips = _skipped - _authorized
        policy_excluded_steps = {uid for uid, st in _overlaid.items()
                                 if st == _obligations.NOT_APPLICABLE_STATUS}
    policy_excluded_steps -= excused_steps

    lines = [
        f"# Completion Report — Activation {activation_uid}",
        f"Generated: {now_iso()}",
        "",
        "## Per-Step Verdicts",
        "",
    ]

    total_steps = len(decls)
    pass_count = 0
    fail_count = 0
    unverified_count = 0
    not_applicable_count = 0
    #: A179 item 3. Per-criterion truth is rendered ONLY for a run with a bound
    #: claim policy — the same `_bound_status != "ABSENT"` gate the excusal
    #: resolution above uses. A dev run and every pre-F1 run take the old branch
    #: unchanged, so their reports stay byte-identical
    #: (`test_derive_state_receipt_parity.py`, AC2 case 3).
    _criterion_truth_on = policy_state is not None and _bound_status != "ABSENT"
    policy_carried_criteria = 0

    for step_uid, decl in decls.items():
        status = step_status.get(step_uid, "declared")
        verdict_data = step_verdicts.get(step_uid, {})
        verdict = verdict_data.get("verdict", "—")
        criteria = decl.get("exit_criteria") or []
        per_criterion = verdict_data.get("per_criterion") or []
        artifacts = step_artifacts.get(step_uid) or []
        rubric = verdict_data.get("rubric_scores", {})
        coverage = rubric.get("exit_criteria_coverage", 0.0)

        #: F1 §2, the two kinds, each read from the release receipt rather than
        #: from the absence of one. NOT APPLICABLE leaves `unverified` because
        #: no declared claim required the instrument — it is not a hole in the
        #: evidence. EXCUSED stays counted Unverified exactly as it is today,
        #: because §2 says its verdict on these bytes is unknown and that is the
        #: line which has to keep reading uncomfortably.
        if step_uid in policy_excluded_steps:
            not_applicable_count += 1
            status = "not-applicable"
            verdict = "skipped (claim policy)"
            marker = "—"
        elif step_uid in excused_steps:
            unverified_count += 1
            status = "excused"
            verdict = ("skipped (authorized; not yet recorded for these bytes)"
                       if step_uid in excused_unrecorded else "skipped (authorized)")
            marker = "⚠"
        elif step_uid in unauthorized_skips:
            #: B1 v3, bound contexts only: the journal says skipped and the
            #: resolver vouches for nobody. Saying "declared" here (the fold has
            #: no step_skipped branch) asserted the step was never touched.
            unverified_count += 1
            status = "skipped (unauthorized)"
            verdict = "— no ordered, named authorization in this run's journal"
            marker = "⚠"
        elif verdict == "pass":
            pass_count += 1
            marker = "✓"
        elif verdict in ("fail", "error"):
            fail_count += 1
            marker = "✗"
        else:
            # S6 fix (e7c1a4b9, v1.80): verification_class:false steps use completion as their
            # terminal gate — "completed" IS a pass (pipeline-run.capsule Rule E2, auto-receipt).
            # The prior renderer counted them as Unverified, producing "FAIL/Unverified:4" over
            # a 6/6-verified run. Only verification_class:true steps without a real verdict are
            # genuinely unverified.
            if not decl.get("verification_class") and status == "completed":
                pass_count += 1
                verdict = "pass (auto)"
                marker = "✓"
            else:
                unverified_count += 1
                marker = "?"

        lines.append(f"### {marker} {step_uid} — {status} / {verdict}")
        lines.append(f"- Owner: {decl.get('step_owner_role', '—')}")
        if _criterion_truth_on:
            #: A179 item 3: EXAMINED/CARRIED/NOT RUN, told apart, and a coverage
            #: line that is a fraction of what was examined or else says N/A.
            #: `rubric_scores.exit_criteria_coverage` is left exactly as the
            #: verifier wrote it, for its other readers; it is not read here.
            _cov_text, _crit_lines, _carried = _criterion_truth(criteria, per_criterion)
            policy_carried_criteria += _carried
            lines.append(f"- Criteria declared: {len(criteria)}  {_cov_text}")
            if artifacts:
                lines.append(f"- Artifacts: {', '.join(str(a) for a in artifacts)}")
            if _crit_lines:
                lines += _crit_lines
            elif not criteria:
                lines.append("  *(no exit_criteria declared — hollow step)*")
        else:
            lines.append(f"- Criteria declared: {len(criteria)}  Coverage: {coverage:.0%}")
            if artifacts:
                lines.append(f"- Artifacts: {', '.join(str(a) for a in artifacts)}")
            if per_criterion:
                for c in per_criterion:
                    c_verdict = c.get("verdict", "?")
                    c_expr = c.get("expression") or c.get("criterion", "?")
                    c_marker = "✓" if c_verdict == "pass" else "✗"
                    lines.append(f"  {c_marker} `{c_expr}` → {c_verdict}")
            elif not criteria:
                lines.append("  *(no exit_criteria declared — hollow step)*")
        lines.append("")

    #: F1 §2's grouped disclosure, carried into final reporting in the same
    #: wording the freeze and the fire print. Rendered only when there is
    #: something to disclose, so a release with nothing skipped is byte-for-byte
    #: the report it was.
    disclosure = _receipt_disclosure_lines([data for _node, data in release_receipts])
    if disclosure:
        lines += ["## Instrument Disclosures", ""] + disclosure + [""]

    #: F1 step 5: a release run whose bound policy is UNVERIFIABLE or DRIFTED says
    #: so, with the reason, wherever it is shown (design r4.1 §2). Rendered only
    #: then, so every other report is byte-for-byte what it was.
    _policy_context = getattr((policy_state or {}).get("policy_view"), "context", None)
    if _policy_context is not None:
        from lib import release_applicability as _ra_report  # noqa: PLC0415
        if _policy_context.status in (_ra_report.CONTEXT_UNVERIFIABLE,
                                      _ra_report.CONTEXT_DRIFTED):
            lines += ["## Claim Policy", "",
                      f"- {_policy_context.status}: {_policy_context.reason}"]
            if _policy_context.recovery:
                lines.append(f"- {_policy_context.recovery}")
            lines.append("")

    lines += [
        "## Summary",
        "",
        f"- Steps total: {total_steps}",
        f"- Passed: {pass_count}",
        f"- Failed: {fail_count}",
        f"- Unverified: {unverified_count}",
    ]
    if not_applicable_count:
        lines.append(f"- Not applicable (claim policy): {not_applicable_count}")
    #: A179 item 3: the step count and the CRITERION count are different facts —
    #: a step can be executed and verified while one of its criteria was carried
    #: by the policy. Rendered only when there is one, so every report that has
    #: none is the report it was.
    if policy_carried_criteria:
        lines.append(f"- Criteria carried by claim policy: {policy_carried_criteria}")
    lines.append(
        f"- Overall: {'PASS' if fail_count == 0 and unverified_count == 0 else 'FAIL'}")

    report = "\n".join(lines)

    # Write to run folder for persistence — unless this is a pure preview.
    if write:
        report_path = run_folder / "completion-report.md"
        report_path.write_text(report, encoding="utf-8")

    return report


def action_resume_from_log(activation_uid: str) -> dict:
    activation, pr, run_folder, events, state = load_run(
        activation_uid, inspection=True)
    decls = get_step_declarations(events)
    eligible = compute_eligible_steps(state, decls, events=events, activation_uid=activation_uid,
                                      applicability=_policy_applicability(state))
    return {
        "pipeline_run_uid": pr["frontmatter"].get("uid"),
        "current_step": state.get("current_step"),
        "eligible_steps": eligible,
        "run_status": state.get("run_status"),
        "last_event_ts": state.get("last_event_ts"),
    }


def action_amend_step_criteria(
    activation_uid: str,
    step_uid: str,
    new_criteria: list[str],
    actor: str,
    verification_command: str | None = None,
    dry_run: bool = False,
) -> str:
    """Gap-3 fix (Vela V56 00000660 2026-06-01): amend exit_criteria on a declared step.

    Writes a step_criteria_amended event to run.jsonl. get_step_declarations
    prefers the latest amendment over the original step_declared, so re-authored
    step definitions reach verify-step without re-bootstrapping the run.
    """
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    decls = get_step_declarations(events)
    if step_uid not in decls:
        raise ValidationError(f"step {step_uid!r} not in activation contract; cannot amend")
    data: dict = {"step_id": step_uid, "exit_criteria": new_criteria}
    # 3d8d4351 AC6: the two truncation points cured. `verification_command`
    # is None when the caller did not touch it (key absent = no change) and
    # "" when the caller EXPLICITLY cleared it (key present and empty = the
    # reader removes the declaration's command). The prior `if verification_
    # command:` treated both the same — a requested clear silently kept the
    # old command, the exact defect AC6 names.
    if verification_command is not None:
        data["verification_command"] = verification_command
    if dry_run:
        return _dry_run_report(
            "amend-step-criteria",
            f"would emit step_criteria_amended for {step_uid!r} → {new_criteria!r}"
            + (f" (verification_command={verification_command!r})" if verification_command else "")
        )
    ev = make_event("step_criteria_amended", actor, step=step_uid,
                    trace_id=activation_uid, parent_span_id=None, data=data)
    append_event(run_folder, ev)
    events.append(ev)
    write_run_state_json(run_folder, pr["frontmatter"], derive_state(events), activation_uid)
    return f"amended:{step_uid} ({len(new_criteria)} criteria)"


def action_mark_superseded(activation_uid: str, superseded_by: str, supersession_reason: str,
                            actor: str, dry_run: bool = False) -> str:
    activation, pr, run_folder, events, state = load_run(activation_uid, dry_run=dry_run)
    fm = pr["frontmatter"]
    if actor not in (fm.get("owner"), fm.get("principal"), fm.get("authorized_by")):
        raise ContractError(f"mark-superseded invoker {actor!r} is not owner/principal/authorized_by")
    if supersession_reason not in ("self-bootstrap", "contract-modification", "restart-from-scratch", "other"):
        raise ContractError(f"invalid supersession_reason {supersession_reason!r}")
    if dry_run:
        # aaf96178 (Talos 2026-07-05): this is the exact action the incident fired on —
        # a "safe preview" mark-superseded --dry-run actually wrote to disk. Fixed by
        # threading dry_run all the way through: validation above still runs for real
        # (an invalid actor/reason must still surface as an error in preview), but the
        # activation_superseded event + the activation-entry retirement below are gated.
        return _dry_run_report(
            "mark-superseded",
            f"would emit activation_superseded for {activation_uid!r} (superseded_by={superseded_by!r}, "
            f"reason={supersession_reason!r}) and flip activation status to retired"
        )
    parent = events[-1]["span_id"] if events else None
    ev = make_event("activation_superseded", actor,
                    trace_id=activation_uid, parent_span_id=parent,
                    data={"superseded_by": superseded_by,
                          "supersession_reason": supersession_reason,
                          "prior_status_at_supersession": state.get("run_status")})
    append_event(run_folder, ev)
    # Flip activation entry to closed
    afm = activation["frontmatter"]
    afm["status"] = "retired"
    afm["closure_reason"] = "self-validating-bootstrap-supersession"
    afm["retired_at"] = TODAY
    afm["superseded_by"] = superseded_by
    write_vault_entry(activation_uid, afm, activation["body"])
    write_run_state_json(run_folder, fm, derive_state(read_events(run_folder)), activation_uid)
    return f"superseded:{activation_uid}:by:{superseded_by}"


# ---------------------- main / argparse ----------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=SCRIPT_NAME, description="v1.46.0 pipeline-runtime engine")
    p.add_argument("--activation-uid", required=True,
                   help="8-hex UID of pipeline-activate.py's activation entry")
    p.add_argument("--json", action="store_true", help="emit structured JSON to stdout")
    p.add_argument("--dry-run", action="store_true", help="render intended events without writing")
    p.add_argument("--actor", default="user",
                   help="actor UID for events written by this invocation (defaults to 'user')")
    sub = p.add_subparsers(dest="action", required=False)

    sub.add_parser("bootstrap", help="initial pipeline-run authoring + contract lock").add_argument(
        "--contract-input", help="YAML/JSON file with skips_authorized_upfront / additional_steps_added / "
                                 "trust_overrides / human_instructions / supersedes_activation / supersession_reason")

    ss = sub.add_parser("step-start")
    ss.add_argument("step_uid")
    ss.add_argument("--deliberate", action="store_true",
                    help="start a step that is NOT APPLICABLE under the release's bound "
                         "claim policy, on purpose; recorded on the event (F1 step 5)")

    sc = sub.add_parser("step-complete")
    sc.add_argument("step_uid")
    sc.add_argument("--artifact-links", required=True,
                    help="comma-separated paths or UIDs")
    sc.add_argument("--natural-verdict",
                    help="for verification-class steps: 'pass' or 'fail' from natural output")
    # Metis ruling (evt_823a851052454a86_00000020, built by talos-t53 2026-08-29):
    # vc:false instrument steps route around verify-step entirely — the AC7
    # release-verification-receipt needs the same evidence-passthrough here.
    # Absent these flags, step-complete behavior is byte-for-byte unchanged.
    sc.add_argument("--execution-mode", choices=("machine", "human", "agent"),
                    default="machine",
                    help="who executed an instrument step's evidence (machine = "
                         "default engine behavior, no evidence consumed)")
    sc.add_argument("--evidence-ref", default="",
                    help="governed vault entry UID backing an agent/human execution "
                         "mode; the receipt consumes it, the engine never synthesizes it")

    vs = sub.add_parser("verify-step")
    vs.add_argument("step_uid")
    # v1.93 (argus-a161; Mike-authorized). release_verify's own doctrine: the engine
    # "runs machine instruments and CONSUMES EVIDENCE for human and agent ones". The
    # emitter always took execution_mode + evidence_ref; nothing ever passed them, so
    # agent instruments could never earn a receipt and the harness gate correctly
    # refused the machine-mode one as synthesized. These two flags are that missing
    # pass-through. Agent mode REQUIRES resolvable evidence — see action_verify_step.
    vs.add_argument("--execution-mode", choices=("machine", "human", "agent"),
                    default="machine",
                    help="how this instrument was executed. 'agent'/'human' REQUIRE "
                         "--evidence-ref naming a governed record of the real run.")
    vs.add_argument("--evidence-ref", default="",
                    help="8-hex uid of the governed evidence record; must resolve")
    # v1.93 (argus-a161): the harness step's own verification_command IS
    # tropo-check-harness-receipt.py, so the FIRST verify necessarily fails --
    # the command runs, finds no receipt, and the receipt is written afterwards.
    # The freeze gate already anticipates exactly two receipts and names the
    # fields that make the second legal. Nothing could set them. These are that
    # setter -- the circularity is structural, so the cure is declaring it.
    vs.add_argument("--supersedes-duplicate", action="store_true",
                    help="declare this receipt supersedes an earlier one for the "
                         "same instrument; REQUIRES --duplicate-reason")
    vs.add_argument("--duplicate-reason", default="",
                    help="why two receipts legitimately exist, in one sentence")
    # B4 (v1.62): --verification-data-stdin removed — self-attestation hatch closed.

    sf = sub.add_parser("step-fail")
    sf.add_argument("step_uid")
    sf.add_argument("--failure-phase", required=True, choices=["RP", "E", "RP/E"])
    sf.add_argument("--failure-class", required=True)
    sf.add_argument("--disposition", required=True,
                    choices=["retry", "skip_with_authorization", "complete_with_exception",
                             "compensate", "abort"])
    sf.add_argument("--error-detail", required=True)
    sf.add_argument("--retry-count", type=int, default=0)

    rv = sub.add_parser(
        "reverify-step",
        help="re-open a VERIFIED instrument step whose AC7 receipt names a "
             "SUPERSEDED candidate, so its receipt can be re-earned against the "
             "active one (refuses if the receipt already names the active candidate)")
    rv.add_argument("step_uid")
    rv.add_argument("--reason", required=True,
                    help="why this receipt must be re-earned, in one sentence")
    rv.add_argument("--actor", required=True,
                    help="who is re-opening (agent-generation or principal)")

    rd = sub.add_parser(
        "step-redeclare",
        help="return a STARTED step to DECLARED after its executor failed at "
             "invocation (refuses if the step carries a completion or receipt)")
    rd.add_argument("step_uid")
    rd.add_argument("--reason", required=True,
                    help="why this step is wedged, in one sentence")
    rd.add_argument("--failed-invocation", required=True,
                    help="what was invoked and how it failed -- the reference "
                         "that makes the wedge auditable")
    # Argus A160 + T52 recommendation, landed by T53 (2026-08-28): attribution
    # is the point of a wedge record, so this action deliberately does NOT
    # inherit the engine-wide generic 'user' default. The other actions keep it.
    rd.add_argument("--actor", required=True,
                    help="who is re-declaring (agent-generation or principal) -- "
                         "a wedge cost must be attributable to somebody")
    ro = sub.add_parser(
        "reopen-step",
        help="return the produce step (8654900a) to DECLARED after its sealed "
             "candidate was retired on the record (refuses while a candidate "
             "is still active; no green erased)")
    ro.add_argument("step_uid")
    ro.add_argument("--reason", required=True,
                    help="why the candidate was retired and the step reopens, in one sentence")
    ro.add_argument("--actor", required=True,
                    help="who is reopening (agent-generation or principal)")

    sr = sub.add_parser("skip-request")
    sr.add_argument("step_uid")
    sr.add_argument("--reason", required=True)

    az = sub.add_parser("authorize-skip")
    az.add_argument("step_uid")
    az.add_argument("--authorized-by", required=True)
    az.add_argument("--conditions", default="")

    sub.add_parser("apply-skip").add_argument("step_uid")

    # F1 §2 (f01534a55e2b): the claim-policy exclusion's one production door.
    # Beside apply-skip because they are siblings in vocabulary and opposites in
    # meaning: apply-skip records that a SELECTED instrument was excused by a
    # human, this records that no declared claim required the instrument at all.
    # It takes an INSTRUMENT NAME, not a step uid: the exclusion is an answer
    # about an instrument's claim, and release_verify owns the name -> node map.
    aps = sub.add_parser(
        "apply-policy-skip",
        help="record F1's claim-policy NOT APPLICABLE exclusion for one "
             "instrument, derived from this run's locked claims")
    aps.add_argument("instrument",
                     help="release instrument name (release-harness, "
                          "external-test or cold-walk); only these three can be "
                          "claim-excluded")

    # F1 §6 / step 13: candidate-only evidence becomes ONE attested run-bound receipt,
    # through the same one receipt writer. Beside apply-policy-skip because both are
    # rows the writer materializes about an instrument that did not run HERE.
    ace = sub.add_parser(
        "adopt-candidate-evidence",
        help="adopt one eligible candidate-only rehearsal attempt as this run's "
             "release-harness PASS, as an attestation preserving the original "
             "executor and times (F1 §6)")
    ace.add_argument("instrument", help="release instrument name; adoption is defined for release-harness")
    ace.add_argument("--attempts", default=None,
                     help="discovery manifest of retained attempts (default: the run's "
                          "candidate-attempts.json)")
    ace.add_argument("--attempt-id", default=None,
                     help="consider only this attempt; otherwise the strongest eligible one is selected")

    pa = sub.add_parser("pause")
    pa.add_argument("--reason", default="explicit-pause")
    pa.add_argument("--step", default=None,
                    help="retro-scoped signoff: step UID (must be completed with pending human: criterion)")

    rs = sub.add_parser("resume")
    rs.add_argument("--confirmation-granted-by", default=None)
    rs.add_argument("--satisfies-criteria", default=None,
                    help="F1 step 14b: the human criteria this ONE answer covers, as "
                         "<step_uid>#<index> (comma or space separated), resolved against "
                         "the run's preserved declarations; default: every human criterion "
                         "of the paused step. More than one requires a registered human "
                         "principal; a public-fire criterion never shares an answer.")

    tv = sub.add_parser("terminal-verify")
    tv.add_argument("--tested-sha", default=None,
                    help="the 40-hex tested-tree SHA every AC and mutation obligation "
                         "binds to. Required for a COMPLETE verdict: closure is welded "
                         "to terminal verification (0a0a6777 AC3) and a close with "
                         "nothing to bind to is a close on somebody's word.")

    # Gap-3 fix: amend exit_criteria on a declared step without re-bootstrapping
    asc = sub.add_parser("amend-step-criteria")
    asc.add_argument("step_uid")
    asc.add_argument("--criteria", nargs="+", required=True,
                     help="New exit_criteria list (space-separated; quote each criterion)")
    asc.add_argument("--verification-command", default=None,
                     help="Optional: set verification_command on the step")

    hs = sub.add_parser("human-signoff")
    hs.add_argument("--verdict", required=True,
                    choices=["accepted", "accepted_with_exceptions", "rejected"])
    hs.add_argument("--notes", default="")

    ts = sub.add_parser("trigger-step", help="fire a three-pipeline coupling trigger (doc-pipeline or test-pipeline)")
    ts.add_argument("step_uid")
    ts.add_argument("--triggered-spec-uid", required=True,
                    help="pre-generated 8-hex UID for the triggered doc/test spec file")
    ts.add_argument("--triggered-pipeline-uid", required=True,
                    help="8-hex UID of the pipeline definition to activate (doc-pipeline or test-pipeline)")
    ts.add_argument("--pipeline-class", required=True, choices=["doc-pipeline", "test-pipeline"],
                    help="class of the triggered pipeline")
    ts.add_argument("--triggered-spec-body-stdin", action="store_true",
                    help="read triggered-spec file body from stdin")
    ts.add_argument("--triggered-spec-body-file",
                    help="path to file containing triggered-spec body (alternative to --triggered-spec-body-stdin)")

    sub.add_parser("complete-workflow")
    # Durable-closure weld (dev-spec c392d833): standalone close+archive of a
    # shipped cycle's activation root, invoked from the build-release ship path.
    co = sub.add_parser("close-out",
                        help="close + archive the activation root for a shipped cycle (stamp final_commit)")
    co.add_argument("--final-commit", default=None,
                    help="ship SHA to stamp on the activation root (e.g. git rev-parse HEAD)")
    # AC8 release closure: distinct from close-out because a release closes
    # from its public receipt, and the published/closure events happen once.
    cr = sub.add_parser("close-release",
                        help="close a release run from its public receipt (recoverable saga)")
    cr.add_argument("--receipt-sha256", required=True,
                    help="sha-256 of the public release receipt this closure records")
    cr.add_argument("--transaction-id", required=True,
                    help="stable id for this closure attempt; a retry reuses it")

    sub.add_parser("resume-from-log")

    sub.add_parser("repair-projection",
                   help="§384: finish the terminal projection from an EXISTING canonical "
                        "close receipt. Appends no events; a run without a receipt is "
                        "left unchanged and reported partial.")

    ms = sub.add_parser("mark-superseded")
    ms.add_argument("--superseded-by", required=True)
    ms.add_argument("--supersession-reason", required=True,
                    choices=["self-bootstrap", "contract-modification", "restart-from-scratch", "other"])

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    action = args.action or "bootstrap"
    actor = args.actor

    try:
        if action == "bootstrap":
            result = action_bootstrap(args.activation_uid,
                                       getattr(args, "contract_input", None),
                                       args.dry_run)
            print(result if not args.json else json.dumps({"pipeline_run_uid": result}))
        elif action == "step-start":
            result = action_step_start(args.activation_uid, args.step_uid, actor, dry_run=args.dry_run,
                                       deliberate=getattr(args, "deliberate", False))
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "step-complete":
            links = [s.strip() for s in args.artifact_links.split(",") if s.strip()]
            result = action_step_complete(args.activation_uid, args.step_uid, links, actor,
                                            args.natural_verdict, dry_run=args.dry_run,
                                            execution_mode=args.execution_mode,
                                            evidence_ref=args.evidence_ref)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "verify-step":
            result = action_verify_step(
                args.activation_uid, args.step_uid, actor,
                dry_run=args.dry_run,
                execution_mode=getattr(args, "execution_mode", "machine"),
                evidence_ref=getattr(args, "evidence_ref", ""),
                supersedes_duplicate=getattr(args, "supersedes_duplicate", False),
                duplicate_reason=getattr(args, "duplicate_reason", ""))
            print(result if not args.json else json.dumps({"verdict": result}))
        elif action == "step-fail":
            result = action_step_fail(args.activation_uid, args.step_uid, actor,
                                       args.failure_phase, args.failure_class, args.disposition,
                                       args.error_detail, args.retry_count, dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "reverify-step":
            result = action_reverify_step(
                args.activation_uid, args.step_uid, args.actor, args.reason,
                dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "step-redeclare":
            result = action_step_redeclare(
                args.activation_uid, args.step_uid, actor, args.reason,
                args.failed_invocation, dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "reopen-step":
            result = action_reopen_step(
                args.activation_uid, args.step_uid, actor, args.reason, dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "skip-request":
            result = action_skip_request(args.activation_uid, args.step_uid, actor, args.reason,
                                          dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "authorize-skip":
            result = action_authorize_skip(args.activation_uid, args.step_uid,
                                            args.authorized_by, args.conditions, actor,
                                            dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "apply-skip":
            result = action_apply_skip(args.activation_uid, args.step_uid, actor, dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "apply-policy-skip":
            result = action_apply_policy_skip(args.activation_uid, args.instrument,
                                              actor, dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "adopt-candidate-evidence":
            result = action_adopt_candidate_evidence(
                args.activation_uid, args.instrument, actor,
                attempts_path=args.attempts, attempt_id=args.attempt_id, dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "pause":
            result = action_pause(args.activation_uid, args.reason, actor,
                                  getattr(args, "step", None), dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "resume":
            result = action_resume(
                args.activation_uid, args.confirmation_granted_by, actor,
                dry_run=args.dry_run,
                satisfies_criteria=(args.satisfies_criteria.split(",")
                                    if args.satisfies_criteria is not None else None))
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "terminal-verify":
            result = action_terminal_verify(args.activation_uid, actor,
                                            dry_run=args.dry_run,
                                            tested_sha=getattr(args, "tested_sha", None))
            print(result if not args.json else json.dumps({"verdict": result}))
        elif action == "amend-step-criteria":
            result = action_amend_step_criteria(
                args.activation_uid, args.step_uid, args.criteria, actor,
                verification_command=args.verification_command,
                dry_run=args.dry_run,
            )
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "human-signoff":
            # v1.66 S1: standalone human-signoff CLI retired — action_resume is the ONE
            # enforced signoff path (Argus A102 ed04d931 §3). Direct callers to resume.
            print(
                "ERROR: the human-signoff subcommand is retired. "
                "Use: python3 vault/tools/9e7003b1.py --activation-uid <uid> "
                "resume --confirmation-granted-by <principal> "
                "(the approval gate is enforced there with full independence checks). "
                "(v1.66 S1 consolidated fix; ed04d931. Invocation corrected "
                "2026-08-26 by argus-a159, Mike-approved: the previous text "
                "named a flag this tool does not accept and omitted a required "
                "one, so the redirect an operator was handed at a dead end did "
                "not itself run. Verified against the tool's own --help and by "
                "running it. The retired flag is deliberately NOT spelled here: "
                "this message is checked by a test that reads every flag it "
                "names against this tool's --help, and prose about a dead flag "
                "is indistinguishable from an instruction to use one -- the same "
                "reasoning the release facade's cmd_fire gave for not naming its "
                "own retired refusal code.)",
                file=sys.stderr,
            )
            sys.exit(2)
        elif action == "trigger-step":
            if args.triggered_spec_body_stdin:
                triggered_spec_body = sys.stdin.read()
            elif args.triggered_spec_body_file:
                triggered_spec_body = Path(args.triggered_spec_body_file).read_text()
            else:
                print("ERROR: trigger-step requires --triggered-spec-body-stdin or --triggered-spec-body-file",
                      file=sys.stderr)
                return EXIT_ARGS
            result = action_trigger_step(
                args.activation_uid, args.step_uid,
                args.triggered_spec_uid, triggered_spec_body,
                args.triggered_pipeline_uid, args.pipeline_class, actor,
                dry_run=args.dry_run,
            )
            print(json.dumps(result) if not args.json else json.dumps(result))
        elif action == "repair-projection":
            result = repair_run_projection_from_receipt(args.activation_uid, actor,
                                                        dry_run=args.dry_run)
            print(json.dumps(result) if args.json else result)
        elif action == "complete-workflow":
            result = action_complete_workflow(args.activation_uid, actor, dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        elif action == "close-out":
            result = action_close_out(args.activation_uid, actor,
                                       final_commit=args.final_commit, dry_run=args.dry_run)
            print(json.dumps(result))
        elif action == "close-release":
            result = action_close_release(args.activation_uid, actor,
                                          receipt_sha256=args.receipt_sha256,
                                          transaction_id=args.transaction_id,
                                          dry_run=args.dry_run)
            print(json.dumps(result))
        elif action == "resume-from-log":
            # Read-only action (no mutating call sites) — --dry-run is accepted but has no
            # effect since this action never writes; not a silent no-op class violation.
            result = action_resume_from_log(args.activation_uid)
            print(json.dumps(result, indent=2))
        elif action == "mark-superseded":
            result = action_mark_superseded(args.activation_uid, args.superseded_by,
                                              args.supersession_reason, actor, dry_run=args.dry_run)
            print(result if not args.json else json.dumps({"result": result}))
        else:
            print(f"ERROR: unknown action {action!r}", file=sys.stderr)
            return EXIT_ARGS
        return EXIT_SUCCESS
    except ValidationError as e:
        print(f"VALIDATION ERROR: {e}", file=sys.stderr)
        return EXIT_VALIDATION
    except ContractError as e:
        print(f"CONTRACT ERROR: {e}", file=sys.stderr)
        return EXIT_CONTRACT
    except SkipAuthError as e:
        print(f"SKIP-AUTHORIZATION ERROR: {e}", file=sys.stderr)
        return EXIT_SKIP_AUTH
    except OSError as e:
        print(f"RUNTIME ERROR: {e}", file=sys.stderr)
        return EXIT_RUNTIME
    except Exception as e:
        print(f"UNEXPECTED ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return EXIT_RUNTIME


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
