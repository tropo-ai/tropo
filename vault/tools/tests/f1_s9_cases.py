#!/usr/bin/env python3
"""F1 §4 (f01534a55e2b) AC4 — the requirements view and the no-seal preflight.

A MIXIN, not a TestCase. `test_release_claims_f1.py` wires it as::

    class PreflightContract(PreflightContractCases, unittest.TestCase):
        pass

so the contract's own verify command selects it by the name the AC names::

    python3 -B vault/tools/tests/test_release_claims_f1.py PreflightContract -v

WHAT EACH TEST DRIVES. Every one of these runs production code and reads the
world back afterwards. The preflight tests invoke `tropo-build-release.py
--preflight` AS A SUBPROCESS against a fixture Studio and then read the
fixture's filesystem, its run journal and the preflight's own summary file; the
table tests render through `tropo-release-preflight.py:render_requirements_table`
against the live registry; the registration tests call
`GateRegistry.register`. There is no assertion here about a string in a source
file except the two STRUCTURAL tests, which are structural on purpose (§4's
"do not maintain a second handwritten guard list" and the candidate-box tool's
"the build sequence lives in two places" are both properties of the code's
shape, and a behavioural test cannot see a third copy forming).

THE FIXTURE STUDIO. `.tropo/` and `vault/tools/` are copied from this Studio so
that the fixture's own copy of the build tool resolves its Studio root TO THE
FIXTURE — which is how a subprocess judges a tree that is not this one without
any test-only flag on the production CLI. The covenant floor test is stubbed
(the real one takes a minute and is not this AC's subject); nothing else is.

WHAT THE FIXTURE CANNOT DO, stated rather than hidden: `emit_box` needs the
ship-artifact capsule and a governed index, which a tools-only fixture does not
have, so the scratch assembly does not complete there and the candidate gates
report as named untested rows. That is the honest result and the tests assert
it BY NAME — a preflight that reported green on a tree it could not assemble
would be the exact "skipped-green" §4 forbids. The assembly's happy path is
proven against the real tree by the driver's own run, recorded in the S9 build
report; making a fixture assemble would mean copying the whole Studio and
spending ~75s per invocation.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
STUDIO_ROOT = _HERE.parents[2]
TOOLS = STUDIO_ROOT / "vault" / "tools"
for _p in (str(TOOLS), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import git_env  # noqa: E402  (contained git for the dirty-state fixture)
from lib import release_gates  # noqa: E402


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


PREFLIGHT = _load("f1_s9_preflight", "tropo-release-preflight.py")
BUILD_TOOL_SRC = (TOOLS / "tropo-build-release.py").read_text(encoding="utf-8")
CANDIDATE_BOX_SRC = (TOOLS / "tropo-build-candidate-box.py").read_text(encoding="utf-8")

#: The three plants, from three different guards, that AC2 of the older task
#: (f0158b5e17e0) names: "On a fixture tree with three planted violations from
#: three different guards, one `--preflight` run reports all three." Same three
#: the existing guard-registry suite plants, so the two suites cannot drift
#: about what a planted tree looks like.
PLANTED_GATES = ("build-no-absolute-paths", "build-overwrite-guard",
                 "ship-python-floor")

_CLEAN_PROBE = (
    '#!/usr/bin/env python3\n"""---\nuid: deadbeef\ntype: tool\nstatus: active\n'
    'extraction_scope: ship\n---\n"""\n'
    "from __future__ import annotations\n\n\ndef probe(v: str | None = None):\n"
    "    return v\n")
_DIRTY_PROBE = (
    '#!/usr/bin/env python3\n"""---\nuid: deadbeef\ntype: tool\nstatus: active\n'
    'extraction_scope: ship\n---\n"""\n'
    "\n\ndef probe(v: str | None = None):\n    return v\n")

#: A floor-test stub. The real covenant gauntlet runs the update path twice and
#: costs about a minute; this AC is not about it, and a fixture that silently
#: OMITTED it would make build-covenant-floor refuse for a fixture reason and
#: pollute every failure count below.
_FLOOR_STUB = ("#!/usr/bin/env python3\nimport sys\n"
               "print('floor stub PASS')\nsys.exit(0)\n")

_ACTIVATION_UID = "f015aaaa1111"
_RUN_UID = "f015bbbb2222"
_PLAN_UID = "f015cccc3333"
_ROOT_UID = "f015dddd4444"
_RUN_FOLDER = "vault/pipeline-runs/release-pipeline-fixture-s9"


class PreflightContractCases:
    """F1 §4 AC4. Mixed into a unittest.TestCase by test_release_claims_f1.py."""

    # ---------------------------------------------------------------- fixture
    def _fixture_studio(self, *, planted: bool = False, with_run: bool = False):
        """A throwaway Studio whose own copy of the build tool judges it.

        Returns (studio_root, dev_home). The dev home is separate from the
        Studio so RELEASES_DIR and the preflight scratch are both observable
        and neither can hide inside the tree.
        """
        tmp = Path(tempfile.mkdtemp(prefix="f1-s9-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        studio = tmp / "studio"
        dev_home = tmp / "dev-home"
        dev_home.mkdir(parents=True)
        (studio / "vault").mkdir(parents=True)
        shutil.copytree(STUDIO_ROOT / ".tropo", studio / ".tropo", symlinks=True)
        shutil.copytree(TOOLS, studio / "vault" / "tools", symlinks=True,
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (studio / "vault" / "tools" / "tests").mkdir(parents=True)
        (studio / "vault" / "tools" / "tests" / "test_clean_update_floor.py").write_text(
            _FLOOR_STUB, encoding="utf-8")
        (studio / ".tropo" / "version.md").write_text(
            "---\nversion: 9.9.8\n---\n", encoding="utf-8")
        (studio / "vault" / "tools" / "tropo-probe.py").write_text(
            _CLEAN_PROBE, encoding="utf-8")
        if planted:
            self._plant_three(studio, dev_home)
        if with_run:
            self._plant_release_run(studio)
        return studio, dev_home

    def _plant_three(self, studio: Path, dev_home: Path):
        """Three violations, three different guards, one run must name all three."""
        # (a) a stale unstamped testing dir under RELEASES_DIR -> overwrite guard
        (dev_home / "tropo-releases" / "v9.9.9" / "testing"
         / "tropo-os-v9.9.9").mkdir(parents=True, exist_ok=True)
        # (b) a machine path in a shipped file -> absolute-paths scan. Assembled
        # at runtime so THIS file does not itself carry the literal.
        (studio / "vault" / "tools" / "tests" / "fixture_paths.py").write_text(
            "ROOT = '/" + "Users/somebody/git/tropo-studios/argo-os'\n", encoding="utf-8")
        # (c) a PEP-604 annotation with no postponed annotations -> python floor
        (studio / "vault" / "tools" / "tropo-probe.py").write_text(
            _DIRTY_PROBE, encoding="utf-8")

    def _cure_three(self, studio: Path, dev_home: Path):
        stale = dev_home / "tropo-releases" / "v9.9.9"
        if stale.exists():
            shutil.rmtree(stale)
        fixture = studio / "vault" / "tools" / "tests" / "fixture_paths.py"
        if fixture.exists():
            fixture.unlink()
        (studio / "vault" / "tools" / "tropo-probe.py").write_text(
            _CLEAN_PROBE, encoding="utf-8")

    def _plant_release_run(self, studio: Path):
        """A real activation -> run -> plan chain the production resolver accepts.

        Not a stub of `_release_run_identity`: `release_package.resolve_release_run`
        walks activation, run, pipeline identity, snapshot and plan, and the
        summary row this AC asserts is only reachable when that walk succeeds.
        Faking the resolver would have tested the writer against a run that
        could not exist.
        """
        files = studio / "vault" / "files"
        files.mkdir(parents=True, exist_ok=True)
        (files / f"{_ACTIVATION_UID}.md").write_text(
            "---\nuid: %s\ntype: activation\npipeline_run_uid: %s\n"
            "activation_root_uid: %s\n---\n\n# fixture activation\n"
            % (_ACTIVATION_UID, _RUN_UID, _ROOT_UID), encoding="utf-8")
        (files / f"{_RUN_UID}.md").write_text(
            "---\nuid: %s\ntype: pipeline-run\nactivation: %s\npipeline: 634913c2\n"
            "release_plan_uid: %s\nrun_folder: %s\n---\n\n# fixture run\n"
            % (_RUN_UID, _ACTIVATION_UID, _PLAN_UID, _RUN_FOLDER), encoding="utf-8")
        (files / f"{_PLAN_UID}.md").write_text(
            "---\nuid: %s\ntype: release-plan\nstatus: locked\n"
            "release_activation_uid: %s\nfan_in_digest: %s\n---\n\n# fixture plan\n"
            % (_PLAN_UID, _ACTIVATION_UID, "d" * 64), encoding="utf-8")
        run_dir = studio / _RUN_FOLDER
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "declaration-snapshot.json").write_text(
            json.dumps({"fixture": True}) + "\n", encoding="utf-8")
        # A pre-existing journal row, so "the real run's step status unchanged"
        # is a thing this test can read back rather than assume.
        (run_dir / "run.jsonl").write_text(
            json.dumps({"event": "tropo.release.step_status",
                        "data": {"step_uid": "8654900a", "status": "pending"}}) + "\n",
            encoding="utf-8")
        return run_dir

    def _preflight(self, studio: Path, dev_home: Path, *args):
        """Run the REAL entry point as a subprocess. Returns CompletedProcess."""
        env = dict(os.environ)
        env["TROPO_DEV_HOME"] = str(dev_home)
        env.pop("PYTHONPATH", None)
        return subprocess.run(
            [sys.executable, "-B",
             str(studio / "vault" / "tools" / "tropo-build-release.py"),
             "--preflight", *args],
            cwd=str(studio), env=env, capture_output=True, text=True, timeout=900)

    def _summary(self, dev_home: Path) -> dict:
        """The summary the preflight wrote, read back off disk."""
        found = sorted((dev_home / "tropo-preflight-scratch").rglob(
            "preflight-summary.json"))
        self.assertTrue(found, "the preflight wrote no summary under the scratch home")
        return json.loads(found[-1].read_text(encoding="utf-8"))

    @staticmethod
    def _tree_digest(root: Path) -> str:
        parts = []
        for path in sorted(root.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            if "__pycache__" in path.parts or path.name.endswith(".pyc"):
                continue
            parts.append("%s\0%s" % (path.relative_to(root).as_posix(),
                                     hashlib.sha256(path.read_bytes()).hexdigest()))
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()

    # ------------------------------------------------- 1. collect-all, by id
    def test_three_planted_violations_are_all_reported_in_one_run(self):
        """§4's compiler-loop clause: every failure, one run, each by gate id.

        v1.94 met six of these one at a time, each costing a build plus a fix
        session, because the build stops at the first failing guard. The
        mutation control for this test is the early-stop: break out of the
        phase loop after the first bad outcome and this count goes 3 -> 1.
        """
        studio, dev_home = self._fixture_studio(planted=True)
        proc = self._preflight(studio, dev_home, "--target", "9.9.9")
        self.assertNotEqual(proc.returncode, 0, proc.stdout[-3000:])
        summary = self._summary(dev_home)
        failed_ids = {row["gate_id"] for row in summary["failures"]}
        for gate_id in PLANTED_GATES:
            self.assertIn(gate_id, failed_ids,
                          "one run did not report %s: %s" % (gate_id, sorted(failed_ids)))
        self.assertEqual(len(PLANTED_GATES),
                         len(failed_ids & set(PLANTED_GATES)),
                         "the run reported %d of %d planted violations — a preflight "
                         "that stops at the first is the loop this mode exists to end"
                         % (len(failed_ids & set(PLANTED_GATES)), len(PLANTED_GATES)))
        # Every failure carries its cure on stdout, so the driver never has to
        # read this file to learn what to do next.
        for gate_id in PLANTED_GATES:
            self.assertIn(gate_id, proc.stdout)
        self.assertIn("cure:", proc.stdout)

    # --------------------------------------------- 2. seals nothing, at all
    def test_a_clean_fixture_seals_nothing_and_advances_no_release_step(self):
        """Zero failures, and the whole world unchanged except the scratch dir."""
        studio, dev_home = self._fixture_studio(planted=True, with_run=True)
        self._cure_three(studio, dev_home)
        releases_dir = dev_home / "tropo-releases"
        before = self._tree_digest(studio)
        run_dir = studio / _RUN_FOLDER
        run_before = (run_dir / "run.jsonl").read_text(encoding="utf-8")

        proc = self._preflight(studio, dev_home, "--target", "9.9.9")
        summary = self._summary(dev_home)

        # zero FAILURES (refusals and operational errors), which is what "clean"
        # means for a tree: the untested rows below are a separate fact and are
        # asserted as such rather than folded into this one.
        self.assertEqual(summary["failures"], [],
                         "a cured fixture still reported failures: %s" % summary["failures"])
        # nothing under the release output location
        self.assertFalse(
            releases_dir.exists() and any(releases_dir.rglob("*")),
            "the preflight wrote under RELEASES_DIR: %s"
            % (sorted(p.name for p in releases_dir.rglob("*"))
               if releases_dir.exists() else None))
        #: The no-seal claim as MEASURED data. These were four hardcoded
        #: `False` literals under a comment calling them "data a reader can
        #: check rather than a promise", which made these assertions true of
        #: any code whatsoever — a field that cannot be wrong is not evidence
        #: (S9-5). They are now two observed deltas over this invocation.
        self.assertEqual(
            summary["releases_dir_entries_added"], [],
            "the preflight added entries under the release output directory")
        self.assertNotIn("sealed", summary,
                         "the unmeasurable constants must be gone, not renamed")
        self.assertNotIn("package_digest_computed", summary)
        self.assertEqual([], sorted(str(p) for p in dev_home.rglob("*.zip")))
        # …and checked against the world, not only the claim
        self.assertEqual(before, self._tree_digest(studio),
                         "the preflight modified the source tree")
        self.assertEqual(run_before, (run_dir / "run.jsonl").read_text(encoding="utf-8"),
                         "the preflight changed the real run's journal")
        journal = [json.loads(line) for line in run_before.splitlines() if line.strip()]
        self.assertEqual([row["event"] for row in journal],
                         ["tropo.release.step_status"])
        self.assertEqual(journal[0]["data"]["status"], "pending",
                         "the real run's step status moved")
        # the scratch directory exists and is OUTSIDE the release output location
        scratch = Path(summary["scratch_dir"])
        self.assertTrue(scratch.is_dir(), scratch)
        self.assertTrue(summary["scratch_outside_releases_dir"])
        with self.assertRaises(ValueError):
            scratch.resolve().relative_to(releases_dir.resolve())
        # the source label is resolved through tropo_roots and PRINTED
        self.assertEqual(summary["dev_home_source"], "env")
        self.assertIn("source: env", proc.stdout)
        #: The origin is the PATH, printed and recorded, not an unmeasured
        #: category. This asserted "the development working tree, not a
        #: customer directory" until 2026-09-12 — a sentence nothing measured,
        #: in a tool that ships. An installed Studio would have printed it
        #: while running development-tree guards over a customer's files.
        self.assertIn("(the extraction origin)", proc.stdout)
        self.assertEqual(summary["extraction_origin"], str(studio))
        self.assertNotIn("development working tree", proc.stdout)

    def test_the_preflight_appends_only_its_own_summary_to_a_reachable_journal(self):
        """S9-1 — the seal claim was vacuous by construction, not merely untested.

        The case above asserts the run journal is unchanged, but invokes the
        preflight with NO --activation-uid. `_release_run_identity(None)` then
        returns Nones and the entire `if run_folder is not None:` write path is
        disabled, so the assertion held over a path that never ran. A planted
        `step_status: done` and a planted `package_frozen` written into the real
        run journal passed all twenty AC4 tests.

        This is the same fixture WITH the activation, so the write path is live,
        and it asserts on the event-name multiset rather than on a byte digest:
        the mode is SUPPOSED to append its own preflight_completed row, and a
        digest comparison could only be satisfied by it writing nothing at all.
        """
        studio, dev_home = self._fixture_studio(planted=True, with_run=True)
        self._cure_three(studio, dev_home)
        journal = studio / _RUN_FOLDER / "run.jsonl"

        def _events():
            rows = []
            for line in journal.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                rows.append(str(json.loads(line).get("event") or ""))
            return rows

        before = _events()
        before_steps = [line for line in
                        journal.read_text(encoding="utf-8").splitlines()
                        if "step_status" in line]

        self._preflight(studio, dev_home, "--target", "9.9.9",
                        "--activation-uid", _ACTIVATION_UID)

        after = _events()
        self.assertGreater(
            len(after), len(before),
            "precondition: with an activation the write path must be LIVE — "
            "if this is equal, the run was unreachable and the case is vacuous "
            "again")

        added = list(after)
        for event in before:
            added.remove(event)
        self.assertEqual(
            added, ["tropo.release.preflight_completed"],
            "the preflight appends its own summary row and nothing else; got %r"
            % (added,))

        for forbidden in ("tropo.release.package_frozen",
                          "tropo.release.candidate_built",
                          "tropo.release.step_status"):
            self.assertEqual(
                after.count(forbidden), before.count(forbidden),
                "the preflight seals nothing and advances no step: %s appeared"
                % forbidden)

        self.assertEqual(
            [line for line in journal.read_text(encoding="utf-8").splitlines()
             if "step_status" in line],
            before_steps,
            "the pre-existing step_status rows must be byte-identical")

    def test_a_failed_journal_write_reaches_the_verdict_the_operator_reads(self):
        """S9-9 — the verdict was decided, printed and FILED before the writer ran.

        `green` was computed, "GREEN" printed and preflight-summary.json written
        claiming it, and only THEN did the run-journal append happen — whose
        except-branch set `green = False` far too late to affect either the line
        the operator read or the file on disk. Under that ordering a failed
        journal write could not appear in the summary file at all.

        The journal is made unappendable by replacing run.jsonl with a
        DIRECTORY of that name: a permission bit would not stop a root-owned
        container, and a test that silently fails to break the thing it is
        breaking is the vacuous shape this whole step is about.
        """
        studio, dev_home = self._fixture_studio(planted=False, with_run=True)
        journal = studio / _RUN_FOLDER / "run.jsonl"
        journal.unlink()
        journal.mkdir()
        self.assertTrue(journal.is_dir(), "the plant must actually block the append")

        proc = self._preflight(studio, dev_home, "--target", "9.9.9",
                               "--activation-uid", _ACTIVATION_UID)
        summary = self._summary(dev_home)

        self.assertFalse(summary["green"])
        self.assertIsNotNone(summary["journal_note"],
                             "a failed journal write must reach the FILE, which "
                             "the old ordering wrote before even attempting it")
        self.assertIn("could not be recorded", summary["journal_note"])
        self.assertIn("could not be recorded", " ".join(summary["not_green_because"]),
                      "and it must be one of the reasons, not a footnote")
        self.assertNotIn("✓ GREEN", proc.stdout,
                         "the printed verdict must never claim a green it retracts")
        self.assertIn("could not be recorded", proc.stdout + proc.stderr)

    def test_the_no_seal_claim_is_two_measured_deltas(self):
        """S9-5 — the four constants could not be wrong, so they proved nothing.

        `sealed`, `uploaded`, `package_digest_computed` and
        `advanced_release_step` were the literals False, under a comment calling
        them "data a reader can check rather than a promise". Every test reading
        them was true of any program. They are replaced by two OBSERVED deltas,
        and this asserts they are observations: the journal delta contains the
        row this very run appended.
        """
        studio, dev_home = self._fixture_studio(planted=False, with_run=True)
        self._preflight(studio, dev_home, "--target", "9.9.9",
                        "--activation-uid", _ACTIVATION_UID)
        summary = self._summary(dev_home)

        self.assertEqual(summary["releases_dir_entries_added"], [])
        #: Empty is the CORRECT value, not a weak one: the field measures what
        #: the preflight appended BESIDES its own summary row, which is
        #: necessarily composed before it can be appended. A seal, a
        #: candidate_built or a step advance would appear here. That the
        #: summary row itself lands is asserted by
        #: test_the_preflight_appends_only_its_own_summary_to_a_reachable_journal,
        #: which reads the journal after the process exits.
        self.assertEqual(summary["run_journal_events_appended_before_summary"], [],
                         "the preflight appended something besides its summary")

        #: Unobservable is None, never [] — [] would read as a measurement
        #: saying "nothing was appended", which is a different claim.
        studio2, dev_home2 = self._fixture_studio(planted=False, with_run=False)
        self._preflight(studio2, dev_home2, "--target", "9.9.9")
        unreachable = self._summary(dev_home2)
        self.assertIsNone(unreachable["run_journal_events_appended_before_summary"])

    def test_a_gate_at_a_phase_this_mode_never_runs_is_still_reported(self):
        """S9-6 — invisible is indistinguishable from passed.

        The scratch preflight runs lock-static and candidate. A gate whose
        first_evaluable_phase is neither was never scheduled, never reported,
        never counted, and so never blocked GREEN.

        THE HOLE IS LATENT, AND THAT IS WHY THIS IS SHAPED THIS WAY. Measured:
        all 24 registered gates sit at lock-static (11) or candidate (13), so
        `unreached_gates(['lock-static','candidate'])` is [] today and an
        end-to-end fixture run CANNOT distinguish the fix from its absence — I
        checked, by deleting the loop and watching this suite stay green. The
        hole opens the day someone registers the first pre-freeze gate. So the
        registry half is proven behaviourally with a planted gate, and the
        wiring half structurally, for the same reason this file already carries
        two other structural tests: a behavioural test cannot see a caller that
        is no longer there.
        """
        registry = PREFLIGHT.build_registry()
        phases_run = ("lock-static", "candidate")
        self.assertEqual(
            [g.gate_id for g in registry.unreached_gates(phases_run)], [],
            "precondition: no gate sits off-phase today, so the end-to-end "
            "arm below would be vacuous")

        # the registry half, with a gate planted at a phase this mode never runs
        #: The phase is DERIVED from required_inputs, never asserted — a gate
        #: cannot choose its own boundary. `runtime_receipt` first exists at
        #: pre-freeze, so this gate genuinely sits past both phases this mode
        #: runs.
        planted = release_gates.Gate(
            gate_id="probe-pre-freeze-only",
            refusal_class="priced",
            required_inputs=("runtime_receipt",),
            verifier=lambda context: release_gates.GateOutcome(
                "probe-pre-freeze-only", release_gates.VERDICT_PASS),
            harm="a planted probe; it exists only inside this test",
            result_meaning="never evaluated by the scratch preflight",
            cure="none — remove the plant",
        )
        self.assertEqual(planted.first_evaluable_phase, "pre-freeze",
                         "the plant must genuinely sit off-phase")
        registry.register(planted)
        self.assertIn(
            "probe-pre-freeze-only",
            [g.gate_id for g in registry.unreached_gates(phases_run)],
            "the registry must name a gate no executed phase would invoke")

        # the wiring half: the mode must ASK that question
        import ast
        tree = ast.parse(BUILD_TOOL_SRC)
        func = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.FunctionDef)
                    and n.name == "run_scratch_preflight")
        asks = [n for n in ast.walk(func)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "unreached_gates"]
        self.assertTrue(
            asks,
            "run_scratch_preflight must ask registry.unreached_gates; without "
            "it a gate registered at a later phase is silently absent from the "
            "report and cannot block GREEN")

    def test_clean_is_scoped_to_git_and_the_index_is_measured_separately(self):
        """S9-8 — the largest input to the assembly is gitignored.

        `vault/00-index.jsonl` is per-machine and not tracked, so git can call
        the tree clean while the assembly reads an index the commit says
        nothing about. The word "clean" now carries its scope, and the index
        gets its own measured identity rather than being implied by the commit.
        """
        studio, dev_home = self._fixture_studio(planted=False, with_run=True)
        proc = self._preflight(studio, dev_home, "--target", "9.9.9",
                               "--activation-uid", _ACTIVATION_UID)
        summary = self._summary(dev_home)

        self.assertIn("vault_index_sha256", summary,
                      "the index needs its own measured identity")
        self.assertIn("vault index:", proc.stdout,
                      "and the operator must be told it, not left to infer it")
        if "tree state:    clean" in proc.stdout:
            self.assertIn("(git-tracked paths only)", proc.stdout,
                          "an unqualified 'clean' claims more than git knows")

        #: The fixture has no governed index, so ABSENT is the honest reading
        #: and the summary must say None rather than a digest of nothing.
        index_path = studio / "vault" / "00-index.jsonl"
        if not index_path.exists():
            self.assertIsNone(summary["vault_index_sha256"])
            self.assertIn("ABSENT", proc.stdout)

    def test_a_registration_error_is_the_tools_own_misuse_class(self):
        """S9-11 — it escaped --requirements as a bare traceback.

        Registration refuses through ReleaseGateError: a roster row missing its
        facts, a fact for a gate no roster names, a duplicate id. The tool has
        an exit class for exactly that and the execution path already used it;
        the registry line did not, so an operator running --requirements after
        adding a roster row got a stack trace instead of the named cure.
        """
        import contextlib
        import io

        original = PREFLIGHT.PRE_OUTWARD_FIRE_GATE_FACTS
        PREFLIGHT.PRE_OUTWARD_FIRE_GATE_FACTS = dict(
            original, **{"gate-no-roster-names-this": {
                "harm": "x", "result_meaning": "y", "cure": "z"}})
        self.addCleanup(
            setattr, PREFLIGHT, "PRE_OUTWARD_FIRE_GATE_FACTS", original)

        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = PREFLIGHT.main(["--requirements"])
        self.assertEqual(code, PREFLIGHT.EXIT_MISUSE,
                         "a registration error is misuse, not a crash")
        self.assertIn("[MISUSE]", err.getvalue())
        self.assertIn("gate-no-roster-names-this", err.getvalue())

    def test_missing_phase_is_the_misuse_exit_and_says_so(self):
        """S9-15 — --phase stopped being argparse-required and nothing covered it.

        The misuse exit moved from argparse's 2 to the tool's own 4 when
        --requirements made --phase optional. The new branch is correct and was
        untested; this pins it so the code cannot drift back.
        """
        import contextlib
        import io

        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = PREFLIGHT.main([])
        self.assertEqual(code, PREFLIGHT.EXIT_MISUSE)
        self.assertIn("[MISUSE]", err.getvalue())
        self.assertIn("--phase", err.getvalue())

    def test_the_preflight_assembly_forces_dry_run_off_like_its_sibling(self):
        """S9-10 — load_builder establishes two invariants; this path kept one.

        The assembler's own loader arms the ship-verdict resolver AND sets
        DRY_RUN False. `_preflight_assemble` armed the resolver and dropped the
        other half, so `--preflight --dry-run` would assemble with copy_file in
        dry-run and then judge the empty box. Structural, because the defect is
        the ABSENCE of a statement and a behavioural test cannot see a line
        that is not there.
        """
        import ast
        tree = ast.parse(BUILD_TOOL_SRC)
        func = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.FunctionDef)
                    and n.name == "_preflight_assemble")
        forced = [n for n in ast.walk(func)
                  if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == "DRY_RUN"
                          for t in n.targets)
                  and isinstance(n.value, ast.Constant)
                  and n.value.value is False]
        self.assertTrue(
            forced,
            "_preflight_assemble must force DRY_RUN False, as load_builder "
            "does before calling the same assembler")
        self.assertTrue(
            [n for n in ast.walk(func) if isinstance(n, ast.Global)
             and "DRY_RUN" in n.names],
            "and it must be the module global, not a local shadow")

    def test_a_scratch_inside_the_source_tree_is_refused(self):
        """S9-13 — the refusal guarded one boundary and never the worse one.

        A scratch inside the release output location was refused. A scratch
        inside the STUDIO BEING JUDGED was not — and that is the worse case,
        because the mode then writes into the very tree its guards are
        scanning. `dev_home` resolves from an env var or a declaration, so
        pointing it inside the Studio is a configuration, not a contrivance.

        Driven through the real CLI with TROPO_DEV_HOME inside the fixture
        Studio, and asserts the refusal names which boundary was crossed.
        """
        studio, _dev_home = self._fixture_studio(planted=False, with_run=True)
        inside = studio / "nested-dev-home"
        inside.mkdir(parents=True, exist_ok=True)

        proc = self._preflight(studio, inside, "--target", "9.9.9")
        self.assertNotEqual(proc.returncode, 0,
                            "a scratch inside the judged tree must refuse")
        message = proc.stdout + proc.stderr
        self.assertIn("PREFLIGHT REFUSED", message)
        self.assertIn("source tree it is judging", message,
                      "the refusal must name WHICH boundary was crossed")

    def test_the_summary_states_both_readings_of_the_same_rows(self):
        """S9-12 — two accept-sets over one set of rows, and only one was shown.

        This mode is STRICT: a skipped-inputs-absent row is a named untested row
        and not green. The release runner's require_clean_lock_static accepts
        pass OR skipped at lock-static, honestly, because the box does not exist
        at that phase. Both are correct and they answer different questions — so
        a NOT GREEN preflight can still satisfy the gate the runner applies, and
        an operator reading "NOT GREEN" had no way to tell.

        Neither accept-set moved; making them agree would be the duplicate gate
        the contract forbids. The runner's own predicate is asked and its answer
        recorded, so the summary states both.
        """
        studio, dev_home = self._fixture_studio(planted=False, with_run=True)
        self._preflight(studio, dev_home, "--target", "9.9.9",
                        "--activation-uid", _ACTIVATION_UID)
        summary = self._summary(dev_home)

        self.assertIn("runner_would_accept_lock_static", summary,
                      "the runner's reading of the same rows must be recorded")
        self.assertIn("runner_lock_static_message", summary)
        self.assertIn(summary["runner_would_accept_lock_static"],
                      (True, False, None))
        if summary["runner_would_accept_lock_static"] is False:
            self.assertTrue(summary["runner_lock_static_message"],
                            "a refusal must carry the runner's own reason")

    def test_the_box_delta_is_declared_once_and_disclosed(self):
        """S9-7 — the seam's docstring asserted an equality no code establishes.

        emit_box said "the same emitters, in the same order, as a real build",
        unqualified. It is not: the build sequence lives in two hand-maintained
        places, and the preflight lane legitimately omits several. Most of that
        delta must stay open — the point is that it is STATED, in one home, so a
        future emitter added to the release path alone cannot enlarge it
        silently, and a driver reading a PASS knows the box is staler than what
        a real build produces.
        """
        assembler = _load("f1_s9_box", "tropo-build-candidate-box.py")
        declared = assembler.RELEASE_ONLY_STEPS
        content = assembler.CONTENT_AFFECTING_RELEASE_ONLY_STEPS
        self.assertTrue(declared, "the delta must be declared, not implied")
        self.assertTrue(set(content).issubset(set(declared)),
                        "the content-affecting subset must be part of the delta")
        #: The SUMMARY LINE is the claim a reader takes away, and the body is
        #: free to quote the old wording while explaining it — which it does.
        summary_line = (assembler.emit_box.__doc__ or "").strip().splitlines()[0]
        self.assertNotIn("the same emitters, in the same order, as a real build",
                         summary_line,
                         "the unqualified equality claim must be gone")
        self.assertIn("RELEASE_ONLY_STEPS", assembler.emit_box.__doc__ or "")

        #: ONE home: the build tool must READ the constant, never restate it.
        self.assertNotIn("CONTENT_AFFECTING_RELEASE_ONLY_STEPS = ",
                         BUILD_TOOL_SRC,
                         "the delta must not be copied into a second place")
        self.assertIn("CONTENT_AFFECTING_RELEASE_ONLY_STEPS", BUILD_TOOL_SRC,
                      "and the preflight must disclose it")

        studio, dev_home = self._fixture_studio(planted=False, with_run=True)
        proc = self._preflight(studio, dev_home, "--target", "9.9.9")
        self.assertIn("candidate-lane box, not the release box", proc.stdout)
        for name in content:
            self.assertIn(name, proc.stdout,
                          "each content-affecting release-only step is named")

    def test_every_registered_gate_has_a_row_in_the_preflight_report(self):
        """The end-to-end half that IS observable today: no gate is missing."""
        studio, dev_home = self._fixture_studio(planted=False, with_run=True)
        self._preflight(studio, dev_home, "--target", "9.9.9",
                        "--activation-uid", _ACTIVATION_UID)
        summary = self._summary(dev_home)
        reported = {row["gate_id"] for row in summary["gates"]}
        registered = {g.gate_id for g in PREFLIGHT.build_registry().all_gates()}
        missing = sorted(registered - reported)
        self.assertEqual(
            missing, [],
            "registered gate(s) absent from the report entirely: %s — a gate "
            "nothing reports cannot block GREEN" % missing)

    # ------------------------------- 3. a gate that can only skip is untested
    def test_a_gate_that_can_only_skip_is_a_named_untested_row_and_not_green(self):
        """§4: "Missing inputs produce named untested rows and a non-green
        preflight, not skipped-green."

        The input removed is `pipeline_run`: with no --activation-uid the
        activation-key gate cannot reach an answer. Both arms run, so the test
        proves the gate CAN speak when fed and is named when it cannot.
        Mutation control: treat SKIPPED as green in run_scratch_preflight and
        the `green is False` assertion flips.
        """
        studio, dev_home = self._fixture_studio(with_run=True)
        # input present: the gate is judged (this fixture has no minted key)
        fed = self._preflight(studio, dev_home, "--target", "9.9.9",
                              "--activation-uid", _ACTIVATION_UID)
        fed_summary = self._summary(dev_home)
        judged = {row["gate_id"] for row in fed_summary["failures"]}
        self.assertIn("build-activation-key", judged,
                      "with an activation the key gate did not speak: %s" % fed.stdout[-2000:])

        # input removed: the same gate can only skip, and is NAMED
        studio2, dev_home2 = self._fixture_studio()
        self._preflight(studio2, dev_home2, "--target", "9.9.9")
        summary = self._summary(dev_home2)
        untested = {row["gate_id"] for row in summary["untested"]}
        self.assertIn("build-activation-key", untested,
                      "a gate that could only skip was not named untested")
        self.assertNotIn("build-activation-key",
                         {row["gate_id"] for row in summary["failures"]})
        self.assertFalse(summary["green"],
                         "an all-inputs-absent gate left the preflight green — "
                         "skipped-green is exactly what §4 forbids")
        self.assertTrue(
            any("untested row" in reason for reason in summary["not_green_because"]),
            "the run was not green, but NOT because of the untested rows: %s"
            % summary["not_green_because"])

        # THE STRICT RULE, ISOLATED. Asserting only "this run was not green"
        # passes while the skip clause is deleted, as long as some other clause
        # is also false — which is what the first mutation control for this rule
        # actually did (the same fixture had no reachable run journal). So the
        # production predicate is driven directly, with every OTHER clause
        # satisfied, and skipped-green has nowhere to hide.
        build = _load("f1_s9_build_strict", "tropo-build-release.py")
        only_untested = build.preflight_is_green(
            failures=[], untested=[{"phase": "lock-static",
                                    "gate_id": "build-activation-key",
                                    "detail": "inputs absent"}],
            assembled=True, journal_note="")
        self.assertEqual(only_untested[0], False,
                         "a run whose only non-pass rows are untested was called "
                         "green: %s" % (only_untested,))
        self.assertTrue(any("untested row" in reason for reason in only_untested[1]))
        self.assertEqual(
            build.preflight_is_green(failures=[], untested=[], assembled=True,
                                     journal_note=""),
            (True, []),
            "the predicate refuses a run with nothing wrong with it")

    # ------------------------------------ 4. the table has no empty cells
    def test_registration_refuses_a_gate_missing_any_requirements_field(self):
        """Each of the three, separately, and the message names the missing one."""
        complete = dict(
            gate_id="fixture", refusal_class="test",
            required_inputs=("release_plan",),
            verifier=lambda ctx: release_gates.GateOutcome(
                "fixture", release_gates.VERDICT_PASS),
            harm="h", result_meaning="r", cure="c")
        release_gates.GateRegistry().register(release_gates.Gate(**complete))
        for field in release_gates.REQUIREMENTS_TABLE_FIELDS:
            with self.subTest(missing=field):
                partial = dict(complete)
                partial[field] = "   "     # whitespace is not a declaration
                with self.assertRaises(release_gates.ReleaseGateError) as caught:
                    release_gates.GateRegistry().register(release_gates.Gate(**partial))
                self.assertIn(field, str(caught.exception))

    def test_a_roster_row_with_no_declared_facts_is_refused_at_registration(self):
        """The other half of the symmetry, at the roster level.

        A gate added to BUILD_GUARD_ROSTER with a verifier but no entry in
        BUILD_GUARD_FACTS must be refused, not registered with blank columns —
        the same shape as the existing stray-verifier check.
        """
        roster = PREFLIGHT.BUILD_GUARD_ROSTER + (
            ("build-fixture-no-facts", "fixture", ("source_tree",), "no facts here"),)
        verifiers = dict(PREFLIGHT.BUILD_GUARD_VERIFIERS)
        verifiers["build-fixture-no-facts"] = lambda ctx: release_gates.GateOutcome(
            "build-fixture-no-facts", release_gates.VERDICT_PASS)
        with _patched(PREFLIGHT, BUILD_GUARD_ROSTER=roster,
                      BUILD_GUARD_VERIFIERS=verifiers):
            with self.assertRaises(release_gates.ReleaseGateError) as caught:
                PREFLIGHT.build_registry()
        self.assertIn("build-fixture-no-facts", str(caught.exception))

    def test_the_rendered_table_never_has_an_empty_cell(self):
        registry = PREFLIGHT.build_registry()
        lines = PREFLIGHT.render_requirements_table(registry)
        self.assertNotIn("(none declared)", "\n".join(lines),
                         "the generated requirements table rendered an empty cell")
        for gate in registry.all_gates():
            with self.subTest(gate=gate.gate_id):
                for field in release_gates.REQUIREMENTS_TABLE_FIELDS:
                    self.assertTrue(str(getattr(gate, field)).strip(),
                                    "%s has no %s" % (gate.gate_id, field))

    def test_a_roster_row_with_no_facts_refuses_instead_of_rendering_a_blank(self):
        """S9-3 — the guard existed and the rendering mode never reached it.

        `_table_facts` is the both-ways symmetry check, but it was called only
        from register_pre_outward_fire_gates, which build_registry skips
        whenever fire_verifiers is None — i.e. in exactly the mode that renders
        this table. So adding a roster row without a facts entry (the way the
        eleventh row was added in 2026-08-26, per that roster's own comment)
        rendered three "(none declared)" cells and exited 0.

        The test above can only see TODAY's table, so it cannot catch the hole
        forming. This one plants the row.
        """
        original = PREFLIGHT.PRE_OUTWARD_FIRE_ROSTER
        planted = list(original) + [
            ("fire-new-precondition", "some-class", ("fire_authorization",),
             "a roster row added without a facts entry"),
        ]
        PREFLIGHT.PRE_OUTWARD_FIRE_ROSTER = planted
        self.addCleanup(
            setattr, PREFLIGHT, "PRE_OUTWARD_FIRE_ROSTER", original)
        self.assertNotIn("fire-new-precondition",
                         PREFLIGHT.PRE_OUTWARD_FIRE_GATE_FACTS,
                         "the plant is only meaningful with no facts entry")

        registry = PREFLIGHT.build_registry()
        with self.assertRaises(release_gates.ReleaseGateError) as caught:
            PREFLIGHT.render_requirements_table(registry)
        message = str(caught.exception)
        self.assertIn("fire-new-precondition", message)
        self.assertIn("cure", message,
                      "the refusal must name what is missing")

    def test_both_row_builders_carry_the_three_new_fields_from_one_helper(self):
        """The pre-seal-claims row and the preflight.jsonl row are one shape."""
        registry = PREFLIGHT.build_registry()
        gate = registry.get("build-mission-brief-slot")
        outcome = release_gates.GateOutcome(gate.gate_id, release_gates.VERDICT_PASS)
        row = release_gates.evidence_row(gate, outcome, tree_commit="a" * 40)
        run_dir = Path(tempfile.mkdtemp(prefix="f1-s9-evidence-"))
        self.addCleanup(shutil.rmtree, run_dir, True)
        path = release_gates.write_evidence(run_dir, "candidate", [outcome], registry,
                                            tree_commit="a" * 40)
        written = json.loads(path.read_text(encoding="utf-8").strip())
        self.assertEqual(set(written) - {"phase", "ts"}, set(row),
                         "write_evidence and evidence_row disagree about the row shape")
        for field in release_gates.REQUIREMENTS_TABLE_FIELDS:
            self.assertEqual(written[field], getattr(gate, field))
        self.assertIn("rows.append(preflight.evidence_row(", BUILD_TOOL_SRC,
                      "the pre-seal-claims rows are hand-built again")

    # ---------------------------- 5. the table grows with the roster, alone
    def test_adding_a_gate_to_a_roster_grows_the_table_by_exactly_one_row(self):
        before = PREFLIGHT.render_requirements_table(PREFLIGHT.build_registry())
        before_count = len(PREFLIGHT.build_registry().all_gates())
        roster = PREFLIGHT.BUILD_GUARD_ROSTER + (
            ("build-fixture-added", "fixture-class", ("source_tree",),
             "a gate added to the roster and nowhere else"),)
        verifiers = dict(PREFLIGHT.BUILD_GUARD_VERIFIERS)
        verifiers["build-fixture-added"] = lambda ctx: release_gates.GateOutcome(
            "build-fixture-added", release_gates.VERDICT_PASS)
        facts = dict(PREFLIGHT.BUILD_GUARD_FACTS)
        facts["build-fixture-added"] = {
            "harm": "fixture harm", "result_meaning": "fixture meaning",
            "cure": "fixture cure"}
        with _patched(PREFLIGHT, BUILD_GUARD_ROSTER=roster,
                      BUILD_GUARD_VERIFIERS=verifiers, BUILD_GUARD_FACTS=facts):
            registry = PREFLIGHT.build_registry()
            after = PREFLIGHT.render_requirements_table(registry)
            self.assertEqual(len(registry.all_gates()), before_count + 1)
            joined = "\n".join(after)
            self.assertIn("build-fixture-added", joined)
            self.assertIn("fixture cure", joined)
            self.assertIn("%d registered gate(s)" % (before_count + 1), joined)
        self.assertNotIn("build-fixture-added", "\n".join(before))
        self.assertEqual(len(PREFLIGHT.build_registry().all_gates()), before_count)

    def test_no_second_guard_list_exists_in_the_build_tool(self):
        """§4: "do not maintain a second handwritten guard list."

        The build tool must never NAME a gate. It asks the registry for the
        roster and the registry decides what runs; a gate id typed into this
        file is a second list forming, whether or not it is called.
        """
        import ast
        registered = {gate.gate_id for gate in PREFLIGHT.build_registry().all_gates()}
        registered |= {row[0] for row in PREFLIGHT.PRE_OUTWARD_FIRE_ROSTER}
        offenders = []
        for node in ast.walk(ast.parse(BUILD_TOOL_SRC)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value in registered:
                    offenders.append("%r at line %d" % (node.value, node.lineno))
        self.assertEqual(offenders, [],
                         "gate id(s) named as literals in the build tool: %s" % offenders)

    # --------------------------- 6. later checks and the separately unbuilt
    def test_fire_rows_render_as_later_checks_and_f6_as_separately_unbuilt(self):
        """§4: fire rows are "later checks, never passed"; F6 is "separately
        unbuilt, not a phantom passing guard"."""
        registry = PREFLIGHT.build_registry()          # scratch mode: no fire verifiers
        registered = {gate.gate_id for gate in registry.all_gates()}
        lines = PREFLIGHT.render_requirements_table(registry)
        joined = "\n".join(lines)
        for gate_id, *_ in PREFLIGHT.PRE_OUTWARD_FIRE_ROSTER:
            with self.subTest(gate=gate_id):
                self.assertNotIn(gate_id, registered,
                                 "a fire gate registered without the publisher's verifiers")
                self.assertIn("[%s] %s" % (PREFLIGHT.ROW_LATER_CHECK, gate_id), joined,
                              "%s is absent from the table, which reads as covered" % gate_id)
                self.assertNotIn("[%s] %s" % (PREFLIGHT.ROW_REGISTERED, gate_id), joined)
        self.assertIn("NOT certified by this preflight and NOT passed", joined)
        self.assertIn("[%s] prose-claims-scanner" % PREFLIGHT.ROW_UNBUILT, joined)
        self.assertIn("F6", joined)
        self.assertIn("%d later check(s), 1 separately unbuilt"
                      % len(PREFLIGHT.PRE_OUTWARD_FIRE_ROSTER), joined)

    def test_the_instrument_half_is_rendered_from_release_verify_not_retyped(self):
        """§4's "one view": the guard half and the instrument half, one table."""
        from lib import release_verify as rv
        selection = rv.historical_selection()
        lines = PREFLIGHT.render_requirements_table(PREFLIGHT.build_registry(),
                                                    selection=selection)
        joined = "\n".join(lines)
        for line in rv.requirement_lines(selection):
            self.assertIn(line, joined,
                          "the instrument half was not rendered from "
                          "release_verify.requirement_lines")
        without = "\n".join(PREFLIGHT.render_requirements_table(
            PREFLIGHT.build_registry()))
        #: The property, not the sentence. This asserted the exact phrase "are
        #: NOT shown and are NOT satisfied" until 2026-09-12, when
        #: f015f14e32e7 reworded the block to name the runnable command instead
        #: of an internal function no operator can call — and the assertion
        #: failed on a surface that still said the same thing. Its own failure
        #: message already named what it was really guarding, so that is what
        #: it checks now, in two halves BOTH strictly stronger than the phrase
        #: match: the text must SAY the instruments are not satisfied, and it
        #: must not smuggle in the very requirement lines it claims not to be
        #: showing. Delete the disclosure and the first fails; render the
        #: instrument half with no selection and the second fails.
        self.assertIn("NOT satisfied", without,
                      "an absent selection rendered as though nothing was owed")
        for line in rv.requirement_lines(selection):
            self.assertNotIn(line, without,
                             "the instrument half was rendered even though no "
                             "selection was supplied, so the table shows rows "
                             "it has no evaluated claim for")

    def test_the_requirements_cli_mode_prints_the_same_table(self):
        proc = subprocess.run(
            [sys.executable, "-B", str(TOOLS / "tropo-release-preflight.py"),
             "--requirements"],
            cwd=str(STUDIO_ROOT), capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        expected = PREFLIGHT.render_requirements_table(PREFLIGHT.build_registry())
        self.assertEqual(proc.stdout.splitlines(), expected,
                         "the CLI mode and the renderer produced different tables")

    # --------------------------------- 7. the assembler is reused, not copied
    def test_the_scratch_preflight_reuses_the_assembler_and_enumerates_nothing(self):
        """The T68 trap, as a structural property.

        `tropo-build-candidate-box.py`'s own comment: "the build sequence lives
        in two places, this hand-maintained mirror and the release builder's
        main(), and updating only one is this studio's named costliest defect
        family". A third copy inside the preflight would be worse than the
        other two, because the preflight's whole promise is that what it judges
        is what the build will produce. Mutation control: add any
        `step_3_copy_kernel(...)`-shaped call to the preflight functions and
        this goes red.
        """
        import ast
        tree = ast.parse(BUILD_TOOL_SRC)
        wanted = {"_preflight_assemble", "run_scratch_preflight"}
        found, enumerated, reuses = set(), [], False
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or node.name not in wanted:
                continue
            found.add(node.name)
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                fn = call.func
                name = (fn.id if isinstance(fn, ast.Name)
                        else (fn.attr if isinstance(fn, ast.Attribute) else ""))
                if name.startswith("step_") or name == "build_from_manifest":
                    enumerated.append("%s calls %s at line %d"
                                      % (node.name, name, call.lineno))
                if name == "assemble_for_preflight":
                    reuses = True
        self.assertEqual(found, wanted, "the preflight functions were renamed: %s" % found)
        self.assertEqual(enumerated, [],
                         "the scratch preflight re-enumerates build steps: %s" % enumerated)
        self.assertTrue(reuses, "the scratch preflight does not call "
                                "tropo-build-candidate-box.assemble_for_preflight")
        self.assertIn("def assemble_for_preflight(", CANDIDATE_BOX_SRC)
        self.assertIn("return emit_box(builder, box)", CANDIDATE_BOX_SRC)

    def test_the_preflight_returns_before_the_zip_and_the_freeze(self):
        """"seals nothing, uploads nothing, never advances the real release step."""
        import ast
        tree = ast.parse(BUILD_TOOL_SRC)
        forbidden = {"step_11_zip_and_upload", "stage6_freeze_package",
                     "step_2_create_output", "stage6_package_authority"}
        offenders = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in (
                    "run_scratch_preflight", "_preflight_assemble",
                    "_preflight_scratch_dir"):
                for call in ast.walk(node):
                    fn = getattr(call, "func", None)
                    name = (fn.id if isinstance(fn, ast.Name)
                            else (fn.attr if isinstance(fn, ast.Attribute) else "")) \
                        if isinstance(call, ast.Call) else ""
                    if name in forbidden:
                        offenders.append("%s calls %s at line %d"
                                         % (node.name, name, call.lineno))
        self.assertEqual(offenders, [], offenders)
        # and the branch is taken BEFORE anything that writes: it exits main()
        self.assertIn("sys.exit(run_scratch_preflight(", BUILD_TOOL_SRC)

    # ---------------------------------- 8. the summary row binds to the tree
    def test_the_summary_row_binds_to_the_actual_source_tree(self):
        """One `tropo.release.preflight_completed` row on the CURRENT run,
        carrying commit, dirty paths, source label and every gate's verdict."""
        studio, dev_home = self._fixture_studio(with_run=True)
        git_env.init_repo(studio)
        git_env.git_run("add", "-A", cwd=studio)
        git_env.git_run("commit", "-q", "-m", "fixture tree", cwd=studio)
        # ONE dirty file, planted after the commit, which the summary must name.
        dirty_rel = "vault/tools/tropo-probe.py"
        (studio / dirty_rel).write_text(_CLEAN_PROBE + "# dirtied\n", encoding="utf-8")

        proc = self._preflight(studio, dev_home, "--target", "9.9.9",
                               "--activation-uid", _ACTIVATION_UID)
        run_dir = studio / _RUN_FOLDER
        rows = [json.loads(line) for line
                in (run_dir / "run.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()]
        summaries = [row for row in rows
                     if row.get("event") == "tropo.release.preflight_completed"]
        self.assertEqual(len(summaries), 1,
                         "expected exactly one preflight summary row, got %d"
                         % len(summaries))
        data = summaries[0]["data"]
        self.assertEqual(summaries[0]["trace_id"], _RUN_UID)
        # bound to the actual source tree
        self.assertEqual(data["source_tree"], str(studio))
        self.assertTrue(data["tree_commit"], "the summary names no commit")
        self.assertTrue(data["tree_dirty"], "a dirtied tree was reported clean")
        self.assertIn(dirty_rel, data["dirty_paths"],
                      "the dirty path was not named: %s" % data["dirty_paths"])
        self.assertIn(dirty_rel, proc.stdout)
        # phase and input provenance
        self.assertEqual(sorted(data["phases"]), ["candidate", "lock-static"])
        self.assertIn("build-activation-key", data["input_provenance"]["lock-static"])
        self.assertIn("pipeline_run",
                      data["input_provenance"]["lock-static"]["build-activation-key"])
        # the scratch path and the resolved source label
        self.assertEqual(data["dev_home_source"], "env")
        self.assertTrue(data["scratch_dir"].startswith(str(dev_home)))
        # a verdict per gate, and the per-guard evidence rows beside it
        registry = PREFLIGHT.build_registry()
        expected = len(registry.gates_for_phase("lock-static")) + \
            len(registry.gates_for_phase("candidate"))
        self.assertEqual(len(data["gates"]), expected)
        self.assertTrue(all(row["verdict"] for row in data["gates"]))
        evidence = run_dir / release_gates.PREFLIGHT_EVIDENCE_FILENAME
        self.assertTrue(evidence.is_file(), "no per-guard evidence rows were written")
        evidence_rows = [json.loads(line) for line
                         in evidence.read_text(encoding="utf-8").splitlines()
                         if line.strip()]
        self.assertEqual(len(evidence_rows), expected)
        self.assertTrue(all(row["cure"] for row in evidence_rows))

    def test_a_preflight_that_cannot_reach_the_run_journal_says_so(self):
        """§4/item 4: not silently local, and not green."""
        studio, dev_home = self._fixture_studio()
        self._cure_three(studio, dev_home)
        proc = self._preflight(studio, dev_home, "--target", "9.9.9")
        summary = self._summary(dev_home)
        self.assertTrue(summary["journal_note"],
                        "no run journal was reachable and the preflight did not say so")
        self.assertIn("run journal could not be reached", proc.stdout)
        self.assertFalse(summary["green"])
        self.assertNotEqual(proc.returncode, 0)

    # -------------------------------------------- 9. candidate-box reuse (§6)
    def test_candidate_box_reusable_matches_and_names_every_mismatch(self):
        build = _load("f1_s9_build_reuse", "tropo-build-release.py")
        tree = Path(tempfile.mkdtemp(prefix="f1-s9-reuse-")).resolve()
        self.addCleanup(shutil.rmtree, tree, True)
        (tree / "keep.txt").write_text("one\n", encoding="utf-8")
        git_env.init_repo(tree)
        git_env.git_run("add", "-A", cwd=tree)
        git_env.git_run("commit", "-q", "-m", "reuse fixture", cwd=tree)
        head = subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD"],
                              capture_output=True, text=True,
                              env=git_env.scrubbed_env()).stdout.strip()
        manifest = {"schema_id": "tropo.candidate-box/v1", "not_a_release": True,
                    "source_commit": head, "package_sha256": "b" * 64}

        ok, reason = build.candidate_box_reusable(manifest, tree)
        self.assertTrue(ok, reason)
        self.assertIn(head[:12], reason)

        # one changed byte in the tree -> named mismatch, not a silent rebuild
        (tree / "keep.txt").write_text("two\n", encoding="utf-8")
        ok, reason = build.candidate_box_reusable(manifest, tree)
        self.assertFalse(ok)
        self.assertIn("dirty", reason)
        self.assertIn("keep.txt", reason)

        # a different commit -> both commits named
        git_env.git_run("add", "-A", cwd=tree)
        git_env.git_run("commit", "-q", "-m", "second", cwd=tree)
        ok, reason = build.candidate_box_reusable(manifest, tree)
        self.assertFalse(ok)
        self.assertIn("source commit mismatch", reason)
        self.assertIn(head[:12], reason)

        # The malformed-manifest arms name the CURRENT head, so each reaches the
        # check it is about instead of being short-circuited by the commit
        # comparison above — a mismatch reason that happens to be true is not
        # the same as the reason the arm is asserting.
        head2 = subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD"],
                               capture_output=True, text=True,
                               env=git_env.scrubbed_env()).stdout.strip()
        self.assertNotEqual(head, head2)
        for broken, expected in (
                ({"not_a_release": True, "source_commit": head2,
                  "package_sha256": "b" * 64}, "schema_id"),
                ({"schema_id": "tropo.candidate-box/v1", "source_commit": head2,
                  "package_sha256": "b" * 64}, "not_a_release"),
                ({"schema_id": "tropo.candidate-box/v1", "not_a_release": True,
                  "package_sha256": "b" * 64}, "source_commit"),
                ({"schema_id": "tropo.candidate-box/v1", "not_a_release": True,
                  "source_commit": head2}, "package_sha256")):
            with self.subTest(missing=expected):
                ok, reason = build.candidate_box_reusable(broken, tree)
                self.assertFalse(ok)
                self.assertIn(expected, reason)

    def test_candidate_box_reusable_refolds_the_box_and_names_a_changed_byte(self):
        """§6: "prove it is the exact eligible artifact". ONE byte, by name.

        Driven through the manifest-PATH form, which is how a real caller has
        it, and the fold is the candidate-box tool's own `digest_tree` — so a
        box edited after its manifest was written is refused by the same number
        its author computed, not by a second definition of "package digest".
        """
        build = _load("f1_s9_build_refold", "tropo-build-release.py")
        cbox = _load("f1_s9_cbox_digest", "tropo-build-candidate-box.py")
        tree = Path(tempfile.mkdtemp(prefix="f1-s9-refold-")).resolve()
        self.addCleanup(shutil.rmtree, tree, True)
        (tree / "keep.txt").write_text("one\n", encoding="utf-8")
        git_env.init_repo(tree)
        git_env.git_run("add", "-A", cwd=tree)
        git_env.git_run("commit", "-q", "-m", "refold fixture", cwd=tree)
        head = subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD"],
                              capture_output=True, text=True,
                              env=git_env.scrubbed_env()).stdout.strip()

        out = Path(tempfile.mkdtemp(prefix="f1-s9-box-")).resolve()
        self.addCleanup(shutil.rmtree, out, True)
        box = out / "box"
        (box / "vault").mkdir(parents=True)
        (box / "AGENT-ORIENTATION.md").write_text("# orientation\n", encoding="utf-8")
        (box / "vault" / "00-index.jsonl").write_text("{}\n", encoding="utf-8")
        _files, package_sha, _content = cbox.digest_tree(box)
        manifest_path = out / cbox.MANIFEST_NAME
        manifest_path.write_text(json.dumps({
            "schema_id": "tropo.candidate-box/v1", "not_a_release": True,
            "source_commit": head, "package_sha256": package_sha}) + "\n",
            encoding="utf-8")

        ok, reason = build.candidate_box_reusable(manifest_path, tree)
        self.assertTrue(ok, reason)
        self.assertIn("re-folded from the box on disk", reason)

        # ONE changed byte inside the box, the tree untouched.
        (box / "AGENT-ORIENTATION.md").write_text("# orientatioN\n", encoding="utf-8")
        ok, reason = build.candidate_box_reusable(manifest_path, tree)
        self.assertFalse(ok, "a box edited after its manifest was reused as-is")
        self.assertIn("package digest mismatch", reason)
        self.assertIn(package_sha[:12], reason)

    def test_the_reuse_predicate_is_wired_exactly_once_at_the_archive_seam(self):
        """§6/step 14a (flipped from "not wired" when step 14 landed): the tree
        predicate has exactly ONE production caller, the archive-level
        eligibility check `candidate_archive_reusable`, which the build's
        `_reuse_candidate_box` asks. A second caller would be a second reuse door."""
        import ast
        callers = []
        tree = ast.parse(BUILD_TOOL_SRC)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Call):
                        fn = inner.func
                        name = (fn.id if isinstance(fn, ast.Name)
                                else (fn.attr if isinstance(fn, ast.Attribute) else ""))
                        if name == "candidate_box_reusable":
                            callers.append(node.name)
        self.assertEqual(callers, ["candidate_archive_reusable"],
                         "the reuse predicate must be wired exactly once, at the archive "
                         "seam; found callers %s" % callers)
        self.assertIn("_reuse_candidate_box(reuse_candidate_box, new_version, build_dir, dist_dir,",
                      BUILD_TOOL_SRC)

    def _retired_pin_text(self):
        return ("the reuse predicate is already wired at line(s) %s; the "
                "build must keep building until step 14 proves the reuse "
                         "path produces the same box" % callers)

    def test_the_preflight_takes_no_force_at_all(self):
        """S9-2 — --force WAS the generic waiver, under a name the scan missed.

        The test below hunts for tokens shaped like "--preflight-waived". The
        waiver that actually existed was the build's own --force: it reached
        the preflight, threaded into build_context, and turned the overwrite
        guard from a refusal into a PASS whose recorded detail denied the
        conflicting directory existed — written into <run>/preflight.jsonl and
        into the summary as evidence. The gate's own registered cure even told
        the driver to use it, in a mode that overwrites nothing.

        Two assertions, because refusing at the door and making the parameter
        unrepresentable are different promises: a later caller cannot pass a
        parameter that does not exist.
        """
        import ast
        tree = ast.parse(BUILD_TOOL_SRC)
        func = next((n for n in ast.walk(tree)
                     if isinstance(n, ast.FunctionDef)
                     and n.name == "run_scratch_preflight"), None)
        self.assertIsNotNone(func, "run_scratch_preflight not found")
        names = ([a.arg for a in func.args.args]
                 + [a.arg for a in func.args.kwonlyargs])
        self.assertNotIn("force", names,
                         "run_scratch_preflight must not accept force at all")

        self.assertIn("--preflight does not take --force", BUILD_TOOL_SRC,
                      "the CLI must refuse the combination explicitly")

    def test_no_generic_preflight_waiver_exists(self):
        """§4 refuses the older task's item 3 in as many words.

        Read from the AST, not the raw text: the tool's own comment NAMES the
        refused flag so a later reader does not re-propose it, and a raw
        substring check would forbid the explanation along with the feature.
        A waiver is a string the code ACTS on — an argv token or an attribute —
        so string constants, names and attributes are what this walks.
        """
        import ast
        tokens = {"--preflight-waived", "preflight_waived", "--preflight-waive",
                  "preflight_waiver", "--preflight-force"}
        offenders = []
        for node in ast.walk(ast.parse(BUILD_TOOL_SRC)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value.strip() in tokens:
                    offenders.append("literal %r at line %d" % (node.value, node.lineno))
            elif isinstance(node, ast.Name) and node.id in tokens:
                offenders.append("name %s at line %d" % (node.id, node.lineno))
            elif isinstance(node, ast.Attribute) and node.attr in tokens:
                offenders.append("attribute %s at line %d" % (node.attr, node.lineno))
        self.assertEqual(offenders, [],
                         "a generic preflight waiver exists in executable code: %s"
                         % offenders)


def _self_check_class():
    """Compose the mixin so THIS file is runnable on its own.

    The mixin is the deliverable — `test_release_claims_f1.py` wires it as
    `PreflightContract` so AC4's own verify command selects it by that name.
    This composition exists so the builder and the reviewer can run the cases
    without the AC file, and it is deliberately named the same, so a green run
    here and a green run there are the same tests and not two sets.
    """
    import unittest
    return type("PreflightContract", (PreflightContractCases, unittest.TestCase), {})


class _patched:
    """Set module attributes for a block and restore them, whatever happens."""

    def __init__(self, module, **values):
        self.module = module
        self.values = values
        self.saved = {}

    def __enter__(self):
        for name, value in self.values.items():
            self.saved[name] = getattr(self.module, name)
            setattr(self.module, name, value)
        return self.module

    def __exit__(self, *exc):
        for name, value in self.saved.items():
            setattr(self.module, name, value)
        return False


if __name__ == "__main__":
    import unittest
    PreflightContract = _self_check_class()
    unittest.main(verbosity=2)
