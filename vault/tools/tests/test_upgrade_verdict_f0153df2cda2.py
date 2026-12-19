"""f0153df2cda2 findings 1-3 (v1.106 item 3): a healthy upgrade does not say FAIL, a real fault does and is named, and
Obsidian may stay open. Argus A228, evt_b51c083be28ac6fe_00004115.

The two places that decide: the SUBSTRATE primitive reading `tropo-test --json`, and the live-file comparison. The
instrument is stood in; the owner files and inventories are real shapes. Proposed interface, under review: the JSON
carries `failures`, one record per failing finding, `{"check", "path", "owner_file", "cause", "message"}`, uncapped.

    python3 -B -m pytest vault/tools/tests/test_upgrade_verdict_f0153df2cda2.py
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import post_upgrade_diagnostic as pud  # noqa: E402
from lib import root_guidance  # noqa: E402

OLD_LINE = root_guidance.KNOWN_OLD_TRIGGERS[0]
TRIGGER = "compact-continue-trigger"


def owner(path, cause="trigger-line-differs"):
    return {"check": TRIGGER, "kind": "finding", "path": path, "owner_file": True, "cause": cause,
            "message": f"[FAIL] {path} does not carry the canonical trigger verbatim"}


def count_line(n=1):
    """The section's own count line, which the validator counts as a failure too."""
    return {"check": TRIGGER, "kind": "summary", "path": None, "owner_file": False, "cause": "section-count", "count": n,
            "message": f"[FAIL] 26 surface(s) checked; {n} trigger defect(s) detected"}


def fault(path="vault/files/aaaa00000001.md", check="index-union"):
    return {"check": check, "kind": "finding", "path": path, "owner_file": False, "cause": "invalid",
            "message": f"[ERROR] {path} is invalid"}


class _Child:
    """Stands in for the run context: `tropo-test --json` answers `payload`; the copy holds the owner files."""

    def __init__(self, copy: Path, payload: dict):
        self.copy, self.payload = copy, payload

    def run(self, script, args, primitive, label=""):
        return {"label": script, "argv": [sys.executable, "-B", f"vault/tools/{script}"], "exit": 2,
                "timed_out": False, "absent": False, "seconds": 0.0, "stdout": json.dumps(self.payload),
                "stderr": "", "stdout_sha256": "", "stderr_sha256": ""}


def substrate(tmp_path, failures, files=None, *, failed=None):
    for name, body in (files if files is not None else {"CLAUDE.md": "> " + OLD_LINE + "\n"}).items():
        (tmp_path / name).write_text(body, encoding="utf-8")
    payload = {"verdict": "red", "validator_passed": 100, "validator_warnings": 0,
               "validator_failed": failed if failed is not None else max(1, len(failures or []))}
    if failures is not None:
        payload["failures"] = failures
    return pud.substrate(_Child(tmp_path, payload))


def paths(entries):
    return [entry["path"] for entry in entries or []]


# Finding 1: an owner file the upgrade never writes is waiting for its owner, and that is not a failed upgrade.

def test_owner_edits_that_are_due_pass_and_are_listed(tmp_path):
    got = substrate(tmp_path, [count_line(), owner("CLAUDE.md")])  # two counted lines, one fault
    assert got["verdict"] == pud.PASS, got["detail"]
    assert paths(got.get("owner_edits")) == ["CLAUDE.md"] and not got.get("manual_review")
    assert "owner edits waiting" in got["detail"].lower()


def test_a_line_the_owner_rewrote_is_manual_review_not_a_pending_edit(tmp_path):
    got = substrate(tmp_path, [count_line(), owner("CLAUDE.md")], {"CLAUDE.md": "> My own words about compaction.\n"})
    assert got["verdict"] == pud.PASS, got["detail"]  # OPEN QUESTION for Argus: pass, or its own verdict?
    assert paths(got.get("manual_review")) == ["CLAUDE.md"] and not got.get("owner_edits")


@pytest.mark.parametrize("record", [owner("CLAUDE.md", "missing"), owner("CLAUDE.md", "unreadable")])
def test_a_missing_or_unreadable_owner_file_is_not_drift_and_fails(tmp_path, record):
    got = substrate(tmp_path, [count_line(), record], {})
    assert got["verdict"] == pud.FAIL and "1 failing: CLAUDE.md" in got["detail"], got["detail"]  # named once


def test_a_real_fault_beside_owner_edits_fails_and_is_named(tmp_path):
    got = substrate(tmp_path, [count_line(), owner("CLAUDE.md"), fault()])
    assert got["verdict"] == pud.FAIL, got["detail"]
    assert "index-union" in got["detail"] and "vault/files/aaaa00000001.md" in got["detail"], got["detail"]


def test_a_real_fault_listed_twenty_first_still_fails_and_is_named(tmp_path):
    many = {f"note{n:02d}.md": "> " + OLD_LINE + "\n" for n in range(20)}
    got = substrate(tmp_path, [count_line(20)] + [owner(name) for name in many] + [fault()], many)
    assert got["verdict"] == pud.FAIL, got["detail"]
    assert "vault/files/aaaa00000001.md" in got["detail"], "the fault was lost to a cap: " + got["detail"]


def test_fewer_records_than_counted_failures_excuse_nothing(tmp_path):
    got = substrate(tmp_path, [count_line(), owner("CLAUDE.md")], failed=3)  # one was counted and not reported
    assert got["verdict"] == pud.FAIL and "not reported completely" in got["detail"], got["detail"]


@pytest.mark.parametrize("broken", [{"check": None}, {"kind": "note"}, {"owner_file": "yes"}, {"cause": None},
                                    {"path": 7}, {"message": None}])
def test_a_malformed_record_excuses_nothing(tmp_path, broken):
    got = substrate(tmp_path, [count_line(), {**owner("CLAUDE.md"), **broken}])
    assert got["verdict"] == pud.FAIL, got["detail"]


@pytest.mark.parametrize("record", [
    owner("CLAUDE.md", "linked"), {**owner("CLAUDE.md"), "owner_file": False},
    {**owner("CLAUDE.md"), "check": "some-other-check"}, owner("../CLAUDE.md"), owner("/etc/hosts")])
def test_only_owner_drift_is_excused(tmp_path, record):
    # Another check's record comes with no trigger count line, so nothing but `_owner_drift` can refuse it.
    got = substrate(tmp_path, [count_line(), record] if record["check"] == TRIGGER else [record])
    assert got["verdict"] == pud.FAIL and not got.get("owner_edits"), got["detail"]


def test_a_linked_owner_file_is_not_followed_to_qualify(tmp_path):
    (tmp_path / "elsewhere.md").write_text("> " + OLD_LINE + "\n", encoding="utf-8")
    (tmp_path / "CLAUDE.md").symlink_to(tmp_path / "elsewhere.md")
    got = substrate(tmp_path, [count_line(), owner("CLAUDE.md")], {})  # claims drift; the file is a link
    assert got["verdict"] == pud.FAIL and not got.get("owner_edits") and not got.get("manual_review"), got["detail"]


def test_a_settings_file_that_does_not_parse_is_not_excused(tmp_path):
    got = substrate(tmp_path, [count_line(), owner(".claude.json")], {".claude.json": "{ not json"})
    assert got["verdict"] == pud.FAIL, got["detail"]


def test_a_count_line_with_no_finding_behind_it_is_not_excused(tmp_path):
    got = substrate(tmp_path, [count_line()])
    assert got["verdict"] == pud.FAIL and f"[{TRIGGER}]" in got["detail"], got["detail"]  # and the check is named


def test_unclassified_failures_are_named_by_what_they_said(tmp_path):
    other = {"check": "unclassified", "kind": "finding", "path": None, "owner_file": False, "cause": "unclassified",
             "message": "[FAIL] blocked-task parity differs across the two index surfaces"}
    got = substrate(tmp_path, [count_line(), owner("CLAUDE.md"), other])
    assert got["verdict"] == pud.FAIL and "blocked-task parity differs" in got["detail"], got["detail"]
    assert [e["path"] for e in got["owner_edits"]] == ["CLAUDE.md"]


def test_a_red_answer_with_no_records_still_fails(tmp_path):
    got = substrate(tmp_path, None)  # an older tropo-test: nothing proves what failed, so nothing is excused
    assert got["verdict"] == pud.FAIL


# Argus A228, evt_b51c083be28ac6fe_00004122: a pass needs drift that was proved, and counts that add up.

def test_a_red_answer_with_nothing_reported_excuses_nothing(tmp_path):
    got = substrate(tmp_path, [], failed=0)
    assert got["verdict"] == pud.FAIL and "no failing check was reported" in got["detail"], got["detail"]


@pytest.mark.parametrize("records", [
    [count_line(2), owner("CLAUDE.md")],                       # one counted defect was never reported
    [count_line(1), owner("CLAUDE.md"), owner("AGENTS.md")],   # more reported than counted
    [owner("CLAUDE.md")],                                      # no count line at all
    [count_line(), count_line(), owner("CLAUDE.md")]])         # two count lines
def test_a_trigger_count_that_does_not_add_up_excuses_nothing(tmp_path, records):
    got = substrate(tmp_path, records, {name: "> " + OLD_LINE + "\n" for name in ("CLAUDE.md", "AGENTS.md")})
    assert got["verdict"] == pud.FAIL and "do not add up" in got["detail"], got["detail"]


@pytest.mark.parametrize("count", [None, "1", True])
def test_a_count_line_without_a_whole_number_excuses_nothing(tmp_path, count):
    got = substrate(tmp_path, [{**count_line(), "count": count}, owner("CLAUDE.md")])
    assert got["verdict"] == pud.FAIL and "not reported completely" in got["detail"], got["detail"]


def test_findings_cut_from_the_printout_are_counted_too(tmp_path):
    many = {f"note{n:02d}.md": "> " + OLD_LINE + "\n" for n in range(25)}
    records = [owner(name) for name in many]
    records[20:] = [{**record, "printed": False} for record in records[20:]]
    got = substrate(tmp_path, [count_line(25)] + records, many, failed=21)
    assert got["verdict"] == pud.PASS and len(got["owner_edits"]) == 25, got["detail"]


def test_one_path_said_twice_is_named_once_and_both_messages_are_kept(tmp_path):
    again = {**fault(), "message": "[ERROR] vault/files/aaaa00000001.md has no uid"}
    got = substrate(tmp_path, [fault(), again])
    assert got["detail"].count("vault/files/aaaa00000001.md") == 1 and "1 failing" in got["detail"], got["detail"]
    assert got["failing"] == [{"check": "index-union", "path": "vault/files/aaaa00000001.md",
                               "messages": [fault()["message"], again["message"]]}]


def test_two_failures_of_one_check_with_no_path_stay_two(tmp_path):
    said = [{**fault(None, "boot-guidance"), "message": f"[FAIL] {words}"} for words in ("one thing", "another thing")]
    got = substrate(tmp_path, said)
    assert "2 failing" in got["detail"] and "one thing" in got["detail"] and "another thing" in got["detail"]


def test_the_receipt_keeps_every_failing_check_past_the_named_twenty(tmp_path):
    got = substrate(tmp_path, [fault(f"vault/files/{n:012d}.md") for n in range(25)])
    assert "25 failing" in got["detail"] and "and 5 more" in got["detail"], got["detail"]
    assert [entry["path"] for entry in got["failing"]] == [f"vault/files/{n:012d}.md" for n in range(25)]


# Finding 2: a FAIL names each unique failing check once.

def test_each_failing_check_is_named_once(tmp_path):
    got = substrate(tmp_path, [fault(), fault()])  # the same finding, counted twice
    assert got["verdict"] == pud.FAIL and got["detail"].count("index-union") == 1, got["detail"]


def load(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_under_test", TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_health_check_command_carries_the_records_the_validator_wrote(tmp_path, monkeypatch, capsys):
    """The wiring: `tropo-test --json` asks the validator for its records and puts them in its JSON."""
    tool = load("tropo-test")
    (tmp_path / ".tropo").mkdir()

    def validator(studio_root, findings_path=None):
        Path(findings_path).write_text(json.dumps({"failures": [owner("CLAUDE.md")]}), encoding="utf-8")
        return "Summary: 9 passed, 1 failed, 0 warnings\n", "", 1

    monkeypatch.setattr(tool, "run_validator", validator)
    monkeypatch.setattr(tool, "resolve_studio_root", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["tropo-test.py", "--json", "--no-auto-init"])
    tool.main()
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert said["validator_failed"] == 1 and said["failures"] == [owner("CLAUDE.md")], said


def test_the_validator_records_every_counted_line_and_the_ones_it_cut(tmp_path):
    """One record per printed failing line, known or not, and the findings a capped section did not print."""
    validator = load("tropo-validate")
    noted, cut = owner("CLAUDE.md"), {**owner("AGENTS.md"), "message": "[FAIL] the twenty-first finding"}
    validator._TRIGGER_DEFECTS[:] = [{k: v for k, v in r.items()} for r in (noted, cut)]
    header = "[FAIL] 26 surface(s) checked; 2 trigger defect(s) detected"
    validator.write_findings(tmp_path / "f.json", ["  " + noted["message"], header, "[FAIL] a line no check described"])
    got = json.loads((tmp_path / "f.json").read_text())["failures"]
    assert [(r["check"], r["kind"], r["printed"]) for r in got] == [
        (TRIGGER, "finding", True), (TRIGGER, "summary", True), ("unclassified", "finding", True),
        (TRIGGER, "finding", False)], got
    assert got[0]["path"] == "CLAUDE.md" and got[3]["path"] == "AGENTS.md" and got[1]["count"] == 2


def test_the_trigger_check_keeps_what_it_knows_about_an_owner_file(tmp_path):
    """The real check on a tree that received the release: the record names the file, whose it is and why."""
    validator = load("tropo-validate")
    (tmp_path / "vault/tools").mkdir(parents=True)
    (tmp_path / "vault/tools/tropo-compact-continue.py").write_bytes((TOOLS / "tropo-compact-continue.py").read_bytes())
    (tmp_path / "CLAUDE.md").write_text("> " + OLD_LINE + "\n", encoding="utf-8")
    findings, _checked, defects = validator.check_compact_continue_trigger_copy(tmp_path, customer_mode=True)
    mine = [r for r in validator._TRIGGER_DEFECTS if r["path"] == "CLAUDE.md"]
    assert defects and len(mine) == 1, (findings, validator._TRIGGER_DEFECTS)
    assert (mine[0]["owner_file"], mine[0]["cause"]) == (True, "trigger-line-differs") and mine[0]["message"] in findings


def test_a_routing_failure_of_the_same_check_is_kept_and_never_owner_drift(tmp_path):
    """The check's other failing lines are kept too: cut from a capped list, one would otherwise vanish behind owner
    drift that passes."""
    validator = load("tropo-validate")
    (tmp_path / "vault/tools").mkdir(parents=True)
    (tmp_path / "vault/tools/tropo-compact-continue.py").write_bytes((TOOLS / "tropo-compact-continue.py").read_bytes())
    (tmp_path / ".tropo").mkdir()
    (tmp_path / ".tropo/boot-config.md").write_text("After compaction, run `born` again.\n", encoding="utf-8")
    findings, _checked, _defects = validator.check_compact_continue_trigger_copy(tmp_path, customer_mode=True)
    routed = [r for r in validator._TRIGGER_DEFECTS if r["cause"] == "routing"]
    assert routed and all(r["message"] in findings and not r["owner_file"] for r in routed), findings
    validator.write_findings(tmp_path / "f.json", [])  # none of them printed
    kept = json.loads((tmp_path / "f.json").read_text())["failures"]
    assert any(r["cause"] == "routing" and r["printed"] is False for r in kept), kept


def test_a_leftover_copy_in_the_ignored_scratch_folder_is_not_a_third_procedure(tmp_path):
    """f015c50ea967 finding 1: an old copy under .tropo/flags made a tidy upgrade say FAIL. A stray copy anywhere the
    Studio does not ignore is still named."""
    validator = load("tropo-validate")
    procedure = (TOOLS.parents[0] / "playbooks/99341618.md").read_text(encoding="utf-8")
    for relative in (".tropo/flags/old-copy/99341618.md", ".tropo/stray-procedure.md"):
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_text(procedure, encoding="utf-8")
    findings, _checked, _defects = validator.check_kernel_pointer_stub(tmp_path)
    said = "\n".join(findings)
    assert ".tropo/flags/" not in said, said
    assert ".tropo/stray-procedure.md" in said, said


# Finding 3: Obsidian's two window files may change while the diagnostic runs; nothing else gains that.

def entry(content="a"):
    return {"sha256": content * 64, "size": 1}


def compare(tmp_path, path, before, after):
    held = {"vault/files/aaaa00000002.md": entry()}
    return pud.compare_inventories(tmp_path, {**held, **({path: before} if before else {})},
                                   {**held, **({path: after} if after else {})}, None)


@pytest.mark.parametrize("path", [".obsidian/workspace.json", ".obsidian/workspace-mobile.json"])
def test_a_window_file_rewritten_in_place_is_info(tmp_path, path):
    got = compare(tmp_path, path, entry("a"), entry("b"))
    assert got["verdict"] == pud.PASS, got["detail"]
    assert got.get("info_window_files") == [path] and path in [c["path"] for c in got["changed"]]


@pytest.mark.parametrize("path, before, after", [
    (".obsidian/workspace.json", None, entry("b")),                        # added
    (".obsidian/workspace.json", entry("a"), None),                        # removed
    (".obsidian/workspace.json", entry("a"), {"link": "elsewhere"}),       # became a link
    (".obsidian/workspace.json", {"link": "elsewhere"}, entry("b")),       # was a link
    (".obsidian/workspace.json", {"link": "one"}, {"link": "two"}),        # a link repointed
    (".obsidian/workspace.json", entry("a"), {"unreadable": "OSError"}),   # unreadable after
    (".obsidian/app.json", entry("a"), entry("b")),                        # another file beside it
    ("projects/x/.obsidian/workspace.json", entry("a"), entry("b")),       # not at the root
    ("workspace.json", entry("a"), entry("b")),
])
def test_every_other_change_still_fails(tmp_path, path, before, after):
    got = compare(tmp_path, path, before, after)
    assert got["verdict"] == pud.FAIL and path in got["detail"], got["detail"]
