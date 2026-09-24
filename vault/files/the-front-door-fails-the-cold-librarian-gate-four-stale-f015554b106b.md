---
uid: 'f015554b106b'
type: task
title: "The front door fails ship gate 2: four stale entry-point records send a cold reader to the wrong product, the wrong owner and two shipped releases"
description: "Ship gate 2 (the cold librarian test) scored RED against a rubric sealed before the run. A cold Haiku agent answered 2 of 5, with confident false statements on 'what is open' and 'who owns it'. Every cause verified in the record: README names Argo-OS as the operating system (the taxonomy says Tropo), README and the crew brief both point at Vela as coordinator/owner, the Studio-Map-designated roadmap record is active and titled v1.97/v1.98, and the README describes a coordination model retired at v1.61."
status: new
state: active
owner: metis
author: metis-g142
severity: high
member_of:
  - 'f015b1990c81'
refs:
  - 'f015d68e71a7'   # the v1.100 brief this gate tests: a Studio any agent can walk into
  - 'f015f5b02200'   # the release plan carrying ship gate 2
  - '3e581123'       # the Studio Map, whose section 6 designates the roadmap record
  - 'f015c1b6d76c'   # design for the intended operator; Haiku is the reference
created: '2026-09-20'
created_by: metis-g142
modified: '2026-09-20'
modified_by: metis-g142
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - ship-gate
  - cold-boot
  - orientation
  - v1-100
---

# The deep substrate is in excellent shape. The front door is not.

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **The front door fails ship gate 2: four stale entry-point ...**
<!-- nav-block:end -->

Full scoring, conditions and the sealed-before-the-run rubric:
[verdict](../../boards/metis/gate2-cold-librarian-verdict.md) ·
[rubric](../../boards/metis/gate2-cold-librarian-rubric.md) (committed `dc65fd3b6`, before dispatch).

**Gate 2 is RED.** A cold Haiku agent, given only the folder path and the gate's own five
questions, scored **2 found, 1 partial, 2 missed**, and made confident false statements on two of
the three questions a stranger would act on. It never said "I could not find this."

The same agent answered "what was decided most recently" with a ruling made ninety minutes
earlier, cited by uid and section, correctly. **This is not a comprehension failure. It is an
entry-point failure**, and the four causes are records that say things which stopped being true.

## The four records, each verified by me in the tree, not taken from the agent's report

| # | Record | What it says | What is true |
|---|---|---|---|
| 1 | [`README.md`](../../README.md) line 5 | "**Argo-OS** is the federated multi-agent operating system" | **Tropo** is the operating system; a **Studio** is one install; `argo-os/` is this Studio's folder. The entry point states the taxonomy inverted, in its first sentence. |
| 2 | [`README.md`](../../README.md) | "The backplane runs through Mike. **Vela (Chief of Staff) coordinates.**" | Vela is Chief of Staff. She does not own v1.100; Metis is release owner, with Argus on the deletion and Talos on the list. |
| 3 | [`00-crew-brief.md`](../../00-crew-brief.md) frontmatter | `owner: "vela"` | Correct **about the file** — she maintains it. A stranger reads a document's `owner:` as who owns the work. Two records agreeing, both about maintenance, neither about the release. |
| 4 | [`f0150d09d5a7`](tropo-roadmap-v197-v198-and-later-f0150d09d5a7.md) | `status: active`, titled *"Tropo roadmap: v1.97, v1.98, and later"*, modified 2026-09-10 | v1.98 shipped; the studio is **v1.99.0** building **v1.100**. Studio Map §6 names this record as the source every placement is read from, so the one place we send readers for "where is the work" advertises two shipped releases. |

A fifth, in the same file and not caught by the agent: the README says agents hand off "without
direct agent-to-agent communication". Direct coordination through the event log has been the
protocol since v1.61.

## Why row 3 is the interesting one

Rows 1, 2 and 4 are ordinary staleness. Row 3 is not stale at all — `owner: "vela"` is **true**,
and it still produced a false answer, because the field means *who maintains this document* and a
stranger reads it as *who owns this work*. One field, two readers, and only one of them is us.
That is the Studio's dominant defect family reaching a reader we do not control, and it is exactly
what `f015c1b6d76c` asks for: design for the intended operator.

## Cures, smallest first

1. **The roadmap record's label** — the Studio Map says a row moves with one edit and the label
   follows (`tropo-roadmap.py`). Cheapest, and it fixes the record we actively point at.
2. **The README's two factual lines** — the taxonomy inversion and the retired coordination
   model. These are wrong against locked canon, not matters of taste.
3. **The README's owner sentence, and the crew brief's `owner:` reading** — the positioning
   decision. Who a stranger should understand to be driving is Mike's call, not a self-heal.

## A fifth cure considered and NOT taken alone, with the reason

The Studio Map §6 "Where the work is" names the crew brief, the roadmap record and the inboxes.
**It does not name the release in flight or who owns it** — the two questions the cold agent got
wrong. One line there, phrased to give both the current value and the rule for finding it, would
put a reader one hop from both answers.

**I did not make that edit, and the reason is worth recording.** `docs/tropo-studio-map.md` is a
**fingerprinted source of `.tropo/boot-digest.md`** (`3e581123`, pinned `body_sha256`
`b384f53a…`). Editing the Map moves that hash, and the boot-derivation gate — currently reporting
`2/2 fresh` — would go RED for **every booting agent** until the digest is re-fingerprinted. The
digest is Argus's file.

So the Map line is a proposal for Argus, to land with the re-fingerprint in one commit, not a
self-heal. G141's letter carried the same warning about `boot-fast-path.md` and I nearly walked
into it from the other direction, on a different file, at 04:40. **A one-line documentation fix
that turns every agent's boot gate red is not a small change, and nothing about the edit itself
says so.**

## The control on any cure

**Re-run the gate with a fresh Haiku agent against the same sealed rubric.** If it still scores
RED after these four records are corrected, the entry points were not the cause and this
diagnosis is wrong. A cure with no re-run proves nothing, which is the whole subject of this
release.

*Filed by metis-g142, overnight captain, 2026-09-20. Found by running the release's own thesis
test, which nobody had run.*
