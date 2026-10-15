#!/usr/bin/env python3
"""ERM B2 (dev-spec f01569bcd334): the company and interaction types, behind OS callers.

Built by Argus A209's B2 sub-builder, 2026-10-06, on the B1 branch (f015e652f0dc).

STEP 1 OF THE BUILD, ON PURPOSE. The source kit's own proof comes first: every negative
control, positive control and must-not-fire group of the two reference verifiers'
`selftest` (company_verify.py and interaction_verify.py, the record kit at the source
Studio's commit 9307654), ported case for case against lib/company_checks.py and
lib/interaction_checks.py. Where an amendment changes a grade the case says so; none is
weakened to fit.

Each acceptance criterion of the spec then has one test class here, named in that
criterion's `verify.command`, and each criterion's control is a `--control <name>` entry
(run `--list-controls`). A control is staged: the COMMITTED tip is checked out in a
throwaway worktree, the class must be green there unmutated, the mutation is applied by an
anchor that must occur exactly once ("mutation applied once"), and the class must then
fail by assertion. The real tree is never touched, so it never needs restoring.
"""
from __future__ import annotations

import ast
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
from unittest import mock

import yaml

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from support_f015e652f0dc import FIXTURE_IDENTITY, ScratchStudio  # noqa: E402

TEST_REL = "vault/tools/tests/test_company_interaction_checks_f01569bcd334.py"
SPEC_UID = "f01569bcd334"
SOURCE_CAPSULE_COMMIT = "cca66f3"
SOURCE_KIT_COMMIT = "9307654"

CAPSULES = ROOT / "vault" / "capsules"
COMPANY_CAPSULE = CAPSULES / "tropo-company.capsule.md"
INTERACTION_CAPSULE = CAPSULES / "tropo-interaction.capsule.md"
COMPANY_TEMPLATE = CAPSULES / "templates" / "company.template.md"
INTERACTION_TEMPLATE = CAPSULES / "templates" / "interaction.template.md"
CAPSULE_DEFINITION = CAPSULES / "tropo-capsule-definition.capsule.md"
ENTITY_CAPSULE = CAPSULES / "tropo-entity.capsule.md"
TASK_CAPSULE = CAPSULES / "tropo-task.capsule.md"
COMPANY_LIB = TOOLS / "lib" / "company_checks.py"
INTERACTION_LIB = TOOLS / "lib" / "interaction_checks.py"
DIRECT_CONTACT_LIB = TOOLS / "lib" / "direct_contact.py"
PERSON_LIB = TOOLS / "lib" / "person_checks.py"


def _cc():
    from lib import company_checks  # noqa: PLC0415 -- a module under test
    return company_checks


def _ic():
    from lib import interaction_checks  # noqa: PLC0415 -- a module under test
    return interaction_checks


def _dc():
    from lib import direct_contact  # noqa: PLC0415 -- a module under test
    return direct_contact


def _pc():
    from lib import personal_contact  # noqa: PLC0415 -- a module under test
    return personal_contact


def of_check(found: list, check: str, grade: str | None = None) -> list:
    return [f for f in found if f[1] == check and (grade is None or f[0] == grade)]


def fired(found: list) -> set:
    return {f[1] for f in found}


def split_record(text: str):
    """(frontmatter mapping, body) of a record's text."""
    match = re.match(r"\A---\n(.*?)\n---[ \t]*\n?(.*)\Z", text, re.S)
    assert match, text[:200]
    return yaml.safe_load(match.group(1)), match.group(2)


def section(text: str, heading: str, *, last: bool = False) -> str:
    """The body of one '## heading' section, through the next '## ' heading. `last` takes the
    final one: a capsule's fenced §Template copy can carry the same heading earlier."""
    start = text.rindex(f"\n## {heading}") if last else text.index(f"\n## {heading}")
    end = text.find("\n## ", start + 1)
    return text[start:end if end != -1 else None]


def numbered_rule(text: str, number: int) -> str:
    rules = section(text, "Governance Rules")
    match = re.search(rf"^{number}\. (.+)$", rules, re.M)
    assert match, f"rule {number} not found"
    return match.group(1)


# ==== the company kit's self-test, ported =========================================================
def company_good() -> dict:
    """company_verify.py good(): the positive control's record."""
    return {'uid': 'deadbeef0010', 'type': 'company', 'title': 'Acme Example', 'name': 'Acme Example',
            'status': 'proposed', 'state': 'active', 'principal': 'deadbeef0001', 'aliases': ['Acme'],
            'not_to_be_confused_with': [], 'identifiers': {},
            'roles': [{'role': 'customer', 'level': 'sourced', 'source': 'src1'}],
            'facts': [{'text': 'Makes anvils.', 'level': 'unverified', 'source': 'src1', 'as_of': None}],
            'relationship_owners': []}


COMPANY_OWNER = {'uid': 'deadbeef0001', 'type': 'person', 'name': 'Ada Example', 'status': 'active', 'state': 'active'}
COMPANY_OTHER = {'uid': 'deadbeef0011', 'type': 'company', 'name': 'Bolt Sample', 'aliases': ['Bolt'],
                 'status': 'active', 'state': 'active',
                 'identifiers': {'crm_id': 'C-4471', 'email_domain': 'bolt.example'}}
SRC_OK = {'issuer': 'Example CRM', 'source': 'src1', 'as_of': '2026-10-03'}


def company_ctx(companies: dict | None = None, current=None):
    """company_verify.py selftest()'s fake Studio: one person, two companies, three
    resolvable sources, one of them (srcm) carrying the principal's own words."""
    cc = _cc()
    return cc.Ctx({'deadbeef0001': COMPANY_OWNER},
                  companies if companies is not None else {'deadbeef0010': company_good(), 'deadbeef0011': COMPANY_OTHER},
                  current=current,
                  resolve=lambda u: 'x' if u in ('src1', 'srcm', 'deadbeef0001', 'deadbeef0010', 'deadbeef0011') else None,
                  source_fm=lambda u: {'surfaced_by': 'mike'} if u == 'srcm' else ({} if u == 'src1' else None))


def company_verify(fm: dict, extra: str = '', ctx=None) -> list:
    """The kit verified yaml.safe_dump(fm) + extra as the raw file; the port keeps the two
    surfaces: the frontmatter as written, and the extra text as the record's body."""
    return _cc().check_record(fm, extra, ctx or company_ctx(), frontmatter_text=yaml.safe_dump(fm))


def _owner_item(rank='ultimate', owner='deadbeef0001', **extra):
    return dict({'rank': rank, 'owner': owner, 'level': 'confirmed', 'source': 'srcm'}, **extra)


#: The kit's 31 negative controls, in its order: (check, grade, mutation, extra body text).
COMPANY_KIT_NEGATIVE_CONTROLS = (
    ('company-type-literal', 'ERROR', lambda f: f.update(type='note'), ''),
    ('company-name-present', 'ERROR', lambda f: f.update(name='Someone Else'), ''),
    ('company-status-enum', 'ERROR', lambda f: f.update(status='review'), ''),
    ('company-state-matches-status', 'ERROR', lambda f: f.update(status='archived'), ''),
    ('company-principal-valid', 'ERROR', lambda f: f.update(principal='deadbeef0010'), ''),     # itself
    ('company-principal-valid', 'ERROR', lambda f: f.update(principal='deadbeef0099'), ''),     # not a person
    ('company-principal-valid', 'ERROR', lambda f: f.update(principal='<!-- REQUIRED: the uid of the person record -->'), ''),
    ('company-levels-valid', 'ERROR', lambda f: f['facts'].append({'text': 'x', 'level': 'maybe', 'source': 'src1'}), ''),
    ('company-sources-resolve', 'WARN', lambda f: f['facts'].append({'text': 'x', 'level': 'sourced', 'source': 'nope'}), ''),
    ('company-confirmed-cites-principal', 'WARN', lambda f: f['facts'].append({'text': 'x', 'level': 'confirmed', 'source': 'src1'}), ''),
    ('company-identifiers-valid', 'ERROR', lambda f: f.update(identifiers={'crm_id': 'C-1'}), ''),
    ('company-identifiers-valid', 'ERROR', lambda f: f.update(identifiers={'crm_id': 'C-1'},
                                                              identifier_sources={'crm_id': {'issuer': 'X', 'source': 'src1'}}), ''),
    ('company-identifiers-valid', 'ERROR', lambda f: f.update(identifiers={}, identifier_sources={'crm_id': dict(SRC_OK)}), ''),
    ('company-identifiers-valid', 'ERROR', lambda f: f.update(identifiers={'phone': 'x'}, identifier_sources={'phone': dict(SRC_OK)}), ''),
    ('company-identifiers-valid', 'ERROR', lambda f: f.update(identifiers={'email_domain': 'sales@acme.example'}), ''),
    ('company-identifiers-valid', 'ERROR', lambda f: f.update(identifiers={'email_domain': 'https://acme.example/about'}), ''),
    ('company-no-contact-details', 'ERROR', lambda f: None, 'Write to sales@acme.example today.'),
    ('company-no-contact-details', 'ERROR', lambda f: None, 'Switchboard 617-555-0142.'),
    ('company-no-contact-details', 'ERROR', lambda f: None, 'London office +44 20 7946 0958.'),
    ('company-no-contact-details', 'ERROR', lambda f: None, 'Delhi office +91 98765 43210.'),
    ('company-owners-valid', 'ERROR', lambda f: f.update(relationship_owners=[_owner_item(), _owner_item()]), ''),
    ('company-owners-valid', 'ERROR', lambda f: f.update(relationship_owners=[_owner_item(rank='first')]), ''),
    ('company-owners-valid', 'ERROR', lambda f: f.update(relationship_owners=[_owner_item(owner='deadbeef0011')]), ''),
    ('company-active-has-anchor', 'WARN', lambda f: (f.update(status='active'), f.update(roles=[], facts=[])), ''),
    ('company-alias-collision', 'WARN', lambda f: f.update(aliases=['Bolt']), ''),
    ('company-merged-into-resolves', 'ERROR', lambda f: f.update(merged_into='deadbeef0011'), ''),
    ('company-merged-into-resolves', 'ERROR', lambda f: f.update(status='archived', state='archived', merged_into='deadbeef0001'), ''),
    ('company-roles-valid', 'ERROR', lambda f: f['roles'].append({'role': 'friend', 'level': 'sourced', 'source': 'src1'}), ''),
    ('company-identifier-collision', 'WARN', lambda f: f.update(identifiers={'crm_id': 'C-4471'},
                                                                identifier_sources={'crm_id': dict(SRC_OK)}), ''),
    ('company-flags-valid', 'ERROR', lambda f: f['facts'].append({'text': 'x', 'level': 'sourced', 'source': 'src1', 'flags': ['wrong']}), ''),
    ('company-flags-valid', 'ERROR', lambda f: f['roles'][0].update(flags=[]), ''),
)


def run_company_kit_controls() -> list:
    out = []
    for check, grade, mutate, extra in COMPANY_KIT_NEGATIVE_CONTROLS:
        fm = copy.deepcopy(company_good())
        mutate(fm)
        out.append((check, grade, company_verify(fm, extra)))
    return out


class CompanyKitControls(unittest.TestCase):
    """The company kit's own proof: one positive control, 31 negative controls covering its
    17 checks, and seven groups that must not fire."""

    def test_positive_control_is_clean(self):
        self.assertEqual(company_verify(company_good()), [])

    def test_thirty_one_negative_controls_each_fire_their_check_at_their_grade(self):
        results = run_company_kit_controls()
        self.assertEqual(len(results), 31)
        for check, grade, found in results:
            with self.subTest(check=check, grade=grade):
                self.assertTrue(of_check(found, check, grade), found)
        self.assertEqual(len({c for c, _g, _f in results}), 17)

    def test_must_not_fire_groups(self):
        fm = company_good(); fm['aliases'] = ['Bolt']; fm['not_to_be_confused_with'] = ['Bolt Sample']
        self.assertFalse(of_check(company_verify(fm), 'company-alias-collision'), 'a declared collision still warned')
        fm = company_good(); fm.update(identifiers={'crm_id': 'C-4471'}, identifier_sources={'crm_id': dict(SRC_OK)},
                                      not_to_be_confused_with=['Bolt Sample'])
        self.assertFalse(of_check(company_verify(fm), 'company-identifier-collision'), 'a declared identifier collision warned')
        fm = company_good(); fm['identifiers'] = {'email_domain': 'acme.example', 'directory_id': 'D-9'}
        fm['identifier_sources'] = {'directory_id': dict(SRC_OK)}
        found = company_verify(fm, 'Its staff use acme.example addresses.')
        self.assertFalse([f for f in found if f[1] in ('company-identifiers-valid', 'company-no-contact-details')], found)
        found = company_verify(company_good(), 'Signed 2026-10-03; ARR of $1,200,000 in FY2026-27; v1.102.0.')
        self.assertFalse(of_check(found, 'company-no-contact-details'), 'a date or amount was read as a phone number')
        fm = company_good(); fm.update(status='archived', state='archived', merged_into='deadbeef0011')
        found = company_verify(fm)
        self.assertFalse([f for f in found if f[1] in ('company-merged-into-resolves', 'company-state-matches-status')], found)
        fm = company_good(); fm['facts'].append({'text': 'x', 'level': 'sourced', 'source': 'src1',
                                                'flags': ['contested', 'superseded'], 'flag_note': 'two sources disagree'})
        self.assertFalse(of_check(company_verify(fm), 'company-flags-valid'), 'valid flags were flagged')
        fm = company_good(); fm.update(status='active', roles=[], facts=[], identifiers={'crm_id': 'C-9'},
                                      identifier_sources={'crm_id': dict(SRC_OK)})
        self.assertFalse(of_check(company_verify(fm), 'company-active-has-anchor'), 'an identifier did not anchor')


# ==== the interaction kit's self-test, ported =====================================================
KIT_TODAY = datetime.date(2026, 10, 3)


def interaction_good() -> dict:
    """interaction_verify.py good(): the positive control's record."""
    return {'uid': 'deadbeef0020', 'type': 'interaction', 'title': '2026-08-14 Ada writes to Bob', 'status': 'active',
            'state': 'active', 'interaction_type': 'email', 'occurrence': 'occurred', 'occurred': '2026-08-14',
            'participants': [{'party': 'deadbeef0001', 'name': 'Ada Example', 'role': 'author'},
                             {'party': 'deadbeef0002', 'name': 'Bob Sample', 'role': 'recipient'}],
            'source': {'uid': 'src1', 'where': 'the 14 Aug email', 'basis': 'primary'},
            'level': 'unverified', 'summary': 'Ada asked Bob for an introduction.'}


def kit_confirmer(label: str):
    """The kit wrote confirmed_by: mike; here a founder slug the principal identity reads."""
    return None if label == 'mike' else 'does not resolve to a principal of this Studio: an unresolved actor'


def interaction_ctx(today=KIT_TODAY, parties=None):
    ic = _ic()
    return ic.Ctx(parties if parties is not None else {'deadbeef0001': 'person', 'deadbeef0002': 'person', 'deadbeef0010': 'company'},
                  resolve=lambda u: 'x' if u in ('src1', 'srcm', 'srcn', 'deadbeef0001', 'deadbeef0002', 'deadbeef0010', 'note0001') else None,
                  source_fm=lambda u: {'surfaced_by': 'mike'} if u == 'srcm' else ({} if u in ('src1', 'srcn') else None),
                  today=today, confirmer=kit_confirmer)


def interaction_verify(fm: dict, extra: str = '', ctx=None) -> list:
    return _ic().check_record(fm, extra, ctx or interaction_ctx(), frontmatter_text=yaml.safe_dump(fm))


def meeting(fm, **kw):
    fm.update(interaction_type='meeting', participants=[{'party': 'deadbeef0001', 'name': 'Ada Example', 'role': 'attended'},
                                                        {'party': 'deadbeef0002', 'name': 'Bob Sample', 'role': 'attended'}])
    fm.update(kw)


#: The kit's 37 negative controls, in its order. One grade differs, and says why.
INTERACTION_KIT_NEGATIVE_CONTROLS = (
    ('interaction-type-literal', 'ERROR', lambda f: f.update(type='note'), ''),
    ('interaction-status-enum', 'ERROR', lambda f: f.update(status='review'), ''),
    ('interaction-status-enum', 'ERROR', lambda f: f.update(status='archived'), ''),
    ('interaction-title-present', 'ERROR', lambda f: f.update(title=''), ''),
    ('interaction-title-present', 'ERROR', lambda f: f.update(title='x' * 161), ''),
    ('interaction-kind-enum', 'ERROR', lambda f: f.update(interaction_type='telepathy'), ''),
    ('interaction-occurrence-valid', 'ERROR', lambda f: f.update(occurrence='maybe'), ''),
    ('interaction-occurrence-valid', 'ERROR', lambda f: f.update(occurred='last week'), ''),
    ('interaction-occurrence-valid', 'ERROR', lambda f: f.update(occurred='2026-13'), ''),
    ('interaction-occurrence-valid', 'ERROR', lambda f: f.update(occurred='2026-02-30'), ''),
    # A5 (f01569bcd334): the kit graded a null date with no occurred_note WARN; a new record is ERROR now
    # (a 0.1 record keeps the WARN; ZeroPointOneStaysValid holds that).
    ('interaction-undated-explained', 'ERROR', lambda f: f.update(occurred=None), ''),
    ('interaction-future-not-occurred', 'ERROR', lambda f: f.update(occurred='2026-12-01'), ''),
    ('interaction-future-not-occurred', 'ERROR', lambda f: f.update(occurred='2026-11'), ''),
    ('interaction-scheduled-no-attendance', 'ERROR', lambda f: meeting(f, occurrence='scheduled', occurred='2026-12-01'), ''),
    ('interaction-participants-valid', 'ERROR', lambda f: f.update(participants=[]), ''),
    ('interaction-participants-valid', 'ERROR', lambda f: f['participants'].append({'party': None, 'name': 'Zed', 'role': 'friend'}), ''),
    ('interaction-participants-valid', 'ERROR', lambda f: f['participants'].append(
        {'party': 'deadbeef0010', 'name': 'The board', 'role': 'recipient', 'group': True}), ''),
    ('interaction-roles-fit-type', 'ERROR', lambda f: f['participants'].append({'party': 'deadbeef0010', 'name': 'Acme', 'role': 'attended'}), ''),
    ('interaction-required-roles', 'ERROR', lambda f: f.update(participants=[{'party': 'deadbeef0002', 'name': 'Bob Sample', 'role': 'recipient'}]), ''),
    ('interaction-required-roles', 'ERROR', lambda f: f.update(interaction_type='introduction', participants=[
        {'party': 'deadbeef0001', 'name': 'Ada Example', 'role': 'introducer'},
        {'party': 'deadbeef0002', 'name': 'Bob Sample', 'role': 'introduced'}]), ''),
    ('interaction-parties-resolve', 'WARN', lambda f: f['participants'].append({'party': None, 'name': 'Jim Nobody', 'role': 'cc'}), ''),
    ('interaction-parties-resolve', 'WARN', lambda f: f['participants'].append({'party': 'deadbeef0099', 'name': 'Ghost', 'role': 'cc'}), ''),
    ('interaction-party-kind', 'ERROR', lambda f: f['participants'].append({'party': 'note0001', 'name': 'A Note', 'role': 'cc'}), ''),
    ('interaction-source-valid', 'ERROR', lambda f: f['source'].update(basis='rumour'), ''),
    ('interaction-source-valid', 'ERROR', lambda f: f.update(source={'uid': 'src1', 'basis': 'primary'}), ''),
    ('interaction-source-resolves', 'WARN', lambda f: f['source'].update(uid='nope'), ''),
    ('interaction-level-valid', 'ERROR', lambda f: f.update(level='maybe'), ''),
    ('interaction-level-valid', 'ERROR', lambda f: f.update(summary=''), ''),
    ('interaction-confirmed-complete', 'ERROR', lambda f: f.update(level='confirmed'), ''),
    ('interaction-confirmed-cites-principal', 'WARN', lambda f: f.update(level='confirmed', confirmed_by='mike',
                                                                         confirmed_on='2026-10-02', confirmed_source='srcn'), ''),
    ('interaction-summary-not-sourced', 'WARN', lambda f: (f.update(level='sourced'), f['source'].update(basis='summary')), ''),
    ('interaction-no-personal-contact', 'ERROR', lambda f: None, 'Ada wrote from ada@home.example.'),
    ('interaction-no-personal-contact', 'ERROR', lambda f: None, 'Call 617-555-0142.'),
    ('interaction-no-personal-contact', 'ERROR', lambda f: None, 'Her German mobile is +49 30 23125 042.'),
    ('interaction-no-personal-contact', 'ERROR', lambda f: None, 'Tokyo line +81 3-1234-5678.'),
    ('interaction-flags-valid', 'ERROR', lambda f: f.update(flags=['wrong']), ''),
    ('interaction-flags-valid', 'ERROR', lambda f: f.update(flags=[]), ''),
)


def run_interaction_kit_controls() -> list:
    out = []
    for check, grade, mutate, extra in INTERACTION_KIT_NEGATIVE_CONTROLS:
        fm = copy.deepcopy(interaction_good())
        mutate(fm)
        out.append((check, grade, interaction_verify(fm, extra)))
    return out


class InteractionKitControls(unittest.TestCase):
    """The interaction kit's own proof: one positive control, 37 negative controls covering
    its 21 checks, and six groups that must not fire."""

    def test_positive_control_is_clean(self):
        self.assertEqual(interaction_verify(interaction_good()), [])

    def test_thirty_seven_negative_controls_each_fire_their_check_at_their_grade(self):
        results = run_interaction_kit_controls()
        self.assertEqual(len(results), 37)
        for check, grade, found in results:
            with self.subTest(check=check, grade=grade):
                self.assertTrue(of_check(found, check, grade), found)
        self.assertEqual(len({c for c, _g, _f in results}), 21)

    def test_must_not_fire_groups(self):
        fm = interaction_good(); meeting(fm, occurrence='scheduled', occurred=None, occurred_note='Set for next week; no day given.')
        for p in fm['participants']:
            p['role'] = 'invited'
        self.assertEqual(interaction_verify(fm), [], 'a clean scheduled meeting was flagged')
        for value in ('2026-03', '2026-10', '2026', 2026):
            fm = interaction_good(); fm['occurred'] = value
            found = [f for f in interaction_verify(fm) if f[1] in ('interaction-occurrence-valid', 'interaction-future-not-occurred')]
            self.assertEqual(found, [], f'a partial date {value!r} was flagged')
        fm = interaction_good(); fm['interaction_type'] = 'introduction'
        fm['participants'] = [{'party': 'deadbeef0001', 'name': 'Ada Example', 'role': 'introducer'},
                              {'party': 'deadbeef0002', 'name': 'Bob Sample', 'role': 'introduced'},
                              {'party': 'deadbeef0010', 'name': 'Acme', 'role': 'introduced_to'},
                              {'party': 'deadbeef0002', 'name': 'Bob Sample', 'role': 'recipient'}]
        self.assertEqual(interaction_verify(fm), [], 'an introduction with a copied recipient was flagged')
        fm = interaction_good(); fm['participants'].append({'party': None, 'name': 'The board', 'role': 'cc', 'group': True})
        found = [f for f in interaction_verify(fm) if f[1] in ('interaction-parties-resolve', 'interaction-participants-valid')]
        self.assertEqual(found, [], 'a group was flagged')
        fm = interaction_good(); fm.update(level='confirmed', confirmed_by='mike', confirmed_on='2026-10-02', confirmed_source='srcm',
                                          flags=['contested'], flag_note='the date is disputed')
        self.assertEqual(interaction_verify(fm), [], 'a clean confirmed interaction was flagged')
        found = interaction_verify(interaction_good(), 'Met 2026-10-03T09:30:00Z; budget $1,200,000 for FY2026-27.')
        self.assertFalse(of_check(found, 'interaction-no-personal-contact'), 'a date or amount was read as a phone number')


# ==== record texts for scratch Studios ============================================================
def record_text(fm: dict, body: str) -> str:
    return "---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000) + "---\n\n" + body


def person_fm(uid: str, name: str, **changes) -> dict:
    fm = {'uid': uid, 'type': 'person', 'title': name, 'name': name, 'status': 'proposed', 'state': 'active',
          'principal': uid, 'aliases': [], 'not_to_be_confused_with': [], 'identifiers': {}, 'identifier_sources': {},
          'affiliations': [], 'facts': [], 'relationship_owners': [], 'extraction_scope': 'argo-private',
          'created': '2026-10-05', 'created_by': 'fixture', 'created_by_activation_uid': None,
          'modified': '2026-10-05', 'modified_by': 'fixture', 'schema_version': 2, 'capsule_version': '1.0',
          'governed_by': '8dd772a0'}
    fm.update(changes)
    return fm


def person_text(uid: str, name: str, who: str = 'A fixture person.', **changes) -> str:
    return record_text(person_fm(uid, name, **changes),
                       f"# {name}\n\n## Who\n{who}\n\n## Sources\nNone yet; the record holds no facts.\n")


def company_fm(uid: str, name: str, **changes) -> dict:
    fm = {'uid': uid, 'type': 'company', 'title': name, 'name': name, 'status': 'proposed', 'state': 'active',
          'principal': None, 'aliases': [], 'not_to_be_confused_with': [], 'identifiers': {}, 'identifier_sources': {},
          'roles': [], 'facts': [], 'relationship_owners': [], 'extraction_scope': 'argo-private',
          'created': '2026-10-05', 'created_by': 'fixture', 'created_by_activation_uid': None,
          'modified': '2026-10-05', 'modified_by': 'fixture', 'schema_version': 2, 'capsule_version': '1.0',
          'governed_by': '8dd772a0'}
    fm.update(changes)
    return fm


def company_text(uid: str, name: str, who: str = 'A fixture company.', **changes) -> str:
    return record_text(company_fm(uid, name, **changes),
                       f"# {name}\n\n## Who\n{who}\n\n## Sources\nNone yet; the record holds no facts.\n")


def interaction_fm(uid: str, title: str, participants: list, source_uid: str, **changes) -> dict:
    fm = {'uid': uid, 'type': 'interaction', 'title': title, 'status': 'active', 'state': 'active',
          'interaction_type': 'email', 'occurrence': 'occurred', 'occurred': '2026-10-01',
          'participants': participants, 'source': {'uid': source_uid, 'where': 'the email itself', 'basis': 'primary'},
          'level': 'unverified', 'summary': 'A fixture exchange about the quarterly plan.',
          'extraction_scope': 'argo-private', 'created': '2026-10-05', 'created_by': 'fixture',
          'created_by_activation_uid': None, 'modified': '2026-10-05', 'modified_by': 'fixture',
          'schema_version': 2, 'capsule_version': '1.0', 'governed_by': '8dd772a0'}
    fm.update(changes)
    return fm


def interaction_text(uid: str, title: str, participants: list, source_uid: str,
                     what: str = 'A fixture exchange about the quarterly plan.', **changes) -> str:
    return record_text(interaction_fm(uid, title, participants, source_uid, **changes),
                       f"# {title}\n\n## What happened\n{what}\n\n## Sources\nThe source record named in source.uid.\n")


def note_text(uid: str, title: str, **changes) -> str:
    fm = {'uid': uid, 'type': 'note', 'title': title, 'status': 'active', 'state': 'active',
          'created': '2026-10-05', 'created_by': 'fixture', 'schema_version': 2, 'governed_by': '8dd772a0'}
    fm.update(changes)
    return record_text(fm, f"# {title}\n\nA fixture source.\n")


def principal_text(uid: str, name: str, principal_class: str, aliases=()) -> str:
    fm = {'uid': uid, 'type': 'principal', 'principal_class': principal_class, 'name': name, 'title': name,
          'status': 'active', 'state': 'active', 'slug_aliases': list(aliases), 'created': '2026-10-05',
          'created_by': 'fixture', 'schema_version': 2, 'governed_by': '8dd772a0'}
    return record_text(fm, f"# {name}\n\nA fixture principal.\n")


def party(uid, name, role, **extra) -> dict:
    return dict({'party': uid, 'name': name, 'role': role}, **extra)


def section_of(out: str, title: str) -> str:
    start = out.find(f"\n--- {title}")
    assert start != -1, f"tropo-validate printed no {title} section"
    end = out.find("\n--- ", start + 1)
    return out[start:end if end != -1 else None]


# ==== AC1 ===========================================================================================
def _rows(registry_bytes: bytes, type_name: str) -> list:
    return [row for row in json.loads(registry_bytes.decode('utf-8'))['types'] if row['type'] == type_name]


#: The four fields the interaction scaffold leaves unfilled, and the checks that name each.
SCAFFOLD_FIELDS = {
    'interaction-kind-enum': 'interaction_type',
    'interaction-occurrence-valid': 'occurred',
    'interaction-participants-valid': 'participants',
    'interaction-parties-resolve': 'participants',
    'interaction-source-valid': 'source',
    'interaction-source-resolves': 'source',
}


class BothAreMintable(unittest.TestCase):
    """AC1: the generator lists company and interaction as human; --list-types names both; a
    minted company passes every ERROR check at status proposed with principal null; a minted
    interaction is the scaffold as the template births it and its checks name exactly its
    unfilled fields; a filled one passes with zero ERRORs. Mint runs only the generic tier."""

    ADA, BEN, SOURCE = 'beef0000ada1', 'beef0000be11', 'beef00005c01'

    @classmethod
    def setUpClass(cls):
        cls.studio = ScratchStudio(prefix='b2-mint-', strict=False)
        root = str(cls.studio.root)
        cls.generated = cls.studio.run('vault/tools/tropo-generate-mint-registry.py', '--vault-path', root)
        cls.checked = cls.studio.run('vault/tools/tropo-generate-mint-registry.py', '--vault-path', root, '--check')
        cls.listed = cls.studio.run('vault/tools/tropo-mint-id.py', '--list-types')
        cls.company = cls.studio.run('vault/tools/tropo-mint-id.py', '--type', 'company', '--author', 'stranger',
                                     '--title', 'Example Co')
        cls.interaction = cls.studio.run('vault/tools/tropo-mint-id.py', '--type', 'interaction', '--author', 'stranger',
                                         '--title', '2026-10-05 call with Ada')
        # The scaffold as mint wrote it, kept before any test fills the file.
        cls.scaffold = None
        if cls.interaction.returncode == 0:
            uid = cls.interaction.stdout.strip().splitlines()[-1]
            path = next((p for p in (cls.studio.root / 'vault' / 'files').glob('*.md') if uid in p.name), None)
            cls.scaffold = path.read_text(encoding='utf-8') if path else None

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def minted(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        uid = proc.stdout.strip().splitlines()[-1]
        path = next(p for p in (self.studio.root / 'vault' / 'files').glob('*.md') if uid in p.name)
        return uid, path

    def test_the_committed_registry_is_current_and_names_both_human(self):
        from lib import template_leg  # noqa: PLC0415
        try:
            expected = template_leg.build_mint_registry_bytes(ROOT)
        except template_leg.TemplateLegError as exc:
            self.fail(f'the registry cannot be generated from this tree: {exc}')
        committed = (ROOT / template_leg.MINT_REGISTRY_REL).read_bytes()
        self.assertEqual(committed, expected, 'vault/capsules/mint-registry.json is stale')
        for type_name in ('company', 'interaction'):
            with self.subTest(type=type_name):
                rows = _rows(committed, type_name)
                self.assertEqual([(r['mint_mode'], r['capsule_version']) for r in rows],
                                 [('human', {'company': '1.1', 'interaction': '1.0'}[type_name])])
                self.assertEqual(rows[0]['mint_template'], f'vault/capsules/templates/{type_name}.template.md')

    def test_the_generator_regenerates_with_both_human(self):
        self.assertEqual(self.studio.bootstrap.returncode, 0, self.studio.bootstrap.stdout[-800:])
        self.assertEqual(self.generated.returncode, 0, self.generated.stderr)
        self.assertEqual(self.checked.returncode, 0, self.checked.stderr)
        from lib import template_leg  # noqa: PLC0415
        registry = (self.studio.root / template_leg.MINT_REGISTRY_REL).read_bytes()
        for type_name in ('company', 'interaction'):
            self.assertEqual([r['mint_mode'] for r in _rows(registry, type_name)], ['human'])

    def test_list_types_names_both(self):
        self.assertEqual(self.listed.returncode, 0, self.listed.stderr)
        self.assertIn('company', self.listed.stdout.split())
        self.assertIn('interaction', self.listed.stdout.split())

    def test_a_minted_company_is_proposed_with_no_principal_and_passes_every_error_check(self):
        uid, path = self.minted(self.company)
        findings, n, defects = _cc().run_all_company_checks(self.studio.root, only={uid})
        self.assertEqual(n, 1, findings)
        self.assertEqual([f for f in findings if f.startswith('[ERROR]')], [])
        self.assertEqual(defects, 0)
        fm, _body = split_record(path.read_text(encoding='utf-8'))
        self.assertEqual((fm['type'], fm['status'], fm['principal'], fm['title'], fm['name'], fm['capsule_version']),
                         ('company', 'proposed', None, 'Example Co', 'Example Co', '1.1'))

    def test_a_minted_interaction_is_the_scaffold_and_its_checks_name_exactly_the_unfilled_fields(self):
        uid, _path = self.minted(self.interaction)
        self.assertIsNotNone(self.scaffold)
        fm, body = split_record(self.scaffold)
        self.assertEqual((fm['status'], fm['state'], fm['level'], fm['occurrence'], fm['capsule_version']),
                         ('active', 'active', 'unverified', 'occurred', '1.0'))
        found = _ic().check_record(fm, body, _ic().Ctx(), uid=uid)
        checks = fired(found)
        self.assertLessEqual(checks, set(SCAFFOLD_FIELDS), f'a finding outside the unfilled fields: {found}')
        self.assertEqual({SCAFFOLD_FIELDS[c] for c in checks}, {'interaction_type', 'occurred', 'participants', 'source'})
        for check, field in (('interaction-kind-enum', 'interaction_type'), ('interaction-occurrence-valid', 'occurred'),
                             ('interaction-participants-valid', 'participants'), ('interaction-source-valid', 'source')):
            with self.subTest(field=field):
                errors = of_check(found, check, 'ERROR')
                self.assertTrue(errors, found)
                self.assertTrue(all(field in m and 'placeholder' in m for _g, _c, m in errors), errors)

    def test_a_filled_interaction_passes_with_zero_errors(self):
        uid, path = self.minted(self.interaction)
        fm, body = split_record(path.read_text(encoding='utf-8'))
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        self.studio.write_record(f'{self.ADA}.md', person_text(self.ADA, 'Ada Example'))
        self.studio.write_record(f'{self.BEN}.md', person_text(self.BEN, 'Ben Example'))
        self.studio.write_record(f'{self.SOURCE}.md', note_text(self.SOURCE, 'Call notes, 2026-10-05'))
        fm.update(interaction_type='call', occurred=today,
                  participants=[party(self.ADA, 'Ada Example', 'attended'), party(self.BEN, 'Ben Example', 'attended')],
                  source={'uid': self.SOURCE, 'where': 'the notes, first paragraph', 'basis': 'primary'},
                  summary='Ada and Ben agreed the plan for the pilot.')
        body = body.replace(next(line for line in body.splitlines() if 'REQUIRED' in line and 'summary' in line),
                            'Ada and Ben agreed the plan for the pilot.')
        body = body.replace(next(line for line in body.splitlines() if 'REQUIRED' in line), 'The call notes, linked above.')
        path.write_text(record_text(fm, body), encoding='utf-8')
        self.studio.rebuild_index()
        findings, n, defects = _ic().run_all_interaction_checks(self.studio.root, only={uid})
        self.assertEqual(n, 1, findings)
        self.assertEqual([f for f in findings if f.startswith('[ERROR]')], [])
        self.assertEqual(defects, 0)

    def test_no_new_interaction_state(self):
        self.assertEqual(set(_ic().STATUSES), {'active', 'archived'})
        machine = section(INTERACTION_CAPSULE.read_text(encoding='utf-8'), 'State Machine')
        self.assertIn('active -> archived', machine)
        self.assertEqual(set(re.findall(r'^\| `([a-z]+)` \|', machine, re.M)), {'active', 'archived'})

    def test_mint_runs_only_the_generic_tier(self):
        mint = (TOOLS / 'tropo-mint-id.py').read_text(encoding='utf-8')
        for name in ('company_checks', 'interaction_checks', 'direct_contact'):
            self.assertNotIn(name, mint)


# ==== AC2 ===========================================================================================
def _isolated_company_controls():
    """(check, mutation, extra): one per check, each firing that check and no other."""
    return (
        ('company-type-literal', lambda f: f.update(type='note'), ''),
        ('company-name-present', lambda f: f.update(name='Someone Else'), ''),
        ('company-status-enum', lambda f: f.update(status='review'), ''),
        ('company-state-matches-status', lambda f: f.update(status='archived'), ''),
        ('company-principal-valid', lambda f: f.update(principal='deadbeef0099'), ''),
        ('company-levels-valid', lambda f: f['facts'].append({'text': 'x', 'level': 'maybe', 'source': 'src1'}), ''),
        ('company-sources-resolve', lambda f: f['facts'].append({'text': 'x', 'level': 'sourced', 'source': 'nope'}), ''),
        ('company-confirmed-cites-principal', lambda f: f['facts'].append({'text': 'x', 'level': 'confirmed', 'source': 'src1'}), ''),
        ('company-identifiers-valid', lambda f: f.update(identifiers={'crm_id': 'C-1'}), ''),
        ('company-no-contact-details', lambda f: None, 'Switchboard 617-555-0142.'),
        ('company-owners-valid', lambda f: f.update(relationship_owners=[_owner_item(), _owner_item()]), ''),
        ('company-active-has-anchor', lambda f: f.update(status='active', roles=[], facts=[]), ''),
        ('company-alias-collision', lambda f: f.update(aliases=['Bolt']), ''),
        ('company-merged-into-resolves', lambda f: f.update(merged_into='deadbeef0011'), ''),
        ('company-roles-valid', lambda f: f['roles'].append({'role': 'friend', 'level': 'sourced', 'source': 'src1'}), ''),
        ('company-identifier-collision', lambda f: f.update(identifiers={'crm_id': 'C-4471'}, identifier_sources={'crm_id': dict(SRC_OK)}), ''),
        ('company-flags-valid', lambda f: f['facts'].append({'text': 'x', 'level': 'sourced', 'source': 'src1', 'flags': ['wrong']}), ''),
        ('company-no-people-list', lambda f: f.update(members=['deadbeef0001']), ''),
    )


def _isolated_interaction_controls():
    def scheduled_past(f):
        f.update(occurrence='scheduled', occurred='2026-09-01')

    def attended_and_invited(f):
        meeting(f)
        f['participants'] = [party('deadbeef0001', 'Ada Example', 'attended'), party('deadbeef0001', 'Ada Example', 'invited')]

    return (
        ('interaction-type-literal', lambda f: f.update(type='note'), ''),
        ('interaction-status-enum', lambda f: f.update(status='review'), ''),
        ('interaction-title-present', lambda f: f.update(title='2026-08-14 ' + 'x' * 160), ''),
        ('interaction-kind-enum', lambda f: f.update(interaction_type='telepathy'), ''),
        ('interaction-occurrence-valid', lambda f: f.update(occurrence='maybe'), ''),
        ('interaction-undated-explained', lambda f: f.update(occurred=None), ''),
        ('interaction-future-not-occurred', lambda f: f.update(occurred='2026-12-01'), ''),
        ('interaction-scheduled-no-attendance', lambda f: meeting(f, occurrence='scheduled', occurred='2026-12-01'), ''),
        ('interaction-participants-valid', lambda f: f['participants'].append(party('deadbeef0002', 'Bob Sample', 'friend')), ''),
        ('interaction-roles-fit-type', lambda f: f['participants'].append(party('deadbeef0010', 'Acme', 'attended')), ''),
        ('interaction-required-roles', lambda f: f.update(participants=[party('deadbeef0002', 'Bob Sample', 'recipient')]), ''),
        ('interaction-parties-resolve', lambda f: f['participants'].append(party(None, 'Jim Nobody', 'cc')), ''),
        ('interaction-party-kind', lambda f: f['participants'].append(party('note0001', 'A Note', 'cc')), ''),
        ('interaction-source-valid', lambda f: f['source'].update(basis='rumour'), ''),
        ('interaction-source-resolves', lambda f: f['source'].update(uid='nope'), ''),
        ('interaction-level-valid', lambda f: f.update(level='maybe'), ''),
        ('interaction-confirmed-complete', lambda f: f.update(level='confirmed'), ''),
        ('interaction-confirmed-cites-principal', lambda f: f.update(level='confirmed', confirmed_by='mike', confirmed_on='2026-10-02',
                                                                     confirmed_source='srcn'), ''),
        ('interaction-summary-not-sourced', lambda f: (f.update(level='sourced'), f['source'].update(basis='summary')), ''),
        ('interaction-no-personal-contact', lambda f: None, 'Call 617-555-0142.'),
        ('interaction-flags-valid', lambda f: f.update(flags=['wrong']), ''),
        ('interaction-title-date-first', lambda f: f.update(title='Ada writes to Bob'), ''),
        ('interaction-summary-short', lambda f: f.update(summary='One thing. A second thing. A third thing.'), ''),
        ('interaction-scheduled-not-past', scheduled_past, ''),
        ('interaction-parties-distinct', attended_and_invited, ''),
        ('interaction-confirmed-by-principal', lambda f: f.update(level='confirmed', confirmed_by='nobody', confirmed_on='2026-10-02',
                                                                  confirmed_source='srcm'), ''),
    )


def capsule_check_list(path: Path) -> list:
    """[(id, grade)] from a capsule's numbered Validation Checks list, in order."""
    checks = section(path.read_text(encoding='utf-8'), 'Validation Checks')
    return re.findall(r'^\d+\. `([a-z][a-z-]+)` \((ERROR|WARN)\b', checks, re.M)


class ChecksHaveCallers(unittest.TestCase):
    """AC2: one entry per type in the check-family shape, called by tropo-validate's two
    sections (plain and customer mode) and check-one's two DISPATCHER rows; every check id in
    each capsule's list has a negative control that fires exactly that check; the positive
    fixtures fire none; the current index is checked and the union is context."""

    ADA = 'beef0000ada1'
    SOURCE = 'beef00005c01'
    BAD_COMPANY, CLEAN_COMPANY, OLD_COMPANY, MERGED_COMPANY = 'beef0000bc01', 'beef0000cc01', 'beef0000ac01', 'beef0000ac02'
    BAD_INTERACTION, CLEAN_INTERACTION = 'beef0000bd01', 'beef0000cd01'

    @classmethod
    def setUpClass(cls):
        cls.studio = s = ScratchStudio(prefix='b2-callers-')
        s.write_record(f'{cls.ADA}.md', person_text(cls.ADA, 'Ada Example'))
        s.write_record(f'{cls.SOURCE}.md', note_text(cls.SOURCE, 'A source email'))
        # active with no principal (check 5) and a UK mobile in the body (check 10)
        s.write_record(f'{cls.BAD_COMPANY}.md', company_text(cls.BAD_COMPANY, 'Planted Error Ltd', status='active',
                                                             who='Reached on 07700 900123 last spring.',
                                                             identifiers={'email_domain': 'planted.example'}))
        s.write_record(f'{cls.CLEAN_COMPANY}.md', company_text(cls.CLEAN_COMPANY, 'Clean Example Co'))
        # an archived company is context, never a target; a current one merged into it resolves
        s.write_record(f'{cls.OLD_COMPANY}.md', company_text(cls.OLD_COMPANY, 'Old Example Co', status='archived', state='archived'))
        s.write_record(f'{cls.MERGED_COMPANY}.md', company_text(cls.MERGED_COMPANY, 'Old Example Dup', status='archived',
                                                                state='archived', merged_into=cls.OLD_COMPANY))
        parts = [party(cls.ADA, 'Ada Example', 'author'), party(cls.CLEAN_COMPANY, 'Clean Example Co', 'recipient')]
        # a participant that is a note (check 13) and a phone number in the summary (check 20)
        s.write_record(f'{cls.BAD_INTERACTION}.md', interaction_text(
            cls.BAD_INTERACTION, '2026-10-01 Ada writes to Clean Example', parts + [party(cls.SOURCE, 'A source email', 'cc')],
            cls.SOURCE, summary='Ada asked for a call on +44 20 7946 0958.'))
        s.write_record(f'{cls.CLEAN_INTERACTION}.md', interaction_text(
            cls.CLEAN_INTERACTION, '2026-10-01 Ada writes to Clean Example', parts, cls.SOURCE))
        s.rebuild_index()
        root = str(s.root)
        cls.check_one = {u: s.run('vault/tools/tropo-check-one.py', u, '--vault-path', root)
                         for u in (cls.BAD_COMPANY, cls.CLEAN_COMPANY, cls.BAD_INTERACTION, cls.CLEAN_INTERACTION)}
        cls.validate = s.run('vault/tools/tropo-validate.py', '--vault-path', root, '--no-emit')
        cls.validate_customer = s.run('vault/tools/tropo-validate.py', '--vault-path', root, '--no-emit', '--customer')

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def expected(self):
        return {
            'company': (f'[ERROR] {self.BAD_COMPANY} (company): company-principal-valid',
                        f'[ERROR] {self.BAD_COMPANY} (company): company-no-contact-details'),
            'interaction': (f'[ERROR] {self.BAD_INTERACTION} (interaction): interaction-party-kind',
                            f'[ERROR] {self.BAD_INTERACTION} (interaction): interaction-no-personal-contact'),
        }

    def test_the_entries_have_the_family_shape(self):
        for type_name, run, ids, bad, clean in (
                ('company', _cc().run_all_company_checks, _cc().CHECK_IDS, self.BAD_COMPANY, self.CLEAN_COMPANY),
                ('interaction', _ic().run_all_interaction_checks, _ic().CHECK_IDS, self.BAD_INTERACTION, self.CLEAN_INTERACTION)):
            with self.subTest(type=type_name):
                result = run(self.studio.root)
                self.assertIsInstance(result, tuple)
                findings, n, defects = result
                self.assertEqual(n, 2, findings)            # current records only; the archived ones are context
                for line in findings:
                    self.assertRegex(line, rf'^\[(ERROR|WARN)\] beef0000[0-9a-f]{{4}} \({type_name}\): ')
                    self.assertIn(line.split(': ')[1], ids)
                self.assertEqual(defects, sum(1 for line in findings if line.startswith('[ERROR]')))
                self.assertEqual(defects, 2, findings)
                only, n_only, _d = run(self.studio.root, only={clean})
                self.assertEqual((only, n_only), ([], 1))

    def test_the_union_is_context(self):
        findings, n, _d = _cc().run_all_company_checks(self.studio.root, only={self.MERGED_COMPANY})
        self.assertEqual(n, 1)
        self.assertFalse([f for f in findings if 'company-merged-into-resolves' in f], findings)

    def test_check_one_reports_the_planted_errors(self):
        for type_name, uid in (('company', self.BAD_COMPANY), ('interaction', self.BAD_INTERACTION)):
            with self.subTest(type=type_name):
                proc = self.check_one[uid]
                out = proc.stdout + proc.stderr
                for line in self.expected()[type_name]:
                    self.assertIn(line, out)
                self.assertEqual(proc.returncode, 1, out)

    def test_check_one_passes_the_clean_records(self):
        for uid in (self.CLEAN_COMPANY, self.CLEAN_INTERACTION):
            with self.subTest(uid=uid):
                proc = self.check_one[uid]
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def assert_sections(self, proc):
        for type_name, title in (('company', 'company records'), ('interaction', 'interaction records')):
            with self.subTest(type=type_name):
                block = section_of(proc.stdout, title)
                self.assertIn(f'[FAIL] 2 {type_name} record(s) checked; 2 ERROR', block)
                for line in self.expected()[type_name]:
                    self.assertIn(line, block)

    def test_validate_reports_the_planted_errors(self):
        self.assert_sections(self.validate)

    def test_validate_reports_them_in_customer_mode_too(self):
        self.assert_sections(self.validate_customer)

    def test_every_capsule_check_has_a_control_that_fires_exactly_it(self):
        for type_name, capsule, ids, controls, good, verify in (
                ('company', COMPANY_CAPSULE, _cc().CHECK_IDS, _isolated_company_controls(), company_good, company_verify),
                ('interaction', INTERACTION_CAPSULE, _ic().CHECK_IDS, _isolated_interaction_controls(), interaction_good,
                 interaction_verify)):
            with self.subTest(type=type_name):
                listed = [check for check, _grade in capsule_check_list(capsule)]
                self.assertEqual(listed, list(ids))
                self.assertEqual([c for c, _m, _e in controls], listed)
                self.assertEqual(verify(good()), [])
                for check, mutate, extra in controls:
                    fm = good()
                    mutate(fm)
                    found = verify(fm, extra)
                    self.assertEqual(fired(found), {check}, (check, found))


# ==== AC3 ===========================================================================================
FORBIDDEN_NAMES = re.compile(r'mindbridge|\bcosmo\b|cosmo-c\d|agents/cosmo|02-outbox|/Users/', re.I)
HARD_CODED_HEX_LENGTH = re.compile(r'\[0-9a-f\]\{(?:8|12)|\{(?:8|12)\}')
UID_TOKEN = re.compile(r'(?<![0-9a-z])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)(?:[0-9a-f]{12}|[0-9a-f]{8})(?![0-9a-z])')
ADOPTED_FILES = (COMPANY_CAPSULE, INTERACTION_CAPSULE, COMPANY_TEMPLATE, INTERACTION_TEMPLATE,
                 COMPANY_LIB, INTERACTION_LIB, DIRECT_CONTACT_LIB)


def provenance_exempt(line: str) -> bool:
    """Source credit may name the source Studio and its author: a line that carries one of the
    two source commits, an author or created_by line, or a 0.1 changelog row (history)."""
    return (SOURCE_CAPSULE_COMMIT in line or SOURCE_KIT_COMMIT in line
            or re.match(r'^(author|created_by): ', line) is not None or line.startswith('| 0.1'))


def studio_specific_lines() -> list:
    """(file, line number, line) for each operative mention of another Studio."""
    hits = []
    for path in ADOPTED_FILES:
        for lineno, line in enumerate(path.read_text(encoding='utf-8').splitlines(), start=1):
            if FORBIDDEN_NAMES.search(line) and not provenance_exempt(line):
                hits.append((path.relative_to(ROOT).as_posix(), lineno, line.strip()[:120]))
    return hits


def operative_strings(path: Path) -> list:
    """Every string constant in a module that is not a docstring."""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


class NothingStudioSpecific(unittest.TestCase):
    """AC3, amendment A1: no other Studio's name, crew, path, hard-coded uid length or
    unresolved governance uid in the adopted files (provenance is credit and exempt); owner
    argus; a fresh Studio from the ship selection, holding none of the source Studio's files,
    adopts both types whole."""

    def test_no_operative_mention_of_another_studio(self):
        self.assertEqual(studio_specific_lines(), [])

    def test_provenance_names_the_source_commits_without_depending_on_them(self):
        for path in (COMPANY_CAPSULE, INTERACTION_CAPSULE):
            with self.subTest(capsule=path.name):
                fm, _body = split_record(path.read_text(encoding='utf-8'))
                self.assertEqual(fm['owner'], 'argus')
                self.assertIn(SOURCE_CAPSULE_COMMIT, fm['provenance_note'])
                self.assertIn(SOURCE_KIT_COMMIT, fm['provenance_note'])

    def test_the_libraries_hard_code_no_uid_length_and_no_uid(self):
        for path in (COMPANY_LIB, INTERACTION_LIB, DIRECT_CONTACT_LIB):
            with self.subTest(lib=path.name):
                strings = operative_strings(path)
                self.assertEqual([s for s in strings if HARD_CODED_HEX_LENGTH.search(s)], [])
                self.assertEqual([s for s in strings if UID_TOKEN.search(s)], [])
                source = path.read_text(encoding='utf-8')
                self.assertNotIn('8dd772a0', source)
                self.assertNotRegex(source, r'(?m)^\s*(import|from) (contact_scan|route2)\b')

    def test_a_fresh_studio_holding_none_of_the_source_studios_files_adopts_both_types(self):
        studio = ship_studio()
        held = [p.relative_to(studio.root).as_posix() for p in studio.root.rglob('*') if p.is_file()]
        self.assertEqual([p for p in held if re.search(r'mindbridge|agents/cosmo', p, re.I)], [])
        for rel in ('vault/capsules/tropo-company.capsule.md', 'vault/capsules/tropo-interaction.capsule.md',
                    'vault/capsules/templates/company.template.md', 'vault/capsules/templates/interaction.template.md',
                    'vault/tools/lib/company_checks.py', 'vault/tools/lib/interaction_checks.py'):
            self.assertIn(rel, held)
        for type_name in ('company', 'interaction'):
            self.assertEqual(studio.mints[type_name].returncode, 0, studio.mints[type_name].stdout + studio.mints[type_name].stderr)
        for title in ('company records', 'interaction records'):
            block = section_of(studio.validate.stdout, title)
            self.assertRegex(block, r'\[(PASS|WARN|FAIL)\] \d+ (company|interaction) record\(s\) checked')

    def test_the_templates_govern_by_uids_a_fresh_studio_resolves(self):
        """governed_by names a record the ship selection carries; the only other uid is the
        member_of default every shipped template already carries, which mint grounds to the
        Studio's own inbox when it is not live there (tropo-mint-id _ground_member_of)."""
        studio = ship_studio()
        task_head = (CAPSULES / 'templates' / 'task.template.md').read_text(encoding='utf-8').split('\n---\n', 1)[0]
        shared_default = set(UID_TOKEN.findall(re.search(r'(?ms)^member_of:\n(.*?)^\S', task_head).group(1)))
        for path in (COMPANY_TEMPLATE, INTERACTION_TEMPLATE):
            with self.subTest(template=path.name):
                head = path.read_text(encoding='utf-8').split('\n---\n', 1)[0]
                governed_by = re.search(r'(?m)^governed_by: (\S+)', head).group(1)
                self.assertIn(governed_by, studio.shipped_uids)
                tokens = set(UID_TOKEN.findall(head))
                self.assertLessEqual(tokens - studio.shipped_uids, shared_default, tokens - studio.shipped_uids)


# ==== AC4 ===========================================================================================
class PrincipalRequiredFromActive(unittest.TestCase):
    """AC4, amendment A2: proposed may carry principal null; active requires a person that
    resolves and is not the record itself; a non-null principal is checked at every status;
    the template births null."""

    CHECK = 'company-principal-valid'

    def found(self, **changes):
        fm = company_good()
        for key, value in changes.items():
            if value is _ABSENT:
                fm.pop(key, None)
            else:
                fm[key] = value
        return of_check(company_verify(fm), self.CHECK)

    def test_proposed_with_no_principal_passes(self):
        self.assertEqual(self.found(principal=None), [])
        self.assertEqual(self.found(principal=_ABSENT), [])

    def test_active_with_no_principal_is_an_error(self):
        for value in (None, _ABSENT, ''):
            with self.subTest(principal=value):
                found = self.found(status='active', principal=value)
                self.assertEqual([g for g, _c, _m in found], ['ERROR'], found)

    def test_active_principal_must_resolve_to_a_person_and_not_be_itself(self):
        self.assertEqual(self.found(status='active'), [])
        for value in ('deadbeef0010', 'deadbeef0011', 'deadbeef0099'):
            with self.subTest(principal=value):
                self.assertEqual([g for g, _c, _m in self.found(status='active', principal=value)], ['ERROR'])

    def test_a_proposed_company_with_a_principal_is_checked_the_same_way(self):
        for value in ('deadbeef0010', 'deadbeef0011', 'deadbeef0099', '<!-- REQUIRED: a person -->'):
            with self.subTest(principal=value):
                self.assertEqual([g for g, _c, _m in self.found(principal=value)], ['ERROR'])

    def test_the_template_births_null(self):
        line = next(l for l in COMPANY_TEMPLATE.read_text(encoding='utf-8').splitlines() if l.startswith('principal:'))
        self.assertRegex(line, r'^principal: null\b')
        self.assertNotIn('REQUIRED', line)

    def test_a_zero_one_record_keeps_the_warn(self):
        self.assertEqual([g for g, _c, _m in self.found(status='active', principal=None, capsule_version='0.1')], ['WARN'])


_ABSENT = object()


# ==== AC5 ===========================================================================================
class OwnerHandover(unittest.TestCase):
    """AC5, amendment A3: only owner items flagged neither superseded nor retracted count
    toward the one-ultimate rule."""

    CHECK = 'company-owners-valid'

    def found(self, *owners):
        fm = company_good()
        fm['relationship_owners'] = list(owners)
        return of_check(company_verify(fm), self.CHECK)

    def test_a_superseded_old_owner_beside_a_live_new_one_passes(self):
        self.assertEqual(self.found(_owner_item(flags=['superseded'], flag_note='handed over'), _owner_item()), [])

    def test_a_retracted_old_owner_beside_a_live_new_one_passes(self):
        self.assertEqual(self.found(_owner_item(flags=['retracted']), _owner_item()), [])

    def test_two_live_ultimates_fail(self):
        self.assertEqual([g for g, _c, _m in self.found(_owner_item(), _owner_item())], ['ERROR'])

    def test_a_contested_ultimate_still_counts(self):
        self.assertTrue(self.found(_owner_item(flags=['contested']), _owner_item()))

    def test_a_flagged_only_ultimate_list_fails_nothing(self):
        self.assertEqual(self.found(_owner_item(flags=['superseded']), _owner_item(flags=['retracted'])), [])


# ==== AC6 ===========================================================================================
class AnchorsAndCollisions(unittest.TestCase):
    """AC6, amendment A4: a retracted confirmed item is no anchor; collisions compare current
    companies only; a not_to_be_confused_with pairing silences both ways; a merge survivor
    stops warning once its duplicate is archived (through the real index)."""

    def test_a_retracted_confirmed_item_is_no_anchor(self):
        fm = company_good()
        fm.update(status='active', roles=[], facts=[{'text': 'x', 'level': 'confirmed', 'source': 'srcm', 'flags': ['retracted']}])
        self.assertTrue(of_check(company_verify(fm), 'company-active-has-anchor', 'WARN'))
        fm['facts'][0]['flags'] = ['superseded']
        self.assertEqual(of_check(company_verify(fm), 'company-active-has-anchor'), [])

    def collisions(self, other: dict, mine: dict | None = None) -> list:
        fm = mine or company_good()
        ctx = company_ctx({'deadbeef0010': fm, 'deadbeef0011': other})
        return [f for f in company_verify(fm, ctx=ctx)
                if f[1] in ('company-alias-collision', 'company-identifier-collision')]

    def test_a_current_duplicate_warns(self):
        mine = company_good(); mine.update(aliases=['Bolt'], identifiers={'crm_id': 'C-4471'}, identifier_sources={'crm_id': dict(SRC_OK)})
        self.assertEqual(fired(self.collisions(dict(COMPANY_OTHER), mine)),
                         {'company-alias-collision', 'company-identifier-collision'})

    def test_an_archived_or_merged_duplicate_never_warns(self):
        for state in ({'status': 'archived', 'state': 'archived'},
                      {'status': 'archived', 'state': 'archived', 'merged_into': 'deadbeef0010'}):
            with self.subTest(state=state):
                mine = company_good(); mine.update(aliases=['Bolt'], identifiers={'crm_id': 'C-4471'},
                                                   identifier_sources={'crm_id': dict(SRC_OK)})
                self.assertEqual(self.collisions(dict(COMPANY_OTHER, **state), mine), [])

    def test_the_pairing_is_symmetric(self):
        mine = company_good(); mine.update(aliases=['Bolt'], identifiers={'crm_id': 'C-4471'}, identifier_sources={'crm_id': dict(SRC_OK)})
        other = dict(COMPANY_OTHER, not_to_be_confused_with=['Acme Example'])
        self.assertEqual(self.collisions(other, mine), [], 'the other record names this one; the pair must be silent')
        mine['not_to_be_confused_with'] = ['Bolt Sample']
        self.assertEqual(self.collisions(dict(COMPANY_OTHER), mine), [], 'this record names the other')

    def test_a_merge_survivor_stops_warning_once_its_duplicate_is_archived(self):
        survivor, duplicate = 'beef0000aa01', 'beef0000aa02'
        shared = dict(aliases=['Halden'], identifiers={'crm_id': 'C-9'},
                      identifier_sources={'crm_id': {'issuer': 'CRM', 'source': 'beef00005c01', 'as_of': '2026-10-01'}})
        studio = ScratchStudio(prefix='b2-merge-')
        try:
            studio.write_record('beef00005c01.md', note_text('beef00005c01', 'A CRM export'))
            studio.write_record(f'{survivor}.md', company_text(survivor, 'Halden Capital', **shared))
            studio.write_record(f'{duplicate}.md', company_text(duplicate, 'Halden Capital Partners', **shared))
            studio.rebuild_index()
            before, _n, _d = _cc().run_all_company_checks(studio.root, only={survivor})
            self.assertEqual({line.split(': ')[1] for line in before},
                             {'company-alias-collision', 'company-identifier-collision'}, before)
            studio.write_record(f'{duplicate}.md', company_text(duplicate, 'Halden Capital Partners', status='archived',
                                                                state='archived', merged_into=survivor, **shared))
            studio.rebuild_index()
            after, n, _d = _cc().run_all_company_checks(studio.root)
            self.assertEqual(n, 1, after)
            self.assertEqual(after, [], 'the survivor still warns about its archived duplicate')
        finally:
            studio.close()


# ==== AC7 ===========================================================================================
def rule_table(path: Path) -> list:
    """[(rule cell, [check ids], reason or None)] from 'Rules and the checks that hold them'."""
    text = path.read_text(encoding='utf-8')
    start = text.index('### Rules and the checks that hold them')
    end = text.index('\n### ', start + 1)
    rows = []
    for line in text[start:end].splitlines():
        if not line.startswith('| ') or line.startswith('| Rule | Held by') or line.startswith('|---'):
            continue
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        held = cells[1]
        if held.startswith('none:'):
            rows.append((cells[0], [], held[len('none:'):].strip()))
        else:
            rows.append((cells[0], re.findall(r'`([a-z][a-z-]+)`', held), None))
    return rows


class CapsulesAndChecksAgree(unittest.TestCase):
    """AC7, amendment A5: each capsule's rules and check list say what its library does, and
    the disagreements the readers found are closed."""

    TYPES = (('company', COMPANY_CAPSULE, _cc), ('interaction', INTERACTION_CAPSULE, _ic))

    def test_the_check_list_is_the_library_in_order_with_its_grades(self):
        for type_name, capsule, lib in self.TYPES:
            with self.subTest(type=type_name):
                mod = lib()
                self.assertEqual(capsule_check_list(capsule), [(c, mod.CHECK_GRADES[c]) for c in mod.CHECK_IDS])

    def test_every_rule_names_checks_the_library_has_and_every_check_has_a_rule(self):
        for type_name, capsule, lib in self.TYPES:
            with self.subTest(type=type_name):
                ids = set(lib().CHECK_IDS)
                rows = rule_table(capsule)
                named = {check for _rule, checks, _reason in rows for check in checks}
                self.assertEqual(sorted(named - ids), [], 'a rule names a check the library lacks')
                self.assertEqual(sorted(ids - named), [], 'a check no rule names')
                for rule, checks, reason in rows:
                    self.assertTrue(checks or reason, f'{rule}: neither checks nor a reason')
                rules = section(capsule.read_text(encoding='utf-8'), 'Governance Rules')
                numbers = {int(n) for n in re.findall(r'^(\d+)\. \*\*', rules, re.M)}
                in_table = {int(n) for rule, _c, _r in rows for n in re.findall(r'^Rule (\d+)\b', rule)}
                self.assertEqual(in_table, numbers)

    def test_the_street_address_rule_is_a_warn_shape_and_is_checked(self):
        text = COMPANY_CAPSULE.read_text(encoding='utf-8')
        self.assertIn('a street address is a WARN shape check: a number, a street word and a place', numbered_rule(text, 5))
        found = company_verify(company_good(), 'Its office is at 221B Baker Street, London.')
        self.assertEqual([g for g, _c, _m in of_check(found, 'company-no-contact-details')], ['WARN'], found)

    def test_the_contact_key_list_is_the_capsules_and_matches_whole_words(self):
        text = COMPANY_CAPSULE.read_text(encoding='utf-8')
        line = next(l for l in text.splitlines() if l.startswith('**Contact keys**'))
        listed = re.findall(r'`([a-z_]+)`', line.split('):', 1)[1].split('.')[0])
        self.assertEqual(listed, list(_cc().CONTACT_KEYS))
        for key, bad in (('excellence_id', False), ('mobile_phone', True), ('cell', True), ('work_email', True),
                         ('fax_number', True), ('postal_address', True), ('email_domain', False)):
            with self.subTest(key=key):
                fm = company_good()
                value = 'acme.example' if key == 'email_domain' else 'X-1'
                fm.update(identifiers={key: value}, identifier_sources={} if key == 'email_domain' else {key: dict(SRC_OK)})
                found = [f for f in of_check(company_verify(fm), 'company-identifiers-valid') if 'contact detail' in f[2]]
                self.assertEqual(bool(found), bad, found)

    def test_identifier_sources_and_confirmed_sources_that_do_not_resolve_are_warns(self):
        fm = company_good(); fm.update(identifiers={'crm_id': 'C-1'}, identifier_sources={'crm_id': dict(SRC_OK, source='nope')})
        self.assertTrue([f for f in of_check(company_verify(fm), 'company-sources-resolve', 'WARN')
                         if 'identifier_sources.crm_id.source' in f[2]])
        fm = company_good(); fm['facts'].append({'text': 'x', 'level': 'confirmed', 'source': 'nope'})
        self.assertTrue([f for f in of_check(company_verify(fm), 'company-confirmed-cites-principal', 'WARN')
                         if 'does not resolve' in f[2]])

    def test_a_new_company_is_born_proposed_and_the_check_says_so(self):
        template = COMPANY_TEMPLATE.read_text(encoding='utf-8')
        self.assertRegex(template, r'(?m)^status: proposed\b')
        checks = section(COMPANY_CAPSULE.read_text(encoding='utf-8'), 'Validation Checks')
        self.assertIn('a new record is `proposed`', next(l for l in checks.splitlines() if '`company-status-enum`' in l))

    def test_at_most_one_self_and_no_people_list_are_checked(self):
        mine = company_good(); mine['roles'].append({'role': 'self', 'level': 'confirmed', 'source': 'srcm'})
        other = dict(COMPANY_OTHER, roles=[{'role': 'self', 'level': 'confirmed', 'source': 'srcm'}])
        found = company_verify(mine, ctx=company_ctx({'deadbeef0010': mine, 'deadbeef0011': other}))
        self.assertTrue([f for f in of_check(found, 'company-roles-valid', 'ERROR') if 'self' in f[2]], found)
        alone = company_verify(mine, ctx=company_ctx({'deadbeef0010': mine, 'deadbeef0011': dict(COMPANY_OTHER)}))
        self.assertEqual(of_check(alone, 'company-roles-valid'), [])
        for field in _cc().PEOPLE_LIST_FIELDS:
            with self.subTest(field=field):
                fm = company_good(); fm[field] = ['Ada Example']
                self.assertTrue(of_check(company_verify(fm), 'company-no-people-list', 'ERROR'))

    def test_the_change_type_in_place_sentence_is_route_2(self):
        text = COMPANY_CAPSULE.read_text(encoding='utf-8')
        self.assertNotIn('converts by changing `type:`', text)
        self.assertIn('mint the final record, supersede the note, re-point every reference by tool', text)


# ==== AC8 ===========================================================================================
class InteractionRequiredFields(unittest.TestCase):
    """AC8, amendment A5 for interaction: occurrence and occurred are required; a null date
    needs an occurred_note; a scheduled record in the past, a title not starting with a date
    and a long summary are WARNs; a partial date stays partial in every comparison."""

    TODAY = datetime.date(2026, 10, 5)

    def found(self, check=None, today=None, **changes):
        fm = interaction_good()
        for key, value in changes.items():
            if value is _ABSENT:
                fm.pop(key, None)
            else:
                fm[key] = value
        found = interaction_verify(fm, ctx=interaction_ctx(today=today or self.TODAY))
        return of_check(found, check) if check else found

    def test_a_missing_occurrence_or_occurred_is_an_error(self):
        for key in ('occurrence', 'occurred'):
            for note in (None, 'no date in the source'):
                with self.subTest(missing=key, note=note):
                    changes = {key: _ABSENT}
                    if note:
                        changes['occurred_note'] = note
                    found = self.found('interaction-occurrence-valid', **changes)
                    self.assertTrue([f for f in found if f[0] == 'ERROR' and f'{key} is missing' in f[2]], found)

    def test_a_null_date_needs_an_occurred_note(self):
        self.assertEqual([g for g, _c, _m in self.found('interaction-undated-explained', occurred=None)], ['ERROR'])
        self.assertEqual(self.found(occurred=None, occurred_note='The email carries no date.'), [])

    def test_a_scheduled_record_in_the_past_is_a_warn(self):
        for value, past in (('2026-09-30', True), ('2026-09', True), ('2025', True), ('2026-10', False),
                            ('2026', False), ('2026-10-05', False), ('2026-11-01', False)):
            with self.subTest(occurred=value):
                found = self.found('interaction-scheduled-not-past', occurrence='scheduled', occurred=value)
                self.assertEqual([g for g, _c, _m in found], ['WARN'] if past else [], found)

    def test_a_partial_date_is_never_its_first_day(self):
        """2026-10 under way on 2026-10-05: neither in the future (its first day) nor past (its last)."""
        fm = interaction_good(); fm['occurred'] = '2026-10'
        before = copy.deepcopy(fm)
        self.assertEqual(interaction_verify(fm, ctx=interaction_ctx(today=self.TODAY)), [])
        self.assertEqual(fm, before, 'a check rewrote the date')
        self.assertTrue(self.found('interaction-future-not-occurred', occurred='2026-11'))
        self.assertEqual(self.found('interaction-scheduled-not-past', occurrence='scheduled', occurred='2026-10'), [])
        self.assertEqual(_ic().period('2026-03'), (datetime.date(2026, 3, 1), datetime.date(2026, 3, 31)))

    def test_title_date_first_and_summary_length_are_warn_shape_checks(self):
        self.assertEqual([g for g, _c, _m in self.found('interaction-title-date-first', title='Ada writes to Bob')], ['WARN'])
        for title in ('2026-08-14 Ada writes to Bob', '2026-08 a month of calls', '2026 the year in review'):
            self.assertEqual(self.found('interaction-title-date-first', title=title), [])
        self.assertEqual([g for g, _c, _m in self.found('interaction-summary-short', summary='One. Two. Three.')], ['WARN'])
        self.assertEqual(self.found('interaction-summary-short', summary='Ada asked. Bob agreed.'), [])

    def test_a_zero_one_record_keeps_the_warns(self):
        found = self.found(occurred=_ABSENT, occurrence=_ABSENT, capsule_version='0.1')
        self.assertEqual(sorted({g for g, c, _m in found if c == 'interaction-occurrence-valid'}), ['WARN'], found)


# ==== AC9 ===========================================================================================
PRINCIPAL_PARTY, ADA, BEN = 'beef0000f001', 'beef0000ada1', 'beef0000be11'


def exchange(kind: str, *participants, **changes) -> dict:
    fm = {'type': 'interaction', 'interaction_type': kind, 'occurrence': 'occurred', 'occurred': '2026-09-30',
          'status': 'active', 'participants': list(participants)}
    fm.update(changes)
    return fm


class DirectContactIsDefinedOnce(unittest.TestCase):
    """AC9, amendment A6: what counts as two parties having discussed something, defined once,
    between two parties, and the capsule says the same."""

    def dc(self, fm, a=PRINCIPAL_PARTY, b=ADA):
        return _dc().direct_contact(fm, a, b)

    def test_author_and_recipient_count_in_both_directions(self):
        to_ada = exchange('email', party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'Ada', 'recipient'))
        from_ada = exchange('email', party(ADA, 'Ada', 'author'), party(PRINCIPAL_PARTY, 'Me', 'recipient'))
        message = exchange('message', party(ADA, 'Ada', 'author'), party(PRINCIPAL_PARTY, 'Me', 'recipient'))
        for fm in (to_ada, from_ada, message):
            self.assertTrue(self.dc(fm))
            self.assertTrue(self.dc(fm, ADA, PRINCIPAL_PARTY))

    def test_a_meeting_counts_when_both_attended(self):
        for kind in ('meeting', 'call', 'conversation'):
            with self.subTest(kind=kind):
                self.assertTrue(self.dc(exchange(kind, party(PRINCIPAL_PARTY, 'Me', 'attended'), party(ADA, 'Ada', 'attended'))))

    def test_a_meeting_only_the_target_attended_does_not_count(self):
        self.assertFalse(self.dc(exchange('meeting', party(ADA, 'Ada', 'attended'), party(BEN, 'Ben', 'attended'))))

    def test_invited_and_did_not_attend_does_not_count(self):
        self.assertFalse(self.dc(exchange('meeting', party(PRINCIPAL_PARTY, 'Me', 'attended'), party(ADA, 'Ada', 'invited'))))

    def test_cc_bcc_and_mentioned_do_not_count(self):
        for role in ('cc', 'bcc', 'mentioned'):
            with self.subTest(role=role):
                self.assertFalse(self.dc(exchange('email', party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'Ada', role))))
                self.assertFalse(self.dc(exchange('email', party(ADA, 'Ada', 'author'), party(PRINCIPAL_PARTY, 'Me', role))))

    def test_the_pair_case_a_cc_does_not_count_and_a_direct_email_does(self):
        direct = exchange('email', party(ADA, 'Ada', 'author'), party(PRINCIPAL_PARTY, 'Me', 'recipient'), occurred='2026-09-30')
        copied = exchange('email', party(BEN, 'Ben', 'author'), party(PRINCIPAL_PARTY, 'Me', 'recipient'),
                          party(ADA, 'Ada', 'cc'), occurred='2026-10-02')
        self.assertEqual([fm['occurred'] for fm in (direct, copied) if self.dc(fm)], ['2026-09-30'])

    def test_an_ada_to_ben_email_is_not_the_principals_discussion_with_ada(self):
        self.assertFalse(self.dc(exchange('email', party(ADA, 'Ada', 'author'), party(BEN, 'Ben', 'recipient'))))

    def test_a_scheduled_record_counts_for_nobody(self):
        self.assertFalse(self.dc(exchange('meeting', party(PRINCIPAL_PARTY, 'Me', 'attended'), party(ADA, 'Ada', 'attended'),
                                          occurrence='scheduled')))

    def test_a_caller_without_a_self_identity_is_refused(self):
        fm = exchange('email', party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'Ada', 'recipient'))
        for missing in (None, '', '   '):
            with self.subTest(missing=missing):
                with self.assertRaises(_dc().DirectContactRefused):
                    _dc().direct_contact(fm, missing, ADA)

    def test_the_capsule_says_the_same(self):
        text = INTERACTION_CAPSULE.read_text(encoding='utf-8')
        self.assertNotIn('only `attended` answers', text)
        self.assertIn('`vault/tools/lib/direct_contact.py`', text)
        self.assertIn('a direct email counts and a cc does not', text)

    # ---- the behaviours direct_contact's own docstring promises beyond the spec's named cases ----
    # Argus A209's gate found five of them unpinned (his mutations DC1 to DC5 stayed green); each test below
    # keeps a TRUE control in the same fixture, so none can pass for an implementation that answers False
    # to everything. Added by Talos T107 in the B2 first-hand pass.

    def _live_email(self):
        return exchange('email', party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'Ada', 'recipient'))

    def test_an_archived_interaction_counts_for_nobody(self):
        live = self._live_email()
        self.assertTrue(self.dc(live))
        self.assertFalse(self.dc(dict(live, status='archived')))
        meeting = exchange('meeting', party(PRINCIPAL_PARTY, 'Me', 'attended'), party(ADA, 'Ada', 'attended'))
        self.assertTrue(self.dc(meeting))
        self.assertFalse(self.dc(dict(meeting, status='archived')))

    def test_a_retracted_interaction_counts_for_nobody_and_the_other_flags_do_not_unmake_it(self):
        live = self._live_email()
        self.assertTrue(self.dc(live))
        self.assertFalse(self.dc(dict(live, flags=['retracted'])))
        self.assertFalse(self.dc(dict(live, flags=['contested', 'retracted'])))
        self.assertTrue(self.dc(dict(live, flags=['contested'])))
        self.assertTrue(self.dc(dict(live, flags=['superseded'])))
        self.assertTrue(self.dc(dict(live, flags=[])))

    def test_an_introduction_is_not_a_discussion_between_the_two(self):
        """The capsule lets an introduction carry `recipient`, `cc` and `bcc`. Even a record that also carries
        author and recipient, or two attendees, is an introduction and not an email or a meeting."""
        written = (party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'Ada', 'recipient'))
        attended = (party(PRINCIPAL_PARTY, 'Me', 'attended'), party(ADA, 'Ada', 'attended'))
        self.assertTrue(self.dc(exchange('email', *written)))
        self.assertTrue(self.dc(exchange('meeting', *attended)))
        self.assertFalse(self.dc(exchange('introduction', *written)))
        self.assertFalse(self.dc(exchange('introduction', *attended)))
        real = exchange('introduction', party(PRINCIPAL_PARTY, 'Me', 'introducer'), party(ADA, 'Ada', 'introduced'),
                        party(BEN, 'Ben', 'introduced_to'))
        self.assertFalse(self.dc(real))
        self.assertFalse(self.dc(real, ADA, BEN))

    def test_a_mention_record_is_not_a_discussion(self):
        written = (party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'Ada', 'recipient'))
        self.assertTrue(self.dc(exchange('email', *written)))
        self.assertFalse(self.dc(exchange('mention', *written)))
        self.assertFalse(self.dc(exchange('mention', party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'Ada', 'mentioned'))))

    def test_a_group_participant_matches_nobody_even_when_it_carries_a_party_uid(self):
        """`party` is null on a real group; a malformed one that carries Ada's uid must still not be Ada."""
        meeting = exchange('meeting', party(PRINCIPAL_PARTY, 'Me', 'attended'), party(ADA, 'Ada', 'attended'))
        self.assertTrue(self.dc(meeting))
        as_group = exchange('meeting', party(PRINCIPAL_PARTY, 'Me', 'attended'), party(ADA, 'The Ada team', 'attended', group=True))
        self.assertFalse(self.dc(as_group))
        email = self._live_email()
        group_recipient = exchange('email', party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'The Ada team', 'recipient', group=True))
        self.assertTrue(self.dc(email))
        self.assertFalse(self.dc(group_recipient))
        group_principal = exchange('email', party(PRINCIPAL_PARTY, 'Me', 'author', group=True), party(ADA, 'Ada', 'recipient'))
        self.assertFalse(self.dc(group_principal))

    def test_the_same_party_twice_is_refused_not_answered(self):
        email = self._live_email()
        self.assertTrue(self.dc(email))
        with self.assertRaises(_dc().DirectContactRefused) as raised:
            _dc().direct_contact(email, ADA, ADA)
        self.assertIn(ADA, str(raised.exception))
        with self.assertRaises(_dc().DirectContactRefused):
            _dc().direct_contact(email, '  ' + ADA + ' ', ADA)

    def test_it_never_raises_on_the_content_of_a_record(self):
        """Only the caller's two identities can be refused; whatever the record holds is answered False."""
        live = self._live_email()
        for label, broken in (
            ('not a mapping', None), ('a string', 'email'), ('a list', []),
            ('no participants', dict(live, participants=None)),
            ('participants a string', dict(live, participants='Me and Ada')),
            ('a participant that is not a mapping', dict(live, participants=['Me', 7, None])),
            ('a role that is not a string', exchange('email', party(PRINCIPAL_PARTY, 'Me', 'author'), party(ADA, 'Ada', ['recipient']))),
            ('no kind', {k: v for k, v in live.items() if k != 'interaction_type'}),
            ('a kind that is not a string', dict(live, interaction_type=['email'])),
        ):
            with self.subTest(record=label):
                self.assertTrue(self.dc(live))
                self.assertFalse(self.dc(broken))
        # `flags` that is not a list is read as no flags: check 21 reports the malformed field as an ERROR, and the
        # answer here is a bool either way. What it SHOULD answer for the string 'retracted' is a judgment call this
        # file does not pin (reported to A209), so only the promise that it never raises is asserted.
        for odd in ('retracted', 7, {'retracted': True}):
            with self.subTest(flags=odd):
                self.assertIsInstance(self.dc(dict(live, flags=odd)), bool)


# ==== AC10 ==========================================================================================
class ParticipantsMakeSense(unittest.TestCase):
    """AC10, amendment A7: attended and invited are distinct; an introduction's three roles
    are three parties; a party resolves through the current-and-archive context to a person
    or company; a record stays valid when its company is archived or merged afterwards."""

    CHECK = 'interaction-parties-distinct'

    def test_attended_and_invited_on_one_party_is_an_error(self):
        fm = interaction_good(); meeting(fm)
        fm['participants'] = [party('deadbeef0001', 'Ada Example', 'attended'), party('deadbeef0001', 'Ada Example', 'invited')]
        self.assertEqual([g for g, _c, _m in of_check(interaction_verify(fm), self.CHECK)], ['ERROR'])

    def test_introduction_roles_are_three_distinct_parties(self):
        def intro(introducer, introduced, introduced_to):
            fm = interaction_good(); fm['interaction_type'] = 'introduction'
            fm['participants'] = [party(introducer, 'A', 'introducer'), party(introduced, 'B', 'introduced'),
                                  party(introduced_to, 'C', 'introduced_to')]
            return of_check(interaction_verify(fm), self.CHECK)
        self.assertEqual(intro('deadbeef0001', 'deadbeef0002', 'deadbeef0010'), [])
        self.assertTrue(intro('deadbeef0001', 'deadbeef0001', 'deadbeef0010'))
        self.assertTrue(intro('deadbeef0001', 'deadbeef0001', 'deadbeef0001'))

    def test_a_null_party_stays_a_named_gap(self):
        fm = interaction_good(); fm['participants'].append(party(None, 'Jim Nobody', 'cc'))
        self.assertEqual([(g, c) for g, c, _m in interaction_verify(fm)], [('WARN', 'interaction-parties-resolve')])

    def test_history_stays_valid_and_a_wrong_type_is_refused_through_the_real_index(self):
        principal, acme, survivor, merged, source, note = ('beef0000f001', 'beef0000ac01', 'beef0000ac02',
                                                           'beef0000ac03', 'beef00005c01', 'beef00000a7e')
        studio = ScratchStudio(prefix='b2-history-')
        try:
            s = studio
            s.write_record(f'{principal}.md', person_text(principal, 'Pat Principal'))
            s.write_record(f'{acme}.md', company_text(acme, 'Acme Holdings'))
            s.write_record(f'{survivor}.md', company_text(survivor, 'Bolt Group'))
            s.write_record(f'{merged}.md', company_text(merged, 'Bolt Group Ltd'))
            s.write_record(f'{source}.md', note_text(source, 'The thread'))
            s.write_record(f'{note}.md', note_text(note, 'A note, not a party'))
            records = {
                'beef0000e001': [party(principal, 'Pat Principal', 'author'), party(acme, 'Acme Holdings', 'recipient')],
                'beef0000e002': [party(principal, 'Pat Principal', 'author'), party(merged, 'Bolt Group Ltd', 'recipient')],
                'beef0000e003': [party(principal, 'Pat Principal', 'author'), party(note, 'A note', 'recipient')],
            }
            for uid, parts in records.items():
                s.write_record(f'{uid}.md', interaction_text(uid, '2026-10-01 Pat writes', parts, source))
            s.rebuild_index()
            before = {uid: (s.root / 'vault' / 'files' / f'{uid}.md').read_bytes() for uid in records}
            first, _n, _d = _ic().run_all_interaction_checks(s.root)
            self.assertEqual([f for f in first if 'beef0000e003' not in f], [], first)
            # afterwards: Acme is archived, and Bolt Group Ltd is merged into Bolt Group
            s.write_record(f'{acme}.md', company_text(acme, 'Acme Holdings', status='archived', state='archived'))
            s.write_record(f'{merged}.md', company_text(merged, 'Bolt Group Ltd', status='archived', state='archived',
                                                        merged_into=survivor))
            s.rebuild_index()
            findings, n, defects = _ic().run_all_interaction_checks(s.root)
            self.assertEqual(n, 3)
            for uid in ('beef0000e001', 'beef0000e002'):
                with self.subTest(recorded_then=uid):
                    self.assertEqual([f for f in findings if f' {uid} ' in f], [], findings)
                    self.assertEqual((s.root / 'vault' / 'files' / f'{uid}.md').read_bytes(), before[uid])
            archived = {r['uid'] for r in (json.loads(l) for l in (s.root / 'vault' / '00-archive-index.jsonl')
                                           .read_text(encoding='utf-8').splitlines() if l.strip())}
            self.assertLessEqual({acme, merged}, archived)
            merged_fm, _b = split_record((s.root / 'vault' / 'files' / f'{merged}.md').read_text(encoding='utf-8'))
            self.assertEqual(merged_fm['merged_into'], survivor)
            fm, _b = split_record((s.root / 'vault' / 'files' / 'beef0000e002.md').read_text(encoding='utf-8'))
            self.assertFalse(_dc().direct_contact(fm, principal, survivor), 'a new encounter with the survivor was inferred')
            wrong = [f for f in findings if ' beef0000e003 ' in f]
            self.assertEqual([f.split(': ')[1] for f in wrong if f.startswith('[ERROR]')], ['interaction-party-kind'], wrong)
            self.assertEqual(defects, 1)
        finally:
            studio.close()

    def test_a_zero_one_record_keeps_the_warns(self):
        fm = interaction_good(); meeting(fm, capsule_version='0.1')
        fm['participants'].append(party('deadbeef0001', 'Ada Example', 'invited'))
        fm['participants'].append(party('note0001', 'A Note', 'mentioned'))
        found = interaction_verify(fm)
        self.assertEqual({g for g, c, _m in found if c in (self.CHECK, 'interaction-party-kind')}, {'WARN'}, found)


# ==== AC11 ==========================================================================================
class ConfirmationIsClosed(unittest.TestCase):
    """AC11, amendment A8: a confirmation resolves, through the existing principal identity,
    to a human principal or a person linked to one; contacts, agents, the creating agent and
    unresolved actors are refused; the legacy founder slug is read through the registry."""

    FOUNDER, AGENT, LINKED, CONTACT = 'beef0000f00d', 'beef0000a9e7', 'beef0000b0b1', 'beef0000c0c1'
    WORDS, PLAIN, SOURCE = 'beef00005a01', 'beef00005a02', 'beef00005c01'
    CASES = {
        'beef0000e101': ('founder principal', dict(confirmed_by=FOUNDER), None),
        'beef0000e102': ('linked person', dict(confirmed_by=LINKED), None),
        'beef0000e103': ('unrelated contact', dict(confirmed_by=CONTACT), 'ERROR'),
        'beef0000e104': ('agent slug', dict(confirmed_by='talos'), 'ERROR'),
        'beef0000e105': ('agent principal uid', dict(confirmed_by=AGENT), 'ERROR'),
        'beef0000e106': ('the creating agent', dict(confirmed_by='talos-t9', created_by='talos-t9'), 'ERROR'),
        'beef0000e107': ('legacy mike, 0.1', dict(confirmed_by='mike', capsule_version='0.1'), None),
        'beef0000e108': ('legacy mike, 1.0', dict(confirmed_by='mike'), None),
        'beef0000e109': ('unresolved slug, 0.1', dict(confirmed_by='odile-founder', capsule_version='0.1'), 'WARN'),
        'beef0000e110': ('unresolved slug, 1.0', dict(confirmed_by='odile-founder'), 'ERROR'),
    }

    @classmethod
    def setUpClass(cls):
        cls.studio = s = ScratchStudio(prefix='b2-confirm-')
        s.write_record(f'{cls.FOUNDER}.md', principal_text(cls.FOUNDER, 'mike-maziarz', 'human', aliases=('mike',)))
        s.write_record(f'{cls.AGENT}.md', principal_text(cls.AGENT, 'talos', 'agent-executive'))
        s.write_record(f'{cls.LINKED}.md', person_text(cls.LINKED, 'Mike Linked', principal_uid=cls.FOUNDER))
        s.write_record(f'{cls.CONTACT}.md', person_text(cls.CONTACT, 'Carla Contact'))
        s.write_record(f'{cls.WORDS}.md', note_text(cls.WORDS, "The principal's own words", surfaced_by='mike'))
        s.write_record(f'{cls.PLAIN}.md', note_text(cls.PLAIN, 'A plain note'))
        s.write_record(f'{cls.SOURCE}.md', note_text(cls.SOURCE, 'The email'))
        parts = [party(cls.CONTACT, 'Carla Contact', 'author'), party(cls.LINKED, 'Mike Linked', 'recipient')]
        for uid, (_label, changes, _grade) in cls.CASES.items():
            fm = dict(level='confirmed', confirmed_on='2026-10-02', confirmed_source=cls.WORDS)
            fm.update(changes)
            s.write_record(f'{uid}.md', interaction_text(uid, '2026-10-01 Carla writes to Mike', parts, cls.SOURCE, **fm))
        s.write_record('beef0000e111.md', interaction_text('beef0000e111', '2026-10-01 Carla writes to Mike', parts, cls.SOURCE,
                                                           level='confirmed', confirmed_by=cls.FOUNDER, confirmed_on='2026-10-02',
                                                           confirmed_source='beef00005aff'))
        s.write_record('beef0000e112.md', interaction_text('beef0000e112', '2026-10-01 Carla writes to Mike', parts, cls.SOURCE,
                                                           level='confirmed', confirmed_by=cls.FOUNDER, confirmed_on='2026-10-02',
                                                           confirmed_source=cls.PLAIN))
        s.rebuild_index()
        cls.findings, cls.n, cls.defects = _ic().run_all_interaction_checks(s.root)

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def of(self, uid, check='interaction-confirmed-by-principal'):
        return [f for f in self.findings if f' {uid} ' in f and f': {check}: ' in f]

    def test_each_confirmer_is_accepted_or_refused_at_its_grade(self):
        for uid, (label, _changes, grade) in self.CASES.items():
            with self.subTest(case=label):
                found = self.of(uid)
                self.assertEqual([f.split(']')[0].strip('[') for f in found], [grade] if grade else [], found)

    def test_the_creating_agent_is_named_as_such(self):
        self.assertTrue([f for f in self.of('beef0000e106') if 'the agent that created this record' in f], self.findings)

    def test_unresolved_and_wordless_confirmed_sources_are_warns(self):
        self.assertTrue([f for f in self.of('beef0000e111', 'interaction-confirmed-cites-principal')
                         if f.startswith('[WARN]') and 'does not resolve' in f], self.findings)
        self.assertTrue([f for f in self.of('beef0000e112', 'interaction-confirmed-cites-principal')
                         if f.startswith('[WARN]') and 'no surfaced_by' in f], self.findings)


# ==== AC12 ==========================================================================================
CONVENTION = 'a task made from a commitment lists the interaction uid and each party uid in its `refs`'


class CommitmentTaskConvention(unittest.TestCase):
    """AC12, amendment A9: the open-items rule states the convention, a commitment task
    written that way passes tropo-check-one as a task, and nothing is added to the task
    capsule or points from an interaction at a task."""

    def test_the_rule_states_the_convention(self):
        self.assertIn(CONVENTION, numbered_rule(INTERACTION_CAPSULE.read_text(encoding='utf-8'), 9))

    def test_no_interaction_field_points_at_a_task_and_the_task_capsule_is_unchanged(self):
        text = INTERACTION_CAPSULE.read_text(encoding='utf-8')
        fields = re.findall(r'^\| `([a-z_]+)`', section(text, 'Required Frontmatter') + section(text, 'Optional Frontmatter'), re.M)
        self.assertFalse([f for f in fields if 'task' in f or 'open_item' in f], fields)
        base = subprocess.run(['git', '-C', str(ROOT), 'show', 'HEAD:vault/capsules/tropo-task.capsule.md'],
                              capture_output=True)
        if base.returncode == 0:
            self.assertEqual(TASK_CAPSULE.read_bytes(), base.stdout)
        self.assertEqual(hashlib.sha256(TASK_CAPSULE.read_bytes()).hexdigest(),
                         '452ced771fef7fea52e9a637f7926c92f745e09787b3635451926bed797c9f58')

    def test_a_commitment_task_passes_check_one_as_a_task(self):
        interaction, ada, source = 'beef0000e201', 'beef0000ada1', 'beef00005c01'
        studio = ScratchStudio(prefix='b2-task-')
        try:
            s = studio
            s.write_record(f'{ada}.md', person_text(ada, 'Ada Example'))
            s.write_record(f'{source}.md', note_text(source, 'The call notes'))
            s.write_record(f'{interaction}.md', interaction_text(
                interaction, '2026-10-01 call with Ada', [party(ada, 'Ada Example', 'attended')], source,
                interaction_type='call'))
            s.rebuild_index()
            minted = s.run('vault/tools/tropo-mint-id.py', '--type', 'task', '--author', 'stranger',
                           '--title', 'Send Ada the pilot plan')
            self.assertEqual(minted.returncode, 0, minted.stdout + minted.stderr)
            uid = minted.stdout.strip().splitlines()[-1]
            path = next(p for p in (s.root / 'vault' / 'files').glob('*.md') if uid in p.name)
            text = path.read_text(encoding='utf-8')
            text = re.sub(r'requested_by: "<!-- REQUIRED:[^"]*"', f'requested_by: "{ada}"', text)
            text = re.sub(r'requested_of: "<!-- REQUIRED:[^"]*"', f'requested_of: "{ada}"', text)
            text = text.replace('state: active\n', f'state: active\nrefs:\n  - "{interaction}"\n  - "{ada}"\n', 1)
            for placeholder, filled in (
                    ('<!-- REQUIRED: why this task exists, what problem it solves, and what happens if it is never done -->',
                     'Ada asked for the pilot plan on the 2026-10-01 call; without it the pilot stalls.'),
                    ('<!-- REQUIRED: concrete scope and steps sufficient for a cold-booting agent to execute -->',
                     'Send Ada the pilot plan agreed on the call.'),
                    ('<!-- REQUIRED: observable acceptance criteria -->', 'Ada confirms she has the plan.'),
                    ('<!-- REQUIRED: choose cold-boot, manual, or peer-review -->', 'manual')):
                self.assertIn(placeholder, text)
                text = text.replace(placeholder, filled)
            path.write_text(text, encoding='utf-8')
            s.rebuild_index()
            fm, _b = split_record(text)
            self.assertEqual((fm['type'], fm['refs']), ('task', [interaction, ada]))
            proc = s.run('vault/tools/tropo-check-one.py', uid, '--vault-path', str(s.root))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        finally:
            studio.close()


# ==== AC13 ==========================================================================================
PHONE_SAMPLES = ('617-555-0142', '(202) 555-0123', '+44 20 7946 0958', '030 1234 5678', '+91 98765 43210')
EMAIL_SAMPLES = ('ada@home.example',)
SIX_FORMATS = (('US', '+1 202-555-0123'), ('UK', '+44 20 7946 0958'), ('DE', '030 1234 5678'),
               ('IN', '+91 98765 43210'), ('JP', '03-1234-5678'), ('FR', '01 23 45 67 89'))
AT_MOST_WARN = (('a Zoom meeting id', 'Zoom 851-2345-6789'), ('a ticket number', 'ticket 20261005123'),
                ('a Unix timestamp', 'logged at 1759650000'), ('a page range', 'see pp. 1234-5678'))


def regex_literals(path: Path) -> list:
    """Every pattern string handed to re.compile/search/match/fullmatch/findall/finditer/sub."""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    out = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ('compile', 'search', 'match', 'fullmatch', 'findall', 'finditer', 'sub', 'split')
                and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            out.append(node.args[0].value)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'compile' \
                and node.args and isinstance(node.args[0], ast.BinOp):
            out.append(ast.unparse(node.args[0]))
    return out


class OnePrivacyRule(unittest.TestCase):
    """AC13, amendment A10: both libraries call lib.personal_contact.scan and carry no phone
    or email pattern of their own; the helper's WARN-tier street-address shape; the summary
    scan's grades; the email exception is the person type's alone."""

    def interaction_summary(self, text: str) -> list:
        fm = interaction_good(); fm['summary'] = text
        return of_check(interaction_verify(fm), 'interaction-no-personal-contact')

    def test_both_libraries_call_the_shared_scan_and_carry_no_pattern_of_their_own(self):
        for path in (COMPANY_LIB, INTERACTION_LIB):
            with self.subTest(lib=path.name):
                source = path.read_text(encoding='utf-8')
                self.assertIn('personal_contact.scan(', source)
                self.assertIn('allow_email_work=False', source)
                own = [p for p in regex_literals(path)
                       if any(re.fullmatch(p, sample) for sample in PHONE_SAMPLES + EMAIL_SAMPLES)]
                self.assertEqual(own, [], f'{path.name} carries its own phone or email pattern')

    def test_six_national_phone_formats_are_errors(self):
        for country, number in SIX_FORMATS:
            with self.subTest(country=country):
                found = self.interaction_summary(f'Ada asked to be called on {number}.')
                self.assertIn('ERROR', [g for g, _c, _m in found], found)

    def test_meeting_ids_tickets_timestamps_and_page_ranges_are_at_most_warn(self):
        for label, text in AT_MOST_WARN:
            with self.subTest(case=label):
                found = self.interaction_summary(f'Ada joined, {text}.')
                self.assertNotIn('ERROR', [g for g, _c, _m in found], found)

    def test_an_email_address_is_an_error_anywhere_for_company_and_interaction(self):
        for where in ('body', 'identifiers.email_work'):
            with self.subTest(where=where):
                company = company_good(); interaction = interaction_good()
                body = 'Write to ada@acme.example.' if where == 'body' else ''
                if where != 'body':
                    company.update(identifiers={'email_work': 'ada@acme.example'},
                                   identifier_sources={'email_work': dict(SRC_OK)})
                    interaction['identifiers'] = {'email_work': 'ada@acme.example'}
                self.assertTrue(of_check(company_verify(company, body), 'company-no-contact-details', 'ERROR'))
                self.assertTrue(of_check(interaction_verify(interaction, body), 'interaction-no-personal-contact', 'ERROR'))

    def test_a_persons_email_work_stays_accepted_through_b1s_unchanged_call(self):
        from lib import person_checks  # noqa: PLC0415
        source = PERSON_LIB.read_text(encoding='utf-8')
        self.assertIn('personal_contact.scan(rec.fm, rec.body, rec.frontmatter_text)]', source)
        fm = {'uid': 'deadbeef0001', 'type': 'person', 'title': 'Ada Example', 'name': 'Ada Example', 'status': 'proposed',
              'state': 'active', 'principal': 'deadbeef0001', 'identifiers': {'email_work': 'ada@acme.example'},
              'identifier_sources': {'email_work': dict(SRC_OK, source='src1')}}
        found = person_checks.check_record(fm, '', person_checks.Ctx(), frontmatter_text=yaml.safe_dump(fm))
        self.assertEqual(of_check(found, 'person-no-personal-contact'), [])

    def test_a_street_address_is_a_warn_shape(self):
        for text in ('221B Baker Street, London', '1600 Pennsylvania Avenue NW, Washington', '12 rue de Rivoli, 75001 Paris',
                     'Hauptstraße 5, 10115 Berlin'):
            with self.subTest(address=text):
                found = self.interaction_summary(f'They met at {text}.')
                self.assertEqual([g for g, _c, m in found if 'street-address shape' in m], ['WARN'], found)
                self.assertNotIn(text, ' '.join(m for _g, _c, m in found))
        self.assertEqual(self.interaction_summary('Sprint 12 Road Map, Q3 review.'), [])
        for path, number in ((COMPANY_CAPSULE, 5), (INTERACTION_CAPSULE, 8)):
            with self.subTest(capsule=path.name):
                self.assertIn('a street address is a WARN shape check: a number, a street word and a place',
                              numbered_rule(path.read_text(encoding='utf-8'), number))


# ==== AC14 ==========================================================================================
def _malformed_company_rows():
    return (
        ('identifiers is not a mapping', lambda f: f.update(identifiers=['C-4471']),
         'company-identifiers-valid', 'identifiers must be a map'),
        ('relationship_owners is not a list', lambda f: f.update(relationship_owners='Ada'),
         'company-owners-valid', 'relationship_owners must be a list'),
        ('an owner item is not a mapping', lambda f: f.update(relationship_owners=['Ada']),
         'company-owners-valid', 'owner rank must be one of'),
        ('roles is not a list', lambda f: f.update(roles={'role': 'customer'}),
         'company-levels-valid', 'roles must be a list'),
        ('identifier_sources is not a mapping', lambda f: f.update(identifier_sources=['src1']),
         'company-identifiers-valid', 'identifier_sources must be a map'),
        ('a record with no uid', lambda f: f.pop('uid'), 'company-type-literal', 'carries no uid'),
        ('a self merge', lambda f: f.update(status='archived', state='archived', merged_into='deadbeef0010'),
         'company-merged-into-resolves', "the record's own uid"),
        ('a source that is a list', lambda f: f['facts'].append({'text': 'x', 'level': 'sourced', 'source': ['src1']}),
         'company-levels-valid', 'source must be one uid'),
    )


def _malformed_interaction_rows():
    return (
        ('participants is not a list', lambda f: f.update(participants='Ada and Bob'),
         'interaction-participants-valid', 'participants must be a list'),
        ('a participant is not a mapping', lambda f: f['participants'].append('Cleo'),
         'interaction-participants-valid', 'participants[2] must be a map'),
        ('a source that is a list', lambda f: f.update(source=['src1']),
         'interaction-source-valid', 'source must be a map'),
        ('a record with no uid', lambda f: f.pop('uid'), 'interaction-type-literal', 'carries no uid'),
        ('flags that are a mapping', lambda f: f.update(flags={'contested': True}),
         'interaction-flags-valid', 'flags must be a non-empty list'),
    )


class MalformedIsAFinding(unittest.TestCase):
    """AC14, amendment A11: each malformed shape is a named finding and never a traceback;
    a quoted type is read; one malformed record never stops the checks of the others."""

    def assert_table(self, rows, good, verify, uid):
        for name, mutate, check, words in rows:
            with self.subTest(row=name):
                fm = good()
                mutate(fm)
                try:
                    found = verify(fm)
                except Exception as exc:  # noqa: BLE001 -- exactly what this test is about
                    self.fail(f'{name}: raised {type(exc).__name__}: {exc}')
                self.assertTrue([f for f in of_check(found, check, 'ERROR') if words in f[2]], (name, found))

    def test_the_company_table(self):
        self.assert_table(_malformed_company_rows(), company_good, company_verify, 'deadbeef0010')

    def test_the_interaction_table(self):
        self.assert_table(_malformed_interaction_rows(), interaction_good, interaction_verify, 'deadbeef0020')

    def test_a_malformed_neighbour_never_crashes_another_records_checks(self):
        """A neighbour's bad field is the neighbour's finding: the clean record's checks all run
        and find nothing (a check that crashed would leave a 'could not check' finding here)."""
        shapes = (5, True, 'text', ['a', ['b']], {'k': ['v']}, [None], [{}])
        disturbed = []
        for field in ('identifiers', 'aliases', 'not_to_be_confused_with', 'roles', 'name'):
            for shape in shapes:
                neighbour = dict(COMPANY_OTHER, **{field: copy.deepcopy(shape)})
                try:
                    found = company_verify(company_good(),
                                           ctx=company_ctx({'deadbeef0010': company_good(), 'deadbeef0011': neighbour}))
                except Exception as exc:  # noqa: BLE001
                    found = [('raised', type(exc).__name__, str(exc))]
                if found:
                    disturbed.append(f'{field}={shape!r}: {found}')
        self.assertEqual(disturbed, [])

    def test_through_the_real_index_a_quoted_type_is_read_and_one_bad_record_stops_nothing(self):
        studio = ScratchStudio(prefix='b2-malformed-')
        try:
            s = studio
            s.write_record('beef0000aa01.md', company_text('beef0000aa01', 'Clean Co'))
            s.write_record('beef0000aa02.md', company_text('beef0000aa02', 'Broken Co', identifiers=['C-1'],
                                                           relationship_owners='Ada'))
            s.write_record('beef0000aa03.md', company_text('beef0000aa03', 'Quoted Co').replace(
                'type: company\n', "type: 'company'\n", 1))
            s.write_record('beef0000aa04.md', company_text('beef0000aa04', 'No Uid Co').replace(
                "uid: beef0000aa04\n", '', 1))
            s.write_record('beef0000aa05.md', company_text('beef0000aa05', 'Planted Co', who='Call +44 20 7946 0958.'))
            s.write_record('beef0000ab01.md', interaction_text('beef0000ab01', '2026-10-01 bad', 'Ada and Bob', 'beef00005c01'))
            s.write_record('beef0000ab02.md', interaction_text('beef0000ab02', '2026-10-01 good', [party(None, 'Ada', 'author')],
                                                               'beef00005c01', summary='Call +44 20 7946 0958 later.'))
            s.rebuild_index()
            try:
                companies, n_co, _ = _cc().run_all_company_checks(s.root)
                interactions, n_ix, _ = _ic().run_all_interaction_checks(s.root)
            except Exception as exc:  # noqa: BLE001
                self.fail(f'an entry raised on record content: {type(exc).__name__}: {exc}')
            self.assertEqual((n_co, n_ix), (5, 2), (companies, interactions))
            self.assertTrue([f for f in companies if f.startswith('[ERROR] beef0000aa02 (company): company-identifiers-valid')])
            self.assertTrue([f for f in companies if f.startswith('[ERROR] beef0000aa02 (company): company-owners-valid')])
            self.assertTrue([f for f in companies if f.startswith('[ERROR] beef0000aa04 (company): company-type-literal')
                             and 'carries no uid' in f])
            self.assertTrue([f for f in companies if f.startswith('[ERROR] beef0000aa05 (company): company-no-contact-details')])
            self.assertFalse([f for f in companies if ' beef0000aa01 ' in f or ' beef0000aa03 ' in f], companies)
            self.assertTrue([f for f in interactions if f.startswith('[ERROR] beef0000ab01 (interaction): interaction-participants-valid')])
            self.assertTrue([f for f in interactions if f.startswith('[ERROR] beef0000ab02 (interaction): interaction-no-personal-contact')])
        finally:
            studio.close()


# ==== AC15 ==========================================================================================
ZERO_ONE_COMPANY = """---
uid: 'beef0000a101'
type: company
title: "Northfield Example"
name: "Northfield Example"
status: active
state: active
principal: 'beef0000ada1'
aliases: []
not_to_be_confused_with: []
identifiers:
  email_domain: northfield.example
roles: []
facts: []
relationship_owners: []
member_of:
  - "2d5f9b04"
extraction_scope: argo-private
created: '2026-10-04'
created_by: cosmo-c24
created_by_activation_uid: null
modified: '2026-10-04'
modified_by: cosmo-c24
schema_version: 2
capsule_version: '0.1'
governed_by: 8dd772a0
---

# Northfield Example

## Who
A fixture: a company minted under capsule 0.1 the day after it was enforced.

## Sources
None yet; the record holds no facts.
"""

ZERO_ONE_INTERACTION = """---
uid: 'beef0000a102'
type: interaction
title: "2026-10-01 Ada writes to Northfield"
status: active
state: active
interaction_type: email
occurrence: occurred
occurred: '2026-10-01'
participants:
  - party: 'beef0000ada1'
    name: "Ada Example"
    role: author
source:
  uid: 'beef00005c01'
  where: "the email itself"
  basis: primary
level: confirmed
confirmed_by: mike
confirmed_on: '2026-10-02'
confirmed_source: 'beef00005c01'
summary: "Ada asked Northfield for a call."
member_of:
  - "2d5f9b04"
extraction_scope: argo-private
created: '2026-10-04'
created_by: cosmo-c24
created_by_activation_uid: null
modified: '2026-10-04'
modified_by: cosmo-c24
schema_version: 2
capsule_version: '0.1'
governed_by: 8dd772a0
---

# 2026-10-01 Ada writes to Northfield

## What happened
Ada asked Northfield for a call.

## Sources
The email, beef00005c01.
"""


def _stricter_rules():
    """(amendment, type, mutation) for each rule 1.0 makes stricter (AC15's list)."""
    def two_selves(f):
        f['roles'].append({'role': 'self', 'level': 'confirmed', 'source': 'srcm'})

    def att_and_inv(f):
        meeting(f)
        f['participants'] = [party('deadbeef0001', 'Ada', 'attended'), party('deadbeef0001', 'Ada', 'invited')]

    def intro_twice(f):
        f['interaction_type'] = 'introduction'
        f['participants'] = [party('deadbeef0001', 'A', 'introducer'), party('deadbeef0001', 'A', 'introduced'),
                             party('deadbeef0002', 'B', 'introduced_to')]

    return (
        ('A2 principal required from active', 'company', 'company-principal-valid', lambda f: f.update(status='active', principal=None)),
        ('A5 at most one self', 'company', 'company-roles-valid', two_selves),
        ('A5 no people list', 'company', 'company-no-people-list', lambda f: f.update(members=['deadbeef0001'])),
        ('A5 occurrence required', 'interaction', 'interaction-occurrence-valid', lambda f: f.pop('occurrence')),
        ('A5 occurred required', 'interaction', 'interaction-occurrence-valid', lambda f: f.pop('occurred')),
        ('A5 a null date needs an occurred_note', 'interaction', 'interaction-undated-explained', lambda f: f.update(occurred=None)),
        ('A7 attended and invited', 'interaction', 'interaction-parties-distinct', att_and_inv),
        ('A7 introduction roles not distinct', 'interaction', 'interaction-parties-distinct', intro_twice),
        ('A7 a party of the wrong type', 'interaction', 'interaction-party-kind',
         lambda f: f['participants'].append(party('note0001', 'A Note', 'cc'))),
        ('A8 an agent or unlinked confirmer', 'interaction', 'interaction-confirmed-by-principal',
         lambda f: f.update(level='confirmed', confirmed_by='talos', confirmed_on='2026-10-02', confirmed_source='srcm')),
        ('A8 a legacy slug that does not resolve', 'interaction', 'interaction-confirmed-by-principal',
         lambda f: f.update(level='confirmed', confirmed_by='odile', confirmed_on='2026-10-02', confirmed_source='srcm')),
    )


def _warn_rules():
    return (
        ('title date first', 'interaction', 'interaction-title-date-first', lambda f: f.update(title='Ada writes to Bob')),
        ('summary length', 'interaction', 'interaction-summary-short', lambda f: f.update(summary='One. Two. Three.')),
        ('scheduled in the past', 'interaction', 'interaction-scheduled-not-past',
         lambda f: f.update(occurrence='scheduled', occurred='2026-09-01')),
        ('address shape', 'company', 'company-no-contact-details',
         lambda f: f['facts'].append({'text': 'Office at 221B Baker Street, London.', 'level': 'sourced', 'source': 'src1'})),
        ('alias collision', 'company', 'company-alias-collision', lambda f: f.update(aliases=['Bolt'])),
        ('anchor', 'company', 'company-active-has-anchor', lambda f: f.update(status='active', roles=[], facts=[])),
        ('unresolved source', 'company', 'company-sources-resolve',
         lambda f: f['facts'].append({'text': 'x', 'level': 'sourced', 'source': 'nope'})),
    )


class ZeroPointOneStaysValid(unittest.TestCase):
    """AC15: a 0.1 company and a 0.1 interaction created after template_enforced_from pass
    check-one against the 1.0 capsules through the compatibility declaration and pass every
    ERROR check unchanged; every stricter rule is WARN for 0.1 and ERROR for 1.0; the WARN
    rules are WARN for both; the capsules state the retained compatibility and the ratchet."""

    ADA, SOURCE = 'beef0000ada1', 'beef00005c01'

    @classmethod
    def setUpClass(cls):
        cls.studio = s = ScratchStudio(prefix='b2-zero-one-')
        s.write_record(f'{cls.ADA}.md', person_text(cls.ADA, 'Ada Example'))
        s.write_record(f'{cls.SOURCE}.md', note_text(cls.SOURCE, 'The email', surfaced_by='mike'))
        s.write_record('beef0000f00d.md', principal_text('beef0000f00d', 'mike-maziarz', 'human', aliases=('mike',)))
        s.rebuild_index()

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def check_one(self, uid: str, text: str):
        self.studio.write_record(f'{uid}.md', text)
        self.studio.rebuild_index()
        proc = self.studio.run('vault/tools/tropo-check-one.py', uid, '--vault-path', str(self.studio.root))
        return proc.returncode, proc.stdout + proc.stderr

    def test_the_fixtures_are_after_enforcement_and_stamped_0_1(self):
        from lib import template_leg  # noqa: PLC0415
        for type_name in ('company', 'interaction'):
            with self.subTest(type=type_name):
                leg = template_leg.load_verifier_template(self.studio.root, type_name)
                self.assertEqual(leg.capsule_version, {'company': '1.1', 'interaction': '1.0'}[type_name])
                self.assertFalse(leg.grandfathers('2026-10-04', '0.1'))
                self.assertTrue(leg.accepts_stamp('0.1'))

    def test_later_0_1_records_pass_check_one_and_every_error_check(self):
        for uid, text in (('beef0000a101', ZERO_ONE_COMPANY), ('beef0000a102', ZERO_ONE_INTERACTION)):
            with self.subTest(uid=uid):
                rc, out = self.check_one(uid, text)
                self.assertNotIn('CAPSULE-VERSION', out)
                self.assertNotIn('MISSING-SECTION', out)
                self.assertNotIn('[ERROR]', out)
                self.assertEqual(rc, 0, out)

    def test_they_are_still_checked_for_missing_sections(self):
        rc, out = self.check_one('beef0000a101', ZERO_ONE_COMPANY.split('## Sources')[0])
        self.assertIn("MISSING-SECTION — required section 'Sources'", out)
        self.assertNotIn('CAPSULE-VERSION', out)
        self.assertEqual(rc, 1, out)

    def test_each_stricter_rule_is_warn_for_0_1_and_error_for_1_0(self):
        for label, type_name, check, mutate in _stricter_rules():
            for version, grade in (('0.1', 'WARN'), ('1.0', 'ERROR')):
                with self.subTest(rule=label, version=version):
                    fm = company_good() if type_name == 'company' else interaction_good()
                    fm['capsule_version'] = version
                    mutate(fm)
                    if type_name == 'company':
                        ctx = company_ctx({'deadbeef0010': fm, 'deadbeef0011': dict(
                            COMPANY_OTHER, roles=[{'role': 'self', 'level': 'confirmed', 'source': 'srcm'}])})
                        found = company_verify(fm, ctx=ctx)
                    else:
                        found = interaction_verify(fm)
                    self.assertTrue(of_check(found, check), (label, found))
                    self.assertEqual({g for g, _c, _m in of_check(found, check)}, {grade}, (label, found))

    def test_the_warn_rules_are_warn_for_both(self):
        for label, type_name, check, mutate in _warn_rules():
            for version in ('0.1', '1.0'):
                with self.subTest(rule=label, version=version):
                    fm = company_good() if type_name == 'company' else interaction_good()
                    fm['capsule_version'] = version
                    mutate(fm)
                    found = company_verify(fm) if type_name == 'company' else interaction_verify(fm)
                    self.assertEqual({g for g, _c, _m in of_check(found, check)}, {'WARN'}, (label, found))

    def test_the_capsules_state_retained_compatibility_and_the_ratchet(self):
        for path in (COMPANY_CAPSULE, INTERACTION_CAPSULE):
            with self.subTest(capsule=path.name):
                text = path.read_text(encoding='utf-8')
                fm, _b = split_record(text)
                self.assertEqual(fm.get('compatible_capsule_versions'),
                                 {COMPANY_CAPSULE: ['0.1', '1.0'], INTERACTION_CAPSULE: ['0.1']}[path])
                self.assertIn('**0.1 compatibility is retained by this adoption.**', text)
                self.assertIn('any later tightening of a 0.1 grade is a separately approved migration change', text)


# ==== AC16 ==========================================================================================
class PrivacyRuleIsOsWide(unittest.TestCase):
    """AC16, amendment A12: the capsule-of-capsules states the one rule for people and company
    types at the next free minor with a note naming this spec; the three adopted validators
    call the shared scan on a planted instance through check-one and tropo-validate, each with
    a positive caller control (the scan runs on the record) and a negative one (the planted
    detail is not reported once the call is removed)."""

    PERSON, COMPANY, INTERACTION, SOURCE = 'beef0000aa11', 'beef0000aa12', 'beef0000aa13', 'beef00005c01'
    PLANTED = 'Reached on +44 7700 900123 last spring.'

    @classmethod
    def setUpClass(cls):
        cls.studio = s = ScratchStudio(prefix='b2-os-wide-')
        s.write_record(f'{cls.SOURCE}.md', note_text(cls.SOURCE, 'The email'))
        s.write_record(f'{cls.PERSON}.md', person_text(cls.PERSON, 'Planted Person', who=cls.PLANTED))
        s.write_record(f'{cls.COMPANY}.md', company_text(cls.COMPANY, 'Planted Company', who=cls.PLANTED))
        s.write_record(f'{cls.INTERACTION}.md', interaction_text(
            cls.INTERACTION, '2026-10-01 Planted writes', [party(cls.PERSON, 'Planted Person', 'author')], cls.SOURCE,
            what=cls.PLANTED))
        s.rebuild_index()
        root = str(s.root)
        cls.check_one = {u: s.run('vault/tools/tropo-check-one.py', u, '--vault-path', root)
                         for u in (cls.PERSON, cls.COMPANY, cls.INTERACTION)}
        cls.validate = s.run('vault/tools/tropo-validate.py', '--vault-path', root, '--no-emit', '--customer')

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def families(self):
        from lib import person_checks  # noqa: PLC0415
        return (('person', self.PERSON, person_checks.run_all_person_checks, 'person-no-personal-contact', 'person records'),
                ('company', self.COMPANY, _cc().run_all_company_checks, 'company-no-contact-details', 'company records'),
                ('interaction', self.INTERACTION, _ic().run_all_interaction_checks, 'interaction-no-personal-contact',
                 'interaction records'))

    def test_the_rule_is_in_the_capsule_of_capsules(self):
        text = CAPSULE_DEFINITION.read_text(encoding='utf-8')
        rule = numbered_rule(text, 6)
        for words in ('people or companies', '`vault/tools/lib/personal_contact.py`', '`scan`', 'own check family',
                      '`person`, `company` and `interaction`', 'not a generic engine'):
            self.assertIn(words, rule)

    def test_the_version_is_the_next_free_minor_with_a_note_naming_this_spec(self):
        text = CAPSULE_DEFINITION.read_text(encoding='utf-8')
        fm, _b = split_record(text)
        # The amendment that carries THIS spec's uid, wherever it now sits: a later amendment by
        # another build (the Studio-authored types spec f015219a69e7 took 1.3 after this one took 1.2)
        # leaves this spec's own note and changelog row in place, and the capsule's current version
        # is this version or a later one. The test used to pin "the capsule is at this version",
        # which any later amendment turns red for a reason that does not touch this spec's claim.
        notes = {key[1:-len('_amendment_note')].replace('_', '.'): value for key, value in fm.items()
                 if re.fullmatch(r'v\d+_\d+_amendment_note', key)}
        # The note OPENS by naming its authorizing spec ("v1.1 -> v1.2 under Mike-locked dev-spec <uid>");
        # a later note that merely mentions this spec's uid (the 1.3 note says B2 landed first) is not it.
        mine = [v for v, note in notes.items()
                if re.match(rf"v\d+\.\d+ -> v{re.escape(v)} under Mike-locked dev-spec {SPEC_UID}", note)]
        self.assertEqual(len(mine), 1, f"{len(mine)} amendment notes open under {SPEC_UID}: {mine}")
        version = mine[0]
        rows = re.findall(r'^\| (\d+\.\d+) \| \d{4}-\d{2}-\d{2} \| (.*)$', section(text, 'Changelog', last=True), re.M)
        own = [row for v, row in rows if v == version]
        self.assertEqual(len(own), 1, f"{len(own)} changelog rows at {version}")
        self.assertIn(SPEC_UID, own[0])
        major, minor = (int(x) for x in version.split('.'))
        below = [tuple(int(x) for x in v.split('.')) for v, _r in rows
                 if tuple(int(x) for x in v.split('.')) < (major, minor)]
        self.assertEqual(max(below), (major, minor - 1))
        self.assertGreaterEqual(tuple(int(x) for x in str(fm['version']).split('.')), (major, minor),
                                "the capsule is below the version this spec's amendment took")

    def test_a_capsule_stamped_at_the_previous_minor_still_passes_check_one(self):
        """The person capsule is stamped capsule_version 1.1; the bump to this minor must not
        fail it (compatible_capsule_versions, f015f273c38c). Checked in a scratch Studio, which
        copies this tree's capsules and builds its own index."""
        studio = ScratchStudio(prefix='b2-capsule-stamp-')
        try:
            for uid in ('91c88f58ba2d', '91c82d1e4d8c', '91c8b768f179'):
                with self.subTest(capsule=uid):
                    proc = studio.run('vault/tools/tropo-check-one.py', uid, '--vault-path', str(studio.root))
                    out = proc.stdout + proc.stderr
                    self.assertIn('(capsule-definition)', out)
                    self.assertNotIn('CAPSULE-VERSION', out)
                    self.assertNotIn('MISSING-SECTION', out)
        finally:
            studio.close()

    def test_each_validator_reports_the_planted_detail_through_check_one_and_validate(self):
        for type_name, uid, _run, check, title in self.families():
            with self.subTest(type=type_name):
                out = self.check_one[uid].stdout + self.check_one[uid].stderr
                self.assertIn(f'[ERROR] {uid} ({type_name}): {check}', out)
                self.assertIn(f'[ERROR] {uid} ({type_name}): {check}', section_of(self.validate.stdout, title))

    def test_each_validator_calls_the_shared_scan_and_the_finding_comes_from_it(self):
        from lib import personal_contact  # noqa: PLC0415
        real = personal_contact.scan
        for type_name, uid, run, check, _title in self.families():
            with self.subTest(type=type_name):
                seen = []

                def spy(record, body, *args, **kwargs):
                    seen.append(record.get('uid') if isinstance(record, dict) else None)
                    return real(record, body, *args, **kwargs)

                with mock.patch.object(personal_contact, 'scan', spy):
                    called, _n, _d = run(self.studio.root, only={uid})
                self.assertIn(uid, seen, 'the scan did not run on the record (positive caller control)')
                self.assertTrue([f for f in called if f': {check}: ' in f], called)
                with mock.patch.object(personal_contact, 'scan', lambda *a, **k: []):
                    removed, _n, _d = run(self.studio.root, only={uid})
                self.assertEqual([f for f in removed if f': {check}: ' in f], [],
                                 'the planted detail is reported without the scan (negative caller control)')


# ==== AC17 ==========================================================================================
#: sha256 of the entity capsule at this build's base (B1's tip 927b8b59b with origin/main merged).
ENTITY_BASE_SHA256 = '39a3b9420f508cbee1e19292fcb48165a752a4111c5e9f2bc4acd365f741d878'
#: The whole amendment, as (amended text, base text). Undoing exactly these gives the base bytes.
ENTITY_AMENDMENT = (
    ("version: 1.3\nsupersedes_version: '1.2'\n", "version: 1.2\nsupersedes_version: '1.1'\n"),
    ('modified: "2026-10-06"\nmodified_by: "argus-a209"\n', 'modified: "2026-10-04"\nmodified_by: "talos-t105"\n'),
    ("v1_3_amendment_note: \"v1.2 -> v1.3 under Mike-locked dev-spec f01569bcd334 (ERM B2; capsule-of-capsules Rule 2), "
     "pointer only: where this capsule promised a company subtype capsule, it now names tropo-company.capsule.md "
     "(uid 91c82d1e4d8c), adopted at 1.0 as its own type extending entity; Relationship to Other Capsules names it and "
     "tropo-interaction.capsule.md (uid 91c8b768f179), the event record whose participants point at person and company "
     "records and which extends core, not entity. No rule, field, enum, state machine or check changed. Prior modification "
     "attribution: {'modified': '2026-10-04', 'modified_by': 'talos-t105'}.\"\n", ""),
    ("department, [company](tropo-company.capsule.md), marketplace", "department, company, marketplace"),
    ("- **[company.capsule (91c82d1e4d8c)](tropo-company.capsule.md)** — subtype extension: its own type, composite, naming "
     "a principal that is not itself (Rule 2); adopted at 1.0 under f01569bcd334 (v1.3).\n"
     "- **[interaction.capsule (91c8b768f179)](tropo-interaction.capsule.md)** — not a subtype: the event record (it extends "
     "`core`) whose participants point at person and company records; adopted at 1.0 under f01569bcd334 (v1.3).\n", ""),
    ("| 1.3 | 2026-10-06 | Pointer only, under Mike-locked dev-spec f01569bcd334 (ERM B2): the company subtype capsule is named, "
     "[tropo-company.capsule.md](tropo-company.capsule.md) (91c82d1e4d8c), in the subtype sentence, and Relationship to Other "
     "Capsules names it and [tropo-interaction.capsule.md](tropo-interaction.capsule.md) (91c8b768f179). See "
     "v1_3_amendment_note. | argus-a209 |\n", ""),
)


class FreshStudioAdoptsWhole(unittest.TestCase):
    """AC17: the entity capsule names both capsules, moves 1.2 to 1.3 with a note naming this
    spec, and changes nothing else; a scratch Studio built from the landing tree's ship
    selection holds both capsules, templates and libraries, mints both types, and runs
    tropo-validate's two sections in customer mode."""

    def test_the_entity_capsule_names_both_capsules(self):
        text = ENTITY_CAPSULE.read_text(encoding='utf-8')
        self.assertIn('[company](tropo-company.capsule.md)', text)
        self.assertIn('[company.capsule (91c82d1e4d8c)](tropo-company.capsule.md)', text)
        self.assertIn('[interaction.capsule (91c8b768f179)](tropo-interaction.capsule.md)', text)

    def test_version_amendment_note_and_changelog_row(self):
        text = ENTITY_CAPSULE.read_text(encoding='utf-8')
        fm, _b = split_record(text)
        self.assertEqual(str(fm['version']), '1.3')
        self.assertEqual(str(fm['supersedes_version']), '1.2')
        self.assertIn(SPEC_UID, fm['v1_3_amendment_note'])
        self.assertIn('\n| 1.3 | 2026-10-06 |', text)

    def test_the_diff_touches_only_the_amendment(self):
        text = ENTITY_CAPSULE.read_text(encoding='utf-8')
        for amended, base in ENTITY_AMENDMENT:
            self.assertEqual(text.count(amended), 1, amended[:60])
            text = text.replace(amended, base)
        self.assertEqual(hashlib.sha256(text.encode('utf-8')).hexdigest(), ENTITY_BASE_SHA256)

    def test_the_ship_selection_holds_both_types_whole(self):
        studio = ship_studio()
        for rel in ('vault/capsules/tropo-company.capsule.md', 'vault/capsules/tropo-interaction.capsule.md'):
            self.assertIn(rel, studio.governed, f'{rel} is not in the governed ship list')
        for rel in ('vault/capsules/templates/company.template.md', 'vault/capsules/templates/interaction.template.md',
                    'vault/tools/lib/company_checks.py', 'vault/tools/lib/interaction_checks.py',
                    'vault/tools/lib/direct_contact.py', 'vault/tools/lib/personal_contact.py'):
            self.assertIn(rel, studio.manifest, f'{rel} is not in the manifest channel of the ship selection')
            self.assertTrue((studio.root / rel).is_file(), rel)

    def test_the_fresh_studio_mints_both_types(self):
        studio = ship_studio()
        self.assertEqual(studio.bootstrap.returncode, 0, (studio.bootstrap.stdout + studio.bootstrap.stderr)[-1500:])
        self.assertEqual(studio.listed.returncode, 0, studio.listed.stdout + studio.listed.stderr)
        for type_name in ('company', 'interaction'):
            with self.subTest(type=type_name):
                self.assertIn(type_name, studio.listed.stdout.split())
                proc = studio.mints[type_name]
                self.assertEqual(proc.returncode, 0, f'mint refused: {(proc.stdout + proc.stderr)[-1500:]}')

    def test_validate_runs_both_sections_in_customer_mode(self):
        studio = ship_studio()
        for title, type_name in (('company records', 'company'), ('interaction records', 'interaction')):
            with self.subTest(type=type_name):
                block = section_of(studio.validate.stdout, title)
                self.assertRegex(block, rf'\[(PASS|WARN|FAIL)\] 1 {type_name} record\(s\) checked')
                self.assertNotIn('could not run', block)


# ==== the ship-selection Studio (AC3, AC17) ========================================================
def _child_env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'TROPO_'))}
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    env.pop('PYTHONPATH', None)
    env.update(extra or {})
    return env


def _git(root: Path, *args: str, env: dict | None = None) -> str:
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, check=True,
                          env=env or _child_env()).stdout


def landing_commit(root: Path) -> tuple:
    """(git common dir, commit) for the tree at `root`: HEAD when it is clean, else a commit
    object made from the working tree through a throwaway copy of the index. No ref moves and
    the real index is never written, so a staged control's mutation is what ships."""
    common = _git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir').strip()
    head = _git(root, 'rev-parse', 'HEAD').strip()
    if not _git(root, 'status', '--porcelain', '--untracked-files=all').strip():
        return common, head
    real_index = _git(root, 'rev-parse', '--path-format=absolute', '--git-path', 'index').strip()
    scratch = tempfile.mkdtemp(prefix='b2-landing-index-')
    try:
        index = Path(scratch) / 'index'
        shutil.copy2(real_index, index)
        env = _child_env({'GIT_INDEX_FILE': str(index)})
        _git(root, 'add', '-A', env=env)
        tree = _git(root, 'write-tree', env=env).strip()
        identity = {'GIT_AUTHOR_NAME': 'b2-test', 'GIT_AUTHOR_EMAIL': 'b2-test@invalid',
                    'GIT_COMMITTER_NAME': 'b2-test', 'GIT_COMMITTER_EMAIL': 'b2-test@invalid'}
        commit = _git(root, 'commit-tree', tree, '-p', head, '-m', 'b2 test: the landing tree',
                      env=_child_env(identity)).strip()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return common, commit


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class ShipSelectionStudio:
    """A scratch Studio built from the landing tree's ship selection, by the selection's own
    code: the governed ship list (tropo-ship-list's build_rows over the landing commit) gives
    the capsules, and the manifest channel (the ship-artifact folder entries, walked with the
    release build's own override and skip rules) gives the templates and the libraries. The
    kernel (.tropo) and the tool scripts are copied from the same export, as a box's kernel
    and tool steps copy them. It holds no file the selection does not."""

    def __init__(self, source_root: Path = ROOT) -> None:
        self.common, self.commit = landing_commit(source_root)
        self._temp = tempfile.TemporaryDirectory(prefix='b2-ship-studio-')
        base = Path(self._temp.name).resolve()
        self.root = base / 'studio'
        self.telemetry = base / 'telemetry'
        shiplist = _load_module('_b2_ship_list', TOOLS / 'tropo-ship-list.py')
        commit_rows = _load_module('_b2_commit_rows', TOOLS / 'lib' / 'commit_rows.py')
        builder = _load_module('_b2_build_release', TOOLS / 'tropo-build-release.py')
        with commit_rows.CommitRowSource(self.common, self.commit) as source:
            rows, _counts, _folders = shiplist.build_rows(source)
            entries = source.manifest_entries()
            export = source.export
            self.governed = {row['to'] for row in rows}
            self.shipped_uids = {str(row['uid']) for row in rows if row.get('uid')}
            self.manifest = self._manifest_selection(builder, entries, export)
            shutil.copytree(export / '.tropo', self.root / '.tropo', ignore=shutil.ignore_patterns('cache', '__pycache__'))
            (self.root / 'vault' / 'tools').mkdir(parents=True)
            for script in (export / 'vault' / 'tools').glob('*.py'):
                shutil.copy2(script, self.root / 'vault' / 'tools' / script.name)
            for dst, src in self.manifest.items():
                if dst.startswith('vault/'):
                    target = self.root / dst
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(export / src, target)
            for dst in self.governed:
                if dst.startswith('vault/capsules/'):
                    target = self.root / dst
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(export / dst, target)
        (self.root / 'vault' / 'files').mkdir(parents=True, exist_ok=True)
        (self.root / '.tropo' / 'studio-identity.md').write_text(FIXTURE_IDENTITY, encoding='utf-8')
        self.bootstrap = self.run('vault/tools/tropo-rebuild-index.py', '--apply', '--vault-path', '.')
        self.listed = self.run('vault/tools/tropo-mint-id.py', '--list-types')
        self.mints = {
            'company': self.run('vault/tools/tropo-mint-id.py', '--type', 'company', '--author', 'stranger',
                                '--title', 'Example Co'),
            'interaction': self.run('vault/tools/tropo-mint-id.py', '--type', 'interaction', '--author', 'stranger',
                                    '--title', '2026-10-05 call with Ada'),
        }
        self.validate = self.run('vault/tools/tropo-validate.py', '--vault-path', str(self.root), '--no-emit', '--customer')

    @staticmethod
    def _manifest_selection(builder, entries, export: Path) -> dict:
        """{destination: source} for every file a recursive-ship-all folder entry ships."""
        overrides = builder._build_override_index(entries)
        skip_dirs = tuple(os.path.join(builder._resolve_argo_path(e.get('canonical_source', '')), '')
                          for e in entries if e.get('kind') == 'folder' and e.get('source_mode') == 'skip'
                          and e.get('canonical_source'))
        out = {}
        for entry in entries:
            if entry.get('uid') in builder.MANIFEST_SKIP_HANDLED_ELSEWHERE:
                continue
            if entry.get('kind') != 'folder' or entry.get('source_mode') != 'recursive-ship-all':
                continue
            canonical = builder._resolve_argo_path(entry.get('canonical_source', ''))
            output = (entry.get('output_path') or canonical).rstrip('/')
            folder = export / canonical
            if not canonical or not folder.is_dir():
                continue
            for path in sorted(folder.rglob('*')):
                if not path.is_file() or '__pycache__' in path.parts or path.suffix == '.pyc':
                    continue
                rel = path.relative_to(export).as_posix()
                if skip_dirs and (os.path.dirname(rel) + '/').startswith(skip_dirs):
                    continue
                if rel in overrides or builder.should_exclude_kernel(str(path)):
                    continue
                out[f'{output}/{path.relative_to(folder).as_posix()}'] = rel
        return out

    def env(self) -> dict:
        return _child_env({'TROPO_TELEMETRY_ROOT': str(self.telemetry)})

    def run(self, *args: str, timeout: int = 900) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *args], cwd=self.root, env=self.env(), capture_output=True,
                              text=True, timeout=timeout)


_SHIP_STUDIO = None


def ship_studio() -> ShipSelectionStudio:
    global _SHIP_STUDIO
    if _SHIP_STUDIO is None:
        _SHIP_STUDIO = ShipSelectionStudio()
    return _SHIP_STUDIO


def tearDownModule():  # noqa: N802 -- unittest's hook name
    if _SHIP_STUDIO is not None:
        _SHIP_STUDIO._temp.cleanup()


# ==== the loaders read the file, not the index (Argus A210, rulings R1 to R5) ========================
# Metis G151 reproduced, through both entries, an index row standing in for its file (her witness:
# agents/metis/.tropo-capsule/workspace/g151/b2-loading-witness.py and b2-evidence/loading-witness.json).
# Each class builds one scratch Studio with a REAL index, then changes a file under it and leaves the
# row in place: the stale state a deleted or retyped file leaves until the next rebuild.
L_ARCHIVED = {'status': 'archived', 'state': 'archived'}
#: A file that is there, whose frontmatter does not parse: no record can be read from it.
L_UNPARSEABLE = "---\nuid: [beef\ntype: note\n---\n\nA file whose frontmatter does not parse.\n"


class _LoadingStudio:
    """One scratch Studio per class from `records()`, indexed by the real rebuild."""

    @classmethod
    def records(cls) -> dict:
        return loading_records()

    @classmethod
    def extra_files(cls) -> dict:
        """Studio-relative path -> text, for files that are not vault/files records."""
        return {}

    @classmethod
    def setUpClass(cls):
        cls.studio = ScratchStudio(prefix='b2-loading-')
        for uid, text in cls.records().items():
            cls.studio.write_record(f'{uid}.md', text)
        for rel, text in cls.extra_files().items():
            path = cls.studio.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        cls.studio.rebuild_index()

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def person(self, only=None) -> tuple:
        from lib import person_checks  # noqa: PLC0415 -- B1's entry, for R5's three-way comparison
        return person_checks.run_all_person_checks(self.studio.root, only=only)

    def company(self, only=None) -> tuple:
        return _cc().run_all_company_checks(self.studio.root, only=only)

    def interaction(self, only=None) -> tuple:
        return _ic().run_all_interaction_checks(self.studio.root, only=only)

    @contextlib.contextmanager
    def file_becomes(self, uid: str, text: str | None = None):
        """The index keeps its row for `uid` while the file is gone (text None) or says `text`."""
        path = self.studio.root / 'vault' / 'files' / f'{uid}.md'
        original = path.read_bytes()
        try:
            if text is None:
                path.unlink()
            else:
                path.write_text(text, encoding='utf-8')
            yield
        finally:
            path.write_bytes(original)

    @staticmethod
    def lines(findings: list, uid: str, kind: str, check: str) -> list:
        return [f for f in findings if f' {uid} ({kind}): {check}: ' in f]

    @staticmethod
    def unreadable(uid: str, kind: str) -> str:
        return f'[ERROR] {uid} ({kind}): record unreadable: no file was found for {uid}'

    def surfaces(self) -> tuple:
        """(uids on the archive index, uids on the current index)."""
        def uids(name):
            path = self.studio.root / 'vault' / name
            return {json.loads(line)['uid'] for line in path.read_text(encoding='utf-8').splitlines() if line.strip()}
        return uids('00-archive-index.jsonl'), uids('00-index.jsonl')


# ---- Metis G151's five witness cases -----------------------------------------------------------------
W_ADA, W_BEN, W_SRC, W_COMPANY, W_INTERACTION = (
    'beef0000ada1', 'beef0000be01', 'beef00005c01', 'beef0000cc01', 'beef0000cd01')


class LoadingWitness(_LoadingStudio, unittest.TestCase):
    """Metis G151's witness, one test per case under her result names, with her uids, records and
    changes; the index is built by the real rebuild where hers was written by hand. Where her result
    recorded the defect, each test asserts the corrected result."""

    @classmethod
    def records(cls) -> dict:
        return {
            W_ADA: person_text(W_ADA, 'Ada Example'),
            W_BEN: person_text(W_BEN, 'Ben Example'),
            W_SRC: note_text(W_SRC, 'Source'),
            W_COMPANY: company_text(W_COMPANY, 'Example Co', status='active', principal=W_ADA,
                                    roles=[{'role': 'prospect', 'level': 'sourced', 'source': W_SRC}]),
            W_INTERACTION: interaction_text(W_INTERACTION, '2026-10-01 Ada writes to Ben',
                                            [party(W_ADA, 'Ada Example', 'author'),
                                             party(W_BEN, 'Ben Example', 'recipient')], W_SRC),
        }

    ANCHOR = (f'[WARN] {W_COMPANY} (company): company-active-has-anchor: '
              'active, but no identifier and no confirmed item that is not retracted')

    def test_baseline(self):
        self.assertEqual(self.company(), ([self.ANCHOR], 1, 0))
        self.assertEqual(self.interaction(), ([], 1, 0))

    def test_missing_indexed_company(self):
        with self.file_becomes(W_COMPANY):
            findings, n, defects = self.company()
        self.assertEqual((n, defects), (1, 1), findings)          # hers: ([], 0, 0)
        self.assertEqual(len(findings), 1, findings)
        self.assertTrue(findings[0].startswith(self.unreadable(W_COMPANY, 'company')), findings)

    def test_missing_indexed_interaction(self):
        with self.file_becomes(W_INTERACTION):
            findings, n, defects = self.interaction()
        self.assertEqual((n, defects), (1, 1), findings)          # hers: ([], 0, 0)
        self.assertEqual(len(findings), 1, findings)
        self.assertTrue(findings[0].startswith(self.unreadable(W_INTERACTION, 'interaction')), findings)

    def test_party_file_is_note_index_says_person(self):
        with self.file_becomes(W_ADA, note_text(W_ADA, 'Now a note; index still says person')):
            company, interaction = self.company(), self.interaction()
        principal = self.lines(company[0], W_COMPANY, 'company', 'company-principal-valid')
        self.assertEqual(len(principal), 1, company)              # hers: the anchor WARN alone
        self.assertTrue(principal[0].startswith('[ERROR]'), principal)
        self.assertIn(f'principal {W_ADA} does not resolve to a person', principal[0])
        kind = self.lines(interaction[0], W_INTERACTION, 'interaction', 'interaction-party-kind')
        self.assertEqual(len(kind), 1, interaction)               # hers: ([], 1, 0)
        self.assertTrue(kind[0].startswith('[ERROR]'), kind)
        self.assertIn(f'party {W_ADA} (Ada Example) is a record but not a person or a company', kind[0])
        self.assertEqual((company[1:], interaction[1:]), ((1, 1), (1, 1)), (company, interaction))

    def test_party_file_missing_index_says_person(self):
        with self.file_becomes(W_ADA):
            company, interaction = self.company(), self.interaction()
        unresolved = self.lines(interaction[0], W_INTERACTION, 'interaction', 'interaction-parties-resolve')
        self.assertEqual(len(unresolved), 1, interaction)         # hers: ([], 1, 0)
        self.assertTrue(unresolved[0].startswith('[WARN]'), unresolved)
        self.assertIn(f'party {W_ADA} (Ada Example) does not resolve', unresolved[0])
        self.assertEqual(interaction[1:], (1, 0), interaction)
        principal = self.lines(company[0], W_COMPANY, 'company', 'company-principal-valid')
        self.assertEqual(len(principal), 1, company)
        self.assertIn(f'principal {W_ADA} does not resolve to a person', principal[0])

    def test_source_missing_index_row_remains(self):
        with self.file_becomes(W_SRC):
            company, interaction = self.company(), self.interaction()
        source = self.lines(company[0], W_COMPANY, 'company', 'company-sources-resolve')
        self.assertEqual(len(source), 1, company)                 # hers: the anchor WARN alone
        self.assertTrue(source[0].startswith('[WARN]'), source)
        self.assertIn(f'roles source {W_SRC} does not resolve', source[0])
        source = self.lines(interaction[0], W_INTERACTION, 'interaction', 'interaction-source-resolves')
        self.assertEqual(len(source), 1, interaction)             # hers: ([], 1, 0)
        self.assertTrue(source[0].startswith('[WARN]'), source)
        self.assertIn(f'source {W_SRC} does not resolve', source[0])


# ---- the shared fixture for R1 to R5 ------------------------------------------------------------------
L_ADA, L_BEN, L_OLD, L_PGONE = 'beef0000a0a1', 'beef0000b0b1', 'beef0000a0a2', 'beef0000d0d1'
L_SRC, L_OLD_SRC = 'beef00005c11', 'beef00005c12'
L_ACME, L_CGONE, L_MERGED, L_SURV = 'beef0000cc11', 'beef0000cc12', 'beef0000cc13', 'beef0000cc14'
L_I1, L_I2, L_IGONE = 'beef0000cd11', 'beef0000cd12', 'beef0000cd13'


def loading_records() -> dict:
    """Current: people Ada, Ben and Gwen; source a board minute; companies Acme (active, principal Ada,
    owner Olga, a fact from the old filing) and Gone; interactions one (Ada, Ben, Olga and Survivor, from
    the minute), two (from the old filing, its title not date-first) and Gone. Archived, with readable
    files: Olga, the old filing, Survivor, and Merged (merged into Survivor)."""
    return {
        L_ADA: person_text(L_ADA, 'Ada Example'),
        L_BEN: person_text(L_BEN, 'Ben Example'),
        L_PGONE: person_text(L_PGONE, 'Gwen Gone'),
        L_OLD: person_text(L_OLD, 'Olga Archived', **L_ARCHIVED),
        L_SRC: note_text(L_SRC, 'A board minute'),
        L_OLD_SRC: note_text(L_OLD_SRC, 'An old filing', **L_ARCHIVED),
        L_ACME: company_text(L_ACME, 'Acme Example', status='active', principal=L_ADA,
                             relationship_owners=[{'rank': 'ultimate', 'owner': L_OLD, 'level': 'sourced',
                                                   'source': L_SRC}],
                             facts=[{'text': 'Files annual accounts.', 'level': 'sourced', 'source': L_OLD_SRC}]),
        L_CGONE: company_text(L_CGONE, 'Gone Example'),
        L_MERGED: company_text(L_MERGED, 'Merged Example', merged_into=L_SURV, **L_ARCHIVED),
        L_SURV: company_text(L_SURV, 'Survivor Example', **L_ARCHIVED),
        L_I1: interaction_text(L_I1, '2026-10-01 Ada writes to Ben',
                               [party(L_ADA, 'Ada Example', 'author'), party(L_BEN, 'Ben Example', 'recipient'),
                                party(L_OLD, 'Olga Archived', 'cc'), party(L_SURV, 'Survivor Example', 'mentioned')],
                               L_SRC),
        L_I2: interaction_text(L_I2, 'Ada writes to Ben again',
                               [party(L_ADA, 'Ada Example', 'author'), party(L_BEN, 'Ben Example', 'recipient')],
                               L_OLD_SRC),
        L_IGONE: interaction_text(L_IGONE, '2026-10-02 Ben writes to Ada',
                                  [party(L_BEN, 'Ben Example', 'author'), party(L_ADA, 'Ada Example', 'recipient')],
                                  L_SRC),
    }


L_ACME_ANCHOR = (f'[WARN] {L_ACME} (company): company-active-has-anchor: '
                 'active, but no identifier and no confirmed item that is not retracted')
L_I2_TITLE = (f'[WARN] {L_I2} (interaction): interaction-title-date-first: '
              'title does not start with a date (YYYY-MM-DD, YYYY-MM or YYYY)')


# ---- R1 ------------------------------------------------------------------------------------------------
class CompanyMissingFileIsAFinding(_LoadingStudio, unittest.TestCase):
    """R1 for company: a current-index company row whose file cannot be found is a target, one ERROR
    saying no file was found, counted in n and defects; every other record is still checked; the same
    under only=[uid]."""

    def test_a_missing_indexed_company_is_one_error_and_the_others_are_still_checked(self):
        before = self.company()
        self.assertEqual(before, ([L_ACME_ANCHOR], 2, 0))
        with self.file_becomes(L_CGONE):
            findings, n, defects = self.company()
        gone = [f for f in findings if f' {L_CGONE} ' in f]
        self.assertEqual(len(gone), 1, findings)
        self.assertTrue(gone[0].startswith(self.unreadable(L_CGONE, 'company')), gone)
        self.assertEqual((n, defects), (2, 1), findings)
        self.assertEqual([f for f in findings if f' {L_CGONE} ' not in f], before[0], 'the other records changed')

    def test_the_same_under_only(self):
        with self.file_becomes(L_CGONE):
            findings, n, defects = self.company(only={L_CGONE})
        self.assertEqual((len(findings), n, defects), (1, 1, 1), findings)
        self.assertTrue(findings[0].startswith(self.unreadable(L_CGONE, 'company')), findings)


class InteractionMissingFileIsAFinding(_LoadingStudio, unittest.TestCase):
    """R1 for interaction, as for company."""

    def test_a_missing_indexed_interaction_is_one_error_and_the_others_are_still_checked(self):
        before = self.interaction()
        self.assertEqual(before, ([L_I2_TITLE], 3, 0))
        with self.file_becomes(L_IGONE):
            findings, n, defects = self.interaction()
        gone = [f for f in findings if f' {L_IGONE} ' in f]
        self.assertEqual(len(gone), 1, findings)
        self.assertTrue(gone[0].startswith(self.unreadable(L_IGONE, 'interaction')), gone)
        self.assertEqual((n, defects), (3, 1), findings)
        self.assertEqual([f for f in findings if f' {L_IGONE} ' not in f], before[0], 'the other records changed')

    def test_the_same_under_only(self):
        with self.file_becomes(L_IGONE):
            findings, n, defects = self.interaction(only={L_IGONE})
        self.assertEqual((len(findings), n, defects), (1, 1, 1), findings)
        self.assertTrue(findings[0].startswith(self.unreadable(L_IGONE, 'interaction')), findings)


# ---- R2 ------------------------------------------------------------------------------------------------
class CompanyContextFromTheFile(_LoadingStudio, unittest.TestCase):
    """R2 for company: the people context admits a uid only if its file is found, parses and declares
    person; resolve(uid) is true only if the file is found and its frontmatter parses."""

    PRINCIPAL, SOURCES = 'company-principal-valid', 'company-sources-resolve'

    def test_a_principal_whose_file_is_now_a_note_is_no_person(self):
        self.assertEqual(self.lines(self.company()[0], L_ACME, 'company', self.PRINCIPAL), [])
        with self.file_becomes(L_ADA, note_text(L_ADA, 'Ada, now a note')):
            found = self.lines(self.company()[0], L_ACME, 'company', self.PRINCIPAL)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith('[ERROR]'), found)
        self.assertIn(f'principal {L_ADA} does not resolve to a person', found[0])

    def test_a_principal_whose_file_is_gone_is_no_person(self):
        with self.file_becomes(L_ADA):
            found = self.lines(self.company()[0], L_ACME, 'company', self.PRINCIPAL)
        self.assertEqual(len(found), 1, found)
        self.assertIn(f'principal {L_ADA} does not resolve to a person', found[0])

    def assert_source_unresolved(self, text):
        self.assertEqual(self.lines(self.company()[0], L_ACME, 'company', self.SOURCES), [])
        with self.file_becomes(L_SRC, text):
            found = self.lines(self.company()[0], L_ACME, 'company', self.SOURCES)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith('[WARN]'), found)
        self.assertIn(f'relationship_owners source {L_SRC} does not resolve', found[0])

    def test_a_source_whose_file_is_gone_does_not_resolve(self):
        # The stale-source case: the index row remains and the file does not.
        self.assert_source_unresolved(None)

    def test_a_source_whose_frontmatter_does_not_parse_does_not_resolve(self):
        self.assert_source_unresolved(L_UNPARSEABLE)


class InteractionContextFromTheFile(_LoadingStudio, unittest.TestCase):
    """R2 for interaction: the party context admits a uid only if its file is found, parses and
    declares person or company; resolve(uid) is true only if the file is found and parses."""

    RESOLVE, KIND, SOURCE = 'interaction-parties-resolve', 'interaction-party-kind', 'interaction-source-resolves'

    def test_a_party_whose_file_is_now_a_note_is_refused(self):
        self.assertEqual(self.lines(self.interaction()[0], L_I1, 'interaction', self.KIND), [])
        with self.file_becomes(L_ADA, note_text(L_ADA, 'Ada, now a note')):
            found = self.lines(self.interaction()[0], L_I1, 'interaction', self.KIND)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith('[ERROR]'), found)
        self.assertIn(f'party {L_ADA} (Ada Example) is a record but not a person or a company', found[0])

    def test_a_party_whose_file_is_gone_does_not_resolve(self):
        self.assertEqual(self.lines(self.interaction()[0], L_I1, 'interaction', self.RESOLVE), [])
        with self.file_becomes(L_BEN):
            found = self.lines(self.interaction()[0], L_I1, 'interaction', self.RESOLVE)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith('[WARN]'), found)
        self.assertIn(f'party {L_BEN} (Ben Example) does not resolve', found[0])

    def assert_source_unresolved(self, text):
        self.assertEqual(self.lines(self.interaction()[0], L_I1, 'interaction', self.SOURCE), [])
        with self.file_becomes(L_SRC, text):
            found = self.lines(self.interaction()[0], L_I1, 'interaction', self.SOURCE)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith('[WARN]'), found)
        self.assertIn(f'source {L_SRC} does not resolve', found[0])

    def test_a_source_whose_file_is_gone_does_not_resolve(self):
        # The stale-source case: the index row remains and the file does not.
        self.assert_source_unresolved(None)

    def test_a_source_whose_frontmatter_does_not_parse_does_not_resolve(self):
        self.assert_source_unresolved(L_UNPARSEABLE)


# ---- R3 ------------------------------------------------------------------------------------------------
class CompanyTypeFromTheFile(_LoadingStudio, unittest.TestCase):
    """R3 for company: a record is a company target only if its parsed frontmatter declares company. A
    row that still says company over a file that now declares another type gets no finding here."""

    def test_a_company_row_whose_file_is_now_a_note_is_not_a_target(self):
        _before, n_before, _d = self.company()
        with self.file_becomes(L_CGONE, note_text(L_CGONE, 'Gone, now a note')):
            findings, n, _defects = self.company()
            only = self.company(only={L_CGONE})
        self.assertEqual([f for f in findings if f' {L_CGONE} (company)' in f], [], findings)
        self.assertEqual(n, n_before - 1, findings)
        self.assertEqual(only, ([], 0, 0))


class InteractionTypeFromTheFile(_LoadingStudio, unittest.TestCase):
    """R3 for interaction, as for company."""

    def test_an_interaction_row_whose_file_is_now_a_note_is_not_a_target(self):
        _before, n_before, _d = self.interaction()
        with self.file_becomes(L_IGONE, note_text(L_IGONE, 'Gone, now a note')):
            findings, n, _defects = self.interaction()
            only = self.interaction(only={L_IGONE})
        self.assertEqual([f for f in findings if f' {L_IGONE} (interaction)' in f], [], findings)
        self.assertEqual(n, n_before - 1, findings)
        self.assertEqual(only, ([], 0, 0))


# ---- R4 ------------------------------------------------------------------------------------------------
L_ARCHIVED_UIDS = {L_OLD, L_OLD_SRC, L_MERGED, L_SURV}


class CompanyArchiveStaysContext(_LoadingStudio, unittest.TestCase):
    """R4 for company: the current-and-archive union is still the context. An archived company with a
    readable file is a merge target, an archived person with one is an owner, and a source that names an
    archived record with a readable file resolves."""

    def test_the_fixture_archives_what_it_says(self):
        archived, current = self.surfaces()
        self.assertLessEqual(L_ARCHIVED_UIDS, archived)
        self.assertEqual(L_ARCHIVED_UIDS & current, set())

    def test_an_archived_merge_target_with_a_readable_file_resolves(self):
        findings, n, _defects = self.company(only={L_MERGED})
        self.assertEqual(n, 1, findings)
        self.assertEqual(self.lines(findings, L_MERGED, 'company', 'company-merged-into-resolves'), [], findings)

    def test_an_archived_owner_with_a_readable_file_resolves(self):
        self.assertEqual(self.lines(self.company()[0], L_ACME, 'company', 'company-owners-valid'), [])

    def test_a_source_that_names_an_archived_record_resolves(self):
        self.assertEqual(self.lines(self.company()[0], L_ACME, 'company', 'company-sources-resolve'), [])


class InteractionArchiveStaysContext(_LoadingStudio, unittest.TestCase):
    """R4 for interaction: an archived person and an archived company with readable files are parties,
    and a source that names an archived record with a readable file resolves."""

    def test_the_fixture_archives_what_it_says(self):
        archived, current = self.surfaces()
        self.assertLessEqual(L_ARCHIVED_UIDS, archived)
        self.assertEqual(L_ARCHIVED_UIDS & current, set())

    def test_an_archived_party_with_a_readable_file_is_a_party(self):
        findings = self.interaction()[0]
        for check in ('interaction-parties-resolve', 'interaction-party-kind'):
            with self.subTest(check=check):
                self.assertEqual(self.lines(findings, L_I1, 'interaction', check), [], findings)

    def test_a_source_that_names_an_archived_record_resolves(self):
        self.assertEqual(self.lines(self.interaction()[0], L_I2, 'interaction', 'interaction-source-resolves'), [])


# ---- R5 ------------------------------------------------------------------------------------------------
class ThreeLoadersAgree(_LoadingStudio, unittest.TestCase):
    """R5: person, company and interaction load alike on one fixture: a missing indexed record is the
    same finding in each, and a row whose file now declares another type is no target in any."""

    GONE = ((L_PGONE, 'person'), (L_CGONE, 'company'), (L_IGONE, 'interaction'))

    def run_family(self, kind: str, only=None) -> tuple:
        return getattr(self, kind)(only=only)

    def test_a_missing_indexed_record_is_the_same_finding_in_each(self):
        with self.file_becomes(L_PGONE), self.file_becomes(L_CGONE), self.file_becomes(L_IGONE):
            results = {kind: (self.run_family(kind), self.run_family(kind, only={uid})) for uid, kind in self.GONE}
        for uid, kind in self.GONE:
            with self.subTest(kind=kind):
                expected = f'{self.unreadable(uid, kind)}; its index row names vault/files/{uid}.md'
                full, only = results[kind]
                self.assertEqual([f for f in full[0] if f' {uid} ' in f], [expected], full)
                self.assertEqual(only, ([expected], 1, 1))

    def test_a_row_whose_file_is_now_a_note_is_no_target_in_any(self):
        notes = [self.file_becomes(uid, note_text(uid, f'{kind}, now a note')) for uid, kind in self.GONE]
        with notes[0], notes[1], notes[2]:
            results = {kind: (self.run_family(kind), self.run_family(kind, only={uid})) for uid, kind in self.GONE}
        for uid, kind in self.GONE:
            with self.subTest(kind=kind):
                full, only = results[kind]
                self.assertEqual([f for f in full[0] if f' {uid} ({kind})' in f], [], full)
                self.assertEqual(only, ([], 0, 0))

    def test_a_malformed_type_is_the_same_finding_in_each(self):
        changed = [self.file_becomes(uid, with_type(loading_records()[uid], _ABSENT)) for uid, _kind in self.GONE]
        with changed[0], changed[1], changed[2]:
            results = {kind: (self.run_family(kind), self.run_family(kind, only={uid})) for uid, kind in self.GONE}
        for uid, kind in self.GONE:
            with self.subTest(kind=kind):
                expected = f'[ERROR] {uid} ({kind}): record malformed: it declares no type; its index row says {kind}'
                full, only = results[kind]
                self.assertEqual([f for f in full[0] if f' {uid} ' in f], [expected], full)
                self.assertEqual(only, ([expected], 1, 1))


# ---- R6: a .py tool is read by the canonical reader for its format ------------------------------------
T_ADA, T_BEN, T_SRC = 'beef0000a0b1', 'beef0000b0c1', 'beef00005c21'
T_COMPANY, T_SOURCED, T_PARTY = 'beef0000cc21', 'beef0000cd21', 'beef0000cd22'


def tool_records(tool_uid: str) -> dict:
    """A company and an interaction that cite a real tool as their source, and an interaction that
    names it as a party (Metis G151's residual 1)."""
    return {
        T_ADA: person_text(T_ADA, 'Ada Example'),
        T_BEN: person_text(T_BEN, 'Ben Example'),
        T_SRC: note_text(T_SRC, 'A thread'),
        T_COMPANY: company_text(T_COMPANY, 'Example Co',
                                roles=[{'role': 'prospect', 'level': 'sourced', 'source': tool_uid}]),
        T_SOURCED: interaction_text(T_SOURCED, '2026-10-01 Ada writes to Ben',
                                    [party(T_ADA, 'Ada Example', 'author'), party(T_BEN, 'Ben Example', 'recipient')],
                                    tool_uid),
        T_PARTY: interaction_text(T_PARTY, '2026-10-01 Tool writes to Ben',
                                  [party(tool_uid, 'A real tool', 'author'), party(T_BEN, 'Ben Example', 'recipient')],
                                  T_SRC),
    }


class _ToolStudio(_LoadingStudio):
    @classmethod
    def records(cls) -> dict:
        from test_person_checks_f015e652f0dc import canonical_tool  # noqa: PLC0415 -- B1's one choice of tool
        cls.tool_uid, cls.tool_path = canonical_tool()
        return tool_records(cls.tool_uid)


class CompanyCanonicalToolRecord(_ToolStudio, unittest.TestCase):
    """R6 for company: a real tool cited as a source resolves, read through lib/python_tool_frontmatter."""

    def test_the_tool_is_indexed_and_the_markdown_split_cannot_read_it(self):
        rows = {json.loads(line)['uid']: json.loads(line) for line in
                (self.studio.root / 'vault' / '00-index.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()}
        self.assertEqual((rows[self.tool_uid]['type'], rows[self.tool_uid]['path']), ('tool', self.tool_path))
        text = (self.studio.root / self.tool_path).read_text(encoding='utf-8')
        self.assertIsNone(_cc().split(text)[0], 'the fixture tool no longer needs the canonical reader')

    def test_a_canonical_tool_cited_as_a_source_resolves(self):
        for only in (None, {T_COMPANY}):
            with self.subTest(only=only):
                findings, n, _defects = self.company(only=only)
                self.assertEqual(n, 1, findings)
                self.assertEqual(self.lines(findings, T_COMPANY, 'company', 'company-sources-resolve'), [], findings)


class InteractionCanonicalToolRecord(_ToolStudio, unittest.TestCase):
    """R6 for interaction: a real tool cited as a source resolves, and named as a party it is AC10's
    wrong-type ERROR (interaction-party-kind), not an unresolved WARN."""

    def test_a_canonical_tool_cited_as_a_source_resolves(self):
        for only in (None, {T_SOURCED}):
            with self.subTest(only=only):
                findings = self.interaction(only=only)[0]
                self.assertEqual(self.lines(findings, T_SOURCED, 'interaction', 'interaction-source-resolves'), [], findings)

    def test_a_canonical_tool_as_a_party_is_the_wrong_type_error(self):
        for only in (None, {T_PARTY}):
            with self.subTest(only=only):
                findings, _n, defects = self.interaction(only=only)
                kind = self.lines(findings, T_PARTY, 'interaction', 'interaction-party-kind')
                self.assertEqual(kind, [f'[ERROR] {T_PARTY} (interaction): interaction-party-kind: party {self.tool_uid} '
                                        f'(A real tool) is a record but not a person or a company'], findings)
                self.assertEqual(self.lines(findings, T_PARTY, 'interaction', 'interaction-parties-resolve'), [], findings)
                self.assertGreaterEqual(defects, 1, findings)


# ---- R7: a malformed type under the family's row is a target, not zero work ---------------------------
def with_type(text: str, value) -> str:
    """The record `text` with its type removed (`_ABSENT`) or set to `value`."""
    fm, body = split_record(text)
    if value is _ABSENT:
        fm.pop('type')
    else:
        fm['type'] = value
    return record_text(fm, body.lstrip('\n'))


class _MalformedType(_LoadingStudio):
    UID, KIND = '', ''

    def assert_malformed(self, value, words: str):
        run = getattr(self, self.KIND)
        before, n_before, defects_before = run()
        with self.file_becomes(self.UID, with_type(loading_records()[self.UID], value)):
            findings, n, defects = run()
            only = run(only={self.UID})
        expected = f'[ERROR] {self.UID} ({self.KIND}): record malformed: {words}; its index row says {self.KIND}'
        self.assertEqual([f for f in findings if f' {self.UID} ' in f], [expected], findings)
        self.assertEqual((n, defects), (n_before, defects_before + 1), findings)
        self.assertEqual([f for f in findings if f' {self.UID} ' not in f], before, 'the other records changed')
        self.assertEqual(only, ([expected], 1, 1))

    def test_a_missing_type_is_a_malformed_target(self):
        self.assert_malformed(_ABSENT, 'it declares no type')

    def test_a_null_type_is_a_malformed_target(self):
        self.assert_malformed(None, 'its type is null')

    def test_a_list_type_is_a_malformed_target(self):
        self.assert_malformed([], 'its type is a list ([]), not a type name')

    def test_an_empty_type_is_a_malformed_target(self):
        self.assert_malformed('', 'its type is empty')


class CompanyMalformedTypeIsAFinding(_MalformedType, unittest.TestCase):
    """R7 for company: under a company row, a missing, null, list or empty type is one ERROR, counted,
    in a full scan and under only."""
    UID, KIND = L_CGONE, 'company'


class InteractionMalformedTypeIsAFinding(_MalformedType, unittest.TestCase):
    """R7 for interaction, as for company."""
    UID, KIND = L_IGONE, 'interaction'


# ---- R8: an mcp-tool's JSON is read by the indexer's own reader ---------------------------------------
class _JsonToolStudio(_LoadingStudio):
    """Metis G151's synthetic mcp-tool JSON in vault/tools, indexed by the real rebuild, cited as a source
    by a company and an interaction and named as a party by another interaction."""

    @classmethod
    def extra_files(cls) -> dict:
        from test_person_checks_f015e652f0dc import json_tool_payload  # noqa: PLC0415 -- B1's one fixture
        return {f'vault/tools/{cls.tool_uid}.json': json.dumps(json_tool_payload(cls.tool_uid), indent=2) + '\n'}

    @classmethod
    def records(cls) -> dict:
        from test_person_checks_f015e652f0dc import JSON_TOOL  # noqa: PLC0415
        cls.tool_uid = JSON_TOOL
        return tool_records(cls.tool_uid)


class CompanyJsonToolRecord(_JsonToolStudio, unittest.TestCase):
    """R8 for company: a JSON tool cited as a source resolves, read through lib/json_tool_metadata."""

    def test_the_json_tool_is_indexed_and_the_markdown_split_cannot_read_it(self):
        rows = {json.loads(line)['uid']: json.loads(line) for line in
                (self.studio.root / 'vault' / '00-index.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()}
        self.assertEqual((rows[self.tool_uid]['type'], rows[self.tool_uid]['path']),
                         ('tool', f'vault/tools/{self.tool_uid}.json'))
        text = (self.studio.root / 'vault' / 'tools' / f'{self.tool_uid}.json').read_text(encoding='utf-8')
        self.assertIsNone(_cc().split(text)[0], 'the fixture no longer needs the JSON reader')

    def test_a_json_tool_cited_as_a_source_resolves(self):
        for only in (None, {T_COMPANY}):
            with self.subTest(only=only):
                findings, n, _defects = self.company(only=only)
                self.assertEqual(n, 1, findings)
                self.assertEqual(self.lines(findings, T_COMPANY, 'company', 'company-sources-resolve'), [], findings)


class InteractionJsonToolRecord(_JsonToolStudio, unittest.TestCase):
    """R8 for interaction: a JSON tool cited as a source resolves, and named as a party it is AC10's
    wrong-type ERROR (interaction-party-kind), not an unresolved WARN."""

    def test_a_json_tool_cited_as_a_source_resolves(self):
        for only in (None, {T_SOURCED}):
            with self.subTest(only=only):
                findings = self.interaction(only=only)[0]
                self.assertEqual(self.lines(findings, T_SOURCED, 'interaction', 'interaction-source-resolves'), [], findings)

    def test_a_json_tool_as_a_party_is_the_wrong_type_error(self):
        for only in (None, {T_PARTY}):
            with self.subTest(only=only):
                findings, _n, defects = self.interaction(only=only)
                kind = self.lines(findings, T_PARTY, 'interaction', 'interaction-party-kind')
                self.assertEqual(kind, [f'[ERROR] {T_PARTY} (interaction): interaction-party-kind: party {self.tool_uid} '
                                        f'(A real tool) is a record but not a person or a company'], findings)
                self.assertEqual(self.lines(findings, T_PARTY, 'interaction', 'interaction-parties-resolve'), [], findings)
                self.assertGreaterEqual(defects, 1, findings)


class _JsonReadingIsTheIndexers:
    """R8b: on every JSON shape of B1's corpus, the five hard ones included, the indexer admits a file
    exactly when this family's loader reads a record from it, with the same uid and type, the fields the
    loaders rely on. The loader reads the parsed tropo_metadata object; the indexer's row comes from its
    lossy serialization and so cuts a title at " #" ("Fold #2 of the memory" becomes "Fold"), which no
    loader reads and which is the indexer's own task, not this delta's."""

    FAMILY = None

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(f'indexer_for_a210_r8b_{cls.__name__}',
                                                      str(TOOLS / 'tropo-rebuild-index.py'))
        cls.indexer = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.indexer
        spec.loader.exec_module(cls.indexer)

    def test_the_loader_reads_each_json_file_as_the_indexer_does(self):
        from test_person_checks_f015e652f0dc import JSON_SHAPES  # noqa: PLC0415 -- B1's one corpus
        family = {'company': _cc, 'interaction': _ic}[self.FAMILY]()
        with tempfile.TemporaryDirectory(prefix='a210-r8b-') as tmp:
            for number, (label, (payload, is_record)) in enumerate(JSON_SHAPES.items()):
                with self.subTest(shape=label):
                    path = Path(tmp) / f'shape-{number}.json'
                    path.write_text(json.dumps(payload), encoding='utf-8')
                    row = self.indexer.process_tool_file(path)
                    try:
                        fm = family._read(path)[0]
                    except ValueError:
                        fm = None
                    self.assertEqual((row is not None, fm is not None), (is_record, is_record), (row, fm))
                    if is_record:
                        self.assertEqual((fm['uid'], fm['type']), (row['uid'], row['type']))


class CompanyJsonReadingIsTheIndexers(_JsonReadingIsTheIndexers, unittest.TestCase):
    FAMILY = 'company'


class InteractionJsonReadingIsTheIndexers(_JsonReadingIsTheIndexers, unittest.TestCase):
    FAMILY = 'interaction'


# ==== controls ======================================================================================
COMPANY_LIB_REL = "vault/tools/lib/company_checks.py"
INTERACTION_LIB_REL = "vault/tools/lib/interaction_checks.py"
DIRECT_CONTACT_REL = "vault/tools/lib/direct_contact.py"
COMPANY_CAPSULE_REL = "vault/capsules/tropo-company.capsule.md"
INTERACTION_CAPSULE_REL = "vault/capsules/tropo-interaction.capsule.md"
COMPANY_TEMPLATE_REL = "vault/capsules/templates/company.template.md"

#: A ship-artifact entry leaving one file out of the template folder's recursive copy: how a real
#: hand omits a file from the box (the per-file skip override the release build honours).
OMIT_INTERACTION_TEMPLATE = """---
uid: beefb2c0aaaa
title: 'Ship: skip vault/capsules/templates/interaction.template.md'
type: ship-artifact
kind: file
target:
  - release
canonical_source: argo-os/vault/capsules/templates/interaction.template.md
source_mode: skip
ship_verdict: DENY
extraction_scope: argo-reference
parent: a146e15c
member_of:
  - b2e7d4a9
status: active
state: active
owner: argus
created: 2026-10-06
created_by: fixture
governed_by: eeb59ddf
schema_version: 2
---

# Ship: skip the interaction template
"""

#: name -> (test class, [(file, anchor or None to create the file, replacement or content)], what it removes)
CONTROLS = {
    "template-sha-drift": (
        "BothAreMintable",
        [(COMPANY_TEMPLATE_REL, '"Inc." and "Ltd." variants', '"Inc." and "Ltd." Variants')],
        "edits one byte of the company template, so its sha no longer matches the capsule's binding",
    ),
    "drop-callers": (
        "ChecksHaveCallers",
        [("vault/tools/tropo-validate.py",
          "        from lib.company_checks import run_all_company_checks\n"
          "        co_findings, co_total, co_errors = run_all_company_checks(vault)\n",
          "        co_findings, co_total, co_errors = [], 0, 0\n"),
         ("vault/tools/tropo-validate.py",
          "        from lib.interaction_checks import run_all_interaction_checks\n"
          "        ix_findings, ix_total, ix_errors = run_all_interaction_checks(vault)\n",
          "        ix_findings, ix_total, ix_errors = [], 0, 0\n"),
         ("vault/tools/tropo-check-one.py",
          '    "company":      ("lib.company_checks",           "run_all_company_checks"),\n'
          '    "interaction":  ("lib.interaction_checks",       "run_all_interaction_checks"),\n', "")],
        "removes tropo-validate's two calls and tropo-check-one's two DISPATCHER rows",
    ),
    "hard-code-studio-name": (
        "NothingStudioSpecific",
        [(COMPANY_CAPSULE_REL, "1. **Check before creating.** Search names, aliases and identifiers first",
          "1. **Check before creating.** As MindBridge does, search names, aliases and identifiers first")],
        "puts one MindBridge name back into the company capsule's Rule 1",
    ),
    "principal-always-required": (
        "PrincipalRequiredFromActive",
        [(COMPANY_LIB_REL, '        if rec.fm.get("status") == "active":\n            return [(_new_rule_grade(rec), CHECK_PRINCIPAL_VALID,',
          '        if rec.fm.get("status") != "archived":\n            return [(_new_rule_grade(rec), CHECK_PRINCIPAL_VALID,')],
        "makes check 5 demand a principal at proposed too (required unless archived)",
    ),
    "count-flagged-owners": (
        "OwnerHandover",
        [(COMPANY_LIB_REL, 'o.get("rank") == "ultimate"\n                      and not _flagged(o, HISTORY_FLAGS)]',
          'o.get("rank") == "ultimate"]')],
        "counts every ultimate rank toward the one-ultimate rule, flags or not",
    ),
    "owners-ignore-only-retracted": (
        "OwnerHandover",
        [(COMPANY_LIB_REL, 'HISTORY_FLAGS = frozenset({"superseded", "retracted"})',
          'HISTORY_FLAGS = frozenset({"retracted"})')],
        "a partial regression: only a retracted owner stops counting, so a superseded one still does",
    ),
    "collide-with-archived": (
        "AnchorsAndCollisions",
        [(COMPANY_LIB_REL, "        if other_uid not in ctx.current:\n            continue\n", "")],
        "includes archived and merged companies in the collision comparisons",
    ),
    "rule-without-check": (
        "CapsulesAndChecksAgree",
        [(COMPANY_CAPSULE_REL, "| State machine, `active` | `company-active-has-anchor` |\n",
          "| State machine, `active` | `company-active-has-anchor` |\n"
          "| Rule 15, a founding date is recorded | `company-founding-date-present` |\n")],
        "adds a rule row naming a check the library lacks",
    ),
    "accept-missing-occurred": (
        "InteractionRequiredFields",
        [(INTERACTION_LIB_REL, '    if "occurred" not in rec.fm:\n        out.append((grade, CHECK_OCCURRENCE_VALID,',
          '    if False:\n        out.append((grade, CHECK_OCCURRENCE_VALID,')],
        "lets an absent occurred key through, as the source verifier did",
    ),
    "count-cc": (
        "DirectContactIsDefinedOnce",
        [(DIRECT_CONTACT_REL, 'RECEIVED_ROLES = frozenset({"recipient"})', 'RECEIVED_ROLES = frozenset({"recipient", "cc"})')],
        "counts a cc as direct contact",
    ),
    "count-bcc": (
        "DirectContactIsDefinedOnce",
        [(DIRECT_CONTACT_REL, 'RECEIVED_ROLES = frozenset({"recipient"})', 'RECEIVED_ROLES = frozenset({"recipient", "bcc"})')],
        "a partial regression: counts a bcc, not a cc",
    ),
    "count-target-only": (
        "DirectContactIsDefinedOnce",
        [(DIRECT_CONTACT_REL, "        return _wrote_to(a_roles, b_roles) or _wrote_to(b_roles, a_roles)\n",
          "        return bool(b_roles & (RECEIVED_ROLES | {AUTHOR}))\n")],
        "drops the other-party test for written kinds: the target writing or receiving is enough",
    ),
    "accept-same-party-twice": (
        "ParticipantsMakeSense",
        [(INTERACTION_LIB_REL, "    both = sorted(attended & invited)\n", "    both = []\n")],
        "removes the attended-and-invited distinctness check",
    ),
    "refuse-archived-party": (
        "ParticipantsMakeSense",
        # Re-aimed by Argus A210 at the party loop that now reads each party's file; same mutation.
        [(INTERACTION_LIB_REL, '    for uid, row in rows.items():\n        if row.get("type") in PARTY_TYPES:\n',
          '    for uid, row in current_rows.items():\n        if row.get("type") in PARTY_TYPES:\n')],
        "makes the party context current-only, so a party archived or merged later is not a party",
    ),
    "accept-wrong-type": (
        "ParticipantsMakeSense",
        [(INTERACTION_LIB_REL, 'PARTY_TYPES = frozenset({"person", "company"})', 'PARTY_TYPES = frozenset({"person", "company", "note"})')],
        "lets a note pass as a party, as the source accepted pilot notes",
    ),
    "agent-confirms-itself": (
        "ConfirmationIsClosed",
        [(INTERACTION_LIB_REL,
          "        return [(grade, CHECK_CONFIRMED_BY_PRINCIPAL,\n"
          "                 f\"confirmed_by {actor!r} is the agent that created this record: an agent never confirms its own claim\")]\n",
          "        return []\n")],
        "accepts the creating agent as confirmer",
    ),
    "contact-confirms": (
        "ConfirmationIsClosed",
        [(INTERACTION_LIB_REL, '                    return "names a person record with no principal_uid: a contact, not an authority"\n',
          "                    return None\n")],
        "accepts any person record as confirmer",
    ),
    "drop-convention-text": (
        "CommitmentTaskConvention",
        [(INTERACTION_CAPSULE_REL, " The convention (1.0, A9, f01569bcd334): " + CONVENTION + ".", "")],
        "deletes the commitment convention sentence from Rule 9",
    ),
    "local-phone-regex": (
        "OnePrivacyRule",
        [(INTERACTION_LIB_REL,
          "    return [(grade, CHECK_NO_PERSONAL_CONTACT, message)\n"
          "            for grade, _path, message in personal_contact.scan(\n"
          "                rec.fm, rec.body, rec.frontmatter_text, allow_email_work=False)]\n",
          "    text = rec.frontmatter_text + \"\\n\" + rec.body + \"\\n\" + str(rec.fm.get(\"summary\") or \"\")\n"
          "    return [(ERROR, CHECK_NO_PERSONAL_CONTACT, \"phone number\")\n"
          "            for _m in re.finditer(r\"(?<![\\w.])(?:\\+?1[\\s.\\-]?)?(?:\\(\\d{3}\\)|\\d{3})[\\s.\\-]\\d{3}[\\s.\\-]\\d{4}(?![\\w])\", text)]\n"
          "    # allow_email_work=False personal_contact.scan( kept in a comment\n")],
        "gives interaction_checks its own North American phone pattern instead of the shared scan",
    ),
    "raise-on-malformed": (
        "MalformedIsAFinding",
        [(COMPANY_LIB_REL, "        except Malformed as exc:\n            out.append((ERROR, check_id, str(exc)))\n",
          "        except Malformed as exc:\n            raise\n")],
        "re-raises the first malformed-field exception instead of reporting it",
    ),
    "drop-compatibility-declaration": (
        "ZeroPointOneStaysValid",
        [(COMPANY_CAPSULE_REL, "compatible_capsule_versions: ['0.1', '1.0']\n", "")],
        "removes the company capsule's 0.1 compatibility declaration",
    ),
    "drop-scan-call": (
        "PrivacyRuleIsOsWide",
        [(COMPANY_LIB_REL,
          "    return [(grade, CHECK_NO_CONTACT_DETAILS, message)\n"
          "            for grade, _path, message in personal_contact.scan(\n"
          "                rec.fm, rec.body, rec.frontmatter_text, allow_email_work=False)]\n",
          "    return []\n")],
        "removes the scan call from the company library",
    ),
    "omit-interaction-from-ship": (
        "FreshStudioAdoptsWhole",
        [("vault/files/beefb2c0aaaa.md", None, OMIT_INTERACTION_TEMPLATE)],
        "adds a per-file skip override that leaves the interaction template out of the ship selection",
    ),
    # Argus A210: each puts one half of the old loading back in ONE family, the partial regression a hand
    # makes, and the class of the ruling it breaks must fail.
    "company-missing-file-skipped": (
        "CompanyMissingFileIsAFinding",
        [(COMPANY_LIB_REL,
          "        if path is None:\n"
          "            # An indexed company whose file cannot be found is a finding, never a record that\n"
          "            # silently stops existing (A210 R1).\n"
          "            if rows.get(uid, {}).get(\"type\") == TYPE:\n"
          "                unreadable[uid] = _no_file(uid, rows[uid])\n"
          "            continue\n",
          "        if path is None:\n            continue\n")],
        "skips an indexed company whose file cannot be found before it can be reported, as before",
    ),
    "interaction-missing-file-skipped": (
        "InteractionMissingFileIsAFinding",
        [(INTERACTION_LIB_REL,
          "        if path is None:\n"
          "            # An indexed interaction whose file cannot be found is a finding, never a record\n"
          "            # that silently stops existing (A210 R1).\n"
          "            if rows.get(uid, {}).get(\"type\") == TYPE:\n"
          "                unreadable[uid] = _no_file(uid, rows[uid])\n"
          "            continue\n",
          "        if path is None:\n            continue\n")],
        "skips an indexed interaction whose file cannot be found before it can be reported, as before",
    ),
    "company-resolve-trusts-index-row": (
        "CompanyContextFromTheFile",
        [(COMPANY_LIB_REL, "              resolve=lambda uid: fm_of(uid) is not None,\n",
          "              resolve=lambda uid: uid in rows or fm_of(uid) is not None,\n")],
        "lets a bare index row prove a source exists again, in front of the file check",
    ),
    "interaction-resolve-trusts-index-row": (
        "InteractionContextFromTheFile",
        [(INTERACTION_LIB_REL, "              resolve=lambda uid: fm_of(uid) is not None,\n",
          "              resolve=lambda uid: uid in rows or fm_of(uid) is not None,\n")],
        "lets a bare index row prove a source or party exists again, in front of the file check",
    ),
    "company-people-from-index-type": (
        "CompanyContextFromTheFile",
        [(COMPANY_LIB_REL, '            if fm is not None and fm.get("type") == "person":\n',
          "            if fm is not None:\n")],
        "builds company's people from the index row's type again, whatever type the file now declares",
    ),
    "interaction-parties-from-index-type": (
        "InteractionContextFromTheFile",
        [(INTERACTION_LIB_REL, '            if fm is not None and _one_of(fm.get("type"), PARTY_TYPES):\n',
          "            if fm is not None:\n")],
        "admits any readable file under a person or company row as a party again, whatever type it declares",
    ),
    "company-admit-by-index-type": (
        "CompanyTypeFromTheFile",
        [(COMPANY_LIB_REL, '        if fm.get("type") != TYPE:\n',
          '        if fm.get("type") != TYPE and rows.get(uid, {}).get("type") != TYPE:\n')],
        "lets the index row's type admit a record whose file declares another type, as before",
    ),
    "interaction-admit-by-index-type": (
        "InteractionTypeFromTheFile",
        [(INTERACTION_LIB_REL, '        if fm.get("type") != TYPE:\n',
          '        if fm.get("type") != TYPE and rows.get(uid, {}).get("type") != TYPE:\n')],
        "lets the index row's type admit a record whose file declares another type, as before",
    ),
    "company-context-current-only": (
        "CompanyArchiveStaysContext",
        [(COMPANY_LIB_REL, "    union = index_surfaces.load_index_records(vault, include_archive=True)\n",
          "    union = index_surfaces.load_index_records(vault)\n")],
        "replaces the current-and-archive union with the current index alone",
    ),
    "interaction-context-current-only": (
        "InteractionArchiveStaysContext",
        [(INTERACTION_LIB_REL, "    union = index_surfaces.load_index_records(vault, include_archive=True)\n",
          "    union = index_surfaces.load_index_records(vault)\n")],
        "replaces the current-and-archive union with the current index alone",
    ),
    # Argus A210, Metis G151's residuals: R6 (a .py tool is read by its canonical reader) and R7 (a malformed
    # type under the family's row stays a target), one family at a time.
    # R6's two controls, re-aimed by R8 at the format table that replaced the one-line dispatch; same mutation.
    "company-tool-read-as-markdown": (
        "CompanyCanonicalToolRecord",
        [(COMPANY_LIB_REL, '_READERS = {".py": _split_tool, ".json": _split_json_tool}\n',
          '_READERS = {".json": _split_json_tool}\n')],
        "reads a .py tool with the Markdown split again, so a real tool cited as a source does not resolve",
    ),
    "interaction-tool-read-as-markdown": (
        "InteractionCanonicalToolRecord",
        [(INTERACTION_LIB_REL, '_READERS = {".py": _split_tool, ".json": _split_json_tool}\n',
          '_READERS = {".json": _split_json_tool}\n')],
        "reads a .py tool with the Markdown split again: a tool source does not resolve, and a tool party is an "
        "unresolved WARN instead of the wrong-type ERROR",
    ),
    "company-json-yaml-round-trip": (
        "CompanyJsonReadingIsTheIndexers",
        [(COMPANY_LIB_REL, "    fm = json_tool_metadata.parse_tropo_metadata(text)\n",
          '    fm = yaml.safe_load(json_tool_metadata.split_json_tropo_metadata(text) or "null")\n')],
        "reads a JSON tool through a YAML round trip of the indexer's serialization again (R8b)",
    ),
    "interaction-json-yaml-round-trip": (
        "InteractionJsonReadingIsTheIndexers",
        [(INTERACTION_LIB_REL, "    fm = json_tool_metadata.parse_tropo_metadata(text)\n",
          '    fm = yaml.safe_load(json_tool_metadata.split_json_tropo_metadata(text) or "null")\n')],
        "reads a JSON tool through a YAML round trip of the indexer's serialization again (R8b)",
    ),
    "company-json-read-as-markdown": (
        "CompanyJsonToolRecord",
        [(COMPANY_LIB_REL, '_READERS = {".py": _split_tool, ".json": _split_json_tool}\n',
          '_READERS = {".py": _split_tool}\n')],
        "reads an mcp-tool's JSON with the Markdown split again, so a JSON tool cited as a source does not resolve (R8)",
    ),
    "interaction-json-read-as-markdown": (
        "InteractionJsonToolRecord",
        [(INTERACTION_LIB_REL, '_READERS = {".py": _split_tool, ".json": _split_json_tool}\n',
          '_READERS = {".py": _split_tool}\n')],
        "reads an mcp-tool's JSON with the Markdown split again: a JSON tool source does not resolve, and a JSON "
        "tool party is an unresolved WARN instead of the wrong-type ERROR (R8)",
    ),
    "company-non-string-type-is-another-type": (
        "CompanyMalformedTypeIsAFinding",
        [(COMPANY_LIB_REL, '    if "type" not in fm:\n        return "it declares no type"\n', "    return None\n")],
        "treats every non-string type (missing, null, a list) as another type's name, so it leaves the family",
    ),
    "interaction-non-string-type-is-another-type": (
        "InteractionMalformedTypeIsAFinding",
        [(INTERACTION_LIB_REL, '    if "type" not in fm:\n        return "it declares no type"\n', "    return None\n")],
        "treats every non-string type (missing, null, a list) as another type's name, so it leaves the family",
    ),
}


def _run_class(staged: Path, test_class: str) -> tuple:
    proc = subprocess.run([sys.executable, '-B', str(staged / TEST_REL), test_class, '-v'], cwd=staged,
                          capture_output=True, text=True, env=_child_env(), timeout=5400)
    out = proc.stdout + proc.stderr
    ran = re.search(r'^Ran (\d+) test', out, re.M)
    if proc.returncode == 0:
        verdict = 'passed'
    elif re.search(r'^FAILED \(failures=\d+(?:, skipped=\d+)?\)$', out, re.M):
        verdict = 'assertion'
    elif re.search(r'^FAILED \(failures=\d+, errors=\d+', out, re.M):
        verdict = 'mixed'
    else:
        verdict = 'error'
    return verdict, int(ran.group(1)) if ran else 0, out


def run_staged_control(name: str) -> int:
    """Stage HEAD, prove the class green, apply the mutation once, prove it red by assertion.

    Exit codes as tropo-verify reads them (f0152c17aaf0): 1 CAUGHT, 0 MISSED, 2 could not aim
    or the class errored rather than failed by assertion."""
    test_class, edits, why = CONTROLS[name]
    print(f'control {name}: {why}')
    committed = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-e', f'HEAD:{TEST_REL}'],
                               capture_output=True, env=_child_env())
    if committed.returncode != 0:
        print(f'CONTROL REFUSED: {TEST_REL} is not committed at HEAD; commit before running a control')
        return 2
    tmp = Path(tempfile.mkdtemp(prefix=f'b2-control-{name}-'))
    staged = tmp / 'wt'
    try:
        subprocess.run(['git', '-C', str(ROOT), 'worktree', 'add', '-q', '--detach', str(staged), 'HEAD'],
                       check=True, env=_child_env(), capture_output=True)
        verdict, ran, out = _run_class(staged, test_class)
        if verdict != 'passed' or ran == 0:
            print(f'CONTROL REFUSED: {test_class} is not green unmutated ({verdict}, ran {ran})')
            print(out[-3000:])
            return 2
        print(f'baseline: {test_class} green unmutated, ran {ran}')
        for rel, anchor, replacement in edits:
            path = staged / rel
            if anchor is None:
                if path.exists():
                    print(f'CONTROL DID NOT APPLY: {name}: {rel} already exists')
                    return 2
                path.write_text(replacement, encoding='utf-8')
                print(f'mutation applied once: created {rel}')
                continue
            text = path.read_text(encoding='utf-8')
            hits = text.count(anchor)
            if hits != 1:
                print(f'CONTROL DID NOT APPLY: {name}: anchor found {hits} times in {rel}')
                return 2
            mutated = text.replace(anchor, replacement)
            path.write_text(mutated, encoding='utf-8')
            if path.read_text(encoding='utf-8') != mutated or mutated == text:
                print(f'CONTROL DID NOT APPLY: {name}: {rel} does not hold the mutation')
                return 2
            print(f'mutation applied once: {rel}')
        print(f'CONTROL APPLIED: {name}: ' + ', '.join(sorted({rel for rel, _a, _r in edits})))
        verdict, ran, out = _run_class(staged, test_class)
        print(out[-5000:])
        if ran == 0:
            print(f'ERROR {name}: no test ran under the mutation')
            return 2
        if verdict == 'passed':
            print(f'MISSED {name}: {test_class} stayed green with the mechanism removed')
            return 0
        if verdict != 'assertion':
            print(f'ERROR {name}: {test_class} went {verdict}, not red by assertion alone')
            return 2
        failures = re.findall(r'^FAIL: (\S+)', out, re.M)
        first = next((line for line in out.splitlines() if line.startswith('AssertionError')), 'AssertionError')
        print(f'CAUGHT {name}: {len(failures)} assertion failure(s) in {test_class}: {", ".join(failures)}')
        print(f'  first: {first[:240]}')
        return 1
    finally:
        subprocess.run(['git', '-C', str(ROOT), 'worktree', 'remove', '--force', str(staged)],
                       capture_output=True, env=_child_env())
        shutil.rmtree(tmp, ignore_errors=True)


def control_main(argv: list) -> int | None:
    if '--list-controls' in argv:
        for name, (cls, _edits, why) in sorted(CONTROLS.items()):
            print(f'{name}: {cls} -- {why}')
        return 0
    if '--control' not in argv:
        return None
    idx = argv.index('--control')
    if idx + 1 >= len(argv) or argv[idx + 1] not in CONTROLS:
        print(f'CONTROL REFUSED: name one of {sorted(CONTROLS)}')
        return 2
    return run_staged_control(argv[idx + 1])


# ==== Rules the first-hand pass found unpinned (Talos T107, ERM B2 pass) ===============================
class CompanyRulesNoTestPinned(unittest.TestCase):
    """Each rule below stayed green under a one-line mutation of the real library (the control driver is in the
    T107 B2 report): a name over the limit, a principal that is the record's own uid, and each people-list field
    taken on its own. Every test keeps a control in the same fixture that must stay clean."""

    def found(self, fm, check, grade=None):
        return of_check(company_verify(fm), check, grade)

    def test_a_name_is_at_most_a_hundred_characters(self):
        at_limit = company_good()
        at_limit.update(name='N' * 100, title='N' * 100, aliases=[])
        self.assertEqual(self.found(at_limit, 'company-name-present'), [])
        over = company_good()
        over.update(name='N' * 101, title='N' * 101, aliases=[])
        self.assertTrue(self.found(over, 'company-name-present', 'ERROR'))

    def test_a_principal_cannot_be_the_companys_own_uid(self):
        fm = company_good()
        self.assertEqual(self.found(fm, 'company-principal-valid'), [])
        fm['principal'] = fm['uid']
        hits = self.found(fm, 'company-principal-valid', 'ERROR')
        self.assertTrue([h for h in hits if 'cannot sign for itself' in h[2]], hits)

    def test_only_ultimate_owners_count_toward_the_one_ultimate_rule(self):
        """Any number of `second` owners is fine; one ultimate beside them is fine; two live ultimates are not."""
        def with_owners(*owners):
            fm = company_good()
            fm['relationship_owners'] = [dict(rank=rank, owner='deadbeef0001') for rank in owners]
            return fm
        self.assertEqual(self.found(with_owners('second', 'second', 'second'), 'company-owners-valid'), [])
        self.assertEqual(self.found(with_owners('ultimate', 'second', 'second'), 'company-owners-valid'), [])
        self.assertTrue(self.found(with_owners('ultimate', 'ultimate'), 'company-owners-valid', 'ERROR'))
        self.assertTrue(self.found(with_owners('ultimate', 'second', 'ultimate'), 'company-owners-valid', 'ERROR'))

    def test_every_people_list_field_is_refused_on_its_own(self):
        """The capsule names six fields; dropping any one from the list must be seen."""
        fields = _cc().PEOPLE_LIST_FIELDS
        self.assertEqual(sorted(fields), sorted(('affiliations', 'members', 'people', 'employees', 'staff', 'contacts')))
        self.assertEqual(self.found(company_good(), 'company-no-people-list'), [])
        for field in fields:
            for value in (['deadbeef0001'], 'Ada Example', {'ada': 'deadbeef0001'}):
                with self.subTest(field=field, value=type(value).__name__):
                    fm = company_good()
                    fm[field] = value
                    self.assertTrue(self.found(fm, 'company-no-people-list', 'ERROR'))
        for empty in (None, '', [], {}):
            with self.subTest(empty=repr(empty)):
                fm = company_good()
                fm['members'] = empty
                self.assertEqual(self.found(fm, 'company-no-people-list'), [])


class InteractionRulesNoTestPinned(unittest.TestCase):
    """Interaction rules that stayed green under a one-line mutation of the real library (T107's B2 controls IX3 and
    IX14): a title that merely starts with digits is not date-first, and December ends its own year."""

    def found(self, fm, check, ctx=None):
        return of_check(interaction_verify(fm, ctx=ctx), check)

    def test_a_title_starts_with_a_date_not_with_digits(self):
        for title, warns in (('2026-08-14 Ada writes to Bob', False), ('2026-08 Ada writes', False), ('2026 Ada writes', False),
                             ('20261234 eight digits', True), ('12345 five digits', True), ('1999-2026 a span of years', True),
                             ('Ada writes to Bob on 2026-08-14', True)):
            with self.subTest(title=title):
                fm = interaction_good()
                fm['title'] = title
                self.assertEqual(bool(self.found(fm, 'interaction-title-date-first', ctx=interaction_ctx())), warns)

    def test_a_period_is_the_whole_month_and_december_ends_in_its_own_year(self):
        import datetime as dt
        period = _ic().period
        self.assertEqual(period('2026-12'), (dt.date(2026, 12, 1), dt.date(2026, 12, 31)))
        self.assertEqual(period('2025-12'), (dt.date(2025, 12, 1), dt.date(2025, 12, 31)))
        self.assertEqual(period('2026-02'), (dt.date(2026, 2, 1), dt.date(2026, 2, 28)))
        self.assertEqual(period('2028-02'), (dt.date(2028, 2, 1), dt.date(2028, 2, 29)))
        self.assertEqual(period('2026'), (dt.date(2026, 1, 1), dt.date(2026, 12, 31)))
        self.assertEqual(period(2026), (dt.date(2026, 1, 1), dt.date(2026, 12, 31)))

    def test_a_scheduled_december_is_not_past_in_october_and_an_occurred_one_is_still_in_the_future(self):
        import datetime as dt
        october = interaction_ctx(today=dt.date(2026, 10, 6))
        scheduled = interaction_good()
        scheduled.update(occurrence='scheduled', occurred='2026-12')
        scheduled['participants'] = [{'party': 'deadbeef0001', 'name': 'Ada Example', 'role': 'invited'},
                                     {'party': 'deadbeef0002', 'name': 'Bob Sample', 'role': 'invited'}]
        scheduled['interaction_type'] = 'meeting'
        self.assertEqual(self.found(scheduled, 'interaction-scheduled-not-past', ctx=october), [])
        occurred = dict(scheduled, occurrence='occurred')
        self.assertTrue(self.found(occurred, 'interaction-future-not-occurred', ctx=october))
        december = interaction_ctx(today=dt.date(2026, 12, 31))
        self.assertEqual(self.found(scheduled, 'interaction-scheduled-not-past', ctx=december), [])
        january = interaction_ctx(today=dt.date(2027, 1, 1))
        self.assertTrue(self.found(scheduled, 'interaction-scheduled-not-past', ctx=january))


if __name__ == '__main__':
    _code = control_main(sys.argv)
    if _code is not None:
        sys.exit(_code)
    unittest.main()
