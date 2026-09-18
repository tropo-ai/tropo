"""CommitRowSource.governed_uids asks the INDEX what archived means — task f015063bf33c.

THE DEFECT THIS PINS. `governed_uids()` documents itself as "the uids the CURRENT index
would carry at this commit". The index decides that with `index_surfaces.is_archive_record`,
the ADR-047 Layer-1 predicate, which ORs on the RAW status: archived when
`state == "archived"` OR `status == "superseded"`. `governed_uids()` asked
`CommitRowSource._is_archived` instead, which reads only the DERIVED `state` — and the state
derivation lets an explicit front-matter `state:` override a superseded status.

A record carrying BOTH `status: superseded` and `state: active` therefore went to the
archive surface in the index and stayed in `governed_uids()`. Eleven live records in this
Studio carry exactly that contradiction, so the set ran 4,234 against the index's 4,223.
The consequence is a false stop: `build-doc-currency` classifies tokens as governed uids
against this set, so a shipped instruction naming one of those eleven reads as "governed by
the source, absent from the box" and refuses a build that is fine. That is the same defect
`governed_uids()` was written to cure, one field over.

WHY THERE ARE TWO TESTS AND NOT ONE. `_is_archived` has two readers: this method, and the
SHIP SELECTION in `classify()`. Widening the shared predicate would have excluded those
eleven records from the box and moved `content_sha256` — a change to what ships, which is
Argus's call and not this method's. The second test is the one that pins the scoping: the
same contradictory record must still reach the ship list exactly as it did before. Without
it, a later hand could "simplify" the two predicates back into one and both halves of the
intent would be lost silently.

talos-t84, 2026-09-18, running down the residual talos-t83 left named but unexplained.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(TOOLS))
from git_env import git_run, init_repo  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


commit_rows = _load("_cr_under_test", TOOLS / "lib" / "commit_rows.py")
index_surfaces = _load("_is_under_test", TOOLS / "lib" / "index_surfaces.py")

#: The contradiction: a superseded record that also declares itself active. This is not a
#: hypothetical shape invented for the test — `13b0fdc9`, `9cd1c4c8` and nine others carry
#: it in this Studio today, which is how the defect was found.
SUPERSEDED_BUT_ACTIVE = """---
uid: {uid}
type: note
title: superseded but declaring itself active
status: superseded
state: active
extraction_scope: ship
---

Body.
"""

PLAIN_ACTIVE = """---
uid: {uid}
type: note
title: an ordinary current record
status: published
state: active
extraction_scope: ship
---

Body.
"""


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    """A repository holding one contradictory record and one ordinary one."""
    root = tmp_path_factory.mktemp("cr-archive-predicate")
    init_repo(root)
    files = root / "vault" / "files"
    files.mkdir(parents=True)
    (files / "aaaaaaaa.md").write_text(
        SUPERSEDED_BUT_ACTIVE.format(uid="aaaaaaaa"), encoding="utf-8")
    (files / "bbbbbbbb.md").write_text(
        PLAIN_ACTIVE.format(uid="bbbbbbbb"), encoding="utf-8")
    git_run("add", "-A", cwd=root)
    git_run("commit", "-m", "fixture", cwd=root)
    return root


def test_the_index_predicate_and_the_ship_predicate_disagree_on_this_record():
    """The premise, asserted rather than assumed: the two predicates really do differ.

    If this ever stops being true the other two tests below are proving nothing, and they
    would both stay green while saying so. Pin the disagreement itself.
    """
    record = {"uid": "aaaaaaaa", "status": "superseded", "state": "active"}
    assert index_surfaces.is_archive_record(record) is True
    assert commit_rows.CommitRowSource._is_archived(record) is False


def test_governed_uids_excludes_a_superseded_record_the_index_archives(repo):
    """The cure. The set is what the index carries, so it uses the index's own rule."""
    with commit_rows.CommitRowSource(str(repo / ".git"), "HEAD") as source:
        uids = source.governed_uids()
    assert "bbbbbbbb" in uids, "an ordinary current record must still be governed"
    assert "aaaaaaaa" not in uids, (
        "a record the index writes to 00-archive-index.jsonl is not in the current surface; "
        "governed_uids must ask index_surfaces.is_archive_record, not the ship rule")


def test_the_ship_selection_is_deliberately_left_alone(repo):
    """The scoping. `_is_archived` is also the ship rule, and that rule did NOT change.

    This is the test that stops a later 'simplification' from collapsing the two predicates:
    the same contradictory record must still be classified for the box exactly as before.
    Whether the ship list should treat a superseded status as archived is a question about
    what ships and moves content_sha256; it belongs to Argus, not to this change.
    """
    with commit_rows.CommitRowSource(str(repo / ".git"), "HEAD") as source:
        dispositions = {record["uid"]: verdict for record, verdict, _ in source.classify()}
    assert dispositions["aaaaaaaa"] != commit_rows.CommitRowSource.ARCHIVED, (
        "the ship selection must be unchanged by the governed-uid cure")
    assert dispositions["bbbbbbbb"] != commit_rows.CommitRowSource.ARCHIVED
