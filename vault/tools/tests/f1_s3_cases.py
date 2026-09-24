#!/usr/bin/env python3
"""F1 S3 (f01534a55e2b §1) — claims become a declarable, shape-validated, locked fact.

`ClaimSelectionLockCases` is a MIXIN, not a TestCase. It is mixed into
`test_release_claims_f1.py`'s `ClaimSelection` class so AC1's declared command

    python3 -B vault/tools/tests/test_release_claims_f1.py ClaimSelection -v

runs these cases beside the selector's own. It is also runnable on its own:

    python3 -B vault/tools/tests/f1_s3_cases.py

which builds the concrete TestCase under the `__main__` guard at the bottom, so
importing this module never exposes a second collectable TestCase to whatever
suite it is wired into.

WHAT EVERY CASE HERE DRIVES. S2 proved the selector is correct as a function.
These prove the SUBSTRATE: that a release owner's declaration is refused at
check-in when it is malformed, refused at `--check` before a uid is consumed,
and — when it is good — evaluated once and written into the locked run, the
release entry and the plan's own §Ship Gates, where the next reader will find
it. Every case calls a production entry point and reads the world back from
disk; none asserts on a value it computed itself and handed to the thing under
test.

No `setUp`/`tearDown` is defined on purpose. A mixin that defines them takes
over the host class's, and `ClaimSelection` is free to grow its own later; each
case here builds what it needs and registers its own `addCleanup`.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[3]
TOOLS = STUDIO_ROOT / "vault" / "tools"
TESTS = Path(__file__).resolve().parent
for _path in (str(TOOLS), str(TESTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from lib import release_capsule_contract as rcc  # noqa: E402
from lib import release_qualification as rq  # noqa: E402
from lib import release_verify as rv  # noqa: E402
from lib import lock_transaction as lt  # noqa: E402

#: The real journals §3 qualifies on. Copied, never read in place.
PIPELINE_RUNS = STUDIO_ROOT / "vault" / "pipeline-runs"
V195_RUN_DIR = PIPELINE_RUNS / "release-pipeline-f015af4a6a0a-2026-09-05"
V196_RUN_DIR = PIPELINE_RUNS / "release-pipeline-f0159c8504a2-2026-09-08"
V195_EVIDENCE = ("f015fe026fe7", "f0152fdb44ff", "f015ab052267")
V196_EVIDENCE = ("f015cdc5b43e",)

TESTED_SHA = "a1b2c3d4" * 5  # 40 hex, the shape a dev-close receipt records


def _load_tool(module_name: str, filename: str):
    """Import a dash-named production tool so these cases drive the real one."""
    spec = importlib.util.spec_from_file_location(module_name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


RL = _load_tool("f1_s3_release_lock", "tropo-lock-release-plan.py")


def _copied_evidence_class():
    """`test_release_claims_f1.CopiedEvidence`, however this module was loaded.

    Resolved LAZILY and from `__main__` first, because Talos wires this mixin
    into that same file: a module-level `from test_release_claims_f1 import …`
    would be a circular import when that file is the one importing this one.
    Under AC1's command that file IS `__main__` and already holds the fixture,
    so the first branch is the normal path and the second is for a standalone or
    third-party runner.
    """
    main = sys.modules.get("__main__")
    fixture = getattr(main, "CopiedEvidence", None)
    if fixture is not None:
        return fixture
    import test_release_claims_f1  # noqa: PLC0415

    return test_release_claims_f1.CopiedEvidence


def _frontmatter(path: Path) -> dict:
    """Read one governed record's frontmatter off disk, as a reader would."""
    from lib import fast_yaml  # noqa: PLC0415

    text = Path(path).read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.index("\n---", 3)
    return fast_yaml.safe_load(text[4:end]) or {}


def _entry(uid: str, **fields) -> str:
    lines = [f"{key}: {value}" for key, value in fields.items()]
    return "---\n" + f"uid: {uid}\n" + "\n".join(lines) + "\n---\n\n# " + uid + "\n"


class ClaimSelectionLockCases:
    """F1 §1 on substrate: declared, shape-validated, refused early, locked once."""

    # ------------------------------------------------------------------ world

    def _scratch(self, prefix: str) -> Path:
        root = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        return root

    def _plan_vault(self, plan_uid: str, **fields) -> Path:
        """A vault holding ONE release-plan plus the index check-one reads.

        Built for `run_all_release_plan_checks`, which is the function
        `tropo-check-one.py` dispatches for `type: release-plan` — so a case
        that drives it drives the check-in enforcement point itself, not a
        helper beside it.
        """
        root = self._scratch("f1-s3-plan-")
        files = root / "vault" / "files"
        files.mkdir(parents=True)
        base = {"type": "release-plan", "status": "design", "state": "active",
                "release_version": "1.97.0"}
        base.update(fields)
        (files / f"{plan_uid}.md").write_text(_entry(plan_uid, **base),
                                              encoding="utf-8")
        (root / "vault" / "00-index.jsonl").write_text(
            json.dumps({"uid": plan_uid, "type": "release-plan",
                        "path": f"vault/files/{plan_uid}.md"}) + "\n",
            encoding="utf-8")
        return root

    def _findings(self, plan_uid: str, **fields) -> list:
        findings, checked, _count = rcc.run_all_release_plan_checks(
            self._plan_vault(plan_uid, **fields))
        self.assertEqual(checked, 1, "the fixture plan was not even reached")
        return findings

    # -------------------------------------------------------- the lock studio

    #: The activation/root/spec chain each member run belongs to, so the
    #: canonical dev-close receipts bind a real identity rather than a bare SHA.
    CHAIN = {
        "0bb00001": ("5ec00001", "ac700001", "a0000001"),
        "0bb00002": ("5ec00002", "ac700002", "a0000002"),
    }

    PLAN_BODY = (
        "\n# plan\n\n## Thesis\nOne claim-tiered release.\n\n"
        "## Ship Gates\n\nDefinition of Done: the declared checks pass.\n\n"
        "## Out of Scope\nNothing.\n"
    )

    def _lock_studio(self, plan_uid: str = "b1a00001", **plan_fields):
        """A throwaway studio the REAL `lock_release_plan` can fire in.

        The same shape `test_release_plan_lock_end_to_end.py` builds — genesis
        manifest, release-pipeline root, two done members with canonical close
        receipts, a plan carrying every lock-time field — because the lock
        refuses on any of them and a case about claims must not be passing or
        failing for one of those reasons.
        """
        root = self._scratch("f1-s3-lock-")
        files = root / "vault" / "files"
        runs = root / "vault" / "pipeline-runs"
        files.mkdir(parents=True)
        runs.mkdir(parents=True)

        original = (lt.LOCK_JOURNAL_DIR, lt.WORKSPACE_LOCK_PATH, lt.VAULT_ROOT)

        def _restore():
            lt.LOCK_JOURNAL_DIR, lt.WORKSPACE_LOCK_PATH, lt.VAULT_ROOT = original

        self.addCleanup(_restore)
        lt.LOCK_JOURNAL_DIR = root / "journal"
        lt.WORKSPACE_LOCK_PATH = root / "journal" / "ignition.lock"
        lt.VAULT_ROOT = root

        # Stage B (3d430852): composite mints read the studio-identity manifest.
        genesis = _load_tool(f"f1_s3_genesis_{id(root):x}", "tropo-mint-id.py")
        genesis.mint_studio_identity(root=root, minted_by="fixture-genesis")

        def write(uid: str, text: str) -> None:
            (files / f"{uid}.md").write_text(text, encoding="utf-8")

        for n, ev in ((1, "e0000001"), (2, "e0000002")):
            write(ev, _entry(ev, type="completion-report",
                             title=f"evidence {n}", status="done"))
        for root_uid, act in (("a0000001", "ac700001"), ("a0000002", "ac700002")):
            write(root_uid, _entry(root_uid, type="project", title="activation root",
                                   status="active", activation_uid=f"'{act}'"))
        write("0ef00001", _entry("0ef00001", type="completion-report", title="report one"))
        write("0ef00002", _entry("0ef00002", type="completion-report", title="report two"))
        # This constructor is independent of the end-to-end lock fixture.
        # Adopted work-chain/1 requires real governed context in this Studio too.
        write("b1ef0001", _entry("b1ef0001", type="design-brief",
                                 title="claims fixture cycle brief", status="locked"))

        write(RL.RELEASE_PIPELINE_UID, _entry(
            RL.RELEASE_PIPELINE_UID, type="pipeline", title="release-pipeline",
            status="active", version="1.0.0", children="\n  - 57e90001"))
        write("57e90001", _entry("57e90001", type="pipeline", subtype="workflow-node",
                                 title="assemble", status="active"))

        for n, (spec, act, run, rep, ev) in enumerate([
            ("5ec00001", "ac700001", "0bb00001", "0ef00001", "e0000001"),
            ("5ec00002", "ac700002", "0bb00002", "0ef00002", "e0000002"),
        ], start=1):
            write(spec, "---\n" + "\n".join([
                f"uid: {spec}", "type: dev-spec", f"title: spec {n}", "status: done",
                f"dev_spec_activation_uid: '{act}'",
                f"completion_report_uid: '{rep}'",
                "references_cycle_brief: b1ef0001",
                "implementation_brief_uids:", "  - b1ef0001",
                "acceptance_evidence:", f"  - {ev}",
            ]) + "\n---\n\n# spec\n")
            write(act, _entry(act, type="activation", title=f"act {n}", status="done"))
            write(run, "---\n" + "\n".join([
                f"uid: {run}", "type: pipeline-run", f"title: run {n}",
                "status: done", f"activation: '{act}'",
                f"run_folder: 'vault/pipeline-runs/dev-run-{run}'",
            ]) + "\n---\n\n# run\n")
            spec_uid, activation_uid, root_uid = self.CHAIN[run]
            folder = runs / f"dev-run-{run}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "events.jsonl").write_text(json.dumps({
                "event": "dev_closed", "trace_id": activation_uid,
                "data": {
                    "receipt_kind": "canonical-dev-close",
                    "tested_sha": TESTED_SHA, "tested_commit_sha": TESTED_SHA,
                    "dev_spec_uid": spec_uid, "activation_uid": activation_uid,
                    "pipeline_run_uid": run, "activation_root_uid": root_uid,
                    "journal": f".tropo-studio/pipeline-close/{activation_uid}.json",
                    "verdict": "complete", "closed": ["run", "activation", "root"],
                },
            }) + "\n", encoding="utf-8")

        lines = [
            f"uid: {plan_uid}", "type: release-plan", "title: test release plan",
            "status: specify", "state: active", "release_version: 9.9.9",
            "capsule_version: '1.10'",
            "capabilities_touched:", "  - cap00001",
            "kernel_substrate_touched:", "  - vault/tools/tropo-publish-release.py",
            "foundation:", "  - fnd00001",
            "ratchet_targets:", "  mike_gestures_max: 3",
            "hub_summaries:", "  8dd772a0: test hub summary",
            "dev_spec_uids:", "  - 5ec00001", "  - 5ec00002",
        ]
        for key, value in plan_fields.items():
            # Replace, never append beside: a second copy of a key is what
            # `_refuse_duplicate_keys` exists to refuse, and a fixture that
            # produced one would be testing that refusal by accident.
            lines = [line for line in lines if not line.startswith(f"{key}:")]
            if value is None:
                continue
            if isinstance(value, list):
                lines.append(f"{key}:")
                lines.extend(f"  - {item}" for item in value)
            else:
                lines.append(f"{key}: {value}")
        write(plan_uid, "---\n" + "\n".join(lines) + "\n---\n" + self.PLAN_BODY)
        return root, files, runs

    def _fingerprint(self, root: Path) -> dict:
        """Studio substrate only; the journal dir is machine-local recovery state."""
        out = {}
        for path in sorted(Path(root).rglob("*")):
            if path.is_file() and "journal" not in path.relative_to(root).parts:
                out[str(path.relative_to(root))] = hashlib.sha256(
                    path.read_bytes()).hexdigest()
        return out

    def _locked_world(self, **plan_fields):
        """Fire the real lock and hand back the plan, run and entry FROM DISK."""
        root, files, runs = self._lock_studio(**plan_fields)
        code, message = RL.lock_release_plan("b1a00001", "talos", files, runs)
        self.assertEqual(code, 0, message)
        plan = _frontmatter(files / "b1a00001.md")
        run = _frontmatter(files / f"{plan['release_pipeline_run_uid']}.md")
        entry = _frontmatter(files / f"{plan['release_entry_uid']}.md")
        return root, files, plan, run, entry

    # ================================================================== check-one
    # Through `run_all_release_plan_checks`, the family `tropo-check-one.py`
    # dispatches for a release-plan. Ruling 4's three strengths, one case each.

    def test_a_malformed_claim_declaration_refuses_at_status_design(self):
        findings = self._findings("c4470101", release_claims="patch")
        self.assertTrue(findings, "a bare string release_claims validated at design")
        self.assertIn("must be a list", " ".join(findings))

    def test_an_absent_claim_declaration_is_legal_before_the_lock(self):
        self.assertEqual(
            self._findings("c4470102", capsule_version="'1.10'"), [],
            "ruling 4: incomplete design may omit the field")

    def test_a_locked_f1_era_plan_with_no_claims_is_refused(self):
        findings = self._findings(
            "c4470103", status="locked", capsule_version="'1.10'",
            locked_by="mike", locked_at="'2026-09-12'",
            dev_spec_uids="\n  - 5ec00001", fan_in_manifest_ref="x.json",
            fan_in_digest="d" * 64, release_activation_uid="ac700001",
            release_pipeline_run_uid="0bb00001")
        self.assertTrue(findings, "an F1-era locked plan declared nothing and passed")
        self.assertIn("declares no release_claims", " ".join(findings))

    def test_an_untouched_template_marker_never_passes_as_a_choice(self):
        marker = ("\n  - \"<!-- REQUIRED: choose this release's claims — patch | "
                  "first-minute | machinery -->\"")
        findings = self._findings("c4470104", release_claims=marker)
        self.assertTrue(findings, "§1's required-choice marker passed as a choice")
        self.assertIn("marker", " ".join(findings))

    def test_the_shipped_template_marker_is_the_one_that_is_refused(self):
        """Not a marker shaped like the template's — the template's own bytes.

        A case that invents its own marker text proves the checker refuses that
        text. This reads the companion the capsule byte-binds, so an editor who
        softens the template into something that passes turns this red.
        """
        template = (STUDIO_ROOT / "vault" / "capsules" / "templates"
                    / "release-plan.template.md")
        plan = dict(_frontmatter(template), uid="tmpl", type="release-plan")
        problems = rcc.check_plan_claims(plan)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(all("marker" in problem for problem in problems), problems)

    def test_patch_never_composes_with_a_claim_that_adds_verification(self):
        findings = self._findings("c4470105",
                                  release_claims="\n  - patch\n  - machinery")
        self.assertTrue(findings, "[patch, machinery] validated")
        self.assertIn("Patch IS the baseline", " ".join(findings))

    def test_a_repeated_claim_is_invalid_shape_not_a_silent_dedupe(self):
        findings = self._findings("c4470106",
                                  release_claims="\n  - machinery\n  - machinery")
        self.assertTrue(findings, "[machinery, machinery] was silently de-duplicated")
        self.assertIn("repeats machinery", " ".join(findings))

    def test_an_unknown_rehearsal_return_mode_is_refused(self):
        findings = self._findings("c4470107", release_claims="\n  - patch",
                                  rehearsal_return_mode="someday")
        self.assertTrue(findings, "an invented return mode validated")
        self.assertIn("rehearsal_return_mode", " ".join(findings))

    def test_a_pre_f1_locked_plan_with_no_claims_stays_historical(self):
        """The boundary's other side, and §1's promise about old plans.

        Same locked plan as `test_a_locked_f1_era_plan_with_no_claims_is_refused`
        with ONE field different — the capsule version it was authored against.
        """
        plan_fields = dict(
            status="locked", locked_by="mike", locked_at="'2026-09-12'",
            dev_spec_uids="\n  - 5ec00001", fan_in_manifest_ref="x.json",
            fan_in_digest="d" * 64, release_activation_uid="ac700001",
            release_pipeline_run_uid="0bb00001")
        self.assertEqual(
            self._findings("c4470108", capsule_version="'1.9'", **plan_fields), [],
            "§1: existing plans without the field retain the fixed historical set")
        selection = rv.resolve_selection(plan={"release_version": "1.97.0"})
        self.assertTrue(selection.historical)
        self.assertEqual(set(selection.selected), set(rv.INSTRUMENTS))

    def test_the_inherited_2_5_stamp_on_a_locked_plan_stays_historical(self):
        """`capsule_version` is two number lines, and `>=` alone inverts on the older one.

        The twin of the 1.9 case above with ONE field different: the inherited
        pre-companion stamp that every release-plan authored before 2026-09-10
        carries. An open-ended `>= (1, 10)` reads '2.5' as NEWER than the F1 era
        and refuses the oldest records in the vault — the corpus the v1.10
        amendment note's ADDITIVE gating and ruling 4 both promise not to touch.
        """
        plan_fields = dict(
            status="locked", locked_by="mike", locked_at="'2026-09-12'",
            dev_spec_uids="\n  - 5ec00001", fan_in_manifest_ref="x.json",
            fan_in_digest="d" * 64, release_activation_uid="ac700001",
            release_pipeline_run_uid="0bb00001")
        self.assertEqual(
            self._findings("c4470109", capsule_version="'2.5'", **plan_fields), [],
            "the inherited 2.5 stamp predates the capsule's own 1.x line")

    def test_the_era_is_a_closed_window_not_an_open_floor(self):
        """The rule itself, stated where a reader can see it go red.

        Mutating the ceiling back to an open floor is the whole defect, so this
        asserts both sides of the window rather than one point inside it.
        """
        era = rcc.CLAIMS_CAPSULE_ERA
        self.assertLess(era, rcc.CLAIMS_CAPSULE_ERA_CEILING,
                        "the window must be non-empty or nothing is ever F1-era")
        inside = {"uid": "w1", "capsule_version": "1.10"}
        below = {"uid": "w2", "capsule_version": "1.9"}
        above = {"uid": "w3", "capsule_version": "2.5"}
        self.assertTrue(rcc._claims_required_at_lock(inside))
        self.assertFalse(rcc._claims_required_at_lock(below))
        self.assertFalse(
            rcc._claims_required_at_lock(above),
            "'2.5' is the inherited stamp, not a version above the F1 era")

    def test_an_unquoted_two_part_capsule_version_refuses_instead_of_escaping(self):
        """YAML turns an unquoted `1.10` into the float 1.1 — below the era.

        The trailing digit is gone before any reader sees it, so the plan
        silently escapes the very requirement it was authored under. A present
        malformed value refuses at EVERY status, like a malformed
        release_claims, so this is caught nearest the typing and is not gated
        on the lock.
        """
        problems = rcc.check_plan_claims({"uid": "f100", "capsule_version": 1.1})
        self.assertTrue(problems, "a float capsule_version must refuse, not pass")
        joined = " ".join(problems)
        self.assertIn("capsule_version", joined)
        self.assertIn("float", joined)
        self.assertIn("'1.10'", joined, "the message must show the cure, quoted")
        self.assertEqual(
            rcc.check_plan_claims({"uid": "f101", "capsule_version": "1.9"}), [],
            "a well-formed string below the era still passes untouched")

    def _locked_plan(self, **over):
        """A locked, fan-in-era-complete plan dict naming run 0bb00001."""
        plan = dict(
            uid="c4470110", type="release-plan", status="locked",
            locked_by="mike", locked_at="2026-09-12",
            capsule_version="1.10", release_version="1.97.0",
            dev_spec_uids=["5ec00001"], fan_in_manifest_ref="x.json",
            fan_in_digest="d" * 64, release_activation_uid="ac700001",
            release_pipeline_run_uid="0bb00001",
            release_claims=["machinery"], rehearsal_return_mode="fresh-context")
        plan.update(over)
        return plan

    def test_a_locked_plans_declaration_cannot_move_after_the_ignition(self):
        """§1 / ruling 3 — the plan is pinned to the run its own lock wrote.

        Before this, the run snapshot was immutable and the plan was not, so a
        completed release could be re-tiered from four instruments to one by
        editing ordinary frontmatter. Two records answered "what does this
        release owe" and only one was bound to the ignition's answer.
        """
        run = {"uid": "0bb00001", "type": "pipeline-run",
               "release_claims": ["machinery"],
               "rehearsal_return_mode": "fresh-context"}
        agreeing = self._locked_plan()
        self.assertEqual(
            rcc.check_locked_plan_run_agreement(agreeing, lambda uid: run), [],
            "a plan that still matches its run is silent")

        edited = self._locked_plan(release_claims=["patch"])
        problems = rcc.check_locked_plan_run_agreement(edited, lambda uid: run)
        self.assertTrue(problems, "re-tiering a locked plan must refuse")
        joined = " ".join(problems)
        self.assertIn("0bb00001", joined, "name the run that disagrees")
        self.assertIn("patch", joined)
        self.assertIn("machinery", joined)

        moved = self._locked_plan(rehearsal_return_mode="late-reply")
        self.assertTrue(
            rcc.check_locked_plan_run_agreement(moved, lambda uid: run),
            "the return mode is part of the frozen declaration too")

    def test_a_forged_run_no_longer_verifies_clean_against_its_plan(self):
        """S3-3's attack: the digest is a self-checksum, so recompute it.

        `policy_binding_digest` hashes three fields OF THE RUN, so an editor
        who downgrades the run's claims and recomputes it leaves one internally
        consistent record and both run-side readers pass. What they cannot
        forge in the same gesture is the SECOND record: the plan the lock wrote
        from still declares what the ignition evaluated.

        This raises the bar from "edit one field, recompute one digest" to
        "edit two governed records consistently". It is not a proof of
        non-forgery and is not claimed as one — it is a second independent
        witness where there was one self-witness.
        """
        forged_run = {"uid": "0bb00001", "type": "pipeline-run",
                      "release_claims": ["patch"],
                      "rehearsal_return_mode": "fresh-context"}
        plan = self._locked_plan(release_claims=["machinery"])
        problems = rcc.check_locked_plan_run_agreement(plan, lambda uid: forged_run)
        self.assertTrue(problems, "a downgraded run must not verify clean")
        self.assertIn("patch", " ".join(problems))

    def test_the_pin_compares_the_declaration_and_never_the_evaluation(self):
        """The S3-4 false-accusation shape, refused on purpose.

        selected_instruments and first_run move legitimately as the ledger
        qualifies contracts. Holding them byte-equal across time would accuse
        every untouched record of tampering, so the pin reads only the
        owner's frozen CHOICE.
        """
        run = {"uid": "0bb00001", "type": "pipeline-run",
               "release_claims": ["machinery"],
               "rehearsal_return_mode": "fresh-context",
               "selected_instruments": ["full-validator", "release-harness"],
               "first_run": True}
        plan = self._locked_plan(selected_instruments=["full-validator"],
                                 first_run=False)
        self.assertEqual(
            rcc.check_locked_plan_run_agreement(plan, lambda uid: run), [],
            "a differing EVALUATION is not a moved declaration")

    def test_the_pin_is_silent_where_it_cannot_answer(self):
        """Unlocked, no run named, unresolvable, or no resolver injected.

        Each of these is another reader's subject. A check that answers a
        question it was not given is how a gate starts reporting confident
        wrong verdicts (S3-4).
        """
        run = {"uid": "0bb00001", "type": "pipeline-run",
               "release_claims": ["patch"]}
        unlocked = self._locked_plan(status="design")
        unlocked.pop("locked_by"); unlocked.pop("locked_at")
        self.assertEqual(rcc.check_locked_plan_run_agreement(unlocked, lambda u: run), [])
        self.assertEqual(
            rcc.check_locked_plan_run_agreement(self._locked_plan(), None), [],
            "no resolver means the caller did not ask this question")
        self.assertEqual(
            rcc.check_locked_plan_run_agreement(
                self._locked_plan(release_pipeline_run_uid=""), lambda u: run), [])
        self.assertEqual(
            rcc.check_locked_plan_run_agreement(self._locked_plan(), lambda u: None), [],
            "an unresolvable run is check_run_policy_binding's subject")

    def test_one_reader_answers_what_a_record_declares(self):
        """`declared_policy` is the single interpreter both selections use.

        The two selection heads were byte-identical before this; a comparison
        between a plan and its run needs one reading, not two that can drift.
        """
        plan = {"release_claims": ["machinery"], "rehearsal_return_mode": "late-reply"}
        run = {"release_claims": ["machinery"], "rehearsal_return_mode": "late-reply"}
        self.assertEqual(rv.declared_policy(plan), rv.declared_policy(run))
        self.assertEqual(
            rv.declared_policy({})[0], None,
            "absent is 'predates claims', never an empty declaration")
        self.assertEqual(rv.declared_policy({})[1], rv.DEFAULT_RETURN_MODE)
        with self.assertRaises(rv.VerifyRefusal):
            rv.declared_policy(["not", "a", "mapping"])

    # ==================================================================== --check

    def test_the_check_flag_names_a_claim_refusal_as_a_precondition(self):
        root, files, runs = self._lock_studio(
            release_claims=["patch", "machinery"])
        problems = RL.check_release_lock("b1a00001", "talos", files, runs)
        self.assertTrue(any("Patch IS the baseline" in problem
                            for problem in problems), problems)

    def test_the_check_flag_writes_nothing_while_naming_the_refusal(self):
        root, files, runs = self._lock_studio(release_claims=["patch", "machinery"])
        before = self._fingerprint(root)
        problems = RL.check_release_lock("b1a00001", "talos", files, runs)
        self.assertTrue(problems)
        self.assertEqual(self._fingerprint(root), before,
                         "--check consumed a uid or wrote substrate")

    def test_the_check_flag_passes_a_plan_that_declares_its_claims(self):
        root, files, runs = self._lock_studio(release_claims=["first-minute"])
        self.assertEqual(RL.check_release_lock("b1a00001", "talos", files, runs), [])

    def test_each_missing_graph_declaration_refuses_the_same_claims_fixture(self):
        root, files, runs = self._lock_studio(release_claims=["first-minute"])
        self.assertEqual(RL.check_release_lock("b1a00001", "talos", files, runs), [])
        path = files / "5ec00001.md"
        original = path.read_text()
        for field, declaration in (("references_cycle_brief", "references_cycle_brief: b1ef0001\n"),
                                   ("implementation_brief_uids", "implementation_brief_uids:\n  - b1ef0001\n")):
            with self.subTest(field=field):
                self.assertEqual(original.count(declaration), 1)
                path.write_text(original.replace(declaration, ""))
                try:
                    problems = RL.check_release_lock("b1a00001", "talos", files, runs)
                    self.assertTrue(any("work-chain/1" in p and field in p and "missing" in p
                                        for p in problems), problems)
                finally:
                    path.write_text(original)

    # ================================================== the real lock transaction

    def test_the_locked_run_carries_every_snapshot_key_on_disk(self):
        _root, _files, plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        for key in rv.RUN_SNAPSHOT_KEYS:
            self.assertIn(key, run, f"the locked run records no {key}")
        self.assertEqual(run[rv.RUN_CLAIMS_KEY], ["first-minute"])
        self.assertEqual(run[rv.RUN_POLICY_VERSION_KEY], rv.CLAIM_POLICY_VERSION)
        self.assertIn("external-test", run[rv.RUN_SELECTED_INSTRUMENTS_KEY])
        self.assertIn("full-validator", run[rv.RUN_SELECTED_INSTRUMENTS_KEY])
        self.assertEqual(plan["status"], "locked")

    def test_the_locked_run_binds_the_policy_and_its_digest(self):
        _root, _files, _plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        binding = run[rcc.RUN_POLICY_BINDING_KEY]
        for key in rv.POLICY_BINDING_KEYS:
            self.assertIn(key, binding, f"the bound policy records no {key}")
        self.assertEqual(
            run[rcc.RUN_POLICY_BINDING_DIGEST_KEY],
            rcc.policy_binding_digest(run["declaration_digest"], binding,
                                      run["release_plan_uid"]))
        self.assertEqual(rcc.check_run_policy_binding(run), [])

    def test_the_first_run_rule_upgrades_the_locked_effective_return_mode(self):
        """Declared fresh-context, effective calendar, because §3 says so.

        The lock's ledger is the real one and it finds the three-agent contract
        unqualified in this empty studio, so §1's first-run rule fires and the
        run records BOTH modes — which is the whole reason §1 binds both.
        """
        _root, _files, _plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        self.assertEqual(run[rv.RUN_RETURN_MODE_KEY], rv.DEFAULT_RETURN_MODE)
        self.assertEqual(run[rv.RUN_EFFECTIVE_RETURN_MODE_KEY], "calendar")
        self.assertTrue(run[rcc.RUN_POLICY_BINDING_KEY]["first_run"])
        self.assertIn("release-harness", run[rv.RUN_SELECTED_INSTRUMENTS_KEY],
                      "an unqualified contract was excluded by the claims")

    def test_the_locked_run_records_the_qualification_it_evaluated_with(self):
        _root, _files, _plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        recorded = run[rcc.RUN_QUALIFICATION_KEY]
        self.assertEqual(sorted(recorded), sorted(rv.POLICY_EXCLUDABLE))
        for name, row in recorded.items():
            self.assertFalse(row["qualified"],
                             f"{name} qualified in a studio with no journals")
            self.assertEqual(row["contract_version"], rv.contract_version_for(name))

    def test_the_release_entry_projects_the_same_bound_policy(self):
        _root, _files, _plan, run, entry = self._locked_world(
            release_claims=["machinery"])
        for key in rv.RUN_SNAPSHOT_KEYS:
            self.assertEqual(entry.get(key), run.get(key),
                             f"the release entry and its run disagree about {key}")
        self.assertEqual(entry[rcc.RUN_POLICY_BINDING_KEY],
                         run[rcc.RUN_POLICY_BINDING_KEY])
        self.assertEqual(entry[rcc.RUN_POLICY_BINDING_DIGEST_KEY],
                         run[rcc.RUN_POLICY_BINDING_DIGEST_KEY])
        self.assertEqual(entry["release_pipeline_run_uid"], run["uid"])

    def test_an_untouched_release_entry_is_not_accused_of_tampering(self):
        """S3-4 — the only shipped reader gave a WRONG answer, not no answer.

        The entry is byte-legitimate: its digest equals the run's exactly. But
        `check_run_policy_binding` recomputes from declaration_digest +
        release_plan_uid, which the entry does not carry by design, so it
        produced a confident and specific tamper verdict against every
        untouched release entry in the vault.

        Two halves, and both are asserted here: the run reader now REFUSES the
        category error, and the projection reader answers it correctly.
        """
        _root, _files, _plan, run, entry = self._locked_world(
            release_claims=["machinery"])

        refusal = rcc.check_run_policy_binding(dict(entry, type="release"))
        self.assertTrue(refusal, "a release entry is not this reader's subject")
        self.assertIn("not a pipeline-run", " ".join(refusal))
        self.assertIn("check_release_entry_policy_binding", " ".join(refusal),
                      "a refusal must name the door that CAN answer")

        self.assertEqual(
            rcc.check_release_entry_policy_binding(entry, run), [],
            "an untouched entry verifies clean against the run it projects")

    def test_the_lock_refuses_to_commit_an_entry_that_misprojects_its_run(self):
        """The wiring, driven through the production entry point.

        The lock writes the run and the entry in one transaction and, until
        this, read back only the run. This plants a renderer defect — the
        entry declaring different claims from the run beside it — and requires
        that the real lock refuses AND that the studio is left unchanged. A
        predicate the lock does not actually call could not refuse anything,
        which is what this studio's caller gates exist to catch.
        """
        original = RL._render_release_entry
        planted = []

        def _divergent(*a, **kw):
            text = original(*a, **kw)
            #: Rendered as compact JSON by _claim_snapshot_lines, not as a YAML
            #: block list. Asserted below rather than assumed: a plant that
            #: silently fails to apply turns this into a test that cannot fail.
            before, after = '"machinery"', '"patch"'
            self.assertIn(before, text, "the plant must match the rendered form")
            planted.append(True)
            return text.replace(before, after)

        root, files, runs = self._lock_studio(release_claims=["machinery"])
        before = sorted(p.name for p in files.glob("*.md"))

        RL._render_release_entry = _divergent
        self.addCleanup(setattr, RL, "_render_release_entry", original)
        code, message = RL.lock_release_plan("b1a00001", "talos", files, runs)

        self.assertTrue(planted, "the renderer patch never ran")
        self.assertNotEqual(code, 0, "a misprojecting entry must refuse the lock")
        self.assertIn("does not project", message)
        self.assertIn("release_claims", message)
        self.assertIn("one release, two answers", message)
        self.assertEqual(
            sorted(p.name for p in files.glob("*.md")), before,
            "a refused lock writes nothing — the run is committed before the "
            "entry is rendered, so this proves the transaction unwinds")

    def test_a_plan_with_no_ship_gates_heading_locks_but_says_so(self):
        """S3-7 — the defect was the silence, not the non-refusal.

        The claim block simply did not appear and nothing said so, leaving an
        operator to find at ship time that the reasons they declared were never
        rendered where the next reader looks.

        It still does not REFUSE: the body is Check 13's subject (`## Ship
        Gates` carries a REQUIRED placeholder, so it is in
        template_leg.required_sections() and both tropo-validate.py and
        tropo-check-one.py enforce it). A second, differently-worded body gate
        inside the ignition is the thing warn-safe doctrine and this studio's
        second-reader rule both refuse.
        """
        import io
        import contextlib

        body = "# A plan\n\n## Thesis\n\nno ship gates section here\n"
        captured = io.StringIO()
        with contextlib.redirect_stderr(captured):
            out = RL._patch_plan_ship_gates(body, ["full-validator — because x"])
        self.assertEqual(out, body, "a body with no heading is left untouched")
        warning = captured.getvalue()
        self.assertIn("Ship Gates", warning)
        self.assertIn("[WARN]", warning)
        self.assertIn("Check 13", warning, "name the reader that DOES own this")

        with_heading = body + "\n## Ship Gates\n\nmine\n"
        quiet = io.StringIO()
        with contextlib.redirect_stderr(quiet):
            rendered = RL._patch_plan_ship_gates(
                with_heading, ["full-validator — because x"])
        self.assertIn("full-validator — because x", rendered)
        self.assertEqual(quiet.getvalue(), "", "a well-formed body warns about nothing")

    def test_a_hand_edited_release_entry_names_the_field_that_moved(self):
        """The capability the false accusation was hiding: real edits ARE caught."""
        _root, _files, _plan, run, entry = self._locked_world(
            release_claims=["machinery"])
        tampered = dict(entry)
        tampered[rv.RUN_SELECTED_INSTRUMENTS_KEY] = ["full-validator"]
        problems = rcc.check_release_entry_policy_binding(tampered, run)
        self.assertTrue(problems, "a real edit to the entry must be caught")
        self.assertIn(rv.RUN_SELECTED_INSTRUMENTS_KEY, " ".join(problems))

        mismatched = dict(entry, release_pipeline_run_uid="0bbdead1")
        self.assertTrue(
            rcc.check_release_entry_policy_binding(mismatched, run),
            "an entry checked against a run it does not name is refused")

    def test_the_projection_reader_delegates_every_authentication_judgement(self):
        """It must not become a second authenticator.

        A run its own canonical reader rejects must fail here too, in that
        reader's words — not in a second opinion this function invented.
        """
        _root, _files, _plan, run, entry = self._locked_world(
            release_claims=["machinery"])
        broken_run = dict(run)
        broken_run[rcc.RUN_POLICY_BINDING_DIGEST_KEY] = "0" * 12
        canonical = rcc.check_run_policy_binding(broken_run)
        self.assertTrue(canonical, "precondition: the run reader rejects this run")
        self.assertEqual(
            rcc.check_release_entry_policy_binding(entry, broken_run), canonical,
            "the projection reader returns the canonical reader's problems verbatim")

    def test_a_pre_f1_run_mapping_still_passes_the_type_guard(self):
        """The guard changes no existing answer.

        Gated on `type` being present: a pre-F1 run mapping with no type key
        passes through untouched, which is what §1's refusal to rewrite an old
        lock requires.
        """
        self.assertEqual(rcc.check_run_policy_binding({"uid": "x", "pipeline": "y"}), [])
        self.assertEqual(
            rcc.check_run_policy_binding({"uid": "x", "type": "pipeline-run"}), [])

    def test_the_lock_renders_the_claim_reasons_under_ship_gates(self):
        _root, files, _plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        text = (files / "b1a00001.md").read_text(encoding="utf-8")
        body = text.split("\n---", 2)[-1]
        self.assertIn("## Ship Gates", body)
        selection = rv.selection_for_run(run, qualified=())
        for line in rv.selection_summary_lines(selection):
            self.assertIn(line, body, "a rendered claim reason is missing")
        self.assertLess(body.index(RL.CLAIM_BLOCK_BEGIN),
                        body.index("Definition of Done"),
                        "the block did not land inside §Ship Gates")

    def test_rendering_the_ship_gates_block_again_changes_nothing(self):
        _root, files, _plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        text = (files / "b1a00001.md").read_text(encoding="utf-8")
        selection = rv.selection_for_run(run, qualified=())
        again = RL._patch_plan_ship_gates(text, rv.selection_summary_lines(selection))
        self.assertEqual(again, text, "a second render was not idempotent")
        self.assertEqual(again.count(RL.CLAIM_BLOCK_BEGIN), 1)

    def test_a_historical_plan_locks_and_its_run_records_null_claims(self):
        _root, _files, _plan, run, _entry = self._locked_world(
            capsule_version="'1.9'")
        self.assertIsNone(run[rv.RUN_CLAIMS_KEY],
                          "a pre-F1 lock recorded an empty list, not absence")
        self.assertTrue(run[rcc.RUN_POLICY_BINDING_KEY]["historical_fixed_set"])
        self.assertEqual(set(run[rv.RUN_SELECTED_INSTRUMENTS_KEY]), set(rv.INSTRUMENTS))
        self.assertEqual(rcc.check_run_policy_binding(run), [])
        self.assertTrue(rv.selection_for_run(run).historical)

    def test_a_refused_lock_leaves_the_studio_byte_for_byte_unchanged(self):
        for label, fields in (
            ("patch composed with machinery", {"release_claims": ["patch", "machinery"]}),
            ("a duplicate claim", {"release_claims": ["machinery", "machinery"]}),
            ("an unknown return mode", {"release_claims": ["patch"],
                                        "rehearsal_return_mode": "someday"}),
            ("no declaration at all on an F1-era plan", {}),
        ):
            with self.subTest(refusal=label):
                root, files, runs = self._lock_studio(**fields)
                before = self._fingerprint(root)
                code, message = RL.lock_release_plan("b1a00001", "talos", files, runs)
                self.assertEqual(code, 1, message)
                self.assertEqual(self._fingerprint(root), before,
                                 "a refused lock wrote substrate")
                plan = _frontmatter(files / "b1a00001.md")
                self.assertEqual(plan["status"], "specify")
                for key in ("release_activation_uid", "release_pipeline_run_uid",
                            "release_entry_uid"):
                    self.assertNotIn(key, plan, "a refused lock minted an identity")

    # =============================================== later qualification (ruling 3)

    def test_a_qualification_earned_after_the_lock_never_narrows_the_locked_set(self):
        """Ruling 3: "Later qualification must not silently downgrade an
        already locked run's required set or calendar requirement."

        Locked in a studio where nothing is qualified, so the run owes all four.
        Re-read with the ledger's answer as it would be AFTER AC9 qualifies every
        contract: the live policy would now select fewer, and the reader keeps
        the locked set, says it is pinned, and prints the difference.
        """
        _root, _files, _plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        at_lock = rv.selection_for_run(run, qualified=())
        self.assertEqual(set(at_lock.selected), set(rv.INSTRUMENTS))

        later = rv.selection_for_run(run, qualified=rv.POLICY_EXCLUDABLE)
        self.assertEqual(later.selected, at_lock.selected,
                         "a later qualification narrowed a locked run's set")
        self.assertEqual(list(run[rv.RUN_SELECTED_INSTRUMENTS_KEY]),
                         list(later.selected))
        self.assertTrue(later.snapshot_pinned, "the reader did not flag the pin")
        self.assertTrue(
            any("locked run snapshot" in line
                for line in rv.selection_summary_lines(later)),
            "the reader narrowed silently instead of reporting the difference")

        free = rv.select_instruments(["first-minute"], qualified=rv.POLICY_EXCLUDABLE)
        self.assertLess(len(free.selected), len(later.selected),
                        "the control is empty: the live policy selects the same set")

    # ============================================================= tamper evidence

    def test_a_hand_edited_selected_set_breaks_the_policy_binding_digest(self):
        _root, files, plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        path = files / f"{plan['release_pipeline_run_uid']}.md"
        text = path.read_text(encoding="utf-8")

        kept = [name for name in run[rv.RUN_SELECTED_INSTRUMENTS_KEY]
                if name != "cold-walk"]
        was, now = json.dumps(list(run[rv.RUN_SELECTED_INSTRUMENTS_KEY])), json.dumps(kept)
        self.assertEqual(text.count(was), 2,
                         "the selected set is not recorded in both the snapshot "
                         "key and the binding, so this tamper is not the careful one")
        # A CAREFUL hand edit: both copies moved together, so the projection
        # cross-check still agrees and only the digest can object.
        path.write_text(text.replace(was, now), encoding="utf-8")

        tampered = _frontmatter(path)
        self.assertEqual(tampered[rv.RUN_SELECTED_INSTRUMENTS_KEY], kept)
        problems = rcc.check_run_policy_binding(tampered)
        self.assertTrue(problems, "a hand-edited locked policy verified")
        self.assertIn(rcc.RUN_POLICY_BINDING_DIGEST_KEY, " ".join(problems))

    def test_an_edit_to_one_copy_alone_is_caught_by_the_projection(self):
        """The careless tamper, which the digest is not the only guard against."""
        _root, files, plan, run, _entry = self._locked_world(
            release_claims=["first-minute"])
        run_fm = dict(run)
        run_fm[rv.RUN_EFFECTIVE_RETURN_MODE_KEY] = rv.DEFAULT_RETURN_MODE
        problems = rcc.check_run_policy_binding(run_fm)
        self.assertTrue(problems)
        self.assertIn("two answers", " ".join(problems))

    # =========================================== §3's ledger on the real journals

    def _qualification_studio(self):
        """A studio holding real COPIES of the v1.95 and v1.96 release journals.

        Assembled through `test_release_claims_f1.CopiedEvidence`, so the copy
        discipline is the one that file already owns: nothing here reads or
        writes `vault/` in place.
        """
        fixture = _copied_evidence_class()
        root = self._scratch("f1-s3-ledger-")
        files = root / "vault" / "files"
        runs = root / "vault" / "pipeline-runs"
        files.mkdir(parents=True)
        runs.mkdir(parents=True)
        for source, uids in ((V195_RUN_DIR, V195_EVIDENCE),
                             (V196_RUN_DIR, V196_EVIDENCE)):
            copied = fixture(source, uids=uids)
            self.addCleanup(copied.destroy)
            folder = runs / source.name
            folder.mkdir()
            for item in sorted(copied.run_dir.iterdir()):
                shutil.copy2(item, folder / item.name)
            for item in sorted(copied.files.iterdir()):
                shutil.copy2(item, files / item.name)
        # The harness checker is loaded from the studio under test, so the copy
        # gets the production tool rather than a stand-in.
        tools = root / "vault" / "tools"
        tools.mkdir(parents=True)
        shutil.copy2(TOOLS / "tropo-check-harness-receipt.py",
                     tools / "tropo-check-harness-receipt.py")
        return root

    def test_the_real_journals_qualify_the_two_unchanged_contracts_only(self):
        qualified, reports = rq.current_qualification(self._qualification_studio())
        self.assertEqual(qualified, frozenset({"external-test", "cold-walk"}))
        self.assertNotIn("release-harness", qualified)
        self.assertEqual(sorted(reports), ["f0159c8504a2", "f015af4a6a0a"])
        harness = reports["f015af4a6a0a"]["release-harness"]
        self.assertFalse(harness.qualified)
        self.assertIn("contract", harness.reason)

    def test_the_ledgers_answer_keeps_the_harness_required_for_a_patch_release(self):
        """The interlock, driven end to end: §3's answer feeds §1's selector."""
        qualified, _reports = rq.current_qualification(self._qualification_studio())
        selection = rv.select_instruments(["patch"], qualified=qualified)
        self.assertIn("release-harness", selection.selected)
        self.assertIn("release-harness", selection.unqualified)
        self.assertEqual(set(selection.excluded), {"external-test", "cold-walk"})
        self.assertEqual(selection.effective_return_mode, "calendar")

    def test_the_lock_tells_the_operator_what_the_release_now_owes(self):
        """S3-10 — the success line said what was locked, never to what.

        The three claim fields were written into `plan.notes` so the
        transaction's consumers would report one evaluated policy; this line
        and the scope_locked event predate claims and were never revisited. The
        person who just fired the ignition had to go read the run to learn
        which instruments they had signed up for.
        """
        root, files, runs = self._lock_studio(release_claims=["machinery"])
        code, message = RL.lock_release_plan("b1a00001", "talos", files, runs)
        self.assertEqual(code, 0, message)
        self.assertIn("claims=machinery", message)
        self.assertIn("checks=", message)
        self.assertIn("return_mode=", message)
        for instrument in ("full-validator", "release-harness"):
            self.assertIn(instrument, message,
                          "the selected instruments belong on the operator's line")

    def test_a_historical_lock_says_historical_rather_than_an_empty_field(self):
        """Absent claims are not an empty declaration, and the line must not lie."""
        #: capsule_version below the era: absent claims are legal there and
        #: mean the historical fixed four. At 1.10 (the fixture default) an
        #: absent declaration is correctly REFUSED, which is the F1 rule and
        #: not what this case is about.
        root, files, runs = self._lock_studio(capsule_version="'1.9'")
        code, message = RL.lock_release_plan("b1a00001", "talos", files, runs)
        self.assertEqual(code, 0, message)
        self.assertIn("claims=historical", message)
        self.assertNotIn("claims= ", message)

    def test_release_run_folders_are_walked_oldest_first_by_date(self):
        """The order the whole ledger's provenance rests on.

        A folder is `release-pipeline-<uid>-<YYYY-MM-DD>`, so sorting the raw
        name sorts primarily by uid. This asserts real time order against the
        fixture's own dates, which is what makes "the first run that qualified
        this instrument" mean anything.
        """
        folders = rq.release_run_folders(self._qualification_studio())
        names = [f.name for f in folders]
        self.assertTrue(names, "the fixture studio must carry journals")
        dates = [n.rsplit("-", 3)[-3:] for n in names]
        dates = ["-".join(d) for d in dates]
        self.assertEqual(dates, sorted(dates), "walked out of date order")
        self.assertLess(
            names.index("release-pipeline-f015af4a6a0a-2026-09-05"),
            names.index("release-pipeline-f0159c8504a2-2026-09-08"),
            "the 09-05 run precedes the 09-08 run, though its uid sorts higher")

    def test_the_qualification_binding_names_the_run_each_contract_came_from(self):
        _qualified, reports = rq.current_qualification(self._qualification_studio())
        binding = rq.qualification_binding(reports)
        self.assertEqual(sorted(binding), sorted(rv.POLICY_EXCLUDABLE))
        #: FIRST-run provenance means first in TIME. The two fixture journals
        #: are release-pipeline-f015af4a6a0a-2026-09-05 and
        #: release-pipeline-f0159c8504a2-2026-09-08, so the earlier run is
        #: f015af4a6a0a. This assertion read f0159c8504a2 until 2026-09-12:
        #: both the folder walk and this function sorted the folder NAME, which
        #: begins with the uid, so "first" meant "lowest uid" and named the
        #: LATER of the two runs. The expectation was pinning the defect, so
        #: fixing the code turned this red — which is the test doing its job,
        #: one step late.
        self.assertEqual(binding["cold-walk"]["run_uid"], "f015af4a6a0a",
                         "first-run provenance is the earliest run by date")
        self.assertTrue(binding["external-test"]["qualified"])
        self.assertTrue(binding["external-test"]["independently_verified_by"])
        self.assertFalse(binding["release-harness"]["qualified"])
        self.assertEqual(binding["release-harness"]["run_uid"], "")
        self.assertEqual(binding["release-harness"]["contract_version"],
                         rv.SCENARIO_VERSION)
        self.assertEqual(json.loads(json.dumps(binding)), binding,
                         "the lock has to write this; it must be JSON-safe")

    def test_the_orchestration_layer_neither_writes_nor_dispatches(self):
        """Ruling 5's line, as a property of the module rather than a promise."""
        source = (TOOLS / "lib" / "release_qualification.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        forbidden = {"write_text", "write_bytes", "mkdir", "unlink", "rmtree",
                     "Popen", "run", "call", "check_call", "check_output",
                     "system", "fork", "execv", "spawn"}
        called = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                target = node.func
                name = (target.attr if isinstance(target, ast.Attribute)
                        else target.id if isinstance(target, ast.Name) else "")
                if name in forbidden:
                    called.add(name)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id == "open":
                mode = next((kw.value for kw in node.keywords if kw.arg == "mode"), None)
                called.add("open")
                self.assertIsNone(mode, "release_qualification opened a file with a mode")
        self.assertEqual(called, set(),
                         f"the orchestration layer writes or dispatches: {sorted(called)}")
        for module in ("subprocess", "os.system", "shutil"):
            self.assertNotIn(f"import {module}", source,
                             f"release_qualification imports {module}")

    # =================================================== §1's counterexample, pinned

    #: The test-spec's AC1 counterexample, as identifiers a claim decision could
    #: read. §1: "Claim classification is the release owner's judgment, not a
    #: file-count or diff-size inference." Matched on NAMES only — parsed, never
    #: grepped — so prose that happens to use the word "diff" in a comment is not
    #: a finding and a variable actually feeding the decision is.
    SIZE_INFERENCE = re.compile(
        r"(?:^|_)(?:diff|diffs|loc|sloc|churn)(?:$|_)"
        r"|line_?count|lines_?changed|changed_?lines|n_?lines|num_?lines"
        r"|file_?count|files_?changed|num_?files|n_?files"
        r"|insertions|deletions|patch_?size|diff_?size|size_?of_?change",
        re.IGNORECASE)

    #: What makes a function part of the selection path.
    SELECTION_TOKENS = ("release_claims", "normalize_claims", "select_instruments",
                        "resolve_selection", "selection_for_plan", "selection_for_run",
                        "ClaimSelection", "policy_binding", "qualification",
                        "selection")

    SELECTION_PATH_MODULES = (
        TOOLS / "lib" / "release_verify.py",
        TOOLS / "lib" / "release_capsule_contract.py",
        TOOLS / "lib" / "release_qualification.py",
        TOOLS / "tropo-lock-release-plan.py",
    )

    def test_no_claim_decision_anywhere_reads_a_diff_size_or_a_file_count(self):
        offenders, scanned = [], 0
        for path in self.SELECTION_PATH_MODULES:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                segment = ast.get_source_segment(source, node) or ""
                if not any(token in segment for token in self.SELECTION_TOKENS):
                    continue
                scanned += 1
                for inner in ast.walk(node):
                    names = ((inner.id,) if isinstance(inner, ast.Name)
                             else (inner.attr,) if isinstance(inner, ast.Attribute)
                             else (inner.arg,) if isinstance(inner, ast.arg)
                             else ())
                    for name in names:
                        if self.SIZE_INFERENCE.search(str(name)):
                            offenders.append(f"{path.name}:{node.name} reads {name!r}")
                    if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                        if re.search(r"git\s+diff|wc\s+-l|--numstat|--shortstat|diff\s+--stat",
                                     inner.value):
                            offenders.append(
                                f"{path.name}:{node.name} shells out: {inner.value!r}")
        self.assertGreater(scanned, 10,
                           "the selection path was not actually found; the scan is empty")
        self.assertEqual(
            sorted(set(offenders)), [],
            "§1 makes claim classification the release owner's judgment, and "
            "these read the size of the change instead: " + str(sorted(set(offenders))))

    def test_the_claim_vocabulary_has_exactly_one_definition(self):
        """The other half of "one policy definition": nobody restates the list."""
        for path in (TOOLS / "lib" / "release_capsule_contract.py",
                     TOOLS / "tropo-lock-release-plan.py",
                     TOOLS / "lib" / "release_qualification.py"):
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id in
                        ("RELEASE_CLAIMS", "RETURN_MODES", "CLAIM_INSTRUMENTS",
                         "POLICY_EXCLUDABLE", "INSTRUMENTS")
                        for t in node.targets):
                    self.fail(f"{path.name} defines its own claim vocabulary; "
                              f"release_verify owns it (F1 §1)")


if __name__ == "__main__":
    class ClaimSelectionLock(ClaimSelectionLockCases, unittest.TestCase):
        """Standalone runner. Defined inside the guard so importing this module
        never hands a second collectable TestCase to the suite it is wired into."""

    unittest.main()
