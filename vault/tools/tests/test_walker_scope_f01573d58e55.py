"""Folder scope at the public CLI; all material lives in synthetic Studios."""
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1]
WALKER = Path(os.environ.get('SCOPE_TEST_WALKER', TOOLS / 'tropo-import-walker.py'))


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and not p.is_symlink()}


def fixture(root):
    (root / '.tropo-studio').mkdir(parents=True)
    (root / 'vault/files').mkdir(parents=True)
    for folder in ('04-external-work/alpha', '04-external-work/beta', 'ordinary'):
        (root / folder).mkdir(parents=True)
        (root / folder / 'new.txt').write_text(folder)
    for i in range(22):
        (root / f'outside-{i}.txt').write_text('untouched')
    (root / 'vault/files/unrelated.md').write_text('unrelated record')
    return root


def cli(root, command, scope='folder:04-external-work/alpha', apply=False):
    args = [sys.executable, str(WALKER), '--studio-root', str(root), command]
    if scope is not None:
        args += ['--scope', scope]
    if apply:
        args += ['--apply', '--executive', 'test-owner', '--run-uid', 'test-scope']
    return subprocess.run(args, capture_output=True, text=True, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})


def test_regression(tmp_path):
    root = fixture(tmp_path / 'studio')
    before = snapshot(root)
    result = cli(root, 'reconcile', apply=True)
    assert result.returncode == 0, result.stderr
    after = snapshot(root)
    outside = [p for p in after if p.endswith('.tropo.md') and not p.startswith('04-external-work/alpha/')]
    print('Outside companions:', len(outside), outside)
    assert outside == []
    assert all(after[p] == data for p, data in before.items())
    assert (root / '04-external-work/alpha/.tropo-studio/new.txt.tropo.md').is_file()
    assert not (root / 'projects').exists()


@pytest.mark.parametrize('command', ['scan', 'reconcile'])
def test_preview(tmp_path, command):
    root = fixture(tmp_path / 'studio')
    before = snapshot(root)
    result = cli(root, command)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert 'beta' not in result.stdout and 'outside-' not in result.stdout
    assert 'alpha' in result.stdout
    assert snapshot(root) == before


@pytest.mark.parametrize('command', ['scan', 'reconcile'])
@pytest.mark.parametrize('scope,reason', [('project:alpha', 'scope'), ('folder:../escape', 'outside'),
    ('folder:.', 'root'), ('folder:.tropo-studio', 'metadata'), ('folder:missing', 'missing'),
    ('folder:linked', 'symlink'), ('folder:linked/child', 'symlink'),
    ('folder:/outside', 'outside'), ('folder:04-external-work/alpha', 'mount')])
def test_refuse(tmp_path, command, scope, reason):
    root = fixture(tmp_path / 'studio')
    (root / 'linked').symlink_to(root / '04-external-work/alpha', target_is_directory=True)
    if reason == 'mount':
        p = root / '04-external-work/alpha/.tropo-studio'
        p.mkdir()
        (p / '.tropo-mount.json').write_text('{}')
    before = snapshot(root)
    result = cli(root, command, scope, apply=command == 'reconcile')
    assert result.returncode != 0
    assert reason in result.stderr.lower()
    assert snapshot(root) == before


def test_ordinary_folder(tmp_path):
    root = fixture(tmp_path / 'studio')
    marker = root / 'ordinary/.tropo-studio/.tropo-folder.md'
    marker.parent.mkdir()
    marker.write_text('---\nuid: abcd1234\ntype: project\noriginal_path: ordinary\n---\n')
    result = cli(root, 'reconcile', 'folder:ordinary', apply=True)
    assert result.returncode == 0, result.stderr
    assert (marker.parent / 'new.txt.tropo.md').exists()
    assert not (root / 'projects').exists()


def test_regression_existing_sibling_governance_unchanged(tmp_path):
    root = fixture(tmp_path / 'studio')
    beta = root / '04-external-work/beta/.tropo-studio'
    beta.mkdir()
    (beta / '.tropo-folder.md').write_text('---\nuid: abcd1234\ntype: project\noriginal_path: 04-external-work/beta\n---\n')
    (beta / 'new.txt.tropo.md').write_text('---\nuid: abcd5678\nsource_hash: stale\nhash_function: sha256\n---\n')
    (root / 'vault/files/abcd1234.md').write_text('unrelated folder mirror')
    (root / 'vault/files/abcd5678.md').write_text('unrelated source record')
    before = snapshot(root)
    result = cli(root, 'reconcile', apply=True)
    assert result.returncode == 0, result.stderr
    after = snapshot(root)
    assert all(after[p] == raw for p, raw in before.items())
    assert 'beta' not in result.stdout


def test_apply_without_a_scope_is_refused_and_writes_nothing(tmp_path):
    root = fixture(tmp_path / 'studio')
    before = snapshot(root)
    result = cli(root, 'reconcile', None, apply=True)
    assert result.returncode != 0, result.stdout
    assert '--scope full-studio' in result.stderr and '--scope folder:' in result.stderr, result.stderr
    assert 'nothing was written' in result.stderr
    assert snapshot(root) == before
    preview = cli(root, 'reconcile', None)
    assert preview.returncode == 0, preview.stderr
    assert snapshot(root) == before, 'an unscoped preview still previews the whole Studio and writes nothing'


@pytest.mark.parametrize('apply', [True, False])
def test_an_empty_scope_is_not_a_choice(tmp_path, apply):
    root = fixture(tmp_path / 'studio')
    before = snapshot(root)
    result = cli(root, 'reconcile', '', apply=apply)
    assert result.returncode != 0 and 'Unsupported scope' in result.stderr, result.stdout + result.stderr
    assert snapshot(root) == before


def test_apply_with_the_deliberate_full_studio_scope_still_writes_everywhere(tmp_path):
    root = fixture(tmp_path / 'studio')
    result = cli(root, 'reconcile', 'full-studio', apply=True)
    assert result.returncode == 0, result.stderr
    assert (root / '04-external-work/alpha/.tropo-studio/new.txt.tropo.md').is_file()
    assert (root / '04-external-work/beta/.tropo-studio/new.txt.tropo.md').is_file()


def test_refuse_registered_mount_without_anchor(tmp_path):
    root = fixture(tmp_path / 'studio')
    (root / '.tropo-studio/folder-mounts.json').write_text(json.dumps({
        'schema_version': 2, 'mounts': {'abcd1234': {'path': str(root / '04-external-work/alpha')}}}))
    before = snapshot(root)
    result = cli(root, 'reconcile', apply=True)
    assert result.returncode != 0 and 'registered mount' in result.stderr
    assert snapshot(root) == before


@pytest.mark.parametrize('command', ['scan', 'reconcile'])
def test_default(tmp_path, command):
    root = fixture(tmp_path / 'studio')
    a = json.loads(cli(root, command, None).stdout)
    b = json.loads(cli(root, command, 'full-studio').stdout)
    a.pop('duration_ms', None)
    b.pop('duration_ms', None)
    assert a == b


@pytest.mark.parametrize('kind', ['metadata-link', 'mirror-origin', 'nested-mount'])
def test_refuse_before_any_source_write(tmp_path, kind):
    root = fixture(tmp_path / 'studio')
    alpha = root / '04-external-work/alpha'
    meta = alpha / '.tropo-studio'
    if kind == 'metadata-link':
        meta.symlink_to(root / '.tropo-studio', target_is_directory=True)
    elif kind == 'mirror-origin':
        meta.mkdir()
        (meta / '.tropo-folder.md').write_text('---\nuid: abcd1234\ntype: project\noriginal_path: 04-external-work/alpha\n---\n')
        (root / 'vault/files/abcd1234.md').write_text('---\nuid: abcd1234\ntype: project\noriginal_path: 04-external-work/beta\n---\n')
    else:
        nested = alpha / 'nested'
        nested.mkdir()
        (nested / 'new.txt').write_text('mounted file')
        (nested / '.tropo-studio').mkdir()
        (nested / '.tropo-studio/.tropo-mount.json').write_text('{}')
    before = snapshot(root)
    result = cli(root, 'reconcile', apply=True)
    assert result.returncode != 0
    after = snapshot(root)
    # The existing index lock retains its pid; it is bookkeeping, not user data.
    after.pop('.tropo-studio/locks/index-write.lock', None)
    assert after == before


def isolated_walker(tmp_path, text):
    tools = tmp_path / 'tools'
    tools.mkdir()
    for path in TOOLS.iterdir():
        if path.name != 'tropo-import-walker.py':
            (tools / path.name).symlink_to(path, target_is_directory=path.is_dir())
    walker = tools / 'tropo-import-walker.py'
    walker.write_text(text)
    return walker


@pytest.mark.parametrize('slip', ['unknown', 'apply-scope', 'external-pass', 'apply-recheck'])
def test_mutation(tmp_path, monkeypatch, slip):
    """Person-sized slips run as real CLI programs in disposable tool directories."""
    global WALKER
    text = (TOOLS / 'tropo-import-walker.py').read_text()
    if slip == 'unknown':
        old = "raise SystemExit('Unsupported scope; use full-studio or folder:<studio-relative path>')"
        new = 'return None'
    elif slip == 'apply-scope':
        old = "owner=owner, scope=scope)"
        new = "owner=owner, scope=None)"
        # Only cmd_reconcile's dispatch, not _apply_event's, drops the selection.
        text = text.replace(old, new, 1)
        old = new
    elif slip == 'external-pass':
        old = '_detect_deltas_in_ungoverned_folders(studio_root, patterns, events, scan_root=scope.folder)'
        new = '_detect_deltas_in_ungoverned_folders(studio_root, patterns, events)'
    else:
        # A stale/tampered proposal arriving at the write boundary must fail even
        # though detection and the batch preflight saw an in-scope source.
        anchor = "    action = event.get('action')\n"
        injection = "    event['path'] = '04-external-work/beta/new.txt'\n    event['folder_path'] = '04-external-work/beta'\n"
        assert text.count(anchor) == 1
        text = text.replace(anchor, injection + anchor)
        safe = isolated_walker(tmp_path, text)
        monkeypatch.setattr(sys.modules[__name__], 'WALKER', safe)
        root = fixture(tmp_path / 'safe-studio')
        before = snapshot(root)
        result = cli(root, 'reconcile', apply=True)
        assert not (root / '04-external-work/beta/.tropo-studio').exists()
        assert all(snapshot(root)[p] == data for p, data in before.items())
        old = '        if scope:\n            scope.check_event(event)\n        if action =='
        new = '        if action =='
    if slip != 'apply-scope':
        assert text.count(old) == 1
        text = text.replace(old, new)
    mutant_home = tmp_path / 'mutant'
    mutant_home.mkdir()
    mutant = isolated_walker(mutant_home, text)
    monkeypatch.setattr(sys.modules[__name__], 'WALKER', mutant)
    root = fixture(tmp_path / 'mutant-studio')
    result = cli(root, 'reconcile', 'bad:scope' if slip == 'unknown' else 'folder:04-external-work/alpha', apply=True)
    if slip == 'external-pass':
        # Batch preflight is defense in depth: the slip kills successful AC1,
        # while still preventing the newly proposed outside write.
        assert result.returncode != 0
    else:
        assert (root / '04-external-work/beta/.tropo-studio/new.txt.tropo.md').exists(), result.stderr


@pytest.mark.parametrize('command,apply', [('scan', False), ('reconcile', False), ('reconcile', True)])
def test_default_against_prefix_implementation(tmp_path, command, apply):
    """Compare actual public entry points to the pinned pre-change walker.

    Fix UID/time inputs, then normalize only PID and index transaction timestamps.
    The same Studio pathname and source mtimes are used for both executions.
    """
    base = subprocess.run(['git', 'show', '67eeb39a6:vault/tools/tropo-import-walker.py'],
                          cwd=TOOLS, capture_output=True, text=True, check=True).stdout
    baseline = isolated_walker(tmp_path, base)
    driver = tmp_path / 'driver.py'
    driver.write_text("""import itertools, runpy, sys
from pathlib import Path
walker = sys.argv.pop(1)
sys.path.insert(0, str(Path(walker).parent))
ns = runpy.run_path(walker, run_name='scope_default_comparison')
g = ns['main'].__globals__
ids = itertools.count(1)
g['generate_uid'] = lambda: 'abcd%08x' % next(ids)
g['now_iso'] = lambda: '2026-12-01T00:00:00+00:00'
g['now_date'] = lambda: '2026-12-01'
g['main']()
""")
    root = tmp_path / 'studio'
    outcomes = []
    for walker in (baseline, TOOLS / 'tropo-import-walker.py'):
        fixture(root)
        for p in root.rglob('*'):
            if p.is_file():
                os.utime(p, (1700000000, 1700000000))
        args = [sys.executable, str(driver), str(walker), '--studio-root', str(root), command]
        if apply:
            args += ['--apply', '--executive', 'test-owner', '--run-uid', 'same-run']
            if walker != baseline:  # the current walker is asked for the whole Studio by name
                args += ['--scope', 'full-studio']
        result = subprocess.run(args, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        payload.pop('duration_ms', None)
        tree = snapshot(root)
        # f0152da71fdf adds the plain content digest at pair creation. Verify
        # that sole intentional addition against the source before comparing
        # all of the prior scope/default behavior to the pinned implementation.
        import hashlib
        import yaml
        for path, raw in list(tree.items()):
            if raw.startswith(b'---\n') and b'\ncontent_sha256:' in raw:
                front = yaml.safe_load(raw.split(b'---', 2)[1])
                source = root / front['original_path']
                assert front['content_sha256'] == hashlib.sha256(source.read_bytes()).hexdigest()
                tree[path] = re.sub(rb'^content_sha256: [0-9a-f]{64}\n', b'', raw, flags=re.MULTILINE)
        def stable(raw):
            raw = re.sub(rb'pid: \d+', b'pid: PID', raw)
            return re.sub(rb'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)', b'TIMESTAMP', raw)
        outcomes.append((payload, {p: stable(raw) for p, raw in tree.items()}))
        shutil.rmtree(root)
    assert outcomes[0] == outcomes[1]
