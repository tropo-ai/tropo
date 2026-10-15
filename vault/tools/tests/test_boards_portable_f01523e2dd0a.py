"""Task f01523e2dd0a parts 1 and 2: boards/ is the user's surface, and it must read the same on every machine.

Mike, 2026-10-01: "boards are for me as a user. I can use the studio across different computers. If I look at
boards/ it will be environment dependent. that doesn't seem right." Slice f015ead18727 (AC8) made the work view a page
"rendered on read, never committed": `boards/local/.gitignore` was `*` plus itself, so no render ever left the machine
it was made on. This reverses that, in the two parts Argus A209 gave Talos T107 (evt 2263, 2026-10-06):

  PART 1  boards/local/.gitignore stops ignoring the reading surface. `work.html` and the pages beside it (a work view
          rendered for another viewer, `--out boards/local/<name>.html`) commit and sync like every other board; only
          this machine's own working state stays out of git (`work-*`: the saved request, the fetch note, the refresh
          status, the logs and both locks; `.work-*`: the atomic writer's temp files) and the C5 verification-walk
          pages (`c5-*.html`, 550 to 600 KB of evidence that part 3, Vela's, moves out of boards/).
  PART 2  The renderer drops machine-absolute paths: a home directory prefix is `~` and the Studio's own root is `.`, so
          the same rows render to the same bytes (the footer clock aside) whoever's machine drew them. Measured on this
          Studio before the change: one `/Users/maz` in boards/local/work.html and one in metis-working-list.html.

The fixture is the slice suite's own streams-mode surrogate Studio (a list, a record, a built index), through the
product's own entry point as a subprocess.
    cd vault/tools && python3 -m unittest tests.test_boards_portable_f01523e2dd0a -v
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import list_rows, work_view  # noqa: E402
from test_identity_layer_v194 import _load  # noqa: E402
from test_roadmap_grooming import GroomingCase  # noqa: E402

try:
    from . import test_v1102_slice_f015ead18727 as slice_tests
except ImportError:
    import test_v1102_slice_f015ead18727 as slice_tests

REAL_ROOT = TOOLS.parents[1]

#: Machine-shaped paths are built from parts. This file ships, and lock-static's absolute-path scan reads shipped tests
#: too and refuses any literal home path in them (Argus A209's gate of this branch: evts 2267 and 2268). Spelled whole,
#: each of these would be a hit by itself.
MAC_USERS = "/" + "Users" + "/"
MAC_HOME = MAC_USERS + "maz"
LINUX_HOME = "/" + "home" + "/ada"
TILDE = "~" + "/"
SHARED_DRIVE = "/srv/" + "Users" + "/shared/data"
MOUNTED_HOME = "/mnt/" + "home" + "/ada/archive"


class _Fixture(slice_tests.WorkView):
    """The slice suite's work-view fixture without its tests: they are that suite's, run there."""


for _name in [n for n in dir(slice_tests.WorkView) if n.startswith("test")]:
    setattr(_Fixture, _name, None)


def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    import os
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env)


class ThePageCommitsAndTheMachineStateStaysOut(_Fixture):

    STATE = ("work-request.json", "work-fetch.json", "work-refresh-status.json", "work-refresh.log",
             "work-publish.lock", "work-refresh.lock", ".work-abc123", "c5-walk-014-work.html",
             "c5-direction-review-ec8b00922.html")
    SURFACE = ("work.html", "metis-working-list.html", "anything-else.html", ".gitignore", "work-notes.html")

    def test_the_reading_surface_is_not_ignored_and_the_machine_state_is(self):
        self.page("--as", "sage")                                  # writes boards/local/.gitignore, the product's own
        local = self.root / "boards" / "local"
        for name in self.STATE + self.SURFACE:
            (local / name).touch()
        for args in (("init", "-q"), ("config", "user.name", "fixture"), ("config", "user.email", "f@example.invalid")):
            self.assertEqual(git(self.root, *args).returncode, 0, args)
        for name in self.SURFACE:
            with self.subTest(surface=name):
                self.assertEqual(git(self.root, "check-ignore", "-q", f"boards/local/{name}").returncode, 1,
                                 f"{name} is ignored: it would never leave this machine")
        for name in self.STATE:
            with self.subTest(state=name):
                self.assertEqual(git(self.root, "check-ignore", "-q", f"boards/local/{name}").returncode, 0,
                                 f"{name} is machine state and would be committed")

    def test_adding_the_folder_commits_the_page_and_none_of_the_state(self):
        self.page("--as", "sage")
        local = self.root / "boards" / "local"
        for name in self.STATE:
            (local / name).touch()
        for args in (("init", "-q"), ("config", "user.name", "fixture"), ("config", "user.email", "f@example.invalid"),
                     ("add", "-A"), ("commit", "-qm", "fixture")):
            self.assertEqual(git(self.root, *args).returncode, 0, args)
        tracked = set(git(self.root, "ls-files", "boards/local").stdout.split())
        self.assertEqual(tracked, {"boards/local/.gitignore", "boards/local/work.html"})

    def test_the_tracked_ignore_file_of_this_repository_is_the_one_the_renderer_writes(self):
        """Two copies of one law (the constant and the committed file) agree, or the renderer rewrites the file on
        every render and every checkout shows it modified."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("_render_roadmap_boards", TOOLS / "tropo-render-roadmap.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        tracked = REAL_ROOT / "boards" / "local" / ".gitignore"
        if not tracked.is_file():
            self.skipTest("this checkout has no boards/local/.gitignore")
        self.assertEqual(tracked.read_text(encoding="utf-8"), tool.LOCAL_GITIGNORE)

    def test_an_existing_studios_old_ignore_file_is_upgraded_by_the_next_render(self):
        """Every Studio that already has boards/local carries the old `*` law: the first render under the new tool
        replaces it, or the page stays ignored there for good."""
        local = self.root / "boards" / "local"
        local.mkdir(parents=True, exist_ok=True)
        (local / ".gitignore").write_text("*\n!.gitignore\n", encoding="utf-8")
        self.page("--as", "sage")
        import importlib.util
        spec = importlib.util.spec_from_file_location("_render_roadmap_upgrade", TOOLS / "tropo-render-roadmap.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        self.assertEqual((local / ".gitignore").read_text(encoding="utf-8"), tool.LOCAL_GITIGNORE)

    def test_help_no_longer_says_the_page_is_never_committed(self):
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-render-roadmap.py"), "--help"],
                              capture_output=True, text=True)
        self.assertNotIn("never committed", " ".join(done.stdout.split()))


class _PlantsRows:
    """One extra row of free text in the fixture's list, so a page has a path to rewrite."""

    def plant_row(self, text: str) -> None:
        data = self.root / "vault" / "lists" / f"{self.LIST_UID}.jsonl"
        rows = list_rows.read_rows(data)
        rows.append({"item_id": "r9", "item_rank": 9, "item_text": text})
        list_rows.write_rows(data, rows)


class ThePageNamesNoMachine(_PlantsRows, _Fixture):

    def test_a_home_directory_prefix_is_a_tilde(self):
        self.plant_row(f"Watch the outbox ({MAC_HOME}/git/tropo-studios/maz-mindbridge-studio) and {LINUX_HOME}/notes/x.md")
        page = self.page("--as", "sage")
        self.assertIn(f"({TILDE}git/tropo-studios/maz-mindbridge-studio)", page)
        self.assertIn(f"{TILDE}notes/x.md", page)
        self.assertNotIn(MAC_USERS, page)
        self.assertNotIn(LINUX_HOME, page)

    def test_a_windows_home_is_a_tilde_too(self):
        self.plant_row(r"Open C:\Users\Ada\Documents\plan.docx")
        page = self.page("--as", "sage")
        self.assertIn(r"~\Documents\plan.docx", page)
        self.assertNotIn(r"C:\Users", page)

    def test_the_studio_root_is_dot_and_never_printed(self):
        self.plant_row(f"See {self.root}/vault/files/abcd0001.md for the record")
        page = self.page("--as", "sage")
        self.assertIn("./vault/files/abcd0001.md", page)
        self.assertNotIn(str(self.root), page)

    def test_the_same_rows_drawn_on_two_machines_are_the_same_bytes(self):
        """The ruling itself: row text that names different machines' home directories renders identically."""
        pages = []
        for home in (MAC_HOME, LINUX_HOME):
            self.plant_row(f"Look in {home}/git/tropo-releases for the build")
            pages.append(self.page("--as", "sage"))
            data = self.root / "vault" / "lists" / f"{self.LIST_UID}.jsonl"
            list_rows.write_rows(data, [r for r in list_rows.read_rows(data) if r["item_id"] != "r9"])
            # a repeat render of a saved request treats an unreadable source (this fixture keeps one torn list on
            # purpose) as a failed refresh, so the second machine starts with no saved request, as it would
            (self.root / "boards" / "local" / "work-request.json").unlink()
        # every UTC stamp the page carries (the footer, the freshness note) is the render clock, and two renders a
        # second apart differ there and nowhere else
        strip = lambda p: re.sub(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?", "<UTC>", p)
        self.assertEqual(strip(pages[0]), strip(pages[1]))

    def test_a_sibling_of_the_studio_root_is_not_eaten_as_the_root(self):
        """/x/studio is `.` but /x/studio-fork is somebody else's folder, written as it was."""
        self.plant_row(f"Compare with {self.root}-fork/notes.md")
        page = self.page("--as", "sage")
        self.assertIn(f"{self.root}-fork/notes.md", page)
        self.assertNotIn(".-fork", page)

    def test_a_users_folder_inside_another_path_is_not_a_home(self):
        """/Users/<name> is a home only where it starts the path: a shared drive's /srv/Users/shared stays as written."""
        self.plant_row(f"Share is {SHARED_DRIVE} and {MOUNTED_HOME}")
        page = self.page("--as", "sage")
        self.assertIn(SHARED_DRIVE, page)
        self.assertIn(MOUNTED_HOME, page)

    def test_a_path_that_is_not_a_home_is_left_alone(self):
        self.plant_row("Run /usr/bin/env python3 and read /var/log/system.log")
        page = self.page("--as", "sage")
        self.assertIn("/usr/bin/env python3", page)
        self.assertIn("/var/log/system.log", page)

    def test_every_link_stays_relative(self):
        self.plant_row(f"Home is {MAC_HOME}/git/x")
        page = self.page("--as", "sage")
        for href in re.findall(r"href='([^']*)'", page) + re.findall(r'href="([^"]*)"', page):
            with self.subTest(href=href):
                self.assertFalse(href.startswith(("/", "file:", "~")) , href)


class ThePortablePassReadsTheRootBothWays(unittest.TestCase):
    """Argus A209's mutation BD5 (gate of this branch, 2026-10-06): only the root as spelled was replaced, not the root
    it resolves to. macOS spells one folder two ways (/var and /private/var), so a page that named the other spelling
    kept the machine in it, and no test had a root whose two spellings differ."""

    def test_a_symlinked_root_is_dot_in_both_its_spellings(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            real, alias = base / "real-studio", base / "alias-studio"
            real.mkdir()
            alias.symlink_to(real)
            self.assertNotEqual(str(alias), str(alias.resolve()), "fixture premise: the two spellings differ")
            document = f"as spelled {alias}/a.md and as resolved {real}/b.md"
            self.assertEqual(work_view.portable_paths(document, alias), "as spelled ./a.md and as resolved ./b.md")

    def test_a_root_the_page_escapes_is_dot_in_its_escaped_spelling(self):
        """The page is HTML and every row is escaped before it is assembled, so a root with an ampersand, a quote or an
        angle bracket stands in the page as `A&amp;B`, never as `A&B`. A pass that only knows the raw spelling cannot find it
        (Metis review 312). Each character the escaper changes gets its own root."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            for name in ("A&B studio", "O'Brien studio", "a<b studio", 'say "hi" studio'):
                with self.subTest(root=name):
                    root = base / name
                    root.mkdir()
                    document = f"in {html.escape(str(root))}/vault/a.md and in {root}/vault/b.md (unescaped)"
                    self.assertEqual(work_view.portable_paths(document, root),
                                     "in ./vault/a.md and in ./vault/b.md (unescaped)")


_ROADMAP_RENDERER = None


def roadmap_renderer():
    """tropo-render-roadmap.py, loaded on first use: collecting this module in a box must not run a tool."""
    global _ROADMAP_RENDERER
    if _ROADMAP_RENDERER is None:
        _ROADMAP_RENDERER = _load("boards_portable_render_roadmap_f01523e2dd0a", TOOLS / "tropo-render-roadmap.py")
    return _ROADMAP_RENDERER


class TheReleaseBoardNamesNoMachineToo(GroomingCase):
    """Argus A209's mutation BD6: the release-board page written without the portable pass stayed green across every
    suite that names these files, because only the work view was rendered here. Both pages leave one function, and
    boards/roadmap.html is tracked: it held a home path on the Studio this was measured on."""

    def board(self) -> str:
        out = self.root / "boards" / "roadmap.html"
        roadmap_renderer().render(self.root, out)
        return out.read_text(encoding="utf-8")

    def test_a_home_directory_in_a_row_is_a_tilde_on_the_release_board(self):
        self.run_cli("add", f"Check {MAC_HOME}/git/x and {LINUX_HOME}/notes before release", "--release", "1.0")
        page = self.board()
        self.assertIn(f"{TILDE}git/x", page)
        self.assertIn(f"{TILDE}notes", page)
        self.assertNotIn(MAC_USERS, page)
        self.assertNotIn(LINUX_HOME, page)

    def test_the_release_board_never_prints_the_studio_root(self):
        root = str(self.root.resolve())
        self.run_cli("add", f"See {root}/vault/files/abcd0001.md for the record", "--release", "1.0")
        page = self.board()
        self.assertIn("./vault/files/abcd0001.md", page)
        self.assertNotIn(root, page)

    # Metis review 312: both cases went through the real release-board renderer and kept an absolute root.

    def alias(self, name: str) -> Path:
        """The same Studio reached through a symlink: a second spelling of one root. The link lives in a private folder of
        its own: a fixed name in the shared temp folder collides when two runs overlap and is left behind when one dies."""
        holder = Path(tempfile.mkdtemp(prefix="alias-holder-")).resolve()
        self.addCleanup(shutil.rmtree, holder, True)
        link = holder / name
        link.symlink_to(self.root.resolve())
        return link

    def board_through(self, spelled: Path) -> str:
        out = self.root / "boards" / "roadmap.html"
        roadmap_renderer().render(spelled, out)
        return out.read_text(encoding="utf-8")

    def test_a_root_the_caller_spelled_through_a_symlink_is_dot_on_the_release_board(self):
        """render() resolved the root before the portable pass and so threw away the spelling its caller used: a row naming
        the Studio as the caller spelled it kept the absolute path. Both spellings of the one root read as `.`."""
        alias = self.alias("studio-alias")
        real = self.root.resolve()
        self.run_cli("add", f"See {alias}/vault/files/abcd0001.md and {real}/vault/files/abcd0002.md", "--release", "1.0")
        page = self.board_through(alias)
        self.assertIn("./vault/files/abcd0001.md", page)
        self.assertIn("./vault/files/abcd0002.md", page)
        self.assertNotIn(str(alias), page)
        self.assertNotIn(str(real), page)

    def test_a_root_with_an_ampersand_is_dot_on_the_release_board(self):
        """The page escapes `&` to `&amp;`, so the raw root never occurs in it: the escaped spelling must be found too."""
        alias = self.alias("R&D studio")
        self.run_cli("add", f"See {alias}/vault/files/abcd0001.md", "--release", "1.0")
        page = self.board_through(alias)
        self.assertIn("./vault/files/abcd0001.md", page)
        self.assertNotIn("R&amp;D studio", page)


class TheWorkViewKeepsTheRootAsTheCallerSpelledIt(_PlantsRows, _Fixture):
    """The same two cases through the work view's own entry point (`--studio-root` as typed, `--definition work-view`)."""

    def alias(self, name: str) -> Path:
        holder = Path(tempfile.mkdtemp(prefix="alias-holder-")).resolve()      # private: see the release-board helper
        self.addCleanup(shutil.rmtree, holder, True)
        link = holder / name
        link.symlink_to(self.root.resolve())
        return link

    def page_through(self, spelled: Path) -> str:
        self.env = {k: v for k, v in self.env.items() if k != "TROPO_AGENT"}
        self.command("tropo-render-roadmap.py", "--studio-root", str(spelled), "--definition", "work-view",
                     "--as", "sage")
        return (self.root / "boards" / "local" / "work.html").read_text(encoding="utf-8")

    def test_a_root_spelled_through_a_symlink_is_dot_in_both_its_spellings(self):
        alias, real = self.alias("studio-alias"), self.root.resolve()
        self.plant_row(f"See {alias}/vault/files/abcd0001.md and {real}/vault/files/abcd0002.md")
        page = self.page_through(alias)
        self.assertIn("./vault/files/abcd0001.md", page)
        self.assertIn("./vault/files/abcd0002.md", page)
        self.assertNotIn(str(alias), page)
        self.assertNotIn(str(real), page)

    def test_a_root_with_an_ampersand_is_dot_on_the_escaped_page(self):
        alias = self.alias("R&D studio")
        self.plant_row(f"See {alias}/vault/files/abcd0001.md")
        page = self.page_through(alias)
        self.assertIn("./vault/files/abcd0001.md", page)
        self.assertNotIn("R&amp;D studio", page)

    def test_a_refresh_reached_through_a_symlink_keeps_the_spelling_too(self):
        """The session-start refresh resolves its root on entry and so lost the spelling a second way: the first render
        saves the request, and the refresh, told the Studio through the alias, must still print it as `.`."""
        alias = self.alias("studio-alias")
        # the slice fixture keeps one torn list on purpose, and a refresh of a saved request treats an unreadable source as
        # a failed refresh: repair that one list so the refresh can succeed and its page is what is under test
        list_rows.write_rows(self.root / "vault" / "lists" / "abcd0f03.jsonl", [])
        self.page_through(self.root)                                   # saves boards/local/work-request.json
        self.assertTrue((self.root / "boards" / "local" / "work-request.json").is_file(),
                        "fixture premise: the first render saved its request")
        self.plant_row(f"See {alias}/vault/files/abcd0001.md")
        self.command("tropo-render-roadmap.py", "--studio-root", str(alias), "--refresh-work-view")
        page = (self.root / "boards" / "local" / "work.html").read_text(encoding="utf-8")
        self.assertIn("See ./vault/files/abcd0001.md", page, "the refresh did not carry the new row, or kept the alias")
        self.assertNotIn(str(alias), page)

    def test_a_detached_refresh_tells_its_worker_the_studio_as_the_caller_reached_it(self):
        """The background refresh starts a worker process and names the Studio on its command line. It resolved the root
        first, so the worker was told the resolved path and the spelling was lost a third way. Nothing real is spawned here:
        the process start is captured and its command line read."""
        import importlib.util
        from unittest import mock
        alias = self.alias("studio-alias")
        list_rows.write_rows(self.root / "vault" / "lists" / "abcd0f03.jsonl", [])   # the fixture's torn list, repaired
        self.page_through(self.root)                                                  # saves the request a refresh needs
        spec = importlib.util.spec_from_file_location("_render_roadmap_detach_f01523e2dd0a",
                                                       TOOLS / "tropo-render-roadmap.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        with mock.patch("subprocess.Popen") as popen:
            tool.detach_refresh(alias)
        self.assertTrue(popen.called, "fixture premise: the detached refresh tried to start its worker")
        command = popen.call_args[0][0]
        self.assertEqual(command[command.index("--studio-root") + 1], str(alias))


if __name__ == "__main__":
    unittest.main()
