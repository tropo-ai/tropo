#!/usr/bin/env python3
"""v1.91 S2 AC1 (3fb41c99) — exactly one writer per declared release event.

Red baseline (2026-08-23, pre-split): tropo.release.package_frozen carries TWO
shipped writers (tropo-build-release.py stage6 + tropo-freeze-release-
candidate.py) and three declared events carry none (fire_authorized,
orchestrator_invoked, scope_locked). The split lands: the build emits
candidate_built (bytes-produced), the freeze tool is package_frozen's one
writer (evidence-bound).

Writer detection is line-level, not file-level: a writer is a line that
references the event AND sits within a small window of an append/write/make_
event call. A file can be a reader of one event and the writer of another
(the freeze tool reads candidate_built and writes package_frozen) —
file-level counting would call that file a writer of both.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parent.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib.event_writers import emit_sites  # the ONE shared resolver

sys.modules.setdefault("release_events_for_test",
                       __import__("types").ModuleType("release_events_for_test"))
_spec = importlib.util.spec_from_file_location(
    "release_events_for_test", TOOLS / "lib" / "release_events.py")
_mod = importlib.util.module_from_spec(_spec)
sys.modules["release_events_for_test"] = _mod
_spec.loader.exec_module(_mod)
RELEASE_EVENTS = _mod.RELEASE_EVENTS

def _emit_sites(event_name):
    return emit_sites(event_name, STUDIO)


class OneWriterPerDeclaredEvent(unittest.TestCase):
    """f015c03beeed: this file was a plain-assert SCRIPT, so the harness read it
    `RED 0 | non-zero exit, no unittest summary found` on every run this Studio
    has recorded — never as anything but a pre-existing red. A suite nobody can
    read is a contract nobody enforces: a real second writer added tomorrow
    would change nothing anyone looks at.
    """

    def test_writer_cardinality_matches_declaration(self) -> None:
        """One where the contract declares one; many only where it declares many.

        AC1 as originally written asserted exactly-one for EVERY declared event, and
        talos-t48 found that it over-binds: saga_intent, saga_observed and
        verification_receipt are library primitives with many honest call sites. The
        cure is `writers_expected` on EventContract, accepted by argus-a154 with a
        bound — `engine-many` is legitimate ONLY when every writer emits through one
        shared authorship path. That bound is enforced by the reviewer at declaration
        time, not here; what this asserts is that the DECLARATION and the TREE agree.

        Why that is still a real gate: an event declared `one` that grows a second
        writer is the package_frozen defect returning, and this turns RED the moment
        it does.
        """
        failures = []
        for event_name in sorted(RELEASE_EVENTS):
            expected = getattr(RELEASE_EVENTS[event_name], "writers_expected", "one")
            sites = _emit_sites(event_name)
            detail = "; ".join(f"{f}:{n}" for f, n in sites)
            if expected == "historical":
                # A DECLARED no-writer: AC9 removed the emit paths for fire_authorized and
                # verify_only_invoked, and their contracts stay so journals already carrying
                # those rows keep parsing and authorizing. The assertion flips rather than
                # lifting — a writer coming back must turn this red, or "historical" becomes
                # the hole every orphaned event escapes through.
                if sites:
                    failures.append(f"{event_name}: declared writers_expected=historical "
                                    f"(no writer, by design) but has {len(sites)} writer(s) "
                                    f"({detail}) — a writer returned, or the declaration is "
                                    f"wrong")
            elif len(sites) == 0:
                failures.append(f"{event_name}: NO writer in the shipped tree — "
                                f"declared vocabulary that cannot be emitted "
                                f"(the AC2 class). If the writer was removed on purpose, "
                                f"declare writers='historical' rather than deleting the "
                                f"contract that historical journals still parse against")
            elif expected == "one" and len(sites) > 1:
                failures.append(f"{event_name}: declared writers_expected=one but has "
                                f"{len(sites)} writers ({detail}) — one event, one "
                                f"assertion, one writer")
            elif expected == "engine-many" and len(sites) < 2:
                failures.append(f"{event_name}: declared writers_expected=engine-many "
                                f"but has {len(sites)} writer(s) — a single-writer event "
                                f"must not claim the many-writer carve-out")
        assert not failures, "\n".join(failures)


    def test_the_split_is_anchored_on_a_writer_the_DELETION_KEEPS(self) -> None:
        """The v1.90 overload stays split — anchored on a tool that survives.

        FALSIFIED BY argus-a190 ON A LANDING PREVIEW, before the landing, which is
        the whole reason I stated the prediction in writing. This test used to
        assert "the freeze tool must be package_frozen's writer", and
        `f015578a82ba` DELETES tropo-freeze-release-candidate.py. On the resolved
        preview the suite was 6 of 7, failing here with `got set()` — a
        known-positive that pins a deleted tool's EXISTENCE, which is A189's own
        finding from the night before, now found inside the census's own suite.

        It passed on main and would have passed every run until the moment it
        mattered, because on main the freeze tool still exists. That is exactly
        how it got past me.

        The bytes-produced anchor moves to `tropo-build-release.py`, which the
        deletion KEEPS. The half of the split that survives the deletion is the
        half worth pinning: the build must never write the evidence-bound event,
        and that is true before the landing and after it.
        """
        build = _emit_sites("tropo.release.candidate_built")
        build_files = {f for f, _ in build}
        self.assertTrue(
            any("tropo-build-release.py" in f for f in build_files),
            f"the build must be candidate_built's writer (bytes-produced); got {build_files}")

        frozen_files = {f for f, _ in _emit_sites("tropo.release.package_frozen")}
        self.assertFalse(
            any("tropo-build-release.py" in f for f in frozen_files),
            "the build writes package_frozen — the v1.90 overload is not split")

    def test_package_frozen_agrees_with_its_OWN_DECLARATION(self) -> None:
        """Evidence-bound, asserted against the contract rather than a filename.

        argus-a190 asked for "package_frozen reads as writers='historical' with
        zero sites rather than one". Written unconditionally that is red on main
        today, where the freeze tool still exists and the event is still declared
        `one` — so it reads the DECLARATION and requires the tree to match it,
        which is this suite's own stated philosophy ("what this asserts is that
        the DECLARATION and the TREE agree") and is correct on both sides of the
        landing.

        After the landing the declaration IS `historical`, so this becomes
        exactly the zero-sites assertion he asked for — and a writer coming back
        turns it red, which is the hole `historical` would otherwise open.
        """
        declared = getattr(RELEASE_EVENTS["tropo.release.package_frozen"],
                           "writers_expected", "one")
        sites = _emit_sites("tropo.release.package_frozen")
        if declared == "historical":
            self.assertEqual(
                sites, [],
                f"package_frozen is declared historical (no writer, by design) and "
                f"has {len(sites)}: {sites}. A writer returned, or the declaration "
                f"is wrong")
        else:
            self.assertEqual(
                len(sites), 1,
                f"package_frozen is declared {declared!r} and has {len(sites)} "
                f"writer(s): {sites}")
            self.assertTrue(
                any("freeze" in f for f, _ in sites),
                f"the evidence-bound writer is not the freeze tool: {sites}")


class TheCensusCountsEMITSNotMENTIONS(unittest.TestCase):
    """f015c03beeed's control pair, per the crew rule f015c84ac47e.

    THE DEFECT: `6342d0ca.py:476` counted as a writer of
    `tropo.release.published`. It is
    `notes.append(f"[WARN] ... no tropo.release.published event on the bus ...")`
    — a READER appending a warning about the event's ABSENCE. The census matched
    a name in prose and called it an emit site, inside the instrument whose
    entire job is counting writers. "A grep is not a measurement", in the one
    place that should never need to learn it twice.

    Both directions, on a planted tree, because a census that cannot be made to
    miss and cannot be made to fire proves nothing either way.
    """

    def _studio(self, body: str):
        import tempfile
        tmp = tempfile.TemporaryDirectory(prefix="one-writer-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "vault" / "tools" / "lib").mkdir(parents=True)
        (root / "vault" / "tools" / "planted.py").write_text(body, encoding="utf-8")
        return root

    def test_a_WARN_string_naming_the_event_is_NOT_a_writer(self):
        root = self._studio(
            "notes = []\n"
            "def check():\n"
            "    notes.append(\n"
            "        f'[WARN] no tropo.release.published event on the bus for '\n"
            "        f'this version; shipped_at recorded null'\n"
            "    )\n")
        sites = emit_sites("tropo.release.published", root)
        self.assertEqual(
            sites, [],
            f"a reader's WARN string was counted as an emit site: {sites}")

    def test_a_REAL_second_emit_IS_counted(self):
        """The half that keeps the gate a gate.

        A cure that simply stopped counting things would also pass the test
        above, and the one-writer contract would be unenforced in a quieter way.
        """
        root = self._studio(
            "def go(emitter):\n"
            "    emitter.emit('tropo.release.published', {'version': '1.0.0'})\n")
        sites = emit_sites("tropo.release.published", root)
        self.assertEqual(len(sites), 1, f"a real emit call was not counted: {sites}")
        self.assertEqual(sites[0][1], 2, sites)

    def test_a_journal_dict_with_the_event_IS_counted(self):
        """The door that a call-name-only rule missed — measured, not guessed.

        My first AST cut matched callee names alone and dropped package_frozen
        from one writer to ZERO, because the freeze tool emits by writing
        `{"event": "tropo.release.package_frozen", ...}` into a run journal.
        Trading a false positive for a false negative is the worse bargain.
        """
        root = self._studio(
            "import json\n"
            "def go(handle):\n"
            "    handle.write(json.dumps({\n"
            "        'event': 'tropo.release.package_frozen',\n"
            "        'ts': 'now',\n"
            "    }))\n")
        self.assertEqual(len(emit_sites("tropo.release.package_frozen", root)), 1)

    def test_a_COMPARISON_against_the_event_is_a_read(self):
        """Readers loop over journals comparing the event name. Not writers."""
        root = self._studio(
            "def seen(entries):\n"
            "    return [e for e in entries\n"
            "            if e.get('event') == 'tropo.release.published']\n")
        self.assertEqual(emit_sites("tropo.release.published", root), [])

    def test_an_unparseable_file_is_NAMED_not_silently_skipped(self):
        """A skipped file could hide a writer, and this function answers a
        CARDINALITY: "I could not read one of the files" and "there is one
        writer" must not print alike."""
        root = self._studio("def broken(:\n    pass\n")
        skipped = []
        emit_sites("tropo.release.published", root, skipped=skipped)
        self.assertTrue(skipped, "an unparseable file was dropped in silence")
        self.assertIn("planted.py", skipped[0])


if __name__ == "__main__":
    unittest.main()
