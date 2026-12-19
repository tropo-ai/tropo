"""f015e60ccdee: in a Studio with one shared event log, born delivers its own broadcast.

The birth commit does not take the shared log, so the birth line sat unsent and the guard (rightly) refused this
agent's later broadcasts and acks, its first recovery among them. Argus A228, evt_b51c083be28ac6fe_00004151.

Real `born`, the real emitter and the real guarded sender, in the single-log mode every shipped box runs, against a
bare origin. Nothing here commits or pushes on the tool's behalf.

    python3 -B -m pytest vault/tools/tests/test_birth_line_is_sent_f015e60ccdee.py
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys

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


continuing = _load("birth_line_continue_fixture", Path(__file__).with_name("test_compact_continue.py"))
git = continuing.git
LOG = "vault/events/00-events.jsonl"


@pytest.fixture
def studio(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith(("GIT_", "TROPO_")) or name == "CLAUDE_ENV_FILE":
            monkeypatch.delenv(name)
    fx = continuing.ContinueFixture(retired=True, with_run=False)
    yield fx
    fx.close()


def tool(fx, name, *args):
    return subprocess.run([sys.executable, str(fx.root / "vault" / "tools" / name), *args], cwd=str(fx.root),
                          env=continuing.fixture_env(), capture_output=True, text=True, timeout=180)


def born(fx, *args):
    done = tool(fx, "tropo-lineage.py", "born", "--agent", "talos", "--by", "mike", *args)
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout.splitlines()[0])
    fx.gen = said["generation"]
    return said["notes"]


def lines(text):
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def births(fx, ref=None):
    """The ids of this generation's birth broadcasts: here, or at `ref`."""
    if ref:
        git(["fetch", "-q"], fx.root)
        text = git(["show", f"{ref}:{LOG}"], fx.root).stdout
    else:
        text = (fx.root / LOG).read_text(encoding="utf-8")
    return [e["id"] for e in lines(text) if (e.get("data") or {}).get("t") == "born"
            and e["data"].get("gen") == fx.gen]


def send(fx, kind="tropo.message.acked"):
    return tool(fx, "tropo-emit-event.py", "--type", kind, "--source", "/agents/talos", "--as", "talos",
                "--lifecycle", "ephemeral", "--subject", "34cf0f1c", "--data", '{"headline": "h", "body": "b"}')


def hook(fx, body):
    path = fx.remote / "hooks" / "pre-receive"
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return path


#: Refuses only a push that changes the shared log, so the birth commit lands and its broadcast does not.
REFUSE_THE_LOG = ('while read old new ref; do git diff --name-only "$old" "$new" | grep -q 00-events.jsonl && exit 1; '
                  'done\nexit 0\n')


def origin_head(fx):
    return git(["rev-parse", "origin/main"], fx.root).stdout.strip()


def someone_elses_line(fx):
    with (fx.root / LOG).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"id": "90000001", "type": "tropo.broadcast.crew", "source": "/tools/invented",
                                 "data": {}}) + "\n")


def test_the_birth_broadcast_is_on_origin_and_the_next_one_is_not_refused(studio):
    notes = born(studio)
    assert not [n for n in notes if "NOT SENT" in n], notes
    assert len(births(studio)) == 1 and births(studio, "origin/main") == births(studio)
    done = send(studio)
    assert done.returncode == 0, done.stderr


def test_the_first_recovery_after_a_birth_is_sent(studio):
    born(studio)
    studio.write_activation_run(gen=studio.gen)
    studio.packet()
    done = studio.run_tool("--attest")
    packet = json.loads(done.stdout)
    assert (done.returncode, packet["broadcast"]) == (0, "emitted"), packet


def test_over_a_long_committed_log_only_one_line_is_added(studio):
    with (studio.root / LOG).open("a", encoding="utf-8") as handle:
        for number in range(1, 4001):
            handle.write(json.dumps({"id": f"{number:08d}", "type": "tropo.message.sent", "source": "/agents/other",
                                     "data": {"body": "x" * 200}}) + "\n")
    git(["add", LOG], studio.root)
    git(["commit", "-q", "-m", "history"], studio.root)
    git(["push", "-q", "origin", "main"], studio.root)
    notes = born(studio)
    assert not [n for n in notes if "NOT SENT" in n], notes
    assert births(studio, "origin/main") == births(studio) != []


def test_another_senders_unsent_line_is_never_carried_and_the_birth_says_so(studio):
    someone_elses_line(studio)
    notes = born(studio)
    [birth] = births(studio)
    [note] = [n for n in notes if "NOT SENT" in n]
    assert birth in note and "/tools/invented" in note, note
    assert births(studio, "origin/main") == []
    assert "90000001" not in git(["show", f"origin/main:{LOG}"], studio.root).stdout


def printed_retry(fx, notes):
    """Run the command the birth note offers, as written."""
    [note] = [n for n in notes if "NOT SENT" in n]
    assert "tropo-commit" not in note and "git push" not in note, note
    words = note.split("run: python3 ", 1)[1].split(" (it sends only", 1)[0].split()
    return lambda: subprocess.run([sys.executable, *words], cwd=str(fx.root), env=continuing.fixture_env(),
                                  capture_output=True, text=True, timeout=180)


def test_a_refused_delivery_is_retried_by_the_printed_command_and_posts_nothing_twice(studio):
    refusing = hook(studio, REFUSE_THE_LOG)
    notes = born(studio)
    [birth] = births(studio)
    retry = printed_retry(studio, notes)
    assert births(studio, "origin/main") == []
    again = retry()
    assert again.returncode == 13 and "NOT SENT" in again.stderr, again.stderr
    refusing.unlink()
    done = retry()
    assert done.returncode == 0, done.stderr
    assert births(studio, "origin/main") == [birth] == births(studio)


def test_the_printed_command_never_publishes_another_senders_line(studio):
    """sa.skeptic 488: the birth did not push and the log holds someone else's line."""
    refusing = hook(studio, "exit 1\n")
    someone_elses_line(studio)
    notes = born(studio)
    [birth] = births(studio)
    retry = printed_retry(studio, notes)
    refusing.unlink()
    git(["push", "-q", "origin", "main"], studio.root)  # the birth, as its own note asks
    held = retry()
    assert held.returncode == 13 and "may not travel" in held.stderr, held.stderr
    assert "90000001" not in git(["show", f"origin/main:{LOG}"], studio.root).stdout
    assert births(studio, "origin/main") == []


def test_send_birth_sends_nothing_but_this_agents_birth(studio):
    someone_elses_line(studio)
    other = tool(studio, "tropo-lineage.py", "send-birth", "--agent", "talos", "--id", "90000001")
    assert other.returncode == 13 and "is not a birth broadcast" in other.stderr, other.stderr
    assert "90000001" not in git(["show", f"origin/main:{LOG}"], studio.root).stdout


def test_send_birth_commits_nothing_from_a_side_branch(studio):
    hook(studio, "exit 1\n")  # nothing has committed the log yet
    born(studio)
    [birth] = births(studio)
    git(["checkout", "-q", "-b", "side"], studio.root)
    head = git(["rev-parse", "HEAD"], studio.root).stdout
    side = tool(studio, "tropo-lineage.py", "send-birth", "--agent", "talos", "--id", birth)
    assert side.returncode == 13 and "not on main" in side.stderr, side.stderr
    assert git(["rev-parse", "HEAD"], studio.root).stdout == head


def test_when_the_birth_itself_does_not_reach_origin_nothing_more_is_pushed(studio):
    hook(studio, "exit 1\n")
    before = origin_head(studio)
    notes = born(studio)
    [birth] = births(studio)
    [note] = [n for n in notes if "NOT SENT" in n]
    assert birth in note and "birth itself is not on origin/main" in note, note
    assert origin_head(studio) == before
    assert f"send {birth}" not in git(["log", "--format=%s", "origin/main..HEAD"], studio.root).stdout


def test_with_no_remote_there_is_nothing_to_send_and_nothing_to_say(studio):
    git(["remote", "remove", "origin"], studio.root)
    notes = born(studio)
    assert not [n for n in notes if "NOT SENT" in n], notes
    assert len(births(studio)) == 1


def test_a_send_that_raises_leaves_the_birth_intact_and_says_so(studio):
    """Metis B8: nothing that goes wrong while sending may take the birth with it."""
    broken = studio.root / "vault" / "tools" / "lib" / "delivery.py"
    with broken.open("a", encoding="utf-8") as handle:
        handle.write("\n\ndef send_written(*_args, **_kwargs):\n    raise RuntimeError('the sender broke')\n")
    git(["add", "vault/tools/lib/delivery.py"], studio.root)
    git(["commit", "-q", "-m", "fixture: a sender that raises"], studio.root)
    git(["push", "-q", "origin", "main"], studio.root)
    notes = born(studio)  # asserts exit 0
    [birth] = births(studio)
    [note] = [n for n in notes if "NOT SENT" in n]
    assert "the sender broke" in note and birth in note and "send-birth" in note, note
    assert "born" in (studio.root / "agents" / "talos" / "lineage.jsonl").read_text().splitlines()[-1]


def forget_origin_main(fx):
    """A remote that was added and never fetched."""
    git(["update-ref", "-d", "refs/remotes/origin/main"], fx.root)


def test_a_remote_never_fetched_still_gets_the_birth_line(studio):
    forget_origin_main(studio)
    notes = born(studio)
    assert not [n for n in notes if "NOT SENT" in n], notes
    assert births(studio, "origin/main") == births(studio) != []


def test_a_remote_never_fetched_and_unreachable_says_the_line_is_unsent(studio):
    forget_origin_main(studio)
    git(["remote", "set-url", "origin", str(studio.tmp / "nowhere.git")], studio.root)
    notes = born(studio)
    [birth] = births(studio)
    assert [n for n in notes if "NOT SENT" in n and birth in n], notes


@pytest.mark.parametrize("how", ["--no-commit", "side branch"])
def test_an_opted_out_birth_pushes_nothing(studio, how):
    if how == "side branch":
        git(["checkout", "-q", "-b", "side"], studio.root)
    before = origin_head(studio)
    born(studio, *(["--no-commit"] if how == "--no-commit" else []))
    git(["fetch", "-q"], studio.root)
    assert origin_head(studio) == before


def test_a_stream_id_is_not_mistaken_for_the_shared_log():
    lineage = _load("birth_line_lineage", TOOLS / "tropo-lineage.py")
    assert lineage._bare_id_from_emit('{"id": "00000007"}\n') == "00000007"
    assert lineage._bare_id_from_emit('{"id": "evt_0123456789abcdef_00000007"}\n') is None
    assert lineage._bare_id_from_emit("nothing printed\n") is None
