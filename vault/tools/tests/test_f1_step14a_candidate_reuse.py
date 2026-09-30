#!/usr/bin/env python3
"""F1 step 14a — candidate-box reuse at build, in the ZIP-byte domain (Talos T76, 2026-09-13).

Argus's steps 13/14 decisions: a candidate's `digest_tree` folds per-file hashes and the
release's `stage6_freeze_package` hashes final ZIP bytes — two domains that cannot be
equated. So the candidate emitter SEALS the exact archive beside its tree manifest and binds
the archive's ZIP hash into the manifest; a release build offered that directory proves the
tree (step 9's predicate), the declared version, and the archive's bytes, then copies the
archive UNCHANGED to the package path, runs the release-only gates over the same tree, and
lets the freeze hash the copy — the release's package_sha256 IS the candidate's
archive_sha256. Anything short of eligible names the mismatch and builds normally; an older
box with no bound archive identity falls back by name, never by a tree fold.

    python3 -B vault/tools/tests/test_f1_step14a_candidate_reuse.py -v
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
STUDIO = TOOLS.parent.parent
for _p in (str(TOOLS), str(TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import git_env  # noqa: E402  (contained git for the tree fixtures)
from lib import release_package  # noqa: E402

BUILD = TOOLS / "tropo-build-release.py"
CBOX = TOOLS / "tropo-build-candidate-box.py"
LANE = STUDIO / ".github" / "workflows" / "candidate.yml"
#: The one lane step this file asserts but never executes (f0159ebc3e7b); see TheWiring.
ZERO_CHANGE_REBUILD = "The zero-change rebuild of the last shipped release"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _git_tree(tmp: Path) -> tuple:
    """A clean, committed source tree; returns (tree, head)."""
    tree = tmp / "tree"
    tree.mkdir()
    (tree / "keep.txt").write_text("one\n", encoding="utf-8")
    git_env.init_repo(tree)
    git_env.git_run("add", "-A", cwd=tree)
    git_env.git_run("commit", "-q", "-m", "reuse fixture", cwd=tree)
    head = subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD"], capture_output=True,
                          text=True, env=git_env.scrubbed_env()).stdout.strip()
    return tree, head


def _candidate_dir(tmp: Path, cbox, head: str, *, version: str = "9.9.9") -> Path:
    """A candidate directory as the tool lays it out: box/ and its manifest, unsealed."""
    out = tmp / "candidate"
    box = out / "box"
    (box / "vault").mkdir(parents=True)
    (box / "AGENT-ORIENTATION.md").write_text("# orientation\n", encoding="utf-8")
    (box / "vault" / "00-index.jsonl").write_text("{}\n", encoding="utf-8")
    (box / ".tropo").mkdir()
    (box / ".tropo" / "version.md").write_text(f"---\nversion: {version}\n---\n", encoding="utf-8")
    files, package_sha, content_sha = cbox.digest_tree(box)
    manifest = {"schema_id": "tropo.candidate-box/v1", "not_a_release": True,
                "source_commit": head, "box_declared_version": version,
                "package_sha256": package_sha, "content_sha256": content_sha,
                "files": files}
    (out / cbox.MANIFEST_NAME).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                          encoding="utf-8")
    return out


class TheSeal(unittest.TestCase):
    """Case 39: the candidate tool seals the exact archive and binds its ZIP identity."""

    @classmethod
    def setUpClass(cls):
        cls.cbox = _load("f1_s14a_cbox", CBOX)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-seal-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_seal_writes_the_archive_and_binds_its_zip_hash_into_the_manifest(self):
        out = _candidate_dir(self.tmp, self.cbox, "0" * 40)
        sealed = self.cbox.seal_archive(out)
        archive = out / self.cbox.ARCHIVE_NAME
        self.assertTrue(archive.is_file())
        manifest = json.loads((out / self.cbox.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(manifest["archive_name"], self.cbox.ARCHIVE_NAME)
        self.assertEqual(manifest["archive_sha256"], sealed["archive_sha256"])
        self.assertEqual(release_package.hash_final_zip(archive), manifest["archive_sha256"],
                         "the identity is the ZIP bytes' hash, the domain the freeze reads")
        self.assertNotEqual(manifest["archive_sha256"], manifest["package_sha256"],
                            "the tree fold and the ZIP hash are different numbers, on purpose")
        self.assertTrue(manifest.get("archive_sealed_at"))
        # re-sealing re-binds; the manifest's tree digest is left as the tool computed it
        again = self.cbox.seal_archive(out)
        self.assertEqual(json.loads((out / self.cbox.MANIFEST_NAME).read_text())["archive_sha256"],
                         again["archive_sha256"])
        self.assertEqual(json.loads((out / self.cbox.MANIFEST_NAME).read_text())["package_sha256"],
                         manifest["package_sha256"])

    def test_seal_refuses_a_box_that_no_longer_folds_to_its_manifest(self):
        out = _candidate_dir(self.tmp, self.cbox, "0" * 40)
        (out / "box" / "AGENT-ORIENTATION.md").write_text("# changed after the manifest\n", encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            self.cbox.seal_archive(out)
        self.assertIn("changed after its manifest was written", str(ctx.exception))
        self.assertFalse((out / self.cbox.ARCHIVE_NAME).exists(), "nothing sealed over a mismatch")

    def test_seal_refuses_an_archive_whose_members_differ_from_the_manifest(self):
        """Argus's second probe (14a pre-handoff review): the box passes the fold check,
        then one file changes WHILE make_archive walks the tree and is restored after.
        The archive's members are digested after archiving; they are not the manifest's
        inventory, so nothing is sealed, nothing is bound, and the reason names the file."""
        out = _candidate_dir(self.tmp, self.cbox, "0" * 40)
        target = out / "box" / "AGENT-ORIENTATION.md"
        original = target.read_bytes()
        real = shutil.make_archive

        def race(*args, **kwargs):
            target.write_text("changed during archive construction\n", encoding="utf-8")
            try:
                return real(*args, **kwargs)
            finally:
                target.write_bytes(original)

        with mock.patch.object(shutil, "make_archive", side_effect=race):
            with self.assertRaises(SystemExit) as ctx:
                self.cbox.seal_archive(out)
        self.assertIn("does not contain the tree its manifest describes", str(ctx.exception))
        self.assertIn("1 changed: AGENT-ORIENTATION.md", str(ctx.exception))
        self.assertFalse((out / self.cbox.ARCHIVE_NAME).exists(), "the inconsistent archive was removed")
        manifest = json.loads((out / self.cbox.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertNotIn("archive_sha256", manifest, "nothing was bound")

    def test_digest_archive_is_digest_tree_read_from_the_members(self):
        """One definition of 'the tree', asked of the archive: same files, same digests,
        same folds as the directory; directory entries skipped; an escaping name refused."""
        out = _candidate_dir(self.tmp, self.cbox, "0" * 40)
        sealed = self.cbox.seal_archive(out)
        files, package_sha, content_sha = self.cbox.digest_tree(out / "box")
        members, archive_fold, archive_content = self.cbox.digest_archive(out / self.cbox.ARCHIVE_NAME)
        self.assertEqual(members, files)
        self.assertEqual((archive_fold, archive_content), (package_sha, content_sha))
        self.assertEqual(sealed["members"], len(files))
        with zipfile.ZipFile(out / self.cbox.ARCHIVE_NAME) as zf:
            self.assertTrue(any(i.is_dir() for i in zf.infolist()), "the fixture archive carries directory entries")
        rogue = self.tmp / "rogue.zip"
        with zipfile.ZipFile(rogue, "w") as zf:
            zf.writestr("../escape.txt", "no")
        with self.assertRaises(ValueError):
            self.cbox.digest_archive(rogue)
        # Argus's follow-up (review 161): two members with one name are refused before any
        # mapping is built — a dictionary would keep the last and lose the first's bytes.
        twice = self.tmp / "twice.zip"
        with zipfile.ZipFile(twice, "w") as zf:
            zf.writestr("AGENT-ORIENTATION.md", "# first, unvalidated\n")
            zf.writestr("AGENT-ORIENTATION.md", "# orientation\n")
        with self.assertRaises(ValueError) as ctx:
            self.cbox.digest_archive(twice)
        self.assertIn("appears more than once", str(ctx.exception))
        # ...and a manifest INSIDE the archive is a member like any other, never skipped.
        with_manifest = self.tmp / "with-manifest.zip"
        with zipfile.ZipFile(out / self.cbox.ARCHIVE_NAME) as src, zipfile.ZipFile(with_manifest, "w") as dst:
            for info in src.infolist():
                dst.writestr(info, src.read(info))
            dst.writestr(self.cbox.MANIFEST_NAME, "{}")
        counted, _, _ = self.cbox.digest_archive(with_manifest)
        self.assertIn(self.cbox.MANIFEST_NAME, counted)
        self.assertEqual(len(counted), len(files) + 1)

    def test_the_source_commit_is_always_a_resolved_sha(self):
        """Provenance the reuse predicate can compare: `--commit HEAD` used to record the
        literal "HEAD" (found by the real reuse integration's first run). Any ref resolves
        to the commit it names, the default is the same answer, and a non-commit refuses."""
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(self.cbox.ROOT),
                              capture_output=True, text=True).stdout.strip()
        self.assertRegex(head, r"^[0-9a-f]{40}$")
        self.assertEqual(self.cbox.source_commit("HEAD"), head)
        self.assertEqual(self.cbox.source_commit(None), head)
        self.assertEqual(self.cbox.source_commit(head[:12]), head, "an abbreviated sha resolves too")
        with self.assertRaises(SystemExit) as ctx:
            self.cbox.source_commit("no-such-ref-f1-s14a")
        self.assertIn("cannot resolve", str(ctx.exception))

    def test_the_cli_seal_mode_seals_and_does_nothing_else(self):
        out = _candidate_dir(self.tmp, self.cbox, "0" * 40)
        proc = subprocess.run([sys.executable, "-B", str(CBOX), "--seal-archive", str(out)],
                              capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("archive_sha:", proc.stdout)
        self.assertTrue((out / self.cbox.ARCHIVE_NAME).is_file())


class TheArchivePredicate(unittest.TestCase):
    """Case 40: eligibility is the tree predicate PLUS the declared version PLUS the
    archive's own bytes, and every mismatch is named."""

    @classmethod
    def setUpClass(cls):
        cls.cbox = _load("f1_s14a_cbox_pred", CBOX)
        cls.build = _load("f1_s14a_build_pred", BUILD)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-pred-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tree, self.head = _git_tree(self.tmp)
        self.out = _candidate_dir(self.tmp, self.cbox, self.head)
        self.cbox.seal_archive(self.out)

    def manifest(self) -> dict:
        return json.loads((self.out / self.cbox.MANIFEST_NAME).read_text(encoding="utf-8"))

    def write_manifest(self, manifest: dict) -> None:
        (self.out / self.cbox.MANIFEST_NAME).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                                        encoding="utf-8")

    def test_an_eligible_directory_names_its_archive(self):
        ok, reason, archive = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
        self.assertTrue(ok, reason)
        self.assertEqual(Path(archive), self.out / self.cbox.ARCHIVE_NAME)
        self.assertIn("ZIP-byte domain", reason)
        self.assertIn(self.head[:12], reason, "the tree predicate's own reason rides along")

    def test_every_mismatch_is_named_and_the_old_box_falls_back_by_name(self):
        m = self.manifest()
        with self.subTest("target version the box does not declare"):
            ok, reason, archive = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.8")
            self.assertFalse(ok)
            self.assertIn("declares version 9.9.9 and this release is 9.9.8", reason)
            self.assertIsNone(archive)
        with self.subTest("an older box with no bound archive identity"):
            old = {k: v for k, v in m.items() if k not in ("archive_name", "archive_sha256", "archive_sealed_at")}
            self.write_manifest(old)
            ok, reason, _ = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
            self.assertFalse(ok)
            self.assertIn("binds no archive identity", reason)
            self.write_manifest(m)
        with self.subTest("archive edited after sealing"):
            archive = self.out / self.cbox.ARCHIVE_NAME
            archive.write_bytes(archive.read_bytes() + b"\x00")
            ok, reason, _ = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
            self.assertFalse(ok)
            self.assertIn("changed after it was sealed", reason)
            self.cbox.seal_archive(self.out)
        with self.subTest("archive missing"):
            (self.out / self.cbox.ARCHIVE_NAME).unlink()
            ok, reason, _ = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
            self.assertFalse(ok)
            self.assertIn("is not there", reason)
            self.cbox.seal_archive(self.out)
        with self.subTest("dirty tree: the tree predicate's own refusal, first"):
            (self.tree / "keep.txt").write_text("two\n", encoding="utf-8")
            ok, reason, _ = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
            self.assertFalse(ok)
            self.assertIn("dirty", reason)

    def test_an_archive_of_other_content_with_an_accurate_byte_hash_is_not_reusable(self):
        """Argus's first probe (14a pre-handoff review): a valid ZIP holding only
        different-package.txt, with archive_sha256 re-bound to its true byte hash. The
        tree predicate passes (the box directory is fine) and the byte hash passes (the
        archive is unchanged since 'sealing'); the member inventory is not the
        manifest's, so it is named and refused. The one-member variant — the same files,
        one of them with other bytes — is refused the same way. A proper re-seal is
        eligible again, and the reason says the members fold to the manifest's digest."""
        archive = self.out / self.cbox.ARCHIVE_NAME
        m = self.manifest()
        with self.subTest("entirely other content"):
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("different-package.txt", "These are not the validated box bytes.\n")
            rebound = dict(m, archive_sha256=release_package.hash_final_zip(archive))
            self.write_manifest(rebound)
            ok, reason, got = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
            self.assertFalse(ok)
            self.assertIsNone(got)
            self.assertIn("does not contain the tree its manifest describes", reason)
            self.assertIn("3 missing:", reason)
            self.assertIn("1 extra: different-package.txt", reason)
        with self.subTest("the same inventory, one member's bytes changed"):
            with zipfile.ZipFile(archive, "w") as zf:
                for rel in sorted(m["files"]):
                    data = (self.out / "box" / rel).read_bytes()
                    if rel == "AGENT-ORIENTATION.md":
                        data = b"# other orientation\n"
                    zf.writestr(rel, data)
            rebound = dict(m, archive_sha256=release_package.hash_final_zip(archive))
            self.write_manifest(rebound)
            ok, reason, _ = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
            self.assertFalse(ok)
            self.assertIn("1 changed: AGENT-ORIENTATION.md", reason)
        self.write_manifest(m)
        self.cbox.seal_archive(self.out)
        ok, reason, _ = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
        self.assertTrue(ok, reason)
        self.assertIn("members fold to the manifest's tree digest", reason)

    def test_the_inventory_is_the_complete_member_set(self):
        """Argus's follow-up (review 161): a duplicate member name — first with other bytes,
        last with the right ones — and an extra CANDIDATE-BOX-MANIFEST.json inside the ZIP
        both looked like the manifest's three files. Each is refused by name, with an
        accurate archive_sha256 bound, and a proper re-seal is eligible again."""
        archive = self.out / self.cbox.ARCHIVE_NAME
        m = self.manifest()
        with self.subTest("a duplicate member, the last copy correct"):
            with zipfile.ZipFile(archive, "w") as zf:
                for rel in sorted(m["files"]):
                    if rel == "AGENT-ORIENTATION.md":
                        zf.writestr(rel, "# first copy, never validated\n")
                    zf.writestr(rel, (self.out / "box" / rel).read_bytes())
            self.write_manifest(dict(m, archive_sha256=release_package.hash_final_zip(archive)))
            ok, reason, got = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
            self.assertFalse(ok)
            self.assertIsNone(got)
            self.assertIn("cannot be read as a box", reason)
            self.assertIn("appears more than once", reason)
        with self.subTest("an extra manifest member inside the archive"):
            with zipfile.ZipFile(archive, "w") as zf:
                for rel in sorted(m["files"]):
                    zf.writestr(rel, (self.out / "box" / rel).read_bytes())
                zf.writestr(self.cbox.MANIFEST_NAME, json.dumps(m))
            self.write_manifest(dict(m, archive_sha256=release_package.hash_final_zip(archive)))
            ok, reason, _ = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
            self.assertFalse(ok)
            self.assertIn("does not contain the tree its manifest describes", reason)
            self.assertIn(f"1 extra: {self.cbox.MANIFEST_NAME}", reason)
        self.write_manifest(m)
        self.cbox.seal_archive(self.out)
        ok, reason, _ = self.build.candidate_archive_reusable(self.out, self.tree, "9.9.9")
        self.assertTrue(ok, reason)


class TheReusePath(unittest.TestCase):
    """Case 41: on reuse the archive's bytes ARE the package, the gates run over the
    same tree, nothing is re-zipped; on a mismatch nothing is copied and the build
    goes on as before."""

    @classmethod
    def setUpClass(cls):
        cls.cbox = _load("f1_s14a_cbox_path", CBOX)
        cls.build = _load("f1_s14a_build_path", BUILD)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-path-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tree, self.head = _git_tree(self.tmp)
        self.out = _candidate_dir(self.tmp, self.cbox, self.head)
        self.cbox.seal_archive(self.out)
        self.build_dir = self.tmp / "build"
        self.build_dir.mkdir()
        self.dist = self.tmp / "dist"
        self.gates = []
        self.stack = []
        for name in ("step_3c_assert_forward_targets", "step_10b_assert_shipped_tests_collect"):
            self.stack.append(mock.patch.object(self.build, name,
                                                side_effect=lambda d, _n=name: self.gates.append((_n, d))))
        self.stack.append(mock.patch.object(
            self.build, "step_10_9_candidate_gates",
            side_effect=lambda d, a, dist, version_string=None: self.gates.append(("step_10_9_candidate_gates", d))))
        self.markers = []
        self.stack.append(mock.patch.object(self.build, "_write_publish_pending_marker",
                                            side_effect=lambda v: self.markers.append(v)))
        self.stack.append(mock.patch.object(self.build.tropo_roots, "STUDIO_ROOT", str(self.tree)))
        for p in self.stack:
            p.start()
            self.addCleanup(p.stop)

    def test_the_archive_bytes_are_the_package_and_the_gates_ran_over_its_tree(self):
        result = self.build._reuse_candidate_box(str(self.out), "9.9.9", str(self.build_dir),
                                                 str(self.dist), "act-uid")
        self.assertIsNotNone(result)
        manifest = json.loads((self.out / self.cbox.MANIFEST_NAME).read_text(encoding="utf-8"))
        package = self.dist / "tropo-os-v9.9.9.zip"
        self.assertTrue(package.is_file())
        self.assertEqual(release_package.hash_final_zip(package), manifest["archive_sha256"],
                         "byte for byte the sealed archive: the release identity is the candidate's")
        self.assertEqual(result["archive_sha256"], manifest["archive_sha256"])
        self.assertEqual([g[0] for g in self.gates],
                         ["step_3c_assert_forward_targets", "step_10b_assert_shipped_tests_collect",
                          "step_10_9_candidate_gates"])
        self.assertTrue(all(Path(g[1]) == self.build_dir for g in self.gates), self.gates)
        self.assertTrue((self.build_dir / "AGENT-ORIENTATION.md").is_file(), "the tree was copied for the gates")
        self.assertEqual(self.markers, ["9.9.9"], "the publish-pending marker the zip step would have written")

    def test_the_archive_alone_is_the_box_the_gates_read(self):
        """The gates inspect the archive's own bytes, never the directory beside the
        manifest (Argus, finding 1). With the box directory gone the archive and its
        manifest still prove the tree, the reuse unpacks the ARCHIVE into the build
        directory, and the package is its bytes. (A directory copy would have nothing to
        copy here — which is how M14a-14 turns this red.)"""
        shutil.rmtree(self.out / "box")
        result = self.build._reuse_candidate_box(str(self.out), "9.9.9", str(self.build_dir),
                                                 str(self.dist), "act-uid")
        self.assertIsNotNone(result)
        manifest = json.loads((self.out / self.cbox.MANIFEST_NAME).read_text(encoding="utf-8"))
        with zipfile.ZipFile(self.out / self.cbox.ARCHIVE_NAME) as zf:
            for rel in manifest["files"]:
                self.assertEqual((self.build_dir / rel).read_bytes(), zf.read(rel),
                                 f"{rel} in the build directory is the archive member's bytes")
        files, fold, _ = self.cbox.digest_tree(self.build_dir)
        self.assertEqual(fold, manifest["package_sha256"], "the unpacked tree IS the manifest's tree")
        self.assertEqual((self.dist / "tropo-os-v9.9.9.zip").read_bytes(),
                         (self.out / self.cbox.ARCHIVE_NAME).read_bytes())
        self.assertEqual([g[0] for g in self.gates],
                         ["step_3c_assert_forward_targets", "step_10b_assert_shipped_tests_collect",
                          "step_10_9_candidate_gates"])

    def test_a_mismatch_copies_nothing_and_hands_back_the_normal_path(self):
        result = self.build._reuse_candidate_box(str(self.out), "9.9.8", str(self.build_dir),
                                                 str(self.dist), "act-uid")
        self.assertIsNone(result)
        self.assertFalse((self.dist / "tropo-os-v9.9.8.zip").exists())
        self.assertEqual(self.gates, [])
        self.assertFalse(any(self.build_dir.iterdir()))

    def test_a_copy_that_does_not_preserve_the_bytes_refuses(self):
        """The reuse path proves its own copy: if the package on disk does not hash to
        the sealed archive, it is a refusal, never a package."""
        original = shutil.copyfile

        def corrupting_copy(src, dst, *a, **kw):
            original(src, dst, *a, **kw)
            with open(dst, "ab") as fh:
                fh.write(b"\x00")
            return dst

        # The build binds release_package under its own module name (tropo_release_package),
        # so the refusal class it raises is the one on the build module, not this file's import.
        with mock.patch.object(self.build.shutil, "copyfile", side_effect=corrupting_copy):
            with self.assertRaises(self.build.release_package.PackageRefusal) as ctx:
                self.build._reuse_candidate_box(str(self.out), "9.9.9", str(self.build_dir),
                                                str(self.dist), "act-uid")
        self.assertIn("did not preserve the bytes", str(ctx.exception))


class TheWiring(unittest.TestCase):
    """Case 42: the flag reaches the build, the assembly is skipped only on reuse, the
    walker passes the directory, the lane gates a scratch copy and verifies the builder's
    seal read-only (Argus A180, defect f01550956a98)."""

    def test_the_build_parses_the_flag_and_guards_the_whole_assembly(self):
        src = BUILD.read_text(encoding="utf-8")
        self.assertIn("elif arg == '--reuse-candidate-box' and i + 1 < len(sys.argv):", src)
        self.assertIn("reused = _reuse_candidate_box(reuse_candidate_box, new_version, build_dir, dist_dir,", src)
        self.assertIn("\n    if reused is None:\n", src)
        self.assertIn("\n        step_3a_regenerate_catalogs()\n", src, "the first assembly step is under the guard")
        self.assertIn("\n        step_11_zip_and_upload(build_dir, new_version, dist_dir, DRY_RUN)\n", src,
                      "the zip step is under the guard: a reused archive is never re-zipped")
        self.assertLess(src.index("reused = _reuse_candidate_box("), src.index("\n    if reused is None:\n"))
        self.assertIn("stage6_freeze_package(_stage6_identity, _zip_file, new_version, legs=_stage6_legs,\n"
                      "                              reused=reused)", src,
                      "the freeze hashes whatever sits at the package path — on reuse, the archive copy — "
                      "and records what was reused on the candidate event")
        self.assertIn('payload["reused_candidate_archive"] = {', src)

    def test_nothing_after_the_guard_reads_a_name_bound_only_inside_it(self):
        """The seam proof: on the reuse path the guarded assembly never runs, so any
        name the code after the guard reads must be bound before or beside the guard.
        (The first build of this step read `missing` — bound by the manifest copy —
        in the build-complete report; a NameError after the freeze, caught here.)"""
        import ast  # noqa: PLC0415

        tree = ast.parse(BUILD.read_text(encoding="utf-8"))
        main_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        guard_at = next(i for i, n in enumerate(main_fn.body)
                        if isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
                        and isinstance(n.test.left, ast.Name) and n.test.left.id == "reused"
                        and isinstance(n.test.ops[0], ast.Is))
        guard, before, after = main_fn.body[guard_at], main_fn.body[:guard_at], main_fn.body[guard_at + 1:]

        def stored(nodes):
            names = set()
            for node in nodes:
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                        names.add(sub.id)
                    elif isinstance(sub, ast.ExceptHandler) and sub.name:
                        names.add(sub.name)
            return names

        def loaded(nodes):
            names = {}
            for node in nodes:
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                        names.setdefault(sub.id, sub.lineno)
            return names

        params = {a.arg for a in main_fn.args.args + main_fn.args.kwonlyargs}
        only_inside = stored([guard]) - stored(before) - params
        self.assertGreater(len(only_inside), 10, "the guard still encloses the assembly's own names")
        read_after = loaded(after)
        leaks = sorted((name, read_after[name]) for name in only_inside if name in read_after)
        self.assertEqual(leaks, [], f"read after the guard but bound only inside it: {leaks}")


    def test_the_lane_verifies_the_builders_seal_and_never_reseals(self):
        """Argus A180 (defect f01550956a98): the builder's seal is the only seal. The lane
        never re-seals and never purges the canonical box; it verifies read-only, after the
        gates and before the trigger and the box upload, and keeps the gate reports in
        their own artifact."""
        import yaml  # noqa: PLC0415

        doc = yaml.safe_load(LANE.read_text(encoding="utf-8"))
        steps = doc["jobs"]["candidate"]["steps"]
        runs = [str(s.get("run") or "") for s in steps]
        names = [str(s.get("name") or "") for s in steps]
        self.assertEqual([r for r in runs if "--seal-archive" in r], [], "the lane never seals a second time")
        self.assertEqual([r for r in runs if "step_10_2_purge_run_local_artifacts" in r], [],
                         "no re-freeze: the canonical box is never touched, so there is nothing to purge")
        verify = [i for i, r in enumerate(runs) if "--verify-sealed" in r]
        self.assertEqual(len(verify), 1)
        verify = verify[0]
        self.assertIn('--verify-sealed "${RUNNER_TEMP}/candidate"', runs[verify])
        gates = next(i for i, r in enumerate(runs) if "--phase candidate" in r)
        self.assertIn('--extracted-tree "${RUNNER_TEMP}/candidate-gates/box"', runs[gates])
        self.assertNotIn("${RUNNER_TEMP}/candidate/box", runs[gates], "the gates never read the canonical box")
        self.assertLess(gates, verify)
        # The box upload is found by the artifact it keeps, not by position: which upload
        # comes first is the promote static contract's claim, not this one's.
        box_uploads = [i for i, s in enumerate(steps)
                       if str(s.get("uses", "")).startswith("actions/upload-artifact")
                       and (s.get("with") or {}).get("name") == "candidate-${{ github.sha }}"]
        self.assertEqual(len(box_uploads), 1, "exactly one upload keeps the box")
        upload = box_uploads[0]
        self.assertLess(verify, upload)
        self.assertEqual(steps[upload]["with"]["path"], "${{ runner.temp }}/candidate",
                         "the box upload keeps the whole directory, so the sealed archive travels beside the manifest")
        reports = [s for s in steps if (s.get("with") or {}).get("name") == "candidate-gate-reports-${{ github.sha }}"]
        self.assertEqual(len(reports), 1, "the gate reports are kept, in their own artifact")
        self.assertEqual(reports[0]["with"]["path"], "${{ runner.temp }}/candidate-gate-reports")
        self.assertEqual(reports[0].get("if"), "always()")
        # Argus's findings 2 and 3 (14a pre-handoff review): the trigger evaluates the
        # verified sealed candidate and binds to its archive identity; the verification
        # keeps a refusing producer's exit through tee.
        trigger = next(i for i, r in enumerate(runs) if "tropo-candidate-rehearsal.py evaluate" in r)
        self.assertLess(verify, trigger, "the trigger runs after the seal is verified")
        self.assertLess(trigger, upload)
        self.assertIn('m.get("archive_sha256")', runs[trigger])
        self.assertNotIn('["package_sha256"]', runs[trigger])
        self.assertIn("set -o pipefail", runs[verify])
        self.assertNotIn("continue-on-error", steps[verify], "a refused verification fails the lane")
        self.assertIn("Build the candidate box from HEAD", names)

    def _lane_step(self, prefix: str) -> dict:
        import yaml  # noqa: PLC0415

        steps = yaml.safe_load(LANE.read_text(encoding="utf-8"))["jobs"]["candidate"]["steps"]
        hits = [s for s in steps if str(s.get("name") or "").startswith(prefix)]
        self.assertEqual(len(hits), 1, prefix)
        return hits[0]

    def _bash_e(self, script: str, runner_temp: Path, path_prefix: Path | None = None,
                cwd: Path = STUDIO) -> subprocess.CompletedProcess:
        """The step's own shell, the way Actions runs `run:` with no shell named: bash -e,
        NO pipefail. That is the shell under which the seal's refusal used to vanish.

        GUARDED (f0159ebc3e7b): a step shell runs in a real repository, so the repository's
        shallow state and .git/config must be the same after it as before, checked in a
        `finally` so a step that times out after doing the damage still fails by assertion.
        The environment drops GIT_*, so the step's git operates on `cwd`, the repository the
        guard reads (git_env's containment rule), and carries the tool-log telemetry pair."""
        env = git_env.child_env_keeping_telemetry(strip=("GIT_",))
        env.update(RUNNER_TEMP=str(runner_temp), GITHUB_STEP_SUMMARY=str(runner_temp / "summary.md"))
        if path_prefix is not None:
            env["PATH"] = f"{path_prefix}{os.pathsep}{env.get('PATH', '')}"
        before = git_env.repository_state(cwd)
        try:
            return subprocess.run(["bash", "--noprofile", "--norc", "-e", "-c", script],
                                  cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
        finally:
            self.assertEqual(git_env.repository_state(cwd), before,
                             f"f0159ebc3e7b: a workflow step's shell changed the shallow state or "
                             f".git/config of the repository at {cwd}")

    @staticmethod
    def _sealed_fixture(tmp: Path, cbox) -> Path:
        """${RUNNER_TEMP}/candidate as the builder leaves it: box/, manifest, and the
        builder's own seal. Carries a .py so a gate that runs code can leave bytecode, and
        the manifest keys the lane's digest-report step reads."""
        out = _candidate_dir(tmp, cbox, "0" * 40)
        (out / "box" / "vault" / "tools").mkdir(parents=True)
        (out / "box" / "vault" / "tools" / "tool.py").write_text("VALUE = 1\n", encoding="utf-8")
        manifest_path = out / cbox.MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files, package_sha, content_sha = cbox.digest_tree(out / "box")
        manifest.update(files=files, package_sha256=package_sha, content_sha256=content_sha,
                        file_count=len(files), ship_artifact_entries=0)
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        cbox.seal_archive(out)
        (tmp / "summary.md").write_text("", encoding="utf-8")
        return out

    @staticmethod
    def _snapshot(out: Path) -> dict:
        """Every byte under ${RUNNER_TEMP}/candidate: box/, the archive and the manifest."""
        import hashlib  # noqa: PLC0415

        return {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(out.rglob("*")) if p.is_file()}

    def _shim(self, tmp: Path) -> Path:
        """A `python3` on PATH that runs the real interpreter for every step, except: the
        release preflight becomes a gate that writes test-report.md and REAL bytecode into
        whatever --extracted-tree it is handed (as build-box-self-test does), and the
        source-index rebuild is a no-op. The YAML text itself runs unmodified."""
        bin_dir = tmp / "shim-bin"
        bin_dir.mkdir()
        gate = tmp / "fake_gate.py"
        gate.write_text(
            "import os, pathlib, py_compile, sys\n"
            "args = sys.argv[2:]\n"
            "tree = pathlib.Path(args[args.index('--extracted-tree') + 1])\n"
            "with open(os.environ['FAKE_GATE_LOG'], 'a') as fh:\n"
            "    fh.write(str(tree) + '\\n')\n"
            "(tree / 'test-report.md').write_text('# test report written by a gate\\n')\n"
            # Real bytecode at the in-tree location, named explicitly: a pycache_prefix
            # (macOS's system Python sets one) would otherwise put it outside the tree.
            "src = tree / 'vault' / 'tools' / 'tool.py'\n"
            "tag = sys.implementation.cache_tag\n"
            "py_compile.compile(str(src), cfile=str(src.parent / '__pycache__' / f'tool.{tag}.pyc'), doraise=True)\n"
            "print('fake-gate PASS: wrote test-report.md and bytecode into', tree)\n",
            encoding="utf-8")
        shim = bin_dir / "python3"
        shim.write_text(
            "#!/bin/bash\n"
            "for a in \"$@\"; do\n"
            "  case \"$a\" in\n"
            "    *tropo-rebuild-index.py) echo 'shim: index rebuild skipped'; exit 0;;\n"
            f"    *tropo-release-preflight.py) exec {sys.executable} {gate} \"$@\";;\n"
            "  esac\n"
            "done\n"
            f"exec {sys.executable} \"$@\"\n",
            encoding="utf-8")
        shim.chmod(0o755)
        return bin_dir

    def _lane_segment(self) -> list:
        """Every `run:` step after the box build and before the trigger, in file order:
        the steps that execute between the builder's seal and the first reader of it."""
        import yaml  # noqa: PLC0415

        steps = yaml.safe_load(LANE.read_text(encoding="utf-8"))["jobs"]["candidate"]["steps"]
        names = [str(s.get("name") or "") for s in steps]
        start = names.index("Build the candidate box from HEAD")
        end = next(i for i, s in enumerate(steps)
                   if "tropo-candidate-rehearsal.py evaluate" in str(s.get("run") or ""))
        segment = [s for s in steps[start + 1:end] if s.get("run")]
        self.assertGreaterEqual(len(segment), 5, [s.get("name") for s in segment])
        return segment

    def test_the_lane_steps_leave_the_sealed_candidate_exact_and_keep_the_gate_reports(self):
        """Acceptance (Argus A180): the ACTUAL YAML shell of every step between the build and
        the trigger, run in order on a disposable sealed fixture, with a gate that writes
        test-report.md and bytecode. The original tree, the ZIP bytes and the manifest
        (inventory and every other byte) stay exact; the gate really wrote, on the scratch
        copy; its report is kept outside the identity; the verification passes."""
        cbox = _load("f1_s14a_cbox_lane_e2e", CBOX)
        tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-lane-e2e-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        out = self._sealed_fixture(tmp, cbox)  # ${RUNNER_TEMP}/candidate
        shim = self._shim(tmp)
        os.environ["FAKE_GATE_LOG"] = str(tmp / "gate.log")
        self.addCleanup(os.environ.pop, "FAKE_GATE_LOG", None)
        before = self._snapshot(out)
        zip_before = (out / cbox.ARCHIVE_NAME).read_bytes()
        manifest_before = (out / cbox.MANIFEST_NAME).read_bytes()
        ran, not_run = [], []
        for step in self._lane_segment():
            if step["name"] == ZERO_CHANGE_REBUILD:
                # Asserted structurally, never executed here (f0159ebc3e7b): it fetches --depth 1
                # into the repository it runs in and builds a whole release. Named, and the skip
                # is asserted below, so a renamed step runs (and meets the guard) rather than
                # vanishing.
                not_run.append(step["name"])
                continue
            proc = self._bash_e(step["run"], tmp, shim)
            ran.append(step["name"])
            self.assertEqual(proc.returncode, 0, f"{step['name']}: {proc.stdout}{proc.stderr}")
        self.assertEqual(not_run, [ZERO_CHANGE_REBUILD], ran)
        self.assertTrue(any("--verify-sealed" in s["run"] for s in self._lane_segment()))
        # the gate ran, and wrote, on the scratch copy only
        gated = (tmp / "gate.log").read_text(encoding="utf-8").split()
        self.assertEqual(gated, [str(tmp / "candidate-gates" / "box")], ran)
        scratch = tmp / "candidate-gates" / "box"
        self.assertTrue((scratch / "test-report.md").is_file())
        self.assertTrue(list(scratch.rglob("*.pyc")), "the gate left real bytecode in the scratch copy")
        # the sealed candidate is exact
        self.assertEqual((out / cbox.ARCHIVE_NAME).read_bytes(), zip_before, "ZIP bytes unchanged")
        self.assertEqual((out / cbox.MANIFEST_NAME).read_bytes(), manifest_before, "manifest bytes unchanged")
        files, fold, _ = cbox.digest_tree(out / "box")
        self.assertEqual(files, json.loads(manifest_before)["files"], "the original tree is the manifest's inventory")
        self.assertEqual(self._snapshot(out), before, "no file added, removed or changed under the candidate")
        # the reports are kept, outside the identity
        reports = tmp / "candidate-gate-reports"
        self.assertEqual((reports / "scratch-delta" / "test-report.md").read_text(encoding="utf-8"),
                         "# test report written by a gate\n")
        self.assertIn("fake-gate PASS", (reports / "candidate-gates.md").read_text(encoding="utf-8"))
        delta = json.loads((reports / "scratch-delta.json").read_text(encoding="utf-8"))
        self.assertIn("test-report.md", delta["kept"])
        self.assertTrue(delta["bytecode_not_kept"], "bytecode is named, not kept")
        self.assertFalse(any(k.endswith(".pyc") for k in delta["kept"]))
        self.assertIn("VERIFIED", (tmp / "summary.md").read_text(encoding="utf-8"))

    def test_the_zero_change_rebuild_is_asserted_in_the_segment_not_executed(self):
        """f0159ebc3e7b: the rebuild step fetches `--depth 1` into whatever repository it runs
        in, which writes .git/shallow even into a full clone, and then builds a whole release.
        The lane's own nightly leg runs it for real; here it is pinned by structure: present
        once, inside the segment between the box build and the trigger, and under pipefail."""
        segment = self._lane_segment()
        names = [s["name"] for s in segment]
        self.assertEqual(names.count(ZERO_CHANGE_REBUILD), 1, names)
        run = segment[names.index(ZERO_CHANGE_REBUILD)]["run"]
        self.assertEqual(run.lstrip().splitlines()[0].strip(), "set -o pipefail",
                         "the step's shell must be under pipefail before its first pipe")
        # Why it is not executed here. If the fetch is ever removed, executing it may be
        # right again: revisit the skip rather than keep it by habit.
        self.assertIn("fetch --depth 1", run)

    def test_the_repository_guard_fails_a_step_shell_that_changes_the_repository(self):
        """The guard's own pair, offline, in throwaway repositories: a shell that touches no git
        passes; a real `git fetch --depth 1` into a FULL clone (from a local bare origin, the
        exact mechanism of f0159ebc3e7b) fails it by assertion, and really did shallow the
        clone; a config write fails it too; a directory that is no repository passes."""
        tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-guard-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        seed = git_env.init_repo(tmp / "seed")
        for message in ("one", "two"):
            git_env.git_run("commit", "--allow-empty", "-m", message, cwd=seed)
        origin = tmp / "origin.git"
        git_env.git_run("clone", "--bare", str(seed), str(origin), cwd=tmp)

        def full_clone(name: str) -> Path:
            work = tmp / name
            git_env.git_run("clone", str(origin), str(work), cwd=tmp)
            self.assertEqual(git_env.repository_state(work)[0], "false", "fixture premise: a full clone")
            return work

        work = full_clone("fetch")
        self._bash_e("true", tmp, cwd=work)  # control: nothing changed, nothing raised
        head = git_env.git_run("rev-parse", "HEAD", cwd=work).stdout.strip()
        with self.assertRaises(AssertionError) as caught:
            self._bash_e(f"git fetch --depth 1 origin {head}", tmp, cwd=work)
        self.assertIn("f0159ebc3e7b", str(caught.exception))
        self.assertEqual(git_env.repository_state(work)[0], "true", "the fetch really shallowed the clone")

        work = full_clone("config")
        with self.assertRaises(AssertionError):
            self._bash_e("git config tropo.guardprobe 1", tmp, cwd=work)

        plain = tmp / "not-a-repository"
        plain.mkdir()
        self._bash_e("true", tmp, cwd=plain)

    def test_the_lane_scratch_copy_step_refuses_a_copy_that_is_not_the_sealed_tree(self):
        """The gates must judge the sealed bytes. The copy step's exact shell proves its copy
        folds to the manifest's inventory before any gate reads it: a clean sealed fixture
        copies (exit 0, the copy is the tree); a canonical box that drifted after its manifest
        makes the copy step fail under bash -e, so no gate row describes other bytes."""
        step = self._lane_step("Copy the sealed box to a scratch tree")
        cbox = _load("f1_s14a_cbox_lane_copy", CBOX)
        tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-lane-copy-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        out = self._sealed_fixture(tmp, cbox)
        proc = self._bash_e(step["run"], tmp)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        files, _, _ = cbox.digest_tree(tmp / "candidate-gates" / "box")
        self.assertEqual(files, json.loads((out / cbox.MANIFEST_NAME).read_text(encoding="utf-8"))["files"])
        self.assertTrue((tmp / "candidate-gate-reports").is_dir())
        drift = Path(tempfile.mkdtemp(prefix="f1-s14a-lane-copy-")).resolve()
        self.addCleanup(shutil.rmtree, drift, True)
        out = self._sealed_fixture(drift, cbox)
        (out / "box" / "AGENT-ORIENTATION.md").write_text("drifted before the gates\n", encoding="utf-8")
        proc = self._bash_e(step["run"], drift)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("the scratch copy is not the sealed tree", proc.stderr)

    def test_the_lane_verify_step_refuses_every_planted_change_under_plain_bash_e_and_tee(self):
        """Argus A180 planted negatives, through the verify step's exact shell under bash -e
        (no pipefail from the runner) with its tee: a canonical post-manifest edit, the
        historical defect (test-report.md and bytecode in the canonical box), a modified
        archive, and a manifest whose inventory was edited. Each fails the step with the
        verifier's own exit status, and none is blessed: the manifest and archive bytes are
        exactly what they were before the refusal. A clean fixture verifies (exit 0)."""
        step = self._lane_step("Verify the sealed candidate")
        cbox = _load("f1_s14a_cbox_lane_verify", CBOX)

        def plant_edit(out):
            (out / "box" / "AGENT-ORIENTATION.md").write_text("changed after the manifest\n", encoding="utf-8")

        def plant_report(out):
            (out / "box" / "test-report.md").write_text("# a gate wrote into the canonical box\n", encoding="utf-8")
            pyc = out / "box" / "vault" / "tools" / "__pycache__" / "tool.cpython-39.pyc"
            pyc.parent.mkdir()
            pyc.write_bytes(b"\x00bytecode")

        def plant_archive(out):
            archive = out / cbox.ARCHIVE_NAME
            archive.write_bytes(archive.read_bytes() + b"\x00")

        def plant_inventory(out):
            path = out / cbox.MANIFEST_NAME
            m = json.loads(path.read_text(encoding="utf-8"))
            m["files"]["AGENT-ORIENTATION.md"] = "0" * 64
            path.write_text(json.dumps(m, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        cases = (("clean", None, 0, "VERIFIED"),
                 ("canonical post-manifest edit", plant_edit, 1, "the box changed after its manifest was written"),
                 ("gate output in the canonical box", plant_report, 1, "2 extra: test-report.md"),
                 ("modified archive", plant_archive, 1, "the archive changed after it was sealed"),
                 ("edited manifest inventory", plant_inventory, 1, "does not contain the tree its manifest describes"))
        for label, plant, want, text in cases:
            with self.subTest(label):
                tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-lane-verify-")).resolve()
                self.addCleanup(shutil.rmtree, tmp, True)
                out = self._sealed_fixture(tmp, cbox)
                if plant:
                    plant(out)
                archive_bytes = (out / cbox.ARCHIVE_NAME).read_bytes()
                manifest_bytes = (out / cbox.MANIFEST_NAME).read_bytes()
                proc = self._bash_e(step["run"], tmp)
                self.assertEqual(proc.returncode, want, proc.stdout + proc.stderr)
                self.assertIn(text, proc.stdout + proc.stderr + (tmp / "summary.md").read_text(encoding="utf-8"))
                if want:
                    self.assertIn("REFUSED", proc.stderr)
                self.assertEqual((out / cbox.ARCHIVE_NAME).read_bytes(), archive_bytes, "verification wrote no archive")
                self.assertEqual((out / cbox.MANIFEST_NAME).read_bytes(), manifest_bytes, "verification wrote no manifest")
        with self.subTest("nothing to verify"):
            tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-lane-verify-")).resolve()
            self.addCleanup(shutil.rmtree, tmp, True)
            out = self._sealed_fixture(tmp, cbox)
            shutil.rmtree(out / "box")
            proc = self._bash_e(step["run"], tmp)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("nothing to verify", proc.stderr)

    def test_the_lane_trigger_names_the_sealed_archive_identity_and_refuses_an_unbound_box(self):
        """Argus's third probe: the trigger's report named the tree fold. The step now runs
        after the seal and reads archive_sha256, so its report names the sealed archive; a
        manifest that binds no archive identity makes the step refuse (exit 4, the
        trigger's REFUSED code) and write no report."""
        step = self._lane_step("Does this candidate owe")
        cbox = _load("f1_s14a_cbox_lane_trigger", CBOX)
        tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-lane-trigger-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        out = _candidate_dir(tmp, cbox, "0" * 40)
        cbox.seal_archive(out)
        (tmp / "summary.md").write_text("", encoding="utf-8")
        proc = self._bash_e(step["run"], tmp)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads((tmp / "candidate-rehearsal" / "report.json").read_text(encoding="utf-8"))
        manifest = json.loads((out / cbox.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(report["candidate_sha256"], manifest["archive_sha256"])
        self.assertNotEqual(report["candidate_sha256"], manifest["package_sha256"],
                            "the report names the archive, never the tree fold")
        shutil.rmtree(tmp / "candidate-rehearsal")
        unbound = {k: v for k, v in manifest.items() if not k.startswith("archive_")}
        (out / cbox.MANIFEST_NAME).write_text(json.dumps(unbound), encoding="utf-8")
        proc = self._bash_e(step["run"], tmp)
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        self.assertIn("binds no sealed archive identity", proc.stderr)
        self.assertFalse((tmp / "candidate-rehearsal" / "report.json").exists())

    def test_a_local_candidate_build_seals_at_once(self):
        src = CBOX.read_text(encoding="utf-8")
        self.assertIn("    sealed = seal_archive(out)\n", src)
        self.assertIn('parser.add_argument("--seal-archive"', src)


if __name__ == "__main__":
    unittest.main()
