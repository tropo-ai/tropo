#!/usr/bin/env python3
"""Customer event bus: sender visibility, truthful stdout, customer cutover.

Dev-spec f0153aece0df (tasks f0158f3f07e2 B2 and f0150510495f B1), test-spec
f0153b9c93f8. One class per acceptance criterion, each run by its own
command:

    python3 -B vault/tools/tests/test_customer_event_bus.py SentView -v
    python3 -B vault/tools/tests/test_customer_event_bus.py StdoutTruth -v
    python3 -B vault/tools/tests/test_customer_event_bus.py CustomerCutover -v
    python3 -B vault/tools/tests/test_customer_event_bus.py GenesisCLI -v
    python3 -B vault/tools/tests/test_customer_event_bus.py ComposedPath -v

Every case builds a real temporary Studio with copies of the real tools, runs
the real CLIs as subprocesses, and reads the world back from disk. Nothing
here touches the production bus, marker or evidence.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

try:
    from .git_env import without_observational
except ImportError:
    from git_env import without_observational

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
# An exec-loaded tool resolves its own `from lib import ...` against sys.path.
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


event_identity = _load("customer_bus_event_identity", TOOLS / "lib" / "event_identity.py")

AGENTS = {
    # slug: (entry uid, party uid, agent-root uid, activation uid)
    "alice": ("a11ce001", "aaaa1111", "aaaa2222", "aaaa3333"),
    "bob": ("b0b00001", "bbbb1111", "bbbb2222", "bbbb3333"),
    "carol": ("ca501001", "cccc1111", "cccc2222", "cccc3333"),
}
TOOL_FILES = (
    "tropo-check-events.py",
    "tropo-emit-event.py",
    "tropo-mint-id.py",
    "tropo-rebuild-events-sqlite.py",
)
ARGO_EVIDENCE = ("f15a9b85", "5a195c76", "de9ac53c")


def _clean_env(**extra: str) -> dict:
    """The caller's environment minus anything that could redirect a tool."""
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("GIT_", "TROPO_"))
    }
    env.update(extra)
    return env


def make_studio(base: Path, name: str = "studio") -> Path:
    """A minimal real Studio: copied tools, three registered agents, no events."""
    root = base / name
    tools = root / "vault" / "tools"
    tools.mkdir(parents=True)
    for tool in TOOL_FILES:
        shutil.copy2(TOOLS / tool, tools / tool)
    shutil.copytree(
        TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__")
    )
    agents = root / "vault" / "agents"
    agents.mkdir(parents=True)
    for slug, (entry, party, agent_root, activation) in AGENTS.items():
        (agents / f"{entry}.md").write_text(
            f"---\nuid: {entry}\nagent: {slug}\nparty_uid: {party}\n"
            f"agent_root_uid: {agent_root}\ncurrent_activation_uid: {activation}\n---\n",
            encoding="utf-8",
        )
    (root / "vault" / "events").mkdir(parents=True)
    (root / "vault" / "files").mkdir(parents=True)
    (root / ".tropo").mkdir(parents=True)
    return root


def plant_v2_marker(root: Path) -> None:
    """A v2 Studio without the genesis tool: Argo-shaped evidence, planted.

    Used only where the class under test is not the cutover itself, so the
    sender view and stdout are exercised on the ledger that carries event_uid.
    """
    files = root / "vault" / "files"
    hashes = {}
    for uid in ARGO_EVIDENCE:
        path = files / f"{uid}.md"
        path.write_text(f"---\nuid: {uid}\n---\nfixture evidence\n", encoding="utf-8")
        hashes[uid] = hashlib.sha256(path.read_bytes()).hexdigest()
    legacy = root / "vault" / "events" / "00-events.jsonl"
    # One real legacy row: the pre-B1 loader demanded legacy_unique_events >= 1,
    # so this fixture stays valid on both sides of that change.
    legacy_row = {
        "id": "00000001", "specversion": "1.0", "type": "tropo.message.sent",
        "source": "/agents/carol", "time": "2026-01-01T00:00:00Z",
        "source_uid": AGENTS["carol"][1], "lifecycle": "evergreen",
        "subject": AGENTS["carol"][1], "data": {"body": "legacy epoch row"},
    }
    legacy.write_text(json.dumps(legacy_row) + "\n", encoding="utf-8")
    marker = {
        "schema_id": event_identity.CUTOVER_SCHEMA_ID,
        "enabled": True,
        "enabled_at": "2026-09-13T00:00:00Z",
        "enabled_by": "fixture",
        "dev_spec_uid": ARGO_EVIDENCE[0],
        "dev_spec_sha256": hashes[ARGO_EVIDENCE[0]],
        "test_spec_uid": ARGO_EVIDENCE[1],
        "test_spec_sha256": hashes[ARGO_EVIDENCE[1]],
        "audit_uid": ARGO_EVIDENCE[2],
        "audit_sha256": hashes[ARGO_EVIDENCE[2]],
        "legacy_epoch_path": "vault/events/00-events.jsonl",
        "legacy_epoch_sha256": hashlib.sha256(legacy.read_bytes()).hexdigest(),
        "legacy_physical_rows": 1,
        "legacy_unique_events": 1,
        "baseline_main_commit": "0" * 40,
    }
    (root / ".tropo" / "event-streams-v2.enabled").write_text(
        json.dumps(marker) + "\n", encoding="utf-8"
    )
    assert event_identity.streams_enabled(root)


def run_tool(root: Path, tool: str, *args: str, env: dict | None = None,
             check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [sys.executable, "-B", str(root / "vault" / "tools" / tool), *args],
        cwd=root,
        capture_output=True,
        text=True,
        env=env if env is not None else _clean_env(),
        timeout=120,
    )
    if check and proc.returncode != 0:
        raise AssertionError(
            f"{tool} {' '.join(args)} exited {proc.returncode}\n"
            f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
        )
    return proc


def emit(root: Path, sender: str, *, event_type: str = "tropo.message.sent",
         subject: str, data: dict, correlationid: str | None = None,
         final: bool | None = None, env: dict | None = None,
         check: bool = True) -> subprocess.CompletedProcess:
    args = [
        "--type", event_type, "--source", f"/agents/{sender}", "--as", sender,
        "--lifecycle", "ephemeral", "--subject", subject, "--data", json.dumps(data),
    ]
    if correlationid:
        args += ["--correlationid", correlationid]
    if final is True:
        args.append("--final")
    elif final is False:
        args.append("--not-final")
    return run_tool(root, "tropo-emit-event.py", *args, env=env, check=check)


def request(root: Path, sender: str, recipient: str, body: str, **kw) -> dict:
    proc = emit(
        root, sender, subject=AGENTS[recipient][1],
        data={"reply_required": True, "body": body}, **kw,
    )
    return json.loads(proc.stdout)


def reply(root: Path, sender: str, recipient: str, correlationid: str, *,
          final: bool, body: str = "answer", **kw) -> dict:
    proc = emit(
        root, sender, event_type="tropo.message.replied",
        subject=AGENTS[recipient][1], data={"body": body},
        correlationid=correlationid, final=final, **kw,
    )
    return json.loads(proc.stdout)


def tree_bytes(root: Path) -> dict[str, bytes]:
    """Every file under the Studio except the copied tools, by content."""
    snapshot = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith("vault/tools/") or not path.is_file():
            continue
        snapshot[rel] = path.read_bytes()
    # Every wrapped call appends one observational line (events capsule Rule 16, tool-call log).
    return without_observational(snapshot)


def changed_paths(before: dict[str, bytes], after: dict[str, bytes]) -> list[str]:
    """Paths added, removed or rewritten; names, so a failure reads cleanly."""
    return sorted(
        rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel)
    )


def sent_view(root: Path, sender: str) -> dict:
    proc = run_tool(root, "tropo-check-events.py", "--as", sender, "--sent", "--json")
    return json.loads(proc.stdout)


def outstanding_ids(payload: dict) -> set[str]:
    return {ev["event_uid"] for ev in payload["outstanding_sent_requests"]}


# ---------------------------------------------------------------------------
# AC1 — the sender's view
# ---------------------------------------------------------------------------

class SentView(unittest.TestCase):
    """`check-events --as <slug> --sent` lists the caller's own open requests."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = make_studio(Path(cls._tmp.name))
        plant_v2_marker(cls.root)
        root = cls.root
        # alice's own requests, one per finality/correlation shape.
        cls.open_plain = request(root, "alice", "bob", "no reply at all")["event_uid"]
        cls.open_nonfinal = request(root, "alice", "carol", "partial answer")["event_uid"]
        reply(root, "carol", "alice", cls.open_nonfinal, final=False, body="working")
        cls.closed = request(root, "alice", "bob", "fully answered")["event_uid"]
        reply(root, "bob", "alice", cls.closed, final=True, body="done")
        cls.wrong_corr = request(root, "alice", "bob", "answered on the wrong thread")["event_uid"]
        reply(root, "bob", "alice", cls.closed, final=True, body="meant for the other")
        cls.blank_final = request(root, "alice", "carol", "blank terminal answer")["event_uid"]
        # The door refuses a body-less terminal reply, so plant one the way a
        # bypassing writer would; the reader must still keep the thread open.
        writer = event_identity.derive_writer_instance_uid(
            root, AGENTS["carol"][1], activation_uid=AGENTS["carol"][3]
        )
        event_identity.append_stream_event(root, writer, {
            "specversion": "1.0", "type": "tropo.message.replied",
            "source": "/agents/carol", "time": "2026-09-13T23:59:00Z",
            "source_uid": AGENTS["carol"][1], "lifecycle": "ephemeral",
            "subject": AGENTS["alice"][1], "correlationid": cls.blank_final,
            "data": {"message": "not renderable", "final": True},
        })
        # Somebody else's request TO alice: the recipient view's business only.
        cls.bobs_request = request(root, "bob", "alice", "bob asks alice")["event_uid"]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_lists_exactly_the_callers_unanswered_requests(self) -> None:
        payload = sent_view(self.root, "alice")
        self.assertEqual(payload["view"], "sent")
        self.assertIn("outstanding", payload["label"])
        self.assertEqual(payload["party_uid"], AGENTS["alice"][1])
        self.assertEqual(
            outstanding_ids(payload),
            {self.open_plain, self.open_nonfinal, self.wrong_corr, self.blank_final},
        )
        # Healthy baseline retained: the one terminally answered request is absent.
        self.assertNotIn(self.closed, outstanding_ids(payload))

    def test_another_senders_request_is_absent(self) -> None:
        alice = outstanding_ids(sent_view(self.root, "alice"))
        self.assertNotIn(self.bobs_request, alice)
        # Control: the same request IS bob's own outstanding request, so its
        # absence above is ownership filtering and not an unreadable event.
        self.assertEqual(outstanding_ids(sent_view(self.root, "bob")), {self.bobs_request})

    def test_nonterminal_and_nonrenderable_replies_are_reported_with_reasons(self) -> None:
        by_uid = {
            ev["event_uid"]: ev for ev in sent_view(self.root, "alice")["outstanding_sent_requests"]
        }
        reasons = {
            uid: [reason for _reply, reason in ev.get("_nonterminal_replies", [])]
            for uid, ev in by_uid.items()
        }
        self.assertEqual(reasons[self.open_nonfinal], ["final:false"])
        self.assertEqual(reasons[self.blank_final], ["no renderable body/body_file"])
        self.assertEqual(reasons[self.open_plain], [])
        self.assertEqual(reasons[self.wrong_corr], [])

    def test_recipient_view_is_unchanged(self) -> None:
        """Source control: the default scan still keys on subject."""
        check_events = _load("customer_bus_check_events_sentview", TOOLS / "tropo-check-events.py")
        union = event_identity.load_event_union(self.root)
        received = check_events.scan_unanswered_rr(
            AGENTS["alice"][1], AGENTS["alice"][2], event_union=union
        )
        self.assertEqual(
            {event_identity.immutable_event_uid(ev) for ev in received},
            {self.bobs_request},
        )
        sent = check_events.scan_unanswered_rr(
            AGENTS["alice"][1], AGENTS["alice"][2], event_union=union, sent=True
        )
        self.assertEqual(
            {event_identity.immutable_event_uid(ev) for ev in sent},
            {self.open_plain, self.open_nonfinal, self.wrong_corr, self.blank_final},
        )

    def test_agent_root_axis_is_the_callers_own(self) -> None:
        check_events = _load("customer_bus_check_events_root_axis", TOOLS / "tropo-check-events.py")
        union = [
            {"id": "r1", "event_uid": "evt_root_00000001", "type": "tropo.message.sent",
             "source_uid": AGENTS["alice"][2], "subject": AGENTS["bob"][1],
             "time": "2026-09-13T00:00:00Z", "data": {"reply_required": True, "body": "x"}},
        ]
        self.assertEqual(
            len(check_events.scan_unanswered_rr(
                AGENTS["alice"][1], AGENTS["alice"][2], event_union=union, sent=True)),
            1,
        )
        self.assertEqual(
            check_events.scan_unanswered_rr(
                AGENTS["bob"][1], AGENTS["bob"][2], event_union=union, sent=True),
            [],
        )

    def test_text_output_is_labelled_and_names_the_open_requests(self) -> None:
        proc = run_tool(self.root, "tropo-check-events.py", "--as", "alice", "--sent")
        self.assertIn("your own outstanding reply_required (4)", proc.stdout)
        self.assertIn(self.open_plain, proc.stdout)
        self.assertNotIn(self.bobs_request, proc.stdout)
        self.assertIn("NOT terminal (final:false)", proc.stdout)

    def test_a_final_reply_removes_the_request_from_the_view(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp))
            plant_v2_marker(root)
            uid = request(root, "alice", "bob", "round trip")["event_uid"]
            self.assertEqual(outstanding_ids(sent_view(root, "alice")), {uid})
            reply(root, "bob", "alice", uid, final=False, body="halfway")
            self.assertEqual(outstanding_ids(sent_view(root, "alice")), {uid})
            reply(root, "bob", "alice", uid, final=True, body="finished")
            self.assertEqual(outstanding_ids(sent_view(root, "alice")), set())

    def test_writes_nothing_with_projection_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp))
            plant_v2_marker(root)
            uid = request(root, "alice", "bob", "look without touching")["event_uid"]
            reply(root, "alice", "bob", uid, final=False, body="self note")
            projection = root / "vault" / "events" / "00-events-index.sqlite"
            self.assertFalse(projection.exists())
            before = tree_bytes(root)
            for args in (("--sent", "--json"), ("--sent",)):
                run_tool(root, "tropo-check-events.py", "--as", "alice", *args)
                run_tool(root, "tropo-check-events.py", "--as", "bob", *args)
            self.assertEqual(changed_paths(before, tree_bytes(root)), [])
            self.assertFalse(projection.exists())
            # Control: the ordinary drain over the same Studio DOES write a
            # receipt and cursor, so the equality above is about --sent.
            run_tool(root, "tropo-check-events.py", "--as", "bob", "--json")
            self.assertNotEqual(changed_paths(before, tree_bytes(root)), [])

    def test_writes_nothing_even_when_a_divergent_projection_would_heal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp))
            plant_v2_marker(root)
            request(root, "alice", "bob", "projection plant")
            run_tool(root, "tropo-rebuild-events-sqlite.py")
            request(root, "alice", "carol", "after the rebuild")  # dual-write keeps it complete
            # Diverge the derived projection the way a merge does: a stream row
            # lands with no local emit.
            writer = event_identity.derive_writer_instance_uid(
                root, AGENTS["carol"][1], activation_uid=AGENTS["carol"][3]
            )
            event_identity.append_stream_event(root, writer, {
                "specversion": "1.0", "type": "tropo.message.sent",
                "source": "/agents/carol", "time": "2026-09-13T23:00:00Z",
                "source_uid": AGENTS["carol"][1], "lifecycle": "ephemeral",
                "subject": AGENTS["alice"][1],
                "data": {"reply_required": True, "body": "merged in"},
            })
            projection = root / "vault" / "events" / "00-events-index.sqlite"
            self.assertFalse(event_identity.sqlite_projection_complete(
                projection, event_identity.load_event_union(root)))
            before = tree_bytes(root)
            run_tool(root, "tropo-check-events.py", "--as", "alice", "--sent", "--json")
            run_tool(root, "tropo-check-events.py", "--as", "alice", "--sent")
            self.assertEqual(changed_paths(before, tree_bytes(root)), [])
            # Control: the drain heals this projection on read.
            run_tool(root, "tropo-check-events.py", "--as", "alice", "--json")
            self.assertNotEqual(changed_paths(before, tree_bytes(root)), [])
            self.assertTrue(event_identity.sqlite_projection_complete(
                projection, event_identity.load_event_union(root)))

    def test_refuses_flags_it_would_otherwise_ignore(self) -> None:
        for flag in ("--count-only", "--until-answered", "--triage", "--all"):
            with self.subTest(flag=flag):
                proc = run_tool(
                    self.root, "tropo-check-events.py", "--as", "alice", "--sent", flag,
                    check=False,
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("--sent cannot be combined", proc.stderr)


# ---------------------------------------------------------------------------
# AC2 — emit stdout claims only persisted fields
# ---------------------------------------------------------------------------

class StdoutTruth(unittest.TestCase):
    """emit-event prints event_uid only when the persisted record carries it."""

    def test_legacy_emit_prints_no_event_uid_the_log_lacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp))
            printed = request(root, "alice", "bob", "legacy send")
            rows = (root / "vault" / "events" / "00-events.jsonl").read_text().splitlines()
            self.assertEqual(len(rows), 1)
            persisted = json.loads(rows[0])
            self.assertNotIn("event_uid", persisted)
            self.assertNotIn("event_uid", printed)
            self.assertEqual(printed["event_uid_derived"], "legacy_00000001")
            self.assertEqual(printed["id"], persisted["id"])
            self.assertEqual(printed["ts"], persisted["time"])
            self.assertIn("display_seq", printed)

    def test_companion_genesis_reads_both_stdout_shapes(self) -> None:
        # The other reader of this print (talos-t78 review): genesis reported
        # the whole JSON line for a legacy send once event_uid left the print.
        spec = importlib.util.spec_from_file_location(
            "stdout_truth_genesis_companions",
            Path(__file__).resolve().parents[1] / "tropo-genesis-companions.py")
        genesis = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(genesis)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp))
            legacy = request(root, "alice", "bob", "legacy send")
            self.assertEqual(genesis._emitted_event_uid(json.dumps(legacy)), "legacy_00000001")
            plant_v2_marker(root)
            v2 = request(root, "alice", "bob", "v2 send")
            self.assertEqual(genesis._emitted_event_uid(json.dumps(v2)), v2["event_uid"])

    def test_v2_emit_prints_the_persisted_event_uid_exactly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp))
            plant_v2_marker(root)
            printed = request(root, "alice", "bob", "v2 send")
            streams = list((root / "vault" / "events" / "streams").glob("*.jsonl"))
            self.assertEqual(len(streams), 1)
            persisted = json.loads(streams[0].read_text().splitlines()[-1])
            self.assertTrue(persisted["event_uid"].startswith("evt_"))
            self.assertEqual(printed["event_uid"], persisted["event_uid"])
            self.assertNotIn("event_uid_derived", printed)
            self.assertEqual(printed["id"], persisted["id"])
            self.assertEqual(printed["ts"], persisted["time"])

    def test_payload_constructor_directly(self) -> None:
        emitter = _load("customer_bus_emit_event", TOOLS / "tropo-emit-event.py")
        legacy = {"id": "00000042", "time": "2026-09-13T00:00:00Z", "display_seq": 7}
        self.assertEqual(
            emitter._stdout_payload(legacy),
            {"id": "00000042", "event_uid_derived": "legacy_00000042",
             "display_seq": 7, "ts": "2026-09-13T00:00:00Z"},
        )
        for blank in ("", None):
            with self.subTest(event_uid=blank):
                self.assertNotIn(
                    "event_uid", emitter._stdout_payload(dict(legacy, event_uid=blank))
                )
        real = dict(legacy, event_uid="evt_0123456789abcdef_00000001")
        payload = emitter._stdout_payload(real)
        self.assertEqual(payload["event_uid"], "evt_0123456789abcdef_00000001")
        self.assertNotIn("event_uid_derived", payload)
        # The identity function is untouched: it still derives the label.
        self.assertEqual(event_identity.immutable_event_uid(legacy), "legacy_00000042")


# ---------------------------------------------------------------------------
# Customer cutover fixtures (B1)
# ---------------------------------------------------------------------------

#: A customer Studio's own evidence: composite readable, legacy bare, composite
#: readable. None of these is an Argo uid.
EVIDENCE = (
    ("c0ffee00aa11", "customer-dev-spec-c0ffee00aa11.md", "dev-spec"),
    ("5eed1234", "5eed1234.md", "test-spec"),
    ("ab12cd34ef56", "customer-cutover-audit-ab12cd34ef56.md", "audit"),
)
EVIDENCE_UIDS = [uid for uid, _name, _type in EVIDENCE]
MARKER_REL = ".tropo/event-streams-v2.enabled"
LEGACY_REL = "vault/events/00-events.jsonl"


def write_evidence(root: Path) -> list[Path]:
    paths = []
    for uid, name, kind in EVIDENCE:
        path = root / "vault" / "files" / name
        path.write_text(
            f"---\nuid: {uid}\ntype: {kind}\nstatus: locked\n---\n\n"
            f"# Customer {kind}\n\nThis Studio's own {kind} record.\n",
            encoding="utf-8",
        )
        paths.append(path)
    return paths


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
        env=_clean_env(),
    ).stdout.strip()


def commit_all(root: Path, message: str) -> str:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


def init_git(root: Path) -> None:
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "fixture@tropo.local")
    git(root, "config", "user.name", "Fixture")


def no_git_env(base: Path) -> dict:
    """PATH holding nothing at all: `git` genuinely cannot be executed."""
    empty = base / "empty-path"
    empty.mkdir(exist_ok=True)
    return _clean_env(PATH=str(empty))


_FIXTURE_MINT = r"""
import importlib.util, json, sys
from pathlib import Path
root = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location(
    "fixture_event_identity", root / "vault" / "tools" / "lib" / "event_identity.py")
ei = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ei)
try:
    marker = ei.mint_cutover_marker(root, evidence_uids=sys.argv[2].split(","), enabled_by="fixture-op")
    loaded = ei.load_cutover_marker(root)
except Exception as exc:
    print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
    sys.exit(3)
print(json.dumps({"ok": True, "marker": marker, "loaded": loaded}))
"""


def fixture_mint(root: Path, uids=EVIDENCE_UIDS, env: dict | None = None) -> dict:
    """mint + load through the Studio's OWN copied lib, in a real process."""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", _FIXTURE_MINT, str(root), ",".join(uids)],
        cwd=root, capture_output=True, text=True, timeout=120,
        env=env if env is not None else _clean_env(),
    )
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise AssertionError(f"fixture mint crashed: {proc.stdout}\n{proc.stderr}")


def legacy_line(event_id: str, body: str, **over) -> str:
    row = {
        "id": event_id, "specversion": "1.0", "type": "tropo.message.sent",
        "source": "/agents/alice", "time": f"2026-09-01T00:00:{int(event_id) % 60:02d}Z",
        "source_uid": AGENTS["alice"][1], "lifecycle": "evergreen",
        "subject": AGENTS["bob"][1], "data": {"body": body},
    }
    row.update(over)
    return json.dumps(row, separators=(",", ":"))


# ---------------------------------------------------------------------------
# AC3 — one-time customer cutover (library + real processes)
# ---------------------------------------------------------------------------

class CustomerCutover(unittest.TestCase):
    """mint_cutover_marker binds this Studio's own evidence and exact epoch."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = make_studio(self.base)
        self.evidence = write_evidence(self.root)
        self.marker = self.root / MARKER_REL
        self.legacy = self.root / LEGACY_REL

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_plain_studio_mints_from_its_own_readable_and_bare_evidence(self) -> None:
        self.legacy.write_text(
            legacy_line("00000001", "one") + "\n"
            + legacy_line("00000002", "two") + "\n"
            + legacy_line("00000002", "two") + "\n"   # identical copy: deduplicated
            + "\n",                                    # blank physical row
            encoding="utf-8",
        )
        before = self.legacy.read_bytes()
        result = fixture_mint(self.root)
        self.assertTrue(result["ok"], result)
        marker = result["marker"]
        self.assertEqual(result["loaded"], marker)
        self.assertEqual(json.loads(self.marker.read_text()), marker)
        self.assertEqual(
            [marker["dev_spec_uid"], marker["test_spec_uid"], marker["audit_uid"]],
            EVIDENCE_UIDS,
        )
        self.assertEqual(
            [marker["dev_spec_sha256"], marker["test_spec_sha256"], marker["audit_sha256"]],
            [sha256(path) for path in self.evidence],
        )
        self.assertEqual(marker["baseline_main_commit"], "0" * 40)
        self.assertEqual(marker["legacy_epoch_sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(marker["legacy_physical_rows"], 4)
        self.assertEqual(marker["legacy_unique_events"], 2)
        self.assertEqual(marker["enabled_by"], "fixture-op")
        self.assertEqual(self.legacy.read_bytes(), before, "the epoch is frozen, never rewritten")
        self.assertEqual(frozenset(marker), event_identity.CUTOVER_MARKER_KEYS)

    def test_genuinely_empty_epochs_are_valid(self) -> None:
        cases = (("absent", None, 0), ("empty", b"", 0), ("blank-only", b"\n\n", 2))
        for name, content, rows in cases:
            with self.subTest(epoch=name), tempfile.TemporaryDirectory() as tmp:
                root = make_studio(Path(tmp))
                write_evidence(root)
                legacy = root / LEGACY_REL
                if content is not None:
                    legacy.write_bytes(content)
                result = fixture_mint(root)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["marker"]["legacy_unique_events"], 0)
                self.assertEqual(result["marker"]["legacy_physical_rows"], rows)
                self.assertEqual(legacy.read_bytes(), content or b"")
                self.assertEqual(
                    result["marker"]["legacy_epoch_sha256"],
                    hashlib.sha256(content or b"").hexdigest(),
                )

    def test_second_mint_refuses_and_leaves_the_marker_unchanged(self) -> None:
        self.assertTrue(fixture_mint(self.root)["ok"])
        before = self.marker.read_bytes()
        second = fixture_mint(self.root)
        self.assertFalse(second["ok"])
        self.assertIn("already exists", second["error"])
        self.assertEqual(self.marker.read_bytes(), before)

    def test_racing_mints_create_exactly_one_marker(self) -> None:
        go = self.base / "go"
        racer = (
            "import time, sys\nfrom pathlib import Path\n"
            f"while not Path({str(go)!r}).exists(): time.sleep(0.005)\n"
        ) + _FIXTURE_MINT
        procs = [
            subprocess.Popen(
                [sys.executable, "-B", "-c", racer, str(self.root), ",".join(EVIDENCE_UIDS)],
                cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env=_clean_env(),
            )
            for _ in range(6)
        ]
        time.sleep(0.5)
        go.write_text("go")
        results = [json.loads(p.communicate(timeout=120)[0]) for p in procs]
        winners = [r for r in results if r["ok"]]
        self.assertEqual(len(winners), 1, results)
        for loser in (r for r in results if not r["ok"]):
            self.assertIn("already exists", loser["error"])
        self.assertEqual(json.loads(self.marker.read_text()), winners[0]["marker"])
        self.assertEqual(event_identity.load_cutover_marker(self.root), winners[0]["marker"])

    def test_tamper_after_cutover_refuses_and_restore_recovers(self) -> None:
        self.legacy.write_text(legacy_line("00000001", "frozen") + "\n", encoding="utf-8")
        self.assertTrue(fixture_mint(self.root)["ok"])
        dev = self.evidence[0]
        original = dev.read_bytes()

        dev.write_bytes(original.replace(b"own dev-spec", b"own EDITED dev-spec"))
        with self.assertRaisesRegex(RuntimeError, "evidence hash mismatch"):
            event_identity.load_cutover_marker(self.root)
        dev.write_bytes(original)
        self.assertIsNotNone(event_identity.load_cutover_marker(self.root))

        moved = dev.with_name("elsewhere.md")
        dev.rename(moved)
        dev.symlink_to(moved.name)
        with self.assertRaisesRegex(RuntimeError, "missing/nonregular"):
            event_identity.load_cutover_marker(self.root)
        dev.unlink()
        with self.assertRaisesRegex(RuntimeError, "missing/nonregular"):
            event_identity.load_cutover_marker(self.root)
        moved.rename(dev)
        self.assertIsNotNone(event_identity.load_cutover_marker(self.root))

        twin = self.root / "vault" / "files" / f"{EVIDENCE_UIDS[0]}.md"
        twin.write_bytes(original)
        with self.assertRaisesRegex(RuntimeError, "cannot be resolved"):
            event_identity.load_cutover_marker(self.root)
        twin.unlink()

        frozen = self.legacy.read_bytes()
        self.legacy.write_bytes(frozen + (legacy_line("00000002", "late") + "\n").encode())
        with self.assertRaisesRegex(RuntimeError, "legacy epoch hash"):
            event_identity.load_cutover_marker(self.root)
        self.legacy.write_bytes(frozen)
        self.assertIsNotNone(event_identity.load_cutover_marker(self.root))

        marker = json.loads(self.marker.read_text())
        for key, value, message in (
            ("audit_uid", "f15a9b85", "missing/nonregular"),
            ("audit_uid", "../../etc", "is invalid"),
            ("legacy_unique_events", -1, "legacy_unique_events is invalid"),
            ("legacy_unique_events", 2, "legacy_unique_events is invalid"),
        ):
            with self.subTest(key=key, value=value):
                self.marker.write_text(json.dumps(dict(marker, **{key: value})))
                with self.assertRaisesRegex(RuntimeError, message):
                    event_identity.load_cutover_marker(self.root)
        self.marker.write_text(json.dumps(marker))
        self.assertIsNotNone(event_identity.load_cutover_marker(self.root))

    def test_invalid_inputs_refuse_before_any_write(self) -> None:
        missing = self.evidence[2]
        cases = (
            ("two uids", EVIDENCE_UIDS[:2], "exactly three"),
            ("duplicate", [EVIDENCE_UIDS[0]] * 3, "distinct"),
            ("bad shape", [EVIDENCE_UIDS[0], EVIDENCE_UIDS[1], "NOT-A-UID"], "not a governed UID"),
            ("unknown record", [EVIDENCE_UIDS[0], EVIDENCE_UIDS[1], "deadbeef"], "missing/nonregular"),
        )
        for name, uids, message in cases:
            with self.subTest(case=name):
                result = fixture_mint(self.root, uids)
                self.assertFalse(result["ok"])
                self.assertIn(message, result["error"])
                self.assertFalse(self.marker.exists())
                self.assertFalse(self.legacy.exists(), "no epoch file before inputs validate")

        moved = missing.with_name("real-audit.md")
        missing.rename(moved)
        missing.symlink_to(moved.name)
        result = fixture_mint(self.root)
        self.assertFalse(result["ok"])
        self.assertIn("missing/nonregular", result["error"])
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.legacy.exists())
        missing.unlink()
        moved.rename(missing)
        # Control: the same Studio, inputs repaired, mints.
        self.assertTrue(fixture_mint(self.root)["ok"])

    def test_relations_writer_preserves_readable_and_bare_pinned_evidence(self) -> None:
        legacy_nav = "\n<!-- nav-block:start -->\nOld generated navigation\n<!-- nav-block:end -->\n"
        for path in self.evidence:
            path.write_text(path.read_text() + legacy_nav)
        original = {path: path.read_bytes() for path in self.evidence}
        command = [sys.executable, "-B", str(TOOLS / "tropo-generate-relations-header.py"),
                   "--vault-root", str(self.root), "--write", str(self.root / "vault/files")]
        # This runs the WORKING Studio's own tool, so its tool-call log line must go to a
        # temp root, never the live log (events capsule Rule 16; f0159d2e3913 residual).
        live_env = _clean_env(TROPO_TELEMETRY_ROOT=str(self.root.parent / "telemetry-root"),
                              TROPO_ORIGIN="test")
        # The renderer really writes these inputs without a marker.
        ordinary = subprocess.run(command, env=live_env, capture_output=True, text=True)
        self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
        self.assertTrue(all(path.read_bytes() != raw for path, raw in original.items()))
        for path, raw in original.items():
            path.write_bytes(raw)
        marker = event_identity.mint_cutover_marker(self.root,
            evidence_uids=EVIDENCE_UIDS, enabled_by="fixture")
        frozen = subprocess.run(command, env=live_env, capture_output=True, text=True)
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        self.assertEqual(frozen.stderr.count("SKIP (cutover-pinned evidence"), 3)
        self.assertEqual({path: path.read_bytes() for path in self.evidence}, original)
        self.assertEqual(event_identity.load_cutover_marker(self.root), marker)
        # A readable/bare ambiguity must stop the writer, not remove the pin.
        twin = self.root / "vault/files" / (EVIDENCE_UIDS[0] + ".md")
        twin.write_bytes(self.evidence[0].read_bytes())
        ambiguous = subprocess.run(command, env=live_env, capture_output=True, text=True)
        self.assertEqual(ambiguous.returncode, 1)
        self.assertIn("cannot resolve cutover-pinned evidence", ambiguous.stderr)
        self.assertEqual({path: path.read_bytes() for path in self.evidence}, original)
        twin.unlink()
        restored = subprocess.run(command, env=live_env, capture_output=True, text=True)
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(event_identity.load_cutover_marker(self.root), marker)

    def test_forward_only_history_refuses_cutover(self) -> None:
        streams = self.root / "vault" / "events" / "streams"
        streams.mkdir(parents=True)
        (streams / "0123456789abcdef.jsonl").write_text('{"id":"x"}\n', encoding="utf-8")
        result = fixture_mint(self.root)
        self.assertFalse(result["ok"])
        self.assertIn("forward-only", result["error"])
        self.assertFalse(self.marker.exists())

    def test_git_studio_binds_a_real_commit_and_refuses_zero(self) -> None:
        init_git(self.root)
        uncommitted = fixture_mint(self.root)
        self.assertFalse(uncommitted["ok"])
        self.assertIn("no commit", uncommitted["error"])
        self.assertFalse(self.marker.exists())

        head = commit_all(self.root, "customer evidence")
        result = fixture_mint(self.root)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["marker"]["baseline_main_commit"], head)

        planted = dict(result["marker"], baseline_main_commit="0" * 40)
        self.marker.write_text(json.dumps(planted))
        with self.assertRaisesRegex(RuntimeError, "all-zero.*Git"):
            event_identity.load_cutover_marker(self.root)
        # Control: the identical all-zero marker is valid once the Studio is
        # plain files, so the refusal above is the Git binding and nothing else.
        shutil.rmtree(self.root / ".git")
        self.assertEqual(event_identity.load_cutover_marker(self.root), planted)

    def test_git_studio_refuses_evidence_not_committed_at_head(self) -> None:
        init_git(self.root)
        self.evidence[1].unlink()
        commit_all(self.root, "without test evidence")
        write_evidence(self.root)
        result = fixture_mint(self.root)
        self.assertFalse(result["ok"])
        self.assertIn("not committed at HEAD", result["error"])
        self.assertFalse(self.marker.exists())

    def test_plain_studio_without_a_git_executable(self) -> None:
        env = no_git_env(self.base)
        probe = subprocess.run(
            [sys.executable, "-c", "import shutil; print(shutil.which('git'))"],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(probe.stdout.strip(), "None", "fixture must really lack git")
        result = fixture_mint(self.root, env=env)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["marker"]["baseline_main_commit"], "0" * 40)

        # A Studio that carries .git while git cannot run is not guessed plain.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp))
            write_evidence(root)
            init_git(root)
            commit_all(root, "evidence")
            refused = fixture_mint(root, env=env)
            self.assertFalse(refused["ok"])
            self.assertIn("Git verification unavailable", refused["error"])
            self.assertFalse((root / MARKER_REL).exists())

    def test_mint_waits_for_an_in_flight_legacy_append(self) -> None:
        """The freeze happens under the legacy writers' own append lock."""
        import fcntl

        self.legacy.write_text(legacy_line("00000001", "before") + "\n", encoding="utf-8")
        holder = open(self.legacy, "a+")
        fcntl.flock(holder.fileno(), fcntl.LOCK_EX)  # a legacy writer mid-append
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", _FIXTURE_MINT, str(self.root), ",".join(EVIDENCE_UIDS)],
            cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=_clean_env(),
        )
        try:
            time.sleep(1.5)
            self.assertIsNone(proc.poll(), "mint must wait for the in-flight append")
            self.assertFalse(self.marker.exists(), "no freeze while a legacy append holds the lock")
            holder.write(legacy_line("00000002", "landed while the mint waited") + "\n")
            holder.flush()
        finally:
            fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
            holder.close()
        result = json.loads(proc.communicate(timeout=120)[0])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["marker"]["legacy_unique_events"], 2)
        self.assertEqual(result["marker"]["legacy_epoch_sha256"], sha256(self.legacy))

    def test_evidence_changed_while_waiting_leaves_no_invalid_marker(self) -> None:
        """A mint never leaves behind a marker that is invalid the moment it lands."""
        import fcntl

        self.legacy.write_bytes(b"")
        holder = open(self.legacy, "a+")
        fcntl.flock(holder.fileno(), fcntl.LOCK_EX)
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", _FIXTURE_MINT, str(self.root), ",".join(EVIDENCE_UIDS)],
            cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=_clean_env(),
        )
        try:
            time.sleep(1.5)  # validated and hashed; now waiting on the lock
            self.assertIsNone(proc.poll())
            audit = self.evidence[2]
            audit.write_bytes(audit.read_bytes() + b"\nedited while the mint waited\n")
        finally:
            fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
            holder.close()
        result = json.loads(proc.communicate(timeout=120)[0])
        self.assertFalse(result["ok"], result)
        self.assertIn("evidence hash mismatch", result["error"])
        self.assertFalse(self.marker.exists(), "the refused mint removed its own marker")
        # Control: minting against the evidence as it now stands succeeds.
        self.assertTrue(fixture_mint(self.root)["ok"])

    def test_paused_legacy_emitter_cannot_append_to_the_frozen_epoch(self) -> None:
        request(self.root, "alice", "bob", "pre-cutover legacy request")
        self.assertIsNone(event_identity.load_cutover_marker(self.root))

        def paused_emit(cut_over: bool) -> tuple[subprocess.CompletedProcess, dict | None]:
            """Run the real emitter, paused inside its legacy-mode decision.

            A stand-in `git` first on PATH parks the emitter's first probe of
            main for the cutover marker, which it makes only after finding no
            local marker, and before it opens or locks the legacy log. The
            test mints while it is parked, then lets it continue. No hook in
            production code; the pause is a real process waiting on a file.
            """
            gate = Path(tempfile.mkdtemp(dir=self.base))
            fake_bin = gate / "bin"
            fake_bin.mkdir()
            fake_git = fake_bin / "git"
            fake_git.write_text(
                f"#!{sys.executable}\n"
                "import sys, time\nfrom pathlib import Path\n"
                f"gate = Path({str(gate)!r})\n"
                "if 'cat-file' in sys.argv and not (gate / 'parked').exists():\n"
                "    (gate / 'parked').write_text('parked')\n"
                "    while not (gate / 'go').exists():\n"
                "        time.sleep(0.01)\n"
                "sys.exit(128 if 'rev-parse' in sys.argv else 1)\n",
                encoding="utf-8",
            )
            fake_git.chmod(0o755)
            env = _clean_env(PATH=f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")
            proc = subprocess.Popen(
                [sys.executable, "-B", str(self.root / "vault/tools/tropo-emit-event.py"),
                 "--type", "tropo.message.sent", "--source", "/agents/alice", "--as", "alice",
                 "--lifecycle", "ephemeral", "--subject", AGENTS["bob"][1],
                 "--data", json.dumps({"reply_required": True, "body": "raced"})],
                cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env=env,
            )
            marker = None
            try:
                deadline = time.monotonic() + 60
                while not (gate / "parked").exists():
                    self.assertIsNone(proc.poll(), "emitter exited before its mode decision")
                    self.assertLess(time.monotonic(), deadline, "emitter never parked")
                    time.sleep(0.01)
                if cut_over:
                    marker = event_identity.mint_cutover_marker(
                        self.root, evidence_uids=EVIDENCE_UIDS, enabled_by="interleave")
            finally:
                (gate / "go").write_text("go")
            out, err = proc.communicate(timeout=120)
            return subprocess.CompletedProcess(proc.args, proc.returncode, out, err), marker

        # Control: with no cutover the paused emitter really was a legacy writer.
        control, _ = paused_emit(cut_over=False)
        self.assertEqual(control.returncode, 0, control.stderr)
        self.assertEqual(json.loads(control.stdout)["event_uid_derived"], "legacy_00000002")
        self.assertEqual(len(self.legacy.read_text().splitlines()), 2)

        raced, marker = paused_emit(cut_over=True)
        self.assertEqual(raced.returncode, 0, raced.stderr)
        printed = json.loads(raced.stdout)
        self.assertTrue(printed.get("event_uid", "").startswith("evt_"), printed)
        self.assertEqual(marker["legacy_unique_events"], 2)
        self.assertEqual(sha256(self.legacy), marker["legacy_epoch_sha256"],
                         "no post-freeze legacy append")
        self.assertEqual(event_identity.load_cutover_marker(self.root), marker)
        persisted = [
            json.loads(line)
            for stream in (self.root / "vault/events/streams").glob("*.jsonl")
            for line in stream.read_text().splitlines()
        ]
        self.assertEqual([ev["event_uid"] for ev in persisted], [printed["event_uid"]])


# ---------------------------------------------------------------------------
# AC4 — explicit genesis evidence; no evidence means no marker
# ---------------------------------------------------------------------------

def genesis(root: Path, *extra: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return run_tool(root, "tropo-mint-id.py", "--kind", "studio", *extra, env=env, check=False)


class GenesisCLI(unittest.TestCase):
    """tropo-mint-id --kind studio [--cutover-evidence dev,test,audit]."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_studio(Path(self._tmp.name))
        write_evidence(self.root)
        self.marker = self.root / MARKER_REL
        self.manifest = self.root / ".tropo" / "studio-identity.md"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_no_evidence_genesis_is_unchanged_legacy(self) -> None:
        first = genesis(self.root)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertNotIn("cutover", first.stderr)
        self.assertTrue(self.manifest.is_file())
        self.assertFalse(self.marker.exists())
        self.assertFalse(os.path.lexists(self.root / LEGACY_REL))
        printed = request(self.root, "alice", "bob", "legacy after plain genesis")
        self.assertNotIn("event_uid", printed)
        self.assertFalse((self.root / "vault/events/streams").exists())
        again = genesis(self.root)
        self.assertEqual(again.stdout, first.stdout, "genesis identity is idempotent")

    def test_explicit_evidence_enables_the_customer_marker(self) -> None:
        proc = genesis(self.root, "--cutover-evidence", ",".join(EVIDENCE_UIDS),
                       "--minted-by", "founder-op")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(proc.stdout.split()), 1, "stdout is still exactly the studio id")
        self.assertIn("event-ledger cutover enabled", proc.stderr)
        marker = event_identity.load_cutover_marker(self.root)
        self.assertEqual(marker["enabled_by"], "founder-op")
        self.assertEqual(marker["legacy_unique_events"], 0)
        self.assertEqual(
            [marker["dev_spec_uid"], marker["test_spec_uid"], marker["audit_uid"]], EVIDENCE_UIDS)
        printed = request(self.root, "alice", "bob", "first v2 send")
        self.assertTrue(printed["event_uid"].startswith("evt_"))

    def test_cutover_after_plain_genesis_keeps_identity_and_is_one_time(self) -> None:
        plain = genesis(self.root)
        request(self.root, "alice", "bob", "legacy before the operator opted in")
        enabled = genesis(self.root, "--cutover-evidence", ",".join(EVIDENCE_UIDS))
        self.assertEqual(enabled.returncode, 0, enabled.stderr)
        self.assertEqual(enabled.stdout, plain.stdout)
        self.assertEqual(event_identity.load_cutover_marker(self.root)["legacy_unique_events"], 1)
        before = self.marker.read_bytes()
        repeat = genesis(self.root, "--cutover-evidence", ",".join(EVIDENCE_UIDS))
        self.assertEqual(repeat.returncode, 1)
        self.assertEqual(repeat.stdout, plain.stdout)
        self.assertIn("cutover request failed", repeat.stderr)
        self.assertNotIn("legacy event mode", repeat.stderr)
        self.assertTrue(event_identity.streams_enabled(self.root))
        self.assertIn("already exists", repeat.stderr)
        self.assertEqual(self.marker.read_bytes(), before)

    def test_misuse_refuses_before_genesis_or_marker(self) -> None:
        good = ",".join(EVIDENCE_UIDS)
        cases = (
            ("wrong kind", ["--kind", "file", "--cutover-evidence", good]),
            ("two uids", ["--kind", "studio", "--cutover-evidence", ",".join(EVIDENCE_UIDS[:2])]),
            ("bad shape", ["--kind", "studio", "--cutover-evidence", good + "X"]),
            ("duplicates", ["--kind", "studio", "--cutover-evidence",
                            ",".join([EVIDENCE_UIDS[0]] * 3)]),
        )
        for name, args in cases:
            with self.subTest(case=name):
                proc = run_tool(self.root, "tropo-mint-id.py", *args, check=False)
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("--cutover-evidence", proc.stderr)
                self.assertEqual(proc.stdout, "")
                self.assertFalse(self.manifest.exists())
                self.assertFalse(self.marker.exists())

    def test_invalid_evidence_reports_honestly_and_writes_no_marker(self) -> None:
        self.assertEqual(genesis(self.root).returncode, 0)
        proc = genesis(self.root, "--cutover-evidence",
                       f"{EVIDENCE_UIDS[0]},{EVIDENCE_UIDS[1]},deadbeef")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("cutover request failed", proc.stderr)
        self.assertIn("no new cutover", proc.stderr)
        self.assertNotIn("legacy event mode", proc.stderr)
        self.assertFalse(self.marker.exists())
        self.assertIsNone(event_identity.load_cutover_marker(self.root))

    def test_broken_git_metadata_does_not_turn_genesis_cutover_into_plain_mode(self) -> None:
        ordinary = genesis(self.root)
        self.assertEqual(ordinary.returncode, 0)
        init_git(self.root)
        baseline = commit_all(self.root, "committed customer identity and evidence")
        head = self.root / ".git" / "HEAD"
        original = head.read_bytes()
        head.write_text("not a valid Git HEAD\n")
        probe = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"],
            cwd=self.root, env=_clean_env(), capture_output=True, text=True)
        self.assertNotEqual(probe.returncode, 0, "real Git must reject the damaged metadata")
        # Ordinary idempotent birth remains usable; only the explicit cutover
        # needs the unavailable Git binding.
        again = genesis(self.root)
        self.assertEqual(again.returncode, 0)
        self.assertEqual(again.stdout, ordinary.stdout)
        broken = genesis(self.root, "--cutover-evidence", ",".join(EVIDENCE_UIDS))
        self.assertEqual(broken.returncode, 1, broken.stderr)
        self.assertIn("Git verification unavailable", broken.stderr)
        self.assertFalse(self.marker.exists())
        self.assertFalse((self.root / LEGACY_REL).exists())
        head.write_bytes(original)
        restored = genesis(self.root, "--cutover-evidence", ",".join(EVIDENCE_UIDS))
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(restored.stdout, ordinary.stdout)
        self.assertEqual(event_identity.load_cutover_marker(self.root)["baseline_main_commit"], baseline)

    def test_failed_request_does_not_claim_legacy_for_an_invalid_existing_marker(self) -> None:
        self.assertEqual(genesis(self.root).returncode, 0)
        self.marker.write_text("{malformed marker")
        before = self.marker.read_bytes()
        failed = genesis(self.root, "--cutover-evidence", ",".join(EVIDENCE_UIDS))
        self.assertEqual(failed.returncode, 1)
        self.assertIn("cutover request failed", failed.stderr)
        self.assertNotIn("legacy event mode", failed.stderr)
        self.assertEqual(self.marker.read_bytes(), before)
        with self.assertRaises(RuntimeError):
            event_identity.load_cutover_marker(self.root)

    def test_argo_marker_remains_unshipped(self) -> None:
        build = _load("customer_bus_build_release", TOOLS / "tropo-build-release.py")
        self.assertTrue(any("event-streams-v2.enabled" in p for p in build.KERNEL_EXCLUDE_PATTERNS))
        self.assertTrue(build.should_exclude_kernel(str(ROOT / MARKER_REL)))
        self.assertFalse(build.should_exclude_kernel(str(ROOT / ".tropo/TROPO-CONTROL.md")))

    def test_argo_production_marker_still_verifies_unchanged(self) -> None:
        production = ROOT / MARKER_REL
        if not production.is_file():
            self.skipTest("no production marker in this checkout (a shipped box)")
        marker = event_identity.load_cutover_marker(ROOT)
        self.assertEqual(
            [marker["dev_spec_uid"], marker["test_spec_uid"], marker["audit_uid"]],
            list(ARGO_EVIDENCE),
        )


# ---------------------------------------------------------------------------
# AC5 — the composed customer path on Git and plain fixtures
# ---------------------------------------------------------------------------

class ComposedPath(unittest.TestCase):
    """Genesis -> emit -> non-final/final replies -> sender reads, end to end."""

    def setUp(self) -> None:
        self.production = {
            rel: (ROOT / rel).read_bytes() for rel in (MARKER_REL, LEGACY_REL)
            if (ROOT / rel).is_file()
        }

    def tearDown(self) -> None:
        for rel, content in self.production.items():
            self.assertEqual((ROOT / rel).read_bytes(), content, f"production {rel} touched")

    def test_the_observational_exclusion_still_catches_a_real_write(self) -> None:
        """Negative case for the Rule 16 reconciliation in tree_bytes: a write planted
        into the SAME read-only call (via sitecustomize) is still a changed path; only
        the tool-call log's own two observational paths are excluded."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = make_studio(base)
            plant = base / "plant"
            plant.mkdir()
            (plant / "sitecustomize.py").write_text(
                "from pathlib import Path\n"
                "Path('vault/files').mkdir(parents=True, exist_ok=True)\n"
                "Path('vault/files/planted-f0159d2e3913.md').write_text('planted\\n')\n")
            before = tree_bytes(root)
            run_tool(root, "tropo-check-events.py", "--as", "alice", "--sent", "--json",
                     env=_clean_env(PYTHONPATH=str(plant)), check=False)
            self.assertEqual(changed_paths(before, tree_bytes(root)),
                             ["vault/files/planted-f0159d2e3913.md"])
            self.assertTrue(list((root / ".tropo-studio/tool-log").glob("*/*.jsonl")),
                            "the call must have logged, or the exclusion was not exercised")

    def _walk(self, shape: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = make_studio(base)
            write_evidence(root)
            env = no_git_env(base) if shape == "plain-no-git-executable" else _clean_env()
            if shape == "git":
                init_git(root)
            # Life before the operator opts in: one legacy request, unanswered.
            legacy_req = request(root, "alice", "bob", "asked before cutover", env=env)
            self.assertNotIn("event_uid", legacy_req)
            head = commit_all(root, "studio before cutover") if shape == "git" else None

            proc = genesis(root, "--cutover-evidence", ",".join(EVIDENCE_UIDS), env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            marker = event_identity.load_cutover_marker(root)
            self.assertEqual(marker["baseline_main_commit"], head or "0" * 40)
            self.assertEqual(marker["legacy_unique_events"], 1)
            frozen = (root / LEGACY_REL).read_bytes()

            ask = request(root, "alice", "bob", "asked after cutover", env=env)
            persisted = [
                json.loads(line)
                for stream in (root / "vault/events/streams").glob("*.jsonl")
                for line in stream.read_text().splitlines()
            ]
            self.assertEqual([ev["event_uid"] for ev in persisted], [ask["event_uid"]])

            def sent(sender: str) -> dict:
                out = run_tool(root, "tropo-check-events.py", "--as", sender, "--sent", "--json",
                               env=env)
                return {
                    event_identity.immutable_event_uid(ev): ev
                    for ev in json.loads(out.stdout)["outstanding_sent_requests"]
                }

            legacy_uid = legacy_req["event_uid_derived"]
            self.assertEqual(set(sent("alice")), {legacy_uid, ask["event_uid"]})
            self.assertEqual(sent("bob"), {})

            before = tree_bytes(root)
            sent("alice")
            self.assertEqual(changed_paths(before, tree_bytes(root)), [])

            reply(root, "bob", "alice", ask["event_uid"], final=False, body="on it", env=env)
            open_now = sent("alice")
            self.assertIn(ask["event_uid"], open_now)
            self.assertEqual(
                [reason for _r, reason in open_now[ask["event_uid"]]["_nonterminal_replies"]],
                ["final:false"],
            )
            reply(root, "bob", "alice", ask["event_uid"], final=True, body="done", env=env)
            self.assertEqual(set(sent("alice")), {legacy_uid})
            reply(root, "bob", "alice", legacy_req["id"], final=True, body="late, but done",
                  env=env)
            self.assertEqual(sent("alice"), {})

            self.assertEqual((root / LEGACY_REL).read_bytes(), frozen)
            self.assertEqual(event_identity.load_cutover_marker(root), marker)

    def test_git_studio(self) -> None:
        self._walk("git")

    def test_plain_files_studio(self) -> None:
        self._walk("plain")

    def test_plain_files_studio_with_no_git_executable(self) -> None:
        self._walk("plain-no-git-executable")


if __name__ == "__main__":
    unittest.main()
