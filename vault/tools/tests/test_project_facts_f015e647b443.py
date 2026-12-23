"""The golden source, Part A (Argus f015e647b443; Talos T137's brief): a project's facts list, `observe`, and the
visibility boundary around what an observation stores.

Every case runs in the decision-list fixture's scratch Studio (this tree's tools copied in and committed), files its
sources through the real `bring`, and reads them through the real `tropo-evidence.py`. A case that needs code this
build adds fails BY ASSERTION when the code is absent (`_module`).

Run from vault/tools:
    env -u PYTHONPATH python3 -B -m pytest -q -p no:cacheprovider tests/test_project_facts_f015e647b443.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import list_rows  # noqa: E402
import test_project_decision_list_f0152774be54 as dl  # noqa: E402
import test_xlsx_cells_f015a2ba031c as xc  # noqa: E402

PROJECT, ACTOR, ACTOR_UID = dl.PROJECT, dl.ACTOR, dl.ACTOR_UID
#: A planted quotation: it may be found in the source, its pair and the facts data file, and nowhere else.
QUOTE = "The kestrel count for March was £4,312.50 (provisional, north wing only)."
CLAIM = "£4,312.50 (provisional, north wing only)"
SECOND = "The south wing was not counted; the barn owls were -3 on February."
NOTE = "# Survey note\n\n" + QUOTE + "\n" + SECOND + "\n"     # the quote is line 3, the second line is line 4
UNSAFE_WORDS = dl.UNSAFE_WORDS
GENERIC_WORDS = ("it is read and written only with `python3 vault/tools/tropo-project.py facts <project>`. "
                 "Nothing was written.")


class _Facts(dl._Step3):

    def pf(self):
        return self._module("lib.project_facts")

    def listed(self):
        return self.s.front(PROJECT).get("facts_list")

    def data(self):
        return self.s.data_path(str(self.listed()))

    def observe(self, source, first, last, claim, *extra, actor=ACTOR):
        return self.s.project("facts", PROJECT, "observe", "--source", source, "--first", str(first), "--last",
                              str(last), "--claim", claim, *extra, "--json", actor=actor)

    def observed(self, *args, **kw) -> dict:
        proc = self.ok(self.observe(*args, **kw))
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def note(self, name="survey.md", body=NOTE):
        return self.file(name, body)

    @contextlib.contextmanager
    def as_restricted(self):
        from lib.viewer_projection import ViewerProjection
        built = self.projection()
        with mock.patch.object(ViewerProjection, "from_repo_root", side_effect=lambda *a, **k: built):
            yield

    def call(self, source, first, last, claim, *, actor=ACTOR_UID, viewer=ACTOR_UID, **kw):
        return self.pf().observe(self.root, PROJECT, source=source, first=first, last=last, claim=claim, actor=actor,
                                 viewer=viewer, **kw)

    def refused(self, proc, *words):
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        for word in words:
            self.assertIn(word, proc.stdout + proc.stderr)
        self.assertNotIn(QUOTE, proc.stdout + proc.stderr)
        self.assertNotIn(CLAIM, proc.stdout + proc.stderr)

    def rows(self):
        return list_rows.read_rows(self.data(), facts=True) if self.listed() else []

    def workbook(self):
        """The decision fixture's figures workbook, filed by `bring`; its extracted line 4 is ACTUALS_3."""
        source = self.root / "notes" / "sheet.xlsx"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(xc.figures_book())
        self.ok(self.s.project("bring", PROJECT, "--named", "notes/sheet.xlsx"))
        companion = self.root / "projects/spring workshop/01-inbox/.tropo-studio/sheet.xlsx.tropo.md"
        return str(dl._front(companion)["uid"])

    def retranscribe(self, uid):
        """The extraction changes and the original's bytes do not."""
        module = xc.xt()
        record = module.cache_read(self.root, uid)
        text = record["text"].replace("1800000", "1700000")
        module.cache_write(self.root, uid, {**record, "text": text, "chars": len(text)})

    def workbook_changed_elsewhere(self, uid):
        """The workbook's Cost figure (line 3 of its text) changes in the ORIGINAL and the Studio's own extractor reads it
        again, so the record is one the real reader would write; line 4, the one observed, reads exactly as before."""
        module = xc.xt()
        original = self.root / self.entry(uid)["original_path"]
        original.write_bytes(xc.book([
            ("Actuals", xc.sheet(xc.row(1, xc.c("A1", 0, t="s"), xc.c("B1", 8100000)),
                                 xc.row(2, xc.c("A2", 1, t="s"), xc.c("B2", 6200000)),
                                 xc.row(3, xc.c("A3", 3, t="s"), xc.c("B3", 1800000, f="B1-B2")))),
            ("Plan", xc.sheet(xc.row(1, xc.c("A1", 2, t="s"), xc.c("B1", 9400000))))],
            strings=["Revenue", "Cost", "Plan revenue", "Margin"]))
        done = module.extract_and_cache(self.root, uid, original, "talos", force=True, replace_legacy=True)
        self.assertIn(done[0], ("extracted", "replaced"), done)
        self.assertIn(xc.ACTUALS_3, module.cache_read(self.root, uid)["text"])

    @contextlib.contextmanager
    def hidden_from(self, who, uid):
        """The Studio's own projection, except that `who` alone may not see `uid`."""
        from lib.viewer_projection import ViewerProjection
        real = ViewerProjection.filter_visible_uids

        def filtered(projection, candidates, viewer):
            result = real(projection, candidates, viewer)
            if not result.ok or str(getattr(viewer, "principal_uid", viewer)) != who:
                return result
            return type(result).success(tuple(u for u in result.value if u != uid))
        with mock.patch.object(ViewerProjection, "filter_visible_uids", filtered):
            yield

    def holding(self, text):
        """Every file of the Studio (its tools and git store aside) whose bytes hold `text`, as written or as JSON
        writes it (a list file escapes `£`)."""
        found, needles = set(), {text.encode("utf-8"), json.dumps(text)[1:-1].encode("utf-8")}
        for path in self.root.rglob("*"):
            rel = path.relative_to(self.root).as_posix()
            if rel.startswith((".git/", "vault/tools/")) or not path.is_file():
                continue
            try:
                data = path.read_bytes()
                if any(needle in data for needle in needles):
                    found.add(rel)
            except OSError:
                continue
        return found


class ListKindAndCreation(_Facts):

    def test_two_first_calls_make_one_list_named_by_a_separate_field(self):
        pf = self.pf()
        first = pf.ensure_facts_list(self.root, PROJECT, author=ACTOR, viewer=ACTOR_UID)
        again = pf.ensure_facts_list(self.root, PROJECT, author=ACTOR, viewer=ACTOR_UID)
        self.assertEqual((first[1], again[1]), (True, False))
        self.assertEqual(first[0], again[0])
        self.assertEqual(self.listed(), first[0])
        self.assertIsNone(self.s.front(PROJECT).get("decision_list"), "the facts list took the decisions field")
        header = self.s.front(first[0])
        self.assertEqual(header.get("list_kind"), "facts")
        self.assertEqual(header.get("member_of"), [PROJECT])
        self.assertIn("claim", header.get("list_custom_fields"))
        self.assertFalse(header.get("list_statuses"), "a facts list has no generic statuses")
        self.assertEqual(self.data().read_bytes(), b"")

    def test_two_first_observations_racing_make_one_list(self):
        from lib import index_surfaces
        source = self.note()
        argv = [sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio", str(self.root), "--as", ACTOR,
                "facts", PROJECT, "observe", "--source", source, "--first", "3", "--last", "3", "--json", "--claim"]
        # Both look, find no list and wait for the index lock; the second to get it must look again.
        with index_surfaces.index_write_lock(self.root):
            procs = [subprocess.Popen(argv + [claim], cwd=self.root, env=self.s.env(), stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) for claim in (CLAIM, "March")]
            time.sleep(10)
        outs = [p.communicate(timeout=300) for p in procs]
        for proc, (out, err) in zip(procs, outs):
            self.assertEqual(proc.returncode, 0, out + err)
        lists = {json.loads(out.strip().splitlines()[-1])["facts_list"] for out, _ in outs}
        self.assertEqual(lists, {self.listed()})
        found = [p for p in (self.root / "vault/files").glob("*.md") if "list_kind: facts" in p.read_text()]
        self.assertEqual(len(found), 1, found)
        self.assertEqual(len(self.rows()), 2)

    def test_a_kill_before_the_birth_leaves_nothing_and_after_it_leaves_an_empty_named_list(self):
        pf = self.pf()
        source = self.note()
        from lib import project_inbox
        real = project_inbox._tool

        def tool(name):
            module = real(name)
            if name == "tropo-rebuild-index":
                return mock.Mock(freshen_many=mock.Mock(side_effect=KeyboardInterrupt))
            return module
        with mock.patch.object(pf, "_tool", tool), self.assertRaises(KeyboardInterrupt):
            self.call(source, 3, 3, CLAIM)
        self.assertIsNone(self.listed(), "a birth killed before its transaction named a list")
        self.assertEqual(self.s.decision_lists_of(PROJECT), [])
        with mock.patch.object(pf, "create_data_file", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.call(source, 3, 3, CLAIM)
        listed = self.listed()
        self.assertTrue(listed, "the wrapper and the field are one transaction")
        self.assertFalse(self.s.data_path(listed).exists())
        result = self.call(source, 3, 3, CLAIM)
        self.assertEqual(result["facts_list"], listed, "a retry did not find the same list")
        self.assertEqual([r["obs_id"] for r in self.rows()], ["o1"])


class Observe(_Facts):

    def test_a_markdown_observation_keeps_the_exact_span_and_prints_no_quote(self):
        source = self.note()
        proc = self.ok(self.observe(source, 3, 4, CLAIM, "--source-date", "2026-03-31",
                                    "--source-date-basis", "stated"))
        self.assertNotIn(QUOTE, proc.stdout + proc.stderr)
        self.assertNotIn(CLAIM, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual((out["observation"], out["first_line"], out["last_line"]), ("o1", 3, 4))
        row = self.rows()[0]
        cite = self.reader_cite(source, 3, 4)
        self.assertEqual(row["span_text"], QUOTE + "\n" + SECOND)
        self.assertEqual(row["claim"], CLAIM)
        self.assertEqual((row["row_type"], row["source_uid"], row["source_kind"]), ("observation", source,
                                                                                    "imported-text"))
        self.assertEqual((row["slice_sha256"], row["source_hash"]), (cite["slice_sha256"], cite["source_hash"]))
        self.assertIsNone(row["extraction_hash"])
        self.assertEqual((row["source_date"], row["source_date_basis"]), ("2026-03-31", "stated"))
        self.assertEqual(row["reader"], ACTOR_UID)
        self.assertRegex(row["observed_at"], dl.STAMP)
        self.assertTrue(row["request_id"])

    def test_the_plain_success_line_prints_no_quote_and_no_claim(self):
        """Every other case asks for --json; a person reads the plain line."""
        source = self.note()
        args = ("facts", PROJECT, "observe", "--source", source, "--first", "3", "--last", "3", "--claim", CLAIM)
        first = self.ok(self.s.project(*args, actor=ACTOR))
        again = self.ok(self.s.project(*args, actor=ACTOR))
        for proc, word in ((first, "observed o1"), (again, "already observed o1")):
            self.assertIn(word, proc.stdout)
            self.assertNotIn(QUOTE, proc.stdout + proc.stderr)
            self.assertNotIn(CLAIM, proc.stdout + proc.stderr)
            self.assertNotIn("kestrel", proc.stdout + proc.stderr)

    def test_an_unknown_date_stays_unknown_and_a_basis_needs_a_date(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM)
        self.assertEqual((self.rows()[0]["source_date"], self.rows()[0]["source_date_basis"]), (None, "unknown"))
        before = self.written()
        self.refused(self.observe(source, 4, 4, "-3", "--source-date-basis", "stated"), "Nothing was written")
        self.assertEqual(self.written(), before)

    def test_a_workbook_row_is_a_transcription_with_its_extraction_hash(self):
        uid = self.workbook()
        self.observed(uid, 4, 4, "B3=1800000")
        row = self.rows()[0]
        self.assertEqual(row["source_kind"], "extracted-text")
        self.assertEqual(row["span_text"], xc.ACTUALS_3)
        self.assertTrue(row["extraction_hash"])
        view = self.pf().readable_observations(self.root, ACTOR_UID, PROJECT)["rows"][0]
        self.assertEqual(view["status"], "current")
        self.assertIn("transcription", view["text_is"])

    def test_two_claims_on_one_line_are_two_observations(self):
        source = self.note()
        a = self.observed(source, 3, 3, CLAIM)
        b = self.observed(source, 3, 3, "March")
        self.assertNotEqual(a["observation"], b["observation"])
        self.assertEqual([r["claim"] for r in self.rows()], [CLAIM, "March"])

    def test_a_claim_not_in_the_span_exactly_is_refused(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM)
        before = self.written()
        for claim in ("£4312.50 (provisional, north wing only)", "£4,312.50 (provisional)", "the barn owls were -3"):
            self.refused(self.observe(source, 3, 3, claim), "is not in lines 3-3", "Nothing was written")
        self.assertEqual(self.written(), before)
        self.observed(source, 3, 3, "4,312.50")   # a part of the line, exact, is recoverable

    def test_a_span_past_65_lines_is_refused(self):
        source = self.note("long.md", "".join(f"Line {n} of the tally.\n" for n in range(1, 81)))
        before = self.written()
        self.refused(self.observe(source, 2, 67, "Line 2 of"), "66 lines", "at most 65", "Nothing was written")
        self.assertEqual(self.written(), before)
        self.observed(source, 2, 66, "Line 2 of")

    def test_a_figure_past_character_1400_is_refused_naming_the_line(self):
        wide = "x" * 1450 + " total 9,876 kestrels"
        exact = "y" * (1400 - len(" total 5,432")) + " total 5,432"
        source = self.note("wide.md", "# Wide\n\n" + wide + "\n" + exact + "\n")
        before = self.written()
        self.refused(self.observe(source, 3, 3, "9,876"), "line 3", "1,400", "Nothing was written")
        self.refused(self.observe(source, 3, 4, "5,432"), "line 3", "Nothing was written")
        self.assertEqual(self.written(), before)
        self.observed(source, 4, 4, "5,432")   # a line of exactly 1,400 characters is whole

    def test_an_unknown_and_a_missing_source_are_refused(self):
        gone = self.note("gone.md", NOTE)
        (self.root / self.entry(gone)["original_path"]).unlink()
        before = self.written()
        self.refused(self.observe("ffff00000000", 1, 1, "x"), "is unavailable to this caller", "Nothing was written")
        self.refused(self.observe(gone, 3, 3, CLAIM), "Nothing was written")
        self.assertEqual(self.written(), before)

    def test_a_record_not_filed_in_this_project_is_refused(self):
        loose = self.plain("aaaa0000c0d1", "ship", body=NOTE)
        elsewhere = self.file("elsewhere.md", NOTE + "Filed in the sibling.\n", project=dl.SIBLING)
        before = self.written()
        for uid in (loose, elsewhere):
            self.refused(self.observe(uid, 9, 9, CLAIM), "is not a source filed in project", "Nothing was written")
        self.assertEqual(self.written(), before)

    def test_old_rows_are_byte_for_byte_unchanged_by_a_later_write(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM)
        first = self.data().read_bytes()
        self.observed(source, 4, 4, "-3")
        self.assertTrue(self.data().read_bytes().startswith(first))
        self.assertEqual(len(self.rows()), 2)


class RetryAndRaces(_Facts):

    def test_the_same_request_id_returns_the_same_ids_and_writes_nothing(self):
        source = self.note()
        a = self.observed(source, 3, 3, CLAIM, "--request-id", "intake-1")
        stored = self.data().read_bytes()
        b = self.observed(source, 3, 3, CLAIM, "--request-id", "intake-1")
        self.assertEqual((a["observation"], b["observation"]), ("o1", "o1"))
        self.assertEqual(b["outcome"], "already observed")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_the_same_request_id_with_changed_content_is_refused(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM, "--request-id", "intake-1")
        stored = self.data().read_bytes()
        self.refused(self.observe(source, 4, 4, "-3", "--request-id", "intake-1"), "intake-1", "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_the_same_request_id_with_another_claim_on_the_same_line_is_refused(self):
        """The support is identical (one line, one version), so only the comparison of what was ASKED can refuse it:
        the guard Argus's 4376 fix added (the support) would let this through, and each hides the other."""
        source = self.note()
        self.observed(source, 3, 3, CLAIM, "--request-id", "intake-1")
        stored = self.data().read_bytes()
        self.refused(self.observe(source, 3, 3, "March", "--request-id", "intake-1"), "intake-1",
                     "other lines, claim, date or metric", "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_with_no_request_id_a_retry_is_idempotent(self):
        source = self.note()
        a = self.observed(source, 3, 3, CLAIM)
        b = self.observed(source, 3, 3, CLAIM)
        self.assertEqual(a["observation"], b["observation"])
        self.assertEqual(len(self.rows()), 1)

    def test_the_same_line_observed_again_after_the_source_changed_elsewhere_is_a_fresh_observation(self):
        """Argus 4376: the old observation is historical now. Its line reads as before, but its support is another
        version of the source; the retry must not hand the historical id back as 'already observed'."""
        source = self.note()
        first = self.observed(source, 3, 3, CLAIM)
        original = self.root / self.entry(source)["original_path"]
        original.write_text(NOTE.replace("barn owls were -3", "barn owls were -4"))   # line 4 only; line 3 unchanged
        again = self.observed(source, 3, 3, CLAIM)
        self.assertEqual((first["observation"], first["outcome"]), ("o1", "observed"))
        self.assertEqual((again["observation"], again["outcome"]), ("o2", "observed"))
        self.assertNotEqual(first["request_id"], again["request_id"])
        shown = {r["obs_id"]: r["status"] for r in self.pf().readable_observations(self.root, ACTOR_UID, PROJECT)["rows"]}
        self.assertEqual(shown, {"o1": "historical", "o2": "current"})
        self.assertEqual(self.observed(source, 3, 3, CLAIM)["observation"], "o2", "and a retry of THAT is idempotent")

    def test_an_explicit_request_id_reused_after_the_support_changed_is_refused(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM, "--request-id", "intake-1")
        original = self.root / self.entry(source)["original_path"]
        original.write_text(NOTE.replace("barn owls were -3", "barn owls were -4"))
        stored = self.data().read_bytes()
        self.refused(self.observe(source, 3, 3, CLAIM, "--request-id", "intake-1"), "intake-1", "another version",
                     "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_a_workbook_changed_elsewhere_also_gives_a_fresh_observation(self):
        uid = self.workbook()
        first = self.observed(uid, 4, 4, "B3=1800000")
        self.workbook_changed_elsewhere(uid)
        again = self.observed(uid, 4, 4, "B3=1800000")
        self.assertEqual((first["observation"], again["observation"], again["outcome"]), ("o1", "o2", "observed"))
        shown = {r["obs_id"]: r["status"] for r in self.pf().readable_observations(self.root, ACTOR_UID, PROJECT)["rows"]}
        self.assertEqual(shown, {"o1": "historical", "o2": "current"})
        stored = self.data().read_bytes()
        self.refused(self.observe(uid, 4, 4, "B3=1800000", "--request-id", first["request_id"]), "another version",
                     "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_an_explicit_id_recorded_against_another_extraction_is_refused_even_when_the_original_matches(self):
        """In a consistent Studio an extraction cannot change while its original and its lines stay the same (the reader
        refuses a record that is not what the cell reader reads), so the comparison is a guard, and it is tested by
        making the stored row say it was observed against an earlier extraction."""
        uid = self.workbook()
        first = self.observed(uid, 4, 4, "B3=1800000")
        rows = self.rows()
        rows[0]["extraction_hash"] = "e" * 64
        list_rows.write_rows(self.data(), rows)
        stored = self.data().read_bytes()
        self.refused(self.observe(uid, 4, 4, "B3=1800000", "--request-id", first["request_id"]), "another version",
                     "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_two_writers_racing_on_one_line_both_land(self):
        from lib import lock_transaction
        source = self.note()
        listed, _ = self.pf().ensure_facts_list(self.root, PROJECT, author=ACTOR, viewer=ACTOR_UID)
        lock = self.root / ".tropo-studio/lock-transactions" / f"list-{listed}.lock"
        argv = [sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio", str(self.root), "--as", ACTOR,
                "facts", PROJECT, "observe", "--source", source, "--first", "3", "--last", "3", "--json", "--claim"]
        # Both plan while the list's lock is held, so each planned from the same rows; under it each must re-read.
        with lock_transaction.exclusive_workspace_lock(timeout_s=5, path=lock):
            procs = [subprocess.Popen(argv + [claim], cwd=self.root, env=self.s.env(), stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) for claim in (CLAIM, "March")]
            time.sleep(8)
        outs = [p.communicate(timeout=300) for p in procs]
        for proc, (out, err) in zip(procs, outs):
            self.assertEqual(proc.returncode, 0, out + err)
        ids = sorted(json.loads(out.strip().splitlines()[-1])["observation"] for out, _ in outs)
        self.assertEqual(ids, ["o1", "o2"])
        self.assertEqual(sorted(r["claim"] for r in self.rows()), sorted([CLAIM, "March"]))

    def _changing(self, change):
        """The list's lock, taken only after `change` has run: what changes between the read and the write."""
        pf = self.pf()
        real = pf._list_lock

        @contextlib.contextmanager
        def lock(root, data_path):
            change()
            with real(root, data_path):
                yield
        return mock.patch.object(pf, "_list_lock", lock)

    def test_the_extraction_hash_is_asked_again_under_the_lock(self):
        """In a consistent Studio the reader refuses a doctored extraction itself, so the comparison under the lock is
        reached only by a reader that answers with another extraction: stand one in for the second `cite`."""
        uid = self.workbook()
        pf = self.pf()
        real, cites = pf._reader, []

        def reader(root, actor, *args):
            answer = real(root, actor, *args)
            if args and args[0] == "cite":
                cites.append(answer)
                if len(cites) == 2:   # the first is the span's; the second is the one under the list's lock
                    answer = dict(answer, extraction_hash="e" * 64)
            return answer
        with mock.patch.object(pf, "_reader", reader), self.assertRaises(pf.FactsError) as caught:
            self.call(uid, 4, 4, "B3=1800000")
        self.assertEqual(len(cites), 2, "the second cite is the one under the lock")
        self.assertIn("changed", str(caught.exception))
        self.assertEqual(self.rows(), [])

    def test_a_source_changed_between_the_read_and_the_write_is_refused(self):
        source = self.note()
        original = self.root / self.entry(source)["original_path"]
        with self._changing(lambda: original.write_text(NOTE.replace("4,312.50", "4,313.50"))):
            with self.assertRaises(self.pf().FactsError) as caught:
                self.call(source, 3, 3, CLAIM)
        self.assertIn("changed", str(caught.exception))
        self.assertNotIn(QUOTE, str(caught.exception))
        self.assertEqual(self.rows(), [])

    def test_access_narrowed_between_the_read_and_the_write_is_refused(self):
        from lib.viewer_projection import ViewerProjection
        source = self.note()
        real, hidden = ViewerProjection.filter_visible_uids, set()

        def filtered(projection, candidates, viewer):   # after the read, the actor may no longer see the source
            result = real(projection, candidates, viewer)
            if not result.ok or str(getattr(viewer, "principal_uid", viewer)) != ACTOR_UID:
                return result
            return type(result).success(tuple(u for u in result.value if u not in hidden))
        with mock.patch.object(ViewerProjection, "filter_visible_uids", filtered), \
                self._changing(lambda: hidden.add(source)):
            with self.assertRaises(self.pf().FactsError) as caught:
                self.call(source, 3, 3, CLAIM)
        self.assertIn(UNSAFE_WORDS, str(caught.exception))
        self.assertEqual(self.rows(), [])

    def test_only_the_extraction_changed_between_the_read_and_the_write_is_refused(self):
        uid = self.workbook()
        with self._changing(lambda: self.retranscribe(uid)):
            with self.assertRaises(self.pf().FactsError) as caught:
                self.call(uid, 4, 4, "B3=1800000")
        self.assertIn("changed", str(caught.exception))
        self.assertEqual(self.rows(), [])


class ReadingIsGated(_Facts):

    def test_a_changed_source_makes_the_support_historical_and_keeps_its_text(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM)
        original = self.root / self.entry(source)["original_path"]
        original.write_text("# Survey note\n\nThe count was revised.\n" + QUOTE + "\n")
        view = self.pf().readable_observations(self.root, ACTOR_UID, PROJECT)["rows"][0]
        self.assertEqual(view["status"], "historical")
        self.assertEqual((view["first_line"], view["span_text"]), (3, QUOTE), "the old support was redirected")

    def test_only_the_extraction_changed_makes_the_support_historical(self):
        uid = self.workbook()
        self.observed(uid, 4, 4, "B3=1800000")
        self.retranscribe(uid)
        view = self.pf().readable_observations(self.root, ACTOR_UID, PROJECT)["rows"][0]
        self.assertEqual(view["status"], "historical")
        self.assertEqual(view["span_text"], xc.ACTUALS_3)

    def test_an_observation_made_against_an_earlier_extraction_reads_historical(self):
        """The same reason as above, on the read side: the hashes of the stored row, not the reader's refusal, decide."""
        uid = self.workbook()
        self.observed(uid, 4, 4, "B3=1800000")
        rows = self.rows()
        rows[0]["extraction_hash"] = "e" * 64
        list_rows.write_rows(self.data(), rows)
        view = self.pf().readable_observations(self.root, ACTOR_UID, PROJECT)["rows"][0]
        self.assertEqual(view["status"], "historical")
        self.assertEqual(view["span_text"], xc.ACTUALS_3, "its own text is kept")

    def test_a_missing_source_produces_no_current_claim(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM)
        (self.root / self.entry(source)["original_path"]).unlink()
        view = self.pf().readable_observations(self.root, ACTOR_UID, PROJECT)["rows"][0]
        self.assertNotEqual(view.get("status"), "current")

    def test_a_viewer_who_sees_the_project_but_not_one_file_gets_withheld_on_every_output(self):
        source = self.note()
        other = self.note("other.md", "# Other\n\nThe gate is green.\n")
        self.observed(source, 3, 3, CLAIM)
        self.observed(other, 3, 3, "green")
        listed = str(self.listed())
        before = self.holding(QUOTE)
        self.restricted()
        self.scope(PROJECT, "ship")
        self.scope(listed, "ship")
        for uid in (source, other):   # both files and their inbox folder as wide as the project; then one narrowed
            self.scope(uid, "ship")
        for parent in dl._members(self.entry(source).get("member_of")):
            if parent not in (PROJECT, dl.SIBLING):
                self.scope(parent, "ship")
        self.scope(source, "private")
        pf = self.pf()
        with self.as_restricted():
            seen = pf.readable_observations(self.root, self.OUTSIDE, PROJECT)
            inside = pf.readable_observations(self.root, self.INSIDE, PROJECT)
            with self.assertRaises(pf.FactsError) as caught:      # the CLI's path: a new observation of that file
                self.call(source, 4, 4, "-3", actor=self.OUTSIDE, viewer=self.OUTSIDE)
        for result in (seen, inside):   # the project is wider than the file, so nobody is shown it
            self.assertEqual(result["rows"][0], {"obs_id": "o1", "status": "withheld"})
            self.assertEqual(result["rows"][1]["claim"], "green")
            self.assertNotIn(QUOTE, json.dumps(result, ensure_ascii=False))
        for leak in (QUOTE, self.INSIDE, self.OUTSIDE, "Outside", "Survey"):
            self.assertNotIn(leak, str(caught.exception))
        for args in (("show", listed, "--as", ACTOR), ("show", listed, "--json", "--as", ACTOR),
                     ("render", listed, "--as", ACTOR)):
            self.refused(self.s.lst(*args), GENERIC_WORDS)
        self.assertLessEqual(self.holding(QUOTE), before)
        self.assertEqual(self.indexed_rows(listed), 0)

    def test_CONTROL_a_private_source_in_a_private_project_is_read_by_its_insider_only(self):
        self.restricted()
        source = self.document("aaaa0000c0c9", "private", body=NOTE)
        self.scope(PROJECT, "private")
        pf = self.pf()
        with self.as_restricted():
            done = self.call(source, 3, 3, CLAIM, actor=self.INSIDE, viewer=self.INSIDE)
            self.assertEqual(done["observation"], "o1")
            self.assertEqual(pf.readable_observations(self.root, self.INSIDE, PROJECT)["rows"][0]["claim"], CLAIM)
            with self.assertRaises(pf.FactsError) as caught:
                pf.readable_observations(self.root, self.OUTSIDE, PROJECT)
        self.assertIn("is unavailable to this caller", str(caught.exception))

    def test_an_actor_who_cannot_read_the_source_is_refused_neutrally(self):
        """Every known reader of the project may read the source; only the actor, who is no reader the Studio
        lists, may not. The caller (the viewer) may."""
        stranger = "aaaa0000e0e1"
        source = self.note()
        before = self.written()
        with self.hidden_from(stranger, source), self.assertRaises(self.pf().FactsError) as caught:
            self.call(source, 3, 3, CLAIM, actor=stranger, viewer=ACTOR_UID)
        self.assertIn(UNSAFE_WORDS, str(caught.exception))
        for leak in (QUOTE, stranger, ACTOR_UID, "Survey"):
            self.assertNotIn(leak, str(caught.exception))
        self.assertEqual(self.written(), before)

    def test_an_actor_outside_a_private_project_is_refused_naming_nobody(self):
        self.restricted()
        source = self.document("aaaa0000c0c8", "private", body=NOTE)
        self.scope(PROJECT, "private")
        before = self.written()
        with self.as_restricted(), self.assertRaises(self.pf().FactsError) as caught:
            self.call(source, 3, 3, CLAIM, actor=self.OUTSIDE, viewer=self.INSIDE)
        self.assertIn("is unavailable to this caller", str(caught.exception))
        for leak in (QUOTE, self.OUTSIDE, self.INSIDE):
            self.assertNotIn(leak, str(caught.exception))
        self.assertEqual(self.written(), before)

    def indexed_rows(self, listed):
        with contextlib.closing(sqlite3.connect(self.root / "vault/00-index.sqlite")) as db:
            try:
                return db.execute("SELECT count(*) FROM list_rows WHERE list_uid=?", (listed,)).fetchone()[0]
            except sqlite3.OperationalError:
                return 0


class TheProjectsShortName(_Facts):
    """The v1.107 installed trial (Metis 3302): the owner's files were in a folder named like the project, filing the folder
    left a project record for it inside the project, and every command given the short name was then refused."""

    def file_folder(self, folder, project=PROJECT, inside=""):
        """A folder of the owner's own filed whole, as an agent files it: previewed, then confirmed."""
        (self.root / folder / inside).mkdir(parents=True)
        for place, seats in {folder: 90, f"{folder}/{inside}".rstrip("/"): 80}.items():
            (self.root / place / "caterer.md").write_text(f"# Caterer\n\nThe hall seats {seats}.\n", encoding="utf-8")
        shown = self.ok(self.s.project("bring", project, "--inferred", folder)).stdout
        token = next(line.split()[1] for line in shown.splitlines() if line.startswith("token: "))
        self.ok(self.s.project("bring", project, "--confirm", token, folder))

    def inner(self, name) -> list:
        """The project records filing made for a folder of this name: (uid, its path)."""
        from lib.project_inbox import _tool
        rows = _tool("81e168d6").source_index(self.root)
        return [(uid, row["original_path"]) for uid, row in rows.items() if row.get("type") == "project"
                and row.get("mirror_of") and Path(row.get("original_path") or "").name == name]

    def test_a_filed_folder_named_like_the_project_does_not_take_its_name(self):
        name = "spring workshop"
        self.file_folder(name)
        self.assertTrue(self.inner(name), "premise: filing the folder leaves a project record of that name inside")
        for verb, *rest in (("facts", "show", "seats"), ("decisions", "show")):
            with self.subTest(verb):   # the short name gives exactly what the project's uid gives
                named, by_uid = (self.s.project(verb, said, *rest) for said in (name, PROJECT))
                self.assertEqual((named.returncode, named.stdout, named.stderr),
                                 (by_uid.returncode, by_uid.stdout, by_uid.stderr))
                self.assertIn(PROJECT, named.stdout)
                self.assertNotIn("unavailable to this caller", named.stdout + named.stderr)
        self.ok(self.s.project("facts", name, "metric", "--id", "seats", "--question", "How many seats?", "--basis", "the hall",
                               "--unit", "seats"))
        self.assertTrue(self.listed(), "the metric was recorded in another project")

        uid, path = self.inner(name)[0]
        for exact in (uid, path):   # the copy is still found by what names only it
            said = self.s.project("decisions", exact, "show")
            self.assertNotIn("names 2 projects", said.stdout + said.stderr)
            self.assertNotIn(PROJECT, said.stdout + said.stderr, "the copy's own uid or path gave the outer project")

    def test_a_folder_of_that_name_filed_in_another_project_is_asked_about_and_neither_is_picked(self):
        self.file_folder("spring workshop", project=dl.SIBLING)
        (uid, _path), = self.inner("spring workshop")
        done = self.s.project("facts", "spring workshop", "show", "seats")
        self.assertNotEqual(done.returncode, 0)
        for said in ("names 2 projects", PROJECT, uid, "by its uid"):
            self.assertIn(said, done.stderr)
        self.assertNotIn("unavailable", done.stderr)

    def test_two_copies_one_inside_the_other_are_asked_about_for_neither_is_a_projects_home(self):
        """Argus 4527: projects/event/01-inbox/fair and .../fair/fair both answer to `fair`, and the outer one is no project."""
        self.file_folder("fair", inside="fair")
        copies = [uid for uid, _path in self.inner("fair")]
        self.assertEqual(len(copies), 2, "premise: filing leaves a record for each folder")
        for verb in (("facts", "fair", "show", "seats"), ("decisions", "fair", "show")):
            done = self.s.project(*verb)
            self.assertNotEqual(done.returncode, 0)
            for said in ("names 2 projects", *copies, "by its uid"):
                self.assertIn(said, done.stderr)

    def test_a_project_adopted_from_a_folder_keeps_its_name(self):
        """An adopted home carries `mirror_of` itself (f01540e5f66e): it is a project, never somebody's copy."""
        self.file_folder("spring workshop")
        record = self.s.record_path(PROJECT)
        record.write_text(record.read_text(encoding="utf-8").replace("\ntype: project\n", f"\ntype: project\nmirror_of: {PROJECT}\n", 1),
                          encoding="utf-8")
        self.s.freshen([PROJECT])
        done = self.s.project("facts", "spring workshop", "show", "seats")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(PROJECT, done.stdout)

    def test_a_folder_of_another_name_changes_nothing(self):
        self.file_folder("caterer docs")
        self.assertEqual(self.s.project("facts", "spring workshop", "show", "seats").returncode, 0)

    def test_two_real_projects_of_one_name_are_named_and_neither_is_picked(self):
        title = str(self.s.front(PROJECT).get("title"))
        self.s.set_field(dl.SIBLING, "title", title)
        self.s.freshen([dl.SIBLING])
        for verb in (("facts", title, "show", "seats"), ("decisions", title, "show")):
            done = self.s.project(*verb)
            self.assertNotEqual(done.returncode, 0)
            for said in ("names 2 projects", PROJECT, dl.SIBLING, "by its uid"):
                self.assertIn(said, done.stderr, verb)
            self.assertNotIn("unavailable", done.stderr, "a project the caller may see was called unavailable")

    def test_a_hidden_project_of_that_name_is_neither_counted_nor_named(self):
        title = str(self.s.front(PROJECT).get("title"))
        self.s.set_field(dl.SIBLING, "title", title)
        self.s.freshen([dl.SIBLING])
        with self.hidden_from(ACTOR_UID, dl.SIBLING):
            from lib.project_inbox import _tool
            tool, out, err = _tool("tropo-project"), io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = tool.main(["--studio", str(self.root), "--as", ACTOR, "facts", title, "show", "seats"])
        self.assertEqual(code, 0, err.getvalue())
        self.assertNotIn(dl.SIBLING, out.getvalue() + err.getvalue())


class SideDoorsAreShut(_Facts):

    def test_every_generic_list_gesture_is_refused_and_changes_nothing(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM)
        listed = str(self.listed())
        stored = self.data().read_bytes()
        for args in (("set", listed, "o1", "--field", "claim=changed", "--as", ACTOR),
                     ("add", listed, "--text", "a row", "--as", ACTOR), ("drop", listed, "o1", "--as", ACTOR),
                     ("done", listed, "o1", "--as", ACTOR), ("rank", listed, "o1", "--to", "1", "--as", ACTOR),
                     ("show", listed), ("render", listed)):
            self.refused(self.s.lst(*args), GENERIC_WORDS)
        self.assertEqual(self.data().read_bytes(), stored)

    def test_the_rows_index_and_the_generic_reader_take_no_facts_row(self):
        source = self.note()
        self.observed(source, 3, 3, CLAIM)
        listed = str(self.listed())
        self.s.freshen([listed])
        self.assertNotIn(listed, {uid for uid, _o, _d in list_rows.iter_list_wrappers(self.root)})
        self.assertEqual([t for t in list_rows.list_row_tuples(self.root) if t[0] == listed], [])
        self.assertEqual(ReadingIsGated.indexed_rows(self, listed), 0)
        with self.assertRaises(list_rows.ListRowError) as caught:
            list_rows.read_rows(self.data())
        self.assertNotIn(QUOTE, str(caught.exception))

    def test_the_quote_reaches_no_index_event_log_or_board(self):
        source = self.note()
        before = self.holding(QUOTE)
        events = len(self.events())
        self.observed(source, 3, 3, CLAIM)
        self.observed(source, 3, 4, "-3")
        self.s.lst("show", str(self.listed()), "--as", ACTOR)
        self.assertEqual(self.holding(QUOTE) - before, {self.data().relative_to(self.root).as_posix()})
        self.assertEqual(self.holding(CLAIM) - before, {self.data().relative_to(self.root).as_posix()})
        self.assertNotIn(QUOTE, json.dumps(self.events()[events:], ensure_ascii=False))


if __name__ == "__main__":   # run as a script, it runs its cases rather than printing nothing (Metis 3183)
    import unittest
    unittest.main()
