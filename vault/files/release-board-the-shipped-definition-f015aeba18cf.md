---
uid: f015aeba18cf
type: board-definition
name: release-board
title: The release board
description: 'The governed definition the release board renders from: the declared horizon including empty releases, what is placed, what is open and unplaced, and what carries a label but no row. The renderer uses this `title:` as the board''s own heading, so it must stay exactly "The release board" — it is not free record-naming space.'
intent: custom
scope: query
author: talos-t68
state: active
status: active
created: 2026-09-11
created_by: talos-t68
modified: 2026-09-11
modified_by: talos-t68
extraction_scope: ship
governed_by: 8dd772a0
member_of:
  - 2d5f9b04
refs:
  - f015bc9a82a5
  - f015c2b90e47
  - f0150d09d5a7
schema_version: 2
sections:
  - title: Horizon
    query: all where type is roadmap and state is active
    render: table
    columns:
      - releases
    null_result: '— No roadmap yet. That is a valid state. —'
  - title: Placed
    query: all where type is roadmap and state is active
    render: table
    columns:
      - rows
    null_result: '— Nothing placed yet. —'
  - title: Ungroomed
    query: all where type is one of task, design-brief, dev-spec, design-spec, test-spec
    render: list-with-links
    columns: []
    null_result: '— No open unplaced work. —'
  - title: Not on the roadmap
    query: all where type is one of task, design-brief, dev-spec, design-spec, test-spec
    render: list
    columns: []
    null_result: '— Every label matches a row. —'
tags:
  - board-definition
  - roadmap
  - release-board
---

# The release board — shipped definition

<!-- nav-block:start -->
**📍 Vault Path:** [2d5f9b04](2d5f9b04.md) → **The release board**
<!-- nav-block:end -->

*The governed `board-definition` that [`tropo-render-roadmap.py`](../tools/tropo-render-roadmap.py)
reads to render `boards/roadmap.html`. Authored for [the R1 roadmap work model
contract (`f015bc9a82a5`)](roadmap-work-model-living-placements-release-board-and-f015bc9a82a5.md)
§6, which specifies this definition's `name`, `intent`, `scope` and
`extraction_scope`, and names [the open design-briefs board (`5753054f`)](5753054f.md)
as the shape to model.*

---

## Why this file exists

The renderer has always known how to draw this board. Until now it drew it from a
constant compiled into the tool — `DEFAULT_DEFINITION` — and reported, honestly,
`"shipped default (no governed release-board found)"` every time it ran.

That fallback works, and it was tested. It is not the same thing as a governed
definition, and §6 committed to the governed one. The difference is not cosmetic:
a definition in the Vault is a governed artifact with a UID, an author, a state
machine and validation at check-in. A constant in a Python file is none of those,
cannot be referenced by another record, and changes without leaving a trace.

**The fallback stays.** A box whose Vault has no release-board definition still
renders a board rather than refusing, which is the behaviour a customer's first
render depends on. This file is what the renderer finds *first* when it is present.

## The four sections, and why each one

The board answers four questions in order, and the fourth is the one that earns
the board its keep:

1. **Horizon** — every declared release, *including the empty ones*. An empty
   release is a real planning statement ("1.98.0 exists and nothing is on it
   yet"), so it renders rather than vanishing.
2. **Placed** — the rows, in source order, with each record's title, type, status
   and owner read **live from source** at render time. A row never copies them.
3. **Ungroomed** — open work carrying no placement. This is the queue.
4. **Not on the roadmap** — work whose frontmatter carries a `target_release:`
   label that matches no row on the roadmap. This is the drift detector: it
   catches the case where a record *believes* it is on a release and the roadmap
   disagrees. Nothing else surfaces that disagreement.

Each section's `null_result` is written as a sentence rather than a dash, because
an empty section on a planning board should say which valid state it is in.

## What this definition does not do

It does not render. It does not contain rendered data. Per the capsule's
governance rules, a definition is read-only at rendering time — the renderer reads
it and never writes back. Regenerating the board does not create a new definition
entry; it re-reads this one.

## Verification

The renderer's `load_definition()` takes the name of the board it wants
(`release-board` by default; `work-view` is the other shipped definition). It
accepts a file as that governed definition only when it carries
`type: board-definition`, contains the name in its first 2048 bytes, resolves
`name` to exactly that name, and has a non-empty `sections:`. All four hold here
for `release-board`.

**Measured, not asserted.** The board was rendered twice to the *same* output path
seconds apart — once with this file present, once with it moved aside so the
renderer fell back — and the two diffed. Rendering to different paths does not
test this: the renderer computes link hrefs relative to the output location, so a
scratch path manufactures hundreds of spurious differences that say nothing about
the definition.

The result: **every rendered row, column, section and heading is identical.** The
only differences are the render timestamp and one provenance line, which changes
from `shipped default (no governed release-board found)` to naming this file. That
line is the whole observable effect, and it is the point — the board now declares
it rendered from a governed artifact rather than from a constant.

A first draft of this section claimed the two renders were "byte-identical." They
are not, and the difference is precisely the thing worth knowing. The claim was
written before the diff was run.

---

*Authored by Talos T68, 2026-09-11, for R1 §6.*
