"""lib/ops_log — the studio-ops union reader's dedupe semantics, pinned.

WHY THIS FILE EXISTS: I got this reader's dedupe wrong TWICE in one hour.

  v1  deduped globally on exact line content. argus-a189 caught it in review:
      two genuinely distinct attention rows written in the same second — same
      runner, same refusal, second-precision stamp — serialise to identical JSON
      and were silently counted as ONE. A reader that loses rows, written into
      the fix for losing rows.

  v2  deduped "across sources, never within one". My own combined-case test
      caught that: `seen_in_earlier_sources` accumulated over every source, so a
      per-writer shard's legitimate duplicates were dropped whenever that content
      had appeared in any earlier file.

  v3  (this) dedupes ONLY the legacy file against the history shard, because that
      is the one and only overlap that exists: literally one file, moved by the
      migration. Two different writer shards holding identical JSON are two
      machines' events, not one row seen twice.

Three wordings of one rule produced three different behaviours, and the first two
read as obviously correct while being wrong in opposite directions. That is what
makes it worth pinning rather than re-deriving.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

VAULT_ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(VAULT_ROOT / "vault" / "tools")]
from lib import ops_log  # noqa: E402

ROW = json.dumps(
    {"at": "2026-09-20T02:00:00Z", "runner": "x", "event": "auto_emit_refused", "result": "same"},
    sort_keys=True,
)


class UnionDedupeScope(unittest.TestCase):
    def studio(self, stack):
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        (root / "vault" / "studio-ops" / "logs").mkdir(parents=True)
        return root

    def setUp(self):
        import contextlib
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = self.studio(self.stack)
        self.ops = self.root / "vault" / "studio-ops"

    def rows(self):
        return ops_log.read_rows(self.root)[0]

    def test_identical_rows_in_ONE_shard_are_distinct_events(self):
        """argus-a189's case, and the one a global dedupe destroys.

        A shard is append-only and single-writer, so a repeated line is a repeated
        EVENT — two refusals in the same second are two facts. This also keeps the
        reader byte-equivalent to `tropo-studio-status.read_jsonl`, which is what
        the migration's parity is measured against.
        """
        (self.ops / "logs" / "aaaa.jsonl").write_text(ROW + "\n" + ROW + "\n")
        self.assertEqual(len(self.rows()), 2,
                         "two identical rows in one shard were collapsed; a reader that "
                         "loses rows is this module's own failure mode")

    def test_the_migration_overlap_counts_once(self):
        """The one real overlap: a straggler `log.jsonl` on a clone that has not
        fetched the migration holds rows the history shard also holds. Same
        physical row, two paths."""
        (self.ops / "log.jsonl").write_text(ROW + "\n")
        (self.ops / "logs" / ops_log.HISTORY_SHARD_NAME).write_text(ROW + "\n")
        self.assertEqual(len(self.rows()), 1,
                         "the migration overlap double-counted a single physical row")

    def test_overlap_and_shard_duplicates_together(self):
        """Both rules at once — the case that caught v2.

        Overlap deduped (1) plus a writer shard's two identical events (2) = 3.
        v2 returned 1 here, because its cross-source set had already seen the line.
        """
        (self.ops / "log.jsonl").write_text(ROW + "\n")
        (self.ops / "logs" / ops_log.HISTORY_SHARD_NAME).write_text(ROW + "\n")
        (self.ops / "logs" / "bbbb.jsonl").write_text(ROW + "\n" + ROW + "\n")
        self.assertEqual(len(self.rows()), 3)

    def test_two_writer_shards_with_identical_content_both_count(self):
        """Different machines, same second, same refusal text. Two events."""
        (self.ops / "logs" / "aaaa.jsonl").write_text(ROW + "\n")
        (self.ops / "logs" / "bbbb.jsonl").write_text(ROW + "\n")
        self.assertEqual(len(self.rows()), 2,
                         "two machines' events were merged into one because their JSON matched")

    def test_a_writer_appends_only_to_its_own_shard(self):
        """The structural claim the whole migration rests on: no writer touches
        another's file, so a merge conflict on the ops log cannot happen."""
        written = ops_log.append_row(self.root, json.loads(ROW), instance="cafebabecafebabe")
        self.assertEqual(written.name, "cafebabecafebabe.jsonl")
        self.assertEqual(written.parent, self.ops / "logs")
        other = ops_log.append_row(self.root, json.loads(ROW), instance="deadbeefdeadbeef")
        self.assertNotEqual(written, other)
        self.assertEqual(len(self.rows()), 2)

    def test_a_fresh_clone_with_no_shards_is_empty_not_an_error(self):
        """A Studio that has never written an ops row has an empty history, which
        is a legitimate state and not a failure to report."""
        rows, bad = ops_log.read_rows(self.root)
        self.assertEqual((rows, bad), ([], 0))

    def test_a_malformed_line_is_counted_not_raised(self):
        """`read_jsonl`'s contract, preserved exactly: decode failures are counted
        so a caller can say how much it could not read."""
        (self.ops / "logs" / "aaaa.jsonl").write_text(ROW + "\nnot json\n")
        rows, bad = ops_log.read_rows(self.root)
        self.assertEqual((len(rows), bad), (1, 1))

    def test_a_non_dict_json_value_is_KEPT(self):
        """Deliberately NOT filtered — see read_rows' docstring. `read_jsonl` keeps
        it, a downstream .get() then raises, and the report reaches
        'FATAL: studio-ops report failed'. That failure mode is pinned by
        test_studio_status_identity_before_floor, and a migration must not quietly
        change it."""
        (self.ops / "logs" / "aaaa.jsonl").write_text("null\n")
        rows, bad = ops_log.read_rows(self.root)
        self.assertEqual((rows, bad), ([None], 0))


#: `open(<something with "log" in its name>, "a")`. Deliberately broad on the
#: FIRST argument and strict on the MODE: a reader must never be reported as a
#: writer, and the allow-list below absorbs legitimate names.
#:
#: ITS LIMIT, STATED RATHER THAN DISCOVERED LATER: a writer that opens a fully
#: opaque variable — `open(target, "a")` with nothing log-shaped in the name —
#: is invisible to any regex census. This catches the shape the real miss had
#: (`open(LOG, "a")`), not every conceivable one. That is why the cut-over's
#: proof is a non-author RUN as well as this check.
_APPEND_TO_A_LOG = re.compile(
    r"""open\(\s*[^,)]*log[^,)]*\s*,\s*['"]a""", re.IGNORECASE)


class EveryStudioOpsWriterIsOnTheShards(unittest.TestCase):
    """The cut-over is only real if no writer is left on the legacy file.

    argus-a190's non-author run on f015935d0982 verified the two-writer rebase
    and history parity, and found ONE WRITER MISSED: `tropo-studio-status.py`
    still appended its `status_check` row with `open(LOG, 'a')`.

    THAT IS THE DEFECT THIS WHOLE TASK EXISTS TO CURE, COMMITTED INSIDE THE
    CURE. I moved the three READS in that file onto one union reader and wrote,
    in its docstring, "three readers of one fact is how they drift apart" — and
    left the single WRITE on `log.jsonl`, which line 35 of that file marks as a
    read source forever.

    WHY IT LOOKED FINE: a row written to the legacy file is still found by the
    union reader today, so nothing broke and no test failed. The sharding exists
    so a rebase tail conflict cannot silently drop a machine's run records — and
    a writer still on the shared file is precisely the one that CAN be dropped.
    The damage is invisible until the day it is not.

    A GREP IS NOT A TEST, so this reads the source rather than trusting a census
    I could run wrong: no module under vault/tools may open the legacy log for
    appending.
    """

    #: Files that may legitimately NAME the legacy path — the shard library
    #: itself (it reads and migrates it) and anything that only reads.
    ALLOWED_TO_NAME = {"ops_log.py", "tropo-ops-log.py", "tropo-studio-status.py",
                       "tropo-fleet-ops-night.py", "event_identity.py",
                       "tropo-boot-run.py"}

    def test_no_tool_appends_to_the_legacy_log(self):
        tools = VAULT_ROOT / "vault" / "tools"
        pattern = _APPEND_TO_A_LOG
        offenders = []
        for path in sorted(tools.rglob("*.py")):
            if "tests" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if "log.jsonl" not in text and "LOG" not in text:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if pattern.search(line):
                    offenders.append(f"{path.relative_to(VAULT_ROOT)}:{number}: {line.strip()}")
        self.assertEqual(
            offenders, [],
            "a studio-ops writer is appending to the legacy single file instead "
            "of its own shard; a rebase tail conflict can drop these rows "
            "silently (f015935d0982):\n  " + "\n  ".join(offenders))

    def test_the_control_this_check_can_actually_fail(self):
        """A census that cannot find a planted offender proves nothing.

        Written because the original cut-over census missed a real site: the
        thing I need to know is not "it returns empty" but "it would not return
        empty if there were one".
        """
        import re
        pattern = _APPEND_TO_A_LOG
        for planted in ("        with open(LOG, 'a') as f:",
                        '    handle = open(ops_log_jsonl_path, "a")'):
            self.assertTrue(pattern.search(planted),
                            f"the census pattern does not match a real offender: {planted!r}")
        self.assertIsNone(pattern.search("    rows = open(LOG).read()"),
                          "the pattern matches a plain READ; it would report "
                          "every reader as a writer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
