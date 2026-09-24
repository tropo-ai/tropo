#!/usr/bin/env python3
"""F1 S4 — AC2 cases for the runtime writer's two kinds of skip.

Dev-spec f01534a55e2b §2, the sentences these cases hold the runtime to:

  · "The runtime writer in 9e7003b1.py must accept and validate the optional
    policy fields and check for a matching prior row before append; callers
    never hand-append substitutes."
  · "Materialize these rows once through the existing receipt writer when
    preparing freeze; retries reuse matching rows."
  · "Receipt-history precedence is explicit: preserve any valid existing PASS
    for an optional instrument and write no policy-skip after it. An unresolved
    FAIL blocks automatic policy exclusion; only a verified cure or the existing
    explicit human disposition can resolve it. A prior explicit skip remains
    explicitly excused unless superseded by real passing execution."
  · "`authorized_by` names the actual authority recorded by the plan's lock; it
    is never invented from a default string."
  · "The producer verifies that the exclusion is derived from the locked claims
    and has earned first-run qualification."
  · "`started_at == completed_at` is the disclosure timestamp, explicitly not an
    execution interval." / "`execution_mode: machine` describes the policy
    evaluation, `executor_or_attester` is the actual evaluator ... and the
    message states no instrument ran."
  · "Preview/status paths calculate without writing."
  · "All consumers share this distinction: runtime receipt writer, freeze,
    publisher/promote, shadow ship, harness checker, progress/status and
    reporting."

Argus's rulings f015f679b22e item 1 ("The disposition must share the writer's
history precedence"; "Do not generalize policy exclusions to dev runs in this
cut") and item 3 (the governed pipeline-run frontmatter IS the runtime policy
snapshot) are the interpretation these follow.

THIS FILE DEFINES A MIXIN, NOT A TestCase. `ReceiptParityWriterCases` carries no
unittest base class on purpose: Talos wires it into
`test_release_claims_f1.py`'s `ReceiptParity` bases so AC2's own locked command
(`python3 -B vault/tools/tests/test_release_claims_f1.py ReceiptParity -v`) runs
it. Everything it needs is defined here, so it is importable from anywhere and
carries no dependency on the file it is mixed into. Running THIS file directly
mixes it into a local TestCase at the bottom, so it is also runnable alone.

EVERY CASE DRIVES THE REAL PRODUCTION ENTRY POINT AND READS THE WORLD BACK FROM
DISK. The subcommand cases go through `main()` with the real argv the operator
types, so `build_parser`'s subparser and `main`'s dispatch branch are under test
and not merely the action function; the journal is then re-read from run.jsonl
rather than from a return value. The reason is
test_single_receipt_shape_v191.py's, verbatim: "the freeze gate's own tests
always passed because they fed it exactly the shape it expected, never the shape
the real writer actually produces."

THE ONE SUBSTITUTION, NAMED, AND WHAT IT IS NOT. `_current_qualification` is
the engine's seam onto S3's
`lib/release_qualification.current_qualification(vault_root)`. Every case here
runs in a THROWAWAY studio, which by construction has no release history that
could qualify anything, so the success cases hand that seam the ledger answer
their scenario describes rather than mining one out of a fixture. What is NOT
substituted is the seam itself: `test_release_harness_cannot_be_policy_excluded_today`
leaves the production function in place and lets it answer for real over the
scratch studio, so a seam that raised, returned the wrong shape, or stopped
importing surfaces here rather than at a release.

The substituted argument is §2's own trust boundary, not a hole this suite
opens — release_verify's `policy_skip_row` docstring: "this module cannot
compute it (no I/O), so a caller that invents the argument is the trust
boundary, and it is now visible in the signature". Whether the ledger's answer
is TRUE is S3's to prove; what this step owes is that the answer is passed
through honestly and that an unqualified contract cannot be excluded.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[3]
TESTS_DIR = Path(__file__).resolve().parent
TOOLS = STUDIO_ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import release_verify as rv  # noqa: E402
from lib import release_capsule_contract as rcc  # noqa: E402
from lib import release_package as rp  # noqa: E402
from lib import release_applicability as ra  # noqa: E402


def _sibling(module_name: str, filename: str):
    spec = importlib.util.spec_from_file_location(module_name, TESTS_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


#: The scratch-engine loader this suite reuses rather than re-writes
#: (test_derive_state_receipt_parity.py:169): it copies vault/tools and
#: .tropo/scripts into a throwaway root and imports 9e7003b1.py from there, so
#: VAULT_ROOT is the scratch studio and nothing here can reach the real vault.
_PARITY = _sibling("f1_s4_parity_scaffold", "test_derive_state_receipt_parity.py")
_load_isolated_engine = _PARITY._load_isolated_engine

RUN_UID = "f15a4001"
ACTIVATION_UID = "f15a4002"
PLAN_UID = "f15a4003"
RUN_FOLDER_NAME = "release-pipeline-f15a4001-2026-09-12"
ACTOR = "talos-t69"
LOCKED_BY = "mike-maziarz"

#: The ledger answer the throwaway studio's own history cannot produce. The real
#: studio qualifies exactly these two today (external-test.1 and cold-walk.1
#: earned it on the v1.95/v1.96 runs); release-harness's F1 three-agent contract
#: is unqualified by design (§3), which is why it is absent here too.
LEDGER = frozenset({"external-test", "cold-walk"})

#: A non-release pipeline root for the dev-run guard. Deliberately NOT
#: cd1fcd25: that root has its own v1 migration freeze, which refuses a
#: scratch run before the guard under test is ever reached, so the case
#: would have passed for the wrong reason. This is the doc-pipeline root.
DEV_PIPELINE_UID = "5a4337ff"

NODE = dict(rv.INSTRUMENT_NODES)

def _claim_snapshot(claims, return_mode, ledger, plan_uid: str = PLAN_UID) -> str:
    """The claim block AS THE LOCK WOULD HAVE WRITTEN IT.

    This fixture used to carry release_claims, the return mode and the policy
    version and nothing else — a shape `tropo-lock-release-plan.py` cannot
    emit, because the lock always writes the evaluated selection, the
    policy_binding, its digest and the declaration_digest alongside them.
    `check_run_policy_binding` says so plainly about the old shape: "records
    claim-policy fields but no policy_binding mapping". Every case here then
    proved the writer's behaviour against a snapshot no lock wrote, which is
    what let the missing authenticity check (S4-1) sit here unnoticed: a
    fixture only the test can produce cannot demonstrate anything about
    production.

    Derived through the canonical readers — `select_instruments`,
    `policy_binding`, `policy_binding_digest` — never hand-written, so the
    fixture moves with the policy instead of drifting from it.

    Takes the ledger explicitly because the snapshot is what the lock evaluated
    UNDER THE LEDGER OF ITS TIME. A scenario that hands the engine a different
    ledger re-renders the run, exactly as a different lock would have written
    it; baking one ledger in at construction made the stored selection disagree
    with the live evaluation and the runtime correctly refused it.

    `plan_uid` is taken for the same reason. `policy_binding_digest` binds the
    evaluated policy to the PLAN UID that produced it, so a run whose
    `release_plan_uid` was repointed by hand fails `check_run_policy_binding`
    and refuses as a tampered snapshot. A run genuinely re-locked under a second
    plan is a different thing — a second lock wrote the whole snapshot, digest
    included — and only this parameter can render it.
    """
    if claims is None:
        return ""
    #: Callers pass a YAML flow sequence ("[patch]", "[first-minute, machinery]"),
    #: not JSON, so the scalars are unquoted.
    declared = [item.strip().strip("'\"")
                for item in str(claims).strip().strip("[]").split(",")
                if item.strip()]
    selection = rv.select_instruments(
        declared, qualified=ledger, return_mode=return_mode)
    binding = rv.policy_binding(selection)
    declaration_digest = hashlib.sha256(
        f"f1-s4-declaration:{RUN_UID}".encode("utf-8")).hexdigest()
    binding_digest = rcc.policy_binding_digest(
        declaration_digest, binding, plan_uid)
    return (
        f"release_claims: {json.dumps(list(selection.claims))}\n"
        f"rehearsal_return_mode: {return_mode}\n"
        f"effective_return_mode: '{selection.effective_return_mode}'\n"
        f"claim_policy_version: '{rv.CLAIM_POLICY_VERSION}'\n"
        f"selected_instruments: {json.dumps(list(selection.selected))}\n"
        f"declaration_digest: '{declaration_digest}'\n"
        f"policy_binding: {json.dumps(binding, sort_keys=True)}\n"
        f"policy_binding_digest: '{binding_digest}'\n")


ACTIVATION_ENTRY = """---
uid: "%(activation)s"
type: activation
title: "Activation — F1 S4 scratch release run"
status: active
state: active
owner: mike
agent_class: pipeline
activation_class: pipeline
agent_root: "%(pipeline)s"
pipeline: "%(pipeline)s"
pipeline_uid: "%(pipeline)s"
pipeline_run_uid: '%(run)s'
release_plan_uid: '%(plan)s'
activated_by: mike
created: '2026-09-12'
modified: '2026-09-12'
created_by: mike
schema_version: 2
governed_by: 8dd772a0
---

# Activation — F1 S4 scratch release run

A throwaway activation. Nothing here is governed substrate.
"""

RUN_ENTRY = """---
uid: %(run)s
type: pipeline-run
title: Release run %(folder)s
pipeline: %(pipeline)s
pipeline_version: 1.0.1
substrate_authored_by: %(activation)s
status: active
state: active
current_step: null
owner: mike
principal: mike
authorized_by: mike
started_at: '2026-09-12T00:00:00Z'
run_folder: vault/pipeline-runs/%(folder)s
schema_version: 2
created: '2026-09-12'
created_by: mike
modified: '2026-09-12'
modified_by: pipeline-runtime.py
activation: %(activation)s
release_plan_uid: %(plan)s
governed_by: 8dd772a0
%(claims)s---

# Release run %(folder)s

A throwaway run. Its frontmatter is the runtime policy snapshot (ruling item 3).
"""

PLAN_ENTRY = """---
uid: %(plan)s
type: release-plan
title: "F1 S4 scratch release plan"
status: locked
state: active
owner: mike
release_version: "9.9.9"
locked_by: %(locked_by)s
locked_at: '2026-09-12'
release_pipeline_run_uid: %(run)s
created: '2026-09-12'
created_by: mike
modified: '2026-09-12'
modified_by: mike
schema_version: 2
governed_by: 8dd772a0
---

# F1 S4 scratch release plan

The lock's recorded authority is `locked_by`, and §2 says that is the only place
a claim-policy exclusion's `authorized_by` may come from.
"""


def _decl(step_uid: str, *, vc: bool = True, command: str | None = "/usr/bin/true") -> dict:
    data = {"step_id": step_uid, "step_owner_role": "vela",
            "verification_class": vc, "depends_on_steps": [],
            "exit_criteria": ["the toy check passes"],
            "trust_level": "auto",
            "retry_policy": {"max_retries": 0, "backoff": "linear"},
            "timeout_hours": 1, "compensation_step_id": None,
            "instructions_ref": None}
    if command is not None:
        data["verification_command"] = command
    return data


class PolicySkipStudio:
    """A throwaway studio holding one release run whose claims are declarable.

    Real files on disk in a real run folder: `load_run` resolves the activation,
    reverse-looks-up the pipeline-run entry, reads the journal and derives state
    exactly as it does in production. Nothing is stubbed but the qualification
    ledger, and that substitution is named in this module's docstring.
    """

    def __init__(self, claims="[patch]", *, pipeline: str = "634913c2",
                 return_mode: str = "fresh-context", with_candidate: bool = True,
                 plan_edits: "dict | None" = None,
                 declarations: "dict | None" = None):
        self.root = Path(tempfile.mkdtemp(prefix="f1-s4-")).resolve()
        self.engine = _load_isolated_engine(self.root)
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True, exist_ok=True)

        self._claims = claims
        self._return_mode = return_mode
        self._pipeline = pipeline
        claim_block = _claim_snapshot(claims, return_mode, LEDGER)
        subs = {"activation": ACTIVATION_UID, "run": RUN_UID, "plan": PLAN_UID,
                "folder": RUN_FOLDER_NAME, "pipeline": pipeline,
                "claims": claim_block, "locked_by": LOCKED_BY}
        (self.files / f"{ACTIVATION_UID}.md").write_text(
            ACTIVATION_ENTRY % subs, encoding="utf-8")
        (self.files / f"{RUN_UID}.md").write_text(RUN_ENTRY % subs, encoding="utf-8")
        #: F1 step 5 (design r4.1 §13.1): the lock's authority is validated once,
        #: when bootstrap binds it, so a plan edit that is meant to matter has to
        #: land BEFORE the binding row is written. Each edit must match.
        plan_text = PLAN_ENTRY % subs
        for old, new in (plan_edits or {}).items():
            if old not in plan_text:
                raise AssertionError(f"plan edit does not match the plan: {old!r}")
            plan_text = plan_text.replace(old, new, 1)
        (self.files / f"{PLAN_UID}.md").write_text(plan_text, encoding="utf-8")

        self.run_dir = self.root / "vault" / "pipeline-runs" / RUN_FOLDER_NAME
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.candidate = self.root / "tropo-9.9.9.zip"
        self.candidate.write_bytes(b"F1 S4 policy-skip proof bytes")
        self.sha = hashlib.sha256(self.candidate.read_bytes()).hexdigest()

        #: F1 step 5 (design r4.1 §8): the policy binding row, built by the SAME
        #: constructor bootstrap uses and placed where bootstrap places it, ahead
        #: of every declared step. Without it a run carrying F1 fields reads
        #: UNVERIFIABLE and every writer case here would refuse.
        #: `declarations` lets a case declare the release chain's real graph
        #: (f1_s5_cases); by default every instrument node stands alone, as
        #: every AC2 writer case here was written against.
        declared = declarations if declarations is not None else {
            uid: _decl(uid) for uid in sorted(NODE.values())}
        binding = self._binding_event()
        rows = ([binding] if binding is not None else []) + [
            {"event": "step_declared", "ts": "2026-09-12T00:00:00Z",
             "actor": ACTOR, "step": uid, "schema_version": 2,
             "trace_id": ACTIVATION_UID, "data": data}
            for uid, data in declared.items()]
        if with_candidate:
            rows.append({"event": "tropo.release.candidate_built",
                         "ts": "2026-09-12T00:00:01Z", "actor": ACTOR,
                         "schema_version": 2, "trace_id": ACTIVATION_UID,
                         "data": {"release_run_uid": RUN_UID,
                                  "pipeline_run_uid": RUN_UID,
                                  "candidate_sha256": self.sha,
                                  "candidate_path": str(self.candidate),
                                  "version": "9.9.9"}})
        (self.run_dir / "run.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

        self.ledger = LEDGER

    # -- the one substitution, and how to turn it off ----------------------
    def use_ledger(self, qualified) -> None:
        """Hand the engine's S3 seam the ledger answer this scenario describes.

        Re-renders the run snapshot under that same ledger. The lock evaluates
        the policy under the ledger in force when it fires, so a scenario with
        a different ledger is a run a different lock wrote — not a run whose
        stored selection disagrees with its own claims, which is a moved policy
        and which the runtime refuses on purpose.
        """
        self.ledger = frozenset(qualified)
        self.engine._current_qualification = (
            lambda vault_root, _q=self.ledger: (_q, {}))
        self._rewrite_run(self.ledger)

    def _rewrite_run(self, ledger) -> None:
        subs = {"activation": ACTIVATION_UID, "run": RUN_UID, "plan": PLAN_UID,
                "folder": RUN_FOLDER_NAME, "pipeline": self._pipeline,
                "claims": _claim_snapshot(self._claims, self._return_mode, ledger),
                "locked_by": LOCKED_BY}
        (self.files / f"{RUN_UID}.md").write_text(
            RUN_ENTRY % subs, encoding="utf-8")
        self._rebind()

    # -- the policy binding, through bootstrap's own constructor -----------
    def _binding_event(self):
        """Bootstrap's binding row for this run as it now stands on disk, or None."""
        entry = self.engine.read_vault_entry(RUN_UID)
        return self.engine._policy_binding_event(
            (entry or {}).get("frontmatter") or {}, activation_uid=ACTIVATION_UID,
            run_uid=RUN_UID, actor=ACTOR, parent_span_id=None)

    def _rebind(self) -> None:
        """Rebuild the binding row after a re-render (design r4.1 §13.2).

        A re-render is "a run a different lock wrote", so its binding comes from
        bootstrap's constructor again rather than being left describing the
        snapshot it replaced, which the runtime would correctly read as DRIFTED.
        """
        path = self.run_dir / "run.jsonl"
        rows = [json.loads(line) for line in
                path.read_text(encoding="utf-8").splitlines() if line.strip()]
        kept = [row for row in rows if row.get("event") not in (
            ra.POLICY_CONTEXT_BOUND_EVENT, ra.POLICY_CONTEXT_UNBOUND_EVENT)]
        event = self._binding_event()
        if event is not None:
            kept.insert(0, event)
        path.write_text("\n".join(json.dumps(row) for row in kept) + "\n",
                        encoding="utf-8")

    # -- the run as a LOCK would have written it, not as a hand edit ------
    # -- the candidate/freeze lifecycle, through release_package ----------
    def identity(self, plan_uid: str = PLAN_UID) -> "rp.ReleaseIdentity":
        return rp.ReleaseIdentity(
            activation_uid=ACTIVATION_UID, run_uid=RUN_UID,
            root_uid="634913c2", plan_uid=plan_uid,
            fan_in_digest=hashlib.sha256(b"f1-s4-fan-in").hexdigest())

    def rebuild_candidate(self, body: bytes, *, reason: str = "source changed") -> str:
        """§1's SUPPORTED response to changed source: invalidate, then rebuild.

        Both events come from `release_package`'s own payload builders, so the
        journal is the one `active_candidate` reads in production rather than a
        shape only this fixture can produce. Returns the new candidate digest.
        """
        self.append_raw({
            "event": rp.CANDIDATE_INVALIDATED_EVENT, "ts": "2026-09-12T03:00:00Z",
            "actor": ACTOR, "schema_version": 2, "trace_id": ACTIVATION_UID,
            "data": rp.candidate_invalidated_payload(RUN_UID, self.sha, reason)})
        rebuilt = self.root / "tropo-9.9.9-rebuilt.zip"
        rebuilt.write_bytes(body)
        new_sha = hashlib.sha256(body).hexdigest()
        self.append_raw({
            "event": rp.CANDIDATE_BUILT_EVENT, "ts": "2026-09-12T03:00:01Z",
            "actor": ACTOR, "schema_version": 2, "trace_id": ACTIVATION_UID,
            "data": rp.candidate_built_payload(
                self.identity(), rebuilt, new_sha, "9.9.9")})
        self.sha = new_sha
        return new_sha

    def freeze(self) -> str:
        """The `package_frozen` row a real freeze appends for these bytes."""
        self.append_raw({
            "event": rp.PACKAGE_FROZEN_EVENT, "ts": "2026-09-12T04:00:00Z",
            "actor": "/tools/freeze-release-candidate", "schema_version": 2,
            "trace_id": RUN_UID,
            "data": rp.package_frozen_payload(
                self.identity(), self.candidate, self.sha, "9.9.9")})
        return self.sha

    def use_real_ledger(self) -> None:
        """Leave the production `_current_qualification` in place, untouched.

        Re-renders the run under the answer that function actually gives for a
        throwaway studio — the empty set, measured: a scratch root has no
        release history, so nothing is qualified. Without this the snapshot
        still claimed the stubbed ledger's selection and the runtime refused it
        as a MOVED POLICY before ever reaching the qualification rule the case
        is about, which would have passed for the wrong reason.
        """
        self.ledger = None
        self._rewrite_run(frozenset())

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    # -- reading the world back from disk ----------------------------------
    def journal_bytes(self) -> bytes:
        return (self.run_dir / "run.jsonl").read_bytes()

    def state_bytes(self) -> bytes:
        path = self.run_dir / "run.state.json"
        return path.read_bytes() if path.is_file() else b""

    def tree_hash(self) -> dict:
        """Every file under the studio root, by sha256.

        The same contract `test_dry_run_never_writes.py`'s own
        `assert_dry_run_never_writes` holds every other mutating action to, so
        `apply-policy-skip` is judged for dry-run safety by the studio's one
        standard rather than by a narrower bespoke check. Journal-and-state
        equality cannot see a write anywhere else — a governed entry, a
        completion report, a state file in another run folder.
        """
        return {str(path.relative_to(self.root)):
                hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(self.root.rglob("*")) if path.is_file()}

    def rows(self) -> list:
        text = (self.run_dir / "run.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def receipts(self, instrument: str | None = None) -> list:
        out = [r["data"] for r in self.rows()
               if r.get("event") == rv.RECEIPT_KIND]
        if instrument is not None:
            out = [d for d in out if d.get("instrument") == instrument]
        return out

    def append_raw(self, row: dict) -> None:
        with (self.run_dir / "run.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

    def plant_receipt(self, instrument: str, verdict: str, *, ts: str,
                      authorized_by: str = "", skip_basis: str = "",
                      execution_mode: str = "") -> dict:
        """A prior row this run's history already holds.

        Built through `release_verify.validate_receipt` so the plant is a row
        the real reader accepts — a fixture the gate would refuse proves
        nothing about a gate that never sees it. `execution_mode` defaults to
        the shape every AC2 writer case was written against (machine for a
        pass, human for a skip); a case that will hand its rows to the F1
        reader (`required=` set, so §1's per-instrument mode rule is enforced)
        passes the instrument's legal mode instead (f1_s5_cases.executed).
        """
        payload = {
            "receipt_kind": rv.RECEIPT_KIND, "instrument": instrument,
            "release_run_uid": RUN_UID, "candidate_sha256": self.sha,
            "verdict": verdict, "executor_or_attester": "sa.release-test-harness",
            "execution_mode": execution_mode or ("human" if verdict == "skipped" else "machine"),
            "evidence_ref": f"planted-{instrument}-{verdict}",
            "started_at": ts, "completed_at": ts,
        }
        if authorized_by:
            payload["authorized_by"] = authorized_by
        if skip_basis:
            payload["skip_basis"] = skip_basis
        rv.validate_receipt(payload)
        self.append_raw({"event": rv.RECEIPT_KIND, "ts": ts, "actor": ACTOR,
                         "step": NODE[instrument], "schema_version": 2,
                         "trace_id": RUN_UID, "data": payload})
        return payload


class ReceiptParityWriterCases:
    """AC2, the writer half: one claim-policy row, one history scan, two kinds.

    Mixed into `test_release_claims_f1.py`'s `ReceiptParity`. Deliberately not a
    `unittest.TestCase` subclass — a mixin that already carried the base class
    would run twice under AC2's command, once per class.
    """

    # -- scaffolding -------------------------------------------------------

    def studio(self, claims="[patch]", **kw) -> PolicySkipStudio:
        studio = PolicySkipStudio(claims, **kw)
        self.addCleanup(studio.cleanup)
        studio.use_ledger(LEDGER)
        return studio

    def cli(self, studio: PolicySkipStudio, *argv) -> tuple:
        """Run the real subcommand: argv in, `main()`'s exit code out.

        Not the action function — `main()`, so `build_parser`'s subparser and
        the dispatch branch are both under test. A subcommand wired into the
        parser but not into `main` exits 3, and a test that called the action
        directly would never see it.
        """
        import contextlib
        import io
        argv_full = ["9e7003b1.py", "--activation-uid", ACTIVATION_UID,
                     "--actor", ACTOR] + list(argv)
        out, err = io.StringIO(), io.StringIO()
        saved = sys.argv
        sys.argv = argv_full
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = studio.engine.main()
                except SystemExit as exc:
                    #: argparse exits rather than returning when the subparser
                    #: rejects the arguments; that IS the CLI's answer and the
                    #: test wants to read it, not to be aborted by it.
                    code = int(exc.code or 0)
        finally:
            sys.argv = saved
        return code, out.getvalue(), err.getvalue()

    def report(self, studio: PolicySkipStudio) -> str:
        """The completion report for THIS run, re-read from the journal on disk.

        `release_run_uid` is the run identity the production callers hold from
        `load_run`; without it the renderer cannot resolve which bytes are live
        and reads no release receipt at all.
        """
        return studio.engine.render_completion_report(
            ACTIVATION_UID, studio.run_dir,
            studio.engine.read_events(studio.run_dir),
            release_run_uid=RUN_UID)

    def test_the_default_drops_every_release_receipt_conservatively(self):
        """The property the silent keyword's safety rests on, pinned.

        `render_completion_report` gained a keyword-only `release_run_uid`, so
        a caller that does not thread it keeps the OLD signature and silently
        takes the default. That is survivable only because the default is
        CONSERVATIVE — it resolves no live candidate, drops every release
        receipt, and the nodes read Unverified with Overall FAIL. Its own
        docstring says so.

        Nothing asserted it: every case here goes through `self.report()`,
        which always passes the uid, and the only other caller in the tree
        renders a journal with no release receipts, so it is inert either way.
        A future edit restoring unfiltered behaviour for an un-threaded caller
        — precisely the S4-2 defect — would have gone green.
        """
        studio = self.studio("[patch]")
        self.assertEqual(
            self.cli(studio, "apply-policy-skip", "external-test")[0], 0)

        threaded = self.report(studio)
        self.assertIn("Not applicable (claim policy): 1", threaded,
                      "precondition: threaded, the row IS disclosed")

        defaulted = studio.engine.render_completion_report(
            ACTIVATION_UID, studio.run_dir,
            studio.engine.read_events(studio.run_dir))
        self.assertNotIn("Not applicable (claim policy): 1", defaulted,
                         "the default must drop release receipts, not keep them")
        self.assertIn("Overall: FAIL", defaulted,
                      "dropping evidence must read as unverified, never as pass")

    # -- §2's authenticity precondition ------------------------------------

    def test_an_edited_claim_snapshot_refuses_before_it_derives_anything(self):
        """§2 / ruling 3 — the snapshot must be a LOCKED derivation, not just data.

        The action re-evaluates the policy from `release_claims` rather than
        replaying the stored `selected_instruments`, on the reasoning that
        stored data can be edited. But release_claims sits in the same mutable
        frontmatter. This plants exactly the hand edit ruling 3 describes —
        lower the claims and drop the instrument from the stored selection,
        leaving policy_binding and its digest as the lock wrote them — and
        requires a refusal.

        Before the fix this exited 0 and wrote a NOT APPLICABLE row for
        external-test, an instrument the lock had SELECTED.
        """
        studio = self.studio("[first-minute]")
        run_file = studio.files / f"{RUN_UID}.md"
        raw = run_file.read_text(encoding="utf-8")
        self.assertIn('"external-test"', raw,
                      "precondition: first-minute selects external-test")
        edited = (raw
                  .replace('release_claims: ["first-minute"]',
                           'release_claims: ["patch"]')
                  .replace('"full-validator", "release-harness", "external-test"',
                           '"full-validator", "release-harness"'))
        self.assertNotEqual(edited, raw, "the plant must actually apply")
        run_file.write_text(edited, encoding="utf-8")

        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertNotEqual(code, 0, "an unauthenticated snapshot must refuse")
        message = f"{out}{err}"
        self.assertIn("does not verify", message)
        self.assertIn("self-authenticating", message)
        self.assertEqual(studio.journal_bytes(), before,
                         "a refusal writes nothing")

    def test_the_authenticity_check_refuses_in_dry_run_too(self):
        """--dry-run must refuse exactly where a real run refuses.

        A preview that reports a row the real command would refuse to write is
        a preview of a world that cannot happen.
        """
        studio = self.studio("[first-minute]")
        run_file = studio.files / f"{RUN_UID}.md"
        raw = run_file.read_text(encoding="utf-8")
        run_file.write_text(
            raw.replace('release_claims: ["first-minute"]',
                        'release_claims: ["patch"]'),
            encoding="utf-8")
        #: --dry-run is a GLOBAL flag, before the subcommand, not after it.
        code, out, err = self.cli(
            studio, "--dry-run", "apply-policy-skip", "external-test")
        self.assertNotEqual(code, 0, "--dry-run must refuse it too")
        self.assertIn("does not verify", f"{out}{err}")

    def test_a_pre_f1_run_is_not_refused_by_the_authenticity_check(self):
        """The check changes no existing answer.

        A run carrying none of the three F1 fields is a pre-F1 run and passes
        untouched — §1 forbids rewriting an old lock, and a precondition that
        refused every run written before claims existed would be doing exactly
        that. Asserted against the reader directly, since a claimless run has
        no policy skip to apply.
        """
        self.assertEqual(
            rcc.check_run_policy_binding({"uid": RUN_UID, "pipeline": "634913c2"}),
            [], "a pre-F1 run snapshot must pass untouched")

    def test_the_authority_is_read_only_from_the_lock_that_wrote_this_run(self):
        """§2: "authorized_by names the actual authority recorded by the plan's lock".

        It was read from whatever entry release_plan_uid pointed at. Three
        shapes that are not that lock, each of which used to supply an
        authority: a plan still in design, an entry of another type carrying a
        locked_by field, and a locked release-plan whose lock wrote a DIFFERENT
        run.

        F1 step 5 moved WHEN this is decided (design r4.1 Q10 and §13.1; Argus
        A179: "re-point the named tests to bind-time validation"). The lock
        record is validated once, at bootstrap, and bound. So the three shapes
        are planted BEFORE the binding row is written; each now journals
        `policy_context_unbound` naming why, the run reads UNVERIFIABLE, and the
        writer refuses with that reason. A deliberate contract move, stated here
        rather than left as a surprise red.
        """
        for label, edits, reason in (
            ("a draft plan", {"status: locked": "status: design"},
             "binds only from"),
            ("another entry type", {"type: release-plan": "type: design-spec"},
             "not release-plan"),
            ("a lock for a different run",
             {f"release_pipeline_run_uid: {RUN_UID}":
              "release_pipeline_run_uid: f15adead"},
             "its lock wrote another run"),
        ):
            with self.subTest(label):
                studio = self.studio("[patch]", plan_edits=edits)
                unbound = [row for row in studio.rows()
                           if row.get("event") == ra.POLICY_CONTEXT_UNBOUND_EVENT]
                self.assertEqual(len(unbound), 1,
                                 f"{label}: bootstrap must journal why it could not bind")
                self.assertIn(reason, unbound[0]["data"]["reason"])

                before = studio.journal_bytes()
                code, out, err = self.cli(
                    studio, "apply-policy-skip", "external-test")
                self.assertNotEqual(code, 0, f"{label} must not supply authority")
                self.assertIn("never bound at bootstrap", f"{out}{err}")
                self.assertIn(reason, f"{out}{err}")
                self.assertEqual(studio.journal_bytes(), before,
                                 "a refusal writes nothing")

    def test_the_bound_authority_survives_the_plans_normal_lifecycle(self):
        """Design r4.1 case 6b: the plan moves on after bind, and the writer keeps working.

        `apply-policy-skip` is the command the walker's pending halt hands the
        operator, so it has to work while the plan is at `build` or `done`,
        which the old live read of the plan refused. Here the plan moves
        locked -> build -> done and even has its release_pipeline_run_uid
        re-pointed after bind; the binding still verifies and the row carries
        the lock's own authority. Re-reading the live plan anywhere after bind
        turns this red.
        """
        studio = self.studio("[patch]")
        plan_file = studio.files / f"{PLAN_UID}.md"
        text = plan_file.read_text(encoding="utf-8")
        for old, new in (("status: locked", "status: build"),
                         ("status: build", "status: done"),
                         (f"release_pipeline_run_uid: {RUN_UID}",
                          "release_pipeline_run_uid: f15adead")):
            self.assertIn(old, text, f"the plant must match: {old!r}")
            text = text.replace(old, new, 1)
        plan_file.write_text(text, encoding="utf-8")

        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0,
                         f"the bound authority must outlive the plan's lifecycle: {out}{err}")
        self.assertEqual(studio.receipts("external-test")[0]["authorized_by"], LOCKED_BY)

    def test_the_locked_plan_that_wrote_this_run_still_supplies_the_authority(self):
        """The guard must not refuse the legitimate case it exists to protect."""
        studio = self.studio("[patch]")
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0, f"the real lock's plan must be accepted: {out}{err}")
        rows = studio.receipts("external-test")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["authorized_by"], LOCKED_BY,
                         "the authority is the plan's own locked_by")

    # -- §2's shape, through the real subcommand ---------------------------

    def test_the_real_subcommand_writes_one_policy_row_in_section_2s_shape(self):
        studio = self.studio("[patch]")
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0, f"apply-policy-skip refused: {out}{err}")

        rows = studio.receipts("external-test")
        self.assertEqual(len(rows), 1,
                         f"§2 materializes the exclusion ONCE; got {len(rows)} rows")
        row = rows[0]
        self.assertEqual(row["execution_mode"], "machine",
                         "§2: execution_mode:machine describes the policy evaluation")
        self.assertEqual(row["started_at"], row["completed_at"],
                         "§2: the stamp is the DISCLOSURE moment, not an interval")
        self.assertEqual(row["skip_basis"], rv.SKIP_BASIS_CLAIM_POLICY)
        self.assertEqual(row["verdict"], "skipped")
        self.assertEqual(row["candidate_sha256"], studio.sha,
                         "§2: a policy exclusion retains run and candidate digest")
        self.assertEqual(row["release_run_uid"], RUN_UID)
        self.assertEqual(row["executor_or_attester"], ACTOR,
                         "§2: executor_or_attester is the actual evaluator")
        self.assertEqual(
            row["authorized_by"], LOCKED_BY,
            "§2: authorized_by names the actual authority recorded by the "
            "plan's lock; it is never invented from a default string")
        self.assertEqual(row["excluded_contract_version"],
                         rv.contract_version_for("external-test"),
                         "§3's version axis has to be legible to the gate at fire")
        self.assertEqual(row["policy_version"], rv.CLAIM_POLICY_VERSION)
        self.assertIn(PLAN_UID, row["policy_plan_ref"],
                      "the row must name the locked plan it derives from")
        self.assertIn("no instrument ran", row["message"],
                      "§2: the message states no instrument ran")
        self.assertIn("NOT APPLICABLE", row["message"])

        #: The engine's own event envelope, not just the payload.
        envelope = [r for r in studio.rows()
                    if r.get("event") == rv.RECEIPT_KIND][0]
        self.assertEqual(envelope["step"], NODE["external-test"],
                         "the row is bound to the instrument's own graph node")
        self.assertEqual(envelope["trace_id"], RUN_UID)

    def test_the_row_is_exactly_what_policy_skip_row_builds_never_hand_assembled(self):
        """§2: 'callers never hand-append substitutes.'

        The structural half and the behavioural half together. The source
        assertion catches a caller that stops calling the constructor; the
        field comparison catches one that calls it and then edits the answer.
        """
        import inspect
        studio = self.studio("[patch]")
        source = inspect.getsource(studio.engine.action_apply_policy_skip)
        self.assertIn(
            "policy_skip_row(", source,
            "§2 gives the claim-policy row ONE constructor; an action that "
            "assembles the dict itself is the hand-built substitute §2 forbids")

        self.assertEqual(self.cli(studio, "apply-policy-skip", "cold-walk")[0], 0)
        written = studio.receipts("cold-walk")[0]

        expected = rv.policy_skip_row(
            "cold-walk", run_uid=RUN_UID, candidate_sha256=studio.sha,
            selection=rv.select_instruments(["patch"], qualified=LEDGER),
            qualified=LEDGER,
            policy_plan_ref=written["policy_plan_ref"], evaluator=ACTOR,
            authorized_by=LOCKED_BY,
            evidence_ref=written["evidence_ref"].split("#claim-policy=")[0],
            #: The writer owns the disclosure stamp — it is the moment of the
            #: append — so the comparison takes it from the row on disk and
            #: holds every other field to the constructor's answer.
            at=written["started_at"])
        self.assertEqual(written, expected,
                         "the row on disk diverged from the one constructor")

    # -- §2's ONE history scan, three rules --------------------------------

    def test_a_second_apply_appends_nothing_and_nothing_downstream_would_catch_it(self):
        """§2: 'retries reuse matching rows.'

        The second assertion is the reason the first one matters, and it is
        uncomfortable on purpose: a duplicated claim-policy row is NOT refused
        by `resolve_receipt_set` the way a duplicated PASS is (its duplicate
        rule reads `other_passes`), so the writer's scan is the only thing
        between a retry and two NOT APPLICABLE disclosures for one decision.
        """
        studio = self.studio("[patch]")
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)
        after_first = studio.journal_bytes()

        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0, f"a retry must be a no-op, not a refusal: {err}")
        self.assertEqual(studio.journal_bytes(), after_first,
                         "the retry appended to run.jsonl")
        self.assertEqual(len(studio.receipts("external-test")), 1)
        self.assertIn("already_policy_skipped", out)

        row = studio.receipts("external-test")[0]
        duplicated = [row, dict(row)]
        resolved = rv.resolve_receipt_set(
            duplicated, RUN_UID, studio.sha,
            required=(), excluded=("external-test",))
        self.assertEqual(resolved["external-test"].verdict, "skipped",
                         "pinning the gap: the resolver accepts the duplicate, "
                         "so the writer's scan is the ONLY guard against it")

    # -- the operator surface (task f015f14e32e7, Mike-directed) -----------
    #
    # Mike, 2026-09-12: "Our studio needs to operate simply. It should operate
    # smoothly for a Haiku agent." Three Haiku readers were given this
    # subcommand's output cold; all three answered NO to "could I recover
    # alone" and two could not tell whether the command had succeeded.
    #
    # WHY STRING ASSERTIONS ARE THE RIGHT INSTRUMENT HERE, unusually. Asserting
    # on wording normally pins spelling and proves nothing. Here the REQUIREMENT
    # IS ABOUT WHAT THE OUTPUT SAYS — Mike's rule 2 is that a successfully
    # recorded exclusion must ALSO say the check did not run — so the sentence
    # is the contract, not a proxy for one. The command case below asserts no
    # wording at all: it runs what the output recommends.

    def _suggested_commands(self, out: str) -> list:
        """Every runnable command the output offers, as argv tails.

        Parsed the way an operator reads it — a line they could paste — so a
        "suggestion" that is really prose is invisible here and the case that
        needs one fails rather than passing on a sentence.
        """
        import shlex
        found = []
        for line in out.splitlines():
            stripped = line.strip()
            if stripped.startswith("python3 ") and "--activation-uid" in stripped:
                #: shlex, not .split() — the operator pastes this into a shell,
                #: so a quoted argument is ONE argument. A naive split made
                #: `--reason '<why you are skipping it>'` into five stray words
                #: and the executed command died on "unrecognized arguments",
                #: which is the test harness failing to model the very thing it
                #: is testing. Caught by this case on its first run.
                found.append(shlex.split(stripped)[2:])  # drop "python3 <script>"
        return found

    def test_a_recorded_exclusion_says_the_check_did_not_run(self):
        """Mike's rule 2: a successfully recorded exclusion must ALSO say the
        check did not run.

        MUTATION CONTROL for the cold-read's top finding. `NOT APPLICABLE`
        printed under exit 0 read to every Haiku reader as a check that had
        passed: "normally 'not applicable' signals a skip or irrelevance, not
        success." The machine meaning does not move — this release genuinely
        does not require the instrument — so what changes is that the surface
        stops implying coverage the release does not have. Delete the sentence
        and this goes red.
        """
        studio = self.studio("[patch]")
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0, f"the ordinary path refused: {err}")
        self.assertIn("did not run", out.lower(),
                      "a recorded exclusion must say the check did not run; "
                      "without it, NOT APPLICABLE under exit 0 reads as a pass")
        self.assertIn("external-test", out)
        #: and it must still say whether anything changed, or the operator
        #: cannot tell a write from a no-op — the other half of the same rule.
        self.assertIn("CHANGED", out)

    def test_the_output_names_a_next_command_that_actually_runs(self):
        """Mike's rule 1: "the runnable next command with known arguments ...
        Never a noun to resolve."

        THE STRONGEST CASE IN THIS SECTION, because it asserts no wording at
        all. It takes the command the surface recommends, runs THAT, and
        requires it to work. A wrong flag, a stale subcommand, an unresolved
        placeholder, or an instrument that cannot legally be excluded all fail
        here, and none of them would fail a string match.

        This is the "exercise the recovery instructions" half of the task's
        acceptance (rule 5), inside the isolated fixture it names.
        """
        studio = self.studio("[patch]")
        code, out, _ = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0)

        commands = self._suggested_commands(out)
        self.assertTrue(commands,
                        f"the output offered no runnable command:\n{out}")
        for argv in commands:
            self.assertNotIn("<", " ".join(argv),
                             f"placeholder left in a command handed to an "
                             f"operator: {' '.join(argv)}")
            #: `cli` supplies its own --activation-uid/--actor, so it is handed
            #: only the tail — and the head is asserted rather than dropped, so
            #: a suggestion naming a different run or actor fails here.
            self.assertEqual(argv[:4],
                             ["--activation-uid", ACTIVATION_UID, "--actor", ACTOR],
                             f"the suggested command named a different run or "
                             f"actor than the one it was printed for: {argv}")
            rc, rout, rerr = self.cli(studio, *argv[4:])
            self.assertEqual(rc, 0,
                             f"the command the output told the operator to run "
                             f"failed (exit {rc}): {' '.join(argv)}\n{rout}{rerr}")

    def test_the_refusal_hands_over_commands_not_nouns(self):
        """Mike's rule 5: "exercise the recovery instructions in an isolated
        fixture." This is that, on the path that actually blocks an operator.

        THE DISTINCTION THIS CASE ENCODES, because it is the whole of rule 1.
        A placeholder is legitimate EXACTLY where the value is the operator's
        to supply — `--reason '<why you are skipping it>'` is naming the
        missing input, which the rule explicitly allows. A placeholder for
        something the tool ALREADY KNOWS — the run, the actor, which step — is
        the defect, because it hands back a noun the machine could have
        resolved. So this asserts the known values are filled in, and lets the
        genuinely-human ones stand.

        It then runs one of them for real with a reason supplied, so the
        command shape is proved rather than read.
        """
        studio = self.studio("[patch]")
        code, _, err = self.cli(studio, "apply-policy-skip", "release-harness")
        self.assertEqual(code, 4, "release-harness must still refuse")

        commands = self._suggested_commands(err)
        self.assertTrue(commands,
                        f"a refusal that blocks the operator offered no "
                        f"runnable command:\n{err}")

        node = rv.INSTRUMENT_NODES["release-harness"]
        for argv in commands:
            joined = " ".join(argv)
            self.assertIn(ACTIVATION_UID, joined,
                          f"the run is known and was left unresolved: {joined}")
            self.assertIn(ACTOR, joined,
                          f"the actor is known and was left unresolved: {joined}")
            self.assertIn(node, joined,
                          f"the step is known and was left unresolved: {joined}")
            for known in ("<uid>", "<actor>", "<step", "<node", "<run"):
                self.assertNotIn(known, joined,
                                 f"a value the tool knows was handed back as a "
                                 f"placeholder: {joined}")

        #: Exercise the excusal path's first command for real. The reason is
        #: the operator's to write, so it is supplied here exactly as an
        #: operator would — which is the point: with the human input given, the
        #: rest of the command must work unaided.
        skip_requests = [a for a in commands if "skip-request" in a]
        self.assertEqual(len(skip_requests), 1,
                         "the excusal path must name exactly one skip-request")
        argv = skip_requests[0][4:]  # cli() supplies activation-uid + actor
        self.assertIn("--reason", argv,
                      f"skip-request needs a reason and none was named: {argv}")
        argv[argv.index("--reason") + 1] = "exercising the recovery instructions"
        rc, out, rerr = self.cli(studio, *argv)
        self.assertEqual(rc, 0,
                         f"the recovery command the refusal handed the operator "
                         f"failed (exit {rc}): {' '.join(argv)}\n{out}{rerr}")

    def test_the_retry_says_nothing_changed(self):
        """Two readers could not tell whether the second run had done anything.

        Both runs exit 0, and the old retry text ("§2: retries reuse matching
        rows; nothing appended") explained itself by citing a spec section the
        reader could not open. A no-op has to be legible as a no-op.
        """
        studio = self.studio("[patch]")
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)
        code, out, _ = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0)
        self.assertIn("already_policy_skipped", out)
        self.assertIn("NO CHANGE", out)
        self.assertIn("did not run", out.lower())

    def test_the_success_paths_cite_no_section_the_reader_cannot_open(self):
        """Mike's rule 3: "Link any section reference to its actual document."

        The readers' complaint was exact: "the output references an external
        specification without naming it." A bare §n is unresolvable to someone
        who cannot search the repo. Scoped to the success paths, which need no
        citation at all; a refusal may cite §2 and does, naming its dev-spec
        uid in the same breath.
        """
        studio = self.studio("[patch]")
        _, first, _ = self.cli(studio, "apply-policy-skip", "external-test")
        _, retry, _ = self.cli(studio, "apply-policy-skip", "external-test")
        for label, text in (("first run", first), ("retry", retry)):
            self.assertNotIn("§", text,
                             f"the {label} output cites a section an operator "
                             f"cannot open:\n{text}")

    def test_a_policy_skip_after_the_freeze_refuses(self):
        """The freeze closed this release's evidence set.

        Every other production writer that can still move a release run's
        evidence asks `release_package.active_frozen_payload` first —
        tropo-build-release.py refuses a new `candidate_built` under a live
        freeze, and the supersede tool and lib/release_events.py read the same
        answer. This writer was added under F1 §2 with the candidate, authority
        and qualification checks and without this one, so a NOT APPLICABLE row
        could be appended AFTER the freeze had counted the receipts: measured,
        exit 0 and a seventh row the frozen payload's fan-in never hashed.
        """
        studio = self.studio("[patch]")
        #: THE POSITIVE CONTROL RUNS FIRST, before anything is frozen, so the
        #: refusal below is proved to be about the freeze and not about the run.
        self.assertEqual(self.cli(studio, "apply-policy-skip", "cold-walk")[0], 0)
        studio.freeze()
        before = studio.journal_bytes()

        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4, f"a frozen run must refuse: {out}{err}")
        self.assertIn("package_frozen", err)
        #: It named the supersede tool until that tool was deleted with the old release
        #: path (f015578a82ba); the refusal says so now instead of naming a missing tool.
        self.assertIn("retired with the old release path", err)
        self.assertEqual(studio.journal_bytes(), before,
                         "a post-freeze policy skip still wrote to the journal")
        self.assertEqual(studio.receipts("external-test"), [])

        #: And the preview refuses in the same place: _dry_run_report's own
        #: contract is that a dry run diverges from a real one only at the write.
        code, out, err = self.cli(studio, "--dry-run", "apply-policy-skip",
                                  "external-test")
        self.assertEqual(code, 4, f"--dry-run previewed an illegal write: {out}")
        self.assertIn("package_frozen", err)
        self.assertNotIn("[DRY-RUN]", err)

    def test_a_contract_version_bump_does_not_buy_a_second_exclusion(self):
        """One decision, one row — even when the instrument contract moves.

        The writer's two history guards fall through each other in exactly one
        state. `matching_prior_receipt` keys on excluded_contract_version among
        other fields, so a bumped contract makes it answer "not a retry";
        `blocking_prior_receipt` treats any standing claim-policy row as
        non-blocking on the STATED ASSUMPTION that the retry check would have
        caught a repeat. Neither fires, and the writer appends a SECOND NOT
        APPLICABLE row for one instrument, one run and one set of bytes.
        Nothing downstream says so: the reader has a duplicate rule for two
        agreeing passes and none for two policy rows, so it silently takes the
        later one and orphans the first disclosure.

        THE TRIGGER IS A CONTRACT BUMP, NOT A MOVED PLAN POINTER. An earlier
        version of this case re-pointed release_plan_uid onto the same run, and
        that state is NOT PRODUCTION-REACHABLE: the lock mints a fresh run_uid
        every time and CREATES the run entry, and re-locking a locked plan is
        refused outright, so "one run, two plans" is something only a harness
        can build. Nothing else in the tree writes release_plan_uid onto an
        existing run. Caught by an independent review of this batch; the
        reproduction that proposed it predates S4-1, whose binding check now
        refuses a hand re-point as tamper before this guard is ever reached.

        A tooling upgrade between an apply and its retry is the reachable path:
        INSTRUMENT_CONTRACT_VERSIONS is a code constant, and a release run can
        outlive a change to it.
        """
        studio = self.studio("[patch]")
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)
        after_first = studio.journal_bytes()
        self.assertEqual(len(studio.receipts("external-test")), 1)

        #: The engine imports release_verify inside its functions, so the
        #: module object it reaches is the cached `lib.release_verify` — the
        #: same one imported here as `rv`. Asserted below rather than assumed.
        versions = dict(rv.INSTRUMENT_CONTRACT_VERSIONS)
        before_version = versions["external-test"]
        rv.INSTRUMENT_CONTRACT_VERSIONS["external-test"] = before_version + "-next"
        self.addCleanup(rv.INSTRUMENT_CONTRACT_VERSIONS.update, versions)
        self.assertNotEqual(
            rv.contract_version_for("external-test"), before_version,
            "the bump must actually apply, or this case cannot fail")

        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4, f"a bumped contract bought a second row: {out}{err}")
        self.assertIn("SECOND decision about one fact", err)
        self.assertEqual(studio.journal_bytes(), after_first,
                         "the refused second exclusion still wrote to the journal")
        self.assertEqual(len(studio.receipts("external-test")), 1)

        #: THE CONTROL FOR THE OTHER DIRECTION: with the contract unchanged, a
        #: genuine retry is still the quiet no-op §2 requires. A guard that
        #: blocked both would make apply-policy-skip non-idempotent.
        rv.INSTRUMENT_CONTRACT_VERSIONS.update(versions)
        self.assertEqual(rv.contract_version_for("external-test"), before_version)
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0, f"a real retry must stay a no-op: {out}{err}")
        self.assertIn("already_policy_skipped", out)
        self.assertEqual(studio.journal_bytes(), after_first)

    def test_a_prior_pass_refuses_the_policy_skip_and_writes_nothing(self):
        """§2: 'preserve any valid existing PASS for an optional instrument and
        write no policy-skip after it.'"""
        studio = self.studio("[patch]")
        studio.plant_receipt("external-test", "pass", ts="2026-09-12T01:00:00Z")
        before = studio.journal_bytes()

        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4, f"a prior PASS must refuse: {out}{err}")
        self.assertIn("preserve any valid existing PASS", err)
        self.assertEqual(studio.journal_bytes(), before,
                         "a refused policy skip still wrote to the journal")
        self.assertEqual(len(studio.receipts("external-test")), 1)

    def test_an_unresolved_fail_refuses_the_policy_skip_and_writes_nothing(self):
        """§2: 'An unresolved FAIL blocks automatic policy exclusion; only a
        verified cure or the existing explicit human disposition can resolve
        it.'"""
        studio = self.studio("[patch]")
        studio.plant_receipt("cold-walk", "fail", ts="2026-09-12T01:00:00Z")
        before = studio.journal_bytes()

        code, out, err = self.cli(studio, "apply-policy-skip", "cold-walk")
        self.assertEqual(code, 4, f"an unresolved FAIL must refuse: {out}{err}")
        self.assertIn("unresolved FAIL blocks automatic policy exclusion", err)
        self.assertEqual(studio.journal_bytes(), before)
        self.assertEqual(len(studio.receipts("cold-walk")), 1)

    def test_a_human_disposition_of_that_failure_unblocks_the_exclusion(self):
        """The other half of the same sentence, so the refusal above is proved
        to be about the UNRESOLVED failure and not about any failure at all."""
        studio = self.studio("[patch]")
        studio.plant_receipt("cold-walk", "fail", ts="2026-09-12T01:00:00Z")
        studio.plant_receipt("cold-walk", "skipped", ts="2026-09-12T02:00:00Z",
                             authorized_by=LOCKED_BY)
        code, out, err = self.cli(studio, "apply-policy-skip", "cold-walk")
        self.assertEqual(code, 0,
                         f"a human disposition resolves the failure (§2): {err}")
        policy = [r for r in studio.receipts("cold-walk")
                  if r.get("skip_basis") == rv.SKIP_BASIS_CLAIM_POLICY]
        self.assertEqual(len(policy), 1)

    # -- the two kinds coexist, and the reader ranks them -------------------

    def test_a_policy_row_and_a_human_excusal_coexist_and_the_reader_says_excused(self):
        """§2: 'A prior explicit skip remains explicitly excused unless
        superseded by real passing execution', proved through
        `resolve_receipt_set` on the journal this test actually wrote.

        Before F1 the excusal writer's own prior-row scan matched on instrument
        + digest + verdict and did NOT discriminate `skip_basis`, so whichever
        of the two landed first suppressed the other.
        """
        studio = self.studio("[patch]")
        studio.plant_receipt("external-test", "skipped", ts="2026-09-12T01:00:00Z",
                             authorized_by=LOCKED_BY)
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 0,
                         f"a human excusal must not suppress the policy row: {err}")

        rows = studio.receipts("external-test")
        self.assertEqual(len(rows), 2,
                         "both kinds must exist; neither suppresses the other")
        kinds = sorted(r.get("skip_basis", "") for r in rows)
        self.assertEqual(kinds, ["", rv.SKIP_BASIS_CLAIM_POLICY],
                         "the two rows are not distinguishable by skip_basis")

        resolved = rv.resolve_receipt_set(
            studio.receipts(), RUN_UID, studio.sha,
            required=(), excluded=("external-test",))
        winner = resolved["external-test"]
        self.assertTrue(winner.is_explicitly_excused,
                        "§2: the later policy row is not stronger than the "
                        "human's excusal and must not displace it")
        self.assertFalse(winner.is_policy_excluded)
        self.assertIn("EXCUSED, NOT VERIFIED",
                      "\n".join(rv.disclosure_lines(resolved)))

    def test_the_excusal_writer_delegates_to_the_one_scan(self):
        """The pre-F1 human path keeps its exact behaviour, through the shared
        scan rather than its own loop: a second apply of the same authorized
        skip still writes nothing and still says so."""
        studio = self.studio("[patch]")
        harness = NODE["release-harness"]
        studio.append_raw({"event": "skip_authorization", "ts": "2026-09-12T01:00:00Z",
                           "actor": "user", "step": harness, "span_id": "auth1",
                           "schema_version": 2, "trace_id": RUN_UID,
                           "data": {"step_id": harness, "authorized_by": LOCKED_BY,
                                    "conditions": "F1 S4 scratch"}})
        pr = {"frontmatter": {"pipeline": "634913c2", "uid": RUN_UID}}
        first = studio.engine._write_skip_excusal_receipt(
            studio.run_dir, pr, harness, "user", "auth1")
        self.assertIn("EXCUSED", first)
        again = studio.engine._write_skip_excusal_receipt(
            studio.run_dir, pr, harness, "user", "auth1")
        self.assertIn("already", again)
        self.assertEqual(len(studio.receipts("release-harness")), 1)

        import inspect
        source = inspect.getsource(studio.engine._write_skip_excusal_receipt)
        self.assertNotIn(
            'd.get("verdict") == "skipped"', source,
            "the excusal writer still carries its own basis-blind prior-row "
            "scan; §2 requires ONE scan that discriminates skip_basis")

    def test_the_excusal_line_is_the_canonical_one_not_a_local_restatement(self):
        """§2: 'All consumers share this distinction', and the wording has ONE
        home — `release_verify.excusal_lines`.

        This writer built its own "⚠ EXCUSED, NOT VERIFIED: …" sentence, which
        opened identically to the canonical one and then said something else
        ("The freeze and the fire will say so again." against "Its verdict on
        these bytes is unknown; the release proceeds on the founder's word.").
        Two hand-maintained spellings of one fact, twenty lines apart from the
        sibling that already formats through `disclosure_lines`.
        """
        import inspect
        studio = self.studio("[patch]")
        harness = NODE["release-harness"]
        studio.append_raw({"event": "skip_authorization", "ts": "2026-09-12T01:00:00Z",
                           "actor": "user", "step": harness, "span_id": "auth9",
                           "schema_version": 2, "trace_id": RUN_UID,
                           "data": {"step_id": harness, "authorized_by": LOCKED_BY}})
        pr = {"frontmatter": {"pipeline": "634913c2", "uid": RUN_UID}}
        line = studio.engine._write_skip_excusal_receipt(
            studio.run_dir, pr, harness, "user", "auth9")

        #: Held against the row that actually landed in the journal, so the
        #: sentence is proved to describe the receipt and not a parallel one.
        written = studio.receipts("release-harness")[0]
        expected = "\n".join(
            rv.excusal_lines({"release-harness": rv.validate_receipt(written)}))
        self.assertTrue(expected, "the fixture disclosed nothing to compare")
        self.assertEqual(line, expected,
                         "the operator-facing excusal drifted from excusal_lines")
        self.assertIn("the release proceeds on the founder's word", line)

        source = inspect.getsource(studio.engine._write_skip_excusal_receipt)
        self.assertIn("excusal_lines(", source)
        self.assertNotIn(
            "The freeze and the fire will say so again", source,
            "the local restatement of the canonical excusal sentence is back")

    # -- §2's derivation and qualification clauses -------------------------

    def test_a_selected_instrument_cannot_be_policy_excluded(self):
        """§2: 'A policy skip for a selected instrument would say no claim
        required it, and one does.' The first-minute claim SELECTS
        external-test, and external-test is genuinely qualified, so the refusal
        can only be about selection."""
        studio = self.studio("[first-minute]")
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4, f"a selected instrument must refuse: {out}")
        self.assertIn("SELECTED by this release's claims", err)
        self.assertIn("first-minute", err)
        self.assertEqual(studio.journal_bytes(), before)

    def test_release_harness_cannot_be_policy_excluded_today(self):
        """§3: the F1 three-agent contract is unqualified, so even a patch
        release keeps release-harness required.

        The only case that leaves `_current_qualification` ALONE. The production
        function answers for real over this scratch studio — which has no
        qualifying history, the same answer it gives for release-harness over
        the live one — so this also proves the engine's seam onto S3's
        `release_qualification.current_qualification(vault_root)` imports,
        returns the documented (qualified, reports) tuple, and reaches the
        selector. A seam that raised or handed back the wrong shape surfaces
        here rather than at a release.
        """
        studio = PolicySkipStudio("[patch]")
        self.addCleanup(studio.cleanup)
        studio.use_real_ledger()
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "release-harness")
        self.assertEqual(code, 4, f"an unqualified contract must refuse: {out}")
        self.assertIn("release-harness", err)
        self.assertIn("first-run qualification", err)
        self.assertEqual(studio.journal_bytes(), before)

    def test_a_pre_f1_run_with_no_claims_cannot_be_policy_excluded(self):
        """§1: 'Existing plans without the field retain the fixed historical
        set; no old lock, receipt or completed release is rewritten.'"""
        studio = self.studio(None)
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4, f"the historical fixed set must refuse: {out}")
        self.assertIn("historical fixed set", err)
        self.assertEqual(studio.journal_bytes(), before)

    # -- §2's authority clause, validated when bootstrap binds (§13.1) ------

    def test_an_empty_locked_by_refuses(self):
        studio = self.studio("[patch]", plan_edits=self._locked_by_edit(""))
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4, f"an unsigned lock must refuse: {out}")
        self.assertIn("names no authority", err)
        self.assertEqual(studio.journal_bytes(), before)

    def test_a_template_placeholder_locked_by_refuses(self):
        """§2: 'it is never invented from a default string.' An unconsumed
        template marker is not an authority either, and it is the shape an
        author who skipped the lock actually leaves behind."""
        studio = self.studio("[patch]",
                             plan_edits=self._locked_by_edit("<<MINT:author>>"))
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4, f"a placeholder authority must refuse: {out}")
        self.assertIn("placeholder", err)
        self.assertEqual(studio.journal_bytes(), before)

    def test_the_plans_real_locked_by_is_what_lands_on_the_row(self):
        """The positive control for the two refusals above: the value on the
        row is READ from the plan, not defaulted to the actor or to a name."""
        studio = self.studio("[patch]", plan_edits=self._locked_by_edit("argus-a178"))
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)
        row = studio.receipts("external-test")[0]
        self.assertEqual(row["authorized_by"], "argus-a178")
        self.assertNotEqual(row["authorized_by"], ACTOR,
                            "authorized_by fell back to the acting actor")

    @staticmethod
    def _locked_by_edit(value: str) -> dict:
        """The plan's locked_by, as written before bootstrap binds it (§13.1)."""
        return {f"locked_by: {LOCKED_BY}": f"locked_by: {value!r}"}

    # -- the writer validates before it appends ----------------------------

    def test_a_forged_policy_field_set_is_refused_before_any_append(self):
        """`validate_receipt` runs BEFORE `append_event`, so a row that would be
        refused at the freeze never reaches the journal at all.

        Both rows are wrapped in the engine's own `_DerivedPolicyRow` on
        purpose: this case is about VALIDATION, and handing the writer a row of
        the type it accepts is what keeps it from passing for the provenance
        reason instead (that half is the case below).
        """
        studio = self.studio("[patch]")
        derived = studio.engine._DerivedPolicyRow
        pr = {"frontmatter": {"pipeline": "634913c2", "uid": RUN_UID}}
        before = studio.journal_bytes()

        with self.assertRaises(rv.VerifyRefusal) as ctx:
            studio.engine.emit_release_verification_receipt(
                studio.run_dir, pr, NODE["external-test"], ACTOR, "skipped",
                execution_mode="machine", evidence_ref="e",
                authorized_by=LOCKED_BY,
                policy_row=derived({
                    "skip_basis": rv.SKIP_BASIS_CLAIM_POLICY,
                    "policy_plan_ref": PLAN_UID, "policy_version": ""}))
        self.assertIn("policy_version", str(ctx.exception))
        self.assertEqual(studio.journal_bytes(), before)

        with self.assertRaises(rv.VerifyRefusal) as ctx:
            studio.engine.emit_release_verification_receipt(
                studio.run_dir, pr, NODE["external-test"], ACTOR, "pass",
                execution_mode="machine", evidence_ref="e",
                policy_row=derived({
                    "skip_basis": rv.SKIP_BASIS_CLAIM_POLICY,
                    "policy_plan_ref": PLAN_UID,
                    "policy_version": rv.CLAIM_POLICY_VERSION}))
        self.assertIn("skip_basis", str(ctx.exception))
        self.assertEqual(studio.journal_bytes(), before)

    def test_the_writer_refuses_a_policy_row_it_did_not_derive(self):
        """§2: 'callers never hand-append substitutes.'

        The five policy fields used to arrive as five independent string
        keywords, so "the constructor's answer" and "five strings somebody
        typed" were the same thing to the writer. Measured on the working tree:
        a hand-assembled NOT APPLICABLE exclusion for release-harness — an
        instrument the ledger does not qualify and `policy_skip_row` refuses
        outright — was written to the journal and `validate_receipt` accepted
        it, because shape is all it checks.

        The refusal must be about PROVENANCE, so the fields below are the shape
        of a real exclusion; only their origin is wrong.
        """
        import inspect
        studio = self.studio("[patch]")
        pr = {"frontmatter": {"pipeline": "634913c2", "uid": RUN_UID}}
        before = studio.journal_bytes()
        forged = {
            "skip_basis": rv.SKIP_BASIS_CLAIM_POLICY,
            "policy_plan_ref": f"{PLAN_UID}@run:{RUN_UID}",
            "policy_version": rv.CLAIM_POLICY_VERSION,
            "excluded_contract_version": rv.contract_version_for("release-harness"),
            "message": "NOT APPLICABLE: no instrument ran.",
        }
        with self.assertRaises(studio.engine.ContractError) as ctx:
            studio.engine.emit_release_verification_receipt(
                studio.run_dir, pr, NODE["release-harness"], ACTOR, "skipped",
                execution_mode="machine", evidence_ref="forged",
                authorized_by="nobody-in-particular", policy_row=forged)
        self.assertIn("never hand-append substitutes", str(ctx.exception))
        self.assertEqual(studio.receipts("release-harness"), [],
                         "a forged exclusion reached the journal")
        self.assertEqual(studio.journal_bytes(), before)

        #: THE POSITIVE CONTROL, and the reason the refusal above is about
        #: provenance rather than about the fields: the same writer still
        #: accepts the row the production deriver builds.
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)
        self.assertEqual(len(studio.receipts("external-test")), 1)

        source = inspect.getsource(studio.engine.action_apply_policy_skip)
        self.assertIn(
            "policy_row=row", source,
            "the one production caller unpacked the derived row back into "
            "loose fields; that is the shape the writer cannot tell from a "
            "hand-typed one")

    def test_the_disclosure_stamp_is_one_moment_under_a_moving_clock(self):
        """§2: 'started_at == completed_at is the disclosure timestamp,
        explicitly not an execution interval.'

        A literal interval cannot be handed to this writer — it takes no
        timestamp argument, which IS the guarantee — so the control runs the
        clock forward on every call. A writer that stamped the two fields from
        two `now_iso()` calls would produce an interval here, and
        `validate_receipt` would refuse it before the append.
        """
        studio = self.studio("[patch]")
        ticks = iter([f"2026-09-12T0{n}:00:00Z" for n in range(1, 9)])
        studio.engine.now_iso = lambda: next(ticks)
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)
        row = studio.receipts("external-test")[0]
        self.assertEqual(row["started_at"], row["completed_at"],
                         "the disclosure stamp became an execution interval")

    # -- §2's preview clause -----------------------------------------------

    def test_dry_run_leaves_the_whole_studio_byte_identical(self):
        """§2: 'Preview/status paths calculate without writing.'

        `apply-policy-skip` is a mutating CLI action that reached the dispatch
        table after `test_dry_run_never_writes.py`'s hand-typed roster was last
        written, so nothing held it to that suite's whole-tree contract: a
        regression moving its receipt write above the `if dry_run:` check — or
        a write anywhere outside run.jsonl and run.state.json — had no test to
        fail. This holds it to the same standard, by the same measurement.
        """
        studio = self.studio("[patch]")
        #: A real write first, so run.state.json exists and the comparison is
        #: against a populated surface rather than against absent files.
        self.assertEqual(self.cli(studio, "apply-policy-skip", "cold-walk")[0], 0)
        journal, state = studio.journal_bytes(), studio.state_bytes()
        self.assertTrue(state, "run.state.json was never written")
        before = studio.tree_hash()

        code, out, err = self.cli(studio, "--dry-run", "apply-policy-skip",
                                  "external-test")
        self.assertEqual(code, 0, f"the dry run refused: {out}{err}")
        self.assertIn("[DRY-RUN]", err,
                      "dry_run=True wrote nothing but produced no [DRY-RUN] "
                      "banner — the caller has no signal this was a preview")
        self.assertEqual(studio.tree_hash(), before,
                         "--dry-run produced on-disk writes somewhere in the studio")
        self.assertEqual(studio.journal_bytes(), journal,
                         "--dry-run appended to run.jsonl")
        self.assertEqual(studio.state_bytes(), state,
                         "--dry-run rewrote run.state.json")
        self.assertEqual(studio.receipts("external-test"), [])

    def test_dry_run_refuses_exactly_where_a_real_run_would(self):
        """_dry_run_report's own contract: 'a dry-run preview must fail exactly
        like a real run would on a genuine contract violation; it should only
        diverge at the write.'"""
        studio = self.studio("[patch]")
        studio.plant_receipt("external-test", "pass", ts="2026-09-12T01:00:00Z")
        code, out, err = self.cli(studio, "--dry-run", "apply-policy-skip",
                                  "external-test")
        self.assertEqual(code, 4, f"the dry run previewed an illegal write: {out}")
        self.assertIn("preserve any valid existing PASS", err)
        self.assertNotIn("[DRY-RUN]", err)

    # -- dev runs stay untouched -------------------------------------------

    def test_a_dev_run_refuses_and_writes_nothing(self):
        """Ruling item 1: 'Do not generalize policy exclusions to dev runs in
        this cut.' The run below carries the SAME instrument node uids and the
        same claims; only its pipeline root differs."""
        studio = self.studio("[patch]", pipeline=DEV_PIPELINE_UID)
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4, f"a dev run must refuse: {out}")
        self.assertIn("not a release run", err)
        self.assertEqual(studio.journal_bytes(), before)

    def test_an_unknown_instrument_refuses(self):
        studio = self.studio("[patch]")
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "full-validator")
        self.assertEqual(code, 4)
        self.assertIn("baseline compare is required", err)
        self.assertEqual(studio.journal_bytes(), before)

        code, out, err = self.cli(studio, "apply-policy-skip", "not-an-instrument")
        self.assertEqual(code, 4)
        self.assertIn("not one of the release instruments", err)
        self.assertEqual(studio.journal_bytes(), before)

    def test_no_active_candidate_refuses_rather_than_crashing(self):
        studio = self.studio("[patch]", with_candidate=False)
        before = studio.journal_bytes()
        code, out, err = self.cli(studio, "apply-policy-skip", "external-test")
        self.assertEqual(code, 4)
        self.assertIn("no active candidate", err)
        self.assertEqual(studio.journal_bytes(), before)

    # -- the pre-F1 human path is byte-identical ---------------------------

    def test_the_pre_f1_human_excusal_row_is_byte_identical_to_the_golden_row(self):
        """§1: 'no old lock, receipt or completed release is rewritten.'

        The golden row is the shape production actually wrote on run
        f0159c8504a2 (2026-09-09, Mike's authorized release-harness skip). Every
        field except the three this run necessarily changes — the run uid, the
        bytes and the stamps — must still be exactly what it was, and the row
        must gain NO key from F1's optional policy fields.
        """
        studio = self.studio("[patch]")
        harness = NODE["release-harness"]
        studio.append_raw({"event": "skip_authorization", "ts": "2026-09-12T01:00:00Z",
                           "actor": "user", "step": harness, "span_id": "eb67aef8d150974d",
                           "schema_version": 2, "trace_id": RUN_UID,
                           "data": {"step_id": harness, "authorized_by": LOCKED_BY}})
        pr = {"frontmatter": {"pipeline": "634913c2", "uid": RUN_UID}}
        studio.engine._write_skip_excusal_receipt(
            studio.run_dir, pr, harness, "user", "eb67aef8d150974d")

        written = studio.receipts("release-harness")[0]
        golden = {
            "receipt_kind": "release-verification-receipt",
            "instrument": "release-harness",
            "release_run_uid": RUN_UID,
            "candidate_sha256": studio.sha,
            "verdict": "skipped",
            "executor_or_attester": "user",
            "execution_mode": "human",
            "authorized_by": LOCKED_BY,
            "evidence_ref": "skip_authorization@eb67aef8d150974d",
            "started_at": written["started_at"],
            "completed_at": written["completed_at"],
        }
        self.assertEqual(written, golden,
                         "the pre-F1 excusal row's shape moved under F1")
        for field in ("skip_basis", "policy_plan_ref", "policy_version",
                      "excluded_contract_version", "message", "scenario_version"):
            self.assertNotIn(field, written,
                             f"a human excusal gained F1's {field}")

    # -- §2's final-reporting consumer -------------------------------------

    def test_the_completion_report_tells_the_two_kinds_apart(self):
        """§2: 'All consumers share this distinction ... progress/status and
        reporting', and both wordings come from
        `release_verify.disclosure_lines`, never a local string."""
        studio = self.studio("[patch]")
        studio.plant_receipt("release-harness", "skipped", ts="2026-09-12T01:00:00Z",
                             authorized_by=LOCKED_BY)
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)

        report = self.report(studio)

        resolved = rv.resolve_receipt_set(
            studio.receipts(), RUN_UID, studio.sha,
            required=(), excluded=("external-test",))
        expected = rv.disclosure_lines(resolved)
        self.assertTrue(expected, "the fixture disclosed nothing to compare")
        for line in expected:
            self.assertIn(line, report,
                          "the report's wording drifted from disclosure_lines")

        self.assertIn("NOT APPLICABLE", report)
        self.assertIn("EXCUSED, NOT VERIFIED", report)
        self.assertIn("not-applicable", report,
                      "the policy-excluded node still renders as unverified")
        self.assertIn("Not applicable (claim policy): 1", report)

        #: The report is written to disk by the real renderer; read it back.
        on_disk = (studio.run_dir / "completion-report.md").read_text(encoding="utf-8")
        self.assertEqual(on_disk, report)

    def test_a_run_with_nothing_skipped_renders_no_disclosure_section(self):
        """The additive half: a release that skipped nothing gets the report it
        always got."""
        studio = self.studio("[patch]")
        report = self.report(studio)
        self.assertNotIn("Instrument Disclosures", report)
        self.assertNotIn("Not applicable (claim policy)", report)

    def test_a_policy_row_for_superseded_bytes_is_not_this_releases_evidence(self):
        """The report reads the receipts that bind the bytes ABOUT TO SHIP.

        §1's supported response to changed source is `candidate_invalidated` +
        `candidate_built`, so a journal legitimately accumulates receipts for
        retired bytes. The renderer read them as current: measured on the
        working tree, a NOT APPLICABLE row for candidate A turned a run
        shipping candidate B from FAIL into PASS — "Not applicable (claim
        policy): 1", "Unverified: 0", "Overall: PASS" — while
        `resolve_receipt_set` on the same evidence refused outright ("whatever
        that instrument approved, it is not this artefact").

        The positive control comes FIRST, so a filter that simply drops
        everything fails here rather than passing the interesting half.
        """
        studio = self.studio("[patch]")
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)
        for instrument in ("full-validator", "release-harness", "cold-walk"):
            studio.plant_receipt(instrument, "pass", ts="2026-09-12T02:00:00Z")
            studio.append_raw({"event": "verification_receipt",
                               "ts": "2026-09-12T02:00:00Z", "actor": ACTOR,
                               "step": NODE[instrument], "schema_version": 2,
                               "trace_id": RUN_UID,
                               "data": {"verdict": "pass", "per_criterion": [],
                                        "rubric_scores": {
                                            "exit_criteria_coverage": 1.0}}})

        live = self.report(studio)
        self.assertIn("Not applicable (claim policy): 1", live,
                      "positive control: the row DOES bind the live bytes")
        self.assertIn("- Overall: PASS", live)

        #: §1's supported path: these bytes are retired and different bytes
        #: are built. Every receipt above still names candidate A.
        old_sha = studio.sha
        new_sha = studio.rebuild_candidate(b"F1 S4 policy-skip proof bytes REBUILT")
        self.assertNotEqual(new_sha, old_sha, "the rebuild must change the bytes")

        report = self.report(studio)
        self.assertNotIn("Not applicable (claim policy)", report,
                         "an exclusion for retired bytes was counted as this "
                         "release's evidence")
        self.assertNotIn("NOT APPLICABLE", report)
        #: The three instruments that really passed are still passing; what
        #: changed is that the excluded one is a hole again, which is what
        #: turns the run's verdict back over.
        self.assertIn("- Passed: 3", report)
        self.assertIn("- Unverified: 1", report)
        self.assertIn("- Overall: FAIL", report)

    def test_an_excusal_for_superseded_bytes_is_not_disclosed(self):
        """The half of the same defect that does not move the count.

        An excusal bound to retired bytes already counts Unverified and already
        reads FAIL, so no verdict flips — what it emits is a FALSE DISCLOSURE,
        a loud "⚠ EXCUSED, NOT VERIFIED: … did not run against <A>" about bytes
        nobody is shipping. A fix that only guarded the policy branch would
        leave this red.
        """
        studio = self.studio("[patch]")
        studio.plant_receipt("release-harness", "skipped",
                             ts="2026-09-12T01:00:00Z", authorized_by=LOCKED_BY)
        old_sha = studio.sha
        self.assertIn("EXCUSED, NOT VERIFIED", self.report(studio),
                      "positive control: the excusal IS disclosed while its "
                      "bytes are the live ones")

        studio.rebuild_candidate(b"F1 S4 policy-skip proof bytes REBUILT")
        report = self.report(studio)
        self.assertNotIn("EXCUSED, NOT VERIFIED", report)
        self.assertNotIn(old_sha[:12], report,
                         "the report still names the retired candidate")
        self.assertNotIn("Instrument Disclosures", report)

    def test_a_receipt_whose_envelope_names_another_node_marks_nothing(self):
        """The report keys instruments the way the substrate does.

        `release_verify` resolves instrument identity from the payload's own
        `instrument` everywhere — `INSTRUMENT_NODES`, `instrument_for_node`, the
        instrument-scoped filter in the resolver. This renderer keyed on the
        event ENVELOPE's `step`, a second convention, so a row whose envelope
        pointed at an unrelated declared node marked THAT node not-applicable:
        measured, the unrelated step printed "not-applicable / skipped (claim
        policy)" and was counted.

        Today's single writer derives both fields from one step_uid, so only a
        hand-appended or future second writer can produce the disagreement —
        which is exactly why the report should not depend on them agreeing.
        """
        studio = self.studio("[patch]")
        self.assertEqual(self.cli(studio, "apply-policy-skip", "external-test")[0], 0)
        row = studio.receipts("external-test")[0]
        stray = NODE["cold-walk"]
        self.assertNotEqual(stray, NODE["external-test"])
        studio.append_raw({"event": rv.RECEIPT_KIND, "ts": "2026-09-12T05:00:00Z",
                           "actor": ACTOR, "step": stray, "schema_version": 2,
                           "trace_id": RUN_UID, "data": dict(row)})

        report = self.report(studio)
        self.assertIn(f"### — {NODE['external-test']} — not-applicable", report,
                      "positive control: the row's own node is still marked")
        self.assertNotIn(f"### — {stray} — not-applicable", report,
                         "an unrelated declared node was marked not-applicable "
                         "because a receipt's envelope pointed at it")
        self.assertIn("Not applicable (claim policy): 1", report)

    # -- the subcommand is really on the CLI --------------------------------

    def test_apply_policy_skip_is_a_real_subcommand_of_this_tool(self):
        studio = self.studio("[patch]")
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            with self.assertRaises(SystemExit):
                studio.engine.build_parser().parse_args(["--help"])
        self.assertIn("apply-policy-skip", buf.getvalue(),
                      "the subcommand is not reachable from --help")
        code, out, err = self.cli(studio, "apply-policy-skip")
        self.assertEqual(code, 2,
                         "the subparser must require the instrument argument")


class _StandaloneReceiptParityWriter(ReceiptParityWriterCases, unittest.TestCase):
    """Runs the mixin on its own. Under AC2's command the same cases run inside
    `test_release_claims_f1.py`'s `ReceiptParity`."""


if __name__ == "__main__":
    unittest.main(verbosity=2)
