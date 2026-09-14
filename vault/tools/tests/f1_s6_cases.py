#!/usr/bin/env python3
"""F1 build-plan step 6 — the freeze binds the policy: cases 18–23.

Design note: agents/talos/.tropo-capsule/workspace/t76/f1/step6-design.md (Talos T76,
2026-09-13), against contract §1 ("bind its evaluated form and version to the existing
package_frozen payload. A changed claim or policy after freeze cannot silently reuse the old
evidence: follow the existing invalidation/re-freeze path"), §2 ("Print one grouped NOT
APPLICABLE / NOT RUN disclosure at freeze") and the plan board's row 6.

THE FIXTURES ARE BORROWED, NOT COPIED. Cases 18–23 run on f1_s4_cases.PolicySkipStudio
(the real engine loaded isolated, a journal built through bootstrap's own binding
constructor, `cli()` driving the engine's `main()`), the way 5a's overlay cases and 5b's
leg cases do. THE DOOR IS THE SHIPPED TOOL: `tropo-freeze-release-candidate.py` imported
from vault/tools and asked `decide()` and `main()` over the scratch run, exactly as the
runner's adapter asks it; nothing inside it is stubbed. The composed proof (the real lock,
bootstrap, writer and walker reaching the door) stays case 17's; case 18 asserts what that
door writes, on the same shape of run, without the lock-and-bootstrap subprocesses.

Each case names, in its docstring, the mutation that must turn it red; the step 6 receipt
records which were proven.

A MIXIN, NOT A TestCase: `test_release_claims_f1.py`'s `ReleaseComposition` mixes it in,
so AC7's locked command runs it. Running this file directly runs it alone.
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
for _path in (str(TOOLS), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import f1_s4_cases as s4  # noqa: E402
import f1_s5_cases as s5  # noqa: E402
import f1_s5b_cases as s5b  # noqa: E402
import f1_s7_cases as s7  # noqa: E402
from f1_s4_cases import ACTIVATION_UID, NODE, RUN_UID, PolicySkipStudio  # noqa: E402
from lib import release_applicability as ra  # noqa: E402
from lib import release_capsule_contract as rcc  # noqa: E402
from lib import release_package as rp  # noqa: E402
from lib import release_verify as rv  # noqa: E402

FULL, HARNESS, EXTERNAL, COLD = (NODE[name] for name in rv.INSTRUMENTS)
SUPERSEDE_TOOL = "tropo-supersede-release-package.py"


def _door():
    """The shipped freeze tool, as a module, from vault/tools."""
    path = TOOLS / "tropo-freeze-release-candidate.py"
    spec = importlib.util.spec_from_file_location("f1_s6_freeze_door", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FrozenPolicyCases:
    """AC7, the step 6 half: the freeze carries the policy it froze under, and says so."""

    #: The same helpers the overlay and leg cases use, not copies of them.
    cli = s4.ReceiptParityWriterCases.cli
    chain = s5.PolicyOverlayCases.chain
    executed = s5.PolicyOverlayCases.executed
    materialize = s5.PolicyOverlayCases.materialize
    excuse = s5.PolicyOverlayCases.excuse
    projection = s5.PolicyOverlayCases.projection

    # -- scaffolding -------------------------------------------------------

    def patch_run_at_the_door(self, *, materialized=("external-test", "cold-walk"),
                              passed=("full-validator", "release-harness")) -> PolicySkipStudio:
        """A [patch] run with its selected instruments passed and its excluded
        ones materialized through the real writer, projected, ready for the door."""
        studio = self.chain("[patch]")
        for name in passed:
            self.executed(studio, name)
        for name in materialized:
            self.materialize(studio, name)
        self.projection(studio)
        return studio

    def bound_selection_of(self, studio: PolicySkipStudio):
        fm = studio.engine.read_vault_entry(RUN_UID)["frontmatter"]
        return rv.selection_from_verified_binding(fm[rcc.RUN_POLICY_BINDING_KEY])

    def binding_sha_of(self, studio: PolicySkipStudio) -> str:
        rows = [r for r in studio.rows() if r.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT]
        self.assertEqual(len(rows), 1, "precondition: exactly one binding row")
        return rows[0]["data"]["binding_sha256"]

    def frozen_rows(self, studio: PolicySkipStudio) -> list:
        return [r for r in studio.rows() if rp.event_type(r) == rp.PACKAGE_FROZEN_EVENT]

    def rewrite_rows(self, studio: PolicySkipStudio, rows: list) -> None:
        (studio.run_dir / "run.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")

    def emit(self, door, studio: PolicySkipStudio) -> tuple:
        """`main --emit` over the scratch run; returns (exit code, stdout payload, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = door.main(["--run-dir", str(studio.run_dir),
                              "--candidate", str(studio.candidate), "--emit"])
        return code, json.loads(out.getvalue()), err.getvalue()

    @contextlib.contextmanager
    def frozen_row_edited(self, studio: PolicySkipStudio, edit) -> None:
        """Apply `edit(data)` to the active frozen row's data; restore afterwards."""
        rows = studio.rows()
        edited = [json.loads(json.dumps(r)) for r in rows]
        frozen = [r for r in edited if rp.event_type(r) == rp.PACKAGE_FROZEN_EVENT]
        self.assertEqual(len(frozen), 1, "precondition: exactly one frozen row to edit")
        edit(frozen[0]["data"])
        self.rewrite_rows(studio, edited)
        try:
            yield
        finally:
            self.rewrite_rows(studio, rows)

    # -- case 18: the freeze carries the policy it froze under ---------------

    def test_the_frozen_event_carries_the_bound_policy_and_the_grouped_disclosure(self):
        """Case 18. On a [patch] run whose two selected instruments passed and
        whose two excluded ones were materialized through the real writer, the
        shipped door PASSES, its payload carries the evaluated policy in the
        lock's own form (`policy_binding` over the VERIFIED binding), the
        binding's sha, and the grouped disclosure; `--emit` writes ONE
        `package_frozen` whose data carries the same three, the candidate's own
        identity through the one builder (`fan_in_digest` included), and no
        `excused_instruments` (nobody excused anything); and stderr prints the
        NOT APPLICABLE group with "did not run" in it.

        Mutation: drop `body["policy"]` from `_frozen_event_body` — the emitted
        row loses the block while the payload still has it.
        """
        door = _door()
        studio = self.patch_run_at_the_door()
        selection = self.bound_selection_of(studio)
        fm = studio.engine.read_vault_entry(RUN_UID)["frontmatter"]
        lock_mapping = {key: fm[rcc.RUN_POLICY_BINDING_KEY][key] for key in rv.POLICY_BINDING_KEYS}
        expected_policy = rv.policy_binding(selection)
        self.assertEqual(expected_policy, lock_mapping,
                         "precondition: nothing moved between lock and now, so the two agree")
        binding_sha = self.binding_sha_of(studio)

        with self.subTest("a contract strengthened between lock and freeze refuses the FIRST freeze"):
            #: Argus's C1: the freeze must not acquire a newer contract version
            #: while keeping the lock's excluded set and evidence. Nothing frozen.
            saved = dict(rv.INSTRUMENT_CONTRACT_VERSIONS)
            try:
                rv.INSTRUMENT_CONTRACT_VERSIONS["external-test"] = saved["external-test"] + ".stronger"
                payload, refusal = door.decide(studio.run_dir, studio.candidate)
            finally:
                rv.INSTRUMENT_CONTRACT_VERSIONS.clear()
                rv.INSTRUMENT_CONTRACT_VERSIONS.update(saved)
            self.assertIsNotNone(refusal, "the door froze under a strengthened contract")
            self.assertIn("the instrument contract versions", refusal)
            self.assertIn("Recovery:", refusal)
            self.assertNotIn("policy", payload)
            self.assertEqual(self.frozen_rows(studio), [])

        with self.subTest("the verdict payload carries the LOCK's policy and the disclosure"):
            payload, refusal = door.decide(studio.run_dir, studio.candidate)
            self.assertIsNone(refusal, refusal)
            self.assertEqual(payload["verdict"], "pass")
            self.assertEqual(payload["policy"], lock_mapping)
            self.assertEqual(payload["policy_binding_sha256"], binding_sha)
            self.assertEqual(payload["excused_instruments"], [])
            self.assertTrue(payload["disclosure"][0].startswith("— NOT APPLICABLE (2)"),
                            payload["disclosure"])
            self.assertEqual(payload["policy_exclusion_disclosure"], payload["disclosure"],
                             "with nobody excused, the policy group IS the disclosure")
            #: sa.skeptic record 152 (7): one spelling, one type — the top-level key
            #: is the NAMES, the same list the bound policy block carries under it.
            self.assertEqual(payload["policy_excluded_instruments"],
                             sorted(lock_mapping["policy_excluded_instruments"]))
            self.assertEqual(sum("did not run" in line for line in payload["disclosure"]), 2)

        with self.subTest("--emit writes the frozen event through the one builder, policy bound"):
            code, emitted, stderr = self.emit(door, studio)
            self.assertEqual(code, door.EXIT_FROZEN, stderr[-1500:])
            self.assertEqual(emitted["frozen_event_uid"], "emitted")
            frozen = self.frozen_rows(studio)
            self.assertEqual(len(frozen), 1, "exactly one freeze written")
            data = frozen[0]["data"]
            self.assertEqual(data["package_sha256"], studio.sha)
            self.assertEqual(data["policy"], expected_policy)
            self.assertEqual(data["policy_binding_sha256"], binding_sha)
            self.assertEqual(data["policy_excluded_instruments"], payload["policy_excluded_instruments"])
            self.assertEqual(sorted(data["policy_excluded_instruments"]),
                             sorted(data["policy"]["policy_excluded_instruments"]),
                             "the top-level key and the policy block's key are the same names")
            self.assertEqual(data["policy_exclusion_disclosure"], payload["policy_exclusion_disclosure"])
            self.assertNotIn("excused_instruments", data)
            #: This fixture's first candidate row carries only the run, the
            #: digest, the path and the version; the door repeats what the row
            #: carries and invents nothing (the full identity is the next subtest).
            self.assertEqual(data["version"], "9.9.9")
            self.assertNotIn("release_activation_uid", data)
            self.assertEqual(data["frozen_by_step"], door.FREEZE_STEP)
            self.assertIn("NOT APPLICABLE", data["note"])
            self.assertIn("NOT APPLICABLE (2)", stderr)
            self.assertIn("did not run", stderr)
            self.assertNotIn("[EXCUSED]", stderr)

        with self.subTest("the retry pass reads its own act and passes"):
            payload, refusal = door.decide(studio.run_dir, studio.candidate)
            self.assertIsNone(refusal, refusal)
            self.assertEqual(payload["frozen_event_uid"], "existing")
            code, emitted, stderr = self.emit(door, studio)
            self.assertEqual(code, door.EXIT_FROZEN)
            self.assertEqual(len(self.frozen_rows(studio)), 1, "no second freeze on retry")

        with self.subTest("a candidate built through the shared builder freezes with its whole identity"):
            #: `rebuild_candidate` writes the candidate row the BUILD writes
            #: (`candidate_built_payload(identity, ...)`): five identity keys and
            #: `fan_in_digest`. The door repeats every one of them, through the
            #: one builder, so a reader of the freeze alone knows which
            #: activation, run, root, plan and fan-in it binds.
            rebuilt = self.chain("[patch]")
            #: Argus's C5: identity comes from the ACTIVE candidate, "not first-seen
            #: unrelated rows". The first candidate — about to be retired by the
            #: rebuild — is given an identity of its own (an older fan-in, another
            #: root), so a door that read the first row carrying each key would
            #: freeze the new bytes under the old candidate's identity.
            rows = rebuilt.rows()
            for row in rows:
                if rp.event_type(row) == rp.CANDIDATE_BUILT_EVENT:
                    row["data"].update({"release_activation_uid": ACTIVATION_UID,
                                        "release_pipeline_run_uid": RUN_UID,
                                        "activation_root_uid": "0ld0r00t",
                                        "release_plan_uid": s4.PLAN_UID,
                                        "fan_in_digest": "0" * 64})
            self.rewrite_rows(rebuilt, rows)
            rebuilt.rebuild_candidate(b"F1 S6: the candidate the build would write")
            candidate = rebuilt.root / "tropo-9.9.9-rebuilt.zip"
            for name in ("full-validator", "release-harness"):
                self.executed(rebuilt, name)
            for name in ("external-test", "cold-walk"):
                self.materialize(rebuilt, name)
            self.projection(rebuilt)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = door.main(["--run-dir", str(rebuilt.run_dir),
                                  "--candidate", str(candidate), "--emit"])
            self.assertEqual(code, door.EXIT_FROZEN, err.getvalue()[-1500:])
            data = self.frozen_rows(rebuilt)[0]["data"]
            for key, value in rebuilt.identity().binding().items():
                self.assertEqual(data.get(key), value, f"the frozen event repeats {key} from the ACTIVE candidate")
            self.assertNotEqual(data["fan_in_digest"], "0" * 64, "the retired candidate's identity is not this freeze's")
            self.assertNotEqual(data["activation_root_uid"], "0ld0r00t")
            self.assertEqual(data["package_path"], str(candidate))
            self.assertEqual(data["package_sha256"], rebuilt.sha)
            self.assertEqual(data["policy"], rv.policy_binding(self.bound_selection_of(rebuilt)))

    # -- case 19 lives in the freeze tool's own suite (a pre-F1 fixture) -----

    # -- case 20: both kinds, one grouped disclosure -------------------------

    def test_the_grouped_disclosure_carries_both_kinds_in_order(self):
        """Case 20. A [patch] run where full-validator passed, release-harness
        (SELECTED) was excused by a person through the ordered skip chain, and
        the two excluded instruments were materialized: the door passes; its
        disclosure is the policy group FIRST (NOT APPLICABLE, 2) then the
        excusal (EXCUSED, NOT VERIFIED: release-harness); `policy_excluded_
        instruments` holds the policy group alone and `excused_instruments` the
        excusal alone; the frozen event carries both lists; stderr prints both.

        Mutation: replace `disclosure_lines` with `excusal_lines` in the door —
        the policy group vanishes from payload, event and stderr.
        """
        door = _door()
        studio = self.chain("[patch]")
        self.executed(studio, "full-validator")
        self.excuse(studio, HARNESS, reason="the harness host is down tonight")
        for name in ("external-test", "cold-walk"):
            self.materialize(studio, name)
        self.projection(studio)

        payload, refusal = door.decide(studio.run_dir, studio.candidate)
        self.assertIsNone(refusal, refusal)
        disclosure = payload["disclosure"]
        policy_group = payload["policy_exclusion_disclosure"]
        excusals = payload["excused_instruments"]
        self.assertTrue(disclosure[0].startswith("— NOT APPLICABLE (2)"), disclosure)
        self.assertEqual(len(excusals), 1, excusals)
        self.assertIn("EXCUSED, NOT VERIFIED: release-harness", excusals[0])
        self.assertEqual(disclosure, policy_group + excusals,
                         "one grouped disclosure: the policy group, then the excusals")
        self.assertFalse(any("EXCUSED" in line for line in policy_group))
        #: sa.skeptic record 152 (7): the names under the one spelling, the prose under its own.
        self.assertEqual(payload["policy_excluded_instruments"], ["cold-walk", "external-test"])

        code, emitted, stderr = self.emit(door, studio)
        self.assertEqual(code, door.EXIT_FROZEN, stderr[-1500:])
        data = self.frozen_rows(studio)[0]["data"]
        self.assertEqual(data["policy_exclusion_disclosure"], policy_group)
        self.assertEqual(data["policy_excluded_instruments"], ["cold-walk", "external-test"])
        self.assertEqual(data["excused_instruments"], excusals)
        self.assertIn("NOT APPLICABLE (2)", stderr)
        self.assertIn("[EXCUSED] ", stderr)
        self.assertLess(stderr.index("NOT APPLICABLE"), stderr.index("[EXCUSED]"),
                        "the policy group prints before the excusals")

    # -- case 21: a changed policy after freeze takes the invalidation path ---

    def test_a_policy_that_moved_after_the_freeze_refuses_the_retry_and_names_the_path(self):
        """Case 21. The run frozen in case 18's shape; then, on the retry pass:
          · the frozen `policy` with `release_claims` moved to [machinery] →
            refused, naming the axis ("the declared claims moved"), the
            supersede command and "re-freeze";
          · the frozen `policy` removed → refused, naming the missing binding
            and the same path;
          · the frozen `policy_binding_sha256` rewritten → refused, naming the
            two shas;
          · the live instrument-contract map moved under the frozen one →
            refused, naming "the instrument contract versions" (§3's
            strengthening reads as a named drift at the next reader);
          · untouched → the retry still passes.

        Mutation: drop the `assert_policy_unchanged` call from the retry pass —
        the moved-claims and moved-versions legs go green.
        """
        door = _door()
        studio = self.patch_run_at_the_door()
        code, _, stderr = self.emit(door, studio)
        self.assertEqual(code, door.EXIT_FROZEN, stderr[-1500:])
        frozen_sha = self.frozen_rows(studio)[0]["data"]["package_sha256"]

        def refusal_of() -> str:
            payload, refusal = door.decide(studio.run_dir, studio.candidate)
            self.assertIsNotNone(refusal, "the retry passed on a policy that moved")
            self.assertEqual(payload["verdict"], "fail")
            return refusal

        with self.subTest("the declared claims moved under the frozen record"):
            with self.frozen_row_edited(studio, lambda d: d["policy"].__setitem__(
                    "release_claims", ["machinery"])):
                refusal = refusal_of()
            self.assertIn("the release policy changed after freeze", refusal)
            self.assertIn("release_claims differ", refusal)
            self.assertIn(SUPERSEDE_TOOL, refusal)
            self.assertIn("--old-sha " + frozen_sha, refusal)
            self.assertIn("re-freeze", refusal)

        with self.subTest("the frozen record carries no policy at all"):
            with self.frozen_row_edited(studio, lambda d: d.pop("policy")):
                refusal = refusal_of()
            self.assertIn("records no bound claim policy", refusal)
            self.assertIn(SUPERSEDE_TOOL, refusal)

        with self.subTest("the frozen record names another binding"):
            with self.frozen_row_edited(studio, lambda d: d.__setitem__(
                    "policy_binding_sha256", "deadbeef" * 8)):
                refusal = refusal_of()
            self.assertIn("bound under claim-policy binding deadbeefdead", refusal)
            self.assertIn(self.binding_sha_of(studio)[:12], refusal)
            self.assertIn(SUPERSEDE_TOOL, refusal)

        with self.subTest("the live contract map moved under the frozen one"):
            #: Argus's C1: the lock's mapping is the basis of every exclusion; a
            #: strengthening read at the door refuses BEFORE criterion 4, on the
            #: retry as on the first freeze, and names the path back through the
            #: lock rather than a re-freeze that would relabel old evidence.
            saved = dict(rv.INSTRUMENT_CONTRACT_VERSIONS)
            try:
                rv.INSTRUMENT_CONTRACT_VERSIONS["release-harness"] = saved["release-harness"] + ".stronger"
                refusal = refusal_of()
            finally:
                rv.INSTRUMENT_CONTRACT_VERSIONS.clear()
                rv.INSTRUMENT_CONTRACT_VERSIONS.update(saved)
            self.assertIn("the instrument contract versions", refusal)
            self.assertIn("cannot acquire a newer contract version", refusal)
            self.assertIn("Recovery:", refusal)
            self.assertNotIn(SUPERSEDE_TOOL, refusal, "not a supersession: the path is back through the lock")

        with self.subTest("control: untouched, the retry passes"):
            payload, refusal = door.decide(studio.run_dir, studio.candidate)
            self.assertIsNone(refusal, refusal)
            self.assertEqual(payload["frozen_event_uid"], "existing")

    # -- case 22: DRIFTED at the door names the recovery ---------------------

    def test_a_drifted_binding_at_the_door_names_the_recovery(self):
        """Case 22. The binding row's payload edited after bootstrap (its
        `required_legs`, case 16's move): the door refuses as DRIFTED and the
        refusal carries the ONE recovery sentence the engine prints — the
        abandon-and-re-lock command, with this run's plan uid — not the
        generic "cannot authorize progress" alone.

        Mutation: drop `recovery=` from the door's `bound_selection` call.
        """
        door = _door()
        studio = self.patch_run_at_the_door()
        rows = studio.rows()
        edited = [json.loads(json.dumps(r)) for r in rows]
        for r in edited:
            if r.get("event") == ra.POLICY_CONTEXT_BOUND_EVENT:
                r["data"]["required_legs"] = ["doc"]
        self.rewrite_rows(studio, edited)
        try:
            payload, refusal = door.decide(studio.run_dir, studio.candidate)
        finally:
            self.rewrite_rows(studio, rows)
        self.assertIsNotNone(refusal, "the door froze a drifted binding")
        self.assertIn("has drifted", refusal)
        self.assertIn("Recovery:", refusal)
        self.assertIn("--abandon", refusal)
        self.assertIn(f"--release-plan-uid {s4.PLAN_UID}", refusal)
        fm = studio.engine.read_vault_entry(RUN_UID)["frontmatter"]
        self.assertIn(ra.drift_recovery(fm), refusal,
                      "the door prints the same sentence the library owns")

    # -- case 23: an exclusion nobody recorded names its writer --------------

    def test_an_undisclosed_exclusion_names_the_command_that_records_it(self):
        """Case 23. Both selected instruments passed, NEITHER exclusion
        materialized: the gate refuses (§2's sentence) and the door appends the
        exact engine command for each missing row, with this run's activation.
        With one of the two recorded, only the other is named.

        Mutation: drop the appended `Next:` — the refusal names the missing
        rows but no command.
        """
        door = _door()
        studio = self.patch_run_at_the_door(materialized=())
        payload, refusal = door.decide(studio.run_dir, studio.candidate)
        self.assertIsNotNone(refusal, "the door froze with two exclusions unrecorded")
        self.assertIn("has no receipt at all", refusal)
        self.assertIn("Next:", refusal)
        for name in ("external-test", "cold-walk"):
            self.assertIn(f"--activation-uid {ACTIVATION_UID} --actor <who records this exclusion> "
                          f"apply-policy-skip {name}", refusal)

        self.materialize(studio, "external-test")
        payload, refusal = door.decide(studio.run_dir, studio.candidate)
        self.assertIsNotNone(refusal)
        self.assertIn("apply-policy-skip cold-walk", refusal)
        self.assertNotIn("apply-policy-skip external-test", refusal)


    # -- case 25: the historical path keeps its retry rule (Argus's C2) ------

    #: The composed helpers, borrowed from 5b (the profile with the freeze in it).
    verify_profile_with_freeze = s5b.LegsAndProduceKeyCases.verify_profile_with_freeze

    def scratch_tools(self, studio: s7.ComposedStudio) -> Path:
        """The scratch studio's own tools directory, with the two tools a walk to
        the freeze needs beside the engine the TempStudio already copied."""
        tools = studio.root / "vault" / "tools"
        for name in ("tropo-release-run.py", "tropo-freeze-release-candidate.py"):
            if not (tools / name).is_file():
                shutil.copy2(TOOLS / name, tools / name)
        return tools

    def scratch_door(self, studio: s7.ComposedStudio):
        path = self.scratch_tools(studio) / "tropo-freeze-release-candidate.py"
        spec = importlib.util.spec_from_file_location(f"f1_s6_freeze_{id(studio):x}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def scratch_runner(self, studio: s7.ComposedStudio):
        """The real walker, loaded FROM THE SCRATCH STUDIO, so its runtime driver
        reaches the scratch engine and nothing here can touch production."""
        path = self.scratch_tools(studio) / "tropo-release-run.py"
        spec = importlib.util.spec_from_file_location(f"f1_s6_runner_{id(studio):x}", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    def studio_driver(self, studio: s7.ComposedStudio):
        """The walk's runtime driver, routed through the composed studio's own
        driver script: the same engine `main()` under the same arguments
        (`--activation-uid`, `--actor`, the verb, the argument), in-process, with
        the fixture's ONE substitution — the qualification ledger — in place. The
        production driver (`_drive_runtime`) runs the engine as a subprocess,
        where that substitution cannot reach; its own contract (the actor
        forwarded, the refusal surfaced) is pinned by the runner's suite."""
        def drive(ctx, subcommand, argument, extra=None):
            result = studio.run("cli", subcommand, argument, *(extra or ()), expect=None)
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip().splitlines()
                return "%s %s refused: %s" % (subcommand, argument, detail[-1] if detail else "no detail")
            return None
        return drive

    def composed_run(self, *, claims: bool = True, executed=("full-validator", "release-harness")):
        studio = s7.ComposedStudio(self, claims=claims)
        studio.lock()
        studio.bootstrap()
        sha = studio.run("candidate").stdout.strip().splitlines()[-1]
        candidate = studio.root / "tropo-9.9.9.zip"
        self.assertEqual(hashlib.sha256(candidate.read_bytes()).hexdigest(), sha)
        for name in executed:
            studio.run("executed", name)
        #: The driver's `executed` phase appends events and projects nothing; the
        #: walker reads the projection, so project once, as the engine would
        #: have after its own last action.
        studio.run("project")
        return studio, candidate, sha

    def composed_frozen_rows(self, studio: s7.ComposedStudio) -> list:
        return [r for r in studio.rows() if rp.event_type(r) == rp.PACKAGE_FROZEN_EVENT]

    def composed_policy_rows(self, studio: s7.ComposedStudio, instrument: str) -> list:
        return [r for r in studio.rows()
                if r.get("event") == rv.RECEIPT_KIND
                and (r.get("data") or {}).get("instrument") == instrument
                and (r.get("data") or {}).get("skip_basis") == rv.SKIP_BASIS_CLAIM_POLICY]

    def test_a_historical_run_keeps_the_pre_f1_retry_rule(self):
        """Case 25 (Argus's C2). On the ACTUAL historical lock path (a plan
        declaring no claims: `historical_fixed_set: true`, the fixed four
        selected, nothing excluded), with all four instruments executed:
          · the shipped door passes and its `--emit` records the bound policy
            block truthfully (historical_fixed_set true, nothing excluded);
          · with that block stripped from the frozen row — the shape of every
            historical freeze written before step 6 — the retry STILL passes:
            an old historical freeze does not become invalid because this
            reader now knows bindings;
          · the new block authorizes nothing: no NOT APPLICABLE group, no
            policy_excluded_instruments on the event.

        Mutation: drop `and not selection.historical` from the retry pass — the
        stripped-block retry refuses.
        """
        studio, candidate, sha = self.composed_run(
            claims=False, executed=("full-validator", "release-harness", "external-test", "cold-walk"))
        door = self.scratch_door(studio)
        payload, refusal = door.decide(studio.run_dir, candidate)
        self.assertIsNone(refusal, refusal)
        self.assertTrue(payload["policy"]["historical_fixed_set"])
        self.assertEqual(payload["policy"]["policy_excluded_instruments"], [])
        self.assertEqual(payload["policy_excluded_instruments"], [])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = door.main(["--run-dir", str(studio.run_dir), "--candidate", str(candidate), "--emit"])
        self.assertEqual(code, door.EXIT_FROZEN, err.getvalue()[-1500:])
        frozen = self.composed_frozen_rows(studio)
        self.assertEqual(len(frozen), 1)
        self.assertTrue(frozen[0]["data"]["policy"]["historical_fixed_set"])
        self.assertNotIn("policy_excluded_instruments", frozen[0]["data"])

        rows = studio.rows()
        stripped = [json.loads(json.dumps(r)) for r in rows]
        for r in stripped:
            if rp.event_type(r) == rp.PACKAGE_FROZEN_EVENT:
                r["data"].pop("policy")
                r["data"].pop("policy_binding_sha256")
        (studio.run_dir / "run.jsonl").write_text(
            "\n".join(json.dumps(r) for r in stripped) + "\n", encoding="utf-8")
        try:
            payload, refusal = door.decide(studio.run_dir, candidate)
        finally:
            (studio.run_dir / "run.jsonl").write_text(
                "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        self.assertIsNone(refusal, f"a historical freeze without a block was refused on retry: {refusal}")
        self.assertEqual(payload["frozen_event_uid"], "existing")
        studio.assert_production_untouched()

    # -- case 26: automatic freeze preparation (Argus's C3) -------------------

    def test_the_executing_walk_materializes_the_exclusions_through_the_writer_and_freezes_once(self):
        """Case 26 (Argus's C3). The ACTUAL normal freeze gesture: the real
        walker under --execute, with its REAL runtime driver, over the run the
        real lock and bootstrap produced, with the two selected instruments
        passed and NEITHER exclusion recorded. The walk materializes each
        missing exclusion through the engine's own writer (`apply-policy-skip`,
        under the walk's actor), reaches the door, freezes once with the policy
        bound; a second executing walk writes no second row and no second
        freeze. Then two refusals that must survive: an unresolved FAIL on an
        excluded instrument makes the writer refuse and the walk halt naming
        it, with no row and no freeze; a SELECTED instrument left unexecuted is
        never materialized (it is not POLICY_PENDING), and nothing freezes.
        A dry walk (no --execute) still halts with the command and writes nothing.

        Mutation: drop the `execute and _pending_policy_exclusion(...)` branch
        from the walk — the executing walk halts at external-test as before.
        """
        studio, candidate, sha = self.composed_run()
        self.assertEqual(studio.state()["policy_nodes"][s5b.EXTERNAL]["state"], rv.NODE_POLICY_PENDING)
        walker = self.scratch_runner(studio)
        tools = self.scratch_tools(studio)
        profile = self.verify_profile_with_freeze()

        def walk(execute: bool):
            context = walker.RunContext(
                vault_root=studio.root, release_plan_uid=s7.PLAN_UID,
                run_dir=studio.run_dir, activation_uid=studio.activation_uid,
                candidate=candidate, actor=s7.ACTOR)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                outcome = walker.walk(profile, base_dir=tools, execute=execute,
                                      context=context, drive=self.studio_driver(studio))
            return outcome, err.getvalue()

        with self.subTest("a dry walk halts with the command and writes nothing"):
            before = (studio.run_dir / "run.jsonl").read_bytes()
            outcome, stderr = walk(execute=False)
            self.assertEqual(outcome.status, "halted", stderr[-1500:])
            self.assertEqual(outcome.halted_at.step_uid, s5b.EXTERNAL)
            self.assertIn("apply-policy-skip external-test", outcome.halted_at.command)
            self.assertEqual((studio.run_dir / "run.jsonl").read_bytes(), before)

        with self.subTest("the executing walk prepares through the writer and freezes once"):
            outcome, stderr = walk(execute=True)
            self.assertIsNone(outcome.failed_at, f"failed at {getattr(outcome.failed_at, 'step_uid', None)}: "
                                                 f"{getattr(outcome.failed_at, 'error', None)}\n{stderr[-2000:]}")
            prepared = [a for a in outcome.actions if a.command.startswith("apply-policy-skip ")]
            self.assertEqual([a.command for a in prepared],
                             ["apply-policy-skip external-test", "apply-policy-skip cold-walk"])
            self.assertTrue(all(a.invoked and a.error is None for a in prepared), [a.error for a in prepared])
            for name in ("external-test", "cold-walk"):
                rows = self.composed_policy_rows(studio, name)
                self.assertEqual(len(rows), 1, f"exactly one {name} exclusion row")
                self.assertEqual(rows[0]["data"]["executor_or_attester"], s7.ACTOR,
                                 "the walk's actor is the recording actor, not the engine's default")
                self.assertEqual(rows[0]["data"]["skip_basis"], rv.SKIP_BASIS_CLAIM_POLICY)
            frozen = self.composed_frozen_rows(studio)
            self.assertEqual(len(frozen), 1, f"exactly one freeze; outcome {outcome.status}: {stderr[-1500:]}")
            self.assertEqual(frozen[0]["data"]["package_sha256"], sha)
            self.assertIn("policy", frozen[0]["data"])
            #: sa.skeptic record 152 (7): the prose group (header + one line per
            #: exclusion) under its own key; the NAMES under the one spelling the
            #: bound policy block also uses, and the two lists agree.
            self.assertEqual(len(frozen[0]["data"]["policy_exclusion_disclosure"]), 3)
            self.assertEqual(sorted(frozen[0]["data"]["policy_excluded_instruments"]),
                             sorted(frozen[0]["data"]["policy"]["policy_excluded_instruments"]))
            self.assertEqual(len(frozen[0]["data"]["policy_excluded_instruments"]), 2)

        with self.subTest("a second executing walk writes nothing twice"):
            outcome, stderr = walk(execute=True)
            self.assertIsNone(outcome.failed_at, stderr[-1500:])
            self.assertEqual(len(self.composed_frozen_rows(studio)), 1)
            for name in ("external-test", "cold-walk"):
                self.assertEqual(len(self.composed_policy_rows(studio, name)), 1)
        studio.assert_production_untouched()

        with self.subTest("an unresolved FAIL on an excluded instrument refuses the preparation"):
            failed, candidate2, sha2 = self.composed_run()
            fail_row = {
                "event": rv.RECEIPT_KIND, "ts": "2026-09-13T00:00:00Z", "actor": s7.ACTOR,
                "step": s5b.EXTERNAL, "schema_version": 2, "trace_id": failed.activation_uid,
                "data": {"receipt_kind": rv.RECEIPT_KIND, "instrument": "external-test",
                         "release_run_uid": failed.run_uid, "candidate_sha256": sha2,
                         "verdict": "fail", "executor_or_attester": "mike-maziarz",
                         "execution_mode": "human", "evidence_ref": "external-test#failed",
                         "started_at": "2026-09-13T00:00:00Z", "completed_at": "2026-09-13T00:00:00Z"}}
            with (failed.run_dir / "run.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(fail_row) + "\n")
            failed.run("project")
            walker2 = self.scratch_runner(failed)
            context = walker2.RunContext(
                vault_root=failed.root, release_plan_uid=s7.PLAN_UID,
                run_dir=failed.run_dir, activation_uid=failed.activation_uid,
                candidate=candidate2, actor=s7.ACTOR)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                outcome = walker2.walk(profile, base_dir=self.scratch_tools(failed), execute=True,
                                       context=context, drive=self.studio_driver(failed))
            self.assertEqual(outcome.status, "halted", err.getvalue()[-1500:])
            self.assertEqual(outcome.halted_at.step_uid, s5b.EXTERNAL)
            self.assertEqual(self.composed_policy_rows(failed, "external-test"), [])
            self.assertEqual(self.composed_frozen_rows(failed), [])
            failed.assert_production_untouched()

        with self.subTest("a SELECTED instrument left unexecuted is never materialized and nothing freezes"):
            selected, candidate3, sha3 = self.composed_run(executed=("full-validator",))
            walker3 = self.scratch_runner(selected)
            context = walker3.RunContext(
                vault_root=selected.root, release_plan_uid=s7.PLAN_UID,
                run_dir=selected.run_dir, activation_uid=selected.activation_uid,
                candidate=candidate3, actor=s7.ACTOR)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                outcome = walker3.walk(profile, base_dir=self.scratch_tools(selected), execute=True,
                                       context=context, drive=self.studio_driver(selected))
            self.assertNotEqual(outcome.status, "complete", err.getvalue()[-1500:])
            self.assertEqual(self.composed_policy_rows(selected, "release-harness"), [])
            self.assertEqual(self.composed_frozen_rows(selected), [])
            selected.assert_production_untouched()

    # -- case 27: the producer-to-freeze sequence (Argus's C4) ---------------

    def assemble_profile_after_fan_in(self) -> "s5b.ReleaseProfile":
        """Real assemble declarations after fan-in, including candidate production."""
        fm = s7._frontmatter(s5b.VAULT_FILES / f"{s7.PROFILE_UID}.md")
        slot = next(s for s in fm["slots"] if s.get("slot") == "build-the-artifact")
        rows = [row for row in slot["steps"] if str(row.get("step_uid")) != s5b.FAN_IN]
        return s5b.ReleaseProfile(
            uid=str(fm["uid"]), product=str(fm["product"]),
            pipeline_uid=str(fm["pipeline_uid"]),
            slots=(s5b.SlotSpec(slot="build-the-artifact", gate_contract=slot["gate_contract"],
                                steps=tuple(s5b.binding_from_declaration(r) for r in rows)),))

    def test_the_selected_run_reaches_the_history_writer_before_the_freeze_with_no_leg_wait(self):
        """Case 27: actual CLI history -> candidate -> automatic preparation -> freeze.

        Real lock/bootstrap, engine, bare-command writer invocation, policy writer,
        projection, walker and freeze. The existing fixture's qualification ledger,
        candidate builder and selected-instrument receipts stand in for historical
        qualification and expensive build/provider work. The candidate is now a ZIP
        containing the writer's persisted outputs, so omission/reordering of history
        cannot pass. Neither the history writer nor preparation/freeze is substituted.
        A writer retry and an executing walk retry preserve history and one freeze.
        """
        import shlex
        import zipfile
        from unittest import mock
        import test_release_history_writer_non_overwrite as history

        studio = s7.ComposedStudio(self)
        plan_path = studio.files / f"{s7.PLAN_UID}.md"
        summary = "This locked plan records the composed history before the candidate is built."
        plan_path.write_text(plan_path.read_text().replace("test hub summary", summary))
        capability = studio.files / "cap00001.md"
        capability.write_text("---\nuid: cap00001\nsubsystem_hub: [8dd772a0]\n---\n")
        studio.lock()
        studio.bootstrap()
        release_entry_uid = str(studio.frontmatter(s7.PLAN_UID)["release_entry_uid"])
        hub = studio.files / f"{history.HUB_UID}.md"
        old_hub = history.hub_text(history.OLD_ROW, lrr="1.95.0  # preserve this note",
                                  tail=f"- release_uid: {release_entry_uid} was proposed\n")
        hub.write_text(old_hub)
        registry = studio.root / ".tropo-studio/registries/subsystem-registry.jsonl"
        registry.parent.mkdir(parents=True, exist_ok=True)
        old_registry = json.dumps(history.registry_row(history.OLD_RELEASE, history.HUB_UID,
                                                       uid="1111aaaa")) + "\n[1, 2]\n"
        registry.write_text(old_registry)
        writer = studio.root / ".tropo/scripts/dev-pipeline/update-subsystem-canonical-docs.py"
        writer.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(history.WRITER, writer)
        candidate = studio.root / "tropo-9.9.9.zip"
        self.assertFalse(candidate.exists(), "no candidate before history")
        self.assertFalse(any(rp.event_type(r) == rp.CANDIDATE_BUILT_EVENT for r in studio.rows()))

        # Existing baseline boundary: no expensive source validation in this studio.
        studio.run("cli", "step-start", s5b.FAN_IN)
        with (studio.run_dir / "run.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "event": "verification_receipt", "ts": "2026-09-13T00:00:00Z", "actor": s7.ACTOR,
                "step": s5b.FAN_IN, "schema_version": 2, "trace_id": studio.activation_uid,
                "data": {"verdict": "pass"}}) + "\n")
        studio.run("project")
        walker = self.scratch_runner(studio)
        assembled = self.assemble_profile_after_fan_in()
        verified = self.verify_profile_with_freeze()
        profile = s5b.ReleaseProfile(uid=assembled.uid, product=assembled.product,
                                    pipeline_uid=assembled.pipeline_uid,
                                    slots=assembled.slots + verified.slots)
        paths = [str(p.relative_to(studio.root)) for p in
                 (hub, registry, studio.files / f"{release_entry_uid}.md")]
        commands = []
        real_run = walker.subprocess.run

        def observing_run(command, *args, **kwargs):
            if isinstance(command, str) and "update-subsystem-canonical-docs.py" in command:
                commands.append((command, kwargs.get("cwd")))
            return real_run(command, *args, **kwargs)

        def produce():
            # Snapshot what the actual writer left, not expected fixture strings.
            studio.run("candidate", *paths)
            # Existing composed fixture boundary: real candidate-bound receipts
            # stand in for the expensive selected instruments.
            for name in ("full-validator", "release-harness"):
                studio.run("executed", name)
            studio.run("project")
            return 0

        fixture_callables = {
            "tropo-build-release.py:main": produce,
        }
        real_resolve = walker._resolve_callable

        def resolve(entry, base_dir):
            return fixture_callables[entry] if entry in fixture_callables else real_resolve(entry, base_dir)

        # Only build/selected instruments use the existing composed fixture boundary.
        adapters = {s5b.PRODUCE: lambda fn, ctx: fn()}

        def walk():
            context = walker.RunContext(
                vault_root=studio.root, release_plan_uid=s7.PLAN_UID,
                run_dir=studio.run_dir, activation_uid=studio.activation_uid,
                candidate=candidate, actor=s7.ACTOR, release_entry_uid=release_entry_uid,
                version="9.9.9")
            err = io.StringIO()
            with mock.patch.object(walker.subprocess, "run", observing_run), \
                 mock.patch.object(walker, "_resolve_callable", resolve), \
                 mock.patch.dict(walker.ADAPTERS, adapters), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                outcome = walker.walk(profile, base_dir=self.scratch_tools(studio), execute=True,
                                      context=context, drive=self.studio_driver(studio))
            self.assertIsNone(outcome.failed_at,
                              f"{getattr(outcome.failed_at, 'error', None)}\n{err.getvalue()[-2000:]}")
            self.assertIsNone(outcome.halted_at, str(outcome.halted_at))
            return outcome

        outcome = walk()
        by_step = {a.step_uid: a for a in outcome.actions}
        for node in (s5b.DOC, s5b.TEST, s5b.NOTIFY):
            self.assertTrue(by_step[node].not_applicable, f"{node} was waited on or opened")
        self.assertTrue(by_step[s5b.WAIT].invoked)
        self.assertTrue(by_step[s5b.PRODUCE].invoked)
        self.assertEqual(len(commands), 1)
        command, cwd = commands[0]
        argv = shlex.split(command)
        for flag, value in (("--release-entry-uid", release_entry_uid),
                            ("--release-plan-uid", s7.PLAN_UID),
                            ("--registry-path", str(registry)), ("--executor-agent", s7.ACTOR)):
            self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertEqual(Path(cwd), studio.root)
        prepared = [a.command for a in outcome.actions if a.command.startswith("apply-policy-skip ")]
        self.assertEqual(prepared, ["apply-policy-skip external-test", "apply-policy-skip cold-walk"])

        new_hub = studio.frontmatter(history.HUB_UID)
        history_rows = new_hub["release_history"]
        self.assertEqual([row["release_uid"] for row in history_rows],
                         [release_entry_uid, history.OLD_RELEASE])
        self.assertEqual(history_rows[0]["summary"], summary)
        self.assertEqual(history_rows[0]["release_version"], "9.9.9")
        self.assertEqual(new_hub["last_release_reflected"], "9.9.9")
        self.assertIn(history.OLD_ROW, hub.read_text())
        self.assertIn('last_release_reflected: "9.9.9"  # preserve this note', hub.read_text())
        self.assertTrue(registry.read_text().startswith(old_registry))
        appended = json.loads(registry.read_text().splitlines()[-1])
        self.assertEqual(appended["release_uid"], release_entry_uid)
        self.assertEqual(appended["subsystem_uid"], history.HUB_UID)
        self.assertEqual(appended["uid"], history_rows[0]["registry_uid"])
        self.assertEqual(appended["summary"], summary)
        self.assertEqual(appended["created_by"], s7.ACTOR)
        self.assertEqual(studio.frontmatter(release_entry_uid)["subsystems_touched"], [history.HUB_UID])
        with zipfile.ZipFile(candidate) as archive:
            for relative in paths:
                self.assertEqual(archive.read(relative), (studio.root / relative).read_bytes(),
                                 "candidate must contain the actual history outputs")
        rows = studio.rows()
        history_done = next(i for i, r in enumerate(rows)
                            if r.get("event") == "step_completed" and r.get("step") == s5b.WAIT)
        built = next(i for i, r in enumerate(rows) if rp.event_type(r) == rp.CANDIDATE_BUILT_EVENT)
        frozen = self.composed_frozen_rows(studio)
        self.assertEqual(len(frozen), 1)
        self.assertLess(history_done, built)
        self.assertLess(built, rows.index(frozen[0]))
        sha = hashlib.sha256(candidate.read_bytes()).hexdigest()
        self.assertEqual(frozen[0]["data"]["package_sha256"], sha)
        for name in ("external-test", "cold-walk"):
            policy_rows = self.composed_policy_rows(studio, name)
            self.assertEqual(len(policy_rows), 1)
            self.assertLess(built, rows.index(policy_rows[0]))
            self.assertLess(rows.index(policy_rows[0]), rows.index(frozen[0]))
            self.assertEqual(policy_rows[0]["data"]["candidate_sha256"], sha)

        # Retry the actual CLI too: the walker normally skips a completed join.
        before = {relative: (studio.root / relative).read_bytes() for relative in paths[:2]}
        release_before = studio.frontmatter(release_entry_uid)
        retry = real_run(command, shell=True, cwd=cwd, capture_output=True, text=True)
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertIn("non-object registry line preserved", retry.stderr)
        retry_manifest = json.loads(retry.stdout)
        self.assertEqual(retry_manifest["outputs"]["hubs_skipped_idempotent"], [history.HUB_UID])
        self.assertEqual(retry_manifest["outputs"]["registry_rows_appended"], [])
        self.assertEqual(walk().status, "complete")
        self.assertEqual(len(commands), 1, "completed history is not re-invoked by retry walk")
        self.assertEqual(self.composed_frozen_rows(studio), frozen)
        self.assertEqual(hashlib.sha256(candidate.read_bytes()).hexdigest(), sha)
        for name in ("external-test", "cold-walk"):
            self.assertEqual(len(self.composed_policy_rows(studio, name)), 1)
        self.assertEqual({relative: (studio.root / relative).read_bytes() for relative in paths[:2]}, before)
        self.assertEqual(studio.frontmatter(release_entry_uid), release_before)
        studio.assert_production_untouched()


class FrozenPolicy(FrozenPolicyCases, unittest.TestCase):
    """Runs the step 6 cases alone; AC7's command runs them through ReleaseComposition."""


if __name__ == "__main__":
    unittest.main()
