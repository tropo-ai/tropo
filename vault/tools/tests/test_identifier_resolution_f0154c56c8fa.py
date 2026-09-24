#!/usr/bin/env python3
"""Identifier resolution (f0154c56c8fa) — does a claimed identifier name anything?

THE CONTROL THIS SUITE IS BUILT AROUND. Over 400 real commit messages this check
reports ZERO findings, and zero findings is indistinguishable from a check that
cannot fire — the vacuous case, which this Studio measured in another suite the
same night (`Ran 0 tests` / `OK`). So the load-bearing cases here are the PLANTED
POSITIVES and the DISCRIMINATING pairs, not the clean corpus.

The strongest known-positive is not invented: `64f21e6c1` is the commit hash
argus-a187 recorded in his own handover letter as one he typed from memory and
which does not exist. If this suite ever stops catching that string, the check
has stopped doing the one job it was built for.

WHAT IT DOES NOT CLAIM. It catches an identifier that names NOTHING. It cannot
catch a real identifier used wrongly, a wrong field name, or a false claim about
a real record — and the author's own three defects that night were all of that
kind. Tests that implied otherwise would be selling a talisman.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
sys.path.insert(0, str(TOOLS))

from lib.identifier_resolution import (  # noqa: E402
    CONTENT_HASH, GIT, MEMORY, STREAM, UNRESOLVED, VAULT,
    Resolver, is_content_hash, scan_text,
)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CLI = _load("check_identifiers_under_test", TOOLS / "tropo-check-identifiers.py")


class ScratchStudio(unittest.TestCase):
    """A Studio with one record in each namespace, so resolution is exercised
    against real files rather than a mocked universe."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="ident-")).resolve()
        self.root = self.tmp / "studio"
        for rel in ("vault/files", "vault/events/streams",
                    ".tropo-studio/memory/entries", "agents/argus", "01-studio-inbox"):
            (self.root / rel).mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.tmp, True)

        # One record per namespace, each in the shape the Studio really ships.
        (self.root / "vault/files/aaaa1111.md").write_text(
            "---\nuid: 'aaaa1111'\ntype: task\n---\n", encoding="utf-8")
        (self.root / "vault/files/a-readable-slug-bbbb2222.md").write_text(
            "---\nuid: 'bbbb2222'\ntype: task\n---\n", encoding="utf-8")
        (self.root / ".tropo-studio/memory/entries/cccc3333.md").write_text(
            "---\nuid: 'cccc3333'\n---\n", encoding="utf-8")
        (self.root / "vault/events/streams/dddd4444dddd4444.jsonl").write_text(
            "", encoding="utf-8")
        # The inbox: a governed home that is NOT the vault index, and the one
        # that nearly produced a false accusation against a colleague.
        (self.root / "01-studio-inbox/a-filed-item-eeee5555.md").write_text(
            "---\nuid: 'eeee5555'\ntype: task\n---\n", encoding="utf-8")

    def resolver(self) -> Resolver:
        return Resolver(self.root)


class EveryNamespaceResolves(ScratchStudio):
    """Each of these was a false-positive class the check actually produced
    before the namespace was added; the counts are in the module docstring."""

    def test_a_uid_named_file(self) -> None:
        self.assertEqual(self.resolver().resolve("aaaa1111"), VAULT)

    def test_a_slug_named_file(self) -> None:
        self.assertEqual(self.resolver().resolve("bbbb2222"), VAULT)

    def test_a_memory_entry_which_the_vault_index_does_not_carry(self) -> None:
        self.assertEqual(self.resolver().resolve("cccc3333"), MEMORY)

    def test_an_event_stream(self) -> None:
        self.assertEqual(self.resolver().resolve("dddd4444dddd4444"), STREAM)

    def test_an_INBOX_item_the_directory_allowlist_missed(self) -> None:
        """The round that mattered: three inbox-filed records read as dangling,
        and the check was one step from reporting a colleague had cited records
        that did not exist. They existed. The universe is derived from any file
        declaring a uid, never from a list of directories somebody maintains."""
        self.assertEqual(self.resolver().resolve("eeee5555"), VAULT)

    def test_something_nobody_minted(self) -> None:
        self.assertEqual(self.resolver().resolve("f015deadbeef"), UNRESOLVED)


class TheHashRuleDoesNotSuppressRealFindings(ScratchStudio):
    """The discriminating pair. A hash value and a governed uid are the same
    shape, so context decides — and the first version of that rule was a
    suppression hole exactly where this Studio writes densest."""

    def test_a_field_value_is_a_hash(self) -> None:
        self.assertTrue(is_content_hash("8b190b0e", "acceptance_criteria_sha256: "))

    def test_a_hash_cited_in_prose_is_a_hash(self) -> None:
        self.assertTrue(is_content_hash("f9db48ea", "committed_substrate untouched ("))

    def test_a_full_sha256_is_never_an_identifier(self) -> None:
        self.assertTrue(is_content_hash("a" * 64, "anything at all"))

    def test_a_hash_word_earlier_in_the_sentence_does_not_reach_forward(self) -> None:
        """The original failure: the rule was "a hash word anywhere in the
        preceding 48 characters", which excused a filed task because a sha256
        was mentioned earlier in the same sentence. Fixed by the nearest-words
        window, and this is the case that proves the window."""
        findings = scan_text(
            "the sha256 was fine; separately we filed f015deadbeee for it",
            self.resolver())
        self.assertEqual([f["token"] for f in findings], ["f015deadbeee"])

    def test_THE_CONTROL_a_cue_and_a_hash_word_in_the_SAME_window(self) -> None:
        """The case that actually pins IDENTIFIER_CUE precedence, and it exists
        because a mutation proved the previous version of this test did not.

        Deleting the precedence rule left the suite green — the nearest-words
        window alone was carrying the case above, so the test named one
        mechanism and pinned another. A control has to construct the OVERLAP:
        text where a hash cue and an identifier cue are both inside the window,
        so the tie-break is the only thing that can decide it. "baseline" is a
        hash word and "commit" is an identifier cue, and "baseline commit <x>"
        is ordinary English in this Studio's commit messages.
        """
        findings = scan_text(
            "re-pinned against the baseline commit f015deadbeee tonight",
            self.resolver())
        self.assertEqual(
            [f["token"] for f in findings], ["f015deadbeee"],
            "a cue and a hash word shared the window and the hash word won — "
            "IDENTIFIER_CUE precedence is not deciding the tie")

    def test_the_hash_rule_still_works_in_the_same_sentence_shape(self) -> None:
        findings = scan_text(
            "re-pinned 3f16df5e, committed_substrate untouched (f9db48ea)",
            self.resolver())
        self.assertEqual(findings, [],
                         "a hash value was reported as a dangling identifier")


class ItFiresOnTheRealWorldPositive(ScratchStudio):
    def test_A187s_own_fabricated_commit_hash_is_caught(self) -> None:
        """`64f21e6c1` is not invented for this test. It is the hash
        argus-a187 recorded in his handover letter as one he typed from memory
        and which does not exist — the single clearest instance of the class
        this check was built to close.

        Run against the LIVE Studio deliberately. The scratch fixture has no
        Git repository, so it cannot answer a commit claim at all, and asserting
        this there would have been asserting against a resolver that was
        structurally unable to look. The first version of this test did exactly
        that and failed, which is how the Gitless case got designed properly
        instead of being discovered by a customer.
        """
        findings = scan_text("Cured in 64f21e6c1 last night.", Resolver(ROOT))
        self.assertEqual([f["token"] for f in findings], ["64f21e6c1"])

    def test_a_TWELVE_character_short_sha_is_not_mistaken_for_a_uid(self) -> None:
        """Length does not disambiguate, and assuming it did produced false
        accusations in the validator's own live output.

        This crew writes 12-character short SHAs and 12-character UIDs, and an
        earlier version treated every 12-hex token as a UID claim — so two real
        commits were reported as naming nothing. Found by running the check,
        not by reasoning about it, which is the fifth time that happened while
        building this module.
        """
        live = Resolver(ROOT)
        head12 = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=ROOT, capture_output=True, text=True).stdout.strip()
        self.assertEqual(len(head12), 12, "fixture did not get a 12-char sha")
        self.assertEqual(
            scan_text(f"verified as non-author at {head12}", live), [],
            "a real 12-character commit sha was reported as naming nothing")

    def test_a_real_commit_in_THIS_repo_resolves(self) -> None:
        """Run against the live Studio, not the scratch one: the scratch tree
        has no Git, and a check that only ever sees a Gitless fixture would
        never exercise the Git namespace at all."""
        findings = scan_text("Landed at 0a3b6f874 tonight.", Resolver(ROOT))
        self.assertEqual(findings, [])


class WarnOnlyAndHonestAboutSilence(ScratchStudio):
    def test_a_finding_never_exits_nonzero(self) -> None:
        """A check that blocks on a heuristic is how the heuristic gets
        switched off (deb77758: a refusal must name its irreversible harm)."""
        rc = CLI.main(["--studio", str(self.root),
                       "--text", "filed as f015deadbeef"])
        self.assertEqual(rc, 0)

    def _run(self, *argv: str) -> str:
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            CLI.main(["--studio", str(self.root), *argv])
        return buf.getvalue()

    def test_a_clean_run_says_HOW_MANY_it_checked(self) -> None:
        """A pass carries its numerator, not just its denominator.

        The first version printed "every one resolved" with the size of the
        universe it checked against — which sounds complete and is silent about
        how many tokens were actually examined. A scan of ONE token and a scan
        of a thousand printed the same sentence.
        """
        # The fixture's OWN records, not the live Studio's. The first version
        # of this case named f015cdfd8a8a while pointing --studio at the
        # scratch tree, where that record does not exist — so it was asserting
        # a pass against a resolver correctly reporting a miss.
        out = self._run("--text", "see aaaa1111 and also bbbb2222 for this")
        self.assertIn("all 2 resolved", out)
        self.assertIn("declared uids", out)

    def test_THE_CONTROL_zero_examined_is_NOT_reported_as_a_pass(self) -> None:
        """metis-g141's class, 2026-09-20: THE EMPTY STATE WEARING THE FACE OF
        SUCCESS. `all([])` is True, so a scan that examined nothing reports
        exactly what a clean scan reports — and the tokenizer failing, the
        input arriving empty, and a genuinely clean corpus become one output.

        This tool has less licence than most to reproduce that, since its whole
        job is telling two states apart. So zero examined says so, in its own
        words, and does not contain the pass sentence at all.
        """
        out = self._run("--text", "no identifier shaped token in this sentence")
        self.assertIn("NO IDENTIFIER-SHAPED TOKEN WAS FOUND", out)
        self.assertNotIn("resolved", out)


class AGitlessStudioIsStillChecked(ScratchStudio):
    """The shape that ships. A freshly unzipped box has no Git repository —
    the boot fast-path's first step exists for exactly that — and the check
    has to behave correctly there or it is useless on day one.

    The rule, and it took a failing fixture to find it: a COMMIT claim cannot
    be checked without Git, so it is met with silence rather than an
    accusation. A UID claim can, because the record universe is complete for
    it, so absence is a real answer and is still reported. Collapsing the two
    either floods a customer with false findings or makes the whole check
    inert; the first version of this module did the second.
    """

    def test_a_commit_claim_is_not_accused_when_git_cannot_answer(self) -> None:
        self.assertEqual(self.resolver().resolve("0a3b6f874"), GIT)

    def test_a_UID_claim_is_STILL_caught_without_git(self) -> None:
        self.assertEqual(self.resolver().resolve("f015deadbeef"), UNRESOLVED)

    def test_THE_CONTROL_the_gitless_studio_is_genuinely_gitless(self) -> None:
        """Without this, both cases above pass for the wrong reason — a fixture
        that quietly had a Git repository would exercise neither branch."""
        self.assertFalse((self.root / ".git").exists())
        self.assertFalse(self.resolver()._is_git_work_tree())


if __name__ == "__main__":
    unittest.main()
