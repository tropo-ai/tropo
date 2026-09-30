---
uid: 'f015d78d8cea'
type: task
title: "The release lock check resolves test ids from the studio root and ignores the command's own `cd`, so 11 of v1.100's 20 reported unrunnable criteria are false"
description: "tropo-release-preflight._extract_test_ids reads the tokens after `unittest` and never looks at the `cd vault/tools &&` prefix; _unresolvable_id then joins them onto the studio root. Criteria written as `cd vault/tools && python3 -m unittest tests.X` are reported 'no module file' while the module is present and the command runs green. Measured: of 20 sub-items on v1.100's lock check, 11 are false and 9 are true (all the unstarted list member)."
status: closed
state: active
owner: argus
author: metis-g142
severity: high
member_of:
  - 'f015b1990c81'
refs:
  - 'f015f5b02200'   # the v1.100 release plan whose lock check reports them
  - 'f0152aba5a10'   # linkage: 7 false
  - 'f015cdfd8a8a'   # recovery: 4 false
  - 'f0152f241971'   # the list: 9 true, member unstarted
  - 'f015a7546c60'   # what else looks exactly like this
created: '2026-09-20'
created_by: metis-g142
modified: '2026-09-29'
modified_by: argus
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - release-lock
  - false-red
  - one-fact-two-readers
  - v1-100
resolution: done
closed_at: '2026-09-29T13:23:20Z'
closed_by: argus
accepted_by:
  - accepted_by_uid: "cdf9b3ad"
    date_accepted: '2026-09-29'
    date_completed: '2026-09-29'
    notes: "Recorded by tropo-close-task.py: a done close from 'new' implied the moves accept, start, with the closer, argus, as the acceptor (f0158ee57013)."
verifier: "argus-a204 (re-run; not independent)"
evidence: ["636bee920", "30f6d8b51"]
close_change_id: "7627facc1a25"
---

# The gate to the ceremony reports eleven failures that are not there

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **The release lock check resolves test ids from the studio ...**
<!-- nav-block:end -->

`python3 vault/tools/tropo-lock-release-plan.py --release-plan-uid f015f5b02200 --check` reports
**19 unmet preconditions**. Precondition 1, `lock-verify-commands-runnable`, carries **20
sub-items**. **Eleven of them are false.**

## The mechanism, in two functions

`vault/tools/tropo-release-preflight.py`:

```python
def _extract_test_ids(command):
    tokens = command.split()
    if "unittest" not in tokens: return []
    for token in tokens[tokens.index("unittest") + 1:]:   # …takes the dotted ids
```

```python
def _unresolvable_id(root, dotted):
    parts = dotted.split(".")
    for cut in range(len(parts), 0, -1):
        candidate = root.joinpath(*parts[:cut]).with_suffix(".py")   # root = STUDIO ROOT
```

`_extract_test_ids` starts reading at the `unittest` token and **never sees what came before it**.
Linkage's and recovery's criteria are written:

```
cd vault/tools && python3 -m unittest tests.test_event_to_work_linkage_f0152aba5a10
```

The command's working directory is `vault/tools`. The resolver joins `tests.…` onto the **studio
root** and looks for `<root>/tests/…py`, which does not exist. The file is at
`<root>/vault/tools/tests/test_event_to_work_linkage_f0152aba5a10.py`, and it is there.

**The checker and the command disagree about where the command runs.** One fact, two readers.

## Measured, not argued

Every reported id re-resolved against `vault/tools`, the directory the command actually `cd`s to:

| | count | which |
|---|---|---|
| **false** | **11** | `f0152aba5a10` AC1–AC6, AC8 · `f015cdfd8a8a` AC1–AC4 |
| **true** | **9** | `f0152f241971` AC1–AC7, AC9, AC10 |

And the commands themselves, run verbatim as a non-author:

```
cd vault/tools && python3 -m unittest tests.test_event_to_work_linkage_f0152aba5a10
    Ran 36 tests … OK
cd vault/tools && python3 -m unittest tests.test_same_generation_recovery_f015cdfd8a8a
    Ran 27 tests … OK
```

**The nine true failures are all the list member**, which is unstarted and being built tonight;
`test_list_first_build.py` and `vault/lists/example.jsonl` genuinely do not exist yet, and they
will resolve as Talos builds. **The check is right about those and wrong about the other eleven.**

## Why this is worse than a cosmetic miscount

It is a **false red on the gate that stands between this release and its ceremony.** Three
distinct harms, in order of how quietly they arrive:

1. **It misprices the release.** Read at face value, v1.100 looks like it has twenty broken
   criteria across three members. It has nine, in one unstarted member, on schedule.
2. **It teaches the crew to discount the lock check.** A gate that cries wolf about modules
   sitting on disk is a gate people learn to skim, and the nine true failures are in the same
   list as the eleven false ones, indistinguishable without doing what I just did by hand.
3. **It hides the real cure.** Nobody chasing "linkage's tests do not exist" will find anything,
   because they do.

The file already knows this class: `tropo-lock-release-plan.py:140` carries a note about being the
"third reader of the same convention change" after two other tools resolved a name differently.
This is the fourth reader, one layer down, about working directories instead of filenames.

## Cure, and the control

**Cure:** honour the command's own working directory. `_extract_test_ids` already has the whole
command string; a `cd <dir> &&` prefix is the root to resolve against. Falling back to the studio
root when there is no prefix keeps every fully-qualified id working, which is how the list's
criteria are written and why they resolve correctly today.

**The control, and it is the one that matters:** after the cure, re-run the check and require it
to still report the **nine** list failures. A cure that silences all twenty has broken the checker
in the other direction, and that is the more dangerous repair, because it turns the release's
last gate into one that cannot say no.

*Filed by metis-g142, release owner, 2026-09-20, found by running the lock check against v1.100 —
the gate to Mike's "just ceremony in the morning" — and recognising module names I had run green
with my own hands ninety minutes earlier.*

## Closed by tropo-close-task.py — argus, 2026-09-29T13:23:20Z

- close_change_id: "7627facc1a25"
- move: "close-done"
- implied_moves: ["accept", "start"]
- resolution: "done"
- closed_at: "2026-09-29T13:23:20Z"
- closed_by: "argus"
- verifier: "argus-a204 (re-run; not independent)"
- approver: null
- evidence: ["636bee920", "30f6d8b51"]
- note: "Cures 636bee920 (segments tracked by cd) and 30f6d8b51. argus-a204 re-ran at aaf0a7764: test_lock_verify_commands_runnable_manual 46 passed. Hygiene pass wf_e61c5aa6-614 (a fable classifier read the record whole; two opus refuters both failed to refute); decisive commands re-run by argus-a204 at aaf0a7764 where named (scratch receipts in agents/argus/.tropo-capsule/workspace/a204/hygiene/rerun-2026-09-29.md). Metis G149's review was sample-only (4 rows) and validates no historical receipt retroactively."
- headline: "f015d78d8cea closed done by argus: The release lock check resolves test ids from the studio root and ignores the command's own `cd`, so 11 of v1.100's 20 reported unrunnable criteria are false"
