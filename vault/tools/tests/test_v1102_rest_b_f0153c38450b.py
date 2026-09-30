"""v1.102 spec B f0153c38450b — a task closes in one gesture, and events are queried by their work.

Dev-spec f0153c38450b (argus-a202, locked on Mike's word '1, yes'), test-spec f0151c8939a0,
run f0159214359b. Built by talos-t99. One class per acceptance criterion; the method names are
the test-spec's.

Every test runs in a STREAMS-MODE SURROGATE Studio (GIT_* and TROPO_* scrubbed, cwd pinned, a v2
cutover marker over planted evidence, as test_customer_event_bus.py does), never the real bus.
The close, the query, the index refresh and every event go through the product's own entry
points as subprocesses: tropo-close-task.py, tropo-query-events.py and the real emit door. An
emit is made to fail the way the door really fails, by a cutover marker it cannot read, and the
marker is restored before anything reads the bus.

Run under both runners and read the count: 0 tests is empty, never OK.
    cd vault/tools && python3 -m unittest tests.test_v1102_rest_b_f0153c38450b -v
    cd vault/tools && python3 -m pytest -q tests/test_v1102_rest_b_f0153c38450b.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import yaml

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import event_identity, work_activity  # noqa: E402
from lib.distiller_capture import USAGE_EVENT_TYPE  # noqa: E402
from lib.open_work import is_closed  # noqa: E402

try:
    from .test_customer_event_bus import _clean_env, make_studio, plant_v2_marker
except ImportError:
    from test_customer_event_bus import _clean_env, make_studio, plant_v2_marker

#: The product tools a close and its readers call, beyond the event-bus fixture's own four.
REST_B_TOOLS = ("tropo-close-task.py", "tropo-query-events.py", "tropo-rebuild-index.py",
                "tropo-generate-relations-header.py", "tropo-navblock-strip.py",
                "tropo-generate-mint-registry.py", "tropo-work-record-hygiene.py",
                "tropo-render-backlog-board.py", "tropo-check-one.py")

TASK_CLOSED = "tropo.task.closed"
#: The eleven data keys of tropo.task.closed: spec B's ten, and implied_moves (f0158ee57013).
CLOSE_KEYS = {"work", "resolution", "closed_at", "closed_by", "verifier", "approver", "evidence",
              "note", "headline", "close_change_id", "implied_moves"}
HEADING = "## Closed by tropo-close-task.py — "
TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")

#: Principals the identity resolver reads (vault/files, type principal): uid -> (name, class).
PRINCIPALS = {
    "a1a1a1a1": ("alice", "agent"),
    "b0b0b0b0": ("bob", "agent"),
    "c0c0c0c0": ("carol", "agent"),
    "a9a90001": ("argus", "agent"),
    "e1e10001": ("Pat Human", "human"),
}
HUMAN = "Pat Human"   # the one human name the door resolves: the registry's display name


class _OpenProjection:
    """A viewer projection that shows every unsegmented event: enough for read_context_activity."""

    def visible_segments(self, viewer):
        return SimpleNamespace(ok=True, value=())


class Studio:
    """A streams-mode surrogate Studio with registered agents, principals and a human."""

    def __init__(self, base: Path):
        self.root = make_studio(base)
        tools = self.root / "vault" / "tools"
        for tool in REST_B_TOOLS:
            shutil.copy2(TOOLS / tool, tools / tool)
        shutil.copytree(TOOLS.parent / "capsules", self.root / "vault" / "capsules",
                        ignore=shutil.ignore_patterns("__pycache__"))
        identity = self.root / ".tropo" / "scripts" / "lib"
        identity.mkdir(parents=True)
        shutil.copy2(STUDIO / ".tropo" / "scripts" / "lib" / "_identity.py", identity / "_identity.py")
        plant_v2_marker(self.root)
        for uid, (name, principal_class) in PRINCIPALS.items():
            (self.root / "vault" / "files" / f"{uid}.md").write_text(
                f"---\nuid: '{uid}'\ntype: principal\nname: {name}\n"
                f"principal_class: {principal_class}\nstatus: active\n---\n", encoding="utf-8")
        registry = self.root / ".tropo-studio" / "registries" / "agent-registry.yaml"
        registry.parent.mkdir(parents=True)
        registry.write_text(f"agents:\n  'e1e10001':\n    name: {HUMAN}\n    type: human\n",
                            encoding="utf-8")

    # ── records ──────────────────────────────────────────────────────────────

    def path(self, uid: str) -> Path:
        return self.root / "vault" / "files" / f"{uid}.md"

    def task(self, uid: str, *, body: str = "Fixture task.\n", **fields) -> Path:
        """A task record; each field value is written as given (raw YAML); None drops a default."""
        values = {"type": "task", "title": f"Task {uid}", "status": "active", "state": "active",
                  "owner": "alice", "requested_by": "bob", "created": f"'{TODAY}'"}
        values.update(fields)
        lines = [f"uid: '{uid}'"] + [f"{key}: {value}" for key, value in values.items()
                                     if value is not None]
        path = self.path(uid)
        path.write_text("---\n" + "\n".join(lines) + "\n---\n\n" + body, encoding="utf-8")
        return path

    def bytes(self, uid: str) -> bytes:
        return self.path(uid).read_bytes()

    def front(self, uid: str) -> dict:
        text = self.path(uid).read_text(encoding="utf-8")
        return yaml.safe_load(text[4:text.index("\n---\n", 3)]) or {}

    def hand_edit(self, uid: str, set_: dict | None = None, drop=()) -> None:
        """Edit top-level front-matter lines by hand: replace or append `key: raw`, drop keys."""
        path = self.path(uid)
        text = path.read_text(encoding="utf-8")
        end = text.index("\n---\n", 3)
        lines = text[4:end].split("\n")
        remaining = dict(set_ or {})
        out = []
        for line in lines:
            key = line.split(":", 1)[0] if re.match(r"^[A-Za-z_][\w-]*:", line) else None
            if key in drop:
                continue
            if key in remaining:
                out.append(f"{key}: {remaining.pop(key)}")
                continue
            out.append(line)
        out += [f"{key}: {value}" for key, value in remaining.items()]
        path.write_text("---\n" + "\n".join(out) + text[end:], encoding="utf-8")

    def sections(self, uid: str) -> list[dict]:
        """The generated close sections, read by this test's own parser: {key: value}, plus
        `_heading` (the heading line) and `_lines` (every non-blank line under it)."""
        text = self.path(uid).read_text(encoding="utf-8")
        found = []
        for block in text.split("\n" + HEADING)[1:]:
            lines = block.split("\n")
            values = {"_heading": HEADING + lines[0], "_lines": []}
            for line in lines[1:]:
                if line.startswith("## "):
                    break
                if line.strip():
                    values["_lines"].append(line)
                    match = re.match(r"^- ([a-z_]+): (.*)$", line)
                    if match:
                        values[match.group(1)] = json.loads(match.group(2))
            found.append(values)
        return found

    # ── tools ────────────────────────────────────────────────────────────────

    def run(self, tool: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / tool), *args],
                              cwd=self.root, capture_output=True, text=True,
                              env=env if env is not None else _clean_env(), timeout=300)

    def close(self, uid: str, resolution: str = "done", *args: str,
              as_: str | None = "carol") -> subprocess.CompletedProcess:
        """tropo-close-task.py as a subprocess; never check=True (a test reads the exit)."""
        who = ["--as", as_] if as_ is not None else []
        return self.run("tropo-close-task.py", uid, "--resolution", resolution, *who, *args)

    def query(self, *args: str) -> subprocess.CompletedProcess:
        return self.run("tropo-query-events.py", *args)

    def emit(self, *args: str, as_: str = "alice") -> dict:
        done = self.run("tropo-emit-event.py", "--source", f"/agents/{as_}", "--as", as_,
                        "--lifecycle", "evergreen", *args)
        if done.returncode != 0:
            raise AssertionError(f"emit failed:\n{done.stdout}\n{done.stderr}")
        return json.loads(done.stdout.strip().splitlines()[-1])

    @contextlib.contextmanager
    def emit_fails(self):
        """The door refuses every emit while its cutover marker cannot be read."""
        marker = self.root / ".tropo" / "event-streams-v2.enabled"
        good = marker.read_bytes()
        marker.write_text("{not json\n", encoding="utf-8")
        try:
            yield
        finally:
            marker.write_bytes(good)

    def build_index(self) -> None:
        """A real full index, as a clone that has run `tropo-rebuild-index.py --apply` has."""
        done = self.run("tropo-rebuild-index.py", "--vault-path", str(self.root), "--apply",
                        "--skip-rehydrate")
        assert done.returncode == 0, done.stdout + done.stderr
        assert (self.root / "vault" / "00-index.sqlite").is_file(), "the surrogate index did not build"

    # ── the bus ──────────────────────────────────────────────────────────────

    def bus_events(self) -> list[dict]:
        """Every event line that parses, legacy and streams; a corrupt line is skipped here."""
        out = []
        store = self.root / "vault" / "events"
        for path in sorted(store.rglob("*.jsonl")) if store.is_dir() else []:
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    out.append(event)
        return out

    def closed_events(self, uid: str) -> list[dict]:
        """tropo.task.closed events for this task: by its work, or by a headline naming it."""
        out = []
        for event in self.bus_events():
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if event.get("type") == TASK_CLOSED and (
                    data.get("work") == uid or str(data.get("headline") or "").startswith(f"{uid} ")):
                out.append(event)
        return out

    def plant_stream(self, events: list[dict], stream: str = "5eed5eed5eed5eed") -> Path:
        """Events written straight into a stream file, in the door's own envelope shape."""
        path = self.root / "vault" / "events" / "streams" / f"{stream}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for seq, event in enumerate(events, 1):
            uid = f"evt_{stream}_{seq:08d}"
            envelope = {"specversion": "1.0", "source": "/agents/alice", "source_uid": "aaaa1111",
                        "lifecycle": "evergreen", **event, "id": uid, "event_uid": uid,
                        "writer_instance_uid": stream, "stream_uid": stream, "local_seq": seq}
            lines.append(json.dumps(envelope))
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        return path


class _Surrogate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="v1102-rest-b-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = Studio(self.tmp)
        self.root = self.studio.root

    def assertUnchanged(self, uid: str, before: bytes, done):
        self.assertEqual(self.studio.bytes(uid), before,
                         f"{uid}'s bytes changed\n{done.stdout}\n{done.stderr}")

    def assertClosed(self, uid: str, done, resolution: str = "done"):
        front = self.studio.front(uid)
        self.assertEqual((front.get("status"), front.get("resolution")), ("closed", resolution),
                         f"{uid} was not closed\n{done.stdout}\n{done.stderr}")


# ---------------------------------------------------------------------------
# AC1 — a task closes in one gesture that executes its capsule's move and writes its own time.
# ---------------------------------------------------------------------------

class TaskClosesInOneGesture(_Surrogate):
    def test_status_and_closed_at_land_together(self):
        self.studio.task("7a5c0001")
        done = self.studio.close("7a5c0001", "done", "--verifier", "bob")   # exit tolerated
        front = self.studio.front("7a5c0001")
        self.assertEqual(front.get("status"), "closed", f"no close happened\n{done.stderr}")
        self.assertTrue(front.get("closed_at"),
                        f"status closed was written without closed_at\n{done.stdout}\n{done.stderr}")

    def test_one_work_linked_event(self):
        self.studio.task("7a5c0002")
        before = datetime.now(timezone.utc)
        done = self.studio.close("7a5c0002", "done", "--verifier", "bob", "--evidence", "e1")
        self.assertEqual(done.returncode, 0, done.stderr)
        events = self.studio.closed_events("7a5c0002")
        self.assertEqual(len(events), 1, f"expected one {TASK_CLOSED}\n{done.stdout}\n{done.stderr}")
        data = events[0]["data"]
        self.assertEqual(data["work"], "7a5c0002")
        self.assertEqual(set(data), CLOSE_KEYS)
        stamped = datetime.strptime(data["closed_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertLess(abs((stamped - before).total_seconds()), 60)
        self.assertEqual(data["closed_at"], self.studio.front("7a5c0002")["closed_at"])

    def test_check_22_follows_the_capsule(self):
        fixtures = {
            # uid: (extra front matter, approver, warns?, words the warning must carry)
            "7a5c0a01": ({}, "alice", True, ("Check 22", "the owner 'alice'")),
            "7a5c0a02": ({}, "carol", False, ()),                      # only the closing actor
            "7a5c0a03": ({"endorsed_by": '["bob"]'}, "bob", False, ()),  # only endorsed_by
            "7a5c0a04": ({}, HUMAN, False, ()),                         # a human approver
            "7a5c0a05": ({"owner": "argus-a201"}, "argus", True,
                         ("argus-a201", "was not compared")),           # an unresolvable owner
            # The owner by principal uid, the approver by name: one principal, two spellings,
            # so a check that compared the strings would stay silent (sa.skeptic 228).
            "7a5c0a06": ({"owner": "'a1a1a1a1'"}, "alice", True, ("Check 22", "the owner 'a1a1a1a1'")),
        }
        for uid, (extra, approver, warns, words) in fixtures.items():
            with self.subTest(uid=uid, approver=approver):
                self.studio.task(uid, approval_required="true", **extra)
                done = self.studio.close(uid, "done", "--verifier", "bob", "--approver", approver)
                self.assertClosed(uid, done)
                check_22 = [line for line in done.stderr.splitlines() if "Check 22" in line]
                if warns:
                    self.assertTrue(check_22, f"no Check 22 warning\n{done.stderr}")
                    for word in words:
                        self.assertIn(word, "\n".join(check_22))
                else:
                    self.assertEqual(check_22, [], done.stderr)

    def test_generated_section_and_state_kept(self):
        path = self.studio.task("7a5c0003")
        path.chmod(0o644)
        note = "first line: with a colon\nsecond line"
        done = self.studio.close("7a5c0003", "done", "--verifier", "bob", "--note", note)
        self.assertEqual(path.stat().st_mode & 0o777, 0o644, "the close changed the record's mode")
        self.assertEqual(done.returncode, 0, done.stderr)
        front = self.studio.front("7a5c0003")
        sections = self.studio.sections("7a5c0003")
        self.assertEqual(len(sections), 1)
        section = sections[0]
        self.assertEqual(section["_heading"], f"{HEADING}{front['closed_by']}, {front['closed_at']}")
        for line in section["_lines"]:
            self.assertRegex(line, r"^- [a-z_]+: ")
            json.loads(line.split(": ", 1)[1])      # one JSON-encoded value per line
        for key in ("close_change_id", "closed_by", "closed_at"):
            self.assertEqual(section[key], front[key], key)
        self.assertEqual(section["note"], note)
        self.assertEqual(front.get("state"), "active")

    def test_refresh_failure_only_warns(self):
        # No index in this Studio, so the --only refresh refuses: a real refresh failure.
        self.studio.task("7a5c0004")
        done = self.studio.close("7a5c0004", "done", "--verifier", "bob", "--evidence", "e1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertClosed("7a5c0004", done)
        self.assertIn("tropo-rebuild-index.py --only 7a5c0004", done.stderr)

    def test_no_temporary_file_survives(self):
        self.studio.task("7a5c0005")
        self.studio.task("7a5c0006")
        files = self.root / "vault" / "files"
        before = sorted(p.name for p in files.iterdir())
        done = self.studio.close("7a5c0005", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(p.name for p in files.iterdir()), before)
        with self.studio.emit_fails():
            done = self.studio.close("7a5c0006", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertClosed("7a5c0006", done)
        self.assertEqual(sorted(p.name for p in files.iterdir()), before)


# ---------------------------------------------------------------------------
# AC2 — the close refuses only what is structurally impossible, and says why.
# ---------------------------------------------------------------------------

class CloseRefusesOnlyTheImpossible(_Surrogate):
    def test_only_declared_moves_close(self):
        cases = {
            # uid: (fields, --resolution, the status the message names)
            "7b000001": ({"status": "active"}, "rejected", "'active'"),
            "7b000002": ({"status": "done"}, "done", "'done'"),
            "7b000003": ({"status": "closed"}, "done", "no resolution"),
        }
        for uid, (fields, resolution, named) in cases.items():
            with self.subTest(uid=uid, status=fields["status"]):
                self.studio.task(uid, **fields)
                before = self.studio.bytes(uid)
                done = self.studio.close(uid, resolution)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertUnchanged(uid, before, done)
                self.assertIn(named, done.stderr)
                self.assertEqual(self.studio.closed_events(uid), [])

    def test_record_resolution_and_actor_refusals(self):
        self.studio.task("7b000011", type="note")
        self.studio.task("7b000012", status="closed", resolution="done")
        for uid in ("7b000013", "7b000014", "7b000015"):
            self.studio.task(uid)
        cases = [
            ("7b000011", ("done",), "carol", ("not a task",)),
            ("7b000012", ("cancelled",), "carol", ("Rule 11", "'done'")),
            ("7b000013", ("done",), None, ("no actor", "alice, bob, carol")),
            ("7b000014", ("done",), "argus-a201", ("does not resolve", "alice, bob, carol")),
            # Mike's ruling on RB7: the refusal also says what an agent does at a person's word.
            ("7b000015", ("done",), HUMAN, ("human principal", "cockpit", "close it as yourself",
                                            "--approver e1e10001", "--note")),
        ]
        for uid, args, actor, words in cases:
            with self.subTest(uid=uid, actor=actor):
                before = self.studio.bytes(uid)
                done = self.studio.close(uid, *args, as_=actor)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertUnchanged(uid, before, done)
                for word in words:
                    self.assertIn(word, done.stderr)
                self.assertEqual(self.studio.closed_events(uid), [])

    def test_unresolved_evidence_warns(self):
        self.studio.task("7b000021")
        done = self.studio.close("7b000021", "done", "--verifier", "bob",
                                 "--evidence", "no/such/thing.md")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.studio.front("7b000021")["evidence"], ["no/such/thing.md"])
        self.assertIn("'no/such/thing.md' resolves to nothing", done.stderr)

    def test_close_done_without_evidence_warns(self):
        self.studio.task("7b000031")
        self.studio.task("7b000032")
        done = self.studio.close("7b000031", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.studio.front("7b000031")["evidence"], [])
        self.assertIn("recorded no evidence", done.stderr)
        done = self.studio.close("7b000032", "cancelled")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.studio.front("7b000032")["evidence"], [])
        self.assertNotIn("recorded no evidence", done.stderr)

    def test_close_done_without_verifier_warns(self):
        self.studio.task("7b000041")
        done = self.studio.close("7b000041", "done", "--evidence", "e1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertClosed("7b000041", done)
        self.assertIn("Verification may be skipped if capsule-rule or work-item class doesn't "
                      "mandate it", done.stderr)

    def test_retry_is_a_no_op(self):
        self.studio.task("7b000051")
        first = self.studio.close("7b000051", "done", "--verifier", "bob")
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.studio.bytes("7b000051")
        done = self.studio.close("7b000051", "done", "--verifier", "someone-else", "--note", "again")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertUnchanged("7b000051", before, done)
        self.assertEqual(len(self.studio.closed_events("7b000051")), 1)

    def test_hand_close_is_reported_never_backfilled(self):
        at = "'2026-09-28T01:00:00Z'"
        self.studio.task("7b000061", status="closed", resolution="done", closed_at=at,
                         closed_by="carol", body="## Closed — carol, 2026-09-28T01:00:00Z\n\nBy hand.\n")
        self.studio.task("7b000062", status="closed", resolution="done", closed_at=at,
                         closed_by="carol",
                         body=(f"{HEADING}carol, 2026-09-28T01:00:00Z\n\n"
                               f"- closed_by: \"carol\"\n- closed_at: \"2026-09-28T01:00:00Z\"\n"))
        self.studio.task("7b000063", status="closed", resolution="done")
        for uid in ("7b000061", "7b000062", "7b000063"):
            with self.subTest(uid=uid):
                before = self.studio.bytes(uid)
                done = self.studio.close(uid, "done")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertUnchanged(uid, before, done)
                self.assertEqual(self.studio.closed_events(uid), [])
                self.assertIn("closed by hand", done.stdout)

    def _tool_close_then_hand_reclose(self, uid: str, *, emit_ok: bool) -> str:
        """Tool-close done (its emit lost unless emit_ok), reopen by hand, close cancelled by hand."""
        self.studio.task(uid)
        if emit_ok:
            done = self.studio.close(uid, "done", "--verifier", "bob")
            self.assertEqual(done.returncode, 0, done.stderr)
        else:
            with self.studio.emit_fails():
                done = self.studio.close(uid, "done", "--verifier", "bob")
            self.assertEqual(done.returncode, 3, done.stderr)
        c1 = self.studio.front(uid)["close_change_id"]
        self.studio.hand_edit(uid, {"status": "active"}, drop=("resolution",))          # Rule 7
        self.studio.hand_edit(uid, {"status": "closed", "resolution": "cancelled",
                                    "closed_at": "'2026-09-28T02:00:00Z'"})
        return c1

    def test_stale_close_change_id_is_a_hand_edit(self):
        c1 = self._tool_close_then_hand_reclose("7b000071", emit_ok=False)
        before = self.studio.bytes("7b000071")
        done = self.studio.close("7b000071", "cancelled")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertUnchanged("7b000071", before, done)
        self.assertEqual(self.studio.closed_events("7b000071"), [])
        self.assertIn("hand edit after a tool close", done.stdout)
        self.assertIn(c1, done.stdout)

        c1 = self._tool_close_then_hand_reclose("7b000072", emit_ok=True)
        recorded = self.studio.closed_events("7b000072")
        self.assertEqual(len(recorded), 1)
        before = self.studio.bytes("7b000072")
        done = self.studio.close("7b000072", "cancelled")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertUnchanged("7b000072", before, done)
        self.assertEqual(len(self.studio.closed_events("7b000072")), 1)
        self.assertIn("hand edit after a tool close", done.stdout)
        self.assertNotIn("is recorded", done.stdout)
        self.assertNotIn(recorded[0]["event_uid"], done.stdout)

    def test_lost_emit_is_completed_from_the_record(self):
        self.studio.task("7b000081")
        self.studio.task("7b000082")
        self.studio.build_index()
        # Part one: the maker completes its own close from what the close stored.
        with self.studio.emit_fails():
            done = self.studio.close("7b000081", "done", "--evidence", "e1")
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertIn("Re-run: python3 vault/tools/tropo-close-task.py 7b000081 --resolution done "
                      "--as carol", done.stderr)
        with sqlite3.connect(self.root / "vault" / "00-index.sqlite") as con:
            row = con.execute("SELECT status FROM entries WHERE uid = ?", ("7b000081",)).fetchone()
        self.assertEqual(row, ("closed",))
        self.assertEqual(self.studio.closed_events("7b000081"), [])
        self.studio.hand_edit("7b000081", {"verifier": "orpheus"})   # a later edit, not a re-close
        stored = self.studio.sections("7b000081")[0]
        done = self.studio.close("7b000081", "done")
        self.assertEqual(done.returncode, 0, done.stderr)
        events = self.studio.closed_events("7b000081")
        self.assertEqual(len(events), 1, f"the lost event was not re-sent\n{done.stdout}\n{done.stderr}")
        data = events[0]["data"]
        self.assertEqual(set(data), CLOSE_KEYS)
        self.assertEqual({key: data[key] for key in CLOSE_KEYS - {"work"}},
                         {key: stored[key] for key in CLOSE_KEYS - {"work"}})
        self.assertIsNone(data["verifier"])
        # Part two: another agent never re-sends it.
        with self.studio.emit_fails():
            done = self.studio.close("7b000082", "done", "--evidence", "e1")
        self.assertEqual(done.returncode, 3, done.stderr)
        before = self.studio.bytes("7b000082")
        done = self.studio.close("7b000082", "done", as_="bob")
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertUnchanged("7b000082", before, done)
        self.assertEqual(self.studio.closed_events("7b000082"), [])
        self.assertIn("made by carol", done.stderr)
        self.assertIn("--as carol", done.stderr)

    def test_reclose_after_reopen_is_its_own_close(self):
        self.studio.task("7b000091")
        done = self.studio.close("7b000091", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 0, done.stderr)
        c1 = self.studio.front("7b000091")["close_change_id"]
        first = self.studio.closed_events("7b000091")
        self.assertEqual(len(first), 1)
        self.studio.hand_edit("7b000091", {"status": "active"}, drop=("resolution",))   # Rule 7
        with self.studio.emit_fails():
            done = self.studio.close("7b000091", "done", "--verifier", "alice")
        self.assertEqual(done.returncode, 3, done.stderr)
        c2 = self.studio.front("7b000091")["close_change_id"]
        self.assertNotEqual(c2, c1)
        sections = self.studio.sections("7b000091")
        self.assertEqual([s["close_change_id"] for s in sections], [c1, c2])
        done = self.studio.close("7b000091", "done")
        self.assertEqual(done.returncode, 0, done.stderr)
        events = self.studio.closed_events("7b000091")
        self.assertEqual(len(events), 2, f"the second close's event was not sent\n{done.stdout}")
        self.assertIn(first[0], events)
        second = next(e for e in events if e != first[0])["data"]
        self.assertEqual(second["close_change_id"], c2)
        self.assertEqual({key: second[key] for key in CLOSE_KEYS - {"work"}},
                         {key: sections[1][key] for key in CLOSE_KEYS - {"work"}})

    def test_unreadable_bus_is_never_a_missing_event(self):
        self.studio.task("7b0000a1")
        with self.studio.emit_fails():
            done = self.studio.close("7b0000a1", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 3, done.stderr)
        corrupt = self.root / "vault" / "events" / "streams" / "badbadbadbadbad0.jsonl"
        corrupt.parent.mkdir(parents=True, exist_ok=True)
        corrupt.write_text('{"type": "tropo.task.closed", "data": {"work": \n', encoding="utf-8")
        before = self.studio.bytes("7b0000a1")
        done = self.studio.close("7b0000a1", "done")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertUnchanged("7b0000a1", before, done)
        self.assertEqual(self.studio.closed_events("7b0000a1"), [])
        self.assertIn("vault/events/streams/badbadbadbadbad0.jsonl", done.stderr)

    def test_requester_gates_neither_warn_nor_refuse(self):
        self.studio.task("7b0000b1", status="new")
        self.studio.task("7b0000b2")
        for uid, resolution in (("7b0000b1", "rejected"), ("7b0000b2", "cancelled")):
            with self.subTest(uid=uid, resolution=resolution):
                done = self.studio.close(uid, resolution)    # carol, unlike requested_by bob
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertClosed(uid, done, resolution)
                gate = [line for line in done.stderr.splitlines()
                        if line.startswith("WARN") and "index not refreshed" not in line]
                self.assertEqual(gate, [], done.stderr)


# ---------------------------------------------------------------------------
# AC3 — existing readers see a tool close as a close, and the capsule's close checks hold.
# ---------------------------------------------------------------------------

class ReadersSeeTheClose(_Surrogate):
    TOOL_CLOSED = "7c000001"
    HAND_CLOSED = "7c000002"

    def setUp(self):
        super().setUp()
        self.studio.task(self.TOOL_CLOSED)
        self.studio.task(self.HAND_CLOSED, status="closed", resolution="done",
                         closed_at="'2026-09-28T01:00:00Z'", closed_by="carol")
        self.done = self.studio.close(self.TOOL_CLOSED, "done", "--verifier", "bob",
                                      "--evidence", "e1")

    def record(self, uid: str) -> dict:
        return {"uid": uid, "path": f"vault/files/{uid}.md"}

    def test_classify_reads_found(self):
        events = event_identity.load_event_union(self.root)
        self.assertTrue(work_activity.bus_state(self.root, events)["readable"])
        hand = work_activity.classify(self.root, work_uid=self.HAND_CLOSED,
                                      record=self.record(self.HAND_CLOSED), events=events)
        self.assertEqual(hand["state"], work_activity.DISAGREEMENT, hand)
        tool = work_activity.classify(self.root, work_uid=self.TOOL_CLOSED,
                                      record=self.record(self.TOOL_CLOSED), events=events)
        self.assertEqual(tool["state"], work_activity.FOUND, f"{tool}\n{self.done.stderr}")

    def test_open_work_reads_closed(self):
        self.assertTrue(is_closed(self.studio.front(self.TOOL_CLOSED)))

    def test_hygiene_is_silent(self):
        control = "7c000009"   # an open status beside close evidence: the shape the tool reports
        self.studio.task(control, closed_at="'2026-09-01T00:00:00Z'")
        done = self.studio.run("tropo-work-record-hygiene.py", "--root", str(self.root), "--json")
        self.assertIn(control, done.stdout, "the hygiene scan did not see this Studio")
        self.assertNotIn(self.TOOL_CLOSED, done.stdout)

    def test_backlog_board_shows_closed_at(self):
        closed_at = self.studio.front(self.TOOL_CLOSED)["closed_at"]
        (self.root / "seed.json").write_text(json.dumps(
            {"already_built_close_these": [f"{self.TOOL_CLOSED} — closed by the tool"]}),
            encoding="utf-8")
        done = self.studio.run("tropo-render-backlog-board.py", "--studio", str(self.root),
                               "--seed", "seed.json", "--out", "boards/backlog.html")
        self.assertEqual(done.returncode, 0, done.stderr)
        page = (self.root / "boards" / "backlog.html").read_text(encoding="utf-8")
        self.assertIn(f"{self.TOOL_CLOSED}</a> ({closed_at[:10]})", page)

    def test_check_events_renders_the_headline(self):
        spec = importlib.util.spec_from_file_location(
            "rest_b_check_events", self.root / "vault" / "tools" / "tropo-check-events.py")
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
        view = reader.read_context_activity(
            self.root, viewer=None, projection=_OpenProjection(), scope_uids=(self.TOOL_CLOSED,),
            anchor_uid=self.TOOL_CLOSED, anchor_record=self.record(self.TOOL_CLOSED))
        headline = self.studio.sections(self.TOOL_CLOSED)[0]["headline"]
        rendered = [row["content"].get("headline") for row in view["events"]
                    if row["type"] == TASK_CLOSED]
        self.assertEqual(rendered, [headline], view)

    def test_capsule_close_checks_hold(self):
        front = self.studio.front(self.TOOL_CLOSED)
        self.assertEqual(front.get("resolution"), "done")                        # Check 9
        self.assertEqual(front.get("verifier"), "bob")                           # Check 12
        self.studio.task("7c000003")
        done = self.studio.close("7c000003", "done", "--evidence", "e1")
        self.assertIsNone(self.studio.front("7c000003").get("verifier"))
        self.assertIn("Verification may be skipped", done.stderr)               # Check 12, skipped
        self.studio.task("7c000004", approval_required="true")
        done = self.studio.close("7c000004", "done", "--verifier", "bob", "--evidence", "e1")
        self.assertClosed("7c000004", done)
        self.assertIsNone(self.studio.front("7c000004").get("approver"))
        self.assertIn("Check 13", done.stderr)                                   # Check 13

    def test_check_one_reports_nothing_new(self):
        uid = "7c000005"
        self.studio.task(uid)

        def findings():
            done = self.studio.run("tropo-check-one.py", uid, "--vault-path", str(self.root))
            return sorted(line for line in done.stdout.splitlines() if line.startswith("["))

        before = findings()
        done = self.studio.close(uid, "done", "--verifier", "bob", "--evidence", "e1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(set(findings()) - set(before), set())


# ---------------------------------------------------------------------------
# AC4 — one declaration for each new fact.
# ---------------------------------------------------------------------------

class OneDeclarationEach(_Surrogate):
    OTHERS = {"status", "resolution", "verifier", "approver", "modified", "modified_by"}

    def declared(self) -> set:
        capsule = TOOLS.parent / "capsules" / "tropo-task.capsule.md"
        text = capsule.read_text(encoding="utf-8")
        front = yaml.safe_load(text[4:text.index("\n---\n", 3)])
        return set(front["tool_written_close_fields"])

    def written(self, uid: str, *args: str) -> set:
        before = self.studio.front(uid)
        done = self.studio.close(uid, "done", *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        after = self.studio.front(uid)
        # A key counts as written when its value changed OR it appeared: a key written as null
        # changes no value a .get() can see (sa.skeptic 228).
        return ({key for key in set(before) | set(after) if before.get(key) != after.get(key)}
                | (set(after) - set(before)))

    def test_written_fields_are_declared(self):
        declared = self.declared()
        self.assertEqual(declared, {"closed_at", "closed_by", "evidence", "close_change_id"})
        seeded = {"resolution": "cancelled", "closed_at": "'2020-01-01T00:00:00Z'",
                  "closed_by": "old-actor", "verifier": "old-verifier", "approver": "old-approver",
                  "evidence": '["old"]', "close_change_id": "'000000000000'",
                  "modified": "'2020-01-01'", "modified_by": "old-writer"}
        self.studio.task("7d000001", **seeded)
        written = self.written("7d000001", "--verifier", "bob", "--approver", "alice",
                               "--evidence", "e1", "--note", "n1")
        self.assertEqual(written, declared | self.OTHERS)
        # Every flag but --evidence, on a record with no evidence key: [] is still written.
        self.studio.task("7d000002", **{**seeded, "evidence": None})
        written = self.written("7d000002", "--verifier", "bob", "--approver", "alice", "--note", "n1")
        self.assertEqual(written, declared | self.OTHERS)
        self.assertEqual(self.studio.front("7d000002")["evidence"], [])

    def test_mint_registry_binds_the_amended_capsule(self):
        done = self.studio.run("tropo-generate-mint-registry.py", "--check")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        registry = json.loads((self.root / "vault" / "capsules" / "mint-registry.json").read_text())
        rows = [row for row in registry["types"] if row.get("type") == "task"]
        self.assertEqual([row.get("capsule_version") for row in rows], ["4.10"])


# ---------------------------------------------------------------------------
# AC5 — events are queried by the work they are about.
# ---------------------------------------------------------------------------

class EventsByWork(_Surrogate):
    WORK = "7e000001"

    def query_work(self, *args: str):
        done = self.studio.query("--work", self.WORK, *args)
        results = json.loads(done.stdout) if done.returncode == 0 else None
        return done, results

    def test_addressed_only_is_excluded(self):
        referenced = self.studio.emit("--type", "tropo.message.sent", "--work", self.WORK,
                                      "--data", json.dumps({"body": "about it"}))
        legacy = self.studio.emit("--type", "tropo.message.sent",
                                  "--data", json.dumps({"body": "legacy", "task_uid": self.WORK}))
        # The door addresses a message to a party only, so an event whose subject is the work
        # uid is planted: the shape the bus holds (the addressed-subject join), not a message.
        self.studio.plant_stream([{"type": "tropo.broadcast.crew", "time": "2026-09-28T00:00:01Z",
                                   "subject": self.WORK, "data": {"body": "addressed"}}])
        addressed = "evt_5eed5eed5eed5eed_00000001"
        done, results = self.query_work()
        self.assertEqual(done.returncode, 0, done.stderr)
        got = {event["event_uid"] for event in results}
        self.assertEqual(got, {referenced["event_uid"], legacy["event_uid"]})
        self.assertNotIn(addressed, got)
        self.assertIn(addressed, {e.get("event_uid") for e in self.studio.bus_events()})

    def test_streams_only_studio_answers(self):
        event = self.studio.emit("--type", "tropo.message.sent", "--work", self.WORK,
                                 "--data", json.dumps({"body": "in a stream"}))
        events = self.root / "vault" / "events"
        (events / "00-events.jsonl").unlink()
        (events / "00-events-index.sqlite").unlink(missing_ok=True)
        self.assertEqual(sorted(p.name for p in events.glob("*.jsonl")), [])
        done, results = self.query_work()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([e["event_uid"] for e in results], [event["event_uid"]])

    def test_unreadable_is_not_no_history(self):
        self.studio.emit("--type", "tropo.message.sent", "--work", self.WORK,
                         "--data", json.dumps({"body": "readable"}))
        corrupt = self.studio.plant_stream([{"type": "tropo.message.sent", "time": "2026-09-28T00:00:00Z",
                                             "data": {"work": self.WORK}}], stream="c0ffeec0ffeec0ff")
        with corrupt.open("a", encoding="utf-8") as handle:
            handle.write('{"type": "tropo.message.sent", "data": \n')
        done = self.studio.query("--work", self.WORK)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("vault/events/streams/c0ffeec0ffeec0ff.jsonl", done.stderr)
        self.assertNotIn("no event about it", done.stderr)

    def test_absent_bus_reads_as_classify_reads_it(self):
        done, results = self.query_work()            # a readable history, nothing about the work
        self.assertEqual((done.returncode, results), (0, []), done.stderr)
        self.assertIn("no event about it matched", done.stderr)
        shutil.rmtree(self.root / "vault" / "events")
        why = work_activity.bus_state(self.root, [])["why"]
        classified = work_activity.classify(self.root, work_uid=self.WORK, record=None, events=[])
        self.assertEqual(classified["why"], why)
        done, results = self.query_work()
        self.assertEqual((done.returncode, results), (0, []), done.stderr)
        self.assertIn(why, done.stderr)
        self.assertNotIn("no event about it matched", done.stderr)

    def test_work_composes_with_visibility_and_limit(self):
        work = {"work": self.WORK}
        self.studio.plant_stream([
            {"type": USAGE_EVENT_TYPE, "time": "2026-09-28T00:00:01Z", "segment": "argo-private",
             "data": {**work, "body": "usage"}},
            {"type": "tropo.message.sent", "time": "2026-09-28T00:00:02Z", "segment": "argo-private",
             "data": {**work, "body": "segmented"}},
            {"type": "tropo.message.sent", "time": "2026-09-28T00:00:03Z", "data": {**work, "body": "m1"}},
            {"type": "tropo.message.sent", "time": "2026-09-28T00:00:04Z", "data": {**work, "body": "m2"}},
            {"type": "tropo.message.sent", "time": "2026-09-28T00:00:05Z", "data": {**work, "body": "m3"}},
        ])
        done, results = self.query_work()
        self.assertEqual(done.returncode, 0, done.stderr)
        bodies = [event["data"]["body"] for event in results]
        self.assertEqual(sorted(bodies), ["m1", "m2", "m3"])
        done, results = self.query_work("--limit", "2")
        self.assertEqual([event["data"]["body"] for event in results], ["m3", "m2"])
        self.assertIn("1 more matched past --limit 2", done.stderr)
        m2 = next(event for event in results if event["data"]["body"] == "m2")
        done, results = self.query_work("--since-id", str(m2["display_seq"]))
        self.assertEqual([event["data"]["body"] for event in results], ["m3"])


# ---------------------------------------------------------------------------
# AC6 — composed: a close, then a query by its work, with the SQLite index and without it.
# ---------------------------------------------------------------------------

class ComposedCloseThenQuery(_Surrogate):
    def test_query_finds_the_close(self):
        uid = "7f000001"
        self.studio.task(uid)
        self.studio.close(uid, "done", "--verifier", "bob", "--evidence", "e1")
        rebuilt = self.studio.run("tropo-rebuild-events-sqlite.py")
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stdout + rebuilt.stderr)
        sqlite_path = self.root / "vault" / "events" / "00-events-index.sqlite"
        self.assertTrue(sqlite_path.is_file())
        headline = self.studio.sections(uid)[0]["headline"]
        for leg in ("indexed", "streams-only"):
            with self.subTest(leg=leg):
                if leg == "streams-only":
                    sqlite_path.unlink()
                done = self.studio.query("--work", uid)
                self.assertEqual(done.returncode, 0, done.stderr)
                closes = [e for e in json.loads(done.stdout) if e["type"] == TASK_CLOSED]
                self.assertEqual([(e["data"]["work"], e["data"]["headline"]) for e in closes],
                                 [(uid, headline)], done.stderr)


if __name__ == "__main__":
    unittest.main()
