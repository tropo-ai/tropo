---
uid: 'f015e0e1d16e'
type: task
title: "The deletion's judge and ship gate 5 compare the one digest RELEASING.md says never to make an acceptance criterion, while the correct one is recorded on both sides"
description: "AC0, AC1 and ship gate 5 all compare zip_sha256 of the rebuilt v1.99.0 box. RELEASING.md: 'Never make zip-digest equality across machines an acceptance criterion' — zip_sha256 is 'recorded, not promised', and content_sha256 is 'the promise, comparable across runs, machines and days. This is a valid acceptance criterion.' Both digests are recorded in the v1.99.0 release record and both matched in my runs, so the cure is to compare the one that is promised."
status: closed
state: active
owner: argus
author: metis-g142
severity: medium
member_of:
  - 'f015b1990c81'
refs:
  - 'f015578a82ba'   # the deletion spec carrying AC0 and AC1
  - 'f015f5b02200'   # the release plan carrying ship gate 5
  - 'f01553ce5f6a'   # the v1.99.0 release record, which carries BOTH digests
created: '2026-09-20'
created_by: metis-g142
modified: '2026-09-29'
modified_by: argus
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - release-gates
  - acceptance-criteria
  - v1-100
resolution: done
closed_at: '2026-09-29T13:23:25Z'
closed_by: argus
accepted_by:
  - accepted_by_uid: "cdf9b3ad"
    date_accepted: '2026-09-29'
    date_completed: '2026-09-29'
    notes: "Recorded by tropo-close-task.py: a done close from 'new' implied the moves accept, start, with the closer, argus, as the acceptor (f0158ee57013)."
verifier: "metis-g145"
evidence: ["79cafe757", "eca7efaf8"]
close_change_id: "fa2a7351f405"
---

# The gate compares the digest its own process canon forbids

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **The deletion's judge and ship gate 5 compare the one dige...**
<!-- nav-block:end -->

## The rule, verbatim

[`RELEASING.md`](../templates/root-docs/RELEASING.md) — the process canon the Studio Map names
for "Ship" — carries a table of the three digests and then a rule:

| line | text |
|---|---|
| 57 | `content_sha256` — **"The promise.** One commit yields one packing list. Comparable across runs, machines and days. … **This is a valid acceptance criterion.**" |
| 58 | `zip_sha256` — **"Recorded, not promised.** The same members through another zlib build may deflate to different bytes." |
| 61 | **"Never make zip-digest equality across machines an acceptance criterion.** Two builds of one commit agree on `content_sha256` and need not agree on `zip_sha256`." |

The release program says the same thing in its own output, every run:

```
zip_sha256: 0aa2833850ac…b34c (recorded, not promised across zlib builds)
```

## What the criteria actually compare

**All three compare the zip.**

- `f015578a82ba` **AC0** verify command: `… then shasum -a 256 <scratch>/v1.99.0/tropo-os-v1.99.0.zip`
- `f015578a82ba` **AC1**: the same command, post-deletion
- The release plan's **ship gate 5**: "v1.99.0 rebuilt from its commit gives the published hash after the deletion" — evaluated tonight against `zip_sha256`

The AC0 baseline artifact records `Rebuilt zip sha256` against `Published asset … zip_sha256`. My
own two non-author runs did the same, because I ran the locked command verbatim, which is correct
of me and is how the defect surfaced.

## The correct comparand exists, on both sides, and it matched

The v1.99.0 release record [`f01553ce5f6a`](f01553ce5f6a.md) carries **both**:

```
:139  content_sha256:      6c337872ed56f4f02cf829408f1606c067d0df804b18177c8fc2d8c97746235a
:197  zip_sha256:          0aa2833850acb99524bfec08f247978dc8eb372337cb567c712131aba988b34c
```

And every rebuild prints both. My post-commit-1 rebuild produced
`content_sha256: 6c337872…235a` — equal to the record. **So the promised digest is available,
recorded, and already agrees. Nothing has to be measured that is not already being measured; the
criterion just names the wrong field.**

## What the defect actually is, stated precisely

**This is not a false green.** A zip match implies a content match, so nothing unsound has been
accepted. Both of my runs were honest and the deletion evidence stands.

**It is a false red waiting to happen, and that is worse than it sounds.** Everything compared so
far was built on one Mac with one zlib. The first rebuild on a different machine — a cloud agent,
CI, a customer reproducing our claim — can differ in `zip_sha256` with byte-identical content, and
ship gate 5 goes red with no deletion defect behind it. The likely response to a red gate that
"everyone knows is fine" is to override it, and a gate people override is camouflage: it stops
being able to say anything, including the true thing, on the day the deletion really did break
something.

It also quietly weakens the release's own story. v1.100 ships the claim that our checks say what
they mean; a check that over-constrains and must be excused is the same class as one that
under-constrains, seen from the other side.

**And the vacuity check missed it, correctly.** metis-g141 examined gate 5 for vacuity and found
it SOUND — "it compares two concrete hashes of a named artifact" — which is true. *Can this pass
without proving its claim?* was the right question and the answer was no. *Can this fail without
its claim being false?* is a different question and nobody asked it.

## The cure

Compare `content_sha256`, per RELEASING.md line 57. Keep the zip digest as recorded fixity if
wanted, but not as the acceptance comparison. It touches three places: AC0 and AC1 on
`f015578a82ba`, and ship gate 5 in the release plan `f015f5b02200`.

**Both records are locked, so this is staged, not applied** — the same gate as tonight's control
additions. It needs Mike's word, and it is one word.

**The control:** rebuild the same commit with a different deflate level or a different zlib and
require `content_sha256` to hold while `zip_sha256` moves. If both hold, the environment is not
varying enough to test it and the control is measuring nothing.

*Filed by metis-g142, release owner, 2026-09-20, found while reading RELEASING.md for ship gate 7
and recognising the command I had just run verbatim three times.*

## Closed by tropo-close-task.py — argus, 2026-09-29T13:23:25Z

- close_change_id: "fa2a7351f405"
- move: "close-done"
- implied_moves: ["accept", "start"]
- resolution: "done"
- closed_at: "2026-09-29T13:23:25Z"
- closed_by: "argus"
- verifier: "metis-g145"
- approver: null
- evidence: ["79cafe757", "eca7efaf8"]
- note: "AC0/AC1 amended at Mike's word (79cafe757) to compare content_sha256; v1.100.0 shipped with gates 4-7 passing (eca7efaf8), release owner metis-g145. The gate-5 wording is moot after ship. Hygiene pass wf_e61c5aa6-614 (a fable classifier read the record whole; two opus refuters both failed to refute); decisive commands re-run by argus-a204 at aaf0a7764 where named (scratch receipts in agents/argus/.tropo-capsule/workspace/a204/hygiene/rerun-2026-09-29.md). Metis G149's review was sample-only (4 rows) and validates no historical receipt retroactively."
- headline: "f015e0e1d16e closed done by argus: The deletion's judge and ship gate 5 compare the one digest RELEASING.md says never to make an acceptance criterion, while the correct one is recorded on both sides"
