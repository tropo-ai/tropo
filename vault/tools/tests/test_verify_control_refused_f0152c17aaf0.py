#!/usr/bin/env python3
"""Rule 3, first increment, of f0152c17aaf0: the tool reads a control's own REFUSAL.

    python3 -B vault/tools/tests/test_verify_control_refused_f0152c17aaf0.py -v

ITS OWN FILE, NOT test_tropo_verify.py. metis-g143 measured that suite staying
GREEN with argus-a190's f0153e9ef4cf cure removed, so it is demonstrably blind to
this class and a guard placed there protects nothing. Her words: "that is fine and
normal, and it is also how the defect lived there in the first place." Same reason
talos-t87 put the rules 1-2 cases in their own file.

WHAT IS UNDER TEST. `control_refused` and its branch in `Verifier.verify`. A control
that prints `CONTROL REFUSED` has declared it did not perform its mutation, so its
nonzero exit reports the refusal rather than a failure of the code and must never
satisfy `control_expect: fail`.

THE MEASUREMENT BEHIND IT (talos-t88, 2026-09-20, before a line was written): a
control planted as `echo 'CONTROL REFUSED: ...' && exit 9`, run through the tool on
a clone at the then-HEAD, produced criterion verdict `pass`. Prediction written
first, confirmed by running. The refusal convention is metis-g143's, in
control_ac1_f015578a82ba.sh, written so "a control that did not run can no longer
be counted as one that did" — and nothing read it.

THE MUST-NOT-BREAK HALF IS THE ONE THAT MATTERS (f015c84ac47e): a cure that read
every control as refused would satisfy the catching half and destroy the instrument.
All eleven live control-backed criteria in v1.100 were run and captured before this
was built; every one exits 1 with real output and none emits the marker. The corpus
sample below is taken verbatim from those captures.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tropo-verify.py"
_spec = importlib.util.spec_from_file_location("tropo_verify_r3", TOOL)
tv = importlib.util.module_from_spec(_spec)
# Registered BEFORE exec_module: the tool defines dataclasses, and @dataclass
# resolves annotations via sys.modules[cls.__module__], which is None for an
# unregistered module. Same pattern as the rules 1-2 sibling test.
sys.modules["tropo_verify_r3"] = tv
_spec.loader.exec_module(tv)


def bytes_with(tail: str, ran=None, exit_code: int = 9):
    """A RunBytes carrying `tail`. Built through the REAL dataclass with every
    field it actually declares — never a stub and never a subset. A fixture in a
    shape the product does not use proves only the fixture (a2ef8240)."""
    return tv.RunBytes(
        command="bash vault/tools/tests/control_x.sh",
        worktree="/tmp/throwaway-worktree",
        exit_code=exit_code,
        interrupted=False,
        ran=ran,
        ran_line=(f"Ran {ran} tests" if ran is not None else None),
        wall_seconds=0.4,
        output_sha256="0" * 64,
        tail=tail,
        verdict=tv.FAIL,
    )


#: Verbatim from control_ac1_f015578a82ba.sh — the live instance of the convention.
REAL_REFUSAL = (
    "CONTROL REFUSED: vault/tools/tropo-build-release.py is already absent; the "
    "control cannot be aimed and a\nnon-zero exit here would be indistinguishable "
    "from the mutation working.\n")


class TheRefusalIsRead(unittest.TestCase):
    """The catching half."""

    def test_the_live_scripts_refusal_is_recognised(self):
        self.assertIsNotNone(tv.control_refused(bytes_with(REAL_REFUSAL)))

    def test_the_reason_is_carried_not_just_a_boolean(self):
        why = tv.control_refused(bytes_with(REAL_REFUSAL))
        self.assertIn("already absent", why)

    def test_a_refusal_after_other_output_is_still_read(self):
        tail = "control aiming at vault/tools/x.py\nchecking\n" + REAL_REFUSAL
        self.assertIsNotNone(tv.control_refused(bytes_with(tail)))

    def test_a_refusal_with_a_test_count_is_still_a_refusal(self):
        # ran is not None: the control got far enough to run something and THEN
        # refused. Rule 2 would not fire here; rule 3 must.
        self.assertIsNotNone(tv.control_refused(bytes_with(REAL_REFUSAL, ran=3)))


class TheInstrumentSurvives(unittest.TestCase):
    """The must-not-break half — over the real corpus, not invented output."""

    #: Taken from the captured output of the eleven live controls, 2026-09-20.
    #:
    #: THE ABSOLUTE PATH IS THE CAPTURED BYTES AND IT STAYS, declared exempt at
    #: the line. The release lock's `build-no-absolute-paths` gate REFUSED here
    #: while it was blocking the lock (metis-g143, 2026-09-20) — correct by its
    #: own rule, wrong in substance: this is quoted sample output fed to a parser,
    #: with the username literally `x`, not a dependency on anyone's home.
    #:
    #: FIRST I REWROTE THE PATH RELATIVE, WHICH WORKED AND WAS THE WORSE FIX, and
    #: it is recorded because the reasoning is the point. The validator already
    #: carries `portability:exempt` for precisely this case — its own comment says
    #: "for use in pedagogical content that legitimately needs to *show* a
    #: forbidden pattern as an example of what NOT to do" — so the capability
    #: existed and both of us reached past it, Metis for a file allowlist plus a
    #: new gate feature, me for editing the data. Rewriting the bytes made this
    #: fixture's own claim ("taken from the captured output") quietly less true;
    #: a file allowlist would have exempted everything in here forever. The
    #: per-line marker exempts one line, at the line, with its reason visible.
    #: Studio Map §4: if a capability exists, use it.
    #:
    #: The gate's own defect stands either way and is filed separately: it cannot
    #: tell a placeholder inside a quoted string from a real dependency, while its
    #: sibling prints a genuine absolute path in its verdict line and passes.
    REAL_CONTROL_TAILS = [
        "FAILED (failures=1)\nRan 36 tests in 9.7s\n",
        "AssertionError: 5 events name no work\nRan 5 tests\n",
        "FileNotFoundError: [Errno 2] No such file or directory: "
        "'/Users/x/argo-os/vault/tools/tropo-build-release.py'\n",  # portability:exempt — captured sample output, username is the placeholder `x`
        "Traceback (most recent call last):\n  File \"x.py\", line 1\nRan 7 tests\n",
        "OK\nRan 30 tests in 21.1s\n",
    ]

    def test_no_real_control_output_is_read_as_a_refusal(self):
        for tail in self.REAL_CONTROL_TAILS:
            with self.subTest(tail=tail[:40]):
                self.assertIsNone(tv.control_refused(bytes_with(tail, ran=5, exit_code=1)))

    def test_empty_output_is_not_a_refusal(self):
        # That case belongs to rule 2 (`blind`). Two states, two readers, and this
        # one must not claim the other's.
        self.assertIsNone(tv.control_refused(bytes_with("")))

    def test_prose_merely_discussing_refusal_mid_line_does_not_trip_it(self):
        # The convention prints the marker as its own line. A test whose output
        # happens to mention it must not be read as a declaration.
        tail = "ok - the tool emitted CONTROL REFUSED as expected in case 4\nRan 9 tests\n"
        self.assertIsNone(tv.control_refused(bytes_with(tail, ran=9, exit_code=1)))


class TheWiring(unittest.TestCase):
    """Recognising a refusal is worthless if no verdict changes — but this class
    deliberately does NOT reimplement the verdict branch and assert on its own copy.

    The first draft of this file did exactly that: a `_verified` helper that
    re-ran the if/else from `Verifier.verify` and then asserted on the result. That
    passes whether or not the tool is wired, because the thing under test was the
    helper. It is `a2ef8240` — a fixture in the reader's own shape proves the
    reader — inside the fix for a tool that could not tell two states apart.
    Deleted rather than patched, and named here so it is not rebuilt.

    THE WIRING IS PROVEN END TO END, by the real tool, in
    `control_pair_refused_f0152c17aaf0.py`. That fixture plants a refusing control
    on a live criterion, runs tropo-verify itself, and requires the verdict to
    change. What is left here is the part a unit test can honestly hold.
    """

    def test_refusal_reuses_an_existing_verdict_and_adds_no_new_string(self):
        # "Who else reads this?" — a NEW verdict string would oblige every reader
        # in 9e7003b1.py that counts receipts. UNVERIFIED is already handled there
        # and already reads as not-a-pass, so this change adds no reader debt.
        self.assertIn(tv.UNVERIFIED, tv.VERDICTS)

    def test_the_refusal_branch_precedes_the_blind_branch_in_the_source(self):
        # Order is load-bearing: a refusing control produces output AND a nonzero
        # exit, so every later branch would read it as a control that fired. This
        # is a source-shape assertion and it is weak on purpose — it catches a
        # reordering, and it is NOT evidence the branch works. That is the pair's job.
        src = TOOL.read_text(encoding="utf-8")
        # The branches live in Verifier._judge_control since f0155a6cf829, which runs a
        # criterion's own control and every paired test-spec control by the same rules.
        anchor = "second = run.verdict"
        self.assertEqual(src.count(anchor), 1,
                         f"anchor {anchor!r} must appear exactly once: the control-judging "
                         f"code it names moved; re-point this test or retire it")
        verify_body = src.split(anchor, 1)[1]
        self.assertLess(verify_body.index("control_refused("),
                        verify_body.index("control_blind("),
                        "the refusal branch must run before the blind branch")


class TheVocabularyHasOneHome(unittest.TestCase):
    """Increment 1 read ONE dialect and the corpus spoke TWO (talos-t89, 2026-09-22).

    `control_linkage_f0152aba5a10.py` and `control_list_f0152f241971.py` declared a
    control that could not aim as `CONTROL DID NOT APPLY: ...` and exited 2. Exit 2
    is not in SHELL_CANNOT_EXECUTE, the marker did not match, so the refusal read as
    `fail`, satisfied `control_expect: fail`, and the criterion reported `pass` —
    the cured defect, still live, on the two controls backing EIGHT of the thirteen
    live control-backed criteria.

    The instance is fixed by teaching the reader. THIS class is the part that stops
    a third dialect: it walks every control file and fails on a refusal-shaped
    declaration the reader does not cover. Put the vocabulary in one home before the
    third reader, with a drift check.
    """

    CONTROL_DIR = TOOL.parent / "tests"

    #: Tokens that MEAN "this control did not do its job". Deliberately narrow.
    #:
    #: My first draft matched `CONTROL\s+[A-Z][A-Z ]*` and the drift check
    #: immediately caught `CONTROL FAILED` and `CONTROL HOLDS` in
    #: control_boot_report_size and control_tool_entry. Those are VERDICT lines —
    #: `CONTROL HOLDS` announces the control SUCCEEDED. Widening the reader to that
    #: shape would have read a successful control as a refusal, which is the
    #: over-cure f015c84ac47e warns about, caught here by the check on its author.
    _SUSPECT = re.compile(r"""["']\s*(REFUSED\b|CONTROL DID NOT APPLY\b)""")

    def test_every_control_file_refusal_is_one_the_tool_reads(self):
        offenders = []
        files = sorted(self.CONTROL_DIR.glob("control_*"))
        self.assertGreaterEqual(len(files), 6, "control corpus not found — wrong dir?")
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), 1):
                m = self._SUSPECT.search(line)
                if not m:
                    continue
                declared = m.group(1).strip()
                if any(declared.startswith(mk) or mk.startswith(declared)
                       for mk in tv.CONTROL_REFUSAL_MARKERS):
                    continue
                offenders.append(f"{path.name}:{lineno}: {declared!r} in {line.strip()[:70]}")
        self.assertEqual(
            offenders, [],
            "a control declares it did not fire in a dialect tropo-verify does not "
            "read; such a declaration is counted as a FIRED control:\n  "
            + "\n  ".join(offenders))

    def test_the_second_marker_is_actually_read(self):
        # The instance, not just the drift check. Without this the class above
        # could pass over a reader that covers nothing.
        tail = "CONTROL DID NOT APPLY: needle matches 0 times in vault/tools/x.py\n"
        self.assertIsNotNone(
            tv.control_refused(bytes_with(tail, exit_code=2)),
            "CONTROL DID NOT APPLY must be read as a refusal")

    # --- rule 3, increment 2: the POSITIVE declaration (argus-a192's ruling) ---
    # These ship in the SAME COMMIT as the normalisation, which is the ruling
    # itself: "A normalisation that ships without its reader is a convention, and
    # a convention is what we are curing." Three dialects arrived because nothing
    # read the first one, so the second author had no way to be wrong.

    def _wired_controls(self):
        out = []
        for path in sorted(self.CONTROL_DIR.glob("control_*")):
            text = path.read_text(encoding="utf-8", errors="replace")
            if tv._is_wired_control(text):
                out.append((path, text))
        return out

    def test_every_wired_control_declares_its_aim(self):
        """The drift check for the positive marker. A wired control mutates the
        checkout and does not restore; it must SAY what it aimed at, or its exit
        status is the only evidence it fired — and `Ran N` proves tests ran, not
        that the mutation applied."""
        wired = self._wired_controls()
        # A presence floor, not the measured count. Seven wired controls exist at
        # this commit; hardcoding seven would go red the day one is legitimately
        # retired, which is a false red for a correct change. The rigour is in
        # `silent == []` and the partition test, not in this number.
        self.assertGreaterEqual(len(wired), 5, "wired control corpus not found")
        silent = [p.name for p, text in wired if tv.CONTROL_AIM_MARKER not in text]
        self.assertEqual(
            silent, [],
            f"wired control(s) declare no aim; each must print "
            f"`{tv.CONTROL_AIM_MARKER}: <what it changed>`:\n  " + "\n  ".join(silent))

    def test_the_aim_requirement_scopes_by_structure_not_by_name(self):
        """The partition must stay exact, or the ratchet silently changes meaning.

        A control is in scope because it carries a throwaway-worktree guard — the
        structural signature of mutate-in-place — never because of its filename.
        The four out of scope are the hand-runnable reference, one read-only
        control, and three harnesses that build their own tmpdir. Requiring an aim
        of those would demand a declaration about a mutation they never make.
        """
        for path in sorted(self.CONTROL_DIR.glob("control_*")):
            text = path.read_text(encoding="utf-8", errors="replace")
            with self.subTest(control=path.name):
                self.assertEqual(
                    tv._is_wired_control(text),
                    tv.CONTROL_AIM_MARKER in text,
                    f"{path.name}: carrying the worktree guard and declaring an aim "
                    f"must travel together — one without the other means the scope "
                    f"rule and the corpus disagree")

    def test_the_aim_requirement_is_scoped_to_the_control_under_test(self):
        """The regression for a LIVE FALSE RED, 2026-09-23.

        `aim_declaration_required` scoped the CORPUS reading to wired controls;
        the verdict branch did not scope the SUBJECT. So once the ratchet read ON,
        ANY control lacking an aim was refused — including own-tmpdir controls the
        requirement was never meant to reach. metis-g145's
        control_ac4b_f015578a82ba.sh is exactly that, and f015578a82ba AC4b — on
        the release's critical path — returned `unverified` for it.

        This also settles the conflict she raised: the tool told an own-tmpdir
        control to declare an aim while the partition test forbids it. Neither
        rule moves; an out-of-scope control is simply never asked.

        WHAT THIS TEST DOES NOT PROVE, stated because I checked and it does not.
        It asserts `control_is_in_scope_for_aim` agrees with the corpus rule. It
        does NOT prove the verdict branch USES it: I removed `and aim_in_scope`
        from the branch and this file stayed 18/18 green. That is the a2ef8240
        shape — asserting on a helper and calling it wiring — and increment 1's
        author avoided it here deliberately.

        The wiring is proven where it can honestly be proven, by running the tool
        end to end at a pinned commit (talos-t89, 2026-09-23):

            f015578a82ba AC4b, own-tmpdir control, declares nothing  -> pass
            f015cdfd8a8a AC4, WIRED control, runtime declaration
                removed while the file still reads taught            -> unverified

        Both directions, one run each. Believe those, not this.
        """
        for path in sorted(self.CONTROL_DIR.glob("control_*")):
            text = path.read_text(encoding="utf-8", errors="replace")
            command = f"bash vault/tools/tests/{path.name}"
            studio = self.CONTROL_DIR.parents[2]
            with self.subTest(control=path.name):
                self.assertEqual(
                    tv.control_is_in_scope_for_aim(command, studio),
                    tv._is_wired_control(text),
                    f"{path.name}: the verdict branch's scope must match the corpus "
                    f"rule's scope, or a control is asked for a declaration the "
                    f"partition forbids it from making")

    def test_an_unresolvable_control_path_is_never_in_scope(self):
        """Refusing on a subject we cannot read is the false-red direction — the
        whole lesson of the AC4b regression above."""
        studio = self.CONTROL_DIR.parents[2]
        for command in ("bash vault/tools/tests/control_*.sh",   # a glob
                        "echo 'no script here'",                  # no script token
                        "bash vault/tools/tests/does-not-exist.sh"):
            with self.subTest(command=command):
                self.assertFalse(tv.control_is_in_scope_for_aim(command, studio))

    def test_the_ratchet_is_MEASURED_and_is_currently_on(self):
        """The latch. argus-a192 ruled the ratchet condition is measured state, not
        a date: it refuses once zero wired controls declare no aim.

        This assertion is what makes "permanently" true. The reading is computed
        from the corpus, so in principle one undeclared new control would relax the
        gate for everyone — and this test fails before such a control can land, so
        the measured state cannot fall back. The latch is the drift check, not a
        stored flag somebody would have to maintain.
        """
        studio = self.CONTROL_DIR.parents[2]
        self.assertTrue(
            tv.aim_declaration_required(studio),
            "the corpus was fully taught, so the ratchet must be ON; if this went "
            "red a wired control stopped declaring its aim and the gate silently "
            "relaxed for every criterion")

    def test_a_controls_SUCCESS_declaration_is_never_read_as_a_refusal(self):
        """The over-cure control, and it exists because the drift check caught its
        author. `control_boot_report_size` and `control_tool_entry` print
        `CONTROL HOLDS:` when the control SUCCEEDED, and `CONTROL FAILED:` as a
        verdict. My first vocabulary regex matched `CONTROL <ANYTHING CAPS>`, which
        would have taught the reader to call a successful control a refusal — the
        instrument destroyed by the cure meant to sharpen it."""
        for tail in (
            "CONTROL HOLDS: a genuinely failed delivery is reported as unavailable\n",
            "CONTROL FAILED: the guard did not fire\nRan 4 tests\n",
        ):
            with self.subTest(tail=tail[:30]):
                self.assertIsNone(
                    tv.control_refused(bytes_with(tail, ran=4, exit_code=1)),
                    "a control's own verdict line is not a refusal")

    def test_the_live_corpus_still_emits_neither_marker(self):
        # The must-not-break half, as a source-level restatement of the measured
        # corpus run: real control output must not be read as a refusal.
        for tail in TheInstrumentSurvives.REAL_CONTROL_TAILS:
            with self.subTest(tail=tail[:40]):
                self.assertIsNone(
                    tv.control_refused(bytes_with(tail, ran=5, exit_code=1)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
