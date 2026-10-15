---
uid: f015f8a74a55
type: board-definition
name: work-view
title: "What's next"
description: "The governed definition the work view renders from: the selected release plan's authored direction and members with live status, each active agent's unfinished working-list rows with basis state, provenance and release coverage, and the last days of work-linked activity about the release. Rendered on read into boards/local/work.html, which git ignores, so no gesture rewrites a tracked file. The renderer uses this `title:` as the page heading."
intent: custom
scope: query
author: talos-t95
state: active
status: active
created: 2026-09-27
created_by: talos-t95
modified: 2026-10-06
modified_by: orpheus-o44
extraction_scope: ship
governed_by: 8dd772a0
member_of:
  - 2d5f9b04
refs:
  - f015ead18727
  - f015c2b90e47
  - f01582d39305
schema_version: 2
sections:
  - title: "Where we're headed"
    query: authored direction of the selected release plan
    render: sections
    columns:
      - thesis
      - streams
    null_result: '— No release selected. —'
  - title: "What's next"
    query: working lists of active agents
    render: table
    columns:
      - next
      - basis
      - provenance
    null_result: '— No active agent has a working list. —'
  - title: "What happened"
    query: work-linked activity about the selected release members
    render: timeline
    columns:
      - author
      - time
      - work
    null_result: '— No release selected. —'
tags:
  - board-definition
  - work-view
  - working-list
---

# The work view — shipped definition

<!-- nav-block:start -->
**📍 Vault Path:** [2d5f9b04](2d5f9b04.md) → **What's next**
<!-- nav-block:end -->

*The governed `board-definition` that [`tropo-render-roadmap.py`](../tools/tropo-render-roadmap.py) reads when it is run with `--definition work-view`. Minted for the v1.102 slice [`f015ead18727`](v1102-slice-record-a-work-change-once-read-the-working-f015ead18727.md) (contract item 10), under the architecture in [`f01582d39305`](v1102-working-position-continuity-and-human-view-f01582d39305.md).*

## What it renders

Three sections (v1.102 C5 first delivery, `f01537d0e510`; the first two landed with the slice `f015ead18727`):

**Where we're headed** — the selected release plan's authored direction: its **Thesis** and **Streams** sections (extracted by the one section reader activation uses, shown as written — authored Markdown is never rendered), and the plan's members in the plan's own declared order, each with its **live status** read from the record's source front matter at render time. The page names the selected release and links every member the viewer may see. With no `--release-plan`, or when the plan is missing, unreadable, or invisible to the viewer, the section says **no release selected** — never an empty successful release, and never a plan guessed from a version or an index row.

**What's next** — for every active agent (lineage says born and not retired), the unfinished rows of its working list in priority order. Each row shows:
- its next action and reason;
- the record it points at, read live and through the viewer projection as the caller;
- its **basis state**: current, stale (naming what changed), unconfirmed, or none;
- its **provenance**: who recorded the change and when, "unrecorded change", or "none recorded".

With a release selected, the section also carries **release coverage**: each visible member beside the open working-list rows that point at it, joined through the one position reader. A member with no visible unfinished position gets an explicit **no working position** row — never labelled unowned or incomplete, since neither is this reader's to claim. A closed record may keep a legitimate open follow-up row; the marker says the record closed, not that the work is done. An unreadable or hidden list never establishes that no position exists; the page says the coverage could not be confirmed instead.

**What happened** — the last `--days` days (positive integer, default 7) of work-linked activity about the selected release and its members, from the committed event streams: row changes, decisions and rulings, each with author, original time, the work it names, its judgment fields when it is one, and the bus's own event identity. A message merely *addressed to* a uid is not activity on it. Multiple references to one event never duplicate it. Order is UTC time, then event identity. Event recording that cannot be read, and a window older than the bus can speak for, are each labelled distinctly from no matching activity.

An unreadable list reads **unavailable**, and a missing one reads **no working list**. These are two different sentences, because an empty section would say the same thing for both.

## How to render it

Direction opens with the selected plan's own description, falling back to its explicit Intent. A long overview uses a labelled opening excerpt with the full authored text in a native disclosure. Full Thesis and Streams are initially collapsed behind labelled details/summary controls, so old coordination history stays available without JavaScript while current direction and member status remain easy to reach. Missing authored overview or sections are labelled explicitly. All source markup remains inert escaped text; no generated summary replaces the plan's words.

```
python3 vault/tools/tropo-render-roadmap.py --definition work-view --as <agent> [--release-plan UID] [--days N]
```

The page lands at `boards/local/work.html`. The page commits and syncs like every other board; only that machine's own working files in `boards/local/` (its request, fetch and refresh state, and its locks) stay out of Git. Each clone renders from what it has fetched. Without `--release-plan` the all-active-agents next view remains usable and the release-specific sections say no release selected.

## Filters, refresh and limits

Agent, state and member filters compose over the displayed entries, with a result count and reset. Evidence uses native details/summary; with JavaScript disabled all authorized content and links remain readable. Styles and filter logic are embedded in the local page.

The portable refresh command is `python3 vault/tools/tropo-render-roadmap.py --refresh-work-view`. It replays the explicit saved viewer, selected release, period and canonical managed output under `boards/local/`. Claude SessionStart invokes this same command after a successful current or fast-forward integration. Other harnesses use the portable command. Raw Git commands are not observed. Render time, last supported successful fetch, local HEAD and fetched origin tip remain separate facts.

SessionStart prints its bus report before scheduling the detached refresh. One worker per checkout holds an OS lock, which releases on exit or crash; an old lock file does not suppress future work. Its result appears on the page and in ignored `boards/local/work-refresh-status.json`, with diagnostic output in `work-refresh.log`. A fetched-but-unintegrated checkout is labelled without rendering remote files as local state. An unresolved explicit viewer produces an honest unavailable page and leaves automatic refresh explicitly unconfigured.

Two declared limits remain: missing or mid-rebuild viewer authority may withhold the prior page until a later successful refresh; Codex/Gemini have no automatic trigger and use the portable CLI. This change adds no harness boot routing or alternative observer.

Publication prepares a complete page and digest-bound request before replacement. On failure, only a matching request whose contributing source identities are still authorized may retain its previous content, with a prominent failure notice and unchanged timestamps. Missing, corrupt or mismatched context withholds the previous content. The CLI reports failure; SessionStart remains non-blocking. An explicit output outside `boards/local/` is a one-shot export and is never configured for automatic refresh or stale-content retention.

## Editing it

Each section's role is its exact `(query, render, columns)` tuple. The titles and `null_result`s can be edited freely, but changing a tuple makes the renderer show the section as unrecognised, with a warning. The three named roles this definition carries:
- **whats-next** — `working lists of active agents` / `table` / `next, basis, provenance`;
- **direction** — `authored direction of the selected release plan` / `sections` / `thesis, streams`;
- **recent-work** — `work-linked activity about the selected release members` / `timeline` / `author, time, work`.
