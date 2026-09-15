"""The candidate-box path refuses to seal a briefing that names another release
(f015b703271b, Metis G133 shape 2, v1.98).

v1.97.0's package was made by exact-archive reuse, which goes through
tropo-build-candidate-box.py. That lane's RELEASE_ONLY_STEPS has always listed
`step_3h` (the briefing stamp) as a known content delta, so the lane never
stamped — and it never looked either. The sealed box carried the whole v1.96.0
notes, the publisher's preflight caught it after staging began, and the recovery
cost 43m 20s plus a second founder signoff.

ONE READER, THREE CALLERS (dev-spec f015be3da939 item 1, AC3):
`vault/tools/lib/briefing_notes.briefing_stamp_problem` is called by the
candidate lane, by step_3h's post-stamp check, and by the publisher's
`_verify_sealed_briefing_notes`. Breaking that one function turns all three
callers' tests red, which is what keeps them from drifting apart again.

THE NEGATIVE CONTROL IS THE TEST THAT MATTERS: with the refusal removed, the
same emit must succeed and seal the wrong briefing. A test that passes either
way proves nothing here — that is precisely how this shipped.
"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
BRIEFING_REL = "agents/tropo/briefing-package/current-release-notes.md"


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


BUILD = _load("_brief_build_tool", "tropo-build-release.py")
SHARED = BUILD.briefing_notes  # vault/tools/lib/briefing_notes.py, the one reader
CAND = _load("_brief_candidate_tool", "tropo-build-candidate-box.py")


def _briefing(version="1.97.0", *, release_version=None, title=None, description=None,
              frontmatter=True, key="release_version"):
    label = f"v{version}"
    rv = release_version if release_version is not None else label
    body = "\n# Notes\n\nBody.\n"
    fm = (f"uid: f6a967fd\ntype: release\n"
          f"title: {title if title is not None else f'Tropo Release Notes — {label}'}\n"
          f"description: {description if description is not None else f'Notes for {label}.'}\n"
          f"{key}: {rv}\nrelease_date: '2026-09-14'\n")
    return f"---\n{fm}\n---{body}" if frontmatter else fm + body


class FakeBuilder:
    """Every attribute emit_box touches, inert — except the real seam."""

    SHIP_ARTIFACT_CAPSULE_PATH = "x"
    INDEX_PATH = "y"
    briefing_stamp_problem = staticmethod(BUILD.briefing_stamp_problem)

    def __init__(self):
        self.ran = []

    def read_manifest_root_uid(self, _path):
        return "root"

    def load_manifest_entries(self, _index, _root):
        return []

    def build_from_manifest(self, _box, _entries):
        self.ran.append("build_from_manifest")

    def __getattr__(self, name):
        def _step(*_a, **_kw):
            self.ran.append(name)
        return _step


def _box(tmp, version_declared, briefing_text):
    box = Path(tmp) / "box"
    (box / ".tropo").mkdir(parents=True)
    (box / ".tropo" / "version.md").write_text(f"v{version_declared}\n", encoding="utf-8")
    brief = box / BRIEFING_REL
    brief.parent.mkdir(parents=True)
    brief.write_text(briefing_text, encoding="utf-8")
    return box


class TheSeamReadsTheBytesThatWouldShip(unittest.TestCase):
    def test_matching_release_version_is_no_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = _box(tmp, "1.97.0", _briefing("1.97.0"))
            self.assertIsNone(BUILD.briefing_stamp_problem("1.97.0", root=str(box)))

    def test_the_v197_case_is_named_with_both_versions(self):
        """The real defect: a box declaring 1.97.0 whose briefing is 1.96.0's."""
        with tempfile.TemporaryDirectory() as tmp:
            box = _box(tmp, "1.97.0", _briefing("1.96.0"))
            problem = BUILD.briefing_stamp_problem("1.97.0", root=str(box))
            self.assertIsNotNone(problem)
            self.assertIn("v1.96.0", problem)
            self.assertIn("v1.97.0", problem)

    def test_absent_unframed_unversioned_and_stale_prose_each_refuse(self):
        cases = {
            "absent": None,
            "no frontmatter": _briefing("1.97.0", frontmatter=False),
            "no release_version": _briefing("1.97.0", key="version"),
            "stale description": _briefing("1.97.0", description="Notes for v1.96.0."),
            "stale title": _briefing("1.97.0", title="Tropo Release Notes — v1.96.0"),
        }
        for label, text in cases.items():
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                box = _box(tmp, "1.97.0", text if text is not None else _briefing("1.97.0"))
                if text is None:
                    (box / BRIEFING_REL).unlink()
                self.assertIsNotNone(
                    BUILD.briefing_stamp_problem("1.97.0", root=str(box)), label)


class TheCandidateLaneRefusesBeforeAnythingIsSealed(unittest.TestCase):
    def test_emit_box_refuses_a_briefing_from_the_previous_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = _box(tmp, "1.97.0", _briefing("1.96.0"))
            builder = FakeBuilder()
            with self.assertRaises(SystemExit) as raised:
                CAND.emit_box(builder, box)
            self.assertIn("REFUSED", str(raised.exception))
            self.assertIn("v1.96.0", str(raised.exception))
            #: refused BEFORE the manifest and image manifest, i.e. before the seal
            self.assertNotIn("step_9_generate_manifest", builder.ran)
            self.assertNotIn("step_9d_emit_image_manifest", builder.ran)

    def test_emit_box_proceeds_when_the_briefing_names_this_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = _box(tmp, "1.97.0", _briefing("1.97.0"))
            builder = FakeBuilder()
            stats = CAND.emit_box(builder, box)
            self.assertEqual(stats["box_version"], "1.97.0")
            self.assertIn("step_9d_emit_image_manifest", builder.ran)

    def test_negative_control_without_the_refusal_the_wrong_briefing_seals(self):
        """Remove the check the way the lane had it until v1.98: emit succeeds.

        This is the control the task names. It runs the SAME emit path with the
        seam neutered, so a green here and a red above together show the refusal
        is what changes the verdict.
        """
        with tempfile.TemporaryDirectory() as tmp:
            box = _box(tmp, "1.97.0", _briefing("1.96.0"))

            class NoCheck(FakeBuilder):
                briefing_stamp_problem = staticmethod(lambda *_a, **_kw: None)

            builder = NoCheck()
            stats = CAND.emit_box(builder, box)
            self.assertEqual(stats["box_version"], "1.97.0")
            self.assertIn("step_9d_emit_image_manifest", builder.ran)
            #: and the box still carries the previous release's notes
            self.assertIn("v1.96.0", (box / BRIEFING_REL).read_text(encoding="utf-8"))


class ThePublisherAsksTheSameReader(unittest.TestCase):
    """AC3's third caller. The publisher reads the briefing out of the sealed zip
    at fire time; only the comparison moved into the shared module, and its
    PublishError type and wording are unchanged (spec item 1)."""

    @classmethod
    def setUpClass(cls):
        studio = TOOLS.parents[1]
        for path in (str(studio / ".tropo" / "scripts"), str(TOOLS)):
            if path not in sys.path:
                sys.path.insert(0, path)
        cls.PUB = _load("_brief_publish_tool", "tropo-publish-release.py")

    def _package(self, tmp, version, briefing):
        import zipfile
        dist = Path(tmp) / "dist"
        dist.mkdir()
        with zipfile.ZipFile(dist / f"tropo-os-v{version}.zip", "w") as box:
            box.writestr(f"tropo-os-v{version}/{BRIEFING_REL}", briefing)
        return dist

    def test_it_uses_the_shared_module(self):
        #: the publisher loads its own module object by path (no `lib` ambiguity),
        #: so identity is the FILE, not the object.
        self.assertEqual(Path(self.PUB.briefing_notes.__file__).resolve(),
                         Path(SHARED.__file__).resolve())
        self.assertEqual(self.PUB.BRIEFING_NOTES_REL, SHARED.BRIEFING_NOTES_REL)

    def test_a_sealed_briefing_from_another_release_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist = self._package(tmp, "1.97.0", _briefing("1.96.0"))
            with self.assertRaises(self.PUB.PublishError) as raised:
                self.PUB._verify_sealed_briefing_notes("1.97.0", dist)
            self.assertIn("v1.96.0", str(raised.exception))
            self.assertIn("Rebuild", str(raised.exception))

    def test_only_the_version_field_differing_still_refuses(self):
        """The prose names the firing release; only release_version is stale.

        Without this case a mutation to the version comparison alone is masked
        by the title/description check, and the publisher's test stays green on
        a broken reader.
        """
        sealed = _briefing("1.97.0", release_version="v1.96.0")
        with tempfile.TemporaryDirectory() as tmp:
            dist = self._package(tmp, "1.97.0", sealed)
            with self.assertRaises(self.PUB.PublishError) as raised:
                self.PUB._verify_sealed_briefing_notes("1.97.0", dist)
            self.assertIn("v1.96.0", str(raised.exception))

    def test_a_correctly_stamped_package_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist = self._package(tmp, "1.97.0", _briefing("1.97.0"))
            self.PUB._verify_sealed_briefing_notes("1.97.0", dist)


class TheRefusalNamesACommandThatExists(unittest.TestCase):
    """Spec item 4: a refusal that names no way forward is half a refusal."""

    def test_every_mismatch_message_names_the_stamp_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = _box(tmp, "1.98.0", _briefing("1.97.0"))
            problem = SHARED.briefing_stamp_problem("1.98.0", root=str(box))
            self.assertIn("tropo-build-release.py --stamp-briefing 1.98.0", problem)

    def test_the_command_stamps_a_real_tree_and_refuses_unauthored_prose(self):
        import shutil
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp) / "studio"
            (studio / "vault" / "tools").mkdir(parents=True)
            shutil.copytree(TOOLS / "lib", studio / "vault" / "tools" / "lib",
                            ignore=shutil.ignore_patterns("__pycache__"))
            #: resolve_studio_root wants a Studio ancestor carrying both; the
            #: builder imports .tropo/scripts/lib at module load, so that tree is
            #: linked in rather than copied. Only the fixture's briefing is written.
            (studio / ".tropo").mkdir(parents=True)
            (studio / ".tropo" / "scripts").symlink_to(TOOLS.parents[1] / ".tropo" / "scripts")
            shutil.copy(TOOLS / "tropo-build-release.py", studio / "vault" / "tools")
            brief = studio / BRIEFING_REL
            brief.parent.mkdir(parents=True)

            #: authored prose already naming the target: the stamp writes.
            brief.write_text(_briefing("1.97.0", description="Notes for v1.98.0.",
                                       title="Tropo Release Notes — v1.97.0"), encoding="utf-8")
            done = subprocess.run(
                [sys.executable, "vault/tools/tropo-build-release.py", "--stamp-briefing", "1.98.0"],
                cwd=studio, capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr[-600:])
            self.assertIn("release_version: v1.98.0", brief.read_text(encoding="utf-8"))

            #: prose still naming the previous release: it refuses, and writes nothing new.
            brief.write_text(_briefing("1.98.0", description="Notes for v1.97.0."), encoding="utf-8")
            before = brief.read_text(encoding="utf-8")
            refused = subprocess.run(
                [sys.executable, "vault/tools/tropo-build-release.py", "--stamp-briefing", "1.99.0"],
                cwd=studio, capture_output=True, text=True, timeout=120)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(before, brief.read_text(encoding="utf-8"))


class OneReaderNotThree(unittest.TestCase):
    """AC3's grep, as a test: the shared name appears in all three callers."""

    def test_all_three_callers_name_the_shared_reader(self):
        for filename in ("tropo-build-candidate-box.py", "tropo-build-release.py",
                         "tropo-publish-release.py"):
            with self.subTest(caller=filename):
                self.assertIn("briefing_stamp_problem",
                              (TOOLS / filename).read_text(encoding="utf-8"))

    def test_the_path_is_declared_once(self):
        """Both former constants resolve to the shared module's value."""
        literal = 'BRIEFING_NOTES_REL = "agents/tropo/briefing-package/current-release-notes.md"'
        self.assertIn(literal, (TOOLS / "lib" / "briefing_notes.py").read_text(encoding="utf-8"))
        for filename in ("tropo-build-release.py", "tropo-publish-release.py"):
            with self.subTest(caller=filename):
                text = (TOOLS / filename).read_text(encoding="utf-8")
                self.assertIn("BRIEFING_NOTES_REL = briefing_notes.BRIEFING_NOTES_REL", text)


if __name__ == "__main__":
    unittest.main()
