"""f0158eb7bc6f step 2 — retire records the agent's scratch places, and the successor reads them.

Argus A196's ruling (event 1512) governs. The retire line gains a top-level
scratch_receipt = {path, sha256, status: "captured", measured: "places"}, or
{status: "unavailable", reason}. It is written by a pure file-read pass before the append
(lib/scratch_places.py; the t46 guard in test_lineage.py reads that module too). The
successor's orient boot packet shows the places, sha-checked and labelled "places at retire;
run tropo-scratch.py for state".

WHAT TURNS EACH TEST RED (mutate_scratch_receipt_f0158ebfa5d0.py makes each edit):

  TheReceipt.test_retire_writes_the_receipt_and_the_line_carries_it
        -> skip the worktree pass in lib/scratch_places.py (the deleted-folder worktree
           and the clone's worktree drop out; the task's own control).
  TheReceipt.test_a_failed_capture_is_recorded_and_the_retire_lands
        -> narrow cmd_retire's except so the failure escapes (the line never lands).
  WhoseIsIt.test_a_hex_session_id_is_not_a_generation_tag_but_a_real_tag_is
        -> match generation tags anywhere in the path (condition 3's pair).
  EveryReader.test_every_reader_gives_the_same_answer_with_and_without_the_key
        -> make one reader key-sensitive (condition 5 as corrected: a strict key-set check).
  TheSuccessor.test_a_receipt_that_does_not_match_its_sha_is_not_used
        -> drop the sha comparison in orient's predecessor_scratch().
The t46 guard's own mutation (add `import subprocess` to lib/scratch_places.py) is made by
the same harness against test_lineage.py.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
LINEAGE = TOOLS / 'tropo-lineage.py'


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'TROPO_TOOL_PARENT'}


def _git(repo, *args):
    cp = subprocess.run(['git', '-C', str(repo), '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
                         *args], capture_output=True, text=True, env=_env(), timeout=60)
    if cp.returncode != 0:
        raise AssertionError(f'fixture git {args} failed: {cp.stderr}')
    return cp.stdout.strip()


def _load(filename):
    spec = importlib.util.spec_from_file_location('reader_' + filename.replace('-', '_').replace('.py', ''),
                                                  TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module   # a @dataclass looks its module up while the class is built
    spec.loader.exec_module(module)
    return module


class _Studio(unittest.TestCase):
    """tmp/studios/primary is the Studio (a git repo carrying tropo-lineage.py and lib/);
    tmp/studios/.crew holds the agent's clone and worktrees, as on a real machine."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='scratch-receipt-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.parent = self.tmp / 'studios'
        self.root = self.parent / 'primary'
        (self.root / 'vault' / 'tools').mkdir(parents=True)
        (self.root / 'agents' / 'talos').mkdir(parents=True)
        shutil.copy2(LINEAGE, self.root / 'vault' / 'tools' / LINEAGE.name)
        shutil.copytree(TOOLS / 'lib', self.root / 'vault' / 'tools' / 'lib',
                        ignore=shutil.ignore_patterns('__pycache__'))
        self.lineage = self.root / 'agents' / 'talos' / 'lineage.jsonl'
        self.lineage.write_text(json.dumps({'t': 'born', 'gen': 'T1', 'at': '2026-09-26T10:00:00Z',
                                            'by': 'fixture', 'model': 'fixture'}) + '\n')
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.root)], env=_env(), check=True)
        _git(self.root, 'add', '-A')
        _git(self.root, 'commit', '-q', '-m', 'seed')
        crew = self.parent / '.crew'
        crew.mkdir()
        subprocess.run(['git', 'clone', '-q', str(self.root), str(crew / 'talos')], env=_env(), check=True,
                       capture_output=True)
        subprocess.run(['git', 'clone', '-q', str(self.root), str(crew / 'argus')], env=_env(), check=True,
                       capture_output=True)
        _git(crew / 'talos', 'worktree', 'add', '-q', '--detach', str(crew / 'talos-t1-scratch'))
        _git(crew / 'talos', 'worktree', 'add', '-q', '--detach', str(crew / 'talos-gone'))
        shutil.rmtree(crew / 'talos-gone')
        (self.parent / '.talos-old').mkdir()

    def retire(self, *extra, expect_rc=0):
        done = subprocess.run([sys.executable, '-B', str(self.root / 'vault' / 'tools' / LINEAGE.name),
                               'retire', '--agent', 'talos', '--generation', 'T1', '--body', 'the letter',
                               '--no-commit', *extra],
                              cwd=str(self.root), capture_output=True, text=True, env=_env(), timeout=300)
        self.assertEqual(done.returncode, expect_rc, done.stdout + done.stderr)
        rows = [json.loads(l) for l in self.lineage.read_text().splitlines() if l.strip()]
        return rows[-1]


class TheReceipt(_Studio):
    def test_retire_writes_the_receipt_and_the_line_carries_it(self):
        row = self.retire()
        self.assertEqual(row['t'], 'retired')
        ref = row['scratch_receipt']
        self.assertEqual(set(ref), {'path', 'sha256', 'status', 'measured'})
        self.assertEqual((ref['status'], ref['measured']), ('captured', 'places'))
        raw = (self.root / ref['path']).read_bytes()
        import hashlib
        self.assertEqual(hashlib.sha256(raw).hexdigest(), ref['sha256'])
        receipt = json.loads(raw)
        self.assertEqual(receipt['measured'], 'places')
        self.assertEqual(receipt['not_measured'], ['size', 'clean_or_dirty', 'on_origin'])
        self.assertIn('tropo-scratch.py --agent talos', receipt['state_from'])
        got = {p['path']: p['kind'] for p in receipt['places']}
        self.assertEqual(got, {'.crew/talos': 'clone', '.crew/talos-t1-scratch': 'worktree',
                               '.crew/talos-gone': 'prunable', '.talos-old': 'hidden-folder'})
        self.assertNotIn('boot_baseline', ref, 'scratch_receipt is a sibling of boot_baseline, not inside it')
        self.assertNotIn('scratch_receipt', row.get('close_debt') or {}, 'never inside close_debt')

    def test_the_receipt_names_no_home_folder_and_no_absolute_parent(self):
        row = self.retire()
        text = (self.root / row['scratch_receipt']['path']).read_text()
        self.assertNotIn(str(self.parent), text)
        home = os.path.expanduser('~')
        if home not in ('', '/'):
            self.assertNotIn(home + os.sep, text)

    def test_a_failed_capture_is_recorded_and_the_retire_lands(self):
        # A file where the receipt folder must go: the write fails, as on a full disk.
        blocked = self.root / 'agents' / 'talos' / '.tropo-capsule'
        blocked.mkdir(parents=True)
        (blocked / 'scratch').write_text('not a folder\n')
        row = self.retire()
        self.assertEqual(row['t'], 'retired')
        self.assertEqual(row['scratch_receipt']['status'], 'unavailable')
        self.assertTrue(row['scratch_receipt']['reason'])


class TheCloseCarriesWhatItCites(_Studio):
    """Argus A198's gate, S1: the retire line cites the scratch receipt and the boot baseline by
    sha256, so the close's one commit must carry both files, or no other clone can read them."""

    def test_the_close_commits_the_files_its_line_cites(self):
        _git(self.root, 'config', 'user.name', 'fixture')
        _git(self.root, 'config', 'user.email', 'fixture@example.invalid')
        before = _git(self.root, 'rev-parse', 'HEAD')
        done = subprocess.run([sys.executable, '-B', str(self.root / 'vault' / 'tools' / LINEAGE.name),
                               'retire', '--agent', 'talos', '--generation', 'T1', '--body', 'the letter'],
                              cwd=str(self.root), capture_output=True, text=True, env=_env(), timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotEqual(_git(self.root, 'rev-parse', 'HEAD'), before, 'the close made no commit:\n' + done.stderr)
        row = [json.loads(l) for l in self.lineage.read_text().splitlines() if l.strip()][-1]
        self.assertEqual(row['scratch_receipt']['status'], 'captured', 'nothing cited: the test would pass vacuously')
        cited = [(key, row[key]) for key in ('boot_baseline', 'scratch_receipt')
                 if (row.get(key) or {}).get('status') == 'captured']
        import hashlib
        for key, ref in cited:
            tracked = subprocess.run(['git', '-C', str(self.root), 'ls-files', '--error-unmatch', ref['path']],
                                     capture_output=True, text=True, env=_env())
            self.assertEqual(tracked.returncode, 0, f'{key} {ref["path"]} is cited by the line but not committed')
            committed = subprocess.run(['git', '-C', str(self.root), 'show', f'HEAD:{ref["path"]}'],
                                       capture_output=True, env=_env()).stdout
            self.assertEqual(hashlib.sha256(committed).hexdigest(), ref['sha256'],
                             f'{key}: the committed bytes are not the bytes the line cites')

    def test_both_cited_files_are_named_and_nothing_else(self):
        cited_evidence_paths = _load(LINEAGE.name).cited_evidence_paths
        base = 'agents/talos/.tropo-capsule/'
        both = {'boot_baseline': {'status': 'captured', 'path': base + 'boot-baselines/T1.json', 'sha256': 'x'},
                'scratch_receipt': {'status': 'captured', 'path': base + 'scratch/T1.json', 'sha256': 'y'}}
        self.assertEqual(cited_evidence_paths(both), [base + 'boot-baselines/T1.json', base + 'scratch/T1.json'])
        # Nothing captured, nothing outside the Studio, and a line without either key: nothing cited.
        self.assertEqual(cited_evidence_paths({'boot_baseline': {'status': 'unavailable', 'reason': 'r'},
                                               'scratch_receipt': {'status': 'captured', 'path': '/elsewhere/T1.json'}}), [])
        self.assertEqual(cited_evidence_paths({'scratch_receipt': {'status': 'captured', 'path': '../out.json'}}), [])
        self.assertEqual(cited_evidence_paths({'t': 'retired'}), [])


class WhoseIsIt(unittest.TestCase):
    #: A205 really is one of Argus's generations here, so the uuid segment `-a205-` is a
    #: genuine collision: only the folder-name rule keeps it from matching (condition 3).
    CREW = {'argus': {'a195', 'a205'}, 'talos': {'t93'}, 'metis': {'g1', 'g146'}, 'stratus': {'g1'}}

    def test_a_hex_session_id_is_not_a_generation_tag_but_a_real_tag_is(self):
        from lib.scratch_places import names_agent
        crew = self.CREW
        self.assertFalse(names_agent('/tmp/x/b37ab664-a205-4054-be70-9ecd2ac72e01/pre', '', 'argus', crew),
                         'a uuid segment read as argus A205')
        self.assertTrue(names_agent('/tmp/x/.crew/argus-a205', '', 'argus', crew))
        self.assertTrue(names_agent('/tmp/x/a205-check', '', 'argus', crew))
        self.assertTrue(names_agent('/tmp/x/somewhere', 'a205/review', 'argus', crew))
        self.assertFalse(names_agent('/tmp/x/g1-check', '', 'stratus', crew), 'g1 is Metis\'s too')


class EveryReader(unittest.TestCase):
    """Condition 5 as corrected: every reader of the lineage line gives the same answer for a
    retirement line with and without scratch_receipt. The reader census (17 files,
    agents/talos/.tropo-capsule/workspace/t93/scratch-receipt-f0158eb7bc6f/reader-census.md)
    found every one reads named keys; this runs twelve of them for real."""

    ROWS = [
        {'t': 'born', 'gen': 'T1', 'at': '2026-09-25T10:00:00Z', 'by': 'fixture', 'model': 'm-1'},
        {'t': 'retired', 'gen': 'T1', 'at': '2026-09-26T09:00:00Z', 'letter': 'agents/talos/transfers/T1.md',
         'close_debt': {'log': 'omitted'},
         'boot_baseline': {'path': 'agents/talos/.tropo-capsule/boot-baselines/T1.json', 'sha256': '0' * 64,
                           'status': 'captured'}},
        {'t': 'born', 'gen': 'T2', 'at': '2026-09-26T09:10:00Z', 'by': 'fixture', 'model': 'm-2'},
    ]
    KEY = {'path': 'agents/talos/.tropo-capsule/scratch/T1.json', 'sha256': '1' * 64,
           'status': 'captured', 'measured': 'places'}

    def _studio(self, with_key):
        root = Path(tempfile.mkdtemp(prefix='readers-')).resolve()
        self.addCleanup(shutil.rmtree, root, True)
        rows = [dict(r) for r in self.ROWS]
        if with_key:
            rows[1]['scratch_receipt'] = dict(self.KEY)
        (root / 'agents' / 'talos').mkdir(parents=True)
        (root / 'agents' / 'talos' / 'lineage.jsonl').write_text(
            ''.join(json.dumps(r, sort_keys=True) + '\n' for r in rows))
        return root

    def _answers(self, root):
        path = root / 'agents' / 'talos' / 'lineage.jsonl'
        text = path.read_text()
        rows = [json.loads(l) for l in text.splitlines() if l.strip()]
        lineage = _load('tropo-lineage.py')
        from lib import lifecycle_target
        census = _load('tropo-disk-census.py')
        night = _load('tropo-fleet-ops-night.py')
        fresh = _load('tropo-check-memory-freshness.py')
        driver = _load('tropo-retire-driver.py')
        validate = _load('tropo-validate.py')
        mint = _load('tropo-mint-id.py')
        sleeve = _load('tropo-sleeve-attribution.py')
        compact = _load('tropo-compact-continue.py')
        brief = _load('6510afc7.py')
        brief.VAULT_ROOT = root
        status = _load('tropo-studio-status.py')
        status.ROOT = str(root)
        read = lineage.read_lines(path)
        return {
            'tropo-lineage current/next': (lineage.current(read), lineage.next_generation(read, 'T')),
            'lifecycle_target.rows (orient finds the predecessor through it)':
                [(r.get('t'), r.get('gen'), r.get('letter')) for r in lifecycle_target.rows(path)],
            'disk-census _lineage_pairs': census._lineage_pairs(text),
            'fleet-ops-night _lineage_events': night._lineage_events(text),
            'memory-freshness born_generations': fresh.born_generations(path),
            'retire-driver read_close_debt': driver.read_close_debt(root, 'talos', 'T1'),
            'validate _retired_generations': validate._retired_generations(rows),
            'mint-id lineage helpers': (mint._lineage_records_birth(root, 'talos', 'T2'),
                                        mint._lineage_generations(root, 'talos'),
                                        sorted(mint._lineage_retired_generations(root, 'talos'))),
            'sleeve-attribution sleeve_by_generation': sleeve.sleeve_by_generation(root),
            'compact-continue _predecessor_generation': compact._predecessor_generation(root, 'talos', 'T2'),
            'crew brief read_lineage': brief.read_lineage('talos'),
            'studio-status _agent_identities': sorted(status._agent_identities('talos')),
        }

    def test_every_reader_gives_the_same_answer_with_and_without_the_key(self):
        without, with_key = self._answers(self._studio(False)), self._answers(self._studio(True))
        self.assertEqual(len(without), 12)
        for reader in without:
            with self.subTest(reader=reader):
                self.assertEqual(with_key[reader], without[reader],
                                 f'{reader} changed its answer when a retirement line carried scratch_receipt')


class TheSuccessor(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='successor-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        receipt = {'agent': 'talos', 'gen': 'T1', 'measured': 'places',
                   'not_measured': ['size', 'clean_or_dirty', 'on_origin'],
                   'state_from': 'python3 vault/tools/tropo-scratch.py --agent talos',
                   'places': [{'path': '.crew/talos', 'kind': 'clone', 'branch': None, 'head': None}]}
        self.raw = (json.dumps(receipt, indent=1, sort_keys=True) + '\n').encode()
        self.rel = 'agents/talos/.tropo-capsule/scratch/T1.json'
        (self.root / self.rel).parent.mkdir(parents=True)
        (self.root / self.rel).write_bytes(self.raw)
        import hashlib
        self.row = {'t': 'retired', 'gen': 'T1',
                    'scratch_receipt': {'path': self.rel, 'sha256': hashlib.sha256(self.raw).hexdigest(),
                                        'status': 'captured', 'measured': 'places'}}
        from lib import orient_boot_current
        self.orient = orient_boot_current

    def test_the_places_reach_the_packet_labelled_as_places_not_state(self):
        got = self.orient.predecessor_scratch(self.root, 'T1', self.row)
        self.assertEqual(got['status'], 'available')
        self.assertEqual(got['label'], 'places at retire; run tropo-scratch.py for state')
        self.assertEqual(got['places'][0]['path'], '.crew/talos')
        self.assertEqual(got['not_measured'], ['size', 'clean_or_dirty', 'on_origin'])

    def test_a_receipt_that_does_not_match_its_sha_is_not_used(self):
        (self.root / self.rel).write_bytes(self.raw.replace(b'.crew/talos', b'.crew/other'))
        got = self.orient.predecessor_scratch(self.root, 'T1', self.row)
        self.assertEqual(got['status'], 'unavailable')
        self.assertIn('sha256', got['reason'])
        self.assertNotIn('places', got)

    def test_a_row_without_a_receipt_says_not_recorded(self):
        got = self.orient.predecessor_scratch(self.root, 'T1', {'t': 'retired', 'gen': 'T1'})
        self.assertEqual(got['status'], 'not-recorded')

    def test_a_receipt_recorded_unavailable_says_so(self):
        row = {'t': 'retired', 'gen': 'T1', 'scratch_receipt': {'status': 'unavailable', 'reason': 'disk full'}}
        got = self.orient.predecessor_scratch(self.root, 'T1', row)
        self.assertEqual(got['status'], 'unavailable')
        self.assertIn('disk full', got['reason'])


if __name__ == '__main__':
    unittest.main()
