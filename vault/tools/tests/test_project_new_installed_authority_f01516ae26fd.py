"""f01516ae26fd at the command line, in a Studio with an INSTALLED access authority (the Argo shape).

The unit tests (test_project_actor_identity_f01516ae26fd.py) pin the pieces; this file runs `tropo-project.py new` the way
a crew agent does. The fixture Studio gets a real signed authority (the one the project-board suite installs): a private
group whose only member is Alice's principal. The agent record names a principal in `party_uid`, as Argo's agent records
do. Before the fix the agent resolved to its own record uid, which no group knows, so `new` wrote the project and its
decision list and then refused.

Run: python3 -m pytest vault/tools/tests/test_project_new_installed_authority_f01516ae26fd.py -q
"""
from __future__ import annotations

import subprocess
import sys

import pytest

from tests.test_b4a_audience_integration import _claim, _group, _install_on_disk
from tests.test_project_board_f015183c35de import A, B, P, public_project, refresh, seed
from tests.test_project_inbox_on_activation import snapshot
from tests.test_project_new_adopt_f0157a7fe3de import TOOLS, cli, fx  # noqa: F401  (fx is the pytest fixture)

AGENT_RECORD = "vault/agents/aaaa00000044.md"
INBOX = "aaaa0002"


def install(fx, *, party: str, party_class: str = "agent-executive") -> None:
    """Alice (A) and Bob (B) are principals; only Alice is in the private group; the agent names `party` as its party."""
    public_project(fx, P)
    public_project(fx, INBOX)                         # the parent `new` picks by default, readable by everyone
    seed(fx, A, "Alice", "principal", parents=[], principal_class=party_class, status="active")   # `active` is the live value
    seed(fx, B, "Bob", "principal", parents=[], principal_class="agent-executive", status="active")
    _install_on_disk(fx.root, [_group("deadbeef", "private", members=[A], owner=A)], [_claim(A), _claim(B)],
                     private_uid="deadbeef")
    record = fx.root / AGENT_RECORD
    text = record.read_text()
    assert "party_uid" not in text
    record.write_text(text.replace("agent: researcher\n", f"agent: researcher\nparty_uid: {party}\n", 1))
    assert f"party_uid: {party}" in record.read_text()
    subprocess.run(['git', 'add', 'vault/agents'], cwd=fx.root, check=True)   # a derivation input must be committed
    refresh(fx)                                      # the index must see the public parent and the principals


def test_an_agent_whose_principal_the_authority_knows_creates_a_whole_project(fx):  # noqa: F811
    install(fx, party=A)
    result = cli(fx, "new", "Argo Workshop")
    uid = result["project"]
    assert (fx.root / result["home"]).is_dir() and result["decision_list"]
    assert result["board"]["target"] and (fx.root / result["board"]["target"]).is_file()
    assert uid in "".join(p.name for p in fx.studio.files.glob("*.md")), "the project record was not written"


def test_an_agent_the_authority_does_not_know_is_refused_before_anything_is_written(fx):  # noqa: F811
    """Bob is a principal but not in the group, so the project (born private) is not his to see: the old behaviour wrote
    the project and its decision list, THEN refused."""
    install(fx, party=B)
    before = snapshot(fx.studio.files), snapshot(fx.root / "projects")
    refused = cli(fx, "new", "Argo Workshop", ok=False)
    assert "nothing was written" in refused.stderr, refused.stderr
    assert (snapshot(fx.studio.files), snapshot(fx.root / "projects")) == before, "a refused new left a record behind"
    assert "Traceback" not in refused.stderr


def test_an_agent_with_no_party_uid_in_an_installed_studio_is_refused_cleanly(fx):  # noqa: F811
    """Its own record uid is not known to the authority: refused up front, not after the write."""
    install(fx, party=A)
    record = fx.root / AGENT_RECORD
    record.write_text(record.read_text().replace(f"party_uid: {A}\n", ""))
    before = snapshot(fx.studio.files), snapshot(fx.root / "projects")
    refused = cli(fx, "new", "Argo Workshop", ok=False)
    assert "nothing was written" in refused.stderr, refused.stderr
    assert (snapshot(fx.studio.files), snapshot(fx.root / "projects")) == before


def test_a_party_that_is_a_human_is_not_borrowed_and_the_refusal_is_clean(fx):  # noqa: F811
    """Alice here is a human principal who is in the group: an agent naming her as its party must not act as her."""
    install(fx, party=A, party_class="human")
    before = snapshot(fx.studio.files), snapshot(fx.root / "projects")
    refused = cli(fx, "new", "Argo Workshop", ok=False)
    assert "nothing was written" in refused.stderr, refused.stderr
    assert (snapshot(fx.studio.files), snapshot(fx.root / "projects")) == before


def test_bring_continue_and_new_named_work_as_the_agent_too(fx):  # noqa: F811
    """`bring`, `continue` and the bring step of `new --named` resolved the agent through their own resolver, which gave
    the record uid: the project was made, and then the agent could not file into it (reader 2, F1)."""
    install(fx, party=A)
    (fx.root / "notes.md").write_text("# Notes\n\nA file the person named.\n")
    created = cli(fx, "new", "Argo Workshop", "--named", "notes.md")
    assert "refused" not in str(created.get("bring", {})).lower(), created.get("bring")
    uid = created["project"]
    (fx.root / "more.md").write_text("# More\n\nAnother named file.\n")
    def run(*args):
        return subprocess.run([sys.executable, str(TOOLS / "tropo-project.py"), "--studio", str(fx.root),
                               "--as", "researcher", *args], capture_output=True, text=True)
    brought = run("bring", uid, "--named", "more.md", "--json")
    assert brought.returncode == 0, brought.stdout + brought.stderr
    assert "unavailable" not in (brought.stdout + brought.stderr).lower()
    continued = run("continue", uid)
    assert "no project you can see" not in continued.stdout + continued.stderr, continued.stdout + continued.stderr


def test_the_decisions_worksheet_and_its_next_step_work_as_the_agent(fx):  # noqa: F811
    """`decisions <p> show` prints `decisions <p> check --source ... --as <agent>` as the agent's next step; that worksheet
    resolved the agent through its own rule (the activation pointer's record uid) and refused it (second read, F11)."""
    install(fx, party=A)
    uid = cli(fx, "new", "Argo Workshop")["project"]

    def run(*args):
        return subprocess.run([sys.executable, str(TOOLS / "tropo-project.py"), "--studio", str(fx.root), *args],
                              capture_output=True, text=True)
    shown = run("decisions", uid, "show", "--as", "researcher")
    assert shown.returncode == 0, shown.stdout + shown.stderr
    for who in ("researcher", A):
        checked = run("decisions", uid, "check", "--unchecked", "--as", who)
        assert checked.returncode == 0, (who, checked.stdout + checked.stderr)
        assert "unavailable to this caller" not in checked.stdout + checked.stderr, who
