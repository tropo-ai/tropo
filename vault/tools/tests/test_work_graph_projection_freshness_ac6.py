"""AC6 — projection freshness reported truthfully, no invented success.

Slice 2 of the locked graph contract `f015053eb8c7`, acceptance criterion 6,
written FROM THE CONTRACT rather than from the implementation.

> **§322:** After committed source writes, refresh the affected UIDs through the
> existing index helper. **Source success is not undone because projection
> refresh failed: report source-committed/index-stale with the exact bounded
> repair command.**

> **§190:** Every supported producer reports graph projection freshness
> truthfully and survives interrupted source/index updates without inventing
> success.

## STATE, per producer — measured at each call site, not grepped

The first survey I ran was a regex sweep and it was wrong about two of the five.
Every row below was settled by reading the call site.

| producer | state |
|---|---|
| `tropo-roadmap.py` | **correct**, by a different route: `freshen_many` is ONE transaction, so source and projection land together or neither does. There is no stale state to report because it is unrepresentable. Its non-transactional half (`render_board`) prints the contract's shape verbatim: the placement IS committed, plus the re-run command. |
| `tropo-lock-dev-spec.py` | **correct** — refreshes, reports stale, names the command. |
| `tropo-archive.py` | **correct except one silent path**, fixed here: a missing rebuild script took a bare `return` while the docstring four lines above promised "loud on failure". |
| `tropo-close-dev.py` | **cause (b), in scope.** Writes governed source in five places and has ZERO index references of any spelling. |
| `9e7003b1.py` (runtime close) | same — no refresh. |
| `tropo-restore.py` | **out of scope** (argus-a185: not in this contract's 35 `committed_substrate` targets, not among the four producers §282 names). Filed separately; it belongs to `98b9610a`. |

**"Owned elsewhere" was checked, not assumed.** No production caller invokes
`tropo-close-dev.py` and then refreshes — the only references outside its own
tests are a comment in `tropo-lock-dev-spec.py` and the spec text. The runtime
closer has no index reference either. So the close path's projection is not
delegated; it is absent.

## Which file holds this AC's tests

The locked contract's AC6 command is
`python3 -B vault/tools/tests/test_work_graph_readers.py ProjectionRecovery -v`.
**That class has never existed in any commit** (argus-a185, `git log -S` across
all history), so the command has never been executable — a loader error that
reads as a failing test. Corpus-wide instance: `f0150fa5a708`.

**AC6's tests live in THIS FILE**, `vault/tools/tests/test_work_graph_projection_freshness_ac6.py`.
Recorded here so correcting the locked record is mechanical rather than a
rediscovery, per argus-a185's request.

talos-t85, 2026-09-19.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parents[3]
TOOLS = VAULT_ROOT / "vault" / "tools"
TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS)]
from test_archive_restore_uid_shapes import ToolStudio  # noqa: E402


class ArchiveFreshnessIsLoud(unittest.TestCase):
    """AC6 for the producer the other four are meant to copy."""

    UID = "f015dd00dd00"

    def setUp(self) -> None:
        self.fixture = ToolStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root

    def test_the_harness_reaches_the_tool(self):
        """THE GREEN CONTROL. Without it, every red below is indistinguishable
        from a harness that never invoked anything. This suite's first draft for
        AC5 produced exactly that failure three separate ways."""
        self.fixture.entry(self.UID)
        proc = self.fixture.tool("tropo-archive.py", self.UID,
                                 "--reason", "control", "--actor", "test")
        out = (proc.stdout or "") + (proc.stderr or "")
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("[DONE]", out, "the archive tool did not run to completion")
        self.assertIn("state: archived",
                      (self.root / "vault" / "files" / f"{self.UID}.md").read_text(encoding="utf-8"))

    def test_a_missing_rebuild_tool_is_reported_not_swallowed(self):
        """§322 + the function's own docstring promise of 'loud on failure'.

        ToolStudio installs a stub rebuild tool; removing it is the real-world
        case of a Studio missing that tool. The archive must still succeed AND
        must say the index was not refreshed, with the repair command.
        """
        self.fixture.entry(self.UID)
        (self.root / "vault" / "tools" / "tropo-rebuild-index.py").unlink()
        proc = self.fixture.tool("tropo-archive.py", self.UID,
                                 "--reason", "missing-rebuild", "--actor", "test")
        out = (proc.stdout or "") + (proc.stderr or "")
        self.assertEqual(proc.returncode, 0,
                         f"source success must not be undone by a refresh problem:\n{out}")
        self.assertIn("[DONE]", out, "the archive itself must still succeed")
        self.assertRegex(
            out, r"(?i)not refreshed|index is stale|index-stale",
            f"SILENT: the index was not refreshed and nothing said so:\n{out}")
        self.assertIn(
            "tropo-rebuild-index.py --only", out,
            "the report must name the exact bounded repair command, per §322")


class CloseProducersRefreshTheirProjection(unittest.TestCase):
    """AC6 cause (b), in scope. Source-level assertions: driving the real close
    needs the runtime harness, which is the AC4+AC11-13 job. These assert the
    thing that can be asserted without it — that a refresh exists at all."""

    REFRESH = re.compile(r"rebuild-index|rebuild_index|freshen")

    def _refreshes(self, name: str) -> bool:
        """Boolean, not assertRegex: assertRegex prints the whole haystack, and
        these producers are thousands of lines. A failure should name the file,
        not paste it."""
        return bool(self.REFRESH.search(
            (TOOLS / name).read_text(encoding="utf-8", errors="replace")))

    def test_the_readers_find_the_known_good_producers(self):
        """GREEN CONTROL for this class: the same reader must SEE the producers
        that do refresh. If it cannot, a red below means 'my regex is broken',
        not 'the producer is missing a refresh' — the two states this whole
        contract exists to keep apart."""
        for name in ("tropo-archive.py", "tropo-lock-dev-spec.py", "tropo-roadmap.py"):
            with self.subTest(producer=name):
                self.assertTrue(self._refreshes(name),
                                f"{name} refreshes, but this reader cannot see it")

    def test_native_closer_refreshes_the_projection(self):
        """§322 — a producer that never refreshes cannot report freshness
        truthfully. Not delegated: no production caller refreshes after it."""
        self.assertTrue(
            self._refreshes("tropo-close-dev.py"),
            "tropo-close-dev.py writes governed source in five places and has NO "
            "index refresh of any spelling. Nothing downstream does it either.")

    def test_runtime_closer_refreshes_the_projection(self):
        self.assertTrue(
            self._refreshes("9e7003b1.py"),
            "the runtime close weld writes source and never refreshes the projection")


class CloseRefreshReportsTruthfully(unittest.TestCase):
    """The close's refresh, exercised as BEHAVIOUR rather than as a string.

    The source-level assertions above went green the moment the word
    "rebuild-index" appeared in the file — which cannot distinguish a wired
    refresh from a mention in a comment. These call the function.
    """

    def setUp(self) -> None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_ac6_close_dev", TOOLS / "tropo-close-dev.py")
        self.mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.mod
        spec.loader.exec_module(self.mod)

    def test_no_uids_is_silent(self):
        """Nothing written, nothing to say. Guards against a warn on every close."""
        self.assertEqual(self.mod._freshen_index_best_effort([]), [])
        self.assertEqual(self.mod._freshen_index_best_effort([None, ""]), [])

    def test_a_missing_rebuild_tool_reports_stale_and_the_repair_command(self):
        """§322. Points the module at a Studio with no rebuild tool."""
        original = self.mod.STUDIO
        try:
            import tempfile
            with tempfile.TemporaryDirectory() as d:
                self.mod.STUDIO = Path(d)
                warn = self.mod._freshen_index_best_effort(["f015aa00aa00"])
            self.assertEqual(len(warn), 1, warn)
            self.assertRegex(warn[0], r"(?i)index NOT refreshed|index is stale|index-stale")
            self.assertIn("tropo-rebuild-index.py --only", warn[0],
                          "the warn must name the exact bounded repair command")
        finally:
            self.mod.STUDIO = original

    def test_a_failing_rebuild_reports_source_committed_and_does_not_raise(self):
        """The close must survive it: warns, never throws, never undoes."""
        import tempfile
        original = self.mod.STUDIO
        try:
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                tools = root / "vault" / "tools"
                tools.mkdir(parents=True)
                (tools / "tropo-rebuild-index.py").write_text(
                    "import sys\nsys.stderr.write('REFUSAL: planted\\n')\nsys.exit(1)\n",
                    encoding="utf-8")
                self.mod.STUDIO = root
                warn = self.mod._freshen_index_best_effort(["f015aa00aa00"])
            self.assertEqual(len(warn), 1, warn)
            self.assertIn("source-committed / index-stale", warn[0])
            self.assertIn("REFUSAL: planted", warn[0],
                          "the underlying diagnostic must survive into the warn")
            self.assertIn("tropo-rebuild-index.py --only f015aa00aa00", warn[0])
        finally:
            self.mod.STUDIO = original

    def test_the_runtime_close_actually_calls_the_shared_refresh(self):
        """The runtime's half of "a function nobody calls" — added by the author of
        the cure, because the cure could otherwise be string-deep.

        AC6's red for the runtime was a SOURCE REGEX (`rebuild-index|rebuild_index|
        freshen` in 9e7003b1.py). Any change that merely mentions the word turns it
        green, including a comment. talos-t87 wrote the cure and then wrote this,
        because "my change contains the word the test greps for" is not evidence
        that a projection is refreshed.

        This asserts the wiring the regex cannot see: the runtime's terminal
        projection resolves the SHARED helper and calls it, rather than carrying a
        copy of the warn text or naming it in prose.
        """
        src = (TOOLS / "9e7003b1.py").read_text(encoding="utf-8")
        self.assertIn("def project_run_terminal(", src,
                      "the runtime has no extracted terminal projection; §376's one "
                      "receipt-bound projection is back to being inline in one route")
        self.assertIn("projection_refresh", src,
                      "the runtime does not resolve the shared refresh helper")
        self.assertIn(".freshen(", src,
                      "the runtime names the refresh module but never calls it — the "
                      "declared-primitive-with-no-caller family this contract is for")
        # And it must not have grown its own copy of the warn text.
        self.assertNotIn("source-committed / index-stale — index freshen failed", src,
                         "the runtime carries a COPY of the shared warn text; one fact, "
                         "two spellings, and they will drift")

    def test_the_close_actually_calls_it(self):
        """A function nobody calls is the defect this contract is named for."""
        src = (TOOLS / "tropo-close-dev.py").read_text(encoding="utf-8")
        # assertTrue, not assertIn: assertIn pastes the whole 8,000-character
        # haystack into the failure. A failure should name the file, not print it.
        self.assertTrue("warn += _freshen_index_best_effort(" in src,
                        "tropo-close-dev.py defines _freshen_index_best_effort but "
                        "never calls it — a declared primitive with no caller, which "
                        "is the family this contract exists to close")


if __name__ == "__main__":
    unittest.main(verbosity=2)
