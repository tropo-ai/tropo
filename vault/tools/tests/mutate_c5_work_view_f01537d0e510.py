#!/usr/bin/env python3
"""C5 work-view mutation harness (f01537d0e510; C6 shape f0156e8eb805).

Copies vault/tools (with its tests and capsules) into a throwaway directory,
applies ONE named mutation to the copied sources, runs ONE named test from the
copy, prints the failing assertion or traceback, and exits with that test's
verdict. Each control must turn its AC red FOR THE STATED REASON — an honest
classifier reads unittest's own summary line, so an import error, a setup
error, a skip or a timeout is NEVER reported as a caught mutation.

The table below and --list are the current inventory: AC1–AC8 controls plus
targeted independent-review regressions. Each targets its exact mechanism,
including request equality, hidden-list history and the saved-export guard.

    python3 -B tests/mutate_c5_work_view_f01537d0e510.py --mutation NAME --test DOTTED.TEST
        exit 1 only when the named test FAILED BY ASSERTION; 0 when it passed
        (a missed mutation); 3 for anything else (broken anchor, error, skip,
        timeout, or a staged baseline that is not green).
    python3 -B tests/mutate_c5_work_view_f01537d0e510.py --all
    python3 -B tests/mutate_c5_work_view_f01537d0e510.py --list

Run from vault/tools (the spec's control commands do).
"""
from __future__ import annotations

import argparse, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
S = "tests.test_c5_work_view_f01537d0e510."

MUTATIONS = {
    'expand-direction-history': ('lib/work_view.py', 'f"<details class=\'direction-context\'><summary>{heading} · {availability}</summary>"', 'f"<details class=\'direction-context\' open><summary>{heading} · {availability}</summary>"', S + 'Direction.test_long_context_is_closed_and_authored_intent_is_visible_without_script'),
    'ignore-newer-publication': ('lib/work_view.py', "        if expected is not None and read_json(local / 'work-request.json') != expected:\n", "        if False:  # mutation lets an old worker replace a newer viewer page\n", S + 'FailureRetention.test_newer_viewer_page_survives_older_render_publication'),
    'saved-truthiness-gate': ('tropo-render-roadmap.py', "if same_request and release_plan in saved.get('sources', []) and selection['state'] != 'selected':", "if saved and release_plan and selection['state'] != 'selected':", S + 'FailureRetention.test_new_missing_selection_keeps_next_view_and_replays_its_own_context'),
    # Anchored on the history block's own `if` line, from the start of the line: the release-plan stamps loop (added with the board) repeats
    # the `refs.add(...)` line one indent deeper, so the bare line matched twice at the integration tip and the harness refused.
    'ignore-history-list-visibility': ('lib/work_view.py', "\n        if event.get('type') == work_activity.ROW_CHANGED and (event.get('data') or {}).get('list'):\n            refs.add(str(event['data']['list']))\n", "\n        if event.get('type') == work_activity.ROW_CHANGED and (event.get('data') or {}).get('list'):\n            pass  # mutation drops list visibility\n", S + 'ViewerScope.test_hidden_list_never_leaks_through_visible_work_history'),
    'ignore-member-read-failure': ('lib/work_view.py', '                viewer.failed_sources = True  # member-read retention boundary\n', '                pass  # mutation ignores the member read failure\n', S + 'FailureRetention.test_unreadable_member_retains_matching_content_and_age'),
    'filter-noop': ('lib/work_view.py', "  return ['agent','state','member'].every", "  return true || ['agent','state','member'].every", S + 'Interaction.test_combined_filters_change_visible_rows'),
    'unfiltered-history': ('lib/work_view.py', 'shown = [entry for entry in entries if set(entry["refs"]) <= set(visible)]', 'shown = list(entries)', S + 'ViewerScope.test_hidden_event_facts_absent_everywhere'),
    # The name is the spec's locked control (f01537d0e510), so it stays. Since f015e595b56b the
    # hook is one call of tropo-sync.py and the refresh lives in the tool's step_refresh: removing
    # it there still turns the hook-driven test red, because the hook now reaches the refresh
    # only through the tool. (Anchored on the hook's `if [ "$WORK_READY" = "1" ]` before.)
    'hook-refresh-removed': ('tropo-sync.py', '    for _name, run in AFTER_INTEGRATE:\n        run(st)\n', '    for _name, run in ():  # mutation: the refresh the hook reaches through the tool\n        run(st)\n', S + 'RefreshChain.test_fetch_updates_rendered_fact'),
    'ignore-retention-context': ('lib/work_view.py', "saved.get('identity') == identity and allowed is not None", "True and allowed is not None", S + 'FailureRetention.test_failed_other_viewer_never_reuses_body'),
    'fresh-stamp-on-error': ('lib/work_view.py', "document = old.replace('<body>',", "document = old.replace('Rendered-at:', 'Rendered-at: INCORRECT-FRESH ').replace('<body>',", S + 'FailureRetention.test_failed_refresh_keeps_old_age'),
    'write-tracked-roadmap': ('tropo-render-roadmap.py', "    out = out.resolve()\n", "    out = out.resolve()\n    work_view.atomic_text(root / 'boards/roadmap.html', 'MUTATED')\n", S + 'Compatibility.test_work_view_does_not_write_roadmap'),
    'replay-export-path': ('tropo-render-roadmap.py', '             and work_view.managed_path(root, out)\n', '             and True  # mutation removes saved-export guard\n', S + 'Compatibility.test_hook_does_not_replay_export'),
    'omit-row-decision': ('tropo-render-roadmap.py', '        if isinstance(decision, dict):\n', '        if False:\n', S + 'Coverage.test_row_decision_visible'),
    'cached-member-status': (
        'lib/work_view.py',
        '        front = records.front(uid)\n',
        '        import json as _json\n'
        '        front = {"_read": "ok"}\n'
        '        _index = Path(root) / "vault" / "00-index.jsonl"\n'
        '        if _index.is_file():\n'
        '            for _line in _index.read_text(encoding="utf-8").splitlines():\n'
        '                try:\n'
        '                    _row = _json.loads(_line)\n'
        '                except ValueError:\n'
        '                    continue\n'
        '                if isinstance(_row, dict) and _row.get("uid") == uid:\n'
        '                    front = {**_row, "_read": "ok"}\n'
        '                    break\n',
        S + 'Direction.test_live_member_status'),
    'omit-unpositioned-member': (
        'lib/work_view.py',
        '            rows.append({"member": uid, "state": NO_POSITION, "covers": []})\n',
        '            pass  # mutation omit-unpositioned-member: the row vanishes\n',
        S + 'Coverage.test_member_without_position'),
    'addressed-is-about': (
        'lib/work_view.py',
        '    about = work_activity.about_any(events, scope)\n',
        '    from lib.event_types import references as _references\n'
        '    about = [event for event in events\n'
        '             if any(uid in scope for uid in _references(event))]\n',
        S + 'History.test_addressed_message_excluded'),
}


def stage(root: Path) -> Path:
    """A self-contained Studio layout; no imports from the source checkout."""
    copy = root / 'vault' / 'tools'
    ignore = shutil.ignore_patterns('__pycache__', '.pytest_cache')
    shutil.copytree(TOOLS, copy, ignore=ignore)
    shutil.copytree(TOOLS.parent / 'capsules', copy.parent / 'capsules', ignore=ignore)
    shutil.copytree(TOOLS.parents[1] / '.tropo' / 'scripts',
                    root / '.tropo' / 'scripts', ignore=ignore)
    (root / '.claude/hooks').mkdir(parents=True)
    shutil.copy2(TOOLS.parents[1] / '.claude/hooks/ff-pull-origin.sh', root / '.claude/hooks/ff-pull-origin.sh')
    (root / 'STUDIO.md').write_text('# C5 isolated mutation fixture\n')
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
    """unittest's own summary line, read honestly: an assertion failure is the
    only red that counts; errors, skips and zero-test runs do not."""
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


def apply_mutation(copy: Path, name: str) -> str | None:
    target, old, new, _test = MUTATIONS[name]
    path = copy / target
    text = path.read_text(encoding='utf-8')
    if text.count(old) != 1:
        return f'MUTATION ANCHOR WRONG: {target} matches {text.count(old)}x (need exactly 1)'
    path.write_text(text.replace(old, new), encoding='utf-8')
    return None


def one(name: str, test: str) -> int:
    with tempfile.TemporaryDirectory(prefix='mutate-c5-') as tmp:
        copy = stage(Path(tmp))
        baseline = run_test(copy, test)
        baseline_verdict = verdict(baseline)
        print(f'Unmutated staged baseline: {baseline_verdict}')
        if baseline_verdict != 'passed':
            if baseline is not None:
                print(baseline.stdout + baseline.stderr)
            print('CONTROL NOT RUN: its staged baseline is not green')
            return 3
        broken = apply_mutation(copy, name)
        if broken:
            print(broken)
            return 3
        result = run_test(copy, test)
        outcome = verdict(result)
        if result is not None:
            print(result.stdout + result.stderr)
        print(f'{name} -> {test.split(".")[-1]}: {outcome}')
        return 1 if outcome == 'FAILED BY ASSERTION' else 0 if outcome == 'passed' else 3


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix='mutate-c5-') as tmp:
        copy = stage(Path(tmp))
        for name, (_target, _old, _new, test) in MUTATIONS.items():
            if verdict(run_test(copy, test)) != 'passed':
                print(f'BASELINE NOT GREEN for {test}')
                return 3
        print('baseline (unmutated copy): GREEN for every named test')
        for name, (target, old, new, test) in MUTATIONS.items():
            path = copy / target
            original = path.read_text(encoding='utf-8')
            broken = apply_mutation(copy, name)
            if broken:
                print(f'BROKEN MUTATION   {broken}')
                missed += 1
                continue
            try:
                outcome = verdict(run_test(copy, test))
            finally:
                path.write_text(original, encoding='utf-8')
            caught = outcome == 'FAILED BY ASSERTION'
            missed += not caught
            label = 'RED (caught)' if caught else 'GREEN (MISSED)' if outcome == 'passed' \
                else 'NOT AN ASSERTION VERDICT'
            print(f'{label:26} {name}  ->  {test.rsplit(".", 1)[-1]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--mutation', choices=sorted(MUTATIONS))
    parser.add_argument('--test')
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--list', action='store_true')
    args = parser.parse_args()
    if args.list:
        for name, (_t, _o, _n, test) in MUTATIONS.items():
            print(f'{name:26} {test}')
        return 0
    if args.all:
        return every()
    if not (args.mutation and args.test):
        parser.error('give --mutation and --test, or --all, or --list')
    return one(args.mutation, args.test)


if __name__ == '__main__':
    raise SystemExit(main())
