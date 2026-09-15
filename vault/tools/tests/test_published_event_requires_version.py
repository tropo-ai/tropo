"""A `tropo.release.published` row reaches the bus only with a version
(f0156ee4f717, dev-spec f015be3da939 item 6 / AC7).

The bus is append-only. One version-less row — `evt_206ee32dafb9febe_00000001`,
2026-08-29, `/tools/release-authorization` — made every release afterwards read
`found 2` in `tropo-verify-release-live`, so the completion gate could never go
green and v1.97.0 sat INCOMPLETE while publicly live. The gate half of that fix
attributes that historical row by the release URL it declares; this is the
forward half, so no new one can be written.

WHICH SURFACE, and why (spec item 6 asks for this on the record):

  * `tropo-emit-event.py` is generic across every event type; a rule for one
    type does not belong in it.
  * `.tropo/scripts/lib/release_events.py` validates RUN-JOURNAL envelopes and
    refuses unknown keys, so a requirement there polices a different surface and
    risks the journal row.
  * `tropo-publish-release._emit_published_event` is the only place this event
    reaches the bus. The requirement lives there.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]


def _publisher():
    for path in (str(STUDIO / ".tropo" / "scripts"), str(TOOLS)):
        if path not in sys.path:
            sys.path.insert(0, path)
    spec = importlib.util.spec_from_file_location("_ac7_publish_tool", TOOLS / "tropo-publish-release.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


PUB = _publisher()


class _StubbedEmitter:
    """No test may reach the real emitter.

    Measured while mutation-proving this very requirement: with the refusal
    removed, the refusal test called the real `tropo-emit-event.py` and wrote a
    version-less `tropo.release.published` row into the worktree's bus — the
    exact defect this task exists to prevent, created by the test for it. The
    bus is append-only, so a test that can write to it is a test that can cost
    a release. Every case now emits into this stub.
    """

    def __init__(self):
        self.emitted = []

    def __enter__(self):
        self._spec = PUB.importlib.util.spec_from_file_location
        self._module = PUB.importlib.util.module_from_spec
        emitted = self.emitted

        class _Loader:
            @staticmethod
            def exec_module(_module):
                pass

        class _Spec:
            loader = _Loader()

        class _Emitter:
            @staticmethod
            def emit(event_type, source, source_uid, lifecycle=None, data=None, strict=None):
                emitted.append({"type": event_type, "data": data})

        PUB.importlib.util.spec_from_file_location = lambda *_a, **_kw: _Spec()
        PUB.importlib.util.module_from_spec = lambda *_a, **_kw: _Emitter()
        return self

    def __exit__(self, *_exc):
        PUB.importlib.util.spec_from_file_location = self._spec
        PUB.importlib.util.module_from_spec = self._module
        return False


class TheBusWritePointRequiresAVersion(unittest.TestCase):
    def test_a_version_less_row_is_refused_and_nothing_is_emitted(self):
        for data in ({}, {"version": ""}, {"version": "   "}, {"tag": "v1.98.0"}):
            with self.subTest(data=data), _StubbedEmitter() as emitter:
                with self.assertRaises(PUB.PublishError) as raised:
                    PUB._emit_published_event(dict(data))
                self.assertIn("version", str(raised.exception))
                self.assertIn("f0156ee4f717", str(raised.exception))
                #: and even with the requirement mutated away, no row is written
                self.assertEqual(emitter.emitted, [])

    def test_a_row_with_a_version_reaches_the_emitter(self):
        with _StubbedEmitter() as emitter:
            PUB._emit_published_event({"version": "1.98.0", "receipt_sha256": "a" * 64})
        self.assertEqual(emitter.emitted[0]["type"], "tropo.release.published")
        self.assertEqual(emitter.emitted[0]["data"]["version"], "1.98.0")

    def test_the_live_producer_still_builds_the_version_in(self):
        source = (TOOLS / "tropo-publish-release.py").read_text(encoding="utf-8")
        window = source[source.index("_published_event_data"):][:2000]
        self.assertIn('"version"', window)


if __name__ == "__main__":
    unittest.main()
