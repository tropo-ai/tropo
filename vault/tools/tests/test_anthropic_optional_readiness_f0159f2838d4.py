#!/usr/bin/env python3
"""f0159f2838d4: `anthropic` is optional for the core Studio and required for
the provider-backed functions an operator selects.

Pins A179's disposition (agents/argus/.tropo-capsule/workspace/a179/
lifecycle-fix/t72-unblock-response.md, section "Anthropic"):

  * requirements.txt declares the optional package as DATA that preflight reads,
    one line per function, each with its install command;
  * preflight's READY covers core Python dependencies only. The exit code is
    unchanged, and unavailable optional functions and their remedy appear in
    both the human and the JSON output;
  * a missing CORE dependency is still NOT READY, exit 1;
  * a selected provider-backed operation refuses BEFORE it runs, names the
    package and the declared install command, and never touches the network;
  * the ordinary drain does not need the SDK.

The SDK's absence is simulated by shadowing, never by uninstalling: with
sys.modules["anthropic"] = None, both `import anthropic` and
importlib.util.find_spec("anthropic") report it missing, on any machine.

Run: python3 -B vault/tools/tests/test_anthropic_optional_readiness_f0159f2838d4.py
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
TESTS = TOOLS / "tests"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import llm  # noqa: E402

if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
import test_metered_model as metered_fixture  # noqa: E402  (its MeteredCase ledger + policy)

DECLARED_INSTALL = "python3 -m pip install --user anthropic"
ABSENT = "absentpkgf0159"  # an optional package no interpreter has


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def sdk_absent():
    return mock.patch.dict(sys.modules, {"anthropic": None})


def sdk_present():
    return mock.patch.dict(sys.modules, {"anthropic": ModuleType("anthropic")})


@contextlib.contextmanager
def no_network():
    """Any attempt to open a connection fails the test loudly."""
    patches = [
        mock.patch.object(socket.socket, "connect",
                          side_effect=AssertionError("network: socket.connect")),
        mock.patch.object(socket, "create_connection",
                          side_effect=AssertionError("network: create_connection")),
        mock.patch.object(socket, "getaddrinfo",
                          side_effect=AssertionError("network: getaddrinfo")),
    ]
    for patch in patches:
        patch.start()
    try:
        yield
    finally:
        for patch in reversed(patches):
            patch.stop()


def _tempdir(test: unittest.TestCase, prefix: str) -> Path:
    path = Path(tempfile.mkdtemp(prefix=prefix))
    test.addCleanup(shutil.rmtree, path, True)
    return path


# -- the declaration ----------------------------------------------------------

class DeclarationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pf = _load("pf_f0159_declaration", TOOLS / "tropo-preflight.py")

    def test_anthropic_is_declared_optional_with_its_functions_and_remedy(self):
        req = ROOT / "requirements.txt"
        required, found = self.pf.parse_requirements(req)
        self.assertTrue(found)
        self.assertNotIn("anthropic", [d.lower() for d in required],
                         "anthropic joined the CORE floor; A179 ruled it optional")
        entries = {e["dist"]: e for e in self.pf.parse_optional(req)}
        self.assertIn("anthropic", entries,
                      "anthropic is not declared in requirements.txt's optional block")
        anthropic = entries["anthropic"]
        self.assertEqual(anthropic["install"], DECLARED_INSTALL)
        functions = " ".join(anthropic["needed_by"])
        for selected in ("tropo-check-events.py --triage",
                         "tropo-haiku-cold-read.py run",
                         "metered_model.py"):
            self.assertIn(selected, functions)
        self.assertNotIn("--synthetic-canary", functions,
                         "loop 341823aa retired the Gardener metered canary at "
                         "v2.0.0; it is not a reason to install anthropic")

    def test_every_declared_package_is_imported_by_some_tool(self):
        """A declared line is a claim preflight repeats to every operator.

        A package no tool imports makes preflight call a working function
        unavailable: the `markdown` line for .docx export did exactly that.
        """
        entries = self.pf.parse_optional(ROOT / "requirements.txt")
        self.assertTrue(entries, "no optional package parsed from requirements.txt")
        sources = [path.read_text(errors="ignore") for path in TOOLS.rglob("*.py")
                   if TESTS not in path.parents]
        for entry in entries:
            mod = re.escape(self.pf.module_for(entry["dist"]))
            # Statements only: prose such as tropo-export.py's docstring line
            # "from markdown. Changed blocks ..." must not count as an import.
            importer = re.compile(
                rf"^\s*import {mod}(?:\.\w+)*\s*(?:as\s+\w+\s*)?(?:#.*)?$"
                rf"|^\s*from {mod}(?:\.\w+)*\s+import\s"
                rf"|import_module\(\s*['\"]{mod}['\"]",
                re.M,
            )
            with self.subTest(package=entry["dist"]):
                self.assertTrue(
                    any(importer.search(text) for text in sources),
                    f"{entry['dist']} is declared optional but no tool under "
                    f"vault/tools imports it",
                )

    def test_only_the_declared_shape_after_the_marker_counts(self):
        req = _tempdir(self, "f0159_decl_") / "requirements.txt"
        req.write_text(
            "PyYAML>=6.0\n"
            "# early  # needed by: before the marker | install: nope\n"
            "# --- optional (not required for core operation) ---\n"
            "# pip skips these lines; vault/tools/tropo-preflight.py READS them. Shape, one per\n"
            "# function:   <hash> <package>  <hash> needed by: <function> | install: <command>\n"
            "# alpha   # needed by: one thing | install: pip install alpha\n"
            "# alpha>=2  # needed by: another thing | install: pip install alpha-other\n"
            "# beta    # a comment in the old style, no declared shape\n"
        )
        self.assertEqual(
            self.pf.parse_optional(req),
            [{"dist": "alpha", "needed_by": ["one thing", "another thing"],
              "install": "pip install alpha"}],
        )


# -- preflight, run as a CLI against a fixture Studio -------------------------

CORE_OK = "json   # stand-in core dependency: a stdlib module every interpreter has\n"
OPTIONAL_BLOCK = (
    "# --- optional (not required for core operation) ---\n"
    f"# {ABSENT}  # needed by: fixture provider function (tool.py --flag) "
    f"| install: pip install {ABSENT}\n"
)


class PreflightCliTests(unittest.TestCase):
    def studio(self, requirements: str) -> Path:
        root = _tempdir(self, "f0159_pf_")
        (root / "vault" / "tools").mkdir(parents=True)
        shutil.copy2(TOOLS / "tropo-preflight.py",
                     root / "vault" / "tools" / "tropo-preflight.py")
        (root / "requirements.txt").write_text(requirements)
        return root

    def run_preflight(self, root: Path, *args: str):
        return subprocess.run(
            [sys.executable, "-B", str(root / "vault" / "tools" / "tropo-preflight.py"), *args],
            capture_output=True, text=True, timeout=120,
        )

    def test_absent_optional_leaves_core_ready_in_json(self):
        root = self.studio(CORE_OK + OPTIONAL_BLOCK)
        proc = self.run_preflight(root, "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIs(data["ready"], True)
        self.assertIs(data["core_ready"], True)
        self.assertEqual(data["missing"], [])
        self.assertEqual(data["optional_unavailable"], [ABSENT])
        self.assertEqual(data["optional_functions_unavailable"], [{
            "function": "fixture provider function (tool.py --flag)",
            "package": ABSENT,
            "install": f"pip install {ABSENT}",
        }])
        self.assertEqual(data["optional"][0]["status"], "unavailable")
        self.assertIs(data["optional_declared"], True)
        self.assertIn("no network call", data["optional_note"])

    def test_absent_optional_leaves_core_ready_in_human_output(self):
        root = self.studio(CORE_OK + OPTIONAL_BLOCK)
        proc = self.run_preflight(root)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = proc.stdout
        self.assertIn("READY — Core Python dependencies ready.", out)
        self.assertNotIn("the governed toolchain can run", out)
        self.assertIn("NOT part of core readiness", out)
        self.assertIn(f"[UNAVAILABLE] {ABSENT}", out)
        self.assertIn("unavailable: fixture provider function (tool.py --flag)", out)
        self.assertIn(f"install    : pip install {ABSENT}", out)
        self.assertIn("1 optional function(s) unavailable", out)
        # Boot doctrine says "apply the cure preflight names"; this line keeps
        # an optional package from reading as a cure for a booting agent.
        self.assertIn("install one only to use a function it enables", out)
        self.assertNotIn("Optional functions: none declared", out)

    def test_quiet_exit_code_is_unchanged_by_an_absent_optional(self):
        proc = self.run_preflight(self.studio(CORE_OK + OPTIONAL_BLOCK), "--quiet")
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def test_a_missing_core_dependency_is_still_not_ready(self):
        root = self.studio(CORE_OK + "definitely-missing-core-f0159>=1\n" + OPTIONAL_BLOCK)
        proc = self.run_preflight(root, "--json")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIs(data["ready"], False)
        self.assertIs(data["core_ready"], False)
        self.assertEqual(data["missing"], ["definitely-missing-core-f0159"])
        human = self.run_preflight(root)
        self.assertEqual(human.returncode, 1)
        self.assertIn("NOT READY. Fix, in order:", human.stdout)
        self.assertIn("python3 -m pip install --user -r", human.stdout)
        self.assertNotIn("READY — Core", human.stdout)
        # Optional functions are still listed, separately, on NOT READY.
        self.assertIn(f"[UNAVAILABLE] {ABSENT}", human.stdout)
        self.assertEqual(self.run_preflight(root, "--quiet").returncode, 1)

    def test_no_declaration_is_said_not_left_silent(self):
        """An old or missing requirements.txt declares nothing optional; that
        must read as "not declared", never as "nothing optional is missing"."""
        root = self.studio(CORE_OK)
        human = self.run_preflight(root)
        self.assertEqual(human.returncode, 0, human.stdout + human.stderr)
        self.assertIn("Optional functions: none declared", human.stdout)
        data = json.loads(self.run_preflight(root, "--json").stdout)
        self.assertEqual(data["optional"], [])
        self.assertIs(data["optional_declared"], False)
        (root / "requirements.txt").unlink()  # the shipped-box case: no file at all
        missing = self.run_preflight(root)
        self.assertIn("requirements: NOT FOUND", missing.stdout)
        self.assertIn("Optional functions: none declared", missing.stdout)

    def test_an_installed_optional_is_presence_only(self):
        root = self.studio(
            CORE_OK
            + "# --- optional (not required for core operation) ---\n"
            + "# json  # needed by: fixture presence probe | install: pip install nothing\n"
        )
        data = json.loads(self.run_preflight(root, "--json").stdout)
        self.assertEqual(data["optional_unavailable"], [])
        self.assertEqual(data["optional"][0]["status"], "installed")
        out = self.run_preflight(root).stdout
        self.assertIn("[installed  ] json", out)
        self.assertIn("credentials and provider reachability not checked", out)
        self.assertNotIn("optional function(s) unavailable", out)


# -- a selected provider-backed operation -------------------------------------

class SdkReasonTests(unittest.TestCase):
    def test_absent_sdk_names_package_and_remedy_and_present_sdk_passes(self):
        with sdk_absent(), no_network():
            message = llm.sdk_unavailable_reason("fixture op")
        self.assertIsNotNone(message)
        self.assertIn("fixture op is unavailable", message)
        self.assertIn("'anthropic'", message)
        self.assertIn(DECLARED_INSTALL, message)
        self.assertIn("nothing was attempted", message)
        with sdk_present():
            self.assertIsNone(llm.sdk_unavailable_reason("fixture op"))

    def test_the_install_command_is_read_from_the_declaration(self):
        root = _tempdir(self, "f0159_decl_root_")
        (root / "requirements.txt").write_text(
            "# --- optional (not required for core operation) ---\n"
            "# anthropic  # needed by: x | install: pip-from-declaration-f0159 anthropic\n"
        )
        preflight = llm._preflight_module()
        with mock.patch.object(preflight, "studio_root", return_value=root):
            self.assertEqual(llm.sdk_install_command(),
                             "pip-from-declaration-f0159 anthropic")
            with sdk_absent():
                message = llm.sdk_unavailable_reason("x")
        self.assertIn("pip-from-declaration-f0159 anthropic", message)

    def test_an_undeclared_package_is_said_to_be_undeclared(self):
        preflight = llm._preflight_module()
        message = preflight.optional_unavailable_message(
            ABSENT, "fn", root=_tempdir(self, "f0159_undeclared_"))
        self.assertIn("(not declared in requirements.txt)", message)
        self.assertIn(f"python3 -m pip install --user {ABSENT}", message)

    def test_llm_call_without_the_sdk_names_the_declared_remedy(self):
        with sdk_absent(), no_network(), \
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fixture"}):
            with self.assertRaises(RuntimeError) as caught:
                llm.call(task="triage", messages=[{"role": "user", "content": "x"}])
        self.assertIn("anthropic package not installed", str(caught.exception))
        self.assertIn(f"Install: {DECLARED_INSTALL}", str(caught.exception))


class SelectedOperationTests(unittest.TestCase):
    def test_triage_refuses_before_any_provider_call(self):
        check_events = _load("check_events_f0159", TOOLS / "tropo-check-events.py")
        lib_dir = str(TOOLS / "lib")
        if lib_dir not in sys.path:
            sys.path.insert(0, lib_dir)
            self.addCleanup(sys.path.remove, lib_dir)
        flat_llm = importlib.import_module("llm")  # the name check-events imports
        event = {"id": "00000001", "time": "2026-09-12T00:00:00Z",
                 "data": {"from": "argus", "headline": "fixture"}}
        with sdk_absent(), no_network(), mock.patch.object(
                flat_llm, "call", side_effect=AssertionError("provider call attempted")) as call:
            text = check_events._triage_unanswered([event], "talos")
        call.assert_not_called()
        self.assertTrue(text.startswith(
            "[triage unavailable — event triage (--triage) is unavailable"), text)
        self.assertIn("'anthropic'", text)
        self.assertIn(DECLARED_INSTALL, text)
        self.assertIn("The drain above is complete without it", text)

    def test_cold_read_run_refuses_before_capturing_the_command(self):
        cold_read = _load("cold_read_f0159", TOOLS / "tropo-haiku-cold-read.py")
        args = argparse.Namespace(
            name="f0159", context="c", command="echo hi", from_file=None,
            model="claude-haiku-4-5", record_dir=str(_tempdir(self, "f0159_cr_")),
            expect=None, no_record=True)
        with sdk_absent(), no_network(), mock.patch.object(
                cold_read, "capture_command",
                side_effect=AssertionError("the command was captured")) as capture:
            with self.assertRaises(cold_read.ColdReadError) as caught:
                cold_read.verb_run(args)
        capture.assert_not_called()
        self.assertIn("READER_UNREACHABLE", str(caught.exception))
        self.assertIn("'anthropic'", str(caught.exception))
        self.assertIn(DECLARED_INSTALL, str(caught.exception))

    def _gardener(self):
        if str(TESTS) not in sys.path:
            sys.path.insert(0, str(TESTS))
        import test_gardener_synthetic_canary as canary_tests
        scratch = canary_tests.SyntheticCanaryScratch()
        self.addCleanup(scratch.close)
        return canary_tests.body_judge, scratch

    def _run_canary(self, body_judge, scratch):
        with mock.patch.dict(os.environ, scratch.environment(), clear=True), \
                no_network(), \
                mock.patch.object(body_judge.llm, "call",
                                  side_effect=AssertionError("provider call attempted")) as call, \
                mock.patch.object(body_judge, "_load_current_canary_policy",
                                  side_effect=AssertionError("policy step reached")) as policy:
            receipt = body_judge.run_synthetic_canary(
                scratch.root, scratch.run_dir, fixture_manifest=scratch.manifest)
        return receipt, call, policy

    def test_gardener_canary_refuses_before_policy_spend_or_model(self):
        body_judge, scratch = self._gardener()
        with sdk_absent():
            receipt, call, policy = self._run_canary(body_judge, scratch)
        policy.assert_not_called()
        call.assert_not_called()
        self.assertEqual(receipt["status"], "failed")
        self.assertEqual(receipt["phase"], "preflight")
        self.assertEqual(receipt["calls_attempted"], 0)
        self.assertIn("'anthropic'", receipt["error"])
        self.assertIn(DECLARED_INSTALL, receipt["error"])

    def test_gardener_canary_with_the_sdk_present_passes_the_check(self):
        body_judge, scratch = self._gardener()
        with sdk_present():
            receipt, _call, policy = self._run_canary(body_judge, scratch)
        policy.assert_called_once()
        self.assertEqual(receipt["error"], "policy step reached")

    def test_distiller_canary_sdk_check_names_the_declared_remedy(self):
        canary = _load("distiller_canary_f0159",
                       TOOLS / "tropo-distiller-metered-canary.py")
        with sdk_absent():
            with self.assertRaises(canary.DistillerCanaryError) as caught:
                canary._default_sdk_check()
        self.assertIn(f"Install: {DECLARED_INSTALL}", str(caught.exception))


# -- the Distiller's metered provider step -------------------------------------

class MeteredModelTests(metered_fixture.MeteredCase):
    """A valid policy, binding and ledger (test_metered_model's fixture), so a
    call can get all the way to the reservation. `real()` selects the genuine
    SDK-backed step: no injected provider, llm.call_locked unpatched."""

    def real(self, **overrides):
        return self.invoke("parse-query", provider_call=None, **overrides)

    def test_a_real_provider_call_refuses_before_reservation_or_provider(self):
        from lib import metered_model
        before = self.ledger_path().read_bytes()
        resolver = mock.Mock(return_value=self.policy)
        with sdk_absent(), no_network(), mock.patch.object(
                metered_model.daily_spend, "reserve",
                side_effect=AssertionError("reservation made")) as reserve:
            refusal = self.real(policy_resolver=resolver)
        reserve.assert_not_called()
        resolver.assert_called_once()  # the local, $0 policy read comes first
        self.assertIsInstance(refusal, metered_model.ModelRefusal)
        self.assertEqual(refusal.code, "PROVIDER_SDK_UNAVAILABLE", refusal.message)
        self.assertIsNone(refusal.reservation_id)
        self.assertFalse(refusal.worst_case_retained)
        self.assertIn("Distiller metered model call (parse-query)", refusal.message)
        self.assertIn("'anthropic'", refusal.message)
        self.assertIn(DECLARED_INSTALL, refusal.message)
        self.assertEqual(self.ledger_path().read_bytes(), before, "the ledger moved")

    def test_refusals_an_install_would_not_cure_are_reported_first(self):
        """Installing the SDK must not be named as the cure while a refusal
        that survives the install stands (and Stage C keeps its mapping:
        INVALID_SEGMENT is STAGE_C_SEGMENT_EGRESS, not a model-edge fault)."""
        disabled = metered_fixture.contract(enabled=False)
        with sdk_absent(), no_network():
            segment = self.real(segment_classes=("f0159-no-such-segment",))
            policy_off = self.real(policy_resolver=lambda: disabled)
        self.assertEqual(segment.code, "INVALID_SEGMENT", segment.message)
        self.assertEqual(policy_off.code, "POLICY_DISABLED", policy_off.message)

    def test_an_injected_or_patched_provider_asks_no_sdk(self):
        """Only the real SDK-backed step is checked; doubles make the call."""
        from lib import metered_model
        with sdk_absent(), no_network():
            injected = self.invoke("parse-query")  # MeteredCase injects self.provider
            with mock.patch.object(llm, "call_locked", self.provider):
                patched = self.real()
        for result in (injected, patched):
            self.assertIsInstance(result, metered_model.MeteredModelResult,
                                  getattr(result, "message", result))
        self.assertEqual(len(self.calls), 2)


class AdapterReasonTests(unittest.TestCase):
    """A refusal's reason, and so its install command, reaches the operator."""

    REASON = f"fixture reason. Install: {DECLARED_INSTALL}"

    def refusal(self, *_args, **_kwargs):
        from lib import metered_model
        return metered_model.ModelRefusal("PROVIDER_SDK_UNAVAILABLE", self.REASON)

    def assert_carries_reason(self, caught):
        self.assertIn("PROVIDER_SDK_UNAVAILABLE", str(caught.exception))
        self.assertIn(DECLARED_INSTALL, str(caught.exception))

    def test_parse_query_adapter_carries_the_reason(self):
        from lib import distiller_query, viewer_projection
        adapter = distiller_query.ParseQueryModelAdapter(call_model=self.refusal)
        viewer = viewer_projection.Viewer(principal_uid="f0159001",
                                          private_segment_uid="f0159002")
        with self.assertRaises(RuntimeError) as caught:
            adapter(intent="x", viewer=viewer)
        self.assert_carries_reason(caught)

    def test_distill_adapter_carries_the_reason(self):
        from types import SimpleNamespace
        from lib import distiller_content, distiller_edge
        adapter = distiller_edge.DistillModelAdapter(
            segment_resolver=lambda _uid: "os",
            call_model=self.refusal,
            policy_resolver=lambda: SimpleNamespace(production_enabled=True),
        )
        span = distiller_content.ContentSpan(
            "a0000001", distiller_content.SpanAnchor((), 1, 1, True), "text")
        with self.assertRaises(RuntimeError) as caught:
            adapter(intent="x", candidates=(span,), chunk_budget=1)
        self.assert_carries_reason(caught)


class DrainTests(unittest.TestCase):
    def test_the_bus_look_runs_with_the_sdk_shadowed_out(self):
        """Module import and the `--count-only` look, as a real process, need no SDK.

        `--count-only` writes nothing (no cursor, no receipt), so it is safe
        against the live bus. It returns before the event printer, so the full
        drain path is pinned separately, on a planted bus, by FullDrainTests.
        """
        # sys.path[0] = the tool's folder, exactly as `python3 <tool>` sets it.
        runner = (
            "import runpy, sys\n"
            f"sys.path.insert(0, {str(TOOLS)!r})\n"
            "sys.modules['anthropic'] = None\n"
            f"sys.argv = ['tropo-check-events.py', '--as', 'talos', '--count-only']\n"
            f"runpy.run_path({str(TOOLS / 'tropo-check-events.py')!r}, run_name='__main__')\n"
        )
        proc = subprocess.run([sys.executable, "-B", "-c", runner], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(proc.stdout.startswith("bus:"), proc.stdout + proc.stderr)
        self.assertNotIn("anthropic", proc.stderr)


class _SdkLookRecorder:
    """A meta-path finder that records, and refuses, every look for the SDK.

    Stronger than shadowing: an `import anthropic` wrapped in a try/except,
    or a find_spec, still leaves a record."""

    def __init__(self) -> None:
        self.attempts: list[str] = []

    def find_spec(self, name, path=None, target=None):
        if name == "anthropic" or name.startswith("anthropic."):
            self.attempts.append(name)
            raise ModuleNotFoundError(f"No module named {name!r} (hidden by the test)")
        return None


DRAIN_PARTY = "f0159aa1"
DRAIN_ROOT = "f0159bb2"


def _unanswered_event() -> dict:
    return {
        "specversion": "1.0", "id": "00000001", "event_uid": "evt_f0159_00000001",
        "type": "tropo.message.sent", "source": "/agents/other",
        "source_uid": "f0159cc3", "time": "2026-09-12T10:01:00Z",
        "lifecycle": "ephemeral", "subject": DRAIN_PARTY,
        "data": {"headline": "please answer", "body": "x", "reply_required": True},
    }


class FullDrainTests(unittest.TestCase):
    """The real drain (run_once, human output) on a planted bus, with every look
    for the SDK recorded. Planted, never the live bus, so an unanswered
    reply_required reaches the event printer and the triage branch."""

    def setUp(self) -> None:
        self.ce = _load("check_events_drain_f0159", TOOLS / "tropo-check-events.py")
        base = _tempdir(self, "f0159_drain_")
        self.receipts = base / "receipts"
        cursors = base / "cursors"
        self.receipts.mkdir()
        cursors.mkdir()
        self.union = [_unanswered_event()]
        for patch in (
            mock.patch.object(self.ce, "CURSOR_DIR", cursors),
            mock.patch.object(self.ce, "RECEIPTS_DIR", self.receipts),
            mock.patch.object(self.ce, "_canonical_event_union_with_projection_warning",
                              lambda: list(self.union)),
            mock.patch.object(self.ce.event_identity, "terminal_reply_has_renderable_content",
                              lambda *_a, **_k: True),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        modules = mock.patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        sys.modules.pop("anthropic", None)
        self.recorder = _SdkLookRecorder()
        sys.meta_path.insert(0, self.recorder)
        self.addCleanup(sys.meta_path.remove, self.recorder)

    def drain(self, triage: bool = False) -> str:
        out = io.StringIO()
        with no_network(), contextlib.redirect_stdout(out):
            code = self.ce.run_once("tester", DRAIN_PARTY, DRAIN_ROOT, False, False,
                                    triage=triage)
        self.assertEqual(code, 0, out.getvalue())
        return out.getvalue()

    def test_the_full_drain_never_looks_for_the_sdk(self):
        out = self.drain()
        self.assertIn("UNANSWERED reply_required (1)", out)
        self.assertIn("please answer", out)
        self.assertNotIn("triage", out.lower())
        self.assertEqual(self.recorder.attempts, [], "the ordinary drain looked for the SDK")
        self.assertNotEqual(sorted(self.receipts.iterdir()), [],
                            "the drain did not persist delivery")

    def test_triage_on_a_real_drain_refuses_and_the_drain_completes(self):
        out = self.drain(triage=True)
        self.assertIn("UNANSWERED reply_required (1)", out)
        self.assertIn("--- TRIAGE ---", out)
        self.assertIn("[triage unavailable — event triage (--triage) is unavailable", out)
        self.assertIn(DECLARED_INSTALL, out)
        self.assertNotEqual(sorted(self.receipts.iterdir()), [],
                            "the drain did not persist delivery")

    def test_triage_selected_on_a_clear_inbox_still_says_it_is_unavailable(self):
        self.union = []
        out = self.drain(triage=True)
        self.assertIn("Inbox clear", out)
        self.assertIn("[triage unavailable — event triage (--triage) is unavailable", out)
        self.assertIn(DECLARED_INSTALL, out)
        with sdk_present():
            present = self.drain(triage=True)
        self.assertIn("Inbox clear", present)
        self.assertNotIn("triage unavailable", present)


if __name__ == "__main__":
    unittest.main()
