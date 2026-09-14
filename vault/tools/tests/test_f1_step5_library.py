#!/usr/bin/env python3
"""F1 build-plan step 5a — the pure library layer, proven before it is wired.

Design: agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md (r4.1),
authorized by Argus A179's r4.1 review (PROCEED 5a, 2026-09-12).

Covers, with no engine and no disk:
  * pipeline_obligations — the three SATISFIED_BY_POLICY branches and the
    criterion row's distinction fields (added ONLY for that disposition);
  * release_verify — required_legs_for / required_legs agreement, and
    selection_from_verified_binding;
  * release_applicability — binding_payload's bind checks and bound_policy's
    four outcomes, every DRIFTED path Argus's corrections name included.

Each test states the mutation that must turn it red. Run standalone:
    python3 -B vault/tools/tests/test_f1_step5_library.py -v
"""
from __future__ import annotations

import copy
import hashlib
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import pipeline_obligations as po  # noqa: E402
from lib import release_applicability as ra  # noqa: E402
from lib import release_capsule_contract as rcc  # noqa: E402
from lib import release_verify as rv  # noqa: E402

ROOT = "634913c2"
RUN = "f15a5001"
ACT = "f15a5002"
PLAN = "f15a5003"
LEDGER = frozenset({"external-test", "cold-walk"})


def run_frontmatter(claims=("patch",), ledger=LEDGER, return_mode="fresh-context"):
    """A run snapshot as the lock writes it, derived through the canonical readers."""
    sel = rv.select_instruments(list(claims), qualified=ledger, return_mode=return_mode)
    binding = rv.policy_binding(sel)
    decl = hashlib.sha256(f"decl:{RUN}".encode()).hexdigest()
    return {
        "uid": RUN, "type": "pipeline-run", "pipeline": ROOT,
        "release_plan_uid": PLAN,
        rv.RUN_CLAIMS_KEY: list(sel.claims),
        rv.RUN_RETURN_MODE_KEY: return_mode,
        rv.RUN_EFFECTIVE_RETURN_MODE_KEY: sel.effective_return_mode,
        rv.RUN_POLICY_VERSION_KEY: sel.policy_version,
        rv.RUN_SELECTED_INSTRUMENTS_KEY: list(sel.selected),
        "declaration_digest": decl,
        rcc.RUN_POLICY_BINDING_KEY: binding,
        rcc.RUN_POLICY_BINDING_DIGEST_KEY: rcc.policy_binding_digest(decl, binding, PLAN),
    }


def plan_frontmatter(**over):
    fm = {"uid": PLAN, "type": "release-plan", "status": "locked",
          "release_pipeline_run_uid": RUN, "locked_by": "mike-maziarz",
          "locked_at": "2026-09-12"}
    fm.update(over)
    return fm


def bind(fm=None, plan=None):
    fm = fm if fm is not None else run_frontmatter()
    payload, reason = ra.binding_payload(
        fm, plan if plan is not None else plan_frontmatter(),
        activation_uid=ACT, run_uid=RUN, release_root_uid=ROOT)
    return payload, reason


def bound_event(payload, trace=ACT):
    return {"event": ra.POLICY_CONTEXT_BOUND_EVENT, "trace_id": trace,
            "data": copy.deepcopy(payload)}


def read(events, fm=None, activation=ACT, run=RUN):
    return ra.bound_policy(events, fm if fm is not None else run_frontmatter(),
                           activation_uid=activation, run_uid=run,
                           release_root_uid=ROOT)


class ResolverPolicyBranches(unittest.TestCase):
    """Mutation: delete any one NOT_APPLICABLE_STATUS branch → its test goes red."""

    def _replay(self):
        return po.build_activation_replay_index([], {}, ACT)

    def test_step_kind(self):
        obl = po.resolve_obligation(kind="step", replay=self._replay(),
                                    step_status={"n1": po.NOT_APPLICABLE_STATUS},
                                    consumer_step="n1", producer_step="n1")
        self.assertEqual(obl["disposition"], po.SATISFIED_BY_POLICY)

    def test_dependency_kind(self):
        obl = po.resolve_obligation(kind="dependency", replay=self._replay(),
                                    step_status={"p": po.NOT_APPLICABLE_STATUS},
                                    consumer_step="c", producer_step="p")
        self.assertEqual(obl["disposition"], po.SATISFIED_BY_POLICY)

    def test_criterion_kind(self):
        obl = po.resolve_obligation(kind="criterion", replay=self._replay(),
                                    step_status={"p": po.NOT_APPLICABLE_STATUS},
                                    consumer_step="c", producer_step="p",
                                    criterion="triggered_test_spec.uid exists",
                                    raw_verdict="fail")
        self.assertEqual(obl["disposition"], po.SATISFIED_BY_POLICY)

    def test_a_declared_producer_is_still_unsatisfied(self):
        """Control: the branch keys on the derived status, not on anything else."""
        obl = po.resolve_obligation(kind="dependency", replay=self._replay(),
                                    step_status={"p": "declared"},
                                    consumer_step="c", producer_step="p")
        self.assertEqual(obl["disposition"], po.UNSATISFIED)


class CriterionRowShape(unittest.TestCase):
    """Ruling §1: satisfied for control flow, never execution/excusal/presence."""

    def test_policy_row_carries_its_distinctions(self):
        row = po.criterion_result_from_obligation({
            "disposition": po.SATISFIED_BY_POLICY, "criterion": "x",
            "producer_step": "p", "consumer_step": "c",
            "authorization_span_id": None, "rationale": "r"})
        self.assertEqual(row["verdict"], "pass")
        self.assertEqual(row["applicability"], "not_applicable")
        self.assertEqual(row["basis"], "claim-policy")
        self.assertIs(row["claimed_present"], False)
        self.assertIsNone(row["authorization_span_id"])

    def test_every_other_row_is_byte_identical(self):
        """Mutation: add the three keys to every row → this goes red."""
        for disposition in (po.SATISFIED, po.SATISFIED_BY_SKIP, po.WAIVED_BY_SKIP,
                            po.UNSATISFIED, po.UNAUTHORIZED_SKIP):
            row = po.criterion_result_from_obligation({"disposition": disposition})
            self.assertEqual(
                sorted(row), sorted(["criterion", "verdict", "disposition",
                                     "producer_step", "consumer_step",
                                     "authorization_span_id", "rationale",
                                     "substrate_state_at_check"]), disposition)


class LegsRule(unittest.TestCase):
    def test_one_rule_two_entry_points(self):
        """Mutation: give required_legs its own rule again → disagreement shows."""
        for claims in (["patch"], ["first-minute"], ["machinery"],
                       ["first-minute", "machinery"]):
            sel = rv.select_instruments(claims, qualified=LEDGER)
            self.assertEqual(rv.required_legs(sel),
                             rv.required_legs_for(sel.claims, sel.historical), claims)
        self.assertEqual(rv.required_legs_for(["patch"], False), ())
        self.assertEqual(rv.required_legs_for([], True), rv.RELEASE_LEGS)


class SelectionFromBinding(unittest.TestCase):
    def test_round_trip_matches_the_evaluated_selection(self):
        sel = rv.select_instruments(["patch"], qualified=LEDGER)
        back = rv.selection_from_verified_binding(rv.policy_binding(sel))
        self.assertEqual((back.selected, back.excluded, back.claims,
                          back.policy_version, back.historical),
                         (sel.selected, sel.excluded, sel.claims,
                          sel.policy_version, sel.historical))
        self.assertEqual(rv.omitted_instrument_nodes(back),
                         rv.omitted_instrument_nodes(sel))

    def test_malformed_bindings_refuse(self):
        good = rv.policy_binding(rv.select_instruments(["patch"], qualified=LEDGER))
        missing = dict(good)
        missing.pop("selected_instruments")
        with self.assertRaises(rv.VerifyRefusal):
            rv.selection_from_verified_binding(missing)
        overlap = dict(good)
        overlap["policy_excluded_instruments"] = list(good["selected_instruments"])
        with self.assertRaises(rv.VerifyRefusal):
            rv.selection_from_verified_binding(overlap)


class BindAtBootstrap(unittest.TestCase):
    def test_a_locked_run_binds_the_locks_answer(self):
        payload, reason = bind()
        self.assertIsNone(reason)
        fm = run_frontmatter()
        self.assertEqual(payload["selected"], fm[rv.RUN_SELECTED_INSTRUMENTS_KEY])
        self.assertEqual(payload["excluded"],
                         fm[rcc.RUN_POLICY_BINDING_KEY]["policy_excluded_instruments"])
        self.assertEqual(payload["required_legs"], [])
        self.assertEqual(payload["lock_record"]["locked_by"], "mike-maziarz")
        self.assertEqual(payload["binding_sha256"], ra.canonical_binding_sha(payload))

    def test_post_lock_plan_states_still_bind(self):
        """Argus Q11: a plan in active/build/done is still a lock record."""
        for status in ("active", "build", "done"):
            payload, reason = bind(plan=plan_frontmatter(status=status))
            self.assertIsNone(reason, status)

    def test_bind_failures_are_named(self):
        """Mutation: drop any one lock-record check → its subtest goes red."""
        cases = {
            "pre-lock status": plan_frontmatter(status="specify"),
            "wrong type": plan_frontmatter(type="design-spec"),
            "another run": plan_frontmatter(release_pipeline_run_uid="f15adead"),
            "empty locked_by": plan_frontmatter(locked_by=""),
            "placeholder locked_by": plan_frontmatter(
                locked_by="<!-- REQUIRED: who locked it -->"),
            "no locked_at": plan_frontmatter(locked_at=""),
        }
        for label, plan in cases.items():
            with self.subTest(label):
                payload, reason = bind(plan=plan)
                self.assertIsNone(payload)
                self.assertTrue(reason)

    def test_an_edited_snapshot_does_not_bind(self):
        fm = run_frontmatter()
        fm[rv.RUN_CLAIMS_KEY] = ["machinery"]
        payload, reason = bind(fm=fm)
        self.assertIsNone(payload)
        self.assertIn("does not verify", reason)


class BoundPolicyReader(unittest.TestCase):
    def setUp(self):
        self.payload, reason = bind()
        self.assertIsNone(reason)

    def test_verified(self):
        ctx = read([bound_event(self.payload)])
        self.assertEqual(ctx.status, ra.CONTEXT_VERIFIED, ctx.reason)
        self.assertEqual(ctx.binding["excluded"], self.payload["excluded"])

    def test_absent_for_a_dev_run_and_a_pre_f1_run(self):
        dev = run_frontmatter()
        dev["pipeline"] = "5a4337ff"
        self.assertEqual(read([bound_event(self.payload)], fm=dev).status,
                         ra.CONTEXT_ABSENT)
        pre = {"uid": RUN, "pipeline": ROOT, "release_plan_uid": PLAN}
        self.assertEqual(read([], fm=pre).status, ra.CONTEXT_ABSENT)

    def test_unverifiable_is_named(self):
        unbound = {"event": ra.POLICY_CONTEXT_UNBOUND_EVENT, "trace_id": ACT,
                   "data": {"reason": "plan names another run"}}
        ctx = read([unbound])
        self.assertEqual(ctx.status, ra.CONTEXT_UNVERIFIABLE)
        self.assertIn("another run", ctx.reason)
        self.assertEqual(read([]).status, ra.CONTEXT_UNVERIFIABLE,
                         "F1 fields with no binding event must not read ABSENT")

    def _drift(self, events, fm=None, **kw):
        ctx = read(events, fm=fm, **kw)
        self.assertEqual(ctx.status, ra.CONTEXT_DRIFTED, ctx.reason)
        return ctx

    def test_duplicate_and_foreign_bindings_are_counted_not_dropped(self):
        """Argus correction 2: count every binding before any identity filter."""
        self._drift([bound_event(self.payload), bound_event(self.payload)])
        self._drift([bound_event(self.payload, trace="f15aface"),
                     bound_event(self.payload)])

    def test_identity_comes_from_the_caller(self):
        self._drift([bound_event(self.payload, trace="f15aface")])
        self._drift([bound_event(self.payload)], activation="f15aface")
        self._drift([bound_event(self.payload)], run="f15aface")

    def test_payload_edits_are_caught_by_the_recomputed_hash(self):
        """Round 3: editing required_legs alone must not survive."""
        edited = copy.deepcopy(self.payload)
        edited["required_legs"] = []
        edited["excluded"] = []
        self._drift([bound_event(edited)])

    def test_an_edit_only_the_hash_can_see_is_caught(self):
        """Mutation: drop the recomputed-hash check → this goes red.

        The previous test's edit is ALSO caught by the frontmatter cross-check,
        so on its own it cannot show the hash is load-bearing (two guards where
        one decides). The bound lock record is cross-checked against nothing
        else: only the hash protects it — and the writer takes its authority
        from it (Q10).
        """
        edited = copy.deepcopy(self.payload)
        edited["lock_record"]["locked_by"] = "someone-else"
        self._drift([bound_event(edited)])

    def test_claims_edit_alone_is_caught(self):
        fm = run_frontmatter()
        fm[rv.RUN_CLAIMS_KEY] = ["machinery"]
        self._drift([bound_event(self.payload)], fm=fm)

    def test_a_consistent_re_render_is_caught_by_the_event_cross_check(self):
        """Round 3/4 case 12c: claims, binding and digest all edited together."""
        machinery = run_frontmatter(claims=("machinery",))
        self._drift([bound_event(self.payload)], fm=machinery)

    def test_a_consistent_return_mode_edit_is_caught(self):
        """Round 4 case 12d: every POLICY_BINDING_KEYS field, via the digest."""
        calendar = run_frontmatter(return_mode="calendar")
        payload, reason = bind(fm=calendar)
        self.assertIsNone(reason)
        fresh = run_frontmatter(return_mode="fresh-context")
        self._drift([bound_event(payload)], fm=fresh)


SHA = hashlib.sha256(b"f1-s5 candidate bytes").hexdigest()
OTHER_SHA = hashlib.sha256(b"retired bytes").hexdigest()


def receipt_row(instrument, verdict, *, ts, sha=SHA, run=RUN, **extra):
    """A release receipt the real reader accepts (the f1_s4_cases plant shape)."""
    payload = {
        "receipt_kind": rv.RECEIPT_KIND, "instrument": instrument,
        "release_run_uid": run, "candidate_sha256": sha, "verdict": verdict,
        "executor_or_attester": "sa.release-test-harness",
        "execution_mode": "human" if verdict == "skipped" else "machine",
        "evidence_ref": f"planted-{instrument}-{verdict}",
        "started_at": ts, "completed_at": ts,
    }
    payload.update(extra)
    rv.validate_receipt(payload)
    return {"event": rv.RECEIPT_KIND, "trace_id": run, "data": payload}


def policy_row(instrument, sel, *, ts):
    row = rv.policy_skip_row(
        instrument, run_uid=RUN, candidate_sha256=SHA, selection=sel,
        qualified=LEDGER, policy_plan_ref=f"{PLAN}@run:{RUN}",
        evaluator="talos-t72", authorized_by="mike-maziarz",
        evidence_ref=f"run-snapshot:{RUN}", at=ts)
    return {"event": rv.RECEIPT_KIND, "trace_id": RUN, "data": dict(row)}


class NodeApplicabilityStates(unittest.TestCase):
    """Design r4.1 §4, history first. The live v1.97 patch shape: release-harness
    selected (unqualified contract), external-test and cold-walk excluded."""

    def setUp(self):
        self.sel = rv.select_instruments(["patch"], qualified=LEDGER)
        self.assertIn("release-harness", self.sel.selected)
        self.assertEqual(set(self.sel.excluded), {"external-test", "cold-walk"})

    def states(self, rows, digest=SHA, raw=None, **kw):
        answer = rv.node_applicability(self.sel, rows, release_run_uid=RUN,
                                       candidate_sha256=digest, raw_step_status=raw,
                                       **kw)
        return {rv.NODE_INSTRUMENTS[node]: a for node, a in answer.items()}

    def test_a_skipped_node_reads_stale_or_blocked_by_the_callers_vouching(self):
        """Critic B's B1 (2026-09-12). With no rows on the active digest, a
        `skipped` node the caller vouches for (`authorized_skips`, the
        resolver's ordered, named chain with its provenance) is STALE with
        `apply-skip <node>` — the excusal stands, its receipt does not name
        these bytes — naming who excused it and under which authorization
        span; a `skipped` node the caller does not vouch for is BLOCKED with
        `reverify-step <node>` (whether a chain nobody is named on counts is
        the resolver's call, pinned where the engine asks it, case 8c). History
        on the active digest wins first, a FAIL as much as a pass. A node that
        is not skipped is untouched by the mapping. With no resolvable digest
        the vouched node is STALE with nothing to bind to and no command.
        Selected and excluded nodes alike.

        Mutation: drop the `skipped` arm from the no-rows fall-through.
        """
        external = rv.INSTRUMENT_NODES["external-test"]
        harness = rv.INSTRUMENT_NODES["release-harness"]
        raw = {external: "skipped", harness: "skipped"}
        vouch = {node: {"authorized_by": "mike-maziarz",
                        "authorization_span_id": "3cc7756ab501b502"}
                 for node in (external, harness)}
        with self.subTest("vouched for: STALE, apply-skip, who and which span"):
            s = self.states([], raw=raw, authorized_skips=vouch)
            for name, node in (("external-test", external), ("release-harness", harness)):
                self.assertEqual(s[name].state, rv.NODE_STALE, name)
                self.assertEqual(s[name].next_action, ("apply-skip", node), name)
                self.assertIn("excused by mike-maziarz (skip_authorization@3cc7756ab501b502)",
                              s[name].reason, name)
        with self.subTest("not vouched for: BLOCKED, reverify-step"):
            s = self.states([], raw=raw)
            for name, node in (("external-test", external), ("release-harness", harness)):
                self.assertEqual(s[name].state, rv.NODE_BLOCKED, name)
                self.assertEqual(s[name].next_action, ("reverify-step", node), name)
        with self.subTest("history on the active digest wins: a pass"):
            s = self.states([receipt_row("release-harness", "pass", ts="2026-09-12T01:00:00Z")],
                            raw=raw, authorized_skips=vouch)
            self.assertEqual(s["release-harness"].state, rv.NODE_EXECUTED)
        with self.subTest("history on the active digest wins: a FAIL"):
            s = self.states([receipt_row("release-harness", "fail", ts="2026-09-12T01:00:00Z")],
                            raw=raw, authorized_skips=vouch)
            self.assertEqual(s["release-harness"].state, rv.NODE_BLOCKED)
            self.assertIn("FAIL", s["release-harness"].reason)
        with self.subTest("a node that is not skipped is untouched by the mapping"):
            s = self.states([], raw={}, authorized_skips=vouch)
            self.assertEqual(s["external-test"].state, rv.NODE_POLICY_PENDING)
        with self.subTest("no resolvable digest: STALE, nothing to bind to, no command"):
            s = self.states([], digest=None, raw=raw, authorized_skips=vouch)
            self.assertEqual(s["external-test"].state, rv.NODE_STALE)
            self.assertIsNone(s["external-test"].next_action)
            self.assertIn("no resolvable active candidate", s["external-test"].reason)
        with self.subTest("an excusal receipt on these bytes that nobody authorized is a planted row"):
            s = self.states([receipt_row("external-test", "skipped", ts="2026-09-12T01:00:00Z",
                                         authorized_by="mike-maziarz")], raw=raw)
            self.assertEqual(s["external-test"].state, rv.NODE_BLOCKED)
            self.assertEqual(s["external-test"].next_action, ("reverify-step", external))
            s = self.states([receipt_row("external-test", "skipped", ts="2026-09-12T01:00:00Z",
                                         authorized_by="mike-maziarz")], raw=raw,
                            authorized_skips=vouch)
            self.assertEqual(s["external-test"].state, rv.NODE_EXCUSED)
        with self.subTest("a skipped row no reader can validate: BLOCKED, no command"):
            invalid = receipt_row("external-test", "skipped", ts="2026-09-12T01:00:00Z",
                                  authorized_by="mike-maziarz")
            invalid["data"]["evidence_ref"] = ""
            s = self.states([invalid], raw=raw, authorized_skips=vouch)
            self.assertEqual(s["external-test"].state, rv.NODE_BLOCKED)
            self.assertIsNone(s["external-test"].next_action)
            self.assertIn("no reader can validate", s["external-test"].reason)
        with self.subTest("a completed step that verifies nothing: STALE, no command, the ruling named"):
            s = self.states([], raw={external: "completed"})
            self.assertEqual(s["external-test"].state, rv.NODE_STALE)
            self.assertIsNone(s["external-test"].next_action)
            self.assertIn("open ruling", s["external-test"].reason)
        with self.subTest("a verified step with no resolvable digest: STALE, no command"):
            s = self.states([], digest=None, raw={harness: "verified"})
            self.assertEqual(s["release-harness"].state, rv.NODE_STALE)
            self.assertIsNone(s["release-harness"].next_action)
            self.assertIn("no resolvable active candidate", s["release-harness"].reason)

    def test_no_rows(self):
        s = self.states([])
        self.assertEqual(s["full-validator"].state, rv.NODE_APPLICABLE)
        self.assertEqual(s["release-harness"].state, rv.NODE_APPLICABLE)
        self.assertEqual(s["external-test"].state, rv.NODE_POLICY_PENDING)
        self.assertEqual(s["external-test"].next_action,
                         ("apply-policy-skip", "external-test"))

    def test_materialized_policy_row_satisfies_only_its_instrument(self):
        s = self.states([policy_row("external-test", self.sel, ts="2026-09-12T01:00:00Z")])
        self.assertEqual(s["external-test"].state, rv.NODE_POLICY_SATISFIED)
        self.assertEqual(s["cold-walk"].state, rv.NODE_POLICY_PENDING)

    def test_a_pass_is_executed_and_an_excusal_is_excused(self):
        #: B1 v3: an excusal row reads EXCUSED only when the caller vouches for
        #: the chain behind it (the resolver's answer); without that it is a
        #: planted row, pinned BLOCKED in the vouching case below.
        harness = rv.INSTRUMENT_NODES["release-harness"]
        s = self.states([
            receipt_row("full-validator", "pass", ts="2026-09-12T01:00:00Z"),
            receipt_row("release-harness", "skipped", ts="2026-09-12T01:00:01Z",
                        authorized_by="mike-maziarz"),
        ], authorized_skips={harness: {"authorized_by": "mike-maziarz",
                                       "authorization_span_id": "3cc7756ab501b502"}})
        self.assertEqual(s["full-validator"].state, rv.NODE_EXECUTED)
        self.assertEqual(s["release-harness"].state, rv.NODE_EXCUSED,
                         "a selected instrument keeps its excusal (round 2 finding)")

    def test_a_fail_blocks_in_every_order(self):
        """Mutation: map a fail winner to POLICY_SATISFIED → the first case goes red."""
        orders = {
            "FAIL only": [receipt_row("cold-walk", "fail", ts="2026-09-12T01:00:00Z")],
            "policy then FAIL": [
                policy_row("cold-walk", self.sel, ts="2026-09-12T01:00:00Z"),
                receipt_row("cold-walk", "fail", ts="2026-09-12T01:00:01Z")],
            "FAIL then policy": [
                receipt_row("cold-walk", "fail", ts="2026-09-12T01:00:00Z"),
                policy_row("cold-walk", self.sel, ts="2026-09-12T01:00:01Z")],
        }
        for label, rows in orders.items():
            with self.subTest(label):
                self.assertEqual(self.states(rows)["cold-walk"].state, rv.NODE_BLOCKED)

    def test_a_policy_row_the_binding_does_not_authorize_blocks(self):
        #: A row the reader ACCEPTS (so node_applicability cannot simply discard
        #: it as malformed) for an instrument the bound policy SELECTED. §2 fixes
        #: a claim-policy row's execution_mode to machine.
        forged = receipt_row("release-harness", "skipped", ts="2026-09-12T01:00:00Z",
                             authorized_by="mike-maziarz",
                             execution_mode="machine",
                             skip_basis=rv.SKIP_BASIS_CLAIM_POLICY,
                             policy_plan_ref=f"{PLAN}@run:{RUN}",
                             policy_version=self.sel.policy_version,
                             excluded_contract_version=rv.instrument_contract_versions()
                             .get("release-harness", ""))
        self.assertEqual(self.states([forged])["release-harness"].state, rv.NODE_BLOCKED)

    def test_a_pass_on_retired_bytes_is_stale(self):
        """Round 2/3: after a rebuild a leftover `verified` must not open freeze."""
        node = rv.INSTRUMENT_NODES["release-harness"]
        rows = [receipt_row("release-harness", "pass", ts="2026-09-12T01:00:00Z",
                            sha=OTHER_SHA)]
        s = self.states(rows, raw={node: "verified"})
        self.assertEqual(s["release-harness"].state, rv.NODE_STALE)
        self.assertEqual(s["release-harness"].next_action, ("reverify-step", node))

    def test_rows_for_other_bytes_or_runs_do_not_count(self):
        rows = [policy_row("external-test", self.sel, ts="2026-09-12T01:00:00Z")]
        self.assertEqual(self.states(rows, digest=OTHER_SHA)["external-test"].state,
                         rv.NODE_POLICY_PENDING)
        self.assertEqual(self.states(rows, digest=None)["external-test"].state,
                         rv.NODE_POLICY_PENDING)


class Projection(unittest.TestCase):
    def test_absent_projects_nothing(self):
        """A missing key means no policy behaviour for every older reader."""
        self.assertEqual(ra.policy_projection(ra.PolicyContext(ra.CONTEXT_ABSENT), None), {})

    def test_drifted_projects_its_reason(self):
        out = ra.policy_projection(
            ra.PolicyContext(ra.CONTEXT_DRIFTED, "moved", None, "restore it"), None)
        self.assertEqual(out["policy_context"],
                         {"status": "DRIFTED", "reason": "moved", "recovery": "restore it"})


if __name__ == "__main__":
    unittest.main()
