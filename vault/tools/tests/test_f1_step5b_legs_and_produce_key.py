#!/usr/bin/env python3
"""F1 build-plan step 5b — legs and the produce key: the units, the drift pins, the wiring.

Design: agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md r4.1 §5 ("Legs and
the produce key (5b)"); Argus A179's r4.1 review correction 2 and his 5b answers
(agents/argus/.tropo-capsule/workspace/a179/coordination/t75-execution-direction.md);
Talos T75's build note (agents/talos/.tropo-capsule/workspace/t75/f1/step5b-build-note.md).

THREE KINDS OF CLAIM, one module:

  * units — `release_legs.waived_leg_nodes`, `leg_answer`, `leg_wait_record`, and
    `assert_ready_to_freeze(required=...)`, pure over their inputs;
  * drift pins — the leg nodes are named in FIVE places (the legs library, the
    produce-key module's trigger-step constants, the judgment-leg bindings, the
    engine's trigger-step contracts, and the release graph's own node files), and
    the release root in THREE (the engine, release_package, the produce-key
    module). One fact, many readers: each copy is pinned to the library's, so a
    change to one cannot be read differently by another (the studio's dominant
    defect family, boot digest §"declared but not wired");
  * wiring — both leg-wait callers pass `required=`, both live doors read the
    bound selection through the one shared helper, every production caller of
    the binding reader passes the declared pipeline identity (5a correction 1),
    and the release-entry validator is NAMED as the one reader still on the
    pre-F1 rule (step 7's; a wiring test that "passes" it would be a lie).

The behavioural cases (14–17) live in f1_s5b_cases and run under AC7's command.

    python3 -B vault/tools/tests/test_f1_step5b_legs_and_produce_key.py
"""
from __future__ import annotations

import ast
import importlib.util
import re
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
STUDIO = TOOLS.parent.parent
FILES = STUDIO / "vault" / "files"
for _path in (str(TOOLS), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from lib import fast_yaml  # noqa: E402
from lib import release_applicability as ra  # noqa: E402
from lib import release_bindings  # noqa: E402
from lib import release_legs as legs  # noqa: E402
from lib import release_package as rp  # noqa: E402
from lib import release_verify as rv  # noqa: E402

_SCRIPTS = STUDIO / ".tropo" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
from lib import release_authorization as auth  # noqa: E402


def _engine():
    spec = importlib.util.spec_from_file_location("f1_s5b_engine", TOOLS / "9e7003b1.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_source(path: Path, name: str) -> str:
    tree = ast.parse(_source(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(_source(path), node) or ""
    raise AssertionError(f"{path.name} defines no {name}")


def _frontmatter(uid: str) -> dict:
    text = (FILES / f"{uid}.md").read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---", text, re.S)
    return fast_yaml.safe_load(match.group(1)) if match else {}


class _Context:
    """A duck-typed PolicyContext for the pure leg units."""

    def __init__(self, verified: bool, binding=None):
        self.verified = verified
        self.binding = binding


class TheLegUnits(unittest.TestCase):

    def test_waiving_is_all_or_nothing(self):
        """`required_legs_for` only ever answers both legs or none, and the graph
        has one wait for both; a per-leg answer would describe a shape the graph
        does not have. Mutation: return the nodes when any leg is required."""
        self.assertEqual(legs.waived_leg_nodes(()), legs.LEG_NODES)
        self.assertEqual(legs.waived_leg_nodes([]), legs.LEG_NODES)
        self.assertEqual(legs.waived_leg_nodes(("doc", "test")), ())
        self.assertEqual(legs.waived_leg_nodes(("doc",)), ())

    def test_the_one_leg_answer_reads_the_verified_binding_and_nothing_else(self):
        """VERIFIED → the binding's own required_legs and its hash; anything else
        → both legs and no proof (pre-F1 exactly). A drifted or absent context
        never yields fewer legs. Mutation: read required_legs off an unverified
        context."""
        verified = _Context(True, {"required_legs": [], "binding_sha256": "ab" * 32})
        self.assertEqual(legs.leg_answer(verified), ((), "ab" * 32))
        both = _Context(True, {"required_legs": ["doc", "test"], "binding_sha256": "cd" * 32})
        self.assertEqual(legs.leg_answer(both), (("doc", "test"), "cd" * 32))
        drifted = _Context(False, {"required_legs": [], "binding_sha256": "ef" * 32})
        self.assertEqual(legs.leg_answer(drifted), (("doc", "test"), ""))
        self.assertEqual(legs.leg_answer(None), (("doc", "test"), ""))
        #: the real PolicyContext, both ways
        self.assertEqual(legs.leg_answer(ra.PolicyContext(ra.CONTEXT_ABSENT)), (("doc", "test"), ""))
        real = ra.PolicyContext(ra.CONTEXT_VERIFIED, "", {"required_legs": [], "binding_sha256": "11" * 32})
        self.assertEqual(legs.leg_answer(real), ((), "11" * 32))

    def test_the_wait_record_says_none_required_in_words(self):
        """An empty required list must never be read as "nothing was checked".
        Mutation: leave basis empty for an empty required list."""
        record = legs.leg_wait_record((), [], binding_sha256="ab" * 32)
        self.assertEqual(record["required"], [])
        self.assertIn("none required", record["basis"])
        self.assertEqual(record["binding_sha256"], "ab" * 32)
        states = [legs.LegState("doc", True, "terminal", "x"),
                  legs.LegState("test", True, "attested", "y")]
        record = legs.leg_wait_record(("doc", "test"), states, binding_sha256="")
        self.assertEqual(record, {"required": ["doc", "test"],
                                  "basis": {"doc": "terminal", "test": "attested"},
                                  "binding_sha256": ""})

    def test_the_gate_waits_only_on_the_required_legs(self):
        """`required=()` waits on nothing and READS nothing (a reader that raises
        proves it was never consulted); `required=("doc",)` waits on doc alone;
        the default is both; an unknown leg refuses. Mutation: iterate
        RELEASE_LEGS instead of `required`."""
        def never(_uid):
            raise AssertionError("the gate consulted an entry with no leg required")
        self.assertEqual(legs.assert_ready_to_freeze("run1", {}, never, required=()), [])
        entries = {"actdoc": {"frontmatter": {"status": "done"}}}
        states = legs.assert_ready_to_freeze(
            "run1", {"doc": {"activation_uid": "actdoc"}}, entries.get, required=("doc",))
        self.assertEqual([(s.leg, s.basis) for s in states], [("doc", "terminal")])
        with self.assertRaises(legs.LegRefusal) as caught:
            legs.assert_ready_to_freeze("run1", {"doc": {"activation_uid": "actdoc"}}, entries.get)
        self.assertIn("test", str(caught.exception))
        with self.assertRaises(legs.LegRefusal) as caught:
            legs.assert_ready_to_freeze("run1", {}, entries.get, required=("docs",))
        self.assertIn("not a release leg", str(caught.exception))


class TheDriftPins(unittest.TestCase):
    """One fact, many readers: every copy of the leg nodes and the release root
    is pinned to the library's. Mutation for each: change one copy."""

    def test_the_produce_key_module_names_the_same_trigger_steps(self):
        self.assertEqual(legs.LEG_TRIGGER_NODES, (auth.DOC_TRIGGER_STEP, auth.TEST_TRIGGER_STEP))

    def test_the_engine_contracts_the_same_trigger_steps_and_join(self):
        engine = _engine()
        self.assertEqual(set(engine._TRIGGER_STEP_CONTRACTS), set(legs.LEG_TRIGGER_NODES))
        self.assertEqual(engine.RELEASE_WAIT_STEP_UID, legs.LEG_JOIN_NODE)

    def test_the_judgment_leg_bindings_declare_every_leg_node_and_the_join(self):
        declared = {str(row["step_uid"]) for row in release_bindings.JUDGMENT_LEG_BINDINGS}
        for uid in legs.LEG_NODES + (legs.LEG_JOIN_NODE,):
            self.assertIn(uid, declared, uid)

    def test_the_release_graphs_node_files_agree_on_the_leg_shape(self):
        """The two triggers depend on the fan-in step alone; the notify depends
        on both triggers; the join depends on the notify. That is the shape the
        overlay's fixpoint assumes."""
        doc, test = legs.LEG_TRIGGER_NODES
        fan_in = [str(d) for d in _frontmatter(doc).get("depends_on_steps") or []]
        self.assertEqual(len(fan_in), 1, "a trigger step depends on exactly the fan-in step")
        self.assertEqual([str(d) for d in _frontmatter(test).get("depends_on_steps") or []], fan_in)
        notify = [str(d) for d in _frontmatter(legs.LEG_NOTIFY_NODE).get("depends_on_steps") or []]
        self.assertEqual(sorted(notify), sorted(legs.LEG_TRIGGER_NODES))
        join = [str(d) for d in _frontmatter(legs.LEG_JOIN_NODE).get("depends_on_steps") or []]
        self.assertIn(legs.LEG_NOTIFY_NODE, join)
        for uid in legs.LEG_NODES:
            self.assertFalse(_frontmatter(uid).get("verification_class"),
                             f"{uid} is a judgment leg, not a vc:true node")

    def test_the_real_profile_binds_every_leg_node(self):
        fm = _frontmatter("6bf18510")
        bound = {str(row.get("step_uid")) for slot in fm.get("slots", []) for row in slot.get("steps", [])}
        for uid in legs.LEG_NODES + (legs.LEG_JOIN_NODE,):
            self.assertIn(uid, bound, uid)

    def test_the_release_root_is_one_literal_in_three_modules(self):
        engine = _engine()
        self.assertEqual(auth.RELEASE_PIPELINE_ROOT_UID, engine.RELEASE_PIPELINE_ROOT_UID)
        self.assertEqual(auth.RELEASE_PIPELINE_ROOT_UID, rp.RELEASE_PIPELINE_UID)

    def test_the_legs_mirror_in_release_verify_still_matches(self):
        self.assertEqual(rv.RELEASE_LEGS, legs.RELEASE_LEGS)


class TheWiring(unittest.TestCase):
    """A helper nobody calls is not a gate. These read the production sources."""

    ENGINE = TOOLS / "9e7003b1.py"
    BUILD = TOOLS / "tropo-build-release.py"
    FREEZE = TOOLS / "tropo-freeze-release-candidate.py"
    PUBLISH = TOOLS / "tropo-publish-release.py"
    VALIDATOR = TOOLS / "lib" / "release_capsule_contract.py"
    AUTH = _SCRIPTS / "lib" / "release_authorization.py"

    def test_both_wait_callers_pass_the_bound_leg_answer(self):
        """Design §5: "Both callers pass the binding's answer". Mutation: drop
        `required=` from either call (case 14 proves the engine side causally)."""
        engine_body = _function_source(self.ENGINE, "_assert_release_legs_settled")
        self.assertIn("leg_answer(", engine_body)
        self.assertIn("required=required", engine_body)
        self.assertIn("leg_wait_record(", engine_body)
        build_body = _function_source(self.BUILD, "stage6_package_authority")
        self.assertIn("leg_answer(", build_body)
        self.assertIn("required=required", build_body)
        self.assertIn("leg_wait_record(", build_body)
        #: and the candidate payload carries what the authority recorded
        freeze_body = _function_source(self.BUILD, "stage6_freeze_package")
        self.assertIn('payload["release_legs"]', freeze_body)
        self.assertIn("legs=_stage6_legs", _source(self.BUILD))

    def test_both_live_doors_read_the_bound_selection_through_the_one_helper(self):
        """The pinned seam named both doors on the loose side; now both pass the
        bound selection through `bound_selection` + `selection_gate_kwargs`, so
        they cannot disagree. Mutation: call the gate positionally in one door."""
        decide = _function_source(self.FREEZE, "decide")
        self.assertIn("_bound_selection(", decide)
        self.assertIn("selection_gate_kwargs(", decide)
        freeze_helper = _function_source(self.FREEZE, "_bound_selection")
        self.assertIn("bound_selection(", freeze_helper)
        # The fire door's reader, require_ac7_receipt_set, left the publisher with
        # dev-spec f01509d2252a AC9; the publisher now reads the release folder's proof.
        self.assertNotIn("def require_ac7_receipt_set", self.PUBLISH.read_text(encoding="utf-8"))

    def test_the_release_entry_validator_is_named_as_the_one_reader_still_pre_f1(self):
        """Step 7's, not 5b's (Argus, 5b answer 3: "explicitly owned by step 7;
        it cannot be left on a pre-F1 rule at whole-F1 acceptance"). This test
        exists so the seam is a named fact, not a forgotten one: when step 7
        wires it, flip this assertion in the same change."""
        self.assertNotIn("bound_selection(", _source(self.VALIDATOR))

    def test_every_production_binding_reader_passes_the_declared_identity(self):
        """5a correction 1 reaches every door: the engine, the build, the two
        doors' shared helper, and the produce-key module all pass
        `declared_pipeline_uid=` to `bound_policy`. A caller that omits it falls
        back to the run entry's mutable field, which is the P1 the correction
        closed. Mutation: drop the keyword from any one call."""
        for path, name in ((self.ENGINE, "_policy_view"),
                           (self.BUILD, "stage6_package_authority"),
                           (TOOLS / "lib" / "release_applicability.py", "bound_selection"),
                           (self.AUTH, "_bound_leg_waiver")):
            body = _function_source(path, name)
            self.assertIn("bound_policy(", body, f"{path.name}:{name} no longer reads the binding")
            self.assertIn("declared_pipeline_uid=", body,
                          f"{path.name}:{name} calls bound_policy without the declared identity")
        for path, name in ((self.FREEZE, "_bound_selection"),):
            body = _function_source(path, name)
            self.assertIn("declared_pipeline_uid=", body,
                          f"{path.name}:{name} calls bound_selection without the declared identity")

    def test_the_mint_and_the_gate_pass_the_activation_to_the_fingerprint(self):
        """No activation, no exemption: both produce-key entry points hand their
        caller-resolved activation to `compute_fingerprint`, and the trigger
        check is asked with the waiver. Mutation: drop `activation_uid=` from
        either call (case 16 proves the waiver causally)."""
        mint = _function_source(self.AUTH, "mint_key")
        self.assertIn("compute_fingerprint(run_folder, gate, activation_uid=activation_uid)", mint)
        gate = _function_source(self.AUTH, "require_release_authorization")
        self.assertIn("activation_uid=activation_uid", gate)
        fingerprint = _function_source(self.AUTH, "compute_fingerprint")
        self.assertIn("_bound_leg_waiver(run_folder, all_events, activation_uid)", fingerprint)
        self.assertIn("waived=waived", fingerprint)
        self.assertIn("_canonical_line(e)", fingerprint)
        #: the binding row stays OUTSIDE the post-mint allowlist, so a second one
        #: appended after mint refuses at verify (design §5)
        self.assertNotIn(ra.POLICY_CONTEXT_BOUND_EVENT, auth._ENGINE_EVENT_TYPES)

    def test_the_selection_gate_kwargs_are_both_names_or_neither(self):
        self.assertEqual(ra.selection_gate_kwargs(None), {})
        sel = rv.select_instruments(["patch"], qualified=rv.POLICY_EXCLUDABLE)
        kwargs = ra.selection_gate_kwargs(sel)
        self.assertEqual(set(kwargs), {"required", "excluded"})
        self.assertEqual(kwargs["required"], tuple(sel.selected))
        self.assertEqual(kwargs["excluded"], tuple(sel.excluded))



class GovernedDoorReaders(unittest.TestCase):
    """Run the real freeze/key readers across legal names and ambiguous records."""

    def case(self):
        import f1_s5b_cases as b
        case = b.LegsAndProduceKey(
            'test_the_produce_key_waives_the_cascade_only_for_a_verified_binding_that_requires_no_leg')
        self.addCleanup(case.doCleanups)
        return b, case

    def freeze_fixture(self):
        import f1_s7_cases as s7
        b, case = self.case()
        studio = s7.ComposedStudio(case)
        studio.lock(); studio.bootstrap(); studio.run('candidate')
        for name in ('full-validator', 'release-harness'):
            studio.run('executed', name)
        for name in ('external-test', 'cold-walk'):
            studio.run('cli', 'apply-policy-skip', name)
        return studio, case.scratch_freeze_door(studio)

    def test_freeze_resolves_both_run_and_activation_after_legal_renames(self):
        studio, door = self.freeze_fixture()
        candidate = studio.root / 'tropo-9.9.9.zip'
        self.assertIsNone(door.decide(studio.run_dir, candidate)[1])
        for uid in (studio.run_uid, studio.activation_uid):
            with self.subTest(uid=uid):
                original = studio.root / 'vault/files' / f'{uid}.md'
                renamed = original.with_name('governed-' + original.name)
                original.rename(renamed)
                self.assertIsNone(door.decide(studio.run_dir, candidate)[1])
        studio.assert_production_untouched()

    def test_freeze_refuses_an_ambiguous_run_instead_of_using_historical_fallback(self):
        studio, door = self.freeze_fixture()
        original = studio.root / 'vault/files' / f'{studio.run_uid}.md'
        original.with_name('duplicate-' + original.name).write_bytes(original.read_bytes())
        refusal = door.decide(studio.run_dir, studio.root / 'tropo-9.9.9.zip')[1]
        self.assertIn('cannot be resolved', refusal)
        self.assertIn('2 files claim uid', refusal)
        studio.assert_production_untouched()

    def test_produce_key_resolves_run_and_activation_and_refuses_ambiguity(self):
        b, case = self.case()
        studio = case.legs_run('[patch]')
        case.verify_fan_in(studio); case.projection(studio)
        with case.produce_key_at(studio):
            self.assertEqual(b.auth.mint_key(b.ACTIVATION_UID)['run_uid'], b.RUN_UID)
            for uid in (b.RUN_UID, b.ACTIVATION_UID):
                original = studio.files / f'{uid}.md'
                renamed = original.with_name('governed-' + original.name)
                original.rename(renamed)
                self.assertEqual(b.auth.mint_key(b.ACTIVATION_UID)['run_uid'], b.RUN_UID)
            run_path = studio.files / f'governed-{b.RUN_UID}.md'
            run_path.with_name('duplicate-' + run_path.name).write_bytes(run_path.read_bytes())
            with self.assertRaisesRegex(b.auth.ReleaseAuthorizationError, 'cannot be resolved'):
                b.auth.mint_key(b.ACTIVATION_UID)

    def test_historical_door_keeps_its_previous_mode_behavior_but_claimed_door_enforces_it(self):
        import test_release_claims_f1 as t
        from lib import release_applicability as ra
        rows = [t.receipt(name) for name in t.rv.INSTRUMENTS]
        for gate in (t.rv.assert_ready_to_freeze, t.rv.assert_ready_to_publish):
            previous = gate(rows, t.RUN, t.DIGEST)
            historical = gate(rows, t.RUN, t.DIGEST,
                              **ra.selection_gate_kwargs(t.rv.historical_selection()))
            self.assertEqual(previous, historical)
            claimed = t.rv.select_instruments(['machinery'], qualified=t.rv.POLICY_EXCLUDABLE)
            with self.assertRaises(t.rv.VerifyRefusal):
                gate(rows, t.RUN, t.DIGEST, **ra.selection_gate_kwargs(claimed))


if __name__ == "__main__":
    unittest.main()
