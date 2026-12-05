#!/usr/bin/env python3
"""f015093c1119: the mutation control for the rule-trigger tests reading a frozen tier instead of the live studio memory.

The subject of every mutation is test_rule_trigger_f015dcf61b39.py itself: each is a slip a real hand could make that would put a live read
back (the entries, the index, the Studio root a helper is handed) or weaken the guard on the frozen bytes. Each must turn its named test
RED by an ASSERTION (a crash proves nothing and counts as a miss); the unmutated copy must be green first. The tests under mutation run
the mutated file in a decoy Studio whose live tier and entries are poisoned, so a mutation cannot touch this machine's real files.

    python3 -B vault/tools/tests/mutate_rule_trigger_frozen_f015093c1119.py [workdir]

Works on a throwaway copy of the Studio's tools; the real tree is never edited. Exit 0 only when the baseline is green and every mutation is
caught. NOT covered, and said so: the digest-reading classes (DigestShape and the at-need test), which the decoy cannot run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
MODULE = 'tests.test_rule_trigger_frozen_input_f015093c1119'
T = MODULE + '.ReadsNoLiveTier.'
TARGET = 'tests/test_rule_trigger_f015dcf61b39.py'
LIVE = 'test_the_verdict_follows_the_frozen_files_and_never_the_live_ones'
FROZEN = 'test_a_change_to_the_frozen_files_turns_it_red_and_names_the_guard'
#: Kept in step with BORROWED in the decoy test: what the scratch Studio needs from the real one besides vault/tools.
BORROWED = ('.tropo/boot-digest.md', 'vault/skills/tropo-memory-write.md', 'agents/sa/sa.memory-curator/sa.memory-curator.md',
            'vault/session-agents/50c0bdce.md')

#: (what a hand did, anchor that must appear exactly once in TARGET, replacement, the test that must go red)
READS_MUTATIONS = [
    ('the pin entries are read from the live folder again',
     'ENTRIES = FROZEN_TIER / "entries"\n', 'ENTRIES = ROOT / ".tropo-studio" / "memory" / "entries"\n', LIVE),
    ('the tier index is read from the live folder again',
     '    return FROZEN_TIER / "memory-current.md"\n', '    return ROOT / ".tropo-studio" / "memory" / "memory-current.md"\n', LIVE),
    ('the Studio-shaped root the helpers are handed is the real one',
     '        _FROZEN_ROOT = fixture_studio(tmp)\n', '        _FROZEN_ROOT = ROOT\n', LIVE),
    ('the fixture Studio copies the live entries',
     '        src = ENTRIES / f"{row.uid}.md"\n        if row.kind == "entry" and src.is_file():\n',
     '        src = LIVE_MEMORY_DIR / "entries" / f"{row.uid}.md"\n        if row.kind == "entry" and src.is_file():\n', LIVE),
    ('the ratified row is rendered against the real root',
     '        rendered, warnings = smt.render(frozen_root(), text)\n        self.assertEqual(text, rendered)\n',
     '        rendered, warnings = smt.render(ROOT, text)\n        self.assertEqual(text, rendered)\n', LIVE),
    ('the independent parse reads the live entry beside the frozen render',
     '            head = (ENTRIES / f"{row.uid}.md").read_text(encoding="utf-8")[4:].split("\\n---\\n", 1)[0]\n',
     '            head = (LIVE_MEMORY_DIR / "entries" / f"{row.uid}.md").read_text(encoding="utf-8")[4:].split("\\n---\\n", 1)[0]\n', LIVE),
    ('the manifest guard compares no bytes',
     '        wrong = [rel for rel, sha in manifest["files"].items() if sha256_file(FROZEN_TIER / rel) != sha]\n',
     '        wrong = []\n', FROZEN),
    ('the manifest guard ignores a stray file',
     '        self.assertEqual(sorted(manifest["files"]), sorted(on_disk))\n',
     '        self.assertTrue(set(manifest["files"]) <= on_disk)\n', FROZEN),
]

# ── Argus A219's ruling (24 Oct 2026): the frozen folder stays out of the box, and the tests skip by name where it is absent ──
NOT_SHIPPED = 'tests.test_frozen_tier_not_shipped_f015093c1119'
M = NOT_SHIPPED + '.ManifestRulesTheFolderOut.'
S = NOT_SHIPPED + '.SkipsByNameWhenAbsent.'
MANIFEST_FILE = 'vault/files/b2e7d4a9.md'
FOLDER_ROW = 'vault/tools/tests/fixtures/frozen_tier_f015093c1119/: DENY\n'
RULES_EVERY_FILE = M + 'test_the_real_manifest_rules_every_frozen_file_deny_by_the_folder_row'
MAIN = 'vault/tools/' + TARGET
CONTROL = 'vault/tools/tests/test_rule_trigger_frozen_input_f015093c1119.py'

#: (what a hand did, file under the scratch Studio, anchor that must appear exactly once, replacement, the test that must go red)
SHIP_MUTATIONS = [
    ('the folder row is taken out of the ship manifest', MANIFEST_FILE, FOLDER_ROW, '', RULES_EVERY_FILE),
    ('the row names the folder with a typo', MANIFEST_FILE, FOLDER_ROW,
     'vault/tools/tests/fixtures/frozen_tier_f015093c1119x/: DENY\n', RULES_EVERY_FILE),
    ('the row forgets its trailing slash, so it names one file and not the folder', MANIFEST_FILE, FOLDER_ROW,
     'vault/tools/tests/fixtures/frozen_tier_f015093c1119: DENY\n', RULES_EVERY_FILE),
    ('the row says SHIP-AS-IS', MANIFEST_FILE, FOLDER_ROW,
     'vault/tools/tests/fixtures/frozen_tier_f015093c1119/: SHIP-AS-IS\n', RULES_EVERY_FILE),
    ('the row is widened to the whole fixtures folder', MANIFEST_FILE, FOLDER_ROW,
     'vault/tools/tests/fixtures/: DENY\n', M + 'test_the_row_is_no_wider_than_the_folder'),
    ('the module-level skip is removed from the main file', MAIN, '    if reason:\n        raise unittest.SkipTest(reason)\n',
     '    pass\n', S + 'test_the_rule_trigger_tests_skip_and_name_the_folder'),
    ('the main file skips even where the folder is present', MAIN, '    if FROZEN_MANIFEST.is_file():\n        return None\n',
     '    if False:\n        return None\n', S + 'test_with_the_folder_present_the_main_file_runs_and_does_not_skip'),
    ('the skip reason does not name the folder', MAIN,
     'f"the frozen studio-memory tier ({FROZEN_TIER.relative_to(ROOT).as_posix()}/) is not in this tree',
     'f"the frozen studio-memory tier (the fixture) is not in this tree', S + 'test_the_rule_trigger_tests_skip_and_name_the_folder'),
    ('the control file errors instead of skipping', CONTROL,
     '    if not (ROOT / FROZEN / "MANIFEST.json").is_file():\n        raise unittest.SkipTest(',
     '    if False:\n        raise unittest.SkipTest(', S + 'test_the_control_tests_skip_the_same_way'),
]
#: NOT covered here, and said so: FrozenTierStaysOut (test_ship_manifest.py) builds a real box from `git archive HEAD`, which a scratch copy
#: of the tools cannot do. It is controlled in-class (a frozen file put into the box turns its absence test red) and was run against HEAD
#: without the manifest row (red) and with it (green); the evidence note has both runs.

MUTATIONS = ([(n, 'vault/tools/' + TARGET, o, w, T + t) for n, o, w, t in READS_MUTATIONS]
             + [(n, f, o, w, t) for n, f, o, w, t in SHIP_MUTATIONS])


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=900)


def main():
    if not (SRC / 'tests' / 'fixtures' / 'frozen_tier_f015093c1119' / 'MANIFEST.json').is_file():
        print('SKIPPED: the frozen studio-memory tier (vault/tools/tests/fixtures/frozen_tier_f015093c1119/) is not in this tree; '
              'the release box does not carry it, so this harness runs in the source Studio only')
        return 0
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f015093c1119-'))
    base = work / 'studio'
    tools = base / 'vault' / 'tools'
    if base.exists():
        shutil.rmtree(base)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(STUDIO / '.tropo' / 'scripts', base / '.tropo' / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
    for relative in BORROWED:
        (base / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(STUDIO / relative, base / relative)
    (base / 'vault' / 'files').mkdir(parents=True, exist_ok=True)
    shutil.copy2(STUDIO / MANIFEST_FILE, base / MANIFEST_FILE)       # the ship manifest the new tests read and the mutations edit
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}

    baseline = run(tools, MODULE, env)
    shipping = run(tools, NOT_SHIPPED, env)
    print('baseline (unmutated copy): reads', 'GREEN' if baseline.returncode == 0 else 'RED',
          '| not shipped', 'GREEN' if shipping.returncode == 0 else 'RED')
    if baseline.returncode != 0 or shipping.returncode != 0:
        print((baseline.stderr + shipping.stderr)[-1500:])
        return 2

    missed = 0
    for name, rel, old, new, test in MUTATIONS:
        path = base / rel
        original = path.read_text()
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {original.count(old)} times, not once')
            missed += 1
            continue
        path.write_text(original.replace(old, new))
        try:
            cp = run(tools, test, env)
        finally:
            path.write_text(original)
        # The decoy test embeds the NESTED run's whole output in its failure message, so the verdict is read from the OUTER run's own
        # last line only: a grep over the whole stderr would find the nested run's "errors=" and call an assertion an error.
        final = next((line for line in reversed(cp.stderr.splitlines()) if line.startswith('FAILED (') or line == 'OK'), '')
        by_assertion = cp.returncode != 0 and final.startswith('FAILED (failures=') and 'errors=' not in final
        if not by_assertion:
            missed += 1
        verdict = 'RED (caught)' if by_assertion else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)')
        why = next((line for line in cp.stderr.splitlines() if line.startswith('AssertionError')), '')
        print(f'{verdict:15} {name}  ->  {test.rsplit(".", 1)[-1]}')
        if why:
            print(f'                {why[:150]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
