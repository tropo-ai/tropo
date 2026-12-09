---
uid: 'f0158070f568'
name: "release-board"   # this type's own name: its records carry it as type:, and this file is named <prefix>-<name>.capsule.md with your Studio's own prefix
type: capsule-definition
capsule_kind: instance-type
title: "release-board — Capsule Definition"
version: '0.2'
template_enforced_from_version: '0.1'
status: locked
locked_by: 7b921d17                # Mike Maziarz, principal
locked_at: '2026-12-07'
lock_note: "Mike, 7 December 2026, about 1:50 p.m. ET, in session with Metis G161: 'I think you can lock the release-board type.' Locked at version 0.2, after Argus A225's architecture review was taken in full."
mint_mode: human
mint_template: vault/capsules/templates/release-board.template.md
mint_template_version: '0.2'
mint_template_sha256: 3a7c3373328a9f90db5416d3764991131ea16fff050904eda0bc3ef2a4617339
mint_output_home: vault/files
owner: "metis"
author: "metis"
created: '2026-12-07'
created_by: "metis"
created_by_activation_uid: null
modified: '2026-12-07'
modified_by: "metis"
schema_version: 2
capsule_version: '1.3'
governed_by: 8dd772a0
v0_2_amendment_note: "Revised by Metis G161 on 7 December 2026 from Argus A225's review (agents/argus/.tropo-capsule/workspace/a225/release-board-review.md), still a draft: each displayed state cites its evidence; private rulings get a permission-safe summary and a restricted reference; a board never broadens a project decision; the decision list resolves through the project record; all seven checks are labelled manual and freshness compares times, not dates; future-caller test cases named; the existing v1.105 folder's binding is a separate tooling decision; the skill is Studio-only and reached from this capsule."
v0_1_amendment_note: "Initial proposal by Metis G161 on 7 December 2026, at Mike's request: 'Why don't we have a capsule for release board? it would make this so much easier.' Design brief f0154c62203d, step 1 (the capsule, template and refresh skill; the automatic renderer is step 2, later). Draft until Mike locks."
---

# release-board — Capsule Definition

## Intent

A **release board** is the control surface for one release: the page Mike opens to see what the release promises, which decisions are his, what is being built and by whom, how it will be proven, the calendar and what was cut. Mike set the standard on 26 September 2026 with the v1.101 priorities board (*"this document is the new benchmark on what makes for a good board for keeping track of the release"*) and asked that it become automatic. On 7 December 2026 he asked: *"Why don't we have a capsule for 'release board'? it would make this so much easier."* That day's v1.105 board, which he called "way better ... the style, the layout, the content, the writing," is the reference instance.

It earns being a type, rather than a field on the release plan, for three reasons. A board is needed from the first day of planning, before any release plan exists or is locked. It carries authored human parts no other record holds: the decisions with the owner's leans, an everyday example, an honest account of where the idea came from, and the scope cuts. And it has a convention of its own: a rendered page in the release's project folder, stamped with when and by whom it was last updated, with a history.

In the Studio ontology (`f0150c283e2c`, accepted by Mike on 7 December 2026) a release board record is a **View** definition: it owns its display instructions and its authored narrative, and the page rendered from it is derived. The record is the source; the page is never edited as the source of truth. A release board does not own the release's decisions: once the release's project has a decision list, the board reads decided rows from it rather than keeping a second copy.

## Required Frontmatter

| Field | Constraint |
|---|---|
| `uid`, `type`, `title`, `owner`, `created`, `created_by`, `modified`, `modified_by`, `schema_version`, `capsule_version`, `governed_by` | core floor (`core.capsule`); `type` is the literal `release-board` |
| `status` | enum, documented here and not enforced in this release: `draft` · `approved` · `shipped` · `stopped` |
| `release` | the release this board tracks, as its version string, for example `v1.106` |
| `page_path` | the rendered page, `projects/<release-folder>/release-board.html` |
| `member_of` | a list holding the uid of the release's project (a release is a project) |
| `state` | `active` or `archived` (core's visibility flag) |

## Optional Frontmatter

| Field | Purpose |
|---|---|
| `release_plan` | the release-plan uid, once one exists; the board links to it and reads its locked scope |
| `decision_list` | the release project's decision-list uid. The project record is the authority for which list it is; this pointer is a convenience and must agree with it |
| `approved_at`, `approval_evidence`, `scope_baseline` | written when the status moves to `approved`: when, where Mike's scope approval is recorded (a decision-list row as `<list uid>#<row id>`, a decision record uid, or a bus event id), and which scope revision he approved (a release-plan version or the board's History row) |
| `ship_evidence` | written when the status moves to `shipped`: the release publication record and where Mike's ship decision is recorded |
| `stop_evidence` | written when the status moves to `stopped`: where Mike's stop decision is recorded |

## State Machine

Birth value: **`draft`**, meaning the board is a proposal and the scope is not approved.

- `draft` → `approved` when Mike approves the scope. Record `approved_at`, `approval_evidence` and `scope_baseline`, and his words with the time in Decisions.
- `approved` → `shipped` when the release is published on Mike's ship decision. Record `shipped_at` and `ship_evidence`, which names the publication record as well as the decision.
- `draft` or `approved` → `stopped` when Mike stops the release. Record `stop_evidence`; the reason goes in History.
- `shipped` and `stopped` are terminal. A later change to a shipped release is a new release with its own board.
- A displayed state is only as good as its evidence: a board that says approved, shipped or stopped without the matching evidence field is wrong, whatever its timestamp says.
- If scope changes after approval, the board shows the approved baseline and the outstanding change, marked as awaiting Mike, until he rules.

## Governance Rules

1. **One board per release, in the release's project.** The record lives in `vault/files/`; its page lives at `page_path` in the release's project folder (Mike, 7 December 2026: the board belongs in `projects/`, not `boards/`).
2. **The page follows the release-board standard.** The v1.101 board's layout and the v1.105 board's conventions: decisions waiting on Mike first, each open one with the owner's lean; an everyday illustrative example; plain language; standard panels white and colour only on called-out panels; a stamp under the top bar reading "Last updated <ET> (<UTC>) by <agent and generation>"; and a board history. The page skeleton is `vault/templates/release-board.page.html`.
3. **The record is the source and the page is derived.** Change the record, then render the page from it with the refresh skill (`vault/skills/tropo-refresh-release-board.md`). Never edit the page alone.
4. **Status comes from records.** Every status line names the record it was read from and the date it was read. A board never claims more than its record shows, and "built" is not "landed", "landed" is not "verified", and "verified" is not "shipped".
5. **Update at every material change, and at every handoff.** A material change is a decision by Mike, a scope or calendar change, a piece of work landing, passing or failing a gate, or a change of owner. Each update adds a History row with the time in ET and UTC and the agent and generation, and moves the page's stamp.
6. **Decisions are quoted, not paraphrased, unless the ruling is private.** A decided item carries Mike's words verbatim with the time, when those words can be shared with the board's audience. A private ruling appears as a permission-safe summary with a reference whose access stays restricted (rule 8 wins over the quote). An open item carries the owner's lean in one sentence. The project's decision list, found through the project record, is the source for decided items; a board shows a project decision and never broadens it (the authority boundary Mike accepted on 7 December 2026: a project decision binds its project).
7. **Dates say who set them and what they are.** Each calendar date names who set it and whether it is a goal or a commitment; a missed checkpoint follows the release's own rule (for v1.105: the date moves, the bar stays).
8. **Private material stays off the board.** A transcript, a personal message or contact details are never quoted on a release board; report counts and outcomes instead.

## Validation Checks

**All seven checks are manual today.** No tool calls them yet; the refresh skill has the author run them by reading and say so in the commit. They are warnings and never refuse (the Studio's warn-safe default).

| Check | What it reads | Grade |
|---|---|---|
| `release-board-page-exists` | `page_path` resolves to a file | WARN |
| `release-board-page-stamped` | the page carries `<meta name="last-updated">` and `<meta name="last-updated-by">` and a visible stamp | WARN |
| `release-board-page-current` | the page's `last-updated` **time** is not older than the newest History row's time, and the visible change matches its source record, actor and time (a date-only comparison misses a same-day change) | WARN |
| `release-board-open-decisions-have-leans` | every Decisions bullet beginning "Open" contains "Lean:" | WARN |
| `release-board-history-present` | the History section holds a row for each material change since the last refresh, not merely one row | WARN |
| `release-board-records-resolve` | every uid in Records resolves in the index | WARN |
| `release-board-state-has-evidence` | `approved` carries `approval_evidence` and `scope_baseline`; `shipped` carries `ship_evidence` naming a publication record; `stopped` carries `stop_evidence` | WARN |

**When a caller is built** (step 2 of `f0154c62203d`), exercise it through the normal refresh path with: a missing page; a page stale by hours on the same day; a broken record reference; an approval or shipment without its evidence. A good sibling for each must stay quiet. The generic plant-test pass gives no verdict on these type-specific conditions.

## §Template

The mint-stamped scaffold is the companion `vault/capsules/templates/release-board.template.md`, bound by the four `mint_` fields above. Its sections, all required: Promise, Recommendation, Decisions, The moment it earns the release, Starting point, Where this came from, The work, How we'll prove it, Calendar, Scope calls, Done means, Records, History. Each carries a REQUIRED placeholder the author consumes; frontmatter defaults are valid as minted except `release`, `page_path` and `member_of`, which the author fills.

## Known gaps

- **Binding an existing folder to a project.** The v1.105 folder `projects/tropo-v1.105/` already holds the live board but has no governed project record, and the project tool's home preflight refuses it: the slug is occupied and the slug grammar excludes dots. Binding a folder in place, preserving its bytes and links, creating exactly one identity and surviving a retry, is a separate tooling decision. Until then the v1.105 record stays as the workspace plant. For every future release, create the governed project before the board.
- **Discovery.** The refresh skill is Studio-only (`argo-reference`) and the shipped capability catalog does not collect it; it is reached from this capsule's rule 3. Shipping it is an explicit distribution decision with a fresh-box check of the template, skeleton and links.

## Inheritance

Extends `core.capsule` (`ee814120`). Pattern exemplar: the v1.105 board, `projects/tropo-v1.105/release-board.html`, with the v1.101 priorities board (`boards/metis/v1101/priorities.html`) as the original benchmark. Sibling: `board-definition`, which governs regenerated boards with no authored narrative. Related: `release-plan` (the release's locked scope, which a board links once it exists) and `list` (a project's decision list, which a board reads).

## Changelog
| Version | Date | Change | Author |
|---------|------|--------|--------|
| 0.2 (locked) | 2026-12-07 | Locked by Mike: "I think you can lock the release-board type." | metis |
| 0.2 | 2026-12-07 | From A225's review: states cite evidence; private rulings summarised with a restricted reference; decision list resolved through the project; checks labelled manual, time-based freshness, future-caller cases; known gaps recorded. Still a draft. | metis |
| 0.1 | 2026-12-07 | Initial proposal, at Mike's request; reference instance the v1.105 board. | metis |
