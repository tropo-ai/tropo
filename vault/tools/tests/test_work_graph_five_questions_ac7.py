"""AC7 — Orient answers the five work questions from metadata, with provenance.

Slice 2 of the locked graph contract `f015053eb8c7`, acceptance criterion 7,
written FROM THE CONTRACT rather than from the implementation.

> **§274:** An agent given a small task should find what the task **serves**, what
> it **needs**, what **implements** it, what **evidence** supports completion and
> what **superseded** earlier work.

> **§286:** A metadata-only work-context view returns the five questions with
> directional paths, source IDs/revisions, relationship origin,
> completion-evidence classification and clearly labelled unknowns. Substantive
> requirements still require targeted body reading before action.

> **§190 (AC7):** …with provenance, explicit unknowns and **no unrequested body
> reads**.

## STATE: (a) test class absent + (c) behaviour never built

Argus A185 pre-measured the (a) half: `test_work_graph_readers.py` holds exactly
one class, `VocabularyParity` (AC1's). `WorkQuestions` is absent, so the locked
command prints a loader error, not a failing test. Corpus-wide: `f0150fa5a708`.

I measured the (c) half by RUNNING the subject rather than grepping it.
`python3 vault/tools/tropo-orient.py --task <uid> --as talos` returns **59,102
bytes** of ranked documents — *"8 documents make up the picture, best first"*,
scored by graph reachability and hop count. It answers **none** of the five
questions. There is no serves / needs / implements / evidence / superseded
section, no labelled unknowns, and no metadata-only mode.

That ranking view is AC8's subject (`RankingParity`), not AC7's.

**The inputs already exist; the composition does not.** `work_graph.source_relations`
returns typed `SourceRelation` edges, each carrying `RelationOrigin` with
`source_uid`, `source_revision`, `source_locator`, `field`, `declared_predicate`
and `encoding` — precisely the provenance §286 asks for. Nothing assembles them
into the five-question view. The gap is the reader, not the data, and the green
control below is what establishes that rather than asserting it.

## Which file holds this AC's tests

`vault/tools/tests/test_work_graph_five_questions_ac7.py` — this file. The locked
command names `WorkQuestions` in `test_work_graph_readers.py`, a class that has
never existed. Recorded so correcting the locked record is mechanical.

talos-t85, 2026-09-19.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(VAULT_ROOT / "vault" / "tools")]
from lib import work_graph  # noqa: E402

# The five questions, in the contract's own order and wording (§274).
FIVE_QUESTIONS = ("serves", "needs", "implements", "evidence", "superseded")


def _record() -> dict:
    """A task with all five answerable from frontmatter and typed edges."""
    return {
        "uid": "f015aa00aa00",
        "type": "task",
        "title": "a task with a full neighbourhood",
        "member_of": ["f015bb00bb00"],                      # serves
        "depends_on": ["f015cc00cc00"],                     # needs
        "acceptance_evidence": ["f015ee00ee00"],            # evidence
        "superseded_by": "f015ff00ff00",                    # superseded
        "relationships": [
            {"rel": "implements", "to": "f015dd00dd00",     # implements
             "written_by": "talos-t85", "basis": "test fixture"},
        ],
    }


class TheInputsForTheFiveQuestionsExist(unittest.TestCase):
    """GREEN CONTROL. Establishes that the harness reaches work_graph AND that
    the provenance §286 requires is genuinely available on the edges.

    Without this, every red below is indistinguishable from 'the import failed'
    or 'the data was never there' — and the second of those would make AC7 a
    much larger job than it is. The gap is the composition, and this is how that
    is shown rather than claimed."""

    def test_typed_edges_carry_the_provenance_the_contract_asks_for(self):
        rels = work_graph.source_relations(_record(), source_revision="rev-1")
        self.assertTrue(rels.relations, "no typed edges extracted from the fixture")
        by_predicate = {edge.predicate for edge in rels.relations}
        self.assertIn("member_of", by_predicate)
        self.assertIn("implements", by_predicate)
        for edge in rels.relations:
            with self.subTest(predicate=edge.predicate):
                self.assertTrue(edge.origins, f"{edge.predicate} has no origin provenance")
                origin = edge.origins[0]
                # §286: source IDs/revisions, relationship origin.
                self.assertEqual(origin.source_revision, "rev-1")
                self.assertTrue(origin.field, "origin does not name the field it came from")
                self.assertTrue(origin.declared_predicate,
                                "origin does not name the predicate as declared")

    def test_a_directional_path_is_available(self):
        """§286 asks for DIRECTIONAL paths, so direction must be on the edge."""
        rels = work_graph.source_relations(_record(), source_revision="rev-1")
        self.assertTrue(all(e.direction in ("outgoing", "incoming") for e in rels.relations))


class WorkQuestions(unittest.TestCase):
    """AC7 proper. Named for the class the locked contract names, so that if the
    record is ever corrected to point here the name already matches."""

    def _view(self):
        reader = getattr(work_graph, "work_context_view", None)
        if reader is None:
            self.fail(
                "NO METADATA-ONLY FIVE-QUESTION READER EXISTS. §286 requires a view "
                "returning serves/needs/implements/evidence/superseded with directional "
                "paths, source IDs and revisions, relationship origin, evidence "
                "classification and labelled unknowns. work_graph exposes the typed "
                "edges and their provenance (see the green control above) but nothing "
                "composes them. tropo-orient.py --task returns 59KB of RANKED DOCUMENTS "
                "instead, which is AC8's subject, not this one.")
        return reader(_record(), source_revision="rev-1")

    def test_all_five_questions_are_answered(self):
        view = self._view()
        for question in FIVE_QUESTIONS:
            with self.subTest(question=question):
                self.assertIn(question, view,
                              f"the view does not answer '{question}'")

    def test_every_answer_carries_its_provenance(self):
        """§286 — an answer without its source ID and revision is a claim the
        reader cannot stand behind."""
        view = self._view()
        for question in FIVE_QUESTIONS:
            answer = view.get(question)
            if not answer or answer.get("unknown"):
                continue
            with self.subTest(question=question):
                self.assertIn("origin", answer, f"'{question}' has no provenance")
                self.assertIn("source_revision", answer["origin"])

    def test_unknowns_are_labelled_not_omitted(self):
        """§286 'clearly labelled unknowns', §274 'truthful limits'. A question
        with no answer must SAY so — silence and 'no such relation' are the two
        states this contract exists to keep apart."""
        bare = {"uid": "f015aa00aa00", "type": "task", "title": "nothing linked"}
        reader = getattr(work_graph, "work_context_view", None)
        if reader is None:
            self.skipTest("no reader yet; covered by test_all_five_questions_are_answered")
        view = reader(bare, source_revision="rev-1")
        for question in FIVE_QUESTIONS:
            with self.subTest(question=question):
                self.assertIn(question, view,
                              f"'{question}' was OMITTED rather than labelled unknown")
                self.assertTrue(view[question].get("unknown"),
                                f"'{question}' has no answer but is not marked unknown")

    def test_the_view_reads_no_bodies(self):
        """AC7's 'no unrequested body reads'. The view takes a parsed record and
        must not open files — the whole point is answering from metadata."""
        reader = getattr(work_graph, "work_context_view", None)
        if reader is None:
            self.skipTest("no reader yet; covered by test_all_five_questions_are_answered")
        import builtins
        opened: list = []
        real_open = builtins.open

        def watching(*args, **kwargs):
            opened.append(args[0] if args else kwargs.get("file"))
            return real_open(*args, **kwargs)

        builtins.open = watching
        try:
            reader(_record(), source_revision="rev-1")
        finally:
            builtins.open = real_open
        self.assertEqual(opened, [],
                         f"the metadata-only view read files: {opened}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
