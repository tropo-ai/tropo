"""v1.95 Spine A AC7 row (a): the build's doc-currency gate reaches the uid arm
(talos-t62 e7c716dd2) by passing the SOURCE Studio's governed set -- the one
argument the tool's own main() passes and the gate did not (argus-a172,
2026-09-06). Two arms: a governed uid a shipped playbook names as an instruction
and the box lacks is exactly one problem; an empty governed set is itself a
problem, never a silent pass. Remove the wiring and the first test goes red."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]


def _bg():
    spec = importlib.util.spec_from_file_location("bg_uid_arm", TOOLS / "lib" / "build_guards.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


class DocCurrencyGateReachesTheUidArm(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dc-uid-arm-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # SOURCE studio: the real tool (the gate imports it from source_tree) + an
        # index that governs one uid.
        self.src = self.tmp / "src"
        (self.src / "vault" / "tools").mkdir(parents=True)
        shutil.copy(TOOLS / "tropo-check-doc-currency.py", self.src / "vault" / "tools" / "tropo-check-doc-currency.py")
        (self.src / "vault" / "00-index.jsonl").write_text(
            json.dumps({"uid": "abcd1234", "type": "playbook", "path": "vault/playbooks/abcd1234.md", "title": "governed"}) + "\n",
            encoding="utf-8")
        # BOX: one shipped playbook that names the governed uid as an instruction,
        # and does not carry it.
        self.box = self.tmp / "box"
        (self.box / "vault" / "playbooks").mkdir(parents=True)
        (self.box / "vault" / "playbooks" / "11112222.md").write_text(
            "---\nuid: 11112222\ntype: playbook\n---\n# walk\n\n1. Run the playbook `abcd1234` next.\n", encoding="utf-8")

    def test_a_governed_uid_the_box_lacks_is_exactly_one_problem(self):
        probs = _bg().doc_currency_problems(str(self.src), self.box)
        uid_probs = [p for p in probs if "abcd1234" in p]
        self.assertEqual(len(uid_probs), 1, probs)
        self.assertIn("governed by the source, absent from the box", uid_probs[0])

    def test_a_governed_uid_the_box_carries_is_not_a_problem(self):
        (self.box / "vault" / "playbooks" / "abcd1234.md").write_text("---\nuid: abcd1234\n---\n# here\n", encoding="utf-8")
        probs = _bg().doc_currency_problems(str(self.src), self.box)
        self.assertEqual([p for p in probs if "abcd1234" in p], [], probs)

    def test_an_empty_governed_set_is_a_problem_not_a_pass(self):
        (self.src / "vault" / "00-index.jsonl").unlink()
        probs = _bg().doc_currency_problems(str(self.src), self.box)
        self.assertTrue(any("uid arm evaluated nothing" in p for p in probs), probs)


class TheSameKnownPositiveWhenTheSetComesFromCommitRows(DocCurrencyGateReachesTheUidArm):
    """Task f015063bf33c: the SAME known positive, fed the supplied `known_uids` set.

    THE POINT OF THE TASK is that the release program derives no index anywhere, so the
    gate can no longer resolve the governed set from a source tree's `vault/00-index.jsonl`
    — it is handed the uids `CommitRowSource.governed_uids()` read at the commit. That is a
    NEW CODE PATH through the same arm, and a gate is only as good as its most recent
    caller. The index-backed cases above would stay green forever while the supplied path
    silently classified nothing.

    So every case is re-run with the source tree's index DELETED and the set supplied by
    hand, which is exactly the shape a release build presents. Inheriting the cases rather
    than copying them is deliberate: a case added above is automatically proven on both
    paths, and the two can never drift into testing different things.
    [talos-t84, 2026-09-18]
    """

    #: What `CommitRowSource.governed_uids()` returns at the commit under test — the one
    #: governed uid, with no index file anywhere for anything to fall back to.
    COMMIT_ROW_UIDS = {"abcd1234"}

    def setUp(self):
        super().setUp()
        # The release program derives no index. Removing it is what makes this test prove
        # the supplied path: if the wiring were dropped, the arm would resolve an EMPTY set
        # from the absent index and the case would fail with "uid arm evaluated nothing"
        # rather than quietly passing. The negative is built into the absence.
        (self.src / "vault" / "00-index.jsonl").unlink()

    def test_a_governed_uid_the_box_lacks_is_exactly_one_problem(self):
        probs = _bg().doc_currency_problems(
            str(self.src), self.box, known_uids=self.COMMIT_ROW_UIDS)
        uid_probs = [p for p in probs if "abcd1234" in p]
        self.assertEqual(len(uid_probs), 1, probs)
        self.assertIn("governed by the source, absent from the box", uid_probs[0])
        # And the index-backed complaint must NOT appear: the whole claim is that this
        # runs with no index and still classifies.
        self.assertFalse(any("uid arm evaluated nothing" in p for p in probs), probs)

    def test_a_governed_uid_the_box_carries_is_not_a_problem(self):
        (self.box / "vault" / "playbooks" / "abcd1234.md").write_text(
            "---\nuid: abcd1234\n---\n# here\n", encoding="utf-8")
        probs = _bg().doc_currency_problems(
            str(self.src), self.box, known_uids=self.COMMIT_ROW_UIDS)
        self.assertEqual([p for p in probs if "abcd1234" in p], [], probs)

    def test_an_empty_governed_set_is_a_problem_not_a_pass(self):
        """The supplied-empty branch, which had no test at all before this one.

        `known_uids=set()` is a caller that handed over nothing — a row source that
        collected zero uids. That is not "nothing to check"; it is an arm that evaluated
        nothing, and it must say so rather than pass a box it never classified.
        """
        probs = _bg().doc_currency_problems(str(self.src), self.box, known_uids=set())
        self.assertTrue(any("uid arm evaluated nothing" in p for p in probs), probs)
        self.assertTrue(any("the caller supplied an empty governed uid set" in p
                            for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
