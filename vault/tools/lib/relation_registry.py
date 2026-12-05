"""Closed relation-predicate registry for Contract C0.

This module is deliberately data-only.  C0 record codecs, graph adapters, and
index consumers must import this one registry instead of maintaining parallel
predicate lists.
"""
from __future__ import annotations

from typing import Final
from types import MappingProxyType


REGISTRY_ID: Final = "tropo.relation-registry/c0-v1"

# Order is the order locked in dev-spec 372ffdda.  It is registry order, not
# record order: records sort relation pairs by predicate and then target UID.
RELATION_PREDICATES: Final[tuple[str, ...]] = (
    "member_of",
    "refs",
    "governed_by",
    "composes_with",
    "superseded_by",
    "aligned_with",
    "calls",
    "subsystem_hub",
    "depends_on",
    "derived_from",
    "supersedes",
    "related_to",
    # Additive work-graph vocabulary; never reorder the original C0 prefix.
    "implements",
    "implemented_by",
    "completion_record",
    "cites_evidence",
    "blocked_by",
    "revises",
)
RELATION_PREDICATE_SET: Final[frozenset[str]] = frozenset(
    RELATION_PREDICATES
)



# Read compatibility only. C0 require_registered intentionally rejects aliases.
RELATION_ALIASES: Final = MappingProxyType({
    "references": "refs",
    "depends-on": "depends_on",
    "member-of": "member_of",
    "superseded-by": "superseded_by",
    "derived-from": "derived_from",
    "derives-from": "derived_from",
    "blocked-by": "blocked_by",
})
# Only named semantic inverses. Other reverse traversals retain their predicate
# and carry direction=incoming; no new blocked/dependency/evidence vocabulary.
RELATION_INVERSES: Final = MappingProxyType({
    "implements": "implemented_by", "implemented_by": "implements",
    "supersedes": "superseded_by", "superseded_by": "supersedes",
})
SCALAR_RELATION_HOMES: Final = MappingProxyType({
    "member_of": "member_of",
    "completion_record": "completion_report_uid",
    "cites_evidence": "acceptance_evidence",
    "supersedes": "supersedes",
    "superseded_by": "superseded_by",
})
# Explicit historical fields are readable claims, never registered C0 names.
HISTORICAL_RELATION_FIELDS: Final = ("validated_by", "validates")
# SCOPE: this table documents ONLY the five predicates the v1.100 vocabulary work
# added (implements, implemented_by, completion_record, cites_evidence,
# blocked_by). It is a changelog for those five, NOT a definition table for all
# seventeen registered predicates. **An absent key therefore means "not one of
# the new five", never "undefined"** — read SCALAR_RELATION_HOMES above for
# storage semantics instead: a predicate WITH a scalar home is stored, a
# predicate WITHOUT one is derived on read (which is why implemented_by, absent
# from that mapping, says so in its meaning here).
#
# Named because the absence cost a blocking question on 2026-09-19: supersedes
# and superseded_by have no entry here, which read as "undefined" when it meant
# "out of this table's scope" — one output produced by two states, with nothing
# saying which. [talos-t85, at argus-a184's suggestion in his last ruling]
RELATION_MEANINGS: Final = MappingProxyType({
    "implements": "Explicit implementation commitment; does not assert built.",
    "implemented_by": "Inverse implementation commitment, derived on read.",
    "completion_record": "Declared close attestation, not independent acceptance.",
    "cites_evidence": "Named supporting evidence, without asserting a passing verdict.",
    "blocked_by": "Presently blocking relation, distinct from a general dependency.",
})


def canonical_predicate(predicate: str) -> str:
    """Normalize only finite read aliases; preserve historical unknown names."""
    if not isinstance(predicate, str) or not predicate:
        raise ValueError("relation predicate must be a nonempty string")
    return RELATION_ALIASES.get(predicate, predicate)


def inverse_predicate(predicate: str) -> str | None:
    """Return a declared inverse, never fabricate one for an unknown relation."""
    return RELATION_INVERSES.get(canonical_predicate(predicate))


def is_registered(predicate: object) -> bool:
    """Return whether *predicate* is one of the shipped C0 predicates."""

    return isinstance(predicate, str) and predicate in RELATION_PREDICATE_SET


def require_registered(predicate: object) -> str:
    """Return a registered predicate or raise ``ValueError``.

    The sidecar codec translates this small registry-level exception into its
    stable ``C0_RELATION_INVALID`` refusal.  Keeping this module independent of
    the codec avoids a dependency cycle.
    """

    if not is_registered(predicate):
        raise ValueError(f"unregistered C0 relation predicate: {predicate!r}")
    return predicate


__all__ = [
    "REGISTRY_ID",
    "RELATION_PREDICATES",
    "RELATION_PREDICATE_SET",
    "RELATION_ALIASES",
    "RELATION_INVERSES",
    "SCALAR_RELATION_HOMES",
    "RELATION_MEANINGS",
    "HISTORICAL_RELATION_FIELDS",
    "canonical_predicate",
    "inverse_predicate",
    "is_registered",
    "require_registered",
]
