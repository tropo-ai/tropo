#!/usr/bin/env python3
"""C4 f01591b39b87: boot context at a useful cost, without a reader losing a fact.

Paired test-spec f015094c1014. Controls: tests/mutate_c4_f01591b39b87.py, which applies ONE named
mutation in a throwaway copy of the Studio and runs ONE named test METHOD (exit 0 passed, 1 failed
by assertion, 2 anything else; the unmutated method must be green first).

  AC1 ReportNeverRebuilds: the boot read report assembles no packet and runs no orient subprocess.
      It states delivered, stale (each moved field named), absent, or unavailable (a held index
      lock named with its holder), and every state but delivered carries the rerun command.
  AC2 InboxWindow: the boot scopes read_context_activity's INPUTS, never its events. The bounded
      view's pending and recent windows from a scoped packet equal those from an unscoped one;
      they hold the addressed request (a) and the open-work event (b), never the unrelated (c);
      the request (d), answered by a reply that is neither addressed nor about work, reads
      answered in both. The non-boot packet still assembles all four.
  AC3 StrictParser: the unique-key loader runs on fast_yaml's C loader, a repeated key still
      raises, every live frontmatter block on the real Studio root parses equal under both bases,
      and in a fresh process without CSafeLoader the guard fires and a boot packet builds.
      AdversarialPlants (argus-a202's condition, evt 1726; ruling, evt 1731): 185 planted blocks
      through the contract's own reader under both bases, each outcome pinned: refused by both,
      equal, one of four named C-stricter plants, or one of six C-accepts plants (tabs as
      separators, 2000-deep nesting) pinned to its exact C value.
  AC4 KernelPointer: the kernel pointer names the --begin invocation, the fast-path and the canon
      promise no recovery, and the derivation gate reads fresh on a given Studio root.

Run from vault/tools:  python3 -m unittest tests.test_c4_boot_cost_f01591b39b87 -v
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
sys.path[:0] = [str(ROOT), str(TOOLS)]

from lib import fast_yaml, orient_boot_current as boot, orient_context as oc  # noqa: E402
from lib import pruning_contract as pc  # noqa: E402
from tests.test_orient_adoption import BootFixture  # noqa: E402

PRINCIPAL = '7b921d17'  # BootFixture's sage principal
RERUN = 'python3 vault/tools/tropo-orient.py --boot --as sage --generation G1 --packet --bounded'


# ── AC1 ──────────────────────────────────────────────────────────────────────────────────────
class ReportNeverRebuilds(BootFixture):
    """The report reads and compares the delivery record; it never builds a packet."""

    def setUp(self):
        super().setUp()
        self.boot()  # the real boot CLI records the delivery this class reads
        self.record = self.root/'agents/sage/.tropo-capsule/boot-delivery/G1.json'
        self.assertTrue(self.record.is_file())

    @contextlib.contextmanager
    def recording(self):
        """Record every packet assembly and orient subprocess; let every other call run.

        By argv, never a blanket patch of subprocess.run: _lock_holder's own `ps` probe must
        still run. The patch RECORDS and the test asserts afterwards, because an assertion
        raised inside a patched call would be swallowed by the caller's except and read
        `unavailable`, hiding the very defect (review 207, note 11)."""
        calls = []
        real_run = subprocess.run

        def run(args, *a, **kw):
            if any('tropo-orient' in str(part) for part in (args if isinstance(args, (list, tuple)) else [args])):
                calls.append(('orient subprocess', list(args)))
                return subprocess.CompletedProcess(args, 1, '', 'recorded, not run')
            return real_run(args, *a, **kw)

        def assembled(name):
            def record(*a, **kw):
                calls.append((name, kw.get('question')))
                raise RuntimeError('recorded, not run')
            return record

        with patch.object(subprocess, 'run', run), \
                patch.object(boot.oc, 'assemble_packet', assembled('assemble_packet')), \
                patch.object(boot, 'orient_current_boot', assembled('orient_current_boot')):
            yield calls

    @contextlib.contextmanager
    def held_lock(self):
        """A real process holding the index write lock, as a writer in another tree would."""
        code = ('import sys, time; from pathlib import Path; sys.path.insert(0, %r)\n'
                'from lib import index_surfaces as s\n'
                'with s.index_write_lock(Path(%r), timeout_seconds=10, recover=False):\n'
                '    print("held", flush=True); time.sleep(60)\n') % (str(TOOLS), str(self.root))
        child = subprocess.Popen([sys.executable, '-B', '-c', code], stdout=subprocess.PIPE, text=True,
                                 env=self.env)
        try:
            self.assertEqual('held', child.stdout.readline().strip())
            yield child.pid
        finally:
            child.kill()
            child.wait()
            child.stdout.close()

    def ensure(self):
        return boot.ensure_boot_delivery(self.root, 'sage', 'G1')

    def test_no_packet_or_orient_subprocess(self):
        states = {}
        with self.recording() as calls:
            states['delivered'] = self.ensure()
            with self.held_lock():
                states['unavailable'] = self.ensure()
            self.work.write_text(self.work.read_text().replace('Quartz current complete body.',
                                                               'Quartz changed body.'))
            states['stale'] = self.ensure()
            self.record.unlink()
            states['absent'] = self.ensure()
        self.assertEqual(calls, [], 'the report built a packet or ran orient')
        for name, result in states.items():
            self.assertEqual(name, result['status'], result)
            self.assertNotIn('packet', result, name)
            self.assertIs(result['recovery_attempted'], False, name)
            self.assertNotIn('timed out', json.dumps(result), f'the {name} line reads a timeout')
            if name == 'delivered':
                self.assertNotIn('rerun', result)
            else:
                self.assertEqual(RERUN, result['rerun'], name)

    def test_stale_names_each_moved_field(self):
        self.work.write_text(self.work.read_text().replace('Quartz current complete body.', 'Quartz changed body.'))
        moved = self.ensure()
        self.assertEqual('stale', moved['status'], moved)
        self.assertIn('inventory_identity', moved['moved'])
        self.assertTrue(any(str(p).endswith('vault/files/abcd0001.md') for p in moved['moved']), moved)
        self.assertNotIn('authority_revision', moved['moved'])
        # Only the agent's own work moved: the ordinary Group 5 line, and it says so.
        self.assertEqual(boot.ORDINARY_STALE, moved.get('note'), moved)
        # Authority moves: a group change the capture reads (the fixture's own revocation shape).
        self.auth._install_on_disk(self.root, [self.auth._group(self.auth.MIKE_GROUP_UID, 'personal',
                                   members=[PRINCIPAL, '12345678'], owner=PRINCIPAL)],
                                   [self.auth._claim('12345678'), self.auth._claim(self.auth.MIKE_PRINCIPAL_UID)])
        authority = self.ensure()
        self.assertIn('authority_revision', authority['moved'])
        self.assertNotIn('note', authority, 'an authority move is not the ordinary line')
        # A record written for another Studio root is stale on its root, never absent.
        record = json.loads(self.record.read_text())
        record['root'] = '/somewhere/else'
        self.record.write_text(json.dumps(record))
        elsewhere = self.ensure()
        self.assertEqual(('stale', ['root']), (elsewhere['status'], elsewhere['moved']), elsewhere)
        self.assertEqual(RERUN, elsewhere['rerun'])

    def test_absent_names_the_record_and_the_rerun(self):
        self.record.unlink()
        result = self.ensure()
        self.assertEqual('absent', result['status'])
        self.assertIn('agents/sage/.tropo-capsule/boot-delivery/G1.json', result['reason'])
        self.assertEqual(RERUN, result['rerun'])

    def test_held_lock_is_unavailable_with_its_holder(self):
        with self.held_lock() as pid:
            result = self.ensure()
        self.assertEqual(('unavailable', 'index-lock-held'), (result['status'], result.get('cause')), result)
        self.assertIn('index-write.lock', result['reason'])
        self.assertIn(f'pid {pid}', result['reason'])
        self.assertNotIn('timed out', result['reason'], 'AC1: the delivery line never reads a timeout')
        self.assertEqual(RERUN, result['rerun'])

    def test_the_report_line_carries_the_state_and_no_packet(self):
        self.record.unlink()
        report = self.command('tropo-boot-read-report.py', '--vault-root', str(self.root), '--agent', 'sage',
                              '--generation', 'G1', '--harness', 'codex')
        line = next(l for l in report.stdout.splitlines() if l.startswith('Orient delivery: '))
        delivery = json.loads(line[len('Orient delivery: '):])
        self.assertEqual(('absent', RERUN), (delivery['status'], delivery['rerun']))
        self.assertNotIn('packet', delivery)
        self.assertNotIn('timed out', line)


# ── AC2 ──────────────────────────────────────────────────────────────────────────────────────
def _event(seq, event_type, subject, data, correlation=None):
    uid = 'evt_cccccccccccccccc_' + str(seq).zfill(8)
    row = dict(specversion='1.0', id=uid, event_uid=uid, type=event_type, source='/agents/sender',
               source_uid='12345678', lifecycle='evergreen', time='2099-01-01T00:00:%02dZ' % seq,
               subject=subject, data=data)
    if correlation:
        row['correlationid'] = correlation
    return row


A = _event(1, 'tropo.message.sent', PRINCIPAL,
           {'headline': 'Please review the quartz plan', 'body': 'a', 'reply_required': True})
B = _event(2, 'tropo.message.sent', '22222222',
           {'headline': 'Quartz note', 'body': 'b', 'work': 'abcd0001', 'refs': ['abcd0003']})
C = _event(3, 'tropo.message.sent', '44444444',
           {'headline': 'Granite chatter', 'body': 'c', 'work': 'abcd0003'})
D = _event(4, 'tropo.message.sent', PRINCIPAL,
           {'headline': 'Was the quartz fixed?', 'body': 'd', 'reply_required': True})
D_REPLY = _event(5, 'tropo.message.replied', '33333333',
                 {'headline': 'Yes, fixed', 'body': 'answered by a third party', 'final': True},
                 correlation=D['id'])
#: (e), sa.skeptic 219's input: addressed to the agent, ABOUT a visible record that is not its work
#: (a review request, the inbox's ordinary traffic). Its row must still name that record.
E = _event(6, 'tropo.message.sent', PRINCIPAL,
           {'headline': 'Please look at the granite record', 'body': 'e', 'work': 'abcd0003'})


class InboxWindow(BootFixture):
    """The window keeps every fact the unscoped packet gave it; the boot pays only for the window.

    The oracle compares whole rows, refs included. It holds as EQUALITY on this fixture; in two
    shapes the fixture does not build, an assigned root with no inventory row and an agent record
    matched only by its slug, the scoped window is a SUPERSET (more facts, never fewer): the boot
    then selects events the unscoped packet could not see (sa.skeptic 219, note 7)."""

    def setUp(self):
        super().setUp()
        # (c)'s record: visible, another agent's, outside roots, assigned roots and the addressed set,
        # so the UNSCOPED packet's inventory holds it and only the scoping can exclude (c).
        (self.root/'vault/files/abcd0003.md').write_text(
            '---\nuid: abcd0003\ntitle: Unrelated granite work\ntype: task\nstatus: active\nstate: active\n'
            'owner: other\n---\nGranite body.\n')
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')
        folder = self.root/'vault/events/streams'
        folder.mkdir(parents=True, exist_ok=True)
        (folder/'cccccccccccccccc.jsonl').write_text(
            ''.join(json.dumps(row) + '\n' for row in (A, B, C, D, D_REPLY, E)))

    def packet(self, scoped=True):
        """The boot packet through the production path; unscoped drops activity_scope on its way in."""
        if scoped:
            built = boot.orient_current_boot(self.root, agent='sage', generation='G1')
        else:
            real = boot.oc.assemble_packet

            def unscoped(*a, **kw):
                kw.pop('activity_scope', None)
                return real(*a, **kw)
            with patch.object(boot.oc, 'assemble_packet', unscoped):
                built = boot.orient_current_boot(self.root, agent='sage', generation='G1')
        return {'packet_version': 1, 'evidence': built.evidence,
                'observations': json.loads(built.observations_json)}

    @staticmethod
    def ids(rows):
        return [row['event_id'] for row in rows]

    def test_window_keeps_addressed_request(self):
        scoped, unscoped = self.packet(scoped=True), self.packet(scoped=False)
        view, whole = boot.bounded_boot_view(self.root, scoped), boot.bounded_boot_view(self.root, unscoped)
        window, oracle = view['evidence']['activity'], whole['evidence']['activity']
        # The oracle, in one test: the scoped window IS the unscoped window, row for row, refs included.
        self.assertEqual(oracle['pending'], window['pending'])
        self.assertEqual(oracle['recent'], window['recent'])
        self.assertEqual([A['id']], self.ids(window['pending']), window)
        self.assertEqual([E['id'], D['id'], B['id']], self.ids(window['recent']), window)
        for rows in (window['pending'] + window['recent'], oracle['pending'] + oracle['recent']):
            self.assertNotIn(C['id'], self.ids(rows))
            self.assertEqual('answered', next(r for r in rows if r['event_id'] == D['id'])['request_state'])
        # pending is a subset of relevant, by construction.
        self.assertLessEqual(window['window']['pending_count'], window['window']['relevant_count'])
        # Every ref a row had before C4 is still named: (b) the work and the other record it cites,
        # (e) the record it is about, which is not this agent's work (sa.skeptic 219, finding 1).
        row = {r['event_id']: r for r in window['recent']}
        self.assertEqual(['abcd0001', 'abcd0003'], row[B['id']]['record_refs'])
        self.assertEqual(['abcd0003'], row[E['id']]['record_refs'])
        self.assertIn('abcd0003', row[E['id']]['joined_by'])

    def test_boot_assembles_only_eligible(self):
        packet = self.packet(scoped=True)['evidence']
        activity = packet['activity']
        # The event set first, so this control's verdict belongs to the scoping, not to a label
        # (sa.skeptic 219, finding 3); the label after.
        self.assertEqual(sorted([A['id'], B['id'], D['id'], D_REPLY['id'], E['id']]),
                         sorted(self.ids(activity['events'])), 'the boot assembled an event outside its scope')
        self.assertEqual('boot', activity.get('scope'), activity)
        # The reply was joined, and the request classified over every event: answered, not pending.
        self.assertEqual('answered', next(r for r in activity['events'] if r['event_id'] == D['id'])['request_state'])
        scope = packet['current_boot']['activity_scope']
        self.assertEqual(['abcd0001'], scope['work'])
        self.assertIn(PRINCIPAL, scope['addressed'])

    def test_the_non_boot_packet_still_assembles_all_four(self):
        packet = oc.assemble_packet(self.root, question='current open work for sage', principal=PRINCIPAL,
                                    include_uids=['abcd0001'])
        events = self.ids(packet.evidence['activity']['events'])
        for event in (A, B, C, D):
            self.assertIn(event['id'], events)
        self.assertNotEqual('boot', packet.evidence['activity'].get('scope'))


# ── AC3 ──────────────────────────────────────────────────────────────────────────────────────
#: The directories whose live frontmatter the whole-vault equivalence reads.
EQUIVALENCE_DIRS = ('vault/files', 'vault/capsules', 'vault/agents', 'vault/playbooks', 'vault/skills')


class _PurePythonUniqueKeyLoader(yaml.SafeLoader):
    """The strict loader on the pure-Python base it had before C4, for the equivalence only."""


_PurePythonUniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
                                           pc._construct_unique_mapping)


def _fenced(raw: bytes):
    """The frontmatter block exactly as pruning_contract.parse_markdown_bytes cuts it (starts with
    '---\\n', ends at the first '\\n---\\n'), decoded; None when the file carries no such block. The
    compared block is therefore the parsed one (sa.skeptic 219, note 8: '\\n---' anywhere differed)."""
    if not raw.startswith(b'---\n'):
        return None
    boundary = raw.find(b'\n---\n', 3)
    if boundary < 0:
        return None
    return raw[4:boundary].decode('utf-8', errors='replace')


def _parse(block, loader):
    try:
        return ('value', yaml.load(block, Loader=loader))
    except Exception as error:  # noqa: BLE001 - a raise is a result to compare, not a failure here
        return ('raised', type(error).__name__)


class StrictParser(BootFixture):
    """The strict loader on the C loader, losing nothing it guarded."""

    def setUp(self):
        unittest.TestCase.setUp(self)  # the Studio fixture is built only by the fresh-process test

    def test_duplicate_key_raises(self):
        with self.assertRaises(pc.PruningContractError):
            yaml.load('uid: abcd0001\ntitle: one\nuid: abcd0002\n', Loader=pc._UniqueKeyLoader)
        with self.assertRaises(pc.PruningContractError):
            yaml.load('outer:\n  k: 1\n  k: 2\n', Loader=pc._UniqueKeyLoader)

    def test_loader_base_is_fast_yaml_loader(self):
        self.assertTrue(issubclass(pc._UniqueKeyLoader, fast_yaml.Loader))
        if fast_yaml.USING_C_LOADER:
            self.assertIs(pc._UniqueKeyLoader.__mro__[1], yaml.CSafeLoader)

    def test_whole_vault_equivalence(self):
        """Every live frontmatter block on the REAL Studio root parses the same under both bases.

        Never run by the mutation harness: its copied root carries no vault/files and would read
        about 89 blocks. A directory at zero, or a total short of the fence-bearing file count,
        fails (review 207, items 8 and 9)."""
        # The census: fence-bearing files counted by a SEPARATE walk (os.walk over bytes), so a
        # parse loop that skips a file cannot also skip it here (sa.skeptic 219, finding 2).
        fence_files = 0
        for folder in EQUIVALENCE_DIRS:
            for directory, _dirs, names in os.walk(ROOT/folder):
                for name in names:
                    if name.endswith('.md') and _fenced(Path(directory, name).read_bytes()) is not None:
                        fence_files += 1
        counts, mismatches, read = {}, [], 0
        paths = [(folder, path) for folder in EQUIVALENCE_DIRS for path in sorted((ROOT/folder).rglob('*.md'))]
        # STUDIO.md is strict-parsed too (pruning_contract reads it), outside the five (note 8).
        paths.append(('STUDIO.md', ROOT/'STUDIO.md'))
        for folder, path in paths:
            block = _fenced(path.read_bytes()) if path.is_file() else None
            if block is None:
                continue
            if folder in EQUIVALENCE_DIRS:
                read += 1
            counts[folder] = counts.get(folder, 0) + 1
            pure, fast = _parse(block, _PurePythonUniqueKeyLoader), _parse(block, pc._UniqueKeyLoader)
            if pure != fast:
                mismatches.append((str(path.relative_to(ROOT)), pure[0], fast[0]))
        print(f'\nwhole-vault equivalence on {ROOT}: {counts}; {read} blocks read in the five directories '
              f'against a census of {fence_files} fence-bearing files; {len(mismatches)} mismatch(es)',
              file=sys.stderr)
        for folder in EQUIVALENCE_DIRS:
            self.assertGreater(counts.get(folder, 0), 0, f'{folder} contributed no blocks: this proved nothing')
        self.assertEqual(fence_files, read, 'the parse loop read a different set of files than the census found')
        self.assertEqual([], mismatches[:20], f'{len(mismatches)} mismatch(es)')

    def test_fresh_process_without_the_c_loader(self):
        """In a process that refuses CSafeLoader before ANY yaml import, the guard fires and a boot
        packet builds. An in-process re-import cannot satisfy this: flipping USING_C_LOADER after
        the base class is bound changes nothing (review 202, blocking 2)."""
        BootFixture.setUp(self)
        script = textwrap.dedent(f'''
            import builtins, contextlib, io, json, runpy, sys
            real_import = builtins.__import__
            def refuse(name, globals=None, locals=None, fromlist=(), level=0):
                if name == 'yaml' and fromlist and 'CSafeLoader' in fromlist:
                    raise ImportError('refused: this process has no libyaml')
                return real_import(name, globals, locals, fromlist, level)
            builtins.__import__ = refuse
            sys.path[:0] = [{str(ROOT)!r}, {str(TOOLS)!r}]
            from lib import fast_yaml, pruning_contract
            import yaml
            out = dict(using_c=fast_yaml.USING_C_LOADER, base=pruning_contract._UniqueKeyLoader.__mro__[1].__name__)
            try:
                yaml.load('a: 1\\na: 2\\n', Loader=pruning_contract._UniqueKeyLoader)
                out['guard'] = 'silent'
            except pruning_contract.PruningContractError:
                out['guard'] = 'fired'
            sys.argv = ['tropo-orient.py', '--root', {str(self.root)!r}, '--boot', '--as', 'sage',
                        '--generation', 'G1', '--packet', '--bounded']
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                try:
                    runpy.run_path({str(TOOLS / 'tropo-orient.py')!r}, run_name='__main__')
                except SystemExit as done:
                    out['exit'] = done.code
            view = json.loads(printed.getvalue())
            out['open_work'] = [row['uid'] for row in view['evidence']['current_boot']['open_work']]
            print(json.dumps(out))
        ''')
        done = subprocess.run([sys.executable, '-B', '-c', script], capture_output=True, text=True,
                              env=self.env, timeout=120)
        self.assertEqual(0, done.returncode, done.stderr[-3000:])
        out = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertIs(out['using_c'], False, out)  # first: the process really left the C loader
        self.assertEqual('SafeLoader', out['base'], out)
        self.assertEqual('fired', out['guard'], out)
        self.assertIn(out.get('exit'), (0, None), out)
        self.assertEqual(['abcd0001'], out['open_work'], out)


# ── AC3: the adversarial plant set (argus-a202's condition on the ruling, evt 1726) ─────────────
def _plants() -> dict:
    """Frontmatter texts that probe where libyaml's scanner and PyYAML's pure one can part: escapes,
    raw characters in each scalar style, line breaks, the BOM, tabs, flow and plain oddities, block
    scalars, documents and directives, types and tags, structure, sizes. The live corpus carries
    none of the divergent ones, so the whole-vault equivalence could never have seen them."""
    plants = {}
    escapes = {
        'lone-high-surrogate': r'\ud800', 'lone-low-surrogate': r'\udc00',
        'surrogate-pair-escapes': r'\ud83d\ude00', 'U-out-of-range': r'\U00110000',
        'U-astral': r'\U0001F600', 'invalid-escape-q': r'\q', 'short-u': r'\u12', 'x41': r'\x41',
        'x80': r'\x80', 'x00': r'\x00', 'esc-L': r'\L', 'esc-P': r'\P', 'esc-N': r'\N',
        'esc-underscore': r'\_', 'esc-e': r'\e', 'esc-0': r'\0', 'esc-a': r'\a', 'esc-slash': r'\/',
        'esc-space': '\\ ', 'esc-tab-char': '\\\t', 'esc-t': r'\t', 'esc-uFFFE': r'\uFFFE',
        'esc-uFEFF': r'\uFEFF', 'esc-u2028': r'\u2028', 'esc-line-continuation': 'a\\\n  b',
    }
    for name, escape in escapes.items():
        plants['dq-' + name] = f'title: "{escape}"\n'
    raw = {
        'LS': '\u2028', 'PS': '\u2029', 'NEL': '\x85', 'BOM': '\ufeff', 'C0-01': '\x01',
        'DEL': '\x7f', 'ESC': '\x1b', 'C1-80': '\x80', 'C1-9F': '\x9f', 'FFFE': '\ufffe',
        'FFFF': '\uffff', 'astral': '\U0001F600', 'PUA': '\ue000', 'NBSP': '\xa0', 'ZWJ': '\u200d',
        'RLM': '\u200f', 'NUL': '\x00', 'tab': '\t', 'CR': '\r',
    }
    for name, char in raw.items():
        if name != 'tab':  # a tab inside a PLAIN scalar is pinned in C_ACCEPTS
            plants['plain-' + name] = f'title: a{char}b\n'
        plants['dq-raw-' + name] = f'title: "a{char}b"\n'
        plants['sq-raw-' + name] = f"title: 'a{char}b'\n"
    plants.update({name: text for name, (text, _pin) in C_ACCEPTS.items()})
    plants.update({
        'bom-at-start': '\ufeffuid: abcd1234\ntitle: x\n',
        'bom-before-key': 'uid: abcd1234\n\ufefftitle: x\n',
        'crlf': 'uid: abcd1234\r\ntitle: x\r\n',
        'lone-cr': 'uid: abcd1234\rtitle: x\r',
        'LS-as-break': 'uid: abcd1234\u2028title: x\n',
        'NEL-as-break': 'uid: abcd1234\x85title: x\n',
        'tab-indent-nested': 'a:\n\tb: 1\n',
        'tab-after-dash': 'a:\n-\t1\n',
        'tab-in-block-scalar': 'a: |\n  x\n\ty\n',
        'flow-trailing-comma-seq': 'a: [1, 2, ]\n',
        'flow-trailing-comma-map': 'a: {b: 1, }\n',
        'flow-empty-entry': 'a: [1,,2]\n',
        'flow-colon-nospace': 'a: {b:c}\n',
        'flow-colon-nospace-quoted': 'a: {"b":c}\n',
        'flow-url': 'a: [http://x.y/z]\n',
        'flow-colon-seq': 'a: [b:c]\n',
        'flow-question': 'a: {? b}\n',
        'flow-multiline': 'a: [1,\n  2]\n',
        'flow-multiline-bad-indent': 'a: [1,\n2]\n',
        'plain-colon-inside': 'a: b:c\n',
        'plain-hash-nospace': 'a: b#c\n',
        'plain-starts-at': 'a: @x\n',
        'plain-starts-backtick': 'a: `x\n',
        'plain-starts-percent': 'a: %x\n',
        'plain-starts-dash': 'a: -x\n',
        'plain-starts-qmark': 'a: ?x\n',
        'plain-starts-colon': 'a: :x\n',
        'plain-multiline': 'a: b\n  c\n',
        'plain-multiline-comment': 'a: b\n  #c\n',
        'plain-trailing-spaces-fold': 'a: b  \n  c\n',
        'block-literal': 'a: |\n  x\n   y\n',
        'block-folded': 'a: >\n  x\n\n  y\n',
        'block-indent-indicator': 'a: |2\n   x\n',
        'block-keep': 'a: |+\n  x\n\nb: 1\n',
        'block-strip': 'a: |-\n  x\n',
        'block-less-indented': 'a: |\n    x\n  y\nb: 1\n',
        'block-leading-blank-more-indented': 'a: |\n     \n  x\n',
        'doc-end-marker': 'a: 1\n...\n',
        'two-docs': 'a: 1\n--- #c\nb: 2\n',
        'directive-yaml-12': '%YAML 1.2\n--- \na: 1\n',
        'directive-yaml-11': '%YAML 1.1\n--- \na: 1\n',
        'directive-yaml-20': '%YAML 2.0\n--- \na: 1\n',
        'directive-tag': '%TAG !e! tag:e.com,2000:\n--- \na: !e!x 1\n',
        'empty': '',
        'only-comment': '# c\n',
    })
    types = {
        'nan': '.nan', 'inf': '.inf', 'neg-inf': '-.inf', 'bigint': '1' + '0' * 400,
        'float-exp-nodot': '1e400', 'float-exp': '1.0e+400', 'octal': '017', 'octal-0o': '0o17',
        'hex': '0x1F', 'bin': '0b101', 'sexagesimal': '190:20:30', 'underscore': '1_000',
        'bool-yes': 'yes', 'bool-On': 'On', 'null-tilde': '~', 'date': '2001-12-14',
        'timestamp': '2001-12-14t21:59:43.10-05:00', 'binary': '!!binary aGVsbG8=',
        'str-tag': '!!str 1', 'python-tag': '!!python/tuple [1, 2]', 'local-tag': '!foo x',
        'verbatim-tag': '!<tag:yaml.org,2002:str> x', 'set': '!!set {a, b}',
        'omap': '!!omap [a: 1]', 'pairs': '!!pairs [a: 1, a: 2]',
    }
    for name, value in types.items():
        plants['type-' + name] = f'a: {value}\n'
    plants.update({
        'anchor-alias': 'a: &x 1\nb: *x\n',
        'merge-key': 'base: &b {x: 1}\nd:\n  <<: *b\n  y: 2\n',
        'merge-dup': 'base: &b {x: 1}\nd:\n  <<: *b\n  x: 2\n',
        'alias-as-key': 'a: &k b\n*k : c\n',
        'undefined-alias': 'a: *nope\n',
        'complex-key-seq': '? [a, b]\n: c\n',
        'complex-key-map': '? {a: 1}\n: c\n',
        'explicit-key': '? a\n: b\n',
        'duplicate-key': 'a: 1\na: 2\n',
        'duplicate-key-nested': 'a:\n  b: 1\n  b: 2\n',
        'duplicate-key-flow': 'a: {b: 1, b: 2}\n',
        'duplicate-key-int-float': '1: a\n1.0: b\n',
        'duplicate-key-bool-int': '1: a\ntrue: b\n',
        'key-trailing-spaces': 'a  : 1\n',
        'long-implicit-key': 'k' * 1100 + ': 1\n',
        'long-implicit-key-1020': 'k' * 1020 + ': 1\n',
        'deep-nesting-100': 'a: ' + '[' * 100 + ']' * 100 + '\n',
        'deep-block-500': ''.join('  ' * i + f'k{i}:\n' for i in range(500)) + '  ' * 500 + 'v\n',
        'seq-same-indent': 'a:\n- 1\n- 2\n',
        'bad-indent': 'a:\n  b: 1\n c: 2\n',
        'unclosed-dq': 'a: "x\n',
        'unclosed-flow': 'a: [1, 2\n',
        'null-key': ': x\n',
        'question-empty': '?\n: x\n',
        'unicode-key': 'ключ: значение\n',
        'emoji-key': '\U0001F600: x\n',
        'very-long-line': 'a: ' + 'x' * 200000 + '\n',
        'many-keys': ''.join(f'k{i}: {i}\n' for i in range(5000)),
    })
    return plants


#: The C loader ACCEPTS these and the pure loader refused them (talos-t98 evt 832). Ruled
#: accept-and-pin by argus-a202 (evt 1731): the index has parsed them with this loader since
#: 2026-08-09, so C4 makes the pruning contract agree with it; YAML 1.2 allows a tab as
#: separation there; the 2000-deep refusal was Python's recursion limit, not a rule. Each exact
#: C value is pinned, so a libyaml or PyYAML upgrade that moves one fails here by name.
DEEP_2000 = object()  # the pin for the 2000-deep plant: 2000 nested lists, the innermost empty
C_ACCEPTS = {
    'tab-after-colon': ('title:\tx\n', {'title': 'x'}),
    'tab-before-colon': ('title\t: x\n', {'title': 'x'}),
    'tab-after-value': ('title: x\t\n', {'title': 'x'}),
    'plain-tab': ('title: a\tb\n', {'title': 'a\tb'}),
    'tab-in-flow': ('a: [1,\t2]\n', {'a': [1, 2]}),
    'deep-nesting-2000': ('a: ' + '[' * 2000 + ']' * 2000 + '\n', DEEP_2000),
}

#: Refused under both bases (condition (a)). Every other plant parses to equal values (b).
BOTH_REFUSE = frozenset({
    'bad-indent', 'block-leading-blank-more-indented', 'block-less-indented', 'complex-key-map',
    'complex-key-seq', 'deep-block-500', 'directive-tag', 'directive-yaml-20', 'dq-U-out-of-range',
    'dq-invalid-escape-q', 'dq-raw-C0-01', 'dq-raw-C1-80', 'dq-raw-C1-9F', 'dq-raw-DEL', 'dq-raw-ESC',
    'dq-raw-FFFE', 'dq-raw-FFFF', 'dq-raw-NUL', 'dq-short-u', 'duplicate-key', 'duplicate-key-bool-int',
    'duplicate-key-flow', 'duplicate-key-int-float', 'duplicate-key-nested', 'empty', 'flow-empty-entry',
    'long-implicit-key', 'merge-dup', 'merge-key', 'null-key', 'only-comment', 'plain-C0-01',
    'plain-C1-80', 'plain-C1-9F', 'plain-CR', 'plain-DEL', 'plain-ESC', 'plain-FFFE', 'plain-FFFF',
    'plain-LS', 'plain-NEL', 'plain-NUL', 'plain-PS', 'plain-starts-at', 'plain-starts-backtick',
    'plain-starts-percent', 'sq-raw-C0-01', 'sq-raw-C1-80', 'sq-raw-C1-9F', 'sq-raw-DEL', 'sq-raw-ESC',
    'sq-raw-FFFE', 'sq-raw-FFFF', 'sq-raw-NUL', 'tab-after-dash', 'tab-in-block-scalar',
    'tab-indent-nested', 'two-docs', 'type-local-tag', 'type-python-tag', 'unclosed-dq', 'unclosed-flow',
    'undefined-alias',
})

#: The C loader refuses at the parse and the pure loader parsed: the lone-surrogate escapes and a
#: BOM before a key. Ruled accept-and-pin as reference cases by argus-a202 (evt 1726; evt 1732 for
#: a field the contract never validates, where the record, too, now FAILs where it passed): a lone
#: surrogate is not a Unicode scalar value, a BOM inside frontmatter is malformed, and the index's
#: loader already refuses both.
C_STRICTER = frozenset({'dq-lone-high-surrogate', 'dq-lone-low-surrogate', 'dq-surrogate-pair-escapes',
                        'bom-before-key'})


def _canon(value):
    """Type-tagged and NaN-aware, so 1, 1.0 and True, or two NaNs, compare as the loaders meant."""
    if isinstance(value, dict):
        return ('dict', tuple((_canon(k), _canon(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, tuple(_canon(v) for v in value))
    if isinstance(value, (set, frozenset)):
        return ('set', tuple(sorted(repr(_canon(v)) for v in value)))
    if isinstance(value, float) and value != value:
        return ('float', 'nan')
    return (type(value).__name__, repr(value))


def _nesting(value) -> int:
    """How many lists deep a chain of one-element lists ends in an empty one, walked without
    recursion (a recursive compare would hit Python's limit at this depth); -1 for any other shape."""
    depth = 0
    while isinstance(value, list):
        depth += 1
        if not value:
            return depth
        if len(value) != 1:
            return -1
        value = value[0]
    return -1


def _through_the_product(text: str, loader) -> tuple:
    """pruning_contract's own reader, parse_frontmatter_mapping, with only the loader chosen."""
    with patch.object(pc, '_UniqueKeyLoader', loader):
        try:
            return ('value', pc.parse_frontmatter_mapping(text))
        except pc.PruningContractError:
            return ('refused', None)


def _outcome(text: str) -> tuple:
    """(outcome, the strict loader's value when only it accepted)."""
    strict, pure = _through_the_product(text, pc._UniqueKeyLoader), _through_the_product(
        text, _PurePythonUniqueKeyLoader)
    if strict[0] == pure[0] == 'refused':
        return 'both-refuse', None
    if strict[0] == pure[0] == 'value':
        return ('equal' if _canon(strict[1]) == _canon(pure[1]) else 'BOTH ACCEPT, VALUES DIFFER'), None
    if strict[0] == 'refused':
        return 'c-stricter', None
    return 'c-accepts', strict[1]


def _is_pinned(name: str, value) -> bool:
    pin = C_ACCEPTS[name][1]
    if pin is DEEP_2000:
        return isinstance(value, dict) and list(value) == ['a'] and _nesting(value['a']) == 2000
    return _canon(value) == _canon(pin)


class AdversarialPlants(unittest.TestCase):
    """Every class ends in (a) refusal under both bases or (b) equal parsed values, except the named
    C-stricter plants and the six C-accepts plants pinned to their exact values (argus-a202, evt 1726
    and evt 1731). An UNNAMED plant where C accepts what pure refused, or where both accept with
    different values, is unsafe. Each outcome is pinned, so a libyaml or PyYAML upgrade that moves
    one fails here by name. On a box without libyaml the strict loader IS the pure one: the
    C-stricter plants parse equal and the C-accepts plants are refused by both."""

    def test_every_plant_ends_where_it_is_pinned(self):
        plants = _plants()
        self.assertEqual(185, len(plants), 'fixture premise: the plant set is whole')
        self.assertLessEqual(BOTH_REFUSE | C_STRICTER | set(C_ACCEPTS), set(plants), 'a pinned name is not planted')
        moved = []
        for name, text in plants.items():
            if name in C_ACCEPTS:
                want = 'c-accepts' if fast_yaml.USING_C_LOADER else 'both-refuse'
            elif name in C_STRICTER:
                want = 'c-stricter' if fast_yaml.USING_C_LOADER else 'equal'
            else:
                want = 'both-refuse' if name in BOTH_REFUSE else 'equal'
            got, value = _outcome(text)
            if got != want:
                moved.append(f'{name}: pinned {want}, now {got}')
            elif got == 'c-accepts' and not _is_pinned(name, value):
                moved.append(f'{name}: still accepted by the C loader, but its value moved from the pin')
        self.assertEqual([], moved)


# ── AC4 ──────────────────────────────────────────────────────────────────────────────────────
BEGIN = '`python3 vault/tools/tropo-boot-read-report.py --begin --agent <slug> --harness <actual-harness>`'
POINTER = ROOT/'.tropo/playbooks/agent-activation.playbook.md'
FAST_PATH = ROOT/'.tropo/boot-fast-path.md'
CANON = ROOT/'vault/playbooks/99341618.md'


class KernelPointer(unittest.TestCase):
    """The kernel pointer opens the read window, and nothing promises the retired recovery."""

    def test_pointer_names_the_begin_invocation(self):
        self.assertIn(BEGIN, POINTER.read_text(encoding='utf-8'))
        self.assertIn(BEGIN, FAST_PATH.read_text(encoding='utf-8'), 'the two no longer share one shape')

    def test_no_reread_and_no_recovery_promised(self):
        fast_path, canon = FAST_PATH.read_text(encoding='utf-8'), CANON.read_text(encoding='utf-8')
        for retired in ('Re-Read it after begin', 'NECESSARILY reads this fast-path before the window',
                        'one bounded recovery'):
            self.assertNotIn(retired, fast_path)
        for retired in ('bounded deterministic recovery', 'recovered packet'):
            self.assertNotIn(retired, canon)
        self.assertIn('never builds a packet', fast_path)
        self.assertIn('never builds a packet', canon)

    def test_derivations_fresh_on_root(self, root: Path = ROOT):
        spec = importlib.util.spec_from_file_location('tropo_validate_c4', TOOLS/'tropo-validate.py')
        validate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validate)
        findings, _passed, failed = validate.check_boot_derivation_fresh(root)
        self.assertEqual(0, failed, findings)


# ── argus-a202's RA4 ask inside C4's file: the withheld row fields are derived ──────────────
class WithheldRowFieldsAreDerived(unittest.TestCase):
    """The bounded view names every full-row field it drops, from the rows themselves, so a
    field the position reader adds (spec A: item_note, item_evidence, item_handle) is named
    withheld with no second edit."""

    FULL_ROW = {'item_id': 'r1', 'item_rank': 1, 'item_status': None, 'item_text': 'build C4',
                'item_why': None, 'item_depends_on': None, 'item_record': 'abcd0001',
                'item_basis': 'write-time:v=1;record=abcd0001', 'basis_now': 'agent:v=1;record=abcd0001',
                'basis_state': 'current', 'basis_changes': [], 'provenance': {'state': 'none recorded'},
                'record': {'read': 'ok'}, 'record_closed': False}

    def lean(self, *rows):
        return boot._lean_position({'outcome': 'found', 'rows': list(rows)}, 500)

    def test_todays_rows_withhold_the_two_basis_tokens(self):
        self.assertEqual(['item_basis', 'basis_now'], self.lean(self.FULL_ROW)['row_fields_withheld'])

    def test_a_field_the_reader_adds_is_named_withheld(self):
        extra = dict(self.FULL_ROW, item_note='a note', item_evidence='e', item_handle='agents/x.md')
        lean = self.lean(extra)
        self.assertEqual(['item_basis', 'basis_now', 'item_note', 'item_evidence', 'item_handle'],
                         lean['row_fields_withheld'])
        self.assertNotIn('item_handle', lean['rows'][0])


if __name__ == '__main__':
    unittest.main()
