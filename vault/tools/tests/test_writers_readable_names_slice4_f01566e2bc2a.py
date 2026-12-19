"""Item 7, slice 4 (task f01566e2bc2a, Argus 4213): the writers of the titled records people browse follow the switch.

The records are the import pair's projections and folder mirrors, written by the project route (`tropo-project.py
continue` and `bring --named`), the import walker (`create-sidecar`, `reconcile`), the batch importer
(`tropo-import-batch.py apply`) and the folder-mount route (`tropo-folder.py mount/adopt/reconcile`), and the working
copy `tropo-extract.py` writes. A NEW record takes `governed_path.mint_basename(uid, <slug source>, studio)`: with the
readable-filenames switch on `<slug>-<uid>.md`, off `<uid>.md`. An existing record is always updated in the file
that carries its uid, whatever the switch says now; nothing is renamed.

Every route runs through its real command line in a disposable Studio, under four switch sequences (first run,
second run): off/off, off/on, on/off and on/on. A Studio whose switch changed between runs must not end with two
files claiming one uid. After each route, every stored claim is read back and the file it names is opened: the
sidecar's `Vault projection at`, the index row's `path`, the folder mirror's Members links, the folder registry's
projection hashes and the project board's links.

Slug sources: a projection's source file name without its extension ("Plant Sale Plan.md" gives
`plant-sale-plan-<uid>.md`); a folder mirror's folder record title, which is the folder's name; a working copy's
title (the document's Title paragraph, else the file stem).
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import governed_path  # noqa: E402
from tests.test_import_manifest_f0150d693472 import genesis_studio, run_batch  # noqa: E402

FLAG = ".tropo-studio/readable-filenames.json"
SEQUENCES = [(False, False), (False, True), (True, False), (True, True)]
IDS = ["off-off", "off-on", "on-off", "on-on"]
UID = re.compile(r"^(?:[0-9a-f]{8}|[0-9a-f]{12})$")


# ── helpers ─────────────────────────────────────────────────────────────────────────────

def set_flag(root: Path, on: bool) -> None:
    flag = Path(root) / FLAG
    if on:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.write_text(json.dumps({"schema_version": 1, "enabled": True}))
    elif flag.exists():
        flag.unlink()


def expected(uid: str, title: str, on: bool) -> str:
    return governed_path.governed_filename(uid, title) if on else f"{uid}.md"


def claimants(root: Path, uid: str) -> list:
    """Every file in vault/files whose name carries `uid` and whose header declares it."""
    found = []
    for path in sorted((Path(root) / "vault" / "files").glob("*.md")):
        if path.name == f"{uid}.md" or (path.name.endswith(f"-{uid}.md") and len(path.name) > len(uid) + 4):
            if _header_uid(path) == uid:
                found.append(path.name)
    return found


def _header_uid(path: Path):
    try:
        return governed_path._frontmatter_uid(Path(path))
    except governed_path.FrontmatterTooLong:
        return None


def uid_of(path: Path) -> str:
    uid = _header_uid(path)
    assert uid, f"{path} declares no uid"
    return uid


def sidecar_of(source: Path) -> Path:
    return source.parent / ".tropo-studio" / (source.name + ".tropo.md")


def marker_of(folder: Path) -> Path:
    return folder / ".tropo-studio" / ".tropo-folder.md"


def assert_claims_open(root: Path, *, scan=()) -> int:
    """Every stored claim names the file actually written, and that file declares the claimed uid.

    - each uid in vault/files has exactly one file;
    - each sidecar's `Vault projection at` (under the Studio, and under each folder in `scan`);
    - each index row's `path`;
    - each folder mirror's Members links;
    - each folder-mount registry's projection hashes (the hash of the file carrying the uid);
    - each project board's links into vault/files.
    Returns the number of claims checked, so a caller can tell the check saw something."""
    root = Path(root)
    files = root / "vault" / "files"
    checked = 0
    seen: dict = {}
    for path in files.glob("*.md"):
        uid = _header_uid(path)
        if uid and (path.name == f"{uid}.md" or path.name.endswith(f"-{uid}.md")):
            seen.setdefault(uid, []).append(path.name)
    doubles = {uid: names for uid, names in seen.items() if len(names) > 1}
    assert not doubles, f"more than one file claims a uid: {doubles}"

    def opens(relpath: str, uid: str, what: str):
        nonlocal checked
        target = root / relpath
        assert target.is_file(), f"{what} names {relpath}, which does not exist"
        assert _header_uid(target) == uid, f"{what} names {relpath}, which declares {_header_uid(target)}, not {uid}"
        checked += 1

    for home in (root, *scan):
        for sidecar in Path(home).rglob("*.tropo.md"):
            if sidecar.name == ".tropo-folder.md" or "vault" in sidecar.relative_to(home).parts[:1]:
                continue
            match = re.search(r"Vault projection at `([^`]+)`", sidecar.read_text(encoding="utf-8"))
            if match:
                opens(match.group(1), uid_of(sidecar), f"sidecar {sidecar}")
    for surface in ("00-index.jsonl", "00-archive-index.jsonl"):
        index = root / "vault" / surface
        if not index.is_file():
            continue
        for line in index.read_text(encoding="utf-8").splitlines():
            row = json.loads(line) if line.strip() else {}
            if row.get("uid") in seen and seen[row["uid"]][0] != f"{row['uid']}.md":
                # A slug-named file: its row must SAY where it is (a row with no `path` is read as `<uid>.md`, which
                # is not there: the independent read's F2). A bare file's row may omit it, as it always could.
                assert row.get("path") == f"vault/files/{seen[row['uid']][0]}", \
                    f"index row {row['uid']} has path {row.get('path')!r}, but the file is {seen[row['uid']][0]}"
            if row.get("path") and str(row["path"]).startswith("vault/files/") and row.get("uid") in seen:
                opens(row["path"], row["uid"], f"index row {row['uid']}")
    for path in files.glob("*.md"):
        text = path.read_text(encoding="utf-8")
        if "## Members" not in text:
            continue
        for uid, target in re.findall(r"^\| \[([^\]]+)\]\(([^)]+)\) \|", text, flags=re.MULTILINE):
            opens(f"vault/files/{target}", uid, f"the Members table of {path.name}")
    registry = root / ".tropo-studio" / "folder-mounts.json"
    if registry.is_file():
        for mount in json.loads(registry.read_text())["mounts"].values():
            for uid, digest in (mount.get("projection_hashes") or {}).items():
                assert UID.match(uid), f"a projection hash is keyed {uid!r}, not by uid"
                held = claimants(root, uid)
                assert len(held) == 1, (uid, held)
                assert hashlib.sha256((files / held[0]).read_bytes()).hexdigest() == digest, uid
                checked += 1
    for board in root.glob("projects/*/*-board.md"):
        for target in re.findall(r"\]\(([^)]*vault/files/[^)]+\.md)\)", board.read_text(encoding="utf-8")):
            path = (board.parent / unquote(target)).resolve()
            assert path.is_file(), f"the board {board.name} links {target}, which does not exist"
            checked += 1
    return checked


@contextlib.contextmanager
def _telemetry():
    with tempfile.TemporaryDirectory(prefix="slice4-telemetry-") as telemetry:
        yield telemetry


def run_tool(root: Path, tool: str, *args, timeout=300) -> subprocess.CompletedProcess:
    with _telemetry() as telemetry:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test", "PYTHONDONTWRITEBYTECODE": "1"})
        return subprocess.run([sys.executable, "-B", str(TOOLS / tool), *[str(a) for a in args]], cwd=str(root),
                              env=env, capture_output=True, text=True, timeout=timeout)


def walker(root: Path, *args) -> subprocess.CompletedProcess:
    return run_tool(root, "tropo-import-walker.py", "--studio-root", root, *args)


def ok(result: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    return result


def snapshot(*homes: Path) -> dict:
    out = {}
    for home in homes:
        for path in sorted(Path(home).rglob("*")):
            if path.is_file() and "locks" not in path.parts and "telemetry" not in path.parts:
                out[str(path)] = path.read_bytes()
    return out


# ── The import walker: create-sidecar and reconcile ────────────────────────────────────────

@pytest.mark.parametrize("first,second", SEQUENCES, ids=IDS)
def test_walker_names_a_new_pair_by_the_switch_and_updates_it_in_place(tmp_path, first, second):
    root = genesis_studio(tmp_path / "studio")
    folder = root / "projects" / "Garden Club"
    folder.mkdir(parents=True)
    plan = folder / "Plant Sale Plan.md"
    plan.write_text("# Plant sale\n\nSaturday.\n")
    set_flag(root, first)
    created = ok(walker(root, "create-sidecar", "--source", plan, "--executive", "talos"))
    uid, folder_uid = uid_of(sidecar_of(plan)), uid_of(marker_of(folder))
    assert claimants(root, uid) == [expected(uid, "Plant Sale Plan", first)]
    assert claimants(root, folder_uid) == [expected(folder_uid, "Garden Club", first)]
    assert f"vault/files/{expected(uid, 'Plant Sale Plan', first)}" in created.stderr, created.stderr
    assert f"vault/files/{expected(folder_uid, 'Garden Club', first)}" in created.stderr, created.stderr
    assert assert_claims_open(root) >= 2

    set_flag(root, second)
    vendors = folder / "Vendor List.md"
    vendors.write_text("# Vendors\n\nBread, honey.\n")
    ok(walker(root, "create-sidecar", "--source", vendors, "--executive", "talos"))
    vendor_uid = uid_of(sidecar_of(vendors))
    assert claimants(root, vendor_uid) == [expected(vendor_uid, "Vendor List", second)]
    mirror = root / "vault" / "files" / expected(folder_uid, "Garden Club", first)
    assert claimants(root, folder_uid) == [mirror.name], "the folder mirror was not updated in place"
    assert f"]({expected(vendor_uid, 'Vendor List', second)})" in mirror.read_text()

    plan.write_text("# Plant sale\n\nSaturday and Sunday.\n")
    before = (root / "vault" / "files" / expected(uid, "Plant Sale Plan", first)).read_text()
    ok(walker(root, "reconcile", "--apply", "--scope", "folder:projects/Garden Club", "--executive", "talos"))
    assert claimants(root, uid) == [expected(uid, "Plant Sale Plan", first)], "a refresh wrote a second file"
    assert (root / "vault" / "files" / expected(uid, "Plant Sale Plan", first)).read_text() != before
    assert assert_claims_open(root) >= 4


def test_walker_two_files_for_one_projection_refuse_and_write_neither(tmp_path):
    root = genesis_studio(tmp_path / "studio")
    folder = root / "projects" / "Garden Club"
    folder.mkdir(parents=True)
    plan = folder / "Plant Sale Plan.md"
    plan.write_text("# Plant sale\n\nSaturday.\n")
    set_flag(root, True)
    ok(walker(root, "create-sidecar", "--source", plan, "--executive", "talos"))
    uid = uid_of(sidecar_of(plan))
    named = root / "vault" / "files" / expected(uid, "Plant Sale Plan", True)
    shutil.copyfile(named, root / "vault" / "files" / f"{uid}.md")
    plan.write_text("# Plant sale\n\nChanged.\n")
    before = snapshot(root / "vault" / "files", folder / ".tropo-studio")
    result = walker(root, "reconcile", "--apply", "--scope", "folder:projects/Garden Club", "--executive", "talos")
    assert "claim" in (result.stdout + result.stderr) and uid in (result.stdout + result.stderr), \
        result.stdout + result.stderr
    assert snapshot(root / "vault" / "files", folder / ".tropo-studio") == before


def test_pair_writer_refuses_two_claimants_for_an_entry_and_a_mirror_and_writes_nothing(tmp_path):
    """The one choke point, in process: write_pair and write_folder resolve before they stage anything."""
    from tests.test_import_manifest_f0150d693472 import load_walker
    walker_module = load_walker()
    import_pair = sys.modules["lib.import_pair"]
    root = tmp_path / "studio"
    (root / "vault" / "files").mkdir(parents=True)
    set_flag(root, True)
    for uid, name in (("abcd00000001", "plan-abcd00000001.md"), ("abcd00000002", "docs-abcd00000002.md")):
        (root / "vault" / "files" / name).write_text(f"---\nuid: {uid}\n---\n")
        (root / "vault" / "files" / f"{uid}.md").write_text(f"---\nuid: {uid}\n---\n")
    source = root / "docs" / "plan.md"
    source.parent.mkdir()
    source.write_text("plan\n")
    before = snapshot(root)
    meta = import_pair.pair_metadata(
        uid="abcd00000001", title="plan.md", owner="talos", source_hash="x", hash_function="sha256",
        parent="abcd00000002", source_filename="plan.md", source_size_bytes=5, source_mtime="2026-12-17T00:00:00Z",
        sidecar_source_path="../plan.md", source_path="docs/plan.md", original_path="docs/plan.md",
        sidecar_ref="docs/.tropo-studio/plan.md.tropo.md", created="2026-12-17", created_by="t", modified="2026-12-17",
        modified_by="t")
    helpers = walker_module._pair_render_helpers()
    with pytest.raises(governed_path.AmbiguousGovernedPath, match="abcd00000001"):
        import_pair.write_pair(root, sidecar_of(source), meta, helpers)
    folder = import_pair.folder_metadata(
        uid="abcd00000002", title="docs", owner="talos", parent="abcd00000003", source_folder_name="docs",
        original_path="docs", marker_ref="docs/.tropo-studio/.tropo-folder.md", created="2026-12-17", created_by="t",
        modified="2026-12-17", modified_by="t")
    with pytest.raises(governed_path.AmbiguousGovernedPath, match="abcd00000002"):
        import_pair.write_folder(root, source.parent, folder, helpers, members_section="\n## Members\n")
    assert snapshot(root) == before


def test_entry_path_keeps_its_reader_answer_and_takes_a_title_for_a_writer(tmp_path):
    from tests.test_import_manifest_f0150d693472 import load_walker
    load_walker()
    import_pair = sys.modules["lib.import_pair"]
    root = tmp_path / "studio"
    (root / "vault" / "files").mkdir(parents=True)
    assert import_pair.entry_path(root, "abcd00000009") == root / "vault/files/abcd00000009.md"
    assert import_pair.entry_path(root, "abcd00000009", title="Plant Sale Plan") == root / "vault/files/abcd00000009.md"
    set_flag(root, True)
    assert import_pair.entry_path(root, "abcd00000009") == root / "vault/files/abcd00000009.md"
    assert import_pair.entry_path(root, "abcd00000009", title="Plant Sale Plan") \
        == root / "vault/files/plant-sale-plan-abcd00000009.md"
    (root / "vault/files/abcd00000009.md").write_text("---\nuid: abcd00000009\n---\n")
    assert import_pair.entry_path(root, "abcd00000009", title="Plant Sale Plan") == root / "vault/files/abcd00000009.md"
    assert import_pair.source_slug_title("Plant Sale Plan.md") == "Plant Sale Plan"
    assert import_pair.source_slug_title("archive.tar.gz") == "archive.tar"
    assert import_pair.source_slug_title(".env") == ".env"
    assert import_pair.source_slug_title(None) is None


@pytest.mark.parametrize("first,second", SEQUENCES, ids=IDS)
def test_a_copy_finished_after_a_crash_writes_its_record_where_its_sidecar_says(tmp_path, first, second):
    """pair_move.finish_copy's recovery: the process died after the pair writer placed the sidecar and before the
    record. The record is derived from the sidecar and written where the sidecar says, whatever the switch says
    now, so the sidecar's claim stays true and no second name appears."""
    import importlib
    from tests.test_import_manifest_f0150d693472 import load_walker
    walker_module = load_walker()
    pair_move = importlib.import_module("lib.pair_move")
    root = genesis_studio(tmp_path / "studio")
    folder = root / "projects" / "Garden Club"
    folder.mkdir(parents=True)
    source = folder / "Plant Sale Plan.md"
    source.write_text("# Plant sale\n")
    set_flag(root, first)
    with contextlib.redirect_stderr(io.StringIO()):
        folder_uid, action = walker_module._ensure_import_folder(root, folder, owner="talos")
        written = walker_module._create_import_pair(root, source, sidecar_of(source), folder_uid, action,
                                                    owner="talos", uid="c0ffee000010")
    record = root / written.entry_relpath
    assert record.name == expected("c0ffee000010", "Plant Sale Plan", first)
    record.unlink()  # the crash: sidecar placed, record not
    set_flag(root, second)
    operation = dict(id="op-1", new=source.relative_to(root).as_posix(), uid="c0ffee000010",
                     source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), work=folder_uid, actor="talos",
                     relations=[])
    with contextlib.redirect_stderr(io.StringIO()):
        pair_move.finish_copy(root, tmp_path / "move-journal.jsonl", operation, walker_module,
                              lambda uids, studio: 0, [root])
    assert claimants(root, "c0ffee000010") == [record.name]
    assert assert_claims_open(root) >= 1


# ── The batch importer ─────────────────────────────────────────────────────────────────────

DEMO = "projects/Acme Demo"


def _manifest(root: Path, files: list, description: str) -> Path:
    import yaml
    data = {
        "batch": {"run": "r1", "owner": "alex", "scope": "private"},
        "folders": [{"path": DEMO, "description": "Demo workspace for Acme"}],
        "files": [{"source": f"{DEMO}/{name}", "description": description} for name in files],
    }
    path = root.parent / "manifest.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("first,second", SEQUENCES, ids=IDS)
def test_batch_import_names_new_records_by_the_switch_and_rewrites_them_in_place(tmp_path, first, second):
    root = genesis_studio(tmp_path / "studio")
    demo = root / DEMO
    demo.mkdir(parents=True)
    (demo / "Quarterly Brief.md").write_text("# Brief\n")
    set_flag(root, first)
    ok(run_batch(["apply", "--studio-root", str(root), str(_manifest(root, ["Quarterly Brief.md"], "first")),
                  "--executive", "talos"], tmp_path))
    brief, folder_uid = uid_of(sidecar_of(demo / "Quarterly Brief.md")), uid_of(marker_of(demo))
    assert claimants(root, brief) == [expected(brief, "Quarterly Brief", first)]
    assert claimants(root, folder_uid) == [expected(folder_uid, "Acme Demo", first)]
    assert assert_claims_open(root) >= 1

    set_flag(root, second)
    (demo / "Kickoff Notes.md").write_text("# Kickoff\n")
    ok(run_batch(["apply", "--studio-root", str(root),
                  str(_manifest(root, ["Quarterly Brief.md", "Kickoff Notes.md"], "second")),
                  "--executive", "talos"], tmp_path))
    notes = uid_of(sidecar_of(demo / "Kickoff Notes.md"))
    assert claimants(root, brief) == [expected(brief, "Quarterly Brief", first)], "the rewrite made a second file"
    assert 'description: "second"' in (root / "vault/files" / expected(brief, "Quarterly Brief", first)).read_text()
    assert claimants(root, folder_uid) == [expected(folder_uid, "Acme Demo", first)]
    assert claimants(root, notes) == [expected(notes, "Kickoff Notes", second)]
    mirror = (root / "vault/files" / expected(folder_uid, "Acme Demo", first)).read_text()
    assert f"]({expected(notes, 'Kickoff Notes', second)})" in mirror, mirror

    ok(run_tool(root, "tropo-import-batch.py", "refresh", "--uid", brief, "--studio-root", root,
                "--executive", "talos"))
    assert claimants(root, brief) == [expected(brief, "Quarterly Brief", first)]
    assert assert_claims_open(root) >= 3


# ── The project route: continue and bring --named ──────────────────────────────────────────

@pytest.fixture
def project_studio():
    from tests import test_project_inbox_on_activation as inbox_tests
    fixture = inbox_tests.ProjectInboxActivation()
    fixture.setUp()
    yield fixture
    fixture.doCleanups()


def project_cli(root: Path, *args) -> subprocess.CompletedProcess:
    return run_tool(root, "tropo-project.py", "--studio", root, "--as", "researcher", *args, timeout=400)


@pytest.mark.parametrize("first,second", SEQUENCES, ids=IDS)
def test_project_continue_names_new_records_by_the_switch_and_updates_them_in_place(project_studio, first, second):
    root = project_studio.root
    inbox = project_studio.project / "01-inbox"
    set_flag(root, first)
    ok(project_cli(root, "continue", "spring workshop"))
    deck = uid_of(sidecar_of(inbox / "Guest speaker.pptx"))
    inbox_uid = uid_of(marker_of(inbox))
    assert claimants(root, deck) == [expected(deck, "Guest speaker", first)]
    assert claimants(root, inbox_uid) == [expected(inbox_uid, "01-inbox", first)]
    assert assert_claims_open(root) >= 2

    set_flag(root, second)
    plan = inbox / "Plant Sale Plan.md"
    plan.write_text("# Plant sale\n\nSaturday.\n")
    ok(project_cli(root, "continue", "spring workshop"))
    plan_uid = uid_of(sidecar_of(plan))
    assert claimants(root, plan_uid) == [expected(plan_uid, "Plant Sale Plan", second)]
    assert claimants(root, deck) == [expected(deck, "Guest speaker", first)]
    assert claimants(root, inbox_uid) == [expected(inbox_uid, "01-inbox", first)], "the mirror was not kept in place"

    plan.write_text("# Plant sale\n\nSaturday and Sunday.\n")
    ok(project_cli(root, "continue", "spring workshop"))
    assert claimants(root, plan_uid) == [expected(plan_uid, "Plant Sale Plan", second)], "a refresh made a second file"
    assert assert_claims_open(root) >= 4


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
def test_project_bring_named_names_the_new_record_by_the_switch(project_studio, on):
    root = project_studio.root
    loose = root / "fair-notes" / "Plant Sale Plan.md"
    loose.parent.mkdir()
    loose.write_text("# Plant sale\n")
    set_flag(root, on)
    ok(project_cli(root, "bring", "spring workshop", "--named", "fair-notes/Plant Sale Plan.md", "--json"))
    placed = project_studio.project / "01-inbox" / "Plant Sale Plan.md"
    uid = uid_of(sidecar_of(placed))
    assert claimants(root, uid) == [expected(uid, "Plant Sale Plan", on)]
    assert assert_claims_open(root) >= 1


# ── The folder-mount route: mount, adopt, reconcile ────────────────────────────────────────

def mount_studio(tmp_path: Path) -> tuple:
    from tests.test_readers_readable_names_f01566e2bc2a import Studio
    studio = Studio(tmp_path / "studio", False)
    ok(studio.run("tropo-mint-id.py", "--kind", "studio"))
    (studio.root / "vault" / "00-index.jsonl").write_text("")
    (studio.root / "STUDIO.md").write_text("# disposable\n")
    cloud = tmp_path / "sync" / "drive" / "Marketing"
    cloud.mkdir(parents=True)
    (cloud / "Launch Plan.md").write_text("# Plan\n\nShip the thing.\n")
    (cloud / "Call Notes.md").write_text("# Notes\n\nCall notes.\n")
    (cloud / "Press Kit.md").write_text("# Press\n\nLogos.\n")
    return studio, cloud


def folder_cli(studio, *args) -> subprocess.CompletedProcess:
    return studio.run("tropo-folder.py", "--root", str(studio.root), "--as", "tester", *[str(a) for a in args])


@pytest.mark.parametrize("first,second", SEQUENCES, ids=IDS)
def test_mount_names_new_projections_by_the_switch_and_repairs_them_in_place(tmp_path, first, second):
    studio, cloud = mount_studio(tmp_path)
    root = studio.root
    set_flag(root, first)
    out = ok(folder_cli(studio, "mount", cloud, "--name", "Marketing", "--json")).stdout
    mount_uid = json.loads(out[out.rindex("\n{\n") + 1:] if not out.startswith("{\n") else out)["mount_uid"]
    ok(folder_cli(studio, "adopt", mount_uid))
    plan, notes = uid_of(sidecar_of(cloud / "Launch Plan.md")), uid_of(sidecar_of(cloud / "Call Notes.md"))
    press = uid_of(sidecar_of(cloud / "Press Kit.md"))
    folder_uid = uid_of(marker_of(cloud))
    assert claimants(root, plan) == [expected(plan, "Launch Plan", first)]
    assert claimants(root, notes) == [expected(notes, "Call Notes", first)]
    assert claimants(root, press) == [expected(press, "Press Kit", first)]
    assert claimants(root, folder_uid) == [expected(folder_uid, "Marketing", first)]
    assert assert_claims_open(root, scan=[cloud]) >= 5

    set_flag(root, second)
    files = root / "vault" / "files"
    # A missing projection is written again where its sidecar (the authority) says it lives, so that claim stays
    # true; one whose sidecar names no file (an older sidecar, no `Vault projection at` line) is named by the switch.
    (files / expected(notes, "Call Notes", first)).unlink()
    (files / expected(press, "Press Kit", first)).unlink()
    legacy = sidecar_of(cloud / "Press Kit.md")
    legacy.write_text(re.sub(r"^Vault projection at .*\n", "", legacy.read_text(), flags=re.MULTILINE))
    tampered = files / expected(plan, "Launch Plan", first)
    tampered.write_text(tampered.read_text().replace('title: "Launch Plan.md"', 'title: "tampered"'))
    (cloud / "Budget.md").write_text("# Budget\n")
    result = folder_cli(studio, "reconcile", mount_uid)
    # The walker's refresh pass reports the file whose projection was removed (its refresh needs the record on
    # disk; the same at the base) and exits 1; the projection repair that follows writes it again.
    unsidecarred = [line for line in result.stdout.splitlines() if "NOT sidecarred" in line]
    assert all(("Call Notes.md" in line or "Press Kit.md" in line) and "matching pair origins" in line
               for line in unsidecarred), result.stdout
    assert result.returncode == (1 if unsidecarred else 0), result.stdout + result.stderr
    budget = uid_of(sidecar_of(cloud / "Budget.md"))
    assert claimants(root, plan) == [expected(plan, "Launch Plan", first)], "a repair wrote a second file"
    assert "tampered" not in tampered.read_text()
    assert claimants(root, notes) == [expected(notes, "Call Notes", first)]
    assert claimants(root, press) == [expected(press, "Press Kit", second)]
    assert claimants(root, budget) == [expected(budget, "Budget", second)]
    assert claimants(root, folder_uid) == [expected(folder_uid, "Marketing", first)]
    assert assert_claims_open(root, scan=[cloud]) >= 7


# ── The working copy (tropo-extract) ───────────────────────────────────────────────────────

def extract(root: Path, *args) -> subprocess.CompletedProcess:
    """`tropo-extract.py` as a program, then its index row put through the sealed writer.

    tropo-extract appends its row to 00-index.jsonl raw, so the trust seal stops matching and the next sealed write
    (the next extract's --force archive flip, any filing) refuses. That defect is older than this slice and the same
    at the base; the row is moved here, byte for byte as the tool wrote it, so a repeat run can be exercised."""
    from lib import index_surfaces
    index = Path(root) / "vault" / "00-index.jsonl"
    before = index.read_bytes()
    result = run_tool(root, "tropo-extract.py", "--studio-root", root, "--executive", "talos", *args)
    after = index.read_bytes()
    if after != before and after.startswith(before):
        rows = [json.loads(line) for line in after[len(before):].decode().splitlines() if line.strip()]
        index.write_bytes(before)
        for row in rows:
            index_surfaces.route_record(Path(root), row)
    return result


@pytest.mark.parametrize("first,second", SEQUENCES, ids=IDS)
def test_extract_names_a_new_working_copy_by_the_switch_and_rewrites_it_in_place(tmp_path, first, second):
    root = genesis_studio(tmp_path / "studio")
    folder = root / "projects" / "Garden Club"
    folder.mkdir(parents=True)
    source = folder / "Vendor List.md"
    source.write_text("Bread, honey.\n")
    ok(walker(root, "create-sidecar", "--source", source, "--executive", "talos"))
    projection = uid_of(sidecar_of(source))
    set_flag(root, first)
    result = ok(extract(root, "--projection", projection, "--working-uid", "c0ffee000001"))
    name = expected("c0ffee000001", "Vendor List", first)
    assert claimants(root, "c0ffee000001") == [name]
    assert f"vault/files/{name}" in result.stdout, result.stdout
    rows = [json.loads(line) for line in (root / "vault/00-index.jsonl").read_text().splitlines() if line.strip()]
    assert [row["path"] for row in rows if row.get("uid") == "c0ffee000001"] == [f"vault/files/{name}"]
    assert assert_claims_open(root) >= 2

    set_flag(root, second)
    ok(extract(root, "--projection", projection, "--force", "--working-uid", "c0ffee000001"))
    assert claimants(root, "c0ffee000001") == [name], "a re-extract onto the same uid wrote a second file"
    assert "state: active" in (root / "vault/files" / name).read_text()
    rows = [json.loads(line) for line in (root / "vault/00-index.jsonl").read_text().splitlines() if line.strip()]
    assert {row["path"] for row in rows if row.get("uid") == "c0ffee000001"} == {f"vault/files/{name}"}


def test_extract_two_files_for_the_working_uid_refuse_and_write_nothing(tmp_path):
    root = genesis_studio(tmp_path / "studio")
    folder = root / "projects" / "Garden Club"
    folder.mkdir(parents=True)
    source = folder / "Vendor List.md"
    source.write_text("Bread, honey.\n")
    ok(walker(root, "create-sidecar", "--source", source, "--executive", "talos"))
    projection = uid_of(sidecar_of(source))
    set_flag(root, True)
    ok(extract(root, "--projection", projection, "--working-uid", "c0ffee000002"))
    named = root / "vault/files" / expected("c0ffee000002", "Vendor List", True)
    shutil.copyfile(named, root / "vault/files/c0ffee000002.md")
    before = snapshot(root / "vault")
    result = extract(root, "--projection", projection, "--force", "--working-uid", "c0ffee000002")
    assert result.returncode != 0
    assert "claim" in result.stderr and "c0ffee000002" in result.stderr, result.stderr
    assert snapshot(root / "vault") == before


# ── The independent read's F1: a breadcrumb names its parent's file as it is named today ────────────────────

def test_a_breadcrumb_links_the_parent_file_as_it_is_named(tmp_path):
    gen = _load_relations_header()
    child, parent, grand = "fe940001aaaa", "fe940002bbbb", "fe940003cccc"
    ledger = {
        child: {"uid": child, "member_of": [parent], "title": "Child", "type": "external-artifact",
                "path": f"vault/files/child-{child}.md"},
        parent: {"uid": parent, "member_of": [grand], "title": "Sub Folder Copy", "type": "project",
                 "path": f"vault/files/sub-folder-copy-{parent}.md"},
        grand: {"uid": grand, "title": "Garden Club", "type": "project", "path": f"vault/files/{grand}.md"},
    }
    block = gen.build_breadcrumb_block({"uid": child, "title": "Child", "type": "external-artifact"},
                                       tmp_path / f"child-{child}.md", ledger)
    assert f"[Garden Club]({grand}.md)" in block, block                     # a bare parent: as it always was
    assert f"[Sub Folder Copy](sub-folder-copy-{parent}.md)" in block, block  # a slug-named parent: the real name
    assert f"({parent}.md)" not in block


def test_a_breadcrumb_without_a_path_in_the_row_falls_back_to_the_bare_name(tmp_path):
    gen = _load_relations_header()
    child, parent = "fe940004dddd", "fe940005eeee"
    ledger = {child: {"uid": child, "member_of": [parent], "title": "Child", "type": "note"},
              parent: {"uid": parent, "title": "Parent", "type": "project"}}
    block = gen.build_breadcrumb_block({"uid": child, "title": "Child", "type": "note"}, tmp_path / f"{child}.md", ledger)
    assert f"[Parent]({parent}.md)" in block
    # a path that names ANOTHER record, or something that is not a vault file, is never trusted
    ledger[parent]["path"] = "vault/files/other-fe940009ffff.md"
    assert f"[Parent]({parent}.md)" in gen.build_breadcrumb_block(
        {"uid": child, "title": "Child", "type": "note"}, tmp_path / f"{child}.md", ledger)


def _load_relations_header():
    import importlib.util
    spec = importlib.util.spec_from_file_location("slice4_relations_header", TOOLS / "tropo-generate-relations-header.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["slice4_relations_header"] = module
    spec.loader.exec_module(module)
    return module


def test_the_walkers_index_rows_for_bare_entries_carry_no_path_as_they_never_did(tmp_path):
    """Flag off must write exactly what it wrote: the path fix (F2) touches only the rows of slug-named entries."""
    root = genesis_studio(tmp_path / "studio")
    folder = root / "projects" / "Garden Club"
    folder.mkdir(parents=True)
    plan = folder / "Plant Sale Plan.md"
    plan.write_text("# Plant sale\n\nSaturday.\n")
    set_flag(root, False)
    ok(walker(root, "create-sidecar", "--source", plan, "--executive", "talos"))
    uid, folder_uid = uid_of(sidecar_of(plan)), uid_of(marker_of(folder))
    rows = {}
    for line in (root / "vault" / "00-index.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line) if line.strip() else {}
        rows[row.get("uid")] = row
    assert uid in rows and folder_uid in rows
    assert "path" not in rows[uid] and "path" not in rows[folder_uid], (rows[uid].get("path"), rows[folder_uid].get("path"))
    assert claimants(root, uid) == [f"{uid}.md"]
