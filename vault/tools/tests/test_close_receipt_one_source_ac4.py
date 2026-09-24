"""AC4 (part 1) — one canonical receipt name, one reader, both producers.

Graph contract `f015053eb8c7` AC4 — *"Both close producers reuse one canonical
receipt"* — and finding `f015d02b8a7e`.

## What this covers, and what it deliberately does not

Argus A185 split AC4's cure in two:

- **(a) the shared constant and the shared reader — do it regardless.** Correct
  under either answer to the reachability question. **That is this file.**
- **(b) wiring a uniqueness guard into the runtime producer — waits.** If a
  second close turns out to be unreachable upstream, a guard there is dead code
  that looks like protection: a declared primitive with no demonstrated caller,
  added by a cure written to remove exactly that family. The runtime harness
  (AC4 part 2, with AC11–AC13) settles reachability first.

So there is **no assertion here that a second receipt is refused**. That claim
is not yet earned, and writing a test for it now would be asserting a behaviour
whose triggering condition nobody has observed.

## Before

| site | role | before |
|---|---|---|
| `tropo-close-dev.py` | producer | hardcoded the literal; only uniqueness guard, **inline** |
| `9e7003b1.py` | producer | hardcoded the literal; no guard |
| `tropo-lock-release-plan.py` | consumer | **defined** `CANONICAL_RECEIPT_KIND`, used only there |

The constant was owned by the reader; both writers spelled it out independently;
the rule lived in one producer with no way for the other to call it.

talos-t85, 2026-09-19.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parents[3]
TOOLS = VAULT_ROOT / "vault" / "tools"
sys.path[:0] = [str(TOOLS)]
from lib import close_receipt  # noqa: E402


def _journal(folder: Path, *events: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / close_receipt.RUN_JOURNAL_NAME
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def _receipt(sha: str = "a" * 40, **over) -> dict:
    data = {"receipt_kind": close_receipt.CANONICAL_RECEIPT_KIND,
            "tested_commit_sha": sha}
    data.update(over)
    return {"event": close_receipt.CLOSE_EVENT, "actor": "test", "data": data}


class TheSharedReader(unittest.TestCase):
    """The reader both producers can now call."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.run = Path(self._tmp.name) / "run-folder"

    def test_finds_a_canonical_receipt(self):
        _journal(self.run, _receipt())
        found = close_receipt.find_canonical_receipt(self.run)
        self.assertIsNotNone(found)
        self.assertEqual(close_receipt.receipt_tested_sha(found), "a" * 40)

    def test_absent_journal_is_absence_not_an_error(self):
        """A run that has not closed has nothing to find. Raising here would
        make 'never closed' indistinguishable from 'unreadable'."""
        self.assertIsNone(close_receipt.find_canonical_receipt(self.run / "nope"))

    def test_a_dev_closed_line_that_does_not_declare_itself_is_not_a_receipt(self):
        """The bare `{"event": "dev_closed"}` shape the first fan-in accepted —
        trivial to forge, impossible to cross-check. It must not match."""
        _journal(self.run, {"event": "dev_closed", "data": {"tested_sha": "b" * 40}})
        self.assertIsNone(close_receipt.find_canonical_receipt(self.run))

    def test_a_torn_final_line_never_hides_an_existing_receipt(self):
        """Journals are append-only and a crash can tear the last write. The
        native closer tolerated that; extracting a helper must not quietly
        tighten close semantics."""
        path = _journal(self.run, _receipt())
        with path.open("a", encoding="utf-8") as handle:
            handle.write('{"event": "dev_closed", "data": {"receipt_kind": "canon')
        self.assertIsNotNone(close_receipt.find_canonical_receipt(self.run))

    def test_either_recorded_sha_spelling_reads(self):
        """`tested_commit_sha` and `tested_sha` are both written, by the same
        producers, into the same receipt. A reader should not have to know."""
        _journal(self.run, _receipt(tested_commit_sha=None, tested_sha="c" * 40))
        self.assertEqual(
            close_receipt.receipt_tested_sha(close_receipt.find_canonical_receipt(self.run)),
            "c" * 40)


class OneDeclaredSource(unittest.TestCase):
    """The parity assertion: the literal must not reappear beside the constant.

    This is the test that keeps the cure from decaying. Extracting a shared
    constant fixes the state; only a reader that re-checks keeps it fixed —
    which is the same lesson as `f0159e461f5d`, applied to a different fact.
    """

    PRODUCERS_AND_CONSUMER = ("tropo-close-dev.py", "9e7003b1.py",
                              "tropo-lock-release-plan.py")

    def test_the_reader_is_looking_at_real_files(self):
        """GREEN CONTROL. Without it, a typo in a filename turns the assertion
        below into a scan of nothing, which passes."""
        for name in self.PRODUCERS_AND_CONSUMER:
            with self.subTest(name=name):
                self.assertTrue((TOOLS / name).is_file(), f"missing: {name}")
                self.assertGreater(len((TOOLS / name).read_text(errors="replace")), 500)

    def test_no_producer_or_consumer_hardcodes_the_literal(self):
        offenders = []
        for name in self.PRODUCERS_AND_CONSUMER:
            text = (TOOLS / name).read_text(encoding="utf-8", errors="replace")
            if f'"{close_receipt.CANONICAL_RECEIPT_KIND}"' in text:
                offenders.append(name)
        self.assertFalse(
            offenders,
            f"{offenders} spell the canonical receipt kind out instead of importing "
            "close_receipt.CANONICAL_RECEIPT_KIND — that is how the two producers "
            "and the consumer drifted apart in the first place")

    def test_the_constant_has_exactly_one_definition_in_the_tree(self):
        definitions = []
        for path in sorted(TOOLS.rglob("*.py")):
            if "tests" in path.parts:
                continue
            if f'CANONICAL_RECEIPT_KIND = "{close_receipt.CANONICAL_RECEIPT_KIND}"' in \
                    path.read_text(encoding="utf-8", errors="replace"):
                definitions.append(path.relative_to(VAULT_ROOT).as_posix())
        self.assertEqual(
            definitions, ["vault/tools/lib/close_receipt.py"],
            f"the canonical receipt kind is defined in {len(definitions)} places: "
            f"{definitions}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
