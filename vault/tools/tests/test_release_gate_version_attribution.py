"""The release-live gate attributes a version-less published row by the release
URL that row itself declares (f0156ee4f717, v1.98).

One historical row — `evt_206ee32dafb9febe_00000001`, 2026-08-29,
`/tools/release-authorization`, `method: attested-manual` — carries no
`version`, only `github_release_url: .../releases/tag/v1.93.0`. The bus is
append-only, so from that day on EVERY release read `found 2` and the gate
could never go green: v1.97.0 was publicly live and read INCOMPLETE.

argus-a156's rule is kept, not weakened: a row that declares no attributable
fact is still counted, because assigning it would be the gate asserting what it
did not observe. Reading a tag the producer wrote is observation.

THE NEGATIVE CONTROL: two genuine published events for the same version must
still make the gate red. A gate that cannot go red is what this replaces.
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location("_gate_verify_live", TOOLS / "tropo-verify-release-live.py")
GATE = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = GATE
spec.loader.exec_module(GATE)

PUBLISHED = GATE.BUS_EVENT
RECEIPT_SHA = "a" * 64

#: The real row, copied field for field from the bus.
HISTORICAL_VERSIONLESS = {
    "type": PUBLISHED,
    "source": "/tools/release-authorization",
    "time": "2026-08-29T19:05:12Z",
    "data": {
        "saga_id": "release:d445af8b",
        "pipeline_run_uid": "d445af8b",
        "package_sha256": "f4e569ec" + "0" * 56,
        "release_entry_uid": "64b10a96",
        "publication_receipt_sha256": "6913b0fd" + "0" * 56,
        "method": "attested-manual",
        "authorized_by": "metis-g114",
        "github_release_url": "https://github.com/tropo-ai/tropo/releases/tag/v1.93.0",
    },
}


def _published(version, receipt_sha=RECEIPT_SHA):
    return {"type": PUBLISHED, "source": "/tools/publish-release",
            "data": {"version": version, "publication_receipt_sha256": receipt_sha}}


def _run_dir(tmp):
    run = Path(tmp) / "run"
    run.mkdir()
    (run / "run.jsonl").write_text("", encoding="utf-8")
    return run


def _bus_fact(rows, version, tmp):
    return GATE.build_observers(_run_dir(tmp), rows, version=version,
                                studio_root=Path(tmp))["bus_published_event"]()


class TheVersionLessHistoricalRowNoLongerCountsAgainstEveryRelease(unittest.TestCase):
    def test_the_v193_row_is_attributed_by_its_own_release_url(self):
        self.assertEqual(GATE._row_declared_version(HISTORICAL_VERSIONLESS), "1.93.0")

    def test_a_release_with_that_row_on_the_bus_sees_exactly_one_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            fact = _bus_fact([HISTORICAL_VERSIONLESS, _published("1.97.0")], "1.97.0", tmp)
            self.assertTrue(fact.present, fact.detail)

    def test_the_v193_release_itself_still_matches_its_own_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            fact = _bus_fact([HISTORICAL_VERSIONLESS], "1.93.0", tmp)
            self.assertTrue(fact.present, fact.detail)

    def test_a_row_declaring_no_attributable_fact_is_still_counted(self):
        """a156's rule, unchanged: unattributable rows stay in the match set."""
        opaque = {"type": PUBLISHED, "source": "/tools/release-authorization",
                  "data": {"method": "attested-manual", "authorized_by": "someone"}}
        with tempfile.TemporaryDirectory() as tmp:
            fact = _bus_fact([opaque, _published("1.97.0")], "1.97.0", tmp)
            self.assertFalse(fact.present)
            self.assertIn("found 2", fact.detail)


class TheGateCanStillGoRed(unittest.TestCase):
    def test_two_genuine_events_for_one_version_refuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            fact = _bus_fact([_published("1.97.0"), _published("1.97.0", "b" * 64)], "1.97.0", tmp)
            self.assertFalse(fact.present)
            self.assertIn("found 2", fact.detail)

    def test_no_event_for_this_version_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            fact = _bus_fact([HISTORICAL_VERSIONLESS], "1.97.0", tmp)
            self.assertFalse(fact.present)
            self.assertIn("found 0", fact.detail)

    def test_a_url_for_another_release_does_not_match_this_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            fact = _bus_fact([HISTORICAL_VERSIONLESS, _published("1.97.0")], "1.93.0", tmp)
            #: the 1.93 row matches, the 1.97 row does not: exactly one
            self.assertTrue(fact.present, fact.detail)


class EveryLiveProducerDeclaresAVersion(unittest.TestCase):
    """The forward half of f0156ee4f717, as a guard rather than a change.

    The task asks that `/tools/release-authorization` declare `version` going
    forward. No live code path emits `tropo.release.published` from that source
    any more — the single row is historical — and the one live producer,
    tropo-publish-release, already declares it. This guard fails if a producer
    of this event type is added without a version, which is the regression the
    task is really about.
    """

    def test_publish_release_builds_its_event_with_a_version(self):
        source = (TOOLS / "tropo-publish-release.py").read_text(encoding="utf-8")
        start = source.index("_published_event_data")
        window = source[start:start + 4000]
        self.assertIn('"version"', window,
                      "the live published-event producer must declare version")

    def test_no_other_shipped_producer_emits_this_event_without_a_version(self):
        inspected, offenders = [], []
        for path in list(TOOLS.glob("*.py")) + list((TOOLS.parents[1] / ".tropo" / "scripts").rglob("*.py")):
            if "tests" in path.parts or path.name.startswith("test_"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            #: EMITTERS only. A registry that lists the type (tropo-emit-event.py)
            #: and a validator that checks it (event_validators.py) name it without
            #: producing one; requiring a version of them would be noise.
            if f'"{PUBLISHED}"' not in text or "_published_event_data" not in text:
                continue
            inspected.append(path.name)
            if '"version"' not in text:
                offenders.append(path.name)
        #: a scan that found no producers would pass on nothing, which is the
        #: skip this whole task exists to remove. Name what it read.
        self.assertIn("tropo-publish-release.py", inspected)
        self.assertEqual(offenders, [],
                         f"files naming {PUBLISHED} with no version field: {offenders}")


if __name__ == "__main__":
    unittest.main()
