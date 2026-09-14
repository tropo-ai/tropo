#!/usr/bin/env python3
"""F1 build-plan step 5a — AC7's composed case: lock, bootstrap, writer, projection, walker.

Argus A179's r4.1 review, correction 3 (agents/argus/.tropo-capsule/workspace/
a179/coordination/step5-r41-review.md): "Include one composed lock → actual
bootstrap → policy writer → projection/walker case with the real relevant
readers." Design: agents/talos/.tropo-capsule/workspace/t72/f1/step5-design.md
r4.1: §1 (the binding), §6 (the walker and the projection), §8 cases 10, 10b
and 17, and the §13 amendments.

WHY A SECOND FIXTURE. Every case in f1_s5_cases drives the engine over a
journal the TEST wrote: `PolicySkipStudio` builds the binding row with
bootstrap's own constructor and puts it where bootstrap would. That proves the
readers. It cannot prove that bootstrap actually emits the row, in that place,
from the snapshot a real lock wrote, which is what correction 3 asks for. These
cases fire the real lock and the real bootstrap and read what they left on disk.

THE WORLD is test_release_plan_lock_end_to_end's own template,
`test_release_stage_boundaries_are_runtime_dependencies`: that class's
throwaway studio (genesis, two done members with canonical close receipts, one
release plan), a TempStudio copy of the tools, the real release graph node files
(RELEASE_GRAPH_UIDS), and a generated script run in a subprocess, so every tool
resolves VAULT_ROOT to the scratch studio. One change: the plan declares
`release_claims: [patch]` at capsule 1.10. A plan with no claims is the
historical fixed set, which the lock binds but which excludes nothing, so a
composed case on it would prove nothing.

THE ONE SUBSTITUTION, NAMED: the qualification ledger. A scratch studio has no
release history, so the real ledger qualifies nothing and patch would select all
four instruments. The live studio qualifies exactly external-test and cold-walk
(f1_s3_cases, on copies of the real journals), so patch selects full-validator
and release-harness and excludes the other two. Both seams get that one answer:
the lock's `_current_qualification(files_dir)` and the engine's
`_current_qualification(vault_root)` (f1_s4_cases names the engine side). They
have to agree, or the writer's live re-evaluation reads the run as a moved
policy. Nothing else is stubbed. The candidate comes from release_package's
resolver and payload builder, the passes from the engine's own receipt writer,
the exclusions from `apply-policy-skip` through `main()`, the projection from
the engine's state writer, and the walk from tropo-release-run's `walk()` over
the real profile's bindings, with a driver that records instead of acting.

Each case names, in its docstring, the mutation that must turn it red. The step
5a receipt records which of them were proven by applying the mutation.

A MIXIN, NOT A TestCase: `test_release_claims_f1.py`'s `ReleaseComposition`
mixes it in, so AC7's locked command runs it. Running this file directly runs it
alone.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
VAULT_FILES = TOOLS.parent / "files"
for _path in (str(TOOLS), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import temp_studio  # noqa: E402
from lib import fast_yaml  # noqa: E402
from lib import release_applicability as ra  # noqa: E402
from lib import release_capsule_contract as rcc  # noqa: E402
from lib import release_verify as rv  # noqa: E402
from lib.release_bindings import binding_from_declaration  # noqa: E402
from lib.release_profile import ReleaseProfile, SlotSpec  # noqa: E402

NODE = dict(rv.INSTRUMENT_NODES)
FULL, HARNESS, EXTERNAL, COLD = (NODE[name] for name in rv.INSTRUMENTS)
FREEZE = "7de2c49f"
RELEASE_ROOT = "634913c2"

#: The template this world is borrowed from, and the plan and authority it locks.
TEMPLATE_TEST = "test_release_stage_boundaries_are_runtime_dependencies"
PLAN_UID = "b1a00001"
ACTOR = "talos-isolated"

#: The live studio's ledger answer (see the module docstring), handed to both seams.
LEDGER = frozenset({"external-test", "cold-walk"})

#: The claim declaration, inserted under this exact line of the template's plan.
CLAIMS_ANCHOR = "release_version: 9.9.9\n"
CLAIMS_LINES = "capsule_version: '1.10'\nrelease_claims:\n  - patch\n"

#: The real release profile, and the slot whose bindings the walk uses.
PROFILE_UID = "6bf18510"
VERIFY_SLOT = "verify-the-artifact"

#: One phase per subprocess, against the TempStudio's own copy of the tools.
DRIVER = r'''
import hashlib, importlib.util, json, sys
from pathlib import Path

STUDIO = Path(__file__).resolve().parent
TOOLS = STUDIO / "vault" / "tools"
sys.path.insert(0, str(TOOLS))
FILES = STUDIO / "vault" / "files"
RUNS = STUDIO / "vault" / "pipeline-runs"
PLAN_UID = "__PLAN__"
ACTOR = "__ACTOR__"
#: The one substitution (f1_s7_cases' docstring): both seams, one answer.
LEDGER = frozenset(json.loads('__LEDGER__'))


def load(alias, filename):
    spec = importlib.util.spec_from_file_location(alias, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def engine():
    runtime = load("runtime", "9e7003b1.py")
    runtime._current_qualification = lambda vault_root: (LEDGER, {})
    return runtime


def resolved(runtime):
    plan = runtime.read_vault_entry(PLAN_UID)["frontmatter"]
    activation = str(plan["release_activation_uid"])
    run = runtime.find_pipeline_run_for(activation)
    return activation, run, runtime.run_folder_for(run["frontmatter"])


phase, args = sys.argv[1], sys.argv[2:]
if phase == "lock":
    lock = load("release_lock", "tropo-lock-release-plan.py")
    lock._current_qualification = lambda files_dir: (LEDGER, {})
    code, message = lock.lock_release_plan(PLAN_UID, ACTOR, FILES, RUNS)
    print(message)
    sys.exit(code)
elif phase == "bootstrap":
    runtime = engine()
    plan = runtime.read_vault_entry(PLAN_UID)["frontmatter"]
    contract = STUDIO / "contract-input.json"
    contract.write_text(json.dumps({
        "skips_authorized_upfront": [], "additional_steps_added": [],
        "trust_overrides": {}, "human_instructions": ""}))
    runtime.action_bootstrap(str(plan["release_activation_uid"]), str(contract), False)
    activation, run, folder = resolved(runtime)
    print(json.dumps({"activation_uid": activation,
                      "run_uid": str(run["frontmatter"]["uid"]),
                      "run_dir": str(folder)}))
elif phase == "candidate":
    runtime = engine()
    from lib import release_package as rp
    activation, run, folder = resolved(runtime)
    identity = rp.resolve_release_run(activation, FILES, RUNS)
    package = STUDIO / "tropo-9.9.9.zip"
    if args:
        # Case 27 packages the actual history outputs. The expensive release
        # build remains this fixture boundary; identity and journal are real.
        import zipfile
        with zipfile.ZipFile(package, "w") as archive:
            for relative in args:
                archive.write(STUDIO / relative, relative)
    else:
        package.write_bytes(b"F1 step 5a composed-path candidate bytes")
    sha = hashlib.sha256(package.read_bytes()).hexdigest()
    runtime.append_event(folder, runtime.make_event(
        rp.CANDIDATE_BUILT_EVENT, ACTOR, trace_id=activation,
        data=rp.candidate_built_payload(identity, package, sha, "9.9.9")))
    print(sha)
elif phase == "rebuild":
    #: §1's SUPPORTED response to changed source: invalidate, then rebuild.
    #: Both rows come from release_package's own payload builders, so the
    #: journal is the one `active_candidate` reads in production.
    runtime = engine()
    from lib import release_package as rp
    activation, run, folder = resolved(runtime)
    identity = rp.resolve_release_run(activation, FILES, RUNS)
    old = str((rp.active_candidate(runtime.read_events(folder),
                                  str(run["frontmatter"]["uid"])) or {})
              .get("candidate_sha256") or "")
    if not old:
        sys.exit("no active candidate to invalidate")
    runtime.append_event(folder, runtime.make_event(
        rp.CANDIDATE_INVALIDATED_EVENT, ACTOR, trace_id=activation,
        data=rp.candidate_invalidated_payload(
            str(run["frontmatter"]["uid"]), old, "source changed")))
    package = STUDIO / "tropo-9.9.9-rebuilt.zip"
    package.write_bytes(b"F1 step 5a composed-path REBUILT candidate bytes")
    sha = hashlib.sha256(package.read_bytes()).hexdigest()
    runtime.append_event(folder, runtime.make_event(
        rp.CANDIDATE_BUILT_EVENT, ACTOR, trace_id=activation,
        data=rp.candidate_built_payload(identity, package, sha, "9.9.9")))
    print(sha)
elif phase == "project-absent":
    #: The same projection with the policy view forced ABSENT — today's
    #: pre-F1 engine — printed, never left on disk. The historical case
    #: compares the real projection against it.
    runtime = engine()
    from lib import release_applicability as ra_absent
    activation, run, folder = resolved(runtime)
    path = folder / "run.state.json"
    before = path.read_bytes() if path.is_file() else None
    real_view = runtime._policy_view
    runtime._policy_view = lambda fm, events, raw, act: runtime.PolicyView(
        ra_absent.PolicyContext(ra_absent.CONTEXT_ABSENT), raw_step_status=raw)
    try:
        runtime.write_run_state_json(
            folder, run["frontmatter"],
            runtime.derive_state(runtime.read_events(folder)), activation)
        print(path.read_text(encoding="utf-8"))
    finally:
        runtime._policy_view = real_view
        if before is None:
            path.unlink()
        else:
            path.write_bytes(before)
elif phase == "executed":
    runtime = engine()
    from lib import release_verify as rv
    activation, run, folder = resolved(runtime)
    node = rv.INSTRUMENT_NODES[args[0]]
    runtime.append_event(folder, runtime.make_event(
        "verification_receipt", ACTOR, step=node, trace_id=activation,
        data={"verdict": "pass"}))
    #: In the instrument's LEGAL execution mode (§1): the freeze door now reads
    #: the bound selection (step 5b), which enforces the per-instrument mode
    #: rule, and a release-harness pass written as `machine` is refused there —
    #: measured the first time this run reached the door. Case B never reached
    #: it, which is how an illegal mode sat in this driver unnoticed.
    if not runtime.emit_release_verification_receipt(
            folder, run, node, ACTOR, "pass",
            execution_mode=rv.REQUIRED_EXECUTION_MODES[args[0]][0],
            evidence_ref="f1-s7-composed-" + args[0]):
        sys.exit("the receipt writer wrote no pass for " + args[0])
elif phase == "cli":
    runtime = engine()
    activation, run, folder = resolved(runtime)
    sys.argv = ["9e7003b1.py", "--activation-uid", activation, "--actor", ACTOR] + args
    sys.exit(runtime.main())
elif phase == "command":
    #: An operator command exactly as the engine printed it, run through the
    #: main() it names, under the one substitution.
    if len(args) < 2 or args[0] != "python3":
        sys.exit("not a python3 command: %r" % (args,))
    tool = (STUDIO / args[1]).resolve()
    if tool != (TOOLS / "9e7003b1.py").resolve():
        sys.exit("the command names %s, not this studio's engine" % (tool,))
    runtime = engine()
    sys.argv = [str(tool)] + args[2:]
    sys.exit(runtime.main())
elif phase == "project":
    runtime = engine()
    activation, run, folder = resolved(runtime)
    runtime.write_run_state_json(
        folder, run["frontmatter"],
        runtime.derive_state(runtime.read_events(folder)), activation)
else:
    sys.exit("unknown phase " + phase)
'''


def _frontmatter(path: Path) -> dict:
    text = Path(path).read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.index("\n---", 3)
    return fast_yaml.safe_load(text[4:end]) or {}


_RUNNER = []


def runner():
    """The real walker, tropo-release-run.py, loaded once under its own alias."""
    if not _RUNNER:
        alias = "f1_s7_release_run"
        spec = importlib.util.spec_from_file_location(
            alias, TOOLS / "tropo-release-run.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[alias] = module
        spec.loader.exec_module(module)
        _RUNNER.append(module)
    return _RUNNER[0]


def instrument_profile() -> ReleaseProfile:
    """The real profile's four instrument bindings, in its own order.

    Built from 6bf18510's own step declarations through the loader's own
    `binding_from_declaration`, so each node walks as the kind the profile
    declares: two tools, then two playbooks. The freeze is left out: this walk
    is about the instrument chain, and the freeze's composed halt is 5b's (case
    17).
    """
    fm = _frontmatter(VAULT_FILES / f"{PROFILE_UID}.md")
    slot = next(s for s in fm["slots"] if s.get("slot") == VERIFY_SLOT)
    rows = [row for row in slot["steps"]
            if str(row.get("step_uid")) in (FULL, HARNESS, EXTERNAL, COLD)]
    return ReleaseProfile(
        uid=str(fm["uid"]), product=str(fm["product"]),
        pipeline_uid=str(fm["pipeline_uid"]),
        slots=(SlotSpec(slot=VERIFY_SLOT, gate_contract=slot["gate_contract"],
                        steps=tuple(binding_from_declaration(r) for r in rows)),))


class ComposedStudio:
    """The template's studio, its plan declaring [patch], and a phase driver.

    `claims=False` leaves the template's plan exactly as it is, declaring NO
    `release_claims`. That is the ACTUAL supported historical lock path (Argus
    A179's "Historical bindings", and correction 4's "not merely a fake ABSENT
    context"): the real lock binds `historical_fixed_set: true` with the fixed
    four selected and nothing excluded, so the run reads VERIFIED with no
    per-node answer at all. A claimless PolicySkipStudio would render no F1
    frontmatter fields and read ABSENT, which proves something else entirely.
    """

    def __init__(self, testcase: unittest.TestCase, *, claims: bool = True):
        import test_release_plan_lock_end_to_end as lock_e2e  # noqa: PLC0415

        self.testcase = testcase
        self.claims = claims
        self.production_before = temp_studio.production_fingerprint()
        template = lock_e2e.ReleaseLockEndToEnd(TEMPLATE_TEST)
        template.setUp()
        testcase.addCleanup(template.tearDown)
        studio = temp_studio.TempStudio(template.tmp).build()
        studio.load("tropo-mint-id.py", f"f1_s7_genesis_{id(studio):x}").mint_studio_identity(
            root=studio.root, minted_by="fixture-genesis")
        for uid in lock_e2e.RELEASE_GRAPH_UIDS:
            shutil.copy2(VAULT_FILES / f"{uid}.md", studio.files / f"{uid}.md")
        plan = studio.files / f"{PLAN_UID}.md"
        text = plan.read_text(encoding="utf-8")
        testcase.assertEqual(text.count(CLAIMS_ANCHOR), 1,
                             "the template's plan moved; re-anchor the claim declaration")
        if claims:
            plan.write_text(text.replace(CLAIMS_ANCHOR, CLAIMS_ANCHOR + CLAIMS_LINES),
                            encoding="utf-8")
        else:
            testcase.assertNotIn(
                "release_claims", text,
                "the template's plan now declares claims; the historical path needs none")
        self.root = studio.root
        self.files = studio.files
        self.driver = self.root / "f1_s7_driver.py"
        self.driver.write_text(
            DRIVER.replace("__PLAN__", PLAN_UID).replace("__ACTOR__", ACTOR)
            .replace("__LEDGER__", json.dumps(sorted(LEDGER))), encoding="utf-8")
        self.activation_uid = self.run_uid = self.run_dir = None

    # -- driving the tools ---------------------------------------------------
    def run(self, *argv, expect: "int | None" = 0) -> subprocess.CompletedProcess:
        result = subprocess.run(
            [sys.executable, "-B", str(self.driver), *argv],
            capture_output=True, text=True, timeout=300, cwd=str(self.root))
        if expect is not None:
            self.testcase.assertEqual(
                result.returncode, expect,
                f"{argv}: stdout={result.stdout[-2000:]}\nstderr={result.stderr[-2500:]}")
        return result

    def lock(self) -> str:
        return self.run("lock").stdout

    def bootstrap(self) -> None:
        ids = json.loads(self.run("bootstrap").stdout.strip().splitlines()[-1])
        self.activation_uid = ids["activation_uid"]
        self.run_uid = ids["run_uid"]
        self.run_dir = Path(ids["run_dir"])

    # -- reading the world back from disk -----------------------------------
    def frontmatter(self, uid: str) -> dict:
        return _frontmatter(self.files / f"{uid}.md")

    def rows(self) -> list:
        text = (self.run_dir / "run.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def state(self) -> dict:
        return json.loads((self.run_dir / "run.state.json").read_text(encoding="utf-8"))

    def absent_state(self) -> dict:
        """The projection this run would get with the policy view forced ABSENT.

        Written by the same `write_run_state_json`, in the same process, over
        the same journal, and restored byte-for-byte afterwards: the only
        difference from `state()` is the policy view itself.
        """
        return json.loads(self.run("project-absent").stdout)

    def drop_policy_row(self, instrument: str) -> None:
        """Remove one instrument's claim-policy row from the journal (the control)."""
        rows = self.rows()
        kept = [row for row in rows if not (
            row.get("event") == rv.RECEIPT_KIND
            and (row.get("data") or {}).get("instrument") == instrument
            and (row.get("data") or {}).get("skip_basis") == rv.SKIP_BASIS_CLAIM_POLICY)]
        self.testcase.assertEqual(len(rows) - len(kept), 1,
                                  f"exactly one {instrument} policy row to remove")
        (self.run_dir / "run.jsonl").write_text(
            "\n".join(json.dumps(row) for row in kept) + "\n", encoding="utf-8")

    def assert_production_untouched(self) -> None:
        self.testcase.assertEqual(
            temp_studio.diff_fingerprints(self.production_before,
                                          temp_studio.production_fingerprint()),
            {}, "the composed path touched production")


class ReleaseCompositionCases:
    """AC7's composed half: one lock's answer, bound once, read by every reader.

    Mixed into `ReleaseComposition`. Not a TestCase subclass, for the reason
    `ReceiptParityWriterCases` gives: a mixin that carried the base class would
    run twice under AC7's command.
    """

    def composed(self, **kw) -> ComposedStudio:
        return ComposedStudio(self, **kw)

    def walk(self, studio: ComposedStudio):
        """One --execute walk of the instrument chain; the driver only records."""
        walker = runner()
        calls = []

        def drive(ctx, sub, uid, extra=None):
            calls.append((sub, uid))
            return None

        context = walker.RunContext(
            vault_root=studio.root, release_plan_uid=PLAN_UID,
            run_dir=studio.run_dir, activation_uid=studio.activation_uid)
        outcome = walker.walk(instrument_profile(), base_dir=studio.root / "vault" / "tools",
                              execute=True, context=context, drive=drive)
        return outcome, calls

    def printed(self, outcome) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            runner()._print_outcome(outcome)
        return buf.getvalue()

    # -- Case A: the real bootstrap binds the real lock's answer -------------

    def test_the_real_bootstrap_binds_the_real_locks_answer_before_any_step(self):
        """Case A. The real lock fires on a [patch] plan, then the real
        bootstrap adopts its run. The journal holds exactly one
        policy_context_bound row, immediately after activation_contract_locked
        and before the first step_declared (design r4.1 §1). bound_policy over
        that journal and the run frontmatter reads VERIFIED, and what it bound
        is the lock's answer as the lock wrote it before bootstrap ran:
        full-validator and release-harness selected, external-test and
        cold-walk excluded, under the lock's own authority and digest.

        Mutation that must turn it red: move bootstrap's binding append
        (`append_event(run_folder_abs, _bind_event)` in 9e7003b1.py's
        action_bootstrap) to after the step_declared loop.
        """
        studio = self.composed()
        message = studio.lock()
        self.assertIn("claims=patch", message)
        self.assertIn("checks=full-validator,release-harness", message)
        run_uid = str(studio.frontmatter(PLAN_UID)["release_pipeline_run_uid"])
        as_locked = studio.frontmatter(run_uid)
        self.assertEqual(as_locked[rv.RUN_SELECTED_INSTRUMENTS_KEY],
                         ["full-validator", "release-harness"],
                         "precondition: the lock evaluated patch in the live ledger's shape")

        studio.bootstrap()
        self.assertEqual(studio.run_uid, run_uid, "bootstrap adopted another run")
        rows = studio.rows()
        events = [row.get("event") for row in rows]
        bound = [i for i, event in enumerate(events)
                 if event == ra.POLICY_CONTEXT_BOUND_EVENT]
        self.assertEqual(len(bound), 1, f"one binding, written once: {events}")
        self.assertNotIn(ra.POLICY_CONTEXT_UNBOUND_EVENT, events)
        contract = events.index("activation_contract_locked")
        self.assertEqual(bound[0], contract + 1,
                         f"the binding is not the row after the contract: {events[:6]}")
        self.assertLess(bound[0], events.index("step_declared"),
                        "a step was declared before the run bound its policy")
        self.assertEqual(rows[bound[0]].get("trace_id"), studio.activation_uid)

        context = ra.bound_policy(
            rows, studio.frontmatter(run_uid), activation_uid=studio.activation_uid,
            run_uid=run_uid, release_root_uid=RELEASE_ROOT)
        self.assertEqual(context.status, ra.CONTEXT_VERIFIED, context.reason)
        binding = context.binding
        locked_policy = as_locked[rcc.RUN_POLICY_BINDING_KEY]
        self.assertEqual(binding["selected"], list(as_locked[rv.RUN_SELECTED_INSTRUMENTS_KEY]))
        self.assertEqual(binding["excluded"],
                         list(locked_policy["policy_excluded_instruments"]))
        self.assertEqual(binding["excluded"], ["external-test", "cold-walk"])
        self.assertEqual(binding["claims"], ["patch"])
        self.assertEqual(binding["policy_binding_digest"],
                         as_locked[rcc.RUN_POLICY_BINDING_DIGEST_KEY])
        self.assertEqual(binding["lock_record"]["locked_by"], ACTOR)
        self.assertEqual(binding["release_plan_uid"], PLAN_UID)
        self.assertEqual(studio.state()["policy_context"]["status"], ra.CONTEXT_VERIFIED,
                         "bootstrap's own projection reads the binding it just wrote")
        studio.assert_production_untouched()

    # -- Case B: writer, projection and walker over that binding -------------

    def test_the_real_writer_projection_and_walker_compose_over_the_real_binding(self):
        """Case B. On the run the real lock and bootstrap produced:
        full-validator and release-harness pass on the active candidate
        through the engine's own receipt writer; external-test is materialized
        through the real `apply-policy-skip` main(); cold-walk is not. The
        projection the writer leaves reads bc6b17ec not_applicable and
        c6b61fb9 POLICY_PENDING with its apply-policy-skip command. The real
        walker, driven with --execute and a recording driver, walks past
        bc6b17ec as NOT APPLICABLE (claim policy) and halts at c6b61fb9
        before any step-start, naming that command. Run exactly as named,
        the command materializes cold-walk; the next walk passes both and the
        freeze becomes eligible. Control: with the external-test row removed
        from the journal and the projection rewritten by the engine, the halt
        moves earlier, to bc6b17ec.

        Mutation that must turn it red: make the walker treat not_applicable
        as not terminal (drop NOT_APPLICABLE from tropo-release-run.py's
        TERMINAL_STEP_STATES).
        """
        studio = self.composed()
        studio.lock()
        studio.bootstrap()
        studio.run("candidate")
        for name in ("full-validator", "release-harness"):
            studio.run("executed", name)
        out = studio.run("cli", "apply-policy-skip", "external-test").stdout
        self.assertIn("policy_skipped:external-test@", out)

        state = studio.state()
        self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_VERIFIED)
        self.assertEqual(state["policy_nodes"][HARNESS]["state"], rv.NODE_EXECUTED)
        self.assertEqual(state["step_status"][EXTERNAL], "not_applicable")
        self.assertEqual(state["step_status"][COLD], "declared")
        pending = state["policy_nodes"][COLD]
        self.assertEqual(pending["state"], rv.NODE_POLICY_PENDING)
        self.assertIn(f"--activation-uid {studio.activation_uid} apply-policy-skip cold-walk",
                      pending["next_action"])

        with self.subTest("walk 1: past the materialized node, halted at the pending one"):
            outcome, calls = self.walk(studio)
            #: F1 step 6 (Argus's C3): an executing walk asks the engine writer for
            #: the pending exclusion once before it halts — no step is driven,
            #: only the writer. This recorder driver writes nothing, so the
            #: projection is unchanged and the halt stands where it did.
            self.assertEqual(calls, [("apply-policy-skip", "cold-walk")],
                             "a step was driven before the policy halt")
            self.assertEqual(outcome.status, "halted")
            self.assertEqual(outcome.halted_at.step_uid, COLD)
            self.assertIn(pending["next_action"], outcome.halted_at.command)
            walked = [a for a in outcome.actions if not a.command.startswith("apply-policy-skip ")]
            self.assertEqual(
                [(a.step_uid, a.already_done, a.not_applicable) for a in walked[:-1]],
                [(FULL, True, False), (HARNESS, True, False), (EXTERNAL, True, True)])
            lines = [ln for ln in self.printed(outcome).splitlines() if EXTERNAL in ln]
            self.assertEqual(len(lines), 1, lines)
            self.assertIn("[NOT APPLICABLE (claim policy)]", lines[0])
            self.assertNotIn("already done", lines[0])

        with self.subTest("the named command materializes cold-walk; walk 2 passes both"):
            studio.run("command", *shlex.split(pending["next_action"]))
            state = studio.state()
            self.assertEqual(state["step_status"][COLD], "not_applicable")
            self.assertIn(FREEZE, state["eligible_steps"])
            outcome, calls = self.walk(studio)
            self.assertEqual(calls, [])
            self.assertEqual(outcome.status, "complete")
            self.assertEqual(
                [(a.step_uid, a.already_done, a.not_applicable) for a in outcome.actions],
                [(FULL, True, False), (HARNESS, True, False),
                 (EXTERNAL, True, True), (COLD, True, True)])

        with self.subTest("control: without the external-test row the halt moves earlier"):
            studio.drop_policy_row("external-test")
            studio.run("project")
            state = studio.state()
            self.assertEqual(state["policy_nodes"][EXTERNAL]["state"], rv.NODE_POLICY_PENDING)
            self.assertEqual(state["step_status"][EXTERNAL], "declared")
            outcome, calls = self.walk(studio)
            self.assertEqual(calls, [("apply-policy-skip", "external-test")])
            self.assertEqual(outcome.status, "halted")
            self.assertEqual(outcome.halted_at.step_uid, EXTERNAL)
            self.assertIn("apply-policy-skip external-test", outcome.halted_at.command)

        studio.assert_production_untouched()

    # -- Case C: the historical lock path imposes nothing new ---------------

    def test_a_historically_locked_run_carries_no_new_policy_obligations(self):
        """Case 13's lock half (Argus A179 correction 4 and his "Historical
        bindings" ruling: "retain historical/no-claims behavior. Do not silently
        impose new STALE obligations on those runs").

        THE REAL LOCK PATH, not a forced-ABSENT context: the template's plan is
        left declaring no `release_claims`, so `tropo-lock-release-plan.py`
        reports `claims=historical`, selects the fixed four and excludes none,
        and writes `historical_fixed_set: true` into the run's policy binding.
        The real bootstrap binds it, and `bound_policy` reads VERIFIED — this is
        a bound run, not an unbound one.

        What that binding may cost the run is nothing. Through a full
        four-instrument validation AND the supported rebuild that retires every
        one of those passes, the projection carries `policy_context` and NO
        `policy_nodes` key at all: no STALE, no POLICY_PENDING, no next action.
        Every other key — `step_status`, `eligible_steps`, `skip_authorizations`,
        `current_step` — is identical to the same projection with the policy
        view forced ABSENT, so eligibility IS the inline rule. The freeze stays
        eligible after the rebuild, which is exactly what a claimed run must NOT
        do (case 2c: there the retired pass reads STALE and the freeze is
        refused). And `complete-workflow` refuses in its ordinary pre-F1 shape,
        `assert_all_steps_verified` naming the un-run steps, never a policy
        refusal.

        Mutation that must turn it red: delete the `if selection.historical:`
        early return in 9e7003b1.py's `_policy_view` (the one that withholds the
        per-node answer), so a historical run gets `node_applicability` like any
        other — and its whole verified validation reads STALE after the rebuild.
        """
        studio = self.composed(claims=False)

        message = studio.lock()
        self.assertIn("claims=historical", message)
        self.assertIn("checks=full-validator,release-harness,external-test,cold-walk",
                      message)
        run_uid = str(studio.frontmatter(PLAN_UID)["release_pipeline_run_uid"])
        as_locked = studio.frontmatter(run_uid)
        self.assertIsNone(as_locked.get("release_claims"),
                          "precondition: the historical path declares no claims")
        locked_policy = as_locked[rcc.RUN_POLICY_BINDING_KEY]
        self.assertTrue(locked_policy["historical_fixed_set"],
                        "the lock did not bind the historical fixed set")
        self.assertEqual(locked_policy["policy_excluded_instruments"], [])
        self.assertEqual(list(as_locked[rv.RUN_SELECTED_INSTRUMENTS_KEY]),
                         ["full-validator", "release-harness", "external-test", "cold-walk"])

        studio.bootstrap()
        rows = studio.rows()
        events = [row.get("event") for row in rows]
        bound = [i for i, event in enumerate(events)
                 if event == ra.POLICY_CONTEXT_BOUND_EVENT]
        self.assertEqual(len(bound), 1, f"one binding, written once: {events[:6]}")
        self.assertNotIn(ra.POLICY_CONTEXT_UNBOUND_EVENT, events)
        context = ra.bound_policy(
            rows, studio.frontmatter(run_uid), activation_uid=studio.activation_uid,
            run_uid=run_uid, release_root_uid=RELEASE_ROOT)
        self.assertEqual(context.status, ra.CONTEXT_VERIFIED, context.reason)
        self.assertTrue(context.binding["historical"])
        self.assertEqual(context.binding["excluded"], [])

        def assert_costs_nothing(label):
            state = studio.state()
            self.assertEqual(state["policy_context"]["status"], ra.CONTEXT_VERIFIED, label)
            self.assertNotIn("policy_nodes", state,
                             f"{label}: a historical run was handed per-node obligations")
            absent = studio.absent_state()
            self.assertNotIn("policy_context", absent, "the baseline is not ABSENT")
            self.assertEqual({k: v for k, v in state.items() if k != "policy_context"},
                             absent,
                             f"{label}: the historical binding moved the projection")
            return state

        assert_costs_nothing("at bootstrap")

        studio.run("candidate")
        for name in rv.INSTRUMENTS:
            studio.run("executed", name)
        studio.run("project")
        state = assert_costs_nothing("after a full four-instrument validation")
        for name in rv.INSTRUMENTS:
            self.assertEqual(state["step_status"][NODE[name]], "verified", name)
        self.assertIn(FREEZE, state["eligible_steps"],
                      "precondition: the freeze is eligible on the validated candidate")

        with self.subTest("the supported rebuild retires every pass and still costs nothing"):
            studio.run("rebuild")
            studio.run("project")
            state = assert_costs_nothing("after the rebuild")
            self.assertIn(FREEZE, state["eligible_steps"],
                          "a historical run's eligibility moved on a rebuild")

        with self.subTest("complete-workflow refuses in its ordinary pre-F1 shape"):
            result = studio.run("cli", "complete-workflow", expect=5)
            printed = result.stdout + result.stderr
            self.assertIn("assert_all_steps_verified", printed)
            self.assertNotIn("claim policy", printed,
                             "a historical run was refused by the policy path")

        studio.assert_production_untouched()


class ReleaseCompositionAlone(ReleaseCompositionCases, unittest.TestCase):
    """Runs these cases alone: python3 -B vault/tools/tests/f1_s7_cases.py"""


if __name__ == "__main__":
    unittest.main()
