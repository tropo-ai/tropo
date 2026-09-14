#!/usr/bin/env python3
"""F1 step 11a — the `execute` verb of tropo-candidate-rehearsal.py: §5's scenario on a
sealed candidate archive, behind the host gate, through the orchestrator.

What the verb must do before an agent is ever asked for, in order: the host gate (an
unenabled host is not probed into life — no adapter is constructed, nothing is unpacked);
the archive's own bytes must hash to the candidate identity it is offered as (14a: the ZIP
bytes are the identity); the box is laid out as siblings under an EMPTY fixture root
outside the Studio, with every archive member judged before a byte is written. Only then
the orchestrator runs, and the report's status is the record's verdict — never a pass by
construction. No release receipt is written here; adoption is step 13's.

The wiring case swaps the real adapter class for the fake, which fails closed at boot: the
verb reaches the orchestrator, the record it leaves is on disk and truthful, the pristine
copy hashes as the record says, and the CLI exit codes are the trigger's own. A tripwire
adapter proves the negative cases asked for no agent at all.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import candidate_agent_adapter as ada  # noqa: E402
from lib import candidate_scenario as cs  # noqa: E402
from lib import release_package  # noqa: E402

NOWHERE = "/nonexistent/f1-s11e/codex"
#: a registered principal of this Studio, the runner of these rehearsals (727)
EXECUTOR = "talos"


def _trigger():
    import importlib.util  # noqa: PLC0415
    spec = importlib.util.spec_from_file_location("f1_s11e_trigger", TOOLS / "tropo-candidate-rehearsal.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["f1_s11e_trigger"] = module
    spec.loader.exec_module(module)
    return module


MEMBERS = {
    "START-TROPO.md": "# candidate\n",
    "vault/tools/tropo-check-events.py": "print('the candidate reader')\n",
    "vault/events/streams/.keep": "",
}


def seal(directory: Path, members=None, name: str = "candidate-box.zip"):
    """A small sealed archive and its byte identity (release_package.hash_final_zip)."""
    archive = directory / name
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for member, text in (members or MEMBERS).items():
            zf.writestr(member, text)
    return archive, release_package.hash_final_zip(archive)


class Tripwire(ada.FakeAdapter):
    """An adapter that must never be asked: constructing it is fine, starting it is not."""

    started: list = []

    def start(self, request):
        type(self).started.append((request.stage, request.role))
        raise AssertionError("an agent host was asked for without authorization")


class TheExecuteVerb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cr = _trigger()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s11e-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.archive, self.sha = seal(self.tmp)
        self.root = self.tmp / "fixture"
        Tripwire.started = []
        #: a "reachable" host for the cases past the gate: the env names an executable
        #: (host_state does not run it); the tripwire proves it is never started
        self.env = mock.patch.dict(os.environ, {ada.ENV_EXECUTABLE: NOWHERE})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.trip = mock.patch.object(ada, "CodexAgentAdapter", Tripwire)
        self.trip.start()
        self.addCleanup(self.trip.stop)

    def execute(self, **over):
        fields = dict(archive=self.archive, fixture_root=self.root, candidate_sha256=self.sha,
                      scenario_version=self.cr.SCENARIO_VERSION, required_coverage="fresh-context",
                      release_run_uid=None, return_on_or_after=None, model="scripted-model",
                      timeout_seconds=30.0, allow_execution=True, executable=None, executor=EXECUTOR)
        fields.update(over)
        return self.cr.execute(**fields)

    def test_an_unattributed_or_unresolvable_executor_never_starts(self):
        """727: the runner's canonical principal is bound at admission; a label that does not
        resolve refuses before a byte is unpacked or an agent asked for."""
        for label, reason in (("", "executor-missing"), ("nobody-registered-here", "executor-unresolved")):
            with self.subTest(executor=label):
                with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
                    self.execute(executor=label)
                self.assertEqual(ctx.exception.reason, reason)
                self.assert_nothing_unpacked()
        resolved = self.cr.resolve_executor(EXECUTOR)
        self.assertEqual(resolved["executor"], EXECUTOR)
        self.assertRegex(resolved["executor_principal_uid"], r"^[0-9a-f]{8,12}$")

    def assert_nothing_unpacked(self):
        self.assertFalse((self.root / "pristine" / "START-TROPO.md").exists(), "nothing was unpacked")
        self.assertFalse((self.root / "mutable" / "START-TROPO.md").exists(), "nothing was unpacked")
        self.assertEqual(Tripwire.started, [], "no agent was asked for")

    # -- before any agent -----------------------------------------------------------

    def test_the_host_gate_speaks_first_and_probes_nothing_into_life(self):
        report = self.execute(allow_execution=False)
        self.assertEqual(report["status"], self.cr.STATUS_ACTION_REQUIRED)
        self.assertEqual(report["host_detail"]["reason"], "execution-not-enabled")
        self.assertNotIn("record", report)
        self.assertIn("--allow-execution", report["next_action"])
        self.assert_nothing_unpacked()
        # enabled, but no executable configured or on PATH: still nothing runs
        with mock.patch.dict(os.environ, {ada.ENV_EXECUTABLE: ""}), \
                mock.patch.object(shutil, "which", return_value=None):
            report = self.execute(allow_execution=True)
        self.assertEqual(report["status"], self.cr.STATUS_ACTION_REQUIRED)
        self.assertEqual(report["host_detail"]["reason"], ada.REASON_ADAPTER_MISSING)
        self.assert_nothing_unpacked()

    def test_other_bytes_are_refused_before_anything_is_unpacked(self):
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.execute(candidate_sha256="0" * 64)
        self.assertEqual(ctx.exception.reason, "candidate-archive-mismatch")
        self.assertIn(self.sha[:12], ctx.exception.message, "the archive's real digest is named")
        self.assert_nothing_unpacked()
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.execute(archive=self.tmp / "missing.zip")
        self.assertEqual(ctx.exception.reason, "candidate-archive-missing")
        self.assert_nothing_unpacked()

    def test_an_archive_that_escapes_its_box_is_refused_with_the_box_empty(self):
        escaping = dict(MEMBERS)
        escaping["../escape.txt"] = "outside\n"
        archive, sha = seal(self.tmp, escaping, name="escaping.zip")
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.execute(archive=archive, candidate_sha256=sha)
        self.assertEqual(ctx.exception.reason, "archive-member-escapes")
        self.assertIn("../escape.txt", ctx.exception.message)
        self.assertFalse((self.root / "escape.txt").exists(), "nothing landed outside the box")
        self.assertEqual([p for p in (self.root / "pristine").rglob("*") if p.is_file()], [],
                         "every member is judged before a byte is written")
        self.assertEqual(Tripwire.started, [])

    def test_a_fixture_root_that_is_not_empty_is_refused(self):
        (self.root / "pristine").mkdir(parents=True)
        (self.root / "pristine" / "leftover.txt").write_text("from an earlier run\n", encoding="utf-8")
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.execute()
        self.assertEqual(ctx.exception.reason, "fixture-root-not-empty")
        self.assertFalse((self.root / "pristine" / "START-TROPO.md").exists())
        self.assertEqual(Tripwire.started, [])

    def test_a_fixture_root_inside_the_studio_is_refused_before_a_byte_lands(self):
        inside = self.cr.STUDIO_ROOT / f".f1-s11e-scratch-{os.getpid()}"
        self.addCleanup(shutil.rmtree, inside, True)
        with self.assertRaises(self.cr.RehearsalRefusal):
            self.execute(fixture_root=inside)
        self.assertEqual(list(inside.rglob("START-TROPO.md")), [], "the Studio was not written into")
        self.assertFalse((inside / "pristine").exists(), "the empty layout is not left behind either")
        self.assertEqual(Tripwire.started, [])

    # -- through the orchestrator -----------------------------------------------------

    def test_the_verb_reaches_the_orchestrator_and_the_record_is_what_it_left(self):
        with mock.patch.object(ada, "CodexAgentAdapter", ada.FakeAdapter):
            report = self.execute()
        self.assertEqual(report["status"], self.cr.STATUS_ACTION_REQUIRED, "the fake fails closed at boot")
        self.assertEqual(report["verdict"], "fail")
        self.assertIn("did not pass", report["next_action"])
        self.assertIn("boot", report["next_action"])
        record_path = Path(report["record"])
        self.assertEqual(record_path, self.root / "artifacts" / cs.SCENARIO_RECORD_NAME)
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertEqual(record["outcome"]["verdict"], "fail")
        self.assertEqual(record["adapter"]["kind"], "fake", "the record says which adapter produced it")
        self.assertEqual(record["adapter"]["model"], "scripted-model")
        self.assertEqual(record["candidate_sha256"], self.sha)
        self.assertEqual(record["execution"], self.cr.resolve_executor(EXECUTOR), "the runner, bound at admission")
        self.assertEqual(report["execution"], record["execution"])
        self.assertEqual(record["stages"]["boot"]["verdict"], "fail")
        pristine, mutable = self.root / "pristine", self.root / "mutable"
        self.assertTrue((pristine / "START-TROPO.md").is_file())
        self.assertTrue((mutable / "vault" / "tools" / "tropo-check-events.py").is_file())
        self.assertEqual(record["workspace"]["pristine"], str(pristine))
        self.assertEqual(record["workspace"]["mutable"], str(mutable))
        self.assertEqual(record["workspace"]["pristine_sha256"], cs.sha256_of_tree(pristine),
                         "the pristine copy hashes as the record says")
        self.assertEqual(cs.sha256_of_tree(pristine), cs.sha256_of_tree(mutable),
                         "nothing ran, so the mutable copy is still the candidate")
        self.assertTrue((self.root / "artifacts" / cs.TRANSCRIPT_NAME).is_file())
        self.assertTrue((self.root / "artifacts" / cs.REPORT_NAME).is_file())
        self.assertIsInstance(report["box_ledger"], list)
        self.assertEqual(report["required_coverage"], "fresh-context")
        self.assertEqual(report["mode"], self.cr.classify_mode(None)[0])

    def test_the_cli_exit_codes_and_json_are_the_triggers_own(self):
        cr = self.cr

        def run(*argv):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = cr.main(["execute", "--candidate-archive", str(self.archive), "--fixture-root",
                                str(self.root), "--model", "scripted-model", "--executor", EXECUTOR, "--json", *argv])
            text = out.getvalue().strip()
            return code, (json.loads(text) if text else {})

        code, payload = run("--candidate-sha256", "0" * 64, "--allow-execution")
        self.assertEqual(code, cr.EXIT_REFUSED)
        self.assertEqual(payload["status"], cr.STATUS_REFUSED)
        self.assertEqual(payload["reason"], "candidate-archive-mismatch")
        self.assert_nothing_unpacked()

        code, payload = run("--candidate-sha256", self.sha)
        self.assertEqual(code, cr.EXIT_ACTION_REQUIRED, "an unenabled host is action required, not a refusal")
        self.assertEqual(payload["host_detail"]["reason"], "execution-not-enabled")
        self.assert_nothing_unpacked()

        with mock.patch.object(ada, "CodexAgentAdapter", ada.FakeAdapter):
            code, payload = run("--candidate-sha256", self.sha, "--allow-execution")
        self.assertEqual(code, cr.EXIT_ACTION_REQUIRED)
        self.assertEqual(payload["status"], cr.STATUS_ACTION_REQUIRED)
        self.assertEqual(payload["verdict"], "fail")
        self.assertTrue(Path(payload["record"]).is_file())
        self.assertEqual(len({cr.EXIT_SETTLED, cr.EXIT_ACTION_REQUIRED, cr.EXIT_REFUSED, cr.EXIT_PENDING}), 4)


class TheHostGateReadsTheExecutableOption(unittest.TestCase):
    """f015f753d320, the first real run's first finding (2026-09-13 13:15:59Z): `--executable`
    named the binary on the command line, and the gate, which read only TROPO_CODEX_EXECUTABLE
    and PATH, refused before anything ran. The gate now reads the adapter's order — option,
    variable, PATH — and the verb hands it the option."""

    @classmethod
    def setUpClass(cls):
        cls.cr = _trigger()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s11h-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def bare_host(self):
        """Neither the variable nor PATH names a binary: only the option can."""
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.dict(os.environ, {ada.ENV_EXECUTABLE: ""}))
        stack.enter_context(mock.patch.object(shutil, "which", return_value=None))
        return stack

    def test_the_option_reaches_the_gate_when_nothing_else_names_a_binary(self):
        with self.bare_host():
            available, _note, detail = self.cr.host_state(allow_execution=True, executable=sys.executable)
            without, _note, missing = self.cr.host_state(allow_execution=True)
        self.assertTrue(available, detail)
        self.assertEqual((detail["executable"], detail["executable_source"]), (sys.executable, "option"))
        self.assertFalse(without)
        self.assertEqual(missing["reason"], ada.REASON_ADAPTER_MISSING)

    def test_the_verb_hands_its_option_to_the_gate(self):
        """The defect was in the call as much as in the gate. Other bytes are offered, so a gate
        that passes is seen as the digest refusal that follows it — with nothing unpacked."""
        archive, _sha = seal(self.tmp)
        root = self.tmp / "fixture"
        with self.bare_host(), self.assertRaises(self.cr.RehearsalRefusal) as caught:
            self.cr.execute(archive=archive, fixture_root=root, candidate_sha256="0" * 64,
                            scenario_version=self.cr.SCENARIO_VERSION, required_coverage="fresh-context",
                            release_run_uid=None, return_on_or_after=None, model="scripted-model",
                            timeout_seconds=30.0, allow_execution=True, executable=sys.executable,
                            executor=EXECUTOR)
        self.assertEqual(caught.exception.reason, "candidate-archive-mismatch")
        self.assertFalse(root.exists() and any(root.iterdir()), "nothing is unpacked")

    def test_the_option_outranks_the_variable_and_the_variable_outranks_path(self):
        """The adapter's own order (its resolver's precedence case asserts the same three)."""
        other = "/bin/sh"
        with mock.patch.dict(os.environ, {ada.ENV_EXECUTABLE: other}):
            _ok, _note, by_option = self.cr.host_state(allow_execution=True, executable=sys.executable)
            _ok, _note, by_env = self.cr.host_state(allow_execution=True)
        self.assertEqual((by_option["executable"], by_option["executable_source"]), (sys.executable, "option"))
        self.assertEqual((by_env["executable"], by_env["executable_source"]), (other, "env"))
        with mock.patch.dict(os.environ, {ada.ENV_EXECUTABLE: ""}), \
                mock.patch.object(shutil, "which", return_value="/on/path/codex"):
            _ok, _note, by_path = self.cr.host_state(allow_execution=True)
        self.assertEqual((by_path["executable"], by_path["executable_source"]), ("/on/path/codex", "PATH"))


class TheResume(unittest.TestCase):
    """§5's calendar checkpoint, second half: a fixture root holding a PENDING run's own record
    resumes at the return stage, against the same bytes and the same preserved fixture, on or
    after its own date — never a fresh unpack, never another run."""

    @classmethod
    def setUpClass(cls):
        cls.cr = _trigger()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s11e-resume-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.archive, self.sha = seal(self.tmp)
        self.root = self.tmp / "fixture"
        self.pristine, self.mutable, self.artifacts = self.root / "pristine", self.root / "mutable", self.root / "artifacts"
        self.cr._unpack_archive(self.archive, self.pristine)
        self.cr._unpack_archive(self.archive, self.mutable)
        self.artifacts.mkdir(parents=True)
        Tripwire.started = []
        self.env = mock.patch.dict(os.environ, {ada.ENV_EXECUTABLE: NOWHERE})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.trip = mock.patch.object(ada, "CodexAgentAdapter", Tripwire)
        self.trip.start()
        self.addCleanup(self.trip.stop)

    def pending(self, *, requested="2026-09-12", sha=None, pristine_sha=None, pending=True, bus="pass", execution=None):
        """The record a run leaves when it stops at its checkpoint (boot, bus, late-reply passed)."""
        def stage(v):
            return {"verdict": v, "started_at": "2026-09-12T09:00:00Z", "completed_at": "2026-09-12T09:30:00Z", "problems": []}
        ring = [{"sender": s, "recipient": r, "challenge": f"ch-{s}", "request_id": f"req-{s}", "reply_id": f"rep-{s}",
                 "reply_final": True} for s, r in cs.RING]
        record = {
            "schema_version": 1, "execution": execution or self.cr.resolve_executor(EXECUTOR),
            "release_run_uid": None, "candidate_sha256": sha or self.sha,
            "scenario_version": self.cr.SCENARIO_VERSION,
            "adapter": {"kind": "real", "class": "CodexAgentAdapter", "model": "scripted-model"},
            "workspace": {"pristine": str(self.pristine), "mutable": str(self.mutable), "artifacts": str(self.artifacts),
                          "pristine_sha256": pristine_sha or cs.sha256_of_tree(self.pristine),
                          "siblings": True, "real_studio_refused": True},
            "times": {"started_at": "2026-09-12T09:00:00Z", "completed_at": "2026-09-12T09:40:00Z",
                      "requested_return_date": requested, "actual_return_at": None},
            "stages": {"boot": stage("pass"), "bus": stage(bus),
                       "late-reply": {**stage("pass"), "late_hop": {"sender": "cal", "recipient": "darin", "challenge": "ch-late",
                                                                    "request_id": "req-late", "reply_id": "rep-late",
                                                                    "reply_final": True, "held_seconds": 2.0}},
                       "fresh-context-return": {"verdict": "not-run"}, "retirement": {"verdict": "not-run"},
                       "successor": {"verdict": "not-run"}},
            "bus_ring": ring, "artifacts": [], "observation": {"observed": ["drains retained"], "reported_only": []},
            "bounds": {"timeout_seconds": 1800.0, "timed_out": False, "late_replies": [], "pending_return": pending},
            "outcome": {"verdict": "fail", "return_coverage": "calendar-return"},
        }
        (self.artifacts / cs.SCENARIO_RECORD_NAME).write_text(json.dumps(record, indent=2), encoding="utf-8")
        return record

    def execute(self, **over):
        fields = dict(archive=self.archive, fixture_root=self.root, candidate_sha256=self.sha,
                      scenario_version=self.cr.SCENARIO_VERSION, required_coverage="calendar",
                      release_run_uid=None, return_on_or_after=None, model="scripted-model",
                      timeout_seconds=30.0, allow_execution=True, executable=None, executor=EXECUTOR)
        fields.update(over)
        return self.cr.execute(**fields)

    def test_the_printed_command_run_again_is_the_resume(self):
        """The PENDING report says: run this exact command again on or after the date. Through
        main(): before the date the same command is pending again (exit 5, nothing asked);
        a pending run whose date has come resumes at the return (the fake fails closed there,
        exit 3, resumed named in the report)."""
        cr = self.cr

        def run(*argv):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = cr.main(["execute", "--candidate-archive", str(self.archive), "--candidate-sha256", self.sha,
                                "--fixture-root", str(self.root), "--model", "scripted-model", "--executor", EXECUTOR,
                                "--required-coverage", "calendar", "--allow-execution", "--json", *argv])
            return code, json.loads(out.getvalue().strip())

        self.pending(requested="2099-01-01")
        code, payload = run("--return-on-or-after", "2099-01-01")
        self.assertEqual(code, cr.EXIT_PENDING)
        self.assertEqual(payload["status"], cr.STATUS_PENDING_RETURN)
        self.assertTrue(payload["resumed"])
        self.assertEqual(Tripwire.started, [])
        self.pending(requested="2026-09-12")
        with mock.patch.object(ada, "CodexAgentAdapter", ada.FakeAdapter):
            code, payload = run("--return-on-or-after", "2026-09-12")
        self.assertEqual(code, cr.EXIT_ACTION_REQUIRED)
        self.assertTrue(payload["resumed"])
        self.assertEqual(payload["verdict"], "fail")
        record = json.loads(Path(payload["record"]).read_text(encoding="utf-8"))
        self.assertEqual(record["stages"]["boot"]["verdict"], "pass")
        self.assertEqual(record["stages"]["fresh-context-return"]["verdict"], "fail")

    def test_a_resume_never_relabels_the_run_it_continues(self):
        """166 P1: a pending candidate-only record resumed with --release-run was rewritten to
        that run. A continuation keeps the binding, the coverage and the model it paused
        under; anything else refuses before a byte is written."""
        for label, kw, reason in (("a release-run binding", dict(release_run_uid="deadbeef"), "resume-other-binding"),
                                  ("another coverage", dict(required_coverage="fresh-context"), "resume-other-coverage"),
                                  ("another model", dict(model="other-model"), "resume-other-model")):
            with self.subTest(label=label):
                self.pending()
                before = (self.artifacts / cs.SCENARIO_RECORD_NAME).read_bytes()
                with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
                    self.execute(**kw)
                self.assertEqual(ctx.exception.reason, reason)
                self.assertEqual((self.artifacts / cs.SCENARIO_RECORD_NAME).read_bytes(), before, "nothing was rewritten")
                self.assertEqual(Tripwire.started, [])

    def test_a_resume_refuses_changed_or_missing_preserved_evidence_before_writing(self):
        """166 P2: a completed artifact changed after the checkpoint was re-hashed into the
        continuation while its stage stayed pass. The checkpoint's recorded hashes are
        checked first; changed or missing evidence refuses and nothing is rewritten."""
        record = self.pending()
        directory = self.artifacts / cs.RESULTS_DIR / "boot" / "po"
        directory.mkdir(parents=True)
        result = directory / ada.RESULT_FILE_NAME
        original = json.dumps({"role": "po", "stage": "boot", "fixture": "prior passed phase"})
        result.write_text(original, encoding="utf-8")
        rel = "results/boot/po/agent-result.json"
        record["artifacts"] = [{"kind": "agent-result", "path": rel, "role": "po", "stage": "boot",
                                "sha256": hashlib.sha256(original.encode("utf-8")).hexdigest()}]
        (self.artifacts / cs.SCENARIO_RECORD_NAME).write_text(json.dumps(record, indent=2), encoding="utf-8")
        before = (self.artifacts / cs.SCENARIO_RECORD_NAME).read_bytes()

        result.write_text(json.dumps({"role": "po", "stage": "boot", "fixture": "CHANGED after checkpoint"}), encoding="utf-8")
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.execute()
        self.assertEqual(ctx.exception.reason, "resume-evidence-changed")
        self.assertIn(rel, ctx.exception.message)
        self.assertEqual((self.artifacts / cs.SCENARIO_RECORD_NAME).read_bytes(), before)
        self.assertEqual(Tripwire.started, [])

        result.unlink()
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.execute()
        self.assertEqual(ctx.exception.reason, "resume-evidence-missing")
        self.assertEqual((self.artifacts / cs.SCENARIO_RECORD_NAME).read_bytes(), before)

        result.write_text(original, encoding="utf-8")
        with mock.patch.object(ada, "CodexAgentAdapter", ada.FakeAdapter):
            report = self.execute()
        self.assertTrue(report.get("resumed"), "the same bytes resume")
        resumed = json.loads((self.artifacts / cs.SCENARIO_RECORD_NAME).read_text(encoding="utf-8"))
        kept = next(a for a in resumed["artifacts"] if a["path"] == rel)
        self.assertEqual(kept["sha256"], record["artifacts"][0]["sha256"], "the preserved hash, not a re-hash")

    def test_a_resume_by_another_executor_is_another_run(self):
        self.pending(execution={"executor_principal_uid": "deadbeef", "executor": "someone-else"})
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.execute()
        self.assertEqual(ctx.exception.reason, "resume-other-executor")
        self.assertEqual(Tripwire.started, [])

    def test_a_pending_run_resumes_at_the_return_and_keeps_what_it_had(self):
        preserved = self.pending()
        with mock.patch.object(ada, "CodexAgentAdapter", ada.FakeAdapter):
            report = self.execute()
        self.assertTrue(report.get("resumed"))
        self.assertEqual(report["status"], self.cr.STATUS_ACTION_REQUIRED, "the fake fails closed at the return")
        record = json.loads((self.artifacts / cs.SCENARIO_RECORD_NAME).read_text(encoding="utf-8"))
        for stage in ("boot", "bus", "late-reply"):
            self.assertEqual(record["stages"][stage]["verdict"], "pass", f"{stage} was read back, not re-run")
        self.assertEqual(record["bus_ring"], preserved["bus_ring"])
        self.assertEqual(record["stages"]["late-reply"]["late_hop"], preserved["stages"]["late-reply"]["late_hop"])
        self.assertEqual(record["stages"]["fresh-context-return"]["verdict"], "fail")
        self.assertFalse(record["bounds"]["pending_return"])
        self.assertEqual(record["times"]["started_at"], "2026-09-12T09:00:00Z", "the original start is kept")
        self.assertEqual(record["times"]["requested_return_date"], "2026-09-12", "the checkpoint is the run's own")
        self.assertIsNotNone(record["times"]["actual_return_at"])
        self.assertFalse((self.artifacts / cs.PROMPTS_DIR / "boot-po.md").exists(), "boot was not asked again")
        self.assertTrue((self.artifacts / cs.PROMPTS_DIR / "fresh-context-return-po.md").is_file())
        rows = [json.loads(l) for l in (self.artifacts / cs.TRANSCRIPT_NAME).read_text(encoding="utf-8").splitlines()]
        start = next(r for r in rows if r["kind"] == "resume-start")
        self.assertEqual(start["resumed_after"], "late-reply")
        self.assertEqual(start["checkpoint"], "2026-09-12")
        self.assertTrue((self.mutable / "START-TROPO.md").is_file(), "the same mutable box, not a fresh unpack")

    def test_a_resume_before_its_date_is_pending_again_and_asks_nothing(self):
        self.pending(requested="2099-01-01")
        report = self.execute()
        self.assertTrue(report.get("resumed"))
        self.assertEqual(report["status"], self.cr.STATUS_PENDING_RETURN)
        self.assertEqual(report["return_on_or_after"], "2099-01-01")
        self.assertIn("resumes at the return stage", report["next_action"])
        self.assertEqual(Tripwire.started, [], "no agent was asked for before the date")
        record = json.loads((self.artifacts / cs.SCENARIO_RECORD_NAME).read_text(encoding="utf-8"))
        self.assertTrue(record["bounds"]["pending_return"])
        self.assertFalse((self.artifacts / cs.PROMPTS_DIR / "fresh-context-return-po.md").exists())

    def test_a_resume_is_only_ever_of_the_run_that_paused(self):
        cases = [
            ("other bytes", dict(sha="1" * 64), {}, "resume-other-bytes"),
            ("a changed pristine extraction", dict(pristine_sha="2" * 64), {}, "resume-fixture-changed"),
            ("another checkpoint on the command line", {}, dict(return_on_or_after="2026-09-13"), "resume-checkpoint-differs"),
            ("earlier stages not passed", dict(bus="fail"), {}, "resume-incomplete"),
            ("a completed run, not a pending one", dict(pending=False), {}, "fixture-root-not-empty"),
        ]
        for label, pending_kw, execute_kw, reason in cases:
            with self.subTest(label=label):
                self.pending(**pending_kw)
                before = (self.artifacts / cs.SCENARIO_RECORD_NAME).read_bytes()
                with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
                    self.execute(**execute_kw)
                self.assertEqual(ctx.exception.reason, reason)
                self.assertEqual((self.artifacts / cs.SCENARIO_RECORD_NAME).read_bytes(), before, "the preserved record is untouched")
                self.assertEqual(Tripwire.started, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
