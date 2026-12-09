#!/usr/bin/env python3
"""Root filing guidance reaches an existing Studio through the owner's own agent.

The upgrade never writes the root CLAUDE.md or AGENTS.md (test_root_files_untouched_by_apply.py).
The project playbook (vault/playbooks/57a87001.md) carries the exact block and the instruction.
Code only notices: lib/root_guidance.py compares each root file's block with the playbook's, and
two places print what it finds. The post-upgrade diagnostic prints it after its verdict, in the
human report only. tropo-studio-status.py prints it at every boot. Neither writes a root file.

WHAT TURNS EACH TEST RED:
  OneShippedBlock -> the playbook, a fresh template and the other template disagree about the
        block, or a template loses its markers.
  TheCheck -> any disposition misjudged: a current block (LF or CRLF, with or without a final
        newline) must be quiet, a missing, outdated or broken one must be named, and an
        unreadable playbook must say so rather than go quiet.
  TheInstructedEditIsQuiet -> the note's placement rule, applied to every owner shape, does not
        satisfy the check, or changes a byte outside the block.
  TheDiagnosticAdvises -> the advisory leaves the human report, enters the JSON, or changes the
        exit code.
  TheStatusAdvises -> tropo-studio-status stops printing the section, or prints it when both
        blocks are current.

The stale compaction-trigger line in the owner files joins the same note (one preview, one yes):
  TheOneNote -> the note stops listing both kinds of edit, lists one twice, or drops the
        print-trigger source, the one-preview rule or the JSON check.
  OwnerTriggerFiles -> on a legacy (v1.104-shaped) Studio the diagnostic stops naming each of the
        five owner files, names a file an update does write, or names anything on a fresh or a
        repaired Studio; or the repair the note describes changes a byte outside the sentence or
        breaks a JSON file; or the validator's FAIL or its C2 cure text changes; or a linked owner
        file (the file or a folder on its path) is offered as an edit instead of flagged once.
  TheOneNote (show in full) -> the note or the diagnostic's closing line stops saying to write
        every block and sentence out in full, never a summary or a pointer to a file.
  ExactOldSentencesOnly -> a compaction line that is not exactly one of the older shipped
        sentences is offered instead of left alone (Argus A227's cases: a customised hook followed
        by an owner field, an edited Markdown trigger followed by an owner paragraph, an edit near
        the end, a repeat); or, in a JSON settings file, a sentence outside the compaction hook
        makes the file offerable (Argus A227 re-gate: an owner preference quoting the old sentence
        beside a customised hook), or a quoted copy beside the hook sentence does; or part B stops
        listing exactly those sentences or saying the hook rule.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
STUDIO = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import root_guidance as rg  # noqa: E402

PLAYBOOK = STUDIO / rg.PLAYBOOK_REL
TEMPLATES = {name: STUDIO / "vault" / "templates" / "root-docs" / name for name in rg.ROOTS}


def _block(passage: str, nl: str = "\n") -> str:
    return rg.BEGIN + nl + passage + nl + rg.END


def _studio(tmp: Path, roots: dict) -> Path:
    """A minimal Studio: the shipped playbook and the given root files (bytes)."""
    studio = tmp / "studio"
    (studio / "vault" / "playbooks").mkdir(parents=True)
    (studio / ".tropo").mkdir()
    shutil.copy(PLAYBOOK, studio / rg.PLAYBOOK_REL)
    for name, data in roots.items():
        (studio / name).write_bytes(data)
    return studio


def _snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()}


def instructed_edit(data: bytes, passage: str) -> bytes:
    """The note's rule, as an agent following it would apply it: replace between the markers, or
    insert the block plus one blank line after valid frontmatter (with a blank line before it) or
    at the start of the file, in the file's own line endings."""
    nl = "\r\n" if b"\r\n" in data else "\n"
    text = data.decode("utf-8")
    if rg.BEGIN in text:
        head, rest = text.split(rg.BEGIN, 1)
        tail = rest.split(rg.END, 1)[1]
        return (head + _block(passage, nl) + tail).encode("utf-8")
    lines = text.split(nl)
    if lines and lines[0] == "---" and "---" in lines[1:]:
        close = lines.index("---", 1)
        head = nl.join(lines[:close + 1]) + nl
        return (head + nl + _block(passage, nl) + nl + nl + text[len(head):]).encode("utf-8")
    return (_block(passage, nl) + nl + nl + text).encode("utf-8")


OWNER = ("---\ntier: os\n---\n## Owner notes (top)\n\ncafé — kept.\n\n# Vendor text\n\n"
         "Trailing spaces:   \n\tTabbed line.\nLast owner line.\n")


def owner_shape(variant: str) -> bytes:
    text = OWNER if variant != "no-frontmatter" else OWNER.split("---\n", 2)[2]
    if variant.endswith("nofinal"):
        text = text.rstrip("\n")
    if variant.startswith("crlf"):
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8")


VARIANTS = ("lf", "crlf", "lf-nofinal", "crlf-nofinal", "no-frontmatter")


class OneShippedBlock(unittest.TestCase):

    def test_the_playbook_states_the_block(self):
        passage = rg.expected_passage(STUDIO)
        self.assertTrue(passage.startswith("**File a document into a project.**"))
        self.assertNotIn("\n", passage)

    def test_both_fresh_templates_carry_exactly_that_block(self):
        passage = rg.expected_passage(STUDIO)
        for name, path in TEMPLATES.items():
            with self.subTest(template=name):
                text = path.read_text(encoding="utf-8")
                self.assertIn(_block(passage), text)
                current, problem = rg._region(text)
                self.assertIsNone(problem)
                self.assertEqual(passage, current)

    def test_the_advisory_points_at_a_section_that_exists(self):
        self.assertIn(f"## {rg.ROOT_SECTION}\n", PLAYBOOK.read_text(encoding="utf-8"))


class TheCheck(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="root-guidance-")
        self.tmp = Path(self._tmp.name).resolve()
        self.passage = rg.expected_passage(STUDIO)

    def tearDown(self):
        self._tmp.cleanup()

    def judge(self, claude: bytes, agents: bytes | None = None) -> dict:
        roots = {"CLAUDE.md": claude}
        roots["AGENTS.md"] = agents if agents is not None else instructed_edit(owner_shape("lf"), self.passage)
        studio = _studio(self.tmp, roots)
        return dict(rg.findings(studio))

    def test_current_blocks_are_quiet_in_every_owner_shape(self):
        for variant in VARIANTS:
            with self.subTest(variant=variant):
                found = self.judge(instructed_edit(owner_shape(variant), self.passage))
                self.assertEqual({}, found)
                shutil.rmtree(self.tmp / "studio")

    def test_a_missing_block_is_named(self):
        self.assertIn("missing", self.judge(owner_shape("crlf"))["CLAUDE.md"])

    def test_an_outdated_block_is_named(self):
        old = instructed_edit(owner_shape("lf"), "**File a document into a project.** Older words.")
        self.assertIn("outdated", self.judge(old)["CLAUDE.md"])

    def test_broken_markers_are_named(self):
        one = (rg.BEGIN + "\ntext\n").encode()
        two = (_block(self.passage) + "\n" + _block(self.passage) + "\n").encode()
        shared = ("prose " + rg.BEGIN + "\n" + self.passage + "\n" + rg.END + "\n").encode()
        backwards = (rg.END + "\n" + self.passage + "\n" + rg.BEGIN + "\n").encode()
        for label, data in (("one", one), ("two", two), ("shared", shared), ("backwards", backwards)):
            with self.subTest(case=label):
                self.assertIn("marker", self.judge(data)["CLAUDE.md"])
                shutil.rmtree(self.tmp / "studio")

    def test_absent_link_and_unreadable_files_are_named(self):
        studio = _studio(self.tmp, {"CLAUDE.md": b"\xff\xfe not utf-8"})
        (studio / "elsewhere.md").write_bytes(instructed_edit(owner_shape("lf"), self.passage))
        os.symlink(studio / "elsewhere.md", studio / "AGENTS.md")
        found = dict(rg.findings(studio))
        self.assertIn("could not be read", found["CLAUDE.md"])
        self.assertIn("link", found["AGENTS.md"])
        (studio / "AGENTS.md").unlink()
        self.assertIn("does not exist", dict(rg.findings(studio))["AGENTS.md"])

    def test_an_unreadable_playbook_is_a_warning_not_silence(self):
        studio = _studio(self.tmp, {"CLAUDE.md": owner_shape("lf"), "AGENTS.md": owner_shape("lf")})
        (studio / rg.PLAYBOOK_REL).write_text("# no section here\n", encoding="utf-8")
        lines = rg.advisory_lines(studio)
        self.assertEqual(1, len(lines))
        self.assertIn("[WARN] root guidance could not be checked", lines[0])

    def test_the_advisory_names_the_file_and_the_section(self):
        studio = _studio(self.tmp, {"CLAUDE.md": owner_shape("lf"),
                                    "AGENTS.md": instructed_edit(owner_shape("lf"), self.passage)})
        lines = rg.advisory_lines(studio)
        self.assertIn("CLAUDE.md", lines[0])
        self.assertFalse(any("AGENTS.md" in line for line in lines))
        self.assertIn(rg.POINTER, lines[-1])

    def test_the_check_writes_nothing(self):
        studio = _studio(self.tmp, {"CLAUDE.md": owner_shape("crlf"), "AGENTS.md": owner_shape("lf-nofinal")})
        before = _snapshot(studio)
        rg.advisory_lines(studio)
        self.assertEqual(before, _snapshot(studio))


class TheInstructedEditIsQuiet(unittest.TestCase):
    """The note's placement rule satisfies the check and keeps every byte outside the block.
    This proves the rule is consistent, not that an agent follows it (that is the installed walk)."""

    def test_every_owner_shape(self):
        passage = rg.expected_passage(STUDIO)
        for variant in VARIANTS:
            with self.subTest(variant=variant):
                before = owner_shape(variant)
                after = instructed_edit(before, passage)
                nl = b"\r\n" if variant.startswith("crlf") else b"\n"
                block = _block(passage, nl.decode()).encode("utf-8")
                inserted = (nl if variant != "no-frontmatter" else b"") + block + nl + nl
                # Removing the inserted block and its separator lines gives the owner's bytes back.
                self.assertEqual(1, after.count(inserted))
                self.assertEqual(before, after.replace(inserted, b"", 1))
                if variant == "no-frontmatter":
                    self.assertTrue(after.startswith(block))
                current, problem = rg._region(after.decode("utf-8"))
                self.assertEqual((passage, None), (current, problem))
                self.assertEqual(instructed_edit(after, passage), after, "a repeat must change nothing")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TheDiagnosticAdvises(unittest.TestCase):

    def run_diagnostic(self, studio: Path, *args: str):
        tool = _load("tropo_post_upgrade_diagnostic_roots", TOOLS / "tropo-post-upgrade-diagnostic.py")
        receipt = {"schema": "x", "verdict": "PASS", "exit": 0}
        out = io.StringIO()
        with mock.patch.object(tool.pud, "diagnose", return_value=receipt), \
                mock.patch.object(tool.pud, "render", return_value="VERDICT: PASS"), \
                contextlib.redirect_stdout(out):
            code = tool.main(["--studio", str(studio), *args])
        return code, out.getvalue()

    def test_after_the_verdict_in_the_human_report_only(self):
        with tempfile.TemporaryDirectory(prefix="root-diag-") as tmp:
            studio = _studio(Path(tmp).resolve(), {"CLAUDE.md": owner_shape("crlf"),
                                                   "AGENTS.md": owner_shape("lf-nofinal")})
            code, text = self.run_diagnostic(studio)
            self.assertEqual(0, code)
            self.assertIn("OWNER FILE EDITS", text)
            self.assertLess(text.index("VERDICT: PASS"), text.index("OWNER FILE EDITS"))
            self.assertLess(text.index("RECEIPT:"), text.index("OWNER FILE EDITS"))
            self.assertIn("CLAUDE.md", text.split("OWNER FILE EDITS", 1)[1])
            self.assertIn("AGENTS.md", text.split("OWNER FILE EDITS", 1)[1])

            code, text = self.run_diagnostic(studio, "--json")
            self.assertEqual(0, code)
            self.assertNotIn("OWNER FILE EDITS", text)
            self.assertEqual({"schema": "x", "verdict": "PASS", "exit": 0}, json.loads(text))

    def test_quiet_when_both_blocks_are_current(self):
        passage = rg.expected_passage(STUDIO)
        with tempfile.TemporaryDirectory(prefix="root-diag-") as tmp:
            studio = _studio(Path(tmp).resolve(),
                             {name: instructed_edit(owner_shape("crlf-nofinal"), passage) for name in rg.ROOTS})
            _, text = self.run_diagnostic(studio)
            self.assertNotIn("OWNER FILE EDITS", text)


class TheStatusAdvises(unittest.TestCase):
    """End to end through the shipped tool: its own copy in a scratch Studio with no studio-ops
    yet (the uninitialised report), run with --no-emit."""

    def run_status(self, roots: dict) -> str:
        with tempfile.TemporaryDirectory(prefix="root-status-") as tmp:
            studio = _studio(Path(tmp).resolve(), roots)
            tools = studio / "vault" / "tools"
            tools.mkdir(parents=True)
            shutil.copy(TOOLS / "tropo-studio-status.py", tools / "tropo-studio-status.py")
            shutil.copytree(TOOLS / "lib", tools / "lib",
                            ignore=shutil.ignore_patterns("__pycache__", "guard_codemod_record"))
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            env.pop("PYTHONPATH", None)
            done = subprocess.run([sys.executable, "-B", str(tools / "tropo-studio-status.py"), "--no-emit"],
                                  cwd=studio, capture_output=True, text=True, timeout=120, env=env)
            self.assertEqual(0, done.returncode, done.stderr[-2000:])
            for name, data in roots.items():
                self.assertEqual(data, (studio / name).read_bytes(), f"status changed {name}")
            return done.stdout

    def test_names_the_file_when_a_block_is_missing(self):
        passage = rg.expected_passage(STUDIO)
        out = self.run_status({"CLAUDE.md": owner_shape("crlf"),
                               "AGENTS.md": instructed_edit(owner_shape("lf"), passage)})
        self.assertIn("\nroot guidance\n", out)
        section = out.split("\nroot guidance\n", 1)[1]
        self.assertIn("[ADVISORY] CLAUDE.md", section)
        self.assertNotIn("[ADVISORY] AGENTS.md", section)
        self.assertIn(rg.ROOT_SECTION, section)

    def test_quiet_when_both_blocks_are_current(self):
        passage = rg.expected_passage(STUDIO)
        out = self.run_status({name: instructed_edit(owner_shape("lf-nofinal"), passage) for name in rg.ROOTS})
        self.assertNotIn("root guidance", out)


# --------------------------------------------------------------------------- owner trigger lines

def _section() -> str:
    text = PLAYBOOK.read_text(encoding="utf-8")
    return text.split(f"## {rg.ROOT_SECTION}\n", 1)[1].split("\n## ", 1)[0]


OWNER_TRIGGER_FILES = ("CLAUDE.md", "AGENTS.md", ".cursorrules", ".claude/settings.json",
                       ".gemini/settings.json")


class TheOneNote(unittest.TestCase):

    def test_one_section_lists_both_kinds_of_edit_once(self):
        text = PLAYBOOK.read_text(encoding="utf-8")
        self.assertEqual(1, text.count(f"## {rg.ROOT_SECTION}\n"))
        section = _section()
        self.assertEqual(1, section.count("**A. The filing block**"))
        self.assertEqual(1, section.count("**B. The trigger line.**"))
        for name in OWNER_TRIGGER_FILES:
            self.assertIn(f"`{name}`", section)
        for rule in ("one preview of all of them, one question, one yes",
                     "tropo-compact-continue.py --print-trigger",
                     "python3 -m json.tool",
                     "covers none of them",
                     "**Show the owner every due edit together before you ask for anything",
                     "The question comes after the preview is on screen, in the same message",
                     "Never ask first and show afterwards",
                     "**A linked file is never edited, under A or B.**"):
            self.assertIn(rule, section)

    def test_the_preview_shows_everything_in_full(self):
        """Vela's diagnosed miss: an agent wrote "the full text is in the playbook" and edited. The
        note says to write every block and sentence out, never summarise, never point to a file."""
        section = _section()
        for rule in ("every block and every sentence in full, word for word: never a summary",
                     "Write out each in full in the message itself",
                     "Never summarise them, and never point to the playbook or any other file instead"):
            self.assertIn(rule, section)

    def test_part_b_matches_only_the_exact_older_sentences(self):
        """The note lists exactly the sentences the code offers, and never describes the match by
        a start and an end (a loose match ran into owner text)."""
        part_b = _section().split("**B. The trigger line.**", 1)[1].split("**A linked file", 1)[0]
        listed = part_b.split("```text\n", 1)[1].split("\n```", 1)[0].split("\n")
        self.assertEqual(list(rg.KNOWN_OLD_TRIGGERS), listed)
        self.assertIn("matching it exactly, character for character", part_b)
        self.assertIn("leave it alone and show its compaction line to the owner", part_b)
        self.assertIn("the sentence counts only inside the compaction hook itself", part_b)
        self.assertIn("a copy sits elsewhere (an owner preference, a note, another hook), leave the file alone", part_b)
        self.assertNotIn("begins", part_b)
        self.assertNotIn("and ends", part_b)


def _cc():
    """Registered in sys.modules before it runs: its dataclasses look their module up there."""
    name = "tropo_compact_continue_for_owner_edits"
    spec = importlib.util.spec_from_file_location(name, TOOLS / "tropo-compact-continue.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


LEGACY_PHRASE = "you no longer remember completing boot"
CURRENT_PHRASE = "your context opens with a summary of an earlier part of this same session"


def _owner_files(trigger: str, *, nl: str = "\n", final: bool = True) -> dict:
    """The five owner files in their shipped shapes, carrying `trigger`, with owner text around the
    markdown ones. The JSON files are the hook shapes the v1.104 box shipped."""
    def md(title):
        text = (f"---\ntier: os\n---\n# {title}\n\nOwner text above, café.\n\n> {trigger}\n\n"
                f"Owner text below.   \n\tTabbed.\n")
        text = text if final else text.rstrip("\n")
        return text.replace("\n", nl).encode("utf-8")

    claude = {"hooks": {"SessionStart": [{"matcher": "compact", "hooks": [
        {"type": "command", "command": f"printf %s '{trigger}'"}]}]}, "owner": "kept"}
    gemini = {"hooks": {"SessionStart": [{"matcher": "compress", "hooks": [
        {"type": "command", "command": f'printf %s "{trigger}"'}]}]}, "owner": "kept"}
    return {"CLAUDE.md": md("CLAUDE.md"), "AGENTS.md": md("AGENTS.md"), ".cursorrules": md("rules"),
            ".claude/settings.json": (json.dumps(claude, indent=2) + "\n").encode("utf-8"),
            ".gemini/settings.json": (json.dumps(gemini, indent=2) + "\n").encode("utf-8")}


def _trigger_studio(tmp: Path, files: dict) -> Path:
    """An installed (recipient) Studio: the shipped playbook, the compaction tool, the owner files."""
    studio = _studio(tmp, {})
    (studio / "vault" / "tools").mkdir(parents=True)
    shutil.copy(TOOLS / "tropo-compact-continue.py", studio / "vault" / "tools" / "tropo-compact-continue.py")
    (studio / ".tropo" / "update-source.json").write_text("{}\n", encoding="utf-8")
    for rel, data in files.items():
        (studio / rel).parent.mkdir(parents=True, exist_ok=True)
        (studio / rel).write_bytes(data)
    return studio


def repair_trigger(data: bytes, printed: str) -> bytes:
    """The note's B rule as an agent following it applies it: the one sentence from `If this agent
    session was compacted or auto-compacted` to `before any other work.`, replaced by the printed
    text, everything around it kept."""
    text = data.decode("utf-8")
    start = text.index("If this agent session was compacted or auto-compacted")
    end = text.index("before any other work.", start) + len("before any other work.")
    assert text.count("If this agent session was compacted or auto-compacted") == 1
    return (text[:start] + printed + text[end:]).encode("utf-8")


class _OwnerFixture(unittest.TestCase):
    """The legacy trigger, the printed trigger and the diagnostic, shared; no tests of its own."""

    @classmethod
    def setUpClass(cls):
        cls.cc = _cc()
        cls.legacy = cls.cc.TRIGGER_LINE.replace(CURRENT_PHRASE, LEGACY_PHRASE)
        assert cls.legacy != cls.cc.TRIGGER_LINE, "fixture anchor moved"
        cls.diag = _load("tropo_post_upgrade_diagnostic_owner", TOOLS / "tropo-post-upgrade-diagnostic.py")
        printed = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-compact-continue.py"),
                                  "--print-trigger"], capture_output=True, text=True, timeout=60)
        assert printed.returncode == 0, printed.stderr
        cls.printed = printed.stdout.strip()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="owner-trigger-")
        self.tmp = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def named(self, studio: Path) -> list:
        files, warnings = self.diag._owner_trigger_files(studio)
        self.assertEqual([], warnings)
        return files

    def diagnostic_text(self, studio: Path, *args: str) -> tuple[int, str]:
        receipt = {"schema": "x", "verdict": "FAIL", "exit": 1}
        out = io.StringIO()
        with mock.patch.object(self.diag.pud, "diagnose", return_value=receipt), \
                mock.patch.object(self.diag.pud, "render", return_value="VERDICT: FAIL"), \
                contextlib.redirect_stdout(out):
            code = self.diag.main(["--studio", str(studio), *args])
        return code, out.getvalue()


class OwnerTriggerFiles(_OwnerFixture):

    def test_print_trigger_is_the_canonical_line(self):
        self.assertEqual(self.cc.TRIGGER_LINE, self.printed)

    def test_a_legacy_studio_names_all_five_and_the_note_once(self):
        studio = _trigger_studio(self.tmp, _owner_files(self.legacy))
        named = dict(self.named(studio))
        self.assertEqual(sorted(OWNER_TRIGGER_FILES), sorted(named))
        for problem in named.values():
            self.assertIn("outdated compaction-trigger line", problem)
        code, text = self.diagnostic_text(studio)
        self.assertEqual(1, code, "the advisory never changes the exit")
        section = text.split("OWNER FILE EDITS", 1)[1]
        for name in OWNER_TRIGGER_FILES:
            self.assertIn(f"[ADVISORY] {name} carries an outdated compaction-trigger line", section)
        for name in rg.ROOTS:
            self.assertIn(f"[ADVISORY] {name} is missing the project-filing guidance", section)
        self.assertEqual(1, section.count(rg.POINTER), "one note, named once")
        self.assertEqual(1, text.count("OWNER FILE EDITS"))
        code, text = self.diagnostic_text(studio, "--json")
        self.assertEqual({"schema": "x", "verdict": "FAIL", "exit": 1}, json.loads(text))

    def test_the_validator_fail_stays_as_it_is(self):
        """The machine FAIL and its C2 cause are untouched: the pointer to the note lives only in
        the diagnostic's human section."""
        studio = _trigger_studio(self.tmp, _owner_files(self.legacy))
        validate = _load("tropo_validate_owner_fail", TOOLS / "tropo-validate.py")
        found, _, defects = validate.check_compact_continue_trigger_copy(studio, customer_mode=True)
        owner_fails = [line for line in found if line.startswith("[FAIL] ") and rg.OWNER_FILE_CAUSE in line]
        self.assertEqual(5, len(owner_fails), found)
        self.assertGreaterEqual(defects, 5)
        for line in owner_fails:
            self.assertIn("an update never writes this file; add TRIGGER_LINE from "
                          "vault/tools/tropo-compact-continue.py to it", line)

    CURE = ("an update never writes this file; add TRIGGER_LINE from "
            "vault/tools/tropo-compact-continue.py to it")

    def test_an_owner_file_fail_asks_for_the_owner_s_yes_after_the_cure(self):
        """Vela's 3 of 30: agents that skipped Step 9 read the FAIL, whose cure is an edit
        instruction. The locked cure stays word for word; the consent sentence follows it."""
        files = _owner_files(self.legacy)
        files["CLAUDE.md"] = b"# no trigger here at all\n"  # a drifted file whose FAIL has no sentence
        studio = _trigger_studio(self.tmp, files)
        (studio / ".gemini" / "settings.json").unlink()  # a missing owner file: its FAIL too
        validate = _load("tropo_validate_owner_consent", TOOLS / "tropo-validate.py")
        found, _, _ = validate.check_compact_continue_trigger_copy(studio, customer_mode=True)
        owner_fails = [line for line in found if line.startswith("[FAIL] ") and rg.OWNER_FILE_CAUSE in line]
        self.assertEqual(5, len(owner_fails), found)
        consent = validate.OWNER_FILE_CONSENT
        for phrase in ("show the owner the exact edit", "the current sentence and the new sentence, in full",
                       "edit only after their yes to that preview", "an earlier yes does not count",
                       f'{rg.PLAYBOOK_REL}, section "{rg.ROOT_SECTION}"'):
            self.assertIn(phrase, consent)
        for line in owner_fails:
            with self.subTest(line=line[:40]):
                self.assertIn(self.CURE + consent, line, "the consent sentence follows the cure directly")
                self.assertEqual(1, line.count(consent))
                self.assertTrue(line.endswith(consent))

    def test_a_non_owner_fail_has_neither(self):
        """START-TROPO.md is shipped OS, which an update rewrites: its FAIL keeps its plain text."""
        files = _owner_files(self.cc.TRIGGER_LINE)
        files["START-TROPO.md"] = f"# START\n\n> {self.legacy}\n".encode("utf-8")
        studio = _trigger_studio(self.tmp, files)
        validate = _load("tropo_validate_non_owner", TOOLS / "tropo-validate.py")
        found, _, _ = validate.check_compact_continue_trigger_copy(studio, customer_mode=True)
        start = [line for line in found if line.startswith("[FAIL] START-TROPO.md ")]
        self.assertEqual(1, len(start), found)
        self.assertNotIn(self.CURE, start[0])
        self.assertNotIn("owner", start[0])

    def test_a_linked_owner_file_is_flagged_not_offered(self):
        """A .claude/settings.json pointing outside the Studio, and a linked CLAUDE.md, are each
        flagged once on a [LEFT ALONE] line and never offered as an edit of either kind."""
        files = _owner_files(self.legacy)
        outside = self.tmp / "elsewhere"
        outside.mkdir()
        for rel in (".claude/settings.json", "CLAUDE.md"):
            (outside / Path(rel).name).write_bytes(files.pop(rel))
        studio = _trigger_studio(self.tmp, files)
        (studio / ".claude").mkdir(exist_ok=True)
        os.symlink(outside / "settings.json", studio / ".claude" / "settings.json")
        os.symlink(outside / "CLAUDE.md", studio / "CLAUDE.md")
        before = {p: p.read_bytes() for p in outside.iterdir()}
        _, text = self.diagnostic_text(studio)
        section = text.split("OWNER FILE EDITS", 1)[1]
        for rel in (".claude/settings.json", "CLAUDE.md"):
            self.assertEqual(1, section.count(f"[LEFT ALONE] {rel} {rg.LINK_PROBLEM}"), section)
            self.assertNotIn(f"[ADVISORY] {rel} ", section)
        for rel in ("AGENTS.md", ".cursorrules", ".gemini/settings.json"):
            self.assertIn(f"[ADVISORY] {rel} carries an outdated compaction-trigger line", section)
        self.assertIn("Do not edit yet. In your next message SHOW the owner every edit above", section)
        self.assertIn("each block and sentence in full: never summarise it and never point to a file", section)
        self.assertIn("a yes to the update, to an offer, or to \"shall I show you?\" does not", section)
        self.assertEqual(before, {p: p.read_bytes() for p in outside.iterdir()})

    def test_a_linked_folder_counts_as_a_link(self):
        files = _owner_files(self.legacy)
        outside = self.tmp / "dot-gemini"
        outside.mkdir()
        (outside / "settings.json").write_bytes(files.pop(".gemini/settings.json"))
        studio = _trigger_studio(self.tmp, files)
        os.symlink(outside, studio / ".gemini")
        self.assertIn((".gemini/settings.json", rg.LINK_PROBLEM), self.named(studio))

    def test_a_file_an_update_writes_is_not_named(self):
        """START-TROPO.md is shipped OS: its drift is the check's own FAIL, never an owner edit."""
        files = _owner_files(self.cc.TRIGGER_LINE)
        files["START-TROPO.md"] = f"# START\n\n> {self.legacy}\n".encode("utf-8")
        studio = _trigger_studio(self.tmp, files)
        self.assertEqual([], self.named(studio))

    def test_a_fresh_studio_names_nothing(self):
        passage = rg.expected_passage(STUDIO)
        files = _owner_files(self.cc.TRIGGER_LINE)
        for name in rg.ROOTS:
            files[name] = instructed_edit(files[name], passage)
        studio = _trigger_studio(self.tmp, files)
        self.assertEqual([], self.named(studio))
        _, text = self.diagnostic_text(studio)
        self.assertNotIn("OWNER FILE EDITS", text)

    def test_the_repair_the_note_describes_clears_it_and_keeps_every_other_byte(self):
        passage = rg.expected_passage(STUDIO)
        for shape in ({"nl": "\n", "final": True}, {"nl": "\r\n", "final": True},
                      {"nl": "\n", "final": False}):
            with self.subTest(shape=shape):
                legacy = _owner_files(self.legacy, **shape)
                repaired = {rel: repair_trigger(data, self.printed) for rel, data in legacy.items()}
                for name in rg.ROOTS:
                    repaired[name] = instructed_edit(repaired[name], passage)
                nl = shape["nl"].encode()
                filing = nl + _block(passage, shape["nl"]).encode("utf-8") + nl + nl
                for rel, data in repaired.items():
                    undone = repair_trigger(data, self.legacy)
                    if rel in rg.ROOTS:
                        self.assertEqual(1, undone.count(filing), rel)
                        undone = undone.replace(filing, b"", 1)
                    self.assertEqual(legacy[rel], undone, f"{rel}: a byte outside the approved edits moved")
                    if rel.endswith(".json"):
                        json.loads(data.decode("utf-8"))
                studio = _trigger_studio(self.tmp / str(len(shape["nl"])) / str(shape["final"]), repaired)
                self.assertEqual([], self.named(studio))
                self.assertEqual([], rg.findings(studio))
                _, text = self.diagnostic_text(studio)
                self.assertNotIn("OWNER FILE EDITS", text)


class ExactOldSentencesOnly(_OwnerFixture):
    """Argus A227's data-loss hold: a trigger is offered only when the file carries exactly one
    sentence an earlier release shipped, matched whole; anything else is left alone and shown."""

    def left_alone(self, studio: Path, name: str, problem: str) -> str:
        before = (studio / name).read_bytes()
        self.assertIn((name, problem), self.named(studio))
        _, text = self.diagnostic_text(studio)
        section = text.split("OWNER FILE EDITS", 1)[1]
        self.assertIn(f"[LEFT ALONE] {name}: {problem}. It is not offered as an edit.", section)
        self.assertNotIn(f"[ADVISORY] {name} {problem}", section)
        self.assertNotIn(f"[ADVISORY] {name} carries", section)
        self.assertEqual(before, (studio / name).read_bytes())
        return section

    def test_a_customised_trigger_ending_in_settings_is_left_alone(self):
        """First case: the owner reworded the hook's sentence, and a later field of their own ends
        'before any other work.'. A match that ran on to that ending would replace the field."""
        settings = {"hooks": {"SessionStart": [{"matcher": "compact", "hooks": [
            {"type": "command", "command": "printf %s 'If this agent session was compacted or "
                                           "auto-compacted, re-read our team notes first.'"}]}]},
                    "ownerPreferences": {"style": "Check the board before any other work."}}
        files = _owner_files(self.legacy)
        files[".claude/settings.json"] = (json.dumps(settings, indent=2) + "\n").encode("utf-8")
        studio = _trigger_studio(self.tmp, files)
        self.left_alone(studio, ".claude/settings.json", rg.EDITED_TRIGGER)

    def test_a_markdown_trigger_followed_by_another_paragraph_is_left_alone(self):
        """Second case: an edited sentence, then an owner paragraph ending the same way."""
        files = _owner_files(self.legacy)
        files[".cursorrules"] = ("# rules\n\n> If this agent session was compacted or auto-compacted, "
                                 "ask the owner what to do.\n\nOur own rule: read the board before any "
                                 "other work.\n").encode("utf-8")
        studio = _trigger_studio(self.tmp, files)
        self.left_alone(studio, ".cursorrules", rg.EDITED_TRIGGER)

    def test_a_trigger_edited_near_its_end_is_left_alone(self):
        edited = self.legacy.replace("before any other work.", "before anything else.")
        files = _owner_files(self.legacy)
        files["AGENTS.md"] = (f"---\ntier: os\n---\n# A\n\n> {edited}\n\nOwner: finish the board "
                              f"before any other work.\n").encode("utf-8")
        studio = _trigger_studio(self.tmp, files)
        self.left_alone(studio, "AGENTS.md", rg.EDITED_TRIGGER)

    def test_a_repeated_old_sentence_is_left_alone(self):
        files = _owner_files(self.legacy)
        files[".cursorrules"] = f"> {self.legacy}\n\n> {self.legacy}\n".encode("utf-8")
        studio = _trigger_studio(self.tmp, files)
        self.left_alone(studio, ".cursorrules", rg.REPEATED_TRIGGER)

    def settings(self, hook_sentence: str, **extra) -> bytes:
        """A .claude/settings.json whose compact hook injects `hook_sentence`, plus owner fields."""
        payload = {"hooks": {"SessionStart": [
            {"matcher": "compact", "hooks": [{"type": "command", "command": f"printf %s '{hook_sentence}'"}]},
            {"matcher": "startup|resume|compact|clear", "hooks": [{"type": "command", "command": "true"}]}]},
            **extra}
        return (json.dumps(payload, indent=2) + "\n").encode("utf-8")

    def test_an_old_sentence_quoted_outside_a_customised_hook_is_left_alone(self):
        """Argus A227's re-gate case: the compact hook is customised, and a separate owner
        preference quotes the exact old sentence. Replacing that quote would change the owner's
        example, leave the hook as it was and clear the FAIL. The file is not offered."""
        files = _owner_files(self.legacy)
        files[".claude/settings.json"] = self.settings(
            "If this agent session was compacted or auto-compacted, read our team notes first.",
            ownerPreferences={"previousTrigger": self.legacy})
        studio = _trigger_studio(self.tmp, files)
        self.left_alone(studio, ".claude/settings.json", rg.EDITED_TRIGGER)

    def test_the_hook_sentence_with_a_quoted_copy_elsewhere_is_left_alone(self):
        files = _owner_files(self.legacy)
        files[".claude/settings.json"] = self.settings(self.legacy, ownerNotes={"was": self.legacy})
        studio = _trigger_studio(self.tmp, files)
        self.left_alone(studio, ".claude/settings.json", rg.QUOTED_ELSEWHERE)

    def test_the_hook_sentence_alone_is_offered(self):
        files = _owner_files(self.legacy)
        files[".claude/settings.json"] = self.settings(self.legacy, ownerNotes={"style": "terse"})
        studio = _trigger_studio(self.tmp, files)
        self.assertIn((".claude/settings.json", rg.OUTDATED_TRIGGER), self.named(studio))

    def test_a_gemini_hook_is_found_by_its_compress_matcher(self):
        studio = _trigger_studio(self.tmp, _owner_files(self.legacy))
        self.assertIn((".gemini/settings.json", rg.OUTDATED_TRIGGER), self.named(studio))

    def test_every_known_older_wording_is_offered_and_nothing_else(self):
        for old in rg.KNOWN_OLD_TRIGGERS:
            with self.subTest(old=old[:60]):
                studio = _trigger_studio(self.tmp / str(abs(hash(old))), _owner_files(old))
                self.assertEqual(sorted((n, rg.OUTDATED_TRIGGER) for n in OWNER_TRIGGER_FILES),
                                 sorted(self.named(studio)))
        self.assertNotIn(self.printed, rg.KNOWN_OLD_TRIGGERS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
