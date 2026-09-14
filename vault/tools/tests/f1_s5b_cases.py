#!/usr/bin/env python3
"""F1 build-plan step 5b — legs and the produce key: cases 14–17.

Design: agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md r4.1 §5 ("Legs and
the produce key (5b)") and §8 cases 14–17; Argus A179's r4.1 review correction 2 (the
produce key validates independently resolved identity through `bound_policy`; a copied row
cannot establish its own expected identity; no folder-hash exemption) and his 5b answers
(agents/argus/.tropo-capsule/workspace/a179/coordination/t75-execution-direction.md: the
notify step is a leg node; DRIFTED refuses the mint; freeze and fire read the bound
selection together; case 14 tests `[machinery]` and `[first-minute, machinery]`, and
`[patch, machinery]` stays invalid by the locked claim grammar).

THE FIXTURES ARE BORROWED, NOT COPIED. Cases 14–16 run on f1_s4_cases.PolicySkipStudio
(a journal built through bootstrap's own binding constructor, the real engine loaded
isolated, `cli()` driving the engine's `main()`), declared with the release graph AS THE
NODE FILES DECLARE IT, legs included (`GRAPH` below; `test_f1_step5b_legs_and_produce_key`
pins that shape against the files). Case 17 runs on f1_s7_cases.ComposedStudio: the real
lock, the real bootstrap, the real writer, the real walker — with the freeze in the walked
profile for the first time, which is why the walk reaches the freeze DOOR.

THE ONE SUBSTITUTION for the produce key: `release_authorization`'s module roots
(`VAULT_ROOT`, `PIPELINE_RUNS`, `VAULT_FILES`) are pointed at the scratch studio for the
duration of a case, exactly as its own gauntlet (`test_release_authorization.py`) does.
Nothing inside the module is stubbed: `mint_key` and `require_release_authorization` are
the shipped entry points, reading the scratch run's own journal, state file and entries.

Each case names, in its docstring, the mutation that must turn it red; the 5b receipt
records which were proven.

A MIXIN, NOT A TestCase: `test_release_claims_f1.py`'s `ReleaseComposition` mixes it in,
so AC7's locked command runs it (design §8: "ReleaseComposition (AC7) takes the leg and
composed cases"). Running this file directly runs it alone.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import shutil
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
STUDIO = TOOLS.parent.parent
VAULT_FILES = TOOLS.parent / "files"
for _path in (str(TOOLS), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import f1_s4_cases as s4  # noqa: E402
import f1_s5_cases as s5  # noqa: E402
import f1_s7_cases as s7  # noqa: E402
import test_f1_piece_f_refresh as pf  # noqa: E402
from f1_s4_cases import ACTIVATION_UID, ACTOR, LEDGER, NODE, RUN_UID, PolicySkipStudio, _decl  # noqa: E402
from lib import release_applicability as ra  # noqa: E402
from lib import release_legs as legs  # noqa: E402
from lib import release_package as rp  # noqa: E402
from lib import release_verify as rv  # noqa: E402
from lib.release_bindings import binding_from_declaration  # noqa: E402
from lib.release_profile import ReleaseProfile, SlotSpec  # noqa: E402

_SCRIPTS = STUDIO / ".tropo" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
from lib import release_authorization as auth  # noqa: E402

FULL, HARNESS, EXTERNAL, COLD = (NODE[name] for name in rv.INSTRUMENTS)
FREEZE = "7de2c49f"
FAN_IN = "f9365ede"
DOC, TEST = legs.LEG_TRIGGER_NODES
NOTIFY = legs.LEG_NOTIFY_NODE
WAIT = legs.LEG_JOIN_NODE
PRODUCE = "8654900a"

#: (node, depends_on_steps, verification_class): the release graph as the node
#: files declare it. The drift module pins the leg shape against those files.
GRAPH = (
    (FAN_IN, (), True),
    (DOC, (FAN_IN,), False),
    (TEST, (FAN_IN,), False),
    (NOTIFY, (DOC, TEST), False),
    (WAIT, (FAN_IN, NOTIFY), False),
    (PRODUCE, (WAIT,), True),
    (FULL, (PRODUCE,), True),
    (HARNESS, (FULL,), True),
    (EXTERNAL, (HARNESS,), False),
    (COLD, (EXTERNAL,), True),
    (FREEZE, (COLD,), True),
)


def graph_declarations() -> dict:
    out = {}
    for uid, deps, vc in GRAPH:
        decl = _decl(uid, vc=vc)
        decl["depends_on_steps"] = list(deps)
        out[uid] = decl
    return out


def _old_fingerprint(run_folder: Path) -> str:
    """The pre-5b canonical formula, verbatim, so byte-identity is asserted
    against what shipped rather than against the new code's own idea of it."""
    events = auth._read_run_events(run_folder)
    work = [e for e in events if e.get("event") in auth._WORK_EVENTS]
    canonical = "\n".join(f"{e.get('event')}|{auth._step(e)}|{auth._verdict(e)}" for e in work)
    nonce = json.loads((run_folder / "run.state.json").read_text(encoding="utf-8"))["run_nonce"]
    return hashlib.sha256((f"run_nonce:{nonce}" + "\n" + canonical).encode("utf-8")).hexdigest()


class LegsAndProduceKeyCases:
    """AC7, the step 5b half: one leg answer, one waived cascade, two doors on one selection."""

    #: The same `main()`-driving helper the writer and overlay cases use.
    cli = s4.ReceiptParityWriterCases.cli
    projection = s5.PolicyOverlayCases.projection

    # -- scaffolding -------------------------------------------------------

    def legs_run(self, claims="[patch]", **kw) -> PolicySkipStudio:
        studio = PolicySkipStudio(claims, declarations=graph_declarations(), **kw)
        self.addCleanup(studio.cleanup)
        studio.use_ledger(LEDGER)
        return studio

    def verify_fan_in(self, studio: PolicySkipStudio) -> None:
        """The fan-in step, run for real: start, then complete through its
        declared command (`/usr/bin/true`), which earns its receipt."""
        for argv in (("step-start", FAN_IN),
                     ("step-complete", FAN_IN, "--artifact-links", "none")):
            code, out, err = self.cli(studio, *argv)
            self.assertEqual(code, 0, f"{argv[0]} {FAN_IN}: {out}{err}")

    def binding_row(self, studio: PolicySkipStudio) -> dict:
        rows = [row for row in studio.rows() if row.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT]
        self.assertEqual(len(rows), 1, "precondition: exactly one binding row")
        return rows[0]

    def rewrite_rows(self, studio: PolicySkipStudio, rows: list) -> None:
        (studio.run_dir / "run.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")

    @contextlib.contextmanager
    def produce_key_at(self, studio: PolicySkipStudio):
        """`release_authorization` rooted at the scratch studio (its gauntlet's own move)."""
        saved = (auth.VAULT_ROOT, auth.PIPELINE_RUNS, auth.VAULT_FILES)
        auth.VAULT_ROOT = studio.root
        auth.PIPELINE_RUNS = studio.root / "vault" / "pipeline-runs"
        auth.VAULT_FILES = studio.files
        try:
            yield
        finally:
            auth.VAULT_ROOT, auth.PIPELINE_RUNS, auth.VAULT_FILES = saved

    # -- case 15: the leg overlay, in order ---------------------------------

    def test_the_leg_nodes_read_not_applicable_behind_satisfied_upstream_and_the_join_opens(self):
        """Case 15. Under patch the VERIFIED binding requires no leg. With the
        fan-in step unrun nothing is overlaid (the two triggers depend on it);
        once it verifies, the two triggers and the notify step read
        `not_applicable` in one fixpoint and the join `2e9b1db7` becomes
        eligible with no leg opened and nobody notified. Under `[machinery]` and
        `[first-minute, machinery]` both legs are required: nothing is overlaid,
        the triggers are the eligible steps and the join is not. `[patch,
        machinery]` is invalid by the locked claim grammar and never becomes a
        run (Argus, 5b answer 6).

        Mutation: drop the leg nodes from `_apply_policy_overlay`'s pending set.
        """
        with self.subTest("patch: nothing overlaid ahead of the fan-in step"):
            studio = self.legs_run("[patch]")
            state = self.projection(studio)
            self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_VERIFIED)
            for node in (DOC, TEST, NOTIFY, WAIT):
                self.assertEqual(state["step_status"][node], "declared", node)
            self.assertIn(FAN_IN, state["eligible_steps"])
            self.assertNotIn(WAIT, state["eligible_steps"])

        with self.subTest("patch: fan-in verified → legs not applicable, join eligible"):
            self.verify_fan_in(studio)
            state = self.projection(studio)
            self.assertEqual(state["step_status"][FAN_IN], "verified")
            for node in legs.LEG_NODES:
                self.assertEqual(state["step_status"][node], "not_applicable", node)
            self.assertIn(WAIT, state["eligible_steps"])
            self.assertNotIn(PRODUCE, state["eligible_steps"], "the join has not run")
            self.assertNotIn(DOC, state["eligible_steps"], "a not-applicable trigger is not eligible")

        for claims in ("[machinery]", "[first-minute, machinery]"):
            with self.subTest(f"{claims}: both legs required, nothing overlaid"):
                studio = self.legs_run(claims)
                self.verify_fan_in(studio)
                state = self.projection(studio)
                self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_VERIFIED)
                self.assertEqual(self.binding_row(studio)["data"]["required_legs"], ["doc", "test"])
                for node in legs.LEG_NODES:
                    self.assertEqual(state["step_status"][node], "declared", node)
                self.assertIn(DOC, state["eligible_steps"])
                self.assertIn(TEST, state["eligible_steps"])
                self.assertNotIn(WAIT, state["eligible_steps"])

        with self.subTest("[patch, machinery] is not a claim set the grammar admits"):
            with self.assertRaises(rv.VerifyRefusal):
                PolicySkipStudio("[patch, machinery]", declarations=graph_declarations())

    # -- case 14: both wait callers read the one leg answer -----------------

    def test_the_wait_step_completes_with_no_leg_opened_and_records_the_binding_it_read(self):
        """Case 14, the engine caller. Under patch, `step-complete 2e9b1db7`
        passes the leg wait with NO leg row in the journal (before 5b it refused:
        "records no doc leg"), and its step_completed payload carries
        `release_legs`: required `[]`, the basis in words, and the
        `binding_sha256` of the binding it read. Under `[machinery]` and
        `[first-minute, machinery]` the same wait, asked directly, refuses for
        both legs, and the join is not even eligible.

        Mutation: pass `required=RELEASE_LEGS` from `_assert_release_legs_settled`
        (the pre-5b caller): the patch completion refuses.
        """
        studio = self.legs_run("[patch]")
        self.verify_fan_in(studio)
        binding_sha = self.binding_row(studio)["data"]["binding_sha256"]
        self.assertFalse(any((row.get("data") or {}).get("pipeline_class") in ("doc-pipeline", "test-pipeline")
                             for row in studio.rows()), "precondition: no leg was ever opened")
        code, out, err = self.cli(studio, "step-start", WAIT)
        self.assertEqual(code, 0, f"step-start {WAIT}: {out}{err}")
        code, out, err = self.cli(studio, "step-complete", WAIT, "--artifact-links", "none")
        self.assertEqual(code, 0, f"step-complete {WAIT}: {out}{err}")
        completed = [row for row in studio.rows()
                     if row.get("event") == "step_completed" and row.get("step") == WAIT]
        self.assertEqual(len(completed), 1)
        record = completed[0]["data"].get("release_legs")
        self.assertEqual(record, {"required": [], "basis": "none required by the run's bound claim policy",
                                  "binding_sha256": binding_sha})
        state = self.projection(studio)
        self.assertIn(state["step_status"][WAIT], ("completed", "verified"))
        self.assertIn(PRODUCE, state["eligible_steps"], "the produce step opens behind the join")

        for claims in ("[machinery]", "[first-minute, machinery]"):
            with self.subTest(f"{claims}: the wait refuses for both legs"):
                studio = self.legs_run(claims)
                self.verify_fan_in(studio)
                engine = studio.engine
                _activation, pr, _folder, events, state = engine.load_run(ACTIVATION_UID)
                self.assertNotIn(WAIT, engine.compute_eligible_steps(
                    state, engine.get_step_declarations(events), events=events,
                    activation_uid=ACTIVATION_UID, applicability=engine._policy_applicability(state)))
                with self.assertRaises(Exception) as caught:
                    engine._assert_release_legs_settled(ACTIVATION_UID, pr, WAIT, events, state)
                self.assertIn("2 of 2 release leg(s)", str(caught.exception))
                self.assertIn("records no doc leg", str(caught.exception))

    def test_the_build_puts_the_leg_record_on_the_candidate_it_builds(self):
        """Case 14, the build caller's payload. `stage6_freeze_package(...,
        legs=record)` — the record `stage6_package_authority` returns, built by
        the same `leg_wait_record` the engine uses — lands on the candidate_built
        payload verbatim, so the candidate names the proof it was built on.
        (`stage6_package_authority` itself needs a locked fan-in manifest; the
        wiring module pins that it passes `required=` and returns the record.)

        Mutation: drop `payload["release_legs"]` from `stage6_freeze_package`.
        """
        studio = self.legs_run("[patch]")
        record = legs.leg_wait_record((), [], binding_sha256=self.binding_row(studio)["data"]["binding_sha256"])
        build = pf._build_tool()
        zip_file = studio.root / "tropo-9.9.9-legs.zip"
        zip_file.write_bytes(b"F1 step 5b: the bytes the leg record rides on")
        real_roots = build.tropo_roots
        build.tropo_roots = pf._ScratchRoots(real_roots, studio.root)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                new_sha = build.stage6_freeze_package(studio.identity(), str(zip_file), "9.9.9",
                                                      legs=record)
        finally:
            build.tropo_roots = real_roots
        built = [row for row in studio.rows()
                 if rp.event_type(row) == rp.CANDIDATE_BUILT_EVENT
                 and str((row.get("data") or {}).get("candidate_sha256") or "") == new_sha]
        self.assertEqual(len(built), 1, "the rebuild appended one candidate")
        self.assertEqual(built[0]["data"]["release_legs"], record)

    # -- case 16: the produce key -------------------------------------------

    def test_the_produce_key_waives_the_cascade_only_for_a_verified_binding_that_requires_no_leg(self):
        """Case 16. On a patch run with the fan-in step completed and NO trigger
        completions, `mint_key` mints (the verified binding waives both
        triggers) and `require_release_authorization` authorizes: the binding
        row is in the work record as `policy_context_bound|-|<recomputed sha>`.
        Then every way the exemption must NOT be granted, each through the
        shipped entry points:
          · no activation supplied (a legacy caller) → the cascade refuses;
          · the payload edited before mint → DRIFTED, the mint refuses;
          · the payload edited after mint → the gate refuses (the canonical line moved);
          · the qualification ledger changed after mint → the gate still authorizes (no ledger read);
          · the row's identity rewritten as if copied from another run → the mint refuses;
          · a second binding appended after mint → the gate refuses;
          · the wrong activation → the mint refuses;
          · a dev run carrying a binding row → nothing waived, the cascade refuses.

        Mutations: hash the stored `binding_sha256` instead of recomputing
        (the edit-after-mint leg stays green); read `_extract_run_uid` (the
        folder-hash fallback) in `_bound_leg_waiver` (the copied-row leg).
        """
        studio = self.legs_run("[patch]")
        self.verify_fan_in(studio)
        self.projection(studio)  # run.state.json carries pipeline_run_uid and the nonce
        run_folder = studio.run_dir

        with self.produce_key_at(studio):
            with self.subTest("no activation, no exemption"):
                with self.assertRaises(auth.ReleaseAuthorizationError) as caught:
                    auth.compute_fingerprint(run_folder)
                self.assertIn("cascade", str(caught.exception))

            with self.subTest("patch mints and authorizes with no trigger completion"):
                key = auth.mint_key(ACTIVATION_UID)
                self.assertEqual(key["run_uid"], RUN_UID)
                fingerprint = key["fingerprint"]
                self.assertEqual(auth.require_release_authorization(ACTIVATION_UID)["fingerprint"],
                                 fingerprint)
                #: the binding row is part of the record, hashed from its payload
                row = self.binding_row(studio)
                line = auth._canonical_line(row)
                self.assertEqual(line, f"policy_context_bound|-|{ra.canonical_binding_sha(row['data'])}")

            with self.subTest("the ledger moving after mint changes nothing the key reads"):
                studio.engine._current_qualification = lambda vault_root: (frozenset(), {})
                self.assertEqual(auth.require_release_authorization(ACTIVATION_UID)["fingerprint"],
                                 fingerprint)

            with self.subTest("a second binding appended after mint refuses at the gate"):
                rows = studio.rows()
                self.rewrite_rows(studio, rows + [dict(self.binding_row(studio))])
                with self.assertRaises(auth.ReleaseAuthorizationError):
                    auth.require_release_authorization(ACTIVATION_UID)
                self.rewrite_rows(studio, rows)
                auth.require_release_authorization(ACTIVATION_UID)  # restored, authorized again

            with self.subTest("the payload edited after mint refuses at the gate"):
                rows = studio.rows()
                edited = [dict(r) for r in rows]
                for r in edited:
                    if r.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT:
                        r["data"] = dict(r["data"], required_legs=["doc", "test"])
                self.rewrite_rows(studio, edited)
                with self.assertRaises(auth.ReleaseAuthorizationError):
                    auth.require_release_authorization(ACTIVATION_UID)
                self.rewrite_rows(studio, rows)

            with self.subTest("a consistent re-hash of a field the reader does not compare still moves the key"):
                #: `bound_policy` compares the payload's recomputed hash to its
                #: stored one and its policy fields to the run entry; a field it
                #: does not compare (the lock record's timestamp), edited with the
                #: stored hash recomputed to match, still reads VERIFIED. The
                #: canonical line hashes the payload itself, so the key moves
                #: anyway. Hashing the STORED field instead would let this through.
                rows = studio.rows()
                edited = [dict(r) for r in rows]
                for r in edited:
                    if r.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT:
                        data = json.loads(json.dumps(r["data"]))
                        data["lock_record"]["locked_at"] = "2026-01-01T00:00:00Z"
                        data["binding_sha256"] = ra.canonical_binding_sha(data)
                        r["data"] = data
                self.rewrite_rows(studio, edited)
                context = ra.bound_policy(
                    studio.rows(), studio.engine.read_vault_entry(RUN_UID)["frontmatter"],
                    activation_uid=ACTIVATION_UID, run_uid=RUN_UID,
                    release_root_uid=auth.RELEASE_PIPELINE_ROOT_UID,
                    declared_pipeline_uid=auth.RELEASE_PIPELINE_ROOT_UID)
                self.assertTrue(context.verified, "precondition: the reader cannot see this edit")
                with self.assertRaises(auth.ReleaseAuthorizationError) as caught:
                    auth.require_release_authorization(ACTIVATION_UID)
                self.assertIn("fingerprint", str(caught.exception))
                self.rewrite_rows(studio, rows)

            with self.subTest("the folder name never grants the exemption"):
                #: Argus correction 2: "do not rely on the folder-hash fallback as
                #: a governed run identity for granting policy exemptions". The
                #: run folder is named release-pipeline-<run uid>-<date>, so
                #: `_extract_run_uid` would still answer the run uid from the
                #: folder name once run.state.json stops naming it; the waiver
                #: reads only the state file, and with nothing there waives nothing.
                state_path = run_folder / "run.state.json"
                state_text = state_path.read_text(encoding="utf-8")
                state = json.loads(state_text)
                self.assertEqual(state.pop("pipeline_run_uid"), RUN_UID)
                state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                try:
                    self.assertEqual(auth._extract_run_uid(run_folder), RUN_UID,
                                     "precondition: the folder name alone still resolves the uid")
                    with self.assertRaises(auth.ReleaseAuthorizationError) as caught:
                        auth.compute_fingerprint(run_folder, activation_uid=ACTIVATION_UID)
                    self.assertIn("cascade", str(caught.exception))
                finally:
                    state_path.write_text(state_text, encoding="utf-8")

            with self.subTest("the wrong activation refuses at the mint"):
                with self.assertRaises(auth.ReleaseAuthorizationError):
                    auth.compute_fingerprint(run_folder, activation_uid="00000000")

            with self.subTest("the payload edited before mint reads DRIFTED and refuses the mint"):
                rows = studio.rows()
                edited = [dict(r) for r in rows]
                for r in edited:
                    if r.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT:
                        r["data"] = dict(r["data"], required_legs=["doc"])
                self.rewrite_rows(studio, edited)
                with self.assertRaises(auth.ReleaseAuthorizationError) as caught:
                    auth.compute_fingerprint(run_folder, activation_uid=ACTIVATION_UID)
                self.assertIn("drifted", str(caught.exception))
                self.rewrite_rows(studio, rows)

            with self.subTest("a row copied from another run establishes no identity of its own"):
                rows = studio.rows()
                edited = [dict(r) for r in rows]
                for r in edited:
                    if r.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT:
                        r["data"] = dict(r["data"], pipeline_run_uid="feedbeef", activation_uid="feedbee1")
                        r["trace_id"] = "feedbee1"
                self.rewrite_rows(studio, edited)
                with self.assertRaises(auth.ReleaseAuthorizationError) as caught:
                    auth.compute_fingerprint(run_folder, activation_uid=ACTIVATION_UID)
                self.assertIn("drifted", str(caught.exception))
                self.rewrite_rows(studio, rows)

        with self.subTest("a dev run carrying a binding row waives nothing"):
            dev = self.legs_run("[patch]", pipeline=s4.DEV_PIPELINE_UID)
            self.assertFalse(any(row.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT for row in dev.rows()))
            self.rewrite_rows(dev, [dict(self.binding_row(studio))] + dev.rows())
            self.verify_fan_in(dev)
            self.projection(dev)
            with self.produce_key_at(dev):
                with self.assertRaises(auth.ReleaseAuthorizationError) as caught:
                    auth.compute_fingerprint(dev.run_dir, activation_uid=ACTIVATION_UID)
                self.assertIn("cascade", str(caught.exception))
                self.assertNotIn("drifted", str(caught.exception))

    def test_a_pre_f1_run_fingerprints_byte_identically_with_and_without_the_context(self):
        """Case 16, the preservation half (Argus: "preserve pre-F1
        fingerprints"). A run with no binding row and both triggers completed
        hashes to the SAME value through the legacy call, through the new call
        with an activation, and through the pre-5b formula computed verbatim
        here. Mutation: put a line into the record for a run with no binding row.
        """
        studio = self.legs_run("[patch]")
        rows = [row for row in studio.rows() if row.get("event") != ra.POLICY_CONTEXT_BOUND_EVENT]
        self.rewrite_rows(studio, rows)
        self.verify_fan_in(studio)
        for step in (DOC, TEST):
            studio.append_raw({"event": "step_completed", "ts": "2026-09-12T02:00:00Z", "actor": ACTOR,
                               "step": step, "schema_version": 2, "trace_id": ACTIVATION_UID, "data": {}})
        self.projection(studio)
        with self.produce_key_at(studio):
            legacy = auth.compute_fingerprint(studio.run_dir)
            with_context = auth.compute_fingerprint(studio.run_dir, activation_uid=ACTIVATION_UID)
        self.assertEqual(legacy, with_context)
        self.assertEqual(legacy, _old_fingerprint(studio.run_dir))

    # -- case 17: the composed run reaches the freeze door -------------------

    def verify_profile_with_freeze(self) -> ReleaseProfile:
        """The real profile's verify slot: the four instruments AND the freeze."""
        fm = s7._frontmatter(VAULT_FILES / f"{s7.PROFILE_UID}.md")
        slot = next(s for s in fm["slots"] if s.get("slot") == s7.VERIFY_SLOT)
        rows = [row for row in slot["steps"]
                if str(row.get("step_uid")) in (FULL, HARNESS, EXTERNAL, COLD, FREEZE)]
        return ReleaseProfile(
            uid=str(fm["uid"]), product=str(fm["product"]),
            pipeline_uid=str(fm["pipeline_uid"]),
            slots=(SlotSpec(slot=s7.VERIFY_SLOT, gate_contract=slot["gate_contract"],
                            steps=tuple(binding_from_declaration(r) for r in rows)),))

    def scratch_freeze_door(self, studio: s7.ComposedStudio):
        """The shipped freeze tool, imported from the scratch studio's own tools."""
        scratch_tools = studio.root / "vault" / "tools"
        path = scratch_tools / "tropo-freeze-release-candidate.py"
        if not path.is_file():
            shutil.copy2(TOOLS / "tropo-freeze-release-candidate.py", path)
        spec = importlib.util.spec_from_file_location(f"f1_s5b_freeze_{id(studio):x}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def walk_to_the_freeze(self, studio: s7.ComposedStudio, candidate: Path):
        """The real walker under --execute, the freeze's runtime arguments
        supplied through its adapter, a driver that records the engine calls it
        would make. Returns (outcome, calls, the freeze tool's stderr)."""
        walker = s7.runner()
        calls = []
        #: The TempStudio copies the tools the lock and bootstrap need; the
        #: freeze door is walked here for the first time, so its shipped copy
        #: goes beside them. The walker loads it from the scratch studio's own
        #: tools directory, the way a real walk would.
        scratch_tools = studio.root / "vault" / "tools"
        for name in ("tropo-freeze-release-candidate.py",):
            if not (scratch_tools / name).is_file():
                shutil.copy2(TOOLS / name, scratch_tools / name)

        def drive(ctx, sub, uid, extra=None):
            calls.append((sub, uid))
            return None

        context = walker.RunContext(
            vault_root=studio.root, release_plan_uid=s7.PLAN_UID,
            run_dir=studio.run_dir, activation_uid=studio.activation_uid,
            candidate=candidate, actor=s7.ACTOR)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            outcome = walker.walk(self.verify_profile_with_freeze(),
                                  base_dir=studio.root / "vault" / "tools",
                                  execute=True, context=context, drive=drive)
        return outcome, calls, err.getvalue()

    def test_the_freeze_door_reads_the_bound_selection_on_the_composed_run(self):
        """Case 17. On the run the real lock and bootstrap produced, with
        full-validator and release-harness passed through the engine's receipt
        writer and external-test and cold-walk materialized through the real
        `apply-policy-skip`, the real walk reaches `7de2c49f` and the shipped
        freeze tool PASSES on the bound selection and emits `package_frozen` for
        the candidate's bytes — the pre-F1 reader refused this run outright,
        reading its two claim-policy rows as contradictions of the fixed four.
        Then a claim-policy row planted for full-validator (a selected
        instrument, which no writer will build) is refused by name, and only by
        that name; and with external-test's row removed the halt moves earlier,
        to that node's POLICY_PENDING command, before the door is reached.

        Mutation: drop `**selection_gate_kwargs(...)` from the freeze door
        (the pre-F1 reader): the first walk fails at the freeze naming
        external-test.
        """
        studio = s7.ComposedStudio(self)
        studio.lock()
        studio.bootstrap()
        sha = studio.run("candidate").stdout.strip().splitlines()[-1]
        candidate = studio.root / "tropo-9.9.9.zip"
        self.assertEqual(hashlib.sha256(candidate.read_bytes()).hexdigest(), sha)
        for name in ("full-validator", "release-harness"):
            studio.run("executed", name)
        for name in ("external-test", "cold-walk"):
            self.assertIn(f"policy_skipped:{name}@",
                          studio.run("cli", "apply-policy-skip", name).stdout)
        state = studio.state()
        self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_VERIFIED)
        self.assertIn(FREEZE, state["eligible_steps"], "precondition: the freeze is reachable")

        with self.subTest("the door passes on the bound selection and freezes the bytes"):
            outcome, calls, stderr = self.walk_to_the_freeze(studio, candidate)
            frozen = [a for a in outcome.actions if a.step_uid == FREEZE]
            self.assertEqual(len(frozen), 1, [a.step_uid for a in outcome.actions])
            self.assertIsNone(frozen[0].error, f"the freeze refused: {stderr[-1500:]}")
            self.assertTrue(frozen[0].invoked)
            self.assertNotIn("REFUSED", stderr)
            self.assertIn(("step-start", FREEZE), calls)
            self.assertIn(("step-complete", FREEZE), calls)
            rows = studio.rows()
            frozen_rows = [r for r in rows if rp.event_type(r) == rp.PACKAGE_FROZEN_EVENT]
            self.assertEqual(len(frozen_rows), 1, "the door emitted exactly one freeze")
            self.assertEqual(frozen_rows[0]["data"]["package_sha256"], sha)
            self.assertNotIn("excused_instruments", frozen_rows[0]["data"],
                             "claim-policy exclusions are not excusals")

        with self.subTest("a claim-policy row standing in for a SELECTED instrument is contradicted by name"):
            #: The door's own reading, asked directly: the engine's projection
            #: would halt the walk at full-validator before the door (BLOCKED,
            #: an unauthorized policy row on a selected node), so the walk cannot
            #: carry this row to the freeze; `decide()` can be asked what it
            #: would say. With the bound selection the contradiction names
            #: full-validator against the selected PAIR; the pre-F1 reader
            #: (`required=None`, the mutation) names all three policy rows
            #: against the fixed four.
            rows = studio.rows()
            kept = [r for r in rows if rp.event_type(r) != rp.PACKAGE_FROZEN_EVENT
                    and not (r.get("event") == rv.RECEIPT_KIND
                             and (r.get("data") or {}).get("instrument") == "full-validator")]
            external = next(r for r in rows if r.get("event") == rv.RECEIPT_KIND
                            and (r.get("data") or {}).get("instrument") == "external-test"
                            and (r.get("data") or {}).get("skip_basis") == rv.SKIP_BASIS_CLAIM_POLICY)
            planted = json.loads(json.dumps(external))
            planted["data"]["instrument"] = "full-validator"
            planted["step"] = FULL
            version = rv.INSTRUMENT_CONTRACT_VERSIONS.get("full-validator", "")
            if version:
                planted["data"]["excluded_contract_version"] = version
            else:
                planted["data"].pop("excluded_contract_version", None)
            try:
                (studio.run_dir / "run.jsonl").write_text(
                    "\n".join(json.dumps(r) for r in kept + [planted]) + "\n", encoding="utf-8")
                door = self.scratch_freeze_door(studio)
                payload, refusal = door.decide(studio.run_dir, candidate)
                self.assertIsNotNone(refusal, "the door froze a run whose selected instrument was policy-skipped")
                self.assertIn("full-validator is required by this release's selected set "
                              "(full-validator, release-harness)", refusal)
                self.assertNotIn("external-test", refusal.split("selected set")[0])
            finally:
                (studio.run_dir / "run.jsonl").write_text(
                    "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

        with self.subTest("control: without external-test's row the halt moves earlier"):
            studio.drop_policy_row("external-test")
            studio.run("project")
            state = studio.state()
            self.assertEqual(state["policy_nodes"][EXTERNAL]["state"], rv.NODE_POLICY_PENDING)
            outcome, calls, stderr = self.walk_to_the_freeze(studio, candidate)
            self.assertEqual(outcome.status, "halted", stderr[-1500:])
            self.assertEqual(outcome.halted_at.step_uid, EXTERNAL,
                             f"halted at {outcome.halted_at.step_uid}: "
                             f"{outcome.halted_at.command}\n{json.dumps(state.get('policy_nodes'), indent=1)}")
            self.assertIn("apply-policy-skip external-test", outcome.halted_at.command)
            self.assertNotIn(("step-start", FREEZE), calls)

        studio.assert_production_untouched()


class LegsAndProduceKey(LegsAndProduceKeyCases, unittest.TestCase):
    """Runs these cases alone: python3 -B vault/tools/tests/f1_s5b_cases.py"""


if __name__ == "__main__":
    unittest.main()
