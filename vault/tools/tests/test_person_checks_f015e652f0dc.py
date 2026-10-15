#!/usr/bin/env python3
"""ERM B1 (dev-spec f015e652f0dc): the person type's 14 checks, behind OS callers.

Built by the T105 sub-builder, 2026-10-04.

STEP 1 OF THE BUILD, ON PURPOSE. The pack's own proof comes first: the 17
negative controls, the positive control and the two must-not-fire controls of
MindBridge's `person_verify.py selftest` (person capsule pack, transfer drop
2026-10-03), ported case for case against `lib/person_checks.py`. The spec's
amendments add to them; none of them is weakened to fit.

Each later criterion of the spec has one test class here, named in that
criterion's `verify.command`.
"""
from __future__ import annotations

import contextlib
import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from support_f015e652f0dc import ScratchStudio, control_main  # noqa: E402

TEST_REL = "vault/tools/tests/test_person_checks_f015e652f0dc.py"
PILOT_FIXTURE = TESTS / "fixtures" / "person-pilot-f015e652f0dc.json"


def _person_checks():
    from lib import person_checks  # noqa: PLC0415 -- the module under test
    return person_checks


# ---- the pack's self-test, ported ----------------------------------------------------------------
# person_verify.py good(): the positive control's record.
def pack_good() -> dict:
    return {'uid': 'deadbeef0001', 'type': 'person', 'title': 'Ada Example', 'name': 'Ada Example',
            'status': 'proposed', 'state': 'active', 'principal': 'deadbeef0001', 'aliases': ['Ada'],
            'not_to_be_confused_with': [], 'identifiers': {},
            'affiliations': [{'org': 'Acme', 'role': 'CEO', 'level': 'sourced', 'source': 'src1'}],
            'facts': [{'text': 'Writes a newsletter.', 'level': 'unverified', 'source': 'src1', 'as_of': None}],
            'relationship_owners': []}


PACK_OTHER = {'uid': 'deadbeef0002', 'type': 'person', 'name': 'Bob Sample', 'aliases': ['Bobby'],
              'status': 'active', 'state': 'active'}


def pack_ctx():
    """person_verify.py selftest()'s fake Studio: two people, three resolvable sources, one
    of them (srcm) carrying the principal's own words."""
    pc = _person_checks()
    return pc.Ctx({'deadbeef0001': pack_good(), 'deadbeef0002': PACK_OTHER},
                  resolve=lambda u: 'x' if u in ('src1', 'srcm', 'deadbeef0001', 'deadbeef0002') else None,
                  source_fm=lambda u: {'surfaced_by': 'mike'} if u == 'srcm' else ({} if u == 'src1' else None))


def pack_verify(fm: dict, extra: str = '') -> list:
    """The pack verified yaml.safe_dump(fm) + extra as the raw file. The port keeps the same
    two surfaces: the frontmatter as written, and the extra text as the record's body."""
    pc = _person_checks()
    return pc.check_record(fm, extra, pack_ctx(), frontmatter_text=yaml.safe_dump(fm))


def _two_ultimates(f):
    f.update(relationship_owners=[
        {'rank': 'ultimate', 'owner': 'deadbeef0002', 'level': 'confirmed', 'source': 'srcm'},
        {'rank': 'ultimate', 'owner': 'deadbeef0002', 'level': 'confirmed', 'source': 'srcm'}])


#: The pack's 17 negative controls, in its order: (check, grade, mutation, extra body text).
PACK_NEGATIVE_CONTROLS = (
    ('person-type-literal', 'ERROR', lambda f: f.update(type='note'), ''),
    ('person-name-present', 'ERROR', lambda f: f.update(name='Someone Else'), ''),
    ('person-status-enum', 'ERROR', lambda f: f.update(status='review'), ''),
    ('person-state-matches-status', 'ERROR', lambda f: f.update(status='archived'), ''),
    ('person-principal-is-self', 'ERROR', lambda f: f.update(principal='deadbeef0003'), ''),
    ('person-levels-valid', 'ERROR',
     lambda f: f['facts'].append({'text': 'x', 'level': 'maybe', 'source': 'src1'}), ''),
    ('person-sources-resolve', 'WARN',
     lambda f: f['facts'].append({'text': 'x', 'level': 'sourced', 'source': 'nope'}), ''),
    ('person-confirmed-cites-principal', 'WARN',
     lambda f: f['facts'].append({'text': 'x', 'level': 'confirmed', 'source': 'src1'}), ''),
    ('person-identifiers-valid', 'ERROR', lambda f: f.update(identifiers={'linkedin': 'x'}), ''),
    ('person-identifiers-valid', 'ERROR', lambda f: f.update(identifiers={'m365_person_id': 'not-a-guid'}), ''),
    ('person-no-personal-contact', 'ERROR', lambda f: None, 'Reach Ada at ada@home.example today.'),
    ('person-no-personal-contact', 'ERROR', lambda f: None, 'Mobile 617-555-0142.'),
    ('person-owners-valid', 'ERROR', _two_ultimates, ''),
    ('person-owners-valid', 'ERROR',
     lambda f: f.update(relationship_owners=[
         {'rank': 'first', 'owner': 'deadbeef0002', 'level': 'confirmed', 'source': 'srcm'}]), ''),
    ('person-active-has-anchor', 'WARN',
     lambda f: (f.update(status='active'), f.update(affiliations=[], facts=[])), ''),
    ('person-alias-collision', 'WARN', lambda f: f.update(aliases=['Bobby']), ''),
    ('person-merged-into-resolves', 'ERROR', lambda f: f.update(merged_into='deadbeef0002'), ''),
)


def run_pack_negative_controls() -> list:
    """[(check, grade, findings)] for each of the pack's 17 cases."""
    out = []
    for check, grade, mutate, extra in PACK_NEGATIVE_CONTROLS:
        fm = copy.deepcopy(pack_good())
        mutate(fm)
        out.append((check, grade, pack_verify(fm, extra)))
    return out


class PackControls(unittest.TestCase):
    """The pack's own proof, unchanged: one positive control, 17 negative controls covering all
    14 checks, and two clean mutations that must not fire."""

    def test_positive_control_is_clean(self):
        self.assertEqual(pack_verify(pack_good()), [])

    def test_seventeen_negative_controls_each_fire_their_check_at_their_grade(self):
        results = run_pack_negative_controls()
        self.assertEqual(len(results), 17)
        for check, grade, found in results:
            with self.subTest(check=check, grade=grade):
                self.assertTrue([f for f in found if f[1] == check and f[0] == grade], found)
        self.assertEqual(len({c for c, _g, _f in results}), 14)
        self.assertEqual({c for c, _g, _f in results}, set(_person_checks().CHECK_IDS))

    def test_declared_collision_does_not_warn(self):
        fm = copy.deepcopy(pack_good())
        fm['aliases'] = ['Bobby']
        fm['not_to_be_confused_with'] = ['Bob Sample']
        self.assertEqual([f for f in pack_verify(fm) if f[1] == 'person-alias-collision'], [])

    def test_work_address_is_allowed_only_as_the_identity_key(self):
        fm = copy.deepcopy(pack_good())
        fm['identifiers'] = {'email_work': 'ada@acme.example'}
        self.assertEqual([f for f in pack_verify(fm) if f[1] == 'person-no-personal-contact'], [])


# ---- shared fixtures for the amendment criteria --------------------------------------------------
SOURCED = {'source': 'src1', 'issuer': 'Acme CRM', 'as_of': '2026-10-03'}


def record(**changes) -> dict:
    """The pack's positive control, as a 1.0 record would carry it."""
    fm = copy.deepcopy(pack_good())
    fm['identifier_sources'] = {}
    fm.update(changes)
    return fm


def findings_for(fm: dict, body: str = '', fm_text: str = '', ctx=None) -> list:
    return _person_checks().check_record(fm, body, ctx or pack_ctx(), frontmatter_text=fm_text)


def of_check(found: list, check: str, grade: str | None = None) -> list:
    return [f for f in found if f[1] == check and (grade is None or f[0] == grade)]


CONTACT = 'person-no-personal-contact'
IDENTIFIERS = 'person-identifiers-valid'
LEVELS = 'person-levels-valid'


class PrivacyIsStructural(unittest.TestCase):
    """AC3, amendment A: a defined scan surface, typed fields exempt by field at their
    declared paths, phones recognised before anything is stripped, two tiers."""

    def assert_phone_errors(self, *numbers):
        for number in numbers:
            with self.subTest(number=number):
                fm = record()
                fm['facts'].append({'text': f'Reached on {number} after the board meeting.',
                                    'level': 'unverified', 'source': 'src1'})
                self.assertTrue(of_check(findings_for(fm), CONTACT, 'ERROR'), number)

    def test_us_phone_formats_are_errors(self):
        self.assert_phone_errors('+1 202-555-0123', '(202) 555-0123', '202-555-0123', '1-800-555-0199')

    def test_uk_phone_formats_are_errors(self):
        self.assert_phone_errors('+44 7700 900123', '07700 900123', '020 7946 0958', '+44 (0)20 7946 0958')

    def test_de_phone_formats_are_errors(self):
        self.assert_phone_errors('+49 30 12345678', '030 1234 5678', '089/12345678', '0171 1234567')

    def test_in_phone_formats_are_errors(self):
        self.assert_phone_errors('+91 98765 43210', '98765 43210', '011-2345-6789')

    def test_jp_phone_formats_are_errors(self):
        self.assert_phone_errors('+81 3-1234-5678', '03-1234-5678', '090-1234-5678')

    def test_a_phone_shaped_value_is_never_stripped_as_a_version(self):
        self.assert_phone_errors('202.555.0123')

    def test_a_mobile_under_a_free_identifiers_key_is_an_error(self):
        fm = record(identifiers={'mobile': '+44 7700 900123'}, identifier_sources={'mobile': dict(SOURCED)})
        found = of_check(findings_for(fm), CONTACT, 'ERROR')
        self.assertEqual(len(found), 1, found)
        self.assertIn('identifiers.mobile', found[0][2])

    def test_a_phone_and_a_personal_email_in_identifier_sources_issuer_are_two_errors(self):
        fm = record(identifiers={'crm': 'C-4471'}, identifier_sources={'crm': dict(
            SOURCED, issuer='Acme CRM; owner +44 7700 900123, ada@home.example')})
        found = of_check(findings_for(fm), CONTACT, 'ERROR')
        self.assertEqual(len(found), 2, found)
        self.assertTrue(all('identifier_sources.crm.issuer' in f[2] for f in found), found)
        self.assertEqual(sorted(f[2].split(' ')[0] for f in found), ['email', 'phone'])

    def test_a_work_email_under_any_other_key_is_an_error(self):
        fm = record(identifiers={'crm_email': 'ada@acme.example'}, identifier_sources={'crm_email': dict(SOURCED)})
        found = of_check(findings_for(fm), CONTACT, 'ERROR')
        self.assertEqual(len(found), 1, found)
        self.assertIn('identifiers.crm_email', found[0][2])

    def test_the_work_email_is_allowed_as_identifiers_email_work_and_nowhere_else(self):
        fm = record(identifiers={'email_work': 'ada@acme.example'},
                    identifier_sources={'email_work': dict(SOURCED)})
        self.assertEqual(of_check(findings_for(fm), CONTACT), [])
        self.assertTrue(of_check(findings_for(fm, body='Writes from ada@acme.example.'), CONTACT, 'ERROR'))

    def test_digits_in_a_typed_field_are_a_uid_and_in_a_fact_a_warn(self):
        typed = record(refs=['12345678'], principal_uid='12345678', member_of=['12345678'])
        typed['facts'][0]['source'] = '12345678'
        typed['facts'][0]['as_of'] = '12345678'
        self.assertEqual(of_check(findings_for(typed), CONTACT), [], 'a uid in a typed field was scanned')
        fact = record()
        fact['facts'].append({'text': 'Company registry number 12345678.', 'level': 'sourced', 'source': 'src1'})
        found = of_check(findings_for(fact), CONTACT)
        self.assertEqual([f[0] for f in found], ['WARN'], found)
        self.assertIn('remove it if it is a contact detail', found[0][2])

    def test_a_same_named_key_elsewhere_is_scanned(self):
        for where, fm in (
            ('top-level source', record(source='12345678')),
            ('identifier_sources as_of', record(identifiers={'crm': 'C-1'},
                                                identifier_sources={'crm': dict(SOURCED, as_of='12345678')})),
            ('uid inside an item', record(facts=[{'text': 'x', 'level': 'unverified', 'source': 'src1',
                                                  'uid': '12345678'}])),
        ):
            with self.subTest(where=where):
                self.assertEqual([f[0] for f in of_check(findings_for(fm), CONTACT)], ['WARN'])

    def test_dates_timestamps_versions_and_year_ranges_never_fire(self):
        for text in ('Joined on 2026-10-03.', 'Seen at 2026-10-03T21:31:52Z.', 'Uses release 1.102.0.',
                     'Partner 2019-2024.', 'see f015e652f0dc', 'v4.10 and 2.5'):
            with self.subTest(text=text):
                fm = record()
                fm['facts'].append({'text': text, 'level': 'unverified', 'source': 'src1'})
                self.assertEqual(of_check(findings_for(fm, body=text), CONTACT), [])

    def test_ambiguous_digit_runs_are_warned_never_refused(self):
        for text in ('EIN 12-3456789', 'ZIP 02139-4307', 'paid 1234567.89', 'ref 0123456789'):
            with self.subTest(text=text):
                fm = record()
                fm['facts'].append({'text': text, 'level': 'unverified', 'source': 'src1'})
                self.assertEqual([f[0] for f in of_check(findings_for(fm), CONTACT)], ['WARN'])

    def test_the_body_and_frontmatter_comments_are_scanned(self):
        self.assertTrue(of_check(findings_for(record(), body='Mobile +44 7700 900123'), CONTACT, 'ERROR'))
        comment = "uid: 'deadbeef0001'\nfacts: []   # ask Bob: +49 30 12345678\n"
        self.assertTrue(of_check(findings_for(record(), fm_text=comment), CONTACT, 'ERROR'))

    def test_findings_never_repeat_the_contact_detail(self):
        found = of_check(findings_for(record(), body='Call +44 7700 900123 or ada@home.example'), CONTACT)
        self.assertEqual(len(found), 2)
        for _g, _c, message in found:
            self.assertNotIn('7700 900123', message)
            self.assertNotIn('ada@home.example', message)

    #: (the text, the digits the number holds). The bound is on what a finding REVEALS, per shape (A209's mutation
    #: B1-M2 at bf7980c77 printed the last six digits, nine of a US number's ten, and every test still passed,
    #: because "never repeated whole" holds for nine of ten digits too).
    PHONE_TEXTS = (('Call 415-555-0123 today', 10), ('Call (415) 555-0123 today', 10),
                   ('Call +1 415 555 0123 today', 11), ('Call +44 7700 900123 today', 12),
                   ('Call 415.555.0123 today', 10))

    def revealed_digits(self, message: str) -> int:
        """The digits in the masked token a finding prints: the text between 'phone number ' and ' (', or inside
        the parentheses of 'a run of N digits (...)'."""
        import re as _re
        token = _re.search(r'phone number (.+?) \(|digits \((.+?)\) at', message)
        self.assertTrue(token, message)
        return sum(ch.isdigit() for ch in (token.group(1) or token.group(2)))

    def test_a_phone_finding_never_reveals_enough_digits_to_dial(self):
        """At most five digits are shown, and for a number of ten or more at least five stay hidden."""
        for text, total in self.PHONE_TEXTS:
            with self.subTest(text=text):
                found = of_check(findings_for(record(), body=text), CONTACT, 'ERROR')
                self.assertEqual(len(found), 1, found)
                shown = self.revealed_digits(found[0][2])
                self.assertLessEqual(shown, 5, found[0][2])
                self.assertGreaterEqual(total - shown, 5, found[0][2])

    def test_a_bare_digit_run_warning_reveals_no_more_than_a_phone_finding(self):
        for text in ('ref 4155550123', 'ref 41555501234'):
            with self.subTest(text=text):
                found = of_check(findings_for(record(), body=text), CONTACT, 'WARN')
                self.assertEqual(len(found), 1, found)
                self.assertLessEqual(self.revealed_digits(found[0][2]), 5, found[0][2])


class IdentifiersSourced(unittest.TestCase):
    """AC4, amendment B: any identifier, each with its source; the 0.1 keys warn until the
    named ratchet; the same identifier on two records warns, naming both."""

    def test_a_sourced_new_key_is_clean(self):
        fm = record(identifiers={'crm_id': 'C-4471'}, identifier_sources={'crm_id': dict(SOURCED)})
        self.assertEqual(of_check(findings_for(fm), IDENTIFIERS), [])

    def test_an_unsourced_new_key_is_an_error(self):
        fm = record(identifiers={'crm_id': 'C-4471'})
        found = of_check(findings_for(fm), IDENTIFIERS, 'ERROR')
        self.assertEqual(len(found), 1, found)
        self.assertIn('identifiers.crm_id', found[0][2])

    def test_a_partly_sourced_new_key_is_an_error(self):
        for missing in ('source', 'issuer', 'as_of'):
            with self.subTest(missing=missing):
                sibling = {k: v for k, v in SOURCED.items() if k != missing}
                fm = record(identifiers={'crm_id': 'C-4471'}, identifier_sources={'crm_id': sibling})
                self.assertEqual(len(of_check(findings_for(fm), IDENTIFIERS, 'ERROR')), 1)

    def test_an_unsourced_zero_one_key_is_a_warn_naming_the_ratchet(self):
        for ids in ({'email_work': 'ada@acme.example'},
                    {'m365_person_id': '8c8786c3-2eca-552b-9166-ad3d69638a41'}):
            with self.subTest(ids=ids):
                found = of_check(findings_for(record(identifiers=ids)), IDENTIFIERS)
                self.assertEqual([f[0] for f in found], ['WARN'], found)
                self.assertIn('ERROR at the version after the backfill', found[0][2])

    def test_the_same_identifier_on_two_records_is_a_warn_naming_both(self):
        pc = _person_checks()
        ada = record(identifiers={'crm_id': 'C-4471'}, identifier_sources={'crm_id': dict(SOURCED)})
        bob = dict(PACK_OTHER, identifiers={'crm_id': 'c-4471 '})
        ctx = pc.Ctx({'deadbeef0001': ada, 'deadbeef0002': bob}, resolve=lambda u: 'x', source_fm=lambda u: {})
        found = of_check(findings_for(ada, ctx=ctx), IDENTIFIERS)
        self.assertEqual([f[0] for f in found], ['WARN'], found)
        self.assertIn('deadbeef0001', found[0][2])
        self.assertIn('deadbeef0002', found[0][2])

    def test_identifier_maps_must_be_maps(self):
        self.assertTrue(of_check(findings_for(record(identifiers=['C-4471'])), IDENTIFIERS, 'ERROR'))
        self.assertTrue(of_check(findings_for(record(identifier_sources=['src1'])), IDENTIFIERS, 'ERROR'))

    def test_the_zero_one_formats_still_hold(self):
        bad = record(identifiers={'m365_person_id': 'not-a-guid', 'email_work': 'not-an-address'},
                     identifier_sources={'m365_person_id': dict(SOURCED), 'email_work': dict(SOURCED)})
        self.assertEqual(len(of_check(findings_for(bad), IDENTIFIERS, 'ERROR')), 2)

    def test_a_guid_with_a_trailing_newline_is_not_a_guid(self):
        """T106 review: the pack's `^...$` with match() let a trailing newline through (`$` matches before
        it), while the email pattern beside it uses fullmatch."""
        fm = record(identifiers={'m365_person_id': '8c8786c3-2eca-552b-9166-ad3d69638a41\n'},
                    identifier_sources={'m365_person_id': dict(SOURCED)})
        self.assertTrue([f for f in of_check(findings_for(fm), IDENTIFIERS, 'ERROR') if 'not a GUID' in f[2]])
        clean = record(identifiers={'m365_person_id': '8c8786c3-2eca-552b-9166-ad3d69638a41'},
                       identifier_sources={'m365_person_id': dict(SOURCED)})
        self.assertEqual(of_check(findings_for(clean), IDENTIFIERS), [])


class FlagsOptional(unittest.TestCase):
    """AC5, amendment C: optional Truth Levels flags on fact, affiliation and owner items."""

    def items_with(self, flags) -> dict:
        fm = record()
        owner = {'rank': 'second', 'owner': 'deadbeef0002', 'level': 'sourced', 'source': 'src1',
                 'declared_by': 'principal', 'declared_on': '2026-10-03'}
        fm['relationship_owners'] = [owner]
        for item in fm['facts'] + fm['affiliations'] + fm['relationship_owners']:
            if flags is not _ABSENT:
                item['flags'] = flags
        return fm

    def test_absent_flags_are_valid(self):
        self.assertEqual(of_check(findings_for(self.items_with(_ABSENT)), LEVELS), [])

    def test_each_valid_flag_on_each_item_kind_is_valid(self):
        for flags in (['contested'], ['superseded'], ['retracted'], ['contested', 'retracted'], [], None):
            with self.subTest(flags=flags):
                self.assertEqual(of_check(findings_for(self.items_with(flags)), LEVELS), [])

    def test_an_invalid_flag_is_an_error_on_each_item_kind(self):
        for flags in (['disputed'], ['contested', 'maybe'], 'contested', {'contested': True}):
            with self.subTest(flags=flags):
                found = of_check(findings_for(self.items_with(flags)), LEVELS, 'ERROR')
                self.assertEqual(sorted(f[2].split(' ')[0] for f in found),
                                 ['affiliations', 'facts', 'relationship_owners'], found)


_ABSENT = object()


class MalformedValuesAreFindings(unittest.TestCase):
    """A list or map where a scalar belongs is an ERROR from the check that owns the field,
    never a TypeError that takes down the whole family (and with it validate's section and
    check-one's row)."""

    def test_unhashable_enum_values_are_errors_not_crashes(self):
        cases = (
            ('person-status-enum', lambda f: f.update(status=['active'])),
            ('person-state-matches-status', lambda f: f.update(state={'active': True})),
            (LEVELS, lambda f: f['facts'][0].update(level=['sourced'])),
            (LEVELS, lambda f: f['facts'][0].update(flags=[{'contested': True}])),
            ('person-owners-valid', lambda f: f.update(relationship_owners=[
                {'rank': ['ultimate'], 'owner': 'deadbeef0002', 'level': 'sourced', 'source': 'src1'}])),
        )
        for check, mutate in cases:
            with self.subTest(check=check):
                fm = record()
                mutate(fm)
                self.assertTrue(of_check(findings_for(fm), check, 'ERROR'))

    def test_no_field_malformed_in_any_position_crashes_the_family(self):
        """T106 review. Every field of the record, each given a shape that does not belong (an int, a bool,
        a float, a string, nested lists and maps, a list holding None), once on the record under check and
        once on a neighbour: a finding or nothing, never an exception. `aliases` and
        `not_to_be_confused_with` crashed both ways, and a neighbour's bad value stopped the check of every
        clean record (the validator then printed one FAIL naming no record)."""
        fields = sorted(set(record()) | {'aliases', 'not_to_be_confused_with', 'identifiers', 'identifier_sources',
                                         'relationship_owners', 'facts', 'affiliations', 'merged_into', 'flags'})
        shapes = (5, True, 3.5, 'text', ['a', ['b']], {'k': ['v']}, [None], [{}], [5])
        crashed = []
        for field in fields:
            for shape in shapes:
                for position in ('own', 'neighbour'):
                    fm = record()
                    fm[field] = copy.deepcopy(shape)
                    ctx = pack_ctx()
                    try:
                        if position == 'own':
                            findings_for(fm, ctx=ctx)
                        else:
                            ctx.people['deadbeef9999'] = fm
                            findings_for(record(), ctx=ctx)
                    except Exception as exc:  # noqa: BLE001 -- exactly what this test is about
                        crashed.append(f'{field}={shape!r} on the {position} record: {type(exc).__name__}')
        self.assertEqual([], crashed)

    def test_a_non_list_name_field_is_a_warn_from_the_alias_check(self):
        for field in ('aliases', 'not_to_be_confused_with'):
            for shape in (5, 'Ada', {'a': 1}):
                with self.subTest(field=field, shape=shape):
                    fm = record()
                    fm[field] = shape
                    try:
                        found = of_check(findings_for(fm), 'person-alias-collision', 'WARN')
                    except Exception as exc:  # noqa: BLE001
                        self.fail(f'{field}={shape!r} crashed the check: {type(exc).__name__}: {exc}')
                    self.assertTrue([f for f in found if f'{field} must be a list' in f[2]], found)


class ContactKeysAreScannedAndMasked(unittest.TestCase):
    """T106 review. A mapping key is text: a contact detail used as one is found at the top level of the
    frontmatter as well as nested (the top-level key was never scanned), and the finding's PATH never prints
    it whole (the message masked what matched while a path built from the raw key put the same detail back)."""

    DETAILS = (('ada.private@example.com', 'ada.private@example.com'), ('+44 7700 900123', '7700 900123'))

    def test_a_top_level_key_that_is_a_contact_detail_is_found_and_not_printed_whole(self):
        for key, raw in self.DETAILS:
            with self.subTest(key=key):
                fm = record()
                fm[key] = 'x'
                found = of_check(findings_for(fm), CONTACT, 'ERROR')
                self.assertEqual(1, len(found), found)
                self.assertNotIn(raw, found[0][2])

    def test_a_nested_key_that_is_a_contact_detail_is_found_and_not_printed_whole(self):
        for key, raw in self.DETAILS:
            with self.subTest(key=key):
                fm = record()
                fm['notes'] = {key: {'text': 'x'}}
                fm['facts'].append({'text': 'y', 'level': 'unverified', 'source': 'src1', key: 'z'})
                found = of_check(findings_for(fm), CONTACT, 'ERROR')
                self.assertEqual(2, len(found), found)
                for _grade, _check, message in found:
                    self.assertNotIn(raw, message)


class PhoneScanIsLinear(unittest.TestCase):
    """T106 review. The international shape let one run of digits split in thousands of ways: '+' and 36
    digits then a letter took 0.95 s and 48 digits 8.1 s (measured on the original), growing roughly as the
    7th power of the run. A record body holding such a
    string (a pasted token or id) stopped the validator. Each probe runs in a child with a time limit, so a
    regression is a failure here and not a hung suite."""

    LIMIT = 5

    def finishes(self, text: str) -> bool:
        code = ("import sys; sys.path.insert(0, %r); from lib import personal_contact as p; "
                "p.scan_text(%r, 'body')" % (str(TOOLS), text))
        try:
            subprocess.run([sys.executable, '-B', '-c', code], timeout=self.LIMIT, check=True, capture_output=True)
        except subprocess.TimeoutExpired:
            return False
        return True

    def test_a_long_digit_run_after_a_plus_does_not_stall_the_scan(self):
        for text in ('+' + '1' * 60 + 'x', 'token+' + '7' * 70 + 'Z'):
            with self.subTest(text=text[:20] + '...'):
                self.assertTrue(self.finishes(text), f'still scanning after {self.LIMIT} s')

    def test_real_international_numbers_still_match(self):
        for number in ('+447700900123', '+44.7700.900123', '+1(202)5550123', '+49 (0)30 12345678',
                       '+44 7700 900123', '+1 (202) 555-0123', '+1 (202) 555-0123'):
            with self.subTest(number=number):
                fm = record()
                fm['facts'].append({'text': f'Reached on {number} today.', 'level': 'unverified', 'source': 'src1'})
                found = of_check(findings_for(fm), CONTACT, 'ERROR')
                self.assertEqual(1, len(found), found)
                self.assertIn('phone number', found[0][2])
        short = record()
        short['facts'].append({'text': 'Ticket +1234567 closed.', 'level': 'unverified', 'source': 'src1'})
        self.assertEqual([], of_check(findings_for(short), CONTACT, 'ERROR'))


def pilot_records() -> dict:
    return json.loads(PILOT_FIXTURE.read_text(encoding='utf-8'))['records']


class PilotShapeStaysValid(unittest.TestCase):
    """AC6: the pack's 15 synthetic converted persons, each with an unsourced 0.1 key, pass
    every ERROR check under 1.0, through the real entry over a real index."""

    @classmethod
    def setUpClass(cls):
        cls.studio = ScratchStudio(prefix='person-pilot-')
        for name, text in pilot_records().items():
            cls.studio.write_record(name, text)
        cls.studio.rebuild_index()
        cls.findings, cls.n, cls.defects = _person_checks().run_all_person_checks(cls.studio.root)

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def test_the_fixture_is_the_pilot_shape(self):
        records = pilot_records()
        self.assertEqual(len(records), 15)
        pc = _person_checks()
        for name, text in records.items():
            with self.subTest(record=name):
                fm, _t, _b = pc.split(text)
                self.assertEqual(fm['type'], 'person')
                self.assertEqual(fm['capsule_version'], '0.1')
                self.assertTrue(set(fm.get('identifiers') or {}) & {'m365_person_id', 'email_work'})
                self.assertNotIn('identifier_sources', fm)

    def test_all_fifteen_are_checked(self):
        self.assertEqual(self.n, 15, self.findings)

    def test_every_one_passes_every_error_check(self):
        for name in pilot_records():
            uid = name.removesuffix('.md')
            with self.subTest(uid=uid):
                errors = [f for f in self.findings if f.startswith('[ERROR]') and f' {uid} ' in f]
                self.assertEqual(errors, [])
        self.assertEqual(self.defects, 0)

    def test_the_ratchet_is_visible_as_a_warn_on_every_one(self):
        for name in pilot_records():
            uid = name.removesuffix('.md')
            with self.subTest(uid=uid):
                self.assertTrue([f for f in self.findings
                                 if f.startswith(f'[WARN] {uid} (person): {IDENTIFIERS}: ')], self.findings)


def person_record(uid: str, name: str, *, principal: str | None = None, who: str = '') -> str:
    """A complete 1.0 person record, as mint writes it once its two sections are filled."""
    return (f"---\nuid: '{uid}'\ntype: person\ntitle: \"{name}\"\nname: \"{name}\"\nstatus: proposed\n"
            f"state: active\nprincipal: '{principal or uid}'\naliases: []\nnot_to_be_confused_with: []\n"
            "identifiers: {}\nidentifier_sources: {}\naffiliations: []\nfacts: []\nrelationship_owners: []\n"
            "extraction_scope: argo-private\ncreated: '2026-10-04'\ncreated_by: fixture\n"
            "created_by_activation_uid: null\nmodified: '2026-10-04'\nmodified_by: fixture\n"
            "schema_version: 2\ncapsule_version: '1.0'\ngoverned_by: 8dd772a0\n---\n\n"
            f"# {name}\n\n## Who\n{who or 'A fixture person.'}\n\n## Sources\nNone yet; the record holds no facts.\n")


class ChecksHaveCallers(unittest.TestCase):
    """AC2: one entry in the check-family shape, called by tropo-validate's "person records"
    section (plain and customer mode) and by tropo-check-one's DISPATCHER row; the pack's
    controls pass against it."""

    PLANTED = 'beef0000e44a'   # principal is not itself (check 5) and a UK mobile in its body (check 10)
    CLEAN = 'beef0000c1ea'

    @classmethod
    def setUpClass(cls):
        cls.studio = ScratchStudio(prefix='person-callers-')
        cls.studio.write_record(f'{cls.PLANTED}.md', person_record(
            cls.PLANTED, 'Planted Error', principal='beef0000ffff', who='Reached on 07700 900123 last spring.'))
        cls.studio.write_record(f'{cls.CLEAN}.md', person_record(cls.CLEAN, 'Clean Example'))
        cls.studio.rebuild_index()
        root = str(cls.studio.root)
        cls.check_one = cls.studio.run('vault/tools/tropo-check-one.py', cls.PLANTED, '--vault-path', root)
        cls.check_one_clean = cls.studio.run('vault/tools/tropo-check-one.py', cls.CLEAN, '--vault-path', root)
        cls.validate = cls.studio.run('vault/tools/tropo-validate.py', '--vault-path', root, '--no-emit')
        cls.validate_customer = cls.studio.run('vault/tools/tropo-validate.py', '--vault-path', root,
                                               '--no-emit', '--customer')

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def expected(self):
        return (f'[ERROR] {self.PLANTED} (person): person-principal-is-self',
                f'[ERROR] {self.PLANTED} (person): person-no-personal-contact')

    def test_the_entry_has_the_family_shape(self):
        result = _person_checks().run_all_person_checks(self.studio.root)
        self.assertIsInstance(result, tuple)
        findings, n, defects = result
        self.assertEqual(n, 2)
        self.assertTrue(findings)
        ids = _person_checks().CHECK_IDS
        for line in findings:
            with self.subTest(line=line):
                self.assertRegex(line, r'^\[(ERROR|WARN)\] beef0000(e44a|c1ea) \(person\): ')
                self.assertIn(line.split(': ')[1], ids)
        self.assertEqual(defects, sum(1 for line in findings if line.startswith('[ERROR]')))
        self.assertEqual(defects, 2)
        only, n_only, _d = _person_checks().run_all_person_checks(self.studio.root, only={self.CLEAN})
        self.assertEqual((only, n_only), ([], 1))

    def test_the_pack_controls_pass_against_the_entry(self):
        self.assertEqual(pack_verify(pack_good()), [])
        results = run_pack_negative_controls()
        self.assertEqual(len(results), 17)
        for check, grade, found in results:
            self.assertTrue([f for f in found if f[1] == check and f[0] == grade], (check, found))
        fm = copy.deepcopy(pack_good())
        fm['aliases'], fm['not_to_be_confused_with'] = ['Bobby'], ['Bob Sample']
        self.assertFalse([f for f in pack_verify(fm) if f[1] == 'person-alias-collision'])
        fm = copy.deepcopy(pack_good())
        fm['identifiers'] = {'email_work': 'ada@acme.example'}
        self.assertFalse([f for f in pack_verify(fm) if f[1] == CONTACT])

    def test_check_one_reports_the_planted_error(self):
        out = self.check_one.stdout + self.check_one.stderr
        for line in self.expected():
            self.assertIn(line, out)
        self.assertEqual(self.check_one.returncode, 1, out)

    def test_check_one_passes_the_clean_record(self):
        out = self.check_one_clean.stdout + self.check_one_clean.stderr
        self.assertEqual(self.check_one_clean.returncode, 0, out)

    def section(self, proc) -> str:
        out = proc.stdout
        start = out.find('\n--- person records')
        self.assertNotEqual(start, -1, 'tropo-validate printed no person records section')
        end = out.find('\n--- ', start + 1)
        return out[start:end if end != -1 else None]

    def test_validate_reports_the_planted_error(self):
        section = self.section(self.validate)
        self.assertIn('[FAIL] 2 person record(s) checked; 2 ERROR', section)
        for line in self.expected():
            self.assertIn(line, section)

    def test_validate_reports_it_in_customer_mode_too(self):
        section = self.section(self.validate_customer)
        self.assertIn('[FAIL] 2 person record(s) checked; 2 ERROR', section)
        for line in self.expected():
            self.assertIn(line, section)


# ---- the loader reads the file, not the index (Argus A210, rulings R1 to R4) -----------------------
# Metis G151 reproduced, through the B2 entries, an index row standing in for its file; the person
# loader has the same shape. Each class below builds one scratch Studio with a REAL index, then
# changes a file under it and leaves the row in place: the stale state a deleted or retyped file
# leaves until the next rebuild.
ADA, BEN, GONE = 'beef0000a0a1', 'beef0000b0b1', 'beef0000d0d1'
MERGED, SURVIVOR, ECHO = 'beef0000c0c1', 'beef0000c0c2', 'beef0000e0e1'
SRC, OLD_SRC = 'beef00005c11', 'beef00005c12'
ARCHIVED = {'status': 'archived', 'state': 'archived'}
#: A file that is there, whose frontmatter does not parse: no record can be read from it.
UNPARSEABLE = "---\nuid: [beef\ntype: note\n---\n\nA file whose frontmatter does not parse.\n"


def _record_text(fm: dict, body: str) -> str:
    return '---\n' + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000) + '---\n\n' + body


def loader_person(uid: str, name: str, **changes) -> str:
    """A complete 1.0 person record, as text, with `changes` applied to its frontmatter."""
    fm = {'uid': uid, 'type': 'person', 'title': name, 'name': name, 'status': 'proposed', 'state': 'active',
          'principal': uid, 'aliases': [], 'not_to_be_confused_with': [], 'identifiers': {},
          'identifier_sources': {}, 'affiliations': [], 'facts': [], 'relationship_owners': [],
          'extraction_scope': 'argo-private', 'created': '2026-10-06', 'created_by': 'fixture',
          'created_by_activation_uid': None, 'modified': '2026-10-06', 'modified_by': 'fixture',
          'schema_version': 2, 'capsule_version': '1.0', 'governed_by': '8dd772a0'}
    fm.update(changes)
    return _record_text(fm, f'# {name}\n\n## Who\nA fixture person.\n\n## Sources\nThe records its items cite.\n')


def loader_note(uid: str, title: str, **changes) -> str:
    fm = {'uid': uid, 'type': 'note', 'title': title, 'status': 'active', 'state': 'active',
          'created': '2026-10-06', 'created_by': 'fixture', 'schema_version': 2, 'governed_by': '8dd772a0'}
    fm.update(changes)
    return _record_text(fm, f'# {title}\n\nA fixture source.\n')


def person_loading_records() -> dict:
    """Three current people (Ada, Ben, Gwen), two current-and-archived sources, and three archived
    people: Mo, merged into Sam; Sam, archived himself (a merge target with a readable file); and
    Bobby Echo, whose alias Ada also carries. Ada cites both sources and names Ben her owner."""
    return {
        ADA: loader_person(ADA, 'Ada Example', aliases=['Bobby'],
                           facts=[{'text': 'Chairs the board.', 'level': 'sourced', 'source': SRC},
                                  {'text': 'Founded a firm.', 'level': 'sourced', 'source': OLD_SRC}],
                           relationship_owners=[{'rank': 'ultimate', 'owner': BEN, 'level': 'sourced',
                                                 'source': SRC}]),
        BEN: loader_person(BEN, 'Ben Example'),
        GONE: loader_person(GONE, 'Gwen Gone'),
        MERGED: loader_person(MERGED, 'Mo Merged', merged_into=SURVIVOR, **ARCHIVED),
        SURVIVOR: loader_person(SURVIVOR, 'Sam Survivor', **ARCHIVED),
        ECHO: loader_person(ECHO, 'Bobby Echo', aliases=['Bobby'], **ARCHIVED),
        SRC: loader_note(SRC, 'A board minute'),
        OLD_SRC: loader_note(OLD_SRC, 'An old filing', **ARCHIVED),
    }


class _PersonLoadingStudio:
    """The shared fixture: one scratch Studio per class, its index built by the real rebuild."""

    @classmethod
    def records(cls) -> dict:
        return person_loading_records()

    @classmethod
    def extra_files(cls) -> dict:
        """Studio-relative path -> text, for files that are not vault/files records."""
        return {}

    @classmethod
    def setUpClass(cls):
        cls.studio = ScratchStudio(prefix='person-loading-')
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

    def run_all(self, only=None) -> tuple:
        return _person_checks().run_all_person_checks(self.studio.root, only=only)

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

    def lines(self, findings: list, uid: str, check: str) -> list:
        return [f for f in findings if f' {uid} (person): {check}: ' in f]


class PersonMissingFileIsAFinding(_PersonLoadingStudio, unittest.TestCase):
    """R1. A current-index person row whose file cannot be found is a target: one ERROR saying no
    file was found for the uid, counted in n and in defects, and every other record is still
    checked. The same holds under only=[uid]."""

    def unreadable(self, uid: str) -> str:
        return f'[ERROR] {uid} (person): record unreadable: no file was found for {uid}'

    def test_a_missing_indexed_person_is_one_error_and_the_others_are_still_checked(self):
        before, n_before, defects_before = self.run_all()
        self.assertEqual((n_before, defects_before), (3, 0), before)
        self.assertTrue(self.lines(before, ADA, 'person-alias-collision'), before)
        with self.file_becomes(GONE):
            findings, n, defects = self.run_all()
        gone = [f for f in findings if f' {GONE} ' in f]
        self.assertEqual(len(gone), 1, findings)
        self.assertTrue(gone[0].startswith(self.unreadable(GONE)), gone)
        self.assertEqual(n, n_before, 'the missing record was not counted as a target')
        self.assertEqual(defects, defects_before + 1, findings)
        self.assertEqual([f for f in findings if f' {GONE} ' not in f], before, 'the other records changed')

    def test_the_same_under_only(self):
        with self.file_becomes(GONE):
            findings, n, defects = self.run_all(only={GONE})
        self.assertEqual((n, defects), (1, 1), findings)
        self.assertEqual(len(findings), 1, findings)
        self.assertTrue(findings[0].startswith(self.unreadable(GONE)), findings)


class PersonContextFromTheFile(_PersonLoadingStudio, unittest.TestCase):
    """R2. The people context admits a uid only if its file is found, its frontmatter parses and it
    declares type person; resolve(uid) is true only if the uid's file is found and its frontmatter
    parses. An index row alone resolves nothing."""

    OWNERS, SOURCES = 'person-owners-valid', 'person-sources-resolve'

    def test_an_owner_whose_file_is_now_a_note_is_no_person(self):
        self.assertEqual(self.lines(self.run_all()[0], ADA, self.OWNERS), [])
        with self.file_becomes(BEN, loader_note(BEN, 'Ben, now a note')):
            found = self.lines(self.run_all()[0], ADA, self.OWNERS)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith('[ERROR]'), found)
        self.assertIn(f'owner {BEN} does not resolve to a person', found[0])

    def test_an_owner_whose_file_is_gone_is_no_person(self):
        with self.file_becomes(BEN):
            found = self.lines(self.run_all()[0], ADA, self.OWNERS)
        self.assertEqual(len(found), 1, found)
        self.assertIn(f'owner {BEN} does not resolve to a person', found[0])

    def assert_source_unresolved(self, text):
        self.assertEqual(self.lines(self.run_all()[0], ADA, self.SOURCES), [])
        with self.file_becomes(SRC, text):
            found = self.lines(self.run_all()[0], ADA, self.SOURCES)
        # Ada cites the source twice: a fact and her owner item.
        self.assertEqual(len(found), 2, found)
        for line in found:
            self.assertTrue(line.startswith('[WARN]'), line)
            self.assertIn(f'source {SRC} does not resolve', line)

    def test_a_source_whose_file_is_gone_does_not_resolve(self):
        # The stale-source case: the index row remains and the file does not.
        self.assert_source_unresolved(None)

    def test_a_source_whose_frontmatter_does_not_parse_does_not_resolve(self):
        self.assert_source_unresolved(UNPARSEABLE)


class PersonTypeFromTheFile(_PersonLoadingStudio, unittest.TestCase):
    """R3. A record is a person target only if its parsed frontmatter declares person. A row that
    still says person over a file that now declares another type is not a target of this family and
    gets no finding here: its own family checks it."""

    def test_a_person_row_whose_file_is_now_a_note_is_not_a_target(self):
        _before, n_before, _d = self.run_all()
        with self.file_becomes(BEN, loader_note(BEN, 'Ben, now a note')):
            findings, n, _defects = self.run_all()
            only = self.run_all(only={BEN})
        self.assertEqual([f for f in findings if f' {BEN} (person)' in f], [], findings)
        self.assertEqual(n, n_before - 1, findings)
        self.assertEqual(only, ([], 0, 0))


class PersonArchiveStaysContext(_PersonLoadingStudio, unittest.TestCase):
    """R4. The current-and-archive union is still the context: an archived person with a readable
    file is a merge target, an archived colliding alias is still seen, and a source that names an
    archived record with a readable file resolves."""

    def test_the_fixture_archives_what_it_says(self):
        def uids(name):
            path = self.studio.root / 'vault' / name
            return {json.loads(line)['uid'] for line in path.read_text(encoding='utf-8').splitlines() if line.strip()}
        archived, current = uids('00-archive-index.jsonl'), uids('00-index.jsonl')
        self.assertLessEqual({MERGED, SURVIVOR, ECHO, OLD_SRC}, archived)
        self.assertEqual({MERGED, SURVIVOR, ECHO, OLD_SRC} & current, set())
        self.assertLessEqual({ADA, BEN, GONE, SRC}, current)

    def test_an_archived_merge_target_with_a_readable_file_resolves(self):
        findings, n, _defects = self.run_all(only={MERGED})
        self.assertEqual(n, 1, findings)
        self.assertEqual(self.lines(findings, MERGED, 'person-merged-into-resolves'), [], findings)

    def test_an_archived_colliding_alias_is_still_seen(self):
        found = self.lines(self.run_all()[0], ADA, 'person-alias-collision')
        self.assertEqual(len(found), 1, found)
        self.assertIn(f'({ECHO})', found[0])

    def test_a_source_that_names_an_archived_record_resolves(self):
        self.assertEqual(self.lines(self.run_all()[0], ADA, 'person-sources-resolve'), [])


# ---- Metis G151's two residuals (Argus A210, rulings R6 and R7) ------------------------------------
def canonical_tool() -> tuple:
    """(uid, Studio-relative path) of a real tool, read by the Studio's canonical reader of Python
    tool frontmatter: Metis G151's witness tool (tropo-memory-fold.py) where this tree has it, else
    the first tool by name. ScratchStudio copies every tool and its rebuild indexes them."""
    from lib.python_tool_frontmatter import tool_frontmatter  # noqa: PLC0415 -- the canonical reader
    tools = sorted((TOOLS).glob('*.py'))
    for path in [p for p in tools if p.name == 'tropo-memory-fold.py'] + tools:
        block = tool_frontmatter(path.read_text(encoding='utf-8'))
        fm = yaml.safe_load(block) if block else None
        if isinstance(fm, dict) and fm.get('type') == 'tool' and fm.get('uid'):
            return str(fm['uid']), f'vault/tools/{path.name}'
    raise AssertionError('no tool in this tree carries frontmatter the canonical reader reads')


CITER = 'beef0000f0f1'


class PersonCanonicalToolRecord(_PersonLoadingStudio, unittest.TestCase):
    """R6. A governed record is readable when its frontmatter parses by the Studio's canonical reader
    for its format: a .py tool through lib/python_tool_frontmatter, Markdown through the split. A real
    tool cited as a source resolves."""

    @classmethod
    def records(cls) -> dict:
        cls.tool_uid, cls.tool_path = canonical_tool()
        return {CITER: loader_person(CITER, 'Cleo Citer', facts=[
            {'text': 'Runs the memory fold.', 'level': 'sourced', 'source': cls.tool_uid}])}

    def test_the_tool_is_indexed_and_the_markdown_split_cannot_read_it(self):
        rows = {json.loads(line)['uid']: json.loads(line) for line in
                (self.studio.root / 'vault' / '00-index.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()}
        self.assertEqual((rows[self.tool_uid]['type'], rows[self.tool_uid]['path']), ('tool', self.tool_path))
        text = (self.studio.root / self.tool_path).read_text(encoding='utf-8')
        self.assertIsNone(_person_checks().split(text)[0], 'the fixture tool no longer needs the canonical reader')

    def test_a_canonical_tool_cited_as_a_source_resolves(self):
        for only in (None, {CITER}):
            with self.subTest(only=only):
                findings, n, _defects = self.run_all(only=only)
                self.assertEqual(n, 1, findings)
                self.assertEqual(self.lines(findings, CITER, 'person-sources-resolve'), [], findings)


class PersonMalformedTypeIsAFinding(_PersonLoadingStudio, unittest.TestCase):
    """R7. Under a person row, a file whose type is missing, null, not a string or empty is still a
    target: one ERROR naming the malformed type, counted in n and defects, in a full scan and under
    only. Only another type's name leaves the family (R3)."""

    def gone_with_type(self, value) -> str:
        fm, _fm_text, body = _person_checks().split(person_loading_records()[GONE])
        if value is _ABSENT:
            fm.pop('type')
        else:
            fm['type'] = value
        return _record_text(fm, body.lstrip('\n'))

    def assert_malformed(self, value, words: str):
        before, n_before, defects_before = self.run_all()
        with self.file_becomes(GONE, self.gone_with_type(value)):
            findings, n, defects = self.run_all()
            only = self.run_all(only={GONE})
        expected = f'[ERROR] {GONE} (person): record malformed: {words}; its index row says person'
        self.assertEqual([f for f in findings if f' {GONE} ' in f], [expected], findings)
        self.assertEqual((n, defects), (n_before, defects_before + 1), findings)
        self.assertEqual([f for f in findings if f' {GONE} ' not in f], before, 'the other records changed')
        self.assertEqual(only, ([expected], 1, 1))

    def test_a_missing_type_is_a_malformed_target(self):
        self.assert_malformed(_ABSENT, 'it declares no type')

    def test_a_null_type_is_a_malformed_target(self):
        self.assert_malformed(None, 'its type is null')

    def test_a_list_type_is_a_malformed_target(self):
        self.assert_malformed([], 'its type is a list ([]), not a type name')

    def test_an_empty_type_is_a_malformed_target(self):
        self.assert_malformed('', 'its type is empty')


# ---- Metis G151's last residual: an mcp-tool's JSON (Argus A210, ruling R8) --------------------------
JSON_TOOL, JSON_CITER = 'beef0000f621', 'beef0000f0f2'


def json_tool_payload(uid: str = JSON_TOOL) -> dict:
    """Metis G151's synthetic mcp-tool (tool capsule d5e1b4a3 v1.8, §2.5): its governed frontmatter is
    the top-level tropo_metadata object (erm-r6r7-evidence/source-format-witness.py)."""
    metadata = dict(uid=uid, name='synthetic_record_source', type='tool', title='Synthetic governed source',
                    status='active', state='active', owner='fixture', domain='A synthetic source record for a parser witness.',
                    spawnable_by=['all-executives'], transport='mcp', implementation_kind='mcp-tool',
                    mcp_server='synthetic', mcp_tool_name='synthetic_record_source',
                    input={'type': 'object', 'properties': {}}, created='2026-10-06', created_by='fixture',
                    schema_version=2, capsule_version='1.8', governed_by='d5e1b4a3', extraction_scope='private')
    return {'tropo_metadata': metadata, 'name': 'synthetic_record_source',
            'description': 'Synthetic parser witness', 'inputSchema': {'type': 'object', 'properties': {}}}


class PersonJsonToolRecord(_PersonLoadingStudio, unittest.TestCase):
    """R8. An mcp-tool's JSON file is read by the reader the indexer uses (lib/json_tool_metadata): a JSON
    tool the real rebuild indexes, cited as a source, resolves."""

    @classmethod
    def extra_files(cls) -> dict:
        return {f'vault/tools/{JSON_TOOL}.json': json.dumps(json_tool_payload(), indent=2) + '\n'}

    @classmethod
    def records(cls) -> dict:
        return {JSON_CITER: loader_person(JSON_CITER, 'Jo Citer', facts=[
            {'text': 'Calls the synthetic tool.', 'level': 'sourced', 'source': JSON_TOOL}])}

    def test_the_json_tool_is_indexed_and_the_markdown_split_cannot_read_it(self):
        rows = {json.loads(line)['uid']: json.loads(line) for line in
                (self.studio.root / 'vault' / '00-index.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()}
        self.assertEqual((rows[JSON_TOOL]['type'], rows[JSON_TOOL]['path']), ('tool', f'vault/tools/{JSON_TOOL}.json'))
        text = (self.studio.root / 'vault' / 'tools' / f'{JSON_TOOL}.json').read_text(encoding='utf-8')
        self.assertIsNone(_person_checks().split(text)[0], 'the fixture no longer needs the JSON reader')

    def test_a_json_tool_cited_as_a_source_resolves(self):
        for only in (None, {JSON_CITER}):
            with self.subTest(only=only):
                findings, n, _defects = self.run_all(only=only)
                self.assertEqual(n, 1, findings)
                self.assertEqual(self.lines(findings, JSON_CITER, 'person-sources-resolve'), [], findings)


#: Each JSON file shape the tool capsule's JSON layout rules on, and whether it is a record. The four values
#: YAML cannot take faithfully (R8b: a ": " inside a value, a leading "*" or "[", a " #") are records like
#: any other: the loaders read the parsed object, never a YAML read of the indexer's serialization.
JSON_SHAPES = {
    'the canonical layout': (json_tool_payload('beef0000f631'), True),
    'a domain with ": "': ({'tropo_metadata': dict(json_tool_payload('beef0000f637')['tropo_metadata'],
                                                   domain='The fold, with the rules held by the machine: the boundary '
                                                          'fixed at begin')}, True),
    'an owner starting with "*"': ({'tropo_metadata': dict(json_tool_payload('beef0000f638')['tropo_metadata'],
                                                           owner='*fixture')}, True),
    'a title starting with "["': ({'tropo_metadata': dict(json_tool_payload('beef0000f639')['tropo_metadata'],
                                                          title='[draft] a synthetic tool')}, True),
    'a title with " #"': ({'tropo_metadata': dict(json_tool_payload('beef0000f63a')['tropo_metadata'],
                                                  title='Fold #2 of the memory')}, True),
    'booleans, nulls and a list': ({'tropo_metadata': {'uid': 'beef0000f632', 'type': 'tool', 'title': 'Flags',
                                                       'deprecated': False, 'owner': None, 'tags': ['a', 'b']}}, True),
    'tropo_metadata is a list': ({'uid': 'beef0000f633', 'type': 'tool',
                                  'tropo_metadata': [{'uid': 'beef0000f633', 'type': 'tool'}]}, False),
    'no tropo_metadata': ({'uid': 'beef0000f634', 'type': 'tool', 'name': 'bare-mcp-tool',
                           'description': 'An MCP tool declaration with no governed frontmatter.'}, False),
    'tropo_metadata is a string': ({'tropo_metadata': 'uid: beef0000f635'}, False),
    'tropo_metadata is empty': ({'tropo_metadata': {}}, False),
    'tropo_metadata holds only nulls': ({'tropo_metadata': {'uid': None, 'type': None, 'title': None}}, False),
    'a top-level array': ([{'tropo_metadata': {'uid': 'beef0000f636', 'type': 'tool'}}], False),
}

INDEXER = "vault/tools/tropo-rebuild-index.py"
#: For the indexer control: the indexer's old inline JSON reader with one hand's change, a tropo_metadata
#: that is not an object falling back to the whole JSON object instead of meaning no record.
INLINE_JSON_READER_DIVERGING = '''def split_json_tropo_metadata(text: str) -> Optional[str]:
    try:
        obj = json.loads(text)
        meta = obj.get('tropo_metadata')
        if not isinstance(meta, dict):
            meta = obj
        lines: list[str] = []
        for k, v in meta.items():
            if isinstance(v, list):
                lines.append(f'{k}:')
                for item in v:
                    lines.append(f'  - {item}')
            elif isinstance(v, bool):
                lines.append(f'{k}: {"true" if v else "false"}')
            elif v is None:
                pass
            else:
                lines.append(f'{k}: {v}')
        return '\\n'.join(lines) if lines else None
    except Exception:
        return None
'''


class JsonToolReadingIsTheIndexers(unittest.TestCase):
    """R8, R8b. The indexer and the person loader read an mcp-tool's JSON file through one parse in
    lib/json_tool_metadata: the indexer's split_json_tropo_metadata is the library's, built on
    parse_tropo_metadata, which the loader takes directly. On every shape, the five hard ones included,
    the indexer admits a file exactly when the loader reads a record from it, with the same uid and type,
    the fields the loaders rely on.

    Where they differ, and why it does not matter here: the indexer's row comes from its own lossy
    serialization, so a title "Fold #2 of the memory" is cut to "Fold" in the row (measured 2026-10-06),
    while the loader reads the whole title from the parsed object. The loaders use no title, so only uid
    and type are compared. The indexer's serialization is its own task (A210's R8b note), not changed in
    this delta."""

    @classmethod
    def setUpClass(cls):
        import importlib.util  # noqa: PLC0415
        spec = importlib.util.spec_from_file_location('indexer_for_a210_r8', str(TOOLS / 'tropo-rebuild-index.py'))
        cls.indexer = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.indexer
        spec.loader.exec_module(cls.indexer)

    def test_the_indexer_reads_json_tools_through_the_shared_library(self):
        from lib import json_tool_metadata  # noqa: PLC0415
        self.assertIs(self.indexer.split_json_tropo_metadata, json_tool_metadata.split_json_tropo_metadata)

    def test_one_parse_and_its_two_representations_agree(self):
        """R8b: parse_tropo_metadata returns the file's own object; the serialization exists exactly when
        the parse does."""
        from lib import json_tool_metadata  # noqa: PLC0415
        for label, (payload, is_record) in JSON_SHAPES.items():
            with self.subTest(shape=label):
                text = json.dumps(payload)
                parsed = json_tool_metadata.parse_tropo_metadata(text)
                self.assertEqual(parsed, payload['tropo_metadata'] if is_record else None)
                self.assertEqual(json_tool_metadata.split_json_tropo_metadata(text) is None, parsed is None)

    def test_the_indexer_and_the_loader_read_each_json_file_alike(self):
        import tempfile  # noqa: PLC0415
        from lib import json_tool_metadata  # noqa: PLC0415
        with tempfile.TemporaryDirectory(prefix='a210-r8-') as tmp:
            for number, (label, (payload, is_record)) in enumerate(JSON_SHAPES.items()):
                with self.subTest(shape=label):
                    path = Path(tmp) / f'shape-{number}.json'
                    path.write_text(json.dumps(payload), encoding='utf-8')
                    text = path.read_text(encoding='utf-8')
                    self.assertEqual(self.indexer.split_json_tropo_metadata(text),
                                     json_tool_metadata.split_json_tropo_metadata(text))
                    row = self.indexer.process_tool_file(path)
                    try:
                        fm = _person_checks()._read(path)[0]
                    except ValueError:
                        fm = None
                    self.assertEqual((row is not None, fm is not None), (is_record, is_record), (row, fm))
                    if is_record:
                        self.assertEqual((fm['uid'], fm['type']), (row['uid'], row['type']))


def _person_rows(registry_bytes: bytes) -> list:
    return [row for row in json.loads(registry_bytes.decode('utf-8'))['types'] if row['type'] == 'person']


class PersonIsMintable(unittest.TestCase):
    """AC1: the generator lists person as human, --list-types names it, and a minted record
    passes every ERROR check with status proposed. Mint runs only the generic tier."""

    @classmethod
    def setUpClass(cls):
        cls.studio = ScratchStudio(prefix='person-mint-', strict=False)
        root = str(cls.studio.root)
        cls.generated = cls.studio.run('vault/tools/tropo-generate-mint-registry.py', '--vault-path', root)
        cls.checked = cls.studio.run('vault/tools/tropo-generate-mint-registry.py', '--vault-path', root, '--check')
        cls.listed = cls.studio.run('vault/tools/tropo-mint-id.py', '--list-types')
        cls.minted = cls.studio.run('vault/tools/tropo-mint-id.py', '--type', 'person', '--author', 'stranger',
                                    '--title', 'Ada Example')

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def test_the_committed_registry_is_current_and_names_person_human(self):
        from lib import template_leg  # noqa: PLC0415
        try:
            expected = template_leg.build_mint_registry_bytes(ROOT)
        except template_leg.TemplateLegError as exc:
            self.fail(f'the registry cannot be generated from this tree: {exc}')
        committed = (ROOT / template_leg.MINT_REGISTRY_REL).read_bytes()
        self.assertEqual(committed, expected, 'vault/capsules/mint-registry.json is stale')
        rows = _person_rows(committed)
        self.assertEqual([(r['mint_mode'], r['capsule_version']) for r in rows], [('human', '1.1')])

    def test_the_generator_regenerates_with_person_human(self):
        self.assertEqual(self.studio.bootstrap.returncode, 0, self.studio.bootstrap.stdout[-800:])
        self.assertEqual(self.generated.returncode, 0, self.generated.stderr)
        self.assertEqual(self.checked.returncode, 0, self.checked.stderr)
        from lib import template_leg  # noqa: PLC0415
        rows = _person_rows((self.studio.root / template_leg.MINT_REGISTRY_REL).read_bytes())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['mint_mode'], 'human')
        self.assertEqual(rows[0]['mint_template'], 'vault/capsules/templates/person.template.md')

    def test_list_types_names_person(self):
        self.assertEqual(self.listed.returncode, 0, self.listed.stderr)
        self.assertIn('person', self.listed.stdout.split())

    def test_a_minted_person_passes_every_error_check_with_status_proposed(self):
        self.assertEqual(self.minted.returncode, 0, self.minted.stdout + self.minted.stderr)
        uid = self.minted.stdout.strip().splitlines()[-1]
        findings, n, defects = _person_checks().run_all_person_checks(self.studio.root, only={uid})
        self.assertEqual(n, 1, findings)
        self.assertEqual([f for f in findings if f.startswith('[ERROR]')], [])
        self.assertEqual(defects, 0)
        path = next(p for p in (self.studio.root / 'vault' / 'files').glob('*.md') if uid in p.name)
        fm, _t, _b = _person_checks().split(path.read_text(encoding='utf-8'))
        self.assertEqual((fm['type'], fm['status'], fm['title'], fm['name'], fm['principal']),
                         ('person', 'proposed', 'Ada Example', 'Ada Example', uid))
        self.assertEqual((fm['identifiers'], fm['identifier_sources'], fm['capsule_version']), ({}, {}, '1.1'))

    def test_mint_runs_only_the_generic_tier(self):
        mint = (ROOT / 'vault' / 'tools' / 'tropo-mint-id.py').read_text(encoding='utf-8')
        self.assertNotIn('person_checks', mint)
        self.assertNotIn('personal_contact', mint)


LATER_ZERO_ONE = """---
uid: 'beef0000a10c'
type: person
title: "Odile Example"
name: "Odile Example"
status: proposed
state: active
principal: 'beef0000a10c'
aliases: []
not_to_be_confused_with: []
identifiers:
  email_work: odile@northfield.example
affiliations: []
facts: []
relationship_owners: []
member_of:
  - "2d5f9b04"
extraction_scope: argo-private
created: '2026-10-04'
created_by: cosmo-c23
created_by_activation_uid: null
modified: '2026-10-04'
modified_by: cosmo-c23
schema_version: 2
capsule_version: '0.1'
governed_by: 8dd772a0
---

# Odile Example

## Who
A fixture: a person minted under capsule 0.1 the day after it was enforced.

## Sources
None yet; the record holds no facts.
"""


class LaterZeroOneRecordPassesCheckOne(unittest.TestCase):
    """AC10: a record stamped 0.1 and created after the source capsule's
    template_enforced_from passes tropo-check-one's CAPSULE-VERSION against the 1.0 capsule,
    through the declaration of f015f273c38c, and is still checked for MISSING-SECTION."""

    UID = 'beef0000a10c'

    @classmethod
    def setUpClass(cls):
        cls.studio = ScratchStudio(prefix='person-later-0-1-')

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def check_one(self, text: str):
        self.studio.write_record(f'{self.UID}.md', text)
        self.studio.rebuild_index()
        proc = self.studio.run('vault/tools/tropo-check-one.py', self.UID, '--vault-path', str(self.studio.root))
        return proc.returncode, proc.stdout + proc.stderr

    def test_the_fixture_is_after_enforcement_and_stamped_0_1(self):
        from lib import template_leg  # noqa: PLC0415
        leg = template_leg.load_verifier_template(self.studio.root, 'person')
        self.assertEqual(leg.capsule_version, '1.1')
        self.assertFalse(leg.grandfathers('2026-10-04', '0.1'))

    def test_a_later_0_1_record_passes_capsule_version_through_check_one(self):
        rc, out = self.check_one(LATER_ZERO_ONE)
        self.assertNotIn('CAPSULE-VERSION', out)
        self.assertNotIn('MISSING-SECTION', out)
        self.assertEqual(rc, 0, out)

    def test_it_is_still_checked_for_missing_section(self):
        cut = LATER_ZERO_ONE.split('## Sources')[0]
        rc, out = self.check_one(cut)
        self.assertIn("MISSING-SECTION — required section 'Sources'", out)
        self.assertNotIn('CAPSULE-VERSION', out)
        self.assertEqual(rc, 1, out)


ENTITY_CAPSULE = ROOT / 'vault' / 'capsules' / 'tropo-entity.capsule.md'
VAULT_ENTITY_CAPSULE = ROOT / 'vault' / 'capsules' / 'tropo-vault-entity.capsule.md'
#: sha256 of both files at the build's base (origin/main c351105ec, 2026-10-04).
ENTITY_BASE_SHA256 = '17994871521e7b9e8b6550ab6ccd8e37b74b769d8c718b9225630bc53dfcbb33'
VAULT_ENTITY_SHA256 = 'bf3d906b23a47db3f90ad6166cd276d9c25363dd4b9869cb7de640eafdf4047e'
#: The whole amendment, as (amended text, base text). Undoing exactly these must give the
#: base bytes back, so no other byte of the entity capsule can have changed.
ENTITY_AMENDMENT = (
    ("version: 1.2\nsupersedes_version: '1.1'\n", "version: 1.1\nsupersedes_version: '1.0'\n"),
    ('modified: "2026-10-04"\nmodified_by: "talos-t105"\n', 'modified: "2026-09-10"\nmodified_by: "argus-a177"\n'),
    ("v1_2_amendment_note: \"v1.1 -> v1.2 under Mike-locked dev-spec f015e652f0dc (ERM B1; capsule-of-capsules "
     "Rule 2), pointer only: where this capsule promised a person subtype capsule, it now names "
     "tropo-person.capsule.md (uid 91c88f58ba2d), adopted at 1.0 as its own type extending entity, as agent "
     "is. No rule, field, enum, state machine or check changed. Prior modification attribution: "
     "{'modified': '2026-09-10', 'modified_by': 'argus-a177'}.\"\n", ""),
    ("vault, [person](tropo-person.capsule.md), department", "vault, person, department"),
    ("- **[person.capsule (91c88f58ba2d)](tropo-person.capsule.md)** — subtype extension: its own type, atomic "
     "and self-signing (Rule 2); adopted at 1.0 under f015e652f0dc (v1.2).\n", ""),
    ("| 1.2 | 2026-10-04 | Pointer only, under Mike-locked dev-spec f015e652f0dc (ERM B1): the person subtype "
     "capsule is named, [tropo-person.capsule.md](tropo-person.capsule.md) (91c88f58ba2d), in the subtype "
     "sentence and Relationship to Other Capsules. See v1_2_amendment_note. | talos-t105 |\n", ""),
)


class NoStalePointer(unittest.TestCase):
    """AC8: the entity capsule names the person capsule where it promised one, moves 1.1 to
    1.2 with an amendment note naming the spec, and changes nothing else; the retired
    vault-entity tombstone is untouched."""

    def text(self) -> str:
        """The entity capsule with the later amendment undone: ERM B2 (f01569bcd334) moves it
        1.2 -> 1.3, pointer only, and its own test pins exactly those bytes. Undoing them first
        keeps this class owning exactly B1's amendment (each later pair must occur once)."""
        text = ENTITY_CAPSULE.read_text(encoding='utf-8')
        from test_company_interaction_checks_f01569bcd334 import ENTITY_AMENDMENT as LATER  # noqa: PLC0415
        for amended, base in LATER:
            self.assertEqual(text.count(amended), 1, f'ERM B2 amendment not found once: {amended[:60]}')
            text = text.replace(amended, base)
        return text

    def test_the_entity_capsule_names_the_person_capsule(self):
        self.assertIn('[person](tropo-person.capsule.md)', self.text())
        self.assertIn('[person.capsule (91c88f58ba2d)](tropo-person.capsule.md)', self.text())
        self.assertTrue((ROOT / 'vault' / 'capsules' / 'tropo-person.capsule.md').is_file())

    def test_no_forthcoming_person_reference_remains(self):
        stale = [line for line in self.text().splitlines()
                 if 'forthcoming' in line.lower() and 'person' in line.lower()]
        self.assertEqual(stale, [])

    def test_version_amendment_note_and_changelog_row(self):
        fm, _t, _b = _person_checks().split(self.text())
        self.assertEqual(str(fm['version']), '1.2')
        self.assertIn('f015e652f0dc', fm['v1_2_amendment_note'])
        self.assertIn('\n| 1.2 | 2026-10-04 |', self.text())

    def test_the_diff_touches_only_the_amendment(self):
        import hashlib  # noqa: PLC0415
        text = self.text()
        for amended, base in ENTITY_AMENDMENT:
            self.assertEqual(text.count(amended), 1, amended[:60])
            text = text.replace(amended, base)
        self.assertEqual(hashlib.sha256(text.encode('utf-8')).hexdigest(), ENTITY_BASE_SHA256)

    def test_the_vault_entity_tombstone_is_byte_identical(self):
        import hashlib  # noqa: PLC0415
        self.assertEqual(hashlib.sha256(VAULT_ENTITY_CAPSULE.read_bytes()).hexdigest(), VAULT_ENTITY_SHA256)


PERSON_CHECKS = "vault/tools/lib/person_checks.py"
PERSONAL_CONTACT = "vault/tools/lib/personal_contact.py"
PERSON_TEMPLATE = "vault/capsules/templates/person.template.md"
PERSON_CAPSULE = "vault/capsules/tropo-person.capsule.md"
ENTITY_CAPSULE_REL = "vault/capsules/tropo-entity.capsule.md"

#: name -> (test class, [(file, anchor, replacement)], what it removes)
CONTROLS = {
    # A209's mutation B1-M2 at bf7980c77 (a phone finding prints six trailing digits, not two) and its twin on the
    # other end (the head shows eight characters): each leaves "never repeated whole" true and must go red on the bound.
    "reveal-six-trailing-digits": (
        "PrivacyIsStructural",
        [(PERSONAL_CONTACT, '    return f"{head}…{digits[-2:]}"', '    return f"{head}…{digits[-6:]}"')],
        "a phone finding prints six trailing digits, nine of a US number's ten",
    ),
    "reveal-eight-head-characters": (
        "PrivacyIsStructural",
        [(PERSONAL_CONTACT, "    head = value.strip()[:3]\n", "    head = value.strip()[:8]\n")],
        "a phone finding prints its first eight characters, six digits of a US number's ten",
    ),
    "north-american-regex": (
        "PrivacyIsStructural",
        [(PERSONAL_CONTACT, "PHONE_SHAPES = _phone_shapes()",
          "PHONE_SHAPES = ((\"US\", re.compile(r'(?<![\\w.])(?:\\+?\\d{1,2}[\\s.\\-]?)?"
          "(?:\\(\\d{3}\\)|\\d{3})[\\s.\\-]\\d{3}[\\s.\\-]\\d{4}(?![\\w])')),)")],
        "restores the pack's single North-American phone pattern; the UK, DE, IN and JP cases must fail",
    ),
    "accept-unsourced-new-key": (
        "IdentifiersSourced",
        [(PERSON_CHECKS,
          "        else:\n            out.append((ERROR, CHECK_IDENTIFIERS_VALID,\n"
          "                        f\"identifiers.{key} has no identifier_sources.{key} with",
          "        elif False:\n            out.append((ERROR, CHECK_IDENTIFIERS_VALID,\n"
          "                        f\"identifiers.{key} has no identifier_sources.{key} with")],
        "lets an unsourced new identifier key through check 9",
    ),
    "ratchet-0-1-keys-now": (
        "PilotShapeStaysValid",
        [(PERSON_CHECKS, "        if key in ZERO_ONE_ID_KEYS:\n", "        if False:\n")],
        "makes a missing identifier_sources sibling an ERROR for the 0.1 keys at 1.0",
    ),
    "template-sha-drift": (
        "PersonIsMintable",
        [(PERSON_TEMPLATE, "# per identifiers key: {source, issuer, as_of}",
          "# per identifiers key: {source, issuer, as-of}")],
        "edits one byte of the template, so its sha no longer matches the capsule's binding",
    ),
    "drop-callers": (
        "ChecksHaveCallers",
        [("vault/tools/tropo-validate.py",
          "        from lib.person_checks import run_all_person_checks\n"
          "        pr_findings, pr_total, pr_errors = run_all_person_checks(vault)\n",
          "        pr_findings, pr_total, pr_errors = [], 0, 0\n"),
         ("vault/tools/tropo-check-one.py",
          '    "person":       ("lib.person_checks",            "run_all_person_checks"),\n', "")],
        "removes tropo-validate's person records call and tropo-check-one's DISPATCHER row",
    ),
    "drop-compatibility-declaration": (
        "LaterZeroOneRecordPassesCheckOne",
        [(PERSON_CAPSULE, "compatible_capsule_versions: ['0.1', '1.0']\n", "")],
        "removes the capsule's 0.1 compatibility declaration",
    ),
    # Argus A210: each puts one half of the old loading back, the partial regression a hand makes, and the
    # class of the ruling it breaks must fail.
    "missing-file-skipped": (
        "PersonMissingFileIsAFinding",
        [(PERSON_CHECKS,
          "        if path is None:\n"
          "            # An indexed person whose file cannot be found is a finding, never a record that\n"
          "            # silently stops existing (A210 R1).\n"
          "            if rows.get(uid, {}).get(\"type\") == TYPE:\n"
          "                unreadable[uid] = _no_file(uid, rows[uid])\n"
          "            continue\n",
          "        if path is None:\n            continue\n")],
        "skips an indexed person whose file cannot be found before it can be reported, as before",
    ),
    "resolve-trusts-index-row": (
        "PersonContextFromTheFile",
        [(PERSON_CHECKS, "              resolve=lambda uid: source_fm(uid) is not None,\n",
          "              resolve=lambda uid: uid in rows or source_fm(uid) is not None,\n")],
        "lets a bare index row prove a source exists again, in front of the file check",
    ),
    "admit-by-index-type": (
        "PersonTypeFromTheFile",
        [(PERSON_CHECKS, '        if fm.get("type") != TYPE:\n',
          '        if fm.get("type") != TYPE and rows.get(uid, {}).get("type") != TYPE:\n')],
        "lets the index row's type admit a record whose file declares another type, as before",
    ),
    "context-current-only": (
        "PersonArchiveStaysContext",
        [(PERSON_CHECKS, "    union = index_surfaces.load_index_records(vault, include_archive=True)\n",
          "    union = index_surfaces.load_index_records(vault)\n")],
        "replaces the current-and-archive union with the current index alone",
    ),
    "tool-read-as-markdown": (
        "PersonCanonicalToolRecord",
        # Re-aimed by R8 at the format table that replaced R6's one-line dispatch; same mutation.
        [(PERSON_CHECKS, '_READERS = {".py": _split_tool, ".json": _split_json_tool}\n',
          '_READERS = {".json": _split_json_tool}\n')],
        "reads a .py tool with the Markdown split again, so a real tool cited as a source does not resolve (R6)",
    ),
    "json-read-as-markdown": (
        "PersonJsonToolRecord",
        [(PERSON_CHECKS, '_READERS = {".py": _split_tool, ".json": _split_json_tool}\n',
          '_READERS = {".py": _split_tool}\n')],
        "reads an mcp-tool's JSON with the Markdown split again, so a JSON tool cited as a source does not resolve (R8)",
    ),
    "json-yaml-round-trip": (
        "JsonToolReadingIsTheIndexers",
        [(PERSON_CHECKS, "    fm = json_tool_metadata.parse_tropo_metadata(text)\n",
          '    fm = yaml.safe_load(json_tool_metadata.split_json_tropo_metadata(text) or "null")\n')],
        "reads a JSON tool through a YAML round trip of the indexer's serialization again, so a value holding "
        "\": \" or starting with \"*\" or \"[\" makes the file unreadable where the indexer admits it (R8b)",
    ),
    "indexer-inline-json-reader": (
        "JsonToolReadingIsTheIndexers",
        [(INDEXER, "from lib.json_tool_metadata import split_json_tropo_metadata  # noqa: E402\n",
          INLINE_JSON_READER_DIVERGING)],
        "puts an inline copy of the JSON reader back in the indexer, diverging in one place (a tropo_metadata that "
        "is not an object reads the whole JSON object), so the indexer admits files the loaders refuse (R8)",
    ),
    "non-string-type-is-another-type": (
        "PersonMalformedTypeIsAFinding",
        [(PERSON_CHECKS, '    if "type" not in fm:\n        return "it declares no type"\n', "    return None\n")],
        "treats every non-string type (missing, null, a list) as another type's name, so it leaves the family (R7)",
    ),
    # T106 review: each puts one reviewed defect back, in the caller's own words, and its class must fail.
    "aliases-unguarded": (
        "MalformedValuesAreFindings",
        [(PERSON_CHECKS, "    return value if isinstance(value, list) else None\n", "    return value\n")],
        "lets a non-list aliases or not_to_be_confused_with reach the alias check's loop: the family crashes",
    ),
    "key-path-unmasked": (
        "ContactKeysAreScannedAndMasked",
        [(PERSONAL_CONTACT, '        return "<" + _mask(text) + ">"\n', "        return str(key)\n")],
        "builds a finding's path from the raw mapping key again: the contact detail is printed whole",
    ),
    "top-level-key-skipped": (
        "ContactKeysAreScannedAndMasked",
        [(PERSONAL_CONTACT, '            yield f"{_path_part(key)} (key)", key_text\n        if key in ITEM_LISTS',
          "            pass\n        if key in ITEM_LISTS")],
        "stops scanning a top-level frontmatter key as text, as before",
    ),
    "international-regex-ambiguous": (
        "PhoneScanIsLinear",
        [(PERSONAL_CONTACT,
          'r"(?<![\\d+])\\+\\d+(?:[ \\t\xa0.\\-/]?\\(\\d{1,4}\\)\\d*|[ \\t\xa0.\\-/]\\d+){0,7}" + tail)),',
          'r"(?<![\\d+])\\+\\d{1,3}(?:[ \\t\xa0.\\-/]?(?:\\(\\d{1,4}\\)|\\d+)){1,7}" + tail)),')],
        "puts back the shape whose optional separator let one run of digits split thousands of ways",
    ),
    "guid-prefix-match": (
        "IdentifiersSourced",
        [(PERSON_CHECKS, 'GUID.fullmatch(str(ids["m365_person_id"]))', 'GUID.match(str(ids["m365_person_id"]))')],
        "puts back match() with an anchored `$`, which lets a trailing newline through",
    ),
    # T108, A209's 0b order: AC5 and AC8 declared no control, so native verify recorded them unverified. Each is the
    # partial regression a real hand makes (one half of a two-part rule goes), not the clean removal of the whole.
    "flags-membership-dropped": (
        "FlagsOptional",
        [(PERSON_CHECKS,
          "        if not isinstance(flags, list) or not all(_one_of(flag, FLAGS) for flag in flags):\n",
          "        if not isinstance(flags, list):\n")],
        "keeps the flags type check but drops the membership check, so a flag outside contested, superseded and "
        "retracted is accepted by check 6",
    ),
    "pointer-reverted-version-kept": (
        "NoStalePointer",
        [(ENTITY_CAPSULE_REL,
          "vault, [person](tropo-person.capsule.md), department",
          "vault, person, department")],
        "reverts only the entity capsule's pointer sentence to its pre-amendment text and leaves the 1.2 version, the "
        "amendment note and the changelog row, the half-applied amendment a later edit leaves behind",
    ),
}


if __name__ == '__main__':
    _code = control_main(sys.argv, CONTROLS, TEST_REL)
    if _code is not None:
        sys.exit(_code)
    unittest.main()
