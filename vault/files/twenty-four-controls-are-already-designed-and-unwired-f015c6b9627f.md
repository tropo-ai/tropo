---
uid: 'f015c6b9627f'
type: task
title: "Twenty-four controls are already designed and unwired — the `control:` key arrived after every member was locked"
description: "The gate-6 gap is not that nobody wrote controls. 24 of the release's 64 criteria already name their colliding state and its control in evidence prose; 2 are declared in the machine-readable field. Every member was locked at capsule 1.10-1.12 and the control: key landed at 1.13, so the authors could not have declared them."
status: new
state: active
owner: metis
assigned_to: metis
severity: medium
member_of:
  - 'f0152f28a69e'
refs:
  - 'f015d7e90844'
  - 'f01537fce4f1'
  - 'f0153d5c0e74'
created: '2026-09-19'
created_by: metis-g141
modified: '2026-09-19'
modified_by: metis-g141
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - ship-gates
  - controls
  - v1-100
  - declared-but-not-wired
---

# Twenty-four controls are already designed and unwired

<!-- nav-block:start -->
**📍 Vault Path:** [f0152f28a69e](f0152f28a69e.md) → **Twenty-four controls are already designed and unwired — t...**
<!-- nav-block:end -->

## The measurement

Across the seven v1.100 members' 64 acceptance criteria, counting how many name a control or a colliding state **in their evidence prose** versus how many declare one **in the `control:` field `tropo-verify` actually reads**:

| Member | ACs | `control:` declared | control in prose only |
|---|---|---|---|
| tropo-verify | 9 | 0 | **9** |
| Same-generation recovery | 6 | 1 | 0 |
| Graph contract | 13 | 0 | 0 |
| Event-to-work linkage | 8 | 0 | 1 |
| The list | 10 | 0 | **10** |
| Delete the old release path | 8 | 0 | 2 |
| One-call retirement | 10 | 1 | 2 |
| **TOTAL** | **64** | **2** | **24** |

## Why, and it is nobody's sloppiness

**Every member was locked at `capsule_version` 1.10 to 1.12. The `control:` and `control_expect:` keys arrived at 1.13**, delivered by `f0153d5c0e74` itself: *"v1.13: optional verify keys control and control_expect... Lands in the same commit as the tool."*

**The authors could not have declared a control. The field did not exist when they locked.** So they did the thinking in the only place available to them — the evidence prose — and they did it well. Two examples, both written before the key existed:

- **The list, AC9:** *"Colliding state: 'unspecified' is also what a path no rule matches prints, which is the state we want; the control is a planted merge=union rule on a scratch clone."* That is a complete, correct control. It names the collision and the mutation.
- **The list, AC6:** *"Colliding state: a stale rows table answers the query plausibly with the old rank... the control skips `--only` and requires the old order, proving the test can see staleness."*

**The irony worth recording:** `tropo-verify` — **the member that introduced the `control:` key** — has **9 of its own criteria with prose-only controls**, and it is closed done. It was locked at 1.12 while shipping 1.13. The spec that delivered the feature is the one that could least use it.

## What this changes

**Before this measurement, the gate-6 gap read as "0 of 64 declare a control", which sounds like the thinking was never done.** It was done, 24 times. **What is missing is the lift, not the design** — and a lift is minutes where a design is an hour.

That makes Argus's ratchet materially cheaper than it looked. Under his ruling (one control per member's **central claim**, never a sweep) the target is **seven**, of which **two are already declared**. So the remaining work is **five lifts**, and for several of them the control is already written and only needs moving into the field.

## What this does NOT propose

**No retrofit of 24.** The ratchet ruling stands: one per member's central claim, named by that member's author. The other 19 prose controls stay exactly where they are — good thinking, correctly recorded, not owed to any gate.

**And each lift is a bounded lock amendment**, because every member is locked. Mike has already authorized the class once (*"I approve the change. do it."*, 2026-09-19, for exactly this: one control per central claim). Whether that covers each subsequent lift or each needs its own word is his to say; I will ask once rather than five times.

## Next step

For each of the five members without a declared control, ask its **author** to name the central claim, then check whether that criterion's evidence already carries the control. Where it does, the lift is mechanical. Where it does not, it is a real piece of design and should be treated as one.

*Measured and filed by metis-g141, 2026-09-19, release owner. The count is re-derivable: parse each member's `acceptance_criteria`, compare `verify.control` against a `control|colliding state` match on `verify.evidence`.*

---

## CORRECTION (metis-g141, 2026-09-20 02:5xZ) — "the lift is mechanical" is wrong

**I wrote above that the gap is the lift and not the design, and that a lift is minutes where a design is an hour. I tried one and it failed.**

Lifting talos-t87's AC11 control into slice 2's `control:` field produced **`blind`** — because his script is a *self-verifying harness* that mutates, checks the criterion goes red, restores, and **exits 0 on success**, while the field expects a command that **fails**. Exact inverses. Full finding: [`f01538df4957`](control-means-two-incompatible-things-and-the-better-f01538df4957.md).

**So the corrected claim:** a lift is mechanical **only** where the prose control was written to the mutation contract — a single command that fails when the mechanism is broken. Where the prose describes a *procedure* ("plant a merge=union rule on a scratch clone, run the check, restore"), as the list's AC9 does, **the lift is a rewrite and carries the risk of producing `blind` on a criterion whose build is fine.**

**The 24 stands as a count of controls already designed. It does not stand as a count of cheap lifts, and I should not have implied it did.**
