"""An upgrade keeps a truthful receipt inside the Studio.

On a real upgrade the receipt's `version` was a timestamp, and it was only
printed, so it had to be copied into the Studio by hand.
"""
from pathlib import Path
import json
import shutil
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import package_state_exclusions
from lib.project_inbox import _tool

applier = _tool("tropo-apply-image")


class Receipt(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.studio, self.image = root / "studio", root / "image"
        for home in (self.studio, self.image):
            home.mkdir()
        (self.studio / "os.py").write_text("old")
        (self.image / "os.py").write_text("new")
        manifest = {"schema": "tropo.image-manifest/v1", "version": "9.9.9", "files": {"os.py": {}}}
        (self.image / applier.IMAGE_MANIFEST_NAME).write_text(json.dumps(manifest))
        self.prior = root / "prior.json"
        self.prior.write_text(json.dumps(dict(manifest, version="9.9.8")))

    def apply(self, stamp="20260101T000000"):
        return applier.apply(self.image, self.studio, prior_manifest=self.prior, version=stamp)

    def kept(self, receipt):
        return json.loads((self.studio / receipt["receipt_path"]).read_text())

    def test_the_receipt_is_kept_and_names_the_release(self):
        receipt = self.apply()
        self.assertEqual((receipt["version"], receipt["apply_id"], receipt["outcome"]),
                         ("9.9.9", "20260101T000000", "success"))
        self.assertTrue(receipt["receipt_path"].startswith("vault/updates/receipts/"))
        self.assertEqual(self.kept(receipt), receipt)
        row = json.loads((self.studio / "vault/updates/update-history.jsonl").read_text())
        self.assertEqual(row["version"], receipt["version"])

    def test_a_second_apply_never_writes_over_the_first_receipt(self):
        first = self.apply()
        before = (self.studio / first["receipt_path"]).read_bytes()
        (self.studio / "os.py").write_text("changed")
        second = self.apply()
        self.assertNotEqual(first["receipt_path"], second["receipt_path"])
        self.assertEqual((self.studio / first["receipt_path"]).read_bytes(), before)

    def test_a_failed_operation_leaves_a_receipt_that_says_so(self):
        (self.studio / "os.py").unlink()
        (self.studio / "os.py").mkdir()  # the replace cannot write a folder
        with self.assertRaises(applier.ApplyFailure) as failure:
            self.apply()
        path = self.studio / "vault/updates/receipts/20260101T000000-apply-receipt.json"
        receipt = json.loads(path.read_text())
        self.assertEqual((receipt["outcome"], receipt["completed"], receipt["failed_operation"]),
                         ("failed", 0, "replace os.py"))
        self.assertIn("vault/updates/receipts/", str(failure.exception))

    def test_an_unsaved_receipt_is_said_and_the_apply_stands(self):
        (self.studio / "vault/updates").mkdir(parents=True)
        (self.studio / "vault/updates/receipts").write_text("a file where the folder goes")
        receipt = self.apply()
        self.assertIsNone(receipt["receipt_path"])
        self.assertIn("could not be saved", " ".join(receipt["warnings"]))
        self.assertEqual((self.studio / "os.py").read_text(), "new")

    def test_a_failed_bootstrap_still_says_where_the_receipt_is(self):
        (self.studio / "os.py").unlink()
        (self.studio / "os.py").mkdir()
        (self.image / "vault/tools").mkdir(parents=True)
        shutil.copy2(TOOLS / "tropo-apply-image.py", self.image / "vault/tools")
        shutil.copytree(TOOLS / "lib", self.image / "vault/tools/lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        with self.assertRaises(applier.ApplyFailure) as failure:
            applier.bootstrap(self.image, self.studio, prior_manifest=self.prior)
        self.assertRegex(str(failure.exception),
                         r"receipt: vault/updates/receipts/\S+-apply-receipt\.json")

    def test_receipts_never_ship_and_are_never_replaced(self):
        for name in ("a-apply-receipt.json", "a-diagnostic-receipt.json", "u-receipt.md"):
            path = "vault/updates/receipts/" + name
            with self.subTest(path=path):
                self.assertTrue(package_state_exclusions.is_studio_state(path))
                self.assertIn("this Studio", package_state_exclusions.why_excluded(path))
        self.assertFalse(package_state_exclusions.is_studio_state("vault/updates/receipts/.gitkeep"))


if __name__ == "__main__":
    unittest.main()
