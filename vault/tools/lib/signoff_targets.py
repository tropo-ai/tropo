#!/usr/bin/env python3
"""signoff_targets — one home for WHICH human criteria a `human_signoff` answers.

F1 step 14b, built as Argus A178 ruled in f015f679b22e §2 ("Criterion IDs and
one-answer fanout — PROCEED with snapshot-bound IDs"):

  · a criterion is addressed as ``<step_uid>#<index>``, the index zero-based
    into the COMPLETE preserved ``exit_criteria`` array of that step — never an
    index over its human-only subset. A bare step uid is a single-criterion
    shorthand only when that step's snapshot has exactly one criterion, and it
    normalizes to ``#0``. Identity is never parsed from the text after
    ``human:``; a criterion's owning step and the subject a human expression
    happens to name are distinct facts.
  · addresses are local to a declaration snapshot. An answer binds the digest of
    each target step's criteria array as it stood when the answer was written,
    so a criterion inserted or reordered afterwards is NOT satisfied by the
    earlier answer, and the comparison is always against the run's PRESERVED
    declarations (the journal's ``step_declared`` rows, latest amendment
    winning), never the live node file.
  · one answer may cover only the SAME decision: every target's human question
    must be identical after whitespace normalization, and public-fire scope is
    always distinct from test/encounter acceptance. When equivalence is not
    deterministic the fan-out is refused whole — no partially appended, smaller
    guessed set — and separate decisions are presented.
  · both writers (``action_resume`` and ``action_human_signoff`` in the engine)
    resolve their targets here; every reader (the engine's ``human:`` criterion
    and pending detection, the shadow judge, the public-fire gate) asks
    ``covers``. Identity and criterion normalization are shared; each reader's
    own authorization policy — accepted verdicts, signer independence, the
    human-owner exemption — stays where it is and is passed in as ``accept``.
  · a new-format event that is malformed or mismatched never downgrades to
    legacy step matching. A legacy (step-scoped) event stays readable in its
    original valid scope: the one step it names, every human criterion of that
    step, and nothing wider. Insufficient scope for a pending outward act is a
    refusal that names the criterion, never an inference of permission.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from pathlib import Path

from lib.governed_path import UID_HEX_PATTERN

#: publish-official-release — the release pipeline's terminal leaf, the one
#: outward act. Its human criterion is THE public-fire decision.
PUBLIC_FIRE_STEP = "3dd817cb"
SCOPE_PUBLIC_FIRE = "public-fire"
SCOPE_ACCEPTANCE = "acceptance"

HUMAN_PREFIX = "human:"
SATISFIES_KEY = "satisfies_criteria"
DIGESTS_KEY = "criteria_digests"
SCOPE_KEY = "scope"
SIGNOFF_EVENT = "human_signoff"
RELEASE_PIPELINE = "634913c2"
# One field set for the complete producer binding, its reader, and detection
# of partial new-format answers. Presence (even an empty value) is a marker.
RELEASE_BINDING_KEYS = ("release_run_uid", "release_activation_uid",
                        "declaration_digest", "candidate_sha256")


def current_context(rows, *, run_folder=None, run_frontmatter=None) -> dict:
    """Trusted release identity from the run seed and verified snapshot, never an answer.

    Missing/contradictory context remains an explicit refusal for new release
    answers. Historical step-scoped answers retain their separate legacy rule.
    """
    from lib import release_package, ignition
    seeds = [r for r in rows if (r.get("event") or r.get("type")) == "run_created"]
    fm = run_frontmatter or {}
    seed = (seeds[0].get("data") or {}) if len(seeds) == 1 else {}
    release = (str(seed.get("pipeline_uid") or seed.get("pipeline") or "") == RELEASE_PIPELINE
               or str(fm.get("pipeline") or "") == RELEASE_PIPELINE)
    if not release:
        release = any((r.get("event") or r.get("type")) == release_package.CANDIDATE_BUILT_EVENT
                      for r in rows)
    result = {"is_release": release}
    if not release:
        return result
    try:
        if len(seeds) != 1:
            raise ValueError("release signoff needs one run_created identity")
        if str(seed.get("pipeline_uid") or seed.get("pipeline") or "") != RELEASE_PIPELINE:
            raise ValueError("run seed belongs to another pipeline")
        run = str(seed.get("pipeline_run_uid") or "")
        activation = str(seed.get("activation_uid") or seeds[0].get("trace_id") or "")
        if not run or not activation:
            raise ValueError("release signoff needs run and activation identity")
        if seeds[0].get("trace_id") and seeds[0]["trace_id"] != activation:
            raise ValueError("run seed trace disagrees with its activation")
        if fm and (str(fm.get("uid") or "") != run or str(fm.get("activation") or "") != activation
                   or fm.get("pipeline") != RELEASE_PIPELINE):
            raise ValueError("run entry disagrees with journal identity")
        if run_folder is None:
            raise ValueError("release signoff needs its verified declaration snapshot")
        snapshot = ignition.load_snapshot(Path(run_folder) / "declaration-snapshot.json")
        digest = str(snapshot["declaration_digest"])
        if snapshot["pipeline_uid"] != RELEASE_PIPELINE:
            raise ValueError("snapshot belongs to another pipeline")
        if seed.get("declaration_digest") and seed["declaration_digest"] != digest:
            raise ValueError("run seed disagrees with its declaration snapshot")
        if not digest or (fm and str(fm.get("declaration_digest") or "") != digest):
            raise ValueError("release signoff needs the verified declaration digest")
        active = release_package.active_candidate(rows, run)
        if (active or {}).get("release_activation_uid") not in (None, "", activation):
            raise ValueError("active candidate belongs to another activation")
        candidate = str((active or {}).get("candidate_sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", candidate):
            raise ValueError("release signoff needs a current noninvalidated candidate")
        result.update(release_run_uid=run, release_activation_uid=activation,
                      declaration_digest=digest, candidate_sha256=candidate)
    except (ValueError, OSError, KeyError, ignition.SnapshotRefusal,
            release_package.PackageRefusal) as exc:
        result["error"] = str(exc)
    return result


def operation_key(declarations, step: str) -> tuple:
    """Exact preserved operation bindings; absence cannot establish equivalence."""
    declaration = (declarations or {}).get(step)
    if not isinstance(declaration, dict):
        return ()
    fields = ("instructions_ref", "verification_command", "entry", "subject", "operation")
    values = tuple(str(declaration.get(k) or "").strip() for k in fields)
    return values if any(values) else ()

#: The uid half of a criterion id is the studio's governed uid shape, read from its
#: one home (lib.governed_path.UID_HEX_PATTERN; test_uid_shape_has_one_home) rather
#: than a local hex-length literal — the index half is this module's own.
_ID_RE = re.compile(r"^(%s)(?:#(0|[1-9][0-9]*))?$" % UID_HEX_PATTERN)


class SignoffTargetRefusal(Exception):
    """A fan-out that cannot be resolved deterministically. Nothing is appended."""


# ---------------------------------------------------------------------------
# The preserved declarations
# ---------------------------------------------------------------------------


def declarations_from_rows(rows: Iterable[dict]) -> Dict[str, List[str]]:
    """``step_uid -> preserved exit_criteria`` from a run's journal rows.

    The same rule the engine's ``get_step_declarations`` applies to criteria:
    ``step_declared`` carries the array, the latest ``step_criteria_amended``
    for that step replaces it. Readers that hold only ``run.jsonl`` (the shadow
    judge, the public-fire gate) rebuild the snapshot from here; the engine
    passes its own declarations, which say the same thing.
    """
    decls: Dict[str, List[str]] = {}
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        kind = str(row.get("event") or row.get("type") or "")
        data = row.get("data") or {}
        sid = str(data.get("step_id") or "").strip()
        if not sid:
            continue
        if kind == "step_declared":
            decls[sid] = [str(c) for c in (data.get("exit_criteria") or [])]
        elif kind == "step_criteria_amended" and sid in decls and "exit_criteria" in data:
            decls[sid] = [str(c) for c in (data.get("exit_criteria") or [])]
    return decls


def criteria_of(declarations, step_uid: str) -> Optional[List[str]]:
    """The preserved criteria array of one step, whichever shape the caller holds
    (``{step: [criteria]}`` or the engine's ``{step: declaration-dict}``)."""
    decl = (declarations or {}).get(step_uid)
    if decl is None:
        return None
    if isinstance(decl, dict):
        return [str(c) for c in (decl.get("exit_criteria") or [])]
    return [str(c) for c in decl]


def is_human(criterion: str) -> bool:
    return str(criterion).strip().startswith(HUMAN_PREFIX)


def question(criterion: str) -> str:
    """The declared question, whitespace-normalized. Exact match is the only
    equivalence; nothing here reads meaning into it."""
    return " ".join(str(criterion).strip()[len(HUMAN_PREFIX):].split())


def criterion_id(step_uid: str, index: int) -> str:
    return f"{step_uid}#{int(index)}"


def parse_criterion_id(text: str) -> Tuple[str, Optional[int]]:
    """``(step_uid, index | None)``; None is the bare-uid shorthand, resolved by
    ``normalize_target`` against the snapshot, never assumed."""
    m = _ID_RE.match(str(text or "").strip())
    if not m:
        raise SignoffTargetRefusal(
            f"{text!r} is not a criterion id; the shape is <step_uid>#<index> "
            f"(zero-based into the step's complete exit_criteria), or a bare "
            f"step uid when that step declares exactly one criterion")
    return m.group(1), (int(m.group(2)) if m.group(2) is not None else None)


def criteria_digest(criteria: Sequence[str]) -> str:
    """sha256 over the canonical JSON of the complete array. Binds an answer to
    the criteria as they stood; an insert or a reorder changes it."""
    body = json.dumps([str(c) for c in (criteria or [])], ensure_ascii=False,
                      separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def human_criteria(declarations, step_uid: str) -> Dict[str, str]:
    """``criterion id -> question`` for every human criterion of one step."""
    out: Dict[str, str] = {}
    for i, crit in enumerate(criteria_of(declarations, step_uid) or []):
        if is_human(crit):
            out[criterion_id(step_uid, i)] = question(crit)
    return out


def fire_criterion_ids(declarations) -> List[str]:
    """The public-fire decision's id(s) in this run's preserved declarations —
    computed from the terminal leaf's criteria, not assumed to be ``#0``."""
    return list(human_criteria(declarations, PUBLIC_FIRE_STEP))


# ---------------------------------------------------------------------------
# The writer half: resolve targets, build the payload
# ---------------------------------------------------------------------------


def normalize_target(target: str, declarations) -> Tuple[str, int]:
    step, idx = parse_criterion_id(target)
    criteria = criteria_of(declarations, step)
    if criteria is None:
        raise SignoffTargetRefusal(
            f"{target!r} names step {step}, which this run's preserved declarations do "
            f"not contain; a signoff cannot answer a criterion the run never declared")
    if idx is None:
        if len(criteria) != 1:
            raise SignoffTargetRefusal(
                f"{target!r} is a bare step uid but step {step} declares {len(criteria)} "
                f"criteria; name the one you mean as {step}#<index>")
        idx = 0
    if idx >= len(criteria):
        raise SignoffTargetRefusal(
            f"{target!r} names criterion #{idx} but step {step}'s preserved snapshot has "
            f"{len(criteria)} criteria (#0..#{len(criteria) - 1}); a future criterion "
            f"cannot be answered before it exists")
    return step, idx


@dataclass(frozen=True)
class ResolvedTargets:
    criteria: Tuple[str, ...]
    steps: Tuple[str, ...]
    criteria_digests: Dict[str, str]
    scope: str
    question: str

    @property
    def is_fanout(self) -> bool:
        return len(self.criteria) > 1


def resolve_targets(targets: Sequence[str], declarations, *, primary_step: str) -> ResolvedTargets:
    """Every target resolved from the preserved snapshot, or one refusal and no
    partial answer.

    Refuses: an unknown step or index, a machine criterion, a duplicate, a
    primary step that is not among the targets, targets whose questions differ
    (present them as separate decisions), and a public-fire target mixed with
    anything else (public-fire scope is always distinct).
    """
    if not targets:
        raise SignoffTargetRefusal("no target criteria were named")
    ids: List[str] = []
    steps: List[str] = []
    questions: Dict[str, str] = {}
    for target in targets:
        step, idx = normalize_target(target, declarations)
        cid = criterion_id(step, idx)
        if cid in ids:
            raise SignoffTargetRefusal(f"{cid} is named twice")
        crit = criteria_of(declarations, step)[idx]
        if not is_human(crit):
            raise SignoffTargetRefusal(
                f"{cid} is a machine criterion ({crit[:72]!r}); a human signoff cannot "
                f"stand for a machine verdict")
        ids.append(cid)
        steps.append(step)
        questions[cid] = question(crit)
    if primary_step not in steps:
        raise SignoffTargetRefusal(
            f"the primary step {primary_step} is not among the targets "
            f"({', '.join(ids)}); the answer must cover the step it is recorded on")
    distinct = sorted(set(questions.values()))
    if len(distinct) != 1:
        raise SignoffTargetRefusal(
            "the targets ask different questions and are not one decision: "
            + "; ".join(f"{cid}: {q!r}" for cid, q in questions.items())
            + ". Present them as separate decisions.")
    fire = PUBLIC_FIRE_STEP in steps
    if fire and len(set(steps)) > 1:
        raise SignoffTargetRefusal(
            "public-fire scope is always distinct from test/encounter acceptance; "
            f"{criterion_id(PUBLIC_FIRE_STEP, 0)[:8]}… cannot share one answer with "
            f"{', '.join(sorted(set(steps) - {PUBLIC_FIRE_STEP}))}")
    if len(set(steps)) > 1:
        operations = [operation_key(declarations, s) for s in set(steps)]
        if not all(operations) or len(set(operations)) != 1:
            raise SignoffTargetRefusal(
                "the targets do not establish the same declared operation scope; "
                "matching question text alone is not one decision. Present separate decisions.")
    digests = {s: criteria_digest(criteria_of(declarations, s)) for s in set(steps)}
    return ResolvedTargets(tuple(ids), tuple(steps), digests,
                           SCOPE_PUBLIC_FIRE if fire else SCOPE_ACCEPTANCE, distinct[0])


def signoff_payload(resolved: ResolvedTargets, *, verdict: str, signed_by: str,
                    signer_principal_uid: Optional[str], primary_step: str,
                    declaration_digest: Optional[str] = None,
                    candidate_sha256: Optional[str] = None,
                    context: Optional[dict] = None,
                    notes: Optional[str] = None) -> dict:
    """The event's ``data``: the existing shape (verdict, step, signed_by,
    signer_principal_uid) plus the explicit criterion list, the per-step
    criteria digests, the scope, and the run/candidate identity it binds to."""
    data = {
        "verdict": verdict,
        "step": primary_step,
        "signed_by": signed_by,
        "signer_principal_uid": signer_principal_uid,
        SATISFIES_KEY: list(resolved.criteria),
        DIGESTS_KEY: dict(resolved.criteria_digests),
        SCOPE_KEY: resolved.scope,
    }
    if declaration_digest:
        data["declaration_digest"] = str(declaration_digest)
    if candidate_sha256:
        data["candidate_sha256"] = str(candidate_sha256)
    if notes:
        data["notes"] = notes
    if context and context.get("is_release"):
        data.update({key: context[key] for key in RELEASE_BINDING_KEYS})
    return data


# ---------------------------------------------------------------------------
# The reader half: does this event cover that criterion?
# ---------------------------------------------------------------------------


def is_new_format(event: dict) -> bool:
    data = (event or {}).get("data") or {}
    return any(key in data for key in (SATISFIES_KEY, DIGESTS_KEY, SCOPE_KEY) + RELEASE_BINDING_KEYS)


def covers(event: dict, criterion: str, declarations, *,
           candidate_sha256: Optional[str] = None,
           context: Optional[dict] = None) -> Tuple[bool, str]:
    """``(covers, why)`` — the one meaning of "this signoff answers that criterion".

    New format: the id must be listed; the step's preserved criteria must still
    digest to what the answer bound (an insert or reorder after the answer is
    not covered); a release answer must match trusted current run/activation, verified snapshot
    and candidate identity; an explicit candidate must agree too. Malformed or mismatched
    never falls back to the legacy reading. Legacy format: covers exactly the
    human criteria of the one step it names; scope-less covers nothing.
    """
    data = (event or {}).get("data") or {}
    step, _idx = parse_criterion_id(criterion)
    if is_new_format(event):
        release_answer = bool(data.get("candidate_sha256") or data.get("release_run_uid")
                              or data.get("release_activation_uid") or (context or {}).get("is_release"))
        if release_answer:
            if not context or not context.get("is_release") or context.get("error"):
                return False, "no trusted current release context for this answer"
            for key in RELEASE_BINDING_KEYS:
                if not context.get(key) or data.get(key) != context[key]:
                    return False, "release signoff binding disagrees with current " + key
            if event.get("trace_id") != context["release_activation_uid"]:
                return False, "release signoff trace disagrees with current activation"
        listed = data.get(SATISFIES_KEY)
        if (not isinstance(listed, (list, tuple)) or not listed
                or not all(isinstance(x, str) and _ID_RE.match(x) for x in listed)):
            return False, "malformed satisfies_criteria; a new-format answer is never read as a legacy step scope"
        try:
            normalized = [normalize_target(x, declarations) for x in listed]
            if (len(set(listed)) != len(listed)
                    or any(x != criterion_id(s, i) or not is_human(criteria_of(declarations, s)[i])
                           for x, (s, i) in zip(listed, normalized))):
                return False, "malformed or non-human target list"
            steps = {s for s, _ in normalized}
            scope = SCOPE_PUBLIC_FIRE if PUBLIC_FIRE_STEP in steps else SCOPE_ACCEPTANCE
            if (data.get(SCOPE_KEY) != scope or data.get("step") not in steps
                    or (PUBLIC_FIRE_STEP in steps and len(steps) > 1)):
                return False, "answer scope disagrees with its target criteria"
        except SignoffTargetRefusal as exc:
            return False, str(exc)
        digests = data.get(DIGESTS_KEY)
        if not isinstance(digests, dict):
            return False, "new-format answer carries no criteria_digests"
        if criterion not in listed:
            return False, f"the answer does not list {criterion}"
        current = criteria_of(declarations, step)
        if current is None:
            return False, f"step {step} is not in this run's preserved declarations"
        if str(digests.get(step) or "") != criteria_digest(current):
            return False, (f"step {step}'s criteria changed after this answer was written "
                           f"(inserted or reordered); the answer does not carry to them")
        bound = str(data.get("candidate_sha256") or "")
        if candidate_sha256:
            if not bound:
                return False, "the answer names no candidate; an outward decision binds to bytes"
            if bound != candidate_sha256:
                return False, f"the answer is bound to candidate {bound[:12]}, not {candidate_sha256[:12]}"
        return True, "listed"
    legacy_step = str(data.get("step") or event.get("step") or "").strip()
    if not legacy_step:
        return False, "a scope-less legacy signoff covers nothing"
    if legacy_step != step:
        return False, f"legacy signoff is scoped to step {legacy_step}, not {step}"
    return True, "legacy step scope"


def coverage(events: Iterable[dict], declarations, *,
             candidate_sha256: Optional[str] = None,
             context: Optional[dict] = None,
             accept: Optional[Callable[[dict], bool]] = None) -> Dict[str, dict]:
    """``criterion id -> the first signoff that covers it`` over every human
    criterion in the preserved declarations. ``accept`` is the caller's own
    authorization policy (verdict, signer independence); an event it rejects
    covers nothing for that caller."""
    ids = [cid for step in (declarations or {}) for cid in human_criteria(declarations, step)]
    out: Dict[str, dict] = {}
    for ev in events or ():
        if not isinstance(ev, dict):
            continue
        if str(ev.get("event") or ev.get("type") or "") != SIGNOFF_EVENT:
            continue
        if accept is not None and not accept(ev):
            continue
        for cid in ids:
            if cid in out:
                continue
            ok, _why = covers(ev, cid, declarations, candidate_sha256=candidate_sha256, context=context)
            if ok:
                out[cid] = ev
    return out


def covering_event(events: Iterable[dict], criterion: str, declarations, *,
                   candidate_sha256: Optional[str] = None,
                   context: Optional[dict] = None,
                   accept: Optional[Callable[[dict], bool]] = None) -> Optional[dict]:
    """The first accepted signoff covering one criterion, or None."""
    for ev in events or ():
        if not isinstance(ev, dict):
            continue
        if str(ev.get("event") or ev.get("type") or "") != SIGNOFF_EVENT:
            continue
        if accept is not None and not accept(ev):
            continue
        ok, _why = covers(ev, criterion, declarations, candidate_sha256=candidate_sha256, context=context)
        if ok:
            return ev
    return None
