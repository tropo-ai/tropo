#!/usr/bin/env python3
"""Q9: verify a real harness receipt exists. Never run the harness.

    python3 vault/tools/tropo-check-harness-receipt.py --activation-uid <uid>

This is the verification_command for WorkflowNode `a0f2bea8`
(release-harness-gate). A148's ruling, evt_a9360f18f56fe472_00000027.

WHY THIS SHAPE. `sa.release-test-harness` is a session-agent (24b57c2a, owned by
Vela), not a tool with an entry point — I checked the registry before proposing
this. Mike activates it externally. So the node cannot RUN the harness, and it
must not synthesize a verdict on the harness's behalf: an engine that writes its
own evidence has verified nothing.

What it can do is check that the evidence is real, and that is the whole job.

A RUN-EVENT RECEIPT ALONE IS NOT SELF-AUTHORIZING. That is the load-bearing
half. Anything writing into the run can produce a receipt saying the harness
passed; the receipt is a claim, not proof. So `evidence_ref` must resolve to a
typed test-run record owned by the harness agent, and that record's own release
and package identity must agree with the receipt's. Without that second hop, the
gate checks that someone said the right words.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent

#: The session-agent that owns real harness evidence. Not a tool; never invoked.
HARNESS_AGENT_UID = "24b57c2a"
HARNESS_AGENT_NAME = "sa.release-test-harness"

#: The release-pipeline leaf this tool executes (v1.92 Stream 1, AC2).
#: A DELIBERATE SUBTLETY, recorded because it reads wrong at a glance: a0f2bea8
#: is bound tool-kind to the RECEIPT CHECK, not to the harness run. The harness
#: itself is `sa.release-test-harness`, a session agent Mike activates, and the
#: leaf is explicit that this node "checks that its evidence exists and
#: resolves, and never executes it". The machine-performed part of this leaf is
#: therefore the check, and that is what a runner can run unattended. The locked
#: spec's own enumeration agrees: it names five agent-executed leaves and this
#: is not among them.
PIPELINE_BINDINGS = (
    {
        "step_uid": "a0f2bea8",
        "kind": "tool",
        "entry": "tropo-check-harness-receipt.py:main",
        "description": "check the release harness receipt resolves for this activation",
    },
)

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_USAGE = 2


class HarnessEvidenceRefusal(Exception):
    """The harness instrument cannot be shown to have run against this package."""


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def find_harness_receipt(events, release_run_uid: str, candidate_sha256: str) -> dict:
    """Exactly one passing agent-executed harness receipt for these bytes."""
    release_verify = _load("q9_verify", "lib/release_verify.py")

    candidates = []
    for event in events or []:
        data = event.get("data") or {}
        if str(data.get("receipt_kind") or "") != release_verify.RECEIPT_KIND:
            continue
        if str(data.get("instrument") or "") != "release-harness":
            continue
        if str(data.get("release_run_uid") or "") != release_run_uid:
            continue
        if str(data.get("candidate_sha256") or "") != candidate_sha256:
            continue
        candidates.append(data)

    # New adopted histories use the same precedence as freeze/publish. Keep
    # original legacy checking unchanged; do not count an attestation history
    # as multiple executions merely because it includes a resolved disposition.
    if any(row.get('origin') == 'candidate-only' for row in candidates):
        try:
            _winner, raw = release_verify.decide_instrument_history(
                [(release_verify.validate_receipt(row), row) for row in candidates],
                instrument='release-harness', expected_sha256=candidate_sha256,
                release_run_uid=release_run_uid)
        except release_verify.VerifyRefusal as exc:
            raise HarnessEvidenceRefusal(str(exc)) from exc
        candidates = [raw]

    # An authorized skip writes a receipt with verdict `skipped` into the same
    # set (Mike-ruled 2026-09-09). That is an EXCUSAL the freeze and the fire
    # read; it is not evidence that the harness ran, which is the only thing
    # this gate certifies. Name it rather than reporting a bare absence.
    excusals = [c for c in candidates if str(c.get("verdict") or "") == "skipped"]
    candidates = [c for c in candidates if str(c.get("verdict") or "") != "skipped"]
    if excusals and not candidates:
        last = excusals[-1]
        raise HarnessEvidenceRefusal(
            f"the release-harness was EXCUSED on run {release_run_uid} by "
            f"{last.get('authorized_by')} ({last.get('evidence_ref')}), not run. An "
            f"excusal is not harness evidence: this gate certifies that the harness "
            f"RAN against these bytes. After an authorized skip the step is skipped, "
            f"not started; the freeze and the fire read the excusal and say so."
        )

    if not candidates:
        raise HarnessEvidenceRefusal(
            f"no release-harness receipt on run {release_run_uid}. The harness "
            f"is activated by Mike, not by this node — an absent receipt means "
            f"it has not run, and this gate will not run it."
        )
    if len(candidates) > 1:
        # v1.92 addendum (vela-v74, 2026-08-26, Mike-directed "most lightweight
        # fix"), matching lib/release_verify.py:resolve_receipt_set's identical
        # rule for the four-instrument freeze check: a later receipt may
        # self-certify why two exist via supersedes_duplicate_receipt:true +
        # a non-empty duplicate_reason — additive, outside the closed receipt
        # schema, same shape as candidate_invalidated_payload's already-solved
        # pattern for the candidate axis. Without that declaration, refuse
        # exactly as before; ambiguity here is never about WHICH BYTES (every
        # candidate already names the identical frozen sha, keyed above), only
        # about which EVENT is authoritative. A proper explicit retraction
        # event is the permanent fix and stays deferred to v1.93.
        latest = candidates[-1]
        if not (latest.get("supersedes_duplicate_receipt")
                and str(latest.get("duplicate_reason") or "").strip()):
            raise HarnessEvidenceRefusal(
                f"{len(candidates)} release-harness receipts on run "
                f"{release_run_uid}; exactly one is legal and two means one of "
                f"them is unaccounted for. (The later receipt may declare "
                f"supersedes_duplicate_receipt:true + duplicate_reason to "
                f"self-certify why two exist.)"
            )
        candidates = [latest]

    receipt = release_verify.validate_receipt(candidates[0])
    if receipt.release_run_uid != release_run_uid:
        raise HarnessEvidenceRefusal(
            f"the harness receipt belongs to run {receipt.release_run_uid}, "
            f"not {release_run_uid}"
        )
    if receipt.candidate_sha256 != candidate_sha256:
        raise HarnessEvidenceRefusal(
            f"the harness tested {receipt.candidate_sha256[:12]} and the "
            f"candidate about to be verified is {candidate_sha256[:12]}"
        )
    if receipt.execution_mode != "agent":
        raise HarnessEvidenceRefusal(
            f"the harness receipt records execution_mode "
            f"{receipt.execution_mode!r}; harness evidence is produced by an "
            f"agent, and a machine-mode receipt here means something "
            f"synthesized it"
        )
    if receipt.verdict != "pass":
        raise HarnessEvidenceRefusal(
            f"the harness reported {receipt.verdict!r}. A present receipt is "
            f"not a passing one."
        )
    result = receipt.as_dict()
    for key in ("origin", "attested_by", "attested_at", "attempt_id", "candidate_attempt_ref",
                "execution", "adoption_evidence"):
        if key in candidates[0]:
            result[key] = candidates[0][key]
    return result



def capture_adoption_evidence(record: dict, evidence_dir: Path) -> dict:
    """Use the scenario verifier's one consumed-proof inventory, never a second scanner."""
    from lib import candidate_scenario
    capture = getattr(candidate_scenario, 'evidence_fingerprint', None)
    if capture is None:
        raise HarnessEvidenceRefusal('complete consumed-evidence fingerprint unavailable; adoption cannot qualify')
    try:
        result = capture(record, Path(evidence_dir))
    except Exception as exc:
        raise HarnessEvidenceRefusal(f'consumed candidate evidence unavailable: {exc}') from exc
    if (not isinstance(result, dict) or result.get('schema_version') != 1
            or not isinstance(result.get('files'), list) or not result['files']):
        raise HarnessEvidenceRefusal('scenario verifier returned no consumed-evidence fingerprint')
    return result


def validate_adoption_evidence(receipt: dict, fm: dict) -> dict:
    """Bind original execution and the full retained proof to this wrapper and receipt."""
    from lib._identity import _resolve_principal_uid
    from lib import release_verify
    if receipt.get('origin') != 'candidate-only' or fm.get('origin') != 'candidate-only':
        raise HarnessEvidenceRefusal('adoption origin disagrees between receipt and wrapper')
    if (fm.get('type') != 'test-run' or fm.get('verdict') != 'pass'
            or fm.get('status') != 'done' or fm.get('stage') != 'done'
            or fm.get('evidence_for_instruments') != ['release-harness']):
        raise HarnessEvidenceRefusal('adoption wrapper no longer describes a completed harness attestation')
    reference = receipt.get('candidate_attempt_ref')
    if not isinstance(reference, dict) or reference != fm.get('candidate_attempt_ref'):
        raise HarnessEvidenceRefusal('adoption receipt and wrapper disagree on the retained attempt')
    evidence_dir = Path(str(reference.get('evidence_dir') or ''))
    path = evidence_dir / 'scenario-record.json'
    if not reference.get('evidence_dir') or not path.is_file():
        raise HarnessEvidenceRefusal(f'retained record {path} is unavailable, not verified')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != reference.get('record_sha256'):
        raise HarnessEvidenceRefusal('retained scenario record changed after it was adopted')
    try:
        record = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise HarnessEvidenceRefusal('retained scenario record is unreadable') from exc
    execution = record.get('execution')
    if not isinstance(execution, dict) or not execution.get('executor_principal_uid') or not execution.get('executor'):
        raise HarnessEvidenceRefusal('original scenario execution provenance is unavailable')
    root = TOOLS.parent.parent
    principal = _resolve_principal_uid(str(execution['executor']), root)
    attester = _resolve_principal_uid(str(receipt.get('attested_by') or ''), root)
    if principal != execution['executor_principal_uid'] or principal is None or attester is None or principal == attester:
        raise HarnessEvidenceRefusal('original executor/attester identity or independence cannot be verified')
    if execution != receipt.get('execution') or execution != fm.get('execution'):
        raise HarnessEvidenceRefusal('original execution provenance differs from the attestation')
    for field, expected in (
        ('executed_by', execution['executor']), ('attested_by', receipt.get('attested_by')),
        ('started_at', (record.get('times') or {}).get('started_at')),
        ('completed_at', (record.get('times') or {}).get('completed_at')),
        ('attested_at', receipt.get('attested_at')),
        ('scenario_version', record.get('scenario_version')),
        ('return_coverage', (record.get('outcome') or {}).get('return_coverage')),
    ):
        if fm.get(field) != expected:
            raise HarnessEvidenceRefusal(f'adoption wrapper disagrees with original {field}')
    if (receipt.get('executor_or_attester') != execution['executor']
            or receipt.get('started_at') != fm.get('started_at')
            or receipt.get('completed_at') != fm.get('completed_at')
            or receipt.get('attempt_id') != reference.get('attempt_id')
            or record.get('candidate_sha256') != receipt.get('candidate_sha256')
            or record.get('scenario_version') != release_verify.contract_version_for('release-harness')
            or receipt.get('scenario_version') != record.get('scenario_version')):
        raise HarnessEvidenceRefusal('adoption receipt differs from original execution or current scenario contract')
    proof = receipt.get('adoption_evidence')
    if not isinstance(proof, dict) or not proof or proof != fm.get('adoption_evidence'):
        raise HarnessEvidenceRefusal('adoption has no matching consumed-evidence fingerprint')
    if capture_adoption_evidence(record, evidence_dir) != proof:
        raise HarnessEvidenceRefusal('consumed candidate evidence changed after verification/adoption')
    return record


def resolve_evidence(receipt: dict, read_entry) -> dict:
    """The second hop: the receipt must point at a real record the agent owns.

    Without this the gate is satisfied by anything that can append to the run.
    The receipt says the harness passed; this asks the harness's own record
    whether it agrees.
    """
    ref = str(receipt.get("evidence_ref") or "").strip()
    if not ref:
        raise HarnessEvidenceRefusal("the harness receipt carries no evidence_ref")

    uid = Path(ref).stem if "/" in ref else ref
    entry = read_entry(uid)
    if entry is None:
        raise HarnessEvidenceRefusal(
            f"the harness receipt's evidence_ref {ref!r} does not resolve to a "
            f"governed record. A receipt pointing at nothing is a claim, not "
            f"evidence."
        )

    fm = entry.get("frontmatter") or {}
    owner = str(fm.get("owner") or "")
    executed_by = str(fm.get("executed_by") or fm.get("agent") or "")
    if HARNESS_AGENT_UID not in (owner, executed_by) and \
       HARNESS_AGENT_NAME not in (owner, executed_by):
        raise HarnessEvidenceRefusal(
            f"evidence {uid} is owned by {owner or executed_by or '(unset)'}, "
            f"not {HARNESS_AGENT_NAME}. Evidence the harness did not produce "
            f"cannot show the harness ran."
        )

    # A148 fix 2: `if recorded and ...` made an ABSENT field pass. A test-run
    # naming neither a release run nor a package could authorize a release —
    # the weakest possible evidence satisfied the strongest check, because
    # silence read as agreement.
    #
    # Both fields must be present AND equal. This is the same
    # absence-is-not-agreement shape as G99's index comment and my own
    # unknown-versus-empty bug: a missing value is not a matching one.
    # v1.91 S2 (3fb41c99): the evidence record's OWN frontmatter field stays
    # `package_sha256` -- that is sa.release-test-harness's contract (Vela's
    # lane), unrelated to and untouched by the receipt-shape unification.
    # Only the VALUE side changed: the receipt no longer carries a
    # package_sha256 key to read it from.
    for field, expected, label in (
        ("release_pipeline_run_uid", receipt["release_run_uid"], "release run"),
        ("package_sha256", receipt["candidate_sha256"], "package"),
    ):
        recorded = str(fm.get(field) or "")
        if not recorded:
            raise HarnessEvidenceRefusal(
                f"evidence {uid} names no {label}. Evidence that does not say "
                f"which {label} it covers cannot show the harness ran against "
                f"this one; absence is not agreement."
            )
        if recorded != expected:
            raise HarnessEvidenceRefusal(
                f"evidence {uid} records {label} {recorded[:12]} but the "
                f"receipt claims {str(expected)[:12]}; the two do not describe "
                f"the same run"
            )
    if (fm.get("origin") == "candidate-only" or receipt.get("origin") == "candidate-only"
            or "candidate_attempt_ref" in receipt):
        record = validate_adoption_evidence(receipt, fm)
        return {"uid": uid, "owner": owner or executed_by,
                "return_coverage": record['outcome']['return_coverage']}
    return {"uid": uid, "owner": owner or executed_by}


def check(activation_uid: str) -> dict:
    runtime = _load("q9_runtime", "9e7003b1.py")
    release_package = _load("q9_package", "lib/release_package.py")

    activation = runtime.read_vault_entry(activation_uid)
    if activation is None:
        raise HarnessEvidenceRefusal(f"activation {activation_uid} does not resolve")
    run_uid = str((activation.get("frontmatter") or {}).get("pipeline_run_uid") or "")
    run = runtime.read_vault_entry(run_uid) if run_uid else None
    if run is None:
        raise HarnessEvidenceRefusal(
            f"activation {activation_uid} names no resolvable pipeline run")
    run_folder = str((run.get("frontmatter") or {}).get("run_folder") or "")
    if not run_folder:
        raise HarnessEvidenceRefusal(f"run {run_uid} declares no run_folder")

    # v1.91 S2 (3fb41c99), Argus A155's ruling parts 2/3: this node is one of
    # the four VERIFY instruments (release-harness-gate, a0f2bea8) -- it runs
    # BEFORE a freeze can exist under the post-split design (freeze requires
    # four passing receipts, which requires verify to have already run).
    # Requiring active_frozen_payload here made this gate unreachable by
    # construction on every real release since the split, the same defect
    # emit_release_verification_receipt had. Bound to the active CANDIDATE
    # instead -- the freeze gate re-hashes and re-binds at freeze time, where
    # the weld can be true.
    events = runtime.read_events(runtime.VAULT_ROOT / run_folder)
    active = release_package.active_candidate(events, run_uid)
    if not active or not str(active.get("candidate_sha256") or ""):
        raise HarnessEvidenceRefusal(
            f"run {run_uid} has no active candidate, so there is nothing for "
            f"the harness to have tested")

    receipt = find_harness_receipt(events, run_uid, str(active["candidate_sha256"]))
    evidence = resolve_evidence(receipt, runtime.read_vault_entry)
    if receipt.get('origin') == 'candidate-only':
        from lib import release_applicability as applicability, release_verify
        context = applicability.bound_policy(events, run['frontmatter'], activation_uid=activation_uid,
            run_uid=run_uid, release_root_uid=runtime.RELEASE_PIPELINE_ROOT_UID,
            declared_pipeline_uid=applicability.declared_pipeline_uid(activation.get('frontmatter'), events) or None)
        if context.status != applicability.CONTEXT_VERIFIED:
            raise HarnessEvidenceRefusal('adopted evidence requires the current verified release policy binding')
        binding = context.binding or {}
        if 'release-harness' not in (binding.get('selected') or []):
            raise HarnessEvidenceRefusal('release-harness is not selected by the current bound policy')
        rehearsal = _load('q9_adoption_coverage', 'tropo-candidate-rehearsal.py')
        coverage = next((key for key, value in release_verify.RETURN_MODE_COVERAGE.items()
                         if value == evidence.get('return_coverage')), '')
        ok, reason = rehearsal.evidence_satisfies(binding.get('effective_return_mode'), {
            'candidate_sha256': receipt['candidate_sha256'], 'scenario_version': receipt['scenario_version'],
            'coverage': coverage, 'passed': True, 'adapter_kind': 'real', 'status': 'completed'},
            receipt['candidate_sha256'], release_verify.contract_version_for('release-harness'))
        if not ok:
            raise HarnessEvidenceRefusal(f'adopted return coverage no longer satisfies the bound run: {reason}')
    return {"run": run_uid, "candidate_sha256": receipt["candidate_sha256"],
            "evidence": evidence}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--activation-uid", required=True)
    args = parser.parse_args(argv)
    try:
        result = check(args.activation_uid)
    except HarnessEvidenceRefusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        print(f"  Rerun after the harness records evidence: python3 "
              f"vault/tools/tropo-check-harness-receipt.py --activation-uid "
              f"{args.activation_uid}", file=sys.stderr)
        return EXIT_REFUSED
    except Exception as exc:  # noqa: BLE001 -- unreadable state is a refusal
        print(f"REFUSED: harness evidence could not be read: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    print(f"✓ release-harness evidence verified — run {result['run']}, candidate "
          f"{result['candidate_sha256'][:12]}…, evidence {result['evidence']['uid']} "
          f"owned by {result['evidence']['owner']}")
    return EXIT_OK


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
