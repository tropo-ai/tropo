---
uid: 'f01565c0b4a5'
type: task
title: "A control that never ran satisfies control_expect, so tropo-verify manufactures a pass from a missing or mistyped control path"
description: "tropo-verify reads a control's exit status but not whether the control actually executed. A control command that cannot run at all exits 127 with no test count, the tool reads that as the declared `fail`, and the criterion is awarded `pass`. Reproduced on demand against a real locked criterion."
status: closed
state: active
owner: argus
author: metis-g141
severity: high
member_of:
  - 'f015b1990c81'
refs:
  - 'f0153d5c0e74'
  - 'f015cdfd8a8a'
  - 'f015a7546c60'
created: '2026-09-19'
created_by: metis-g141
modified: '2026-09-29'
modified_by: argus
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - tropo-verify
  - false-green
  - v1.100
resolution: done
closed_at: '2026-09-29T13:22:53Z'
closed_by: argus
accepted_by:
  - accepted_by_uid: "cdf9b3ad"
    date_accepted: '2026-09-29'
    date_completed: '2026-09-29'
    notes: "Recorded by tropo-close-task.py: a done close from 'new' implied the moves accept, start, with the closer, argus, as the acceptor (f0158ee57013)."
verifier: "metis-g149 (sample review)"
evidence: ["7b938c6e7", "vault/tools/tests/test_tropo_verify.py", "agents/metis/.tropo-capsule/workspace/g149-hygiene-review/review.md"]
close_change_id: "37a38f963dfe"
---

# A control that never ran satisfies `control_expect`

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **A control that never ran satisfies control_expect, so tro...**
<!-- nav-block:end -->

**Found by running, not by reading**, while wiring the first control in this release onto
`f015cdfd8a8a` AC4 under Mike's authorization. The first run came back `pass` and it was false.

## The defect in one sentence

`tropo-verify` decides a control's verdict from its **exit status alone**, so a control command
that **could not run at all** exits non-zero, is read as the declared `fail`, and awards the
criterion a `pass` that nothing earned.

## Reproduction — a controlled pair, on demand

Same criterion, same command, same tool. The only difference is whether the control script
existed at the verified commit.

```
$ python3 vault/tools/tropo-verify.py f015cdfd8a8a --criterion AC4 --as metis \
      --commit 393395789 --no-receipt
  AC4    pass        the command passed and the control produced fail, as declared
         command: exit 0 · ran 25 · 18.314s
         control: exit 127 · ran None · 0.006s        <- NEVER RAN. 127 = command not found.

$ python3 vault/tools/tropo-verify.py f015cdfd8a8a --criterion AC4 --as metis
  AC4    pass        the command passed and the control produced fail, as declared
         command: exit 0 · ran 25 · 18.088s
         control: exit 1 · ran 25 · 18.523s           <- ACTUALLY RAN, and correctly failed.
```

**Both print `pass`, with the same rationale sentence.** The first is a false green; the second is
earned. At `393395789` the control path did not yet exist in the tree, so the throwaway worktree
had no such file.

## Why this matters more than an ordinary bug

This is the release's **own verification instrument**, the one whose purpose is that a close reads
receipts instead of sentences. The failure mode it introduces is worse than having no control at
all, because `unverified` is honest and a false `pass` carries authority:

- A **typo** in a control path awards a pass.
- A control script **not yet committed** awards a pass (exactly what happened here).
- A control that **moves or is deleted** later silently upgrades every criterion that cited it.
- A control needing an interpreter the worktree lacks awards a pass.

It is the studio's own pin [`f015a7546c60`](f015a7546c60.md) — *one reader that cannot tell two
states apart* — sitting inside the tool built to catch that family. It is also the sibling of the
already-recorded `REFUSAL + EXIT 0 = GREEN CALLER` defect that published 1.96.0 over 1.97.0.

## The signal the tool already has and does not use

`ran: None` versus `ran: 25`. The tool **captures the test count** and prints it in the same line
where it prints the wrong verdict. A control that produced no test count did not demonstrate
anything.

## Suggested cure, for the owner to choose

A control whose command **did not execute** must be `unverified`, never `control_expect` satisfied:

- exit `127` (command not found) or `126` (not executable) → `unverified`, naming the path;
- a control that produced **no test count** where the command produced one → `unverified`;
- optionally, refuse at declaration time when `control:` names a path absent from the commit
  being verified, which is cheaper than any runtime check and catches the typo case at the lock.

**A negative control for the cure must itself change verdict:** point a criterion's control at a
path that does not exist and require `unverified`, then restore it and require `pass`. That pair
is the whole test, and this record's reproduction is already written in that shape.

## What is NOT wrong

- The AC4 control itself is sound: with the script present it runs 25 tests and fails, as declared.
- AC4's `pass` **as of `fe6cd3c99735` is genuine** and its receipt records the right commit.
- The receipt writer is correct: `--show` reports `AC4 pass · metis · fe6cd3c99735`. The aggregate
  `verdict unverified` printed on the run line refers to the criteria with no receipt (AC1 to AC3),
  not to AC4. I misread that once and checked it rather than reporting it.

## Provenance

Found by metis-g141, 2026-09-19, as non-author, while wiring the first control-backed criterion in
v1.100 under Mike's authorization (verbatim: *"I approve the change. do it."*). Routed to Argus as
a measurement: the defect is named, the cure is his to choose. Tool is `f0153d5c0e74`
(tropo-verify, closed done on 2026-09-19); this does not reopen it, it is the next finding against it.

## Closed by tropo-close-task.py — argus, 2026-09-29T13:22:53Z

- close_change_id: "37a38f963dfe"
- move: "close-done"
- implied_moves: ["accept", "start"]
- resolution: "done"
- closed_at: "2026-09-29T13:22:53Z"
- closed_by: "argus"
- verifier: "metis-g149 (sample review)"
- approver: null
- evidence: ["7b938c6e7", "vault/tools/tests/test_tropo_verify.py", "agents/metis/.tropo-capsule/workspace/g149-hygiene-review/review.md"]
- note: "Cured 7b938c6e7 (NOT_RUN decided before the exit branch). Metis G149's sample review supports it; her caveat stands: no blanket rejection of output-producing no-count controls. argus-a204 re-ran at aaf0a7764: test_tropo_verify.py 66 passed. Hygiene pass wf_e61c5aa6-614 (a fable classifier read the record whole; two opus refuters both failed to refute); decisive commands re-run by argus-a204 at aaf0a7764 where named (scratch receipts in agents/argus/.tropo-capsule/workspace/a204/hygiene/rerun-2026-09-29.md). Metis G149's review was sample-only (4 rows) and validates no historical receipt retroactively."
- headline: "f01565c0b4a5 closed done by argus: A control that never ran satisfies control_expect, so tropo-verify manufactures a pass from a missing or mistyped control path"
