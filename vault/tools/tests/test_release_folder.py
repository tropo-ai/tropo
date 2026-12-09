"""tropo-release-folder — dev-spec f01509d2252a, activation f01593a569d5.

Written by talos-t81, 2026-09-16, under Argus A182's direction.

THE SPEC'S OWN `-k` SELECTORS LIVE HERE. AC5 runs `-k builds_against_bare_clone`, AC6
`-k reproducible_content`, AC7 `-k stop_names_check_file_cure`. Each runs the whole
program as a process against a bare clone of this studio (talos-t82), because a test by
that name that passed on anything less would make a criterion read green for a mechanism
it never exercised. They take minutes; that is the price of the claim.

What IS here: the plan resolves from the object store and refuses without a commit; the
version is CHECKED and never stamped; the packing list is written from the box with
provenance read from the copy ledger, digested and zipped to the ruled metadata; the
step 5 checks fire on known positives; the release folder is never replaced when it holds
anything this program did not write.
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import git_run, init_repo  # noqa: E402


def _load(name: str, filename: str):
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def folder():
    return _load("_rf_under_test", "tropo-release-folder.py")


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_repo_with_plan(tmp_path: Path, *, release_commit: str | None,
                        version: str = "1.99.0") -> Path:
    """A repository whose vault carries one release-plan entry."""
    root = tmp_path / "studio"
    lines = ["---", "uid: f0150000plan", "type: release-plan",
             f'release_version: "{version}"']
    if release_commit is not None:
        lines.append(f"release_commit: {release_commit}")
    lines += ["---", "", "plan body", ""]
    write(root, "vault/files/f0150000plan.md", "\n".join(lines))
    init_repo(root)
    git_run("add", "-A", cwd=root)
    git_run("-c", "user.name=F", "-c", "user.email=f@x.invalid",
            "commit", "-m", "plan", cwd=root)
    return root


# ── step 1: the plan ────────────────────────────────────────────────────────

def test_plan_resolves_from_the_object_store(folder, tmp_path):
    root = make_repo_with_plan(tmp_path, release_commit="a" * 40)
    plan = folder.resolve_plan(root / ".git", "f0150000plan")
    assert plan["release_version"] == "1.99.0"
    assert plan["release_commit"] == "a" * 40
    assert plan["path"] == "vault/files/f0150000plan.md"


def test_a_plan_without_release_commit_refuses_naming_the_field(folder, tmp_path, capsys):
    """The refusal must NAME release_commit. A plan without it does not identify a
    release — the content would come from whatever the tool was pointed at."""
    root = make_repo_with_plan(tmp_path, release_commit=None)
    with pytest.raises(SystemExit) as exc:
        folder.resolve_plan(root / ".git", "f0150000plan")
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "check: plan-declares-commit" in err
    assert "release_commit" in err
    assert "cure:" in err


def test_a_short_sha_refuses_because_a_ref_is_not_an_identity(folder, tmp_path, capsys):
    root = make_repo_with_plan(tmp_path, release_commit="abc1234")
    with pytest.raises(SystemExit):
        folder.resolve_plan(root / ".git", "f0150000plan")
    assert "not a full 40-hex sha" in capsys.readouterr().err


def test_built_by_is_a_declared_label_never_the_os_account(folder):
    """The proof is copied onto a release entry that ships (f01509d2252a AC9), so this
    value must never be the machine's account name."""
    import getpass
    account = getpass.getuser()
    assert folder.built_by_label(None) == "unrecorded"
    assert folder.built_by_label("   ") == "unrecorded"
    assert folder.built_by_label("talos-t83") == "talos-t83"
    for declared in (None, "", "talos-t83"):
        assert folder.built_by_label(declared) != account
    # Parsed, not grepped: the docstring on built_by_label names the call it replaced, and a
    # string search cannot tell prose from code.
    import ast
    tree = ast.parse((TOOLS / "tropo-release-folder.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(a.name != "getpass" for a in node.names), "getpass is imported again"
        if isinstance(node, ast.ImportFrom):
            assert node.module != "getpass", "getpass is imported again"
        if isinstance(node, ast.Attribute):
            assert node.attr not in ("getuser", "environ"), f"the OS account is reachable via {node.attr}"


def test_last_shipped_is_the_highest_done_plan_by_semver(folder, tmp_path, capsys):
    """AC11's lane plan: status done and release_commit, compared as semver, so 1.10.0
    beats 1.9.0; a higher plan that is not done, or carries no commit, is not shipped."""
    root = tmp_path / "studio"
    for uid, version, status, commit in (("f0150000p109", "1.9.0", "done", "a" * 40),
                                         ("f0150000p110", "1.10.0", "done", "b" * 40),
                                         ("f0150000p200", "2.0.0", "build", "c" * 40),
                                         ("f0150000p300", "3.0.0", "done", None)):
        lines = ["---", f"uid: {uid}", "type: release-plan", f'release_version: "{version}"',
                 f"status: {status}"] + ([f"release_commit: {commit}"] if commit else [])
        write(root, f"vault/files/{uid}.md", "\n".join(lines + ["---", ""]))
    init_repo(root)
    git_run("add", "-A", cwd=root)
    git_run("-c", "user.name=F", "-c", "user.email=f@x.invalid", "commit", "-m", "p", cwd=root)
    plan = folder.resolve_last_shipped_plan(root / ".git")
    assert (plan["uid"], plan["release_commit"]) == ("f0150000p110", "b" * 40)
    git_run("rm", "-q", "vault/files/f0150000p109.md", "vault/files/f0150000p110.md", cwd=root)
    git_run("-c", "user.name=F", "-c", "user.email=f@x.invalid", "commit", "-m", "q", cwd=root)
    with pytest.raises(SystemExit):
        folder.resolve_last_shipped_plan(root / ".git")
    assert "check: plan-resolves" in capsys.readouterr().err


# ── step 3: the version is checked, never stamped ───────────────────────────

BRIEFING_REL = "agents/tropo/briefing-package/current-release-notes.md"


def stamped_export(tmp_path: Path, *, version="1.99.0", version_file=None,
                   changelog=True, briefing=True) -> Path:
    export = tmp_path / "export"
    write(export, ".tropo/version.md", (version_file or f"v{version}") + "\n")
    if changelog:
        write(export, "CHANGELOG.md",
              f"# Changelog\n\n## [{version}] - 2026-09-16\n\n- a change\n")
    else:
        write(export, "CHANGELOG.md", "# Changelog\n\n## [Unreleased]\n")
    # `release_version` carries the v-prefixed label the shared reader compares against
    # (`v1.99.0`), which is what the real briefing carries. Written as the reader wants it
    # rather than as I first guessed, twice.
    stamped = f"v{version}" if briefing else "v1.0.0"
    write(export, BRIEFING_REL,
          f"---\nrelease_version: {stamped}\n---\n\nnotes\n")
    return export


def test_the_version_check_passes_when_the_commit_names_it_everywhere(folder, tmp_path, capsys):
    export = stamped_export(tmp_path)
    folder.check_version_is_stamped(export, "1.99.0")
    assert "version check: 1.99.0 named in" in capsys.readouterr().out


def test_a_version_file_naming_another_release_stops(folder, tmp_path, capsys):
    """The commit carrying the wrong stamp is the case that used to be papered over by
    stamping during assembly; it must stop and say both versions."""
    export = stamped_export(tmp_path, version_file="v1.98.0")
    with pytest.raises(SystemExit):
        folder.check_version_is_stamped(export, "1.99.0")
    err = capsys.readouterr().err
    assert "check: version-file-matches-plan" in err
    assert "1.98.0" in err and "1.99.0" in err


def test_a_changelog_without_the_section_stops(folder, tmp_path, capsys):
    export = stamped_export(tmp_path, changelog=False)
    with pytest.raises(SystemExit):
        folder.check_version_is_stamped(export, "1.99.0")
    err = capsys.readouterr().err
    assert "check: changelog-names-version" in err
    assert "file: CHANGELOG.md" in err


def test_briefing_notes_from_the_previous_release_stop(folder, tmp_path, capsys):
    """The v1.97 defect exactly: exact-archive reuse sealed v1.96.0's notes into the
    v1.97.0 package. Read through the ONE shared briefing reader, so a briefing that
    satisfies the publisher satisfies this."""
    export = stamped_export(tmp_path, briefing=False)
    with pytest.raises(SystemExit):
        folder.check_version_is_stamped(export, "1.99.0")
    err = capsys.readouterr().err
    assert "check: briefing-names-version" in err
    assert BRIEFING_REL in err


def test_this_program_stamps_nothing(folder):
    """Step 3 is a CHECK. If it ever writes, the manifests generated during assembly and
    the version file disagree on a forward release, and AC8 cannot see it because a
    zero-change rebuild has old equal to new."""
    source = (TOOLS / "tropo-release-folder.py").read_text()
    body = source[source.index("def check_version_is_stamped"):]
    body = body[:body.index("\ndef ", 1)]
    for writer in ("write_text(", "open(", ".write("):
        assert writer not in body, (
            f"check_version_is_stamped calls {writer}; step 3 must never stamp")


# ── step 4: the zip and the digests (talos-t82) ─────────────────────────────
# Built to Argus A182's zip ruling (evt_b51c083be28ac6fe_00000909). These drive the writer
# with hand-made rows; the classification that produces real rows is tested below.

def box_with(tmp_path: Path, files: dict) -> Path:
    box = tmp_path / "box"
    for rel, text in files.items():
        write(box, rel, text)
    return box


ROWS = [
    {"to": "vault/tools/run.py", "from": "vault/tools/run.py", "git": "a" * 40,
     "verdict": "SHIP-AS-IS"},
    {"to": "README.md", "from": "README.md", "git": "b" * 40, "verdict": "SHIP-AS-IS"},
    {"to": "00-tropo-nav/x — y.md", "verdict": "GENERATED"},
]
MODES = {"vault/tools/run.py": "100755", "README.md": "100644",
         "00-tropo-nav/x — y.md": "100755"}


def rows():
    return [dict(r) for r in ROWS]


def test_the_zip_writer_is_deterministic_and_carries_no_clock(folder, tmp_path):
    """Two writes at different wall-clock times and different file mtimes produce the same
    bytes. A writer that took any member's mtime or the time of writing differs here."""
    import os
    import time
    box = box_with(tmp_path, {"vault/tools/run.py": "print(1)\n", "README.md": "hi\n",
                              "00-tropo-nav/x — y.md": "nav\n"})
    first = folder.write_zip(box, rows(), tmp_path / "one.zip", MODES)
    time.sleep(2.1)   # past the zip format's two-second timestamp resolution
    for member in box.rglob("*"):
        if member.is_file():
            os.utime(member, (time.time(), time.time()))
    second = folder.write_zip(box, rows(), tmp_path / "two.zip", MODES)
    assert first == second
    assert (tmp_path / "one.zip").read_bytes() == (tmp_path / "two.zip").read_bytes()


def test_zip_members_follow_list_order_with_the_ruled_metadata(folder, tmp_path, monkeypatch):
    import zipfile
    box = box_with(tmp_path, {"vault/tools/run.py": "print(1)\n", "README.md": "hi\n",
                              "00-tropo-nav/x — y.md": "nav\n"})
    # ZipInfo defaults create_system to 3 everywhere EXCEPT win32, where it is 0. On the
    # machine this runs on the default and the ruling agree, so without this the
    # assertion below could not go red when the explicit line is removed (measured: that
    # mutant stayed green). Built as if on Windows, only the explicit line gives 3.
    monkeypatch.setattr(sys, "platform", "win32")
    folder.write_zip(box, rows(), tmp_path / "r.zip", MODES)
    monkeypatch.undo()
    with zipfile.ZipFile(tmp_path / "r.zip") as archive:
        infos = archive.infolist()
    assert [i.filename for i in infos] == [r["to"] for r in ROWS]
    assert not any(i.is_dir() for i in infos), "the zip carries no directory entries"
    for info in infos:
        assert info.date_time == (1980, 1, 1, 0, 0, 0)
        assert info.create_system == 3
        assert info.compress_type == zipfile.ZIP_DEFLATED
    modes = {i.filename: i.external_attr >> 16 for i in infos}
    assert modes["vault/tools/run.py"] == 0o100755
    assert modes["README.md"] == 0o100644
    # GENERATED has no `from`, so its mode is 644 even though MODES lists an executable at
    # its destination path: the mode belongs to the source, and it has none. A writer that
    # keyed the lookup on `to` goes red here.
    assert modes["00-tropo-nav/x — y.md"] == 0o100644


def test_a_row_naming_a_file_the_box_lacks_stops(folder, tmp_path, capsys):
    box = box_with(tmp_path, {"README.md": "hi\n"})
    with pytest.raises(SystemExit):
        folder.digest_rows(box, rows())
    err = capsys.readouterr().err
    assert "check: packing-list-matches-box" in err
    assert "file: vault/tools/run.py" in err


def test_two_rows_with_one_destination_stop(folder, tmp_path, capsys):
    box = box_with(tmp_path, {"README.md": "hi\n"})
    twice = [{"to": "README.md", "verdict": "GENERATED"}] * 2
    with pytest.raises(SystemExit):
        folder.write_zip(box, twice, tmp_path / "d.zip", {})
    assert "check: packing-list-destinations-unique" in capsys.readouterr().err


def test_content_sha256_is_over_the_file_digests_in_list_order(folder, tmp_path):
    import hashlib
    box = box_with(tmp_path, {"vault/tools/run.py": "print(1)\n", "README.md": "hi\n",
                              "00-tropo-nav/x — y.md": "nav\n"})
    listed = rows()
    content = folder.digest_rows(box, listed)
    by_hand = [hashlib.sha256((box / r["to"]).read_bytes()).hexdigest() for r in ROWS]
    assert [r["sha256"] for r in listed] == by_hand
    assert content == hashlib.sha256("".join(d + "\n" for d in by_hand).encode()).hexdigest()
    # Order is part of the identity; one changed byte is too.
    assert folder.digest_rows(box, list(reversed(rows()))) != content
    write(box, "README.md", "hi!\n")
    assert folder.digest_rows(box, rows()) != content


def test_blob_modes_read_the_commit_not_the_disk(folder, tmp_path):
    import os
    root = tmp_path / "studio"
    write(root, "run.sh", "#!/bin/sh\n")
    write(root, "doc.md", "doc\n")
    os.chmod(root / "run.sh", 0o755)
    init_repo(root)
    git_run("add", "-A", cwd=root)
    git_run("-c", "user.name=F", "-c", "user.email=f@x.invalid",
            "commit", "-m", "modes", cwd=root)
    os.chmod(root / "run.sh", 0o644)   # the working tree now disagrees with the commit
    modes = folder.blob_modes(root / ".git", "HEAD")
    assert modes == {"run.sh": "100755", "doc.md": "100644"}


# ── step 4: the packing list from the box and the copy ledger (talos-t82) ────
# Ruled by Argus A182: provenance is recorded by the copy (evt_b51c083be28ac6fe_00000916)
# and a duplicate of a shipped member is GENERATED with duplicate_of (…_00000917).

def ledger_world(tmp_path: Path):
    export = tmp_path / "export"
    box = tmp_path / "box"
    write(export, "vault/files/aaaa0001.md", "governed\n")
    write(export, "vault/tools/tool.py", "print(1)\n")
    write(export, "vault/templates/root-docs/CLAUDE.md", "template /Users/x\n")
    write(export, "vault/private.md", "never shipped\n")
    write(box, "vault/files/aaaa0001.md", "governed\n")          # ship row
    write(box, "vault/tools/tool.py", "print(1)\n")              # recorded copy
    write(box, "CLAUDE.md", "template <home>\n")                 # recorded, then sanitized
    write(box, "MANIFEST.md", "manifest\n")                      # generated
    write(box, "00-tropo-nav/aaaa0001 — Thing.md", "governed\n")  # duplicate of a ship row
    ship_rows = [{"uid": "aaaa0001", "from": "vault/files/aaaa0001.md",
                  "to": "vault/files/aaaa0001.md", "verdict": "SHIP-AS-IS", "git": "1" * 40}]
    ledger = {str(box / "vault/tools/tool.py"): ("vault/tools/tool.py", "SHIP-AS-IS", None),
              str(box / "CLAUDE.md"): ("vault/templates/root-docs/CLAUDE.md", "SHIP-AS-IS", None)}
    blobs = {"vault/files/aaaa0001.md": "1" * 40, "vault/tools/tool.py": "2" * 40,
             "vault/templates/root-docs/CLAUDE.md": "3" * 40, "vault/private.md": "4" * 40}
    return box, export, ship_rows, ledger, blobs


def test_the_packing_list_reads_provenance_from_the_ledger(folder, tmp_path, capsys):
    box, export, ship_rows, ledger, blobs = ledger_world(tmp_path)
    rows = folder.packing_list_from_box(box, export, ship_rows, ledger, blobs)
    by_to = {r["to"]: r for r in rows}
    assert [r["to"] for r in rows] == sorted(by_to), "rows are in destination order"
    assert by_to["vault/files/aaaa0001.md"] == ship_rows[0]
    assert by_to["vault/tools/tool.py"] == {
        "from": "vault/tools/tool.py", "to": "vault/tools/tool.py", "verdict": "SHIP-AS-IS",
        "channel": "copy", "git": "2" * 40}
    # A relocation that a later step rewrote names its REAL source, never the export file
    # that happens to sit at the destination path.
    assert by_to["CLAUDE.md"]["from"] == "vault/templates/root-docs/CLAUDE.md"
    assert by_to["CLAUDE.md"]["channel"] == "transformed"
    assert by_to["MANIFEST.md"] == {"to": "MANIFEST.md", "verdict": "GENERATED"}
    assert by_to["00-tropo-nav/aaaa0001 — Thing.md"] == {
        "to": "00-tropo-nav/aaaa0001 — Thing.md", "verdict": "GENERATED",
        "duplicate_of": "vault/files/aaaa0001.md"}
    out = capsys.readouterr().out
    assert ("packing list: ship 1 | copy 1 | transformed 1 | generated 2 | duplicate_of 1 "
            "| total 5 | ledger 2") in out


def test_an_unrecorded_copy_of_unshipped_bytes_stops(folder, tmp_path, capsys):
    """The leak the ledger exists to catch: export bytes in the box with no verdict. A
    path under 00-tropo-nav/ is not exempt."""
    box, export, ship_rows, ledger, blobs = ledger_world(tmp_path)
    write(box, "00-tropo-nav/leak.md", "never shipped\n")
    with pytest.raises(SystemExit):
        folder.packing_list_from_box(box, export, ship_rows, ledger, blobs)
    err = capsys.readouterr().err
    assert "check: every-copy-is-recorded" in err
    assert "file: 00-tropo-nav/leak.md" in err
    assert "vault/private.md" in err


def test_a_recorded_source_not_at_the_commit_stops(folder, tmp_path, capsys):
    """The normalized-key defect: '.tropo/x' recorded as 'tropo/x' names no file."""
    box, export, ship_rows, ledger, blobs = ledger_world(tmp_path)
    ledger[str(box / "vault/tools/tool.py")] = ("ault/tools/tool.py", "SHIP-AS-IS", None)
    with pytest.raises(SystemExit):
        folder.packing_list_from_box(box, export, ship_rows, ledger, blobs)
    err = capsys.readouterr().err
    assert "check: every-copy-names-a-commit-file" in err
    assert "file: vault/tools/tool.py" in err


def test_copy_file_records_the_real_source_path_not_the_verdict_key(tmp_path):
    """The ledger's writer, driven through the real copy_file with the gate armed. A
    dot-folder is the case: the verdict key strips the dot, the ledger must not."""
    builder = _load("_rf_builder_ledger", "tropo-build-release.py")
    studio = tmp_path / "studio"
    write(studio, ".tropo/kernel.md", "kernel\n")
    census = builder._ShipCensus()

    class ShipsEverything:
        def resolve(self, rel):
            return type("D", (), {"verdict": "SHIP-AS-IS", "ships": True,
                                  "is_unruled": False, "channel": "t"})()
    builder.SHIP_RESOLVER, builder.SHIP_CENSUS = ShipsEverything(), census
    try:
        dst = tmp_path / "box" / ".tropo" / "kernel.md"
        builder.copy_file(str(studio / ".tropo/kernel.md"), str(dst), source_tree=str(studio))
    finally:
        builder.SHIP_RESOLVER = builder.SHIP_CENSUS = None
    assert dst.read_text() == "kernel\n"
    assert census.copies == {str(dst): (".tropo/kernel.md", "SHIP-AS-IS", None)}


def _shim_box(tmp_path: Path, relpath: str, uid: str = "deadbeef") -> Path:
    """A box whose `.tropo/scripts/` carries a shim forwarding to a tool it does not ship."""
    box = tmp_path / "box"
    write(box, relpath, f"# Thin shim. Real implementation: vault/tools/{uid}.py\n")
    write(box, "vault/tools/tropo-real.py", "# a tool that does ship\n")
    return box


def test_a_shim_forwarding_to_a_tool_the_box_lacks_stops(folder, tmp_path, capsys):
    """Amendment row 18: `step_3c_assert_forward_targets`, ported into step 5.

    Ported on measurement, not principle — the defect was planted in a real v1.98.0 box,
    the old step refused it, and step 5 read green on everything but the byte digest.
    """
    box = _shim_box(tmp_path, ".tropo/scripts/shim.py")
    with pytest.raises(SystemExit):
        folder.check_forward_targets(box)
    err = capsys.readouterr().err
    assert "check: forward-targets-ship" in err
    assert "deadbeef" in err


def test_a_dead_forwarder_under_lib_stops_where_the_original_step_passed(
        folder, tmp_path, capsys):
    """THE REASON THE PORT IS RECURSIVE, pinned so nobody narrows it back.

    `step_3c_assert_forward_targets` used `os.listdir`, so it saw only top-level files.
    Measured on the shipped v1.98.0 box: 12 top-level `.py` files reference ZERO tool uids,
    while 4 files under `.tropo/scripts/lib/` reference 6 — every real forwarder lives
    exactly where the guard did not look, so it printed `0 shim→target pair(s) checked —
    all present` on every correctly-built box. A guard reporting success over an empty set.

    Porting it verbatim would have ported the blindness, so this case is the port's whole
    point: the same defect, one directory deeper, where the original passes. The widening
    was measured safe before it was written — the recursive walk over that same shipped box
    checks 6 pairs and finds 0 dead. [talos-t84, 2026-09-18]
    """
    box = _shim_box(tmp_path, ".tropo/scripts/lib/helper.py")
    with pytest.raises(SystemExit):
        folder.check_forward_targets(box)
    assert "check: forward-targets-ship" in capsys.readouterr().err


def test_the_forward_target_check_counts_what_it_checked(folder, tmp_path):
    """A zero must be visible, because a zero is what the blindness looked like.

    The detail carries the pair count into the proof rather than reporting a bare pass, so
    a future reader can tell "nothing was wrong" from "nothing was examined" — which is the
    distinction the original's `0 … — all present` destroyed.
    """
    box = _shim_box(tmp_path, ".tropo/scripts/lib/helper.py")
    write(box, "vault/tools/deadbeef.py", "# now it ships\n")
    detail = folder.check_forward_targets(box)
    assert "1 shim→target pair(s) checked" in detail and "0 dead" in detail

    empty = tmp_path / "empty-box"
    empty.mkdir()
    assert "no .tropo/scripts/" in folder.check_forward_targets(empty)


def test_a_shipped_test_module_that_cannot_be_collected_stops(folder, tmp_path, capsys):
    """Amendment row 18: `step_10b_assert_shipped_tests_collect`, ported into step 5.

    The silent class — an import-time dependency that ships missing turns a suite off in a
    customer studio where nobody is watching (measured twice on v1.90.0). The old step
    refused this plant in a real box; step 5 read green on it.
    """
    box = tmp_path / "box"
    write(box, "vault/tools/tests/test_plant.py",
          "import a_module_that_does_not_exist_t84  # noqa\n\n\ndef test_x():\n    assert True\n")
    with pytest.raises(SystemExit):
        folder.check_shipped_tests_collect(box)
    assert "check: shipped-tests-collect" in capsys.readouterr().err


def test_without_pytest_the_collect_check_says_so_instead_of_blaming_the_box(
        folder, tmp_path, monkeypatch):
    """A check that cannot run has not passed — and has not found anything either.

    The underlying step shells out to `python -m pytest --collect-only` per module and
    treats any exit outside (0, 5) as a collection failure. With pytest absent that is
    EVERY module, so the check refuses the box and names hundreds of files for a fact
    about the machine. Measured in CI on branch run 35350453975: the zero-change rebuild
    reached the correct content digest and then stopped here, because requirements.txt
    declares PyYAML and cryptography and not pytest.

    That refusal was mine. Porting this check into `run_checks` gave the release program
    a dependency the studio never declared, in an environment nobody had run it in.

    The cure is neither a silent pass nor a stop: `could-not-run`, recorded in the proof's
    checks beside the passes — the same shape the build-day check uses for `blind`. This
    test forces the condition by making the pytest probe fail, rather than by uninstalling
    anything.
    """
    real_run = folder.subprocess.run

    def no_pytest(argv, *a, **kw):
        if list(argv[1:3]) == ["-m", "pytest"]:
            return subprocess.CompletedProcess(argv, 1, "", "No module named pytest")
        return real_run(argv, *a, **kw)

    monkeypatch.setattr(folder.subprocess, "run", no_pytest)
    box = tmp_path / "box"
    write(box, "vault/tools/tests/test_plant.py", "def test_x():\n    assert True\n")
    verdict, detail = folder.check_shipped_tests_collect(box)
    assert verdict == "could-not-run"
    assert "pytest is not importable" in detail
    assert "NOT probed" in detail
    # And it must NOT be a pass: a proof reader has to be able to tell these apart.
    assert verdict != "pass"


def test_an_unarmed_ship_gate_stops_by_name_instead_of_shipping_a_short_box(
        folder, tmp_path, capsys):
    """The gate that went QUIET — task f015063bf33c, Argus A183's shape for the negative.

    THE DEFECT THIS EXISTS FOR, and it cost talos-t83 the seam. Removing the export's
    derived index left `init_ship_verdicts` building its resolver from an index file that
    was no longer there. That does not raise. It returns a `ShipVerdictResolver` with 0
    file rules and 0 folder rules, and that object resolves EVERY path to
    `DENY / ships=False / is_unruled=True` — measured here, not assumed. So the build
    assembled a SHORT box and died much later at step 9b2, complaining that
    `docs/tropo-studio-map.md` was missing. Unit tests were green the whole time and the
    walker equivalence was exact; only the whole-program build said anything, and what it
    said named the wrong thing.

    A gate that cannot rule on anything must refuse, and must refuse under its OWN name at
    the seam where the fact exists — not hand a downstream check a mystery. That is the
    whole point: the failure was already loud, it was just loud about the wrong subject.

    The negative is a build arming its gate with no resolver, which is precisely the state
    a future hand re-creates by dropping the `resolver=` threading. It runs at the seam
    rather than as a five-minute whole-program build because the seam is where the program
    arms the gate and where the Stop lives; the whole-program path is covered by
    `test_builds_against_bare_clone`, which would go red for the same reason.
    [talos-t84, 2026-09-18]
    """
    export = tmp_path / "export"
    write(export, "vault/.keep", "")
    with pytest.raises(SystemExit):
        folder.load_builder_for_export(export, resolver=None)
    err = capsys.readouterr().err
    assert "check: ship-verdict-resolver-armed" in err
    # The cure has to name the real remedy, not just the symptom: an operator reading this
    # must know the resolver comes from the commit's rows.
    assert "CommitRowSource.build_resolver" in err


# ── steps 5 to 7 (talos-t82) ─────────────────────────────────────────────────

def test_a_release_folder_holding_anything_else_is_never_replaced(folder, tmp_path, capsys):
    """The one refusal: the default releases root holds the SHIPPED v1.98.0 folder, and
    recreating it from scratch would delete a published release (Argus A182, row 10)."""
    releases = tmp_path / "releases-root"
    shipped = write(releases, "v1.98.0/dist/tropo-os-v1.98.0.zip", "published bytes")
    with pytest.raises(SystemExit):
        folder.release_folder(releases, "1.98.0")
    err = capsys.readouterr().err
    assert "check: release-folder-is-ours" in err and "dist" in err
    assert shipped.read_text() == "published bytes"


def test_a_folder_holding_only_our_outputs_is_recreated_from_scratch(folder, tmp_path):
    releases = tmp_path / "releases-root"
    for name in ("tropo-os-v1.99.0.zip", "packing-list.jsonl", "release-stop.json"):
        write(releases, f"v1.99.0/{name}", "old")
    target = folder.release_folder(releases, "1.99.0")
    folder.prepare_folder(target)
    assert target.is_dir() and list(target.iterdir()) == []


def scanner_box(tmp_path: Path, parent: str) -> Path:
    box = tmp_path / parent / "unzipped"
    write(box, "vault/files/clean.md", "nothing private here\n")
    write(box, "vault/tools/tests/fixture.py",
          "HOME = '/Users/someone/x'  # portability:exempt\n")
    return box


def test_the_private_data_check_fires_on_a_known_positive(folder, tmp_path, capsys):
    """The known positive first, then the exempt marker honoured: a check that has never
    fired proves nothing about a clean zip."""
    box = scanner_box(tmp_path, "scratch")
    assert "files scanned" in folder.check_no_absolute_paths(box)
    # portability:exempt — the planted leak this test exists to catch. Without the marker
    # the release lane's own build-no-absolute-paths gate refuses on the test that proves
    # that gate works: it scans vault/tools, and vault/tools/tests is under it. That is
    # what turned the nightly candidate lane red on 545a78af1 (run 35220425270) together
    # with a real leak in tropo-fleet-ops-night.py — one refusal, one genuine finding and
    # two false ones, which is exactly how a gate teaches people to stop reading it.
    # The marker must sit on the offending LINE, not above it — the scanner is per-line.
    # [talos-t84, 2026-09-18]
    write(box, "vault/files/leak.md", "see /Users/someone/secret for details\n")  # portability:exempt
    with pytest.raises(SystemExit):
        folder.check_no_absolute_paths(box)
    err = capsys.readouterr().err
    assert "check: no-absolute-paths" in err
    assert "leak.md" in err


def test_a_scratch_path_the_allowlist_matches_stops_instead_of_passing_blind(
        folder, tmp_path, capsys):
    """The scanner matches its allowlist on the absolute path. Under a folder named
    `releases`, every member is allowlisted and a leak reads CLEAN; that must stop."""
    box = scanner_box(tmp_path, "releases")
    # The planted leak, same reason as the sibling test above; marker on the line itself.
    write(box, "vault/files/leak.md", "see /Users/someone/secret for details\n")  # portability:exempt
    with pytest.raises(SystemExit):
        folder.check_no_absolute_paths(box)
    err = capsys.readouterr().err
    assert "check: no-absolute-paths" in err
    assert "allowlisted" in err and "/releases/" in err


def test_the_build_day_check_says_blind_when_it_cannot_see(folder, tmp_path, monkeypatch):
    """BOTH clocks the check reads must land on the commit day, or it is not blind.

    `check_generated_carries_no_build_date` subtracts the commit date from the SET
    {local today, UTC today} and is blind only when that set empties. This test used to
    pass `datetime.now()` — the local day — as the commit date and leave the UTC clock
    free, so it was green only while the machine's local date and UTC agreed, and RED for
    the hours each day they do not. Measured red at 2026-09-18T02:30Z, which is
    2026-09-17 22:30 in Mike's ET: local said the 17th, UTC said the 18th, the set kept
    the 18th and the check correctly answered "pass" to a test demanding "blind".

    Nothing about the product was wrong. The test named a condition it did not build —
    the same shape as a fixture written in the reader's own shape — and it would have
    gone red on any machine, in any four-hour window, with no change to the code. Pinning
    both clocks makes the test say what it means at every hour of the day.
    [talos-t84, 2026-09-18; found running the whole suite after the AC9 merge]
    """
    from datetime import datetime
    pinned = datetime(2026, 9, 17, 12, 0, 0)
    day = pinned.strftime("%Y-%m-%d")

    class _PinnedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return pinned.replace(tzinfo=tz) if tz is not None else pinned

    monkeypatch.setattr(folder, "datetime", _PinnedClock)
    box = tmp_path / "u"
    write(box, "MANIFEST.md", f"built {day}\n")
    rows = [{"to": "MANIFEST.md", "verdict": "GENERATED"}]
    verdict, detail = folder.check_generated_carries_no_build_date(box, rows, day)
    assert verdict == "blind" and day in detail


def test_the_build_day_check_stops_on_a_day_clock(folder, tmp_path, capsys):
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    box = tmp_path / "u"
    write(box, "MANIFEST.md", f"built {today}\n")
    with pytest.raises(SystemExit):
        folder.check_generated_carries_no_build_date(
            box, [{"to": "MANIFEST.md", "verdict": "GENERATED"}], "1999-01-01")
    assert "check: generated-carries-no-build-date" in capsys.readouterr().err


# ── f015a0339345: a date inside a committed path is not the build's clock ──────
# A build at local 2 December, UTC 3 December, of a commit made on 2 December stopped at
# generated-carries-no-build-date on MANIFEST.md. Its only 3 December was the row listing a
# committed test fixture whose FILENAME carries that date, and tropo-image-manifest.json
# lists the same path and was next in line. The check read both inventories as text, so a
# committed name read as the build day. Everything here is invented; the real row is
# verified outside this file, because vault/tools ships and its suite runs in Studios that
# hold no such commit.
#
# THE BAR IS NARROW. Inside those two inventories only, a row is excused when its path
# carries the day AND the commit holds that very path with the very bytes the zip carries
# and the row states. Everything else that carries the day still stops: a Generated header,
# a path nothing backs, a changed row, and the day in any other GENERATED member.

COMMIT_DAY, BUILD_DAY = "2026-12-02", "2026-12-03"
DAY_CHECK = "generated-carries-no-build-date"
DATED = "vault/tools/tests/fixtures/invented/2026-12-03-standup-with-an-invented-person-0000000000aa.md"
DATED_TEXT = ("---\ntitle: Standup with an invented person\ndate: 2026-12-03\n---\n\n"
              "Notes nobody wrote, about a meeting that did not happen.\n")
UNDATED_SOURCE = "vault/templates/invented/standup.md"
INVENTORIES = ("MANIFEST.md", "tropo-image-manifest.json")

#: Each control makes ONE change to the release dated_release() builds, and names the file
#: the stop must name. Grouped by the three the task names, plus the members it does not.
DAY_CONTROLS = {
    # an injected Generated date header
    "generated-header-in-MANIFEST.md": "MANIFEST.md",
    "generated_utc-in-the-image-manifest": "tropo-image-manifest.json",
    # a date-bearing path that nothing backs
    "a-member-the-build-named-with-the-day": "MANIFEST.md",
    "a-dated-copy-of-an-undated-source": "MANIFEST.md",
    "a-row-for-a-path-the-zip-does-not-hold": "MANIFEST.md",
    "the-commit-does-not-hold-the-path": "MANIFEST.md",
    # a changed row
    "the-row-size-changed": "MANIFEST.md",
    "the-row-sha256-changed": "MANIFEST.md",
    "a-field-appended-to-the-row": "MANIFEST.md",
    "the-row-listed-twice": "MANIFEST.md",
    "the-build-rewrote-the-committed-file": "MANIFEST.md",
    "the-build-rewrote-the-committed-file-to-the-same-length": "MANIFEST.md",
    "the-packing-list-names-another-blob": "MANIFEST.md",
    "the-image-manifest-entry-sha256-changed": "tropo-image-manifest.json",
    "a-field-added-to-the-image-manifest-entry": "tropo-image-manifest.json",
    "a-duplicate-key-in-the-image-manifest": "tropo-image-manifest.json",
    # any other GENERATED member, even one carrying a backed row in MANIFEST.md's own form
    "another-generated-member-carries-the-row": "00-tropo-nav/inventory.md",
}

#: The step-5 checks this fixture does not build for. None of them reads a build day; the
#: packing-list check stays live, so the fixture's rows must agree with its zip.
STEP_5_STUBBED = ("check_no_absolute_paths", "check_version_everywhere", "check_python_floor",
                  "check_forward_targets", "check_shipped_tests_collect", "check_harness_agrees")


@pytest.fixture(scope="module")
def inventory_writers():
    """The build's own two inventory generators, so the fixture's manifests are in the
    shape that ships rather than a shape this file chose."""
    return _load("_rf_inventory_writers", "tropo-build-release.py")


def pin_the_split_clock(monkeypatch, folder):
    """Local 2 December 22:30, UTC 3 December 03:30: the hours the real stop ran in, when
    one clock the check reads is the commit's day and the other is not."""
    from datetime import datetime, timezone

    class _SplitClock(datetime):
        @classmethod
        def now(cls, tz=None):
            utc = datetime(2026, 12, 3, 3, 30, tzinfo=timezone.utc)
            return datetime(2026, 12, 2, 22, 30) if tz is None else utc.astimezone(tz)

    monkeypatch.setattr(folder, "datetime", _SplitClock)
    assert folder.datetime.now().strftime("%Y-%m-%d") == COMMIT_DAY
    assert folder.datetime.now(timezone.utc).strftime("%Y-%m-%d") == BUILD_DAY


def dated_release(tmp_path, folder, writers, control=None) -> dict:
    """Steps 2 to 4 in miniature: a real commit, its export by the program's own route, a
    box copied from it, both inventories written by the build's generators, the packing
    list from the box and the zip. `control` makes the one change it names, at the point
    a real build would make it."""
    import hashlib
    import json
    studio = tmp_path / "studio"
    write(studio, "README.md", "An invented studio.\n")
    write(studio, DATED, DATED_TEXT)
    write(studio, UNDATED_SOURCE, "Standup notes, undated.\n")
    init_repo(studio)
    git_run("add", "-A", cwd=studio)
    git_run("commit", "-m", "an invented release commit", cwd=studio)
    commit = git_run("rev-parse", "HEAD", cwd=studio).stdout.strip()
    commit_rows = _load("_rf_commit_rows_for_dates", "lib/commit_rows.py")
    export = commit_rows.export_commit(studio / ".git", commit, tmp_path / "export")
    blobs = {line.split("\t", 1)[1]: line.split()[2]
             for line in git_run("ls-tree", "-r", commit, cwd=studio).stdout.splitlines()}

    box, ledger = tmp_path / "box", {}

    def copy(source: str, to: str) -> None:
        member = box / to
        member.parent.mkdir(parents=True, exist_ok=True)
        member.write_bytes((export / source).read_bytes())
        ledger[str(member)] = (source, "SHIP-AS-IS", None)

    ship_rows = [{"from": "README.md", "to": "README.md", "verdict": "SHIP-AS-IS",
                  "git": blobs["README.md"]}]
    (box / "README.md").parent.mkdir(parents=True, exist_ok=True)
    (box / "README.md").write_bytes((export / "README.md").read_bytes())
    copy(DATED, DATED)
    if control == "a-member-the-build-named-with-the-day":
        write(box, "notes/2026-12-03-build-notes.md", "Written by the build.\n")
    if control == "a-dated-copy-of-an-undated-source":
        copy(UNDATED_SOURCE, "notes/2026-12-03-standup.md")
    if control == "the-build-rewrote-the-committed-file":
        (box / DATED).write_text(DATED_TEXT + "A line the build added.\n", encoding="utf-8")
    if control == "the-build-rewrote-the-committed-file-to-the-same-length":
        # Every size still agrees, so only comparing the bytes themselves can see this one.
        rewritten = DATED_TEXT.replace("Standup", "Sitdown")
        assert rewritten != DATED_TEXT and len(rewritten.encode()) == len(DATED_TEXT.encode())
        (box / DATED).write_text(rewritten, encoding="utf-8")

    writers.step_9_generate_manifest(str(box), "1.99.0")
    manifest = box / "MANIFEST.md"
    dated_row = next(line for line in manifest.read_text(encoding="utf-8").split("\n")
                     if DATED in line)
    if control == "another-generated-member-carries-the-row":
        # Written before the inventories are, as a build step would, so both list it.
        write(box, "00-tropo-nav/inventory.md", f"| Path | Size | SHA-256 |\n{dated_row}\n")
        writers.step_9_generate_manifest(str(box), "1.99.0")
    text = manifest.read_text(encoding="utf-8")
    other_sha = hashlib.sha256(b"other bytes").hexdigest()
    if control == "generated-header-in-MANIFEST.md":
        heading, rest = text.split("\n", 1)
        text = f"{heading}\n**Generated:** {BUILD_DAY} 03:30 UTC\n{rest}"
    if control == "a-row-for-a-path-the-zip-does-not-hold":
        text += f"| vault/tools/tests/fixtures/invented/2026-12-03-ghost.md | 11 | `{other_sha}` |\n"
    if control == "the-row-size-changed":
        size = len(DATED_TEXT.encode())
        text = text.replace(dated_row, dated_row.replace(f" | {size:,} | ", f" | {size + 1:,} | "))
    if control == "the-row-sha256-changed":
        text = text.replace(dated_row, re.sub(r"`[0-9a-f]{64}`", f"`{other_sha}`", dated_row))
    if control == "a-field-appended-to-the-row":
        text = text.replace(dated_row, f"{dated_row} {BUILD_DAY} |")
    if control == "the-row-listed-twice":
        text = text.replace(dated_row, f"{dated_row}\n{dated_row}")
    manifest.write_text(text, encoding="utf-8")

    writers.step_9d_emit_image_manifest(str(box), "1.99.0")
    image_path = box / "tropo-image-manifest.json"
    image = json.loads(image_path.read_text(encoding="utf-8"))
    if control == "generated_utc-in-the-image-manifest":
        image["generated_utc"] = f"{BUILD_DAY}T03:30:00Z"
    if control == "the-image-manifest-entry-sha256-changed":
        image["files"][DATED]["sha256"] = other_sha
    if control == "a-field-added-to-the-image-manifest-entry":
        image["files"][DATED]["generated"] = BUILD_DAY
    image_text = json.dumps(image, indent=1, sort_keys=True) + "\n"
    if control == "a-duplicate-key-in-the-image-manifest":
        # json.loads keeps the LAST of two equal keys, so the parsed manifest no longer
        # shows the day the bytes carry.
        image_text = image_text.replace("{\n", f'{{\n "schema": "{BUILD_DAY}",\n', 1)
    image_path.write_text(image_text, encoding="utf-8")

    rows = folder.packing_list_from_box(box, export, ship_rows, ledger, blobs)
    content = folder.digest_rows(box, rows)
    zip_path = tmp_path / "release" / "tropo-os-v1.99.0.zip"
    zip_path.parent.mkdir()
    folder.write_zip(box, rows, zip_path, {})
    if control == "the-commit-does-not-hold-the-path":
        (export / DATED).unlink()
    if control == "the-packing-list-names-another-blob":
        next(row for row in rows if row["to"] == DATED)["git"] = "0" * 40
    return {"zip": zip_path, "export": export, "rows": rows, "content": content,
            "commit": commit, "box": box}


def day_check(folder, built, tmp_path, monkeypatch, capsys) -> dict:
    """Step 5 as the build and --verify run it, on a copy unzipped from the zip, with the
    day check and the packing-list check live; the day check's entry, or the stop."""
    for name in STEP_5_STUBBED:
        monkeypatch.setattr(folder, name, lambda *args, **kwargs: "not built by this fixture")
    monkeypatch.setattr(folder, "check_candidate_gates", lambda *args, **kwargs: [])
    pin_the_split_clock(monkeypatch, folder)
    capsys.readouterr()
    try:
        checks = folder.run_checks(built["zip"], tmp_path / "check" / "tropo-os-v1.99.0",
                                   built["export"], built["rows"], built["content"], "1.99.0",
                                   built["commit"], COMMIT_DAY)
    except SystemExit:
        return {"verdict": "stop", "detail": capsys.readouterr().err}
    return next(check for check in checks if check["id"] == DAY_CHECK)


def test_a_committed_filename_carrying_the_build_day_is_not_a_clock(
        folder, inventory_writers, tmp_path, monkeypatch, capsys):
    """The stopped build, reproduced: the build day is in both inventories only as the
    committed fixture's path, so the day check passes and names the row it excused."""
    built = dated_release(tmp_path, folder, inventory_writers)
    for inventory in INVENTORIES:   # the premise, so a pass cannot be a fixture that lost it
        text = (built["box"] / inventory).read_text(encoding="utf-8")
        assert text.count(BUILD_DAY) == 1 and text.count(DATED) == 1, inventory
    outcome = day_check(folder, built, tmp_path, monkeypatch, capsys)
    assert outcome["verdict"] == "pass", (
        f"a committed path carrying {BUILD_DAY} stopped the build as if it were the build's "
        f"clock:\n{outcome['detail']}")
    assert DATED in outcome["detail"], "the proof names the inventory row it excused"


@pytest.mark.parametrize("control", sorted(DAY_CONTROLS))
def test_the_build_day_still_stops_wherever_the_commit_does_not_back_it(
        control, folder, inventory_writers, tmp_path, monkeypatch, capsys):
    """Every control stops, and on the file its one change touched: a stop that lands on an
    earlier file stopped for some other reason, which is not this control's evidence."""
    built = dated_release(tmp_path, folder, inventory_writers, control)
    outcome = day_check(folder, built, tmp_path, monkeypatch, capsys)
    assert outcome["verdict"] == "stop", f"{control} passed: {outcome['detail']}"
    assert f"check: {DAY_CHECK}\nfile: {DAY_CONTROLS[control]}\n" in outcome["detail"], (
        f"{control} stopped, but not on {DAY_CONTROLS[control]}:\n{outcome['detail']}")
    assert f"it carries the build day {BUILD_DAY}" in outcome["detail"]


def test_without_the_commit_no_inventory_row_is_excused(
        folder, inventory_writers, tmp_path, monkeypatch, capsys):
    """The backing is read from the commit the caller names, or not at all: the same
    backed release, checked with no export, stops exactly as it did before f015a0339345."""
    built = dated_release(tmp_path, folder, inventory_writers)
    unzipped = unzip_as(built["zip"], tmp_path / "check" / "tropo-os-v1.99.0")
    pin_the_split_clock(monkeypatch, folder)
    with pytest.raises(SystemExit):
        folder.check_generated_carries_no_build_date(unzipped, built["rows"], COMMIT_DAY)
    assert f"check: {DAY_CHECK}\nfile: MANIFEST.md\n" in capsys.readouterr().err


def test_verify_refuses_a_zip_the_proof_was_not_written_for(folder, tmp_path, capsys):
    import hashlib
    import json
    release = tmp_path / "v1.99.0"
    write(release, "tropo-os-v1.99.0.zip", "zip bytes")
    write(release, "packing-list.jsonl", "")
    proof = {"version": "1.99.0", "release_commit": "a" * 40,
             "zip_sha256": hashlib.sha256(b"other bytes").hexdigest(),
             "packing_list_sha256": hashlib.sha256(b"").hexdigest(),
             "content_sha256": "", "checks": []}
    write(release, "release-proof.json", json.dumps(proof))
    with pytest.raises(SystemExit):
        folder.verify(release, str(tmp_path / "no-repo"))
    assert "check: verify-zip-matches-proof" in capsys.readouterr().err


def test_tool_version_names_what_was_loaded_by_digest(folder):
    version = folder.tool_version()
    assert version["files"]["vault/tools/tropo-release-folder.py"] == hashlib_of(
        TOOLS / "tropo-release-folder.py")
    # What other tests in this process loaded varies with order, so assert the invariant:
    # every assembly tool is either hashed or named as not loaded, never both, never neither.
    for rel in folder.ASSEMBLY_TOOLS:
        assert (rel in version["files"]) != (rel in version["assembly_tools_not_loaded"]), rel
    for rel, digest in version["files"].items():
        assert digest == hashlib_of(TOOLS.parent.parent / rel), rel


def hashlib_of(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_a_loaded_tool_is_recorded_by_the_digest_of_its_bytes(folder):
    """The loader's record, not only the program's own: measured, a wrong digest written
    at load time stayed green until this test existed."""
    folder._load("_rf_ship_list_for_digest", TOOLS / "tropo-ship-list.py")
    assert folder.tool_version()["files"]["vault/tools/tropo-ship-list.py"] == hashlib_of(
        TOOLS / "tropo-ship-list.py")


# ── AC5, AC6, AC7: the whole program, run for real (talos-t82) ───────────────
# Each runs tropo-release-folder.py as a process against a BARE clone of this studio, so
# no working tree exists for it to read, FROM A STUDIO THAT HOLDS NOTHING BUT CODE: this
# checkout's vault/tools and .tropo/scripts copied under an otherwise empty .tropo/ and
# vault/. Run from inside the checkout instead, a stray read of studio content would still
# find the file and the test would stay green; measured (talos-t82), the program builds
# v1.98.0 from the code-only studio to the same content_sha256. A build takes minutes;
# AC5's build is AC6's first.
#
# NOT V198_COMMIT ITSELF ANY MORE (f0156dcd2699, argus-a203's round 2, R2-1). v1.98.0's commit
# carries the two argo-private test fixtures under vault/tools/tests/fixtures/d445af8b_verify/
# that shipped in every release until they were made synthetic, and today's builder, which
# this program runs against every commit, refuses to pack them at Step 10.0: truly, since
# those commits did ship private records. So these builds run on V198_COMMIT with exactly
# those two files replaced by today's synthetic ones, and a third change: v1.98.0's own
# tropo-build-candidate-box.py with its one mislabelled scope line saying what ships, as R2-2
# relabelled it on main (it states argo-private and ships; the builder refuses it too). That
# is a commit made inside the bare clone (v198_without_private_fixtures), which is v1.98.0 in
# every other byte.
#
# A fourth change (f0153da66646). The build runs the box's own self-test, and v1.98.0's validator
# aged a loop, a memory entry and a board definition as unfinished work: after 45 days the
# calendar alone turned this box red. Main stopped counting them; the fixture's validator gets
# the one line that says so.

V198_VALIDATOR = "vault/tools/tropo-validate.py"
V198_AGED_LINE = "    'pipeline-run', 'release-plan', 'roadmap',\n"
V198_NOT_WORK_LINE = "    'loop', 'memory', 'board-definition',\n"
V198_COMMIT = "ff7267cd495612189752834c913b1ea6fc364a44"
V198_PRIVATE_FIXTURES = ("vault/tools/tests/fixtures/d445af8b_verify/7b921d17.md",
                         "vault/tools/tests/fixtures/d445af8b_verify/a0521adf.md")
V198_MISLABELLED_TOOL = "vault/tools/tropo-build-candidate-box.py"
V198_ARTIFACTS = ["packing-list.jsonl", "release-proof.json", "suite-evidence.json",
                  "tropo-os-v1.98.0.zip"]


@pytest.fixture(scope="module")
def code_only_studio(tmp_path_factory):
    import shutil
    studio = tmp_path_factory.mktemp("code-only") / "studio"
    skip = shutil.ignore_patterns("__pycache__", ".pytest_cache")
    shutil.copytree(TOOLS, studio / "vault" / "tools", ignore=skip)
    shutil.copytree(TOOLS.parent.parent / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=skip)
    assert sorted(p.name for p in studio.iterdir()) == [".tropo", "vault"]
    assert [p.name for p in (studio / ".tropo").iterdir()] == ["scripts"]
    assert [p.name for p in (studio / "vault").iterdir()] == ["tools"]
    return studio


def run_program(studio, *args, tz="UTC", cwd):
    """Every real build in this file passes the suite-evidence opt-out (f015188cef9c): a
    fixture build must never start a full-suite capture of its own."""
    from git_env import scrubbed_env
    env = scrubbed_env()
    env["TZ"] = tz
    program = studio / "vault" / "tools" / "tropo-release-folder.py"
    return subprocess.run([sys.executable, str(program), *[str(a) for a in args],
                           "--no-suite-evidence", "--reason", "fixture"], env=env,
                          cwd=str(cwd), capture_output=True, text=True, timeout=1800)


@pytest.fixture(scope="module")
def bare_clone(tmp_path_factory):
    studio_git = git_run("rev-parse", "--git-common-dir", cwd=TOOLS).stdout.strip()
    target = tmp_path_factory.mktemp("bare") / "studio.git"
    git_run("clone", "--bare", "--shared", "--quiet", str(Path(TOOLS, studio_git).resolve()),
            str(target), cwd=target.parent)
    assert git_run("rev-parse", "--is-bare-repository", cwd=target).stdout.strip() == "true"
    return target


@pytest.fixture(scope="module")
def v198_without_private_fixtures(bare_clone):
    """V198_COMMIT with its two private fixtures replaced by today's synthetic ones, its
    mislabelled tool's one scope line relabelled and one line added to its validator, and no
    other change: the commit these builds run on (f0156dcd2699 R2-1, R2-2; f0153da66646).
    Asserted here, so a build that passes cannot be passing because it built something else."""
    commit = V198_COMMIT
    for rel in V198_PRIVATE_FIXTURES:
        assert "argo-private" in git_run("show", f"{V198_COMMIT}:{rel}", cwd=bare_clone).stdout, (
            f"fixture premise: {rel} is private at v1.98.0")
        synthetic = (TOOLS / "tests" / "fixtures" / "d445af8b_verify" / Path(rel).name).read_text(
            encoding="utf-8")
        assert "extraction_scope: ship" in synthetic, "fixture premise: today's is synthetic"
        commit = commit_on(bare_clone, commit, rel, synthetic,
                           message="f0156dcd2699 R2-1: v1.98.0 with its private fixtures synthetic")
    tool = git_run("show", f"{V198_COMMIT}:{V198_MISLABELLED_TOOL}", cwd=bare_clone).stdout
    assert tool.count("\nextraction_scope: argo-private\n") == 1, (
        "fixture premise: v1.98.0's tool states argo-private exactly once")
    commit = commit_on(bare_clone, commit, V198_MISLABELLED_TOOL,
                       tool.replace("\nextraction_scope: argo-private\n", "\nextraction_scope: ship\n"),
                       message="f0156dcd2699 R2-2: v1.98.0's candidate-box tool labelled as it ships")
    validator = git_run("show", f"{V198_COMMIT}:{V198_VALIDATOR}", cwd=bare_clone).stdout
    assert validator.count(V198_AGED_LINE) == 1, "fixture premise: v1.98.0 lists its non-work types once"
    commit = commit_on(bare_clone, commit, V198_VALIDATOR,
                       validator.replace(V198_AGED_LINE, V198_AGED_LINE + V198_NOT_WORK_LINE),
                       message="f0153da66646: v1.98.0's validator stops ageing definitions and memory")
    changed = git_run("diff", "--name-only", V198_COMMIT, commit, cwd=bare_clone).stdout.split()
    assert sorted(changed) == sorted(V198_PRIVATE_FIXTURES + (V198_MISLABELLED_TOOL, V198_VALIDATOR)), changed
    validator_diff = git_run("diff", "--unified=0", V198_COMMIT, commit, "--", V198_VALIDATOR,
                             cwd=bare_clone).stdout
    assert [line for line in validator_diff.splitlines()
            if line[:1] in "+-" and line[:3] not in ("+++", "---")] == [
        "+" + V198_NOT_WORK_LINE.rstrip("\n")], validator_diff
    tool_diff = git_run("diff", "--unified=0", V198_COMMIT, commit, "--", V198_MISLABELLED_TOOL,
                        cwd=bare_clone).stdout
    assert [line for line in tool_diff.splitlines() if line[:1] in "+-" and line[:3] not in ("+++", "---")] == [
        "-extraction_scope: argo-private", "+extraction_scope: ship"], tool_diff
    return commit


def watch_for_export_index(stop, seen):
    """Poll the scratch exports for an index file while a build runs (task f015063bf33c).

    The end state proves nothing here: the program deletes its scratch on exit, so an index
    derived and purged mid-run would leave a clean tree and a false green. The exports live
    at <tmp>/tropo-release-*/export and <tmp>/tropo-commit-rows-*, and the file is the one
    `derive_export_index` used to write.
    """
    import tempfile
    import time
    root = Path(tempfile.gettempdir())
    while not stop.is_set():
        for pattern in ("tropo-release-*/export/vault/00-index.jsonl",
                        "tropo-commit-rows-*/vault/00-index.jsonl",
                        "tropo-verify-*/export/vault/00-index.jsonl"):
            seen.extend(str(p) for p in root.glob(pattern))
        time.sleep(0.05)


@pytest.fixture(scope="module")
def utc_build(code_only_studio, bare_clone, v198_without_private_fixtures, tmp_path_factory):
    import threading
    releases = tmp_path_factory.mktemp("rel-utc")
    stop, seen = threading.Event(), []
    watcher = threading.Thread(target=watch_for_export_index, args=(stop, seen), daemon=True)
    watcher.start()
    try:
        proc = run_program(code_only_studio, "--commit", v198_without_private_fixtures,
                           "--version", "1.98.0", "--repo", bare_clone,
                           "--releases", releases, tz="UTC", cwd=releases)
    finally:
        stop.set()
        watcher.join(timeout=5)
    return proc, releases / "v1.98.0", sorted(set(seen))


def test_builds_against_bare_clone(utc_build, v198_without_private_fixtures):
    """AC5: from a studio holding only code, against a bare clone, v1.98.0 (its private
    fixtures made synthetic, R2-1) builds to its three artifacts; and the program's source
    names none of the inputs it may not read."""
    import json
    proc, folder_path, _index_sightings = utc_build
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-3000:]
    assert "stops: 0" in proc.stdout
    assert sorted(p.name for p in folder_path.iterdir()) == V198_ARTIFACTS
    proof = json.loads((folder_path / "release-proof.json").read_text())
    assert proof["release_commit"] == v198_without_private_fixtures and proof["version"] == "1.98.0"
    assert proof["tool_version"]["assembly_tools_not_loaded"] == []
    # Both manifests describe every shipped file, the report included: it is written after
    # the assembly stamps them, and an update delivers only what the image manifest lists
    # (Argus A182, bus evt_b51c083be28ac6fe_00000929).
    import zipfile
    with zipfile.ZipFile(folder_path / "tropo-os-v1.98.0.zip") as archive:
        image = json.loads(archive.read("tropo-image-manifest.json"))
        manifest = archive.read("MANIFEST.md").decode()
    assert "test-report.md" in image["files"]
    assert "| test-report.md |" in manifest
    # And every row both manifests carry matches the bytes that ship. Measured once: a
    # re-stamp left MANIFEST.md a row for the image manifest with a hash that went stale
    # when the image manifest was rewritten after it.
    import hashlib
    with zipfile.ZipFile(folder_path / "tropo-os-v1.98.0.zip") as archive:
        digest = {n: hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist()}
    manifest_rows = {line.split("|")[1].strip(): line.split("`")[1]
                     for line in manifest.splitlines()
                     if line.startswith("| ") and "`" in line and not line.startswith("| Path")}
    assert {n: h for n, h in manifest_rows.items() if digest.get(n) != h} == {}
    assert {n: e["sha256"] for n, e in image["files"].items()
            if digest.get(n) != e["sha256"]} == {}
    forbidden = re.compile(r"00-index|run\.jsonl|pipeline-runs|playbook-runs|vault/events|"
                           r"activation")
    hits = [line for line in (TOOLS / "tropo-release-folder.py").read_text().splitlines()
            if forbidden.search(line) and "in-box index rebuild (allowed)" not in line]
    assert hits == []


def test_no_index_was_ever_derived_under_the_export(utc_build):
    """Task f015063bf33c's real claim, and the END STATE CANNOT MAKE IT.

    The program deletes its scratch on exit, so an index derived and purged mid-run leaves
    a clean tree and a false green. `watch_for_export_index` polls for exactly that file
    while the build runs, and until now its sightings were collected and then dropped on
    the floor — three tests destructured them into `_index_sightings` and nothing ever
    looked. A watcher nobody asserts on is a thread that costs wall-clock and proves
    nothing, which is the same shape as a check with no caller.

    This is the assertion. The companion test below proves the watcher can see one at all,
    because an empty list from a blind watcher and an empty list from a clean run are the
    same value and only one of them is evidence. [talos-t84, 2026-09-18]
    """
    _proc, _folder_path, index_sightings = utc_build
    assert index_sightings == [], (
        "an index file appeared under a scratch export during the build: %s" % index_sightings)


def test_the_index_watcher_can_actually_see_one(tmp_path, monkeypatch):
    """The control for the test above: plant the file, watch it get caught.

    Without this, `index_sightings == []` is a claim about a thread that may never have
    matched anything — a negative control that has never been shown to fail. The watcher's
    globs are anchored at the system temp dir, so this points it at a private one and
    plants the exact path `derive_export_index` used to write.
    """
    import tempfile
    import threading
    import time
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    planted = tmp_path / "tropo-release-probe" / "export" / "vault" / "00-index.jsonl"
    planted.parent.mkdir(parents=True)
    planted.write_text('{"uid": "aaaaaaaa"}\n', encoding="utf-8")

    stop, seen = threading.Event(), []
    watcher = threading.Thread(target=watch_for_export_index, args=(stop, seen), daemon=True)
    watcher.start()
    try:
        deadline = time.time() + 5
        while time.time() < deadline and not seen:
            time.sleep(0.05)
    finally:
        stop.set()
        watcher.join(timeout=5)
    assert str(planted) in seen, (
        "the watcher did not see a planted index — its globs no longer match the path the "
        "program would write, so the sightings assertion above is proving nothing")


def test_reproducible_content(utc_build, code_only_studio, bare_clone,
                              v198_without_private_fixtures, tmp_path_factory):
    """AC6: two builds of one commit on two different calendar days give one packing list.

    The second build runs in a time zone whose date differs from UTC's at this moment,
    and the test asserts the dates differ: two builds on one date cannot see a day clock,
    and a test that cannot see what it names is green for nothing."""
    import json
    import zipfile
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    proc, first, _index_sightings = utc_build
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    other_tz = "Pacific/Kiritimati" if datetime.now(timezone.utc).hour >= 10 else "Pacific/Honolulu"
    assert (datetime.now(ZoneInfo(other_tz)).date()
            != datetime.now(timezone.utc).date()), "both builds would share one date"
    releases = tmp_path_factory.mktemp("rel-other-day")
    second_proc = run_program(code_only_studio, "--commit", v198_without_private_fixtures,
                              "--version", "1.98.0", "--repo", bare_clone,
                              "--releases", releases, tz=other_tz, cwd=releases)
    assert second_proc.returncode == 0, second_proc.stdout[-3000:] + second_proc.stderr[-3000:]
    second = releases / "v1.98.0"
    proofs = [json.loads((f / "release-proof.json").read_text()) for f in (first, second)]
    assert proofs[0]["content_sha256"] == proofs[1]["content_sha256"]
    assert (first / "packing-list.jsonl").read_bytes() == (second / "packing-list.jsonl").read_bytes()

    with zipfile.ZipFile(first / "tropo-os-v1.98.0.zip") as archive:
        names = set(archive.namelist())
        manifest = archive.read("MANIFEST.md").decode()
        image = json.loads(archive.read("tropo-image-manifest.json"))
        vendor = json.loads(archive.read("vault/vendor-refs-manifest.json"))
        everything = b"".join(archive.read(n) for n in archive.namelist())
    # The five clocks the spec names: three members carry no build time, two are absent.
    assert not any(line.startswith("Generated") or "**Generated" in line
                   for line in manifest.splitlines())
    assert "generated_utc" not in image
    assert "generated" not in vendor
    assert ".tropo-studio/shards/index-rebuild-run.json" not in names
    assert "vault/events/00-events.jsonl" not in names
    for proof in proofs:
        assert proof["built_at"].encode() not in everything, "built_at leaked into the zip"


def test_stop_names_check_file_cure(code_only_studio, bare_clone, v198_without_private_fixtures,
                                    tmp_path_factory):
    """AC7: a commit that ships a governed file carrying the builder's home path stops at
    the whole-zip private-data check, naming check, file and cure, with release-stop.json
    written and no proof. The known positive is proven first, and the build's own two
    exempt fixtures ride the same zip, so the stop naming ONLY the planted file is the
    proof they passed."""
    import json
    # Known positive first: the scanner fires on a home path and honours the marker.
    probe = tmp_path_factory.mktemp("known-positive") / "unzipped"
    write(probe, "vault/files/p.md", f"at {Path.home()}/x\n")
    write(probe, "vault/tools/tests/t.py", f"H = '{Path.home()}/x'  # portability:exempt\n")
    folder_module = _load("_rf_ac7", "tropo-release-folder.py")
    with pytest.raises(SystemExit):
        folder_module.check_no_absolute_paths(probe)
    (probe / "vault/files/p.md").unlink()
    folder_module.check_no_absolute_paths(probe)   # only the exempt line remains: passes

    planted = "vault/files/f0de7a11c0de.md"
    body = ("---\nuid: f0de7a11c0de\ntype: note\ntitle: Planted private path\n"
            "extraction_scope: ship\n---\n\n"
            f"The builder keeps notes at {Path.home()}/notes on this machine.\n")
    commit = commit_on(bare_clone, v198_without_private_fixtures, planted, body)

    releases = tmp_path_factory.mktemp("rel-stop")
    proc = run_program(code_only_studio, "--commit", commit, "--version", "1.98.0", "--repo",
                       bare_clone, "--releases", releases, cwd=releases)
    assert proc.returncode == 1, proc.stdout[-3000:] + proc.stderr[-3000:]
    assert "check: no-absolute-paths" in proc.stderr
    assert f"file: {planted}" in proc.stderr
    assert "cure: " in proc.stderr
    folder_path = releases / "v1.98.0"
    assert not (folder_path / "release-proof.json").exists()
    stop = json.loads((folder_path / "release-stop.json").read_text())
    assert (stop["check"], stop["file"]) == ("no-absolute-paths", planted)


def test_a_packed_private_record_is_a_recorded_stop(code_only_studio, bare_clone,
                                                    v198_without_private_fixtures,
                                                    tmp_path_factory):
    """f0156dcd2699 R2-3 (argus-a203): Step 10.0 refuses inside the assembly, before step 4
    makes the folder, and its refusal is written to release-stop.json like any other stop,
    so the zero-change leg names the real cause. The builder's own refusal, through this
    program, end to end."""
    import json
    planted = "vault/tools/tests/fixtures/planted/pp0000ff.md"
    body = ("---\nuid: pp0000ff\ntype: note\ntitle: A planted private record\n"
            "extraction_scope: argo-private\n---\n\n# planted\n")
    commit = commit_on(bare_clone, v198_without_private_fixtures, planted, body,
                       message="R2-3 fixture: a planted private record")
    releases = tmp_path_factory.mktemp("rel-private")
    proc = run_program(code_only_studio, "--commit", commit, "--version", "1.98.0", "--repo",
                       bare_clone, "--releases", releases, cwd=releases)
    assert proc.returncode == 1, proc.stdout[-3000:] + proc.stderr[-3000:]
    assert "check: no-private-record-packed" in proc.stderr
    assert f"file: {planted}" in proc.stderr
    assert "stops: 1" in proc.stdout
    folder_path = releases / "v1.98.0"
    assert sorted(p.name for p in folder_path.iterdir()) == ["release-stop.json"]
    stop = json.loads((folder_path / "release-stop.json").read_text())
    assert (stop["check"], stop["file"]) == ("no-private-record-packed", planted)


def commit_on(bare: Path, parent: str, rel: str, text: str,
              message: str = "AC7 fixture: a planted private path") -> str:
    """A commit adding one file on top of `parent`, built with plumbing inside the bare
    clone: no index file and no working tree, so nothing can redirect it elsewhere."""
    blob = git_run("hash-object", "-w", "--stdin", cwd=bare, input=text).stdout.strip()

    def with_entry(tree: str, parts: list, sha: str, mode: str, kind: str) -> str:
        entries = [line for line in git_run("ls-tree", tree, cwd=bare).stdout.splitlines()
                   if line.split("\t", 1)[1] != parts[0]]
        if len(parts) == 1:
            entries.append(f"{mode} {kind} {sha}\t{parts[0]}")
        else:
            existing = git_run("ls-tree", tree, parts[0], cwd=bare).stdout.split()
            child = existing[2] if existing else git_run(
                "mktree", cwd=bare, input="").stdout.strip()
            entries.append(f"040000 tree {with_entry(child, parts[1:], sha, mode, kind)}"
                           f"\t{parts[0]}")
        return git_run("mktree", cwd=bare, input="\n".join(entries) + "\n").stdout.strip()

    root = git_run("rev-parse", f"{parent}^{{tree}}", cwd=bare).stdout.strip()
    tree = with_entry(root, rel.split("/"), blob, "100644", "blob")
    return git_run("-c", "user.name=Fixture", "-c", "user.email=f@x.invalid", "commit-tree",
                   tree, "-p", parent, "-m", message, cwd=bare).stdout.strip()


def test_verify_re_derives_the_proof_from_the_commit(utc_build, code_only_studio, bare_clone):
    """--verify on AC5's folder: re-export release_commit, re-run every check on the zip,
    match the proof. Its first real run refused on the same zip the build had passed,
    because it prepared the export differently (derive_export_index is the cure)."""
    proc, folder_path, _index_sightings = utc_build
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    check = run_program(code_only_studio, "--verify", folder_path, "--repo", bare_clone,
                        cwd=folder_path.parent)
    assert check.returncode == 0, check.stdout[-3000:] + check.stderr[-3000:]
    assert "checks re-run on the zip match the proof" in check.stdout
    assert "stops: 0" in check.stdout


def test_a_plan_with_a_readable_filename_resolves_by_uid(folder, tmp_path):
    """Blocker row 1 of f015d9ab29ed: a plan minted with a readable filename was joined as
    vault/files/<uid>.md and not found. This program finds the plan by uid in the tree
    listing and confirms the uid in its front matter, so the filename is irrelevant."""
    root = tmp_path / "studio"
    write(root, "vault/files/the-v1-99-release-plan-f0150000plan.md",
          "---\nuid: f0150000plan\ntype: release-plan\nrelease_version: \"1.99.0\"\n"
          f"release_commit: {'b' * 40}\n---\n\nplan\n")
    init_repo(root)
    git_run("add", "-A", cwd=root)
    git_run("-c", "user.name=F", "-c", "user.email=f@x.invalid", "commit", "-m", "p", cwd=root)
    plan = folder.resolve_plan(root / ".git", "f0150000plan")
    assert plan["path"] == "vault/files/the-v1-99-release-plan-f0150000plan.md"
    assert plan["release_commit"] == "b" * 40


# ── row 13: the version stamp sites (talos-t82) ──────────────────────────────
# Metis G135 at AC8: a v1.98.0 rebuild shipped TROPO-CONTROL.md, concierge/activate.md and
# package.json with stale version strings, because step_8b ran nowhere on the new path and
# the version check read none of its sites. Argus A182's ruling: stamp from the commit's
# version.md inside the assembly; the check reads every site the stamp writes.

def stamped_box(tmp_path: Path, *, package_version="1.99.0") -> Path:
    box = stamped_export(tmp_path)   # version.md, CHANGELOG, briefing at 1.99.0
    write(box, "tropo-image-manifest.json", '{"version": "1.99.0"}')
    write(box, "MANIFEST.md", "# Tropo-OS v1.99.0 — Build Manifest\n")
    write(box, ".tropo/TROPO-CONTROL.md",
          'tropo_version: "1.99.0"\n| Tropo-OS version | 1.99.0 (see version.md) |\n')
    write(box, ".tropo/concierge/activate.md", "*Tropo Concierge | Tropo-OS v1.99.0*\n")
    write(box, "package.json", f'{{"name": "tropo", "version": "{package_version}"}}\n')
    return box


def test_every_stamp_site_naming_the_release_passes(folder, tmp_path):
    detail = folder.check_version_everywhere(stamped_box(tmp_path), "1.99.0")
    for site in (".tropo/TROPO-CONTROL.md", ".tropo/concierge/activate.md", "package.json"):
        assert site in detail


def test_a_stale_stamp_site_stops_naming_the_file(folder, tmp_path, capsys):
    """The AC8 finding exactly: package.json shipping the repo's 1.33.0."""
    with pytest.raises(SystemExit):
        folder.check_version_everywhere(stamped_box(tmp_path, package_version="1.33.0"),
                                        "1.99.0")
    err = capsys.readouterr().err
    assert "check: version-stamped" in err
    assert "file: package.json" in err and "1.33.0" in err


def test_a_version_that_only_prefixes_the_claim_does_not_pass(folder, tmp_path, capsys):
    """1.9.0 must not read as naming 1.9.0 inside 1.9.01; the match is bounded."""
    with pytest.raises(SystemExit):
        folder.check_version_everywhere(stamped_box(tmp_path, package_version="1.99.01"),
                                        "1.99.0")
    assert "file: package.json" in capsys.readouterr().err


def test_emit_box_stamps_versions_only_for_a_release(tmp_path):
    """The release folder passes release_version; the HEAD candidate lane passes nothing
    and its boxes must not change."""
    candidate = _load("_rf_candidate_for_stamp", "tropo-build-candidate-box.py")
    calls = []

    class Recorder:
        SHIP_ARTIFACT_CAPSULE_PATH = "unused"
        INDEX_PATH = "unused"

        def __getattr__(self, name):
            def step(*args, **kwargs):
                calls.append((name, args[1:] if len(args) > 1 else ()))
                return {} if name.startswith("step_9") else None
            return step

    for release_version, expected in ((None, False), ("1.99.0", True)):
        calls.clear()
        try:
            candidate.emit_box(Recorder(), tmp_path / "box", manifest_entries=[],
                               ship_entries=[], release_version=release_version)
        except (Exception, SystemExit):
            pass   # the recorder cannot satisfy every later step; the order up to 9b is what counts
        names = [name for name, _ in calls]
        assert ("step_8b_stamp_versions" in names) is expected, names
        if expected:
            assert ("step_8b_stamp_versions", ("1.99.0",)) in calls
            assert names.index("step_8b_stamp_versions") < names.index(
                "step_9b_regenerate_tropo_nav")


# ── the harness-report check reads the zip, not the tree (talos-t82) ─────────
# Measured on a v1.98.0 rebuild: the candidate gate build-release-harness re-runs the
# shipped harness on the unzipped tree BEFORE this check, rewriting test-report.md there,
# so a check that read "the shipped report" back from the tree compared the harness with
# itself and passed a report that differed from the one in the zip.

FAKE_HARNESS = """import argparse, pathlib
p = argparse.ArgumentParser(); p.add_argument('--release-dir'); a = p.parse_args()
root = pathlib.Path(a.release_dir)
(root / 'test-report.md').write_text('release_dir: ' + root.name + '\\n')
"""


def harness_zip(tmp_path: Path, report: str) -> Path:
    import zipfile
    zip_path = tmp_path / "release.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(".tropo/scripts/test-harness-check.py", FAKE_HARNESS)
        archive.writestr("test-report.md", report)
    return zip_path


def unzip_as(zip_path: Path, target: Path) -> Path:
    import zipfile
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(target)
    return target


def test_the_harness_report_agrees_when_the_folder_names_match(folder, tmp_path):
    zip_path = harness_zip(tmp_path, "release_dir: tropo-os-v1.99.0\n")
    tree = unzip_as(zip_path, tmp_path / "check" / "tropo-os-v1.99.0")
    assert "wrote the shipped report" in folder.check_harness_agrees(
        tree, zip_path, "1999-01-01")


def test_a_tree_report_rewritten_before_the_check_cannot_hide_a_difference(
        folder, tmp_path, capsys):
    """The false green exactly: an earlier step rewrote the tree's report to what a re-run
    would write, while the zip carries something else. The check must read the zip."""
    zip_path = harness_zip(tmp_path, "release_dir: box\n")
    tree = unzip_as(zip_path, tmp_path / "check" / "tropo-os-v1.99.0")
    (tree / "test-report.md").write_text("release_dir: tropo-os-v1.99.0\n")   # the gate's rewrite
    with pytest.raises(SystemExit):
        folder.check_harness_agrees(tree, zip_path, "1999-01-01")
    assert "check: harness-report-agrees" in capsys.readouterr().err
