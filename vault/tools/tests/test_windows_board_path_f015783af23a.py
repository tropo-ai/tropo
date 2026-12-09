"""The board pointer stays inside the Windows path budget (task f015783af23a).

An ordinary rebuild runs the navigation pass and then renders project boards.
The board renderer writes a pointer at 00-tropo-nav/00-tropo-active/<title
slug>/board.md, so a project with a long title and a short home folder
recreated a path Windows cannot open after the navigation pass had fitted
everything else. This runs both writers in rebuild order on a real fixture
Studio, measures the final navigation tree, and follows the pointer's link.
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests import test_project_inbox_on_activation as inbox  # noqa: E402
from lib import build_guards, windows_paths  # noqa: E402
from lib.project_inbox import _tool  # noqa: E402

LONG = "f015aaaa0001"
LONG_TITLE = ("Planning the regional volunteer coordination programme for the spring community "
              "festival including venue accessibility transport permits local safeguarding "
              "arrangements and the follow up")
HOME = "regional-spring-festival"


@pytest.fixture
def fx():
    fixture = inbox.ProjectInboxActivation("runTest")
    fixture.setUp()
    try:
        yield fixture
    finally:
        fixture.doCleanups()


def seed_long_project(fx):
    folder = fx.projects / HOME
    marker = folder / ".tropo-studio/.tropo-folder.md"
    marker.parent.mkdir(parents=True)
    source = (
        f'---\nuid: "{LONG}"\ntype: project\ntitle: "{LONG_TITLE}"\nstate: active\n'
        f'status: active\nowner: researcher\noriginal_path: "projects/{HOME}"\n'
        f'folder_marker_path: "projects/{HOME}/.tropo-studio/.tropo-folder.md"\n'
        'created: "2026-07-26"\nschema_version: 2\n---\n')
    marker.write_text(source)
    (fx.studio.files / f"{LONG}.md").write_text(source)
    subprocess.run(["git", "add", "projects"], cwd=fx.root, check=True)
    fx.studio.commit_sources("long-titled project with a short home")
    with contextlib.redirect_stdout(io.StringIO()):
        fx.studio.prime()


def rebuild_navigation_then_boards(fx):
    """The two navigation writers of tropo-rebuild-vault.py, in its order."""
    anchor = fx.root / ".tropo" / "boot-config.md"  # every installed Studio has one
    if not anchor.exists():
        anchor.write_text("# boot\n")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    done = subprocess.run([sys.executable, str(TOOLS / "tropo-rehydrate.py"), "00-tropo-nav",
                           "--vault-path", str(fx.root)], capture_output=True, text=True,
                          env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    return _tool("81e168d6").render_local_board(fx.root, LONG)


def nav_entries(root):
    return [(rel, d) for rel, d in windows_paths.tree_entries(root) if rel.startswith("00-tropo-nav/")]


def test_long_title_short_home_board_pointer_fits_and_links(fx):
    seed_long_project(fx)
    natural = "00-tropo-nav/00-tropo-active/%s/board.md" % _tool("81e168d6").slugify(LONG_TITLE)
    assert windows_paths.utf16_units(natural) > windows_paths.studio_relative_budget()

    result = rebuild_navigation_then_boards(fx)

    pointers = sorted((fx.root / "00-tropo-nav/00-tropo-active").glob("*/board.md"))
    assert len(pointers) == 1, pointers
    pointer = pointers[0]
    assert pointer.parent.name.startswith("planning-the-regional-volunteer")
    assert str(pointer.relative_to(fx.root)) in result["uncommitted"]
    # The final tree, after boards rendered, fits every declared destination.
    entries = nav_entries(fx.root)
    assert max(windows_paths.utf16_units(rel) for rel, _d in entries) <= windows_paths.studio_relative_budget()
    assert windows_paths.path_problems(entries, replaced=build_guards.replaced_on_upgrade) == []
    # The pointer's link resolves to this project's board.
    links = re.findall(r"\]\(([^)]+)\)", pointer.read_text())
    assert len(links) == 1
    target = (pointer.parent / unquote(links[0])).resolve()
    assert target == (fx.projects / HOME / f"{HOME}-board.md").resolve()
    assert target.is_file()


def test_the_pointer_folder_is_stable_and_short_slugs_are_unchanged(fx):
    renderer = _tool("81e168d6")
    slug = renderer.slugify(LONG_TITLE)
    first = renderer.nav_board_folder(fx.root, slug, LONG)
    assert first == renderer.nav_board_folder(fx.root, slug, LONG)
    assert first != renderer.nav_board_folder(fx.root, slug, "f015bbbb0002")
    assert re.search(r"-[0-9a-f]{8}$", first)
    assert renderer.nav_board_folder(fx.root, "spring-workshop", LONG) == "spring-workshop"
