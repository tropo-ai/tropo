#!/usr/bin/env python3
"""F1 §6 — the release-history writer never overwrites previously published history.

Contract sentence under proof: "Derive release-history ... through its existing
writer, without overwriting previously published history."

Three writers in `.tropo/scripts/dev-pipeline/update-subsystem-canonical-docs.py`
carry that promise, and in each one a guard IS the promise:

  - `prepend_release_history_row` inserts one row under `release_history:` and
    returns False having written nothing when a row for that release_uid is
    already present in the frontmatter release_history array (the partial-re-fire guard).
  - `bump_last_release_reflected` replaces the FIRST `last_release_reflected:`
    scalar only, across quoted, single-quoted, `null`, `~` and BARE unquoted
    values — the bare case being the one that exited 2 on hub 8dd772a0 while
    driving v1.93 (argus-a160, 2026-08-28), because the old regex matched only
    the quoted shape it wrote itself and so locked out every hand-authored value.
  - `append_registry_row` appends one JSONL row and returns False when a row for
    the same (release_uid, subsystem_uid) pair already exists.

Every case builds real files in its own temp directory and asserts on bytes read
back from disk: "untouched" is proven by full-text equality, never by the mere
absence of an exception, and "prepended" by the older row still being present,
byte-identical, below the new one. `CausalGuards` holds the cases that go RED
when a guard is deleted; the mutation run proving they do is recorded at
agents/talos/.tropo-capsule/workspace/t76/f1/mutation-report-history-writer.txt.

Run:
    python3 -B vault/tools/tests/test_release_history_writer_non_overwrite.py
    python3 -B -m unittest vault.tools.tests.test_release_history_writer_non_overwrite
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
STUDIO = TOOLS.parent.parent
WRITER = STUDIO / ".tropo" / "scripts" / "dev-pipeline" / "update-subsystem-canonical-docs.py"

_spec = importlib.util.spec_from_file_location("f1s6_history_writer", str(WRITER))
hist = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hist)

OLD_RELEASE = "aa11bb22cc33"
NEW_RELEASE = "dd44ee55ff66"
LATER_RELEASE = "99887766aabb"
HUB_UID = "8dd772a0"
OTHER_HUB_UID = "2d083137"

OLD_ROW = hist.build_release_history_row(
    OLD_RELEASE, "1.95.0", "Older published history that must survive.", "1111aaaa"
)
NEW_ROW = hist.build_release_history_row(
    NEW_RELEASE, "1.96.0", "The row this fire writes.", "2222bbbb"
)
LATER_ROW = hist.build_release_history_row(
    LATER_RELEASE, "1.97.0", "A later release, prepended above.", "3333cccc"
)


def hub_text(rows: str = "", *, lrr: str = '"1.95.0"', tail: str = "") -> str:
    """A hub file in the real shape: frontmatter array, then body prose."""
    return (
        "---\n"
        f"uid: {HUB_UID}\n"
        "type: project\n"
        "title: Tropo Governance\n"
        f"last_release_reflected: {lrr}\n"
        "member_of:\n"
        "  - aae9a37b\n"
        "release_history:\n"
        f"{rows}"
        "tags:\n"
        "  - governance\n"
        "---\n"
        "\n"
        "# Tropo Governance\n"
        "\n"
        "Body prose that must survive every write.\n"
        f"{tail}"
    )


def registry_row(release_uid: str, subsystem_uid: str, *, uid: str = "deadbeef") -> dict:
    return {
        "uid": uid,
        "release_uid": release_uid,
        "subsystem_uid": subsystem_uid,
        "release_version": "1.96.0",
        "streams_touched": ["A", "B"],
    }


class TempDirCase(unittest.TestCase):
    """Each case gets its own temp dir and real files on disk."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="f1s6-history-"))
        self.hub = self.dir / f"{HUB_UID}.md"
        self.registry = self.dir / "subsystem-registry.jsonl"

    def tearDown(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_hub(self, text: str) -> str:
        self.hub.write_text(text, encoding="utf-8")
        return text

    def read_hub(self) -> str:
        return self.hub.read_text(encoding="utf-8")


class PrependPreservesHistory(TempDirCase):
    def assert_numeric_uid_retry_preserves_history(self, release_uid):
        self.write_hub(hub_text(OLD_ROW))
        row = hist.build_release_history_row(release_uid, "1.96.0", "Numeric UID history.", "2222bbbb")
        self.assertTrue(hist.prepend_release_history_row(self.hub, row, release_uid))
        before = self.read_hub()
        rewrite = hist.build_release_history_row(release_uid, "1.96.1", "Conflicting retry.", "4444dddd")
        self.assertFalse(hist.prepend_release_history_row(self.hub, rewrite, release_uid))
        self.assertEqual(self.read_hub(), before)
        self.assertEqual(self.read_hub().count(row), 1)
        self.assertIn(OLD_ROW, self.read_hub())

    def test_numeric_legacy_uid_deduplicates_on_retry(self):
        self.assert_numeric_uid_retry_preserves_history("12345678")

    def test_leading_zero_legacy_uid_deduplicates_on_retry(self):
        self.assert_numeric_uid_retry_preserves_history("01234567")

    def test_body_or_other_frontmatter_mentions_do_not_suppress_history(self):
        variants = {
            "body": hub_text(OLD_ROW, tail=f"- release_uid: {NEW_RELEASE} was skipped\n"),
            "other frontmatter": hub_text(OLD_ROW).replace(
                "tags:\n", f"other_history:\n  - release_uid: {NEW_RELEASE}\ntags:\n"),
        }
        for location, before in variants.items():
            with self.subTest(location=location):
                self.write_hub(before)
                self.assertTrue(hist.prepend_release_history_row(self.hub, NEW_ROW, NEW_RELEASE))
                self.assertEqual(self.read_hub(), before.replace("release_history:\n", "release_history:\n" + NEW_ROW))

    def test_only_exact_release_uid_values_deduplicate(self):
        for value, duplicate in ((NEW_RELEASE + "-draft", False),
                                 ('"' + NEW_RELEASE + '" # published', True),
                                 ("'" + NEW_RELEASE + "'", True)):
            with self.subTest(value=value):
                before = self.write_hub(hub_text(OLD_ROW.replace(OLD_RELEASE, value)))
                self.assertEqual(hist.prepend_release_history_row(self.hub, NEW_ROW, NEW_RELEASE), not duplicate)
                expected = before if duplicate else before.replace("release_history:\n", "release_history:\n" + NEW_ROW)
                self.assertEqual(self.read_hub(), expected)

    def test_first_fire_prepends_under_the_field_and_keeps_the_older_row(self):
        self.write_hub(hub_text(OLD_ROW))
        self.assertTrue(hist.prepend_release_history_row(self.hub, NEW_ROW, NEW_RELEASE))
        after = self.read_hub()
        self.assertIn("release_history:\n" + NEW_ROW, after)
        self.assertEqual(after.count(OLD_ROW), 1, "the older row must survive byte-identical")
        self.assertLess(after.index(NEW_ROW), after.index(OLD_ROW), "newest-first ordering")
        self.assertEqual(after.count(NEW_ROW), 1)
        self.assertIn("Body prose that must survive every write.", after)

    def test_refire_with_same_release_uid_writes_nothing(self):
        self.write_hub(hub_text(OLD_ROW))
        hist.prepend_release_history_row(self.hub, NEW_ROW, NEW_RELEASE)
        before = self.read_hub()
        # A DIFFERENT row body under the SAME release_uid: the guard keys on the
        # uid, not on the text, so nothing may reach disk.
        rewrite = hist.build_release_history_row(
            NEW_RELEASE, "1.96.1", "A second, conflicting rendering.", "4444dddd"
        )
        self.assertFalse(hist.prepend_release_history_row(self.hub, rewrite, NEW_RELEASE))
        self.assertEqual(self.read_hub(), before, "re-fire must leave the file byte-identical")
        self.assertNotIn("conflicting rendering", self.read_hub())

    def test_a_later_release_prepends_above_the_previous_one(self):
        self.write_hub(hub_text(OLD_ROW))
        hist.prepend_release_history_row(self.hub, NEW_ROW, NEW_RELEASE)
        self.assertTrue(hist.prepend_release_history_row(self.hub, LATER_ROW, LATER_RELEASE))
        after = self.read_hub()
        for row in (LATER_ROW, NEW_ROW, OLD_ROW):
            self.assertEqual(after.count(row), 1, f"exactly one copy of {row.splitlines()[0]!r}")
        self.assertLess(after.index(LATER_ROW), after.index(NEW_ROW))
        self.assertLess(after.index(NEW_ROW), after.index(OLD_ROW))
        self.assertIn("release_history:\n" + LATER_ROW + NEW_ROW + OLD_ROW, after)

    def test_missing_release_history_field_raises_step_error_and_writes_nothing(self):
        before = self.write_hub(hub_text().replace("release_history:\n", ""))
        with self.assertRaises(hist.StepError) as ctx:
            hist.prepend_release_history_row(self.hub, NEW_ROW, NEW_RELEASE)
        self.assertEqual(ctx.exception.code, 2, "exit-class 2 = vault inconsistency")
        self.assertIn("release_history", ctx.exception.message)
        self.assertEqual(self.read_hub(), before, "a refusal must not touch the file")


class BumpLastReleaseReflected(TempDirCase):
    SHAPES = {
        "double-quoted": '"1.95.0"',
        "single-quoted": "'1.95.0'",
        "null": "null",
        "tilde": "~",
        "bare-unquoted": "1.95.0",  # the shape that exited 2 on 8dd772a0 at v1.93
    }

    def test_every_scalar_shape_is_replaced_by_the_quoted_new_version(self):
        for name, value in self.SHAPES.items():
            with self.subTest(shape=name):
                self.write_hub(hub_text(OLD_ROW, lrr=value))
                hist.bump_last_release_reflected(self.hub, "1.96.0")
                after = self.read_hub()
                self.assertIn('last_release_reflected: "1.96.0"\n', after)
                self.assertEqual(after.count("last_release_reflected:"), 1)
                self.assertEqual(after.count(OLD_ROW), 1, "history untouched by the bump")

    def test_trailing_comment_is_preserved_for_every_scalar_shape(self):
        for name, value in self.SHAPES.items():
            with self.subTest(shape=name):
                old = value + "  # hand-bumped, see note"
                before = self.write_hub(hub_text(OLD_ROW, lrr=old))
                hist.bump_last_release_reflected(self.hub, "1.96.0")
                self.assertEqual(self.read_hub(), before.replace(old, '"1.96.0"  # hand-bumped, see note'))

    def test_missing_field_raises_step_error_and_writes_nothing(self):
        before = self.write_hub(
            hub_text(OLD_ROW).replace('last_release_reflected: "1.95.0"\n', "")
        )
        with self.assertRaises(hist.StepError) as ctx:
            hist.bump_last_release_reflected(self.hub, "1.96.0")
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("last_release_reflected", ctx.exception.message)
        self.assertEqual(self.read_hub(), before)

    def test_only_the_first_occurrence_changes(self):
        # A second field at column 0 in the body: the MULTILINE pattern matches it
        # too, so only `count=1` keeps it out of the write.
        self.write_hub(hub_text(OLD_ROW, tail="\nlast_release_reflected: 1.50.0\n"))
        hist.bump_last_release_reflected(self.hub, "1.96.0")
        after = self.read_hub()
        self.assertEqual(after.count("last_release_reflected:"), 2)
        self.assertEqual(after.count('last_release_reflected: "1.96.0"\n'), 1)
        self.assertIn("last_release_reflected: 1.50.0\n", after, "the deeper one is untouched")
        self.assertLess(
            after.index('last_release_reflected: "1.96.0"'),
            after.index("last_release_reflected: 1.50.0"),
        )


class AppendRegistryRow(TempDirCase):
    def test_non_object_lines_warn_and_survive_both_append_and_retry(self):
        prefix = '\n'.join(json.dumps(value) for value in ([1, 2], None, "text", 3, True)) + '\n'
        self.registry.write_text(prefix, encoding="utf-8")
        row = registry_row(NEW_RELEASE, HUB_UID)
        for expected in (True, False):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(hist.append_registry_row(row, self.registry), expected)
            self.assertEqual(err.getvalue().count("WARN"), 5)
            self.assertIn("non-object", err.getvalue())
            self.assertEqual(self.registry.read_text(encoding="utf-8"),
                             prefix + json.dumps(row, sort_keys=True, separators=(", ", ": ")) + '\n')

    def lines(self) -> list[str]:
        return [ln for ln in self.registry.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def test_first_append_writes_one_parseable_line(self):
        row = registry_row(NEW_RELEASE, HUB_UID)
        self.assertTrue(hist.append_registry_row(row, self.registry))
        self.assertEqual(self.lines(), [json.dumps(row, sort_keys=True, separators=(", ", ": "))])
        self.assertEqual(json.loads(self.lines()[0])["subsystem_uid"], HUB_UID)

    def test_duplicate_pair_with_dedup_appends_nothing(self):
        hist.append_registry_row(registry_row(NEW_RELEASE, HUB_UID, uid="aaaa0001"), self.registry)
        before = self.registry.read_text(encoding="utf-8")
        # Different registry uid, same (release_uid, subsystem_uid) pair.
        dup = registry_row(NEW_RELEASE, HUB_UID, uid="bbbb0002")
        self.assertFalse(hist.append_registry_row(dup, self.registry))
        self.assertEqual(self.registry.read_text(encoding="utf-8"), before)
        self.assertNotIn("bbbb0002", before)

    def test_another_subsystem_of_the_same_release_still_appends(self):
        hist.append_registry_row(registry_row(NEW_RELEASE, HUB_UID), self.registry)
        self.assertTrue(hist.append_registry_row(registry_row(NEW_RELEASE, OTHER_HUB_UID), self.registry))
        subsystems = [json.loads(ln)["subsystem_uid"] for ln in self.lines()]
        self.assertEqual(subsystems, [HUB_UID, OTHER_HUB_UID])

    def test_dedup_false_is_the_documented_escape_hatch(self):
        row = registry_row(NEW_RELEASE, HUB_UID)
        hist.append_registry_row(row, self.registry)
        self.assertTrue(hist.append_registry_row(row, self.registry, dedup=False))
        self.assertEqual(len(self.lines()), 2)
        self.assertEqual(self.lines()[0], self.lines()[1])

    def test_a_malformed_line_is_skipped_over_not_fatal(self):
        good = json.dumps(registry_row(NEW_RELEASE, HUB_UID), sort_keys=True, separators=(", ", ": "))
        self.registry.write_text("this line is not json at all\n" + good + "\n", encoding="utf-8")
        before = self.registry.read_text(encoding="utf-8")
        # The scan must walk past the garbage and still find the duplicate pair.
        self.assertFalse(hist.append_registry_row(registry_row(NEW_RELEASE, HUB_UID), self.registry))
        self.assertEqual(self.registry.read_text(encoding="utf-8"), before)
        # And with no duplicate behind the garbage, the append still lands.
        self.assertTrue(hist.append_registry_row(registry_row(LATER_RELEASE, HUB_UID), self.registry))
        after = self.registry.read_text(encoding="utf-8")
        self.assertTrue(after.startswith("this line is not json at all\n"))
        self.assertEqual(len(self.lines()), 3)


class CausalGuards(TempDirCase):
    """One case per writer that goes RED the moment its guard is deleted.

    Proven by mutation, not by assertion: see the mutation report named in the
    module docstring. Each asserts an exact count, so a second write is a
    failure rather than a benign extra.
    """

    def test_prepend_guard_leaves_exactly_one_row_for_the_release(self):
        self.write_hub(hub_text(OLD_ROW))
        first = hist.prepend_release_history_row(self.hub, NEW_ROW, NEW_RELEASE)
        second = hist.prepend_release_history_row(self.hub, NEW_ROW, NEW_RELEASE)
        after = self.read_hub()
        self.assertEqual((first, second), (True, False))
        self.assertEqual(after.count(f"release_uid: {NEW_RELEASE}\n"), 1)
        self.assertEqual(after.count(NEW_ROW), 1)
        self.assertEqual(after.count("  - release_uid: "), 2, "one new row plus the one older row")

    def test_registry_dedup_leaves_exactly_one_line_for_the_pair(self):
        row = registry_row(NEW_RELEASE, HUB_UID)
        first = hist.append_registry_row(row, self.registry)
        second = hist.append_registry_row(row, self.registry)
        lines = [ln for ln in self.registry.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual((first, second), (True, False))
        self.assertEqual(len(lines), 1)
        pairs = [(json.loads(ln)["release_uid"], json.loads(ln)["subsystem_uid"]) for ln in lines]
        self.assertEqual(pairs, [(NEW_RELEASE, HUB_UID)])

    def test_bump_changes_exactly_one_scalar_per_call(self):
        self.write_hub(hub_text(OLD_ROW, tail="\nlast_release_reflected: 1.50.0\n"))
        hist.bump_last_release_reflected(self.hub, "1.96.0")
        after = self.read_hub()
        self.assertEqual(after.count('last_release_reflected: "1.96.0"'), 1)
        self.assertEqual(after.count("last_release_reflected: 1.50.0"), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
