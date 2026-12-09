"""A new project's home named from its title fits Windows (task f015783af23a).

The local board path projects/<name>/<name>-board.md carries the home name
twice, so a long title made a path Windows cannot open under a Downloads
folder (291 of 259 units in the architect's walk). A home named from the title
is capped; a typed --slug and an existing home are never changed.
"""
from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests.test_project_new_adopt_f0157a7fe3de import cli, fx  # noqa: E402,F401  (fixture)
from lib import project_creation, windows_paths  # noqa: E402

LONG_TITLE = ("Community archive planning for regional volunteers accessibility schedules "
              "and transportation arrangements")


def first_install_units(rel):
    return windows_paths.utf16_units(windows_paths.FIRST_INSTALL_PREFIX + rel.replace("/", "\\"))


def test_new_project_with_a_long_title_gets_a_capped_home_whose_board_fits(fx):
    natural = "projects/{0}/{0}-board.md".format(
        "community-archive-planning-for-regional-volunteers-accessibility-schedules-and-transportation-arrangements")
    assert first_install_units(natural) > windows_paths.visible_limit()

    result = cli(fx, "new", LONG_TITLE)

    home = Path(result["home"]).name
    assert len(home) <= project_creation.HOME_NAME_MAX
    assert home.startswith("community-archive-planning-for")
    board = result["board"]["target"]
    assert (fx.root / board).is_file()
    # Room to spare under the first-install destination for files dropped in the inbox.
    assert first_install_units(board) <= windows_paths.visible_limit() - 50
    assert first_install_units(result["home"] + "/01-inbox/" + "x" * 100) <= windows_paths.visible_limit()


def test_a_typed_slug_is_used_as_given(fx):
    typed = "a-typed-slug-" + "-".join(["long"] * 15)
    assert len(typed) > project_creation.HOME_NAME_MAX
    result = cli(fx, "new", LONG_TITLE, "--slug", typed)
    assert Path(result["home"]).name == typed


def test_a_taken_capped_name_is_refused_with_the_slug_remedy_and_nothing_changes(fx):
    taken = fx.root / "projects" / project_creation.title_home_name(LONG_TITLE)
    taken.mkdir(parents=True)
    before = sorted(p.name for p in (fx.root / "projects").iterdir())
    refused = cli(fx, "new", LONG_TITLE, ok=False)
    assert "choose another with --slug" in refused.stdout + refused.stderr
    assert sorted(p.name for p in (fx.root / "projects").iterdir()) == before


def test_title_home_name_is_stable_short_names_unchanged_and_alike_titles_differ():
    assert project_creation.title_home_name("Spring Workshop") == "spring-workshop"
    first = project_creation.title_home_name(LONG_TITLE)
    assert first == project_creation.title_home_name(LONG_TITLE)
    other = project_creation.title_home_name(LONG_TITLE + " phase two")
    assert len(first) <= project_creation.HOME_NAME_MAX and len(other) <= project_creation.HOME_NAME_MAX
    assert first != other
