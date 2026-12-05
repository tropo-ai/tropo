"""lib/distiller_ranker.py — the distiller's deterministic relevance ordering
(dev-spec ``1230fa5d``; paired test-spec ``e380cfb0``; cycle brief ``6da0d037``
§9 decision 3, Mike-locked 2026-06-21).

The distiller's three moves are **draw a circle -> walk -> distill**
(``6da0d037`` §5 Face B). The circle (``e12ff178`` / :mod:`lib.task_circle`) and
the viewer-relative walk (``5043b274`` / :mod:`lib.viewer_projection`) are on
main. This module is the THIRD move's deterministic half: given the already-
drawn, already-viewer-safe :class:`~lib.task_circle.Circle`, order its members by
**why they matter** — a transparent, tunable weighted sum of four DETERMINISTIC
structural features — and show the math for every member.

It is the *deterministic* half of ``6da0d037`` §9 decision 3's "tunable weighted
ranker": ``prior-model > state > signal`` with task-tilt on top, weights kept
inspectable so the ranker stays governed, not a black box. The fuzzy relevance
edge (a freeform "ask your vault" query + a relevance model) and distillation to
chunks are Cut 4 (``6da0d037`` §8/§10) and are explicitly NOT built here.

The four features per circle member (``1230fa5d`` §The design):

1. **Layer (type-tier).** A named :data:`LAYER_TIERS` map — a documented
   prior-model, never a magic literal: governance/decision/capsule/arch-spec/
   playbook ("capsules have the truth") > work entries > events/memories.
2. **State (lifecycle).** :data:`STATE_SCORES` from ``status``/``state``:
   ``active``/``locked``/``current``/``shipped``/``published`` up-weighted;
   ``superseded``/``archived``/``rejected``/``cancelled``/``deprecated`` down.
3. **Connectivity.** :meth:`ViewerProjection.authority` — the segment-local,
   DECAY-GATED live-edge inbound count (``5043b274`` invariant 2). REUSED, never
   re-implemented: this module NEVER computes its own inbound count, so a dead /
   cross-segment incumbent cannot win on dead edges (the ``legacy-work-pipeline``
   574-inbound-edge failure, ``6da0d037`` §9 decision 3). Normalised WITHIN the
   circle (divided by the circle's max authority) so it is a comparable [0, 1]
   signal without any cross-segment or viewer-relative computation.
4. **Decay penalty.** A down-weight on the residual gardener decay signal read
   from the index ``decay`` object (circle members already cleared the circle's
   high-confidence decay GATE; this penalises what remains).

``score = Σ wᵢ·featureᵢ`` with weights from the inspectable :data:`DEFAULT_WEIGHTS`
named constant (``decay`` carries a NEGATIVE weight — it is a penalty). **Task-tilt**
(:func:`apply_task_tilt`) is a deterministic function of the TASK's ``type`` that
adjusts the profile: a lifecycle/status task (e.g. ``type: task``) up-weights
``state``; a design task (e.g. ``type: design-brief`` / ``design-spec`` /
``arch-spec``) up-weights ``layer``. The *effective* (post-tilt) weights are
emitted in the output.

:func:`rank_circle` returns a :class:`RankedCircle`: members ordered
score-DESCENDING with a stable UID tiebreak, each a :class:`RankedMember`
carrying its per-feature value breakdown + per-feature contribution + final score,
alongside the effective weights — so ``breakdown · weights == score`` is
reconstructable and a human can see WHY a member ranked where it did and tune the
weights (``6da0d037`` §9 decision 3: inspectable, governed).

Explicit exclusions (``1230fa5d`` §Explicit exclusions): NO model/network calls,
NO learned/dynamic weights (static tunable module constants only), NO freeform-
query parsing, NO distillation to chunks, and NO re-deriving circle membership /
re-crossing the visibility boundary — the given circle is ranked in place. The
typed :class:`~lib.group_registry.Result` and
:class:`~lib.viewer_projection.GraphError` are REUSED, so a refusal (e.g. an
authority read that cannot resolve) propagates typed, never a permissive default.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional
import math

_TOOLS_DIR = Path(__file__).resolve().parent.parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

# The typed Result convention + the walk's typed errors + the connectivity
# authority — all REUSED, never re-invented (dev-spec: compose, do not fork).
from lib import relation_registry  # noqa: E402  (§340 alias normalization)
from lib.group_registry import Result  # noqa: E402
from lib.viewer_projection import (  # noqa: E402
    GraphError,
    GraphErrorCode,
    Viewer,
    ViewerProjection,
)


# --------------------------------------------------------------------------- #
# Feature 1 — LAYER (the prior model). A named, documented tier map, NOT a     #
# magic literal (``6da0d037`` §9 decision 3: "capsules have the truth").       #
#                                                                              #
# Three tiers, highest to lowest:                                              #
#   * GOVERNANCE — capsules / ADRs (decisions) / arch-specs / playbooks and    #
#     their governance kin. The prior model: authored, load-bearing truth.     #
#   * WORK       — the crew's produced work artifacts (tasks, briefs, specs,   #
#     notes, documents, projects, releases, ...).                             #
#   * EVENT      — the graph's own exhaust (events, memories, run instances,   #
#     snapshots). Lowest: high-volume, low-authority (``6da0d037`` §4: the      #
#     system is its own biggest polluter).                                     #
# Values are on an inspectable [0, 1] scale so a reviewer can read the prior   #
# directly and re-tune it as a code change. An unrecognised type falls to      #
# :data:`LAYER_TIER_DEFAULT` (the lowest tier — an unknown type is never       #
# inflated above known work).                                                  #
# --------------------------------------------------------------------------- #
LAYER_TIER_GOVERNANCE = 1.0
LAYER_TIER_WORK = 0.55
LAYER_TIER_EVENT = 0.15
LAYER_TIER_DEFAULT = LAYER_TIER_EVENT

LAYER_TIERS: Mapping[str, float] = {
    # --- Governance / prior-model tier ("capsules have the truth") ---------- #
    "capsule": LAYER_TIER_GOVERNANCE,
    "capsule-definition": LAYER_TIER_GOVERNANCE,
    "decision": LAYER_TIER_GOVERNANCE,          # ADRs
    "arch-spec": LAYER_TIER_GOVERNANCE,
    "playbook": LAYER_TIER_GOVERNANCE,
    "playbook-run": LAYER_TIER_GOVERNANCE,
    "project-plan": LAYER_TIER_GOVERNANCE,
    "release-plan": LAYER_TIER_GOVERNANCE,
    "subsystem-hub": LAYER_TIER_GOVERNANCE,
    "how-to": LAYER_TIER_GOVERNANCE,
    "tool": LAYER_TIER_GOVERNANCE,
    "action": LAYER_TIER_GOVERNANCE,
    "board-definition": LAYER_TIER_GOVERNANCE,
    "entity": LAYER_TIER_GOVERNANCE,
    "team": LAYER_TIER_GOVERNANCE,
    "vault": LAYER_TIER_GOVERNANCE,
    "vault-entity": LAYER_TIER_GOVERNANCE,
    # --- Work-entry tier (the crew's produced work) ------------------------- #
    "task": LAYER_TIER_WORK,
    "design-brief": LAYER_TIER_WORK,
    "design-spec": LAYER_TIER_WORK,
    "dev-spec": LAYER_TIER_WORK,
    "test-spec": LAYER_TIER_WORK,
    "doc-spec": LAYER_TIER_WORK,
    "build": LAYER_TIER_WORK,
    "release": LAYER_TIER_WORK,
    "note": LAYER_TIER_WORK,
    "document": LAYER_TIER_WORK,
    "kb-article": LAYER_TIER_WORK,
    "project": LAYER_TIER_WORK,
    "collection": LAYER_TIER_WORK,
    "collection-ref": LAYER_TIER_WORK,
    "pipeline": LAYER_TIER_WORK,
    "ship-artifact": LAYER_TIER_WORK,
    "external-artifact": LAYER_TIER_WORK,
    "agent": LAYER_TIER_WORK,
    # --- Event / memory tier (the graph's exhaust — lowest) ----------------- #
    "memory": LAYER_TIER_EVENT,
    "memory-entry": LAYER_TIER_EVENT,
    "event": LAYER_TIER_EVENT,
    "chat-session": LAYER_TIER_EVENT,
    "session-agent": LAYER_TIER_EVENT,
    "loop": LAYER_TIER_EVENT,
    "test-run": LAYER_TIER_EVENT,
    "pipeline-run": LAYER_TIER_EVENT,
    "board-snapshot": LAYER_TIER_EVENT,
    "reconcile-report": LAYER_TIER_EVENT,
    "working-copy": LAYER_TIER_EVENT,
    "capsule-history": LAYER_TIER_EVENT,
    "activation": LAYER_TIER_EVENT,
}


# --------------------------------------------------------------------------- #
# Feature 2 — STATE (lifecycle). A named, documented map from the lifecycle    #
# ``status`` / ``state`` fields to an inspectable [0, 1] health score.         #
# Up-weighted: live / authoritative / shipped. Down-weighted: superseded /     #
# archived / rejected / cancelled / deprecated (``1230fa5d`` AC2). An unknown  #
# value falls to :data:`STATE_SCORE_DEFAULT` (a neutral mid). A record's       #
# status and state are BOTH consulted and the MORE CONSERVATIVE (minimum) is   #
# taken, because ``6da0d037`` §4 measured that ~24% of entries carry a         #
# lifecycle CONTRADICTION (state vs status disagree, "the status field lies")  #
# — so a node claiming ``active`` while its state says ``archived`` is scored   #
# on the down-weighted archived value, not the flattering one.                 #
# --------------------------------------------------------------------------- #
STATE_SCORE_DEFAULT = 0.5

STATE_SCORES: Mapping[str, float] = {
    # --- up-weighted: live / authoritative / shipped ------------------------ #
    "active": 1.0,
    "locked": 1.0,
    "current": 1.0,
    "evergreen": 1.0,
    "standing": 1.0,
    "shipped": 1.0,
    "published": 1.0,
    "final": 0.95,
    "accepted": 0.85,
    "done": 0.8,
    "complete": 0.8,
    "verify": 0.75,
    "closed": 0.7,
    # --- neutral / in-flight ------------------------------------------------ #
    "build": 0.65,
    "design": 0.6,
    "specify": 0.6,
    "open": 0.6,
    "requested": 0.55,
    "draft": 0.5,
    "new": 0.5,
    "pre-ship": 0.5,
    "sent": 0.5,
    # --- down-weighted: blocked / terminal / rotten ------------------------- #
    "blocked": 0.3,
    "dormant": 0.2,
    "retired": 0.15,
    "superseded": 0.1,
    "archived": 0.1,
    "rejected": 0.1,
    "cancelled": 0.1,
    "deprecated": 0.1,
    "failed": 0.1,
    "stale": 0.1,
}


# --------------------------------------------------------------------------- #
# Relation specificity — how DELIBERATE the link that admitted this member is.  #
#                                                                               #
# A link a human authored says more about a piece of work than one the system   #
# attached to everything. Without this feature an automatic ``governed_by`` edge #
# and a hand-written ``refs`` edge weigh identically, and ``connectivity`` then  #
# rewards hub degree — so the most-connected node wins every circle it appears   #
# in. Measured by Metis G99 (``a0c648f3``): "Tropo Governance", ``governed_by``  #
# on 1,747 entries, ranked #1 in five of six real tasks while the two documents  #
# the work explicitly cited ranked last.                                        #
#                                                                               #
# Tiers are Argus A144's ruling (2026-08-03). The values are a STRONG BOOST and  #
# deliberately NOT an absolute override: at the default weight a deliberate      #
# reference to retired or rotten work still loses to a live structural neighbour,#
# because ``state`` and ``decay`` keep their full say. A tier table that could   #
# not be overturned by lifecycle would trade one inversion for its mirror image. #
# --------------------------------------------------------------------------- #
RELATION_DELIBERATE = 1.0   # a human authored this link
RELATION_STRUCTURAL = 0.5   # the graph's shape put it here
RELATION_BOILERPLATE = 0.15  # attached automatically, to nearly everything
RELATION_SCORE_DEFAULT = RELATION_STRUCTURAL

RELATION_SCORES = {
    # --- deliberate: someone chose to point at this ------------------------- #
    "ref-of-task": RELATION_DELIBERATE,
    "ref-to-task": RELATION_DELIBERATE,
    "refs": RELATION_DELIBERATE,
    # A query seed is the most deliberate signal available — a human typed it.
    # NOT named in the ruling; tiered here by the ruling's own principle and
    # flagged to Argus rather than left to fall through to the default.
    "query-seed": RELATION_DELIBERATE,
    # --- structural: real graph shape, but nobody chose it for THIS work ----- #
    "member_of-parent": RELATION_STRUCTURAL,
    "member_of-child": RELATION_STRUCTURAL,
    "neighbor-of-task": RELATION_STRUCTURAL,
    "walk-hop-from": RELATION_STRUCTURAL,
    # --- boilerplate: attached by the system, near-universal ----------------- #
    "governed_by-of-task": RELATION_BOILERPLATE,
    "member_of-ancestor": RELATION_BOILERPLATE,
    "type-sibling": RELATION_BOILERPLATE,
}


def relation_score(relation: Optional[str]) -> float:
    """Map a circle-inclusion relation to its specificity tier.

    An unknown relation scores :data:`RELATION_SCORE_DEFAULT` (structural) — the
    middle tier, never the top one. A new relation kind must not be able to
    promote itself to "deliberate" by being unrecognised.
    """

    if not relation:
        return RELATION_SCORE_DEFAULT
    key = str(relation).strip()
    # §340 of the graph contract f015053eb8c7: "Normalize known aliases BEFORE
    # ranking; equivalent inputs must produce the same source set, inclusion
    # classification and relation feature."
    #
    # This was a bare dict lookup, so a relation written in its REGISTERED ALIAS
    # form scored differently from the identical relation written canonically:
    # refs = 1.000 (deliberate) but references = 0.500 (structural default) —
    # half the relevance, purely by spelling. work_graph.source_relations has
    # always normalized; this reader never did. One fact, two readers, one
    # updated.
    #
    # Measured across the whole registry before curing: 7 alias pairs, 1 live
    # defect, 6 agreeing only because NEITHER spelling was tiered, and ZERO
    # genuinely normalized. So adding "references" to the table would have
    # turned the symptom green and left six latent.
    #
    # The insight -- that the agreeing pairs agree by COINCIDENCE rather than by
    # normalization -- is talos-t85's; argus-a185 then walked the whole registry
    # to measure how far it reached, and wrote the control that proves the cure:
    # give a previously-untiered canonical form a real tier and require its alias
    # to follow. A lookup table cannot pass that; this does. (2026-09-19.)
    #
    # canonical_predicate passes non-aliases through unchanged, which is what
    # keeps this safe for the ranker's OWN circle labels — ref-of-task,
    # member_of-parent, query-seed and the rest are not graph predicates and must
    # not be rewritten. Verified for every key in RELATION_SCORES.
    try:
        key = relation_registry.canonical_predicate(key)
    except Exception:
        # A shape the registry refuses is still rankable; it simply has no
        # canonical form, so it keeps its own spelling and falls to the default.
        pass
    return RELATION_SCORES.get(key, RELATION_SCORE_DEFAULT)


# --------------------------------------------------------------------------- #
# The default weight profile — an inspectable, tunable named constant          #
# (``6da0d037`` §9 decision 3: "weights stay inspectable, keeping the ranker    #
# governed, not a black box"). Priority ``prior-model > state > signal``:       #
# layer > state > connectivity. ``decay`` is a PENALTY, hence a NEGATIVE        #
# weight. Weights are coefficients, not a probability simplex — they need not   #
# sum to 1, which keeps task-tilt a simple, readable additive delta.           #
# --------------------------------------------------------------------------- #
FEATURE_NAMES = ("layer", "state", "connectivity", "decay", "relation")


@dataclass(frozen=True)
class Weights:
    """An inspectable, tunable weight profile over the five features.

    ``decay`` is a penalty and is conventionally negative. Frozen so a profile
    is a stable, hashable value; :meth:`as_dict` / :meth:`canonical` give a
    byte-stable inspection surface (mirrors the circle's own ``canonical``).

    ``relation`` has NO default on purpose. A profile that silently omitted it
    would score every relation at zero and quietly restore the inversion this
    feature exists to fix — a caller that has not thought about relation should
    fail loudly, not rank plausibly.
    """

    layer: float
    state: float
    connectivity: float
    decay: float
    relation: float

    def as_dict(self) -> dict:
        return {
            "layer": self.layer,
            "state": self.state,
            "connectivity": self.connectivity,
            "decay": self.decay,
            "relation": self.relation,
        }

    def canonical(self) -> str:
        import json

        return json.dumps(
            {name: round(getattr(self, name), 6) for name in self.as_dict()},
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        )


# ``relation`` at 0.35 is sized from the live re-baseline, not guessed: on the
# incremental-validation brief the two deliberate references sat at 0.517/0.514
# against structural containers at 0.650/0.649. A deliberate member gains
# ``0.35 · 1.0`` where a structural one gains ``0.35 · 0.5``, a net 0.175 swing —
# enough to clear a 0.136 deficit with margin, and NOT enough to outrank a live
# node whose lifecycle is healthy when the reference itself is retired or rotten.
# That second property is the "strong boost, not absolute override" half of the
# ruling, and it is pinned by test rather than left as an intention.
DEFAULT_WEIGHTS = Weights(
    layer=0.45, state=0.30, connectivity=0.20, decay=-0.15, relation=0.35
)


# General v2 profile, frozen after preserving the initial candidate failure.
# Legacy calls use DEFAULT_WEIGHTS and the five original features.
CURRENT_PROFILE_ID = "orient-current-ranking/4"
CURRENT_FEATURE_NAMES = FEATURE_NAMES + ("recency", "retrieval_match")
RECENCY_CAP = 0.05
RECENCY_WINDOW_DAYS = 30.0
RETRIEVAL_MATCH_CAP = 0.75
POSITIVE_STRUCTURAL_BUDGET = 0.20
LEXICAL_COVERAGE_SHARE = 0.85
TITLE_TAG_COVERAGE_SHARE = 0.15



def current_profile_definition():
    """Named-query v4; caps and ordinary lexical arithmetic remain v2."""
    return {"id": CURRENT_PROFILE_ID, "base_weights": DEFAULT_WEIGHTS.as_dict(),
        "feature_order": list(CURRENT_FEATURE_NAMES),
        "structural_prior": {"maximum_positive_sum": POSITIVE_STRUCTURAL_BUDGET,
            "scale": "budget / sum(positive post-tilt structural weights)",
            "decay": "same proportional scale retains negative penalty semantics"},
        "recency": {"weight": RECENCY_CAP, "window_days": RECENCY_WINDOW_DAYS,
            "formula": "max(0, 1 - age_days / window_days)", "source": "declared modified",
            "missing_invalid_future": "unknown with zero contribution"},
        "retrieval_match": {"weight": RETRIEVAL_MATCH_CAP,
            "coverage_share": LEXICAL_COVERAGE_SHARE, "title_tag_share": TITLE_TAG_COVERAGE_SHARE,
            "idf": "1 + log((1 + visible_document_count) / (1 + visible_document_frequency))",
            "coverage": "sum visible-IDF of matched distinct query terms / sum visible-IDF of query terms",
            "value": "min(1, coverage_share * any_field_coverage + title_tag_share * title_tag_coverage)",
            "fields": ["title", "tags", "description", "body"],
            "intent_terms": "original question plus caller terms; task title/tags only when there is no question",
            "explicit_override": "caller include/task, or declared reference only in an explicit task context",
            "inferred_anchor_reference": "structural evidence only, never full lexical override",
            "named_query": {"value": 1.0, "title": "ordered full or subtitle-delimited core phrase; >=2 content tokens and >=12 characters",
                "tag": "whole symbolic tag or leading hyphen-delimited topic component; letters and digits; whole query boundary",
                "scope": "original question and visible metadata only; distinct from explicit selection"},
            "inferred_query_seed_relation_score": RELATION_STRUCTURAL},
        "task_tilt": "existing tilt before proportional structural scale", "tie_break": "score descending, UID ascending",
        "no_age_suppression": True, "legacy_without_context": "unchanged five-feature profile and serialization",
        "body_evidence": "verified source/cache before K; projection stub is never imported body evidence"}


@dataclass(frozen=True)
class RankingContext:
    """Caller-bound visible metadata, not a second ranking pass.

    modified/reference_timestamp carry parsed declaration evidence from the
    current-context adapter; reference_time retains the explicit input spelling.
    The ranker never discovers a timestamp or reads a clock.
    """
    viewer: object
    reference_time: object
    modified: Mapping[str, object]
    matches: Mapping[str, Mapping[str, bool]]
    index_as_of: str
    reference_timestamp: Optional[Mapping] = None
    query_terms: tuple = ()
    document_frequencies: Optional[Mapping] = None
    visible_document_count: int = 0
    explicit_task_context: bool = False


@dataclass(frozen=True)
class CurrentWeights(Weights):
    recency: float = RECENCY_CAP
    retrieval_match: float = RETRIEVAL_MATCH_CAP

    def as_dict(self):
        return {**super().as_dict(), "recency": self.recency, "retrieval_match": self.retrieval_match}


def recency_feature(modified, reference):
    """Pure bounded arithmetic on explicitly parsed declarations, never clocks.

    The current-context adapter parses ISO values and retains their provenance.
    Legacy graph determinism has no calendar dependency through this function.
    """
    modified = modified if isinstance(modified, Mapping) else {}
    reference = reference if isinstance(reference, Mapping) else {}
    detail = {"status": "unknown", "source_field": "modified",
              "declared_value": modified.get("declared_value"),
              "declared_type": modified.get("declared_type"),
              "reference_time": reference.get("declared_value"), "age_days": None,
              "provenance": "caller-bound viewer-visible declared metadata"}
    def valid(value):
        return type(value) in (float, int) and math.isfinite(value)
    if not valid(reference.get("epoch_seconds")):
        return 0.0, {**detail, "reason": "reference-time-unavailable"}
    if not valid(modified.get("epoch_seconds")):
        return 0.0, {**detail, "reason": "modified-time-unavailable"}
    age_days = (reference["epoch_seconds"] - modified["epoch_seconds"]) / 86400.0
    if age_days < 0:
        return 0.0, {**detail, "reason": "future-modified-time"}
    return max(0.0, 1.0 - age_days / RECENCY_WINDOW_DAYS), {
        **detail, "status": "valid", "reason": None, "age_days": age_days,
        "resolved_timestamp": modified.get("normalized_utc")}


def lexical_term_weights(context):
    """Visible-scope IDF only; hidden records cannot affect any denominator."""
    count = context.visible_document_count
    frequencies = context.document_frequencies or {}
    if type(count) is not int or count < 0:
        raise ValueError("invalid visible lexical corpus size")
    result = {}
    for term in context.query_terms:
        frequency = frequencies.get(term, 0)
        if type(frequency) is not int or not 0 <= frequency <= count:
            raise ValueError("invalid visible lexical document frequency")
        result[term] = 1.0 + math.log((1.0 + count) / (1.0 + frequency))
    return result


def retrieval_match_feature(relation, supplied, term_weights=None, explicit_task_context=False):
    """Graded original-intent evidence; inferred-anchor edges remain structural."""
    supplied = supplied if isinstance(supplied, Mapping) else {}
    fields = supplied.get("term_matches") or {}
    weights = term_weights or {}
    known = set(weights)
    matched = {name: set(fields.get(name) or ()) & known for name in ("title", "tags", "description", "body")}
    any_field = set().union(*matched.values())
    title_tags = matched["title"] | matched["tags"]
    denominator = sum(weights.values())
    coverage = sum(weights[term] for term in sorted(any_field)) / denominator if denominator else 0.0
    title_coverage = sum(weights[term] for term in sorted(title_tags)) / denominator if denominator else 0.0
    declared = relation in {"ref-of-task", "ref-to-task", "refs"}
    explicit = supplied.get("explicit") is True
    override = explicit or (explicit_task_context and declared)
    named = supplied.get("named_query") or {}
    named_title = bool(named.get("titles"))
    named_tag = bool(named.get("tags"))
    value = 1.0 if override or named_title or named_tag else min(1.0, LEXICAL_COVERAGE_SHARE * coverage + TITLE_TAG_COVERAGE_SHARE * title_coverage)
    return value, {"kind":"explicit" if override else "named-title" if named_title else "named-topic" if named_tag and any(item.get("basis") == "leading-topic" for item in named.get("tag_matches", ())) else "named-tag" if named_tag else "lexical" if any_field else "none",
        "named_query": named,
        "declared_reference":declared, "explicit_selection":explicit,
        "explicit_task_context":explicit_task_context,
        "override_basis":"explicit-selection" if explicit else "declared-reference-in-explicit-task" if override else None,
        "metadata_match":bool(matched["title"] | matched["tags"] | matched["description"]),
        "body_match":bool(matched["body"]), "inclusion_relation":relation,
        "term_matches":{name:sorted(terms) for name,terms in matched.items()},
        "any_field_coverage":coverage, "title_tag_coverage":title_coverage}


# --------------------------------------------------------------------------- #
# Task-tilt — a DETERMINISTIC function of the TASK's type (``1230fa5d`` AC3 /   #
# ``6da0d037`` §9 decision 3). Not a fixed order and not a hidden bias: the     #
# tilt is a documented additive delta on ONE feature weight, and the resulting  #
# effective profile is emitted in the output so the reordering is auditable.    #
#   * A lifecycle / status task (its progress is about STATE) up-weights the    #
#     ``state`` feature.                                                        #
#   * A design task (its progress is about the prior model / LAYER) up-weights  #
#     the ``layer`` feature.                                                    #
#   * Any other task type leaves :data:`DEFAULT_WEIGHTS` unchanged.             #
# --------------------------------------------------------------------------- #
TILT_DELTA = 0.15

STATE_TILT_TASK_TYPES = frozenset({"task", "build", "release", "action"})
LAYER_TILT_TASK_TYPES = frozenset(
    {"design-brief", "design-spec", "arch-spec", "dev-spec", "doc-spec"}
)

TILT_STATE = "state"
TILT_LAYER = "layer"
TILT_NONE = "none"

# B5 (f015b9d7b01d, Implementation Contract 2): the PROJECT member tier. A project is opened to find its own material, so for
# a project target every visible member (relation ``member_of-child``, `task_circle.REL_MEMBER_CHILD`) ranks above every
# candidate that is not one. A weight delta cannot promise that (a non-member with a deliberate reference scores as high on the
# relation feature), so this is a TIER in the ranker's own order, not a weight: scores, breakdowns and effective weights are
# exactly what they would have been, ``breakdown . weights == score`` still holds, and inside each tier the order is the
# existing score-descending, uid-ascending one. Any other target type is untouched. No post-sort lives outside the ranker
# (4883fa94 AC1).
#
# The tier is audited twice: in :meth:`ProjectRankedCircle.canonical` under ``member_tier``, and, since Argus's B5 verdict
# (finding 2), by the circle's ``tilt`` label, which names the tier for a project target (it said ``none``, which reads as "nothing
# was applied"). The label moves no weight: the target's effective weights are still the defaults.
PROJECT_TIER_TASK_TYPES = frozenset({"project"})
PROJECT_MEMBER_RELATION = "member_of-child"      # == task_circle.REL_MEMBER_CHILD, pinned equal by a test
PROJECT_MEMBER_TIER = "project-members-first"    # the name the audit surface gives the rule
TILT_PROJECT_MEMBERS = PROJECT_MEMBER_TIER       # the project target's ``tilt`` label: the tier is what was applied


def _norm(value: Optional[str]) -> str:
    """Lower/trim a raw enum-ish field; ``None``/non-str -> ``""``."""

    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def is_project_target(task_type: Optional[str]) -> bool:
    """The one answer to "is this a project target", by the same normalization as every other task type. The ``tilt`` label
    and the member tier both ask it (Argus A222's gate of fb3ac71f9, should-fix): a spelling the label and the tier read
    differently would print the tier's name on a ranking that never applied it, or the reverse."""

    return _norm(task_type) in PROJECT_TIER_TASK_TYPES


def task_tilt_kind(task_type: Optional[str]) -> str:
    """The tilt label for a task ``type`` — one of :data:`TILT_STATE`,
    :data:`TILT_LAYER`, :data:`TILT_PROJECT_MEMBERS` (a project target: its members rank first, by a tier, with no weight
    change) or :data:`TILT_NONE`. Pure, deterministic, no model."""

    normalized = _norm(task_type)
    if normalized in STATE_TILT_TASK_TYPES:
        return TILT_STATE
    if normalized in LAYER_TILT_TASK_TYPES:
        return TILT_LAYER
    if is_project_target(task_type):
        return TILT_PROJECT_MEMBERS
    return TILT_NONE


def apply_task_tilt(weights: Weights, task_type: Optional[str]) -> tuple:
    """Return ``(effective_weights, tilt_kind)``: ``weights`` with the tilt's
    additive :data:`TILT_DELTA` applied to the up-weighted feature. The delta is
    added (never a multiply, never learned) so the effect is a readable, bounded
    shift a reviewer can reproduce by hand."""

    kind = task_tilt_kind(task_type)
    if kind == TILT_STATE:
        return (
            Weights(
                layer=weights.layer,
                state=weights.state + TILT_DELTA,
                connectivity=weights.connectivity,
                decay=weights.decay,
                relation=weights.relation,
            ),
            kind,
        )
    if kind == TILT_LAYER:
        return (
            Weights(
                layer=weights.layer + TILT_DELTA,
                state=weights.state,
                connectivity=weights.connectivity,
                decay=weights.decay,
                relation=weights.relation,
            ),
            kind,
        )
    return (weights, kind)


# --------------------------------------------------------------------------- #
# The rank index — read-only per-member type/status/state/decay metadata.      #
#                                                                              #
# Distinct from ``task_circle``'s StructuralIndex (which surfaces the typed    #
# relations + decay used for SEED derivation): the ranker reads the LIFECYCLE  #
# fields (``status``/``state``) the layer / state / decay features need. Same  #
# single composed union index (``vault/00-index.sqlite``) underneath; injected #
# keyword-only exactly like ``draw_circle`` so the ranker composes on the      #
# landed substrate and is testable against a sandbox fixture. Read-only.       #
# --------------------------------------------------------------------------- #
class RankIndex:
    """Read-only source of the lifecycle/type/decay fields the ranker reads."""

    def record(self, uid: str) -> Optional[dict]:  # pragma: no cover - interface
        """``{"type": str, "status": str|None, "state": str|None,
        "decay": {...}|None}`` for ``uid``, or ``None`` if not indexed."""

        raise NotImplementedError


class InMemoryRankIndex(RankIndex):
    """In-memory rank index (sandbox fixture parity with
    :class:`lib.viewer_projection.InMemoryGraphSource`)."""

    def __init__(self, records: Mapping[str, dict]) -> None:
        self._records = {uid: dict(rec) for uid, rec in records.items()}

    def record(self, uid: str) -> Optional[dict]:
        rec = self._records.get(uid)
        if rec is None:
            return None
        return {
            "type": rec.get("type") or "",
            "status": rec.get("status"),
            "state": rec.get("state"),
            "decay": rec.get("decay"),
        }


class SqliteRankIndex(RankIndex):
    """Production rank index over the composed union index
    (``vault/00-index.sqlite``). Read-only; never a writer.

    ``type`` / ``status`` / ``state`` come from the ``entries`` table columns;
    the gardener ``decay`` object comes from ``fm_json``. Same single composed
    source the walk projects over and the circle's structural index reads.
    """

    def __init__(self, index_path: "os.PathLike | str") -> None:  # noqa: F821
        self._index_path = Path(index_path)
        self._conn = None

    def _connection(self):
        import sqlite3

        if self._conn is None:
            if not self._index_path.exists():
                raise GraphError(
                    GraphErrorCode.GRAPH_UNAVAILABLE,
                    f"composed union index not found at {self._index_path}",
                )
            self._conn = sqlite3.connect(f"file:{self._index_path}?mode=ro", uri=True)
        return self._conn

    def record(self, uid: str) -> Optional[dict]:
        import json

        cur = self._connection().cursor()
        row = cur.execute(
            "SELECT type, status, state, fm_json FROM entries WHERE uid=?", (uid,)
        ).fetchone()
        if row is None:
            return None
        decay = None
        if row[3]:
            try:
                decay = json.loads(row[3]).get("decay")
            except (ValueError, TypeError):
                decay = None
        return {
            "type": (row[0] or ""),
            "status": row[1],
            "state": row[2],
            "decay": decay,
        }


# --------------------------------------------------------------------------- #
# The four deterministic feature functions (each pure; no wall-clock, no I/O    #
# beyond the injected read-only index / segment-local authority).              #
# --------------------------------------------------------------------------- #
def layer_score(node_type: Optional[str]) -> float:
    """Feature 1 — the prior-model tier score for a ``type`` via
    :data:`LAYER_TIERS`; unknown types fall to :data:`LAYER_TIER_DEFAULT`."""

    return LAYER_TIERS.get(_norm(node_type), LAYER_TIER_DEFAULT)


def state_score(status: Optional[str], state: Optional[str]) -> float:
    """Feature 2 — the lifecycle health score. Both ``status`` and ``state`` are
    scored via :data:`STATE_SCORES`; the MINIMUM present score wins (conservative
    on a lifecycle contradiction, ``6da0d037`` §4). If neither is a recognised
    value, :data:`STATE_SCORE_DEFAULT`."""

    scores = []
    for raw in (status, state):
        normalized = _norm(raw)
        if normalized in STATE_SCORES:
            scores.append(STATE_SCORES[normalized])
    if not scores:
        return STATE_SCORE_DEFAULT
    return min(scores)


def decay_penalty(decay: Optional[dict]) -> float:
    """Feature 4 — the residual decay magnitude in [0, 1]. A stale node's
    penalty is its gardener confidence; a non-stale / absent / malformed decay
    object contributes no penalty. This value is combined with the NEGATIVE
    ``decay`` weight, so a higher residual decay lowers the score."""

    if not isinstance(decay, dict) or not decay.get("stale"):
        return 0.0
    try:
        confidence = float(decay.get("confidence", 0.0))
    except (TypeError, ValueError):
        return 0.0
    if confidence < 0.0:
        return 0.0
    if confidence > 1.0:
        return 1.0
    return confidence


# --------------------------------------------------------------------------- #
# The ranked output — inspectable, byte-stable, reconstructable.               #
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FeatureBreakdown:
    """The four raw feature VALUES for one member (before weighting). Dotting
    this with the circle's effective :class:`Weights` reconstructs the member's
    score (``1230fa5d`` AC5), so it is the audit surface for "why this score"."""

    layer: float
    state: float
    connectivity: float
    decay: float
    relation: float

    def as_dict(self) -> dict:
        return {
            "layer": self.layer,
            "state": self.state,
            "connectivity": self.connectivity,
            "decay": self.decay,
            "relation": self.relation,
        }


@dataclass(frozen=True)
class CurrentFeatureBreakdown(FeatureBreakdown):
    recency: float
    retrieval_match: float

    def as_dict(self):
        return {**super().as_dict(), "recency": self.recency, "retrieval_match": self.retrieval_match}


@dataclass(frozen=True)
class RankedMember:
    """One ranked circle member: its UID, final ``score``, the raw feature
    ``breakdown``, and the per-feature ``contributions`` (``weight · feature``).
    ``sum(contributions.values()) == score`` and
    ``breakdown · effective_weights == score`` both hold (AC5)."""

    uid: str
    score: float
    breakdown: FeatureBreakdown
    contributions: dict

    def _sort_key(self) -> tuple:
        # Score-DESCENDING (negated) with a stable ascending-UID tiebreak, so a
        # tie is broken deterministically and reproducibly (AC4).
        return (-self.score, self.uid)


@dataclass(frozen=True)
class CurrentRankedMember(RankedMember):
    feature_evidence: dict


@dataclass(frozen=True)
class RankedCircle:
    """The ranking result: the members score-descending (stable UID tiebreak),
    the EFFECTIVE (post-tilt) :class:`Weights` used, and the applied ``tilt``
    kind. ``task_uid`` is the task the circle was ranked for. :meth:`canonical`
    is a byte-stable audit surface (mirrors
    :meth:`lib.task_circle.Circle.canonical`)."""

    task_uid: str
    weights: Weights
    tilt: str
    members: tuple

    def uids(self) -> tuple:
        """The member UIDs in ranked (score-descending) order."""

        return tuple(m.uid for m in self.members)

    def member(self, uid: str) -> Optional[RankedMember]:
        for ranked in self.members:
            if ranked.uid == uid:
                return ranked
        return None

    def score(self, uid: str) -> Optional[float]:
        ranked = self.member(uid)
        return ranked.score if ranked is not None else None

    def canonical(self) -> str:
        import json

        return json.dumps(
            {
                "task": self.task_uid,
                "tilt": self.tilt,
                "weights": {
                    name: round(getattr(self.weights, name), 6)
                    for name in FEATURE_NAMES
                },
                "members": [
                    {
                        "uid": m.uid,
                        "score": round(m.score, 6),
                        "breakdown": {
                            name: round(getattr(m.breakdown, name), 6)
                            for name in FEATURE_NAMES
                        },
                        "contributions": {
                            name: round(m.contributions[name], 6)
                            for name in FEATURE_NAMES
                        },
                    }
                    for m in self.members
                ],
            },
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        )


@dataclass(frozen=True)
class CurrentRankedCircle(RankedCircle):
    reference_time: object
    index_as_of: str

    def canonical(self):
        import json
        payload = json.loads(super().canonical())
        payload["weights"] = self.weights.as_dict()
        payload["ranking_context"] = {"profile": current_profile_definition(),
            "reference_time": self.reference_time, "index_as_of": self.index_as_of}
        for output, member in zip(payload["members"], self.members):
            output.update(score=member.score, breakdown=member.breakdown.as_dict(),
                          contributions=dict(member.contributions), feature_evidence=member.feature_evidence)
        return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)


def _with_member_tier(canonical_json: str, member_first: tuple) -> str:
    """The audit surface of a PROJECT target's ranking: the base surface plus the member tier it applied (the rule's name,
    the relation that qualifies, and the members in the order they were placed first). Pure; adds one key."""
    import json

    payload = json.loads(canonical_json)
    payload["member_tier"] = {
        "rule": PROJECT_MEMBER_TIER, "relation": PROJECT_MEMBER_RELATION, "members": list(member_first),
    }
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)


@dataclass(frozen=True)
class ProjectRankedCircle(RankedCircle):
    """A project target's ranking (B5, see ``PROJECT_MEMBER_TIER``): identical to :class:`RankedCircle` in weights, scores and
    breakdowns, with the members-first order applied and ``member_first`` carrying the tier for the audit surface."""

    member_first: tuple

    def canonical(self) -> str:
        return _with_member_tier(super().canonical(), self.member_first)


@dataclass(frozen=True)
class ProjectCurrentRankedCircle(CurrentRankedCircle):
    member_first: tuple

    def canonical(self) -> str:
        return _with_member_tier(super().canonical(), self.member_first)


# --------------------------------------------------------------------------- #
# rank_circle — the deterministic weighted ordering.                           #
# --------------------------------------------------------------------------- #
def rank_circle(
    circle,
    task_uid: str,
    viewer: Viewer,
    weights: Weights = DEFAULT_WEIGHTS,
    *,
    projection: ViewerProjection,
    index: RankIndex,
    ranking_context: Optional[RankingContext] = None,
) -> Result:
    """``Result[RankedCircle, GraphError]`` — order the circle's members by the
    weighted structural relevance sum.

    ``circle`` is an already-drawn, already-viewer-safe
    :class:`~lib.task_circle.Circle` (only its ``members``' UIDs are read — this
    function NEVER re-derives membership and NEVER re-crosses the visibility
    boundary; the circle is ranked in place). ``task_uid`` selects the task-tilt.
    ``viewer`` is accepted for interface parity with the circle/walk substrate,
    but connectivity uses the segment-local, viewer-INDEPENDENT
    :meth:`~lib.viewer_projection.ViewerProjection.authority`, so no
    viewer-relative re-computation of visibility happens here (the circle already
    encodes it). ``weights`` is the tunable profile (default
    :data:`DEFAULT_WEIGHTS`). ``projection`` and ``index`` are injected
    keyword-only exactly like :func:`lib.task_circle.draw_circle`.

    Deterministic: the score is a pure weighted sum of the four features; ties
    break on ascending UID; the same ``(circle, task, viewer, weights)`` yields a
    byte-identical :class:`RankedCircle` every run (no wall-clock, no model).

    Fails closed with the walk's typed :class:`~lib.viewer_projection.GraphError`
    if a member's segment-local authority cannot be resolved — never a permissive
    default rank.
    """

    members = tuple(getattr(circle, "members", ()) or ())
    if ranking_context is not None and (type(ranking_context) is not RankingContext or ranking_context.viewer != viewer):
        return Result.failure(GraphError(GraphErrorCode.GRAPH_UNAVAILABLE,
            "ranking context is not bound to this viewer"))

    # Task-tilt: a deterministic function of the TASK's type. A missing task
    # record simply yields no tilt (the default profile) — ranking a circle does
    # not require the task itself to still be indexed.
    task_record = index.record(task_uid)
    task_type = (task_record or {}).get("type") if task_record else None
    effective, tilt = apply_task_tilt(weights, task_type)
    if ranking_context is not None:
        positive = sum(max(0.0, value) for value in effective.as_dict().values())
        scale = POSITIVE_STRUCTURAL_BUDGET / positive if positive else 1.0
        effective = CurrentWeights(**{name:value * scale for name,value in effective.as_dict().items()})
        term_weights = lexical_term_weights(ranking_context)

    # Pass 1 — segment-local authority per member (REUSED, decay-gated, viewer-
    # independent). Fail closed on any unresolved authority. The circle's max is
    # the normalisation denominator so connectivity is a comparable [0, 1] signal
    # computed WITHIN the circle (no cross-segment / raw-count computation here).
    authorities: dict = {}
    max_authority = 0
    for member in members:
        result = projection.authority(member.uid)
        if not result.ok:
            return Result.failure(result.error)  # typed refusal propagates
        authorities[member.uid] = result.value
        if result.value > max_authority:
            max_authority = result.value

    # Pass 2 — features -> contributions -> score, per member.
    ranked: list = []
    for member in members:
        record = index.record(member.uid) or {}
        raw_authority = authorities[member.uid]
        connectivity = (raw_authority / max_authority) if max_authority > 0 else 0.0

        relation = getattr(member, "relation", None)
        specificity = relation_score(relation)
        feature_evidence = None
        if ranking_context is not None:
            recency, recency_evidence = recency_feature(ranking_context.modified.get(member.uid), ranking_context.reference_timestamp)
            match, match_evidence = retrieval_match_feature(relation, ranking_context.matches.get(member.uid),
                term_weights, ranking_context.explicit_task_context)
            if relation == "query-seed" and not (match_evidence["declared_reference"] or match_evidence["explicit_selection"]):
                specificity = RELATION_STRUCTURAL
            feature_evidence = {"recency": recency_evidence, "retrieval_match": match_evidence,
                                "relation": {"source": relation, "value": specificity}}
        breakdown = FeatureBreakdown(
            layer=layer_score(record.get("type")),
            state=state_score(record.get("status"), record.get("state")),
            connectivity=connectivity,
            decay=decay_penalty(record.get("decay")),
            # The circle already carries WHY this member was admitted; the
            # ranker reads that provenance rather than re-deriving any edge.
            relation=specificity,
        )
        if ranking_context is not None:
            breakdown = CurrentFeatureBreakdown(**breakdown.as_dict(), recency=recency, retrieval_match=match)
        contributions = {
            name: getattr(effective, name) * getattr(breakdown, name)
            for name in effective.as_dict()
        }
        score = sum(contributions.values())
        ranked.append(
            (CurrentRankedMember if ranking_context is not None else RankedMember)(
                uid=member.uid,
                score=score,
                breakdown=breakdown,
                contributions=contributions,
                **({"feature_evidence": feature_evidence} if ranking_context is not None else {}),
            )
        )

    project_tier = is_project_target(task_type)
    member_uids = {m.uid for m in members if getattr(m, "relation", None) == PROJECT_MEMBER_RELATION} if project_tier else set()
    if project_tier:
        # The project member tier: members first, then everything else, each tier in the ranker's own order.
        ranked.sort(key=lambda r: (0 if r.uid in member_uids else 1,) + r._sort_key())
    else:
        ranked.sort(key=lambda r: r._sort_key())
    current = ranking_context is not None
    circle_class = ((ProjectCurrentRankedCircle if current else ProjectRankedCircle) if project_tier
                    else (CurrentRankedCircle if current else RankedCircle))
    return Result.success(
        circle_class(
            task_uid=task_uid, weights=effective, tilt=tilt, members=tuple(ranked),
            **({"reference_time":ranking_context.reference_time, "index_as_of":ranking_context.index_as_of} if current else {}),
            **({"member_first": tuple(r.uid for r in ranked if r.uid in member_uids)} if project_tier else {}),
        )
    )


__all__ = [
    "LAYER_TIER_GOVERNANCE",
    "LAYER_TIER_WORK",
    "LAYER_TIER_EVENT",
    "LAYER_TIER_DEFAULT",
    "LAYER_TIERS",
    "STATE_SCORE_DEFAULT",
    "STATE_SCORES",
    "RELATION_DELIBERATE",
    "RELATION_STRUCTURAL",
    "RELATION_BOILERPLATE",
    "RELATION_SCORE_DEFAULT",
    "RELATION_SCORES",
    "relation_score",
    "FEATURE_NAMES", "CURRENT_FEATURE_NAMES", "CURRENT_PROFILE_ID", "RankingContext",
    "current_profile_definition", "recency_feature", "retrieval_match_feature", "lexical_term_weights",
    "Weights",
    "DEFAULT_WEIGHTS",
    "TILT_DELTA",
    "STATE_TILT_TASK_TYPES",
    "LAYER_TILT_TASK_TYPES",
    "TILT_STATE",
    "TILT_LAYER",
    "TILT_NONE",
    "TILT_PROJECT_MEMBERS",
    "PROJECT_TIER_TASK_TYPES",
    "PROJECT_MEMBER_RELATION",
    "PROJECT_MEMBER_TIER",
    "ProjectRankedCircle",
    "ProjectCurrentRankedCircle",
    "is_project_target",
    "task_tilt_kind",
    "apply_task_tilt",
    "RankIndex",
    "InMemoryRankIndex",
    "SqliteRankIndex",
    "layer_score",
    "state_score",
    "decay_penalty",
    "FeatureBreakdown",
    "RankedMember",
    "RankedCircle",
    "rank_circle",
]
