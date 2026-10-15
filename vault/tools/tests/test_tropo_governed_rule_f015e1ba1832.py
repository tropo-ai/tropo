#!/usr/bin/env python3
"""f015e1ba1832: files the box ships are Tropo's. The rule a fresh box carries, and an
apply path that stays at copy-and-paste speed.

Mike, 2026-10-04, in A206's walk (question 6): "i feel like it should be clear to agents in
other studios which files are tropo governed and make them responsible if they change a file
that will be overwritten. i am not a fan of an elaborate scheme to look at byte comparisons
and file hashes when we do our upgrades, I want copy/paste speed."

The commit-time warning is tested beside tropo-commit's own suite (TheOwnershipWarning in
test_tropo_commit_f015bb19bd47.py), where its mutations live. This file holds the task's
other two verifications.

WHAT TURNS EACH TEST RED:
  TheRuleShipsInAFreshBox -> delete the section from vault/templates/root-docs/CLAUDE.md
        (this file's first run, before the rule existed, was that red); or route the build's
        CLAUDE.md ship entry (ca667939) somewhere other than the box root; or put STUDIO.md
        or the root CLAUDE.md into the upgrade's replace set, which makes the rule's named
        exceptions false.
  TheApplyPathStaysCopySpeed -> add a hashing or byte-comparison step to
        tropo-apply-image.py. The detector's own control plants one in a copy of the source.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
STUDIO = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import yaml  # noqa: E402
from lib.package_state_exclusions import is_studio_state  # noqa: E402

TEMPLATE = STUDIO / 'vault' / 'templates' / 'root-docs' / 'CLAUDE.md'
SHIP_ENTRY = STUDIO / 'vault' / 'files' / 'ca667939.md'
APPLY = TOOLS / 'tropo-apply-image.py'
HEADING = "## Files the Box Ships Are Tropo's"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rule_section(text: str) -> str:
    """The rule's section, from its heading to the next heading; '' when it is absent."""
    if HEADING not in text:
        return ''
    return HEADING + text.split(HEADING, 1)[1].split('\n## ', 1)[0]


#: A hashing or byte-comparison step: what Mike ruled out of the apply path.
HASHING = re.compile(r'\b(?:import\s+hashlib|from\s+hashlib\b|hashlib\.|import\s+filecmp|'
                     r'from\s+filecmp\b|filecmp\.|sha256\(|sha1\(|md5\(|blake2b\(|\.digest\(|'
                     r'\.hexdigest\()')


def hashing_steps(source: str) -> list:
    """Lines of `source` that hash or byte-compare, ignoring comments and docstring prose."""
    found = []
    for number, line in enumerate(source.splitlines(), 1):
        code = line.split('#', 1)[0]
        if HASHING.search(code):
            found.append(f'{number}: {line.strip()}')
    return found


class TheRuleShipsInAFreshBox(unittest.TestCase):

    def test_the_claude_template_states_the_rule(self):
        rule = rule_section(TEMPLATE.read_text(encoding='utf-8'))
        self.assertTrue(rule, f'{TEMPLATE.relative_to(STUDIO)} has no {HEADING!r} section')
        for phrase in ('Tropo-governed', 'the next upgrade overwrites it', 'Studio-owned files',
                       'upstream to Tropo', 'tropo-image-manifest.json', 'tropo-commit'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, rule)

    def test_the_rules_named_exceptions_are_files_an_upgrade_never_replaces(self):
        """The rule names STUDIO.md and 'this file' (the box-root CLAUDE.md) as the Studio's.
        That is true only while apply skips both; if either enters the replace set, the rule
        is false and must change with it."""
        rule = rule_section(TEMPLATE.read_text(encoding='utf-8'))
        self.assertIn('`STUDIO.md`', rule)
        self.assertIn('this file', rule)
        for path in ('STUDIO.md', 'CLAUDE.md'):
            with self.subTest(path=path):
                self.assertTrue(is_studio_state(path),
                                f'{path} is in the upgrade replace set now; the rule says it is not')

    def test_the_build_puts_that_template_at_the_root_of_a_fresh_box(self):
        """The build's own ship entry, run through the build's own manifest walker into an
        empty directory. No full box is built."""
        text = SHIP_ENTRY.read_text(encoding='utf-8')
        entry = yaml.safe_load(text.split('\n---', 1)[0][len('---'):])
        self.assertEqual('argo-os/vault/templates/root-docs/CLAUDE.md', entry['canonical_source'])
        self.assertEqual('CLAUDE.md', entry['output_path'])
        self.assertEqual('active', entry['state'])
        build = _load('tropo_build_release_f015e1ba1832', TOOLS / 'tropo-build-release.py')
        with tempfile.TemporaryDirectory(prefix='f015e1ba1832-box-') as box:
            with mock.patch.object(build, 'DRY_RUN', False), contextlib.redirect_stdout(io.StringIO()):
                emitted = build.build_from_manifest(box, [entry])
            self.assertEqual(1, emitted)
            shipped = Path(box) / 'CLAUDE.md'
            self.assertTrue(shipped.is_file(), 'the ship entry did not emit CLAUDE.md at the box root')
            self.assertTrue(rule_section(shipped.read_text(encoding='utf-8')),
                            'the box-root CLAUDE.md does not carry the rule')


class TheApplyPathStaysCopySpeed(unittest.TestCase):

    def test_the_apply_engine_has_no_hashing_step(self):
        self.assertEqual([], hashing_steps(APPLY.read_text(encoding='utf-8')))

    def test_the_detector_sees_a_planted_hashing_step(self):
        """The control: a detector that cannot fail proves nothing."""
        source = APPLY.read_text(encoding='utf-8')
        for planted in ('import hashlib\n',
                        'same = hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()\n',
                        'import filecmp\nsame = filecmp.cmp(a, b, shallow=False)\n'):
            with self.subTest(planted=planted.strip()):
                self.assertTrue(hashing_steps(source + planted))
        self.assertEqual([], hashing_steps(source + '# a comment may say hashlib.sha256(x)\n'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
