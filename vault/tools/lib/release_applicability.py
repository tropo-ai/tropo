"""F1 build-plan step 5 — the release policy binding, bound once and read everywhere.

Design: `agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md` r4.1,
authorized by Argus A179 (`agents/argus/.tropo-capsule/workspace/a179/
coordination/step5-r41-review.md`, 2026-09-12, "PROCEED 5a").

WHY THIS EXISTS. A release run's claim policy was re-derived by every reader
from state that moves after the lock — the plan's lifecycle status, the live
qualification ledger — so a release that advanced correctly could later read
"unverifiable" and nobody could say why a dependent had been allowed to start.
The cure is Argus's ruling §3 taken literally: bind the evaluated policy. At
bootstrap the engine journals ONE engine-written event carrying the lock's own
digest-verified answer; afterwards every reader asks `bound_policy`, which is a
pure function of the journal plus the run frontmatter.

WHAT THIS IS NOT (Argus, r4.1 review): "The new journal event records the lock's
decision; it is not a new policy authority or governed policy record, and a
self-consistent hash alone is not authentication." So `bound_policy` checks the
event against identities it did not supply — the activation and run the engine
resolved, the pipeline root, and the frontmatter binding
`release_capsule_contract.check_run_policy_binding` recomputes — and counts every
binding event before trusting any one of them.

Pure: no disk, no clock, no ledger. The engine supplies the plan entry at bind
time and the journal and frontmatter at read time.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Optional

POLICY_CONTEXT_BOUND_EVENT = "policy_context_bound"
POLICY_CONTEXT_UNBOUND_EVENT = "policy_context_unbound"

#: The release-plan lifecycle states a lock record may be in when it is BOUND
#: (design r4.1 Q11; Argus: "local to bind validation and drawn from actual
#: release-plan lifecycle states"). A plan leaves `locked` for active, build and
#: done as ordinary progress, so requiring `locked` would unbind every real run.
#: Deliberately NOT `release_capsule_contract.LOCKED_STATUSES`: that predicate
#: has six unrelated callers and must not widen.
POST_LOCK_STATUSES = frozenset({"locked", "active", "build", "done"})

CONTEXT_ABSENT = "ABSENT"
CONTEXT_UNVERIFIABLE = "UNVERIFIABLE"
CONTEXT_DRIFTED = "DRIFTED"
CONTEXT_VERIFIED = "VERIFIED"


@dataclass(frozen=True)
class PolicyContext:
    """What a run's journal says about its bound claim policy.

    ABSENT      — not a release run, or a release run that never carried F1
                  policy fields: ordinary behaviour, nothing to say.
    UNVERIFIABLE— carries F1 fields but never bound: ordinary behaviour AND a
                  named reason everywhere it is shown (nothing advanced under
                  policy, so there is nothing to refuse).
    DRIFTED     — bound, and the binding no longer matches: forward actions
                  refuse (design r4.1 §2, Q7).
    VERIFIED    — the binding matches every independent check.
    """

    status: str
    reason: str = ""
    binding: Optional[dict] = None
    recovery: Optional[str] = None

    @property
    def verified(self) -> bool:
        return self.status == CONTEXT_VERIFIED


def carries_policy_fields(run_frontmatter: dict) -> bool:
    """Does this run carry any F1 claim-policy field the lock writes?

    The same three signals `check_run_policy_binding` uses to tell a pre-F1 run
    (which passes untouched) from an F1 one.
    """
    fm = run_frontmatter or {}
    return (fm.get("policy_binding") is not None
            or bool(str(fm.get("policy_binding_digest") or "").strip())
            or fm.get("release_claims") is not None)


def canonical_binding_sha(payload: dict) -> str:
    """sha256 over the canonical JSON of a binding payload, its own hash excluded."""
    body = {k: v for k, v in (payload or {}).items() if k != "binding_sha256"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def binding_payload(run_frontmatter: dict, plan_frontmatter: Optional[dict], *,
                    activation_uid: str, run_uid: str,
                    release_root_uid: str) -> tuple:
    """Bootstrap's bind: `(payload, None)`, or `(None, reason)` when it cannot bind.

    Copies the LOCK's digest-verified answer; evaluates nothing (design r4.1 §1:
    no second policy evaluation, no ledger read — the lock already did both and
    recorded the result). The lock record is checked here, once, against the
    post-lock lifecycle states, so later readers never consult the plan's
    mutable status (Argus Q10: "do not re-read a mutable plan's lifecycle as
    authority later").
    """
    from lib import release_capsule_contract as rcc  # noqa: PLC0415
    from lib import release_verify as rv  # noqa: PLC0415
    from lib.group_contract import is_placeholder  # noqa: PLC0415

    fm = run_frontmatter or {}
    if str(fm.get("pipeline") or "") != str(release_root_uid):
        return None, (f"run {run_uid} is not a release run (pipeline "
                      f"{fm.get('pipeline')!r}); a claim policy binds only to a release")
    if str(fm.get("uid") or "") != str(run_uid):
        return None, (f"the run entry names uid {fm.get('uid')!r}, not {run_uid}")
    problems = rcc.check_run_policy_binding(fm)
    if problems:
        return None, ("the run's locked policy snapshot does not verify: "
                      + "; ".join(problems))
    binding = fm.get(rcc.RUN_POLICY_BINDING_KEY)
    if not isinstance(binding, dict):
        return None, "the run carries claim-policy fields but no policy_binding mapping"

    plan_uid = str(fm.get("release_plan_uid") or "").strip()
    if not plan_uid:
        return None, "the run names no release_plan_uid, so no lock record can be bound"
    if not isinstance(plan_frontmatter, dict):
        return None, f"release_plan_uid {plan_uid} does not resolve to a plan entry"
    pfm = plan_frontmatter
    ptype = str(pfm.get("type") or "")
    pstatus = str(pfm.get("status") or "").strip().lower()
    plan_run = str(pfm.get("release_pipeline_run_uid") or "").strip()
    locked_by = str(pfm.get("locked_by") or "").strip()
    locked_at = str(pfm.get("locked_at") or "").strip()
    if ptype != "release-plan":
        return None, f"release_plan_uid {plan_uid} is type {ptype!r}, not release-plan"
    if pstatus not in POST_LOCK_STATUSES:
        return None, (f"release plan {plan_uid} is at status {pstatus!r}; a lock record "
                      f"binds only from {', '.join(sorted(POST_LOCK_STATUSES))}")
    if plan_run != str(run_uid):
        return None, (f"release plan {plan_uid} names run {plan_run or '(none)'}, "
                      f"not this run {run_uid}; its lock wrote another run")
    if not locked_by:
        return None, (f"release plan {plan_uid} records no locked_by, which names "
                      f"no authority")
    if is_placeholder(locked_by):
        return None, (f"release plan {plan_uid} records locked_by {locked_by!r}, an "
                      f"unconsumed template placeholder, which names no authority")
    if not locked_at:
        return None, f"release plan {plan_uid} records no locked_at"

    claims = list(binding.get("release_claims") or [])
    historical = bool(binding.get("historical_fixed_set"))
    payload = {
        "pipeline_run_uid": str(run_uid),
        "activation_uid": str(activation_uid),
        "release_plan_uid": plan_uid,
        "lock_record": {
            "locked_by": locked_by,
            "locked_at": locked_at,
            "plan_type": ptype,
            "release_pipeline_run_uid": plan_run,
            "plan_status_at_bind": pstatus,
        },
        "claims": claims,
        "declared_return_mode": binding.get("declared_return_mode"),
        "effective_return_mode": binding.get("effective_return_mode"),
        "policy_version": binding.get("claim_policy_version"),
        "historical": historical,
        "selected": list(binding.get("selected_instruments") or []),
        "excluded": list(binding.get("policy_excluded_instruments") or []),
        "required_legs": list(rv.required_legs_for(claims, historical)),
        "policy_binding_digest": str(fm.get(rcc.RUN_POLICY_BINDING_DIGEST_KEY) or ""),
        #: Copied as-is (null when absent) and deliberately NOT a bind condition
        #: (design r4.1 §13.5): the AC2 fixture's snapshot lacks it, and it is a
        #: record of what the lock evaluated with, not an input to anything.
        "qualification_at_lock": fm.get(rcc.RUN_QUALIFICATION_KEY),
    }
    payload["binding_sha256"] = canonical_binding_sha(payload)
    return payload, None


def declared_pipeline_uid(activation_frontmatter: Optional[dict], events) -> str:
    """The pipeline this run was DECLARED under, resolved apart from the run entry.

    F1 step 5a correction 1 (Argus A179, t75-execution-direction.md; skeptic
    record 147). The run entry's `pipeline` is a mutable frontmatter field, and
    `bound_policy` used to read ABSENT — ordinary execution, no policy — the
    moment it no longer said the release root, before looking at a single
    binding event. Measured through the real engine: a stale full-validator
    blocked `step-start release-harness` (exit 4); editing ONLY that field to
    the dev root made the same command exit 0. So the identity a binding is
    checked against comes from records the binding cannot rewrite:

      1. the ACTIVATION entry's `pipeline` (`pipeline_uid` as its alias) — the
         lock gesture writes it when it opens a release run and `action_bootstrap`
         gates on the same entry;
      2. failing that, the journal's first `run_created` row (`pipeline`, or
         `pipeline_uid` on a lock-seeded or trigger-opened run) — engine-written
         at bootstrap, before any declaration.

    Returns "" when neither says, and a caller then falls back to the run
    entry alone (the pre-correction rule), which is honest about having no
    independent witness rather than inventing one.
    """
    afm = activation_frontmatter or {}
    for key in ("pipeline", "pipeline_uid"):
        value = str(afm.get(key) or "").strip()
        if value:
            return value
    for event in events or ():
        if isinstance(event, dict) and event.get("event") == "run_created":
            data = event.get("data") or {}
            for key in ("pipeline", "pipeline_uid"):
                value = str(data.get(key) or "").strip()
                if value:
                    return value
            break
    return ""


def bound_policy(events, run_frontmatter: dict, *, activation_uid: str,
                 run_uid: str, release_root_uid: str,
                 recovery: Optional[str] = None,
                 declared_pipeline_uid: Optional[str] = None) -> PolicyContext:
    """THE reader of a run's bound policy. Pure over the journal + frontmatter.

    `activation_uid` and `run_uid` come from the caller's own resolution of the
    run (the engine's `load_run`), never from the event: a copied or forged row
    must not establish its own expected identity (Argus r4.1 correction 2).
    Every binding event is COUNTED before any identity filter, so a duplicate or
    foreign one reads DRIFTED instead of disappearing into ABSENT.

    `declared_pipeline_uid` (correction 1, see `declared_pipeline_uid()`) is the
    pipeline the run was declared under, resolved by the caller from the
    activation entry or the journal's own `run_created` row, never from the run
    entry's mutable field. With it the release/dev decision is:

      declared release, entry release   → read the binding (below);
      declared release, entry moved     → DRIFTED if the run bound its policy
                                          (a binding, an unbound record, or the
                                          F1 fields are present); a pre-F1 release
                                          run that never bound anything stays
                                          ABSENT, as it always was;
      declared dev, whatever the entry  → ABSENT. A genuine dev run keeps ordinary
                                          behaviour however release-looking its
                                          entry or journal has been made; the mere
                                          presence of a binding row never
                                          establishes release identity.

    None (a legacy caller) keeps the run-entry-only rule; every production
    caller passes it, and a test pins that.
    """
    from lib import release_capsule_contract as rcc  # noqa: PLC0415
    from lib import release_verify as rv  # noqa: PLC0415

    fm = run_frontmatter or {}
    entry_release = str(fm.get("pipeline") or "") == str(release_root_uid)
    if declared_pipeline_uid is None:
        declared_release = entry_release
    else:
        declared_release = str(declared_pipeline_uid) == str(release_root_uid)

    bound = [e for e in (events or ()) if isinstance(e, dict)
             and e.get("event") == POLICY_CONTEXT_BOUND_EVENT]
    unbound = [e for e in (events or ()) if isinstance(e, dict)
               and e.get("event") == POLICY_CONTEXT_UNBOUND_EVENT]

    def drifted(reason: str) -> PolicyContext:
        return PolicyContext(CONTEXT_DRIFTED, reason, None, recovery)

    if not declared_release:
        return PolicyContext(CONTEXT_ABSENT)
    if not entry_release:
        if bound or unbound or carries_policy_fields(fm):
            return drifted(
                f"the run entry's pipeline reads {fm.get('pipeline')!r}, but this run "
                f"was declared under the release pipeline {release_root_uid} and bound "
                f"its claim policy there; the entry moved after bootstrap")
        return PolicyContext(CONTEXT_ABSENT)

    if len(bound) > 1:
        return drifted(f"the journal carries {len(bound)} policy bindings; a run "
                       f"binds its policy exactly once, at bootstrap")
    if bound and unbound:
        return drifted("the journal carries both a policy binding and an unbound "
                       "record; bootstrap writes exactly one of the two")
    if not bound:
        if unbound:
            data = unbound[0].get("data") or {}
            return PolicyContext(
                CONTEXT_UNVERIFIABLE,
                str(data.get("reason") or "bootstrap recorded no reason"))
        if carries_policy_fields(fm):
            return PolicyContext(
                CONTEXT_UNVERIFIABLE,
                "the run carries claim-policy fields but its journal holds no "
                "policy binding (it was bootstrapped before policy binding existed, "
                "or the binding was removed)")
        return PolicyContext(CONTEXT_ABSENT)

    event = bound[0]
    data = event.get("data") or {}
    if str(event.get("trace_id") or "") != str(activation_uid):
        return drifted(f"the policy binding was written under trace "
                       f"{event.get('trace_id')!r}, not this activation {activation_uid}")
    if str(data.get("activation_uid") or "") != str(activation_uid):
        return drifted(f"the policy binding names activation "
                       f"{data.get('activation_uid')!r}, not {activation_uid}")
    if str(data.get("pipeline_run_uid") or "") != str(run_uid) \
            or str(fm.get("uid") or "") != str(run_uid):
        return drifted(f"the policy binding names run {data.get('pipeline_run_uid')!r}; "
                       f"this run is {run_uid}")
    if canonical_binding_sha(data) != str(data.get("binding_sha256") or ""):
        return drifted("the policy binding's recorded hash does not match its own "
                       "contents; the binding was edited after bootstrap wrote it")
    problems = rcc.check_run_policy_binding(fm)
    if problems:
        return drifted("the run's locked policy snapshot no longer verifies: "
                       + "; ".join(problems))
    if str(data.get("policy_binding_digest") or "") != \
            str(fm.get(rcc.RUN_POLICY_BINDING_DIGEST_KEY) or ""):
        return drifted("the run's policy binding digest is not the one bound at "
                       "bootstrap; the claims or the policy moved after the run bound them")
    binding = fm.get(rcc.RUN_POLICY_BINDING_KEY) or {}
    claims = list(binding.get("release_claims") or [])
    historical = bool(binding.get("historical_fixed_set"))
    expected = {
        "claims": claims,
        "selected": list(binding.get("selected_instruments") or []),
        "excluded": list(binding.get("policy_excluded_instruments") or []),
        "required_legs": list(rv.required_legs_for(claims, historical)),
        "policy_version": binding.get("claim_policy_version"),
        "release_plan_uid": str(fm.get("release_plan_uid") or "").strip(),
    }
    for key, want in expected.items():
        got = data.get(key)
        if isinstance(want, list):
            same = [str(v) for v in (got or [])] == [str(v) for v in want]
        else:
            same = str(got or "") == str(want or "")
        if not same:
            return drifted(f"the policy binding records {key} {got!r} and the run's "
                           f"verified snapshot says {want!r}")
    return PolicyContext(CONTEXT_VERIFIED, "", dict(data), None)


def bound_selection(events, run_frontmatter: dict, *, activation_uid: str,
                    run_uid: str, release_root_uid: str,
                    recovery: Optional[str] = None,
                    declared_pipeline_uid: Optional[str] = None) -> tuple:
    """`(ClaimSelection | None, refusal | None)`: what a release DOOR passes to the receipt gate.

    F1 step 5b. The freeze door (deleted with the old release path, f015578a82ba)
    and the fire door (`tropo-publish-release.py`) both asked this, so the two live gates
    cannot disagree about which instruments a release had to report — the
    pinned seam `test_the_mode_rule_is_opt_in_and_that_is_a_disclosed_gap`
    named both doors on the loose side, and this is the one reviewed edit it
    asked for.

      VERIFIED     → the selection rebuilt from the run's verified binding; the
                     door passes `required=selection.selected,
                     excluded=selection.excluded` and gets the F1 reader: exactly
                     this release's instruments, one disclosure row per excluded
                     one, and §1's execution-mode rule.
      DRIFTED      → `(None, refusal)` naming the drift and the recovery; the
                     door refuses with it. Bound evidence that no longer matches
                     cannot authorize progress (design r4.1 Q7).
      ABSENT,
      UNVERIFIABLE → `(None, None)`: the door calls the gate with no selection,
                     the pre-F1 reader, exactly as before 5b. An UNVERIFIABLE run
                     never advanced under policy, so it has no policy rows for
                     that reader to refuse.

    A verified binding that cannot be read as a selection is a contradiction
    between two readers of one mapping and refuses as such (the engine's
    `_policy_view` reads the same case DRIFTED).
    """
    from lib import release_capsule_contract as rcc  # noqa: PLC0415
    from lib import release_verify as rv  # noqa: PLC0415

    context = bound_policy(events, run_frontmatter, activation_uid=activation_uid,
                           run_uid=run_uid, release_root_uid=release_root_uid,
                           recovery=recovery, declared_pipeline_uid=declared_pipeline_uid)
    if context.status == CONTEXT_DRIFTED:
        return None, (f"this release run's bound claim policy has drifted — "
                      f"{context.reason}. "
                      + (context.recovery or "Bound evidence that no longer matches "
                                             "cannot authorize progress.")).rstrip()
    if not context.verified:
        return None, None
    try:
        return rv.selection_from_verified_binding(
            (run_frontmatter or {}).get(rcc.RUN_POLICY_BINDING_KEY)), None
    except rv.VerifyRefusal as exc:
        return None, f"the verified policy binding cannot be read as a selection: {exc}"


def selection_gate_kwargs(selection) -> dict:
    """The keyword arguments a door hands `assert_ready_to_freeze` / `_publish`.

    One place, so both doors pass the same two names or neither: a door that
    passed `required` without `excluded` would demand the selected instruments
    and never ask for the disclosure rows (design §7, `resolve_receipt_set`).
    """
    # A no-claims binding records the historical fixed set. Supplying required=
    # would also enable the F1-only execution-mode gate, changing that run's
    # existing reader semantics merely because bootstrap recorded its policy.
    if selection is None or selection.historical:
        return {}
    return {"required": tuple(selection.selected),
            "excluded": tuple(selection.excluded)}


#: The command that abandons a locked plan, as the recovery sentence names it
#: when a caller cannot say where the lock tool sits relative to its cwd.
DEFAULT_LOCK_TOOL = "python3 vault/tools/tropo-lock-release-plan.py"


def drift_recovery(run_frontmatter: dict, *, lock_tool: str = DEFAULT_LOCK_TOOL) -> str:
    """The supported ways out of a DRIFTED binding, as every refusal prints them.

    ONE HOME (F1 step 6). This sentence lived in the engine as
    `_policy_drift_recovery`, and the engine was its only caller: the two release
    doors passed no `recovery=` at all, so a freeze or a fire refused a drifted
    binding with the generic "bound evidence that no longer matches cannot
    authorize progress" and named nothing an operator could do. Two readers of
    one fact, one of them told what to do — the boot digest's dominant defect
    family. The engine now delegates here and the doors call the same function,
    so the operator reads one sentence at every surface.

    Argus r4.1: "Report the supported recovery command when DRIFTED is shown", and
    add no general rebind gesture. The lock refuses a second lock of one plan
    ("Re-locking is not a retry"), so a policy that really changed leaves through
    the lock tool's own abandonment transaction, which is pre-ship only and
    refuses once anything is public. Inputs only a person can supply are named
    in angle brackets, never invented. `lock_tool` is how the caller spells the
    command from where it stands; the engine passes its own relative path.
    """
    fm = run_frontmatter or {}
    plan = str(fm.get("release_plan_uid") or "").strip() or "<release-plan-uid>"
    return (
        "Recovery: if run.jsonl or the pipeline-run entry was edited after "
        "bootstrap, restore it to what the policy_context_bound row records. If "
        "the release's claims or policy really changed, this run cannot be "
        f"re-bound: while the plan is still at status locked and nothing has "
        f"shipped, abandon it and lock a new one — {lock_tool} "
        f"--release-plan-uid {plan} --abandon --abandoned-by <who decides> "
        f"--reason '<why the policy changed>'. A plan already past locked cannot "
        f"be abandoned by the lock tool; that recovery is Argus's call.")


def bound_policy_mapping(run_frontmatter: dict) -> Optional[dict]:
    """The LOCK's evaluated policy, exactly as the run's snapshot carries it.

    F1 step 6 (Argus's C1): a door preserves the actual verified lock mapping —
    `instrument_contract_versions` included — never the same key names rebuilt
    with a newer live version map. `bound_policy` has already recomputed this
    mapping's digest (`check_run_policy_binding`) before any caller gets here;
    this only projects the eleven keys. None when the mapping is not complete,
    which a VERIFIED binding rules out. One home since step 7: the freeze and the
    fire read the same projection.
    """
    from lib import release_capsule_contract as rcc  # noqa: PLC0415
    from lib import release_verify as rv  # noqa: PLC0415

    binding = (run_frontmatter or {}).get(rcc.RUN_POLICY_BINDING_KEY)
    if not isinstance(binding, dict):
        return None
    if any(key not in binding for key in rv.POLICY_BINDING_KEYS):
        return None
    return {key: binding[key] for key in rv.POLICY_BINDING_KEYS}


def bound_binding_sha(events) -> str:
    """The `binding_sha256` of the run's one `policy_context_bound` row.

    Read only after `bound_policy` returned VERIFIED, which guarantees exactly
    one such row whose recorded hash matches its contents; this decides
    nothing, it names the binding a freeze carries or a fire checks.
    """
    bound = [row for row in (events or ()) if isinstance(row, dict)
             and row.get("event") == POLICY_CONTEXT_BOUND_EVENT]
    if len(bound) != 1:
        return ""
    return str((bound[0].get("data") or {}).get("binding_sha256") or "")


#: The correspondence between the journal's `policy_context_bound` row (as
#: `binding_payload` writes it) and the lock's mapping (`POLICY_BINDING_KEYS`).
#: One table, so a reader that holds only the journal — the shadow judge —
#: compares the frozen policy's CONTENTS to the authenticated binding's contents
#: by the same names the doors compare through the run entry. Argus's final
#: step 7 probe: an authentic binding sha over a frozen block whose selected and
#: excluded lists were changed must refuse, as the fire does.
BINDING_ROW_TO_MAPPING = (
    ("claims", "release_claims"),
    ("selected", "selected_instruments"),
    ("excluded", "policy_excluded_instruments"),
    ("policy_version", "claim_policy_version"),
    ("historical", "historical_fixed_set"),
)


def frozen_policy_matches_binding_row(policy, row_data) -> str:
    """'' when the frozen policy block says what the authenticated binding row
    says on every shared fact; else the first difference, by both names."""
    policy = policy if isinstance(policy, dict) else {}
    row = row_data if isinstance(row_data, dict) else {}
    for row_key, mapping_key in BINDING_ROW_TO_MAPPING:
        want, got = row.get(row_key), policy.get(mapping_key)
        if isinstance(want, (list, tuple)) or isinstance(got, (list, tuple)):
            same = [str(v) for v in (want or [])] == [str(v) for v in (got or [])]
        elif isinstance(want, bool) or isinstance(got, bool):
            same = bool(want) == bool(got)
        else:
            same = str(want if want is not None else "") == str(got if got is not None else "")
        if not same:
            return (f"the frozen policy's {mapping_key} ({got!r}) is not the journal binding's "
                    f"{row_key} ({want!r})")
    return ""


def supersede_command(run_dir, frozen_sha: str) -> str:
    """§1's invalidation/re-freeze path. It WAS a command. The tools that superseded and
    re-froze a package were retired with the old release path (dev-spec f015578a82ba),
    so this says that, rather than hand an operator a command for a tool that is gone."""
    return ("no command remains: the tools that superseded and re-froze a package were "
            "retired with the old release path, dev-spec f015578a82ba; run %s, frozen at %s"
            % (run_dir, frozen_sha or "<frozen-sha>"))


def frozen_policy_refusal(frozen: Optional[dict], *, bound_mapping: Optional[dict],
                          binding_sha: str, selection, supersede: str) -> Optional[str]:
    """Is the active freeze's recorded policy THIS run's bound policy? None, or why not.

    ONE HOME, TWO DOORS (F1 step 7). The freeze asks it on its retry pass and the
    fire asks it before the one outward act, so "a changed claim or policy after
    freeze cannot silently reuse the old evidence" (§1) is one rule read twice,
    and the two doors cannot disagree about it. Four checks, in order, each
    naming its recovery path:

      · a CLAIMED run must have a readable bound mapping to check against (no
        mapping is a refusal here too, never a pass on a default — sa.skeptic
        record 152 P3; both doors refuse earlier, but this helper is public);
      · a CLAIMED run's freeze must carry a `policy` block (a freeze written
        before its policy was bound to it is not this run's evidence);
      · the block must equal the lock's mapping key by key;
      · the frozen `policy_binding_sha256` must name this run's binding.

    Argus's C2 boundary lives here too: a HISTORICAL (no-claims) run keeps the
    pre-F1 rule, so an old historical freeze with no block is not made invalid
    by a reader that now knows bindings, and a new historical block authorizes
    nothing.
    """
    from lib import release_verify as rv  # noqa: PLC0415

    if selection is None or getattr(selection, "historical", False) or not isinstance(frozen, dict):
        return None
    frozen_sha = str(frozen.get("package_sha256") or "")[:12]
    if not isinstance(bound_mapping, dict) or not bound_mapping:
        return ("this run is claimed, but no bound claim policy mapping was read from its lock "
                "to check the freeze at %s against; a policy that cannot be read cannot be "
                "honoured. Bind the policy (re-lock the plan) before freezing or publishing."
                % frozen_sha)
    if not binding_sha:
        # sa.skeptic record 152 (13): an empty binding compared "" != "" would pass.
        return ("this run is claimed, but its journal names no single policy_context_bound "
                "binding to check the freeze at %s against; a claimed run freezes and fires "
                "only under its binding. Repair the journal's binding row before freezing "
                "or publishing." % frozen_sha)
    policy = frozen.get("policy")
    if not isinstance(policy, dict):
        return ("this run's active package_frozen at %s records no bound claim policy, but "
                "this run's policy is bound (%s): the freeze predates the binding it must "
                "carry. Supersede it (%s) and re-freeze."
                % (frozen_sha, (binding_sha or "binding")[:12], supersede))
    if policy != (bound_mapping or {}):
        moved = sorted(key for key in rv.POLICY_BINDING_KEYS
                       if policy.get(key) != (bound_mapping or {}).get(key))
        moved += sorted(key for key in policy if key not in rv.POLICY_BINDING_KEYS)
        return ("the release policy changed after freeze: this run's active package_frozen "
                "at %s records a claim policy that is not this run's bound policy (%s differ); "
                "the evidence it froze is not this run's. §1: a changed claim or policy after "
                "freeze cannot silently reuse the old evidence — supersede the frozen package "
                "(%s) and re-freeze." % (frozen_sha, ", ".join(moved) or "keys", supersede))
    frozen_binding_sha = str(frozen.get("policy_binding_sha256") or "")
    if frozen_binding_sha != binding_sha:
        return ("this run's active package_frozen at %s was bound under claim-policy binding "
                "%s, but this run's binding is %s; the evidence it froze is not this run's. "
                "Supersede it (%s) and re-freeze."
                % (frozen_sha, frozen_binding_sha[:12] or "(none)",
                   binding_sha[:12] or "(none)", supersede))
    return None


def policy_projection(context: PolicyContext, nodes: Optional[dict],
                      render_action=None) -> dict:
    """The two optional `run.state.json` keys every external reader uses.

    A run with an ABSENT context gets NEITHER key, so existing projections and
    every reader that predates step 5 see exactly what they saw before (design
    r4.1 §6: "A missing key means no policy halt").
    """
    if context.status == CONTEXT_ABSENT:
        return {}
    out = {"policy_context": {"status": context.status,
                              "reason": context.reason,
                              "recovery": context.recovery}}
    if nodes:
        rendered = {}
        for uid, answer in nodes.items():
            action = getattr(answer, "next_action", None)
            rendered[uid] = {
                "state": getattr(answer, "state", ""),
                "reason": getattr(answer, "reason", ""),
                "next_action": (render_action(action) if (action and render_action)
                                else (" ".join(action) if action else None)),
            }
        out["policy_nodes"] = rendered
    return out
