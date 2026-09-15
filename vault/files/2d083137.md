---
uid: 2d083137
subsystem_home: vault/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
status: evergreen
state: active
title: Tropo Work
description: Living history of Tropo Work — typed work primitives (tasks, projects, decisions, specs, collections, concept→release chain), owner/verifier separation, project network model.
owner: metis
created: 2026-04-14 00:00:00+00:00
modified: 2026-05-05
modified_by: argus-a45
tags:
  - work
  - tws
  - subsystem-hub
  - build
  - standing
  - p0
  - tropo-work-v3
subsystem_name: tropo-work
subsystem_scope: 'Typed work primitives — entity / project / pipeline / pipeline-run / board / capsule-definition + WorkItem subtypes (note, task, design-brief, arch-spec, build, release, document, decision, collection-ref). Status (intrinsic lifecycle) decoupled from pipeline-position (run property). User-authored work-pipelines; content terminates in document (status: published) per Decision 11.'
file_ext: md
schema_version: 2
extraction_scope: ship
slug: tropo-work
primary_collection: ee72a1d9
tasks_collection: 1fe9b363
member_of:
  - aae9a37b
lifecycle: standing
created_by: argus-a23
last_release_reflected: "1.97.0"
current_subsystem_version: 3.0.0
current_arch_spec: 8b3f1d92
historical_arch_specs:
  - f2e8a7b1
aligned_with: 8a4e21c5
release_history:
  - release_uid: f01511b08f86
    release_version: "1.97.0"
    summary: 'Work owns the pipelines and the work graph. v1.97 delivers the roadmap type and the living placement model: a row moves with one edit, later is a valid slot, the release board renders from the record, and the release plan is a native mint. Graph-writing gestures land the pipeline rule as acceptance criteria on the groomer, lock, close and archive gestures. The customer event bus tells the truth: the v2 ledger cutover is minted at genesis from the customer Studio''s own evidence, a sender can see their own open requests, and emit stops printing an id the record lacks.'
    registry_uid: 0e8d41b6
    derived_from: capabilities_touched
  - release_uid: 4920ce3a
    release_version: 1.20.0
    summary: v1.20.0 ship — agent identity migration cross-cuts for work-management roles. d.pm + Talos + Cosmo charter member_of cross-cut tropo-work. 3 governance-contract instances at work-management folders (agents/directors/ + research/ cross-cut + agents/operations/). Work-management substrate continues to be the heaviest cross-cut domain.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f6d7719f
    release_version: 1.19.0
    summary: 'v1.19.0 ship — work-management playbooks migrated to vault/files/: chief-of-staff-operational-health (56af4a40) / import-to-ledger (d8a14c7b) / post-incident-review (72a2bae5) / vault-maintenance (a4f2e819) / vault-pruning (2e0e56a1). KB articles documenting work primitives migrated. project-plan (f7b9c4a2) + task (3289712a) + ship-artifact (eeb59ddf) + pipeline (e4c8a6b2) + pipeline-run (5a8f3b2c) capsules refactored to 5-section pedagogy. Two archived zombie KB articles (d0480821 + 60228176) self-healed mid-cycle (Path 1); Path 2 dogfood (e0ef5940) filed for proper archive treatment.'
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f7c4e3a8
    release_version: 1.9.2
    summary: 'v1.9.2 ship: release-plan.capsule v1.2 → v1.3 amendment (UID a3f1e7b2 preserved) — NEW REQUIRED `hub_summaries: {hub_uid: text}` field giving the auto-fire executor an authoring surface for per-hub release-impact prose; soft principle prose for `capabilities_touched:` substantive-amendment semantics (no mechanical rule, no validator — Mike-A49 over-engineering catch); 3 new validation checks (21 honor-system at v1.9.x → ERROR at v1.10; 22 length bounds 50-1500 chars; 23 honor-system substantive-amendment discipline). pipeline.capsule v2.3 → v2.4 amendment (UID e4c8a6b2 preserved) — activates the v2.3 pre-doc §Sub-pattern entry for `update-subsystem-canonical-docs` step; Q7 walk reframe narrowed scope to FRONTMATTER ONLY (hub body sections are human documentation per carry-forward 4b7a9d3f). Both work-domain capsules are members of tropo-work per v1.8 Stream B1 backfill.'
    registry_uid: a4dc0344
    derived_from: capabilities_touched
  - release_uid: 1b4bb15a
    release_version: 1.9.0
    summary: vault/AGENTS.md title rewrite (ledger/ → vault/) + body sweep (31 → 0 ledger refs); .tropo/schema/ledger-index-schema.md → vault-index-schema.md filename rename + body sweep; v1.8 release entry (14e5f79c) stripped of cycle-root member_of (0f0a94f7). Hub promoted to ship.
    registry_uid: 1b4bb15a
    derived_from: capabilities_touched
  - release_uid: e8a7c4d2
    release_version: 1.6.0
    summary: v1.4 → v1.6 catch-up. task v3.0 → v4.0 BREAKING (v1.4.4; 323-file migration); tropo-work L0 root primitive (b8e5f3a2, NEW v1.6); dev-pipeline rename + reparent; legacy-work-pipeline rename + reparent; vault-inbox merge (01-vault-inbox); activation-root-project pattern (Decision 3 substrate invariant).
    registry_uid: de091492
    derived_from: manual_authoring
  - release_uid: a676a5f2
    release_version: 1.7.0
    summary: 'v1.7 ship: pipeline-run.capsule v1.1 → v1.2 (§Workshop signage + 3 sub-patterns: activation-root-project compliance, sa.* dispatch via `dispatches` kind, subsystem-registry write at ship gate); v1.7 activation root project (51ee36a6, second instance of substrate invariant); NEW dev-pipeline step `groom-subsystems` (a5554670; first instance of pipeline-step-with-sa.* verifier pattern); aggregator archive includes 3 TWS-prefixed work-aggregator files.'
    registry_uid: 43ba6ce4
    streams_touched:
      - A
      - B
    derived_from: manual_authoring
  - release_uid: 14e5f79c
    release_version: 1.8.0
    summary: 'v1.8 ship: pipeline.capsule v2.3 + pipeline-run.capsule v1.3 (§Studio pre-doc for v1.9 step-7); 7 work-management primitives backfilled with member_of:[2d083137] including how-pipelines-work + how-projects-replace-folders + how-channels-work + how-tropo-work-works + tropo-work-v3 docs retagged from Library placeholder per per-doc judgment.'
    registry_uid: 7d0f4e63
    streams_touched:
      - A
      - B
      - E
      - F
      - K
    derived_from: capabilities_touched
---

## Charter

The product, in Mike's definition: the vault plus governance plus pipelines plus capsules. Typed work objects (project, task, decision, release plan and their specs) and the pipelines that move them to done with verification at every gate. The cockpit app is a window onto it, never the store.

Charter dated 2026-09-05 by metis-g121. Mike ruled the nine-subsystem list 2026-09-07 — `.tropo-studio/registries/subsystems.yaml` carries `status: ruled`, `ruled_verbatim: "1. yes, 9, retire the prose"`.

## What it owns today

- The typed work capsules in `vault/capsules/`: project, task, decision, release, release-plan, pipeline, pipeline-run, plus `tropo-roadmap.capsule.md`, new in v1.97 (locked 2026-09-10).
- The work records in `vault/files/`: 779 projects, 624 tasks, 126 releases, 71 decisions, 59 release plans (`grep -l '^type: <t>$' vault/files/*.md | wc -l`, 2026-09-14; decisions grep to 72, but `df73af30.md` is a `type: document` quoting the type).
- The two ignition pipelines, `dev-pipeline` (`vault/files/cd1fcd25.md`) and `release-pipeline` (`vault/files/634913c2.md`), two of nine root definitions (`grep -l '^role: root' vault/files/*.md`), journalled in `vault/pipeline-runs/` (207 run folders).
- The pipeline engine `vault/tools/9e7003b1.py`, whose `derive_state()` folds every run journal, and `vault/tools/tropo-close-dev.py`.
- Approver independence: RULED as Rule 14 (`vault/capsules/tropo-task.capsule.md`), BUILT as Check 22, which emits WARN, not ERROR; verifier independence is recommended only.
- The Studio inbox project `vault/files/2d5f9b04.md` (`01-studio-inbox`), where undeclared work lands.
- 138 vault files declare `subsystem_hub: 2d083137` (awk over that frontmatter block, 2026-09-14; the 2026-09-08 index sees 78, stale).

## Current account

Architecture Review v5 at `docs/architecture-review-v5/`, sections 9 — Tropo Work and 11 — Pipelines, playbooks, loops. Measured at commit `51803f445`, 2026-09-08; section 9 took its figures at `0e67e9a25`.

## History

This hub's prose (4,093 words, last edited 2026-09-14 per git log) retires to `library/subsystem-hub-history/`, which today holds only its README; the move is the owner's step. The frontmatter is derived by the release step and stays current.
