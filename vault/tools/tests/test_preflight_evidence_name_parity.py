#!/usr/bin/env python3
"""[2026-09-20, f015578a82ba: this suite ran the publisher's real `run_fire_preflight` (the
PRODUCER) and then asked the release facade's `_fire_sequence_gate` (the CONSUMER) to read
what it wrote. The facade was deleted with the old release path, and every one of the ten
behavioural cases asserted on the consumer's answer, so they went with it. What is left is
the one claim that never needed the consumer: no second filename literal for the artifact.]

The publisher's real fire journal feeds the PREFLIGHT sequence stage.

The 2026-08-31 filename mismatch was followed by a folder mismatch: the build
run's journal carries lock-static rows, while run_fire_preflight writes beside
versioned publish state. Exercise both production functions, not matching path
literals or a hand-written fixture pretending to be the producer.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import release_bindings, release_gates  # noqa: E402


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module




class PreflightEvidenceNameParity(unittest.TestCase):


    def test_no_second_filename_literal_addresses_an_artifact(self):
        offenders = []
        for path in TOOLS.rglob("*.py"):
            if path.name == Path(__file__).name:
                continue
            for lineno, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                if "preflight-journal.jsonl" in line and not line.strip().startswith("#"):
                    offenders.append(f"{path.relative_to(TOOLS)}:{lineno}: {line.strip()}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
