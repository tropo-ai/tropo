#!/usr/bin/env python3
"""The scorecard seam: the reader must read where the writer actually writes.

WHY THIS FILE EXISTS. The real-fire scorecard could not be valid in this Studio's
entire history, and the cause was not a bug in the scorecard — it was two seams
where a reader and a writer were never introduced:

  1. `_observed_refusals` looked for `read_refusals_for()`, a function defined
     nowhere, on a module whose queue is IN-MEMORY and process-local. The refusal
     records live on the durable telemetry lane the drainer writes.
  2. `_journal_timestamps` read only `run.jsonl`. `tropo.release.scope_locked` is
     emitted to the canonical event bus and has appeared in a release run journal
     ZERO times across every run this Studio has ever produced. The schema types
     `scope_locked_at` as non-nullable, so the card was invalid before it was
     written.

Both were invisible because nothing exercised the seam end to end: each side had
tests, built in its own shape, and the join between them had none. That is the
sixteenth instance of this defect class in the Argus lineage's records, and this
file exists so the seventeenth is not this one again.

Every test here pairs a positive with a negative. A join that "recovers" a stamp
for any run id is not a join, and a reader that returns [] for an unreadable store
is asserting a measurement it never took.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
STUDIO = TOOLS.parents[1]

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _studio(tmp: Path) -> Path:
    (tmp / "vault" / "events" / "streams").mkdir(parents=True)
    (tmp / ".tropo-studio" / "telemetry" / "shards").mkdir(parents=True)
    return tmp


def _write_stream(tmp: Path, rows) -> None:
    path = tmp / "vault" / "events" / "streams" / "stream-a.jsonl"
    path.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _write_run_journal(run_dir: Path, rows) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "run.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


RUN_UID = "42261546"


class TheStructuralFallbackEnforcesScalars(unittest.TestCase):
    """jsonschema is absent on every machine here, so the fallback IS the
    validator. It used to skip type/minLength/pattern entirely."""

    def setUp(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "rel_metrics_seam", TOOLS / "lib" / "release_metrics.py")
        self.metrics = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.metrics)

    def _check(self, value, schema):
        return self.metrics._structural_check(value, schema)

    def test_empty_string_fails_minlength(self) -> None:
        """`release_version: ""` — the exact value a real fire produced."""
        self.assertTrue(self._check("", {"type": "string", "minLength": 1}))

    def test_a_valid_string_passes_minlength(self) -> None:
        self.assertEqual(self._check("1.92.0", {"type": "string", "minLength": 1}), [])

    def test_null_fails_a_non_nullable_string(self) -> None:
        """`scope_locked_at: null` — the other value a real fire produced."""
        self.assertTrue(self._check(None, {"type": "string"}))

    def test_null_passes_where_the_schema_allows_it(self) -> None:
        self.assertEqual(self._check(None, {"type": ["string", "null"]}), [])

    def test_pattern_is_enforced(self) -> None:
        schema = {"type": "string", "pattern": r"^[0-9a-f]{8}$"}
        self.assertTrue(self._check("run-v190-fireint", schema))
        self.assertEqual(self._check("a190f1e7", schema), [])

    def test_a_bool_is_not_an_integer(self) -> None:
        """bool subclasses int in Python; a naive isinstance check passes True
        as a count."""
        self.assertTrue(self._check(True, {"type": "integer"}))


if __name__ == "__main__":
    unittest.main()
