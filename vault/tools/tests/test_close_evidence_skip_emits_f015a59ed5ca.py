"""f015a59ed5ca — the acceptance_evidence skip must EMIT.

`--evidence` is optional and defaults to empty. `_stamp_spec_completion` used to
pass over the acceptance_evidence write in silence when it was, while the
completion report said "named in the close note" as though that were deliberate.
Measured on v1.100: five members closed `done`, every one carrying a
completion_report_uid, ZERO carrying acceptance_evidence — and the release lock
reads that field as mandatory and typed. One fact, two writers that disagreed,
no instrument sensitive to the gap.

WHAT TURNS EACH TEST RED (the studio rule — a negative test must change verdict
when the mechanism it names is removed):

  test_empty_evidence_warns        -> delete the `else:` branch that appends the
                                      warning. This is the positive.
  test_supplied_evidence_is_silent -> make the warning unconditional (move it out
                                      of the `else`). THIS IS THE CONTROL: it
                                      proves the warning tracks the CONDITION and
                                      not merely the code path, which a
                                      positive-only test cannot distinguish.
  test_existing_field_does_not_nag -> warn whenever `evidence` is empty without
                                      first checking the field is absent.
  test_warning_is_returned_not_printed -> revert the signature to `-> None`; both
                                      callers then fold nothing and the close goes
                                      quiet again at the surface that matters.
"""
import importlib.util
import unittest
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[3]
TOOL = STUDIO / "vault" / "tools" / "tropo-close-dev.py"

_spec = importlib.util.spec_from_file_location("tropo_close_dev", TOOL)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

SPEC_BODY = """---
uid: 'f0159999test'
type: dev-spec
status: done
modified: '2026-09-20'
---

# fixture
"""


class CloseEvidenceSkipEmits(unittest.TestCase):

    def _spec(self, body=SPEC_BODY):
        import tempfile
        d = Path(tempfile.mkdtemp())
        p = d / "fixture-spec-f0159999test.md"
        p.write_text(body, encoding="utf-8")
        return p

    def test_empty_evidence_warns(self):
        """No --evidence: the field stays absent AND the tool says so."""
        p = self._spec()
        warns = _mod._stamp_spec_completion(p, "f015rep00001", [])
        self.assertEqual(1, len(warns), f"expected exactly one warning, got {warns}")
        self.assertIn("acceptance_evidence", warns[0])
        self.assertIn("f015a59ed5ca", warns[0])
        self.assertNotIn("acceptance_evidence:", p.read_text(encoding="utf-8"))
        # the completion_report_uid half is unaffected — the close still works
        self.assertIn("completion_report_uid: f015rep00001", p.read_text(encoding="utf-8"))

    def test_supplied_evidence_is_silent(self):
        """THE CONTROL: with evidence supplied the warning must NOT fire.

        A warning that fires in both directions is not an instrument. This is the
        colliding state the positive test above cannot see.
        """
        p = self._spec()
        warns = _mod._stamp_spec_completion(p, "f015rep00002", ["f015ev000001", "f015ev000002"])
        self.assertEqual([], warns, f"control failed: warned despite evidence being supplied: {warns}")
        txt = p.read_text(encoding="utf-8")
        self.assertIn("acceptance_evidence:", txt)
        self.assertIn("- f015ev000001", txt)
        self.assertIn("- f015ev000002", txt)

    def test_existing_field_does_not_nag(self):
        """Idempotent re-close of a spec that already carries evidence stays quiet."""
        body = SPEC_BODY.replace(
            "status: done",
            "status: done\ncompletion_report_uid: f015rep00003\n"
            "acceptance_evidence:\n- f015ev000009")
        p = self._spec(body)
        self.assertEqual([], _mod._stamp_spec_completion(p, "f015rep00003", []))

    def test_warning_is_returned_not_printed(self):
        """The warning must reach the caller, because both callers fold it.

        Returning a list is what lets the receipt-welded-prior path print it and
        the main path add it to `warn`. A function that printed internally would
        satisfy the first test and still be invisible in the second caller.
        """
        p = self._spec()
        out = _mod._stamp_spec_completion(p, "f015rep00004", [])
        self.assertIsInstance(out, list)


if __name__ == "__main__":
    unittest.main()
