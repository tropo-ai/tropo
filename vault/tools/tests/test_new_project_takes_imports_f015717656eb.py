"""f015717656eb (v1.106 item 12): a project made with `tropo-project.py new` takes imported files the same day.

Mo, 10 December: the batch importer refused it as identity-inconsistent, because the project's folder marker was
"registered to None". The record `new` writes carries its folder as `original_path`; the folder tool already reads that
when `folder_marker_path` is absent, and so does the importer now, so projects already made need no migration.

    python3 -B -m pytest vault/tools/tests/test_new_project_takes_imports_f015717656eb.py
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_project_bring_f015aed07f0d as bring  # noqa: E402  (its disposable Studio and command runner)
from lib import import_manifest  # noqa: E402


def test_a_project_made_with_new_takes_a_batch_import():
    fixture = bring._studio(capsules=True)
    try:
        root = Path(fixture.root)
        made = bring.cli(root, "new", "Quiet Fair")
        assert made.returncode == 0, made.stdout + made.stderr
        shutil.copytree(TOOLS, root / "vault" / "tools", dirs_exist_ok=True,       # the fixture carries the intake tools only
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.copytree(TOOLS.parents[1] / ".tropo" / "scripts", root / ".tropo" / "scripts", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        home = next(p for p in (root / "projects").iterdir() if "quiet" in p.name.lower())
        rel = home.relative_to(root).as_posix()
        assert (home / ".tropo-studio" / ".tropo-folder.md").is_file(), "premise: `new` writes the folder's marker"
        (home / "quote.txt").write_text("A supplier quote.\n", encoding="utf-8")
        manifest = root.parent / "batch.yaml"
        manifest.write_text(
            "batch:\n  run: item12\n  owner: researcher\n  scope: argo-private\nfiles:\n"
            f"  - source: {rel}/quote.txt\n    sha256: {hashlib.sha256((home / 'quote.txt').read_bytes()).hexdigest()}\n"
            "    description: a supplier quote\n", encoding="utf-8")
        planned = subprocess.run([sys.executable, "-B", str(root / "vault" / "tools" / "tropo-import-batch.py"), "plan",
                                  str(manifest)], cwd=str(root), capture_output=True, text=True, timeout=600)
        assert "identity-inconsistent" not in planned.stdout + planned.stderr, planned.stdout + planned.stderr
        assert planned.returncode == 0, planned.stdout + planned.stderr
    finally:
        fixture.doCleanups()


def test_the_fallback_reads_only_the_folder_the_record_names():
    """It must not turn every unregistered marker into a match: another folder, or a marker path that says otherwise,
    still disagrees."""
    front = {"member_of": ["aaaa0000"]}
    base = {"type": "project", "member_of": ["aaaa0000"], "original_path": "projects/a"}
    assert import_manifest._disagreements("folder", "projects/a", front, base) == []
    for row in (dict(base, original_path="projects/b"),
                dict(base, folder_marker_path="projects/b/.tropo-studio/.tropo-folder.md")):
        assert import_manifest._disagreements("folder", "projects/a", front, row), row
