#!/usr/bin/env python3
"""C6 mutation harness (f0156e8eb805 / f015c29b022c).

Copies vault/tools to a throwaway directory, applies ONE named mutation to the
copied sources, runs ONE named test from the copy, prints the failing assertion
or traceback, and exits with that test's verdict. Each control must turn its AC
red FOR THE STATED REASON (an import error or fixture failure is not a verdict).

Mutations (the five of f015c29b022c):
  capture-reads-resolver      capture re-reads projection._resolver (AC1 red)
  standalone-when-no-resolver accessor answers standalone when resolver is None (AC2 red)
  delivery-from-chunk-mapping record_boot_delivery back on chunk_mapping (AC3 red, delivered)
  recheck-reads-resolver      re-check reads refreshed._resolver.revision (AC3 red)
  delivery-reads-resolver     ensure_boot_delivery reads _resolver.revision (AC4 file check red)
"""
import argparse, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]

MUTATIONS = {
    'capture-reads-resolver': (
        'lib/orient_boot_current.py',
        '    try:\n        authority = projection.authority_revision()\n    except Exception:\n        raise ValueError(\'current authority unavailable\')',
        '    resolver = projection._resolver\n    if resolver is None:\n        raise ValueError(\'current authority unavailable\')\n    authority = str(resolver.revision)'),
    'standalone-when-no-resolver': (
        'lib/viewer_projection.py',
        '        if self._resolver is not None:\n            return str(self._resolver.revision)\n        if self._standalone_root is not None:\n            return "standalone"',
        '        if self._resolver is not None:\n            return str(self._resolver.revision)\n        if self._resolver is None:\n            return "standalone"'),
    'delivery-from-chunk-mapping': (
        'lib/orient_boot_current.py',
        "        authority_revision=boot['authority_revision'],",
        "        authority_revision=(ev.get('chunk_mapping') or {}).get('authority_revision'),"),
    'recheck-reads-resolver': (
        'lib/orient_boot_current.py',
        '    if refreshed.authority_revision() != authority:',
        '    if str(refreshed._resolver.revision) != authority:'),
    # Re-anchored 2026-09-29 by argus-a204: C4 (dcf8c2bc5, talos T98) moved this read out of
    # a nested block, so the old 20-space anchor matched nothing and the AC4 control could not
    # run. The line either side keeps the anchor unique (the capture read at :375 has the same
    # indentation); the mutation itself is unchanged.
    'delivery-reads-resolver': (
        'lib/orient_boot_current.py',
        '        projection = vp.ViewerProjection.from_repo_root(root)\n        authority = projection.authority_revision()\n        inventory = capture_inventory(',
        '        projection = vp.ViewerProjection.from_repo_root(root)\n        authority = str(projection._resolver.revision) if projection._resolver else None\n        inventory = capture_inventory('),
}


def stage(root: Path) -> Path:
    """A self-contained Studio layout; no imports from the source checkout."""
    copy = root / 'vault' / 'tools'
    ignore = shutil.ignore_patterns('__pycache__', '.pytest_cache')
    shutil.copytree(TOOLS, copy, ignore=ignore)
    shutil.copytree(TOOLS.parent / 'capsules', copy.parent / 'capsules', ignore=ignore)
    shutil.copytree(TOOLS.parents[1] / '.tropo' / 'scripts',
                    root / '.tropo' / 'scripts', ignore=ignore)
    (root / 'STUDIO.md').write_text('# C6 isolated mutation fixture\n')
    return copy


def run_test(copy: Path, test: str):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('GIT_', 'TROPO_', 'CLAUDE_ENV_'))}
    env['PYTHONPATH'] = str(copy.parents[1])
    try:
        return subprocess.run([sys.executable, '-B', '-m', 'unittest', test, '-v'],
                              cwd=copy, capture_output=True, text=True,
                              timeout=600, env=env)
    except subprocess.TimeoutExpired:
        return None


def verdict(result) -> str:
    if result is None:
        return 'TIMEOUT'
    out = result.stdout + result.stderr
    runs = re.findall(r'^Ran (\d+) tests? in ', out, re.MULTILINE)
    if not runs or int(runs[-1]) == 0:
        return 'NO TESTS'
    summaries = re.findall(r'^(?:OK(?: \([^\n]*\))?|FAILED \([^\n]*\))$',
                           out, re.MULTILINE)
    if not summaries:
        return 'INDETERMINATE'
    summary = summaries[-1]
    counts = dict((k, int(v)) for k, v in re.findall(r'(\w+)=(\d+)', summary))
    if counts.get('errors', 0) or counts.get('skipped', 0):
        return 'ERROR OR SKIP (not an assertion verdict)'
    if result.returncode == 0 and summary == 'OK':
        return 'passed'
    if result.returncode == 1 and summary.startswith('FAILED (') and counts.get('failures', 0):
        return 'FAILED BY ASSERTION'
    return 'INDETERMINATE'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--mutation', required=True, choices=sorted(MUTATIONS))
    parser.add_argument('--test', required=True)
    args = parser.parse_args()

    target, old, new = MUTATIONS[args.mutation]
    with tempfile.TemporaryDirectory(prefix='mutate-c6-') as tmp:
        copy = stage(Path(tmp))
        baseline = run_test(copy, args.test)
        baseline_verdict = verdict(baseline)
        print(f'Unmutated staged baseline: {baseline_verdict}')
        if baseline_verdict != 'passed':
            if baseline is not None:
                print(baseline.stdout + baseline.stderr)
            print('CONTROL NOT RUN: its staged baseline is not green')
            return 3
        path = copy / target
        text = path.read_text()
        if text.count(old) != 1:
            print(f'MUTATION ANCHOR WRONG: {target} matches {text.count(old)}x (need exactly 1)')
            return 3
        path.write_text(text.replace(old, new))
        result = run_test(copy, args.test)
        outcome = verdict(result)
        if result is not None:
            print(result.stdout + result.stderr)
        print(f'{args.mutation} -> {args.test.split(".")[-1]}: {outcome}')
        return 1 if outcome == 'FAILED BY ASSERTION' else 0 if outcome == 'passed' else 3


if __name__ == '__main__':
    raise SystemExit(main())
