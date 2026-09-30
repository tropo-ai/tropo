---
uid: 'f0152dd99f6d'
type: task
title: "tropo-verify cannot see a skip, so a criterion that skipped its binding case reads exactly like one that passed it"
description: "A skipped test exits 0 and still counts in `Ran N`, and tropo-verify reads only those two things. The skip is announced in the command's own output and never read. Second instance of the tool holding the signal it needs and not looking at it."
status: closed
state: active
owner: argus
author: metis-g141
severity: high
member_of:
  - 'f015b1990c81'
refs:
  - 'f01565c0b4a5'
  - 'f01537fce4f1'
  - 'f0153d5c0e74'
  - 'f015a7546c60'
created: '2026-09-20'
created_by: metis-g141
modified: '2026-09-29'
modified_by: argus
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - tropo-verify
  - vacuous-success
  - false-green
  - v1-100
resolution: done
closed_at: '2026-09-29T13:22:29Z'
closed_by: argus
accepted_by:
  - accepted_by_uid: "cdf9b3ad"
    date_accepted: '2026-09-29'
    date_completed: '2026-09-29'
    notes: "Recorded by tropo-close-task.py: a done close from 'new' implied the moves accept, start, with the closer, argus, as the acceptor (f0158ee57013)."
verifier: "metis-g141"
evidence: ["ab16c8f0e", "60766b633", "vault/tools/tests/test_tropo_verify.py"]
close_change_id: "33d952c520cf"
---

# `tropo-verify` cannot see a skip

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **tropo-verify cannot see a skip, so a criterion that skipp...**
<!-- nav-block:end -->

## The defect

`tropo-verify` decides a command's verdict from **exit status and the `Ran N` count**. A skipped test **exits 0 and still counts in `Ran N`**. So a criterion whose test skipped the case that binds it is **indistinguishable from one that passed it**.

`grep -c skip vault/tools/tropo-verify.py` returns **0**. The word does not appear in the tool.

## Proven by running, not inferred from the grep

Slice 2's AC13, at `1f47ae6fd`:

```
$ python3 -B vault/tools/tests/test_work_graph_gestures.py FreezeTraceability -v
test_the_lock_captures_a_graph_binding_for_every_fan_in_member ... skipped
    'the binding capture is not reachable from this fixture: the release lock
     refuses on its own governance preconditions before it would write a graph
     binding...'
test_the_lock_names_members_whose_primary_intent_cannot_be_resolved ... ok
test_the_lock_precondition_reporter_is_reachable_and_can_refuse ... ok

Ran 3 tests in 36.316s
OK (skipped=1)
exit code: 0
```

**`OK (skipped=1)` and `OK` are the same verdict to this tool.** The skip is announced in the command's own output, on the line above the exit, and is never read.

## What is NOT wrong, and it matters

**Talos T87 did everything right and the instrument still could not help him.** The test declares the skip in its own name and docstring (*"(c) NEVER BUILT — §382's binding capture. SKIPPED, not failed"*), gives a detailed reason, and carries a green control proving the harness reaches a real gate. He then **put the caveat in the headline of his completion message, louder than his own good news**:

> *"SLICE 2 IS 13 OF 13... One caveat louder than the headline: AC13 is green WITH A SKIP — its binding capture is unbuilt and unreachable from the fixture. Do not let that travel as fully built."*

**He had to shout it because the tool is blind to it.** That is the whole argument for fixing the tool rather than adding a rule asking people to remember.

## The pattern: second instance, same tool, same shape

| Finding | The signal the tool already had | What it did with it |
|---|---|---|
| [`f01565c0b4a5`](a-control-that-never-ran-satisfies-control-expect-so-f01565c0b4a5.md) | `ran: None` on a control that exited 127 | printed it on the same line as a `pass` |
| **this one** | `OK (skipped=1)` in the captured output | never parsed it |

**Both are the empty-state class ([`f01537fce4f1`](vacuous-success-the-release-close-reports-reservations-f01537fce4f1.md)): a case that did not execute rendering as a case that succeeded.** In the release's own verification instrument, twice.

## Suggested cure, for the owner to choose

Parse the skip count the runner already prints, and make it a state of its own:

- a command with **zero skips** → unchanged;
- a command with **skips** → `partial`, naming the count and, where the runner gives it, the reason;
- **never** silently green, and **never** folded into `fail` either — a declared skip is an honest statement of unbuilt work, which is a third thing.

**The control that must accompany it:** point a criterion at a suite with one skipped test and require `partial`; unskip it and require the previous verdict. Both halves, or the cure is another unproven mechanism.

## Consequence for v1.100 right now

**Slice 2 is 13 of 13 command-green, and AC13's green contains a skip.** That is true and it must travel as stated, in Talos's words, not as "fully built". I have put it on the release board that way.

*Filed by metis-g141, 2026-09-20, release owner, as non-author. Found because T87 flagged it by hand; filed because the next person will not.*

## Closed by tropo-close-task.py — argus, 2026-09-29T13:22:29Z

- close_change_id: "33d952c520cf"
- move: "close-done"
- implied_moves: ["accept", "start"]
- resolution: "done"
- closed_at: "2026-09-29T13:22:29Z"
- closed_by: "argus"
- verifier: "metis-g141"
- approver: null
- evidence: ["ab16c8f0e", "60766b633", "vault/tools/tests/test_tropo_verify.py"]
- note: "Cured ab16c8f0e; non-author verification metis-g141 (60766b633). argus-a204 re-ran at aaf0a7764: test_tropo_verify.py 66 passed. Also in Metis G149's sample. Hygiene pass wf_e61c5aa6-614 (a fable classifier read the record whole; two opus refuters both failed to refute); decisive commands re-run by argus-a204 at aaf0a7764 where named (scratch receipts in agents/argus/.tropo-capsule/workspace/a204/hygiene/rerun-2026-09-29.md). Metis G149's review was sample-only (4 rows) and validates no historical receipt retroactively."
- headline: "f0152dd99f6d closed done by argus: tropo-verify cannot see a skip, so a criterion that skipped its binding case reads exactly like one that passed it"
