#!/usr/bin/env python3
"""Executable release-plan / build / release predicates (dev-spec a54b9889).

The capsules describe these rules; this module is what refuses. Prose-only
correction is a FAIL by the spec's own terms, because a rule nothing enforces is
a rule the next cycle discovers by shipping.

Three rules move here together, since they are one chain:

  C1  A v1.87+ release-plan's authority is its LOCKED ORDERED FAN-IN, not a
      singular `basis_spec`. `basis_spec` becomes optional legacy frontmatter,
      and plans that carry it keep their old check.
  C2  A v1.87+ release-engineering build derives from its locked release-plan,
      whose fan-in binds the done specs. Legacy `basis_spec` derivation stays
      grandfathered as a branch, never as a fallback for a new plan.
  C3  For v1.87+, a release record is invalid until all four live Verify
      instruments have exactly one accepted receipt each against ONE frozen
      `package_sha256`. Releases predating the release-pipeline keep the
      historical f4a8c2d6 gauntlet as their contract.

Every function returns a LIST OF PROBLEMS rather than a boolean. A caller that
gets `False` can only say "invalid"; the operator's next move differs completely
between "this plan has no fan-in yet" and "this plan's version does not match
the build", and a predicate that cannot tell them apart pushes that diagnosis
onto whoever is holding the failure at the time.
"""
from __future__ import annotations

import hashlib
import json
from typing import Callable, Iterable, Optional

#: The release whose plan first carries fan-in rather than a basis_spec.
FAN_IN_ERA = (1, 87, 0)

#: F1 (f01534a55e2b) §1 — THE AUTHORING-VERSION BOUNDARY, and it is measured on
#: a DIFFERENT field from FAN_IN_ERA one line up. FAN_IN_ERA compares the plan's
#: `release_version` (which release is being shipped); this compares the plan's
#: `capsule_version` (which version of the release-plan capsule the plan was
#: AUTHORED against). The two are not interchangeable and conflating them would
#: re-tier by accident: a 2026 plan authored on capsule v1.9 can carry any
#: release_version at all.
#:
#: Argus's ruling 4 (f015f679b22e): "New F1 authoring must consume the explicit
#: choice before lock; use the existing authoring-version/template boundary for
#: that requirement. Pre-F1 absent fields retain the historical full set,
#: including old locked runs. Never interpret absent as empty/patch or rewrite
#: old plans."
CLAIMS_CAPSULE_ERA = (1, 10)

#: The release-plan capsule's own versioning line ends below this. `capsule_version`
#: is TWO number lines, not one: the capsule's own 1.x line (1.0 … 1.10 today), and
#: the inherited pre-companion stamp every release-plan authored before 2026-09-10
#: carries — '2.5'. An open-ended `>=` reads those oldest plans as the newest and
#: refuses completed releases, which is exactly what the v1.10 amendment note's
#: ADDITIVE gating and ruling 4 ("Pre-F1 absent fields retain the historical full
#: set … never rewrite old plans") forbid. Measured 2026-09-12: 58 release-plans on
#: disk, 21 carrying '2.5', 11 of them refused by Check 28 under the open floor.
#: lib/template_leg.py:169-178 already carries the same compatibility branch for the
#: same records — this is that solved problem reappearing, not a new one.
CLAIMS_CAPSULE_ERA_CEILING = (2, 0)

#: The template's required-choice marker, which must NEVER pass as a choice
#: (§1: "never a default that silently lowers verification"; ruling 4: "Do not
#: let an untouched REQUIRED marker pass as a choice"). Matched as a substring
#: of the rendered value because the marker arrives as a string, or as the one
#: element of a list, depending on how the author half-edited it.
TEMPLATE_REQUIRED_MARKER = "<!-- REQUIRED"

#: F1 §1 + ruling 3 — the run-snapshot fields the lock binds, and the digest
#: that makes the binding self-authenticating. Named here rather than in the
#: lock tool because a WRITER-owned constant is a constant no reader can check
#: against: "The authoritative locked policy must remain provably bound to its
#: lock inputs/snapshot; a mutable run field is not self-authenticating."
RUN_POLICY_BINDING_KEY = "policy_binding"
RUN_POLICY_BINDING_DIGEST_KEY = "policy_binding_digest"
RUN_QUALIFICATION_KEY = "qualification_at_lock"

#: What a v1.87+ locked plan must carry. These are the fields the release lock
#: itself authors, so requiring them is requiring that the lock actually ran —
#: not that someone typed the right words into frontmatter.
FAN_IN_FIELDS = (
    "dev_spec_uids",
    "fan_in_manifest_ref",
    "fan_in_digest",
    "release_activation_uid",
    "release_pipeline_run_uid",
)

LOCKED_STATUSES = frozenset({"locked"})

#: The release-plan capsule's `status:` enum, verbatim from its Check 2
#: (`vault/capsules/tropo-release-plan.capsule.md`). ONE declared set read by
#: every tool that asks "is this a plan state" — the preflight's
#: `lock-plan-record` gate carried its own hand list `("locked", "active",
#: "design")`, which lacked `specify`, the plan's correct post-walk state, and
#: refused Mike's v1.95 ignition on it (Metis G122's finding; f015ef8ff398
#: step 2; talos-t63 2026-09-06). A test reads the capsule line and goes red
#: if this set and the capsule disagree.
PLAN_STATUSES = frozenset({"design", "specify", "locked", "active", "build", "done", "cancelled"})

#: The pre-lock states the release lock accepts. Read by tropo-lock-release-plan.py
#: (the act and its --check) so the lock and the preflight cannot grow apart.
#: Today's behaviour kept verbatim: `design` and `specify`. NOTE for the
#: architect: the capsule's transitions name `specify -> locked` as the ONLY
#: entry into locked and `design -> specify` as founder-gated, so `design` here
#: lets a lock skip that gate; flagged, not changed (talos-t63).
LOCKABLE_STATUSES = frozenset({"design", "specify"})


def parse_version(value) -> Optional[tuple]:
    """`1.87.0` → `(1, 87, 0)`; anything unparseable → None.

    None is returned rather than a zero tuple: an unreadable version is an
    unknown, and treating it as 0.0.0 would silently route a malformed plan into
    the legacy branch, which is the most permissive one.
    """
    text = str(value or "").strip().lstrip("v")
    if not text:
        return None
    try:
        return tuple(int(part) for part in text.split("."))
    except (TypeError, ValueError):
        return None


def in_fan_in_era(version) -> bool:
    parsed = parse_version(version)
    return bool(parsed and parsed >= FAN_IN_ERA)


def _is_locked(entry: dict) -> bool:
    """Locked by status, or by the locked_by/locked_at pair.

    design-spec's canonical lock signal is the pair, not a status field — the
    v2.2 compound-lock amendment exists because a strict `status: locked` read
    failed well-formed locked specs like f3c7a291.
    """
    if str(entry.get("status") or "").strip().lower() in LOCKED_STATUSES:
        return True
    return bool(entry.get("locked_by")) and bool(entry.get("locked_at"))


def _carries_template_marker(value) -> bool:
    """Is this value still the template's unanswered REQUIRED marker?

    Checked on the rendered value rather than on the raw type because the marker
    survives a half-edit in two shapes: the string the template ships, and the
    single-element list an author produces by wrapping it in brackets without
    reading it. Both are the author not having chosen.
    """
    if value is None:
        return False
    if isinstance(value, (list, tuple, set)):
        return any(_carries_template_marker(item) for item in value)
    return TEMPLATE_REQUIRED_MARKER in str(value)


def _claims_required_at_lock(plan: dict) -> bool:
    """Was this plan authored at or after the capsule version that requires
    claims — on the release-plan capsule's OWN versioning line?

    A closed window, not an open floor. See CLAIMS_CAPSULE_ERA_CEILING: the
    field carries two number lines, and `>=` alone reads the oldest records as
    the newest.
    """
    parsed = parse_version(plan.get("capsule_version"))
    if not parsed:
        return False
    return CLAIMS_CAPSULE_ERA <= parsed < CLAIMS_CAPSULE_ERA_CEILING


def check_plan_claims(plan: dict) -> list:
    """F1 §1 — the ONE shape validation of a plan's declared claim policy.

    The dev-spec's committed_substrate assigns this file "Validate claim shape
    and compatibility from ONE POLICY DEFINITION", and the way this function
    honours that word is by importing `release_verify.normalize_claims` and
    `RETURN_MODES` rather than restating them. A second spelling of the claim
    vocabulary here is exactly the sibling-drift shape `NODE_INSTRUMENTS`
    already records once in that module — and it would drift in the worst
    possible direction, because this reader runs at check-in and the other at
    the freeze.

    Three rules, from ruling 4 (f015f679b22e §4), and they are deliberately at
    three different strengths:

      · A PRESENT malformed value refuses AT EVERY STATUS. "Present malformed
        claims refuse through the shared reader at every status and again
        through --check/lock." A plan that has written something unreadable
        into the field has made an error that no later status fixes, and the
        cheapest moment to say so is the one nearest the typing.
      · ABSENT is legal before lock. "Incomplete design may omit the field."
      · AT `status: locked`, a plan authored at CLAIMS_CAPSULE_ERA or later
        must carry a real choice, and an untouched template marker is not one.
        Below that capsule version, absent stays absent and
        `release_verify.selection_for_plan` gives it the historical fixed four.

    Returns the list of problems, like every other predicate in this module.
    """
    from lib import release_verify  # noqa: PLC0415 — one policy definition

    problems: list = []
    uid = plan.get("uid")

    #: A present-malformed capsule_version refuses at every status, for the same
    #: reason a present-malformed release_claims does: it is an error no later
    #: status fixes, and the cheapest moment to say so is nearest the typing.
    #: YAML parses an unquoted two-part version like `1.10` as the FLOAT 1.1,
    #: dropping the trailing digit — and 1.1 sits below CLAIMS_CAPSULE_ERA, so
    #: the plan silently escapes the claims requirement it was authored under.
    #: Gated here rather than in parse_version, which is shared with
    #: release_version/build_version and whose lenient contract is correct.
    capsule_version_raw = plan.get("capsule_version")
    if capsule_version_raw is not None and not isinstance(capsule_version_raw, (str, int)):
        problems.append(
            f"release-plan {uid} capsule_version {capsule_version_raw!r} is a "
            f"{type(capsule_version_raw).__name__}, not a string. YAML parses an "
            f"unquoted two-part version like 1.10 as the float 1.1, silently "
            f"losing the trailing digit and changing which capsule era this plan "
            f"is authored against. Quote it: capsule_version: '1.10'."
        )

    raw = plan.get("release_claims")
    declared = "release_claims" in plan and raw is not None
    marker = _carries_template_marker(raw)

    if declared and marker:
        problems.append(
            f"release-plan {uid} still carries the template's "
            f"{TEMPLATE_REQUIRED_MARKER}…--> marker in release_claims. §1: the "
            f"author must choose, and the marker is never a default that "
            f"silently lowers verification. Declare one of "
            f"{list(release_verify.RELEASE_CLAIMS)}."
        )
    elif declared:
        try:
            release_verify.normalize_claims(raw)
        except release_verify.VerifyRefusal as refusal:
            problems.append(f"release-plan {uid} declares invalid release_claims: {refusal}")
        except Exception as unexpected:  # an unreadable shape is still a refusal
            problems.append(
                f"release-plan {uid} release_claims could not be validated: {unexpected}")

    mode = plan.get("rehearsal_return_mode")
    if mode is not None and str(mode).strip():
        if _carries_template_marker(mode):
            problems.append(
                f"release-plan {uid} still carries the template's "
                f"{TEMPLATE_REQUIRED_MARKER}…--> marker in rehearsal_return_mode. "
                f"Declare one of {list(release_verify.RETURN_MODES)}, or remove "
                f"the key to take the {release_verify.DEFAULT_RETURN_MODE} default."
            )
        elif str(mode).strip() not in release_verify.RETURN_MODES:
            problems.append(
                f"release-plan {uid} declares rehearsal_return_mode "
                f"{str(mode).strip()!r}, which is not one of "
                f"{', '.join(release_verify.RETURN_MODES)}. The vocabulary is "
                f"closed; the first-run rule may still upgrade the EFFECTIVE "
                f"mode to calendar whatever is declared here."
            )

    if _is_locked(plan) and _claims_required_at_lock(plan) and (not declared or marker):
        problems.append(
            f"locked release-plan {uid} is authored at capsule_version "
            f"{plan.get('capsule_version')!r} and declares no release_claims. "
            f"From capsule v{'.'.join(str(p) for p in CLAIMS_CAPSULE_ERA)} the "
            f"release owner chooses the claims before the ignition fires (§1); "
            f"absent is NOT read as empty or as patch, and a plan authored "
            f"before that boundary keeps the historical fixed instrument set "
            f"instead."
        )
    return problems


def policy_binding_digest(declaration_digest, binding, plan_uid) -> str:
    """Bind an evaluated claim policy to the lock inputs that produced it.

    Ruling 3 (f015f679b22e): "The authoritative locked policy must remain
    provably bound to its lock inputs/snapshot; a mutable run field is not
    self-authenticating." The run's frontmatter is an ordinary governed file:
    anyone can open it and change `selected_instruments`, and every later reader
    — freeze, fire, the candidate trigger — would believe the edit. This digest
    is what makes such an edit detectable without a signature system F1's scope
    explicitly excludes.

    Over exactly three things, and each earns its place: the run's
    `declaration_digest` (WHICH pipeline declaration this lock froze), the
    evaluated `policy_binding` (WHAT the policy decided), and the release plan's
    uid (WHOSE declaration it was). Change any one and the digest moves.
    """
    payload = json.dumps(
        {
            "declaration_digest": str(declaration_digest or ""),
            "policy_binding": binding,
            "release_plan_uid": str(plan_uid or ""),
        },
        sort_keys=True, separators=(",", ":"), default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def check_run_policy_binding(run: dict) -> list:
    """Is a locked run's claim policy still the one its lock evaluated?

    The reader half of `policy_binding_digest`. Two independent ways for a hand
    edit to show, because a careful editor defeats either one alone:

      1. the recorded digest must equal the digest recomputed from the run's own
         declaration_digest, binding and plan uid;
      2. the run's top-level snapshot keys (`release_verify.RUN_SNAPSHOT_KEYS`)
         must agree with the binding they are a projection of.

    Editing only a top-level key leaves the binding disagreeing with it (2);
    editing both consistently leaves the digest disagreeing with both (1).

    A run carrying NONE of the three F1 fields is a pre-F1 run and passes
    untouched: §1 forbids rewriting an old lock, and a reader that refused every
    run written before claims existed would be doing exactly that.
    """
    from lib import release_verify  # noqa: PLC0415 — one policy definition

    problems: list = []
    if not isinstance(run, dict):
        return [f"a pipeline-run snapshot must be a mapping, got {type(run).__name__}"]

    #: Refuse the category error instead of answering it. This reader recomputes
    #: the digest from declaration_digest + policy_binding + release_plan_uid,
    #: and ONLY the run carries all three. A `type: release` entry is a
    #: PROJECTION of the run's bound policy (ruling 3) and deliberately carries
    #: two of the three, so recomputing over the missing ones produced a
    #: confident, specific and WRONG tamper verdict against byte-legitimate
    #: entries. Wrong answers are worse than refusals: a reader that accuses
    #: every untouched record teaches its callers to ignore it.
    #:
    #: Gated on `type` being present so no existing answer changes — a pre-F1
    #: run mapping with no type key still passes through untouched.
    kind = str(run.get("type") or "").strip()
    if kind and kind != "pipeline-run":
        return [
            f"{run.get('uid')} is type {kind!r}, not a pipeline-run. This reader "
            f"recomputes the policy digest from declaration_digest + "
            f"policy_binding + release_plan_uid, and only the run carries all "
            f"three. A type: release entry is a projection (ruling 3) — verify "
            f"it with check_release_entry_policy_binding against the run it "
            f"names in release_pipeline_run_uid."
        ]

    binding = run.get(RUN_POLICY_BINDING_KEY)
    recorded_digest = str(run.get(RUN_POLICY_BINDING_DIGEST_KEY) or "").strip()
    claims_present = run.get(release_verify.RUN_CLAIMS_KEY) is not None
    if binding is None and not recorded_digest and not claims_present:
        return problems

    uid = run.get("uid")
    if not isinstance(binding, dict):
        problems.append(
            f"pipeline-run {uid} records claim-policy fields but no "
            f"{RUN_POLICY_BINDING_KEY} mapping. The snapshot keys are a "
            f"projection of the evaluated policy; without the policy there is "
            f"nothing for them to be a projection OF.")
        return problems

    missing = [key for key in release_verify.POLICY_BINDING_KEYS if key not in binding]
    if missing:
        problems.append(
            f"pipeline-run {uid} {RUN_POLICY_BINDING_KEY} records no "
            f"{', '.join(missing)}. A binding that does not say what policy was "
            f"locked cannot show the policy has not changed (§1).")
        return problems

    if not recorded_digest:
        problems.append(
            f"pipeline-run {uid} carries a {RUN_POLICY_BINDING_KEY} and no "
            f"{RUN_POLICY_BINDING_DIGEST_KEY}. An unbound policy field is a "
            f"mutable run field, and ruling 3 says a mutable run field is not "
            f"self-authenticating.")
    else:
        expected = policy_binding_digest(
            run.get("declaration_digest"), binding, run.get("release_plan_uid"))
        if expected != recorded_digest:
            problems.append(
                f"pipeline-run {uid} records {RUN_POLICY_BINDING_DIGEST_KEY} "
                f"{recorded_digest[:12]} and its own declaration digest, policy "
                f"binding and release plan compute {expected[:12]}. Something "
                f"edited the locked policy after the lock wrote it; the run "
                f"snapshot is no longer the policy its ignition evaluated (§1, "
                f"ruling 3).")

    projection = {
        release_verify.RUN_CLAIMS_KEY: "release_claims",
        release_verify.RUN_RETURN_MODE_KEY: "declared_return_mode",
        release_verify.RUN_EFFECTIVE_RETURN_MODE_KEY: "effective_return_mode",
        release_verify.RUN_POLICY_VERSION_KEY: "claim_policy_version",
        release_verify.RUN_SELECTED_INSTRUMENTS_KEY: "selected_instruments",
    }
    historical = bool(binding.get("historical_fixed_set"))
    for run_key, binding_key in projection.items():
        if run_key not in run:
            problems.append(
                f"pipeline-run {uid} carries a policy binding but no {run_key}. "
                f"§6 reads the locked run for the claims, so a binding the "
                f"snapshot does not project is a policy no consumer can find.")
            continue
        #: ABSENT AND EMPTY ARE DIFFERENT FACTS, and this is the one place the
        #: two spellings of the same evaluation legitimately differ. A plan that
        #: predates claims records `release_claims: null` on its run —
        #: `selection_for_run` reads null as "give it the historical fixed four"
        #: and reads `[]` as a declaration of nothing, which `normalize_claims`
        #: refuses outright. The binding's own `release_claims` is `[]` because
        #: `ClaimSelection.claims` is an empty tuple there. Comparing them
        #: without this branch would refuse every pre-F1 lock; collapsing the
        #: two in `_comparable` instead would let a real `[]` onto a run.
        if run_key == release_verify.RUN_CLAIMS_KEY and historical:
            if run.get(run_key) is not None:
                problems.append(
                    f"pipeline-run {uid} evaluated the historical fixed set and "
                    f"records {run_key} {run.get(run_key)!r}. A historical run "
                    f"records null, never an empty list: absent means 'this plan "
                    f"predates claims, run all four' and empty means 'this plan "
                    f"declares nothing', which no reader accepts.")
            continue
        if _comparable(run.get(run_key)) != _comparable(binding.get(binding_key)):
            problems.append(
                f"pipeline-run {uid} records {run_key} {run.get(run_key)!r} and "
                f"its policy binding says {binding.get(binding_key)!r}. One run, "
                f"two answers about what this release owes.")
    return problems


def _comparable(value):
    """Compare list-ish values by their rendered items, scalars by value."""
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value)
    return value


def check_release_entry_policy_binding(entry: dict, run: dict) -> list:
    """A `type: release` entry is verified BY COMPARISON with its run, never alone.

    The entry is a projection of the run's bound policy (ruling 3): it carries
    the snapshot keys, the binding and the digest, but NOT the
    declaration_digest and release_plan_uid the digest was computed from. It is
    therefore unverifiable standalone BY DESIGN, and asking the run reader to
    judge it yields a wrong answer rather than no answer.

    This adds no third interpretation. Every authentication judgement is
    delegated verbatim to `check_run_policy_binding(run)` — the canonical
    reader — and the entry half is byte equality against the run's own values.
    Equality is not interpretation: no digest is recomputed here, no selection
    is made, and nothing decides what the release owes.

    OWED WIRING: this ships with no production caller. Step 7 (fire, promote,
    shadow ship, Rule 10/10a) is the door that reads a `type: release` record
    and is where this gets called. Recorded here rather than left silent,
    because a declared primitive with no caller is this studio's most
    predictive defect shape and the way it stays honest is to say so.
    """
    from lib import release_verify  # noqa: PLC0415 — one policy definition

    if not isinstance(entry, dict) or not isinstance(run, dict):
        return [f"a release entry and its run must both be mappings, got "
                f"{type(entry).__name__} and {type(run).__name__}"]

    problems = list(check_run_policy_binding(run))
    if problems:
        return problems

    named = str(entry.get("release_pipeline_run_uid") or "").strip()
    if named != str(run.get("uid") or "").strip():
        return [f"release entry {entry.get('uid')} names run {named!r} but was "
                f"checked against {str(run.get('uid') or '')!r}. A projection is "
                f"only meaningful against the record it projects."]

    for key in (*release_verify.RUN_SNAPSHOT_KEYS, RUN_POLICY_BINDING_KEY,
                RUN_POLICY_BINDING_DIGEST_KEY):
        if _comparable(entry.get(key)) != _comparable(run.get(key)):
            problems.append(
                f"release entry {entry.get('uid')} records {key} "
                f"{entry.get(key)!r} and its run {run.get('uid')} says "
                f"{run.get(key)!r}. The entry is a projection of the run's "
                f"bound policy; one release, two answers.")
    return problems


def check_locked_plan_run_agreement(plan: dict, resolve: Optional[Callable] = None) -> list:
    """F1 §1 / ruling 3 — a locked plan's DECLARATION may not move after ignition.

    The lock froze `release_claims` and `rehearsal_return_mode` onto the
    pipeline-run under the same key names. This asks one question: does the
    plan still declare what its own run records?

    Both sides are read through `release_verify.declared_policy`, which is the
    single reader of that pair. This function therefore compares two readings
    produced by one interpreter — it does not re-parse claims, does not restate
    the absent-vs-null rule, and does not decide what the release owes.

    Deliberately NOT compared: the evaluated fields
    (`selected_instruments`, `first_run`, `unqualified_instruments`). Those move
    legitimately as the qualification ledger admits contracts, and holding them
    byte-equal across time is exactly the false-tamper accusation S3-4 records.
    The declaration is the owner's choice; the evaluation is a derived fact.

    Silent when: the plan is not locked, names no run, the run cannot be
    resolved, or no resolver was injected. An unresolvable run is `check_run_*`'s
    subject, not this one's, and a caller with no resolver has not asked a
    question this function can answer.
    """
    from lib import release_verify  # noqa: PLC0415 — one policy definition

    problems: list = []
    if not _is_locked(plan):
        return problems
    run_uid = str(plan.get("release_pipeline_run_uid") or "").strip()
    if not run_uid or resolve is None:
        return problems
    run = resolve(run_uid)
    if not isinstance(run, dict) or not run:
        return problems

    try:
        plan_declared = release_verify.declared_policy(plan)
        run_declared = release_verify.declared_policy(run)
    except release_verify.VerifyRefusal:
        #: A malformed declaration is check_plan_claims's subject and it has
        #: already reported above. Saying it twice in different words is how
        #: two readers start disagreeing about one fact.
        return problems

    if plan_declared == run_declared:
        return problems

    plan_claims, plan_mode = plan_declared
    run_claims, run_mode = run_declared
    if plan_claims != run_claims:
        problems.append(
            f"locked release-plan {plan.get('uid')} declares release_claims "
            f"{list(plan_claims) if plan_claims is not None else None} but the "
            f"run its own lock wrote, pipeline-run {run_uid}, records "
            f"{list(run_claims) if run_claims is not None else None}. The "
            f"ignition froze the declaration (§1; ruling 3): the plan may not "
            f"be re-tiered after the fact. Restore the plan to its run, or run "
            f"a new ignition."
        )
    if plan_mode != run_mode:
        problems.append(
            f"locked release-plan {plan.get('uid')} declares "
            f"rehearsal_return_mode {plan_mode!r} but pipeline-run {run_uid} "
            f"records {run_mode!r}. The ignition froze the declaration (§1; "
            f"ruling 3)."
        )
    return problems


def check_release_plan(plan: dict, resolve: Optional[Callable] = None) -> list:
    """Is this release-plan's authority real?

    `resolve(uid) -> entry|None` is injected so the legacy branch can check a
    basis_spec without this module owning a vault reader. A caller that does not
    supply one is not asking for the legacy check to be skipped — a legacy plan
    with no resolver reports that it could not be verified.
    """
    problems: list = []
    if str(plan.get("type") or "") != "release-plan":
        problems.append(f"{plan.get('uid')} is type {plan.get('type')!r}, not a release-plan")
        return problems

    #: F1 §1 — BEFORE the locked early-return, and that placement is the rule
    #: rather than a detail. Ruling 4 refuses a present malformed declaration
    #: "at every status", and everything below this line is gated on the plan
    #: already being locked, so a claims check placed one line lower would be
    #: silent on exactly the plans that are still being authored.
    problems.extend(check_plan_claims(plan))

    if not _is_locked(plan):
        # Only locked plans make claims worth checking. An in-flight plan is
        # allowed to be incomplete; that is what `specify` means.
        return problems

    #: F1 §1 / ruling 3 — the ignition freezes the declaration onto the run, and
    #: every post-lock reader of the RUN is held to that snapshot. Nothing held
    #: the PLAN to it, so after the ignition two records answered "what does
    #: this release owe" and only one was bound to the answer the ignition
    #: computed: a completed release could be re-tiered by editing the plan.
    #:
    #: Compared through `declared_policy`, the ONE reader of "what does this
    #: record declare", so this is not a third interpretation of the claim
    #: vocabulary competing with selection_for_plan/selection_for_run. Only the
    #: DECLARATION is compared — the owner's choice, which is frozen. The
    #: evaluated fields (selected_instruments, first_run, ...) legitimately move
    #: as the ledger qualifies contracts, and comparing those is the
    #: false-accusation shape recorded in S3-4.
    problems.extend(check_locked_plan_run_agreement(plan, resolve))

    if in_fan_in_era(plan.get("release_version")):
        for field in FAN_IN_FIELDS:
            value = plan.get(field)
            if not value:
                problems.append(
                    f"locked v1.87+ plan {plan.get('uid')} carries no {field}; its "
                    "ignition authority is the ordered receipt-bound fan-in the "
                    "release lock writes, so a plan missing it is locked over nothing"
                )
        return problems

    basis = plan.get("basis_spec")
    if not basis:
        problems.append(
            f"pre-v1.87 plan {plan.get('uid')} carries neither basis_spec nor "
            "fan-in, so nothing grounds it"
        )
        return problems
    if resolve is None:
        problems.append(
            f"plan {plan.get('uid')} carries legacy basis_spec {basis} but no "
            "resolver was supplied, so its lock state could not be verified"
        )
        return problems
    spec = resolve(str(basis)) or {}
    if str(spec.get("type") or "") != "design-spec":
        problems.append(
            f"basis_spec {basis} is type {spec.get('type')!r}, not a design-spec")
    elif not _is_locked(spec):
        problems.append(f"basis_spec {basis} is not locked")
    return problems


def check_build_derivation(build: dict, plan: dict,
                           resolve: Optional[Callable] = None) -> list:
    """May this release-engineering build derive from this release-plan?

    The v1.87 branch and the legacy branch are selected by the PLAN's era, not
    by whichever one happens to pass. Falling back to legacy when the fan-in
    check fails would make compatibility an escape hatch: a new plan with no
    fan-in would qualify through a rule written for plans that predate fan-in.
    """
    problems: list = []
    derived = [str(u) for u in (build.get("derived_from") or [])]
    if not derived:
        problems.append(f"build {build.get('uid')} has empty derived_from")

    if not _is_locked(plan):
        problems.append(
            f"release-plan {plan.get('uid')} is status {plan.get('status')!r}, not "
            "locked; a build cannot derive authority from a plan that can still change"
        )

    build_version = parse_version(build.get("build_version"))
    plan_version = parse_version(plan.get("release_version"))
    if not build_version or build_version != plan_version:
        problems.append(
            f"build_version {build.get('build_version')!r} does not match plan "
            f"release_version {plan.get('release_version')!r}"
        )

    if in_fan_in_era(plan.get("release_version")):
        if str(plan.get("uid")) not in derived:
            problems.append(
                f"build {build.get('uid')} does not name its release-plan "
                f"{plan.get('uid')} in derived_from; for v1.87+ the plan IS the "
                "derivation, because its fan-in is what binds the done specs"
            )
        if not plan.get("dev_spec_uids") or not plan.get("fan_in_digest"):
            problems.append(
                f"release-plan {plan.get('uid')} has no verified fan-in "
                "(dev_spec_uids + fan_in_digest), so there is no locked-spec "
                "authority for this build to inherit"
            )
        return problems

    streams = {str(u) for u in (plan.get("streams") or [])}
    member_of = {str(u) for u in (build.get("member_of") or [])}
    if not streams & member_of:
        problems.append(
            f"no project-scope overlap: build {build.get('uid')} member_of "
            f"{sorted(member_of)} shares nothing with plan streams {sorted(streams)}, "
            "so this build was authored outside the plan it claims"
        )

    basis = str(plan.get("basis_spec") or "")
    if not basis:
        problems.append(
            f"legacy plan {plan.get('uid')} carries no basis_spec to derive from")
        return problems
    if basis not in derived:
        problems.append(
            f"build {build.get('uid')} does not include the plan's basis_spec "
            f"{basis} in derived_from")
    spec = (resolve(basis) if resolve else None) or {}
    if not spec:
        problems.append(f"basis_spec {basis} did not resolve")
    elif str(spec.get("type") or "") != "design-spec" or not _is_locked(spec):
        problems.append(f"basis_spec {basis} is not a locked design-spec")
    return problems


def _load_entries(vault, wanted_type: str) -> list:
    """Every governed instance of one type, with frontmatter, from the index.

    Reads through the same index surfaces every other check-family uses, so a
    UID this cannot see is a UID the rest of the validator cannot see either.
    """
    from pathlib import Path  # noqa: PLC0415

    from lib import index_surfaces  # noqa: PLC0415

    vault = Path(vault)
    out = []
    for record in index_surfaces.load_index_records(vault, include_archive=False):
        if record.get("type") != wanted_type:
            continue
        uid = str(record.get("uid") or "")
        path = _instance_path(vault, uid)
        if path is None:
            continue
        fm = _read_frontmatter(path)
        if fm:
            out.append((uid, fm))
    return out


def _instance_path(vault, uid: str):
    """The file carrying `uid`: the governed resolver first, across every governed home, then the bare name in the five
    homes as before.

    v1.106 item 7, slice 3 (task f01566e2bc2a): `tropo-check-one` skipped the release-plan checks for a titled,
    slug-named plan, and said nothing. The resolver comes FIRST so that two files claiming the uid, a bare one and a
    slug-named twin, or one in each of two homes, are seen as two: a bare name tried first would pick the bare file and
    never notice (Argus's hold on `b92ab58e84`). Two files are not chosen (None): a check is never run on a file this
    lookup had to guess at, and the validator's index-union check names the pair. The bare names stay the fallback,
    which also covers the two homes the resolver does not know (`capsules`, `tools`) and a hand-written file whose
    header names no uid."""
    from pathlib import Path  # noqa: PLC0415

    from lib import governed_path  # noqa: PLC0415

    root = Path(vault).resolve()
    try:
        found = governed_path.resolve_governed_path(str(uid), root)
    except governed_path.AmbiguousGovernedPath:
        return None
    except (governed_path.UnsafeGovernedPath, governed_path.FrontmatterTooLong):
        found = None
    if found is not None:
        return Path(vault) / found.relative_to(root)
    for folder in ("files", "capsules", "playbooks", "skills", "tools"):
        candidate = Path(vault) / "vault" / folder / f"{uid}.md"
        if candidate.is_file():
            return candidate
    return None


def _read_frontmatter(path) -> dict:
    import yaml  # noqa: PLC0415

    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    try:
        loaded = yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def run_all_release_plan_checks(vault) -> tuple:
    """check-one / validator entry point for `type: release-plan`.

    Registered in the production dispatcher so `tropo-check-one.py <plan-uid>`
    actually runs C1. Before this, the predicate existed and only its own tests
    called it, which is a rule that cannot refuse anything (Argus, evt 110).
    """
    entries = _load_entries(vault, "release-plan")
    resolver = _vault_resolver(vault)
    findings = []
    for uid, fm in entries:
        fm = dict(fm)
        fm.setdefault("uid", uid)
        fm.setdefault("type", "release-plan")
        for problem in check_release_plan(fm, resolve=resolver):
            findings.append(f"[FAIL] {uid} (release-plan): {problem}")
    return findings, len(entries), len(findings)


def run_all_build_checks(vault) -> tuple:
    """check-one / validator entry point for `type: build` (C2).

    A build is only judged when its release-plan can be identified: derivation
    is a claim ABOUT a plan, and a build naming none is a different finding that
    build.capsule's own family owns.
    """
    entries = _load_entries(vault, "build")
    plans = {uid: fm for uid, fm in _load_entries(vault, "release-plan")}
    resolver = _vault_resolver(vault)
    findings = []
    checked = 0
    for uid, fm in entries:
        fm = dict(fm)
        fm.setdefault("uid", uid)
        plan = _plan_for_build(fm, plans)
        if plan is None:
            continue
        checked += 1
        for problem in check_build_derivation(fm, plan, resolve=resolver):
            findings.append(f"[FAIL] {uid} (build): {problem}")
    return findings, checked, len(findings)


def _run_journal_rows(vault, run: dict) -> Optional[list]:
    """A run's own journal rows, or None when the journal is not beside this
    vault (a shipped box validating its entry)."""
    import json  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    folder = str((run or {}).get("run_folder") or "").strip()
    if not folder:
        return None
    journal = Path(vault) / folder / "run.jsonl"
    if not journal.is_file():
        return None
    rows = []
    for line in journal.read_text(encoding="utf-8", errors="replace").splitlines():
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


def _run_receipts(vault, run: dict) -> Optional[list]:
    """The release-verification receipts in a run's own journal, or None when
    the journal is not beside this vault."""
    from lib import release_verify  # noqa: PLC0415

    rows = _run_journal_rows(vault, run)
    if rows is None:
        return None
    return [row.get("data") or {} for row in rows
            if str((row.get("data") or {}).get("receipt_kind") or "") == release_verify.RECEIPT_KIND]


#: A release whose fire is behind it. Rule 10a's finding on one of these is
#: recorded as a WARN: the harm a refusal exists to prevent has either happened
#: or not, and a validator that turns seven shipped records INVALID the day the
#: rule gains a reader is the "compiler for a language nobody writes" Mike
#: ruled against (f015eb797361). A release still ahead of its fire FAILs.
_SHIPPED_STATUSES = frozenset({"shipped", "published", "archived", "superseded"})


def run_all_release_checks(vault, only=None) -> tuple:
    """check-one / validator entry point for `type: release` — Rule 10a with a caller.

    `only`: an optional set of release uids to examine (check-one's single-entry
    path passes the one it was asked about); the highest shipped version is still
    read across EVERY entry, so a narrowed pass judges staleness the same way.

    F1 step 7. `check_rule_10` shipped with the capsule saying "Enforced by
    check_rule_10" and nothing in production calling it: a rule with no reader.
    This reads every fan-in-era release entry, resolves its run through the
    same resolver the plan checks use, takes the receipts AND the frozen digest
    from the run's own journal, and asks Rule 10a against the selection the
    entry's bound policy names.

    Three shapes, three answers (sa.skeptic record 152 measured the first two
    on the real studio before this caller ever ran there):
      · the entry names no run at all — an entry-intrinsic defect, reported by
        the rule itself, never hidden behind "unverified";
      · the run or its journal is not beside this vault (a shipped box
        validating its own entry) — a WARN naming what could not be read, never
        a FAIL invented over an absent journal (warn-safe, deb77758);
      · everything resolves — the rule's answer, as a FAIL for a release still
        ahead of its fire and a WARN for one already shipped.
    """
    from lib import release_package  # noqa: PLC0415

    entries = _load_entries(vault, "release")
    resolver = _vault_resolver(vault)
    findings: list = []
    checked = 0
    #: The highest version that has actually shipped. A release still marked
    #: pre-ship BELOW it was overtaken (v1.94's entry read `pre-ship` after
    #: v1.96 shipped): its status is stale, not its evidence pending, and Mike's
    #: standing rule for settled history is warn and flip, never agonize
    #: (f015794903b2).
    shipped_versions = [parse_version(fm.get("release_version")) for _uid, fm in entries
                        if str(fm.get("status") or "").strip().lower() in _SHIPPED_STATUSES]
    shipped_versions = [v for v in shipped_versions if v]
    highest_shipped = max(shipped_versions) if shipped_versions else None
    wanted = {str(u) for u in only} if only is not None else None
    for uid, fm in entries:
        if wanted is not None and str(uid) not in wanted:
            continue
        fm = dict(fm)
        fm.setdefault("uid", uid)
        fm.setdefault("type", "release")
        if not in_fan_in_era(fm.get("release_version")):
            continue
        status = str(fm.get("status") or "").strip().lower()
        if status in ("archived", "superseded"):
            continue
        checked += 1
        version = parse_version(fm.get("release_version"))
        if status in _SHIPPED_STATUSES:
            severity, shipped_note = "[WARN]", " (shipped before this rule had a reader; recorded, not refused)"
        elif highest_shipped and version and version < highest_shipped:
            severity, shipped_note = "[WARN]", (
                " (a later release has shipped; this entry's status %r is stale — flip it, "
                "the evidence question is settled history)" % status)
        else:
            severity, shipped_note = "[FAIL]", ""
        run_uid = str(fm.get("release_pipeline_run_uid") or "").strip()
        if not run_uid:
            # The rule's own entry-intrinsic answer, with no journal needed.
            for problem in check_rule_10(fm, []):
                findings.append(f"{severity} {uid} (release): {problem}{shipped_note}")
            continue
        run = resolver(run_uid)
        run = dict(run, uid=run_uid) if isinstance(run, dict) and run else None
        # Argus, step 7 Q2: "malformed entry/binding shape still reports its real
        # defect". The projection is read (and, with the run entry in hand,
        # authenticated against it) BEFORE the journal is looked for, so an
        # absent journal's WARN never hides a tampered or unreadable binding.
        selection, projection_problems = release_entry_selection(fm, run)
        if projection_problems:
            for problem in projection_problems:
                findings.append(f"{severity} {uid} (release): {problem}{shipped_note}")
            continue
        rows = _run_journal_rows(vault, run) if run else None
        if rows is None:
            findings.append(
                f"[WARN] {uid} (release): Rule 10a unverified against its run — "
                f"{'run ' + run_uid + ' does not resolve' if not run else 'its journal is not beside this vault'}; "
                f"the entry's bound policy is read as written")
            continue
        try:
            frozen = release_package.active_frozen_payload(rows, run_uid) or {}
        except release_package.PackageRefusal as exc:
            findings.append(f"{severity} {uid} (release): {exc}{shipped_note}")
            continue
        if not frozen:
            # Argus (step 7 retest): a run with no package_frozen is AHEAD OF ITS
            # FREEZE. Pre-ship that is an in-progress release — PENDING, neither
            # verified nor refused (no circular validator gate: the freeze's own
            # full-validator has not run yet) — and its receipts are not judged
            # against a digest nothing froze. A shipped claim needs frozen proof,
            # and an overtaken entry is stale; both keep the settled-history
            # warning treatment, never a zero-finding "verified".
            if severity == "[WARN]":
                findings.append(
                    f"[WARN] {uid} (release): run {run_uid} has no package_frozen, so this "
                    f"release's receipts have no frozen bytes to be about{shipped_note}")
            else:
                findings.append(
                    f"[INFO] {uid} (release): Rule 10a pending — run {run_uid} has no "
                    f"package_frozen yet; this release is ahead of its freeze, so its receipts "
                    f"are not judged (not verified, not refused)")
            continue
        digest = str(fm.get("package_sha256") or frozen.get("package_sha256") or "")
        # Bind to the frozen bytes before resolving, exactly as both doors do:
        # the resolver refuses on any receipt whose digest differs, which is
        # right for one candidate and fatal once a candidate was invalidated and
        # rebuilt — the retired candidate's receipts stay in the append-only
        # journal forever (the freeze tool's own note on run 7ee91e0b).
        receipts = [row.get("data") or {} for row in rows
                    if str((row.get("data") or {}).get("receipt_kind") or "")
                    == "release-verification-receipt"
                    and (not digest or str((row.get("data") or {}).get("candidate_sha256") or "") == digest)]
        # Argus, step 7 Q2: with the run in hand, "two coherently edited mutable
        # records are not the whole proof". The append-only journal is the third
        # witness, asked through the doors' own reader — gated on the entry
        # projecting a claimed policy at all; a pre-F1 or historical entry keeps
        # the fixed four and this says nothing about it.
        if selection is not None and not selection.historical:
            for problem in _journal_backs_the_projection(fm, run, rows, frozen, resolver):
                findings.append(f"{severity} {uid} (release): {problem}{shipped_note}")
        for problem in check_rule_10(fm, receipts, run=run, package_sha256=digest):
            findings.append(f"{severity} {uid} (release): {problem}{shipped_note}")
    #: A pending line is a state, not a defect: check-one counts only [FAIL] and
    #: [ERROR], the validator counts [WARN] as warnings, and neither counts [INFO].
    defects = sum(1 for line in findings if not line.startswith("[INFO]"))
    return findings, checked, defects


def _journal_backs_the_projection(entry: dict, run: dict, rows: list, frozen: dict, resolver) -> list:
    """Argus's step 7 Q2 cross-check: the run's append-only journal must back
    what the entry projects and what the freeze recorded.

    `release_entry_selection` has already compared the entry to the run ENTRY;
    both are mutable frontmatter, and two coherently edited records agree with
    each other. So the journal is asked next, through `bound_policy` — the
    reader both doors use — with the activation the release entry names
    (`release_activation_uid`, as v1.90's b04b6621 does) and the pipeline the
    activation entry or the journal's own `run_created` row declares, never the
    run entry's mutable field alone (correction 1). DRIFTED is reported in the
    reader's words; UNVERIFIABLE or ABSENT under a claimed projection means
    nothing append-only agrees with the two records that agree with each
    other. Then the active freeze, if there is one, must carry this run's bound
    policy under this journal's binding: the same `frozen_policy_refusal` the
    freeze's retry pass and the fire ask, so the validator cannot pass a freeze
    the doors would refuse.
    """
    from lib import release_applicability  # noqa: PLC0415
    from lib import release_package  # noqa: PLC0415

    run_uid = str(run.get("uid") or "")
    activation_uid = str(entry.get("release_activation_uid") or run.get("activation_uid") or "").strip()
    activation = resolver(activation_uid) if activation_uid else None
    declared = release_applicability.declared_pipeline_uid(
        activation if isinstance(activation, dict) else None, rows)
    context = release_applicability.bound_policy(
        rows, run, activation_uid=activation_uid, run_uid=run_uid,
        release_root_uid=release_package.RELEASE_PIPELINE_UID,
        recovery=release_applicability.drift_recovery(run),
        declared_pipeline_uid=declared or None)
    problems: list = []
    if context.status == release_applicability.CONTEXT_DRIFTED:
        problems.append(f"the run's bound claim policy has drifted — {context.reason}")
    elif context.status != release_applicability.CONTEXT_VERIFIED:
        problems.append(
            f"release {entry.get('uid')} projects a bound claim policy, but run {run_uid}'s journal "
            f"does not verify one ({context.status}: {context.reason or 'no binding row'}); the entry "
            f"and the run entry agree with each other and nothing append-only agrees with them")
    if problems or not frozen:
        return problems
    selection, _ = release_entry_selection(entry, run)
    refusal = release_applicability.frozen_policy_refusal(
        frozen, bound_mapping=release_applicability.bound_policy_mapping(run),
        binding_sha=release_applicability.bound_binding_sha(rows), selection=selection,
        supersede=release_applicability.supersede_command(
            str(run.get("run_folder") or run_uid), str(frozen.get("package_sha256") or "")))
    if refusal:
        problems.append(refusal)
    return problems


def _plan_for_build(build: dict, plans: dict) -> Optional[dict]:
    derived = {str(u) for u in (build.get("derived_from") or [])}
    for uid, fm in plans.items():
        if uid in derived:
            return dict(fm, uid=uid)
    version = parse_version(build.get("build_version"))
    if not version:
        return None
    for uid, fm in plans.items():
        if parse_version(fm.get("release_version")) == version:
            return dict(fm, uid=uid)
    return None


def _vault_resolver(vault) -> Callable:
    def resolve(uid: str):
        path = _instance_path(vault, str(uid))
        return _read_frontmatter(path) if path else None
    return resolve


def release_entry_selection(release: dict, run: Optional[dict] = None) -> tuple:
    """The selected/excluded sets a `type: release` entry's bound policy names.

    F1 step 7. `(selection | None, problems)`. The entry carries a PROJECTION of
    its run's bound policy (ruling 3: `policy_binding`, the snapshot keys, the
    digest). With the run in hand the projection is authenticated by comparison
    (`check_release_entry_policy_binding`, whose only production caller was the
    lock's own self-check until now); without it, the projection is read as
    written and the caller is told so. An entry with no `policy_binding` at all
    is a pre-F1 or historical release: `(None, [])`, the fixed four.
    """
    from lib import release_verify  # noqa: PLC0415

    binding = release.get(RUN_POLICY_BINDING_KEY)
    if binding is None:
        return None, []
    if not isinstance(binding, dict):
        # Argus (step 7 retest): a non-dict binding is a defect, not an absence.
        return None, [f"release {release.get('uid')} carries a policy_binding that is not a "
                      f"mapping ({type(binding).__name__}); a projection that cannot be read is "
                      f"a defect in the entry, never a pre-F1 release"]
    problems: list = []
    if isinstance(run, dict) and run:
        problems.extend(check_release_entry_policy_binding(release, run))
        if problems:
            return None, problems
    try:
        return release_verify.selection_from_verified_binding(binding), []
    except release_verify.VerifyRefusal as exc:
        return None, [f"release {release.get('uid')} carries a policy_binding that cannot "
                      f"be read as a selection: {exc}"]


def check_rule_10(release: dict, receipts: Iterable[dict], *, run: Optional[dict] = None,
                  package_sha256: Optional[str] = None) -> list:
    """The selected live Verify receipts over one frozen package, for v1.87+ (Rule 10a).

    Delegates the counting to `lib.release_verify`, which is the same code the
    publish gate calls. A second implementation here would be a second opinion,
    and the whole point of Rule 10 naming the live instruments is that there is
    one. Since F1 step 7 the set counted is the one the release's bound claim
    policy selected — read from the entry's own projection, authenticated
    against the run when the caller can supply it — with one disclosure row
    required per excluded instrument; a release whose entry carries no policy
    binding keeps the fixed four.

    `package_sha256` is the frozen digest as the CALLER read it from the run's
    journal (`active_frozen_payload`), used when the entry carries none: the
    release entries this studio has actually written since v1.90 name no
    `package_sha256` at all (sa.skeptic record 152 measured seven of nine),
    so a rule that read the digest from the entry alone judged a shape the
    writer never produced.
    """
    problems: list = []
    if not in_fan_in_era(release.get("release_version")):
        # Historical releases are judged by the contract that existed when they
        # shipped. Retro-applying a gate they could not have satisfied would
        # invalidate the archive rather than describe it.
        return problems

    digest = str(release.get("package_sha256") or package_sha256 or "")
    run_uid = str(release.get("release_pipeline_run_uid") or "")
    if not digest:
        problems.append(
            f"release {release.get('uid')} names no package_sha256, so there is "
            "no frozen artefact for the receipts to be about")
    if not run_uid:
        problems.append(
            f"release {release.get('uid')} names no release_pipeline_run_uid, so "
            "receipts cannot be tied to the run that produced them")
    if problems:
        return problems

    from lib import release_applicability  # noqa: PLC0415
    from lib import release_verify  # noqa: PLC0415

    selection, selection_problems = release_entry_selection(release, run)
    if selection_problems:
        return selection_problems
    try:
        release_verify.assert_ready_to_publish(
            list(receipts), run_uid, digest,
            **release_applicability.selection_gate_kwargs(selection))
    except release_verify.VerifyRefusal as refusal:
        problems.append(str(refusal))
    except Exception as unexpected:  # malformed receipt shapes surface here
        problems.append(f"receipt set could not be validated: {unexpected}")
    return problems
