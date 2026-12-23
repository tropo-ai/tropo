#!/usr/bin/env python3
"""v1.107 slice 1 (task f015a2ba031c): `.rtf` is read, Spotlight's escapes are decoded, and a file no
reader on this machine could read says it was not read instead of saying it is empty.

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_extract_text_rtf_f015a2ba031c.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


xt = _load("tropo_extract_text_rtf_test", TOOLS / "tropo-extract-text.py")

#: What `mdimport -t -d3` printed for a real RTF on macOS (read on 21 Dec 2026): a quote is `\"`, a backslash
#: `\\`, a tab `\t`, a newline `\n`, every character past ASCII `\Uxxxx` (an emoji as two halves).
SPOTLIGHT_OUTPUT = r'''{
    kMDItemContentType = "public.rtf";
    kMDItemTextContent = "Plain \"quoted\"; semi; and back\\slash. Tab:\t|after. Curly \U201chi\U201d dash \U2014 euro \U20ac emoji \Ud83d\Ude00 end of line one.\nLine two e-acute caf\U00e9.\n";
    kMDItemTitle = "t3";
}'''
DECODED = ('Plain "quoted"; semi; and back\\slash. Tab:\t|after. Curly \u201chi\u201d dash \u2014 euro \u20ac '
           'emoji \U0001F600 end of line one.\nLine two e-acute caf\u00e9.\n')

#: A real RTF as the Spotlight output above was made from it.
RTF_BYTES = ("{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Helvetica;}}\\f0 "
             "Plain \"quoted\"; semi; and back\\\\slash. Tab:\\tab|after. Curly \\'93hi\\'94 dash \\'97 euro \\u8364? "
             "emoji \\u-10179?\\u-8704? end of line one.\\par Line two e-acute caf\\'e9.\\par}")


def _docx(path: Path, text: str) -> None:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")


class SpotlightTextIsDecoded(unittest.TestCase):
    def test_every_escape_spotlight_prints_comes_back_as_the_character(self):
        self.assertEqual(xt._spotlight_text(SPOTLIGHT_OUTPUT), DECODED)

    def test_a_quote_then_a_semicolon_does_not_end_the_text(self):
        """The old pattern stopped at the first quote followed by a semicolon, so `"quoted";` cut the text there."""
        text = xt._spotlight_text(SPOTLIGHT_OUTPUT)
        self.assertIn("semi; and back", text)
        self.assertIn("caf\u00e9", text)

    def test_an_escaped_backslash_then_n_is_a_backslash_and_an_n_not_a_newline(self):
        out = 'kMDItemTextContent = "path C:\\\\new and a\\nreal break";\n'
        self.assertEqual(xt._spotlight_text(out), "path C:\\new and a\nreal break")

    def test_no_text_content_line_means_not_read_never_an_empty_text(self):
        """Real Spotlight prints `kMDItemTextContent = "";` for a file with no text, and prints NO such line when it
        could not import the file (reader round 2, Argus 4298): the two must not look alike."""
        self.assertIsNone(xt._spotlight_text('{ kMDItemContentType = "public.rtf"; }'))
        self.assertIsNone(xt._spotlight_text("Nothing returned by server for /x/y.rtf\n"))
        self.assertIsNone(xt._spotlight_text('kMDItemTextContent = "cut off before the closing quote'))

    def test_an_empty_quoted_value_is_a_real_empty(self):
        self.assertEqual(xt._spotlight_text('{\n    kMDItemTextContent = "";\n}'), "")

    def test_a_lone_surrogate_half_never_raises(self):
        self.assertIsInstance(xt._spotlight_text('kMDItemTextContent = "half \\Ud83d only";'), str)


class RtfIsRead(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t-rtf-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.rtf = self.tmp / "packet.rtf"
        self.rtf.write_text(RTF_BYTES, encoding="ascii")

    def test_rtf_is_on_the_allowed_list(self):
        self.assertIn(".rtf", xt.EXTRACTABLE)

    def test_a_rtf_is_extracted_from_what_spotlight_returns(self):
        with mock.patch.object(xt, "_mdimport", return_value=DECODED):
            status, text = xt.extract(self.rtf)
        self.assertEqual(status, "ok")
        self.assertEqual(text, DECODED.strip())

    def test_a_literal_backslash_n_in_spotlights_text_is_not_turned_into_a_newline_a_second_time(self):
        decoded_once = "path C:\\new and a\nreal break and then more words to pass the length check"
        with mock.patch.object(xt, "_mdimport", return_value=decoded_once):
            status, text = xt.extract(self.rtf)
        self.assertEqual((status, text), ("ok", decoded_once))

    def test_a_literal_backslash_u_survives_the_decode(self):
        out = 'kMDItemTextContent = "see \\\\U00e9 literally and \\U00e9 decoded";\n'
        self.assertEqual(xt._spotlight_text(out), "see \\U00e9 literally and \u00e9 decoded")

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("mdimport"),
                         "needs macOS Spotlight (mdimport): the other tests in this file cover the rest")
    def test_a_real_rtf_through_the_real_spotlight_keeps_its_accents_and_quotes(self):
        status, text = xt.extract(self.rtf)
        self.assertEqual(status, "ok")
        self.assertIn('Plain "quoted"; semi; and back\\slash.', text)
        self.assertIn("caf\u00e9", text)
        self.assertIn("\u20ac", text)
        self.assertNotIn("\\U", text, "an escape came through undecoded")


class NoReaderSaysItWasNotRead(unittest.TestCase):
    """No Spotlight (Linux, Windows) or Spotlight failing: a file that has no other reader is `unread`, not `empty`."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t-noreader-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.object(xt.subprocess, "run", side_effect=FileNotFoundError("mdimport"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_rtf_is_unread_not_empty(self):
        p = self.tmp / "a.rtf"
        p.write_text(RTF_BYTES, encoding="ascii")
        self.assertEqual(xt.extract(p), ("unread", ""))

    def test_a_pdf_is_unread_not_empty(self):
        p = self.tmp / "a.pdf"
        p.write_bytes(b"%PDF-1.4\n%%EOF\n")
        self.assertEqual(xt.extract(p), ("unread", ""))

    def test_a_word_file_is_still_read_by_the_plain_reader(self):
        p = self.tmp / "a.docx"
        _docx(p, "Revenue 8,100,000 for the third quarter of the year under review")
        status, text = xt.extract(p)
        self.assertEqual(status, "ok")
        self.assertIn("8,100,000", text)

    def test_a_word_file_with_no_text_is_empty_as_before(self):
        p = self.tmp / "blank.docx"
        _docx(p, "")
        self.assertEqual(xt.extract(p), ("empty", ""))

    def test_a_spotlight_that_ran_and_found_nothing_is_empty_not_unread(self):
        p = self.tmp / "b.rtf"
        p.write_text("{\\rtf1 }", encoding="ascii")
        with mock.patch.object(xt, "_mdimport", return_value=""):
            self.assertEqual(xt.extract(p), ("empty", ""))

    def test_sync_does_not_cache_an_unread_file_and_names_it(self):
        """A cache entry would be kept while the file's content is unchanged, so a later sync on a Mac
        would skip it and the file would stay unread for good."""
        root = self.tmp / "studio"
        (root / "vault").mkdir(parents=True)
        src = self.tmp / "drop" / "packet.rtf"
        src.parent.mkdir()
        src.write_text(RTF_BYTES, encoding="ascii")
        (root / "vault" / "00-index.jsonl").write_text(json.dumps(
            {"uid": "f0150000aaaa", "type": "external-artifact", "source_path": str(src)}) + "\n")
        args = SimpleNamespace(mount=None, force=False, dry_run=False, verbose=False, executive="talos")
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            xt.cmd_sync(args, root)
        printed = out.getvalue()
        self.assertFalse(xt.cache_path(root, "f0150000aaaa").exists(), "an unread file was cached")
        self.assertIn("not read", printed)
        self.assertIn("packet.rtf", printed, "the note must name the file even when sync is not verbose")

    def test_the_single_file_command_says_it_was_not_read(self):
        p = self.tmp / "c.rtf"
        p.write_text(RTF_BYTES, encoding="ascii")
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = xt.cmd_file(SimpleNamespace(path=str(p), show=0), self.tmp)
        self.assertEqual(code, 1)
        self.assertIn("not read", out.getvalue())


class _Studio(unittest.TestCase):
    """A throwaway Studio with one mounted document, the way `sync` finds it (an index row with a source path)."""

    UID = "f0150000bbbb"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t-cache-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "studio"
        (self.root / "vault").mkdir(parents=True)
        self.src = self.tmp / "drop" / "packet.docx"
        self.src.parent.mkdir()
        _docx(self.src, "placeholder text long enough to be a real sentence for the plain reader to find")
        (self.root / "vault" / "00-index.jsonl").write_text(json.dumps(
            {"uid": self.UID, "type": "external-artifact", "source_path": str(self.src)}) + "\n")

    def sync(self, **flags):
        import contextlib
        import io
        args = SimpleNamespace(mount=None, force=False, dry_run=False, verbose=True, executive="talos",
                               replace_legacy=False, **flags)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            xt.cmd_sync(args, self.root)
        return out.getvalue()

    def legacy_record(self, text):
        """What v1.106 wrote: no version, no digest."""
        record = {"uid": self.UID, "content_sha256": xt.sha256_of(self.src), "source_filename": self.src.name,
                  "status": "ok", "chars": len(text), "extracted_by": "old", "text": text}
        xt.cache_write(self.root, self.UID, record)
        return xt.cache_path(self.root, self.UID).read_bytes()

    def cache(self):
        return json.loads(xt.cache_path(self.root, self.UID).read_text())


class NewRecordsAreVersioned(_Studio):
    def test_a_new_cache_record_carries_the_extraction_version_and_a_digest_of_its_text(self):
        import hashlib
        with mock.patch.object(xt, "_mdimport", return_value="New reading of the document, long enough to stand."):
            self.sync()
        record = self.cache()
        self.assertEqual(record["extraction_version"], xt.EXTRACTION_VERSION)
        self.assertEqual(record["text_sha256"], hashlib.sha256(record["text"].encode("utf-8")).hexdigest())
        self.assertNotIn("legacy", record)


class LegacyRecordsAreLabelledAndNeverRewrittenQuietly(_Studio):
    OLD = "Board packet: revenue was \\\"8,100,000\\"
    NEW = 'Board packet: revenue was "8,100,000"; costs fell. Caf\u00e9 owner target figure for review.'

    def test_ordinary_sync_leaves_a_hash_matching_old_record_byte_for_byte_and_says_it_is_legacy(self):
        before = self.legacy_record(self.OLD)
        with mock.patch.object(xt, "_mdimport", return_value=self.NEW):
            printed = self.sync()
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before, "sync rewrote an old record")
        self.assertIn("legacy", printed)

    def test_force_that_would_change_the_text_refuses_and_names_the_flag(self):
        before = self.legacy_record(self.OLD)
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos",
                               replace_legacy=False)
        import contextlib
        import io
        out = io.StringIO()
        with mock.patch.object(xt, "_mdimport", return_value=self.NEW), contextlib.redirect_stdout(out):
            xt.cmd_sync(args, self.root)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before, "a refused refresh changed the record")
        self.assertIn("--replace", out.getvalue())

    def test_replacing_a_legacy_record_keeps_the_old_text_under_legacy(self):
        import contextlib
        import hashlib
        import io
        self.legacy_record(self.OLD)
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos",
                               replace_legacy=True)
        with mock.patch.object(xt, "_mdimport", return_value=self.NEW), contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_sync(args, self.root)
        record = self.cache()
        self.assertEqual(record["text"], self.NEW.strip())
        self.assertEqual(record["extraction_version"], xt.EXTRACTION_VERSION)
        self.assertEqual(record["legacy"]["text"], self.OLD)
        self.assertEqual(record["legacy"]["text_sha256"], hashlib.sha256(self.OLD.encode("utf-8")).hexdigest())
        self.assertIsNone(record["legacy"]["extraction_version"])

    def test_a_refresh_that_changes_nothing_just_stamps_the_version_with_no_legacy_block(self):
        import contextlib
        import io
        same = "Same text both times, long enough to be a real reading of the file."
        self.legacy_record(same)
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos",
                               replace_legacy=False)
        with mock.patch.object(xt, "_mdimport", return_value=same), contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_sync(args, self.root)
        record = self.cache()
        self.assertEqual(record["text"], same)
        self.assertEqual(record["extraction_version"], xt.EXTRACTION_VERSION)
        self.assertNotIn("legacy", record)

    def test_a_changed_source_is_stale_and_ordinary_sync_reads_it_again_as_before(self):
        self.legacy_record(self.OLD)
        _docx(self.src, "A different document now, long enough that the plain reader will read it whole.")
        with mock.patch.object(xt, "_mdimport", return_value=self.NEW):
            self.sync()
        record = self.cache()
        self.assertEqual(record["text"], self.NEW.strip())
        self.assertEqual(record["extraction_version"], xt.EXTRACTION_VERSION)

    def test_ordinary_sync_does_not_even_restamp_a_legacy_record_whose_text_would_not_change(self):
        """The refusal rule alone would hide a sync that rewrites old records: with the same text there is
        nothing to refuse, so only 'an ordinary run never touches a legacy record' keeps these bytes."""
        same = "Same text both times, long enough to be a real reading of the file."
        before = self.legacy_record(same)
        with mock.patch.object(xt, "_mdimport", return_value=same):
            self.sync()
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before, "sync rewrote a legacy record")

    def test_get_says_legacy_for_an_old_record_and_not_for_a_new_one(self):
        import contextlib
        import io
        self.legacy_record(self.OLD)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_get(SimpleNamespace(uid=self.UID, json=False), self.root)
        self.assertIn("legacy record", err.getvalue())
        xt.cache_write(self.root, self.UID, xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "ok", "fresh", "t"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_get(SimpleNamespace(uid=self.UID, json=False), self.root)
        self.assertNotIn("legacy", err.getvalue())

    def test_stats_counts_legacy_records(self):
        import contextlib
        import io

        def legacy_count():
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                xt.cmd_stats(SimpleNamespace(), self.root)
            return int(out.getvalue().split("legacy records   :")[1].split()[0])
        self.legacy_record(self.OLD)
        self.assertEqual(legacy_count(), 1)
        xt.cache_write(self.root, self.UID, xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "ok", "fresh", "t"))
        self.assertEqual(legacy_count(), 0)


class SearchAndCheckReadTheSameText(_Studio):
    """Argus A230 (4290): the index and the check reader take their text from one cache record, old or new."""

    def readers(self):
        from lib import orient_stage_c
        index = _load("rtf_test_rebuild_index", TOOLS / "tropo-rebuild-index.py")
        records = {self.UID: {"uid": self.UID, "type": "external-artifact", "source_path": str(self.src),
                              "mount_uid": "m1"}}
        check = orient_stage_c.StudioBodyReader(self.root, self.root / "vault" / "files", records).source(self.UID)
        searched = index._MountedSourceCatalog._cached_extracted_text(
            SimpleNamespace(vault_root=self.root), self.UID, self.src.parent, self.src.name)
        return check, searched

    def test_a_legacy_record_is_read_the_same_by_both_and_is_labelled_legacy(self):
        text = "Old reading of the board packet kept for the citations that point into it."
        self.legacy_record(text)
        check, searched = self.readers()
        self.assertEqual(check.body.decode("utf-8"), text)
        self.assertEqual(searched[0], text)
        self.assertTrue(check.legacy)

    def test_a_version_two_record_is_read_the_same_by_both_and_is_not_legacy(self):
        text = "New reading of the board packet, decoded at the boundary and stamped."
        with mock.patch.object(xt, "_mdimport", return_value=text):
            self.sync()
        check, searched = self.readers()
        self.assertEqual(check.body.decode("utf-8"), text)
        self.assertEqual(searched[0], text)
        self.assertFalse(check.legacy)


class IndependentReadFixes(_Studio):
    """The defects the independent read of slice 1 found (D1 to D14), each pinned."""

    # D1: Spotlight prints a value with only letters and digits without quotes
    def test_an_unquoted_one_word_or_number_value_is_read(self):
        for word in ("Revenue", "12345", "Q3"):
            self.assertEqual(xt._spotlight_text(f"{{\n    kMDItemTextContent = {word};\n    kMDItemTitle = x;\n}}"), word)

    def test_a_null_content_line_is_not_a_reading(self):
        self.assertIsNone(xt._spotlight_text("kMDItemTextContent = (null);\n"))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("mdimport") and shutil.which("textutil"),
                         "needs macOS Spotlight and textutil")
    def test_a_real_one_word_rtf_is_read_through_the_real_spotlight(self):
        word = self.tmp / "w.txt"
        word.write_text("Revenue")
        rtf = self.tmp / "w.rtf"
        subprocess.run(["textutil", "-convert", "rtf", str(word), "-output", str(rtf)], check=True, capture_output=True)
        self.assertEqual(xt.extract(rtf), ("ok", "Revenue"))

    # D7: the four control escapes
    def test_the_bell_backspace_formfeed_and_vertical_tab_escapes_are_decoded(self):
        self.assertEqual(xt._spotlight_text('kMDItemTextContent = "a\\ab\\bc\\fd\\ve";'), "a\x07b\x08c\x0cd\x0be")

    # D8: the choice between Spotlight and the plain reader counts what Spotlight returned, as it always did
    def test_a_short_non_latin_text_is_still_taken_from_spotlight_not_the_plain_reader(self):
        p = self.tmp / "runs.docx"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("word/document.xml", "<w:document><w:body><w:p>"
                       + "".join(f"<w:r><w:t>{c}</w:t></w:r>" for c in ("中文", "文本", "日本", "語の"))
                       + "</w:p></w:body></w:document>")
        decoded = "中文文本日本語の"
        spot = xt.SpotlightText(decoded, raw_length=len(decoded) * 6)  # six characters of escape for each
        with mock.patch.object(xt, "_mdimport", return_value=spot):
            self.assertEqual(xt.extract(p), ("ok", decoded))
        with mock.patch.object(xt, "_mdimport", return_value=decoded):  # a plain string: counted as it is
            status, text = xt.extract(p)
        self.assertIn(" ", text, "a short plain string no longer falls to the plain reader")

    # D2: one ceiling for the index and the check reader
    def test_text_is_cut_to_the_indexes_byte_ceiling_on_a_whole_character(self):
        big = "é" * 3_000_000  # six million bytes
        with mock.patch.object(xt, "_mdimport", return_value=big):
            status, text = xt.extract(self.src)
        self.assertEqual(status, "ok")
        self.assertLessEqual(len(text.encode("utf-8")), xt.MAX_BYTES)
        self.assertTrue(text.endswith("é"))
        self.assertGreater(len(text), 2_000_000, "cut far shorter than the ceiling")

    def test_the_byte_ceiling_is_the_one_the_index_enforces(self):
        index = _load("rtf_test_rebuild_index_b", TOOLS / "tropo-rebuild-index.py")
        self.assertEqual(xt.MAX_BYTES, index._MOUNTED_FTS_MAX_BYTES)

    # D3: never downgrade
    def test_force_leaves_a_record_from_a_newer_extraction_version_alone(self):
        import contextlib
        import io
        record = xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "ok", "text from a newer reader", "t")
        record["extraction_version"] = xt.EXTRACTION_VERSION + 1
        xt.cache_write(self.root, self.UID, record)
        before = xt.cache_path(self.root, self.UID).read_bytes()
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos", replace_legacy=True)
        out = io.StringIO()
        with mock.patch.object(xt, "_mdimport", return_value="older reader text, long enough to stand"), \
                contextlib.redirect_stdout(out):
            xt.cmd_sync(args, self.root)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before, "a newer record was downgraded")
        self.assertIn("newer", out.getvalue())

    # D4: a source that cannot be read leaves the cache alone
    @unittest.skipIf(os.geteuid() == 0, "root can read a mode 000 file")
    def test_an_unreadable_source_never_overwrites_a_record(self):
        before = self.legacy_record("Old text that must survive an unreadable source, long enough.")
        os.chmod(self.src, 0)
        self.addCleanup(os.chmod, self.src, 0o644)
        with mock.patch.object(xt, "_mdimport", return_value="some other text that is long enough to count"):
            printed = self.sync()
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before, "an unreadable source rewrote the record")
        self.assertIn("unreadable", printed)

    # D6: two writers of one record never tear it
    def test_two_writers_of_one_record_never_show_a_reader_a_torn_file(self):
        import threading
        errors, torn = [], []
        stop = threading.Event()
        xt.cache_write(self.root, self.UID, {"uid": self.UID, "text": "seed"})

        def write(tag):
            try:
                for i in range(400):
                    xt.cache_write(self.root, self.UID, {"uid": self.UID, "text": tag * 5000, "n": i})
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))

        def read():
            while not stop.is_set():
                if xt.cache_read(self.root, self.UID) is None:
                    torn.append(1)
        reader = threading.Thread(target=read)
        reader.start()
        writers = [threading.Thread(target=write, args=(c,)) for c in "ab"]
        for w in writers:
            w.start()
        for w in writers:
            w.join()
        stop.set()
        reader.join()
        self.assertEqual(errors, [], "a writer failed: two writers shared one temporary file")
        self.assertEqual(torn, [], "a reader saw a torn or missing record")

    # D9: say what actually happened
    def test_a_spotlight_that_failed_on_a_mac_is_not_blamed_on_a_missing_spotlight(self):
        import contextlib
        import io
        p = self.tmp / "slow.rtf"
        p.write_text(RTF_BYTES, encoding="ascii")
        (self.root / "vault" / "00-index.jsonl").write_text(json.dumps(
            {"uid": self.UID, "type": "external-artifact", "source_path": str(p)}) + "\n")
        with mock.patch.object(xt.shutil, "which", return_value="/usr/bin/mdimport"), \
                mock.patch.object(xt.subprocess, "run", side_effect=subprocess.TimeoutExpired("mdimport", 60)):
            printed = self.sync()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                xt.cmd_file(SimpleNamespace(path=str(p), show=0), self.root)
        for text in (printed, out.getvalue()):
            self.assertIn("not read", text)
            self.assertNotIn("macOS only", text)
            self.assertIn("did not", text)

    # D10: the flags say what they do
    def test_a_dry_run_forced_over_a_legacy_record_says_it_would_refuse_and_writes_nothing(self):
        import contextlib
        import io
        before = self.legacy_record("Old text that a forced refresh would change, long enough.")
        args = SimpleNamespace(mount=None, force=True, dry_run=True, verbose=True, executive="talos", replace_legacy=False)
        out = io.StringIO()
        with mock.patch.object(xt, "_mdimport", return_value="Different new text, long enough to be a reading."), \
                contextlib.redirect_stdout(out):
            xt.cmd_sync(args, self.root)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before)
        self.assertIn("would refuse", out.getvalue())
        self.assertNotIn(f"would extract {self.UID}", out.getvalue(), "the record was listed as one a real run would read")

    def test_a_plain_dry_run_writes_no_cache_record(self):
        import contextlib
        import io
        args = SimpleNamespace(mount=None, force=False, dry_run=True, verbose=True, executive="talos", replace_legacy=False)
        with mock.patch.object(xt, "_mdimport", return_value="Some reading of the document, long enough."), \
                contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_sync(args, self.root)
        self.assertFalse(xt.cache_path(self.root, self.UID).exists(), "a dry run wrote the cache")

    def test_replace_legacy_without_force_is_an_error_not_a_silent_no_op(self):
        for flag in ("--replace-legacy", "--replace"):
            with mock.patch.object(sys, "argv", ["tropo-extract-text.py", "--root", str(self.root), "sync", flag]):
                with self.assertRaises(SystemExit) as caught:
                    xt.main()
            self.assertEqual(caught.exception.code, 2, flag)

    # D11: a version that is not a number is legacy, not a crash
    def test_an_extraction_version_that_is_not_a_number_reads_as_legacy_and_crashes_nothing(self):
        import contextlib
        import io
        record = self.legacy_record("Text under an odd version stamp, long enough to be a record.")
        odd = json.loads(record)
        odd["extraction_version"] = "2"
        xt.cache_path(self.root, self.UID).write_text(json.dumps(odd))
        self.assertTrue(xt.is_legacy(odd))
        for fn, args in ((xt.cmd_stats, SimpleNamespace()), (xt.cmd_get, SimpleNamespace(uid=self.UID, json=False))):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                fn(args, self.root)
        self.sync()

    # carried-forward block (an uncaught planted mistake)
    def test_a_legacy_block_from_an_earlier_replacement_survives_a_later_forced_rewrite(self):
        import contextlib
        import io
        text = "Current reading of the document, long enough to stand as a record."
        record = xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "ok", text, "t")
        record["legacy"] = {"extraction_version": None, "text": "the very first reading", "text_sha256": "x"}
        xt.cache_write(self.root, self.UID, record)
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos", replace_legacy=False)
        with mock.patch.object(xt, "_mdimport", return_value=text), contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_sync(args, self.root)
        self.assertEqual(self.cache()["legacy"]["text"], "the very first reading")

    # D14: an empty the plain reader found is not proof when Spotlight could not look
    def test_an_empty_the_plain_reader_found_without_spotlight_is_not_cached(self):
        blank = self.tmp / "drop" / "blank.docx"
        _docx(blank, "")
        (self.root / "vault" / "00-index.jsonl").write_text(json.dumps(
            {"uid": self.UID, "type": "external-artifact", "source_path": str(blank)}) + "\n")
        with mock.patch.object(xt.subprocess, "run", side_effect=FileNotFoundError("mdimport")):
            printed = self.sync()
        self.assertFalse(xt.cache_path(self.root, self.UID).exists(), "an empty found without Spotlight was cached")
        self.assertIn("not read", printed)

    # the plain reader is unchanged (an uncaught planted mistake): its literal backslash-n becomes a newline as before
    def test_the_plain_reader_still_turns_a_literal_backslash_n_into_a_newline(self):
        p = self.tmp / "lit.docx"
        _docx(p, "line one\\nline two and enough more words to be a real reading of it")
        with mock.patch.object(xt, "_mdimport", return_value=""):
            status, text = xt.extract(p)
        self.assertEqual(status, "ok")
        self.assertIn("line one\nline two", text)

    # D15: the PDF tail through the real Spotlight
    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("mdimport") and shutil.which("cupsfilter"),
                         "needs macOS Spotlight and cupsfilter")
    def test_a_real_pdf_keeps_everything_after_a_quote_and_a_semicolon(self):
        src = self.tmp / "pdf.txt"
        src.write_text('Board packet: revenue was "8,100,000"; costs fell. Café owner — €9.4m target.\n', encoding="utf-8")
        pdf = self.tmp / "p.pdf"
        pdf.write_bytes(subprocess.run(["cupsfilter", str(src)], capture_output=True, check=True).stdout)
        status, text = xt.extract(pdf)
        self.assertEqual(status, "ok")
        self.assertIn("€9.4m target.", text, "the tail of the PDF was cut")
        self.assertIn("Café", text)
        self.assertNotIn('\\"', text)


class AFailedSpotlightIsNotAReading(_Studio):
    """Argus A230 (4296): `mdimport` that exits non-zero must not have its partial output read as text."""

    PARTIAL = 'kMDItemTextContent = "partial";\n'

    def failed(self, code=1, out=None):
        return subprocess.CompletedProcess([], code, out if out is not None else self.PARTIAL, "failed")

    def test_partial_output_from_a_failed_mdimport_is_not_text(self):
        p = self.tmp / "f.rtf"
        p.write_text(RTF_BYTES, encoding="ascii")
        with mock.patch.object(xt.subprocess, "run", return_value=self.failed()):
            self.assertEqual(xt.extract(p), ("unread", ""))

    def test_a_failed_mdimport_leaves_a_word_file_to_the_plain_reader_and_never_to_partial_output(self):
        p = self.tmp / "w.docx"
        _docx(p, "The real text of the Word file, long enough that nobody could mistake it for the stub output")
        with mock.patch.object(xt.subprocess, "run", return_value=self.failed()):
            status, text = xt.extract(p)
        self.assertEqual(status, "ok")
        self.assertIn("The real text of the Word file", text)
        self.assertNotIn("partial", text)

    def test_a_successful_mdimport_that_found_no_text_is_empty_and_is_cached_as_empty(self):
        p = self.tmp / "e.rtf"
        p.write_text("{\\rtf1 }", encoding="ascii")
        (self.root / "vault" / "00-index.jsonl").write_text(json.dumps(
            {"uid": self.UID, "type": "external-artifact", "source_path": str(p)}) + "\n")
        done = subprocess.CompletedProcess([], 0, '{\n    kMDItemContentType = "public.rtf";\n    kMDItemTextContent = "";\n}', "")
        with mock.patch.object(xt.subprocess, "run", return_value=done):
            self.assertEqual(xt.extract(p), ("empty", ""))
            self.sync()
        self.assertEqual(self.cache()["status"], "empty")

    def test_a_failed_mdimport_never_replaces_a_good_current_record(self):
        import contextlib
        import io
        good = "A good reading Spotlight made earlier, long enough to be a real record of the file."
        xt.cache_write(self.root, self.UID, xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "ok", good, "t"))
        before = xt.cache_path(self.root, self.UID).read_bytes()
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos", replace_legacy=False)
        with mock.patch.object(xt.subprocess, "run", return_value=self.failed()), contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_sync(args, self.root)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before, "a failed Spotlight replaced a good record")


class RoundTwoFindings(_Studio):
    """The second independent read (six defects) and the architect's sandbox finding (4298)."""

    def run_returns(self, out, code=0):
        return subprocess.CompletedProcess([], code, out, "")

    # reader 1, Argus 4298: exit 0 with no text line is a failed import, not an empty file
    def test_exit_zero_with_metadata_but_no_text_line_is_not_read_for_an_rtf_and_a_pdf(self):
        for name in ("n.rtf", "n.pdf"):
            p = self.tmp / name
            p.write_bytes(b"{\\rtf1 x}" if name.endswith("rtf") else b"%PDF-1.4\n%%EOF\n")
            with mock.patch.object(xt.subprocess, "run", return_value=self.run_returns('{ kMDItemContentType = "x"; }')):
                self.assertEqual(xt.extract(p), ("unread", ""), name)

    def test_the_sandbox_answer_nothing_returned_by_server_is_not_read(self):
        p = self.tmp / "s.rtf"
        p.write_text(RTF_BYTES, encoding="ascii")
        with mock.patch.object(xt.subprocess, "run", return_value=self.run_returns("Nothing returned by server for /x/s.rtf\n")):
            self.assertEqual(xt.extract(p), ("unread", ""))

    def test_output_cut_before_the_closing_quote_with_exit_zero_is_not_read(self):
        p = self.tmp / "c.rtf"
        p.write_text(RTF_BYTES, encoding="ascii")
        with mock.patch.object(xt.subprocess, "run", return_value=self.run_returns('kMDItemTextContent = "cut off')):
            self.assertEqual(xt.extract(p), ("unread", ""))

    def test_a_failed_import_with_exit_zero_never_replaces_a_good_record(self):
        import contextlib
        import io
        good = "A good reading Spotlight made earlier, long enough to be a real record of the file."
        xt.cache_write(self.root, self.UID, xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "ok", good, "t"))
        before = xt.cache_path(self.root, self.UID).read_bytes()
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos", replace_legacy=True)
        with mock.patch.object(xt.subprocess, "run", return_value=self.run_returns("Nothing returned by server for x\n")), \
                contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_sync(args, self.root)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before)

    # reader 2: the pattern is anchored at the start of a line
    def test_a_text_content_look_alike_inside_another_value_is_not_the_text(self):
        out = ('{\n    kMDItemAuthors = ("kMDItemTextContent = Auth;");\n'
               '    kMDItemPath = "/x/kMDItemTextContent = Draft;.rtf";\n'
               '    kMDItemTextContent = "hello there world";\n}')
        self.assertEqual(xt._spotlight_text(out), "hello there world")

    # reader 3: the 40-character rule strips what it measures, as it always did
    def test_spotlights_own_length_is_measured_without_its_edge_spaces(self):
        spot = xt._spotlight_text('kMDItemTextContent = "Rev' + " " * 40 + '";')
        self.assertEqual(spot.raw_length, 3)
        p = self.tmp / "edge.docx"
        sentence = "A sentence that is longer than the three letters Spotlight returned, enough to win."
        _docx(p, sentence)
        with mock.patch.object(xt, "_mdimport", return_value=spot):
            self.assertEqual(xt.extract(p), ("ok", sentence))

    # reader 4: without a working Spotlight a good Word record is neither refreshed with a lesser reading nor mislabelled
    def test_without_spotlight_a_different_plain_reading_does_not_replace_a_good_word_record(self):
        import contextlib
        import io
        good = "Spotlight's fuller reading of the Word file, made earlier, long enough to stand."
        xt.cache_write(self.root, self.UID, xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "ok", good, "t"))
        before = xt.cache_path(self.root, self.UID).read_bytes()
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos", replace_legacy=False)
        out = io.StringIO()
        with mock.patch.object(xt.subprocess, "run", side_effect=FileNotFoundError("mdimport")), contextlib.redirect_stdout(out):
            xt.cmd_sync(args, self.root)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before)
        self.assertIn("kept", out.getvalue())
        self.assertNotIn("no reader on this machine can read it", out.getvalue().split("note:")[0],
                         "a Word file the plain reader reads was called unreadable")

    def test_without_spotlight_the_same_plain_reading_still_restamps_a_legacy_word_record(self):
        import contextlib
        import io
        with mock.patch.object(xt.subprocess, "run", side_effect=FileNotFoundError("mdimport")):
            _status, plain = xt.extract(self.src)
        self.legacy_record(plain)
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=True, executive="talos", replace_legacy=False)
        with mock.patch.object(xt.subprocess, "run", side_effect=FileNotFoundError("mdimport")), \
                contextlib.redirect_stdout(io.StringIO()):
            xt.cmd_sync(args, self.root)
        self.assertEqual(self.cache()["extraction_version"], xt.EXTRACTION_VERSION)

    # reader 5: a cache file that is valid JSON but not an object
    def test_a_cache_file_that_is_not_a_json_object_crashes_nothing(self):
        import contextlib
        import io
        xt.cache_path(self.root, self.UID).parent.mkdir(parents=True, exist_ok=True)
        for junk in ('"just a string"', "[1, 2, 3]", "42", "null"):
            xt.cache_path(self.root, self.UID).write_text(junk)
            self.assertIsNone(xt.cache_read(self.root, self.UID), junk)
            with mock.patch.object(xt, "_mdimport", return_value="A fresh reading, long enough to be a real record."):
                self.sync()
            self.assertEqual(self.cache()["status"], "ok", junk)
            xt.cache_path(self.root, self.UID).write_text(junk)
            with contextlib.redirect_stdout(io.StringIO()):
                xt.cmd_stats(SimpleNamespace(), self.root)
                xt.cmd_grep(SimpleNamespace(query="x", limit=3), self.root)

    # reader 6: the summary says what happened
    def test_the_summary_says_replaced_and_restamped_without_verbose(self):
        import contextlib
        import io
        self.legacy_record("Old text, long enough to be a real record of the file under test here.")
        args = SimpleNamespace(mount=None, force=True, dry_run=False, verbose=False, executive="talos", replace_legacy=True)
        out = io.StringIO()
        with mock.patch.object(xt, "_mdimport", return_value="Different new text, long enough to be a reading."), \
                contextlib.redirect_stdout(out):
            xt.cmd_sync(args, self.root)
        self.assertIn("replaced 1", out.getvalue())

    def test_a_dry_run_summary_does_not_claim_anything_was_extracted(self):
        import contextlib
        import io
        args = SimpleNamespace(mount=None, force=False, dry_run=True, verbose=False, executive="talos", replace_legacy=False)
        out = io.StringIO()
        with mock.patch.object(xt, "_mdimport", return_value="Some reading of the document, long enough."), \
                contextlib.redirect_stdout(out):
            xt.cmd_sync(args, self.root)
        summary = [l for l in out.getvalue().splitlines() if "cached" in l and "·" in l][0]
        self.assertIn("would extract 1", summary)
        self.assertNotIn("extracted 1", summary)


class ACurrentRecordIsProtectedLikeALegacyOne(_Studio):
    """Argus A230 (4302): a forced refresh over a CURRENT-version record must not silently change the lines a
    citation points into. Same rule as for a legacy record: refuse, or keep the exact prior text and digest."""

    A = "Revenue 8100000 for the third quarter of the year under review, one line"
    B = "Revenue\n8100000 for the third quarter of the year under review, one line"

    def v2(self, text):
        xt.cache_write(self.root, self.UID, xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "ok", text, "t"))
        return xt.cache_path(self.root, self.UID).read_bytes()

    def force(self, text, *, replace=False, dry_run=False):
        import contextlib
        import io
        args = SimpleNamespace(mount=None, force=True, dry_run=dry_run, verbose=True, executive="talos", replace_legacy=replace)
        out = io.StringIO()
        with mock.patch.object(xt, "_mdimport", return_value=text), contextlib.redirect_stdout(out):
            xt.cmd_sync(args, self.root)
        return out.getvalue()

    def test_force_refuses_a_changed_reading_of_a_current_version_record(self):
        before = self.v2(self.A)
        printed = self.force(self.B)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before, "cited text was replaced")
        self.assertIn("--replace", printed)

    def test_force_with_replace_keeps_the_exact_prior_text_and_digest(self):
        import hashlib
        self.v2(self.A)
        self.force(self.B, replace=True)
        record = self.cache()
        self.assertEqual(record["text"], self.B.strip())
        self.assertEqual(record["prior"][0]["text"], self.A)
        self.assertEqual(record["prior"][0]["text_sha256"], hashlib.sha256(self.A.encode("utf-8")).hexdigest())
        self.assertNotIn("legacy", record)

    def test_prior_text_never_clobbers_an_earlier_legacy_block(self):
        self.v2(self.A)
        record = self.cache()
        record["legacy"] = {"extraction_version": None, "text": "the very first reading", "text_sha256": "x"}
        xt.cache_path(self.root, self.UID).write_text(json.dumps(record))
        self.force(self.B, replace=True)
        record = self.cache()
        self.assertEqual(record["legacy"]["text"], "the very first reading")
        self.assertEqual(record["prior"][0]["text"], self.A)

    def test_repeated_force_keeps_every_distinct_prior_reading_once(self):
        c = "Revenue 8100000, third quarter, the year under review: a third and different reading"
        self.v2(self.A)
        self.force(self.B, replace=True)
        self.force(c, replace=True)
        self.force(c, replace=True)   # nothing changed: nothing more to keep
        self.force(c)                  # and without the flag it is not even a change
        self.assertEqual([p["text"] for p in self.cache()["prior"]], [self.A, self.B.strip()])
        self.assertEqual(self.cache()["text"], c)

    def test_a_reading_that_comes_back_is_not_kept_twice(self):
        """A, then B, then A again, then B again: the exact readings kept are A and B, once each."""
        self.v2(self.A)
        for text in (self.B, self.A, self.B):
            self.force(text, replace=True)
        self.assertEqual([p["text"] for p in self.cache()["prior"]], [self.A, self.B.strip()])
        self.assertEqual(self.cache()["text"], self.B.strip())

    def test_kept_prior_readings_survive_a_forced_refresh_that_changes_nothing(self):
        """Metis G166 (3144, note): forget to carry `prior` across a same-reading force and the kept text is lost."""
        self.v2(self.A)
        self.force(self.B, replace=True)
        before = self.cache()["prior"]
        self.force(self.B)  # the same reading, no flag: nothing to refuse, nothing to replace
        self.assertEqual(self.cache()["prior"], before)
        self.assertEqual(self.cache()["prior"][0]["text"], self.A)

    def test_a_dry_run_force_over_a_current_record_says_would_refuse_and_writes_nothing(self):
        before = self.v2(self.A)
        printed = self.force(self.B, dry_run=True)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before)
        self.assertIn("would refuse", printed)
        printed = self.force(self.B, replace=True, dry_run=True)
        self.assertEqual(xt.cache_path(self.root, self.UID).read_bytes(), before)
        self.assertIn("would replace", printed)

    def test_the_same_reading_is_not_a_change_and_is_just_rewritten(self):
        self.v2(self.A)
        self.force(self.A)
        self.assertNotIn("prior", self.cache())

    def test_an_empty_record_has_nothing_cited_so_it_is_replaced_freely(self):
        xt.cache_write(self.root, self.UID, xt.cache_record(self.UID, xt.sha256_of(self.src), self.src, "empty", "", "t"))
        self.force(self.A)
        self.assertEqual(self.cache()["text"], self.A)


class TheOrientReaderKnowsTheSameTypes(unittest.TestCase):
    def test_orient_stage_c_names_the_same_suffixes_as_the_extractor(self):
        from lib import orient_stage_c
        self.assertEqual(set(orient_stage_c.EXTRACTABLE_SUFFIXES), set(xt.EXTRACTABLE))

    def test_the_reader_demands_the_label_function_of_the_extractor_it_loads(self):
        import inspect
        from lib import orient_stage_c
        self.assertIn('"is_legacy"', inspect.getsource(orient_stage_c._extractor_module))


class TheAllowedListHasOneFact(unittest.TestCase):
    def test_project_check_names_the_same_suffixes_as_the_extractor(self):
        """lib/project_check.py keeps a second copy (it picks the wording of what a person can do). The two
        must not drift: a type the extractor reads but project_check does not name gets the wrong advice."""
        from lib import project_check
        self.assertEqual(set(project_check.EXTRACTABLE_SUFFIXES), set(xt.EXTRACTABLE))
        self.assertEqual(set(project_check.SPOTLIGHT_ONLY_SUFFIXES), set(xt.EXTRACTABLE) - set(xt.FALLBACK_SUFFIXES))

    def test_the_advice_for_a_pdf_or_rtf_is_honest_on_a_machine_with_no_spotlight(self):
        from lib import project_check
        for name in ("a.rtf", "a.pdf"):
            with mock.patch.object(project_check.shutil, "which", return_value=None):
                advice = project_check.remedy({"source_path": name})
            self.assertIn("no reader", advice, name)
            self.assertIn("was not read", advice, name)
            with mock.patch.object(project_check.shutil, "which", return_value="/usr/bin/mdimport"):
                self.assertNotIn("no reader", project_check.remedy({"source_path": name}), name)

    def test_the_advice_for_a_word_file_does_not_change_with_or_without_spotlight(self):
        from lib import project_check
        with mock.patch.object(project_check.shutil, "which", return_value=None):
            without = project_check.remedy({"source_path": "a.docx"})
        with mock.patch.object(project_check.shutil, "which", return_value="/usr/bin/mdimport"):
            self.assertEqual(project_check.remedy({"source_path": "a.docx"}), without)
        self.assertNotIn("no reader", without)


if __name__ == "__main__":
    unittest.main()
