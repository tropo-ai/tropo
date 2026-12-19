"""Item 7, slice 2 (task f01566e2bc2a): more readers accept `<slug>-<uid>.md` beside `<uid>.md`.

Same disposable Studio as slice 1 (`Studio` and the `studio` fixture, which runs every test with
the readable-filenames flag off and on). Ranked items 4 (the Office round-trip), 5 (project
folders), 8 (a mint's activation provenance), the Shape B readers that read an index path first
(a stale index names a file renamed since), and Metis's K3: the header's uid beats the file name.

Two files claiming one uid: a writer or mover refuses by name and writes neither; a read-only
reader says so and goes on.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tests.test_readers_readable_names_f01566e2bc2a import Studio, studio  # noqa: F401 - the fixture


def _files(studio: Studio) -> list:
    return sorted(p.name for p in (studio.root / "vault" / "files").glob("*.md"))


def _rows(studio: Studio) -> dict:
    index = studio.root / "vault" / "00-index.jsonl"
    return {row["uid"]: row for row in (json.loads(line) for line in index.read_text().splitlines() if line.strip())}


# ── Item 4: the Office round-trip ───────────────────────────────────────────────────────

def _projection(studio: Studio, uid: str, *, name: str | None = None, source: str = "notes") -> Path:
    path = studio.root / "docs" / f"{source}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {source}\n\nHello from {source}.\n", encoding="utf-8")
    return studio.put(uid, {"type": "external-artifact", "title": source, "source_path": f"docs/{source}.md",
                            "state": "active"}, name=name)


def test_item4_extract_derives_from_bare_and_slug_named_projection(studio):
    _projection(studio, "abcd0001", source="bare")
    _projection(studio, "abcd0003", name="notes-abcd0003.md", source="named")
    for projection, working in (("abcd0001", "abcd0002"), ("abcd0003", "abcd0004")):
        result = studio.run("tropo-extract.py", "--projection", projection, "--studio-root", str(studio.root),
                            "--working-uid", working)
        assert "does not resolve" not in result.stderr, result.stderr
        assert result.returncode == 0, result.stdout + result.stderr
        # Slice 4: a new working copy is named by the switch (`vendor-...` on, `<uid>.md` off); found by uid.
        written = _gp_resolve(studio, working)
        assert f'derived_from:\n  - "{projection}"' in written.read_text()
    assert "abcd0003.md" not in _files(studio)


def test_item4_extract_two_files_refuse_and_write_nothing(studio):
    first = _projection(studio, "abcd0005", name="notes-abcd0005.md")
    studio.twin(first, "abcd0005.md")
    before = studio.snapshot()
    result = studio.run("tropo-extract.py", "--projection", "abcd0005", "--studio-root", str(studio.root),
                        "--working-uid", "abcd0006")
    assert result.returncode != 0
    assert "claim" in result.stderr and "abcd0005" in result.stderr, result.stderr
    assert studio.snapshot() == before


def _gp_resolve(studio: Studio, uid: str) -> Path:
    gp = studio.load("lib/governed_path.py")
    found = gp.resolve_governed_path(uid, studio.root, home="vault/files")
    assert found is not None, f"no file carries {uid}"
    return found


def _working_copy(studio: Studio, uid: str, projection: str, *, name: str | None = None) -> Path:
    return studio.put(uid, {"type": "working-copy", "title": '"Notes"', "state": "active",
                            "derived_from": [projection]}, name=name, body="# Notes\n\nEdited by an agent.\n")


def test_item4_export_round_trips_bare_and_slug_named_working_copy(studio):
    _projection(studio, "abcd0011", source="bare")
    bare = _working_copy(studio, "abcd0012", "abcd0011")
    _projection(studio, "abcd0013", name="named-notes-abcd0013.md", source="named")
    named = _working_copy(studio, "abcd0014", "abcd0013", name="named-copy-abcd0014.md")
    for uid, path, source in (("abcd0012", bare, "bare"), ("abcd0014", named, "named")):
        result = studio.run("tropo-export.py", "--working-copy", uid, "--studio-root", str(studio.root))
        assert "not found" not in result.stderr, result.stderr
        assert result.returncode == 0, result.stdout + result.stderr
        assert (studio.root / "docs" / f"{source} v-02.md").read_text() == "# Notes\n\nEdited by an agent.\n"
        assert f"docs/{source} v-02.md" in path.read_text(), path.read_text()
    assert not {"abcd0013.md", "abcd0014.md"} & set(_files(studio))


def test_item4_export_two_files_refuse_and_write_nothing(studio):
    _projection(studio, "abcd0015", name="notes-abcd0015.md")
    first = _working_copy(studio, "abcd0016", "abcd0015", name="copy-abcd0016.md")
    studio.twin(first, "abcd0016.md")
    before = studio.snapshot()
    result = studio.run("tropo-export.py", "--working-copy", "abcd0016", "--studio-root", str(studio.root))
    assert result.returncode != 0
    assert "claim" in result.stderr and "abcd0016" in result.stderr, result.stderr
    assert studio.snapshot() == before
    assert not (studio.root / "docs" / "notes v-02.md").exists()


def test_item4_export_template_hash_update_writes_the_slug_named_template(studio):
    template = studio.put("abcd0017", {"type": "docx-template", "state": "active", "template_binary_hash": "old"},
                          name="brand-abcd0017.md")
    export = studio.load("tropo-export.py")
    fm, _body, path = export.load_entry(studio.root, "abcd0017")
    assert fm["type"] == "docx-template" and path.name == "brand-abcd0017.md"
    export._update_template_hash(studio.root, "abcd0017", "new")
    assert "template_binary_hash: new" in template.read_text()
    assert "abcd0017.md" not in _files(studio)


def _docx(studio: Studio) -> Path:
    path = studio.root / "brand.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.'
                         'openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>x</w:t></w:r>'
                         '</w:p></w:body></w:document>')
    return path


def _template(studio: Studio, uid: str, *, name: str | None = None) -> Path:
    return studio.put(uid, {"type": "docx-template", "slug": '"brand"', "state": "active", "status": "active",
                            "schema_version": 2}, name=name)


@pytest.mark.parametrize("name", [None, "brand-template-abcd0021.md"])
def test_item4_register_template_force_archives_bare_and_slug_named_predecessor(studio, name):
    predecessor = _template(studio, "abcd0021", name=name)
    studio.index([{"uid": "abcd0021", "type": "docx-template", "state": "active", "status": "active",
                   "path": f"vault/files/{name or 'abcd0021.md'}"}])
    result = studio.run("tropo-register-template.py", "--path", str(_docx(studio)), "--name", "brand", "--force",
                        "--studio-root", str(studio.root), "--template-uid", "abcd0022")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Superseded predecessor: abcd0021 (state: archived)" in result.stderr, result.stderr
    assert "state: archived" in predecessor.read_text() and "superseded_by: abcd0022" in predecessor.read_text()
    assert _rows(studio)["abcd0021"]["state"] == "archived"
    assert "abcd0021.md" not in _files(studio) or name is None


def test_item4_register_template_two_files_for_the_predecessor_refuse_and_write_nothing(studio):
    first = _template(studio, "abcd0023", name="brand-template-abcd0023.md")
    studio.twin(first, "abcd0023.md")
    before = studio.snapshot()
    result = studio.run("tropo-register-template.py", "--path", str(_docx(studio)), "--name", "brand", "--force",
                        "--studio-root", str(studio.root), "--template-uid", "abcd0024")
    assert result.returncode != 0
    assert "claim" in result.stderr and "abcd0023" in result.stderr, result.stderr
    assert studio.snapshot() == before
    assert not (studio.root / ".tropo-studio" / "templates" / "brand.docx").exists()


# ── Item 5: project folders (tropo-folder, mounted-projection trust, validate) ──────────

def _mounted(studio: Studio):
    """A real mount, adopted, with one projection renamed by hand to its readable name."""
    minted = studio.run("tropo-mint-id.py", "--kind", "studio")
    assert minted.returncode == 0, minted.stdout + minted.stderr
    (studio.root / "vault" / "00-index.jsonl").write_text("")
    (studio.root / "STUDIO.md").write_text("# disposable\n")
    cloud = studio.root.parent / "sync" / "drive" / "Marketing"
    cloud.mkdir(parents=True)
    (cloud / "plan.md").write_text("# Plan\n\nShip the thing.\n")
    (cloud / "notes.md").write_text("# Notes\n\nCall notes.\n")
    folder = studio.load("tropo-folder.py")
    record = folder.mount(studio.root, cloud, name="Marketing")
    folder.adopt(studio.root, record.mount_uid)
    plan = next(p for p in (studio.root / "vault" / "files").glob("*.md")
                if "type: external-artifact" in p.read_text() and 'source_filename: "plan.md"' in p.read_text())
    # The uid from the header: with the switch on, slice 4 writes the projection as `plan-<uid>.md` already.
    uid = studio.load("lib/governed_path.py")._frontmatter_uid(plan)
    named = plan.with_name(f"the-plan-{uid}.md")
    os.rename(plan, named)
    return folder, record, uid, named, cloud


def test_item5_reconcile_repairs_a_slug_named_projection_in_place(studio):
    folder, record, uid, named, _cloud = _mounted(studio)
    tampered = named.read_text().replace('title: "plan.md"', 'title: "tampered"')
    assert tampered != named.read_text(), "the tamper did not land"
    named.write_text(tampered)
    report = folder.reconcile(studio.root, record.mount_uid)
    assert not (studio.root / "vault" / "files" / f"{uid}.md").exists(), "a second file was written beside it"
    assert 'title: "plan.md"' in named.read_text() and "tampered" not in named.read_text()
    assert [item["uid"] for item in report.mounts[0]["projections_tampered"]] == [uid], report
    # Slice 4: the folder mirror's Members link to the renamed projection is rewritten to its name; a link left
    # behind by a rename is expected drift, neither a tamper nor excused as the older scalar reading.
    assert report.mounts[0]["projections_legacy_reading_repaired"] == [], report
    mirror = next(path for path in (studio.root / "vault" / "files").glob("*.md")
                  if "## Members" in path.read_text() and named.name in path.read_text())
    assert f"]({named.name})" in mirror.read_text()
    registry = json.loads((studio.root / ".tropo-studio" / "folder-mounts.json").read_text())
    hashes = registry["mounts"][record.mount_uid]["projection_hashes"]
    assert uid in hashes and not any(key.startswith("the-plan-") for key in hashes), hashes


def test_item5_a_new_projection_is_named_by_the_switch(studio):
    """Slice 2 read only, and a new projection was `<uid>.md`. Slice 4: it is named by the switch, `<uid>.md` with
    it off (as before) and `<source-stem>-<uid>.md` with it on."""
    _folder, _record, _uid, named, _cloud = _mounted(studio)
    gp = studio.load("lib/governed_path.py")
    on = gp.readable_minting_enabled(studio.root)
    others = [path for path in (studio.root / "vault" / "files").glob("*.md")
              if path != named and "type: external-artifact" in path.read_text()]
    assert others, "the mount wrote no second projection"
    for path in others:
        uid = gp._frontmatter_uid(path)
        assert path.name == (f"notes-{uid}.md" if on else f"{uid}.md"), path.name


def test_item5_a_missing_projection_is_recreated_under_the_name_it_had(studio):
    """The branch where the resolver finds nothing: repair writes the name the sidecar says the projection has (the
    name it was written under: `<uid>.md` with the switch off, its readable name with it on; slice 4), never a name
    of the reader's choosing."""
    folder, record, _uid, named, _cloud = _mounted(studio)
    files = studio.root / "vault" / "files"
    victim = next(path for path in files.glob("*.md") if path != named and "type: external-artifact" in path.read_text())
    before = _files(studio)
    victim.unlink()
    report = folder.reconcile(studio.root, record.mount_uid)
    assert report.mounts[0]["projections_created"] >= 1, report
    assert victim.is_file(), "the missing projection was not recreated under the name it had"
    assert _files(studio) == before, "repair wrote a file under another name"


def test_item5_unmount_recycles_a_slug_named_projection(studio):
    folder, record, uid, named, cloud = _mounted(studio)
    result = folder.unmount(studio.root, record.mount_uid)
    assert uid in result["recycled"], result
    assert not named.exists()
    assert (cloud / "plan.md").is_file()


def test_item5_an_unmount_interrupted_mid_move_puts_a_slug_named_projection_back(studio):
    folder, record, uid, named, _cloud = _mounted(studio)
    recycle_dir = studio.root / "recycle" / "agent-deletions" / "2026-12-17"
    destination = recycle_dir / named.name
    folder._write_unmount_move_intent(studio.root, record.mount_uid, [(named, destination)], recycle_dir,
                                      recycle_dir_existed=False)
    recycle_dir.mkdir(parents=True)
    os.replace(named, destination)
    folder._recover_unmount_move_intent(studio.root)
    assert named.is_file() and not destination.exists()


def test_item5_a_mount_gone_unavailable_rewrites_its_slug_named_projection_in_place(studio):
    folder, record, uid, named, cloud = _mounted(studio)
    away = studio.root.parent / "offline-device" / "Marketing"  # outside every place reconcile looks
    away.parent.mkdir(parents=True)
    cloud.rename(away)
    assert folder.reconcile(studio.root, record.mount_uid).lost == 1
    assert not (studio.root / "vault" / "files" / f"{uid}.md").exists(), "a second file was written beside it"
    assert "availability: unavailable" in named.read_text(), named.read_text()
    registry = json.loads((studio.root / ".tropo-studio" / "folder-mounts.json").read_text())
    hashes = registry["mounts"][record.mount_uid]["projection_hashes"]
    assert uid in hashes and not any(key.startswith("the-plan-") for key in hashes), hashes


def test_item5_two_files_for_one_projection_refuse_reconcile_and_unmount(studio):
    folder, record, uid, named, _cloud = _mounted(studio)
    studio.twin(named, f"{uid}.md")
    before = studio.snapshot()
    for act in (lambda: folder.reconcile(studio.root, record.mount_uid),
                lambda: folder.unmount(studio.root, record.mount_uid)):
        with pytest.raises(folder.FolderMountError, match="claim"):
            act()
        assert studio.snapshot() == before
    assert record.mount_uid in json.loads((studio.root / ".tropo-studio" / "folder-mounts.json").read_text())["mounts"]


def test_item5_adopt_gate_finds_an_indexed_slug_named_identity_and_refuses_an_unindexed_one(studio):
    folder = studio.load("tropo-folder.py")
    identity = studio.put("abcd0031", {"type": "project", "title": '"Mount"'}, name="mount-abcd0031.md")
    studio.index([{"uid": "abcd0031", "type": "project", "path": "vault/files/mount-abcd0031.md"}])
    before = studio.snapshot()
    folder.require_mount_identity(studio.root, "abcd0031", "Mount", "tester")
    assert studio.snapshot() == before
    studio.index([])
    with pytest.raises(folder.FolderMountError, match="second file"):
        folder.require_mount_identity(studio.root, "abcd0031", "Mount", "tester")
    assert studio.snapshot() == before and identity.is_file()


def test_item5_trust_accepts_the_projection_path_under_either_name(studio):
    trust = studio.load("lib/mounted_projection_trust.py")
    names = trust.projection_path_names_uid
    assert names("vault/files/abcd0041.md", "abcd0041")
    assert names("vault/files/the-plan-abcd0041.md", "abcd0041")
    assert names("vault/files/abcd-12345678.md", "abcd-12345678")
    assert not names("vault/files/abcd0042.md", "abcd0041")
    assert not names("vault/files/-abcd0041.md", "abcd0041")
    assert not names("vault/files/xabcd0041.md", "abcd0041")
    assert not names("vault/files/sub/abcd0041.md", "abcd0041")
    assert not names("vault/agents/abcd0041.md", "abcd0041")
    record = {"uid": "abcd0041", "type": "external-artifact", "path": "vault/files/the-plan-abcd0041.md"}
    decision = trust.verify_available_projection_binding(
        record, mount_uid="abcd0040", mount=None, mount_root=studio.root, sidecars={}, sidecars_by_path={})
    assert decision["reason"] == "mount-unregistered", decision  # past the path check, to the next one


def test_item5_validate_reads_the_projection_the_row_names(studio):
    validate = studio.load("tropo-validate.py")
    fields = {"type": "external-artifact", "mount_uid": "abcd0050", "projection_authority": "derived-only",
              "availability": "unavailable"}
    for name in (None, "the-deck-abcd0051.md"):
        path = studio.put("abcd0051", fields, name=name)
        record = dict(fields, uid="abcd0051", path=f"vault/files/{path.name}")
        assert validate._projection_relpath(record) == f"vault/files/{path.name}"
        assert validate._template_projection_file_matches(studio.root, record) is True
        path.unlink()
    assert validate._projection_relpath({"uid": "abcd0051", "path": "vault/files/abcd0052.md"}) \
        == "vault/files/abcd0051.md"


# ── Item 8: a mint's activation provenance (tropo-mint-id --activation-uid) ─────────────

def _provenance(studio: Studio, uid: str, *, name: str | None = None) -> Path:
    registry = studio.root / ".tropo-studio" / "registries" / "agent-registry.yaml"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text("agents:\n  zed:\n    type: agent\n    name: zed\n    generation-prefix: Z\n")
    path = studio.put(uid, {"type": "activation", "agent": "zed", "generation": "Z1", "status": "active"}, name=name)
    studio.index([{"uid": uid, "type": "activation", "agent": "zed", "generation": "Z1", "status": "active",
                   "path": f"vault/files/{path.name}"}])
    return path


@pytest.mark.parametrize("name", [None, "zed-z1-activation-abcd0061.md"])
def test_item8_activation_provenance_reads_bare_and_slug_named_activation(studio, name):
    _provenance(studio, "abcd0061", name=name)
    mint = studio.load("tropo-mint-id.py")
    assert mint._resolve_activation_provenance(studio.root, "zed-Z1", "abcd0061") == "abcd0061"


def test_item8_two_files_for_the_activation_refuse_by_name(studio):
    path = _provenance(studio, "abcd0062", name="zed-z1-activation-abcd0062.md")
    studio.twin(path, "abcd0062.md")
    mint = studio.load("tropo-mint-id.py")
    with pytest.raises(ValueError, match="claim"):
        mint._resolve_activation_provenance(studio.root, "zed-Z1", "abcd0062")


# ── Shape B: readers that trust an index path, on a stale index ─────────────────────────

def _stale(studio: Studio, uid: str, fields: dict, slug: str) -> Path:
    """A record renamed to its readable name after the index was built: the row names the bare file."""
    path = studio.put(uid, fields, name=f"{slug}-{uid}.md")
    studio.index([dict({k: v for k, v in fields.items() if isinstance(v, str)}, uid=uid,
                       path=f"vault/files/{uid}.md")])
    return path


def test_shape_b_vault_search_prints_the_file_as_it_is_named_today(studio):
    named = _stale(studio, "abcd0071", {"type": "note", "title": "Garden ledger"}, "garden-ledger")
    (studio.root / "vault" / "00-archive-index.jsonl").write_text("")
    result = studio.run("tropo-vault-search.py", "garden", "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    rows = json.loads(result.stdout)
    assert [Path(row["path"]).resolve() for row in rows] == [named.resolve()], rows
    search = studio.load("tropo-vault-search.py")
    assert search._real_record_path("abcd0071").resolve() == named.resolve()


def test_shape_b_vault_search_two_files_say_so_and_go_on(studio):
    named = _stale(studio, "abcd0072", {"type": "note", "title": "Garden twin"}, "garden-twin")
    studio.twin(named, "old-garden-abcd0072.md")  # not the bare name, so the row's path stays gone
    (studio.root / "vault" / "00-archive-index.jsonl").write_text("")
    result = studio.run("tropo-vault-search.py", "garden", "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "claim" in result.stderr, result.stderr
    assert json.loads(result.stdout)[0]["path"].endswith("vault/files/abcd0072.md")


def test_shape_b_vault_search_a_row_whose_file_is_gone_everywhere_prints_its_path_as_before(studio):
    studio.index([{"uid": "abcd0075", "type": "note", "title": "Vanished garden", "state": "active",
                   "status": "active", "path": "vault/files/abcd0075.md"}])
    (studio.root / "vault" / "00-archive-index.jsonl").write_text("")
    result = studio.run("tropo-vault-search.py", "vanished", "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    rows = json.loads(result.stdout)
    assert rows and rows[0]["path"].endswith("vault/files/abcd0075.md"), rows


def test_shape_b_smoke_reads_the_renamed_activation(studio):
    named = _stale(studio, "abcd0073", {"type": "activation", "agent": "zed", "status": "active"}, "zed-run")
    smoke = studio.load("tropo-smoke.py")
    path, problem = smoke._record_on_disk(studio.root, "abcd0073", studio.root / "vault/files/abcd0073.md")
    assert (path.resolve(), problem) == (named.resolve(), None)
    assert smoke._pick_index_target(studio.root, list(_rows(studio).values())) == "abcd0073"
    studio.twin(named, "zed-old-abcd0073.md")
    path, problem = smoke._record_on_disk(studio.root, "abcd0073", studio.root / "vault/files/abcd0073.md")
    assert "claim" in problem and path == studio.root / "vault/files/abcd0073.md"
    assert smoke._pick_index_target(studio.root, list(_rows(studio).values())) is None


def test_shape_b_smoke_boot_probe_reads_a_renamed_activation_and_names_two_files(studio):
    named = _stale(studio, "abcd0083", {"type": "activation", "agent": "zed", "status": "active",
                                        "generation": "Z1"}, "zed-run")
    smoke = studio.load("tropo-smoke.py")
    result = smoke.probe_boot(studio.root)
    assert "abcd0083" not in result.detail or "missing" not in result.detail, result.detail
    studio.twin(named, "zed-old-abcd0083.md")
    result = smoke.probe_boot(studio.root)
    assert "is indexed `active` but its governed file" not in result.detail, result.detail
    assert "claim" in json.dumps(result.evidence), (result.detail, result.evidence)


def test_shape_b_publish_loads_a_renamed_pipeline_definition(studio):
    fields = {"type": "publish-pipeline", "target": "docx", "source": "vault", "selection_rules": "all"}
    named = _stale(studio, "abcd0074", fields, "the-publish")
    result = studio.run("2e642578.py", "abcd0074", "--dry-run")
    assert "not found in vault index" not in result.stderr, result.stderr
    publish = studio.load("2e642578.py")
    assert publish.load_pipeline_def("abcd0074")["target"] == "docx"
    studio.twin(named, "old-publish-abcd0074.md")
    result = studio.run("2e642578.py", "abcd0074", "--dry-run")
    assert result.returncode == 4 and "claim" in result.stderr, result.stderr


def test_shape_b_pruning_fallback_finds_the_renamed_record(studio):
    named = studio.put("abcd0075", {"type": "note"}, name="pruned-abcd0075.md")
    pruning = studio.load("lib/pruning_contract.py")
    candidates = pruning._direct_uid_candidates("abcd0075", studio.root)
    assert candidates[:4] == [studio.root / "vault/files/abcd0075.md", studio.root / "vault/agents/abcd0075.md",
                              studio.root / "vault/capsules/abcd0075.md", studio.root / "agents/abcd0075.md"]
    assert named in candidates
    studio.twin(named, "abcd0075.md")
    assert len(pruning._direct_uid_candidates("abcd0075", studio.root)) == 4


def test_shape_b_orient_cites_the_file_as_it_is_named_today(studio, capsys):
    named = _stale(studio, "abcd0076", {"type": "note", "title": "Orient me"}, "orient-me")
    orient = studio.load("tropo-orient.py")
    records = _rows(studio)
    assert orient._named({"uid": "abcd0076"}, records)["where"] == f"vault/files/{named.name}"
    assert orient._named({"uid": "abcd0099"}, {})["where"] == ""
    studio.twin(named, "orient-old-abcd0076.md")
    assert orient._named({"uid": "abcd0076"}, records)["where"] == "vault/files/abcd0076.md"
    assert "claim" in capsys.readouterr().err


def test_shape_b_ship_extract_follows_a_renamed_source_never_the_wrapper(studio):
    sys.path.insert(0, str(studio.root / ".tropo" / "scripts"))
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "slice2_source_mode_dispatch", studio.root / ".tropo/scripts/lib/ship_extract/source_mode_dispatch.py")
        dispatch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dispatch)
    finally:
        sys.path.remove(str(studio.root / ".tropo" / "scripts"))
    article = studio.put("abcd0077", {"type": "article"}, name="the-article-abcd0077.md")
    studio.put("abcd0078", {"type": "ship-artifact"})  # the wrapper, whose path names the article
    root = str(studio.root)
    found = dispatch.resolve_source_path({"uid": "abcd0078", "path": "vault/files/abcd0077.md"}, root)
    assert Path(found).resolve() == article.resolve()
    assert Path(dispatch.resolve_source_path({"uid": "abcd0077"}, root)).resolve() == article.resolve()
    gone = dispatch.resolve_source_path({"uid": "abcd0078", "path": "vault/files/abcd0079.md"}, root)
    assert gone == os.path.join(root, "vault/files/abcd0079.md")  # never the wrapper's own file
    studio.twin(article, "abcd0077.md")
    assert dispatch.resolve_source_path({"uid": "abcd0077"}, root) == os.path.join(root, "vault/files/abcd0077.md")


def test_shape_b_validate_union_resolves_a_renamed_record_and_names_two_files(studio):
    named = _stale(studio, "abcd0080", {"type": "note", "title": "Stale"}, "stale")
    validate = studio.load("tropo-validate.py")
    record = {"uid": "abcd0080", "path": "vault/files/abcd0080.md"}
    assert validate._resolve_index_record_path(studio.root, record).resolve() == named.resolve()
    hand = studio.root / "vault" / "files" / "abcd0081.md"
    hand.write_text("---\ntype: note\n---\n\nNo uid line.\n")
    assert validate._resolve_index_record_path(studio.root, {"uid": "abcd0081"}) == hand
    studio.twin(named, "stale-old-abcd0080.md")
    with pytest.raises(validate.governed_path.AmbiguousGovernedPath):
        validate._resolve_index_record_path(studio.root, record)


# ── K3 (Metis's gate): the header's uid beats the file name ─────────────────────────────

def test_k3_uid_of_record_takes_the_header_over_a_conflicting_stem(studio):
    gp = studio.load("lib/governed_path.py")
    assert gp.uid_of_record("vault/files/aaaa0001.md", "bbbb0002") == "bbbb0002"
    assert gp.uid_of_record("vault/files/garden-aaaa0001.md", "bbbb0002") == "bbbb0002"
    assert gp.uid_of_record("vault/files/abcd-12345678.md", "abcd-12345678") == "abcd-12345678"
    assert gp.uid_of_record("vault/files/garden-aaaa0001.md") == "aaaa0001"


def test_k3_retire_sees_a_live_record_whose_name_says_the_retiring_uid(studio):
    studio.put("ffff0001", {"type": "activation", "agent": "zed", "status": "active"}, name="zed-run-ffff0001.md")
    studio.put("ffff0009", {"type": "activation", "agent": "zed", "status": "active"}, name="ffff0001.md")
    retire = studio.load("tropo-retire.py")
    assert retire.other_live_activation_exists(studio.root, "ffff0001", "zed") == "ffff0009"
    (studio.root / "vault" / "files" / "ffff0001.md").unlink()
    assert retire.other_live_activation_exists(studio.root, "ffff0001", "zed") is None
    # A team-segment record anchors 12345678 by name and is another record by its header.
    studio.put("abcd-12345678", {"type": "activation", "agent": "zed", "status": "active"})
    assert retire.other_live_activation_exists(studio.root, "12345678", "zed") == "abcd-12345678"


def test_k3_retire_knows_itself_by_its_parsed_header_when_the_quick_read_cannot_say(studio):
    path = studio.root / "vault" / "files" / "zed-run-ffff0021.md"
    path.write_text("---\nuid: ffff0021  # the run\ntype: activation\nagent: zed\nstatus: active\n---\n\nBody.\n")
    retire = studio.load("tropo-retire.py")
    assert retire.other_live_activation_exists(studio.root, "ffff0021", "zed") is None


def test_k3_activation_scan_and_compact_card_take_the_header(studio):
    studio.put("ffff0012", {"type": "activation", "agent": "zed", "status": "active"}, name="ffff0011.md")
    entry = studio.root / "vault" / "agents" / "aaaa0011.md"
    entry.write_text("---\nuid: aaaa0012\ntype: agent\n---\n\nBody.\n")
    tool = studio.load("40b2f455.py")
    tool.VAULT_FILES = studio.root / "vault" / "files"
    assert [uid for uid, _fm in tool.scan_activations()] == ["ffff0012"]
    gp = studio.load("lib/governed_path.py")
    assert gp.uid_of_record(entry, "aaaa0012") == "aaaa0012"


def test_k3_register_template_takes_the_header_uid_when_the_name_carries_it_else_the_stem(studio):
    tool = studio.load("tropo-register-template.py")
    slug_named = studio.put("cccc0002", {"type": "docx-template", "slug": '"brand"', "state": "active"},
                            name="brand-template-cccc0002.md")
    assert tool._uid_in_head(slug_named, slug_named.read_text()) == "cccc0002"
    bare = studio.put("cccc0005", {"type": "docx-template", "slug": '"brand"', "state": "active"})
    assert tool._uid_in_head(bare, bare.read_text()) == "cccc0005"
    # The name says one uid and the header another (a copied entry nobody re-uid'd): the stem, as before.
    # This tool archived the file it had found by that name, and a header read here sent it to another file.
    odd = studio.put("cccc0002", {"type": "docx-template", "slug": '"brand"', "state": "active"}, name="cccc0001.md")
    assert tool._uid_in_head(odd, odd.read_text()) == "cccc0001"
    hand = studio.root / "vault" / "files" / "brand-cccc0003.md"
    hand.write_text("---\ntype: docx-template\nslug: brand\nstate: active\n---\n")
    assert tool._uid_in_head(hand, hand.read_text()) == "brand-cccc0003"  # no header uid: the stem, as before


def _letterhead(studio: Studio, uid: str) -> Path:
    return studio.put(uid, {"type": "docx-template", "slug": '"letterhead"', "state": "active", "status": "active",
                            "schema_version": 2})


def test_item4_register_template_force_archives_the_file_it_found_when_its_header_uid_is_another_templates(studio):
    """Independent read F1: a template copied without re-uid'ing it. Archived by name, as before; never the other one."""
    found = studio.put("cccc0002", {"type": "docx-template", "slug": '"brand"', "state": "active", "status": "active",
                                    "schema_version": 2}, name="cccc0001.md")
    other = _letterhead(studio, "cccc0002")
    result = studio.run("tropo-register-template.py", "--path", str(_docx(studio)), "--name", "brand", "--force",
                        "--studio-root", str(studio.root), "--template-uid", "cccc0009")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "state: archived" in found.read_text() and "superseded_by: cccc0009" in found.read_text()
    assert "state: active" in other.read_text() and "archived" not in other.read_text(), other.read_text()


def test_item4_register_template_force_archives_the_file_it_found_when_no_file_carries_its_header_uid(studio):
    found = studio.put("cccc0002", {"type": "docx-template", "slug": '"brand"', "state": "active", "status": "active",
                                    "schema_version": 2}, name="cccc0001.md")
    result = studio.run("tropo-register-template.py", "--path", str(_docx(studio)), "--name", "brand", "--force",
                        "--studio-root", str(studio.root), "--template-uid", "cccc0009")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "state: archived" in found.read_text() and "superseded_by: cccc0009" in found.read_text(), found.read_text()


def test_k3_folder_takes_the_header_and_the_name_must_carry_it(studio):
    folder = studio.load("tropo-folder.py")
    files = studio.root / "vault" / "files"
    front = {"uid": "abcd0092", "mount_uid": "abcd0090", "projection_authority": "derived-only"}
    assert folder._is_verified_mount_projection(files / "the-plan-abcd0092.md", front, "abcd0090", {}) is True
    assert folder._is_verified_mount_projection(files / "abcd0092.md", front, "abcd0090", {}) is True
    # The stem is one valid uid, the header says another: not this projection under either reading.
    assert folder._is_verified_mount_projection(files / "abcd0091.md", front, "abcd0090", {}) is False
    # A name that merely ends in the uid is not a name that carries it: an 8-character uid is no
    # tail of a 12-character one, and `<slug><uid>` with no dash is no readable name.
    assert folder._names_uid(files / "ffffabcd0092.md", "abcd0092") is False
    assert folder._names_uid(files / "the-planabcd0092.md", "abcd0092") is False
    assert folder._names_uid(files / "-abcd0092.md", "abcd0092") is False
    assert folder._names_uid(files / "ffff-abcd0092.md", "abcd0092") is True
    raw = b"---\nuid: abcd0092\n---\n\nBody.\n"
    assert folder._staged_uid(files / "abcd0091.md", raw) == "abcd0092"
    assert folder._staged_uid(files / "the-plan-abcd0092.md", b"no header\n") == "abcd0092"
