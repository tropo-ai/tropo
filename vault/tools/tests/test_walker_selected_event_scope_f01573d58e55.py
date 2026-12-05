"""Installed-compatible commands: preview one folder, apply only its approved event.

The runtime is copied into synthetic Studios; commands use the shipped relative
path and neither Git nor the source checkout's Studio configuration.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1]
SCOPE = 'folder:04-external-work/alpha'


@pytest.fixture
def studio(tmp_path):
    root = tmp_path / 'installed'
    (root / '.tropo-studio').mkdir(parents=True)
    (root / '.tropo').mkdir()
    (root / 'vault/files').mkdir(parents=True)
    shutil.copytree(TOOLS, root / 'vault/tools',
                    ignore=shutil.ignore_patterns('tests', '__pycache__', '*.pyc'))
    genesis = subprocess.run([sys.executable, 'vault/tools/tropo-mint-id.py', '--kind', 'studio'],
                             cwd=root, capture_output=True, text=True,
                             env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    assert genesis.returncode == 0, genesis.stderr
    (root / 'vault/files/abcd0001.md').write_text(
        '---\nuid: abcd0001\ntype: principal\nprincipal_class: human\nstatus: active\nstate: active\n---\n')
    for folder in ('alpha', 'beta'):
        target = root / '04-external-work' / folder
        target.mkdir(parents=True)
        (target / 'first.txt').write_text(folder)
        (target / 'second.txt').write_text(folder + ' second')
    return root


def run(root, *args, stdin=None):
    return subprocess.run([sys.executable, 'vault/tools/tropo-import-walker.py', *args],
                          cwd=root, input=stdin, capture_output=True, text=True,
                          env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})


def material(root):
    # Invocation telemetry is ordinary bookkeeping, separate from user material.
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and 'tools' not in p.relative_to(root).parts
            and 'tool-log' not in p.relative_to(root).parts}


def preview(root, scope=SCOPE):
    result = run(root, 'reconcile', '--scope', scope)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)['events']


@pytest.mark.parametrize('input_form', ['event', 'stdin'])
def test_documented_selected_event_commands(studio, input_form):
    before = material(studio)
    scan = run(studio, 'scan', '--scope', SCOPE)
    assert scan.returncode == 0 and 'beta' not in scan.stdout
    events = preview(studio)
    assert len(events) == 2
    assert material(studio) == before
    approved = events[0]
    payload = json.dumps(approved)
    args = ['apply', '--scope', SCOPE]
    if input_form == 'event':
        result = run(studio, *args, '--event', payload)
    else:
        result = run(studio, *args, stdin=payload)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['applied'] is True
    companions = list(studio.glob('04-external-work/*/.tropo-studio/*.tropo.md'))
    assert len(companions) == 1
    assert companions[0].name == approved['source_filename'] + '.tropo.md'
    assert companions[0].parent.parent.name == 'alpha'
    assert all(material(studio)[p] == raw for p, raw in before.items())
    assert len(preview(studio)) == 1  # the other in-scope event was not authorized


@pytest.mark.parametrize('input_form', ['event', 'stdin'])
def test_sibling_event_refused_before_writes(studio, input_form):
    sibling = preview(studio, 'folder:04-external-work/beta')[0]
    before = material(studio)
    payload = json.dumps(sibling)
    result = (run(studio, 'apply', '--scope', SCOPE, '--event', payload)
              if input_form == 'event' else run(studio, 'apply', '--scope', SCOPE, stdin=payload))
    assert result.returncode != 0
    assert 'scope' in result.stderr
    assert 'beta' not in result.stdout + result.stderr
    assert material(studio) == before


@pytest.mark.parametrize('category,confidence', [('judgment', .55), ('blocking', .4)])
def test_selected_judgment_and_blocking_remain_deferred(studio, category, confidence):
    event = preview(studio)[0]
    event.update(category=category, confidence=confidence)
    before = material(studio)
    result = run(studio, 'apply', '--scope', SCOPE, '--event', json.dumps(event))
    assert result.returncode != 0 and 'defer' in result.stderr
    assert material(studio) == before


def test_unscoped_apply_retains_original_behavior(studio):
    event = preview(studio, 'folder:04-external-work/beta')[0]
    result = run(studio, 'apply', '--event', json.dumps(event))
    assert result.returncode == 0, result.stderr
    assert (studio / '04-external-work/beta/.tropo-studio/first.txt.tropo.md').exists()


def test_unscoped_reconcile_is_whole_studio_control(studio):
    # a whole-Studio write is now asked for by name; an unscoped apply is refused (test_walker_scope)
    result = run(studio, 'reconcile', '--scope', 'full-studio', '--apply')
    assert result.returncode == 0, result.stderr
    assert (studio / '04-external-work/beta/.tropo-studio/first.txt.tropo.md').exists()


def test_apply_reuses_central_origin_guard(studio):
    event = preview(studio)[0]
    metadata = studio / '04-external-work/alpha/.tropo-studio'
    metadata.mkdir()
    (metadata / '.tropo-folder.md').write_text(
        '---\nuid: abcd1234\ntype: project\noriginal_path: 04-external-work/alpha\n---\n')
    (studio / 'vault/files/abcd1234.md').write_text(
        '---\nuid: abcd1234\ntype: project\noriginal_path: 04-external-work/beta\n---\n')
    before = material(studio)
    result = run(studio, 'apply', '--scope', SCOPE, '--event', json.dumps(event))
    assert result.returncode != 0 and 'unrelated origin' in result.stderr
    assert material(studio) == before


def test_apply_unsupported_scope_refuses_before_writes(studio):
    before = material(studio)
    result = run(studio, 'apply', '--scope', 'operation:abcd1234', '--event', '{}')
    assert result.returncode != 0 and 'Unsupported scope' in result.stderr
    assert material(studio) == before
