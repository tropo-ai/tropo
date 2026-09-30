---
uid: f87e33f0
subsystem_home: docs/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
state: active
status: active
title: Tropo Documentation
description: 'Tropo Documentation — first-class subsystem hub for canonical OS documentation. Authored v1.8 (2026-05-05) per v1.8 brief fd2d9e77 D4 resolution + Mike directive ''documentation is a release deliverable, not an artifact'' (2026-05-05). Promoted from v1.8''s planned PUNT to in-cycle resolution per Mike''s importance-calibration: documentation discipline is the load-bearing axis across v1.7 → v1.10 chain. Covers KB articles + the Tropo documentation (navigation f015e2d4c58d; published at tropo-ai.com/docs and shipped in every box) + library/docs/ how-tos + the Studio Manifesto + cross-cutting OS documentation. Subject-specific docs (how-pipelines-work, how-to-write-a-playbook, etc.) re-home to their describing subsystem via per-doc judgment per Stream E1 audit (8945d2e2).'
owner: argus
created: 2026-05-05
created_by: argus-a46
modified: 2026-05-25
modified_by: orpheus-o11
tags:
  - documentation
  - subsystem-hub
  - build
  - standing
  - p0
subsystem_name: tropo-documentation
subsystem_scope: 'Canonical OS documentation — system-of-record about how Tropo IS, OPERATES, and EVOLVES. IN SCOPE: KB articles (typed kb-article at vault/files/, navigable via this hub''s member list; migrated from .tropo/kb/ at v1.19.0 per Lock A), library/docs/ long-form how-tos, the Tropo documentation (navigation f015e2d4c58d, its pages and generated changelog), the Studio Manifesto, the Tropo Glossary, the L1 canonical entry (eca73d77), Architectural Principles, cross-cutting OS-level explainers, release records, build records, cycle/audit notes. NOT IN SCOPE: audience-facing content ABOUT Tropo — Substack articles (e.g., the 7-article Studio tutorial arc, Knowledge Graphs Aren''t Enough), Shop-Floor Notes drafts, market-response essays, audience field guides — those live in agentic-builders subtree (launch-articles, building-with-maz, building-with-tropo). The line: system-of-record about Tropo''s operation belongs here; audience-facing content explaining Tropo to readers belongs in agentic-builders. Subject-specific docs re-home to their describing
  subsystem (how-pipelines-work → tropo-work; how-to-write-a-playbook → tropo-playbooks; etc.). Distinct from Library, which covers content-storage substrate + packs + crew-narrative files. Multi-parent composability allowed for genuine borderline artifacts (e.g., the Studio Manifesto is BOTH canonical OS documentation AND audience-facing brand content; declare both parents).'
file_ext: md
schema_version: 2
extraction_scope: ship
slug: tropo-documentation
lifecycle: standing
last_release_reflected: "1.96.0"
aligned_with: 8a4e21c5
release_history:
  - release_uid: f01576b6ade3
    release_version: "1.96.0"
    summary: 'Documentation owns what a stranger reads first. v1.96 names Cal and Darin before the concierge offers them, fixes the copy-paste commands that fail, fixes RELEASING.md''s four command blocks that do not execute today, and tells the truth about a box that is not a git repo.'
    registry_uid: e4526c51
    derived_from: capabilities_touched
  - release_uid: 4920ce3a
    release_version: 1.20.0
    summary: v1.20.0 ship — 4 of 13 governance-contract instances landed in folders with primary tropo-documentation membership (library/ cross-cut + context/ + research/ + tropo-business/). Content folder governance is now a typed vault entry; discoverable via hub Members section just as KB articles became at v1.19.0.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f6d7719f
    release_version: 1.19.0
    summary: v1.19.0 ship — canonical OS documentation hub. 22 KB articles migrated from .tropo/kb/*.md to vault/files/<uid>.md with member_of refined per canonical primary hub (8 articles repositioned from tropo-documentation catch-all to actual subject subsystem). Cross-reference sweep updated 172 live-substrate files / 545 path substitutions. Hub Members list now anchors KB discovery; pre-v1.19.0 catalog at .tropo/kb/00-index.md retired entirely. Stream D bundled remediation v1.0 -> v1.0.1 closed 3 P0 boot-load-bearing entry-point defects (L1 canonical entry eca73d77 + .tropo/orientation.md + .tropo/concierge/activate.md) plus 12 P1 navigation/template/governance defects from the same root cause (A56's xref sweep missed prose references + deleted catalog pointer).
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: d3861073
    release_version: 1.12.0
    summary: 'v1.11 ship: Agent Self-Description cycle introduces the L1 canonical entry document at vault/files/eca73d77.md — the single canonical ''What is Tropo?'' entry. Promoted from .tropo/orientation.md content (~75% source) + restructured per Stream 0 audit + augmented with explicit 7-hub UID coverage + boot-path + identity-continuity + verification-model sections + drift-prevention substrate via new validator Check 24. orientation.md rescoped to L2 harness map only (actions/skills/playbooks/sa.* directory). Stream 0 audit at vault/files/a70f90f3.md is a permanent vault entry per Q2 lock — drift prevention through honest provenance. v1.11 closes Property 1 of Mike-A50 Studio Quality Manifesto 2026-05-08; substrate-membership-backfill gaps surfaced during audit carry forward to v1.12. Documentation hub `last_release_reflected:` was 1.9.0 — 3 cycles stale; v1.11 brings it current.'
    registry_uid: e8e31866
    derived_from: capabilities_touched
  - release_uid: c3aac804
    release_version: 1.11.0
    summary: 'v1.11 ship: Agent Self-Description cycle introduces the L1 canonical entry document at vault/files/eca73d77.md — the single canonical ''What is Tropo?'' entry. Promoted from .tropo/orientation.md content (~75% source) + restructured per Stream 0 audit + augmented with explicit 7-hub UID coverage + boot-path + identity-continuity + verification-model sections + drift-prevention substrate via new validator Check 24. orientation.md rescoped to L2 harness map only (actions/skills/playbooks/sa.* directory). Stream 0 audit at vault/files/a70f90f3.md is a permanent vault entry per Q2 lock — drift prevention through honest provenance. v1.11 closes Property 1 of Mike-A50 Studio Quality Manifesto 2026-05-08; substrate-membership-backfill gaps surfaced during audit carry forward to v1.12. Documentation hub `last_release_reflected:` was 1.9.0 — 3 cycles stale; v1.11 brings it current.'
    registry_uid: d99e340b
    derived_from: capabilities_touched
  - release_uid: f604209d
    release_version: 1.9.1
    summary: 'v1.9.1 ship: Disambiguation primitive .tropo-studio/memory/vault-vs-studio-disambiguation.md §Path Renames extension — the catalog table that makes self-healing real (v1.8 + v1.9.0 + v1.9.1 entries; new cycles add rows). KB articles + capsule defs + prose references swept blanket (~2,613 changes / 641 files). STUDIO.md body content stays per Q2 mechanical-only scope; living agents fix-on-encounter.'
    registry_uid: 1066650e
    derived_from: capabilities_touched
  - release_uid: 1b4bb15a
    release_version: 1.9.0
    summary: .tropo/kb/how-the-tropo-ledger-works.md → how-the-tropo-vault-works.md filename rename + body sweep (26 → 0 ledger refs); Tropo Handbook (c92ae197) body sweep (7 → 0); TROPO-CAPABILITIES.md updated. Hub promoted to ship.
    registry_uid: 1b4bb15a
    derived_from: capabilities_touched
  - release_uid: 1fe60f02
    release_version: 1.8.0
    summary: 'v1.8 ship: NEW Documentation 7th subsystem hub authored at f87e33f0 (this hub) per v1.8 brief D4 mid-cycle resolution. Mike-A46 pair-design 2026-05-05 elevated from PUNT-to-v1.9 to IN-CYCLE-v1.8 after Mike importance-calibration (''documentation is a release deliverable; first-class subsystem''). Substrate changes: NEW hub project; subsystem-hub.capsule v1.4 § references 6→7 hubs; validate-capability-membership.py adds 7th hub UID; orientation.md + how-capability-membership-works.md updated. ~30 documentation-class capabilities re-homed via per-doc judgment + remainder absorbed by Documentation hub from Library placeholder. Library hub narrows scope to content-storage substrate + starter packs + crew-narratives. Stream E1 audit note 8945d2e2 closed-in-v1.8 (was PUNTED-to-v1.9 by D4).'
    registry_uid: pending
    streams_touched:
      - A
      - B
      - D
      - E
    derived_from: capabilities_touched
  - release_uid: 14e5f79c
    release_version: 1.8.0
    summary: 'v1.8 ship: NEW 7th subsystem hub authored at f87e33f0 (Tropo Documentation) per Mike-A46 mid-cycle elevation 2026-05-05 of brief D4 PUNT to in-cycle resolution; 5 documentation-class capabilities re-homed via per-doc retag (handbook + manifesto + agent-harness-research + what-is-tropo + how-tropo-is-different); v1.8 placeholder audit note 8945d2e2 closed-in-v1.8.'
    registry_uid: b14d8207
    streams_touched:
      - A
      - B
      - E
      - F
      - K
    derived_from: capabilities_touched
member_of:
  - aae9a37b
# target: added 2026-09-19 by argus-a185. Each relation named its target only inside the
# description's prose, so the relation reader refused all three (malformed_relation) and this
# record's dependencies were withheld from every inventory. The targets below are the UIDs the
# descriptions already named; each was resolved against the index before being written. No
# relation's meaning is changed and no description is edited.
relationships:
  - kind: derives-from
    target: fd2d9e77
    description: 'v1.8 brief fd2d9e77 D4 PUNT was elevated mid-cycle to in-cycle resolution per Mike-A46 pair-design 2026-05-05 (''I don''t care about the locked 6 subsystems. it is more honest to my intent of having documentation become a first class subsystem''). Documentation as 7th subsystem honors Mike''s 2026-05-05 doctrine pin: ''documentation is a release deliverable, not an artifact.'''
  - kind: addresses-finding
    target: 8945d2e2
    description: 'Stream E1 audit (8945d2e2) found 66 documentation-class capabilities at member_of: [1aba710c] placeholder = 36.7% of all governed primitives. Library hub becoming the dumping ground was structurally incoherent. Documentation hub absorbs canonical OS documentation; per-doc judgment re-homes subject-specific docs to their describing subsystem; Library narrows to packs + storage.'
  - kind: complements
    target: 1aba710c
    description: Tropo Library hub (1aba710c) — Library narrows to content-storage substrate + starter packs (library/packs/) + crew-narrative files (captains-log, crew-status-reports). Documentation handles canonical OS documentation primitives. The two hubs cover distinct scopes; both stay active.
---

## Charter

What a human reads first: the two canonical documents (the Studio Map and the Architecture Review),
the L1 entry, the KB articles and the shipped root docs. Dated, versioned, appended by delta and
re-verified; derived where a tool can derive it, hand-written only where a human must judge.

Charter dated 2026-09-05 by metis-g121; list ruled by Mike 2026-09-07 ("yes, 9, retire the prose").

## What it owns today

- `docs/`, under the contract at `docs/CAPSULE.md`: the Studio Map (`tropo-studio-map.md`, uid
  `3e581123`), the Architecture Review (`architecture-review-v5/tropo-l1-architecture-review.md`,
  uid `f0156cc12c89`), and `how-we-build-software.html`. Anything else entering that folder is
  RULED to need Mike's word.
- Prior editions `architecture-review-v1/` through `-v4/`, frozen; v4 stopped shipping 2026-09-09.
- The L1 canonical entry `vault/files/eca73d77.md`, the "What is Tropo?" document the boot chain
  points new readers at.
- The KB articles typed `kb-article`: 19 of the 30 in the index declare this hub.
- The shipped root-doc set at `vault/templates/root-docs/`: `README.md`, `START-TROPO.md`,
  `RELEASING.md`, `KNOWN-LIMITATIONS.md`.
- 68 index records declare `subsystem_hub: f87e33f0` (`jq` over `vault/00-index.jsonl`, built
  2026-09-08 20:32, a floor; the Review's section 2 reads 67, an earlier build).

## Current account

The current account is Architecture Review v5, section 2, "The system map — three layers, nine
subsystems, and a CI lane outside them", and section 22, "How Tropo builds software — the process
canon". Measured at commit `51803f445` on 2026-09-08, system version 1.95.0. Section 2
carries the nine-subsystem table and this hub's row; section 22 records the canon's rendered half as
stale by its own currency rule. The Review and the Map are this subsystem's products.

## History

This hub's prose as last edited 2026-09-08 (5,395 words, `wc -w`) is preserved as dated history in
`library/subsystem-hub-history/`. The frontmatter above is derived by the release step; its newest
`release_history` row and `last_release_reflected` read 1.96.0.
