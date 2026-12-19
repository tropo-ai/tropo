"""Task f015480144c0: `tropo-disposition.py` finds a record by its uid, whatever the file is called.

The tool built every record's path as `vault/files/<uid>.md` (item 7 classification, rows :135, :152, :209, :261).
Run with a customer's owner slug, `--apply` on a `<slug>-<uid>.md` record that is archived but still open did
nothing and said nothing; a slug-named empty document went to the review queue; a slug-named record counted its own
file as an inbound reference; the re-parent out of the inbox was skipped. Every site now asks the governed resolver,
with the bare name as the fallback. No file is renamed.

Each test drives the real command line, `tropo-disposition.py --owner <slug> [--apply]`, in a disposable Studio (the
`studio` fixture of the item 7 readers suite), once with the readable-filenames switch off and once with it on.
Two files claiming one uid are named on stderr and skipped, and neither is written. A record the tool cannot find
is named, never passed over in silence.
"""
from __future__ import annotations

import pytest

from tests.test_readers_readable_names_f01566e2bc2a import Studio, studio  # noqa: F401 - the fixture

OWNER = "gardener"
TOOL = "tropo-disposition.py"


@pytest.fixture
def box(studio):  # noqa: F811 - the imported fixture, wrapped
    """The `studio` fixture with the two checks `--apply` ends on stubbed out.

    `--apply` finishes by running `tropo-validate.py` twice and `tropo-rebuild-vault.py` once: about seventy seconds
    in a disposable Studio, and nothing these tests read. Each is replaced in this Studio only, and its hard link to
    the worktree's file is removed first, so the worktree's own tool is never written. The validator stub reports
    no failures, so the tool's refuse-a-new-failure gate stays quiet."""
    for name, text in (("tropo-validate.py", 'print("Summary: 0 failed")\n'), ("tropo-rebuild-vault.py", "")):
        path = studio.root / "vault" / "tools" / name
        path.unlink()
        path.write_text(text, encoding="utf-8")
    return studio


def row(uid: str, rtype: str = "task", *, status: str = "active", state: str = "archived",
        title: str = "A record", path: str | None = None, **extra) -> dict:
    """An index row as the rebuild writes it; `path` names the bare file unless told otherwise (a stale index)."""
    out = {"uid": uid, "type": rtype, "title": title, "status": status, "state": state, "owner": OWNER,
           "path": path or f"vault/files/{uid}.md"}
    out.update(extra)
    return out


def record(studio: Studio, uid: str, rtype: str = "task", *, name: str | None = None, status: str = "active",
           state: str = "archived", body: str = "Body.\n", **extra):
    fields = {"type": rtype, "title": '"A record"', "status": status, "state": state, "owner": OWNER}
    fields.update(extra)
    return studio.put(uid, fields, name=name, body=body)


def header(path) -> str:
    return path.read_text(encoding="utf-8").split("\n---\n", 1)[0]


# ── :209, the reconcile ─────────────────────────────────────────────────────────────────

def test_apply_reconciles_a_bare_and_a_slug_named_archived_but_open_record_alike(box):
    bare = record(box, "abcd0601")
    named = record(box, "abcd0602", name="greenhouse-plan-abcd0602.md")
    box.index([row("abcd0601"), row("abcd0602", path="vault/files/greenhouse-plan-abcd0602.md")])

    result = box.run(TOOL, "--owner", OWNER, "--apply")
    out = result.stdout + result.stderr

    assert "[RECONCILED] abcd0601" in result.stdout, out
    assert "[RECONCILED] abcd0602" in result.stdout, out
    for path in (bare, named):
        assert "status: archived" in header(path), (path.name, header(path), out)
    assert named.exists() and not (named.parent / "abcd0602.md").exists(), "no rename, no bare copy"


def test_apply_reconciles_a_slug_named_record_found_through_a_stale_index(box):
    # The index was built before the rename: its row still names the bare file, which is gone.
    named = record(box, "abcd0611", name="renamed-since-abcd0611.md")
    box.index([row("abcd0611", path="vault/files/abcd0611.md")])

    result = box.run(TOOL, "--owner", OWNER, "--apply")

    assert "[RECONCILED] abcd0611" in result.stdout, result.stdout + result.stderr
    assert "status: archived" in header(named)


# ── :135 and :152, the empty-document rule and its inbound-reference guard ───────────────

def test_a_slug_named_empty_document_is_planned_like_a_bare_one(box):
    record(box, "abcd0621", "document", state="active", body="")
    record(box, "abcd0622", "document", state="active", body="", name="empty-stub-abcd0622.md")
    box.index([row("abcd0621", "document", state="active"), row("abcd0622", "document", state="active")])

    result = box.run(TOOL, "--owner", OWNER)

    assert result.returncode == 0, result.stdout + result.stderr
    # Both are empty and nothing else names them: recycle, not the review queue. The slug-named file contains its
    # own uid (its header), and must not count itself as an inbound reference (:152).
    assert "[recycle  ] abcd0621 (document) — empty body, zero inbound refs" in result.stdout, result.stdout
    assert "[recycle  ] abcd0622 (document) — empty body, zero inbound refs" in result.stdout, result.stdout
    review = result.stdout.split("Review queue", 1)[1]
    assert "abcd0621" not in review and "abcd0622" not in review, review


def test_a_slug_named_empty_document_referenced_elsewhere_is_archived_not_recycled(box):
    named = record(box, "abcd0631", "document", state="active", body="", name="cited-stub-abcd0631.md")
    box.put("abcd0632", {"type": "note", "title": "Cites it"}, name="the-citer-abcd0632.md",
               body="See abcd0631.\n")
    box.index([row("abcd0631", "document", state="active")])

    result = box.run(TOOL, "--owner", OWNER, "--apply")
    out = result.stdout + result.stderr

    assert "[archive  ] abcd0631 (document) — empty body but referenced by 1 (the-citer-abcd0632)" in result.stdout, out
    assert "[ARCHIVED] abcd0631" in result.stdout, out
    assert named.exists() and "state: archived" in header(named), (header(named), out)


def test_apply_recycles_a_slug_named_unreferenced_empty_document(box):
    named = record(box, "abcd0641", "document", state="active", body="", name="lone-stub-abcd0641.md")
    box.index([row("abcd0641", "document", state="active")])

    result = box.run(TOOL, "--owner", OWNER, "--apply")

    assert "[RECYCLED] abcd0641" in result.stdout, result.stdout + result.stderr
    assert not named.exists()


# ── :261, the re-parent out of the inbox ─────────────────────────────────────────────────

def test_apply_reparents_a_slug_named_record_out_of_the_inbox(box):
    box.put("abcd0650", {"type": "project", "title": '"Vault Inbox"', "status": "active", "state": "active"})
    box.put("abcd0659", {"type": "project", "title": '"Garden"', "status": "active", "state": "active"})
    named = record(box, "abcd0651", name="inboxed-abcd0651.md", member_of=["abcd0650", "abcd0659"])
    box.index([
        {"uid": "abcd0650", "type": "project", "title": "Vault Inbox", "status": "active", "state": "active"},
        {"uid": "abcd0659", "type": "project", "title": "Garden", "status": "active", "state": "active"},
        row("abcd0651", member_of=["abcd0650", "abcd0659"]),
    ])

    result = box.run(TOOL, "--owner", OWNER, "--apply")
    out = result.stdout + result.stderr

    assert "[REPARENTED] abcd0651" in result.stdout, out
    fm = header(named)
    assert "abcd0650" not in fm and "abcd0659" in fm, fm


# ── Two files claiming one uid, and a record that is not there ───────────────────────────

def test_two_files_claiming_a_uid_are_named_and_neither_is_written(box):
    named = record(box, "abcd0661", name="half-renamed-abcd0661.md")
    bare_twin = box.twin(named, "abcd0661.md")
    healthy = record(box, "abcd0662", name="healthy-abcd0662.md")
    box.index([row("abcd0661"), row("abcd0662")])
    before = {path: path.read_bytes() for path in (named, bare_twin)}

    for args in ((), ("--apply",)):
        result = box.run(TOOL, "--owner", OWNER, *args)
        assert "abcd0661" in result.stderr, result.stdout + result.stderr
        assert named.name in result.stderr and bare_twin.name in result.stderr, result.stderr
        assert "abcd0661" not in result.stdout.split("Auto-disposition plan:", 1)[1], result.stdout
        for path, data in before.items():
            assert path.read_bytes() == data, f"{path.name} was written"
    assert "status: archived" in header(healthy), "the run goes on for the other records"


def test_a_record_the_tool_cannot_find_is_named(box):
    box.index([row("abcd0671")])  # the row is there; no file carries the uid

    result = box.run(TOOL, "--owner", OWNER, "--apply")

    assert "abcd0671" in result.stderr, result.stdout + result.stderr
    assert "no file" in result.stderr, result.stderr
    assert "[RECONCILED] abcd0671" not in result.stdout


# ── Argus's precheck (4227) and the independent read: when the tool is not sure which file is the record, it skips ──
# A file NAMED for a uid whose header declares ANOTHER uid is another record; a header that cannot be read in full
# might claim the uid. Neither is chosen, neither is written, the record is named. A header that names no uid at
# all (legacy) still reads as the file's name says, so what worked keeps working.

def test_a_file_named_for_the_uid_whose_header_declares_another_is_not_written(box):
    """Argus 4227: abcd0611.md declares abcd0677; the row says abcd0611. --apply changed 0677 to archived."""
    other = box.put("abcd0677", {"type": "task", "title": '"Another record"', "status": "active", "state": "archived",
                                 "owner": OWNER}, name="abcd0611.md")
    box.index([row("abcd0611")])
    before = other.read_bytes()

    for args in ((), ("--apply",)):
        result = box.run(TOOL, "--owner", OWNER, *args)
        assert "abcd0611" in result.stderr and "abcd0677" in result.stderr, result.stdout + result.stderr
        assert "[RECONCILED] abcd0611" not in result.stdout
        assert other.read_bytes() == before, "the record that file really is was written"


def test_a_conflicting_declaration_is_not_reparented_or_recycled(box):
    """The independent read's extra sites: re-parent rewrote abcd0778, and an empty stub was recycled as abcd0777."""
    box.put("abcd0650", {"type": "project", "title": '"Vault Inbox"', "status": "active", "state": "active"})
    inboxed = box.put("abcd0778", {"type": "task", "title": '"Other"', "status": "active", "state": "archived",
                                   "owner": OWNER, "member_of": ["abcd0650"]}, name="abcd0721.md")
    stub = box.put("abcd0777", {"type": "document", "title": '"Empty"', "status": "active", "state": "active",
                                "owner": OWNER}, name="abcd0711.md", body="")
    box.index([{"uid": "abcd0650", "type": "project", "title": "Vault Inbox", "status": "active", "state": "active"},
               row("abcd0721", member_of=["abcd0650"]), row("abcd0711", "document", state="active")])
    before = {p: p.read_bytes() for p in (inboxed, stub)}

    result = box.run(TOOL, "--owner", OWNER, "--apply")

    assert "[RECYCLED] abcd0711" not in result.stdout and "[REPARENTED] abcd0721" not in result.stdout, \
        result.stdout + result.stderr
    for path, data in before.items():
        assert path.exists() and path.read_bytes() == data, f"{path.name} was written or moved"


def test_a_legacy_bare_file_with_no_uid_in_its_header_is_still_handled(box):
    legacy = box.root / "vault" / "files" / "abcd0681.md"
    legacy.write_text('---\ntype: task\ntitle: "Old"\nstatus: active\nstate: archived\nowner: gardener\n---\n\nBody.\n',
                      encoding="utf-8")
    box.index([row("abcd0681")])

    result = box.run(TOOL, "--owner", OWNER, "--apply")

    assert "[RECONCILED] abcd0681" in result.stdout, result.stdout + result.stderr
    assert "status: archived" in header(legacy)


def test_a_bare_record_that_cites_a_slug_named_stub_counts_as_an_inbound_reference(box):
    """The independent read's F1: the bare name was skipped even when the record's own file is the slug-named one."""
    stub = record(box, "abcd0691", "document", state="active", body="", name="stub-abcd0691.md")
    citer = box.put("abcd0699", {"type": "note", "title": '"Cites it"', "status": "active", "state": "active"},
                    name="abcd0691.md", body="See abcd0691.\n")   # a bare file named for the stub's uid, another record
    box.index([row("abcd0691", "document", state="active")])

    result = box.run(TOOL, "--owner", OWNER)

    assert "[recycle  ] abcd0691" not in result.stdout, result.stdout + result.stderr


def test_an_unreadable_twin_means_the_record_is_not_chosen(box):
    """The independent read's F2: a twin whose header never closes was read as no twin, and the bare file was written."""
    bare = record(box, "abcd0661", name=None)
    big = box.root / "vault" / "files" / "big-abcd0661.md"
    big.write_text("---\nuid: abcd0661\n" + ("pad: " + "x" * 120 + "\n") * 12000, encoding="utf-8")  # no closing fence
    box.index([row("abcd0661")])
    before = bare.read_bytes()

    result = box.run(TOOL, "--owner", OWNER, "--apply")

    assert "abcd0661" in result.stderr, result.stdout + result.stderr
    assert bare.read_bytes() == before, "the bare file was written although a twin might be the record"


def test_inbound_refs_does_not_resolve_every_file_in_the_corpus(box, monkeypatch):
    """The independent read's N2: realpath on every file of every call (132,532 calls) doubled the run time."""
    import importlib.util
    import os
    import sys
    for n in range(300):
        box.put(f"abce{n:04d}", {"type": "note", "title": '"n"', "status": "active", "state": "active"})
    named = record(box, "abcd0601", "document", state="active", body="", name="lone-stub-abcd0601.md")
    spec = importlib.util.spec_from_file_location("slice6a_disposition", box.root / "vault" / "tools" / TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["slice6a_disposition"] = module
    spec.loader.exec_module(module)
    calls = {"n": 0}
    real = os.path.realpath

    def counting(path, *a, **k):
        calls["n"] += 1
        return real(path, *a, **k)

    monkeypatch.setattr(os.path, "realpath", counting)
    listing = module._gp.GovernedListing(box.root)
    assert module.inbound_refs("abcd0601", listing) == []
    assert calls["n"] <= 10, f"realpath was called {calls['n']} times for one record"


# ── Argus 4228: a valid YAML header the plain regex misses (a quoted key) must be read as YAML ────────────

def _bare_with_header(box, name: str, header_lines: list):
    path = box.root / "vault" / "files" / name
    path.write_text("---\n" + "\n".join(header_lines) + "\n---\n\nBody.\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("key_line", ['"uid": abcd0677', "'uid': abcd0677", '"uid": "abcd0677"', "uid: 'abcd0677'"],
                         ids=["double-quoted-key", "single-quoted-key", "both-quoted", "quoted-value"])
def test_a_quoted_uid_key_that_declares_another_record_is_not_written(box, key_line):
    other = _bare_with_header(box, "abcd0611.md", [key_line, "type: task", 'title: "Another"', "status: active",
                                                  "state: archived", "owner: gardener"])
    box.index([row("abcd0611")])
    before = other.read_bytes()

    for args in ((), ("--apply",)):
        result = box.run(TOOL, "--owner", OWNER, *args)
        assert "abcd0611" in result.stderr and "abcd0677" in result.stderr, result.stdout + result.stderr
        assert "[RECONCILED] abcd0611" not in result.stdout
        assert other.read_bytes() == before, "the record that file really is was written"


def test_two_uid_keys_that_disagree_are_not_chosen(box):
    other = _bare_with_header(box, "abcd0612.md", ["uid: abcd0612", '"uid": abcd0699', "type: task", 'title: "T"',
                                                  "status: active", "state: archived", "owner: gardener"])
    box.index([row("abcd0612")])
    before = other.read_bytes()
    result = box.run(TOOL, "--owner", OWNER, "--apply")
    assert "abcd0612" in result.stderr, result.stdout + result.stderr
    assert other.read_bytes() == before


def test_a_header_that_cannot_be_read_as_yaml_is_not_chosen(box):
    other = _bare_with_header(box, "abcd0613.md", ["uid: [abcd0613", "type: task", "status: active", "state: archived"])
    box.index([row("abcd0613")])
    before = other.read_bytes()
    result = box.run(TOOL, "--owner", OWNER, "--apply")
    assert "abcd0613" in result.stderr and "YAML" in result.stderr, result.stdout + result.stderr
    assert other.read_bytes() == before


def test_a_numeric_uid_keeps_its_spelling_and_is_matched_exactly(box):
    """An all-digit uid is a YAML integer once unquoted; the exact text decides, not the number."""
    same = _bare_with_header(box, "12345678.md", ["uid: 12345678", "type: task", 'title: "N"', "status: active",
                                                 "state: archived", "owner: gardener"])
    leading = _bare_with_header(box, "00123456.md", ["uid: 00123456", "type: task", 'title: "L"', "status: active",
                                                    "state: archived", "owner: gardener"])
    other = _bare_with_header(box, "12345679.md", ["uid: 12345678", "type: task", 'title: "X"', "status: active",
                                                  "state: archived", "owner: gardener"])
    box.index([row("12345678"), row("00123456"), row("12345679")])
    before = other.read_bytes()
    result = box.run(TOOL, "--owner", OWNER, "--apply")
    assert "[RECONCILED] 12345678" in result.stdout and "[RECONCILED] 00123456" in result.stdout, \
        result.stdout + result.stderr
    assert "status: archived" in header(same) and "status: archived" in header(leading)
    assert other.read_bytes() == before, "a file named 12345679 that declares 12345678 was written as 12345679"
