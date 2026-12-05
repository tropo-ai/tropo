"""Non-author HOLD reproductions: refusal must leave a usable selected folder."""
import shutil
import contextlib
import io
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_project_new_adopt_f0157a7fe3de import fx, cli, legacy, front, snapshot, _tool, governed_path
from tests.test_project_new_adopt_f0157a7fe3de import TOOLS


@pytest.mark.parametrize('case', ['finder_duplicate', 'missing_companion', 'sibling_copy'])
def test_hold_preflight_refuses_before_move_and_retry_progresses(fx, case):
    home, source_uid = legacy(fx, 'Held Project', 'aaaa00000931')
    companion = home / '.tropo-studio/source.pptx.tropo.md'
    saved = companion.read_bytes()
    if case == 'missing_companion':
        companion.unlink()
        problem = companion
    else:
        source = home / 'source.pptx'
        if case == 'sibling_copy':
            sibling, _ = legacy(fx, 'Other Project', 'aaaa00000932')
            source = sibling / 'source.pptx'
        problem = home / 'source copy.pptx'
        shutil.copyfile(source, problem)
    before = snapshot(home), snapshot(fx.studio.files)
    refusal = cli(fx, 'adopt', 'aaaa00000931', ok=False)
    assert home.is_dir() and not (fx.root / 'projects/held-project').exists()
    assert (snapshot(home), snapshot(fx.studio.files)) == before
    assert problem.name in refusal.stderr
    if case == 'missing_companion':
        assert 'restore' in refusal.stderr.lower()
        companion.write_bytes(saved)
    else:
        assert 'create-sidecar' in refusal.stderr
        # Person deliberately governs this copy, following the exact tool cure.
        from types import SimpleNamespace
        walker = _tool('tropo-import-walker')
        walker._mint_mod_iw.set_studio_root(fx.root)
        walker.cmd_create_sidecar(SimpleNamespace(source=str(problem), executive='researcher',
                                   owner='researcher', run_uid=None), fx.root)
    before_adopt = {front(p)['uid'] for p in fx.studio.files.glob('*.md')}
    result = cli(fx, 'adopt', 'aaaa00000931')
    assert result['project'] == 'aaaa00000931'
    assert not home.exists()
    assert any(source_uid in move for move in result['moves'])
    assert {front(p)['uid'] for p in fx.studio.files.glob('*.md')} - before_adopt == {result['inbox']}
    assert (fx.root / front(governed_path.resolve_governed_path(source_uid, fx.root))['original_path']).is_file()


def test_hold_missing_both_homes_names_custom_resume_without_writes(fx):
    home, uid = legacy(fx, 'Custom Project', 'aaaa00000933')
    cli(fx, 'adopt', 'aaaa00000933', '--slug', 'custom-home', fault='after-marker', ok=False)
    before = snapshot(fx.studio.files)
    refusal = cli(fx, 'adopt', 'aaaa00000933', ok=False)
    assert '--slug custom-home' in refusal.stderr
    assert snapshot(fx.studio.files) == before
    cli(fx, 'adopt', 'aaaa00000933', '--slug', 'custom-home')
    assert front(governed_path.resolve_governed_path(uid, fx.root))['availability'] == 'available'


@pytest.mark.parametrize('fields', [{'status': 'locked'}, {'state': 'archived'}, {'mount_uid': 'aaaa00000999'}])
def test_hold_editability_no_write(fx, fields):
    from tests.test_project_board_f015183c35de import seed
    path = seed(fx, 'aaaa00000934', 'Not adoptable', 'project', parents=[], **fields)
    before = snapshot(fx.studio.files), snapshot(fx.root / 'projects')
    cli(fx, 'adopt', 'aaaa00000934', ok=False)
    assert (snapshot(fx.studio.files), snapshot(fx.root / 'projects')) == before


def test_hold_stale_import_index_refreshes_only_selected_sources(fx):
    from types import SimpleNamespace
    from lib import import_pair
    home, _ = legacy(fx, 'Fresh Import', 'aaaa00000935')
    source = home / 'new.txt'
    source.write_text('A newly imported selected source.')
    walker = _tool('tropo-import-walker')
    walker._mint_mod_iw.set_studio_root(fx.root)
    walker.cmd_create_sidecar(SimpleNamespace(source=str(source), executive='researcher',
                               owner='researcher', run_uid=None), fx.root)
    uid = front(home / '.tropo-studio/new.txt.tropo.md')['uid']
    result = cli(fx, 'adopt', 'aaaa00000935')
    assert result['project'] == 'aaaa00000935'
    assert (fx.root / front(governed_path.resolve_governed_path(uid, fx.root))['original_path']).read_text() == 'A newly imported selected source.'


def signed_humans(fx):
    from tests.test_b4a_audience_integration import _install_on_disk, _group, _claim
    from tests.test_project_board_f015183c35de import seed
    alice, bob = 'aaaa00000941', 'aaaa00000942'
    seed(fx, alice, 'Alice', 'principal', parents=[], name='alice', principal_class='human', extraction_scope='ship')
    seed(fx, bob, 'Bob', 'principal', parents=[], name='bob', principal_class='human', extraction_scope='ship')
    _tool('tropo-rebuild-index').freshen_many([alice, bob], fx.root)
    _install_on_disk(fx.root, [_group('deadbeef', 'private', members=[alice], owner=alice)],
                     [_claim(alice), _claim(bob)], private_uid='deadbeef')
    return alice, bob


def test_hold_signed_human_exact_scope_and_no_sibling_refresh(fx, monkeypatch):
    from lib import pair_move
    from lib.project_creation import adopt_project
    home, uid = legacy(fx, 'Signed Project', 'aaaa00000943')
    sibling, _ = legacy(fx, 'Private Sibling', 'aaaa00000944')
    (sibling / 'unimported.txt').write_text('Must not be governed by another adoption.')
    (fx.root / '04-external-work/root-drop.txt').write_text('Do not ingest.')
    before = snapshot(sibling)
    alice, bob = signed_humans(fx)
    actual = pair_move.apply
    observed = []
    def guarded(*args, **kwargs):
        observed.append((kwargs['actor'], kwargs['writable_homes']))
        return actual(*args, **kwargs)
    monkeypatch.setattr(pair_move, 'apply', guarded)
    renderer = _tool('81e168d6')
    adopt_project(fx.root, 'aaaa00000943', None, alice, 'alice', renderer, renderer.source_index(fx.root))
    assert observed == [(alice, [home, fx.root / 'projects/signed-project'])]
    assert snapshot(sibling) == before
    assert not (fx.root / '04-external-work/.tropo-studio/root-drop.txt.tropo.md').exists()


def test_hold_visibility_precedes_editability(fx):
    from tests.test_project_board_f015183c35de import seed
    from lib import import_pair
    uid = 'aaaa00000945'
    path = seed(fx, uid, 'Hidden project', 'project', parents=[], status='locked')
    alice, bob = signed_humans(fx)
    errors = []
    for fields in ({'status': 'locked'}, {'status': 'active', 'state': 'archived'},
                   {'state': 'active', 'mount_uid': 'aaaa00000999'}):
        import_pair.patch_location(path, fields)
        before = snapshot(fx.studio.files), snapshot(fx.root / 'projects')
        result = subprocess.run([sys.executable, str(TOOLS / 'tropo-project.py'), '--studio', str(fx.root),
                                 '--as', bob, 'adopt', uid], capture_output=True, text=True)
        assert result.returncode == 1
        errors.append(result.stderr)
        assert (snapshot(fx.studio.files), snapshot(fx.root / 'projects')) == before
    assert len(set(errors)) == 1
    assert 'locked' not in errors[0] and 'archived' not in errors[0] and uid not in errors[0]


def test_hold_already_homed_collision_names_actual_cure(fx):
    from lib import import_pair
    result = cli(fx, 'new', 'Occupied Home')
    marker = fx.root / result['home'] / '.tropo-studio/.tropo-folder.md'
    import_pair.patch_location(marker, {'uid': 'aaaa00000999'})
    refusal = cli(fx, 'adopt', result['project'], '--slug', 'different-home', ok=False)
    assert '--slug does not relocate' in refusal.stderr
    assert 'choose another' not in refusal.stderr
    assert not (fx.root / 'projects/different-home').exists()


def test_hold_ignored_governed_original_refuses_before_rename(fx):
    home, uid = legacy(fx, 'Ignored Original', 'aaaa00000946')
    ignore = fx.root / '.tropoignore'
    ignore.write_text('source.pptx\n')
    before = snapshot(home), snapshot(fx.studio.files)
    refusal = cli(fx, 'adopt', 'aaaa00000946', ok=False)
    assert 'source.pptx' in refusal.stderr and 'ignore rule' in refusal.stderr
    assert (snapshot(home), snapshot(fx.studio.files)) == before
    ignore.write_text('')
    cli(fx, 'adopt', 'aaaa00000946')
    assert (fx.root / front(governed_path.resolve_governed_path(uid, fx.root))['original_path']).is_file()


@pytest.mark.parametrize('name,old,new,selected', [
    ('omit_editability', '    require_editable_work_source(record, path, root)\n', '', 'editability_no_write'),
    ('human_slug_as_permission', 'actor=actor, writable_homes=[old, home])',
     'actor=author, writable_homes=[old, home])', 'signed_human'),
    ('signed_widen_scope', 'actor=actor, writable_homes=[old, home])',
     "actor=actor, writable_homes=[root / '04-external-work', home])", 'signed_human'),
])
def test_hold_mutation(tmp_path, name, old, new, selected):
    root = tmp_path / name
    tools = root / 'vault/tools'
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns('__pycache__', '.pytest_cache'))
    shutil.copytree(TOOLS.parent / 'capsules', root / 'vault/capsules')
    shutil.copytree(TOOLS.parents[1] / '.tropo', root / '.tropo')
    command = [sys.executable, '-m', 'pytest', str(tools / 'tests/test_project_adoption_hold_f0157a7fe3de.py'),
               '-q', '-k', selected + ' and not mutation']
    def run():
        return subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=120)
    baseline = run()
    assert baseline.returncode == 0, baseline.stdout + baseline.stderr
    path = tools / 'lib/project_creation.py'
    original = path.read_text()
    assert original.count(old) == 1
    path.write_text(original.replace(old, new))
    slipped = run()
    assert slipped.returncode == 1 and 'failed' in slipped.stdout, slipped.stdout + slipped.stderr
    path.write_text(original)
    restored = run()
    assert restored.returncode == 0, restored.stdout + restored.stderr
