---
uid: dbc1cbbf
subsystem_home: boards/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
status: evergreen
state: active
title: Tropo Rendering
description: Living history of Tropo Rendering — board-definitions, board-snapshots, prose query vocabulary, render engine, synthesizer. Reframed from the prior layered-graph system to the render-engine subsystem per v1.3 capability matrix.
owner: metis
created: 2026-04-14 00:00:00+00:00
modified: 2026-05-25
modified_by: orpheus-o11
tags:
  - rendering
  - tlgs
  - subsystem-hub
  - build
  - standing
  - p0
subsystem_name: tropo-rendering
subsystem_scope: Board-definition + board-snapshot capsules, prose-query vocabulary v1, render engine, board synthesizer. Historical audit via immutable snapshot chains.
file_ext: md
schema_version: 2
extraction_scope: ship
member_of:
  - aae9a37b
slug: tropo-rendering
primary_collection: a7a69fc1
tasks_collection: c292cd97
lifecycle: standing
created_by: argus-a23
last_release_reflected: "1.97.0"
aligned_with: 8a4e21c5
release_history:
  - release_uid: f01511b08f86
    release_version: "1.97.0"
    summary: 'Rendering owns the build and the surfaces a human reads. v1.97 renders the release board from the roadmap record after every write so the founder reads one truth, keeps Argus''s narrative board as the release''s status surface, and builds the candidate box through claim-tiered preflight and a real candidate rehearsal rather than the recency selector. The founder scorecard records all three founder inputs from the run journal and the runner recognizes promote''s close, both already delivered.'
    registry_uid: 845cc195
    derived_from: capabilities_touched
  - release_uid: f01576b6ade3
    release_version: "1.96.0"
    summary: 'Rendering owns the build and the lane. v1.96 keeps the nightly candidate box past the runner, reports the twelve gates on it, and adds one promote command that names its run, warns and explains rather than denies, hashes the zip against its receipt, and prints both verdicts above one yes. The recency selector is deleted, not guarded.'
    registry_uid: 2766492a
    derived_from: capabilities_touched
  - release_uid: 4920ce3a
    release_version: 1.20.0
    summary: v1.20.0 ship — minor touch. governance-contract instance for collections/ (folder_type:content; owner:vela; primary hub tropo-rendering). Collections are synthesized views grouping vault entries by reference — folder-level governance now typed.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: 8e9d5b3f
    release_version: 1.12.1
    summary: v1.12.1 manifest-driven build mechanism becomes operational — build-release.py rewritten per locked Build-Release Pipeline arch-spec (MVP Phase E). ~225 lines of legacy parallel-mirror handling removed; ~150 lines of manifest-driven Phase 3 added. Build extracts source exclusively from ship-artifact graph rooted at b2e7d4a9. argo-os/starter/ directory retired entirely. RELEASE-NOTES.md relocated from starter/ to vault root. 3 NEW ship-artifact entries + 1 amendment close fresh-user IDE-config coverage gaps. Rendering pipeline substrate restored to V33's 2026-04-22 design intent.
    registry_uid: a0d20667
    derived_from: capabilities_touched
  - release_uid: f604209d
    release_version: 1.9.1
    summary: 'v1.9.1 ship: rename script .tropo-studio/scripts/v1.9.1-stream-a/rename-tropo-vault-to-tropo-studio.py (preservation logic IN pattern set per a47-reflection class-signature pin); build-release.py path constants + ROOT_FILES updated (VAULT.md → STUDIO.md); tropo-validate.py directory checks updated; vault/templates/.tropo-vault-skeleton/ → .tropo-studio-skeleton/ (Round 2 fold).'
    registry_uid: e94f8d40
    derived_from: capabilities_touched
  - release_uid: 1b4bb15a
    release_version: 1.9.0
    summary: build-release.py 5 path-rename patches + NEW member_of pruning at index-write time; rebuild-vault.py + tropo-validate.py source-paths patched for vault/ directory lookup; Round 3 + 5 vocabulary-completion scripts authored at .tropo-studio/scripts/v1.9.0-stream-a/. Hub promoted to ship.
    registry_uid: 1b4bb15a
    derived_from: capabilities_touched
  - release_uid: e8a7c4d2
    release_version: 1.6.0
    summary: v1.4 → v1.6 catch-up. Python rebuilder toolchain port (v1.5; rebuild-vault.py + rehydrate.py); v1.6 role-filter for project-tree pipeline navigation; archived-cascade fix; project-tree.jsonl + 00-tropo-nav regeneration each release.
    registry_uid: 53609453
    derived_from: manual_authoring
  - release_uid: a676a5f2
    release_version: 1.7.0
    summary: 'v1.7 ship: rebuild-vault.py + rehydrate.py + tropo-validate.py exercised across cycle (8+ cycle-internal runs for B1/B2/B3 cohort fixes + final ship build); 00-tropo-nav regenerated from shipped ledger at build (4 active / 5 all / 1 archived); 24-aggregator archive (B2+B3, includes TLGS rendering aggregators); no direct rendering-substrate changes — indirect via cycle''s ledger evolution.'
    registry_uid: 9446bada
    streams_touched:
      - B
    derived_from: manual_authoring
  - release_uid: 14e5f79c
    release_version: 1.8.0
    summary: 'v1.8 ship: 5 rendering-class primitives backfilled with member_of:[dbc1cbbf]; rebuild-ledger executed twice (initial + Round 2); how-boards-work doc retagged from Library placeholder per per-doc judgment.'
    registry_uid: 6c9e3d52
    streams_touched:
      - A
      - B
      - E
      - F
      - K
    derived_from: capabilities_touched
---

## Charter

Everything derived from the vault for a reader: the index and catalogs, the boards and rendered maps, and the release build that assembles the box. Nothing here is authored; every surface regenerates from its sources and carries the fingerprint that says so. Owns the build tool and the guard registry it runs through.

Charter dated 2026-09-05 by metis-g121; the subsystem list was ruled by Mike on 2026-09-07 ("yes, 9, retire the prose").

## What it owns today

- `boards/`, the declared home: 80 rendered HTML boards (`find boards -name '*.html' -type f | wc -l`, 2026-09-14), including `boards/po/studio-map.html`.
- Renderers in `vault/tools/`: `tropo-render-studio-map.py`, `tropo-render-systems-explorer.py`, `tropo-render-roadmap.py`, `tropo-render-backlog-board.py`, `tropo-render-architecture-review.py`. The systems explorer is the only reader of `.tropo-studio/registries/subsystems.yaml`, the ruled subsystem list (Architecture Review v5 §2).
- The index builds: `vault/tools/tropo-rebuild-vault.py` and the four derived surfaces it writes — `vault/00-index.jsonl`, `00-index.sqlite`, `00-archive-index.jsonl`, `00-project-tree.jsonl` — all gitignored, rebuilt per clone.
- The catalog generator `vault/tools/tropo-generate-capability-catalogs.py`, emitting `.tropo/tool-catalog.md`, `.tropo/skill-catalog.md`, `.tropo/sa-agent-catalog.md` and `.tropo/toolbelt.md`.
- The release build: `vault/tools/tropo-build-release.py` and `vault/tools/tropo-build-candidate-box.py`, run through the gate registry `vault/tools/lib/release_gates.py` and the pre-build guards `vault/tools/lib/build_guards.py`.
- 28 governed records list `dbc1cbbf` in their `subsystem_hub` (a python pass over `vault/00-index.jsonl`, built 2026-09-08 — a floor, not a total).

## Current account

The current account is Architecture Review v5, sections 3 — The typed substrate: capsules, the Vault, the graph (the index builds), 2 — The system map: three layers, nine subsystems, and a CI lane outside them (the map renderer), and 13 — Callable surfaces (the tools and catalogs). Measured at commit 51803f445 on 2026-09-08, at v1.95.0, it ships in this Studio at `docs/architecture-review-v5/`.

## History

This hub's prior prose (3,919 words, last edited 2026-09-14 per `git log`) is preserved as dated history in `library/subsystem-hub-history/`. The release rows in this file's frontmatter are derived and remain current.
