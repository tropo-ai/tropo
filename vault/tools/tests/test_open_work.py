"""lib/open_work — the one answer to "is this open work?".

Task f0154d5d9753. Every test here is written so it CHANGES VERDICT when the
mechanism it names is removed: a green suite over a blind predicate is worse
than no suite, and this Studio's failure record says so in three families.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib.open_work import (  # noqa: E402
    CLOSED_STATUSES,
    NOT_TERMINAL_DESPITE_LOOKING_SETTLED,
    is_closed,
    is_open,
)


# -- the defect this module was filed against -----------------------------

def test_archived_state_with_an_open_status_is_closed():
    """The measured defect: the archive gesture sets `state` and leaves
    `status` alone, so an archived design-brief still reads `status: design`.
    Reading status alone carried 63 archived records as open backlog."""
    assert is_closed({"status": "design", "state": "archived"}) is True
    assert is_open({"status": "design", "state": "archived"}) is False


def test_a_status_only_reader_would_get_this_wrong():
    """The control for the test above: a reader that consults ONLY `status`
    answers 'open' for the same record. If this ever stops being true, the
    defect is gone and the test above is no longer proving anything."""
    record = {"status": "design", "state": "archived"}
    status_only = record["status"] in CLOSED_STATUSES
    assert status_only is False          # what the broken readers saw
    assert is_closed(record) is True     # what the shared reader sees


# -- ruling 2: a missing state must never hide live work -------------------

def test_no_state_means_not_archived():
    assert is_closed({"status": "new"}) is False
    assert is_closed({}) is False
    assert is_open({"status": "draft"}) is True


def test_blank_and_whitespace_state_are_also_not_archived():
    for blank in ("", "   ", None):
        assert is_closed({"status": "new", "state": blank}) is False


# -- the 560 records the previous shared set mis-read as open --------------

@pytest.mark.parametrize("status", ["retired", "superseded", "shipped"])
def test_the_statuses_the_old_shared_set_missed_are_closed(status):
    """Measured 2026-09-18: roadmap's set counted 560 finished records as open
    -- 501 retired (agent generations), 42 superseded, 17 shipped releases."""
    assert is_closed({"status": status}) is True


def test_the_old_roadmap_set_is_the_control_for_that():
    """Removing these three from CLOSED_STATUSES returns the old wrong answer."""
    old_shared_set = {"closed", "done", "cancelled", "complete", "completed"}
    for status in ("retired", "superseded", "shipped"):
        assert status not in old_shared_set     # the old set genuinely missed it
        assert status in CLOSED_STATUSES        # and this module genuinely adds it


# -- the values that must NEVER be read as closed --------------------------

@pytest.mark.parametrize("status", sorted(NOT_TERMINAL_DESPITE_LOOKING_SETTLED))
def test_settled_looking_statuses_are_still_open_work(status):
    """`tropo-disposition.py` has a frozenset also called TERMINAL holding these.
    It is a different predicate -- "do not auto-disposition" -- applied to both
    fields. Merging it here would read a LOCKED dev-spec (work about to be built)
    and an EVERGREEN project (a long-lived home) as finished, and both would
    vanish from every board. This test is the wall against that merge."""
    assert is_closed({"status": status}) is False
    assert is_open({"status": status}) is True


def test_locked_and_evergreen_specifically_because_they_are_the_expensive_ones():
    assert is_open({"status": "locked"}) is True
    assert is_open({"status": "evergreen"}) is True


# -- shape ------------------------------------------------------------------

def test_archived_is_not_a_status_in_this_set():
    """Archival is `state`. A *status* of archived is the ADR-047 disease on
    ~314 records, and curing those is out of f0154d5d9753's scope."""
    assert "archived" not in CLOSED_STATUSES


def test_status_matching_ignores_case_and_surrounding_space():
    assert is_closed({"status": "  DONE  "}) is True
    assert is_closed({"state": " Archived "}) is True


def test_the_two_predicates_are_exact_complements():
    for record in ({}, {"status": "done"}, {"state": "archived"},
                   {"status": "locked"}, {"status": "new", "state": "active"}):
        assert is_open(record) is not is_closed(record)


# -- the first tool moved onto the shared reader ---------------------------
#
# Task item 3: "each with a test that changes verdict when the tool's private
# status set is put back."

def _studio_status_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "tropo_studio_status_under_test", TOOLS / "tropo-studio-status.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_studio_status_uses_the_shared_reader_not_a_private_set():
    module = _studio_status_module()
    from lib.open_work import is_closed as canonical
    assert module.is_closed is canonical


def test_studio_status_counts_an_archived_item_as_closed():
    """The defect this move cured: the tool read `status or state`, so an
    archived record carrying a live status was counted as OPEN work on a
    founder's board."""
    module = _studio_status_module()
    archived_but_live_status = {"type": "task", "status": "new", "state": "archived"}
    assert module.is_closed(archived_but_live_status) is True


def test_the_restored_private_set_is_the_control_and_it_goes_red():
    """Put the tool's old set and old read back, and the same record is OPEN.
    If this ever stops differing, the move cured nothing and the test above is
    no longer evidence."""
    old_private_set = {"done", "closed", "archived", "cancelled", "complete"}
    record = {"type": "task", "status": "new", "state": "archived"}

    old_answer = (record.get("status") or record.get("state") or "?") in old_private_set
    assert old_answer is False          # the tool's old verdict: OPEN (wrong)

    module = _studio_status_module()
    assert module.is_closed(record) is True   # the tool's new verdict: CLOSED


# -- tools two and three: the backlog board, and the backlog refresh -------

def test_render_backlog_board_now_sees_state():
    """The board's private set never consulted `state`, so an ARCHIVED record
    rendered "still open" on a board the founder reads."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "board_under_test", TOOLS / "tropo-render-backlog-board.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    index = {"u1": {"status": "design", "state": "archived", "title": "archived brief"}}
    assert module.live_status("u1", index)["live"].startswith("CLOSED")


def test_the_boards_old_private_set_is_the_control():
    """Restore the board's old set and old read — which ignored `state` — and
    the same archived record comes back "still open"."""
    old_private_set = {"done", "closed", "complete", "retired", "superseded"}
    record = {"status": "design", "state": "archived"}

    # The board's old line was: closed = status in <set>  -- `state` unread.
    old_verdict = record["status"] in old_private_set
    assert old_verdict is False          # the board said "still open" (wrong)
    assert is_closed(record) is True     # the shared reader says closed


def test_backlog_keeps_its_per_type_open_allowlist():
    """Not every private set is a copy. `tropo-backlog.py`'s OPEN map answers a
    genuinely different question — "which statuses mean open FOR THIS TYPE" —
    and the task's item 4 anticipates such sets legitimately remaining. If this
    ever becomes an import from open_work, that is a defect, not a cleanup."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "backlog_under_test", TOOLS / "tropo-backlog.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert isinstance(module.OPEN, dict)
    assert "dev-spec" in module.OPEN
    # and the terminal question is delegated, not duplicated
    from lib.open_work import is_closed as canonical
    assert module._is_closed is canonical
    assert not hasattr(module, "TERMINAL")


def test_disposition_keeps_a_different_set_under_a_name_that_cannot_be_merged():
    """`tropo-disposition.py`'s set answers "do not auto-disposition this" and holds
    `locked`; open work reads a locked record as OPEN. The two disagree on purpose.
    The set was named TERMINAL until 2026-09-19, which invited merging it into
    open_work; it is SETTLED now (f0154d5d9753 item 3, argus-a187). Control: put
    the old name back and the first assertion goes red."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "disposition_under_test", TOOLS / "tropo-disposition.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert not hasattr(module, "TERMINAL"), "the colliding name is back"
    assert "locked" in module.SETTLED
    assert is_open({"status": "locked"}) is True, "the two predicates must keep disagreeing"


def test_render_boards_counts_open_work_through_the_shared_reader():
    """81e168d6 (render-boards) hand-wrote open work as `state == "active" and status
    not in (done, cancelled, closed)`. Two wrong answers, both on a founder's board: a
    task with NO state vanished, and a `retired` task stayed open. Control: put the
    old condition back and both assertions below go red."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("render_boards_under_test", TOOLS / "81e168d6.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    index = {
        "p1": {"type": "project", "title": "Home"},
        "t1": {"type": "task", "title": "No state yet", "status": "active", "member_of": ["p1"]},
        "t2": {"type": "task", "title": "Retired one", "status": "retired", "state": "active",
               "member_of": ["p1"]},
        "t3": {"type": "task", "title": "Done one", "status": "done", "state": "active",
               "member_of": ["p1"]},
    }
    board = module.render_hello_tropo_board("p1", index["p1"], index)
    assert "- **Open / in-flight:** 1" in board
    assert "- **Completed:** 2" in board
    open_section = board.split("## Open Tasks", 1)[1].split("## ", 1)[0]
    assert "No state yet" in open_section and "Retired one" not in open_section


def test_the_systems_explorer_counts_open_work_through_the_shared_reader():
    """tropo-render-systems-explorer kept a private CLOSED set read on `status` only:
    an archived record still counted as open work, and `superseded` was open.
    Control: put the private set back and the count below goes from 1 to 3."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "systems_explorer_under_test", TOOLS / "tropo-render-systems-explorer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = [
        {"subsystem_hub": "h1", "type": "task", "status": "active", "state": "active"},
        {"subsystem_hub": "h1", "type": "dev-spec", "status": "superseded", "state": "active"},
        {"subsystem_hub": "h1", "type": "task", "status": "new", "state": "archived"},
    ]
    stats = module.subsystem_stats(rows, [{"uid": "h1"}])
    assert stats["h1"]["open_work"] == 1


def test_the_root_closure_check_reads_the_one_finished_set(tmp_path):
    """check_pipeline_root_terminal_closure warns on an activation root whose status is
    finished while its state is still active. Its private set missed `superseded` (and
    shipped, completed, ...), so such a root was never warned about. Control: put the
    private five-value set back and the superseded root goes quiet."""
    files = tmp_path / "vault" / "files"
    files.mkdir(parents=True)
    (files / "r1.md").write_text("---\nuid: r1\ntype: project\ntitle: \"Activation Root — x\"\n"
                                 "status: superseded\nstate: active\n---\n# r\n")
    (files / "r2.md").write_text("---\nuid: r2\ntype: project\ntitle: \"Activation Root — y\"\n"
                                 "status: active\nstate: active\n---\n# r\n")
    findings, roots, violations = _validator().check_pipeline_root_terminal_closure(tmp_path)
    assert (roots, violations) == (2, 1)
    assert "r1.md" in findings[0]


def _validator():
    import importlib.util
    spec = importlib.util.spec_from_file_location("validate_under_test", TOOLS / "tropo-validate.py")
    module = importlib.util.module_from_spec(spec)
    saved = sys.argv
    sys.argv = ["tropo-validate.py"]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = saved
    return module


def test_the_validator_counts_records_without_state(tmp_path):
    """f0154d5d9753 item 2: the population with no `state` is COUNTED so it can be
    seen shrinking. Colliding state: 'every record has a state' and 'the counter
    read nothing' would both print zero, so the fixture has one of each kind."""
    files = tmp_path / "vault" / "files"
    files.mkdir(parents=True)
    (files / "a.md").write_text("---\nuid: a\ntype: task\nstatus: new\nstate: active\n---\n# a\n")
    (files / "b.md").write_text("---\nuid: b\ntype: note\nstatus: done\n---\n# b\n")
    (files / "c.md").write_text("no front matter at all\n")
    read, missing, top = _validator().count_records_without_state(tmp_path)
    assert (read, missing) == (2, 1)
    assert top == [("note", 1)]


def test_the_count_is_never_a_gate():
    """The section prints WARN and must never touch the failure tally, including when
    the counter crashes (f015eb797361: everything that is not structural warns)."""
    source = (TOOLS / "tropo-validate.py").read_text(encoding="utf-8")
    start = source.index("# --- f0154d5d9753 item 2: records with no `state`")
    block = source[start:source.index("# --- v1.79 S1 Gauntlet", start)]
    assert "total_fails" not in block
