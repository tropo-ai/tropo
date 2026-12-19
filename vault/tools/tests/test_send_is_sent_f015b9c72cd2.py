"""f015b9c72cd2: an agent's message is on origin when the tool returns, or the tool's last line says it is not.

Two clones of one bare origin, every file invented. The emit command is the Studio's own, copied into the fixture.
`person` is the other agent in the shared folder; `elsewhere` moves origin from another machine.

    python3 -B -m pytest vault/tools/tests/test_send_is_sent_f015b9c72cd2.py
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import delivery  # noqa: E402

STREAM = "vault/events/streams/aaaaaaaaaaaaaaaa.jsonl"
THEIRS = "vault/events/streams/bbbbbbbbbbbbbbbb.jsonl"


def git(root, *args, ok=True):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=120)
    if ok:
        assert done.returncode == 0, (args, done.stdout, done.stderr)
    return done.stdout.strip()


def write(root, relative, text, *, append=True):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if append else "w", encoding="utf-8") as handle:
        handle.write(text)


def commit(root, message, *paths):
    git(root, "add", "--", *paths)
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


class World:
    def __init__(self, base: Path):
        self.origin, self.here, self.elsewhere = base / "origin.git", base / "shared", base / "elsewhere"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.here)], check=True, capture_output=True)
        for key, value in (("user.name", "fixture"), ("user.email", "fixture@example.invalid")):
            git(self.here, "config", key, value)
        git(self.here, "checkout", "-q", "-b", "main")
        write(self.here, STREAM, '{"id": "evt_seed"}\n')
        write(self.here, THEIRS, '{"id": "evt_theirs_seed"}\n')
        write(self.here, "notes/plan.md", "An invented plan.\n")
        commit(self.here, "seed", STREAM, THEIRS, "notes/plan.md")
        git(self.here, "push", "-q", "-u", "origin", "main")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.elsewhere)], check=True, capture_output=True)
        for key, value in (("user.name", "far"), ("user.email", "far@example.invalid")):
            git(self.elsewhere, "config", key, value)

    def grant(self):
        write(self.here, delivery.SETTING, '{"carry_unsent_event_commits": true}\n', append=False)

    def mine(self, line='{"id": "evt_mine"}\n'):
        write(self.here, STREAM, line)
        return commit(self.here, "mine", STREAM)

    def theirs(self, message="theirs", line='{"id": "evt_theirs"}\n', **others):
        write(self.here, THEIRS, line)
        paths = [THEIRS]
        for relative, text in others.items():
            write(self.here, relative.replace("__", "/") + ".md", text)
            paths.append(relative.replace("__", "/") + ".md")
        return commit(self.here, message, *paths)

    def on_origin(self, sha):
        git(self.elsewhere, "fetch", "-q")
        done = subprocess.run(["git", "-C", str(self.elsewhere), "merge-base", "--is-ancestor", sha, "origin/main"],
                              capture_output=True)
        return done.returncode == 0


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def send(world, sha):
    return delivery.deliver(world.here, sha, [sha])


def test_my_own_commit_is_sent_and_origin_holds_it(world):
    mine = world.mine()
    assert send(world, mine) == (True, delivery.SENT)
    assert world.on_origin(mine)


def test_a_commit_made_after_the_verified_tip_does_not_ride_along(world):
    mine = world.mine()
    later = world.theirs()
    assert send(world, mine)[0]
    assert world.on_origin(mine) and not world.on_origin(later)


def test_origin_moved_elsewhere_is_not_sent(world):
    write(world.elsewhere, "notes/far.md", "From another machine.\n")
    commit(world.elsewhere, "far", "notes/far.md")
    git(world.elsewhere, "push", "-q")
    mine = world.mine()
    sent, said = send(world, mine)
    assert not sent and "moved" in said
    assert not world.on_origin(mine)


def test_an_event_only_commit_below_travels_when_granted_and_is_named(world):
    world.grant()
    theirs = world.theirs()
    mine = world.mine()
    sent, said = send(world, mine)
    assert sent and "carried" in said and "theirs" in said, said
    assert world.on_origin(theirs) and world.on_origin(mine)


def test_without_the_grant_nothing_of_theirs_travels(world):
    theirs = world.theirs()
    mine = world.mine()
    sent, said = send(world, mine)
    assert not sent and "does not grant" in said, said
    assert not world.on_origin(theirs) and not world.on_origin(mine)


@pytest.mark.parametrize("case, words", [
    ("mixed", "also changes notes/report.md"),
    ("edited", "edits lines already in"),
    ("held", "held it back"),
])
def test_a_commit_below_that_is_not_event_traffic_blocks_and_is_named(world, case, words):
    world.grant()
    if case == "mixed":
        theirs = world.theirs(notes__report="A report beside the event.\n")
    elif case == "edited":
        write(world.here, THEIRS, '{"id": "evt_rewritten"}\n', append=False)
        theirs = commit(world.here, "theirs", THEIRS)
    else:
        theirs = world.theirs(message="theirs\n\nDelivery: held")
    mine = world.mine()
    sent, said = send(world, mine)
    assert not sent and words in said and "theirs" in said, said
    assert not world.on_origin(theirs) and not world.on_origin(mine)


def test_a_linked_worktree_carries_nothing(world, tmp_path):
    world.grant()
    theirs = world.theirs()
    git(world.here, "checkout", "-q", "-b", "parked")
    linked = tmp_path / "linked"
    git(world.here, "worktree", "add", "-q", str(linked), "main")
    write(linked, delivery.SETTING, '{"carry_unsent_event_commits": true}\n', append=False)
    write(linked, STREAM, '{"id": "evt_linked"}\n')
    mine = commit(linked, "mine", STREAM)
    sent, said = delivery.deliver(linked, mine, [mine])
    assert not sent and "linked worktree" in said, said
    assert not world.on_origin(theirs)


def test_a_push_the_server_refuses_is_not_sent(world):
    hook = world.origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho refused-by-the-fixture >&2\nexit 1\n")
    hook.chmod(0o755)
    mine = world.mine()
    sent, said = send(world, mine)
    assert not sent and "rejected" in said, said


def test_the_status_line_counts_what_never_left_committed_or_not(world):
    assert delivery.unsent_line(world.here) is None
    write(world.here, STREAM, '{"id": "evt_1", "source": "/agents/talos"}\n')
    commit(world.here, "one", STREAM)
    write(world.here, THEIRS, '{"id": "evt_2", "source": "/agents/argus"}\n')
    write(world.here, "vault/events/streams/cccccccccccccccc.jsonl", '{"id": "evt_3", "source": "/agents/argus"}\n')
    assert delivery.unsent_events(world.here) == {"argus": 2, "talos": 1}
    assert "3 event(s)" in delivery.unsent_line(world.here)


def test_the_status_report_shows_the_line_through_its_git_section():
    import ast
    tree = ast.parse((TOOLS / "tropo-studio-status.py").read_text())
    callers = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
               for call in ast.walk(fn) if isinstance(call, ast.Call)
               and getattr(call.func, "attr", "") == "unsent_line"}
    assert callers == {"section_git"}


def message(event_id, sender="argus", when="2026-12-16T00:00:00Z", kind="tropo.message.sent"):
    return json.dumps({"id": event_id, "source": f"/agents/{sender}", "type": kind, "time": when}) + "\n"


def test_a_message_left_unsent_raises_one_alert_after_three_minutes(world):
    from datetime import datetime, timezone
    write(world.here, STREAM, message("evt_late"))
    write(world.here, STREAM, message("evt_row", kind="tropo.list.row_changed"))
    at = lambda minute: datetime(2026, 12, 16, 0, minute, tzinfo=timezone.utc)
    assert delivery.overdue(world.here, "talos", now=at(2)) is None
    assert delivery.overdue(world.here, "talos", now=at(4)) == {"argus": 1}
    assert delivery.overdue(world.here, "talos", now=at(5)) is None  # told once
    assert delivery.overdue(world.here, "metis", now=at(5)) == {"argus": 1}  # each watcher is told


def test_a_sent_message_raises_nothing(world):
    write(world.here, STREAM, message("evt_gone"))
    sha = commit(world.here, "send", STREAM)
    assert send(world, sha)[0]
    assert delivery.overdue(world.here, "talos") is None


def test_the_watch_wakes_on_a_blocked_send_while_origin_stands_still(world, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("watch_under_test", TOOLS / "tropo-watch.py")
    watch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(watch)
    watch.identity = lambda studio, slug: ("aaaa00000001", None)
    write(world.here, STREAM, message("evt_stuck", when="2026-01-01T00:00:00Z"))
    commit(world.here, "stuck", STREAM)
    assert watch.main(["--as", "talos", "--studio", str(world.here), "--max", "1"]) == watch.WOKE
    assert "NOT SENT in this folder" in capsys.readouterr().out
    assert watch.main(["--as", "talos", "--studio", str(world.here), "--max", "1"]) == watch.NOTHING


@pytest.mark.parametrize("how", ["the push failed", "the push was never run", "a mixed commit sits below"])
def test_each_of_the_three_ways_a_send_stalled_on_15_december_raises_the_alert(world, how):
    from datetime import datetime, timezone
    later = datetime(2030, 1, 1, tzinfo=timezone.utc)
    if how == "a mixed commit sits below":
        world.grant()
        world.theirs(notes__report="A report beside the event.\n")
    write(world.here, STREAM, message("evt_stalled"))
    mine = commit(world.here, "send", STREAM)
    if how == "the push failed":
        hook = world.origin / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
    if how != "the push was never run":  # a harness that refuses the command leaves exactly this
        assert not send(world, mine)[0]
    assert not world.on_origin(mine)
    assert delivery.overdue(world.here, "talos", now=later) == {"argus": 1}


def test_a_push_that_reports_success_without_moving_origin_is_not_sent(world, monkeypatch):
    """Metis G163's mutant A: drop the check that origin holds the commit after the push."""
    real = delivery._git

    def lying(root, *args, **kwargs):
        if args[0] == "push":
            return subprocess.CompletedProcess(args, 0, b"", b"")
        return real(root, *args, **kwargs)

    monkeypatch.setattr(delivery, "_git", lying)
    mine = world.mine()
    sent, said = send(world, mine)
    assert not sent and "does not hold" in said, said
    assert not world.on_origin(mine)


@pytest.mark.parametrize("how, code, first_words", [
    ("sent", 0, "SENT (on origin/main)"), ("--no-push", 13, "NOT SENT: --no-push"), ("refused", 13, "NOT SENT:")])
def test_the_send_command_exits_13_unless_the_message_is_on_origin(world, monkeypatch, capsys, how, code, first_words):
    """Metis G163's mutant E: a NOT SENT that exits 0. The command's own main() and delivery, against the fixture's
    origin; only the identity lookup and the event writer are stood in."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("emit_under_test", TOOLS / "tropo-emit-event.py")
    emit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(emit)

    def written(*args, **kwargs):
        write(world.here, STREAM, '{"id": "evt_cli", "source": "/agents/talos"}\n')
        return {"id": "evt_cli", "time": "2026-12-16T00:00:00Z", "writer_instance_uid": "aaaaaaaaaaaaaaaa"}

    emit.VAULT_ROOT = world.here
    monkeypatch.setattr(emit, "_resolve_identity_by_name", lambda name: "aaaa00000001")
    monkeypatch.setattr(emit, "emit", written)
    if how == "refused":
        hook = world.origin / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
    monkeypatch.setattr(sys, "argv", ["tropo-emit-event.py", "--type", "tropo.message.sent", "--source",
                                      "/agents/talos", "--as", "talos", "--lifecycle", "evergreen"]
                        + (["--no-push"] if how == "--no-push" else []))
    assert emit.main() == code
    last_line = capsys.readouterr().err.strip().splitlines()[-1]
    assert last_line.startswith(first_words), last_line


# ------------------------------------------------------------------------------------------------------------------ #
# The two commands, as an agent runs them
# ------------------------------------------------------------------------------------------------------------------ #

def commit_command(world, *args):
    return subprocess.run([sys.executable, "-B", str(world.here / "vault/tools/tropo-commit.py"), *args],
                          cwd=world.here, capture_output=True, text=True, timeout=240)


@pytest.fixture
def studio(world):
    """The fixture's shared folder with the real tools in it, committed and on origin."""
    shutil.copytree(TOOLS, world.here / "vault/tools", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    write(world.here, ".gitignore", "__pycache__/\n.tropo-studio/telemetry/\n", append=False)
    commit(world.here, "tools", "vault/tools", ".gitignore")
    git(world.here, "push", "-q")
    return world


def last(done):
    return (done.stdout + done.stderr).strip().splitlines()[-1]


def test_commit_push_of_an_event_ends_with_sent(studio):
    write(studio.here, STREAM, '{"id": "evt_next"}\n')
    done = commit_command(studio, "-m", "send", "--push", "--", STREAM)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().splitlines()[-1] == delivery.SENT, done.stdout


def test_commit_push_over_a_mixed_commit_ends_with_not_sent_on_stdout(studio):
    studio.grant()
    studio.theirs(notes__report="A report beside the event.\n")
    write(studio.here, STREAM, '{"id": "evt_next"}\n')
    done = commit_command(studio, "-m", "send", "--push", "--", STREAM)
    assert done.returncode == 13, done.stdout + done.stderr
    assert done.stdout.strip().splitlines()[-1].startswith("NOT SENT:"), done.stdout
    assert "git push origin HEAD:main" in done.stdout.strip().splitlines()[-1]


def test_commit_without_push_says_not_sent(studio):
    write(studio.here, STREAM, '{"id": "evt_next"}\n')
    done = commit_command(studio, "-m", "keep", "--", STREAM)
    assert done.returncode == 0 and done.stdout.strip().splitlines()[-1].startswith("NOT SENT:"), done.stdout


def test_a_commit_that_carries_no_event_says_neither(studio):
    write(studio.here, "notes/plan.md", "A second line.\n")
    done = commit_command(studio, "-m", "plan", "--", "notes/plan.md")
    assert done.returncode == 0 and "SENT" not in done.stdout, done.stdout
