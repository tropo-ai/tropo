"""f0151743324e — identity is read to the closing fence, never out of a byte window.

`lib/governed_path._frontmatter_uid` read the first 64 KB and looked for the closing `---`
there. C3's paired test-spec `f015dcc2cb2e` has 70,849 bytes of frontmatter, so the resolver
answered "no such record" while the index read the record, and `tropo-lock-dev-spec.py` refused
C3's lock ("paired test-spec ... does not resolve"). Filed by argus-a202, built by talos-t98.

Now the read runs to the fence under a 1 MiB ceiling (`FRONTMATTER_CEILING`). A block still open
at the ceiling raises `FrontmatterTooLong`, a name, never the None that means "absent". The
shared resolve vectors (`fixtures/governed-path-vectors.json`) carry the four new cases for both
adapters, and test_governed_path's own mutation check plants the 64 KB window back in each.
This module covers what the vectors cannot: the two other 64 KB identity readers, now routed
through the one reader (`release_qualification._governed_path`, `tropo-lock-release-plan.
_resolve_path`), and the lock itself on a real temp Studio.

    cd vault/tools && python3 -m unittest tests.test_frontmatter_fence_f0151743324e -v

WHAT TURNS EACH TEST RED (tests/mutate_frontmatter_fence_f0151743324e.py):
  TheRoutedReadersUseTheOneReader -> either reader keeps its own 64 KB `uid:` regex: a body
      line confirms the wrong record, and a block past the ceiling reads as found.
  TheReleasePlanIsReadToItsFence -> roadmap's protection pre-filter goes back to a 4 KB window.
  TheCallersNeverReadTheNameAsAbsent -> the rebuild's `_governed_fp` or the runtime's
      `write_vault_entry` catches the named error and answers with the bare path again.
  TheLockPairsALongTestSpec -> the window comes back (C3's refusal), or the lock swallows the
      named error into "does not resolve".
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
for _entry in (str(TOOLS), str(Path(__file__).resolve().parent)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from lib import governed_path, release_qualification  # noqa: E402
import temp_studio  # noqa: E402

_spec = importlib.util.spec_from_file_location("lock_release_plan_f0151743324e",
                                               TOOLS / "tropo-lock-release-plan.py")
LOCK_RELEASE_PLAN = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(LOCK_RELEASE_PLAN)

UID = "ab0c3001"
#: One frontmatter row; 900 of them pass 64 KB, as C3's 72 behavior rows did at 70.8 KB.
ROW = "  - row {n:04d}: a behavior row long enough that nine hundred pass sixty-four kilobytes\n"


def long_record(uid: str, rows: int, *, closed: bool = True, extra: str = "") -> str:
    text = f"---\nuid: {uid}\ntype: test-spec\ntitle: a long test-spec\nstatus: done\nacceptance_rows:\n"
    text += "".join(ROW.format(n=n) for n in range(rows)) + extra
    return text + ("---\n\n# body\n" if closed else "")


class TheRoutedReadersUseTheOneReader(unittest.TestCase):
    """release_qualification and tropo-lock-release-plan carried the same 64 KB slice, matching
    `^uid:` anywhere in it, body included. Both now ask governed_path's fenced reader."""

    READERS = {
        "release_qualification._governed_path":
            lambda files, uid: release_qualification._governed_path(files, uid),
        "tropo-lock-release-plan._resolve_path":
            lambda files, uid: LOCK_RELEASE_PLAN._resolve_path(uid, files),
    }

    def setUp(self):
        self.files = Path(tempfile.mkdtemp(prefix="fence-f0151743324e-")).resolve()
        self.addCleanup(shutil.rmtree, self.files, True)

    def plant(self, text: str) -> Path:
        path = self.files / f"a-long-test-spec-{UID}.md"      # slug-named: the scan path
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_record_past_64_kb_resolves(self):
        path = self.plant(long_record(UID, 900))
        self.assertGreater(path.stat().st_size, 65536, "fixture premise: past the old window")
        for name, read in self.READERS.items():
            with self.subTest(reader=name):
                self.assertEqual(read(self.files, UID), path)

    def test_a_block_open_at_the_ceiling_is_named_not_found(self):
        path = self.plant(long_record(UID, 13000))
        self.assertGreater(path.stat().st_size, governed_path.FRONTMATTER_CEILING,
                           "fixture premise: the fence lies past the ceiling")
        for name, read in self.READERS.items():
            with self.subTest(reader=name):
                with self.assertRaises(governed_path.FrontmatterTooLong):
                    read(self.files, UID)

    def test_a_uid_line_in_the_body_confirms_nothing(self):
        """The name proposes; the frontmatter decides. This file is named for UID and declares
        another uid; its body quotes UID's line."""
        self.plant(f"---\nuid: ff0c3999\ntype: note\n---\n\nuid: {UID}\n")
        for name, read in self.READERS.items():
            with self.subTest(reader=name):
                self.assertIsNone(read(self.files, UID))


def too_long(uid: str) -> str:
    """A frontmatter still open at the ceiling: its fence lies past FRONTMATTER_CEILING."""
    return long_record(uid, 13000)


class TheReleasePlanIsReadToItsFence(unittest.TestCase):
    """The census's live find: `lib/roadmap.release_plan_protected_uids` pre-filtered on a 4 KB
    window, so the v1.100 plan f015f5b02200 (its `dev_spec_uids` at byte 14,397) was skipped and
    12 specs lost their fan-in protection (70 protected uids on Argo before, 82 after)."""

    def test_a_plan_whose_key_sits_past_4_kb_protects_its_specs(self):
        root = Path(tempfile.mkdtemp(prefix="fence-plan-f0151743324e-")).resolve()
        self.addCleanup(shutil.rmtree, root, True)
        files = root / "vault" / "files"
        files.mkdir(parents=True)
        preamble = "".join(f"  - a long release-plan note {n:03d} that sits before its specs\n"
                           for n in range(120))
        plan = files / "a-release-plan-ab0c3002.md"
        plan.write_text(f"---\nuid: ab0c3002\ntype: release-plan\nnotes:\n{preamble}"
                        "dev_spec_uids:\n  - ab0c3a01\n  - ab0c3a02\n---\n\n# plan\n", encoding="utf-8")
        from lib import roadmap
        self.assertGreater(plan.read_bytes().index(b"dev_spec_uids"), 4096,
                           "fixture premise: the key sits past the old window")
        self.assertTrue({"ab0c3a01", "ab0c3a02"} <= roadmap.release_plan_protected_uids(root))


class TheCallersNeverReadTheNameAsAbsent(unittest.TestCase):
    """The caller audit's two SWALLOWED-AS-ABSENT sites that act on the answer: the rebuild's
    `_governed_fp` returned a bare path (a real record then reads as brand-new), and the
    pipeline runtime's `write_vault_entry` fell back to the bare name (a second file for one
    uid). Both now let the named error through."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="fence-callers-f0151743324e-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)
        (self.files / f"a-long-test-spec-{UID}.md").write_text(too_long(UID), encoding="utf-8")

    @staticmethod
    def load(name: str, filename: str):
        spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_rebuild_never_treats_an_unread_record_as_new(self):
        rebuild = self.load("rebuild_f0151743324e", "tropo-rebuild-index.py")
        with self.assertRaises(governed_path.FrontmatterTooLong):
            rebuild._governed_fp(UID, self.files)

    def test_the_runtime_never_writes_a_second_file(self):
        runtime = self.load("runtime_f0151743324e", "9e7003b1.py")
        saved = (runtime.VAULT_ROOT, runtime.VAULT_FILES)
        runtime.VAULT_ROOT, runtime.VAULT_FILES = self.root, self.files
        self.addCleanup(lambda: (setattr(runtime, "VAULT_ROOT", saved[0]),
                                 setattr(runtime, "VAULT_FILES", saved[1])))
        with self.assertRaises(Exception) as caught:
            runtime.write_vault_entry(UID, {"uid": UID, "type": "note"}, "body\n")
        self.assertEqual(type(caught.exception).__name__, "FrontmatterTooLong", caught.exception)
        self.assertFalse((self.files / f"{UID}.md").exists(), "a second, bare-named file was written")


SPEC_UID, PAIR_UID = "10c5f001", "10c5f002"


class TheLockPairsALongTestSpec(unittest.TestCase):
    """The production entry point C3 failed on: the lock resolves its slug-named paired
    test-spec through the resolver. Runs the real gesture in a temp Studio, in a fresh
    interpreter, as test_lock_stamps_paired_test_specs_v194 does."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fence-lock-f0151743324e-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = temp_studio.TempStudio(self.tmp / "studio").build()
        self.studio.write_entry("cd1fcd25", [
            "type: pipeline", "title: dev-pipeline", "status: active",
            "version: 2.0.0", "children:", "  - 0c6518ef", "  - fa3a49c8"])
        for uid, title in (("0c6518ef", "specify"), ("fa3a49c8", "build")):
            self.studio.write_entry(uid, ["type: pipeline", "subtype: workflow-node",
                                          f"title: {title}", "status: active"])
        self.studio.write_entry(SPEC_UID, [
            "type: dev-spec", "title: the spec", "status: draft",
            "acceptance_criteria:",
            "  - id: AC1",
            "    behavior: the lock pairs a long test-spec",
            "    verify:",
            "      method: automated",
            "      command: python3 -m unittest tests.test_frontmatter_fence_f0151743324e",
            "triggered_test_spec_uids:",
            f"  - '{PAIR_UID}'"])

    def lock(self) -> subprocess.CompletedProcess:
        tools, root = self.studio.tools, self.studio.root
        script = root / "run_lock.py"
        script.write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(tools)!r})\n"
            "import importlib.util\n"
            "from pathlib import Path\n"
            f"spec = importlib.util.spec_from_file_location('lockdev', {str(tools / 'tropo-lock-dev-spec.py')!r})\n"
            "lockdev = importlib.util.module_from_spec(spec); spec.loader.exec_module(lockdev)\n"
            f"STUDIO = Path({str(root)!r})\n"
            "assert Path(lockdev.VAULT_ROOT).resolve() == STUDIO\n"
            f"_m = importlib.util.spec_from_file_location('mint_seed', {str(tools / 'tropo-mint-id.py')!r})\n"
            "_mint = importlib.util.module_from_spec(_m); _m.loader.exec_module(_mint)\n"
            "_mint.mint_studio_identity(root=STUDIO, minted_by='fixture-genesis')\n"
            f"code, message = lockdev.lock_dev_spec({SPEC_UID!r}, 'talos-t98')\n"
            "print(f'EXIT={code}')\n"
            "print(message)\n",
            encoding="utf-8")
        return subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                              timeout=180, stdin=subprocess.DEVNULL)

    def pair(self, rows: int) -> Path:
        path = self.studio.files / f"a-long-test-spec-{PAIR_UID}.md"   # no bare twin
        path.write_text(long_record(PAIR_UID, rows), encoding="utf-8")
        return path

    def test_a_70_kb_test_spec_pairs_and_is_stamped(self):
        path = self.pair(900)
        self.assertGreater(path.stat().st_size, 65536, "fixture premise: C3's shape")
        done = self.lock()
        self.assertIn("EXIT=0", done.stdout, done.stdout + done.stderr[-2000:])
        self.assertIn("pairs=1", done.stdout)
        self.assertIn("triggered_by_dev_cycle:", path.read_text(encoding="utf-8"))

    def test_a_pair_open_at_the_ceiling_is_refused_by_name(self):
        self.pair(13000)
        done = self.lock()
        said = done.stdout + done.stderr
        self.assertIn("EXIT=1", done.stdout, said[-2000:])
        self.assertIn("could not be identified", said)
        self.assertIn(str(governed_path.FRONTMATTER_CEILING), said)
        self.assertNotIn("does not resolve", said, "blindness was reported as absence")
        self.assertIn("status: draft", (self.studio.files / f"{SPEC_UID}.md").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
