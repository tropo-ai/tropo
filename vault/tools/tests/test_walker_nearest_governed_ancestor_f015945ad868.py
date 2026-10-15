#!/usr/bin/env python3
"""L2 f015945ad868: a new folder is parented to its nearest governed ancestor, never the hub.

THE DEFECT. `resolve_mirror_parent_member` read exactly one marker, the grandparent's. A container folder with no
marker of its own (a dated subfolder under a folder that has none) sent the new folder to the hub, or to the mount.
MindBridge walked every new folder's `member_of` by hand to repair it.

THE RULE. Climb from the new folder's parent upward and take the first folder that carries a governed marker. The
climb ends at a boundary: the Studio root in-tree, the mount root under a mount. With no boundary to climb to (a mount
with no mount_root, or a folder outside the Studio) exactly one marker is read, as it always was, because nothing
bounds a longer climb and the real directories above a mount are not ours to read.

Reds at the red commit, by kind. ASSERTION reds are the defect itself (`UnmarkedContainer`, `NearestWins`,
`ARefusedMarker`). ERROR reds are a shape that is not built yet: the `mount_root` argument and `lib/folder_ancestry.py`.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

SPEC = importlib.util.spec_from_file_location("tropo_import_walker_nearest_ancestor", TOOLS / "tropo-import-walker.py")
WALKER = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = WALKER
SPEC.loader.exec_module(WALKER)

HUB = WALKER.TROPO_WORK_L0_UID
MOUNT_UID = "aa11bb22"
GOVERNED = "cc33dd44"
NEARER = "ee55ff66"
OUTSIDE = "dd44ee55"


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="nearest-ancestor-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = self.tmp / "studio"
        (self.studio / "vault" / "files").mkdir(parents=True)

    def mark(self, folder: Path, uid: str, parent_member: str = HUB) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        WALKER.write_folder_marker(folder, uid, folder.name, str(folder), parent_member=parent_member, owner="test-owner")

    def write_marker_text(self, folder: Path, text: str) -> None:
        marker = folder / ".tropo-studio" / ".tropo-folder.md"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(text)

    def resolve(self, folder: Path, mount_uid=None, mount_root=None) -> str:
        folder.mkdir(parents=True, exist_ok=True)
        if mount_root is None:
            return WALKER.resolve_mirror_parent_member(folder, self.studio, mount_uid)
        return WALKER.resolve_mirror_parent_member(folder, self.studio, mount_uid, mount_root=mount_root)


class UnmarkedContainer(Fixture):
    def test_a_container_without_a_marker_does_not_send_the_new_folder_to_the_hub(self):
        governed = self.studio / "work" / "project"
        self.mark(governed, GOVERNED)
        new = governed / "2026-10" / "day-one"
        self.assertEqual(self.resolve(new), GOVERNED)

    def test_two_unmarked_levels_still_find_the_governed_ancestor(self):
        governed = self.studio / "work" / "project"
        self.mark(governed, GOVERNED)
        self.assertEqual(self.resolve(governed / "a" / "b" / "c"), GOVERNED)

    def test_with_no_governed_ancestor_the_hub_is_the_fallback_as_before(self):
        self.assertEqual(self.resolve(self.studio / "x" / "y" / "z"), HUB)

    def test_the_studio_root_itself_and_its_direct_children(self):
        self.assertEqual(self.resolve(self.studio), HUB)
        self.assertEqual(self.resolve(self.studio / "04-external-work"), HUB)


class NearestWins(Fixture):
    def test_the_nearest_marker_wins_over_a_farther_one(self):
        far = self.studio / "work" / "project"
        near = far / "area"
        self.mark(far, GOVERNED)
        self.mark(near, NEARER, parent_member=GOVERNED)
        self.assertEqual(self.resolve(near / "unmarked" / "new"), NEARER)

    def test_a_direct_child_of_a_marked_folder_is_the_case_that_always_worked(self):
        governed = self.studio / "work" / "project"
        self.mark(governed, GOVERNED)
        self.assertEqual(self.resolve(governed / "new"), GOVERNED)


class ARefusedMarker(Fixture):
    """A marker that does not carry a governed uid is not a governed marker: the climb goes on past it."""

    def test_a_marker_with_a_malformed_uid_is_skipped(self):
        governed = self.studio / "work" / "project"
        self.mark(governed, GOVERNED)
        for bad in ('uid: "not-a-uid"\n', "uid:\n", "title: no uid at all\n", 'uid: "CC33DD44"\n', 'uid: "cc33dd4"\n'):
            with self.subTest(marker=bad):
                broken = governed / "broken"
                self.write_marker_text(broken, "---\n" + bad + "---\n")
                self.assertEqual(self.resolve(broken / "new"), GOVERNED)

    def test_a_marker_that_is_a_directory_or_has_no_frontmatter_is_skipped(self):
        governed = self.studio / "work" / "project"
        self.mark(governed, GOVERNED)
        as_dir = governed / "as-dir"
        (as_dir / ".tropo-studio" / ".tropo-folder.md").mkdir(parents=True)
        self.assertEqual(self.resolve(as_dir / "new"), GOVERNED)
        bare = governed / "bare"
        self.write_marker_text(bare, "just text, no frontmatter\n")
        self.assertEqual(self.resolve(bare / "new"), GOVERNED)


class TheClimbStopsAtItsBoundary(Fixture):
    def test_in_tree_a_marker_above_the_studio_is_never_read(self):
        self.mark(self.tmp, OUTSIDE)                      # the folder that holds the Studio
        self.assertEqual(self.resolve(self.studio / "x" / "y"), HUB)

    def test_under_a_mount_the_climb_ends_at_the_mount_root(self):
        mount_root = self.tmp / "external" / "share"
        self.mark(self.tmp / "external", OUTSIDE)         # above the mount root: not ours
        self.assertEqual(self.resolve(mount_root / "a" / "b", MOUNT_UID, mount_root), MOUNT_UID)

    def test_under_a_mount_a_governed_ancestor_inside_the_mount_is_found(self):
        mount_root = self.tmp / "external" / "share"
        projects = mount_root / "projects"
        self.mark(projects, GOVERNED, parent_member=MOUNT_UID)
        self.assertEqual(self.resolve(projects / "q3" / "drafts", MOUNT_UID, mount_root), GOVERNED)

    def test_the_mount_roots_own_marker_is_the_last_one_read(self):
        mount_root = self.tmp / "external" / "share"
        self.mark(mount_root, NEARER, parent_member=MOUNT_UID)
        self.assertEqual(self.resolve(mount_root / "a" / "b" / "c", MOUNT_UID, mount_root), NEARER)

    def test_a_mount_without_a_mount_root_reads_one_marker_exactly_as_before(self):
        mount_root = self.tmp / "external" / "share"
        self.mark(mount_root / "a", GOVERNED, parent_member=MOUNT_UID)
        # two levels below the marked folder: the old rule saw only `b` (no marker) and answered the mount
        self.assertEqual(self.resolve(mount_root / "a" / "b" / "c", MOUNT_UID), MOUNT_UID)
        # one level below: the grandparent read still works
        self.assertEqual(self.resolve(mount_root / "a" / "b", MOUNT_UID), GOVERNED)

    def test_the_mount_roots_own_mirror_still_reads_the_single_marker_above_it(self):
        """Kept exactly as it was, and flagged for A209 in the L2 report: for the mount root itself the first
        candidate is outside the mount, and the old rule read it. A marker there is an accident, not a design;
        this pins today's answer so changing it is a decision and not a side effect."""
        mount_root = self.tmp / "external" / "share"
        self.mark(self.tmp / "external", OUTSIDE)
        self.assertEqual(self.resolve(mount_root, MOUNT_UID, mount_root), OUTSIDE)


class AMountRootInsideTheStudioTree(Fixture):
    """A mount whose folder sits inside the Studio tree: the Studio root is an ancestor of the mount root, so a wrong
    boundary (the Studio root where the mount root belongs) would climb past the mount into in-tree folders."""

    def test_the_climb_stops_at_the_mount_root_not_the_studio_root(self):
        mount_root = self.studio / "ext" / "share"
        self.mark(self.studio / "ext", OUTSIDE)           # an in-tree governed folder ABOVE the mount root
        self.assertEqual(self.resolve(mount_root / "a" / "b", MOUNT_UID, mount_root), MOUNT_UID)

    def test_without_a_mount_root_it_is_still_one_read_even_inside_the_studio(self):
        mount_root = self.studio / "ext" / "share"
        self.mark(self.studio / "ext", OUTSIDE)
        self.assertEqual(self.resolve(mount_root / "a" / "b" / "c", MOUNT_UID), MOUNT_UID)


class IngestFixture(Fixture):
    """A Studio the real ingest path can write into."""

    def setUp(self) -> None:
        super().setUp()
        (self.studio / ".tropo-studio" / "reconciler").mkdir(parents=True)
        (self.studio / "vault" / "00-index.jsonl").write_text("")

    def member_of(self, folder: Path) -> list:
        fm = WALKER.parse_frontmatter(folder / ".tropo-studio" / ".tropo-folder.md")
        value = fm.get("member_of") or []
        return [value] if isinstance(value, str) else [str(v) for v in value]


class EndToEndThroughCreateSidecar(IngestFixture):
    """The real ingest path: a file in a new dated subfolder, and the `member_of` its folder marker is written with.
    The resolver tests above prove the rule; these prove the three call sites hand it what it needs."""

    def ingest(self, source: Path, mount_uid=None, mount_root=None) -> None:
        import contextlib
        import io
        args = type("A", (), {"source": str(source.resolve()), "run_uid": "t", "executive": "test",
                              "mount_uid": mount_uid, "mount_root": str(mount_root) if mount_root else None})()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            WALKER.cmd_create_sidecar(args, self.studio)

    def test_in_tree_a_new_dated_folder_files_under_the_governed_grandparent(self):
        governed = self.studio / "04-external-work" / "project"
        self.mark(governed, GOVERNED)
        new = governed / "2026-10" / "day-one"
        new.mkdir(parents=True)
        (new / "note.md").write_text("hello\n")
        self.ingest(new / "note.md")
        self.assertEqual(self.member_of(new), [GOVERNED])

    def test_under_a_mount_a_new_dated_folder_files_under_the_governed_ancestor(self):
        mount_root = self.tmp / "external" / "share"
        projects = mount_root / "projects"
        self.mark(projects, GOVERNED, parent_member=MOUNT_UID)
        new = projects / "2026-10" / "day-one"
        new.mkdir(parents=True)
        (new / "note.md").write_text("hello\n")
        self.ingest(new / "note.md", MOUNT_UID, mount_root)
        self.assertEqual(self.member_of(new), [GOVERNED])

    def test_under_a_mount_with_no_governed_ancestor_the_mount_is_the_parent(self):
        mount_root = self.tmp / "external" / "share"
        new = mount_root / "2026-10" / "day-one"
        new.mkdir(parents=True)
        (new / "note.md").write_text("hello\n")
        self.ingest(new / "note.md", MOUNT_UID, mount_root)
        self.assertEqual(self.member_of(new), [MOUNT_UID])

    def mirror_member_of(self, uid: str) -> list:
        fm = WALKER.parse_frontmatter(self.studio / "vault" / "files" / f"{uid}.md")
        value = fm.get("member_of") or []
        return [value] if isinstance(value, str) else [str(v) for v in value]

    def test_the_retro_fill_path_parents_the_authored_mirror_to_the_governed_ancestor(self):
        """A marker with no mirror (an older import, or a write that died): the mirror is authored from the marker's
        uid, and its parent is resolved by the second call site."""
        governed = self.studio / "04-external-work" / "project"
        self.mark(governed, GOVERNED)
        new = governed / "2026-10" / "day-one"
        self.mark(new, NEARER)                            # its own marker, parented to the hub, and no mirror yet
        (new / "note.md").write_text("hello\n")
        self.ingest(new / "note.md")
        self.assertEqual(self.mirror_member_of(NEARER), [GOVERNED])

    def test_the_folders_own_marker_is_never_its_own_parent(self):
        governed = self.studio / "04-external-work" / "project"
        self.mark(governed, GOVERNED)
        own = governed / "2026-10"
        self.mark(own, NEARER)
        self.assertEqual(self.resolve(own), GOVERNED)


class ThroughApplyEvent(IngestFixture):
    """The third call site: a reconcile that applies a `create_sidecar` event writes the marker itself."""

    def apply(self, source: Path, mount_uid=None, mount_root=None) -> None:
        event = {"action": "create_sidecar", "path": str(source.resolve()), "mount_uid": mount_uid,
                 "mount_root": str(mount_root) if mount_root else None}
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            ok, err = WALKER._apply_event(self.studio, event, "t", "test")
        self.assertTrue(ok, err)

    def test_in_tree_the_applied_marker_is_parented_to_the_governed_ancestor(self):
        governed = self.studio / "04-external-work" / "project"
        self.mark(governed, GOVERNED)
        new = governed / "2026-10" / "day-one"
        new.mkdir(parents=True)
        (new / "note.md").write_text("hello\n")
        self.apply(new / "note.md")
        self.assertEqual(self.member_of(new), [GOVERNED])

    def test_under_a_mount_the_applied_marker_is_parented_to_the_governed_ancestor(self):
        mount_root = self.tmp / "external" / "share"
        projects = mount_root / "projects"
        self.mark(projects, GOVERNED, parent_member=MOUNT_UID)
        new = projects / "2026-10" / "day-one"
        new.mkdir(parents=True)
        (new / "note.md").write_text("hello\n")
        self.apply(new / "note.md", MOUNT_UID, mount_root)
        self.assertEqual(self.member_of(new), [GOVERNED])


class TheCallersPassTheMountRoot(unittest.TestCase):
    """The three walker call sites that create a mirror or a marker must hand the resolver the mount root, or a
    mounted import silently keeps the single-marker rule. Read from source, like the nested-mount suite's guard."""

    def test_every_call_site_passes_mount_root(self):
        import ast
        tree = ast.parse((TOOLS / "tropo-import-walker.py").read_text())
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and getattr(n.func, "id", None) == "resolve_mirror_parent_member"]
        self.assertEqual(len(calls), 3, "the census found three call sites")
        for call in calls:
            self.assertIn("mount_root", [k.arg for k in call.keywords], f"line {call.lineno} does not pass mount_root")


class TheLibFunctionTheBatchToolCalls(unittest.TestCase):
    """`lib/folder_ancestry.py` is the function importer v2's AC9 calls, with the reader injected."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="folder-ancestry-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        from lib import folder_ancestry
        self.mod = folder_ancestry

    def reader(self, calls):
        def read(path):
            calls.append(path)
            text = path.read_text()
            uid = text.split("uid:", 1)[1].split()[0].strip('"') if "uid:" in text else None
            return {"uid": uid} if uid else {}
        return read

    def mark(self, folder: Path, uid: str) -> None:
        marker = folder / ".tropo-studio" / ".tropo-folder.md"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f'---\nuid: "{uid}"\n---\n')

    def test_it_returns_the_nearest_governed_uid_or_none(self):
        self.mark(self.tmp / "g", GOVERNED)
        calls = []
        found = self.mod.nearest_governed_folder_uid(self.tmp / "g" / "a" / "b", boundary=self.tmp, read_frontmatter=self.reader(calls))
        self.assertEqual(found, GOVERNED)
        self.assertIsNone(self.mod.nearest_governed_folder_uid(self.tmp / "x" / "y", boundary=self.tmp, read_frontmatter=self.reader([])))

    def test_without_a_boundary_it_reads_exactly_one_marker(self):
        self.mark(self.tmp / "g", GOVERNED)
        calls = []
        found = self.mod.nearest_governed_folder_uid(self.tmp / "g" / "a" / "b", boundary=None, read_frontmatter=self.reader(calls))
        self.assertIsNone(found)
        self.assertLessEqual(len(calls), 1, f"read {len(calls)} markers with nothing to bound the climb")

    def test_a_boundary_that_is_not_above_the_start_reads_exactly_one_marker(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        self.mark(self.tmp / "g", GOVERNED)
        calls = []
        found = self.mod.nearest_governed_folder_uid(self.tmp / "g" / "a" / "b", boundary=elsewhere, read_frontmatter=self.reader(calls))
        self.assertIsNone(found)
        self.assertLessEqual(len(calls), 1)

    def test_it_never_reads_past_the_boundary(self):
        self.mark(self.tmp, OUTSIDE)
        inner = self.tmp / "inside"
        calls = []
        self.assertIsNone(self.mod.nearest_governed_folder_uid(inner / "a" / "b", boundary=inner, read_frontmatter=self.reader(calls)))
        self.assertNotIn(self.tmp / ".tropo-studio" / ".tropo-folder.md", calls)

    def test_a_folder_with_no_marker_file_is_never_put_to_the_reader(self):
        """A reader that answers for any path (the walker's returns {} for a missing file, another tool's might return
        a default) must not be able to invent a marker: only a marker FILE is read."""
        calls = []

        def eager(path):
            calls.append(path)
            return {"uid": GOVERNED}
        found = self.mod.nearest_governed_folder_uid(self.tmp / "x" / "y" / "z", boundary=self.tmp, read_frontmatter=eager)
        self.assertIsNone(found)
        self.assertEqual(calls, [])

    def test_a_reader_that_raises_means_no_marker_not_a_crash(self):
        self.mark(self.tmp / "g", GOVERNED)
        self.mark(self.tmp / "g" / "a", NEARER)

        def raising(path):
            if path.parent.parent.name == "a":
                raise OSError("unreadable")
            return {"uid": GOVERNED}
        self.assertEqual(self.mod.nearest_governed_folder_uid(self.tmp / "g" / "a" / "b", boundary=self.tmp, read_frontmatter=raising), GOVERNED)


if __name__ == "__main__":
    unittest.main()
