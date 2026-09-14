#!/usr/bin/env python3
"""F1 step 5a, piece F — the external writers refresh the run's projection.

Design: agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md r4.1 §6
("The external writers refresh the projection") and §13 item 7. The defect:
critic B's M2 (t73/f1/critic-b-report.md), measured on the built 5a engine —

    "The walker's STALE halt never fires after a real rebuild.
     tropo-build-release.py:3737/3778 and tropo-supersede-release-package.py:242
     append candidate rows without rewriting run.state.json. After a rebuild
     appended that way, the walker reads full-validator and release-harness as
     done ... then fails at FREEZE with 'not eligible'; that refusal writes
     nothing, so the state stays stale."

The engine's own actions all end with
`write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(
run_folder)), activation_uid)`. These two tools append to a release run's
journal from outside the engine and did not. The walker (tropo-release-run.py)
re-reads run.state.json before EVERY binding, so the gap is not theoretical:
it is the whole distance between "halt at full-validator with reverify-step"
and "walk on and die at the freeze".

WHAT IS UNDER TEST IS THE SHIPPED TOOLS, not a copy of their append logic.
`stage6_freeze_package` is called directly — the same function the build calls
at tropo-build-release.py's one call site — and the supersede tool is run as a
subprocess through its real CLI, so its exit code, its stdout JSON and its
stderr are the ones an operator sees.

TWO SEAMS, BOTH NAMED. (1) `lib.tropo_roots` computes STUDIO_ROOT once from its
own file, so a scratch studio is reachable only by redirecting it: `_ScratchRoots`
does that and delegates every other attribute to the real module. (2) One case
hands the build tool a runtime whose second `append_event` raises, through the
tool's own `_load_pipeline_runtime` seam, to reach the crash the FIRST refresh
exists for. Nothing else is substituted: the engine the tools load is the real
9e7003b1.py sitting in the scratch studio, the projection is the one it writes,
and the walk is tropo-release-run's own `walk()`.

THE FIXTURE IS BORROWED WHOLE. `f1_s5_cases.PolicyOverlayCases`'s helpers
(`chain`, `executed`, `materialize`, `walk`, `cli`) are bound onto these cases
rather than re-written, so the run these tools act on is byte-for-byte the run
case 2c acts on, and a change to that fixture reaches here too.

WHERE THESE RUN. A standalone module, picked up by the full vault/tools/tests
sweep, deliberately NOT mixed into `test_release_claims_f1.ReceiptParity`
(AC2) or `ReleaseComposition` (AC7): those two counts are being re-baselined in
the step 5a receipt, and a piece built on a branch of its own should not move
them from underneath. Wiring it into AC2 is Talos's call — see the piece F
report's QUESTIONS.

    python3 -B vault/tools/tests/test_f1_piece_f_refresh.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import f1_s5_cases as s5  # noqa: E402  (also puts vault/tools on sys.path)
from f1_s4_cases import ACTIVATION_UID, ACTOR, NODE, RUN_UID  # noqa: E402
from lib import release_package as rp  # noqa: E402
from lib import release_verify as rv  # noqa: E402

TOOLS = TESTS_DIR.parent
FULL, HARNESS, EXTERNAL, COLD = (NODE[name] for name in rv.INSTRUMENTS)
FREEZE = "7de2c49f"

#: What a rebuild must leave behind for the walker: the two instruments that
#: passed on the retired bytes, each with the command that re-earns the pass.
REVERIFY = "reverify-step"


def _build_tool():
    """tropo-build-release.py, imported once by path (the module IS the tool)."""
    if _BUILD:
        return _BUILD[0]
    spec = importlib.util.spec_from_file_location(
        "piece_f_build_release", TOOLS / "tropo-build-release.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _BUILD.append(module)
    return module


_BUILD: list = []


class _ScratchRoots:
    """`lib.tropo_roots` with its two roots pointed at a throwaway studio.

    `resolve_studio_root()` runs once, at import, from tropo_roots' own file, so
    it always answers with the real Studio. The build tool reads STUDIO_ROOT to
    find the run folder and VAULT_DIR to find the engine; redirecting exactly
    those two, and delegating everything else to the real module, is the whole
    substitution — a field this tool starts reading tomorrow still resolves.
    """

    def __init__(self, real, root: Path):
        self._real = real
        self.STUDIO_ROOT = root
        self.VAULT_DIR = root / "vault"

    def __getattr__(self, name):
        return getattr(self._real, name)


class _RuntimeWhoseSecondAppendFails:
    """The scratch engine, with `append_event` raising from the second call on.

    The fault the FIRST refresh exists for, and the only way to reach it: the
    invalidation lands, the new candidate's row does not, and
    `stage6_freeze_package` refuses. Handed in through the tool's own
    `_load_pipeline_runtime` seam, so every other call it makes — read_events,
    read_vault_entry, make_event, derive_state, write_run_state_json — is the
    real engine's.
    """

    def __init__(self, engine):
        self._engine = engine
        self.appends = 0

    def __getattr__(self, name):
        return getattr(self._engine, name)

    def append_event(self, run_folder, event):
        self.appends += 1
        if self.appends >= 2:
            raise OSError("piece F: the journal became unwritable mid-rebuild")
        return self._engine.append_event(run_folder, event)


class _RebuiltRun(unittest.TestCase):
    """A release run that passed its selected instruments on candidate A.

    The state every case here starts from, and case 2c's exactly: patch claims,
    full-validator and release-harness executed on the active bytes, the two
    excluded instruments materialized. Its projection says every one of them is
    settled. What each case then does is retire those bytes through one of the
    two external tools.
    """

    #: Borrowed, not copied (see the module docstring).
    chain = s5.PolicyOverlayCases.chain
    executed = s5.PolicyOverlayCases.executed
    materialize = s5.PolicyOverlayCases.materialize
    walk = s5.PolicyOverlayCases.walk
    cli = s5.PolicyOverlayCases.cli

    def settled_run(self):
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")
        before = self.projection_on_disk(studio)
        #: The precondition, asserted rather than assumed: without it a case
        #: that never refreshed anything could still read STALE by accident.
        self.assertEqual(
            {uid: node["state"] for uid, node in before["policy_nodes"].items()},
            {FULL: rv.NODE_EXECUTED, HARNESS: rv.NODE_EXECUTED,
             EXTERNAL: rv.NODE_POLICY_SATISFIED, COLD: rv.NODE_POLICY_SATISFIED},
            "precondition: every instrument is settled on the active bytes")
        self.assertIn(FREEZE, before["eligible_steps"])
        return studio

    def projection_on_disk(self, studio) -> dict:
        """run.state.json AS IT LIES. Never re-derived here.

        `f1_s5_cases.projection()` writes the file through the engine before
        reading it, which is right for a case about the engine and fatal for
        one about whether anybody else wrote it: it would manufacture the very
        refresh under test.
        """
        return json.loads(
            (studio.run_dir / "run.state.json").read_text(encoding="utf-8"))

    def assert_the_rebuild_is_visible(self, studio, *, live_candidate: bool = True):
        """The two claims M2 names: the projection is fresh, and the walk halts.

        `live_candidate` is B1 v3's distinction (b3b38329a, design note §2):
        with a replacement candidate live, a pass on retired bytes reads STALE
        with `reverify-step`, the command that re-earns it on the new bytes.
        With NO live candidate — the run superseded and nothing built yet —
        there are no bytes to re-earn against, so the node reads STALE with no
        command ("no resolvable active candidate") and the walker halts on the
        state alone, saying no command was named rather than guessing one.
        Either way the walk stops at full-validator and drives nothing.
        """
        state = self.projection_on_disk(studio)
        for uid, name in ((FULL, "full-validator"), (HARNESS, "release-harness")):
            node = state["policy_nodes"][uid]
            self.assertEqual(node["state"], rv.NODE_STALE,
                             f"{name} passed on retired bytes and must read STALE")
            if live_candidate:
                self.assertIn(REVERIFY, node["next_action"] or "",
                              f"{name} must be handed the command that re-earns it")
            else:
                self.assertFalse(node["next_action"],
                                 f"{name}: no live candidate, so no command to hand over")
                self.assertIn("no resolvable active candidate", node["reason"])
        self.assertNotIn(FREEZE, state["eligible_steps"])
        outcome, calls = self.walk(studio)
        self.assertEqual(outcome.status, "halted")
        self.assertIsNotNone(outcome.halted_at)
        self.assertEqual(outcome.halted_at.step_uid, FULL,
                         "the walk must halt at the FIRST stale instrument")
        if live_candidate:
            self.assertIn(REVERIFY, outcome.halted_at.command)
        else:
            self.assertIn("do not guess one", outcome.halted_at.command)
        self.assertEqual(calls, [], "nothing may be driven past a stale pass")


class TheBuildToolRefreshesTheProjection(_RebuiltRun):
    """tropo-build-release.py `stage6_freeze_package`, both of its append sites.

    THE TWO SITES ARE NOT INTERCHANGEABLE, and the split of these cases is
    measured, not assumed. On an ordinary rebuild the invalidation's refresh
    tells half the truth: with candidate A retired there is no digest any
    receipt can be attributed to, so full-validator and release-harness read
    STALE before candidate B is even appended — but under B1 v3 (b3b38329a)
    a STALE node with NO live candidate carries no command, and only the
    refresh after candidate B lands hands over `reverify-step`. So on the
    ordinary path BOTH refreshes are load-bearing, and deleting the second one
    alone turns the ordinary-rebuild case red (measured by talos-t75's
    mutation MF2, `agents/talos/.tropo-capsule/workspace/t75/f1/`; under B1 v2
    the two projections differed only in `last_event_ts` and `run_nonce`, and
    the builder wrote this docstring against v2).

    Each site still gets the case where it is the ONLY refresh that runs, so a
    proof cannot pass on the other site's work:

      · candidate_invalidated (`existing` is live) — the refusal that follows
        a half-written rebuild, where the second append never happens;
      · candidate_built (`existing` is None) — the build after the candidate
        was retired by something else, which is the whole post-supersede path.
    """

    def rebuild(self, studio, body: bytes, *, runtime=None):
        """A real rebuild: new bytes on disk, then the tool's own freeze stage.

        Returns the new digest. `runtime` overrides the tool's runtime loader
        for the one fault-injection case; None leaves the tool loading the
        scratch studio's own engine, exactly as it does in production.
        """
        build = _build_tool()
        zip_file = studio.root / f"tropo-9.9.9-{len(body)}.zip"
        zip_file.write_bytes(body)
        real_roots, real_loader = build.tropo_roots, build._load_pipeline_runtime
        build.tropo_roots = _ScratchRoots(real_roots, studio.root)
        if runtime is not None:
            build._load_pipeline_runtime = lambda: runtime
        try:
            #: The tool's operator lines are not this suite's output.
            with contextlib.redirect_stdout(io.StringIO()):
                return build.stage6_freeze_package(
                    studio.identity(), str(zip_file), "9.9.9")
        finally:
            build.tropo_roots = real_roots
            build._load_pipeline_runtime = real_loader

    def test_a_rebuild_leaves_the_walker_a_projection_that_says_stale(self):
        """M2's headline, at the candidate_invalidated append site. Rows on
        candidate A, then a real rebuild through `stage6_freeze_package`: it
        invalidates A and appends B, and — with no engine action anywhere
        between — run.state.json on disk already reads full-validator and
        release-harness as STALE with their reverify-step commands, the freeze
        is not eligible, and the real walker halts at full-validator instead of
        walking on to fail at the freeze with a refusal that writes nothing.

        Mutation that must turn it red: remove BOTH `_refresh_run_state(...)`
        calls from `stage6_freeze_package`; removing only the second (the one
        after candidate_built) also turns it red under B1 v3, because that is
        the refresh that writes `reverify-step` once a live candidate exists.
        Removing only the first leaves it green — that site is proven by the
        crash case below, the one path where it is the only refresh that runs.
        """
        studio = self.settled_run()
        old_sha = studio.sha
        new_sha = self.rebuild(studio, b"F1 piece F: the bytes that actually ship")
        self.assertNotEqual(new_sha, old_sha, "precondition: the bytes changed")
        studio.sha = new_sha

        rows = studio.rows()
        self.assertEqual(
            [str((row.get("data") or {}).get("candidate_sha256") or "")
             for row in rows if rp.event_type(row) == rp.CANDIDATE_BUILT_EVENT],
            [old_sha, new_sha], "the tool appended the rebuilt candidate")
        self.assertTrue(
            any(rp.event_type(row) == rp.CANDIDATE_INVALIDATED_EVENT
                and str((row.get("data") or {}).get("candidate_sha256") or "") == old_sha
                for row in rows), "the tool retired the superseded candidate")

        self.assert_the_rebuild_is_visible(studio)

    def test_a_build_with_nothing_to_invalidate_refreshes_too(self):
        """M2, at the candidate_built append site — the only path where it is
        the refresh that runs. The candidate was retired by something other than
        this tool (a supersession, or `--candidate-only`), so the build finds no
        live candidate and takes only the second append. The projection it
        inherits is the settled one, written when candidate A was still live:
        it says EXECUTED, EXECUTED, POLICY_SATISFIED, POLICY_SATISFIED and the
        freeze eligible. After the build it must say STALE and refuse the
        freeze, and the walker must halt at full-validator.

        Mutation that must turn it red: delete the `_refresh_run_state(...)`
        call that follows the candidate_built append.
        """
        studio = self.settled_run()
        retired = studio.sha
        #: `f1_s4_cases.rebuild_candidate`'s first half, through
        #: release_package's own payload builder: the retirement, with no
        #: refresh behind it. That is the world this build walks into.
        studio.append_raw({
            "event": rp.CANDIDATE_INVALIDATED_EVENT,
            "ts": "2026-09-12T03:00:00Z", "actor": ACTOR, "schema_version": 2,
            "trace_id": ACTIVATION_UID,
            "data": rp.candidate_invalidated_payload(
                RUN_UID, retired, "retired by the supersede tool, projection untouched")})
        stale = self.projection_on_disk(studio)
        self.assertEqual(stale["policy_nodes"][FULL]["state"], rv.NODE_EXECUTED,
                         "precondition: the inherited projection still says done")
        self.assertIn(FREEZE, stale["eligible_steps"])

        new_sha = self.rebuild(studio, b"F1 piece F: the build after a supersession")
        studio.sha = new_sha
        self.assertEqual(
            [str((row.get("data") or {}).get("candidate_sha256") or "")
             for row in studio.rows()
             if rp.event_type(row) == rp.CANDIDATE_INVALIDATED_EVENT],
            [retired], "precondition: this build invalidated nothing itself")

        self.assert_the_rebuild_is_visible(studio)

    def test_an_invalidation_that_cannot_be_followed_still_refreshes(self):
        """M2, at the candidate_invalidated append site — the crash the first
        refresh is for. The invalidation lands and the candidate_built append
        then fails, so `stage6_freeze_package` refuses and the run has NO live
        candidate. The projection must already say so: the two passes name bytes
        nothing can attribute evidence to, so they read STALE. Refusing with a
        projection that still says EXECUTED is the same false 'done' M2 names,
        reached by the shorter road.

        Mutation that must turn it red: delete the `_refresh_run_state(...)`
        call that follows the candidate_invalidated append.
        """
        studio = self.settled_run()
        runtime = _RuntimeWhoseSecondAppendFails(studio.engine)
        #: The tool loads release_package under its own module name
        #: (`tropo_release_package`, tropo-build-release.py:226), so its
        #: PackageRefusal is not `lib.release_package`'s class. Catch the one
        #: the tool actually raises; the event-name constants are strings and
        #: are the same on either identity.
        with self.assertRaises(_build_tool().release_package.PackageRefusal) as caught:
            self.rebuild(studio, b"F1 piece F: bytes that never got recorded",
                         runtime=runtime)
        self.assertIn("candidate_built could not be recorded", str(caught.exception))
        self.assertEqual(runtime.appends, 2, "exactly one append landed")

        state = self.projection_on_disk(studio)
        for uid, name in ((FULL, "full-validator"), (HARNESS, "release-harness")):
            self.assertEqual(state["policy_nodes"][uid]["state"], rv.NODE_STALE,
                             f"{name} must not read done with its bytes retired")
        self.assertNotIn(FREEZE, state["eligible_steps"])


class TheSupersedeToolRefreshesTheProjection(_RebuiltRun):
    """tropo-supersede-release-package.py, through its real CLI."""

    #: The tool's own words for a refresh it could not do (§13 item 7).
    WARNING = "run.state.json could not be refreshed"

    def supersede(self, studio, *extra):
        """The shipped CLI, from the scratch studio's own copy of the tools.

        A subprocess on purpose: the claims are about an exit code, a stdout
        JSON document and a stderr line, and only the real entry point has all
        three.
        """
        tool = studio.root / "vault" / "tools" / "tropo-supersede-release-package.py"
        return subprocess.run(
            [sys.executable, "-B", str(tool),
             "--run-dir", str(studio.run_dir),
             "--old-sha", studio.sha,
             "--invalidate-candidate", studio.sha,
             "--reason", "piece F: the verified bytes are not the shipping bytes",
             "--actor", "test-driver", *extra],
            capture_output=True, text=True, cwd=str(studio.root))

    def frozen_run(self):
        """The settled run, with the package frozen: what supersession needs."""
        studio = self.settled_run()
        studio.freeze()
        return studio

    def test_a_refusal_after_the_journal_changed_still_refreshes(self):
        """Argus A179's correction 2 (t75-execution-direction.md; skeptic record
        148). `--old-sha A --invalidate-candidate A --new-sha B` before B exists:
        the tool retires A on both axes, then its post-write proof refuses
        ("expected B live, got NONE") and exits 1. With the one refresh sitting
        after the proofs, that refusal left run.state.json saying full-validator
        EXECUTED and the freeze eligible, and the real walker reported the run
        complete over a journal with no live candidate. Now every route that
        changed the journal refreshes: the refusal's exit code, its stderr and
        its absent stdout are exactly as they were, and the projection describes
        the record the tool changed — STALE with no command (no live candidate),
        the freeze not eligible, the walk halted at full-validator saying no
        command was named.

        Mutation that must turn it red: remove the `finally` refresh in
        `main()`, leaving only the success path's call.
        """
        studio = self.frozen_run()
        proc = self.supersede(studio, "--new-sha", "b" * 64)
        self.assertEqual(proc.returncode, 1, proc.stderr[-800:])
        self.assertIn("expected bbbbbbbbbbbb live, got NONE", proc.stderr)
        self.assertEqual(proc.stdout.strip(), "", "a refusal prints no result document")
        rows = studio.rows()
        self.assertTrue(any(rp.event_type(row) == rp.PACKAGE_SUPERSEDED_EVENT
                            for row in rows), "the package was superseded before the refusal")
        self.assertTrue(any(rp.event_type(row) == rp.CANDIDATE_INVALIDATED_EVENT
                            for row in rows), "the candidate was retired before the refusal")
        self.assertIsNone(rp.active_candidate(rows, RUN_UID),
                          "precondition: the refusal left no live candidate")
        self.assert_the_rebuild_is_visible(studio, live_candidate=False)

    def test_a_supersession_leaves_the_walker_a_projection_that_says_stale(self):
        """M2, at tropo-supersede-release-package.py's append sites. A frozen
        run is superseded on both axes — package_superseded, then
        candidate_invalidated — and the tool holds only `--run-dir`: it resolves
        the run absolute, loads the engine by path, takes activation_uid from
        the projection it is replacing and the entry from read_vault_entry. With
        no engine action anywhere after it, run.state.json already reads
        full-validator and release-harness as STALE, and the real walker halts
        at full-validator. No `--new-sha` is given, so after this the run has
        NO live candidate: under B1 v3 the STALE rows carry no command (there
        are no bytes to re-earn the pass against) and the halt says so.

        Mutation that must turn it red: delete the `refresh_run_state(...)` call
        in `main()`.
        """
        studio = self.frozen_run()
        proc = self.supersede(studio)
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        self.assertEqual(json.loads(proc.stdout)["verdict"], "recorded")
        self.assertEqual(proc.stderr.strip(), "",
                         "a refresh that worked says nothing")

        rows = studio.rows()
        self.assertTrue(any(rp.event_type(row) == rp.PACKAGE_SUPERSEDED_EVENT
                            for row in rows), "the package was superseded")
        self.assertTrue(any(rp.event_type(row) == rp.CANDIDATE_INVALIDATED_EVENT
                            for row in rows), "the candidate was retired")

        self.assert_the_rebuild_is_visible(studio, live_candidate=False)

    def test_a_refresh_it_cannot_do_is_one_stderr_line_and_nothing_else(self):
        """Design §13 item 7: the tool prints its result on stdout, so a refresh
        failure is reported on stderr and never raised. The supersession is
        already recorded and already proved on both axes by the time the refresh
        runs; turning a stale cache into a non-zero exit would tell an operator
        their supersession failed when it did not.

        The failure is real, not simulated: run.state.json is left unparseable,
        which is exactly where `json.loads` raises inside `refresh_run_state`.
        Exit code, stdout JSON and the journal must match a control run that
        refreshed cleanly, and stderr must name what did not happen.

        Mutation that must turn it red: delete the `except Exception` arm of
        `refresh_run_state`, so the failure escapes — the tool exits non-zero
        and its JSON result is never printed.
        """
        control = self.frozen_run()
        control_proc = self.supersede(control)
        self.assertEqual(control_proc.returncode, 0, control_proc.stderr[-800:])

        studio = self.frozen_run()
        state_path = studio.run_dir / "run.state.json"
        state_path.write_text("{ this is not json", encoding="utf-8")
        proc = self.supersede(studio)

        self.assertEqual(proc.returncode, 0,
                         f"a refresh failure changed the verdict:\n{proc.stderr[-800:]}")
        self.assertEqual(json.loads(proc.stdout), json.loads(control_proc.stdout),
                         "a refresh failure changed the tool's result")
        self.assertIn(self.WARNING, proc.stderr)
        self.assertIn("JSONDecodeError", proc.stderr,
                      "the reason the refresh failed must be named, not swallowed")
        self.assertIn("The next engine action on this run rewrites it",
                      " ".join(proc.stderr.split()),
                      "the operator is told what clears it")
        self.assertEqual(state_path.read_text(encoding="utf-8"), "{ this is not json",
                         "a failed refresh writes nothing")
        self.assertEqual(
            [rp.event_type(row) for row in studio.rows()],
            [rp.event_type(row) for row in control.rows()],
            "the journal is the same either way")


if __name__ == "__main__":
    unittest.main()
