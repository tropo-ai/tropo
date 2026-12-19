"""Item 7, slice 6 (task f01566e2bc2a): the shipped readable-filenames default is ON, and it is the skeleton's file that says so.

The skeleton flag shipped `{"enabled": true}` with no `schema_version`, which the fail-closed reader reads as OFF: every
customer Studio built from it minted bare `<uid>.md` names while its own file said ON (found by MindBridge, September 2026).
Slice 6 adds `"schema_version": 1`. That alone flips the default for NEW Studios; an existing Studio's own copy is
never rewritten by anything here (proved in the item's upgrade evidence, `item7/default-flip-evidence.txt`, and pinned
below by the state-exclusion row).

    python3 -B -m pytest -q vault/tools/tests/test_default_flip_f01566e2bc2a.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

WORKTREE = Path(__file__).resolve().parents[3]
TOOLS = WORKTREE / "vault" / "tools"
SKELETON = WORKTREE / "vault" / "templates" / ".tropo-studio-skeleton" / "readable-filenames.json"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gp = _load("flip_governed_path", TOOLS / "lib" / "governed_path.py")


def test_the_shipped_skeleton_flag_reads_as_on():
    raw = json.loads(SKELETON.read_text(encoding="utf-8"))
    assert raw["enabled"] is True
    assert raw["schema_version"] == 1 and type(raw["schema_version"]) is int
    studio = SKELETON.parent / "_nowhere"  # the parser reads `<root>/.tropo-studio/readable-filenames.json`; stage that
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        folder = Path(root) / ".tropo-studio"
        folder.mkdir()
        (folder / "readable-filenames.json").write_bytes(SKELETON.read_bytes())
        state = gp.read_readable_flag(root)
    assert state.state == "on" and state.enabled is True, state
    assert gp.readable_flag_warning(state) is None, "a fresh Studio must not open with a warning"
    assert not studio.exists()


def test_the_skeleton_flag_keeps_its_note_and_is_the_only_flag_the_templates_carry():
    raw = json.loads(SKELETON.read_text(encoding="utf-8"))
    assert "3d430852" in raw["note"] and "schema_version" in raw["note"]
    found = sorted(p.relative_to(WORKTREE / "vault" / "templates").as_posix()
                   for p in (WORKTREE / "vault" / "templates").rglob("readable-filenames*.json"))
    assert found == [".tropo-studio-skeleton/readable-filenames.json"], found


def test_the_flag_is_a_file_an_upgrade_never_writes():
    """The flip alone would have flipped every upgraded Studio: the applier replaced the flag with the shipped one in
    every state (an owner's opt-out too, and a missing file was re-created). Item 7's upgrade evidence found it; the
    flag is now a file the box ships once and an update never replaces, deletes or creates."""
    pse = _load("flip_package_state_exclusions", TOOLS / "lib" / "package_state_exclusions.py")
    flag = ".tropo-studio/readable-filenames.json"
    assert flag in pse.STATE_FILES, "an upgrade would overwrite the owner's switch"
    reason = pse.why_excluded(flag)
    assert "never replaced or deleted" in reason and "tropo-readable-filenames.py" in reason, reason
