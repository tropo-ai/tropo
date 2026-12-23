#!/usr/bin/env python3
"""v1.107 slice 2 (task f015a2ba031c): one filing command reads the text of the files it just filed.

Before: a Word, PowerPoint, PDF, Excel or RTF file filed into a project with a decision list was `text-unreadable`
until someone ran a second command (`tropo-extract-text.py sync`), and nobody was told. Now `continue`, `bring` and a
drop found at activation read them once their outermost index lock is released (Argus A230, 4289 and 4290), through
the extractor's one cache writer, and the receipt says each source as it is after that.

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_read_after_filing_f015a2ba031c.py

THE FIXTURE is the check-at-filing suite's (`_Studio`: the project-inbox fixture, the `researcher` agent's home
`spring workshop`, a hand-built decision list with three accepted rows). Spotlight is not run: the routes run as the
real commands in their own processes, and a prelude replaces the extractor's `_mdimport` (the one the check reader and
the read after filing share) by `install_fake`, driven by the RAF_FAKE environment variable. One test, macOS only,
uses the real Spotlight on a real `.rtf` and `.docx`.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock
import zipfile

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

#: The text every faked read returns unless the file's rule says otherwise: long enough (over 40 characters) that the
#: extractor keeps it rather than trying its plain fallback reader.
DEFAULT_TEXT = "Text of {name}: the workshop moves to the Barn on 3 March."
#: What Spotlight returns for the labels-only workbook (the v1.106 walk): sheet names and labels, none of the figures.
SPOTLIGHT_SHEET = "Actuals Plan Revenue Cost Plan revenue Margin"


# ==================================================================================================================== #
# The fake reader, installed in the command's own process by the prelude                                               #
# ==================================================================================================================== #

def _log(event, **fields):
    path = os.environ.get("RAF_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(fields, event=event, at=time.time())) + "\n")


#: A second process: takes the Studio's index write lock, writes inside it, releases it, and says when.
PROBE = """import json, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from lib import index_surfaces
asked = time.time()
with index_surfaces.index_write_lock(Path(sys.argv[2]), timeout_seconds=60):
    got = time.time()
    (Path(sys.argv[3]).parent / 'probe-wrote-inside-the-lock').write_text('written')
released = time.time()
Path(sys.argv[3]).write_text(json.dumps({'asked': asked, 'got': got, 'released': released}))
"""


def install_fake():
    """Replace the shared extractor's Spotlight call by a fake. RAF_FAKE is {file name: rule}; a rule may say `text`
    (what to return), `raise` (raise that message), `replace` (rewrite the file with these bytes first: a file changed
    during its read), or `probe` (a path: start PROBE, and wait up to `wait` seconds for it to report)."""
    from lib import orient_stage_c
    module = orient_stage_c._extractor_module()
    rules = json.loads(os.environ.get("RAF_FAKE") or "{}")

    def fake(path):
        path = Path(path)
        rule = dict(rules.get("*", {}), **rules.get(path.name, {}))
        _log("start", name=path.name)
        try:
            if rule.get("probe"):
                subprocess.Popen([sys.executable, "-B", "-c", PROBE, str(TOOLS), os.environ["RAF_STUDIO"],
                                  rule["probe"]])
                deadline = time.time() + float(rule.get("wait", 20))
                while time.time() < deadline and not Path(rule["probe"]).is_file():
                    time.sleep(0.05)
            if rule.get("replace") is not None:
                path.write_bytes(rule["replace"].encode())
            if rule.get("raise"):
                raise RuntimeError(rule["raise"])
            return rule.get("text", DEFAULT_TEXT.format(name=path.name))
        finally:
            _log("end", name=path.name)
    module._mdimport = fake
    return module


PRELUDE = ("sys.path.insert(1, tool.rsplit('/', 1)[0])\n"
           "from tests.test_read_after_filing_f015a2ba031c import install_fake\n"
           "install_fake()\n")


# ==================================================================================================================== #
# The five files                                                                                                       #
# ==================================================================================================================== #

CT = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def xlsx_bytes(*, figures=True, saved=True):
    """The v1.106 walk's workbook (`make_inputs.py`): two sheets, labels as shared strings, and, with `figures`, the
    numbers (8100000, 6300000, a formula's 1800000, 9400000) only in cells. Without, a workbook of labels alone. With
    `saved=False`, its formula was never calculated (no saved result): slice 3's cell reader reads every other figure
    and still calls it incomplete."""
    strings = ["Revenue", "Cost", "Plan revenue", "Margin"]
    value = (lambda v: f"<v>{v}</v>") if figures else (lambda v: "")
    formula = '<c r="B3"><f>B1-B2</f><v>1800000</v></c>' if saved else '<c r="B3"><f>B1-B2</f></c>'
    sheet1 = (CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData>'
              f'<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1">{value(8100000)}</c></row>'
              f'<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2">{value(6300000)}</c></row>'
              f'<row r="3"><c r="A3" t="s"><v>3</v></c>'
              + (formula if figures else '<c r="B3" s="1"/>') + '</row>'
              '</sheetData></worksheet>')
    sheet2 = (CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData>'
              f'<row r="1"><c r="A1" t="s"><v>2</v></c><c r="B1">{value(9400000)}</c></row>'
              '</sheetData></worksheet>')
    shared = (CT + f'<sst xmlns="{NS_MAIN}" count="4" uniqueCount="4">'
              + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                                               'content-types"/>')
        # The workbook names its sheets through its relationships, as a real one does (slice 3 reads them that way).
        z.writestr("xl/workbook.xml", CT + f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_REL}"><sheets>'
                                           '<sheet name="Actuals" sheetId="1" r:id="rId1"/>'
                                           '<sheet name="Plan" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", CT + f'<Relationships xmlns="{NS_PKG}">'
                   f'<Relationship Id="rId1" Type="{NS_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
                   f'<Relationship Id="rId2" Type="{NS_REL}/worksheet" Target="worksheets/sheet2.xml"/>'
                   f'<Relationship Id="rId3" Type="{NS_REL}/sharedStrings" Target="sharedStrings.xml"/>'
                   '</Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", sheet1)
        z.writestr("xl/worksheets/sheet2.xml", sheet2)
        z.writestr("xl/sharedStrings.xml", shared)
    return buffer.getvalue()


def pptx_bytes(text="Quarterly review: revenue and plan"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("ppt/slides/slide1.xml", '<p:sld xmlns:a="a" xmlns:p="p"><a:t>' + text + "</a:t></p:sld>")
    return buffer.getvalue()


def docx_bytes(text="Board packet: revenue was 8,100,000; costs fell."):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>" + text
                   + "</w:t></w:r></w:p></w:body></w:document>")
    return buffer.getvalue()


#: Invented files, one per type. The PDF and RTF bytes are only what such files start with: the fake reads none.
FIVE = {
    "packet.docx": docx_bytes(),
    "deck.pptx": pptx_bytes(),
    "brief.pdf": b"%PDF-1.4\n% an invented board brief\n",
    "notes.rtf": b"{\\rtf1\\ansi Invented notes: the workshop moves to the Barn.\\par}",
    # Slice 3 reads a workbook's cells, so the incomplete workbook here is one whose formula was never calculated: every
    # other figure is read, and it is still only part of the file (slice 3's suite files the calculated one, ready).
    "sheet.xlsx": xlsx_bytes(figures=True, saved=False),
}
#: Why that workbook is incomplete, as the cell reader says it.
UNSAVED = "1 formula has no saved result (first: Actuals!3 cell B3)"
#: The same, with a workbook of labels alone (complete: nothing in it is left unread).
FIVE_COMPLETE = dict(FIVE, **{"sheet.xlsx": xlsx_bytes(figures=False)})
#: The fake's answers: the workbook as Spotlight reads it; every other file its default text. Since slice 3 Spotlight
#: is asked about a workbook only when it cannot be opened as one.
READS = {"sheet.xlsx": {"text": SPOTLIGHT_SHEET}}
#: The files of FIVE the fake (Spotlight) is asked about: all but the workbook, which the cell reader reads.
SPOTLIGHT_READ = sorted(name for name in FIVE if not name.endswith(".xlsx"))


# ==================================================================================================================== #
# The fixture                                                                                                          #
# ==================================================================================================================== #

from tests import test_check_at_filing_f01588146fda as base  # noqa: E402
from tests import test_project_bring_f015aed07f0d as bring_tests  # noqa: E402

PROJECT, ACTOR, INBOX, HOME = base.PROJECT, base.ACTOR, base.INBOX, base.HOME
CHECK_PREFIX, MORE_PREFIX = base.CHECK_PREFIX, base.MORE_PREFIX
SUMMARY = "  Read after filing:"
RETRY = "python3 vault/tools/tropo-extract-text.py sync"


def extractor():
    from lib import orient_stage_c
    return orient_stage_c._extractor_module()


class _ReadStudio(base._Studio):
    """The check-at-filing Studio with three decisions in force (none, and no list, when DECISIONS is False), and the
    routes run with the fake reader."""

    DECISIONS = True

    def setUp(self):
        super().setUp()
        if self.DECISIONS:
            self.name_list(base.accepted(3))
        self.scratch = Path(tempfile.mkdtemp(prefix="raf-"))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.log = self.scratch / "reads.jsonl"

    def fake_env(self, rules=None):
        return {"RAF_FAKE": json.dumps(dict(READS, **(rules or {}))), "RAF_LOG": str(self.log),
                "RAF_STUDIO": str(self.root)}

    def reads(self):
        """The names the fake reader was asked to read, in order (one `start` each)."""
        if not self.log.is_file():
            return []
        return [json.loads(line)["name"] for line in self.log.read_text().splitlines()
                if json.loads(line)["event"] == "start"]

    def plant_all(self, folder, files):
        for name, data in files.items():
            self.plant(f"{folder}/{name}", data)
        return [f"{folder}/{name}" for name in files]

    # -- the three routes, each its real command in its own process ---------------------------------------------- #

    def run_continue(self, rules=None, *, code=0):
        done = bring_tests.cli(self.root, "continue", PROJECT, actor=ACTOR, prelude=PRELUDE,
                               env=self.fake_env(rules), timeout=600)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout

    def run_bring(self, *relatives, rules=None, json_out=False):
        args = [item for relative in relatives for item in ("--named", relative)]
        done = bring_tests.cli(self.root, "bring", PROJECT, *args, *(["--json"] if json_out else []), actor=ACTOR,
                               prelude=PRELUDE, env=self.fake_env(rules), timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def run_activation(self, generation, rules=None):
        command = [sys.executable, "-B", "-c", bring_tests.WRAP.format(prelude=PRELUDE),
                   str(TOOLS / "tropo-boot-run.py"), "--studio", str(self.root), "open", "--agent", ACTOR,
                   "--generation", generation]
        done = subprocess.run(command, cwd=self.root, capture_output=True, text=True, timeout=600,
                              env=dict(self.env(), PYTHONDONTWRITEBYTECODE="1", **self.fake_env(rules)))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def route(self, name, files, rules=None, generation="R1"):
        """File `files` ({name: bytes}) by route `name`; returns (receipt, {name: uid})."""
        if name == "bring":
            relatives = self.plant_all("fair-notes", files)
            out = self.run_bring(*relatives, rules=rules)
        else:
            self.plant_all(INBOX, files)
            out = self.run_continue(rules) if name == "continue" else self.run_activation(generation, rules)
        return out, {file: self.uid_at(f"{INBOX}/{file}") for file in files}

    # -- reading ------------------------------------------------------------------------------------------------- #

    def state(self, uid):
        both = self.both(uid)
        self.assertEqual(both[0], both[1], f"the two files of {uid}'s pair disagree")
        return both[0]

    def line_of(self, receipt, uid):
        mine = [line for line in self.check_lines(receipt) if f" {uid} " in line]
        self.assertEqual(len(mine), 1, receipt)
        return mine[0]

    def summary(self, receipt):
        lines = [line for line in receipt.splitlines() if line.startswith(SUMMARY)]
        self.assertEqual(len(lines), 1, receipt)
        return lines[0]

    def assert_ready(self, receipt, uid):
        self.assertEqual(self.state(uid), "unchecked", receipt)
        self.assertEqual(self.line_of(receipt, uid), base.check_line(uid), receipt)

    def cache(self, uid):
        return extractor().cache_read(self.root, uid)

    def sync(self, *flags, rules=None):
        """`tropo-extract-text.py sync` in this process, with the fake reader (its source paths are the Studio's)."""
        module = extractor()
        args = SimpleNamespace(mount=None, force="--force" in flags, replace_legacy="--replace-legacy" in flags,
                               dry_run=False, verbose=False, executive="talos")
        rules = dict(READS, **(rules or {}))
        out, here = io.StringIO(), os.getcwd()
        try:
            os.chdir(self.root)
            with mock.patch.object(module, "_mdimport",
                                   lambda path: rules.get(Path(path).name, {}).get(
                                       "text", DEFAULT_TEXT.format(name=Path(path).name))), \
                    contextlib.redirect_stdout(out):
                module.cmd_sync(args, self.root)
        finally:
            os.chdir(here)
        return out.getvalue()


for _name in [n for n in dir(base._Studio) if n.startswith("test_")]:
    setattr(_ReadStudio, _name, None)


# ==================================================================================================================== #
# One command leaves them ready, by every route                                                                         #
# ==================================================================================================================== #

class OneCommandReadsWhatItFiled(_ReadStudio):
    """Five files in, one command: the readable ones are `unchecked` and named so in the printed receipt; the
    workbook whose formula was never calculated is named incomplete, with its reason, and stays `text-unreadable`."""

    def check_five(self, route):
        receipt, uids = self.route(route, FIVE)
        for name in ("packet.docx", "deck.pptx", "brief.pdf", "notes.rtf"):
            self.assert_ready(receipt, uids[name])
        sheet = uids["sheet.xlsx"]
        self.assertEqual(self.state(sheet), "text-unreadable", receipt)
        line = self.line_of(receipt, sheet)
        self.assertIn(f"sheet.xlsx is incomplete: {UNSAVED}", line)
        self.assertIn("it is not ready to check", line)
        said = self.summary(receipt)
        self.assertIn("5 files in ", said)
        self.assertIn("4 ready to check", said)
        self.assertIn("1 incomplete (sheet.xlsx)", said)
        self.assertRegex(said, r"in \d+\.\ds")
        self.assertEqual(sorted(self.reads()), SPOTLIGHT_READ, "each file is read once (a workbook by its cells)")
        return receipt, uids

    def test_continue(self):
        self.check_five("continue")

    def test_bring_by_name(self):
        self.check_five("bring")

    def test_activation(self):
        self.check_five("activation")

    def test_bring_json_receipt_names_each_outcome(self):
        relatives = self.plant_all("fair-notes", FIVE)
        data = json.loads(self.run_bring(*relatives, json_out=True))
        outcomes = {item["file"]: item["outcome"] for item in data["read_after_filing"]}
        self.assertEqual(outcomes, {"packet.docx": "ready", "deck.pptx": "ready", "brief.pdf": "ready",
                                    "notes.rtf": "ready", "sheet.xlsx": "incomplete"})
        self.assertTrue(any(line.startswith(SUMMARY) for line in data["checks"]), data["checks"])

    def test_the_board_bring_renders_shows_the_states_after_the_read(self):
        """A bring renders the board under its batch's lock, before the read: it renders it again after the read."""
        base.install_tools(self)  # the board's whole-source rule reads the Studio's own indexer, as a real Studio has
        _receipt, uids = self.route("bring", {"packet.docx": docx_bytes(), "sheet.xlsx": FIVE["sheet.xlsx"]})
        board = (self.root / HOME / "spring workshop-board.md").read_text().splitlines()
        self.assertTrue(any(uids["packet.docx"] in line and "not yet checked" in line for line in board),
                        "\n".join(board))
        self.assertTrue(any(uids["sheet.xlsx"] in line and "sheet.xlsx is incomplete" in line for line in board),
                        "\n".join(board))

    def test_the_board_and_the_worksheet_name_the_workbook_incomplete(self):
        _receipt, uids = self.route("continue", FIVE)
        sheet = uids["sheet.xlsx"]
        mine = [line for line in self.board(*uids.values()) if sheet in line]
        self.assertEqual(len(mine), 1)
        self.assertIn(f"text-unreadable: sheet.xlsx is incomplete: {UNSAVED}", mine[0])
        code, text = self.worksheet("--source", sheet)
        self.assertNotEqual(code, 0, text)
        self.assertIn(f"sheet.xlsx is incomplete: {UNSAVED}", text)
        self.assertNotIn(f"checked --source {sheet}", text)
        _code, listing = self.worksheet("--unchecked")
        self.assertIn(f"{sheet}  text-unreadable  sheet.xlsx  sheet.xlsx is incomplete", listing)


class NoDecisionList(_ReadStudio):
    """Argus A230, 4297: a project that names no decision list sets no decision state, and none is invented; the files
    it files are still read once, and their text cached (for search, and for a check once a list exists)."""

    DECISIONS = False

    def check_no_list(self, route):
        receipt, uids = self.route(route, FIVE)
        for name, uid in uids.items():
            self.assertEqual(self.both(uid), ("<absent>", "<absent>"), f"{name}: a state was invented\n{receipt}")
        for name in ("packet.docx", "deck.pptx", "brief.pdf", "notes.rtf"):
            record = self.cache(uids[name])
            self.assertEqual(record["status"], "ok", name)
            self.assertEqual(record["text"], DEFAULT_TEXT.format(name=name))
        self.assertEqual(self.cache(uids["sheet.xlsx"])["status"], "incomplete")
        self.assertEqual(sorted(self.reads()), SPOTLIGHT_READ)
        said = self.summary(receipt)
        self.assertIn("4 read, no check due (no decision list)", said)
        self.assertIn("1 incomplete (sheet.xlsx)", said)
        self.assertEqual([line for line in self.check_lines(receipt) if " is unchecked" in line
                          or " is text-unreadable" in line], [], receipt)
        self.assertTrue(any("names no decision list" in line for line in self.check_lines(receipt)), receipt)

    def test_continue(self):
        self.check_no_list("continue")

    def test_bring_by_name(self):
        self.check_no_list("bring")

    def test_activation(self):
        self.check_no_list("activation")


class MixedSuccess(_ReadStudio):
    """An extractor that raises for one file leaves exactly that one `text-unreadable`, with the retry, and the other
    four ready (the workbook here is labels alone: complete, so ready)."""

    RULES = {"brief.pdf": {"raise": "the importer stopped"}}

    def check_mixed(self, route):
        receipt, uids = self.route(route, FIVE_COMPLETE, self.RULES)
        for name in ("packet.docx", "deck.pptx", "notes.rtf", "sheet.xlsx"):
            self.assert_ready(receipt, uids[name])
        brief = uids["brief.pdf"]
        self.assertEqual(self.state(brief), "text-unreadable", receipt)
        line = self.line_of(receipt, brief)
        self.assertIn("brief.pdf could not be read after filing (RuntimeError: the importer stopped)", line)
        self.assertIn("it stays filed", line)
        self.assertIn(RETRY, line)
        self.assertIn(base.check_command(brief), line)
        self.assertIn("1 failed (brief.pdf)", self.summary(receipt))
        self.assertIsNone(self.cache(brief), "a failed read wrote a cache record")
        return receipt, uids

    def test_continue(self):
        self.check_mixed("continue")

    def test_bring_by_name(self):
        self.check_mixed("bring")

    def test_activation(self):
        self.check_mixed("activation")

    def test_a_later_sync_and_the_listing_move_it_and_a_second_continue_reads_nothing_again(self):
        _receipt, uids = self.check_mixed("continue")
        brief = uids["brief.pdf"]
        self.log.unlink()
        again = self.run_continue()
        self.assertEqual(self.reads(), [], "a second continue read files already read: " + again)
        self.assertEqual(self.state(brief), "text-unreadable")
        # The retry the receipt names: sync (now the reader answers), then the listing or the worksheet.
        self.sync()
        _code, listing = self.worksheet("--unchecked")
        self.assertEqual(self.state(brief), "unchecked", listing)
        for uid in uids.values():
            self.assertEqual(self.state(uid), "unchecked")

# ==================================================================================================================== #
# The read runs with no index lock held                                                                                #
# ==================================================================================================================== #

class ExtractionRunsUnlocked(_ReadStudio):
    """The fake read starts a second process that takes the Studio's index write lock, writes inside it and releases
    it, and waits for it. If the read ran under the lock, the second process would get the lock only after the read
    ended: its `got` would come after the read's end."""

    def check_unlocked(self, route):
        probe = self.scratch / "probe.json"
        receipt, uids = self.route(route, {"packet.docx": docx_bytes()},
                                   {"packet.docx": {"probe": str(probe), "wait": 12}})
        events = [json.loads(line) for line in self.log.read_text().splitlines()]
        start = next(e["at"] for e in events if e["event"] == "start")
        end = next(e["at"] for e in events if e["event"] == "end")
        self.assertTrue(probe.is_file(), "the second process never got the lock")
        seen = json.loads(probe.read_text())
        self.assertGreater(seen["got"], start)
        self.assertLess(seen["got"], end, f"the lock was held during the read: got {seen['got'] - start:.2f}s after "
                                          f"the read began, which ended at {end - start:.2f}s")
        self.assertTrue((self.scratch / "probe-wrote-inside-the-lock").is_file())
        self.assert_ready(receipt, uids["packet.docx"])

    def test_continue(self):
        self.check_unlocked("continue")

    def test_bring_by_name(self):
        self.check_unlocked("bring")

    def test_activation(self):
        self.check_unlocked("activation")

    def test_the_helper_refuses_to_read_under_the_lock(self):
        from lib import index_surfaces, read_after_filing
        with index_surfaces.index_write_lock(self.root):
            with self.assertRaises(read_after_filing.LockHeld):
                read_after_filing.read(self.root, [("aaaa0000ffff", self.root / "x.docx")], ACTOR, ACTOR)


class TheLockGuardFailsClosed(_ReadStudio):
    """Independent read 2, finding 8: a guard that cannot tell whether the lock is held must not say it is not."""

    def test_when_the_lock_bookkeeping_is_gone_the_read_refuses_instead_of_going_ahead(self):
        from lib import index_surfaces, read_after_filing
        saved = index_surfaces._LOCK_LOCAL
        self.addCleanup(setattr, index_surfaces, "_LOCK_LOCAL", saved)
        del index_surfaces._LOCK_LOCAL
        with self.assertRaises(RuntimeError) as raised:
            read_after_filing.holds_index_lock(self.root)
        self.assertNotIsInstance(raised.exception, read_after_filing.LockHeld)
        with self.assertRaises(RuntimeError):
            read_after_filing.read(self.root, [("aaaa0000ffff", self.root / "x.docx")], ACTOR, ACTOR)

    def test_control_with_the_bookkeeping_present_an_unheld_lock_is_not_held(self):
        from lib import index_surfaces, read_after_filing
        self.assertFalse(read_after_filing.holds_index_lock(self.root))
        with index_surfaces.index_write_lock(self.root):
            self.assertTrue(read_after_filing.holds_index_lock(self.root))
        self.assertFalse(read_after_filing.holds_index_lock(self.root))


class WhatTheReceiptSaysWhenAFileCannotBeRead(_ReadStudio):
    """Independent read 2, findings 4, 5 and 7: each line says what is true, and the board follows the read."""

    def test_a_file_that_is_not_an_office_document_does_not_promise_sync_will_read_it(self):
        receipt, uids = self.route("continue", {"bad.xlsx": b"this is not a zip file at all"},
                                   {"bad.xlsx": {"text": None}})
        line = self.line_of(receipt, uids["bad.xlsx"])
        self.assertIn("bad.xlsx", line)
        self.assertNotIn("extracts its text it can be checked", line)
        self.assertIn("found no text in it", line)

    def test_an_empty_reading_says_why_the_reader_did_not_answer_and_how_to_try_again_only_where_it_can(self):
        """D6: Spotlight timed out and the plain reader found nothing: not 'no text was found' alone."""
        from lib import read_after_filing
        module = extractor()
        with mock.patch("shutil.which", lambda name: "/usr/bin/mdimport"):
            said = read_after_filing._unread_detail(module, "empty", {})
        self.assertIn(module.unread_why(), said)
        self.assertIn("found no text in it", said)
        self.assertIn("tropo-extract-text.py sync", said)
        with mock.patch("shutil.which", lambda name: None):
            said = read_after_filing._unread_detail(module, "empty", {})
        self.assertIn("no text was found", said)
        self.assertNotIn("tropo-extract-text.py sync", said)

    def test_the_budget_line_promises_sync_only_where_sync_can_read_the_file(self):
        from lib import read_after_filing
        pdf = self.scratch / "brief.pdf"
        docx = self.scratch / "packet.docx"
        for path in (pdf, docx):
            path.write_bytes(b"x")
        pairs = [("aaaa0000cafe", pdf), ("aaaa0000beef", docx)]
        with mock.patch.object(read_after_filing, "BUDGET_SECONDS", -1), mock.patch("shutil.which", lambda n: None):
            done = read_after_filing.read(self.root, pairs, ACTOR, ACTOR)
        self.assertIn("a Mac reads it", done[0].detail)
        self.assertNotIn("sync", done[0].detail)
        self.assertIn("tropo-extract-text.py sync", done[1].detail)

    def test_a_reader_that_did_not_answer_is_named_as_the_reason(self):
        receipt, uids = self.route("continue", {"brief.pdf": FIVE["brief.pdf"]}, {"brief.pdf": {"text": None}})
        line = self.line_of(receipt, uids["brief.pdf"])
        self.assertIn(extractor().unread_why(), line)

    def test_a_source_that_was_not_read_because_it_moved_says_so_and_not_text_unreadable(self):
        from lib import project_check, read_after_filing
        item = SimpleNamespace(uid="aaaa0000cafe", path=Path("fair-notes/packet.docx"),
                               filing=SimpleNamespace(project=PROJECT, actor=ACTOR, unreadable_text=None))
        done = read_after_filing.Read("aaaa0000cafe", item.path, read_after_filing.GONE,
                                      "it is unchecked now, not text-unreadable")
        line = read_after_filing._line_for(item, done, self.root)
        self.assertIsNotNone(line, "the birth line (text-unreadable) would be left standing")
        self.assertIn("aaaa0000cafe was not read after filing", line)
        self.assertIn("it is unchecked now", line)
        self.assertNotIn("is text-unreadable", line)

    def test_the_board_is_rendered_again_after_a_read_that_left_a_source_incomplete(self):
        base.install_tools(self)
        _receipt, uids = self.route("bring", {"sheet.xlsx": FIVE["sheet.xlsx"]})
        board = (self.root / HOME / "spring workshop-board.md").read_text().splitlines()
        self.assertTrue(any(uids["sheet.xlsx"] in line and "sheet.xlsx is incomplete" in line for line in board),
                        "\n".join(board))


# ==================================================================================================================== #
# Revalidation before publishing                                                                                       #
# ==================================================================================================================== #

class ChangedOrClosedDuringTheRead(_ReadStudio):
    def filed_unread(self, name="packet.docx"):
        """A Word file filed whose read failed (so it is `text-unreadable` with no cache record), then a PRIOR cache
        record planted for it, as an earlier version of the file left it: (uid, path, the prior record's bytes)."""
        self.plant(f"{INBOX}/{name}", docx_bytes())
        self.run_activation("R1", {name: {"raise": "not now"}})
        uid = self.uid_at(f"{INBOX}/{name}")
        path = self.root / INBOX / name
        self.assertEqual(self.state(uid), "text-unreadable")
        self.assertIsNone(self.cache(uid))
        module = extractor()
        module.cache_write(self.root, uid, module.cache_record(uid, "0" * 64, path, "ok", "An earlier version's text, "
                                                              "long enough to be kept as it is.", "someone"))
        cache = self.root / ".tropo-studio/extract-cache" / f"{uid}.json"
        return uid, path, cache.read_bytes()

    def test_a_change_during_the_read_leaves_the_prior_cache_record_untouched(self):
        """Argus A230, 4297: the text is staged and checked BEFORE it is published, not only before the state moves."""
        from lib import read_after_filing
        uid, path, prior = self.filed_unread()

        def changing(_path):
            path.write_bytes(docx_bytes("Another version written while the first was being read."))
            return DEFAULT_TEXT.format(name=path.name)
        with mock.patch.object(extractor(), "_mdimport", changing):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["changed"], done)
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior,
                         "the text read from the old bytes was published")
        self.assertEqual(self.state(uid), "text-unreadable")

    def test_lost_visibility_during_the_read_leaves_the_prior_cache_record_untouched(self):
        from lib import pair_move, read_after_filing
        uid, path, prior = self.filed_unread()
        real, lost = pair_move.visible, {"now": False}

        def visible(studio, actor, pairs):
            return set() if lost["now"] else real(studio, actor, pairs)

        def reading(_path):
            lost["now"] = True  # the actor's access is withdrawn while the file is being read
            return DEFAULT_TEXT.format(name=path.name)
        with mock.patch.object(pair_move, "visible", visible), mock.patch.object(extractor(), "_mdimport", reading):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([(d.outcome, d.detail) for d in done], [("gone", "the actor may not see it now")])
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior,
                         "text was published for an actor who may no longer see the file")
        self.assertEqual(self.state(uid), "text-unreadable")

    def test_a_file_replaced_by_a_link_is_never_read_and_the_prior_record_stays(self):
        """Independent read 2, finding 3: a link standing where the file was filed must never have its target's text
        cached under the source's uid (the target may be anything the person can read)."""
        from lib import read_after_filing
        uid, path, prior = self.filed_unread()
        outside = self.scratch / "outside.docx"
        outside.write_bytes(docx_bytes("Private text from a file outside the Studio, long enough to count."))
        path.unlink()
        path.symlink_to(outside)
        asked = []
        with mock.patch.object(extractor(), "_mdimport", lambda p: asked.append(p) or DEFAULT_TEXT.format(name="x")):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["unread"], done)
        self.assertIn("not a plain file", done[0].detail)
        self.assertEqual(asked, [], "the link's target was read")
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)
        self.assertEqual(self.state(uid), "text-unreadable")

    def test_a_change_during_the_read_is_caught_even_when_the_pair_was_refreshed_to_the_new_bytes(self):
        """The pair's recorded hash and the bytes now agree (an activation refreshed the pair while the read ran), so
        only the comparison with the bytes the read BEGAN on can see that the text read is from the old bytes."""
        from lib import governed_path, import_pair, read_after_filing
        uid, path, prior = self.filed_unread()
        entry = Path(governed_path.resolve_governed_path(uid, self.root))

        def changing(_path):
            data = docx_bytes("Another version written while the first was being read, and its pair refreshed.")
            path.write_bytes(data)
            import_pair.patch_location(entry, {"content_sha256": hashlib.sha256(data).hexdigest()})
            return DEFAULT_TEXT.format(name=path.name)
        with mock.patch.object(extractor(), "_mdimport", changing):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["changed"], done)
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)

    def test_a_pair_that_now_records_other_bytes_is_not_published_to_even_when_the_file_did_not_change(self):
        """Only the comparison with what the pair records NOW sees this: the file is the file the read began on, a plain
        file, and it was the filed bytes when the read began; the pair was refreshed to other bytes during the read."""
        from lib import governed_path, import_pair, read_after_filing
        uid, path, prior = self.filed_unread()
        entry = Path(governed_path.resolve_governed_path(uid, self.root))

        def refreshing(_path):
            import_pair.patch_location(entry, {"content_sha256": "f" * 64})
            return DEFAULT_TEXT.format(name=path.name)
        with mock.patch.object(extractor(), "_mdimport", refreshing):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["changed"], done)
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)

    def test_a_link_swapped_in_during_the_read_is_not_published_even_with_the_same_bytes(self):
        from lib import read_after_filing
        uid, path, prior = self.filed_unread()

        def swapping(_path):
            copy = self.scratch / "same-bytes.docx"
            copy.write_bytes(path.read_bytes())
            path.unlink()
            path.symlink_to(copy)
            return DEFAULT_TEXT.format(name=path.name)
        with mock.patch.object(extractor(), "_mdimport", swapping):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["changed"], done)
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)
        self.assertEqual(self.state(uid), "text-unreadable")

    def test_a_file_saved_over_after_it_was_filed_is_not_read_as_what_was_filed(self):
        """The bytes now are not the bytes the pair recorded when it was filed: a read of them (start hash equal to end
        hash) must still not be published as that source's text."""
        from lib import read_after_filing
        uid, path, prior = self.filed_unread()
        path.write_bytes(docx_bytes("A different file saved over it after it was filed, so not what was filed."))
        asked = []
        with mock.patch.object(extractor(), "_mdimport", lambda p: asked.append(p) or DEFAULT_TEXT.format(name="x")):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["changed"], done)
        self.assertEqual(asked, [], "bytes that are not the filed bytes were handed to the reader")
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)
        self.assertEqual(self.state(uid), "text-unreadable")

    def hung_after(self, seconds=8):
        def handler(_signal, _frame):
            raise AssertionError(f"the read was still blocked after {seconds} s")
        signal.signal(signal.SIGALRM, handler)
        signal.alarm(seconds)
        self.addCleanup(signal.alarm, 0)

    def test_a_named_pipe_swapped_in_during_the_read_does_not_hang_it(self):
        """Independent read 3, D3: opening a FIFO to hash it blocks forever."""
        from lib import read_after_filing
        uid, path, prior = self.filed_unread()

        def swapping(_path):
            path.unlink()
            os.mkfifo(path)
            return DEFAULT_TEXT.format(name=path.name)
        self.hung_after()
        with mock.patch.object(extractor(), "_mdimport", swapping):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertIn(done[0].outcome, ("changed", "unread"), done)
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)

    def test_a_link_to_a_named_pipe_swapped_in_during_the_read_does_not_hang_it(self):
        from lib import read_after_filing
        uid, path, prior = self.filed_unread()
        pipe = self.scratch / "pipe"
        os.mkfifo(pipe)

        def swapping(_path):
            path.unlink()
            path.symlink_to(pipe)
            return DEFAULT_TEXT.format(name=path.name)
        self.hung_after()
        with mock.patch.object(extractor(), "_mdimport", swapping):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertIn(done[0].outcome, ("changed", "unread"), done)
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)

    def test_a_workbook_swapped_for_a_named_pipe_during_the_read_does_not_hang_it(self):
        """The workbook's bytes are read again to see whether its cells hold values: through the same guard."""
        from lib import read_after_filing
        uid, path, prior = self.filed_unread("w.xlsx")

        def swapping(_path):
            path.unlink()
            os.mkfifo(path)
            return DEFAULT_TEXT.format(name=path.name)
        self.hung_after()
        with mock.patch.object(extractor(), "_mdimport", swapping):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertIn(done[0].outcome, ("changed", "unread"), done)
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)

    def test_the_extractor_hashes_and_reads_only_regular_files(self):
        """A device never ends and a pipe never answers: neither is a file whose bytes can be taken."""
        module = extractor()
        self.hung_after()
        self.assertIsNone(module.sha256_of(Path("/dev/zero")))
        self.assertIsNone(module._read_regular(Path("/dev/zero")))
        pipe = self.scratch / "pipe"
        os.mkfifo(pipe)
        self.assertIsNone(module.sha256_of(pipe))
        self.assertIsNone(module._read_regular(pipe))
        plain = self.scratch / "plain.bin"
        plain.write_bytes(b"abc")
        link = self.scratch / "link.bin"
        link.symlink_to(plain)
        self.assertEqual(module.sha256_of(link), hashlib.sha256(b"abc").hexdigest(), "a link to a file is followed")
        self.assertEqual(module._read_regular(plain), b"abc")

    def test_a_pipe_that_looks_like_a_file_is_still_not_opened_for_good(self):
        """The look (`stat`) and the open are two guards. With the look lying (a swap between them), the open must
        not block (non-blocking) and must not take a pipe's nothing as a file's bytes (`fstat`): each alone is caught."""
        module = extractor()
        pipe = self.scratch / "pipe2"
        os.mkfifo(pipe)
        real = os.stat

        def lying(target, *args, **kwargs):
            st = real(target, *args, **kwargs)
            if str(target) == str(pipe):
                return SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_size=0, st_flags=0)
            return st
        self.hung_after()
        with mock.patch.object(os, "stat", lying):
            self.assertIsNone(module.sha256_of(pipe))
            self.assertIsNone(module._read_regular(pipe))

    def test_a_device_that_looks_like_a_file_is_not_read_without_end(self):
        module = extractor()
        real = os.stat

        def lying(target, *args, **kwargs):
            st = real(target, *args, **kwargs)
            if str(target) == "/dev/zero":
                return SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_size=0, st_flags=0)
            return st
        self.hung_after()
        with mock.patch.object(os, "stat", lying):
            self.assertIsNone(module.sha256_of(Path("/dev/zero")))

    def test_a_file_removed_during_the_read_is_said_gone_not_changed(self):
        """D6: it is not there, and `sync` will not read it; the line must not promise it will."""
        from lib import read_after_filing
        uid, path, prior = self.filed_unread()

        def removing(_path):
            path.unlink()
            return DEFAULT_TEXT.format(name=path.name)
        with mock.patch.object(extractor(), "_mdimport", removing):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["gone"], done)
        self.assertIn("not there", done[0].detail)
        self.assertEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)

    def test_control_with_nothing_changed_the_prior_record_is_replaced_and_the_source_is_ready(self):
        from lib import read_after_filing
        uid, path, prior = self.filed_unread()
        with mock.patch.object(extractor(), "_mdimport", lambda _p: DEFAULT_TEXT.format(name=path.name)):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["ready"], done)
        self.assertNotEqual((self.root / ".tropo-studio/extract-cache" / f"{uid}.json").read_bytes(), prior)
        self.assertEqual(self.state(uid), "unchecked")

    def test_a_file_changed_during_its_read_is_not_promoted_and_is_said_changed(self):
        receipt, uids = self.route("continue", {"packet.docx": docx_bytes()},
                                   {"packet.docx": {"replace": "a different file now"}})
        uid = uids["packet.docx"]
        self.assertEqual(self.state(uid), "text-unreadable", receipt)
        line = self.line_of(receipt, uid)
        self.assertIn("packet.docx changed while its text was being read", line)
        self.assertIn(RETRY, line)
        self.assertIn("1 changed while read (packet.docx)", self.summary(receipt))
        self.assertIsNone(self.cache(uid), "the text read from the old bytes was published")

    def test_a_checked_decision_is_never_replaced_by_a_later_read(self):
        """A source closed (checked) while its text is being read is left checked: the read publishes nothing."""
        from lib import read_after_filing
        self.plant(INBOX + "/notes.md", "# Notes\n\nThe workshop moves to the Barn.\n")
        self.plant(INBOX + "/closure.docx", docx_bytes(""))
        self.run_activation("R1", {"closure.docx": {"text": ""}})  # filing's own read finds no text in it
        uid = self.uid_at(INBOX + "/closure.docx")
        path = self.root / INBOX / "closure.docx"
        self.assertEqual(self.state(uid), "text-unreadable")
        module = extractor()
        (self.root / ".tropo-studio/extract-cache" / f"{uid}.json").unlink()  # so this read reads it again
        text = "The Old Mill is closed for repairs in March; the workshop moves to the Barn."

        def closing_meanwhile(_path):
            # Someone else reads it and closes its check while this read is still running.
            module.cache_write(self.root, uid, module.cache_record(
                uid, module.sha256_of(path), path, "ok", text, "someone"))
            self.pc().refresh_unreadable(self.root, [uid])
            self.close(uid)
            return text
        with mock.patch.object(module, "_mdimport", closing_meanwhile):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["gone"], done)
        self.assertIn("checked now", done[0].detail)
        self.assertEqual(self.state(uid), "checked")
        # And a read of a source already checked does not even try.
        with mock.patch.object(module, "_mdimport", side_effect=AssertionError("read a checked source")):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual(self.state(uid), "checked")
        self.assertEqual(done[0].outcome, "gone")


# ==================================================================================================================== #
# A preview moves nothing and reads nothing                                                                            #
# ==================================================================================================================== #

class PreviewReadsNothing(_ReadStudio):
    def test_bring_inferred_extracts_nothing_and_writes_no_cache_record(self):
        relatives = self.plant_all("fair-notes", FIVE)
        args = [item for relative in relatives for item in ("--inferred", relative)]
        done = bring_tests.cli(self.root, "bring", PROJECT, *args, "--json", actor=ACTOR, prelude=PRELUDE,
                               env=self.fake_env(), timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        receipt = json.loads(done.stdout)
        self.assertTrue(receipt.get("token"), receipt)
        self.assertEqual(self.reads(), [], "a preview read a file")
        cache = self.root / ".tropo-studio/extract-cache"
        self.assertEqual(sorted(cache.glob("*.json")) if cache.is_dir() else [], [], "a preview wrote the cache")
        self.assertNotIn("read_after_filing", receipt)
        for relative in relatives:
            self.assertTrue((self.root / relative).is_file(), "a preview moved a file")


# ==================================================================================================================== #
# Incomplete input is never ready                                                                                      #
# ==================================================================================================================== #

class IncompleteIsNeverReady(_ReadStudio):
    def test_the_labels_only_workbook_stays_unreadable_after_sync_force_and_a_legacy_record(self):
        receipt, uids = self.route("continue", {"sheet.xlsx": FIVE["sheet.xlsx"]})
        sheet = uids["sheet.xlsx"]
        self.assertEqual(self.state(sheet), "text-unreadable", receipt)
        self.assertIn("sheet.xlsx is incomplete", self.line_of(receipt, sheet))
        record = self.cache(sheet)
        self.assertEqual(record["status"], "incomplete")
        self.assertIn(UNSAVED, record["incomplete_reason"])
        self.assertIn("Actuals!1: A1=Revenue | B1=8100000", record["text"], "slice 3 reads the cells it can")
        for flags in ((), ("--force",), ("--force", "--replace-legacy")):
            said = self.sync(*flags)
            self.pc().refresh_unreadable(self.root, [sheet])
            self.worksheet("--unchecked")
            self.assertEqual(self.state(sheet), "text-unreadable", f"sync {flags}: {said}")
        # A v1.106 record (no version stamp) that says `ok` for the same labels: the reader still refuses it.
        path = self.root / INBOX / "sheet.xlsx"
        legacy = {"uid": sheet, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                  "source_filename": "sheet.xlsx", "status": "ok", "chars": len(SPOTLIGHT_SHEET),
                  "extracted_by": "metis", "text": SPOTLIGHT_SHEET}
        extractor().cache_write(self.root, sheet, legacy)
        self.assertEqual(self.pc().refresh_unreadable(self.root, [sheet]), [])
        self.assertEqual(self.state(sheet), "text-unreadable")
        for flags in ((), ("--force",), ("--force", "--replace-legacy")):
            said = self.sync(*flags)
            self.worksheet("--unchecked")
            self.assertEqual(self.state(sheet), "text-unreadable", f"legacy, then sync {flags}: {said}")
        _code, listing = self.worksheet("--unchecked")
        # The forced, replacing sync put the cell reader's reading in place of the legacy one: incomplete, said why.
        self.assertIn(f"sheet.xlsx is incomplete: {UNSAVED}", listing)

    def test_the_reader_refuses_a_legacy_ok_record_of_the_labels_only_workbook(self):
        from lib.orient_stage_c import BodySourceError, StudioBodyReader
        self.plant(INBOX + "/sheet.xlsx", FIVE["sheet.xlsx"])
        self.run_activation("R1")
        sheet = self.uid_at(INBOX + "/sheet.xlsx")
        path = self.root / INBOX / "sheet.xlsx"
        extractor().cache_write(self.root, sheet, {
            "uid": sheet, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_filename": "sheet.xlsx", "status": "ok", "chars": 45, "extracted_by": "metis",
            "text": SPOTLIGHT_SHEET})
        row = {"type": "external-artifact", "source_path": f"{INBOX}/sheet.xlsx"}
        with self.assertRaises(BodySourceError) as raised:
            StudioBodyReader(self.root, self.root / "vault/files", {sheet: row}).source(sheet)
        self.assertEqual(raised.exception.code, "EXTRACT_CACHE_INCOMPLETE")
        self.assertIn("workbook cell values are not read", raised.exception.message)
        self.assertIsNone(self.pc().readable_text(self.root, sheet, row))

    def bus_snapshot(self):
        """Every event line in the Studio now: a refused close writes no receipt."""
        return sorted((str(p.relative_to(self.root)), p.read_bytes())
                      for p in (self.root / "vault/events").rglob("*.jsonl")) if (self.root / "vault/events").is_dir() \
            else []

    def v1106_workbook(self):
        """A workbook as v1.106 left it: `unchecked`, with a cached `ok` record of the labels (no version stamp)."""
        from lib import import_pair
        receipt, uids = self.route("continue", {"sheet.xlsx": FIVE["sheet.xlsx"]})
        sheet = uids["sheet.xlsx"]
        path = self.root / INBOX / "sheet.xlsx"
        extractor().cache_write(self.root, sheet, {
            "uid": sheet, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_filename": "sheet.xlsx", "status": "ok", "chars": len(SPOTLIGHT_SHEET), "extracted_by": "metis",
            "text": SPOTLIGHT_SHEET})
        from lib import governed_path
        sidecar = self.root / self.entry(sheet)["source_sidecar"]
        entry = Path(governed_path.resolve_governed_path(sheet, self.root))
        import_pair.patch_pair(sidecar, entry, {"decision_check": "unchecked"})
        return sheet

    def test_a_v1106_workbook_already_unchecked_is_not_closed_as_checked(self):
        """Independent read 2, finding 1: the close gated on state alone, and the state a v1.106 filing left says
        `unchecked`. The reader refuses its text, so its check is never closed (nobody has read its figures)."""
        sheet = self.v1106_workbook()
        self.assertEqual(self.both(sheet), ("unchecked", "unchecked"))
        with self.assertRaises(ValueError) as raised:
            self.close(sheet)
        self.assertIn("is incomplete: workbook cell values are not read", str(raised.exception))
        self.assertEqual(self.both(sheet), ("unchecked", "unchecked"))

    def test_the_decisions_checked_command_refuses_it_and_writes_no_receipt(self):
        from lib import project_decisions
        sheet = self.v1106_workbook()
        before = self.bus_snapshot()
        result = project_decisions.checked(self.root, PROJECT, sources=[(sheet, self.fingerprint(sheet))],
                                           actor=ACTOR, viewer=self.pc()._principal(self.root, ACTOR))
        one = result["sources"][0]
        self.assertEqual(one["outcome"], "refused", result)
        self.assertIn("is incomplete: workbook cell values are not read", one["said"])
        self.assertIn("no receipt was written", one["said"])
        self.assertEqual(self.bus_snapshot(), before)
        self.assertEqual(self.both(sheet), ("unchecked", "unchecked"))

    def test_the_worksheet_and_the_listing_do_not_call_it_text_unreadable_or_ready(self):
        sheet = self.v1106_workbook()
        code, text = self.worksheet("--source", sheet)
        self.assertNotEqual(code, 0, text)
        self.assertIn("sheet.xlsx is incomplete: workbook cell values are not read", text)
        self.assertNotIn("state text-unreadable", text)
        self.assertNotIn(f"checked --source {sheet}", text)
        _code, listing = self.worksheet("--unchecked")
        mine = [line for line in listing.splitlines() if sheet in line]
        self.assertEqual(len(mine), 1, listing)
        self.assertIn("sheet.xlsx is incomplete", mine[0])
        self.assertNotIn("check it with", mine[0])

    def test_the_board_names_it_incomplete_and_offers_no_check_that_would_be_refused(self):
        """Independent read 3, D1: the worksheet and the listing said so, and the board still printed the command."""
        sheet = self.v1106_workbook()
        text = "\n".join(self.board(sheet))
        self.assertIn("sheet.xlsx is incomplete: workbook cell values are not read", text)
        self.assertNotIn(f"--source {sheet}", text)
        mine = [line for line in text.splitlines() if sheet in line]
        self.assertEqual(len(mine), 1, text)
        self.assertNotIn("text-unreadable", mine[0], "its state is `unchecked`; the board must not say otherwise")

    def test_with_no_cache_record_at_all_it_is_still_not_closed(self):
        """D2: the cache folder is not in git, so a fresh clone holds no record; a workbook is judged from its bytes."""
        from lib import project_decisions
        sheet = self.v1106_workbook()
        (self.root / ".tropo-studio/extract-cache" / f"{sheet}.json").unlink()
        with self.assertRaises(ValueError) as raised:
            self.close(sheet)
        self.assertIn("is incomplete", str(raised.exception))
        before = self.bus_snapshot()
        result = project_decisions.checked(self.root, PROJECT, sources=[(sheet, self.fingerprint(sheet))],
                                           actor=ACTOR, viewer=self.pc()._principal(self.root, ACTOR))
        self.assertEqual(result["sources"][0]["outcome"], "refused", result)
        self.assertEqual(self.bus_snapshot(), before)
        self.assertEqual(self.both(sheet), ("unchecked", "unchecked"))
        _code, listing = self.worksheet("--unchecked")
        self.assertNotIn("check it with", "\n".join(line for line in listing.splitlines() if sheet in line))

    def test_with_no_cache_record_the_worksheet_says_what_is_true(self):
        """Independent read 4, D3: the state is `unchecked` and no `sync` will ever make the source checkable."""
        sheet = self.v1106_workbook()
        (self.root / ".tropo-studio/extract-cache" / f"{sheet}.json").unlink()
        code, text = self.worksheet("--source", sheet)
        self.assertNotEqual(code, 0, text)
        # Slice 3, independent read 1 (D7): with no record, the CELL READER's verdict on the bytes is what is said.
        self.assertIn(f"sheet.xlsx is incomplete: {UNSAVED}", text)
        self.assertNotIn("state text-unreadable", text)
        self.assertNotIn("extracts its text it can be checked", text)
        self.assertNotIn(f"checked --source {sheet}", text)

    def test_a_workbook_of_labels_alone_is_ready(self):
        receipt, uids = self.route("continue", {"labels.xlsx": xlsx_bytes(figures=False)},
                                   {"labels.xlsx": {"text": SPOTLIGHT_SHEET}})
        self.assert_ready(receipt, uids["labels.xlsx"])
        self.assertEqual(self.cache(uids["labels.xlsx"])["status"], "ok")


def xlsx_with_cell(cell_xml):
    """The labels-only workbook with its B3 cell replaced by `cell_xml`."""
    source = zipfile.ZipFile(io.BytesIO(xlsx_bytes(figures=False)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                assert text.count('<c r="B3" s="1"/>') == 1
                data = text.replace('<c r="B3" s="1"/>', cell_xml).encode("utf-8")
            z.writestr(info, data)
    return out.getvalue()


UNSAVED_FORMULAS = (
    '<c r="B3"><f>100+20</f><v/></c>',                 # Argus A230 4305: a formula with an empty saved value
    '<c r="B3"><f>100+20</f></c>',                     # no saved value element at all
    '<c r="B3"><f t="shared" si="0"/></c>',            # a shared formula
    '<c r="B3"><f/><v></v></c>',                       # an empty formula
    '<c r="B3" t="s"><f>A1</f><v>0</v></c>',           # a formula whose cell says shared string
    '<x:c r="B3"><x:f>1+1</x:f></x:c>',                # namespace prefixes
)


class AFormulaWithNoSavedResultIsNeverReady(_ReadStudio):
    """Argus A230 (4305): the extractor takes only the labels; a formula's result is a value it never read, saved or not."""

    def test_every_spelling_of_a_formula_makes_the_workbook_incomplete(self):
        module = extractor()
        for cell in UNSAVED_FORMULAS:
            reason = module.incompleteness(".xlsx", xlsx_with_cell(cell), "Actuals Plan Revenue")
            self.assertIsNotNone(reason, cell)
            self.assertIn("workbook cell values are not read", reason, cell)
        self.assertIsNone(module.incompleteness(".xlsx", xlsx_bytes(figures=False), "Actuals Plan Revenue"))

    def test_through_continue_it_stays_text_unreadable_and_named_incomplete(self):
        receipt, uids = self.route("continue", {"f.xlsx": xlsx_with_cell(UNSAVED_FORMULAS[0])},
                                   {"f.xlsx": {"text": SPOTLIGHT_SHEET}})
        uid = uids["f.xlsx"]
        self.assertEqual(self.state(uid), "text-unreadable", receipt)
        self.assertIn("f.xlsx is incomplete", self.line_of(receipt, uid))
        self.assertEqual(self.cache(uid)["status"], "incomplete")

    def test_a_legacy_ok_record_of_it_is_refused_by_the_reader_and_never_promoted(self):
        from lib.orient_stage_c import BodySourceError, StudioBodyReader
        self.plant(INBOX + "/f.xlsx", xlsx_with_cell(UNSAVED_FORMULAS[0]))
        self.run_activation("R1")
        uid = self.uid_at(INBOX + "/f.xlsx")
        path = self.root / INBOX / "f.xlsx"
        extractor().cache_write(self.root, uid, {
            "uid": uid, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "source_filename": "f.xlsx",
            "status": "ok", "chars": 45, "extracted_by": "metis", "text": SPOTLIGHT_SHEET})
        row = {"type": "external-artifact", "source_path": f"{INBOX}/f.xlsx"}
        with self.assertRaises(BodySourceError) as raised:
            StudioBodyReader(self.root, self.root / "vault/files", {uid: row}).source(uid)
        self.assertEqual(raised.exception.code, "EXTRACT_CACHE_INCOMPLETE")
        self.assertEqual(self.pc().refresh_unreadable(self.root, [uid]), [])
        self.assertEqual(self.state(uid), "text-unreadable")


class OneBadFileNeverStopsTheOthers(_ReadStudio):
    """Metis G166 (3146): three files filed, the middle one fails; the first and third are still read and promoted."""

    NAMES = ("a.docx", "b.docx", "c.docx")

    def filed_three(self):
        for name in self.NAMES:
            self.plant(f"{INBOX}/{name}", docx_bytes(f"Text of {name}, long enough to count as a real reading of it."))
        self.run_activation("R1", {name: {"raise": "not now"} for name in self.NAMES})
        pairs = [(self.uid_at(f"{INBOX}/{name}"), self.root / INBOX / name) for name in self.NAMES]
        for uid, _path in pairs:
            self.assertEqual(self.state(uid), "text-unreadable")
        return pairs

    def check(self, done, pairs, why):
        self.assertEqual([d.outcome for d in done], ["ready", "failed", "ready"], done)
        self.assertIn(why, done[1].detail)
        self.assertEqual([self.state(uid) for uid, _p in pairs], ["unchecked", "text-unreadable", "unchecked"])

    def test_a_failure_inside_the_extractor(self):
        from lib import read_after_filing
        pairs = self.filed_three()
        module = extractor()

        def reader(path):
            if Path(path).name == "b.docx":
                raise RuntimeError("the importer stopped")
            return DEFAULT_TEXT.format(name=Path(path).name)
        with mock.patch.object(module, "_mdimport", reader):
            done = read_after_filing.read(self.root, pairs, ACTOR, ACTOR)
        self.check(done, pairs, "the importer stopped")

    def test_a_pair_that_raises_something_other_than_a_value_error(self):
        from lib import project_check, read_after_filing
        pairs = self.filed_three()
        middle = pairs[1][0]
        real = project_check._pair

        def pair(root, uid):
            if uid == middle:
                raise OSError("boom: the sidecar cannot be read")
            return real(root, uid)
        with mock.patch.object(project_check, "_pair", pair), \
                mock.patch.object(extractor(), "_mdimport", lambda p: DEFAULT_TEXT.format(name=Path(p).name)):
            done = read_after_filing.read(self.root, pairs, ACTOR, ACTOR)
        self.check(done, pairs, "boom")

    def test_a_refresh_that_raises_for_one_file(self):
        from lib import project_check, read_after_filing
        pairs = self.filed_three()
        middle = pairs[1][0]
        real = project_check.refresh_unreadable

        def refresh(root, uids, **kw):
            if middle in uids:
                raise RuntimeError("the pair writer failed")
            return real(root, uids, **kw)
        with mock.patch.object(project_check, "refresh_unreadable", refresh), \
                mock.patch.object(extractor(), "_mdimport", lambda p: DEFAULT_TEXT.format(name=Path(p).name)):
            done = read_after_filing.read(self.root, pairs, ACTOR, ACTOR)
        self.check(done, pairs, "the pair writer failed")


class ACloudPlaceholderIsNeverOpened(_ReadStudio):
    """Argus A230, 4311: opening a placeholder (a file kept in the cloud, not on this disk) downloads it. Nothing in the
    read after filing may open one: not the first look, not the hash before the text is published, not the workbook's
    own bytes. Simulated flags only: no live cloud file is used. The test counts OPENS, not only what the receipt says."""

    def dataless(self, path, *, followed_only=False):
        """Make `os.lstat` and `os.stat` report this one path as a cloud placeholder, and record every `os.open` of it.
        With `followed_only`, only a look that follows links says so (a link whose TARGET is the placeholder)."""
        flag = extractor().SF_DATALESS
        real_lstat, real_stat, real_open = os.lstat, os.stat, os.open
        opened, state = [], {"on": True}

        def flagged(real):
            def look(target, *args, **kwargs):
                st = real(target, *args, **kwargs)
                if state["on"] and str(target) == str(path):
                    return SimpleNamespace(st_mode=st.st_mode, st_size=st.st_size,
                                           st_flags=getattr(st, "st_flags", 0) | flag)
                return st
            return look

        def spy(real):
            def looking(target, *args, **kwargs):
                if str(target) == str(path):
                    opened.append(str(target))
                return real(target, *args, **kwargs)
            return looking

        def spy_method(real):  # `Path.read_bytes` and `open` do not go through `os.open` on every Python
            def looking(this, *args, **kwargs):
                if str(this) == str(path):
                    opened.append(str(this))
                return real(this, *args, **kwargs)
            return looking
        import builtins
        import io as _io
        patches = [mock.patch.object(os, "lstat", real_lstat if followed_only else flagged(real_lstat)),
                   mock.patch.object(os, "stat", flagged(real_stat)),
                   mock.patch.object(os, "open", spy(real_open)), mock.patch.object(builtins, "open", spy(builtins.open)),
                   mock.patch.object(_io, "open", spy(_io.open)),
                   mock.patch.object(Path, "read_bytes", spy_method(Path.read_bytes)),
                   mock.patch.object(Path, "read_text", spy_method(Path.read_text)),
                   mock.patch.object(Path, "open", spy_method(Path.open)),
                   # `Path.lstat` and `Path.stat` bind the system calls at import: the check reader looks that way
                   mock.patch.object(Path, "lstat", lambda self: flagged(real_lstat)(self)),
                   mock.patch.object(Path, "stat", lambda self, **kw: flagged(real_stat)(self))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return opened, state

    def filed(self, name="packet.docx", data=None):
        self.plant(f"{INBOX}/{name}", data or docx_bytes())
        self.run_activation("R1", {name: {"raise": "not now"}})
        return self.uid_at(f"{INBOX}/{name}"), self.root / INBOX / name

    def test_the_read_opens_nothing_and_says_it_is_a_placeholder(self):
        from lib import read_after_filing
        uid, path = self.filed()
        opened, _state = self.dataless(path)
        with mock.patch.object(extractor(), "_mdimport", lambda _p: self.fail("the reader was asked")):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["unread"], done)
        self.assertIn("cloud placeholder", done[0].detail)
        self.assertEqual(opened, [], "a cloud placeholder was opened (and so downloaded)")
        self.assertIsNone(self.cache(uid))

    def test_a_file_that_becomes_a_placeholder_during_the_read_is_not_opened_to_check_it(self):
        from lib import read_after_filing
        uid, path = self.filed()
        opened, state = self.dataless(path)
        state["on"] = False

        def reading(_path):
            state["on"] = True
            opened.clear()
            return DEFAULT_TEXT.format(name=path.name)
        with mock.patch.object(extractor(), "_mdimport", reading):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertNotEqual([d.outcome for d in done], ["ready"], done)
        self.assertEqual(opened, [], "the file was opened after it became a placeholder")
        self.assertIsNone(self.cache(uid))

    def test_a_workbook_that_is_a_placeholder_is_not_opened_to_see_whether_it_is_partial(self):
        sheet_uid = None
        receipt, uids = self.route("continue", {"sheet.xlsx": FIVE["sheet.xlsx"]})
        sheet_uid = uids["sheet.xlsx"]
        path = self.root / INBOX / "sheet.xlsx"
        record = self.entry(sheet_uid)
        opened, _state = self.dataless(path)
        opened.clear()
        reason = self.pc().partial_reason(self.root, sheet_uid, record)
        self.assertIsNotNone(reason, "a workbook whose bytes cannot be taken must not read as complete")
        self.assertEqual(opened, [], "a cloud placeholder was opened (and so downloaded)")

    def test_a_workbook_that_cannot_be_read_is_never_called_complete(self):
        """D4: no cache record and its bytes cannot be taken (a placeholder here): doubtful reads as incomplete."""
        from lib import project_decisions
        sheet = IncompleteIsNeverReady.v1106_workbook(self)
        path = self.root / INBOX / "sheet.xlsx"
        (self.root / ".tropo-studio/extract-cache" / f"{sheet}.json").unlink()
        opened, _state = self.dataless(path)
        record = self.entry(sheet)
        opened.clear()
        reason = self.pc().partial_reason(self.root, sheet, record)
        self.assertIsNotNone(reason)
        self.assertIn("could not be read", reason)
        self.assertIn("is incomplete", "\n".join(self.board(sheet)))
        self.assertNotIn(f"--source {sheet}", "\n".join(self.board(sheet)))
        with self.assertRaises(ValueError):
            self.pc().mark_checked(self.root, sheet, "0" * 64, event_id="evt_none")
        self.assertEqual(opened, [], "a placeholder was opened to find out whether the workbook is partial")

    def test_a_device_behind_a_link_is_not_opened_at_all(self):
        """D8: the file is looked at BEFORE it is opened, so a device is never opened (no terminal is grabbed)."""
        module = extractor()
        link = self.scratch / "device.docx"
        link.symlink_to("/dev/null")
        opened, _state = self.dataless(link, followed_only=True)
        opened.clear()
        state = _state
        state["on"] = False  # no placeholder here: only the kind of file is in question
        self.assertIsNone(module.sha256_of(link))
        self.assertEqual(opened, [], "a device was opened to find out it was a device")

    def test_the_plain_reader_opens_the_file_once_and_reads_that_handle(self):
        """D6: a pipe swapped in between the check and the open must not be what gets opened."""
        module = extractor()
        path = self.scratch / "race.docx"
        path.write_bytes(docx_bytes("Text that the plain reader finds in the file it opened first."))
        real = module._open_regular

        def racing(target):
            handle = real(target)
            os.unlink(target)
            os.mkfifo(target)
            return handle
        signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(AssertionError("blocked on a pipe")))
        signal.alarm(8)
        self.addCleanup(signal.alarm, 0)
        with mock.patch.object(module, "_open_regular", racing):
            text = module._plain_text(path)
        self.assertIn("Text that the plain reader finds", text)

    def test_a_workbook_larger_than_the_bound_is_not_read_whole(self):
        module = extractor()
        path = self.scratch / "big.xlsx"
        path.write_bytes(b"x" * 100)
        self.assertIsNone(module._read_regular(path, limit=10))
        self.assertEqual(module._read_regular(path, limit=100), b"x" * 100)

    def test_a_link_to_a_placeholder_is_not_opened_to_hash_it(self):
        """`sync` follows links to documents on a mounted folder: the placeholder behind one is not opened either."""
        module = extractor()
        target = self.scratch / "elsewhere.docx"
        target.write_bytes(docx_bytes())
        link = self.scratch / "link.docx"
        link.symlink_to(target)
        opened, _state = self.dataless(link, followed_only=True)
        self.assertIsNone(module.sha256_of(link))
        self.assertIsNone(module._read_regular(link))
        self.assertEqual(opened, [], "the placeholder behind a link was opened (and so downloaded)")

    def test_control_a_plain_file_is_opened_as_before(self):
        from lib import read_after_filing
        uid, path = self.filed()
        opened, state = self.dataless(path)
        state["on"] = False
        with mock.patch.object(extractor(), "_mdimport", lambda _p: DEFAULT_TEXT.format(name=path.name)):
            done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["ready"], done)
        self.assertTrue(opened, "the control never opened the file, so the spy proves nothing")


class AnUnopenableFileIsSaidNotRead(_ReadStudio):
    @unittest.skipIf(os.geteuid() == 0, "root can open a mode 000 file")
    def test_a_file_that_cannot_be_opened_is_unread_and_its_cache_untouched(self):
        from lib import read_after_filing
        self.plant(f"{INBOX}/locked.docx", docx_bytes())
        self.run_activation("R1", {"locked.docx": {"raise": "not now"}})
        uid = self.uid_at(f"{INBOX}/locked.docx")
        path = self.root / INBOX / "locked.docx"
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        done = read_after_filing.read(self.root, [(uid, path)], ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["unread"], done)
        self.assertIn("cannot be opened", done[0].detail)
        self.assertIsNone(self.cache(uid))


class TheReadHasATimeBudget(OneBadFileNeverStopsTheOthers):
    """Independent read 2, finding 10: Spotlight may take 60 seconds a file, and each file is read in turn."""

    def test_files_past_the_budget_are_left_unread_and_say_how_to_read_them(self):
        from lib import read_after_filing
        pairs = self.filed_three()

        def slow(path):
            time.sleep(0.3)
            return DEFAULT_TEXT.format(name=Path(path).name)
        with mock.patch.object(read_after_filing, "BUDGET_SECONDS", 0.1), \
                mock.patch.object(extractor(), "_mdimport", slow):
            done = read_after_filing.read(self.root, pairs, ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["ready", "unread", "unread"], done)
        for later in done[1:]:
            self.assertIn("time allowed", later.detail)
            self.assertIn("tropo-extract-text.py sync", later.detail)
        self.assertEqual([self.state(uid) for uid, _p in pairs], ["unchecked", "text-unreadable", "text-unreadable"])

    def test_control_within_the_budget_all_three_are_read(self):
        from lib import read_after_filing
        pairs = self.filed_three()
        with mock.patch.object(extractor(), "_mdimport", lambda p: DEFAULT_TEXT.format(name=Path(p).name)):
            done = read_after_filing.read(self.root, pairs, ACTOR, ACTOR)
        self.assertEqual([d.outcome for d in done], ["ready"] * 3, done)


for _name in [n for n in dir(OneBadFileNeverStopsTheOthers)
              if n.startswith("test_") and n not in ("test_files_past_the_budget_are_left_unread_and_say_how_to_read_them",
                                                     "test_control_within_the_budget_all_three_are_read")]:
    setattr(TheReadHasATimeBudget, _name, None)


def xlsx_with_parts(parts):
    """The labels-only workbook with each part in `parts` ({name: str or bytes}) added or replaced."""
    source = zipfile.ZipFile(io.BytesIO(xlsx_bytes(figures=False)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in source.infolist():
            if info.filename not in parts:
                z.writestr(info, source.read(info.filename))
        for name, data in parts.items():
            z.writestr(name, data)
    return out.getvalue()


def xlsx_with_part(name, data):
    """The labels-only workbook plus (or with replaced) the part `name`."""
    return xlsx_with_parts({name: data})


class IncompletenessIsPure(unittest.TestCase):
    def test_a_workbook_with_figures_in_cells_is_incomplete_and_says_how_many(self):
        reason = extractor().incompleteness(".xlsx", xlsx_bytes(figures=True), SPOTLIGHT_SHEET)
        self.assertEqual(reason, "workbook cell values are not read (4 value cells on 2 of 2 sheets)")

    def test_a_workbook_of_labels_alone_is_complete(self):
        self.assertIsNone(extractor().incompleteness(".xlsx", xlsx_bytes(figures=False), SPOTLIGHT_SHEET))

    def test_each_kind_of_value_cell_counts(self):
        cells = ['<c r="A1" t="b"><v>1</v></c>', '<c r="A2" t="inlineStr"><is><t>inline</t></is></c>',
                 '<c r="A3" t="str"><f>A1</f><v>x</v></c>', '<c r="A4" s="3"><v>45291</v></c>',
                 '<c r="A5" t="e"><v>#N/A</v></c>', '<x:c r="A6"><x:v>7</x:v></x:c>']
        for cell in cells:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as z:
                z.writestr("xl/worksheets/sheet1.xml", f"<worksheet><sheetData><row>{cell}</row></sheetData>"
                                                       "</worksheet>")
            self.assertEqual(extractor().incompleteness(".xlsx", buffer.getvalue(), "labels"),
                             "workbook cell values are not read (1 value cell on 1 of 1 sheet)", cell)

    def test_a_file_that_is_no_workbook_package_is_not_known_to_be_partial(self):
        self.assertIsNone(extractor().incompleteness(".xlsx", b"binary fixture .xlsx", "some text"))

    def test_a_text_cut_at_the_bound_is_incomplete_whatever_its_type(self):
        cut = "x" * extractor().MAX_CHARS
        self.assertEqual(extractor().incompleteness(".docx", b"", cut), "text cut at 4 MiB")
        self.assertIsNone(extractor().incompleteness(".docx", b"", cut[:-1]))

    def test_the_extractor_knows_exactly_whether_it_cut_a_text(self):
        """Not guessed from the length: a text that fits exactly is whole, one that did not fit is cut (the
        merge of slice 1's byte ceiling with this rule exposed the guess)."""
        module = extractor()
        e = "\u00e9"
        cases = (("x" * module.MAX_CHARS, False), ("x" * (module.MAX_CHARS + 1), True),
                 (e * (module.MAX_BYTES // 2), False),          # exactly MAX_BYTES bytes: fits
                 (e * (module.MAX_BYTES // 2 + 1), True))       # one character too many
        for text, expected in cases:
            with mock.patch.object(module, "_mdimport", lambda _p, t=text: t):
                with tempfile.TemporaryDirectory() as folder:
                    path = Path(folder) / "big.docx"
                    path.write_bytes(docx_bytes("short"))
                    _status, _text, _ran, cut = module._extract(path)
            self.assertEqual(cut, expected, f"{len(text)} characters")

    def test_a_reading_that_exactly_fits_the_cap_is_whole_not_incomplete(self):
        module = extractor()
        with tempfile.TemporaryDirectory() as folder:
            root, path = Path(folder), Path(folder) / "fits.docx"
            path.write_bytes(docx_bytes("short"))
            with mock.patch.object(module, "_mdimport", lambda _p: "y" * module.MAX_CHARS):
                outcome, status, _text = module.extract_and_cache(root, "aaaa0000beef", path, "talos")
            self.assertEqual((outcome, status), ("extracted", "ok"))

    def test_a_pure_check_of_a_text_with_no_cut_flag_does_not_call_an_ascii_text_below_the_cap_cut(self):
        module = extractor()
        self.assertIsNone(module.incompleteness(".docx", b"", "x" * (module.MAX_CHARS - 1)))

    def test_the_check_reader_reads_a_record_that_exactly_fit_the_cap_as_whole(self):
        """The writer knows it did not cut; the reader must not guess otherwise from the length."""
        from lib import orient_stage_c
        module = extractor()
        with tempfile.TemporaryDirectory() as folder:
            root, src = Path(folder) / "studio", Path(folder) / "drop" / "fits.docx"
            (root / "vault" / "files").mkdir(parents=True)
            src.parent.mkdir()
            src.write_bytes(docx_bytes("short"))
            with mock.patch.object(module, "_mdimport", lambda _p: "y" * module.MAX_CHARS):
                module.extract_and_cache(root, "aaaa0000beef", src, "talos")
            records = {"aaaa0000beef": {"uid": "aaaa0000beef", "type": "external-artifact", "source_path": str(src), "mount_uid": "m1"}}
            body = orient_stage_c.StudioBodyReader(root, root / "vault" / "files", records).source("aaaa0000beef")
            self.assertEqual(len(body.body), module.MAX_CHARS)

    def test_a_cut_reading_is_cached_incomplete_never_ok(self):
        module = extractor()
        with tempfile.TemporaryDirectory() as folder:
            root, path = Path(folder), Path(folder) / "long.docx"
            path.write_bytes(docx_bytes("short"))
            with mock.patch.object(module, "_mdimport", lambda _p: "y" * (module.MAX_CHARS + 10)):
                outcome, status, _text = module.extract_and_cache(root, "aaaa0000beef", path, "talos")
            self.assertEqual((outcome, status), ("extracted", "incomplete"))
            self.assertEqual(module.cache_read(root, "aaaa0000beef")["incomplete_reason"], "text cut at 4 MiB")

    def test_the_index_gives_an_incomplete_record_no_text(self):
        from lib.project_inbox import _tool
        index = _tool("tropo-rebuild-index")
        module = extractor()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "m" / "sheet.xlsx"
            path.parent.mkdir()
            path.write_bytes(xlsx_bytes(figures=True, saved=False))  # slice 3 reads cells: one never calculated
            with mock.patch.object(module, "_mdimport", lambda _p: SPOTLIGHT_SHEET):
                module.extract_and_cache(root, "aaaa0000cafe", path, "talos")
            self.assertEqual(module.cache_read(root, "aaaa0000cafe")["status"], "incomplete")
            found = index._MountedSourceCatalog._cached_extracted_text(SimpleNamespace(vault_root=root),
                                                                       "aaaa0000cafe", root / "m", "sheet.xlsx")
            self.assertIsNone(found)


# ==================================================================================================================== #
# The receipt is rebuilt from the states after the read                                                                #
# ==================================================================================================================== #

class ASheetIsReadAsItsOwnBytesSayAndFoundWhereverThePackageNamesIt(_ReadStudio):
    """Argus A230, 4310: a sheet encoded as UTF-16 was decoded as UTF-8, showed no cells, and the workbook read as
    complete. The same family: a sheet at a part name the scan did not look at, or a part written twice."""

    FORMULA = '<c r="B3"><f>100+20</f><v/></c>'
    NUMBER = '<c r="B3"><v>42</v></c>'

    def sheet_xml(self, cell, declaration="UTF-16"):
        return (f'<?xml version="1.0" encoding="{declaration}" standalone="yes"?>\n'
                f'<worksheet xmlns="{NS_MAIN}"><sheetData><row r="3">{cell}</row></sheetData></worksheet>')

    def encodings(self, cell):
        text = self.sheet_xml(cell)
        return {
            "utf-16 little-endian with a byte-order mark": b"\xff\xfe" + text.encode("utf-16-le"),
            "utf-16 big-endian with a byte-order mark": b"\xfe\xff" + text.encode("utf-16-be"),
            "utf-16 little-endian without one": text.encode("utf-16-le"),
            "utf-16 big-endian without one": text.encode("utf-16-be"),
            "utf-8 with a byte-order mark": b"\xef\xbb\xbf" + self.sheet_xml(cell, "UTF-8").encode("utf-8"),
        }

    def test_every_encoding_a_sheet_may_come_in_shows_its_cells(self):
        module = extractor()
        for cell in (self.FORMULA, self.NUMBER):
            for label, data in self.encodings(cell).items():
                reason = module.incompleteness(".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", data), "Actuals")
                self.assertIsNotNone(reason, f"{label}: {cell}")
                self.assertIn("1 value cell", reason, f"{label}: {cell}")

    def test_control_a_sheet_of_labels_alone_in_any_of_them_is_complete(self):
        module = extractor()
        for label, data in self.encodings('<c r="B3" s="1"/>').items():
            self.assertIsNone(module.incompleteness(".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", data),
                                                    "Actuals"), label)

    def test_a_sheet_in_an_encoding_nothing_here_can_read_is_said_not_checked(self):
        module = extractor()
        text = self.sheet_xml(self.NUMBER, "ibm037")
        utf32 = self.sheet_xml(self.NUMBER, "UTF-32")
        for label, data in (("ebcdic", text.encode("cp037")),
                            ("a declaration of utf-16 over ascii bytes", text.encode("ascii")),
                            ("utf-32 with a byte-order mark", b"\xff\xfe\x00\x00" + utf32.encode("utf-32-le"))):
            reason = module.incompleteness(".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", data), "Actuals")
            self.assertIsNotNone(reason, label)
            self.assertIn("was not checked", reason, label)

    def test_a_sheet_at_a_part_name_the_package_declares_as_a_worksheet_is_scanned(self):
        module = extractor()
        types = (CT + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Override PartName="/xl/hidden/data.xml" ContentType="application/vnd.openxmlformats-'
                 'officedocument.spreadsheetml.worksheet+xml"/></Types>')
        sheet = CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData><row r="1">{self.NUMBER}</row></sheetData></worksheet>'
        data = xlsx_with_parts({"[Content_Types].xml": types, "xl/hidden/data.xml": sheet})
        reason = module.incompleteness(".xlsx", data, "Actuals")
        self.assertIsNotNone(reason)
        self.assertIn("1 value cell on 1 of 3 sheets", reason)

    def test_through_continue_a_utf16_workbook_with_a_formula_is_incomplete_fresh_and_legacy(self):
        from lib.orient_stage_c import BodySourceError, StudioBodyReader
        data = xlsx_with_part("xl/worksheets/sheet1.xml", self.encodings(self.FORMULA)["utf-16 little-endian with a "
                                                                                       "byte-order mark"])
        receipt, uids = self.route("continue", {"u.xlsx": data}, {"u.xlsx": {"text": SPOTLIGHT_SHEET}})
        uid = uids["u.xlsx"]
        self.assertEqual(self.state(uid), "text-unreadable", receipt)
        self.assertIn("u.xlsx is incomplete: 1 formula has no saved result", self.line_of(receipt, uid))
        self.assertEqual(self.cache(uid)["status"], "incomplete")
        path = self.root / INBOX / "u.xlsx"
        extractor().cache_write(self.root, uid, {
            "uid": uid, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "source_filename": "u.xlsx",
            "status": "ok", "chars": 45, "extracted_by": "metis", "text": SPOTLIGHT_SHEET})
        row = {"type": "external-artifact", "source_path": f"{INBOX}/u.xlsx"}
        with self.assertRaises(BodySourceError) as raised:
            StudioBodyReader(self.root, self.root / "vault/files", {uid: row}).source(uid)
        self.assertEqual(raised.exception.code, "EXTRACT_CACHE_INCOMPLETE")
        self.assertEqual(self.pc().refresh_unreadable(self.root, [uid]), [])
        self.assertEqual(self.state(uid), "text-unreadable")


class ACraftedWorkbookCannotHideItsFigures(unittest.TestCase):
    """Independent read 4, D1, D2 and D9. The scan was lexical, so XML a real parser reads differently made figures
    invisible: three rounds of such variants, so the scan is now a real parser (expat), streaming, with a document
    type declaration refused; whatever it cannot read reads as NOT checked, never as complete."""

    def sheet(self, cells, declaration='encoding="UTF-8"'):
        return (f'<?xml version="1.0" {declaration} standalone="yes"?>\n'
                f'<worksheet xmlns="{NS_MAIN}"><sheetData><row r="1">{cells}</row></sheetData></worksheet>')

    def reason(self, cell, **kw):
        return extractor().incompleteness(".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet(cell, **kw)),
                                          "Actuals")

    CRAFTED = (
        '<c r="B1"><!-- </c> --><v>8100000</v></c>',
        '<c r="B1"><!--<c/>--><v>8100000</v></c>',
        '<c r="B1"><?pi </c> ?><v>8100000</v></c>',
        '<c r="B1"><![CDATA[</c>]]><v>8100000</v></c>',
        '<c r="B1"><extLst><x14:c/></extLst><v>8100000</v></c>',
        '<c r="B1" x="/>"><v>8100000</v></c>',
        '<c r="B1" foo=\' t="s"\'><v>8100000</v></c>',
        '<c r="B1" x:a=\' t="s"\'><v>8100000</v></c>',
        '<c r="B1" t="n"><v>8100000</v></c>',
        '<c r="B1"><v><!-- saved --></v></c>',      # doubt is a value
    )

    def test_each_crafted_spelling_still_shows_its_value(self):
        for cell in self.CRAFTED:
            reason = self.reason(cell)
            self.assertIsNotNone(reason, cell)
            self.assertIn("1 value cell", reason, cell)

    def test_controls_a_comment_beside_an_empty_value_and_a_shared_string_are_complete(self):
        for cell in ('<c r="B1"><!-- note --><v></v></c>', '<c r="B1" t="s"><v>0</v></c>', '<c r="B1"/>',
                     '<c r="B1" s="2"><!-- nothing --></c>'):
            self.assertIsNone(self.reason(cell), cell)

    def test_xml_that_is_not_well_formed_reads_as_not_checked_never_as_complete(self):
        for cell in ('<c r="B1"><v>8100000</c>', '<c r="B1"><v>8100000</v>', '<c r="B1" t=s><v>1</v></c>'):
            reason = self.reason(cell)
            self.assertIsNotNone(reason, cell)
            self.assertIn("was not checked", reason, cell)

    def test_a_single_byte_encoding_other_than_utf8_is_read(self):
        """D9: ISO-8859-15 and Windows-1252 are encodings sheets may declare."""
        for declaration in ('encoding="ISO-8859-15"', 'encoding="windows-1252"'):
            self.assertIsNone(self.reason('<c r="B1" t="inlineStr"/>', declaration=declaration), declaration)
            reason = self.reason('<c r="B1"><v>8100000</v></c>', declaration=declaration)
            self.assertIn("1 value cell", reason or "", declaration)

    def test_an_empty_sheet_part_holds_no_cells(self):
        self.assertIsNone(extractor().incompleteness(".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", b""), "Actuals"))

    def test_the_package_list_is_read_by_the_parser_too(self):
        module = extractor()
        sheet = self.sheet('<c r="B1"><v>8100000</v></c>')
        types = ("<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'>"
                 "<Override PartName='/xl/hidden/data.xml' ContentType='application/vnd.openxmlformats-officedocument."
                 "spreadsheetml.worksheet+xml'/></Types>")
        self.assertIn("1 value cell", module.incompleteness(
            ".xlsx", xlsx_with_parts({"[Content_Types].xml": types, "xl/hidden/data.xml": sheet}), "A") or "",
            "single-quoted attributes")
        upper = types.replace("/xl/hidden/data.xml", "/XL/Hidden/DATA.XML")
        self.assertIn("1 value cell", module.incompleteness(
            ".xlsx", xlsx_with_parts({"[Content_Types].xml": upper, "xl/hidden/data.xml": sheet}), "A") or "",
            "part names are not case-sensitive")
        default = ("<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'>"
                   "<Default Extension='sht' ContentType='application/vnd.openxmlformats-officedocument."
                   "spreadsheetml.worksheet+xml'/></Types>")
        self.assertIn("1 value cell", module.incompleteness(
            ".xlsx", xlsx_with_parts({"[Content_Types].xml": default, "xl/anything/data.sht": sheet}), "A") or "",
            "a type given by extension")
        rels = ("<?xml version='1.0'?><Relationships xmlns='http://schemas.openxmlformats.org/package/2006/"
                "relationships'><Relationship Id='r1' Type='http://schemas.openxmlformats.org/officeDocument/2006/"
                "relationships/worksheet' Target='DATA/Plan.xml'/></Relationships>")
        self.assertIn("1 value cell", module.incompleteness(
            ".xlsx", xlsx_with_parts({"xl/_rels/workbook.xml.rels": rels, "xl/data/plan.xml": sheet}), "A") or "",
            "single quotes and a different case in a relationship target")

    def test_a_package_list_too_large_to_read_is_said_not_checked(self):
        module = extractor()
        # many small elements, so no one token is large: only the list's own bound can refuse it
        huge = ("<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'>"
                + "<Default Extension='a' ContentType='x'/>" * (9 * 1024 * 1024 // 40) + "</Types>")
        reason = module.incompleteness(".xlsx", xlsx_with_parts({"[Content_Types].xml": huge}), "Actuals")
        self.assertIsNotNone(reason)
        self.assertIn("package list is larger than 8 MiB", reason)
        self.assertIn("was not checked", reason)


class AHostileWorkbookCostsAtMostAFixedAmount(unittest.TestCase):
    """Independent read 5, D1, D2, D3, D4, D5, D6: nesting and one huge token were unbounded (expat keeps a stack entry
    per open element and re-reads an unfinished token), a sheet could sit where no rule looked, and the labels the plain
    reader takes were assumed to be all of them."""

    def sheet(self, cells):
        return CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData><row r="1">{cells}</row></sheetData></worksheet>'

    def check(self, data, seconds=10):
        started = time.monotonic()
        reason = extractor().incompleteness(".xlsx", data, "Actuals")
        self.assertLess(time.monotonic() - started, seconds)
        return reason

    def test_control_a_long_text_a_long_cdata_and_many_small_elements_are_not_refused(self):
        big = 3 * 1024 * 1024
        for cells in (f'<c r="A1"><v>{"9" * big}</v></c>', f'<c r="A1"><v><![CDATA[{"9" * big}]]></v></c>',
                      "<c/>" * 200000):
            reason = self.check(xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet(cells)))
            self.assertNotIn("not checked", reason or "")  # a large ordinary value is read, never refused

    def test_a_sheet_is_found_wherever_the_package_puts_it_and_whatever_it_calls_it(self):
        module = extractor()
        value = self.sheet('<c r="B1"><v>8100000</v></c>')
        xml_default = ("<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'>"
                       "<Default Extension='xml' ContentType='application/xml'/></Types>")
        rels = lambda kind: ("<?xml version='1.0'?><Relationships xmlns='http://schemas.openxmlformats.org/package/2006/"
                             "relationships'><Relationship Id='r1' Type='%s' Target='data/grid.xml'/></Relationships>" % kind)
        cases = {
            "a relationship type with a trailing space":
                {"xl/data/grid.xml": value, "xl/_rels/workbook.xml.rels":
                 rels("http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet ")},
            "a content type with a parameter":
                {"[Content_Types].xml": "<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/"
                 "2006/content-types'><Override PartName='/xl/data/grid.xml' ContentType='application/vnd.openxml"
                 "formats-officedocument.spreadsheetml.worksheet+xml;v=1'/></Types>", "xl/data/grid.xml": value},
        }
        for label, parts in cases.items():
            reason = module.incompleteness(".xlsx", xlsx_with_parts(parts), "Actuals")
            self.assertIsNotNone(reason, label)
            self.assertIn("1 value cell", reason, label)
        # control: an XML part that is not a sheet is not one
        other = CT + '<other xmlns="urn:x"><c><v>8100000</v></c></other>'
        self.assertIsNone(module.incompleteness(".xlsx", xlsx_with_parts({"xl/data/other.xml": other}), "Actuals"))

    def test_a_part_the_package_declares_a_sheet_is_read_as_one_whatever_its_root_says(self):
        """The root-element look and the package's own declarations are two ways to find a sheet: each alone must be
        caught by a part only it finds (a part whose root is not `worksheet`, but which holds cells)."""
        module = extractor()
        odd = CT + '<foo><sheetData><row r="1"><c r="B1"><v>8100000</v></c></row></sheetData></foo>'
        types = lambda inner: ("<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/"
                               "content-types'>%s</Types>" % inner)
        kind = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
        rels = ("<?xml version='1.0'?><Relationships xmlns='http://schemas.openxmlformats.org/package/2006/"
                "relationships'><Relationship Id='r1' Type='http://schemas.openxmlformats.org/officeDocument/2006/"
                "relationships/worksheet' Target='data/odd.xml'/></Relationships>")
        cases = {
            "an override": {"[Content_Types].xml": types(f"<Override PartName='/xl/data/odd.xml' ContentType='{kind}'/>"),
                            "xl/data/odd.xml": odd},
            "a default by extension": {"[Content_Types].xml": types(f"<Default Extension='sht' ContentType='{kind}'/>"),
                                       "xl/data/odd.sht": odd},
            "a relationship": {"xl/_rels/workbook.xml.rels": rels, "xl/data/odd.xml": odd},
            "its standard name": {"xl/worksheets/odd.xml": odd},
            "a macro sheet's standard name": {"xl/macrosheets/odd.xml": odd},
            "a standard name in a subfolder": {"xl/worksheets/deeper/odd.xml": odd},
        }
        for label, parts in cases.items():
            reason = module.incompleteness(".xlsx", xlsx_with_parts(parts), "Actuals")
            self.assertIsNotNone(reason, label)
            self.assertIn("1 value cell", reason, label)
        self.assertIsNone(module.incompleteness(".xlsx", xlsx_with_parts({"xl/data/odd.xml": odd}), "Actuals"),
                          "control: a part nothing declares and whose root is not a sheet's is not a sheet")

    def test_the_labels_the_plain_reader_takes_are_all_of_them(self):
        """D3: with no Spotlight, `t=\"s\"` cells are skipped because their text is in the labels; so the plain reader
        must take every spelling of a label: CDATA, a prefix, UTF-16, a comment inside it, another part name."""
        module = extractor()
        sst = lambda inner, decl='encoding="UTF-8"': (f'<?xml version="1.0" {decl}?><sst xmlns="{NS_MAIN}" '
                                                       f'xmlns:x="{NS_MAIN}">{inner}</sst>')
        variants = {
            "plain": sst("<si><t>Region</t></si>"),
            "cdata": sst("<si><t><![CDATA[Region]]></t></si>"),
            "prefix": sst("<x:si><x:t>Region</x:t></x:si>"),
            "comment inside": sst("<si><t>Reg<!-- x -->ion</t></si>"),
            "utf-16": (sst("<si><t>Region</t></si>", 'encoding="UTF-16"')).encode("utf-16"),
        }
        for label, data in variants.items():
            path = self.workbook(xlsx_with_part("xl/sharedStrings.xml", data))
            self.assertIn("Region", module._plain_text(path), label)
        rich = xlsx_with_part("xl/sharedStrings.xml", sst("<si><r><t>Reg</t></r><r><t>ion</t></r></si>"))
        self.assertEqual(module._plain_text(self.workbook(rich)), "Reg ion", "runs are separate labels, as they always were")

    def workbook(self, data):
        folder = Path(tempfile.mkdtemp(prefix="ooxml-"))
        self.addCleanup(shutil.rmtree, folder, True)
        path = folder / "book.xlsx"
        path.write_bytes(data)
        return path

    def test_the_messages_name_the_bound_that_was_hit(self):
        module = extractor()
        huge = ("<?xml version='1.0'?><Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'><!--"
                + "x" * 2000 + "--></Types>")
        with mock.patch.object(module, "MAX_PACKAGE_LIST_BYTES", 1000):
            reason = module.incompleteness(".xlsx", xlsx_with_parts({"[Content_Types].xml": huge}), "Actuals")
        self.assertIn("package list", reason)
        self.assertNotIn("256 MiB", reason)
        value = self.sheet("<c/>" + " " * (2 * 1024 * 1024))
        with mock.patch.object(module, "MAX_SHEET_BYTES", 1024 * 1024):
            reason = module.incompleteness(".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", value), "Actuals")
        self.assertIn("unpacked", reason)
        self.assertIn("1 MiB", reason)

    def test_a_workbook_file_over_the_bound_says_so(self):
        from lib import project_check
        module = extractor()
        folder = Path(tempfile.mkdtemp(prefix="bound-"))
        self.addCleanup(shutil.rmtree, folder, True)
        path = folder / "big.xlsx"
        path.write_bytes(xlsx_bytes(figures=False))
        with mock.patch.object(module, "MAX_WORKBOOK_BYTES", 100):
            reason = project_check.partial_reason(folder, "aaaa0000cafe", {"source_path": str(path)})
        self.assertIsNotNone(reason)
        self.assertIn("larger than", reason)

    def test_without_the_extractor_a_workbook_is_not_called_complete(self):
        from lib import orient_stage_c, project_check
        folder = Path(tempfile.mkdtemp(prefix="noext-"))
        self.addCleanup(shutil.rmtree, folder, True)
        path = folder / "book.xlsx"
        path.write_bytes(xlsx_bytes(figures=False))
        with mock.patch.object(orient_stage_c, "_extractor_module", lambda: None):
            reason = project_check.partial_reason(folder, "aaaa0000cafe", {"source_path": str(path)})
        self.assertIsNotNone(reason)


class TheReachStillGetsExactlyTheOldPlainReader(unittest.TestCase):
    """Found by the suite that names `orient_reach` (test_orient_adoption: 10 red at ef8565c5a7): the external reach calls
    `_ooxml` with an in-memory file that has a `.suffix`, and keeps the extractor's spelling of entities. The architect's
    ruling was to keep `_ooxml` and the reach unchanged: `_ooxml` is main's, byte for byte in what it does, and the
    hardened reader the filing uses is a function of its own."""

    REFERENCE = '''
def reference_ooxml(path):
    try:
        z = zipfile.ZipFile(path)
    except Exception:
        return ''
    suffix = path.suffix.lower()
    if suffix == '.docx':
        parts, pattern = ['word/document.xml'], r'<w:t[^>]*>([^<]*)</w:t>'
    elif suffix == '.pptx':
        parts = sorted(n for n in z.namelist() if re.match(r'ppt/slides/slide[0-9]+\\.xml$', n))
        pattern = r'<a:t>([^<]*)</a:t>'
    elif suffix == '.xlsx':
        parts, pattern = ['xl/sharedStrings.xml'], r'<t[^>]*>([^<]*)</t>'
    else:
        return ''
    chunks = []
    for name in parts:
        try:
            xml = z.read(name).decode('utf8', 'replace')
        except Exception:
            continue
        chunks.extend(re.findall(pattern, xml))
    return ' '.join(c for c in chunks if c.strip())
'''

    def reference(self):
        space = {"zipfile": zipfile, "re": __import__("re")}
        exec(self.REFERENCE, space)
        return space["reference_ooxml"]

    def snapshot(self, raw, suffix):
        stream = io.BytesIO(raw)
        stream.suffix = suffix
        return stream

    def inputs(self):
        def package(part, xml):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                z.writestr(part, xml)
            return out.getvalue()
        sst = lambda inner: f'<sst xmlns="{NS_MAIN}">{inner}</sst>'
        return [
            (".xlsx", package("xl/sharedStrings.xml", sst("<si><t>amber sheet evidence</t></si>"))),
            (".xlsx", package("xl/sharedStrings.xml", sst("<si><t>R&amp;D &lt;b&gt; &quot;q&quot;</t></si>"))),
            (".xlsx", package("xl/sharedStrings.xml", sst('<si><t xml:space="preserve">  padded  </t></si><si><r><t>Hel</t></r><r><t>lo</t></r></si>'))),
            (".xlsx", package("xl/sharedStrings.xml", sst("<si><t><![CDATA[kept]]></t></si>"))),
            (".pptx", package("ppt/slides/slide1.xml", '<a:p xmlns:a="u"><a:t>amber slide evidence</a:t></a:p>')),
            (".docx", package("word/document.xml", '<w:p xmlns:w="u"><w:t>Board &amp; packet</w:t></w:p>')),
            (".xlsx", b"not a zip"), (".docx", b""), (".txt", package("word/document.xml", "<x/>")),
        ]

    def test_ooxml_takes_an_in_memory_file_with_a_suffix_and_gives_the_old_answer_exactly(self):
        module, reference = extractor(), self.reference()
        for suffix, raw in self.inputs():
            self.assertEqual(module._ooxml(self.snapshot(raw, suffix)), reference(self.snapshot(raw, suffix)),
                             (suffix, raw[:40]))

    def test_ooxml_takes_a_real_path_and_gives_the_old_answer_exactly(self):
        module, reference = extractor(), self.reference()
        folder = Path(tempfile.mkdtemp(prefix="reach-"))
        self.addCleanup(shutil.rmtree, folder, True)
        for number, (suffix, raw) in enumerate(self.inputs()):
            path = folder / f"f{number}{suffix}"
            path.write_bytes(raw)
            self.assertEqual(module._ooxml(path), reference(path), (suffix, raw[:40]))

    def test_the_entities_the_reach_documents_keep_the_extractors_spelling(self):
        module = extractor()
        raw = self.inputs()[1][1]
        self.assertEqual(module._ooxml(self.snapshot(raw, ".xlsx")), "R&amp;D &lt;b&gt; &quot;q&quot;")

    def test_the_filing_reader_is_a_function_of_its_own_with_the_hardening(self):
        module = extractor()
        self.assertIsNot(module._plain_text, module._ooxml)
        raw = self.inputs()[1][1]
        folder = Path(tempfile.mkdtemp(prefix="plain-"))
        self.addCleanup(shutil.rmtree, folder, True)
        path = folder / "book.xlsx"
        path.write_bytes(raw)
        self.assertEqual(module._plain_text(path), "R&D <b> \"q\"")   # the parser reads what the label IS


    def test_the_extractor_reads_through_the_hardened_reader_and_never_blocks_on_a_pipe_or_device(self):
        """The two readers are two callers: `_extract` (the filing, `sync`) must use the hardened one, with the bytes of
        a workbook read as the parser reads them, and must not block on what is not a file."""
        module = extractor()
        folder = Path(tempfile.mkdtemp(prefix="plain2-"))
        self.addCleanup(shutil.rmtree, folder, True)
        book = folder / "book.xlsx"
        book.write_bytes(self.inputs()[1][1])
        pipe = folder / "pipe.docx"
        os.mkfifo(pipe)
        device = folder / "device.docx"
        device.symlink_to("/dev/zero")
        signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(AssertionError("blocked on a pipe or device")))
        signal.alarm(15)
        self.addCleanup(signal.alarm, 0)
        with mock.patch.object(module, "_mdimport", lambda _p: None):
            status, text, _ran, _cut = module._extract(book)
            self.assertEqual(text, 'R&D <b> "q"', "the filing's reader decodes labels as the parser reads them")
            for path in (pipe, device):
                self.assertEqual(module._plain_text(path), "", path.name)
                self.assertNotEqual(module._extract(path)[0], "ok", path.name)

class TheLabelsAreReadWithinBoundsAndNeverAssumed(unittest.TestCase):
    """Independent read 6 (the round 5 report): the labels reader had no shared bound; a workbook read complete when its
    labels were never read; the zip's own directory was loaded before the part count was checked; a zip the library
    refuses read as "not a workbook"; a sheet could be named by the workbook and be of any type or root."""

    def sst(self, inner, declaration='encoding="UTF-8"'):
        return (f'<?xml version="1.0" {declaration}?><sst xmlns="{NS_MAIN}">{inner}</sst>').encode("utf-8")

    def sheet(self, cells):
        return CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData><row r="1">{cells}</row></sheetData></worksheet>'

    def book(self, data):
        folder = Path(tempfile.mkdtemp(prefix="labels-"))
        self.addCleanup(shutil.rmtree, folder, True)
        path = folder / "book.xlsx"
        path.write_bytes(data)
        return path

    SHARED_CELL = '<c r="A1" t="s"><v>0</v></c>'

    def test_a_huge_label_is_collected_only_up_to_the_text_limit(self):
        import tracemalloc
        module = extractor()
        path = self.book(xlsx_with_part("xl/sharedStrings.xml", self.sst("<si><t>" + "x" * (6 * 1024 * 1024) + "</t></si>")))
        with mock.patch.object(module, "MAX_CHARS", 1024 * 1024):
            tracemalloc.start()
            try:
                text = module._plain_text(path)
                _now, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
        self.assertGreater(len(text), 1024 * 1024, "it must be longer than the limit, so the extractor records a cut")
        self.assertLess(len(text), 3 * 1024 * 1024, "it was collected whole")
        self.assertLess(peak, 12 * 1024 * 1024)

    def test_a_workbook_whose_labels_cannot_be_read_is_not_complete(self):
        module = extractor()
        data = xlsx_with_parts({"xl/worksheets/sheet1.xml": self.sheet(self.SHARED_CELL),
                                "xl/sharedStrings.xml": self.sst("<si><t>" + "x" * (2 * 1024 * 1024) + "</t></si>")})
        with mock.patch.object(module, "MAX_SHEET_BYTES", 1024 * 1024):
            reason = module.incompleteness(".xlsx", data, "Actuals")
        self.assertIsNotNone(reason)
        self.assertIn("was not checked", reason)

    def test_cells_that_point_at_labels_with_no_labels_part_are_not_complete(self):
        module = extractor()
        data = xlsx_with_parts({"xl/worksheets/sheet1.xml": self.sheet(self.SHARED_CELL)})
        import zipfile as _zip
        source = _zip.ZipFile(io.BytesIO(data))
        out = io.BytesIO()
        with _zip.ZipFile(out, "w") as z:
            for info in source.infolist():
                if info.filename != "xl/sharedStrings.xml":
                    z.writestr(info, source.read(info.filename))
        reason = module.incompleteness(".xlsx", out.getvalue(), "Actuals")
        self.assertIsNotNone(reason)
        self.assertIn("labels", reason)
        # control: with the labels part there, the same cells are fine
        self.assertIsNone(module.incompleteness(".xlsx", xlsx_with_parts({
            "xl/worksheets/sheet1.xml": self.sheet(self.SHARED_CELL), "xl/sharedStrings.xml": self.sst("<si><t>A</t></si>")}),
            "Actuals"))

    def test_a_sheet_the_workbook_lists_is_read_as_one_whatever_its_type_or_root(self):
        module = extractor()
        blob = CT + '<foo><sheetData><row r="1"><c r="B1"><v>42</v></c></row></sheetData></foo>'
        book = lambda ids: (CT + '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                            + "".join(f'<sheet name="S{n}" sheetId="{n}" r:id="{rid}"/>' for n, rid in enumerate(ids, 1))
                            + '</sheets></workbook>')
        rels = lambda kind: (CT + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                             f'<Relationship Id="rId1" Type="{kind}" Target="data/blob.bin"/></Relationships>')
        for label, parts in {
            "a relationship of another type": {"xl/workbook.xml": book(["rId1"]), "xl/_rels/workbook.xml.rels":
                                               rels("http://example.com/other"), "xl/data/blob.bin": blob},
        }.items():
            reason = module.incompleteness(".xlsx", xlsx_with_parts(parts), "Actuals")
            self.assertIsNotNone(reason, label)
            self.assertIn("1 value cell", reason, label)
        unlisted = {"xl/workbook.xml": book([]), "xl/_rels/workbook.xml.rels": rels("http://example.com/other"),
                    "xl/data/blob.bin": blob}
        self.assertIsNone(module.incompleteness(".xlsx", xlsx_with_parts(unlisted), "Actuals"),
                          "control: a part nothing lists and nothing declares is not a sheet")

    def test_a_zip_the_library_refuses_is_not_called_a_non_workbook(self):
        import zipfile as _zip
        module = extractor()
        buffer = io.BytesIO()
        with _zip.ZipFile(buffer, "w") as z:
            z.writestr("xl/worksheets/sheet1.xml", self.sheet('<c r="B1"><v>42</v></c>'))
            info = _zip.ZipInfo("aaaaaaa.xml")
            info.flag_bits |= 0x800
            z.writestr(info, "<x/>")
        raw = buffer.getvalue().replace(b"aaaaaaa.xml", b"\xff\xfe\xfda.xml")
        with self.assertRaises(Exception):
            _zip.ZipFile(io.BytesIO(raw))
        reason = module.incompleteness(".xlsx", raw, "Actuals")
        self.assertIsNotNone(reason)
        self.assertIn("could not be read", reason)
        self.assertIsNone(module.incompleteness(".xlsx", b"this is not a zip file at all", "Actuals"))

    def test_the_sheet_allowance_keeps_the_worst_case_near_ten_seconds(self):
        self.assertLessEqual(extractor().MAX_SHEET_BYTES, 64 * 1024 * 1024)


class TheEarlyStopOfTheLabelsIsCountedInWhatIsEmittedAndShowsAsACut(TheLabelsAreReadWithinBoundsAndNeverAssumed):
    """Argus A230, 4313: the stop counted raw characters (padding a label's text is stripped of), so real labels were
    dropped while the text stayed under the limit and read as whole. The stop is counted in what is emitted, and any
    stop that still happens is a CUT the extractor records, never a quiet loss."""

    def padded(self, labels, final="FINALINVOICE"):
        items = "".join(f'<si><t xml:space="preserve">   {label}   </t></si>' for label in labels)
        return self.sst(items + f"<si><t>{final}</t></si>")

    def read(self, sst, cap, mdimport=None):
        """The plain reader's labels through `_extract`, as slice 2 set the rule. Since slice 3 the cell reader reads a
        workbook first; it is set aside here (as for a file it does not take) so this rule is still what is tested."""
        module = extractor()
        path = self.book(xlsx_with_parts({"xl/worksheets/sheet1.xml": self.sheet('<c r="A1" t="s"><v>0</v></c>'),
                                          "xl/sharedStrings.xml": sst}))
        with mock.patch.object(module, "MAX_CHARS", cap), mock.patch.object(module, "_mdimport", lambda _p: None), \
                mock.patch.object(module, "_cell_text", lambda _p: None):
            return module._extract(path)

    def test_padding_that_is_stripped_does_not_use_up_the_limit(self):
        labels = ["A long label for the invoice"] * 50          # 29 emitted each, 35 raw each
        status, text, _ran, cut = self.read(self.padded(labels), cap=1500)   # 50 x 29 + 13 < 1500 < 50 x 35
        self.assertFalse(cut, "everything fit")
        self.assertEqual(status, "ok")
        self.assertIn("FINALINVOICE", text, "the last label was dropped while the text read as whole")
        self.assertEqual(text.count("A long label for the invoice"), 50)

    def test_labels_that_really_exceed_the_limit_are_a_recorded_cut(self):
        labels = ["A long label for the invoice"] * 100
        status, text, _ran, cut = self.read(self.padded(labels), cap=1500)
        self.assertTrue(cut, "labels were dropped and nothing said so")
        self.assertNotIn("FINALINVOICE", text)

    def test_a_flood_of_padding_after_some_labels_is_a_recorded_cut_not_a_quiet_loss(self):
        flood = " " * 40000
        sst = self.sst(f'<si><t>First</t></si><si><t>Second</t></si><si><t xml:space="preserve">{flood}</t></si>'
                       '<si><t>FINALINVOICE</t></si>')
        status, text, _ran, cut = self.read(sst, cap=1500)
        self.assertTrue(cut, "labels were left out and the text read as whole")
        self.assertIn("First", text)
        self.assertNotIn("FINALINVOICE", text)

    def test_a_flood_of_padding_and_nothing_else_is_not_read_as_a_whole_text(self):
        flood = " " * 40000
        sst = self.sst(f'<si><t xml:space="preserve">{flood}</t></si><si><t>FINALINVOICE</t></si>')
        status, text, _ran, cut = self.read(sst, cap=1500)
        self.assertTrue(cut or "FINALINVOICE" in text or status != "ok", (status, cut))

    def test_the_flood_costs_a_fixed_amount(self):
        import tracemalloc
        flood = " " * (20 * 1024 * 1024)
        sst = self.sst(f'<si><t xml:space="preserve">{flood}</t></si><si><t>FINALINVOICE</t></si>')
        tracemalloc.start()
        try:
            self.read(sst, cap=1024 * 1024)
            _now, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 40 * 1024 * 1024)


for _name in [n for n in dir(TheLabelsAreReadWithinBoundsAndNeverAssumed) if n.startswith("test_")]:
    setattr(TheEarlyStopOfTheLabelsIsCountedInWhatIsEmittedAndShowsAsACut, _name, None)


class ASheetIsScannedInConstantMemoryAndWhereverTheWorkbookNamesIt(unittest.TestCase):
    """Independent read 3, D4 and D5."""

    NUMBER = '<c r="B3"><v>8100000</v></c>'

    def sheet(self, cells):
        return CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData><row r="1">{cells}</row></sheetData></worksheet>'

    def test_scanning_does_not_hold_a_record_of_every_cell(self):
        import tracemalloc
        data = xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet("<c/>" * 500000))
        tracemalloc.start()
        try:
            reason = extractor().incompleteness(".xlsx", data, "Actuals")
            _now, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertIsNone(reason)
        self.assertLess(peak, 20 * 1024 * 1024, f"peak {peak / 1048576:.0f} MiB for 500,000 cells")

    def test_the_size_bound_is_for_every_sheet_together(self):
        module = extractor()
        filler = " " * (400 * 1024)
        data = xlsx_with_parts({f"xl/worksheets/sheet{n}.xml": self.sheet("<c/>" + filler) for n in (1, 2, 3)})
        with mock.patch.object(module, "MAX_SHEET_BYTES", 1024 * 1024):
            reason = module.incompleteness(".xlsx", data, "Actuals")
        self.assertIsNotNone(reason, "three sheets of 400 KiB are more than 1 MiB together")
        self.assertIn("larger than 1 MiB", reason)
        with mock.patch.object(module, "MAX_SHEET_BYTES", 4 * 1024 * 1024):
            self.assertIsNone(module.incompleteness(".xlsx", data, "Actuals"))

    def test_a_sheet_the_workbook_relationships_name_is_scanned_wherever_it_is(self):
        module = extractor()
        rels = (CT + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'worksheet" Target="data/plan.xml"/></Relationships>')
        data = xlsx_with_parts({"xl/_rels/workbook.xml.rels": rels, "xl/data/plan.xml": self.sheet(self.NUMBER)})
        reason = module.incompleteness(".xlsx", data, "Actuals")
        self.assertIsNotNone(reason)
        self.assertIn("1 value cell on 1 of 3 sheets", reason)

    def test_a_sheet_in_a_subfolder_or_under_a_backslash_name_is_scanned(self):
        module = extractor()
        for name in ("xl/worksheets/deeper/sheet9.xml", "xl\\worksheets\\sheet9.xml"):
            reason = module.incompleteness(".xlsx", xlsx_with_parts({name: self.sheet(self.NUMBER)}), "Actuals")
            self.assertIsNotNone(reason, name)
            self.assertIn("1 value cell", reason, name)

    def test_a_value_written_as_cdata_or_beside_a_comment_is_a_value(self):
        module = extractor()
        for cell in ('<c r="B3"><v><![CDATA[8100000]]></v></c>', '<c r="B3"><v><!-- saved -->8100000</v></c>',
                     '<c r="B3" t="inlineStr"><is><t><![CDATA[words]]></t></is></c>'):
            reason = module.incompleteness(".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet(cell)),
                                           "Actuals")
            self.assertIsNotNone(reason, cell)
            self.assertIn("1 value cell", reason, cell)
        self.assertIsNone(module.incompleteness(
            ".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet('<c r="B3"><v></v></c>')), "Actuals"))


class ScanningACellSheetCostsInProportionToItsSize(unittest.TestCase):
    """Independent read 2, finding 2: a sheet of 32,000 unclosed cells took one `continue` 88 seconds."""

    def sheet(self, cells):
        return CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData>' + cells + '</sheetData></worksheet>'

    def timed(self, data):
        started = time.monotonic()
        reason = extractor().incompleteness(".xlsx", data, "Actuals")
        return reason, time.monotonic() - started

    def test_unclosed_cells_are_scanned_in_linear_time(self):
        reason, took = self.timed(xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet('<c r="A1">x ' * 128000)))
        self.assertLess(took, 5, f"128,000 unclosed cells took {took:.1f}s")
        self.assertIn("was not checked", reason or "", "XML that is not well formed is not complete")

    def test_opening_tags_that_never_end_are_scanned_in_linear_time(self):
        reason, took = self.timed(xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet('<c r="A1" ' * 60000)))
        self.assertLess(took, 5, f"60,000 never-ending tags took {took:.1f}s")

    def test_inline_strings_with_no_text_are_scanned_in_linear_time(self):
        reason, took = self.timed(xlsx_with_part("xl/worksheets/sheet1.xml",
                                                 self.sheet('<c r="A1" t="inlineStr"><is><r>' * 30000)))
        self.assertLess(took, 5, f"30,000 empty inline strings took {took:.1f}s")

    def test_a_cell_in_a_macro_sheet_or_a_sheet_named_in_capitals_is_a_value_cell(self):
        value = self.sheet('<c r="A1"><v>42</v></c>')
        for name in ("xl/macrosheets/sheet3.xml", "xl/worksheets/SHEET9.XML"):
            reason, _took = self.timed(xlsx_with_part(name, value))
            self.assertIsNotNone(reason, name)
            self.assertIn("1 value cell on 1 of 3 sheets", reason, name)

    def test_a_sheet_larger_than_the_bound_is_said_not_checked_and_never_read_whole(self):
        module = extractor()
        value = self.sheet('<c r="A1"><v>42</v></c>' + " " * (1024 * 1024))
        with mock.patch.object(module, "MAX_SHEET_BYTES", 1024 * 1024):
            reason = module.incompleteness(".xlsx", xlsx_with_part("xl/worksheets/sheet1.xml", value), "Actuals")
        self.assertIsNotNone(reason)
        self.assertIn("larger than 1 MiB", reason)
        self.assertIn("was not checked", reason)

    def test_each_kind_of_cell_still_counts_after_the_rewrite(self):
        module = extractor()
        for body in ('<c r="A1"><v>42</v></c>', '<c r="A1" t="b"><v>1</v></c>', '<c r="A1" t="e"><v>#N/A</v></c>',
                     '<c r="A1" t="inlineStr"><is><t>words</t></is></c>',
                     '<c r="A1" t="inlineStr"><is><r><t>words</t></r></is></c>',
                     '<x:c r="A1"><x:v>7</x:v></x:c>'):
            data = xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet(body))
            self.assertIn("1 value cell", module.incompleteness(".xlsx", data, "Actuals") or "", body)
        for body in ('<c r="A1"/>', '<c r="A1" t="s"><v>0</v></c>', '<c r="A1"><v></v></c>',
                     '<c r="A1" t="inlineStr"><is><t></t></is></c>', '<c r="A1" s="3"></c>'):
            data = xlsx_with_part("xl/worksheets/sheet1.xml", self.sheet(body))
            self.assertIsNone(module.incompleteness(".xlsx", data, "Actuals"), body)


class ElevenSources(_ReadStudio):
    def test_the_bound_of_ten_the_hidden_count_and_the_closing_line_are_right_after_the_read(self):
        files = {f"note {i:02d}.docx": docx_bytes(f"Invented note {i}.") for i in range(1, 12)}
        receipt, uids = self.route("continue", files, {"note 03.docx": {"raise": "stopped"}})
        lines = self.check_lines(receipt)
        self.assertEqual(len(lines), 11, receipt)  # ten source lines, then the closing line
        self.assertEqual(lines[-1], f"{MORE_PREFIX} 1 more filed sources are marked and not listed here; list every "
                                    f"unchecked source with: python3 vault/tools/tropo-project.py decisions {PROJECT} "
                                    f"check --unchecked --as {ACTOR}", receipt)
        shown = [uid for uid in uids.values() if any(f" {uid} " in line for line in lines[:-1])]
        self.assertEqual(len(shown), 10)
        hidden = [uid for uid in uids.values() if uid not in shown]
        self.assertEqual(len(hidden), 1)
        self.assertEqual(self.state(hidden[0]), "unchecked", "the hidden source was not read")
        failed = uids["note 03.docx"]
        for uid in shown:
            if uid == failed:
                self.assertIn("could not be read after filing", self.line_of(receipt, uid))
                self.assertEqual(self.state(uid), "text-unreadable")
            else:
                self.assert_ready(receipt, uid)
        self.assertNotIn("is text-unreadable: its text cannot be read yet", receipt, "a birth line was left")
        self.assertIn("10 ready to check", self.summary(receipt))

    def test_a_line_the_receipt_does_not_hold_is_reported_not_skipped(self):
        from lib import project_check, read_after_filing
        tally = project_check.Tally(pass_closes=True)
        filing = project_check.Filing(self.root, PROJECT, ACTOR, tally=tally)
        self.plant(INBOX + "/x.docx", docx_bytes())
        self.run_activation("R1", {"x.docx": {"raise": "no"}})
        uid = self.uid_at(INBOX + "/x.docx")
        text = filing.text_for(uid, project_check.UNREADABLE)
        tally.lines.append(text)
        tally.unread.append(project_check.Unread(uid, self.root / INBOX / "x.docx", filing, text))
        with mock.patch.object(extractor(), "_mdimport", lambda _p: DEFAULT_TEXT.format(name="x.docx")):
            done = read_after_filing.after_filing(self.root, tally, ACTOR, ACTOR, receipt="a receipt without it")
        self.assertEqual(self.state(uid), "unchecked")
        self.assertEqual(len(done.problems), 1, done.problems)
        self.assertIn("found 0 times", done.problems[0])
        self.assertTrue(any("found 0 times" in line for line in done.lines()))


# ==================================================================================================================== #
# The real Spotlight (macOS only)                                                                                      #
# ==================================================================================================================== #

@unittest.skipUnless(sys.platform == "darwin" and shutil.which("mdimport") and shutil.which("textutil"),
                     "needs macOS Spotlight and textutil")
class RealSpotlight(_ReadStudio):
    def test_a_real_rtf_and_docx_are_ready_after_one_continue(self):
        source = self.scratch / "src.txt"
        source.write_text('Board packet: revenue was "8,100,000"; costs fell. Café owner — €9.4m target.\n')
        for kind, name in (("rtf", "notes.rtf"), ("docx", "packet.docx")):
            subprocess.run(["textutil", "-convert", kind, str(source), "-output", str(self.root / INBOX / name)],
                           check=True, capture_output=True)
        done = bring_tests.cli(self.root, "continue", PROJECT, actor=ACTOR, timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        for name in ("notes.rtf", "packet.docx"):
            uid = self.uid_at(f"{INBOX}/{name}")
            self.assert_ready(done.stdout, uid)
            self.assertIn("Café owner", self.cache(uid)["text"])


class TheBoardSaysSoWhenAFileHoldsNoText(_ReadStudio):
    """v1.107 follow-up, line 4 of f015a2ba031c. A scan has no text layer: it was read, nothing was found, and `sync` can
    never change that. `continue` said so; the board and the worksheet still promised that `sync` would read it. Found
    on a real v1.106.0 box upgraded to the landed slice 3 (22 Dec)."""

    PROMISE = "extracts its text it can be checked"
    SAID = "no text was found in it"

    def scan(self):
        # Spotlight READ it and found nothing (text ""), which is not Spotlight failing to answer (text None).
        receipt, uids = self.route("continue", {"scan.pdf": FIVE["brief.pdf"]}, {"scan.pdf": {"text": ""}})
        uid = uids["scan.pdf"]
        self.assertEqual((self.cache(uid) or {}).get("status"), "empty", "the premise: the reading came back empty")
        self.assertEqual(self.state(uid), "text-unreadable")
        return uid

    def test_the_board_does_not_promise_that_sync_will_read_a_scan(self):
        uid = self.scan()
        board = "\n".join(self.board(uid))
        self.assertIn("scan.pdf", board)
        self.assertIn(self.SAID, board)
        self.assertNotIn(self.PROMISE, board)
        mine = [line for line in board.splitlines() if uid in line]
        self.assertEqual(len(mine), 1, board)
        self.assertNotIn("cannot be read yet", mine[0])  # "yet" says it will come; the section heading is not its line

    def test_the_worksheet_says_the_same(self):
        uid = self.scan()
        code, text = self.worksheet("--source", uid)
        self.assertNotEqual(code, 0, text)
        self.assertIn(self.SAID, text)
        self.assertNotIn(self.PROMISE, text)

    def test_a_file_nobody_has_read_yet_keeps_the_old_advice(self):
        """The control: no reading is not an empty reading. Delete the cache record and the promise comes back."""
        uid = self.scan()
        (self.root / ".tropo-studio/extract-cache" / f"{uid}.json").unlink()
        board = "\n".join(self.board(uid))
        self.assertIn(self.PROMISE, board)
        self.assertNotIn(self.SAID, board)

    def test_a_file_that_was_read_and_has_text_is_not_called_empty(self):
        """The mirror: a reading with text is never the empty sentence, whatever else the board says of it."""
        receipt, uids = self.route("continue", {"packet.docx": FIVE["packet.docx"]})
        uid = uids["packet.docx"]
        self.assertEqual(self.state(uid), "unchecked")
        self.assertNotIn(self.SAID, "\n".join(self.board(uid)))


if __name__ == "__main__":
    unittest.main()
