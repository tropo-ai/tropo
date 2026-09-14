#!/usr/bin/env python3
"""F1 step 14b — one founder answer across the four signoff readers (Talos T76, 2026-09-13).

Argus A178's ruling f015f679b22e §2, built as ruled: criterion ids ``<step_uid>#<index>``
into the COMPLETE preserved exit_criteria array; a bare uid only for a one-criterion step;
answers bind the digest of each target step's array so a criterion inserted or reordered
afterwards is not satisfied; one answer covers only the SAME decision; public-fire scope is
always distinct from test/encounter acceptance; both writers resolve through one helper and
every reader — the engine's ``human:`` criterion, pending detection, the shadow judge, the
public-fire gate — normalizes the same meaning while keeping its own authorization policy;
new-format malformed or mismatched events never downgrade to legacy step matching; legacy
records stay readable in their original valid scope.

    python3 -B vault/tools/tests/test_f1_step14b_signoff_fanout.py -v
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
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
STUDIO = TOOLS.parent.parent
for p in (str(TOOLS), str(STUDIO / ".tropo" / "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

from lib import signoff_targets as st  # noqa: E402
from lib import release_authorization as ra  # noqa: E402
from lib._identity import _resolve_principal_uid  # noqa: E402

SHIP = TOOLS / "tropo-ship.py"
ENGINE = TOOLS / "9e7003b1.py"
BINDINGS = TOOLS / "lib" / "release_bindings.py"
AUTH = STUDIO / ".tropo" / "scripts" / "lib" / "release_authorization.py"

FIRE = st.PUBLIC_FIRE_STEP
WALK = "c6b61fb9"
HARNESS = "a0f2bea8"
FIRE_Q = "human: Mike approves the fire; publication is never automatic"
WALK_Q = "human: c6b61fb9"
RUN = "f015dead140b"
ACTIVATION = "f015dead140c"
HUMAN = "mike-maziarz"      # a registered human principal in this vault
AGENT = "argus"             # a registered agent principal in this vault


def _engine():
    spec = importlib.util.spec_from_file_location("engine_step14b", ENGINE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _decls() -> dict:
    return {
        FIRE: [FIRE_Q,
               "remote tag, main SHA, release object and uploaded asset all verify against package_sha256",
               "the public receipt is the commit point for release closure"],
        WALK: [WALK_Q],
        HARNESS: ["human: a0f2bea8", "aggregate: harness == pass"],
    }


def _snapshot():
    from lib import ignition
    import yaml
    declarations = {"634913c2": {"status": "active", "version": "1.0"}}
    declarations.update({s: {"exit_criteria": c} for s, c in _decls().items()})
    return ignition.snapshot_declarations(
        "634913c2", lambda uid: declarations[uid], lambda uid: list(_decls()),
        lambda uid: ("---\n" + yaml.safe_dump(declarations[uid]) + "---\n").encode())


def _context(candidate):
    return {"is_release": True, "release_run_uid": RUN, "release_activation_uid": ACTIVATION,
            "declaration_digest": _snapshot().digest, "candidate_sha256": candidate}


def _release_seed():
    return {"event": "run_created", "trace_id": ACTIVATION,
            "data": {"pipeline": "634913c2", "pipeline_run_uid": RUN,
                     "activation_uid": ACTIVATION, "declaration_digest": _snapshot().digest}}


def _save_snapshot(folder):
    (folder / "declaration-snapshot.json").write_text(json.dumps(_snapshot().as_dict()))


def _declared_rows(decls=None) -> list:
    return [{"event": "step_declared", "data": {"step_id": s, "verification_class": True,
                                                "exit_criteria": list(c)}}
            for s, c in (decls or _decls()).items()]


def _new_signoff(criteria, decls, *, actor=HUMAN, candidate=None, verdict="accepted", step=None) -> dict:
    steps = sorted({c.split("#")[0] for c in criteria})
    data = {"verdict": verdict, "step": step or steps[0], "signed_by": actor,
            "signer_principal_uid": _resolve_principal_uid(actor, ra.VAULT_ROOT),
            st.SATISFIES_KEY: list(criteria),
            st.DIGESTS_KEY: {s: st.criteria_digest(st.criteria_of(decls, s)) for s in steps},
            st.SCOPE_KEY: st.SCOPE_PUBLIC_FIRE if FIRE in steps else st.SCOPE_ACCEPTANCE}
    if candidate:
        data.update({k: v for k, v in _context(candidate).items() if k != "is_release"})
    return {"event": "human_signoff", "ts": "2026-09-13T02:00:00Z", "actor": actor,
            "step": data["step"], "trace_id": ACTIVATION, "data": data}


def _legacy_signoff(step, *, actor=HUMAN, verdict="accepted") -> dict:
    return {"event": "human_signoff", "ts": "2026-09-13T02:00:00Z", "actor": actor, "step": step,
            "data": {"verdict": verdict, "step": step, "signed_by": actor}}


class TheOneHelper(unittest.TestCase):
    """Case 34: the helper both writers and every reader share."""

    def test_a_seed_hash_without_the_verified_snapshot_is_not_reader_context(self):
        rows = [_release_seed(), {"event": "tropo.release.candidate_built",
                                  "data": {"release_run_uid": RUN, "candidate_sha256": "a" * 64}}]
        context = st.current_context(rows)
        self.assertTrue(context["is_release"])
        self.assertIn("snapshot", context["error"])
        answer = _new_signoff([f"{FIRE}#0"], _decls(), candidate="a" * 64)
        self.assertFalse(st.covers(answer, f"{FIRE}#0", _decls(), context=context)[0])

    def test_ids_parse_normalize_and_refuse_by_name(self):
        d = _decls()
        self.assertEqual(st.criterion_id(FIRE, 0), f"{FIRE}#0")
        self.assertEqual(st.parse_criterion_id(f"{FIRE}#2"), (FIRE, 2))
        self.assertEqual(st.parse_criterion_id(WALK), (WALK, None))
        self.assertEqual(st.normalize_target(WALK, d), (WALK, 0), "one criterion: bare uid is #0")
        with self.assertRaises(st.SignoffTargetRefusal) as ctx:
            st.normalize_target(FIRE, d)
        self.assertIn("declares 3 criteria", str(ctx.exception))
        with self.assertRaises(st.SignoffTargetRefusal):
            st.parse_criterion_id("not an id")
        with self.assertRaises(st.SignoffTargetRefusal) as ctx:
            st.normalize_target(f"{FIRE}#3", d)
        self.assertIn("future criterion", str(ctx.exception))
        with self.assertRaises(st.SignoffTargetRefusal):
            st.normalize_target("deadbeef#0", d)

    def test_the_digest_binds_the_whole_array_and_moves_on_insert_or_reorder(self):
        base = st.criteria_digest(_decls()[FIRE])
        inserted = st.criteria_digest(["human: a new question"] + _decls()[FIRE])
        reordered = st.criteria_digest(list(reversed(_decls()[FIRE])))
        self.assertNotEqual(base, inserted)
        self.assertNotEqual(base, reordered)
        self.assertEqual(base, st.criteria_digest(list(_decls()[FIRE])))

    def test_human_and_fire_criteria_are_computed_from_the_snapshot_not_assumed(self):
        d = _decls()
        self.assertEqual(list(st.human_criteria(d, FIRE)), [f"{FIRE}#0"])
        self.assertEqual(st.fire_criterion_ids(d), [f"{FIRE}#0"])
        moved = dict(d, **{FIRE: ["machine first", FIRE_Q]})
        self.assertEqual(st.fire_criterion_ids(moved), [f"{FIRE}#1"])
        self.assertEqual(st.fire_criterion_ids({}), [])

    def test_resolve_refuses_every_shape_the_ruling_names_and_appends_nothing(self):
        d = _decls()
        refusals = {
            "unknown step": (["deadbeef#0"], WALK),
            "future index": ([f"{WALK}#1"], WALK),
            "machine criterion": ([f"{FIRE}#1"], FIRE),
            "duplicate": ([f"{WALK}#0", WALK], WALK),
            "primary not among targets": ([f"{WALK}#0"], HARNESS),
            "different questions": ([f"{WALK}#0", f"{HARNESS}#0"], WALK),
            "fire mixed with acceptance": ([f"{FIRE}#0", f"{WALK}#0"], FIRE),
            "empty": ([], WALK),
        }
        for label, (targets, primary) in refusals.items():
            with self.subTest(label=label):
                with self.assertRaises(st.SignoffTargetRefusal):
                    st.resolve_targets(targets, d, primary_step=primary)

    def test_public_fire_scope_never_shares_an_answer_even_with_an_identical_question(self):
        """The identical-question rule is not the fire rule: a step that happens to
        declare the fire's exact question is still an acceptance, and the fire's
        answer is never one answer with it."""
        d = dict(_decls(), **{HARNESS: [FIRE_Q]})
        with self.assertRaises(st.SignoffTargetRefusal) as ctx:
            st.resolve_targets([f"{FIRE}#0", f"{HARNESS}#0"], d, primary_step=FIRE)
        self.assertIn("public-fire scope is always distinct", str(ctx.exception))

    def test_one_answer_covers_two_steps_asking_the_identical_question(self):
        d = dict(_decls(), **{HARNESS: [WALK_Q]})  # the harness asks the cold-walk's exact question
        d = {k: {"exit_criteria": v, "instructions_ref": "same-operation"} for k, v in d.items()}
        resolved = st.resolve_targets([f"{WALK}#0", f"{HARNESS}#0"], d, primary_step=WALK)
        self.assertEqual(resolved.criteria, (f"{WALK}#0", f"{HARNESS}#0"))
        self.assertTrue(resolved.is_fanout)
        self.assertEqual(resolved.scope, st.SCOPE_ACCEPTANCE)
        self.assertEqual(set(resolved.criteria_digests), {WALK, HARNESS})
        fire = st.resolve_targets([f"{FIRE}#0"], d, primary_step=FIRE)
        self.assertEqual(fire.scope, st.SCOPE_PUBLIC_FIRE)
        self.assertFalse(fire.is_fanout)

    def test_covers_new_format_exactly_and_never_falls_back_to_legacy(self):
        d = _decls()
        good = _new_signoff([f"{FIRE}#0"], d, candidate="a" * 64)
        self.assertTrue(st.covers(good, f"{FIRE}#0", d, candidate_sha256="a" * 64, context=_context("a" * 64))[0])
        self.assertFalse(st.covers(good, f"{WALK}#0", d, context=_context("a" * 64))[0], "not listed")
        self.assertFalse(st.covers(good, f"{FIRE}#0", d, candidate_sha256="b" * 64, context=_context("b" * 64))[0], "other bytes")
        changed = dict(d, **{FIRE: ["human: inserted before the fire question"] + d[FIRE]})
        self.assertFalse(st.covers(good, f"{FIRE}#0", changed)[0], "criteria moved after the answer")
        no_candidate = _new_signoff([f"{FIRE}#0"], d)
        self.assertFalse(st.covers(no_candidate, f"{FIRE}#0", d, candidate_sha256="a" * 64, context=_context("a" * 64))[0],
                         "an outward decision binds to bytes")
        self.assertTrue(st.covers(no_candidate, f"{FIRE}#0", d)[0], "a reader with no candidate does not ask")
        malformed = dict(good, data=dict(good["data"], **{st.SATISFIES_KEY: "3dd817cb#0"}))
        ok, why = st.covers(malformed, f"{FIRE}#0", d, context=_context("a" * 64))
        self.assertFalse(ok)
        self.assertIn("never read as a legacy step scope", why)
        no_digests = dict(good, data={k: v for k, v in good["data"].items() if k != st.DIGESTS_KEY})
        self.assertFalse(st.covers(no_digests, f"{FIRE}#0", d)[0])

    def test_legacy_records_cover_their_own_step_and_nothing_wider(self):
        d = _decls()
        legacy = _legacy_signoff(FIRE)
        self.assertTrue(st.covers(legacy, f"{FIRE}#0", d)[0])
        self.assertFalse(st.covers(legacy, f"{WALK}#0", d)[0])
        scopeless = {"event": "human_signoff", "actor": HUMAN, "data": {"verdict": "accepted"}}
        self.assertFalse(st.covers(scopeless, f"{FIRE}#0", d)[0])
        self.assertFalse(st.is_new_format(legacy))
        self.assertTrue(st.is_new_format(_new_signoff([f"{WALK}#0"], d)))

    def test_declarations_are_rebuilt_from_the_journal_with_the_latest_amendment(self):
        rows = _declared_rows() + [{"event": "step_criteria_amended",
                                    "data": {"step_id": WALK, "exit_criteria": [WALK_Q, "file:x.exists"]}}]
        d = st.declarations_from_rows(rows)
        self.assertEqual(d[WALK], [WALK_Q, "file:x.exists"])
        self.assertEqual(d[FIRE][0], FIRE_Q)
        cov = st.coverage(rows + [_legacy_signoff(FIRE)], d)
        self.assertEqual(list(cov), [f"{FIRE}#0"])


class TheEngineReaders(unittest.TestCase):
    """Case 35: the engine's two readers ask the helper, keeping their own
    independence policy (registered signer, not the step's executor)."""

    @classmethod
    def setUpClass(cls):
        cls.eng = _engine()

    def test_pending_detection_is_by_criterion_id_against_the_preserved_snapshot(self):
        d = _decls()
        decl = {"verification_class": True, "exit_criteria": list(d[FIRE])}
        self.assertTrue(self.eng._step_has_pending_human_criterion(FIRE, decl, []))
        self.assertFalse(self.eng._step_has_pending_human_criterion(FIRE, decl, [_legacy_signoff(FIRE)]))
        self.assertFalse(self.eng._step_has_pending_human_criterion(FIRE, decl, [_new_signoff([f"{FIRE}#0"], d)]))
        moved = {"verification_class": True, "exit_criteria": ["human: a new question first"] + list(d[FIRE])}
        self.assertTrue(self.eng._step_has_pending_human_criterion(FIRE, moved, [_new_signoff([f"{FIRE}#0"], d)]),
                        "an answer to the earlier snapshot does not cover the inserted criterion")
        self.assertTrue(self.eng._step_has_pending_human_criterion(FIRE, decl, [_legacy_signoff(WALK)]))

    def test_evaluate_criterion_answers_by_owning_step_and_index_not_by_the_text(self):
        d = _decls()
        executed = [{"event": "step_completed", "step": FIRE, "actor": AGENT, "data": {}}]
        rows = _declared_rows() + executed + [_new_signoff([f"{FIRE}#0"], d)]
        verdict = self.eng.evaluate_criterion(FIRE_Q, {}, {}, run_events=rows,
                                              owning_step=FIRE, criterion_index=0, declarations=d)
        self.assertEqual(verdict["verdict"], "pass", verdict)
        # the pre-14b reading parsed the subject from the text and could never match this criterion
        legacy_reading = self.eng.evaluate_criterion(FIRE_Q, {}, {}, run_events=rows)
        self.assertEqual(legacy_reading["verdict"], "fail")
        # independence is still the engine's own rule: the executor cannot sign
        self_signed = _declared_rows() + executed + [_new_signoff([f"{FIRE}#0"], d, actor=AGENT)]
        verdict = self.eng.evaluate_criterion(FIRE_Q, {}, {}, run_events=self_signed,
                                              owning_step=FIRE, criterion_index=0, declarations=d)
        self.assertEqual(verdict["verdict"], "fail")
        # a legacy step-scoped answer still covers its own step's human criterion
        legacy = _declared_rows() + executed + [_legacy_signoff(FIRE)]
        verdict = self.eng.evaluate_criterion(FIRE_Q, {}, {}, run_events=legacy,
                                              owning_step=FIRE, criterion_index=0, declarations=d)
        self.assertEqual(verdict["verdict"], "pass")
        # and a changed snapshot withdraws a new-format answer
        moved = dict(d, **{FIRE: ["human: inserted"] + d[FIRE]})
        verdict = self.eng.evaluate_criterion(FIRE_Q, {}, {}, run_events=rows,
                                              owning_step=FIRE, criterion_index=1, declarations=moved)
        self.assertEqual(verdict["verdict"], "fail")

    def test_the_writers_payload_carries_ids_digests_scope_and_the_bytes(self):
        eng = self.eng
        d = {k: {"exit_criteria": v, "verification_class": True} for k, v in _decls().items()}
        human_uid = _resolve_principal_uid(HUMAN, eng.VAULT_ROOT)
        agent_uid = _resolve_principal_uid(AGENT, eng.VAULT_ROOT)
        self.assertTrue(human_uid and agent_uid)
        pr = {"frontmatter": {"uid": RUN, "pipeline": eng.RELEASE_PIPELINE_ROOT_UID,
                              "activation": ACTIVATION, "declaration_digest": _snapshot().digest}}
        events = [_release_seed()] + _declared_rows() + [{"event": "tropo.release.candidate_built",
                                      "data": {"release_run_uid": RUN, "candidate_sha256": "a" * 64}}]
        folder = Path(tempfile.mkdtemp(prefix="signoff-unit-"))
        self.addCleanup(shutil.rmtree, folder)
        _save_snapshot(folder)
        state = {"run_status": "paused", "step_status": {s: "completed" for s in d}}
        import functools
        build = functools.partial(eng._signoff_data, activation_uid=ACTIVATION,
                                  run_folder=folder, state=state, paused_primary=True)
        data = build(pr, events, d, FIRE, verdict="accepted", signed_by=HUMAN,
                                 signer_principal_uid=human_uid, satisfies_criteria=None)
        self.assertEqual(data[st.SATISFIES_KEY], [f"{FIRE}#0"], "default: the step's human criteria")
        self.assertEqual(data[st.DIGESTS_KEY], {FIRE: st.criteria_digest(st.criteria_of(d, FIRE))})
        self.assertEqual(data[st.SCOPE_KEY], st.SCOPE_PUBLIC_FIRE)
        self.assertEqual(data["candidate_sha256"], "a" * 64)
        self.assertEqual(data["declaration_digest"], _snapshot().digest)
        self.assertEqual(data["step"], FIRE)
        # a step with no human criterion keeps the pre-14b payload exactly
        plain = build(pr, events, {"1234abcd": ["file:x.exists"]}, "1234abcd",
                                  verdict="accepted", signed_by=HUMAN,
                                  signer_principal_uid=human_uid, satisfies_criteria=None)
        self.assertEqual(plain, {"verdict": "accepted", "step": "1234abcd", "signed_by": HUMAN,
                                 "signer_principal_uid": human_uid})
        # a fan-out is the founder-answer path: a human may, an agent may not
        fan = {k: dict(v, instructions_ref="same-operation") for k, v in d.items()}
        fan[HARNESS]["exit_criteria"] = [WALK_Q]
        ok = build(pr, events, fan, WALK, verdict="accepted", signed_by=HUMAN,
                               signer_principal_uid=human_uid,
                               satisfies_criteria=[f"{WALK}#0", f"{HARNESS}#0"])
        self.assertEqual(ok[st.SATISFIES_KEY], [f"{WALK}#0", f"{HARNESS}#0"])
        with self.assertRaises(eng.ContractError) as ctx:
            build(pr, events, fan, WALK, verdict="accepted", signed_by=AGENT,
                              signer_principal_uid=agent_uid,
                              satisfies_criteria=[f"{WALK}#0", f"{HARNESS}#0"])
        self.assertIn("HUMAN principal", str(ctx.exception))
        # a future criterion is refused before anything is appended
        with self.assertRaises(eng.ContractError) as ctx:
            build(pr, events, d, FIRE, verdict="accepted", signed_by=HUMAN,
                              signer_principal_uid=human_uid, satisfies_criteria=[f"{FIRE}#7"])
        self.assertIn("future criterion", str(ctx.exception))


def _receipt(name: str, digest: str, completed_at: str) -> dict:
    return {"receipt_kind": "release-verification-receipt", "instrument": name,
            "release_run_uid": RUN, "candidate_sha256": digest, "verdict": "pass",
            "executor_or_attester": "metis-g123", "execution_mode": "machine",
            "evidence_ref": f"evidence/{name}", "started_at": completed_at,
            "completed_at": completed_at}


class TheShadowJudgeWantsTheFireDecision(unittest.TestCase):
    """Case 36: tropo-ship's go is the public-fire criterion on these bytes."""

    BYTES = b"F1 step 14b: the bytes the judge is asked about"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s14b-ship-"))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.tmp)], check=False))
        self.zip = self.tmp / "candidate.zip"
        self.zip.write_bytes(self.BYTES)
        self.digest = hashlib.sha256(self.BYTES).hexdigest()

    def rows(self, signoff, *, declared: bool = True) -> list:
        rows = [_release_seed()] + (_declared_rows() if declared else [])
        rows.append({"event": "tropo.release.candidate_built", "ts": "2026-09-13T00:00:00Z",
                     "actor": "talos-t76", "data": {"release_run_uid": RUN, "candidate_sha256": self.digest}})
        for i, name in enumerate(("full-validator", "release-harness", "external-test", "cold-walk")):
            rows.append({"event": "step_completed", "ts": f"2026-09-13T00:0{i}:00Z", "actor": "talos-t76", "data": {}})
            rows.append({"event": "release-verification-receipt", "ts": f"2026-09-13T00:0{i}:01Z",
                         "actor": "talos-t76", "data": _receipt(name, self.digest, f"2026-09-13T00:0{i}:01Z")})
        if signoff is not None:
            rows.append(signoff)
        return rows

    def ship(self, rows) -> tuple:
        run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=self.tmp))
        _save_snapshot(run_dir)
        (run_dir / "run.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        out = subprocess.run([sys.executable, "-B", str(SHIP), "--run-dir", str(run_dir),
                              "--candidate", str(self.zip)], capture_output=True, text=True, cwd=self.tmp,
                             env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        return out.returncode, (out.stdout + out.stderr).strip()

    def test_go_on_a_legacy_answer_scoped_to_the_fire_step(self):
        code, text = self.ship(self.rows(_legacy_signoff(FIRE)))
        self.assertEqual(code, 0, text)
        self.assertIn("said go", text)

    def test_no_when_the_only_accepted_answer_is_a_test_acceptance(self):
        code, text = self.ship(self.rows(_legacy_signoff(WALK)))
        self.assertEqual(code, 1, text)
        self.assertIn("covering the public-fire decision", text)
        self.assertIn("A test or encounter acceptance is not fire authorization", text)

    def test_go_on_a_new_format_answer_bound_to_these_bytes_and_no_on_other_bytes(self):
        d = _decls()
        code, text = self.ship(self.rows(_new_signoff([f"{FIRE}#0"], d, candidate=self.digest)))
        self.assertEqual(code, 0, text)
        code, text = self.ship(self.rows(_new_signoff([f"{FIRE}#0"], d, candidate="e" * 64)))
        self.assertEqual(code, 1, text)
        self.assertIn("covering the public-fire decision", text)
        code, text = self.ship(self.rows(_new_signoff([f"{FIRE}#0"], d)))
        self.assertEqual(code, 1, f"an outward decision binds to bytes: {text}")

    def test_no_when_the_fire_criteria_moved_after_the_answer(self):
        stale = _decls()
        answer = _new_signoff([f"{FIRE}#0"], stale, candidate=self.digest)
        rows = self.rows(answer)
        rows.append({"event": "step_criteria_amended",
                     "data": {"step_id": FIRE, "exit_criteria": ["human: inserted"] + stale[FIRE]}})
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)

    def test_with_no_declared_terminal_leaf_only_a_legacy_answer_scoped_to_it_is_a_go(self):
        """A journal that never declared the fire step (the shadow judge's own
        suite's shape) accepts a legacy answer scoped to that step and nothing
        else: a cold-walk acceptance is still not a go."""
        code, text = self.ship(self.rows(_legacy_signoff(FIRE), declared=False))
        self.assertEqual(code, 0, text)
        code, text = self.ship(self.rows(_legacy_signoff(WALK), declared=False))
        self.assertEqual(code, 1, text)
        self.assertIn("covering the public-fire decision", text)
        code, text = self.ship(self.rows(_new_signoff([f"{FIRE}#0"], _decls(), candidate=self.digest), declared=False))
        self.assertEqual(code, 1, f"a new-format answer needs the declarations it binds to: {text}")

    def test_the_drivers_cannot_say_go_to_the_fire_either(self):
        code, text = self.ship(self.rows(_legacy_signoff(FIRE, actor="talos-t76")))
        self.assertEqual(code, 1, text)
        self.assertIn("did not drive", text)


class TheFireGateRequiresTheFireCriterion(unittest.TestCase):
    """Case 37: release_authorization._has_human_signoff — the public-ship gate —
    covers the actual fire criterion, never any accepted signoff in the run."""

    def folder(self, rows) -> Path:
        run = Path(tempfile.mkdtemp(prefix="f1-s14b-gate-"))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(run)], check=False))
        _save_snapshot(run)
        (run / "run.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        return run

    def base(self, *, candidate=None) -> list:
        rows = [_release_seed()]
        rows += _declared_rows()
        rows.append({"event": "step_completed", "actor": AGENT, "step": WALK, "data": {}})
        if candidate:
            rows.append({"event": "tropo.release.candidate_built",
                         "data": {"release_run_uid": RUN, "candidate_sha256": candidate}})
        return rows

    def test_legacy_scope_to_the_fire_step_passes_and_a_test_scope_or_no_scope_does_not(self):
        self.assertTrue(ra._has_human_signoff(self.folder(self.base() + [_legacy_signoff(FIRE)])))
        self.assertFalse(ra._has_human_signoff(self.folder(self.base() + [_legacy_signoff(WALK)])))
        scopeless = {"event": "human_signoff", "actor": HUMAN, "data": {"verdict": "accepted"}}
        self.assertFalse(ra._has_human_signoff(self.folder(self.base() + [scopeless])))

    def test_new_format_must_list_the_fire_criterion_match_the_snapshot_and_name_the_bytes(self):
        d = _decls()
        self.assertFalse(ra._has_human_signoff(self.folder(self.base() + [_new_signoff([f"{FIRE}#0"], d)])),
                         "release answers require complete identity and an active candidate")
        self.assertFalse(ra._has_human_signoff(self.folder(self.base() + [_new_signoff([f"{WALK}#0"], d)])))
        with_candidate = self.base(candidate="a" * 64)
        self.assertTrue(ra._has_human_signoff(self.folder(
            with_candidate + [_new_signoff([f"{FIRE}#0"], d, candidate="a" * 64)])))
        self.assertFalse(ra._has_human_signoff(self.folder(
            with_candidate + [_new_signoff([f"{FIRE}#0"], d, candidate="b" * 64)])))
        moved = self.base() + [_new_signoff([f"{FIRE}#0"], d),
                               {"event": "step_criteria_amended",
                                "data": {"step_id": FIRE, "exit_criteria": ["human: inserted"] + d[FIRE]}}]
        self.assertFalse(ra._has_human_signoff(self.folder(moved)))

    def test_independence_is_still_the_gates_own_rule(self):
        rows = self.base() + [_legacy_signoff(FIRE, actor=AGENT)]  # the run's executor
        self.assertFalse(ra._has_human_signoff(self.folder(rows)))

    def test_settled_history_keeps_its_original_reading_and_a_pending_fire_does_not(self):
        """§2: 'insufficient scope for a PENDING outward action requires an explicit
        correctly scoped answer'. v1.95's journal signed external-test and the
        cold-walk, never the fire step, and its closure is recorded: that history is
        not re-signed. The same rows with no closure are a pending fire and refuse."""
        pending = self.base() + [_legacy_signoff(WALK)]
        self.assertFalse(ra._has_human_signoff(self.folder(pending)))
        settled = pending + [{"event": "tropo.release.closed", "data": {"release_run_uid": RUN}}]
        self.assertFalse(ra._has_human_signoff(self.folder(settled)),
                         "a bare close assertion is not settled publisher history")
        # independence still holds on settled history: the executor's own signoff never counted
        settled_self = self.base() + [_legacy_signoff(WALK, actor=AGENT),
                                      {"event": "tropo.release.closed", "data": {"release_run_uid": RUN}}]
        self.assertFalse(ra._has_human_signoff(self.folder(settled_self)))


class TheWiring(unittest.TestCase):
    """Case 38: the four readers and both writers really go through the helper."""

    def test_the_engine_threads_the_owning_step_and_index_and_both_writers_share_one_payload(self):
        src = ENGINE.read_text(encoding="utf-8")
        self.assertIn("owning_step=consumer_step, criterion_index=index", src)
        self.assertIn("context=_signoff_context(events)", src)
        self.assertEqual(src.count("data=_signoff_data("), 2, "both writers, one payload builder")
        self.assertIn('rs.add_argument("--satisfies-criteria"', src)
        self.assertIn("args.satisfies_criteria.split(\",\")", src)

    def test_the_shadow_judge_and_the_fire_gate_ask_for_the_fire_criterion(self):
        ship = SHIP.read_text(encoding="utf-8")
        self.assertIn("go = human_go(rows, digest, run_folder=run_dir)", ship)
        self.assertIn("_st.fire_criterion_ids(decls)", ship)
        auth = AUTH.read_text(encoding="utf-8")
        self.assertIn("_targets.fire_criterion_ids(decls)", auth)
        self.assertIn("candidate_sha256=candidate, context=context)", auth)
        self.assertIn("public-fire criterion (terminal leaf 3dd817cb)", auth)

    def test_the_operator_command_names_the_flag(self):
        bindings = BINDINGS.read_text(encoding="utf-8")
        self.assertIn("--satisfies-criteria <step_uid#index,...>", bindings)
        help_text = subprocess.run([sys.executable, "-B", str(ENGINE), "--activation-uid", "x", "resume", "--help"],
                                   capture_output=True, text=True).stdout
        self.assertIn("--satisfies-criteria", help_text)


if __name__ == "__main__":
    unittest.main()
