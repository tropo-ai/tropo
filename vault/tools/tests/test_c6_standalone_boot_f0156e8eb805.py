"""C6 f0156e8eb805 — a standalone Studio's boot finds its work; damaged authority is still refused.

Pairs dev-spec f0156e8eb805 + test-spec f015c29b022c. Surrogates per Implementation
Contract item 6: the existing BootFixture minus authority footprints (standalone),
plus compose.lock (damaged), unchanged (resolver-backed). The base surrogates
carry no vault manifest; the property deliberately plants each footprint alone,
including .tropo/vault-manifest.md.
"""
import json, os, shutil, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_orient_adoption import BootFixture  # noqa: E402
from lib import viewer_projection as vp  # noqa: E402

FOOTPRINTS = ('.tropo-studio/authorities/group-authority',
              '.tropo-studio/trust/group-authorities.json',
              '.tropo-studio/compose.lock',
              '.tropo/vault-manifest.md',
              '.tropo-studio/registries/group-registry.jsonl',
              'vault/00-group-registry.jsonl')


class _Surrogate(BootFixture):
    """BootFixture with the authority footprint removed (standalone) or damaged."""
    strip_authority = True
    damage = False

    def setUp(self):
        super().setUp()
        # AC1 plants a task owned by AND assigned to the booting agent; the
        # fixture's task carries only owner.
        self.work.write_text(self.work.read_text().replace(
            'owner: sage\n', 'owner: sage\nassigned_to: sage\n'))
        if self.strip_authority:
            for name in FOOTPRINTS:
                p = self.root / name
                if p.is_dir():
                    shutil.rmtree(p)
                elif p.exists() or p.is_symlink():
                    p.unlink()
        if self.damage:
            (self.root / '.tropo-studio/compose.lock').write_text('{"damaged": true}\n')

    def delivery_record(self, generation='G1'):
        path = self.root / 'agents' / 'sage' / '.tropo-capsule' / 'boot-delivery' / (generation + '.json')
        return json.loads(path.read_text())


class Standalone(_Surrogate):
    """AC1: a standalone boot is complete, carries the planted task, no refusal diagnostic."""

    def test_standalone_boot_finds_the_planted_task(self):
        # AC1 is the actual bounded CLI door, not only the full packet.
        result = self.command('tropo-orient.py', '--root', str(self.root), '--boot',
                              '--as', 'sage', '--generation', 'G1', '--packet', '--bounded')
        packet = json.loads(result.stdout)
        boot = packet['evidence']['current_boot']
        self.assertEqual('complete', boot['current_inventory_status'], boot)
        self.assertIn('abcd0001', [row['uid'] for row in boot['open_work']])
        self.assertIn('abcd0001', [row['uid'] for row in boot['assigned_work']])
        self.assertEqual('standalone', boot['authority_revision'], boot)
        joined = json.dumps(packet)
        self.assertNotIn('current authority unavailable', joined)


class DamagedAuthority(_Surrogate):
    """AC2: a footprint without a resolver fails closed; the accessor refuses, never 'standalone'."""

    def setUp(self):
        self.damage = True
        super().setUp()

    def test_boot_fails_closed_and_accessor_refuses(self):
        self.boot(expected=1)
        projection = vp.ViewerProjection.from_repo_root(self.root)
        with self.assertRaises(vp.GroupContractError) as raised:
            projection.authority_revision()
        self.assertNotIn('standalone', str(raised.exception))

    def test_outcome_is_exactly_one(self):
        """Each declared footprint alone refuses; the clean half is standalone.

        Remove setUp's compose.lock first: leaving it would let every other
        footprint case pass even if its own detection were broken.
        """
        (self.root / '.tropo-studio/compose.lock').unlink()
        for name in FOOTPRINTS:
            with self.subTest(footprint=name):
                self.assertFalse(any((self.root / item).exists() for item in FOOTPRINTS))
                clean = vp.ViewerProjection.from_repo_root(self.root)
                self.assertEqual('standalone', clean.authority_revision())
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if name.endswith('/group-authority'):
                    path.mkdir()
                else:
                    path.write_text('{}\n')
                try:
                    self.assertEqual([name], [item for item in FOOTPRINTS
                                             if (self.root / item).exists()])
                    projection = vp.ViewerProjection.from_repo_root(self.root)
                    with self.assertRaises(vp.GroupContractError) as raised:
                        projection.authority_revision()
                    self.assertEqual(vp.GroupErrorCode.GROUP_RESOLUTION_UNAVAILABLE,
                                     raised.exception.code)
                finally:
                    if path.is_dir():
                        path.rmdir()
                    else:
                        path.unlink()


class Recheck(_Surrogate):
    """AC3 (corrected): complete on BOTH boots before identities compare; delivered, no recovery."""

    def test_two_real_boots_agree_and_deliver(self):
        first = self.boot()
        second = self.boot()
        b1 = first['evidence']['current_boot']
        b2 = second['evidence']['current_boot']
        self.assertEqual('complete', b1['current_inventory_status'], b1)
        self.assertEqual('complete', b2['current_inventory_status'], b2)
        self.assertEqual(b1['inventory_identity'], b2['inventory_identity'])
        record = self.delivery_record('G1')
        self.assertEqual('standalone', record['authority_revision'], record)
        # ensure_boot_delivery reads the REAL boot's record (never hand-written):
        from lib.orient_boot_current import ensure_boot_delivery
        status = ensure_boot_delivery(self.root, 'sage', 'G1')
        self.assertEqual('delivered', status.get('status'), status)
        self.assertFalse(status.get('recovery_attempted'), status)


class OneAccessor(_Surrogate):
    """AC4: no direct resolver-revision read in orient_boot_current; resolver-backed values agree."""

    strip_authority = False  # the fixture unchanged is the resolver-backed surrogate

    def test_file_reads_only_through_the_accessor(self):
        import lib.orient_boot_current as obc
        source = Path(obc.__file__).read_text()
        self.assertNotIn('._resolver.revision', source)
        self.assertNotIn('_resolver.revision)', source.replace('authority_revision()', ''))

    def test_resolver_backed_values_agree_end_to_end(self):
        projection = vp.ViewerProjection.from_repo_root(self.root)
        self.assertIsNotNone(projection._resolver)
        revision = projection.authority_revision()
        packet = self.boot()
        self.assertEqual(revision, packet['evidence']['current_boot']['authority_revision'])
        self.assertEqual(revision, self.delivery_record('G1')['authority_revision'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
