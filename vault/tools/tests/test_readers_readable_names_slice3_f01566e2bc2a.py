"""Item 7, slice 3 (task f01566e2bc2a): the three sites the census found a customer or a release run can reach.

Slice 3 is small on purpose. The census (item7/slice3-census.md) showed 41 of the 48 sites left after slice 2 are
unreachable in a customer Studio and 5 are safe; these are the rest. Readers only, as before: each cure asks the
governed resolver and keeps the bare name, so a record that works today still works. Two files claiming one uid are
named and skipped, never guessed at.
"""
from __future__ import annotations

import pytest

from tests.test_readers_readable_names_f01566e2bc2a import Studio, studio  # noqa: F401 - the fixture


# ── The publish runner's extract_by_uids (2e642578.py) ──────────────────────────────────

def test_publish_extracts_a_bare_and_a_slug_named_record(studio):
    studio.put("abcd0201", {"type": "note", "title": "Bare"}, body="bare words\n")
    studio.put("abcd0202", {"type": "note", "title": "Named"}, name="garden-notes-abcd0202.md", body="named words\n")
    publish = studio.load("2e642578.py")
    out = publish.extract_by_uids({}, ["abcd0201", "abcd0202"])
    assert sorted(out) == ["abcd0201.md", "abcd0202.md"], out  # the output name is unchanged: writers stay bare
    assert "bare words" in out["abcd0201.md"] and "named words" in out["abcd0202.md"]


def test_publish_extract_skips_a_missing_record_as_before_and_two_files_by_name(studio, capsys):
    named = studio.put("abcd0203", {"type": "note", "title": "Twin"}, name="twin-abcd0203.md")
    studio.twin(named, "old-twin-abcd0203.md")
    publish = studio.load("2e642578.py")
    out = publish.extract_by_uids({}, ["abcd0203", "abcd0299"])
    err = capsys.readouterr().err
    assert out == {}, out
    assert "abcd0203" in err and "claim" in err, err  # said by name, and neither file is read by guessing


# ── The release contract's instance lookup (lib/release_capsule_contract.py) ────────────

def test_release_contract_finds_a_bare_and_a_slug_named_instance(studio):
    contract = studio.load("lib/release_capsule_contract.py")
    bare = studio.put("abcd0211", {"type": "release-plan"})
    named = studio.put("abcd0212", {"type": "release-plan"}, name="v1-plan-abcd0212.md")
    (studio.root / "vault" / "playbooks").mkdir(exist_ok=True)
    in_playbooks = studio.put("abcd0213", {"type": "playbook"}, home="vault/playbooks", name="how-abcd0213.md")
    assert contract._instance_path(studio.root, "abcd0211") == bare
    assert contract._instance_path(studio.root, "abcd0212").resolve() == named.resolve()
    assert contract._instance_path(studio.root, "abcd0213").resolve() == in_playbooks.resolve()
    assert contract._instance_path(studio.root, "abcd0299") is None


def test_release_contract_still_finds_a_bare_record_in_the_homes_the_resolver_does_not_cover(studio):
    contract = studio.load("lib/release_capsule_contract.py")
    (studio.root / "vault" / "capsules").mkdir(exist_ok=True)
    capsule = studio.put("abcd0217", {"type": "capsule"}, home="vault/capsules")
    tool = studio.put("abcd0218", {"type": "tool"}, home="vault/tools")
    assert contract._instance_path(studio.root, "abcd0217") == capsule
    assert contract._instance_path(studio.root, "abcd0218") == tool


def test_release_contract_two_files_are_not_chosen(studio):
    contract = studio.load("lib/release_capsule_contract.py")
    named = studio.put("abcd0214", {"type": "release-plan"}, name="v1-plan-abcd0214.md")
    studio.twin(named, "old-plan-abcd0214.md")
    assert contract._instance_path(studio.root, "abcd0214") is None


def test_release_contract_a_bare_file_and_a_slug_named_twin_are_not_chosen(studio):
    """Argus's hold on b92ab58e84: the bare name was tried first, so a half-done rename picked the bare plan."""
    contract = studio.load("lib/release_capsule_contract.py")
    bare = studio.put("abcd0221", {"type": "release-plan"})
    assert contract._instance_path(studio.root, "abcd0221") == bare  # alone, it is found
    studio.twin(bare, "old-plan-abcd0221.md")
    assert contract._instance_path(studio.root, "abcd0221") is None


def test_release_contract_the_same_uid_in_two_governed_homes_is_not_chosen(studio):
    contract = studio.load("lib/release_capsule_contract.py")
    (studio.root / "vault" / "playbooks").mkdir(exist_ok=True)
    (studio.root / "vault" / "skills").mkdir(exist_ok=True)
    studio.put("abcd0222", {"type": "release-plan"})
    studio.put("abcd0222", {"type": "playbook"}, home="vault/playbooks")  # bare in both homes
    assert contract._instance_path(studio.root, "abcd0222") is None
    studio.put("abcd0223", {"type": "release-plan"}, name="v1-plan-abcd0223.md")
    studio.put("abcd0223", {"type": "skill"}, home="vault/skills", name="how-abcd0223.md")  # named in both
    assert contract._instance_path(studio.root, "abcd0223") is None
    studio.put("abcd0224", {"type": "release-plan"})
    studio.put("abcd0224", {"type": "playbook"}, home="vault/playbooks", name="how-abcd0224.md")  # bare and named
    assert contract._instance_path(studio.root, "abcd0224") is None


def test_release_contract_keeps_the_bare_fallback_for_a_hand_written_file_with_no_uid_in_its_header(studio):
    contract = studio.load("lib/release_capsule_contract.py")
    path = studio.root / "vault" / "files" / "abcd0225.md"
    path.write_text("---\ntype: release-plan\n---\n\nHand written.\n", encoding="utf-8")
    assert contract._instance_path(studio.root, "abcd0225") == path


def test_publish_and_evidence_check_refuse_a_bare_file_with_a_slug_named_twin(studio, capsys):
    publish = studio.load("2e642578.py")
    runtime = studio.load("9e7003b1.py")
    bare = studio.put("abcd0226", {"type": "note"}, body="bare words\n")
    studio.twin(bare, "old-note-abcd0226.md")
    assert publish.extract_by_uids({}, ["abcd0226"]) == {}
    err = capsys.readouterr().err
    assert "abcd0226" in err and "claim" in err, err
    with pytest.raises(runtime.ContractError) as refused:
        runtime._evidence_ref_resolves("abcd0226")
    assert "abcd0226" in str(refused.value)


def test_release_contract_loads_a_slug_named_plan_with_the_rest(studio):
    """The loader the checks call: a titled, slug-named plan is read, not skipped."""
    contract = studio.load("lib/release_capsule_contract.py")
    studio.put("abcd0215", {"type": "release-plan", "title": "bare"})
    studio.put("abcd0216", {"type": "release-plan", "title": "named"}, name="v1-plan-abcd0216.md")
    studio.index([{"uid": "abcd0215", "type": "release-plan", "state": "active", "status": "active",
                   "path": "vault/files/abcd0215.md"},
                  {"uid": "abcd0216", "type": "release-plan", "state": "active", "status": "active",
                   "path": "vault/files/v1-plan-abcd0216.md"}])
    loaded = {uid for uid, _fm in contract._load_entries(studio.root, "release-plan")}
    assert loaded == {"abcd0215", "abcd0216"}, loaded


# ── The pipeline runtime's evidence check (9e7003b1.py verify-step --evidence-ref) ──────

def test_runtime_evidence_ref_resolves_a_bare_and_a_slug_named_record(studio):
    runtime = studio.load("9e7003b1.py")
    studio.put("abcd0221", {"type": "note"})
    studio.put("abcd0222", {"type": "note"}, name="evidence-abcd0222.md")
    assert runtime._evidence_ref_resolves("abcd0221") is True
    assert runtime._evidence_ref_resolves("abcd0222") is True
    assert runtime._evidence_ref_resolves("abcd0299") is False
    assert runtime._evidence_ref_resolves("../../etc/passwd") is False  # a lookup miss stays a miss


def test_runtime_evidence_ref_still_accepts_a_bare_file_the_entry_reader_cannot_parse(studio):
    runtime = studio.load("9e7003b1.py")
    (studio.root / "vault" / "files" / "abcd0224.md").write_text("no front matter at all\n", encoding="utf-8")
    assert runtime.read_vault_entry("abcd0224") is None
    assert runtime._evidence_ref_resolves("abcd0224") is True  # accepted before this slice, accepted after


def test_runtime_evidence_ref_two_files_refuse_by_name(studio):
    runtime = studio.load("9e7003b1.py")
    named = studio.put("abcd0223", {"type": "note"}, name="evidence-abcd0223.md")
    studio.twin(named, "old-evidence-abcd0223.md")
    with pytest.raises(runtime.ContractError) as refused:
        runtime._evidence_ref_resolves("abcd0223")
    assert "abcd0223" in str(refused.value)


def test_runtime_verify_step_uses_the_resolver_not_the_bare_join(studio):
    """The check's call site: the bare join must not come back beside the resolver."""
    source = (studio.root / "vault" / "tools" / "9e7003b1.py").read_text(encoding="utf-8")
    assert '(VAULT_ROOT / "vault" / "files" / f"{_ref}.md").is_file()' not in source
    assert "_evidence_ref_resolves(_ref)" in source
