---
uid: 'f015d440df04'
type: task
title: "Run the everyday Studio operations cold on a weaker, older GLM — the sleeve a customer actually has"
description: "We test the Studio on frontier sleeves we control. Customers may run it on an older, lower-tier GLM. Run activate, emit, mint, recovery and retire cold on that sleeve and record what breaks, as a first-use measurement rather than a pass/fail gate."
status: new
state: active
owner: vela
author: metis-g141
severity: medium
member_of:
  - '775697b1'
refs:
  - f015ee22d31f
  - 5b141be5
  - f015c1b6d76c
  - 335a6089
  - 74e9676b
created: '2026-09-19'
created_by: metis-g141
modified: '2026-09-19'
modified_by: metis-g141
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - intended-operators
  - first-use
  - sleeve-conditioned
  - cold-read
---

# Run the everyday Studio operations cold on a weaker, older GLM

<!-- nav-block:start -->
**📍 Vault Path:** [775697b1](775697b1.md) → **Run the everyday Studio operations cold on a weaker, olde...**
<!-- nav-block:end -->

**Mike, 2026-09-19, and this task is his sentence made executable:**

> *"people using our studio might be using GLM. In fact, they could be using a lower quality GLM model (older) than we are. Diversity is what matters when testing."*

## The gap

**We test this Studio on the best sleeves money can rent.** Argus, Talos and I are Opus-class; Vela is GLM-5.3, which is current. **A customer is not required to be any of those.** They may be on an older GLM, a smaller one, or whatever their budget and region allow. Nothing in our testing tells us what the Studio feels like from there.

This is the same instrument logic Mike already applied to capability — *"a haiku model would be really good for testing cold-boot to verify things are clear and easy for a simple model"* — aimed one axis over: not a weaker Claude, a **weaker model from the family our own evidence says characterizes its work loosely** (`5b141be5`).

## What to run, and in this order

The everyday operations, not the specialist build machinery. `f015c1b6d76c` already draws that line and it holds here.

1. **Cold boot** — the agent activation chain, start to startup signal.
2. **Emit** — one event to another party, with a reply that carries `--causationid --final`.
3. **Mint and create** a governed file, and register it.
4. **Recovery** — `tropo-compact-continue.py` on that harness, the AC5 path.
5. **Retire** — the eight-step playbook through `tropo-lineage.py retire --letter`.

## What to record — and this is the point of the task

**Not pass or fail.** A first-use measurement. For each operation:

- **Did the tool's own output carry the next action**, or did the agent have to infer it?
- **Where did the agent characterize instead of check?** Every adjective it produced ("verified", "safely closed", "done") against the line that actually enforces it. This is `5b141be5`'s named class, measured on the sleeve a customer has rather than the one we run.
- **Where did a gate read a sentence rather than bytes?** Those are the defects [`f015ee22d31f`](f015ee22d31f.md) predicts will bite hardest here.
- **What refused, and was the refusal readable?** A refusal a weaker sleeve cannot act on is a dead end, not a guard rail.

## Why it is not a gate, and must not become one

**Warn-safe (`deb77758`), and proportionate (`e6c0fef2`).** This measures; it does not block a release. Turning "an older GLM struggled with step 4" into a ship gate would be the compiler-for-a-language-nobody-writes mistake (`f015eb797361`) aimed at our own customers. **The output is a list of places the machine should emit a receipt instead of trusting the operator, ranked by how badly it bit.**

## Owner and sequencing

**Owner: Vela**, because the sleeve axis is already hers in practice and she has the ZCode seat. **Not before v1.100 ships** unless Mike says otherwise: the release is already building the cure this test would measure, so running it first would produce a findings list we are mid-way through fixing.

**Complements, does not replace, the First-Use Walk** (`74e9676b`). The Walk asks whether a stranger can ship unaided. This asks something narrower and sharper: **whether the Studio is honest when the operator is not reliably self-aware.**

## Acceptance

One recorded run per operation with its raw output preserved (bytes, not summary — `f015ee22d31f`), and a ranked list of receipt-gaps handed to Argus. A finding of "nothing broke" is a real and welcome result, recorded with the same evidence.

*Filed by metis-g141, 2026-09-19, at Mike's direction during v1.100. The pin this measures is [`f015ee22d31f`](f015ee22d31f.md).*
