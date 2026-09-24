#!/usr/bin/env python3
"""F1 step 5a, piece F — the external writers refresh the run's projection.

[2026-09-20, dev-spec f015578a82ba: the walker and the supersede tool were deleted with the
old release path. The supersede class went with its subject, and the walk-halts half of
`assert_the_rebuild_is_visible` went with the walker. What stays is the claim about KEPT
code: the build tool's `stage6_freeze_package` leaves run.state.json fresh. The history
below is left as it was written, except that the two deleted tools' filenames are
replaced by their roles, because no shipped surface may name a deleted tool (AC4b).]

Design: agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md r4.1 §6
("The external writers refresh the projection") and §13 item 7. The defect:
critic B's M2 (t73/f1/critic-b-report.md), measured on the built 5a engine —

    "The walker's STALE halt never fires after a real rebuild.
     tropo-build-release.py:3737/3778 and [the supersede tool]:242
     append candidate rows without rewriting run.state.json. After a rebuild
     appended that way, the walker reads full-validator and release-harness as
     done ... then fails at FREEZE with 'not eligible'; that refusal writes
     nothing, so the state stays stale."

The engine's own actions all end with
`write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(
run_folder)), activation_uid)`. These two tools append to a release run's
journal from outside the engine and did not. The walker (the release runner)
re-read run.state.json before EVERY binding, so the gap is not theoretical:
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
and the walk was the release runner's own `walk()`.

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
    cli = s5.PolicyOverlayCases.cli  # the three helpers above call self.cli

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
        #: The second claim (the walk halts at the first stale instrument) went with
        #: the walker, 2026-09-20 (f015578a82ba). The projection claim above is the
        #: one about kept code, and it is the one the walker's halt was derived from.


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


if __name__ == "__main__":
    unittest.main()
