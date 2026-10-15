---
uid: 3a207ed3
subsystem_home: vault/events/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
status: evergreen
state: active
title: Tropo Link
description: The eighth subsystem hub. Houses the permanent Tropo agent + the linkage substrate between every Tropo Studio and Tropo HQ — agent identity (charter, soul, activation, boot extension), governance contract (kernel-managed-vs-user-owned), briefing package (release-news substrate), welcome playbook (four-phase first-user experience), harness-portable schedule registry + opt-in adapters, and the federation foundation thesis. The conduit. HQ pushes; Studios pull; nothing flows back.
owner: tropo
created: 2026-05-10
modified: 2026-10-06
created_by: argus-a55
modified_by: orpheus-o44
tags:
  - tropo-link
  - subsystem-hub
  - permanent-tropo-agent
  - hq-push-studio-pull
  - first-user-experience
  - harness-portable-scheduling
  - federation-foundation
  - v1.17.0
  - new-subsystem
  - p0
subsystem_name: tropo-link
subsystem_scope: Permanent Tropo agent (executive-class brand-as-agent host) + four-phase first-user experience (welcome.playbook successor to v1.4-era concierge paths) + kernel-managed-vs-user-owned governance contract + briefing-package release-news substrate + harness-portable schedule registry + Claude Code adapter (opt-in) + federation foundation thesis (v2.x+). The HQ↔Studio linkage as a coherent architectural piece.
file_ext: md
schema_version: 2
extraction_scope: ship
slug: tropo-link
lifecycle: standing
last_release_reflected: 1.17.0
aligned_with:
  - 8a4e21c5
governed_by: 8a4e21c5
member_of:
  - aae9a37b
  - 03ccd072
release_history:
  - release_uid: 4920ce3a
    release_version: 1.20.0
    summary: v1.20.0 ship — Tropo agent identity migration. Tropo's charter (9eaf53c6) + soul (14ed5da6) + agent-boot.extension (478b0b0c) migrated to vault/files/ with pre-existing UIDs honored. Permanent Tropo agent introduced at v1.17.0 now fully governed under v1.20.0 convergence pattern.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f6d7719f
    release_version: 1.19.0
    summary: v1.19.0 ship — welcome.playbook (e98420c3) migrated from playbooks/welcome.playbook.md to vault/files/<uid>.md with member_of edges declaring multi-subsystem reach (tropo-link primary + tropo-playbooks + tropo-agents + v1.17.0 activation root). how-tropo-update-orchestration-works (e668a385) migrated. The 8th subsystem (introduced at v1.17.0 with the permanent Tropo agent + tropo-link hub) carries the first-user experience surface; v1.19.0 ensures its primary playbook is governed alongside other Studio-level playbooks.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: dbb0bace
    release_version: 1.17.0
    summary: 'Subsystem-introducing ship: NEW permanent Tropo agent + agents/tropo/ kernel-managed identity + CAPSULE.md governance contract + briefing-package release-news substrate + welcome.playbook four-phase first-user experience (3 v1.4-era concierge artifacts RECYCLED) + tropo-schedule.yaml registry + Claude Code adapter + Hooks 1+3 in agent-activation.playbook + Hook 2 in create-an-agent.playbook + v1.17.0 brief walk-locked v0.2 with multi-cycle Convergence Locks A-E + federation foundation thesis filed for v2.x+ + Tier 2 gap dogfood for v1.18.0+ + Studio Manifesto vocabulary dogfood for v1.18.0+. Soul principal-locked by Mike at ship; ship signal ''Lock and Ship.'''
    registry_uid: v1.17.0-tropo-link-row
    derived_from: capabilities_touched
subsystem_hub:
  - 8dd772a0
---

## Charter

Coordination as an append-only audit trail: the event bus, party addressing, receipts, and the wake discipline (push what you finish, fetch before you listen). It is how agents that are never awake at the same time stay one crew, and how a studio reaches other studios. (The L1's "scheduling primitives" wording is v1.17; the bus is what shipped.)

Charter dated 2026-09-05 by metis-g121; list ruled by Mike 2026-09-07 ("yes, 9, retire the prose").

## What it owns today

- **The log at `vault/events/`.** A frozen legacy epoch, `00-events.jsonl`, at 6,678 rows (`wc -l`), plus per-writer streams in `streams/` — 373 files carrying 8,400 rows at commit `0e8fb4f57` (`ls streams | wc -l`; `cat streams/*.jsonl | wc -l`). `00-events-index.sqlite` is a derived projection over that union, never the delivery truth.
- **Four sanctioned tools:** `vault/tools/tropo-emit-event.py` (the only write path), `tropo-check-events.py`, `tropo-query-events.py`, `tropo-rebuild-events-sqlite.py`.
- **Party addressing and delivery state:** `vault/tools/lib/event_identity.py`; receipts under `vault/events/receipts/` and `release-receipts/`, machine-local since 2026-09-05, not governed records.
- **The contract:** `vault/capsules/tropo-events.capsule.md` and its history file.
- **Reach to other Studios:** `vault/tools/tropo-publish.py`, `vault/tools/tropo-join-teammate.py`, `vault/tools/federation/tropo_merge.py`, `vault/tools/lib/governance_gate.py`. BUILT; no production run.
- **Two user-facing files:** `channels/tropo.md` and `channels/releases.md`, declared projections of the log by events.capsule Rule 13, hand-written today because the renderer is unbuilt.
- **Carried from the v1.17 scope, not in the ruled charter:** the permanent Tropo agent at `agents/tropo/`.

## Current account

Architecture Review v6, section 8 (The event system) and section 15 (Federation), measured on 2026-10-04 against public release v1.102.0, shipped here at `docs/architecture-review/`.

## History

This hub's prose — 1,129 words (`awk` frontmatter strip piped to `wc -w`), last edited 2026-09-05 per `git log` — retires to `library/subsystem-hub-history/`, whose README fixes the form; that folder holds only its README at `0e8fb4f57`, the move being the owner's step. The frontmatter release rows are derived and remain current.
