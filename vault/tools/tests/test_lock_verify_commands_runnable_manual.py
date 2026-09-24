"""lock-verify-commands-runnable: a MANUAL criterion's prose is not a shell line.

RED on the pre-2026-09-03 gate: it tokenised every criterion's `verify.command`
and refused on any slash-bearing token that was not a path -- 5854773a AC6
("Mike's one-word keep/suppress recorded here") refused the v1.94 plan lock.
GREEN now: manual criteria are skipped AND the skip is emitted on the outcome.
The automated case still refuses, so removing the path check turns test 2 red.
"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[3]
TOOLS = STUDIO / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load():
    spec = importlib.util.spec_from_file_location(
        "tropo_release_preflight_manual_test", TOOLS / "tropo-release-preflight.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ManualCriteriaAreNotShellLines(unittest.TestCase):
    def setUp(self):
        self.mod = _load()
        self.corpus = Path(tempfile.mkdtemp())

    def _ctx(self, criteria):
        return {
            "fan_in_manifest": ["fixture01"],
            "governed_index": {"fixture01": {"type": "dev-spec", "acceptance_criteria": criteria}},
            "shipped_tool_corpus": str(self.corpus),
        }

    def test_manual_prose_with_a_slash_does_not_refuse_and_the_skip_is_emitted(self):
        out = self.mod._lock_verify_commands_runnable(self._ctx([
            {"id": "AC6", "verify": {"method": "manual",
                                      "command": "at lock: Mike's one-word keep/suppress recorded here"}},
        ]))
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertIn("fixture01 AC6", out.evidence.get("skipped_manual", []))
        self.assertIn("manual by declaration", out.detail)

    def test_peer_review_procedure_is_not_a_shell_path_and_skip_is_named(self):
        out = self.mod._lock_verify_commands_runnable(self._ctx([
            {"id":"AC12","verify":{"method":"peer-review",
                "command":"N/A — follow the concrete Live acceptance procedure below"}},
        ]))
        self.assertEqual(out.verdict,self.mod.VERDICT_PASS,out.detail)
        self.assertEqual(out.evidence.get("skipped_peer_review"),["fixture01 AC12"])
        self.assertIn("peer-review by declaration",out.detail)

    def test_peer_review_does_not_excuse_an_automated_missing_target(self):
        out = self.mod._lock_verify_commands_runnable(self._ctx([
            {"id":"AC12","verify":{"method":"peer-review","command":"N/A — independent procedure"}},
            {"id":"AC1","verify":{"method":"automated","command":"python3 missing/check.py"}},
        ]))
        self.assertEqual(out.verdict,self.mod.VERDICT_REFUSED)
        self.assertIn("missing/check.py",out.detail)
        self.assertEqual(out.evidence.get("skipped_peer_review"),["fixture01 AC12"])

    def test_na_text_does_not_waive_automated_or_undeclared_method(self):
        for method in ("automated", "", "peer-reveiw"):
            with self.subTest(method=method):
                out = self.mod._lock_verify_commands_runnable(self._ctx([
                    {"id":"AC1","verify":{"method":method,"command":"N/A — procedure"}},
                ]))
                self.assertEqual(out.verdict,self.mod.VERDICT_REFUSED)

    def test_automated_command_naming_a_missing_path_still_refuses(self):
        out = self.mod._lock_verify_commands_runnable(self._ctx([
            {"id": "AC1", "verify": {"method": "automated",
                                      "command": "python3 vault/tools/tests/does_not_exist.py"}},
        ]))
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED)
        self.assertIn("does_not_exist.py", out.detail)

    def test_mixed_refusal_still_carries_the_skip_list(self):
        out = self.mod._lock_verify_commands_runnable(self._ctx([
            {"id": "AC1", "verify": {"method": "automated", "command": "python3 nope/missing.py"}},
            {"id": "AC6", "verify": {"method": "manual", "command": "walk keep/suppress"}},
        ]))
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED)
        self.assertEqual(out.evidence.get("skipped_manual"), ["fixture01 AC6"])


class ACommandIsAShellLineNotAPathList(unittest.TestCase):
    """The v1.95 ignition refusal (argus-a172 + metis-g121, 2026-09-05).

    Two TRUE rows were refused: AC6's token is the literal
    `open('vault/00-index.jsonl')` — a valid `python -c`, and the file exists —
    and AC5's is `vault/pipeline-runs/<v195-run>`, a placeholder for a folder
    that cannot exist before the run is created, so it refused Mike's ignition
    every time.

    Both known-negatives below exist so the cure cannot be a blanket skip: a
    real path inside a call must still be CHECKED, and a genuinely absent path
    must still REFUSE.
    """

    def setUp(self):
        self.mod = _load()
        self.corpus = Path(tempfile.mkdtemp())
        (self.corpus / "vault").mkdir()
        (self.corpus / "vault" / "00-index.jsonl").write_text("{}\n", encoding="utf-8")

    def _ctx(self, criteria):
        return {
            "fan_in_manifest": ["fixture01"],
            "governed_index": {"fixture01": {"type": "dev-spec", "acceptance_criteria": criteria}},
            "shipped_tool_corpus": str(self.corpus),
        }

    def _run(self, command):
        return self.mod._lock_verify_commands_runnable(self._ctx([
            {"id": "AC1", "verify": {"method": "automated", "command": command}}]))

    def test_a_real_path_inside_a_call_expression_passes(self):
        out = self._run("""python3 -c "rows=[l for l in open('vault/00-index.jsonl')]" """)
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)

    def test_an_absent_path_inside_a_call_expression_is_SAID_and_not_refused(self):
        """RE-DECIDED 2026-09-20 (argus-a189, f015d78d8cea). This test was
        `..._still_refuses`, and it pinned the rule that every slash-bearing token must
        exist. That rule refused four TRUE criteria at four release gates; see
        `AGateChecksWhatACommandRuns`. A path inside inline code is an ARGUMENT: the gate
        still EXTRACTS it (so the cure is not a blanket skip) and SAYS it is missing."""
        out = self._run("""python3 -c "rows=open('vault/00-nope.jsonl')" """)
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertIn("vault/00-nope.jsonl", out.detail)
        self.assertTrue(any("vault/00-nope.jsonl" in row
                            for row in out.evidence.get("unresolved_arguments", [])),
                        "the missing argument was not emitted: a gate that evaluated "
                        "nothing must not read as a gate that passed")

    def test_a_placeholder_token_is_skipped_and_the_skip_is_emitted(self):
        # The program is judged strictly now, so the fixture has to HAVE one.
        (self.corpus / "tool.py").write_text("", encoding="utf-8")
        out = self._run("python3 tool.py --run-dir vault/pipeline-runs/<v195-run>")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertIn("placeholder", out.detail)
        self.assertTrue(any("<v195-run>" in row
                            for row in out.evidence.get("skipped_placeholders", [])),
                        "the skip was not emitted: a gate that evaluated nothing "
                        "must not read as a gate that passed")

    def test_a_placeholder_does_not_excuse_the_rest_of_the_command(self):
        """A blanket skip would pass this. The absent sibling path must refuse."""
        out = self._run("python3 vault/tools/does_not_exist.py --run-dir runs/<v195-run>")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("does_not_exist.py", out.detail)


class ADeclaredTestIdMustResolve(unittest.TestCase):
    """Plan-owner ruling, metis-g121 2026-09-05, verbatim "REFUSE".

    An unresolvable `python3 -m unittest` id is the same defect as a missing
    path in another notation, and whether an id resolves is mechanically
    decidable — which is where Mike's 09-01 rule allows a refusal. Her harm, in
    her words: a spec whose declared verification surface does not exist can be
    closed and locked carrying a criterion nobody can ever run, and the plan's
    Definition of Done becomes a false claim at fire.

    Measured before landing: 37 declared ids across every locked dev-spec, 5
    unresolvable — all of them Spine A AC4's, an AC that was simply unbuilt. The
    gate reported PASS the whole time.
    """

    def setUp(self):
        self.mod = _load()
        self.corpus = Path(tempfile.mkdtemp())
        pkg = self.corpus / "vault" / "tools" / "tests"
        pkg.mkdir(parents=True)
        (pkg / "test_fixture_suite.py").write_text(
            "import unittest\n\n\n"
            "class Real(unittest.TestCase):\n"
            "    def test_present(self):\n        pass\n\n\n"
            "class Standalone:\n"
            "    def test_here(self):\n        pass\n",
            encoding="utf-8")

    def _run(self, command):
        return self.mod._lock_verify_commands_runnable({
            "fan_in_manifest": ["fixture01"],
            "governed_index": {"fixture01": {"type": "dev-spec", "acceptance_criteria": [
                {"id": "AC1", "verify": {"method": "automated", "command": command}}]}},
            "shipped_tool_corpus": str(self.corpus),
        })

    _BASE = "python3 -m unittest vault.tools.tests.test_fixture_suite."

    def test_a_resolvable_id_passes(self):
        out = self._run(self._BASE + "Real.test_present")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)

    def test_a_missing_class_refuses(self):
        out = self._run(self._BASE + "Founder.test_present")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("Founder", out.detail)

    def test_a_missing_method_on_a_baseless_class_refuses(self):
        out = self._run(self._BASE + "Standalone.test_absent")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("test_absent", out.detail)

    def test_a_missing_module_refuses(self):
        out = self._run("python3 -m unittest vault.tools.tests.test_no_such_suite.Real.test_present")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)

    def test_an_inherited_member_is_not_a_refusal(self):
        """A TestCase subclass may declare none of the methods it runs, so an
        unresolved name on a class WITH bases is not decidably absent — and this
        gate refuses only what it can decide."""
        out = self._run(self._BASE + "Real.test_inherited_from_somewhere")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)

    def test_prose_after_the_command_is_not_a_test_id(self):
        """Spine B AC5's real command ends "; then on the v1.95 run: ...".
        `v1.95` has a dot and no slash; reading it as an id refused a true row
        in my own first scan of the corpus."""
        out = self._run(self._BASE + "Real.test_present; then on the v1.95 run: see the fixture")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)


class AnIdResolvesWhereTheCommandRuns(ADeclaredTestIdMustResolve):
    """f015d78d8cea (metis-g142, 2026-09-20). The gate resolved every id against the
    STUDIO ROOT and never read the `cd` in front of the command. She ran the v1.100 lock
    check: twenty reported failures, ELEVEN of them false — modules on disk, running green
    as non-author — indistinguishable from the nine true ones beside them.

    Colliding state, and the reason the control matters more than the cure: a checker that
    has simply stopped resolving anything ALSO reports those eleven as fine.
    """

    _CD = "cd vault/tools && python3 -m unittest tests.test_fixture_suite."

    def test_an_id_resolves_under_the_directory_the_command_changes_to(self):
        out = self._run(self._CD + "Real.test_present")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)

    def test_THE_CONTROL_a_module_that_is_really_missing_still_refuses_after_a_cd(self):
        """Her control, verbatim in spirit: "after the cure, the check must STILL report
        the nine". A cure that silences everything has broken the checker in the direction
        that cannot say no."""
        out = self._run("cd vault/tools && python3 -m unittest tests.test_no_such_suite")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("test_no_such_suite", out.detail)

    def test_THE_CONTROL_a_missing_class_still_refuses_after_a_cd(self):
        out = self._run(self._CD + "Founder.test_present")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("Founder", out.detail)

    def test_an_id_written_for_the_root_does_not_resolve_after_a_cd(self):
        """Strict, because it is decidable: `cd vault/tools` and then a root-relative dotted
        id would fail for the person who runs it, so it fails here."""
        out = self._run("cd vault/tools && python3 -m unittest "
                        "vault.tools.tests.test_fixture_suite.Real.test_present")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)

    def test_a_cd_to_a_directory_that_does_not_exist_refuses_by_name(self):
        out = self._run("cd vault/nowhere && python3 -m unittest tests.test_fixture_suite")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("vault/nowhere", out.detail)

    def test_a_cd_that_cannot_be_decided_is_emitted_and_never_guessed(self):
        out = self._run("cd <scratch> && python3 -m unittest tests.test_no_such_suite")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertIn("working directory not decidable", out.detail)
        self.assertTrue(any("cd <scratch>" in s for s in out.evidence["skipped_placeholders"]))

    def test_a_path_is_found_where_the_command_runs(self):
        out = self._run("cd vault/tools && python3 -B tests/test_fixture_suite.py")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)

    def test_THE_CONTROL_a_path_missing_in_both_places_still_refuses_after_a_cd(self):
        out = self._run("cd vault/tools && python3 -B tests/test_absent_suite.py")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("tests/test_absent_suite.py", out.detail)

    def test_prose_after_a_semicolon_no_longer_hides_a_bad_id(self):
        """The parent class's prose test passed for the WRONG reason: the `;` stayed glued
        to the id, the id pattern did not match, zero ids were found, and nothing was
        resolved. With the same prose and a class that does not exist, it must refuse."""
        out = self._run(self._BASE + "Founder.test_present; then on the v1.95 run: see the fixture")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("Founder", out.detail)


class AnAnchoredPatternIsNotAPath(unittest.TestCase):
    """The v1.98 plan-lock refusal (argus-a181, 2026-09-14).

    f015be3da939 AC8's locked command ends `grep -rl 5eb5fd1f . | grep -v
    '^./vault/00-'`. After the quote split the gate judged `^./vault/00-` a
    studio path and refused the plan lock on a file that was never meant to
    exist. A token that BEGINS with ^ is an anchored pattern: skipped, and the
    skip emitted. The known-negatives stop the cure becoming a blanket skip: a
    real missing path beside the pattern must still refuse, and a ^ anywhere but
    the start earns nothing.
    """

    AC8 = ("In the extracted candidate box: resolve every relative Markdown link in "
           "vault/AGENTS.md against the file's own directory and report any that do "
           "not exist; then grep -rl 5eb5fd1f . | grep -v '^./vault/00-'")

    def setUp(self):
        self.mod = _load()
        self.corpus = Path(tempfile.mkdtemp())
        (self.corpus / "vault").mkdir()
        (self.corpus / "vault" / "AGENTS.md").write_text("# guide\n", encoding="utf-8")

    def _run(self, command):
        return self.mod._lock_verify_commands_runnable({
            "fan_in_manifest": ["f015be3da939"],
            "governed_index": {"f015be3da939": {"type": "dev-spec", "acceptance_criteria": [
                {"id": "AC8", "verify": {"method": "automated", "command": command}}]}},
            "shipped_tool_corpus": str(self.corpus),
        })

    def test_the_real_ac8_command_passes_and_the_pattern_skip_is_emitted(self):
        out = self._run(self.AC8)
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertTrue(any("^./vault/00-" in row and "anchored pattern" in row
                            for row in out.evidence.get("skipped_placeholders", [])),
                        "the pattern skip was not emitted: a gate that evaluated "
                        "nothing must not read as a gate that passed")
        self.assertIn("pattern", out.detail)

    def test_a_pattern_does_not_excuse_a_missing_sibling_path(self):
        out = self._run("grep -rl x . | grep -v '^./vault/00-'; "
                        "python3 vault/tools/tests/does_not_exist.py")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("does_not_exist.py", out.detail)

    def test_a_caret_inside_a_path_is_still_judged(self):
        out = self._run("python3 vault/tools/a^b.py")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("vault/tools/a^b.py", out.detail)

    def test_the_real_path_in_the_ac8_command_is_still_LOOKED_AT_and_said(self):
        """RE-DECIDED 2026-09-20 (argus-a189, f015d78d8cea); it was `..._is_still_checked`
        and required a refusal. AC8's first segment is PROSE ("In the extracted candidate
        box: resolve every relative Markdown link in vault/AGENTS.md ..."): it runs no
        program, so `vault/AGENTS.md` is something the sentence is handed. Missing, it is
        SAID. The gate still looks: it is in the emitted list by name."""
        (self.corpus / "vault" / "AGENTS.md").unlink()
        out = self._run(self.AC8)
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertTrue(any("vault/AGENTS.md" in row
                            for row in out.evidence.get("unresolved_arguments", [])))


class AGateChecksWhatACommandRuns(unittest.TestCase):
    """f015d78d8cea, second cure (metis-g142's finding, 2026-09-20; ruled by argus-a189).

    The v1.100 lock check refused the list's AC9, `git check-attr merge --
    vault/lists/example.jsonl`, because that file "does not exist". `git check-attr` takes a
    PATTERN. She ran the criterion verbatim: it prints exactly what its evidence says and
    exits 0. It was the FOURTH true criterion this gate's every-slash-token-must-exist rule
    had refused at a release gate (v1.94 prose, v1.95 a call expression and a placeholder,
    v1.98 a grep pattern), each patched with its own exception.

    THE RULE NOW: judge what a command RUNS, strictly; SAY what it is merely handed.

    THE COLLIDING STATE, named because it is what makes this worth a control: the SAME spec
    had a true red sitting beside the false one. `test_list_first_build.py` really did not
    exist. A cure that simply stopped checking paths would clear both and read as a success.
    """

    def setUp(self):
        self.mod = _load()
        self.corpus = Path(tempfile.mkdtemp())
        (self.corpus / "vault" / "tools" / "tests").mkdir(parents=True)
        (self.corpus / "ok.py").write_text("", encoding="utf-8")

    def _run(self, command):
        return self.mod._lock_verify_commands_runnable({
            "fan_in_manifest": ["f0152f241971"],
            "governed_index": {"f0152f241971": {"type": "dev-spec", "acceptance_criteria": [
                {"id": "AC9", "verify": {"method": "automated", "command": command}}]}},
            "shipped_tool_corpus": str(self.corpus),
        })

    def test_the_real_ac9_passes_and_its_absent_pattern_is_said(self):
        out = self._run("git check-attr merge -- vault/lists/example.jsonl")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertEqual(out.evidence.get("unresolved_arguments"),
                         ["f0152f241971 AC9 vault/lists/example.jsonl"])
        self.assertIn("SAID and not refused", out.detail)

    def test_THE_CONTROL_the_true_red_beside_it_still_refuses(self):
        """The list's AC1, as it stood that night: a suite nobody had written yet."""
        out = self._run("python3 -B vault/tools/tests/test_list_first_build.py ListMint")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("runs vault/tools/tests/test_list_first_build.py", out.detail)

    def test_THE_CONTROL_written_the_suite_the_same_line_passes(self):
        (self.corpus / "vault" / "tools" / "tests" / "test_list_first_build.py").write_text(
            "", encoding="utf-8")
        out = self._run("python3 -B vault/tools/tests/test_list_first_build.py ListMint")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)

    def test_a_program_named_without_a_slash_is_still_a_program(self):
        """The old rule never looked at `python3 tool.py`: no slash, no check."""
        out = self._run("python3 nowhere.py")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("runs nowhere.py", out.detail)

    def test_a_wrapper_does_not_hide_the_program(self):
        for command in ("env -u GIT_DIR python3 missing/x.py",
                        "PYTHONPATH=vault/tools python3 missing/x.py",
                        "python3 -X dev -W error missing/x.py"):
            with self.subTest(command=command):
                out = self._run(command)
                self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
                self.assertIn("runs missing/x.py", out.detail)

    def test_each_side_of_a_pipe_is_its_own_command(self):
        out = self._run("python3 ok.py | python3 missing/y.py")
        self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
        self.assertIn("runs missing/y.py", out.detail)
        self.assertNotIn("runs ok.py", out.detail)

    def test_a_shell_script_is_a_program_and_inline_shell_is_not(self):
        refused = self._run("bash scripts/missing.sh")
        self.assertEqual(refused.verdict, self.mod.VERDICT_REFUSED, refused.detail)
        said = self._run('bash -c "ls missing/dir"')
        self.assertEqual(said.verdict, self.mod.VERDICT_PASS, said.detail)
        self.assertEqual(said.evidence.get("unresolved_arguments"),
                         ["f0152f241971 AC9 missing/dir"])

    def test_a_test_runner_RUNS_the_file_it_is_handed(self):
        """THE HOLE IN THIS RULE'S FIRST CUT, found within two hours by a kept test on a branch
        that had really deleted a suite: `python3 -m pytest -q tests/test_x.py` names no
        program after `python3`, so the path was only SAID. But the path IS what runs, and
        pytest handed a missing file reports "no tests ran": a criterion passing on nothing.
        The real line is 5b608d28 AC6's, a done spec whose suite went with its subject:
        test_release_runner_cold_v192.py. Use a synthetic absence now, preserving
        that history without an executable input tied to the removed product file.
        This checks path interpretation, not execution of the test body."""
        relative = "vault/tools/tests/test_synthetic_runner_subject.py"
        subject = self.corpus / relative
        for command in (f"python3 -m pytest -q {relative}",
                        f"python3 -m unittest {relative}",
                        f"python3 -B -m pytest -q {relative}"):
            with self.subTest(command=command):
                self.assertFalse(subject.exists())
                out = self._run(command)
                self.assertEqual(out.verdict, self.mod.VERDICT_REFUSED, out.detail)
                self.assertIn(f"runs {relative}", out.detail)
                subject.write_text("", encoding="utf-8")
                try:
                    present = self._run(command)
                    self.assertEqual(present.verdict, self.mod.VERDICT_PASS, present.detail)
                finally:
                    subject.unlink()

    def test_THE_CONTROL_a_runner_handed_a_file_that_exists_passes(self):
        (self.corpus / "vault" / "tools" / "tests" / "test_here.py").write_text("", encoding="utf-8")
        out = self._run("python3 -m pytest -q vault/tools/tests/test_here.py")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)

    def test_THE_CONTROL_another_module_does_not_run_its_paths(self):
        """Only the two test runners. `python3 -m json.tool out/report.py` writes or reads
        what it is handed; a missing one is still only said."""
        out = self._run("python3 -m json.tool out/report.py")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertEqual(out.evidence.get("unresolved_arguments"),
                         ["f0152f241971 AC9 out/report.py"])

    def test_an_argument_that_exists_is_not_reported_at_all(self):
        (self.corpus / "vault" / "lists").mkdir()
        (self.corpus / "vault" / "lists" / "example.jsonl").write_text("", encoding="utf-8")
        out = self._run("git check-attr merge -- vault/lists/example.jsonl")
        self.assertEqual(out.verdict, self.mod.VERDICT_PASS, out.detail)
        self.assertFalse(out.evidence.get("unresolved_arguments"))


if __name__ == "__main__":
    # Define every class before discovery, including the runner-path controls.
    unittest.main()
