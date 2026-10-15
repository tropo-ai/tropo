#!/usr/bin/env python3
"""Confirmed facts keep their source and cite the principal's words beside it (task f015f64867df).

The person and company capsules go 1.0 -> 1.1 (decision f0152d3afe1e, option B, the principal's
ruling evt_b51c083be28ac6fe_00002891). A fact confirmed the way ERM B4's `confirm` writes it
(f0151e47e6f6 AC8) keeps `source` as it was and adds `confirmed_by`, `confirmed_on`,
`confirmed_source` and `level_note`. Written by a Talos T114 builder, repaired, extended and owned by a
Talos T115 builder, 9 October 2026.

STEP 1 OF THE BUILD, ON PURPOSE: these tests were committed before any capsule, check or answer
changed, and were red on that tree. One class per case; each runs alone:

    python3 -B vault/tools/tests/test_confirmed_cites_principal_f015f64867df.py <Class>

  ConfirmedThroughConfirmedSource  step 3 (a): a valid confirmed_source, beside an original source
                                   with NO surfaced_by: no check-8 warning, both types, every item class
  ConfirmedTheOneZeroWay           step 3 (b): the statement as source, no confirmed_source key: no
                                   warning; a 1.0 record reads line for line as the 1.0 reader read it
  ConfirmedWithNeither             step 3 (c): warns as today, each library keeping its own behaviour
                                   when the source does not resolve (person silent, company warns)
  NotConfirmedIsSilent             step 3 (d): an item not at confirmed, with or without the four fields
  BrokenExplicitReferenceWarns     step 3 (e): null, blank, malformed, unresolved, no surfaced_by, each
                                   beside an original source that DOES carry surfaced_by
  CheckSevenStillReadsSource       step 2: check 7 keeps reading `source`, never `confirmed_source`
  CapsulesSayOnePointOne           step 1: the approved after-copies, the four approval substitutions filled
  AnswersShowTheConfirmation       step 5: a statement from a confirmed item carries the four beside its source
  TheTextShowsTheConfirmation      step 5: the text prints who, when and which note, beside the source
  ToolPrintsTheConfirmation        step 5 end to end, and check 8 over a real index (a scratch Studio)
  OnePointZeroRecordsStayValid     step 6: tropo-check-one, the reader that decides, on a 1.0 person and
                                   a 1.0 company under the 1.1 capsules

THE CONTROLS (step 4) AND THE BUILDER'S MUTANTS. `--list-controls` names them; `--control NAME` runs
one; `--all-controls` runs every one and prints the table. Each is staged: lib/, tropo-people.py, this
file and its support are copied to a throwaway folder; the named classes must be green there unmutated;
each edit is applied by an anchor that must occur exactly once and must change the file; the classes
must then fail BY ASSERTION, with the named tests among the failures; the staged file is restored and
its sha256 compared with the original's; the real tree is never written (its sha256 is printed before
and after). Exit 1 CAUGHT, 0 MISSED, 2 could not aim or the classes errored.
"""
from __future__ import annotations

import atexit
import contextlib
import copy
import datetime
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

TEST_REL = "vault/tools/tests/test_confirmed_cites_principal_f015f64867df.py"
SUPPORT_REL = "vault/tools/tests/support_f015e652f0dc.py"
PERSON_LIB_REL = "vault/tools/lib/person_checks.py"
COMPANY_LIB_REL = "vault/tools/lib/company_checks.py"
ANSWERS_LIB_REL = "vault/tools/lib/people_answers.py"
TOOL_REL = "vault/tools/tropo-people.py"
PERSON_CAPSULE = ROOT / "vault" / "capsules" / "tropo-person.capsule.md"
COMPANY_CAPSULE = ROOT / "vault" / "capsules" / "tropo-company.capsule.md"


def _lib(kind: str):
    if kind == "person":
        from lib import person_checks as module  # noqa: PLC0415 -- a module under test
    else:
        from lib import company_checks as module  # noqa: PLC0415 -- a module under test
    return module


def _answers():
    from lib import people_answers  # noqa: PLC0415 -- a module under test
    return people_answers


def _tool():
    spec = importlib.util.spec_from_file_location("_tropo_people_f015f64867df", TOOLS / "tropo-people.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---- the fixture: one fake Studio, the shape B4 AC8 writes ---------------------------------------
PERSON_UID = "beef0000a100"
COMPANY_UID = "beef0000b100"
OWNER = "beef0000a001"
PRINCIPAL = "beef0000a0aa"            # the human principal who confirmed
WORDS = "beef0000c001"                # a note of the principal's own words: carries surfaced_by
EVIDENCE = "beef0000c002"             # where the fact was first drawn from: no surfaced_by
EVIDENCE_WITH_WORDS = "beef0000c003"  # an original source that DOES carry surfaced_by (case e)
NOT_WORDS = "beef0000c004"            # resolves, and carries no surfaced_by
BLANK_SURFACED = "beef0000c005"       # resolves, and its surfaced_by is blank: a record without one (T115 mutants x03, x04)
NULL_SURFACED = "beef0000c006"        # resolves, and its surfaced_by is null
NOWHERE = "beef0000c0ff"              # resolves to nothing
CONFIRMED_ON = "2026-10-09"
LEVEL_NOTE = "The principal confirmed the statement in their own words; its start date is not covered"
FOUR = ("confirmed_by", "confirmed_on", "confirmed_source", "level_note")

SOURCES = {WORDS: {"type": "note", "surfaced_by": PRINCIPAL}, EVIDENCE: {"type": "note"},
           EVIDENCE_WITH_WORDS: {"type": "note", "surfaced_by": PRINCIPAL}, NOT_WORDS: {"type": "note"},
           BLANK_SURFACED: {"type": "note", "surfaced_by": ""}, NULL_SURFACED: {"type": "note", "surfaced_by": None}}
PEOPLE = {OWNER: {"uid": OWNER, "type": "person", "title": "Odile Example", "name": "Odile Example",
                  "status": "active", "state": "active"}}

#: Every item list each library iterates (its ITEM_LISTS), with an item of that class.
ITEM_CLASSES = {
    "person": {
        "facts": {"text": "Writes a newsletter.", "as_of": None},
        "affiliations": {"org": "Acme Example", "role": "Chief Executive"},
        "relationship_owners": {"rank": "ultimate", "owner": OWNER},
    },
    "company": {
        "roles": {"role": "customer"},
        "facts": {"text": "Makes anvils.", "as_of": None},
        "relationship_owners": {"rank": "ultimate", "owner": OWNER},
    },
}


def every_class():
    for kind in ("person", "company"):
        for cls in ITEM_CLASSES[kind]:
            yield kind, cls


def item(kind: str, cls: str, *, level: str = "confirmed", source=EVIDENCE, **extra) -> dict:
    out = dict(ITEM_CLASSES[kind][cls], level=level, source=source)
    out.update(extra)
    return out


def b4(kind: str, cls: str, *, source=EVIDENCE, confirmed_source=WORDS, **extra) -> dict:
    """An item as B4 AC8's confirm leaves it: `source` unchanged; confirmed_by, confirmed_on,
    confirmed_source and level_note added. `extra` may override any of the four (confirmed_on as a
    date, for one) or add a key."""
    fields = {"confirmed_by": PRINCIPAL, "confirmed_on": CONFIRMED_ON, "confirmed_source": confirmed_source,
              "level_note": LEVEL_NOTE}
    fields.update(extra)
    return item(kind, cls, source=source, **fields)


def base(kind: str) -> dict:
    if kind == "person":
        return {"uid": PERSON_UID, "type": "person", "title": "Ada Example", "name": "Ada Example",
                "status": "proposed", "state": "active", "principal": PERSON_UID, "aliases": [],
                "not_to_be_confused_with": [], "identifiers": {}, "identifier_sources": {},
                "affiliations": [], "facts": [], "relationship_owners": [], "capsule_version": "1.0"}
    return {"uid": COMPANY_UID, "type": "company", "title": "Acme Example", "name": "Acme Example",
            "status": "proposed", "state": "active", "principal": OWNER, "aliases": [],
            "not_to_be_confused_with": [], "identifiers": {}, "identifier_sources": {},
            "roles": [], "facts": [], "relationship_owners": [], "capsule_version": "1.0"}


def record(kind: str, cls: str, *items) -> dict:
    fm = base(kind)
    fm[cls] = list(items)
    return fm


def ctx(kind: str, asked: list | None = None):
    """The fake Studio. `asked` records every uid check 8 asks the frontmatter of (only check 8
    calls source_fm in either library)."""
    def source_fm(uid):
        if asked is not None:
            asked.append(uid)
        found = SOURCES.get(uid)
        return dict(found) if found is not None else None

    def resolve(uid):
        return "x" if uid in SOURCES or uid in PEOPLE else None

    module = _lib(kind)
    if kind == "person":
        return module.Ctx(people=copy.deepcopy(PEOPLE), resolve=resolve, source_fm=source_fm)
    return module.Ctx(people=copy.deepcopy(PEOPLE), companies={COMPANY_UID: base("company")},
                      resolve=resolve, source_fm=source_fm)


def check8(kind: str, fm: dict, asked: list | None = None) -> list:
    """Check 8's findings for one record, through the library's own check_record."""
    module = _lib(kind)
    found = module.check_record(fm, "", ctx(kind, asked), uid=str(fm["uid"]))
    return [f for f in found if f[1] == module.CHECK_CONFIRMED_CITES_PRINCIPAL]


# ==== step 3 (a) ======================================================================================
class ConfirmedThroughConfirmedSource(unittest.TestCase):
    """(a) Confirmed through a valid confirmed_source, with an original source that has NO surfaced_by:
    no check-8 warning, in both types, for every item class."""

    def test_the_item_classes_are_every_list_each_library_iterates(self):
        for kind in ("person", "company"):
            with self.subTest(type=kind):
                self.assertEqual(tuple(ITEM_CLASSES[kind]), tuple(_lib(kind).ITEM_LISTS))

    def test_the_original_source_alone_would_warn(self):
        """The fixture is meaningful: read through `source` alone, each item warns (the warning every
        B4 confirmation drew under 1.0)."""
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                found = check8(kind, record(kind, cls, item(kind, cls, source=EVIDENCE)))
                self.assertEqual(len(found), 1, found)

    def test_a_valid_confirmed_source_draws_no_check8_warning(self):
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                found = check8(kind, record(kind, cls, b4(kind, cls)))
                self.assertEqual(found, [], f"a valid confirmation on a {kind} {cls} item warned")

    def test_the_confirmed_source_is_read_and_the_source_is_not(self):
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                asked: list = []
                check8(kind, record(kind, cls, b4(kind, cls)), asked)
                self.assertEqual(asked, [WORDS], "check 8 did not read the confirmed_source, or read the source too")

    def test_every_class_confirmed_at_once_is_still_silent(self):
        for kind in ("person", "company"):
            with self.subTest(type=kind):
                fm = base(kind)
                for cls in ITEM_CLASSES[kind]:
                    fm[cls] = [b4(kind, cls)]
                self.assertEqual(check8(kind, fm), [])


# ==== step 3 (b) ======================================================================================
def _one_zero_check8(kind: str, fm: dict) -> list:
    """Check 8 exactly as main holds it at this build's base (eee9e3691), the 1.0 reader, kept here as
    the fixed point a 1.0 record is compared against, line for line. Not a library. (On the base tree,
    where the library IS this reader, ConfirmedTheOneZeroWay is green: that run is the proof that this
    copy reads as main's function does.)"""
    module = _lib(kind)
    c = ctx(kind)
    out = []
    for key, entry in module._items(fm):
        if kind == "person":
            if isinstance(entry, dict) and entry.get("level") == "confirmed" and entry.get("source"):
                source_fm = c.source_fm(str(entry["source"]))
                if source_fm is not None and not source_fm.get("surfaced_by"):
                    out.append((module.WARN, module.CHECK_CONFIRMED_CITES_PRINCIPAL,
                                f"confirmed {key} item cites {entry['source']}, which has no surfaced_by"))
            continue
        if not isinstance(entry, dict) or entry.get("level") != "confirmed":
            continue
        source = entry.get("source")
        if not module._scalar(source) or not source:
            continue
        source_fm = c.source_fm(str(source))
        if source_fm is None:
            out.append((module.WARN, module.CHECK_CONFIRMED_CITES_PRINCIPAL,
                        f"confirmed {key} item cites {source}, which does not resolve: nothing shows the principal's own words"))
        elif not source_fm.get("surfaced_by"):
            out.append((module.WARN, module.CHECK_CONFIRMED_CITES_PRINCIPAL,
                        f"confirmed {key} item cites {source}, which has no surfaced_by"))
    return out


def one_zero_records():
    """(label, kind, fm): records written the 1.0 way (no confirmed_source key anywhere), across every
    class, level and source shape, alone and together, the other three fields present or not."""
    sources = (WORDS, EVIDENCE, EVIDENCE_WITH_WORDS, NOWHERE, None, "", ["x"], 7)
    extras = ({}, {"confirmed_by": PRINCIPAL, "confirmed_on": CONFIRMED_ON, "level_note": LEVEL_NOTE})
    for kind, cls in every_class():
        for level in ("confirmed", "sourced", "unverified"):
            for source in sources:
                for extra in extras:
                    label = f"{kind} {cls} {level} source={source!r} extra={sorted(extra)}"
                    yield label, kind, record(kind, cls, item(kind, cls, level=level, source=source, **extra))
        yield f"{kind} {cls} non-map item", kind, record(kind, cls, "not a map", None)
    for kind in ("person", "company"):
        fm = base(kind)
        for cls in ITEM_CLASSES[kind]:
            fm[cls] = [item(kind, cls, source=s) for s in (WORDS, EVIDENCE, NOWHERE)]
        yield f"{kind} every class, three items each", kind, fm


class ConfirmedTheOneZeroWay(unittest.TestCase):
    """(b) Confirmed the 1.0 way, the principal's statement as `source` and no confirmed_source key:
    no warning; and every 1.0 record draws exactly the check-8 output the 1.0 reader gave it."""

    def test_the_statement_as_source_draws_no_warning(self):
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                self.assertEqual(check8(kind, record(kind, cls, item(kind, cls, source=WORDS))), [])

    def test_a_one_zero_record_reads_line_for_line_as_the_one_zero_reader_read_it(self):
        records = list(one_zero_records())
        self.assertEqual(len(records), 6 * 3 * 8 * 2 + 6 + 2, "the 1.0 records were not all built")
        warned = 0
        for label, kind, fm in records:
            with self.subTest(record=label):
                expected = _one_zero_check8(kind, fm)
                warned += bool(expected)
                self.assertEqual(check8(kind, fm), expected)
        self.assertGreaterEqual(warned, 20, "the 1.0 records exercise too few warnings: the comparison proves little")


# ==== step 3 (c) ======================================================================================
class ConfirmedWithNeither(unittest.TestCase):
    """(c) Confirmed with neither (the source is not the principal's words and there is no
    confirmed_source): warns as today."""

    def test_a_source_without_surfaced_by_warns_as_today(self):
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                module = _lib(kind)
                self.assertEqual(check8(kind, record(kind, cls, item(kind, cls, source=EVIDENCE))),
                                 [(module.WARN, module.CHECK_CONFIRMED_CITES_PRINCIPAL,
                                   f"confirmed {cls} item cites {EVIDENCE}, which has no surfaced_by")])

    def test_an_unresolved_source_keeps_each_librarys_own_behaviour(self):
        """The two libraries differ here today, and the key-absent path keeps the difference: the
        person check is silent when the source does not resolve; the company check warns."""
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                module = _lib(kind)
                expected = [] if kind == "person" else [
                    (module.WARN, module.CHECK_CONFIRMED_CITES_PRINCIPAL,
                     f"confirmed {cls} item cites {NOWHERE}, which does not resolve: nothing shows the principal's own words")]
                self.assertEqual(check8(kind, record(kind, cls, item(kind, cls, source=NOWHERE))), expected)


# ==== step 3 (d) ======================================================================================
class NotConfirmedIsSilent(unittest.TestCase):
    """(d) An item that is not `confirmed`, with and without the four fields (a broken
    confirmed_source among them): check 8 says nothing."""

    FIELDS = (("without the four", {}),
              ("a valid four", {"confirmed_by": PRINCIPAL, "confirmed_on": CONFIRMED_ON,
                                "confirmed_source": WORDS, "level_note": LEVEL_NOTE}),
              ("confirmed_source null", {"confirmed_by": PRINCIPAL, "confirmed_source": None}),
              ("confirmed_source blank", {"confirmed_source": ""}),
              ("confirmed_source malformed", {"confirmed_source": [WORDS]}),
              ("confirmed_source unresolved", {"confirmed_source": NOWHERE}),
              ("confirmed_source without surfaced_by", {"confirmed_source": NOT_WORDS}))

    def test_an_item_not_at_confirmed_draws_nothing(self):
        for kind, cls in every_class():
            for level in ("sourced", "unverified"):
                for label, fields in self.FIELDS:
                    with self.subTest(type=kind, item_class=cls, level=level, fields=label):
                        fm = record(kind, cls, item(kind, cls, level=level, source=EVIDENCE, **fields))
                        self.assertEqual(check8(kind, fm), [])


# ==== step 3 (e) ======================================================================================
#: (label, the explicit reference, the reason check 8 must name)
BROKEN = (
    ("null", None, "is null"),
    ("blank", "", "is blank"),
    ("blank spaces", "   ", "is blank"),
    ("a list", [WORDS], "is not a plain uid"),
    ("a map", {"uid": WORDS}, "is not a plain uid"),
    ("a number", 12345678, "is not a plain uid"),
    ("a boolean", True, "is not a plain uid"),
    ("words, not a uid", "the principal's note", "is not a plain uid"),
    ("a wiki link", f"[[{WORDS}]]", "is not a plain uid"),
    ("upper case", WORDS.upper(), "is not a plain uid"),
    ("padded", f" {WORDS} ", "is not a plain uid"),
    ("unresolved", NOWHERE, f"{NOWHERE} does not resolve"),
    ("resolves without surfaced_by", NOT_WORDS, f"{NOT_WORDS} has no surfaced_by"),
    ("resolves with a blank surfaced_by", BLANK_SURFACED, f"{BLANK_SURFACED} has no surfaced_by"),
    ("resolves with a null surfaced_by", NULL_SURFACED, f"{NULL_SURFACED} has no surfaced_by"),
    ("the original evidence, without surfaced_by", EVIDENCE, f"{EVIDENCE} has no surfaced_by"),
)


class BrokenExplicitReferenceWarns(unittest.TestCase):
    """(e) Each broken explicit reference, beside an original source that DOES carry surfaced_by (so a
    fallback to `source` would hide it): a WARN naming which, and `source` is never read instead."""

    def test_the_original_source_would_hide_it(self):
        """The fixture is meaningful: without the confirmed_source key the same item draws nothing."""
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                self.assertEqual(check8(kind, record(kind, cls, item(kind, cls, source=EVIDENCE_WITH_WORDS))), [])

    def test_each_broken_confirmed_source_warns_and_names_which(self):
        for kind, cls in every_class():
            module = _lib(kind)
            for label, cited, reason in BROKEN:
                with self.subTest(type=kind, item_class=cls, broken=label):
                    found = check8(kind, record(kind, cls, b4(kind, cls, source=EVIDENCE_WITH_WORDS,
                                                              confirmed_source=cited)))
                    self.assertEqual(len(found), 1, f"{label}: expected one check-8 WARN, found {found}")
                    grade, check, message = found[0]
                    self.assertEqual((grade, check), (module.WARN, module.CHECK_CONFIRMED_CITES_PRINCIPAL))
                    self.assertTrue(message.startswith(f"confirmed {cls} item's confirmed_source "), message)
                    self.assertIn(reason, message, f"{label}: the warning does not name which")
                    self.assertNotIn(EVIDENCE_WITH_WORDS, message, "the warning cites the source, not the confirmation")

    def test_a_broken_confirmed_source_never_falls_back_to_source(self):
        for kind, cls in every_class():
            for label, cited, _reason in BROKEN:
                with self.subTest(type=kind, item_class=cls, broken=label):
                    asked: list = []
                    check8(kind, record(kind, cls, b4(kind, cls, source=EVIDENCE_WITH_WORDS, confirmed_source=cited)),
                           asked)
                    self.assertNotIn(EVIDENCE_WITH_WORDS, asked, f"{label}: check 8 read the source in its place")

    def test_a_broken_confirmation_beside_no_source_at_all_still_names_the_confirmation(self):
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                found = check8(kind, record(kind, cls, b4(kind, cls, source=None, confirmed_source=None)))
                self.assertEqual([m for _g, _c, m in found],
                                 [f"confirmed {cls} item's confirmed_source is null: nothing shows the principal's own words"])


# ==== step 2: check 7 keeps reading `source` ==========================================================
def check7(kind: str, fm: dict) -> list:
    """Check 7's findings for one record, through the library's own check_record."""
    module = _lib(kind)
    found = module.check_record(fm, "", ctx(kind), uid=str(fm["uid"]))
    return [f for f in found if f[1] == module.CHECK_SOURCES_RESOLVE]


class CheckSevenStillReadsSource(unittest.TestCase):
    """Step 2: "Check 7 keeps reading `source`." A confirmed item's confirmed_source is check 8's to
    read: check 7 names an unresolved `source` whatever the confirmation, and never names an unresolved
    confirmed_source."""

    def test_an_unresolved_source_beside_a_valid_confirmation_is_named(self):
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                module = _lib(kind)
                self.assertEqual(check7(kind, record(kind, cls, b4(kind, cls, source=NOWHERE))),
                                 [(module.WARN, module.CHECK_SOURCES_RESOLVE, f"{cls} source {NOWHERE} does not resolve")])

    def test_an_unresolved_confirmation_beside_a_resolving_source_is_not_check_7s(self):
        for kind, cls in every_class():
            with self.subTest(type=kind, item_class=cls):
                self.assertEqual(check7(kind, record(kind, cls, b4(kind, cls, source=EVIDENCE, confirmed_source=NOWHERE))), [])


# ==== step 1 ===========================================================================================
LOCK_NOTE = ("Mike verbatim, 2026-10-09, in Argus A215's session, answering one walked question ('Do you "
             "approve amending the person and company rules (1.0 → 1.1) so a confirmed fact keeps its "
             "original source and cites your words beside it?'): 'yes'. Recorded as "
             "evt_b51c083be28ac6fe_00002891; the question, what he was told it sets in motion and the bytes "
             "it is bound to are on decision record f0152d3afe1e.")
_ONE_ZERO_LOCK = ("Mike verbatim, 2026-10-07, in Argus A211's session, answering A210's decision board item 2 "
                  "(capsule locks for ERM B1, then B2): 'lock when you bring landing'. Argus read it back to "
                  "him as his word given then for each landing, to be reported when done, and Mike answered "
                  "'okay, proceed'. Locked at {landing} under the Mike-locked dev-spec {spec}, per Rule 1 of "
                  "the capsule-of-capsules; the mint registry is regenerated in the same commit.")
V1_0_LOCK_NOTES = {
    "person": _ONE_ZERO_LOCK.format(landing="B1's landing", spec="f015e652f0dc (AC9)"),
    "company": _ONE_ZERO_LOCK.format(landing="B2's landing", spec="f01569bcd334 (AC15)"),
}
CAPSULES = (("person", PERSON_CAPSULE), ("company", COMPANY_CAPSULE))
#: sha256 of Metis G153's approved after-copies (decision f0152d3afe1e, its Ruling section's table and
#: scope.json's proposed_after_sha256), the bytes the principal's yes is bound to.
AFTER_COPY_SHA256 = {"person": "eb0171d94587b92206f1e595b65c765cd3325ca07479fc32c16705e19eee0e65",
                     "company": "6fec64bd279f99eca2956a723df199b9c0124ada2c35b8cd7460e6bb550d6f76"}


def approval_substitutions(kind: str) -> tuple:
    """The four substitutions scope.json names, as (filled text, the after-copy's placeholder text). The
    lock note's is the 1.0 lock note renamed v1_0_lock_note, with the principal's words as lock_note."""
    return (
        ("locked_at: '2026-10-09'\n", "locked_at: '<<AT-APPROVAL: the date of the principal word>>'\n"),
        ("(locked by Mike, 2026-10-09; 1.0 locked 2026-10-07)", "(locked by Mike, <<AT-APPROVAL: date>>; 1.0 locked 2026-10-07)"),
        (f'\nlock_note: "{LOCK_NOTE}"\nv1_0_lock_note: "{V1_0_LOCK_NOTES[kind]}"\n',
         f'\nlock_note: "{V1_0_LOCK_NOTES[kind]}"\n'),
        ("| 1.1 | 2026-10-09 |", "| 1.1 | <<AT-APPROVAL: date>> |"),
        ("confirmation amendment locked by Mike 2026-10-09;", "confirmation amendment locked by Mike <<AT-APPROVAL: date>>;"),
    )


def capsule(path: Path) -> tuple:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    assert match, path
    return yaml.safe_load(match.group(1)), text


class CapsulesSayOnePointOne(unittest.TestCase):
    """Step 1: both capsules are the approved after-copies, at 1.1, accepting 1.0 and 0.1, locked on
    the principal's word with the 1.0 lock kept beside it, and no approval placeholder left."""

    def test_both_are_at_one_point_one_and_accept_one_point_zero_and_zero_point_one(self):
        for kind, path in CAPSULES:
            with self.subTest(capsule=kind):
                fm, _text = capsule(path)
                self.assertEqual((str(fm["version"]), str(fm["supersedes_version"]), fm["compatible_capsule_versions"]),
                                 ("1.1", "1.0", ["0.1", "1.0"]))

    def test_the_lock_is_the_principal_word_with_the_one_zero_lock_kept_beside_it(self):
        for kind, path in CAPSULES:
            with self.subTest(capsule=kind):
                fm, _text = capsule(path)
                self.assertEqual((fm.get("status"), fm.get("locked_by"), str(fm.get("locked_at")),
                                  str(fm.get("v1_0_locked_at"))),
                                 ("locked", "mike-maziarz", "2026-10-09", "2026-10-07"))
                self.assertEqual(fm.get("lock_note"), LOCK_NOTE)
                self.assertEqual(fm.get("v1_0_lock_note"), V1_0_LOCK_NOTES[kind])

    def test_no_approval_placeholder_survives_and_the_dates_are_filled(self):
        for kind, path in CAPSULES:
            with self.subTest(capsule=kind):
                _fm, text = capsule(path)
                self.assertNotIn("AT-APPROVAL", text)
                self.assertIn(f"\n# {kind} - Capsule Definition v1.1 (locked by Mike, 2026-10-09; 1.0 locked 2026-10-07)\n",
                              text)
                self.assertEqual(len(re.findall(r"(?m)^\| 1\.1 \| 2026-10-09 \| ", text)), 1)
                self.assertIn(f"*{kind} capsule | v1.1, confirmation amendment locked by Mike 2026-10-09; v1.0 adopted", text)

    def test_undoing_the_four_substitutions_gives_the_approved_after_copy_back(self):
        """No other byte changed: each filled substitution occurs once, and undoing all four gives the
        after-copy the principal's yes is bound to, by sha256."""
        for kind, path in CAPSULES:
            with self.subTest(capsule=kind):
                text = path.read_text(encoding="utf-8")
                for filled, placeholder in approval_substitutions(kind):
                    self.assertEqual(text.count(filled), 1, f"{kind}: not found once: {filled[:70]!r}")
                    text = text.replace(filled, placeholder)
                self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(), AFTER_COPY_SHA256[kind])

    def test_check_8_reads_the_confirmation_explicitly_and_never_falls_back(self):
        for kind, path in CAPSULES:
            with self.subTest(capsule=kind):
                _fm, text = capsule(path)
                line = next(l for l in text.splitlines() if l.startswith(f"8. `{kind}-confirmed-cites-principal` (WARN)"))
                self.assertIn("its `confirmed_source` when that key is present, otherwise its `source`", line)
                self.assertIn("never falls back to `source`", line)


# ==== step 5: the answers ==============================================================================
#: The keys profile() asks _statements for, per list, as people_answers.profile names them.
STATEMENT_KEYS = {"facts": ("text", "as_of", "note"),
                  "affiliations": ("org", "role", "status", "since", "represents", "as_of"),
                  "roles": ("role", "as_of", "note")}
STATEMENT_ITEMS = {"facts": ("person", "facts"), "affiliations": ("person", "affiliations"),
                   "roles": ("company", "roles")}


class _Party:
    def __init__(self, uid: str, name: str, fm: dict | None = None, archived: bool = False) -> None:
        self.uid, self.name, self.fm, self.archived = uid, name, fm or {}, archived


class _Corpus:
    def __init__(self, *parties) -> None:
        self._parties = {p.uid: p for p in parties}

    def get(self, uid):
        return self._parties.get(uid)


def statement(field: str, the_item: dict) -> tuple:
    statements, caveats = _answers()._statements(PERSON_UID, {field: [the_item]}, field, STATEMENT_KEYS[field])
    return statements[0], caveats


def owner_statement(the_item: dict) -> dict:
    corpus = _Corpus(_Party(OWNER, "Odile Example"))
    owners = _answers()._owner_items(corpus, _Party(COMPANY_UID, "Acme Example", {"relationship_owners": [the_item]}))
    return owners[0]


def owner_item(**extra) -> dict:
    return dict({"rank": "ultimate", "owner": OWNER, "level": "confirmed", "declared_by": "principal",
                 "declared_on": "2026-10-09", "source": EVIDENCE}, **extra)


B4_FIELDS = {"confirmed_by": PRINCIPAL, "confirmed_on": CONFIRMED_ON, "confirmed_source": WORDS, "level_note": LEVEL_NOTE}


class AnswersShowTheConfirmation(unittest.TestCase):
    """Step 5, people_answers: a statement built from a confirmed item carries confirmed_by,
    confirmed_on, confirmed_source and level_note when the item has them, beside the source it keeps;
    flags and caveats are unchanged; an item confirmed the 1.0 way gives the statement it gave."""

    def test_a_confirmed_statement_carries_the_four_beside_its_source(self):
        for field, (kind, cls) in STATEMENT_ITEMS.items():
            with self.subTest(field=field):
                st, caveats = statement(field, b4(kind, cls))
                self.assertEqual(st["source"], EVIDENCE, "the original source is not kept on the statement")
                self.assertEqual({k: st.get(k) for k in FOUR}, B4_FIELDS)
                self.assertEqual((st["level"], st["flags"], caveats), ("confirmed", [], []))

    def test_a_one_zero_statement_has_exactly_the_shape_it_had(self):
        for field, (kind, cls) in STATEMENT_ITEMS.items():
            with self.subTest(field=field):
                st, _caveats = statement(field, item(kind, cls, source=WORDS))
                self.assertEqual(list(st), list(STATEMENT_KEYS[field]) + ["level", "flags", "source"])
                self.assertEqual((st["level"], st["source"]), ("confirmed", WORDS))

    def test_a_statement_that_is_not_confirmed_carries_no_confirmation(self):
        for field, (kind, cls) in STATEMENT_ITEMS.items():
            for level in ("sourced", "unverified"):
                with self.subTest(field=field, level=level):
                    st, _caveats = statement(field, item(kind, cls, level=level, **B4_FIELDS))
                    self.assertEqual([k for k in FOUR if k in st], [])

    def test_only_the_keys_the_item_has_are_carried(self):
        st, _caveats = statement("facts", item("person", "facts", confirmed_by=PRINCIPAL, confirmed_source=WORDS))
        self.assertEqual([k for k in FOUR if k in st], ["confirmed_by", "confirmed_source"])

    def test_a_date_is_carried_as_text_and_the_statement_stays_a_plain_object(self):
        st, _caveats = statement("facts", b4("person", "facts", confirmed_on=datetime.date(2026, 10, 9)))
        self.assertEqual(st.get("confirmed_on"), "2026-10-09")
        json.dumps(st)

    def test_flags_and_caveats_are_unchanged(self):
        flagged = b4("person", "facts", flags=["contested"], flag_note="Two sources disagree.")
        plain = item("person", "facts", flags=["contested"], flag_note="Two sources disagree.")
        st, caveats = statement("facts", flagged)
        st_plain, caveats_plain = statement("facts", plain)
        self.assertEqual((st["flags"], caveats), (st_plain["flags"], caveats_plain))
        self.assertEqual(caveats, [{"kind": "contested", "uid": PERSON_UID, "field": "facts[0]",
                                    "detail": "Two sources disagree."}])

    def test_an_owner_carries_the_confirmation_beside_its_declaration(self):
        owner = owner_statement(owner_item(**B4_FIELDS))
        self.assertEqual({k: owner.get(k) for k in FOUR}, B4_FIELDS)
        self.assertEqual((owner["level"], owner["declared_by"], owner["source"]), ("confirmed", "principal", EVIDENCE))

    def test_a_one_zero_owner_has_exactly_the_shape_it_had(self):
        owner = owner_statement(owner_item(source=WORDS))
        self.assertEqual(sorted(owner), sorted(["rank", "owner", "level", "declared_by", "declared_on", "source", "flags",
                                                "flag_note", "current", "contested", "departed"]))

    def test_a_board_seat_carries_the_confirmation(self):
        holder = _Party(PERSON_UID, "Ada Example")
        seat = _answers()._seat(holder, 0, b4("person", "affiliations", role="Director"))
        self.assertEqual({k: seat.get(k) for k in FOUR}, B4_FIELDS)
        self.assertEqual(seat["source"], EVIDENCE)
        plain = _answers()._seat(holder, 0, item("person", "affiliations", role="Director", source=WORDS))
        self.assertEqual([k for k in FOUR if k in plain], [])

    def test_the_briefing_organization_carries_the_confirmation(self):
        st, _c = statement("affiliations", b4("person", "affiliations"))
        st_plain, _c = statement("affiliations", item("person", "affiliations", source=WORDS))
        who = {"party": {"kind": "person"}, "affiliations": [st, st_plain]}
        confirmed, one_zero = _answers()._brief_organization(who, {})
        self.assertEqual({k: confirmed.get(k) for k in FOUR}, B4_FIELDS)
        self.assertEqual([k for k in FOUR if k in one_zero], [])


class TheTextShowsTheConfirmation(unittest.TestCase):
    """Step 5, tropo-people.py: who confirmed it, when, and which note holds the words, printed beside
    the source it already prints; a 1.0 statement prints exactly as before."""

    def test_a_confirmed_statement_prints_who_when_and_which_note_beside_its_source(self):
        st, _c = statement("facts", b4("person", "facts"))
        self.assertEqual(_tool()._render_statement(st),
                         f"[confirmed; source {EVIDENCE}; confirmed by {PRINCIPAL} on {CONFIRMED_ON}; words in {WORDS}; "
                         f"level note: {LEVEL_NOTE}]")

    def test_a_partial_confirmation_prints_exactly_what_the_item_has(self):
        """T115 mutant x10: 'confirmed by X on D' printed only when BOTH were present. Each field alone."""
        cases = (
            ("confirmed_on", f"[confirmed; source {EVIDENCE}; confirmed by {PRINCIPAL}; words in {WORDS}; level note: {LEVEL_NOTE}]"),
            ("confirmed_by", f"[confirmed; source {EVIDENCE}; confirmed on {CONFIRMED_ON}; words in {WORDS}; level note: {LEVEL_NOTE}]"),
            ("confirmed_source", f"[confirmed; source {EVIDENCE}; confirmed by {PRINCIPAL} on {CONFIRMED_ON}; level note: {LEVEL_NOTE}]"),
        )
        for dropped, expected in cases:
            with self.subTest(dropped=dropped):
                the_item = b4("person", "facts")
                del the_item[dropped]
                st, _c = statement("facts", the_item)
                self.assertEqual(_tool()._render_statement(st), expected)

    def test_flags_still_print_before_the_source(self):
        st, _c = statement("facts", b4("person", "facts", flags=["contested"]))
        self.assertTrue(_tool()._render_statement(st).startswith(f"[confirmed; flagged contested; source {EVIDENCE}; "
                                                                 f"confirmed by {PRINCIPAL}"))

    def test_a_one_zero_statement_prints_exactly_as_before(self):
        tool = _tool()
        st, _c = statement("facts", item("person", "facts", source=WORDS))
        self.assertEqual(tool._render_statement(st), f"[confirmed; source {WORDS}]")
        st, _c = statement("facts", item("person", "facts", source=WORDS, flags=["superseded"]))
        self.assertEqual(tool._render_statement(st), f"[confirmed; flagged superseded; source {WORDS}]")

    def test_an_interaction_statement_prints_exactly_as_before(self):
        st = {"level": "confirmed", "flags": [], "basis": "summary", "source": EVIDENCE, "level_note": "As stated."}
        self.assertEqual(_tool()._render_statement(st), f"[confirmed; basis summary; source {EVIDENCE}; level note: As stated.]")

    def test_an_owner_line_prints_the_confirmation(self):
        owner = owner_statement(owner_item(**B4_FIELDS))
        self.assertEqual(_tool()._render_owner(owner),
                         f"Ultimate owner: Odile Example [confirmed], declared by principal on 2026-10-09; "
                         f"confirmed by {PRINCIPAL} on {CONFIRMED_ON}; words in {WORDS}; level note: {LEVEL_NOTE}.")

    def test_a_one_zero_owner_line_prints_exactly_as_before(self):
        owner = owner_statement(owner_item(source=WORDS))
        self.assertEqual(_tool()._render_owner(owner),
                         "Ultimate owner: Odile Example [confirmed], declared by principal on 2026-10-09.")


# ==== a scratch Studio for the end-to-end classes ======================================================
ADA, BEA, BEA_UNACCEPTED, ACME, BOLT = "beef0000a100", "beef0000a110", "beef0000a111", "beef0000b100", "beef0000b110"
BROKEN_FACT = "Chairs the regional guild."


def _record_text(fm: dict, body: str) -> str:
    return "---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000) + "---\n" + body


def _note(uid: str, title: str, surfaced_by: str | None = None) -> str:
    fm = {"uid": uid, "type": "note", "title": title, "captured_by": "fixture", "description": title, "state": "active"}
    if surfaced_by:
        fm["surfaced_by"] = surfaced_by
    fm.update(extraction_scope="argo-private", created="2026-10-09", modified="2026-10-09", schema_version=2,
              governed_by="8dd772a0")
    return _record_text(fm, f"\n{title}\n")


def _party(uid: str, kind: str, name: str, *, stamp: str = "1.0", **lists) -> str:
    fm = {"uid": uid, "type": kind, "title": name, "name": name, "status": "active", "state": "active",
          "principal": uid if kind == "person" else OWNER, "aliases": [], "not_to_be_confused_with": [],
          "identifiers": {}, "identifier_sources": {}}
    fm.update(lists)
    fm.update(description=f"A fixture {kind}.", member_of=["2d5f9b04"], extraction_scope="argo-private",
              created="2026-10-09", created_by="fixture", created_by_activation_uid=None, modified="2026-10-09",
              modified_by="fixture", schema_version=2, capsule_version=stamp, governed_by="8dd772a0")
    return _record_text(fm, f"\n# {name}\n\n## Who\nA fixture {kind}.\n\n## Sources\n- [{EVIDENCE}]({EVIDENCE}.md)\n")


def _b4_fields(**extra) -> dict:
    return dict({"confirmed_by": PRINCIPAL, "confirmed_on": datetime.date(2026, 10, 9), "confirmed_source": WORDS,
                 "level_note": LEVEL_NOTE}, **extra)


def planted_records() -> dict:
    owner_b4 = dict(rank="ultimate", owner=OWNER, level="confirmed", declared_by="principal", declared_on="2026-10-09",
                    source=EVIDENCE, **_b4_fields())
    return {
        f"{WORDS}.md": _note(WORDS, "The principal's own words", surfaced_by=PRINCIPAL),
        f"{EVIDENCE}.md": _note(EVIDENCE, "A newsletter archive page"),
        f"{EVIDENCE_WITH_WORDS}.md": _note(EVIDENCE_WITH_WORDS, "The principal's earlier words", surfaced_by=PRINCIPAL),
        f"{NOT_WORDS}.md": _note(NOT_WORDS, "A press release"),
        f"{OWNER}.md": _party(OWNER, "person", "Odile Example"),
        f"{ADA}.md": _party(
            ADA, "person", "Ada Example",
            affiliations=[dict(org="Acme Example", role="Chief Executive", level="confirmed", source=EVIDENCE,
                               **_b4_fields())],
            facts=[dict(text="Has written a newsletter since 2019.", level="confirmed", source=EVIDENCE, as_of=None,
                        **_b4_fields()),
                   dict(text="Writes a newsletter.", level="confirmed", source=WORDS, as_of=None),
                   dict(text=BROKEN_FACT, level="confirmed", source=EVIDENCE_WITH_WORDS, as_of=None,
                        **_b4_fields(confirmed_source=NOT_WORDS))],
            relationship_owners=[owner_b4]),
        f"{ACME}.md": _party(
            ACME, "company", "Acme Example",
            roles=[dict(role="customer", level="confirmed", source=EVIDENCE, **_b4_fields())],
            facts=[dict(text="Makes anvils.", level="confirmed", source=EVIDENCE, as_of=None, **_b4_fields())],
            relationship_owners=[owner_b4]),
        f"{BEA}.md": _party(BEA, "person", "Bea Example",
                            facts=[dict(text="Edits a journal.", level="confirmed", source=WORDS, as_of=None)]),
        f"{BEA_UNACCEPTED}.md": _party(BEA_UNACCEPTED, "person", "Bea Other Example", stamp="0.9"),
        f"{BOLT}.md": _party(BOLT, "company", "Bolt Example",
                             roles=[dict(role="vendor", level="confirmed", source=WORDS)]),
    }


_BUILT: dict = {}


def scratch_studio():
    """Built once per process: a ScratchStudio from this tree, its mint registry regenerated there (from
    the scratch copy's own capsules), the records above planted, the index rebuilt."""
    if "studio" not in _BUILT:
        from support_f015e652f0dc import ScratchStudio  # noqa: PLC0415 -- only the end-to-end classes need it
        built = ScratchStudio(prefix="f015f64867df-")
        _BUILT["studio"] = built
        regen = built.run("vault/tools/tropo-generate-mint-registry.py", "--vault-path", ".")
        if regen.returncode != 0:
            raise AssertionError(f"the scratch registry could not be regenerated: {(regen.stdout + regen.stderr)[-800:]}")
        for name, text in planted_records().items():
            built.write_record(name, text)
        built.rebuild_index()
    return _BUILT["studio"]


@atexit.register
def _close_studio() -> None:
    for built in _BUILT.values():
        with contextlib.suppress(Exception):
            built.close()


class ToolPrintsTheConfirmation(unittest.TestCase):
    """Step 5 end to end, and check 8 over a real index: records written in B4's shape, read by the real
    loaders, answered by the scratch copy of tropo-people.py."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.studio = scratch_studio()

    def tool(self, *args) -> subprocess.CompletedProcess:
        return self.studio.run("vault/tools/tropo-people.py", *args)

    def test_show_prints_the_confirmation_beside_the_source(self):
        text = self.tool("show", "Ada Example")
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        confirmed = (f"confirmed by {PRINCIPAL} on 2026-10-09; words in {WORDS}; level note: {LEVEL_NOTE}")
        lines = text.stdout.splitlines()
        self.assertIn(f"Has written a newsletter since 2019. [confirmed; source {EVIDENCE}; {confirmed}]", lines)
        self.assertIn(f"Chief Executive at Acme Example [confirmed; source {EVIDENCE}; {confirmed}]", lines)
        self.assertIn(f"Ultimate owner: Odile Example [confirmed], declared by principal on 2026-10-09; {confirmed}.", lines)
        company = self.tool("show", "Acme Example")
        self.assertIn(f"Role: customer [confirmed; source {EVIDENCE}; {confirmed}]", company.stdout.splitlines())

    def test_a_one_zero_confirmed_fact_prints_as_before(self):
        self.assertIn(f"Writes a newsletter. [confirmed; source {WORDS}]", self.tool("show", "Ada Example").stdout.splitlines())

    def test_the_json_carries_the_four_and_the_text_is_its_rendering(self):
        proc = self.tool("show", "Ada Example", "--json")
        obj = json.loads(proc.stdout)
        fact = next(f for f in obj["facts"] if f["text"] == "Has written a newsletter since 2019.")
        self.assertEqual({k: fact.get(k) for k in FOUR}, B4_FIELDS)
        self.assertEqual(fact["source"], EVIDENCE)
        plain = next(f for f in obj["facts"] if f["text"] == "Writes a newsletter.")
        self.assertEqual([k for k in FOUR if k in plain], [])
        self.assertEqual(self.tool("show", "Ada Example").stdout, _tool().render(obj) + "\n")

    def test_check_8_over_the_real_index_reads_the_confirmed_source(self):
        person, _n, _d = _lib("person").run_all_person_checks(self.studio.root, only={ADA})
        self.assertEqual([f for f in person if "person-confirmed-cites-principal" in f],
                         [f"[WARN] {ADA} (person): person-confirmed-cites-principal: confirmed facts item's "
                          f"confirmed_source {NOT_WORDS} has no surfaced_by: nothing shows the principal's own words"])
        company, _n, _d = _lib("company").run_all_company_checks(self.studio.root, only={ACME})
        self.assertEqual([f for f in company if "company-confirmed-cites-principal" in f], [])


class OnePointZeroRecordsStayValid(unittest.TestCase):
    """Step 6: tropo-check-one, the reader that decides CAPSULE-VERSION, on a person and a company
    stamped 1.0 under the 1.1 capsules (compatible_capsule_versions ['0.1', '1.0']), in a scratch Studio
    whose mint registry is regenerated from its own capsules. A stamp the capsule does not accept still
    fails, so the reader is shown judging."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.studio = scratch_studio()

    def check_one(self, uid: str) -> tuple:
        proc = self.studio.run("vault/tools/tropo-check-one.py", uid, "--vault-path", str(self.studio.root))
        return proc.returncode, proc.stdout + proc.stderr

    def test_the_bound_capsules_are_one_point_one_and_accept_one_point_zero(self):
        from lib import template_leg  # noqa: PLC0415
        for kind in ("person", "company"):
            with self.subTest(type=kind):
                leg = template_leg.load_verifier_template(self.studio.root, kind)
                self.assertEqual((leg.capsule_version, leg.compatible_versions), ("1.1", ("0.1", "1.0")))
                self.assertFalse(leg.grandfathers("2026-10-09", "1.0"), "nothing is judged: the fixture is grandfathered")

    def test_a_one_zero_person_and_company_validate_clean(self):
        for uid in (BEA, BOLT):
            with self.subTest(uid=uid):
                rc, out = self.check_one(uid)
                self.assertNotIn("CAPSULE-VERSION", out)
                self.assertEqual([l for l in out.splitlines() if l.startswith(("[FAIL]", "[ERROR]"))], [], out)
                self.assertEqual(rc, 0, out)

    def test_a_stamp_the_capsule_does_not_accept_still_fails(self):
        rc, out = self.check_one(BEA_UNACCEPTED)
        self.assertIn("CAPSULE-VERSION — stamped '0.9'", out)
        self.assertEqual(rc, 1, out)


# ==== the controls (step 4) and the builder's mutants ==================================================
CASE_A, CASE_B, CASE_C, CASE_D, CASE_E = ("ConfirmedThroughConfirmedSource", "ConfirmedTheOneZeroWay",
                                          "ConfirmedWithNeither", "NotConfirmedIsSilent", "BrokenExplicitReferenceWarns")
ANSWERS, TEXT = "AnswersShowTheConfirmation", "TheTextShowsTheConfirmation"
CHECK7 = "CheckSevenStillReadsSource"
CHECK8_CLASSES = (CASE_A, CASE_B, CASE_C, CASE_D, CASE_E, CHECK7)

#: The explicit branch of each library's check 8, as written: the anchors of the controls.
PERSON_BRANCH = ('        if isinstance(item, dict) and item.get("level") == "confirmed" and "confirmed_source" in item:\n'
                 '            out.extend(_explicit_confirmation(key, item, ctx))  # 1.1: the explicit reference, alone\n'
                 '            continue\n')
COMPANY_BRANCH = ('        if "confirmed_source" in item:\n'
                  '            out.extend(_explicit_confirmation(key, item, ctx))  # 1.1: the explicit reference, alone\n'
                  '            continue\n')
EXPLICIT_CALL = ('            out.extend(_explicit_confirmation(key, item, ctx))  # 1.1: the explicit reference, alone\n'
                 '            continue\n')
FALLBACK = ('            if not _explicit_confirmation(key, item, ctx):  # CONTROL: an invalid reference falls back to source\n'
            '                continue\n')
CASE_A_TEST = "test_a_valid_confirmed_source_draws_no_check8_warning"
CASE_E_TEST = "test_each_broken_confirmed_source_warns_and_names_which"

#: name -> (kind, classes, [(file, anchor, replacement)], what it removes, tests that must fail)
MUTATIONS: dict = {
    # ---- the task's two controls, in both libraries -----------------------------------------------
    "source-only-reader-person": ("control", CHECK8_CLASSES, [(PERSON_LIB_REL, PERSON_BRANCH, "")],
                                  "person check 8 as on main: source only, the explicit branch removed", (CASE_A_TEST,)),
    "source-only-reader-company": ("control", CHECK8_CLASSES, [(COMPANY_LIB_REL, COMPANY_BRANCH, "")],
                                   "company check 8 as on main: source only, the explicit branch removed", (CASE_A_TEST,)),
    "fallback-on-invalid-person": ("control", CHECK8_CLASSES, [(PERSON_LIB_REL, EXPLICIT_CALL, FALLBACK)],
                                   "person check 8 falls back to source when the explicit reference is invalid", (CASE_E_TEST,)),
    "fallback-on-invalid-company": ("control", CHECK8_CLASSES, [(COMPANY_LIB_REL, EXPLICIT_CALL, FALLBACK)],
                                    "company check 8 falls back to source when the explicit reference is invalid", (CASE_E_TEST,)),
    # ---- the builder's mutants: partial regressions a hand would make -------------------------------
    "m01-blank-falls-back-person": ("mutant", CHECK8_CLASSES, [(
        PERSON_LIB_REL, ' and "confirmed_source" in item:\n',
        ' and "confirmed_source" in item and str(item["confirmed_source"]).strip():\n')],
        "a present but blank confirmed_source falls back to source (person)", (CASE_E_TEST,)),
    "m02-presence-becomes-truthiness-company": ("mutant", CHECK8_CLASSES, [(
        COMPANY_LIB_REL, '        if "confirmed_source" in item:\n', '        if item.get("confirmed_source"):\n')],
        "the presence test becomes a truthiness test (company)", (CASE_E_TEST,)),
    "m03-explicit-in-facts-only-person": ("mutant", CHECK8_CLASSES, [(
        PERSON_LIB_REL, ' and "confirmed_source" in item:\n', ' and "confirmed_source" in item and key == "facts":\n')],
        "the explicit reference is read in one item class only (person facts)", (CASE_A_TEST, CASE_E_TEST)),
    "m04-owners-skip-explicit-company": ("mutant", CHECK8_CLASSES, [(
        COMPANY_LIB_REL, '        if "confirmed_source" in item:\n',
        '        if "confirmed_source" in item and key != "relationship_owners":\n')],
        "the explicit reference is not read for relationship owners (company)", (CASE_A_TEST, CASE_E_TEST)),
    "m05-unresolved-silent-company": ("mutant", CHECK8_CLASSES, [(
        COMPANY_LIB_REL, '        if cited_fm is None:\n            why = f"{cited} does not resolve"\n',
        '        if cited_fm is None:\n            return []  # MUTANT\n')],
        "an unresolved explicit reference passes silently in the company library only", (CASE_E_TEST,)),
    "m06-unconfirmed-item-warned-person": ("mutant", CHECK8_CLASSES, [(
        PERSON_LIB_REL, '        if isinstance(item, dict) and item.get("level") == "confirmed" and "confirmed_source" in item:\n',
        '        if isinstance(item, dict) and "confirmed_source" in item:\n')],
        "a non-confirmed item draws a check-8 warning because the four fields are present (person)",
        ("test_an_item_not_at_confirmed_draws_nothing",)),
    "m07-one-zero-record-warned-person": ("mutant", CHECK8_CLASSES, [
        (PERSON_LIB_REL, ' and "confirmed_source" in item:\n', ':\n'),
        (PERSON_LIB_REL, '    cited = item["confirmed_source"]\n', '    cited = item.get("confirmed_source")\n')],
        "every confirmed item is read through confirmed_source, so a 1.0 record now warns (person)",
        ("test_the_statement_as_source_draws_no_warning",
         "test_a_one_zero_record_reads_line_for_line_as_the_one_zero_reader_read_it")),
    "m08-person-harmonised-to-company": ("mutant", CHECK8_CLASSES, [(
        PERSON_LIB_REL, '            if source_fm is not None and not source_fm.get("surfaced_by"):\n',
        '            if source_fm is None or not source_fm.get("surfaced_by"):\n')],
        "the key-absent path is harmonised: the person check now warns on an unresolved source",
        ("test_an_unresolved_source_keeps_each_librarys_own_behaviour",
         "test_a_one_zero_record_reads_line_for_line_as_the_one_zero_reader_read_it")),
    "m09-malformed-reads-as-unresolved-company": ("mutant", CHECK8_CLASSES, [(
        COMPANY_LIB_REL, '    elif not isinstance(cited, str) or not governed_path.is_governed_uid_shape(cited):\n',
        '    elif not isinstance(cited, str):\n')],
        "a string that is not a plain uid is looked up instead of named malformed (company)", (CASE_E_TEST,)),
    "m10-surfaced-by-ignored-person": ("mutant", CHECK8_CLASSES, [(
        PERSON_LIB_REL, '        elif not cited_fm.get("surfaced_by"):\n', '        elif False:  # MUTANT\n')],
        "an explicit reference to a record without surfaced_by passes (person)", (CASE_E_TEST,)),
    "m11-source-dropped-from-answer": ("mutant", (ANSWERS, TEXT), [(
        ANSWERS_LIB_REL, '        statement.update(level=item.get("level"), flags=flags, source=item.get("source"))\n',
        '        statement.update(level=item.get("level"), flags=flags, source=item.get("confirmed_source", item.get("source")))\n')],
        "the original source is dropped from the answer, the confirmation printed in its place",
        ("test_a_confirmed_statement_carries_the_four_beside_its_source",)),
    "m12-who-printed-not-which-note": ("mutant", (ANSWERS, TEXT), [(
        TOOL_REL, '    if item.get("confirmed_source"):\n        tags.append(f"words in {item.get(\'confirmed_source\')}")\n',
        '')],
        "confirmed_by is printed but confirmed_source is not",
        ("test_a_confirmed_statement_prints_who_when_and_which_note_beside_its_source",
         "test_an_owner_line_prints_the_confirmation")),
    "m13-unconfirmed-statement-carries-it": ("mutant", (ANSWERS, TEXT), [(
        ANSWERS_LIB_REL, '    if item.get("level") != "confirmed":\n        return {}\n', '    if False:\n        return {}\n')],
        "a statement that is not confirmed carries the confirmation fields",
        ("test_a_statement_that_is_not_confirmed_carries_no_confirmation",)),
    "m14-owner-loses-it": ("mutant", (ANSWERS, TEXT), [(
        ANSWERS_LIB_REL, '        owners[-1][2].update(_confirmation(item))\n', '')],
        "an owner's statement does not carry the confirmation", ("test_an_owner_carries_the_confirmation_beside_its_declaration",)),
    "m15-seat-loses-it": ("mutant", (ANSWERS, TEXT), [(
        ANSWERS_LIB_REL, '    seat.update(_confirmation(item))\n', '')],
        "a board seat does not carry the confirmation", ("test_a_board_seat_carries_the_confirmation",)),
    "m16-briefing-loses-it": ("mutant", (ANSWERS, TEXT), [(
        ANSWERS_LIB_REL, '        out[-1].update({key: item[key] for key in CONFIRMATION_KEYS if key in item})\n', '')],
        "the briefing's organization line does not carry the confirmation",
        ("test_the_briefing_organization_carries_the_confirmation",)),
    "m17-date-not-text": ("mutant", (ANSWERS, TEXT), [(
        ANSWERS_LIB_REL, '_text(item[key]) if key == "confirmed_on" else item[key]', 'item[key]')],
        "confirmed_on is carried as a date object, not text", ("test_a_date_is_carried_as_text_and_the_statement_stays_a_plain_object",)),
    "m18-owner-line-silent": ("mutant", (ANSWERS, TEXT), [(
        TOOL_REL, '    text += "".join(f"; {tag}" for tag in _render_confirmation(owner))\n', '')],
        "the owner line does not print the confirmation", ("test_an_owner_line_prints_the_confirmation",)),
    # ---- the T115 builder's own mutants -------------------------------------------------------------
    "m19-confirmation-printed-unconditionally": ("mutant", (ANSWERS, TEXT), [(
        TOOL_REL, '    if item.get("confirmed_by") or item.get("confirmed_on"):\n', '    if True:  # MUTANT\n')],
        "the confirmation tag prints on every statement, so a 1.0 statement no longer prints as before",
        ("test_a_one_zero_statement_prints_exactly_as_before",)),
    "m20-check7-reads-confirmation-person": ("mutant", CHECK8_CLASSES, [(
        PERSON_LIB_REL, '        source = item.get("source") if isinstance(item, dict) else None\n',
        '        source = item.get("confirmed_source", item.get("source")) if isinstance(item, dict) else None  # MUTANT\n')],
        "check 7 reads confirmed_source when the key is present (person)",
        ("test_an_unresolved_source_beside_a_valid_confirmation_is_named",
         "test_an_unresolved_confirmation_beside_a_resolving_source_is_not_check_7s")),
    "m21-check7-reads-confirmation-company": ("mutant", CHECK8_CLASSES, [(
        COMPANY_LIB_REL, '        source = item.get("source") if isinstance(item, dict) else None\n',
        '        source = item.get("confirmed_source", item.get("source")) if isinstance(item, dict) else None  # MUTANT\n')],
        "check 7 reads confirmed_source when the key is present (company)",
        ("test_an_unresolved_source_beside_a_valid_confirmation_is_named",
         "test_an_unresolved_confirmation_beside_a_resolving_source_is_not_check_7s")),
    "m22-explicit-looks-up-the-source-company": ("mutant", CHECK8_CLASSES, [(
        COMPANY_LIB_REL, '        cited_fm = ctx.source_fm(cited)\n',
        '        cited_fm = ctx.source_fm(str(item.get("source")))  # MUTANT\n')],
        "the explicit branch is taken, but the record looked up for surfaced_by is the source (company)",
        (CASE_A_TEST, "test_the_confirmed_source_is_read_and_the_source_is_not")),
    "m23-unresolved-silent-person": ("mutant", CHECK8_CLASSES, [(
        PERSON_LIB_REL, '        if cited_fm is None:\n            why = f"{cited} does not resolve"\n',
        '        if cited_fm is None:\n            return []  # MUTANT\n')],
        "an unresolved explicit reference passes silently in the person library (the key-absent "
        "person behaviour leaking into the explicit path)", (CASE_E_TEST,)),
    "m24-company-harmonised-to-person": ("mutant", CHECK8_CLASSES, [(
        COMPANY_LIB_REL, '        if source_fm is None:\n            # A5/A8:', '        if False:  # MUTANT\n            # A5/A8:')],
        "the key-absent path is harmonised the other way: the company check goes silent on an unresolved source",
        ("test_an_unresolved_source_keeps_each_librarys_own_behaviour",
         "test_a_one_zero_record_reads_line_for_line_as_the_one_zero_reader_read_it")),
    "m25-every-statement-gains-the-keys": ("mutant", (ANSWERS, TEXT), [(
        ANSWERS_LIB_REL,
        '    return {key: _text(item[key]) if key == "confirmed_on" else item[key] for key in CONFIRMATION_KEYS if key in item}\n',
        '    return {key: _text(item.get(key)) if key == "confirmed_on" else item.get(key) for key in CONFIRMATION_KEYS}\n')],
        "a confirmed statement carries all four keys (null when the item has none), so a 1.0 statement changes shape",
        ("test_a_one_zero_statement_has_exactly_the_shape_it_had", "test_only_the_keys_the_item_has_are_carried")),
    "m26-null-confirmation-falls-back-company": ("mutant", CHECK8_CLASSES, [(
        COMPANY_LIB_REL, '        if "confirmed_source" in item:\n',
        '        if item.get("confirmed_source") is not None:\n')],
        "a present but null confirmed_source falls back to source (company): presence read as non-null",
        (CASE_E_TEST, "test_a_broken_confirmation_beside_no_source_at_all_still_names_the_confirmation")),
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _child_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _stage(tmp: Path) -> Path:
    """The throwaway copy a mutation runs in: lib/, tropo-people.py, this file and its support."""
    stage = tmp / "stage"
    tools = stage / "vault" / "tools"
    shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / TOOL_REL, stage / TOOL_REL)
    (tools / "tests").mkdir()
    for rel in (TEST_REL, SUPPORT_REL):
        shutil.copy2(ROOT / rel, stage / rel)
    return stage


def _run_classes(stage: Path, classes) -> tuple:
    proc = subprocess.run([sys.executable, "-B", str(stage / TEST_REL), *classes, "-v"], cwd=stage, env=_child_env(),
                          capture_output=True, text=True, timeout=1800)
    out = proc.stdout + proc.stderr
    ran = re.search(r"^Ran (\d+) test", out, re.M)
    if proc.returncode == 0:
        verdict = "passed"
    elif re.search(r"^FAILED \(failures=\d+\)$", out, re.M):
        verdict = "assertion"
    elif re.search(r"^FAILED \(failures=\d+, errors=\d+\)$", out, re.M):
        verdict = "mixed"
    else:
        verdict = "error"
    return verdict, int(ran.group(1)) if ran else 0, out


def run_mutation(name: str) -> int:
    kind, classes, edits, why, must_fail = MUTATIONS[name]
    print(f"{kind} {name}: {why}")
    real_before = {rel: _sha256((ROOT / rel).read_bytes()) for rel, _a, _r in edits}
    tmp = Path(tempfile.mkdtemp(prefix=f"f015f64867df-{name}-"))
    originals: dict = {}
    try:
        stage = _stage(tmp)
        for rel in real_before:
            originals[rel] = (stage / rel).read_bytes()
            print(f"  {rel}: sha256 {_sha256(originals[rel])} (the real file's {real_before[rel]})")
        verdict, ran, out = _run_classes(stage, classes)
        if verdict != "passed" or ran == 0:
            print(f"  CONTROL REFUSED: {' '.join(classes)} not green unmutated ({verdict}, ran {ran})\n{out[-1500:]}")
            return 2
        print(f"  baseline: {' '.join(classes)} green unmutated, ran {ran}")
        for rel, anchor, replacement in edits:
            path = stage / rel
            text = path.read_text(encoding="utf-8")
            hits = text.count(anchor)
            print(f"  anchor in {rel}: found {hits} time(s)")
            if hits != 1:
                print(f"  CONTROL DID NOT APPLY: {name}")
                return 2
            mutated = text.replace(anchor, replacement)
            path.write_text(mutated, encoding="utf-8")
            if mutated == text or path.read_text(encoding="utf-8") != mutated:
                print(f"  CONTROL DID NOT APPLY: {name}: {rel} does not hold the mutation")
                return 2
            print(f"  mutation took: {rel} sha256 {_sha256(path.read_bytes())}")
        verdict, ran, out = _run_classes(stage, classes)
        failed = sorted(set(re.findall(r"^FAIL: (\w+) \(", out, re.M)))
        errored = sorted(set(re.findall(r"^ERROR: (\w+) \(", out, re.M)))
        print(f"  mutated: {verdict}, ran {ran}; failed {failed}; errored {errored}")
        first = next((line for line in out.splitlines() if line.startswith("AssertionError")), "")
        if first:
            print(f"  first assertion: {first[:300]}")
        if verdict == "passed":
            print(f"MISSED {name}")
            return 0
        if verdict != "assertion":
            print(f"ERROR {name}: the classes went {verdict}, not red by assertion alone\n{out[-2000:]}")
            return 2
        missing = [test for test in must_fail if test not in failed]
        if missing:
            print(f"ERROR {name}: red, but not by the named test(s) {missing}")
            return 2
        print(f"CAUGHT {name}: red by assertion, the named test(s) {list(must_fail)} among the failures")
        return 1
    finally:
        for rel, data in originals.items():
            (stage / rel).write_bytes(data)
            restored = _sha256((stage / rel).read_bytes())
            print(f"  restored {rel}: sha256 {restored} {'equal' if restored == _sha256(data) else 'DIFFERS'} to the original")
        for rel, before in real_before.items():
            after = _sha256((ROOT / rel).read_bytes())
            print(f"  real {rel}: sha256 {after} {'unchanged' if after == before else 'CHANGED'}")
        shutil.rmtree(tmp, ignore_errors=True)


def control_main(argv: list) -> int | None:
    if "--list-controls" in argv:
        for name, (kind, classes, _edits, why, _must) in MUTATIONS.items():
            print(f"{name} ({kind}, {' '.join(classes)}): {why}")
        return 0
    if "--all-controls" in argv:
        verdicts = {}
        for name in MUTATIONS:
            verdicts[name] = run_mutation(name)
            print()
        words = {1: "CAUGHT", 0: "MISSED", 2: "COULD NOT AIM / ERROR"}
        print("summary:")
        for name, code in verdicts.items():
            print(f"  {words[code]:<22} {MUTATIONS[name][0]:<8} {name}")
        print(f"caught {sum(1 for c in verdicts.values() if c == 1)} of {len(verdicts)}")
        return 1 if all(code == 1 for code in verdicts.values()) else 0
    if "--control" in argv:
        index = argv.index("--control")
        if index + 1 >= len(argv) or argv[index + 1] not in MUTATIONS:
            print(f"CONTROL REFUSED: name one of {sorted(MUTATIONS)}")
            return 2
        return run_mutation(argv[index + 1])
    return None


if __name__ == "__main__":
    _code = control_main(sys.argv)
    if _code is not None:
        sys.exit(_code)
    unittest.main()
