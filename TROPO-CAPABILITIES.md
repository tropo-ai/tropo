---
uid: 7a1ca900
lifecycle: standing
type: document
title: Tropo Capabilities
description: The capability matrix — what Tropo does, organized by subsystem (six tabled from the v1.7-anchored matrix; nine subsystems today, per the L1 entry). L1 shipped + L2/L3 futures (Tropo-built + ecosystem). Anchor document for first-contact readers.
stage: specify
state: active
status: published
owner: argus
priority: p0
created: 2026-04-20
modified: 2026-12-05
created_by: argus-a29
modified_by: metis-g159-owner-release-helper
locked_by: argus-a31
locked_at: 2026-04-21
supersedes: c41a5bf0
member_of:
  - aae9a37b
  - d1aa6e47
  - 17e70a00
tags:
  - capability-matrix
  - subsystems
  - documentation
  - anchor
  - architecture
  - verification-first
  - v1.3
  - locked
  - p0
file_ext: md
schema_version: 2
extraction_scope: ship
refs:
  - aae9a37b
  - c41a5bf0
  - a7c4e5b2
  - e6c3f410
  - 74fd9b61
---

# Tropo Capabilities

*What Tropo does, organized by subsystem. If you just landed, this is the document that answers **"what is this and what can it do?"** in one scroll. Every cell links to a hub you can navigate to for detail. Every cell is labeled **[committed]** or **[speculative]** so you can tell what's shipping from what's being explored.*

*v1.0 — LOCKED 2026-04-21. Supersedes first-cut v0.1 (`c41a5bf0`, a vendor-internal entry that is not part of this package). **v1.1 addendum 2026-09-04 (v1.94 build): the "What shipped since this matrix locked" section below; the six locked tables are unchanged.***

---

## How to read this document

**Nine subsystems today** (the L1 canonical entry `vault/files/eca73d77.md` §5 carries the current list). The six tabled below are the v1.7-anchored matrix; Documentation was promoted v1.8 mid-cycle per Mike-A46 pair-design 2026-05-05, and Tropo Link and Tropo Test Harness were added since, their tables pending. Each table has four columns:

- **Market Capability.** How a buyer, partner, or practitioner would describe what Tropo does here. Outside-in framing.
- **Tropo L1.** What's shipped today in the markdown-only zip. No database, no cloud, any LLM, any platform.
- **L2 Futures.** Pro tier — local brain (reasoning kernel on Apple Silicon) + Tropo-hosted services. Includes both **Tropo-built** additions and **Ecosystem** tech we compose with.
- **L3 Futures.** Scale / Enterprise tier — framework bridges, compliance integrations, federation, marketplace. Same Tropo-built + Ecosystem split.

**Commitment labels.** Every L2/L3 cell is labeled:

- `[committed]` — the capability exists today at L1 OR has a named roadmap artifact (brief, ADR, design-spec, release plan) driving it. A reader can trace it to a vault entry.
- `[speculative]` — plausible fit we're watching. Not a commitment; calibration of the possibility space. May become committed when a roadmap artifact is authored.

**Discipline.** A cell earns `[committed]` ONLY when there's a traceable roadmap artifact or an already-shipped L1 capability behind it. Aspirational features without a named brief stay `[speculative]` until the brief lands. The labels matter because vision sells the speculative and buyers pay for the committed — being honest about which is which is the credibility signal. v1.0 locked with most L2/L3 cells at `[speculative]` reflecting v1.3 state; future releases will promote cells to `[committed]` as roadmap artifacts land.

**Each subsystem also carries a verification footer** — one short paragraph naming how that subsystem specifically contributes to Tropo's verification-first identity. The thesis Tropo locks at v1.3: *as AI drives execution costs toward zero, the binding constraint on economic growth shifts from intelligence to human verification bandwidth.* Every subsystem earns its place by contributing verification surface.

---

## Release capabilities since this matrix locked — read this first

> **Currency notice, updated 2026-09-26 by Metis G146.** There are no rows for **v1.96–v1.99**; the v1.100 and v1.101 rows are at the end. The missing releases' complete record is in [`CHANGELOG.md`](CHANGELOG.md), which ships beside this file.
>
> I am disclosing the gap rather than reconstructing two releases of capability prose at the moment of shipping a third — reconstruction after the fact is exactly how the previous gaps in this document's sibling surfaces were made. The backfill is filed as its own work item.
>
> **v1.100.0 adds six rows at the end of the table below**, reviewed against the release's seven work items (Metis G145, at the v1.100 stamp): recovery without a snapshot, events that name their work, the list, non-author verification, one-call retirement and scoped shared-tree commits. The old release path's deletion removes capability rather than adding it; rows that describe the deleted release runner are history.
>
> **v1.102.0 adds ten rows at the end of the table**, one per landed member (written by Orpheus O42 in the documentation leg at the v1.102 stamp, 2026-09-30): documentation from one source, documents that say which release they were checked against, the working position, the human work view, decisions on row changes, one-gesture task close, cheaper boot, standalone boot capture, fuller recovery, and fold-after-close memory.

> **v1.101.0 adds five rows**, checked against the four accepted members and the adopted working-list protocol: tool usage, durable health reporting, retained suite evidence, receipt-based release closeout and the instruction to resume from a persistent working list. The publication receipt determines when this candidate is public.
>
> **v1.99.0 changes how a release is built, not what a Studio does.** A release is now one folder built by `tropo-release-folder.py` from one commit, with `release-proof.json` and a packing list beside the zip; the publisher reads that folder. Rows below that describe the release runner and the one-prompt release saga (v1.90, v1.93) describe the path v1.99 replaced for building; `CHANGELOG.md` `[1.99.0]` is the current account.
>
> **v1.98.0 adds no new capability rows.** It is three fixes — the shipped Vault write instructions, a build path that could seal the previous release's notes, and a completion gate that could not go green — all recorded in `CHANGELOG.md` `[1.98.0]`. Nothing in the tables below becomes wrong because of it.

*Added 2026-09-04 by Metis G118, release driver, at the v1.94 build (task `bb0dc4cd`; the pre-build surface review RELEASING.md requires). The six tables below are the v1.0 matrix, locked 2026-04-21 at v1.3, and their L1 column describes that era. Nothing in them is wrong about what existed then; what is missing is everything since. This section is the honest delta: each row is a shipped capability, the subsystem it belongs to, and the release whose CHANGELOG entry records it. Every row is `[committed]` by the strictest reading: the capability is in the shipped box, or the row says exactly which part is not. This document ships in the box by its own record scope under v1.94's ship manifest (`[1.88.0]` had removed it with RELEASE-NOTES.md, which still does not ship); it is also read here, on the repository. Releases v1.4 through v1.86 are recorded in `CHANGELOG.md` and are not re-listed; the table starts at v1.87, the first release built through the two pipelines. Where a v1.0 cell called something `[speculative]` that is now shipped, this table wins. [re-cited 2026-09-04, metis-g119, against sa.skeptic record 115] [v1.95 rows added 2026-09-06 by orpheus-o38 at the candidate cut, each traceable to `CHANGELOG.md` `[1.95.0]`; v1.94.0 was closed deferred and never published, so a reader arriving from v1.93 receives the v1.94 and v1.95 rows together]*

| Shipped capability | Subsystem | Release | Where the record is |
|---|---|---|---|
| **Mounted work in navigation** — external folders and documents (SharePoint, OneDrive, iCloud) receive governed mount identity and appear in the Studio tree without copying or taking ownership of source files. | Library | v1.87 | `CHANGELOG.md` `[1.87.0]`; hub `1aba710c` |
| **Vault pruning tools** — the Gardener's verdict and body-judge tools ship; the propose step is a metered model call, a human stamps, receipts record every pruned body. The one pruning cycle run to date was on the vendor's own vault (279 stamped, 75 archived) and is not a CHANGELOG entry. | Library | v1.87 | `vault/tools/tropo-gardener-verdict.py`, `tropo-gardener-body-judge.py`; the cycle is recorded in `RELEASE-NOTES.md` v1.87.0 (repository only) |
| **Compact-Continue** — a compacted session re-anchors the same agent generation, git state, event debt and recent work; no phantom successor is born. | Agents | v1.87 | `[1.87.0]`; `vault/tools/tropo-compact-continue.py` |
| **Portable first setup** — one documented command derives local indexes, navigation and the mint registry from a fresh zip. | Library | v1.87 | `[1.87.0]` |
| **Deterministic orientation, `orient()`** — draws wide, ranks what it found, shows its evidence before escalating. (The one-hop neighbourhood disclosed beside the ranked picture is the tool's behaviour today; `[1.90.0]` does not record it.) | Library | v1.90 | `[1.90.0]`; `vault/tools/tropo-orient.py` |
| **The session librarian** — a small deterministic warm-context tier serving cited retrieval between `orient()` and the substrate; cache, never memory; citations always. | Agents / Library | v1.90 | `[1.90.0]` |
| **Readable governed filenames** — new governed files are named for what they are (`<slug>-<uid>.md`); the UID stays the address that survives renames. | Library | v1.90 | `[1.90.0]` |
| **Updating a studio: `plan`, then `apply`, with an honest progress bar** — the plan computes the full extent of the work before it starts. The record after v1.90 is the worst on this page and is stated here: every update package after v1.86.0 returned an error from the live bucket, and the v1.90 apply destroyed 13 customer files. v1.94 rebuilds the channel (row below); the customer upgrade rehearsal is bound to that release's pre-fire checkpoint and had not run when this row was written. | Library | v1.90, rebuilt v1.94 | `[1.90.0]`; `[1.94.0]` preamble and "Not in this build"; `vault/tools/lib/ship_verdict.py` header |
| **Failure telemetry with a bounded lane** — tool gates that refuse or fail leave evidence on a separate bounded surface. **Telemetry is inert in customer studios** (`[1.90.0]`'s own last sentence; the row does not say why). | Governance | v1.90 | `[1.90.0]` (its last sentence) |
| **The release fires for real** — the one-prompt release saga publishes; a half-finished publish can be described, resumed or refused, never left ambiguous; a package is frozen only after its own evidence. This is the machinery that ships Tropo; a customer studio cutting its own release with it is the v1.92 first-run case, not a proven customer path. | Playbooks / Governance | v1.90 | `[1.90.0]`; `[1.92.0]` ("a studio that had never cut a release") |
| **The dev pipeline ships with its ignition** — someone new can go from nothing to a closed spec using only what is in the box; the release preflight gathers its own inputs and reports every unmet precondition in one invocation. | Playbooks / Governance | v1.92 | `[1.92.0]` |
| **One command drives a release** — the release runner walks the declared step sequence and halts at the first judgment step naming a runnable command. (In v1.93 the verdict line stayed silent; the fire's own verdict arrives in v1.94, row "A release is one gesture".) | Playbooks / Governance | v1.93 | `[1.93.0]`; `vault/tools/tropo-release-run.py` *(deleted in v1.100 by `f015578a82ba`; a release is now `tropo-release-folder.py` + `tropo-publish-release.py`)* |
| **Shipped instructions are checked against the shipped box** — `tropo-check-doc-currency.py` reads the release zip directly and reports every path an instruction file tells a reader to open that the box does not contain. | Governance | v1.93 | `[1.93.0]`; `vault/tools/tropo-check-doc-currency.py` |
| **Boot-time claims read the source, not a projection** — an agent's boot asserts work state from frontmatter and the event bus, never from a machine-local index alone. | Agents / Governance | v1.93 | `[1.93.0]` |
| **The delivery channel, rebuilt; the box is the update image** — the five surfaces that carried dead update URLs are cured, the channel is verified after any publish on both publish paths, and applying an update no longer wipes the customer's own update history. The box zip is the update image (box-minus-identity, spec `4e9ce4cc`). The customer upgrade rehearsal on a fresh clone and the live upgrade are bound to the pre-fire checkpoint and had not run when this row was written. | Library | v1.94 | `[1.94.0]` Added and "Not in this build"; the checkpoint sheet in the release run folder |
| **Studio identity at first boot** — genesis mints the studio's identity manifest, its entity name and its founding records through the real collision-checked mint; every new governed identifier is a composite of an issued studio prefix and a random local half, carried in a readable filename. | Library | v1.94 | `[1.94.0]` |
| **Two colleagues share one vault** — an owner-signed atomic join, an authorship-aware publish boundary, a live merge seam with a gate that can say no; proven against real two-clone git exercises. The first real team-vault mount had not happened when this row was written; the join ceremony's group-generation leg was found refusing at the mount gate on 2026-09-04 and fixed before the build (finding `f015bac58b28`), and the join walk at the pre-fire checkpoint proves it in the box. *(The v1.0 Library row called cross-vault federation `[speculative]`; this is its first shipped increment.)* | Library | v1.94 | `[1.94.0]` Added, Fixed and "Not in this build" |
| **orient with citations that resolve to files on disk, across your real imported documents** — from the command line in the box (`tropo-orient.py`), and from the cockpit through the dispatch primitive. The cockpit is `tropo-app/`, a separate repository that is not in the box. | Library | v1.94 | `[1.94.0]`; `vault/tools/tropo-orient.py` |
| **Two shipped companions and Po's first-boot orientation** — Cal and Darin carry crew knowledge from birth; Po renders the studio's own map, walks it once, one gesture escapes. | Agents | v1.94 | `[1.94.0]` |
| **A release is one gesture** — `fire --authorize` absorbs sign-off, stage and publish; every gate is internal and loud; the fire's own verdict is recorded (fired in one gesture, refused then attested, or failed); a criterion cannot report PASS having run nothing. The ship manifest (DENY / SHADOW / SHIP-AS-IS) is built and armed before every copy, so each path in the box carries one effective verdict and a planted DENY provably never ships; the walk that promotes a new source into the shadow set was named for v1.95 and did not ship in it, so it is still ahead (the drift walk ships now, and re-elects an existing twin). | Playbooks / Governance | v1.94 | `[1.94.0]` (its "Not in this build" said the manifest had no code until corrected 2026-09-04); `vault/tools/lib/ship_verdict.py`; `vault/tools/lib/release_metrics.py`; spec `91d951f4` |
| **A studio is born on your machine, not in the box** — the build stops minting inside the box; the shipped box carries no identity manifest and no starter records, and the pre-seal guard refuses any box that does, with a negative control; on first boot, genesis mints on the customer's machine (a prefix every new identifier carries, the vault entity, the studio's own inbox). Every agent detects a missing identity; only Po mints. | Library / Agents | v1.95 | `[1.95.0]` Added; Spine A `f015de6b3a18` |
| **Po's arrival beat** — Po greets, asks the user's name and the studio's name and purpose, mints through that conversation (the founder principal through `vault/tools/tropo-mint-id.py --founder`), and offers a first agent by name: Cal, Darin, or from scratch; the offer and its answer are registered event types. | Agents | v1.95 | `[1.95.0]` Added; `.tropo/concierge/activate.md`; the events capsule v1.14 |
| **One guard registry, two run points** — every build guard is a registered gate; run point one on the tree reports every failure at once naming the harm each prevents; run point two on the assembled box checks that every path a shipped instruction names resolves in the box (paths and governed identifiers), the shipped principles are complete, the changelog names the version shipped, and no studio identity is present; the runner refuses a build without a clean run-point-one row for the same tree commit. v1.95 is the first release built through it. | Playbooks / Governance | v1.95 | `[1.95.0]` Added; Spine B `f015997f8d8e`; `vault/tools/lib/release_gates.py`; `vault/tools/tropo-check-doc-currency.py` |
| **Shipped instructions cured to the box** — 101 dead references in shipped playbooks reached zero before the first candidate: repointed to what ships, retired to words, or declared as files the runbook creates; superseded playbooks and the kernel's history companions leave the box by ship-manifest deny rows; a reference rooted in a shell variable is a parameter, not a path. The candidate builder arms the ship manifest as the release build does. | Documentation / Governance | v1.95 | `[1.95.0]` Changed; `vault/tools/tropo-check-doc-currency.py`; `vault/tools/tropo-build-candidate-box.py` |
| **The Studio Map and the Architecture Review as HTML in the box** — the build renders `boards/po/studio-map.html` inside the box, box-honest by construction: a visual of the studio, five sections derived at render time from the box's own index, hub frontmatter, subsystem registry, kernel invariants and the review, a resources section, and a staleness check that refuses a silently stale render; the review ships with its fifteen figures. | Documentation / Rendering | v1.95 | `[1.95.0]` Added; `vault/tools/tropo-render-studio-map.py`; `docs/architecture-review-v4/` |
| **The studio smoke test** — one script, five real operations run against the real studio, for the class of failure that fails closed on normal work. | Test Harness | v1.95 | `[1.95.0]` Added; `af6c53df`; `vault/tools/tests/test_tropo_smoke.py` |
| **Memory sovereignty in the shipped principles** — the shipped operating principles carry the memory principle (a learning goes to Tropo memory, never a harness-private store), and the box-side guard checks the shipped principles against their own declared list. | Governance | v1.95 | `[1.95.0]` Added; `vault/templates/.tropo-studio-skeleton/operating-principles.md` |
| **Recovery after a compaction without a snapshot** — `tropo-compact-continue.py` rebuilds the agent's working position from its work records, the event bus and its activation run, and names its sources; a snapshot that was never taken is reported, not silent. | Agents | v1.100 | `[1.100.0]` Changed; `f015cdfd8a8a` |
| **Events name the work they are about** — one event-type registry for both emit paths, `--work <uid>` on emit, and two judgement types, `ruling` and `decision`. | Governance | v1.100 | `[1.100.0]` Added; `f0152aba5a10` |
| **The list** — a governed list with ordered rows that point at records or stand on their own; `tropo-list.py`, and a `list_rows` table in the index. | Work | v1.100 | `[1.100.0]` Added; `f0152f241971` |
| **Checks run by a non-author** — `tropo-verify.py` runs an acceptance criterion and its control in a throwaway worktree and writes a receipt the close reads. | Governance | v1.100 | `[1.100.0]` Added; `f0153d5c0e74` |
| **Retirement is one call** — `tropo-lineage.py retire` writes the close, places the letter and keeps the agent's words verbatim. | Agents | v1.100 | `[1.100.0]` Changed; `f015aaec5748` |
| **Shared-tree commits take only their own paths** — `tropo-commit.py` and the tools that commit on an agent's behalf never sweep a collaborator's staged work. | Governance | v1.100 | `[1.100.0]` Added |
| **Observe supported tool use across Studio sources** — correlated begin/end records preserve outcomes, source attribution and explicit coverage limits. | Governance | v1.101 | `[1.101.0]` Added; run `python3 vault/tools/tropo-drain-tool-telemetry.py report` |
| **Separate durable health findings from live state** — full lists and meaningful counts feed the existing durable debt gate; incomplete measurement preserves the valid baseline. | Governance | v1.101 | `[1.101.0]` Changed; `vault/tools/tropo-validate.py` |
| **Carry complete suite evidence with a release** — the build captures the exact-source run once; verification and publication read the same retained evidence. | Governance | v1.101 | `[1.101.0]` Added; `vault/tools/tropo-release-folder.py` |
| **Close release records from verified publication** — portable receipt evidence supports idempotent closeout and factual timing/confirmation metrics. | Governance | v1.101 | `[1.101.0]` Changed; `vault/tools/tropo-publish-release.py` |
| **Take over one persistent working list** — the shared activation and recovery protocol directs each agent to its persistent list, keeping the next work and its history available across generations. | Agents / Playbooks | v1.101 | `[1.101.0]` Added; `vault/playbooks/99341618.md` |
| **Documentation in the box and on the web from one source** — seven governed pages (home, What is Tropo, Quickstart, Create an agent, compaction recovery, the Argo crew, Glossary) ship in every box and build into tropo-ai.com/docs; a drift check and the site publish gate refuse a stale copy. The old Handbook is retired. | Documentation | v1.102 | `[1.102.0]` Added; `f015da656468` |
| **Guides say which release they were checked against** — `verified_against_release`, `verified_at` and `verified_by` on shipped knowledge-base articles, shown beside each link on the Studio Map; the validator warns, never refuses. | Documentation / Governance | v1.102 | `[1.102.0]` Added; `f01531595fbb` |
| **One event per working-list change, one working position everywhere** — a row change writes one work-linked event carrying the basis the agent read; one reader serves the boot packet and the on-read work page. | Work / Agents | v1.102 | `[1.102.0]` Added; `f015ead18727` |
| **A human work view read from current records** — direction, release coverage, recent work, filters and an honest refresh time. | Work | v1.102 | `[1.102.0]` Added; `f01537d0e510` |
| **Decisions ride their row change** — `--decision` with `--reason` on a row gesture; finished rows keep their reason; task orient shows every row that points at a record. | Work | v1.102 | `[1.102.0]` Added; `f0151830c105` |
| **A task closes in one gesture** — `tropo-close-task.py` runs the capsule's close move and stamps its own time; `tropo-query-events.py --work <uid>` reads the events about one piece of work. | Work / Governance | v1.102 | `[1.102.0]` Added; `f0153c38450b` |
| **Boot pays only for what it reads** — no packet rebuild behind the read report, only the inbox window's events, the faster YAML loader, and the read window opened from the kernel pointer. | Agents | v1.102 | `[1.102.0]` Changed; `f01591b39b87` |
| **A standalone Studio's boot captures its real work** — one authority reader for capture, re-check and delivery; damaged or partial authority is still refused. | Agents | v1.102 | `[1.102.0]` Changed; `f0156e8eb805` |
| **Recovery after compaction completes the working position** — the same position reader as boot, kept through attest, every drained message printed, decisions with their text, bounded pipeline claims. | Agents | v1.102 | `[1.102.0]` Changed; `f01507b9f314` |
| **Each agent folds its own memory after its close** — the fast path, loop, curator and skill describe the rule; the pin cap counts every pin; the 32 KB and 15-pin bounds stay errors. | Agents | v1.102 | `[1.102.0]` Changed; `f0151ea6799c` |
| **Keep an owner's project work together** — a local board keeps working files, sources and confirmed next actions in view; proposed helpers and reminders remain pending until active. | Work | v1.104.0 | `[1.104.0]` Added; `vault/playbooks/57a87001.md` |
| **Bring named files and confirm inferred files** — exact names move through scoped intake; inferred sets are previewed. Receipts distinguish proven movement, current filing and an explicitly unresolved close. | Work / Library | v1.104.0 | `[1.104.0]` Added and Fixed; `f0153d07e8cd` |
| **Review returned revision candidates** — explicit project decisions retain working-file identity and provenance. | Work / Library | v1.104.0 | `[1.104.0]` Added; `f015d52162cf` |
| **Look up and cite local evidence through the viewer's scope** — search, title/path lookup, numbered reads, visible neighbours and citations checked against the current source. | Library | v1.104.0 | `[1.104.0]` Added; `f0150e5461af` |
| **Ask for a checked project fact** — Record a value against source lines and see the evidence, history and checks for each version. | Work | v1.107.0 | `[1.107.0]` Added |
| **Keep project facts up to date** — The root files in a new Studio point agents to the included guide for recording and checking facts. Existing Studio owners can review and approve the same instructions on upgrade. | Work | v1.107.0 | `[1.107.0]` Added |
| **Read numbers from a workbook** — Cite sheet and cell addresses and distinguish a partial reading from one that includes cell values. | Library | v1.107.0 | `[1.107.0]` Added |
| **Hand off a project** — The project guide starts a charter, success criteria and a to-do list for the next agent. | Work | v1.106.0 | `[1.106.0]` Added |
| **Check a task at close** — Review evidence is tied to each criterion and round. Unchecked work stays visible. | Work | v1.106.0 | `[1.106.0]` Added |
| **Choose readable filenames** — Titled records in new Studios use a short name and identifier. Existing files keep their names. | Library | v1.106.0 | `[1.106.0]` Added |
| **Keep a project's decisions current: propose, approve and decline** — a project's decision list cannot lose a row when agents write at once. A proposal sits beside the accepted decision with the line that prompted it and cannot change it; the owner approves (the decision is replaced with the evidence attached) or declines (the old decision stays and the reason is recorded), by name. | Work | v1.105.0 | `[1.105.0]` Added and Fixed; `f0152774be54` |
| **A new file is checked against the project's decisions** — a file filed into a project is marked unchecked until a receipt closes it, so unchecked, checked and unreadable read differently. The date of a pasted email or transcript is read, so an old source cannot overturn a newer decision. | Work / Library | v1.105.0 | `[1.105.0]` Added; `f01588146fda` |
| **New decisions proposed from meeting transcripts and inbox notes** — a transcript where a choice was made proposes a new decision for its owner, including the first transcript in a brand-new project; it takes effect only when the owner accepts. | Work | v1.105.0 | `[1.105.0]` Added; `f01588146fda` |
| **An upgrade note handled by the owner's own agent** — an existing v1.104 Studio gets this release's edits to its own files through its own agent: one message shows every edit in full, asks once and changes nothing else. | Agents | v1.105.0 | `[1.105.0]` Studio upgrades |

**What this table does not do.** It does not re-write the six v1.0 tables, whose lock and provenance stand; it does not promote any L2/L3 cell that has no shipped increment; and every row names its record, which is `CHANGELOG.md` except where the row says otherwise. A reader who wants the full account of any row opens that record. A release candidate's public status comes from its publication receipt.

---

## 1. Tropo Library

*The governed graph document store — storage, addressing, schema, discovery, federation.*

| Market Capability | Tropo L1 | L2 Futures | L3 Futures |
|---|---|---|---|
| **Portable team knowledge graph** — own it, grep it, audit it, ship it in a zip. | Schemaless markdown document store with stable UID identity (ADR-029), type-safe capsules, bidirectional graph index (1,257+ edges), schema-floor invariants (core.capsule). No database required; any filesystem, any LLM, any platform. | **Tropo `[speculative]`:** Semantic search + auto-categorization across the full Vault via the local brain.<br>**Ecosystem `[speculative]`:** Ollama + Llama 3.x / Mistral for local embeddings; Chroma / Qdrant for vector stores at Pro tier — local-first so sensitive knowledge never leaves the machine. | **Tropo `[speculative]`:** Hosted team instances; marketplace for published capsule extensions *(Cross-vault federation covered separately in row 3 below; all federation primitives are speculative at v1.3).* <br>**Ecosystem `[speculative]`:** AGENTS.md ecosystem compatibility (emerging standard); LangChain / LlamaIndex bridges for existing RAG pipelines; Git-native collaboration — the vault IS a repo (`[committed]` — already true today at L1). |
| **Typed artifact discovery in sub-second** — find any agent, skill, tool, or decision without reading every file. | [vault/00-index.jsonl](vault/00-index.jsonl) — the one index every governed entry and runtime callable (sa.\*/skills/tools) projects into, with the generated [tool](.tropo/tool-catalog.md) / [skill](.tropo/skill-catalog.md) / [sa.\* agent](.tropo/sa-agent-catalog.md) catalogs as the quick-scan surfaces, type-sharded indexes (tasks / projects / decisions / etc.). One grep returns canonical answer. | **Tropo `[speculative]`:** Continuous registry watch — brain auto-indexes as files change; NL query layer over the registry.<br>**Ecosystem `[speculative]`:** MCP (Model Context Protocol) as one transport in the tool.capsule — Tropo registers above MCP, wraps any MCP server as a governed tool. | **Tropo `[speculative]`:** Federated registry across vaults; marketplace index of published agents / skills / playbooks.<br>**Ecosystem `[speculative]`:** A2A (Agent-to-Agent) protocol compatibility once stable; OpenAPI spec export for hosted integrations; Weaviate or Pinecone for enterprise-scale semantic search across federated vaults. |
| **Cross-vault federation without central authority** — your team's vault stays yours; federation is opt-in, UID-addressed, and cryptographically verifiable. | UID-stable addressing survives renames and moves (ADR-029); every governed file is a node in the graph; cross-vault references today are prose-linked. No central registry; no forced sync; federation primitives waiting on L2. | **Tropo `[speculative]`:** Selective subtree-sharing between vaults (opt-in, UID-keyed); federated cascade queries across partnered vaults.<br>**Ecosystem `[speculative]`:** Nostr / ATProto-style identity for vault authorship; IPFS / Pinata for content-addressable vault snapshots at Pro tier. | **Tropo `[speculative]`:** Marketplace-mediated inter-vault trade — verified playbooks, skills, agents move between governed vaults with audit trail.<br>**Ecosystem `[speculative]`:** Sigstore for cryptographic signing of federated artifacts; DIDs / verifiable credentials for cross-vault agent identity. |

**Verification footer — Library.** Verification starts with addressability: you can't audit what you can't locate. The Library gives every governed artifact a stable UID that survives renames, a queryable index, and a cascade that lets a reviewer traverse a decision's full provenance in seconds. No claim in any other Tropo subsystem holds up if the Library can't produce the receipt on demand. This subsystem is the substrate verification runs on.

---

## 2. Tropo Work

*Typed work primitives — tasks, projects, decisions, specs, collections. Work semantics applied to the Library.*

| Market Capability | Tropo L1 | L2 Futures | L3 Futures |
|---|---|---|---|
| **Human–AI work management without a SaaS** — typed tasks, projects, and decisions that humans and agents both read and write. | 13+ typed primitive capsules (task, project, decision, design-spec, design-brief, note, collection, research, concept, arch-spec, build, release, project-plan). Owner/verifier separation on every task. Project graph composes via `member_of:`. Parameterized constructor actions (create-task, create-project, create-decision, etc.). | **Tropo `[speculative]`:** AI-assisted work creation — brain suggests owners, verifiers, dependencies from the cascade; auto-drafts tasks from meeting notes / Slack threads.<br>**Ecosystem `[speculative]`:** Whisper for voice capture; Granola / Otter for meeting transcription feeding the create-task pipeline; local embedding similarity for deduplication. | **Tropo `[speculative]`:** Hosted teams dashboard; verified professional Playbooks as productized workflows; cross-team portfolio rollups.<br>**Ecosystem `[speculative]`:** Jira / Linear / GitHub Issues import + sync bridges; Slack / MS Teams notification channels; SOC 2 audit-trail export; RBAC via enterprise SSO (Okta / Entra). |
| **Governed decision records with verifiable history** — every ADR, spec, and supersession is queryable and auditable. | 35+ ADRs indexed in [vault/00-index.jsonl](vault/00-index.jsonl) (`type: decision` rows), bidirectional supersede chains, immutable once accepted (decision.capsule v2.0), required "Alternatives Considered" bodies. Full audit of who-decided-what-when with UID stability across renames. | **Tropo `[speculative]`:** Brain surfaces conflicting ADRs, flags drift between ADR and practice, auto-drafts "Alternatives Considered" from research memos.<br>**Ecosystem `[speculative]`:** tree-sitter-based code analysis to verify ADR claims against actual repo state (closes the spec-vs-fleet gap). | **Tropo `[speculative]`:** Compliance-pack generation (SOC 2 / ISO 27001 evidence pulled from ADR chain + test runs + cold-boot records).<br>**Ecosystem `[speculative]`:** Vanta / Drata integration — ADRs become controls; cold-boot records become audit artifacts. Tropo is the substrate, Vanta is the framework. |

**Verification footer — Work.** Every task has an owner and a verifier who are not the same person. Every decision carries its alternatives and its supersession chain. Every project composes from typed primitives whose shape is legible before you read the content. Work in Tropo isn't just tracked — it's shaped into artifacts a reviewer can verify without asking the author what it means. The types are the verification surface.

---

## 3. Tropo Agents

*Agent lifecycle, identity, memory, retirement — plus the session-agent catalog of specialists. Covers boot (formerly TBS) as a phase of agent lifecycle, not a sibling subsystem.*

| Market Capability | Tropo L1 | L2 Futures | L3 Futures |
|---|---|---|---|
| **Durable AI agents that remember who they are** — across sessions, generations, models, platforms. | Three-tier boot config ([ADR-032 e6c3f410](vault/files/e6c3f410.md)), soul letter (primacy + sandwich anchor), v2 three-tier memory (current + short-term + rolling history), generation log (ADR-028 self-contained identity), parallel-generation halt (ADR-016), clean retirement with living transfer. 6+ modern executives running this pattern. | **Tropo `[speculative]`:** Memory compaction via brain (richer rolling-window synthesis); automatic detection of context drift; brain-assisted briefing-package generation.<br>**Ecosystem `[speculative]`:** Claude Memory, ChatGPT Memory, and other vendor memory stores wrap cleanly as alternative Tier-3 sources; mem0 for long-term memory retrieval. | **Tropo `[speculative]`:** Marketplace of pre-built executive agent profiles (Chief of Staff, Strategist, Architect) as turnkey hires; cross-vault agent portability.<br>**Ecosystem `[speculative]`:** OAuth-based agent identity; A2A for inter-company agent interaction; Claude Code / Cursor / Cowork as harnesses the same agent-configurator targets — the loader is harness-agnostic. |
| **Multi-generational memory that accumulates** — what one agent-generation learned, the next inherits, compacted and current. | v2 memory protocol — single `memory-current.md` per agent (procedural / relationship / architectural sections); `short-term-memory.jsonl` for mid-session capture; rolling 3-generation history window compacted at every boot. Vault-level `.tropo-studio/memory/MEMORY.md` indexes cross-agent patterns. Soul letter + lineage log preserve identity across model and platform changes. | **Tropo `[speculative]`:** Brain-powered memory compaction with semantic deduplication; automatic pin-promotion of patterns that recur across generations; cross-agent memory sync for shared contexts.<br>**Ecosystem `[speculative]`:** Vector-store-backed long-term memory (mem0 / Chroma) as opt-in Tier-4; LangGraph / LlamaIndex memory adapters. | **Tropo `[speculative]`:** Team-level memory federation — knowledge that crosses agent boundaries and accumulates at the org level; verifiable memory provenance (which generation learned what).<br>**Ecosystem `[speculative]`:** Cryptographic memory attestation for regulated industries (who knew what, when). |
| **Specialist AI helpers on demand** — spawn a cold-boot verifier, a backlog analyst, an adversarial reviewer for a specific job; terminate when done. | The generated [sa.\* agent catalog](.tropo/sa-agent-catalog.md) lists every session agent present in a Studio; this package ships three (`sa.channel-health-monitor`, `sa.reconciler`, `sa.vault-janitor`) as working examples, and the catalog regenerates as you author your own. Commissioning protocol governs spawn; typed inputs / outputs; activation-log preserves every invocation. | **Tropo `[speculative]`:** Brain-scheduled session agents (run cold-boot nightly on changed files, run backlog-analyst weekly on sprint close) — cron-like but reasoning-aware. *(ADR-037 "Triggers as Embedded Governance" is the proposed roadmap artifact; stays speculative until locked.)*<br>**Ecosystem `[speculative]`:** Apple Silicon MLX for local sub-agent compute; Temporal / Inngest as optional backends when teams want managed background execution. | **Tropo `[speculative]`:** Marketplace for professional session-agent Playbooks ("a verified compliance reviewer," "a verified RFP responder").<br>**Ecosystem `[speculative]`:** Anthropic sub-agent API; Google A2A; Microsoft Agent Framework — published sa.* agents deploy across any conformant harness. |

**Verification footer — Agents.** Every agent carries its own proof-of-identity: a soul letter that re-anchors at boot, a generation log the agent itself maintains, a memory file the next generation inherits. Every sub-agent commission is recorded; every retirement is a governed act. An auditor can reconstruct who did what across a multi-generation project from the agent files alone. Agents ship with their own audit trail baked in.

---

## 4. Tropo Playbooks

*Multi-group, multi-session process orchestration + the inline reflex layer (actions + skills). Playbooks carry Groups + milestone gates + run.jsonl; skills are short how-tos; actions are parameterized constructors.*

| Market Capability | Tropo L1 | L2 Futures | L3 Futures |
|---|---|---|---|
| **Your process as executable markdown** — write how your team does a thing once; any agent can run it without rewiring. | Playbook spec v2.2 with Groups + milestone gates + run.jsonl state anchor; playbook-run capsule governs resumable executions; 19+ shipped playbook definitions (lifecycle, onboarding, migration, operations); typed pipeline subtype (pipeline.capsule v1.0) declares stages + positions + typed-artifact-per-stage. Human-and-agent readers; multi-session resumability. | **Tropo `[speculative]`:** Brain drafts playbooks from observed behavior (watches a human do X three times, proposes a playbook). AI-assisted compensation logic for interrupted runs.<br>**Ecosystem `[speculative]`:** n8n, Temporal, and Langflow as alternate execution backends when teams want managed runtimes; Tropo playbooks export as deployable workflows. | **Tropo `[speculative]`:** Professional-playbook marketplace — a compliance officer publishes her SOC 2 review playbook; another team subscribes and runs it with their data. Revenue share on verified outcomes.<br>**Ecosystem `[speculative]`:** LangGraph for stateful multi-agent orchestration; CrewAI for agent team definitions that compose into Tropo Playbooks; workflow-standards conformance (BPMN-lite export). |
| **Reflex-level AI operations** — short how-tos that fire on recognizable triggers ("regenerate the board," "archive stale entries," "create a snapshot before shipping"). | 13+ how-to skills governed by how-to.capsule, 10+ kernel actions (constructors) — light-touch bundles invoked inline without a playbook run-folder. Each carries purpose / when / params; registry-discoverable. | **Tropo `[speculative]`:** Brain matches user intent to the right skill or action automatically — "I want to ship" fires build-release.playbook.md + snapshot-creation + release-entry.<br>**Ecosystem `[speculative]`:** OpenAI function-calling and Anthropic tool-use map skills / actions to vendor tool-use APIs transparently; Zapier / n8n as external trigger sources. | **Tropo `[speculative]`:** Marketplace of verified reflexes — "the Stripe team's customer-win playbook," "the YC startup-triage reflex pack."<br>**Ecosystem `[speculative]`:** MCP-wrapped reflexes deployable across any MCP-compatible harness; IFTTT / Zapier enterprise integrations for edge triggers. |

**Verification footer — Playbooks.** A playbook is a process written down in a form a stranger can execute and a reviewer can verify. Every run leaves a run folder with a `thread.md` (what the agent thought), a `run.jsonl` (what fired when), and verification receipts (what passed / what didn't). The playbook is the intent; the run is the evidence. Together they answer *"did the process actually happen, correctly, once?"* — which is what verification infrastructure has to prove.

---

## 5. Tropo Rendering

*Board-definitions + board-snapshots + prose query vocabulary + render engine + synthesizer. Shipped as v0.3 in v1.2 — evidence-driven promotion from "part of Work" to its own subsystem.*

| Market Capability | Tropo L1 | L2 Futures | L3 Futures |
|---|---|---|---|
| **Live status dashboards without a dashboard tool** — any project, any scope, any time, generated from governed sources against live data. | Board-definition templates + board-snapshot historical captures + prose-query vocabulary v1 (subtree semantics, field predicates, combinators, cascade operators); kernel `project-board` default inherited by every project (60+ existing snapshots migrated, 85+ projects wired). Any executive can regenerate any board in-band; explicit snapshots for historical captures. | **Tropo `[speculative]`:** Brain-powered NL-to-query compilation ("show me everything Vela shipped last week grouped by subsystem" → valid query). Streaming board regeneration for large projects.<br>**Ecosystem `[speculative]`:** Observable Plot / D3 for rich visual rendering when a brain is available; Kibana-style dashboards where the vault is the data source; Excalidraw for visual board layouts. | **Tropo `[speculative]`:** Marketplace of professional board-definitions ("a SaaS product-health board," "a professional-services utilization board").<br>**Ecosystem `[speculative]`:** Metabase / Looker as the read-side over SQLite snapshots; Notion / Linear as render-only alternate surfaces that read from the vault. |
| **Historical audit trail for every project state** — *"what did project X look like on 2026-04-15?"* answered from immutable vault entries, not memory. | board-snapshot vault entries with `taken_at` / `taken_by` / `reason` / `board_definition` provenance. Immutable once written; closest-before semantics for historical queries; deletion deferred until schemaless-store ADR locks. 60+ migrated snapshots + growing. | **Tropo `[speculative]`:** Brain-generated narrative summaries over snapshot deltas ("here's what changed between Tuesday and Friday"). Automatic snapshot scheduling per project cadence.<br>**Ecosystem `[committed]`:** Git-native time travel — the vault IS a repo; `git log` over `vault/files/<uid>.md` returns full artifact history. **`[speculative]`:** Datasette for SQL querying over snapshot JSON. | **Tropo `[speculative]`:** Compliance-grade audit reports (SOC 2 change-log evidence) generated from snapshot chains.<br>**Ecosystem `[speculative]`:** SIEM integration (Splunk / Datadog); FedRAMP-tier immutable storage (S3 Object Lock, Azure Immutable Blob) as the backing store for snapshots at enterprise tier. |

**Verification footer — Rendering.** A board isn't a screenshot; it's a query declared in prose + a snapshot filed in the Vault + a regeneration any executive can run in-band. Because the render is deterministic from governed sources, an auditor can re-run last Tuesday's board today and get the same answer — or see exactly what changed. Dashboards become evidence, not status theater.

---

## 6. Tropo Governance

*Invariants + verification instruments + the kernel validator. sa.research 029 confirmed: governance and verification are one subsystem — Vela's accountability spans both.*

| Market Capability | Tropo L1 | L2 Futures | L3 Futures |
|---|---|---|---|
| **Governance without overhead** — architectural invariants enforced at the moment of action, not in an enforcement meeting. | 35+ ADRs, 7 operating principles, [ADR-035 Declared-Presence (a7c4e5b2)](vault/files/a7c4e5b2.md) (fail-loud on unreachable references across 5 surfaces), ADR-032 three-tier boot, channel capsule, directive pull pattern (ADR-024). Governance lives in the capsules that govern artifacts; agents read the rules at the point of action. | **Tropo `[speculative]`:** Brain continuously validates the full vault against ADR surface checks; surfaces drift before it compounds. Auto-generated governance reports.<br>**Ecosystem `[speculative]`:** OPA (Open Policy Agent) for policy-as-code bridges; Rego-compiled surface checks for enterprise policy frameworks. | **Tropo `[speculative]`:** Compliance-pack generator (SOC 2, ISO 27001, HIPAA) — each framework is a mapping from ADRs to controls. Marketplace of compliance-pack Playbooks.<br>**Ecosystem `[speculative]`:** Vanta / Drata / Secureframe — Tropo produces the evidence; these vendors produce the certification. In-Q-Tel / FedRAMP integrations for regulated industries. |
| **Verification built into the system** — every spec, capsule, and activation file is proven cold-boot executable by a stranger before it locks. | sa.cold-boot (60+ invocations this vault), sa.research (25+), sa.arch-specs, sa.skeptic (adversarial review), `vault/tools/tropo-validate.py` (ships in the release package; run it as `tropo-validate.py --customer`), three-instrument verification pattern (build + research + cold-boot). Every locked artifact carries verification provenance. | **Tropo `[speculative]`:** Brain-driven continuous cold-boot — on every commit, the brain spawns stranger verifiers against changed files; nightly drift reports.<br>**Ecosystem `[committed]`:** GitHub Actions / GitLab CI for cold-boot CI/CD; Dagger for reproducible verification pipelines. **`[speculative]`:** tree-sitter for deeper code-level verification. | **Tropo `[speculative]`:** Third-party verification services — publish a playbook; a certified Tropo verifier signs it. Verified professionals become a marketplace credential.<br>**Ecosystem `[speculative]`:** Sigstore for cryptographic signing of verified artifacts; EAS or similar for on-chain attestations if that becomes material. Trust-as-a-service model. |

**Verification footer — Governance.** This is the subsystem that makes the whole thesis operational. Every other subsystem produces artifacts; Governance is where those artifacts get checked against the rules that govern them — at the moment of action, not after the fact. The three-instrument discipline (build + independent review + cold-boot stranger test) is the mechanism; the ADRs and principles are the rules; the sa.* verifiers are the runtime. Tropo isn't verification-first because we say so — it's verification-first because every load-bearing artifact has its own receipt.

---

## The Meta-Thesis

Tropo exists because *as AI drives execution costs toward zero, the binding constraint on economic growth shifts from intelligence to human verification bandwidth.* The nine subsystems (the six tabled above, plus Documentation, Tropo Link and Tropo Test Harness) aren't just a product taxonomy — they're the verification stack.

- **Library** provides addressability (you can't verify what you can't locate).
- **Work** provides typed artifacts (the shape is legible before you read the content).
- **Agents** carry their own audit trail (who did what across generations is recoverable from the files alone).
- **Playbooks** turn processes into evidence (the run is the proof).
- **Rendering** makes state re-queryable (dashboards are evidence, not theater).
- **Governance** is where the rules meet the artifacts (verification-first by construction, not by policy).

Each subsystem contributes a piece; the stack is what the verification infrastructure claim rests on.

---

## Navigation

Each subsystem links to a hub that hosts its living history — what's shipped, what's active, what's queued. The hubs are where you go for detail.

| Subsystem | Hub | Scope |
|---|---|---|
| 1. Library | [Library hub (1aba710c)](vault/files/1aba710c.md) *(NEW in v1.3; authored alongside Stream A hub-realignment)* | Vault + registries + cascade indexes + UID stability + schemaless document store + cross-vault federation primitives |
| 2. Work | [Work hub (2d083137)](vault/files/2d083137.md) *(renamed from TWS in v1.3)* | Typed primitives: tasks, projects, decisions, specs, collections, concept→release chain |
| 3. Agents | [Agents hub (99ed55fd)](vault/files/99ed55fd.md) *(renamed from TAS; absorbs TBS boot content)* | Executive lifecycle + boot + session agents (sa.*) + v2 three-tier memory + retirement |
| 4. Playbooks | [Playbooks hub (76bab75f)](vault/files/76bab75f.md) *(renamed from TPS in v1.3)* | Playbook spec v2.2 + playbook.capsule v2.0 + pipeline subtype + skills + actions |
| 5. Rendering | [Rendering hub (dbc1cbbf)](vault/files/dbc1cbbf.md) *(renamed from TLGS in v1.3; reframed from layered-graph to render-engine)* | Board-definitions + board-snapshots + prose query vocabulary + render engine + synthesizer |
| 6. Governance | [Governance hub (8dd772a0)](vault/files/8dd772a0.md) *(renamed from TVS in v1.3)* | ADRs + operating principles + verification instruments + three-instrument discipline |

All hubs govern by [subsystem-hub.capsule v1.1 (8a4e21c5)](vault/capsules/tropo-subsystem-hub.capsule.md).

---

## Provenance

- **v0.1 first cut:** Argus A29 + Mike Maziarz, 2026-04-20. 7 parallel sa.research agents (records 024–030) evidence-based the L1 column; Mike shaped the L2/L3 framing. Lived at `c41a5bf0` — a vendor-internal entry that is not part of this package.
- **v1.0 LOCKED:** Argus A31, 2026-04-21. Six Mike-approved ODs from Session 2 project-plan a3a7e131 resolved:
 - OD2-A ship at vault-root (this file).
 - OD2-B `[committed]` / `[speculative]` labels on every L2/L3 cell.
 - OD2-C 12-row baseline + 2 additional rows per OD2-E = 14 rows total.
 - OD2-D verification-thesis footer per subsystem.
 - OD2-E 2 missing rows added: Library federation row + Agents memory row.
 - OD2-F new subsystem naming locked (Library / Work / Agents / Playbooks / Rendering / Governance).
- **Member of:** v1.3 Release Scope + v1.3 historical reference + [tropo-subsystems root (aae9a37b)](vault/files/aae9a37b.md).
- **Shipped as:** v1.3 release deliverable per Tropo-OS v1.3.0 Release Plan.

---

*Tropo Capabilities | v1.0 LOCKED | Argus A31 + Mike Maziarz | 2026-04-21*
*"A new user opens this file and can navigate to every component. That's the bar."*
*Supersedes v0.1 first cut `c41a5bf0` (not shipped). Matrix is the anchor; hubs are the rooms. First-contact readers start here.*
