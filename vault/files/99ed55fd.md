---
uid: 99ed55fd
subsystem_home: agents/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
status: evergreen
state: active
title: Tropo Agents
description: Living history of Tropo Agents — executive lifecycle, three-tier boot configuration (absorbs former TBS), soul letter + lineage, v2 three-tier memory system, session agent catalog (sa.*), fleet operations, retirement. Every agent primitive lives here.
owner: vela
created: 2026-04-14 00:00:00+00:00
modified: 2026-05-05
modified_by: argus-a45
tags:
  - agents
  - tas
  - subsystem-hub
  - build
  - standing
  - p0
  - absorbs-tbs
subsystem_name: tropo-agents
subsystem_scope: Executive lifecycle, three-tier boot (ADR-032; absorbs TBS), soul letter, v2 memory, session agents (sa.*), fleet-ops, agent-configurator, create-executive-agent skill.
file_ext: md
schema_version: 2
extraction_scope: ship
slug: tropo-agents
primary_collection: 7698b824
tasks_collection: 66572e33
lifecycle: standing
created_by: argus-a23
last_release_reflected: "1.97.0"
aligned_with: 8a4e21c5
release_history:
  - release_uid: f01511b08f86
    release_version: "1.97.0"
    summary: 'Agents owns boot, retirement and first encounter. The assembled v1.97 includes consent before Po’s first action, one ordered boot sequence, 24 curated starter lessons, generation-targeted recovery and safe late retirement, and the accepted clone-root observer repair. Mike accepted actual use of the upgraded v1.96 MindBridge Studio; no repeated customer action is owed. The v1.97 first-use walk still failed on missing or stale mandatory write guidance after setup and companion creation, so a fresh installation may need operator assistance before its first governed task. That failure and the later duplicate Po P1 activation finding remain disclosed, with corrections and the complete rehearsal retest assigned to v1.98.'
    registry_uid: 09500e43
    derived_from: capabilities_touched
  - release_uid: f01576b6ade3
    release_version: "1.96.0"
    summary: 'Agents owns the first two days. v1.96 gives a stranger a first message that says what the agent can do and what it actually read, an identity file that does not contradict itself, a box that does not call its own files anomalies, one sentence on disk saying how to come back tomorrow, and a documented retire gesture.'
    registry_uid: 98652385
    derived_from: capabilities_touched
  - release_uid: 71b5a973
    release_version: 1.86.0
    summary: 'v1.86.0 (pre-ship at this row; fire pending Mike). Working With Real Files reaches customer studios: tropo-folder mount (attach/adopt/reconcile), mount-aware import walker, tropo-extract-text (cdadf603) with FTS-indexed mounted-binary text, tropo-mount-folder skill (e392a8e6). Delivery-path repair rides along: publish fire verifies published == fired; cold-walk clearance fail-closed; import-closure preflight. Update-walk playbook 71f186cf made walkable (11 defects, d220d43b). Row written at dev-pipeline step 9d4f7e21, run 635b62b7, activation ff6f762e.'
    registry_uid: 3a8d2c5f
    derived_from: capabilities_touched
  - release_uid: bcdf390c
    release_version: 1.26.0
    summary: 'v1.26.0 ship — Memory Subsystem v2 → v3. Substrate-introducing for Tropo Agents: NEW memory.capsule v1.0 (a5b3c891) governing memory entries as typed primitive (11-field schema, 4-tier state machine stm→current→topic→archival→demoted, author-vs-curator governance contract); NEW sa.memory-curator v1.0 (50c0bdce) — per-spawn ephemeral session agent operationalizing ADR-020 (Curator Protocol) + ADR-021 (Historian Protocol) in one composable definition; suggest-don''t-write contract via MODE A live-channel ratification. NEW agents/sa/sa.memory-curator/ directory structure (activation-log + workspace). Migrated all 5 active executives + vault-level memory to v3 directory structure (entries/, topics/, history/). 4 sample v3 memory entries authored as schema exemplars (cf9bc7c9 + 15894f85 + 0515d7a0 + 1fee9220). Cross-sleeve gauntlet (Stream 7) PASS in Sonnet 4.6 sleeve — Operating Principle 8 verified at memory-substrate level. Ship-time gauntlet (Stream 8) sa.cold-boot-004 + sa.skeptic-004
      parallel dispatch surfaced 4 P0 + 8 P1; v1.26.0.1 bundled remediation closed all P0s + load-bearing P1s in-cycle (pinned_by schema changed to array; score thresholds recalibrated to 0.55/0.30/0.10; validator rule 6 amended for archival path).'
    registry_uid: c9e2a781
    derived_from: capabilities_touched
  - release_uid: 4920ce3a
    release_version: 1.20.0
    summary: v1.20.0 ship — agent identity migration. 35 identity vault entries authored at vault/files/<uid>.md across 8 agents (Vela first as boot smoke test subject per Mike-A57 Q4 improvement; then Argus + Metis + Cosmo + Tropo + d.pm + Orpheus + Talos after Mike quick-backup). Charter/soul/status/generation-log/tier-3 boot-extension for each agent with canonical member_of edges into tropo-agents + v1.20.0 activation root + agent's working subsystem hubs. Tropo's pre-existing UIDs from v1.17.0 honored. Agent identity is now a vault-queryable graph node, not a folder traversal; agent portability becomes a 1-hop query (proven via Stream E PoC).
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f6d7719f
    release_version: 1.19.0
    summary: v1.19.0 ship — KB articles documenting the agent class (how-agents-work 6f675456 / agent-lifecycle 37c268ff / parallel-orientation-sweep 66551a7a / how-tropo-update-orchestration-works e668a385) migrated to vault/files/ with canonical member_of. session-agent.capsule (b4e2a718) refactored to 5-section pedagogy pattern; history at session-agent.history.md (709efecd). No agent-identity migration this cycle; composes into v1.20.0 (Convergence Phase 2) per Lock E sequencing.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f604209d
    release_version: 1.9.1
    summary: 'v1.9.1 ship: All Tier 3 boot extensions (Argus, Vela, Metis, Talos, Orpheus, Silas, Mike.cos) path references updated; sa.* CAPSULE.md cross-references swept; agents/sa/.tropo-vault/ → agents/sa/.tropo-studio/ + every operations/<name>/.tropo-vault/ → .tropo-studio/ + directors + visitors. Boot-contract sa.cold-boot 141 verified Argus + Vela compositions resolve PASS clean (Q2 ✓).'
    registry_uid: c67530a9
    derived_from: capabilities_touched
  - release_uid: 1b4bb15a
    release_version: 1.9.0
    summary: NEW vault-vs-studio-disambiguation memory primitive at .tropo-studio/memory/ — context-dependent fix-on-encounter rule with predicate-shape tiebreaker, capitalization-not-discriminator clarifier, flag-don't-guess catalog. Hub promoted to ship.
    registry_uid: 1b4bb15a
    derived_from: capabilities_touched
  - release_uid: e8a7c4d2
    release_version: 1.6.0
    summary: v1.4 → v1.6 catch-up. activation-log.capsule v1.0 NEW (v1.4.2; 8406c4f8); sa.user-error-walker v1.0 NEW (v1.4.2; 3c844ee6); sa.first-use-walker v0.2 (6742f183); sa.pipeline-walker (a71ace01); agent.capsule typed primitive; session-agent.capsule v1.3 record_extensions; directors/ class (4 d.* agents); dev-pipeline as pipeline-as-agent (cd1fcd25, v1.6); mike.cos hybrid Chief of Staff.
    registry_uid: d139635b
    derived_from: manual_authoring
  - release_uid: a676a5f2
    release_version: 1.7.0
    summary: 'v1.7 ship: NEW sa.hub-groomer (18a3d11a) — first instance of pipeline-step-with-sa.* verifier pattern; multi-instance worker/judge dual-mode swarm with executor-orchestrated dispatch; ships paired with new dev-pipeline step `groom-subsystems` (a5554670). dispatch-walker.playbook v0.3 → v0.3.1 (§Scope clarification — walker blocklist scope-limited; doesn''t propagate to other sa.* dispatch). Aggregator archive includes 3 TAS + 3 TBS legacy aggregator files.'
    registry_uid: 749b02c2
    streams_touched:
      - A
      - B
      - C
    derived_from: manual_authoring
  - release_uid: 14e5f79c
    release_version: 1.8.0
    summary: 'v1.8 ship: 31 agent-class primitives backfilled with member_of:[99ed55fd] including all sa.* agents + agent-class capsules + agent skills + how-to-retire + parallel-orientation-sweep retagged from Library placeholder per per-doc judgment.'
    registry_uid: 8e1a5f74
    streams_touched:
      - A
      - B
      - E
      - F
      - K
    derived_from: capabilities_touched
absorbs:
  - b8daa232
member_of:
  - aae9a37b
relationships: []
---

## Charter

The crew and the concierge: agent identity that survives generations (charter, soul, memory, lineage), the boot and retirement lifecycle, session agents and the companions a new studio starts with. Po lives here. Every agent detects a missing identity; only the arrival conversation mints one.

Charter dated 2026-09-05 by metis-g121 in `.tropo-studio/registries/subsystems.yaml`, where the nine-subsystem list is RULED — Mike, 2026-09-07: "1. yes, 9, retire the prose".

## What it owns today

- `agents/` — nine lineages (argus, cosmo, metis, orpheus, po, stratus, talos, tropo, vela), each carrying a `lineage.jsonl`. Stratus and tropo have no `transfers/`; po has no `.tropo-capsule/`. 362 `born`, 355 `retired` (the `t` field of every record in those files); 124 per-generation letters, in five (`ls agents/*/transfers/*.md | grep -cE '/[A-Za-z]+[0-9]+\.md$'`). Both at `0e8fb4f57`, 2026-09-14.
- Lifecycle tools: `vault/tools/tropo-lineage.py` (`born`/`retire`/`who`/`log`), `vault/tools/tropo-compact-continue.py` (continuation — it writes no lineage), `vault/tools/lib/boot_identity.py`, `vault/tools/tropo-boot-identity.py`.
- Boot configuration's three tiers: `.tropo/boot-config.md`, `.tropo-studio/agent-boot.extension.md`, each agent's `§Boot-Extension`; plus the drift-gated derivations `.tropo/boot-fast-path.md` and `.tropo/boot-digest.md`. Canonical procedure: playbook `vault/playbooks/99341618.md`.
- Session agents: 16 `sa.*` classes under `agents/sa/` (`ls -d agents/sa/sa.*`), with `agents/sa/commission-quickref.md` and the catalog `.tropo/sa-agent-catalog.md`.
- Agent-class capsules in `vault/capsules/`: `tropo-agent`, `tropo-session-agent`, `tropo-memory`, `tropo-agent-configurator` (`*.capsule.md`); skills `vault/skills/tropo-create-executive-agent.md`, `tropo-memory-write.md`.
- Po and the companions: `agents/po/`, `.tropo/concierge/activate.md`, `vault/tools/tropo-genesis-companions.py`. Memory sits at `agents/<slug>/.tropo-capsule/memory/entries/` and `.tropo-studio/memory/entries/`.

## Current account

The current account is Architecture Review v5 (`docs/architecture-review-v5/`), sections 5 — Agent lifecycle: boot, session, retirement, succession; 6 — The crew's physical topology: one agent, one clone, main is the bus; 7 — Memory architecture; 14 — Identity, genesis, and arrival. Measured at commit `51803f445` on 2026-09-08 against studio v1.95.0; it marks BUILT, PROVEN and RULED separately.

## History

This hub's earlier prose body (3,905 words) moves to `library/subsystem-hub-history/` as dated history once the owner files it. Frontmatter release rows are derived by the release step and left untouched.
