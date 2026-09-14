#!/usr/bin/env python3
"""Can this package ship? Three facts, read from the run's own journal.

Mike, 2026-09-07, at maximum frustration after a two-day release:
"I get deny, deny, deny, deny, deny. millions of agent tokens to reason...
Our process is not reliable."

He was right, and here is the measurement that says so. The release machinery
is 21,051 lines. 1,598 of them read the WORLD -- the build guards and the
preflight -- and every real defect this release caught came from those, plus
the agent-executed walks. The other 19,453 lines move the run through its own
states and prove the process was followed. On the night of 2026-09-06 they
produced five refusals and zero findings about the product.

CORRECTION, 2026-09-07 ~02:30Z, before this file is a day old. The 19,453
figure above is INFLATED about sixfold and I am leaving the original sentence
standing with this correction beneath it rather than quietly editing it. Three
of the files I bucketed as ceremony do real work: tropo-build-release.py builds
the box, tropo-publish-release.py uploads, and 9e7003b1.py is the pipeline
runtime that drives 173 non-release runs against 15 release runs and cannot be
deleted for the release's sake. The genuinely release-specific permission
apparatus is about 3,310 lines: the saga orchestrator, the authorization key,
the leg state, and the freeze. Two of the five refusals that cost the night came
from that apparatus; three came from shared machinery that needed fixing, not
deleting. Full working: agents/metis/.tropo-capsule/workspace/
v196-machinery-measurement-CORRECTED.md.

THIS FILE IS A CANDIDATE ANSWER, TO BE SHADOWED AND NOT SWAPPED IN. It answers the only question the fire actually
needs answered, and it reads it from artifacts that already exist:

  1. The bytes are what we think they are.  The zip re-hashes to the digest
     the journal recorded at candidate_built.
  2. The selected instruments resolved ON THOSE BYTES.  Every receipt naming
     that digest goes through the shared resolver (F1 step 7): the latest row
     governs, a FAIL is cured only by a later pass or a later explicit human
     disposition, the frozen policy's excluded instruments are NOT APPLICABLE
     with their disclosure row, and a standing PASS or EXCUSED is preserved.
  3. A human who did not drive the run said go, about those bytes.

Nothing else gates. Not step statuses, not the authorization key's fingerprint,
not the saga's 69 checkpoints, not the scorecard schema, not the ratchet. Those
are records. Records are worth keeping and worth reading; they are not worth
refusing on. That is Mike's own warn-safe ruling (deb77758) and his compiler
ruling (f015eb797361) applied to our own pipeline, which is the one place the
Metis line never applied them.

Exit 0 = GO, and the one line naming what may now happen.
Exit 1 = NO, and the one fact that is missing, in the words of the thing that
is missing it. No second refusal is printed: an operator fixes one thing.

This tool never publishes. It decides. The outward act stays where it is --
tropo-publish-release.py fire -- because uploading bytes to GitHub and a bucket
is real work, not ceremony. What this replaces is the permission apparatus in
front of it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

RECEIPT_KIND = "release-verification-receipt"
CANDIDATE_BUILT = "tropo.release.candidate_built"
CANDIDATE_INVALIDATED = "tropo.release.candidate_invalidated"
#: F1 (f01534a55e2b), committed_substrate REFACTORED: this file's duplicate
#: instrument/skip vocabulary is replaced by the shared reader. Shadow-only
#: authority is unchanged — this judge still reads the journal ITSELF, which is
#: the entire point of a second opinion. What it stops doing is carrying its
#: own copy of the RULES.
#:
#: It had already drifted, and the drift was live: this file accepted
#: `("pass", "passed")` while release_verify.VERDICTS admits only "pass". A
#: receipt saying "passed" therefore cleared the shadow judge and would have
#: been refused by both the freeze and the fire — the freeze/fire/shadow
#: disagreement A178's instrument inventory named as uncertainty 2, sitting in
#: the tree rather than hypothetical. Deriving the names from one module is
#: exactly the cure NODE_INSTRUMENTS already applied to the other half of this
#: same vocabulary after it drifted once before.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import release_applicability as _ra  # noqa: E402
from lib import release_verify as _rv  # noqa: E402
from lib import signoff_targets as _st  # noqa: E402

INSTRUMENTS = _rv.INSTRUMENTS


def read_journal(run_dir: Path) -> list:
    p = run_dir / "run.jsonl"
    if not p.is_file():
        raise SystemExit(f"NO: {p} does not exist, so there is no run to read.")
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def active_digest(rows: list) -> str:
    """The digest of the candidate that is live now, after invalidations."""
    live = None
    for r in rows:
        d = r.get("data") or {}
        kind = r.get("event") or r.get("type") or ""
        if kind == CANDIDATE_BUILT:
            live = str(d.get("candidate_sha256") or "")
        elif kind == CANDIDATE_INVALIDATED:
            if live == str(d.get("candidate_sha256") or ""):
                live = None
    return live or ""


def receipts_for(rows: list, digest: str) -> list:
    """Every receipt row on these bytes, in journal order.

    The WHOLE history, which the shared resolver decides (Argus, step 7 Q1:
    "reuse the authoritative receipt-history semantics rather than a new
    latest-row shortcut"); the latest row per instrument this used to keep was
    that shortcut, and it read a FAIL-then-policy-row history as resolved.
    """
    out = []
    for r in rows:
        d = r.get("data") or {}
        if str(d.get("receipt_kind") or "") != RECEIPT_KIND:
            continue
        if str(d.get("candidate_sha256") or "") != digest:
            continue
        out.append(d)
    return out


def run_uid_of(rows: list, digest: str) -> str:
    """The run these bytes belong to: the live candidate row's `release_run_uid`,
    else the active freeze's, else the first receipt's on these bytes. The
    resolver refuses any receipt naming another run, so a disagreement among
    the rows is still caught, not averaged."""
    for r in rows:
        d = r.get("data") or {}
        kind = r.get("event") or r.get("type") or ""
        if kind == CANDIDATE_BUILT and str(d.get("candidate_sha256") or "") == digest:
            if d.get("release_run_uid"):
                return str(d["release_run_uid"])
    for r in rows:
        d = r.get("data") or {}
        kind = r.get("event") or r.get("type") or ""
        if kind == PACKAGE_FROZEN and str(d.get("package_sha256") or "") == digest:
            if d.get("release_run_uid"):
                return str(d["release_run_uid"])
    for d in receipts_for(rows, digest):
        if d.get("release_run_uid"):
            return str(d["release_run_uid"])
    return ""


PACKAGE_FROZEN = "tropo.release.package_frozen"
PACKAGE_SUPERSEDED = "tropo.release.package_superseded"
POLICY_CONTEXT_BOUND = "policy_context_bound"


def journal_binding(rows: list) -> tuple:
    """The run's one `policy_context_bound` row's binding sha, or ('', why).

    Read from the rows, as everything here is: exactly one such row, whose
    recorded `binding_sha256` is the hash of its own contents (the rule
    `bound_policy` applies for the doors). A journal with no binding row, two,
    or an edited one cannot back a frozen policy, and the judge says so rather
    than checking the frozen digest's syntax and calling that identity (Argus,
    step 7 retest: "shadow still GO on wrong 64-hex binding").
    """
    bound = [r for r in rows if (r.get("event") or r.get("type") or "") == POLICY_CONTEXT_BOUND]
    if len(bound) != 1:
        return "", {}, (f"this run's journal carries {len(bound)} policy_context_bound rows; a run "
                        f"binds its policy exactly once, and a frozen policy is checked against that "
                        f"one row. Nothing here can back the freeze.")
    data = bound[0].get("data") or {}
    sha = str(data.get("binding_sha256") or "")
    if not sha or _ra.canonical_binding_sha(data) != sha:
        return "", {}, ("this run's policy_context_bound row's recorded hash does not match its own "
                        "contents; the binding was edited after bootstrap wrote it, and nothing here "
                        "can back the freeze.")
    return sha, dict(data), ""


def policy_shape_problem(policy, binding_sha) -> str:
    """Why a frozen `policy` block cannot be read as a selection, or ''.

    Argus, step 7 Q1: "malformed is not 'no policy' and cannot fall back to
    legacy". The freeze writes the lock's mapping — every one of its keys
    (`release_verify.POLICY_BINDING_KEYS`), not two of them — and the binding
    digest beside it; anything else is a block this judge cannot honour, and a
    block it cannot honour is a refusal, never the fixed four.
    """
    if not isinstance(policy, dict):
        return f"policy is {type(policy).__name__}, not a mapping"
    missing = [key for key in _rv.POLICY_BINDING_KEYS if key not in policy]
    if missing:
        return f"policy is missing {', '.join(missing)} of the lock's mapping"
    for key in ("selected_instruments", "policy_excluded_instruments"):
        value = policy.get(key)
        if not isinstance(value, (list, tuple)) or not all(isinstance(n, str) and n for n in value):
            return f"{key} is not a list of instrument names"
    sha = str(binding_sha or "")
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        return "policy_binding_sha256 is not a 64-hex digest"
    return ""


def frozen_selection(rows: list, digest: str) -> tuple:
    """(selected, excluded, known, problem): instrument names from the ACTIVE frozen
    policy in the journal, whether the journal actually names one, and the one
    reason the frozen policy cannot be used if there is one.

    The freeze (F1 step 6) writes the lock's own policy mapping onto
    `package_frozen`; a supersession retires it. Read here the way this judge
    reads everything: from the rows, in order, trusting no tool's opinion. Three
    facts must hold before a frozen policy governs (sa.skeptic record 152):
    every supersession must name the freeze it retires — the rule
    `release_package.active_frozen_payload` refuses on, because a supersession
    that matches nothing retires the wrong freeze and both doors raise on it,
    so this judge must not go on reading the freeze it failed to retire; the
    freeze must be about THESE bytes — a frozen row over another digest is
    another candidate's policy; and its selected and excluded sets must
    account for every instrument, or an instrument the block forgot would be
    neither required nor disclosed. No active freeze, or one with no policy
    block (a pre-F1 run): every instrument selected, nothing excluded — the
    fixed four, as before.
    """
    frozen = None
    for r in rows:
        d = r.get("data") or {}
        kind = r.get("event") or r.get("type") or ""
        if kind == PACKAGE_FROZEN:
            frozen = d
        elif kind == PACKAGE_SUPERSEDED:
            old = str(d.get("old_package_sha256") or "")
            active = str((frozen or {}).get("package_sha256") or "")
            if frozen is None or old != active:
                return tuple(INSTRUMENTS), (), False, (
                    f"a package_superseded row names {old[:12] or '(no digest)'} but the active "
                    f"freeze is {active[:12] or 'none'}; the freeze and fire doors refuse this "
                    f"journal (PackageRefusal), so the judge refuses with them. Repair the "
                    f"supersession before asking.")
            frozen = None
    if frozen is None or "policy" not in frozen:
        return tuple(INSTRUMENTS), (), False, ""
    policy = frozen.get("policy")
    frozen_digest = str(frozen.get("package_sha256") or "")
    if frozen_digest != digest:
        return tuple(INSTRUMENTS), (), False, (
            f"the active package_frozen binds {frozen_digest[:12] or '(no digest)'}, not the live "
            f"candidate {digest[:12]}; its policy is another candidate's. Supersede it or "
            f"freeze these bytes.")
    shape = policy_shape_problem(policy, frozen.get("policy_binding_sha256"))
    if shape:
        return tuple(INSTRUMENTS), (), False, (
            f"the active package_frozen on {digest[:12]} carries a policy block this judge "
            f"cannot read ({shape}); malformed is not 'no policy' and does not fall back to "
            f"the fixed four. Supersede it and re-freeze.")
    #: Identity, not syntax: the frozen binding must be THIS run's binding, read
    #: from the journal's own row (Argus, step 7 retest).
    bound, bound_data, binding_problem = journal_binding(rows)
    if binding_problem:
        return tuple(INSTRUMENTS), (), False, binding_problem
    frozen_binding = str(frozen.get("policy_binding_sha256") or "")
    if frozen_binding != bound:
        return tuple(INSTRUMENTS), (), False, (
            f"the active package_frozen on {digest[:12]} was bound under claim-policy binding "
            f"{frozen_binding[:12]}, but this run's journal binds {bound[:12]}; the freeze is not "
            f"this run's evidence. Supersede it and re-freeze.")
    selected = tuple(str(n) for n in (policy.get("selected_instruments") or ()))
    excluded = tuple(str(n) for n in (policy.get("policy_excluded_instruments") or ())
                     if str(n) not in selected)
    named = set(selected) | set(excluded)
    if named != set(INSTRUMENTS):
        missing = sorted(set(INSTRUMENTS) - named)
        unknown = sorted(named - set(INSTRUMENTS))
        return tuple(INSTRUMENTS), (), False, (
            f"the frozen policy on {digest[:12]} does not account for every instrument"
            + (f" (missing: {', '.join(missing)})" if missing else "")
            + (f" (unknown: {', '.join(unknown)})" if unknown else "")
            + "; an instrument it forgot would be neither required nor disclosed.")
    #: Contents, not only identity (Argus's final step 7 probe): an authentic
    #: binding sha over a frozen block whose lists were changed is the fire's
    #: refusal too (`frozen_policy_refusal` against the lock's mapping). This
    #: judge holds the binding row, which carries the same facts, and compares
    #: them by the same names through the one shared table.
    mismatch = _ra.frozen_policy_matches_binding_row(policy, bound_data)
    if mismatch:
        return tuple(INSTRUMENTS), (), False, (
            f"the active package_frozen on {digest[:12]} records a policy that is not this run's "
            f"bound policy: {mismatch}; the evidence it froze is not this run's. Supersede it and "
            f"re-freeze.")
    return selected, excluded, True, ""


def human_go(rows: list, digest: str, run_folder=None) -> dict:
    """The last accepted signoff by someone who did not drive the run, covering
    THE PUBLIC-FIRE DECISION on these bytes.

    F1 step 14b (ruling f015f679b22e §2): "public-fire scope is always distinct
    from test/encounter acceptance, even when both use an accepted verdict."
    The go this judge wants is the fire criterion of the terminal leaf
    (`3dd817cb`), read from the journal's own preserved declarations through
    `signoff_targets.covers`: a legacy record counts only in its original scope
    (that step); a new-format answer counts only if it lists the fire criterion,
    still matches the snapshot it bound, and names THESE bytes. A signoff on the
    cold-walk or the harness is acceptance of a test, and it authorizes nothing
    outward. A journal that never declared the terminal leaf accepts only a
    legacy answer scoped to it.
    """
    decls = _st.declarations_from_rows(rows)
    fire_ids = _st.fire_criterion_ids(decls)
    context = _st.current_context(rows, run_folder=run_folder)
    drivers = {str(r.get("actor") or "") for r in rows
               if r.get("event") in ("step_completed", "step_started")}
    best = None
    for r in rows:
        if r.get("event") != "human_signoff":
            continue
        d = r.get("data") or {}
        if str(d.get("verdict") or "") != "accepted":
            continue
        who = str(r.get("actor") or "")
        if not who or who in drivers:
            continue
        if fire_ids:
            if not any(_st.covers(r, cid, decls, candidate_sha256=digest, context=context)[0]
                       for cid in fire_ids):
                continue
        else:
            scoped = str(d.get("step") or r.get("step") or "")
            if _st.is_new_format(r) or scoped != _st.PUBLIC_FIRE_STEP:
                continue
        best = {"who": who, "at": r.get("ts"), "step": r.get("step"),
                "covers": list(d.get(_st.SATISFIES_KEY)
                               or [f"{_st.PUBLIC_FIRE_STEP} (legacy step scope)"])}
    return best or {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-dir", required=True, help="the release run folder")
    ap.add_argument("--candidate", required=True, help="path to the .zip about to ship")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    run_dir, zip_path = Path(args.run_dir), Path(args.candidate)
    rows = read_journal(run_dir)

    digest = active_digest(rows)
    if not digest:
        return say(args, False, "no live candidate on this run: nothing was built, or every "
                                "candidate built was invalidated. Build one.")

    if not zip_path.is_file():
        return say(args, False, f"the candidate file {zip_path} does not exist.")
    h = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    if h != digest:
        return say(args, False, f"the bytes are not the bytes: {zip_path.name} hashes to "
                                f"{h[:12]}, the run recorded {digest[:12]}. Something changed "
                                f"under the verification.")

    #: F1 step 7: WHICH instruments this release owed is a fourth fact about
    #: the bytes, and it sits in the same journal this judge already trusts for
    #: the digest — the active `package_frozen` row's `policy` block, which the
    #: freeze wrote from the lock's own mapping (step 6). The judge reads it
    #: from the journal, never from the freeze tool, so it stays a second
    #: opinion about WHICH rows exist. A journal with no frozen policy keeps
    #: the fixed four.
    selected, excluded, known, problem = frozen_selection(rows, digest)
    if problem:
        return say(args, False, problem)
    #: WHAT the rows mean is not a second opinion (Argus, step 7 Q1: "reuse the
    #: authoritative receipt-history semantics rather than a new latest-row
    #: shortcut"). The whole history of every receipt on these bytes goes
    #: through `release_verify.resolve_receipt_set`, the one decision the
    #: freeze and the fire make: the latest row governs; a FAIL is cured only
    #: by a LATER pass or a LATER explicit human disposition; a policy row never
    #: resolves a known failure and never stands in for a SELECTED instrument;
    #: agreeing pass duplicates refuse unless the winner self-certifies; an
    #: unsigned skip refuses; and a valid PASS or EXCUSED standing on an
    #: EXCLUDED instrument is preserved, never relabelled. With no frozen
    #: policy the reader is the pre-F1 one: the fixed four, and a claim-policy
    #: row on any of them is the contradiction it is. This judge keeps its own
    #: sentence for GO; a refusal is printed in the resolver's words, so the
    #: shadow and the doors say no for the same reason.
    receipts = receipts_for(rows, digest)
    run_uid = run_uid_of(rows, digest)
    if not run_uid:
        return say(args, False, f"no row on this run names its release_run_uid, so the receipts "
                                f"on {digest[:12]} cannot be tied to the run that produced them.")
    kwargs = {"required": selected, "excluded": excluded} if known else {}
    try:
        resolved = _rv.resolve_receipt_set(receipts, run_uid, digest, **kwargs)
    except _rv.VerifyRefusal as exc:
        return say(args, False, str(exc))
    except Exception as exc:  # a receipt row this judge cannot even read
        return say(args, False, f"a receipt on {digest[:12]} could not be read: {exc}")
    not_applicable = [f"{r.instrument} NOT APPLICABLE (claim policy {r.policy_version or '?'})"
                      for r in _rv.policy_excluded(resolved)]
    excused = [f"{r.instrument} EXCUSED, NOT VERIFIED, by {r.authorized_by}"
               for r in _rv.explicitly_excused(resolved)]

    go = human_go(rows, digest, run_folder=run_dir)
    if not go:
        return say(args, False, "no accepted signoff from someone who did not drive this run "
                                f"covering the public-fire decision ({_st.PUBLIC_FIRE_STEP}) on "
                                f"{digest[:12]}. A test or encounter acceptance is not fire "
                                "authorization; a person who did not execute the steps has to "
                                "say go to the fire itself.")

    passed = [name for name in list(selected) + list(excluded)
              if name in resolved and resolved[name].verdict == "pass"]
    verdict_line = (f"{', '.join(passed)} pass on it"
                    + (f"; {'; '.join(not_applicable)} (no declared claim "
                       f"required these; nothing was excused)" if not_applicable else "")
                    + (f"; ⚠ {'; '.join(excused)} (verdict on these bytes unknown, "
                       f"proceeding on the founder's word)" if excused else ""))
    return say(args, True,
               f"{zip_path.name} may ship. Digest {digest[:12]}; {verdict_line}; "
               f"{go['who']} said go at {go['at']}.",
               digest=digest, signoff=go, excused=excused,
               not_applicable=not_applicable)


def say(args, ok: bool, msg: str, **extra) -> int:
    if args.json:
        print(json.dumps({"go": ok, "reason": msg, **extra}, indent=2, sort_keys=True))
    else:
        print(("GO — " if ok else "NO — ") + msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
