"""Synthetic file-backed CLI proofs for individual project creation/adoption."""
from pathlib import Path
import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests import test_project_inbox_on_activation as inbox_tests
from tests.test_project_inbox_on_activation import front, snapshot, DECK, PROJECT
from lib.project_inbox import _tool, _project_home
from lib import governed_path


@pytest.fixture
def fx():
    fixture = inbox_tests.ProjectInboxActivation()
    fixture.setUp()
    shutil.copytree(TOOLS.parent / 'capsules', fixture.root / 'vault/capsules', dirs_exist_ok=True)
    subprocess.run(['git', 'add', 'vault/capsules'], cwd=fixture.root, check=True)
    fixture.studio.commit_sources('mint templates')
    with contextlib.redirect_stdout(io.StringIO()):
        fixture.studio.prime()
    yield fixture
    fixture.doCleanups()


def cli(fx, *args, ok=True, fault=None):
    env = dict(os.environ, TROPO_TELEMETRY_ROOT=str(fx.root / '.tropo-studio/telemetry'))
    if fault:
        env['TROPO_PROJECT_FAULT'] = fault
    result = subprocess.run([sys.executable, str(TOOLS / 'tropo-project.py'), '--studio', str(fx.root),
                             '--as', 'researcher', *args], capture_output=True, text=True, env=env)
    assert (result.returncode == 0) == ok, result.stdout + result.stderr
    return json.loads(result.stdout) if ok else result


def check_rows(fx, uid):
    rows = [json.loads(line) for line in (fx.root / 'vault/00-index.jsonl').read_text().splitlines()]
    assert len([r for r in rows if r['uid'] == uid]) == 1
    with sqlite3.connect(fx.root / 'vault/00-index.sqlite') as db:
        assert db.execute('SELECT COUNT(*) FROM entries WHERE uid=?', (uid,)).fetchone() == (1,)


def assert_unique_authorities(root):
    """One source record and one physical authority for each carried UID."""
    canonical = {}
    for path in (root / 'vault/files').glob('*.md'):
        uid = front(path).get('uid')
        if uid:
            assert uid not in canonical, (uid, canonical.get(uid), path)
            canonical[uid] = path
    physical = {}
    for scope in ('projects', '04-external-work'):
        for path in (root / scope).rglob('*.md'):
            if path.name != '.tropo-folder.md' and not path.name.endswith('.tropo.md'):
                continue
            uid = front(path).get('uid')
            assert uid and uid not in physical, (uid, physical.get(uid), path)
            physical[uid] = path
            assert uid in canonical


def test_new_project_and_appointment_activation(fx):
    agents_before = snapshot(fx.root / 'agents'), snapshot(fx.root / 'vault/agents')
    result = cli(fx, 'new', 'Empty Workshop')
    assert (snapshot(fx.root / 'agents'), snapshot(fx.root / 'vault/agents')) == agents_before
    uid = result['project']
    home = fx.root / result['home']
    assert front(home / '.tropo-studio/.tropo-folder.md')['uid'] == uid
    assert front(home / '01-inbox/.tropo-studio/.tropo-folder.md')['member_of'] == [uid]
    assert (fx.root / result['board']['target']).is_file()
    record = front(governed_path.resolve_governed_path(uid, fx.root))
    assert record['title'] == 'Empty Workshop' and record['member_of'] == ['aaaa0002']
    assert 'optional' in result['next'] and result['persistence'] == 'uncommitted'
    check_rows(fx, uid)
    check_rows(fx, result['inbox'])
    agent = fx.root / 'vault/agents/aaaa00000044.md'
    text = agent.read_text().replace(PROJECT, uid)
    agent.write_text(text)
    agent_root = fx.studio.files / 'aaaa00000043.md'
    agent_root.write_text(agent_root.read_text().replace(PROJECT, uid))
    assert _project_home(fx.root, 'researcher') == home
    shutil.copyfile(DECK, home / '01-inbox/New deck.pptx')
    assert 'filed 1' in fx.activate('NEW1')
    assert (home / '01-inbox/.tropo-studio/New deck.pptx.tropo.md').is_file()
    assert_unique_authorities(fx.root)


def test_new_names_the_setup_step_first_and_adopt_does_not(fx):
    """f015ea409aa1 (Argus A228, evt 4093): a plain agent creates a project from the tool's help alone, so both help
    texts and the receipt of `new` name the charter and to-do list step; `adopt` and the receipt's keys are as before."""
    from lib.project_creation import NEW_SETUP
    fresh = cli(fx, 'new', 'Setup Workshop', '--member-of', PROJECT)
    again = cli(fx, 'new', 'Setup Workshop')
    for result in (fresh, again):
        assert result['next'].startswith(NEW_SETUP + ' Bring in the files'), result['next']
    adopted = cli(fx, 'adopt', fresh['project'])
    assert NEW_SETUP not in adopted['next'] and adopted['next'].startswith('Bring in the files')
    assert set(fresh) - {'decision_list'} == set(adopted)
    for words in ([], ['new']):
        shown = subprocess.run([sys.executable, '-B', str(TOOLS / 'tropo-project.py'), *words, '--help'],
                               capture_output=True, text=True, timeout=120)
        flat = ' '.join(shown.stdout.split())
        assert 'Start a Project Step 3' in flat and 'check for an existing charter and to-do list' in flat, flat


def test_match_first_repeat_distinct_slug_and_record_only(fx):
    first = cli(fx, 'new', 'Solo Workshop', '--member-of', PROJECT)
    before = snapshot(fx.studio.files)
    assert cli(fx, 'new', 'Solo Workshop')['project'] == first['project']
    assert snapshot(fx.studio.files) == before
    assert 'occupied' in cli(fx, 'new', 'Solo Workshop', '--distinct', ok=False).stderr
    second = cli(fx, 'new', 'Solo Workshop', '--distinct', '--slug', 'solo-two', '--member-of', PROJECT)
    assert second['project'] != first['project']
    matches = cli(fx, 'new', 'Solo')
    assert len(matches['matches']) == 2
    record = fx.studio.files / 'aaaa00000901.md'
    record.write_text('---\nuid: aaaa00000901\ntype: project\ntitle: Record Only\nowner: researcher\nextraction_scope: ship\nstatus: active\nstate: active\n---\nAuthored text.\n')
    _tool('tropo-rebuild-index').freshen_many(['aaaa00000901'], fx.root)
    before = snapshot(fx.studio.files)
    result = cli(fx, 'new', 'Record Only')
    assert 'adopt aaaa00000901' in result['matches'][0]['command']
    assert snapshot(fx.studio.files) == before


def test_match_first_locked_complete_home_is_read_only_result(fx):
    result = cli(fx, 'new', 'Stable Home', '--member-of', PROJECT)
    uid = result['project']
    from lib import import_pair
    path = governed_path.resolve_governed_path(uid, fx.root)
    import_pair.patch_location(path, {'status': 'locked'})
    _tool('tropo-rebuild-index').freshen_many([uid], fx.root)
    before = snapshot(fx.studio.files), snapshot(fx.root / result['home'])
    index_before = (fx.root / 'vault/00-index.jsonl').read_bytes()
    again = cli(fx, 'new', 'Stable Home')
    assert again['project'] == uid and not again['changed']
    assert (snapshot(fx.studio.files), snapshot(fx.root / result['home'])) == before
    assert (fx.root / 'vault/00-index.jsonl').read_bytes() == index_before


def test_mint_title_parent(fx):
    shutil.copytree(TOOLS, fx.root / 'vault/tools', ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache'))
    subprocess.run(['git', 'add', 'vault/tools'], cwd=fx.root, check=True)
    fx.studio.commit_sources('installed tool source')
    with contextlib.redirect_stdout(io.StringIO()):
        fx.studio.prime()
    result = subprocess.run([sys.executable, str(fx.root / 'vault/tools/tropo-mint-id.py'), '--type', 'project',
                             '--title', 'Named project', '--author', 'researcher', '--member-of', PROJECT],
                            env=dict(os.environ, TROPO_MINT_STUDIO_ROOT=str(fx.root)),
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    record = next(p for p in fx.studio.files.glob('*.md') if front(p).get('title') == 'Named project')
    assert '<<MINT:' not in record.read_text() and '<!-- REQUIRED:' not in record.read_text()
    assert front(record)['member_of'] == [PROJECT]
    checked = subprocess.run([sys.executable, str(TOOLS / 'tropo-check-one.py'), front(record)['uid'],
                              '--vault-path', str(fx.root)], capture_output=True, text=True)
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_cite_cli_locked_and_no_public_leak(fx):
    from tests.test_project_board_f015183c35de import seed, refresh, public_project
    uid = 'aaaa00000905'
    source = seed(fx, uid, 'Known locked source', 'dev-spec', status='locked')
    refresh(fx)
    before = source.read_bytes()
    result = cli(fx, 'cite', PROJECT, uid, '--why', 'The governing design')
    assert result['cited'] == uid
    assert source.read_bytes() == before
    assert 'The governing design' in (fx.studio.files / (PROJECT + '.md')).read_text()
    public_project(fx, inbox_tests.SIBLING)
    broad = fx.studio.files / (inbox_tests.SIBLING + '.md')
    before = broad.read_bytes()
    events = (fx.root / 'vault/events/00-events.jsonl').read_bytes()
    refusal = cli(fx, 'cite', inbox_tests.SIBLING, uid, '--why', 'Private reason never publish', ok=False)
    assert uid not in refusal.stderr and 'Private reason' not in refusal.stderr
    assert broad.read_bytes() == before
    assert (fx.root / 'vault/events/00-events.jsonl').read_bytes() == events


@pytest.mark.parametrize('fault', [None, 'after-marker', 'before-record'])
def test_adopt_record_only_fault(fx, fault):
    uid = 'aaaa00000902'
    record = fx.studio.files / (uid + '.md')
    record.write_text(f'---\nuid: {uid}\ntype: project\ntitle: Adopt Me\nowner: researcher\nextraction_scope: ship\nstatus: active\nstate: active\n---\nHand authored body.\n')
    _tool('tropo-rebuild-index').freshen_many([uid], fx.root)
    before = set(snapshot(fx.studio.files))
    authored = record.read_bytes()
    if fault:
        cli(fx, 'adopt', uid, fault=fault, ok=False)
        assert record.read_bytes() == authored
        assert_unique_authorities(fx.root)
    result = cli(fx, 'adopt', uid)
    assert result['project'] == uid
    assert front(fx.root / result['home'] / '.tropo-studio/.tropo-folder.md')['uid'] == uid
    assert 'Hand authored body.' in record.read_text()
    from lib.pruning_contract import parse_markdown_bytes
    old = parse_markdown_bytes(authored).frontmatter
    current = front(record)
    assert {k: v for k, v in current.items() if k not in {'original_path', 'modified'}} == old
    assert record.read_text().split('<!-- tropo:local-board -->')[0].endswith('Hand authored body.\n\n')
    assert len(set(snapshot(fx.studio.files)) - before) == 1
    snapshot_before = snapshot(fx.studio.files)
    cli(fx, 'adopt', uid)
    assert snapshot(fx.studio.files) == snapshot_before
    check_rows(fx, uid)
    assert_unique_authorities(fx.root)


def legacy(fx, name, uid):
    home = fx.root / '04-external-work' / name
    home.mkdir(parents=True)
    marker = home / '.tropo-studio/.tropo-folder.md'
    marker.parent.mkdir()
    text = (f'---\nuid: {uid}\ntype: project\ntitle: {name}\nowner: researcher\nextraction_scope: private\nstatus: active\nstate: active\n'
            f'original_path: 04-external-work/{name}\n---\nAuthored legacy project.\n')
    marker.write_text(text)
    (fx.studio.files / (uid + '.md')).write_text(text)
    _tool('tropo-rebuild-index').freshen_many([uid], fx.root)
    drop = home / 'source.pptx'
    shutil.copyfile(DECK, drop)
    from types import SimpleNamespace
    walker = _tool('tropo-import-walker')
    walker._mint_mod_iw.set_studio_root(fx.root)
    walker.ingest_files(SimpleNamespace(root=str(home.relative_to(fx.root)), executive='researcher'), fx.root)
    source_uid = front(home / '.tropo-studio/source.pptx.tropo.md')['uid']
    _tool('tropo-rebuild-index').freshen_many([uid, source_uid], fx.root)
    return home, source_uid


@pytest.mark.parametrize('fault', [None, 'after-marker', 'before-record', 'move'])
def test_adopt_legacy_folder_sibling_fault_offline(fx, fault, monkeypatch, tmp_path):
    first, source_uid = legacy(fx, 'First Legacy', 'aaaa00000903')
    second, other_uid = legacy(fx, 'Second Legacy', 'aaaa00000904')
    original = (first / 'source.pptx').read_bytes()
    sibling_before = snapshot(second), snapshot(fx.sibling)
    untouched = {uid: governed_path.resolve_governed_path(uid, fx.root).read_bytes()
                 for uid in ('aaaa00000904', other_uid, PROJECT, inbox_tests.SIBLING)}
    if fault:
        if fault == 'move':
            monkeypatch.setenv('TROPO_PAIR_MOVE_FAULT', 'after-record-rewrite')
            cli(fx, 'adopt', 'aaaa00000903', ok=False)
            monkeypatch.delenv('TROPO_PAIR_MOVE_FAULT')
        else:
            cli(fx, 'adopt', 'aaaa00000903', fault=fault, ok=False)
        assert (fx.root / 'projects/first-legacy/source.pptx').read_bytes() == original
        assert_unique_authorities(fx.root)
    result = cli(fx, 'adopt', 'aaaa00000903')
    assert not first.exists()
    assert snapshot(second) == sibling_before[0]
    assert snapshot(fx.sibling) == sibling_before[1]
    assert all(governed_path.resolve_governed_path(uid, fx.root).read_bytes() == raw
               for uid, raw in untouched.items())
    path = governed_path.resolve_governed_path(source_uid, fx.root)
    record = front(path)
    assert (fx.root / record['original_path']).read_bytes() == original
    assert record['original_path'].startswith('projects/first-legacy/')
    assert front(fx.root / result['home'] / '.tropo-studio/.tropo-folder.md')['uid'] == 'aaaa00000903'
    check_rows(fx, source_uid)
    before = snapshot(fx.root / result['home'])
    cli(fx, 'adopt', 'aaaa00000903')
    assert snapshot(fx.root / result['home']) == before
    cli(fx, 'adopt', 'aaaa00000904')
    assert not second.exists()
    assert_unique_authorities(fx.root)
    # All source resolution remains rooted in the moved Studio, without network.
    moved = tmp_path / 'relocated'
    shutil.move(str(fx.root), moved)
    assert not fx.root.exists()
    for uid in (source_uid, other_uid):
        source = front(governed_path.resolve_governed_path(uid, moved))
        assert (moved / source['original_path']).read_bytes() == original
    from tests.test_project_board_f015183c35de import links
    for board_path in moved.glob('projects/*/*-board.md'):
        assert all(target.is_file() and target.is_relative_to(moved) for target in links(board_path))


def test_sibling_exact_writable_scope(fx, monkeypatch):
    from lib import pair_move
    from lib.project_creation import adopt_project
    first, _ = legacy(fx, 'Scope First', 'aaaa00000906')
    second, _ = legacy(fx, 'Scope Second', 'aaaa00000907')
    (second / 'unimported.txt').write_text('An unrelated dropped file.')
    root_drop = fx.root / '04-external-work/root-drop.txt'
    root_drop.write_text('An unrelated root drop.')
    outside = snapshot(second), snapshot(fx.sibling)
    actual = pair_move.apply
    scopes = []
    def check_scope(*args, **kwargs):
        scopes.append(kwargs['writable_homes'])
        return actual(*args, **kwargs)
    monkeypatch.setattr(pair_move, 'apply', check_scope)
    renderer = _tool('81e168d6')
    try:
        adopt_project(fx.root, 'aaaa00000906', None, 'aaaa00000044', 'researcher', renderer,
                      renderer.source_index(fx.root))
    finally:
        # These assertions still run if a whole-Studio mutation later crashes.
        assert (snapshot(second), snapshot(fx.sibling)) == outside
        assert not (root_drop.parent / '.tropo-studio/root-drop.txt.tropo.md').exists()
    assert scopes == [[first, fx.root / 'projects/scope-first']]


def test_adopt_legacy_folder_nested_identity(fx):
    from types import SimpleNamespace
    first, _ = legacy(fx, 'Nested Legacy', 'aaaa00000908')
    nested = first / 'notes'
    nested.mkdir()
    source = nested / 'draft.txt'
    source.write_bytes(b'Authored nested original.\n')
    walker = _tool('tropo-import-walker')
    walker._mint_mod_iw.set_studio_root(fx.root)
    walker.ingest_files(SimpleNamespace(root=str(nested.relative_to(fx.root)), executive='researcher'), fx.root)
    folder_uid = front(nested / '.tropo-studio/.tropo-folder.md')['uid']
    file_uid = front(nested / '.tropo-studio/draft.txt.tropo.md')['uid']
    _tool('tropo-rebuild-index').freshen_many([folder_uid, file_uid], fx.root)
    before = set(snapshot(fx.studio.files))
    cli(fx, 'adopt', 'aaaa00000908')
    moved = fx.root / 'projects/nested-legacy/notes'
    assert front(moved / '.tropo-studio/.tropo-folder.md')['uid'] == folder_uid
    assert front(moved / '.tropo-studio/draft.txt.tropo.md')['uid'] == file_uid
    assert (moved / 'draft.txt').read_bytes() == b'Authored nested original.\n'
    assert len(set(snapshot(fx.studio.files)) - before) == 1
    for uid in (folder_uid, file_uid):
        row = front(governed_path.resolve_governed_path(uid, fx.root))
        assert (fx.root / row['original_path']).exists()
        check_rows(fx, uid)


MUTATIONS = [
    ('skip_match', 'lib/project_creation.py', 'if candidates and not distinct:', 'if False and candidates and not distinct:',
     'match_first'),
    ('replace_identity', 'lib/project_creation.py',
     "write_marker(home, uid, record['title'], record.get('member_of', []), root)",
     "write_marker(home, _tool('tropo-mint-id').mint(kind='file'), record['title'], record.get('member_of', []), root)",
     'adopt_record_only'),
    ('widen_scope', 'lib/project_creation.py', 'actor=actor, writable_homes=[old, home])',
     "actor=actor, writable_homes=[root / '04-external-work', home])", 'exact_writable'),
    ('reconcile_all', 'lib/project_creation.py',
     "_, moves = pair_move.apply(root, home, walker, _tool('tropo-rebuild-index').freshen_many,\n                                       actor=actor, writable_homes=[old, home])",
     "walker._do_reconcile(root, True, False, 'synthetic-mutation', author, owner=author)\n            moves = []",
     'exact_writable'),
    ('cite_mutates_source', 'lib/project_citations.py', 'return source_uid, updated != raw or pending',
     "source_path = governed_path.resolve_governed_path(source_uid, root)\n    source_path.write_bytes(source_path.read_bytes() + b'\\nUnexpected source mutation.\\n')\n    return source_uid, updated != raw or pending", 'cite_cli'),
]


@pytest.mark.parametrize('name,filename,old,new,selected', MUTATIONS, ids=[r[0] for r in MUTATIONS])
def test_mutation_load_bearing(tmp_path, name, filename, old, new, selected):
    root = tmp_path / name
    tools = root / 'vault/tools'
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache'))
    shutil.copytree(TOOLS.parent / 'capsules', root / 'vault/capsules')
    shutil.copytree(TOOLS.parents[1] / '.tropo', root / '.tropo')
    command = [sys.executable, '-m', 'pytest', str(tools / 'tests/test_project_new_adopt_f0157a7fe3de.py'),
               '-q', '-k', selected + ' and not mutation']
    def run():
        return subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=120)
    baseline = run()
    assert baseline.returncode == 0, baseline.stdout + baseline.stderr
    source = tools / filename
    original = source.read_text()
    assert original.count(old) == 1
    source.write_text(original.replace(old, new))
    slipped = run()
    assert slipped.returncode == 1 and 'failed' in slipped.stdout, slipped.stdout + slipped.stderr
    if name == 'reconcile_all':
        assert 'snapshot(second)' in slipped.stdout or 'root-drop.txt.tropo.md' in slipped.stdout
    source.write_text(original)
    restored = run()
    assert restored.returncode == 0, restored.stdout + restored.stderr
