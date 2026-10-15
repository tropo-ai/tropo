"""f0150d693472 — tropo-folder.py never reads a retained copy as live (A213 2712; Metis G152 concurred at 1499; AC14 as amended).

The batch importer retains the unchanged bytes of a replaced legacy sidecar or folder marker under `<folder>/.legacy-sidecars/<path under the folder>`.
That copy is history. The walker and the validator already treat it so; `tropo-folder.py` mounts external folders (SharePoint and OneDrive, the importer's
main use) and found sidecars and folder markers by `rglob` at ten sites, each of which matches a retained copy and would read it as a live sidecar or a
governed folder: a third reader of the same fact. The cure is ONE shared predicate beside the reserved constant (`legacy_home.in_retained_home`), applied
through ONE wrapper (`_live_rglob`) at all ten sites, never a copy per site.

    cd vault/tools && python3 -m unittest tests.test_tropo_folder_retained_home_f0150d693472 -v

WHAT TURNS EACH TEST RED (the controls are in test_import_manifest_f0150d693472.py):
  the predicate returns False  -> the four behaviour tests that read a retained copy as live.
  one site back to a raw rglob -> the structural guard, and the reconcile test when it is the reconcile site.
"""
from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_tropo_folder import FolderCase, folder  # noqa: E402  (the suite's Studio and cloud-folder fixtures, and the tool under contract)
from lib import legacy_home  # noqa: E402

FOREIGN_FILE_UID, FOREIGN_MARKER_UID, LIVE_CLAIMED_UID = "0badc0ffee01", "0badc0ffee02", "0badc0ffee09"


def _with_uid(text: str, uid: str) -> str:
    changed, count = re.subn(r"(?m)^uid:.*$", f"uid: {uid}", text, count=1)
    if count != 1:
        raise AssertionError("FIXTURE DID NOT PLANT: the sidecar or marker text has no uid line to rewrite")
    return changed


class TheFolderToolNeverReadsARetainedCopyAsLive(FolderCase):

    # -- the world -------------------------------------------------------------------------------------------------- #

    def cloud_with_live_files(self):
        root = self.studio()
        cloud = self.cloud_folder(files={"live.md": "# live\n"})
        return root, cloud

    def plant_retained_home(self, cloud: Path, *, file_uid=FOREIGN_FILE_UID, marker_uid=FOREIGN_MARKER_UID) -> dict:
        """What a batch import leaves under a mounted folder: a retained FILE sidecar, a retained FOLDER marker, and a plain file beside
        them. The copies are the bytes of real ones (the live sidecar and marker of the same folder) with another Studio's uids."""
        home = legacy_home.LEGACY_SIDECARS
        live_sidecar = cloud / ".tropo-studio" / "live.md.tropo.md"
        live_marker = cloud / ".tropo-studio" / ".tropo-folder.md"
        self.assertPlanted(live_sidecar.is_file() and live_marker.is_file(), "adopt wrote the live sidecar and the folder marker")
        retained = cloud / home / ".tropo-studio"
        retained.mkdir(parents=True)
        file_copy = retained / "old.md.tropo.md"
        file_copy.write_text(_with_uid(live_sidecar.read_text(encoding="utf-8"), file_uid).replace("../live.md", "../stray.md"),
                             encoding="utf-8")
        marker_copy = retained / ".tropo-folder.md"
        marker_copy.write_text(_with_uid(live_marker.read_text(encoding="utf-8"), marker_uid), encoding="utf-8")
        stray = cloud / home / "stray.md"
        stray.write_text("history\n", encoding="utf-8")
        for planted in (file_copy, marker_copy, stray):
            self.assertPlanted(home in planted.relative_to(cloud).parts, f"{planted} is not in the retained home")
        return {"file": file_copy, "marker": marker_copy, "stray": stray, "home": home}

    def adopted(self):
        root, cloud = self.cloud_with_live_files()
        record = folder.mount(root, cloud, name="Marketing")
        folder.adopt(root, record.mount_uid)
        return root, cloud, record

    # -- the enumerations ------------------------------------------------------------------------------------------- #

    def test_the_sidecar_listing_holds_the_live_sidecar_and_not_the_retained_one(self):
        _root, cloud, _record = self.adopted()
        planted = self.plant_retained_home(cloud)
        listed = folder._sidecar_relative_paths(cloud)
        self.assertIn(".tropo-studio/live.md.tropo.md", listed, "the listing lost the live sidecar (the exclusion is too wide)")
        self.assertEqual([path for path in listed if planted["home"] in path], [],
                         f"the mounted folder's sidecar listing included a retained copy: {listed}")

    def test_the_authority_snapshot_holds_no_uid_from_a_retained_copy(self):
        _root, cloud, _record = self.adopted()
        self.plant_retained_home(cloud)
        snapshot = folder._mount_authority_snapshot(cloud)
        self.assertTrue(snapshot, "FIXTURE DID NOT PLANT: the authority snapshot of an adopted folder is empty")
        self.assertEqual([uid for uid in (FOREIGN_FILE_UID, FOREIGN_MARKER_UID) if uid in snapshot], [],
                         "the mount's authority snapshot admitted a uid that exists only in a retained copy")

    def test_a_retained_copy_claiming_a_live_records_uid_does_not_collide_with_it(self):
        """The harm, concretely: a retained copy of a sidecar claims a uid that another, unrelated record of this Studio owns. Swept as a
        live claim it makes the preflight raise UID_COLLISION, and the mount is refused for a copy that is history."""
        root, cloud, record = self.adopted()
        (root / "vault" / "files" / f"{LIVE_CLAIMED_UID}.md").write_text(
            f"---\nuid: {LIVE_CLAIMED_UID}\ntype: note\ntitle: an unrelated record\nstatus: active\n---\n\nOwned by no mount.\n", encoding="utf-8")
        self.plant_retained_home(cloud, file_uid=LIVE_CLAIMED_UID)
        try:
            folder._preflight_mount_uid_collisions(root, cloud, record.mount_uid)
        except folder.FolderMountError as refusal:
            self.fail(f"the preflight read a retained copy as a live claim: {refusal}")

    def test_a_retained_marker_claiming_a_live_records_uid_does_not_collide_with_it(self):
        """The same harm through the folder-marker claims, which the sidecar test above does not reach."""
        root, cloud, record = self.adopted()
        (root / "vault" / "files" / f"{LIVE_CLAIMED_UID}.md").write_text(
            f"---\nuid: {LIVE_CLAIMED_UID}\ntype: note\ntitle: an unrelated record\nstatus: active\n---\n\nOwned by no mount.\n", encoding="utf-8")
        self.plant_retained_home(cloud, marker_uid=LIVE_CLAIMED_UID)
        try:
            folder._preflight_mount_uid_collisions(root, cloud, record.mount_uid)
        except folder.FolderMountError as refusal:
            self.fail(f"the preflight read a retained folder marker as a live claim: {refusal}")

    def test_a_projection_with_a_dangling_handle_is_not_reported_through_a_retained_copy(self):
        """The repair reports a mount's projections whose handles no longer resolve, but only the projections the mount OWNS: those whose uid
        some live sidecar or marker of the mount holds. A uid found only in a retained copy owns nothing here."""
        root, cloud, record = self.adopted()
        (root / "vault" / "files" / f"{FOREIGN_FILE_UID}.md").write_text(
            f"---\nuid: {FOREIGN_FILE_UID}\ntype: external-artifact\ntitle: an old record\nstatus: active\n"
            f"availability: {folder.AVAILABILITY_AVAILABLE}\nsource_path: /nowhere/at/all/old.md\n---\n\nHistory.\n", encoding="utf-8")
        self.plant_retained_home(cloud)
        stats = folder._repair_projections(root, cloud, record.mount_uid)
        self.assertEqual([item for item in stats["unresolved"] if item.get("uid") == FOREIGN_FILE_UID], [],
                         f"the repair reported a dangling handle for a uid that exists only in a retained copy: {stats['unresolved']}")

    # -- the verbs ------------------------------------------------------------------------------------------------- #

    def test_the_reconcile_pass_defers_no_event_about_a_retained_copy(self):
        """A retained sidecar has no source file beside it, so a pass that read the home as a governed folder would surface it as an orphan
        sidecar for a human to resolve: noise about history. The live sidecar of a deleted source IS such an orphan and must still be."""
        root, cloud, record = self.adopted()
        planted = self.plant_retained_home(cloud)
        (cloud / "live.md").unlink()                                 # the live sidecar is now an orphan the pass should surface
        stats = folder._reconcile_sidecars(root, cloud, record.mount_uid, "talos")
        deferred = [json.dumps(event) for event in stats["deferred"]]
        self.assertTrue(any("live.md" in line for line in deferred),
                        f"FIXTURE DID NOT PLANT: the pass deferred no event for a live orphan sidecar: {deferred}")
        self.assertEqual([line for line in deferred if planted["home"] in line], [],
                         f"the reconcile pass deferred an event about a retained copy: {deferred}")

    def test_reconcile_of_a_folder_that_holds_a_retained_home_projects_nothing_from_it(self):
        root, cloud, record = self.adopted()      # the live sidecar and marker now exist to copy
        self.plant_retained_home(cloud)
        folder.reconcile(root, record.mount_uid)  # its repair walks the whole mounted folder
        projected = sorted(path.stem for path in (root / "vault" / "files").glob("*.md"))
        self.assertEqual([uid for uid in (FOREIGN_FILE_UID, FOREIGN_MARKER_UID) if uid in projected], [],
                         "the folder tool projected a uid that exists only in a retained copy")
        self.assertTrue(projected, "FIXTURE DID NOT PLANT: the Studio holds no projection at all")

    # -- the structure --------------------------------------------------------------------------------------------- #

    def test_every_rglob_in_the_tool_goes_through_the_one_wrapper(self):
        """Ten sites find sidecars and folder markers by rglob. They go through ONE wrapper, `_live_rglob`, which applies the shared predicate;
        a raw `.rglob(` anywhere else in the tool is a site that would read a retained copy as live."""
        source = (TOOLS / "tropo-folder.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        inside_wrapper = set()
        wrapper = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_live_rglob"), None)
        self.assertIsNotNone(wrapper, "tropo-folder.py has no _live_rglob: sidecars and markers are found by raw rglob")
        for node in ast.walk(wrapper):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "rglob":
                inside_wrapper.add(node.lineno)
        raw = sorted(node.lineno for node in ast.walk(tree)
                     if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "rglob"
                     and node.lineno not in inside_wrapper)
        self.assertEqual(raw, [], f"a raw rglob outside _live_rglob would read a retained copy as live, at lines {raw}")
        uses = sum(1 for node in ast.walk(tree)
                   if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_live_rglob")
        self.assertGreaterEqual(uses, 10, f"only {uses} sites use _live_rglob; the ten rglob sites are not all routed through it")
        self.assertIn("legacy_home.in_retained_home(", ast.get_source_segment(source, wrapper),
                      "_live_rglob does not apply the shared predicate")


if __name__ == "__main__":
    unittest.main()
