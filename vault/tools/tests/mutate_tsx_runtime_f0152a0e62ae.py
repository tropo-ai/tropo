#!/usr/bin/env python3
"""f0152a0e62ae: the mutation control for the cockpit-driving orient tests skipping, with a named reason, when `tsx` is not installed.

Every mutation is a slip a real hand could make. Each must turn its named test RED by an ASSERTION (a crash proves nothing and counts as a
miss); the unmutated copy must be green first. The tests patch the one function that answers "is the runner installed here?" and watch the
node step, so no mutation here starts node, and none can touch this machine's tree.

    python3 -B vault/tools/tests/mutate_tsx_runtime_f0152a0e62ae.py [workdir]

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0 only when the baseline is green and every mutation is
caught. NOT covered, and said so: the TypeScript consumer (tests/a180-composed-schema.tsx) and the route it exercises; the evidence note
runs Argus's schema-break control on those by hand, with dependencies present.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
MODULE = 'tests.test_tsx_runtime_f0152a0e62ae'
HELPER, COMPLETION = 'tests/tsx_runtime.py', 'tests/test_orient_completion.py'
H, W = MODULE + '.Helper.', MODULE + '.Wired.'

#: (what a hand did, file, anchor that must appear exactly once, replacement, the test that must go red)
MUTATIONS = [
    ('the helper never reports the runner missing', HELPER,
     "    if not (app / 'node_modules' / 'tsx' / 'package.json').is_file():\n", "    if False:\n",
     H + 'test_an_app_with_no_node_modules_is_named'),
    ('the helper looks for node_modules only, not tsx inside it', HELPER,
     "(app / 'node_modules' / 'tsx' / 'package.json').is_file()", "(app / 'node_modules').is_dir()",
     H + 'test_an_empty_node_modules_is_still_named'),
    ('the helper does not check node', HELPER,
     "    if shutil.which('node') is None:\n", "    if False:\n",
     H + 'test_a_missing_node_is_named_even_when_tsx_is_there'),
    ('the reason does not name tsx', HELPER,
     "'tsx is not installed (tropo-app/node_modules/tsx is absent), and the cockpit step runs `node --import tsx`; '",
     "'the cockpit runner is not installed; '",
     H + 'test_an_app_with_no_node_modules_is_named'),
    ('the first test never asks (guard line deleted)', COMPLETION,
     "boot_path=self.scratch/'boot.json';boot_path.write_text(json.dumps(self.f.boot()))\n        self.require_cockpit_runner()\n",
     "boot_path=self.scratch/'boot.json';boot_path.write_text(json.dumps(self.f.boot()))\n",
     W + 'test_each_is_skipped_not_failed_when_the_runner_is_absent'),
    ('the second test never asks (guard line deleted)', COMPLETION,
     "boot_path=self.scratch/'boot.json';boot_path.write_text(json.dumps(boot))\n        self.require_cockpit_runner()\n",
     "boot_path=self.scratch/'boot.json';boot_path.write_text(json.dumps(boot))\n",
     W + 'test_each_is_skipped_not_failed_when_the_runner_is_absent'),
    ('the guard sits at the TOP of the second test: a whole-test skip that never builds the boot packet', COMPLETION,
     "    def test_boot_callback_and_real_cockpit_consume_the_packet_schema(self):\n",
     "    def test_boot_callback_and_real_cockpit_consume_the_packet_schema(self):\n        self.require_cockpit_runner()\n",
     W + 'test_the_assertions_that_need_no_runner_still_run_before_the_skip'),
    ('the guard skips even when the runner is present', COMPLETION,
     "        if reason: self.skipTest(reason)\n", "        self.skipTest(reason or 'always')\n",
     W + 'test_each_goes_on_to_the_node_step_when_the_runner_is_present'),
    ('the first test stops asserting the node step\'s exit code', COMPLETION,
     "'ORIENT_EXTERNAL_PACKET':str(reached_path)},capture_output=True,text=True,timeout=40)\n"
     "        self.assertEqual(result.returncode,0,result.stdout+'\\n'+result.stderr)\n",
     "'ORIENT_EXTERNAL_PACKET':str(reached_path)},capture_output=True,text=True,timeout=40)\n",
     W + 'test_a_failing_node_step_still_fails_when_the_runner_is_present'),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=900)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f0152a0e62ae-'))
    base = work / 'studio'
    tools = base / 'vault' / 'tools'
    if base.exists():
        shutil.rmtree(base)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns('__pycache__'))
    # The orient fixtures need more of the Studio than vault/tools: tropo-validate.py imports lib._identity from .tropo/scripts, and
    # BootFixture copies the task capsule and its template from vault/capsules. A missing piece shows as a RED baseline, never a miss.
    (base / '.tropo').mkdir()
    for relative in ('.tropo/scripts', 'vault/capsules', 'vault/schema'):
        if (STUDIO / relative).is_dir():
            shutil.copytree(STUDIO / relative, base / relative, ignore=shutil.ignore_patterns('__pycache__'))
    (base / 'STUDIO.md').write_text('# mutation fixture\n')
    if (STUDIO / '.gitignore').exists():
        shutil.copy(STUDIO / '.gitignore', base / '.gitignore')
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}

    baseline = run(tools, MODULE, env)
    print('baseline (unmutated copy):', 'GREEN' if baseline.returncode == 0 else 'RED')
    if baseline.returncode != 0:
        print(baseline.stderr[-1500:])
        return 2

    missed = 0
    for name, rel, old, new, test in MUTATIONS:
        path = tools / rel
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
        by_assertion = cp.returncode != 0 and 'FAILED (failures=' in cp.stderr and 'errors=' not in cp.stderr
        if not by_assertion:
            missed += 1
        verdict = 'RED (caught)' if by_assertion else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)')
        why = next((line for line in cp.stderr.splitlines() if line.startswith('AssertionError')), '')
        print(f'{verdict:15} {name}  ->  {test.split(".")[-1]}')
        if why:
            print(f'                {why[:150]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
