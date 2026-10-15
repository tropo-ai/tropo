---
uid: 'f015528c8005'
type: document
title: "Post-upgrade machinery acceptance: three isolated exercises and countersign"
description: "Three isolated post-upgrade machinery exercises, with retained outputs, explicit limits and independent countersign."
status: published
state: active
created: '2026-10-06'
created_by: "metis"
created_by_activation_uid: null
modified: '2026-10-07'
modified_by: "talos-t110"
owner: vela
author: metis-g151
extraction_scope: ship
target_release: '1.103.0'
refs: [f01567514cdf, f015283a8f4d, '166c07db', f015a51c6467]
member_of: [cd1fcd25]
schema_version: 2
capsule_version: '3.3'
governed_by: 8dd772a0
---

# Post-upgrade machinery acceptance: three isolated exercises and countersign

<!-- nav-block:start -->
**📍 Vault Path:** [tropo-work](b8e5f3a2.md) → [dev-pipeline](cd1fcd25.md) → **Post-upgrade machinery acceptance: three isolated exercis...**
<!-- nav-block:end -->

Run this after an upgrade, at Step 9 of the [update walk](../playbooks/166c07db.md). On a throwaway copy of the upgraded Studio it checks that three pieces of installed machinery still work, and it leaves raw outputs for a second party to countersign.

This is the manual form. Step 9 of the walk runs the installed self-diagnostic, `python3 vault/tools/tropo-post-upgrade-diagnostic.py --as <slug> --receipt "$STAGING/diagnostic-receipt.json"`, which runs exercises A, B and C below on its own disposable copy, and uses its receipt in this runbook's place; this runbook stays the fallback where that command is absent or reports an exercise UNAVAILABLE.

## What this proves

The installed machinery can write/read list rows, retrieve events explicitly linked to a work record, and run the recovery working-position and event-bound readers. It does not prove that the Studio's content is correct, that an actual session recovered, encounter quality, all release requirements, or overall Studio health. Those limits belong on the countersign, including when all three exercises pass.

Three things about the commands below are easy to get wrong:

- `drop` keeps a row and marks it dropped. It does not delete a list.
- `--work` takes the uid of a work record, not a party.
- Ordinary `compact-continue` fetches, drains and writes recovery state. **Do not run continuation or attest as an upgrade health probe, and never borrow another agent's live identity.** Nothing below needs a birth, a retirement or a new executive.

## Before starting

1. Complete the approved update walk through Step 8: apply receipt/history verification and Step 7 rebuild. Record old/new versions, image hash, source Studio path and receipt path. Preserve the apply backup and history prefix.
2. Use a disposable copy of the **upgraded installed Studio**, outside that Studio, with no remote and no symlinks back to live data. Retain its installed tools, capsules, indexes and the operator's existing identity records. Do not substitute a pristine image without saying so: it has neither your indexes nor your operator's identity. Exclude Git internals, mounted/external data, dependency directories and unrelated backups; report any omitted dependency that makes an exercise unavailable.
3. Run every command below with that copy as the working directory. Scrub inherited `GIT_*`, `TROPO_*`, `CLAUDE_ENV_FILE`, `PYTHONPATH` and `PYTHONOPTIMIZE` routing from the child environment; keep the actor parameter explicit. **After scrubbing**, set `PYTHONOPTIMIZE=0`, `PYTHONDONTWRITEBYTECODE=1`, `TROPO_TELEMETRY_ROOT` to a new absolute `telemetry/` path under this run's separate evidence directory, and `TROPO_ORIGIN=test`. Keep all raw outputs there too. Confirm the paths before writing. A copy failure or unresolved actor is **UNAVAILABLE**, never PASS.
4. Set `ACTOR` to the operating agent's already registered slug. Choose a unique, unregistered string for `PROBE_OWNER`, such as `upgrade-probe-20261006-a`; it names a scratch list owner, not an executive to activate. Confirm that owner has no working list in the copy. Record every command, exit code, stdout and stderr; do not discard warnings.

## Exercise A — list writes and readable state

From the disposable Studio, with `ACTOR` and `PROBE_OWNER` set:

```sh
python3 -B vault/tools/tropo-list.py new --title "Upgrade machinery scratch list" --as "$PROBE_OWNER" --author "$ACTOR" --kind working
```

Read the returned UID into `LIST_UID`; do not invent it. Then:

```sh
python3 -B vault/tools/tropo-list.py add "$LIST_UID" --item-id probe-done --text "Upgrade test row" --as "$ACTOR"
python3 -B vault/tools/tropo-list.py done "$LIST_UID" probe-done --as "$ACTOR" --reason "Upgrade exercise completed"
python3 -B vault/tools/tropo-list.py show "$LIST_UID"
python3 -B vault/tools/tropo-list.py drop "$LIST_UID" probe-done --as "$ACTOR" --reason "End scratch row exercise"
python3 -B vault/tools/tropo-list.py show "$LIST_UID"
python3 -B vault/tools/tropo-list.py add "$LIST_UID" --item-id probe-open --record "$LIST_UID" --text "Open recovery probe; this row references its scratch list" --as "$ACTOR"
python3 -B vault/tools/tropo-list.py render "$LIST_UID"
```

Expected: all exits 0; the first row changes to `done`, then `dropped`, and remains in the data file. The second row is open and explicitly references the governed scratch list, providing the work-linked event for Exercise B. The rendered table preserves both rows and their distinct states. The wrapper and `vault/lists/<uid>.jsonl` still exist. A warning that the operator is changing the probe owner's list is expected in this isolated fixture; an event-not-recorded warning or nonzero exit is not a successful full write.

## Exercise B — query real work-linked events

```sh
python3 -B vault/tools/tropo-query-events.py --work "$LIST_UID" --limit 100
```

Expected: exit 0; stdout is a JSON array containing the event from adding `probe-open`, with the matching work UID; stderr reports the found count and any truncation. Events for the earlier unlinked row do not become work history merely because they name the list. An empty array against this seeded positive fixture is a failure. In an unseeded real history, empty can be valid and proves no positive join. Do not pass `--update-cursor`; this query is not an inbox drain.

## Exercise C — read recovery position and bound fixture events

This imports the installed reader functions; it never calls `main`, `continue_session`, `attest_reads`, a fetch or a drain. `PROBE_OWNER` and `LIST_UID` are supplied as arguments, not inferred from a newer generation. Run this block from the disposable Studio:

```sh
python3 -B - "$PROBE_OWNER" "$LIST_UID" <<'PY'
import importlib.util, json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
if sys.flags.optimize:
    raise RuntimeError('Disable Python optimization; acceptance assertions must execute')
root = Path.cwd().resolve()
sys.path.insert(0, str(root / 'vault/tools'))
spec = importlib.util.spec_from_file_location('upgrade_recovery_reader', root / 'vault/tools/tropo-compact-continue.py')
reader = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = reader
spec.loader.exec_module(reader)
owner, uid = sys.argv[1:]
position = reader.working_todo(root, owner)
assert position['outcome'] == 'found' and position['uid'] == uid, position
assert position['open_count'] == 1, position
row = position['items'][0]
assert row['item_id'] == 'probe-open', row
assert row.get('item_record') == uid, row
assert row.get('basis_state') == 'unconfirmed', row
provenance = row.get('provenance') or {}
assert provenance.get('state') == 'recorded', row
assert provenance.get('event') and provenance.get('change_id'), row
absent = reader.working_todo(root, owner + '-absent')
assert absent['outcome'] == 'absent', absent
rows = root / 'vault/lists' / (uid + '.jsonl')
saved = rows.read_bytes()
try:
    rows.write_bytes(saved + b'not-json\n')
    corrupt = reader.working_todo(root, owner)
    assert corrupt['outcome'] == 'unreadable', corrupt
finally:
    rows.write_bytes(saved)
when = datetime(2026, 1, 1, tzinfo=timezone.utc)
stamp = lambda value: value.strftime('%Y-%m-%dT%H:%M:%SZ')
events = [{'id': 'history', 'time': stamp(when - timedelta(seconds=1))}]
events += [{'id': 'current-' + str(i), 'time': stamp(when + timedelta(seconds=i))}
           for i in range(reader.DRAINED_PRINT_CAP + 1)]
bounded = reader.bound_drained(events,
    {'known': True, 'born_at': when, 'born_at_text': stamp(when)},
    'synthetic-no-spool-written', 'synthetic-no-command-run')
assert len(bounded['printed']) == reader.DRAINED_PRINT_CAP, bounded
counts = {part['class']: part['count'] for part in bounded['withheld']}
assert counts == {'history': 1, 'overflow': 1}, counts
print(json.dumps({'position': position, 'negative_outcomes': [absent['outcome'], corrupt['outcome']],
    'synthetic_bound_counts': counts, 'printed': len(bounded['printed']),
    'scope': 'reader mechanics only; no actual continuation, identity rebind or drain'}, indent=2))
PY
```

Expected: exit 0, exactly one open row referencing this list, recorded provenance with event/change identifiers, distinct absent/unreadable outcomes, and both history/overflow named. Its default write-time basis is explicitly **unconfirmed**: this exercise does not establish a reviewed work decision. The birth time here is a synthetic input to a pure partition function, not a new lineage record or proof that a real session's identity resolved. The controlled corrupt line is restored even on assertion failure. The countersigner compares fixture bytes before and after C, including cursor, lineage, event and recovery-state paths; there must be no unaccounted changes.

## Evidence, countersign and cleanup

The operator retains the image/apply identity, setup declaration, exact installed tool hashes, commands, complete outputs/exits and before/after byte inventory. Copy evidence outside the disposable Studio before removing it. A second party checks the raw results and expected states, including any setup errors, omissions and warnings, and records A/B/C separately as PASS, FAIL or UNAVAILABLE with reasons. A source-only rehearsal does not become an applied-upgrade pass through countersign.

`drop` is not cleanup. Remove only the specifically created disposable fixture after preserving its evidence. Never delete an actual working list, alter real lineage or purge a live event journal to make a probe look clean. No generated probe event is pushed to the crew bus. If a run was accidentally made in a real Studio, preserve and report its effects; use governed recovery/recycle procedures rather than erasing the trail.

The importer is outside these three exercises. Passing them says nothing about imports.
