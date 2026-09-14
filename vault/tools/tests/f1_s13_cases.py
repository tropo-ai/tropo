#!/usr/bin/env python3
"""F1 build-plan step 13 — AC7's composed adoption cases: the real lock, the real bootstrap,
a real candidate row, a retained scenario record, and the engine's `adopt-candidate-evidence`
verb driven through `main()` in a subprocess, read back from the journal and the vault.

WHY THROUGH main(). Argus's 14b review (156) found three P1s that lived between a payload
helper and the journal, in a step whose helper-level proofs were all green. Step 13 adds a
WRITER, so every case here drives the production entry point on a locked, bootstrapped
scratch release and reads the world back — the journal rows, the governed wrapper entry,
the pointer, the harness-receipt checker's own answer — rather than calling the helper.

THE WORLD is f1_s7_cases' ComposedStudio (the template's studio, a [patch] plan, the one
ledger substitution), plus what adoption reaches that the lock never did: the trigger
(`tropo-candidate-rehearsal.py`, loaded by the engine by path from ITS tools directory, so
it must be in the temp copy), the harness-receipt checker, and two registered principals —
the binding actor and the attempt's executor — because adoption resolves both through the
shared identity helper and refuses a raw label. Under this world release-harness is
SELECTED and unqualified, so the binding's effective_return_mode is `calendar`: the
AC6/AC8 chain's exact shape, where a fresh-context PASS is insufficient.

A MIXIN, NOT A TestCase: `test_release_claims_f1.py`'s `ReleaseComposition` mixes it in, so
AC7's locked command runs it. Running this file directly runs it alone.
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

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
for _path in (str(TOOLS), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import temp_studio  # noqa: E402
import f1_s7_cases as s7  # noqa: E402
import test_f1_step11_scenario as s11w  # noqa: E402  (World: a passing box + artifacts, as a real run leaves them)
from lib import candidate_agent_adapter as ada  # noqa: E402
from lib import candidate_scenario as cs  # noqa: E402
from lib import release_verify as rv  # noqa: E402

INSTRUMENT = "release-harness"
HARNESS_NODE = rv.INSTRUMENT_NODES[INSTRUMENT]
#: The principal that RAN the candidate attempt; never the binding actor.
EXECUTOR = "rehearsal-runner"
#: Tools adoption reaches that the lock gesture never did.
ADOPTION_TOOLS = ("tropo-candidate-rehearsal.py", "tropo-check-harness-receipt.py")

#: The S7 driver's closing branch; the step 13 phases are spliced in front of it.
DRIVER_TAIL = 'else:\n    sys.exit("unknown phase " + phase)'
S13_PHASES = r'''elif phase == "receipt":
    #: Plant one receipt for an instrument through the ONE writer — the standing
    #: FAIL a rule must see, in the instrument's legal execution mode.
    runtime = engine()
    from lib import release_verify as rv
    activation, run, folder = resolved(runtime)
    node = rv.INSTRUMENT_NODES[args[0]]
    wrote = runtime.emit_release_verification_receipt(
        folder, run, node, ACTOR, args[1],
        execution_mode=rv.REQUIRED_EXECUTION_MODES[args[0]][0],
        evidence_ref="f1-s13-planted-" + args[1])
    print("planted" if wrote else "nothing")
elif phase == "check-harness":
    #: The harness-receipt checker, the reader the fire trusts, asked in its own words.
    checker = load("harness_checker", "tropo-check-harness-receipt.py")
    runtime = engine()
    activation, run, folder = resolved(runtime)
    try:
        print(json.dumps(checker.check(activation)))
    except checker.HarnessEvidenceRefusal as exc:
        print(json.dumps({"refused": str(exc)}))
'''


def _trigger_module():
    spec = importlib.util.spec_from_file_location("f1_s13_trigger", TOOLS / "tropo-candidate-rehearsal.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["f1_s13_trigger"] = module
    spec.loader.exec_module(module)
    return module


def principal_uid_for(name: str) -> str:
    """The uid `seed_principal` mints for a name — deterministic, so a fixture record can
    carry the executor's canonical identity (727) before the studio resolves it."""
    return hashlib.sha256(f"f1-s13-principal:{name}".encode()).hexdigest()[:8]


def seed_principal(files: Path, name: str) -> str:
    """A registered, active principal the shared identity helper resolves by exact name."""
    uid = principal_uid_for(name)
    (files / f"{uid}.md").write_text(
        "\n".join([
            "---", f"uid: {uid}", "type: principal", "principal_class: agent-executive",
            "subtype: agent", f"title: {name} (composed fixture principal)", f"name: {name}",
            f"principal: {uid}", "state: active", "status: active", f"owner: {uid}",
            "schema_version: 2", "---", f"# {name}", "",
        ]), encoding="utf-8")
    return uid


class AdoptionFixture:
    """A retained candidate attempt beside a composed run: evidence directory, scenario
    record, discovery manifest — each knob spoils exactly one thing."""

    def __init__(self, testcase: unittest.TestCase, studio: s7.ComposedStudio, candidate_sha256: str):
        self.testcase = testcase
        self.studio = studio
        self.sha = candidate_sha256
        self.cr = _trigger_module()
        self.contract_version = rv.contract_version_for(INSTRUMENT)
        self.record_sha = ""

    def prepare(self, *, coverage: str = "calendar-return", candidate_sha256: str | None = None,
                executor: str = EXECUTOR, spoil=None, attempt_id: str = "a1", world_setup=None) -> Path:
        #: OUTSIDE the scratch studio: the engine loads the trigger from the studio's own
        #: tools copy, whose STUDIO_ROOT is that studio, and the structural checker refuses
        #: a workspace inside it (§5: the real Studio is never a fixture target). The world
        #: is test_f1_step11_scenario's: a mutable box carrying the candidate's readers, a
        #: Studio identity, activation runs, lineage, a letter and a ring of events, with
        #: corroborated results per turn, drains and the retirement audit — what a real run leaves behind, so the
        #: structural checker AND the stage verifier both pass on it.
        base = Path(tempfile.mkdtemp(prefix="f1-s13-attempts-")).resolve()
        self.testcase.addCleanup(shutil.rmtree, base, True)
        world = s11w.World(self.testcase, self.cr, base / attempt_id)
        if world_setup is not None:
            world_setup(world)
        self.world = world
        root = world.art
        record = json.loads(json.dumps(world.record))
        #: the ORIGINAL executor, bound in the record at admission (727): the composed studio's
        #: registered principal for the runner, never the adopter and never a persona
        record["execution"] = {"executor_principal_uid": principal_uid_for(executor), "executor": executor}
        record["candidate_sha256"] = candidate_sha256 or self.sha
        record["release_run_uid"] = self.studio.run_uid
        record["scenario_version"] = self.contract_version
        record["outcome"]["return_coverage"] = coverage
        if coverage == "calendar-return":
            record["times"]["requested_return_date"] = "2026-09-12"
            record["times"]["actual_return_at"] = "2026-09-12T09:50:00Z"
        # the artifact rows the orchestrator would list: transcript, report, retained lineage
        # and letter, every agent result with its role and stage
        (root / cs.TRANSCRIPT_NAME).write_text('{"kind":"run-start"}\n', encoding="utf-8")
        (root / cs.REPORT_NAME).write_text("# report\n", encoding="utf-8")
        cs._retain_box_facts(world.mutable, root)
        lister = cs.ScenarioRun(world.box, ada.FakeAdapter(),
                                cs.ScenarioInputs(self.sha, self.contract_version, "calendar", "gpt-6-codex"))
        lister.results = {stage: {cs.turn_key(role, turn): {} for role, turn in cs.STAGE_TURNS[stage]}
                          for stage in cs.STAGES}
        record["artifacts"] = lister._artifact_rows()
        if spoil is not None:
            spoil(record)
        record_path = root / self.cr.SCENARIO_RECORD_NAME
        record_path.write_text(json.dumps(record), encoding="utf-8")
        self.record_path = record_path
        self.record_sha = hashlib.sha256(record_path.read_bytes()).hexdigest()
        claimed = "calendar" if coverage == "calendar-return" else "fresh-context"
        manifest = {"schema_version": 1, "attempts": [{
            "attempt_id": attempt_id,
            "candidate_sha256": candidate_sha256 or self.sha,
            "scenario_version": self.contract_version,
            "coverage": claimed, "passed": True, "adapter_kind": "real", "status": "completed",
            "started_at": record["times"]["started_at"], "completed_at": record["times"]["completed_at"],
            "executor": executor,
            "evidence_dir": str(root),
            "record_sha256": self.record_sha,
        }]}
        path = self.studio.run_dir / self.cr.ATTEMPTS_MANIFEST_NAME
        path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return path

    # -- reading the world back ----------------------------------------------------

    def harness_receipts(self) -> list:
        return [row for row in self.studio.rows()
                if row.get("event") == rv.RECEIPT_KIND
                and (row.get("data") or {}).get("instrument") == INSTRUMENT]

    def wrappers(self) -> list:
        """Every governed test-run entry with candidate-only origin in the scratch vault."""
        found = []
        for path in sorted(self.studio.files.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            if "type: test-run" in text and "origin: candidate-only" in text:
                found.append(path.stem)
        return found

    def adopt(self, *extra, expect=None):
        return self.studio.run("cli", *extra, "adopt-candidate-evidence", INSTRUMENT, expect=expect)


class AdoptionCases:
    """AC7's composed half of step 13. Mixed into `ReleaseComposition`."""

    def composed_for_adoption(self, *, qualified_harness=False):
        studio = s7.ComposedStudio(self)
        for name in ADOPTION_TOOLS:
            shutil.copy2(temp_studio.REAL_TOOLS / name, studio.root / "vault" / "tools" / name)
        # Optional red-before source selection affects only this disposable
        # toolchain; the reviewed source checkout is never rewritten.
        import os
        baseline = os.environ.get('F1_ADOPTION_SOURCE_ROOT')
        if baseline:
            for name in ('9e7003b1.py', 'tropo-check-harness-receipt.py'):
                shutil.copy2(Path(baseline)/'vault/tools'/name, studio.root/'vault/tools'/name)
        driver = studio.driver.read_text(encoding="utf-8")
        self.assertEqual(driver.count(DRIVER_TAIL), 1, "the S7 driver's closing branch moved; re-anchor")
        driver = driver.replace(DRIVER_TAIL, S13_PHASES + DRIVER_TAIL)
        if qualified_harness:
            driver = driver.replace('def load(alias, filename):',
                'LEDGER = LEDGER | frozenset({"release-harness"})\n\ndef load(alias, filename):', 1)
        studio.driver.write_text(driver, encoding="utf-8")
        seed_principal(studio.files, s7.ACTOR)
        seed_principal(studio.files, EXECUTOR)
        studio.lock()
        studio.bootstrap()
        sha = studio.run("candidate").stdout.strip().splitlines()[-1]
        self.assertRegex(sha, r"^[0-9a-f]{64}$")
        return studio, sha

    def _refused(self, fixture: AdoptionFixture, *needles: str, extra=()) -> None:
        before = len(fixture.studio.rows())
        proc = fixture.adopt(*extra, expect=None)
        said = (proc.stdout or "") + (proc.stderr or "")
        self.assertNotEqual(proc.returncode, 0, said[-1500:])
        for needle in needles:
            self.assertIn(needle, said)
        self.assertEqual(len(fixture.studio.rows()), before, "a refusal writes nothing to the journal")
        self.assertEqual(fixture.harness_receipts(), [])
        self.assertEqual(fixture.wrappers(), [], "a refusal mints nothing")
        self.assertFalse((fixture.studio.run_dir / "candidate-adoption.json").exists())

    # -- the writer, through main() -------------------------------------------------

    def test_the_real_verb_adopts_one_attempt_as_an_attestation_and_a_retry_changes_nothing(self):
        """Case 43. Lock → bootstrap → candidate → a calendar-return attempt whose record
        passes the complete checker → `adopt-candidate-evidence release-harness` through
        main(). The journal gains exactly ONE release-harness receipt: pass, agent mode,
        origin candidate-only, the ORIGINAL executor and times, the binding actor as
        attester, evidence_ref naming a minted test-run wrapper that the harness-receipt
        checker resolves on its own. A retry says already_adopted and changes nothing —
        no second row, no second wrapper.

        Mutation that must turn it red: drop `attestation=` from the writer call in
        action_adopt_candidate_evidence (the receipt then carries the adopter's name and
        clock: a rewrite of evidence).

        GATED, honestly: until step 11's actual stage verifier exists the qualifying
        seam refuses (Argus, 720), so this success path is skipped by name rather than
        shown green on schema facts. The case beside it proves the refusal."""
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        if not fixture.cr.QUALIFYING_VERIFIER_AVAILABLE:
            self.skipTest("adoption's success path waits for step 11's actual stage verifier "
                          "(QUALIFYING_VERIFIER_AVAILABLE is False); the refusal is proven beside this case")
        fixture.prepare(coverage="calendar-return")
        before = len(studio.rows())

        adopted = fixture.adopt(expect=None)
        self.assertEqual(adopted.returncode, 0, adopted.stderr)
        out = adopted.stdout
        self.assertIn(f"adopted:{INSTRUMENT}@{sha[:12]}", out)
        receipts = fixture.harness_receipts()
        self.assertEqual(len(receipts), 1, "one receipt, once")
        data = receipts[0]["data"]
        self.assertEqual(data["verdict"], "pass")
        self.assertEqual(data["execution_mode"], "agent")
        self.assertEqual(data["origin"], "candidate-only")
        self.assertEqual(data["executor_or_attester"], EXECUTOR, "the ORIGINAL executor, never the adopter")
        self.assertEqual(data["attested_by"], s7.ACTOR)
        self.assertEqual((data["started_at"], data["completed_at"]),
                         ("2026-09-12T09:00:00Z", "2026-09-12T10:00:00Z"), "the ORIGINAL times")
        self.assertEqual(data["candidate_sha256"], sha)
        self.assertEqual(data["scenario_version"], fixture.contract_version)
        self.assertEqual(data["attempt_id"], "a1")
        self.assertEqual(data["candidate_attempt_ref"]["record_sha256"], fixture.record_sha)
        self.assertEqual(len(studio.rows()), before + 1, "exactly one row was appended")

        wrapper_uid = data["evidence_ref"]
        self.assertEqual(fixture.wrappers(), [wrapper_uid], "one governed wrapper, and it is the one cited")
        fm = studio.frontmatter(wrapper_uid)
        self.assertEqual(fm["type"], "test-run")
        self.assertEqual(fm["owner"], "sa.release-test-harness")
        self.assertEqual(fm["executed_by"], EXECUTOR)
        self.assertEqual(fm["attested_by"], s7.ACTOR)
        self.assertEqual(str(fm["package_sha256"]), sha)
        self.assertEqual(str(fm["release_pipeline_run_uid"]), studio.run_uid)
        self.assertEqual(fm["origin"], "candidate-only")
        self.assertEqual(fm["candidate_attempt_ref"]["record_sha256"], fixture.record_sha)
        self.assertEqual(fm["return_coverage"], "calendar-return")
        self.assertEqual(fm["evidence_for_instruments"], [INSTRUMENT])
        pointer = json.loads((studio.run_dir / "candidate-adoption.json").read_text(encoding="utf-8"))
        self.assertEqual(pointer, {f"a1:{fixture.record_sha}": wrapper_uid})

        checked = json.loads(studio.run("check-harness").stdout.strip().splitlines()[-1])
        self.assertNotIn("refused", checked, checked)
        self.assertEqual(checked["candidate_sha256"], sha)
        self.assertEqual(checked["evidence"]["uid"], wrapper_uid)

        again = fixture.adopt().stdout
        self.assertIn(f"already_adopted:{INSTRUMENT}@{sha[:12]}", again)
        self.assertEqual(len(studio.rows()), before + 1, "a retry appends nothing")
        self.assertEqual(fixture.wrappers(), [wrapper_uid], "a retry mints nothing")

        # The harness gate keeps reading the RETAINED record behind the attestation: edit it
        # and the gate refuses; remove it and the gate names it unavailable. The receipt and
        # the wrapper are untouched — the evidence moved, and the gate says so.
        record_path = fixture.record_path
        original = record_path.read_bytes()
        record_path.write_bytes(original + b"\n")
        refused = json.loads(studio.run("check-harness").stdout.strip().splitlines()[-1])
        self.assertIn("changed after it was adopted", refused.get("refused", ""), refused)
        record_path.unlink()
        gone = json.loads(studio.run("check-harness").stdout.strip().splitlines()[-1])
        self.assertIn("unavailable, not verified", gone.get("refused", ""), gone)
        record_path.write_bytes(original)
        restored = json.loads(studio.run("check-harness").stdout.strip().splitlines()[-1])
        self.assertNotIn("refused", restored, restored)
        studio.assert_production_untouched()

    # -- the refusals, each through main(), each writing nothing ------------------------

    def test_adoption_refuses_while_actual_stage_verification_is_unavailable(self):
        """Case 43b — Argus, 720: a structurally whole record passes the checker, every rule
        the operator can act on is satisfied (bytes, coverage, independence, history), and
        the qualifying seam still refuses by name because the actual stage verifier is not
        in this build. Nothing is written, nothing is minted. When step 11 lands the
        verifier, this case flips to a skip and the success case beside it takes over."""
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        if fixture.cr.QUALIFYING_VERIFIER_AVAILABLE:
            self.skipTest("the actual stage verifier is available; the success case proves the writer")
        fixture.prepare(coverage="calendar-return")
        self._refused(fixture, "does not QUALIFY as release-harness evidence",
                      "actual stage verification for f1-three-agent.1 is not available in this build",
                      "no receipt is written on schema facts")

    def test_a_fresh_context_pass_cannot_fulfill_the_calendar_the_binding_requires(self):
        """Case 44 — §6's AC6/AC8 chain: "CI fresh-context PASS followed by calendar-required
        adoption: the old evidence must be rejected as insufficient." The binding's
        effective_return_mode is calendar here (first run), so a fresh-context attempt is
        named and refused, and nothing is written."""
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare(coverage="fresh-context-return")
        self._refused(fixture, "no eligible candidate-only attempt", "calendar coverage required",
                      "cannot fulfill calendar mode")

    def test_evidence_for_other_bytes_never_transfers(self):
        """Case 45 — §6: "No results transfer between different bytes." """
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare(candidate_sha256="c" * 64)
        self._refused(fixture, "different bytes")

    def test_a_record_with_a_failed_stage_is_refused_by_the_complete_checker(self):
        """Case 46 — decision 3: adapter success alone is insufficient; the selector accepts
        the manifest row (passed, real, completed) and the CHECKER refuses the record."""
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare(spoil=lambda r: r["stages"]["retirement"].__setitem__("verdict", "fail"))
        self._refused(fixture, "does not pass the complete checker", "stage 'retirement' ended 'fail'")

    def test_a_whole_record_whose_facts_are_false_does_not_qualify(self):
        """Case 44b — Argus, 720: "an empty structural error list must not authorize
        adoption." The record is WHOLE — every listed artifact present and hashed, the
        retained lineage copy untouched — so the structural checker passes; but the
        successor's birth is gone from the MUTABLE box's lineage, which is the fact the
        qualifying verifier reads. Adoption refuses on the fact, by name, and writes
        nothing. This is the seam 720's four probes went through."""
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare(coverage="calendar-return")
        lineage = fixture.world.mutable / "agents" / "cal" / "lineage.jsonl"
        rows = [line for line in lineage.read_text(encoding="utf-8").splitlines() if '"C2"' not in line]
        lineage.write_text("\n".join(rows) + "\n", encoding="utf-8")
        record = json.loads(fixture.record_path.read_text(encoding="utf-8"))
        self.assertEqual(fixture.cr.check_scenario_record(
            record, fixture.record_path.parent, candidate_sha256=sha, scenario_version=fixture.contract_version),
            [], "the structural checker still passes: the record is whole")
        self._refused(fixture, "does not QUALIFY as release-harness evidence",
                      "records no birth after the retirement")

    def test_a_manifest_claiming_more_coverage_than_its_record_proves_is_refused(self):
        """Case 44c — the manifest is a reference, the record is the evidence: an attempt
        registered as calendar coverage whose retained record proves only a fresh-context
        return is eligible to the selector (the manifest says calendar) and refused by the
        writer, by name, with nothing written."""
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare(coverage="calendar-return",
                        spoil=lambda record: record["outcome"].update(return_coverage="fresh-context-return"))
        self._refused(fixture, "claims 'calendar' coverage in the manifest",
                      "its record proves 'fresh-context-return'", "the record is the evidence")

    def test_the_binding_actor_may_not_be_the_executor(self):
        """Case 47 — anti-self-certification beside the existing check: the executor and the
        actor resolve to the same registered principal → refused."""
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare(executor=s7.ACTOR)
        self._refused(fixture, "self-attestation refused")

    def test_an_unresolved_fail_on_the_instrument_stays_unresolved(self):
        """Case 48 — §2/§6: a standing FAIL blocks; adoption is never written over it."""
        studio, sha = self.composed_for_adoption()
        self.assertIn("planted", studio.run("receipt", INSTRUMENT, "fail").stdout)
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare()
        before = len(studio.rows())
        proc = fixture.adopt(expect=None)
        said = (proc.stdout or "") + (proc.stderr or "")
        self.assertNotEqual(proc.returncode, 0, said[-1500:])
        self.assertIn("unresolved FAIL remains unresolved", said)
        self.assertEqual(len(studio.rows()), before)
        self.assertEqual([r["data"]["verdict"] for r in fixture.harness_receipts()], ["fail"])
        self.assertEqual(fixture.wrappers(), [])

    def test_a_dry_run_says_what_it_would_do_and_writes_nothing(self):
        """Case 49 — --dry-run diverges only at the write: the whole gauntlet runs, then
        the report; no row, no wrapper, no pointer."""
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare()
        before = len(studio.rows())
        if fixture.cr.QUALIFYING_VERIFIER_AVAILABLE:
            out = fixture.adopt("--dry-run").stdout
            self.assertIn("would mint", out)
            self.assertIn(EXECUTOR, out)
        else:
            #: the dry run fails exactly where the real run fails: at qualification
            proc = fixture.adopt("--dry-run", expect=None)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("does not QUALIFY", (proc.stdout or "") + (proc.stderr or ""))
        self.assertEqual(len(studio.rows()), before)
        self.assertEqual(fixture.wrappers(), [])
        self.assertFalse((studio.run_dir / "candidate-adoption.json").exists())


    def _adoption_snapshot(self, studio):
        """All durable source/index/journal surfaces; ignore Python import caches."""
        paths=list(studio.files.glob('*.md')) + list(studio.root.glob('vault/00-index*'))
        paths += list(studio.run_dir.glob('*'))
        return {str(p.relative_to(studio.root)):p.read_bytes() for p in paths if p.is_file()}

    def test_discovery_executor_cannot_override_original_execution_or_alias_independence(self):
        studio,sha=self.composed_for_adoption()
        fixture=AdoptionFixture(self,studio,sha)
        manifest=fixture.prepare(executor=s7.ACTOR)
        original=fixture.record_path.read_bytes()
        data=json.loads(manifest.read_text());data['attempts'][0]['executor']=EXECUTOR
        manifest.write_text(json.dumps(data))
        before=self._adoption_snapshot(studio)
        result=fixture.adopt(expect=None)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('original canonical execution identity',result.stderr)
        self.assertEqual(before,self._adoption_snapshot(studio));self.assertEqual(original,fixture.record_path.read_bytes())
        data['attempts'][0]['executor']=principal_uid_for(s7.ACTOR)
        manifest.write_text(json.dumps(data));before=self._adoption_snapshot(studio)
        result=fixture.adopt(expect=None)
        self.assertNotEqual(result.returncode,0);self.assertIn('self-attestation',result.stderr)
        self.assertEqual(before,self._adoption_snapshot(studio))

    def test_missing_original_execution_is_not_retroactively_qualified(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha)
        fixture.prepare(spoil=lambda r:r.pop('execution'))
        before=self._adoption_snapshot(studio);result=fixture.adopt(expect=None)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('execution',result.stderr)
        self.assertEqual(before,self._adoption_snapshot(studio))

    def test_changed_underlying_artifact_or_mutable_proof_refuses_harness_reader(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha)
        fixture.prepare();self.assertEqual(fixture.adopt(expect=None).returncode,0)
        record=json.loads(fixture.record_path.read_text())
        artifact=next(a for a in record['artifacts'] if a.get('kind')=='agent-result')
        paths=[fixture.record_path.parent/artifact['path']]
        mutable=Path(record['workspace']['mutable'])
        paths.append(next((mutable/'agents').rglob('lineage.jsonl')))
        for path in paths:
            original=path.read_bytes();path.write_bytes(original+b'\nchanged after adoption\n')
            output=json.loads(studio.run('check-harness').stdout.strip().splitlines()[-1])
            self.assertIn('refused',output,output)
            path.write_bytes(original)
        self.assertNotIn('refused',json.loads(studio.run('check-harness').stdout.strip().splitlines()[-1]))

    def test_consumed_body_file_and_output_mtime_change_refuse_reader_and_replay(self):
        import os
        for kind in ('body-file', 'last-message-mtime'):
            with self.subTest(kind=kind):
                studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha)
                files={}
                def companion(world):
                    reply=next(e for e in world.events if e['type']=='tropo.message.replied')
                    path=world.mutable/'vault/events/files/reply.md';path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_text(reply['data'].get('body') or 'Actual reply body.\n')
                    reply['data']['body']='';reply['data']['body_file']='vault/events/files/reply.md'
                    world._write_stream();files['body']=path
                fixture.prepare(world_setup=companion if kind=='body-file' else None)
                baseline=fixture.adopt(expect=None)
                self.assertEqual(baseline.returncode,0,baseline.stderr)
                self.assertNotIn('refused',json.loads(studio.run('check-harness').stdout.strip().splitlines()[-1]))
                if kind=='body-file':
                    path=files['body'];original=path.read_bytes();path.write_text('')
                else:
                    path=fixture.record_path.parent/'results/boot/po'/ada.FINAL_OUTPUT_NAME
                    stat=path.stat();os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns+60_000_000_000))
                before=self._adoption_snapshot(studio)
                read=json.loads(studio.run('check-harness').stdout.strip().splitlines()[-1])
                result=fixture.adopt(expect=None)
                with self.subTest(surface='reader'):
                    self.assertIn('refused',read,read)
                with self.subTest(surface='replay'):
                    self.assertNotEqual(result.returncode,0,result.stdout)
                    self.assertEqual(before,self._adoption_snapshot(studio))
                if kind=='body-file':path.write_bytes(original)
                else:os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
                self.assertNotIn('refused',json.loads(studio.run('check-harness').stdout.strip().splitlines()[-1]))

    def test_retry_validates_wrapper_pointer_and_current_failure_history(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha)
        fixture.prepare();self.assertEqual(fixture.adopt(expect=None).returncode,0)
        uid=fixture.harness_receipts()[0]['data']['evidence_ref'];path=studio.files/(uid+'.md')
        original=path.read_bytes();path.write_text(path.read_text().replace('executed_by: '+EXECUTOR,'executed_by: '+s7.ACTOR))
        result=fixture.adopt(expect=None);self.assertNotEqual(result.returncode,0);self.assertIn('replay refused',result.stderr)
        path.write_bytes(original)
        pointer=studio.run_dir/'candidate-adoption.json';old_pointer=pointer.read_bytes();pointer.write_text('{}')
        self.assertEqual(fixture.adopt(expect=None).returncode,0)
        self.assertEqual(json.loads(pointer.read_text()),json.loads(old_pointer))
        corrupted=json.loads(old_pointer);corrupted[next(iter(corrupted))]=studio.activation_uid
        pointer.write_text(json.dumps(corrupted))
        self.assertNotEqual(fixture.adopt(expect=None).returncode,0);pointer.write_bytes(old_pointer)
        studio.run('receipt',INSTRUMENT,'fail');before=self._adoption_snapshot(studio)
        result=fixture.adopt(expect=None);self.assertNotEqual(result.returncode,0);self.assertIn('unresolved FAIL',result.stderr)
        self.assertEqual(before,self._adoption_snapshot(studio))

    def _inject_engine(self, studio, lines):
        text=studio.driver.read_text();needle='    return runtime\n'
        self.assertEqual(text.count(needle),1)
        studio.driver.write_text(text.replace(needle,lines+'\n'+needle))
        return text

    def test_changed_proof_between_verification_and_append_writes_no_pass(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha);fixture.prepare()
        before=self._adoption_snapshot(studio)
        self._inject_engine(studio,'''    original_loader = runtime._load_tool_module
    def loader(alias, filename):
        module = original_loader(alias, filename)
        if filename == "tropo-candidate-rehearsal.py":
            original_verify = module.verify_scenario_evidence
            def verify_then_change(*args, **kwargs):
                problems = original_verify(*args, **kwargs)
                if not problems:
                    record, evidence = args[:2]
                    artifact = next(a for a in record["artifacts"] if a.get("kind") == "agent-result")
                    path = evidence / artifact["path"]
                    path.write_bytes(path.read_bytes()+b"changed before append")
                return problems
            module.verify_scenario_evidence = verify_then_change
        return module
    runtime._load_tool_module = loader''')
        result=fixture.adopt(expect=None)
        self.assertNotEqual(result.returncode,0);self.assertIn('changed',result.stderr)
        self.assertEqual(before,self._adoption_snapshot(studio));self.assertEqual(fixture.wrappers(),[])

    def test_interrupted_preparation_reuses_reserved_wrapper_and_original_attestation(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha);fixture.prepare()
        original=self._inject_engine(studio,'''    original_write = runtime.write_vault_entry
    def write_then_stop(*args, **kwargs):
        result = original_write(*args, **kwargs)
        raise SystemExit(86)
    runtime.write_vault_entry = write_then_stop''')
        result=fixture.adopt(expect=None);self.assertEqual(result.returncode,86,result.stderr)
        self.assertEqual(len(fixture.wrappers()),1);self.assertEqual(fixture.harness_receipts(),[])
        uid=fixture.wrappers()[0];before=(studio.files/(uid+'.md')).read_bytes()
        studio.driver.write_text(original)
        manifest=studio.run_dir/fixture.cr.ATTEMPTS_MANIFEST_NAME
        original_manifest=manifest.read_bytes();alias=json.loads(original_manifest)
        alias['attempts'][0]['attempt_id']='renamed-same-execution';manifest.write_text(json.dumps(alias))
        rejected=fixture.adopt(expect=None);self.assertNotEqual(rejected.returncode,0)
        self.assertIn('original attempt identity',rejected.stderr);self.assertEqual(fixture.wrappers(),[uid])
        manifest.write_bytes(original_manifest)
        result=fixture.adopt(expect=None);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(fixture.wrappers(),[uid]);self.assertEqual(len(fixture.harness_receipts()),1)
        self.assertEqual((studio.files/(uid+'.md')).read_bytes(),before)
        receipt=fixture.harness_receipts()[0]['data']
        self.assertEqual(receipt['attested_at'],studio.frontmatter(uid)['attested_at'])
        self.assertEqual(fixture.adopt(expect=None).returncode,0)
        self.assertEqual(len(fixture.harness_receipts()),1)

    def test_interrupted_projection_replays_one_receipt_and_repairs_state(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha);fixture.prepare()
        original=self._inject_engine(studio,'''    runtime.write_run_state_json = lambda *a, **kw: (_ for _ in ()).throw(SystemExit(87))''')
        result=fixture.adopt(expect=None);self.assertEqual(result.returncode,87,result.stderr)
        self.assertEqual(len(fixture.harness_receipts()),1);uid=fixture.wrappers()[0]
        receipt=fixture.harness_receipts()[0]
        studio.driver.write_text(original)
        self.assertEqual(fixture.adopt(expect=None).returncode,0)
        self.assertEqual(fixture.harness_receipts(),[receipt]);self.assertEqual(fixture.wrappers(),[uid])
        self.assertTrue((studio.run_dir/'run.state.json').is_file())

    def test_original_executor_alias_in_manifest_is_accepted_without_relabeling(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha)
        manifest=fixture.prepare();data=json.loads(manifest.read_text())
        original=json.loads(fixture.record_path.read_text())['execution']
        data['attempts'][0]['executor']=original['executor_principal_uid'];manifest.write_text(json.dumps(data))
        result=fixture.adopt(expect=None);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(fixture.harness_receipts()[0]['data']['executor_or_attester'],EXECUTOR)

    def test_not_selected_adoption_refuses_at_actual_cli_without_writes(self):
        studio,sha=self.composed_for_adoption(qualified_harness=True)
        fixture=AdoptionFixture(self,studio,sha);fixture.prepare()
        before=self._adoption_snapshot(studio);result=fixture.adopt(expect=None)
        self.assertNotEqual(result.returncode,0);self.assertIn('not SELECTED',result.stderr)
        self.assertEqual(before,self._adoption_snapshot(studio));self.assertEqual(fixture.wrappers(),[])

    def test_existing_freeze_refuses_before_any_preparation_write(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha);fixture.prepare()
        with (studio.run_dir/'run.jsonl').open('a') as handle:
            handle.write(json.dumps({'event':'tropo.release.package_frozen','data':{'release_run_uid':studio.run_uid,'package_sha256':sha}})+'\n')
        before=self._adoption_snapshot(studio);result=fixture.adopt(expect=None)
        self.assertNotEqual(result.returncode,0);self.assertIn('active package_frozen',result.stderr)
        self.assertEqual(before,self._adoption_snapshot(studio))


class WalkerAdoptionCases:
    """The walker's automatic adoption preparation (design §2, the C3 shape), on the real
    profile's bindings with a recording driver: the walk asks the ONE engine writer exactly
    once at the harness gate when a candidate-attempts.json sits beside the run, never
    otherwise, and a dry walk says what it would do and drives nothing."""

    def _walk(self, studio: s7.ComposedStudio, *, execute: bool, refuse: str = ""):
        #: The verify slot's first binding is full-validator's compare, a tool the scratch
        #: studio does not carry; the composed cases mark it executed through the engine's
        #: own writer (as S5b/S6/S7 do) so the walk reaches the harness gate, which stays
        #: pending — the state the adoption hook is for.
        studio.run("executed", "full-validator")
        studio.run("project")  # the walker reads run.state.json; the receipt alone does not rewrite it
        walker = s7.runner()
        calls = []

        def drive(ctx, sub, uid, extra=None):
            calls.append((sub, uid))
            if refuse and sub == "adopt-candidate-evidence":
                return refuse
            return None

        context = walker.RunContext(vault_root=studio.root, release_plan_uid=s7.PLAN_UID,
                                    run_dir=studio.run_dir, activation_uid=studio.activation_uid)
        outcome = walker.walk(s7.instrument_profile(), base_dir=studio.root / "vault" / "tools",
                              execute=execute, context=context, drive=drive)
        return outcome, calls

    def test_the_walk_prepares_adoption_once_at_the_harness_gate_when_a_manifest_is_present(self):
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare()
        outcome, calls = self._walk(studio, execute=True)
        adoptions = [c for c in calls if c[0] == "adopt-candidate-evidence"]
        self.assertEqual(adoptions, [("adopt-candidate-evidence", INSTRUMENT)],
                         "asked once, at the harness gate, with the instrument name")
        actions = [a for a in outcome.actions if "adopt-candidate-evidence" in (a.command or "")]
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].step_uid, HARNESS_NODE)
        self.assertTrue(actions[0].invoked)
        studio.assert_production_untouched()

    def test_the_walk_never_asks_without_a_manifest(self):
        studio, sha = self.composed_for_adoption()
        outcome, calls = self._walk(studio, execute=True)
        self.assertEqual([c for c in calls if c[0] == "adopt-candidate-evidence"], [])
        self.assertEqual([a for a in outcome.actions if "adopt-candidate-evidence" in (a.command or "")], [])

    def test_a_dry_walk_names_the_adoption_it_would_prepare_and_drives_nothing(self):
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare()
        outcome, calls = self._walk(studio, execute=False)
        self.assertEqual(calls, [], "a dry walk drives nothing")
        would = [a for a in outcome.actions if "would adopt" in (a.description or "")]
        self.assertEqual(len(would), 1)
        self.assertFalse(would[0].invoked)
        self.assertIn("candidate-attempts.json is beside the run", would[0].command)

    def test_a_refused_preparation_halts_the_walk_naming_the_writers_reason(self):
        studio, sha = self.composed_for_adoption()
        fixture = AdoptionFixture(self, studio, sha)
        fixture.prepare()
        outcome, calls = self._walk(studio, execute=True,
                                    refuse="adopt-candidate-evidence refused: no eligible attempt")
        self.assertEqual([c for c in calls if c[0] == "adopt-candidate-evidence"],
                         [("adopt-candidate-evidence", INSTRUMENT)])
        self.assertEqual(outcome.status, "halted")
        self.assertIn("automatic adoption preparation refused", outcome.halted_at.command)
        self.assertIn("no eligible attempt", outcome.halted_at.command)
        self.assertEqual(outcome.halted_at.step_uid, HARNESS_NODE)


    def test_real_walker_preserves_one_adopted_receipt_while_recording_gate_execution(self):
        studio,sha=self.composed_for_adoption();fixture=AdoptionFixture(self,studio,sha);fixture.prepare()
        studio.run('executed','full-validator');studio.run('project')
        walker=s7.runner();calls=[]
        def drive(ctx,sub,uid,extra=None):
            proc=studio.run('cli',sub,uid,*list(extra or []),expect=None)
            calls.append((sub,uid,proc.returncode))
            return None if proc.returncode==0 else (proc.stderr or proc.stdout)[-1500:]
        context=walker.RunContext(vault_root=studio.root,release_plan_uid=s7.PLAN_UID,
            run_dir=studio.run_dir,activation_uid=studio.activation_uid,actor=s7.ACTOR)
        outcome=walker.walk(s7.instrument_profile(),base_dir=studio.root/'vault/tools',execute=True,context=context,drive=drive)
        self.assertIn(('adopt-candidate-evidence',INSTRUMENT,0),calls)
        self.assertIn(('step-complete',HARNESS_NODE,0),calls)
        self.assertEqual(len(fixture.harness_receipts()),1,calls)
        self.assertEqual(fixture.harness_receipts()[0]['data']['origin'],'candidate-only')
        self.assertNotIn('refused',json.loads(studio.run('check-harness').stdout.strip().splitlines()[-1]))
        self.assertTrue(any(e.get('event')=='step_completed' and e.get('step')==HARNESS_NODE for e in studio.rows()))
        studio.assert_production_untouched()


class AdoptionAlone(AdoptionCases, WalkerAdoptionCases, unittest.TestCase):
    """Runs the composed adoption cases by themselves."""


if __name__ == "__main__":
    unittest.main(verbosity=2)
