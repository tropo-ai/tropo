"""tropo-ship.py: the five ways it must say NO, and the one way it says GO.

Mike, 2026-09-07: "I get deny, deny, deny, deny, deny... Our process is not
reliable." The measurement behind this file: the release machinery is 21,051
lines, of which 1,598 read the world. tropo-ship.py is 167 lines and answers
the only question the fire needs answered, from artifacts that already exist.

Every arm below uses the shape of the v1.95.0 journal and candidate bytes
created inside the fixture. Each control removes exactly one fact and asserts
the verdict flips; no sibling release artifact is required. A control that cannot flip proves nothing, which is
the rule this studio has been re-learning all year.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
SHIP = TOOLS / "tropo-ship.py"
CANDIDATE_BYTES = b"isolated release candidate used by the ship decision tests"
DIGEST = hashlib.sha256(CANDIDATE_BYTES).hexdigest()
RUN_UID = "f015af4a6a0a"


def _receipt(name, verdict="pass", *, completed_at, **extra):
    """A receipt in the shape the real writer produces (release_verify.RECEIPT_FIELDS).
    Since F1 step 7 the shadow reads receipt history through the shared resolver,
    which refuses a row missing any field rather than defaulting a verdict — and
    which orders history by `completed_at`, so each control stamps its own."""
    row = {"receipt_kind": "release-verification-receipt", "instrument": name,
           "release_run_uid": RUN_UID, "candidate_sha256": DIGEST, "verdict": verdict,
           "executor_or_attester": "metis-g123", "execution_mode": "machine",
           "evidence_ref": f"evidence/{name}", "started_at": completed_at,
           "completed_at": completed_at}
    row.update(extra)
    return row


def _rows():
    """A journal with the shape the real run had: one live candidate, four
    passing instrument receipts on it, one signoff by a non-driver."""
    rows = [
        {"event": "tropo.release.candidate_built", "ts": "2026-09-06T16:28:15Z",
         "actor": "a1b8c2d4",
         "data": {"release_run_uid": RUN_UID, "candidate_sha256": DIGEST}},
    ]
    for i, name in enumerate(("full-validator", "release-harness",
                              "external-test", "cold-walk")):
        rows.append({"event": "step_completed", "ts": f"2026-09-06T17:0{i}:00Z",
                     "actor": "metis-g123", "data": {}})
        rows.append({"event": "release-verification-receipt",
                     "ts": f"2026-09-06T17:0{i}:01Z", "actor": "metis-g123",
                     "data": _receipt(name, completed_at=f"2026-09-06T17:0{i}:01Z")})
    #: F1 step 14b (ruling f015f679b22e §2): the go this judge wants is the
    #: PUBLIC-FIRE decision, the terminal leaf 3dd817cb — never a test or
    #: encounter acceptance such as the cold-walk. The real v1.95 journal's fire
    #: answer was written by `resume` on that step; this row is that shape.
    rows.append({"event": "human_signoff", "ts": "2026-09-07T01:46:34Z",
                 "actor": "mike-maziarz", "step": "3dd817cb",
                 "data": {"verdict": "accepted", "signed_by": "mike-maziarz", "step": "3dd817cb"}})
    return rows


class ShipDecision(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ship-")
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.zip = self.tmp / "fixture-candidate.zip"
        self.zip.write_bytes(CANDIDATE_BYTES)
        self.real = self.zip

    def run_ship(self, rows, candidate=None):
        run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=self.tmp))
        (run_dir / "run.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n")
        cand = candidate or self.real
        out = subprocess.run(
            [sys.executable, str(SHIP), "--run-dir", str(run_dir),
             "--candidate", str(cand)],
            capture_output=True, text=True, cwd=self.tmp,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        return out.returncode, (out.stdout + out.stderr).strip()

    def test_go_when_all_three_facts_hold(self):
        rc, out = self.run_ship(_rows())
        self.assertEqual(rc, 0, out)
        self.assertIn("GO", out)
        self.assertIn("mike-maziarz", out)

    def test_no_when_an_instrument_receipt_is_absent(self):
        rows = [r for r in _rows()
                if (r.get("data") or {}).get("instrument") != "cold-walk"]
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 1)
        self.assertIn("cold-walk", out)
        self.assertIn("no receipt", out)

    def test_go_with_a_signed_excusal_and_it_is_said_loudly(self):
        """Mike-ruled 2026-09-09: an authorized skip is a receipt with verdict
        skipped and authorized_by; the shadow says GO and names the excusal.
        Mutation partner below: strip the signature and it is a NO.

        The excusal REPLACES release-harness's pass rather than following it:
        under the shared precedence (F1 step 7) an excusal written after a pass
        has no meaning and refuses, which is its own control elsewhere."""
        rows = [r for r in _rows()
                if (r.get("data") or {}).get("instrument") != "release-harness"]
        rows.append({"event": "release-verification-receipt",
                     "ts": "2026-09-06T18:00:00Z", "actor": "user",
                     "data": _receipt("release-harness", "skipped", completed_at="2026-09-06T18:00:00Z",
                                      authorized_by="mike-maziarz", executor_or_attester="mike-maziarz",
                                      evidence_ref="skip_authorization@auth1")})
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 0, out)
        self.assertIn("GO", out)
        self.assertIn("EXCUSED", out)
        self.assertIn("release-harness", out)
        self.assertIn("mike-maziarz", out)
        self.assertNotIn("release-harness, external-test", out.split("pass on it")[0]
                         if "pass on it" in out else "")

    def test_no_when_a_skipped_receipt_nobody_signed(self):
        rows = [r for r in _rows()
                if (r.get("data") or {}).get("instrument") != "release-harness"]
        rows.append({"event": "release-verification-receipt",
                     "ts": "2026-09-06T18:00:00Z", "actor": "user",
                     "data": _receipt("release-harness", "skipped", completed_at="2026-09-06T18:00:00Z",
                                      executor_or_attester="mike-maziarz",
                                      evidence_ref="skip_authorization@auth1")})
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 1)
        self.assertIn("authorized_by", out)
        self.assertIn("release-harness", out)

    def test_no_when_the_latest_receipt_failed(self):
        rows = _rows()
        rows.append({"event": "release-verification-receipt",
                     "ts": "2026-09-06T18:00:00Z", "actor": "metis-g123",
                     "data": _receipt("cold-walk", "fail", completed_at="2026-09-06T18:00:01Z")})
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 1)
        self.assertIn("cold-walk reported a failing verdict", out)

    def test_a_later_pass_governs_an_earlier_fail(self):
        """The v1.90 lesson: re-running an instrument after a cure is the only
        way a failed one ever passes."""
        rows = _rows()
        fail = {"event": "release-verification-receipt", "ts": "2026-09-06T16:59:00Z",
                "actor": "metis-g123",
                "data": _receipt("cold-walk", "fail", completed_at="2026-09-06T16:59:01Z")}
        rows.insert(1, fail)
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 0, out)

    def test_no_when_nobody_independent_said_go(self):
        rows = [r for r in _rows() if r.get("event") != "human_signoff"]
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 1)
        self.assertIn("did not drive", out)

    def test_no_when_the_signer_also_drove_the_run(self):
        """The independence check: an agent cannot sign off on its own run."""
        rows = [r for r in _rows() if r.get("event") != "human_signoff"]
        rows.append({"event": "human_signoff", "ts": "2026-09-07T01:46:34Z",
                     "actor": "metis-g123", "step": "3dd817cb",
                     "data": {"verdict": "accepted", "step": "3dd817cb"}})
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 1)
        self.assertIn("did not drive", out)

    def test_no_when_the_candidate_was_invalidated(self):
        rows = _rows()
        rows.append({"event": "tropo.release.candidate_invalidated",
                     "ts": "2026-09-07T03:00:00Z", "actor": "metis-g123",
                     "data": {"release_run_uid": RUN_UID,
                              "candidate_sha256": DIGEST, "reason": "rebuild"}})
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 1)
        self.assertIn("no live candidate", out)

    def test_no_when_the_bytes_are_not_the_bytes(self):
        other = self.tmp / "not-the-package.zip"
        other.write_bytes(b"different bytes entirely")
        rc, out = self.run_ship(_rows(), candidate=other)
        self.assertEqual(rc, 1)
        self.assertIn("not the bytes", out)
        self.assertIn(hashlib.sha256(b"different bytes entirely").hexdigest()[:12], out)

    def test_it_prints_one_reason_not_a_list(self):
        """An operator fixes one thing. Two refusals in one breath is how a
        release becomes a scavenger hunt."""
        rows = [r for r in _rows()
                if (r.get("data") or {}).get("instrument") != "cold-walk"
                and r.get("event") != "human_signoff"]
        rc, out = self.run_ship(rows)
        self.assertEqual(rc, 1)
        self.assertEqual(len([l for l in out.splitlines() if l.strip()]), 1, out)


if __name__ == "__main__":
    unittest.main()
