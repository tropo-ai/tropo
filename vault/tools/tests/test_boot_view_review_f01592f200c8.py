"""f01592f200c8 (Agent Lifecycle v4 slice 1), review round B: the boot view's internals after
argus-a209's pre-gate review of steps 1-4 and 6 (sa.skeptic 288, findings 2, 3, 6, 7 and the first
bullet of 10). One class per item; each has a declared control in
acceptance_control_boot_view_review_f01592f200c8.py.

  OperationsDegradesAlone      finding 2 (AC11, AC4): a missing or unreadable source, an invalid byte
                               or a malformed journal row degrades Operations, and only Operations
  ByteVerbatimAssembly         finding 6 (AC8, AC1), task f015f9f14609: split at "\\n" only, keep
                               trailing newlines, so a verbatim text is in view.text byte for byte
  IdentityTextsByteVerbatim    finding 6 in lib/boot_identity: the same through identity_texts
  PointerLocatesItsSource      finding 7 (AC8, AC7): the long-line pointer names its file and line,
                               and the dropped section is in Omitted
  RecentActivityCounted        finding 3 (AC7, AC3), as A209 downgraded it: recent events the view
                               does not print are counted in Omitted; the 500-character cut is said
  ChainedSyncJournal           finding 10, first bullet (AC4): the real `tropo-boot-run.py sync`
                               writes the journal row and the real builder reads it

Run with PYTHONPATH unset:
  python3 -B vault/tools/tests/test_boot_view_review_f01592f200c8.py -v
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import boot_identity as bi  # noqa: E402
from lib import boot_view as bv  # noqa: E402

RUN = "playbook-runs/agent-activation-sage-G2-2026-10-03"
JOURNAL = RUN + "/run.jsonl"
LINEAGE_REL = "agents/sage/lineage.jsonl"
LETTER_REL = "agents/sage/transfers/G1.md"
MEMORY_REL = "agents/sage/.tropo-capsule/memory/agent-memory.md"
STUDIO_REL = ".tropo-studio/memory/memory-current.md"
ENTRY_REL = "vault/agents/cccc0001.md"
PACKET_COMMAND = "python3 vault/tools/tropo-orient.py --boot --as sage --generation G2 --packet"

LETTER = "# Letter from G1 to G2\n\nStart here: LETTER-TEXT.\n"
AGENT_MEMORY = "---\nagent: sage\n---\n\n# Sage memory\n\n## §Top-of-Mind\n\n1. a pin AGENT-PIN\n"
STUDIO_MEMORY = ("---\nscope: vault\n---\n\n# Vault-Level Memory\n\n"
                 "## Top-of-Mind (tier=current)\n\n- pin one\n- the last current pin CURRENT-LAST\n\n"
                 "## Topics (tier=topic)\n\n- topic pin TOPIC-PIN\n")
TOOLBELT_TEXT = "# Tropo Toolbelt\n\n- `tool` BELT-LINE\n"
SOUL = "You are Sage. " + "A real soul is longer than a stub. " * 20
LINEAGE = ('{"t": "born", "gen": "G1", "at": "2026-10-01T00:00:00Z", "by": "mike"}\n'
           '{"t": "retired", "gen": "G1", "at": "2026-10-02T00:00:00Z", "letter": "agents/sage/transfers/G1.md"}\n'
           '{"t": "born", "gen": "G2", "at": "2026-10-03T00:00:00Z", "by": "mike", "model": "a sleeve"}\n')

#: Every character str.splitlines() breaks a line at besides "\n".
BREAKS = {"CR": "\r", "VT": "\x0b", "FF": "\x0c", "FS": "\x1c", "GS": "\x1d", "RS": "\x1e",
          "NEL": "\x85", "LS": " ", "PS": " "}
LONG = "z" * 72001


def entry(charter="Sage reads sources. CHARTER-TEXT", ext="Boot extension body. EXT-TEXT",
          preamble="*the entry's preamble*"):
    return ("---\nuid: cccc0001\ntype: agent\n---\n\n# Sage — Unified Agent Entry\n\n{}\n\n---\n\n"
            "## §Charter\n\n{}\n\n---\n\n## §Soul\n\n{}\n\n---\n\n## §Boot-Extension\n\n{}\n\n---\n\n"
            "## §Status-Notes\n\n**G9 RETIRED.** NOTES-TEXT\n\n## §Lineage\n\nLINEAGE-TEXT\n"
            ).format(preamble, charter, SOUL, ext)


def write(root: Path, rel: str, text) -> None:
    """Bytes as given: nothing on the way to disk translates a line end."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)


def studio(tmp: Path, *, letter=LETTER, agent_memory=AGENT_MEMORY, studio_memory=STUDIO_MEMORY,
           toolbelt=TOOLBELT_TEXT, lineage=LINEAGE, journal=(), entry_text=None) -> Path:
    root = Path(tempfile.mkdtemp(dir=str(tmp)))
    write(root, "agents/sage/sage-activation.md", "---\nagent_uid: cccc0001\n---\n\n# Sage — Activation\n")
    write(root, ENTRY_REL, entry() if entry_text is None else entry_text)
    write(root, LINEAGE_REL, lineage)
    write(root, LETTER_REL, letter)
    write(root, MEMORY_REL, agent_memory)
    write(root, STUDIO_REL, studio_memory)
    write(root, ".tropo/toolbelt.md", toolbelt)
    write(root, JOURNAL, "".join(json.dumps(row) + "\n" for row in journal))
    return root


def packet(letter=LETTER, *, assigned=None, events=None, agent="sage", generation="G2", predecessor="G1"):
    """A boot packet in the dict shape tropo-orient prints, as small as the view reads."""
    if letter is None:
        resolved = {"status": "no-predecessor"}
    else:
        resolved = {"status": "available", "basis": "lineage-letter-field", "path": LETTER_REL,
                    "sha256": hashlib.sha256(letter.encode("utf-8")).hexdigest()}
    events = list(events or [])
    return {"packet_version": 1, "observations": {},
            "evidence": {"schema_version": 1, "viewer": {"principal_uid": "p1"}, "snapshot": {"identity": "s"},
                         "inventory": [], "blocks": [],
                         "activity": {"status": "complete", "events": events, "count": len(events)},
                         "current_boot": {
                             "agent": agent, "generation": generation, "predecessor_generation": predecessor,
                             "letter": resolved,
                             "working_position": {"outcome": "found", "uid": "f015aaaaaaaa", "open_count": 1,
                                                  "cap": 20, "omitted": 0,
                                                  "rows": [{"item_id": "r1", "item_status": "active",
                                                            "item_text": "do the thing", "item_record": None,
                                                            "record": None}]},
                             "open_work": [], "assigned_work": assigned or [], "diagnostics": [],
                             "current_inventory_status": "complete",
                             "activity_scope": {"work": [], "addressed": ["p1"], "unreadable_agent_records": []}}}}


class _ViewCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bootview-review-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, root, pkt=None, run=RUN):
        return bv.build(root, pkt or packet(), agent="sage", generation="G2", activation_run=run)

    def section(self, view, name):
        return bv.sections_of(view.text)[name]

    def degraded_read(self, view, name):
        """What the section's DEGRADED line tells the reader to read."""
        head = self.section(view, name).split("\n")[3]
        self.assertIn("DEGRADED: read ", head, "{} is not degraded: {}".format(name, head))
        return head.split("DEGRADED: read ", 1)[1].rstrip("*")


# --------------------------------------------------------------------------- item 1

ROW1 = {"event": "operation_outcome", "operation": "sync", "attempt": 1, "exit": 1, "outcome": "fetch-failed",
        "detail": "ff-pull: fetch failed (offline?)"}
ROW2 = {"event": "operation_outcome", "operation": "sync", "attempt": 2, "exit": 0, "outcome": "fast-forwarded",
        "detail": "ff-pull: fast-forwarded 2"}


class OperationsDegradesAlone(_ViewCase):
    """Finding 2 (AC11, AC4): Operations degrades, alone, naming the file to read, when its lineage is
    missing or unreadable, when a named run's journal is missing or unreadable, or when a journal row
    does not parse. An absent birth line in a readable lineage is stated, not degraded; no run named
    keeps today's statement."""

    def assertOperationsAlone(self, view, path, also=()):
        """`also`: a section that reads the same failed file itself and so degrades on its own."""
        self.assertIn("Operations", view.degraded_sections)
        self.assertEqual(sorted(("Operations",) + tuple(also)), sorted(view.degraded_sections),
                         "another section degraded with it")
        self.assertEqual("degraded", view.status)
        self.assertIn("status: degraded", view.text)
        self.assertIn(path, self.degraded_read(view, "Operations"))

    def test_the_fixture_view_is_complete(self):
        view = self.build(studio(self.tmp, journal=[ROW1, ROW2]))
        self.assertEqual(([], "complete"), (view.degraded_sections, view.status))
        self.assertIn("sync: fast-forwarded at attempt 2", self.section(view, "Operations"))

    def test_an_invalid_byte_in_the_journal_degrades_operations_alone(self):
        root = studio(self.tmp, journal=[ROW1, ROW2])
        with open(root / JOURNAL, "ab") as handle:
            handle.write(b"\xff")
        view = self.build(root)
        self.assertOperationsAlone(view, JOURNAL)
        self.assertIn("unreadable", self.section(view, "Operations"))
        self.assertNotIn("not journaled in this run", self.section(view, "Operations"))

    def test_a_named_run_whose_journal_is_missing_degrades(self):
        root = studio(self.tmp)
        (root / JOURNAL).unlink()
        view = self.build(root)
        self.assertOperationsAlone(view, JOURNAL)
        self.assertIn("absent", self.section(view, "Operations"))

    def test_a_missing_or_unreadable_lineage_degrades(self):
        """Next work reads the lineage too (the bounded view's recent window starts at the
        predecessor's birth, through lifecycle_target.rows, which raises on an unreadable file),
        so an UNREADABLE lineage degrades it as well, by its own read; a missing one does not."""
        for kind, also in (("missing", ()), ("unreadable", ("Next work",))):
            with self.subTest(lineage=kind):
                root = studio(self.tmp, journal=[ROW1])
                if kind == "missing":
                    (root / LINEAGE_REL).unlink()
                else:
                    (root / LINEAGE_REL).write_bytes(LINEAGE.encode() + b"\xff\xfe")
                view = self.build(root)
                self.assertOperationsAlone(view, LINEAGE_REL, also)
                self.assertNotIn("birth: unknown (no born line", self.section(view, "Operations"))

    def test_a_row_that_does_not_parse_degrades_and_says_how_many(self):
        """Attempt 2 is the final outcome; when its row is malformed, attempt 1 must not read as final."""
        root = studio(self.tmp, journal=[ROW1])
        with open(root / JOURNAL, "ab") as handle:
            handle.write(b'{"event": "operation_outcome", "operation": "sync", "attempt": 2, "outc\n\n')
        view = self.build(root)
        self.assertOperationsAlone(view, JOURNAL)
        ops = self.section(view, "Operations")
        self.assertIn("1 row(s) of {} did not parse".format(JOURNAL), ops)

    def test_blank_lines_are_not_rows(self):
        root = studio(self.tmp, journal=[ROW1])
        with open(root / JOURNAL, "ab") as handle:
            handle.write(b"\n   \n")
        view = self.build(root)
        self.assertEqual([], view.degraded_sections)

    def test_a_birth_absent_from_a_readable_lineage_is_stated_not_degraded(self):
        lineage = "".join(LINEAGE.splitlines(keepends=True)[:2])
        view = self.build(studio(self.tmp, lineage=lineage, journal=[ROW1]))
        self.assertIn("birth: unknown (no born line for G2 in {})".format(LINEAGE_REL),
                      self.section(view, "Operations"))
        self.assertEqual([], view.degraded_sections)

    def test_no_run_named_keeps_todays_statement(self):
        view = self.build(studio(self.tmp), run=None)
        self.assertIn("run journal: unknown (no activation run named)", self.section(view, "Operations"))
        self.assertEqual([], view.degraded_sections)


# --------------------------------------------------------------------------- item 2

class ByteVerbatimAssembly(_ViewCase):
    """Finding 6 (AC8, AC1), task f015f9f14609: every verbatim text is in view.text byte for byte.
    Lines split at "\\n" only; trailing newlines kept; a text without a final newline gains one."""

    def test_a_crlf_letter_is_in_the_view_byte_for_byte(self):
        letter = "a\r\nb\r\n"
        view = self.build(studio(self.tmp, letter=letter), packet(letter))
        self.assertIn(letter, view.text)
        self.assertIn(letter, self.section(view, "Letter"))
        self.assertNotIn("STALE", self.section(view, "Letter"))

    def test_every_line_breaking_character_survives_in_each_verbatim_section(self):
        for name, ch in BREAKS.items():
            with self.subTest(character=name):
                body = "first{0}second\nthird{0}\nfourth\n".format(ch)
                letter, memory, belt = "# Letter\n\n" + body, AGENT_MEMORY + body, TOOLBELT_TEXT + body
                view = self.build(studio(self.tmp, letter=letter, agent_memory=memory, toolbelt=belt),
                                  packet(letter))
                for label, text in (("Letter", letter), ("Memory", memory), ("Toolbelt", belt)):
                    self.assertIn(text, view.text, "{}: the {} text is not in the view verbatim".format(label, name))
                    self.assertIn(text, self.section(view, label))

    def test_trailing_newlines_are_kept_and_a_missing_one_is_added_once(self):
        mark = "<!-- tropo-boot-view section: Next work -->"
        for letter, placed in (("kept\n\n\n", "kept\n\n\n"), ("no final newline", "no final newline\n")):
            with self.subTest(letter=letter):
                view = self.build(studio(self.tmp, letter=letter), packet(letter))
                self.assertIn(placed + "\n" + mark, view.text)

    def test_the_top_of_mind_tier_is_not_cut_by_a_separator_before_a_heading(self):
        tier = "## Top-of-Mind (tier=current)\n\n- a pin ## Heading inside a line\n- TIER-LAST\n\n"
        memory = "---\nscope: vault\n---\n\n# Vault\n\n" + tier + "## Topics (tier=topic)\n\n- TOPIC-PIN\n"
        view = self.build(studio(self.tmp, studio_memory=memory))
        self.assertIn(tier, self.section(view, "Memory"))
        parts = {o["part"] for o in view.omitted if o["path"] == STUDIO_REL}
        self.assertEqual({"(frontmatter and title)", "## Topics (tier=topic)"}, parts)

    def test_a_journal_or_lineage_row_holding_a_raw_line_separator_is_one_row(self):
        """Operations only: Next work's own lineage read (lifecycle_target.rows) still splits with
        splitlines() and fails on this lineage; that is outside this round (see the report)."""
        row = dict(ROW1, detail="split here")
        lineage = LINEAGE.replace('"model": "a sleeve"}', '"model": "a sleeve", "notes": ["a b"]}')
        root = studio(self.tmp, lineage=lineage)
        write(root, JOURNAL, json.dumps(row, ensure_ascii=False) + "\n")
        view = self.build(root)
        ops = self.section(view, "Operations")
        self.assertIn("sync: fetch-failed at attempt 1", ops)
        self.assertIn("birth: G2 at 2026-10-03T00:00:00Z by mike, sleeve a sleeve; notes: a b", ops)
        self.assertNotIn("Operations", view.degraded_sections)


class IdentityTextsByteVerbatim(_ViewCase):
    """Finding 6 in lib/boot_identity (task f015f9f14609 sites 253 and 667, and the soul block at 724):
    the identity texts keep every byte inside a section, a separator before a heading-like text does
    not open a section, and the withheld parts' line numbers are the file's "\\n" lines. CR is in this
    class since A209's event 2150 and Metis's AC8 probe: boot_identity used to read with Path.read_text,
    whose newline translation turned CRLF and a lone CR into LF before the view saw a byte (task
    f015f9f14609). Every case here goes from a FILE on disk through identity_texts into the view."""

    def test_each_character_inside_a_section_reaches_the_texts_and_the_view(self):
        for name, ch in BREAKS.items():
            with self.subTest(character=name):
                charter = "Charter one{0}still one\nCharter two{0}still two".format(ch)
                ext = "Extension one{0}still one\nEXT-TEXT".format(ch)
                root = studio(self.tmp, entry_text=entry(charter=charter, ext=ext))
                texts = {s.name: s.text for s in bi.identity_texts(root, "sage").sections}
                self.assertIn(charter, texts["Charter"], name)
                self.assertIn(ext, texts["Boot-Extension"], name)
                view = self.build(root)
                for text in (charter, ext):
                    self.assertIn(text, self.section(view, "Identity"), name)

    def test_the_read_returns_the_files_own_bytes_for_lf_crlf_and_a_lone_cr(self):
        """Metis's probe at 293c42166, as a test: four files, four reads, byte for byte."""
        for label, raw in (("LF", b"first\nsecond\n"), ("CRLF", b"first\r\nsecond\r\n"),
                           ("lone CR", b"first\rsecond\n"), ("CR then CRLF", b"a\r\rb\r\n")):
            with self.subTest(case=label):
                path = self.tmp / "identity.md"
                path.write_bytes(raw)
                self.assertEqual(raw, bi._read(path).encode("utf-8"))

    def test_a_crlf_entry_keeps_every_carriage_return_and_still_finds_its_sections(self):
        lf = entry()
        crlf = lf.replace("\n", "\r\n")
        want = {s.name: s.text for s in bi.identity_texts(studio(self.tmp, entry_text=lf), "sage").sections}
        root = studio(self.tmp, entry_text=crlf)
        out = bi.identity_texts(root, "sage")
        got = {s.name: s.text for s in out.sections}
        self.assertEqual(sorted(want), sorted(got), "a CRLF entry lost a section it has in LF")
        for name in want:
            self.assertEqual(want[name].replace("\n", "\r\n"), got[name], name)
        self.assertIn("\r\n", got["Charter"])
        # The withheld parts are the file's own lines and bytes: the frontmatter is found, and so is §Status-Notes.
        front_bytes = len(crlf.split("\n---\r\n", 1)[0].encode("utf-8")) + len("\n---\r\n")
        self.assertEqual([front_bytes], [w["bytes"] for w in out.withheld if w["part"] == "frontmatter"],
                         "the CRLF frontmatter was not recognised as one")
        notes = [w for w in out.withheld if w["part"].startswith("§Status-Notes")]
        self.assertEqual(1, len(notes))
        self.assertEqual(crlf.encode("utf-8").split(b"\n").index("## §Status-Notes\r".encode("utf-8")) + 1,
                         notes[0]["line"])
        view = self.build(root)
        for name in ("Charter", "Boot-Extension"):
            self.assertIn(got[name], self.section(view, "Identity"), name)

    def test_a_lone_cr_inside_a_line_of_an_lf_entry_reaches_the_view(self):
        charter = "Charter one\rstill one\nCharter two"
        root = studio(self.tmp, entry_text=entry(charter=charter))
        texts = {s.name: s.text for s in bi.identity_texts(root, "sage").sections}
        self.assertIn(charter, texts["Charter"])
        self.assertIn(charter, self.section(self.build(root), "Identity"))

    def test_an_entry_whose_only_line_ends_are_lone_crs_is_unreadable_and_says_so(self):
        """Its lines are not "\\n" lines, so no heading can be found. Rewriting the bytes to find one was the
        old behaviour; the view now names the identity as unavailable and prints nothing it altered."""
        lone = entry().replace("\n", "\r")
        root = studio(self.tmp, entry_text=lone)
        out = bi.identity_texts(root, "sage")
        self.assertEqual([], out.sections)
        text = self.section(self.build(root), "Identity")
        self.assertNotIn("CHARTER-TEXT", text)
        self.assertIn("DEGRADED", text)

    def test_a_separator_before_a_section_heading_does_not_open_a_section(self):
        charter = "Sage reads sources. ## §Status-Notes quoted here, not a heading\nCHARTER-END"
        raw = entry(charter=charter, preamble="*pre\x0camble\x0cwith form feeds*")
        root = studio(self.tmp, entry_text=raw)
        out = bi.identity_texts(root, "sage")
        self.assertIn(charter, {s.name: s.text for s in out.sections}["Charter"])
        notes = [w for w in out.withheld if w["part"].startswith("§Status-Notes")]
        self.assertEqual(1, len(notes), [w["part"] for w in out.withheld])
        real = raw.encode("utf-8").split(b"\n").index("## §Status-Notes".encode("utf-8")) + 1
        self.assertEqual(real, notes[0]["line"])
        self.assertEqual("{} line {}".format(ENTRY_REL, real), notes[0]["read"])

    def test_a_shape_c_soul_block_keeps_a_line_holding_a_form_feed(self):
        block = 'soul:\n  role: "Research\x0clead"\n  voice: "Plain."\n'
        front = "---\nuid: dddd0001\ntype: charter\n" + block + "owner: Mike\n---\n"
        body = "\n# Sage — Charter\n\n## Identity\n\nYou are Sage. CHARTER-BODY\n"
        root = studio(self.tmp)
        write(root, "agents/sage/sage-charter.md", front + body)
        write(root, "agents/sage/sage-activation.md", "---\ncharter_file: agents/sage/sage-charter.md\n---\n")
        out = bi.identity_texts(root, "sage")
        self.assertEqual("C", out.shape)
        self.assertEqual(block, {s.name: s.text for s in out.sections}["Soul"])


# --------------------------------------------------------------------------- item 3

class PointerLocatesItsSource(_ViewCase):
    """Finding 7 (AC8, AC7): a single line longer than a part degrades its section to a pointer that
    names the file and the line in that file, and the dropped section is listed in Omitted with its
    path, bytes and how to read it."""

    def test_a_long_line_in_agent_memory_is_located_in_its_file_and_listed_in_omitted(self):
        memory = AGENT_MEMORY + "\n" + LONG + "\n- after the long line\n"
        line = memory.split("\n").index(LONG) + 1
        view = self.build(studio(self.tmp, agent_memory=memory))
        self.assertEqual(["Memory"], view.degraded_sections)
        section = self.section(view, "Memory")
        self.assertIn("72001 bytes (line {} of {})".format(line, MEMORY_REL), section)
        self.assertEqual(MEMORY_REL, self.degraded_read(view, "Memory"))
        rows = [o for o in view.omitted if o["path"] == MEMORY_REL]
        self.assertEqual(1, len(rows), view.omitted)
        self.assertEqual("{} line {}".format(MEMORY_REL, line), rows[0]["read"])
        self.assertEqual(len(memory.encode("utf-8")), rows[0]["bytes"])
        dropped_with_it = [o for o in view.omitted if o["path"] == STUDIO_REL and o["part"].startswith("Memory")]
        self.assertEqual(1, len(dropped_with_it), "the studio tier dropped with the section is not listed")
        self.assertIn("| {} |".format(MEMORY_REL), self.section(view, "Omitted"))
        self.assertNotIn("z" * 100, view.text)

    def test_a_long_line_in_the_boot_extension_is_located_in_the_entry(self):
        raw = entry(ext="Boot extension body.\n\n" + LONG)
        line = raw.split("\n").index(LONG) + 1
        view = self.build(studio(self.tmp, entry_text=raw))
        self.assertEqual(["Identity"], view.degraded_sections)
        self.assertIn("72001 bytes (line {} of {})".format(line, ENTRY_REL), self.section(view, "Identity"))
        reads = [o["read"] for o in view.omitted if o["path"] == ENTRY_REL and o["part"].startswith("Identity")]
        self.assertIn("{} line {}".format(ENTRY_REL, line), reads)
        self.assertEqual(3, len(reads), "Charter, Soul and Boot-Extension are each listed")

    def test_a_long_line_in_next_work_names_the_packet_and_its_command(self):
        assigned = [{"uid": "f015cccccccc", "title": LONG, "type": "task", "status": "new"}]
        view = self.build(studio(self.tmp), packet(assigned=assigned))
        self.assertEqual(["Next work"], view.degraded_sections)
        self.assertEqual(PACKET_COMMAND, self.degraded_read(view, "Next work"))
        rows = [o for o in view.omitted if o["part"].startswith("Next work")]
        self.assertEqual(1, len(rows), view.omitted)
        self.assertEqual(PACKET_COMMAND, rows[0]["read"])


# --------------------------------------------------------------------------- item 4

def answered(n):
    return {"event_id": "evt_%d" % n, "sender": "cdf9b3ad", "subject": "p1", "time": "2026-10-03T0%d:00:00Z" % n,
            "request_state": "answered", "content": {"headline": "answered %d" % n}}


class RecentActivityCounted(_ViewCase):
    """Finding 3 (AC7, AC3), as A209 downgraded it to the false count: the bounded view's recent
    events, which Next work does not print, are counted in Omitted with the command that shows them;
    the 500-character cut on row text and event content is said."""

    def test_answered_events_addressed_to_the_agent_are_counted_in_omitted(self):
        view = self.build(studio(self.tmp), packet(events=[answered(1), answered(2), answered(3)]))
        rows = [o for o in view.omitted if "recent event" in o["reason"]]
        self.assertEqual(1, len(rows), view.omitted)
        self.assertEqual("3 recent event(s) not shown", rows[0]["reason"])
        self.assertEqual(PACKET_COMMAND, rows[0]["read"])
        self.assertIn("3 recent event(s) not shown", self.section(view, "Omitted"))

    def test_none_recent_adds_no_row(self):
        view = self.build(studio(self.tmp))
        self.assertEqual([], [o for o in view.omitted if "recent event" in o["reason"]])

    def test_the_500_character_cut_is_said(self):
        work = self.section(self.build(studio(self.tmp)), "Next work")
        self.assertIn("cut at 500 characters", work)


# --------------------------------------------------------------------------- item 5

def _sync_suite():
    """The tropo-sync fixture (seed -> bare remote -> author and reader clones, agent alice), loaded
    the way SyncJournal loads it in the step-4 suite."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "sync_suite_for_boot_view_review", str(TOOLS / "tests" / "test_tropo_sync_f015e595b56b.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ChainedSyncJournal(unittest.TestCase):
    """Finding 10, first bullet (AC4): the real `tropo-boot-run.py sync` writes the journal row against
    a Studio with a real git origin, and the real builder reads it. A field the writer renames turns
    this red naming the field; a hand-written row in the reader's shape never could."""

    @classmethod
    def setUpClass(cls):
        cls.ts = _sync_suite()
        cls.ts.Fixture.build_once()

    @classmethod
    def tearDownClass(cls):
        cls.ts.Fixture.drop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fx = self.ts.Fixture(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def boot_run(self, *args):
        return subprocess.run([sys.executable, str(self.fx.reader / "vault/tools/tropo-boot-run.py"), *args],
                              cwd=str(self.fx.reader), env=self.ts._env(), capture_output=True, text=True,
                              timeout=300)

    def operations(self):
        reader = self.fx.reader
        run = next(reader.glob("playbook-runs/agent-activation-alice-A1-*"))
        write(reader, "agents/alice/lineage.jsonl",
              '{"t": "born", "gen": "A1", "at": "2026-10-03T00:00:00Z", "by": "mike"}\n')
        view = bv.build(reader, packet(None, agent="alice", generation="A1", predecessor=None),
                        agent="alice", generation="A1", activation_run=str(run.relative_to(reader)))
        return bv.sections_of(view.text)["Operations"]

    def test_the_writers_row_reaches_operations_and_a_retry_is_final(self):
        self.assertEqual(0, self.boot_run("open", "--agent", "alice", "--generation", "A1").returncode)
        (self.fx.reader / "notes.txt").write_text("my local edit\n")
        self.fx.author_pushes_event(2, "hello", reply_required=True, extra_file=("notes.txt", "origin edit\n"))
        first = self.boot_run("sync", "--agent", "alice", "--generation", "A1")
        self.assertEqual(1, first.returncode, first.stdout + first.stderr)
        sync = [ln for ln in self.operations().split("\n") if ln.startswith("- sync:")]
        self.assertEqual(1, len(sync), self.operations())
        self.assertIn("sync: behind-not-integrated at attempt 1 (exit 1)", sync[0], "outcome, attempt or exit")
        self.assertIn("overlapping: notes.txt", sync[0], "overlapping_paths did not reach Operations")
        self.assertIn("origin holds 1 for you", sync[0], "origin_bus_for_agent did not reach Operations")
        self.ts.git(self.fx.reader, "checkout", "--", "notes.txt")
        second = self.boot_run("sync", "--agent", "alice", "--generation", "A1")
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        ops = self.operations()
        self.assertIn("sync: fast-forwarded at attempt 2 (exit 0)", ops)
        self.assertIn("attempt 1: behind-not-integrated (exit 1)", ops)


# --------------------------------------------------------------------------- A209's event 2150, task f0158ede5d84

class JournalRowsSplitAtNewlineOnly(_ViewCase):
    """Task f015f9f14609, the site in lib/lifecycle_target.py: `rows` read a JSON-lines file with str.splitlines(),
    which also breaks a line at U+2028, U+0085, VT, FF and FS-RS. A row whose string holds one of them (a writer
    with ensure_ascii=False, a status text pasted from elsewhere) was cut mid-string and the whole file read as an
    invalid journal: the lineage or run journal of the agent that holds it stopped every boot read of it."""

    def test_a_row_holding_a_separator_inside_a_string_is_one_row(self):
        from lib import lifecycle_target as lt
        for name, ch in BREAKS.items():
            if name == "CR":
                continue            # a raw CR is not valid inside a JSON string; the writer escapes it
            with self.subTest(character=name):
                path = self.tmp / "lineage-{}.jsonl".format(name)
                rows = [{"t": "born", "gen": "G1"}, {"t": "retired", "gen": "G1", "note": "a{}b".format(ch)},
                        {"t": "born", "gen": "G2"}]
                path.write_bytes("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8"))
                self.assertEqual(rows, lt.rows(path))

    def test_a_crlf_journal_still_reads(self):
        from lib import lifecycle_target as lt
        path = self.tmp / "run.jsonl"
        path.write_bytes(b'{"event": "a"}\r\n{"event": "b"}\r\n')
        self.assertEqual([{"event": "a"}, {"event": "b"}], lt.rows(path))


HEADER_FIELDS = dict(schema="tropo-boot-view/1", operation="activate", agent="talos", generation="T106",
                     activation_run="playbook-runs/agent-activation-talos-T106-2026-10-05")


def body_of(rnd, nbytes: int) -> str:
    lines, used = [], 0
    while used < nbytes:
        line = "x" * rnd.randint(1, 200)
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)


def check_layout(text: str, parts: list) -> list:
    """What is wrong with a built view's layout: a part over a limit, a gap or an overlap, a header that
    does not list the parts the text really has."""
    problems = []
    lines = text.split("\n")[:-1]
    if [p[0] for p in parts] != [1] + [p[1] + 1 for p in parts[:-1]] or parts[-1][1] != len(lines):
        problems.append("the parts do not tile the lines: {} over {} lines".format(parts, len(lines)))
    for a, b in parts:
        size = sum(len(ln.encode("utf-8")) + 1 for ln in lines[a - 1:b])
        if size > bv.PART_MAX_BYTES or b - a + 1 > bv.PART_MAX_LINES:
            problems.append("part {}-{} holds {} bytes and {} lines".format(a, b, size, b - a + 1))
    listed = [ln for ln in lines if ln.startswith("parts: ")]
    if listed != ["parts: " + json.dumps(parts)]:
        problems.append("the header lists {}, the layout is {}".format(listed, parts))
    return problems


class PartsAlwaysSettle(unittest.TestCase):
    """Task f0158ede5d84 (AC8): the header lists the parts and the parts depend on the header's bytes. assemble
    packed, rendered the header and packed again up to eight times, and a section ending within a few hundred
    bytes of the limit could flip between two layouts for ever (seed 11, trial 464: two ordinary sections of
    71,634 and 72,014 body bytes raised "the view's parts did not settle"). The layout is now one pass
    against a header at its longest, so there is nothing to oscillate: any valid layout settles."""

    def assemble(self, bodies):
        sections = [bv.Section("Section{}".format(k), "outcome line", b) for k, b in enumerate(bodies)]
        return bv.assemble(HEADER_FIELDS, sections)

    def test_the_reported_case_settles(self):
        import random
        rnd = random.Random(11)
        for trial in range(600):
            bodies = [body_of(rnd, rnd.choice([200, 5000, 30000, bv.PART_MAX_BYTES - rnd.randint(0, 700),
                                               bv.PART_MAX_BYTES - rnd.randint(0, 700), 150000]))
                      for _ in range(rnd.randint(2, 8))]
            if [len(b.encode("utf-8")) for b in bodies] == [71634, 72014]:
                break
        else:
            self.fail("the generator no longer reaches the reported sizes: the reproducer's seed changed")
        text, parts, _continued, _degraded = self.assemble(bodies)
        self.assertEqual([], check_layout(text, parts))
        for body in bodies:
            self.assertIn(body, text, "a section's bytes were lost")

    def test_six_hundred_boundary_sized_builds_all_settle_into_valid_parts(self):
        """The reproducer's generator and seed, as a property: never raises, no part over a limit, no gap,
        and every byte of every section is in the text."""
        import random
        rnd = random.Random(11)
        for trial in range(600):
            bodies = [body_of(rnd, rnd.choice([200, 5000, 30000, bv.PART_MAX_BYTES - rnd.randint(0, 700),
                                               bv.PART_MAX_BYTES - rnd.randint(0, 700), 150000]))
                      for _ in range(rnd.randint(2, 8))]
            try:
                text, parts, _c, _d = self.assemble(bodies)
            except RuntimeError as error:
                self.fail("trial {} raised {!r}; section bytes {}".format(
                    trial, str(error), [len(b.encode("utf-8")) for b in bodies]))
            problems = check_layout(text, parts)
            self.assertEqual([], problems, "trial {}".format(trial))
            for body in bodies:
                self.assertIn(body, text, "trial {}: a section's bytes were lost".format(trial))

    def test_a_view_that_fits_one_part_keeps_its_one_part(self):
        text, parts, continued, _d = self.assemble(["short one", "short two"])
        self.assertEqual(1, len(parts))
        self.assertEqual([], continued)
        self.assertEqual([], check_layout(text, parts))

    def test_the_real_header_never_outgrows_the_reserve(self):
        """RuntimeError stays only as an assertion of that: a header longer than the one the layout reserved
        for would put part one over its limit."""
        import inspect
        source = inspect.getsource(bv.assemble)
        self.assertIn("RuntimeError", source)
        self.assertNotIn("range(8)", source, "the settle loop is back")


class LineLimitIsTheLockedEighteenHundred(unittest.TestCase):
    """AC8 locks "at most 1,800 lines" per part (A209's mutation G1-M4 at 008c295e5: PART_MAX_LINES 1800 -> 1801 left every
    test green, because only the byte limit had a test at its edge). The limit is on the COMPLETE RENDERED part, header,
    section marker, heading and provenance included (Metis, evt 88): a 1,800-line source section need not fit one part
    after framing. So these tests count the lines of the rendered text itself, and assert the literal 1800, not the constant
    the mutation moves."""

    LOCKED = 1800

    def render(self, k: int):
        body = "\n".join("line {}".format(i) for i in range(k))
        text, parts, _continued, _degraded = bv.assemble(HEADER_FIELDS, [bv.Section("Only", "outcome line", body)])
        return text, parts, text.split("\n")[:-1]

    def overhead(self) -> int:
        """The lines framing adds to a one-section view: header, marker, heading, provenance."""
        return len(self.render(1)[2]) - 1

    def test_a_rendered_view_of_exactly_1800_lines_is_one_part(self):
        _text, parts, lines = self.render(self.LOCKED - self.overhead())
        self.assertEqual(1800, len(lines))
        self.assertEqual([[1, 1800]], parts)

    def test_a_rendered_view_of_1801_lines_does_not_fit_one_part(self):
        _text, parts, lines = self.render(1801 - self.overhead())
        self.assertEqual(1801, len(lines))
        self.assertGreater(len(parts), 1, "1,801 rendered lines were kept in one part")
        self.assertEqual((1, 1801), (parts[0][0], parts[-1][1]))
        for a, b in parts:
            self.assertLessEqual(b - a + 1, 1800, "part {}-{} holds {} lines".format(a, b, b - a + 1))

    def test_a_source_section_of_exactly_1800_lines_does_not_fit_one_part_after_framing(self):
        _text, parts, lines = self.render(1800)
        self.assertGreater(len(lines), 1800)
        self.assertGreater(len(parts), 1, "an 1,800-line source section was kept in one part with its framing")
        for a, b in parts:
            self.assertLessEqual(b - a + 1, 1800, "part {}-{} holds {} lines".format(a, b, b - a + 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
