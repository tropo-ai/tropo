"""Isolated citation proofs; the CLI composition is covered by new/adopt tests."""
import sqlite3
from unittest import mock

import pytest

from tests.test_project_board_f015183c35de import (
    fx, seed, refresh, public_project, board, links, P, A, B, DOC, CHILD, inbox, _tool,
    ViewerProjection, Viewer, SourceGraphSource,
)
from lib.project_citations import cite_record


def cite(fx, why="Useful context", actor=A):
    renderer = _tool("81e168d6")
    index = renderer.source_index(fx.root)
    return cite_record(fx.root, P, DOC, why, actor, "researcher", renderer, index)


@pytest.mark.parametrize("fields", [{"status": "locked"}, {"state": "archived"},
                                   {"mount_uid": "cccc00000001", "extraction_scope": "ship"}])
def test_cite_source_unchanged_reason_repeat_and_offline_board(fx, fields):
    if fields.get("mount_uid"):
        from tests.test_b4a_audience_integration import _install_on_disk, _group, _claim
        _install_on_disk(fx.root, [_group("deadbeef", "private", members=[A], owner=A)],
                         [_claim(A)], private_uid="deadbeef")
    source = seed(fx, DOC, "Context [one]", parents=[], **fields)
    refresh(fx)
    before = source.read_bytes()
    project = fx.studio.files / (P + ".md")
    authored = project.read_text().split("---", 2)[2]
    assert cite(fx) == (DOC, True)
    first = project.read_bytes()
    assert cite(fx) == (DOC, False)
    assert project.read_bytes() == first
    assert authored in project.read_text()
    assert inbox.front(project)["relationships"][-1] == {"rel": "refs", "to": DOC, "why": "Useful context"}
    with sqlite3.connect(fx.root / "vault/00-index.sqlite") as db:
        assert db.execute("SELECT 1 FROM edges WHERE src_uid=? AND dst_uid=? AND rel='refs'", (P, DOC)).fetchone()
    assert cite(fx, "Current reason") == (DOC, True)
    _tool("81e168d6").render_local_board(fx.root, P)
    assert "## Cited context" in board(fx).read_text()
    assert "Context \\[one\\]" in board(fx).read_text()
    assert "Current reason" in board(fx).read_text()
    assert "Useful context" not in board(fx).read_text()
    assert source.resolve() in links(board(fx))
    assert all(path.is_file() for path in links(board(fx)))
    assert source.read_bytes() == before


@pytest.mark.parametrize("shape", ["standalone", "hidden_parent", "multi_reader"])
def test_cite_narrow_source_no_trace_anywhere(fx, shape):
    public_project(fx, P)
    seed(fx, DOC, "Secret context", parents=[CHILD] if shape == "hidden_parent" else [])
    if shape == "hidden_parent":
        seed(fx, CHILD, "Hidden context parent", "project", parents=[])
    refresh(fx)
    project = fx.studio.files / (P + ".md")
    before = project.read_bytes()
    if shape == "multi_reader":
        from tests.test_viewer_projection import build_resolver, _group, _principal
        seed(fx, A, "Alice", "principal", parents=[], principal_class="human")
        seed(fx, B, "Bob", "principal", parents=[], principal_class="human")
        resolver, _ = build_resolver([_group("deadbeef", "private", members=[A])], [_principal(A), _principal(B)])
        projection = ViewerProjection(SourceGraphSource(fx.root), resolver=resolver,
                                      legacy_segment_aliases={"private": "deadbeef"})
        assert DOC in projection.filter_visible_uids([DOC], Viewer(A)).value
        assert DOC not in projection.filter_visible_uids([DOC], Viewer(B)).value
        with mock.patch.object(ViewerProjection, "from_repo_root", return_value=projection):
            with pytest.raises(ValueError, match="unavailable") as error:
                cite(fx, "Secret reason")
    else:
        with pytest.raises(ValueError, match="unavailable") as error:
            cite(fx, "Secret reason")
    assert project.read_bytes() == before
    for text in [str(error.value), project.read_text()]:
        assert all(secret not in text for secret in [DOC, "Secret context", "Secret reason"])
    assert not (fx.root / "vault/events/00-events.jsonl").exists()


@pytest.mark.parametrize("fields", [{"status": "locked"}, {"state": "archived"},
                                   {"mount_uid": "cccc00000001"}])
def test_cite_requires_writable_project_not_writable_source(fx, fields):
    seed(fx, DOC, "Visible context", parents=[])
    project = fx.studio.files / (P + ".md")
    import yaml
    record = inbox.front(project)
    record.update(fields)
    project.write_text("---\n" + yaml.safe_dump(record) + "---\nOriginal body.\n")
    refresh(fx)
    before = project.read_bytes()
    with pytest.raises(ValueError):
        cite(fx)
    assert project.read_bytes() == before


def test_cite_failed_atomic_refresh_then_retry(fx):
    source = seed(fx, DOC, "Retry context", parents=[])
    refresh(fx)
    project = fx.studio.files / (P + ".md")
    before, original = project.read_bytes(), source.read_bytes()
    with sqlite3.connect(fx.root / "vault/00-index.sqlite") as db:
        db.execute("ALTER TABLE entries_fts RENAME TO interrupted_fts")
    with pytest.raises(ValueError, match="refresh pending"):
        cite(fx)
    assert project.read_bytes() == before
    with sqlite3.connect(fx.root / "vault/00-index.sqlite") as db:
        db.execute("ALTER TABLE interrupted_fts RENAME TO entries_fts")
    assert cite(fx) == (DOC, True)
    assert cite(fx) == (DOC, False)
    assert source.read_bytes() == original


def test_cite_board_rechecks_audience_after_source_narrows(fx):
    public_project(fx, P)
    source = seed(fx, DOC, "Initially shared context", parents=[], extraction_scope="ship")
    refresh(fx)
    cite(fx, "Initially shared reason")
    renderer = _tool("81e168d6")
    renderer.render_local_board(fx.root, P)
    assert "Initially shared context" in board(fx).read_text()
    source.write_text(source.read_text().replace("extraction_scope: ship", "extraction_scope: private"))
    renderer.render_local_board(fx.root, P)
    assert "Initially shared context" not in board(fx).read_text()
    assert "Initially shared reason" not in board(fx).read_text()


def test_cite_failure_does_not_echo_policy_detail(fx):
    seed(fx, DOC, "Secret context", parents=[])
    refresh(fx)
    renderer = _tool("81e168d6")
    index = renderer.source_index(fx.root)
    with mock.patch.object(renderer, "project_visibility", side_effect=ValueError("Secret context " + DOC)):
        with pytest.raises(ValueError) as error:
            cite_record(fx.root, P, DOC, "Secret reason", A, "researcher", renderer, index)
    assert "Secret" not in str(error.value) and DOC not in str(error.value)
