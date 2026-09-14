"""The governed mint's identities reach the existing authorization predicate."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

STUDIO = Path(__file__).resolve().parents[3]
TOOLS = STUDIO / 'vault/tools'
SOURCE = STUDIO / '.tropo/scripts/lib/release_authorization.py'
for directory in (TOOLS, STUDIO / '.tropo/scripts'):
    sys.path.insert(0, str(directory))


def load_auth(source=None):
    module = types.ModuleType('uid_authorization_under_test')
    module.__file__ = str(SOURCE)
    exec(compile(source if source is not None else SOURCE.read_text(), str(SOURCE), 'exec'), module.__dict__)
    return module


def load_minter():
    spec = importlib.util.spec_from_file_location('uid_shape_minter', TOOLS / 'tropo-mint-id.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AuthorizationUIDShape(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='uid-auth-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.files = self.root / 'vault/files'
        self.files.mkdir(parents=True)
        self.auth = load_auth()
        self.auth.VAULT_ROOT = self.root
        self.auth.VAULT_FILES = self.files
        minter = load_minter()
        minter.mint_studio_identity(root=self.root, minted_by='fixture-genesis')
        self.composite = minter.mint(1, kind='file', studio_root=self.root)[0]

    def definition(self, uid, *, slug=False, claimed=None, kind='pipeline'):
        from lib.governed_path import governed_filename
        name = governed_filename(uid, 'fixture step' if slug else None)
        path = self.files / name
        path.write_text('---\nuid: "' + (claimed or uid) + '"\ntype: ' + kind + '\n---\n\n# Fixture\n')
        return path

    def allowed(self, uid, auth=None):
        return (auth or self.auth)._post_mint_event_allowed({'event': 'step_started', 'step': uid})

    def test_minted_composite_and_legacy_work_through_both_filename_forms(self):
        for uid in [self.composite, 'a1b2c3d4']:
            for slug in [False, True]:
                with self.subTest(uid=uid, slug=slug):
                    path = self.definition(uid, slug=slug)
                    self.assertTrue(self.allowed(uid))
                    path.unlink()

    def test_invalid_uid_shapes_remain_rejected(self):
        self.definition(self.composite)
        for uid in [self.composite.upper(), self.composite + '\n', self.composite[:-1],
                    'g' + self.composite[1:], '../' + self.composite, self.composite + '/x', 17]:
            with self.subTest(uid=uid):
                self.assertFalse(self.allowed(uid))

    def test_missing_wrong_type_and_mismatched_claims_remain_rejected(self):
        self.assertFalse(self.allowed(self.composite))
        path = self.definition(self.composite, kind='note')
        self.assertFalse(self.allowed(self.composite))
        path.unlink()
        self.definition(self.composite, claimed='deadbeef')
        self.assertFalse(self.allowed(self.composite))

    def test_ambiguous_claim_and_escaping_symlink_remain_rejected(self):
        bare = self.definition(self.composite)
        slug = self.definition(self.composite, slug=True)
        self.assertFalse(self.allowed(self.composite))
        bare.unlink()
        outside = self.root / 'outside.md'
        slug.rename(outside)
        bare.symlink_to(outside)
        self.assertFalse(self.allowed(self.composite))

    def test_event_vocabulary_and_special_produce_rule_are_unchanged(self):
        self.definition(self.composite)
        self.assertFalse(self.auth._post_mint_event_allowed({'event': 'invented', 'step': self.composite}))
        self.assertFalse(self.auth._post_mint_event_allowed({'type': 'step_started', 'step': self.composite}))
        self.assertFalse(self.auth._post_mint_event_allowed({'event': 'step_completed', 'step': self.auth.PRODUCE_STEP_UID, 'data': {'natural_verdict': 'fail'}}))
        self.assertTrue(self.auth._post_mint_event_allowed({'event': 'step_completed', 'step': self.auth.PRODUCE_STEP_UID, 'data': {'natural_verdict': 'pass'}}))

    def test_folder_fallback_supports_both_shapes_and_state_stays_primary(self):
        for uid in [self.composite, 'a1b2c3d4']:
            folder = self.root / ('release-pipeline-' + uid + '-2026-09-10')
            folder.mkdir()
            self.assertEqual(self.auth._extract_run_uid(folder), uid)
            (folder / 'run.state.json').write_text(json.dumps({'pipeline_run_uid': 'cafebabe'}))
            self.assertEqual(self.auth._extract_run_uid(folder), 'cafebabe')
        unknown = self.root / 'unidentified-run'
        unknown.mkdir()
        self.assertEqual(self.auth._extract_run_uid(unknown), hashlib.sha256(unknown.name.encode()).hexdigest()[:8])

    def test_removing_shape_or_resolver_cure_changes_positive_verdict(self):
        self.definition(self.composite, slug=True)
        self.assertTrue(self.allowed(self.composite))
        with patch.object(self.auth, 'is_governed_uid_shape', side_effect=lambda uid: isinstance(uid, str) and len(uid) == 8):
            self.assertFalse(self.allowed(self.composite))
        with patch.object(self.auth, 'resolve_governed_path', return_value=None):
            self.assertFalse(self.allowed(self.composite))

    def test_existing_release_definitions_and_real_run_remain_unchanged(self):
        from lib.governed_path import resolve_governed_path
        source_auth = load_auth()
        snapshot = STUDIO / 'vault/pipeline-runs/release-pipeline-f015af4a6a0a-2026-09-05/declaration-snapshot.json'
        # Repository-history coverage is optional on a portable box; every
        # shape/fallback assertion above still runs on independent fixtures.
        if not snapshot.exists():
            self.skipTest('historical v1.95 run not present in this portable checkout')
        data = json.loads(snapshot.read_text())
        uids = [str(uid) for uid in data.get('declared_steps', [])]
        self.assertTrue(uids, 'the actual declaration must provide steps')
        for uid in uids:
            path = resolve_governed_path(uid, STUDIO, home='vault/files')
            self.assertIsNotNone(path)
            self.assertTrue(source_auth._post_mint_event_allowed({'event': 'step_started', 'step': uid}), uid)
        self.assertEqual(source_auth._extract_run_uid(snapshot.parent), 'f015af4a6a0a')


if __name__ == '__main__':
    unittest.main()
