"""Synthetic ordinary-entry-point proofs for the local project board contract."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
from urllib.parse import unquote
from unittest import mock

import pytest
import yaml

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests import test_project_inbox_on_activation as inbox
from lib.project_inbox import _tool
from lib.viewer_projection import ViewerProjection, Viewer, SourceGraphSource

P = inbox.PROJECT
S = inbox.SIBLING
A = "aaaa00000244"
B = "bbbb00000044"
DOC = "aaaa00000101"
TASK = "aaaa00000102"
DECISION = "aaaa00000103"
CHILD = "aaaa00000104"
NESTED = "aaaa00000105"


@pytest.fixture
def fx():
    fixture = inbox.ProjectInboxActivation("runTest")
    fixture.setUp()
    try:
        yield fixture
    finally:
        fixture.doCleanups()


def seed(fx, uid, title, kind="document", parents=None, **extra):
    path = fx.studio.files / (title + "-" + uid + ".md")
    data = dict(uid=uid, type=kind, title=title, owner="researcher", status="draft",
                state="active", extraction_scope="private", schema_version=2,
                created="2026-12-01", member_of=[P] if parents is None else parents)
    data.update(extra)
    path.write_text("---\n" + yaml.safe_dump(data, sort_keys=False) + "---\n\nAuthored body unchanged.\n")
    return path


def cli(fx, *args, ok=True):
    result = subprocess.run([sys.executable, str(TOOLS / "tropo-project.py"),
                             "--studio", str(fx.root), "--as", "researcher", *args],
                            cwd=fx.root, capture_output=True, text=True, timeout=60)
    assert (result.returncode == 0) == ok, result.stdout + result.stderr
    return result


def board(fx):
    return fx.project / (fx.project.name + "-board.md")


def public_project(fx, uid):
    path = fx.studio.files / (uid + '.md')
    path.write_text(path.read_text().replace('schema_version: 2', 'schema_version: 2\nextraction_scope: ship'))


def links(path):
    return [(path.parent / unquote(link)).resolve() for link in re.findall(r"\]\(([^)]+)\)", path.read_text())]


def refresh(fx):
    fx.studio.commit_sources("fixture sources")
    with contextlib.redirect_stdout(io.StringIO()):
        fx.studio.prime()


def test_contents(fx):
    seed(fx, DOC, "Reference (one)")
    seed(fx, TASK, "Plan the workshop", "task", status="pending")
    seed(fx, DECISION, "Decision", "decision")
    seed(fx, CHILD, "Child", "project")
    seed(fx, NESTED, "Nested reference", parents=[CHILD])
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=fx.root)
    first = fx.activate("R1")
    assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=fx.root) == head
    assert subprocess.run(["git", "check-ignore", str(board(fx))], cwd=fx.root).returncode == 1
    assert "Project board (uncommitted):" in first
    text = board(fx).read_text()
    for title in ("Reference (one)", "Plan the workshop", "Decision", "Child", "Nested reference", "Guest speaker.pptx"):
        assert title in text
    before = board(fx).read_bytes()
    mtime = board(fx).stat().st_mtime_ns
    cli(fx, "board", P)
    assert board(fx).read_bytes() == before
    assert board(fx).stat().st_mtime_ns == mtime


def test_links_resolve_after_studio_move_and_missing_control(fx, tmp_path):
    record = seed(fx, DOC, "Reference (one)")
    fx.drop.rename(fx.drop.with_name("Guest speaker (final).pptx"))
    fx.activate("R1")
    originals = {str(p.relative_to(fx.root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in links(board(fx))}
    assert "%20" in board(fx).read_text() and "%28" in board(fx).read_text()
    moved = tmp_path / "Moved Studio (offline)"
    shutil.copytree(fx.root, moved)
    moved_board = moved / board(fx).relative_to(fx.root)
    assert {str(p.relative_to(moved)): hashlib.sha256(p.read_bytes()).hexdigest() for p in links(moved_board)} == originals
    (moved / record.relative_to(fx.root)).unlink()
    assert sum(not p.is_file() for p in links(moved_board)) == 1
    assert moved_board.exists()


def test_availability_shared_offline_rule_never_fetches(fx):
    fx.activate("R1")
    uid = inbox.front(fx.companion)["uid"]
    fx.drop.unlink()
    seed(fx, DOC, "Address", source_url="https://example.invalid/a?x=1", availability="unchecked")
    renderer = _tool("81e168d6")
    with mock.patch.object(socket, "socket", side_effect=AssertionError("network forbidden")):
        renderer.render_local_board(fx.root, P)
    orient = _tool("tropo-orient")
    orient.ROOT = fx.root
    record = renderer.source_index(fx.root)[uid]
    from lib.original_mark import original_mark
    assert orient._original_mark(record) == original_mark(record, fx.root) == "not on this machine"
    assert "not on this machine" in board(fx).read_text()
    assert "https://example.invalid/a?x=1 — not checked from here" in board(fx).read_text()
    assert "[Address](https://example.invalid/a?x=1) — [record](" in board(fx).read_text()


def test_preserved_content_and_malformed_markers_fail_safe(fx):
    cli(fx, "board", P)
    marker = _tool("81e168d6").PRESERVED
    authored = "\n\r\nMike's status: café — waiting on Pat.\n  Exact spaces.\n"
    initial = board(fx).read_text().split(marker)
    board(fx).write_bytes((initial[0] + marker + authored + marker + initial[2]).encode())
    for uid in (DOC, TASK, DECISION):
        seed(fx, uid, "New " + uid)
        cli(fx, "board", P)
        assert board(fx).read_bytes().split(marker.encode())[1] == authored.encode()
    before = board(fx).read_bytes().replace(marker.encode(), b"broken marker", 1)
    board(fx).write_bytes(before)
    assert "left untouched" in cli(fx, "board", P, ok=False).stderr
    assert board(fx).read_bytes() == before


def test_link_record_preserves_body_and_updates_index_without_roadmap(fx):
    record = seed(fx, DOC, "Existing reference", parents=[], owner="different-owner")
    refresh(fx)
    before = record.read_bytes()
    result = cli(fx, "link", P, DOC, "--why", "Needed for workshop")
    assert "Needed for workshop" in result.stdout
    after = record.read_bytes()
    assert before.split(b"---", 2)[2] == after.split(b"---", 2)[2]
    prior = yaml.safe_load(before.split(b"---", 2)[1])
    current = inbox.front(record)
    assert {k: v for k, v in current.items() if k not in {"member_of", "relationships"}} == {k: v for k, v in prior.items() if k not in {"member_of", "relationships"}}
    assert current["member_of"] == [P]
    assert "Needed for workshop" in board(fx).read_text()
    assert not any(r.get("type") == "roadmap" for r in _tool("81e168d6").source_index(fx.root).values())
    fx.assert_sql_membership([(DOC, [P])])
    rows = [json.loads(line) for line in fx.studio.current_surface.read_text().splitlines()]
    assert next(r for r in rows if r["uid"] == DOC)["member_of"] == [P]
    events = (fx.root / "vault/events/00-events.jsonl").read_bytes()
    assert b"Needed for workshop" in events
    cli(fx, "link", P, DOC, "--why", "Needed for workshop")
    assert record.read_bytes() == after
    assert (fx.root / "vault/events/00-events.jsonl").read_bytes() == events


def test_link_record_imported_sidecar_is_canonical(fx):
    public_project(fx, S)
    fx.activate("R1")
    uid = inbox.front(fx.companion)["uid"]
    source_bytes = fx.drop.read_bytes()
    cli(fx, "link", S, uid, "--why", "Both events need this")
    record = fx.studio.files / (uid + ".md")
    for path in (fx.companion, record):
        assert S in inbox.front(path)["member_of"]
        assert inbox.front(path)["relationships"][-1]["why"] == "Both events need this"
    assert fx.drop.read_bytes() == source_bytes
    fx.assert_sql_membership([(uid, inbox.front(record)["member_of"])])


def test_link_record_refuses_visible_out_of_scope_and_cycles(fx):
    record = seed(fx, DOC, "Locked reference", parents=[], status="locked")
    before = record.read_bytes()
    result = cli(fx, "link", P, DOC, "--why", "No authority", ok=False)
    assert "locked work" in result.stderr
    assert record.read_bytes() == before
    child = seed(fx, CHILD, "Child project", "project")
    assert "cycle" in cli(fx, "link", CHILD, P, "--why", "No cycle", ok=False).stderr


def test_web_source_no_fetch_idempotent_and_checked(fx):
    capsules = fx.root / "vault/capsules"
    (capsules / "templates").mkdir(exist_ok=True)
    for name in ("tropo-document.capsule.md", "templates/document.template.md"):
        shutil.copyfile(TOOLS.parent / "capsules" / name, capsules / name)
    subprocess.run(["git", "add", "vault/capsules"], cwd=fx.root, check=True)
    refresh(fx)
    address = "https://example.invalid/Some%20Path?q=(raw)&other=yes#part"
    _tool("tropo-generate-mint-registry").generate_registry(fx.root)
    module = _tool("tropo-project")
    with mock.patch.object(socket, "socket", side_effect=AssertionError("network forbidden")):
        assert module.main(["--studio", str(fx.root), "--as", "researcher", "link", P,
                            "--url", address, "--title", "Web reference", "--why", "Background"]) == 0
    records = _tool("81e168d6").source_index(fx.root)
    web = [r for r in records.values() if r.get("source_url") == address]
    assert len(web) == 1
    assert web[0]["availability"] == "unchecked" and web[0]["member_of"] == [P]
    checked = subprocess.run([sys.executable, str(TOOLS / "tropo-check-one.py"), web[0]["uid"],
                              "--vault-path", str(fx.root)], capture_output=True, text=True)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    cli(fx, "link", P, "--url", address, "--title", "Web reference", "--why", "Background")
    assert len(_tool("81e168d6").source_index(fx.root)) == len(records)
    for invalid in ("file:///etc/passwd", "javascript:alert(1)"):
        assert "http or https" in cli(fx, "link", P, "--url", invalid, "--title", "No", "--why", "No", ok=False).stderr


def test_refresh_status_same_membership_and_no_board_ingestion(fx):
    task = seed(fx, TASK, "Current task", "task", status="pending")
    fx.activate("R1")
    before = board(fx).read_bytes()
    task.write_text(task.read_text().replace("status: pending", "status: done"))
    fx.activate("R2")
    assert board(fx).read_bytes() != before
    assert "Current task" in board(fx).read_text() and "— done" in board(fx).read_text()
    modified = board(fx).stat().st_mtime_ns
    fx.activate("R3")
    assert board(fx).stat().st_mtime_ns == modified
    assert not board(fx).with_name(".tropo-studio").joinpath(board(fx).name + ".tropo.md").exists()
    walker = _tool("tropo-import-walker")
    from types import SimpleNamespace
    (fx.project / "board.md").write_text("A person's own board")
    args = SimpleNamespace(root=str(fx.project.relative_to(fx.root)), dry_run=True)
    created, _, ignored, _, _, _ = walker.ingest_files(args, fx.root)
    assert str((fx.project / "board.md").relative_to(fx.root)) in created
    assert board(fx).name in ignored
    assert str(board(fx).relative_to(fx.root)) not in created


def test_a_generated_release_board_is_not_filed_and_a_persons_own_page_is(fx):
    """Metis 3238: `continue` filed a project's generated release board as a source. The stamp decides, never the name."""
    from types import SimpleNamespace
    walker = _tool("tropo-import-walker")
    page, below = fx.project / "release-board.html", fx.project / "drafts" / "release-board.html"
    below.parent.mkdir()
    stamp = '<meta name="board-inputs" content="{&quot;Status&quot;: 1}">\n<meta name="board-sources" content="">'
    withheld = "<title>Release board withheld</title>"
    for said, skipped in ((stamp, True), (withheld, True), ("<title>My own release board</title>", False),
                          ('<meta name="board-inputs" content="x">', False)):
        page.write_text(said)
        below.write_text(said)
        created, _, ignored, _, _, _ = walker.ingest_files(
            SimpleNamespace(root=str(fx.project.relative_to(fx.root)), dry_run=True), fx.root)
        assert (str(page.relative_to(fx.root)) not in created) == skipped, said
        assert (page.name in ignored) == skipped, said
        assert str(below.relative_to(fx.root)) in created, "only a project's own top folder holds its board"
        assert walker.is_project_board(page, fx.root) == skipped
    page.unlink()
    assert not walker.is_project_board(page, fx.root), "a page that is not there is nobody's board"
    # A link to a stamped page, and a special file, are never opened; the ordinary link warning still names the link.
    below.write_text(stamp)
    page.symlink_to(below)
    with mock.patch("builtins.open", side_effect=AssertionError("the link was opened")):
        assert not walker.is_project_board(page, fx.root)
    from lib import unfiled_files
    _, left, _ = unfiled_files.walk_home(fx.root, fx.project, walker, walker.parse_tropoignore(fx.root))
    assert (page.relative_to(fx.root).as_posix(), unfiled_files.LINK) in left, "the link is no longer named"
    page.unlink()
    os.mkfifo(page)
    assert not walker.is_project_board(page, fx.root), "a pipe was opened"
    page.unlink()


def test_refresh_renamed_record_with_same_uid_and_board_warning(fx):
    path = seed(fx, DOC, "Stable identity")
    fx.activate("R1")
    old_link = next(p for p in links(board(fx)) if p == path)
    renamed = path.with_name("Different file (same identity)-" + DOC + ".md")
    path.rename(renamed)
    fx.activate("R2")
    assert renamed in links(board(fx)) and old_link not in links(board(fx))
    damaged = board(fx).read_bytes().replace(b"<!-- tropo:board:preserved -->", b"broken", 1)
    board(fx).write_bytes(damaged)
    receipt = fx.activate("R3")
    assert "[WARN] project board:" in receipt
    assert "filed 0, already governed 1" in receipt
    assert board(fx).read_bytes() == damaged


def test_refresh_drop_board_move_rename_activation_links(fx):
    public_project(fx, S)
    fx.activate("R1")
    uid = inbox.front(fx.companion)["uid"]
    cli(fx, "link", S, uid, "--why", "Useful to both projects")
    original = fx.drop.read_bytes()
    first_links = links(board(fx))
    assert fx.drop in first_links
    marker = _tool("81e168d6").PRESERVED
    parts = board(fx).read_text().split(marker)
    authored = "\nWaiting for our speaker.\n"
    board(fx).write_text(parts[0] + marker + authored + marker + parts[2])
    destination = fx.project / "drafts/Updated deck (v2).pptx"
    destination.parent.mkdir()
    fx.drop.rename(destination)
    receipt = fx.activate("R2")
    assert "Project board (uncommitted):" in receipt
    sidecar = destination.parent / ".tropo-studio" / (destination.name + ".tropo.md")
    assert inbox.front(sidecar)["uid"] == uid
    assert S in inbox.front(sidecar)["member_of"]
    assert any(r.get("why") == "Useful to both projects" for r in inbox.front(sidecar)["relationships"])
    assert destination.read_bytes() == original
    actual_links = links(board(fx))
    assert destination in actual_links and fx.drop not in actual_links
    assert all(path.is_file() for path in actual_links)
    assert board(fx).read_text().split(marker)[1] == authored
    assert "## Project folders\n" in board(fx).read_text()
    previous = board(fx).read_bytes(), board(fx).stat().st_mtime_ns
    fx.activate("R3")
    assert (board(fx).read_bytes(), board(fx).stat().st_mtime_ns) == previous
    assert not (fx.project / ".tropo-studio" / (board(fx).name + ".tropo.md")).exists()


def test_link_record_pair_index_failure_is_recoverable(fx):
    public_project(fx, S)
    fx.activate("R1")
    uid = inbox.front(fx.companion)["uid"]
    record = fx.studio.files / (uid + ".md")
    original = fx.drop.read_bytes()
    with sqlite3.connect(fx.root / "vault/00-index.sqlite") as db:
        db.execute("ALTER TABLE entries_fts RENAME TO interrupted_fts")
    assert "index refresh pending" in cli(fx, "link", S, uid, "--why", "Shared deck", ok=False).stderr
    assert S in inbox.front(fx.companion)["member_of"]
    assert S in inbox.front(record)["member_of"]
    pair = (fx.companion.read_bytes(), record.read_bytes())
    with sqlite3.connect(fx.root / "vault/00-index.sqlite") as db:
        db.execute("ALTER TABLE interrupted_fts RENAME TO entries_fts")
    cli(fx, "link", S, uid, "--why", "Shared deck")
    assert pair == (fx.companion.read_bytes(), record.read_bytes())
    assert fx.drop.read_bytes() == original
    fx.assert_sql_membership([(uid, inbox.front(record)["member_of"])])
    event = (fx.root / "vault/events/00-events.jsonl").read_text()
    assert 'Project gained a member.' in event
    assert 'Shared deck' not in event  # the imported source is narrower than public S


def test_navigation_and_legacy_renderer_byte_identical(fx):
    seed(fx, DOC, "New reference")
    cli(fx, "board", P)
    nav = fx.root / "00-tropo-nav/00-tropo-active/spring-workshop/board.md"
    assert len(nav.read_text().splitlines()) == 1
    assert links(nav) == [board(fx)]
    assert board(fx) in links(fx.studio.files / (P + ".md"))
    # Exact pre-change renderer, frozen from 7417074f5; also runnable in a box
    # without this development repository's Git object database.
    baseline = (TOOLS / "tests/fixtures/legacy-board-81e168d6.py.txt").read_bytes()
    namespace = {"__file__": str(TOOLS / "81e168d6.py"), "__name__": "legacy_baseline"}
    exec(compile(baseline, "legacy_baseline.py", "exec"), namespace)
    renderer = _tool("81e168d6")
    index = renderer.source_index(fx.root)
    legacy = dict(uid=CHILD, type="project", title="Legacy", description="Unchanged")
    assert namespace["render_hello_tropo_board"](CHILD, legacy, index) == renderer.render_hello_tropo_board(CHILD, legacy, index)
    # Exercise both actual all-board entry points on the same legacy source,
    # not merely a helper that a routing regression could leave unused.
    legacy_path = fx.studio.files / (CHILD + ".md")
    legacy_path.write_text("---\n" + yaml.safe_dump(legacy) + "---\n")
    legacy_index = fx.root / "legacy-index.jsonl"
    legacy_index.write_text(json.dumps(legacy) + "\n")
    namespace.update(VAULT_ROOT=fx.root, VAULT_FILES=fx.studio.files,
                     INDEX_PATH=legacy_index, NAV_ACTIVE=fx.root / "legacy-nav")
    namespace["render_all_boards"](True)
    expected = (fx.root / "legacy-nav/legacy/board.md").read_bytes()
    renderer.VAULT_ROOT, renderer.VAULT_FILES = fx.root, fx.studio.files
    renderer.INDEX_PATH, renderer.NAV_ACTIVE = legacy_index, fx.root / "current-nav"
    renderer.render_all_boards(True)
    assert (fx.root / "current-nav/legacy/board.md").read_bytes() == expected


def test_contents_work_subproject_inbox_and_agent_root_are_distinct(fx):
    seed(fx, CHILD, "Real workshop workstream", "project")
    fx.activate("R1")
    text = board(fx).read_text()
    assert "Agent root" not in text and "aaaa00000043" not in text
    assert "## Inbox folders\n" in text
    subprojects = text.split("## Sub-projects\n", 1)[1].split("\n## ", 1)[0]
    assert "Real workshop workstream" in subprojects
    assert "01-inbox" not in subprojects


@pytest.mark.parametrize("project,title", [(P, "Spring restricted"), (S, "Summer restricted")])
def test_visibility_whole_audience_real_projection(fx, project, title):
    from tests.test_viewer_projection import build_resolver, _group, _principal
    secret = seed(fx, DOC, title, parents=[project], relationships=[{"rel": "member_of", "to": project, "why": "Secret rationale"}])
    seed(fx, TASK, "Public work", "task", parents=[project], extraction_scope="ship")
    # Both projects are public, whereas Alice alone has the private-group grant.
    path = fx.studio.files / (project + ".md")
    path.write_text(path.read_text().replace("schema_version: 2", "schema_version: 2\nextraction_scope: ship"))
    seed(fx, A, "Privileged principal", "principal", parents=[], principal_class="agent")
    seed(fx, B, "Ordinary principal", "principal", parents=[], principal_class="human")
    resolver, _ = build_resolver([_group("deadbeef", "private", members=[A])], [_principal(A), _principal(B)])
    projection = ViewerProjection(SourceGraphSource(fx.root), resolver=resolver,
                                  legacy_segment_aliases={"private": "deadbeef"})
    assert DOC in projection.filter_visible_uids([DOC], Viewer(A)).value
    assert DOC not in projection.filter_visible_uids([DOC], Viewer(B)).value
    renderer = _tool("81e168d6")
    with mock.patch.object(ViewerProjection, "from_repo_root", return_value=projection):
        result = renderer.render_local_board(fx.root, project)
    text = (fx.root / result["target"]).read_text()
    for forbidden in (DOC, title, secret.name, "Secret rationale", "hidden"):
        assert forbidden not in text
    assert "Public work" in text


@pytest.mark.parametrize("fields,reason", [({"status": "locked"}, "locked work"),
                                          ({"state": "archived"}, "archived work"),
                                          ({"kind": "agent"}, "record type"),
                                          ({"mount_uid": "cccc00000001"}, "unavailable")])
def test_link_record_editability_negatives(fx, fields, reason):
    path = seed(fx, DOC, "Not editable", parents=[], **fields)
    before = path.read_bytes()
    assert reason in cli(fx, "link", P, DOC, "--why", "No write", ok=False).stderr
    assert path.read_bytes() == before


def test_link_record_imported_outside_bound_home_refused(fx):
    walker = _tool("tropo-import-walker")
    walker._mint_mod_iw.set_studio_root(fx.root)
    from types import SimpleNamespace
    walker.ingest_files(SimpleNamespace(root=str((fx.sibling / "01-inbox").relative_to(fx.root)), executive="researcher"), fx.root)
    sidecar = fx.sibling / "01-inbox/.tropo-studio/Summer speaker.pptx.tropo.md"
    uid = inbox.front(sidecar)["uid"]
    before = sidecar.read_bytes()
    assert "bound writable project home" in cli(fx, "link", P, uid, "--why", "No scope", ok=False).stderr
    assert sidecar.read_bytes() == before


def test_visibility_link_reason_and_event_do_not_leak(fx):
    from tests.test_viewer_projection import build_resolver, _group, _principal
    seed(fx, DOC, "Restricted name", parents=[])
    seed(fx, A, "Privileged principal", "principal", parents=[], principal_class="agent")
    seed(fx, B, "Ordinary principal", "principal", parents=[], principal_class="human")
    path = fx.studio.files / (P + ".md")
    path.write_text(path.read_text().replace("schema_version: 2", "schema_version: 2\nextraction_scope: ship"))
    refresh(fx)
    resolver, _ = build_resolver([_group("deadbeef", "private", members=[A])], [_principal(A), _principal(B)])
    def production_projection(*args, **kwargs):
        return ViewerProjection(SourceGraphSource(fx.root), resolver=resolver, legacy_segment_aliases={"private": "deadbeef"})
    output = io.StringIO()
    module = _tool("tropo-project")
    with mock.patch.object(ViewerProjection, "from_repo_root", side_effect=production_projection), contextlib.redirect_stdout(output):
        assert module.main(["--studio", str(fx.root), "--as", A, "link", P, DOC,
                            "--why", "Restricted reason"]) == 0
    for content in (output.getvalue(), board(fx).read_text(), (fx.root / "vault/events/00-events.jsonl").read_text()):
        for forbidden in (DOC, "Restricted name", "Restricted reason", "hidden"):
            assert forbidden not in content
    # The source keeps the reason even though shared receipts cannot disclose it.
    assert "Restricted reason" in next(fx.studio.files.glob("Restricted name-*.md")).read_text()


def test_hold_pointer_uses_index_writer_and_receipt(fx):
    result = cli(fx, "board", P)
    assert str((fx.studio.files / (P + ".md")).relative_to(fx.root)) in result.stdout
    with sqlite3.connect(fx.root / "vault/00-index.sqlite") as db:
        assert "tropo:local-board" in db.execute("SELECT body FROM entries_fts WHERE uid=?", (P,)).fetchone()[0]


def test_hold_standalone_public_board_and_event_exclude_private(fx):
    project = fx.studio.files / (P + ".md")
    project.write_text(project.read_text().replace("schema_version: 2", "schema_version: 2\nextraction_scope: ship"))
    secret = seed(fx, DOC, "Private one-party material", parents=[])
    refresh(fx)
    receipt = cli(fx, "link", P, DOC, "--why", "Private reason").stdout
    for text in (board(fx).read_text(), receipt, (fx.root / "vault/events/00-events.jsonl").read_text()):
        assert DOC not in text and "Private one-party material" not in text and "Private reason" not in text
    assert P in inbox.front(secret)["member_of"]


def test_hold_member_walk_stops_at_hidden_and_identity_roots(fx):
    project = fx.studio.files / (P + ".md")
    project.write_text(project.read_text().replace("schema_version: 2", "schema_version: 2\nextraction_scope: ship"))
    seed(fx, CHILD, "Hidden parent", "project", extraction_scope="private")
    seed(fx, DOC, "Through hidden parent", parents=[CHILD], extraction_scope="ship")
    seed(fx, TASK, "Through agent identity", "task", parents=["aaaa00000043"], extraction_scope="ship")
    seed(fx, DECISION, "Direct public item", extraction_scope="ship")
    cli(fx, "board", P)
    text = board(fx).read_text()
    for title in ("Hidden parent", "Through hidden parent", "Through agent identity"):
        assert title not in text
    assert "Direct public item" in text


def test_hold_link_refuses_identity_root(fx):
    path = fx.studio.files / "aaaa00000043.md"
    before = path.read_bytes()
    assert "identity" in cli(fx, "link", S, "aaaa00000043", "--why", "Must not rebind", ok=False).stderr
    assert path.read_bytes() == before


def test_hold_pointer_only_identity_root_cannot_be_rebound(fx):
    (fx.root / 'vault/agents/aaaa00000044.md').unlink()
    legacy = fx.root / 'agents/plain/plain-activation.md'
    legacy.parent.mkdir()
    legacy.write_text('A legacy instruction document without a binding.\n')
    seed(fx, A, 'Operator', 'principal', parents=[], principal_class='human')
    module = _tool('tropo-project')
    output = io.StringIO()
    with contextlib.redirect_stderr(output):
        assert module.main(['--studio', str(fx.root), '--as', A, 'link', S,
                            'aaaa00000043', '--why', 'Do not rebind']) == 1
    assert 'identity' in output.getvalue()


@pytest.mark.parametrize("case", ["public_to_private", "done_spec", "plan_protected"])
def test_hold_link_honors_roadmap_boundary_and_protection(fx, case):
    fields = {"extraction_scope": "ship"} if case == "public_to_private" else {}
    if case == "done_spec":
        fields.update(kind="dev-spec", status="done")
    path = seed(fx, DOC, "Protected source", parents=[], **fields)
    if case == "plan_protected":
        seed(fx, CHILD, "Release plan", "release-plan", dev_spec_uids=[DOC])
    before = path.read_bytes()
    result = cli(fx, "link", P, DOC, "--why", "Must not leak or edit", ok=False)
    assert "boundary" in result.stderr if case == "public_to_private" else "protected" in result.stderr
    assert path.read_bytes() == before


def test_hold_installed_authority_current_audience_and_uniform_refusal(fx):
    from tests.test_b4a_audience_integration import _install_on_disk, _group, _claim
    public_project(fx, P)
    seed(fx, A, 'Alice', 'principal', parents=[], principal_class='human')
    seed(fx, B, 'Bob', 'principal', parents=[], principal_class='human')
    seed(fx, DOC, 'Restricted installed record')
    seed(fx, TASK, 'Shared installed work', 'task', extraction_scope='ship')
    _install_on_disk(fx.root, [_group('deadbeef', 'private', members=[A], owner=A)],
                     [_claim(A), _claim(B)], private_uid='deadbeef')
    # No factory patch: signature, pin, trust, registry and private alias are read.
    projection = ViewerProjection.from_repo_root(fx.root, graph=SourceGraphSource(fx.root))
    assert DOC in projection.filter_visible_uids([DOC], Viewer(A)).value
    assert DOC not in projection.filter_visible_uids([DOC], Viewer(B)).value
    cli(fx, 'board', P)
    assert 'Restricted installed record' not in board(fx).read_text()
    assert 'Shared installed work' in board(fx).read_text()
    def request(uid):
        return subprocess.run([sys.executable, str(TOOLS / 'tropo-project.py'), '--studio', str(fx.root),
                               '--as', B, 'link', P, uid, '--why', 'No disclosure'], capture_output=True, text=True)
    hidden, missing = request(DOC), request('aaaa00000999')
    assert hidden.returncode == missing.returncode == 1
    assert hidden.stderr == missing.stderr
    assert 'Traceback' not in hidden.stderr


def test_hold_relink_updates_reason_without_erasing_history(fx):
    source = seed(fx, DOC, 'Reasoned reference', parents=[])
    refresh(fx)
    cli(fx, 'link', P, DOC, '--why', 'First reason')
    cli(fx, 'link', P, DOC, '--why', 'Current reason')
    assert 'Current reason' in board(fx).read_text() and 'First reason' not in board(fx).read_text()
    assert [r['why'] for r in inbox.front(source)['relationships']] == ['First reason', 'Current reason']
    before = source.read_bytes()
    cli(fx, 'link', P, DOC, '--why', 'Current reason')
    assert source.read_bytes() == before


def test_hold_reconcile_never_ingests_generated_board(fx):
    fx.activate('R1')
    original = board(fx).read_bytes()
    result = subprocess.run([sys.executable, str(TOOLS / 'tropo-import-walker.py'), '--studio-root', str(fx.root),
                             'reconcile', '--scope', 'full-studio', '--apply', '--executive', 'researcher'], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert board(fx).read_bytes() == original
    assert not (fx.project / '.tropo-studio' / (board(fx).name + '.tropo.md')).exists()


def test_hold_bad_project_does_not_stop_other_boards_and_a_slug_named_one_without_a_home_gets_its_board(fx):
    renderer = _tool('81e168d6')
    cli(fx, 'board', P)
    damaged = board(fx).read_bytes().replace(renderer.PRESERVED.encode(), b'broken', 1)
    board(fx).write_bytes(damaged)
    seed(fx, CHILD, 'Legacy slug project', 'project', parents=[])
    index_path = fx.root / 'board-index.jsonl'
    index_path.write_text(''.join(json.dumps(row) + '\n' for row in renderer.source_index(fx.root).values()))
    renderer.VAULT_ROOT, renderer.VAULT_FILES = fx.root, fx.studio.files
    renderer.INDEX_PATH, renderer.NAV_ACTIVE = index_path, fx.root / '00-tropo-nav/00-tropo-active'
    renderer.render_all_boards(True)
    assert board(fx).read_bytes() == damaged
    assert (fx.sibling / (fx.sibling.name + '-board.md')).exists()
    # v1.106 item 7 (task f01566e2bc2a, Mike's ruling r17) changed this on purpose: a
    # slug-named project with no projects/ home now gets the navigation board a bare-named
    # one always got. Until then this line asserted the board was absent.
    assert (renderer.NAV_ACTIVE / 'legacy-slug-project/board.md').exists()


def test_hold_ambiguous_member_and_missing_ancestor_fail_safely(fx):
    source = seed(fx, DOC, 'Ambiguous source')
    (fx.studio.files / ('Another-' + DOC + '.md')).write_bytes(source.read_bytes())
    result = cli(fx, 'board', P)
    assert 'skipping' in result.stderr and DOC not in board(fx).read_text()
    orphan = seed(fx, CHILD, 'Unresolved ancestor', 'project', parents=['aaaa00000999'])
    ordinary = seed(fx, TASK, 'Visible task', 'task', parents=[])
    result = cli(fx, 'link', CHILD, TASK, '--why', 'No guessed closure', ok=False)
    assert 'REFUSED' in result.stderr and 'Traceback' not in result.stderr


MUTATIONS = [
    ("bare_uid_links", "81e168d6.py", "record_link = relative_link(home, path)",
     "record_link = relative_link(home, root / 'vault/files' / (item['uid'] + '.md'))",
     "test_links_resolve_after_studio_move_and_missing_control"),
    ("seam_filter", "81e168d6.py", "allowed, _ = project_visibility(root, project_uid, index)",
     "allowed = set(index)", "test_visibility_whole_audience_real_projection"),
    ("erase_authored_status", "81e168d6.py", "preserved = old.split(PRESERVED)[1]",
     "preserved = '\\nGenerated again.\\n'", "test_preserved_content_and_malformed_markers_fail_safe"),
    ("ingest_generated_board", "tropo-import-walker.py", "if is_project_board(Path(dirpath) / fn, studio_root):",
     "if False and is_project_board(Path(dirpath) / fn, studio_root):",
     "test_refresh_status_same_membership_and_no_board_ingestion"),
    ("write_roadmap_row", "tropo-project.py", "    return uid, changed or edge_pending\n",
     "    (root / 'vault/files/aaaabbbb.md').write_text('---\\nuid: aaaabbbb\\ntype: roadmap\\nrows: []\\n---\\n')\n    return uid, changed or edge_pending\n",
     "test_link_record_preserves_body_and_updates_index_without_roadmap"),
    ("render_privileged_actor_only", "81e168d6.py", "allowed, _ = project_visibility(root, project_uid, index)",
     "from lib.viewer_projection import ViewerProjection, Viewer, SourceGraphSource\n    allowed = set(ViewerProjection.from_repo_root(root, graph=SourceGraphSource(root)).filter_visible_uids(index, Viewer('aaaa00000244')).value)",
     "test_visibility_whole_audience_real_projection"),
]


@pytest.mark.parametrize("name,filename,old,new,test_name", MUTATIONS, ids=[m[0] for m in MUTATIONS])
def test_mutation_load_bearing(tmp_path, name, filename, old, new, test_name):
    """A slip in a disposable code copy: green, red, restored green."""
    root = tmp_path / name
    tools = root / "vault/tools"
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    shutil.copytree(TOOLS.parents[1] / ".tropo", root / ".tropo")
    shutil.copytree(TOOLS.parent / "capsules", root / "vault/capsules")
    command = [sys.executable, "-m", "pytest", str(tools / "tests/test_project_board_f015183c35de.py"),
               "-q", "-k", test_name + " and not mutation"]
    def run():
        return subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=90)
    baseline = run()
    assert baseline.returncode == 0, baseline.stdout + baseline.stderr
    source = tools / filename
    content = source.read_text()
    assert content.count(old) == 1, (filename, old)
    source.write_text(content.replace(old, new))
    slipped = run()
    assert slipped.returncode == 1 and "failed" in slipped.stdout, slipped.stdout + slipped.stderr
    source.write_text(content)
    restored = run()
    assert restored.returncode == 0, restored.stdout + restored.stderr
