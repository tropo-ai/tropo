#!/usr/bin/env python3
"""f0158eb7bc6f step 2 — the mutation control for the retire line's scratch_receipt.

Each mutation is one of the controls Argus A196 named in event 1512, or the task's own:
  - the shared reader loses its worktree pass (the task's control);
  - cmd_retire lets a capture failure escape (condition 2: a full disk must not stop a close);
  - generation tags match anywhere in a path (condition 3's pair);
  - one reader turns key-sensitive (condition 5 as corrected: a strict key-set check);
  - orient uses a receipt without checking its sha (condition 6);
  - the pre-append module imports subprocess (condition 4: the extended t46 guard).
Each must turn exactly its named test RED by an ASSERTION (a red by crash or timeout counts
as a miss). The unmutated copy must be green first, so every red is the mutation's own.

    python3 -B vault/tools/tests/mutate_scratch_receipt_f0158ebfa5d0.py [workdir]

Works on a throwaway copy of vault/tools (without the test tree, plus the two test files);
the real tree is never edited. Exit 0 only when the baseline is green and every mutation is
caught by an assertion.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
TESTS = ('test_scratch_receipt_f0158ebfa5d0', 'test_lineage')
R = 'tests.test_scratch_receipt_f0158ebfa5d0.'

MUTATIONS = [
    ('shared reader loses its worktree pass', 'lib/scratch_places.py',
     "    for repo in [studio] + clones:\n",
     "    for repo in []:\n",
     R + 'TheReceipt.test_retire_writes_the_receipt_and_the_line_carries_it'),
    ('a capture failure escapes cmd_retire', 'tropo-lineage.py',
     "        except Exception as error:\n            record['scratch_receipt'] = {'status': 'unavailable', 'reason': str(error)}\n",
     "        except ZeroDivisionError as error:\n            record['scratch_receipt'] = {'status': 'unavailable', 'reason': str(error)}\n",
     R + 'TheReceipt.test_a_failed_capture_is_recorded_and_the_retire_lands'),
    ('generation tag matched anywhere in the path', 'lib/scratch_places.py',
     "os.path.basename(os.path.normpath(str(path)))",
     "os.path.normpath(str(path))",
     R + 'WhoseIsIt.test_a_hex_session_id_is_not_a_generation_tag_but_a_real_tag_is'),
    ('a reader turns key-sensitive (strict key set)', 'tropo-disk-census.py',
     "        if rec.get('t') in ('born', 'retired') and rec.get('gen'):\n",
     "        if rec.get('t') in ('born', 'retired') and rec.get('gen') and set(rec) <= {"
     "'t', 'gen', 'at', 'by', 'model', 'letter', 'note', 'boot_baseline', 'close_debt', 'status_note'}:\n",
     R + 'EveryReader.test_every_reader_gives_the_same_answer_with_and_without_the_key'),
    ('orient uses a receipt without checking its sha', 'lib/orient_boot_current.py',
     "    if _hash(raw) != ref.get('sha256'):\n",
     "    if False:\n",
     R + 'TheSuccessor.test_a_receipt_that_does_not_match_its_sha_is_not_used'),
    ('the pre-append module imports subprocess (t46 guard)', 'lib/scratch_places.py',
     "import hashlib\n",
     "import hashlib\nimport subprocess\n",
     'tests.test_lineage.Lineage.test_the_pre_append_scratch_pass_reaches_nothing'),
    # Argus A198's gate, S1. The baseline half's world test is
    # test_orient_adoption.CurrentBoot.test_the_close_commits_the_baseline_its_line_cites; its
    # fixture imports through the vault.tools package, which this copy cannot host.
    # Re-anchored by T106 for f0154b0493ed Step A, which rewrote the close's delivery list: the cited paths are
    # now the last element of `whole`, closed by the bracket, not a line of their own in the old commit call.
    ('the close commits without the files its line cites (S1)', 'tropo-lineage.py',
     "                 *cited_evidence_paths(record)]\n",
     "                 ]\n",
     R + 'TheCloseCarriesWhatItCites.test_the_close_commits_the_files_its_line_cites'),
    ('the boot baseline drops out of the cited files (S1, its sibling)', 'tropo-lineage.py',
     "    for key in ('boot_baseline', 'scratch_receipt'):\n",
     "    for key in ('scratch_receipt',):\n",
     R + 'TheCloseCarriesWhatItCites.test_both_cited_files_are_named_and_nothing_else'),
]


def run(tools, test):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=600)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f0158eb7bc6f-'))
    tools = work / 'studio' / 'vault' / 'tools'
    if tools.exists():
        shutil.rmtree(tools)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns('__pycache__', 'tests'))
    # lib/tropo_roots.py resolves a Studio by an ancestor holding both .tropo/ and vault/, and
    # `lib` is a namespace package that also spans .tropo/scripts/lib (tropo-validate imports
    # lib._identity from there), so the copy carries that half too.
    (work / 'studio' / '.tropo').mkdir(exist_ok=True)
    shutil.copytree(SRC.parents[1] / '.tropo' / 'scripts', work / 'studio' / '.tropo' / 'scripts',
                    ignore=shutil.ignore_patterns('__pycache__'), dirs_exist_ok=True)
    (work / 'studio' / 'STUDIO.md').write_text('# mutation fixture\n')
    (tools / 'tests').mkdir()
    for name in TESTS:
        shutil.copy(SRC / 'tests' / f'{name}.py', tools / 'tests' / f'{name}.py')

    for name in TESTS:
        baseline = run(tools, f'tests.{name}')
        print(f'baseline {name} (unmutated copy):', 'GREEN' if baseline.returncode == 0 else 'RED')
        if baseline.returncode != 0:
            print(baseline.stderr[-1500:])
            return 2

    missed = 0
    for label, rel, old, new, test in MUTATIONS:
        path = tools / rel
        original = path.read_text()
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {label}: its anchor appears {original.count(old)} times in {rel}, not once')
            missed += 1
            continue
        path.write_text(original.replace(old, new))
        try:
            cp = run(tools, test)
        except subprocess.TimeoutExpired:
            cp = None
        finally:
            path.write_text(original)
        # Read unittest's own summary line, never the whole stderr: an assertion message can
        # quote source that contains 'errors=' (it did: errors='replace'), and a whole-text
        # match then reads a clean assertion red as an error.
        summary = [] if cp is None else [l for l in cp.stderr.splitlines() if l.startswith('FAILED (')]
        by_assertion = (cp is not None and cp.returncode != 0 and bool(summary)
                        and 'failures=' in summary[-1] and 'errors=' not in summary[-1])
        if not by_assertion:
            missed += 1
        verdict = ('RED (caught)' if by_assertion else
                   'TIMED OUT' if cp is None else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)'))
        why = '' if cp is None else next((l for l in cp.stderr.splitlines() if l.startswith('AssertionError')), '')
        print(f'{verdict:15} {label}  ->  {test.split(".")[-1]}')
        if why:
            print(f'                {why[:140]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
