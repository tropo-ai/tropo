"""Locked f015d8ac0dc6: a person marks a milestone of a project file, an exact verifiable copy that later edits and refreshes leave intact.

These run on a scratch Studio with a real deck filed by ordinary activation, through the real CLI (``tropo-project.py milestone`` and ``verify``)
and the real boot command, with byte snapshots. The deck is the project-inbox fixture, so a milestone here is a milestone of a real file.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
from urllib.parse import unquote
import xml.etree.ElementTree as ElementTree
import zipfile

from tests import test_project_inbox_on_activation as fixture
from lib import import_pair
from lib.import_apply import SOURCE_FACTS

TOOLS = fixture.TOOLS
LABEL = "presented 3 December"
LOCK = Path(".tropo-studio/locks/index-write.lock")
NOT_A_PROJECT_FILE = "not a governed project file with an original"


class MilestoneCase(fixture.ProjectInboxActivation):
    """The parent's setup and real boot CLI, with a deck already filed in the first project. Its own test cases are not run here."""

    def setUp(self):
        super().setUp()
        self.activate("R1")
        self.uid = fixture.front(self.companion)["uid"]
        self.working = self.drop
        self.digest = hashlib.sha256(self.working.read_bytes()).hexdigest()

    def milestone(self, *args, label=LABEL, expected_code=0, uid=None, why=""):
        argv = [sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root), "--as", "researcher",
                "milestone", uid or self.uid, *(["--name", label] if label is not None else []), *args]
        proc = subprocess.run(argv, cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, expected_code, why + proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def target_for(self, label=LABEL):
        return self.working.with_name(f"{self.working.stem} — {label}{self.working.suffix}")

    def companion_of(self, path):
        return path.parent / ".tropo-studio" / (path.name + ".tropo.md")

    def sql(self, query, *args):
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            return db.execute(query, args).fetchall()

    def jsonl_rows(self, uid):
        rows = [json.loads(line) for line in self.studio.current_surface.read_text().splitlines()]
        return [row for row in rows if row.get("uid") == uid]


# The parent's own cases belong to the parent: hide them from the runner here.
for _name in [n for n in dir(fixture.ProjectInboxActivation) if n.startswith("test_")]:
    setattr(MilestoneCase, _name, None)


class AC1OneGestureMarksAMilestone(MilestoneCase):
    def test_mark_makes_an_exact_governed_copy_with_the_working_files_memberships(self):
        receipt = self.milestone()
        target = self.target_for()
        self.assertTrue(target.is_file(), f"no copy at {target.relative_to(self.root)}\n{receipt}")
        self.assertEqual(self.working.read_bytes(), target.read_bytes(), "the copy's bytes equal the working file's")
        self.assertEqual(self.digest, hashlib.sha256(target.read_bytes()).hexdigest())

        companion = self.companion_of(target)
        self.assertTrue(companion.is_file(), "the copy has its own companion")
        pair = fixture.front(companion)
        new_uid = pair["uid"]
        self.assertNotEqual(self.uid, new_uid, "the copy has its own uid")
        record = fixture.front(self.studio.files / f"{new_uid}.md")
        for surface in (pair, record):
            self.assertEqual(self.uid, surface.get("derived_from"))
            self.assertEqual("milestone", surface.get("version_role"))
            self.assertEqual(LABEL, surface.get("milestone_label"))
            self.assertEqual(self.digest, surface.get("content_sha256"))

        # the companion, the record, the JSONL row and the SQLite row each carry the new uid once
        rows = self.jsonl_rows(new_uid)
        self.assertEqual(1, len(rows), "one JSONL row")
        self.assertEqual("milestone", rows[0].get("version_role"))
        sql_rows = self.sql("SELECT fm_json FROM entries WHERE uid=?", new_uid)
        self.assertEqual(1, len(sql_rows), "one SQLite row")
        for indexed in (rows[0], json.loads(sql_rows[0][0])):
            self.assertEqual(new_uid, indexed["uid"])
            self.assertEqual(self.digest, indexed["content_sha256"])
        self.assertEqual([(self.uid,)], self.sql(
            "SELECT dst_uid FROM edges WHERE src_uid=? AND rel='derived_from'", new_uid
        ))

        # every membership of the working file: its physical folder and its direct work-project edge
        working_parents = sorted(dst for (dst,) in self.sql("SELECT dst_uid FROM edges WHERE src_uid=? AND rel='member_of'", self.uid))
        self.assertTrue(working_parents, "premise: the working file has memberships")
        self.assertEqual(working_parents, sorted(dst for (dst,) in self.sql("SELECT dst_uid FROM edges WHERE src_uid=? AND rel='member_of'", new_uid)))
        self.assertIn(fixture.PROJECT, working_parents, "premise: it is a direct member of its work project")

        # the receipt names the path, the uid and the digest, and says the change is uncommitted
        self.assertIn(str(target.relative_to(self.root)), receipt)
        self.assertIn(new_uid, receipt)
        self.assertIn(self.digest, receipt)
        self.assertIn("uncommitted", receipt.lower())

        # the working file itself is untouched
        self.assertEqual(self.digest, hashlib.sha256(self.working.read_bytes()).hexdigest())

    def test_mark_records_where_the_copy_came_from_as_exactly_one_edge(self):
        self.milestone()
        new_uid = fixture.front(self.companion_of(self.target_for()))["uid"]
        self.assertEqual([(self.uid,)], self.sql("SELECT dst_uid FROM edges WHERE src_uid=? AND rel='derived_from'", new_uid))
        self.assertEqual({"member_of": 2, "derived_from": 1},
                         dict(self.sql("SELECT rel, COUNT(*) FROM edges WHERE src_uid=? GROUP BY rel", new_uid)))


class RefusalCase(MilestoneCase):
    """A refused request writes nothing anywhere in the Studio tree."""

    def tree(self):
        files = fixture.snapshot(self.root)
        # Every acquisition of the index lock, a refused verb's included, rewrites its holder line.
        self.assertRegex(files.pop(LOCK, b"").decode(), r"\A(pid: \d+\n)?\Z")
        return files

    def assert_nothing_written(self, before):
        after = self.tree()
        moved = sorted(str(path) for path in set(before) | set(after) if before.get(path) != after.get(path))
        self.assertEqual([], moved, "a refused request writes nothing")

    def refused(self, reason, *, label=LABEL, uid=None):
        before = self.tree()
        out = self.milestone(label=label, uid=uid, expected_code=1)
        self.assertIn("REFUSED: ", out)
        self.assertIn(reason, out)
        self.assert_nothing_written(before)
        return out

    def in_process(self, stage):
        """The real CLI in this process, with the staging primitive replaced by `stage`: (exit code, output)."""
        spec = importlib.util.spec_from_file_location("tropo_project_under_test", TOOLS / "tropo-project.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out = io.StringIO()
        with mock.patch.object(import_pair, "_stage", stage), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["--studio", str(self.root), "--as", "researcher", "milestone", self.uid, "--name", LABEL])
        return code, out.getvalue()


class AC6UnsafeRequestsRefuseBeforeAnyWrite(RefusalCase):
    def test_refuse_when_the_target_name_exists_naming_it(self):
        target = self.target_for()
        target.write_bytes(b"a deck someone else saved under this name")
        name = str(target.relative_to(self.root))
        self.refused(f"a file already exists at {name}")

        # before any write: not one staged byte, although the exclusive create would also refuse
        staged, real = [], import_pair._stage
        before = self.tree()
        code, out = self.in_process(lambda final, data: staged.append(final) or real(final, data))
        self.assertEqual(1, code, out)
        self.assertIn(f"a file already exists at {name}", out)
        self.assertEqual([], staged)
        self.assert_nothing_written(before)

        # a companion left under the target's name is someone's record too
        target.unlink()
        stray = self.companion_of(target)
        stray.write_bytes(b"---\nuid: \"aaaa00000099\"\n---\n")
        self.refused(f"a file already exists at {stray.relative_to(self.root)}")

    def test_refuse_an_empty_label(self):
        for label in ("", "   "):
            with self.subTest(label=label):
                self.refused("a milestone label is 1 to 80 characters", label=label)

    def test_refuse_a_label_with_a_path_separator(self):
        for label in ("presented/3 December", "../presented", "presented\\3 December"):
            with self.subTest(label=label):
                self.refused("a milestone label holds no path separator", label=label)

    def test_refuse_a_label_over_80_characters(self):
        self.refused("a milestone label is 1 to 80 characters", label="x" * 81)
        # 80 is the limit, after trimming
        self.milestone(label="  " + "y" * 80 + "  ")
        self.assertTrue(self.target_for("y" * 80).is_file())

    def test_refuse_a_label_with_a_control_character(self):
        for label in ("presented\x073 December", "presented\n3 December", "presented\x7f"):
            with self.subTest(label=label):
                self.refused("a milestone label holds no control character", label=label)

    def test_refuse_a_uid_that_is_not_a_governed_project_file_with_an_original(self):
        note = "aaaa00000045"
        (self.studio.files / f"{note}.md").write_text(
            f'---\nuid: "{note}"\ntype: note\ntitle: A plain note\nstate: active\nstatus: active\nowner: researcher\n'
            f'extraction_scope: private\nmember_of: ["{fixture.PROJECT}"]\nschema_version: 2\n---\n\n# A plain note\n')
        for uid in (fixture.PROJECT, note):
            with self.subTest(uid=uid):
                self.refused(NOT_A_PROJECT_FILE, uid=uid)

    def test_refuse_a_source_inside_a_mount(self):
        # --root after the verb: given before it, the verb's own --root default replaces it with the tool's Studio.
        subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-folder.py"), "mount", str(self.working.parent),
                        "--name", "inbox", "--root", str(self.root), "--as", "researcher"],
                       cwd=self.root, capture_output=True, text=True, check=True, timeout=120)
        self.assertIn(str(self.working.parent), (self.root / ".tropo-studio/folder-mounts.json").read_text(),
                      "premise: the inbox is a mount of this Studio")
        self.refused("the file is inside a mount")

    def test_refuse_a_locked_or_archived_project(self):
        record = self.studio.files / f"{fixture.PROJECT}.md"
        original = record.read_text()
        for (field, value), reason in ((("status: active", "status: locked"), "locked work is not editable"),
                                       (("state: active", "state: archived"), "archived work is not editable")):
            with self.subTest(project=value):
                record.write_text(original.replace(field, value, 1))
                self.refused(reason)
        record.write_text(original)

    def test_refuse_a_staged_copy_whose_digest_differs_leaving_no_file(self):
        real = import_pair._stage

        def flip_last_byte(final, data):
            return real(final, data[:-1] + bytes([data[-1] ^ 1]))

        before = self.tree()
        code, out = self.in_process(flip_last_byte)
        self.assertEqual(1, code, out)
        self.assertIn("the staged copy does not match the working file's bytes", out)
        self.assert_nothing_written(before)


class Contract5Verify(MilestoneCase):
    def verify(self, uid, expected_code=0):
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root),
                               "--as", "researcher", "verify", uid],
                              cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(expected_code, proc.returncode, proc.stdout + proc.stderr)
        return proc.stdout

    def new_uid(self):
        self.milestone()
        return fixture.front(self.companion_of(self.target_for()))["uid"]

    def test_verify_reports_intact_with_the_digest(self):
        self.assertEqual(f"intact {self.digest}\n", self.verify(self.new_uid()))

    def test_verify_names_both_digests_after_a_hand_edit_and_still_exits_0(self):
        uid = self.new_uid()
        target = self.target_for()
        target.write_bytes(target.read_bytes() + b"edited by hand")
        now = hashlib.sha256(target.read_bytes()).hexdigest()
        self.assertEqual(f"changed since marked {self.digest} -> {now}\n", self.verify(uid))

    def test_verify_declines_a_file_that_is_not_a_milestone(self):
        self.assertEqual("", self.verify(self.uid, expected_code=1))


#: The end of the deck's last line of slide text: a save in place extends that line.
SLIDE_END = b"</a:t></a:r></a:p></p:txBody></p:sp></p:spTree>"
#: What every writer that declines a changed milestone says, beside its name.
WARNING = "changed since it was marked"


class SurfacesCase(MilestoneCase):
    """A milestone beside its working deck: either one edited in place, the real writers run, all four surfaces read."""

    def new_milestone(self):
        self.milestone()
        target = self.target_for()
        return fixture.front(self.companion_of(target))["uid"], target

    def save_in_place(self, path, words):
        """A person's save of a deck in place: the same file, its last line of slide text extended, still a deck."""
        before = path.read_bytes()
        saved = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(before)) as deck, zipfile.ZipFile(saved, "w") as out:
            for item in deck.infolist():
                data = deck.read(item.filename)
                if item.filename == "ppt/slides/slide1.xml":
                    self.assertEqual(1, data.count(SLIDE_END), "premise: the slide's last line of text")
                    data = data.replace(SLIDE_END, f" {words}".encode() + SLIDE_END)
                out.writestr(item, data)
        inode = path.stat().st_ino
        path.write_bytes(saved.getvalue())
        self.assertEqual(inode, path.stat().st_ino, "premise: edited in place, the same file")
        self.assertNotEqual(before, path.read_bytes())
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def surfaces(self, uid, source):
        """The companion, the record, the JSONL row and the SQLite row with its edges, byte for byte."""
        lines = [line for line in self.studio.current_surface.read_text().splitlines()
                 if json.loads(line).get("uid") == uid]
        self.assertEqual(1, len(lines), "one JSONL row")
        sql = self.sql("SELECT * FROM entries WHERE uid=?", uid)
        self.assertEqual(1, len(sql), "one SQLite row")
        return {"companion": self.companion_of(source).read_bytes(),
                "record": (self.studio.files / f"{uid}.md").read_bytes(),
                "jsonl": lines, "sqlite": sql,
                "edges": sorted(self.sql("SELECT * FROM edges WHERE src_uid=?", uid))}

    def facts(self, uid, source):
        """The source facts each of the four surfaces holds: the companion, the record, the JSONL and SQLite rows."""
        rows = self.jsonl_rows(uid)
        sql = [json.loads(raw) for (raw,) in self.sql("SELECT fm_json FROM entries WHERE uid=?", uid)]
        self.assertEqual((1, 1), (len(rows), len(sql)))
        surfaces = (fixture.front(self.companion_of(source)), fixture.front(self.studio.files / f"{uid}.md"), rows[0], sql[0])
        return [{key: str(surface.get(key)).replace("+00:00", "Z").replace(" ", "T") for key in SOURCE_FACTS}
                for surface in surfaces]

    def verify(self, uid):
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root),
                               "--as", "researcher", "verify", uid],
                              cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc.stdout

    def reconcile(self):
        """The walker's reconcile of the project folder, through the same writer: its JSON report."""
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-walker.py"), "--studio-root", str(self.root),
                               "reconcile", "--scope", "folder:" + self.project.relative_to(self.root).as_posix(),
                               "--apply", "--executive", "researcher", "--run-uid", "milestone-reconcile"],
                              cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def import_batch(self, *args, expected_code=0):
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-batch.py"), *args,
                               "--executive", "researcher", "--studio-root", str(self.root)],
                              cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(expected_code, proc.returncode, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def manifest_naming(self, target):
        """A reviewed import manifest whose one entry is the milestone's file (a current identity: preserve)."""
        import yaml
        path = self.root.parent / "milestone-manifest.yaml"
        path.write_text(yaml.safe_dump({"batch": {"run": "milestone-run", "owner": "researcher", "scope": "private"},
                                        "files": [{"source": target.relative_to(self.root).as_posix()}]},
                                       sort_keys=False, allow_unicode=True), encoding="utf-8")
        return str(path)

    def tree(self):
        return fixture.snapshot(self.root)


class AC2EditingContinuesAndTheMilestoneStaysIntact(SurfacesCase):
    def test_continue_editing_the_working_deck_refreshes_it_and_leaves_the_milestone_intact(self):
        new_uid, target = self.new_milestone()
        kept = target.read_bytes()
        before = self.surfaces(new_uid, target)
        working_before = self.facts(self.uid, self.working)

        edited = self.save_in_place(self.working, "with the garden budget")
        receipt = self.activate("R2")

        # the working file is refreshed by 4a under its own uid
        self.assertIn("refreshed 1", receipt)
        refreshed = [line for line in receipt.splitlines() if "Refreshed locally" in line]
        self.assertEqual(1, len(refreshed), receipt)
        self.assertIn(str(self.working.relative_to(self.root)), refreshed[0])
        self.assertNotIn(target.name, refreshed[0], "the milestone is not refreshed")
        self.assertEqual(self.uid, fixture.front(self.companion)["uid"])
        working_after = self.facts(self.uid, self.working)
        self.assertNotEqual(working_before, working_after)
        for surface in working_after:
            self.assertEqual(edited, surface["content_sha256"])

        # the milestone's bytes and all four of its surfaces are unchanged, and verify says so
        self.assertEqual(kept, target.read_bytes())
        self.assertEqual(before, self.surfaces(new_uid, target))
        self.assertEqual(f"intact {self.digest}\n", self.verify(new_uid))


class AC3AChangedMilestoneIsReportedNeverRefreshed(SurfacesCase):
    def assert_as_it_was(self, uid, target, before):
        self.assertEqual(before, self.surfaces(uid, target), "the companion, record and rows are as they were")
        for surface in self.facts(uid, target):
            self.assertEqual(self.digest, surface["content_sha256"], "every surface keeps the digest it was given")

    def assert_warned(self, text, target):
        name = str(target.relative_to(self.root))
        self.assertTrue([line for line in text.splitlines() if name in line and WARNING in line],
                        f"no line names {name} and says it {WARNING}:\n{text}")

    def test_changed_milestone_an_activation_does_not_refresh_it_and_its_receipt_warns(self):
        new_uid, target = self.new_milestone()
        before = self.surfaces(new_uid, target)
        now = self.save_in_place(target, "edited after it was presented")
        for generation in ("R2", "R3"):  # and again on the next activation: never refreshed, always reported
            with self.subTest(activation=generation):
                receipt = self.activate(generation)
                self.assert_as_it_was(new_uid, target, before)
                self.assertIn("refreshed 0", receipt)
                self.assert_warned(receipt, target)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), now, "the person's edit is left as it is")
        self.assertEqual(f"changed since marked {self.digest} -> {now}\n", self.verify(new_uid))

    def test_changed_milestone_reconcile_does_not_refresh_it_and_its_report_names_it(self):
        new_uid, target = self.new_milestone()
        before = self.surfaces(new_uid, target)
        now = self.save_in_place(target, "edited after it was presented")
        report = self.reconcile()
        self.assert_as_it_was(new_uid, target, before)
        events = [event for event in report["events"] if event.get("path") == str(target.relative_to(self.root))]
        self.assertEqual(1, len(events), json.dumps(report["events"], indent=1))
        self.assertFalse(events[0]["applied"])
        self.assertIn(WARNING, events[0]["deferred_reason"])
        self.assertEqual(f"changed since marked {self.digest} -> {now}\n", self.verify(new_uid))
        # and the next activation agrees: still not refreshed, still reported
        self.assert_warned(self.activate("R2"), target)
        self.assert_as_it_was(new_uid, target, before)

    def test_changed_milestone_beside_an_edited_working_deck_only_the_working_deck_is_refreshed(self):
        new_uid, target = self.new_milestone()
        before = self.surfaces(new_uid, target)
        self.save_in_place(target, "edited after it was presented")
        edited = self.save_in_place(self.working, "with the garden budget")
        receipt = self.activate("R2")
        self.assertIn("refreshed 1", receipt)
        for surface in self.facts(self.uid, self.working):
            self.assertEqual(edited, surface["content_sha256"])
        self.assert_as_it_was(new_uid, target, before)
        self.assert_warned(receipt, target)


class ImportBatchKeepsTheMilestone(SurfacesCase):
    """The import batch tool's full re-render paths, `refresh` (RefreshRun) and `apply` of a manifest naming the
    milestone (a current identity, preserved): they keep a milestone's fields and decline a changed one."""

    def test_continue_an_import_refresh_keeps_an_intact_milestone_as_it_was(self):
        new_uid, target = self.new_milestone()
        before = self.surfaces(new_uid, target)
        out = self.import_batch("refresh", "--uid", new_uid)
        self.assertEqual(before, self.surfaces(new_uid, target), out)
        self.assertIn("nothing to do", out)

    def test_continue_an_import_apply_naming_an_intact_milestone_keeps_its_fields(self):
        new_uid, target = self.new_milestone()
        before = self.surfaces(new_uid, target)
        out = self.import_batch("apply", self.manifest_naming(target))
        self.assertEqual(before, self.surfaces(new_uid, target), out)
        for surface in (fixture.front(self.companion_of(target)), fixture.front(self.studio.files / f"{new_uid}.md")):
            self.assertEqual((self.uid, "milestone", LABEL),
                             (surface.get("derived_from"), surface.get("version_role"), surface.get("milestone_label")))

    def test_changed_milestone_an_import_refresh_writes_nothing_and_names_it(self):
        new_uid, target = self.new_milestone()
        self.save_in_place(target, "edited after it was presented")
        before = self.tree()
        out = self.import_batch("refresh", "--uid", new_uid, expected_code=1)
        self.assertEqual(before, self.tree(), "nothing is written")
        self.assertIn("milestone-changed", out)
        self.assert_warned_in(out, target)

    def test_changed_milestone_an_import_apply_writes_nothing_and_names_it(self):
        new_uid, target = self.new_milestone()
        self.save_in_place(target, "edited after it was presented")
        manifest = self.manifest_naming(target)
        before = self.tree()
        out = self.import_batch("apply", manifest, expected_code=1)
        self.assertEqual(before, self.tree(), "nothing is written")
        self.assertIn("milestone-changed", out)
        self.assert_warned_in(out, target)

    def test_changed_milestone_an_amended_repeat_of_its_import_run_writes_nothing_and_names_it(self):
        new_uid, target = self.new_milestone()
        manifest = self.manifest_naming(target)
        self.import_batch("apply", manifest)  # the run now holds the milestone as its own preserved record
        self.save_in_place(target, "edited after it was presented")
        before = self.tree()
        # an exact repeat re-renders nothing, so it writes nothing
        self.assertIn("nothing was written", self.import_batch("apply", manifest))
        self.assertEqual(before, self.tree())
        # an amended repeat would re-render the pair with its new bytes: refused, by name
        import yaml
        data = yaml.safe_load(Path(manifest).read_text(encoding="utf-8"))
        data["files"][0]["description"] = "the deck as presented, described again"
        Path(manifest).write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        out = self.import_batch("apply", manifest, expected_code=1)
        self.assertEqual(before, self.tree(), "nothing is written")
        self.assertIn("milestone-changed", out)
        self.assert_warned_in(out, target)
        for surface in self.facts(new_uid, target):
            self.assertEqual(self.digest, surface["content_sha256"])

    def assert_warned_in(self, text, target):
        name = target.relative_to(self.root).as_posix()
        self.assertTrue([line for line in text.splitlines() if name in line and WARNING in line],
                        f"no line names {name} and says it {WARNING}:\n{text}")


class AC5NothingIsVersionedAutomatically(SurfacesCase):
    """Without the gesture no milestone exists: edits and ordinary activations of the working deck give only its 4a
    refresh. The census counts every place a version would land, and one deliberate gesture shows it can move."""

    def census(self):
        """By name, so equal lists are equal counts: the files under projects/ outside any .tropo-studio folder, the
        companions inside them, the Vault's records, the JSONL rows, the SQLite rows and edges, and every uid that any
        record or row calls a milestone."""
        inside = sorted(p.relative_to(self.root).as_posix() for p in self.projects.rglob("*") if p.is_file())
        rows = [json.loads(line) for line in self.studio.current_surface.read_text().splitlines()]
        sql = [json.loads(raw) for (raw,) in self.sql("SELECT fm_json FROM entries")]
        records = sorted(self.studio.files.glob("*.md"))
        fronts = []
        for path in records:
            try:
                fronts.append(fixture.front(path))
            except Exception:
                continue
        return {"files": [p for p in inside if ".tropo-studio" not in p.split("/")],
                "companions": [p for p in inside if p.endswith(".tropo.md")],
                "records": [p.name for p in records],
                "jsonl": sorted(str(row["uid"]) for row in rows),
                "sqlite": sorted(str(row["uid"]) for row in sql),
                "edges": sorted(self.sql("SELECT src_uid, rel, dst_uid FROM edges")),
                "milestones": sorted({str(front.get("uid")) for front in [*fronts, *rows, *sql]
                                      if isinstance(front, dict) and front.get("version_role") == "milestone"})}

    def counts(self, census):
        return {name: len(found) for name, found in census.items()}

    def test_no_automatic_version_three_edits_and_activations_add_no_file_record_or_row(self):
        before = self.census()
        self.assertEqual([], before["milestones"], "premise: without the gesture no milestone exists")
        self.assertIn(self.working.relative_to(self.root).as_posix(), before["files"], "premise: the working deck is counted")
        digests = {self.digest}
        for turn, generation in enumerate(("R2", "R3", "R4"), 1):
            edited = self.save_in_place(self.working, f"with the garden budget, draft {turn}")
            digests.add(edited)
            receipt = self.activate(generation)
            # only the 4a refresh: nothing filed, the one working deck refreshed under its own uid
            self.assertIn("filed 0, already governed 1, refreshed 1", receipt, f"round {turn}")
            refreshed = [line for line in receipt.splitlines() if "Refreshed locally" in line]
            self.assertEqual([f"  Refreshed locally (uncommitted): {self.working.relative_to(self.root).as_posix()}"],
                             refreshed, f"round {turn}: {receipt}")
            self.assertEqual(self.uid, fixture.front(self.companion)["uid"])
            for surface in self.facts(self.uid, self.working):
                self.assertEqual(edited, surface["content_sha256"], f"round {turn}: the working deck's refreshed values")
            now = self.census()
            self.assertEqual(before, now, f"round {turn}: a version was kept without the gesture: "
                                          f"{self.counts(before)} -> {self.counts(now)}")
        self.assertEqual(4, len(digests), "premise: three saves, each a different deck")

        # the control: one deliberate gesture adds exactly one file, companion, record and row, so the census can move
        target = self.target_for()
        uid = json.loads(self.milestone())["uid"]
        folder = str(fixture.front(target.parent / ".tropo-studio/.tropo-folder.md")["uid"])
        # its edges: its two memberships and where it came from, and its folder's Members section naming it
        own = sorted(self.sql("SELECT src_uid, rel, dst_uid FROM edges WHERE src_uid=? OR dst_uid=?", uid, uid))
        self.assertEqual(sorted([(uid, "derived_from", self.uid), (uid, "member_of", folder), (uid, "member_of", fixture.PROJECT),
                                 (folder, "mentions", uid)]), own)
        expected = dict(before,
                        files=sorted(before["files"] + [target.relative_to(self.root).as_posix()]),
                        companions=sorted(before["companions"] + [self.companion_of(target).relative_to(self.root).as_posix()]),
                        records=sorted(before["records"] + [f"{uid}.md"]),
                        jsonl=sorted(before["jsonl"] + [uid]), sqlite=sorted(before["sqlite"] + [uid]),
                        edges=sorted(before["edges"] + own), milestones=[uid])
        marked = self.census()
        self.assertEqual(expected, marked, f"{self.counts(before)} -> {self.counts(marked)}")
        self.assertEqual({"files": 1, "companions": 1, "records": 1, "jsonl": 1, "sqlite": 1, "edges": 4, "milestones": 1},
                         {name: len(marked[name]) - len(before[name]) for name in marked})

        # and after the gesture, a fourth edit and activation still keeps no version of its own; the milestone holds
        # the third save, the bytes it was marked from
        self.save_in_place(self.working, "with the garden budget, draft 4")
        self.assertIn("filed 0, already governed 2, refreshed 1", self.activate("R5"))
        self.assertEqual(marked, self.census())
        self.assertEqual(f"intact {edited}\n", self.verify(uid))


#: The two readers of f015183c35de's AC4: the privileged one holds the private group's grant, the ordinary one does not.
PRIVILEGED = "aaaa00000244"
ORDINARY = "bbbb00000044"
#: The fixture's researcher agent (its vault/agents identity): the actor who marks, a holder of the private grant here.
RESEARCHER = "aaaa00000044"
#: A task both readers may see: the two-reader check's control, listed in the same render.
SHARED_TASK = "aaaa00000102"
#: Who may see a file, as the readers decide it. `extraction_scope` is the one field admission reads from a governed
#: record (`viewer_projection.SourceGraphSource.record`, `lib.gardener.resolve_effective_scope`: declared wins);
#: `segment` is what the indexer derives from it and from `member_of` (`lib.gardener` S0, its ship-manifest leg);
#: the mount handles decide residency (`viewer_projection._resident_source_proof`).
AUDIENCE_FIELDS = ("extraction_scope", "segment", "member_of", "mount_uid", "mount_relpath", "source_mount_uid")
#: The refusal a file the actor may not see gets: the same words as for a uid that names nothing.
UNAVAILABLE = "REFUSED: file is unavailable to this actor\n"


class TwoReaders:
    """f015183c35de's two-reader method on the REAL viewer projection, installed on disk (no factory patch), so the
    real CLI in its own process reads it: the privileged principal and the researcher may see a private file, the
    ordinary principal, also in a shared project's audience, may not."""

    def project_record(self):
        return self.studio.files / f"{fixture.PROJECT}.md"

    def share_the_project(self):
        record = self.project_record()
        text = record.read_text()
        self.assertEqual(1, text.count("schema_version: 2\n"))
        record.write_text(text.replace("schema_version: 2\n", "schema_version: 2\nextraction_scope: ship\n", 1))

    def install_two_readers(self):
        from tests.test_b4a_audience_integration import _claim, _group, _install_on_disk
        for uid, title in ((PRIVILEGED, "Privileged principal"), (ORDINARY, "Ordinary principal")):
            (self.studio.files / f"{uid}.md").write_text(
                f'---\nuid: "{uid}"\ntype: principal\ntitle: {title}\nowner: researcher\nstatus: active\n'
                f'state: active\nextraction_scope: private\nprincipal_class: human\nmember_of: []\nschema_version: 2\n---\n')
        _install_on_disk(self.root, [_group("deadbeef", "private", members=[PRIVILEGED, RESEARCHER], owner=PRIVILEGED)],
                         [_claim(PRIVILEGED), _claim(ORDINARY), _claim(RESEARCHER)], private_uid="deadbeef")
        from lib.viewer_projection import SourceGraphSource, Viewer, ViewerProjection
        projection = ViewerProjection.from_repo_root(self.root, graph=SourceGraphSource(self.root))
        for reader, sees in ((PRIVILEGED, True), (RESEARCHER, True), (ORDINARY, False)):
            seen = projection.filter_visible_uids([self.uid], Viewer(reader))
            self.assertTrue(seen.ok, seen)
            self.assertEqual(sees, self.uid in seen.value, f"premise: who may see the private deck ({reader})")

    def as_actor(self, actor, *args, expected_code=0):
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root),
                               "--as", actor, *args], cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(expected_code, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def board_file(self):
        return self.project / (self.project.name + "-board.md")

    def render_board(self):
        """The project's board, rendered by the real CLI: its text."""
        self.as_actor("researcher", "board", fixture.PROJECT)
        return self.board_file().read_text()

    def new_milestone_uid(self, label=LABEL):
        return fixture.front(self.companion_of(self.target_for(label)))["uid"]


class AC4NarrowerMaterialStaysNarrow(TwoReaders, RefusalCase):
    """A private file in a shared project: its milestone keeps the file's audience, and nothing narrower leaks."""

    def audience(self, uid, source):
        """Every audience field each of the four surfaces holds, absent ones left out: companion, record, rows."""
        rows = self.jsonl_rows(uid)
        sql = self.sql("SELECT extraction_scope, fm_json FROM entries WHERE uid=?", uid)
        self.assertEqual((1, 1), (len(rows), len(sql)))
        surfaces = {"companion": fixture.front(self.companion_of(source)),
                    "record": fixture.front(self.studio.files / f"{uid}.md"),
                    "jsonl": rows[0], "sqlite": json.loads(sql[0][1])}
        found = {name: {key: surface[key] for key in AUDIENCE_FIELDS if key in surface}
                 for name, surface in surfaces.items()}
        found["sqlite"]["column"] = sql[0][0]
        return found

    def test_audience_the_milestone_carries_the_working_files_scope_never_the_projects(self):
        self.share_the_project()
        project_scope = fixture.front(self.project_record())["extraction_scope"]
        working = self.audience(self.uid, self.working)
        self.assertEqual(("ship", "private"), (project_scope, working["record"]["extraction_scope"]),
                         "premise: a private file in a shared project")
        self.assertEqual("private", working["sqlite"]["column"], "premise: the index holds the file's scope")

        self.milestone()
        copy = self.audience(self.new_milestone_uid(), self.target_for())
        self.assertEqual(working, copy, "the milestone carries the working file's audience, on all four surfaces")
        for name, fields in copy.items():
            for key in ("extraction_scope", "column"):
                self.assertNotEqual(project_scope, fields.get(key), f"never the project's scope ({name})")

    def test_audience_a_companion_that_declares_its_audience_is_copied_to_the_milestones_companion(self):
        # Vela's M10 (the installed walk of 28efdedc7) and Metis G158: where the source's own companion explicitly declares
        # its audience, the milestone's companion declares the same, beside the vault record (the record is what the readers
        # read). The setup is a plain-file edit of the source's sidecar, as a person would make it; nothing declared, nothing
        # written (the test above holds that: an ordinary pair's companion carries no audience field).
        self.share_the_project()
        companion = self.companion_of(self.working)
        text = companion.read_text()
        self.assertEqual(1, text.count("\nschema_version: 2\n"))
        companion.write_text(text.replace(
            "\nschema_version: 2\n", '\nextraction_scope: private\naccess_groups:\n  - "board"\n  - "staff"\nschema_version: 2\n', 1))
        declared = fixture.front(companion)
        self.assertEqual(("private", ["board", "staff"]), (declared["extraction_scope"], declared["access_groups"]),
                         "premise: the source's companion declares its audience")
        self.milestone()
        copy = fixture.front(self.companion_of(self.target_for()))
        for key in ("extraction_scope", "access_groups"):
            self.assertEqual(declared[key], copy.get(key), f"the milestone's companion copies {key} as the source declared it")
        record = fixture.front(self.studio.files / f"{self.new_milestone_uid()}.md")
        self.assertEqual("private", record["extraction_scope"], "and the vault record carries the scope too")

    def test_audience_a_working_file_that_declares_no_scope_gets_no_stand_in(self):
        self.share_the_project()
        record = self.studio.files / f"{self.uid}.md"
        text = record.read_text()
        self.assertEqual(1, text.count("\nextraction_scope: private\n"), "premise: the record holds the file's scope")
        record.write_text(text.replace("\nextraction_scope: private\n", "\n", 1))
        self.refused("the working file declares no audience; nothing marked")
        self.assertFalse(os.path.lexists(self.target_for()), "neither the project's scope nor a default is given")

    def test_audience_a_file_the_actor_cannot_see_is_declined_naming_nothing(self):
        self.share_the_project()
        self.install_two_readers()
        # one ordinary event, through the writer tropo-project.py posts with, so there is a bus to watch
        from lib.orient_usage import _strict_emitter
        _strict_emitter(self.root)("tropo.message.sent", "/tools/tropo-project", RESEARCHER, "evergreen",
                                   data={"body": "A bus to watch."})
        bus = self.root / "vault/events"
        before = self.tree()
        self.assertTrue([path for path in before if path.parts[:2] == ("vault", "events")], "premise: the bus exists")

        hidden = self.as_actor(ORDINARY, "milestone", self.uid, "--name", LABEL, expected_code=1)
        absent = self.as_actor(ORDINARY, "milestone", "aaaa00000999", "--name", LABEL, expected_code=1)
        # no receipt, and a refusal that names nothing: the same words as for a uid that names no file
        self.assertEqual(("", UNAVAILABLE), (hidden.stdout, hidden.stderr))
        self.assertEqual((hidden.stdout, hidden.stderr), (absent.stdout, absent.stderr))
        for forbidden in (self.uid, self.working.name, self.working.stem, str(self.working.relative_to(self.root)),
                          self.target_for().name):
            self.assertNotIn(forbidden, hidden.stdout + hidden.stderr)
        # before any write: the files, and the bus among them, are as they were
        self.assert_nothing_written(before)
        self.assertEqual({p: b for p, b in before.items() if p.parts[:2] == ("vault", "events")},
                         {p.relative_to(self.root): p.read_bytes() for p in bus.rglob("*") if p.is_file()})

        # the control: a holder of the grant marks the same file, under the same installed authority
        self.as_actor("researcher", "milestone", self.uid, "--name", LABEL)
        self.assertEqual(self.working.read_bytes(), self.target_for().read_bytes())

    def test_audience_the_receipt_names_the_copy_and_nothing_else(self):
        self.share_the_project()
        self.install_two_readers()
        proc = self.as_actor("researcher", "milestone", self.uid, "--name", LABEL)
        target = self.target_for()
        self.assertEqual({"milestone": target.relative_to(self.root).as_posix(), "uid": self.new_milestone_uid(),
                          "content_sha256": self.digest, "derived_from": self.uid, "label": LABEL,
                          "persistence": "uncommitted"}, json.loads(proc.stdout))
        self.assertEqual("", proc.stderr)

    def test_audience_a_reader_who_cannot_see_the_working_file_sees_no_milestone_of_it(self):
        # a private file in a shared project, marked there: the ordinary reader is in the project's audience
        self.share_the_project()
        self.install_two_readers()
        self.as_actor("researcher", "milestone", self.uid, "--name", LABEL)
        new_uid, target = self.new_milestone_uid(), self.target_for()
        (self.studio.files / f"{SHARED_TASK}.md").write_text(
            f'---\nuid: "{SHARED_TASK}"\ntype: task\ntitle: Shared work\nowner: researcher\nstatus: pending\n'
            f'state: active\nextraction_scope: ship\nmember_of: ["{fixture.PROJECT}"]\nschema_version: 2\n---\n')
        # the project's own references to both files, authored by hand (cite would refuse them in a shared project)
        record = self.project_record()
        text = record.read_text()
        cited = "".join(f'  - rel: refs\n    to: "{uid}"\n    why: As presented in December\n' for uid in (self.uid, new_uid))
        self.assertEqual(1, text.count("schema_version: 2\n"))
        record.write_text(text.replace("schema_version: 2\n", "schema_version: 2\nrelationships:\n" + cited, 1))

        # the privileged renderer discloses nothing of either file, its milestone or its reference to that reader
        shared = self.render_board()
        for forbidden in (self.uid, new_uid, self.working.stem, LABEL, "milestone", "As presented in December",
                          quote_path(self.working.name), quote_path(target.name)):
            self.assertNotIn(forbidden, shared, f"{forbidden!r} reaches a reader who may not see it")
        self.assertIn("Shared work", shared, "a member both readers may see is listed in the same render")

        # the control: narrowed to the holders of the grant, the same board lists both files and the reference
        text = record.read_text()
        self.assertEqual(1, text.count("\nextraction_scope: ship\n"))
        record.write_text(text.replace("\nextraction_scope: ship\n", "\n", 1))
        narrow = self.render_board()
        for shown in (self.working.name, target.name, new_uid, "As presented in December", "Shared work"):
            self.assertIn(shown, narrow, "listed for an audience that may see it")


def quote_path(name):
    """A file name as a board's relative link spells it."""
    from urllib.parse import quote
    return quote(name, safe="/-._~")


#: The milestone part of a board line: its label, then the working file's title and link (Contract 6).
MILESTONE_PART = re.compile(r' — milestone "(?P<label>[^"]*)"(?: of \[(?P<title>[^\]]*)\]\((?P<link>[^)]+)\))?$')


class AC7TheBoardShowsTheMilestone(TwoReaders, MilestoneCase):
    """The working file's board lists each milestone with its label and a link to the working file it was marked
    from; every link opens offline, inside the Studio, after a whole-Studio move."""

    def links(self, board):
        return [(board.parent / unquote(link)).resolve() for link in re.findall(r"\]\(([^)]+)\)", board.read_text())]

    def line_of(self, text, uid):
        lines = [line for line in text.splitlines() if f"/{uid}.md)" in line and line.startswith("- [")]
        self.assertEqual(1, len(lines), text)
        return lines[0]

    def test_board_lists_each_milestone_with_its_label_and_a_link_to_the_working_file(self):
        board = self.board_file()
        before = board.read_text()  # the board the ordinary activation rendered before any milestone
        labels = (LABEL, "rehearsed 1 December")
        for label in labels:
            self.milestone(label=label)
        receipt = self.activate("R2")
        self.assertIn("Project board (uncommitted):", receipt)
        self.assertNotIn("[WARN]", receipt)
        text = board.read_text()

        uids = {label: self.new_milestone_uid(label) for label in labels}
        for label, uid in uids.items():
            with self.subTest(label=label):
                line = self.line_of(text, uid)
                self.assertTrue(line.startswith(f"- [{self.target_for(label).name}]("), line)
                part = MILESTONE_PART.search(line)
                self.assertIsNotNone(part, line)
                self.assertEqual((label, self.working.name), (part["label"], part["title"]))
                self.assertEqual(self.working.resolve(), (board.parent / unquote(part["link"])).resolve(),
                                 "the link opens the working file, relative inside the Studio")
                self.assertNotIn("://", part["link"])
        # every other line is the line it was: the working file's own line too
        self.assertEqual(before.splitlines(),
                         [line for line in text.splitlines() if not any(f"/{uid}.md)" in line for uid in uids.values())])

        # every link opens: each milestone's record and file, and the working file
        found = self.links(board)
        for uid in uids.values():
            self.assertIn((self.studio.files / f"{uid}.md").resolve(), found)
        for label in labels:
            self.assertIn(self.target_for(label).resolve(), found)
        self.assertTrue(all(path.is_file() for path in found))
        originals = {path.relative_to(self.root.resolve()): hashlib.sha256(path.read_bytes()).hexdigest() for path in found}

        # after a whole-Studio move, with no network: the same files, by their bytes
        with tempfile.TemporaryDirectory() as away:
            moved = Path(away) / "Moved Studio (offline)"
            shutil.copytree(self.root, moved, symlinks=True)
            moved_board = moved / board.relative_to(self.root)
            self.assertEqual(originals, {path.relative_to(moved.resolve()): hashlib.sha256(path.read_bytes()).hexdigest()
                                         for path in self.links(moved_board)})
        from lib.project_inbox import _tool
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network forbidden")):
            _tool("81e168d6").render_local_board(self.root, fixture.PROJECT)
        self.assertEqual(text, board.read_text(), "rendered offline, the same board")

    def test_board_a_milestone_whose_working_deck_is_gone_links_the_working_record(self):
        self.milestone()
        uid = self.new_milestone_uid()
        self.working.unlink()
        text = self.render_board()
        part = MILESTONE_PART.search(self.line_of(text, uid))
        self.assertIsNotNone(part, text)
        self.assertEqual((LABEL, self.working.name), (part["label"], part["title"]))
        self.assertEqual((self.studio.files / f"{self.uid}.md").resolve(),
                         (self.board_file().parent / unquote(part["link"])).resolve(),
                         "with its file not on this machine, the link opens the working file's record")
        self.assertTrue(all(path.is_file() for path in self.links(self.board_file())), "every link still opens")

    def test_board_a_milestone_whose_working_file_is_hidden_names_no_working_file(self):
        self.install_two_readers()
        self.as_actor("researcher", "milestone", self.uid, "--name", LABEL)
        uid = self.new_milestone_uid()
        # someone widens the milestone's record by hand: every reader may see it now, but not the file it came from
        record = self.studio.files / f"{uid}.md"
        text = record.read_text()
        self.assertEqual(1, text.count("\nextraction_scope: private\n"))
        record.write_text(text.replace("\nextraction_scope: private\n", "\nextraction_scope: ship\n", 1))
        self.share_the_project()
        board = self.render_board()
        line = self.line_of(board, uid)
        self.assertTrue(line.endswith(f' — milestone "{LABEL}"'), line)
        for forbidden in (self.uid, self.working.name, quote_path(self.working.name)):
            self.assertNotIn(forbidden, board, "a working file the reader may not see is neither named nor linked")

    def test_board_a_label_that_looks_like_a_link_is_shown_as_text_never_as_a_link(self):
        # Someone prints the label without the board's own escaping: a person's label becomes a live link or a tag.
        label = "see [click](example.test) <i>x"
        self.milestone(label=label)
        line = self.line_of(self.render_board(), self.new_milestone_uid(label))
        self.assertIn(' — milestone "see \\[click\\](example.test) &lt;i&gt;x"', line)
        for raw in ("[click](", "<i>"):
            self.assertNotIn(raw, line, f"{raw!r} reaches the board unescaped")

    def test_board_a_file_derived_from_another_but_no_milestone_gets_no_milestone_part(self):
        # Someone keys the board's milestone part on `derived_from` alone and forgets `version_role: milestone`.
        self.milestone()
        uid = self.new_milestone_uid()
        record = self.studio.files / f"{self.uid}.md"
        text = record.read_text()
        self.assertEqual(1, text.count("schema_version: 2\n"))
        record.write_text(text.replace("schema_version: 2\n", f'schema_version: 2\nderived_from: "{uid}"\n', 1))
        board = self.render_board()
        self.assertIn(' — milestone "', self.line_of(board, uid), "the control: the real milestone keeps its part")
        self.assertNotIn(" — milestone", self.line_of(board, self.uid), "a derived file is not a milestone")

    def test_board_a_working_deck_that_became_a_link_to_outside_the_studio_links_its_record(self):
        # Someone links the working file without asking whether its file still sits inside the Studio.
        self.milestone()
        uid = self.new_milestone_uid()
        with tempfile.TemporaryDirectory() as away:
            outside = Path(away) / "elsewhere.pptx"
            outside.write_bytes(b"not the deck")
            self.working.unlink()
            self.working.symlink_to(outside)
            board = self.render_board()
            part = MILESTONE_PART.search(self.line_of(board, uid))
            self.assertIsNotNone(part, board)
            self.assertEqual((self.studio.files / f"{self.uid}.md").resolve(),
                             (self.board_file().parent / unquote(part["link"])).resolve(),
                             "the file is outside the Studio, so the link opens the working file's record")
            for path in self.links(self.board_file()):
                self.assertTrue(path.is_relative_to(self.root.resolve()), f"{path} leaves the Studio")


# --------------------------------------------------------------------------------------------------------------------
# Contract 2's journal, AC10 (an interrupted mark finishes or leaves nothing) and AC11 (simultaneous marks never
# overwrite). A crash is a child process that calls os._exit(9) at the chosen step: no `except`, no `finally` and no
# exit handler runs, as under a kill. The retry is the real CLI, run again.
# --------------------------------------------------------------------------------------------------------------------

#: The child: the real CLI's milestone verb in its own process, with one function wrapped at the chosen step.
CHILD = r"""
import contextlib, importlib.util, os, sys, time
from pathlib import Path
from unittest import mock
tools, studio, uid, label, step, meet = sys.argv[1:7]
sys.path.insert(0, tools)
from lib import import_pair, index_surfaces, project_milestones
spec = importlib.util.spec_from_file_location("tropo_project_child", Path(tools) / "tropo-project.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

def say(words):
    sys.stdout.write(words + "\n")
    sys.stdout.flush()

def crash(words):
    say("CRASHED " + words)
    os._exit(9)

def wait_for(name):
    deadline = time.monotonic() + 90
    while not os.path.exists(os.path.join(meet, name)):
        if time.monotonic() > deadline:
            crash("waiting for " + name)
        time.sleep(0.01)

patches = []
if step == "staged":
    real_stage = import_pair._stage
    def stage(final, data):
        real_stage(final, data)
        crash("after the staging copy")
    patches.append(mock.patch.object(import_pair, "_stage", stage))
elif step == "linked":
    real_link = os.link
    def link(src, dst, *args, **kwargs):
        real_link(src, dst, *args, **kwargs)
        crash("after the final name")
    patches.append(mock.patch.object(os, "link", link))
elif step == "companion":
    real_place = import_pair._place
    def place(tmp, final):
        real_place(tmp, final)
        if str(final).endswith(".tropo.md"):
            crash("after the companion")
    patches.append(mock.patch.object(import_pair, "_place", place))
elif step == "pair":
    real_place = import_pair._place
    def place(tmp, final):
        if str(final).endswith(".tropo.md"):
            crash("after the pair was staged")
        real_place(tmp, final)
    patches.append(mock.patch.object(import_pair, "_place", place))
elif step in ("first", "second"):
    # Two marks at once. Each says it is past the pre-check (the working file read, nothing written), then:
    # the first waits for the second to be past it too, and goes on; the second, whose index write lock is
    # out of the picture, waits until the first has finished, so it meets the name only at its own create.
    real_read = project_milestones._read_stable
    def read(source):
        data = real_read(source)
        Path(meet, step).touch()
        say("PAST THE PRE-CHECK")
        wait_for("second" if step == "first" else "go")
        return data
    real_link = os.link
    def link(src, dst, *args, **kwargs):
        try:
            real_link(src, dst, *args, **kwargs)
        except FileExistsError:
            say("THE CREATE FOUND THE NAME TAKEN")
            raise
        say(f"THE CREATE TOOK THE NAME {os.lstat(dst).st_ino}")
    patches += [mock.patch.object(project_milestones, "_read_stable", read), mock.patch.object(os, "link", link)]
    if step == "second":
        patches.append(mock.patch.object(index_surfaces, "index_write_lock", lambda *a, **k: contextlib.nullcontext()))
with contextlib.ExitStack() as stack:
    for patch in patches:
        stack.enter_context(patch)
    code = cli.main(["--studio", studio, "--as", "researcher", "milestone", uid, "--name", label])
sys.stdout.flush()
sys.stderr.flush()
os._exit(code)
"""

#: What each crash step says, from inside the wrapped function, before it exits.
CRASHED = {"staged": "CRASHED after the staging copy", "linked": "CRASHED after the final name",
           "companion": "CRASHED after the companion", "pair": "CRASHED after the pair was staged"}


class ChildRuns:
    """The child runner, the journal and the four surfaces, for AC10 and AC11."""

    def journal(self):
        return self.project / ".tropo-studio/milestone-journal.jsonl"

    def child(self, step, meet=""):
        return subprocess.Popen([sys.executable, "-B", "-c", CHILD, str(TOOLS), str(self.root), self.uid, LABEL, step, meet],
                                cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def crash_at(self, step):
        proc = self.child(step)
        out, err = proc.communicate(timeout=120)
        self.assertEqual(9, proc.returncode, out + err)
        self.assertIn(CRASHED[step], out, "the crash happened at the step it names")
        return out

    def operations(self):
        """The journal's lines, parsed."""
        self.assertTrue(self.journal().is_file(), "the project's milestone journal exists")
        return [json.loads(line) for line in self.journal().read_text().splitlines()]

    def open_operation(self):
        """The one open operation: a line with no line closing it."""
        lines = self.operations()
        closed = {line["id"] for line in lines if line.get("done")}
        opened = [line for line in lines if not line.get("done") and line["id"] not in closed]
        self.assertEqual(1, len(opened), lines)
        return opened[0]

    def assert_journaled(self, operation):
        """The line written before any byte: an operation id, the source uid and digest, the label, the target, the uid."""
        self.assertEqual({"id", "source_uid", "source_sha256", "label", "target", "uid"}, set(operation))
        self.assertEqual((self.uid, self.digest, LABEL, self.target_for().relative_to(self.root).as_posix()),
                         (operation["source_uid"], operation["source_sha256"], operation["label"], operation["target"]))
        self.assertRegex(operation["uid"], r"\A[0-9a-f]{12}\Z")
        self.assertFalse((self.studio.files / f"{operation['uid']}.md").exists(), "the reserved uid has no record yet")

    def staging(self):
        """The staging files beside the target: dot-named, ending in .tmp, starting with the target's name."""
        target = self.target_for()
        return sorted(p for p in target.parent.iterdir() if p.name.startswith(f".{target.name}.") and p.name.endswith(".tmp"))

    def written(self, before, after):
        """Every path whose bytes differ, apart from the Studio's own index bookkeeping under its root .tropo-studio/."""
        return sorted(str(p) for p in set(before) | set(after)
                      if before.get(p) != after.get(p) and p.parts[0] != ".tropo-studio")

    def written_by_one_milestone(self, uid):
        """What an uninterrupted mark writes (the control test below holds it to this): the file and its pair, the
        folder's mirror, both index surfaces and the journal."""
        target = self.target_for()
        folder = fixture.front(target.parent / ".tropo-studio/.tropo-folder.md")["uid"]
        paths = (target, self.companion_of(target), self.studio.files / f"{uid}.md", self.studio.files / f"{folder}.md",
                 self.studio.current_surface, self.root / "vault/00-index.sqlite", self.journal())
        return sorted(str(p.relative_to(self.root)) for p in paths)

    def claims(self, relative):
        """The uids each surface holds for the file at `relative`: records, JSONL rows, SQLite rows, companion."""
        records = []
        for path in sorted(self.studio.files.glob("*.md")):
            try:
                front = fixture.front(path)
            except Exception:
                continue
            if isinstance(front, dict) and front.get("original_path") == relative:
                records.append(str(front["uid"]))
        rows = [json.loads(line) for line in self.studio.current_surface.read_text().splitlines()]
        sql = [json.loads(raw) for (raw,) in self.sql("SELECT fm_json FROM entries")]
        companion = self.companion_of(self.root / relative)
        return {"companion": [str(fixture.front(companion)["uid"])] if companion.exists() else [],
                "record": records,
                "jsonl": [row["uid"] for row in rows if row.get("original_path") == relative],
                "sqlite": [row["uid"] for row in sql if row.get("original_path") == relative]}

    def assert_one_milestone(self, uid, receipt):
        """The receipt of a mark of `uid`; the four surfaces agree once on that one uid, with the marked fields."""
        target = self.target_for()
        relative = target.relative_to(self.root).as_posix()
        self.assertEqual({"milestone": relative, "uid": uid, "content_sha256": self.digest, "derived_from": self.uid,
                          "label": LABEL, "persistence": "uncommitted"}, json.loads(receipt))
        self.assertEqual({"companion": [uid], "record": [uid], "jsonl": [uid], "sqlite": [uid]}, self.claims(relative))
        self.assertFalse(target.is_symlink())
        self.assertEqual(self.digest, hashlib.sha256(target.read_bytes()).hexdigest(), "the marked bytes")
        working = fixture.front(self.studio.files / f"{self.uid}.md")
        rows = self.jsonl_rows(uid)
        sql = [json.loads(raw) for (raw,) in self.sql("SELECT fm_json FROM entries WHERE uid=?", uid)]
        for surface in (fixture.front(self.companion_of(target)), fixture.front(self.studio.files / f"{uid}.md"), rows[0], sql[0]):
            self.assertEqual((self.uid, "milestone", LABEL, self.digest),
                             (surface.get("derived_from"), surface.get("version_role"), surface.get("milestone_label"),
                              surface.get("content_sha256")))
            self.assertEqual(working["member_of"], surface["member_of"])
        for surface in (fixture.front(self.studio.files / f"{uid}.md"), rows[0], sql[0]):
            self.assertEqual(working["extraction_scope"], surface["extraction_scope"])

    def assert_closed(self, uid):
        """The journal holds no open operation, and the operation that reserved `uid` is closed as done."""
        lines = self.operations()
        opened = {line["id"]: line for line in lines if not line.get("done")}
        done = {line["id"] for line in lines if line.get("done") and not line.get("withdrawn")}
        self.assertEqual(set(opened), {line["id"] for line in lines if line.get("done")}, lines)
        self.assertEqual([uid], [opened[op]["uid"] for op in done], lines)


class Contract2TheJournal(ChildRuns, MilestoneCase):
    def test_journal_an_uninterrupted_milestone_writes_its_line_and_closes_it(self):
        before = fixture.snapshot(self.root)
        receipt = self.milestone()
        uid = json.loads(receipt)["uid"]
        self.assert_one_milestone(uid, receipt)
        lines = self.operations()
        self.assertEqual(2, len(lines), lines)
        self.assertEqual({"id", "source_uid", "source_sha256", "label", "target", "uid"}, set(lines[0]))
        self.assertEqual((self.uid, self.digest, LABEL, self.target_for().relative_to(self.root).as_posix(), uid),
                         tuple(lines[0][key] for key in ("source_uid", "source_sha256", "label", "target", "uid")))
        self.assertEqual({"id": lines[0]["id"], "done": True}, lines[1])
        self.assert_closed(uid)
        self.assertEqual(self.written_by_one_milestone(uid), self.written(before, fixture.snapshot(self.root)))
        self.assertEqual([], self.staging(), "no staging file is left")

    def test_journal_is_neither_a_project_file_nor_an_anomaly_to_an_ordinary_activation(self):
        self.assert_closed(json.loads(self.milestone())["uid"])
        journal = self.journal().read_bytes()
        records = sorted(p.name for p in self.studio.files.iterdir())
        rows = sorted(json.loads(line)["uid"] for line in self.studio.current_surface.read_text().splitlines())
        receipt = self.activate("R2")
        self.assertNotIn("[WARN]", receipt)
        self.assertIn("filed 0, already governed 2, refreshed 0", receipt)
        self.assertNotIn("milestone-journal", receipt)
        self.assertEqual(records, sorted(p.name for p in self.studio.files.iterdir()), "no new record")
        self.assertEqual(rows, sorted(json.loads(line)["uid"] for line in self.studio.current_surface.read_text().splitlines()))
        self.assertEqual(journal, self.journal().read_bytes(), "the activation leaves the journal as it was")
        self.assertFalse(self.companion_of(self.journal()).exists(), "the journal has no companion")
        # the import-state diagnostic names it neither an orphan nor anything else
        scan = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-scan-import-state.py"), "--studio-root", str(self.root),
                               "--json"], cwd=self.root, capture_output=True, text=True, check=True, timeout=120,
                              env=dict(os.environ, TROPO_TELEMETRY_ROOT=str(self.root / ".tropo-studio/telemetry")))
        self.assertNotIn("milestone-journal", scan.stdout)


class AC10AnInterruptedMilestoneFinishesOrLeavesNothing(ChildRuns, RefusalCase):
    def test_fault_after_the_staging_copy_the_retry_finishes_from_the_staged_bytes_under_the_journaled_uid(self):
        before = fixture.snapshot(self.root)
        self.crash_at("staged")
        operation = self.open_operation()
        self.assert_journaled(operation)
        staged = self.staging()
        self.assertEqual(1, len(staged), "premise: the staging copy is on disk")
        self.assertEqual(self.working.read_bytes(), staged[0].read_bytes())
        self.assertFalse(os.path.lexists(self.target_for()), "premise: the final name was never taken")
        self.assertFalse(os.path.lexists(self.companion_of(self.target_for())))

        receipt = self.milestone()
        self.assert_one_milestone(operation["uid"], receipt)
        self.assertFalse(os.path.lexists(staged[0]), "the staging link is removed once the mark is complete")
        self.assert_closed(operation["uid"])
        self.assertEqual(self.written_by_one_milestone(operation["uid"]), self.written(before, fixture.snapshot(self.root)))

    def test_fault_after_the_staging_copy_twice_one_staging_copy_remains_and_the_retry_finishes(self):
        # A retry interrupted at the same step. The first staging copy holds the journaled bytes, so the retry REUSES
        # it: it is not removed and the deck is not copied again. The retry's first staging is therefore the
        # companion's, and that is where the second crash lands. Crashes do not pile up full copies of the deck.
        before = fixture.snapshot(self.root)
        self.crash_at("staged")
        [first] = self.staging()
        self.crash_at("staged")
        operation = self.open_operation()
        self.assertEqual(1, len([line for line in self.operations() if not line.get("done")]), "the same operation")
        staged = self.staging()
        self.assertEqual(1, len(staged), [path.name for path in staged])
        # REPLACED (slice 4b, AC10 as amended at 7891de9d2): this assertion was assertNotEqual, "the first staging copy
        # was removed and the copy made again". The retry now completes from the first staging copy, which holds the
        # journaled bytes: it links it to the final name and stages no second copy of the deck, so the second crash
        # interrupts the first staging the retry does, which is the pair's (the companion), not the deck's.
        self.assertEqual(first, staged[0], "the same first staging copy remains: reused, not removed, no pile-up")
        receipt = self.milestone()
        self.assert_one_milestone(operation["uid"], receipt)
        self.assertEqual(self.written_by_one_milestone(operation["uid"]), self.written(before, fixture.snapshot(self.root)))

    def test_fault_after_the_final_name_the_retry_finishes_the_same_file(self):
        before = fixture.snapshot(self.root)
        self.crash_at("linked")
        operation = self.open_operation()
        self.assert_journaled(operation)
        target = self.target_for()
        staged = self.staging()
        self.assertEqual(1, len(staged), "premise: the staging link survives")
        self.assertTrue(os.path.samestat(os.lstat(staged[0]), os.lstat(target)), "premise: the same file")
        self.assertFalse(os.path.lexists(self.companion_of(target)), "premise: an ungoverned copy")
        placed = os.lstat(target)

        receipt = self.milestone()
        self.assert_one_milestone(operation["uid"], receipt)
        after = os.lstat(target)
        self.assertEqual((placed.st_ino, placed.st_mtime_ns), (after.st_ino, after.st_mtime_ns), "finished, never replaced")
        self.assert_closed(operation["uid"])
        self.assertEqual(self.written_by_one_milestone(operation["uid"]), self.written(before, fixture.snapshot(self.root)))

    def test_fault_after_the_companion_before_the_record_the_retry_finishes_the_pair(self):
        before = fixture.snapshot(self.root)
        self.crash_at("companion")
        operation = self.open_operation()
        self.assert_journaled(operation)
        uid = operation["uid"]
        companion = self.companion_of(self.target_for())
        self.assertEqual(uid, str(fixture.front(companion)["uid"]), "premise: the companion is placed")
        self.assertEqual([], self.jsonl_rows(uid), "premise: no index row")
        litter = [p for p in self.studio.files.iterdir() if p.name.startswith(f".{uid}.md.") and p.name.endswith(".tmp")]
        self.assertEqual(1, len(litter), "premise: the record was staged and never placed, as a kill there leaves it")
        kept = companion.read_bytes()

        receipt = self.milestone()
        self.assert_one_milestone(uid, receipt)
        self.assertEqual(kept, companion.read_bytes(), "the same companion: the same uid, bytes and fields")
        self.assertFalse(os.path.lexists(litter[0]), "the interrupted run's staged record is removed")
        self.assert_closed(uid)
        self.assertEqual(self.written_by_one_milestone(uid), self.written(before, fixture.snapshot(self.root)))

    def test_fault_after_the_pair_is_staged_the_retry_finishes_and_leaves_no_staged_pair(self):
        # Beside the spec's three points: both files of the pair staged, neither placed.
        before = fixture.snapshot(self.root)
        self.crash_at("pair")
        operation = self.open_operation()
        uid = operation["uid"]
        companion = self.companion_of(self.target_for())
        self.assertFalse(os.path.lexists(companion), "premise: the companion was never placed")
        litter = [p for p in companion.parent.iterdir() if p.name.startswith(f".{companion.name}.") and p.name.endswith(".tmp")]
        litter += [p for p in self.studio.files.iterdir() if p.name.startswith(f".{uid}.md.") and p.name.endswith(".tmp")]
        self.assertEqual(2, len(litter), "premise: both files of the pair were staged, as a kill there leaves them")

        receipt = self.milestone()
        self.assert_one_milestone(uid, receipt)
        self.assertEqual([], [path.name for path in litter if os.path.lexists(path)], "no staged pair is left")
        self.assert_closed(uid)
        self.assertEqual(self.written_by_one_milestone(uid), self.written(before, fixture.snapshot(self.root)))

    def test_fault_a_same_name_file_placed_by_hand_while_the_journal_is_open_is_never_adopted(self):
        self.crash_at("staged")
        operation = self.open_operation()
        target = self.target_for()
        name = target.relative_to(self.root).as_posix()
        [staged] = self.staging()
        placements = {
            "another deck": lambda: target.write_bytes(b"a deck someone else saved under this name"),
            # digest and path alone cannot tell this one from the copy
            "a byte-identical copy": lambda: shutil.copyfile(self.working, target),
            # byte-identical and linked: the working deck itself under the milestone's name
            "a hard link of the working deck": lambda: os.link(self.working, target),
            # the staging file's own bytes, through a link that is not the staging file
            "a symbolic link to the staging file": lambda: target.symlink_to(staged),
        }
        for placement, place in placements.items():
            with self.subTest(placement=placement):
                place()
                held = os.lstat(target)
                before = self.tree()
                # the placement leads the message, so a failure names its sub-case (pytest 8 runs subTest as a no-op)
                out = self.milestone(expected_code=1, why=f"{placement}: ")
                self.assertEqual(f"REFUSED: a file already exists at {name}; nothing marked\n", out)
                self.assert_nothing_written(before)
                self.assertEqual((held.st_ino, held.st_mtime_ns, held.st_size),
                                 (os.lstat(target).st_ino, os.lstat(target).st_mtime_ns, os.lstat(target).st_size),
                                 "the same-name file is untouched")
                self.assertEqual(operation, self.open_operation(), "the journal still holds the open operation")
                target.unlink()
        # with the same-name file gone, the same command finishes the journaled operation
        self.assert_one_milestone(operation["uid"], self.milestone())

    def test_fault_a_placed_copy_edited_before_the_retry_is_never_governed(self):
        self.crash_at("linked")
        operation = self.open_operation()
        target = self.target_for()
        with open(target, "r+b") as handle:  # edited in place: the same file, so the staging link shows the edit too
            handle.seek(-1, os.SEEK_END)
            last = handle.read(1)
            handle.seek(-1, os.SEEK_END)
            handle.write(bytes([last[0] ^ 1]))
        self.assertTrue(os.path.samestat(os.lstat(self.staging()[0]), os.lstat(target)), "premise: still the placed file")
        before = self.tree()
        out = self.milestone(expected_code=1)
        self.assertEqual(f"REFUSED: a file already exists at {target.relative_to(self.root).as_posix()}; nothing marked\n", out)
        self.assert_nothing_written(before)
        self.assertEqual(operation, self.open_operation(), "the journal still holds the open operation")

    def test_fault_a_working_deck_edited_after_the_final_name_the_retry_keeps_the_journaled_bytes(self):
        self.crash_at("linked")
        operation = self.open_operation()
        with open(self.working, "ab") as handle:  # the person saves the working deck before the retry
            handle.write(b"edited after the interrupted mark")
        receipt = self.milestone()
        self.assert_one_milestone(operation["uid"], receipt)
        self.assertNotEqual(self.digest, hashlib.sha256(self.working.read_bytes()).hexdigest(), "premise: edited")

    def test_fault_a_working_deck_edited_before_the_retry_finishes_from_the_staged_bytes(self):
        # REPLACES slice 4's test_fault_a_working_deck_edited_before_the_copy_restarts_keeps_the_staged_bytes, which
        # pinned a refusal. AC10 as amended (7891de9d2): this operation's staging file holds the journaled bytes and
        # the final name is free, so the retry completes from it, never reading or changing the working file.
        self.crash_at("staged")
        operation = self.open_operation()
        [staged] = self.staging()
        kept, inode = staged.read_bytes(), os.lstat(staged).st_ino
        self.assertEqual(operation["source_sha256"], hashlib.sha256(kept).hexdigest(), "premise: the staged bytes")
        with open(self.working, "ab") as handle:
            handle.write(b"edited after the interrupted mark")
        edited, working = self.working.read_bytes(), os.lstat(self.working)
        before = fixture.snapshot(self.root)

        receipt = self.milestone()
        self.assert_one_milestone(operation["uid"], receipt)
        target = self.target_for()
        self.assertEqual(kept, target.read_bytes(), "the milestone is the staged bytes")
        self.assertEqual(inode, os.lstat(target).st_ino, "the staging file itself took the final name")
        after = os.lstat(self.working)
        self.assertEqual((edited, working.st_ino, working.st_mtime_ns, working.st_size),
                         (self.working.read_bytes(), after.st_ino, after.st_mtime_ns, after.st_size),
                         "the working file is neither written nor touched: the person's edit is intact")
        self.assert_closed(operation["uid"])
        self.assertEqual([], self.staging(), "the staging link is removed once the line is closed")
        self.assertEqual(sorted(self.written_by_one_milestone(operation["uid"]) + [self.relative_of(staged)]),
                         self.written(before, fixture.snapshot(self.root)), "nothing else is written, the working file least")

    def relative_of(self, path):
        return str(path.relative_to(self.root))

    def test_fault_a_stray_companion_beside_a_placed_copy_is_never_overwritten(self):
        self.crash_at("linked")
        stray = self.companion_of(self.target_for())
        stray.write_bytes(b'---\nuid: "aaaa00000099"\n---\n')
        before = self.tree()
        out = self.milestone(expected_code=1)
        self.assertEqual(f"REFUSED: a file already exists at {stray.relative_to(self.root).as_posix()}; nothing marked\n", out)
        self.assert_nothing_written(before)

    def test_fault_an_index_refresh_failure_after_the_pair_finishes_on_retry(self):
        # T122's gap: a failure after the link leaves an ungoverned copy, and the staged link is its evidence.
        before = fixture.snapshot(self.root)
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            db.execute("CREATE TRIGGER refuse_milestone_edge BEFORE INSERT ON edges WHEN NEW.rel = 'derived_from' "
                       "BEGIN SELECT RAISE(ABORT, 'fixture refused the derived_from edge'); END")
        out = self.milestone(expected_code=1)
        self.assertIn("REFUSED: index refresh pending", out)
        operation = self.open_operation()
        target = self.target_for()
        self.assertTrue(os.path.samestat(os.lstat(self.staging()[0]), os.lstat(target)), "premise: the staged link survives")
        self.assertEqual(operation["uid"], str(fixture.front(self.studio.files / f"{operation['uid']}.md")["uid"]),
                         "premise: the pair was written")
        self.assertEqual([], self.jsonl_rows(operation["uid"]), "premise: no index row")
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            db.execute("DROP TRIGGER refuse_milestone_edge")

        receipt = self.milestone()
        self.assert_one_milestone(operation["uid"], receipt)
        self.assert_closed(operation["uid"])
        self.assertEqual(self.written_by_one_milestone(operation["uid"]), self.written(before, fixture.snapshot(self.root)))


class AC11SimultaneousMilestonesNeverOverwrite(ChildRuns, MilestoneCase):
    def cli(self):
        return subprocess.Popen([sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root),
                                 "--as", "researcher", "milestone", self.uid, "--name", LABEL],
                                cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def assert_one_created(self, results, before):
        """Exactly one created the milestone; the other refused, naming the file; one uid; nothing else written."""
        name = self.target_for().relative_to(self.root).as_posix()
        made = ["\n".join(line for line in out.splitlines() if line.startswith("{")) for code, out, _err in results if code == 0]
        declined = [err for code, _out, err in results if code == 1]
        self.assertEqual((1, 1), (len(made), len(declined)), results)
        self.assertEqual(f"REFUSED: a file already exists at {name}; nothing marked\n", declined[0])
        uid = json.loads(made[0])["uid"]
        self.assert_one_milestone(uid, made[0])
        self.assert_closed(uid)
        self.assertEqual(self.written_by_one_milestone(uid), self.written(before, fixture.snapshot(self.root)))
        self.assertEqual([], self.staging(), "no staging file is left")
        return uid

    def test_concurrent_two_cli_runs_started_together_one_creates_the_milestone(self):
        # The spec's own shape: two real CLI processes. The verb holds the index write lock for the whole call, so
        # these two take turns, and the second meets the name at its pre-check (see the next test).
        before = fixture.snapshot(self.root)
        procs = [self.cli(), self.cli()]
        results = [(proc.wait(timeout=180), proc.stdout.read(), proc.stderr.read()) for proc in procs]
        self.assert_one_created(results, before)

    def test_concurrent_a_second_run_past_the_check_when_the_first_takes_the_name_never_overwrites(self):
        # The instant the lock would hide: both are past the pre-check before either writes, and the second meets the
        # name only at its own create. Only the exclusive create stands between it and the first one's file.
        before = fixture.snapshot(self.root)
        with tempfile.TemporaryDirectory() as meet:
            first, second = self.child("first", meet), self.child("second", meet)
            first_out, first_err = first.communicate(timeout=180)
            Path(meet, "go").touch()
            second_out, second_err = second.communicate(timeout=180)
        for out in (first_out, second_out):
            self.assertIn("PAST THE PRE-CHECK", out, "premise: both passed the pre-check before either wrote")
        self.assert_one_created([(first.returncode, first_out, first_err), (second.returncode, second_out, second_err)], before)
        took = re.search(r"THE CREATE TOOK THE NAME (\d+)", first_out)
        self.assertIsNotNone(took, first_out + first_err)
        self.assertEqual(int(took.group(1)), os.lstat(self.target_for()).st_ino, "the first one's file, never replaced")
        self.assertIn("THE CREATE FOUND THE NAME TAKEN", second_out, "the second met the name at its exclusive create")


class StableRead(RefusalCase):
    def test_stable_read_a_working_deck_saved_during_the_read_leaves_nothing(self):
        # T122's gap: the working file changes while it is read. The save keeps the length; only its time moves.
        real, saved = Path.read_bytes, []

        def read_bytes(path):
            data = real(path)
            if path == self.working and sys._getframe(1).f_code.co_name == "_read_stable" and not saved:
                with open(path, "r+b") as handle:
                    handle.write(bytes([data[0] ^ 1]))
                saved.append(real(path))
            return data

        before = self.tree()
        with mock.patch.object(Path, "read_bytes", read_bytes):
            code, out = self.in_process(import_pair._stage)
        self.assertEqual(1, len(saved), "premise: the save landed while the copy was read")
        self.assertEqual(1, code, out)
        self.assertIn("the working file changed while it was read; nothing marked", out)
        after = self.tree()
        self.assertEqual([self.working.relative_to(self.root)],
                         sorted(path for path in set(before) | set(after) if before.get(path) != after.get(path)),
                         "nothing is written but the person's save")
        self.assertFalse(os.path.lexists(self.target_for()))


class HiddenOccupant(TwoReaders):
    """A narrower governed record at the milestone's name, and an actor who may see the working file but not that record.
    The refusal is the one sentence an ungoverned file at that name gets, in the same words with the same exit code, and
    holds nothing of the record: the path is the actor's own composition (the architect's ruling on AC6 as locked)."""

    OCCUPANT = "aaaa00000777"
    TITLE = "Narrower draft"

    def reader_world(self):
        # a shared project and a shared working deck, and a private group the marking researcher is not in
        self.share_the_project()
        record = self.studio.files / f"{self.uid}.md"
        text = record.read_text()
        self.assertEqual(1, text.count("\nextraction_scope: private\n"))
        record.write_text(text.replace("\nextraction_scope: private\n", "\nextraction_scope: ship\n", 1))
        from tests.test_b4a_audience_integration import _claim, _group, _install_on_disk
        for uid, title in ((PRIVILEGED, "Privileged principal"), (ORDINARY, "Ordinary principal")):
            (self.studio.files / f"{uid}.md").write_text(
                f'---\nuid: "{uid}"\ntype: principal\ntitle: {title}\nowner: researcher\nstatus: active\n'
                f'state: active\nextraction_scope: private\nprincipal_class: human\nmember_of: []\nschema_version: 2\n---\n')
        _install_on_disk(self.root, [_group("deadbeef", "private", members=[PRIVILEGED], owner=PRIVILEGED)],
                         [_claim(PRIVILEGED), _claim(ORDINARY), _claim(RESEARCHER)], private_uid="deadbeef")
        # one ordinary event, through the writer tropo-project.py posts with, so there is a bus to watch
        from lib.orient_usage import _strict_emitter
        _strict_emitter(self.root)("tropo.message.sent", "/tools/tropo-project", RESEARCHER, "evergreen",
                                   data={"body": "A bus to watch."})

    def occupy(self, scope):
        """At the target's name: an ungoverned deck (`scope` None), or a governed pair of `scope` (deck, companion, record)."""
        target = self.target_for()
        relative = target.relative_to(self.root).as_posix()
        folder = fixture.front(target.parent / ".tropo-studio/.tropo-folder.md")["uid"]
        target.write_bytes(b"a narrower draft under the milestone's name")
        if scope is None:
            return
        self.companion_of(target).write_text(
            f'---\nuid: "{self.OCCUPANT}"\ntype: external-artifact\ntitle: "{self.TITLE}"\noriginal_path: "{relative}"\n'
            f'member_of:\n  - "{folder}"\n  - "{fixture.PROJECT}"\n---\n')
        (self.studio.files / f"{self.OCCUPANT}.md").write_text(
            f'---\nuid: "{self.OCCUPANT}"\ntype: external-artifact\nstatus: active\nstate: active\ntitle: "{self.TITLE}"\n'
            f'owner: researcher\nsource_sidecar: "{self.companion_of(target).relative_to(self.root).as_posix()}"\n'
            f'original_path: "{relative}"\nmember_of:\n  - "{folder}"\n  - "{fixture.PROJECT}"\n'
            f'extraction_scope: {scope}\nschema_version: 2\n---\n\n# {self.TITLE}\n')
        from lib.viewer_projection import SourceGraphSource, Viewer, ViewerProjection
        projection = ViewerProjection.from_repo_root(self.root, graph=SourceGraphSource(self.root))
        seen = projection.filter_visible_uids([self.uid, fixture.PROJECT, self.OCCUPANT], Viewer(RESEARCHER))
        self.assertTrue(seen.ok, seen)
        self.assertEqual({self.uid, fixture.PROJECT} | ({self.OCCUPANT} if scope == "ship" else set()), set(seen.value),
                         f"premise: the researcher sees the working deck and its project, and the {scope} occupant or not")

    def clear(self):
        target = self.target_for()
        for path in (target, self.companion_of(target), self.studio.files / f"{self.OCCUPANT}.md"):
            if os.path.lexists(path):
                path.unlink()

    def attempt(self):
        """The real CLI's mark as the researcher, in its own process: (exit code, stdout, stderr)."""
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root),
                               "--as", "researcher", "milestone", self.uid, "--name", LABEL],
                              cwd=self.root, capture_output=True, text=True, timeout=120)
        return proc.returncode, proc.stdout, proc.stderr

    def ungoverned(self):
        """The refusal an ungoverned deck at the milestone's name gets (AC6's sentence, naming the path); then it goes."""
        self.occupy(None)
        got = self.attempt()
        self.assertEqual((1, "", f"REFUSED: a file already exists at {self.target_for().relative_to(self.root).as_posix()}; "
                                 "nothing marked\n"), got)
        self.clear()
        return got

    def assert_the_same_sentence(self, scope, ungoverned):
        """A governed pair of `scope` at the name: the ungoverned file's refusal, nothing of the record, nothing written."""
        self.occupy(scope)
        before = self.tree()
        bus = {path: data for path, data in before.items() if path.parts[:2] == ("vault", "events")}
        self.assertTrue(bus, "premise: the bus exists")
        got = self.attempt()
        self.assertEqual(ungoverned, got, "the same words and the same exit code as for an ungoverned file at that name")
        for word in (self.OCCUPANT, self.TITLE):
            self.assertNotIn(word, got[1] + got[2])
        self.assertEqual("", got[1], "no receipt")
        self.assert_nothing_written(before)
        self.assertEqual(bus, {path: data for path, data in self.tree().items() if path.parts[:2] == ("vault", "events")})


class HiddenOccupantAtThePreCheck(HiddenOccupant, RefusalCase):
    def test_occupant_a_narrower_record_at_the_name_gets_the_sentence_an_ungoverned_file_gets(self):
        self.reader_world()
        self.assert_the_same_sentence("private", self.ungoverned())

    def test_occupant_a_record_the_actor_may_see_at_the_name_gets_the_same_sentence(self):
        self.reader_world()
        self.assert_the_same_sentence("ship", self.ungoverned())


class AC10HiddenOccupantOnRetry(ChildRuns, HiddenOccupant, RefusalCase):
    def test_fault_a_narrower_record_at_the_name_while_the_journal_is_open_gets_the_ungoverned_files_sentence(self):
        self.reader_world()
        self.crash_at("staged")
        operation = self.open_operation()
        self.assert_the_same_sentence("private", self.ungoverned())
        self.assertEqual(operation, self.open_operation(), "the journal still holds the open operation")


# --------------------------------------------------------------------------------------------------------------------
# Slice 4b (task f015dffae733; AC10 as amended at 7891de9d2). While a mark is open its target is held: every step that
# files or adopts a new file in a project skips it and names it (lib/held_paths). A retry finishes from this
# operation's staged bytes when they match the journal, never reading or changing the working file. A refusal that
# leaves the line open names a cure that works; where none exists, `--abandon` closes the line.
# --------------------------------------------------------------------------------------------------------------------

#: Why the milestone journal holds an open operation's target, as every receipt that skips it says.
HOLD = "an interrupted milestone is waiting for its retry"
JOURNAL = "milestone-journal.jsonl"


class Stranded(ChildRuns, SurfacesCase):
    """A mark interrupted by a real crash, then whatever a person does next, through the real CLIs."""

    def relative(self, path=None):
        return (path or self.target_for()).relative_to(self.root).as_posix()

    def held_lines(self, text):
        return [line.strip() for line in text.splitlines() if line.strip().startswith("Held ")]

    def hold_reason(self):
        """Why a path is held, with its two ways out: the same command, or `--abandon` (f0159a1ef4a2). Written out from the
        working deck's uid and the label, so a receipt that prints something else fails here."""
        return (f"{HOLD} (to finish it run: python3 vault/tools/tropo-project.py --as researcher milestone {self.uid} "
                f"--name {shlex.quote(LABEL)}; to give it up add --abandon)")

    def held_line(self, path=None):
        return f"Held {self.relative(path)}: {self.hold_reason()}"

    def unclaimed(self, path=None):
        return {"companion": [], "record": [], "jsonl": [], "sqlite": []} == self.claims(self.relative(path))

    def facts_of(self, path):
        """The bytes, inode, mtime and size of a file: what "not read for its bytes, written or touched" can show."""
        held = os.lstat(path)
        return path.read_bytes(), held.st_ino, held.st_mtime_ns, held.st_size

    def put_file(self, name, data=b"speaker notes for the garden session\n", folder=None):
        path = (folder or self.working.parent) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def walker(self, *args, expected_code=0):
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-walker.py"), "--studio-root", str(self.root),
                               *args], cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(expected_code, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def run_named(self, command):
        """A command a refusal or warning names, run as written from the Studio root: a tropo-project.py line runs
        this checkout's tool against this Studio with the arguments the line gives; `mv` runs as it is."""
        argv = shlex.split(command)
        if argv[0] == "mv":
            return subprocess.run(argv, cwd=self.root, capture_output=True, text=True, check=True, timeout=60)
        self.assertEqual(["python3", "vault/tools/tropo-project.py"], argv[:2], command)
        return subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root), *argv[2:]],
                              cwd=self.root, capture_output=True, text=True, timeout=120)

    def gone_refusal(self):
        """The refusal for a lost or mismatched staging copy beside a working file that no longer matches."""
        command = shlex.join(["python3", "vault/tools/tropo-project.py", "--as", "researcher", "milestone", self.uid,
                              "--name", LABEL, "--abandon"])
        return ("REFUSED: the working file no longer matches the journaled digest, and this mark's staged copy is "
                f"missing or does not match it; nothing marked. To give up this mark, run: {command}\n")

    def assert_no_open_line(self):
        lines = self.operations()
        closed = {line["id"] for line in lines if line.get("done")}
        self.assertEqual(set(), {line["id"] for line in lines if not line.get("done")} - closed, lines)

    def abandoned(self, operation, out):
        """Give the mark up by the command the refusal `out` names: its receipt, the line closed as abandoned."""
        proc = self.run_named(out.split("To give up this mark, run: ", 1)[1].strip())
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual({"abandoned": self.relative(), "uid": operation["uid"], "label": LABEL,
                          "persistence": "uncommitted"}, json.loads(proc.stdout))
        self.assertEqual({"id": operation["id"], "done": True, "abandoned": True}, self.operations()[-1])
        self.assert_no_open_line()
        return proc

    def fresh_milestone(self, operation, expected_bytes):
        """After an abandon, the same mark makes a new milestone with a NEW uid, of the working file as it is now."""
        receipt = json.loads(self.milestone())
        self.assertNotEqual(operation["uid"], receipt["uid"], "a new mark mints its own uid")
        target = self.target_for()
        self.assertEqual(expected_bytes, target.read_bytes())
        self.assertEqual({"companion": [receipt["uid"]], "record": [receipt["uid"]], "jsonl": [receipt["uid"]],
                          "sqlite": [receipt["uid"]]}, self.claims(self.relative()))
        self.assertFalse((self.studio.files / f"{operation['uid']}.md").exists(), "the abandoned uid has no record")
        self.assertEqual(f"intact {hashlib.sha256(expected_bytes).hexdigest()}\n", self.verify(receipt["uid"]))
        return receipt

    def finished(self, operation, receipt, working_before=None):
        """The retry's end state: the journaled uid and bytes on all four surfaces, verify intact, the line closed,
        and the working file exactly as the person left it."""
        self.assert_one_milestone(operation["uid"], receipt)
        self.assertEqual(f"intact {operation['source_sha256']}\n", self.verify(operation["uid"]))
        self.assert_no_open_line()
        self.assertIn({"id": operation["id"], "done": True}, self.operations(), "the operation is closed as done")
        self.assertEqual([], [path for path in self.staging() if f".{operation['uid']}." in path.name],
                         "no staging file of this operation is left")
        if working_before is not None:
            self.assertEqual(working_before, self.facts_of(self.working), "the working file is not read, written or touched")


class AC10TheOpenTargetIsHeld(Stranded):
    """The probe of f015dffae733 and its matrix: a crash at each point, an ordinary activation between, the working
    deck edited; the activation leaves the open target alone and names the hold, and the retry finishes."""

    def test_fault_after_the_final_name_an_activation_leaves_the_copy_alone_and_names_the_hold(self):
        self.crash_at("linked")
        operation = self.open_operation()
        target = self.target_for()
        placed = os.lstat(target)
        receipt = self.activate("R2")
        self.assertEqual([self.held_line()], self.held_lines(receipt), receipt)
        self.assertTrue(self.unclaimed(), f"the copy is not filed as an ordinary deck: {self.claims(self.relative())}")
        self.assertNotIn(target.name, "\n".join(line for line in receipt.splitlines() if not line.strip().startswith("Held ")))
        self.assertTrue(os.path.samestat(placed, os.lstat(target)), "the copy is left as it is")
        self.assertEqual(operation, self.open_operation(), "the line stays open for the retry")

        self.finished(operation, self.milestone())
        again = self.activate("R3")
        self.assertEqual([], self.held_lines(again), "a closed line holds nothing")
        self.assertIn("filed 0, already governed 2, refreshed 0", again)

    def test_fault_after_the_staging_copy_an_activation_names_the_hold_though_no_file_is_at_the_target(self):
        # Vela's M8b (the installed walk of 28efdedc7): a kill that leaves only the hidden staging file. Nothing is at the
        # target to leave alone, but an operation is open, and the amended AC10 evidence says the receipt names the hold:
        # once, by its target, never by its staging file.
        self.crash_at("staged")
        operation = self.open_operation()
        target = self.target_for()
        [staged] = self.staging()
        kept = (os.lstat(staged).st_ino, staged.read_bytes())
        self.assertFalse(os.path.lexists(target), "premise: no file at the target")
        receipt = self.activate("R2")
        self.assertEqual([self.held_line()], self.held_lines(receipt), receipt)
        self.assertNotIn(staged.name, receipt, "the hidden staging file is not named")
        self.assertFalse(os.path.lexists(target), "nothing is filed or created at the target")
        self.assertEqual(kept, (os.lstat(staged).st_ino, staged.read_bytes()), "the staging copy is left alone")
        self.assertEqual(operation, self.open_operation(), "the line stays open for the retry")
        self.finished(operation, self.milestone())
        self.assertEqual([], self.held_lines(self.activate("R3")), "a closed line is named no more")

    def crash_edit_activate_retry(self, step):
        self.crash_at(step)
        operation = self.open_operation()
        target = self.target_for()
        edited = self.save_in_place(self.working, "with the garden budget")
        receipt = self.activate("R2")
        # the working deck is refreshed by 4a under its own uid, and the open target is left alone
        self.assertIn("refreshed 1", receipt)
        for surface in self.facts(self.uid, self.working):
            self.assertEqual(edited, surface["content_sha256"])
        # an open operation is named once whether or not a file is at its target (Vela's M8b: a kill that left only the staging file)
        self.assertEqual([self.held_line()], self.held_lines(receipt), receipt)
        self.assertEqual({"companion": [operation["uid"]] if step == "companion" else [], "record": [], "jsonl": [],
                          "sqlite": []}, self.claims(self.relative()), "nothing is filed at the open target")
        self.assertEqual(operation, self.open_operation())

        working = self.facts_of(self.working)
        self.finished(operation, self.milestone(), working)
        self.assertEqual(edited, hashlib.sha256(self.working.read_bytes()).hexdigest(), "the person's edit, byte for byte")
        again = self.activate("R3")
        self.assertEqual([], self.held_lines(again))
        self.assertIn("filed 0, already governed 2, refreshed 0", again)
        for surface in self.facts(self.uid, self.working):
            self.assertEqual(edited, surface["content_sha256"], "the working deck keeps its own refreshed fingerprint")
        self.assertEqual(f"intact {operation['source_sha256']}\n", self.verify(operation["uid"]))

    def test_fault_after_the_staging_copy_an_activation_and_an_edit_between_the_retry_finishes(self):
        self.crash_edit_activate_retry("staged")

    def test_fault_after_the_final_name_an_activation_and_an_edit_between_the_retry_finishes(self):
        self.crash_edit_activate_retry("linked")

    def test_fault_after_the_companion_an_activation_and_an_edit_between_the_retry_finishes(self):
        self.crash_edit_activate_retry("companion")

    def test_fault_after_the_pair_is_staged_an_activation_and_an_edit_between_the_retry_finishes(self):
        self.crash_edit_activate_retry("pair")


class AC10StagedBytes(Stranded):
    """The staged-bytes rule of AC10 as amended: this operation's staging file, by the reserved uid in its name, is
    the marked bytes when its digest matches; missing or mismatched, the copy restarts only from an unchanged working
    file, and otherwise the mark refuses, naming the change and the command that gives it up."""

    def flip_last_byte(self, path):
        with open(path, "r+b") as handle:
            handle.seek(-1, os.SEEK_END)
            last = handle.read(1)
            handle.seek(-1, os.SEEK_END)
            handle.write(bytes([last[0] ^ 1]))

    def test_fault_a_staging_copy_that_does_not_match_restarts_from_a_working_deck_as_journaled(self):
        self.crash_at("staged")
        operation = self.open_operation()
        [staged] = self.staging()
        self.flip_last_byte(staged)  # a torn or altered staging copy
        self.finished(operation, self.milestone())
        self.assertEqual(self.working.read_bytes(), self.target_for().read_bytes())
        self.assertFalse(os.path.lexists(staged), "the mismatched staging copy is removed when the copy restarts")

    def strand_without_staged_bytes(self, lose):
        self.crash_at("staged")
        operation = self.open_operation()
        [staged] = self.staging()
        if lose:
            staged.unlink()
        else:
            self.flip_last_byte(staged)
        with open(self.working, "ab") as handle:
            handle.write(b"edited after the interrupted mark")
        before = fixture.snapshot(self.root)
        out = self.milestone(expected_code=1)
        self.assertEqual(self.gone_refusal(), out)
        after = fixture.snapshot(self.root)
        self.assertEqual([], sorted(str(p) for p in set(before) | set(after)
                                    if before.get(p) != after.get(p) and p != LOCK), "nothing is written")
        self.assertEqual(operation, self.open_operation())
        return operation, out

    def test_fault_a_lost_staging_copy_and_an_edited_working_deck_name_the_change_and_abandon_ends_it(self):
        operation, out = self.strand_without_staged_bytes(lose=True)
        working = self.facts_of(self.working)
        self.abandoned(operation, out)
        self.assertEqual(working, self.facts_of(self.working), "abandon leaves the working file alone")
        self.fresh_milestone(operation, self.working.read_bytes())

    def test_fault_a_mismatched_staging_copy_and_an_edited_working_deck_name_the_change_and_abandon_ends_it(self):
        operation, out = self.strand_without_staged_bytes(lose=False)
        self.abandoned(operation, out)
        self.assertEqual([], self.staging(), "abandon removes this operation's staging files")
        self.fresh_milestone(operation, self.working.read_bytes())

    def older_closed_operation(self):
        """A second, older, CLOSED operation of the same label, whose staging file is still on disk with other bytes.
        Its reserved uid sorts before any minted one, so a lookup by the label alone would meet it first."""
        target = self.target_for()
        older = dict(id="0" * 32, source_uid=self.uid, source_sha256="0" * 64, label=LABEL,
                     target=self.relative(), uid="0000000000aa")
        from lib import pair_move
        pair_move.append(self.journal(), older)
        pair_move.append(self.journal(), {"id": older["id"], "done": True})
        stale = target.with_name(f".{target.name}.{older['uid']}.4242.0.tmp")
        data = self.working.read_bytes()
        stale.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        self.assertNotEqual(self.digest, hashlib.sha256(stale.read_bytes()).hexdigest(), "premise: other bytes")
        return stale, self.facts_of(stale)

    def assert_untouched(self, stale, held):
        self.assertTrue(os.path.lexists(stale), "the other operation's staging file is not removed")
        self.assertEqual(held, self.facts_of(stale), "the other operation's staging file is not used or changed")

    def test_fault_another_operations_staging_copy_of_the_same_label_is_never_used(self):
        stale, held = self.older_closed_operation()
        self.crash_at("staged")
        operation = self.open_operation()
        self.assertNotEqual("0000000000aa", operation["uid"])
        with open(self.working, "ab") as handle:
            handle.write(b"edited after the interrupted mark")
        working = self.facts_of(self.working)
        self.finished(operation, self.milestone(), working)
        self.assertEqual(self.digest, hashlib.sha256(self.target_for().read_bytes()).hexdigest(), "this operation's bytes")
        self.assert_untouched(stale, held)

    def test_fault_another_operations_staging_copy_is_not_used_when_this_ones_is_lost(self):
        stale, held = self.older_closed_operation()
        self.crash_at("staged")
        operation = self.open_operation()
        [own] = [path for path in self.staging() if path != stale]
        own.unlink()
        # an unchanged working file: the copy restarts from it, never from the other operation's file
        self.finished(operation, self.milestone())
        self.assertEqual(self.working.read_bytes(), self.target_for().read_bytes())
        self.assert_untouched(stale, held)


class AC10EveryOpenRefusalHasACure(Stranded):
    """Each refusal that leaves the line open, and the cure it names, carried out to a finished milestone."""

    def collision(self, path):
        return f"REFUSED: a file already exists at {self.relative(path)}; nothing marked\n"

    def test_fault_a_hand_placed_file_moved_away_lets_the_same_command_finish(self):
        self.crash_at("staged")
        operation = self.open_operation()
        target = self.target_for()
        target.write_bytes(b"a deck someone else saved under this name")
        self.assertEqual(self.collision(target), self.milestone(expected_code=1))
        away = self.root.parent / "kept by hand.pptx"
        self.run_named(shlex.join(["mv", self.relative(), str(away)]))
        self.finished(operation, self.milestone())
        self.assertEqual(b"a deck someone else saved under this name", away.read_bytes(), "the moved file is intact")

    def test_fault_a_stray_companion_moved_away_lets_the_same_command_finish(self):
        self.crash_at("linked")
        operation = self.open_operation()
        stray = self.companion_of(self.target_for())
        stray.write_bytes(b'---\nuid: "aaaa00000099"\n---\n')
        self.assertEqual(self.collision(stray), self.milestone(expected_code=1))
        away = self.root.parent / "stray companion.md"
        self.run_named(shlex.join(["mv", self.relative(stray), str(away)]))
        self.finished(operation, self.milestone())
        self.assertEqual(b'---\nuid: "aaaa00000099"\n---\n', away.read_bytes())

    def edit_placed_copy(self):
        target = self.target_for()
        with open(target, "r+b") as handle:  # in place: the staging link is the same file, so it shows the edit too
            handle.seek(-1, os.SEEK_END)
            last = handle.read(1)
            handle.seek(-1, os.SEEK_END)
            handle.write(bytes([last[0] ^ 1]))
        self.assertEqual(self.collision(target), self.milestone(expected_code=1))
        away = self.root.parent / "edited copy.pptx"
        self.run_named(shlex.join(["mv", self.relative(), str(away)]))
        return away, away.read_bytes()

    def test_fault_an_edited_placed_copy_moved_away_lets_the_same_command_finish_from_the_working_deck(self):
        self.crash_at("linked")
        operation = self.open_operation()
        away, edited = self.edit_placed_copy()
        self.finished(operation, self.milestone())
        self.assertEqual(self.working.read_bytes(), self.target_for().read_bytes())
        self.assertEqual(edited, away.read_bytes(), "the person's edited copy is kept where they moved it")

    def test_fault_an_edited_placed_copy_and_an_edited_working_deck_end_with_abandon_and_a_new_milestone(self):
        self.crash_at("linked")
        operation = self.open_operation()
        with open(self.working, "ab") as handle:
            handle.write(b"edited after the interrupted mark")
        away, edited = self.edit_placed_copy()
        out = self.milestone(expected_code=1)
        self.assertEqual(self.gone_refusal(), out)
        self.abandoned(operation, out)
        self.fresh_milestone(operation, self.working.read_bytes())
        self.assertEqual(edited, away.read_bytes())


class AC11TwoRetriesOfAnOpenLine(Stranded):
    def retries(self, *procs):
        return [(proc.wait(timeout=180), proc.stdout.read(), proc.stderr.read()) for proc in procs]

    def cli(self):
        return subprocess.Popen([sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root),
                                 "--as", "researcher", "milestone", self.uid, "--name", LABEL],
                                cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_concurrent_two_retries_of_an_open_line_finish_it_once_and_mint_no_second_uid(self):
        self.crash_at("staged")
        operation = self.open_operation()
        with open(self.working, "ab") as handle:
            handle.write(b"edited after the interrupted mark")
        working = self.facts_of(self.working)
        records = sorted(p.name for p in self.studio.files.iterdir())
        results = self.retries(self.cli(), self.cli())
        made = [out for code, out, _err in results if code == 0]
        declined = [err for code, _out, err in results if code == 1]
        self.assertEqual((1, 1), (len(made), len(declined)), results)
        self.assertEqual(f"REFUSED: a file already exists at {self.relative()}; nothing marked\n", declined[0],
                         "the other meets the finished milestone at its name")
        self.finished(operation, made[0].strip(), working)
        self.assertEqual(sorted(records + [f"{operation['uid']}.md"]), sorted(p.name for p in self.studio.files.iterdir()),
                         "one record, under the journaled uid: no uid is minted twice")

    def test_concurrent_an_activation_beside_the_retry_never_files_the_copy(self):
        self.crash_at("linked")
        operation = self.open_operation()
        env = dict(os.environ, TROPO_TELEMETRY_ROOT=str(self.root / ".tropo-studio/telemetry"))
        boot = subprocess.Popen([sys.executable, "-B", str(TOOLS / "tropo-boot-run.py"), "--studio", str(self.root),
                                 "open", "--agent", "researcher", "--generation", "R2"], cwd=self.root, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        retry = self.cli()
        (boot_code, boot_out, boot_err), (code, out, err) = self.retries(boot, retry)
        self.assertEqual((0, 0), (boot_code, code), boot_out + boot_err + out + err)
        self.assertNotIn("Copied locally", boot_out + boot_err)
        self.assertIn(self.held_lines(boot_out + boot_err), ([], [self.held_line()]))
        self.finished(operation, out.strip())


class HeldPathCensus(Stranded):
    """One test per entry point that can file or adopt a new file in a project: each skips the open target and names
    it. The ordinary activation is AC10TheOpenTargetIsHeld; the rest are here."""

    def strand(self):
        self.crash_at("linked")
        return self.open_operation()

    def test_held_the_walker_ingest_skips_it_and_names_it(self):
        operation = self.strand()
        other = self.put_file("Speaker notes.txt")
        out = self.walker("ingest", "--root", self.relative(self.working.parent), "--executive", "researcher")
        self.assertIn(f"    ~ {self.relative()}: {self.hold_reason()}", out.stdout.splitlines(), out.stdout)
        self.assertTrue(self.unclaimed())
        self.assertTrue(self.companion_of(other).is_file(), "an ordinary new file beside it is filed")
        self.assertEqual(operation, self.open_operation())
        out = self.walker("ingest", "--root", self.relative(self.working.parent), "--executive", "researcher", "--json")
        self.assertEqual([{"file": self.relative(), "reason": self.hold_reason()}], json.loads(out.stdout)["held_files"])
        self.finished(operation, self.milestone())

    def test_held_the_walker_create_sidecar_skips_it_and_names_it(self):
        operation = self.strand()
        before = self.tree()
        out = self.walker("create-sidecar", "--source", str(self.target_for()), "--executive", "researcher",
                          expected_code=1)
        self.assertIn(f"held {self.relative()}: {self.hold_reason()}; nothing filed", out.stderr)
        self.assertEqual(before, self.tree())
        self.finished(operation, self.milestone())

    def test_held_the_walker_reconcile_skips_it_and_names_it(self):
        operation = self.strand()
        other = self.put_file("Speaker notes.txt")
        out = self.walker("reconcile", "--scope", "folder:" + self.relative(self.project), "--apply",
                          "--executive", "researcher", "--run-uid", "held-reconcile")
        events = [event for event in json.loads(out.stdout)["events"] if event.get("path") == self.relative()]
        self.assertEqual(1, len(events), out.stdout)
        self.assertEqual((False, f"held {self.relative()}: {self.hold_reason()}"),
                         (events[0]["applied"], events[0]["deferred_reason"]))
        self.assertTrue(self.unclaimed())
        for staged in self.staging():  # the operation's staging link is its evidence: never filed either
            self.assertFalse(self.companion_of(staged).exists(), staged.name)
        self.assertTrue(self.companion_of(other).is_file(), "an ordinary new file beside it is filed")
        self.finished(operation, self.milestone())

    def test_held_the_walker_apply_of_one_event_skips_it_and_names_it(self):
        operation = self.strand()
        before = self.tree()
        out = self.walker("apply", "--event", json.dumps({"action": "create_sidecar", "path": self.relative()}),
                          "--executive", "researcher", expected_code=2)
        self.assertEqual(f"held {self.relative()}: {self.hold_reason()}", json.loads(out.stdout)["error"])
        self.assertEqual(before, self.tree())
        self.finished(operation, self.milestone())

    def test_held_the_walker_relink_skips_it_and_names_it(self):
        operation = self.strand()
        before = self.tree()
        # a held path is not user material while held: relink names the hold and its two ways out (f0159a1ef4a2), where
        # it used to refuse with its generic "requires a file in the bound project user material"
        out = self.walker("relink", self.relative(), "--as-new", "--executive", "researcher", expected_code=1)
        self.assertIn(f"ValueError: held {self.relative()}: {self.hold_reason()}; nothing relinked", out.stderr)
        self.assertNotIn("requires a file in the bound project user material", out.stderr)
        self.assertEqual({p: b for p, b in before.items() if p != LOCK},
                         {p: b for p, b in self.tree().items() if p != LOCK})
        self.finished(operation, self.milestone())

    def test_held_an_import_batch_naming_it_writes_nothing_and_names_it(self):
        operation = self.strand()
        manifest = self.manifest_naming(self.target_for())
        before = self.tree()
        out = self.import_batch("apply", manifest, expected_code=1)
        self.assertEqual(before, self.tree(), "nothing is written")
        self.assertTrue([line for line in out.splitlines() if self.relative() in line and self.hold_reason() in line], out)
        self.finished(operation, self.milestone())

    def test_held_a_folder_mount_of_its_folder_cannot_adopt_it(self):
        # tropo-folder's adoption ingests through the walker's ingest (held there), but it never reaches it here:
        # a project folder's governed files make its adoption refuse before any ingest.
        operation = self.strand()
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-folder.py"), "mount", str(self.working.parent),
                               "--name", "inbox", "--root", str(self.root), "--as", "researcher"],
                              cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        mount = re.search(r"\[ATTACHED\] (\w+)", proc.stdout).group(1)
        proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-folder.py"), "adopt", mount, "--root",
                               str(self.root), "--as", "researcher"], cwd=self.root, capture_output=True, text=True,
                              timeout=120)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("UID_COLLISION", proc.stderr)
        self.assertTrue(self.unclaimed())
        self.assertEqual(operation, self.open_operation())

    def test_held_a_file_of_the_same_name_in_another_folder_is_filed(self):
        operation = self.strand()
        twin = self.put_file(self.target_for().name, self.working.read_bytes(), folder=self.project / "drafts")
        receipt = self.activate("R2")
        self.assertEqual([self.held_line()], self.held_lines(receipt), receipt)
        self.assertTrue(self.unclaimed())
        self.assertEqual(1, len(self.claims(self.relative(twin))["record"]), "the same name in another folder is filed")
        self.finished(operation, self.milestone())

    def test_held_a_closed_line_holds_nothing(self):
        operation = self.strand()
        from lib import pair_move
        pair_move.append(self.journal(), {"id": operation["id"], "done": True})  # closed by hand, never finished
        receipt = self.activate("R2")
        self.assertEqual([], self.held_lines(receipt), receipt)
        self.assertIn(f"Copied locally (uncommitted): {self.relative()}", receipt, "as before slice 4b: filed")

    def test_held_no_journal_holds_nothing(self):
        other = self.put_file("Speaker notes.txt")
        receipt = self.activate("R2")
        self.assertFalse(self.journal().exists())
        self.assertEqual([], self.held_lines(receipt), receipt)
        self.assertIn("filed 1, already governed 1, refreshed 0", receipt)
        self.assertTrue(self.companion_of(other).is_file())


class PairMoveKeepsCopiesAndMoves(Stranded):
    """The activation's copy and move planning (lib/pair_move) is as before when no line is open, and an open line holds
    only its own path: a copy and a move of other files in the SAME folder are handled in the same activation."""

    #: The receipt lines pair_move writes (a move, a copy, a held path, a pending identity, a removed source).
    PLANNED = ("Moved locally", "Copied locally", "Held ", "Pending ", "Filed as new", "Removed source")

    def planned(self, receipt):
        return sorted(line.strip() for line in receipt.splitlines() if line.strip().startswith(self.PLANNED))

    def notes_filed(self):
        notes = self.put_file("Speaker notes.txt", folder=self.project / "notes")
        receipt = self.activate("R2")
        self.assertIn(f"Filed locally (uncommitted): {self.relative(notes)}", receipt)
        return notes, str(fixture.front(self.companion_of(notes))["uid"])

    def copy_and_move(self, notes):
        """Move the notes into the deck's folder and copy the deck there under another name: what pair_move plans."""
        moved = self.working.parent / notes.name
        os.rename(notes, moved)
        copy = self.working.parent / "Guest speaker (copy).pptx"
        shutil.copyfile(self.working, copy)
        receipt = self.activate("R3")
        self.assertTrue(self.companion_of(copy).is_file(), f"the copy is filed:\n{receipt}")
        copy_uid = str(fixture.front(self.companion_of(copy))["uid"])
        return receipt, moved, copy, copy_uid

    def expected(self, notes, notes_uid, moved, copy, copy_uid, of=None):
        return sorted([f"Moved locally (uncommitted): {self.relative(notes)} -> {self.relative(moved)} ({notes_uid})",
                       f"Copied locally (uncommitted): {self.relative(copy)} ({copy_uid}); {of or 'copy_of ' + self.uid}"])

    def assert_handled(self, receipt, notes, notes_uid, moved, copy, copy_uid):
        self.assertEqual(self.relative(moved), fixture.front(self.studio.files / f"{notes_uid}.md")["original_path"],
                         "the move kept the notes' identity at its new path")
        self.assertEqual([copy_uid], self.claims(self.relative(copy))["record"])
        self.assertEqual(self.uid, fixture.front(self.companion_of(self.working))["uid"], "the deck keeps its uid")

    def test_pair_move_with_no_journal_copies_and_moves_as_before(self):
        notes, notes_uid = self.notes_filed()
        receipt, moved, copy, copy_uid = self.copy_and_move(notes)
        self.assertFalse(self.journal().exists(), "premise: no milestone journal")
        self.assertEqual(self.expected(notes, notes_uid, moved, copy, copy_uid), self.planned(receipt), receipt)
        self.assert_handled(receipt, notes, notes_uid, moved, copy, copy_uid)

    def test_pair_move_with_only_closed_lines_copies_and_moves_as_before(self):
        notes, notes_uid = self.notes_filed()
        self.milestone()  # a finished mark: its line is closed
        self.assertEqual(2, len(self.operations()), "premise: one line and its closing line")
        receipt, moved, copy, copy_uid = self.copy_and_move(notes)
        # the finished milestone is a second live file with the deck's bytes: pair_move says so, as it always has
        self.assertEqual(self.expected(notes, notes_uid, moved, copy, copy_uid, of="copy of one of 2 identical files"),
                         self.planned(receipt), receipt)
        self.assert_handled(receipt, notes, notes_uid, moved, copy, copy_uid)

    def test_pair_move_with_one_open_line_still_copies_and_moves_other_files_in_the_same_folder(self):
        notes, notes_uid = self.notes_filed()
        self.crash_at("linked")
        operation = self.open_operation()
        receipt, moved, copy, copy_uid = self.copy_and_move(notes)
        self.assertEqual(sorted(self.expected(notes, notes_uid, moved, copy, copy_uid) + [self.held_line()]),
                         self.planned(receipt), receipt)
        self.assert_handled(receipt, notes, notes_uid, moved, copy, copy_uid)
        self.assertTrue(self.unclaimed(), "only the held path is skipped")
        self.finished(operation, self.milestone())


class UnreadableJournal(Stranded):
    """A milestone journal that cannot be read: that project files nothing this time and the warning says how to file
    anyway; another project in the same Studio is filed either way."""

    def damage(self):
        journal = self.journal()
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_bytes(b'{"id": "1", "source_uid": \n{"id": "1", "done": true}\n')
        return journal

    def warning(self):
        path = self.relative(self.journal())
        return (f"{self.relative(self.project)}: milestone journal unreadable (a damaged line) at {path}; nothing in this "
                f"project was filed this time. To file anyway, move it aside ({shlex.join(['mv', path, path + '.damaged'])}); "
                "a half-made milestone copy will then be filed as an ordinary file.")

    def test_unreadable_journal_files_nothing_in_that_project_and_says_how_to_file_anyway(self):
        self.damage()
        other = self.put_file("Speaker notes.txt")
        receipt = self.activate("R2")
        self.assertIn(self.warning(), receipt)
        self.assertFalse(self.companion_of(other).exists(), "nothing in this project is filed")
        # the walker over both projects: this one is skipped with the warning, the other is filed
        sibling = self.sibling / "01-inbox/Summer speaker.pptx"
        self.assertFalse(self.companion_of(sibling).exists(), "premise: the other project's deck is not filed yet")
        out = self.walker("ingest", "--root", "projects", "--executive", "researcher")
        self.assertIn(self.warning(), out.stdout + out.stderr)
        self.assertFalse(self.companion_of(other).exists())
        self.assertTrue(self.companion_of(sibling).is_file(), "another project in the same Studio is filed")

    def test_unreadable_journal_a_half_made_copy_is_not_filed_as_a_copy_either(self):
        # T123's: the builder's mutant survived with both guards removed. A byte-identical copy of a live pair is filed AS A COPY by
        # lib/pair_move.py before the walker runs (the route the stranded-mark probe found), and the test above only drops a brand-new
        # file, which the walker's own guard holds. With the journal unreadable that route must be held too, or a half-made milestone
        # is filed as an ordinary deck while nothing can say it was a milestone.
        self.crash_at("linked")
        target = self.target_for()
        self.assertTrue(target.is_file() and not self.companion_of(target).exists(), "premise: a half-made, ungoverned copy")
        self.damage()

        def governed():
            """The record file names in vault/files, the uids of the JSONL surface, the uids of the SQLite entries."""
            rows = [json.loads(line) for line in self.studio.current_surface.read_text().splitlines()]
            return ({path.name for path in self.studio.files.glob("*.md")}, {str(row["uid"]) for row in rows},
                    {str(uid) for (uid,) in self.sql("SELECT uid FROM entries")})

        records, jsonl, sqlite = governed()
        receipt = self.activate("R2")
        after = governed()
        self.assertEqual(records, after[0], "no record is written while the journal cannot be read")
        self.assertEqual(jsonl, after[1], "no JSONL row is written while the journal cannot be read")
        self.assertEqual(sqlite, after[2], "no SQLite row is written while the journal cannot be read")
        self.assertIn(self.warning(), receipt)
        self.assertFalse(self.companion_of(target).exists(), "the half-made copy is not filed while the journal cannot be read")
        self.assertNotIn("Copied locally", receipt)

    def test_unreadable_journal_moved_aside_lets_that_project_be_filed(self):
        journal = self.damage()
        kept = journal.read_bytes()
        other = self.put_file("Speaker notes.txt")
        receipt = self.activate("R2")
        self.assertIn(self.warning(), receipt)
        self.run_named(receipt.split("move it aside (", 1)[1].split(");", 1)[0])
        self.assertEqual(kept, journal.with_name(journal.name + ".damaged").read_bytes(), "kept for the record")
        receipt = self.activate("R3")
        self.assertNotIn("unreadable", receipt)
        self.assertTrue(self.companion_of(other).is_file(), "the project is filed again")

    def test_unreadable_journal_a_new_milestone_names_the_cure_and_finishes_after_it(self):
        journal = self.damage()
        path = self.relative(journal)
        out = self.milestone(expected_code=1)
        self.assertEqual(f"REFUSED: the milestone journal is unreadable (a damaged line) at {path}; nothing marked. To "
                         f"mark anyway, move it aside ({shlex.join(['mv', path, path + '.damaged'])}) and run the same "
                         "command again\n", out)
        self.run_named(out.split("move it aside (", 1)[1].split(")", 1)[0])
        receipt = json.loads(self.milestone())
        self.assertEqual({"companion": [receipt["uid"]], "record": [receipt["uid"]], "jsonl": [receipt["uid"]],
                          "sqlite": [receipt["uid"]]}, self.claims(self.relative()))
        self.assertEqual(f"intact {self.digest}\n", self.verify(receipt["uid"]))


class AbandonAnOpenLine(Stranded):
    def abandon(self, expected_code=0):
        argv = [sys.executable, "-B", str(TOOLS / "tropo-project.py"), "--studio", str(self.root), "--as", "researcher",
                "milestone", self.uid, "--name", LABEL, "--abandon"]
        proc = subprocess.run(argv, cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(expected_code, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def test_abandon_with_no_open_line_says_so_and_writes_nothing(self):
        before = {p: b for p, b in self.tree().items() if p != LOCK}
        proc = self.abandon(expected_code=1)
        self.assertEqual(("", "REFUSED: no interrupted mark of this name is open; nothing abandoned\n"),
                         (proc.stdout, proc.stderr))
        self.assertEqual(before, {p: b for p, b in self.tree().items() if p != LOCK})
        # and after a finished milestone, whose line is closed, the same
        self.milestone()
        before = {p: b for p, b in self.tree().items() if p != LOCK}
        self.assertEqual("REFUSED: no interrupted mark of this name is open; nothing abandoned\n",
                         self.abandon(expected_code=1).stderr)
        self.assertEqual(before, {p: b for p, b in self.tree().items() if p != LOCK})

    def test_abandon_closes_the_line_removes_its_staging_files_and_touches_nothing_else(self):
        self.crash_at("linked")
        operation = self.open_operation()
        target = self.target_for()
        placed, working = self.facts_of(target), self.facts_of(self.working)
        before = fixture.snapshot(self.root)
        proc = self.abandon()
        self.assertEqual({"abandoned": self.relative(), "uid": operation["uid"], "label": LABEL,
                          "persistence": "uncommitted"}, json.loads(proc.stdout))
        after = fixture.snapshot(self.root)
        staged = [str(p) for p in before if p.name.startswith(f".{target.name}.{operation['uid']}.")]
        self.assertEqual(1, len(staged), "premise: the staging link")
        self.assertEqual(sorted([self.relative(self.journal())] + staged),
                         sorted(str(p) for p in set(before) | set(after) if before.get(p) != after.get(p) and p != LOCK),
                         "only the journal and this operation's staging files change")
        self.assertEqual([], self.staging())
        self.assertEqual({"id": operation["id"], "done": True, "abandoned": True}, self.operations()[-1])
        self.assertEqual(placed, self.facts_of(target), "the file at the target is left as it is")
        self.assertEqual(working, self.facts_of(self.working))
        # given up, the copy at the target is no longer held: it is the person's file, and a new mark meets it there
        self.assertEqual(f"REFUSED: a file already exists at {self.relative()}; nothing marked\n",
                         self.milestone(expected_code=1))


# --------------------------------------------------------------------------------------------------------------------
# AC8: each part is load-bearing. Each slip below is applied to a THROWAWAY COPY of the tools; the named tests run there
# and must fail by assertion; the copy is restored byte for byte and the same tests pass again. The shape is
# test_orient_project_target_b5.py's AC7EachPartIsLoadBearing, with one addition: the mutated code appends a line to a
# file inside the throwaway Studio, so a mutant that was never reached fails the harness instead of passing it.
# --------------------------------------------------------------------------------------------------------------------

#: Where a mutated text says it was reached: replaced, when it is applied, by one statement that appends the
#: mutation's key to the throwaway Studio's log.
REACHED = "@REACHED@"


def _clean_env():
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(Path.home()), "PYTHONDONTWRITEBYTECODE": "1",
           "COLUMNS": "400"}
    if os.environ.get("TMPDIR"):
        env["TMPDIR"] = os.environ["TMPDIR"]
    return env


class AC8EachPartIsLoadBearing(unittest.TestCase):
    """Each spec slip, applied to a throwaway copy of the tools, turns its named tests red by assertion (a mutant that
    dies by error, or that was never reached, counts as missed), at the assertion it names, and the same tests are green
    again after the restore. The template's check, no "error" in the summary line, is not enough on its own: pytest
    reports a non-assertion exception raised inside a test body as "failed", not "error", so in
    test_orient_project_target_b5.py a mutant whose test crashes passes as a red-by-assertion one; the junit check
    here (each named test's failure message starts with AssertionError) closes that gap."""

    MODULE = Path(__file__).name
    #: What the named tests load beside this module: the fixture modules, the deck, and the package's own files.
    TEST_FILES = ("__init__.py", "conftest.py", "test_project_inbox_on_activation.py", "test_index_lifecycle.py",
                  "test_b4a_audience_integration.py", "fixtures/project-inbox-activation.pptx")
    #: key: (the slip, the file under vault/tools, the anchor, its replacement, the tests that must go red, the words
    #: each red test's failure message must hold: the assertion, or the sub-case, where it goes red)
    MUTATIONS = {
        "a": ("someone reads the working deck as text and writes it back: the copy, its digest and its record hold "
              "re-encoded bytes, which the staged-digest check cannot see",
              "lib/project_milestones.py",
              "    data = source.read_bytes()\n",
              "    @REACHED@\n"
              "    data = source.read_text(encoding=\"utf-8\", errors=\"replace\").encode(\"utf-8\")\n",
              ("AC1OneGestureMarksAMilestone::test_mark_makes_an_exact_governed_copy_with_the_working_files_memberships",),
              "the copy's bytes equal the working file's"),
        "b": ("someone lets the 4a writer refresh a changed milestone like any file",
              "lib/import_apply.py",
              "    if milestone_changed(front, updates[\"content_sha256\"]):\n"
              "        raise MilestoneChanged(MILESTONE_CHANGED)  # before any write: the caller's receipt names the file\n",
              "    if milestone_changed(front, updates[\"content_sha256\"]):\n"
              "        @REACHED@\n",
              ("AC3AChangedMilestoneIsReportedNeverRefreshed::"
               "test_changed_milestone_an_activation_does_not_refresh_it_and_its_receipt_warns",
               "AC3AChangedMilestoneIsReportedNeverRefreshed::"
               "test_changed_milestone_reconcile_does_not_refresh_it_and_its_report_names_it"),
              "the companion, record and rows are as they were"),
        "c": ("someone gives the milestone its project's scope instead of the working file's",
              "lib/project_milestones.py",
              "    scope = record.get(\"extraction_scope\")\n",
              "    @REACHED@\n"
              "    scope = index[project].get(\"extraction_scope\")\n",
              ("AC4NarrowerMaterialStaysNarrow::test_audience_the_milestone_carries_the_working_files_scope_never_the_projects",),
              "the milestone carries the working file's audience, on all four surfaces"),
        # (d) is invented (the spec names no code): after an activation files its inbox, the milestone gesture runs on
        # every governed working file of the agent's project, labelled with the activation's run uid. Two variants:
        # (d1) on every activation, the filing one included, so AC5 goes red at its premise; (d2) only on activations
        # that refreshed something, so the filing one keeps no version and AC5 goes red at its three-round counter.
        "d1": ("someone keeps a version of every working file on every activation",
               "lib/project_inbox.py",
               "    receipt = _file_drops(studio, agent, run_uid, synced=synced)\n"
               "    project = _project_home(studio, agent)\n",
               "    receipt = _file_drops(studio, agent, run_uid, synced=synced)\n"
               "    project = _project_home(studio, agent)\n"
               "    for sidecar in sorted(project.rglob(\"*.tropo.md\")) if project is not None else ():\n"
               "        if not _front(sidecar).get(\"version_role\"):\n"
               "            @REACHED@\n"
               "            _tool(\"tropo-project\").main([\"--studio\", str(studio), \"--as\", agent, \"milestone\",\n"
               "                                         _front(sidecar)[\"uid\"], \"--name\", f\"activation {run_uid}\"])\n",
               ("AC5NothingIsVersionedAutomatically::"
                "test_no_automatic_version_three_edits_and_activations_add_no_file_record_or_row",),
               "premise: without the gesture no milestone exists"),
        "d2": ("someone keeps a version of every working file on every activation that refreshed one",
               "lib/project_inbox.py",
               "    receipt = _file_drops(studio, agent, run_uid, synced=synced)\n"
               "    project = _project_home(studio, agent)\n",
               "    receipt = _file_drops(studio, agent, run_uid, synced=synced)\n"
               "    project = _project_home(studio, agent)\n"
               "    for sidecar in (sorted(project.rglob(\"*.tropo.md\"))\n"
               "                    if project is not None and \"refreshed 0\" not in (receipt or \"\") else ()):\n"
               "        if not _front(sidecar).get(\"version_role\"):\n"
               "            @REACHED@\n"
               "            _tool(\"tropo-project\").main([\"--studio\", str(studio), \"--as\", agent, \"milestone\",\n"
               "                                         _front(sidecar)[\"uid\"], \"--name\", f\"activation {run_uid}\"])\n",
               ("AC5NothingIsVersionedAutomatically::"
                "test_no_automatic_version_three_edits_and_activations_add_no_file_record_or_row",),
               "round 1: a version was kept without the gesture"),
        # (e) Not the two-CLI test: the verb holds the index write lock for the whole call, so two real CLIs take turns
        # and the second meets the name at its pre-check, never at the create. Only the race test, whose second child
        # runs without the lock, reaches the create with the name already taken.
        "e": ("someone places the final file with an ordinary rename, which overwrites",
              "lib/project_milestones.py",
              "        os.link(staged, target)\n",
              "        @REACHED@\n"
              "        os.rename(staged, target)\n",
              ("AC11SimultaneousMilestonesNeverOverwrite::"
               "test_concurrent_a_second_run_past_the_check_when_the_first_takes_the_name_never_overwrites",),
              "Tuples differ: (1, 1) != (2, 0)"),
        # (f) Two variants of the same AC10 test, each named by the sub-case (placement) where it goes red: (f1) any
        # same-name file resumed, caught by the first, another deck; (f2) a same-name file resumed on the journaled digest
        # alone, its same-file (staging link) evidence not checked, which only the byte-identical copy catches.
        "f1": ("someone resumes any same-name file without the journal's evidence that this operation placed it",
               "lib/project_milestones.py",
               "        if placed and not _installed_by(target, staged, operation[\"source_sha256\"]):\n"
               "            raise taken(target)\n",
               "        if placed and not _installed_by(target, staged, operation[\"source_sha256\"]):\n"
               "            @REACHED@\n",
               ("AC10AnInterruptedMilestoneFinishesOrLeavesNothing::"
                "test_fault_a_same_name_file_placed_by_hand_while_the_journal_is_open_is_never_adopted",),
               "0 != 1 : another deck: "),
        "f2": ("someone resumes a same-name file on the journaled digest alone, without the staging link's evidence",
               "lib/project_milestones.py",
               "    if not any(os.path.samestat(placed, os.lstat(path)) for path in staged):\n"
               "        return False\n",
               "    if not any(os.path.samestat(placed, os.lstat(path)) for path in staged):\n"
               "        @REACHED@\n",
               ("AC10AnInterruptedMilestoneFinishesOrLeavesNothing::"
                "test_fault_a_same_name_file_placed_by_hand_while_the_journal_is_open_is_never_adopted",),
               "0 != 1 : a byte-identical copy: "),
    }

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="milestone-ac8-")).resolve()
        cls.studio = cls.tmp / "studio"
        tools = cls.studio / "vault" / "tools"
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc"))
        scripts = TOOLS.parents[1] / ".tropo" / "scripts"  # tropo-validate.py, loaded by the two-reader fixture, imports from here
        if scripts.is_dir():
            shutil.copytree(scripts, cls.studio / ".tropo" / "scripts", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        # the walker's reconcile mints its journal's event uids from the tools' own Studio identity, not the fixture's
        identity = TOOLS.parents[1] / ".tropo" / "studio-identity.md"
        if identity.is_file():
            shutil.copy2(identity, cls.studio / ".tropo" / identity.name)
        for name in (*cls.TEST_FILES, cls.MODULE):
            (tools / "tests" / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(TOOLS / "tests" / name, tools / "tests" / name)
        cls.log = cls.studio / "mutants-reached.log"
        names = sorted({name for entry in cls.MUTATIONS.values() for name in entry[4]})
        baseline = cls.run_named(cls, names, "baseline")
        if baseline.returncode != 0 or baseline.outcomes != {name: () for name in names}:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise AssertionError("the UNMUTATED copy is not green on the named tests, so no mutation result would mean "
                                 f"anything: {baseline.outcomes}\n{baseline.stdout[-1500:]}")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_named(self, names, label):
        """The named tests of the throwaway copy, in their own pytest: its exit code, output, last line, and each
        test's outcome from its junit report, as {Class::test: ((failure or error or skipped, message), ...)}."""
        report = self.tmp / f"{label}.xml"
        module = self.studio / "vault" / "tools" / "tests" / self.MODULE
        proc = subprocess.run([sys.executable, "-B", "-m", "pytest", *(f"{module}::{name}" for name in names), "-q",
                               "-p", "no:cacheprovider", "--no-header", "-rf", f"--junitxml={report}"],
                              cwd=self.studio, capture_output=True, text=True, env=_clean_env(), timeout=900)
        outcomes = {}
        if report.is_file():
            for case in ElementTree.parse(report).iter("testcase"):
                name = f"{case.get('classname', '').rsplit('.', 1)[-1]}::{case.get('name')}"
                outcomes[name] = tuple((child.tag, child.get("message") or "") for child in case
                                       if child.tag in ("failure", "error", "skipped"))
        lines = proc.stdout.strip().splitlines()
        return SimpleNamespace(returncode=proc.returncode, stdout=proc.stdout + proc.stderr,
                               summary=lines[-1] if lines else "", outcomes=outcomes)

    def reached_line(self, key):
        return f"with open({str(self.log)!r}, 'a', encoding='utf-8') as _reached: _reached.write({key + chr(10)!r})"

    def reached(self, key):
        return self.log.read_text(encoding="utf-8").splitlines().count(key) if self.log.is_file() else 0

    def check_mutation(self, key):
        slip, rel, old, new, names, where = self.MUTATIONS[key]
        target = self.studio / "vault" / "tools" / rel
        original = target.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        text = original.decode("utf-8")
        self.assertEqual(1, text.count(old), f"({key}) the mutation anchor drifted in {rel}: {old.strip()[:80]!r}")
        before = self.reached(key)
        target.write_bytes(text.replace(old, new.replace(REACHED, self.reached_line(key))).encode("utf-8"))
        try:
            mutated = self.run_named(names, f"{key}-mutated")
        finally:
            target.write_bytes(original)
        self.assertEqual(original, target.read_bytes(), f"({key}) the copy was not restored byte for byte")
        self.assertEqual(digest, hashlib.sha256(target.read_bytes()).hexdigest(), f"({key}) the restored copy's sha256")

        # the mutant ran: a mutant that was never reached proves nothing
        hits = self.reached(key) - before
        self.assertGreater(hits, 0, f"({key}) {slip}: the mutated code never ran:\n{mutated.stdout[-1500:]}")
        # red, in every named test, by assertion only
        self.assertEqual(1, mutated.returncode, f"({key}) {slip}: the named tests stayed green:\n{mutated.stdout[-1500:]}")
        self.assertIn("failed", mutated.summary, f"({key}) {slip}: no failure reported: {mutated.summary}")
        self.assertNotIn("error", mutated.summary, f"({key}) {slip}: it died by ERROR, which counts as missed: {mutated.summary}")
        self.assertEqual(set(names), set(mutated.outcomes), f"({key}) the run was not the named tests: {mutated.outcomes}")
        for name in names:
            kinds = mutated.outcomes[name]
            self.assertEqual(["failure"], [kind for kind, _message in kinds], f"({key}) {slip}: {name} did not fail: {kinds}")
            self.assertTrue(kinds[0][1].startswith("AssertionError"),
                            f"({key}) {slip}: {name} failed by {kinds[0][1][:300]!r}, not by an assertion")
            self.assertIn(where, kinds[0][1], f"({key}) {slip}: {name} went red elsewhere than at {where!r}: "
                                              f"{kinds[0][1][:300]!r} ... {kinds[0][1][-300:]!r}")

        # green again on the restored copy, and the restored code writes no line
        restored = self.run_named(names, f"{key}-restored")
        self.assertEqual(0, restored.returncode, f"({key}) {slip}: still red after the restore:\n{restored.stdout[-1500:]}")
        self.assertEqual({name: () for name in names}, restored.outcomes, f"({key}) the restored run: {restored.summary}")
        self.assertEqual(hits, self.reached(key) - before, f"({key}) the restored code still writes the line")
        for name in names:  # the evidence, under -rP: the failure's first line and the test's own words at its end
            lines = mutated.outcomes[name][0][1].strip().splitlines()
            print(f"({key}) reached {hits}; red at {where!r}; {name}: {lines[0][:240]}"
                  + (f" ... {lines[-1][-240:]}" if len(lines) > 1 else ""))
        print(f"({key}) mutated: {mutated.summary}; restored: {restored.summary}; restored sha256 {digest}")

    def test_mutation_a_bytes_re_encoded_on_the_copy_ac1_goes_red(self):
        self.check_mutation("a")

    def test_mutation_b_writer_refreshes_a_milestone_like_any_file_ac3_goes_red(self):
        self.check_mutation("b")

    def test_mutation_c_project_scope_instead_of_the_sources_ac4_goes_red(self):
        self.check_mutation("c")

    def test_mutation_d_a_version_kept_on_every_activation_ac5_goes_red(self):
        self.check_mutation("d1")  # at the premise
        self.check_mutation("d2")  # at the three-round counter

    def test_mutation_e_final_name_by_an_ordinary_rename_ac11_goes_red(self):
        self.check_mutation("e")

    def test_mutation_f_same_name_file_resumed_without_the_journal_ac10_goes_red(self):
        self.check_mutation("f1")  # at another deck
        self.check_mutation("f2")  # at the byte-identical copy


if __name__ == "__main__":
    unittest.main()
