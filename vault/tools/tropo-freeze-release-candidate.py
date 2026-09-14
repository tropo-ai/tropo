#!/usr/bin/env python3
"""---
uid: 2d7b6ef4
type: tool
name: tropo-freeze-release-candidate
title: tropo-freeze-release-candidate.py — decide the freeze on the bytes and the receipts
status: active
owner: talos
extraction_scope: ship
schema_version: 2
created: '2026-08-16'
created_by: talos-t44
built_under: '2fae6312'
---

tropo-freeze-release-candidate.py — the verdict producer for step 7de2c49f.

Dev-spec 2fae6312 (locked), step 4's executor. The WorkflowNode
`release-freeze-verified-package` declares `verification_class: true`, and a
vc:true step with no runnable verdict source is a self-attestation hole — the
step reports whatever the operator says it reports. This is the command that
makes its verdict a measurement.

    python3 vault/tools/tropo-freeze-release-candidate.py \\
        --run-dir <release run> --candidate <path to the zip>

WHAT IT DECIDES, in the order the node declares:

  1. the candidate on disk re-hashes to the candidate_sha256 recorded at build;
  2. the release's SELECTED instruments each have one passing receipt for
     (run_uid, candidate_sha256, instrument) and each EXCLUDED one its
     claim-policy disclosure row (F1: the bound claim policy decides the set;
     a run whose plan declares no claims keeps the fixed four);
  3. no candidate_invalidated is live for that candidate; and
  4. no active package_frozen exists yet for the run (or the one that exists
     binds these same bytes under this run's own policy: the retry pass).

All four, or it refuses. A selected instrument with no receipt is a fail, not
a rounding error — the whole point of the node is that the freeze follows its
evidence rather than preceding it. On a pass the emitted `package_frozen`
carries the lock's evaluated policy, the binding's sha and the grouped
NOT APPLICABLE / EXCUSED disclosure (F1 step 6).

Exit 0 with the verification payload on stdout when the freeze is earned,
1 with the failing criterion named when it is not. The payload is the shape
`9e7003b1.py verify-step 7de2c49f --verification-data-stdin` consumes, so the
verdict this command computes is the verdict the pipeline records.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import fast_yaml  # noqa: E402
from lib import governed_path  # noqa: E402
from lib import release_applicability  # noqa: E402
from lib import release_capsule_contract  # noqa: E402
from lib import release_package  # noqa: E402
from lib import release_verify  # noqa: E402

#: The four instruments the Verify stage declares, by step UID. v1.91 S2
#: (3fb41c99), Argus A155's ruling part 5: derived from
#: release_verify.NODE_INSTRUMENTS, not hand-duplicated -- this dict and
#: release_verify.INSTRUMENT_NODES were a sibling-drift pair with DIFFERENT
#: NAMES for the same four instruments (e.g. "full-release-validation" here,
#: "full-validator" there), so the receipt writer's instrument names never
#: matched what this reader looked for.
INSTRUMENTS: Dict[str, str] = dict(release_verify.NODE_INSTRUMENTS)

FREEZE_STEP = "7de2c49f"

#: The release-pipeline leaf this tool executes (v1.92 Stream 1, AC2).
#: 7de2c49f already declares this exact command in its `verification_command`,
#: and its §Gaps records the wiring closed on 2026-08-16. The binding makes the
#: same fact readable from the runtime side, so a runner asking "what performs
#: the freeze" gets an answer without parsing a vault entry.
PIPELINE_BINDINGS = (
    {
        "step_uid": FREEZE_STEP,
        "kind": "tool",
        # Amended 2026-08-27 with profile 6bf18510, Mike-authorized ("1. approved").
        # THREE shapes have stood here. `:decide` named the PURE half, which
        # computes and writes nothing — the v1.90.0 failure this tool's own
        # comment describes. The bare command string that replaced it could not
        # execute at all: no interpreter, not on PATH, and a static string
        # cannot carry --run-dir/--candidate, which do not exist until a release
        # is running. It failed with exit 127 one step before the fire.
        #
        # The placeholder language ({run_folder}/{candidate_path}) is NOT the
        # cure: nothing substitutes it. 9e7003b1.py:2349 records that family
        # reaching subprocess as a literal and breaking release run bd86ef44.
        #
        # So the declaration names the half that RECORDS, and the runner's
        # adapter supplies the runtime arguments. Neither compensates for the
        # other: a declaration cannot know a run folder, and an adapter must not
        # be where we hide a wrong callable.
        "entry": "tropo-freeze-release-candidate.py:main",
        "description": "freeze the candidate on evidence bound to its exact bytes",
    },
)

EXIT_FROZEN = 0
EXIT_REFUSED = 1
EXIT_MISUSE = 4


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_journal(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _run_entry_frontmatter(path: Path) -> Dict[str, Any]:
    """The YAML frontmatter of a vault entry, or {} when there is none to read."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    try:
        loaded = fast_yaml.safe_load(text[3:end])
    except Exception:  # noqa: BLE001 -- unreadable frontmatter is "no entry", below
        return {}
    return loaded if isinstance(loaded, dict) else {}


class BoundRead(NamedTuple):
    """What the door learned about the run's bound claim policy.

    `selection` and `refusal` are exactly `release_applicability.bound_selection`'s
    pair; `activation_uid` and `run_frontmatter` are the identity the door
    resolved to ask it, kept so the freeze can name the operator's next command
    and the drift recovery from the same facts (F1 step 6) rather than resolving
    them a second time.
    """

    selection: Any
    refusal: Optional[str]
    activation_uid: str
    run_frontmatter: Dict[str, Any]


def _bound_selection(run_dir: Path, rows: List[Dict[str, Any]], run_uid: str) -> BoundRead:
    """The run's bound claim selection for the gate, through the one shared helper
    (F1 step 5b, `release_applicability.bound_selection`). `selection` set with no
    refusal, neither for a pre-F1 run, or a refusal.

    Identity is resolved HERE and never read from the binding row (Argus A179
    r4.1 correction 2): the activation comes from the engine's own projection
    (`run.state.json`, which the engine writes and this tool never does) and the
    run entry from the studio the run folder sits in. A run folder outside a
    studio layout (a scratch journal in a temp dir) or a run with no entry has
    no binding to read and gets the pre-F1 reader, exactly as before 5b.
    """
    run_folder = run_dir.resolve()
    if run_folder.parent.name != "pipeline-runs" or run_folder.parents[1].name != "vault":
        return BoundRead(None, None, "", {})
    studio_root = run_folder.parents[2]
    try:
        run_path = governed_path.resolve_governed_path(run_uid, studio_root, home="vault/files")
    except (governed_path.UnsafeGovernedPath, governed_path.AmbiguousGovernedPath) as exc:
        return BoundRead(None, f"the release run cannot be resolved: {exc}", "", {})
    fm = _run_entry_frontmatter(run_path) if run_path is not None else {}
    if not fm:
        return BoundRead(None, None, "", {})
    activation_uid = ""
    state_path = run_folder / "run.state.json"
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8")) or {}
        except ValueError:
            state = {}
        activation_uid = str(state.get("activation_uid") or "")
    if not activation_uid and release_applicability.carries_policy_fields(fm):
        return BoundRead(None, (
            "this run carries a claim-policy binding but its run.state.json names no "
            "activation, so the binding cannot be checked against the run's own identity; "
            "any engine action on the run rewrites the projection"), "", fm)
    # The release/dev decision is made against the ACTIVATION entry's own
    # pipeline, never the run entry's mutable field (5a correction 1).
    try:
        activation_path = governed_path.resolve_governed_path(
            activation_uid, studio_root, home="vault/files") if activation_uid else None
    except (governed_path.UnsafeGovernedPath, governed_path.AmbiguousGovernedPath) as exc:
        return BoundRead(None, f"the release activation cannot be resolved: {exc}", activation_uid, fm)
    activation_fm = _run_entry_frontmatter(activation_path) if activation_path is not None else {}
    selection, refusal = release_applicability.bound_selection(
        rows, fm, activation_uid=activation_uid, run_uid=run_uid,
        release_root_uid=release_package.RELEASE_PIPELINE_UID,
        # F1 step 6: a DRIFTED binding refuses with the same recovery sentence the
        # engine prints, not the generic "cannot authorize progress" alone.
        recovery=release_applicability.drift_recovery(fm),
        declared_pipeline_uid=release_applicability.declared_pipeline_uid(
            activation_fm, rows) or None)
    return BoundRead(selection, refusal, activation_uid, fm)


def _bound_binding_sha(rows: List[Dict[str, Any]]) -> str:
    """The `binding_sha256` of the run's one `policy_context_bound` row.

    Read only after `bound_selection` returned VERIFIED, which guarantees exactly
    one such row whose recorded hash matches its contents; this does not decide
    anything, it names the binding the freeze is about to carry.
    """
    return release_applicability.bound_binding_sha(rows)


def _bound_policy_mapping(run_frontmatter: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The LOCK's evaluated policy, exactly as the run's snapshot carries it
    (F1 step 6, Argus's C1); one home since step 7, shared with the fire door."""
    return release_applicability.bound_policy_mapping(run_frontmatter)


def _supersede_command(run_dir: Path, frozen_sha: str) -> str:
    """§1's invalidation/re-freeze path, spelled as the command that takes it."""
    return release_applicability.supersede_command(run_dir, frozen_sha)


def _policy_skip_command(activation_uid: str, instrument: str) -> str:
    """The engine's writer for a claim-policy exclusion, the one §2 names.

    The recording actor is an input only the operator can supply, so it is
    named as a placeholder rather than left to the engine's default (Argus,
    step 6 decisions: "carry the actual recording actor or name that missing
    input explicitly rather than attest as `user` by default").
    """
    return ("python3 vault/tools/9e7003b1.py --activation-uid %s --actor <who records this "
            "exclusion> apply-policy-skip %s" % (activation_uid or "<activation-uid>", instrument))


def decide(run_dir: Path, candidate: Path) -> Tuple[Dict[str, Any], Optional[str]]:
    """Return (payload, refusal). `refusal` is None when the freeze is earned."""
    rows = read_journal(run_dir / "run.jsonl")

    # v1.91 S2 AC3 (3fb41c99): "is this run frozen" and "which candidate is
    # live" are answered by lib/release_package's shared resolvers, not by a
    # second loop here. This loop is now identity + reporting-only bookkeeping
    # (who is this run, which shas were EVER invalidated, was a candidate ever
    # built at all) -- none of which the shared resolvers exist to answer.
    # The prior version tracked `already_frozen` itself, and its own comment
    # admitted the defect: two readers of one journal disagreeing --
    # release_package.active_frozen_payload() returned NONE for a run this
    # loop called "already frozen". Found live on v1.90.0 with all four
    # instrument receipts bound and nothing left to do but freeze.
    # metis-g110, 2026-08-22 (found it); argus-a154, 2026-08-23 (ruled the
    # fix is delegation, not a second patch).
    identity: Dict[str, str] = {}
    invalidated = set()
    any_candidate_built = False
    last_built_sha: Optional[str] = None
    for row in rows:
        data = row.get("data") or {}
        for key in ("saga_id", "pipeline_run_uid"):
            if data.get(key) and key not in identity:
                identity[key] = str(data[key])
        event = row.get("event")
        if event == "tropo.release.candidate_built":
            any_candidate_built = True
            last_built_sha = data.get("candidate_sha256")
        elif event == "tropo.release.candidate_invalidated":
            invalidated.add(data.get("candidate_sha256"))

    run_uid = identity.get("pipeline_run_uid", "")
    payload: Dict[str, Any] = {
        "verdict": "fail",
        "verifier_role_resolved": "talos",
        "run_uid": run_uid,
        "candidate_sha256": "",
        "rehashed_sha256": "",
        "instrument_receipts": {},
        "live_invalidations": sorted(x for x in invalidated if x),
        "frozen_event_uid": None,
        "rationale": "",
    }

    if not run_uid:
        return payload, "the run journal names no pipeline_run_uid"
    if not candidate.is_file():
        return payload, "no candidate at %s" % candidate

    try:
        active_candidate = release_package.active_candidate(rows, run_uid)
    except release_package.PackageRefusal as exc:
        return payload, str(exc)

    if active_candidate is None:
        if any_candidate_built:
            return payload, (
                "candidate %s carries a live invalidation; it must be rebuilt and "
                "re-verified" % str(last_built_sha)[:16]
            )
        return payload, "no candidate_built event; there is no recorded hash to compare against"

    recorded_sha = active_candidate.get("candidate_sha256")
    payload["candidate_sha256"] = recorded_sha or ""

    # 1 — the bytes are the same bytes.
    rehashed = sha256_file(candidate)
    payload["rehashed_sha256"] = rehashed
    if rehashed != recorded_sha:
        return payload, (
            "the candidate on disk hashes to %s but build recorded %s; every "
            "instrument receipt describes the recorded bytes, not these"
            % (rehashed[:16], str(recorded_sha)[:16])
        )

    # 2 — exactly four passing receipts, bound to these bytes. v1.91 S2
    # (3fb41c99), Argus A155's ruling parts 1/2/5: resolved through
    # release_verify.assert_ready_to_freeze -- the SAME shared resolver the
    # writer (9e7003b1.py's emit_release_verification_receipt) and the
    # publisher (assert_ready_to_publish) use, reading release_kind
    # `release-verification-receipt` rows (NOT the generic dev-pipeline
    # `verification_receipt` name those collided with -- 389 unrelated rows
    # in production under that name, per A155's measurement), keyed by
    # INSTRUMENT NAME (not step uid) and bound on candidate_sha256 (not
    # package_sha256, which no longer exists on the receipt at all: a
    # candidate has no package identity before it is frozen).
    # Bind to THESE bytes before resolving. resolve_receipt_set REFUSES on any
    # receipt whose digest differs rather than ignoring it — correct when a run
    # has one candidate, fatal once a candidate is invalidated and rebuilt: the
    # retired candidate's receipts stay in the append-only journal forever, so
    # the freeze could never pass again. Found live on run 7ee91e0b (argus-a155,
    # 2026-08-24) after Mike ordered a rebuild to fix F1 (33d5bca1): the freeze
    # refused with "the full-validator receipt tested 149e2e98d06e but the bytes
    # about to ship are 3cfb4fe4d537" — naming a candidate this same function had
    # already listed under live_invalidations a few lines earlier.
    #
    # Filtering here does not weaken the check: the resolver still requires all
    # four instruments present and passing FOR THIS DIGEST, so a missing one
    # still refuses. What it stops doing is refusing on evidence about bytes that
    # were deliberately retired and will never ship.
    raw_receipts = [
        row.get("data") or {} for row in rows
        if row.get("event") == release_verify.RECEIPT_KIND
        and (row.get("data") or {}).get("release_run_uid") == run_uid
        and (row.get("data") or {}).get("candidate_sha256") == recorded_sha
    ]
    # F1 step 5b: the gate is asked for THIS release's bound selection — the
    # instruments its claims selected and a disclosure row for each one its
    # policy excluded — through the same helper the fire door uses. A run with no
    # verified binding gets the pre-F1 reader (the fixed four), as before.
    bound = _bound_selection(run_dir, rows, run_uid)
    selection = bound.selection
    if bound.refusal:
        payload["instrument_receipts"] = {}
        return payload, bound.refusal
    bound_mapping: Optional[Dict[str, Any]] = None
    if selection is not None:
        bound_mapping = _bound_policy_mapping(bound.run_frontmatter)
        if bound_mapping is None:
            return payload, ("this run's binding reads VERIFIED but its snapshot carries no "
                             "complete policy mapping; nothing can be bound to the freeze")
        # Argus's C1, the between-lock-and-freeze control, asked BEFORE the
        # receipt gate: the policy that applies NOW must still be the one the
        # lock evaluated. `assert_policy_unchanged` compares the lock's mapping
        # against a live re-evaluation of the same binding, whose only axis that
        # can move without DRIFTED firing first is the instrument contract map —
        # §3's "a material scenario strengthening resets qualification for that
        # version". A strengthening between lock and freeze cannot acquire the
        # new version label while keeping the old excluded set and the old
        # evidence; it takes the legitimate path back through the lock. (The
        # gate's own per-row check, that an exclusion row was derived under the
        # live contract, still stands behind this for a row derived under some
        # other lock.) A historical (no-claims) binding excludes nothing and
        # keeps the pre-F1 reader, so nothing here applies to it.
        if not selection.historical:
            try:
                release_verify.assert_policy_unchanged(bound_mapping, selection)
            except release_verify.VerifyRefusal as exc:
                payload["instrument_receipts"] = {}
                return payload, (
                    "%s The lock's mapping is the basis of every exclusion this run "
                    "recorded; a release cannot acquire a newer contract version while "
                    "keeping the old excluded set and the old evidence. %s"
                    % (exc, release_applicability.drift_recovery(bound.run_frontmatter)))
    gate_kwargs = release_applicability.selection_gate_kwargs(selection)
    # F1 step 6: an excluded instrument with no row yet is the gate's refusal
    # (§2: "an exclusion nobody recorded discloses nothing to the reader"), and
    # this door names the writer that records it. The walk cannot normally get
    # here with one pending — the engine halts at POLICY_PENDING with the same
    # command — so this is the by-hand path's sentence, the meaning being the
    # library's and the next command the caller's.
    present = {str(r.get("instrument") or "") for r in raw_receipts}
    undisclosed = [name for name in gate_kwargs.get("excluded", ()) if name not in present]
    try:
        by_instrument = release_verify.assert_ready_to_freeze(
            raw_receipts, run_uid, recorded_sha, **gate_kwargs)
    except release_verify.VerifyRefusal as exc:
        payload["instrument_receipts"] = {}
        refusal = str(exc)
        if undisclosed:
            refusal += " Next: " + "; ".join(
                _policy_skip_command(bound.activation_uid, name) for name in undisclosed)
        return payload, refusal

    receipts: Dict[str, Dict[str, Any]] = {
        release_verify.INSTRUMENT_NODES[name]: {
            "instrument": name,
            "verdict": receipt.verdict,
            "bound_sha256": receipt.candidate_sha256,
            **({"authorized_by": receipt.authorized_by}
               if receipt.verdict == "skipped" else {}),
        }
        for name, receipt in by_instrument.items()
    }
    payload["instrument_receipts"] = receipts
    # An excused instrument counts toward the four and is DISCLOSED, never
    # folded into a green sentence: on the payload, on stderr in main(), and on
    # the package_frozen event itself. Mike-ruled 2026-09-09 ("I should be
    # warned"); before this the freeze refused an authorized skip outright.
    payload["excused_instruments"] = release_verify.excusal_lines(by_instrument)
    excused = release_verify.excused(by_instrument)
    excusal_note = ""
    if excused:
        excusal_note = (
            "; %d instrument(s) EXCUSED by authorization, NOT verified: %s"
            % (len(excused),
               ", ".join("%s (by %s)" % (r.instrument, r.authorized_by) for r in excused))
        )
    # F1 step 6, §2: "Print one grouped NOT APPLICABLE / NOT RUN disclosure at
    # freeze, carrying the same data through fire and final reporting." The
    # grouped lines come from the one home (`disclosure_lines`: the policy group
    # first, the excusals after); `policy_exclusion_disclosure` is the policy
    # group's lines alone, and `policy_excluded_instruments` is the NAMES — the
    # same list, under the same key, that the bound `policy` block carries.
    # One spelling, one type (sa.skeptic record 152, objection 7: the same key
    # held prose at the top level and names inside `policy`, and a reader
    # reaching for the obvious one matched nothing).
    payload["disclosure"] = release_verify.disclosure_lines(by_instrument)
    payload["policy_excluded_instruments"] = sorted(
        name for name, r in by_instrument.items() if r.is_policy_excluded)
    payload["policy_exclusion_disclosure"] = release_verify.disclosure_lines(
        {name: r for name, r in by_instrument.items() if r.is_policy_excluded})
    # F1 step 6, §1: "bind its evaluated form and version to the existing
    # package_frozen payload". The block is the lock's own form
    # (`policy_binding`, the eleven keys `assert_policy_unchanged` reads), rebuilt
    # from the VERIFIED binding — no second evaluation, no new shape. A run with
    # no verified binding writes none of this and its event is byte-identical to
    # before step 6.
    binding_sha = ""
    if selection is not None:
        payload["policy"] = dict(bound_mapping or {})
        binding_sha = _bound_binding_sha(rows)
        payload["policy_binding_sha256"] = binding_sha
        if not selection.historical and not binding_sha:
            # sa.skeptic record 152 (13) / mutation X2: never write an empty
            # binding onto an immutable freeze — the retry's "" != "" would then
            # pass. The one check refuses the same shape on the retry and at the
            # fire; this refuses it before anything is written.
            return payload, (
                "this run is claimed, but its journal names no single policy_context_bound "
                "binding to freeze under; a claimed run freezes only under its binding. "
                "Repair the journal's binding row before freezing.")

    # 3 — no live invalidation. Already guaranteed: active_candidate() above
    # returns None (handled earlier) for exactly this case, so reaching here
    # means the resolver already confirmed recorded_sha is not invalidated.

    # 4 — the freeze is singular. Decided by the ONE reconciler
    # (`release_package.reconcile_existing_freeze`, F1 step 6): True is a fresh
    # freeze, False is this command's own act seen again, a refusal is the
    # dangerous case — one run, two package identities.
    #
    # Why the retry pass exists (talos-t63, 2026-09-06; driver-ruled post-lock
    # inclusion on v1.95): this command is BOTH the step's act (--emit) and its
    # declared verification_command, and the runner re-runs the verification
    # after the act, so "already frozen" as a flat refusal meant the step could
    # never pass its own check once it had done its job, and v1.90, v1.93 and
    # v1.94 each amended the criteria to a hand-written script to get past it.
    # Criterion 4 reads "exactly one active package_frozen exists for this run
    # AFTER the step": a freeze that binds THESE bytes is that criterion
    # satisfied.
    active_frozen: Optional[Dict[str, Any]] = None
    try:
        active_frozen = release_package.active_frozen_payload(rows, run_uid)
        fresh = release_package.reconcile_existing_freeze(active_frozen, rehashed, run_uid)
    except release_package.PackageRefusal as exc:
        frozen_sha = str((active_frozen or {}).get("package_sha256") or "") \
            if isinstance(active_frozen, dict) else ""
        return payload, (
            "%s A second freeze is a supersession and needs package_superseded "
            "(%s), not another freeze."
            % (exc, _supersede_command(run_dir, frozen_sha or "<frozen-sha>")))
    if not fresh:
        frozen_sha = str(active_frozen.get("package_sha256") or "").strip()
        # F1 step 6, §1: "A changed claim or policy after freeze cannot silently
        # reuse the old evidence: follow the existing invalidation/re-freeze
        # path." On the retry pass the freeze already on the record must carry
        # THIS run's bound policy, unchanged on every axis
        # (`assert_policy_unchanged`, S2's check whose caller this is), and name
        # the same binding. Anything else is not a retry of this act.
        # Argus's C2: a CLAIMED run keeps its obligations on retry; a HISTORICAL
        # (no-claims) run keeps the pre-F1 retry rule, so an old historical freeze
        # with no block does not become invalid because this reader now knows
        # bindings. A new historical freeze records its block truthfully, and that
        # authorizes nothing on this path.
        # F1 step 7: the same three checks the fire door asks before the one
        # outward act, from the one home (`frozen_policy_refusal`).
        refusal = release_applicability.frozen_policy_refusal(
            active_frozen, bound_mapping=bound_mapping, binding_sha=binding_sha,
            selection=selection, supersede=_supersede_command(run_dir, frozen_sha))
        if refusal:
            return payload, refusal
        payload["verdict"] = "pass"
        payload["frozen_event_uid"] = "existing"
        payload["rationale"] = (
            "candidate re-hashes to the recorded bytes; %s; and the run's one active "
            "package_frozen binds these same bytes (criterion 4 holds as the post-state)"
            % release_verify.verdict_summary(by_instrument)
        ) + excusal_note
        return payload, None

    payload["verdict"] = "pass"
    payload["rationale"] = (
        "candidate re-hashes to the recorded bytes; %s"
        % release_verify.verdict_summary(by_instrument)
    ) + excusal_note
    return payload, None


#: The identity fields a frozen event repeats from the candidate it freezes.
_IDENTITY_KEYS = ("release_activation_uid", "release_pipeline_run_uid",
                  "activation_root_uid", "release_plan_uid", "fan_in_digest",
                  "package_path", "version")


def _frozen_event_body(rows: List[Dict[str, Any]], payload: Dict[str, Any]) -> Dict[str, Any]:
    """The `package_frozen` body, through the ONE builder (F1 step 6).

    `release_package.package_frozen_payload` existed with no production caller
    while this tool assembled a second shape inline; `test_every_gate_has_a_caller`
    named S6 as where the builder becomes live, because §1 binds the evaluated
    policy INTO this payload and a bound fact must not have two writers' shapes.
    Identity comes from the ACTIVE candidate's own row and nowhere else (the
    build wrote it with `ReleaseIdentity.binding()`; Argus's C5: "from the actual
    current release/candidate identity, not first-seen unrelated rows"). A field
    that row does not carry is omitted rather than written empty or borrowed
    from an earlier row about other bytes.
    """
    run_uid = str(payload.get("run_uid") or "")
    try:
        active = release_package.active_candidate(rows, run_uid) or {}
    except release_package.PackageRefusal:
        active = {}
    found: Dict[str, Any] = {key: active[key] for key in _IDENTITY_KEYS if active.get(key)}
    identity = release_package.ReleaseIdentity(
        activation_uid=str(found.get("release_activation_uid") or ""),
        run_uid=str(found.get("release_pipeline_run_uid") or ""),
        root_uid=str(found.get("activation_root_uid") or ""),
        plan_uid=str(found.get("release_plan_uid") or ""),
        fan_in_digest=str(found.get("fan_in_digest") or ""))
    body = release_package.package_frozen_payload(
        identity, Path(str(found.get("package_path") or "")),
        str(payload["rehashed_sha256"]), version=str(found.get("version") or ""))
    if not found.get("package_path"):
        body.pop("package_path", None)
    body = {key: value for key, value in body.items() if value not in ("", None)}
    body["frozen_by_step"] = FREEZE_STEP
    body["note"] = ("emitted by the freeze step itself on a pass verdict, with the "
                    "receipt of every SELECTED instrument bound to these bytes")
    if payload.get("excused_instruments"):
        # The frozen event carries the excusal too, so a reader of the
        # freeze alone cannot mistake it for four verified instruments.
        body["excused_instruments"] = list(payload["excused_instruments"])
        body["note"] += ("; one or more instruments EXCUSED by authorization, "
                         "not verified — see excused_instruments")
    if payload.get("policy_excluded_instruments"):
        body["policy_excluded_instruments"] = list(payload["policy_excluded_instruments"])
        body["policy_exclusion_disclosure"] = list(payload.get("policy_exclusion_disclosure") or [])
        body["note"] += ("; one or more instruments NOT APPLICABLE under the bound claim "
                         "policy and DID NOT RUN — see policy_excluded_instruments (the names) "
                         "and policy_exclusion_disclosure (the grouped lines)")
    if isinstance(payload.get("policy"), dict):
        # §1: the evaluated policy, in the lock's own form, bound to the freeze.
        body["policy"] = dict(payload["policy"])
        body["policy_binding_sha256"] = str(payload.get("policy_binding_sha256") or "")
    return body


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Decide whether a release candidate has earned its freeze."
    )
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--emit", action="store_true",
                        help="on a PASS verdict, append the tropo.release.package_frozen "
                             "this node declares it emits. Ignored on any other verdict.")
    args = parser.parse_args(argv)

    run_dir = Path(args.run_dir)
    if not run_dir.is_dir():
        print("[MISUSE] no such run directory: %s" % run_dir, file=sys.stderr)
        return EXIT_MISUSE

    payload, refusal = decide(run_dir, Path(args.candidate))
    if refusal:
        payload["rationale"] = refusal

    # THE MISSING WRITE HALF. This node's own Event Vocabulary declares
    # "tropo.release.package_frozen | this step, on all four criteria | exactly one
    # active per run" -- and nothing implemented it. The studio's only emitter was
    # tropo-build-release.py's stage6, which cannot run while a prior freeze is
    # active. So a run that legitimately superseded a freeze can satisfy every
    # criterion here, verify pass, and still leave the publisher with no digest to
    # bind to: v1.90.0 reached `fire` and was refused with "no package_frozen event".
    # Third instance of one shape in a single release -- package_superseded and
    # candidate_invalidated were the others. The reader, the refusal message and the
    # spec all existed; the writer did not.
    # Emits ONLY on a pass. A refusal can never write a freeze.
    # metis-g110, 2026-08-22.
    if args.emit and refusal is None and payload.get("frozen_event_uid") == "existing":
        print("[NOTE] --emit: the run's active package_frozen already binds these bytes; "
              "nothing written (a second identical freeze would be a duplicate)", file=sys.stderr)
    elif args.emit and refusal is None:
        import uuid as _uuid
        from datetime import datetime as _dt, timezone as _tz
        journal = run_dir / "run.jsonl"
        identity = _frozen_event_body(read_journal(journal), payload)
        with journal.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "event": "tropo.release.package_frozen",
                "ts": _dt.now(_tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "actor": "/tools/freeze-release-candidate",
                "actor_label_resolved": None,
                "step": FREEZE_STEP, "stage": None, "data": identity,
                "schema_version": 2,
                "trace_id": identity.get("release_pipeline_run_uid", ""),
                "span_id": _uuid.uuid4().hex[:16], "parent_span_id": None,
            }, ensure_ascii=False) + "\n")
        payload["frozen_event_uid"] = "emitted"
    elif args.emit and refusal is not None:
        print("[REFUSED] --emit ignored: the verdict is not pass", file=sys.stderr)

    # The grouped disclosure, at freeze (§2): the policy group's own lines say
    # NOT APPLICABLE and DID NOT RUN, then the excusals with their prefix.
    for line in payload.get("policy_exclusion_disclosure") or []:
        print(line, file=sys.stderr)
    for line in payload.get("excused_instruments") or []:
        print("[EXCUSED] " + line, file=sys.stderr)
    print(json.dumps(payload, indent=2, sort_keys=True))
    if refusal and not args.quiet:
        print("REFUSED (%s): %s" % (FREEZE_STEP, refusal), file=sys.stderr)
    return EXIT_FROZEN if refusal is None else EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
