"""f015389f50fe: an agent's crew broadcast and ack are delivered like its messages, and no sender of one writes it twice.

Argus A228, evt_b51c083be28ac6fe_00004128. Placement: v1.106 after item 3 (Metis G163, evt_18a966e2925916eb_00002925).
Red before any product edit. The two-clone fixture is item 10's; the emit command runs its own main() and delivery.

    python3 -B -m pytest vault/tools/tests/test_broadcast_delivery_f015389f50fe.py
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import delivery  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fixture = _load("broadcast_delivery_fixture", Path(__file__).with_name("test_send_is_sent_f015b9c72cd2.py"))
World, STREAM, write, commit, git = fixture.World, fixture.STREAM, fixture.write, fixture.commit, fixture.git
AGENT_TYPES = ("tropo.broadcast.crew", "tropo.message.acked")


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def run_command(world, monkeypatch, capsys, *args, source="/agents/talos"):
    """The command's own main(); only the identity lookup and the event writer are stood in."""
    emit = _load("broadcast_delivery_emit", TOOLS / "tropo-emit-event.py")

    def written(*_args, **_kwargs):
        write(world.here, STREAM, json.dumps({"id": "evt_cli", "source": source}) + "\n")
        return {"id": "evt_cli", "time": "2026-12-16T00:00:00Z", "writer_instance_uid": "aaaaaaaaaaaaaaaa"}

    emit.VAULT_ROOT = world.here
    monkeypatch.setattr(emit, "_resolve_identity_by_name", lambda name: "aaaa00000001")
    monkeypatch.setattr(emit, "emit", written)
    who = ["--as", "talos"] if source.startswith("/agents/") else ["--source-uid", "aaaa00000002"]
    monkeypatch.setattr(sys, "argv", ["tropo-emit-event.py", "--source", source, *who, "--lifecycle", "ephemeral", *args])
    code = emit.main()
    said = capsys.readouterr().err.strip().splitlines()
    return code, (said[-1] if said else "")


def refuse_pushes(world):
    hook = world.origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)


def held_by_origin(world):
    git(world.elsewhere, "fetch", "-q")
    return '"evt_cli"' in git(world.elsewhere, "show", f"origin/main:{STREAM}")


@pytest.mark.parametrize("kind", AGENT_TYPES)
def test_an_agents_broadcast_or_ack_is_on_origin_when_the_command_returns(world, monkeypatch, capsys, kind):
    code, last = run_command(world, monkeypatch, capsys, "--type", kind)
    assert (code, last) == (0, delivery.SENT) and held_by_origin(world)


@pytest.mark.parametrize("kind", AGENT_TYPES)
@pytest.mark.parametrize("how", ["--no-push", "refused"])
def test_one_that_is_not_on_origin_says_so_and_exits_13(world, monkeypatch, capsys, kind, how):
    if how == "refused":
        refuse_pushes(world)
    code, last = run_command(world, monkeypatch, capsys, "--type", kind, *(["--no-push"] if how == "--no-push" else []))
    assert code == 13 and last.startswith("NOT SENT") and not held_by_origin(world), (code, last)


def test_a_tool_sources_broadcast_is_neither_committed_nor_pushed(world, monkeypatch, capsys):
    before = git(world.here, "rev-parse", "HEAD")
    code, _last = run_command(world, monkeypatch, capsys, "--type", "tropo.broadcast.crew",
                              source="/tools/tropo-studio-status")
    assert code == 0 and git(world.here, "rev-parse", "HEAD") == before and not held_by_origin(world)


def test_a_broadcast_over_a_mixed_commit_carries_nothing_and_says_so(world, monkeypatch, capsys):
    world.grant()
    theirs = world.theirs(notes__report="A report beside the event.\n")
    code, last = run_command(world, monkeypatch, capsys, "--type", "tropo.broadcast.crew")
    assert code == 13 and last.startswith("NOT SENT") and not world.on_origin(theirs), (code, last)


# ------------------------------------------------------------------------------------------------------------------ #
# The senders that call the command and read its exit code. A refused delivery has still WRITTEN the event.
# ------------------------------------------------------------------------------------------------------------------ #

class Written:
    """Stands in for the emit command: the event is in the stream; the exit code is 13 after a refused delivery."""

    def __init__(self, root, code=13):
        self.root, self.calls, self.code = root, [], code

    def __call__(self, argv, *_args, **_kwargs):
        argv = [str(part) for part in argv]
        flag = {name: argv[argv.index(name) + 1] for name in ("--type", "--data", "--subject", "--source")
                if name in argv}
        event_id = f"evt_aaaaaaaaaaaaaaaa_{len(self.calls) + 1:08d}"
        write(self.root, STREAM, json.dumps({"id": event_id, "event_uid": event_id, "type": flag["--type"],
                                             "source": flag["--source"], "subject": flag.get("--subject"),
                                             "time": "2026-12-16T00:00:00Z", "data": json.loads(flag["--data"])}) + "\n")
        self.calls.append(argv)
        said = "SENT (on origin/main)" if self.code == 0 else f"NOT SENT: refused. The message IS written ({event_id})."
        return subprocess.CompletedProcess(argv, self.code, json.dumps({"id": event_id}) + "\n", said + "\n")


def events(root, kind):
    lines = (root / STREAM).read_text(encoding="utf-8").splitlines()
    return [event for event in map(json.loads, lines) if event.get("type") == kind]


@pytest.fixture
def recovery(world, monkeypatch):
    module = _load("broadcast_delivery_recovery", TOOLS / "tropo-compact-continue.py")
    write(world.here, "vault/tools/tropo-emit-event.py", "# stood in\n", append=False)
    stub = Written(world.here)
    monkeypatch.setattr(module, "run", stub)
    return module, stub


def a_check_in(uid="c" * 32):
    return {"continuation_uid": uid, "to": [{"name": "po", "uid": "aaaa00000003"}],
            "draft": {"headline": "back", "body": "back after a compaction"}}


def on_origin_ids(world):
    git(world.elsewhere, "fetch", "-q")
    return [json.loads(line).get("id") for line in git(world.elsewhere, "show", f"origin/main:{STREAM}").splitlines()]


def commits(world):
    return int(git(world.here, "rev-list", "--count", "HEAD"))


def test_a_check_in_whose_delivery_is_refused_is_written_once_and_gives_the_command(world, recovery):
    module, stub = recovery
    refuse_pushes(world)
    before = commits(world)
    first = module.send_checkin(world.here, "talos", "T1", a_check_in())
    assert [item["state"] for item in first["results"]] == ["written-not-sent", "written-not-sent"], first
    assert first["status"] == "written-not-sent" and STREAM in (first["commit_command"] or ""), first
    again = module.send_checkin(world.here, "talos", "T1", a_check_in())
    assert len(stub.calls) == 2 and len(events(world.here, "tropo.broadcast.crew")) == 1, again
    assert again["status"] == "written-not-sent" and commits(world) == before + 1, (again, commits(world) - before)
    assert all("--no-push" in call for call in stub.calls)


def test_a_re_run_after_the_refusal_clears_delivers_the_same_events(world, recovery):
    module, stub = recovery
    refuse_pushes(world)
    module.send_checkin(world.here, "talos", "T1", a_check_in())
    (world.origin / "hooks" / "pre-receive").unlink()
    outcome = module.send_checkin(world.here, "talos", "T1", a_check_in())
    assert outcome["status"] == "sent" and outcome["commit_command"] is None and len(stub.calls) == 2, outcome
    assert on_origin_ids(world)[-2:] == [item["id"] for item in outcome["results"]], on_origin_ids(world)


def test_a_check_in_that_was_delivered_asks_nobody_to_push_it(world, recovery):
    module, _stub = recovery
    outcome = module.send_checkin(world.here, "talos", "T1", a_check_in("e" * 32))
    assert outcome["status"] == "sent" and outcome["commit_command"] is None, outcome
    assert [item["id"] for item in outcome["results"]] == on_origin_ids(world)[-2:]
    assert module.send_checkin(world.here, "talos", "T1", a_check_in("e" * 32))["status"] == "already-sent"


def test_a_stop_between_the_commit_and_the_push_is_finished_by_the_next_run(world, recovery, monkeypatch):
    module, stub = recovery
    real = delivery.deliver

    def stopped(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(delivery, "deliver", stopped)
    with pytest.raises(KeyboardInterrupt):
        module.send_checkin(world.here, "talos", "T1", a_check_in())
    monkeypatch.setattr(delivery, "deliver", real)
    outcome = module.send_checkin(world.here, "talos", "T1", a_check_in())
    assert outcome["status"] == "sent" and len(stub.calls) == 2, outcome
    assert len(on_origin_ids(world)) == 3


def test_a_re_run_never_carries_someone_elses_commit(world, recovery):
    module, _stub = recovery
    theirs = world.theirs(notes__report="A report beside the event.\n")
    outcome = module.send_checkin(world.here, "talos", "T1", a_check_in())
    assert outcome["status"] == "written-not-sent" and not world.on_origin(theirs), outcome


def test_no_origin_means_written_is_as_far_as_it_goes(tmp_path, monkeypatch):
    module = _load("broadcast_delivery_no_origin", TOOLS / "tropo-compact-continue.py")
    write(tmp_path, "vault/tools/tropo-emit-event.py", "# stood in\n", append=False)
    monkeypatch.setattr(module, "run", Written(tmp_path, code=0))
    outcome = module.send_checkin(tmp_path, "talos", "T1", a_check_in())
    assert outcome["status"] == "sent" and outcome["commit_command"] is None, outcome


def re_anchored():
    return SimpleNamespace(continuation_uid="d" * 32, generation="T1", snapshot={}, read_list=[], events={},
                           git={}, refresh={}, identity={}, activation_run={})


def test_the_re_anchor_broadcast_whose_delivery_is_refused_is_written_once(world, recovery):
    module, stub = recovery
    state, detail = module.emit_broadcast(world.here, "talos", re_anchored(), {})
    assert state == "unsent" and "NOT SENT" in detail, (state, detail)
    module.emit_broadcast(world.here, "talos", re_anchored(), {})
    assert len(stub.calls) == 1 and len(events(world.here, "tropo.broadcast.crew")) == 1


def test_a_re_anchor_delivery_that_outlasts_the_wait_is_not_a_crash(world, recovery, monkeypatch):
    """The attest holds recovery.lock and gives the command 120 s; one fetch or push may take 180."""
    module, stub = recovery

    def slow(argv, *args, **kwargs):
        stub(argv)
        raise subprocess.TimeoutExpired(argv, 120)

    monkeypatch.setattr(module, "run", slow)
    state, _detail = module.emit_broadcast(world.here, "talos", re_anchored(), {})
    assert state == "unsent" and len(stub.calls) == 1


def announce(world, monkeypatch, told, reconcile=None):
    """Lineage commits the stream with its own line, so it keeps doing that and never treats 13 as a failure."""
    lineage = _load("broadcast_delivery_lineage", TOOLS / "tropo-lineage.py")
    write(world.here, "vault/tools/tropo-emit-event.py", "# stood in\n", append=False)
    stub = Written(world.here)
    monkeypatch.setattr(subprocess, "run", stub)
    wrote = []
    said = lineage.announce(world.here, "talos", {"t": told, "gen": "T1"}, wrote, reconcile=reconcile)
    return stub.calls, said, wrote


# ------------------------------------------------------------------------------------------------------------------ #
# End to end with the real tools, in the single-log event mode every shipped box runs, against a bare origin.
# ------------------------------------------------------------------------------------------------------------------ #

SINGLE_LOG = "vault/events/00-events.jsonl"
continuing = _load("broadcast_delivery_continue_fixture", Path(__file__).with_name("test_compact_continue.py"))


@pytest.fixture
def studio(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith(("GIT_", "TROPO_")) or name == "CLAUDE_ENV_FILE":
            monkeypatch.delenv(name)
    fx = continuing.ContinueFixture()
    yield fx
    fx.close()


def logged(fx, ref=None):
    """The crew broadcasts and check-ins in the single log: here, or at `ref`."""
    if ref:
        git(fx.root, "fetch", "-q")
        text = git(fx.root, "show", f"{ref}:{SINGLE_LOG}")
    else:
        text = (fx.root / SINGLE_LOG).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def uids(events_, key="continuation_uid"):
    return [event["data"][key] for event in events_ if key in (event.get("data") or {})]


def refuse(fx):
    hook = fx.remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    return hook


def attest(fx):
    done = fx.run_tool("--attest")
    return done.returncode, json.loads(done.stdout)


def journal(fx):
    return json.loads(continuing.CC.journal_path(fx.root, "talos", fx.gen).read_text(encoding="utf-8"))


def compaction(fx, packet, written_at):
    run_info = packet["activation_run"]
    write(fx.root, f"{run_info['path']}/continuation/precompact-snapshot.json",
          json.dumps({"agent": "talos", "generation": fx.gen, "activation_run_uid": run_info["run_uid"],
                      "run_identity_hash": run_info["run_identity_hash"], "written_at": written_at,
                      "trigger": "auto"}), append=False)


def test_an_attest_puts_its_broadcast_on_origin(studio):
    studio.packet()
    code, packet = attest(studio)
    assert (code, packet["status"], packet["broadcast"]) == (0, "attested", "emitted"), packet
    assert uids(logged(studio, "origin/main")) == [packet["continuation_uid"]]


def pending(fx, packet):
    return continuing.CC.read_pending(fx.root, packet["activation_run"])


def test_a_refused_attest_completes_its_reads_ends_13_and_a_re_run_delivers_the_same_event(studio):
    studio.packet()
    hook = refuse(studio)
    code, packet = attest(studio)
    assert (code, packet["status"], packet["broadcast"]) == (13, "attested", "unsent"), packet
    assert packet["broadcast_detail"].startswith("NOT SENT"), packet
    assert not continuing.CC.journal_path(studio.root, "talos", studio.gen).exists()  # the reads are done, once
    assert [e["id"] for e in pending(studio, packet)] == [logged(studio)[0]["id"]]
    retry = studio.run_tool("--attest")
    assert retry.returncode == 13 and json.loads(retry.stdout)["broadcast"] == "unsent", retry.stdout
    assert uids(logged(studio)) == [packet["continuation_uid"]] and uids(logged(studio, "origin/main")) == []
    hook.unlink()
    done = studio.run_tool("--attest")
    assert done.returncode == 0 and json.loads(done.stdout)["broadcast"] == "emitted", done.stdout
    assert uids(logged(studio, "origin/main")) == [packet["continuation_uid"]] == uids(logged(studio))
    assert pending(studio, packet) == []


def test_a_restart_in_the_same_compaction_retries_and_writes_no_second_broadcast(studio):
    first = studio.packet()
    compaction(studio, first, "2026-12-16T10:00:00Z")
    studio.packet()
    hook = refuse(studio)
    assert attest(studio)[0] == 13
    again = studio.packet()  # the restart, origin still refusing
    assert again["continuation_uid"] == first["continuation_uid"] and "NOT SENT" in again["broadcast_detail"], again
    hook.unlink()
    healed = studio.packet()  # the restart that gets through
    assert "on origin now" in healed["broadcast_detail"] and pending(studio, healed) == [], healed
    code, packet = attest(studio)
    assert (code, packet["broadcast"]) == (0, "emitted"), packet
    assert uids(logged(studio, "origin/main")) == [first["continuation_uid"]] == uids(logged(studio))


@pytest.mark.parametrize("check_in", [False, True])
def test_a_restart_after_origin_heals_announces_the_compaction_once(studio, check_in):
    first = studio.packet()
    compaction(studio, first, "2026-12-16T10:00:00Z")
    studio.packet()
    hook = refuse(studio)
    assert attest(studio)[0] == 13
    if check_in:
        assert studio.run_tool("--check-in", "--next", "an invented action", "--send").returncode == 13
    hook.unlink()
    again = studio.packet()  # the first run after origin heals: its retry delivers and clears the record
    assert again["continuation_uid"] == first["continuation_uid"] and pending(studio, again) == [], again
    code, packet = attest(studio)
    assert (code, packet["broadcast"]) == (0, "emitted"), packet
    assert uids(logged(studio, "origin/main")) == [first["continuation_uid"]] == uids(logged(studio))


def test_a_newer_compaction_arriving_during_the_push_keeps_its_journal_and_is_announced(studio, monkeypatch):
    """Argus 4129, concurrent re-entry (Metis gate, mutant M8): attest pushes with no lock held, so a second continue can
    rewrite the journal before attest's clear. The clear must leave the newer one."""
    first = studio.packet()
    compaction(studio, first, "2026-12-16T10:00:00Z")
    studio.packet()
    hook = refuse(studio)
    real, arrived = continuing.CC.send_pending, []

    def while_pushing(*args):
        if not arrived:
            compaction(studio, first, "2026-12-16T11:00:00Z")
            arrived.append(studio.packet())
        return real(*args)

    monkeypatch.setattr(continuing.CC, "send_pending", while_pushing)
    code = continuing.CC.main(["--agent", "talos", "--generation", studio.gen, "--studio", str(studio.root),
                               "--json", "--attest"])
    monkeypatch.setattr(continuing.CC, "send_pending", real)
    second = arrived[0]
    assert code == 13 and second["continuation_uid"] != first["continuation_uid"], (code, second)
    kept = continuing.CC.journal_path(studio.root, "talos", studio.gen).is_file()
    assert kept, "the first attest's clear deleted the newer continuation's journal"
    assert journal(studio)["continuation_uid"] == second["continuation_uid"]
    hook.unlink()
    code, packet = attest(studio)
    assert (code, packet["broadcast"]) == (0, "emitted"), packet
    assert uids(logged(studio, "origin/main")) == [first["continuation_uid"], second["continuation_uid"]]


def test_an_attest_whose_broadcast_another_run_delivered_says_it_was_sent(studio, monkeypatch, capsys):
    studio.packet()
    real, arrived = continuing.CC.send_pending, []

    def while_pushing(*args):
        if not arrived:
            arrived.append(studio.packet())  # its retry delivers and clears the record first
        return real(*args)

    monkeypatch.setattr(continuing.CC, "send_pending", while_pushing)
    code = continuing.CC.main(["--agent", "talos", "--generation", studio.gen, "--studio", str(studio.root),
                               "--json", "--attest"])
    said = json.loads(capsys.readouterr().out)
    assert (code, said["broadcast"]) == (0, "emitted"), said
    assert len(uids(logged(studio, "origin/main"))) == 1


@pytest.mark.parametrize("refused", [False, True])
def test_a_record_that_cannot_be_closed_does_not_change_what_was_sent(studio, monkeypatch, refused):
    """A generation retired while attest pushed: closing the record is refused, and the answer still follows origin."""
    studio.packet()
    if refused:
        refuse(studio)

    def cannot(*_args):
        raise continuing.CC.ContinueRefusal("talos T41 is RETIRED; inspection only")

    monkeypatch.setattr(continuing.CC, "_confirm_pending", cannot)
    packet = continuing.CC.attest_reads(studio.root, "talos", studio.gen)
    assert packet.broadcast == ("unsent" if refused else "emitted"), packet.broadcast_detail
    assert len(uids(logged(studio, "origin/main"))) == (0 if refused else 1)


def test_a_cleared_record_without_proof_on_origin_is_not_reported_sent(studio, monkeypatch, capsys):
    """Argus 4144's control: the record is gone and nothing shows origin holds the event."""
    studio.packet()
    command = ["--agent", "talos", "--generation", studio.gen, "--studio", str(studio.root), "--json", "--attest"]

    def cleared_only(root, _slug, _generation, activation):
        continuing.CC.pending_path(root, activation).unlink(missing_ok=True)
        return None

    monkeypatch.setattr(continuing.CC, "send_pending", cleared_only)
    assert continuing.CC.main(command) == 13
    assert json.loads(capsys.readouterr().out)["broadcast"] == "unsent"
    assert uids(logged(studio, "origin/main")) == []


def test_a_retry_whose_record_vanishes_without_proof_is_not_reported_sent(studio, monkeypatch):
    studio.packet()
    refuse(studio)
    assert attest(studio)[0] == 13
    monkeypatch.setattr(continuing.CC, "send_pending", lambda *_args: None)
    said = continuing.CC.retry_attest(studio.root, "talos", studio.gen)
    assert said["broadcast"] == "unsent" and said["broadcast_detail"].startswith("NOT SENT"), said


def test_a_missing_log_line_is_never_reported_sent(studio, monkeypatch):
    """Metis N8: the record is cleared by another run and the line it names is not in this folder's log."""
    studio.packet()
    refuse(studio)
    assert attest(studio)[0] == 13

    def cleared(*_args):
        write(studio.root, SINGLE_LOG, "", append=False)
        return None

    monkeypatch.setattr(continuing.CC, "send_pending", cleared)
    said = continuing.CC.retry_attest(studio.root, "talos", studio.gen)
    assert said["broadcast"] == "unsent" and said["broadcast_detail"].startswith("NOT SENT"), said


@pytest.mark.parametrize("damage", [b'{"events": [{"id": "0000', b"\xff\xfe", b'{"events": [{"no": "id"}]}', b'[]'])
def test_an_unreadable_pending_record_is_left_alone_by_every_later_operation(studio, damage):
    """Argus 4146: its bytes are retry evidence. Only an absent file is empty."""
    first = studio.packet()
    hook = refuse(studio)
    assert attest(studio)[0] == 13
    path = continuing.CC.pending_path(studio.root, first["activation_run"])
    original = path.read_bytes()
    path.write_bytes(damage)
    events_before = logged(studio)
    said = []
    for command in (("--attest",), ("--check-in", "--next", "an invented action", "--send"), (), ("--attest",)):
        done = studio.run_tool(*command)
        said.append((done.returncode, done.stdout + done.stderr))
        assert path.read_bytes() == damage and logged(studio) == events_before, (command, said[-1])
        assert "cannot be read" in said[-1][1], (command, said[-1])
    assert [code for code, _text in said] == [13, 2, 0, 13], [code for code, _text in said]
    path.write_bytes(original)  # repaired
    hook.unlink()
    assert attest(studio)[0] == 0
    assert first["continuation_uid"] in uids(logged(studio, "origin/main")) and pending(studio, first) == []


def test_a_corrupt_line_in_the_shared_log_blocks_a_broadcast(world):
    shared(world, MINE)
    write(world.here, SINGLE_LOG, "{a torn line\n")
    sent, why, _sha = delivery.send_written(world.here, "talos", SINGLE_LOG, ["00000001"])
    assert not sent and "cannot be read" in why, why


def while_committing(monkeypatch, act):
    """Run `act` at the last moment before the send's own commit (Argus 4142's reproduction)."""
    from lib import scoped_commit
    real = scoped_commit.commit_paths

    def wrapped(root, paths, message, **kwargs):
        act(root)
        return real(root, paths, message, **kwargs)

    monkeypatch.setattr(scoped_commit, "commit_paths", wrapped)


def shared(world, *lines):
    write(world.here, SINGLE_LOG, "".join(json.dumps(line) + "\n" for line in lines))


MINE = {"id": "00000001", "source": "/agents/talos"}
THEIRS_LINE = {"id": "00000002", "source": "/tools/other"}


def test_a_line_appended_between_the_check_and_the_commit_is_not_pushed(world, monkeypatch):
    shared(world, MINE)
    while_committing(monkeypatch, lambda _root: shared(world, THEIRS_LINE))  # a writer that ignores the lock
    sent, why, _sha = delivery.send_written(world.here, "talos", SINGLE_LOG, ["00000001"])
    assert not sent and "may not travel" in why, why
    git(world.elsewhere, "fetch", "-q")
    assert git(world.elsewhere, "ls-tree", "--name-only", "origin/main", "--", SINGLE_LOG) == ""
    again = delivery.send_written(world.here, "talos", SINGLE_LOG, ["00000001"])  # the commit holds their line
    assert not again[0] and git(world.elsewhere, "ls-tree", "--name-only", "origin/main", "--", SINGLE_LOG) == "", again


def test_the_check_and_the_commit_hold_the_writers_lock(world, monkeypatch):
    import fcntl
    shared(world, MINE)
    held = []

    def try_to_write(_root):
        with (world.here / SINGLE_LOG).open("a") as other:
            try:
                fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(False)
                fcntl.flock(other.fileno(), fcntl.LOCK_UN)
            except BlockingIOError:
                held.append(True)

    while_committing(monkeypatch, try_to_write)
    assert delivery.send_written(world.here, "talos", SINGLE_LOG, ["00000001"])[0] and held == [True], held


@pytest.mark.parametrize("broken", ["origin's copy", "the working file"])
def test_a_shared_log_that_cannot_be_read_commits_nothing(world, monkeypatch, broken):
    shared(world, MINE)
    if broken == "the working file":
        with (world.here / SINGLE_LOG).open("ab") as handle:
            handle.write(b"\xff\xfe not text\n")
    else:
        real = delivery._git

        def unreadable(root, *args, **kwargs):
            if args[:2] == ("show", f"origin/main:{SINGLE_LOG}"):
                raise OSError("cannot read")
            return real(root, *args, **kwargs)

        monkeypatch.setattr(delivery, "_git", unreadable)
    head = git(world.here, "rev-parse", "HEAD")
    sent, why, sha = delivery.send_written(world.here, "talos", SINGLE_LOG, ["00000001"])
    assert not sent and "could not be read" in why and not sha, why
    assert git(world.here, "rev-parse", "HEAD") == head


def long_history(world, events_=300):
    """A stream with a committed, delivered history, and one new event on the end of it."""
    line = lambda n: json.dumps({"id": f"evt_aaaaaaaaaaaaaaaa_{n:08d}", "data": {"body": "invented"}}) + "\n"
    write(world.here, STREAM, "".join(line(n) for n in range(events_)))
    commit(world.here, "history", STREAM)
    git(world.here, "push", "-q")
    write(world.here, STREAM, line(events_))
    return f"evt_aaaaaaaaaaaaaaaa_{events_:08d}"


def test_a_send_reads_a_long_stream_a_handful_of_times_not_once_per_event(world, monkeypatch):
    """Argus A228, 4153: one send re-read the log for every event already committed, and took 105 seconds."""
    last = long_history(world)
    reads, real = [], Path.read_text

    def counted(path, *args, **kwargs):
        if path.name == Path(STREAM).name:
            reads.append(1)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted)
    assert delivery.send_written(world.here, "talos", STREAM, [last])[0]
    assert len(reads) <= 4, len(reads)


def test_an_edited_event_under_a_committed_id_is_committed_again(world):
    """The same id is not the same event: what is pushed is the line as it stands."""
    write(world.here, STREAM, '{"id": "evt_aaaaaaaaaaaaaaaa_00000009", "data": {"body": "first"}}\n')
    commit(world.here, "talos: send evt_aaaaaaaaaaaaaaaa_00000009", STREAM)
    write(world.here, STREAM, '{"id": "evt_seed"}\n{"id": "evt_aaaaaaaaaaaaaaaa_00000009", "data": {"body": "second"}}\n',
          append=False)
    assert delivery.send_written(world.here, "talos", STREAM, ["evt_aaaaaaaaaaaaaaaa_00000009"])[0]
    git(world.elsewhere, "fetch", "-q")
    assert '"second"' in git(world.elsewhere, "show", f"origin/main:{STREAM}")


def test_an_attest_after_a_newer_compaction_asks_for_the_continuation_first(studio):
    first = studio.packet()
    compaction(studio, first, "2026-12-16T10:00:00Z")
    studio.packet()
    refuse(studio)
    assert attest(studio)[0] == 13
    compaction(studio, first, "2026-12-16T11:00:00Z")
    done = studio.run_tool("--attest")
    assert done.returncode == 2 and "no pending continuation" in done.stdout + done.stderr, done.stdout


def test_a_newer_compaction_gets_its_own_broadcast_and_the_unsent_one_goes_with_it(studio):
    first = studio.packet()
    compaction(studio, first, "2026-12-16T10:00:00Z")
    studio.packet()
    hook = refuse(studio)
    assert attest(studio)[0] == 13
    compaction(studio, first, "2026-12-16T11:00:00Z")
    second = studio.packet()
    assert second["continuation_uid"] != first["continuation_uid"]
    hook.unlink()
    code, packet = attest(studio)
    assert (code, packet["broadcast"]) == (0, "emitted"), packet
    assert uids(logged(studio, "origin/main")) == [first["continuation_uid"], second["continuation_uid"]]
    assert pending(studio, packet) == []


def test_a_stop_between_the_write_and_its_record_posts_no_second_broadcast(studio, monkeypatch):
    studio.packet()

    def stopped(*_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(continuing.CC, "remember_pending", stopped)
    hook = refuse(studio)
    with pytest.raises(KeyboardInterrupt):
        continuing.CC.attest_reads(studio.root, "talos", studio.gen)
    assert len(logged(studio)) == 1
    hook.unlink()
    code, packet = attest(studio)
    assert code == 0 and uids(logged(studio, "origin/main")) == [packet["continuation_uid"]] == uids(logged(studio))


def test_unpushed_work_leaves_the_reads_complete_and_the_broadcast_owed(studio):
    studio.commit("an invented piece of unpushed work")
    studio.packet()
    code, packet = attest(studio)
    assert (code, packet["status"], packet["broadcast"]) == (13, "attested", "unsent"), packet
    assert "may not travel" in packet["broadcast_detail"], packet


def someone_elses_line(fx):
    write(fx.root, SINGLE_LOG, json.dumps({"id": "99999999", "type": "tropo.broadcast.crew",
                                           "source": "/tools/invented", "data": {}}) + "\n")


def test_a_shared_log_with_anothers_unsent_line_is_refused_before_commit(studio):
    studio.packet()
    someone_elses_line(studio)
    head = git(studio.root, "rev-parse", "HEAD")
    code, packet = attest(studio)
    assert (code, packet["status"], packet["broadcast"]) == (13, "attested", "unsent"), packet
    assert "/tools/invented" in packet["broadcast_detail"] and "may not travel" in packet["broadcast_detail"], packet
    assert git(studio.root, "rev-parse", "HEAD") == head and len(logged(studio)) == 2  # nothing committed, both kept
    git(studio.root, "commit", "-q", "-m", "their line, by its owner", "--", SINGLE_LOG)
    git(studio.root, "push", "-q", "origin", "main")
    assert studio.run_tool("--attest").returncode == 0
    assert uids(logged(studio, "origin/main")) == [packet["continuation_uid"]]


def test_the_studios_grant_lets_a_shared_log_travel(studio):
    write(studio.root, ".tropo-studio/delivery.json", '{"carry_unsent_event_commits": true}\n', append=False)
    studio.packet()
    someone_elses_line(studio)
    code, packet = attest(studio)
    assert (code, packet["broadcast"]) == (0, "emitted"), packet
    assert len(logged(studio, "origin/main")) == 2


@pytest.mark.parametrize("kind,code", [("tropo.broadcast.crew", 13), ("tropo.message.acked", 13),
                                       ("tropo.message.sent", 0)])
def test_the_command_on_a_shared_log_holds_a_broadcast_and_ack_and_sends_a_message_as_before(studio, kind, code):
    someone_elses_line(studio)
    done = subprocess.run(
        [sys.executable, str(studio.root / "vault" / "tools" / "tropo-emit-event.py"), "--type", kind,
         "--source", "/agents/talos", "--as", "talos", "--lifecycle", "ephemeral", "--subject", "34cf0f1c",
         "--data", '{"headline": "h", "body": "b"}'],
        cwd=str(studio.root), capture_output=True, text=True, timeout=120)
    assert done.returncode == code, done.stderr
    assert ("may not travel" in done.stderr) == (code == 13), done.stderr
    if code == 13:  # the command that would publish what was held back is offered only as a choice, never as "Then"
        assert "Only if everything named is meant to be published: python3" in done.stderr, done.stderr
        assert "Then: python3" not in done.stderr, done.stderr


def test_a_refused_check_in_does_not_offer_the_push_as_the_plain_next_step(studio):
    someone_elses_line(studio)
    checkin = {"continuation_uid": "b" * 32, "to": [], "draft": {"headline": "back", "body": "back after a compaction"}}
    outcome = continuing.CC.send_checkin(studio.root, "talos", studio.gen, checkin)
    assert outcome["status"] == "written-not-sent", outcome
    assert outcome["commit_command"].startswith("Only if everything named is meant to be published: "), outcome


def test_a_check_in_message_reaches_origin_in_the_single_log(studio):
    checkin = {"continuation_uid": "a" * 32, "to": [{"name": "po", "uid": "34cf0f1c"}],
               "draft": {"headline": "back", "body": "back after a compaction"}}
    outcome = continuing.CC.send_checkin(studio.root, "talos", studio.gen, checkin)
    assert [item["state"] for item in outcome["results"]] == ["sent", "sent"], outcome
    assert uids(logged(studio, "origin/main"), "check_in_for") == ["a" * 32] * 2


def with_a_counterpart(uid):
    return {"continuation_uid": uid, "to": [{"name": "po", "uid": "34cf0f1c"}],
            "draft": {"headline": "back", "body": "back after a compaction"}}


def test_a_check_in_with_a_counterpart_takes_no_one_elses_line(studio):
    """Argus 4145: the recipient in the batch does not authorize the extra line."""
    someone_elses_line(studio)
    head = git(studio.root, "rev-parse", "HEAD")
    outcome = continuing.CC.send_checkin(studio.root, "talos", studio.gen, with_a_counterpart("d" * 32))
    assert [item["state"] for item in outcome["results"]] == ["written-not-sent"] * 2, outcome
    assert git(studio.root, "rev-parse", "HEAD") == head and uids(logged(studio, "origin/main"), "check_in_for") == []


def test_a_clean_check_in_pair_is_sent_once_and_a_retry_adds_nothing(studio):
    before = int(git(studio.root, "rev-list", "--count", "HEAD"))
    for expected in ("sent", "already-sent"):
        outcome = continuing.CC.send_checkin(studio.root, "talos", studio.gen, with_a_counterpart("f" * 32))
        assert outcome["status"] == expected, outcome
        assert int(git(studio.root, "rev-list", "--count", "HEAD")) == before + 1
        assert uids(logged(studio, "origin/main"), "check_in_for") == ["f" * 32] * 2 == uids(logged(studio), "check_in_for")


def test_two_attests_at_once_post_one_broadcast_and_neither_says_not_sent(studio):
    studio.packet()
    command = [sys.executable, str(studio.root / "vault" / "tools" / "tropo-compact-continue.py"), "--agent", "talos",
               "--generation", studio.gen, "--attest", "--json"]
    running = [subprocess.Popen(command, cwd=str(studio.root), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
               for _ in range(2)]
    said = [process.communicate(timeout=300) for process in running]
    assert 13 not in [process.returncode for process in running], said
    assert len(uids(logged(studio, "origin/main"))) == 1 == len(uids(logged(studio))), said


def test_a_birth_announcement_in_the_single_log_is_written_once_and_is_no_failure(studio):
    lineage = _load("broadcast_delivery_lineage_real", TOOLS / "tropo-lineage.py")
    wrote = []
    said = lineage.announce(studio.root, "talos", {"t": "born", "gen": "T1"}, wrote)
    assert said is None and wrote == [] and len(logged(studio)) == 1, (said, wrote)


def test_origin_holding_another_event_under_the_same_number_is_not_mine(world):
    write(world.here, SINGLE_LOG, '{"id": "00000001", "source": "/agents/talos"}\n')
    commit(world.here, "theirs first", SINGLE_LOG)
    git(world.here, "push", "-q")
    write(world.here, SINGLE_LOG, '{"id": "00000001", "source": "/agents/argus"}\n', append=False)
    assert not delivery.on_origin(world.here, SINGLE_LOG, ["00000001"])


def test_a_push_that_fails_after_origin_took_the_event_reports_sent(world, monkeypatch):
    write(world.here, STREAM, '{"id": "evt_aaaaaaaaaaaaaaaa_00000001"}\n')
    real = delivery.deliver

    def timed_out(*args, **kwargs):
        real(*args, **kwargs)
        return False, "git could not be run (TimeoutExpired)"

    monkeypatch.setattr(delivery, "deliver", timed_out)
    outcome = delivery.send_written(world.here, "talos", STREAM, ["evt_aaaaaaaaaaaaaaaa_00000001"])
    assert outcome == (True, delivery.SENT, ""), outcome


def test_off_main_the_hand_command_names_what_else_it_would_publish(world):
    assert "not events" not in delivery.send_advice(world.here)
    git(world.here, "checkout", "-q", "-b", "feature")
    assert "not events" not in delivery.send_advice(world.here)
    write(world.here, "notes/unreviewed.md", "An invented draft.\n")
    commit(world.here, "unreviewed work", "notes/unreviewed.md")
    said = delivery.send_advice(world.here)
    assert "1 commit(s) that are not events" in said and "unreviewed work" in said, said


def test_a_birth_announcement_is_written_once(world, monkeypatch):
    calls, said, wrote = announce(world, monkeypatch, "born")  # birth passes no reconcile
    assert len(calls) == 1 and said is None and wrote == [STREAM], (len(calls), said, wrote)
    assert "--no-push" in calls[0]


def test_a_retirement_announcement_is_written_once_and_left_to_the_close_commit(world, monkeypatch):
    seen = lambda: [STREAM] if events(world.here, "tropo.broadcast.crew") else []  # as retire reconciles
    calls, said, wrote = announce(world, monkeypatch, "retired", reconcile=seen)
    assert len(calls) == 1 and said is None and wrote == [STREAM], (len(calls), said, wrote)
    assert "--no-push" in calls[0]
