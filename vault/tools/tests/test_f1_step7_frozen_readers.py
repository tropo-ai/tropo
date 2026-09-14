#!/usr/bin/env python3
"""F1 build-plan step 7 — every reader after the freeze reads the frozen policy: cases 28–33.

Design note: agents/talos/.tropo-capsule/workspace/t76/f1/step7-design.md (Talos T76,
2026-09-13); plan-board row 7 ("Fire, promote, shadow ship, Rule 10 and Rule 10a read the
same frozen selection; the literal 'four instruments passed' dies; ship derives its verdict
vocabulary"); Argus's ruling on T69's proposal 7 (node 7de2c49f amended in the same change
as Rule 10a).

FOUR KINDS OF CLAIM, one module:

  * units — `release_applicability.frozen_policy_refusal` (the one check the freeze's retry
    and the fire door both ask) and `release_verify.verdict_summary` (the one sentence),
    pure over their inputs, every branch;
  * Rule 10a — `check_rule_10` counts the SELECTED set from a claimed entry's projection and
    requires one disclosure row per excluded instrument; a historical entry keeps the fixed
    four; `run_all_release_checks` is the caller the capsule's "Enforced by" sentence was
    missing, driven on a scratch vault with a run and its journal, and a WARN when the journal
    is not there;
  * the shadow judge — `tropo-ship.py` over a journal carrying a frozen policy: a claim-policy
    row on a SELECTED instrument is NO, an excluded one with its row is GO, no frozen policy
    keeps the fixed four (through the shipped entry point, as its own suite drives it);
  * wiring — the fire door asks the frozen-policy check between the frozen digest and the
    receipt gate and prints the grouped disclosure; the freeze's retry asks the same helper;
    neither door says "four instruments" any more; the two locked texts say the selected set.

    python3 -B vault/tools/tests/test_f1_step7_frozen_readers.py
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
STUDIO = TOOLS.parent.parent
for _path in (str(TOOLS), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from lib import release_applicability as ra  # noqa: E402
from lib import release_capsule_contract as rcc  # noqa: E402
from lib import release_verify as rv  # noqa: E402

FREEZE = TOOLS / "tropo-freeze-release-candidate.py"
PUBLISH = TOOLS / "tropo-publish-release.py"
SHIP = TOOLS / "tropo-ship.py"
CHECK_ONE = TOOLS / "tropo-check-one.py"
VALIDATE = TOOLS / "tropo-validate.py"
NODE = STUDIO / "vault" / "files" / "7de2c49f.md"
CAPSULE = STUDIO / "vault" / "capsules" / "tropo-release.capsule.md"

RUN = "f0157a4c0001"
DIGEST = "a" * 64
BINDING_SHA = "b" * 64


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_source(path: Path, name: str) -> str:
    text = _source(path)
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node) or ""
    raise AssertionError(f"{path.name} defines no {name}")


def _selection(claims=("patch",), *, historical=False) -> rv.ClaimSelection:
    if historical:
        selected, excluded = tuple(rv.INSTRUMENTS), ()
    else:
        selected, excluded = ("full-validator", "release-harness"), ("external-test", "cold-walk")
    return rv.ClaimSelection(
        claims=tuple(claims) if not historical else (), selected=selected, excluded=excluded,
        reasons={}, declared_return_mode="fresh-context", effective_return_mode="fresh-context",
        policy_version=rv.CLAIM_POLICY_VERSION, historical=historical,
        unqualified=(), first_run=False, snapshot_pinned=False)


def _mapping(selection: rv.ClaimSelection) -> dict:
    return rv.policy_binding(selection)


def _receipt(instrument: str, verdict: str = "pass", **extra) -> dict:
    mode = rv.REQUIRED_EXECUTION_MODES[instrument][0]
    row = {
        "receipt_kind": rv.RECEIPT_KIND, "instrument": instrument, "release_run_uid": RUN,
        "candidate_sha256": DIGEST, "verdict": verdict, "executor_or_attester": "talos-t76",
        "execution_mode": mode if verdict == "pass" else "machine",
        "evidence_ref": f"evidence/{instrument}", "started_at": "2026-09-13T00:00:00Z",
        "completed_at": "2026-09-13T00:01:00Z",
    }
    row.update(extra)
    return row


def _policy_row(instrument: str, selection: rv.ClaimSelection) -> dict:
    #: §2: the stamp on a policy exclusion is the DISCLOSURE moment, never an interval.
    return _receipt(
        instrument, "skipped", authorized_by="mike-maziarz", skip_basis=rv.SKIP_BASIS_CLAIM_POLICY,
        policy_plan_ref=f"p1an0001@run:{RUN}", policy_version=selection.policy_version,
        excluded_contract_version=rv.contract_version_for(instrument),
        evidence_ref=f"lock#claim-policy={selection.policy_version}@plan=p1an0001@run:{RUN}",
        executor_or_attester="talos-t76", execution_mode="machine",
        started_at="2026-09-13T00:02:00Z", completed_at="2026-09-13T00:02:00Z")


PLAN_UID = "p1an0001"
DECLARATION_DIGEST = "d" * 64
ACT = "ac71fa7e0001"


def _release_root() -> str:
    from lib import release_package  # noqa: PLC0415
    return str(release_package.RELEASE_PIPELINE_UID)


def _run_and_entry(selection: rv.ClaimSelection, *, run_folder: str = "") -> tuple:
    """A pipeline-run snapshot the lock would have written and the `type: release`
    entry that projects it: the same binding, the same digest (computed by the
    contract's own function), the same snapshot keys. The run is declared under
    the release root and the entry names its activation, as the real ones do
    (v1.90's b04b6621 / bd86ef44), so the validator's journal cross-check can
    ask the doors' own reader."""
    mapping = _mapping(selection)
    digest = rcc.policy_binding_digest(DECLARATION_DIGEST, mapping, PLAN_UID)
    snapshot = {
        rv.RUN_CLAIMS_KEY: list(selection.claims) if not selection.historical else None,
        rv.RUN_RETURN_MODE_KEY: selection.declared_return_mode,
        rv.RUN_EFFECTIVE_RETURN_MODE_KEY: selection.effective_return_mode,
        rv.RUN_POLICY_VERSION_KEY: selection.policy_version,
        rv.RUN_SELECTED_INSTRUMENTS_KEY: list(selection.selected),
    }
    run = {"uid": RUN, "type": "pipeline-run", "pipeline": _release_root(),
           "release_plan_uid": PLAN_UID, "declaration_digest": DECLARATION_DIGEST,
           rcc.RUN_POLICY_BINDING_KEY: dict(mapping), rcc.RUN_POLICY_BINDING_DIGEST_KEY: digest}
    run.update(snapshot)
    if run_folder:
        run["run_folder"] = run_folder
    entry = {"uid": "re1ea5e0001", "type": "release", "status": "shipped",
             "release_version": "1.97.0", "release_date": "2026-09-13",
             "package_sha256": DIGEST, "release_pipeline_run_uid": RUN,
             "release_activation_uid": ACT,
             rcc.RUN_POLICY_BINDING_KEY: dict(mapping), rcc.RUN_POLICY_BINDING_DIGEST_KEY: digest}
    entry.update(snapshot)
    return run, entry


def _bound_row(run_fm: dict) -> dict:
    """The journal's one `policy_context_bound` row, built by bootstrap's own
    constructor over a locked plan record, so the fixture row and a production
    row cannot come apart (the AC2 fixture makes the same choice)."""
    plan = {"uid": PLAN_UID, "type": "release-plan", "status": "locked",
            "release_pipeline_run_uid": RUN, "locked_by": "mike-maziarz",
            "locked_at": "2026-09-13T00:00:00Z"}
    payload, why = ra.binding_payload(run_fm, plan, activation_uid=ACT, run_uid=RUN,
                                      release_root_uid=_release_root())
    assert payload, why
    return {"event": ra.POLICY_CONTEXT_BOUND_EVENT, "trace_id": ACT, "data": payload}


def _journal_head(run_fm: dict) -> list:
    """What every real journal has before any receipt: the engine's run_created
    row (the declared pipeline, correction 1) and the binding row."""
    return [{"event": "run_created", "data": {"pipeline": _release_root()}}, _bound_row(run_fm)]


def _frozen_row(selection: rv.ClaimSelection, bound_sha: str, digest: str = DIGEST) -> dict:
    """The freeze as step 6 writes it: the lock's mapping and THIS run's binding."""
    return {"event": "tropo.release.package_frozen",
            "data": {"release_run_uid": RUN, "package_sha256": digest,
                     "policy": _mapping(selection), "policy_binding_sha256": bound_sha}}


def _receipts_for(selection: rv.ClaimSelection) -> list:
    return ([_receipt(name) for name in selection.selected]
            + [_policy_row(name, selection) for name in selection.excluded])


def _mixed_receipts(selection: rv.ClaimSelection) -> tuple:
    """Argus's step 7 direction: mixed PASS / EXCUSED / policy outcomes with
    duplicate-history controls, for the fire, the shadow and the validator alike.

    `(receipts, stale)`: a selected instrument that FAILED and was then cured by
    a later PASS; a selected instrument a human EXCUSED; an excluded instrument
    with its policy row; an excluded instrument that ran anyway and PASSED (the
    retained optional pass); and, separately, a PASS on OTHER bytes for the
    policy-excluded instrument, which every path must filter out rather than
    read as a retained pass."""
    receipts = [
        _receipt("full-validator", "fail", started_at="2026-09-13T00:00:00Z",
                 completed_at="2026-09-13T00:00:30Z"),
        _receipt("full-validator"),  # completed 00:01:00 — the cure, LATER than the fail
        _receipt("release-harness", "skipped", authorized_by="mike-maziarz",
                 started_at="2026-09-13T00:03:00Z", completed_at="2026-09-13T00:03:00Z"),
        _policy_row("external-test", selection),
        _receipt("cold-walk"),  # EXCLUDED by policy, ran anyway: preserved as a pass
    ]
    stale = _receipt("external-test", candidate_sha256="e" * 64)
    return receipts, stale


def _duplicate_pass(instrument: str = "full-validator") -> dict:
    """A second agreeing PASS with no record of why: refuses in every path."""
    return _receipt(instrument, started_at="2026-09-13T00:05:00Z", completed_at="2026-09-13T00:05:00Z")


class TheOneFrozenPolicyCheck(unittest.TestCase):
    """Case 28's unit half: every branch of the helper both doors ask."""

    def setUp(self):
        self.selection = _selection()
        self.mapping = _mapping(self.selection)
        self.frozen = {"package_sha256": DIGEST, "policy": dict(self.mapping),
                       "policy_binding_sha256": BINDING_SHA}

    def refusal(self, frozen, *, selection=None, mapping=None, sha=BINDING_SHA):
        return ra.frozen_policy_refusal(
            frozen, bound_mapping=self.mapping if mapping is None else mapping,
            binding_sha=sha, selection=self.selection if selection is None else selection,
            supersede="python3 vault/tools/tropo-supersede-release-package.py --run-dir R --old-sha S")

    def test_an_untouched_freeze_passes(self):
        self.assertIsNone(self.refusal(self.frozen))

    def test_a_claimed_freeze_with_no_block_refuses(self):
        frozen = {"package_sha256": DIGEST}
        refusal = self.refusal(frozen)
        self.assertIn("records no bound claim policy", refusal)
        self.assertIn("re-freeze", refusal)

    def test_a_claimed_run_with_no_readable_mapping_refuses_rather_than_defaulting(self):
        """sa.skeptic record 152 P3 / mutation X5: the helper is public and its
        fail-closed behaviour at this boundary was incidental (`policy != {}`)."""
        for mapping in (None, {}):
            with self.subTest(mapping=mapping):
                refusal = ra.frozen_policy_refusal(
                    self.frozen, bound_mapping=mapping, binding_sha=BINDING_SHA,
                    selection=self.selection, supersede="S")
                self.assertIsNotNone(refusal)
                self.assertIn("no bound claim policy mapping was read", refusal)

    def test_a_claimed_run_whose_journal_names_no_binding_refuses(self):
        """sa.skeptic record 152 (13) / mutation X2: an empty binding sha compared
        against an empty frozen one would pass; the boundary refuses by name."""
        refusal = self.refusal(dict(self.frozen, policy_binding_sha256=""), sha="")
        self.assertIsNotNone(refusal)
        self.assertIn("names no single policy_context_bound binding", refusal)

    def test_a_block_that_is_not_the_locks_mapping_names_what_differs(self):
        frozen = json.loads(json.dumps(self.frozen))
        frozen["policy"]["release_claims"] = ["machinery"]
        frozen["policy"]["policy_excluded_instruments"] = []
        refusal = self.refusal(frozen)
        self.assertIn("the release policy changed after freeze", refusal)
        self.assertIn("policy_excluded_instruments, release_claims differ", refusal)
        self.assertIn("tropo-supersede-release-package.py", refusal)

    def test_another_binding_refuses(self):
        frozen = dict(self.frozen, policy_binding_sha256="c" * 64)
        refusal = self.refusal(frozen)
        self.assertIn("bound under claim-policy binding cccccccccccc", refusal)
        self.assertIn(BINDING_SHA[:12], refusal)

    def test_a_historical_run_is_never_held_to_it(self):
        historical = _selection(historical=True)
        self.assertIsNone(self.refusal({"package_sha256": DIGEST}, selection=historical,
                                       mapping=_mapping(historical)))

    def test_no_selection_and_no_freeze_are_not_its_business(self):
        self.assertIsNone(self.refusal(self.frozen, selection=None))
        self.assertIsNone(self.refusal(None))


class TheOneSentence(unittest.TestCase):
    """The summary is derived from the set, and 'four' is not in it."""

    def resolved(self, selection):
        return rv.assert_ready_to_publish(_receipts_for(selection), RUN, DIGEST,
                                          **ra.selection_gate_kwargs(selection))

    def test_a_claimed_set_counts_passed_and_not_applicable(self):
        sentence = rv.verdict_summary(self.resolved(_selection()), DIGEST)
        self.assertIn("2 passed (full-validator, release-harness)", sentence)
        self.assertIn("2 NOT APPLICABLE, did not run, not required by this release's claims "
                      "(cold-walk, external-test)", sentence)
        self.assertNotIn("EXCUSED", sentence)
        self.assertIn("against aaaaaaaaaaaa", sentence)
        self.assertNotIn("four", sentence)

    def test_a_historical_set_counts_four_passed_without_saying_four(self):
        sentence = rv.verdict_summary(self.resolved(_selection(historical=True)))
        self.assertTrue(sentence.startswith("4 passed ("), sentence)
        self.assertNotIn("NOT APPLICABLE", sentence)

    def test_an_excusal_is_counted_as_excused_not_passed(self):
        selection = _selection()
        receipts = [_receipt("full-validator"),
                    _receipt("release-harness", "skipped", authorized_by="mike-maziarz",
                             execution_mode="human", evidence_ref="skip_authorization@a1")]
        receipts += [_policy_row(name, selection) for name in selection.excluded]
        resolved = rv.assert_ready_to_publish(receipts, RUN, DIGEST, **ra.selection_gate_kwargs(selection))
        sentence = rv.verdict_summary(resolved)
        self.assertIn("1 passed (full-validator)", sentence)
        self.assertIn("1 EXCUSED, did not run, authorized (release-harness)", sentence)


class RuleTenAReadsTheSelection(unittest.TestCase):
    """Case 31: the Rule 10a checker counts the entry's bound selection."""

    def entry(self, selection=None, **over) -> dict:
        base = {"uid": "re1ea5e0001", "type": "release", "release_version": "1.97.0",
                "release_date": "2026-09-13", "package_sha256": DIGEST,
                "release_pipeline_run_uid": RUN}
        if selection is not None:
            base[rcc.RUN_POLICY_BINDING_KEY] = _mapping(selection)
        base.update(over)
        return base

    def test_a_claimed_entry_counts_the_selected_set_and_requires_the_disclosure_rows(self):
        selection = _selection()
        self.assertEqual(rcc.check_rule_10(self.entry(selection), _receipts_for(selection)), [])
        without_disclosure = [_receipt(name) for name in selection.selected]
        problems = rcc.check_rule_10(self.entry(selection), without_disclosure)
        self.assertTrue(problems)
        self.assertIn("has no receipt at all", problems[0])

    def test_a_policy_row_on_a_selected_instrument_is_refused_by_name(self):
        selection = _selection()
        receipts = _receipts_for(selection)
        receipts = [r for r in receipts if r["instrument"] != "release-harness"]
        receipts.append(_policy_row("release-harness", selection))
        problems = rcc.check_rule_10(self.entry(selection), receipts)
        self.assertTrue(problems)
        self.assertIn("release-harness is required by this release's selected set", problems[0])

    def test_missing_duplicate_and_drifted_receipts_still_refuse_separately(self):
        selection = _selection()
        good = _receipts_for(selection)
        short = [r for r in good if r["instrument"] != "full-validator"]
        self.assertTrue(rcc.check_rule_10(self.entry(selection), short))
        doubled = good + [dict(good[0])]
        self.assertTrue(rcc.check_rule_10(self.entry(selection), doubled))
        drifted = json.loads(json.dumps(good))
        drifted[0]["candidate_sha256"] = "e" * 64
        self.assertTrue(rcc.check_rule_10(self.entry(selection), drifted))

    def test_an_entry_with_no_binding_keeps_the_fixed_four(self):
        four = [_receipt(name) for name in rv.INSTRUMENTS]
        self.assertEqual(rcc.check_rule_10(self.entry(), four), [])
        self.assertTrue(rcc.check_rule_10(self.entry(), four[:2]))

    def test_a_historical_binding_keeps_the_fixed_four(self):
        historical = _selection(historical=True)
        four = [_receipt(name) for name in rv.INSTRUMENTS]
        self.assertEqual(rcc.check_rule_10(self.entry(historical), four), [])
        self.assertTrue(rcc.check_rule_10(self.entry(historical), four[:3]))

    def test_the_projection_is_authenticated_against_the_run_when_the_run_is_given(self):
        selection = _selection()
        run, entry = _run_and_entry(selection)
        self.assertEqual(rcc.check_rule_10(entry, _receipts_for(selection), run=run), [],
                         "precondition: the untampered projection authenticates and Rule 10a holds")
        tampered = json.loads(json.dumps(entry))
        tampered[rcc.RUN_POLICY_BINDING_KEY]["policy_excluded_instruments"] = ["cold-walk"]
        problems = rcc.check_rule_10(tampered, _receipts_for(selection), run=run)
        self.assertTrue(problems)
        self.assertIn("The entry is a projection of the run's bound policy", problems[0])


class RuleTenAHasACaller(unittest.TestCase):
    """Case 32: `run_all_release_checks` drives Rule 10a from a vault, and warns
    when the journal is not there."""

    def scratch_vault(self, *, with_journal: bool, receipts=None, tamper_entry: bool = False) -> Path:
        root = Path(tempfile.mkdtemp(prefix="f1-s7-rule10-")).resolve()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(root)], check=False))
        files = root / "vault" / "files"
        files.mkdir(parents=True)
        selection = _selection()
        run_folder = "vault/pipeline-runs/release-pipeline-" + RUN
        run_fm, entry_fm = _run_and_entry(selection, run_folder=run_folder)
        if tamper_entry:
            entry_fm[rcc.RUN_POLICY_BINDING_KEY]["policy_excluded_instruments"] = ["cold-walk"]
        for uid, fm in (("re1ea5e0001", entry_fm), (RUN, run_fm)):
            (files / f"{uid}.md").write_text(
                "---\n" + json.dumps(fm) + "\n---\n\n# " + uid + "\n", encoding="utf-8")
        (root / "vault" / "00-index.jsonl").write_text(
            "".join(json.dumps({"uid": uid, "type": fm["type"], "path": f"vault/files/{uid}.md"}) + "\n"
                    for uid, fm in (("re1ea5e0001", entry_fm), (RUN, run_fm))), encoding="utf-8")
        if with_journal:
            journal = root / run_folder / "run.jsonl"
            journal.parent.mkdir(parents=True)
            rows = receipts if receipts is not None else _receipts_for(selection)
            head = _journal_head(run_fm)
            journal.write_text("".join(json.dumps(r) + "\n" for r in head)
                               + "".join(json.dumps({"event": rv.RECEIPT_KIND, "data": r}) + "\n"
                                         for r in rows)
                               + json.dumps(_frozen_row(selection, head[-1]["data"]["binding_sha256"])) + "\n",
                               encoding="utf-8")
        return root

    def _malform_entry_binding(self, root: Path) -> None:
        """Argus's retest probe, verbatim in shape: the entry's policy_binding
        becomes a string after the vault is built."""
        p = root / "vault" / "files" / "re1ea5e0001.md"
        fm = json.loads(p.read_text(encoding="utf-8").split("---")[1])
        fm[rcc.RUN_POLICY_BINDING_KEY] = "malformed"
        p.write_text("---\n" + json.dumps(fm) + "\n---\n", encoding="utf-8")

    def test_a_non_dict_binding_is_a_defect_not_an_absence_with_or_without_the_journal(self):
        """Argus (step 7 retest): 'Rule 10a still hides non-dict binding'. A string
        where the projection should be is the entry's own defect, reported before
        any journal is looked for and never read as a pre-F1 release."""
        for with_journal in (True, False):
            with self.subTest(with_journal=with_journal):
                root = self.scratch_vault(with_journal=with_journal)
                self._malform_entry_binding(root)
                findings, checked, defects = rcc.run_all_release_checks(root)
                self.assertEqual(checked, 1)
                self.assertEqual(len(findings), 1, findings)
                self.assertIn("policy_binding that is not a mapping (str)", findings[0])
                self.assertNotIn("unverified", findings[0])
                self.assertEqual(defects, 1)

    def test_the_caller_reads_the_runs_journal_and_holds_rule_10a(self):
        findings, checked, defects = rcc.run_all_release_checks(self.scratch_vault(with_journal=True))
        self.assertEqual(checked, 1)
        self.assertEqual(findings, [])

    def test_the_caller_warns_on_a_shipped_release_whose_selected_instrument_never_passed(self):
        """The fixture entry is `status: shipped`: its fire is behind it, so Rule
        10a's finding is recorded as a WARN, never a refusal of settled history."""
        selection = _selection()
        receipts = [r for r in _receipts_for(selection) if r["instrument"] != "release-harness"]
        findings, checked, defects = rcc.run_all_release_checks(
            self.scratch_vault(with_journal=True, receipts=receipts))
        self.assertEqual(checked, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertTrue(findings[0].startswith("[WARN] re1ea5e0001 (release):"), findings[0])
        self.assertIn("release-harness", findings[0])
        self.assertIn("shipped before this rule had a reader", findings[0])

    def test_a_journal_not_beside_the_vault_is_a_warn_not_a_fail(self):
        findings, checked, defects = rcc.run_all_release_checks(self.scratch_vault(with_journal=False))
        self.assertEqual(checked, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertTrue(findings[0].startswith("[WARN] re1ea5e0001 (release): Rule 10a unverified"), findings[0])

    def test_an_absent_journal_does_not_hide_a_tampered_projection(self):
        """Argus, step 7 Q2 / review correction 3: 'absent-journal warning hides
        malformed entry'. The projection is authenticated against the run entry
        before the journal is looked for."""
        findings, checked, defects = rcc.run_all_release_checks(
            self.scratch_vault(with_journal=False, tamper_entry=True))
        self.assertEqual(checked, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertNotIn("unverified", findings[0])
        self.assertIn("The entry is a projection of the run's bound policy", findings[0])

    def test_check_one_dispatches_the_release_type_to_both_families(self):
        source = _source(CHECK_ONE)
        self.assertIn('("lib.release_capsule_contract",  "run_all_release_checks")', source)
        self.assertIn('("release_validators",            "check_release_required_fields")', source)
        self.assertIn("for mod_name, fn_name in families:", source)
        # sa.skeptic record 152 (9, 10): the family flag is named before the loop,
        # and a family that can narrow to the one entry is asked to.
        self.assertIn("has_family = any(mod is not None for mod, _fn in families)", source)
        self.assertIn("if not has_family and not generic_findings", source)
        self.assertIn('wants_only = "only" in inspect.signature(fn).parameters', source)
        self.assertIn("fn(vault, only={uid}) if wants_only else fn(vault)", source)

    def test_the_narrowed_pass_checks_one_entry_and_still_sees_the_others_for_staleness(self):
        shapes = RuleTenACallerShapes()
        shapes.setUp = lambda: None
        root = RuleTenACallerShapes.vault(
            shapes, status="pre-ship", entry_digest=False, frozen=True, retired=False,
            receipts=[r for r in _receipts_for(_selection()) if r["instrument"] != "full-validator"],
            also_shipped="1.98.0")
        findings, checked, _ = rcc.run_all_release_checks(root, only={"re1ea5e0001"})
        self.assertEqual(checked, 1)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("status 'pre-ship' is stale", findings[0])
        shapes.doCleanups()

    def test_the_full_validator_calls_it(self):
        source = _source(VALIDATE)
        self.assertIn("from lib.release_capsule_contract import run_all_release_checks", source)
        self.assertIn("run_all_release_checks(vault)", source)
        # sa.skeptic record 152 (8): every [FAIL] printed, only the WARN and INFO tails elided;
        # a pending [INFO] line is neither a failure nor a warning.
        self.assertIn("for line in fails + warns[:10] + infos[:5]:", source)
        self.assertIn("total_fails += len(fails)", source)
        self.assertIn("total_warnings += len(warns)", source)


class RuleTenACallerShapes(unittest.TestCase):
    """Case 32, the shapes sa.skeptic record 152 measured on the real studio:
    the entries this studio writes carry no `package_sha256` (the digest lives
    on the run's `package_frozen`); a rebuilt candidate's retired receipts stay
    in the journal; a release still ahead of its fire FAILs while a shipped or
    overtaken one WARNs; an entry naming no run is an entry-intrinsic finding,
    never hidden behind "unverified"."""

    def vault(self, *, status: str, entry_digest: bool, frozen: bool, retired: bool,
              receipts=None, run_uid: bool = True, also_shipped: str = "",
              bound: bool = True, tamper_binding: bool = False, frozen_binding: str = "") -> Path:
        root = Path(tempfile.mkdtemp(prefix="f1-s7-r10-")).resolve()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(root)], check=False))
        files = root / "vault" / "files"
        files.mkdir(parents=True)
        selection = _selection()
        run_folder = "vault/pipeline-runs/release-pipeline-" + RUN
        run_fm, entry_fm = _run_and_entry(selection, run_folder=run_folder)
        entry_fm["status"] = status
        if not entry_digest:
            entry_fm.pop("package_sha256")
        if not run_uid:
            entry_fm.pop("release_pipeline_run_uid")
        index = [("re1ea5e0001", entry_fm), (RUN, run_fm)]
        if also_shipped:
            other = dict(entry_fm, uid="re1ea5e0002", status="shipped", release_version=also_shipped)
            other.pop(rcc.RUN_POLICY_BINDING_KEY, None)
            index.append(("re1ea5e0002", other))
        for uid, fm in index:
            (files / f"{uid}.md").write_text(
                "---\n" + json.dumps(dict(fm, uid=uid)) + "\n---\n\n# " + uid + "\n", encoding="utf-8")
        (root / "vault" / "00-index.jsonl").write_text(
            "".join(json.dumps({"uid": uid, "type": fm["type"], "path": f"vault/files/{uid}.md"}) + "\n"
                    for uid, fm in index), encoding="utf-8")
        journal = root / run_folder / "run.jsonl"
        journal.parent.mkdir(parents=True)
        head = _journal_head(run_fm)
        bound_row = head[-1]
        if tamper_binding:
            bound_row["data"]["selected"] = list(rv.INSTRUMENTS)  # edited after its hash was written
        rows = head if bound else head[:-1]
        if retired:
            old = "0" * 64
            rows.append({"event": "tropo.release.candidate_built",
                         "data": {"release_run_uid": RUN, "candidate_sha256": old}})
            for name in selection.selected:
                rows.append({"event": rv.RECEIPT_KIND, "data": dict(_receipt(name), candidate_sha256=old)})
            rows.append({"event": "tropo.release.candidate_invalidated",
                         "data": {"release_run_uid": RUN, "candidate_sha256": old, "reason": "rebuilt"}})
        rows.append({"event": "tropo.release.candidate_built",
                     "data": {"release_run_uid": RUN, "candidate_sha256": DIGEST}})
        for r in (receipts if receipts is not None else _receipts_for(selection)):
            rows.append({"event": rv.RECEIPT_KIND, "data": r})
        if frozen:
            rows.append({"event": "tropo.release.package_frozen",
                         "data": {"release_run_uid": RUN, "package_sha256": DIGEST,
                                  "policy": _mapping(selection),
                                  "policy_binding_sha256": frozen_binding or bound_row["data"]["binding_sha256"]}})
        journal.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return root

    def test_a_projection_no_journal_binding_backs_is_the_third_witness_missing(self):
        """Argus, step 7 Q2: "two coherently edited mutable records are not the
        whole proof" — the entry and the run entry agree, and nothing
        append-only agrees with them."""
        findings, checked, _ = rcc.run_all_release_checks(
            self.vault(status="pre-ship", entry_digest=False, frozen=True, retired=False, bound=False))
        self.assertEqual(len(findings), 1, findings)
        self.assertTrue(findings[0].startswith("[FAIL] re1ea5e0001"), findings[0])
        self.assertIn("nothing append-only agrees with them", findings[0])

    def test_a_journal_binding_that_drifted_is_reported_in_the_readers_words(self):
        findings, checked, _ = rcc.run_all_release_checks(
            self.vault(status="pre-ship", entry_digest=False, frozen=True, retired=False,
                       tamper_binding=True))
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("has drifted", findings[0])
        self.assertIn("recorded hash does not match its own contents", findings[0])

    def test_a_freeze_under_another_binding_is_the_doors_own_refusal(self):
        findings, checked, _ = rcc.run_all_release_checks(
            self.vault(status="pre-ship", entry_digest=False, frozen=True, retired=False,
                       frozen_binding="c" * 64))
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("was bound under claim-policy binding cccccccccccc", findings[0])

    def test_the_digest_comes_from_the_runs_freeze_and_retired_receipts_do_not_count(self):
        findings, checked, _ = rcc.run_all_release_checks(
            self.vault(status="pre-ship", entry_digest=False, frozen=True, retired=True))
        self.assertEqual(checked, 1)
        self.assertEqual(findings, [])

    def test_a_release_ahead_of_its_fire_fails(self):
        selection = _selection()
        receipts = [r for r in _receipts_for(selection) if r["instrument"] != "full-validator"]
        findings, checked, _ = rcc.run_all_release_checks(
            self.vault(status="pre-ship", entry_digest=False, frozen=True, retired=False, receipts=receipts))
        self.assertEqual(len(findings), 1, findings)
        self.assertTrue(findings[0].startswith("[FAIL] re1ea5e0001"), findings[0])
        self.assertIn("full-validator", findings[0])

    def test_an_overtaken_pre_ship_entry_warns_that_its_status_is_stale(self):
        selection = _selection()
        receipts = [r for r in _receipts_for(selection) if r["instrument"] != "full-validator"]
        findings, checked, _ = rcc.run_all_release_checks(
            self.vault(status="pre-ship", entry_digest=False, frozen=True, retired=False,
                       receipts=receipts, also_shipped="1.98.0"))
        mine = [f for f in findings if "re1ea5e0001" in f]
        self.assertEqual(len(mine), 1, findings)
        self.assertTrue(mine[0].startswith("[WARN] re1ea5e0001"), mine[0])
        self.assertIn("status 'pre-ship' is stale", mine[0])

    def test_a_pre_ship_release_with_no_freeze_is_pending_not_verified_and_not_refused(self):
        """Argus (step 7 retest): 'pre-ship missing freeze should be PENDING/UNVERIFIED
        (no circular validator gate), not verified'. With or without an entry digest,
        the receipts are not judged against bytes nothing froze."""
        for entry_digest in (False, True):
            with self.subTest(entry_digest=entry_digest):
                findings, checked, defects = rcc.run_all_release_checks(
                    self.vault(status="pre-ship", entry_digest=entry_digest, frozen=False, retired=False))
                self.assertEqual(checked, 1)
                self.assertEqual(len(findings), 1, findings)
                self.assertTrue(findings[0].startswith("[INFO] re1ea5e0001 (release): Rule 10a pending"), findings[0])
                self.assertIn("ahead of its freeze", findings[0])
                self.assertEqual(defects, 0, "a pending state is not a defect")

    def test_a_shipped_release_with_no_freeze_needs_frozen_proof(self):
        """Argus (step 7 retest): 'final/shipped claims need frozen proof, with settled-history
        warning policy respected'."""
        findings, checked, defects = rcc.run_all_release_checks(
            self.vault(status="shipped", entry_digest=True, frozen=False, retired=False))
        self.assertEqual(len(findings), 1, findings)
        self.assertTrue(findings[0].startswith("[WARN] re1ea5e0001"), findings[0])
        self.assertIn("has no package_frozen, so this release's receipts have no frozen bytes", findings[0])
        self.assertIn("shipped before this rule had a reader", findings[0])
        self.assertEqual(defects, 1)

    def test_an_entry_naming_no_run_is_an_intrinsic_finding_not_unverified(self):
        findings, checked, _ = rcc.run_all_release_checks(
            self.vault(status="shipped", entry_digest=True, frozen=True, retired=False, run_uid=False))
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("names no release_pipeline_run_uid", findings[0])
        self.assertNotIn("unverified", findings[0])
        self.assertTrue(findings[0].startswith("[WARN] re1ea5e0001"), findings[0])


class MixedOutcomesReachTheFireAndTheValidator(unittest.TestCase):
    """Argus's step 7 direction: "Include mixed PASS / EXCUSED / policy outcomes
    and duplicate-history controls in the actual fire, shadow and validator
    paths." The fire door's decision is `assert_ready_to_publish` with the bound
    selection (pinned as its call in TheDoorsAreWired); the validator's is
    `check_rule_10`, which delegates to the same function. The shadow's case is
    in TheShadowJudgeReadsTheFrozenSelection, through its entry point."""

    def setUp(self):
        self.selection = _selection()
        self.receipts, self.stale = _mixed_receipts(self.selection)
        #: The door's own filter: only receipts naming the frozen bytes reach the gate.
        self.bound = [r for r in self.receipts + [self.stale] if r["candidate_sha256"] == DIGEST]

    def test_the_fire_gate_resolves_the_mixed_set_and_the_shared_sentence_says_so(self):
        resolved = rv.assert_ready_to_publish(
            self.bound, RUN, DIGEST, **ra.selection_gate_kwargs(self.selection))
        self.assertEqual(resolved["full-validator"].verdict, "pass", "the later pass cured the fail")
        self.assertTrue(resolved["release-harness"].is_explicitly_excused)
        self.assertTrue(resolved["external-test"].is_policy_excluded, "the other-bytes pass did not count")
        self.assertEqual(resolved["cold-walk"].verdict, "pass", "the retained optional pass is preserved")
        summary = rv.verdict_summary(resolved, DIGEST)
        self.assertIn("2 passed", summary)
        self.assertIn("1 NOT APPLICABLE", summary)
        self.assertIn("1 EXCUSED", summary)
        self.assertIn("external-test", "\n".join(rv.disclosure_lines(resolved)))

    def test_the_fire_gate_refuses_an_agreeing_duplicate_pass_in_the_same_history(self):
        with self.assertRaises(rv.VerifyRefusal) as ctx:
            rv.assert_ready_to_publish(
                self.bound + [_duplicate_pass()], RUN, DIGEST,
                **ra.selection_gate_kwargs(self.selection))
        self.assertIn("more than one PASSING receipt", str(ctx.exception))

    def test_the_fire_gate_refuses_a_fail_that_only_a_policy_row_followed(self):
        """No unresolved FAIL is erased: a policy row landing after a FAIL on an
        excluded instrument does not dispose of it."""
        receipts = [r for r in self.bound if r["instrument"] != "cold-walk"]
        receipts.append(_receipt("cold-walk", "fail", started_at="2026-09-13T00:00:00Z",
                                 completed_at="2026-09-13T00:00:10Z"))
        receipts.append(_policy_row("cold-walk", self.selection))
        with self.assertRaises(rv.VerifyRefusal) as ctx:
            rv.assert_ready_to_publish(receipts, RUN, DIGEST, **ra.selection_gate_kwargs(self.selection))
        self.assertIn("A policy exclusion cannot resolve a known failure", str(ctx.exception))

    def test_rule_10a_holds_the_mixed_set_and_refuses_the_duplicate(self):
        run, entry = _run_and_entry(self.selection)
        self.assertEqual(rcc.check_rule_10(entry, self.bound, run=run), [])
        problems = rcc.check_rule_10(entry, self.bound + [_duplicate_pass()], run=run)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("more than one PASSING receipt", problems[0])


class TheShadowJudgeReadsTheFrozenSelection(unittest.TestCase):
    """Case 30, through the shipped entry point as its own suite drives it."""

    CANDIDATE_BYTES = b"F1 step 7: the bytes the shadow judge is asked about"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s7-ship-"))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.tmp)], check=False))
        self.zip = self.tmp / "candidate.zip"
        self.zip.write_bytes(self.CANDIDATE_BYTES)
        self.digest = hashlib.sha256(self.CANDIDATE_BYTES).hexdigest()

    def rows(self, selection, receipts) -> list:
        #: The journal's head — run_created and the one binding row — comes first,
        #: as in every real journal; the frozen row below carries THAT row's sha,
        #: which is what the judge compares it to (Argus, step 7 retest).
        rows = []
        self.bound_sha = ""
        if selection is not None:
            head = _journal_head(_run_and_entry(selection)[0])
            self.bound_sha = head[-1]["data"]["binding_sha256"]
            rows.extend(head)
        rows.append({"event": "tropo.release.candidate_built", "ts": "2026-09-13T00:00:00Z",
                     "actor": "talos-t76", "data": {"release_run_uid": RUN, "candidate_sha256": self.digest}})
        for i, r in enumerate(receipts):
            r = dict(r, candidate_sha256=self.digest)
            rows.append({"event": "step_completed", "ts": f"2026-09-13T00:0{i}:00Z", "actor": "talos-t76", "data": {}})
            rows.append({"event": rv.RECEIPT_KIND, "ts": f"2026-09-13T00:0{i}:01Z", "actor": "talos-t76", "data": r})
        if selection is not None:
            rows.append({"event": "tropo.release.package_frozen", "ts": "2026-09-13T01:00:00Z",
                         "actor": "/tools/freeze-release-candidate",
                         "data": {"release_run_uid": RUN, "package_sha256": self.digest,
                                  "policy": _mapping(selection), "policy_binding_sha256": self.bound_sha}})
        #: F1 step 14b: the go the judge wants is the PUBLIC-FIRE decision (the
        #: terminal leaf), never a test/encounter acceptance such as the cold-walk.
        rows.append({"event": "human_signoff", "ts": "2026-09-13T02:00:00Z", "actor": "mike-maziarz",
                     "step": "3dd817cb", "data": {"verdict": "accepted", "signed_by": "mike-maziarz",
                                                  "step": "3dd817cb"}})
        return rows

    def ship(self, rows) -> tuple:
        run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=self.tmp))
        (run_dir / "run.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        out = subprocess.run([sys.executable, "-B", str(SHIP), "--run-dir", str(run_dir),
                              "--candidate", str(self.zip)], capture_output=True, text=True, cwd=self.tmp,
                             env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        return out.returncode, (out.stdout + out.stderr).strip()

    def test_go_on_the_frozen_selection_with_its_disclosure_rows(self):
        selection = _selection()
        code, text = self.ship(self.rows(selection, _receipts_for(selection)))
        self.assertEqual(code, 0, text)
        self.assertIn("full-validator, release-harness pass on it", text)
        self.assertIn("external-test NOT APPLICABLE", text)
        self.assertIn("cold-walk NOT APPLICABLE", text)

    def test_no_when_a_claim_policy_row_stands_in_for_a_selected_instrument(self):
        selection = _selection()
        receipts = [r for r in _receipts_for(selection) if r["instrument"] != "release-harness"]
        receipts.append(_policy_row("release-harness", selection))
        code, text = self.ship(self.rows(selection, receipts))
        self.assertEqual(code, 1, text)
        # The resolver's words, since the shadow shares its meanings (step 7 Q1/Q4).
        self.assertIn("release-harness is required by this release's selected set", text)
        self.assertIn("its receipt is a claim-policy NOT APPLICABLE row", text)

    def test_no_when_a_selected_instrument_has_no_receipt(self):
        selection = _selection()
        receipts = [r for r in _receipts_for(selection) if r["instrument"] != "full-validator"]
        code, text = self.ship(self.rows(selection, receipts))
        self.assertEqual(code, 1, text)
        self.assertIn("no receipt for full-validator on run", text)

    def test_a_frozen_policy_over_other_bytes_is_no(self):
        """sa.skeptic record 152: a freeze must be about THESE bytes before its
        policy governs; a frozen row over another digest is another candidate's."""
        selection = _selection()
        rows = self.rows(selection, _receipts_for(selection))
        for r in rows:
            if r["event"] == "tropo.release.package_frozen":
                r["data"]["package_sha256"] = "f" * 64
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        self.assertIn("binds ffffffffffff, not the live candidate", text)
        self.assertIn("another candidate's", text)

    def test_a_freeze_under_another_binding_is_no_by_identity_not_syntax(self):
        """Argus (step 7 retest): 'shadow still GO on wrong 64-hex binding'. A
        well-formed digest that is not the journal's own binding is another
        run's evidence."""
        selection = _selection()
        rows = self.rows(selection, _receipts_for(selection))
        for r in rows:
            if r["event"] == "tropo.release.package_frozen":
                r["data"]["policy_binding_sha256"] = "c" * 64
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        self.assertIn("was bound under claim-policy binding cccccccccccc, but this run's journal binds", text)

    def test_a_frozen_block_whose_lists_moved_under_an_authentic_binding_is_no(self):
        """Argus's final step 7 probe: the binding row and its sha are authentic, but
        the frozen selected/excluded contents were changed; the fire would refuse
        (frozen_policy_refusal against the lock's mapping), so must this judge."""
        selection = _selection()
        rows = self.rows(selection, _receipts_for(selection))
        for r in rows:
            if r["event"] == "tropo.release.package_frozen":
                r["data"]["policy"]["selected_instruments"] = list(selection.excluded)
                r["data"]["policy"]["policy_excluded_instruments"] = list(selection.selected)
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        self.assertIn("is not this run's bound policy", text)
        self.assertIn("selected_instruments", text)

    def test_a_frozen_mapping_missing_a_lock_key_is_no(self):
        """Argus (step 7 retest): 'shadow with frozen mapping missing
        instrument_contract_versions: GO'. The block is the lock's whole mapping."""
        selection = _selection()
        rows = self.rows(selection, _receipts_for(selection))
        for r in rows:
            if r["event"] == "tropo.release.package_frozen":
                r["data"]["policy"].pop("instrument_contract_versions")
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        self.assertIn("policy is missing instrument_contract_versions of the lock's mapping", text)

    def test_a_journal_with_no_binding_row_cannot_back_a_frozen_policy(self):
        selection = _selection()
        rows = [r for r in self.rows(selection, _receipts_for(selection))
                if r.get("event") != "policy_context_bound"]
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        self.assertIn("carries 0 policy_context_bound rows", text)

    def test_an_edited_binding_row_cannot_back_a_frozen_policy(self):
        selection = _selection()
        rows = self.rows(selection, _receipts_for(selection))
        for r in rows:
            if r.get("event") == "policy_context_bound":
                r["data"]["selected"] = list(rv.INSTRUMENTS)  # edited after its hash was written
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        self.assertIn("recorded hash does not match its own contents", text)

    def test_a_frozen_policy_that_forgets_an_instrument_is_no(self):
        """sa.skeptic record 152: an instrument the block names in neither set
        would be neither required nor disclosed."""
        selection = _selection()
        rows = self.rows(selection, _receipts_for(selection))
        for r in rows:
            if r["event"] == "tropo.release.package_frozen":
                r["data"]["policy"]["policy_excluded_instruments"] = ["external-test"]
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        self.assertIn("does not account for every instrument", text)
        self.assertIn("missing: cold-walk", text)

    def test_go_on_a_mixed_history_by_the_shared_precedence(self):
        """Argus's step 7 direction, the shadow's half: the same mixed set the
        fire and the validator resolve, through the judge's own entry point,
        in its own sentence."""
        selection = _selection()
        receipts, stale = _mixed_receipts(selection)
        rows = self.rows(selection, receipts)
        rows.insert(2, {"event": rv.RECEIPT_KIND, "ts": "2026-09-13T00:00:05Z", "actor": "talos-t76",
                        "data": stale})  # other bytes: filtered, never a retained pass
        code, text = self.ship(rows)
        self.assertEqual(code, 0, text)
        self.assertIn("full-validator, cold-walk pass on it", text)
        self.assertIn("external-test NOT APPLICABLE", text)
        self.assertIn("release-harness EXCUSED, NOT VERIFIED, by mike-maziarz", text)

    def test_no_on_an_agreeing_duplicate_pass_in_the_resolvers_words(self):
        selection = _selection()
        receipts, _stale = _mixed_receipts(selection)
        code, text = self.ship(self.rows(selection, receipts + [_duplicate_pass()]))
        self.assertEqual(code, 1, text)
        self.assertIn("more than one PASSING receipt", text)

    def test_a_malformed_frozen_policy_is_no_not_legacy(self):
        """Argus, step 7 Q1: 'malformed is not "no policy" and cannot fall back
        to legacy'. Three shapes the freeze never writes, each refused by name."""
        selection = _selection()
        shapes = (
            ("policy", "narrow", "policy is str, not a mapping"),
            ("policy", dict(_mapping(selection), selected_instruments="full-validator"),
             "selected_instruments is not a list of instrument names"),
            ("policy_binding_sha256", "not-a-digest", "policy_binding_sha256 is not a 64-hex digest"),
        )
        for key, value, expected in shapes:
            with self.subTest(key=key, value=value):
                rows = self.rows(selection, _receipts_for(selection))
                for r in rows:
                    if r["event"] == "tropo.release.package_frozen":
                        r["data"][key] = value
                code, text = self.ship(rows)
                self.assertEqual(code, 1, text)
                self.assertIn(expected, text)
                self.assertIn("malformed is not 'no policy'", text)

    def test_no_frozen_policy_keeps_the_fixed_four(self):
        selection = _selection()
        code, text = self.ship(self.rows(None, _receipts_for(selection)))
        # Without a frozen policy the judge wants four, and the two claim-policy
        # rows are unbacked: nothing in the journal says those instruments were
        # excluded, and the doors refuse such a journal, so the judge does too
        # (sa.skeptic record 152, mutation X3: a retired policy must not go on
        # deciding the selected set). The pre-F1 reader says it in its words.
        self.assertEqual(code, 1, text)
        self.assertIn("external-test, cold-walk is required by this release's selected set "
                      "(full-validator, release-harness, external-test, cold-walk)", text)
        self.assertIn("claim-policy NOT APPLICABLE row", text)
        four = [_receipt(name) for name in rv.INSTRUMENTS]
        code, text = self.ship(self.rows(None, four))
        self.assertEqual(code, 0, text)
        self.assertIn("full-validator, release-harness, external-test, cold-walk pass on it", text)
        code, text = self.ship(self.rows(None, four[:3]))
        self.assertEqual(code, 1, text)
        self.assertIn("no receipt for cold-walk on run", text)

    def test_a_matching_supersession_retires_the_frozen_policy(self):
        """sa.skeptic record 152, mutation X3: once `package_superseded` names the
        active freeze, its policy no longer decides the selected set."""
        selection = _selection()
        rows = self.rows(selection, _receipts_for(selection))
        rows.append({"event": "tropo.release.package_superseded", "ts": "2026-09-13T01:30:00Z",
                     "actor": "talos-t76",
                     "data": {"release_run_uid": RUN, "old_package_sha256": self.digest,
                              "reason": "re-freeze pending"}})
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        # Retired policy → the fixed four govern → the two policy rows contradict them.
        self.assertIn("external-test, cold-walk is required by this release's selected set "
                      "(full-validator, release-harness, external-test, cold-walk)", text)

    def test_a_supersession_naming_no_active_freeze_is_no_as_both_doors_are(self):
        """sa.skeptic record 152 objection 4: `active_frozen_payload` raises
        PackageRefusal on a supersession that matches nothing; the shadow judge
        must not keep the freeze it failed to retire and say GO."""
        selection = _selection()
        rows = self.rows(selection, _receipts_for(selection))
        rows.append({"event": "tropo.release.package_superseded", "ts": "2026-09-13T01:30:00Z",
                     "actor": "talos-t76",
                     "data": {"release_run_uid": RUN, "old_package_sha256": "e" * 64,
                              "reason": "wrong freeze"}})
        code, text = self.ship(rows)
        self.assertEqual(code, 1, text)
        self.assertIn("a package_superseded row names eeeeeeeeeeee but the active freeze is", text)
        self.assertIn("the freeze and fire doors refuse this journal", text)


class TheDoorsAreWired(unittest.TestCase):
    """Cases 28 (wiring half), 29 and 33."""

    def test_the_fire_door_asks_the_frozen_policy_check_before_the_gate(self):
        fire = _function_source(PUBLISH, "require_ac7_receipt_set")
        self.assertIn("release_applicability.frozen_policy_refusal(", fire)
        self.assertIn("if frozen_refusal:\n            raise PublishError(frozen_refusal)", fire,
                      "the check is asked AND its answer refuses the fire")
        self.assertIn("release_verify.assert_policy_unchanged(bound_mapping, selection)", fire)
        self.assertLess(fire.index("frozen_policy_refusal("), fire.index("assert_ready_to_publish("))
        self.assertLess(fire.index("active_frozen_payload("), fire.index("frozen_policy_refusal("))

    def test_the_freeze_retry_asks_the_same_helper(self):
        decide = _function_source(FREEZE, "decide")
        self.assertIn("release_applicability.frozen_policy_refusal(", decide)

    def test_the_fire_prints_the_grouped_disclosure_and_the_derived_summary(self):
        fire = _function_source(PUBLISH, "require_ac7_receipt_set")
        self.assertIn("release_verify.disclosure_lines(resolved)", fire)
        self.assertIn("release_verify.verdict_summary(resolved, package_sha256)", fire)

    def test_neither_door_says_four_instruments_any_more(self):
        """The immutable frozen event's own note included (sa.skeptic record 152 P2):
        `_frozen_event_body` wrote 'all four instrument receipts' under a policy
        that had just excluded some of them."""
        for path, name in ((PUBLISH, "require_ac7_receipt_set"), (FREEZE, "decide"),
                           (FREEZE, "_frozen_event_body")):
            source = _function_source(path, name)
            self.assertNotIn("four instruments passed", source, path.name)
            self.assertNotIn("all four instrument", source, path.name)

    def test_the_release_entry_validator_reads_the_bound_selection(self):
        """The 5b seam, flipped: step 7 owns it now."""
        source = _source(TOOLS / "lib" / "release_capsule_contract.py")
        self.assertIn("selection_from_verified_binding(binding)", source)
        self.assertIn("selection_gate_kwargs(selection)", source)

    def test_the_two_locked_texts_say_the_selected_set(self):
        """Argus's step 7 direction: "one receipt each passing" and "every
        excluded instrument one policy row" omitted the human excusal and the
        preserved optional PASS; no row counting, no implying every selected
        instrument ran."""
        node = _source(NODE)
        self.assertNotIn("exactly four instrument receipts exist", node)
        self.assertNotIn("selected instruments each have exactly one passing receipt", node)
        self.assertIn("to one valid passing receipt or to the explicit human excusal", node)
        self.assertIn("any standing valid PASS or EXCUSED on it preserved", node)
        self.assertIn("nothing counts history rows or implies every selected instrument ran", node)
        capsule = _source(CAPSULE)
        self.assertNotIn("until all four live Verify instruments have exactly one ACCEPTED receipt each", capsule)
        self.assertNotIn("has exactly one ACCEPTED receipt, each instrument", capsule)
        self.assertIn("to one ACCEPTED receipt or to the explicit human EXCUSED disposition", capsule)
        self.assertIn("no unresolved FAIL is erased", capsule)


if __name__ == "__main__":
    unittest.main()
