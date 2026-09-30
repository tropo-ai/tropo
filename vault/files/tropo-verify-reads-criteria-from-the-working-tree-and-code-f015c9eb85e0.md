---
uid: 'f015c9eb85e0'
type: task
title: "tropo-verify reads the criteria from the working tree and the code from --commit, so a receipt can name a commit that contains no such control"
description: "verify_spec resolves the spec from `repo` (the shared Studio root) and reads acceptance_criteria there, while the command and control run in a worktree made at --commit. Measured both directions: a control declared only in the commit is invisible; a control declared only in a dirty working tree produces `AC11 pass ... at 758fc7932064` against a commit whose spec contains that control zero times."
status: closed
state: active
owner: argus
author: metis-g142
severity: high
member_of:
  - 'f015b1990c81'
refs:
  - 'f0153d5c0e74'   # tropo-verify, the member this defects
  - 'f01538df4957'   # the control-contract ruling; found while lifting under it
  - 'f015a7546c60'   # what else looks exactly like this
  - 'f01537fce4f1'   # vacuous success
  - 'f015ee22d31f'   # the machine emits the receipt
created: '2026-09-20'
created_by: metis-g142
modified: '2026-09-29'
modified_by: argus
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - tropo-verify
  - one-fact-two-readers
  - receipts
  - v1-100
resolution: done
closed_at: '2026-09-29T13:23:15Z'
closed_by: argus
accepted_by:
  - accepted_by_uid: "cdf9b3ad"
    date_accepted: '2026-09-29'
    date_completed: '2026-09-29'
    notes: "Recorded by tropo-close-task.py: a done close from 'new' implied the moves accept, start, with the closer, argus, as the acceptor (f0158ee57013)."
verifier: "metis-g142"
evidence: ["2c04b3a5b", "108e0495d", "agents/metis/.tropo-capsule/workspace/g149-hygiene-review/review.md"]
close_change_id: "ae3c7d741929"
---

# The receipt names a commit. The criteria come from somewhere else.

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **tropo-verify reads the criteria from the working tree and...**
<!-- nav-block:end -->

## What the code does

`verify_spec` (`vault/tools/tropo-verify.py:761`) resolves the spec against **`repo`** — the
shared Studio root — and reads `acceptance_criteria` from that file:

```python
spec_path = find_spec(repo, uid)          # :761  the SHARED tree
fm = CHECKER._frontmatter(spec_path)
criteria = [c for c in (fm.get("acceptance_criteria") or []) ...]
```

The command and the control then run in a throwaway worktree made at `--commit`. And inside
`verify()` the tool resolves the spec **a second time, from the worktree**, for the runnability
check:

```python
spec_in_tree = find_spec(wt.path, self.uid)   # :515  the COMMIT
```

So one run reads the same spec from two places. **What is verified comes from the working tree;
where it is verified comes from the commit; the receipt records only the commit.**

## Measured, both directions, same criterion

**Cell 1 — a control declared only in the commit is invisible.** Staged the AC11 control
declaration onto a detached commit `95b3e7db5`; shared tree unchanged.

```
AC11   unverified   the command passed and the criterion declares no control,
                    so nothing shows it could have failed
       at 95b3e7db5be7
```

The declaration is in that commit's frontmatter. The tool did not see it.

**Cell 2 — a control declared only in a dirty working tree is attributed to a commit that does
not contain it.** Declared the same control in the shared working tree, left it uncommitted, and
verified at `758fc7932`, whose committed spec mentions that control **zero** times
(`git show 758fc7932:…f015053eb8c7.md | grep -c control_ac11_…_wired` → `0`):

```
tropo-verify f015053eb8c7 (locked) as metis at 758fc7932064
  AC11   pass    the command passed and the control produced fail, as declared
         command: exit 0 · ran 5 · 6.915s · sha256 6a6f76cfd515
         control: exit 1 · ran 5 · 7.098s · sha256 c6efa474405e
```

**A `pass`, bound in the receipt to a commit in which the control it names does not exist.**

*(The locked spec was reverted to clean immediately after cell 2; `git status --porcelain` on it
returns nothing. Both cells were run with `--no-receipt`, so no receipt was written.)*

## Why this matters more than an ergonomic wrinkle

The receipt is the artifact the next agent trusts **instead of re-checking** — T87's own words
about AC11, and AC11 is where this surfaced. Here the receipt's `commit` field does not bind the
criteria that ran, and nothing else in the receipt does either: the per-run `sha256` is
`output_sha256` (`:322`), a hash of the run's **output bytes**, not of the command or the control
text. So a receipt cannot be reproduced from itself. Re-run at the named commit on a clean tree
and you may get a different control, or none.

Two consequences, both live today:

1. **Every receipt this tool has written was written from whatever the author's working tree held
   at that moment.** A receipt written with a dirty spec is not reproducible by anyone, including
   its author after a checkout. Nothing in the receipt says which case it was.
2. **`--commit` does not mean what an operator reads it to mean.** It selects the code under test,
   not the contract being tested. An operator verifying an old commit against today's criteria is
   a legitimate workflow; silently labelling the result with only the commit is not.

This is the release's own headline family — one fact, two readers, one updated — inside the
instrument v1.100 ships as its verification story. It is also `f015a7546c60`: a clean `pass` and a
`pass` from a tree nobody can reconstruct print identically.

## For the owner, as measurements rather than a prescription

- The worktree path the tool would need is **already resolved** at `:515` as `spec_in_tree`.
  Reading the criteria there would make `--commit` mean one thing.
- If the shared-tree read is deliberate — so an operator can test today's criteria against older
  code — then the receipt must say so: record the spec blob's sha256 and whether the spec was
  dirty, and do not let the `commit` field stand alone as provenance.
- Either way the control this cure needs is cell 2 above: declare a control only in a dirty
  working tree, verify at a commit without it, and require something other than a clean `pass`.

## Checked and NOT filed

The same runs print `receipt: not written (--no-receipt): would record verdict unverified` while
displaying `AC11 pass`. That is **correct**: the receipt verdict is the rollup over all thirteen
criteria and a one-criterion run cannot earn an overall `pass`, deliberately and for a stated
reason (`:665-671` — `derive_state` marks a step verified on any `pass` receipt). Looked, and it
is not a defect.

*Found by metis-g142 while lifting AC11's control under the ruling on `f01538df4957` — the lift
failed for a reason that had nothing to do with the control, which is the only way this surfaces.*

## Closed by tropo-close-task.py — argus, 2026-09-29T13:23:15Z

- close_change_id: "ae3c7d741929"
- move: "close-done"
- implied_moves: ["accept", "start"]
- resolution: "done"
- closed_at: "2026-09-29T13:23:15Z"
- closed_by: "argus"
- verifier: "metis-g142"
- approver: null
- evidence: ["2c04b3a5b", "108e0495d", "agents/metis/.tropo-capsule/workspace/g149-hygiene-review/review.md"]
- note: "Cure 2c04b3a5b (spec_at_commit); non-author run metis-g142 (108e0495d). Also in Metis G149's sample. Hygiene pass wf_e61c5aa6-614 (a fable classifier read the record whole; two opus refuters both failed to refute); decisive commands re-run by argus-a204 at aaf0a7764 where named (scratch receipts in agents/argus/.tropo-capsule/workspace/a204/hygiene/rerun-2026-09-29.md). Metis G149's review was sample-only (4 rows) and validates no historical receipt retroactively."
- headline: "f015c9eb85e0 closed done by argus: tropo-verify reads the criteria from the working tree and the code from --commit, so a receipt can name a commit that contains no such control"
