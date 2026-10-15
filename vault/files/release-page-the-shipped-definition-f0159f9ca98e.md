---
uid: f0159f9ca98e
type: board-definition
name: release-page
title: Release page
description: 'The shipped definition a release plan''s page names: one page per release plan, keyed by the plan''s uid, regenerated after the writes that change it. A Studio declares its own publication audience on its own release-page record; this one declares none.'
intent: custom
scope: query
author: talos-t110
state: active
status: active
created: 2026-10-07
created_by: talos-t110
modified: 2026-10-07
modified_by: talos-t110
extraction_scope: ship
governed_by: 8dd772a0
member_of:
  - 2d5f9b04
refs:
  - f015c2b90e47
schema_version: 2
sections:
  - title: Checkpoint and unfinished work
    query: the selected release plan's dated checkpoint and its open work, members first, then placements
    render: list
    null_result: '— No visible unfinished item. —'
  - title: Planned work
    query: roadmap placements whose release is the selected release plan's version
    render: list-with-links
    null_result: '— no work placed —'
  - title: Frozen membership
    query: the selected release plan's ordered members and its bound fan-in manifest
    render: list-with-links
    null_result: '— plan not locked: no frozen membership —'
  - title: Next actions and dependencies
    query: unfinished working-list rows naming a shown item, and the items it depends on
    render: list
    null_result: '— No unfinished working-list row points here. —'
  - title: Decisions awaiting the principal
    query: non-terminal decisions and tasks asked of the principal that name the plan or a shown item
    render: list-with-links
    null_result: '— No unresolved principal decision names this plan or an item. —'
  - title: Evidence and its limits
    query: verification receipts in each shown spec's own run journal, with what they do not establish
    render: list
    null_result: '— evidence not established —'
  - title: History
    query: work-linked events about the plan or a shown item in the window ending at the checkpoint
    render: list
    null_result: '— No work-linked activity in the window. —'
  - title: Sources and freshness
    query: the audience, the definition, the checkpoint and the repair command
    render: list
tags:
  - board-definition
  - release-page
  - release-plan
---

# Release page — shipped definition

<!-- nav-block:start -->
**📍 Vault Path:** [2d5f9b04](2d5f9b04.md) → **Release page**
<!-- nav-block:end -->

*The governed `board-definition` named `release-page`. A release plan's page is
drawn at `boards/releases/<plan-uid>.html`, with a `.json` sidecar beside it, by
the after-write adapter that the renderer [`tropo-render-roadmap.py`](../tools/tropo-render-roadmap.py)
also exposes as `--refresh-releases`.*

---

## What a release page answers

A founder opens one portable page and reads what the release is for, what is
actually done, what remains, who owns the next action and which decision is
theirs. The page is never a second source of work state: every fact on it is read
from the plan, its members and placements, the working lists, the verification
receipts in each spec's run journal and the committed event streams, and the page
says when it does not know something.

The eight sections above, in that order:

1. **Checkpoint and unfinished work.** One dated checkpoint, taken from the
   sources (never from the clock of the machine that drew the page), then the work
   that is still open.
2. **Planned work.** The roadmap placements on the plan's version.
3. **Frozen membership.** The plan's ordered members and its fan-in. Before the
   plan locks there is no frozen membership, and the page says so.
4. **Next actions and dependencies.** Working-list rows that point at a shown item.
   A row is a next action, never proof that the work is done.
5. **Decisions awaiting the principal.** Requests, never an inferred owner.
6. **Evidence and its limits.** A passing verification receipt is evidence; a
   status that says done is not.
7. **History.** Work-linked events in a window that ends at the checkpoint.
8. **Sources and freshness.** The audience, this definition, the checkpoint and the
   exact command that regenerates the page.

## Why it declares no audience

The page is published for one audience, and that audience is a decision for the
principal of each Studio, not for whoever ships the operating system. This record
ships with every Studio, so it carries no `publication_audience`. A Studio with no
group authority installed publishes for itself and needs no declaration. A Studio
with an installed authority declares one group uid as `publication_audience` on
its OWN release-page definition (a record that is not shipped), which the adapter
prefers over this one; until it does, every page is the honest `unconfigured`
page, which names the plan and shows nothing about its records.

## What this definition does not carry

No release number, no generation, no filesystem root and no fixed number of
streams: each of those belongs to a Studio's own plans, not to the shape of the
page. The section `query` and `render` values describe each section for a reader;
the page is drawn from the release-page model, not by evaluating these queries.

## What this definition does not do

It does not render and it holds no rendered data. It is read when a page is
drawn, and its identity (uid and digest) is part of each page's fingerprint, so a
change to this record refreshes every page that uses it.
