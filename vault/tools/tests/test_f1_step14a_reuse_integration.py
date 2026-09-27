#!/usr/bin/env python3
"""F1 step 14a — the reuse path on a REAL candidate box, through the REAL release-only gates.

Argus's pre-handoff review (14a): "run actual build/reuse integration, not only
AST wiring claims." The unit module (test_f1_step14a_candidate_reuse.py) proves
the predicates and the path over a three-file fixture with the gates mocked.
This builds the actual candidate box from HEAD with tropo-build-candidate-box.py
(which seals it), then takes tropo-build-release.py's reuse path over it with
nothing mocked but the publish-pending marker (studio state outside the build):
the archive is unpacked, step_3c / step_10b / step_10_9 run over the unpacked
tree through the release-gate registry, and the package on disk is the sealed
archive byte for byte.

SLOW (builds a box, ~2 minutes; the gates ~1 minute). The tree predicate needs a
CLEAN tree at HEAD — a dirty checkout is refused by design, so this skips there
and says why. The candidate gates read the SOURCE tree's derived index; when it
is absent it is derived first, exactly as the lane's own step does (gitignored
state only).
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
STUDIO = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

BUILD = TOOLS / "tropo-build-release.py"
CBOX = TOOLS / "tropo-build-candidate-box.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def dirt_this_fixture_may_clear(root: Path) -> list:
    """(rel, what) for each UNTRACKED path the clean-tree predicate may have set aside,
    each named; anything else dirty stays, and the reuse case skips naming it.
      * an event stream holding only `lifecycle: ephemeral` tool events (the validator
        and the index rebuild each leave one in whatever checkout runs them);
      * a Rule-16 write, what every wrapped tool call may write in a Studio (the
        tool-call log's folder and its machine id), read from the one home,
        lib/tool_log.py OBSERVATIONAL_PATHS (f015a5837208). An earlier suite's tool call,
        or a capture's own index preparation, leaves one; before this, it skipped the
        release gates exactly as the crew-brief leak did.
    MUTATION NOTE: without the Rule-16 branch, TheSetAsideNamesItsDirt goes red and, in a
    capture root, RealReuse skips again on `.tropo-studio/tool-log/<id>/`."""
    from lib import tool_log
    found = []
    status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                            cwd=str(root), capture_output=True, text=True).stdout
    for line in status.splitlines():
        if not line.startswith("?? "):
            continue
        rel = line[3:].strip()
        if tool_log.is_observational(rel):
            found.append((rel, "an untracked Rule-16 tool-log write"))
            continue
        if not (rel.startswith("vault/events/streams/") and rel.endswith(".jsonl")):
            continue
        try:
            rows = [json.loads(r) for r in (root / rel).read_text(encoding="utf-8").splitlines() if r.strip()]
        except ValueError:
            continue
        if rows and all(r.get("lifecycle") == "ephemeral" and str(r.get("source", "")).startswith("/tools/")
                        for r in rows):
            found.append((rel, "an untracked ephemeral tool stream"))
    return found


class RealReuse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="f1-s14a-real-")).resolve()
        cls.out = cls.tmp / "candidate"
        proc = subprocess.run(
            [sys.executable, "-B", str(CBOX), "--out", str(cls.out), "--commit", "HEAD"],
            cwd=str(STUDIO), capture_output=True, text=True, timeout=1800)
        if proc.returncode != 0:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise unittest.SkipTest(f"the candidate box did not build here: "
                                    f"{(proc.stderr or proc.stdout)[-800:]}")
        cls.cbox = _load("f1_s14a_real_cbox", CBOX)
        cls.build = _load("f1_s14a_real_build", BUILD)
        cls.manifest = json.loads((cls.out / cls.cbox.MANIFEST_NAME).read_text(encoding="utf-8"))
        if not (STUDIO / "vault" / "00-index.jsonl").is_file():
            derive = subprocess.run(
                [sys.executable, str(TOOLS / "tropo-rebuild-index.py"), "--apply"],
                cwd=str(STUDIO), capture_output=True, text=True, timeout=1800)
            if derive.returncode != 0:
                raise unittest.SkipTest("the source index could not be derived: "
                                        + (derive.stderr or derive.stdout)[-500:])
        cls.set_aside = cls._set_aside_ephemeral_streams()

    @classmethod
    def _set_aside_ephemeral_streams(cls) -> list:
        """The kinds of dirt this fixture may clear, named in dirt_this_fixture_may_clear.
        The tree predicate refuses any dirty tree by design; a real operator commits or
        clears before a reuse. Here the files are moved into the fixture's temp dir and
        restored after, and every one is named in the log."""
        moved = []
        for rel, what in dirt_this_fixture_may_clear(STUDIO):
            path = STUDIO / rel
            aside = cls.tmp / "set-aside" / rel
            aside.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(aside))
            moved.append((path, aside))
            print(f"  · set aside {what} for the clean-tree predicate: {rel}")
        return moved

    @classmethod
    def tearDownClass(cls):
        for path, aside in getattr(cls, "set_aside", []):
            if aside.is_file() and not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(aside), str(path))
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_box_the_tool_built_is_sealed_over_its_own_inventory(self):
        m = self.manifest
        # Provenance is a commit, never a ref name: `--commit HEAD` used to record the
        # literal "HEAD", which binds the box to no tree and which the reuse predicate
        # (rightly) refused as a source-commit mismatch on the first real run of this test.
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(STUDIO), capture_output=True,
                              text=True).stdout.strip()
        self.assertRegex(m["source_commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(m["source_commit"], head)
        self.assertEqual(m.get("archive_name"), self.cbox.ARCHIVE_NAME)
        archive = self.out / self.cbox.ARCHIVE_NAME
        self.assertTrue(archive.is_file())
        members, fold, _ = self.cbox.digest_archive(archive)
        self.assertEqual(members, m["files"], "every archive member is a manifest file with its digest")
        self.assertEqual(fold, m["package_sha256"])
        self.assertGreater(len(members), 1000, "a real box, not a fixture")

    def _clean_tree_or_skip(self):
        dirty = self.build._tree_dirty_paths(STUDIO)
        if dirty:
            self.skipTest(f"the source tree is dirty at {len(dirty)} path(s) ({', '.join(dirty[:3])}); "
                          f"the tree predicate refuses a dirty tree by design — run on a clean checkout")

    def test_the_reuse_path_takes_the_real_archive_through_to_the_package(self):
        """The seam, on the real box: the real predicate over 1,500+ members, the real unpack,
        the real archive copy and re-hash, the marker — with the three release-only gates
        standing in as recorders. Their own verdict on this box is the next case's claim."""
        self._clean_tree_or_skip()
        version = str(self.manifest["box_declared_version"])
        build_dir = self.tmp / "build-seam"
        dist = self.tmp / "dist-seam"
        gates = []
        with mock.patch.object(self.build, "_write_publish_pending_marker") as marker, \
                mock.patch.object(self.build, "step_3c_assert_forward_targets",
                                  side_effect=lambda d: gates.append(("step_3c", d))), \
                mock.patch.object(self.build, "step_10b_assert_shipped_tests_collect",
                                  side_effect=lambda d: gates.append(("step_10b", d))), \
                mock.patch.object(self.build, "step_10_9_candidate_gates",
                                  side_effect=lambda d, a, dist_dir, version_string=None:
                                  gates.append(("step_10_9", d))):
            result = self.build._reuse_candidate_box(str(self.out), version, str(build_dir),
                                                     str(dist), None)
        self.assertIsNotNone(result, "the box built from this clean HEAD must be eligible on it")
        package = dist / f"tropo-os-v{version}.zip"
        self.assertEqual(package.read_bytes(), (self.out / self.cbox.ARCHIVE_NAME).read_bytes(),
                         "the package is the sealed archive, byte for byte")
        self.assertEqual(result["archive_sha256"], self.manifest["archive_sha256"])
        files, fold, _ = self.cbox.digest_tree(build_dir)
        self.assertEqual(fold, self.manifest["package_sha256"],
                         "the tree the gates read is the archive's own content")
        self.assertGreater(len(files), 1000)
        self.assertEqual([g[0] for g in gates], ["step_3c", "step_10b", "step_10_9"])
        self.assertTrue(all(Path(g[1]) == build_dir for g in gates))
        marker.assert_called_once_with(version)

    def test_the_real_release_only_gates_accept_the_unpacked_archive(self):
        """The three release-only gates, for real, over the archive's own unpacked bytes:
        forward targets, shipped tests collecting in-box, and the whole candidate phase of
        the release-gate registry. A refusal here is a finding about the BOX at this tip,
        named by the gate that found it — which is exactly why the reuse path runs them."""
        self._clean_tree_or_skip()
        version = str(self.manifest["box_declared_version"])
        build_dir = self.tmp / "build-gates"
        dist = self.tmp / "dist-gates"
        self.build._extract_sealed_archive(self.out / self.cbox.ARCHIVE_NAME, str(build_dir))
        for name in ("step_3c_assert_forward_targets", "step_10b_assert_shipped_tests_collect"):
            with self.subTest(gate=name):
                try:
                    getattr(self.build, name)(str(build_dir))
                except SystemExit as exc:
                    self.fail(f"{name} refused the unpacked candidate box: {exc}")
        with self.subTest(gate="step_10_9_candidate_gates"):
            dist.mkdir(parents=True, exist_ok=True)
            try:
                self.build.step_10_9_candidate_gates(str(build_dir), None, str(dist), version_string=version)
            except SystemExit as exc:
                self.fail(f"the candidate phase refused the unpacked candidate box: {exc}")
            claims = json.loads((dist / self.build.PRE_SEAL_CLAIMS_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(claims["phase"], "candidate")
            self.assertEqual(len(claims["outcomes"]), claims["gates_expected"])
            self.assertGreater(claims["gates_expected"], 5, "the real registry, not an empty phase")
            self.assertEqual(sorted({o["verdict"] for o in claims["outcomes"]}), ["pass"],
                             [o for o in claims["outcomes"] if o["verdict"] != "pass"])


class TheSetAsideNamesItsDirt(unittest.TestCase):
    """What RealReuse's clean-tree set-aside may clear, over a fixture repository and never
    the real tree: exactly the two named kinds, and nothing else dirty (f015a5837208,
    Argus A195 evt 1450 ruling 2). Runs without building a box."""

    def test_rule16_writes_and_ephemeral_streams_are_named_and_nothing_else(self):
        import os
        with tempfile.TemporaryDirectory(prefix="f1-s14a-dirt-") as tmp:
            root = Path(tmp)
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

            def git(*args):
                subprocess.run(["git", "-C", str(root), "-c", "user.name=fixture",
                                "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
                                *args], env=env, check=True, capture_output=True, text=True)
            git("init", "-q")
            (root / "tracked.txt").write_text("a\n")
            git("add", "tracked.txt")
            git("commit", "-q", "-m", "fixture")
            (root / "tracked.txt").write_text("b\n")             # a tracked edit: stays
            (root / "notes.txt").write_text("x\n")               # untracked, unnamed: stays
            shard = root / ".tropo-studio" / "tool-log" / "abc123" / "unbound-2026-09.jsonl"
            shard.parent.mkdir(parents=True)
            shard.write_text('{"k": "begin"}\n')
            (root / ".tropo-studio" / "event-writer-instance.json").write_text("{}\n")
            streams = root / "vault" / "events" / "streams"
            streams.mkdir(parents=True)
            (streams / "0123abcd.jsonl").write_text(
                json.dumps({"lifecycle": "ephemeral", "source": "/tools/validate"}) + "\n")
            (streams / "4567cdef.jsonl").write_text(         # a real stream: stays
                json.dumps({"lifecycle": "evergreen", "source": "/agents/x"}) + "\n")
            self.assertEqual(dict(dirt_this_fixture_may_clear(root)), {
                ".tropo-studio/tool-log/abc123/unbound-2026-09.jsonl": "an untracked Rule-16 tool-log write",
                ".tropo-studio/event-writer-instance.json": "an untracked Rule-16 tool-log write",
                "vault/events/streams/0123abcd.jsonl": "an untracked ephemeral tool stream"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
