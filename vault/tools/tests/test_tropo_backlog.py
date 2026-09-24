"""tropo-backlog refresh: NEW, CHANGED and GONE each change verdict when their cause is present.

The tool ships to every Studio by the explicit FILE row in b2e7d4a9 (f015c2cefa04, argus-a194) and takes
no default ledger: every test here passes its fixture ledger uid explicitly. The skip guard below stays,
so a tree that does not carry the tool skips at collection instead of failing to import: the v1.99.0
build stopped once on exactly that shape (a shipped test reading a file the box does not carry).
metis-g136, 2026-09-18. This module is pytest; the box runs test_backlog_refresh_portable.py (unittest).
"""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tropo-backlog.py"
if not TOOL.is_file():
    pytest.skip("tropo-backlog.py does not ship; nothing to test in this tree", allow_module_level=True)

spec = importlib.util.spec_from_file_location("tropo_backlog_under_test", TOOL)
backlog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backlog)

LEDGER_UID = "f015aaaaaaaa"


def make_studio(tmp_path: Path, ledger_rows, groomed_at, index_rows) -> Path:
    files = tmp_path / "vault" / "files"
    files.mkdir(parents=True)
    body = [f"---\nuid: '{LEDGER_UID}'\ngroomed_at: '{groomed_at}'\n---\n", "# Ledger\n",
            "## Summary\n", "| [f015ffffffff](x.md) | summary rows are not themes |\n",
            "## Theme One\n", "| Record | What |", "|---|---|"]
    body += [f"| [{u}]({u}.md) | something |" for u in ledger_rows]
    (files / f"studio-backlog-ledger-{LEDGER_UID}.md").write_text("\n".join(body) + "\n")
    con = sqlite3.connect(str(tmp_path / "vault" / "00-index.sqlite"))
    # The real index carries BOTH lifecycle fields. The first fixture had no `state` column, so the
    # tests were green over a tool that could not see an archived record (metis-g137, 2026-09-18).
    # A five-field row means state 'active'; a six-field row names its state last.
    con.execute("CREATE TABLE entries (uid TEXT, type TEXT, status TEXT, title TEXT, modified TEXT, "
                "state TEXT)")
    con.executemany("INSERT INTO entries VALUES (?,?,?,?,?,?)",
                    [r if len(r) == 6 else (*r, "active") for r in index_rows])
    con.commit()
    con.close()
    return tmp_path


def test_a_fresh_groom_reports_nothing(tmp_path):
    root = make_studio(tmp_path, ["f01500000001"], "2026-09-18",
                       [("f01500000001", "task", "new", "a", "2026-09-17")])
    rep = backlog.refresh(root, LEDGER_UID)
    assert (len(rep["new"]), len(rep["changed"]), len(rep["gone"])) == (0, 0, 0)
    assert rep["ledger_rows"] == 1  # the Summary section's row is not counted as a ledger row


def test_an_open_record_missing_from_the_ledger_is_new(tmp_path):
    root = make_studio(tmp_path, ["f01500000001"], "2026-09-18",
                       [("f01500000001", "task", "new", "a", "2026-09-17"),
                        ("f01500000002", "design-brief", "design", "b", "2026-09-19"),
                        ("f01500000003", "task", "done", "closed ones are not new", "2026-09-19")])
    rep = backlog.refresh(root, LEDGER_UID)
    assert [r["uid"] for r in rep["new"]] == ["f01500000002"]


def test_a_record_edited_after_the_groom_is_changed(tmp_path):
    root = make_studio(tmp_path, ["f01500000001"], "2026-09-18",
                       [("f01500000001", "task", "active", "a", "2026-09-20")])
    rep = backlog.refresh(root, LEDGER_UID)
    assert [r["uid"] for r in rep["changed"]] == ["f01500000001"]


def test_a_closed_or_missing_record_is_gone(tmp_path):
    root = make_studio(tmp_path, ["f01500000001", "f01500000009"], "2026-09-18",
                       [("f01500000001", "task", "closed", "a", "2026-09-17")])
    rep = backlog.refresh(root, LEDGER_UID)
    assert sorted(r["uid"] for r in rep["gone"]) == ["f01500000001", "f01500000009"]


def test_an_archived_record_with_an_open_status_is_not_new(tmp_path):
    # tropo-archive.py flips `state` and leaves `status` alone: an archived brief still reads 'design'.
    root = make_studio(tmp_path, ["f01500000001"], "2026-09-18",
                       [("f01500000001", "task", "new", "a", "2026-09-17"),
                        ("f01500000004", "design-brief", "design", "archived in July", "2026-07-03",
                         "archived")])
    rep = backlog.refresh(root, LEDGER_UID)
    assert rep["new"] == []


def test_a_ledger_row_archived_at_source_is_gone(tmp_path):
    root = make_studio(tmp_path, ["f01500000001", "f01500000005"], "2026-09-18",
                       [("f01500000001", "task", "new", "a", "2026-09-17"),
                        ("f01500000005", "design-spec", "design", "superseded", "2026-09-17",
                         "archived")])
    rep = backlog.refresh(root, LEDGER_UID)
    assert [r["uid"] for r in rep["gone"]] == ["f01500000005"]
    assert "archived" in rep["gone"][0]["status"]  # the report says why it is gone


def test_a_ledger_with_no_rows_refuses_rather_than_reporting_clean(tmp_path):
    root = make_studio(tmp_path, [], "2026-09-18", [])
    with pytest.raises(SystemExit):
        backlog.refresh(root, LEDGER_UID)


# f0151a081aa3 (metis-g140, 2026-09-19): three classes of open work were outside the population,
# so the ledger and v1.100's ship gate 4 undercounted (measured: 20 test-specs, 11 locked dev-specs,
# 1 task in `verify`, 2 in `accepted`). Each row below is one such record; the control is the
# removal of its class from OPEN, which must drop the NEW count by exactly that class's size.
# A class whose removal changes nothing was never in the population.
WIDENED = [
    ("f01500000011", "test-spec", "draft", "a draft test-spec travels with its dev-spec", "2026-09-19"),
    ("f01500000012", "test-spec", "active", "an active test-spec is open until done", "2026-09-19"),
    ("f01500000013", "dev-spec", "locked", "locked is open until the close flips it", "2026-09-19"),
    ("f01500000014", "task", "verify", "waiting on a non-author is open work", "2026-09-19"),
    ("f01500000015", "task", "accepted", "the lifecycle machine's own non-terminal state", "2026-09-19"),
]
NOT_WIDENED = [
    ("f01500000021", "test-spec", "done", "a done test-spec is not open", "2026-09-19"),
    ("f01500000022", "dev-spec", "done", "a done dev-spec is not open", "2026-09-19"),
]


def test_the_widened_classes_are_open_and_done_ones_are_not(tmp_path):
    root = make_studio(tmp_path, ["f01500000001"], "2026-09-18",
                       [("f01500000001", "task", "new", "a", "2026-09-17")] + WIDENED + NOT_WIDENED)
    rep = backlog.refresh(root, LEDGER_UID)
    assert sorted(r["uid"] for r in rep["new"]) == sorted(u for u, *_ in WIDENED)


@pytest.mark.parametrize("typ,status,expected_drop", [
    ("test-spec", None, 2),        # the whole type removed: both test-spec rows vanish
    ("dev-spec", "locked", 1),
    ("task", "verify", 1),
    ("task", "accepted", 1),
])
def test_removing_a_widened_class_drops_new_by_exactly_its_size(tmp_path, monkeypatch, typ, status,
                                                                expected_drop):
    root = make_studio(tmp_path, ["f01500000001"], "2026-09-18",
                       [("f01500000001", "task", "new", "a", "2026-09-17")] + WIDENED + NOT_WIDENED)
    before = len(backlog.refresh(root, LEDGER_UID)["new"])
    narrowed = dict(backlog.OPEN)
    if status is None:
        narrowed.pop(typ)
    else:
        narrowed[typ] = tuple(s for s in narrowed[typ] if s != status)
    monkeypatch.setattr(backlog, "OPEN", narrowed)
    after = len(backlog.refresh(root, LEDGER_UID)["new"])
    assert before - after == expected_drop, (typ, status, before, after)
