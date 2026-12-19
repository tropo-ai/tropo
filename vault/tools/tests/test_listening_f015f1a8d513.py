"""f015f1a8d513, v1.106 item 11 tranche one: the listen curve with a fake clock, the age of open requests, and the one
warning rule with injected evidence. Every file and event is invented.

    python3 -B -m pytest vault/tools/tests/test_listening_f015f1a8d513.py
"""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import listening  # noqa: E402

FULL, CONCIERGE = "executive-class-full-curve", "concierge-class-skip-tight-loop"
ME, PEER = "aaaa00000001", "aaaa00000002"
# The real case (16 December 2026): the item 11 question waited 54 minutes for its answer.
ASKED = datetime(2026, 12, 16, 5, 18, tzinfo=timezone.utc)
MINUTES = lambda n: ASKED + timedelta(minutes=n)  # noqa: E731


def request(uid="evt_q", at=ASKED, source=ME, subject=PEER):
    return {uid: {"event_uid": uid, "time": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "source_uid": source,
                  "subject": subject, "data": {"reply_required": True, "headline": "an invented question"}}}


def studio(tmp_path, declared=f"continuous_listen: {FULL}\n"):
    (tmp_path / "vault/agents").mkdir(parents=True)
    (tmp_path / "vault/agents/x.md").write_text(f"---\nagent: me\nparty_uid: '{ME}'\n{declared}---\n")
    return tmp_path


@pytest.mark.parametrize("cls, minute, seconds", [
    (FULL, 0, 60), (FULL, 4.9, 60), (FULL, 5, 300), (FULL, 34.9, 300), (FULL, 35, 1200), (FULL, 94.9, 1200),
    (FULL, 95, 3600), (CONCIERGE, 0, 300), (CONCIERGE, 29.9, 300), (CONCIERGE, 30, 1200), (CONCIERGE, 90, 3600)])
def test_each_class_follows_its_curve_on_a_fake_clock(cls, minute, seconds):
    assert listening.next_interval(cls, minute * 60) == seconds


def test_nothing_open_is_ambient_opt_outs_do_not_poll_and_the_undeclared_keep_sixty():
    assert listening.next_interval(FULL, None) == 3600
    assert listening.next_interval("none", 0) is None and listening.next_interval("sa-class-opt-out", None) is None
    assert listening.next_interval(None, 7200) == 60


def test_a_turn_that_costs_minutes_skips_the_tight_phase():
    assert listening.next_interval(FULL, 0, turn_costs_minutes=True) == 300
    assert listening.next_interval(FULL, 31 * 60, turn_costs_minutes=True) == 1200


@pytest.mark.parametrize("declared, expected", [
    (f"continuous_listen: {FULL}\n", (FULL, "declared")), ("", (None, "absent")),
    ("continuous_listen: whenever\n", (None, "invalid")), ("continuous_listen: none\n", ("none", "declared"))])
def test_the_class_is_read_from_the_agents_entry(tmp_path, declared, expected):
    assert listening.declared_class(studio(tmp_path, declared), ME) == expected


def ask(root, minute, pending, asked=None, **more):
    return listening.plan(root, "me", ME, "M1", now=MINUTES(minute), triggers=(pending, asked or dict(pending)), **more)


def numbered(n, at=ASKED, writer="aaaaaaaaaaaaaaaa", **more):
    return request(f"evt_{writer}_{n:08d}", at, **more)


def test_an_old_request_never_restarts_the_curve_across_re_arms_and_a_new_one_does(tmp_path):
    root = studio(tmp_path)
    old = numbered(1)
    assert ask(root, 1, old)["next_interval_s"] == 60
    assert ask(root, 40, old)["next_interval_s"] == 1200  # re-armed: same request, same phase
    both = {**old, **numbered(1, MINUTES(41), "bbbbbbbbbbbbbbbb", source=PEER, subject=ME)}
    assert ask(root, 42, both)["next_interval_s"] == 60  # a new request, in the other direction
    assert ask(root, 43, {}, both)["next_interval_s"] == 3600  # nothing pending


def test_two_hundred_and_one_old_requests_stay_old_on_every_hourly_re_arm(tmp_path):
    """Argus A228's case: a capped record evicted the oldest and then dated them new, giving 3600, 60, 60."""
    root = studio(tmp_path)
    many = {}
    for n in range(1, 202):
        many.update(numbered(n))
    assert [ask(root, minute, many)["next_interval_s"] for minute in (200, 260, 320)] == [3600, 3600, 3600]
    record = (root / listening.STATE.format("me", "M1")).read_text()
    assert len(record) < 200, "the record grew with the number of requests"
    assert ask(root, 321, {**many, **numbered(202, MINUTES(321))})["next_interval_s"] == 60  # and a new one still counts


def test_a_request_delivered_late_is_new_to_a_listener_that_was_already_listening(tmp_path):
    root = studio(tmp_path)
    ask(root, 0, {})
    assert ask(root, 180, numbered(5))["next_interval_s"] == 60


def test_a_first_listener_dates_a_request_from_when_it_was_written(tmp_path):
    assert ask(studio(tmp_path), 180, numbered(1))["next_interval_s"] == 3600


def test_an_override_has_the_thirty_second_floor_and_an_unsent_message_caps_the_wait(tmp_path):
    root = studio(tmp_path)
    old = numbered(1)
    assert ask(root, 180, old, interval=90)["next_interval_s"] == 90
    assert ask(root, 180, old, interval=0)["next_interval_s"] == 30
    assert ask(root, 180, old, unsent={"me": 1})["next_interval_s"] == 180  # item 10 stays three minutes
    assert ask(root, 1, old, unsent={"me": 1})["next_interval_s"] == 60


def warn(evidence, minute, told=None, requests=None):
    return listening.due_warnings(requests or request(), evidence, set() if told is None else told,
                                  now=MINUTES(minute))


def test_one_warning_after_thirty_minutes_only_with_fresh_evidence_for_both_ends():
    fresh = {ME: MINUTES(30), PEER: MINUTES(29)}
    told = set()
    assert warn(fresh, 29, told) == []
    assert warn(fresh, 31, told) == ["evt_q"]
    assert warn({ME: MINUTES(53), PEER: MINUTES(53)}, 54, told) == []  # once


@pytest.mark.parametrize("evidence", [
    None, {}, {ME: MINUTES(53)}, {PEER: MINUTES(53)}, {ME: MINUTES(53), PEER: MINUTES(20)},
    {ME: MINUTES(53), PEER: MINUTES(70)}])
def test_stale_one_sided_or_future_evidence_never_warns(evidence):
    assert warn(evidence, 54) == []


def test_the_age_is_shown_with_liveness_unknown(tmp_path, monkeypatch):
    root = studio(tmp_path)
    monkeypatch.setattr(listening, "open_requests", lambda *a, **k: request())
    lines = listening.age_lines(root, now=MINUTES(54))
    assert "54 min  evt_q  me -> " in lines[0] and "an invented question" in lines[0]
    assert "unknown" in lines[-1]


def test_a_reply_that_closes_the_request_removes_it(tmp_path):
    from lib import event_identity
    ask_event = {"specversion": "1.0", "type": "tropo.message.sent", "id": "00000001", "source_uid": ME,
                 "subject": PEER, "time": "2026-12-16T05:18:00Z", "data": {"reply_required": True}}
    bus = tmp_path / "vault/events/00-events.jsonl"
    bus.parent.mkdir(parents=True)
    bus.write_text(json.dumps(ask_event) + "\n")
    assert len(listening.open_requests(tmp_path, {ME})) == 1
    reply = {"specversion": "1.0", "type": "tropo.message.replied", "id": "00000002", "source_uid": PEER,
             "subject": ME, "time": "2026-12-16T06:12:00Z", "correlationid": "00000001",
             "data": {"final": True, "body": "done"}}
    with bus.open("a") as handle:
        handle.write(json.dumps(reply) + "\n")
    assert listening.open_requests(tmp_path, {ME}) == {}
    assert event_identity.load_event_union(tmp_path)  # the control: the events were read, not missing


@pytest.mark.parametrize("kind, author, data, polling, open_", [
    ("tropo.message.acked", PEER, {}, 0, 1),                                   # an ack ends polling, still owed
    ("tropo.message.replied", PEER, {"final": False, "body": "on it"}, 0, 1),  # so does a reply that is not final
    ("tropo.message.replied", PEER, {"final": True, "body": "done"}, 0, 0),
    ("tropo.message.sent", PEER, {"body": "answered this way"}, 0, 1),         # the inbox counts it, so polling does
    ("tropo.message.sent", ME, {"body": "any news?"}, 1, 1),                   # the asker's own follow-up answers nothing
    ("tropo.message.acked", "aaaa00000009", {}, 1, 1),                         # Argus A228: a third party's ack
    ("tropo.message.replied", "aaaa00000009", {"final": False, "body": "I will tell them"}, 1, 1),
    ("tropo.message.acked", "bbbb00000002", {}, 0, 1),                         # the addressee's agent-root uid
])
def test_an_answer_ends_polling_and_only_a_final_one_closes_the_obligation(tmp_path, kind, author, data, polling, open_):
    asked = {"specversion": "1.0", "type": "tropo.message.sent", "id": "evt_aaaaaaaaaaaaaaaa_00000001",
             "event_uid": "evt_aaaaaaaaaaaaaaaa_00000001", "source_uid": ME, "subject": PEER,
             "time": "2026-12-16T05:18:00Z", "data": {"reply_required": True}}
    answer = {"specversion": "1.0", "type": kind, "id": "evt_bbbbbbbbbbbbbbbb_00000001",
              "event_uid": "evt_bbbbbbbbbbbbbbbb_00000001", "source_uid": author, "subject": ME,
              "time": "2026-12-16T06:12:00Z", "correlationid": asked["id"], "data": data}
    bus = tmp_path / "vault/events/00-events.jsonl"
    bus.parent.mkdir(parents=True)
    bus.write_text(json.dumps(asked) + "\n" + json.dumps(answer) + "\n")
    agents = tmp_path / "vault/agents"
    agents.mkdir(parents=True)
    (agents / "peer.md").write_text(f"---\nagent: peer\nparty_uid: '{PEER}'\nagent_root_uid: bbbb00000002\n---\n")
    assert len(listening.polling_triggers(tmp_path, ME)[0]) == polling
    assert len(listening.open_requests(tmp_path, {ME})) == open_


ROOT_ME, ROOT_PEER = "bbbb00000001", "bbbb00000002"


def on_bus(tmp_path, *events):
    """A fixture Studio whose two agents each have a party and an agent-root uid, with these events on its bus."""
    agents = tmp_path / "vault/agents"
    agents.mkdir(parents=True, exist_ok=True)
    for slug, party, root in (("me", ME, ROOT_ME), ("peer", PEER, ROOT_PEER)):
        (agents / f"{slug}.md").write_text(f"---\nagent: {slug}\nparty_uid: '{party}'\nagent_root_uid: {root}\n"
                                           f"continuous_listen: {FULL}\n---\n")
    bus = tmp_path / "vault/events/00-events.jsonl"
    bus.parent.mkdir(parents=True, exist_ok=True)
    bus.write_text("".join(json.dumps(event) + "\n" for event in events))
    return tmp_path


def event(n, source, subject, kind="tropo.message.sent", at="2026-12-16T05:18:00Z", **more):
    uid = f"evt_aaaaaaaaaaaaaaaa_{n:08d}"
    made = {"specversion": "1.0", "type": kind, "id": uid, "event_uid": uid, "source_uid": source,
            "subject": subject, "time": at, "data": {"reply_required": True}}
    made.update(more)
    return made


@pytest.mark.parametrize("source, subject", [
    (PEER, ROOT_ME), (ROOT_PEER, ME), (ROOT_ME, PEER), (ME, ROOT_PEER)],
    ids=["in-to-my-root", "in-from-their-root", "out-from-my-root", "out-to-their-root"])
def test_a_listener_hears_requests_on_both_its_identities_in_both_directions(tmp_path, source, subject):
    root = on_bus(tmp_path, event(1, source, subject))
    pending, asked = listening.polling_triggers(root, ME)
    assert len(pending) == 1 and len(asked) == 1, (pending, asked)
    first = listening.plan(root, "me", ME, "M1", now=MINUTES(1))
    assert first["polling_triggers"] == 1 and first["next_interval_s"] == 60, first
    again = listening.plan(root, "me", ME, "M1", now=MINUTES(40))  # re-armed
    assert again["next_interval_s"] == 1200, again


def test_the_addressee_answering_from_its_other_identity_ends_polling(tmp_path):
    ask_root = event(1, ME, ROOT_PEER)
    ack = event(2, PEER, ME, "tropo.message.acked", correlationid=ask_root["id"], data={})
    root = on_bus(tmp_path, ask_root, ack)
    assert listening.polling_triggers(root, ME)[0] == {}
    assert len(listening.open_requests(root, listening.identities(root)[ME])) == 1  # still owed: no final reply
    assert listening.names(root)[ROOT_PEER] == "peer"


def test_every_open_request_can_be_listed_with_its_id(tmp_path, monkeypatch):
    many = {}
    for n in range(1, 12):
        many.update(numbered(n, MINUTES(-n)))
    monkeypatch.setattr(listening, "open_requests", lambda *a, **k: many)
    root = studio(tmp_path)
    short = listening.age_lines(root, now=MINUTES(54))
    assert "1 more: tropo-studio-status.py --requests full" in short[-2]
    full = listening.age_lines(root, now=MINUTES(54), limit=None)
    assert all(any(uid in line for line in full) for uid in many) and len(full) == len(many) + 1


def test_the_watch_prints_the_plan_as_json_and_the_background_watch_keeps_sixty(tmp_path, capsys, monkeypatch):
    spec = importlib.util.spec_from_file_location("watch_curve", TOOLS / "tropo-watch.py")
    watch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(watch)
    root = studio(tmp_path)
    watch.identity = lambda where, slug: (ME, None)
    monkeypatch.setattr(listening, "polling_triggers", lambda *a, **k: ({}, {}))
    assert watch.main(["--as", "me", "--studio", str(root), "--curve"]) == watch.WOKE
    said = json.loads(capsys.readouterr().out.strip())
    assert said["next_interval_s"] == 3600 and said["class"] == FULL and said["poll"]
    source = (TOOLS / "tropo-watch.py").read_text()
    assert "interval = 60.0 if args.interval is None else args.interval" in source


def test_the_status_shows_open_requests_in_both_reports():
    tree = ast.parse((TOOLS / "tropo-studio-status.py").read_text())
    callers = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
               for node in ast.walk(fn) if isinstance(node, ast.Name) and node.id == "section_requests"}
    assert {"main", "report_uninitialised"} <= callers
