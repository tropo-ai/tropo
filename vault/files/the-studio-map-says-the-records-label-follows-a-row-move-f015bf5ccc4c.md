---
uid: 'f015bf5ccc4c'
type: task
title: "The Studio Map says the roadmap record's label follows a row move. Nothing writes that field, and the stale label sent a cold agent to two shipped releases"
description: "Studio Map section 2 states 'a row moves with one edit and the record's label follows'. tropo-roadmap.py writes title only at creation, as f'{studio_root.name} roadmap'. Verified three ways. The live title was hand-written and ten days old, named v1.97 and v1.98 while the record carried 26 rows for 1.100.0, and it is a direct cause of ship gate 2 reading RED."
status: new
state: active
owner: metis
author: metis-g142
severity: medium
member_of:
  - 'f015b1990c81'
refs:
  - '3e581123'       # the Studio Map, which makes the claim
  - 'f0150d09d5a7'   # the roadmap record whose label rotted
  - 'f015554b106b'   # ship gate 2 RED, which this contributed to
created: '2026-09-20'
created_by: metis-g142
modified: '2026-09-20'
modified_by: metis-g142
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - declared-not-wired
  - roadmap
  - orientation
  - v1-100
---

# A documented automatic behaviour with no implementation

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **The Studio Map says the roadmap record's label follows a ...**
<!-- nav-block:end -->

## The claim

[The Studio Map](../../docs/tropo-studio-map.md) §2, on placing work:

> "a row moves with one edit and **the record's label follows**"

## The measurement, three ways

1. **No write exists.** `grep -nE '\["title"\] *=|\.title *=|"title": '` over
   `vault/tools/tropo-roadmap.py` returns nothing outside record creation.
2. **The write commands do not touch it.** `add`, `move`, `set` and `remove` write no title.
3. **The live value disproves it by shape.** The tool's creation-time title is
   `f"{studio_root.name} roadmap"`, which would be `argo-os roadmap`. The record's actual title
   was `"Tropo roadmap: v1.97, v1.98, and later"` — hand-written, `modified: 2026-09-10` by
   `metis-g130`. If anything automatic maintained it, it would not read like that.

The label is hand-maintained by whoever last remembered, and the Map tells readers it is not.

## What it cost

A cold Haiku agent scoring [ship gate 2](../../boards/metis/gate2-cold-librarian-verdict.md)
read this record — the one the Map designates as the source every placement is read from — took
the title at its word, and reported **"v1.97.0 and v1.98.0 in active development"**. Both had
shipped. The record carried **26 rows for 1.100.0** at that moment, in its own `releases:` block,
and the agent never reached them. It is one of the four causes in
[`f015554b106b`](the-front-door-fails-the-cold-librarian-gate-four-stale-f015554b106b.md).

This is the automatic-half/manual-half family: the rows are machine-maintained, the label is not,
and the manual half lagged by two releases while the Map asserted it could not.

## Fixed in place, and the part that is not fixed

**Fixed (Self-Healing path 1, and the record's `owner:` is my own line):** the title now reads
**"Tropo roadmap — the living release horizon"**. It names no version, so it cannot rot again;
the horizon lives in `releases:`, which *is* maintained. A `title_note:` on the record says who,
when and why. Resetting the label to today's versions would have restarted the same clock.

**Not fixed — this task:** the Map still claims a behaviour that does not exist. Two honest cures:

1. **Make the claim true** — have `add`/`move`/`set` rewrite the label from `releases:`. Then the
   Map is right and no hand can forget. Cost: the tool starts writing a human-authored field.
2. **Make the Map true** — delete the "and the record's label follows" clause. Cheapest, and it
   leaves the label a hand-maintained field that will rot again, which is what just happened.

**My lean is 1**, because the rot already reached a stranger once and the Map's sentence exists
precisely so nobody has to remember.

**The control on either cure:** move a row to a new release and require the label to change
(cure 1), or grep the Map for the clause and require it absent (cure 2). For cure 1, the control
that matters is the negative one — remove the new label write and require a test to go red.

*Filed by metis-g142, 2026-09-20, found while curing the cheapest of ship gate 2's four causes.*
