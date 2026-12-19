#!/usr/bin/env python3
"""F1 build-plan step 5a — AC2 cases for the bound claim policy and its overlay.

Design: agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md r4.1, the
case table in §8 and the amendments in §13, built under Argus A179's PROCEED
corrections (agents/argus/.tropo-capsule/workspace/a179/coordination/
step5-r41-review.md).

WHAT IS UNDER TEST is the engine's policy view: bootstrap's binding row, the
derived `not_applicable` status, the dependency rule eligibility and the overlay
share (`_dependency_satisfied`), the projection's `policy_context` and
`policy_nodes`, the DRIFTED refusals, the deliberate-execution path and the
writer's raw-status guard. Every case names, in its docstring, the mutation
that must turn it red. That is the claim the case makes; the step 5a receipt
records which of them were proven by actually applying the mutation.

THE FIXTURE is `f1_s4_cases.PolicySkipStudio`, the throwaway release run AC2's
writer cases already drive through the real `main()`, with one addition: the
release chain's REAL `depends_on_steps` and `verification_class` for the four
instrument nodes and the freeze, read from their node files
(vault/files/<uid>.md, 2026-09-12). Produce (8654900a) is outside this scratch
run, so full validation's own dependency is left out. The journal carries
bootstrap's own binding row, built through `_policy_binding_event`.

A MIXIN, NOT A TestCase: `test_release_claims_f1.py`'s `ReceiptParity` mixes it
in so AC2's locked command runs it. Running this file directly runs it alone.
"""
from __future__ import annotations

import ast
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import f1_s4_cases as s4  # noqa: E402  (also puts vault/tools on sys.path)
from f1_s4_cases import (  # noqa: E402
    ACTIVATION_UID, ACTOR, LEDGER, NODE, RUN_UID, PolicySkipStudio, _decl)
from lib import release_applicability as ra  # noqa: E402
from lib import release_capsule_contract as rcc  # noqa: E402
from lib import release_package as rp  # noqa: E402
from lib import release_verify as rv  # noqa: E402

FULL, HARNESS, EXTERNAL, COLD = (NODE[name] for name in rv.INSTRUMENTS)
FREEZE = "7de2c49f"

#: (node, depends_on_steps, verification_class), from the node files. External
#: test is the one vc:false node in the chain.
CHAIN = (
    (FULL, (), True),
    (HARNESS, (FULL,), True),
    (EXTERNAL, (HARNESS,), False),
    (COLD, (EXTERNAL,), True),
    (FREEZE, (COLD,), True),
)


def chain_declarations() -> dict:
    out = {}
    for uid, deps, vc in CHAIN:
        decl = _decl(uid, vc=vc)
        decl["depends_on_steps"] = list(deps)
        out[uid] = decl
    return out


def criterion_graph_declarations(*, freeze_criteria: tuple) -> dict:
    """The same release chain, with ONE criterion-level producer relationship.

    A179 item 3 needs the report to show a criterion the bound policy CARRIED,
    not merely a step it excluded, and the only producer of that row is the real
    verifier: `resolve_obligation(kind="criterion")` reads SATISFIED_BY_POLICY
    when the step OWNING the criterion's handle is `not_applicable`. So
    external-test — an excluded instrument, materialized through the real
    `apply-policy-skip` — gets a creation-shaped criterion, which
    `build_producer_ownership` reads as ownership of the `triggered_test_spec`
    handle; the freeze consumes that handle with a `populated` criterion,
    deliberately NOT creation-shaped, or both nodes would claim the handle and
    the resolver would fail closed as ambiguous.

    The freeze also loses its `verification_command`, because a declared command
    IS the verdict and never reaches the obligation resolver at all.
    """
    out = chain_declarations()
    out[EXTERNAL]["exit_criteria"] = ["triggered_test_spec.uid exists"]
    freeze = _decl(FREEZE, vc=True, command=None)
    freeze["depends_on_steps"] = list(out[FREEZE]["depends_on_steps"])
    freeze["exit_criteria"] = list(freeze_criteria)
    out[FREEZE] = freeze
    return out


#: What historical closure recognition may read from the RAW replay state, and nothing else (Argus A228, f015b65d77e8):
#: the closure evidence and its diagnostic. `_recognize_from_replay` recognises a closed v3 run that has no state file; it
#: reads only these two keys, writes nothing, and seed agreement is checked separately. If it ever reads applicability
#: (`policy_view`, `step_status`, `applicability`) or hands the state to anything that decides new work, it has become a
#: decision reader and must go through the wrapper like every other.
REPLAY_ALLOWED_STATE_READS = frozenset({"release_close", "release_close_diagnostic"})


def replay_boundary_offenders(function: "ast.FunctionDef") -> list:
    """Every use of the raw `derive_state(...)` result inside `function` other than `.get(<an allowed key>)` or
    `[<an allowed key>]`. Passing the state whole to another function, any other key, or an attribute is an offender."""
    parents = {}
    for node in ast.walk(function):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    names = {target.id
             for node in ast.walk(function)
             if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
             and isinstance(node.value.func, ast.Name) and node.value.func.id == "derive_state"
             for target in node.targets if isinstance(target, ast.Name)}
    offenders = []
    if not names:
        offenders.append(f"{function.name} no longer binds the raw replay state to a name this check can follow")
    # EVERY raw call in the function, not only the first: a second one used in place (handed to a decider, subscripted,
    # in a lambda, walrus or annotated bind) is followed by no name, so it is named here.
    for node in ast.walk(function):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "derive_state"):
            continue
        bind = parents.get(node)
        if not (isinstance(bind, ast.Assign) and bind.value is node
                and all(isinstance(target, ast.Name) for target in bind.targets)):
            offenders.append(f"line {node.lineno}: a raw replay state that is not bound to a plain name, which this "
                             "check cannot follow")
    for node in ast.walk(function):
        if not (isinstance(node, ast.Name) and node.id in names and isinstance(node.ctx, ast.Load)):
            continue
        parent = parents.get(node)
        key = None
        if isinstance(parent, ast.Attribute) and parent.value is node and parent.attr == "get":
            call = parents.get(parent)
            if isinstance(call, ast.Call) and call.func is parent and call.args \
                    and isinstance(call.args[0], ast.Constant):
                key = call.args[0].value
        elif isinstance(parent, ast.Subscript) and parent.value is node:
            index = parent.slice
            index = getattr(index, "value", index) if type(index).__name__ == "Index" else index
            if isinstance(index, ast.Constant):
                key = index.value
        if key not in REPLAY_ALLOWED_STATE_READS:
            offenders.append(f"line {node.lineno}: the raw replay state is used other than to read "
                             f"{sorted(REPLAY_ALLOWED_STATE_READS)} (read {key!r})")
    return offenders


class PolicyOverlayCases:
    """AC2, the step 5a half: one bound policy, one derived status, every reader.

    Mixed into `ReceiptParity`. Not a TestCase subclass, for the reason
    `ReceiptParityWriterCases` gives: a mixin that carried the base class would
    run twice under AC2's command.
    """

    #: The same `main()`-driving helper the writer cases use, not a copy of it.
    cli = s4.ReceiptParityWriterCases.cli

    # -- scaffolding -------------------------------------------------------

    def chain(self, claims="[patch]", *, ledger=LEDGER, **kw) -> PolicySkipStudio:
        declarations = kw.pop("declarations", None) or chain_declarations()
        studio = PolicySkipStudio(claims, declarations=declarations, **kw)
        self.addCleanup(studio.cleanup)
        studio.use_ledger(ledger)
        return studio

    def executed(self, studio: PolicySkipStudio, instrument: str,
                 ts: str = "2026-09-12T01:00:00Z") -> None:
        """A real run of `instrument` on the ACTIVE bytes: the generic receipt
        that makes its step verified, and the AC7 pass naming the candidate, in
        the instrument's legal execution mode (§1), so the rows these cases
        hand to the F1 freeze reader are rows it accepts."""
        studio.append_raw({"event": "verification_receipt", "ts": ts,
                           "actor": ACTOR, "step": NODE[instrument],
                           "schema_version": 2, "trace_id": ACTIVATION_UID,
                           "data": {"verdict": "pass"}})
        studio.plant_receipt(instrument, "pass", ts=ts,
                             execution_mode=rv.REQUIRED_EXECUTION_MODES[instrument][0])

    def materialize(self, studio: PolicySkipStudio, instrument: str) -> None:
        code, out, err = self.cli(studio, "apply-policy-skip", instrument)
        self.assertEqual(code, 0, f"materializing {instrument}: {out}{err}")

    def excuse(self, studio: PolicySkipStudio, node: str, *, reason: str,
               authorized_by: str = "mike-maziarz") -> None:
        """A person excuses `node` through the ordered skip chain, via `main()`."""
        for argv in (("skip-request", node, "--reason", reason),
                     ("authorize-skip", node, "--authorized-by", authorized_by),
                     ("apply-skip", node)):
            code, out, err = self.cli(studio, *argv)
            self.assertEqual(code, 0, f"{argv[0]}: {out}{err}")


    def policy_report(self, studio: PolicySkipStudio) -> str:
        """The completion report over the policy-overlaid state, as complete-workflow renders it.

        Named apart from `ReceiptParityWriterCases.report` on purpose: `ReceiptParity`
        mixes both classes in and the writer mixin comes first in the MRO, so a
        helper called `report` here is silently replaced by the one that renders
        WITHOUT the policy state — five cases passed alone and failed only under
        AC2's own command until this was renamed (T74, 2026-09-13)."""
        engine = studio.engine
        events = engine.read_events(studio.run_dir)
        policy_state = engine._derive_policy_state(
            engine.read_vault_entry(RUN_UID)["frontmatter"], events, ACTIVATION_UID)
        return engine.render_completion_report(
            ACTIVATION_UID, studio.run_dir, events, release_run_uid=RUN_UID,
            policy_state=policy_state)

    def freeze_gate(self, studio: PolicySkipStudio):
        """The freeze gate as the F1 reader: this run's receipt rows filtered to
        the ACTIVE digest (the freeze tool's own filter), then
        `assert_ready_to_freeze` with the run's BOUND selection as `required`
        and `excluded`. The shipped freeze tool still calls the gate with no
        selection (the pre-F1 reader, which wants the fixed four and refuses a
        claim-policy row outright; `test_the_mode_rule_is_opt_in_and_that_is_a
        _disclosed_gap` pins that inversion) — wiring the bound selection into
        the freeze door is 5b's, so this helper is what the door WILL ask, not
        what it asks today. Returns (resolved set, None) or (None, refusal)."""
        engine = studio.engine
        events = engine.read_events(studio.run_dir)
        selection = rv.selection_from_verified_binding(
            engine.read_vault_entry(RUN_UID)["frontmatter"][rcc.RUN_POLICY_BINDING_KEY])
        raw = [row.get("data") or {} for row in events
               if row.get("event") == rv.RECEIPT_KIND
               and (row.get("data") or {}).get("release_run_uid") == RUN_UID
               and (row.get("data") or {}).get("candidate_sha256") == studio.sha]
        try:
            return rv.assert_ready_to_freeze(
                raw, RUN_UID, studio.sha,
                required=selection.selected, excluded=selection.excluded), None
        except rv.VerifyRefusal as exc:
            return None, str(exc)

    def projection(self, studio: PolicySkipStudio) -> dict:
        """run.state.json exactly as the engine writes it after an action, from disk."""
        engine = studio.engine
        entry = engine.read_vault_entry(RUN_UID)
        events = engine.read_events(studio.run_dir)
        engine.write_run_state_json(studio.run_dir, entry["frontmatter"],
                                    engine.derive_state(events), ACTIVATION_UID)
        return json.loads(
            (studio.run_dir / "run.state.json").read_text(encoding="utf-8"))

    def projection_with_policy_off(self, studio: PolicySkipStudio) -> dict:
        """The same projection with the policy view forced ABSENT: today's engine."""
        engine = studio.engine
        real = engine._policy_view
        engine._policy_view = lambda fm, events, raw, activation: engine.PolicyView(
            ra.PolicyContext(ra.CONTEXT_ABSENT), raw_step_status=raw)
        try:
            return self.projection(studio)
        finally:
            engine._policy_view = real

    # -- design r4.1 case 1: the mixed chain releases ----------------------

    def test_excluded_nodes_behind_an_executed_upstream_read_not_applicable(self):
        """Case 1. Patch in the live ledger's shape: release-harness is selected
        and ran on the active bytes; external-test and cold-walk are excluded
        and their exclusions materialized. Both read not_applicable and the
        freeze becomes eligible through the ordinary eligibility rule.

        Mutation that must turn it red: remove the resolver's
        SATISFIED_BY_POLICY dependency branch, or the overlay's upstream check.
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")
        state = self.projection(studio)
        self.assertEqual(state["step_status"][EXTERNAL], "not_applicable")
        self.assertEqual(state["step_status"][COLD], "not_applicable")
        self.assertIn(FREEZE, state["eligible_steps"])
        self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_VERIFIED)
        self.assertEqual(state["policy_nodes"][EXTERNAL]["state"],
                         rv.NODE_POLICY_SATISFIED)

    # -- cases 2 and 2b: a materialized exclusion never jumps a producer ---

    def test_an_unrun_upstream_keeps_excluded_nodes_and_the_freeze_blocked(self):
        """Cases 2 and 2b. Materialized exclusions do not jump an unrun producer.
        With release-harness never run (2), or full validation never run while
        release-harness is excluded too (2b), nothing is overlaid and the
        freeze is not eligible; the unrun producer is what is eligible.

        Mutation: drop the overlay's upstream condition (design §2 condition 4).
        """
        with self.subTest("2: release-harness unrun"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.materialize(studio, "external-test")
            self.materialize(studio, "cold-walk")
            state = self.projection(studio)
            self.assertEqual(state["step_status"][EXTERNAL], "declared")
            self.assertEqual(state["step_status"][COLD], "declared")
            self.assertNotIn(FREEZE, state["eligible_steps"])
            self.assertIn(HARNESS, state["eligible_steps"])
        with self.subTest("2b: full validation unrun, release-harness excluded too"):
            studio = self.chain("[patch]", ledger=LEDGER | {"release-harness"})
            for name in ("release-harness", "external-test", "cold-walk"):
                self.materialize(studio, name)
            state = self.projection(studio)
            for node in (HARNESS, EXTERNAL, COLD):
                self.assertEqual(state["step_status"][node], "declared", node)
            self.assertNotIn(FREEZE, state["eligible_steps"])
            self.assertIn(FULL, state["eligible_steps"])

    # -- case 2c: a rebuild retires the upstream's pass --------------------

    def test_a_rebuild_makes_an_upstream_pass_stale_and_eligibility_agrees(self):
        """Case 2c. Rows on candidate A, then the supported rebuild to B. The
        release-harness pass names retired bytes: it reads STALE with a
        reverify-step command, the exclusions recorded for A do not satisfy B,
        the freeze is not eligible, and step-start of external-test is refused
        rather than admitted on stale evidence.

        Mutation: move the digest clause out of the shared dependency rule, so
        eligibility accepts the stale `verified` the overlay rejects.
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")
        studio.rebuild_candidate(b"F1 step 5 rebuilt bytes")
        state = self.projection(studio)
        harness = state["policy_nodes"][HARNESS]
        self.assertEqual(harness["state"], rv.NODE_STALE)
        self.assertIn("reverify-step", harness["next_action"])
        self.assertEqual(state["step_status"][EXTERNAL], "declared")
        self.assertNotIn(EXTERNAL, state["eligible_steps"])
        self.assertNotIn(FREEZE, state["eligible_steps"])
        code, out, err = self.cli(studio, "step-start", EXTERNAL)
        self.assertNotEqual(code, 0, f"external-test started on stale upstream: {out}")

    # -- case 3: a dev run is exactly what it was -------------------------

    def test_a_dev_run_carrying_a_binding_row_is_exactly_what_it_was(self):
        """Case 3. A dev run whose frontmatter carries a byte-valid claims
        snapshot and whose journal carries a real binding row (copied from a
        release run of the same uids) reads ABSENT: no policy key, and the same
        step_status and eligible_steps as the run with the policy view forced
        off.

        Mutation: drop `bound_policy`'s pipeline-root check.
        """
        release = self.chain("[patch]")
        bound = [row for row in release.rows()
                 if row.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT]
        self.assertEqual(len(bound), 1, "precondition: the release run bound")
        dev = self.chain("[patch]", pipeline=s4.DEV_PIPELINE_UID)
        rows = dev.rows()
        self.assertFalse(
            any(row.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT for row in rows),
            "bootstrap binds nothing for a dev run")
        (dev.run_dir / "run.jsonl").write_text(
            "\n".join(json.dumps(row) for row in [bound[0]] + rows) + "\n",
            encoding="utf-8")
        self.executed(dev, "full-validator")
        state = self.projection(dev)
        self.assertNotIn("policy_context", state)
        self.assertNotIn("policy_nodes", state)
        forced = self.projection_with_policy_off(dev)
        for key in ("step_status", "eligible_steps", "skip_authorizations"):
            self.assertEqual(state[key], forced[key], key)

    # -- cases 5 and 6, at the projection ---------------------------------

    def test_the_projection_names_each_answer_and_the_context(self):
        """Cases 5 and 6, as the walker reads them. Under patch, release-harness
        is selected (its three-agent contract is unqualified, §3): APPLICABLE
        with no command. The excluded pair read POLICY_PENDING, each with the
        command that materializes it. A run that never bound projects
        UNVERIFIABLE with bootstrap's reason and no per-node answers; a pre-F1
        run projects neither key.

        Mutation: project policy_nodes for a context that is not VERIFIED, or
        drop the next action from a pending node.
        """
        with self.subTest("verified, nothing materialized"):
            state = self.projection(self.chain("[patch]"))
            nodes = state["policy_nodes"]
            self.assertEqual(nodes[HARNESS]["state"], rv.NODE_APPLICABLE)
            self.assertIsNone(nodes[HARNESS]["next_action"])
            for node, name in ((EXTERNAL, "external-test"), (COLD, "cold-walk")):
                self.assertEqual(nodes[node]["state"], rv.NODE_POLICY_PENDING)
                self.assertIn(f"apply-policy-skip {name}", nodes[node]["next_action"])
        with self.subTest("never bound"):
            studio = self.chain("[patch]", plan_edits={"status: locked": "status: design"})
            state = self.projection(studio)
            self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_UNVERIFIABLE)
            self.assertIn("binds only from", state["policy_context"]["reason"])
            self.assertNotIn("policy_nodes", state)
        with self.subTest("pre-F1"):
            state = self.projection(self.chain(None))
            self.assertNotIn("policy_context", state)
            self.assertNotIn("policy_nodes", state)

    # -- Argus r4.1 correction 4: the deliberate-execution path ------------

    def test_a_not_applicable_node_can_still_be_run_on_purpose(self):
        """Argus r4.1 correction 4, the narrow deliberate-execution path.

        An overlaid node refuses an ordinary step-start and says how to run it
        anyway. With --deliberate it starts, the event says so, and the node
        leaves the overlay because its raw status is no longer `declared`.
        --deliberate on an ordinary step refuses: the flag would claim a
        deliberateness that start does not have.

        Mutation: accept --deliberate on any step, or drop the overlay's
        raw-status condition.
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.assertEqual(self.projection(studio)["step_status"][EXTERNAL],
                         "not_applicable", "precondition: overlaid")

        code, out, err = self.cli(studio, "step-start", EXTERNAL)
        self.assertNotEqual(code, 0, "an overlaid node must not start by accident")
        self.assertIn("--deliberate", f"{out}{err}")

        code, out, err = self.cli(studio, "step-start", "--deliberate", COLD)
        self.assertNotEqual(code, 0, f"--deliberate on an ordinary step: {out}")
        self.assertIn("applies only to a step that is NOT APPLICABLE", f"{out}{err}")

        code, out, err = self.cli(studio, "step-start", "--deliberate", EXTERNAL)
        self.assertEqual(code, 0, f"a deliberate start must succeed: {out}{err}")
        started = [row for row in studio.rows()
                   if row.get("event") == "step_started" and row.get("step") == EXTERNAL]
        self.assertEqual(len(started), 1)
        self.assertTrue(started[0]["data"].get("deliberate"))
        self.assertEqual(self.projection(studio)["step_status"][EXTERNAL], "started")

    # -- case 4: a known failure is never excluded away --------------------

    def test_a_fail_on_an_excluded_instrument_blocks_in_every_order(self):
        """Case 4. A FAIL on external-test, an instrument the policy excludes,
        is BLOCKED whatever order it lands in: after the policy row, or alone
        (where the writer also refuses to write a row over it). Nothing is
        overlaid and the freeze is not eligible. §2: "An unresolved FAIL blocks
        automatic policy exclusion."

        Mutation: map a FAIL winner to POLICY_SATISFIED in node_applicability.
        """
        with self.subTest("policy row, then a FAIL"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.executed(studio, "release-harness")
            self.materialize(studio, "external-test")
            studio.plant_receipt("external-test", "fail", ts="2026-09-12T23:59:59Z")
            state = self.projection(studio)
            self.assertEqual(state["policy_nodes"][EXTERNAL]["state"], rv.NODE_BLOCKED)
            self.assertEqual(state["step_status"][EXTERNAL], "declared")
            self.assertNotIn(FREEZE, state["eligible_steps"])
        with self.subTest("a FAIL alone, and the writer refuses over it"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.executed(studio, "release-harness")
            studio.plant_receipt("external-test", "fail", ts="2026-09-12T02:00:00Z")
            code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
            self.assertNotEqual(code, 0, f"a row over a known FAIL: {out}")
            state = self.projection(studio)
            self.assertEqual(state["policy_nodes"][EXTERNAL]["state"], rv.NODE_BLOCKED)
            self.assertEqual(state["step_status"][EXTERNAL], "declared")

    # -- case 8: an excusal outlives a rebuild ------------------------------

    def test_an_excusal_reads_excused_after_a_rebuild_and_blocks_the_writer(self):
        """Case 8. A person excuses external-test (the ordered skip chain), then
        the candidate is rebuilt, so the excusal's receipt names retired bytes.
        The completion report, handed the overlaid state, still reads EXCUSED,
        because it checks authorized-skip status before anything receipt-based
        (§4); and the writer refuses a policy row, because the journal already
        says a person chose not to look.

        The projection reads the same fact (critic B's B1, 2026-09-12): the
        node is STALE with the command that re-records the excusal for the new
        bytes, never POLICY_PENDING with the very command the writer refuses.

        Mutation: have the report read node_applicability (or receipts) before
        step status, or drop the writer's raw-status guard.
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.excuse(studio, EXTERNAL, reason="the external tester is away")
        studio.rebuild_candidate(b"F1 step 5 case 8 rebuilt bytes")

        engine = studio.engine
        events = engine.read_events(studio.run_dir)
        policy_state = engine._derive_policy_state(
            engine.read_vault_entry(RUN_UID)["frontmatter"], events, ACTIVATION_UID)
        report = engine.render_completion_report(
            ACTIVATION_UID, studio.run_dir, events, release_run_uid=RUN_UID,
            policy_state=policy_state)
        self.assertIn(f"{EXTERNAL} — excused", report)

        stale = self.projection(studio)["policy_nodes"][EXTERNAL]
        self.assertEqual(stale["state"], rv.NODE_STALE,
                         "the projection reads authorized-skip status first (§4)")
        self.assertIn(f"--actor <who re-records it> apply-skip {EXTERNAL}", stale["next_action"])

        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertNotEqual(code, 0, f"a policy row over a person's excusal: {out}")
        self.assertIn("already excused it", f"{out}{err}")

    # -- case 8b: an excused node is carried past a rebuild (B1) -------------

    def test_an_excused_node_is_carried_past_a_rebuild_to_the_freeze_gate(self):
        """Case 8b, critic B's B1 (2026-09-12): the engine's real projection,
        carried to the freeze gate.

        [2026-09-20, f015578a82ba: this case also drove the real walker three
        times and asserted where it halted. The walker was deleted with the old
        release path and those three legs went with it. Every claim below about
        the PROJECTION, the re-record, the policy report and the gate is about
        kept code and still runs; the prose that follows is left as written, so
        "walk 1/2/3" now reads as history.]

        The selected pair pass on candidate A; a person excuses external-test
        through the ordered skip chain; the candidate is rebuilt to B; the
        selected pair re-earn their passes on B, so only the excusal still names
        retired bytes. The projection reads external-test STALE — excused, by
        whom, under which authorization span — with `apply-skip <node>` as its
        next action, the command that re-records the same excusal against the
        active bytes. The freeze gate, called as the freeze tool calls it,
        refuses, naming external-test. Walk 1 halts at external-test naming the
        re-record; run, it exits 0, appends one excusal receipt on B carrying
        the SAME authorization span, and the node reads EXCUSED from history.
        Walk 2 halts at cold-walk naming its materialize command; run, the
        freeze becomes eligible; walk 3 completes; and the freeze gate resolves
        all four instruments with external-test excused by name.

        The control: with the engine's authorized-skip read forced empty, the
        same node reads BLOCKED with `reverify-step` and the walk halts on it
        naming that instead — the vouching is what turns the halt into the
        re-record. The deadlock itself (POLICY_PENDING with `apply-policy-skip`,
        which exits 4 on a skipped node; case 8 still asserts the refusal) is
        unrepresentable once the `skipped` arms exist, so it is pinned as the
        mutation that removes them. The first cut of this fix (EXCUSED, no next
        action) walked clean and then could not freeze; three critics measured
        that and it is why the gate is asserted here.

        Mutation that must turn it red: in `_policy_view`, stop handing
        `authorized_skips` to `node_applicability` (walk 1 halts naming
        reverify-step); drop the `skipped` arms from `node_applicability` (walk
        1 halts on the deadlock's command); or drop the excusal's `apply-skip`
        next action from the STALE row (walk 1 halts naming no command).
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.excuse(studio, EXTERNAL, reason="the external tester is away")
        studio.rebuild_candidate(b"F1 step 5 case 8b rebuilt bytes")
        self.executed(studio, "full-validator", ts="2026-09-12T03:10:00Z")
        self.executed(studio, "release-harness", ts="2026-09-12T03:10:01Z")

        state = self.projection(studio)
        stale = state["policy_nodes"][EXTERNAL]
        self.assertEqual(stale["state"], rv.NODE_STALE)
        self.assertIn(
            f"--activation-uid {ACTIVATION_UID} --actor <who re-records it> apply-skip {EXTERNAL}",
            stale["next_action"])
        self.assertIn("excused by mike-maziarz (skip_authorization@", stale["reason"])
        self.assertEqual(state["step_status"][EXTERNAL], "skipped")
        for node in (FULL, HARNESS):
            self.assertEqual(state["policy_nodes"][node]["state"], rv.NODE_EXECUTED, node)
        self.assertNotIn(FREEZE, state["eligible_steps"])
        resolved, refusal = self.freeze_gate(studio)
        self.assertIsNone(resolved, "the freeze gate passed with no excusal on the active bytes")
        self.assertIn("external-test", refusal)
        self.assertIn(f"{EXTERNAL} — excused / skipped (authorized; not yet recorded for these bytes)",
                      self.policy_report(studio),
                      "the report vouched for the excusal without saying it is not on these bytes")

        with self.subTest("a second skip-request does not orphan the standing authorization"):
            code, out, err = self.cli(studio, "skip-request", EXTERNAL,
                                      "--reason", "re-record for the rebuilt bytes")
            self.assertEqual(code, 0, f"{out}{err}")
            still = self.projection(studio)["policy_nodes"][EXTERNAL]
            self.assertEqual(still["state"], rv.NODE_STALE,
                             "one extra request de-authorized a standing excusal")
            self.assertIn(f"apply-skip {EXTERNAL}", still["next_action"])

        engine = studio.engine
        real = engine._authorized_skips
        engine._authorized_skips = lambda *args, **kwargs: {}
        try:
            with self.subTest("control: with the authorized-skip read forced empty, no re-record is offered"):
                unvouched = self.projection(studio)["policy_nodes"][EXTERNAL]
                self.assertEqual(unvouched["state"], rv.NODE_BLOCKED)
                self.assertIn(f"reverify-step {EXTERNAL}", unvouched["next_action"])
                self.assertNotIn("apply-skip", unvouched["next_action"].replace("apply-policy-skip", ""))
        finally:
            engine._authorized_skips = real
        self.projection(studio)

        with self.subTest("the re-record: the same excusal, the same span, the new bytes"):
            code, out, err = self.cli(studio, "apply-skip", EXTERNAL)
            self.assertEqual(code, 0, f"{out}{err}")
            self.assertIn(f"already_skipped:{EXTERNAL}", out)
            state = self.projection(studio)
            excused = state["policy_nodes"][EXTERNAL]
            self.assertEqual(excused["state"], rv.NODE_EXCUSED)
            self.assertIsNone(excused["next_action"])
            self.assertEqual(state["step_status"][EXTERNAL], "skipped")
            rows = [e["data"] for e in studio.engine.read_events(studio.run_dir)
                    if e.get("event") == rv.RECEIPT_KIND
                    and e["data"].get("instrument") == "external-test"]
            self.assertEqual([r["candidate_sha256"] == studio.sha for r in rows], [False, True])
            self.assertEqual(len({r["evidence_ref"] for r in rows}), 1,
                             "the re-record names a different authorization than the excusal")
            self.assertEqual(state["policy_nodes"][COLD]["state"], rv.NODE_POLICY_PENDING)
            report = self.policy_report(studio)
            self.assertIn(f"{EXTERNAL} — excused / skipped (authorized)", report)
            self.assertNotIn("not yet recorded for these bytes", report)

        with self.subTest("cold-walk materialized: the freeze is eligible and the gate resolves"):
            self.materialize(studio, "cold-walk")
            state = self.projection(studio)
            self.assertEqual(state["step_status"][COLD], "not_applicable")
            self.assertIn(FREEZE, state["eligible_steps"])
            resolved, refusal = self.freeze_gate(studio)
            self.assertIsNone(refusal, refusal)
            self.assertEqual(sorted(resolved), sorted(rv.INSTRUMENTS))
            self.assertEqual(resolved["external-test"].verdict, "skipped")
            self.assertEqual(resolved["external-test"].authorized_by, "mike-maziarz")

    # -- case 8c: a skip nobody authorized is BLOCKED, naming its repair -----

    def test_an_unauthorized_skip_projects_blocked_naming_reverify_and_the_report_agrees(self):
        """Case 8c. Three journals no CLI path writes (`apply-skip` requires the
        ordered chain and `authorize-skip` a named authorizer): a bare
        `step_skipped`; an authorization with no request before it; an ordered
        chain whose authorization names nobody. Each projects external-test
        BLOCKED with `reverify-step <node>` — the repair Argus's recovery
        boundary names, since reverify accepts a skipped step — and the real
        walk halts AT that node naming it, because a node that names a command
        halts whatever its state. The completion report does not print the node
        as excused: report and projection read the one predicate, the
        resolver's ordered, named chain (before this the report read
        derive_state's `skip_authorizations` and called two of these three
        "excused (authorized)"). Downstream, UNAUTHORIZED_SKIP holds: cold-walk's
        exclusion, once recorded, is not overlaid, the freeze is not eligible,
        and the writer still refuses a policy row. Nothing claims it ran.

        Mutations that must turn it red: let an unvouched `skipped` node fall
        through to the selection's answer; vouch from the status without the
        resolver (the first two shapes); vouch an unnamed authorizer (the
        third); stop the walker halting on a commanded node; put the report
        back on `skip_authorizations` (the second and third shapes' report
        line).
        """
        def bare(studio):
            studio.append_raw({"event": "step_skipped", "ts": "2026-09-12T01:30:00Z",
                               "actor": ACTOR, "step": EXTERNAL, "schema_version": 2,
                               "trace_id": ACTIVATION_UID, "data": {}})

        def authorized_without_a_request(studio):
            studio.append_raw({"event": "skip_authorization", "ts": "2026-09-12T01:30:00Z",
                               "actor": ACTOR, "step": EXTERNAL, "schema_version": 2,
                               "span_id": "deadbeef00000001", "trace_id": ACTIVATION_UID,
                               "data": {"step_id": EXTERNAL, "authorized_by": "mike-maziarz",
                                        "conditions": ""}})
            studio.append_raw({"event": "step_skipped", "ts": "2026-09-12T01:30:01Z",
                               "actor": ACTOR, "step": EXTERNAL, "schema_version": 2,
                               "trace_id": ACTIVATION_UID,
                               "data": {"disposition": "skip_with_authorization",
                                        "skip_authorization_span_id": "deadbeef00000001"}})

        def ordered_but_unnamed(studio):
            studio.append_raw({"event": "skip_request", "ts": "2026-09-12T01:30:00Z",
                               "actor": ACTOR, "step": EXTERNAL, "schema_version": 2,
                               "span_id": "aaaa000000000001", "trace_id": ACTIVATION_UID,
                               "data": {"step_id": EXTERNAL, "requested_by": ACTOR,
                                        "reason": "edited in"}})
            studio.append_raw({"event": "skip_authorization", "ts": "2026-09-12T01:30:01Z",
                               "actor": ACTOR, "step": EXTERNAL, "schema_version": 2,
                               "span_id": "aaaa000000000002", "parent_span_id": "aaaa000000000001",
                               "trace_id": ACTIVATION_UID,
                               "data": {"step_id": EXTERNAL, "authorized_by": "",
                                        "conditions": ""}})
            studio.append_raw({"event": "step_skipped", "ts": "2026-09-12T01:30:02Z",
                               "actor": ACTOR, "step": EXTERNAL, "schema_version": 2,
                               "trace_id": ACTIVATION_UID,
                               "data": {"disposition": "skip_with_authorization",
                                        "skip_authorization_span_id": "aaaa000000000002"}})

        def bare_with_a_planted_receipt(studio):
            #: A valid excusal ROW on the active digest with no chain behind it: a
            #: receipt is derived from the chain by the writer, so a row without
            #: one is a planted claim. History-first must not vouch for it.
            bare(studio)
            studio.plant_receipt("external-test", "skipped", ts="2026-09-12T01:31:00Z",
                                 authorized_by="mike-maziarz")

        for label, edit in (("bare step_skipped", bare),
                            ("authorization with no request", authorized_without_a_request),
                            ("ordered chain, nobody named", ordered_but_unnamed),
                            ("bare step_skipped with a planted excusal receipt on these bytes",
                             bare_with_a_planted_receipt)):
            with self.subTest(label):
                studio = self.chain("[patch]")
                self.executed(studio, "full-validator")
                self.executed(studio, "release-harness")
                edit(studio)

                state = self.projection(studio)
                blocked = state["policy_nodes"][EXTERNAL]
                self.assertEqual(blocked["state"], rv.NODE_BLOCKED)
                self.assertIn(f"reverify-step {EXTERNAL}", blocked["next_action"])
                self.assertIn("ordered, named authorization", blocked["reason"])
                self.assertEqual(state["step_status"][EXTERNAL], "skipped")
                report = self.policy_report(studio)
                self.assertNotIn(f"{EXTERNAL} — excused", report,
                                 "the report vouched for a skip the projection refused")
                self.assertIn(f"{EXTERNAL} — skipped (unauthorized)", report,
                              "the report said nothing about a skip the journal records")
                code, out, err = self.cli(studio, "complete-workflow")
                self.assertNotEqual(code, 0, "the completion gate closed over an unauthorized skip")
                self.assertIn(EXTERNAL, f"{out}{err}",
                              "the completion gate did not name the unauthorized skip")

                self.materialize(studio, "cold-walk")
                state = self.projection(studio)
                self.assertEqual(state["step_status"][COLD], "declared",
                                 "an unauthorized skip upstream satisfies nothing")
                self.assertNotIn(FREEZE, state["eligible_steps"])
                code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
                self.assertNotEqual(code, 0, f"a policy row beside an unauthorized skip: {out}")

        with self.subTest("the projected repair runs: reverify-step re-opens the node"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.executed(studio, "release-harness")
            bare(studio)
            code, out, err = self.cli(studio, "reverify-step", EXTERNAL,
                                      "--actor", ACTOR, "--reason", "a skip nobody authorized")
            self.assertEqual(code, 0, f"the projected repair refused: {out}{err}")
            state = self.projection(studio)
            self.assertEqual(state["step_status"][EXTERNAL], "declared")
            self.assertEqual(state["policy_nodes"][EXTERNAL]["state"], rv.NODE_POLICY_PENDING)

    # -- case 8d: the writer refuses a policy row over a completion ---------

    def test_the_writer_refuses_a_policy_row_over_a_completion(self):
        """Case 8d (the B1 review's blast-radius critic, 2026-09-12). The
        raw-status guard refused started, failed, skipped and verified, and
        not `completed`: a vc:false instrument that ran and finished took a
        policy row beside its completion, "nobody needed to look" written over
        "someone looked and finished" — F1 §2's conflation in the opposite
        direction from B1. It refuses now, and names the M1 ruling rather than
        deciding it.

        Mutation: drop `completed` from the guard's tuple in
        `action_apply_policy_skip`.
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        for event, ts in (("step_started", "2026-09-12T01:30:00Z"),
                          ("step_completed", "2026-09-12T01:31:00Z")):
            studio.append_raw({"event": event, "ts": ts, "actor": ACTOR, "step": EXTERNAL,
                               "schema_version": 2, "trace_id": ACTIVATION_UID, "data": {}})
        state = self.projection(studio)
        self.assertEqual(state["step_status"][EXTERNAL], "completed")
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertNotEqual(code, 0, f"a policy row over a completion: {out}")
        self.assertIn("already completed", f"{out}{err}")

        #: v3 (the blast-radius verifier): the guard alone re-created B1 for
        #: `completed` — the projection still commanded the refused command. The
        #: node now reads STALE with NO command, naming the open ruling, and the
        #: walk halts on it saying no command was named, before and after a rebuild.
        for label, rebuild in (("before any rebuild", False), ("after a rebuild", True)):
            with self.subTest(label):
                if rebuild:
                    studio.rebuild_candidate(b"F1 step 5 case 8d rebuilt bytes")
                    self.executed(studio, "full-validator", ts="2026-09-12T03:10:00Z")
                    self.executed(studio, "release-harness", ts="2026-09-12T03:10:01Z")
                completed = self.projection(studio)["policy_nodes"][EXTERNAL]
                self.assertEqual(completed["state"], rv.NODE_STALE)
                self.assertIsNone(completed["next_action"],
                                  "a command was offered for a completed node; the writer refuses it")
                self.assertIn("open ruling", completed["reason"])

    # -- case 8f: a FAIL on the shipping bytes blocks its own node ------------

    def test_a_fail_on_the_active_bytes_blocks_its_own_node_with_no_command(self):
        """[2026-09-20, f015578a82ba: renamed from `..._halts_the_walk_on_its_own_node`.
        The walker's halt was the second half of this case and went with the
        walker; the projection it halted ON is kept code and is what stays.]

        Case 8f (the v2 blast-radius verifier). release-harness passed on the
        active bytes, then a FAIL row landed on the SAME bytes: the node is
        BLOCKED with no command (a failure's way on is a cure and a re-run, or
        the ordered excusal; not one command) and its raw status is still the
        terminal `verified`. Before v3 the walk recorded it already done and
        halted three steps later on unrelated judgment work; the freeze door was
        the first thing to refuse. Every BLOCKED node halts the walk now.

        Mutation: drop BLOCKED from the walker's POLICY_HALT_NODE_STATES.
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        studio.plant_receipt("release-harness", "fail", ts="2026-09-12T01:30:00Z")
        state = self.projection(studio)
        blocked = state["policy_nodes"][HARNESS]
        self.assertEqual(blocked["state"], rv.NODE_BLOCKED)
        self.assertIsNone(blocked["next_action"])
        self.assertIn("FAIL", blocked["reason"])
        self.assertEqual(state["step_status"][HARNESS], "verified")

    # -- case 8g: an excusal row no reader can validate is not "already recorded" --

    def test_an_unvalidatable_excusal_row_blocks_with_no_command(self):
        """Case 8g (the v2 findings-closed verifier). After the excusal and a
        rebuild, a `skipped` row for external-test lands on the NEW digest with
        no `evidence_ref`: the reader drops it as invalid, while the writer's
        idempotency scan matches it on four fields and would answer "already
        bound", writing nothing, exit 0 — so offering `apply-skip` here would be
        a command that never changes anything. The node reads BLOCKED with no
        command, naming the row, and the walk halts on it.

        Mutation: stop tracking a malformed `skipped` row in node_applicability
        (the node falls through to STALE with `apply-skip`).
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.excuse(studio, EXTERNAL, reason="the external tester is away")
        studio.rebuild_candidate(b"F1 step 5 case 8g rebuilt bytes")
        self.executed(studio, "full-validator", ts="2026-09-12T03:10:00Z")
        self.executed(studio, "release-harness", ts="2026-09-12T03:10:01Z")
        ts = "2026-09-12T03:11:00Z"
        studio.append_raw({"event": rv.RECEIPT_KIND, "ts": ts, "actor": ACTOR, "step": EXTERNAL,
                           "schema_version": 2, "trace_id": RUN_UID,
                           "data": {"receipt_kind": rv.RECEIPT_KIND, "instrument": "external-test",
                                    "release_run_uid": RUN_UID, "candidate_sha256": studio.sha,
                                    "verdict": "skipped", "executor_or_attester": "edited-in",
                                    "execution_mode": "human", "evidence_ref": "",
                                    "started_at": ts, "completed_at": ts,
                                    "authorized_by": "mike-maziarz"}})
        state = self.projection(studio)
        blocked = state["policy_nodes"][EXTERNAL]
        self.assertEqual(blocked["state"], rv.NODE_BLOCKED)
        self.assertIsNone(blocked["next_action"])
        self.assertIn("no reader can validate", blocked["reason"])

    # -- case 8h: the re-record honours the freeze and refuses to guess bytes --

    def test_apply_skip_honours_a_live_freeze_and_an_ambiguous_candidate_stream(self):
        """Case 8h (the v2 recovery verifier). The projection now names
        `apply-skip` as the re-record, so that door must carry the guards its
        sibling writer carries. Under a live package_frozen it refuses, naming
        the supersede; on a candidate stream with two live candidates it writes
        nothing and says so in a governed line rather than a stack trace.

        Mutations: drop the freeze guard from action_apply_skip; let
        _write_skip_excusal_receipt propagate PackageRefusal.
        """
        with self.subTest("a live freeze refuses the re-record"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.executed(studio, "release-harness")
            for argv in (("skip-request", EXTERNAL, "--reason", "the external tester is away"),
                         ("authorize-skip", EXTERNAL, "--authorized-by", "mike-maziarz")):
                code, out, err = self.cli(studio, *argv)
                self.assertEqual(code, 0, f"{argv[0]}: {out}{err}")
            studio.freeze()
            before = studio.journal_bytes()
            code, out, err = self.cli(studio, "apply-skip", EXTERNAL)
            self.assertNotEqual(code, 0, f"an excusal receipt landed under a live freeze: {out}")
            self.assertIn("package_frozen", f"{out}{err}")
            #: It named the supersede tool until that tool was deleted with the old
            #: release path; the refusal now says so instead of naming a missing tool.
            self.assertIn("retired with the old release path", f"{out}{err}")
            self.assertEqual(studio.journal_bytes(), before, "a refusal writes nothing")
        with self.subTest("two live candidates: a governed line, no receipt, no traceback"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.executed(studio, "release-harness")
            self.excuse(studio, EXTERNAL, reason="the external tester is away")
            second = studio.root / "tropo-9.9.9-second.zip"
            second.write_bytes(b"F1 step 5 case 8h second live candidate")
            import hashlib  # noqa: PLC0415
            studio.append_raw({
                "event": rp.CANDIDATE_BUILT_EVENT, "ts": "2026-09-12T03:00:00Z",
                "actor": ACTOR, "schema_version": 2, "trace_id": ACTIVATION_UID,
                "data": rp.candidate_built_payload(
                    studio.identity(), second, hashlib.sha256(second.read_bytes()).hexdigest(),
                    "9.9.9")})
            stale = self.projection(studio)["policy_nodes"][EXTERNAL]
            self.assertEqual(stale["state"], rv.NODE_STALE)
            self.assertIsNone(stale["next_action"])
            self.assertIn("no resolvable active candidate", stale["reason"])
            code, out, err = self.cli(studio, "apply-skip", EXTERNAL)
            self.assertNotIn("Traceback", f"{out}{err}")
            self.assertNotIn("UNEXPECTED ERROR", f"{out}{err}")
            self.assertIn("does not say which bytes are live", f"{out}{err}")

    # -- case 11: a node with its own history takes no policy row ----------

    def test_a_started_excluded_node_is_never_overlaid_and_names_its_way_back(self):
        """Case 11. External-test was started before its exclusion was
        recorded. It is never overlaid, and the writer refuses a policy row with
        the existing command that returns a wedged start to declared.

        Named seam (the B1 review, 2026-09-12): the projection still reads a
        started (or failed) excluded node with no rows on the active digest as
        POLICY_PENDING with `apply-policy-skip`, and that command refuses — the
        B1 shape for two more raw statuses. It is left so on purpose: whether a
        started node is wedged or legitimately running is not derivable from
        the journal, and a failure's way on (cure and re-run, or the ordered
        excusal) is not one command; the halt lands on the right node and the
        refusal names the way on, so the loop ends. Asserted here so the seam is
        measured, not remembered; extending §4's table to started/failed is put
        to Argus in the step 5a receipt.

        Mutation: drop the writer's raw-status guard, or the overlay's
        raw-status condition.
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        code, out, err = self.cli(studio, "step-start", EXTERNAL)
        self.assertEqual(code, 0, f"a pending exclusion is eligible, not advanced: {out}{err}")
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertNotEqual(code, 0, f"a policy row over a started node: {out}")
        self.assertIn("is 'started'", f"{out}{err}")
        self.assertIn("step-redeclare", f"{out}{err}")
        self.assertEqual(studio.journal_bytes(), before, "a refusal writes nothing")
        state = self.projection(studio)
        self.assertEqual(state["step_status"][EXTERNAL], "started")
        seam = state["policy_nodes"][EXTERNAL]
        self.assertEqual(seam["state"], rv.NODE_POLICY_PENDING,
                         "the started/failed twin of B1 moved; update the receipt's seam note")
        self.assertIn("apply-policy-skip external-test", seam["next_action"])

    # -- case 12 and its siblings: drift refuses, and names its way out ----

    def _drift_studio(self):
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        return studio

    def assert_drifted(self, studio, fragment: str):
        state = self.projection(studio)
        context = state["policy_context"]
        self.assertEqual(context["status"], ra.CONTEXT_DRIFTED)
        self.assertIn(fragment, context["reason"])
        self.assertIn("--abandon", context["recovery"])
        code, out, err = self.cli(studio, "step-start", HARNESS)
        self.assertNotEqual(code, 0, f"step-start on a drifted binding: {out}")
        self.assertIn("bound claim policy has drifted", f"{out}{err}")
        self.assertIn("--abandon", f"{out}{err}")

    def test_editing_the_claims_alone_after_bind_drifts_and_refuses(self):
        """Case 12. release_claims edited by hand after bind, binding and digest
        left as the lock wrote them. The snapshot no longer verifies: DRIFTED,
        step-start refuses, and both name the abandon-and-relock recovery.

        Mutation: compare only the stored digest (skip check_run_policy_binding).
        """
        studio = self._drift_studio()
        run_file = studio.files / f"{RUN_UID}.md"
        raw = run_file.read_text(encoding="utf-8")
        edited = raw.replace('release_claims: ["patch"]', 'release_claims: ["first-minute"]')
        self.assertNotEqual(edited, raw, "the plant must apply")
        run_file.write_text(edited, encoding="utf-8")
        self.assert_drifted(studio, "no longer verifies")

    def test_editing_the_binding_row_alone_drifts(self):
        """Case 12a. The binding row's required_legs edited in the journal, its
        stored hash left alone. The recomputed hash disagrees: DRIFTED.

        Mutation: trust the stored binding_sha256 instead of recomputing it.
        """
        studio = self._drift_studio()
        path = studio.run_dir / "run.jsonl"
        rows = studio.rows()
        for row in rows:
            if row.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT:
                row["data"]["required_legs"] = ["doc"]
        path.write_text("\n".join(json.dumps(row) for row in rows) + "\n",
                        encoding="utf-8")
        self.assert_drifted(studio, "edited after bootstrap")

    def test_a_consistent_re_render_without_a_new_bind_drifts(self):
        """Case 12c. The run re-rendered with different claims, binding and
        digest all consistent with each other, as a second lock would write
        them, but no new binding row: the event cross-check catches it.

        Mutation: drop the binding event's cross-check against the frontmatter.
        """
        studio = self._drift_studio()
        subs = {"activation": ACTIVATION_UID, "run": RUN_UID, "plan": s4.PLAN_UID,
                "folder": s4.RUN_FOLDER_NAME, "pipeline": "634913c2",
                "claims": s4._claim_snapshot("[first-minute]", "fresh-context", LEDGER),
                "locked_by": s4.LOCKED_BY}
        (studio.files / f"{RUN_UID}.md").write_text(s4.RUN_ENTRY % subs,
                                                     encoding="utf-8")
        self.assert_drifted(studio, "moved after the run bound them")

    def test_a_qualification_change_after_bind_moves_nothing_bound(self):
        """Case 12b. The live ledger loses cold-walk after bind. The BOUND view
        does not move: the binding still verifies and still excludes cold-walk
        (Q9: "no silent relaxation of the locked selection"). But a NEW row needs
        live qualification, and the writer's re-evaluation (selection_for_run,
        unchanged by step 5, design §7 step 3) now disagrees with the locked
        selection as a whole, so it refuses every new row, the still-qualified
        external-test included, and routes the release to invalidation.

        Measured, not designed: design case 12b says only that the de-qualified
        contract is refused. The projection meanwhile still hands both nodes an
        apply-policy-skip command it cannot read the ledger to withdraw; that
        seam is named in the step 5a receipt for Argus.

        Mutation: read the ledger at read time (re-evaluate the selection in
        the policy view), which moves the bound answer.
        """
        studio = self.chain("[patch]")
        studio.engine._current_qualification = (
            lambda vault_root: (frozenset({"external-test"}), {}))
        state = self.projection(studio)
        self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_VERIFIED)
        self.assertEqual(state["policy_nodes"][COLD]["state"], rv.NODE_POLICY_PENDING)
        #: The refusal comes from the writer's live re-evaluation
        #: (selection_for_run), which reads the lost qualification as the policy
        #: having moved after the lock and routes it to invalidation. Asserted
        #: by behaviour and by what it names, not by one layer's exact sentence.
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "cold-walk")
        self.assertNotEqual(code, 0, f"a row for a de-qualified contract: {out}")
        self.assertIn("cold-walk", err)
        self.assertIn("moved after the lock", err)
        self.assertEqual(studio.journal_bytes(), before, "a refusal writes nothing")
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertNotEqual(code, 0, "the moved evaluation refuses every new row")
        self.assertIn("moved after the lock", err)
        self.assertEqual(studio.journal_bytes(), before, "a refusal writes nothing")

    # -- Argus r4.1 correction 1: a person's excusal still satisfies -------

    def test_an_authorized_excusal_upstream_satisfies_and_an_unauthorized_one_does_not(self):
        """Argus r4.1 correction 1's causal case. A VERIFIED run; the selected
        release-harness is legitimately excused through the ordered skip chain;
        the excluded pair downstream is materialized. The excusal satisfies
        the dependency, with its authorization provenance, so both read
        not_applicable and the freeze is eligible. A skip with no authorization
        stays blocking. Neither case claims the instrument passed.

        Mutation: apply the digest clause to SATISFIED_BY_SKIP in the shared
        dependency rule (an excused instrument has no EXECUTED answer).
        """
        with self.subTest("authorized"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            for argv in (("skip-request", HARNESS, "--reason", "harness contract unqualified"),
                         ("authorize-skip", HARNESS, "--authorized-by", "mike-maziarz"),
                         ("apply-skip", HARNESS)):
                code, out, err = self.cli(studio, *argv)
                self.assertEqual(code, 0, f"{argv[0]}: {out}{err}")
            self.materialize(studio, "external-test")
            self.materialize(studio, "cold-walk")
            state = self.projection(studio)
            self.assertEqual(state["step_status"][HARNESS], "skipped")
            self.assertEqual(state["step_status"][EXTERNAL], "not_applicable")
            self.assertEqual(state["step_status"][COLD], "not_applicable")
            self.assertIn(FREEZE, state["eligible_steps"])
        with self.subTest("unauthorized"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            studio.append_raw({"event": "step_skipped", "ts": "2026-09-12T01:30:00Z",
                               "actor": ACTOR, "step": HARNESS, "schema_version": 2,
                               "trace_id": ACTIVATION_UID, "data": {}})
            self.materialize(studio, "external-test")
            self.materialize(studio, "cold-walk")
            state = self.projection(studio)
            self.assertEqual(state["step_status"][EXTERNAL], "declared")
            self.assertNotIn(FREEZE, state["eligible_steps"])

    # -- design r4.1 §3 point 4: the report reads the one status ------------

    def test_the_completion_report_reads_the_overlay_and_names_an_unbound_context(self):
        """The completion report, handed the policy-overlaid state, counts the
        overlaid nodes as not applicable from the ONE derived status, and a run
        that never bound says so under "Claim Policy" with bootstrap's reason.
        Without policy_state the report is exactly what it was.

        Mutation: ignore policy_state in render_completion_report.
        """
        def render(studio, *, threaded: bool) -> str:
            engine = studio.engine
            events = engine.read_events(studio.run_dir)
            kwargs = {"release_run_uid": RUN_UID}
            if threaded:
                kwargs["policy_state"] = engine._derive_policy_state(
                    engine.read_vault_entry(RUN_UID)["frontmatter"], events,
                    ACTIVATION_UID)
            return engine.render_completion_report(
                ACTIVATION_UID, studio.run_dir, events, **kwargs)

        with self.subTest("overlaid nodes"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.executed(studio, "release-harness")
            self.materialize(studio, "external-test")
            self.materialize(studio, "cold-walk")
            self.assertIn("Not applicable (claim policy): 2", render(studio, threaded=True))
        with self.subTest("a policy row whose upstream is unrun is not counted"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.materialize(studio, "external-test")
            self.assertNotIn("Not applicable (claim policy)", render(studio, threaded=True))
            self.assertIn("Not applicable (claim policy): 1", render(studio, threaded=False),
                          "precondition: the receipt-only reading counts it")
        with self.subTest("never bound"):
            studio = self.chain("[patch]", plan_edits={"status: locked": "status: design"})
            report = render(studio, threaded=True)
            self.assertIn("## Claim Policy", report)
            self.assertIn("UNVERIFIABLE", report)
            self.assertNotIn("## Claim Policy", render(studio, threaded=False))

    def test_a_deliberate_start_keeps_the_run_and_freeze_gates(self):
        """Critic A (T73 review), both reproduced before the fix. A deliberate
        start skips eligibility, so it must carry the two gates eligibility and
        the writer carry: the run must be active, and no package may be frozen
        (the freeze closed the evidence set; Argus Q8 wants the candidate
        invalidated first).

        Mutation: drop either check from action_step_start's deliberate path.
        """
        with self.subTest("a paused run"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.executed(studio, "release-harness")
            self.materialize(studio, "external-test")
            studio.append_raw({"event": "pause_started", "ts": "2026-09-12T05:00:00Z",
                               "actor": ACTOR, "schema_version": 2,
                               "trace_id": ACTIVATION_UID, "data": {"reason": "hold"}})
            code, out, err = self.cli(studio, "step-start", "--deliberate", EXTERNAL)
            self.assertNotEqual(code, 0, f"a deliberate start on a paused run: {out}")
            self.assertIn("'paused'", f"{out}{err}")
        with self.subTest("a frozen package"):
            studio = self.chain("[patch]")
            self.executed(studio, "full-validator")
            self.executed(studio, "release-harness")
            self.materialize(studio, "external-test")
            studio.freeze()
            code, out, err = self.cli(studio, "step-start", "--deliberate", EXTERNAL)
            self.assertNotEqual(code, 0, f"a deliberate start after the freeze: {out}")
            self.assertIn("package_frozen", f"{out}{err}")
            self.assertIn("retired with the old release path", f"{out}{err}")

    # -- case 9: the criterion kind, through the real verifier -------------

    def criterion_chain(self, claims="[patch]") -> PolicySkipStudio:
        """The release chain with ONE criterion edge added, and nothing else.

        External-test (excluded under patch) authors `triggered_test_spec.uid
        exists`, the creation-shaped form that gives a step ownership of that
        handle in `build_producer_ownership`. The freeze CONSUMES the same
        handle (`.status == done`, a consumer check, so it claims no ownership
        of its own) and declares no verification_command, which is what routes
        `verify-step` into `_evaluate_criteria_with_obligations` rather than
        into the command branch. That is the whole synthetic graph design case 9
        asks for: one criterion whose producer the bound policy excluded.
        """
        decls = chain_declarations()
        decls[EXTERNAL] = _decl(EXTERNAL, vc=False)
        decls[EXTERNAL]["depends_on_steps"] = [HARNESS]
        decls[EXTERNAL]["exit_criteria"] = ["triggered_test_spec.uid exists"]
        decls[FREEZE] = _decl(FREEZE, vc=True, command=None)
        decls[FREEZE]["depends_on_steps"] = [COLD]
        decls[FREEZE]["exit_criteria"] = ["triggered_test_spec.status == done"]
        studio = PolicySkipStudio(claims, declarations=decls)
        self.addCleanup(studio.cleanup)
        studio.use_ledger(LEDGER)
        return studio

    def test_a_criterion_whose_producer_the_policy_excluded_passes_through_verify_step(self):
        """Case 9, through the REAL verifier: `verify-step` on a step whose exit
        criterion consults a handle owned by an instrument the bound policy made
        not_applicable. The resolver's SATISFIED_BY_POLICY reaches
        `per_criterion` in the receipt the engine actually writes: the row reads
        `pass` for control flow, names the producer and the claim policy in its
        rationale, and says `claimed_present: false` — applicability is not
        artifact presence (F1 ruling §1). The criterion is EXCLUDED from
        coverage and the overall rationale says so rather than hiding it, and
        the step reaches `verified` on that receipt.

        The control is the same graph with the SAME producer excused by a person
        through the ordered skip chain instead of excluded by the policy: the
        identical criterion then resolves `waived_by_skip` with an
        authorized-skip basis, not `satisfied_by_policy`. The disposition tracks
        the producer's actual status and provenance; it is not a blanket pass
        this graph would have earned anyway.

        Mutations that must turn it red: drop the NOT_APPLICABLE_STATUS arm from
        `resolve_obligation`'s criterion kind (the row falls through to
        UNSATISFIED and the receipt reads `fail`); count policy-carried criteria
        in `exit_criteria_coverage` (action_verify_step's `policy_carried`
        block), which moves the coverage off 1.0 and drops the rationale.
        """
        studio = self.criterion_chain()
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")
        state = self.projection(studio)
        self.assertEqual(state["step_status"][EXTERNAL], "not_applicable")
        self.assertEqual(state["step_status"][COLD], "not_applicable")
        self.assertIn(FREEZE, state["eligible_steps"],
                      "precondition: the consumer is startable behind the excluded pair")

        for argv in (("step-start", FREEZE),
                     ("step-complete", FREEZE, "--artifact-links", "toy.md")):
            code, out, err = self.cli(studio, *argv)
            self.assertEqual(code, 0, f"{argv[0]}: {out}{err}")
        code, out, err = self.cli(studio, "verify-step", FREEZE)
        self.assertEqual(code, 0, f"verify-step refused: {out}{err}")

        receipts = [row["data"] for row in studio.rows()
                    if row.get("event") == "verification_receipt"
                    and row.get("step") == FREEZE]
        self.assertEqual(len(receipts), 1, "one receipt for one verification")
        data = receipts[0]
        self.assertEqual(data["verdict"], "pass")
        self.assertEqual(len(data["per_criterion"]), 1)
        row = data["per_criterion"][0]
        self.assertEqual(row["verdict"], "pass")
        self.assertEqual(row["disposition"], "satisfied_by_policy")
        self.assertEqual(row["producer_step"], EXTERNAL)
        self.assertEqual(row["consumer_step"], FREEZE)
        self.assertEqual(row["basis"], "claim-policy")
        self.assertFalse(row["claimed_present"],
                         "a policy-carried criterion must never claim the artifact present")
        self.assertIn("bound claim policy", row["rationale"])
        self.assertIn("carried by claim policy, not counted in coverage",
                      data["overall_rationale"])
        self.assertEqual(data["rubric_scores"]["exit_criteria_coverage"], 1.0)
        self.assertEqual(self.projection(studio)["step_status"][FREEZE], "verified")

        with self.subTest("control: the producer un-excused, the same criterion fails"):
            control = self.criterion_chain()
            self.executed(control, "full-validator")
            self.executed(control, "release-harness")
            self.excuse(control, EXTERNAL, reason="so the consumer can start at all")
            self.materialize(control, "cold-walk")
            self.assertEqual(self.projection(control)["step_status"][EXTERNAL], "skipped",
                             "the control's producer is excused, not policy-carried")
            for argv in (("step-start", FREEZE),
                         ("step-complete", FREEZE, "--artifact-links", "toy.md"),
                         ("verify-step", FREEZE)):
                code, out, err = self.cli(control, *argv)
                self.assertEqual(code, 0, f"{argv[0]}: {out}{err}")
            control_row = [r["data"] for r in control.rows()
                           if r.get("event") == "verification_receipt"
                           and r.get("step") == FREEZE][0]["per_criterion"][0]
            self.assertEqual(control_row["disposition"], "waived_by_skip",
                             "an excused producer is not a policy-carried one")
            self.assertNotEqual(control_row.get("basis"), "claim-policy")

    # -- B3: the completion gate accepts not_applicable, and drift refuses --

    def test_complete_workflow_closes_over_not_applicable_and_names_it_when_unmaterialized(self):
        """B3, both directions, through `main()`'s own complete-workflow.

        The gate (`action_complete_workflow`'s `assert_all_steps_verified`) reads
        a step as terminal when it is verified, an authorized skip, OR carries
        the overlay's derived `not_applicable`. On the run where external-test
        and cold-walk are materialized under the bound policy and every other
        declared step is verified, complete-workflow SUCCEEDS and writes
        `workflow_complete`.

        The control is the same run with neither exclusion materialized: the
        gate BLOCKS, exits 5, and names bc6b17ec and c6b61fb9 — the two nodes
        the success path carried. So the success is caused by the
        `not_applicable` arm and nothing else.

        Mutation that must turn it red: drop `or status ==
        _obligations.NOT_APPLICABLE_STATUS` from the B3 unverified list.
        """
        studio = self.criterion_chain()
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")
        for argv in (("step-start", FREEZE),
                     ("step-complete", FREEZE, "--artifact-links", "toy.md"),
                     ("verify-step", FREEZE)):
            code, out, err = self.cli(studio, *argv)
            self.assertEqual(code, 0, f"{argv[0]}: {out}{err}")
        state = self.projection(studio)
        self.assertEqual(
            [state["step_status"][uid] for uid in (FULL, HARNESS, EXTERNAL, COLD, FREEZE)],
            ["verified", "verified", "not_applicable", "not_applicable", "verified"])

        code, out, err = self.cli(studio, "complete-workflow")
        self.assertEqual(code, 0, f"the completion gate refused: {out}{err}")
        self.assertIn("workflow_complete", out)
        self.assertNotIn("assert_all_steps_verified", f"{out}{err}")
        self.assertTrue(any(row.get("event") == "workflow_complete"
                            for row in studio.rows()),
                        "complete-workflow reported success and journalled nothing")

        with self.subTest("control: nothing materialized, the gate names both nodes"):
            control = self.criterion_chain()
            self.executed(control, "full-validator")
            self.executed(control, "release-harness")
            code, out, err = self.cli(control, "complete-workflow")
            self.assertEqual(code, 5, f"the gate closed over two unrun nodes: {out}{err}")
            printed = f"{out}{err}"
            self.assertIn("assert_all_steps_verified", printed)
            for uid in (EXTERNAL, COLD):
                self.assertIn(uid, printed)
            self.assertFalse(any(row.get("event") == "workflow_complete"
                                 for row in control.rows()))

    def test_complete_workflow_refuses_a_drifted_binding_in_its_parseable_blocked_form(self):
        """Case 12's completion half. `release_claims` edited by hand after the
        bind: the context reads DRIFTED, and complete-workflow refuses BEFORE
        the B3 gate in the `BLOCKED:` form on BOTH streams, exiting 5, because
        `tropo-build-release.py` greps stdout for that prefix — a ContractError
        traceback would be invisible to it. The refusal names the drift and its
        recovery, and the journal is byte-identical afterwards.

        Mutation that must turn it red: drop the `_refuse_if_policy_drifted`
        call from `action_complete_workflow` (or let it raise rather than
        printing `BLOCKED:` and exiting 5).
        """
        studio = self.criterion_chain()
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")
        for argv in (("step-start", FREEZE),
                     ("step-complete", FREEZE, "--artifact-links", "toy.md"),
                     ("verify-step", FREEZE)):
            code, out, err = self.cli(studio, *argv)
            self.assertEqual(code, 0, f"{argv[0]}: {out}{err}")

        run_file = studio.files / f"{RUN_UID}.md"
        raw = run_file.read_text(encoding="utf-8")
        edited = raw.replace('release_claims: ["patch"]', 'release_claims: ["first-minute"]')
        self.assertNotEqual(edited, raw, "the plant must apply")
        run_file.write_text(edited, encoding="utf-8")
        self.assertEqual(self.projection(studio)["policy_context"]["status"],
                         ra.CONTEXT_DRIFTED)

        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "complete-workflow")
        self.assertEqual(code, 5, f"a drifted binding closed the workflow: {out}{err}")
        for stream, name in ((out, "stdout"), (err, "stderr")):
            self.assertTrue(stream.strip().startswith("BLOCKED:"),
                            f"{name} does not start with the parseable prefix: {stream!r}")
            self.assertIn("bound claim policy has drifted", stream)
            self.assertIn("--abandon", stream)
        self.assertEqual(studio.journal_bytes(), before, "a refusal writes nothing")
        self.assertFalse(any(row.get("event") == "workflow_complete"
                             for row in studio.rows()))

    # -- terminal-verify discloses what the policy carried ------------------

    def test_terminal_verify_discloses_the_policy_carried_steps_apart_from_its_gaps(self):
        """Terminal policy disclosure. `terminal-verify` resolves every declared
        step through the obligation resolver's `step` kind; a not_applicable node
        answers SATISFIED_BY_POLICY, which is terminal but is NOT a pass anybody
        earned. The verifier_findings event therefore carries a separate
        `policy_carried` list naming exactly those steps, they are absent from
        `gaps`, and they count in `step_completion_coverage` — while a genuinely
        un-run step is still a gap in the same event, so the two kinds are told
        apart on one run.

        The `complete` verdict is not reachable here: a passing terminal verdict
        binds to one 40-hex tested-tree SHA (0a0a6777 AC3) and a throwaway
        studio is not a git worktree, so `assert_one_unchanged_tested_sha`
        refuses before any policy code runs. That gate is orthogonal to this
        disclosure, which is written before it.

        Mutation that must turn it red: delete the `if policy_carried:
        data["policy_carried"] = policy_carried` lines in
        `action_terminal_verify`; or drop SATISFIED_BY_POLICY from its terminal
        dispositions, which moves both nodes into `gaps`.
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")

        code, out, err = self.cli(studio, "terminal-verify")
        self.assertEqual(code, 0, f"terminal-verify refused: {out}{err}")
        findings = [row["data"] for row in studio.rows()
                    if row.get("event") == "verifier_findings"]
        self.assertEqual(len(findings), 1, "one terminal verification")
        data = findings[0]
        self.assertEqual(
            sorted(row["step_id"] for row in data["policy_carried"]), sorted([EXTERNAL, COLD]))
        self.assertEqual({row["disposition"] for row in data["policy_carried"]},
                         {"satisfied_by_policy"})
        self.assertEqual([row["step_id"] for row in data["gaps"]], [FREEZE],
                         "the un-run freeze is the only gap; the policy pair are not gaps")
        self.assertEqual(data["verdict"], "incomplete_gaps")
        self.assertEqual(data["rubric_scores"]["step_completion_coverage"], 4 / 5)
        self.assertEqual(data["skip_carried"], [],
                         "nobody excused these; the two kinds must not be conflated")

        with self.subTest("control: un-materialized, the same two nodes are gaps"):
            control = self.chain("[patch]")
            self.executed(control, "full-validator")
            self.executed(control, "release-harness")
            code, out, err = self.cli(control, "terminal-verify")
            self.assertEqual(code, 0, f"terminal-verify refused: {out}{err}")
            data = [row["data"] for row in control.rows()
                    if row.get("event") == "verifier_findings"][0]
            self.assertNotIn("policy_carried", data)
            self.assertEqual(sorted(row["step_id"] for row in data["gaps"]),
                             sorted([EXTERNAL, COLD, FREEZE]))

    # -- case 13: the REAL historical run, with its own copier --------------

    def test_the_real_historical_release_run_reads_exactly_what_it_did(self):
        """Case 13, against the REAL `d445af8b` — the release run of 2026-08-27,
        its own journal (81 rows), its own entries and its own recorded
        `run.state.json`, copied into a throwaway studio by
        test_derive_state_receipt_parity's own fixture set and folded by an
        isolated engine whose VAULT_ROOT is that studio.

        It carries no F1 frontmatter field, so `bound_policy` reads ABSENT and
        `policy_projection` writes NEITHER optional key. Today's engine
        reproduces that run's recorded `step_status` and `eligible_steps`
        exactly, and its whole projection is byte-identical to the same
        projection with the policy view forced ABSENT. A real pre-F1 release
        run, re-folded by the F1 engine, is unchanged.

        Mutation that must turn it red: drop `bound_policy`'s ABSENT check for a
        run with no F1 fields (or make `policy_projection` emit
        `policy_context` for an ABSENT context), which puts a policy key on
        every historical release run's state file.
        """
        parity = s4._PARITY
        tmp = Path(tempfile.mkdtemp(prefix="f1-s5-d445af8b-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        engine = s4._load_isolated_engine(tmp)
        for path in parity.FIXTURES.glob("*.md"):
            shutil.copy(path, tmp / "vault" / "files" / path.name)
        run_dir = tmp / "vault" / "pipeline-runs" / parity.REAL_RUN_FOLDER
        run_dir.mkdir(parents=True)
        for name in ("run.jsonl", "run.state.json"):
            shutil.copy(parity.FIXTURES / name, run_dir / name)
        recorded = json.loads((run_dir / "run.state.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["pipeline_uid"], engine.RELEASE_PIPELINE_ROOT_UID,
                         "precondition: this is a real RELEASE run, not a dev one")

        fm = engine.read_vault_entry("d445af8b")["frontmatter"]
        for key in ("release_claims", rcc.RUN_POLICY_BINDING_KEY,
                    rcc.RUN_POLICY_BINDING_DIGEST_KEY, rv.RUN_SELECTED_INSTRUMENTS_KEY):
            self.assertNotIn(key, fm, "precondition: the historical run carries no F1 field")
        events = engine.read_events(run_dir)
        self.assertEqual(
            engine._policy_view(fm, events, recorded["step_status"],
                                parity.REAL_ACTIVATION_UID).context.status,
            ra.CONTEXT_ABSENT)

        engine.write_run_state_json(run_dir, fm, engine.derive_state(events),
                                    parity.REAL_ACTIVATION_UID)
        live = json.loads((run_dir / "run.state.json").read_text(encoding="utf-8"))
        self.assertNotIn("policy_context", live)
        self.assertNotIn("policy_nodes", live)
        self.assertEqual(live["step_status"], recorded["step_status"],
                         "the F1 engine re-graded a real historical release run")
        self.assertEqual(live["eligible_steps"], recorded["eligible_steps"])
        self.assertEqual(live["skip_authorizations"], recorded["skip_authorizations"])

        real = engine._policy_view
        engine._policy_view = lambda fm_, ev_, raw, act: engine.PolicyView(
            ra.PolicyContext(ra.CONTEXT_ABSENT), raw_step_status=raw)
        try:
            engine.write_run_state_json(run_dir, fm, engine.derive_state(events),
                                        parity.REAL_ACTIVATION_UID)
            forced = json.loads((run_dir / "run.state.json").read_text(encoding="utf-8"))
        finally:
            engine._policy_view = real
        self.assertEqual(live, forced,
                         "the real historical run differs from the forced-ABSENT baseline")

    # -- design r4.1 §3: the one wrapper -----------------------------------

    def test_every_derivation_reaches_decisions_through_the_policy_wrapper(self):
        """Design r4.1 §3. A derive_state() result that reaches a decision
        without the policy wrapper is a reader that never sees not_applicable.
        Every call in the engine must be handed straight to write_run_state_json
        (which overlays it) or sit inside _derive_policy_state.

        Mutation: restore `state = derive_state(events)` in load_run.
        """
        path = s4.TOOLS / "9e7003b1.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        offenders = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "derive_state"):
                continue
            parent = parents.get(node)
            if (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name)
                    and parent.func.id == "write_run_state_json"):
                continue
            enclosing = parent
            while enclosing is not None and not isinstance(enclosing, ast.FunctionDef):
                enclosing = parents.get(enclosing)
            if enclosing is not None and enclosing.name == "_derive_policy_state":
                continue
            # 8f6cb4580b (Argus A195): recognising a closed v3 run with no state file reads the replay's closure
            # evidence and its diagnostic, writes nothing, and never consults applicability. That is allowed ONLY while
            # it stays inside that boundary: no blanket exemption (Argus A228, f015b65d77e8).
            if enclosing is not None and enclosing.name == "_recognize_from_replay":
                broken = replay_boundary_offenders(enclosing)
                if not broken:
                    continue
                offenders.extend(f"_recognize_from_replay left its boundary: {why}" for why in broken)
                continue
            offenders.append(f"line {node.lineno} in {getattr(enclosing, 'name', '?')}")
        self.assertEqual(offenders, [],
                         "derive_state() reaches a decision without the policy wrapper")

    def test_the_replay_boundary_check_names_a_replay_that_reads_applicability_or_decides(self):
        """The control for the boundary above: a replay that reads anything but the closure evidence and its diagnostic,
        or hands the raw state on, is named; the real shape is not."""
        def fn(body: str):
            return ast.parse("def _recognize_from_replay(events, result):\n" + body).body[0]
        good = fn("    state = derive_state(events)\n    e = state.get('release_close')\n"
                  "    d = state.get('release_close_diagnostic') or 'x'\n    return state['release_close']\n")
        self.assertEqual(replay_boundary_offenders(good), [])
        for label, body in (
                ("applicability", "    state = derive_state(events)\n    return state.get('policy_view')\n"),
                ("a step's status", "    state = derive_state(events)\n    return state['step_status']\n"),
                ("the state handed to a decision", "    state = derive_state(events)\n"
                                                    "    return compute_eligible_steps(state, {})\n"),
                ("an attribute", "    state = derive_state(events)\n    return state.keys()\n"),
                ("a computed key", "    state = derive_state(events)\n    return state.get(KEY)\n"),
                ("no longer bound to a name", "    return derive_state(events).get('release_close')\n"),
                *((f"a second raw call: {second}", "    state = derive_state(events)\n"
                                                   "    e = state.get('release_close')\n    " + second + "\n")
                  for second in ("x = compute_eligible_steps(derive_state(events), {})",
                                 "x = derive_state(events)['step_status']",
                                 "derive_state(events).get('policy_view')",
                                 "x = (raw := derive_state(events))['step_status']",
                                 "raw: dict = derive_state(events)",
                                 "raw, y = derive_state(events), None",
                                 "result['raw'] = derive_state(events)",
                                 "peek = lambda: derive_state(events)"))):
            with self.subTest(label):
                self.assertTrue(replay_boundary_offenders(fn(body)), f"{label} was not named")

    # -- Argus's correction 1 (t75-execution-direction.md; skeptic record 147) --

    def test_the_run_entrys_pipeline_field_cannot_unbind_a_release(self):
        """A bound release run stays a release run when its entry's mutable
        `pipeline` field moves.

        Skeptic record 147, reproduced through the real `main()`: full-validator
        raw `verified` with no receipt on the active bytes makes `step-start
        release-harness` refuse (exit 4, a STALE upstream). Editing ONLY the run
        entry's `pipeline` to the dev root made the same command exit 0 — the
        binding reader answered ABSENT before counting a single binding event,
        and a bound release became ordinary, unprotected execution. Now the
        release/dev decision is made against the ACTIVATION entry's own pipeline
        (the lock wrote it; bootstrap gates on it), so the moved field reads
        DRIFTED: the same step-start refuses naming the moved entry, writes
        nothing, and the projection says DRIFTED with the recovery.

        Controls: the untouched release run reads VERIFIED (the precondition
        here); a genuine dev run with a copied binding row reads ABSENT and
        keeps ordinary behaviour (`test_a_dev_run_carrying_a_binding_row_is_
        exactly_what_it_was` above, whose activation now declares the dev
        pipeline, as a real dev activation does).

        Mutation: pass `declared_pipeline_uid=None` from `_policy_view` (the
        entry-only rule): the edited run reads ABSENT and step-start exits 0.
        """
        studio = self.chain("[patch]")
        studio.append_raw({"event": "verification_receipt", "ts": "2026-09-12T01:00:00Z",
                           "actor": ACTOR, "step": FULL, "schema_version": 2,
                           "trace_id": ACTIVATION_UID, "data": {"verdict": "pass"}})
        self.assertEqual(self.projection(studio)["policy_context"]["status"],
                         ra.CONTEXT_VERIFIED, "precondition: the release run is bound")
        code, out, err = self.cli(studio, "step-start", HARNESS)
        self.assertEqual(code, 4, f"precondition: a stale upstream refuses: {out}{err}")
        before = studio.journal_bytes()

        entry = studio.files / f"{RUN_UID}.md"
        text = entry.read_text(encoding="utf-8")
        self.assertEqual(text.count("pipeline: 634913c2"), 1, "the fixture's run entry moved")
        entry.write_text(text.replace("pipeline: 634913c2",
                                      f"pipeline: {s4.DEV_PIPELINE_UID}", 1),
                         encoding="utf-8")

        code, out, err = self.cli(studio, "step-start", HARNESS)
        self.assertNotEqual(code, 0, "a moved pipeline field let a bound release advance")
        self.assertIn("drifted", (out + err).lower())
        self.assertIn("the entry moved after bootstrap", out + err)
        self.assertEqual(studio.journal_bytes(), before, "the refused start wrote nothing")
        state = self.projection(studio)
        self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_DRIFTED)
        self.assertIn("declared under the release pipeline", state["policy_context"]["reason"])
        self.assertTrue(state["policy_context"]["recovery"], "DRIFTED names its recovery")
        self.assertNotIn("policy_nodes", state, "a drifted run projects no per-node answers")


    # -- A179 item 3: truthful policy-only report and pure preview ----------

    def verified_freeze(self, *criteria: str) -> PolicySkipStudio:
        """A policy-bound run carried to a REAL `verify-step` on the freeze node.

        The selected pair execute on the active bytes, both excluded instruments
        are materialized through `apply-policy-skip`, and the freeze is started,
        completed and verified through `main()` — so its per_criterion rows are
        the ones the production verifier wrote, dispositions and all, not rows
        this file composed.
        """
        studio = self.chain(
            "[patch]",
            declarations=criterion_graph_declarations(freeze_criteria=criteria))
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")
        #: The one criterion here that IS examined, and passes on substrate.
        studio.append_raw({"event": "test_aggregate", "ts": "2026-09-12T03:00:00Z",
                           "actor": ACTOR, "schema_version": 2,
                           "trace_id": ACTIVATION_UID, "data": {"cases": 1}})
        for argv in (("step-start", FREEZE),
                     ("step-complete", FREEZE, "--artifact-links", "none"),
                     ("verify-step", FREEZE)):
            code, out, err = self.cli(studio, *argv)
            self.assertEqual(code, 0, f"{argv[0]} {FREEZE}: {out}{err}")
        return studio

    def freeze_block(self, report: str) -> list:
        """The report's lines for the freeze node, up to the next blank line."""
        lines = report.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith(f"### ")
                     and FREEZE in line)
        end = lines.index("", start)
        return lines[start:end]

    def test_a_pure_preview_of_the_report_writes_nothing(self):
        """Case 7 (design r4.1 §8), A179 item 3's second half.

        `render_completion_report(..., write=False)` returns the string and
        touches NOTHING — measured by `tree_hash`, every file under the studio
        root by sha256, the same standard `--dry-run` is held to, because
        journal-and-state equality cannot see a write to a governed entry or a
        report in some other run folder. The positive control comes second: the
        default still writes, and writes exactly what it returned, so a preview
        that simply broke rendering cannot pass this.

        Mutation: make render(write=False) write (drop the `if write:` guard).
        """
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.executed(studio, "release-harness")
        self.materialize(studio, "external-test")
        self.materialize(studio, "cold-walk")
        engine = studio.engine
        events = engine.read_events(studio.run_dir)
        policy_state = engine._derive_policy_state(
            engine.read_vault_entry(RUN_UID)["frontmatter"], events, ACTIVATION_UID)

        report_path = studio.run_dir / "completion-report.md"
        self.assertFalse(report_path.exists(),
                         "precondition: nothing has rendered this run's report yet")
        before = studio.tree_hash()

        preview = engine.render_completion_report(
            ACTIVATION_UID, studio.run_dir, events, release_run_uid=RUN_UID,
            policy_state=policy_state, write=False)

        self.assertIn("## Summary", preview, "the preview returned no report")
        self.assertFalse(report_path.exists(),
                         "write=False wrote completion-report.md")
        self.assertEqual(studio.tree_hash(), before,
                         "write=False produced on-disk writes somewhere in the studio")

        written = engine.render_completion_report(
            ACTIVATION_UID, studio.run_dir, events, release_run_uid=RUN_UID,
            policy_state=policy_state)
        self.assertEqual(report_path.read_text(encoding="utf-8"), written,
                         "control: the default must still write what it returns")

    def test_a_wholly_policy_carried_step_reads_not_applicable_and_no_coverage(self):
        """A179 item 3: "Render NOT APPLICABLE / NOT RUN per criterion, zero
        examined criteria as coverage N/A, and keep policy satisfaction separate
        from execution."

        The freeze's one criterion is carried by the bound policy — nothing ran
        and nobody excused it. Measured before this correction, on this exact
        fixture, the report said

            - Criteria declared: 1  Coverage: 100%
              ✓ `triggered_test_spec.uid populated` → pass

        the same two glyphs an examined, passing criterion prints.
        `rubric_scores.exit_criteria_coverage` still stores 1.0 for its other
        readers, and is asserted here so the compatibility ratio is pinned as
        INTERNAL rather than quietly deleted — it just may not be displayed.

        Mutation: print the ratio again (`Coverage: {coverage:.0%}`) in the
        bound-context branch.
        """
        studio = self.verified_freeze("triggered_test_spec.uid populated")
        report = self.policy_report(studio)
        block = self.freeze_block(report)

        self.assertIn(
            "  — `triggered_test_spec.uid populated` → NOT APPLICABLE (claim policy)",
            block)
        self.assertIn(
            "- Criteria declared: 1  Coverage: N/A (0 examined; 1 carried by claim policy)",
            block)
        self.assertNotIn("Coverage: 100%", report,
                         "zero examined criteria was presented as full coverage")
        self.assertIn("- Criteria carried by claim policy: 1", report)
        self.assertIn("- Not applicable (claim policy): 2", report,
                      "the STEP count and the CRITERION count are separate facts")

        receipt = [row["data"] for row in studio.rows()
                   if row.get("event") == "verification_receipt"
                   and row.get("step") == FREEZE][-1]
        self.assertEqual(receipt["rubric_scores"]["exit_criteria_coverage"], 1.0,
                         "the compatibility ratio must stay in the receipt data")
        self.assertEqual(
            [c["disposition"] for c in receipt["per_criterion"]],
            ["satisfied_by_policy"],
            "precondition: the REAL verifier produced the policy disposition")

    def test_coverage_counts_the_examined_criterion_and_not_the_carried_one(self):
        """A179 item 3: coverage is a fraction of EXAMINED criteria.

        One criterion examined and passing, one carried by the bound policy,
        side by side on one step. The honest line is 1/1: one criterion was
        looked at and it passed. 2/2 would claim the policy-carried one was
        examined; 1/2 would claim it failed. The stored ratio is 1.0 either way,
        which is why it cannot be the displayed number.

        Mutation: count the carried criterion (drop the SATISFIED_BY_POLICY
        branch in `_criterion_truth`, so it falls through to the examined arm).
        """
        studio = self.verified_freeze("aggregate: cases == 1",
                                      "triggered_test_spec.uid populated")
        block = self.freeze_block(self.policy_report(studio))

        self.assertIn("- Criteria declared: 2  Coverage: 1/1", block)
        self.assertIn("  ✓ `aggregate: cases == 1` → pass", block)
        self.assertIn(
            "  — `triggered_test_spec.uid populated` → NOT APPLICABLE (claim policy)",
            block)
        for wrong in ("Coverage: 2/2", "Coverage: 1/2", "Coverage: 100%"):
            self.assertNotIn(wrong, "\n".join(block))

    def test_a_declared_criterion_the_verifier_never_examined_reads_not_run(self):
        """A179 item 3's third disposition, and the one that is not about policy
        at all. One report, both halves, from one real run.

        release-harness is `verified` on a receipt that carries no per-criterion
        evidence at all — the ordinary shape for an instrument whose verdict
        comes from its own execution — so the criterion it DECLARED was never
        examined by anything. Before this it rendered as nothing under a line
        reading Coverage: 0%, which said the step had criteria and covered none
        of them without ever saying which. It now reads NOT RUN, and the
        coverage line says there was nothing to take a fraction of.

        The freeze in the same report is the control: a criterion that WAS
        examined keeps its ✓, its verdict and a real 1/1, so a renderer that
        simply stopped trusting per-criterion rows fails here.

        Mutation: render an unmatched declared criterion as ✓/pass, or drop the
        not_run arm so it vanishes again.
        """
        studio = self.verified_freeze("aggregate: cases == 1")
        report = self.policy_report(studio)
        lines = report.splitlines()
        start = next(i for i, line in enumerate(lines)
                     if line.startswith("### ") and HARNESS in line)
        harness = lines[start:lines.index("", start)]

        self.assertIn("  ? `the toy check passes` → NOT RUN", harness)
        self.assertIn(
            "- Criteria declared: 1  Coverage: N/A (0 examined; 0 carried by claim policy)",
            harness)

        freeze = self.freeze_block(report)
        self.assertIn("  ✓ `aggregate: cases == 1` → pass", freeze)
        self.assertIn("- Criteria declared: 1  Coverage: 1/1", freeze)
        self.assertNotIn("Criteria carried by claim policy", report,
                         "nothing here was carried by the policy at criterion level")

    def test_a_dev_runs_report_is_byte_identical_under_an_absent_context(self):
        """A179 item 3's hard constraint: a run with no claim policy renders the
        report it rendered before this correction, byte for byte.

        The half that needed a test is THIS one. `policy_state=None` — every
        caller before step 5 — is already pinned causally by
        `f1_s4_cases.test_the_default_drops_every_release_receipt_conservatively`
        and `..._a_run_with_nothing_skipped_renders_no_disclosure_section`, and
        the dev pipeline end to end by `test_derive_state_receipt_parity.py`;
        those are cited, not copied (A179 item 4 refuses mirrored tests). But a
        DEV run closed by the real `action_complete_workflow` is handed a
        policy_state whose context is ABSENT, so `policy_state is not None`
        alone would let the new rendering into every dev report in the Studio,
        and nothing measured that. Here the two renders of one dev run — with
        the ABSENT context and with nothing — are compared byte for byte, with
        only `Generated:` normalized, the same normalization §8 uses.

        Mutation: drop the `_bound_status != "ABSENT"` half of the gate.
        """
        studio = self.chain("[patch]", pipeline=s4.DEV_PIPELINE_UID)
        self.executed(studio, "full-validator")
        engine = studio.engine
        events = engine.read_events(studio.run_dir)
        policy_state = engine._derive_policy_state(
            engine.read_vault_entry(RUN_UID)["frontmatter"], events, ACTIVATION_UID)
        self.assertEqual(policy_state["policy_view"].context.status, ra.CONTEXT_ABSENT,
                         "precondition: a dev run's bound context is ABSENT")

        def render(**kw) -> str:
            text = engine.render_completion_report(
                ACTIVATION_UID, studio.run_dir, events, release_run_uid=RUN_UID,
                write=False, **kw)
            return "\n".join(line for line in text.splitlines()
                             if not line.startswith("Generated:"))

        self.assertEqual(render(policy_state=policy_state), render(),
                         "an ABSENT context changed a dev run's report")
        self.assertNotIn("NOT RUN", render(policy_state=policy_state))
        self.assertIn("Coverage: 0%", render(policy_state=policy_state),
                      "precondition: this run's report has a coverage line to change")


class PolicyOverlay(PolicyOverlayCases, unittest.TestCase):
    """Runs these cases alone: python3 -B vault/tools/tests/f1_s5_cases.py"""


if __name__ == "__main__":
    unittest.main()
