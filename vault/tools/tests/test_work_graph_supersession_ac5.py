"""AC5 — Supersession: both directional links or neither.

Slice 2 of the locked graph contract `f015053eb8c7`, acceptance criterion 5,
written FROM THE CONTRACT rather than from the implementation (Metis G138's
standing order, 2026-09-19).

**STATE: (c) — the behaviour was never built.** Argus A184 asked that each AC
name which of three states it is in before code is written, because two of them
produce an identical red and have opposite cures:

  (a) no test class exists — true of all ten slice-2 classes today;
  (b) a test exists and fails because THE CODE IS WRONG — the cure is a fix;
  (c) a test exists and fails because THE BEHAVIOUR WAS NEVER BUILT — the cure
      is a feature.

**These tests are red for reason (c).** `tropo-archive.py` writes exactly one of
the two links (`old.superseded_by = new`, at :291-292) and nothing writes
`new.supersedes = old`. Five separate contract requirements are unimplemented,
not one. Read a failure here as "not built yet", never as "regression".

## What the contract requires (f015053eb8c7 §334, §366, §304)

> For `tropo-archive.py <old> --superseded-by <new>`, resolve both source records
> and establish compatible identities, no self edge, and no new supersession
> cycle. old.superseded_by points to new; new.supersedes points to old. Preserve
> existing predecessor entries if the field already carries a supported list …
> Unsupported multi-predecessor shapes or conflicting existing successor choice
> require explicit caller correction before writes.

> Plain archive changes `state` to archived; it does not set a fictional
> superseded status or invent a successor. Explicit supersession alone writes the
> two directional successor links.

Storage semantics, ruled by argus-a184 2026-09-19 and derivable from the registry:
a predicate WITH a `SCALAR_RELATION_HOMES` entry is **stored**; one without is
derived on read. `supersedes` and `superseded_by` each have their own home, so
both are stored and "both directional links" means two writes into two named
fields — no read-side inversion.

## Which file holds this AC's tests

The locked contract names classes that do not exist for AC4-AC13 (corpus-wide
instance: `f0150fa5a708`), so its stated command for AC5 is not executable.
**AC5's tests live in THIS FILE**, `vault/tools/tests/test_work_graph_supersession_ac5.py`.
Recorded so correcting the locked record is mechanical, per argus-a185.

talos-t85, 2026-09-19.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS)]
# REUSE the proven harness rather than inventing a third. tropo-archive.py hard-
# codes VAULT_ROOT = Path(__file__).resolve().parents[2], so it can only ever act
# on the Studio CONTAINING it -- there is no --studio-root and no env override.
# My first harness set TROPO_STUDIO_ROOT and a cwd, which the tool ignores, so it
# ran against the REAL vault and answered "entry not found". Every refusal test
# went green on that, and one still does: a test that passes because its subject
# looked in the wrong Studio is asserting nothing. ToolStudio copies the tool into
# a throwaway Studio, which is the only way this tool can be tested at all.
from test_archive_restore_uid_shapes import ToolStudio  # noqa: E402


class SupersessionStudio(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = ToolStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.files = self.root / "vault" / "files"

    def entry(self, uid: str, **fields) -> Path:
        path = self.fixture.entry(uid)
        if fields:
            text = path.read_text(encoding="utf-8")
            extra = "".join(f"{k}: {v}\n" for k, v in fields.items())
            text = text.replace("state: active\n", "state: active\n" + extra, 1)
            path.write_text(text, encoding="utf-8")
        return path

    def archive(self, *argv) -> tuple[int, str]:
        proc = self.fixture.tool("tropo-archive.py", *argv)
        out = (proc.stdout or "") + (proc.stderr or "")
        # A crash, or a lookup in the wrong Studio, is never evidence about
        # supersession. Both produced false passes in this file's first draft.
        self.assertNotIn("PyYAML required", out, "the tool did not run at all")
        self.assertNotIn("Traceback", out, f"the tool crashed rather than ruling:\n{out}")
        self.assertNotIn("not found or unreadable", out,
                         f"the tool looked in the wrong Studio:\n{out}")
        return proc.returncode, out

    def assertRefused(self, code: int, out: str, *, because: str) -> None:
        """A refusal must be a DECISION, not an accident: non-zero AND a message
        that names the reason. Without the second half, any crash passes."""
        self.assertNotEqual(code, 0, f"accepted when it should have refused:\n{out}")
        self.assertRegex(
            out.lower(), because,
            f"refused, but not for the stated reason -- the message must name it:\n{out}")

    def fm(self, uid: str) -> str:
        return (self.files / f"{uid}.md").read_text(encoding="utf-8")


class Supersession(SupersessionStudio):
    """AC5. Each test names the contract clause it enforces."""

    OLD = "f015aa00aa00"
    NEW = "f015bb00bb00"

    def test_both_directional_links_are_written(self):
        """§334: old.superseded_by -> new AND new.supersedes -> old.

        This is the whole claim. Today only the first is written.
        """
        self.entry(self.OLD)
        self.entry(self.NEW)
        code, out = self.archive(self.OLD, "--reason", "superseded", "--actor", "test",
                                 "--superseded-by", self.NEW)
        self.assertEqual(code, 0, out)
        self.assertIn(f"superseded_by: {self.NEW}", self.fm(self.OLD),
                      "forward link missing on the superseded record")
        self.assertIn(f"supersedes: {self.OLD}", self.fm(self.NEW),
                      "REVERSE LINK NEVER WRITTEN — the successor does not know it "
                      "supersedes anything. 'Both directional links or neither' is "
                      "currently 'one'.")

    def test_a_self_edge_is_refused_and_writes_nothing(self):
        """§334: no self edge."""
        self.entry(self.OLD)
        before = self.fm(self.OLD)
        code, out = self.archive(self.OLD, "--reason", "self", "--actor", "test",
                                 "--superseded-by", self.OLD)
        self.assertRefused(code, out, because=r"self|same record|itself")
        self.assertEqual(self.fm(self.OLD), before, "refused, but the record changed")

    def test_an_unresolvable_successor_is_refused(self):
        """§334: 'resolve both source records'. A well-shaped UID that resolves
        to no record is not a resolved record — today only the SHAPE is checked
        (tropo-archive.py:284), so a supersession can point at nothing."""
        self.entry(self.OLD)
        code, out = self.archive(self.OLD, "--reason", "ghost", "--actor", "test",
                                 "--superseded-by", "f015ffffffff")
        self.assertRefused(code, out, because=r"resolve|not found|no record|unknown")

    def test_a_supersession_cycle_is_refused(self):
        """§334: no new supersession cycle. A -> B then B -> A."""
        self.entry(self.OLD)
        self.entry(self.NEW)
        code, _ = self.archive(self.OLD, "--reason", "first", "--actor", "test",
                               "--superseded-by", self.NEW)
        self.assertEqual(code, 0)
        code, out = self.archive(self.NEW, "--reason", "cycle", "--actor", "test",
                                 "--superseded-by", self.OLD)
        self.assertRefused(code, out, because=r"cycle|circular")

    def test_a_conflicting_existing_successor_requires_caller_correction(self):
        """§334: 'conflicting existing successor choice require explicit caller
        correction before writes' — silently overwriting a different successor
        loses the prior relation."""
        third = "f015cc00cc00"
        self.entry(self.OLD, superseded_by=self.NEW)
        self.entry(self.NEW)
        self.entry(third)
        code, out = self.archive(self.OLD, "--reason", "conflict", "--actor", "test",
                                 "--superseded-by", third)
        self.assertRefused(code, out, because=r"conflict|existing successor|already superseded")

    def test_plain_archive_invents_no_successor(self):
        """§366: plain archive changes state and must NOT invent a successor.

        NOTE: this one is expected to PASS today. It is here because the AC is
        'both links or NEITHER' — the neither half is real and already correct,
        and a suite that only asserts the broken half cannot tell a regression
        here from the existing gap.
        """
        self.entry(self.OLD)
        code, out = self.archive(self.OLD, "--reason", "plain", "--actor", "test")
        self.assertEqual(code, 0, out)
        text = self.fm(self.OLD)
        self.assertIn("state: archived", text)
        self.assertNotIn("superseded_by:", text,
                         "plain archive invented a successor")


if __name__ == "__main__":
    unittest.main(verbosity=2)
