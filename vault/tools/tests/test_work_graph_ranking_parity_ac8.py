"""AC8 — alias parity in retrieval; authorship never buys relevance.

Slice 2 of the locked graph contract `f015053eb8c7`, acceptance criterion 8,
written FROM THE CONTRACT rather than from the implementation.

> **§AC8:** Canonical references and their aliases receive identical retrieval
> treatment; tool authorship alone never increases relevance.

> **§340:** Normalize known aliases **before ranking**; equivalent inputs must
> produce the same source set, inclusion classification and relation feature.
> … Existing unknown predicates remain visible but do not promote themselves to
> a deliberate-reference tier.

## STATE: (a) class absent + (b) THE CODE IS WRONG in the ranker

Argus A185 pre-measured the (a) half and flagged that AC8's subject already
exists, warning me not to assume (c) on built behaviour. I did not assume — I
measured, and it is worse than (a)-only.

**`work_graph` normalizes aliases. The ranker does not.** Measured:

```
relation_score("refs")       = 1.000   (RELATION_DELIBERATE)
relation_score("references") = 0.500   (RELATION_SCORE_DEFAULT — structural)
```

`references` is a **registered alias of `refs`** in `relation_registry.RELATION_ALIASES`,
and `work_graph.source_relations` resolves the two to identical edges with
identical diagnostics (proved by the green control below). But
`distiller_ranker.RELATION_SCORES` is a plain dict lookup with no normalization,
so the same relation written in its legal alias form ranks **half as relevant,
purely by spelling**. That is AC8's sentence, violated.

**Three of the four alias pairs "pass" BY ACCIDENT and that is the sharper half.**
`superseded_by`, `depends_on` and `member_of` match their aliases only because
*neither* spelling is in the table — both fall to the same default. The parity is
coincidence, not normalization. The moment any of them is given a real tier, its
alias diverges silently. So the defect is latent for every alias, and `references`
is simply the one that has already been tiered.

**One fact, two readers, one updated** — the family this release is named for,
sitting between the graph reader and the ranker.

## Which file holds this AC's tests

`vault/tools/tests/test_work_graph_ranking_parity_ac8.py` — this file. The locked
command names `RankingParity` in `test_work_graph_readers.py`, a class that has
never existed (`f0150fa5a708`).

talos-t85, 2026-09-19.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(VAULT_ROOT / "vault" / "tools")]
from lib import distiller_ranker as ranker  # noqa: E402
from lib import relation_registry as registry  # noqa: E402
from lib import work_graph  # noqa: E402


class TheGraphReaderAlreadyNormalizes(unittest.TestCase):
    """GREEN CONTROL, and it carries the finding.

    It proves (1) the harness reaches both modules, and (2) alias normalization
    is ALREADY SOLVED one layer down. Without it, AC8's red reads as "aliases are
    hard"; with it, the red reads as "one of two readers does it" — which is a
    different and much smaller job, and names the defect family precisely.
    """

    def test_source_relations_treats_an_alias_identically(self):
        canonical = {"uid": "f015aa00aa00", "type": "task",
                     "refs": ["f015dd00dd00"], "depends_on": ["f015cc00cc00"]}
        aliased = {"uid": "f015aa00aa00", "type": "task",
                   "references": ["f015dd00dd00"], "depends-on": ["f015cc00cc00"]}

        def view(record):
            rels = work_graph.source_relations(record, source_revision="rev-1")
            return (sorted((e.predicate, e.target_uid, e.registered) for e in rels.relations),
                    [d.code for d in rels.diagnostics])

        self.assertEqual(view(canonical), view(aliased),
                         "the graph reader itself fails alias parity")

    def test_the_registry_declares_these_as_aliases(self):
        """If this is ever untrue the tests below are asserting nothing."""
        self.assertEqual(registry.RELATION_ALIASES.get("references"), "refs")
        self.assertEqual(registry.canonical_predicate("references"), "refs")


class RankingParity(unittest.TestCase):
    """AC8 proper. Named for the class the locked contract names."""

    ALIAS_PAIRS = tuple(registry.RELATION_ALIASES.items())

    def test_every_registered_alias_scores_as_its_canonical_form(self):
        """AC8's sentence, and §340's 'normalize known aliases BEFORE ranking'.

        Iterates the registry rather than a hand-written list, so a future alias
        is covered the day it is added — the failure mode here is a list that
        stops matching the registry it is supposed to mirror.
        """
        divergent = []
        for alias, canonical in self.ALIAS_PAIRS:
            if ranker.relation_score(alias) != ranker.relation_score(canonical):
                divergent.append(
                    f"{alias}={ranker.relation_score(alias)} vs "
                    f"{canonical}={ranker.relation_score(canonical)}")
        self.assertFalse(
            divergent,
            "a registered alias is ranked differently from its canonical form, so "
            "the same relation is more or less relevant depending on spelling: "
            + "; ".join(divergent)
            + ". relation_score is a plain dict lookup; it must normalize through "
              "registry.canonical_predicate first, as work_graph already does.")

    def test_alias_parity_is_normalization_not_coincidence(self):
        """THE ONE THAT MATTERS LONGEST.

        Most alias pairs match only because NEITHER spelling is in the table —
        both fall to the default. That is coincidence, and it evaporates the
        moment either is given a real tier. This asserts the mechanism instead of
        the outcome: a canonical predicate with a non-default tier must carry
        that tier through its alias.
        """
        tiered = [c for a, c in self.ALIAS_PAIRS
                  if ranker.relation_score(c) != ranker.RELATION_SCORE_DEFAULT]
        self.assertTrue(
            tiered,
            "no aliased predicate has a non-default tier, so this suite cannot "
            "tell normalization from coincidence — give one a tier or drop this test")
        for canonical in tiered:
            alias = next(a for a, c in self.ALIAS_PAIRS if c == canonical)
            with self.subTest(canonical=canonical, alias=alias):
                self.assertEqual(
                    ranker.relation_score(alias), ranker.relation_score(canonical),
                    f"{canonical!r} is tiered but its alias {alias!r} falls to the "
                    "default — parity here is coincidence for the untiered pairs "
                    "and broken for this one")

    def test_normalization_holds_for_a_tier_that_does_not_exist_yet(self):
        """THE CONTROL THAT MATTERS — argus-a185's, and it is better than mine.

        My coincidence test only covers canonical forms that ALREADY have a
        non-default tier. Today that is exactly one (`refs`), so six of this
        file's seven pairs would pass against a ranker with NO normalization
        whatsoever — which is today's ranker. Measured: 7 pairs, 1 live defect,
        6 agreeing by coincidence, **0 genuinely normalized.**

        So: make the colliding state on purpose. Give each canonical form a real
        tier and require its alias to follow. A lookup table cannot pass this; a
        normalizing one passes it for every pair, including aliases added later.

        This is also the reason the shortcut is refused: adding
        `"references": 1.0` to RELATION_SCORES turns the other tests green and
        leaves this one red, which is the correct verdict on a fix that cures a
        symptom.
        """
        original = dict(ranker.RELATION_SCORES)
        failures = []
        try:
            for alias, canonical in self.ALIAS_PAIRS:
                ranker.RELATION_SCORES.clear()
                ranker.RELATION_SCORES.update(original)
                # A tier the table has never carried for this predicate.
                ranker.RELATION_SCORES[canonical] = ranker.RELATION_DELIBERATE
                if ranker.relation_score(alias) != ranker.RELATION_DELIBERATE:
                    failures.append(
                        f"{alias} -> {canonical}: alias scored "
                        f"{ranker.relation_score(alias)} while its canonical form "
                        f"scored {ranker.RELATION_DELIBERATE}")
        finally:
            ranker.RELATION_SCORES.clear()
            ranker.RELATION_SCORES.update(original)
        self.assertFalse(
            failures,
            f"{len(failures)} of {len(self.ALIAS_PAIRS)} alias pairs do not follow "
            "their canonical form's tier, so the ranker is not normalizing at all — "
            "the pairs that agree today agree because neither spelling is tiered: "
            + "; ".join(failures))

    def test_an_unknown_relation_never_reaches_the_deliberate_tier(self):
        """§340: unknown predicates stay visible but do not promote themselves."""
        self.assertLess(
            ranker.relation_score("some_relation_invented_today"),
            ranker.RELATION_DELIBERATE,
            "an unrecognised relation reached the deliberate tier")

    def test_tool_authorship_alone_never_increases_relevance(self):
        """AC8's second clause. Satisfied TODAY BY ABSENCE — the ranker has no
        authorship input at all — which is exactly why it needs a test: an
        accidental property is not an enforced one, and the next weighting change
        is where it would quietly stop being true."""
        source = (VAULT_ROOT / "vault" / "tools" / "lib" / "distiller_ranker.py").read_text(
            encoding="utf-8", errors="replace")
        for token in ("written_by", "authored_by", "tool_authored"):
            with self.subTest(token=token):
                self.assertNotIn(
                    token, source,
                    f"the ranker references {token!r}; authorship must never be a "
                    "relevance input, so if this is now a deliberate feature the "
                    "contract's AC8 needs amending, not this test")


if __name__ == "__main__":
    unittest.main(verbosity=2)
