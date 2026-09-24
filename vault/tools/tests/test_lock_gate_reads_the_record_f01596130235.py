"""f01596130235 — a release lock gate must read the RECORD, not the per-machine index.

Metis G143 measured it: she corrected `target_release` on a record and the gate still
refused off the stale index until a rebuild. The control here is the PAIR her filing
asks for, through the production builder (`lib.release_gate_inputs.governed_index`),
never a hand-made context: a record and an index that DISAGREE, both ways round, and
the record must win both times. Only the pair tells "reads the record" from "reads
whichever copy happens to agree".
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load_preflight():
    path = TOOLS / "tropo-release-preflight.py"
    spec = importlib.util.spec_from_file_location("preflight_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class TheRecordWinsOverAStaleIndex(unittest.TestCase):
    MEMBER = "f015memb00002"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gate-record-wins-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "vault" / "files").mkdir(parents=True)
        self.pf = _load_preflight()
        from lib import release_gate_inputs
        self.inputs = release_gate_inputs

    def _studio(self, record_target, index_target):
        (self.root / "vault" / "files" / f"{self.MEMBER}.md").write_text(
            "---\n"
            f"uid: {self.MEMBER}\n"
            "type: dev-spec\nstatus: locked\n"
            f"target_release: '{record_target}'\n"
            "acceptance_criteria:\n  - id: AC1\n    behavior: x\n"
            "---\n\nbody\n", encoding="utf-8")
        rows = [
            {"uid": self.MEMBER, "type": "dev-spec", "status": "locked",
             "target_release": index_target},
            {"uid": "f015rel000001", "type": "release", "status": "shipped",
             "release_version": "1.97.0"},
        ]
        (self.root / "vault" / "00-index.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def _verdict(self):
        index = self.inputs.governed_index(self.root, [self.MEMBER])
        outcome = self.pf._lock_target_release_current(
            {"fan_in_manifest": [self.MEMBER], "governed_index": index,
             "version_string": "1.100.0"})
        return outcome.verdict, index[self.MEMBER].get("target_release"), outcome.detail

    def test_record_current_index_stale_shipped_PASSES(self):
        self._studio(record_target="1.100.0", index_target="1.97.0")
        verdict, folded, detail = self._verdict()
        self.assertEqual(folded, "1.100.0", "the fold let the stale index row win")
        self.assertEqual(verdict, self.pf.VERDICT_PASS, detail)

    def test_record_shipped_index_stale_current_REFUSES(self):
        self._studio(record_target="1.97.0", index_target="1.100.0")
        verdict, folded, detail = self._verdict()
        self.assertEqual(folded, "1.97.0", "the fold let the stale index row win")
        self.assertEqual(verdict, self.pf.VERDICT_REFUSED, detail)
        self.assertIn("1.97.0", detail)

    def test_the_index_still_speaks_when_the_record_is_silent(self):
        (self.root / "vault" / "files" / f"{self.MEMBER}.md").write_text(
            f"---\nuid: {self.MEMBER}\ntype: dev-spec\nstatus: locked\n"
            "acceptance_criteria:\n  - id: AC1\n    behavior: x\n---\n\nbody\n", encoding="utf-8")
        (self.root / "vault" / "00-index.jsonl").write_text(
            json.dumps({"uid": self.MEMBER, "type": "dev-spec", "status": "locked",
                        "target_release": "1.100.0"}) + "\n", encoding="utf-8")
        index = self.inputs.governed_index(self.root, [self.MEMBER])
        self.assertEqual(index[self.MEMBER].get("target_release"), "1.100.0")

    def test_status_and_type_come_from_the_record_too(self):
        self._studio(record_target="1.100.0", index_target="1.100.0")
        (self.root / "vault" / "00-index.jsonl").write_text(
            json.dumps({"uid": self.MEMBER, "type": "note", "status": "done",
                        "target_release": "1.100.0"}) + "\n", encoding="utf-8")
        row = self.inputs.governed_index(self.root, [self.MEMBER])[self.MEMBER]
        self.assertEqual((row.get("type"), row.get("status")), ("dev-spec", "locked"))


if __name__ == "__main__":
    unittest.main()
