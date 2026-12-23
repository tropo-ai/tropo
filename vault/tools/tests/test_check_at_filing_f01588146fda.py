"""The check at filing (dev-spec f01588146fda): a source filed into a project is marked unchecked against the
project's decisions until a receipt closes it.

Run from vault/tools/tests as the spec's commands say (`python3 -B -m unittest test_check_at_filing_f01588146fda.X`)
or from vault/tools (`python3 -B -m unittest tests.test_check_at_filing_f01588146fda.X`).

THE FIXTURE is the project-inbox fixture (two governed projects, the researcher agent's home is `spring workshop`),
run through the real boot command (the inbox route) and the real `tropo-project.py bring` command line (the two bring
routes). Its planted deck is removed so each test files only what it plants. The decision list is built by hand, as
the lane brief says, until lane B (f0152774be54) lands: a list wrapper with `list_kind: decisions`, rows with the
native fields, and the project record naming it in `decision_list`.

THE INTERFACE this suite pins, the builder's to word (spec: "Open, the builder's"):

* The state field is `decision_check`, one of `unchecked`, `checked`, `text-unreadable`, on both files of the pair.
  The source's own date is `source_date` (a string, or null) with `source_date_basis` (`stated`, `inferred`,
  `unknown`).
* The filing line, after the line that carries the source uid:
  `  Decision check: <uid> is unchecked against <n> decisions in force; check it with: <command>`, where the command
  is `python3 vault/tools/tropo-project.py decisions <project> check --source <uid> --as <actor>`. A text-unreadable
  source: `  Decision check: <uid> is text-unreadable: its text cannot be read yet ...`, naming no command. Past ten,
  one line `  Decision checks: <k> more ...` naming `decisions <project> check --unchecked --as <actor>`.
* The worksheet is `lib/project_check.main(argv, root=, project=)`, mounted by Talos as `decisions <project> check`.
* The board section is `lib/project_check.board_lines(root, project, members, *, visible)` (it may move a source whose
  text has become readable; `visible` is the board's audience) over the pure `board_section(project, list_uid,
  records)`.
* `lib/project_check.mark_checked(root, source_uid, fingerprint)` is what lane B's `checked` calls once its receipt is
  written; `fingerprint` is the content sha256 the worksheet printed for the version that was checked (Argus A225's
  ruling 3: a check belongs to a content version).
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import unittest
from unittest import mock
import zipfile

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from tests import test_project_inbox_on_activation as fixture  # noqa: E402
from tests.test_project_inbox_on_activation import PROJECT, SIBLING, front  # noqa: E402

LIST = "aaaa000000d1"
ACTOR = "researcher"
HOME = "projects/spring workshop"
INBOX = HOME + "/01-inbox"
STATE = "decision_check"
CHECK_PREFIX = "  Decision check:"
MORE_PREFIX = "  Decision checks:"


def check_command(uid, actor=ACTOR):
    return f"python3 vault/tools/tropo-project.py decisions {PROJECT} check --source {uid} --as {actor}"


def check_line(uid, n=3):
    noun = "decision" if n == 1 else "decisions"
    return f"{CHECK_PREFIX} {uid} is unchecked against {n} {noun} in force; check it with: {check_command(uid)}"


def companion_of(relative):
    head, _, name = relative.rpartition("/")
    return head + "/.tropo-studio/" + name + ".tropo.md"


def docx_bytes(text):
    """A minimal Word file whose `text` no reader here takes: Spotlight's importer cannot open a package with no
    relationships, and the plain fallback reads only plain `<w:t>` runs, not this CDATA one. Since v1.107 (f015a2ba031c
    slice 2) filing reads a Word file's text right after filing it; this file stays unreadable through that read (it
    is read, and found to hold no text), so the cases below still have a filed source whose text cannot be read yet,
    and they make it readable by writing its cache record, as before."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml",
                         '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                         'content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
        archive.writestr("word/document.xml",
                         '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
                         f'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t><![CDATA[{text}]]></w:t></w:r></w:p>'
                         '</w:body></w:document>')
    return buffer.getvalue()


#: Two principals for the viewer rules (AC3, AC4 as amended): the insider is in the group the fixture's private records
#: belong to, the outsider is not. The projection is the production class given that resolver, as the board suite does.
INSIDER, OUTSIDER = "aaaa00000244", "bbbb00000044"


@contextlib.contextmanager
def restricted_projection(root):
    from lib.viewer_projection import SourceGraphSource, ViewerProjection
    from tests.test_viewer_projection import _group, _principal, build_resolver
    resolver, _ = build_resolver([_group("deadbeef", "private", members=[INSIDER])],
                                 [_principal(INSIDER), _principal(OUTSIDER)])

    def production(*_args, **_kwargs):
        return ViewerProjection(SourceGraphSource(root), resolver=resolver,
                                legacy_segment_aliases={"private": "deadbeef"})
    with mock.patch.object(ViewerProjection, "from_repo_root", side_effect=production):
        yield


@contextlib.contextmanager
def hiding(*hidden):
    """The Studio's own viewer projection, except that the reader may not see `hidden` (second independent read F1):
    a source, a project or a decision list outside this reader's audience, everything else as the projection says."""
    from lib.viewer_projection import ViewerProjection
    real = ViewerProjection.filter_visible_uids

    def filtered(projection, candidates, viewer):
        result = real(projection, candidates, viewer)
        if not result.ok:
            return result
        return type(result).success(tuple(uid for uid in result.value if uid not in hidden))
    with mock.patch.object(ViewerProjection, "filter_visible_uids", filtered):
        yield


def everyone(uids):
    """A board audience that may see every uid (the board's own `allowed` set, when nothing is withheld)."""
    return set(uids)


def lane_b():
    """True once lane B's library is on the tree (its `checked` writes the receipt)."""
    return (TOOLS / "lib" / "project_decisions.py").is_file()


def accepted(n, start=1):
    texts = ["The workshop is held at the Old Mill.", "Attendance is capped at forty.",
             "Lunch is a cold buffet from the village bakery."]
    return [{"item_id": f"r{i}", "item_text": texts[i - 1] if i <= 3 else f"Invented decision number {i}.",
             "item_owner": "researcher" if i % 2 else "mara", "item_status": "accepted",
             "item_why": f"reason {i}", "item_accepted_at": f"2026-11-{(i % 28) + 1:02d}T10:00:00Z"}
            for i in range(start, start + n)]


@contextlib.contextmanager
def index_writer_fails_for(uid, *, raising=False):
    """The index writer refuses every refresh that names `uid` (a full disk, a refused derivation input), so a pair
    write lands and its index row does not follow (Argus A226's gate on 7e5c0db65a). Every other refresh runs."""
    from lib import project_inbox
    real_tool = project_inbox._tool

    def tool(name):
        module = real_tool(name)
        if name == "tropo-rebuild-index":
            real = module.freshen_many

            def freshen_many(uids, *args, **kwargs):
                uids = list(uids)
                if uid in uids and raising:  # a read error inside the writer: it raises, it returns nothing
                    raise OSError(5, "Input/output error")
                return 1 if uid in uids else real(uids, *args, **kwargs)
            module.freshen_many = freshen_many
        return module
    with mock.patch.object(project_inbox, "_tool", tool):
        yield


def index_states(root, uid):
    """The decision-check state the derived index carries for `uid`: (its jsonl row's, its sqlite row's)."""
    rows = [json.loads(line) for line in (Path(root) / "vault/00-index.jsonl").read_text().splitlines() if uid in line]
    row = next((r for r in rows if r.get("uid") == uid), {})
    with contextlib.closing(sqlite3.connect(Path(root) / "vault/00-index.sqlite")) as db:
        found = db.execute("SELECT fm_json FROM entries WHERE uid=?", (uid,)).fetchone()
    return row.get(STATE), (json.loads(found[0]) if found else {}).get(STATE)


#: The boot command's own bound. The parent fixture's 60 seconds turned an assertion into an error on a loaded
#: machine (independent review F9), which the mutation harness then counts as not caught.
ACTIVATE_TIMEOUT = 600


class _Studio(fixture.ProjectInboxActivation):
    """The project-inbox fixture with its planted deck removed. Its own test cases are not run here."""

    def setUp(self):
        super().setUp()
        self.drop.unlink()
        # The whole-source disclosure rule reads a file with the Studio's OWN indexer (lib/original_access._indexer:
        # <studio>/vault/tools/tropo-rebuild-index.py) and fails closed when there is none. A real Studio has it; this
        # fixture Studio holds no tools. Give the fixture the indexer it would have, in the rule's own cache.
        from lib import original_access
        original_access._indexer(TOOLS.parents[1])
        loaded = original_access._INDEXERS.get(str(TOOLS / "tropo-rebuild-index.py"))
        self.assertIsNotNone(loaded, "fixture: the indexer could not be loaded for the disclosure rule")
        original_access._INDEXERS[str(self.root / "vault/tools/tropo-rebuild-index.py")] = loaded

    def env(self, studio=None):
        return dict(os.environ, TROPO_TELEMETRY_ROOT=str((studio or self.root) / ".tropo-studio/telemetry"))

    def activate(self, generation, agent="researcher", action="open", expected_code=0, studio=None):
        studio = studio or self.root
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-boot-run.py"), "--studio", str(studio), action,
                               "--agent", agent, "--generation", generation], cwd=studio, env=self.env(studio),
                              capture_output=True, text=True, timeout=ACTIVATE_TIMEOUT)
        self.assertEqual(proc.returncode, expected_code, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    # -- the project's decision list (by hand until lane B lands) ------------------------------------------- #

    def name_list(self, rows, *, kind="decisions", project=PROJECT, list_uid=LIST, folder=None):
        folder = folder or self.project
        wrapper = self.studio.files / f"{list_uid}.md"
        wrapper.write_text(
            f'---\nuid: "{list_uid}"\ntype: list\ntitle: "decisions of {project}"\nowner: researcher\n'
            f'state: active\ndata_path: vault/lists/{list_uid}.jsonl\nmember_of:\n  - "{project}"\n'
            f'list_kind: {kind}\nlist_statuses: [proposed, accepted, superseded, declined]\n'
            "created: '2026-12-01'\nschema_version: 2\n---\n\n# decisions\n")
        data = self.root / "vault/lists" / f"{list_uid}.jsonl"
        data.parent.mkdir(parents=True, exist_ok=True)
        data.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
        for record in (self.studio.files / f"{project}.md", folder / ".tropo-studio/.tropo-folder.md"):
            text = record.read_text()
            record.write_text(text.replace("schema_version: 2\n", f'decision_list: "{list_uid}"\nschema_version: 2\n',
                                           1))
        self.freshen(project, list_uid)
        return data

    def relink_as_new(self, body, name="c.md"):
        """A file the move pass cannot place (two removed records hold its bytes), filed by the person through the
        printed `relink ... --as-new` command (independent review F1). Returns (the relink output, the new uid)."""
        self.plant(INBOX + "/a.md", body)
        self.plant(INBOX + "/b.md", body)
        self.activate("RL1")
        (self.root / INBOX / "a.md").unlink()
        (self.root / INBOX / "b.md").unlink()
        self.plant(f"{INBOX}/{name}", body)
        pending = [line for line in self.activate("RL2").splitlines() if "Pending" in line and "--as-new" in line]
        self.assertEqual(len(pending), 1, "fixture: the move pass did not ask for a relink")
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-walker.py"), "--studio-root",
                               str(self.root), "relink", f"{INBOX}/{name}", "--executive", ACTOR, "--as-new"],
                              cwd=self.root, capture_output=True, text=True, timeout=ACTIVATE_TIMEOUT, env=self.env())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout + done.stderr, self.uid_at(f"{INBOX}/{name}")

    def freshen(self, *uids):
        from lib.project_inbox import _tool
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(_tool("tropo-rebuild-index").freshen_many(list(uids), self.root), 0, uids)

    # -- planting and filing -------------------------------------------------------------------------------- #

    def plant(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def bring(self, *args, json_out=False):
        from tests import test_project_bring_f015aed07f0d as bring_tests
        # The fixture, not self.root: bring() reads `.root` off what it is given, and a Path's `.root` is "/".
        return bring_tests.bring(self, *args, json_out=json_out)

    def bring_named(self, source):
        result = self.bring(PROJECT, "--named", source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def bring_inferred_then_confirmed(self, *sources):
        from tests import test_project_bring_f015aed07f0d as bring_tests
        args = [item for source in sources for item in ("--inferred", source)]
        preview = bring_tests.receipt(self.bring(PROJECT, *args, json_out=True))
        result = self.bring(PROJECT, "--confirm", preview["token"], *sources)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    # -- reading the pair ------------------------------------------------------------------------------------ #

    def uid_at(self, relative):
        return str(front(self.root / companion_of(relative))["uid"])

    def entry(self, uid):
        from lib import governed_path
        return front(governed_path.resolve_governed_path(uid, self.root))

    def both(self, uid, key=STATE):
        record = self.entry(uid)
        sidecar = front(self.root / record["source_sidecar"])
        return sidecar.get(key, "<absent>"), record.get(key, "<absent>")

    def check_lines(self, receipt):
        return [text for text in receipt.splitlines() if text.startswith((CHECK_PREFIX, MORE_PREFIX))]

    # -- the check lane's module ---------------------------------------------------------------------------- #

    def pc(self):
        try:
            return importlib.import_module("lib.project_check")
        except ImportError as exc:
            self.fail(f"lib/project_check.py is not there yet: {exc}")

    def worksheet(self, *args, project=PROJECT):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.pc().main([*args, "--as", ACTOR], root=self.root, project=project)
        return code, out.getvalue()

    def board(self, *members, visible=everyone):
        import inspect
        if "visible" not in inspect.signature(self.pc().board_lines).parameters:
            self.fail("board_lines takes no audience, so it cannot leave out a source its readers may not see")
        return self.pc().board_lines(self.root, PROJECT, list(members), visible=visible)

    def fingerprint(self, uid):
        """The content sha256 of the source's file as it is now: the version a check run now would read."""
        return hashlib.sha256((self.root / self.entry(uid)["original_path"]).read_bytes()).hexdigest()

    def receipt_event(self, uid, fingerprint, proposals=(), project=PROJECT, list_uid=LIST):
        """The ordinary receipt lane B's `checked` writes (f0152774be54 AC9, as amended): one evergreen
        `tropo.project.decisions_checked` event naming the source and the content version that was checked. Written by
        hand here until lane B lands; its id is what the close names as its durable proof."""
        stream = self.root / "vault/events/streams/fixture-receipts.jsonl"
        stream.parent.mkdir(parents=True, exist_ok=True)
        number = len(stream.read_text().splitlines()) + 1 if stream.is_file() else 1
        event_id = f"evt_fixturereceipt_{number:08d}"
        event = {"specversion": "1.0", "type": "tropo.project.decisions_checked", "source": "/tools/fixture",
                 "id": event_id, "event_uid": event_id, "lifecycle": "evergreen", "source_uid": project,
                 "data": {"project": project, "source": uid, "source_sha256": fingerprint, "list": list_uid,
                          "accepted_rows": ["r1", "r2", "r3"], "proposals": list(proposals), "notified": None}}
        with stream.open("a") as handle:
            handle.write(json.dumps(event) + "\n")
        return event_id

    def scoped_receipt(self, uid, fingerprint, proposals=()):
        """The source-scoped durable receipt (f0152774be54 AC9 as amended), kept on the source's own pair."""
        return {"project": PROJECT, "source": uid, "source_sha256": fingerprint, "list": LIST,
                "accepted_rows": ["r1", "r2", "r3"], "proposals": list(proposals), "notified": None}

    def closer(self):
        import inspect
        closer = self.pc().mark_checked
        wanted = {"fingerprint", "event_id", "receipt"}
        if not wanted <= set(inspect.signature(closer).parameters):
            self.fail("mark_checked does not take the checked version's fingerprint and its durable receipt (an "
                      "event id, or a scoped receipt to keep on the pair)")
        return closer

    def close(self, uid, fingerprint=None):
        """Lane B's `checked`, as far as the state goes: the ordinary receipt is written for the version read now, then
        the close names it."""
        fingerprint = fingerprint or self.fingerprint(uid)
        return self.closer()(self.root, uid, fingerprint, event_id=self.receipt_event(uid, fingerprint))


for _name in [n for n in dir(fixture.ProjectInboxActivation) if n.startswith("test_")]:
    setattr(_Studio, _name, None)


# ==================================================================================================================== #
# AC1                                                                                                                  #
# ==================================================================================================================== #

class FilingMarksTheSourceUnchecked(_Studio):
    """Each route reaches the state and prints the check line after the line that carries the uid."""

    def setUp(self):
        super().setUp()
        self.name_list(accepted(3))

    def test_bring_by_name_marks_the_source_unchecked_and_prints_the_command(self):
        self.plant("fair-notes/closure.md", "# Closure notice\n\nThe Old Mill is closed for repairs in March.\n")
        out = self.bring_named("fair-notes/closure.md")
        uid = self.uid_at(INBOX + "/closure.md")
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), out)
        lines = out.splitlines()
        self.assertIn(check_line(uid), lines, out)
        carrier = next(i for i, text in enumerate(lines) if uid in text and not text.startswith(CHECK_PREFIX))
        self.assertGreater(lines.index(check_line(uid)), carrier, out)

    def test_bring_inferred_then_confirmed_marks_the_source_unchecked(self):
        self.plant("fair-notes/closure.md", "# Closure notice\n\nThe Old Mill is closed for repairs in March.\n")
        out = self.bring_inferred_then_confirmed("fair-notes/closure.md")
        uid = self.uid_at(INBOX + "/closure.md")
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), out)
        self.assertIn(check_line(uid), out.splitlines(), out)

    def test_a_file_dropped_in_the_inbox_is_marked_unchecked_at_the_next_activation(self):
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed for repairs in March.\n")
        receipt = self.activate("R1")
        uid = self.uid_at(INBOX + "/closure.md")
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), receipt)
        lines = receipt.splitlines()
        source = f"  Source uid: {uid} filed  {INBOX}/closure.md"
        self.assertIn(source, lines, receipt)
        self.assertEqual(lines[lines.index(source) + 1], check_line(uid), receipt)

    def test_a_copy_the_move_pass_files_is_a_source_too(self):
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.activate("R1")
        self.plant(INBOX + "/closure copy.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        receipt = self.activate("R2")
        uid = self.uid_at(INBOX + "/closure copy.md")
        self.assertIn(f"  Source uid: {uid} copy  {INBOX}/closure copy.md", receipt.splitlines(), receipt)
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), receipt)
        self.assertIn(check_line(uid), receipt.splitlines(), receipt)

    def test_a_file_filed_as_new_through_relink_is_marked_unchecked(self):
        """Independent review F1: the receipt itself prints `relink ... --as-new`, and the file it files is a source."""
        out, uid = self.relink_as_new("# Closure notice\n\nThe Old Mill is closed for repairs.\n")
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), out)
        self.assertIn(check_line(uid), out.splitlines(), out)
        self.assertIn(check_command(uid), self.worksheet("--unchecked")[1])

    def test_control_relink_to_an_existing_identity_files_no_new_source(self):
        body = "# Closure notice\n\nThe Old Mill is closed for repairs.\n"
        self.plant(INBOX + "/a.md", body)
        self.activate("RL1")
        old = self.uid_at(INBOX + "/a.md")
        self.close(old)
        (self.root / INBOX / "a.md").rename(self.root / INBOX / "moved.md")
        receipt = self.activate("RL2")
        self.assertEqual(self.uid_at(INBOX + "/moved.md"), old, receipt)
        self.assertEqual(self.both(old), ("checked", "checked"))
        self.assertEqual(self.check_lines(receipt), [], receipt)

    def test_control_the_existing_filing_lines_are_exactly_what_they_were(self):
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        receipt = self.activate("R1")
        uid = self.uid_at(INBOX + "/closure.md")
        filed = [text for text in receipt.splitlines() if text.startswith("  Filed locally")]
        self.assertEqual(filed, [f"  Filed locally (uncommitted): {INBOX}/closure.md"], receipt)
        sources = [text for text in receipt.splitlines() if text.startswith("  Source uid:")]
        self.assertEqual(sources, [f"  Source uid: {uid} filed  {INBOX}/closure.md"], receipt)
        self.assertEqual(self.check_lines(receipt), [check_line(uid)], receipt)

    def test_a_second_pass_that_files_nothing_prints_no_check_line(self):
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.activate("R1")
        self.assertEqual(self.check_lines(self.activate("R2")), [])


# ==================================================================================================================== #
# AC2                                                                                                                  #
# ==================================================================================================================== #

class NothingToCheckSetsNothing(_Studio):
    """A project naming no decision list: no state, no check command, and filing and the board explain."""

    NOTE = "# Parking\n\nParking is behind the hall.\n"

    def assert_explains(self, text):
        self.assertIn("names no decision list", text)
        self.assertIn(f"decisions {PROJECT} record", text)

    def test_no_named_list_sets_no_state_on_the_inbox_route_and_explains(self):
        self.plant(INBOX + "/parking.md", self.NOTE)
        receipt = self.activate("R1")
        uid = self.uid_at(INBOX + "/parking.md")
        self.assertEqual(self.both(uid), ("<absent>", "<absent>"), receipt)
        self.assertNotIn(f"decisions {PROJECT} check", receipt)
        self.assert_explains("\n".join(self.check_lines(receipt)))

    def test_no_named_list_on_the_bring_route_explains_too(self):
        self.plant("fair-notes/parking.md", self.NOTE)
        out = self.bring_named("fair-notes/parking.md")
        uid = self.uid_at(INBOX + "/parking.md")
        self.assertEqual(self.both(uid), ("<absent>", "<absent>"), out)
        self.assertNotIn(f"decisions {PROJECT} check", out)
        self.assert_explains(out)
        self.assertEqual(out.count("names no decision list"), 1, out)

    def test_one_bring_that_files_two_batches_explains_once(self):
        """Second independent read F6: the one-time line is once per bring, however many batches it files."""
        out, filed = two_batches_in_one_bring(self)
        self.assert_explains(out)
        self.assertEqual(out.count("names no decision list"), 1, out)
        for uid in filed:
            self.assertEqual(self.both(uid), ("<absent>", "<absent>"))

    def test_the_board_explains_too(self):
        self.plant(INBOX + "/parking.md", self.NOTE)
        self.activate("R1")
        self.assert_explains("\n".join(self.board(self.uid_at(INBOX + "/parking.md"))))

    def test_a_named_list_with_no_accepted_row_marks_the_source_and_says_so_plainly(self):
        """AC2 with increment 2 (the release owner's ruling, evt_18a966e2925916eb_00002785): a source filed into a
        project that names a list is marked unchecked with or without an accepted row, since it may record a new
        decision; its check line says there is no decision in force yet, never "against 0 decisions"."""
        self.name_list([{"item_id": "r1", "item_text": "Move the workshop to April.", "item_owner": "researcher",
                         "item_status": "declined"}])
        self.plant(INBOX + "/parking.md", self.NOTE)
        receipt = self.activate("R1")
        uid = self.uid_at(INBOX + "/parking.md")
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), receipt)
        mine = [line for line in self.check_lines(receipt) if uid in line]
        self.assertEqual(len(mine), 1, receipt)
        self.assertIn(f"decisions {PROJECT} check", mine[0])
        self.assertIn("no decision in force yet", mine[0])
        self.assertIn("new decisions", mine[0])
        self.assertNotIn("against 0", receipt)
        self.assertNotIn("holds no accepted decision", receipt)
        self.assertNotIn("not marked", receipt)

    def test_the_board_lists_a_source_filed_beside_a_list_with_no_accepted_row(self):
        """The board's old note ("holds no accepted decision ... not marked") is no longer true, so it is gone: the
        source is listed as awaiting its check like any."""
        self.name_list([])
        self.plant(INBOX + "/parking.md", self.NOTE)
        self.activate("R1")
        uid = self.uid_at(INBOX + "/parking.md")
        board = "\n".join(self.board(uid))
        self.assertIn("awaiting a check", board)
        self.assertIn(f"`{uid}`", board)
        self.assertNotIn("holds no accepted decision", board)
        self.assertNotIn("not marked", board)
        self.assertNotIn("names no decision list", board)

    def test_an_empty_list_whose_data_file_exists_marks_the_source(self):
        data = self.name_list([])
        self.assertTrue(data.is_file())
        self.plant(INBOX + "/parking.md", self.NOTE)
        receipt = self.activate("R1")
        self.assertEqual(self.both(self.uid_at(INBOX + "/parking.md")), ("unchecked", "unchecked"), receipt)
        self.assertNotIn("holds no accepted decision", receipt)

    def test_a_named_list_whose_data_file_is_missing_marks_the_source_and_says_so(self):
        """Independent review F6: both list creators write the data file empty at birth (tropo-list.py new; lane B's
        create_data_file), so a missing file is not an empty list. The skip stays visible: the source is marked."""
        self.name_list(accepted(3)).unlink()
        self.plant(INBOX + "/parking.md", self.NOTE)
        receipt = self.activate("R1")
        uid = self.uid_at(INBOX + "/parking.md")
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), receipt)
        mine = [line for line in self.check_lines(receipt) if uid in line]
        self.assertEqual(len(mine), 1, receipt)
        self.assertIn("cannot be read now", mine[0])
        self.assertNotIn("holds no accepted decision", receipt)
        self.assertIn("cannot be read now", "\n".join(self.board(uid)))

    def test_control_a_project_that_names_a_list_prints_neither_explanation(self):
        self.name_list(accepted(3))
        self.plant(INBOX + "/parking.md", self.NOTE)
        receipt = self.activate("R1")
        uid = self.uid_at(INBOX + "/parking.md")
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), receipt)
        self.assertNotIn("names no decision list", receipt)
        board = "\n".join(self.board(uid))
        self.assertNotIn("names no decision list", board)
        self.assertNotIn("holds no accepted decision", board)
        self.assertNotIn("cannot be read now", board)

    def test_filing_writes_no_list(self):
        data = self.name_list(accepted(3))
        before = data.read_bytes()
        lists = sorted(p.name for p in data.parent.iterdir())
        self.plant(INBOX + "/parking.md", self.NOTE)
        self.activate("R1")
        self.assertEqual(data.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in data.parent.iterdir()), lists)


# ==================================================================================================================== #
# AC3                                                                                                                  #
# ==================================================================================================================== #

class WorksheetIsCompleteAndReadOnly(_Studio):
    def setUp(self):
        super().setUp()
        rows = accepted(40)
        rows.insert(5, {"item_id": "r41", "item_text": "The workshop was held at the Barn.", "item_owner": "mara",
                        "item_status": "superseded", "item_accepted_at": "2026-10-01T09:00:00Z"})
        rows.insert(9, {"item_id": "r42", "item_text": "Lunch is catered by the inn.", "item_owner": "mara",
                        "item_status": "declined"})
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed for repairs.\nLine three.\n")
        self.name_list(rows)
        self.activate("R1")
        self.uid = self.uid_at(INBOX + "/closure.md")
        rows += [{"item_id": "r43", "item_status": "proposed", "item_text": "The workshop is held at the Barn.",
                  "item_owner": "researcher", "item_relates_to": "r1", "item_why": "the mill is closed",
                  "item_evidence": {"source": self.uid, "first_line": 3, "last_line": 3, "lines_sha256": "0" * 64,
                                    "source_sha256": "0" * 64}},
                 {"item_id": "r44", "item_status": "proposed", "item_text": "Name tags are printed.",
                  "item_owner": "researcher", "item_why": "recorded at the meeting",
                  "item_evidence": {"source": self.uid, "first_line": 1, "last_line": 2, "lines_sha256": "0" * 64,
                                    "source_sha256": "0" * 64}}]
        (self.root / "vault/lists" / f"{LIST}.jsonl").write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))

    def laid_out(self, text):
        return re.findall(r"(?m)^  (r\d+)  owner (\S+)  accepted (\S+)  (.+)$", text)

    def test_forty_of_forty_accepted_rows_are_printed_in_list_order(self):
        code, text = self.worksheet("--source", self.uid)
        self.assertEqual(code, 0, text)
        rows = self.laid_out(text)
        self.assertEqual([row[0] for row in rows], [f"r{i}" for i in range(1, 41)], text)
        expected = {row["item_id"]: row for row in accepted(40)}
        for item_id, owner, at, body in rows:
            self.assertEqual((owner, at, body), (expected[item_id]["item_owner"], expected[item_id]["item_accepted_at"],
                                                 expected[item_id]["item_text"]), text)

    def test_control_superseded_and_declined_rows_are_not_laid_out_as_in_force(self):
        _code, text = self.worksheet("--source", self.uid)
        ids = [row[0] for row in self.laid_out(text)]
        self.assertNotIn("r41", ids)
        self.assertNotIn("r42", ids)

    def test_open_proposals_are_listed_with_the_row_or_span_they_concern(self):
        _code, text = self.worksheet("--source", self.uid)
        replace = [line for line in text.splitlines() if line.startswith("  r43  ")]
        self.assertEqual(len(replace), 1, text)
        self.assertIn("proposes replacing r1", replace[0])
        self.assertIn(f"source {self.uid} lines 3-3", replace[0])
        new = [line for line in text.splitlines() if line.startswith("  r44  ")]
        self.assertEqual(len(new), 1, text)
        self.assertIn("proposes a new decision", new[0])
        self.assertIn(f"source {self.uid} lines 1-2", new[0])

    def test_the_source_and_both_closing_commands_are_printed(self):
        _code, text = self.worksheet("--source", self.uid)
        self.assertIn(f"Source {self.uid}: closure.md", text)
        self.assertIn("lines 4", text)
        self.assertIn("dated unknown (basis unknown)", text)
        self.assertIn(f"tropo-evidence.py --as {ACTOR} read {self.uid} 1 4", text)
        self.assertNotIn("read on with", text)
        self.assertIn(f"decisions {PROJECT} propose --replaces", text)
        self.assertIn(f"--source {self.uid} --first-line", text)
        self.assertIn(f"decisions {PROJECT} checked --source {self.uid} --fingerprint {self.fingerprint(self.uid)} "
                      f"--as {ACTOR}", text)

    def files(self):
        """Every file under the Studio but .git, by its sha256 (a diff of the bytes themselves overflows unittest)."""
        return {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(self.root).parts}

    def changed(self, before, after):
        return sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))

    def test_it_writes_nothing(self):
        def status():
            return subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=self.root,
                                  capture_output=True, text=True).stdout
        before, git_before = self.files(), status()
        self.worksheet("--source", self.uid)
        self.assertEqual(self.changed(before, self.files()), [])
        self.assertEqual(status(), git_before)

    def test_the_rule_on_dates_is_printed_not_only_the_dates(self):
        """The independent grader's finding (relayed by Talos): readers shown only the dates treated an older
        contradicting document as a change every time, and not once with the rule printed."""
        _code, text = self.worksheet("--source", self.uid)
        rule = [line for line in text.splitlines() if line.startswith("Rule on dates:")]
        self.assertEqual(len(rule), 1, text)
        self.assert_rule(rule[0])

    def assert_rule(self, rule):
        """Both clauses of AC3's decision-age instruction (d005afc1ef)."""
        for words in ("clearly older than a decision it seems to contradict", "do not propose changing it",
                      "still close the check", "undated, or the order of the two dates is uncertain",
                      "judge the source's content on its merits", "an undated source can still warrant a proposal"):
            self.assertIn(words, rule)

    def test_older_newer_and_undated_sources_each_get_the_rule_beside_the_dates_and_every_row(self):
        """AC3 as amended (d005afc1ef): on ordinary worksheet output for an older, a newer and an undated source, both
        clauses print beside the dates and every accepted row stays visible. The dates alone are not enough: with the
        instruction removed and the dates still printed, this fails."""
        self.plant(INBOX + "/older.md", "# Venue notes, 1 October 2026\n\nThe Old Mill is closed.\n")
        self.plant(INBOX + "/newer.md", "# Venue meeting notes, 5 December 2026\n\nThe Old Mill is closed.\n")
        self.activate("R2")
        cases = {self.uid_at(INBOX + "/older.md"): "dated 2026-10-01 (basis stated)",
                 self.uid_at(INBOX + "/newer.md"): "dated 2026-12-05 (basis stated)",
                 self.uid: "dated unknown (basis unknown)"}
        for uid, dated in cases.items():
            code, text = self.worksheet("--source", uid)
            self.assertEqual(code, 0, text)
            self.assertIn(dated, text)
            self.assertEqual([row[0] for row in self.laid_out(text)], [f"r{i}" for i in range(1, 41)], text)
            for row in accepted(40):
                self.assertIn(f"accepted {row['item_accepted_at']}", text)
            rule = [line for line in text.splitlines() if line.startswith("Rule on dates:")]
            self.assertEqual(len(rule), 1, (dated, text))
            self.assert_rule(rule[0])

    def test_control_the_rule_is_printed_once_however_many_sources(self):
        self.plant(INBOX + "/parking.md", "Parking is behind the hall.\n")
        self.activate("R2")
        _code, text = self.worksheet("--source", self.uid, "--source", self.uid_at(INBOX + "/parking.md"))
        self.assertEqual(len([line for line in text.splitlines() if line.startswith("Rule on dates:")]), 1, text)

    def test_a_source_whose_readability_has_not_changed_is_not_written(self):
        """AC3 as amended (e39b9bdedb): on sources whose readability has not changed the worksheet writes nothing;
        AC11's reconciliation is its one write. A Word file that is still unreadable is refused and left as it is."""
        self.plant(INBOX + "/notes.docx", docx_bytes("Parking is behind the hall."))
        self.activate("R2")
        word = self.uid_at(INBOX + "/notes.docx")
        before = self.files()
        code, text = self.worksheet("--source", self.uid, "--source", word)
        self.assertNotEqual(code, 0, text)
        self.assertEqual(self.changed(before, self.files()), [])
        self.assertEqual(self.both(word), ("text-unreadable", "text-unreadable"))

    def worksheet_as(self, actor, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.pc().main([*args, "--as", actor], root=self.root, project=PROJECT)
        return code, out.getvalue()

    def test_a_permitted_operator_receives_the_closing_fingerprint(self):
        """AC3 as amended: the existing viewer rules apply to the source-derived fields and the printed commands."""
        fingerprint = hashlib.sha256((self.root / INBOX / "closure.md").read_bytes()).hexdigest()
        with restricted_projection(self.root):
            code, text = self.worksheet_as(INSIDER, "--source", self.uid)
        self.assertEqual(code, 0, text)
        self.assertIn(f"content sha256 {fingerprint}", text)
        self.assertIn(f"--fingerprint {fingerprint}", text)
        self.assertIn("closure.md", text)

    def test_a_reader_outside_the_audience_learns_no_source_fact_from_the_worksheet(self):
        fingerprint = hashlib.sha256((self.root / INBOX / "closure.md").read_bytes()).hexdigest()
        with restricted_projection(self.root):
            code, text = self.worksheet_as(OUTSIDER, "--source", self.uid)
            _listing_code, listing = self.worksheet_as(OUTSIDER, "--unchecked")
        self.assertNotEqual(code, 0, text)
        for output in (text, listing):
            for fact in (fingerprint, "closure.md", "lines 4", "dated ", "Closure notice"):
                self.assertNotIn(fact, output)
        # This reader may not see the (private) project either, so the project's refusal answers first: it names no
        # list, row or source (second independent read F1). A reader who may see the project but not the source gets
        # the refusal a uid that is no source of this project gets, so it says nothing either way.
        self.assertEqual(text.strip(), f"decisions check: project {PROJECT} is unavailable to this caller; nothing is "
                                       "laid out")
        with hiding(self.uid):
            code, text = self.worksheet("--source", self.uid)
        self.assertNotEqual(code, 0, text)
        self.assertIn(f"{self.uid} is not a source filed in this project; nothing is laid out for it", text)
        for fact in (fingerprint, "closure.md", "lines 4", "dated ", "Closure notice"):
            self.assertNotIn(fact, text)

    # -- the viewer rules on everything the worksheet prints (second independent read F1) --------------------- #

    def cite_hidden_rows(self):
        """A second filed source, and three rows citing what this reader may not see: an open proposal and an accepted
        row citing that source, and a proposal citing a uid with no record. Returns the second source's uid."""
        self.plant(INBOX + "/minute.md", "# Board minute\n\nAcme is to be acquired.\n")
        self.activate("R2")
        hidden = self.uid_at(INBOX + "/minute.md")
        data = self.root / "vault/lists" / f"{LIST}.jsonl"
        rows = [json.loads(line) for line in data.read_text().splitlines()]
        rows += [{"item_id": "r45", "item_status": "proposed", "item_text": "SECRET-ACQUISITION of Acme is approved",
                  "item_owner": "mara", "item_relates_to": "r2", "item_why": "SECRET-WHY a board minute",
                  "item_evidence": {"source": hidden, "first_line": 7, "last_line": 9, "lines_sha256": "0" * 64,
                                    "source_sha256": "0" * 64}},
                 {"item_id": "r46", "item_status": "accepted", "item_text": "SECRET-BUDGET is two million.",
                  "item_owner": "mara", "item_accepted_at": "2026-11-30T10:00:00Z", "item_why": "SECRET-WHY budget",
                  "item_evidence": {"source": hidden, "first_line": 11, "last_line": 12, "lines_sha256": "0" * 64,
                                    "source_sha256": "0" * 64}},
                 {"item_id": "r47", "item_status": "proposed", "item_text": "SECRET-UNKNOWN cites no record",
                  "item_owner": "mara", "item_why": "SECRET-WHY unknown",
                  "item_evidence": {"source": "cccc0000f00d", "first_line": 13, "last_line": 14,
                                    "lines_sha256": "0" * 64, "source_sha256": "0" * 64}}]
        data.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
        return hidden

    def test_a_row_citing_a_source_the_reader_may_not_see_shows_no_text_reason_or_evidence(self):
        """The reviewer's reproduction: a proposal citing a restricted source printed its text, source uid and span."""
        hidden = self.cite_hidden_rows()
        with hiding(hidden):
            code, text = self.worksheet("--source", self.uid)
        self.assertEqual(code, 0, text)
        for fact in ("SECRET-", hidden, "cccc0000f00d", "lines 7-9", "lines 11-12", "lines 13-14"):
            self.assertNotIn(fact, text)
        for item_id in ("r45", "r46", "r47"):  # the row is still there, so "already proposed" still shows
            mine = [line for line in text.splitlines() if line.startswith(f"  {item_id}  ")]
            self.assertEqual(len(mine), 1, text)
            self.assertIn("withheld: this source cannot be shown or cited for this viewer", mine[0])
        # The rows citing the source this reader may see are shown whole.
        self.assertIn(f"source {self.uid} lines 3-3  The workshop is held at the Barn.", text)

    def test_control_a_reader_who_may_see_the_cited_source_sees_the_row_whole(self):
        hidden = self.cite_hidden_rows()
        code, text = self.worksheet("--source", self.uid)
        self.assertEqual(code, 0, text)
        self.assertIn(f"source {hidden} lines 7-9  SECRET-ACQUISITION of Acme is approved", text)
        self.assertIn("SECRET-BUDGET is two million.", text)

    def test_a_row_citing_a_uid_with_no_record_is_withheld_even_from_a_permitted_reader(self):
        """Evidence that names no record is never a source anyone may see. Its own test, not part of the control
        above: the lead's review of the fix round (Talos T127) found the assertion had been removed from there."""
        self.cite_hidden_rows()
        code, text = self.worksheet("--source", self.uid)
        self.assertEqual(code, 0, text)
        self.assertNotIn("SECRET-UNKNOWN", text)
        self.assertNotIn("cccc0000f00d", text)
        self.assertNotIn("lines 13-14", text)

    def test_evidence_that_names_no_source_is_withheld_even_from_a_permitted_reader(self):
        """Second review of the fix round, F5: a mapping with no `source`, or a null one, is unusable evidence."""
        data = self.root / "vault/lists" / f"{LIST}.jsonl"
        rows = [json.loads(line) for line in data.read_text().splitlines()]
        rows += [{"item_id": "r48", "item_status": "proposed", "item_text": "SECRET-PATHLESS proposal",
                  "item_owner": "mara", "item_evidence": {"path": "elsewhere/minute.md", "first_line": 15,
                                                          "last_line": 16}},
                 {"item_id": "r49", "item_status": "accepted", "item_text": "SECRET-NULLSOURCE decision",
                  "item_owner": "mara", "item_accepted_at": "2026-11-30T10:00:00Z",
                  "item_evidence": {"source": None, "first_line": 17, "last_line": 18}}]
        data.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
        code, text = self.worksheet("--source", self.uid)
        self.assertEqual(code, 0, text)
        for fact in ("SECRET-", "elsewhere/minute.md", "lines 15-16", "lines 17-18", "source None"):
            self.assertNotIn(fact, text)
        for item_id in ("r48", "r49"):
            mine = [line for line in text.splitlines() if line.startswith(f"  {item_id}  ")]
            self.assertEqual(len(mine), 1, text)
            self.assertIn("withheld", mine[0])
        # Control in the same output: a row that cites nothing at all, and rows citing a readable source, show whole.
        self.assertIn(f"source {self.uid} lines 3-3  The workshop is held at the Barn.", text)
        self.assertIn("The workshop is held at the Old Mill.", text)

    def test_a_caller_who_may_not_read_the_project_or_its_list_is_shown_none_of_it(self):
        for withheld in (LIST, PROJECT):
            with hiding(withheld):
                code, text = self.worksheet("--source", self.uid)
                _listing_code, listing = self.worksheet("--unchecked")
            self.assertNotEqual(code, 0, text)
            for output in (text, listing):
                for fact in ("The workshop is held at the Old Mill.", "Name tags", "  r1  ", LIST, "closure.md",
                             self.fingerprint(self.uid), "Rule on dates"):
                    self.assertNotIn(fact, output, withheld)
            self.assertIn(f"project {PROJECT} is unavailable to this caller", text)

    def test_a_source_longer_than_one_read_names_its_length_and_the_next_read(self):
        """Independent review F8: one read shows 65 lines; a longer source says how long it is and how to read on."""
        self.plant(INBOX + "/long.md", "".join(f"Line {i} of an invented long note.\n" for i in range(1, 81)))
        self.activate("R2")
        uid = self.uid_at(INBOX + "/long.md")
        _code, text = self.worksheet("--source", uid)
        self.assertIn(f"read {uid} 1 65", text)
        self.assertIn(f"it has 80 lines; read on with python3 vault/tools/tropo-evidence.py --as {ACTOR} read {uid} "
                      "66 65, and so on to line 80", text)

    def test_a_source_whose_file_is_gone_is_refused_in_those_words(self):
        """Independent review F10: a removed file is not a file whose text cannot be read."""
        (self.root / INBOX / "closure.md").unlink()
        code, text = self.worksheet("--source", self.uid)
        self.assertNotEqual(code, 0, text)
        self.assertIn("its file is not on this machine", text)
        self.assertNotIn("text-unreadable", text)
        self.assertNotIn(f"checked --source {self.uid}", text)

    def test_a_source_not_filed_in_the_project_is_refused(self):
        code, text = self.worksheet("--source", LIST)
        self.assertNotEqual(code, 0, text)
        self.assertIn("not a source filed in this project", text)
        self.assertNotIn(f"checked --source {LIST}", text)


# ==================================================================================================================== #
# AC4                                                                                                                  #
# ==================================================================================================================== #

class ReceiptClosesTheState(_Studio):
    def setUp(self):
        super().setUp()
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.plant(INBOX + "/parking.md", "# Parking\n\nParking is behind the hall.\n")
        self.activate("R1")
        self.a, self.b = self.uid_at(INBOX + "/closure.md"), self.uid_at(INBOX + "/parking.md")

    def test_closing_moves_the_source_from_unchecked_to_checked_in_both_files(self):
        self.close(self.a)
        self.assertEqual(self.both(self.a), ("checked", "checked"))

    def test_control_a_receipt_for_another_source_leaves_this_one_unchecked(self):
        self.close(self.b)
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.assertEqual(self.both(self.b), ("checked", "checked"))

    def index_state(self, uid):
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            (raw,) = db.execute("SELECT fm_json FROM entries WHERE uid=?", (uid,)).fetchone()
        return json.loads(raw).get(STATE)

    def test_the_state_survives_a_full_index_rebuild_and_a_board_rerender(self):
        from lib.project_inbox import _tool
        from tests.test_index_lifecycle import rebuild
        self.close(self.a)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "filed and checked"], cwd=self.root, check=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rebuild.rebuild_index(self.root, True, reconcile=True), 0)
            _tool("81e168d6").render_local_board(self.root, PROJECT)
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        self.assertEqual(self.both(self.b), ("unchecked", "unchecked"))
        self.assertEqual((self.index_state(self.a), self.index_state(self.b)), ("checked", "unchecked"))
        named = "\n".join(self.board(self.a, self.b))
        self.assertIn(self.b, named)
        self.assertNotIn(self.a, named)

    def test_the_state_survives_a_full_pair_rerender(self):
        """The most dangerous direction: every source looking checked (no state) after a re-render."""
        self.close(self.a)
        for uid in (self.a, self.b):
            done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-batch.py"), "refresh", "--uid", uid,
                                   "--executive", ACTOR, "--studio-root", str(self.root)],
                                  cwd=self.root, capture_output=True, text=True, timeout=240)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        self.assertEqual(self.both(self.b), ("unchecked", "unchecked"))
        # The re-render drops the source's direct project edge (base behaviour); the worksheet still finds it in the
        # project through its folder, and the listing still names it.
        code, text = self.worksheet("--source", self.b)
        self.assertEqual(code, 0, text)
        self.assertIn(check_command(self.b), self.worksheet("--unchecked")[1])

    # -- a check belongs to a content version (Argus A225, ruling 3) ----------------------------------------- #

    def test_changed_content_returns_a_checked_source_to_unchecked_with_its_date_refreshed(self):
        self.close(self.a)
        (self.root / INBOX / "closure.md").write_text("# Closure meeting notes, 2 December 2026\n\nThe Mill reopens.\n")
        receipt = self.activate("R2")
        self.assertIn("Refreshed locally", receipt)
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"), receipt)
        self.assertEqual(self.both(self.a, "source_date"), ("2026-12-02", "2026-12-02"))
        self.assertEqual(self.both(self.a, "source_date_basis"), ("stated", "stated"))
        self.assertIn(check_line(self.a), receipt.splitlines(), receipt)

    def test_control_a_touch_or_an_identical_refile_keeps_the_check(self):
        self.close(self.a)
        path = self.root / INBOX / "closure.md"
        os.utime(path, (1_950_000_000, 1_950_000_000))
        self.activate("R2")
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        path.write_bytes(path.read_bytes())
        self.activate("R3")
        self.assertEqual(self.both(self.a), ("checked", "checked"))

    def test_a_replacement_that_cannot_be_read_becomes_text_unreadable(self):
        self.close(self.b)
        (self.root / INBOX / "parking.md").write_bytes("Caf\xe9 parking behind the hall.\n".encode("latin-1"))
        self.activate("R2")
        self.assertEqual(self.both(self.b), ("text-unreadable", "text-unreadable"))

    def test_a_full_pair_rerender_of_changed_content_returns_it_to_unchecked(self):
        self.close(self.a)
        (self.root / INBOX / "closure.md").write_text("# Closure meeting notes, 2 December 2026\n\nThe Mill reopens.\n")
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-batch.py"), "refresh", "--uid", self.a,
                               "--executive", ACTOR, "--studio-root", str(self.root)],
                              cwd=self.root, capture_output=True, text=True, timeout=ACTIVATE_TIMEOUT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.assertEqual(self.both(self.a, "source_date"), ("2026-12-02", "2026-12-02"))

    def test_after_a_refresh_the_reset_survives_a_full_rebuild_and_a_board_rerender(self):
        from lib.project_inbox import _tool
        from tests.test_index_lifecycle import rebuild
        self.close(self.a)
        (self.root / INBOX / "closure.md").write_text("# Closure meeting notes, 2 December 2026\n\nThe Mill reopens.\n")
        self.activate("R2")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "refreshed"], cwd=self.root, check=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rebuild.rebuild_index(self.root, True, reconcile=True), 0)
            _tool("81e168d6").render_local_board(self.root, PROJECT)
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.assertEqual(self.index_state(self.a), "unchecked")
        self.assertTrue(any(self.a in line and "not yet checked" in line for line in self.board(self.a, self.b)))

    def test_the_worksheet_prints_the_fingerprint_a_close_must_name(self):
        _code, text = self.worksheet("--source", self.a)
        fingerprint = self.fingerprint(self.a)
        self.assertIn(f"content sha256 {fingerprint}", text)
        self.assertIn(f"checked --source {self.a} --fingerprint {fingerprint} --as {ACTOR}", text)

    def test_a_close_naming_another_version_is_refused(self):
        stale = self.fingerprint(self.a)
        (self.root / INBOX / "closure.md").write_text("# Closure update\n\nThe Mill reopens.\n")
        with self.assertRaises(ValueError):
            self.close(self.a, stale)                        # changed on disk, not yet refreshed
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.activate("R2")
        with self.assertRaises(ValueError):
            self.close(self.a, stale)                        # refreshed: the old version's receipt clears nothing
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        with self.assertRaises(ValueError):                  # the caller read the old bytes; a receipt for the new
            self.closer()(self.root, self.a, stale,          # ones does not make that read a check of them
                          event_id=self.receipt_event(self.a, self.fingerprint(self.a)))
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.close(self.a)                                   # the version read now
        self.assertEqual(self.both(self.a), ("checked", "checked"))

    def race(self, change):
        """A close of the version read now, racing a refresh that holds the index write lock: the refresh (in another
        process) takes the lock first, `change`s the file and files the project; the close waits for the lock and
        compares under it. Returns (the close's outcome or error, the state after)."""
        import threading
        read = self.fingerprint(self.a)
        script = (
            "import sys, time; from pathlib import Path\n"
            f"sys.path.insert(0, {str(TOOLS)!r})\n"
            "from lib import index_surfaces, project_inbox\n"
            "root = Path(sys.argv[1]); path = root / sys.argv[2]\n"
            "with index_surfaces.index_write_lock(root):\n"
            "    print('locked', flush=True)\n"
            "    time.sleep(1.0)\n"
            f"    {change}\n"
            "    project_inbox.file_drops(root, 'researcher', 'race')\n")
        holder = subprocess.Popen([sys.executable, "-B", "-c", script, str(self.root), INBOX + "/closure.md"],
                                  cwd=self.root, env=self.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True)
        self.assertEqual(holder.stdout.readline().strip(), "locked")
        result = {}

        def closing():
            try:
                result["outcome"] = self.close(self.a, read)
            except ValueError as exc:
                result["refused"] = str(exc)
        thread = threading.Thread(target=closing)
        thread.start()
        thread.join(ACTIVATE_TIMEOUT)
        out, err = holder.communicate(timeout=ACTIVATE_TIMEOUT)
        self.assertEqual(holder.returncode, 0, out + err)
        return result, self.both(self.a)

    def test_a_close_racing_a_refresh_of_changed_content_is_refused(self):
        result, state = self.race("path.write_text('# Closure update\\n\\nThe Mill reopens.\\n')")
        self.assertIn("refused", result, result)
        self.assertEqual(state, ("unchecked", "unchecked"))

    def test_control_a_close_racing_a_touch_is_kept(self):
        result, state = self.race("path.write_bytes(path.read_bytes())")
        self.assertEqual(result, {"outcome": "checked"})
        self.assertEqual(state, ("checked", "checked"))

    # -- the durable receipt (f01588146fda AC4 and f0152774be54 AC9, as amended) ------------------------------- #

    def test_without_a_durable_receipt_the_state_never_becomes_checked(self):
        closer, fingerprint = self.closer(), self.fingerprint(self.a)
        with self.assertRaises(ValueError):
            closer(self.root, self.a, fingerprint)                                   # no receipt named at all
        with self.assertRaises(ValueError):
            closer(self.root, self.a, fingerprint, event_id="evt_nowhere_00000001")  # a receipt nobody wrote
        with self.assertRaises(ValueError):                                          # a receipt for another source
            closer(self.root, self.a, fingerprint, event_id=self.receipt_event(self.b, self.fingerprint(self.b)))
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))

    def test_an_old_receipt_cannot_close_a_new_version(self):
        old = self.fingerprint(self.a)
        event = self.receipt_event(self.a, old)
        (self.root / INBOX / "closure.md").write_text("# Closure update\n\nThe Mill reopens.\n")
        self.activate("R2")
        with self.assertRaises(ValueError):
            self.closer()(self.root, self.a, self.fingerprint(self.a), event_id=event)
        with self.assertRaises(ValueError):
            self.closer()(self.root, self.a, self.fingerprint(self.a), receipt=self.scoped_receipt(self.a, old))
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))

    def test_a_retry_reconciles_the_state_from_the_receipt_and_the_current_fingerprint(self):
        fingerprint = self.fingerprint(self.a)
        event = self.receipt_event(self.a, fingerprint)  # written; the close itself never ran (a crash)
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.assertEqual(self.closer()(self.root, self.a, fingerprint, event_id=event), "checked")
        self.assertEqual(self.closer()(self.root, self.a, fingerprint, event_id=event), "already checked")
        self.assertEqual(self.both(self.a), ("checked", "checked"))

    def test_a_scoped_zero_proposal_receipt_survives_a_rebuild_for_an_authorized_reader(self):
        from tests.test_index_lifecycle import rebuild
        fingerprint = self.fingerprint(self.a)
        receipt = self.scoped_receipt(self.a, fingerprint)
        self.assertEqual(self.closer()(self.root, self.a, fingerprint, receipt=receipt), "checked")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "checked with a scoped receipt"], cwd=self.root, check=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rebuild.rebuild_index(self.root, True, reconcile=True), 0)
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        kept = self.pc().scoped_receipt(self.root, self.a, actor=ACTOR)
        self.assertEqual(self.as_kept(kept), receipt)
        self.assertEqual(kept["proposals"], [])
        self.assertEqual(kept["belongs_to"], "the current version")
        self.assertEqual(self.index_state(self.a), "checked")
        # A full pair re-render keeps it too.
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-batch.py"), "refresh", "--uid", self.a,
                               "--executive", ACTOR, "--studio-root", str(self.root)],
                              cwd=self.root, capture_output=True, text=True, timeout=ACTIVATE_TIMEOUT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.as_kept(self.pc().scoped_receipt(self.root, self.a, actor=ACTOR)), receipt)
        self.assertEqual(self.both(self.a), ("checked", "checked"))

    # -- every completed check's receipt is kept (Argus A225's gate on 476be1ecb4) -------------------------- #

    def history(self, uid=None, actor=ACTOR):
        reader = getattr(self.pc(), "scoped_receipts", None)
        if reader is None:
            self.fail("no reader returns every scoped receipt kept on a source")
        return [(item["source_sha256"], item["proposals"], item["belongs_to"])
                for item in reader(self.root, uid or self.a, actor=actor)]

    def test_a_second_completed_check_keeps_the_first_checks_receipt(self):
        """Version 1 closed with a scoped receipt (one proposal), a retry, then a change, a refresh and version 2 closed
        with another: both proofs stay retrievable, only the current one closes, and both survive a rebuild, a full
        re-render and a move, out of the record and its index rows."""
        from tests.test_index_lifecycle import rebuild
        first = self.fingerprint(self.a)
        one = self.scoped_receipt(self.a, first, proposals=["r9"])
        self.assertEqual(self.closer()(self.root, self.a, first, receipt=one), "checked")
        self.assertEqual(self.closer()(self.root, self.a, first, receipt=one), "already checked")
        (self.root / INBOX / "closure.md").write_text("# Closure meeting notes, 2 December 2026\n\nIt reopens.\n")
        self.activate("R2")
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        second = self.fingerprint(self.a)
        with self.assertRaises(ValueError):  # version 1's proof does not close version 2
            self.closer()(self.root, self.a, second, receipt=one)
        self.assertEqual(self.closer()(self.root, self.a, second, receipt=self.scoped_receipt(self.a, second)),
                         "checked")
        kept = self.both(self.a, "decision_check_receipt")[0]
        self.assertIn(first, kept, "the second close overwrote the only proof of the first")
        self.assertIn(second, kept)
        both = [(first, ["r9"], "an earlier version"), (second, [], "the current version")]
        self.assertEqual(self.history(), both)
        self.assertEqual(self.pc().scoped_receipt(self.root, self.a, actor=ACTOR)["source_sha256"], second)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "two checks"], cwd=self.root, check=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rebuild.rebuild_index(self.root, True, reconcile=True), 0)
        self.assertEqual(self.history(), both, "after a full rebuild")
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-batch.py"), "refresh", "--uid", self.a,
                               "--executive", ACTOR, "--studio-root", str(self.root)],
                              cwd=self.root, capture_output=True, text=True, timeout=ACTIVATE_TIMEOUT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.history(), both, "after a full re-render")
        (self.root / INBOX / "closure.md").rename(self.root / HOME / "closure.md")
        self.assertIn("Moved locally", self.activate("R3"))
        self.assertEqual(self.history(), both, "after a move")
        self.assertEqual(self.both(self.a, "decision_check_receipt")[1], "<absent>")
        self.assertNotIn("decision_check_receipt", self.index_row(self.a))
        with restricted_projection(self.root):
            self.assertEqual(self.history(actor=OUTSIDER), [])
            self.assertEqual(len(self.history(actor=INSIDER)), 2)

    def test_control_one_check_keeps_one_receipt(self):
        first = self.fingerprint(self.a)
        self.closer()(self.root, self.a, first, receipt=self.scoped_receipt(self.a, first, proposals=["r9"]))
        self.assertEqual(self.history(), [(first, ["r9"], "the current version")])

    def test_a_receipt_in_the_single_form_already_written_stays_readable(self):
        """The first builds kept one receipt object, not a list. It reads as a history of one, and a later check
        adds to it rather than replacing it."""
        from lib import import_pair
        first = self.fingerprint(self.a)
        self.close(self.a)  # closed by the ordinary event, then the single scoped form written as earlier builds did
        companion = self.root / self.entry(self.a)["source_sidecar"]
        import_pair.patch_location(companion, {"decision_check_receipt": json.dumps(
            self.scoped_receipt(self.a, first, proposals=["r9"]), sort_keys=True)})
        single = self.pc().scoped_receipt(self.root, self.a, actor=ACTOR)
        self.assertIsNotNone(single, "the single receipt form already written cannot be read")
        self.assertEqual((single["proposals"], single["belongs_to"]), (["r9"], "the current version"))
        (self.root / INBOX / "closure.md").write_text("# Closure meeting notes, 2 December 2026\n\nIt reopens.\n")
        self.activate("R2")
        second = self.fingerprint(self.a)
        self.closer()(self.root, self.a, second, receipt=self.scoped_receipt(self.a, second))
        self.assertIn(first, self.both(self.a, "decision_check_receipt")[0], "the single form was replaced")
        self.assertEqual(self.history(), [(first, ["r9"], "an earlier version"), (second, [], "the current version")])

    def as_kept(self, kept):
        """The receipt's own keys, as it was given (`belongs_to` is what the reader adds)."""
        return {key: value for key, value in (kept or {}).items() if key != "belongs_to"}

    # -- the second independent read's F6 ------------------------------------------------------------------- #

    def test_a_scoped_receipt_read_after_a_reset_says_it_belongs_to_an_earlier_version(self):
        fingerprint = self.fingerprint(self.a)
        self.closer()(self.root, self.a, fingerprint, receipt=self.scoped_receipt(self.a, fingerprint))
        (self.root / INBOX / "closure.md").write_text("# Closure update\n\nThe Mill reopens.\n")
        self.assertEqual(self.pc().scoped_receipt(self.root, self.a, actor=ACTOR).get("belongs_to"),
                         "an earlier version")                                          # changed, not yet refreshed
        self.activate("R2")
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        kept = self.pc().scoped_receipt(self.root, self.a, actor=ACTOR)
        self.assertEqual(kept.get("belongs_to"), "an earlier version", kept)          # reset: kept as history
        self.assertEqual(kept["source_sha256"], fingerprint)

    def index_row(self, uid):
        rows = [json.loads(line) for line in (self.root / "vault/00-index.jsonl").read_text().splitlines()
                if f'"{uid}"' in line]
        return next(row for row in rows if row.get("uid") == uid)

    def test_the_scoped_receipt_is_kept_out_of_the_index_rows(self):
        """It lives on the companion, the pair's authority, which the index never reads; the record, and so its
        index rows (the jsonl row and the sqlite row's frontmatter), carry the state and the version alone."""
        from tests.test_index_lifecycle import rebuild
        fingerprint = self.fingerprint(self.a)
        self.closer()(self.root, self.a, fingerprint, receipt=self.scoped_receipt(self.a, fingerprint))
        sidecar, record = self.both(self.a, "decision_check_receipt")
        self.assertNotEqual(sidecar, "<absent>")
        self.assertEqual(record, "<absent>")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "checked with a scoped receipt"], cwd=self.root, check=True)
        for when in ("after the close", "after a full rebuild"):
            row = self.index_row(self.a)
            self.assertEqual((row.get("decision_check"), row.get("decision_check_version")), ("checked", fingerprint),
                             when)
            self.assertNotIn("decision_check_receipt", row, when)
            with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
                (raw,) = db.execute("SELECT fm_json FROM entries WHERE uid=?", (self.a,)).fetchone()
            self.assertNotIn("decision_check_receipt", json.loads(raw), when)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rebuild.rebuild_index(self.root, True, reconcile=True), 0)

    def test_a_mounted_projection_never_carries_the_scoped_receipt(self):
        """Second review of the fix round, item 7. A mounted pair's projection (the record the index reads) is
        rendered by copying its whole sidecar (`render_projection_from_sidecar`, what folder reconcile writes). A
        sidecar holding a scoped receipt must not carry it into the projection. (No route writes one there today: a
        companion outside the Studio is refused by the close, and filing never marks a mounted pair; this keeps it so.)
        Control in the same render: the state and the checked version are carried."""
        from lib.project_inbox import _tool
        fingerprint = self.fingerprint(self.a)
        self.closer()(self.root, self.a, fingerprint, receipt=self.scoped_receipt(self.a, fingerprint))
        companion = self.root / self.entry(self.a)["source_sidecar"]
        self.assertIn("decision_check_receipt:", companion.read_text())
        walker = _tool("tropo-import-walker")
        projection = walker.render_projection_from_sidecar(companion, self.root / INBOX / "closure.md",
                                                           mount_uid="aaaa0000m0f1", mount_root=self.root / INBOX)
        head = projection.split("\n---\n", 1)[0]
        self.assertNotIn("decision_check_receipt", head)
        self.assertRegex(head, r'(?m)^decision_check: "?checked"?$')
        self.assertIn(fingerprint, head)

    def test_a_receipt_naming_another_project_or_another_list_closes_nothing(self):
        fingerprint = self.fingerprint(self.a)
        right = self.scoped_receipt(self.a, fingerprint)
        for wrong in (dict(right, project=SIBLING), dict(right, list="aaaa000000d2")):
            with self.assertRaises(ValueError, msg=wrong):
                self.closer()(self.root, self.a, fingerprint, receipt=wrong)
        for event in (self.receipt_event(self.a, fingerprint, project=SIBLING),
                      self.receipt_event(self.a, fingerprint, list_uid="aaaa000000d2")):
            with self.assertRaises(ValueError, msg=event):
                self.closer()(self.root, self.a, fingerprint, event_id=event)
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))

    def test_a_retry_after_a_kill_between_the_two_file_writes_repairs_the_pair(self):
        """A kill after the companion was placed and before the record was: the companion says checked, the record
        unchecked. The board shows it unchecked (the safe side); the retry with the same receipt repairs the pair."""
        from lib import import_pair
        fingerprint = self.fingerprint(self.a)
        receipt = self.scoped_receipt(self.a, fingerprint)
        companion = self.root / self.entry(self.a)["source_sidecar"]
        import_pair.patch_location(companion, {"decision_check": "checked", "decision_check_version": fingerprint,
                                               "decision_check_receipt": json.dumps(receipt, sort_keys=True)})
        self.assertEqual(self.both(self.a), ("checked", "unchecked"))
        torn = self.pc().board_section(PROJECT, LIST, [self.entry(self.a)])  # what the board reads: the record
        try:
            outcome = self.closer()(self.root, self.a, fingerprint, receipt=receipt)
        except ValueError as exc:
            self.fail(f"the retry refused instead of repairing the pair: {exc}")
        self.assertTrue(any(self.a in line and "not yet checked" in line for line in torn), torn)  # the safe side
        self.assertEqual(outcome, "checked")
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        self.assertEqual(self.both(self.a, "decision_check_version"), (fingerprint, fingerprint))
        # The repair re-writes the receipt it already kept: a retry adds nothing (Argus A225's gate on 476be1ecb4).
        self.assertEqual(self.history(), [(fingerprint, [], "the current version")])
        self.assertNotIn(self.a, "\n".join(self.board(self.a, self.b)))

    def test_control_a_retry_on_a_pair_that_agrees_writes_nothing(self):
        fingerprint = self.fingerprint(self.a)
        receipt = self.scoped_receipt(self.a, fingerprint)
        self.assertEqual(self.closer()(self.root, self.a, fingerprint, receipt=receipt), "checked")
        record = self.entry(self.a)
        files = [self.root / record["source_sidecar"], self.studio.files / f"{self.a}.md",
                 self.root / "vault/00-index.jsonl", self.root / "vault/00-index.sqlite"]
        before = [path.read_bytes() for path in files]
        self.assertEqual(self.closer()(self.root, self.a, fingerprint, receipt=receipt), "already checked")
        self.assertEqual([path.read_bytes() for path in files], before)

    # -- Argus A226's gate on 7e5c0db65a: a close whose index refresh failed -------------------------------------- #

    def test_a_close_whose_index_refresh_failed_says_it_is_checked_and_a_retry_repairs_the_index(self):
        """The pair write landed and the index writer then failed: the report says the pair IS checked (never that the
        check stays open), and the retry, which finds the version already checked, repairs the index row before it
        says so. Index and board then agree with the files."""
        fingerprint = self.fingerprint(self.a)
        event = self.receipt_event(self.a, fingerprint)
        with index_writer_fails_for(self.a):
            with self.assertRaises(ValueError) as caught:
                self.closer()(self.root, self.a, fingerprint, event_id=event)
        said = str(caught.exception)
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        self.assertIn(f"{self.a} is checked", said, "the report does not say what persisted")
        self.assertNotIn("stays open", said)
        self.assertIn("run the same command again", said)
        self.assertEqual(index_states(self.root, self.a), ("unchecked", "unchecked"), "fixture: the index did not lag")
        self.assertEqual(self.closer()(self.root, self.a, fingerprint, event_id=event), "already checked")
        self.assertEqual(index_states(self.root, self.a), ("checked", "checked"), "the retry left the index row stale")
        self.assertNotIn(self.a, "\n".join(self.board(self.a, self.b)))

    def test_a_close_whose_index_writer_raises_says_it_is_checked_and_a_retry_repairs_it(self):
        """Argus A226's gate on dff009c717: a raised read error reached the generic path and reported the check open
        although both files were checked and the receipt existed."""
        fingerprint = self.fingerprint(self.a)
        event = self.receipt_event(self.a, fingerprint)
        said = ""
        with index_writer_fails_for(self.a, raising=True):
            try:
                self.closer()(self.root, self.a, fingerprint, event_id=event)
            except ValueError as caught:
                said = str(caught)
            except OSError as bare:
                self.fail(f"the raised error went past the pending-index result: {bare}")
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        self.assertIn(f"{self.a} is checked", said)
        self.assertNotIn("stays open", said)
        self.assertEqual(self.closer()(self.root, self.a, fingerprint, event_id=event), "already checked")
        self.assertEqual(index_states(self.root, self.a), ("checked", "checked"), "the retry left the row stale")

    def test_a_retry_that_cannot_read_the_index_says_it_is_checked_and_pending(self):
        from lib import project_check
        fingerprint = self.fingerprint(self.a)
        event = self.receipt_event(self.a, fingerprint)
        self.closer()(self.root, self.a, fingerprint, event_id=event)
        said = ""
        with mock.patch.object(project_check, "stale_index", side_effect=OSError(5, "Input/output error")):
            try:
                self.closer()(self.root, self.a, fingerprint, event_id=event)
            except ValueError as caught:
                said = str(caught)
            except OSError as bare:
                self.fail(f"the raised error went past the pending-index result: {bare}")
        self.assertIn(f"{self.a} is checked", said)

    def test_a_retry_whose_index_refresh_fails_again_says_so(self):
        fingerprint = self.fingerprint(self.a)
        event = self.receipt_event(self.a, fingerprint)
        with index_writer_fails_for(self.a):
            with self.assertRaises(ValueError):
                self.closer()(self.root, self.a, fingerprint, event_id=event)
            with self.assertRaises(ValueError) as again:
                self.closer()(self.root, self.a, fingerprint, event_id=event)
        self.assertIn(f"{self.a} is checked", str(again.exception))
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        self.assertEqual(index_states(self.root, self.a), ("unchecked", "unchecked"))

    def test_a_fault_after_the_state_is_placed_never_leaves_it_checked_without_its_receipt(self):
        """The scoped receipt goes in the SAME write as the state: no second write of the companion may follow, so a
        fault on one leaves no `checked` state whose receipt was never kept."""
        from lib import import_pair
        fingerprint = self.fingerprint(self.a)
        companion = (self.root / self.entry(self.a)["source_sidecar"]).resolve()
        real, placed = import_pair._place, []

        def faulty(tmp, final):
            if Path(final).resolve() == companion:
                placed.append(final)
                if len(placed) > 1:
                    raise OSError("injected fault on a second write of the companion")
            return real(tmp, final)
        with mock.patch.object(import_pair, "_place", faulty):
            with contextlib.suppress(OSError):
                self.closer()(self.root, self.a, fingerprint, receipt=self.scoped_receipt(self.a, fingerprint))
        state, receipt = self.both(self.a)[0], self.both(self.a, "decision_check_receipt")[0]
        self.assertTrue(state != "checked" or receipt != "<absent>", (state, receipt))
        self.assertEqual(len(placed), 1, "the companion was written more than once for one close")

    # -- the second review of the fix round ------------------------------------------------------------------ #

    def relink_lost_companion(self, uid, name):
        """Close `uid` with a scoped receipt, commit, move its file into the project home and lose its companion; the
        activation asks for a relink; run the printed `relink --uid`. Returns the relink's completed process."""
        fingerprint = self.fingerprint(uid)
        self.assertEqual(self.closer()(self.root, uid, fingerprint, receipt=self.scoped_receipt(uid, fingerprint)),
                         "checked")
        companion = self.root / self.entry(uid)["source_sidecar"]
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "closed"], cwd=self.root, check=True)
        (self.root / INBOX / name).rename(self.root / HOME / name)
        companion.unlink()
        self.activate("R2")
        return subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-walker.py"), "--studio-root",
                               str(self.root), "relink", f"{HOME}/{name}", "--executive", ACTOR, "--uid", uid],
                              cwd=self.root, capture_output=True, text=True, timeout=ACTIVATE_TIMEOUT, env=self.env())

    def test_a_companion_rebuilt_from_the_record_returns_a_checked_source_to_unchecked(self):
        """The scoped receipt lived on the lost companion alone, so the rebuilt pair has no proof of the check."""
        self.plant(INBOX + "/minutes.md", "# Minutes, 3 March 2026\n\nThe Old Mill is closed.\n")
        self.activate("R1b")
        uid = self.uid_at(INBOX + "/minutes.md")
        done = self.relink_lost_companion(uid, "minutes.md")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.uid_at(HOME + "/minutes.md"), uid)
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"))
        self.assertEqual(self.both(uid, "decision_check_version"), ("<absent>", "<absent>"))
        self.assertIsNone(self.pc().scoped_receipt(self.root, uid, actor=ACTOR))
        self.assertTrue(any(uid in line and "not yet checked" in line for line in self.board(uid)))
        self.assertEqual(self.both(uid, "source_date"), ("2026-03-03", "2026-03-03"))

    def test_a_relink_of_an_undated_source_with_a_lost_companion_completes(self):
        """The common case: an unknown date is `source_date: null`, which the rebuild used to refuse to round-trip."""
        done = self.relink_lost_companion(self.a, "closure.md")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.uid_at(HOME + "/closure.md"), self.a)
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.assertEqual(self.both(self.a, "source_date_basis"), ("unknown", "unknown"))

    def test_control_a_move_that_keeps_its_companion_keeps_the_check_and_its_receipt(self):
        fingerprint = self.fingerprint(self.a)
        self.closer()(self.root, self.a, fingerprint, receipt=self.scoped_receipt(self.a, fingerprint))
        (self.root / INBOX / "closure.md").rename(self.root / HOME / "closure.md")
        self.assertIn("Moved locally", self.activate("R2"))
        self.assertEqual(self.both(self.a), ("checked", "checked"))
        self.assertEqual(self.pc().scoped_receipt(self.root, self.a, actor=ACTOR)["belongs_to"], "the current version")

    def test_a_pair_torn_the_other_way_reads_unchecked_everywhere_and_a_close_repairs_it(self):
        """Companion `unchecked` (a reset killed after placing it), record `checked`, content unchanged: when the two
        disagree, unchecked wins, on the board, the listing and the worksheet; the next close repairs the pair."""
        from lib import import_pair
        self.close(self.a)
        import_pair.patch_location(self.root / self.entry(self.a)["source_sidecar"], {"decision_check": "unchecked"})
        self.assertEqual(self.both(self.a), ("unchecked", "checked"))
        self.assertIn(check_command(self.a), self.worksheet("--unchecked")[1])
        _code, sheet = self.worksheet("--source", self.a)
        self.assertTrue(any(line.strip().startswith("state unchecked ") for line in sheet.splitlines()), sheet)
        self.assertTrue(any(self.a in line and "not yet checked" in line for line in self.board(self.a, self.b)))
        self.assertEqual(self.close(self.a), "checked")
        self.assertEqual(self.both(self.a), ("checked", "checked"))

    def test_a_manifest_import_over_a_changed_filed_source_resets_its_check(self):
        """Second independent read F4. `tropo-import-batch.py apply` with a manifest naming a filed project source
        reaches it (a current identity's default is preserve: `_preserved_meta`), and recomputes its content facts. A
        changed file must not keep the check of its earlier version."""
        self.close(self.a)
        (self.root / INBOX / "closure.md").write_text("# Closure meeting notes, 2 December 2026\n\nThe Mill reopens.\n")
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps({"batch": {"run": "f4-r1"}, "files": [{"source": INBOX + "/closure.md"}]}))
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-batch.py"), "apply", str(manifest),
                               "--executive", ACTOR, "--studio-root", str(self.root)],
                              cwd=self.root, capture_output=True, text=True, timeout=ACTIVATE_TIMEOUT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("refreshed", done.stdout)
        self.assertEqual(self.both(self.a, "content_sha256")[0], self.fingerprint(self.a), "the facts were not taken")
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.assertEqual(self.both(self.a, "source_date"), ("2026-12-02", "2026-12-02"))

    def test_control_a_manifest_import_over_an_unchanged_filed_source_keeps_its_check(self):
        self.close(self.a)
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps({"batch": {"run": "f4-r2"}, "files": [{"source": INBOX + "/closure.md"}]}))
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-batch.py"), "apply", str(manifest),
                               "--executive", ACTOR, "--studio-root", str(self.root)],
                              cwd=self.root, capture_output=True, text=True, timeout=ACTIVATE_TIMEOUT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.both(self.a), ("checked", "checked"))

    def test_a_reader_outside_the_sources_audience_gets_no_scoped_receipt(self):
        fingerprint = self.fingerprint(self.a)
        self.closer()(self.root, self.a, fingerprint, receipt=self.scoped_receipt(self.a, fingerprint))
        with restricted_projection(self.root):
            self.assertIsNone(self.pc().scoped_receipt(self.root, self.a, actor=OUTSIDER))
            self.assertEqual(self.pc().scoped_receipt(self.root, self.a, actor=INSIDER)["source"], self.a)

    def test_a_failed_receipt_write_leaves_the_source_pending(self):
        from lib import import_pair
        fingerprint = self.fingerprint(self.a)
        entry = self.studio.files / f"{self.a}.md"
        real = import_pair._place

        def faulty(tmp, final):
            if Path(final) == entry:
                raise OSError("injected fault while the scoped receipt is written")
            return real(tmp, final)
        with mock.patch.object(import_pair, "_place", faulty):
            with self.assertRaises(OSError):
                self.closer()(self.root, self.a, fingerprint, receipt=self.scoped_receipt(self.a, fingerprint))
        self.assertEqual(self.both(self.a), ("unchecked", "unchecked"))
        self.assertEqual(self.both(self.a, "decision_check_receipt"), ("<absent>", "<absent>"))
        self.assertTrue(any(self.a in line and "not yet checked" in line for line in self.board(self.a, self.b)))

    def test_a_checked_source_whose_file_changed_is_named_again_before_any_refresh(self):
        self.close(self.a)
        self.assertNotIn(self.a, "\n".join(self.board(self.a, self.b)))
        (self.root / INBOX / "closure.md").write_text("# Closure update\n\nThe Mill reopens.\n")
        lines = self.board(self.a, self.b)
        self.assertTrue(any(self.a in line and "not yet checked" in line for line in lines), lines)

    def test_the_listing_and_the_worksheet_give_the_boards_answer_for_a_changed_file(self):
        """Second independent read F2: the board named it, the listing left it out and the worksheet said `checked`
        while the close was refused. All three read one answer."""
        self.close(self.a)
        (self.root / INBOX / "closure.md").write_text("# Closure update\n\nThe Mill reopens.\n")
        _code, listing = self.worksheet("--unchecked")
        self.assertIn(check_command(self.a), listing)
        _code, sheet = self.worksheet("--source", self.a)
        state = [line.strip() for line in sheet.splitlines() if line.strip().startswith("state ")]
        self.assertEqual(len(state), 1, sheet)
        self.assertTrue(state[0].startswith("state unchecked "), state)
        self.assertIn("a close waits until the next activation refreshes it", sheet)
        self.assertTrue(any(self.a in line and "not yet checked" in line for line in self.board(self.a, self.b)))

    def test_control_an_unchanged_checked_source_reads_checked_on_all_three(self):
        self.close(self.a)
        self.assertNotIn(self.a, "\n".join(self.board(self.a, self.b)))
        self.assertNotIn(self.a, self.worksheet("--unchecked")[1])
        _code, sheet = self.worksheet("--source", self.a)
        self.assertTrue(any(line.strip().startswith("state checked ") for line in sheet.splitlines()), sheet)
        self.assertNotIn("a close waits", sheet)

    def test_a_moved_file_keeps_its_state_and_its_date(self):
        before = (self.both(self.b), self.both(self.b, "source_date_basis"))
        self.assertEqual(before, (("unchecked", "unchecked"), ("unknown", "unknown")))
        moved = self.root / HOME / "parking.md"
        (self.root / INBOX / "parking.md").rename(moved)
        receipt = self.activate("R2")
        self.assertIn("Moved locally", receipt)
        self.assertEqual(self.uid_at(HOME + "/parking.md"), self.b)
        self.assertEqual((self.both(self.b), self.both(self.b, "source_date_basis")), before)


# ==================================================================================================================== #
# AC5                                                                                                                  #
# ==================================================================================================================== #

class BoardListsUncheckedSources(_Studio):
    def test_two_filed_sources_appear_then_one_closes_and_the_board_names_exactly_the_other(self):
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.plant(INBOX + "/parking.md", "# Parking\n\nParking is behind the hall.\n")
        self.activate("R1")
        a, b = self.uid_at(INBOX + "/closure.md"), self.uid_at(INBOX + "/parking.md")
        inbox = str(front(self.root / INBOX / ".tropo-studio/.tropo-folder.md")["uid"])
        first = self.board(inbox, a, b)
        self.assertEqual(len([line for line in first if "not yet checked" in line]), 2, first)
        for uid in (a, b):
            self.assertTrue(any(uid in line and "not yet checked" in line for line in first), first)
        self.close(a)
        second = self.board(inbox, a, b)
        named = [line for line in second if "not yet checked" in line]
        self.assertEqual(len(named), 1, second)
        self.assertIn(b, named[0])
        self.assertNotIn(a, "\n".join(second))

    def test_the_section_names_no_source_its_audience_may_not_see(self):
        """Second independent read F1: the board section function applies the same rules as the worksheet and the
        listing, for the board's audience: a member the audience may not see is not named."""
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.plant(INBOX + "/parking.md", "# Parking\n\nParking is behind the hall.\n")
        self.activate("R1")
        a, b = self.uid_at(INBOX + "/closure.md"), self.uid_at(INBOX + "/parking.md")
        named = "\n".join(self.board(a, b, visible=lambda uids: set(uids) - {a}))
        self.assertNotIn(a, named)
        self.assertNotIn("Closure notice", named)
        self.assertNotIn("closure.md", named)
        self.assertIn(b, named)

    def test_the_section_does_not_name_a_list_its_audience_may_not_see(self):
        """Second review of the fix round, F6: the list uid is checked like everything else the section names."""
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.activate("R1")
        a = self.uid_at(INBOX + "/closure.md")
        named = "\n".join(self.board(a, visible=lambda uids: set(uids) - {LIST}))
        self.assertNotIn(LIST, named)
        self.assertIn("the project's decision list", named)
        self.assertIn(a, named)
        (self.root / "vault/lists" / f"{LIST}.jsonl").unlink()  # a list that cannot be read: its path names the uid
        named = "\n".join(self.board(a, visible=lambda uids: set(uids) - {LIST}))
        self.assertNotIn(LIST, named)
        self.assertIn("cannot be read now", named)

    def test_control_an_audience_that_may_see_the_list_is_told_its_uid(self):
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.activate("R1")
        a = self.uid_at(INBOX + "/closure.md")
        self.assertIn(f"the decision list `{LIST}`", "\n".join(self.board(a)))

    def test_control_an_audience_that_may_see_both_sees_both(self):
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.plant(INBOX + "/parking.md", "# Parking\n\nParking is behind the hall.\n")
        self.activate("R1")
        a, b = self.uid_at(INBOX + "/closure.md"), self.uid_at(INBOX + "/parking.md")
        named = "\n".join(self.board(a, b))
        self.assertIn(a, named)
        self.assertIn(b, named)

    def test_a_project_with_none_prints_no_section(self):
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.activate("R1")
        uid = self.uid_at(INBOX + "/closure.md")
        self.close(uid)
        self.assertEqual(self.board(uid), [])

    def test_the_pure_section_lists_only_unchecked_and_unreadable_sources(self):
        records = [
            {"uid": "f00000000001", "type": "external-artifact", "title": "a.md", "created": "2026-12-01",
             STATE: "unchecked", "source_date": None, "source_date_basis": "unknown"},
            {"uid": "f00000000002", "type": "external-artifact", "title": "b.md", "created": "2026-12-02",
             STATE: "checked"},
            {"uid": "f00000000003", "type": "external-artifact", "title": "c.md", "created": "2026-12-03"},
            {"uid": "f00000000004", "type": "external-artifact", "title": "d.docx", "created": "2026-12-04",
             STATE: "text-unreadable"},
            {"uid": "f00000000005", "type": "note", "title": "e", STATE: "unchecked"},
        ]
        lines = self.pc().board_section(PROJECT, LIST, records)
        text = "\n".join(lines)
        self.assertIn("f00000000001", text)
        self.assertIn("filed 2026-12-01", text)
        self.assertIn("f00000000004", text)
        for absent in ("f00000000002", "f00000000003", "f00000000005"):
            self.assertNotIn(absent, text)
        self.assertEqual(self.pc().board_section(PROJECT, LIST, records[1:3]), [])


# ==================================================================================================================== #
# AC6                                                                                                                  #
# ==================================================================================================================== #

class UnreadableTextIsItsOwnState(_Studio):
    TEXT = "The Old Mill is closed for repairs in March."

    def setUp(self):
        super().setUp()
        self.name_list(accepted(3))

    def test_a_word_file_with_no_extracted_text_is_marked_text_unreadable(self):
        self.plant(INBOX + "/closure.docx", docx_bytes(self.TEXT))
        receipt = self.activate("R1")
        uid = self.uid_at(INBOX + "/closure.docx")
        self.assertEqual(self.both(uid), ("text-unreadable", "text-unreadable"), receipt)
        mine = [line for line in self.check_lines(receipt) if uid in line]
        self.assertEqual(len(mine), 1, receipt)
        self.assertTrue(mine[0].startswith(f"{CHECK_PREFIX} {uid} is text-unreadable"), mine)
        self.assertIn("cannot be read yet", mine[0])
        self.assertNotIn("check --source", mine[0])

    def test_control_the_same_text_as_markdown_is_marked_unchecked(self):
        self.plant(INBOX + "/closure.md", self.TEXT + "\n")
        receipt = self.activate("R1")
        uid = self.uid_at(INBOX + "/closure.md")
        self.assertEqual(self.both(uid), ("unchecked", "unchecked"), receipt)
        self.assertIn(check_line(uid), receipt.splitlines())

    def test_the_board_says_so_in_its_own_words(self):
        self.plant(INBOX + "/closure.docx", docx_bytes(self.TEXT))
        self.plant(INBOX + "/parking.md", "Parking is behind the hall.\n")
        self.activate("R1")
        word, note = self.uid_at(INBOX + "/closure.docx"), self.uid_at(INBOX + "/parking.md")
        lines = self.board(word, note)
        mine = [line for line in lines if word in line]
        self.assertEqual(len(mine), 1, lines)
        self.assertIn("text cannot be read yet", mine[0])
        self.assertNotIn("not yet checked", mine[0])
        self.assertTrue(any(note in line and "not yet checked" in line for line in lines), lines)

    def test_a_type_the_extractor_cannot_read_is_not_promised_the_extractor(self):
        """Independent review F4: `tropo-extract-text.py sync` reads Word, PowerPoint, Excel and PDF only. For any other
        unreadable file the remedy is what a person can do: add a Markdown or text copy. (A Markdown or text file that
        is not UTF-8 is told that instead: the test below.)"""
        self.plant(INBOX + "/mail.eml", "From: a@x.example\nTo: b@x.example\nSubject: s\n\nThe Old Mill is closed.\n")
        self.activate("R1")
        uids = [self.uid_at(INBOX + "/mail.eml")]
        lines = self.board(*uids)
        for uid in uids:
            self.assertEqual(self.both(uid), ("text-unreadable", "text-unreadable"))
            mine = [line for line in lines if uid in line]
            self.assertEqual(len(mine), 1, lines)
            self.assertNotIn("tropo-extract-text", mine[0])
            self.assertIn("Markdown or text copy", mine[0])
            _code, text = self.worksheet("--source", uid)
            self.assertNotIn("tropo-extract-text", text)
            self.assertIn("Markdown or text copy", text)

    def test_a_markdown_or_text_file_that_is_not_utf8_is_told_so(self):
        """Second independent read F6: not that the Studio cannot read this kind of file, which is wrong for Markdown."""
        self.plant(INBOX + "/latin.md", "# Caf\xe9\n\nCaf\xe9 au lait is served at the Old Mill.\n".encode("latin-1"))
        self.plant(INBOX + "/latin.txt", "Caf\xe9 au lait is served at the Old Mill.\n".encode("latin-1"))
        self.activate("R1")
        uids = [self.uid_at(INBOX + "/latin.md"), self.uid_at(INBOX + "/latin.txt")]
        for uid in uids:
            self.assertEqual(self.both(uid), ("text-unreadable", "text-unreadable"))
            _code, text = self.worksheet("--source", uid)
            self.assertIn("not readable as UTF-8", text)
            self.assertNotIn("cannot read this kind of file", text)
            self.assertNotIn("tropo-extract-text", text)
            mine = [line for line in self.board(*uids) if uid in line]
            self.assertEqual(len(mine), 1, mine)
            self.assertIn("not readable as UTF-8", mine[0])
            self.assertNotIn("cannot read this kind of file", mine[0])

    def test_control_a_word_files_remedy_is_the_extraction_sync(self):
        self.plant(INBOX + "/closure.docx", docx_bytes(self.TEXT))
        self.activate("R1")
        uid = self.uid_at(INBOX + "/closure.docx")
        mine = [line for line in self.board(uid) if uid in line]
        self.assertEqual(len(mine), 1)
        self.assertIn("tropo-extract-text.py sync", mine[0])
        self.assertIn("tropo-extract-text.py sync", self.worksheet("--source", uid)[1])

    def test_the_worksheet_refuses_to_lay_it_out_as_checkable(self):
        self.plant(INBOX + "/closure.docx", docx_bytes(self.TEXT))
        self.activate("R1")
        uid = self.uid_at(INBOX + "/closure.docx")
        code, text = self.worksheet("--source", uid)
        self.assertNotEqual(code, 0, text)
        self.assertIn("cannot be read yet", text)
        self.assertNotIn(f"checked --source {uid}", text)
        self.assertEqual(self.both(uid), ("text-unreadable", "text-unreadable"))


# ==================================================================================================================== #
# AC7                                                                                                                  #
# ==================================================================================================================== #

class ManySourcesOneCall(_Studio):
    def setUp(self):
        super().setUp()
        self.name_list(accepted(3))
        for i in range(1, 6):
            self.plant(f"{INBOX}/batch/note {i}.md", f"# Note {i}\n\nInvented note {i}.\n")
        self.receipt = self.activate("R1")
        self.uids = [self.uid_at(f"{INBOX}/batch/note {i}.md") for i in range(1, 6)]

    def test_a_folder_of_five_makes_five_states(self):
        self.assertEqual(len(set(self.uids)), 5)
        for uid in self.uids:
            self.assertEqual(self.both(uid), ("unchecked", "unchecked"), self.receipt)
            self.assertIn(check_line(uid), self.receipt.splitlines())

    def test_closing_all_five_leaves_none_unchecked(self):
        for uid in self.uids:
            self.close(uid)
        for uid in self.uids:
            self.assertEqual(self.both(uid), ("checked", "checked"))
        self.assertEqual(self.board(*self.uids), [])

    @unittest.skipUnless(lane_b(), "lane B's checked (f0152774be54 AC9) writes the receipt; not on this branch")
    def test_one_closing_call_naming_all_five_writes_five_receipts(self):
        # Each source with the fingerprint the worksheet prints for it: the close names the version that was checked
        # (f0152774be54 AC9 and this spec's AC4, as amended). Run in this process, as the worksheet cases are: this
        # fixture Studio holds no tools, so a separate process has no indexer for the whole-source rule, which then
        # fails closed and refuses every source (the in-process cache is primed in setUp).
        from lib.project_inbox import _tool
        args = [item for uid in self.uids for item in ("--source", uid, "--fingerprint", self.fingerprint(uid))]
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = _tool("tropo-project").main(["--studio", str(self.root), "--as", ACTOR, "decisions", PROJECT,
                                                "checked", *args])
        self.assertEqual(code, 0, said.getvalue())
        receipts = []
        # Every event file of the Studio: this fixture's bus is the legacy single file (vault/events/00-events.jsonl),
        # a migrated Studio's is vault/events/streams/*.jsonl.
        for stream in (self.root / "vault/events").rglob("*.jsonl"):
            for text in stream.read_text().splitlines():
                event = json.loads(text)
                if event.get("type") == "tropo.project.decisions_checked":
                    receipts.append(event["data"]["source"])
        self.assertEqual(sorted(receipts), sorted(self.uids))
        for uid in self.uids:
            self.assertEqual(self.both(uid), ("checked", "checked"))


# ==================================================================================================================== #
# AC9                                                                                                                  #
# ==================================================================================================================== #

def install_tools(case):
    """Give a fixture Studio what a real Studio has and the separate tool processes need: this tree's capsules (the
    mint registry `record` reads) and its tools (the Studio's own indexer, which the whole-source disclosure rule reads
    from `<studio>/vault/tools` and fails closed without), committed and indexed, as the decision-list suite's
    DecisionStudio does."""
    import shutil
    root = case.root
    shutil.copytree(TOOLS.parent / "capsules", root / "vault/capsules", dirs_exist_ok=True)
    tools = root / "vault/tools"
    tools.mkdir(parents=True, exist_ok=True)
    for script in TOOLS.glob("*.py"):
        shutil.copy2(script, tools / script.name)
    shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    subprocess.run(["git", "add", "vault/capsules", "vault/tools"], cwd=root, check=True, capture_output=True)
    case.studio.commit_sources("tools and capsules")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        case.studio.prime()


@unittest.skipUnless(lane_b(), "needs lane B's record, propose and checked (f0152774be54 steps 1 to 3) and the board "
                               "wiring Talos does after both branches land")
class EndToEndInAScratchStudio(_Studio):
    def setUp(self):
        super().setUp()
        install_tools(self)

    def test_file_board_worksheet_propose_close_and_board_again(self):
        from tests import test_project_bring_f015aed07f0d as bring_tests
        transcript = []

        def run(*args):
            done = bring_tests.cli(self.root, *args)
            transcript.append("$ tropo-project.py " + " ".join(args) + "\n" + done.stdout + done.stderr)
            self.assertEqual(done.returncode, 0, transcript[-1])
            return done.stdout
        for text in ("The workshop is held at the Old Mill.", "Attendance is capped at forty.",
                     "Lunch is a cold buffet."):
            run("decisions", PROJECT, "record", "--text", text, "--owner", ACTOR)
        self.plant("fair-notes/closure.md", "# Closure notice\n\nThe Old Mill is closed for repairs in March.\n")
        out = self.bring_named("fair-notes/closure.md")
        uid = self.uid_at(INBOX + "/closure.md")
        self.assertIn(check_line(uid), out.splitlines())
        board = self.root / HOME / "spring workshop-board.md"
        run("board", PROJECT)
        self.assertIn(uid, board.read_text())
        self.assertIn("not yet checked", board.read_text())
        sheet = run("decisions", PROJECT, "check", "--source", uid)
        # The worksheet prints the closing command with the version it laid out; the close is that command.
        closing = [line.split("close:", 1)[1].split() for line in sheet.splitlines() if line.strip().startswith("close:")]
        self.assertEqual(len(closing), 1, sheet)
        fingerprint = closing[0][closing[0].index("--fingerprint") + 1]
        self.assertEqual(fingerprint, self.fingerprint(uid), sheet)
        run("decisions", PROJECT, "propose", "--replaces", "r1", "--text", "The workshop is held at the Barn.",
            "--source", uid, "--first-line", "3", "--last-line", "3", "--why", "the mill is closed")
        run("decisions", PROJECT, "checked", "--source", uid, "--fingerprint", fingerprint)
        run("board", PROJECT)
        text = board.read_text()
        self.assertNotIn("not yet checked", text)
        self.assertEqual(self.both(uid), ("checked", "checked"))
        # The board then shows the proposal under its decision: the proposal's line follows r1's and precedes r2's.
        lines = text.splitlines()
        r1 = [i for i, line in enumerate(lines) if line.startswith("- r1 — The workshop is held at the Old Mill.")]
        r2 = [i for i, line in enumerate(lines) if line.startswith("- r2 — ")]
        self.assertEqual((len(r1), len(r2)), (1, 1), text)
        under = [line for line in lines[r1[0] + 1:r2[0]] if line.startswith("  - proposal r4")]
        self.assertEqual(len(under), 1, text)
        self.assertIn(f"`{uid}`", under[0])
        self.assertIn("lines 3-3", under[0])
        self.assertNotIn("closed for repairs", text, "the board quoted the cited passage")


# ==================================================================================================================== #
# AC10                                                                                                                 #
# ==================================================================================================================== #

class StateHasOneWriter(_Studio):
    def setUp(self):
        super().setUp()
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.md", "# Closure notice\n\nThe Old Mill is closed.\n")
        self.activate("R1")
        self.uid = self.uid_at(INBOX + "/closure.md")
        record = self.entry(self.uid)
        self.files = (self.root / record["source_sidecar"],
                      self.studio.files / f"{self.uid}.md")

    def test_a_fault_between_the_two_files_leaves_both_with_the_old_state(self):
        from lib import import_pair
        real = import_pair._place
        entry = self.files[1]

        def faulty(tmp, final):
            if Path(final) == entry:
                raise OSError("injected fault between the two files' writes")
            return real(tmp, final)
        with mock.patch.object(import_pair, "_place", faulty):
            with self.assertRaises(OSError):
                self.close(self.uid)
        self.assertEqual(self.both(self.uid), ("unchecked", "unchecked"))
        left = [p.name for f in self.files for p in f.parent.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(left, [])

    def test_control_without_the_fault_both_carry_the_new_state(self):
        self.close(self.uid)
        self.assertEqual(self.both(self.uid), ("checked", "checked"))

    def test_a_fault_while_text_becomes_readable_leaves_both_files_text_unreadable(self):
        """The other state change, AC11's move, goes through the same one writer."""
        from lib import import_pair
        from lib.project_inbox import _tool
        self.plant(INBOX + "/notes.docx", docx_bytes("The Old Mill is closed."))
        self.activate("R2")
        word = self.uid_at(INBOX + "/notes.docx")
        data = (self.root / INBOX / "notes.docx").read_bytes()
        _tool("tropo-extract-text").cache_write(self.root, word, {
            "uid": word, "content_sha256": hashlib.sha256(data).hexdigest(), "source_filename": "notes.docx",
            "status": "ok", "chars": 23, "extracted_by": "fixture", "text": "The Old Mill is closed."})
        entry, real = self.studio.files / f"{word}.md", import_pair._place

        def faulty(tmp, final):
            if Path(final) == entry:
                raise OSError("injected fault between the two files' writes")
            return real(tmp, final)
        with mock.patch.object(import_pair, "_place", faulty):
            with self.assertRaises(OSError):
                self.pc().refresh_unreadable(self.root, [word])
        self.assertEqual(self.both(word), ("text-unreadable", "text-unreadable"))
        self.assertEqual(self.pc().refresh_unreadable(self.root, [word]), [word])
        self.assertEqual(self.both(word), ("unchecked", "unchecked"))

    def test_a_text_unreadable_source_is_not_closed_by_a_receipt(self):
        self.plant(INBOX + "/closure.docx", docx_bytes("The Old Mill is closed."))
        self.activate("R2")
        uid = self.uid_at(INBOX + "/closure.docx")
        with self.assertRaises(ValueError):
            self.close(uid)
        self.assertEqual(self.both(uid), ("text-unreadable", "text-unreadable"))


# ==================================================================================================================== #
# AC11                                                                                                                 #
# ==================================================================================================================== #

class UnreadableBecomesUnchecked(_Studio):
    TEXT = "The Old Mill is closed for repairs in March."

    def setUp(self):
        super().setUp()
        self.name_list(accepted(3))
        self.plant(INBOX + "/closure.docx", docx_bytes(self.TEXT))
        self.plant(INBOX + "/other.docx", docx_bytes("Parking is behind the hall."))
        self.activate("R1")
        self.word, self.other = self.uid_at(INBOX + "/closure.docx"), self.uid_at(INBOX + "/other.docx")

    def extract(self, uid, relative):
        from lib.project_inbox import _tool
        data = (self.root / relative).read_bytes()
        _tool("tropo-extract-text").cache_write(self.root, uid, {
            "uid": uid, "content_sha256": hashlib.sha256(data).hexdigest(), "source_filename": Path(relative).name,
            "status": "ok", "chars": len(self.TEXT), "extracted_by": "fixture", "text": self.TEXT})

    def test_the_next_worksheet_call_moves_it_to_unchecked(self):
        self.extract(self.word, INBOX + "/closure.docx")
        code, text = self.worksheet("--source", self.word)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.both(self.word), ("unchecked", "unchecked"))
        self.assertIn(f"checked --source {self.word}", text)

    def test_the_next_board_render_moves_it_and_lists_it_as_unchecked(self):
        self.extract(self.word, INBOX + "/closure.docx")
        lines = self.board(self.word, self.other)
        self.assertEqual(self.both(self.word), ("unchecked", "unchecked"))
        self.assertTrue(any(self.word in line and "not yet checked" in line for line in lines), lines)

    def test_the_board_command_moves_it_while_holding_the_index_lock(self):
        """The board render holds the index write lock for its whole run, and the move takes the same lock through the
        one pair writer and its index freshen. The real `board` command, in its own process, must neither deadlock
        (the timeout) nor fail, and must leave the source unchecked on both files and listed as such."""
        from tests import test_project_bring_f015aed07f0d as bring_tests
        install_tools(self)
        self.extract(self.word, INBOX + "/closure.docx")
        done = bring_tests.cli(self.root, "board", PROJECT, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.both(self.word), ("unchecked", "unchecked"))
        self.assertEqual(self.both(self.other), ("text-unreadable", "text-unreadable"))
        lines = (self.root / HOME / "spring workshop-board.md").read_text().splitlines()
        self.assertTrue(any(self.word in line and "not yet checked" in line for line in lines), lines)
        self.assertTrue(any(self.other in line and "text cannot be read yet" in line for line in lines), lines)
        row = [json.loads(text) for text in (self.root / "vault/00-index.jsonl").read_text().splitlines()
               if json.loads(text).get("uid") == self.word]
        self.assertEqual([r.get(STATE) for r in row], ["unchecked"], "the index row was not freshened by the move")

    def test_a_board_render_that_applies_nothing_moves_nothing(self):
        """`render_local_board(apply=False)` is a preview: wiring the section in made it write the pair."""
        install_tools(self)
        self.extract(self.word, INBOX + "/closure.docx")
        runner = ("import importlib.util, sys\n"
                  "sys.path.insert(0, sys.argv[1])\n"
                  "spec = importlib.util.spec_from_file_location('board', sys.argv[1] + '/81e168d6.py')\n"
                  "board = importlib.util.module_from_spec(spec); spec.loader.exec_module(board)\n"
                  "board.render_local_board(sys.argv[2], sys.argv[3], apply=False)\n")
        done = subprocess.run([sys.executable, "-B", "-c", runner, str(self.root / "vault" / "tools"), str(self.root),
                               PROJECT], cwd=self.root, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.both(self.word), ("text-unreadable", "text-unreadable"), "a preview wrote the pair")

    def test_a_source_of_another_project_is_refused_before_its_state_moves(self):
        """Independent review F7: membership is checked first; another project's worksheet moves nothing."""
        self.name_list(accepted(3), project=SIBLING, list_uid="aaaa000000d2", folder=self.sibling)
        self.extract(self.word, INBOX + "/closure.docx")
        code, text = self.worksheet("--source", self.word, project=SIBLING)
        self.assertNotEqual(code, 0, text)
        self.assertIn("not a source filed in this project", text)
        self.assertEqual(self.both(self.word), ("text-unreadable", "text-unreadable"))

    def test_control_a_source_still_unreadable_stays_text_unreadable_after_both_calls(self):
        self.extract(self.word, INBOX + "/closure.docx")
        self.worksheet("--source", self.other)
        lines = self.board(self.word, self.other)
        self.assertEqual(self.both(self.other), ("text-unreadable", "text-unreadable"))
        self.assertTrue(any(self.other in line and "text cannot be read yet" in line for line in lines), lines)

    # -- Argus A226's gate on 7e5c0db65a: a move whose index refresh failed ---------------------------------------- #

    def render(self, apply=True):
        """The real board render in this process: (its result, or {"refused": the error}; the board's lines)."""
        from lib.project_inbox import _tool
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                result = _tool("81e168d6").render_local_board(self.root, PROJECT, apply=apply)
        except ValueError as exc:
            result = {"refused": str(exc)}
        target = self.root / HOME / "spring workshop-board.md"
        return result, (target.read_text().splitlines() if target.is_file() else [])

    def test_a_board_render_whose_index_refresh_failed_says_what_persisted_and_the_next_repairs_it(self):
        """The render moves a newly readable source to unchecked and the index writer fails: the render says the pair
        IS unchecked and its index row is pending, and the board it writes shows the source as the pair does. The next
        render repairs the index row before it reports, and index, pair and board agree."""
        self.extract(self.word, INBOX + "/closure.docx")
        with index_writer_fails_for(self.word):
            first, lines = self.render()
        self.assertEqual(self.both(self.word), ("unchecked", "unchecked"))
        self.assertEqual(first.get("index_pending"), {self.word: "unchecked"}, first)
        self.assertTrue(any(self.word in line and "not yet checked" in line for line in lines), lines)
        self.assertEqual(index_states(self.root, self.word), ("text-unreadable", "text-unreadable"),
                         "fixture: the index row did not lag")
        second, lines = self.render()
        self.assertNotIn("refused", second, second)
        self.assertFalse(second.get("index_pending"), second)
        self.assertEqual(index_states(self.root, self.word), ("unchecked", "unchecked"),
                         "the next render left the index row stale")
        self.assertEqual(self.both(self.word), ("unchecked", "unchecked"))
        self.assertTrue(any(self.word in line and "not yet checked" in line for line in lines), lines)

    def test_a_preview_render_repairs_no_index_row(self):
        """apply=False stays read-only: a stale index row, the pair and the board are left byte for byte."""
        self.extract(self.word, INBOX + "/closure.docx")
        with index_writer_fails_for(self.word):
            self.render()
        target = self.root / HOME / "spring workshop-board.md"
        files = [target, self.root / "vault/00-index.jsonl", self.root / "vault/00-index.sqlite",
                 self.studio.files / f"{self.word}.md", self.root / self.entry(self.word)["source_sidecar"]]
        before = [path.read_bytes() for path in files]
        result, _lines = self.render(apply=False)
        self.assertNotIn("refused", result, result)
        self.assertEqual([path.read_bytes() for path in files], before, "a preview render wrote")
        self.assertEqual(index_states(self.root, self.word), ("text-unreadable", "text-unreadable"))


# ==================================================================================================================== #
# AC12                                                                                                                 #
# ==================================================================================================================== #

class ManyFilesPrintABoundedList(_Studio):
    def setUp(self):
        super().setUp()
        self.name_list(accepted(3))

    def file_folder(self, count):
        for i in range(1, count + 1):
            self.plant(f"{INBOX}/drop/note {i:02d}.md", f"Invented note {i}.\n")
        receipt = self.activate("R1")
        return receipt, [self.uid_at(f"{INBOX}/drop/note {i:02d}.md") for i in range(1, count + 1)]

    def test_a_folder_of_thirty_prints_ten_check_lines_and_one_more_line(self):
        receipt, uids = self.file_folder(30)
        checks = [line for line in self.check_lines(receipt) if line.startswith(CHECK_PREFIX)]
        more = [line for line in self.check_lines(receipt) if line.startswith(MORE_PREFIX)]
        self.assertEqual(len(checks), 10, receipt)
        self.assertEqual(len(more), 1, receipt)
        self.assertTrue(more[0].startswith(f"{MORE_PREFIX} 20 more"), more)
        self.assertIn(f"decisions {PROJECT} check --unchecked --as {ACTOR}", more[0])
        for uid in uids:
            self.assertEqual(self.both(uid), ("unchecked", "unchecked"))

    def test_the_listing_command_names_every_unchecked_source(self):
        _receipt, uids = self.file_folder(30)
        code, text = self.worksheet("--unchecked")
        self.assertEqual(code, 0, text)
        for uid in uids:
            self.assertIn(check_command(uid), text)

    def test_control_a_folder_of_ten_prints_ten_and_no_more_line(self):
        receipt, uids = self.file_folder(10)
        self.assertEqual(self.check_lines(receipt), [check_line(uid) for uid in uids], receipt)

    def test_one_bring_that_files_two_batches_prints_ten_check_lines_and_one_more_line_in_all(self):
        """Second independent read F6: the bound is per bring, not per filing pass. One bring finishes an open named
        batch (six files, left open by an interruption after its first move) and files a fresh one (ten files)."""
        receipt, filed = two_batches_in_one_bring(self)
        checks = [line for line in self.check_lines(receipt) if line.startswith(CHECK_PREFIX)]
        more = [line for line in self.check_lines(receipt) if line.startswith(MORE_PREFIX)]
        self.assertEqual(len(checks), 10, receipt)
        self.assertEqual(len(more), 1, receipt)
        self.assertTrue(more[0].startswith(f"{MORE_PREFIX} 6 more"), more)
        for uid in filed:
            self.assertEqual(self.both(uid), ("unchecked", "unchecked"))


def two_batches_in_one_bring(case):
    """Six named files, the bring interrupted after its first move (its batch stays open), then ten more: one bring
    naming all sixteen finishes the open batch and files the ten as a fresh one, two filing passes. Returns (its
    text receipt, the sixteen uids)."""
    from tests import test_project_bring_f015aed07f0d as bring_tests
    first = [f"fair-notes/a{i:02d}.md" for i in range(1, 7)]
    second = [f"fair-notes/b{i:02d}.md" for i in range(1, 11)]
    for name in first + second:
        case.plant(name, f"Invented note {name}.\n")
    args = [item for name in first for item in ("--named", name)]
    bring_tests.bring(case, PROJECT, *args, json_out=False, env={"TROPO_BRING_FAULT": "after-move"})
    case.assertFalse((case.root / first[0]).exists(), "fixture: the interrupted bring did not move its first file")
    case.assertTrue((case.root / first[1]).exists(), "fixture: the interrupted bring moved more than its first file")
    result = case.bring(PROJECT, *[item for name in first + second for item in ("--named", name)])
    case.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    filed = [case.uid_at(f"{INBOX}/{Path(name).name}") for name in first + second]
    return result.stdout, filed


# ==================================================================================================================== #
# AC13                                                                                                                 #
# ==================================================================================================================== #

EMAIL = ("From: Venue Office <office@invented.example>\nTo: researcher@invented.example\n"
         "Subject: Old Mill availability\nDate: Mon, 2 Mar 2026 09:14:00 -0500\n\n"
         "The Old Mill is booked for the whole of March. Please reply by 20 March 2026.\n")
MINUTES = "# Steering meeting, 3 November 2026\n\nWe agreed the cap stays at forty.\n"
NAMED = "# Venue notes\n\nThe hall has a ramp.\n"
UNDATED = "# Venue options\n\nPlease confirm the venue by 15 December 2026. The deadline is firm.\n"
FILES = {
    "old email.txt": (EMAIL, "2026-03-02T09:14:00-05:00", "stated"),
    "minutes.md": (MINUTES, "2026-11-03", "stated"),
    "2026-10-15 venue notes.md": (NAMED, "2026-10-15", "inferred"),
    "undated note.md": (UNDATED, None, "unknown"),
}


class SourceDateAndBasis(_Studio):
    def setUp(self):
        super().setUp()
        self.name_list(accepted(3))

    def dates(self, uid):
        return self.both(uid, "source_date"), self.both(uid, "source_date_basis")

    def assert_dated(self, uid, date, basis):
        self.assertEqual(self.dates(uid), ((date, date), (basis, basis)))

    def test_the_inbox_route_persists_each_files_date_and_basis_on_both_files(self):
        for name, (text, _date, _basis) in FILES.items():
            path = self.plant(f"{INBOX}/{name}", text)
            os.utime(path, (1_900_000_000, 1_900_000_000))  # a recent copy: the file time says nothing of the source
        self.activate("R1")
        for name, (_text, date, basis) in FILES.items():
            self.assert_dated(self.uid_at(f"{INBOX}/{name}"), date, basis)

    def test_the_bring_route_persists_them_too(self):
        for name, (text, _date, _basis) in FILES.items():
            self.plant(f"fair-notes/{name}", text)
        self.bring_named("fair-notes/minutes.md")
        self.bring_inferred_then_confirmed("fair-notes/undated note.md")
        self.assert_dated(self.uid_at(f"{INBOX}/minutes.md"), "2026-11-03", "stated")
        self.assert_dated(self.uid_at(f"{INBOX}/undated note.md"), None, "unknown")

    def test_a_calendar_date_stays_a_calendar_date(self):
        self.plant(f"{INBOX}/minutes.md", MINUTES)
        self.activate("R1")
        uid = self.uid_at(f"{INBOX}/minutes.md")
        raw = (self.studio.files / f"{uid}.md").read_text()
        self.assertIn('source_date: "2026-11-03"\n', raw)

    def test_a_deadline_or_the_file_time_never_establishes_the_date(self):
        path = self.plant(f"{INBOX}/undated note.md", UNDATED)
        os.utime(path, (1_600_000_000, 1_600_000_000))
        self.activate("R1")
        self.assert_dated(self.uid_at(f"{INBOX}/undated note.md"), None, "unknown")

    def test_rebuild_and_a_changed_mtime_leave_stored_and_displayed_values_identical(self):
        from tests.test_index_lifecycle import rebuild
        for name in ("minutes.md", "undated note.md"):
            self.plant(f"{INBOX}/{name}", FILES[name][0])
        self.activate("R1")
        uids = [self.uid_at(f"{INBOX}/{name}") for name in ("minutes.md", "undated note.md")]
        stored = [self.dates(uid) for uid in uids]
        shown = self.worksheet(*[item for uid in uids for item in ("--source", uid)])[1]
        self.assertIn("dated 2026-11-03 (basis stated)", shown)
        self.assertIn("dated unknown (basis unknown)", shown)
        for name in ("minutes.md", "undated note.md"):
            os.utime(self.root / INBOX / name, (1_950_000_000, 1_950_000_000))
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "filed"], cwd=self.root, check=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rebuild.rebuild_index(self.root, True, reconcile=True), 0)
        self.activate("R2")
        self.assertEqual([self.dates(uid) for uid in uids], stored)
        again = self.worksheet(*[item for uid in uids for item in ("--source", uid)])[1]
        self.assertEqual(again, shown)

    def test_a_legacy_source_with_no_fields_reads_as_unknown_and_stays_eligible(self):
        from lib import import_pair
        self.plant(f"{INBOX}/minutes.md", MINUTES)
        self.activate("R1")
        uid = self.uid_at(f"{INBOX}/minutes.md")
        record = self.entry(uid)
        for path in (self.root / record["source_sidecar"], self.studio.files / f"{uid}.md"):
            import_pair.patch_location(path, {"source_date": None, "source_date_basis": None})
        self.assertEqual(self.dates(uid), (("<absent>", "<absent>"), ("<absent>", "<absent>")))
        code, text = self.worksheet("--source", uid)
        self.assertEqual(code, 0, text)
        self.assertIn("dated unknown (basis unknown)", text)
        self.assertIn(f"checked --source {uid}", text)
        self.assertIn("dated unknown (basis unknown)", "\n".join(self.board(uid)))

    def test_the_worksheet_shows_the_source_date_beside_each_decisions_acceptance(self):
        self.plant(f"{INBOX}/minutes.md", MINUTES)
        self.activate("R1")
        uid = self.uid_at(f"{INBOX}/minutes.md")
        _code, text = self.worksheet("--source", uid)
        self.assertIn("dated 2026-11-03 (basis stated)", text)
        for row in accepted(3):
            self.assertIn(f"accepted {row['item_accepted_at']}", text)

    def test_a_file_filed_as_new_through_relink_carries_its_date(self):
        """Independent review F1: the relink route persists the pair too."""
        _out, uid = self.relink_as_new("# Closure meeting, 1 December 2026\n\nThe Old Mill is closed.\n")
        self.assert_dated(uid, "2026-12-01", "stated")

    # -- what may be `stated` (independent review F2; Talos: when in doubt, unknown) ------------------------- #

    def dated_file(self, name, text):
        import datetime
        import inspect
        path = self.plant(f"datings/{name}", text)
        reader = self.pc().source_date
        if "today" not in inspect.signature(reader).parameters:
            self.fail("source_date takes no filing day, so it cannot refuse a date later than it")
        return reader(path, today=datetime.date(2026, 12, 7))

    def test_a_date_inside_a_phrase_about_something_else_reads_unknown(self):
        self.assertEqual(self.dated_file("followup.md", "# Follow-up to the 1 October 2026 meeting\n\nMove it.\n"),
                         (None, "unknown"))
        self.assertEqual(self.dated_file("moved.md", "# Meeting moved to 3 March 2026\n\nDetails.\n"),
                         (None, "unknown"))

    def test_a_heading_further_down_reads_unknown(self):
        # Each heading would read `stated` as a title (a dated minutes heading), so only its place makes it unknown.
        self.assertEqual(self.dated_file("late.md", "Notes\n\nSome text first.\n\n## Minutes, 5 January 2025\n"),
                         (None, "unknown"))
        self.assertEqual(self.dated_file("second.md", "# Notes\n\n# Minutes, 5 January 2025\n"),
                         (None, "unknown"))

    def test_a_texts_first_sentence_is_not_its_title(self):
        self.assertEqual(self.dated_file("moved.txt", "Meeting moved to 3 March 2026.\n\nDetails.\n"),
                         (None, "unknown"))
        # A text file has no level-one heading, so even a title-shaped first line is not a stated title.
        self.assertEqual(self.dated_file("notes.txt", "Meeting notes, 3 March 2026\n\nDetails.\n"),
                         (None, "unknown"))

    def test_a_date_later_than_the_filing_day_reads_unknown(self):
        self.assertEqual(self.dated_file("launch.md", "# Launch day: 1 March 2027\n\nplan\n"), (None, "unknown"))
        self.assertEqual(self.dated_file("ahead.txt", "Date: 2 March 2027\n\nplan\n"), (None, "unknown"))

    def test_a_title_date_is_stated_only_for_a_dated_meeting_or_document_heading(self):
        """Second independent read F3, the rule turned round (Talos): a title that does not name what it is, or a date
        that does not stand as its own date at the title's start or end, is unknown. A blocklist of words before the
        date let an effective date, an expiry and a covered period through as the document's own date."""
        cases = {
            "effective.md": "# Price increase effective 2025-06-01\n\nWe are changing the venue to the Town Hall.\n",
            "covering.md": "# Final report covering 2020-01-01\n\nWritten this week.\n",
            "expires.md": "# Venue contract expires 2026-01-01\n\nbody\n",
            "launch.md": "# Launch day: 1 March 2026\n\nplan\n",
            "archive.md": "# 2025-01-05 archive section\n\nold\n",
            "rooms.md": "# 2026-06-01 deadline for meeting rooms\n\nbody\n",
            "rise.md": "# Notes on the price rise effective 2025-06-01\n\nbody\n",
        }
        for name, text in cases.items():
            self.assertEqual(self.dated_file(name, text), (None, "unknown"), name)

    #: The second review of the fix round: titles the allow-list still read as `stated`, and the closed pattern's own
    #: edges (a kind word not last, more than three words, last/previous/next, a trailing word after a leading date).
    CLOSED_UNKNOWN = (
        "Report deadline: 2026-03-01", "Meeting moved to: 2026-03-03", "Meeting postponed — 2026-03-10",
        "Update due — 1 March 2026", "Notes for the annual review 2025-12-01", "Prepare for the review 2026-04-01",
        "2026-03-03 deadline for the memo", "Notice: price increase effective 2025-06-01",
        "Notice of price increase, effective 2025-06-01", "Contract review (expires 2026-01-31)",
        "Memo re: deadline 2026-01-15", "Memo: deadline, 2026-01-15", "Call for proposals closes 2026-02-01 call",
        "Minutes by Mara, 3 November 2026", "Venue update, 5 December 2026", "Closure notice, 1 December 2026",
        "Last meeting, 3 March 2026", "Notes from the previous meeting, 3 March 2026", "2026-03-03 next meeting",
        "Board and staff meeting notes, 3 March 2026", "2026-03-03 planning meeting moved",
        "2026-03-03 the planning meeting", "Meeting minutes due 2026-03-03")

    def test_a_title_date_is_stated_only_in_the_closed_meeting_heading_shapes(self):
        """Talos's closed pattern: kind words minutes, meeting, notes, agenda; (a) up to three words ending in one,
        then only punctuation, then the date; (b) the date, optional punctuation, at most one word, then the kind word,
        nothing after; last, previous or next before the kind word makes it unknown."""
        for number, title in enumerate(self.CLOSED_UNKNOWN):
            self.assertEqual(self.dated_file(f"closed{number}.md", f"# {title}\n\nbody\n"), (None, "unknown"), title)

    def test_control_the_closed_shapes_read_stated(self):
        cases = {"Minutes, 3 March 2026": "2026-03-03", "Board meeting minutes — 3 March 2026": "2026-03-03",
                 "2026-03-03 planning meeting": "2026-03-03", "Meeting 2026-02-01": "2026-02-01",
                 "2026-03-03: agenda": "2026-03-03", "Venue meeting notes (5 December 2026)": "2026-12-05"}
        for number, (title, date) in enumerate(cases.items()):
            self.assertEqual(self.dated_file(f"shape{number}.md", f"# {title}\n\nbody\n"), (date, "stated"), title)

    PLAIN_LATE = ("From: a@x.example\nTo: b@x.example\nSubject: Venue\nDate: Mon, 2 Mar 2026 23:55:00 -0500\n\n"
                  "The Old Mill is closed.\n")
    FOLDED_LATE = ("From: a@x.example\nTo: b@x.example\nSubject: Venue\nDate: Mon, 2 Mar 2026 23:55:00\n -0500\n\n"
                   "The Old Mill is closed.\n")

    def test_a_folded_email_date_header_keeps_its_offset(self):
        """Argus A225's gate on 476be1ecb4: an offset folded onto a continuation line was lost, in both files, so a
        reader could order the email and a decision wrongly around midnight. Unfolded, it is kept on filing too."""
        self.assertEqual(self.dated_file("folded.txt", self.FOLDED_LATE), ("2026-03-02T23:55:00-05:00", "stated"))
        self.plant(f"{INBOX}/folded mail.txt", self.FOLDED_LATE)
        self.activate("R1")
        self.assert_dated(self.uid_at(f"{INBOX}/folded mail.txt"), "2026-03-02T23:55:00-05:00", "stated")

    HEADERS = "From: a@x.example\nTo: b@x.example\nSubject: Venue\n"

    def test_an_impossible_email_offset_is_unknown(self):
        """Argus A225's pre-check of 2e548cd5a6: `+0560` was normalised to `+06:00` and read as stated."""
        self.assertEqual(self.dated_file("offset.txt", self.HEADERS + "Date: Mon, 2 Mar 2026 23:55:00 +0560\n\nb\n"),
                         (None, "unknown"))

    def test_control_an_ordinary_half_hour_offset_is_kept(self):
        self.assertEqual(self.dated_file("ist.txt", self.HEADERS + "Date: Mon, 2 Mar 2026 23:55:00 +0530\n\nb\n"),
                         ("2026-03-02T23:55:00+05:30", "stated"))

    def test_two_dates_that_disagree_are_unknown_on_every_route(self):
        """Two Date headers that conflict: the first was taken. Which is the source's own is not known; the same on
        the `Date:` line route and frontmatter `date:`, where two can also occur. Two identical ones read as one
        (the builder's call), in the control below."""
        cases = {
            "mail.txt": self.HEADERS + "Date: Mon, 2 Mar 2026 23:55:00 -0500\nDate: Tue, 3 Mar 2026 09:00:00 +0000\n\nb\n",
            "lines.txt": "Date: 2026-03-03\nDate: 2026-03-04\n\nbody\n",
            "front.md": "---\ndate: 2026-03-03\ndate: 2026-03-04\n---\n# Notes\n",
        }
        for name, text in cases.items():
            self.assertEqual(self.dated_file(name, text), (None, "unknown"), name)

    def test_control_one_folded_date_and_two_identical_dates_read_stated(self):
        cases = {
            "folded.txt": (self.FOLDED_LATE, "2026-03-02T23:55:00-05:00"),
            "same.txt": (self.HEADERS + "Date: Mon, 2 Mar 2026 23:55:00 -0500\nDate: Mon, 2 Mar 2026 23:55:00 -0500\n\n"
                         "b\n", "2026-03-02T23:55:00-05:00"),
            "lines.txt": ("Date: 2026-03-03\nDate: 2026-03-03\n\nbody\n", "2026-03-03"),
            "front.md": ("---\ndate: 2026-03-03\n---\n# Notes\n", "2026-03-03"),
        }
        for name, (text, date) in cases.items():
            self.assertEqual(self.dated_file(name, text), (date, "stated"), name)

    def test_control_the_same_header_on_one_line_keeps_its_offset(self):
        self.assertEqual(self.dated_file("plain.txt", self.PLAIN_LATE), ("2026-03-02T23:55:00-05:00", "stated"))

    #: Argus A226's gate on 2d0fd07572, with the two controls the re-gate names: (text, stored date, stored basis).
    A226 = {
        "bad zone.txt": (HEADERS + "Date: Mon, 02 Mar 2026 23:55:00 +0560 (archived) (exported)\n\nbody\n",
                         None, "unknown"),
        "tight lines.txt": ("Date:2026-03-02\nDate:2026-03-03\n\nbody\n", None, "unknown"),
        "good zone.txt": (HEADERS + "Date: Mon, 02 Mar 2026 23:55:00 +0530 (archived) (exported)\n\nbody\n",
                          "2026-03-02T23:55:00+05:30", "stated"),
        "mixed spacing.txt": ("Date:2026-03-02\nDate: 2026-03-02\n\nbody\n", "2026-03-02", "stated"),
    }

    def test_the_a226_cases_hold_on_the_inbox_route(self):
        for name, (text, _date, _basis) in self.A226.items():
            self.plant(f"{INBOX}/{name}", text)
        self.activate("R1")
        for name, (_text, date, basis) in self.A226.items():
            with self.subTest(name):
                self.assert_dated(self.uid_at(f"{INBOX}/{name}"), date, basis)

    def test_the_a226_cases_hold_on_the_bring_route(self):
        for name, (text, date, basis) in self.A226.items():
            with self.subTest(name):
                self.plant(f"fair-notes/{name}", text)
                self.bring_named(f"fair-notes/{name}")
                self.assert_dated(self.uid_at(f"{INBOX}/{name}"), date, basis)

    def test_a_frontmatter_date_that_is_not_one_whole_value_is_unknown(self):
        cases = {
            "open quote.md": "---\ndate: \"2026-03-02\n---\n# Notes\n",
            "wrong quote.md": "---\ndate: \"2026-03-02'\n---\n# Notes\n",
            "empty second.md": "---\ndate: 2026-03-02\ndate:\n---\n# Notes\n",
            "empty first.md": "---\ndate:\ndate: 2026-03-02\n---\n# Notes\n",
            # A malformed key must not be passed over in favour of a date found elsewhere.
            "bad second.md": "---\ndate: 2026-03-02\ndate: \"2026-03-03\n---\n# Notes\n",
            "bad then titled.md": "---\ndate: \"2026-03-03\n---\n# Minutes, 2 March 2026\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(self.dated_file(name, text), (None, "unknown"))

    def test_a_month_only_the_case_folding_matches_is_unknown_not_a_crash(self):
        """The independent read: a pattern that ignores case also matches a dotted capital I and a long s, which name
        no month, and the lookup raised in the middle of a filing."""
        cases = {
            "mail.txt": self.HEADERS + "Date: Tue, 3 APRİL 2026 10:00:00 +0000\n\nb\n",
            "line.txt": "Date: 3 ſept 2026\n\nb\n",
            "title.md": "# Minutes 3 ſep 2026\n\nb\n",
            "minutes 3 ſep 2026.md": "no date in here\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                try:
                    got = self.dated_file(name, text)
                except KeyError as error:
                    self.fail(f"the date reader raised {error!r}")
                self.assertEqual(got, (None, "unknown"))

    def test_control_a_whole_frontmatter_value_reads_stated(self):
        cases = {
            "double.md": "---\ndate: \"2026-03-02\"\n---\n# Notes\n",
            "single.md": "---\ndate: '2026-03-02'\n---\n# Notes\n",
            "comment.md": "---\ndate: 2026-03-02  # agreed\n---\n# Notes\n",
            "blank key.md": "---\ndate:\n---\n# Minutes, 2 March 2026\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(self.dated_file(name, text), ("2026-03-02", "stated"))

    def test_an_email_date_that_is_not_one_whole_value_is_unknown(self):
        cases = {
            "trailing.txt": "Date: Mon, 2 Mar 2026 23:55:00 +0000 or later",
            "short year.txt": "Date: Mon, 2 Mar 26 23:55:00 +0000",
            "no such day.txt": "Date: 31 Feb 2026 10:00:00 +0000",
            "no time.txt": "Date: Mon, 2 Mar 2026",
            "far down.txt": ("Date: Mon, 2 Mar 2026 23:55:00 +0000\n" + "X-Hop: relay\n" * 70
                             + "Date: Tue, 3 Mar 2026 09:00:00 +0000"),
        }
        for name, header in cases.items():
            with self.subTest(name):
                self.assertEqual(self.dated_file(name, self.HEADERS + header + "\n\nbody\n"), (None, "unknown"))

    def test_control_an_email_date_keeps_exactly_what_it_states(self):
        cases = {
            "minutes only.txt": ("Date: Mon, 2 Mar 2026 23:55 +0000", "2026-03-02T23:55+00:00"),
            "gmt.txt": ("Date: Mon, 2 Mar 2026 23:55:00 GMT", "2026-03-02T23:55:00+00:00"),
            "eastern.txt": ("Date: Mon, 2 Mar 2026 23:55:00 EST", "2026-03-02T23:55:00-05:00"),
            "no zone.txt": ("Date: 2 March 2026 23:55:00", "2026-03-02T23:55:00"),
            "zone unsaid.txt": ("Date: Mon, 2 Mar 2026 23:55:00 -0000", "2026-03-02T23:55:00"),
            "nine.txt": ("Date: Mon, 2 Mar 2026 9:05:00 +0000", "2026-03-02T09:05:00+00:00"),
            "no comma.txt": ("Date: Mon 2 Mar 2026 23:55:00 +0000", "2026-03-02T23:55:00+00:00"),
        }
        for name, (header, date) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.dated_file(name, self.HEADERS + header + "\n\nbody\n"), (date, "stated"))

    def test_an_impossible_explicit_time_is_unknown_on_every_route(self):
        """Argus A225's gate on 476be1ecb4: `Date: 2026-03-03T25:30Z` was stored as stated. The whole timestamp is
        validated on every route; an impossible explicit time is an unknown date and basis."""
        cases = {
            "line.txt": "Date: 2026-03-03T25:30Z\n\nbody\n",
            "minute.txt": "Date: 2026-03-03T23:61Z\n\nbody\n",
            "offset.txt": "Date: 2026-03-03T23:30+25:00\n\nbody\n",
            "front.md": "---\ndate: 2026-03-03T25:30Z\n---\n# Notes\n",
            "title.md": "# Minutes, 2026-03-03T25:30Z\n\nbody\n",
            "mail.txt": "From: a@x.example\nTo: b@x.example\nSubject: s\nDate: Tue, 3 Mar 2026 25:30:00 +0000\n\nb\n",
        }
        for name, text in cases.items():
            self.assertEqual(self.dated_file(name, text), (None, "unknown"), name)

    def test_control_a_possible_time_and_a_date_alone_keep_their_precision(self):
        cases = {
            "line.txt": ("Date: 2026-03-03T23:30Z\n\nbody\n", "2026-03-03T23:30Z"),
            "day.txt": ("Date: 2026-03-03\n\nbody\n", "2026-03-03"),
            "front.md": ("---\ndate: 2026-03-03T23:30Z\n---\n# Notes\n", "2026-03-03T23:30Z"),
            "title.md": ("# Minutes, 2026-03-03T23:30Z\n\nbody\n", "2026-03-03T23:30Z"),
        }
        for name, (text, date) in cases.items():
            self.assertEqual(self.dated_file(name, text), (date, "stated"), name)

    def test_an_email_dated_after_the_filing_day_is_unknown_not_dated_by_its_file_name(self):
        text = ("From: a@x.example\nTo: b@x.example\nSubject: Venue\nDate: Mon, 1 Feb 2027 10:00:00 +0000\n\n"
                "The Old Mill is closed.\n")
        self.assertEqual(self.dated_file("notes 2026-11-02.md", text), (None, "unknown"))
        # Control: the same name with no email header is dated by its name.
        self.assertEqual(self.dated_file("notes 2026-11-03.md", "The Old Mill is closed.\n"), ("2026-11-03", "inferred"))

    def test_control_a_title_date_a_date_line_and_an_email_header_read_stated(self):
        cases = {
            "minutes.md": ("# Steering meeting, 3 November 2026\n\nWe agreed.\n", "2026-11-03"),
            "board.md": ("# Board meeting minutes — 3 March 2026\n\nWe agreed.\n", "2026-03-03"),
            "followup2.md": ("# Follow-up meeting, 1 October 2026\n\nMove it.\n", "2026-10-01"),
            "minutes2.md": ("# Minutes, 3 March 2026\n\nWe agreed.\n", "2026-03-03"),
            "planning.md": ("# 2026-03-03 planning meeting\n\nWe agreed.\n", "2026-03-03"),
            "fm.md": ("---\ntitle: x\ndate: 2026-11-03\n---\n# Minutes\n", "2026-11-03"),
            "dateline.txt": ("Date: 3 March 2026\n\nMeeting notes.\n", "2026-03-03"),
            "mail.txt": (EMAIL, "2026-03-02T09:14:00-05:00"),
            "folded.txt": ("From: A <a@x.example>\nTo: b@x.example,\n c@x.example\nSubject: Venue\n"
                           "Date: Mon, 2 Mar 2026 09:14:00 -0500\n\nBody.\n", "2026-03-02T09:14:00-05:00"),
        }
        for name, (text, date) in cases.items():
            self.assertEqual(self.dated_file(name, text), (date, "stated"), name)

    def test_the_follow_up_note_shows_unknown_beside_the_rule(self):
        self.plant(INBOX + "/followup.md", "# Follow-up to the 1 October 2026 meeting\n\nThe workshop must move.\n")
        self.activate("R1")
        uid = self.uid_at(INBOX + "/followup.md")
        self.assert_dated(uid, None, "unknown")
        self.assertIn("dated unknown (basis unknown)", self.worksheet("--source", uid)[1])

    def test_the_board_reads_the_same_stored_pair(self):
        self.plant(f"{INBOX}/minutes.md", MINUTES)
        self.activate("R1")
        uid = self.uid_at(f"{INBOX}/minutes.md")
        mine = [line for line in self.board(uid) if uid in line]
        self.assertEqual(len(mine), 1)
        self.assertIn("dated 2026-11-03 (basis stated)", mine[0])

    # -- four pasted date shapes (Metis G161, into v1.105; task f015b67e4413): each reads `stated` at the precision
    #    it is written, and everything near them that cannot be read with confidence stays unknown. ---------------- #

    MEMO = "From: Ada Quill <ada@invented.example>\nTo: crew@invented.example\nSubject: Hall keys\n"
    #: One case of each shape, for the two filing routes: (text, the stored date). Every one reads `stated`.
    PASTED = {
        "memo day.txt": (MEMO + "Date: 2 June 2026\n\nThe keys are at the desk.\n", "2026-06-02"),
        "gmail forward.txt": ("---------- Forwarded message ---------\nFrom: Ada Quill <ada@invented.example>\n"
                              "Date: Tue, Jun 2, 2026 at 10:00 AM\nSubject: Hall keys\nTo: <crew@invented.example>\n\n"
                              "The keys are at the desk.\n", "2026-06-02T10:00"),
        "apple forward.txt": ("Begin forwarded message:\n\nFrom: Ada Quill <ada@invented.example>\nSubject: Hall keys\n"
                              "Date: June 2, 2026 at 10:00:00 PM EDT\nTo: crew@invented.example\n\n"
                              "The keys are at the desk.\n", "2026-06-02T22:00:00-04:00"),
        "outlook.txt": ("From: Ada Quill <ada@invented.example>\nSent: Tuesday, June 2, 2026 12:30 AM\n"
                        "To: crew@invented.example\nSubject: Hall keys\n\nThe keys are at the desk.\n",
                        "2026-06-02T00:30"),
        "from and date.txt": ("From: Ada Quill <ada@invented.example>\nDate: Tue, 2 Jun 2026 09:15:00 +0100\n\n"
                              "The keys are at the desk.\n", "2026-06-02T09:15:00+01:00"),
        "call transcript.md": ("# Hall committee call transcript\n\n2 June 2026\n\nAda: The keys are at the desk.\n",
                               "2026-06-02"),
        "lantern minutes.txt": ("Lantern group meeting\nDate: Tuesday, June 2, 2026\n\nThe keys stay at the desk.\n",
                                "2026-06-02"),
    }

    def assert_all(self, cases, *, prefix):
        """`cases`: {text: the date it reads, None for unknown}."""
        for number, (text, date) in enumerate(cases.items()):
            with self.subTest(text):
                want = (date, "stated") if date else (None, "unknown")
                self.assertEqual(self.dated_file(f"{prefix}{number}.txt", text), want)

    # 1. An email header block whose Date is a calendar date with no clock time.

    def test_an_email_date_with_no_clock_reads_its_calendar_date(self):
        self.assert_all({self.MEMO + "Date: 2 June 2026\n\nb\n": "2026-06-02",
                         self.MEMO + "Date: June 2, 2026\n\nb\n": "2026-06-02",
                         self.MEMO + "Date: 2026-06-02\n\nb\n": "2026-06-02",
                         self.MEMO + "Date: 2 Jun 2026\n\nb\n": "2026-06-02"}, prefix="memo")

    def test_an_email_calendar_date_that_is_not_one_whole_value_is_unknown(self):
        """Near misses of shape 1. A weekday before a date with no time is the RFC form with its time missing (the
        pinned `no time.txt` case above), so it stays unknown here too."""
        self.assert_all({self.MEMO + "Date: Tue, 2 Jun 2026\n\nb\n": None,
                         self.MEMO + "Date: Tuesday, June 2, 2026\n\nb\n": None,
                         self.MEMO + "Date: 2 June 2026 or so\n\nb\n": None,
                         self.MEMO + "Date: before 2 June 2026\n\nb\n": None,
                         self.MEMO + "Date: 2 June 2026, 3 June 2026\n\nb\n": None,
                         self.MEMO + "Date: 6/2/2026\n\nb\n": None,
                         self.MEMO + "Date: June 2026\n\nb\n": None,
                         self.MEMO + "Date: 31 June 2026\n\nb\n": None,
                         self.MEMO + "Date: 2026-02-30\n\nb\n": None,
                         self.MEMO + "Date: 2 June 2027\n\nb\n": None,
                         self.MEMO + "Date: 2 June 2026\nDate: 3 June 2026\n\nb\n": None}, prefix="memomiss")

    # 2. Pasted mail-client forms.

    def test_pasted_mail_client_dates_read_stated(self):
        cases = {text: date for text, date in (self.PASTED[name] for name in
                                               ("gmail forward.txt", "apple forward.txt", "outlook.txt"))}
        cases.update({
            # The same blocks pasted without the client's forwarding line.
            self.MEMO + "Date: Tue, Jun 2, 2026 at 10:00 AM\n\nb\n": "2026-06-02T10:00",
            self.MEMO + "Date: June 2, 2026 at 10:00:00 AM EDT\n\nb\n": "2026-06-02T10:00:00-04:00",
            # Gmail and Apple Mail outside the US write the day first and a 24-hour clock.
            self.MEMO + "Date: Tue, 2 Jun 2026 at 22:00\n\nb\n": "2026-06-02T22:00",
            self.MEMO + "Date: 2 June 2026 at 22:00:00 GMT\n\nb\n": "2026-06-02T22:00:00+00:00",
            "-----Original Message-----\nFrom: Ada Quill\nSent: Tuesday, June 2, 2026 10:00 AM\nTo: crew\n"
            "Subject: Hall keys\n\nb\n": "2026-06-02T10:00",
        })
        self.assert_all(cases, prefix="client")

    def test_a_twelve_hour_clock_is_converted_at_midnight_and_noon(self):
        self.assert_all({self.MEMO + "Date: Tue, Jun 2, 2026 at 12:05 AM\n\nb\n": "2026-06-02T00:05",
                         self.MEMO + "Date: Tue, Jun 2, 2026 at 12:05 PM\n\nb\n": "2026-06-02T12:05",
                         self.MEMO + "Date: Tue, Jun 2, 2026 at 1:05 PM\n\nb\n": "2026-06-02T13:05",
                         self.MEMO + "Date: Tue, Jun 2, 2026 at 11:59 pm\n\nb\n": "2026-06-02T23:59",
                         # Recent mail clients put a narrow no-break space before AM and PM.
                         self.MEMO + "Date: June 2, 2026 at 9:00:00 AM EDT\n\nb\n": "2026-06-02T09:00:00-04:00",
                         }, prefix="twelve")

    def test_a_zone_abbreviation_with_no_fixed_meaning_gives_no_offset(self):
        """BST and IST name more than one offset; RFC 5322 fixes none for them. The clock time is kept as written,
        with no offset, as for a date that names no zone."""
        self.assert_all({self.MEMO + "Date: June 2, 2026 at 10:00:00 AM BST\n\nb\n": "2026-06-02T10:00:00",
                         self.MEMO + "Date: 2 June 2026 at 10:00:00 IST\n\nb\n": "2026-06-02T10:00:00",
                         self.MEMO + "Date: June 2, 2026 at 10:00:00 AM PDT\n\nb\n": "2026-06-02T10:00:00-07:00",
                         }, prefix="zone")

    def test_pasted_mail_client_near_misses_stay_unknown(self):
        self.assert_all({
            # A weekday that contradicts its date (2 June 2026 is a Tuesday).
            self.MEMO + "Date: Wed, Jun 2, 2026 at 10:00 AM\n\nb\n": None,
            "From: Ada\nSent: Monday, June 2, 2026 10:00 AM\nTo: crew\nSubject: s\n\nb\n": None,
            # Impossible twelve-hour clocks.
            self.MEMO + "Date: Tue, Jun 2, 2026 at 13:00 PM\n\nb\n": None,
            self.MEMO + "Date: Tue, Jun 2, 2026 at 0:30 AM\n\nb\n": None,
            self.MEMO + "Date: Tue, Jun 2, 2026 at 10:61 AM\n\nb\n": None,
            # Not one whole value.
            self.MEMO + "Date: Tue, Jun 2, 2026 at 10:00 AM or so\n\nb\n": None,
            self.MEMO + "Date: Tue, Jun 2, 2026 at 10:00 AM GMT+2\n\nb\n": None,
            self.MEMO + "Date: Tue, Jun 2, 26 at 10:00 AM\n\nb\n": None,
            self.MEMO + "Date: June 2, 2026 at 10:00:00 AM TBC\n\nb\n": None,
            # The RFC 5322 form keeps its own reader, which names no zone outside RFC 5322: as before, unknown.
            self.MEMO + "Date: Tue, 2 Jun 2026 10:00:00 CEST\n\nb\n": None,
            # A Date and a Sent in one block: which is the email's own is not known.
            self.MEMO + "Date: Tue, Jun 2, 2026 at 10:00 AM\nSent: Wednesday, June 3, 2026 10:00 AM\n\nb\n": None,
            # A Sent line with no block around it, and a block below a note of the forwarder's own.
            "Sent: Tuesday, June 2, 2026 10:00 AM\n\nb\n": None,
            "See below.\n\n---------- Forwarded message ---------\nFrom: Ada\nDate: Tue, Jun 2, 2026 at 10:00 AM\n"
            "To: crew\n\nb\n": None,
            # Later than the filing day.
            self.MEMO + "Date: Tue, Jun 1, 2027 at 10:00 AM\n\nb\n": None,
        }, prefix="clientmiss")

    # 3. From plus Date, with no To or Subject.

    def test_from_and_date_alone_read_stated(self):
        self.assert_all({"From: Ada Quill <ada@invented.example>\nDate: Tue, 2 Jun 2026 09:15:00 +0100\n\nb\n":
                         "2026-06-02T09:15:00+01:00",
                         "Date: 2 June 2026\nFrom: Ada Quill\n\nb\n": "2026-06-02",
                         # Read as a Date line before the block counted as an email: it keeps reading the same.
                         "Date: 2026-06-02T10:00Z\nFrom: Ada Quill\n\nb\n": "2026-06-02T10:00Z",
                         "From: Ada Quill\nDate: Tue, Jun 2, 2026 at 10:00 AM\n\nb\n": "2026-06-02T10:00"},
                        prefix="fromdate")

    def test_from_and_date_near_misses_stay_unknown(self):
        self.assert_all({"From: Ada Quill\nDate: 2 June 2026\nDate: 3 June 2026\n\nb\n": None,
                         "From: Ada Quill\nDate: soon\n\nb\n": None,
                         "From: Ada Quill\nDate: 2 June 2027\n\nb\n": None,
                         "From: Ada Quill\nDate: Wed, 2 Jun 2026 at 10:00\n\nb\n": None,
                         # Outlook's Sent stands only in its own block.
                         "From: Ada Quill\nSent: Tuesday, June 2, 2026 10:00 AM\n\nb\n": None,
                         # No From: not a header block at all.
                         "To: crew\nDate: Tue, 2 Jun 2026 09:15:00 +0100\n\nb\n": None,
                         "From: Ada Quill\n\nDate: 2 June 2026\n\nb\n": None}, prefix="fromdatemiss")

    # 4. A transcript or meeting note whose date sits on the line under its title.

    def test_a_date_under_a_meeting_title_reads_stated(self):
        cases = {
            "# Hall committee call transcript\n\n2 June 2026\n\nAda: hello.\n": "2026-06-02",
            "Planning meeting\nJune 2, 2026\n\nWe agreed.\n": "2026-06-02",
            "## Minutes\nDate: 2026-06-02\n\nWe agreed.\n": "2026-06-02",
            "# Sales call\nTuesday, 2 June 2026\n\nWe agreed.\n": "2026-06-02",
            "Agenda\n\nDate: Tue, Jun 2, 2026\n\n1. Keys\n": "2026-06-02",
            "# Lantern group notes #\n2026-06-02\n\nWe agreed.\n": "2026-06-02",
        }
        for number, (text, date) in enumerate(cases.items()):
            with self.subTest(text):
                self.assertEqual(self.dated_file(f"under{number}.md", text), (date, "stated"))
        self.assertEqual(self.dated_file("under.txt", "Planning meeting\n2 June 2026\n\nWe agreed.\n"),
                         ("2026-06-02", "stated"))

    UNDER_UNKNOWN = (
        "# Meeting notes\n\nWe met on 2 June 2026 and agreed.\n",       # a date inside a sentence
        "# Meeting notes\n\nDue: 2 June 2026\n",                        # a deadline
        "# Meeting notes\n\nDeadline 2 June 2026\n",
        "# Deadline notes\n\n2 June 2026\n",                            # a title about a deadline
        "# Notes due\n\n2 June 2026\n",
        "# Call for proposals\n\n2 June 2026\n",                        # a title about something else
        "# Venue options\n\n2 June 2026\n",
        "# Notes on the venue\n\n2 June 2026\n",
        "# Next meeting\n\n2 June 2026\n",                              # another meeting
        "# Prior meeting\n\n2 June 2026\n",
        "# Upcoming call\n\n2 June 2026\n",
        "# Meeting notes\n\nWednesday, 2 June 2026\n",                  # a weekday that contradicts the date
        "# Meeting notes\n\n2 June 2027\n",                             # later than the filing day
        "# Meeting notes\n\n31 June 2026\n",                            # no such day
        "# Meeting notes\n\n6/2/2026\n",                                # a numeric date: which order is not known
        "# Meeting notes\n\n2 June 2026 – 3 June 2026\n",               # two dates
        "# Meeting notes\n\nDate: 2 June 2026\nDate: 3 June 2026\n",    # two that disagree
        "# Meeting notes\n2 June 2026\nDate: 3 June 2026\n",
        "# Meeting notes\n\nSome text first.\n\n2 June 2026\n",         # not the line under the title
        "Some text first.\n\n# Meeting notes\n\n2 June 2026\n",         # not the title
        "# Meeting notes\n\n2 June 2026 10:00\n",                       # not only a date
        "# Meeting notes\n\n**2 June 2026**\n",
        "# The long and winding board meeting\n\n2 June 2026\n",        # more than four words
    )

    def test_a_date_near_a_meeting_title_that_is_not_its_own_stays_unknown(self):
        for number, text in enumerate(self.UNDER_UNKNOWN):
            with self.subTest(text):
                self.assertEqual(self.dated_file(f"undermiss{number}.md", text), (None, "unknown"))

    # 4, its meeting line (Argus A226's hold at 207d7797f4): under the title, the date with a clock time and perhaps a
    #    short place. Stored with that time, and no offset unless a zone the rules above read is stated.

    #: The held header, as Argus A226 reproduced it.
    HELD = "Club meeting transcript\nThursday 4 June 2026, 7:00 pm, club room\n\nThe chair opened the meeting.\n"

    def test_the_held_transcript_header_reads_its_date_and_time_in_both_file_types(self):
        self.assertEqual(self.dated_file("held.txt", self.HELD), ("2026-06-04T19:00", "stated"))
        self.assertEqual(self.dated_file("held.md", "# " + self.HELD), ("2026-06-04T19:00", "stated"))

    def test_a_meeting_line_under_a_meeting_title_reads_its_date_and_time(self):
        cases = {
            "# Book club meeting\n\nThursday 4 June 2026, 7:00 pm, club room\n": "2026-06-04T19:00",
            "Chess club notes\n4 June 2026 at 7:00 pm at the library annex\n": "2026-06-04T19:00",
            "# Garden call\nJune 4, 2026, 12:15 PM\n": "2026-06-04T12:15",
            "# Choir meeting\nThu, 4 Jun 2026, 12:30 am\n": "2026-06-04T00:30",
            "# Board meeting\n4 June 2026, 19:30, Room 4\n": "2026-06-04T19:30",
            "# Board meeting\n4 June 2026 at 09:00\n": "2026-06-04T09:00",
            "# Rota call transcript\n4 June 2026, 7:00 pm EDT\n": "2026-06-04T19:00-04:00",
            "# Rota call\n4 June 2026, 7:00 pm BST, kitchen\n": "2026-06-04T19:00",
            "# Rota call\n4 June 2026, 7:05:30 pm\n": "2026-06-04T19:05:30",
            # A Date line, or the same meeting line again, in the same block: it agrees.
            "# Rota call\n4 June 2026, 7:00 pm\nDate: 4 June 2026\n": "2026-06-04T19:00",
            "# Rota call\n4 June 2026, 7:00 pm\n4 June 2026, 7:00 pm\n": "2026-06-04T19:00",
            # Venues of the other forms.
            "# Rota call\n4 June 2026, 7:00 pm, online\n": "2026-06-04T19:00",
            "# Rota call\n4 June 2026, 7:00 pm, Zoom\n": "2026-06-04T19:00",
            "# Rota call\n4 June 2026, 7:00 pm, St Mary's church hall\n": "2026-06-04T19:00",
            "# Rota call\n4 June 2026, 7:00 pm, Main Hall, Room 2B\n": "2026-06-04T19:00",
        }
        for number, (text, date) in enumerate(cases.items()):
            with self.subTest(text):
                self.assertEqual(self.dated_file(f"meetline{number}.md", text), (date, "stated"))

    MEETING_LINE_UNKNOWN = (
        "Club meeting transcript\nDeadline: Thursday 4 June 2026\n",              # the held near misses
        "Club meeting transcript\nWednesday 4 June 2026, 7:00 pm, club room\n",
        "Club meeting transcript\nDeadline: Thursday 4 June 2026, 7:00 pm, club room\n",
        "Club meeting transcript\nNext meeting: Thursday 4 June 2026, 7:00 pm, club room\n",  # another meeting
        "# Next meeting\n\nThursday 4 June 2026, 7:00 pm, club room\n",
        "# Book club meeting\n\n4 June 2026, club room\n",                       # no clock, words after the date
        "# Book club meeting\n\n4 June 2026 club room 7:00 pm\n",
        "# Book club meeting\n\n4 June 2026 7:00 pm\n",                          # no comma or "at" before the clock
        "# Book club meeting\n\n4 June 2026 19:00, club room\n",
        "# Book club meeting\n\n4 June 2026, 7:00, club room\n",                 # 7:00: morning or evening
        "# Book club meeting\n\n4 June 2026, 7:00 pm, papers due\n",             # a deadline or another meeting
        "# Book club meeting\n\n4 June 2026, 7:00 pm, deadline for papers\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, by the pond\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, until close\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, before the vote\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, from the hall\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, next door\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, last session\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, postponed\n",              # a change, a range or a doubt
        "# Book club meeting\n\n4 June 2026, 7:00 pm, moved to the hall\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, to 9 pm\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, or later\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, TBC\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm, Friday\n",                # a weekday after the clock
        "# Book club meeting\n\n4 June 2026, 7:00 pm, hall, 5 June 2026\n",     # a second date in the line
        "# Book club meeting\n\n4 June 2026, 7:00 pm, 6/5/2026\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm - 9:00 pm\n",               # a second clock
        "# Book club meeting\n\n4 June 2026, 7:00 pm, club room, 9:00 pm\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm\nDate: 5 June 2026\n",      # a line in the block that disagrees
        "# Book club meeting\n\n4 June 2026, 7:00 pm\n5 June 2026\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm\n4 June 2026, 8:00 pm\n",
        "# Book club meeting\n\n4 June 2026\n4 June 2026, 7:00 pm\n",
        "# Book club meeting\n\nWednesday 4 June 2026, 7:00 pm, club room\n",   # a wrong weekday
        "# Venue options\n\n4 June 2026, 7:00 pm, club room\n",                 # a title outside the rule
        "# Deadline notes\n\n4 June 2026, 7:00 pm, club room\n",
        "# Book club meeting\n\n4 June 2026, 13:00 pm\n",                       # impossible clocks
        "# Book club meeting\n\n4 June 2026, 25:00\n",
        "# Book club meeting\n\n4 June 2026, 7:61 pm\n",
        "# Book club meeting\n\n4 June 2026, 7:00 pm TBC\n",                    # a word in the zone's place
        "# Book club meeting\n\n4 June 2026, 7:00 pm club room\n",
        "# Book club meeting\n\n4 June 2027, 7:00 pm, club room\n",             # later than the filing day
        "# Book club meeting\n\nSome text first.\n\n4 June 2026, 7:00 pm\n",   # not the line under the title
        # A short run of words that names no venue (Argus A226's hold at e3ddfc26c5).
        "Club meeting transcript\n4 June 2026, 7:00 pm, submissions close\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, club room, date provisional\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, not-held\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, proposed\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, unconfirmed\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, adjourned\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, annual review\n",
        # Venue-shaped, so only the words refuse them.
        "Club meeting transcript\n4 June 2026, 7:00 pm, due hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, deadline room\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, moved hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, TBC room\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, Friday room\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, proposed hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, provisional room\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, tentative room\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, unconfirmed room\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, possible hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, papers in hall\n",
        # A short sentence that happens to end in a venue word.
        "Club meeting transcript\n4 June 2026, 7:00 pm, submissions at library\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, papers for the hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, polls close hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, report of office\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, vote on hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, to the hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, till hall\n",
        "Club meeting transcript\n4 June 2026, 7:00 pm, or the library\n",
    )

    def test_a_meeting_line_that_is_not_only_its_date_time_and_place_stays_unknown(self):
        # Control: the reader is on, so each miss below is unknown by its own fault, not because nothing is read.
        self.assertEqual(self.dated_file("meetcontrol.txt", self.HELD), ("2026-06-04T19:00", "stated"))
        for number, text in enumerate(self.MEETING_LINE_UNKNOWN):
            with self.subTest(text):
                self.assertEqual(self.dated_file(f"meetmiss{number}.md", text), (None, "unknown"))

    def test_a_second_date_is_refused_even_by_a_wider_venue_rule(self):
        # The venue forms admit no date today, so the second-date guard is checked with the rule wide open: whoever
        # widens it must not let "7:00 pm, hall, 5 June 2026" take the first date.
        reader = self.pc()
        with mock.patch.object(reader, "_VENUE", re.compile(".*")):
            self.assertEqual(reader._meeting_line("4 June 2026, 7:00 pm, hall"), "2026-06-04T19:00")
            self.assertIsNone(reader._meeting_line("4 June 2026, 7:00 pm, hall, 5 June 2026"))

    def test_a_full_stop_ending_the_date_line_changes_nothing(self):
        under = "Planning meeting\n%s\n\nb\n"
        cases = (("Thursday 4 June 2026, 7:00 pm, club room.", "2026-06-04T19:00"),
                 ("Thursday 4 June 2026, 7:00 pm.", "2026-06-04T19:00"),
                 ("4 June 2026.", "2026-06-04"),
                 ("Date: 4 June 2026.", "2026-06-04"),
                 ("4 June 2026, 7:00 pm, club room..", None),
                 ("Wednesday 4 June 2026, 7:00 pm.", None),
                 ("4 June 2026, 7:00 pm, next meeting.", None),
                 # A later line ending in a full stop still disagrees; it does not slip past the comparison.
                 ("4 June 2026.\n5 June 2026.", None),
                 ("4 June 2026, 7:00 pm.\n4 June 2026, 8:00 pm.", None))
        for number, (text, date) in enumerate(cases):
            with self.subTest(text):
                self.assertEqual(self.dated_file(f"stop{number}.txt", under % text),
                                 (date, "stated" if date else "unknown"))

    def test_a_meeting_line_naming_another_meeting_after_the_clock_stays_unknown(self):
        # Control: the same line with an ordinary place is read, so each miss is the word's doing.
        line = "# Committee meeting notes\n\n4 June 2026, 7:00 pm, %s\n\nb\n"
        self.assertEqual(self.dated_file("othercontrol.md", line % "annex hall"), ("2026-06-04T19:00", "stated"))
        for number, words in enumerate(("previous meeting", "prior session", "upcoming", "future session",
                                        "following meeting", "previously agreed", "not held",
                                        # venue-shaped, so only the words refuse them
                                        "previous room", "prior hall", "upcoming studio", "future hall",
                                        "following room", "previously booked room", "not-booked room")):
            with self.subTest(words):
                self.assertEqual(self.dated_file(f"other{number}.md", line % words), (None, "unknown"))

    #: The held header filed in both file types, beside its near misses: {name: (text, the stored date or None)}.
    HELD_FILED = {
        "club transcript.txt": (HELD, "2026-06-04T19:00"),
        "club transcript.md": ("# " + HELD, "2026-06-04T19:00"),
        "club deadline.txt": ("Club meeting transcript\nDeadline: Thursday 4 June 2026\n\nb\n", None),
        "club wrong day.md": ("# Club meeting transcript\nWednesday 4 June 2026, 7:00 pm, club room\n\nb\n", None),
        "club next.txt": ("Club meeting transcript\nNext meeting: Thursday 4 June 2026, 7:00 pm, club room\n\nb\n",
                          None),
        "club submissions.txt": ("Club meeting transcript\nThursday 4 June 2026, 7:00 pm, submissions close\n\nb\n",
                                 None),
        "club provisional.md": ("# Club meeting transcript\nThursday 4 June 2026, 7:00 pm, club room, "
                                "date provisional\n\nb\n", None),
        "club not held.txt": ("Club meeting transcript\nThursday 4 June 2026, 7:00 pm, not-held\n\nb\n", None),
        "club full stop.txt": ("Club meeting transcript\nThursday 4 June 2026, 7:00 pm, club room.\n\nb\n",
                               "2026-06-04T19:00"),
        "confirmed title.txt": ("Confirmed meeting\nThursday 4 June 2026, 7:00 pm, club room.\n\nb\n",
                                "2026-06-04T19:00"),
        "proposed title.txt": ("Proposed meeting\nThursday 4 June 2026, 7:00 pm, club room.\n\nb\n", None),
        "unconfirmed title.md": ("# Unconfirmed meeting\nThursday 4 June 2026, 7:00 pm, club room.\n\nb\n", None),
    }

    def test_a_title_that_doubts_the_meeting_leaves_its_date_unknown(self):
        under = "%s\n%s\n\nb\n"
        for line, date in (("4 June 2026", "2026-06-04"), ("4 June 2026, 7:00 pm.", "2026-06-04T19:00")):
            self.assertEqual(self.dated_file("titlecontrol.txt", under % ("Confirmed meeting", line)),
                             (date, "stated"))
            for number, word in enumerate(("Proposed", "Provisional", "Tentative", "Unconfirmed", "Possible",
                                           "Potential", "Planned", "Suggested", "Maybe", "Cancelled", "Canceled",
                                           "Postponed", "Rescheduled", "Moved", "Not", "TBC", "TBD",
                                           "Not-confirmed")):
                with self.subTest(word=word, line=line):
                    self.assertEqual(self.dated_file(f"doubt{number}.txt", under % (word + " meeting", line)),
                                     (None, "unknown"))

    def test_the_held_header_and_its_near_misses_hold_on_the_inbox_route(self):
        for name, (text, _date) in self.HELD_FILED.items():
            self.plant(f"{INBOX}/{name}", text)
        self.activate("R1")
        for name, (_text, date) in self.HELD_FILED.items():
            with self.subTest(name):
                self.assert_dated(self.uid_at(f"{INBOX}/{name}"), date, "stated" if date else "unknown")

    def test_the_held_header_and_its_near_misses_hold_on_the_bring_route(self):
        for name, (text, date) in self.HELD_FILED.items():
            with self.subTest(name):
                self.plant(f"fair-notes/{name}", text)
                self.bring_named(f"fair-notes/{name}")
                uid = self.uid_at(f"{INBOX}/{name}")
                self.assert_dated(uid, date, "stated" if date else "unknown")
                shown = f"dated {date} (basis stated)" if date else "dated unknown (basis unknown)"
                self.assertIn(shown, self.worksheet("--source", uid)[1])

    # The four shapes, filed: the record and its companion agree on both routes.

    def test_the_pasted_shapes_hold_on_the_inbox_route(self):
        for name, (text, _date) in self.PASTED.items():
            self.plant(f"{INBOX}/{name}", text)
        self.activate("R1")
        for name, (_text, date) in self.PASTED.items():
            with self.subTest(name):
                self.assert_dated(self.uid_at(f"{INBOX}/{name}"), date, "stated")

    def test_the_pasted_shapes_hold_on_the_bring_route(self):
        for name, (text, date) in self.PASTED.items():
            with self.subTest(name):
                self.plant(f"fair-notes/{name}", text)
                self.bring_named(f"fair-notes/{name}")
                self.assert_dated(self.uid_at(f"{INBOX}/{name}"), date, "stated")

    def test_control_near_misses_filed_stay_unknown_on_both_routes(self):
        misses = {"wrong weekday.txt": self.MEMO + "Date: Wed, Jun 2, 2026 at 10:00 AM\n\nb\n",
                  "deadline notes.md": "# Deadline notes\n\n2 June 2026\n",
                  "two dates.txt": "From: Ada Quill\nDate: 2 June 2026\nDate: 3 June 2026\n\nb\n"}
        for name, text in misses.items():
            self.plant(f"{INBOX}/{name}", text)
        self.activate("R1")
        for name, text in misses.items():
            with self.subTest(name):
                self.assert_dated(self.uid_at(f"{INBOX}/{name}"), None, "unknown")
                # Other bytes: a copy of a filed file is refused as a duplicate, not filed again.
                self.plant(f"fair-notes/brought {name}", text + "Brought by name.\n")
                self.bring_named(f"fair-notes/brought {name}")
                self.assert_dated(self.uid_at(f"{INBOX}/brought {name}"), None, "unknown")

    # -- longer meeting titles (Metis G161, into v1.105): the titles a person really writes over a date line; a
    #    deadline or tentative date in a title, or after the clock, never the meeting's date; a heading that doubts
    #    its event dated by nothing, not even the file's name; and "7:00 p.m." with dots. -------------------------- #

    #: Every doubt word the title rule held when this was written (`_NOT_THIS_RECORD`), written out here so that a
    #: word dropped from the set turns a test red.
    DOUBT_WORDS = ("last", "previous", "next", "prior", "upcoming", "future", "deadline", "deadlines", "due",
                   "proposed", "provisional", "tentative", "unconfirmed", "possible", "potential", "planned",
                   "suggested", "maybe", "cancelled", "canceled", "postponed", "rescheduled", "moved", "not", "tbc",
                   "tbd")

    def assert_titled(self, cases, *, prefix, suffix=".txt"):
        """`cases`: {text: the date it reads, None for unknown}, each in a file whose name holds no date."""
        for number, (text, date) in enumerate(cases.items()):
            with self.subTest(text):
                want = (date, "stated") if date else (None, "unknown")
                self.assertEqual(self.dated_file(f"{prefix}{number}{suffix}", text), want)

    #: A name of up to four words, one separator (a colon, or a spaced dash), then the short record phrase; or a
    #: short record phrase carrying a label with digits ("Q3").
    LONGER_TITLES = {
        "Garden Club: planning meeting\n4 June 2026\n\nb\n": "2026-06-04",
        "Q3 planning meeting\n4 June 2026\n\nb\n": "2026-06-04",
        "Allotment society - annual meeting minutes\n4 June 2026\n\nb\n": "2026-06-04",
        "# Garden Club: planning meeting\n\nThursday 4 June 2026, 7:00 pm, club room\n\nb\n": "2026-06-04T19:00",
        "## Allotment society – annual meeting minutes\nDate: 4 June 2026\n\nb\n": "2026-06-04",
        "Parish council — 2026 annual meeting\nThursday, 4 June 2026\n\nb\n": "2026-06-04",
        "Board: Q3 planning meeting notes\n4 June 2026, 19:30, Room 4\n\nb\n": "2026-06-04T19:30",
        "FY26 budget call\n4 June 2026\n\nb\n": "2026-06-04",
        "Sprint 14 planning meeting\n4 June 2026\n\nb\n": "2026-06-04",
        "Riverside Allotment Garden Club: 3rd annual meeting minutes\n4 June 2026\n\nb\n": "2026-06-04",  # eight
    }

    def test_a_longer_meeting_title_over_a_date_reads_stated(self):
        self.assert_titled(self.LONGER_TITLES, prefix="longer")
        self.assert_titled({text: date for text, date in self.LONGER_TITLES.items() if not text.startswith("#")},
                           prefix="longermd", suffix=".md")

    #: Each over "4 June 2026": a title outside the longer shape, or one that holds a date.
    LONGER_UNKNOWN = (
        "The long and winding board meeting",                           # more than four words, no separator
        "Garden Club planning committee annual meeting",
        "Garden Club: the long and winding board meeting",              # a record phrase of more than four words
        "Riverside Allotment Garden Club Committee: planning meeting",  # a name of more than four words
        "Garden Club: planning meeting: notes",                         # two separators
        "Garden Club - planning - meeting",
        "Garden Club: planning meeting agenda items",                   # not ending in a kind word
        "Garden Club: planning",
        "Garden Club:planning meeting",                                 # a colon with no space after it
        "- planning meeting",                                           # a list item, not a title
        ": planning meeting",
        "Garden Club, planning meeting",                                # a comma is no title separator
        "Bring papers to: planning meeting",                            # a sentence before the separator
        "Papers by Friday - planning meeting",
        "Notes for the hall: planning meeting",
        "Report of the treasurer: annual meeting",
        "Q5 planning meeting",                                          # no such quarter
        "7pm planning meeting",                                         # a clock time is no label
        "7:00 planning meeting",
        "Q3/Q4 planning meeting",
        "June 4 planning meeting",                                      # a date, or part of one, in the title
        "4 June planning meeting",
        "Q3: 4 June meeting",
        "Q3 May meeting",
        "Friday 12 planning meeting",
        "2026-06-04 planning meeting",
        "4/6 planning meeting",
        "Q3 planning, due 15 Dec",                                      # the release owner's two controls
        "Q3 planning, due 15 Dec meeting",
        "Q3 planning - due 15 Dec meeting",
        "Q3 planning meeting due 15 Dec",
        "Offsite: maybe Friday",
        "Offsite: maybe Friday meeting",
        "Offsite - maybe Friday meeting",
    )

    def test_a_longer_title_outside_the_shape_stays_unknown(self):
        self.assertEqual(self.dated_file("longcontrol.txt", "Garden Club: planning meeting\n4 June 2026\n"),
                         ("2026-06-04", "stated"))
        self.assert_titled({f"{title}\n4 June 2026\n\nb\n": None for title in self.LONGER_UNKNOWN}, prefix="longmiss")
        self.assert_titled({f"{title}\n4 June 2026, 7:00 pm, club room\n\nb\n": None for title in self.LONGER_UNKNOWN},
                           prefix="longmissline")

    def test_a_doubt_word_on_either_side_of_a_title_separator_leaves_the_date_unknown(self):
        line = "\n4 June 2026, 7:00 pm, club room\n\nb\n"
        self.assertEqual(self.dated_file("sidecontrol.txt", "Garden Club: planning meeting" + line),
                         ("2026-06-04T19:00", "stated"))
        shapes = ("Garden Club: {} meeting", "{} Club: planning meeting", "Garden Club - {} meeting",
                  "{} - planning meeting", "Garden {}: planning meeting", "Garden Club — Q3 {} meeting",
                  "Q3 {} meeting", "{} Q3 planning meeting", "{}-confirmed Club: planning meeting",
                  "Garden Club: {}-confirmed meeting")
        cases = {}
        for word in self.DOUBT_WORDS:
            for shape in shapes:
                cases[shape.format(word.capitalize()) + line] = None
                cases[shape.format(word.upper()) + "\n4 June 2026\n\nb\n"] = None
        self.assert_titled(cases, prefix="side")

    def test_a_doubt_word_on_either_side_of_a_separator_after_the_clock_leaves_the_date_unknown(self):
        title = "Garden Club: planning meeting\n4 June 2026, 7:00 pm, %s\n\nb\n"
        self.assertEqual(self.dated_file("afterclockcontrol.txt", title % "club room"), ("2026-06-04T19:00", "stated"))
        cases = {}
        for word in self.DOUBT_WORDS:
            for after in ("club room - {}", "{} - club room", "club room: {}", "{}: club room", "club room, {}"):
                cases[title % after.format(word)] = None
        self.assert_titled(cases, prefix="afterclock")

    def test_a_deadline_or_tentative_date_in_a_title_or_after_the_clock_is_never_the_meetings_date(self):
        """The release owner's words: a deadline or tentative date in the title or after the clock is never the
        meeting's date. A wrong stated date is worse than unknown."""
        self.assert_titled({
            "Q3 planning, due 15 Dec\n4 June 2026\n\nb\n": None,
            "Offsite: maybe Friday\n4 June 2026\n\nb\n": None,
            "Offsite: maybe Friday\nThursday 4 June 2026, 7:00 pm, club room\n\nb\n": None,
            "Q3 planning meeting\n4 June 2026, 7:00 pm, Q3 planning, due 15 Dec\n\nb\n": None,
            "Q3 planning meeting\n4 June 2026, 7:00 pm, Offsite: maybe Friday\n\nb\n": None,
            "Q3 planning meeting\n4 June 2026, 7:00 pm, club room, due 15 Dec\n\nb\n": None,
            "Q3 planning meeting\n4 June 2026, 7:00 pm, club room - maybe Friday\n\nb\n": None,
            "Q3 planning meeting\nDue 4 June 2026\n\nb\n": None,
            "Q3 planning meeting\nMaybe Friday 5 June 2026\n\nb\n": None,
            # Controls: the same titles' meeting, written as one.
            "Q3 planning meeting\n4 June 2026, 7:00 pm, club room\n\nb\n": "2026-06-04T19:00",
            "Offsite: planning meeting\nFriday 5 June 2026\n\nb\n": "2026-06-05",
        }, prefix="deadline")
        self.assert_titled({
            "# Q3 planning, due 15 Dec 2026\n\nb\n": None,
            "# Q3 planning meeting, due 1 June 2026\n\nb\n": None,
            "# Offsite: maybe Friday 5 June 2026\n\nb\n": None,
            "# Offsite: maybe Friday\n\n5 June 2026\n\nb\n": None,
        }, prefix="deadlinemd", suffix=".md")

    def test_a_title_that_only_holds_or_may_move_the_meeting_leaves_its_date_unknown(self):
        under = "%s\n4 June 2026\n\nb\n"
        self.assertEqual(self.dated_file("softcontrol.txt", under % "Household committee meeting"),
                         ("2026-06-04", "stated"))
        titles = ("Pending: planning meeting", "Awaiting: planning meeting", "Hold: planning meeting",
                  "Pencilled planning meeting", "Penciled-in meeting", "Perhaps: planning meeting",
                  "Possibly: planning meeting", "Provisionally: planning meeting", "Tentatively: planning meeting",
                  "Might: planning meeting", "Postpone: planning meeting", "Cancel: planning meeting",
                  "Cancellation: planning meeting", "Reschedule: planning meeting")
        for number, title in enumerate(titles):
            with self.subTest(title):
                self.assertEqual(self.dated_file(f"soft{number}.txt", under % title), (None, "unknown"))

    def test_a_date_inside_a_heading_that_doubts_the_event_reads_unknown(self):
        """Argus A226 at a0d83ca22c: "# Proposed meeting 4 June 2026" read stated. A heading's date under the same
        doubt words as the line-under-title shape is unknown."""
        self.assert_titled({"# Confirmed meeting 4 June 2026\n\nb\n": "2026-06-04",
                            "# Planning meeting, 4 June 2026\n\nb\n": "2026-06-04",
                            "# 2026-06-04 planning meeting\n\nb\n": "2026-06-04"}, prefix="headcontrol", suffix=".md")
        cases = {"# Proposed meeting 4 June 2026\n\nb\n": None, "# Not-confirmed meeting, 4 June 2026\n\nb\n": None}
        for word in self.DOUBT_WORDS:
            cases[f"# {word.capitalize()} meeting 4 June 2026\n\nb\n"] = None
            cases[f"# Board {word} meeting, 4 June 2026\n\nb\n"] = None
            cases[f"# 2026-06-04 {word} meeting\n\nb\n"] = None
            cases[f"# 2026-06-04: {word.upper()} minutes\n\nb\n"] = None
        self.assert_titled(cases, prefix="headdoubt", suffix=".md")

    def test_a_dated_file_name_under_a_title_that_doubts_the_event_reads_unknown(self):
        """The builder's decision, asked for by Argus A226 at a0d83ca22c: under a title that doubts its event, a date
        in the file's name is as likely the proposed date, the deadline or the other meeting's as the source's own, so
        it is not `inferred`: the date is unknown. A title is the first non-blank line as a Markdown heading, or a
        plain line of at most eight words with no full stop at its end."""
        misses = {
            "2026-02-03 proposed.txt": "Tentative meeting\n3 February 2026\n\nb\n",   # Argus's example
            "2026-02-03 proposed.md": "# Proposed meeting\n\nWe could meet then.\n",
            "2026-06-05 offsite.md": "# Offsite: maybe Friday\n\nb\n",
            "2026-11-15 q3.txt": "Q3 planning, due 15 Dec\n\nb\n",
            "2026-06-04 not confirmed.md": "## Not-confirmed meeting\n\n4 June 2026\n",
            "2026-06-04 next.txt": "Next meeting\n\nb\n",
            "2026-06-04 garden.txt": "Garden Club: postponed meeting\n4 June 2026\n\nb\n",
        }
        for name, text in misses.items():
            with self.subTest(name):
                self.assertEqual(self.dated_file(name, text), (None, "unknown"))
        controls = {
            "2026-02-03 confirmed.txt": "Confirmed meeting\n\nWe met.\n",
            "2026-02-03 notes.md": "# Planning meeting\n\nWe met.\n",
            "2026-02-03 note.txt": "We will not meet again until spring.\n\nb\n",            # a sentence, not a title
            "2026-02-03 long.txt": "Members said the next meeting may not happen this spring at all\n\nb\n",
        }
        for name, text in controls.items():
            with self.subTest(name):
                self.assertEqual(self.dated_file(name, text), ("2026-02-03", "inferred"))

    #: Argus A226's hold at 64b4abdce8: {file name: (text, the stored date, its basis)}.
    HEADINGS_FILED = {
        "2026-02-04 steps.md": ("# Next steps\n\nWe agreed the order.\n", "2026-02-04", "inferred"),
        "2026-02-04 priorities.md": ("# Future priorities\n\nThree were named.\n", "2026-02-04", "inferred"),
        "2026-02-04 review.md": ("# Meeting notes: next steps\n\nTwo were agreed.\n", "2026-02-04", "inferred"),
        "2026-02-04 tentative.md": ("# Tentative meeting\n\nWe could meet then.\n", None, "unknown"),
        "2026-02-04 called off.md": ("# Planning meeting - cancelled\n\nNobody came.\n", None, "unknown"),
        "friday garden.txt": ("Garden Club: Friday meeting\nThursday 4 June 2026, 7:00 pm, club room\n\nb\n",
                              None, "unknown"),
        "thursday garden.txt": ("Garden Club: Thursday meeting\nThursday 4 June 2026, 7:00 pm, club room\n\nb\n",
                                "2026-06-04T19:00", "stated"),
    }

    def test_ordinary_headings_keep_their_file_name_date_on_the_inbox_route(self):
        for name, (text, _date, _basis) in self.HEADINGS_FILED.items():
            self.plant(f"{INBOX}/{name}", text)
        self.activate("R1")
        for name, (_text, date, basis) in self.HEADINGS_FILED.items():
            with self.subTest(name):
                self.assert_dated(self.uid_at(f"{INBOX}/{name}"), date, basis)

    def test_ordinary_headings_keep_their_file_name_date_on_the_bring_route(self):
        for name, (text, date, basis) in self.HEADINGS_FILED.items():
            with self.subTest(name):
                self.plant(f"fair-notes/{name}", text)
                self.bring_named(f"fair-notes/{name}")
                uid = self.uid_at(f"{INBOX}/{name}")
                self.assert_dated(uid, date, basis)
                self.assertIn(f"dated {date or 'unknown'} (basis {basis})", self.worksheet("--source", uid)[1])

    def test_a_weekday_in_the_meeting_part_of_a_title_must_agree_with_the_date(self):
        under = "%s\n4 June 2026\n\nb\n"                                    # a Thursday
        stated = ("Garden Club: Thursday meeting", "Thursday meeting", "Friday Club: planning meeting",
                  "Garden Club: Thu meeting")
        unknown = ("Garden Club: Friday meeting", "Friday meeting", "Garden Club: Friday-evening meeting",
                   "Garden Club: Fri meeting")
        for number, title in enumerate(stated):
            with self.subTest(title):
                self.assertEqual(self.dated_file(f"dayok{number}.txt", under % title), ("2026-06-04", "stated"))
        for number, title in enumerate(unknown):
            with self.subTest(title):
                self.assertEqual(self.dated_file(f"daybad{number}.txt", under % title), (None, "unknown"))

    def test_a_clock_written_with_dots_reads_like_am_and_pm(self):
        under = "Planning meeting\n%s\n\nb\n"
        self.assert_titled({under % line: date for line, date in (
            ("Thursday 4 June 2026, 7:00 p.m., club room", "2026-06-04T19:00"),
            ("Thursday 4 June 2026, 7:00 p.m.", "2026-06-04T19:00"),       # the stop is the abbreviation's own
            ("4 June 2026, 7:00 p.m., club room.", "2026-06-04T19:00"),
            ("4 June 2026, 9:30 a.m.", "2026-06-04T09:30"),
            ("4 June 2026, 12:05 a.m.", "2026-06-04T00:05"),
            ("4 June 2026, 12:05 p.m.", "2026-06-04T12:05"),
            ("4 June 2026, 7:00 P.M. EDT", "2026-06-04T19:00-04:00"),
            ("4 June 2026 at 7:00 p.m. at the library annex", "2026-06-04T19:00"),
            ("4 June 2026, 7:00 p.m.\n4 June 2026, 7:00 pm", "2026-06-04T19:00"),   # the same time, written twice
            ("4 June 2026, 7:00 pm.", "2026-06-04T19:00"),                 # control: the old form, unchanged
        )}, prefix="dots")
        self.assert_titled({under % line: None for line in (
            "4 June 2026, 7:00 p.m..",
            "4 June 2026, 7:00 p.m",
            "4 June 2026, 7:00 p.m, club room",
            "4 June 2026, 7:00 p. m.",
            "4 June 2026, 7:00 pm., club room",
            "4 June 2026, 7:00 p.m. club room",
            "4 June 2026, 7:00 p.m.m.",
            "4 June 2026, 13:00 p.m.",
            "4 June 2026, 0:30 a.m.",
            "Wednesday 4 June 2026, 7:00 p.m.",
            "4 June 2026, 7:00 p.m., papers due",
            "4 June 2026, 7:00 p.m., tentative",
            "4 June 2026, 7:00 p.m. TBC",
            "4 June 2026, 7:00 p.m.\n4 June 2026, 8:00 p.m.",
            "4 June 2026, 7:00 p.m. - 9:00 p.m.",
        )}, prefix="dotsmiss")

    #: The longer titles filed, beside their near misses: {name: (text, the stored date or None, its basis)}.
    TITLES_FILED = {
        "garden club.txt": ("Garden Club: planning meeting\n4 June 2026\n\nb\n", "2026-06-04", "stated"),
        "q3 planning.md": ("# Q3 planning meeting\n\nThursday 4 June 2026, 7:00 p.m., club room\n\nb\n",
                           "2026-06-04T19:00", "stated"),
        "allotment.txt": ("Allotment society - annual meeting minutes\nThursday 4 June 2026, 7:00 p.m.\n\nb\n",
                          "2026-06-04T19:00", "stated"),
        "q3 due.txt": ("Q3 planning, due 15 Dec\n4 June 2026\n\nb\n", None, "unknown"),
        "offsite.md": ("# Offsite: maybe Friday\n\n4 June 2026\n\nb\n", None, "unknown"),
        "garden tentative.txt": ("Garden Club: tentative meeting\n4 June 2026\n\nb\n", None, "unknown"),
        "tentative garden.txt": ("Tentative Club - planning meeting\n4 June 2026\n\nb\n", None, "unknown"),
        "long title.txt": ("Garden Club: the long and winding board meeting\n4 June 2026\n\nb\n", None, "unknown"),
        "proposed heading.md": ("# Proposed meeting 4 June 2026\n\nb\n", None, "unknown"),
        "2026-02-03 proposed.txt": ("Tentative meeting\n3 February 2026\n\nb\n", None, "unknown"),
        "2026-02-03 confirmed.txt": ("Confirmed meeting\n\nWe met.\n", "2026-02-03", "inferred"),
        "double stop.txt": ("Q3 planning meeting\n4 June 2026, 7:00 p.m..\n\nb\n", None, "unknown"),
    }

    def assert_filed(self, uid, date, basis):
        """The record and its companion hold the pair, and the worksheet shows it."""
        self.assert_dated(uid, date, basis)
        self.assertIn(f"dated {date or 'unknown'} (basis {basis})", self.worksheet("--source", uid)[1])

    def test_the_longer_titles_and_their_near_misses_hold_on_the_inbox_route(self):
        for name, (text, _date, _basis) in self.TITLES_FILED.items():
            self.plant(f"{INBOX}/{name}", text)
        self.activate("R1")
        for name, (_text, date, basis) in self.TITLES_FILED.items():
            with self.subTest(name):
                self.assert_filed(self.uid_at(f"{INBOX}/{name}"), date, basis)

    def test_the_longer_titles_and_their_near_misses_hold_on_the_bring_route(self):
        for name, (text, date, basis) in self.TITLES_FILED.items():
            with self.subTest(name):
                self.plant(f"fair-notes/{name}", text)
                self.bring_named(f"fair-notes/{name}")
                self.assert_filed(self.uid_at(f"{INBOX}/{name}"), date, basis)


if __name__ == "__main__":
    unittest.main()
