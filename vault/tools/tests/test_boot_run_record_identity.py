#!/usr/bin/env python3
"""Boot run ID as a scoped run-record identity — addendum f0156d6a1bb3 to 3d430852.

Pins the invariant the addendum declares, so the marker on `tropo-boot-run.py`'s
mint line stays honest rather than becoming an unexplained exception:

  1. The marker sits on the `secrets.token_hex` CALL line, located by AST (not a
     docstring mention), exactly once in the file.
  2. `tropo-compact-continue.py`'s real `valid_artifact` refuses an artifact whose
     `run_uid` matches but whose `run_identity_hash` differs, and accepts the
     fully matching one.
  3. `tropo-compact-continue.py`'s real `find_activation_run` (`lib.lifecycle_target
     .activation` underneath) resolves two fixture runs that deliberately SHARE one
     run_uid under different agent/generation to their own distinct paths — a
     single-run fixture would pass whatever the key is, so this uses two.

Every case loads the real modules. A hand-built `valid_artifact` or
`find_activation_run` stand-in would test the fixture, not the reader (the risk
the spec names).
"""
from __future__ import annotations

import ast
import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
BOOT_RUN = TOOLS / "tropo-boot-run.py"
CONTINUE_TOOL = TOOLS / "tropo-compact-continue.py"

MARKER = "RUN-RECORD DEFERRAL MARKER (3d430852)"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


CC = _load("tropo_compact_continue_ridentity", CONTINUE_TOOL)


class MarkerOnMintLine(unittest.TestCase):
    """The marker is on the `secrets.token_hex` Call line, AST-located — not a
    docstring mention (the docstring at ~138 also says "token_hex" in prose and
    must not carry the marker)."""

    def setUp(self) -> None:
        self.text = BOOT_RUN.read_text(encoding="utf-8")
        self.lines = self.text.splitlines()
        self.tree = ast.parse(self.text, filename=str(BOOT_RUN))

    def _token_hex4_call_linenos(self) -> list[int]:
        linenos = []
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            is_token_hex = (
                isinstance(func, ast.Attribute) and func.attr == "token_hex"
                and isinstance(func.value, ast.Name) and func.value.id == "secrets"
            )
            if not is_token_hex:
                continue
            if len(node.args) != 1 or not isinstance(node.args[0], ast.Constant) or node.args[0].value != 4:
                continue
            linenos.append(node.lineno)
        return linenos

    def test_exactly_one_token_hex4_call(self) -> None:
        linenos = self._token_hex4_call_linenos()
        self.assertEqual(len(linenos), 1,
                         f"expected exactly one secrets.token_hex(4) call, found at {linenos}")

    def test_marker_appears_exactly_once_on_the_call_line(self) -> None:
        count = self.text.count(MARKER)
        self.assertEqual(count, 1, f"expected the marker exactly once, found {count}")
        call_lineno = self._token_hex4_call_linenos()[0]
        line = self.lines[call_lineno - 1]
        self.assertIn(MARKER, line,
                     f"marker must sit on the token_hex(4) call line ({call_lineno}); "
                     f"line was: {line!r}")

    def test_docstring_mention_carries_no_marker(self) -> None:
        # The docstring above mint_run_uid also says "token_hex" in prose
        # (~line 138); it must not be where the marker lives.
        for idx, line in enumerate(self.lines, start=1):
            if "token_hex" in line and MARKER in line:
                call_linenos = self._token_hex4_call_linenos()
                self.assertIn(idx, call_linenos,
                             f"marker on line {idx} is not the token_hex(4) call line")


class ValidArtifactHashPairing(unittest.TestCase):
    """A matching run_uid alone must never validate an artifact — the
    run_identity_hash has to match too, and the fully-matching case must pass."""

    def _identity(self, run_uid="deadbeef", run_identity_hash="hash-a"):
        return dict(agent="talos", gen="T90",
                   activation_run=dict(run_uid=run_uid, run_identity_hash=run_identity_hash))

    def test_matching_run_uid_wrong_hash_is_refused(self) -> None:
        identity = self._identity(run_uid="deadbeef", run_identity_hash="hash-a")
        data = dict(agent="talos", generation="T90",
                   activation_run_uid="deadbeef", run_identity_hash="hash-b")
        self.assertFalse(CC.valid_artifact(data, identity))

    def test_fully_matching_artifact_is_accepted(self) -> None:
        identity = self._identity(run_uid="deadbeef", run_identity_hash="hash-a")
        data = dict(agent="talos", generation="T90",
                   activation_run_uid="deadbeef", run_identity_hash="hash-a")
        self.assertTrue(CC.valid_artifact(data, identity))

    def test_mismatched_agent_or_generation_is_refused_even_with_matching_hash(self) -> None:
        identity = self._identity(run_uid="deadbeef", run_identity_hash="hash-a")
        data = dict(agent="vela", generation="T90",
                   activation_run_uid="deadbeef", run_identity_hash="hash-a")
        self.assertFalse(CC.valid_artifact(data, identity))


class TwoRunsShareOneRunUid(unittest.TestCase):
    """`find_activation_run` resolves by (agent, generation) + path, not by
    run_uid alone. Two fixture runs deliberately share one run_uid under
    different agent/generation; each must resolve to its own path. A
    single-run fixture would pass whatever the key is."""

    SHARED_RUN_UID = "deadbeef"

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="boot-run-record-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.runs = self.root / "playbook-runs"
        self.runs.mkdir(parents=True)

        self.path_a = self._write_run("talos", "T90", "2026-09-24")
        self.path_b = self._write_run("vela", "V84", "2026-09-24")

    def _write_run(self, agent: str, generation: str, date: str) -> Path:
        folder = self.runs / f"agent-activation-{agent}-{generation.lower()}-{date}"
        folder.mkdir(parents=True)
        run_jsonl = folder / "run.jsonl"
        events = [
            {"event": "run_created", "run_uid": self.SHARED_RUN_UID, "agent": agent,
             "generation": generation, "timestamp": f"{date}T00:00:00Z", "status": "active"},
            {"event": "activation_entry_opened", "generation": generation,
             "timestamp": f"{date}T00:00:01Z"},
            {"event": "milestone_fired", "milestone": "Agent Active", "group": "boot",
             "timestamp": f"{date}T00:05:00Z", "run_status": "complete"},
        ]
        import json
        with run_jsonl.open("w", encoding="utf-8") as handle:
            for event in events:
                handle.write(json.dumps(event) + "\n")
        return folder

    def test_each_agent_generation_resolves_to_its_own_path(self) -> None:
        match_a = CC.find_activation_run(self.root, "talos", "T90")
        match_b = CC.find_activation_run(self.root, "vela", "V84")

        self.assertEqual(match_a["run_uid"], self.SHARED_RUN_UID)
        self.assertEqual(match_b["run_uid"], self.SHARED_RUN_UID)
        self.assertEqual(Path(match_a["path"]), self.path_a.relative_to(self.root))
        self.assertEqual(Path(match_b["path"]), self.path_b.relative_to(self.root))
        self.assertNotEqual(match_a["path"], match_b["path"])
        # Different agent/generation payloads hash differently even though the
        # bare run_uid collides — the pairing above is what makes that safe.
        self.assertNotEqual(match_a["run_identity_hash"], match_b["run_identity_hash"])


if __name__ == "__main__":
    unittest.main()
