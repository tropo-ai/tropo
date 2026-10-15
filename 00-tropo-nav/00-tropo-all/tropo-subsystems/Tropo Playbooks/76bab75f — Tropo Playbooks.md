---
uid: 76bab75f
subsystem_home: vault/playbooks/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
status: evergreen
state: active
title: Tropo Playbooks
description: Living history of Tropo Playbooks — playbook spec v2.2, executor, compensation, run-folder model, pipeline subtype, skills + actions as the inline reflex layer, marketplace (forward-look).
owner: argus
created: 2026-04-14 00:00:00+00:00
modified: 2026-10-06
modified_by: orpheus-o44
tags:
  - playbooks
  - tps
  - subsystem-hub
  - build
  - standing
  - p0
subsystem_name: tropo-playbooks
subsystem_scope: Playbook Spec v2.2, playbook.capsule v2.0, pipeline.capsule v1.0 (playbook subtype), executor + compensation + run folder, skills + actions (reflex layer), marketplace forward-look.
file_ext: md
schema_version: 2
extraction_scope: ship
slug: tropo-playbooks
primary_collection: 641c275d
tasks_collection: ff417bf7
member_of:
  - aae9a37b
lifecycle: standing
created_by: argus-a23
last_release_reflected: 1.55.0
aligned_with: 8a4e21c5
release_history:
  - release_uid: 6632f651
    release_version: 1.27.0
    summary: v1.27.0 ship — Dev-Pipeline Enforcement Hardening playbook contributions. AMENDED update-subsystem-canonical-docs.py executor (Stream B) — --release-plan-uid is now optional; brief-based releases (post-v1.21.0 pattern) can use the executor by passing only --release-entry-uid; the executor reads capabilities_touched + hub_summaries from the release entry directly. Legacy plan-based path preserved (both coexist). Pipeline self-documents both release patterns at build time now.
    registry_uid: e7842a1c
    derived_from: capabilities_touched
  - release_uid: bcdf390c
    release_version: 1.26.0
    summary: v1.26.0 ship — Memory Subsystem v2 → v3 playbook amendments. AMENDED [agent-retire.playbook v2.7 → v2.8 (e2c7d185)](../../.tropo/playbooks/agent-retire.playbook.md) — Step 1.1.5 now dispatches sa.memory-curator with trigger=retire (per-spawn ephemeral; suggest-don't-write; ratification-via-live-channel) rather than retiring agent doing in-line compaction. v1.24.0's v2.7 was the tactical fix (executive compacts); v1.26.0 v2.8 is the architectural fix (curator owns it async + composes with score formula + verification-before-use). AMENDED [agent-activation.playbook v2.8 → v2.9 (99341618)](../../.tropo/playbooks/agent-activation.playbook.md) — Step 2.5 now dispatches sa.memory-curator with trigger=boot (additive fold + verification-before-use). Both playbooks compose with new memory.capsule + sa.memory-curator + score formula doctrine — curator is the canonical memory-fold mechanism going forward.
    registry_uid: d9c7a32f
    derived_from: capabilities_touched
  - release_uid: 4920ce3a
    release_version: 1.20.0
    summary: 'v1.20.0 ship — boot-chain reshape. agent-activation.playbook v2.4 → v2.5: Group 0 Steps 0.1/0.2/0.3 updated to read from converged substrate via UID resolution (kernel pointer + canonical vault substrate two-file pattern at tiers 1 + 2; tier 3 fully migrated per agent in Stream B). Backward-compatibility fallback preserved for legacy paths during cycle. ADR-032 (three-tier boot configuration model) revised in-cycle.'
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f6d7719f
    release_version: 1.19.0
    summary: 'v1.19.0 ship — Studio-root behavior-primitive migration. 7 Studio-root playbooks migrated from playbooks/*.md to vault/files/<uid>.md with canonical member_of edges: build-release (9d58acc8) / chief-of-staff-operational-health (56af4a40) / import-to-ledger (d8a14c7b) / post-incident-review (72a2bae5) / vault-maintenance (a4f2e819) / vault-pruning (2e0e56a1) / welcome (e98420c3). fleet-ops.playbook excluded per Tier 2 boot-load-bearing rule. Cross-reference sweep updated 45 files / 91 substitutions including Tier 2 boot extension vault-maintenance.playbook reference. playbooks/ folder reduced to fleet-ops + AGENTS.md.'
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: d6e7f8a9
    release_version: 1.13.0
    summary: 'v1.13 ships publish-pipeline (e2f4a8c1) as governed playbook-class substrate. Root entry transitions status: draft → active per dev-pipeline precedent (root activates; stages + steps stay at draft per pipeline.capsule v2.4 state machine). The pipeline becomes operationally invokable for first run (Mike-driven, post-ship). Mirrors dev-pipeline architectural pattern at the per-piece scale that publishing operates on. publish-pipeline joins dev-pipeline as the second governed pipeline-class playbook in Tropo Studios; tropo-playbooks subsystem now carries TWO operational pipeline primitives.'
    registry_uid: 6969e3a1
    derived_from: capabilities_touched
  - release_uid: f7c4e3a8
    release_version: 1.9.2
    summary: 'v1.9.2 ship: NEW dev-pipeline step `update-subsystem-canonical-docs` (WorkflowNode UID 9d4f7e21) inserted in build stage between author-arch-spec-artifacts (24f16afc) and the deploy-stage transition. Auto-fires Rule 12 hub release_history derivation per release.capsule v3.4 — closes the three-cycle manual-substitute pattern (v1.8 + v1.9.0 + v1.9.1 each ran a hand-written `append-v1-X-hub-rows.py` script). Build stage now 2-step linear chain (24f16afc → 9d4f7e21); pipeline grows from 8 to 9 visible leaf steps. Executor module at `.tropo/scripts/dev-pipeline/update-subsystem-canonical-docs.py` is permanent substrate (not per-cycle scaffold). Round 2 fold added idempotency guards on hub + registry writes + silent-filter audit trail; Round 3 sweep closed UID-confusion residuals.'
    registry_uid: e92ee61d
    derived_from: capabilities_touched
  - release_uid: f604209d
    release_version: 1.9.1
    summary: 'v1.9.1 ship: activation playbook v2.3 path references swept .tropo-vault/ → .tropo-studio/; concierge .tropo/concierge/activate.md path references + STUDIO.md cross-refs (10) updated. Boot-contract surface verified PASS clean by sa.cold-boot 141 (Q3 walk-through ✓ Q4 concierge ✓).'
    registry_uid: 459ae0d2
    derived_from: capabilities_touched
  - release_uid: 1b4bb15a
    release_version: 1.9.0
    summary: 'Boot-path script-name fixes in playbooks (rebuild-ledger.ts → vault/tools/tropo-rebuild-vault.py): grooming.playbook, run-release-test-plan.playbook, evaluate-tropo.playbook. Hub promoted to ship.'
    registry_uid: 1b4bb15a
    derived_from: capabilities_touched
  - release_uid: e8a7c4d2
    release_version: 1.6.0
    summary: 'v1.4 → v1.6 catch-up. v1.4.2 test-harness suite NEW; v1.4.4 + v1.5 concierge-paths additions; dispatch-walker v0.3 spawn-blocklist gap (closed v1.7 Stream C1); playbook.capsule v2.0 → v2.4 evolution (Workshop signage + Test-Harness in-capsule subtype + field-vs-shape graduation-threshold + §Pending Sub-Requirements pattern + Validation Checks 20+21 + pattern_exemplar:d0c00001). Most stale subsystem hub by cycle count: 6 cycles unreflected pre-v1.7.'
    registry_uid: 88d9bec6
    derived_from: manual_authoring
  - release_uid: a676a5f2
    release_version: 1.7.0
    summary: 'v1.7 ship: NEW groom-subsystem-hub.skill (a01e15ef); NEW dispatch-sa-step.skill (1a308e85) — first-instance scaffolding for the pipeline-step-with-sa.* verifier pattern (formalized at v1.10 Enforcement). dispatch-walker.playbook v0.3 → v0.3.1 (§Scope clarification, Stream C1 closure). Playbook Spec v1.0 (77d14e53) cascading supersession close to v2.2 (e6d373bc); v1.0 archived with bidirectional pair complete (Stream B6).'
    registry_uid: f0d905ca
    streams_touched:
      - A
      - B
      - C
    derived_from: manual_authoring
  - release_uid: 14e5f79c
    release_version: 1.8.0
    summary: 'v1.8 ship: 44 playbook-class primitives backfilled with member_of:[76bab75f] including all .tropo/playbooks/ + playbooks/ files + procedural capsules (action.capsule + how-to.capsule + playbook.capsule) + playbook orchestration skills + how-to-write-a-playbook retagged from Library placeholder per per-doc judgment.'
    registry_uid: 9f2b6085
    streams_touched:
      - A
      - B
      - E
      - F
      - K
    derived_from: capabilities_touched
---

## Charter

Governed procedure: the activation and retirement playbooks, the dev and release pipelines, the loops that run on a cadence, and every actionable step an agent follows rather than invents. A playbook is substrate with a run journal, not prose with good intentions.

Charter dated 2026-09-05 by metis-g121; the subsystem list was ruled by Mike on 2026-09-07 ("yes, 9, retire the prose").

## What it owns today

- `vault/playbooks/` — 29 playbook files (`ls vault/playbooks/*.md | wc -l`, 2026-09-14), including Agent Activation (`99341618.md`) and Agent Retirement (`e2c7d185.md`, v4.2).
- `.tropo/playbooks/` — 19 boot-facing `*.playbook.md` files at the top level (`ls .tropo/playbooks/*.playbook.md | wc -l`, 2026-09-14).
- The pipeline definitions: nine root pipelines (`grep -l '^role: root' vault/files/*.md | wc -l`, 2026-09-14), among them `dev-pipeline` (`cd1fcd25`), `release-pipeline` (`634913c2`), `doc-pipeline` (`5a4337ff`) and `test-pipeline` (`da3f50dc`).
- Ten `type: loop` entries in `vault/files/` (`grep -rl '^type: loop' vault/files/ | wc -l`, 2026-09-14). What dispatches them on a cadence is studio-ops, not this subsystem.
- The governing capsules in `vault/capsules/` — `tropo-playbook`, `tropo-pipeline`, `tropo-loop`, `tropo-action` — and the ten single-gesture files in `vault/actions/`.
- The run journals: `playbook-runs/` (851 folders) and `vault/pipeline-runs/` (207 folders), both counted 2026-09-14. 119 index rows tag this hub (`subsystem_hub` in `vault/00-index.jsonl`, built 2026-09-08).

## Current account

The current architecture of this subsystem is Architecture Review v6, sections 11 — Pipelines, playbooks, loops — and 13 — Callable surfaces, with section 12 — Recurring machinery — studio-ops v2.0 — covering what dispatches the loops; measured on 2026-10-04 against public release v1.102.0 and shipped in this Studio at docs/architecture-review/.

## History

This hub's prose (8,461 words; last edited 2026-09-05 per `git log`) is preserved as dated history in `library/subsystem-hub-history/`. This file's frontmatter is machine-derived and left untouched; its newest `release_history` row reads v1.27.0 and `last_release_reflected` reads 1.55.0.
