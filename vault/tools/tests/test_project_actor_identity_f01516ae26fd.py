"""f01516ae26fd: in Argo no crew agent could create a project.

`tropo-project.py --as metis new ...` wrote the project record and its decision list, then refused with "project is
unavailable to this actor". `actor_identity` returned the agent's own record uid (metis 9fc001c3), which the installed
access authority does not know; the authority knows the party uid (7c017d1f), the uid of the agent's principal record.
An unknown id is given only the always-readable `os` segment, and a project is born into the Studio's own segment, so
the creator could not see what it had just made. Two faults: the wrong identity, and a refusal AFTER the first write.

Run: python3 -m pytest vault/tools/tests/test_project_actor_identity_f01516ae26fd.py -q
"""
from __future__ import annotations

import importlib.util
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import project_creation, viewer_projection  # noqa: E402


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


project_tool = _load("tropo_project_f01516ae26fd", "tropo-project.py")
roadmap_tool = _load("tropo_roadmap_f01516ae26fd", "tropo-roadmap.py")

RECORD_UID, PARTY_UID = "a1b2c3d4", "e5f6a7b8"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")


def studio(tmp_path: Path, *, principal: str | None = "active", party: bool = True, installed: bool = True,
           principal_class: str = "agent-executive") -> Path:
    """An agent record (`builder`, uid a1b2c3d4, party_uid e5f6a7b8) and, optionally, the principal record the party
    uid names (`principal` is its status, None for none). `installed` leaves the footprint of an installed access
    authority (a group registry); without it the Studio is standalone, which grants its resident every segment."""
    if installed:
        _write(tmp_path / "vault/00-group-registry.jsonl", "")
    _write(tmp_path / f"vault/agents/{RECORD_UID}.md", f"""
        ---
        uid: {RECORD_UID}
        agent: builder
        {f"party_uid: {PARTY_UID}" if party else ""}
        ---
        """)
    if principal:
        _write(tmp_path / f"vault/files/{PARTY_UID}.md", f"""
            ---
            uid: {PARTY_UID}
            type: principal
            name: builder
            principal_class: {principal_class}
            status: {principal}
            ---
            """)
    return tmp_path


# --- the identity ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("requested", ["builder", RECORD_UID, PARTY_UID])
def test_an_agent_acts_as_the_principal_the_authority_knows_however_it_is_named(tmp_path, requested):
    root = studio(tmp_path)
    assert project_tool.actor_identity(root, requested, None) == (PARTY_UID, "builder")


def test_a_studio_with_no_principal_record_keeps_the_agents_own_uid(tmp_path):
    """A standalone Studio has no such record: nothing changes for it."""
    root = studio(tmp_path, principal=None)
    assert project_tool.actor_identity(root, "builder", None) == (RECORD_UID, "builder")
    assert project_tool.actor_identity(root, RECORD_UID, None) == (RECORD_UID, "builder")


def test_a_superseded_principal_is_not_the_identity(tmp_path):
    root = studio(tmp_path, principal="superseded")
    assert project_tool.actor_identity(root, "builder", None) == (RECORD_UID, "builder")


def test_an_agent_with_no_party_uid_keeps_its_own_uid(tmp_path):
    root = studio(tmp_path, party=False)
    assert project_tool.actor_identity(root, "builder", None) == (RECORD_UID, "builder")


def test_a_party_uid_that_names_another_agents_principal_is_not_borrowed(tmp_path):
    """The agent's party uid must name a principal record. A principal that merely exists under some other uid is no
    reason to change the identity."""
    root = studio(tmp_path, principal=None)
    _write(root / "vault/files/11112222.md", """
        ---
        uid: 11112222
        type: principal
        name: builder
        status: active
        ---
        """)
    assert project_tool.actor_identity(root, "builder", None) == (RECORD_UID, "builder")


def test_a_standalone_studio_keeps_the_record_uid_even_when_its_agents_have_principal_records(tmp_path):
    """maz-crew is standalone and every agent there has a live principal record: nothing it stores may change (reader 2,
    F3). A standalone Studio grants its resident every segment, so the record uid already sees everything."""
    root = studio(tmp_path, installed=False)
    assert project_tool.actor_identity(root, "builder", None) == (RECORD_UID, "builder")


def test_an_agent_never_borrows_a_humans_visibility(tmp_path):
    """The party_uid must name an AGENT principal (reader 2, F4): a human party would make the agent that human."""
    root = studio(tmp_path, principal_class="human")
    assert project_tool.actor_identity(root, "builder", None) == (RECORD_UID, "builder")


def test_an_archived_principal_is_not_the_identity(tmp_path):
    root = studio(tmp_path)
    path = root / f"vault/files/{PARTY_UID}.md"
    path.write_text(path.read_text().replace("status: active", "status: active\nstate: archived"))
    assert project_tool.actor_identity(root, "builder", None) == (RECORD_UID, "builder")


def test_a_retired_principal_is_not_the_identity(tmp_path):
    """The principal capsule: `active` is the only live value; a retired principal can no longer newly attest."""
    root = studio(tmp_path, principal="retired")
    assert project_tool.actor_identity(root, "builder", None) == (RECORD_UID, "builder")


@pytest.mark.parametrize("cls,expected", [("agent-executive", PARTY_UID), ("agent-companion", PARTY_UID),
                                          ("agent", PARTY_UID), ("agentic-human", RECORD_UID),
                                          ("", RECORD_UID), ("human", RECORD_UID)])
def test_only_an_agent_class_counts_not_any_word_that_starts_with_agent(tmp_path, cls, expected):
    root = studio(tmp_path, principal_class=cls)
    assert project_tool.actor_identity(root, "builder", None)[0] == expected, cls


def test_an_all_digit_party_uid_is_read_as_text_by_every_resolver(tmp_path):
    """`01234567` loads as an octal integer from raw front matter: every resolver must read identifiers as text (second
    read, F12), so they all agree with each other and with the record."""
    from lib import agent_viewer, project_bring, project_decisions
    party = "01234567"
    root = studio(tmp_path)
    for path in (root / f"vault/files/{PARTY_UID}.md",):
        path.rename(root / f"vault/files/{party}.md")
        (root / f"vault/files/{party}.md").write_text((root / f"vault/files/{party}.md").read_text().replace(PARTY_UID, party))
    (root / "agents/builder").mkdir(parents=True)
    _write(root / f"vault/agents/{RECORD_UID}.md", f"""
        ---
        uid: {RECORD_UID}
        type: agent
        agent: builder
        party_uid: "{party}"
        ---
        """)
    # Unquoted, as agent records are written
    (root / f"vault/agents/{RECORD_UID}.md").write_text(
        (root / f"vault/agents/{RECORD_UID}.md").read_text().replace(f'party_uid: "{party}"', f"party_uid: {party}"))
    answers = {
        "actor_identity": project_tool.actor_identity(root, "builder", None)[0],
        "actor_of": project_bring.actor_of(root, "builder")[0],
        "of_record": agent_viewer.viewer_uid_of_record(root, RECORD_UID),
        "decisions": project_decisions._agent(root, "builder")["viewer"],
    }
    assert set(answers.values()) == {party}, answers


def test_the_decisions_worksheet_resolves_a_slug_and_a_record_uid_the_same_way(tmp_path):
    from lib import project_check
    root = studio(tmp_path)
    (root / "agents/builder").mkdir(parents=True)
    _write(root / "agents/builder/builder-activation.md", f"""
        ---
        agent_uid: {RECORD_UID}
        ---
        """)
    assert project_check._principal(root, "builder") == PARTY_UID
    assert project_check._principal(root, RECORD_UID) == PARTY_UID
    assert project_check._principal(root, PARTY_UID) == PARTY_UID
    assert project_check._principal(studio(tmp_path / "solo", installed=False), RECORD_UID) == RECORD_UID


def test_the_decisions_worksheet_resolves_a_persons_name_as_every_other_verb_does(tmp_path):
    """`decisions <p> check --as mike` was a viewer with no group (second and third read, F16): the worksheet resolved a
    person's name by its own rules while every other verb resolved it. It asks the one resolver first."""
    from lib import project_check
    root = studio(tmp_path)
    _write(root / "vault/files/7b921d17.md", """
        ---
        uid: 7b921d17
        type: principal
        name: mike-maziarz
        slug_aliases: [mike-maziarz, mike, maz]
        principal_class: human
        status: active
        ---
        """)
    for name in ("mike", "maz", "mike-maziarz", "7b921d17"):
        assert project_check._principal(root, name) == "7b921d17", name
    assert project_check._principal(root, "nobody-at-all") == "nobody-at-all", "an unresolvable name stays a viewer with no group"


def test_an_all_digit_agent_record_uid_in_an_activation_file_is_read_as_text(tmp_path, monkeypatch):
    """`agent_uid: 01234567` in an activation file loaded as the octal integer 342391 in two resolvers (third read, F18):
    neither the record nor the party. It is read as text now, by one helper."""
    from lib import agent_viewer, pair_move, project_check
    record = "01234567"
    root = studio(tmp_path, principal=None)
    _write(root / f"vault/files/{PARTY_UID}.md", f"""
        ---
        uid: {PARTY_UID}
        type: principal
        name: builder
        principal_class: agent-executive
        status: active
        ---
        """)
    (root / f"vault/agents/{RECORD_UID}.md").rename(root / f"vault/agents/{record}.md")
    _write(root / f"vault/agents/{record}.md", f"""
        ---
        uid: {record}
        type: agent
        agent: builder
        party_uid: {PARTY_UID}
        ---
        """)
    (root / "agents/builder").mkdir(parents=True)
    activation = root / "agents/builder/builder-activation.md"
    activation.write_text(f"---\nagent_uid: {record}\n---\n")           # unquoted, as activation pointers are written
    assert agent_viewer.agent_uid_of_activation(activation) == record
    assert agent_viewer.agent_uid_of_activation(root / "no-such-file.md", "dflt") == "dflt"
    asked = []

    class Projection:
        def filter_visible_uids(self, uids, viewer):
            asked.append(viewer.principal_uid)
            return _Result(ok=True, value=tuple(uids))
    monkeypatch.setattr(viewer_projection.ViewerProjection, "from_repo_root", classmethod(lambda cls, r: Projection()))
    assert pair_move.visible(root, "builder", [{"uid": "f0150000bbbb"}]) == {"f0150000bbbb"}
    assert asked == [PARTY_UID], asked


def test_the_worksheets_activation_branch_reads_an_all_digit_agent_uid_as_text(tmp_path):
    """The activation branch is reached only for an agent with a pointer and no `vault/agents` record: the declared uid
    comes back as written, not as an octal integer (third read, F18, the branch the other test cannot reach)."""
    from lib import project_check
    root = studio(tmp_path, principal=None)
    (root / "vault/agents" / f"{RECORD_UID}.md").unlink()
    (root / "agents/ghosty").mkdir(parents=True)
    (root / "agents/ghosty/ghosty-activation.md").write_text("---\nagent_uid: 01234567\n---\n")
    assert project_check._principal(root, "ghosty") == "01234567"


def test_two_records_of_one_name_resolve_the_same_way_every_time(tmp_path):
    """glob order is the filesystem's: the first record by name wins, always (reader 2, F9)."""
    root = studio(tmp_path)
    _write(root / "vault/agents/00000001.md", f"""
        ---
        uid: 00000001
        agent: builder
        ---
        """)
    assert project_tool.actor_identity(root, "builder", None) == ("00000001", "builder")


# --- every verb gets the one answer (reader 2, F1, F2, F7) ------------------------------------------------------------
def test_bring_and_the_move_check_resolve_an_agent_the_way_actor_identity_does(tmp_path):
    from lib import agent_viewer, project_bring
    root = studio(tmp_path)
    (root / "agents/builder").mkdir(parents=True)
    _write(root / f"vault/agents/{RECORD_UID}.md", f"""
        ---
        uid: {RECORD_UID}
        type: agent
        agent: builder
        party_uid: {PARTY_UID}
        ---
        """)
    assert project_bring.actor_of(root, "builder")[:1] == (PARTY_UID,)
    assert project_bring.actor_of(root, RECORD_UID)[:1] == (PARTY_UID,)
    assert agent_viewer.viewer_uid_of_record(root, RECORD_UID) == PARTY_UID
    assert agent_viewer.viewer_uid_of_record(root, "99998888") == "99998888", "a uid that is no agent record is left alone"
    standalone = studio(tmp_path / "solo", installed=False)
    assert agent_viewer.viewer_uid_of_record(standalone, RECORD_UID) == RECORD_UID


def test_the_move_check_maps_an_agent_slug_from_activation_intake_to_who_the_authority_knows(tmp_path, monkeypatch):
    """Activation intake passes the agent's SLUG as the visibility principal; pair_move.visible reads the activation
    file's `agent_uid` (the record uid) and must hand the authority the principal it knows (reader 2, F1, F7)."""
    from lib import pair_move
    root = studio(tmp_path)
    (root / "agents/builder").mkdir(parents=True)
    _write(root / "agents/builder/builder-activation.md", f"""
        ---
        agent_uid: {RECORD_UID}
        ---
        """)
    asked = []

    class Projection:
        def filter_visible_uids(self, uids, viewer):
            asked.append(viewer.principal_uid)
            return _Result(ok=True, value=tuple(uids))
    monkeypatch.setattr(viewer_projection.ViewerProjection, "from_repo_root", classmethod(lambda cls, r: Projection()))
    assert pair_move.visible(root, "builder", [{"uid": "f0150000bbbb"}]) == {"f0150000bbbb"}
    assert asked == [PARTY_UID], asked


def test_answering_as_an_agent_still_answers_to_its_owner_forms(tmp_path):
    """`_answers_to` compared the answering viewer (now the party uid) with the agent's record uid: an owner written as
    `builder-g12` or as the record uid stopped answering to its own agent (reader 2, F2)."""
    from lib import project_decisions
    root = studio(tmp_path)
    (root / "agents/builder").mkdir(parents=True)
    _write(root / f"vault/agents/{RECORD_UID}.md", f"""
        ---
        uid: {RECORD_UID}
        type: agent
        agent: builder
        party_uid: {PARTY_UID}
        ---
        """)
    actor, viewer = "builder", PARTY_UID
    for owner in ("builder", "builder-g12", RECORD_UID, PARTY_UID):
        assert project_decisions._answers_to(root, owner, actor=actor, viewer=viewer, asserted=None), owner
    assert not project_decisions._answers_to(root, "someone-else", actor=actor, viewer=viewer, asserted=None)


# --- the refusal after the first write -------------------------------------------------------------------------------
class _Result(SimpleNamespace):
    pass


def _fakes(monkeypatch, tmp_path, *, predicted, seen, scope="", record=None):
    """new_project with its collaborators replaced, to see what it does before and after the point of no return."""
    written = []
    parent = "2d5f9b04"

    class Projection:
        def filter_visible_uids(self, uids, viewer):
            return _Result(ok=True, value=tuple(uids))

        def visible_segments(self, viewer):
            return seen(viewer)

        def segment_of_new_record(self, rec, studio_root):
            if record is not None:
                record.append(rec)
            return predicted

    class Renderer:
        @staticmethod
        def project_visibility(root, uid, index):
            return None, Projection()

        @staticmethod
        def source_index(root):
            raise RuntimeError("reached the write path")

    prepared = SimpleNamespace(uid="f0150000aaaa", path=tmp_path / "vault/files/new-project-f0150000aaaa.md",
                               text=f"---\nuid: f0150000aaaa\ntype: project\n{scope}---\n\nbody\n")
    mint = SimpleNamespace(prepare_birth=lambda *a, **k: prepared, _resolve_inbox_project=lambda root: (parent, None))
    monkeypatch.setattr(project_creation, "_tool", lambda name: mint)
    monkeypatch.setattr(project_creation, "matches", lambda *a, **k: [])
    monkeypatch.setattr(project_creation, "check_home", lambda *a, **k: None)
    monkeypatch.setattr(project_creation, "freshen", lambda *a, **k: written.append(a))
    from lib import project_decisions
    monkeypatch.setattr(project_decisions, "prepare_with_new_list",
                        lambda *a, **k: (written.append("prepare_with_new_list"), ("text", SimpleNamespace(uid="d", path="p", text="t")))[1])
    return Renderer, {parent: {"type": "project"}}, written


def _new(renderer, index, tmp_path, actor="9fc001c3"):
    return project_creation.new_project(tmp_path, "A project", None, "a-project", False, actor, "builder", renderer, index)


def _segments(*names):
    return lambda viewer: _Result(ok=True, value=frozenset(names))


def test_an_actor_who_would_not_see_the_new_project_is_refused_before_anything_is_written(monkeypatch, tmp_path):
    renderer, index, written = _fakes(monkeypatch, tmp_path, predicted="b2e8d914", seen=_segments("os"))
    with pytest.raises(ValueError, match="nothing was written"):
        _new(renderer, index, tmp_path)
    assert written == [], "the refusal came after a write"


def test_the_prediction_is_given_what_the_projection_builds_for_the_record_once_it_is_indexed(monkeypatch, tmp_path):
    """The declared scope and the synthesized path `vault/files/<uid>.md`, as SourceGraphSource.record does (reader 2, F5),
    so a project template that stamps a scope is predicted the way it will be read."""
    for scope, expected in (("", None), ("extraction_scope: ship\n", "ship")):
        seen_records = []
        renderer, index, written = _fakes(monkeypatch, tmp_path, predicted="b2e8d914",
                                          seen=_segments("os", "b2e8d914"), scope=scope, record=seen_records)
        with pytest.raises(RuntimeError, match="reached the write path"):
            _new(renderer, index, tmp_path)
        assert seen_records == [{"uid": "f0150000aaaa", "extraction_scope": expected,
                                 "path": "vault/files/f0150000aaaa.md"}], seen_records


def test_an_actor_who_would_see_it_goes_on_to_write(monkeypatch, tmp_path):
    renderer, index, written = _fakes(monkeypatch, tmp_path, predicted="b2e8d914", seen=_segments("os", "b2e8d914"))
    with pytest.raises(RuntimeError, match="reached the write path"):
        _new(renderer, index, tmp_path)
    assert written, "an actor who can see the segment was stopped"


@pytest.mark.parametrize("label,predicted,seen", [
    ("standalone: the projection cannot predict", None, _segments("os")),
    ("the authority could not resolve visibility", "b2e8d914", lambda viewer: _Result(ok=False, error="unresolved")),
])
def test_when_it_cannot_be_said_the_check_refuses_nothing(monkeypatch, tmp_path, label, predicted, seen):
    """'I cannot see' is never 'you are wrong': the old behaviour stands, and the later check still guards."""
    renderer, index, written = _fakes(monkeypatch, tmp_path, predicted=predicted, seen=seen)
    with pytest.raises(RuntimeError, match="reached the write path"):
        _new(renderer, index, tmp_path)
    assert written, label


# --- the projection's own prediction ---------------------------------------------------------------------------------
def _projection(*, standalone: bool, aliases: dict):
    projection = viewer_projection.ViewerProjection.__new__(viewer_projection.ViewerProjection)
    projection._standalone_root = Path("/studio") if standalone else None
    projection._legacy_segment_aliases = aliases
    return projection


def test_the_projection_predicts_a_new_records_segment_through_the_authoritys_aliases(monkeypatch, tmp_path):
    monkeypatch.setattr(viewer_projection, "derive_segment", lambda rec, root: "private")
    projection = _projection(standalone=False, aliases={"private": "b2e8d914"})
    assert projection.segment_of_new_record({"uid": "x", "path": "vault/files/x.md"}, tmp_path) == "b2e8d914"
    assert _projection(standalone=False, aliases={}).segment_of_new_record({"uid": "x", "path": "p"}, tmp_path) == "private"


def test_the_projection_does_not_predict_in_a_standalone_read_or_when_the_derivation_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(viewer_projection, "derive_segment", lambda rec, root: "os")
    assert _projection(standalone=True, aliases={}).segment_of_new_record({"uid": "x", "path": "p"}, tmp_path) is None

    def broken(rec, root):
        raise OSError("manifest unreadable")
    monkeypatch.setattr(viewer_projection, "derive_segment", broken)
    assert _projection(standalone=False, aliases={}).segment_of_new_record({"uid": "x", "path": "p"}, tmp_path) is None
