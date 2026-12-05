"""Locked f0152da71fdf: source edits through ordinary activation and native indexes."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
import shutil
import tempfile
from pathlib import Path
from datetime import datetime, timezone

from tests import test_project_inbox_on_activation as fixture


class SourceRefresh(fixture.ProjectInboxActivation):
    # Reuse setup and the real boot CLI, not the parent's unrelated test cases.
    def setUp(self):
        super().setUp()
        self.drop.unlink()
        self.drop = self.project / "01-inbox/materials.md"
        self.drop.write_text("First source bytes\n")
        self.companion = self.drop.parent / ".tropo-studio" / (self.drop.name + ".tropo.md")
        self.activate("R1")
        self.uid = fixture.front(self.companion)["uid"]
        self.record = self.studio.files / (self.uid + ".md")

    def surfaces(self):
        rows = [json.loads(line) for line in self.studio.current_surface.read_text().splitlines()]
        rows = [row for row in rows if row.get("uid") == self.uid]
        self.assertEqual(len(rows), 1)
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            sql = db.execute("SELECT fm_json FROM entries WHERE uid=?", (self.uid,)).fetchall()
        self.assertEqual(len(sql), 1)
        return [fixture.front(self.companion), fixture.front(self.record), rows[0], json.loads(sql[0][0])]

    def assert_fresh(self, identity=None):
        digest = hashlib.sha256(self.drop.read_bytes()).hexdigest()
        mtime = datetime.fromtimestamp(self.drop.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for surface in self.surfaces():
            self.assertEqual(surface["uid"], self.uid)
            self.assertEqual(surface.get("source_hash"), identity or digest)
            self.assertEqual(surface.get("content_sha256"), digest)
            self.assertEqual(int(surface["source_size_bytes"]), self.drop.stat().st_size)
            actual = datetime.fromisoformat(str(surface["source_mtime"]).replace("Z", "+00:00"))
            self.assertEqual(actual.strftime("%Y-%m-%dT%H:%M:%SZ"), mtime)

    def test_regression(self):
        before = self.surfaces()
        self.drop.write_text("An edited source with different bytes\n")
        receipt = self.activate("R2")
        fields = ("uid", "source_hash", "content_sha256", "source_size_bytes", "source_mtime")
        print("four-surfaces", json.dumps({"before": [{k: r.get(k) for k in fields} for r in before],
                                         "after": [{k: r.get(k) for k in fields} for r in self.surfaces()]}, default=str))
        self.assert_fresh()
        self.assertIn("refreshed 1", receipt)
        self.assertIn(str(self.drop.relative_to(self.root)), receipt)
        self.assertNotEqual(before[0]["source_hash"], self.surfaces()[0]["source_hash"])

    def test_regression_same_size_legacy_authored(self):
        from lib import import_pair
        authored = dict(title="Authored title", description="Preserve me", owner="researcher",
                        relations=[{"rel": "references", "to": fixture.SIBLING}],
                        member_of=fixture.front(self.companion)["member_of"] + [fixture.SIBLING])
        for path in (self.companion, self.record):
            import_pair.patch_location(path, dict(authored, content_sha256=None))
        fixture.rebuild.freshen_many({self.uid}, self.root)
        before = self.drop.stat()
        self.drop.write_bytes(b"Other source bytes\n")
        self.assertEqual(self.drop.stat().st_size, before.st_size)
        os.utime(self.drop, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.activate("R2")
        self.assert_fresh()
        for surface in self.surfaces()[:2]:
            for key, value in authored.items():
                self.assertEqual(surface[key], value)

    def stable_office(self, text):
        # A real PowerPoint fixture, with its OOXML relationships/content types
        # intact; identity is extracted from core.xml, never stubbed.
        with zipfile.ZipFile(fixture.DECK) as original, zipfile.ZipFile(self.drop, "w") as archive:
            for item in original.infolist():
                data = original.read(item.filename)
                if item.filename == "docProps/core.xml":
                    core = ET.fromstring(data)
                    tag = "{http://purl.org/dc/elements/1.1/}identifier"
                    identifier = core.find(tag)
                    if identifier is None:
                        identifier = ET.SubElement(core, tag)
                    identifier.text = "fixed-document-identity"
                    data = ET.tostring(core, encoding="utf-8", xml_declaration=True)
                elif item.filename == "ppt/slides/slide1.xml":
                    self.assertIn(b"Spring Workshop", data)
                    data = data.replace(b"Spring Workshop", text.encode())
                archive.writestr(item, data)

    def test_stable_id(self):
        self.drop = self.project / "01-inbox/stable.pptx"
        self.stable_office("old slide")
        self.activate("R2")
        self.companion = self.drop.parent / ".tropo-studio" / (self.drop.name + ".tropo.md")
        self.uid = fixture.front(self.companion)["uid"]
        self.record = self.studio.files / (self.uid + ".md")
        before = self.surfaces()[0]
        self.assertEqual(before["hash_function"], "stable-id")
        self.stable_office("edited slide and more")
        self.activate("R3")
        self.assert_fresh(before["source_hash"])
        self.assertNotEqual(before["content_sha256"], self.surfaces()[0]["content_sha256"])
        target = self.project / "stable.pptx"
        self.drop.rename(target)
        self.drop = target
        self.activate("R4")
        self.companion = self.drop.parent / ".tropo-studio" / (self.drop.name + ".tropo.md")
        self.assert_fresh(before["source_hash"])
        self.assertEqual(fixture.front(self.companion)["hash_function"], "stable-id")

    def protected(self):
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            rows = db.execute("SELECT * FROM entries WHERE uid=?", (self.uid,)).fetchall()
        return (self.companion.read_bytes(), self.record.read_bytes(),
                self.studio.current_surface.read_bytes(), rows,
                self.companion.stat().st_mtime_ns, self.record.stat().st_mtime_ns)

    def test_quiet(self):
        before = self.protected()
        self.assertIn("refreshed 0", self.activate("R2"))
        self.assertEqual(self.protected(), before)
        stat = self.drop.stat()
        os.utime(self.drop, (stat.st_atime, stat.st_mtime + 3600))
        self.assertIn("refreshed 0", self.activate("R3"))
        self.assertEqual(self.protected(), before)

    def test_quiet_legacy_plain_digest(self):
        from lib import import_pair
        for path in (self.companion, self.record):
            import_pair.patch_location(path, {"content_sha256": None})
        fixture.rebuild.freshen_many({self.uid}, self.root)
        before = self.protected()
        self.assertIn("refreshed 0", self.activate("LegacyQuiet"))
        self.assertEqual(self.protected(), before)
        stat = self.drop.stat()
        os.utime(self.drop, (stat.st_atime, stat.st_mtime + 3600))
        self.assertIn("refreshed 0", self.activate("R3"))
        self.assertEqual(self.protected(), before)

    def reconcile(self, folder):
        scope = "folder:" + str(folder.relative_to(self.root)) if folder is not None else "full-studio"
        proc = subprocess.run([sys.executable, str(fixture.TOOLS / "tropo-import-walker.py"),
                               "--studio-root", str(self.root), "reconcile", "--scope", scope,
                               "--apply", "--executive", "researcher", "--run-uid", "fixture-refresh"],
                              cwd=self.root, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def test_scope(self):
        binding = [self.studio.files / "aaaa00000043.md", self.root / "vault/agents/aaaa00000044.md"]
        originals = {p: p.read_text() for p in binding}
        for p, text in originals.items():
            p.write_text(text.replace(fixture.PROJECT, fixture.SIBLING))
        self.activate("S1")
        for p, text in originals.items():
            p.write_text(text)
        sibling_pair = next(self.sibling.rglob("*.pptx.tropo.md"))
        sibling_uid = fixture.front(sibling_pair)["uid"]
        sibling_record = self.studio.files / (sibling_uid + ".md")
        before = (fixture.snapshot(self.sibling), sibling_record.read_bytes())
        rows = lambda: [json.loads(line) for line in self.studio.current_surface.read_text().splitlines()
                        if json.loads(line).get("uid") == sibling_uid]
        before_rows = rows()
        vault_before = fixture.snapshot(self.studio.files)
        indexed_before = {r["uid"]: r for r in map(json.loads, self.studio.current_surface.read_text().splitlines())}
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            sql_before = dict(db.execute("SELECT uid, fm_json FROM entries"))
        (self.sibling / "01-inbox/Summer speaker.pptx").write_bytes(b"edited sibling")
        expected_tree = fixture.snapshot(self.sibling)
        self.drop.write_text("edited activated project")
        self.activate("R2")
        self.assert_fresh()
        self.assertEqual(fixture.snapshot(self.sibling), expected_tree)
        self.assertEqual(sibling_record.read_bytes(), before[1])
        self.assertEqual(rows(), before_rows)
        with sqlite3.connect(self.root / "vault/00-index.sqlite") as db:
            self.assertEqual(json.loads(db.execute("SELECT fm_json FROM entries WHERE uid=?", (sibling_uid,)).fetchone()[0])["source_hash"], before_rows[0]["source_hash"])
            sql_after = dict(db.execute("SELECT uid, fm_json FROM entries"))
        vault_after = fixture.snapshot(self.studio.files)
        indexed_after = {r["uid"]: r for r in map(json.loads, self.studio.current_surface.read_text().splitlines())}
        for uid in indexed_before:
            if uid != self.uid:
                self.assertEqual(indexed_before[uid], indexed_after[uid])
                self.assertEqual(sql_before[uid], sql_after[uid])
        for name, content in vault_before.items():
            if name != self.record.relative_to(self.studio.files):
                self.assertEqual(content, vault_after[name])

    def test_reconcile(self):
        self.drop.write_text("edited by a person")
        self.reconcile(self.project)
        self.assert_fresh()
        before = self.protected()
        self.assertIn("refreshed 0", self.activate("R2"))
        self.assertEqual(self.protected(), before)

    def test_reconcile_stable_id_matches_activation(self):
        self.drop = self.project / "01-inbox/stable.pptx"
        self.stable_office("before")
        self.activate("Office1")
        self.companion = self.drop.parent / ".tropo-studio" / (self.drop.name + ".tropo.md")
        self.uid = fixture.front(self.companion)["uid"]
        self.record = self.studio.files / (self.uid + ".md")
        old_pair = [p.read_bytes() for p in (self.companion, self.record)]
        identity = self.surfaces()[0]["source_hash"]
        self.stable_office("edited source with stable identity")
        self.activate("Office2")
        fields = ("source_hash", "hash_function", "content_sha256", "source_size_bytes", "source_mtime")
        expected = [{k: str(row[k]) for k in fields} for row in self.surfaces()]
        for path, raw in zip((self.companion, self.record), old_pair):
            path.write_bytes(raw)
        fixture.rebuild.freshen_many({self.uid}, self.root)
        report = json.loads(self.reconcile(self.project))
        self.assertEqual(report["events_deferred"], 0)
        self.assert_fresh(identity)
        self.assertEqual([{k: str(row[k]) for k in fields} for row in self.surfaces()], expected)

    def test_reconcile_legacy_office_is_baselined_without_conflict(self):
        from lib import import_pair
        self.drop = self.project / "01-inbox/legacy.docx"
        self.stable_office("legacy source")
        self.activate("Legacy1")
        self.companion = self.drop.parent / ".tropo-studio" / (self.drop.name + ".tropo.md")
        self.uid = fixture.front(self.companion)["uid"]
        self.record = self.studio.files / (self.uid + ".md")
        for path in (self.companion, self.record):
            import_pair.patch_location(path, {"content_sha256": None})
        fixture.rebuild.freshen_many({self.uid}, self.root)
        (self.studio.files / "aaaa00000099.md").write_text(
            f'---\nuid: aaaa00000099\ntype: working-copy\nstate: active\nderived_from:\n  - "{self.uid}"\n'
            'created: "2026-01-01"\nmodified: "2026-01-02"\n---\nAuthored working copy\n')
        original = self.drop.read_bytes()
        report = json.loads(self.reconcile(self.project))
        self.assertFalse(any(e["type"] == "content-change" for e in report["events"]))
        self.assertFalse(any(e["action"] in ("judgment", "reversion") for e in report["events"]))
        self.assert_fresh(self.surfaces()[0]["source_hash"])
        self.assertEqual(self.drop.read_bytes(), original)
        before = self.protected()
        repeat = json.loads(self.reconcile(self.project))
        self.assertEqual(repeat["events"], [])
        self.assertEqual(self.protected(), before)

    def test_reconcile_mounted_legacy_and_edited_office(self):
        from lib import import_pair
        from lib.project_inbox import _tool
        folder = _tool("tropo-folder")
        folder.walker._mint_mod_iw.set_studio_root(self.root)
        external = self.root.parent / (self.root.name + "-mounted")
        external.mkdir()
        self.addCleanup(shutil.rmtree, external)
        self.drop = external / "legacy.pptx"
        self.stable_office("legacy office")
        legacy = self.drop
        self.drop = external / "edited.pptx"
        self.stable_office("before office")
        mounted = folder.mount(self.root, external, name="Office sources", mounted_by="researcher")
        folder.adopt(self.root, mounted.mount_uid, executive="researcher")
        legacy_sidecar = external / ".tropo-studio/legacy.pptx.tropo.md"
        import_pair.patch_location(legacy_sidecar, {"content_sha256": None})
        # Project a genuine pre-digest pair through the mount owner's native
        # transaction; no direct JSONL/SQLite writes in the fixture.
        registry = folder._load_registry(self.root)
        mount_row = registry["mounts"][mounted.mount_uid]
        mount_row["projection_metadata"] = folder._mount_authority_snapshot(external)
        folder._repair_projections(self.root, external, mounted.mount_uid,
                                   registry=registry, registry_raw=mount_row)
        legacy_uid = fixture.front(legacy_sidecar)["uid"]
        self.assertNotIn("content_sha256", fixture.front(self.studio.files / (legacy_uid + ".md")))
        self.companion = external / ".tropo-studio/edited.pptx.tropo.md"
        self.uid = fixture.front(self.companion)["uid"]
        self.record = self.studio.files / (self.uid + ".md")
        identity = fixture.front(self.companion)["source_hash"]
        self.stable_office("after office stable ID")
        command = [sys.executable, str(fixture.TOOLS / "tropo-folder.py"), "reconcile", mounted.mount_uid,
                   "--root", str(self.root), "--as", "researcher"]
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_fresh(identity)
        self.assertEqual(fixture.front(legacy_sidecar)["content_sha256"], hashlib.sha256(legacy.read_bytes()).hexdigest())
        before = (legacy_sidecar.read_bytes(), self.companion.read_bytes(), self.record.read_bytes())
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((legacy_sidecar.read_bytes(), self.companion.read_bytes(), self.record.read_bytes()), before)
        for boundary in (self.companion, self.record):
            self.stable_office("interrupted mount " + boundary.name)
            code = '''import os, runpy, sys
from pathlib import Path
target, tool = sys.argv[1:3]
arguments = sys.argv[3:]
sys.path.insert(0, str(Path(tool).parent))
original = os.replace
def interrupted(src, dst, *a, **kw):
    result = original(src, dst, *a, **kw)
    if Path(dst) == Path(target): os._exit(87)
    return result
os.replace = interrupted
sys.argv = [tool] + arguments
runpy.run_path(tool, run_name="__main__")
'''
            result = subprocess.run([sys.executable, "-B", "-c", code, str(boundary), *command[1:]],
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 87, result.stdout + result.stderr)
            result = subprocess.run(command, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assert_fresh(identity)

    def test_reconcile_fault_retry_each_boundary(self):
        for number, boundary in enumerate((self.companion, self.record,
                                          self.root / "vault/00-index.jsonl",
                                          self.root / "vault/00-index.sqlite")):
            with self.subTest(boundary=boundary.name):
                self.drop.write_text(f"reconcile crash {number}")
                code = '''import os, runpy, sys
from pathlib import Path
tool, target, root, scope = sys.argv[1:]
sys.path.insert(0, str(Path(tool).parent))
original = os.replace
def interrupted(src, dst, *a, **kw):
    result = original(src, dst, *a, **kw)
    if Path(dst) == Path(target): os._exit(87)
    return result
os.replace = interrupted
sys.argv = [tool, "--studio-root", root, "reconcile", "--scope", scope, "--apply", "--executive", "researcher", "--run-uid", "fixture-fault"]
runpy.run_path(tool, run_name="__main__")
'''
                proc = subprocess.run([sys.executable, "-B", "-c", code,
                                       str(fixture.TOOLS / "tropo-import-walker.py"), str(boundary), str(self.root),
                                       "folder:" + str(self.project.relative_to(self.root))], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 87, proc.stdout + proc.stderr)
                result = json.loads(self.reconcile(self.project))
                self.assertEqual(result["events_deferred"], 0)
                self.assert_fresh()
                self.assertEqual(json.loads(self.reconcile(self.project))["events"], [])

    def test_reconcile_index_refusal_is_per_event(self):
        other = self.project / "01-inbox/z-second.md"
        other.write_text("old second")
        self.activate("Second")
        other_pair = other.parent / ".tropo-studio/z-second.md.tropo.md"
        self.drop.write_text("changed first")
        other.write_text("changed second")
        code = '''import runpy, sys
from pathlib import Path
tool, root, scope, refused = sys.argv[1:]
sys.path.insert(0, str(Path(tool).parent))
from lib import project_inbox, import_apply
original = project_inbox._tool
def tool_loader(name):
    module = original(name)
    if name == "tropo-rebuild-index":
        native = module.freshen_many
        def freshen(uids, studio):
            if refused in uids: raise import_apply.IndexRefused("planted index refusal")
            return native(uids, studio)
        module.freshen_many = freshen
    return module
project_inbox._tool = tool_loader
sys.argv = [tool, "--studio-root", root, "reconcile", "--scope", scope, "--apply", "--executive", "researcher", "--run-uid", "fixture-refusal"]
runpy.run_path(tool, run_name="__main__")
'''
        result = subprocess.run([sys.executable, "-B", "-c", code, str(fixture.TOOLS / "tropo-import-walker.py"),
                                 str(self.root), "folder:" + str(self.project.relative_to(self.root)), self.uid],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report["events_applied"], report["events_deferred"]), (1, 1))
        self.assertTrue(any("planted index refusal" in str(e.get("deferred_reason")) for e in report["events"]))
        self.assertEqual(fixture.front(other_pair)["content_sha256"], hashlib.sha256(other.read_bytes()).hexdigest())
        self.reconcile(self.project)
        self.assert_fresh()

    def test_reconcile_root_source(self):
        from types import SimpleNamespace
        from lib.project_inbox import _tool
        walker = _tool("tropo-import-walker")
        walker._mint_mod_iw.set_studio_root(self.root)
        self.drop = self.root / "root-material.txt"
        self.drop.write_text("root before")
        walker.cmd_create_sidecar(SimpleNamespace(source=str(self.drop), owner="researcher",
                                                  executive="researcher", run_uid="fixture-root"), self.root)
        self.companion = self.root / ".tropo-studio/root-material.txt.tropo.md"
        self.uid = fixture.front(self.companion)["uid"]
        self.record = self.studio.files / (self.uid + ".md")
        fixture.rebuild.freshen_many({self.uid}, self.root)
        self.drop.write_text("root after")
        report = json.loads(self.reconcile(None))
        self.assertEqual(report["events_deferred"], 0)
        self.assert_fresh()
        repeat = json.loads(self.reconcile(None))
        self.assertFalse(any(event.get("path") == self.drop.name for event in repeat["events"]))

    def test_fault(self):
        from lib import import_pair
        for path in (self.companion, self.record):
            import_pair.patch_location(path, {"description": "Authored before crash"})
        fixture.rebuild.freshen_many({self.uid}, self.root)
        for number, boundary in enumerate((self.companion, self.record,
                                          self.root / "vault/00-index.jsonl",
                                          self.root / "vault/00-index.sqlite")):
            with self.subTest(boundary=boundary.name):
                self.drop.write_text(f"New bytes for native crash boundary {number}")
                expected = self.drop.read_bytes()
                # Kill the actual boot process after the native rename. No fake
                # indexer, thrown exception or fixture-only state reconstruction.
                code = '''import os, runpy, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
target = Path(sys.argv[2])
original = os.replace
def interrupted(src, dst, *a, **kw):
    result = original(src, dst, *a, **kw)
    if Path(dst) == target:
        os._exit(87)
    return result
os.replace = interrupted
sys.argv = [str(Path(sys.argv[1]) / "tropo-boot-run.py"), "--studio", sys.argv[3], "open", "--agent", "researcher", "--generation", sys.argv[4]]
runpy.run_path(sys.argv[0], run_name="__main__")
'''
                proc = subprocess.run([sys.executable, "-B", "-c", code, str(fixture.TOOLS),
                                       str(boundary), str(self.root), f"F{number}"],
                                      cwd=self.root, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 87, proc.stdout + proc.stderr)
                self.activate(f"Retry{number}")
                self.assert_fresh()
                self.assertEqual(self.drop.read_bytes(), expected)
                for surface in self.surfaces()[:2]:
                    self.assertEqual(surface["description"], "Authored before crash")
                before = self.protected()
                self.assertIn("refreshed 0", self.activate(f"Quiet{number}"))
                self.assertEqual(self.protected(), before)

    def test_scope_private_receipt(self):
        from tests.test_project_file_moves_f015b39f9fb2 import FileMoves
        before = self.protected()
        self.drop.write_text("hidden edited bytes")
        receipt = FileMoves.hidden_activation(self)
        self.assertNotIn(self.uid, receipt)
        self.assertNotIn(self.drop.name, receipt)
        self.assertEqual(self.protected(), before)

    def test_quiet_one_index_view(self):
        for number in range(10):
            (self.project / f"file-{number}.txt").write_text(str(number))
        self.activate("Many")
        code = '''import runpy, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lib import import_apply, project_inbox
counts = {"view": 0, "indexer": 0}
original_view, original_tool = import_apply.source_refresh_view, project_inbox._tool
def view(*args, **kwargs):
    counts["view"] += 1
    assert len(kwargs["uids"]) == 11, kwargs
    return original_view(*args, **kwargs)
def tool(name):
    if name == "tropo-rebuild-index": counts["indexer"] += 1
    return original_tool(name)
import_apply.source_refresh_view, project_inbox._tool = view, tool
sys.argv = [str(Path(sys.argv[1]) / "tropo-boot-run.py"), "--studio", sys.argv[2], "open", "--agent", "researcher", "--generation", "Count"]
try: runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit as exc: assert exc.code in (0, None)
assert counts == {"view": 1, "indexer": 1}, counts
'''
        proc = subprocess.run([sys.executable, "-B", "-c", code, str(fixture.TOOLS), str(self.root)],
                              cwd=self.root, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("refreshed 0", proc.stdout)

    def test_regression_refreshes_index_in_one_batch(self):
        for number in range(3):
            (self.project / f"batch-{number}.txt").write_text("before")
        self.activate("BatchSeed")
        for number in range(3):
            (self.project / f"batch-{number}.txt").write_text("after")
        code = '''import runpy, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lib import project_inbox
original = project_inbox._tool
batches = []
def tool(name):
    module = original(name)
    if name == "tropo-rebuild-index":
        native = module.freshen_many
        def freshen(uids, root):
            batches.append(set(uids))
            return native(uids, root)
        module.freshen_many = freshen
    return module
project_inbox._tool = tool
sys.argv = [str(Path(sys.argv[1]) / "tropo-boot-run.py"), "--studio", sys.argv[2], "open", "--agent", "researcher", "--generation", "BatchRefresh"]
try: runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit as exc: assert exc.code in (0, None)
assert len(batches) == 1 and len(batches[0]) == 3, batches
'''
        result = subprocess.run([sys.executable, "-B", "-c", code, str(fixture.TOOLS), str(self.root)],
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("refreshed 3", result.stdout)

    def _concurrent_save(self, other=False):
        if other:
            second = self.project / "01-inbox/z-second.md"
            second.write_text("second before")
            self.activate("Second")
        before = self.protected()
        if other:
            second.write_text("second changed")
        self.drop.write_text("edit before activation")
        code = '''import runpy, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lib import project_inbox
original_tool = project_inbox._tool
source = Path(sys.argv[3])
reads = [0]
def tool(name):
    module = original_tool(name)
    if name == "tropo-import-walker":
        original_hash = module._plain_sha256
        def changed(path):
            digest = original_hash(path)
            if Path(path) == source:
                reads[0] += 1
                if reads[0] == 2: source.write_text("concurrent save")
            return digest
        module._plain_sha256 = changed
    return module
project_inbox._tool = tool
sys.argv = [str(Path(sys.argv[1]) / "tropo-boot-run.py"), "--studio", sys.argv[2], "open", "--agent", "researcher", "--generation", "Concurrent"]
runpy.run_path(sys.argv[0], run_name="__main__")
'''
        proc = subprocess.run([sys.executable, "-B", "-c", code, str(fixture.TOOLS), str(self.root), str(self.drop)],
                              cwd=self.root, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("source changed during refresh", proc.stdout + proc.stderr)
        after = self.protected()
        self.assertEqual(after[:2] + after[3:], before[:2] + before[3:])
        if other:
            self.assertIn("refreshed 1", proc.stdout)
            self.assertIn("Deferred:", proc.stdout)
            self.assertIn("materials.md", proc.stdout)
            pair = second.parent / ".tropo-studio/z-second.md.tropo.md"
            self.assertEqual(fixture.front(pair)["content_sha256"], hashlib.sha256(second.read_bytes()).hexdigest())
        else:
            self.assertEqual(after, before)
        self.assertEqual(self.drop.read_text(), "concurrent save")
        self.activate("RetrySave")
        self.assert_fresh()

    def test_fault_concurrent_save_defers(self):
        self._concurrent_save()

    def test_fault_concurrent_save_continues(self):
        self._concurrent_save(other=True)

    def test_mutation(self):
        mutations = [
            ("reconcile-identity-only", "tropo-import-walker.py",
             "    from lib.import_apply import source_refresh_needed\n",
             "    return ('content-change', None) if current_hash != front.get('source_hash') else (None, None)\n",
             "test_reconcile_stable_id_matches_activation"),
            ("reconcile-companion-means-done", "tropo-import-walker.py",
             "if source_refresh_needed(studio_root, source, _source_refresh_api(), view=view):",
             "if False:  # companion digest agrees, forget record and index recovery",
             "test_reconcile_fault_retry_each_boundary"),
            ("identity-only", "lib/import_apply.py",
             'digest = walker._plain_sha256(source)\n    recorded = front.get("content_sha256")',
             'digest = walker.compute_hash(source)[0]\n    recorded = front.get("source_hash")', "test_stable_id"),
            ("companion-only", "lib/import_apply.py",
             'import_pair.patch_location(import_pair.entry_path(studio, uid), updates)',
             'pass  # accidentally omit the record', "test_regression"),
            ("mtime-only", "lib/import_apply.py",
             'if digest != recorded:',
             'if digest != recorded or str(front.get("source_mtime")).replace("+00:00", "Z").replace(" ", "T") != datetime.fromtimestamp(source.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"):',
             "test_quiet"),
            ("whole-studio", "lib/project_inbox.py",
             '        if failed:\n',
             '''        from lib.import_apply import refresh_source
        for row in index_surfaces.read_jsonl_strict(studio / "vault/00-index.jsonl"):
            if row.get("type") == "external-artifact" and row.get("source_path"):
                refresh_source(studio, studio / row["source_path"], walker,
                               _tool("tropo-rebuild-index").freshen_many, actor=agent)
        if failed:
''', "test_scope"),
        ]
        with tempfile.TemporaryDirectory() as temporary:
            copied = Path(temporary) / "vault/tools"
            shutil.copytree(fixture.TOOLS, copied, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            shutil.copytree(fixture.TOOLS.parents[1] / ".tropo/scripts", Path(temporary) / ".tropo/scripts",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            # The copied runtime needs its own genesis for the walker's native
            # event minting, just as an installed runtime has one.
            subprocess.run([sys.executable, str(copied / "tropo-mint-id.py"), "--kind", "studio"],
                           cwd=temporary, check=True, capture_output=True)
            suite = copied / "tests/test_source_refresh_f0152da71fdf.py"
            for name, relative, original, replacement, selected in mutations:
                with self.subTest(mutation=name):
                    path = copied / relative
                    source = path.read_text()
                    self.assertEqual(source.count(original), 1)
                    path.write_text(source.replace(original, replacement))
                    command = [sys.executable, "-B", "-m", "pytest", str(suite), "-q", "-k", selected]
                    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
                    red = subprocess.run(command, cwd=temporary, env=env, capture_output=True, text=True)
                    self.assertEqual(red.returncode, 1, name + red.stdout + red.stderr)
                    self.assertIn("AssertionError", red.stdout, red.stdout + red.stderr)
                    path.write_text(source)
                    green = subprocess.run(command, cwd=temporary, env=env, capture_output=True, text=True)
                    self.assertEqual(green.returncode, 0, green.stdout + green.stderr)
                    print(name, "native assertion red, restored green")


# unittest inheritance would otherwise collect all the fixture's tests twice.
for _name in list(vars(fixture.ProjectInboxActivation)):
    if _name.startswith("test_"):
        setattr(SourceRefresh, _name, None)
