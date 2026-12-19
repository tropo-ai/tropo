"""The unfiled-files warning: a file sitting in a project's folder with no record is said, with the one command that
files it. Two places show it, and nothing refuses:

- the status report prints an `unfiled files` section (every boot; a fresh Studio is the report's "uninitialised"
  path, so that path prints it too), one entry per project, each naming a few files and the command
  `tropo-project.py --as <actor> continue "<project folder>"`;
- `tropo-project.py continue` prints an `unfiled:` line for any file the call left waiting that no earlier line
  names, after the retry line and before `board:`.

Detection is code (`lib/unfiled_files.py`): a regular file in the project's folder, one intake would try to file, with
no companion record. A file intake leaves alone on purpose (a link, a `~` or `.tmp` draft, an ignore-rule match, a
hidden name, the board) is not unfiled: continue already names those with `not filed:`.

Through the real command lines, in invented fixture Studios.

    python3 -B -m pytest tests/test_unfiled_files_warning.py        (from vault/tools)

Controls (each pair is a file that must be named beside one that must not):
  TheStatusSection -> the section is dropped, or lists a filed file, a draft or a hidden file, or the walk errors
                      silently, or the fresh-Studio path forgets the section
  TheContinueWarning -> the closing check is dropped, repeats a file a line above already names, or names `a.md`
                        because `a.md.tmp` was named
"""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests.test_continue_files_drops_f015fd5ec9ab import (  # noqa: E402
    CONCIERGE, INBOX, SALE_HOME, SIBLING, TRANSCRIPT, Fixture, out)
from tests.test_project_bring_f015aed07f0d import shared_checkout  # noqa: E402

UNFILED = "unfiled: "
HEADER = "unfiled files"
LIMIT_ONE = "from lib import unfiled_files\nunfiled_files.SCAN_LIMIT = 1\n"
CHECK_FAILS = ("from lib import unfiled_files\n"
               "def _boom(*a, **k):\n    raise OSError('boom')\n"
               "unfiled_files.unfiled_in = _boom\n")
SILENT = ('from lib import project_inbox\n'
          'project_inbox.file_project = lambda *a, **k: "%s: filed 0, already governed 0, refreshed 0"\n'
          % SALE_HOME)


def unfiled_lines(result):
    return [line for line in result.stdout.splitlines() if line.startswith(UNFILED)]


class TheContinueWarning(unittest.TestCase):

    def test_control_a_call_that_filed_everything_prints_no_unfiled_line(self):
        f = Fixture(self)
        result = f.cont()
        self.assertEqual(result.returncode, 0, out(result))
        self.assertIsNotNone(f.filed_uid(TRANSCRIPT))
        self.assertEqual(unfiled_lines(result), [], result.stdout)

    def test_a_refused_call_names_the_files_that_wait_after_the_retry(self):
        f = Fixture(self)
        f.person()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shared_checkout(f, Path(tmp.name), reachable=True)
        result = f.cont(actor="pat")
        self.assertEqual(result.returncode, 1, out(result))
        lines = result.stdout.splitlines()
        waiting = unfiled_lines(result)
        self.assertEqual(waiting, [f"unfiled: 1 file in {SALE_HOME} waits to be filed: 01-inbox/meeting transcript.md. "
                                   "The retry above files them once its reason is fixed."], result.stdout)
        self.assertGreater(lines.index(waiting[0]), max(i for i, line in enumerate(lines) if "retry:" in line),
                           "the unfiled line must come after the retry line:\n" + result.stdout)
        self.assertIsNone(f.filed_uid(TRANSCRIPT), "the warning filed something")

    def test_control_a_file_a_line_already_names_is_not_repeated(self):
        f = Fixture(self)
        path = f.root / TRANSCRIPT
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        result = f.cont()
        self.assertEqual(result.returncode, 1, out(result))
        self.assertTrue([line for line in result.stdout.splitlines() if line.startswith("still pending: ")], out(result))
        self.assertEqual(unfiled_lines(result), [], "a file named on a `still pending:` line was named again:\n"
                         + result.stdout)

    def test_a_pass_that_leaves_a_file_with_no_reason_says_so_and_how_to_run_it_again(self):
        f = Fixture(self)
        f.plant(f"{SALE_HOME}/notes.md", b"An invented note.\n")
        f.plant(f"{SALE_HOME}/notes.md.tmp", b"An invented lock file.\n")
        result = f.cont(prelude=SILENT)
        lines = unfiled_lines(result)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith(f"unfiled: 2 files in {SALE_HOME} are still not filed, and no line above "
                                            "says why: "), lines[0])
        # `notes.md` is named although `notes.md.tmp` is (on its own `not filed:` line): a whole path is explained
        # only by a line that names that whole path.
        self.assertIn("notes.md", lines[0].split("says why: ", 1)[1].split(", "))
        self.assertTrue(any(line.startswith("not filed: ") and "notes.md.tmp" in line
                            for line in result.stdout.splitlines()), result.stdout)
        self.assertNotIn("notes.md.tmp", lines[0], "a draft that intake leaves alone was called unfiled")
        again = result.stdout.splitlines()[result.stdout.splitlines().index(lines[0]) + 1]
        self.assertEqual(shlex.split(again.strip().split("Run it again: ", 1)[1].split(". If they", 1)[0]),
                         ["python3", "vault/tools/tropo-project.py", "--as", CONCIERGE, "continue", SIBLING], again)
        self.assertNotIn("no new drops", result.stdout, "two lines contradicted each other:\n" + result.stdout)
        self.assertEqual(result.stdout.strip().splitlines()[-1].split(":", 1)[0], "board", "board must stay last")
        self.assertEqual(result.returncode, 0, "the warning must never change the exit code:\n" + out(result))

    def test_control_a_link_a_draft_and_a_hidden_file_are_not_unfiled(self):
        f = Fixture(self)
        f.cont()
        os.symlink(f.root / TRANSCRIPT, f.root / INBOX / "transcript link.md")
        f.plant(INBOX + "~draft.md", b"An invented draft.\n")
        f.plant(INBOX + ".hidden.md", b"An invented hidden file.\n")
        result = f.cont(prelude=SILENT)
        self.assertEqual(unfiled_lines(result), [], result.stdout)

    def test_a_silent_leftover_never_follows_a_line_saying_nothing_is_waiting(self):
        """No draft, no pending line: only the folder check knows a file is left, and the receipt must not say
        `nothing is waiting` just above the line that names it."""
        f = Fixture(self)
        result = f.cont(prelude=SILENT)
        self.assertEqual(len(unfiled_lines(result)), 1, result.stdout)
        self.assertNotIn("no new drops", result.stdout, result.stdout)
        self.assertIn(f"{SALE_HOME}: filed 0, already governed 0, refreshed 0", result.stdout)

    def test_a_walk_that_stopped_at_the_limit_says_so_never_all_clear(self):
        f = Fixture(self)
        f.plant(f"{SALE_HOME}/more notes.md", b"An invented note.\n")
        result = f.cont(prelude=LIMIT_ONE)
        self.assertIn(f"unfiled: {SALE_HOME} holds more than 1 files, so the rest were not checked", result.stdout)
        self.assertEqual(result.returncode, 0, out(result))

    def test_a_check_that_cannot_run_is_said(self):
        f = Fixture(self)
        result = f.cont(prelude=CHECK_FAILS)
        self.assertIn(f"unfiled: could not check whether files in {SALE_HOME} are still waiting (boom)", result.stdout)
        self.assertNotIn("no new drops", result.stdout)
        self.assertEqual(result.returncode, 0, out(result))

    def test_a_refusal_after_the_project_resolves_names_the_waiting_files_too(self):
        """The `project_reason` refusals (not only the shared-checkout one) end with the waiting files named."""
        f = Fixture(self)
        result = f.cont(prelude="from lib import project_bring\n"
                                "project_bring.Bring.project_reason = lambda self, moving=False: 'an invented hold'\n")
        self.assertIn("nothing filed: an invented hold", result.stdout)
        self.assertEqual(len(unfiled_lines(result)), 1, result.stdout)
        self.assertIn("meeting transcript.md", unfiled_lines(result)[0])
        self.assertEqual(result.returncode, 1, out(result))

    def test_a_windows_receipt_path_still_counts_as_named(self):
        """A receipt line that spells the path with backslashes (Windows) explains the file as the POSIX spelling does:
        no `unfiled:` line repeats a file a `still pending:` line already names."""
        f = Fixture(self)
        windows = "projects\\summer festival\\01-inbox\\meeting transcript.md"
        receipt = f"{SALE_HOME}: filed 0, already governed 0, refreshed 0\nHeld {windows}: held by an invented operation"
        prelude = ("from lib import project_inbox\n"
                   f"project_inbox.file_project = lambda *a, **k: {receipt!r}\n")
        result = f.cont(prelude=prelude)
        self.assertIn("still pending: " + windows, result.stdout, result.stdout)
        self.assertEqual(unfiled_lines(result), [], "a path named with backslashes was named again:\n" + result.stdout)

    def test_a_sibling_projects_files_are_not_named(self):
        f = Fixture(self)
        f.plant("projects/spring workshop/01-inbox/Another drop.md", b"An invented drop.\n")
        result = f.cont(prelude=SILENT)
        self.assertNotIn("Another drop", result.stdout)


class TheStatusSection(unittest.TestCase):
    """End to end through the shipped status tool: its own copy in a scratch Studio with no studio-ops (the
    uninitialised report, which is what a fresh customer Studio gets), run with --no-emit."""

    @staticmethod
    def uid_of(name):
        return f"aaaa0000aa{len(name):02d}"

    def studio(self, projects, plain=()):
        """{folder name: {relative file: bytes}} -> a scratch Studio; each folder is a governed project whose marker
        holds a uid, except the names in `plain`, whose marker holds none (the command then names the folder)."""
        tmp = tempfile.TemporaryDirectory(prefix="unfiled-status-")
        self.addCleanup(tmp.cleanup)
        studio = Path(tmp.name).resolve() / "studio"
        (studio / ".tropo").mkdir(parents=True)
        (studio / "vault").mkdir()
        shutil.copytree(TOOLS, studio / "vault" / "tools",
                        ignore=shutil.ignore_patterns("__pycache__", "tests", "guard_codemod_record"))
        for name, files in projects.items():
            home = studio / "projects" / name
            (home / ".tropo-studio").mkdir(parents=True)
            uid = "" if name in plain else f'uid: "{self.uid_of(name)}"\n'
            (home / ".tropo-studio" / ".tropo-folder.md").write_text(
                f'---\n{uid}type: project\noriginal_path: "projects/{name}"\n---\n')
            for relative, data in files.items():
                path = home / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        return studio

    def filed(self, studio, project, relative):
        side = studio / "projects" / project / Path(relative).parent / ".tropo-studio" / (Path(relative).name + ".tropo.md")
        side.parent.mkdir(parents=True, exist_ok=True)
        side.write_text('---\nuid: "aaaa0000bb01"\ntype: file\n---\n')

    def status(self, studio, *extra):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONPATH", None)
        done = subprocess.run([sys.executable, "-B", str(studio / "vault/tools/tropo-studio-status.py"), "--no-emit",
                               *extra], cwd=studio, capture_output=True, text=True, timeout=180, env=env)
        self.assertEqual(0, done.returncode, done.stderr[-2000:] + done.stdout[-2000:])
        return done.stdout

    def section(self, text):
        self.assertIn(f"\n{HEADER}\n", text, "no `unfiled files` section:\n" + text[-1500:])
        return text.split(f"\n{HEADER}\n", 1)[1].split("\n\n", 1)[0]

    def test_a_dropped_file_is_named_with_the_command_that_files_it(self):
        studio = self.studio({"summer festival": {"01-inbox/budget.md": b"x\n", "notes/call.md": b"y\n"}})
        text = self.status(studio, "--as", "po")
        section = self.section(text)
        self.assertIn("projects/summer festival: 2 files not filed yet (01-inbox/budget.md, notes/call.md).", section)
        command = f"python3 vault/tools/tropo-project.py --as po continue {self.uid_of('summer festival')}"
        self.assertIn("To file them, run: " + command, section)

    def test_the_command_names_no_actor_it_was_not_given(self):
        studio = self.studio({"plant sale": {"a.md": b"x\n"}})
        section = self.section(self.status(studio))
        self.assertIn("1 file not filed yet (a.md).", section)
        self.assertIn(f"To file it, run: python3 vault/tools/tropo-project.py --as po continue {self.uid_of('plant sale')}",
                      section)

    def test_a_marker_with_no_uid_names_the_folder_and_a_flag_like_name_gets_a_double_dash(self):
        studio = self.studio({"plant sale": {"a.md": b"x\n"}, "-draft": {"b.md": b"y\n"}},
                             plain=("plant sale", "-draft"))
        section = self.section(self.status(studio, "--as", "po"))
        self.assertIn("run: python3 vault/tools/tropo-project.py --as po continue 'plant sale'", section)
        self.assertIn("run: python3 vault/tools/tropo-project.py --as po continue -- -draft", section)

    def test_the_status_calls_the_warning_in_both_reports(self):
        """The wiring, not the words: the normal report (every established Studio) and the uninitialised one (a fresh
        Studio) each call `unfiled_files_lines`. Deleting either call fails here, not in a customer's boot."""
        import ast
        tree = ast.parse((TOOLS / "tropo-studio-status.py").read_text())
        callers = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
                   for call in ast.walk(fn) if isinstance(call, ast.Call)
                   and getattr(call.func, "id", "") == "unfiled_files_lines"}
        self.assertEqual({"main", "report_uninitialised"}, callers)

    def test_a_malformed_marker_is_named_and_the_other_projects_are_still_checked(self):
        studio = self.studio({"good": {"a.md": b"x\n"}, "bad": {"b.md": b"y\n"}})
        (studio / "projects/bad/.tropo-studio/.tropo-folder.md").write_text("---\ntitle: [unclosed\n---\n")
        section = self.section(self.status(studio, "--as", "po"))
        self.assertIn("projects/good: 1 file not filed yet (a.md).", section)
        self.assertIn("[WARN] could not check bad", section)

    def test_a_walk_that_stopped_at_the_limit_is_said_even_when_it_found_nothing(self):
        studio = self.studio({"big": {f"f{n}.md": b"x\n" for n in range(3)}})
        for n in range(3):
            self.filed(studio, "big", f"f{n}.md")
        # Put back the `lib` modules this process held before, not an empty slate: files collected earlier in the same
        # run bound those module objects at import, and patch them there (f015ad8c77a5).
        held = {m: sys.modules[m] for m in sys.modules if m == "lib" or m.startswith("lib.")}
        sys.path.insert(0, str(studio / "vault/tools"))
        try:
            from lib import unfiled_files
            with mock.patch.object(unfiled_files, "SCAN_LIMIT", 2):
                lines = unfiled_files.advisory_lines(studio, "po")
        finally:
            sys.path.remove(str(studio / "vault/tools"))
            for name in [m for m in sys.modules if m == "lib" or m.startswith("lib.")]:
                del sys.modules[name]
            sys.modules.update(held)
        self.assertEqual(1, len(lines), lines)
        self.assertIn("projects/big: more than 2 files, so only the first were checked", lines[0])

    def test_a_nested_projects_files_are_not_called_unfiled_in_the_outer_project(self):
        studio = self.studio({"outer": {"top.md": b"x\n"}})
        inner = studio / "projects/outer/phase two"
        uid = "aaaa0000cc01"
        for folder, kind in ((inner, "project"), (inner / "01-inbox", "project")):
            (folder / ".tropo-studio").mkdir(parents=True)
            members = "" if folder == inner else f'member_of: ["{uid}"]\n'
            (folder / ".tropo-studio/.tropo-folder.md").write_text(
                f'---\nuid: "{uid if folder == inner else "aaaa0000cc02"}"\ntype: {kind}\n{members}---\n')
        (inner / "01-inbox/plan.md").write_bytes(b"y\n")
        (studio / "vault/files").mkdir(parents=True)
        (studio / f"vault/files/{uid}.md").write_text(f'---\nuid: "{uid}"\ntype: project\n---\n')
        section = self.section(self.status(studio, "--as", "po"))
        self.assertIn("projects/outer: 1 file not filed yet (top.md).", section)
        self.assertNotIn("plan.md", section)

    def test_control_a_filed_file_a_draft_a_hidden_file_and_a_link_are_not_listed(self):
        studio = self.studio({"plant sale": {"filed.md": b"x\n", "~draft.md": b"x\n", ".hidden.md": b"x\n",
                                             "scratch.tmp": b"x\n", "open.md": b"x\n"}})
        self.filed(studio, "plant sale", "filed.md")
        os.symlink(studio / "projects/plant sale/open.md", studio / "projects/plant sale/link.md")
        section = self.section(self.status(studio, "--as", "po"))
        self.assertIn("1 file not filed yet (open.md).", section)
        for name in ("filed.md", "~draft", ".hidden", "scratch.tmp", "link.md"):
            self.assertNotIn(name, section)

    def test_control_nothing_unfiled_prints_no_section(self):
        studio = self.studio({"plant sale": {"a.md": b"x\n"}})
        self.filed(studio, "plant sale", "a.md")
        self.assertNotIn(f"\n{HEADER}\n", self.status(studio, "--as", "po"))

    def test_the_status_files_nothing(self):
        studio = self.studio({"plant sale": {"a.md": b"x\n"}})
        before = sorted(p.relative_to(studio / "projects").as_posix() for p in (studio / "projects").rglob("*"))
        self.section(self.status(studio, "--as", "po"))
        after = sorted(p.relative_to(studio / "projects").as_posix() for p in (studio / "projects").rglob("*"))
        self.assertEqual(before, after, "the report wrote into a project")

    @unittest.skipIf(os.geteuid() == 0, "root can read a folder with no permissions")
    def test_a_folder_that_cannot_be_read_is_named_never_read_as_clear(self):
        studio = self.studio({"plant sale": {"locked/a.md": b"x\n"}})
        locked = studio / "projects/plant sale/locked"
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)
        section = self.section(self.status(studio, "--as", "po"))
        self.assertIn("[WARN] could not check plant sale", section)
        self.assertIn("NOT an all-clear", section)

    @unittest.skipIf(os.geteuid() == 0, "root can list a folder with no permissions")
    def test_a_folder_that_can_be_entered_but_not_listed_is_named_never_read_as_clear(self):
        """Mode 0o100: the folder's marker path can be tried (so the nested-project check passes), but `os.walk`
        cannot list it. Only the strict walk says so; without it the report would print nothing at all."""
        studio = self.studio({"plant sale": {"locked/a.md": b"x\n"}})
        locked = studio / "projects/plant sale/locked"
        os.chmod(locked, 0o100)
        self.addCleanup(os.chmod, locked, 0o755)
        section = self.section(self.status(studio, "--as", "po"))
        self.assertIn("[WARN] could not check plant sale", section)

    def test_more_than_five_projects_are_counted_not_all_listed(self):
        studio = self.studio({f"project {n}": {"a.md": b"x\n"} for n in range(7)})
        section = self.section(self.status(studio, "--as", "po"))
        self.assertEqual(section.count("To file it, run:"), 5, section)
        self.assertIn("and 2 more project(s) with files not filed yet.", section)

    def test_more_than_five_files_are_counted_not_all_listed(self):
        studio = self.studio({"plant sale": {f"f{n}.md": b"x\n" for n in range(8)}})
        section = self.section(self.status(studio, "--as", "po"))
        self.assertIn("8 files not filed yet (f0.md, f1.md, f2.md, f3.md, f4.md, and 3 more).", section)


if __name__ == "__main__":
    unittest.main()
