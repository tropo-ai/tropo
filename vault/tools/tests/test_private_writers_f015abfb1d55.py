"""Task f015abfb1d55: the writers that still stamped `argo-private` in a customer Studio write the neutral `private`.

The first slice of f015064996f3 taught every READER the neutral spelling (`private`, with `argo-private` its synonym forever) and
had the importer write it. It left five WRITERS stamping another Studio's name into new records of a customer Studio. This
changes what a NEW record says, never a stored value: readers accept both, nothing is rewritten.

THE FIVE (each is a function a test can call; the task's line numbers were the builder's and are now read off the code):
  tropo-extract.py              write_working_copy (the working-copy file) and append_index_row (its row: the same fact)
  tropo-folder.py               _render_mount_identity_bytes (the project record a folder mount writes)
  tropo-register-template.py    author_template_entry (the docx-template record) and append_template_index_row (its row)
  40b2f455.py                   auto_create_transfer_stub (the living-transfer vault stub at retirement)
  lib/publish_service.py        _redirect_stub (what a promoted private record leaves behind)
NOT CHANGED, ON PURPOSE: lib/gardener.backfill_extraction_scope_by_path returns `argo-private` for a path under agents/. That is a
DERIVED effective scope for a record that states none, test_gardener_v182 pins it, and every reader folds both spellings: the task
said "a finding, not necessarily a change", and it is a finding.

Every test is the task's Verification: a record the writer makes in a genesis-only customer Studio carries `private`, and the real
validator is clean on it. Each writer's file and its index row are asserted TOGETHER, because a file saying one scope and its row
another is one fact in two places.
    cd vault/tools && python3 -m unittest tests.test_private_writers_f015abfb1d55 -v
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


UID = "f015abf00001"
OLD, NEW = "extraction_scope: argo-private", "extraction_scope: private"


class _Customer(unittest.TestCase):
    """A genesis-only customer Studio: a vault/files folder and a current index with one row, nothing of Argo's."""

    @classmethod
    def setUpClass(cls):
        cls.validator = load("validate_f015abfb1d55", TOOLS / "tropo-validate.py")

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="private-writers-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / "vault" / "00-index.jsonl").write_text(json.dumps({"uid": "f015abf0000f", "state": "active"}) + "\n",
                                                              encoding="utf-8")

    def rows(self) -> list[dict]:
        text = (self.root / "vault" / "00-index.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def row(self, uid: str) -> dict:
        found = [r for r in self.rows() if r.get("uid") == uid]
        self.assertEqual(len(found), 1, f"no index row for {uid}: {self.rows()}")
        return found[0]

    def assert_private_and_clean(self, uid: str, *, row: bool = True) -> None:
        text = (self.root / "vault" / "files" / f"{uid}.md").read_text(encoding="utf-8")
        self.assertIn(NEW, text)
        self.assertNotIn(OLD, text)
        if row:
            self.assertEqual(self.row(uid).get("extraction_scope"), "private")
        findings, checked, defects = self.validator.check_extraction_scope_values(
            self.root, customer_mode=True, image_manifest_paths=set())
        self.assertEqual([f for f in findings if "extraction_scope" in f], [], findings)


class TheExtractorsWorkingCopy(_Customer):

    def test_the_working_copy_file_and_its_index_row_say_private_and_the_validator_is_clean(self):
        tool = load("extract_f015abfb1d55", TOOLS / "tropo-extract.py")
        tool.write_working_copy(self.root, UID, "f015abf00002", "A plan", "plan.docx", "0" * 64, "sha256",
                                "f015abf0000e", "customer", "# A plan\n\nbody\n")
        tool.append_index_row(self.root, UID, "A plan", "customer", f"vault/files/{UID}.md", "f015abf0000e", "plan.docx")
        self.assert_private_and_clean(UID)

    def test_the_two_places_agree(self):
        tool = load("extract_f015abfb1d55", TOOLS / "tropo-extract.py")
        tool.write_working_copy(self.root, UID, "f015abf00002", "A plan", "plan.docx", "0" * 64, "sha256",
                                "f015abf0000e", "customer", "# A plan\n")
        tool.append_index_row(self.root, UID, "A plan", "customer", f"vault/files/{UID}.md", "f015abf0000e", "plan.docx")
        text = (self.root / "vault" / "files" / f"{UID}.md").read_text(encoding="utf-8")
        line = next(l for l in text.splitlines() if l.startswith("extraction_scope:"))
        self.assertEqual(line.split(":", 1)[1].strip(), self.row(UID)["extraction_scope"])


class TheFolderMountsIdentityRecord(_Customer):

    def test_the_mount_identity_record_says_private_and_the_validator_is_clean(self):
        tool = load("folder_f015abfb1d55", TOOLS / "tropo-folder.py")
        data = tool._render_mount_identity_bytes(UID, "notes", "customer", mounted_at="2026-10-06T00:00:00Z")
        (self.root / "vault" / "files" / f"{UID}.md").write_bytes(data)
        self.assert_private_and_clean(UID, row=False)


class TheTemplateRegistrar(_Customer):

    def test_the_template_entry_and_its_index_row_say_private_and_the_validator_is_clean(self):
        tool = load("register_template_f015abfb1d55", TOOLS / "tropo-register-template.py")
        args = (self.root, UID, "letterhead", "Letterhead", "The letterhead", "vault/templates/letterhead.docx", "0" * 64)
        tool.author_template_entry(*args[:7], {}, use_cases=["letters"], executive="customer")
        tool.append_template_index_row(*args, use_cases=["letters"])
        self.assert_private_and_clean(UID)


class TheRetirementTransferStub(_Customer):

    def test_the_living_transfer_stub_says_private_and_the_validator_is_clean(self):
        tool = load("write_activation_entry_f015abfb1d55", TOOLS / "40b2f455.py")
        tool.VAULT_FILES = self.root / "vault" / "files"
        made = tool.auto_create_transfer_stub({"agent": "po", "generation": "P1", "agent_class": "executive",
                                               "agent_root": "f015abf0000e", "model": "m", "platform": "p"},
                                              UID, "customer")
        self.assertTrue(made)
        self.assert_private_and_clean(UID, row=False)


class ThePromotionRedirectStub(_Customer):

    def test_the_redirect_a_promoted_record_leaves_says_private_and_the_validator_is_clean(self):
        service = load("publish_service_f015abfb1d55", TOOLS / "lib" / "publish_service.py")
        (self.root / "vault" / "files" / f"{UID}.md").write_text(service._redirect_stub(UID, "f015abf00003"), encoding="utf-8")
        self.assert_private_and_clean(UID, row=False)


class TheOldSpellingIsStillReadAndNothingStoredIsRewritten(_Customer):
    """The other half of the promise: both spellings are one class for every reader, and a record already stored as
    `argo-private` is exactly as it was and exactly as legal."""

    def test_a_stored_argo_private_record_is_untouched_and_still_clean(self):
        path = self.root / "vault" / "files" / f"{UID}.md"
        text = f"---\nuid: {UID}\ntype: note\n{OLD}\n---\n\nstored before the change\n"
        path.write_text(text, encoding="utf-8")
        findings, checked, defects = self.validator.check_extraction_scope_values(
            self.root, customer_mode=True, image_manifest_paths=set())
        self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertEqual([f for f in findings if "extraction_scope" in f], [], findings)

    def test_the_gardeners_derived_scope_for_agents_is_the_one_a_suite_pins(self):
        gardener = load("gardener_f015abfb1d55", TOOLS / "lib" / "gardener.py")
        self.assertEqual(gardener.backfill_extraction_scope_by_path("agents/talos/x.md"), "argo-private")


if __name__ == "__main__":
    unittest.main()
