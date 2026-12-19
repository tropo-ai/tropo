"""v1.102 C3 (dev-spec f01507b9f314, test-spec f015dcc2cb2e): recovery completes the position.

Same-generation recovery (`tropo-compact-continue.py`) now reads the position boot reads,
keeps it through attest, shows every message it drains and loses none to a refusal, shows
decisions with their text, bounds its pipeline claim, completes its read list, says unknown
when it cannot know, and reads a waiting row's operation from its handle.

    cd vault/tools && python3 -B -m unittest tests.test_v1102_c3_f01507b9f314 -v

One class per criterion, named as the dev-spec's verify commands name them. The controls
(122 named mutations, each turning a named method red by assertion with its pair green) are
`tests/mutate_v1102_c3_f01507b9f314.py`; the row-by-row map is the test-spec.

FIXTURES. Recovery runs in `ContinueFixture` (tests/test_compact_continue.py), a scratch
Studio with a git remote; AC1's agreement test uses the slice's `SurrogateStudio`, whose rows
go through the real tropo-list.py. Real shapes (sa records, runs, events) are embedded as
literal text with their source cited: the harness's throwaway root carries no agents/ or
playbook-runs/, and the live files grow. Four-sentence tests apply the FRAME RULE: mask each
rendered line's variable values (uids, paths, numbers, times, and the reason after " — ") and
require the frames pairwise distinct.
"""
from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import io
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CCF = _load("cc_fixture_for_c3", TESTS / "test_compact_continue.py")
CC = CCF.CC
PCS = _load("precompact_for_c3", TOOLS / "tropo-precompact-snapshot.py")
SLICE = _load("slice_fixture_for_c3", TESTS / "test_v1102_slice_f015ead18727.py")
ContinueFixture = CCF.ContinueFixture
SLUG, GEN = CCF.SLUG, CCF.GEN
PARTY = "34cf0f1c"
RUN_REL = f"playbook-runs/agent-activation-{SLUG}-{GEN}-2026-08-12"

from lib import list_rows, operation_handles, orient_boot_current  # noqa: E402

#: Tools recovery delegates to or a case writes through, which the shared fixture does not carry.
EXTRA_TOOLS = ("tropo-precompact-snapshot.py", "tropo-studio-status.py", "tropo-boot-run.py")
_IDS = itertools.count(1)


def utc(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(hours: float) -> str:
    return utc(datetime.now(timezone.utc) - timedelta(hours=hours))


# ---------------------------------------------------------------------------
# The frame rule (test-spec, "Fixtures and assertion rules").
# ---------------------------------------------------------------------------

_MASKS = (
    (re.compile(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?Z?)?"), "<T>"),
    (re.compile(r"evt_[0-9a-f]+_\d+"), "<E>"),
    (re.compile(r"(?:[\w.-]+/)+[\w.-]+"), "<P>"),
    (re.compile(r"\b[0-9a-f]{8,40}\b"), "<U>"),
    (re.compile(r"\d+(?:\.\d+)?"), "<N>"),
)


def frame(line: str) -> str:
    head = str(line).split(" — ", 1)[0]
    for pattern, token in _MASKS:
        head = pattern.sub(token, head)
    return " ".join(head.split())


# ---------------------------------------------------------------------------
# Shared case.
# ---------------------------------------------------------------------------

class C3Case(unittest.TestCase):

    def setUp(self):
        clean = patch.dict(os.environ, CCF.fixture_env(), clear=True)
        clean.start()
        self.addCleanup(clean.stop)

    def fixture(self, **kwargs) -> ContinueFixture:
        fx = ContinueFixture(**kwargs)
        self.addCleanup(fx.close)
        for name in EXTRA_TOOLS:
            shutil.copy2(TOOLS / name, fx.root / "vault" / "tools" / name)
        (fx.root / "vault" / "files").mkdir(parents=True, exist_ok=True)
        return fx

    # -- invocation ----------------------------------------------------- #
    def run_tool(self, fx, *extra, json_out=True):
        args = [sys.executable, "-B", str(fx.root / "vault" / "tools" / "tropo-compact-continue.py"),
                "--agent", SLUG, "--generation", fx.gen, *(["--json"] if json_out else []), *extra]
        return subprocess.run(args, cwd=str(fx.root), env=CCF.fixture_env(),
                              capture_output=True, text=True, timeout=300)

    def packet(self, fx, *extra) -> dict:
        done = self.run_tool(fx, *extra)
        try:
            return json.loads(done.stdout)
        except ValueError:
            raise AssertionError(f"not one JSON document (rc={done.returncode}):\n"
                                 f"{done.stdout}\n{done.stderr}")

    def report(self, fx, *extra) -> str:
        done = self.run_tool(fx, *extra, json_out=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def main_in_process(self, fx, *extra):
        """CC.main against the fixture, in THIS process, output captured."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = CC.main(["--agent", SLUG, "--generation", fx.gen, "--studio", str(fx.root),
                            *extra])
        return code, out.getvalue(), err.getvalue()

    # -- the run and its artifacts ---------------------------------------- #
    def run_dir(self, fx) -> Path:
        return fx.root / f"playbook-runs/agent-activation-{SLUG}-{fx.gen}-2026-08-12"

    def spool_ids(self, fx) -> list:
        path = self.run_dir(fx) / "continuation" / CC.SPOOL_NAME
        if not path.is_file():
            return []
        return [json.loads(line)["id"] for line in path.read_text().splitlines() if line.strip()]

    def activation(self, fx) -> dict:
        return {"path": self.run_dir(fx).relative_to(fx.root).as_posix()}

    def identity(self, fx) -> dict:
        return CC.read_live_generation(fx.root, SLUG, fx.gen)

    # -- the bus ------------------------------------------------------------ #
    def plant(self, fx, *, text=None, field="headline", data=None, subject=PARTY,
              reply_required=False, sender="argus-a202", source_uid="cdf9b3ad",
              source=None, etype="tropo.message.sent", stream="aaaa000000000001", at=None,
              into_stream=False) -> dict:
        """One event on the fixture's bus. Into the legacy union file by default: a stream
        file with no v2 cutover marker makes the fixture's emitter refuse ("stream history
        exists but the cutover marker is absent"), and every attest here emits a broadcast."""
        eid = f"evt_{stream}_{next(_IDS):08d}"
        payload = dict(data or {})
        payload.setdefault("from", sender)
        if text is not None:
            payload[field] = text
        if reply_required:
            payload["reply_required"] = True
        event = {"specversion": "1.0", "type": etype,
                 "source": source or f"/agents/{sender.split('-')[0]}",
                 "time": at or utc(datetime.now(timezone.utc)), "source_uid": source_uid,
                 "lifecycle": "evergreen", "subject": subject, "id": eid, "event_uid": eid,
                 "data": payload}
        path = (fx.root / "vault" / "events" / "streams" / f"{stream}.jsonl" if into_stream
                else fx.root / "vault" / "events" / "00-events.jsonl")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event) + "\n")
        return event

    def own(self, fx, etype, data, *, at, stream="ccf55e8a79d5023d") -> dict:
        """An emission BY the fixture agent (its party), in a stream file, where
        recent_decisions reads them (these cases never attest)."""
        return self.plant(fx, etype=etype, data=data, sender=SLUG, source_uid=PARTY,
                          source=f"/agents/{SLUG}", subject="cdf9b3ad", stream=stream, at=at,
                          into_stream=True)

    def receipts(self, fx) -> str:
        folder = fx.root / "vault" / "events" / "receipts"
        return "".join(p.read_text(errors="replace") for p in folder.rglob("*") if p.is_file())

    def count_only(self, fx) -> str:
        done = subprocess.run([sys.executable, "-B", str(fx.root / "vault/tools/tropo-check-events.py"),
                               "--as", SLUG, "--count-only"], cwd=str(fx.root),
                              env=CCF.fixture_env(), capture_output=True, text=True, timeout=120)
        return done.stdout.strip()

    # -- lists, lineage, runs ------------------------------------------------ #
    def working_list(self, fx, rows, *, uid="c3c30001", owner=SLUG) -> Path:
        (fx.root / "vault" / "files" / f"{uid}.md").write_text(
            f"---\nuid: '{uid}'\ntype: list\ntitle: working to-do\nowner: {owner}\n"
            f"list_kind: working\nlist_order: item_rank\ndata_path: vault/lists/{uid}.jsonl\n"
            f"state: active\n---\n\nFixture working list.\n", encoding="utf-8")
        data = fx.root / "vault" / "lists" / f"{uid}.jsonl"
        data.parent.mkdir(parents=True, exist_ok=True)
        data.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return data

    def set_lineage(self, fx, rows) -> None:
        (fx.root / "agents" / SLUG / "lineage.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def born(self, fx, at, *, gen=None) -> None:
        row = {"t": "born", "gen": gen or fx.gen, "by": "mike", "model": "fixture"}
        if at is not None:
            row["at"] = at
        self.set_lineage(fx, [row])

    def pipeline_run(self, fx, name, rows, *, mtime_hours_ago=None, step="step-b") -> Path:
        folder = fx.root / "vault" / "pipeline-runs" / name
        folder.mkdir(parents=True, exist_ok=True)
        journal = folder / "run.jsonl"
        journal.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        (folder / "run.state.json").write_text(json.dumps({"current_step": step}), encoding="utf-8")
        if mtime_hours_ago is not None:
            moment = time.time() - mtime_hours_ago * 3600
            os.utime(journal, (moment, moment))
        return folder

    def sa_record(self, fx, name, text, cls="sa.skeptic") -> str:
        rel = f"agents/sa/{cls}/activation-log/{name}"
        path = fx.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return rel

    def assert_frames_distinct(self, lines: dict, *, empty=None, failures=()):
        frames = {name: frame(line) for name, line in lines.items()}
        self.assertEqual(len(set(frames.values())), len(frames),
                         f"two outcomes print alike under the frame rule: {frames}")
        for name in failures:
            if empty is not None:
                self.assertNotEqual(frames[name], frames[empty],
                                    f"{name} reads like {empty}: {frames}")


# ---------------------------------------------------------------------------
# AC1 — recovery reads the position boot reads.
# ---------------------------------------------------------------------------

class RecoveryReadsThePosition(C3Case):

    def _surrogate(self):
        tmp = Path(tempfile.mkdtemp(prefix="c3-ac1-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        studio = SLICE.SurrogateStudio(tmp)
        studio.working_list()
        return studio

    def _ok(self, studio, *args):
        done = studio.tl(*args)
        self.assertEqual(done.returncode, 0, f"{args}\n{done.stdout}\n{done.stderr}")

    @staticmethod
    def _view(rows):
        return [(r.get("item_id"), r.get("basis_state"),
                 (r.get("provenance") or {}).get("state")) for r in rows]

    def test_boot_and_recovery_agree(self):
        """Six rows through the real tropo-list.py (re-ranked, one done, one dropped, one with
        no status, one on a record), then a 22-row list: more than boot's cap (20), fewer than
        recovery's old cap (25), so only one shared cap agrees there."""
        studio = self._surrogate()
        for i in range(1, 7):
            args = ["add", SLICE.LIST, "--as", "alice", "--text", f"row {i}"]
            if i == 4:
                args += ["--record", SLICE.TASK]
            self._ok(studio, *args)
        self._ok(studio, "rank", SLICE.LIST, "r5", "--as", "alice", "--to", "1")
        self._ok(studio, "done", SLICE.LIST, "r2", "--as", "alice")
        self._ok(studio, "drop", SLICE.LIST, "r3", "--as", "alice", "--reason", "fixture")
        boot = orient_boot_current._working_position(studio.root, "alice")
        recovery = CC.working_todo(studio.root, "alice")
        self.assertEqual(self._view(recovery["items"]), self._view(boot["rows"]))
        self.assertEqual([r["item_id"] for r in recovery["items"]], ["r5", "r1", "r4", "r6"],
                         "fixture premise: re-ranked, finished rows out, one on a record")
        self.assertEqual(recovery["items"][2].get("item_record"), SLICE.TASK)

        data = studio.root / "vault" / "lists" / f"{SLICE.LIST}.jsonl"
        data.write_text("".join(json.dumps({"item_id": f"r{i}", "item_text": f"row {i}",
                                            "item_rank": i}) + "\n" for i in range(1, 23)),
                        encoding="utf-8")
        boot = orient_boot_current._working_position(studio.root, "alice")
        recovery = CC.working_todo(studio.root, "alice")
        self.assertEqual(self._view(recovery["items"]), self._view(boot["rows"]))
        self.assertEqual(len(recovery["items"]), orient_boot_current.WORKING_POSITION_CAP)
        self.assertEqual((recovery.get("cut"), boot.get("omitted")), (2, 2))

    def test_report_leads_with_the_top_rows(self):
        fx = self.fixture()
        done = self.sa_record(fx, "001-talos-t41-record.md",
                              "# rec\n\n[PENDING] a task\n\n[DONE] a task — done.\n")
        rows = [{"item_id": f"r{i}", "item_text": f"row {i}", "item_rank": i} for i in range(1, 31)]
        rows[0].update(item_note="the note of r1", item_evidence="the evidence of r1")
        rows[1].update(item_status="waiting", item_handle=done)
        self.working_list(fx, rows)
        report = self.report(fx)
        todo = report[report.index("working to-do:"):report.index("open work:")]
        self.assertIn("cap 20", todo)
        self.assertIn("10 of 30 open row(s) cut", todo)
        shown = re.findall(r"^\s+(r\d+) \[", todo, re.M)
        self.assertEqual(shown, [f"r{i}" for i in range(1, 21)], "rows from the TOP, in order")
        r1 = todo[todo.index("r1 ["):todo.index("r2 [")]
        for fragment in ("basis ", "provenance ", "note: the note of r1",
                         "evidence: the evidence of r1"):
            self.assertIn(fragment, r1)
        r2 = todo[todo.index("r2 ["):todo.index("r3 [")]
        self.assertIn(f"handle {done}: handle finished", r2)
        packet = json.loads((self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text())
        first = packet["working_position"]["working_todo"]["items"][0]
        self.assertEqual((first.get("item_note"), first.get("item_evidence")),
                         ("the note of r1", "the evidence of r1"))

    def test_working_list_outcomes_read_differently(self):
        lines = {}
        for name in ("found", "found-empty", "absent", "unreadable"):
            root = Path(tempfile.mkdtemp(prefix=f"c3-todo-{name}-")).resolve()
            self.addCleanup(shutil.rmtree, root, True)
            (root / "vault" / "files").mkdir(parents=True)
            fx = type("Root", (), {"root": root})()
            if name != "absent":
                rows = [{"item_id": "r1", "item_text": "a row", "item_rank": 1,
                         **({"item_status": "done"} if name == "found-empty" else {})}]
                data = self.working_list(fx, rows)
                if name == "unreadable":
                    data.write_text('{"item_id": "r1"}\n{not json\n', encoding="utf-8")
            todo = CC.working_todo(root, SLUG)
            lines[name] = CC.render_todo(todo)[0]
            if name == "unreadable":
                self.assertIn("c3c30001", lines[name])
                self.assertIn("Do not create a second one", lines[name])
        self.assert_frames_distinct(lines, empty="found-empty", failures=("absent", "unreadable"))

    def test_finished_statuses_come_from_list_rows(self):
        """The fixture's COPY of lib/list_rows.py adds a status to FINISHED_STATUSES; recovery,
        run as a subprocess so it loads that copy, drops the row exactly as boot does."""
        fx = self.fixture()
        copy = fx.root / "vault" / "tools" / "lib" / "list_rows.py"
        text = copy.read_text(encoding="utf-8")
        anchor = 'FINISHED_STATUSES: frozenset[str] = frozenset({"done", "dropped"})'
        self.assertEqual(text.count(anchor), 1, "fixture premise: the set's one definition")
        copy.write_text(text.replace(anchor, anchor.replace('"dropped"', '"dropped", "parked"')),
                        encoding="utf-8")
        self.working_list(fx, [{"item_id": "r1", "item_text": "open", "item_rank": 1},
                               {"item_id": "r2", "item_text": "parked", "item_rank": 2,
                                "item_status": "parked"},
                               {"item_id": "r3", "item_text": "open too", "item_rank": 3}])
        recovery = [r["item_id"] for r in
                    self.packet(fx)["working_position"]["working_todo"]["items"]]
        probe = ("import json, sys\nsys.path.insert(0, 'vault/tools')\n"
                 "from lib import orient_boot_current as o\n"
                 "print(json.dumps([r['item_id'] for r in o._working_position('.', 'talos')['rows']]))\n")
        boot = subprocess.run([sys.executable, "-B", "-c", probe], cwd=str(fx.root),
                              env=CCF.fixture_env(), capture_output=True, text=True, timeout=120)
        self.assertEqual(boot.returncode, 0, boot.stderr)
        self.assertEqual(recovery, json.loads(boot.stdout))
        self.assertEqual(recovery, ["r1", "r3"])


# ---------------------------------------------------------------------------
# AC2 — the attested packet keeps the position.
# ---------------------------------------------------------------------------

class AttestKeepsThePosition(C3Case):

    def _packet_file(self, fx, name="recovery-packet.json") -> dict:
        return json.loads((self.run_dir(fx) / "continuation" / name).read_text())

    def test_attested_packet_has_the_position(self):
        fx = self.fixture()
        self.working_list(fx, [{"item_id": "r1", "item_text": "open", "item_rank": 1},
                               {"item_id": "r2", "item_text": "open too", "item_rank": 2}])
        fx.commit(f"{SLUG} {GEN}: mine")
        continued = self.packet(fx)
        attested = self.packet(fx, "--attest")
        self.assertEqual(attested["status"], "attested")
        on_disk = self._packet_file(fx)
        # .get() all the way down: an emptied packet must fail THIS assertion, never a KeyError.
        ids = lambda p: [r.get("item_id") for r in
                         (((p.get("working_position") or {}).get("working_todo") or {}).get("items") or [])]
        self.assertEqual(ids(on_disk), ids(continued))
        self.assertEqual(ids(on_disk), ["r1", "r2"])
        self.assertEqual([c.get("subject") for c in on_disk.get("recent_commits") or []],
                         [c.get("subject") for c in continued.get("recent_commits") or []])
        self.assertTrue(on_disk.get("recent_commits"))
        self.assertTrue((on_disk.get("snapshot_state") or {}).get("state"))
        self.assertTrue((on_disk.get("pointers") or {}).get("attest_command"))

    def test_second_compaction_keeps_the_current_position(self):
        fx = self.fixture()
        data = self.working_list(fx, [{"item_id": "r1", "item_text": "open", "item_rank": 1}])
        self.packet(fx)
        first_bytes = (self.run_dir(fx) / "continuation" / "recovery-packet-first.json").read_bytes()
        self.assertEqual(self.packet(fx, "--attest")["status"], "attested")
        with data.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"item_id": "r2", "item_text": "added between", "item_rank": 2}) + "\n")
        self.packet(fx)
        self.assertEqual(self.packet(fx, "--attest")["status"], "attested")
        on_disk = self._packet_file(fx)
        self.assertIn("r2", [r["item_id"] for r in on_disk["working_position"]["working_todo"]["items"]])
        self.assertEqual((self.run_dir(fx) / "continuation" / "recovery-packet-first.json").read_bytes(),
                         first_bytes)

    def test_rebuild_runs_outside_the_lifecycle_lock(self):
        fx = self.fixture()
        self.packet(fx)
        lock_path = fx.root / ".tropo" / "flags" / "lifecycle-locks" / f"{SLUG}.lock"

        def held() -> bool:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with lock_path.open("a+") as handle:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return True
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                return False

        seen: dict = {}

        def spy(name, original):
            def wrapper(*args, **kwargs):
                seen.setdefault(name, []).append(held())
                return original(*args, **kwargs)
            return wrapper

        names = ("working_position", "read_commits", "snapshot_state", "recovery_pointers",
                 "write_attestation")
        with contextlib.ExitStack() as stack:
            for name in names:
                stack.enter_context(patch.object(CC, name, spy(name, getattr(CC, name))))
            packet = CC.attest_reads(fx.root, SLUG, fx.gen)
        self.assertIn(packet.status, ("attested", "attested-degraded"))
        for name in names[:-1]:
            self.assertTrue(seen.get(name), f"{name} was never called by attest")
            self.assertFalse(any(seen[name]), f"{name} ran with the lifecycle lock held")
        self.assertTrue(seen.get("write_attestation") and all(seen["write_attestation"]),
                        "the detector must read the lock held inside the locked section")


# ---------------------------------------------------------------------------
# AC3 — every drained message is shown, and none is lost to a refusal.
# ---------------------------------------------------------------------------

class EveryMessageShown(C3Case):

    def fixture(self, **kwargs):
        """f015389f50fe (talos-t135, 2026-12-16): these cases plant other agents' events unsent in the shared log, and
        the attest broadcast may not take them to origin without the Studio's carry grant (Argus A228,
        evt_b51c083be28ac6fe_00004140). They are about what an attest shows, so their Studio grants it."""
        fx = super().fixture(**kwargs)
        grant = fx.root / ".tropo-studio" / "delivery.json"
        grant.write_text('{"carry_unsent_event_commits": true}\n', encoding="utf-8")
        return fx

    def test_attest_consumes_nothing(self):
        fx = self.fixture()
        first = self.plant(fx, text="the first message")
        continued = self.packet(fx)
        self.assertEqual([e["id"] for e in continued["events"]["drained_events"]], [first["id"]])
        second = self.plant(fx, text="arrived between continue and attest")
        attested = self.packet(fx, "--attest")
        # Two witnesses that it is still unread, never the absence of output: the receipts
        # lack it, and --count-only still counts it (it also counts the attest's own crew
        # broadcast, which reaches this agent's inbox too), and the next real drain delivers it.
        self.assertNotIn(second["id"], self.receipts(fx), "attest consumed a message")
        self.assertRegex(self.count_only(fx), r"^bus: [1-9]\d* new for talos")
        drain = subprocess.run([sys.executable, "-B", str(fx.root / "vault/tools/tropo-check-events.py"),
                                "--as", SLUG, "--json"], cwd=str(fx.root), env=CCF.fixture_env(),
                               capture_output=True, text=True, timeout=120)
        self.assertIn(second["id"], [e.get("id") for e in json.loads(drain.stdout)["new_events"]])
        self.assertEqual([e["id"] for e in attested["events"]["drained_events"]], [first["id"]])
        arrivals = attested["events"]["arrivals"]
        self.assertEqual((arrivals.get("outcome"), arrivals.get("new")), ("counted", 1))
        self.assertIn(f"tropo-check-events.py --as {SLUG}", arrivals.get("command", ""))

    def _post_drain_refusals(self):
        """(name, setup(fx), mode) for the five exits after the drain."""
        def snapshot_mismatch(fx):
            path = self.run_dir(fx) / "continuation" / "precompact-snapshot.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"agent": SLUG, "generation": fx.gen,
                                        "activation_run_uid": "not-this-run",
                                        "run_identity_hash": "x"}), encoding="utf-8")

        def journal_mismatch(fx):
            path = self.run_dir(fx) / "continuation" / "pending.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"agent": SLUG, "generation": "T40",
                                        "continuation_uid": "c"}), encoding="utf-8")

        def attestation_mismatch(fx):
            path = self.run_dir(fx) / "continuation" / "attestation.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# Compact-continue read attestation\n"
                            + json.dumps({"agent": "someone-else"}) + "\n", encoding="utf-8")

        def corrupt_journal(fx):
            path = self.run_dir(fx) / "continuation" / "pending.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{not json", encoding="utf-8")

        return (("snapshot-identity", snapshot_mismatch), ("journal-mismatch", journal_mismatch),
                ("attestation-identity", attestation_mismatch), ("corrupt-journal", corrupt_journal))

    def test_refusal_prints_what_it_drained(self):
        """Five exits after the drain; in each, the consumed message was printed and spooled."""
        with self.subTest(exit="RETIRED"):
            fx = self.fixture()
            message = self.plant(fx, text="consumed before the identity re-check")
            real, calls = CC.read_live_generation, []

            def retire_on_recheck(*args, **kwargs):
                calls.append(1)
                if len(calls) > 1:
                    raise CC.targets.TargetError(f"RETIRED: {SLUG} {fx.gen} retired meanwhile")
                return real(*args, **kwargs)

            with patch.object(CC, "read_live_generation", retire_on_recheck):
                code, out, _err = self.main_in_process(fx, "--json")
            self.assertEqual(code, 2)
            refusal = json.loads(out)
            self.assertIn("RETIRED", refusal["reason"])
            self.assertEqual([e["id"] for e in refusal.get("drained_events") or []], [message["id"]])
            self.assertEqual(self.spool_ids(fx), [message["id"]])
        for name, setup in self._post_drain_refusals():
            with self.subTest(exit=name):
                fx = self.fixture()
                message = self.plant(fx, text=f"consumed before the {name} refusal")
                setup(fx)
                done = self.run_tool(fx)
                self.assertIn(message["id"], self.receipts(fx), "fixture premise: the drain ran")
                self.assertEqual(self.spool_ids(fx), [message["id"]])
                if name == "corrupt-journal":
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn(f"consumed before the {name} refusal", done.stderr)
                else:
                    self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                    refusal = json.loads(done.stdout)
                    self.assertEqual([e["id"] for e in refusal.get("drained_events") or []],
                                     [message["id"]])
                    self.assertEqual(refusal["drained_events"][0]["text"],
                                     f"consumed before the {name} refusal")

    def test_every_drained_event_is_printed(self):
        fx = self.fixture()
        # Strictly increasing times: the print rule shows this generation newest first
        # (bounded amendment of AC3, 2026-09-28).
        planted = [self.plant(fx, text="a headline message", at=ago(0.03)),
                   self.plant(fx, text="a body-only message", field="body", at=ago(0.02)),
                   self.plant(fx, text="a summary-only message", field="summary", at=ago(0.01))]
        report = self.report(fx)
        for event in planted:
            self.assertIn(event["id"], report)
            self.assertIn(event["data"].get("headline") or event["data"].get("body")
                          or event["data"].get("summary"), report)
            self.assertIn("from argus-a202", report)
            self.assertIn(f"  - {event['time']} from argus-a202", report,
                          "each drained event is shown with its time (sa.skeptic 227)")
        packet = json.loads((self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text())
        drained = packet["events"]["drained_events"]
        self.assertEqual([e["text"] for e in drained],
                         ["a summary-only message", "a body-only message", "a headline message"])
        self.assertEqual(packet["events"]["new_events"], len(drained))

    def test_drain_outcomes_read_differently(self):
        lines = {}
        for name in ("events", "none", "absent", "unparseable"):
            fx = self.fixture()
            tool = fx.root / "vault" / "tools" / "tropo-check-events.py"
            if name == "events":
                self.plant(fx, text="one")
            elif name == "absent":
                tool.unlink()
            elif name == "unparseable":
                tool.write_text("print('this is not json')\n", encoding="utf-8")
            summary, _raw = CC.drain_events(fx.root, SLUG, local_only=False)
            lines[name] = CC.render_events(summary)[0]
        self.assert_frames_distinct(lines, empty="none", failures=("absent", "unparseable"))
        for name in ("absent", "unparseable"):
            self.assertNotIn("none new", lines[name])
            self.assertNotIn("0 new", lines[name])

    def test_attest_sources_read_differently(self):
        spool_lines, since_lines = {}, {}
        for name in ("events", "none", "absent", "malformed"):
            fx = self.fixture()
            path = self.run_dir(fx) / "continuation" / CC.SPOOL_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            if name == "events":
                path.write_text(json.dumps({"id": "evt_x_1", "type": "tropo.message.sent",
                                            "data": {"headline": "spooled"}}) + "\n")
            elif name == "none":
                path.write_text("")
            elif name == "malformed":
                path.write_text("{not json\n")
            spool = CC.read_spool(fx.root, self.activation(fx))
            spool_lines[name] = CC.render_events(self._attest_events(spool, {}))[1]
        for name in ("counted", "quiet", "absent", "failed"):
            fx = self.fixture()
            tool = fx.root / "vault" / "tools" / "tropo-check-events.py"
            if name == "counted":
                self.plant(fx, text="arrived")
            elif name == "absent":
                tool.unlink()
            elif name == "failed":
                tool.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
            arrivals = CC.arrivals_since(fx.root, SLUG)
            self.assertEqual(arrivals["outcome"], name, arrivals)
            since_lines[name] = CC.render_events(
                self._attest_events({"outcome": "none", "events": [], "path": "p", "why": "w"},
                                    arrivals))[2]
        self.assert_frames_distinct(spool_lines, empty="none", failures=("absent", "malformed"))
        self.assert_frames_distinct(since_lines, empty="quiet", failures=("absent", "failed"))
        for name in ("absent", "failed"):
            self.assertNotIn("quiet", since_lines[name])

    @staticmethod
    def _attest_events(spool, arrivals):
        return {"drain_status": "not-drained-at-attest", "spool": spool, "arrivals": arrivals,
                "drained_events": spool.get("events") or [], "unanswered_reply_required": 0,
                "unanswered_source": "fixture"}

    def test_refusal_output_keeps_its_shape(self):
        fx = self.fixture()
        message = self.plant(fx, text="drained, then refused")
        self._post_drain_refusals()[1][1](fx)   # a mismatched journal
        with_json = self.run_tool(fx)
        try:
            refusal = json.loads(with_json.stdout)  # ONE document, parsed whole
        except ValueError:
            self.fail(f"--json refusal stdout is not one JSON document:\n{with_json.stdout}")
        self.assertEqual(refusal["status"], "refused")
        self.assertEqual([e["id"] for e in refusal["drained_events"]], [message["id"]])

        fx = self.fixture()
        self.plant(fx, text="drained, then refused, no json")
        self._post_drain_refusals()[1][1](fx)
        plain = self.run_tool(fx, json_out=False)
        self.assertEqual(plain.returncode, 2)
        self.assertLess(plain.stderr.index("drained, then refused, no json"),
                        plain.stderr.index("REFUSED:"))

        fx = self.fixture()
        self.plant(fx, text="never drained")
        before = self.run_tool(fx, "--generation", "T99")  # refused before the drain
        self.assertEqual(before.returncode, 2)
        self.assertEqual(set(json.loads(before.stdout)), {"status", "reason"})
        self.assertFalse((self.run_dir(fx) / "continuation" / CC.SPOOL_NAME).exists())

    def test_journal_cleared_only_after_print(self):
        fx = self.fixture()
        message = self.plant(fx, text="printed by the second attest")
        self.packet(fx)
        journal = self.run_dir(fx) / "continuation" / "pending.json"
        spool = self.run_dir(fx) / "continuation" / CC.SPOOL_NAME
        with patch.object(CC, "render_human", side_effect=RuntimeError("render failed")):
            with self.assertRaises(RuntimeError):
                self.main_in_process(fx, "--attest")
        self.assertTrue(journal.is_file(), "the journal was cleared before the report printed")
        self.assertTrue(spool.is_file(), "the spool was cleared before the report printed")
        second = self.report(fx, "--attest")
        self.assertIn("printed by the second attest", second)
        self.assertFalse(journal.exists())
        self.assertFalse(spool.exists())

    def test_second_compaction_attest_keeps_its_spool(self):
        fx = self.fixture()
        first = self.plant(fx, text="first compaction's message")
        self.packet(fx)
        self.assertEqual(self.packet(fx, "--attest")["status"], "attested")
        second = self.plant(fx, text="second compaction's message")
        self.packet(fx)
        attested = self.packet(fx, "--attest")
        # The second continue also drains the first attest's crew broadcast, which reaches
        # this agent's inbox; what matters is the second run's message, and not the first's.
        printed = [e["id"] for e in attested["events"]["drained_events"]]
        self.assertIn(second["id"], printed)
        self.assertNotIn(first["id"], printed)
        on_disk = json.loads((self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text())
        self.assertEqual([e["id"] for e in on_disk["events"]["drained_events"]], printed)

    def test_drained_text_is_printed_in_full(self):
        fx = self.fixture()
        long_text = "A long message body " + "that keeps going " * 20 + "and ends HERE."
        self.assertGreater(len(long_text), 120)
        self.plant(fx, text=long_text, field="body")
        report = self.report(fx)
        self.assertIn(long_text, report)
        packet = json.loads((self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text())
        self.assertEqual(packet["events"]["drained_events"][0]["text"], long_text)

    def test_seen_events_are_not_printed_as_new(self):
        fx = self.fixture()
        seen_plain = self.plant(fx, text="seen before")
        seen_request = self.plant(fx, text="seen before and still owed", reply_required=True)
        subprocess.run([sys.executable, "-B", str(fx.root / "vault/tools/tropo-check-events.py"),
                        "--as", SLUG], cwd=str(fx.root), env=CCF.fixture_env(),
                       capture_output=True, text=True, timeout=120)
        self.assertIn(seen_plain["id"], self.receipts(fx), "fixture premise: receipted first")
        new = self.plant(fx, text="the one new message")
        packet = self.packet(fx)
        self.assertEqual([e["id"] for e in packet["events"]["drained_events"]], [new["id"]])
        self.assertIn(seen_request["id"], [d["id"] for d in packet["events"]["debts"]])

    def test_body_fields_are_imported(self):
        fx = self.fixture()
        copy = fx.root / "vault" / "tools" / "tropo-check-events.py"
        text = copy.read_text(encoding="utf-8")
        anchor = '_BODY_FIELDS = ("headline", "subject_text", "body", "text", "summary")'
        self.assertEqual(text.count(anchor), 1, "fixture premise: the tuple's one definition")
        copy.write_text(text.replace(anchor, anchor.replace('"summary")', '"summary", "c3_text")')),
                        encoding="utf-8")
        message = self.plant(fx, text="carried only in a field this Studio added", field="c3_text")
        drained = self.packet(fx)["events"]["drained_events"]
        self.assertEqual([(e["id"], e["text"]) for e in drained],
                         [(message["id"], "carried only in a field this Studio added")])

    def test_attest_broadcast_carries_the_debts(self):
        fx = self.fixture()
        self.plant(fx, text="answer me", reply_required=True)
        self.packet(fx)
        self.assertEqual(self.packet(fx, "--attest")["status"], "attested")
        broadcast = fx.broadcasts()[-1]["data"]
        self.assertEqual(broadcast["debts"], 1)

    def test_second_continue_keeps_the_spool(self):
        fx = self.fixture()
        first = self.plant(fx, text="drained by the first continue")
        one = self.packet(fx)
        two = self.packet(fx)   # resumes the same continuation, drains nothing new
        self.assertEqual(one["continuation_uid"], two["continuation_uid"])
        self.assertEqual(self.spool_ids(fx), [first["id"]])
        third = self.plant(fx, text="drained by the third continue")
        three = self.packet(fx)
        self.assertEqual(self.spool_ids(fx), [first["id"], third["id"]])
        spool_rel = f"{RUN_REL}/continuation/{CC.SPOOL_NAME}".replace(GEN, fx.gen)
        for packet in (one, two, three):
            self.assertIn(spool_rel, [w.get("path") for w in packet["wrote"]])
        report = self.report(fx, "--attest")
        for event in (first, third):
            self.assertEqual(report.count(event["id"]), 1, event["id"])

    def test_spool_outlives_a_degraded_attest(self):
        fx = self.fixture()
        message = self.plant(fx, text="kept for the retry")
        self.packet(fx)
        emitter = fx.root / "vault" / "tools" / "tropo-emit-event.py"
        working = emitter.read_text(encoding="utf-8")
        emitter.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        degraded = self.report(fx, "--attest")
        self.assertIn("attested-degraded", degraded)
        self.assertIn("kept for the retry", degraded)
        self.assertTrue((self.run_dir(fx) / "continuation" / "pending.json").is_file())
        self.assertEqual(self.spool_ids(fx), [message["id"]])
        emitter.write_text(working, encoding="utf-8")
        retried = self.report(fx, "--attest")
        self.assertIn("kept for the retry", retried)
        self.assertNotIn("NEVER WRITTEN", retried)
        self.assertIn("Status:        attested", retried)
        self.assertFalse((self.run_dir(fx) / "continuation" / "pending.json").exists())
        self.assertEqual(self.spool_ids(fx), [])

    def test_a_failed_continue_drain_is_not_known_at_attest(self):
        """A continue drain that could not read the bus appends nothing, so its spool reads
        empty; attest must say the drain failed, never that it brought nothing new
        (sa.skeptic 227, finding 1)."""
        fx = self.fixture()
        self.plant(fx, text="on the bus, never drained")
        tool = fx.root / "vault" / "tools" / "tropo-check-events.py"
        working = tool.read_text(encoding="utf-8")
        guard = 'if __name__ == "__main__":'
        self.assertEqual(working.count(guard), 1, "fixture premise: one main guard")
        # It still imports (the renderer and MESSAGING_TYPES load); run, it cannot read the bus.
        tool.write_text(working.replace(guard, 'if __name__ == "__main__":\n'
                                        '    sys.stderr.write("the bus is down")\n'
                                        '    sys.exit(1)\n' + guard, 1), encoding="utf-8")
        continued = self.packet(fx)
        self.assertEqual(continued["events"]["drain_status"], "failed", "fixture premise")
        tool.write_text(working, encoding="utf-8")
        attested = self.packet(fx, "--attest")
        spool = attested["events"]["spool"]
        self.assertEqual(spool["outcome"], "drain-failed", spool)
        self.assertIn("the bus is down", spool["why"])
        report = CC.render_events(attested["events"])
        self.assertTrue(any("EMPTY BECAUSE THE DRAIN FAILED" in line for line in report), report)
        self.assertFalse(any("brought nothing new" in line for line in report), report)

    def test_a_torn_spool_line_hides_no_event_and_is_kept(self):
        """One line that does not parse (a torn write) is named; every event around it is
        printed; the attest clears exactly those events and keeps the bad line, which the
        next attest names again (sa.skeptic 227, finding 2, and the keep branch it found
        untested)."""
        fx = self.fixture()
        before = self.plant(fx, text="the event before the torn line")
        after = self.plant(fx, text="the event after the torn line")
        self.packet(fx)
        spool = self.run_dir(fx) / "continuation" / CC.SPOOL_NAME
        first, second = spool.read_text(encoding="utf-8").splitlines()
        spool.write_text(f"{first}\n{{\"id\": \"evt_torn\n{second}\n", encoding="utf-8")
        report = self.report(fx, "--attest")
        for event in (before, after):
            self.assertIn(event["id"], report)
        self.assertIn(f"{CC.SPOOL_NAME}:2 does not parse", report)
        self.assertIn("Status:        attested", report)
        self.assertFalse((self.run_dir(fx) / "continuation" / "pending.json").exists())
        self.assertTrue(spool.is_file(), "the attest deleted the spool and the torn line with it")
        self.assertEqual(spool.read_text(encoding="utf-8"), "{\"id\": \"evt_torn\n",
                         "the attest must clear the two printed events and keep only the torn line")

    def test_attest_shows_a_drained_event_when_check_events_will_not_load(self):
        """The renderer is the Studio's check-events; when it is missing or will not load,
        a drained event is still shown whole, as its raw data, and the report says why
        (sa.skeptic 227, finding 3)."""
        for broken in ("raise ImportError('this Studio broke its check-events')\n",
                       "import sys\nsys.exit(0)\n"):   # an exit at import is a SystemExit
            with self.subTest(broken=broken.splitlines()[-1]):
                fx = self.fixture()
                message = self.plant(fx, text="drained before the renderer broke")
                self.packet(fx)
                tool = fx.root / "vault" / "tools" / "tropo-check-events.py"
                tool.write_text(broken, encoding="utf-8")
                done = self.run_tool(fx, "--attest", json_out=False)
                self.assertNotIn("Traceback", done.stderr, done.stderr)
                self.assertIn(message["id"], done.stdout)
                self.assertIn("drained before the renderer broke", done.stdout)
                self.assertIn("renderer unavailable", done.stdout)

    def test_debts_fall_back_to_the_journal_and_say_so(self):
        """When the read-only count cannot be read at attest, the broadcast's debts come from
        the continue drain the journal kept, and the report names that source."""
        fx = self.fixture()
        self.plant(fx, text="answer me", reply_required=True)
        self.packet(fx)
        tool = fx.root / "vault" / "tools" / "tropo-check-events.py"
        working = tool.read_text(encoding="utf-8")
        guard = 'if __name__ == "__main__":'
        self.assertEqual(working.count(guard), 1, "fixture premise: one main guard")
        # --count-only exits 0 and prints no bus: line, which is a FAILED count.
        tool.write_text(working.replace(guard, 'if __name__ == "__main__" and "--count-only" in sys.argv:\n'
                                        '    sys.exit(0)\n' + guard, 1), encoding="utf-8")
        attested = self.packet(fx, "--attest")
        self.assertEqual(attested["status"], "attested", attested.get("status"))
        self.assertEqual(attested["events"]["arrivals"]["outcome"], "failed")
        self.assertEqual(attested["events"]["unanswered_source"], "the continue drain (journal)")
        self.assertEqual(attested["events"]["unanswered_reply_required"], 1)
        self.assertEqual(fx.broadcasts()[-1]["data"]["debts"], 1)


# ---------------------------------------------------------------------------
# AC4 — decisions carry their text.
# ---------------------------------------------------------------------------

    # ---- AC3's bounded amendment (argus-a204 on Mike's word, 2026-09-28) -----------------
    # A clone with no drain receipts delivers the whole bus, and printed whole it was 2.1 MB
    # after a compaction. Each case below runs at that state, no vault/events/receipts for
    # the party, with drained events on both sides of born_at (the fixture's generation was
    # born 2026-08-12T09:44:02Z). They sit in this class so AC3's own command runs them.

    HISTORY_AT =("2026-08-01T00:00:00Z", "2026-08-05T00:00:00Z", "2026-08-10T00:00:00Z")

    def plant_both_sides(self, fx, *, current=2):
        folder = fx.root / "vault" / "events" / "receipts"
        self.assertFalse(any(folder.glob("*")) if folder.is_dir() else False,
                         "fixture premise: no drain receipts, a clone that never drained")
        history = [self.plant(fx, text=f"history message {n}", at=at)
                   for n, at in enumerate(self.HISTORY_AT)]
        this_generation = [self.plant(fx, text=f"this generation's message {n}",
                                      at=ago(0.05 - n * 0.01)) for n in range(current)]
        return history, this_generation

    def test_never_drained_clone_prints_this_generation(self):
        fx = self.fixture()
        history, current = self.plant_both_sides(fx)
        packet = self.packet(fx)
        printed = [e["id"] for e in packet["events"]["drained_events"]]
        self.assertEqual(printed, [e["id"] for e in reversed(current)], "this generation, newest first")
        report = (self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text()
        for event in history:
            self.assertNotIn(event["data"]["headline"], report, "history printed in full")
        self.assertEqual(packet["events"]["new_events"], len(history) + len(current))

    def test_history_is_named_not_printed(self):
        """Fewer drained events than the cap, some before born_at: the floor, not the cap, withholds them."""
        fx = self.fixture()
        history, current = self.plant_both_sides(fx)
        self.assertLess(len(history) + len(current), CC.DRAINED_PRINT_CAP)
        report = self.report(fx)
        for event in history:
            self.assertNotIn(event["data"]["headline"], report)
        self.assertIn(f"withheld:    HISTORY: {len(history)} event(s) dated before this generation's "
                      f"born_at", report)
        self.assertIn(f"oldest {self.HISTORY_AT[0]}, newest {self.HISTORY_AT[-1]}", report)

    def test_withheld_events_are_named(self):
        """Both classes, each with its count, its spool path and a command that prints it whole;
        run in process with the cap lowered to 2 so the overflow class is real."""
        fx = self.fixture()
        history, current = self.plant_both_sides(fx, current=4)
        with patch.object(CC, "DRAINED_PRINT_CAP", 2):
            code, out, err = self.main_in_process(fx)
        self.assertEqual(code, 0, out + err)
        spool = f"{self.run_dir(fx).relative_to(fx.root).as_posix()}/continuation/{CC.SPOOL_NAME}"
        named = [line for line in out.splitlines() if line.startswith("  withheld:")]
        self.assertEqual(len(named), 2, out)
        self.assertIn(f"HISTORY: {len(history)} event(s)", named[0])
        self.assertIn("OVER THE CAP: 2 event(s)", named[1])
        for line in named:
            self.assertIn(spool, line)
        self.assertIn("--print-drained history", named[0])
        self.assertIn("--print-drained overflow", named[1])
        printed = self.run_tool(fx, "--activation-run", self.run_dir(fx).relative_to(fx.root).as_posix(),
                                "--print-drained", "history", json_out=False)
        self.assertEqual(printed.returncode, 0, printed.stderr)
        for event in history:
            self.assertIn(event["data"]["headline"], printed.stdout)

    def test_second_attest_shows_no_history(self):
        """Attest clears every line its report accounted for, named history included, so the
        history does not drip into every later report."""
        fx = self.fixture()
        history, _current = self.plant_both_sides(fx)
        self.packet(fx)
        first = self.report(fx, "--attest")
        self.assertIn("withheld:    HISTORY", first)
        later = self.plant(fx, text="a later compaction's message")
        self.packet(fx)
        second = self.report(fx, "--attest")
        self.assertIn("a later compaction's message", second)
        self.assertNotIn("HISTORY", second, "named history came back in a later report")
        self.assertNotIn(history[0]["id"], second)
        self.assertNotIn(history[0]["id"], "".join(self.spool_ids(fx)))

    def test_line_appended_after_the_read_survives(self):
        """The race: a continue run appends after attest read the spool; that line is kept,
        and what attest printed is cleared. Whether NAMED history is cleared too is
        test_second_attest_shows_no_history's question, not this one's, so this stays green
        under each of the amendment's four mutations, as the spec requires."""
        fx = self.fixture()
        _history, current = self.plant_both_sides(fx)
        self.packet(fx)
        spool = self.run_dir(fx) / "continuation" / CC.SPOOL_NAME
        racer = {"id": "evt_racer000000000_00000001", "type": "tropo.message.sent",
                 "time": ago(0.001), "source_uid": "cdf9b3ad", "subject": PARTY,
                 "data": {"from": "argus-a202", "headline": "appended after attest read"}}
        real = CC.attest_events

        def read_then_race(*args, **kwargs):
            result = real(*args, **kwargs)
            with spool.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(racer) + "\n")
            return result

        with patch.object(CC, "attest_events", read_then_race):
            code, out, err = self.main_in_process(fx, "--attest")
        self.assertEqual(code, 0, out + err)
        left = self.spool_ids(fx)
        self.assertIn(racer["id"], left, "a line appended after attest read the spool was lost")
        for event in current:
            self.assertNotIn(event["id"], left, "a printed line was not cleared")

    # ---- sa.skeptic 231, ruling 2: the append and the clear serialised on spool.lock -------
    # Design A with the graft the builder ruled (sa.skeptic 235): a lock of the spool's own,
    # held across file IO only, so the append never waits on attest's emit or a continue build.

    @staticmethod
    def raw_event(eid: str, text: str) -> dict:
        """One drained event as the spool holds it, the shape the existing race test appends."""
        return {"id": eid, "type": "tropo.message.sent", "time": ago(0.001),
                "source_uid": "cdf9b3ad", "subject": PARTY,
                "data": {"from": "argus-a202", "headline": text}}

    def spool_lock_held(self, fx) -> bool:
        """A fresh handle's try at continuation/spool.lock, by its literal name: True when
        another holder has it. flock is per open file, so a holder in this process counts."""
        path = self.run_dir(fx) / "continuation" / "spool.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+") as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            return False

    def test_line_appended_during_the_clear_survives(self):
        """The window test_line_appended_after_the_read_survives cannot reach: a continue run
        appends AFTER clear_after_print read the spool and BEFORE it replaces the file (a line
        is kept) or unlinks it (every line accounted for). The racer is a second thread running
        the real append_spool, started from inside the clear's own write; flock is per open
        file, so a thread is shut out exactly as a second process is. The clear writes only
        once the racer has found spool.lock busy or has finished. On both branches the line
        survives, appended under the lock."""
        for branch in ("replace", "unlink"):
            with self.subTest(branch=branch):
                fx = self.fixture()
                activation = self.activation(fx)
                spool = CC.spool_path(fx.root, activation)
                planted = [self.raw_event(f"evt_spool000000000_0000000{n}", f"accounted {n}")
                           for n in range(1, 4)]
                CC.append_spool(fx.root, activation, {"new_events": planted})
                kept = planted[-1:] if branch == "replace" else []
                packet = CC.Packet(agent=SLUG, generation=fx.gen, activation_run=activation)
                packet.accounted_to_clear = [e["id"] for e in planted if e not in kept]
                racer = self.raw_event("evt_racer000000000_00000002", "appended during the clear")
                settled, appended, in_window = threading.Event(), [], []

                def race():
                    try:
                        appended.append(CC.append_spool(fx.root, activation, {"new_events": [racer]}))
                    finally:
                        settled.set()

                thread = threading.Thread(target=race, daemon=True)
                real_try = CC._flock_now

                def busy_settles(handle):
                    taken = real_try(handle)
                    if not taken:
                        settled.set()
                    return taken

                def in_the_window(real):
                    def call(*args, **kwargs):
                        if branch == "unlink" or Path(args[0]) == spool:
                            thread.start()
                            in_window.append(settled.wait(30))
                        return real(*args, **kwargs)
                    return call

                owner = (CC.targets, "atomic_write") if branch == "replace" else (CC, "delete_spool")
                with patch.object(CC, "_flock_now", busy_settles), \
                        patch.object(*owner, in_the_window(getattr(*owner))):
                    CC.clear_after_print(fx.root, packet)
                thread.join(30)
                self.assertEqual(in_window, [True], "the racer never ran inside the clear's window")
                self.assertFalse(thread.is_alive(), "the racer never finished its append")
                left = self.spool_ids(fx)
                self.assertIn(racer["id"], left, f"a line appended during the clear's {branch} was lost")
                self.assertEqual(left, [e["id"] for e in kept] + [racer["id"]])
                self.assertEqual(appended[0][1], "", "the racer appended without the lock")

    def test_append_past_the_lock_wait_still_appends(self):
        """Ruling 2's other half: spool.lock held past SPOOL_LOCK_WAIT costs the append its lock,
        never its lines. It waits the whole wait, appends, and says why it held none."""
        fx = self.fixture()
        activation = self.activation(fx)
        event = self.raw_event("evt_spool000000000_00000004", "drained while the lock was held")
        lock_path = self.run_dir(fx) / "continuation" / "spool.lock"
        with patch.object(CC, "SPOOL_LOCK_WAIT", 0.2), CC.targets.file_lock(lock_path):
            started = time.monotonic()
            _path, unlocked = CC.append_spool(fx.root, activation, {"new_events": [event]})
            waited = time.monotonic() - started
        self.assertEqual(self.spool_ids(fx), [event["id"]], "the append gave up with the lock")
        self.assertIn("spool.lock for more than 0.2s", unlocked)
        self.assertGreaterEqual(waited, 0.2, "the append did not wait for the lock")

    def test_an_unlocked_append_says_so(self):
        """An append made without spool.lock says so on stderr, naming the lock, on the run's
        exits after the drain (a finished run and a refusal), and in the spool's packet.wrote
        row."""
        spool_rel = f"{RUN_REL}/continuation/{CC.SPOOL_NAME}"
        for exit_ in ("continued", "refused"):
            with self.subTest(exit=exit_):
                fx = self.fixture()
                message = self.plant(fx, text=f"drained while another run held the lock ({exit_})")
                lock_path = self.run_dir(fx) / "continuation" / "spool.lock"
                real_append, real_live, calls = CC.append_spool, CC.read_live_generation, []

                def contended(*args, **kwargs):
                    with CC.targets.file_lock(lock_path):  # another run's hold, let go after
                        return real_append(*args, **kwargs)

                def retire_on_recheck(*args, **kwargs):
                    calls.append(1)
                    if exit_ == "refused" and len(calls) > 1:
                        raise CC.targets.TargetError(f"RETIRED: {SLUG} {fx.gen} retired meanwhile")
                    return real_live(*args, **kwargs)

                with patch.object(CC, "SPOOL_LOCK_WAIT", 0.2), \
                        patch.object(CC, "append_spool", contended), \
                        patch.object(CC, "read_live_generation", retire_on_recheck):
                    code, out, err = self.main_in_process(fx, "--json")
                said = [line for line in err.splitlines()
                        if line.startswith("SPOOL APPENDED WITHOUT spool.lock: ")]
                self.assertEqual(len(said), 1, err)
                self.assertIn(spool_rel.replace(GEN, fx.gen), said[0])
                self.assertIn("spool.lock for more than 0.2s", said[0])
                self.assertEqual(self.spool_ids(fx), [message["id"]])
                if exit_ == "refused":
                    self.assertEqual(code, 2, out + err)
                    continue
                self.assertEqual(code, 0, out + err)
                row = next(w for w in json.loads(out)["wrote"]
                           if w["path"] == spool_rel.replace(GEN, fx.gen))
                self.assertTrue(row["lock"].startswith("not held: another run held spool.lock"), row)

    def test_the_append_lets_go_of_the_spool_lock(self):
        """Judge 1's graft (sa.skeptic 235): once a real continue run's append_spool returns, a
        fresh handle takes spool.lock at once (flock LOCK_EX|LOCK_NB). A lock the append kept
        would leave every later clear waiting SPOOL_LOCK_WAIT and then clearing nothing; the
        probe turns that into an assertion, never a hang."""
        fx = self.fixture()
        message = self.plant(fx, text="drained, spooled, and the lock let go")
        real, held_after = CC.append_spool, []

        def then_probe(*args, **kwargs):
            result = real(*args, **kwargs)
            held_after.append(self.spool_lock_held(fx))
            return result

        with patch.object(CC, "append_spool", then_probe):
            code, out, err = self.main_in_process(fx, "--json")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(held_after, [False], "append_spool returned still holding spool.lock")
        self.assertEqual(self.spool_ids(fx), [message["id"]])

    def test_the_spool_lock_is_held_around_the_spool_io_only(self):
        """A real attested attest: spool.lock is free across the emit and the journal clear and
        held across the clear's replace, and a continue run appending while attest holds
        recovery.lock across the emit gets spool.lock at once. That is why the lock is the
        spool's own and not recovery.lock (the graft)."""
        fx = self.fixture()
        _history, current = self.plant_both_sides(fx)
        self.packet(fx)
        activation = self.activation(fx)
        spool = CC.spool_path(fx.root, activation)
        racer = self.raw_event("evt_racer000000000_00000003", "appended while attest emits")
        seen: dict = {}
        real_emit, real_clear, real_write = CC.emit_broadcast, CC.clear_journal, CC.targets.atomic_write

        def emit(*args, **kwargs):
            seen.setdefault("emit", []).append(self.spool_lock_held(fx))
            seen["append"] = CC.append_spool(fx.root, activation, {"new_events": [racer]})[1]
            return real_emit(*args, **kwargs)

        def clear_journal(*args, **kwargs):
            seen.setdefault("journal clear", []).append(self.spool_lock_held(fx))
            return real_clear(*args, **kwargs)

        def write(path, *args, **kwargs):
            if Path(path) == spool:
                seen.setdefault("spool replace", []).append(self.spool_lock_held(fx))
            return real_write(path, *args, **kwargs)

        with patch.object(CC, "SPOOL_LOCK_WAIT", 0.5), patch.object(CC, "emit_broadcast", emit), \
                patch.object(CC, "clear_journal", clear_journal), \
                patch.object(CC.targets, "atomic_write", write):
            code, out, err = self.main_in_process(fx, "--attest")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Status:        attested", out)
        self.assertEqual(seen.get("emit"), [False], "spool.lock was held across the emit")
        self.assertEqual(seen.get("append"), "",
                         "an append waited on a lock attest holds across the emit")
        self.assertEqual(seen.get("journal clear"), [False],
                         "spool.lock was held across the journal clear")
        self.assertEqual(seen.get("spool replace"), [True],
                         "the clear replaced the spool without spool.lock")
        left = self.spool_ids(fx)
        self.assertEqual(left, [racer["id"]], "the line appended during the emit was not kept")
        for event in current:
            self.assertNotIn(event["id"], left)

    def test_a_clear_without_the_spool_lock_keeps_the_spool(self):
        """A clear that cannot take spool.lock within SPOOL_LOCK_WAIT removes and moves nothing:
        every line stays for the next attest, which prints or names it again, and the clear says
        so. A repeat, never a loss (ruling 2)."""
        fx = self.fixture()
        activation = self.activation(fx)
        planted = [self.raw_event(f"evt_spool000000000_0000001{n}", f"accounted {n}")
                   for n in range(3)]
        CC.append_spool(fx.root, activation, {"new_events": planted})
        packet = CC.Packet(agent=SLUG, generation=fx.gen, activation_run=activation)
        packet.accounted_to_clear = [e["id"] for e in planted]
        packet.named_to_move = {planted[0]["id"]: "history"}
        err = io.StringIO()
        with patch.object(CC, "SPOOL_LOCK_WAIT", 0.2), contextlib.redirect_stderr(err), \
                CC.targets.file_lock(self.run_dir(fx) / "continuation" / "spool.lock"):
            CC.clear_after_print(fx.root, packet)
        self.assertEqual(self.spool_ids(fx), [e["id"] for e in planted],
                         "a clear without spool.lock removed lines")
        self.assertFalse(CC.withheld_path(fx.root, activation).exists(),
                         "a clear without spool.lock moved a line")
        said = [line for line in err.getvalue().splitlines() if line.startswith("SPOOL NOT CLEARED: ")]
        self.assertEqual(len(said), 1, err.getvalue())
        self.assertIn("spool.lock for more than 0.2s", said[0])

    # ---- sa.skeptic 231, ruling 6: the NOTEs folded into the bounded round ----------------

    FIXTURE_BORN = "2026-08-12T09:44:02Z"   # ContinueFixture's born row

    @staticmethod
    def drained_at(n, at) -> dict:
        """One drained event in the shape bound_drained reads (drained_entry's), timed `at`."""
        return {"id": f"evt_c3a6000000000001_{n:08d}", "type": "tropo.message.sent",
                "from": "argus-a202", "time": at, "reply_required": False,
                "text": f"message {n} at {at!r}"}

    def bound(self, entries) -> dict:
        """The print rule over `entries`, for a generation born at FIXTURE_BORN."""
        born = {"known": True, "born_at": CC.parse_stamp(self.FIXTURE_BORN)[0],
                "born_at_text": self.FIXTURE_BORN}
        return CC.bound_drained(entries, born, "the/spool.jsonl", "the command")

    def test_json_refusal_says_whether_born_at_is_known(self):
        """The --json refusal after the drain carries the print rule's born_at statement, in the
        packet's keys: with born_at unknown an empty drained_withheld must not read like a view
        born_at bounded (sa.skeptic 231, json-refusal-no-born-unknown)."""
        seen = {}
        for name, at in (("unknown", None), ("known", self.FIXTURE_BORN)):
            fx = self.fixture()
            self.born(fx, at)
            message = self.plant(fx, text=f"drained, then refused, born_at {name}")
            self._post_drain_refusals()[1][1](fx)   # a mismatched journal
            done = self.run_tool(fx)
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            refusal = json.loads(done.stdout)
            self.assertEqual([e["id"] for e in refusal["drained_events"]], [message["id"]],
                             "fixture premise: one drained event, printed")
            self.assertEqual(refusal["drained_withheld"], [], "fixture premise: nothing withheld")
            seen[name] = (refusal.get("drained_born_known"), refusal.get("drained_born"))
        self.assertIs(seen["unknown"][0], False, seen)
        self.assertIn("born_at unknown", str(seen["unknown"][1]), seen)
        self.assertEqual(seen["known"], (True, self.FIXTURE_BORN))

    def test_overflow_why_names_the_cap_in_force(self):
        """The overflow sentence is built when the report is: under a cap of 2, the report's line
        and --print-drained overflow both say "beyond the newest 2", never the 100 the cap was
        at import (sa.skeptic 231, overflow-why-text-baked-at-import)."""
        fx = self.fixture()
        spool = self.run_dir(fx) / "continuation" / CC.SPOOL_NAME
        spool.parent.mkdir(parents=True, exist_ok=True)
        spool.write_text("".join(json.dumps({"id": f"evt_c3a6000000000002_{n:08d}",
                                             "type": "tropo.message.sent",
                                             "time": ago(0.05 - n * 0.01),
                                             "data": {"from": "argus-a202",
                                                      "headline": f"this generation's {n}"}}) + "\n"
                                 for n in range(3)), encoding="utf-8")
        with patch.object(CC, "DRAINED_PRINT_CAP", 2):
            bounded = CC.bound_drained(CC.read_spool(fx.root, self.activation(fx))["events"],
                                       CC.born_row(fx.root, SLUG, fx.gen), "spool", "command")
            named = [line for line in CC.withheld_lines(bounded) if "OVER THE CAP" in line]
            code, out, err = self.main_in_process(
                fx, "--activation-run", self.run_dir(fx).relative_to(fx.root).as_posix(),
                "--print-drained", "overflow")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(named), 1, "fixture premise: one event over a cap of 2")
        for text in (named[0], out):
            self.assertIn("beyond the newest 2", text)
            self.assertNotIn("beyond the newest 100", text)

    def test_withheld_times_are_read_not_sorted_as_text(self):
        """A named class's oldest and newest come from the parsed stamp: an offset stamp is not
        newer than a Z stamp an hour after it, a fractional second is newer than its whole
        second, and a time that does not read is never a class's oldest or newest (sa.skeptic
        231, history-order-raw-string-sort and undated-first-withheld-and-named-by-garbage)."""
        history = [self.drained_at(1, "2026-08-10T12:00:00+02:00"),     # 10:00Z
                   self.drained_at(2, "2026-08-10T11:00:00Z"),
                   self.drained_at(3, "2026-08-10T11:00:00.500000Z"),   # the newest
                   self.drained_at(4, "2026-08-10T09:00:00Z")]          # the oldest
        current = [self.drained_at(5, "2026-09-28T10:00:00Z"), self.drained_at(6, "garbage"),
                   self.drained_at(7, "")]
        # A cap of 0 puts every event of this generation over it, dated and undated alike,
        # whichever order the cap takes them in.
        with patch.object(CC, "DRAINED_PRINT_CAP", 0):
            bounded = self.bound(history + current)
        named = {g["class"]: (g["count"], g["oldest"], g["newest"]) for g in bounded["withheld"]}
        self.assertEqual(sorted(named), ["history", "overflow"], "fixture premise: both classes")
        self.assertEqual(named["history"], (4, "2026-08-10T09:00:00Z", "2026-08-10T11:00:00.500000Z"))
        self.assertEqual(named["overflow"], (3, "2026-09-28T10:00:00Z", "2026-09-28T10:00:00Z"))

    def test_print_drained_history_is_newest_first_by_the_parsed_stamp(self):
        """--print-drained history prints the class newest first, as its header says, by the
        parsed stamp whatever format each stamp was written in (sa.skeptic 231,
        history-order-raw-string-sort)."""
        fx = self.fixture()
        times = ("2026-08-10T12:00:00+02:00", "2026-08-10T11:00:00Z",
                 "2026-08-10T11:00:00.500000Z", "2026-08-10T09:00:00Z")
        events = [{"id": f"evt_c3a6000000000003_{n:08d}", "type": "tropo.message.sent",
                   "time": at, "data": {"from": "argus-a202", "headline": f"history at {at}"}}
                  for n, at in enumerate(times)]
        spool = self.run_dir(fx) / "continuation" / CC.SPOOL_NAME
        spool.parent.mkdir(parents=True, exist_ok=True)
        spool.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        code, out, err = self.main_in_process(
            fx, "--activation-run", self.run_dir(fx).relative_to(fx.root).as_posix(),
            "--print-drained", "history")
        self.assertEqual(code, 0, out + err)
        for event in events:
            self.assertEqual(out.count(event["id"]), 1, out)
        shown = [at for _where, at in sorted((out.index(e["id"]), e["time"]) for e in events)]
        self.assertEqual(shown, [times[2], times[1], times[0], times[3]])

    def test_undated_events_are_not_the_first_over_the_cap(self):
        """Over the cap the oldest DATED events are withheld first: an event whose time does not
        read keeps its slot, printed after the dated ones, and the overflow line names only
        dated times (sa.skeptic 231, undated-first-withheld-and-named-by-garbage)."""
        dated = [self.drained_at(n, f"2026-09-28T{9 + n:02d}:00:00Z") for n in range(4)]
        undated = self.drained_at(9, "garbage")
        with patch.object(CC, "DRAINED_PRINT_CAP", 3):
            bounded = self.bound(dated[:2] + [undated] + dated[2:])
        self.assertEqual([e["id"] for e in bounded["printed"]],
                         [dated[3]["id"], dated[2]["id"], undated["id"]],
                         "the two newest dated events, then the undated one")
        self.assertEqual([(g["class"], g["count"], g["oldest"], g["newest"]) for g in bounded["withheld"]],
                         [("overflow", 2, dated[0]["time"], dated[1]["time"])])

    def test_a_failed_drain_is_named_beside_a_malformed_spool(self):
        """A torn line left by a crash makes an otherwise empty spool read malformed; when the
        last continue drain failed, attest still says the bus was not read, beside the
        MALFORMED line (sa.skeptic 231, malformed-spool-masks-failed-drain)."""
        fx = self.fixture()
        self.plant(fx, text="on the bus, never drained")
        tool = fx.root / "vault" / "tools" / "tropo-check-events.py"
        working = tool.read_text(encoding="utf-8")
        guard = 'if __name__ == "__main__":'
        self.assertEqual(working.count(guard), 1, "fixture premise: one main guard")
        tool.write_text(working.replace(guard, 'if __name__ == "__main__":\n'
                                        '    sys.stderr.write("the bus is down")\n'
                                        '    sys.exit(1)\n' + guard, 1), encoding="utf-8")
        self.assertEqual(self.packet(fx)["events"]["drain_status"], "failed", "fixture premise")
        tool.write_text(working, encoding="utf-8")
        spool = self.run_dir(fx) / "continuation" / CC.SPOOL_NAME
        spool.write_text('{"id": "evt_11", "ty', encoding="utf-8")   # a crash mid-append
        report = self.report(fx, "--attest")
        self.assertIn("spool:       MALFORMED, not empty", report, "fixture premise: the torn line")
        drain = [line for line in report.splitlines() if line.startswith("  drain:")]
        self.assertEqual(len(drain), 1, report)
        self.assertIn("did not read the bus (failed: the bus is down)", drain[0])

    def test_the_attest_report_command_prints_what_it_named(self):
        """sa.skeptic 231, ruling 1: an attested attest names history and overflow, prints its
        report, then clears every line it accounted for; the --print-drained command that report
        printed, run exactly as printed, still prints every event it named, because the clear
        MOVES the named lines into the withheld file beside the spool. The cap is lowered to 2
        in process so the overflow class is real."""
        fx = self.fixture()
        history, current = self.plant_both_sides(fx, current=4)
        self.packet(fx)
        with patch.object(CC, "DRAINED_PRINT_CAP", 2):
            code, out, err = self.main_in_process(fx, "--attest")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Status:        attested", out)
        named = [line for line in out.splitlines() if line.startswith("  withheld:")]
        self.assertEqual(len(named), 2, out)
        # `current` is planted oldest first: the cap prints the newest two and names the rest.
        expected = (("history", history), ("overflow", current[:2]))
        left = self.spool_ids(fx)
        for line, (name, events) in zip(named, expected):
            command = shlex.split(line.split("print them: ", 1)[1])
            self.assertEqual(command[-2:], ["--print-drained", name], line)
            for event in events:
                self.assertNotIn(event["id"], left, "fixture premise: the attest cleared it")
            done = subprocess.run([sys.executable, "-B", *command[1:]], cwd=str(fx.root),
                                  env=CCF.fixture_env(), capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            for event in events:
                self.assertIn(event["data"]["headline"], done.stdout,
                              f"the report's own command does not print a {name} event it named")
            for event in current[2:]:
                self.assertNotIn(event["data"]["headline"], done.stdout,
                                 "a line the report printed in full was moved as named")
            self.assertIn("drained-events.withheld.jsonl", line,
                          "the named line does not say where the clear moves them")

    def test_print_drained_honours_json(self):
        """sa.skeptic 231, ruling 6: --print-drained with --json prints ONE JSON document, for a
        class still in the spool, the same class once an attested attest has moved it, and a
        class with nothing in it."""
        fx = self.fixture()
        history, _current = self.plant_both_sides(fx)
        self.packet(fx)
        run = self.run_dir(fx).relative_to(fx.root).as_posix()
        for state, name, expected in (("in the spool", "history", history),
                                      ("moved by the attest", "history", history),
                                      ("nothing named", "overflow", [])):
            if state == "moved by the attest":
                self.assertIn("Status:        attested", self.report(fx, "--attest"))
            with self.subTest(state=state):
                done = self.run_tool(fx, "--activation-run", run, "--print-drained", name)
                try:
                    doc = json.loads(done.stdout)   # ONE document, parsed whole
                except ValueError:
                    self.fail(f"--print-drained --json stdout is not one JSON document "
                              f"(rc={done.returncode}):\n{done.stdout}\n{done.stderr}")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual((doc["class"], doc["count"]), (name, len(expected)))
                self.assertEqual(sorted(e["id"] for e in doc["events"]),
                                 sorted(e["id"] for e in expected))

    # ---- The amended clauses, each with a control (sa.skeptic 231, ruling 3, argus-a204) ---
    # amended-clauses-untested, undated-event-hidden-path-unguarded and
    # born-unknown-and-date-only-untested-in-print-rule: both refusal shapes' named classes,
    # the escaping error, the nothing-withheld and born_at-unknown sentences, a date-only born
    # row in the drain path, and an undated event. Each runs at the no-receipts state.

    @staticmethod
    def _withheld_named(text: str) -> list:
        """The report's withheld lines, in order."""
        return [line for line in text.splitlines() if line.startswith("  withheld:")]

    def _spool_rel(self, fx) -> str:
        return f"{self.run_dir(fx).relative_to(fx.root).as_posix()}/continuation/{CC.SPOOL_NAME}"

    def test_json_refusal_names_the_withheld(self):
        """A refusal after the drain, with --json: one document, this generation's events under
        drained_events and the history class under drained_withheld, whole."""
        fx = self.fixture()
        history, current = self.plant_both_sides(fx)
        dict(self._post_drain_refusals())["journal-mismatch"](fx)
        done = self.run_tool(fx)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        try:
            refusal = json.loads(done.stdout)  # ONE document, parsed whole
        except ValueError:
            self.fail(f"--json refusal stdout is not one JSON document:\n{done.stdout}")
        self.assertEqual([e.get("id") for e in refusal.get("drained_events") or []],
                         [e["id"] for e in reversed(current)])
        withheld = refusal.get("drained_withheld") or []
        self.assertEqual([(g.get("class"), g.get("count")) for g in withheld],
                         [("history", len(history))], "the refusal lost the named history")
        self.assertEqual((withheld[0].get("oldest"), withheld[0].get("newest")),
                         (self.HISTORY_AT[0], self.HISTORY_AT[-1]))
        self.assertEqual(withheld[0].get("spool"), self._spool_rel(fx))
        self.assertIn("--print-drained history", withheld[0].get("command") or "")
        for event in history:
            self.assertNotIn(event["data"]["headline"], done.stdout, "history printed in full")

    def test_stderr_refusal_names_the_withheld(self):
        """The same refusal without --json: the printed events, the named history line, then
        REFUSED, all on stderr."""
        fx = self.fixture()
        history, current = self.plant_both_sides(fx)
        dict(self._post_drain_refusals())["journal-mismatch"](fx)
        done = self.run_tool(fx, json_out=False)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        named = self._withheld_named(done.stderr)
        self.assertEqual(len(named), 1, f"the stderr refusal names no class:\n{done.stderr}")
        self.assertIn(f"HISTORY: {len(history)} event(s) dated before this generation's born_at",
                      named[0])
        self.assertIn(self._spool_rel(fx), named[0])
        self.assertIn("--print-drained history", named[0])
        self.assertLess(done.stderr.index(named[0]), done.stderr.index("REFUSED:"))
        for event in current:
            self.assertIn(event["data"]["headline"], done.stderr)
        for event in history:
            self.assertNotIn(event["data"]["headline"], done.stderr, "history printed in full")

    def test_escaping_error_prints_by_the_rule(self):
        """A corrupt pending.json raises past main's handler after the drain: stderr shows this
        generation's events and names the history by the same rule, before the traceback."""
        fx = self.fixture()
        history, current = self.plant_both_sides(fx)
        dict(self._post_drain_refusals())["corrupt-journal"](fx)
        done = self.run_tool(fx, json_out=False)
        self.assertIn("JSONDecodeError", done.stderr, "fixture premise: the error escaped main")
        self.assertNotIn(done.returncode, (0, 2), "fixture premise: not a refusal")
        named = self._withheld_named(done.stderr)
        self.assertEqual(len(named), 1, f"the escaping error names no class:\n{done.stderr}")
        self.assertIn(f"HISTORY: {len(history)} event(s)", named[0])
        self.assertIn("--print-drained history", named[0])
        self.assertLess(done.stderr.index(named[0]), done.stderr.index("Traceback"))
        for event in current:
            self.assertIn(event["data"]["headline"], done.stderr)
        for event in history:
            self.assertNotIn(event["data"]["headline"], done.stderr, "history printed in full")

    def test_nothing_withheld_says_so(self):
        """Every drained event is this generation's and under the cap: the continue report and
        the attest report each say every drained event was printed, and name no class."""
        fx = self.fixture()
        current = [self.plant(fx, text=f"this generation's message {n}", at=ago(0.05 - n * 0.01))
                   for n in range(2)]
        none = "  withheld:    none: every drained event is printed above"
        for extra in ((), ("--attest",)):
            with self.subTest(run=" ".join(extra) or "continue"):
                report = self.report(fx, *extra)
                self.assertEqual(self._withheld_named(report), [none], report)
                for event in current:
                    self.assertIn(event["data"]["headline"], report)

    def test_unknown_born_at_prints_every_event_and_says_so(self):
        """A born row with no at: born_at is unknown, every drained event is eligible (the
        events dated before the fixture's real birth included), and the report says so."""
        fx = self.fixture()
        self.born(fx, None)
        history, current = self.plant_both_sides(fx)
        report = self.report(fx)
        unknown = [line for line in report.splitlines() if line.startswith("  born_at:     UNKNOWN (")]
        self.assertEqual(len(unknown), 1, f"the report does not say born_at is unknown:\n{report}")
        self.assertIn("every drained event is eligible to print, none is history", unknown[0])
        self.assertNotIn("withheld:    HISTORY", report)
        for event in history + current:
            self.assertIn(event["data"]["headline"], report)
        packet = json.loads((self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text())
        self.assertIs(packet["events"].get("drained_born_known"), False)
        self.assertEqual([e.get("id") for e in packet["events"].get("drained_events") or []],
                         [e["id"] for e in reversed(history + current)], "all of them, newest first")

    def test_date_only_born_row_bounds_the_drain_at_start_of_day(self):
        """born_at 2026-08-12, date-only, is 00:00:00Z that day. The start of the day and 05:00Z
        print (the fixture's timed 09:44:02Z would make both history); a second before
        midnight, and 01:00+02:00 (23:00Z the day before), are history."""
        fx = self.fixture()
        self.born(fx, "2026-08-12")
        at_start = self.plant(fx, text="at the start of the born day", at="2026-08-12T00:00:00Z")
        morning = self.plant(fx, text="the born day's morning", at="2026-08-12T05:00:00Z")
        history = [self.plant(fx, text="a second before the born day", at="2026-08-11T23:59:59Z"),
                   self.plant(fx, text="the day before, in another zone",
                              at="2026-08-12T01:00:00+02:00")]
        events = self.packet(fx)["events"]
        self.assertEqual([e.get("id") for e in events.get("drained_events") or []],
                         [morning["id"], at_start["id"]])
        self.assertEqual([(g.get("class"), g.get("count")) for g in events.get("drained_withheld") or []],
                         [("history", len(history))])
        self.assertIs(events.get("drained_born_known"), True)
        self.assertEqual(events.get("drained_born"), "2026-08-12")

    def test_undated_event_is_printed_never_hidden(self):
        """An event whose time does not read is never history and never dropped: the continue
        run prints it, and the attest that clears it prints it first."""
        fx = self.fixture()
        history, _current = self.plant_both_sides(fx)
        undated = self.plant(fx, text="a message whose time does not read", at="not-a-time")
        events = self.packet(fx)["events"]
        self.assertIn(undated["id"], self.spool_ids(fx), "fixture premise: drained and spooled")
        self.assertIn(undated["id"], [e.get("id") for e in events.get("drained_events") or []],
                      "an undated event was hidden")
        self.assertEqual(sum(g.get("count") or 0 for g in events.get("drained_withheld") or []),
                         len(history), "an undated event was counted as withheld")
        attest = self.report(fx, "--attest")
        self.assertIn("Status:        attested", attest)
        self.assertIn(undated["id"], attest, "the attest cleared an event it never showed")
        self.assertIn("a message whose time does not read", attest)

    # ---- sa.skeptic 235's review of the round, folded by talos-t101 ------------------------
    # c2-c10: each clause was correct at 5ae6e5ac0 and uncontrolled, since a realistic
    # regression kept all 91 methods green (review wf_f2df6e03-d6d, each confirmed 3 of 3;
    # findings in agents/talos/.tropo-capsule/workspace/t100/c3-round/review.json). One test and
    # one named control each. The clear-level cases drive clear_after_print directly over a
    # spool they write, as test_a_clear_without_the_spool_lock_keeps_the_spool does, and read
    # back through --print-drained --json, the command a report prints.

    class ClearInterrupted(Exception):
        """A clear that dies between its two writes, raised by a patched spool write."""

    @staticmethod
    def raw_at(n: int, at: str) -> dict:
        """One drained event as the spool holds it, timed `at`: dated before the fixture's
        born_at (FIXTURE_BORN) it is history."""
        return {"id": f"evt_c3f0000000000235_{n:08d}", "type": "tropo.message.sent", "time": at,
                "source_uid": "cdf9b3ad", "subject": PARTY,
                "data": {"from": "argus-a202", "headline": f"drained event {n} at {at}"}}

    def history_raw(self, first: int = 0) -> list:
        return [self.raw_at(first + n, at) for n, at in enumerate(self.HISTORY_AT)]

    def spool_holds(self, fx, events) -> None:
        """The spool holds exactly `events`, written through the real append."""
        activation = self.activation(fx)
        CC.delete_spool(fx.root, activation)
        CC.append_spool(fx.root, activation, {"new_events": list(events)})

    def clear(self, fx, named: dict, *, interrupt=None) -> None:
        """One clear_after_print that accounts for and moves exactly `named` (id -> class).
        interrupt="after": the spool's rewrite or unlink does its work, then the clear dies;
        interrupt="before": the clear dies before it touches the spool."""
        activation = self.activation(fx)
        packet = CC.Packet(agent=SLUG, generation=fx.gen, activation_run=activation)
        packet.accounted_to_clear = list(named)
        packet.named_to_move = dict(named)
        if interrupt is None:
            CC.clear_after_print(fx.root, packet)
            return
        spool = CC.spool_path(fx.root, activation)
        real_write, real_delete = CC.targets.atomic_write, CC.delete_spool

        def write(path, *args, **kwargs):
            if Path(path) != spool:
                return real_write(path, *args, **kwargs)
            if interrupt == "after":
                real_write(path, *args, **kwargs)
            raise self.ClearInterrupted(f"died {interrupt} the spool's rewrite")

        def delete(*args, **kwargs):
            if interrupt == "after":
                real_delete(*args, **kwargs)
            raise self.ClearInterrupted(f"died {interrupt} the spool's unlink")

        with patch.object(CC.targets, "atomic_write", write), \
                patch.object(CC, "delete_spool", delete), self.assertRaises(self.ClearInterrupted):
            CC.clear_after_print(fx.root, packet)

    def withheld_ids(self, fx) -> list:
        path = CC.withheld_path(fx.root, self.activation(fx))
        if not path.is_file():
            return []
        return [json.loads(line)["event"]["id"] for line in path.read_text().splitlines() if line.strip()]

    def print_class(self, fx, name: str) -> dict:
        """--print-drained NAME --json, as the report prints it: one JSON document."""
        code, out, err = self.main_in_process(
            fx, "--activation-run", self.run_dir(fx).relative_to(fx.root).as_posix(), "--json",
            "--print-drained", name)
        self.assertEqual(code, 0, out + err)
        try:
            return json.loads(out)   # ONE document, parsed whole
        except ValueError:
            self.fail(f"--print-drained {name} --json stdout is not one JSON document:\n{out}")

    def test_a_clear_interrupted_after_its_rewrite_keeps_the_named_lines(self):
        """c2: the clear appends a named line to the withheld file BEFORE it rewrites the spool
        (a line kept) or unlinks it (none kept). A clear that dies right after that write has
        already moved every named line, so the report's command still prints them all: in both
        files, never in neither."""
        for branch in ("replace", "unlink"):
            with self.subTest(branch=branch):
                fx = self.fixture()
                history = self.history_raw()
                kept = [self.raw_event("evt_c3f0000000000235_00000099", "kept for the next attest")
                        ] if branch == "replace" else []
                self.spool_holds(fx, history + kept)
                self.clear(fx, {e["id"]: "history" for e in history}, interrupt="after")
                self.assertEqual(self.spool_ids(fx), [e["id"] for e in kept],
                                 "fixture premise: the spool's rewrite ran before the clear died")
                doc = self.print_class(fx, "history")
                self.assertEqual(sorted(e["id"] for e in doc["events"]),
                                 sorted(e["id"] for e in history),
                                 "a clear that died after its rewrite lost the named lines")

    def test_a_later_clear_keeps_what_an_earlier_one_moved(self):
        """c3: the withheld file is appended to, never rewritten, whole or by class. A first
        attested attest moves two history events; a later one moves more HISTORY (a continue
        run spooled it meanwhile); a third moves an overflow class. Each report's command still
        prints everything its class ever moved. Moving the same class twice is what a per-class
        rewrite loses (sa.skeptic 238, finding 1: two different classes alone let it pass)."""
        fx = self.fixture()
        history = self.history_raw()
        over = [self.raw_event(f"evt_c3f0000000000235_0000001{n}", f"over the cap {n}") for n in range(2)]
        for batch, name in ((history[:2], "history"), (history[2:], "history"), (over, "overflow")):
            self.spool_holds(fx, batch)
            self.clear(fx, {e["id"]: name for e in batch})
        self.assertEqual(self.spool_ids(fx), [], "fixture premise: every clear emptied the spool")
        for name, expected in (("history", history), ("overflow", over)):
            doc = self.print_class(fx, name)
            self.assertEqual(sorted(e["id"] for e in doc["events"]), sorted(e["id"] for e in expected),
                             f"the {name} a clear moved is gone after a later clear")

    def test_print_drained_unions_the_spool_and_the_withheld_file(self):
        """c4: one class can sit in both files at once: an attest moved part of it, and a later
        continue run spooled more. The command prints all of it, from both files, which is the
        report's own count; reading the withheld file only when the spool lacks the class (ruling
        1's literal words) would print the spool's part alone. And beside a spool that is present
        and EMPTY (an attest moved everything and unlinked it; a later continue run whose drain
        failed appended nothing, which re-creates the file empty), the command still prints what
        was moved: an empty spool is not an empty class (sa.skeptic 238, finding 3)."""
        for state in ("the spool holds more of the class", "the spool is present and empty"):
            with self.subTest(state=state):
                fx = self.fixture()
                activation = self.activation(fx)
                history = self.history_raw()
                moved, spooled = (history[:2], history[2:]) if state.endswith("class") else (history, [])
                self.spool_holds(fx, moved)
                self.clear(fx, {e["id"]: "history" for e in moved})
                CC.append_spool(fx.root, activation, {"new_events": spooled})
                self.assertEqual(self.withheld_ids(fx), [e["id"] for e in moved], "fixture premise")
                self.assertEqual(CC.read_spool(fx.root, activation)["outcome"],
                                 "events" if spooled else "none", "fixture premise: the spool's state")
                doc = self.print_class(fx, "history")
                self.assertEqual((doc["count"], sorted(e["id"] for e in doc["events"])),
                                 (3, sorted(e["id"] for e in history)))
                sources = [CC.withheld_path(fx.root, activation)]
                if spooled:
                    sources.append(CC.spool_path(fx.root, activation))
                self.assertEqual(sorted(doc["sources"]),
                                 sorted(p.relative_to(fx.root).as_posix() for p in sources))

    def test_a_line_left_in_both_files_prints_once(self):
        """c5: a clear that dies after its move and before the spool's rewrite leaves each named
        line in both files, the state its docstring promises; the command prints each once, and
        its count is the class's size."""
        fx = self.fixture()
        history = self.history_raw()
        self.spool_holds(fx, history)
        self.clear(fx, {e["id"]: "history" for e in history}, interrupt="before")
        ids = sorted(e["id"] for e in history)
        self.assertEqual((sorted(self.spool_ids(fx)), sorted(self.withheld_ids(fx))), (ids, ids),
                         "fixture premise: every named line in both files")
        doc = self.print_class(fx, "history")
        self.assertEqual((doc["count"], sorted(e["id"] for e in doc["events"])), (3, ids),
                         "a line in both files was printed twice")

    def test_repeated_moves_print_each_event_once(self):
        """c6: every interrupted clear moves the named lines again, so after two interrupted
        clears and a completed one the withheld file holds each line three times and the spool
        none. The command prints each event once, from the withheld file alone. The premise's
        exact three copies pins the move as append-only on purpose (sa.skeptic 238's nit): a
        move that de-duplicated by id would change what this test sets up, and c3's controls
        guard that move directly."""
        fx = self.fixture()
        history = self.history_raw()
        named = {e["id"]: "history" for e in history}
        self.spool_holds(fx, history)
        for _ in range(2):
            self.clear(fx, named, interrupt="before")
        self.clear(fx, named)
        ids = sorted(e["id"] for e in history)
        self.assertEqual((self.spool_ids(fx), sorted(self.withheld_ids(fx))), ([], sorted(ids * 3)),
                         "fixture premise: three copies of each line, none left in the spool")
        doc = self.print_class(fx, "history")
        self.assertEqual((doc["count"], sorted(e["id"] for e in doc["events"])), (3, ids),
                         "a line moved three times was printed three times")

    def test_more_undated_events_than_the_cap_print_no_dated_one(self):
        """c7: the room left for dated events is clamped at zero. With more undated events than
        the cap, undated events fill it and every dated event is over it: none is printed from
        the far end of the list, and the overflow line counts all of them."""
        dated = [self.drained_at(n, f"2026-09-28T{10 + n:02d}:00:00Z") for n in range(5)]
        undated = [self.drained_at(20 + n, "garbage") for n in range(4)]
        with patch.object(CC, "DRAINED_PRINT_CAP", 3):
            bounded = self.bound(dated + undated)
        self.assertEqual([e["id"] for e in bounded["printed"]], [e["id"] for e in undated[:3]],
                         "the cap printed a dated event while undated ones filled it")
        self.assertEqual([(g["class"], g["count"], g["oldest"], g["newest"]) for g in bounded["withheld"]],
                         [("overflow", 6, dated[0]["time"], dated[-1]["time"])])

    def test_an_interrupt_after_the_drain_prints_what_it_consumed(self):
        """c8: the escaping path catches BaseException, not Exception. A KeyboardInterrupt (the
        agent presses Ctrl-C during the packet build) or a SystemExit after the drain consumed a
        message prints that message to stderr before it propagates, as a corrupt pending.json's
        JSONDecodeError does in test_escaping_error_prints_by_the_rule."""
        for raised in (KeyboardInterrupt, SystemExit):
            with self.subTest(raised=raised.__name__):
                fx = self.fixture()
                message = self.plant(fx, text=f"consumed before a {raised.__name__}")

                def interrupted(*args, **kwargs):
                    raise raised()

                out, err = io.StringIO(), io.StringIO()
                with patch.object(CC, "_continue_after_drain", interrupted), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                        self.assertRaises(raised):
                    CC.main(["--agent", SLUG, "--generation", fx.gen, "--studio", str(fx.root)])
                self.assertIn(message["id"], self.receipts(fx), "fixture premise: the drain consumed it")
                self.assertIn(f"consumed before a {raised.__name__}", err.getvalue(),
                              f"a {raised.__name__} after the drain hid what it consumed")

    def test_a_later_failed_drain_is_named_beside_spooled_events(self):
        """c9: a continue run drained a message into the spool, then a later continue run's drain
        failed. Attest prints the spooled message and says a LATER continue drain failed, so the
        report never reads as though the bus was read to the end. The malformed-spool case is
        test_a_failed_drain_is_named_beside_a_malformed_spool."""
        fx = self.fixture()
        message = self.plant(fx, text="drained into the spool before the bus went down")
        self.assertEqual(self.packet(fx)["events"]["drain_status"], "ok", "fixture premise")
        self.plant(fx, text="on the bus, never drained")
        tool = fx.root / "vault" / "tools" / "tropo-check-events.py"
        working = tool.read_text(encoding="utf-8")
        guard = 'if __name__ == "__main__":'
        self.assertEqual(working.count(guard), 1, "fixture premise: one main guard")
        tool.write_text(working.replace(guard, 'if __name__ == "__main__":\n'
                                        '    sys.stderr.write("the bus is down")\n'
                                        '    sys.exit(1)\n' + guard, 1), encoding="utf-8")
        self.assertEqual(self.packet(fx)["events"]["drain_status"], "failed", "fixture premise")
        tool.write_text(working, encoding="utf-8")
        self.assertEqual(self.spool_ids(fx), [message["id"]], "fixture premise: the spool holds it")
        report = self.report(fx, "--attest")
        self.assertIn("event(s) the continue drain consumed", report, "fixture premise: events outcome")
        self.assertIn("drained into the spool before the bus went down", report)
        drain = [line for line in report.splitlines() if line.startswith("  drain:")]
        self.assertEqual(len(drain), 1, report)
        self.assertIn("a LATER continue drain failed", drain[0])
        self.assertIn("did not read the bus (failed: the bus is down)", drain[0])

    def test_the_ids_attest_clears_and_moves_stay_off_the_packet(self):
        """c10: attest pops `named` (each named id with its class) and `accounted` (every id it
        clears) off the packet before either reader of the packet sees it, the --json output and
        recovery-packet.json: thousands of ids in a fresh clone would bloat both again. The
        review found `named` uncontrolled; `accounted`, its older sibling, is controlled here
        too. On every attest outcome that saves a packet, not only the emitted one: a degraded
        attest (the emitter fails, as in test_spool_outlives_a_degraded_attest) keeps its packet
        too, and popping only where the ids are used would leave them on it (sa.skeptic 238,
        finding 2)."""
        for outcome in ("attested", "attested-degraded"):
            with self.subTest(outcome=outcome):
                fx = self.fixture()
                self.plant_both_sides(fx)
                self.packet(fx)
                if outcome == "attested-degraded":
                    (fx.root / "vault" / "tools" / "tropo-emit-event.py").write_text(
                        "import sys\nsys.exit(1)\n", encoding="utf-8")
                attested = self.packet(fx, "--attest")
                self.assertEqual(attested.get("status"), outcome, "fixture premise")
                self.assertEqual([g["class"] for g in attested["events"]["drained_withheld"]],
                                 ["history"], "fixture premise: the attest named a class")
                saved = json.loads((self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text())
                for where, events in (("--json", attested["events"]),
                                      ("recovery-packet.json", saved["events"])):
                    for key in ("named", "accounted"):
                        self.assertNotIn(key, events, f"the attest's {key} ids are on the packet ({where})")

    class Stop(BaseException):
        """A BaseException that is neither a KeyboardInterrupt nor a SystemExit."""

    def test_an_interrupt_at_any_step_after_the_drain_loses_no_message(self):
        """argus-a204's 1915, on metis-g149's 1054 (sa.skeptic 238's window): the protection
        covers the whole window from the moment the drain consumed anything. Interrupted at
        each step between the drain and the report (a KeyboardInterrupt, then a bare
        BaseException), every consumed message is printed or in the spool, and the next
        recovery (continue, then attest) shows it."""
        steps = ("append_spool", "born_row", "bound_drained", "drained_command")
        for step, raised in itertools.product(steps, (KeyboardInterrupt, self.Stop)):
            with self.subTest(step=step, raised=raised.__name__):
                fx = self.fixture()
                message = self.plant(fx, text=f"consumed before a {raised.__name__} at {step}")
                real, calls = getattr(CC, step), []

                def interrupted(*args, **kwargs):
                    calls.append(1)
                    if len(calls) == 1:
                        raise raised()
                    return real(*args, **kwargs)

                out, err = io.StringIO(), io.StringIO()
                with patch.object(CC, step, interrupted), contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err), self.assertRaises(raised):
                    CC.main(["--agent", SLUG, "--generation", fx.gen, "--studio", str(fx.root)])
                self.assertEqual(calls[:1], [1], f"fixture premise: the run reached {step}")
                self.assertIn(message["id"], self.receipts(fx), "fixture premise: the drain consumed it")
                printed = message["data"]["headline"] in err.getvalue()
                spooled = message["id"] in self.spool_ids(fx)
                self.assertTrue(printed or spooled,
                                f"interrupted at {step}, the consumed message was neither printed "
                                f"nor spooled:\n{err.getvalue()}")
                self.packet(fx)
                self.assertIn(message["data"]["headline"], self.report(fx, "--attest"),
                              f"interrupted at {step}, the next recovery did not show the message")


class DecisionsWithText(C3Case):

    def _decisions(self, fx) -> dict:
        return CC.recent_decisions(fx.root, SLUG, {"party_uid": PARTY})

    def test_decision_shows_call_and_reason(self):
        fx = self.fixture()
        planted = {
            # G147's headline-free shape (evt_18a966e2925916eb_00000790).
            "decision": self.own(fx, "tropo.decision.made", {"call": "ship spec A",
                                 "reason": "verified", "made_by": "talos", "work": "f0151830c105"},
                                 at=ago(7)),
            "body-only": self.own(fx, "tropo.message.sent", {"body": "a body-only message"},
                                  at=ago(6)),
            "row-decision": self.own(fx, "tropo.list.row_changed", {
                "headline": "r3 dropped", "decision": {"call": "drop r3", "reason": "superseded",
                                                       "made_by": "talos"}}, at=ago(5)),
            "close": self.own(fx, "tropo.task.closed", {
                "headline": "f015aaaa0001 closed done by talos: a task",
                "resolution": "done-elsewhere"}, at=ago(4)),
            "ruling": self.own(fx, "tropo.ruling.recorded", {"words": "Ruled on the fold.",
                               "said_by": "mike", "recorded_by": "talos"}, at=ago(3)),
            "reply": self.own(fx, "tropo.message.replied", {"body": "a reply body"}, at=ago(2)),
            "broadcast": self.own(fx, "tropo.broadcast.crew", {"headline": "a crew broadcast"},
                                  at=ago(1)),
        }
        result = self._decisions(fx)
        texts = {item["id"]: item.get("text") for item in result["items"]}
        want = {"decision": "ship spec A — because verified", "body-only": "a body-only message",
                "row-decision": "drop r3 — because superseded",
                "close": "f015aaaa0001 closed done by talos: a task",
                "ruling": "Ruled on the fold.", "reply": "a reply body",
                "broadcast": "a crew broadcast"}
        self.assertEqual({name: texts.get(planted[name]["id"]) for name in want}, want)
        self.assertNotIn("unbuilt", json.dumps(result))

    def test_row_gestures_do_not_crowd_out_decisions(self):
        fx = self.fixture()
        keep = [self.own(fx, "tropo.decision.made", {"call": "one", "reason": "r"}, at=ago(20)),
                self.own(fx, "tropo.decision.made", {"call": "two", "reason": "r"}, at=ago(19)),
                self.own(fx, "tropo.message.sent", {"headline": "a message"}, at=ago(18))]
        for i in range(12):
            self.own(fx, "tropo.list.row_changed", {"headline": f"row r{i} changed"},
                     at=ago(10 - i * 0.5))
        items = self._decisions(fx)["items"]
        self.assertEqual({item["id"] for item in items}, {event["id"] for event in keep})

    def test_all_empty_reads_unavailable(self):
        fx = self.fixture()
        self.own(fx, "tropo.message.sent", {}, at=ago(1))
        result = self._decisions(fx)
        self.assertEqual((result["status"], result["outcome"]), ("unavailable", "empty-text"))

    def test_decision_outcomes_read_differently(self):
        lines = {}
        for name in ("found", "none", "absent", "unreadable", "empty"):
            fx = self.fixture()
            streams = fx.root / "vault" / "events" / "streams"
            if name == "found":
                self.own(fx, "tropo.decision.made", {"call": "c", "reason": "r"}, at=ago(1))
            elif name == "absent":
                shutil.rmtree(streams)
            elif name == "unreadable":
                (streams / "ffff000000000001.jsonl").mkdir()
            elif name == "empty":
                self.own(fx, "tropo.message.sent", {}, at=ago(1))
            lines[name] = CC.render_decisions(self._decisions(fx))[0]
        self.assert_frames_distinct(lines, empty="none", failures=("absent", "unreadable", "empty"))
        self.assertIn("ffff000000000001.jsonl", lines["unreadable"])

    def test_work_reference_carries_its_join_kind(self):
        fx = self.fixture()
        by_work = self.own(fx, "tropo.decision.made", {"call": "c", "reason": "r",
                           "work": "f0151830c105"}, at=ago(4))
        by_task = self.own(fx, "tropo.message.sent", {"headline": "t", "task_uid": "f015bbbb0001"},
                           at=ago(3))
        by_refs = self.own(fx, "tropo.message.sent", {"headline": "r", "refs": ["f015bbbb0002"]},
                           at=ago(2))
        by_subject = self.plant(fx, etype="tropo.message.sent", data={"headline": "s"},
                                sender=SLUG, source_uid=PARTY, source=f"/agents/{SLUG}",
                                subject="f015bbbb0003", stream="ccf55e8a79d5023d", at=ago(1),
                                into_stream=True)
        result = self._decisions(fx)
        joins = {item["id"]: {r["uid"]: r["join"] for r in item["references"]}
                 for item in result["items"]}
        self.assertEqual(joins[by_work["id"]].get("f0151830c105"), "work-reference")
        self.assertEqual(joins[by_task["id"]].get("f015bbbb0001"), "legacy-key")
        self.assertEqual(joins[by_refs["id"]].get("f015bbbb0002"), "legacy-key")
        self.assertEqual(joins[by_subject["id"]].get("f015bbbb0003"), "addressed-subject")
        rendered = "\n".join(CC.render_decisions(result))
        self.assertNotIn("about f015bbbb0003", rendered)
        self.assertIn("addressed to f015bbbb0003", rendered)


# ---------------------------------------------------------------------------
# AC5 — pipeline claims are bounded; commits are claimed in the crew's form.
# ---------------------------------------------------------------------------

class BoundedPipelineClaims(C3Case):

    def test_predecessor_run_is_history(self):
        fx = self.fixture()
        self.born(fx, ago(2))
        self.pipeline_run(fx, "dev-pipeline-f015d20e9bf8", [{"actor": SLUG, "ts": ago(5)}])
        position = CC.pipeline_position(fx.root, SLUG, fx.gen)
        self.assertEqual(position["outcome"], "history")
        history = position["run"]["history"]
        self.assertEqual(history["run_folder"], "vault/pipeline-runs/dev-pipeline-f015d20e9bf8")
        self.assertGreater(history["age_hours"], 4)
        done = subprocess.run([sys.executable, "-B", str(fx.root / "vault/tools/tropo-precompact-snapshot.py"),
                               "--agent", SLUG, "--generation", fx.gen, "--activation-run", RUN_REL,
                               "--trigger", "manual", "--studio", str(fx.root)],
                              cwd=str(fx.root), env=CCF.fixture_env(), capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL)
        snapshot = json.loads((self.run_dir(fx) / "continuation" / "precompact-snapshot.json").read_text())
        self.assertFalse(snapshot["pipeline_work"]["resolved"], done.stderr)
        self.assertTrue(snapshot["pipeline_work"]["history"])
        report = self.report(fx)
        snapshot_section = report[report.index("PRECOMPACT SNAPSHOT"):report.index("IDENTITY CARD")]
        self.assertIn("no current pipeline; history: vault/pipeline-runs/dev-pipeline-f015d20e9bf8",
                      snapshot_section)
        self.assertIn(" h ago", snapshot_section)

    def test_old_run_in_this_generation_is_history(self):
        fx = self.fixture()
        self.born(fx, ago(48))
        self.pipeline_run(fx, "dev-pipeline-old", [{"actor": SLUG, "ts": ago(30)}])
        work = PCS.current_pipeline_work(fx.root, SLUG, fx.gen)
        self.assertFalse(work["resolved"])
        self.assertIn("more than 24 h", work["history"]["bound"])

    def test_pipeline_outcomes_read_differently(self):
        lines = {}
        for name in ("current", "history", "none", "unavailable"):
            fx = self.fixture()
            self.born(fx, ago(3) if name == "current" else ago(2))
            if name == "current":
                self.pipeline_run(fx, "dev-pipeline-now", [{"actor": SLUG, "ts": ago(1)}])
            elif name == "history":
                self.pipeline_run(fx, "dev-pipeline-then", [{"actor": SLUG, "ts": ago(30)}])
            elif name == "unavailable":
                (fx.root / "vault" / "tools" / "tropo-precompact-snapshot.py").unlink()
            position = CC.pipeline_position(fx.root, SLUG, fx.gen)
            self.assertEqual(position["outcome"], name, position)
            lines[name] = CC.render_pipeline(position)
        self.assert_frames_distinct(lines, empty="none", failures=("unavailable",))

    def test_commits_carry_author_and_claim_the_crew_form(self):
        fx = self.fixture()
        mine = (f"{SLUG} {GEN}: the crew form", f"{SLUG.upper()} {GEN.lower()}: shouted",
                f"{SLUG}-{GEN.lower()}: the older form")
        others = (f"{SLUG} T40: a predecessor's", "no generation here")
        for subject in others[:1] + mine + others[1:]:
            fx.commit(subject)
        CCF.git(["commit", "--allow-empty", "-m", "someone: trailer only\n\n"
                 "Co-Authored-By: Claude <noreply@anthropic.com>"], fx.root)
        commits, outcome = CC.read_commits(fx.root, SLUG, fx.gen)
        self.assertEqual(outcome["state"], "found")
        self.assertEqual(sorted(c["subject"] for c in commits), sorted(mine))
        self.assertTrue(all(c["ownership"] == "self" and c["author"] == "fixture" for c in commits))
        for subject in others + ("someone: trailer only",):
            self.assertFalse(CC.commit_is_self(subject, SLUG, fx.gen), subject)

    def test_resolved_means_a_current_run(self):
        fx = self.fixture()
        self.born(fx, ago(2))
        self.pipeline_run(fx, "dev-pipeline-before", [{"actor": SLUG, "ts": ago(5)}])
        work = PCS.current_pipeline_work(fx.root, SLUG, fx.gen)
        self.assertFalse(work["resolved"])
        self.assertEqual(set(work["history"]) >= {"run_folder", "last_actor_event_ts",
                                                  "age_hours", "bound"}, True)
        self.assertNotEqual(CC.pipeline_position(fx.root, SLUG, fx.gen)["status"], "read")
        self.pipeline_run(fx, "dev-pipeline-now", [{"actor": SLUG, "ts": ago(1)}])
        work = PCS.current_pipeline_work(fx.root, SLUG, fx.gen)
        self.assertTrue(work["resolved"])
        self.assertEqual(CC.pipeline_position(fx.root, SLUG, fx.gen)["status"], "read")

    def test_the_current_run_is_found_behind_a_newer_one(self):
        fx = self.fixture()
        self.born(fx, ago(2))
        self.pipeline_run(fx, "dev-pipeline-y", [{"actor": SLUG, "ts": ago(1)}], mtime_hours_ago=0.9)
        self.pipeline_run(fx, "dev-pipeline-x", [{"actor": SLUG, "ts": ago(5)},
                                                 {"actor": "argus", "ts": ago(0.2)}],
                          mtime_hours_ago=0.1)
        work = PCS.current_pipeline_work(fx.root, SLUG, fx.gen)
        self.assertTrue(work["resolved"])
        self.assertEqual(work["run_folder"], "vault/pipeline-runs/dev-pipeline-y")

    def test_history_names_the_newest_action(self):
        fx = self.fixture()
        self.born(fx, ago(2))
        self.pipeline_run(fx, "dev-pipeline-newer-action", [{"actor": SLUG, "ts": ago(3)}],
                          mtime_hours_ago=5)
        self.pipeline_run(fx, "dev-pipeline-older-action", [{"actor": SLUG, "ts": ago(8)}],
                          mtime_hours_ago=0.5)
        work = PCS.current_pipeline_work(fx.root, SLUG, fx.gen)
        self.assertEqual(work["history"]["run_folder"], "vault/pipeline-runs/dev-pipeline-newer-action")

    def test_date_only_born_at_reads_as_start_of_day(self):
        fx = self.fixture()
        now = datetime.now(timezone.utc)
        # Today, and halfway between its midnight and now: inside the born day and inside
        # the 24-hour window at every hour. It used yesterday before 02:00 UTC, which put
        # `later` 24.5 h back at 01:30, past the window: red one hour a night
        # (sa.skeptic 227).
        day = now.date()
        start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        self.born(fx, day.isoformat())
        later = start + (now - start) / 2
        self.pipeline_run(fx, "dev-pipeline-today", [{"actor": SLUG, "ts": utc(later)}])
        self.pipeline_run(fx, "dev-pipeline-yesterday",
                          [{"actor": SLUG, "ts": utc(start - timedelta(minutes=1))}])
        work = PCS.current_pipeline_work(fx.root, SLUG, fx.gen)
        self.assertTrue(work["resolved"], work)
        self.assertEqual(work["run_folder"], "vault/pipeline-runs/dev-pipeline-today")
        self.assertTrue(work["born_at"]["date_only"])
        self.assertIn("date-only", CC.pipeline_sentence(work))

    def test_missing_born_at_never_reads_current(self):
        fx = self.fixture()
        self.born(fx, None)
        self.pipeline_run(fx, "dev-pipeline-recent", [{"actor": SLUG, "ts": ago(1)}])
        work = PCS.current_pipeline_work(fx.root, SLUG, fx.gen)
        self.assertFalse(work["resolved"])
        self.assertEqual(work["history"]["run_folder"], "vault/pipeline-runs/dev-pipeline-recent")
        self.assertIn("born_at unknown", CC.pipeline_sentence(work))

    def test_commit_outcomes_read_differently(self):
        lines = {}
        fx = self.fixture()
        lines["found"] = CC.render_commits(*CC.read_commits(fx.root, SLUG, fx.gen))[1]
        unborn = Path(tempfile.mkdtemp(prefix="c3-unborn-")).resolve()
        self.addCleanup(shutil.rmtree, unborn, True)
        CCF.git(["init", "-b", "main"], unborn)
        lines["none"] = CC.render_commits(*CC.read_commits(unborn, SLUG, fx.gen))[1]
        plain = Path(tempfile.mkdtemp(prefix="c3-no-git-")).resolve()
        self.addCleanup(shutil.rmtree, plain, True)
        lines["absent"] = CC.render_commits(*CC.read_commits(plain, SLUG, fx.gen))[1]
        broken = self.fixture()
        (broken.root / ".git" / "refs" / "heads" / "main").write_text("0123456789" * 4 + "\n")
        lines["failed"] = CC.render_commits(*CC.read_commits(broken.root, SLUG, broken.gen))[1]
        self.assert_frames_distinct(lines, empty="none", failures=("absent", "failed"))


# ---------------------------------------------------------------------------
# AC6 — the read list is complete and honest.
# ---------------------------------------------------------------------------

class ReadListComplete(C3Case):

    def _studio(self, fx, name, text="# studio memory\n") -> Path:
        path = fx.root / ".tropo-studio" / "memory" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _trail(self, fx, lines) -> Path:
        path = fx.root / "agents" / SLUG / ".tropo-capsule" / "memory" / "agent-memories.jsonl"
        path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        return path

    def _attested_continuation(self, fx) -> str:
        text = (self.run_dir(fx) / "continuation" / "attestation.md").read_text()
        return json.loads(text.splitlines()[1])["continuation_uid"]

    def _outstanding_after_attest(self, fx):
        identity = self.identity(fx)
        card = CC.identity_card(fx.root, SLUG, identity)
        read_list, _ = CC.derive_read_list(fx.root, SLUG, identity, card)
        uid = self._attested_continuation(fx)
        return (CC.reads_outstanding(fx.root, SLUG, read_list, identity, uid),
                CC.refresh_state(fx.root, SLUG, identity, uid)["status"])

    def test_studio_memory_is_read(self):
        fx = self.fixture()
        self._studio(fx, "memory-current.md")
        paths = [item["path"] for item in self.packet(fx)["read_list"]]
        memory = f"agents/{SLUG}/.tropo-capsule/memory/agent-memory.md"
        self.assertEqual(paths[paths.index(memory) + 1], ".tropo-studio/memory/memory-current.md")
        self._studio(fx, "memory.md")
        paths = [item["path"] for item in self.packet(fx)["read_list"]]
        self.assertEqual(paths[paths.index(memory) + 1], ".tropo-studio/memory/memory.md")
        self.packet(fx, "--attest")
        self.assertIn("source: .tropo-studio/memory/memory.md",
                      (self.run_dir(fx) / "continuation" / "attestation.md").read_text())

    def test_letter_is_optional_at_recovery(self):
        fx = self.fixture()
        self.set_lineage(fx, [{"t": "born", "gen": "T40", "at": "2026-08-01T00:00:00Z"},
                              {"t": "retired", "gen": "T40", "at": "2026-08-12T09:00:00Z"},
                              {"t": "born", "gen": fx.gen, "at": "2026-08-12T09:44:02Z",
                               "model": "fixture"}])
        letter = fx.root / "agents" / SLUG / "transfers" / "T40.md"
        letter.parent.mkdir(parents=True, exist_ok=True)
        letter.write_text("# T40 to T41\n", encoding="utf-8")
        packet = self.packet(fx)
        row = next(item for item in packet["read_list"] if item["path"] == "agents/talos/transfers/T40.md")
        self.assertTrue(row.get("optional"))
        self.assertIn("optional", row["why"])
        self.packet(fx, "--attest")
        attestation = (self.run_dir(fx) / "continuation" / "attestation.md").read_text()
        self.assertNotIn("source: agents/talos/transfers/T40.md", attestation)
        self.assertNotIn("agents/talos/transfers/T40.md", fx.broadcasts()[-1]["data"]["attested_sources"])
        letter.write_text("# T40 to T41, changed after attest\n", encoding="utf-8")
        self.assertEqual(self._outstanding_after_attest(fx), (0, "fresh"))
        letter.unlink()
        self.assertEqual(self._outstanding_after_attest(fx), (0, "fresh"))

    def test_session_trail_since_born_at(self):
        fx = self.fixture()   # born 2026-08-12T09:44:02Z
        self._trail(fx, [
            {"at": "2026-08-13T10:00:00Z", "text": "argus shape, this generation", "generation": GEN},
            {"ts": "2026-08-13T11:00:00Z", "note": "talos shape, this generation", "generation": GEN},
            {"ts": "2026-08-14T09:00:00Z", "text": "metis shape, this generation", "generation": GEN},
            {"ts": "2026-08-11T09:00:00Z", "note": "the predecessor's line", "generation": "T40"},
            {"ts": "2026-08-12T12:00:00Z", "note": "no generation field, after born_at"},
            {"ts": "2026-08-12T08:00:00Z", "note": "no generation field, before born_at"},
        ])
        packet = self.packet(fx)
        trail = next(item for item in packet["read_list"] if item.get("role") == "trail")
        self.assertEqual([line["text"] for line in trail["lines"]],
                         ["argus shape, this generation", "talos shape, this generation",
                          "metis shape, this generation", "no generation field, after born_at"])
        report = self.report(fx)
        self.assertIn("metis shape, this generation", report)
        self.assertNotIn("the predecessor's line", report)
        self.assertNotIn("before born_at", report)

    def test_memory_sources_read_differently(self):
        studio_lines, trail_lines = {}, {}
        for name in ("present", "absent", "unreadable"):
            fx = self.fixture()
            if name == "present":
                self._studio(fx, "memory.md")
            elif name == "unreadable":
                (fx.root / ".tropo-studio" / "memory" / "memory.md").mkdir(parents=True)
            packet = CC.Packet(read_list=CC.derive_read_list(fx.root, SLUG, self.identity(fx),
                               CC.identity_card(fx.root, SLUG, self.identity(fx)))[0])
            rendered = CC.render_read_list(packet)
            studio_lines[name] = next(line for line in rendered if ".tropo-studio/memory/" in line)
        for name in ("found", "none", "absent", "unreadable"):
            fx = self.fixture()
            log = fx.root / "agents" / SLUG / ".tropo-capsule" / "memory" / "memories.jsonl"
            if name == "found":
                self._trail(fx, [{"ts": "2026-08-13T10:00:00Z", "note": "mine", "generation": GEN}])
            elif name == "none":
                self._trail(fx, [{"ts": "2026-08-01T10:00:00Z", "note": "older", "generation": "T40"}])
            elif name == "unreadable":
                log.mkdir()
            trail = CC.session_trail(fx.root, SLUG, self.identity(fx))
            self.assertEqual(trail["outcome"], name, trail)
            trail_lines[name] = CC.render_trail(trail)[0]
        self.assert_frames_distinct(studio_lines, failures=("absent", "unreadable"))
        self.assertIn("UNREADABLE", studio_lines["unreadable"])
        self.assert_frames_distinct(trail_lines, empty="none", failures=("absent", "unreadable"))

    def test_trail_is_shown_not_attested(self):
        fx = self.fixture()
        log = self._trail(fx, [{"ts": "2026-08-13T10:00:00Z", "note": "mine", "generation": GEN}])
        self.packet(fx)
        self.assertEqual(self.packet(fx, "--attest")["status"], "attested")
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": "2026-08-13T11:00:00Z", "note": "appended after attest",
                                     "generation": GEN}) + "\n")
        self.assertEqual(self._outstanding_after_attest(fx), (0, "fresh"))
        self.assertNotIn(log.relative_to(fx.root).as_posix(),
                         fx.broadcasts()[-1]["data"]["attested_sources"])

    def test_studio_index_drift_is_named(self):
        fx = self.fixture()
        index = self._studio(fx, "memory.md")
        self.packet(fx)
        self.assertEqual(self.packet(fx, "--attest")["status"], "attested")
        index.write_text("# studio memory, written by a crewmate after the attest\n", encoding="utf-8")
        outstanding, _state = self._outstanding_after_attest(fx)
        self.assertEqual(outstanding, 1, "only the studio index changed since the attest")
        packet = self.packet(fx)
        self.assertEqual(packet["status"], "continued-pending-attest")
        row = next(item for item in packet["read_list"] if item["path"] == ".tropo-studio/memory/memory.md")
        self.assertEqual(row.get("outstanding"), "changed since the last attest")
        self.assertIn("outstanding: .tropo-studio/memory/memory.md (changed since the last attest)",
                      self.report(fx))

    def test_trail_selects_by_generation(self):
        fx = self.fixture(gen="T98")
        self.set_lineage(fx, [{"t": "born", "gen": "T97", "at": "2026-09-27T23:40:18Z"},
                              {"t": "retired", "gen": "T97", "at": "2026-09-28T01:40:00Z"},
                              {"t": "born", "gen": "T98", "at": "2026-09-28T01:46:49Z",
                               "model": "fixture"}])
        lines = ([{"ts": "2026-09-28", "note": f"T97 line {i}", "generation": "T97"} for i in range(6)]
                 + [{"ts": "2026-09-28", "note": f"T98 line {i}", "generation": "T98"} for i in range(4)])
        self._trail(fx, lines)
        trail = CC.session_trail(fx.root, SLUG, self.identity(fx))
        self.assertEqual([line["text"] for line in trail["lines"]], [f"T98 line {i}" for i in range(4)])

    def test_trail_names_lines_it_cannot_bound(self):
        fx = self.fixture()   # born 2026-08-12T09:44:02Z, a timed stamp
        self._trail(fx, [{"ts": "2026-08-12", "note": "date-only, on the birth day"},
                         {"ts": "2026-08-13T10:00:00Z", "note": "after born_at"}])
        trail = CC.session_trail(fx.root, SLUG, self.identity(fx))
        self.assertEqual([line["text"] for line in trail["unplaced"]], ["date-only, on the birth day"])
        self.assertEqual([line["text"] for line in trail["lines"]], ["after born_at"])
        self.assertIn("CANNOT PLACE", "\n".join(CC.render_trail(trail)))
        self.born(fx, None)
        trail = CC.session_trail(fx.root, SLUG, self.identity(fx))
        self.assertEqual(trail["lines"], [])
        self.assertEqual(len(trail["unplaced"]), 2)


# ---------------------------------------------------------------------------
# AC7 — recovery says unknown when it cannot know.
# ---------------------------------------------------------------------------

class UnknownIsUnknown(C3Case):
    CU = "a-continuation"
    NO_ATTEMPT = {"present": False, "source": None, "record": None, "path": None}
    ATTEMPT = {"present": True, "source": "activation-run", "path": "p",
               "record": {"outcome": "failed", "attempted_at": "2026-09-28T01:00:00Z"}}

    def test_no_evidence_reads_unknown(self):
        fx = self.fixture()
        self.packet(fx)
        self.assertEqual(self.packet(fx, "--attest")["status"], "attested")
        data = fx.broadcasts()[-1]["data"]
        self.assertEqual(data["continuation_kind"], "unknown")
        self.assertIn("compaction not determinable", data["headline"])
        self.assertNotIn("NO compaction detected", data["headline"])
        self.assertIn("neither a precompact snapshot nor an attempt record", data["kind_evidence"])

    def test_evidence_still_decides(self):
        fresh = {"present": True, "data": {"written_at": "2026-09-28T01:00:00Z", "trigger": "auto"}}
        consumed = {"present": True, "data": {"written_at": "2026-09-27T01:00:00Z", "trigger": "auto",
                                              "consumed_by": "an-earlier-continuation"}}
        self.assertEqual(CC.continuation_kind(fresh, self.NO_ATTEMPT, self.CU)["kind"], "compaction")
        self.assertEqual(CC.continuation_kind(consumed, self.NO_ATTEMPT, self.CU)["kind"], "resume")
        for snapshot in ({"present": False, "reason": "no snapshot"}, consumed):
            kind = CC.continuation_kind(snapshot, self.ATTEMPT, self.CU)
            self.assertEqual(kind["kind"], "unknown")
            self.assertIn("failed", kind["why"])
            self.assertIn("2026-09-28T01:00:00Z", kind["why"])
        self.assertIn("neither", CC.continuation_kind({"present": False}, self.NO_ATTEMPT, self.CU)["why"])

    def test_attempt_record_reaches_the_broadcast(self):
        fx = self.fixture()
        attempt = self.run_dir(fx) / "continuation" / "precompact-attempt.json"
        attempt.parent.mkdir(parents=True, exist_ok=True)
        attempt.write_text(json.dumps({"outcome": "in-progress",
                                       "attempted_at": "2026-09-28T02:02:02Z"}), encoding="utf-8")
        self.packet(fx)
        self.assertEqual(self.packet(fx, "--attest")["status"], "attested")
        data = fx.broadcasts()[-1]["data"]
        self.assertEqual(data["continuation_kind"], "unknown")
        self.assertIn("in-progress", data["kind_evidence"])
        self.assertIn("2026-09-28T02:02:02Z", data["kind_evidence"])


# ---------------------------------------------------------------------------
# AC8 — running operations are read from their handles.
# ---------------------------------------------------------------------------

#: agents/sa/sa.suite-health/activation-log/007-metis-g117-record.md, :25-41 (abridged in the
#: [DONE] texts; the shape kept): [DONE] lines, [SHUTDOWN], then parent dispositions.
MID_FILE_SHUTDOWN = (
    "# sa.suite-health — Activation Record 007\n\n"
    "[PENDING] test_distiller\n[PENDING] test_distiller_edge\n\n"
    "[DONE] test_distiller — INSTRUMENT-ROT — fix-size: multi-file\n"
    "[DONE] family complete — 5 suites: 0 FIXED-SINCE, 5 INSTRUMENT-ROT\n"
    "[SHUTDOWN]\n\n"
    "[RATIFIED] metis-g117, 2026-09-03 — all five accepted as classified: one root "
    "(`_RootFactory.manifest_root` writes `uid:` where lib/segment.py has required `vault_uid:` "
    "since 52d7a9b71), copy-pasted across the family and shared with records 013's two fixtures, "
    "compounded by three unguarded absolute imports. Mechanical, spawner takes them.\n\n"
    "[FINDING — one this family could not see about itself] While these suites ran, the SHARED "
    "checkout's .git/config was overwritten with a fixture's identity: core.bare=true, "
    "core.hookspath=<temp dir>, user.name=\"Distiller Fixture\". Every git operation on the "
    "machine failed for every agent until the spawner restored the config by hand.\n")
#: commission-quickref.md:116's LIVE-CHANNEL [RESPONSE] line, with the task still running.
RESPONSE_NAMES_SHUTDOWN = ("# rec\n\n[QUERY] Boot complete. What are my termination instructions?\n"
                           "[RESPONSE] Terminate on [SHUTDOWN] only.\n\n"
                           "[PENDING] the task\n[IN-PROGRESS] the task — picked up 10:00\n")
#: agents/sa/sa.cold-boot/activation-log/212-argus-a177-record.md:10-13.
FAILED_THEN_SHUTDOWN = ("# rec\n\n[PENDING] Review the retirement letter for a fresh A178 session.\n\n"
                        "[FAILED] Parent stopped this optional handoff audit at its five-minute "
                        "bounded-review limit; no independent verdict was returned.\n"
                        "[SHUTDOWN] Interrupted by parent; no running work is transferred to A178.\n")
#: agents/sa/sa.board-agent/activation-log/001-vela-v50-record.md:1-18 (abridged lines 3-4).
MODE_B_NO_DONE = ("# sa.board-agent — Activation Record 001\n*Spawned by: vela-v50 | Date: 2026-05-22*\n\n"
                  "---\n\n[PENDING] Render Vela V50 boot-board with five lenses.\n\nboard_filter:\n"
                  "  owner_prefix: vela\n\n"
                  "[RESPONSE] Terminate after [DONE]. Batch run; single-shot dispatch.\n")
#: commission-quickref.md:151-158, a markers-bearing note that is NOT a record.
QUICKREF_MARKERS = ("[QUERY] Boot complete — [domain loaded]. What are my termination instructions?\n"
                    "[RESPONSE] Terminate on [SHUTDOWN] only.  ← spawner writes this\n\n"
                    "[PENDING] Task description — specific instructions\n"
                    "[IN-PROGRESS] Task description — picked up HH:MM\n"
                    "[DONE] Task description — result summary. Issues: none.\n"
                    "[FAILED] Task description — what went wrong\n"
                    "[SHUTDOWN] — agent terminates on next poll\n")
#: The three closed-without-done shapes: 150-argus-a61 (four [PENDING], [SHUTDOWN] at :70),
#: 082-argus-a66 ([IN-PROGRESS] at :8, [SHUTDOWN] at :60 and :255), 021-argus-a123 (no
#: task-status line, [SHUTDOWN] at :45); their marker lines.
CLOSED_WITHOUT_DONE = {
    "150-argus-a61": ("[RESPONSE] Terminate after [DONE]. Batch run.\n\n[PENDING] Read minimally.\n"
                      "[PENDING] Execute the stranger-user gesture.\n[PENDING] Simulate drift.\n"
                      "[PENDING] Final [DONE] message: four sections.\n\n[SHUTDOWN]\n"),
    "082-argus-a66": ("[RESPONSE] Terminate after [DONE]. Batch run.\n\n[IN-PROGRESS] **R3 lens**\n\n"
                      "[SHUTDOWN] — agent terminates after writing consolidated [DONE].\n\n"
                      "[SHUTDOWN] sa.skeptic-082 terminating per [RESPONSE] batch-mode instructions.\n"),
    "021-argus-a123": ("[QUERY] Boot complete — domain loaded.\n[RESPONSE] (spawner argus-a123)\n"
                       "[WORK] Executed 2026-07-02, in order:\n"
                       "[SHUTDOWN] Groom complete; snapshot byte-verified.\n"),
}
#: playbook-runs/agent-retire-vela-v63-2026-07-05/run.jsonl.
RETIRE_RUN = "\n".join(json.dumps(row) for row in [
    {"event": "run_created", "run_uid": "vela-v63-retire", "playbook": "agent-retire",
     "agent": "vela", "generation": "V63", "timestamp": "2026-07-05", "status": "active"},
    {"event": "milestone_fired", "milestone": "Signal Secured", "group": "Group 0", "timestamp": "2026-07-05"},
    {"event": "milestone_fired", "milestone": "Retirement Complete", "group": "Group 4",
     "timestamp": "2026-07-05", "run_status": "complete"}]) + "\n"
#: playbook-runs/agent-activation-argus-A126-2026-07-05/run.jsonl:8, compact JSON.
COMPACT_COMPLETE = ('{"event":"run_created","run_uid":"a1b2c3d4","agent":"argus","generation":"A126"}\n'
                    '{"event":"milestone_fired","milestone":"Agent Active","group":"Group 5",'
                    '"timestamp":"2026-07-05T15:36:37Z","run_status":"complete"}\n')


class OperationHandles(C3Case):

    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp(prefix="c3-handles-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)

    def record(self, name, text, cls="sa.skeptic") -> str:
        rel = f"agents/sa/{cls}/activation-log/{name}"
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_text(text, encoding="utf-8")
        return rel

    def read(self, rel) -> dict:
        return operation_handles.read(self.root, rel)

    def test_mid_file_shutdown_is_finished(self):
        rel = self.record("007-metis-g117-record.md", MID_FILE_SHUTDOWN)
        tail = MID_FILE_SHUTDOWN.split("[SHUTDOWN]\n", 1)[1]
        self.assertGreater(len(tail.encode()), 400, "fixture premise: >400 bytes after [SHUTDOWN]")
        result = self.read(rel)
        self.assertEqual((result["state"], result["format"]), ("finished", "sa-activation-record"))
        self.assertIn("[DONE] family complete", result["evidence_line"])

    def test_response_line_is_not_a_shutdown(self):
        self.assertEqual(self.read(self.record("100-x-record.md", RESPONSE_NAMES_SHUTDOWN))["state"],
                         "open")

    def test_the_last_status_line_decides(self):
        cases = {"finished": "[PENDING] t\n[DONE] t — done\n",
                 "open": "[PENDING] t\n[DONE] t — done\n[IN-PROGRESS] t — again\n",
                 "failed": "[PENDING] t\n[FAILED] t — broke\n"}
        for want, text in cases.items():
            with self.subTest(want=want):
                self.assertEqual(self.read(self.record(f"{want}-record.md", text))["state"], want)

    def _boot_run(self, *gesture):
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-boot-run.py"),
                               "--studio", str(self.root), *gesture,
                               "--agent", "argus", "--generation", "A999"],
                              cwd=str(self.root), env=CCF.fixture_env(), capture_output=True,
                              text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_boot_run_is_read_to_completion(self):
        (self.root / "vault").mkdir()
        (self.root / "agents").mkdir(exist_ok=True)
        self._boot_run("open")
        folders = sorted((self.root / "playbook-runs").glob("agent-activation-argus-A999-*"))
        self.assertEqual(len(folders), 1, "fixture premise: the real tool wrote one run folder")
        folder = folders[0].relative_to(self.root).as_posix()
        for handle in (folder, f"{folder}/run.jsonl"):
            self.assertEqual(self.read(handle)["state"], "open", handle)
        self._boot_run("close")
        for handle in (folder, f"{folder}/run.jsonl"):
            result = self.read(handle)
            self.assertEqual((result["state"], result["format"]), ("finished", "boot-run"), handle)
            self.assertIn('"run_status": "complete"', result["evidence_line"])

    def test_other_formats_are_unrecognised_never_guessed(self):
        walk = self.root / "playbook-runs/release-cold-boot-walk-2026-09-01/run.jsonl"
        walk.parent.mkdir(parents=True)
        walk.write_text('{"event": "run_created"}\n{"run_status": "complete"}\n')
        state = self.root / "vault/pipeline-runs/dev-pipeline-x/run.state.json"
        state.parent.mkdir(parents=True)
        state.write_text('{"run_status": "complete"}')
        note = self.root / "notes/plain.md"
        note.parent.mkdir(parents=True)
        note.write_text("a plain note\n")
        markers = self.root / "agents/sa/commission-quickref-copy.md"
        markers.parent.mkdir(parents=True, exist_ok=True)
        markers.write_text(QUICKREF_MARKERS)
        retire = self.root / "playbook-runs/agent-retire-vela-v63-2026-07-05/run.jsonl"
        retire.parent.mkdir(parents=True)
        retire.write_text(RETIRE_RUN)
        for handle in ("playbook-runs/release-cold-boot-walk-2026-09-01/run.jsonl",
                       "vault/pipeline-runs/dev-pipeline-x/run.state.json", "18012345678",
                       "notes/plain.md", "agents/sa/commission-quickref-copy.md",
                       "playbook-runs/agent-retire-vela-v63-2026-07-05",
                       "playbook-runs/agent-retire-vela-v63-2026-07-05/run.jsonl"):
            with self.subTest(handle=handle):
                result = self.read(handle)
                self.assertEqual((result["state"], result["format"]), ("unrecognised", None))
                self.assertIn(handle, result["evidence_line"])

    def test_a_missing_or_unreadable_handle_is_never_finished(self):
        self.assertEqual(self.read("agents/sa/sa.skeptic/activation-log/404-nobody-record.md")["state"],
                         "absent")
        (self.root / "agents/sa/sa.skeptic/activation-log/500-dir-record.md").mkdir(parents=True)
        result = self.read("agents/sa/sa.skeptic/activation-log/500-dir-record.md")
        self.assertEqual(result["state"], "unreadable")
        self.assertIn("Error", result["evidence_line"])
        run = self.root / "playbook-runs/agent-activation-argus-A5-2026-07-05/run.jsonl"
        run.mkdir(parents=True)
        result = self.read("playbook-runs/agent-activation-argus-A5-2026-07-05")
        self.assertEqual(result["state"], "unreadable")

    def test_recovery_prints_each_handle_state_distinctly(self):
        fx = self.fixture()
        handles = {
            "finished": self.sa_record(fx, "701-record.md", "[PENDING] t\n[DONE] t\n"),
            "failed": self.sa_record(fx, "702-record.md", FAILED_THEN_SHUTDOWN),
            "closed-without-done": self.sa_record(fx, "703-record.md", CLOSED_WITHOUT_DONE["150-argus-a61"]),
            "open": self.sa_record(fx, "704-record.md", RESPONSE_NAMES_SHUTDOWN),
            "absent": "agents/sa/sa.skeptic/activation-log/705-record.md",
            "unreadable": "agents/sa/sa.skeptic/activation-log/706-record.md",
            "unrecognised": "notes/not-an-operation.md",
        }
        (fx.root / handles["unreadable"]).mkdir(parents=True)
        rows = [{"item_id": f"r{i}", "item_text": state, "item_rank": i, "item_status": "waiting",
                 "item_handle": handle} for i, (state, handle) in enumerate(handles.items(), 1)]
        self.working_list(fx, rows)
        report = self.report(fx)
        lines = {}
        for state, handle in handles.items():
            line = next((line for line in report.splitlines() if f"handle {handle}:" in line), None)
            self.assertIsNotNone(line, f"the report prints no state beside the {state} handle")
            lines[state] = line.split(": ", 1)[1]
            if state == "finished":
                self.assertNotIn("check before re-running", line)
            else:
                self.assertIn("check before re-running", line)
        self.assert_frames_distinct(lines)
        packet = json.loads((self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text())
        states = {r["item_text"]: (r.get("handle_state") or {}).get("state")
                  for r in packet["working_position"]["working_todo"]["items"]}
        self.assertEqual(states, {state: state for state in handles})

    def test_failure_then_shutdown_reads_failed(self):
        result = self.read(self.record("212-argus-a177-record.md", FAILED_THEN_SHUTDOWN, "sa.cold-boot"))
        self.assertEqual(result["state"], "failed")
        self.assertIn("[FAILED] Parent stopped", result["evidence_line"])

    def test_response_naming_done_is_not_done(self):
        result = self.read(self.record("001-vela-v50-record.md", MODE_B_NO_DONE, "sa.board-agent"))
        self.assertEqual(result["state"], "open")

    def test_a_quiet_handle_stays_open(self):
        rel = self.record("300-quiet-record.md", "[PENDING] t\n[IN-PROGRESS] t — started\n")
        run = self.root / "playbook-runs/agent-activation-argus-A7-2026-07-01/run.jsonl"
        run.parent.mkdir(parents=True)
        run.write_text('{"event": "run_created", "run_uid": "a1"}\n')
        days_ago = time.time() - 9 * 86400
        for path in (self.root / rel, run):
            os.utime(path, (days_ago, days_ago))
        self.assertEqual(self.read(rel)["state"], "open")
        self.assertEqual(self.read("playbook-runs/agent-activation-argus-A7-2026-07-01")["state"], "open")

    def test_handles_resolve_under_the_root(self):
        outside = Path(tempfile.mkdtemp(prefix="c3-outside-")).resolve()
        self.addCleanup(shutil.rmtree, outside, True)
        record = outside / "agents/sa/sa.skeptic/activation-log/999-record.md"
        record.parent.mkdir(parents=True)
        record.write_text("[PENDING] t\n[DONE] t\n")
        climbing = os.path.relpath(record, self.root)
        self.assertTrue(climbing.startswith(".."), "fixture premise: a '../' handle")
        for handle in (str(record), climbing):
            result = self.read(handle)
            self.assertEqual(result["state"], "unrecognised", handle)
        for rel in ("agents/sa/sa.skeptic/activation-log/404-record.md", "nothing/here.md", str(record)):
            self.assertEqual(set(self.read(rel)), {"state", "format", "evidence_line"})

    def test_a_compact_complete_row_reads_finished(self):
        run = self.root / "playbook-runs/agent-activation-argus-A126-2026-07-05/run.jsonl"
        run.parent.mkdir(parents=True)
        run.write_text(COMPACT_COMPLETE)
        self.assertEqual(self.read("playbook-runs/agent-activation-argus-A126-2026-07-05")["state"],
                         "finished")

    def test_shutdown_without_done_is_not_finished(self):
        for name, text in CLOSED_WITHOUT_DONE.items():
            with self.subTest(record=name):
                result = self.read(self.record(f"{name}-record.md", text))
                self.assertEqual(result["state"], "closed-without-done")
                last = [line for line in text.splitlines() if line.startswith("[SHUTDOWN]")][-1]
                self.assertIn(last.strip()[:40], result["evidence_line"])

    def test_a_waiting_row_without_a_handle_says_so(self):
        fx = self.fixture()
        self.working_list(fx, [{"item_id": "r1", "item_text": "waits on nothing named",
                                "item_rank": 1, "item_status": "waiting"},
                               {"item_id": "r2", "item_text": "an open row", "item_rank": 2}])
        report = self.report(fx)
        r1 = report[report.index("r1 ["):report.index("r2 [")]
        self.assertIn(operation_handles.NO_HANDLE, r1)
        r2 = report[report.index("r2 ["):report.index("open work:")]
        self.assertNotIn("handle", r2)
        packet = json.loads((self.run_dir(fx) / "continuation" / "recovery-packet.json").read_text())
        items = packet["working_position"]["working_todo"]["items"]
        self.assertEqual(items[0].get("handle_sentence"), operation_handles.NO_HANDLE)
        self.assertNotIn("handle_sentence", items[1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
