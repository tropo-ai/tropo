#!/usr/bin/env python3
"""f0150d693472 — every ENTRY into the importer refuses a path at or inside a retained home (Metis G152 1517; A213 2731; AC14 as amended).

The batch importer retains the unchanged bytes of a replaced legacy sidecar or folder marker under `<folder>/.legacy-sidecars/<path under the folder>`.
That copy is history, never live source. The walks already prune it. Metis found the way in that no walk covers: a root that IS the home, or sits inside
it. A walk that starts there never meets the home's name as a directory to prune, so `cmd_ingest` selected its files (two at the home, one at a child)
and the ungoverned pass emitted `new-uncompanioned-file` for them; direct `create-sidecar` had no check at all.

THE RULE (A213 2731). A path is in a retained home when any component BETWEEN the Studio root and the path, the path itself included, is the reserved
name. Components ABOVE the Studio root never count, so a Studio housed at `/x/.legacy-sidecars/studio` is live, and the root's own name never counts.
For a mounted folder the mount root plays the Studio root's part. It is asked at every ENTRY, not only during a walk:

    cmd_ingest's root                       walks nothing, says why (JSON key `retained_home`, a WARN on stderr), exits 0
    the ungoverned pass's scan root         walks nothing, says why on stderr
    direct create-sidecar on a source       refuses, naming it, and writes nothing
    tropo-folder mount / reconcile --resolve  refuse a Studio-internal path in a home

and two READERS the same census found that no entry guard reaches: the `--folder-markers` sweep of `tropo-backfill-styles.py` (a retained marker with
no mirror was a candidate to be MIRRORED INTO THE VAULT: history made live) and `lib/mounted_projection_trust.load_sidecar_catalog` (a retained sidecar
copy was a catalogued sidecar of the mount).

Left alone, with the reason (read, not assumed): a manifest row naming a source or folder in the home is already refused by `_ignored` (the home is a
hidden folder), pinned below; `promote-folder` and `extract` are unimplemented stubs; `scan` and `reconcile` take no root; the validator and the boot
scan are handed the Studio root, which is live by the rule.

    cd vault/tools && python3 -m unittest tests.test_retained_home_entries_f0150d693472 -v

WHAT TURNS EACH TEST RED (the controls are in mutate_retained_home_entries_f0150d693472.py): the rule counting an ancestor; an entry not asking it; the
refusal sentence not naming the path; a reader not asking it.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
for _p in (str(TOOLS), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import legacy_home  # noqa: E402
from test_import_manifest_f0150d693472 import (  # noqa: E402  (the suite's Studio and tool fixtures)
    ApplyStudio, create_sidecar, deterministic, load_walker, new_studio, quiet, telemetry_redirected)
from test_tropo_folder import FolderCase, folder  # noqa: E402

HOME = legacy_home.LEGACY_SIDECARS


def _load_by_path(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class TheRule(unittest.TestCase):
    """`lib/legacy_home.in_retained_home(path, root)` and the sentence an entry gives."""

    CASES = [
        ("the home itself", "/s", "/s/a/" + HOME, True),
        ("a file in the home", "/s", "/s/a/" + HOME + "/h.txt", True),
        ("a child directory of the home", "/s", "/s/a/" + HOME + "/nested", True),
        ("a file deep in the home", "/s", "/s/a/" + HOME + "/n/m/h.txt", True),
        ("a live sibling", "/s", "/s/a/live", False),
        ("a live file", "/s", "/s/a/live/c.txt", False),
        ("the Studio root", "/s", "/s", False),
        ("a Studio under a same-named ancestor, a live path in it", "/x/" + HOME + "/s", "/x/" + HOME + "/s/a/c.txt", False),
        ("a Studio under a same-named ancestor, its own home", "/x/" + HOME + "/s", "/x/" + HOME + "/s/a/" + HOME + "/h", True),
        ("a Studio whose own root carries the name, a live path", "/x/" + HOME, "/x/" + HOME + "/a/c.txt", False),
        ("the root itself when it carries the name", "/x/" + HOME, "/x/" + HOME, False),
        ("a path outside the Studio, whatever it is called", "/s", "/y/" + HOME + "/z", False),
    ]

    def test_the_rule_counts_only_components_below_the_studio_root(self):
        for label, root, path, expected in self.CASES:
            with self.subTest(label):
                self.assertIs(expected, legacy_home.in_retained_home(Path(path), Path(root)), f"{path} under {root}")

    def test_a_root_given_through_a_symlink_is_the_same_root(self):
        with tempfile.TemporaryDirectory(prefix="home-rule-") as tmp:
            real = Path(tmp).resolve() / "real" / "studio"
            (real / "a" / HOME).mkdir(parents=True)
            link = Path(tmp).resolve() / "link"
            link.symlink_to(real.parent)
            via_link_root = link / "studio"
            self.assertTrue(legacy_home.in_retained_home(real / "a" / HOME, via_link_root),
                            "a root spelled through a symlink did not see the home")
            self.assertFalse(legacy_home.in_retained_home(real / "a", via_link_root))

    def test_the_refusal_names_the_path_and_the_home_and_a_live_path_has_none(self):
        if not hasattr(legacy_home, "refusal"):
            self.fail("lib/legacy_home has no refusal(): there is no one sentence for an entry to give")
        retained = Path("/s/a/" + HOME + "/h.txt")
        sentence = legacy_home.refusal(retained, Path("/s"))
        self.assertIsNotNone(sentence)
        self.assertIn(str(retained), sentence)
        self.assertIn(HOME, sentence)
        self.assertIsNone(legacy_home.refusal(Path("/s/a/live/c.txt"), Path("/s")))


class EveryWalkerEntry(unittest.TestCase):
    """The walker's entries, in this process, on a scratch Studio with a home beside a live sibling."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="home-entries-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.walker = load_walker()
        self.studio = new_studio(self.tmp, self.walker)
        owner = self.studio / "04-external-work" / "parent"
        self.home, self.live = owner / HOME, owner / "live-child"
        self.nested = self.home / "nested"
        self.nested.mkdir(parents=True)
        self.live.mkdir()
        for path, text in ((self.home / "history.txt", "retained history\n"), (self.nested / "history.txt", "nested history\n"),
                           (self.live / "current.txt", "current source\n")):
            path.write_text(text, encoding="utf-8")
            self.assertTrue(path.is_file(), f"FIXTURE DID NOT PLANT: {path}")

    def rel(self, path: Path) -> str:
        return path.relative_to(self.studio).as_posix()

    def create_live(self, studio: Path, source: Path, mount: Path | None = None) -> None:
        """create-sidecar on a LIVE source: a refusal here is an over-refusal, reported as an assertion and not as a stray SystemExit."""
        with telemetry_redirected(), deterministic(self.walker), quiet():
            try:
                create_sidecar(self.walker, studio, source, mount)
            except SystemExit as stop:
                self.fail(f"create-sidecar refused a live source {source}: {stop}")

    def ingest_preview(self, start: Path):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.walker.cmd_ingest(types.SimpleNamespace(root=str(start), json=True, dry_run=True), self.studio)
        return code, json.loads(out.getvalue()), err.getvalue()

    def ungoverned_pass(self, start: Path, studio: Path | None = None):
        events, err = [], io.StringIO()
        with contextlib.redirect_stderr(err):
            self.walker._detect_deltas_in_ungoverned_folders(studio or self.studio, [], events, scan_root=start)
        return events, err.getvalue()

    # -- cmd_ingest's root ----------------------------------------------------------------------------------------- #

    def test_an_ingest_root_at_the_home_selects_nothing_and_says_why(self):
        code, result, err = self.ingest_preview(self.home)
        self.assertEqual(0, code)
        self.assertEqual([], result["created_files"], "a root at the retained home selected its history")
        self.assertEqual(0, result["created"])
        self.assertIn(HOME, result.get("retained_home", ""), "the result does not say why nothing was selected")
        self.assertIn(HOME, err, "no WARN on stderr says why")

    def test_an_ingest_root_inside_the_home_selects_nothing_and_says_why(self):
        code, result, err = self.ingest_preview(self.nested)
        self.assertEqual(0, code)
        self.assertEqual([], result["created_files"], "a root inside the retained home selected its history")
        self.assertIn(HOME, result.get("retained_home", ""))
        self.assertIn(HOME, err)

    def test_an_ingest_root_at_a_live_sibling_selects_as_before(self):
        code, result, err = self.ingest_preview(self.live)
        self.assertEqual(0, code)
        self.assertEqual([self.rel(self.live / "current.txt")], result["created_files"])
        self.assertNotIn("retained_home", result, "a live root was reported as a retained home")
        self.assertNotIn(HOME, err)

    def test_the_default_root_still_selects_the_live_file_and_none_of_the_history(self):
        _code, result, _err = self.ingest_preview(self.studio / "04-external-work")
        self.assertEqual([self.rel(self.live / "current.txt")], result["created_files"])

    # -- the ungoverned pass's scan root --------------------------------------------------------------------------- #

    def test_the_ungoverned_pass_rooted_at_or_inside_the_home_emits_nothing_and_says_why(self):
        for label, start in (("at the home", self.home), ("inside the home", self.nested)):
            with self.subTest(label):
                events, err = self.ungoverned_pass(start)
                self.assertEqual([], events, "the pass emitted sidecar events for retained history")
                self.assertIn(HOME, err)

    def test_the_ungoverned_pass_rooted_at_a_live_sibling_emits_its_file(self):
        events, err = self.ungoverned_pass(self.live)
        self.assertEqual([self.rel(self.live / "current.txt")], [e["path"] for e in events])
        self.assertNotIn(HOME, err)

    # -- direct create-sidecar ------------------------------------------------------------------------------------- #

    def test_create_sidecar_on_a_retained_file_refuses_naming_it_and_writes_nothing(self):
        before = sorted(p.name for p in (self.studio / "vault" / "files").iterdir())
        for source in (self.home / "history.txt", self.nested / "history.txt"):
            with self.subTest(self.rel(source)):
                with telemetry_redirected(), deterministic(self.walker), quiet():
                    with self.assertRaises(SystemExit) as raised:
                        create_sidecar(self.walker, self.studio, source)
                text = str(raised.exception)
                self.assertIn(str(source), text, "the refusal does not name the source")
                self.assertIn(HOME, text)
                self.assertFalse((source.parent / ".tropo-studio").exists(), "a refused create-sidecar still wrote a sidecar folder")
        self.assertEqual(before, sorted(p.name for p in (self.studio / "vault" / "files").iterdir()),
                         "a refused create-sidecar still wrote a vault entry")

    def test_create_sidecar_on_a_live_file_still_works(self):
        self.create_live(self.studio, self.live / "current.txt")
        self.assertTrue((self.live / ".tropo-studio" / "current.txt.tropo.md").is_file())

    # -- a mounted folder: the mount root plays the Studio root's part --------------------------------------------- #

    def mounted(self):
        """A mount whose OWN ancestor carries the reserved name, holding live files and a home of its own."""
        mount = self.tmp / HOME / "mount"
        (mount / "docs").mkdir(parents=True)
        (mount / HOME).mkdir()
        (mount / "docs" / "live.txt").write_text("live\n", encoding="utf-8")
        (mount / HOME / "old.txt").write_text("retained\n", encoding="utf-8")
        return mount

    def test_a_mounted_source_in_the_mounts_own_home_refuses(self):
        mount = self.mounted()
        with telemetry_redirected(), deterministic(self.walker), quiet():
            with self.assertRaises(SystemExit) as raised:
                create_sidecar(self.walker, self.studio, mount / HOME / "old.txt", mount)
            self.assertIn(HOME, str(raised.exception))

    def test_a_mounted_live_source_under_a_same_named_ancestor_is_not_refused(self):
        mount = self.mounted()
        self.create_live(self.studio, mount / "docs" / "live.txt", mount)
        self.assertTrue((mount / "docs" / ".tropo-studio" / "live.txt.tropo.md").is_file())

    # -- a Studio under a same-named ancestor ---------------------------------------------------------------------- #

    def under_a_same_named_ancestor(self):
        outer = self.tmp / HOME / "outer"
        outer.mkdir(parents=True)
        studio = new_studio(outer, self.walker)
        (studio / "04-external-work" / "live-child").mkdir(parents=True)
        (studio / "04-external-work" / "live-child" / "current.txt").write_text("current\n", encoding="utf-8")
        return studio

    def test_a_studio_under_a_same_named_ancestor_ingests_and_creates_normally(self):
        studio = self.under_a_same_named_ancestor()
        self.assertIn(HOME, studio.parts, "FIXTURE DID NOT PLANT: the Studio is not under the reserved name")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.walker.cmd_ingest(types.SimpleNamespace(root="04-external-work", json=True, dry_run=True), studio)
        result = json.loads(out.getvalue())
        self.assertEqual(["04-external-work/live-child/current.txt"], result["created_files"],
                         "a Studio housed under a same-named ancestor was treated as a retained home")
        self.assertNotIn("retained_home", result)
        events, _err = self.ungoverned_pass(studio / "04-external-work", studio)
        self.assertEqual(["04-external-work/live-child/current.txt"], [e["path"] for e in events])
        self.create_live(studio, studio / "04-external-work" / "live-child" / "current.txt")
        self.assertTrue((studio / "04-external-work" / "live-child" / ".tropo-studio" / "current.txt.tropo.md").is_file())


class TheOtherReaders(unittest.TestCase):
    """Readers the census found that no entry guard reaches."""

    MARKER = "---\nuid: {uid}\ntype: folder-marker\n---\n"
    SIDECAR = "---\nuid: {uid}\ntype: external-artifact\nstatus: active\n---\n"

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="home-readers-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def backfill_sweep(self):
        """`find_markers_without_mirrors`, the real source of the real tool, run in a namespace that supplies what its module would. The tool
        itself cannot start: it imports `office_styles` and the walker from `.tropo/scripts/`, where neither lives any more (a separate,
        filed defect), so the module is not loaded; the function is, from the file, so the test reads the tool's own code. The module must
        bind `legacy_home` for the function to ask it, which `test_the_tool_binds_the_one_predicate` checks on the module's own source."""
        import ast
        source = (TOOLS / "tropo-backfill-styles.py").read_text(encoding="utf-8")
        node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "find_markers_without_mirrors")
        namespace = {"os": os, "Path": Path, "legacy_home": legacy_home, "parse_frontmatter": load_walker().parse_frontmatter}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "tropo-backfill-styles.py", "exec"), namespace)
        return namespace["find_markers_without_mirrors"]

    def test_the_marker_backfill_sweep_does_not_offer_a_retained_marker_for_mirroring(self):
        studio = self.tmp / "studio"
        (studio / "vault" / "files").mkdir(parents=True)
        for rel, uid in (("work/live/.tropo-studio/.tropo-folder.md", "0badc0ffee31"),
                         (f"work/live/{HOME}/.tropo-studio/.tropo-folder.md", "0badc0ffee32")):
            marker = studio / rel
            marker.parent.mkdir(parents=True)
            marker.write_text(self.MARKER.format(uid=uid), encoding="utf-8")
        found = [c["folder_uid"] for c in self.backfill_sweep()(studio)]
        self.assertIn("0badc0ffee31", found, "the sweep lost the live marker (the exclusion is too wide)")
        self.assertNotIn("0badc0ffee32", found, "the sweep offered a retained marker for a vault mirror: history made live")

    def test_the_tool_binds_the_one_predicate(self):
        import ast
        tree = ast.parse((TOOLS / "tropo-backfill-styles.py").read_text(encoding="utf-8"))
        bound = {alias.asname or alias.name for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
        self.assertIn("legacy_home", bound, "tropo-backfill-styles.py does not bind lib/legacy_home, so its sweep cannot ask the predicate")

    def test_the_mounted_sidecar_catalog_holds_the_live_sidecar_and_not_the_retained_copy(self):
        from lib import mounted_projection_trust as trust
        mount = self.tmp / "mount"
        for rel, uid in (("docs/.tropo-studio/live.txt.tropo.md", "0badc0ffee41"),
                         (f"docs/{HOME}/.tropo-studio/old.txt.tropo.md", "0badc0ffee42")):
            sidecar = mount / rel
            sidecar.parent.mkdir(parents=True)
            sidecar.write_text(self.SIDECAR.format(uid=uid), encoding="utf-8")
        by_uid, by_path = trust.load_sidecar_catalog(mount, max_bytes=1 << 20)
        self.assertIn("0badc0ffee41", by_uid, "the catalog lost the live sidecar (the exclusion is too wide)")
        self.assertNotIn("0badc0ffee42", by_uid, "the catalog holds a retained copy as a sidecar of the mount")
        self.assertEqual(["docs/.tropo-studio/live.txt.tropo.md"], sorted(by_path))


class AManifestRowInTheHomeIsRefused(unittest.TestCase):
    """Pinned, not cured: `_ignored` already refuses a hidden folder, and the home is one. A row naming a retained source or the home
    itself is refused whole, before any write."""

    def test_a_source_in_the_home_and_the_home_itself_are_refused_by_plan(self):
        walker = load_walker()
        studio = ApplyStudio(self, walker)
        retained = studio.root / "projects" / "acme-demo" / HOME
        retained.mkdir()
        (retained / "old.txt").write_text("retained\n", encoding="utf-8")
        data = studio.manifest()
        data["files"][2]["source"] = f"projects/acme-demo/{HOME}/old.txt"
        data["folders"].append({"path": f"projects/acme-demo/{HOME}", "parent": "projects/acme-demo"})
        proc = studio.plan(data)
        self.assertEqual(1, proc.returncode, proc.stdout[-1500:] + proc.stderr[-800:])
        self.assertIn("key source: source-ignored:", proc.stdout, proc.stdout[-800:] + proc.stderr[-1200:])
        self.assertIn("key path: folder-ignored:", proc.stdout, proc.stdout[-800:] + proc.stderr[-1200:])
        clean = studio.plan(studio.manifest())
        self.assertEqual(0, clean.returncode, "the same Studio's unmodified manifest no longer plans:\n" + clean.stdout[-1500:])


class TheFolderToolEntry(FolderCase):
    """`mount` and `reconcile --resolve` take a path that becomes a root `adopt` later ingests. Inside the Studio's own home it is history."""

    def home_and_live(self):
        root = self.studio()
        parent = root / "04-external-work" / "parent"
        home, live = parent / HOME / "nested", parent / "live-child"
        home.mkdir(parents=True)
        live.mkdir()
        self.assertPlanted(home.is_dir() and live.is_dir(), "the home and its live sibling")
        return root, home, live

    def mount_live(self, root, live):
        """Mount a LIVE folder: a refusal here is an over-refusal, reported as an assertion and not as a stray exception."""
        try:
            return folder.mount(root, live, name="live")
        except folder.FolderMountError as stop:
            self.fail(f"mount refused a live folder: {stop}")

    def test_mount_refuses_a_path_inside_the_studios_retained_home(self):
        root, home, _live = self.home_and_live()
        with self.assertRaises(folder.FolderMountError) as raised:
            folder.mount(root, home, name="history")
            self.fail("mount accepted a path inside the Studio's retained home")
        self.assertIn(HOME, str(raised.exception))
        self.assertEqual({}, folder._load_registry(root).get("mounts", {}), "a refused mount was registered")

    def test_mount_of_the_live_sibling_still_works(self):
        root, _home, live = self.home_and_live()
        record = self.mount_live(root, live)
        self.assertEqual(str(live), record.path)

    def test_reconcile_resolve_refuses_a_path_inside_the_studios_retained_home(self):
        root, home, live = self.home_and_live()
        record = self.mount_live(root, live)
        with self.assertRaises(folder.FolderMountError) as raised:
            folder.reconcile(root, record.mount_uid, resolve_path=str(home))
            self.fail("reconcile --resolve accepted a path inside the retained home")
        self.assertIn(HOME, str(raised.exception))
        self.assertEqual(str(live), folder._load_registry(root)["mounts"][record.mount_uid]["path"],
                         "a refused --resolve still moved the mount")

    def test_reconcile_resolve_to_the_live_folder_still_works(self):
        root, _home, live = self.home_and_live()
        record = self.mount_live(root, live)
        try:
            report = folder.reconcile(root, record.mount_uid, resolve_path=str(live))
        except folder.FolderMountError as stop:
            self.fail(f"reconcile --resolve refused a live folder: {stop}")
        self.assertEqual(1, report.checked)


if __name__ == "__main__":
    unittest.main()
