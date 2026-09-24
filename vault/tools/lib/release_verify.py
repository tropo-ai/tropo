"""AC7: four instruments, one package digest, each run exactly once.

Verify's claim is narrow and total: the full validator, the release harness,
the external test and the cold stranger walk each ran once, against the bytes
that are about to ship, and each said pass. This module owns the vocabulary
that claim is made in. It contains no network, no agent dispatch, and no
knowledge of how any instrument actually executes.

A148's Q3 answer shapes the whole file: ONE canonical receipt for all four
instruments, machine or human, distinguished by an `execution_mode` field
rather than by having two receipt types. The alternative -- reusing the AC6
`leg-attestation` type for the human instruments -- would have given the
Studio two vocabularies for "this happened", and every later reader would have
had to know which one to consult. `execution_mode` keeps the difference where
it belongs: in a field, not in a schema.

The engine never synthesizes these. It runs machine instruments and consumes
evidence for human and agent ones; Mike activates agents and human walks stay
human. What the run records is that the instrument happened and which package
it tested.

F1 §1's per-instrument execution-mode rule is OPT-IN through `required=` and
that is a seam, not an oversight: it goes live the moment S6's freeze
(the freeze door, :236, deleted with the old release path f015578a82ba), S7's fire (tropo-publish-release.py
:1760) and Rule 10 (lib/release_capsule_contract.py:368) pass the claim-tiered
selection, and the default cannot be flipped from inside this step because two
pre-F1 suites outside F1's committed_substrate —
tests/test_ac07_verify_receipt_vocabulary.py and
tests/test_single_receipt_shape_v191.py — build placeholder receipts at
`execution_mode: machine` that a flipped default would refuse. See
`validate_receipt` for the measured fixture count and
`ReceiptParity.test_the_mode_rule_is_opt_in_and_that_is_a_disclosed_gap` for
the pin that keeps the gap disclosed until one of those two lands.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from collections.abc import Mapping
from typing import Iterable, Optional

from lib.governed_path import is_governed_uid_shape

#: The fixed four. Not configurable: AC7 counts instruments, and a vocabulary
#: a caller can extend is a vocabulary that cannot be counted against.
INSTRUMENTS = ("full-validator", "release-harness", "external-test", "cold-walk")

#: Which WorkflowNode declares each instrument, so a receipt can be tied back
#: to the graph position that was supposed to produce it.
INSTRUMENT_NODES = {
    "full-validator": "4262d5fa",
    "release-harness": "a0f2bea8",
    "external-test": "bc6b17ec",
    "cold-walk": "c6b61fb9",
}

#: v1.91 S2 (3fb41c99), Argus A155's ruling part 5: ONE instrument
#: vocabulary. The freeze door (since deleted, f015578a82ba) kept its own step-uid-keyed
#: dict with DIFFERENT NAMES for the same four instruments (e.g.
#: "full-release-validation" here spelled "full-validator") -- a
#: sibling-drift pair, not two designs. Derived, not hand-duplicated, so the
#: two can never drift again.
NODE_INSTRUMENTS = {node_uid: name for name, node_uid in INSTRUMENT_NODES.items()}

RECEIPT_KIND = "release-verification-receipt"

#: Every receipt binds all of these. A receipt missing any one of them cannot
#: answer the question Publish asks -- "did THIS instrument pass against THESE
#: bytes on THIS run" -- and a receipt that cannot answer that is not evidence.
#:
#: v1.91 S2 (3fb41c99), Argus A155's ruling: `candidate_sha256`, not
#: `package_sha256`. A receipt is written at VERIFY time, before a freeze can
#: exist -- binding it to a package identity that does not exist yet is the
#: ordering defect this spec removes. No guarantee is lost: the freeze gate
#: re-hashes the candidate on disk and requires every receipt to bind THAT
#: hash before it will freeze, so the evidence-to-freeze weld is enforced at
#: freeze, where it can be true, and package_sha256 == candidate_sha256 the
#: instant a freeze happens (freezing does not change the bytes).
RECEIPT_FIELDS = (
    "receipt_kind",
    "instrument",
    "release_run_uid",
    "candidate_sha256",
    "verdict",
    "executor_or_attester",
    "execution_mode",
    "evidence_ref",
    "started_at",
    "completed_at",
)

EXECUTION_MODES = ("machine", "human", "agent")

#: F1 §2 — the two kinds of `skipped`, which readers must never conflate.
#:
#:   claim-policy  NOT APPLICABLE. No declared claim requires this instrument
#:                 and its contract is first-run qualified. Nobody excused
#:                 anything; the release simply does not make the claim this
#:                 instrument evidences.
#:   (absent)      EXCUSED / NOT VERIFIED. The pre-F1 path: a SELECTED
#:                 instrument that Mike elected not to run. Its verdict on
#:                 these bytes is unknown and the release proceeds on his word.
#:
#: Same verdict, opposite meanings. Collapsing them would let "we didn't need
#: to" and "we chose not to look" print as one line, and the second is the one
#: that has to stay uncomfortable.
SKIP_BASIS_CLAIM_POLICY = "claim-policy"
SKIP_BASES = (SKIP_BASIS_CLAIM_POLICY,)
#: "skipped" is the founder's recorded excusal, never an instrument's verdict.
#: It is legal only when the receipt names `authorized_by`; it satisfies AC7's
#: count; and every reader that resolves a receipt set prints it loudly (see
#: `excusal_lines`). Before 2026-09-09 the runtime had an authorized-skip path
#: and this resolver had no notion of it, so a skip the founder authorized was
#: refused at the freeze and again at the fire — one fact, three readers, one
#: of them updated. Mike, 2026-09-09: "We need that flexibility. I like the
#: warn loudly and document as part of the process. I should be warned."
VERDICTS = ("pass", "fail", "skipped")

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class VerifyRefusal(Exception):
    """The receipt set does not prove what AC7 claims, so Publish must not run.

    Fail-closed with the harm named (deb77758): publication is the one act
    this system cannot take back. A missing, failing, duplicated or
    wrong-digest receipt means some instrument's verdict on the shipping bytes
    is unknown, and an unproved yes is a no when the consequence leaves the
    building.
    """


@dataclass(frozen=True)
class Receipt:
    instrument: str
    release_run_uid: str
    candidate_sha256: str
    verdict: str
    executor_or_attester: str
    execution_mode: str
    evidence_ref: str
    started_at: str
    completed_at: str
    #: Only ever set on a `skipped` receipt: who excused the instrument.
    authorized_by: str = ""
    #: F1 §2, only ever set on a claim-policy skip. Optional and outside
    #: RECEIPT_FIELDS' closed schema, the same additive shape
    #: supersedes_duplicate_receipt already uses on the duplicate axis.
    skip_basis: str = ""
    policy_plan_ref: str = ""
    policy_version: str = ""
    #: F1 §1/§3, only ever set on a claim-policy skip: WHICH instrument contract
    #: version had earned first-run qualification when this exclusion was
    #: derived. `policy_version` above is the CLAIM policy's version and moves
    #: for a different reason; the two were one field's worth of information
    #: short, and the gap was measurable — a release-harness exclusion derived
    #: while the contract was `f1-three-agent.1` reads identically to one
    #: derived under a strengthened `.2`, so §3's "A material scenario
    #: strengthening resets qualification for that version" was invisible to
    #: every reader at fire. `resolve_receipt_set` compares it to the live
    #: contract; `policy_binding` carries the same map into the freeze.
    excluded_contract_version: str = ""
    #: F1 §3/§5, additive and optional exactly like skip_basis above: WHICH
    #: version of an instrument's scenario contract this execution satisfied.
    #: A receipt that names no version describes the contract that was current
    #: when it was written, which is why every pre-F1 receipt can leave this
    #: empty and still mean something precise (see SUPERSEDED_CONTRACT_VERSIONS).
    scenario_version: str = ""

    @property
    def is_policy_excluded(self) -> bool:
        return self.verdict == "skipped" and self.skip_basis == SKIP_BASIS_CLAIM_POLICY

    @property
    def is_explicitly_excused(self) -> bool:
        return self.verdict == "skipped" and not self.skip_basis

    def as_dict(self) -> dict:
        out = {
            "receipt_kind": RECEIPT_KIND,
            "instrument": self.instrument,
            "release_run_uid": self.release_run_uid,
            "candidate_sha256": self.candidate_sha256,
            "verdict": self.verdict,
            "executor_or_attester": self.executor_or_attester,
            "execution_mode": self.execution_mode,
            "evidence_ref": self.evidence_ref,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }
        if self.authorized_by:
            out["authorized_by"] = self.authorized_by
        if self.skip_basis:
            out["skip_basis"] = self.skip_basis
            out["policy_plan_ref"] = self.policy_plan_ref
            out["policy_version"] = self.policy_version
            if self.excluded_contract_version:
                out["excluded_contract_version"] = self.excluded_contract_version
        if self.scenario_version:
            out["scenario_version"] = self.scenario_version
        return out


def validate_receipt(raw: dict, *, enforce_execution_mode: bool = False) -> Receipt:
    """Parse one receipt or refuse, naming what is wrong with it.

    Deliberately strict about shape before it is strict about content: a
    receipt with a missing field is refused rather than defaulted, because a
    default here would invent a verdict nobody gave.

    `enforce_execution_mode` applies F1 §1's per-instrument mode constraint
    (REQUIRED_EXECUTION_MODES) to a PASSING receipt. It does NOT check who the
    receipt names as its attester, and the note beside REQUIRED_EXECUTION_MODES
    records the measurement behind that line.

    IT IS OPT-IN, AND TODAY THAT MEANS THE RULE IS INERT IN THE RUNTIME. Said
    plainly because the previous wording here claimed the opposite.
    `resolve_receipt_set` turns the check ON for any caller that passes a
    claim-tiered `required=` selection — but as of this step NO production
    caller does: the freeze door at :236 (since deleted, f015578a82ba),
    tropo-publish-release.py:1760 and lib/release_capsule_contract.py:368 all
    call the gates positionally, and 9e7003b1.py:3651 validates with this
    default. So a machine-mode external-test PASS is accepted at freeze and at
    fire through today's doors.

    Flipping the default is an OWNER decision, not a repair available here,
    and the cost is measured rather than assumed — two suites, neither in F1's
    committed_substrate, build placeholder receipts at `execution_mode:
    machine`:
      · tests/test_ac07_verify_receipt_vocabulary.py — 4 errors
        (test_all_four_instruments_share_one_receipt_kind for release-harness,
        external-test and cold-walk; test_the_emitted_receipts_satisfy_the_publish_gate)
      · tests/test_single_receipt_shape_v191.py — 3 errors
        (test_the_real_writer_and_the_real_freeze_gate_agree,
        test_a_failing_instrument_still_writes_and_still_blocks_the_freeze,
        test_the_real_writer_writes_an_excusal_and_the_real_freeze_discloses_it)
    So the rule does not reach the gates until EITHER those seven fixtures move
    to legal modes and this default flips to True, OR the three call sites above
    pass `required=selection.selected`. Until one of those lands, do not
    describe §1's mode rule as enforced at freeze and fire.
    See REQUIRED_EXECUTION_MODES for the measured table itself.
    """
    if not isinstance(raw, dict):
        raise VerifyRefusal(f"a verification receipt must be a mapping, got {type(raw).__name__}")

    missing = [f for f in RECEIPT_FIELDS if not str(raw.get(f) or "").strip()]
    if missing:
        raise VerifyRefusal(
            f"verification receipt is missing {', '.join(missing)}; a receipt "
            f"that cannot say which instrument tested which bytes on which run "
            f"is not evidence of anything"
        )

    if str(raw["receipt_kind"]) != RECEIPT_KIND:
        raise VerifyRefusal(
            f"receipt_kind is {raw['receipt_kind']!r}, not {RECEIPT_KIND!r}"
        )

    instrument = str(raw["instrument"])
    if instrument not in INSTRUMENTS:
        raise VerifyRefusal(
            f"{instrument!r} is not one of AC7's four instruments "
            f"({', '.join(INSTRUMENTS)}). The set is fixed because AC7 counts "
            f"it; an extensible vocabulary cannot be counted against."
        )

    mode = str(raw["execution_mode"])
    if mode not in EXECUTION_MODES:
        raise VerifyRefusal(
            f"execution_mode {mode!r} is not one of {', '.join(EXECUTION_MODES)}"
        )

    verdict = str(raw["verdict"])
    if verdict not in VERDICTS:
        raise VerifyRefusal(
            f"verdict {verdict!r} is not one of {', '.join(VERDICTS)}; an "
            f"unrecognised verdict is not a pass"
        )

    run_uid = str(raw["release_run_uid"])
    # accepts-both (UID_SHAPES): legacy 8-hex uids stay first-class forever;
    # every new governed mint is 12-hex composite since the Stage B flip
    # (2026-08-31). The literal 8-only regex this replaced refused a
    # freshly-minted composite release_run_uid as "not a governed uid".
    if not is_governed_uid_shape(run_uid):
        raise VerifyRefusal(f"release_run_uid {run_uid!r} is not a governed uid")

    digest = str(raw["candidate_sha256"])
    if not _SHA256.match(digest):
        raise VerifyRefusal(
            f"candidate_sha256 {digest[:16]!r} is not a sha-256 hex digest"
        )
    authorized_by = str(raw.get("authorized_by") or "").strip()
    if verdict == "skipped" and not authorized_by:
        raise VerifyRefusal(
            f"the {instrument} receipt says skipped but names no authorized_by; "
            f"an excusal nobody signed is a missing receipt, not a skip"
        )

    #: F1 §2 — a claim-policy skip has to prove it was DERIVED, not asserted.
    skip_basis = str(raw.get("skip_basis") or "").strip()
    policy_plan_ref = str(raw.get("policy_plan_ref") or "").strip()
    policy_version = str(raw.get("policy_version") or "").strip()
    excluded_contract_version = str(raw.get("excluded_contract_version") or "").strip()
    if excluded_contract_version and not skip_basis:
        raise VerifyRefusal(
            f"the {instrument} receipt names excluded_contract_version "
            f"{excluded_contract_version!r} but carries no skip_basis. That "
            f"field records which contract's qualification justified a "
            f"CLAIM-POLICY EXCLUSION; on anything else it describes a decision "
            f"that was not taken."
        )
    if excluded_contract_version and instrument not in INSTRUMENT_CONTRACT_VERSIONS:
        raise VerifyRefusal(
            f"the {instrument} receipt names excluded_contract_version "
            f"{excluded_contract_version!r}, but {instrument} has no versioned "
            f"instrument contract ({', '.join(INSTRUMENT_CONTRACT_VERSIONS)} "
            f"do) and cannot be claim-excluded at all."
        )
    if skip_basis:
        if verdict != "skipped":
            raise VerifyRefusal(
                f"the {instrument} receipt carries skip_basis {skip_basis!r} but "
                f"its verdict is {verdict!r}. A skip_basis on anything but a skip "
                f"describes a decision that was not taken."
            )
        if skip_basis not in SKIP_BASES:
            raise VerifyRefusal(
                f"skip_basis {skip_basis!r} is not one of {', '.join(SKIP_BASES)}"
            )
        missing_policy = [
            label for label, value in (
                ("policy_plan_ref", policy_plan_ref),
                ("policy_version", policy_version),
            ) if not value
        ]
        if missing_policy:
            raise VerifyRefusal(
                f"the {instrument} claim-policy skip is missing "
                f"{', '.join(missing_policy)}. A policy exclusion that cannot "
                f"name the locked plan and policy it derives from is an "
                f"assertion, not a derivation — and it is the derivation that "
                f"makes it legal."
            )
        if str(raw["started_at"]) != str(raw["completed_at"]):
            raise VerifyRefusal(
                f"the {instrument} claim-policy skip spans "
                f"{raw['started_at']}..{raw['completed_at']}. §2: the timestamp "
                f"on a policy exclusion is the DISCLOSURE moment, explicitly not "
                f"an execution interval — an interval here says something ran."
            )
        if str(raw["execution_mode"]) != "machine":
            raise VerifyRefusal(
                f"the {instrument} claim-policy skip declares execution_mode "
                f"{raw['execution_mode']!r}; §2 fixes it to 'machine', which "
                f"describes evaluating the policy, not running the instrument."
            )

    #: F1 §3/§5 — the optional scenario version, held to the same standard as
    #: skip_basis: additive, and refused where it would describe something that
    #: did not happen.
    scenario_version = str(raw.get("scenario_version") or "").strip()
    if scenario_version:
        if skip_basis:
            raise VerifyRefusal(
                f"the {instrument} claim-policy skip names scenario_version "
                f"{scenario_version!r}. A policy exclusion records that NO "
                f"instrument ran; naming the scenario it would have run names "
                f"an execution that did not happen."
            )
        if instrument not in INSTRUMENT_CONTRACT_VERSIONS:
            raise VerifyRefusal(
                f"the {instrument} receipt names scenario_version "
                f"{scenario_version!r}, but {instrument} has no versioned "
                f"scenario contract ({', '.join(INSTRUMENT_CONTRACT_VERSIONS)} "
                f"do). A version for a contract that does not exist cannot be "
                f"checked against anything."
            )

    if enforce_execution_mode:
        assert_execution_mode(instrument, mode, verdict=verdict)

    return Receipt(
        instrument=instrument,
        release_run_uid=run_uid,
        candidate_sha256=digest,
        verdict=verdict,
        executor_or_attester=str(raw["executor_or_attester"]),
        execution_mode=mode,
        evidence_ref=str(raw["evidence_ref"]),
        started_at=str(raw["started_at"]),
        completed_at=str(raw["completed_at"]),
        authorized_by=authorized_by,
        skip_basis=skip_basis,
        policy_plan_ref=policy_plan_ref,
        policy_version=policy_version,
        excluded_contract_version=excluded_contract_version,
        scenario_version=scenario_version,
    )


def decide_instrument_history(history, *, instrument: str, expected_sha256: str,
                              release_run_uid: str):
    """THE decision over one instrument's validated receipt history.

    Returns the `(winner, winner_raw)` pair that stands for the instrument, or
    raises VerifyRefusal naming why no row can stand. `resolve_receipt_set`
    (the reader every freeze and fire goes through) and `blocking_prior_receipt`
    (the producer asking whether a claim-policy skip may be written) both
    derive from this one function, so they cannot disagree about the same rows.
    Argus A179's spot check (f015477b850b, 2026-09-12) measured the producer
    clearing a FAIL on an unsigned skip that this reader refused; that was the
    fourth separate interpretation of receipt history in this module, and the
    disagreement is the cost of the fourth.

    LATEST RECEIPT PER INSTRUMENT GOVERNS; AGREEING PASS DUPLICATES ANYWHERE
    IN THE HISTORY STILL REFUSE, UNLESS THE FINAL WINNER SELF-CERTIFIES.
    First live release (v1.90, 2026-08-22, Metis G109): the original rule
    refused ANY second receipt, which made every instrument that ever
    reported a FAIL fatal to its run forever — re-running an instrument
    after a cure is the only way a failed instrument ever passes, and the
    journal is append-only, so the earlier FAIL can never leave. That is not
    the harm the rule named. The harm it named — two PASSING executions with
    one record of why — is still refused below.

    v1.92 addendum (vela-v74, 2026-08-26, Mike-directed "most lightweight
    fix"): resolved once over the FULL history per instrument, not pairwise
    against only the immediately-preceding receipt. "One record of why" can be
    the final, chronologically-latest receipt's OWN word: it may declare
    `supersedes_duplicate_receipt: true` + a non-empty `duplicate_reason`.
    """
    history = sorted(history, key=lambda pair: str(pair[0].completed_at or ""))
    if not history:
        raise VerifyRefusal(f"{instrument} has no receipt history to decide")
    winner, winner_raw = history[-1]
    #: F1 §2, the precedence the chronology alone gets wrong: "A prior
    #: explicit skip remains explicitly excused unless superseded by real
    #: passing execution." A policy row landing after a human's excusal is
    #: LATER but not STRONGER — letting it win would relabel "we chose not
    #: to look" as "nobody needed to look", which is the one relabelling
    #: §2 exists to prevent. Only a pass supersedes an excusal, and a pass
    #: after an excusal is caught by the rule below, not by this one.
    if winner.is_policy_excluded:
        excusals = [pair for pair in history[:-1]
                    if pair[0].is_explicitly_excused]
        if excusals:
            winner, winner_raw = excusals[-1]
    #: F1 §2's failure precedence, evaluated over the WHOLE history rather
    #: than over whichever row won. The displacement immediately above is
    #: why: once a policy row hands the win back to an earlier excusal,
    #: `winner.is_policy_excluded` is False, so a rule that reads only the
    #: winner stops seeing the policy row at all — and the FAIL it landed on
    #: top of is not the winner either. Adding the policy row then turned a
    #: refusing set into a resolving one, which is precisely the re-tiering
    #: escape §2 exists to close ("choosing a lighter class must not erase a
    #: known failure").
    #:
    #: The invariant, stated once: if any row in this instrument's history
    #: is a FAIL, the winner must be a LATER pass or a LATER explicit human
    #: disposition. An earlier excusal is not a disposition OF that failure
    #: — it predates it — and a policy exclusion is never one.
    failures = [i for i, (r, _) in enumerate(history) if r.verdict == "fail"]
    if failures:
        last_fail = failures[-1]
        winner_at = next(i for i, (r, _) in enumerate(history) if r is winner)
        #: The winner IS the failure: the reader's `failed` scan names that,
        #: in the words every pre-F1 reader already prints.
        cured = winner_at > last_fail and (
            winner.verdict == "pass" or winner.is_explicitly_excused)
        if winner_at != last_fail and not cured:
            raise VerifyRefusal(
                f"{instrument} reported a FAIL against "
                f"{expected_sha256[:12]} and the row standing for it now is "
                f"{winner.verdict!r}"
                + (" (claim-policy exclusion)" if winner.is_policy_excluded
                   else (f", excused earlier by {winner.authorized_by}"
                         if winner.is_explicitly_excused else ""))
                + f". A policy exclusion cannot resolve a known failure, "
                f"and an excusal written BEFORE the failure did not dispose "
                f"of it — cure it and re-run, or take the existing explicit "
                f"disposition, which records a human deciding to ship with "
                f"it after seeing it.")
    other_passes = any(r.verdict == "pass" for r, _ in history
                       if r is not winner)
    if winner.verdict == "skipped" and other_passes:
        raise VerifyRefusal(
            f"{instrument} passed against {expected_sha256[:12]} and was "
            f"excused afterwards by {winner.authorized_by}. Excusing an "
            f"instrument that already passed has no meaning; retire one "
            f"record or the other."
        )
    #: F1 §2's other direction: a valid existing PASS for an optional
    #: instrument is preserved and no policy-skip may be written after it.
    #: The `skipped` + prior-pass refusal immediately above is that rule.
    if winner.verdict == "pass" and other_passes:
        declared_reason = str(winner_raw.get("duplicate_reason") or "").strip()
        if not (winner_raw.get("supersedes_duplicate_receipt") and declared_reason):
            raise VerifyRefusal(
                f"{instrument} has more than one PASSING receipt for "
                f"run {release_run_uid}. Exactly one passing execution is "
                f"legal, and agreeing duplicates refuse — two executions "
                f"with one record of why is not a thing this can certify. "
                f"(The final receipt may declare "
                f"supersedes_duplicate_receipt:true + duplicate_reason to "
                f"self-certify why two exist.)"
            )
    return winner, winner_raw


def resolve_receipt_set(
    raw_receipts: Iterable[dict],
    release_run_uid: str,
    expected_sha256: str,
    *,
    required: Optional[Iterable[str]] = None,
    excluded: Optional[Iterable[str]] = None,
) -> dict:
    """The one-digest bundle: four receipts, each passing or excused, or refuse.

    An excused instrument (verdict `skipped`, with `authorized_by`) counts
    toward the four and is returned in the set so the caller can print it
    loudly via `excusal_lines`; an absent instrument still refuses.

    Every refusal here is a different way of not knowing whether the shipping
    bytes were tested, and they are kept distinct because the operator's next
    move differs: a missing receipt means run the instrument, a wrong-digest
    receipt means the artefact changed under the verification, and a duplicate
    means something ran twice and one of those runs is unaccounted for.

    `expected_sha256` names two different facts depending on the caller:
    `assert_ready_to_freeze` passes the CANDIDATE digest (the only one that
    exists before a freeze); `assert_ready_to_publish` passes the FROZEN
    PACKAGE digest. Both compare against `receipt.candidate_sha256` --
    freezing does not change the bytes, so the two digests are the same
    value by the time a publish is possible.

    `required` is F1's evaluated selection (`ClaimSelection.selected`) and
    `excluded` its other half (`ClaimSelection.excluded`). Passing `excluded`
    additionally requires one disclosure row per policy-excluded instrument;
    passing neither is the pre-F1 reader, which expects the fixed four.
    """
    #: F1 §1's per-instrument execution-mode rule reaches freeze and fire here.
    #: `required is not None` IS the F1 seam this function draws: a caller that
    #: passes a claim-tiered selection is an F1 reader, and a caller that passes
    #: nothing is a pre-F1 reader whose completed releases §1 forbids rewriting
    #: ("no old lock, receipt or completed release is rewritten"). The stricter
    #: rule therefore arrives with the tiering, on the same argument, and never
    #: retroactively.
    #:
    #: SAY THE COST OF THAT SEAM OUT LOUD, because the `expected` comment below
    #: states the general principle and this ONE axis inverts it: on the
    #: execution-mode axis the no-selection path is LOOSER, not stricter. A
    #: caller that omits `required` gets the fixed four AND no mode rule, so a
    #: machine-mode external-test PASS resolves there while the identical rows
    #: with `required=('full-validator','external-test')` refuse. That is the
    #: measured state of today's production doors (none of them passes
    #: `required=`), and `validate_receipt`'s docstring records why flipping the
    #: default is an owner decision rather than a repair available here.
    #: `ReceiptParity.test_the_mode_rule_is_opt_in_and_that_is_a_disclosed_gap`
    #: pins the inversion itself so it cannot be closed by accident or forgotten.
    enforce_modes = required is not None
    by_instrument_history: dict = {}
    for raw in raw_receipts or []:
        receipt = validate_receipt(raw, enforce_execution_mode=enforce_modes)

        if receipt.release_run_uid != release_run_uid:
            raise VerifyRefusal(
                f"a {receipt.instrument} receipt belongs to run "
                f"{receipt.release_run_uid}, not {release_run_uid}. Evidence "
                f"from another release does not transfer."
            )
        if receipt.candidate_sha256 != expected_sha256:
            raise VerifyRefusal(
                f"the {receipt.instrument} receipt tested "
                f"{receipt.candidate_sha256[:12]} but the bytes about to ship "
                f"are {expected_sha256[:12]}. Whatever that instrument "
                f"approved, it is not this artefact."
            )
        by_instrument_history.setdefault(receipt.instrument, []).append((receipt, raw))

    # LATEST RECEIPT PER INSTRUMENT GOVERNS; AGREEING PASS DUPLICATES ANYWHERE
    # IN THE HISTORY STILL REFUSE, UNLESS THE FINAL WINNER SELF-CERTIFIES.
    # First live release (v1.90, 2026-08-22, Metis G109): the original rule
    # refused ANY second receipt, which made every instrument that ever
    # reported a FAIL fatal to its run forever — re-running an instrument
    # after a cure is the only way a failed instrument ever passes, and the
    # journal is append-only, so the earlier FAIL can never leave. That is not
    # the harm the rule named. The harm it named — two PASSING executions with
    # one record of why — is still refused below.
    #
    # v1.92 addendum (vela-v74, 2026-08-26, Mike-directed "most lightweight
    # fix"): resolved once over the FULL history per instrument, not pairwise
    # against only the immediately-preceding receipt — a pairwise walk raises
    # (and the whole function aborts) the moment two consecutive receipts
    # disagree, even when a LATER receipt in the same history is the one that
    # actually explains the duplicate; that shape cannot ever reach its own
    # fix. "One record of why" can now be the final, chronologically-latest
    # receipt's OWN word: it may declare `supersedes_duplicate_receipt: true`
    # + a non-empty `duplicate_reason` naming what the earlier pass(es) were
    # (e.g. "written in error before the real dispatch's evidence existed") —
    # additive, optional, outside RECEIPT_FIELDS' closed schema, same shape as
    # candidate_invalidated_payload's already-solved pattern for the candidate
    # axis. This does not let a bad receipt silently win: the winner still has
    # to independently satisfy every other check (real instrument, correct
    # digest, resolvable evidence), and the declaration must sit on the
    # winner itself, not on whichever receipt happens to be adjacent to the
    # duplicate. A proper explicit retraction event mirroring
    # candidate_invalidated is the permanent fix and stays deferred to v1.93.
    by_instrument: dict = {}
    for instrument, history in by_instrument_history.items():
        #: ONE interpretation of an instrument's history, shared with the
        #: producer side (`blocking_prior_receipt`). Argus A179's spot check
        #: (f015477b850b) found the producer reading the same rows by its own
        #: rules and disagreeing with this reader; the cure is one decision.
        winner, _winner_raw = decide_instrument_history(
            history, instrument=instrument, expected_sha256=expected_sha256,
            release_run_uid=release_run_uid)
        by_instrument[instrument] = winner

    #: F1: which instruments this release actually had to report. Defaults to
    #: the fixed four, so every pre-F1 caller keeps its exact behaviour and a
    #: caller that forgets to pass a selection gets the stricter SET, never a
    #: looser one — with the one measured exception named at `enforce_modes`
    #: above, where omitting the selection also omits §1's execution-mode rule.
    #: A tiering bug should cost a redundant instrument run, not a silently
    #: unverified release.
    expected = tuple(required) if required is not None else INSTRUMENTS
    unknown = [name for name in expected if name not in INSTRUMENTS]
    if unknown:
        raise VerifyRefusal(
            f"{', '.join(unknown)} is not one of the instruments this module "
            f"counts ({', '.join(INSTRUMENTS)})"
        )

    missing = [name for name in expected if name not in by_instrument]
    if missing:
        raise VerifyRefusal(
            f"no receipt for {', '.join(missing)} on run {release_run_uid}. "
            f"This release's selected set requires {', '.join(expected)} "
            f"against digest {expected_sha256[:12]}; an instrument that did not "
            f"report is not an instrument that passed."
        )

    #: F1 §2 — A CLAIM-POLICY ROW CANNOT STAND FOR A SELECTED INSTRUMENT.
    #: This reader holds both facts and, until this check, never compared them:
    #: `required` IS the selected set, and each row's `skip_basis` says whether
    #: it claims no claim required the instrument. A NOT APPLICABLE row for a
    #: name in `required` asserts the opposite of what the same selection says,
    #: and it satisfied the freeze and the fire.
    #:
    #: §2: "A selected missing or failed result yields a named next action or
    #: existing disposition request. It never silently becomes skipped", and
    #: "callers never hand-append substitutes" — `policy_skip_row` already
    #: refuses to BUILD this row, so the only way one arrives is by hand, which
    #: is exactly what a reader is the last line of defence against.
    #:
    #: The founder's explicit excusal is deliberately NOT caught here: that row
    #: says a SELECTED instrument was not run and the release proceeds on his
    #: word, which is the one legal shape for a selected instrument that did not
    #: report, and `excusal_lines` prints it loudly at every reader.
    contradicted = [name for name in expected
                    if by_instrument[name].is_policy_excluded]
    if contradicted:
        raise VerifyRefusal(
            f"{', '.join(contradicted)} is required by this release's selected "
            f"set ({', '.join(expected)}) and its receipt is a claim-policy "
            f"NOT APPLICABLE row, which says no declared claim requires it. "
            f"Both cannot be true. §2: a selected missing or failed result "
            f"yields a named next action or the existing disposition request — "
            f"it never silently becomes skipped. Run the instrument, or take "
            f"the existing explicit human excusal, which is a different record "
            f"and says a different thing."
        )

    #: F1 §1 — the policy identity every claim-policy row carries has to be THIS
    #: policy. A row stamped with an older claim-policy or an older instrument
    #: contract version was derived from an evaluation that no longer exists,
    #: and §1 sends that through the invalidation path rather than letting the
    #: freeze or the fire reuse it: "A changed claim or policy after freeze
    #: cannot silently reuse the old evidence." Checked here rather than in
    #: `validate_receipt` because it is a POLICY comparison, not a shape one:
    #: the same bytes are a legal receipt and an out-of-date exclusion.
    for receipt in by_instrument.values():
        if not receipt.is_policy_excluded:
            continue
        if receipt.policy_version != CLAIM_POLICY_VERSION:
            raise VerifyRefusal(
                f"the {receipt.instrument} claim-policy exclusion was written "
                f"under claim policy {receipt.policy_version} and this reader "
                f"runs policy {CLAIM_POLICY_VERSION}. §1: a changed policy "
                f"after freeze cannot silently reuse the old evidence — take "
                f"the existing invalidation/re-freeze path."
            )
        if receipt.instrument not in POLICY_EXCLUDABLE:
            raise VerifyRefusal(
                f"the {receipt.instrument} receipt claims a claim-policy "
                f"exclusion, and §1 permits claim policy to exclude only "
                f"{', '.join(POLICY_EXCLUDABLE)}. The baseline compare is "
                f"required in every release class."
            )
        current = contract_version_for(receipt.instrument)
        if not receipt.excluded_contract_version:
            raise VerifyRefusal(
                f"the {receipt.instrument} claim-policy exclusion names no "
                f"excluded_contract_version. The exclusion's whole basis is "
                f"that a PARTICULAR instrument contract earned first-run "
                f"qualification (§2, §3), so a row that cannot say which "
                f"version it means cannot be checked against the live one "
                f"({current})."
            )
        if receipt.excluded_contract_version != current:
            raise VerifyRefusal(
                f"the {receipt.instrument} claim-policy exclusion was derived "
                f"while its contract was {receipt.excluded_contract_version} "
                f"and the live contract is {current}. §3: a material scenario "
                f"strengthening resets qualification for that version, so the "
                f"qualification this exclusion rests on no longer exists."
            )

    #: F1 §2's other half, for a caller that also hands over what the policy
    #: EXCLUDED: every excluded instrument owes one disclosure row. Optional,
    #: because it is only answerable by a caller holding the evaluated
    #: selection; when it is passed, "Print one grouped NOT APPLICABLE / NOT RUN
    #: disclosure at freeze" becomes a checked property rather than a habit.
    if excluded is not None:
        undisclosed = [name for name in excluded if name not in by_instrument]
        if undisclosed:
            raise VerifyRefusal(
                f"this release's policy excluded {', '.join(excluded)} and "
                f"{', '.join(undisclosed)} has no receipt at all on run "
                f"{release_run_uid}. §2 materializes the exclusion as a row "
                f"through the existing receipt writer; an exclusion nobody "
                f"recorded discloses nothing to the reader at fire."
            )

    failed = [r.instrument for r in by_instrument.values()
              if r.verdict not in ("pass", "skipped")]
    if failed:
        raise VerifyRefusal(
            f"{', '.join(sorted(failed))} reported a failing verdict against "
            f"{expected_sha256[:12]}. A present receipt is not a passing one."
        )

    return by_instrument


def excused(by_instrument: dict) -> list:
    """Every skipped receipt in a resolved set, of either kind.

    Unchanged on purpose: freeze and the publisher already call this, and
    narrowing it here would quietly change what they record. Callers that need
    the F1 distinction call `explicitly_excused` / `policy_excluded` below.
    """
    return [r for r in by_instrument.values() if r.verdict == "skipped"]


def explicitly_excused(by_instrument: dict) -> list:
    """Selected instruments a human chose not to run. Verdict unknown."""
    return [r for r in by_instrument.values() if r.is_explicitly_excused]


def policy_excluded(by_instrument: dict) -> list:
    """Instruments no declared claim required. Nobody excused anything."""
    return [r for r in by_instrument.values() if r.is_policy_excluded]


def _plan_and_run(policy_plan_ref: str) -> tuple:
    """Split `<plan_uid>@run:<run_uid>` into its two halves for a reader.

    The composed form is the DATA (`policy_skip_row` builds it, the freeze
    hashes it, f1_s4_cases asserts it), so it is not changing. This only reads
    it apart for the sentence, and falls back to printing the ref whole rather
    than guessing if it ever stops carrying the separator — a reader that
    invents a plan uid from a malformed ref is worse than one that shows the
    operator exactly what is on the row.
    """
    ref = str(policy_plan_ref or "")
    plan, sep, run = ref.partition("@run:")
    return (plan, run) if sep and plan and run else (ref, "")


def disclosure_lines(by_instrument: dict) -> list:
    """F1 §2's one grouped disclosure, carried identically through freeze,
    fire and final reporting.

    Two groups, never merged, because the reader's next move differs. NOT
    APPLICABLE needs no action: the release does not make the claim. NOT
    VERIFIED is a hole in this release's evidence that a human opened on
    purpose, and it has to keep reading like one.

    THE MEANING LIVES HERE; THE NEXT COMMAND DOES NOT. Three call sites print
    these lines — the claim-policy writer, the freeze and the completion report
    — and the operator's next move is different at each one. So this says what
    is true about the instruments and each caller says what to do about it. A
    command baked in here would be wrong at two of the three.

    WHY IT SAYS "DID NOT RUN" OUT LOUD (task f015f14e32e7, Mike-directed
    2026-09-12). Three Haiku readers were given this output cold. Every one of
    them read `NOT APPLICABLE` printed under a successful exit as a check that
    had passed, or could not tell: *"normally 'not applicable' signals a skip
    or irrelevance, not success."* The machine meaning is right and does not
    move — this release genuinely does not require these — but a successfully
    recorded exclusion must ALSO say the check did not run, or the surface
    reports coverage the release does not have. The vocabulary the same readers
    could not decode (`contract`, `claim policy`, `qualification`) is spelled
    plainly here rather than defined in a glossary they would have to go find.
    """
    lines: list = []
    policy = policy_excluded(by_instrument)
    if policy:
        lines.append(
            f"— NOT APPLICABLE ({len(policy)}): these checks DID NOT RUN, and "
            f"this release does not require them to. Nothing has been verified "
            f"about them and no person excused them — this release does not "
            f"claim the kind of change they check for."
        )
        for r in sorted(policy, key=lambda r: r.instrument):
            plan, run = _plan_and_run(r.policy_plan_ref)
            where = (f"release plan {plan} as it locked release run {run}"
                     if run
                     else f"release plan reference {plan or '(unstated)'}")
            lines.append(
                f"    · {r.instrument} — did not run. Nothing this release "
                f"claims requires it (claim policy {r.policy_version}, "
                f"recorded on {where}), and version "
                f"{r.excluded_contract_version or '(unstated)'} of its check "
                f"already has a passing run in this Studio's qualification "
                f"ledger — the record of which instruments have actually been "
                f"run and passed."
            )
    lines.extend(excusal_lines(by_instrument))
    return lines


def excusal_lines(by_instrument: dict) -> list:
    """The loud warning EVERY reader of a resolved receipt set prints.

    One home for the wording so the freeze, the fire and any later reader say
    the same thing about the same fact. An excused instrument is disclosed,
    never hidden inside a green summary (Mike-ruled 2026-09-09).
    """
    return [
        (f"⚠ EXCUSED, NOT VERIFIED: {r.instrument} did not run against "
         f"{r.candidate_sha256[:12]}. Skipped with authorization by "
         f"{r.authorized_by} ({r.evidence_ref}). Its verdict on these bytes is "
         f"unknown; the release proceeds on the founder's word.")
        for r in explicitly_excused(by_instrument)
    ]


def verdict_summary(by_instrument: dict, digest: str = "") -> str:
    """The one sentence a door says about a resolved receipt set (F1 step 7).

    Replaces "four instruments passed" — the literal every fixed-four consumer
    printed, false for any release that declares a claim. Counts what the set
    actually holds, in the disclosure's own words: passed means a passing
    execution; NOT APPLICABLE means no declared claim required it and it did
    not run; EXCUSED means a person declined a selected one and it did not run.
    The numbers are derived from the set, so the freeze, the fire and any later
    reader say the same ones about the same rows.
    """
    passed = sorted(r.instrument for r in by_instrument.values() if r.verdict == "pass")
    not_applicable = sorted(r.instrument for r in policy_excluded(by_instrument))
    excused_names = sorted(r.instrument for r in explicitly_excused(by_instrument))
    parts = ["%d passed (%s)" % (len(passed), ", ".join(passed) or "none")]
    if not_applicable:
        parts.append("%d NOT APPLICABLE, did not run, not required by this release's claims (%s)"
                     % (len(not_applicable), ", ".join(not_applicable)))
    if excused_names:
        parts.append("%d EXCUSED, did not run, authorized (%s)"
                     % (len(excused_names), ", ".join(excused_names)))
    sentence = "; ".join(parts)
    if digest:
        sentence += " against %s" % str(digest)[:12]
    return sentence


def assert_ready_to_freeze(
    raw_receipts: Iterable[dict],
    release_run_uid: str,
    candidate_sha256: str,
    *,
    required: Optional[Iterable[str]] = None,
    excluded: Optional[Iterable[str]] = None,
) -> dict:
    """The gate the freeze node calls before emitting `package_frozen`.

    dev-spec 2fae6312 moves the four-instrument proof from publish-time to
    freeze-time. The check itself is unchanged — same four instruments, same
    one-receipt-each rule, same digest binding — but it now runs against the
    CANDIDATE digest, which is the only digest that exists before a freeze.

    Named apart from `assert_ready_to_publish` because the two answer different
    questions at different boundaries: this one asks whether these bytes have
    earned a freeze, the other whether a frozen package may go outward. Sharing
    one name would make a later reader think one call site covers both.
    """
    return resolve_receipt_set(raw_receipts, release_run_uid, candidate_sha256,
                               required=required, excluded=excluded)


def assert_ready_to_publish(
    raw_receipts: Iterable[dict],
    release_run_uid: str,
    package_sha256: str,
    *,
    required: Optional[Iterable[str]] = None,
    excluded: Optional[Iterable[str]] = None,
) -> dict:
    """The gate Publish calls before any network write.

    Named separately from `resolve_receipt_set` so the production call site
    reads as the decision it is making, and so removing it from `cmd_fire` is
    a visible deletion rather than a quiet change of argument.
    """
    return resolve_receipt_set(raw_receipts, release_run_uid, package_sha256,
                               required=required, excluded=excluded)


def instrument_for_node(node_uid: str) -> Optional[str]:
    """Which instrument a Verify WorkflowNode is supposed to produce."""
    for instrument, uid in INSTRUMENT_NODES.items():
        if uid == node_uid:
            return instrument
    return None


# ---------------------------------------------------------------------------
# F1 (f01534a55e2b) §1-§3 — claim-tiered selection.
#
# This module already owned the vocabulary AC7 counts in. F1 makes WHICH of
# those instruments a given release must run a function of what the release
# CLAIMS, and puts that function here rather than in each reader, because the
# instrument inventory named the live defect: freeze, fire and shadow-ship each
# resolve the set, and the shadow-ship tool carried a duplicated copy of the
# vocabulary and skip handling (it was deleted with the old release path at
# v1.100, dev-spec f015578a82ba; the reasoning below stands without it). A tiered selector added at three call sites
# would be the same one-fact-three-readers shape that produced the
# spelling drift this module's NODE_INSTRUMENTS comment already records.
#
# Everything below is a pure function of a locked plan's declaration plus the
# qualification ledger. No I/O, no clock, no network — the same inputs give
# every reader the same answer, which is the only way freeze and fire can be
# made to agree by construction instead of by review.
# ---------------------------------------------------------------------------

#: The declared claim vocabulary. Closed, for the same reason INSTRUMENTS is:
#: a claim a caller can invent is a claim no policy can be counted against.
RELEASE_CLAIMS = ("patch", "first-minute", "machinery")

#: Bound into the locked snapshot and the frozen payload beside the evaluated
#: selection. A changed policy cannot silently reuse old evidence: the freeze
#: compares this, and a mismatch takes the existing invalidation path.
CLAIM_POLICY_VERSION = "f1.1"

#: §1's return-mode axis. `fresh-context` is a real return with a new context
#: against preserved state; `calendar` is an actual later-date return. The
#: names are deliberately not "fast"/"slow" — one of them does not pretend a
#: day elapsed, and the label has to say so.
RETURN_MODES = ("fresh-context", "calendar")
DEFAULT_RETURN_MODE = "fresh-context"

#: Always run, in every class, never claim-excludable. §1: "The baseline
#: compare IS the full-validator instrument" — node 4262d5fa, the source/
#: candidate comparison. Candidate source/zip parity is a separate always-
#: retained check and explicitly NOT a substitute for it.
BASELINE_INSTRUMENTS = ("full-validator",)

#: What each claim ADDS to the baseline. `patch` adds nothing; it is the
#: baseline, which is why §1 forbids composing it with anything else.
CLAIM_INSTRUMENTS = {
    "patch": (),
    "first-minute": ("external-test",),
    "machinery": ("release-harness",),
}

#: The only three §1 permits a claim policy to exclude. `cold-walk` appears
#: here but in no claim's additions: §1 rules that the selected first-minute
#: test is the retrospective's required encounter instrument, so cold-walk is
#: excludable in every class rather than selected by one.
POLICY_EXCLUDABLE = ("release-harness", "external-test", "cold-walk")


@dataclass(frozen=True)
class ClaimSelection:
    """One evaluated policy: what runs, what is excluded, and why each.

    `reasons` is not decoration. §2 requires a policy exclusion to be a
    receipt carrying truthful provenance, and §3 requires an unqualified
    instrument to be visibly required rather than quietly dropped — both
    readers need the WHY, not just the set, and deriving it twice is how the
    two would come to disagree.
    """

    claims: tuple
    selected: tuple
    excluded: tuple
    reasons: dict
    declared_return_mode: str
    effective_return_mode: str
    policy_version: str
    historical: bool
    #: F1 §3 — the instruments that are REQUIRED only because their contract
    #: has not earned first-run qualification yet. Kept as its own field rather
    #: than re-derived from `reasons` prose: §2's skip producer has to refuse a
    #: row for exactly these, and a producer that decided by reading a sentence
    #: would be one wording change away from writing an illegal exclusion.
    unqualified: tuple = ()
    #: The first-run rule's OUTCOME, bound so a later reader can see that the
    #: upgrade happened rather than infer it from the two modes disagreeing.
    first_run: bool = False
    #: F1 §1/§6 — set when a locked run snapshot required MORE than the live
    #: policy now does and this evaluation kept the LOCKED set. See
    #: `selection_for_run`: the comparison is one-sided on purpose, because a
    #: release whose evidence is a strict superset of what the policy now asks
    #: is not a policy that moved dangerously, and refusing it stranded a
    #: complete release behind a re-lock.
    snapshot_pinned: bool = False

    def as_dict(self) -> dict:
        return {
            "release_claims": list(self.claims),
            "selected_instruments": list(self.selected),
            "policy_excluded_instruments": list(self.excluded),
            "selection_reasons": dict(self.reasons),
            "declared_return_mode": self.declared_return_mode,
            "effective_return_mode": self.effective_return_mode,
            "claim_policy_version": self.policy_version,
            "historical_fixed_set": self.historical,
            "unqualified_instruments": list(self.unqualified),
            "first_run": self.first_run,
            "snapshot_pinned": self.snapshot_pinned,
            #: Not a field of the dataclass: the LIVE contract versions, read
            #: from the module at evaluation time. That is what makes the
            #: binding able to see §3's "A material scenario strengthening
            #: resets qualification for that version" — the frozen payload keeps
            #: the map as it stood at freeze, and the fire-time evaluation
            #: recomputes it, so a strengthened contract is a named drift
            #: instead of a byte-identical binding.
            "instrument_contract_versions": instrument_contract_versions(),
        }


def normalize_claims(raw) -> tuple:
    """Validate and order a declared `release_claims` list, or refuse.

    §1: order is normalized, duplicates are invalid SHAPE (not silently
    de-duplicated — a plan that says `[machinery, machinery]` was not written
    by someone who knew what they were declaring), and `patch` never composes.

    Refusing rather than defaulting is the same discipline `validate_receipt`
    already applies one screen up: a default here would invent a claim nobody
    made, and the claim is precisely the thing the release owner is on the
    hook for.
    """
    if raw is None:
        raise VerifyRefusal("release_claims is absent; call historical_selection() instead")
    if isinstance(raw, str):
        raise VerifyRefusal(
            f"release_claims must be a list, got the string {raw!r}. One claim "
            f"is still a list of one — the field composes, so its shape cannot "
            f"change with its length."
        )
    if not isinstance(raw, (list, tuple)):
        raise VerifyRefusal(
            f"release_claims must be a list, got {type(raw).__name__}"
        )
    values = [str(v).strip() for v in raw]
    if not values:
        raise VerifyRefusal(
            "release_claims is empty. A release that claims nothing still has "
            "to say so: declare [patch] for the baseline."
        )
    unknown = [v for v in values if v not in RELEASE_CLAIMS]
    if unknown:
        raise VerifyRefusal(
            f"{', '.join(repr(u) for u in unknown)} is not a release claim "
            f"({', '.join(RELEASE_CLAIMS)}). The vocabulary is closed."
        )
    if len(set(values)) != len(values):
        dupes = sorted({v for v in values if values.count(v) > 1})
        raise VerifyRefusal(
            f"release_claims repeats {', '.join(dupes)}. Duplicates are invalid "
            f"shape, not a stronger claim."
        )
    if "patch" in values and len(values) > 1:
        raise VerifyRefusal(
            f"release_claims combines 'patch' with {', '.join(v for v in values if v != 'patch')}. "
            f"Patch IS the baseline; composing it with a claim that adds "
            f"verification says two contradictory things about the same release."
        )
    return tuple(c for c in RELEASE_CLAIMS if c in values)


def qualified_names(qualified) -> frozenset:
    """THE reader of a qualification answer. `qualified` has ONE meaning here.

    Three shapes, and nothing else:

      · an ITERABLE OF INSTRUMENT NAME STRINGS — `qualified_instruments(...)`'s
        frozenset, or a caller's explicit tuple;
      · a MAPPING name -> QualificationRecord — `qualification_report(...)`'s own
        return value. Qualified iff `record.qualified is True` AND
        `record.contract_version` is that instrument's CURRENT contract, so a
        report computed before a §3 scenario strengthening cannot authorize a
        row under the new one;
      · a MAPPING name -> dict in `QualificationRecord.as_dict()`'s spelling —
        the same report after a JSON round trip, held to the same rule on
        `qualified` and `contract_version`.

    ANYTHING ELSE IS REFUSED, AND THE SHAPE THAT MATTERS IS A MAPPING TO BARE
    TRUTHY VALUES — because the alternative to refusing it is key-iterating a
    mapping, and that is exactly the defect this function now exists to stop.
    Three readers — `historical_selection`, `select_instruments` and
    `first_run_for` — each normalized their own argument inline with
    `{str(q).strip() for q in (qualified or ())}`. Iterating a mapping yields
    its KEYS, so handing any of them `qualification_report(...)`'s map, or its
    JSON round trip, read EVERY excludable instrument as qualified no matter
    what each record said: an all-unqualified report excluded release-harness,
    external-test and cold-walk from a patch release AND switched the first-run
    rule off, because `first_run_for` did the same key-iteration. The map's
    honest answer and its key-iterated answer are opposites, and the
    key-iterated one is always the one that verifies less.
    """
    #: `Mapping`, not `dict`: a MappingProxyType, UserDict or ChainMap is a
    #: mapping too, and falling through to the iterable branch would key-iterate
    #: it — the exact defect this function exists to stop (round-4 review).
    if isinstance(qualified, Mapping):
        names = set()
        for name, record in qualified.items():
            key = str(name)
            #: Refuses a key that is not a claim-excludable instrument, which is
            #: the other half of "a mapping is the ledger's report": only the
            #: three excludable contracts can be qualified at all (§1).
            current = contract_version_for(key)
            if isinstance(record, QualificationRecord):
                declared, version = record.qualified is True, record.contract_version
            elif isinstance(record, Mapping):
                declared = record.get("qualified") is True
                version = str(record.get("contract_version") or "").strip()
            else:
                raise VerifyRefusal(
                    f"the qualification answer maps {key!r} to "
                    f"{type(record).__name__} {record!r}. A MAPPING is read as "
                    f"the ledger's own report — {{instrument: "
                    f"QualificationRecord}}, or the same after a JSON round "
                    f"trip — and never by iterating its keys, because keys "
                    f"alone say every instrument qualified whatever its record "
                    f"says. Pass qualification_report(...), "
                    f"qualified_instruments(...), or a list of instrument names.")
            if declared and version == current:
                names.add(key)
        return frozenset(names)
    if isinstance(qualified, (str, bytes)):
        raise VerifyRefusal(
            f"the qualification answer is the string {qualified!r}. One "
            f"instrument name is still a list of one — a bare string iterates "
            f"into its characters, and none of them is an instrument.")
    try:
        values = list(qualified or ())
    except TypeError as exc:
        raise VerifyRefusal(
            f"the qualification answer is {type(qualified).__name__}, which is "
            f"neither the ledger's report mapping nor an iterable of instrument "
            f"names. Pass qualification_report(...) or "
            f"qualified_instruments(...).") from exc
    unreadable = [v for v in values if not isinstance(v, str)]
    if unreadable:
        raise VerifyRefusal(
            f"the qualification answer lists "
            f"{', '.join(repr(v) for v in unreadable)}, which is not an "
            f"instrument name. An iterable answer is a list of NAMES; a list of "
            f"records is not read positionally — pass the report as a mapping.")
    return frozenset(v.strip() for v in values)


def historical_selection(*, qualified: Iterable[str] = (),
                         first_run: Optional[bool] = None) -> ClaimSelection:
    """The fixed four, for a plan written before claims existed.

    §1: existing plans without the field retain the fixed historical set, and
    no old lock, receipt or completed release is rewritten. This is not
    `[machinery]` by another name — it selects all four INSTRUMENTS including
    cold-walk, which no claim selects.

    THE FIRST-RUN RULE STILL APPLIES HERE, and this branch used to be the one
    place it did not. A historical plan does not re-tier, but it DOES select and
    run release-harness, and under F1 that instrument's contract is the new,
    unqualified three-agent scenario — so §1's "The first-run rule upgrades the
    effective requirement to calendar regardless of that default" is about this
    run too. Before this, `resolve_selection(plan=…, first_run=True)` on a
    pre-F1 plan returned first_run=False and fresh-context: the caller's
    explicit upgrade was discarded without a word, and an explicit
    `first_run=False` against an unqualified contract — the silent lowering §1
    forbids — was accepted here while being refused one branch over.

    What deliberately does NOT move: `selected` is always all four, `excluded`
    is always empty, and `unqualified` stays empty. The last is not an
    oversight and is pinned by a test: `unqualified` names the instruments
    required ONLY because their contract has not qualified, and here every
    instrument is required by the historical contract itself, qualified or not.
    Filling it would tell §2's skip producer that dropping one is a
    qualification question, when on this branch there is nothing to drop.
    """
    qualified_set = qualified_names(qualified)
    derived_first_run = _resolve_first_run(qualified_set, first_run)
    return ClaimSelection(
        claims=(),
        selected=tuple(INSTRUMENTS),
        excluded=(),
        reasons={name: "historical fixed set (plan declares no release_claims)"
                 for name in INSTRUMENTS},
        declared_return_mode=DEFAULT_RETURN_MODE,
        effective_return_mode=("calendar" if derived_first_run
                               else DEFAULT_RETURN_MODE),
        policy_version=CLAIM_POLICY_VERSION,
        historical=True,
        unqualified=(),
        first_run=bool(derived_first_run),
    )


def _resolve_first_run(qualified_set, first_run) -> bool:
    """Derive the first-run answer, or refuse the caller's override (§1, §3).

    One home for the rule, shared by `select_instruments` and
    `historical_selection`, because a guard that lives on one branch is a guard
    the other branch does not have — which is exactly how the historical path
    came to discard an explicit `first_run` without a word.

    TYPE, THEN VALUE, AND NEITHER BY IDENTITY. The first cut of this guard read
    `first_run is False`, so every OTHER falsy value walked straight past it:
    `0`, `0.0`, `''`, `[]`, `()` and `{}` all reached `effective = "calendar"
    if first_run else declared` and silently produced the fresh-context answer
    §1 forbids — and `0` is precisely what arrives from JSON/YAML config, an
    int flag, or `first_run=len(x)`. Every other check in this module is
    value-based, so the one identity test was also the one exception. A
    non-None, non-bool value is refused outright rather than coerced: a caller
    that cannot say True, False or None about the first-run rule has not
    answered the question, and guessing which answer it meant is the lowering
    §1 names.
    """
    if first_run is not None and not isinstance(first_run, bool):
        raise VerifyRefusal(
            f"first_run must be True, False or None, got "
            f"{type(first_run).__name__} {first_run!r}. §1's first-run rule is "
            f"the one place a release can be verified LESS than its contract "
            f"asks, so the question takes a yes, a no, or 'derive it' — not a "
            f"value whose truthiness decides it. Pass None to let the "
            f"qualification ledger answer."
        )
    derived = first_run_for(qualified_set)
    if first_run is None:
        return derived
    if not first_run and derived:
        raise VerifyRefusal(
            f"this selection was asked for with first_run={first_run!r} while "
            f"the {FIRST_RUN_INSTRUMENT} contract "
            f"{contract_version_for(FIRST_RUN_INSTRUMENT)} is still "
            f"unqualified. §1 requires the first-run rule to upgrade the "
            f"effective requirement to calendar 'regardless of that default', "
            f"and §3 keeps the new scenario required until one real execution "
            f"is independently verified — so this argument's only possible "
            f"effect is to lower verification below what the contract asks. "
            f"Pass first_run=None and let it be derived, or qualify the "
            f"contract with qualified_instruments()."
        )
    return bool(first_run)


def select_instruments(
    release_claims,
    *,
    qualified: Iterable[str] = (),
    return_mode: Optional[str] = None,
    first_run: Optional[bool] = None,
) -> ClaimSelection:
    """§1 + §3: the one selector every reader calls.

    `qualified` names the instrument contracts that have EARNED exclusion by a
    real, independently verified execution (§3). An instrument a claim does not
    select but which is not yet qualified stays REQUIRED — that is the whole
    interlock, and it is why F1's own stronger three-agent scenario keeps
    release-harness required even for a patch release until it has passed once
    for real. A selector that dropped unqualified instruments would let a new
    contract exclude itself on the strength of never having run.

    `first_run` upgrades the effective return mode to `calendar` regardless of
    what the plan declared, per §1's first-run rule. Both modes are returned,
    because §1 requires binding the declared AND the effective one: a later
    reader has to be able to see that the upgrade happened rather than infer it.

    §1: "never a default that silently lowers verification." `first_run=None`
    — the default — DERIVES the answer from `qualified` (see `first_run_for`),
    so a caller that says nothing gets the true answer rather than the
    convenient one. `first_run=False` passed EXPLICITLY while the scenario
    contract is still unqualified is refused outright: that is not a caller
    declaring a fact, it is a caller overriding one, and the override's whole
    effect would be to drop a calendar return the contract requires.
    """
    claims = normalize_claims(release_claims)

    declared = str(return_mode or DEFAULT_RETURN_MODE).strip() or DEFAULT_RETURN_MODE
    if declared not in RETURN_MODES:
        raise VerifyRefusal(
            f"rehearsal_return_mode {declared!r} is not one of "
            f"{', '.join(RETURN_MODES)}"
        )

    qualified_set = qualified_names(qualified)

    first_run = _resolve_first_run(qualified_set, first_run)
    effective = "calendar" if first_run else declared

    reasons: dict = {}
    selected: list = []

    for name in BASELINE_INSTRUMENTS:
        selected.append(name)
        reasons[name] = "baseline: required by every release class"

    for claim in claims:
        for name in CLAIM_INSTRUMENTS[claim]:
            if name not in selected:
                selected.append(name)
            reasons[name] = f"selected by the {claim!r} claim"

    excluded: list = []
    unqualified: list = []
    for name in INSTRUMENTS:
        if name in selected:
            continue
        if name not in POLICY_EXCLUDABLE:
            #: Unreachable while BASELINE ∪ POLICY_EXCLUDABLE covers
            #: INSTRUMENTS, and deliberately loud rather than silently
            #: excluded if a later edit breaks that.
            selected.append(name)
            reasons[name] = "not claim-excludable; required"
            continue
        if name not in qualified_set:
            selected.append(name)
            unqualified.append(name)
            reasons[name] = (
                f"required: no claim selects {name}, but its contract "
                f"{contract_version_for(name)} has not earned first-run "
                f"qualification, so it cannot be excluded yet"
            )
            continue
        excluded.append(name)
        reasons[name] = (
            f"policy-excluded: no declared claim requires {name}, and its "
            f"contract {contract_version_for(name)} is first-run qualified"
        )

    ordered = tuple(n for n in INSTRUMENTS if n in selected)
    return ClaimSelection(
        claims=claims,
        selected=ordered,
        excluded=tuple(n for n in INSTRUMENTS if n in excluded),
        reasons=reasons,
        declared_return_mode=declared,
        effective_return_mode=effective,
        policy_version=CLAIM_POLICY_VERSION,
        historical=False,
        unqualified=tuple(n for n in INSTRUMENTS if n in unqualified),
        first_run=bool(first_run),
    )


def selection_for_plan(plan: dict, *, qualified: Iterable[str] = (),
                       first_run: Optional[bool] = None) -> ClaimSelection:
    """Read a locked plan mapping and evaluate its policy.

    The one entry point freeze, fire, the shadow ship and the harness checker
    all call, so that "which instruments does this release need" has exactly
    one answer per plan. A plan with no `release_claims` takes the historical
    path rather than being treated as an empty declaration — absent and empty
    mean different things here, and conflating them would silently re-tier
    every release written before F1.
    """
    if not isinstance(plan, dict):
        raise VerifyRefusal(
            f"a release plan must be a mapping, got {type(plan).__name__}"
        )
    claims, return_mode = declared_policy(plan)
    if claims is None:
        return historical_selection(qualified=qualified, first_run=first_run)
    return select_instruments(
        claims,
        qualified=qualified,
        return_mode=return_mode,
        first_run=first_run,
    )


# ---------------------------------------------------------------------------
# F1 §1 — who is allowed to have executed each instrument.
# ---------------------------------------------------------------------------

#: §1: "A standalone external-test remains human." "A first-minute claim is
#: never fulfilled by an automated agent claiming to be Mike." The rule is
#: per-instrument because the four instruments answer different questions and
#: only some of them can be answered by a machine at all.
#:
#: Each entry is measured, not assumed. Every value below is the mode the real
#: PASSING receipts in the two canonical journals carry:
#:
#:   full-validator   machine   v1.95 run.jsonl rows 49, 67; v1.96 rows 59, 73,
#:                              91. §1 fixes the instrument to node 4262d5fa,
#:                              which ran the release validation gate's
#:                              `compare` — a command, not a judgement. (That
#:                              tool was deleted with the old release path.)
#:   release-harness  agent     v1.95 row 75 (evidence f015fe026fe7).
#:                              Corroborated in production by
#:                              tropo-check-harness-receipt.py:146-152, which
#:                              already refuses any non-agent harness receipt:
#:                              "a machine-mode receipt here means something
#:                              synthesized it".
#:   external-test    human     v1.95 rows 91, 99; v1.96 rows 99, 108. The one
#:                              §1 states outright.
#:   cold-walk        human or  v1.95 rows 103, 108 (agent personas);
#:                    agent     v1.96 rows 111, 116 (the founder himself).
#:                              Both are real history, so both stay legal.
#:
#: Applies to PASSING receipts only, and that is a deliberate line: a `skipped`
#: receipt records that the instrument did NOT run (its mode describes the
#: excusal — human for a founder's, machine for a claim-policy exclusion per
#: §2), and a `fail` records a refusal rather than an execution — v1.95 row 73
#: is a real machine-written release-harness FAIL, and a rule that refused it
#: would be rewriting a completed release, which §1 forbids.
REQUIRED_EXECUTION_MODES = {
    "full-validator": ("machine",),
    "release-harness": ("agent",),
    "external-test": ("human",),
    "cold-walk": ("human", "agent"),
}


def execution_mode_ok(instrument: str, execution_mode: str, *,
                      verdict: str = "pass") -> bool:
    """Is this execution mode legal for this instrument's passing receipt?"""
    if str(verdict) != "pass":
        return True
    allowed = REQUIRED_EXECUTION_MODES.get(str(instrument))
    if not allowed:
        return True
    return str(execution_mode) in allowed


def assert_execution_mode(instrument: str, execution_mode: str, *,
                          verdict: str = "pass") -> None:
    """Refuse a PASS whose execution mode the instrument cannot have had."""
    if execution_mode_ok(instrument, execution_mode, verdict=verdict):
        return
    allowed = REQUIRED_EXECUTION_MODES[str(instrument)]
    raise VerifyRefusal(
        f"the {instrument} receipt reports a PASS in execution_mode "
        f"{execution_mode!r}, and {instrument} can only be executed "
        f"{' or '.join(allowed)} (§1). A receipt in the wrong mode does not "
        f"describe a weaker execution of this instrument — it describes "
        f"something else entirely, recorded under this instrument's name."
    )


#: WHY THERE IS NO AGENT-IDENTITY RULE ON THE RECEIPT'S `executor_or_attester`.
#: It was proposed (S2 review, "a human-mode external-test PASS whose executor
#: is an agent identity is accepted") and it is refuted by both canonical
#: journals: EVERY real external-test receipt names an agent as its attester.
#:
#:   v1.95 run.jsonl row 99   external-test PASS  mode human  executor metis-g123
#:   v1.96 run.jsonl row 108  external-test PASS  mode human  executor metis-g128
#:
#: `executor_or_attester` is the party that ATTESTED the row into the journal,
#: and on a human instrument that is the runtime writer acting after the
#: founder's signoff — never the founder's own hand. The human's name lives
#: where it can: `tested_by: mike` on the evidence (f015ab052267, and the run
#: folder's external-test-result.md) and `signed_by: mike-maziarz` on the
#: `human_signoff` event. §1's sentence is therefore enforced ON THE EVIDENCE by
#: the qualification ledger (`_qualify_one`, HUMAN_EXECUTED_INSTRUMENTS +
#: _AGENT_IDENTITY), which is the only reader that holds the record carrying the
#: fact. A rule here would refuse two completed releases, which §1 forbids in
#: the same breath ("no old lock, receipt or completed release is rewritten"),
#: and `test_the_mode_table_matches_every_real_passing_receipt` already records
#: that measuring-against-real-history discipline for the mode table.


# ---------------------------------------------------------------------------
# F1 §3 — the contract-version axis qualification is counted on.
# ---------------------------------------------------------------------------

#: §3: "The stronger F1 scenario is a new contract version and is UNQUALIFIED
#: at design time." This is that version. It is also `scenario_version` on a
#: receipt and on the harness's evidence record, which is how the two are held
#: to describing the same scenario.
SCENARIO_VERSION = "f1-three-agent.1"

#: §3: "Put the small contract-version-to-evidence mapping beside the existing
#: instrument policy, not in a new approval system." Qualification is per
#: (instrument, contract_version), never per instrument NAME — that is the
#: whole point of the mapping. `release-harness` names the new three-agent
#: scenario, so no historical evidence can reach it; `external-test` and
#: `cold-walk` are unchanged by F1, so §3's "Reuse historical evidence for
#: unchanged instrument contracts" applies to them and their real v1.95/v1.96
#: executions still count.
INSTRUMENT_CONTRACT_VERSIONS = {
    "release-harness": SCENARIO_VERSION,
    "external-test": "external-test.1",
    "cold-walk": "cold-walk.1",
}

#: What a receipt or record that names NO version was attesting. Only
#: release-harness has one, because only release-harness changed: the v1.95
#: agent-executed harness walk (evidence f015fe026fe7) is the seed of the OLD
#: contract and of nothing else. §3: "The design's dated historical inventory
#: is the initial seed, not a fabricated claim of F1 execution."
SUPERSEDED_CONTRACT_VERSIONS = {
    "release-harness": "release-harness.v1.95-agent-walk",
}

#: F1 §3 — WHICH INSTRUMENT A RECORD IS EVIDENCE FOR, measured per instrument
#: from the four records the ledger's own fixtures copy. Beside the contract
#: versions on purpose: these two tables answer the two halves of the same
#: question, "is this the right evidence", and a reader that has one needs the
#: other in the same screen.
#:
#: `_qualify_one` re-checked the record's run uid, candidate digest, executor
#: class, execution mode, contract version and that it is the record the receipt
#: CITES — and never that it is about THIS INSTRUMENT. Measured: point the
#: cold-walk receipt's evidence_ref at f015ab052267, the governed note for the
#: FOUNDER'S EXTERNAL TEST, and the cold-walk contract qualified — same run,
#: same bytes, a `created_by` that reads as an executor, a real cold-walk
#: signoff on node c6b61fb9. The harness's own test-run record f015fe026fe7
#: qualified it too. One instrument's evidence qualified a different
#: instrument, and qualification is what switches an instrument OFF for every
#: later release.
#:
#: What each real record carries, and nothing invented:
#:
#:   release-harness  f015fe026fe7   type: test-run, plus the two fields only a
#:                                   harness walk has: `harness_mode`
#:                                   ("agent-executed package-bound") and
#:                                   `journeys` (the four journey verdicts).
#:   external-test    external-test-result.md (bc6b17ec's own exit criterion —
#:                                   a run-folder artifact with no governed
#:                                   type) and the note f015ab052267:
#:                                   `tested_by`, `tested_artifact`,
#:                                   `tested_in`. The founder ran it, somewhere,
#:                                   against something.
#:   cold-walk        f0152fdb44ff   type: note, plus the walk's own shape:
#:                                   `personas`, `gates_passed`,
#:                                   `average_score`, `raw_walk_verdict`.
#:
#: One record in this tree DOES declare its instruments outright (census of
#: 5,647 frontmatter records, round-4 review): v1.96's founder-test note
#: f015cdc5b43e carries `evidence_for_instruments: [external-test, cold-walk]`,
#: and both of that release's receipts cite it — one body of evidence serving
#: two instruments, because the founder's own three cold rounds WERE the walk.
#: So the declaration path is today's path for v1.96 and the measured path is
#: v1.95's; §5's aggregate scenario evidence will use the declaration too.
#:
#: A declaration is read against the measurement, never instead of it: a
#: record that declares nothing is measured; a record that measures as nothing
#: is taken at its declared word; a record that measures as one instrument and
#: declares a set CONTAINING it is evidence for the declared set (v1.96's
#: note measures as external-test and declares both); and a record that
#: measures as one instrument and declares a set WITHOUT it is refused
#: outright — a harness test-run with `evidence_for_instruments: [cold-walk]`
#: added by hand is evidence for nothing this ledger will read. Only the
#: explicit `evidence_for_*` spellings count; a generic `instrument:` key is
#: too easy to mean something else and is not a declaration.
EVIDENCE_DECLARED_INSTRUMENT_FIELDS = ("evidence_for_instruments",
                                       "evidence_for_instrument")

#: The governed `type` each instrument's evidence uses. An empty tuple means the
#: instrument's evidence has no one type (external-test's is a run-folder
#: artifact), and a record declaring NO type is never refused on this axis —
#: the field set below is what carries the identification there.
EVIDENCE_IDENTITY_TYPES = {
    "release-harness": ("test-run",),
    "external-test": (),
    "cold-walk": ("note",),
}

#: The fields that identify what a record is evidence OF. Presence, never value:
#: `tested_by: sa.cold-boot` still identifies an external test — it identifies a
#: FRAUDULENT one, and refusing it is `_AGENT_IDENTITY`'s job one check later,
#: in words that say what is actually wrong.
EVIDENCE_IDENTITY_FIELDS = {
    "release-harness": ("harness_mode", "journeys"),
    "external-test": ("tested_by", "tested_artifact", "tested_in"),
    "cold-walk": ("personas", "gates_passed", "average_score",
                  "raw_walk_verdict"),
}

#: The instrument whose contract version the first-run rule is about (§1's
#: "first-run rule", §3's "the stronger F1 scenario").
FIRST_RUN_INSTRUMENT = "release-harness"

#: §5's two return-coverage labels, named here beside the contract versions so
#: the writer and the ledger share one spelling, exactly as RUN_SNAPSHOT_KEYS
#: does for the lock. §5 fixes the weaker one's wording outright: "Label this
#: coverage `fresh-context-return`, never `calendar-day-two`."
RETURN_COVERAGE_FRESH_CONTEXT = "fresh-context-return"
RETURN_COVERAGE_CALENDAR = "calendar-return"
#: The RETURN_MODES spelling, when evidence records the mode rather than the
#: coverage. One mapping, so the two vocabularies cannot drift into two rules.
RETURN_MODE_COVERAGE = {
    "fresh-context": RETURN_COVERAGE_FRESH_CONTEXT,
    "calendar": RETURN_COVERAGE_CALENDAR,
}

#: Where the scenario's aggregate evidence records what return it actually
#: performed (§5's required fields: "real execution times and requested return
#: date, per-stage outcomes").
EVIDENCE_RETURN_COVERAGE_FIELDS = ("return_coverage", "return_mode")
EVIDENCE_RETURN_CHECKPOINT_FIELDS = ("requested_return_date",
                                     "return_on_or_after",
                                     "return_checkpoint_date")
EVIDENCE_RETURN_DATE_FIELDS = ("actual_return_date", "return_date",
                              "returned_on", "return_completed_at")


def evidence_return_coverage(evidence: Optional[dict]) -> str:
    """Which return §5 label a piece of evidence records having achieved.

    Accepts either vocabulary on the same field set and normalizes to the two
    coverage labels, so evidence saying `return_mode: calendar` and evidence
    saying `return_coverage: calendar-return` are one fact, not two.
    """
    fields = evidence if isinstance(evidence, dict) else {}
    raw = _first_field(fields, EVIDENCE_RETURN_COVERAGE_FIELDS).lower()
    if not raw:
        return ""
    if raw in (RETURN_COVERAGE_CALENDAR, RETURN_COVERAGE_FRESH_CONTEXT):
        return raw
    return RETURN_MODE_COVERAGE.get(raw, raw)


def contract_version_for(instrument: str) -> str:
    """The CURRENT contract version an execution of this instrument must satisfy."""
    name = str(instrument)
    if name not in INSTRUMENT_CONTRACT_VERSIONS:
        raise VerifyRefusal(
            f"{name!r} has no versioned instrument contract. Only "
            f"{', '.join(INSTRUMENT_CONTRACT_VERSIONS)} can be claim-excluded, "
            f"so only they can earn — or fail to earn — qualification."
        )
    return INSTRUMENT_CONTRACT_VERSIONS[name]


def instrument_contract_versions() -> dict:
    """The live {claim-excludable instrument: contract version} map.

    §1 binds "its evaluated form and version" into the frozen payload, and §3
    resets qualification when a scenario is materially strengthened. Those two
    sentences only meet if the version whose qualification justified each
    exclusion is part of the bound form — otherwise a strengthened contract
    leaves a byte-identical binding and `assert_policy_unchanged` reports no
    change while every exclusion it authorized has lost its basis.
    """
    return {name: INSTRUMENT_CONTRACT_VERSIONS[name] for name in POLICY_EXCLUDABLE}


def evidence_contract_version(instrument: str, evidence: Optional[dict]) -> str:
    """Which contract version a piece of evidence attests.

    A record that declares a `scenario_version` is taken at its declared word
    (and then checked against the receipt by `scenario_version_ok`). A record
    that declares none attests the superseded version where one exists, and the
    current one where the contract never changed. Silence is read as "the
    contract of its day", never as "whatever is current now" — the second
    reading is exactly how a new scenario would qualify itself on old work.
    """
    fields = evidence if isinstance(evidence, dict) else {}
    declared = str(fields.get("scenario_version")
                   or fields.get("contract_version") or "").strip()
    if declared:
        return declared
    name = str(instrument)
    if name in SUPERSEDED_CONTRACT_VERSIONS:
        return SUPERSEDED_CONTRACT_VERSIONS[name]
    return INSTRUMENT_CONTRACT_VERSIONS.get(name, "")


def _names_any_field(fields: dict, names) -> bool:
    """Does this record carry any of these fields, with something in it?

    Presence, not truth: `average_score: 0` and `gates_passed: "0/9"` still
    identify a cold walk — a bad one. Empty string, empty container and absent
    are the three ways of saying nothing, and they are the only three.
    """
    for field in names:
        value = fields.get(field)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, tuple, dict, set)) and not value:
            continue
        return True
    return False


def evidence_instruments(evidence: Optional[dict]) -> tuple:
    """Which instrument(s) a record is evidence FOR (§3).

    A record that DECLARES its instruments is taken at its declared word, and
    the answer is intersected with this module's closed vocabulary so a
    declaration cannot invent an instrument. A record that declares none is
    MEASURED: an instrument is named when the record's governed `type` is one
    that instrument's evidence uses — or the record declares no type at all —
    AND the record carries at least one field only that instrument's evidence
    carries (EVIDENCE_IDENTITY_FIELDS, measured from the real records).

    Returns every instrument the record identifies, which is usually one and
    may be none. `_qualify_one` asks whether the instrument it is qualifying is
    in that tuple; the tuple itself is what lets the refusal name what the
    record actually IS instead of only what it is not.
    """
    fields = evidence if isinstance(evidence, Mapping) else {}

    #: The MEASURED identity: governed type plus the fields only that
    #: instrument's evidence carries.
    declared_type = str(fields.get("type") or "").strip()
    measured = []
    for name in POLICY_EXCLUDABLE:
        types = EVIDENCE_IDENTITY_TYPES.get(name, ())
        if types and declared_type and declared_type not in types:
            continue
        if _names_any_field(fields, EVIDENCE_IDENTITY_FIELDS.get(name, ())):
            measured.append(name)

    #: The DECLARED identity, if the record carries one.
    declared = None
    for key in EVIDENCE_DECLARED_INSTRUMENT_FIELDS:
        raw = fields.get(key)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        values = ([raw] if isinstance(raw, str)
                  else list(raw) if isinstance(raw, (list, tuple, set))
                  else [raw])
        wanted = {str(v).strip() for v in values}
        declared = tuple(name for name in INSTRUMENTS if name in wanted)
        break

    if declared is None:
        return tuple(measured)
    if not measured:
        return declared
    #: Both present: the declaration may EXTEND what the record measurably is
    #: (v1.96's note: measured external-test, declared both), never CONTRADICT
    #: it. A record whose shape says release-harness and whose frontmatter
    #: says cold-walk is evidence for nothing this ledger will read.
    if all(name in declared for name in measured):
        return declared
    return ()


def scenario_version_ok(receipt, evidence: Optional[dict]) -> bool:
    """Do the receipt and its evidence describe the SAME scenario version?

    §3: "Code must check the evidence it cites." Both silent is agreement (a
    pre-F1 pair, neither claiming a version); both equal is agreement; one side
    claiming a version the other does not is a receipt whose word about which
    scenario ran cannot be confirmed, and an unconfirmed claim is not evidence.
    """
    if isinstance(receipt, Receipt):
        claimed = receipt.scenario_version
    elif isinstance(receipt, dict):
        claimed = str(receipt.get("scenario_version") or "").strip()
    else:
        return False
    fields = evidence if isinstance(evidence, dict) else {}
    recorded = str(fields.get("scenario_version")
                   or fields.get("contract_version") or "").strip()
    return claimed == recorded


# ---------------------------------------------------------------------------
# F1 §3 — the qualification ledger. The ONLY legitimate producer of `qualified`.
#
# §3's three legs, and none of them is optional:
#   1. the canonical run journal          (a real receipt, on a real run)
#   2. resolvable execution evidence      (the record the receipt points at)
#   3. independent verification           (someone other than the producer
#                                          checked that record)
#
# and its four disqualifiers, each of which has a branch below: "a PASS word by
# itself, unit fixture, local-fake rehearsal or skipped row does not qualify".
#
# The ledger never trusts the receipt's word about its own evidence. The caller
# supplies a resolver per instrument — the real production resolvers, e.g.
# tropo-check-harness-receipt.py:resolve_evidence — and the ledger then
# re-checks the returned record itself: that it is the record the receipt CITES
# (uid vs `evidence_ref`), that it is evidence FOR THIS INSTRUMENT
# (`evidence_instruments`, EVIDENCE_IDENTITY_FIELDS), and then its declared
# result, run uid, candidate digest, executor class, execution mode, contract
# version and return coverage.
#
# WHAT THAT DOES NOT MAKE THE LEDGER, said plainly because the sentence that
# stood here claimed it did ("a resolver that is lax … cannot manufacture a
# qualification here") and a reviewer refuted it in one page of code. This
# module has no I/O by construction, so it cannot open the vault: EXISTENCE and
# PROVENANCE of the evidence record are the RESOLVER's word, and a resolver that
# returns an invented mapping with a uid the receipt happens to cite is believed.
# The resolver is therefore the trust boundary, and every call site that
# supplies one must be reviewed as such — pass the production reader
# (tropo-check-harness-receipt.py:resolve_evidence and its siblings), never a
# lambda that builds a record. What the ledger does hold is the CONSISTENCY of
# that record with the receipt and the journal, which is what catches a real
# resolver pointed at the wrong instrument, a stale record, or a doctored one.
# ---------------------------------------------------------------------------

#: Where a piece of evidence records the run and the bytes it covers. Both
#: spellings are real: governed test-run records use `release_pipeline_run_uid`
#: + `package_sha256` (f015fe026fe7), notes carried as evidence also record
#: `candidate_sha256` (f015ab052267, f0152fdb44ff).
EVIDENCE_RUN_FIELDS = ("release_pipeline_run_uid", "release_run_uid")
EVIDENCE_DIGEST_FIELDS = ("package_sha256", "candidate_sha256")

#: Where a piece of evidence records ITS OWN RESULT, held to the same
#: absence-is-not-agreement rule as the run and digest fields one line up.
#:
#: The single-field read this replaces (`verdict` or `outcome`, and an empty
#: value short-circuited the check) meant evidence that spelled its failure
#: anywhere else qualified the contract: `result: fail`, `final_verdict:
#: FAILED`, `scenario_result: timeout` with the `verdict` key simply absent was
#: read as no objection. §5's aggregate schema requires a "final verdict" field
#: whose exact spelling is not yet fixed, so this is not a hypothetical name.
#: Every listed field is checked and ALL of them must be passing — a record that
#: says pass in one place and fail in another is not evidence of a pass.
#:
#: Measured against what the real records carry: `verdict: pass_with_findings`
#: (f015fe026fe7), `verdict: pass` (f0152fdb44ff, f015ab052267), `outcome: PASS`
#: (the run folder's external-test-result.md). Deliberately NOT listed:
#: `raw_walk_verdict`, which f0152fdb44ff carries as SHIP-BLOCKED beside the
#: dispositioned verdict on purpose — the record keeps the raw finding visible,
#: and reading it as the result would refuse a completed release.
EVIDENCE_VERDICT_FIELDS = ("verdict", "outcome", "final_verdict", "result",
                           "scenario_result")

#: When a piece of evidence says it was produced. One spelling for both readers
#: that need it: the `now` guard, and the ordering rule that keeps an
#: independent verification from pre-dating the evidence it verifies.
EVIDENCE_DATE_FIELDS = ("run_date", "created", "tested_at")

#: Where each instrument's evidence records WHO EXECUTED it, in the order the
#: field should be believed. Measured against the three real records: the
#: harness names `executed_by: sa.release-test-harness` (f015fe026fe7), the
#: external test names `tested_by: mike` (the run folder's
#: external-test-result.md, the artifact bc6b17ec's exit criterion declares),
#: and the cold walk names its dispatcher (f0152fdb44ff).
#:
#: `signed_by` is deliberately absent from every list: the signer is the
#: independent VERIFIER, not the executor, and reading it as the executor would
#: make the founder's signoff verify itself.
EVIDENCE_EXECUTOR_FIELDS = {
    "release-harness": ("executed_by", "owner", "agent"),
    "external-test": ("tested_by", "signed_off_by", "executed_by", "owner"),
    "cold-walk": ("executed_by", "operator", "tested_by", "created_by", "author"),
}

#: Who PRODUCED the evidence record — the party §3's independent verification
#: has to be independent OF. The runtime's own step-verifier applies the same
#: test in the same words (v1.95 run.jsonl row 107: "human_signoff found …
#: independent of executor 'metis-g123'").
EVIDENCE_PRODUCER_FIELDS = ("executed_by", "recorded_by", "created_by",
                            "author", "operator", "owner")

#: The executor class each instrument's evidence must name. Only the harness
#: has a fixed one, and it is not invented here: it is the pair
#: tropo-check-harness-receipt.py:185-191 already enforces ("Evidence the
#: harness did not produce cannot show the harness ran"). An empty tuple means
#: any non-empty executor, subject to the shape rule below.
EVIDENCE_EXECUTOR_CLASSES = {
    "release-harness": ("sa.release-test-harness", "24b57c2a"),
    "external-test": (),
    "cold-walk": (),
}

#: §1: "A first-minute claim is never fulfilled by an automated agent claiming
#: to be Mike." Enforced by SHAPE rather than by a list of person names: an agent
#: identity in this Studio is either a session-agent slug (`sa.*`) or a
#: generation-stamped executive slug (`metis-g123`, `argus-a178`, `talos-t68`).
#: A human principal (`mike`, `mike-maziarz`) matches neither.
_AGENT_IDENTITY = re.compile(r"^(?:sa\.[a-z0-9.\-]+|[a-z]+-[a-z]\d{1,4})$")

#: Instruments whose evidence a machine agent may not have produced.
HUMAN_EXECUTED_INSTRUMENTS = ("external-test",)

#: An evidence record's own verdict, when it declares one. `pass_with_findings`
#: is the real shape of both historical harness records; `fail` and `skipped`
#: are the two that must never qualify anything.
EVIDENCE_PASS_VERDICTS = ("pass", "pass_with_findings", "accepted")

#: §3: a "local-fake rehearsal" or a "unit fixture" never qualifies. §5 says the
#: same thing from the other side: "Fake adapters exercise orchestration tests
#: but can never emit qualifying agent-mode evidence."
_FAKE_EVIDENCE_MARKERS = ("local-fake", "local_fake", "fake", "synthetic",
                          "simulated", "fixture", "dry-run", "dry_run")
_FAKE_EVIDENCE_FLAGS = ("fixture", "test_fixture", "synthetic", "local_fake",
                        "fake", "simulated")

#: What an independent verification must say to count.
VERIFICATION_PASS_WORDS = ("pass", "accepted", "verified")

#: When it says it. Required, because §3's third leg with no time on it accepted
#: a signoff dated 2020-01-01 as the independent verification of an execution
#: dated 2026-09-11. The journal shape always carries `ts`; a caller-supplied
#: record has to say when too, for the same reason.
VERIFICATION_TIME_FIELDS = ("ts", "at", "signed_at", "verified_at",
                            "timestamp", "completed_at", "created")


@dataclass(frozen=True)
class QualificationRecord:
    """One line of §3's inventory: can this instrument be excluded, and why not.

    §3 opens with "Inventory every instrument that can be excluded", so the
    ledger's primary form is the inventory and the frozenset is a view of it.
    The reason is not decoration: an instrument that stays required has to be
    able to tell the release driver what would change that, and a set has no
    room to say it.
    """

    instrument: str
    contract_version: str
    qualified: bool
    reason: str
    evidence_uid: str = ""
    verified_by: str = ""

    def as_dict(self) -> dict:
        return {
            "instrument": self.instrument,
            "contract_version": self.contract_version,
            "qualified": self.qualified,
            "reason": self.reason,
            "evidence_uid": self.evidence_uid,
            "independently_verified_by": self.verified_by,
        }


def _receipt_payloads(rows):
    """Every release-verification-receipt payload in a canonical journal.

    Accepts both shapes the tree actually holds: a bare receipt mapping, and a
    run.jsonl event row carrying one under `data`.
    """
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        if str(row.get("receipt_kind") or "") == RECEIPT_KIND:
            yield row, row
            continue
        data = row.get("data")
        if isinstance(data, dict) and str(data.get("receipt_kind") or "") == RECEIPT_KIND:
            yield data, row


def _first_field(record: dict, fields) -> str:
    for field in fields:
        value = str(record.get(field) or "").strip()
        if value:
            return value
    return ""


def _looks_fabricated(evidence: dict) -> str:
    """Name the marker that makes this evidence a rehearsal of evidence.

    F1 step 8: the SAGA rehearsal card (the release facade's `rehearse`, the
    fire's checkpoint progression driven against local fakes) is named for what
    it is when it is offered as instrument evidence. It shares the word
    "rehearsal" with the three-agent candidate rehearsal and nothing else: it
    carries a `saga_id` and `checkpoints_performed`, which no instrument's
    evidence does, and its `mode` is the scorecard schema's `rehearsal`. It
    qualifies no instrument, and the refusal says which fake it was.
    """
    if "saga_id" in evidence and "checkpoints_performed" in evidence:
        return "saga-rehearsal-card (the fire's checkpoint progression against local fakes)"
    for flag in _FAKE_EVIDENCE_FLAGS:
        if evidence.get(flag) is True:
            return flag
    for key in ("harness_mode", "adapter", "mode", "execution_kind", "source"):
        value = str(evidence.get(key) or "").lower()
        for marker in _FAKE_EVIDENCE_MARKERS:
            if marker in value:
                return f"{key}={value!r}"
    return ""


def _verification_fields(record) -> dict:
    """Flatten a verification record or journal row into one readable mapping."""
    if not isinstance(record, dict):
        return {}
    flat = {k: v for k, v in record.items() if k not in ("data", "evidence")}
    data = record.get("data")
    if isinstance(data, dict):
        for k, v in data.items():
            if k != "evidence":
                flat[k] = v
        nested = data.get("evidence")
        if isinstance(nested, dict):
            flat.update(nested)
    nested = record.get("evidence")
    if isinstance(nested, dict):
        flat.update(nested)
    return flat


#: Where a journal row names the release run it belongs to. Measured, because
#: the two canonical journals carry TWO trace families each and only one of them
#: is the run's own uid: the release writer's rows (every receipt) carry
#: `trace_id: f015af4a6a0a` — the run uid itself — while the workflow runtime's
#: rows, INCLUDING every `human_signoff`, carry the workflow trace
#: (f015637f34b1) and name the run only on `run_created`
#: (`data.pipeline_run_uid`). Reading both spellings is what lets one journal's
#: two trace families resolve to one run.
ROW_RUN_FIELDS = ("release_run_uid", "pipeline_run_uid", "run_uid", "run")


def _row_named_run(row) -> str:
    """The release run a journal row names, at the row or in its payload."""
    if not isinstance(row, dict):
        return ""
    named = _first_field(row, ROW_RUN_FIELDS)
    if named:
        return named
    data = row.get("data")
    return _first_field(data, ROW_RUN_FIELDS) if isinstance(data, dict) else ""


def _run_trace_ids(rows, run_uid: str) -> set:
    """Every trace id this journal binds to `run_uid`.

    §3's third leg has to belong to the run it verifies. The rows that could
    supply it — `human_signoff` — carry neither the run uid nor the evidence
    record, so the binding has to be reconstructed: a trace is this run's when
    some row on it names this run. `run_created` is that row in both canonical
    journals, and the run's own uid is always a trace of its own receipts.
    """
    run = str(run_uid or "").strip()
    traces = {run} if run else set()
    for row in rows or ():
        if _row_named_run(row) == run and run:
            trace = str((row or {}).get("trace_id") or "").strip()
            if trace:
                traces.add(trace)
    return traces


def _journal_verification(rows, instrument: str, evidence_uid: str,
                          run_uid: str = "", traces=None):
    """The independent verification the canonical journal already holds.

    §3 names the run journal first, and the journal is where both real shapes
    live, so a caller that passes no separate verification record is not
    guessed at — it is read:

      · a step-scoped `human_signoff` on the instrument's own node (v1.95 rows
        86/94 for external-test, row 105 for cold-walk), which the runtime
        itself already requires to be signed by a principal independent of the
        executor; or
      · a `verification_receipt` on that node naming the evidence record (v1.95
        row 74: "evidence f015fe026fe7: executed_by=sa.release-test-harness …
        run+package cross-checks match").

    WHAT THE WEAKER SHAPE DOES AND DOES NOT PROVE, said here because a reader
    is otherwise told "independently verified" about a step gate. A
    `human_signoff` row carries `{verdict, step, signed_by,
    signer_principal_uid}` and nothing else: it does not name the evidence
    record, does not restate the instrument's verdict, and does not distinguish
    which of several executions on that node it refers to (v1.95's bc6b17ec
    carries three of them, the first two written before the external-test
    receipt reported FAIL at row 91). It is accepted anyway, deliberately: it is
    the only independent human attestation the runtime emits for a human-gated
    instrument, and refusing it would make the two instruments §1 makes human
    unqualifiable in principle — but what it is gets named in
    QualificationRecord.reason, and the ledger will not take one that pre-dates
    the evidence. The stronger binding §3 wants is the verification_receipt
    shape, and when a caller supplies one it is used in preference.

    The LAST matching row on the node wins, not the first: a node's later
    signoff is the one that stands, and v1.95's bc6b17ec proves why — its first
    two signoffs preceded a FAIL.

    AND IT MUST BELONG TO THIS RUN. The match used to be on `step` alone, so a
    signoff from ANOTHER release on the same node qualified this one: strip
    v1.95's own cold-walk signoffs, splice in v1.96's rows on node c6b61fb9, and
    the ledger reported cold-walk "independently verified … via an accepted step
    gate" on a signoff belonging to run f0159c8504a2. A multi-journal `rows` is
    not exotic — §3 asks callers to "Reuse historical evidence for unchanged
    instrument contracts" — and this module's own rule for receipts, 1100 lines
    up, is the opposite one: "Evidence from another release does not transfer."
    A row that names a different run is skipped; a row that names none has to
    sit on a trace this journal binds to this run (see `_run_trace_ids`).
    """
    node = INSTRUMENT_NODES.get(instrument)
    run = str(run_uid or "").strip()
    cohort = set(traces or ())
    #: THE LATEST IN-SCOPE VERIFICATION DECIDES, WHATEVER IT SAYS. This used to
    #: skip every non-passing row before choosing, so a verification_receipt
    #: that later FAILED the same evidence on the same node and run left the
    #: earlier signoff standing and the contract qualified on retracted
    #: verification (Argus A179's spot check, f015477b850b, reproduced on a
    #: copy of v1.95's journal). Now the last row in scope is the one that
    #: stands: a pass verifies, a fail supersedes, and a row naming OTHER
    #: evidence or ANOTHER run never reaches this decision at all.
    latest = None
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        if str(row.get("step") or "") != str(node):
            continue
        if run:
            named_run = _row_named_run(row)
            if named_run:
                if named_run != run:
                    continue
            elif str(row.get("trace_id") or "").strip() not in cohort:
                continue
        event = str(row.get("event") or row.get("event_type") or "")
        if event not in ("human_signoff", "verification_receipt"):
            continue
        flat = _verification_fields(row)
        if event == "verification_receipt":
            named = str(flat.get("ref") or flat.get("evidence_ref")
                        or flat.get("evidence_uid") or "").strip()
            if not evidence_uid or named != evidence_uid:
                continue
        latest = (row, str(flat.get("verdict") or "").lower())
    if latest is None:
        return None
    row, verdict = latest
    return row if verdict in VERIFICATION_PASS_WORDS else None


def _independent_verification_record(independent_verification, instrument,
                                     receipt, evidence, rows, run_uid="",
                                     traces=None):
    """Resolve §3's third leg for one instrument, from the caller or the journal.

    The journal is read only when the caller supplied NOTHING. A caller that
    supplies a verification source and gets nothing back has been told there is
    no independent verification, and falling back to the journal there would
    overrule the very check the caller asked for — the shape that makes a
    negative answer unreachable.
    """
    if independent_verification is None:
        return _journal_verification(
            rows, instrument, str((evidence or {}).get("uid") or "").strip(),
            run_uid=run_uid, traces=traces)
    supplied = independent_verification
    if isinstance(supplied, dict):
        keys = set(supplied)
        if keys and keys <= set(POLICY_EXCLUDABLE):
            supplied = supplied.get(instrument)
    if callable(supplied):
        supplied = supplied(instrument, receipt, evidence)
    return supplied


def _qualify_one(instrument, payloads, resolver, independent_verification,
                 rows, now):
    """§3 for ONE instrument, against the real rows and the real evidence."""
    version = contract_version_for(instrument)
    fail = lambda why, **kw: QualificationRecord(  # noqa: E731 - local shorthand
        instrument=instrument, contract_version=version, qualified=False,
        reason=why, **kw)

    if resolver is None:
        return fail(
            f"no evidence resolver was supplied for {instrument}, so nothing "
            f"could be resolved. §3 qualifies on resolvable execution "
            f"evidence; an unresolved receipt is a PASS word by itself.")
    if not callable(resolver):
        raise VerifyRefusal(
            f"the evidence resolver for {instrument} is not callable; it must "
            f"be callable(receipt_dict) -> evidence mapping or None")

    mine = [(raw, row) for raw, row in payloads
            if str(raw.get("instrument") or "") == instrument]
    if not mine:
        return fail(f"no {instrument} receipt on this journal at all")

    #: §2's RECEIPT PRECEDENCE, applied here too — the ledger used to walk the
    #: journal in file order and qualify on the FIRST row that passed, so a
    #: journal holding
    #:
    #:     cold-walk PASS  @ 01:46   (real evidence, real signoff)
    #:     cold-walk FAIL  @ 09:30   (the re-run that found the defect)
    #:
    #: qualified the contract on a pass that same journal had retracted, and
    #: `resolve_receipt_set` — the reader that owns precedence — refused the
    #: identical history one function away. Qualification is what switches an
    #: instrument OFF for every later release, so reading a superseded pass here
    #: is §2's "choosing a lighter class must not erase a known failure" with a
    #: longer fuse than the gate's.
    #:
    #: One history PER RUN, latest-completed governs, and only that winner may
    #: qualify. Per run rather than over everything, because §3 invites callers
    #: to hand this function several journals ("Reuse historical evidence for
    #: unchanged instrument contracts") and a later release's row must not
    #: retract an earlier release's completed evidence — the runs are separate
    #: histories, exactly as `resolve_receipt_set` treats them.
    histories: dict = {}
    for raw, row in mine:
        histories.setdefault(str(raw.get("release_run_uid") or ""), []).append((raw, row))

    why = f"no {instrument} receipt on this journal qualifies {version}"
    for run_uid, history in histories.items():
        history.sort(key=lambda pair: str(pair[0].get("completed_at") or ""))
        raw, _row = history[-1]
        earlier_passes = [pair for pair in history[:-1]
                          if str(pair[0].get("verdict") or "") == "pass"]
        try:
            receipt = validate_receipt(raw, enforce_execution_mode=True)
        except VerifyRefusal as exc:
            why = f"a {instrument} receipt was refused: {exc}"
            continue

        if receipt.verdict != "pass":
            why = (
                f"the {instrument} receipt standing for run "
                f"{receipt.release_run_uid} reports {receipt.verdict!r}"
                + (f", excused by {receipt.authorized_by}" if receipt.verdict == "skipped" else "")
                + (f" and supersedes the earlier PASS at "
                   f"{earlier_passes[-1][0].get('completed_at')}"
                   if earlier_passes else "")
                + f". §3: a skipped row does not qualify, and neither does a "
                f"failure — qualification is earned by a real successful run.")
            continue

        try:
            evidence = resolver(dict(raw))
        except Exception as exc:  # a resolver's refusal IS a non-qualification
            why = (f"the {instrument} evidence did not resolve: "
                   f"{type(exc).__name__}: {exc}")
            continue
        if evidence is None:
            why = (f"the {instrument} receipt's evidence_ref "
                   f"{receipt.evidence_ref!r} resolved to nothing. A receipt "
                   f"pointing at nothing is a claim, not evidence.")
            continue
        if not isinstance(evidence, dict):
            why = (f"the {instrument} evidence resolver returned "
                   f"{type(evidence).__name__}, not a mapping")
            continue

        #: §3: "Code must check the evidence it cites" — and CITES is the load
        #: bearing word. The resolver is handed the receipt and hands back a
        #: record; nothing made the record the one the RECEIPT names, so a
        #: resolver returning an invented mapping (uid f015deadbeef, run and
        #: digest copied off the receipt it was given) satisfied every
        #: consistency check below and qualified the contract against a vault
        #: holding no records at all. A record that declares a uid must be the
        #: uid the receipt points at. A record that declares none — the external
        #: test's `file:<run_folder>/external-test-result.md`, which is a file
        #: rather than a governed entry — cannot be bound this way, and the
        #: module header says so where a reader will see it.
        claimed_uid = str(evidence.get("uid") or "").strip()
        if claimed_uid and claimed_uid not in str(receipt.evidence_ref):
            why = (f"the {instrument} receipt cites evidence "
                   f"{receipt.evidence_ref!r} and the resolver returned record "
                   f"{claimed_uid!r}. A record the receipt does not name is not "
                   f"the evidence it cites, whatever it says inside.")
            continue

        marker = _looks_fabricated(evidence)
        if marker:
            why = (f"the {instrument} evidence declares {marker}. §3: a unit "
                   f"fixture or local-fake rehearsal does not qualify anything.")
            continue

        #: §3 again, and the half `cites` does not cover: the record has to be
        #: evidence OF THIS INSTRUMENT. Everything below this line checks that
        #: the record AGREES WITH THE RECEIPT — same run, same bytes, same mode,
        #: same scenario — and a record about a different instrument on the same
        #: release agrees with all of it. Measured: the founder's external-test
        #: note f015ab052267 and the harness's test-run record f015fe026fe7 each
        #: qualified the COLD-WALK contract through the real cold-walk resolver,
        #: because the run, the digest, the executor field and the node's signoff
        #: are shared facts of one release and none of them is the instrument.
        #:
        #: Placed BEFORE the executor, mode and scenario checks deliberately: a
        #: substituted record usually trips one of those too, and "the evidence
        #: records execution_mode 'agent' and its receipt says 'human'" sends the
        #: operator to fix a mode on a record that should never have been read
        #: for this instrument at all. EVIDENCE_IDENTITY_FIELDS holds the table.
        identified = evidence_instruments(evidence)
        if instrument not in identified:
            why = (f"the {instrument} receipt cites evidence "
                   f"{claimed_uid or receipt.evidence_ref!r} and that record is "
                   + (f"evidence for {', '.join(identified)}"
                      if identified else
                      "evidence for no instrument this module counts")
                   + f", not for {instrument}. §3 qualifies a contract on a real "
                   f"successful execution OF THAT INSTRUMENT; a record about "
                   f"another one carries the same run, the same bytes and the "
                   f"same signoff node, and none of that makes it this "
                   f"instrument's result.")
            continue

        #: Absence is not agreement here either (same rule as the run and
        #: digest checks below, and for the same reason): silence about the
        #: result is not a passing result, and a failure spelled in any of the
        #: recognised fields is a failure.
        declared_verdicts = [(field, str(evidence.get(field) or "").strip())
                             for field in EVIDENCE_VERDICT_FIELDS
                             if str(evidence.get(field) or "").strip()]
        if not declared_verdicts:
            why = (f"the {instrument} evidence records no result in any of "
                   f"{', '.join(EVIDENCE_VERDICT_FIELDS)}. Evidence that does "
                   f"not say how it came out cannot qualify an exclusion; "
                   f"absence is not agreement.")
            continue
        failing = [(field, value) for field, value in declared_verdicts
                   if value.lower() not in EVIDENCE_PASS_VERDICTS]
        if failing:
            field, value = failing[0]
            why = (f"the {instrument} evidence records {field} {value!r}; "
                   f"evidence of a failure cannot qualify an exclusion")
            continue

        recorded_run = _first_field(evidence, EVIDENCE_RUN_FIELDS)
        if recorded_run != receipt.release_run_uid:
            why = (f"the {instrument} evidence names run "
                   f"{recorded_run or '(unset)'} but the receipt claims "
                   f"{receipt.release_run_uid}; absence is not agreement")
            continue

        recorded_digest = _first_field(evidence, EVIDENCE_DIGEST_FIELDS)
        if recorded_digest != receipt.candidate_sha256:
            why = (f"the {instrument} evidence covers bytes "
                   f"{(recorded_digest or '(unset)')[:12]} but the receipt "
                   f"claims {receipt.candidate_sha256[:12]}; whatever that "
                   f"evidence describes, it is not this execution")
            continue

        executor = _first_field(evidence, EVIDENCE_EXECUTOR_FIELDS.get(instrument, ()))
        if not executor:
            why = (f"the {instrument} evidence names no executor, so it cannot "
                   f"show who ran the instrument")
            continue
        allowed_classes = EVIDENCE_EXECUTOR_CLASSES.get(instrument, ())
        if allowed_classes and executor not in allowed_classes:
            why = (f"the {instrument} evidence was produced by {executor!r}, "
                   f"not {' or '.join(allowed_classes)}. Evidence the "
                   f"instrument's own executor did not produce cannot show it "
                   f"ran.")
            continue
        if instrument in HUMAN_EXECUTED_INSTRUMENTS and _AGENT_IDENTITY.match(executor):
            why = (f"the {instrument} evidence names {executor!r}, an agent "
                   f"identity. §1: a first-minute claim is never fulfilled by "
                   f"an automated agent claiming to be Mike.")
            continue

        declared_mode = str(evidence.get("execution_mode") or "").strip()
        if declared_mode and declared_mode != receipt.execution_mode:
            why = (f"the {instrument} evidence records execution_mode "
                   f"{declared_mode!r} and its receipt says "
                   f"{receipt.execution_mode!r}")
            continue

        if not scenario_version_ok(receipt, evidence):
            why = (f"the {instrument} receipt and its evidence disagree about "
                   f"which scenario version ran "
                   f"({receipt.scenario_version or '(unstated)'} vs "
                   f"{evidence.get('scenario_version') or '(unstated)'})")
            continue

        attested = evidence_contract_version(instrument, evidence)
        if attested != version:
            why = (f"the {instrument} evidence attests contract {attested}, "
                   f"and the current contract is {version}. §3: a new contract "
                   f"version is unqualified until one real successful execution "
                   f"of THAT version is independently verified.")
            continue

        #: §5/§6 — the return the evidence ACTUALLY performed, for the one
        #: contract whose qualification is a day-two claim. §5: "One independent
        #: real-calendar return is required to qualify the new day-two contract
        #: initially." §6: "Calendar evidence must additionally show the real
        #: return date at or after the checkpoint date and a successful fresh
        #: context. A fresh-context PASS cannot fulfill calendar mode."
        #:
        #: Without this the ledger qualified the calendar-required three-agent
        #: contract on a walk that explicitly did not do a calendar return — and
        #: because qualifying it also switches the first-run rule off, the same
        #: step both retired the instrument from every later patch release and
        #: removed the upgrade that would have demanded the return.
        if instrument == FIRST_RUN_INSTRUMENT:
            coverage = evidence_return_coverage(evidence)
            if coverage != RETURN_COVERAGE_CALENDAR:
                why = (f"the {instrument} evidence records return coverage "
                       f"{coverage or '(unstated)'}, and {version} can only be "
                       f"qualified by {RETURN_COVERAGE_CALENDAR}. §5: one "
                       f"independent real-calendar return is required to "
                       f"qualify the new day-two contract initially; a "
                       f"{RETURN_COVERAGE_FRESH_CONTEXT} PASS cannot fulfil "
                       f"calendar mode (§6).")
                continue
            checkpoint = _first_field(evidence, EVIDENCE_RETURN_CHECKPOINT_FIELDS)[:10]
            returned = _first_field(evidence, EVIDENCE_RETURN_DATE_FIELDS)[:10]
            if not checkpoint or not returned:
                why = (f"the {instrument} evidence claims "
                       f"{RETURN_COVERAGE_CALENDAR} but records "
                       f"{'no checkpoint date' if not checkpoint else ''}"
                       f"{' and ' if not checkpoint and not returned else ''}"
                       f"{'no real return date' if not returned else ''}. §6 "
                       f"requires calendar evidence to show the real return "
                       f"date at or after the checkpoint date; a claim of a "
                       f"calendar return that names no dates is the word again.")
                continue
            if returned < checkpoint:
                why = (f"the {instrument} evidence returned on {returned}, "
                       f"before its checkpoint date {checkpoint}. §6: the real "
                       f"return date must be at or after the checkpoint — an "
                       f"incomplete future-date checkpoint cannot fulfil either "
                       f"completed return claim.")
                continue

        if now:
            stamp = _first_field(evidence, EVIDENCE_DATE_FIELDS)
            if stamp and str(stamp) > str(now):
                why = (f"the {instrument} evidence is dated {stamp}, after "
                       f"{now}. Evidence of an execution that has not happened "
                       f"yet is not evidence.")
                continue

        verification = _independent_verification_record(
            independent_verification, instrument, dict(raw), evidence, rows,
            run_uid=receipt.release_run_uid,
            traces=_run_trace_ids(rows, receipt.release_run_uid))
        if not verification:
            why = (f"no independent verification of the {instrument} evidence "
                   f"was found on run {receipt.release_run_uid}. §3 requires "
                   f"the journal, the resolvable evidence AND independent "
                   f"verification; two of three is not qualification, and a "
                   f"signoff belonging to another release does not transfer.")
            continue
        flat = _verification_fields(verification)
        if str(flat.get("verdict") or flat.get("outcome") or "").lower() \
                not in VERIFICATION_PASS_WORDS:
            why = (f"the independent verification of the {instrument} evidence "
                   f"records {flat.get('verdict') or flat.get('outcome')!r}")
            continue
        verified_by = _first_field(flat, ("verified_by", "signed_by", "verifier",
                                          "actor", "attester"))
        if not verified_by:
            why = (f"the independent verification of the {instrument} evidence "
                   f"names nobody; an unsigned verification verifies nothing")
            continue
        producer = _first_field(evidence, EVIDENCE_PRODUCER_FIELDS)
        #: Independent OF THE PRODUCER of the record, always — a harness that
        #: verifies its own walk has verified nothing. Independent of the
        #: EXECUTOR too, except for the instruments §1 makes human: the founder
        #: runs the external test and the founder signs it, and demanding a
        #: second human there would refuse the only shape that instrument has
        #: ever had.
        self_checkers = {producer} if instrument in HUMAN_EXECUTED_INSTRUMENTS \
            else {producer, executor}
        if verified_by in self_checkers - {""}:
            why = (f"the {instrument} evidence was verified by {verified_by!r}, "
                   f"who produced it. Independent means the party that made the "
                   f"claim is not the party that checked it.")
            continue
        named = str(flat.get("ref") or flat.get("evidence_ref")
                    or flat.get("evidence_uid") or "").strip()
        evidence_uid = str(evidence.get("uid") or "").strip()
        step = str(flat.get("step") or "").strip()
        if named and evidence_uid and named != evidence_uid:
            why = (f"the independent verification names evidence {named!r}, "
                   f"not {evidence_uid!r}")
            continue
        if not named and step != INSTRUMENT_NODES.get(instrument):
            why = (f"the independent verification of {instrument} binds to "
                   f"neither its evidence record nor its node "
                   f"{INSTRUMENT_NODES.get(instrument)}")
            continue

        #: WHEN it was verified. §3's third leg carried no time at all, so a
        #: signoff dated 2020-01-01 qualified an execution dated 2026-09-11.
        #: The rule is anchored to the EVIDENCE, not to the receipt, and that is
        #: measured rather than chosen: the runtime writes the human_signoff
        #: FIRST and the receipt as its consequence (v1.95 rows 94/99 — signoff
        #: 01:06:40Z, receipt started_at 01:06:43Z; rows 105/108 the same three
        #: seconds apart), so "the verification must post-date the receipt"
        #: would refuse every real human-gated instrument this Studio has ever
        #: run. Compared at day granularity, because these two stamps come from
        #: different writers and an hours-level skew is not a finding.
        verified_at = _first_field(flat, VERIFICATION_TIME_FIELDS)
        if not verified_at:
            why = (f"the independent verification of the {instrument} evidence "
                   f"carries no timestamp in any of "
                   f"{', '.join(VERIFICATION_TIME_FIELDS)}, so it cannot be "
                   f"placed after the thing it verifies")
            continue
        evidence_dated = _first_field(evidence, EVIDENCE_DATE_FIELDS)
        if evidence_dated and verified_at[:10] < evidence_dated[:10]:
            why = (f"the independent verification of the {instrument} evidence "
                   f"is dated {verified_at}, before the evidence it verifies "
                   f"({evidence_dated}). A verification written before the "
                   f"execution it checks cannot have read its result.")
            continue

        #: WHAT it was: say it, rather than letting "independently verified"
        #: cover both shapes. A verification_receipt names the evidence record
        #: and its cross-checks (v1.95 row 74); a step gate is a human's
        #: accepted signoff on the node and names neither the evidence nor the
        #: instrument's verdict, which a reader of this reason must be able to
        #: tell apart. See `_journal_verification` for why the weaker shape is
        #: nevertheless accepted.
        binding = (f"verification naming evidence {named}" if named
                   else (f"an accepted step gate on node {step or '(unstated)'}, "
                         f"which names neither this evidence record nor the "
                         f"instrument's verdict"))
        return QualificationRecord(
            instrument=instrument, contract_version=version, qualified=True,
            reason=(f"{version} qualified: {receipt.execution_mode}-mode PASS on "
                    f"run {receipt.release_run_uid} against "
                    f"{receipt.candidate_sha256[:12]}, evidence "
                    f"{evidence_uid or receipt.evidence_ref} executed by "
                    f"{executor}, independently verified by {verified_by} "
                    f"at {verified_at} via {binding}"),
            evidence_uid=evidence_uid or receipt.evidence_ref,
            verified_by=verified_by)

    return fail(why)


def qualification_report(events, *, evidence_resolvers,
                         independent_verification=None, now=None) -> dict:
    """§3's inventory: one QualificationRecord per claim-excludable instrument.

    §3: "Inventory every instrument that can be excluded. Use the canonical run
    journal plus resolvable execution evidence and independent verification; a
    PASS word by itself, unit fixture, local-fake rehearsal or skipped row does
    not qualify."

    `events` are canonical run-journal rows (run.jsonl). `evidence_resolvers`
    maps an excludable instrument to `callable(receipt_dict) -> evidence dict or
    None` — the production resolver for that instrument, not a description of
    one. `independent_verification` is an optional callable
    `(instrument, receipt, evidence) -> record`, a per-instrument mapping, or a
    single record; when it is absent the journal's own signoff/verification rows
    are read (see `_journal_verification`), never assumed. `now` is optional and
    is used for exactly one thing: refusing evidence dated after it.
    """
    if not isinstance(evidence_resolvers, dict):
        raise VerifyRefusal(
            f"evidence_resolvers must be a mapping of instrument -> resolver, "
            f"got {type(evidence_resolvers).__name__}")
    unknown = [name for name in evidence_resolvers if name not in POLICY_EXCLUDABLE]
    if unknown:
        raise VerifyRefusal(
            f"evidence resolvers were supplied for {', '.join(sorted(unknown))}, "
            f"which cannot be claim-excluded. Only "
            f"{', '.join(POLICY_EXCLUDABLE)} can be qualified, because only "
            f"they can be excluded (§1).")

    rows = list(events or ())
    payloads = list(_receipt_payloads(rows))
    return {
        name: _qualify_one(name, payloads, evidence_resolvers.get(name),
                           independent_verification, rows, now)
        for name in POLICY_EXCLUDABLE
    }


def qualified_instruments(events, *, evidence_resolvers,
                          independent_verification=None, now=None) -> frozenset:
    """The set `select_instruments(qualified=…)` is allowed to be given.

    §3, and the reason this function exists rather than a caller's list: an
    instrument reaches this set only by (instrument, contract_version), so
    F1's own three-agent scenario cannot arrive on the strength of the v1.95
    walk that proved a DIFFERENT contract. Empty on any doubt — and empty is
    the safe answer, because `select_instruments` treats an unqualified
    instrument as REQUIRED.
    """
    report = qualification_report(
        events, evidence_resolvers=evidence_resolvers,
        independent_verification=independent_verification, now=now)
    return frozenset(name for name, record in report.items() if record.qualified)


def first_run_for(qualified: Iterable[str] = (), *,
                  instrument: str = FIRST_RUN_INSTRUMENT) -> bool:
    """Is this release the first run of an unqualified instrument contract?

    §1: "The first-run rule upgrades the effective requirement to calendar
    regardless of that default." §3: "Until one real successful agent execution
    with the required artifacts is independently verified, every candidate
    selection keeps that scenario required, including patch."

    DERIVED, never declared. The one input is the qualification ledger's own
    answer, so the only way to turn the first-run rule off is to qualify the
    contract — which takes a real execution, real evidence and an independent
    verification, exactly as §3 intends.

    Read through `qualified_names`, like every other reader of that argument:
    the inline `{str(q).strip() for q in (qualified or ())}` this replaced
    key-iterated `qualification_report(...)`'s own map, so the report that says
    NOTHING is qualified turned the first-run rule off.
    """
    contract_version_for(instrument)  # refuses an instrument with no contract
    return str(instrument) not in qualified_names(qualified)


# ---------------------------------------------------------------------------
# F1 §1 + §6 — the single dispatcher, and the locked run snapshot it reads.
# ---------------------------------------------------------------------------

#: §6's planned-candidate input: "an existing locked run supplies claims". The
#: lock writes these keys onto the pipeline-run frontmatter; freeze, fire, the
#: runner, the shadow ship and the candidate trigger read them back through
#: `selection_for_run` and never re-derive the policy from their own lists.
#: Named as constants so the writer and the reader cannot drift on a string —
#: the defect NODE_INSTRUMENTS above already records once in this module.
RUN_CLAIMS_KEY = "release_claims"
RUN_RETURN_MODE_KEY = "rehearsal_return_mode"
RUN_EFFECTIVE_RETURN_MODE_KEY = "effective_return_mode"
RUN_POLICY_VERSION_KEY = "claim_policy_version"
RUN_SELECTED_INSTRUMENTS_KEY = "selected_instruments"
RUN_SNAPSHOT_KEYS = (RUN_CLAIMS_KEY, RUN_RETURN_MODE_KEY,
                     RUN_EFFECTIVE_RETURN_MODE_KEY, RUN_POLICY_VERSION_KEY,
                     RUN_SELECTED_INSTRUMENTS_KEY)


def declared_policy(record: dict) -> tuple:
    """The DECLARATION a record carries: `(claims | None, return_mode)`.

    The plan declares it and the lock freezes the same two fields onto the run
    under the SAME key names, which is why `selection_for_plan` and
    `selection_for_run` opened with byte-identical heads. That duplication was
    the defect surface: two spellings of "what does this record declare" can
    drift, and a comparison between a plan and its run needs one answer, not
    two readings.

    `None` means "this record predates claims" and is never the same as an
    empty declaration — `normalize_claims` refuses `[]` outright, and
    conflating absent with empty would silently re-tier every release written
    before F1.

    Defined here rather than beside the two callers because the key constants
    live here; Python resolves the call at call time, so the earlier function
    reaches it.
    """
    if not isinstance(record, dict):
        raise VerifyRefusal(
            f"a policy declaration must be read from a mapping, got "
            f"{type(record).__name__}")
    raw = record.get(RUN_CLAIMS_KEY)
    mode = str(record.get(RUN_RETURN_MODE_KEY) or DEFAULT_RETURN_MODE).strip()
    return (None if raw is None else normalize_claims(raw)), (mode or DEFAULT_RETURN_MODE)


def selection_for_run(run_frontmatter: dict, *, qualified: Iterable[str] = (),
                      first_run: Optional[bool] = None) -> ClaimSelection:
    """Evaluate the policy a LOCKED RUN carries (§6, planned candidate).

    The run snapshot is the plan's declaration after the lock has frozen it, so
    this branch re-evaluates the same policy from the same claims rather than
    replaying a stored answer — a stored `selected_instruments` is data, and
    data can be edited. What the stored fields are used for is the opposite
    check: if the snapshot ALSO records the evaluated form, and the live
    evaluation disagrees with it, that disagreement is exactly §1's "A changed
    claim or policy after freeze cannot silently reuse the old evidence" and it
    refuses here rather than being smoothed over by whichever reader asked.
    """
    if not isinstance(run_frontmatter, dict):
        raise VerifyRefusal(
            f"a locked run snapshot must be a mapping, got "
            f"{type(run_frontmatter).__name__}")
    claims, return_mode = declared_policy(run_frontmatter)
    if claims is None:
        return historical_selection(qualified=qualified, first_run=first_run)

    selection = select_instruments(
        claims,
        qualified=qualified,
        return_mode=return_mode,
        first_run=first_run,
    )

    recorded_version = str(run_frontmatter.get(RUN_POLICY_VERSION_KEY) or "").strip()
    if recorded_version and recorded_version != selection.policy_version:
        raise VerifyRefusal(
            f"the locked run snapshot was evaluated under claim policy "
            f"{recorded_version} and this reader is running policy "
            f"{selection.policy_version}. §1: a changed policy after freeze "
            f"cannot silently reuse the old evidence — take the existing "
            f"invalidation/re-freeze path.")
    #: THE COMPARISON IS ONE-SIDED, AND WHICH SIDE IS THE WHOLE POINT.
    #:
    #: It was symmetric, and that refused the harmless direction with the same
    #: force as the dangerous one — the sequence F1's own AC9 creates: lock a
    #: run while nothing is qualified (the snapshot records all four
    #: instruments), let AC9 qualify the contracts, and the freeze's live
    #: evaluation now selects fewer. The release RAN MORE than the policy asks;
    #: its evidence is a strict superset; and the only recovery offered was a
    #: re-lock of a release whose evidence was already complete. A ledger
    #: qualification is neither a changed claim nor a changed policy, which is
    #: all §1 sends down the invalidation path.
    #:
    #: So: refuse when the LIVE evaluation requires an instrument the snapshot
    #: does not — that is old evidence being reused for a stronger policy, the
    #: thing §1 names. When the SNAPSHOT is stricter, keep the locked set, mark
    #: the selection snapshot-pinned and say so everywhere it is rendered.
    pinned_selected = None
    recorded_selected = run_frontmatter.get(RUN_SELECTED_INSTRUMENTS_KEY)
    if recorded_selected is not None:
        recorded = tuple(str(v).strip() for v in recorded_selected)
        unknown = [name for name in recorded if name not in INSTRUMENTS]
        if unknown:
            raise VerifyRefusal(
                f"the locked run snapshot records {', '.join(unknown)}, which "
                f"is not one of this module's instruments "
                f"({', '.join(INSTRUMENTS)}).")
        newly_required = [name for name in selection.selected
                          if name not in recorded]
        if newly_required:
            raise VerifyRefusal(
                f"the locked run snapshot records selected instruments "
                f"{', '.join(recorded) or '(none)'} and this evaluation also "
                f"requires {', '.join(newly_required)}. The claims or the "
                f"policy moved after the lock and the release's evidence is "
                f"now short of what it owes; §1 sends that through the "
                f"invalidation path, not through a reader that picks one of "
                f"the two answers.")
        if tuple(sorted(recorded)) != tuple(sorted(selection.selected)):
            pinned_selected = tuple(n for n in INSTRUMENTS if n in recorded)

    #: The same asymmetry on the return-mode axis, for the same reason: a
    #: snapshot that recorded `calendar` while the live policy now asks
    #: `fresh-context` describes a release that performed the STRONGER return
    #: (§6: "Stronger calendar evidence may satisfy fresh-context mode on the
    #: same bytes/version"). The dangerous direction — the snapshot recorded
    #: fresh-context and the first-run rule now demands calendar — still refuses.
    recorded_effective = str(run_frontmatter.get(RUN_EFFECTIVE_RETURN_MODE_KEY) or "").strip()
    pinned_effective = None
    if recorded_effective and recorded_effective != selection.effective_return_mode:
        if (recorded_effective == "calendar"
                and selection.effective_return_mode == DEFAULT_RETURN_MODE):
            pinned_effective = recorded_effective
        else:
            raise VerifyRefusal(
                f"the locked run snapshot records effective return mode "
                f"{recorded_effective!r}; this evaluation requires "
                f"{selection.effective_return_mode!r}, which the snapshot's "
                f"evidence does not cover. A return-mode change after the lock "
                f"is a changed policy (§1).")

    if pinned_selected is None and pinned_effective is None:
        return selection

    kept = pinned_selected or selection.selected
    reasons = dict(selection.reasons)
    for name in kept:
        if name not in selection.selected:
            reasons[name] = (
                f"required by the locked run snapshot: this release was locked "
                f"while {name} was still selected, and the live policy no "
                f"longer requires it. The locked set is kept — its evidence is "
                f"a superset of what the policy now asks.")
    return ClaimSelection(
        claims=selection.claims,
        selected=kept,
        excluded=tuple(n for n in INSTRUMENTS if n not in kept),
        reasons=reasons,
        declared_return_mode=selection.declared_return_mode,
        effective_return_mode=pinned_effective or selection.effective_return_mode,
        policy_version=selection.policy_version,
        historical=selection.historical,
        unqualified=selection.unqualified,
        first_run=selection.first_run,
        snapshot_pinned=True,
    )


def resolve_selection(*, plan: Optional[dict] = None, run: Optional[dict] = None,
                      qualified: Iterable[str] = (),
                      first_run: Optional[bool] = None) -> ClaimSelection:
    """THE dispatcher. One policy, one evaluation site, every reader.

    §1: "Extend release_verify.py with the authoritative policy function; other
    consumers pass the locked plan/run context rather than their own lists."

    Exactly one of `plan` (a live locked plan's frontmatter) or `run` (the
    locked pipeline-run snapshot, §6's "an existing locked run supplies
    claims"). Neither is a default for the other: they are different moments,
    and a reader that silently fell back from one to the other would answer a
    question nobody asked. Claims absent on either → `historical_selection`,
    the fixed four, never re-tiered.
    """
    if (plan is None) == (run is None):
        raise VerifyRefusal(
            "resolve_selection takes exactly one of plan= (a locked release "
            "plan's frontmatter) or run= (the locked pipeline-run snapshot). "
            "Both or neither means the caller does not know which context it "
            "is resolving, and the two are not interchangeable: the plan is "
            "the declaration, the run snapshot is what the lock froze.")
    if plan is not None:
        return selection_for_plan(plan, qualified=qualified, first_run=first_run)
    return selection_for_run(run, qualified=qualified, first_run=first_run)


# ---------------------------------------------------------------------------
# F1 §2 — the one constructor of a claim-policy skip, and the precedence rules
# that decide whether it may be written at all.
# ---------------------------------------------------------------------------

#: §2: "the message states no instrument ran".
POLICY_SKIP_MESSAGE = (
    "NOT APPLICABLE: no instrument ran. No declared release claim requires "
    "{instrument}, and its contract {contract_version} has earned first-run "
    "qualification, so claim policy {policy_version} excluded it. Nobody "
    "excused anything and nothing was executed.")


#: Which fields of a ClaimSelection the re-derivation has to reproduce exactly.
#: Everything the row's truthfulness rests on, and nothing that is prose.
_DERIVED_SELECTION_FIELDS = ("claims", "selected", "excluded", "unqualified",
                             "declared_return_mode", "effective_return_mode",
                             "policy_version", "first_run")


def _assert_derived_selection(selection: ClaimSelection, qualified) -> None:
    """Re-evaluate the policy from the selection's claims AND the ledger, compare.

    §2: "The producer verifies that the exclusion is derived from the locked
    claims and has earned first-run qualification." Verifying the DERIVATION
    means running it — reading `selection.excluded` and believing it is
    verifying the caller's assertion about a derivation, which is the thing §2
    distinguishes from the derivation itself ("an assertion, not a derivation —
    and it is the derivation that makes it legal").

    THE QUALIFICATION INPUT IS THE LEDGER'S, NOT THE SELECTION'S. This check
    used to re-derive with `qualified=[n for n in POLICY_EXCLUDABLE if n not in
    selection.unqualified]` and claimed that was safe "in the SAFE direction".
    It was self-referential and the claim was false: taking the qualified set
    FROM the field being checked means any internally coherent selection
    survives, so a hand-built ClaimSelection declaring `unqualified=()` while
    the three-agent contract had never run produced a NOT APPLICABLE row for it,
    and the freeze accepted the set. Under-reporting `unqualified` moved both
    sides of the comparison at once, so nothing could refuse.

    What the producer can honestly hold is now what it holds: the caller passes
    the ledger's answer (`qualified_instruments(...)` or `qualification_report(
    ...)`) as its own argument and the derivation runs against THAT. This module
    cannot open the vault to compute it — no I/O, by construction — so a caller
    that invents the argument is the trust boundary, the same boundary the
    evidence resolvers already are, and it is now a named, reviewable argument
    rather than a field read off the object being verified.
    """
    ledger = qualified_names(qualified)
    try:
        check = select_instruments(
            list(selection.claims),
            qualified=ledger,
            return_mode=selection.declared_return_mode,
            first_run=selection.first_run,
        )
    except VerifyRefusal as exc:
        raise VerifyRefusal(
            f"this selection cannot be re-derived from its own declared claims "
            f"({', '.join(selection.claims) or 'none'}): {exc} §2: the producer "
            f"verifies that the exclusion is DERIVED from the locked claims, so "
            f"a selection that does not survive its own evaluation cannot "
            f"authorize a row.") from exc

    #: A snapshot-pinned selection is STRICTER than the live evaluation by
    #: construction (`selection_for_run` keeps the locked set when the ledger
    #: qualified a contract after the lock), so on the axes pinning moves the
    #: comparison is "no weaker than", not "equal". Every other axis stays
    #: exact: pinning is about what the LOCK required, never about the claims,
    #: the policy version or the qualification answer.
    pinned_axes = ({"selected", "excluded", "effective_return_mode"}
                   if selection.snapshot_pinned else set())
    moved = [
        f"{field} is {getattr(selection, field)!r} but evaluating "
        f"{', '.join(selection.claims) or 'no claims'} gives "
        f"{getattr(check, field)!r}"
        for field in _DERIVED_SELECTION_FIELDS
        if field not in pinned_axes
        and getattr(selection, field) != getattr(check, field)
    ]
    if selection.snapshot_pinned:
        if not set(check.selected) <= set(selection.selected):
            moved.append(
                f"selected is {selection.selected!r}, and a snapshot-pinned "
                f"selection must still cover everything the live policy "
                f"requires ({check.selected!r})")
        if not set(selection.excluded) <= set(check.excluded):
            moved.append(
                f"excluded is {selection.excluded!r} while the live policy "
                f"excludes only {check.excluded!r}; a pinned selection may "
                f"exclude less than the policy, never more")
        if (selection.effective_return_mode != check.effective_return_mode
                and selection.effective_return_mode != "calendar"):
            moved.append(
                f"effective_return_mode is {selection.effective_return_mode!r} "
                f"while the live policy requires "
                f"{check.effective_return_mode!r}; pinning keeps the stronger "
                f"return, never the weaker one")
    if moved:
        raise VerifyRefusal(
            "this selection is not what its own claims evaluate to, so no row "
            "derived from it is truthful: " + "; ".join(moved) +
            ". §2: the producer verifies that the exclusion is derived from the "
            "locked claims — re-evaluate through resolve_selection() rather "
            "than rebuilding a ClaimSelection from stored fields.")


def policy_skip_row(instrument: str, *, run_uid: str, candidate_sha256: str,
                    selection: ClaimSelection, qualified, policy_plan_ref: str,
                    evaluator: str, authorized_by: str, evidence_ref: str,
                    at: str) -> dict:
    """Build the ONE legal shape of a claim-policy exclusion, or refuse.

    §2, every clause of which is a line below: `execution_mode: machine`
    describes the policy evaluation; `executor_or_attester` is the actual
    evaluator; `evidence_ref` is the existing locked snapshot plus policy
    identity; `started_at == completed_at` because that stamp is the disclosure
    moment; `authorized_by` "names the actual authority recorded by the plan's
    lock; it is never invented from a default string"; and "The producer
    verifies that the exclusion is derived from the locked claims and has
    earned first-run qualification."

    One constructor rather than a shape each caller assembles, because §2 also
    says "callers never hand-append substitutes" — and a rule that lives in the
    caller is a rule the next caller does not have.

    And the derivation is RE-DERIVED here, not read off the selection it was
    handed (`_assert_derived_selection`). ClaimSelection is a plain frozen
    dataclass with no validation, so an incoherent one is constructible; before
    this, a selection whose `claims` said `[machinery]` while its `excluded`
    said `release-harness` produced a row asserting, in the message a reader
    sees, that no declared claim required the instrument — while the live policy
    selected it. The realistic path is not malice: a writer that reconstitutes a
    selection from a lock snapshot's stored `selected_instruments` /
    `policy_excluded_instruments` instead of calling `selection_for_run`
    produces exactly that shape.

    `qualified` IS THE LEDGER'S ANSWER AND IS REQUIRED — `qualified_instruments(
    ...)`'s frozenset or `qualification_report(...)`'s record map, from the same
    call that produced `selection`. §2's second clause ("and has earned first-run
    qualification") was, until this argument existed, checked against
    `selection.unqualified`: a field of the very object under verification, which
    the re-derivation then also took its notion of "qualified" from. Both sides
    moved together, so a coherent selection declaring nothing unqualified
    authorized a NOT APPLICABLE row for the never-executed three-agent contract.
    Passing the ledger separately is what makes the second clause checkable at
    all; this module cannot compute it (no I/O), so a caller that invents the
    argument is the trust boundary, and it is now visible in the signature.
    """
    name = str(instrument)
    if not isinstance(selection, ClaimSelection):
        raise VerifyRefusal(
            f"policy_skip_row needs the evaluated ClaimSelection this exclusion "
            f"derives from, got {type(selection).__name__}. The derivation IS "
            f"what makes the row legal (§2).")
    if name not in POLICY_EXCLUDABLE:
        raise VerifyRefusal(
            f"{name!r} cannot be excluded by claim policy. §1 permits only "
            f"{', '.join(POLICY_EXCLUDABLE)}; the baseline compare is required "
            f"in every class.")
    if selection.historical:
        raise VerifyRefusal(
            f"this selection is the historical fixed set — a plan written "
            f"before claims existed. It excludes nothing, so there is no "
            f"exclusion for {name} to disclose (§1: no old lock, receipt or "
            f"completed release is rewritten).")
    _assert_derived_selection(selection, qualified)
    #: §2's second clause, stated directly. Unreachable against the derivation
    #: as it stands — that comparison already runs against this same ledger, so
    #: an instrument the ledger does not qualify is not in the re-derived
    #: `excluded` set and the comparison refuses first — and kept because it is
    #: the guard that survives a weakening of the other one: with the
    #: derivation put back on `selection.unqualified` (its old self-referential
    #: form), THIS is the line that refuses the forged selection, which the
    #: M13 mutation control shows. No test asserts its message on unmutated
    #: code; the property is proved on the derivation's axis.
    if name not in qualified_names(qualified):
        raise VerifyRefusal(
            f"{name} cannot be skipped by claim policy: the qualification "
            f"ledger — this Studio's record of which instruments have actually "
            f"been run and passed — has no passing run of {name} at its current "
            f"contract version ({contract_version_for(name)}), so this release "
            f"has no evidence that skipping it is safe. "
            f"(Dev-spec f01534a55e2b §2: an exclusion "
            f"must be derived from the locked claims AND have earned first-run "
            f"qualification.)")
        #: THE CURE USED TO BE STATED HERE TOO, IN PROSE (talos-t70's fix,
        #: 2026-09-12) — "RUN {name} for real ... or record a human excusal".
        #: It was a real improvement on the "Run it" it replaced, and it is
        #: removed now for the reason the improvement did not go far enough:
        #: neither half was a command. The caller appends both as runnable
        #: commands (`_policy_skip_recovery_lines`), and keeping the prose
        #: beside them made the surface say "two ways forward" twice — one
        #: fact, two readers, which is the shape this whole module is spent
        #: closing. WHY belongs here; WHAT TO RUN belongs to the caller that
        #: knows the argv.
    if name in selection.unqualified:
        #: THE SIBLING OF THE REFUSAL ONE BRANCH UP, AND IT WAS MISSED
        #: (f015f14e32e7, talos-t71 2026-09-12). talos-t70 cured the
        #: `qualified_names` refusal above after a Haiku reader asked of its
        #: closing sentence, in as many words, "what does 'Run it' mean? What
        #: command, and where?" — and this one, which said the SAME sentence,
        #: kept saying it, because the fix was applied to the message that
        #: happened to be captured rather than to the class. That is the
        #: enumerate-the-sites rule paid for twice in one file.
        #:
        #: The cure is no longer stated here at all. The two ways forward are
        #: commands, and commands belong to the caller that knows the CLI —
        #: `_policy_skip_recovery_lines` in 9e7003b1.py appends them to both
        #: refusal paths. A library with no I/O naming an argv is a guess.
        raise VerifyRefusal(
            f"{name} cannot be skipped by claim policy: this release REQUIRES "
            f"it, for one specific reason. Version "
            f"{contract_version_for(name)} of its check has never had a "
            f"passing run recorded in this Studio's qualification ledger — the "
            f"record of which instruments have actually been run and passed — "
            f"so there is no evidence that skipping it is safe, and the policy "
            f"cannot treat it as optional until there is. (Dev-spec "
            f"f01534a55e2b §2: an exclusion must be derived from the locked "
            f"claims AND have earned first-run qualification.)")
    if name in selection.selected:
        raise VerifyRefusal(
            f"{name} is SELECTED by this release's claims "
            f"({', '.join(selection.claims) or 'none'}): "
            f"{selection.reasons.get(name, '')}. A policy skip for a selected "
            f"instrument would say no claim required it, and one does.")
    if name not in selection.excluded:
        raise VerifyRefusal(
            f"{name} is neither selected nor excluded by this selection, which "
            f"means it was not evaluated. A row derived from an evaluation that "
            f"did not happen is an assertion (§2).")
    if not str(authorized_by or "").strip():
        raise VerifyRefusal(
            f"the {name} claim-policy skip names no authorized_by. §2: it "
            f"names the actual authority recorded by the plan's lock and is "
            f"never invented from a default string.")
    if not str(evaluator or "").strip():
        raise VerifyRefusal(
            f"the {name} claim-policy skip names no evaluator. §2 fixes "
            f"executor_or_attester to the actual evaluator of the policy.")
    if not str(evidence_ref or "").strip():
        raise VerifyRefusal(
            f"the {name} claim-policy skip names no locked snapshot. §2 fixes "
            f"evidence_ref to the existing locked snapshot plus policy identity.")
    if not str(policy_plan_ref or "").strip():
        raise VerifyRefusal(
            f"the {name} claim-policy skip names no locked plan. A policy "
            f"exclusion that cannot name the plan it derives from is an "
            f"assertion, not a derivation.")
    stamp = str(at or "").strip()
    if not stamp:
        raise VerifyRefusal(
            f"the {name} claim-policy skip carries no disclosure timestamp")

    row = {
        "receipt_kind": RECEIPT_KIND,
        "instrument": name,
        "release_run_uid": str(run_uid),
        "candidate_sha256": str(candidate_sha256),
        "verdict": "skipped",
        "executor_or_attester": str(evaluator).strip(),
        "execution_mode": "machine",
        #: Composed, not copied: the caller supplies the locked snapshot and
        #: this adds the policy identity, so "snapshot plus policy identity"
        #: is true by construction rather than by the caller remembering.
        "evidence_ref": (f"{str(evidence_ref).strip()}"
                         f"#claim-policy={selection.policy_version}"
                         f"@plan={str(policy_plan_ref).strip()}"),
        "started_at": stamp,
        "completed_at": stamp,
        "authorized_by": str(authorized_by).strip(),
        "skip_basis": SKIP_BASIS_CLAIM_POLICY,
        "policy_plan_ref": str(policy_plan_ref).strip(),
        "policy_version": selection.policy_version,
        #: §3's version axis, written as a validated field rather than only into
        #: the prose `message` below: the exclusion rests on THIS contract
        #: version having qualified, and a later strengthening must be legible
        #: to the gate at fire, not only to a human reading a sentence.
        "excluded_contract_version": contract_version_for(name),
        "message": POLICY_SKIP_MESSAGE.format(
            instrument=name, contract_version=contract_version_for(name),
            policy_version=selection.policy_version),
    }
    #: The constructor holds itself to the reader's standard: if this row would
    #: be refused at freeze, it is refused here, where the fix is cheap.
    validate_receipt(row, enforce_execution_mode=True)
    return row


def matching_prior_receipt(rows, candidate_row: dict) -> Optional[dict]:
    """The existing row a retry should REUSE instead of appending beside.

    §2: "Materialize these rows once through the existing receipt writer when
    preparing freeze; retries reuse matching rows." Matching means the same
    instrument, run and bytes, the same verdict, and — for a policy exclusion —
    the same basis, plan and policy version. A row that agrees on all of that
    records the same fact; a row that differs on any of it records a different
    one and must not be silently treated as a repeat.
    """
    if not isinstance(candidate_row, dict):
        raise VerifyRefusal(
            f"matching_prior_receipt needs the row being written, got "
            f"{type(candidate_row).__name__}")
    #: CLAIM-POLICY RETRIES ONLY. §2's "retries reuse matching rows" is about
    #: the rows freeze materializes; an EXECUTION receipt has no retry identity
    #: here, because §6 requires "a stronger attempt … for identical
    #: bytes/version" to be retained beside the earlier one, never suppressed
    #: as a duplicate. Argus A179's spot check (f015477b850b) measured this
    #: helper handing back an old-scenario PASS as the "retry" of a new-scenario
    #: PASS on the same run and bytes; the fix is to refuse the question.
    if str(candidate_row.get("skip_basis") or "").strip() != SKIP_BASIS_CLAIM_POLICY:
        raise VerifyRefusal(
            f"matching_prior_receipt reads claim-policy skip rows only; the row "
            f"being written is a {str(candidate_row.get('verdict') or '?')!r} "
            f"receipt with skip_basis "
            f"{str(candidate_row.get('skip_basis') or '')!r}. An execution "
            f"receipt is never a retry of an earlier one — a stronger attempt "
            f"on the same bytes is a new execution and is kept beside the old "
            f"(§6).")
    keys = ("instrument", "release_run_uid", "candidate_sha256", "verdict",
            "skip_basis", "policy_plan_ref", "policy_version",
            #: Same argument as policy_version: a row derived while the
            #: instrument's contract was a DIFFERENT version records a
            #: different fact, and reusing it as a retry would carry the older
            #: qualification forward under the newer contract's name.
            "excluded_contract_version")
    wanted = tuple(str(candidate_row.get(k) or "").strip() for k in keys)
    for payload, _row in _receipt_payloads(rows):
        if payload is candidate_row:
            continue
        if tuple(str(payload.get(k) or "").strip() for k in keys) == wanted:
            return payload
    return None


def blocking_prior_receipt(rows, instrument: str, candidate_sha256: str, *,
                           release_run_uid: str = "") -> Optional[dict]:
    """The row that FORBIDS writing a claim-policy skip for these bytes now.

    §2's two blocking facts, and only those two:

      · "preserve any valid existing PASS for an optional instrument and write
        no policy-skip after it" — the instrument already answered;
      · "An unresolved FAIL blocks automatic policy exclusion; only a verified
        cure or the existing explicit human disposition can resolve it."

    A prior explicit human excusal is deliberately NOT blocking. It does not
    forbid the row; it outranks it — §2: "A prior explicit skip remains
    explicitly excused unless superseded by real passing execution", which
    `resolve_receipt_set` enforces on the read side, where the reader must see
    EXCUSED rather than NOT APPLICABLE.

    ONE INTERPRETATION, NOT A SECOND. This used to walk the raw rows by its
    own rules and cleared a FAIL on ANY later `skipped` row without a policy
    basis — including an unsigned one that `validate_receipt` refuses and the
    reader therefore never accepts (Argus A179's spot check, f015477b850b).
    It now validates each row exactly as the reader does and asks
    `decide_instrument_history` — the reader's own decision — whether the
    history as it stands lets a policy row be written:

      · the decision refuses (an unresolved FAIL, an excusal after a pass, an
        unexplained duplicate pass) → the row it refuses on blocks;
      · the standing row is a PASS or a FAIL → it blocks;
      · the standing row is an explicit excusal or a policy row → nothing
        blocks (the excusal outranks on the read side; the policy row is a
        retry `matching_prior_receipt` will reuse).

    A row this module cannot validate cannot clear a failure, and if its raw
    verdict is `fail` it blocks on its own: a failure the reader cannot read
    is a failure the producer certainly cannot write past. `release_run_uid`
    scopes the walk to one run when the caller holds a combined ledger.
    """
    name = str(instrument)
    digest = str(candidate_sha256)
    run = str(release_run_uid or "").strip()
    valid = []
    malformed_fail = None
    for payload, _row in _receipt_payloads(rows):
        if str(payload.get("instrument") or "") != name:
            continue
        if str(payload.get("candidate_sha256") or "") != digest:
            continue
        if run and str(payload.get("release_run_uid") or "").strip() != run:
            continue
        try:
            receipt = validate_receipt(payload)
        except VerifyRefusal:
            if str(payload.get("verdict") or "").strip().lower() == "fail":
                malformed_fail = payload
            continue
        valid.append((receipt, payload))
    if not valid:
        return malformed_fail
    valid.sort(key=lambda pair: str(pair[0].completed_at or ""))
    try:
        winner, winner_raw = decide_instrument_history(
            valid, instrument=name, expected_sha256=digest,
            release_run_uid=run or str(valid[-1][1].get("release_run_uid") or ""))
    except VerifyRefusal:
        #: The reader refuses this history as it stands. The row it refuses
        #: on is the last FAIL if one is unresolved, else the standing pass.
        failures = [raw for r, raw in valid if r.verdict == "fail"]
        if failures:
            return failures[-1]
        passes = [raw for r, raw in valid if r.verdict == "pass"]
        return passes[-1] if passes else valid[-1][1]
    if malformed_fail is not None and winner.verdict != "pass":
        return malformed_fail
    if winner.verdict in ("pass", "fail"):
        return winner_raw
    return None


# ---------------------------------------------------------------------------
# F1 §1 — binding the evaluated policy to the freeze, and catching it moving.
# ---------------------------------------------------------------------------

#: §1: "Capture the chosen policy in the existing run snapshot at lock, and
#: bind its evaluated form and version to the existing package_frozen payload."
#: The STABLE subset: what a later reader must be able to compare. Deliberately
#: excludes `selection_reasons` (prose, which a wording fix would change) and
#: anything derived from the moment of evaluation.
#:
#: `first_run` and `unqualified_instruments` are bound too, and they are not
#: decoration: without them a qualification RESET between freeze and fire was
#: invisible. Measured — freeze with the three-agent contract qualified, fire
#: after §3's "A material scenario strengthening resets qualification for that
#: version" has fired, and every other axis is byte-identical (the machinery
#: claim selects release-harness either way, and a plan that already declared
#: calendar cannot show the upgrade in its modes), so the binding reported no
#: change at all. Neither field is prose, so neither carries the wording-churn
#: risk that correctly keeps `selection_reasons` out.
#:
#: `instrument_contract_versions` closes the OTHER invisible reset, measured the
#: same way: freeze a machinery release with every contract qualified, then let
#: §3's "A material scenario strengthening resets qualification for that
#: version" fire (release-harness f1-three-agent.1 -> .2) and re-evaluate. Every
#: other axis is byte-identical — the claim selects the harness either way,
#: `unqualified` is empty in both because the same ledger answer is passed, and
#: the modes cannot show it — so the binding reported no change while the
#: qualification each exclusion rests on had been reset underneath it.
#: `snapshot_pinned` is bound for the same reason `first_run` is: it changes
#: WHICH instruments this release owes, so it cannot move between freeze and
#: fire unnoticed.
POLICY_BINDING_KEYS = ("release_claims", "claim_policy_version",
                       "declared_return_mode", "effective_return_mode",
                       "selected_instruments", "policy_excluded_instruments",
                       "historical_fixed_set", "first_run",
                       "unqualified_instruments", "snapshot_pinned",
                       "instrument_contract_versions")


def policy_binding(selection: ClaimSelection) -> dict:
    """The evaluated policy in the form that goes into the lock and the freeze."""
    if not isinstance(selection, ClaimSelection):
        raise VerifyRefusal(
            f"policy_binding needs an evaluated ClaimSelection, got "
            f"{type(selection).__name__}")
    payload = selection.as_dict()
    return {key: payload[key] for key in POLICY_BINDING_KEYS}


#: Which axes `assert_policy_unchanged` reports on, and how each reads.
_POLICY_DRIFT_LABELS = {
    "release_claims": "the declared claims",
    "claim_policy_version": "the claim policy version",
    "effective_return_mode": "the effective return mode",
    "declared_return_mode": "the declared return mode",
    "selected_instruments": "the selected instrument set",
    "policy_excluded_instruments": "the policy-excluded instrument set",
    "historical_fixed_set": "the historical/claimed distinction",
    "first_run": "the first-run rule's outcome",
    "unqualified_instruments": "the set required only for want of qualification",
    "snapshot_pinned": "whether the locked run snapshot's stricter set is pinned",
    "instrument_contract_versions": "the instrument contract versions whose "
                                    "qualification justified each exclusion",
}


def assert_policy_unchanged(frozen_binding: dict,
                            live_selection: ClaimSelection) -> None:
    """Refuse if the policy moved between the freeze and now, naming what moved.

    §1: "A changed claim or policy after freeze cannot silently reuse the old
    evidence: follow the existing invalidation/re-freeze path."

    Names every axis that differs rather than the first, because the operator's
    next move depends on which: a changed CLAIM is a decision someone made and
    re-freezing is correct; a changed POLICY VERSION is this code changing
    under a frozen release; a changed EFFECTIVE RETURN MODE without either is
    the first-run rule engaging, which means a stronger return is now required
    than the evidence in hand proves.
    """
    if not isinstance(frozen_binding, dict):
        raise VerifyRefusal(
            f"the frozen policy binding must be a mapping, got "
            f"{type(frozen_binding).__name__}")
    live = policy_binding(live_selection)

    missing = [key for key in POLICY_BINDING_KEYS if key not in frozen_binding]
    if missing:
        raise VerifyRefusal(
            f"the frozen policy binding records no {', '.join(missing)}. A "
            f"binding that does not say what policy was frozen cannot show the "
            f"policy has not changed (§1).")

    moved = []
    for key in POLICY_BINDING_KEYS:
        was, now = frozen_binding.get(key), live.get(key)
        if isinstance(was, (list, tuple)) or isinstance(now, (list, tuple)):
            was_cmp = tuple(str(v) for v in (was or ()))
            now_cmp = tuple(str(v) for v in (now or ()))
        else:
            was_cmp, now_cmp = was, now
        if was_cmp != now_cmp:
            moved.append(
                f"{_POLICY_DRIFT_LABELS[key]} moved from "
                f"{was if was not in (None, ()) else '(unset)'} to {now}")
    if moved:
        raise VerifyRefusal(
            "the release policy changed after freeze: " + "; ".join(moved) +
            ". §1: a changed claim or policy after freeze cannot silently "
            "reuse the old evidence — take the existing invalidation/re-freeze "
            "path.")


# ---------------------------------------------------------------------------
# F1 §6 — what the graph and the wording owe a claim-tiered release.
# ---------------------------------------------------------------------------

#: The release legs Assemble opens. Mirrored from lib/release_legs.py:60 rather
#: than imported, so this module keeps its no-dependency, no-I/O shape and the
#: legs module keeps owning attestation; `test_release_claims_f1.py` reads both
#: and refuses any drift between them, which is the guard that actually holds.
RELEASE_LEGS = ("doc", "test")


def required_legs(selection: ClaimSelection) -> tuple:
    """Which release legs this release must wait on (§6).

    §6: "For patch/first-minute, no separate release doc/test leg attestations
    and no release-history wait on those legs… Machinery retains its release
    legs." A historical plan keeps them too: §1 preserves pre-F1 behaviour
    exactly, and pre-F1 behaviour is both legs, always.

    Note what does NOT change: "Preserve dev-spec evidence and fan-in." These
    are the RELEASE legs, not the dev-spec's own evidence.
    """
    if not isinstance(selection, ClaimSelection):
        raise VerifyRefusal(
            f"required_legs needs an evaluated ClaimSelection, got "
            f"{type(selection).__name__}")
    return required_legs_for(selection.claims, selection.historical)


def required_legs_for(claims, historical: bool) -> tuple:
    """`required_legs` over the two facts it actually reads, no selection needed.

    F1 step 5 binds the release's leg answer at bootstrap from the lock's own
    digest-verified snapshot, where no `ClaimSelection` exists without a second
    ledger evaluation (design r4.1 §13.5). The rule is ONE rule: this function
    holds it and `required_legs` delegates, so the two can never disagree.
    """
    if historical or "machinery" in tuple(claims or ()):
        return tuple(RELEASE_LEGS)
    return ()


def applicable_instrument_nodes(selection: ClaimSelection) -> tuple:
    """The receipt nodes this release's graph may wait on (§6).

    §6: "The runner's selected-node view and dependency traversal must agree; a
    dependency cannot wait on an omitted receipt node." One graph, applicability
    derived — never a parallel reduced pipeline.
    """
    if not isinstance(selection, ClaimSelection):
        raise VerifyRefusal(
            f"applicable_instrument_nodes needs an evaluated ClaimSelection, "
            f"got {type(selection).__name__}")
    return tuple(INSTRUMENT_NODES[name] for name in INSTRUMENTS
                 if name in selection.selected)


def omitted_instrument_nodes(selection: ClaimSelection) -> tuple:
    """The receipt nodes no dependency may wait on for this release (§6)."""
    if not isinstance(selection, ClaimSelection):
        raise VerifyRefusal(
            f"omitted_instrument_nodes needs an evaluated ClaimSelection, got "
            f"{type(selection).__name__}")
    return tuple(INSTRUMENT_NODES[name] for name in INSTRUMENTS
                 if name in selection.excluded)


def selection_from_verified_binding(binding: dict) -> ClaimSelection:
    """The `ClaimSelection` a VERIFIED lock binding already recorded.

    READ SIDE ONLY. F1 step 5 binds the lock's evaluated policy once, at
    bootstrap (design r4.1 §1), and every later reader derives applicability
    from that binding rather than re-evaluating against a ledger that moves.
    This rebuilds the evaluated object from the binding's own fields so the one
    set of node views (`applicable_instrument_nodes`, `omitted_instrument_nodes`,
    `required_legs`) serves the reader too.

    It is NOT a way to author an exclusion. `policy_skip_row`'s docstring names
    rebuilding a selection from stored fields as the forgery path for WRITING a
    row, and the writer still re-derives against the live ledger. Callers must
    pass a binding `release_capsule_contract.check_run_policy_binding` has
    verified; this checks only that it is well-formed.
    """
    if not isinstance(binding, dict):
        raise VerifyRefusal(
            f"a policy binding must be a mapping, got {type(binding).__name__}")
    missing = [key for key in POLICY_BINDING_KEYS if key not in binding]
    if missing:
        raise VerifyRefusal(
            f"the policy binding records no {', '.join(missing)}; it cannot say "
            f"what the lock evaluated.")
    selected = tuple(str(v) for v in (binding.get("selected_instruments") or ()))
    excluded = tuple(str(v) for v in (binding.get("policy_excluded_instruments") or ()))
    unknown = [n for n in selected + excluded if n not in INSTRUMENTS]
    if unknown:
        raise VerifyRefusal(
            f"the policy binding names {', '.join(unknown)}, which is not one of "
            f"this module's instruments ({', '.join(INSTRUMENTS)}).")
    both = sorted(set(selected) & set(excluded))
    if both:
        raise VerifyRefusal(
            f"the policy binding both selects and excludes {', '.join(both)}.")
    return ClaimSelection(
        claims=tuple(str(v) for v in (binding.get("release_claims") or ())),
        selected=selected,
        excluded=excluded,
        reasons={},
        declared_return_mode=str(binding.get("declared_return_mode") or DEFAULT_RETURN_MODE),
        effective_return_mode=str(binding.get("effective_return_mode") or DEFAULT_RETURN_MODE),
        policy_version=str(binding.get("claim_policy_version") or ""),
        historical=bool(binding.get("historical_fixed_set")),
        unqualified=tuple(str(v) for v in (binding.get("unqualified_instruments") or ())),
        first_run=bool(binding.get("first_run")),
        snapshot_pinned=bool(binding.get("snapshot_pinned")),
    )


#: `node_applicability` states (F1 step 5 design r4.1 §4).
NODE_APPLICABLE = "APPLICABLE"
NODE_POLICY_PENDING = "POLICY_PENDING"
NODE_POLICY_SATISFIED = "POLICY_SATISFIED"
NODE_EXECUTED = "EXECUTED"
NODE_EXCUSED = "EXCUSED"
NODE_BLOCKED = "BLOCKED"
NODE_STALE = "STALE"


@dataclass(frozen=True)
class NodeApplicability:
    """One instrument node's answer for the ACTIVE candidate's bytes.

    `next_action` is a (verb, argument) pair, never a command line: this module
    has no knowledge of the engine's argv, and the engine renders the command,
    the same split `disclosure_lines` and `_policy_skip_recovery_lines` use.
    """

    node: str
    instrument: str
    state: str
    reason: str
    next_action: Optional[tuple] = None


def node_applicability(selection: ClaimSelection, receipt_rows, *,
                       release_run_uid: str, candidate_sha256: Optional[str],
                       raw_step_status: Optional[dict] = None,
                       authorized_skips: Optional[dict] = None) -> dict:
    """Per instrument node: what this release's bound policy and history say.

    PURE. History comes first, for selected nodes too (design r4.1 §4): a pass
    is EXECUTED, an excusal EXCUSED, a fail — including a FAIL-only history,
    where `decide_instrument_history` returns the failure rather than refusing
    — BLOCKED, and a policy row counts only when the bound selection excludes
    that instrument and the row carries the bound policy version. With no rows
    on the active digest, a node whose raw status is `verified` passed on
    retired bytes and is STALE with `reverify-step`; a node whose raw status
    is `skipped` was excused by a person, and its excusal receipt, if one was
    ever written, names retired bytes: STALE with `apply-skip <node>`, which
    re-records the same excusal against the active bytes, when the caller's
    `authorized_skips` vouches for it, and BLOCKED with `reverify-step <node>`
    when it does not; a node whose raw status is `completed` (a step that
    verifies nothing) is STALE with no command, because what a rebuild means
    for it is an open ruling; otherwise selection decides APPLICABLE versus
    POLICY_PENDING. With no resolvable active candidate every STALE row carries
    no command and says so. An excusal receipt ON the active digest that the
    caller does not vouch for is BLOCKED (a planted row), and a skipped row
    for these bytes that no reader can validate is BLOCKED with no command,
    because the writer's idempotency scan would treat it as already recorded.

    Receipt-based, plus one fact the caller resolves. Whether a HUMAN skip
    chain is valid is the obligation resolver's question (its ordered chains,
    with their authorization provenance), and the engine asks it there and
    hands the answer in as `authorized_skips` (node → {authorized_by,
    authorization_span_id}), so this never labels a node from a step status
    alone: the label carries the chain's provenance (Argus r4.1 correction 1),
    never a bare status read, and a chain with no named authorizer is not
    vouched for. A `skipped` node is never handed `apply-policy-skip`: the
    policy-skip writer refuses every `skipped` raw status, so that command is
    known to fail, and re-opening or re-recording is the way on. *(F1 step 5a,
    critic B's B1, 2026-09-12: after a person excused external-test and the
    candidate was rebuilt, this read POLICY_PENDING with that command, the
    walker halted on it, the writer refused it, and the walk could never pass
    the node. Design §4 had said every disclosure reads authorized-skip status
    first; the completion report did, this did not. The first cut of the fix
    read EXCUSED with no next action, and three critics measured the same
    thing: the walk then completes and the freeze gate refuses, because it
    wants a receipt on the active bytes — the deadlock moved one node later and
    went quiet. An excusal on retired bytes is the excusal's own STALE row.)*

    Derived through `applicable_instrument_nodes` / `omitted_instrument_nodes`,
    the one node view of a selection.
    """
    applicable = set(applicable_instrument_nodes(selection))
    omitted = set(omitted_instrument_nodes(selection))
    status = raw_step_status or {}
    excused_by = dict(authorized_skips or {})
    digest = str(candidate_sha256 or "")
    run = str(release_run_uid or "")
    out: dict = {}
    for name in INSTRUMENTS:
        node = INSTRUMENT_NODES[name]
        history = []
        malformed_fail = False
        malformed_skip = False
        if digest:
            for payload, _row in _receipt_payloads(receipt_rows):
                if (str(payload.get("instrument") or "") != name
                        or str(payload.get("candidate_sha256") or "") != digest
                        or str(payload.get("release_run_uid") or "").strip() != run):
                    continue
                try:
                    history.append((validate_receipt(payload), payload))
                except VerifyRefusal:
                    verdict = str(payload.get("verdict") or "").strip().lower()
                    if verdict == "fail":
                        malformed_fail = True
                    elif verdict == "skipped":
                        malformed_skip = True
        if malformed_fail and not history:
            out[node] = NodeApplicability(
                node, name, NODE_BLOCKED,
                "a FAIL row for these bytes that no reader can validate")
            continue
        if malformed_skip and not history:
            #: B1 v3: the writer's idempotency scan matches a skipped row on its
            #: four fields without validating it, so offering `apply-skip` here
            #: would be a command that exits 0 and writes nothing, forever.
            #: Name the row and hand over no command.
            out[node] = NodeApplicability(
                node, name, NODE_BLOCKED,
                f"a skipped row for {name} on these bytes that no reader can "
                f"validate; the writer would treat it as already recorded, so "
                f"repair or supersede that row before anything here can move")
            continue
        if history:
            try:
                winner, _raw = decide_instrument_history(
                    history, instrument=name, expected_sha256=digest,
                    release_run_uid=run)
            except VerifyRefusal as exc:
                out[node] = NodeApplicability(node, name, NODE_BLOCKED, str(exc))
                continue
            if winner.verdict == "pass":
                out[node] = NodeApplicability(
                    node, name, NODE_EXECUTED, "passed against these bytes")
            elif winner.is_explicitly_excused:
                if isinstance(excused_by.get(node), dict):
                    out[node] = NodeApplicability(
                        node, name, NODE_EXCUSED,
                        f"excused by {winner.authorized_by}; verdict on these bytes unknown")
                else:
                    #: B1 v3: a receipt row is derived from the journal's ordered
                    #: skip chain by the writer; a row with no such chain behind
                    #: it is a planted claim, and the resolver (the caller's
                    #: `authorized_skips`) is the one predicate for the chain.
                    out[node] = NodeApplicability(
                        node, name, NODE_BLOCKED,
                        f"an excusal receipt for {name} on these bytes with no ordered, "
                        f"named authorization behind it in this run's journal; re-open "
                        f"the step, then run it or excuse it through the ordered skip chain",
                        ("reverify-step", node))
            elif winner.verdict == "fail":
                out[node] = NodeApplicability(
                    node, name, NODE_BLOCKED,
                    f"{name} reported a FAIL against {digest[:12]}")
            elif winner.is_policy_excluded:
                if (node in omitted
                        and str(winner.policy_version or "") == selection.policy_version):
                    out[node] = NodeApplicability(
                        node, name, NODE_POLICY_SATISFIED,
                        f"NOT APPLICABLE under claim policy {selection.policy_version}")
                else:
                    out[node] = NodeApplicability(
                        node, name, NODE_BLOCKED,
                        f"a claim-policy row for {name} that the bound policy does "
                        f"not authorize (instrument not excluded by it, or policy "
                        f"version {winner.policy_version or '(unstated)'} is not "
                        f"{selection.policy_version})")
            else:
                out[node] = NodeApplicability(
                    node, name, NODE_BLOCKED,
                    f"unrecognised standing receipt {winner.verdict!r}")
            continue
        raw = str(status.get(node) or "")
        no_candidate = (f"this run has no resolvable active candidate, so nothing "
                        f"can be bound to bytes yet")
        if raw == "verified":
            if digest:
                out[node] = NodeApplicability(
                    node, name, NODE_STALE,
                    f"{name} passed on bytes that are no longer the active candidate",
                    ("reverify-step", node))
            else:
                out[node] = NodeApplicability(
                    node, name, NODE_STALE, f"{name} passed, but {no_candidate}")
        elif raw == "completed":
            #: B1 v3. A step that verifies nothing has completion as its terminal
            #: state (external-test is the chain's one vc:false node). With no
            #: row for these bytes, the policy-skip writer refuses a row over the
            #: completion (someone looked and finished), and what a rebuild means
            #: for such a step is critic B's M1, an open ruling. Say so, hand over
            #: no command, and let the walk halt here rather than offer the
            #: command the writer refuses.
            out[node] = NodeApplicability(
                node, name, NODE_STALE,
                f"{name} completed (a step that verifies nothing is terminal on "
                f"completion), but " + (
                    f"nothing for this run names the active candidate's bytes; what a "
                    f"rebuild means for a completed step that verifies nothing is an "
                    f"open ruling (F1 step 5a receipt, M1) — no command here decides it"
                    if digest else no_candidate))
        elif raw == "skipped":
            vouched = excused_by.get(node)
            if isinstance(vouched, dict):
                #: Membership is the caller's decision (the resolver's ordered,
                #: named chain; it never vouches a nameless one); the fields are
                #: provenance for the reader.
                who = str(vouched.get("authorized_by") or "").strip()
                span = str(vouched.get("authorization_span_id") or "").strip()
                provenance = f"{who} (skip_authorization@{span})" if span else who
                if digest:
                    out[node] = NodeApplicability(
                        node, name, NODE_STALE,
                        f"excused by {provenance}; no excusal receipt for this run "
                        f"names the active candidate's bytes, so the excusal is not "
                        f"yet recorded for what would ship — re-record it for these "
                        f"bytes (the record of who excused it stands)",
                        ("apply-skip", node))
                else:
                    out[node] = NodeApplicability(
                        node, name, NODE_STALE, f"excused by {provenance}; {no_candidate}")
            else:
                out[node] = NodeApplicability(
                    node, name, NODE_BLOCKED,
                    f"{name} is skipped in this run's journal without an ordered, "
                    f"named authorization; re-open it, then run it or excuse it "
                    f"through the ordered skip chain",
                    ("reverify-step", node))
        elif node in omitted:
            out[node] = NodeApplicability(
                node, name, NODE_POLICY_PENDING,
                f"excluded by claim policy {selection.policy_version}; exclusion "
                f"not yet recorded for these bytes",
                ("apply-policy-skip", name))
        else:
            out[node] = NodeApplicability(
                node, name, NODE_APPLICABLE, "selected by this release's claims")
    return out


def selection_summary_lines(selection: ClaimSelection) -> list:
    """§1's Ship Gates render: the declared claims and what they selected.

    The wording home, following the `disclosure_lines` precedent one screen up:
    the lock's plan body, the freeze's summary and the preflight's requirements
    view all print the same sentences about the same evaluation, because there
    is one place they come from.
    """
    if not isinstance(selection, ClaimSelection):
        raise VerifyRefusal(
            f"selection_summary_lines needs an evaluated ClaimSelection, got "
            f"{type(selection).__name__}")
    if selection.historical:
        return [
            "Release claims: (none declared — plan predates release_claims)",
            f"Checks required: {', '.join(selection.selected)} — the historical "
            f"fixed set, unchanged and not re-tiered.",
        ]
    lines = [
        f"Release claims: {', '.join(selection.claims)} "
        f"(claim policy {selection.policy_version})",
        f"Checks required: {', '.join(selection.selected)}",
    ]
    if selection.excluded:
        lines.append(
            f"Not applicable: {', '.join(selection.excluded)} — no declared "
            f"claim requires them and each contract is first-run qualified.")
    if selection.unqualified:
        lines.append(
            f"Required despite the claims: {', '.join(selection.unqualified)} — "
            f"contract not yet first-run qualified (§3).")
    if selection.snapshot_pinned:
        lines.append(
            "Pinned by the locked run snapshot: this release keeps the set its "
            "lock recorded, which is stricter than the live policy. A "
            "qualification earned after the lock does not retire an instrument "
            "this run already owes.")
    lines.append(
        f"Rehearsal return: declared {selection.declared_return_mode}, "
        f"effective {selection.effective_return_mode}"
        + (" — upgraded by the first-run rule (§1)." if selection.first_run else "."))
    return lines


def requirement_lines(selection: ClaimSelection) -> list:
    """One line per instrument, saying what this release owes and why.

    §4's requirements view reads from code, not from a second handwritten list;
    this is the instrument half of that table. Every instrument appears —
    including the excluded ones — because a requirements view that silently
    omits what was dropped is how a reader loses track of what was not checked.
    """
    if not isinstance(selection, ClaimSelection):
        raise VerifyRefusal(
            f"requirement_lines needs an evaluated ClaimSelection, got "
            f"{type(selection).__name__}")
    lines = []
    for name in INSTRUMENTS:
        state = "REQUIRED" if name in selection.selected else "NOT APPLICABLE"
        modes = "/".join(REQUIRED_EXECUTION_MODES.get(name, ()))
        lines.append(
            f"{state:<15} {name:<16} node {INSTRUMENT_NODES[name]}  "
            f"[{modes}]  {selection.reasons.get(name, '')}")
    legs = required_legs(selection)
    leg_state = "REQUIRED" if legs else "NOT APPLICABLE"
    leg_detail = (", ".join(legs) if legs else
                  "(none — §6 omits doc/test leg attestations for this class)")
    lines.append(f"{leg_state:<15} {'release legs':<16} {leg_detail}")
    return lines
